"""Everything that knows about T3 Code. Another front end is another file with these functions."""

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

CHAT_VARIABLE = "T3CODE_THREAD_ID"  # T3 sets this in every chat, on every provider
COPIES = f"factory-{'[0-9a-f]' * 6}-*"  # the folders T3 makes for the branches factory/<task> and factory/<task>-review
CONVERSATION_LIMIT = 60_000  # characters kept from the tail of the home chat


class RunFailed(RuntimeError):
    """An agent's run ended without finishing, unlike T3 Code not answering. The same try would likely end the same way."""


def _t3(*args, text=None):
    timeout = None if "--wait" in args else 120  # with --wait it lasts as long as the agent's turn
    try:
        return subprocess.run(["t3", *args], input=text, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 1, "", f"no answer in {timeout} seconds")


def _refused(done):
    return RuntimeError(f"T3 Code: {(done.stderr or done.stdout).strip()[-2000:]}")


def _json(done):
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise _refused(done) from None


def this_chat():
    return os.environ.get(CHAT_VARIABLE, "")


def conversation(chat):
    """Recent messages from a chat, plain text, oldest first."""
    messages = _json(_t3("thread", "show", chat, "--messages", "200", "--json"))["messages"]
    parts = []
    for m in messages:
        text = (m.get("text") or "").strip()
        if not text:
            continue
        if m.get("role") == "assistant":
            who = "Chat"
        elif m.get("senderThreadId") or (m.get("createdBy") and m.get("createdBy") != "user"):
            who = "System"
        else:
            who = "Person"
        parts.append((f"{who}: ", text))
    marker = "[earlier messages omitted]"
    budget = CONVERSATION_LIMIT - len(marker.encode()) - 2
    kept, size, cut = [], 0, False
    for prefix, body in reversed(parts):
        full = (prefix + body).encode()
        extra = len(full) + (2 if kept else 0)
        if size + extra > budget:
            if not kept:
                head = prefix.encode()
                tail = body.encode()[-(budget - len(head)):].decode("utf-8", errors="ignore")
                kept.append(prefix + tail)
            cut = True
            break
        kept.append(prefix + body)
        size += extra
    if cut:
        kept.append(marker)
    return "\n\n".join(reversed(kept))


def models():
    """Every provider:model T3 Code offers here, from what it last saw of each provider.

    Each has its provider's label, its effort levels, the built-in one of those ("" if T3 Code doesn't say),
    and the option T3 Code sets the effort with.
    """
    home = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")
    instances = json.loads((home / "userdata/settings.json").read_text())["providerInstances"]
    found = {}
    for name, instance in instances.items():
        cache = home / "caches" / f"{name}.json"
        if instance.get("enabled") and cache.exists():
            label = instance.get("displayName", name)
            for model in json.loads(cache.read_text())["models"]:
                found[f"{name}:{model['slug']}"] = {"label": label, **_effort(model)}
    return found


def _effort(model):
    for option in (model.get("capabilities") or {}).get("optionDescriptors", []):
        if option["type"] == "select" and (option.get("role") == "reasoning" or option["id"] in ("effort", "reasoningEffort")):
            built_in = next((level["id"] for level in option["options"] if level.get("isDefault")), "")
            return {"option": option["id"], "levels": [level["id"] for level in option["options"]], "built_in": built_in}
    return {"option": "", "levels": [], "built_in": ""}


def refusal(offered, model, effort):
    """Why this model can't run at this effort, or "". `offered` is what `models` returned."""
    if model not in offered:
        return f"{model} is not a model T3 Code offers here."
    levels = offered[model]["levels"]
    if effort and effort not in levels:
        return f"{model} has no effort level {effort}. " + (f"It has {', '.join(levels)}." if levels else "It has none to choose from.")
    return ""


def named(model, effort):
    return f"{model}, {effort or 'built-in'} effort"


def _runs_on(model, effort):
    provider, _, slug = model.partition(":")
    flags = ["--provider", provider, "--model", slug]
    if effort:
        offered = models()
        if why := refusal(offered, model, effort):
            raise RuntimeError(why)
        flags += ["--option", f"{offered[model]['option']}={effort}"]
    return flags


def switch(thread, model, effort):
    """Carry on a thread with another model. Its conversation and its folder stay. T3 Code refuses another provider while a turn is running."""
    done = _t3("thread", "configure", thread, *_runs_on(model, effort))
    if done.returncode:
        raise _refused(done)


def ask(repo, message, schema, *, thread="", model="", effort="", title="", base="", branch=""):
    """Give an agent a message and wait for its result.

    With no thread, a new agent starts on `model`, at `effort` if there is one, in its own copy of the repo, on a new `branch` from `base`.
    Returns (thread, result). The result is None if the agent used its provider's own question tool;
    T3 Code takes the next message to that thread as the answer.
    """
    with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
        json.dump(schema, file)
        file.flush()
        flags = ["--output-schema", file.name, "--wait", "--json"]
        if thread:
            done = _t3("thread", "send", thread, "-", *flags, text=message)
        else:
            _t3("project", "add", repo)  # does nothing if it is already there
            done = _t3(
                "thread", "start", repo, "-", "--title", title, *_runs_on(model, effort),
                "--worktree", base, "--branch", branch, *flags, text=message,
            )  # fmt: skip
    reply = _json(done)
    if done.returncode == 2:
        return reply["threadId"], None
    if done.returncode:
        raise RunFailed(f"the agent's run failed: {reply.get('error') or done.stderr.strip()}")
    if not reply.get("output"):
        raise RuntimeError(f"the agent gave no result: {reply.get('reply')}")
    return reply["threadId"], reply["output"]


def find(repo, title):
    """The thread with this title, or "". Finds an agent that was started just before a restart.

    If T3 Code can't say, that is an error and not "", because the agent may be at work.
    """
    done = _t3("thread", "list", "--project", repo, "--json")
    if "No T3 Code project matches" in done.stderr:  # nothing has been started there yet
        return ""
    return next((t["threadId"] for t in _json(done) if t["title"] == title), "")


def wait_until_idle(thread):
    while True:
        state = _json(_t3("thread", "show", thread, "--json"))["thread"]
        # "waiting" without a question is an agent whose command is still running in the background.
        if state["status"] not in ("running", "waiting") or state["pendingRequestCount"]:
            return
        time.sleep(5)


def folder(thread):
    return _json(_t3("thread", "show", thread, "--json"))["thread"]["worktreePath"]


def title(chat):
    """What a chat is called, or "" if T3 Code can't say, as with a deleted one."""
    done = _t3("thread", "show", chat, "--json") if chat else None
    return json.loads(done.stdout)["thread"]["title"] if done and not done.returncode else ""


def settle(thread):
    """Move a finished chat out of the open ones. Its next message brings it back.

    If T3 Code can't, the chat stays open and the task goes on.
    """
    _t3("thread", "settle", thread)


def tell(chat, message):
    """Put a message in an existing chat. A busy chat gets it as its next turn."""
    done = _t3("thread", "send", chat, "-", text=message)
    if done.returncode:
        raise _refused(done)

"""Everything that knows about T3 Code. Another front end is another file with these functions."""

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

CHAT_VARIABLE = "T3CODE_THREAD_ID"  # T3 sets this in every chat, on every provider
COPIES = f"factory-{'[0-9a-f]' * 6}-*"  # the folders T3 makes for the branches factory/<task> and factory/<task>-review
SAID_LIMIT = 60_000  # bytes kept of what the person wrote in the home chat, the newest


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


def said(chat):
    """What the person wrote in a chat, oldest first, without the agent's replies and what programs or other agents sent."""
    messages = _json(_t3("thread", "show", chat, "--messages", "10000", "--json"))["messages"]
    text = "\n\n".join(f"Person: {m['text'].strip()}" for m in messages if m["createdBy"] == "user" and m["text"].strip())
    if len(text.encode()) <= SAID_LIMIT:
        return text
    return "[earlier messages omitted]\n\n" + text.encode()[-SAID_LIMIT:].decode(errors="ignore")


def _setups():
    """What T3 Code last saw of each setup that is turned on, by its id.

    T3 Code's settings have only the setups somebody made or changed, and leave out "enabled" when that is as usual.
    The others it saw are built in, with the name of their driver as id, or were removed since.
    """
    home = Path(os.environ.get("T3CODE_HOME") or Path.home() / ".t3")
    settings = home / "userdata/settings.json"
    listed = json.loads(settings.read_text()).get("providerInstances", {}) if settings.exists() else {}
    found = {}
    for file in sorted((home / "caches").glob("*.json")):
        name, seen = file.stem, json.loads(file.read_text())
        setup = listed.get(name, seen if seen.get("driver") == name else {"enabled": False})
        if setup.get("enabled", True):
            found[name] = {**seen, "label": setup.get("displayName", name)}
    return found


def models():
    """Every provider:model T3 Code offers here.

    Each has its provider's label, its effort levels, the built-in one of those ("" if T3 Code doesn't say),
    and the option T3 Code sets the effort with.
    """
    found = {
        f"{name}:{model['slug']}": {"label": setup["label"], **_effort(model)}
        for name, setup in _setups().items() for model in setup["models"]
    }  # fmt: skip
    if not found:
        raise RuntimeError("T3 Code offers no models here yet. Start it, and sign in to Claude, ChatGPT or Gemini.")
    return found


def model_of(chat):
    """The model a chat runs on, as provider:model, for an agent that isn't a chat.

    The chat's setup can add instructions that are for chats. So this names the provider's built-in setup if that is
    signed in to the same account and has the model, and otherwise the chat's own.
    """
    thread = _json(_t3("thread", "show", chat, "--json"))["thread"]
    name, model = thread["providerInstanceId"], thread["model"]
    setups = _setups()
    own = setups.get(name, {})
    plain = setups.get(own.get("driver"), {})
    if _same_account(own, plain) and any(m["slug"] == model for m in plain["models"]):
        name = own["driver"]
    return f"{name}:{model}"


def _same_account(one, other):
    """Whether two setups share a sign-in, or signed in separately with the same email address."""
    sign_in, email = [[(s.get(part) or {}).get(key) for s in (one, other)] for part, key in (("continuation", "groupKey"), ("auth", "email"))]
    return any(a and a == b for a, b in (sign_in, email))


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


def title(chat, if_open=False):
    """What a chat is called, or "" if T3 Code can't say, as with a deleted one. With `if_open`, also "" if it is settled or archived."""
    done = _t3("thread", "show", chat, "--json") if chat else None
    if not done or done.returncode:
        return ""
    thread = json.loads(done.stdout)["thread"]
    return "" if if_open and (thread["settled"] or thread["archived"]) else thread["title"]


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

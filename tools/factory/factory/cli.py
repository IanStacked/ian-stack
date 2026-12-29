"""The `factory` command."""

import argparse
import contextlib
import shutil
import signal
import sys
import time
from datetime import datetime
from importlib.resources import files

from . import github, guard, pipeline, states, store, t3, words as says

HELP = """
commands:
  start    saves a brief and what the person wrote, and prints the task id
  fix      sends a directive or answer from the home chat to the builder
  ship     pushes the reviewed branch and opens or updates the pull request; where Landing is on, it lands too
  cancel   ends a task at any point; its branch and pull request stay as they are
  show     prints a task's steps, or for every task where it is, who has it now and for how long
  models   prints the models a builder or reviewer can be, and the effort levels of each
  run      works on the saved tasks until it is stopped
"""


def words(text):
    return sys.stdin.read() if text == "-" else text


def who(task):
    return "\n".join(f"{role.title()}: {t3.named(task[role], task[f'{role}_effort'])}" for role in ("builder", "reviewer"))


def choose(args, role, before):
    """The model and effort for a role: what the flags name, else what it was in `before`."""
    model = getattr(args, role) or before.get(role)
    if not model:
        sys.exit(f"There is no default {role}, and no chat to take its model from. Pass --{role} PROVIDER:MODEL, or set \"{role}\" in {store.HOME / 'settings.json'}.")
    # The effort from before was chosen for the model from before, so it doesn't go to another one.
    effort = getattr(args, f"{role}_effort") or (before.get(f"{role}_effort") if model == before.get(role) else "")
    offered = t3.models()
    if why := t3.refusal(offered, model, effort):
        sys.exit(f"{why} `factory models` prints every model and its effort levels.")
    return {role: model, f"{role}_effort": effort or offered[model]["built_in"]}


def start(args):
    request = words(args.request)
    if not request.strip():
        sys.exit("The brief is empty.")
    saved = store.settings()
    if args.chat and not all(getattr(args, role) or saved.get(role) for role in ("builder", "reviewer")):
        model = t3.model_of(args.chat)
        saved = {"builder": model, "reviewer": model, **saved}
    chosen = choose(args, "builder", saved) | choose(args, "reviewer", saved)
    repo = github.checkout_of(args.repo)
    base = args.base or github.default_branch(repo)
    said = t3.said(args.chat) if args.chat else ""
    task = store.add(
        repo=repo, request=request, conversation=said, chat=args.chat, base=base, tests=args.tests, **chosen,
    )  # fmt: skip
    print(f"Task {task}. `factory show {task}` prints its steps.\n{who(chosen)}", end="", flush=True)
    print(pipeline.others(store.get(task)))
    builds = sum(t["repo"] == repo and t["state"] not in ("checking", *states.OVER) for t in store.tasks())
    with contextlib.suppress(RuntimeError):  # GitHub can't be asked, and the task is saved all the same
        if builds > 1 and shutil.which("landing") and github.can_use_landing(repo) and not github.lands(repo):
            print(says.no_landing(builds))
    if lock := store.hold_lock():
        lock.close()
        print("The Factory isn't running now. The task is saved, and work starts when `factory run` does.")


def fix(args):
    task = store.get(args.task)
    if not task:
        sys.exit(f"There is no task {args.task}.")
    if task["state"] in states.OVER:
        sys.exit(f"Task {args.task} is already {task['state']}.")
    text = words(args.words).strip()
    if task["question"]:
        asked = [s["kind"] for s in store.steps(args.task) if s["kind"] in ("question", "review", "stopped")][-1]
        if not text and asked != "stopped":
            sys.exit("Give the builder a directive or answer in words.")
        switch(args, task)
        store.update(args.task, decision="fix", answer=text)
        print(f"Saved. Task {args.task} carries on.")
    elif task["state"] in states.OPEN:
        if not text:
            sys.exit("Give the builder a directive in words.")
        switch(args, task)
        store.step(args.task, "answer", text, decision="fix")
        store.update(args.task, todo=text, sent=0, state="building")
        print(f"Saved. Task {args.task} carries on.")
    else:
        sys.exit(f"Task {args.task} is {task['state']} and not waiting on this chat.")


def switch(args, task):
    """Carry on with the models that were named, if any."""
    named = [role for role in ("builder", "reviewer") if getattr(args, role) or getattr(args, f"{role}_effort")]
    for role, chosen in [(role, choose(args, role, task)) for role in named]:
        if thread := pipeline.thread_of(task, role):
            t3.switch(thread, chosen[role], chosen[f"{role}_effort"])
        store.update(task["id"], **chosen)
        store.step(task["id"], "note", f"The {role} is now {t3.named(*chosen.values())}.")


def ship(args):
    task = store.get(args.task)
    if not task:
        sys.exit(f"There is no task {args.task}.")
    if task["state"] in states.OVER:
        sys.exit(f"Task {args.task} is already {task['state']}.")
    try:
        lands = github.lands(task["repo"])
    except RuntimeError:  # what the chat says is saved all the same
        lands = None
    waits = task["question"] and task["reviewed_commit"]
    if not waits and (lands is False or task["state"] not in ("shipping", *states.OPEN)):
        sys.exit(f"Task {args.task} isn't waiting to ship.")
    if lands is not False:
        store.step(args.task, "line", "On hold." if args.hold else "Can land.", hold=args.hold)
    if waits:
        store.update(args.task, decision="ship", answer=words(args.notes).strip())
    said = f"Shipping task {args.task}." if waits else f"Saved for task {args.task}."
    if lands is None:
        said += " GitHub can't be reached now, and the Factory goes on when it can."
    print(said + (says.shipped(args.task, args.hold) if lands else ""))


def cancel(args):
    task = store.get(args.task)
    if not task:
        sys.exit(f"There is no task {args.task}.")
    if task["state"] in states.OVER:
        sys.exit(f"Task {args.task} is already {task['state']}.")
    store.update(args.task, state="closed", question="", answer=None, decision="")
    store.step(args.task, "cancelled", "Cancelled with `factory cancel`.")
    print(f"Task {args.task} is cancelled.")
    print(f"The branch {pipeline.branch_of(task)} is kept if it was made." + (f" The pull request stays as it is: {task['pr']}" if task["pr"] else ""))
    if thread := pipeline.unfinished(task):
        print(says.cancelled(thread))
    if task["pr"]:
        github.leave_line(task["pr"])  # nobody would hear whether it landed


def how_long(task):
    since = task["since"] or store.steps(task["id"])[-1]["at"]
    hours, minutes = divmod(int(time.time() - since) // 60, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def show(args):
    if not args.task:
        for t in sorted(store.tasks(), key=lambda t: t["state"] in states.OVER):  # what isn't over comes first
            has = ("", "") if t["state"] in states.OVER else (states.STATES[t["state"]].who, how_long(t))
            print(f"{t['id']}  {t['state']:<10} {has[0]:<13} {has[1]:<8} {t['pr'] or '-'}  {t['request'].strip().splitlines()[0][:80]}")
        return
    task = store.get(args.task)
    if not task:
        sys.exit(f"There is no task {args.task}.")
    state = states.STATES[task["state"]]
    has = "" if task["state"] in states.OVER else f", with {state.who} for {how_long(task)}"
    print(f"Task {task['id']}: {task['state']}{has}. {state.about}\n{task['pr']}\n{who(task)}\n{task['repo']}")
    for s in store.steps(args.task):
        decision = f": {s['data']['decision']}" if s["data"].get("decision") else ""
        print(f"\n[{datetime.fromtimestamp(s['at']):%m-%d %H:%M:%S}] {s['kind']}{decision}\n{s['text']}")


def models(args):
    for name, model in t3.models().items():
        levels = [f"{level} (built-in)" if level == model["built_in"] else level for level in model["levels"]]
        print(f"{name}  ({model['label']})  " + (f"effort: {', '.join(levels)}" if levels else "no effort levels"))


def run(args):
    lock = store.hold_lock()  # kept in a name, because it lasts only as long as the file is open
    if not lock:
        sys.exit("The Factory is already running.")
    guard.install()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # so that a stop gets to `finally`
    print("The Factory is running.", flush=True)
    try:
        pipeline.work()
    finally:
        pipeline.stop_tests()


def model_flags(parser, model, effort):
    for role in ("builder", "reviewer"):
        parser.add_argument(f"--{role}", metavar="PROVIDER:MODEL", help=f"the model of the {role} (default: {model})")
        parser.add_argument(
            f"--{role}-effort", metavar="LEVEL",
            help=f"how hard the {role} thinks: one of its model's levels, which `factory models` prints "
            f"(default: {effort}, or the built-in level of any other model)",
        )  # fmt: skip


def main():
    parser = argparse.ArgumentParser(
        prog="factory", formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(files("factory") / "page.md").read_text(), epilog=HELP, usage="factory <command> [options]",
    )  # fmt: skip
    commands = parser.add_subparsers(prog="factory", metavar="", required=True, help=argparse.SUPPRESS)

    p = commands.add_parser("start", description="Saves a brief and what the person wrote in the chat, and prints its task id.")
    p.add_argument("request", help="a short brief of what was agreed, or - to read it from stdin")
    model_flags(p, "the one in ~/.local/share/factory/settings.json, or else this chat's", "the one saved for the default model")
    p.add_argument("--repo", default=".", help="a folder in the project (default: this one)")
    p.add_argument("--base", default="", help="the branch the pull request goes into (default: the project's default branch)")
    p.add_argument("--tests", default="", help="the test command to run before the review (default: the builder finds the project's own); where Landing is on, quick tests are enough, because Landing runs the full check")
    p.add_argument("--chat", default=t3.this_chat(), help="the T3 Code chat that owns decisions (default: this one)")
    p.set_defaults(do=start)

    p = commands.add_parser("fix", description="Sends a directive or answer from the home chat to the builder.")
    p.add_argument("task")
    p.add_argument("words", nargs="?", default="", help="the directive or answer, or - to read it from stdin; empty retries a stopped task")
    model_flags(p, "the one it has", "the one it has")
    p.set_defaults(do=fix)

    p = commands.add_parser("ship", description="Pushes the reviewed branch and opens or updates the pull request.")
    p.add_argument("task")
    p.add_argument("notes", nargs="?", default="", help="notes for the pull request, including which findings were left alone and why, or - for stdin")
    p.add_argument("--hold", action="store_true", help="where Landing is on: keep the pull request out of the line, or take it out, until `factory ship` without this")
    p.set_defaults(do=ship)

    p = commands.add_parser("cancel", description="Ends a task at any point. Its branch, and its pull request if it has one, stay as they are.")
    p.add_argument("task")
    p.set_defaults(do=cancel)

    p = commands.add_parser("show", description="Prints every step of a task, or a line for each task: where it is, who has it now and for how long.")
    p.add_argument("task", nargs="?")
    p.set_defaults(do=show)

    p = commands.add_parser("models", description="Prints the models T3 Code offers here, as PROVIDER:MODEL, and the effort levels of each.")
    p.set_defaults(do=models)

    p = commands.add_parser("run", description="Works on the saved tasks until it is stopped.")
    p.set_defaults(do=run)

    args = parser.parse_args()
    try:
        args.do(args)
    except RuntimeError as error:  # git, GitHub or T3 Code said no, and this is what it said
        sys.exit(str(error))

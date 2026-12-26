"""The `factory` command."""

import argparse
import signal
import sys
from datetime import datetime
from importlib.resources import files

from . import github, guard, pipeline, store, t3

HELP = """
commands:
  start    saves a brief and conversation snapshot and prints the task id
  fix      sends a directive or answer from the home chat to the builder
  ship     pushes the reviewed branch and opens or updates the pull request
  cancel   ends a task at any point; its branch and pull request stay as they are
  show     prints a task's steps, or every task
  models   prints the models a builder or reviewer can be, and the effort levels of each
  run      works on the saved tasks until it is stopped
"""


def words(text):
    return sys.stdin.read() if text == "-" else text


def who(task):
    return "\n".join(f"{role.title()}: {t3.named(task[role], task[f'{role}_effort'])}" for role in ("builder", "reviewer"))


def start(args):
    request = words(args.request)
    if not request.strip():
        sys.exit("The brief is empty.")
    offered, saved, chosen = t3.models(), store.settings(), {}
    for role in ("builder", "reviewer"):
        default = saved.get(role)
        model = getattr(args, role) or default
        if not model:
            sys.exit(f"There is no default {role}. Pass --{role} PROVIDER:MODEL, or set \"{role}\" in {store.HOME / 'settings.json'}.")
        # The default effort was chosen for the default model, so it doesn't go to another one.
        effort = getattr(args, f"{role}_effort") or (saved.get(f"{role}_effort") if model == default else "")
        if why := t3.refusal(offered, model, effort):
            sys.exit(f"{why} `factory models` prints every model and its effort levels.")
        chosen |= {role: model, f"{role}_effort": effort or offered[model]["built_in"]}
    try:
        repo = github.checkout_of(args.repo)
        base = args.base or github.default_branch(repo)
    except RuntimeError as error:
        sys.exit(str(error))
    conversation = t3.conversation(args.chat)
    task = store.add(
        repo=repo, request=request, conversation=conversation, chat=args.chat, base=base, tests=args.tests, **chosen,
    )  # fmt: skip
    print(f"Task {task}. `factory show {task}` prints its steps.\n{who(chosen)}")
    if lock := store.hold_lock():
        lock.close()
        print("The Factory isn't running now. The task is saved, and work starts when `factory run` does.")


def fix(args):
    task = store.get(args.task)
    if not task:
        sys.exit(f"There is no task {args.task}.")
    if task["state"] in pipeline.OVER:
        sys.exit(f"Task {args.task} is already {task['state']}.")
    text = words(args.words).strip()
    if task["question"]:
        asked = [s["kind"] for s in store.steps(args.task) if s["kind"] in ("question", "review", "stopped")][-1]
        if not text and asked != "stopped":
            sys.exit("Give the builder a directive or answer in words.")
        store.update(args.task, decision="fix", answer=text)
        print(f"Saved. Task {args.task} carries on.")
    elif task["state"] in ("following", "ready"):
        if not text:
            sys.exit("Give the builder a directive in words.")
        store.step(args.task, "answer", text, decision="fix")
        store.update(args.task, todo=text, sent=0, state="building")
        print(f"Saved. Task {args.task} carries on.")
    else:
        sys.exit(f"Task {args.task} is {task['state']} and not waiting on this chat.")


def ship(args):
    task = store.get(args.task)
    if not task:
        sys.exit(f"There is no task {args.task}.")
    if task["state"] in pipeline.OVER:
        sys.exit(f"Task {args.task} is already {task['state']}.")
    if not task["question"] or not task["reviewed_commit"]:
        sys.exit(f"Task {args.task} isn't waiting to ship.")
    text = words(args.notes).strip()
    store.update(args.task, decision="ship", answer=text)
    print(f"Shipping task {args.task}.")


def cancel(args):
    task = store.get(args.task)
    if not task:
        sys.exit(f"There is no task {args.task}.")
    if task["state"] in pipeline.OVER:
        sys.exit(f"Task {args.task} is already {task['state']}.")
    store.update(args.task, state="closed", question="", answer=None, decision="")
    store.step(args.task, "cancelled", "Cancelled with `factory cancel`.")
    print(f"Task {args.task} is cancelled. An agent still at work on it finishes its turn, and nothing is done with the result.")
    print(f"The branch {pipeline.branch_of(task)} is kept if it was made." + (f" The pull request stays as it is: {task['pr']}" if task["pr"] else ""))


def show(args):
    if not args.task:
        for t in store.tasks():
            print(f"{t['id']}  {t['state']:<10} {t['pr'] or '-'}  {t['request'].strip().splitlines()[0][:80]}")
        return
    task = store.get(args.task)
    if not task:
        sys.exit(f"There is no task {args.task}.")
    print(f"Task {task['id']}: {task['state']}. {task['pr']}\n{who(task)}\n{task['repo']}")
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


def main():
    parser = argparse.ArgumentParser(
        prog="factory", formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(files("factory") / "page.md").read_text(), epilog=HELP, usage="factory <command> [options]",
    )  # fmt: skip
    commands = parser.add_subparsers(prog="factory", metavar="", required=True, help=argparse.SUPPRESS)

    p = commands.add_parser("start", description="Saves a brief and conversation snapshot, and prints its task id.")
    p.add_argument("request", help="a short brief of what was agreed, or - to read it from stdin")
    p.add_argument("--builder", metavar="PROVIDER:MODEL", help="the model that builds it (default: the one in ~/.local/share/factory/settings.json)")
    p.add_argument("--reviewer", metavar="PROVIDER:MODEL", help="the model that reviews it (default: the same)")
    for role in ("builder", "reviewer"):
        p.add_argument(
            f"--{role}-effort", metavar="LEVEL",
            help=f"how hard the {role} thinks: one of its model's levels, which `factory models` prints "
            "(default: the one saved for the default model, or the built-in level of any other model)",
        )  # fmt: skip
    p.add_argument("--repo", default=".", help="a folder in the project (default: this one)")
    p.add_argument("--base", default="", help="the branch the pull request goes into (default: the project's default branch)")
    p.add_argument("--tests", default="", help="the test command (default: the builder finds the project's own)")
    p.add_argument("--chat", default=t3.this_chat(), help="the T3 Code chat that owns decisions (default: this one)")
    p.set_defaults(do=start)

    p = commands.add_parser("fix", description="Sends a directive or answer from the home chat to the builder.")
    p.add_argument("task")
    p.add_argument("words", nargs="?", default="", help="the directive or answer, or - to read it from stdin; empty retries a stopped task")
    p.set_defaults(do=fix)

    p = commands.add_parser("ship", description="Pushes the reviewed branch and opens or updates the pull request.")
    p.add_argument("task")
    p.add_argument("notes", nargs="?", default="", help="notes for the pull request, including reasons for any open findings left alone, or - for stdin")
    p.set_defaults(do=ship)

    p = commands.add_parser("cancel", description="Ends a task at any point. Its branch, and its pull request if it has one, stay as they are.")
    p.add_argument("task")
    p.set_defaults(do=cancel)

    p = commands.add_parser("show", description="Prints every step of a task, or a line for each task.")
    p.add_argument("task", nargs="?")
    p.set_defaults(do=show)

    p = commands.add_parser("models", description="Prints the models T3 Code offers here, as PROVIDER:MODEL, and the effort levels of each.")
    p.set_defaults(do=models)

    p = commands.add_parser("run", description="Works on the saved tasks until it is stopped.")
    p.set_defaults(do=run)

    args = parser.parse_args()
    args.do(args)

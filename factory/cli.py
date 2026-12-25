"""The `factory` command."""

import argparse
import sys
from datetime import datetime
from importlib.resources import files

from . import github, page, store, t3

HELP = """
commands:
  start    saves a request and prints its task id; the running Factory picks it up
  answer   answers the question a task is waiting on
  show     prints a task's steps, or every task
  models   prints the models a builder or reviewer can be
  run      runs the tasks and shows Agent Trace on a local page
"""


def words(text):
    return sys.stdin.read() if text == "-" else text


def start(args):
    request = words(args.request)
    if not request.strip():
        sys.exit("The request is empty.")
    offered = [name for name, _ in t3.models()]
    saved = store.settings()
    builder = args.builder or saved.get("builder")
    reviewer = args.reviewer or saved.get("reviewer")
    for role, model in (("builder", builder), ("reviewer", reviewer)):
        if not model:
            sys.exit(f"There is no default {role}. Pass --{role} PROVIDER:MODEL, or set a default on the Factory page, under Settings.")
        if model not in offered:
            sys.exit(f"{model} is not a model T3 Code offers here. `factory models` prints them.")
    try:
        repo = github.checkout_of(args.repo)
        base = args.base or github.default_branch(repo)
    except RuntimeError as error:
        sys.exit(str(error))
    task = store.add(
        repo=repo, request=request, chat=args.chat, builder=builder,
        reviewer=reviewer, base=base, tests=args.tests,
    )  # fmt: skip
    print(f"Task {task}. `factory show {task}` prints its steps.")
    if lock := store.hold_lock():
        lock.close()
        print("The Factory isn't running now. The request is saved, and work starts when `factory run` does.")


def answer(args):
    task = store.get(args.task)
    if not task:
        sys.exit(f"There is no task {args.task}.")
    if not task["question"]:
        sys.exit(f"Task {args.task} isn't waiting on a question.")
    text = words(args.answer).strip()
    if not text and [s["kind"] for s in store.steps(args.task) if s["kind"] in ("question", "stopped")][-1] == "question":
        sys.exit("The builder asked this question, so it needs an answer in words.")
    store.update(args.task, answer=text)
    print(f"Saved. Task {args.task} carries on.")


def show(args):
    if not args.task:
        for t in store.tasks():
            print(f"{t['id']}  {t['state']:<10} {t['pr'] or '-'}  {t['request'].strip().splitlines()[0][:80]}")
        return
    task = store.get(args.task)
    if not task:
        sys.exit(f"There is no task {args.task}.")
    print(f"Task {task['id']}: {task['state']}. {task['pr']}\nBuilder {task['builder']}, reviewer {task['reviewer']}, {task['repo']}")
    for s in store.steps(args.task):
        print(f"\n[{datetime.fromtimestamp(s['at']):%m-%d %H:%M:%S}] {s['kind']}\n{s['text']}")


def models(args):
    for name, label in t3.models():
        print(f"{name}  ({label})")


def main():
    parser = argparse.ArgumentParser(
        prog="factory", formatter_class=argparse.RawDescriptionHelpFormatter,
        description=(files("factory") / "page.md").read_text(), epilog=HELP, usage="factory <command> [options]",
    )  # fmt: skip
    commands = parser.add_subparsers(prog="factory", metavar="", required=True, help=argparse.SUPPRESS)

    p = commands.add_parser("start", description="Saves a request and prints its task id.")
    p.add_argument("request", help="the request in the person's words, or - to read it from stdin")
    p.add_argument("--builder", metavar="PROVIDER:MODEL", help="the model that builds it (default: the one saved on the Factory page)")
    p.add_argument("--reviewer", metavar="PROVIDER:MODEL", help="the model that compares the result with the request (default: the same)")
    p.add_argument("--repo", default=".", help="a folder in the project (default: this one)")
    p.add_argument("--base", default="", help="the branch the pull request goes into (default: the project's default branch)")
    p.add_argument("--tests", default="", help="the test command (default: the builder finds the project's own)")
    p.add_argument("--chat", default=t3.this_chat(), help="the T3 Code chat that questions go to (default: this one)")
    p.set_defaults(do=start)

    p = commands.add_parser("answer", description="Answers the question a task is waiting on. The answer goes to the builder.")
    p.add_argument("task")
    p.add_argument("answer", nargs="?", default="", help="the answer, or - to read it from stdin; with none, a stopped task tries again")
    p.set_defaults(do=answer)

    p = commands.add_parser("show", description="Prints every step of a task, or a line for each task.")
    p.add_argument("task", nargs="?")
    p.set_defaults(do=show)

    p = commands.add_parser("models", description="Prints the models T3 Code offers here, as PROVIDER:MODEL.")
    p.set_defaults(do=models)

    p = commands.add_parser("run", description="Runs the tasks and shows Agent Trace at http://127.0.0.1:PORT.")
    p.add_argument("--port", type=int, default=3790)
    p.set_defaults(do=page.serve)

    args = parser.parse_args()
    args.do(args)

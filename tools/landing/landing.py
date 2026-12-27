#!/usr/bin/env python3
"""Moves main to a combination of waiting pull requests that passed the project's own ./check. See README.md.

GitHub remembers who is in line: a pull request is when it has the label. Nothing else is saved, so Landing can be
killed at any point and starts over from there.
"""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

LABEL = "ready to land"  # a project uses Landing if it has this label, which is also how the Factory knows
HOME = Path(os.environ.get("LANDING_HOME") or Path.home() / ".local/share/landing")  # a copy of each project, and the log
LOOK_SECONDS = 30
LIMIT_MINUTES = 15  # for one run of ./check
TRIES = 3  # errors in a row before the waiting pull requests hear of it

errors, passed, said = {}, set(), {}  # errors in a row by project, commits that passed, the last line by project


def run(*command, cwd=None, text=None):
    try:
        done = subprocess.run(command, cwd=cwd, input=text, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{' '.join(command)}: no answer in 10 minutes") from None
    if done.returncode:
        raise RuntimeError(f"{' '.join(command)}: {(done.stderr or done.stdout).strip()[-2000:]}")
    return done.stdout.strip()


def git(copy, *args):
    return run("git", "-c", "core.hooksPath=/dev/null", *args, cwd=copy)  # a hook could be one that a check installed


def name(copy):
    return "/".join(copy.parts[-2:])


def gh(copy, *args, text=None):
    return run("gh", *args, "--repo", name(copy), text=text)


def copies():
    return [folder.parent for folder in sorted(HOME.glob("*/*/.git"))]


def say(copy, text):
    if said.get(copy) != text:
        said[copy] = text
        line = f"{datetime.now():%m-%d %H:%M} {name(copy)}: {text}"
        print(line, flush=True)
        with open(HOME / "log", "a") as log:
            log.write(f"{line}\n")


def in_line(copy):
    """Every pull request with the label, oldest first. Without gh's own filter, which searches and can be behind."""
    fields = "number,title,url,headRefOid,headRefName,baseRefName,isCrossRepository,labels"
    found = json.loads(gh(copy, "pr", "list", "--limit", "500", "--json", fields))
    return sorted((pr for pr in found if LABEL in [label["name"] for label in pr["labels"]]), key=lambda pr: pr["number"])


def numbers(prs):
    return ", ".join(f"#{pr['number']}" for pr in prs)


def turn(copy):
    if not (prs := in_line(copy)):
        return
    try:
        for pr in [pr for pr in prs if pr["isCrossRepository"]]:
            send_back(copy, pr, "It comes from a fork, where somebody else can change it after your yes.")
        land(copy, [pr for pr in prs if not pr["isCrossRepository"]])
    except Exception as error:
        errors[copy] = errors.get(copy, 0) + 1
        if errors[copy] < TRIES:
            raise
        for pr in in_line(copy):
            send_back(copy, pr, f"Nothing can land here now. The same step went wrong {TRIES} times in a row:\n\n{error}")
    errors[copy] = 0


def land(copy, prs):
    """Move main to these on top of it, if that passes. If it doesn't, try each alone, and send back the one that fails."""
    main, group = combine(copy, prs)
    if not group:
        return
    tip = git(copy, "rev-parse", "HEAD")
    say(copy, f"checking {numbers(group)} on top of {main[:7]}")
    log, hung = check(copy, tip)
    if log and not hung:
        log, hung = check(copy, tip)
        if not log:
            say(copy, f"{numbers(group)} failed once and then passed")
    if log and len(group) > 1:
        say(copy, f"{numbers(group)} can't land together, so one at a time")
        for pr in group:
            land(copy, [pr])
        return
    why = log and explain(copy, group[0], main, hung)
    git(copy, "fetch", "--prune", "origin")
    now = [(pr["number"], pr["headRefOid"]) for pr in in_line(copy)]
    if git(copy, "rev-parse", "origin/HEAD") != main or any((pr["number"], pr["headRefOid"]) not in now for pr in group):
        return say(copy, f"main or one of {numbers(group)} changed during the check, so it starts over")
    if log:
        return send_back(copy, group[0], why, log)
    base = main_branch(copy)
    for pr in group:
        if pr["baseRefName"] != base:  # before main moves, or GitHub keeps it open and refuses this
            gh(copy, "pr", "edit", str(pr["number"]), "--base", base)
    git(copy, "push", "origin", f"{tip}:refs/heads/{base}")  # git refuses if main has moved
    say(copy, f"landed {numbers(group)}, {base} is now {tip[:7]}")


def main_branch(copy):
    return git(copy, "rev-parse", "--abbrev-ref", "origin/HEAD").removeprefix("origin/")


def combine(copy, prs):
    """Put pull requests on top of the newest main. Returns that main and the ones that are in.

    One built on another branch goes in once that branch is in, and waits until then. One that clashes with main is sent
    back. One that clashes with another in line is left out: after that one lands, it clashes with main.
    """
    end_check()
    for lock in (copy / ".git").rglob("*.lock"):  # left by a git that was killed
        lock.unlink()
    git(copy, "fetch", "--prune", "origin")
    main = git(copy, "rev-parse", "origin/HEAD")
    put(copy, main)
    group, left = [], list(prs)
    while pr := next((pr for pr in left if contains(copy, f"origin/{pr['baseRefName']}")), None):
        left.remove(pr)
        title = f"Merge pull request #{pr['number']} from {name(copy).split('/')[0]}/{pr['headRefName']}"
        try:
            git(copy, "merge", "--no-ff", "-m", title, "-m", pr["title"], pr["headRefOid"])
            group.append(pr)
        except RuntimeError:
            files = git(copy, "diff", "--name-only", "--diff-filter=U").splitlines()
            if not files:
                raise
            git(copy, "merge", "--abort")
            if not group:
                send_back(copy, pr, clash(files, came_in(copy, pr, main, files)))
    return main, group


def contains(copy, branch):
    return git(copy, "merge-base", "HEAD", branch) == git(copy, "rev-parse", branch)


def put(copy, commit):
    git(copy, "checkout", "--force", "--detach", commit)
    git(copy, "clean", "-ffdx")


def check(copy, commit):
    """Run ./check on a commit. Returns the end of its log and whether it was still running at the limit, or ("", False)."""
    if commit in passed:
        return "", False
    put(copy, commit)
    with tempfile.TemporaryFile("w+", errors="replace") as file:
        process = subprocess.Popen(
            [*in_unit(), "bash", "-lc", "./check"], cwd=copy, start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=file, stderr=subprocess.STDOUT,
        )  # fmt: skip
        try:
            process.wait(LIMIT_MINUTES * 60)
        except subprocess.TimeoutExpired:
            pass
        finally:
            code = process.poll()
            end_check(process)
        if code == 0:
            passed.add(commit)
            return "", False
        file.seek(0)
        end = "\n".join(file.read().splitlines()[-60:])[-8000:]
    return f"{end}\n[{'still running, stopped' if code is None else f'exit {code}'}]", code is None


def unit():
    """On Linux, what a check starts stays in this unit, so all of it can be ended. Another Landing, as in a test, has another."""
    return f"landing-{hashlib.sha256(str(HOME).encode()).hexdigest()[:8]}.scope"


def in_unit():
    command = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "-p", "KillSignal=SIGKILL"]
    works = shutil.which("systemd-run") and subprocess.run([*command, "true"], capture_output=True).returncode == 0
    return [*command, f"--unit={unit()}"] if works else []


def end_check(process=None):
    """End everything a check started, also one from before Landing was killed."""
    if process:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):  # nothing left in it; a Mac says it the second way
            pass
        process.wait()
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "stop", unit()], capture_output=True)


def explain(copy, pr, main, hung):
    if hung:
        return f"With this change on top of main ({main[:7]}), `./check` was still running after {LIMIT_MINUTES} minutes and was stopped."
    fails = f"`./check` fails twice in a row with this change on top of main ({main[:7]})."
    if check(copy, main)[0]:
        return f"{fails} It fails on main without this change too, so the cause is there."
    news = came_in(copy, pr, main)
    if news and not check(copy, pr["headRefOid"])[0]:
        return f"{fails} The branch passes by itself, so it breaks together with something on main that it doesn't have yet:\n\n{news}"
    return f"{fails} Main passes without it, so the cause is in this change."


def clash(files, news):
    listed = "\n".join(f"- {file}" for file in files)
    return f"It conflicts with main in:\n\n{listed}\n\nWhat changed those on main since this branch last had it:\n\n{news}"


def came_in(copy, pr, main, files=()):
    """What main has and the branch doesn't, newest first. With files, only what changed those."""
    listed = git(copy, "log", "--first-parent", "-100", "--format=%h %s", f"{pr['headRefOid']}..{main}").splitlines()
    # One by one, because `git log -- FILES` can leave out a merge that did change them.
    changed = [line for line in listed if git(copy, "diff", "--name-only", f"{line.split()[0]}^1", line.split()[0], "--", *files)]
    return "\n".join(f"- {line}" for line in changed[:20])


def send_back(copy, pr, why, log=""):
    """Say why on the pull request, then take it out of the line. In that order, so that it can't leave unheard."""
    text = f"**Landing sent this back.** {why}"
    if log:
        text += f"\n\nMerging main into the branch gives what was checked. The end of the log:\n\n~~~\n{log}\n~~~"
    text += f"\n\nIt is out of the line now. The next `factory ship` puts it back, or `landing add {pr['url']}` if the Factory didn't build it."
    gh(copy, "pr", "comment", str(pr["number"]), "--body-file", "-", text=text)
    gh(copy, "pr", "edit", str(pr["number"]), "--remove-label", LABEL)
    say(copy, f"sent back #{pr['number']}: {why.splitlines()[0]}")


# The command


def turn_on(args):
    slug = json.loads(run("gh", "repo", "view", "--json", "nameWithOwner", cwd=args.folder))["nameWithOwner"]
    copy = HOME / slug
    if not copy.exists():
        run("gh", "repo", "clone", slug, str(copy))
    if not os.access(copy / "check", os.X_OK):
        shutil.rmtree(copy)
        sys.exit(f"{slug} has no ./check on its main branch, and that is what Landing runs.")
    gh(copy, "label", "create", LABEL, "--force", "--color", "0e8a16", "--description", "Landing takes it to main once it passes ./check")
    print(f"Landing is on for {slug}.")


def turn_off(args):
    slug = json.loads(run("gh", "repo", "view", "--json", "nameWithOwner", cwd=args.folder))["nameWithOwner"]
    if LABEL in run("gh", "label", "list", "--limit", "1000", "--repo", slug):
        run("gh", "label", "delete", LABEL, "--yes", "--repo", slug)
    shutil.rmtree(HOME / slug, ignore_errors=True)
    print(f"Landing is off for {slug}, and nothing is in line there.")


def add(args):
    print(run("gh", "pr", "edit", args.pull_request, "--add-label", LABEL), "is in line.")


def drop(args):
    print(run("gh", "pr", "edit", args.pull_request, "--remove-label", LABEL), "is out of the line.")


def show(args):
    for copy in copies():
        print(name(copy), "" if (prs := in_line(copy)) else " nothing in line", sep="")
        for pr in prs:
            on = "" if pr["baseRefName"] == main_branch(copy) else f", goes in after {pr['baseRefName']}"
            print(f"  #{pr['number']} {pr['title']} ({pr['headRefName']}{on})")
    if (HOME / "log").exists():
        print("\nLately:", *(HOME / "log").read_text().splitlines()[-15:], sep="\n")


def work(args):
    HOME.mkdir(parents=True, exist_ok=True)
    lock = open(HOME / "running.lock", "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("Landing is already running.")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # so that a stop also ends the check
    print("Landing is running.", flush=True)
    while True:
        for copy in copies():
            try:
                turn(copy)
            except Exception as error:  # noqa: BLE001 - whatever it is, the other projects go on
                say(copy, f"trying again after an error: {error}")
        time.sleep(LOOK_SECONDS)


def main():
    parser = argparse.ArgumentParser(prog="landing", description=(
        "Takes finished pull requests to main: all that wait, on top of the newest main, once that combination passes "
        f"the project's own ./check. A pull request is in line when it has the label `{LABEL}`."
    ))  # fmt: skip
    commands = parser.add_subparsers(metavar="command", required=True)
    for command, do, help in (
        ("add", add, "puts a pull request in line"),
        ("drop", drop, "takes one out of the line"),
        ("show", show, "prints who is in line in each project, and what happened lately"),
        ("on", turn_on, "starts landing a project's pull requests, which is the person's choice to make"),
        ("off", turn_off, "stops that"),
        ("run", work, "lands what is in line until it is stopped"),
    ):
        p = commands.add_parser(command, help=help, description=f"{help[0].upper()}{help[1:]}.")
        p.set_defaults(do=do)
        if command in ("add", "drop"):
            p.add_argument("pull_request", help="its address, or its number from inside the project")
        if command in ("on", "off"):
            p.add_argument("folder", nargs="?", default=".", help="a folder in the project (default: this one)")
    args = parser.parse_args()
    try:
        args.do(args)
    except RuntimeError as error:  # git or GitHub said no, and this is what it said
        sys.exit(str(error))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Moves main to a combination of waiting pull requests that passed the project's own ./check. See README.md.

GitHub remembers who is in line: a pull request is when it has the label. Nothing else has to be saved, so Landing
can be killed at any point and starts over from there.
"""

import argparse
import contextlib
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

LABEL = "ready to land"  # a project uses Landing if it has this label, which is also how the Factory knows
HOME = Path(os.environ.get("LANDING_HOME") or Path.home() / ".local/share/landing")  # a copy of each project, and what happened
LOOK_SECONDS = 30
CANT_TELL = 75  # what ./check ends with if it couldn't tell. EX_TEMPFAIL, the usual code for "try again later"
AGAIN_MINUTES = 5  # until the next try after that
TRIES = 3  # errors in a row before the waiting pull requests hear of it

errors, passed, said = {}, set(), {}  # errors in a row by project, commits that passed, the last line by project
again = {}  # when a project gets its next turn, if its check couldn't tell


class CantTell(Exception):
    """./check couldn't tell whether the commit is good, and this is the last line it printed."""


class Changed(Exception):
    """One of the pull requests that a check runs for isn't in line any more as it was."""


def run(*command, cwd=None, text=None):
    done = subprocess.run(command, cwd=cwd, input=text, capture_output=True, text=True, timeout=600)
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


def opened(copy):
    """Every open pull request, oldest first. All of them, because gh's filter on labels searches and can be behind."""
    fields = "number,title,url,headRefOid,headRefName,baseRefName,isCrossRepository,labels"
    prs = json.loads(gh(copy, "pr", "list", "--limit", "500", "--json", fields))
    return sorted(prs, key=lambda pr: pr["number"])


def in_line(copy):
    return [pr for pr in opened(copy) if LABEL in [label["name"] for label in pr["labels"]]]


def still_in_line(copy, group):
    now = {(pr["number"], pr["headRefOid"]) for pr in in_line(copy)}
    return all((pr["number"], pr["headRefOid"]) in now for pr in group)


def github_says(copy, pr):
    """Why the checks that GitHub runs on a pull request keep it waiting, or ""."""
    try:
        found = {check["bucket"] for check in json.loads(gh(copy, "pr", "checks", str(pr["number"]), "--json", "bucket"))}
    except RuntimeError as error:
        if "no checks reported" in str(error):
            return ""
        raise
    return "checks failed on GitHub" if found & {"fail", "cancel"} else "checks still run on GitHub" if "pending" in found else ""


def numbers(prs):
    return ", ".join(f"#{pr['number']}" for pr in prs)


def turn(copy):
    if time.monotonic() < again.get(copy, 0) or not (prs := in_line(copy)):
        return
    try:
        for pr in [pr for pr in prs if pr["isCrossRepository"]]:
            send_back(copy, pr, "It comes from a fork, where somebody else can change it after your yes.")
        land(copy, [pr for pr in prs if not pr["isCrossRepository"]])
    except CantTell as reason:
        again[copy] = time.monotonic() + AGAIN_MINUTES * 60
        say(copy, f"./check couldn't tell, so it runs again in {AGAIN_MINUTES} minutes: {reason}")
    except Changed:
        say(copy, "stopped the check, because what it ran for was changed, closed or taken out of the line")
    except Exception as error:
        errors[copy] = errors.get(copy, 0) + 1
        if errors[copy] < TRIES:
            raise
        for pr in in_line(copy):
            send_back(copy, pr, f"Nothing can land here now. The same step went wrong {TRIES} times in a row.", str(error))
    errors[copy] = 0


def land(copy, prs):
    """Move main to these on top of it, if that passes. If it doesn't, try each alone, and send back the one that fails."""
    main, group = combine(copy, prs)
    if not group:
        return
    tip = git(copy, "rev-parse", "HEAD")
    say(copy, f"checking {numbers(group)} on top of {main[:7]}")
    log = check(copy, tip, group)
    if log:
        say(copy, f"checking {numbers(group)} again, because it failed")
        log = check(copy, tip, group)
        if not log:
            say(copy, f"{numbers(group)} failed once and then passed")
    if log and len(group) > 1:
        say(copy, f"{numbers(group)} can't land together, so one at a time")
        for pr in group:
            land(copy, [pr])
        return
    why = log and explain(copy, group[0], main)
    git(copy, "fetch", "--prune", "origin")
    same = git(copy, "rev-parse", "origin/HEAD") == main and still_in_line(copy, group)
    if not same or any(github_says(copy, pr) for pr in group):  # GitHub's checks can take a moment to appear
        return say(copy, f"main or one of {numbers(group)} changed during the check, so it starts over")
    if log:
        return send_back(copy, group[0], why, log)
    base = git(copy, "rev-parse", "--abbrev-ref", "origin/HEAD").removeprefix("origin/")
    for pr in group:
        if pr["baseRefName"] != base:  # before main moves, or GitHub keeps it open and refuses this
            gh(copy, "pr", "edit", str(pr["number"]), "--base", base)
    git(copy, "push", "origin", f"{tip}:refs/heads/{base}")  # git refuses if main has moved
    say(copy, f"landed {numbers(group)}, {base} is now {tip[:7]}")


def combine(copy, prs):
    """Put pull requests on top of the newest main. Returns that main and the ones that are in."""
    for lock in (copy / ".git").rglob("*.lock"):  # left by a git that was killed
        lock.unlink()
    others = [pr for pr in opened(copy) if not pr["isCrossRepository"]]
    git(copy, "fetch", "--prune", "origin")
    main = git(copy, "rev-parse", "origin/HEAD")
    put(copy, main)
    group, left = [], [pr for pr in prs if not github_says(copy, pr)]
    while pr := next((pr for pr in left if not built_on(copy, pr, others)), None):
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
            if group:  # if it still clashes once those have landed, it hears it then
                say(copy, f"waiting: #{pr['number']}, which clashes with main or what goes in before it: {numbers(group)}")
            else:
                listed, news = "\n".join(f"- {file}" for file in files), came_in(copy, pr, main, files)
                send_back(copy, pr, f"It conflicts with main in:\n\n{listed}\n\nWhat changed those on main since this branch last had it:\n\n{news}")
    if left:
        say(copy, "waiting: " + ", ".join(f"#{pr['number']} for {built_on(copy, pr, others)}" for pr in left))
    return main, group


def lacks(copy, *commits):
    """Whether the combination so far misses any of these."""
    return bool(git(copy, "rev-list", "-1", *commits, "--not", "HEAD"))


def built_on(copy, pr, others):
    """What this pull request has to wait for, or "": an open one with some of the same commits, or the branch it goes into.

    Not if it is the base of that one, which then has all of it or goes into its branch. The branch alone wouldn't do,
    because a push that failed halfway can leave the one on top aimed at main.
    """
    for other in others:
        shared = git(copy, "merge-base", "--all", pr["headRefOid"], other["headRefOid"]).split()
        base = pr["headRefOid"] in shared or other["baseRefName"] == pr["headRefName"]
        if not base and lacks(copy, *shared):
            return f"#{other['number']}"
    return pr["baseRefName"] if lacks(copy, f"origin/{pr['baseRefName']}") else ""


def put(copy, commit):
    git(copy, "checkout", "--force", "--detach", commit)
    git(copy, "clean", "-ffdx")


def groups(pid):
    """The process groups of a process and of all it started. A browser that a test opens has its own."""
    found, rows = {pid}, [[int(word) for word in row.split()] for row in run("ps", "-A", "-o", "pid=", "-o", "ppid=", "-o", "pgid=").splitlines()]
    while more := {row[0] for row in rows if row[1] in found} - found:
        found |= more
    return {pid} | {row[2] for row in rows if row[0] in found}


def check(copy, commit, group):
    """Run ./check on a commit, for these pull requests. Returns its log, or "" if it passed.

    Raises CantTell if the check says so, and Changed if one of them leaves the line. Both end the project's turn.
    """
    if commit in passed:
        return ""
    put(copy, commit)
    with open(HOME / "output", "w+", errors="replace") as file:  # there for as long as the check runs
        output = {"stdin": subprocess.DEVNULL, "stdout": file, "stderr": subprocess.STDOUT}
        process = subprocess.Popen(["bash", "-lc", "./check"], cwd=copy, start_new_session=True, **output)
        try:
            while process.poll() is None:
                try:
                    process.wait(LOOK_SECONDS)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(RuntimeError, subprocess.TimeoutExpired):  # GitHub gave no answer
                        if not still_in_line(copy, group):
                            raise Changed from None
        finally:
            for started in groups(process.pid):
                with contextlib.suppress(ProcessLookupError, PermissionError):  # nothing left in it; a Mac says it the second way
                    os.killpg(started, signal.SIGKILL)
            code = process.wait()
            os.unlink(file.name)
        if code == 0:
            passed.add(commit)
            return ""
        file.seek(0)
        log = file.read()
        if code == CANT_TELL:
            raise CantTell((log.strip() or "it gave no reason").splitlines()[-1])
        return f"{log}\n[exit {code}]"


def explain(copy, pr, main):
    """What was seen. Whoever fixes it works out the rest."""
    say(copy, f"checking main alone, because #{pr['number']} failed twice")
    try:
        alone = "Main alone failed too, the one time it was checked." if check(copy, main, [pr]) else "Main alone passes."
    except CantTell:
        alone = "Whether main passes alone couldn't be told."
    return (f"With this change on top of main ({main[:7]}), `./check` failed twice. {alone} Merging main into the branch gives what was checked."
            f"\n\nWhat came into main since this branch last had it:\n\n{came_in(copy, pr, main) or 'Nothing.'}")  # fmt: skip


def came_in(copy, pr, main, files=()):
    """What main has and the branch doesn't, newest first. With files, only what changed those."""
    start = git(copy, "merge-base", pr["headRefOid"], main)  # with the branch itself in its place, git can leave out a merge
    return git(copy, "log", "--first-parent", "-20", "--format=- %h %s", f"{start}..{main}", "--", *files)


def log_of(url):
    return HOME / "logs" / "-".join(url.split("/")[-4:])


def send_back(copy, pr, why, log=""):
    """Say why on the pull request, then take it out of the line. In that order, so that it can't leave unheard.

    The log stays on this computer, because the pull request can be public.
    """
    text = f"**Landing sent this back.** {why}"
    if log:
        log_of(pr["url"]).parent.mkdir(exist_ok=True)
        log_of(pr["url"]).write_text(log)
        text += f"\n\n`landing show {pr['url']}` prints the log, on the computer where Landing runs."
    text += f"\n\nIt is out of the line now. The next `factory ship` puts it back, or `landing add {pr['url']}` if the Factory didn't build it."
    gh(copy, "pr", "comment", str(pr["number"]), "--body-file", "-", text=text)
    gh(copy, "pr", "edit", str(pr["number"]), "--remove-label", LABEL)
    say(copy, f"sent back #{pr['number']}")


# The command


def copy_of(folder):
    return HOME / run("gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner", cwd=folder)


def refusal(copy):
    """Why Landing can't push to the project's main branch, or ""."""
    query = """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { viewerPermission defaultBranchRef {
        rules(first: 100) { nodes { type } } branchProtectionRule { requiresApprovingReviews requiresStatusChecks } } } }"""
    owner, project = name(copy).split("/")
    answer = json.loads(run("gh", "api", "graphql", "-f", f"query={query}", "-f", f"owner={owner}", "-f", f"name={project}"))
    repo = answer["data"]["repository"]
    if repo["viewerPermission"] not in ("ADMIN", "MAINTAIN", "WRITE"):
        return f"You can't push to {name(copy)}, so what lands there is up to its owners."
    main = repo["defaultBranchRef"]
    rules = {rule["type"] for rule in main["rules"]["nodes"]}
    older = main["branchProtectionRule"] or {}  # branch protection, which isn't among the rules
    if rules & {"PULL_REQUEST", "REQUIRED_STATUS_CHECKS"} or any(older.values()):
        return f"Landing can't be used for {name(copy)}, because GitHub only lets its main branch change through a pull request or after checks of its own."
    return ""


def turn_on(args):
    copy = copy_of(args.folder)
    if why := refusal(copy):
        sys.exit(f"{why} Nothing changed.")
    if not copy.exists():
        run("gh", "repo", "clone", name(copy), str(copy))
    if not os.access(copy / "check", os.X_OK):
        shutil.rmtree(copy)
        sys.exit(f"{name(copy)} has no ./check on its main branch, and that is what Landing runs.")
    gh(copy, "label", "create", LABEL, "--force", "--color", "0e8a16", "--description", "Landing takes it to main once it passes ./check")
    print(f"Landing is on for {name(copy)}.")


def turn_off(args):
    copy = copy_of(args.folder)
    shutil.rmtree(copy, ignore_errors=True)
    gh(copy, "label", "delete", LABEL, "--yes")
    print(f"Landing is off for {name(copy)}, and nothing is in line there.")


def add(args):
    print(run("gh", "pr", "edit", args.pull_request, "--add-label", LABEL), "is in line.")


def drop(args):
    print(run("gh", "pr", "edit", args.pull_request, "--remove-label", LABEL), "is out of the line.")


def show(args):
    if args.pull_request:
        log = log_of(run("gh", "pr", "view", args.pull_request, "--json", "url", "--jq", ".url"))
        if not log.exists():
            sys.exit("Landing has no log of that pull request.")
        print(*log.read_text().splitlines()[-200:], f"\nThe whole log: {log}", sep="\n")
        return
    lately = (HOME / "log").read_text().splitlines() if (HOME / "log").exists() else []
    for copy in copies():
        print(f"{name(copy)}, in line:")
        for pr in in_line(copy):
            print(f"  #{pr['number']} {pr['title']} ({pr['headRefName']})", github_says(copy, pr))
        lines = [line for line in lately if f" {name(copy)}: " in line][-10:]
        if lines and ": checking " in lines[-1] and (HOME / "output").exists():
            lines.append(f"That check is still running, and its output so far is in {HOME / 'output'}. Taking a pull request it runs for out of the line stops it.")
        print("lately:", *lines, "", sep="\n  ")


def work(args):
    HOME.mkdir(parents=True, exist_ok=True)
    lock = open(HOME / "running.lock", "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("Landing is already running.")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # so that a stop also ends the check
    while True:
        for copy in copies():
            try:
                turn(copy)
            except Exception as error:  # noqa: BLE001 - whatever it is, the other projects go on
                say(copy, f"trying again after an error: {error}")
        time.sleep(LOOK_SECONDS)


def main():
    about = f"Takes finished pull requests to main once they pass ./check together. One is in line when it has the label `{LABEL}`. "
    about += f"A ./check that couldn't tell exits with {CANT_TELL} and its reason as the last line, and runs again later."
    parser = argparse.ArgumentParser(prog="landing", description=about)
    commands = parser.add_subparsers(metavar="command", required=True)
    for command, do, help in (
        ("add", add, "puts a pull request in line"),
        ("drop", drop, "takes one out of the line"),
        ("show", show, "prints who is in line in each project and what happened lately, or why one was sent back"),
        ("on", turn_on, "starts landing a project's pull requests; a chat can do this by itself, and tells the person that it did"),
        ("off", turn_off, "stops that"),
        ("run", work, "lands what is in line until it is stopped"),
    ):
        p = commands.add_parser(command, help=help, description=f"{help[0].upper()}{help[1:]}.")
        p.set_defaults(do=do)
        if command in ("add", "drop", "show"):
            help = "its address, or its number from inside the project"
            p.add_argument("pull_request", nargs="?" if command == "show" else None, help=help)
        if command in ("on", "off"):
            p.add_argument("folder", nargs="?", default=".", help="a folder in the project (default: this one)")
    args = parser.parse_args()
    try:
        args.do(args)
    except (RuntimeError, subprocess.TimeoutExpired) as error:  # git or GitHub said no, and this is what it said
        sys.exit(str(error))


if __name__ == "__main__":
    main()

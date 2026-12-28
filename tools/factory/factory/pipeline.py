"""What happens to a task, one move at a time.

The state in the task's row picks the move, and each move does one thing and saves the next state, so a restart carries on
from the row. states.py has the states and who has the task in each.
"""

import contextlib
import json
import os
import signal
import subprocess
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from . import github, guard, store, t3, words
from .states import OPEN, OVER

POLL_SECONDS = int(os.environ.get("FACTORY_POLL") or 60)  # between looks at a pull request
LONG_TEST_MINUTES = 30  # a test run before the chat hears about it
AFTER_MERGE_START_MINUTES = 10  # after a merge with nothing started
AFTER_MERGE_MAX_MINUTES = 120  # after a merge before the task ends anyway
IN_LINE_MINUTES = 60  # in line for Landing before the chat hears that nothing happened

test_runs = set()
test_runs_lock = threading.Lock()


def work():
    """Keep a thread going for every task that isn't over."""
    running = {}
    while True:
        for task in store.tasks():
            alive = task["id"] in running and running[task["id"]].is_alive()
            if task["state"] not in OVER and not alive:
                running[task["id"]] = threading.Thread(target=run, args=(task["id"],), daemon=True)
                running[task["id"]].start()
        time.sleep(2)


def run(task_id):
    failures, check_old = 0, True
    while (task := store.get(task_id))["state"] not in OVER:
        try:
            if check_old:
                finish_old(task)
                check_old = False
            move(task)
            failures = 0
        except Exception as error:  # noqa: BLE001 - whatever it is, it is saved and the chat is told
            if store.get(task_id)["state"] != task["state"]:  # the chat cancelled or fixed it meanwhile
                continue
            failures, check_old = failures + 1, True
            last = store.steps(task_id)[-1]
            if (last["kind"], last["text"]) != ("error", str(error)):
                store.step(task_id, "error", str(error))
            # A look at a pull request repeats anyway, so a short network failure there is no news.
            following = task["state"] in (*OPEN, "checking")
            tries = 1 if isinstance(error, t3.RunFailed) else 30 if following else 3
            if not task["question"] and failures >= tries:
                failures = 0
                ask_chat(task, str(error), kind="stopped")
            else:
                wait_to_look()
    if task["state"] == "closed":
        for role in ("builder", "reviewer"):
            if thread := thread_of(task, role):
                t3.settle(thread)


def wait_to_look(sooner=lambda: False):
    for _ in range(max(1, POLL_SECONDS // 2)):
        time.sleep(2)
        if sooner():
            return


def finish_old(task):
    """Nothing new starts on a task while an agent from before a restart or an error is still at work on it."""
    if thread := unfinished(task):
        t3.wait_until_idle(thread)


def unfinished(task):
    """The thread of the agent that was given something and has no result yet, or ""."""
    turns = [s for s in store.steps(task["id"]) if s["kind"] in ("to builder", "from builder", "to reviewer", "from reviewer")]
    if not turns or turns[-1]["kind"].startswith("from"):
        return ""
    return thread_of(task, turns[-1]["kind"].removeprefix("to "))


def thread_of(task, role):
    """The builder's or the reviewer's thread, or "". The task has it saved only after that agent's first result."""
    if role == "builder":
        return task["thread"] or t3.find(task["repo"], build_title(task))
    return task["review_thread"] or t3.find(task["repo"], review_title(task))


def move(task):
    does = {
        "queued": start, "building": build, "testing": test, "reviewing": review, "waiting": wait_for_chat,
        "shipping": deliver, "checking": after_merge, **dict.fromkeys(OPEN, follow),
    }  # fmt: skip
    does[task["state"]](task)


def branch_of(task):
    return f"factory/{task['id']}"


def build_title(task):
    return f"Factory {task['id']}: build"


def review_title(task):
    return f"Factory {task['id']}: review"


def start(task):
    github.git(task["repo"], "fetch", "origin", task["base"])
    try:
        lands = github.lands(task["repo"])
    except RuntimeError:  # GitHub can't say, and then the full check runs before the review
        lands = False
    todo = words.build(task["request"], task["conversation"], task["chat"], branch_of(task), f"origin/{task['base']}", lands)
    store.update(task["id"], state="building", quick=int(lands), todo=f"{todo}\n\n{task['todo']}".strip())


# Building: the builder, the tests, the advisory reviewer.


def ask_agent(task, role, message, schema, no_tool, **new):
    guard.attach(task["repo"])  # before the agent starts, because T3 Code makes its copy and starts it in one go
    thread, result = t3.ask(task["repo"], message, schema, **new)
    for _ in range(3):
        if result:
            break
        store.step(task["id"], "note", f"The {role} used its provider's own question tool. Told: {no_tool}")
        store.check_open(task["id"])
        thread, result = t3.ask(task["repo"], no_tool, schema, thread=thread)
    if not result:
        raise RuntimeError(f"the {role} kept using its provider's own question tool")
    return thread, result


def ask_builder(task):
    thread, message = thread_of(task, "builder"), task["todo"]
    if task["pr"] and task["worktree"] and not task["sent"]:
        github.leave_line(task["pr"])  # what is about to change shouldn't land as it is
        github.git(task["worktree"], "fetch", "origin", task["base"], branch_of(task))
        github.git(task["worktree"], "merge", "--ff-only", f"origin/{branch_of(task)}")
    if task["sent"] and thread:
        message = words.no_result(message)  # whole, because it may never have arrived
    store.check_open(task["id"])
    if not thread:
        message = store.pages() + message
    store.step(task["id"], "to builder", message, model=task["builder"], effort=task["builder_effort"])
    store.update(task["id"], sent=1)
    new = {"thread": thread} if thread else {
        "model": task["builder"], "effort": task["builder_effort"], "title": build_title(task),
        "base": f"origin/{task['base']}", "branch": branch_of(task),
    }  # fmt: skip
    thread, result = ask_agent(task, "builder", message, words.BUILDER_RESULT, words.BUILDER_NO_TOOL, **new)
    if not task["worktree"]:
        store.update(task["id"], thread=thread, worktree=t3.folder(thread))
    t3.settle(thread)
    store.step(task["id"], "from builder", result["text"], model=task["builder"], effort=task["builder_effort"], thread=thread, **result)
    return result


def build(task):
    if not task["todo"]:  # e.g. a task from before advisory reviews
        return ask_chat(task, "The task has no pending work and no pull request. Use `factory fix` or `factory ship`.", kind="stopped")
    turns = [s for s in store.steps(task["id"]) if s["kind"] in ("to builder", "from builder")]
    # The builder may be done already, when the Factory was stopped right after it.
    done = task["sent"] and turns[-1]["kind"] == "from builder"
    result = turns[-1]["data"] if done else ask_builder(task)
    if result["status"] == "question":
        return ask_chat(task, result["text"])
    store.update(task["id"], state="testing")


def test(task):
    """Run the project's tests on what is committed, unless they already ran on it since the builder's last turn."""
    folder, built, ran = task["worktree"], last_step(task, "from builder"), last_step(task, "tests")
    result = built["data"]
    if status := github.git(folder, "status", "--porcelain"):
        return store.update(task["id"], todo=words.uncommitted(status), sent=0, state="building")
    if not github.git(folder, "rev-list", f"origin/{task['base']}..HEAD"):
        return ask_chat(task, f"The builder finished without changing anything. It said:\n\n{result['text']}")
    if task["pr"] and github.head(folder) == task["reviewed_commit"]:
        return ask_chat(task, f"The builder made no new commits. It said:\n\n{result['text']}")
    if not (ran and ran["id"] > built["id"] and ran["data"].get("commit") == github.head(folder)):
        run_tests(task, task["tests"] or result["tests"])
    store.update(task["id"], state="reviewing")


def run_tests(task, command):
    if not command:
        text = "The project has no tests."
        return store.step(task["id"], "tests", text, command="", passed=None)
    commit = github.head(task["worktree"])
    store.check_open(task["id"])
    with tempfile.NamedTemporaryFile("w+", errors="replace", prefix=f"factory-{task['id']}-", suffix=".log") as file:
        with test_runs_lock:
            started_at = time.time()
            process = subprocess.Popen(
                ["bash", "-lc", command], cwd=task["worktree"], start_new_session=True,
                stdin=subprocess.DEVNULL, stdout=file, stderr=subprocess.STDOUT,
            )  # fmt: skip
            test_runs.add(process)
        try:
            tell_at = time.monotonic() + LONG_TEST_MINUTES * 60
            while process.returncode is None:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=1)
                finished_at = time.time()
                store.check_open(task["id"])
                if process.returncode is None and time.monotonic() > tell_at:
                    news = words.long_tests(command, LONG_TEST_MINUTES, file.name, process.pid)
                    try:
                        tell_chat(task, news)
                        store.step(task["id"], "note", news)
                        tell_at = float("inf")
                    except RuntimeError:  # T3 Code can't be reached, which is no reason to end the run
                        tell_at = time.monotonic() + POLL_SECONDS
        finally:
            with test_runs_lock:
                stop_group(process)  # also what the tests left running
                test_runs.remove(process)
        file.seek(0)
        output = file.read()
    ending = "passed" if process.returncode == 0 else f"FAILED, exit {process.returncode}"
    text = f"`{command}` {ending}\n\n{output[-20000:].strip()}"
    store.step(
        task["id"], "tests", text, command=command, passed=process.returncode == 0, ending=ending,
        started_at=started_at, finished_at=finished_at, commit=commit,
    )  # fmt: skip


def stop_group(process):
    with contextlib.suppress(ProcessLookupError, PermissionError):  # nothing left in it; a Mac says it the second way
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def stop_tests():
    """For when the Factory stops, because nothing would read their result."""
    test_runs_lock.acquire()  # and never released, so none starts and none cut short here is saved as failed
    for process in test_runs:
        stop_group(process)


def tests_summary(task):
    tests = last_step(task, "tests")
    if not tests or not tests["data"].get("command"):
        return tests["text"] if tests else "No tests run."
    line = f"`{tests['data']['command']}` {tests['data']['ending']}"
    if tests["data"]["passed"] is False:
        output = tests["text"].partition("\n\n")[2].replace(f"{task['worktree']}/", "")
        tail = "\n".join(output.splitlines()[-30:])
        return f"{line}\n\n~~~\n{tail}\n~~~"
    return line


def format_findings(breaks, can_go):
    parts = []
    if breaks:
        parts.append("Breaks:\n" + "\n".join(f"- {b}" for b in breaks))
    if can_go:
        parts.append("Can go:\n" + "\n".join(f"- {c}" for c in can_go))
    return "\n\n".join(parts)


def review(task):
    """Have the reviewer look at the change, then send the report to the home chat."""
    lands = github.lands(task["repo"])  # before the reviewer, because an error here starts this over
    ran, builder_text = last_step(task, "tests"), last_step(task, "from builder")["text"]
    tests = ran["text"]
    # Only the builder was asked for quick tests. What `factory start --tests` named can be the full check.
    quick = lands and task["quick"] and not task["tests"] and ran["data"].get("command")
    commit = github.head(task["worktree"])
    existing = thread_of(task, "reviewer")
    review_worktree = task["review_worktree"] or (t3.folder(existing) if existing else "")
    has_copy = bool(existing and review_worktree and Path(review_worktree).exists())
    recheck = bool(has_copy and task["reviewed_commit"])
    if has_copy:
        github.sync_copy(review_worktree, commit)
        new = {"thread": existing}
        if recheck:
            directives = [s["text"] for s in store.steps(task["id"]) if s["kind"] == "answer" and s["text"]]  # empty is only "try again"
            message = words.recheck(directives[-1] if directives else "", task["reviewed_commit"], tests, builder_text, quick)
        else:  # first review was interrupted after T3 created its thread and branch
            message = words.review(task["request"], task["conversation"], task["chat"], f"origin/{task['base']}", tests, builder_text, quick)
    else:
        message = store.pages() + words.review(task["request"], task["conversation"], task["chat"], f"origin/{task['base']}", tests, builder_text, quick)
        branch = f"{branch_of(task)}-review"
        # The commit, not the branch name: T3 Code takes GitHub's copy of a pushed branch, which is the older one.
        new = {
            "model": task["reviewer"], "effort": task["reviewer_effort"], "title": review_title(task),
            "base": commit, "branch": branch,
        }  # fmt: skip
    store.check_open(task["id"])
    store.step(task["id"], "to reviewer", message, model=task["reviewer"], effort=task["reviewer_effort"], recheck=recheck)
    thread, result = ask_agent(task, "reviewer", message, words.REVIEWER_RESULT, words.REVIEWER_NO_TOOL, **new)
    review_worktree = review_worktree if has_copy else t3.folder(thread)
    store.update(task["id"], review_thread=thread, review_worktree=review_worktree, reviewed_commit=commit)
    t3.settle(thread)
    findings = format_findings(result["breaks"], result["can_go"])
    text = f"{result['summary']}\n\n{findings}" if findings else result["summary"]
    store.step(
        task["id"], "from reviewer", text,
        model=task["reviewer"], effort=task["reviewer_effort"], thread=thread, commit=commit, recheck=recheck, **result,
    )  # fmt: skip
    round_num = sum(s["kind"] == "from reviewer" for s in store.steps(task["id"]))
    diff_stat = github.diff_stat(task["worktree"], f"origin/{task['base']}")
    ask_chat(
        task,
        words.review_for_chat(task["id"], round_num, diff_stat, tests_summary(task), builder_text, result["breaks"], result["can_go"], lands),
        kind="review",
    )


# Home chat decisions: every review, question, or stop goes to the chat that asked.


def ask_chat(task, text, kind="question"):
    store.check_open(task["id"])
    store.step(task["id"], kind, text, state=task["state"])
    clear = {"todo": "", "sent": 0} if kind != "stopped" else {}
    store.update(task["id"], question=text, answer=None, decision="", state="waiting", **clear)


def wait_for_chat(task):
    steps = store.steps(task["id"])
    at = max(i for i, s in enumerate(steps) if s["kind"] in ("question", "review", "stopped"))
    asked = steps[at]
    if task["decision"]:
        decision, reply = task["decision"], task["answer"] or ""
        if decision == "ship":
            store.step(task["id"], "answer", reply, decision="ship", commit=task["reviewed_commit"])
            return store.update(task["id"], question="", answer=None, decision="", todo="", sent=0, state="shipping")
        store.step(task["id"], "answer", reply, decision=decision)
        was = asked["data"]["state"]
        todo, sent = task["todo"], task["sent"]
        if reply:
            todo = reply if task["thread"] else f"{reply}\n\n{todo}".strip()
            sent = 0
        if reply and was not in ("queued", "checking"):
            state = "building"
        elif was in OPEN:
            state = "following"  # the next look says which one it is now
        else:
            state = "testing" if was == "reviewing" else was  # which looks whether somebody changed the copy meanwhile
        return store.update(task["id"], question="", answer=None, decision="", todo=todo, sent=sent, state=state)
    if all(s["kind"] == "error" for s in steps[at + 1:]):  # not sent to the chat yet
        if task["chat"]:
            if asked["kind"] == "review":
                message = task["question"]
            elif asked["kind"] == "stopped":
                message = words.stopped_for_chat(task["id"], task["request"], task["question"])
            else:
                message = words.question_for_chat(task["id"], task["request"], task["question"])
            t3.tell(task["chat"], message + (others(task) if asked["kind"] == "review" else ""))
            store.step(task["id"], "note", "Sent to the chat that asked for the work.", chat=task["chat"])
        else:
            store.step(task["id"], "note", "No chat asked for this work, so it waits here.")
    if not task["pr"] or asked["data"]["state"] == "checking":
        return time.sleep(2)
    if github.look(task["pr"])["state"] != "OPEN":  # follow() records the ending
        return store.update(task["id"], question="", answer=None, decision="", todo="", sent=0, state="following")
    follow_base(task)
    wait_to_look(lambda: (now := store.get(task["id"]))["decision"] or now["state"] in OVER)


# The pull request.


def last_step(task, kind):
    return next((s for s in reversed(store.steps(task["id"])) if s["kind"] == kind), None)


def last_ship(task):
    return next((s for s in reversed(store.steps(task["id"])) if s["kind"] == "answer" and s["data"].get("decision") == "ship"), None)


def base_now(task):
    """The task's base, or the branch that went into if it was another build that has been merged."""
    base = task["base"]
    while base.startswith("factory/") and (into := github.merged_into(task["repo"], base)):
        base = into
    return base


def follow_base(task):
    """The task, going into the branch its base was merged into, if it was."""
    base = base_now(task)
    if base == task["base"]:
        return task
    github.git(task["repo"], "fetch", "origin", base)
    if task["pr"]:
        github.aim(task["pr"], base)
    store.update(task["id"], base=base)
    store.step(task["id"], "note", f"{task['base']} has been merged, so the pull request goes into {base}.")
    return store.get(task["id"])


def deliver(task):
    """Push what the home chat chose to ship, then open or update the pull request."""
    built = last_step(task, "from builder")
    shipped = last_ship(task)
    notes = shipped["text"].strip() if shipped else ""
    approved = shipped["data"].get("commit", "") if shipped else ""
    if task["pr"]:
        # First, because a merged or closed pull request may have no branch left to fetch.
        if github.look(task["pr"])["state"] != "OPEN":
            return store.update(task["id"], state="following")  # follow() records the ending
        github.leave_line(task["pr"])  # or what is pushed now would land without anybody saying so
        github.take_pushed(task["worktree"], branch_of(task))
    task = follow_base(task)
    if github.head(task["worktree"]) != approved:
        return store.update(task["id"], state="testing")
    store.check_open(task["id"])
    github.push(task["worktree"], branch_of(task))
    if task["pr"]:
        reply = update_comment(task, built, notes)
        github.comment(task["pr"], reply)
        store.step(task["id"], "reply", reply)
        return store.update(task["id"], state="following")
    title = built["data"]["title"] or task["request"].strip().splitlines()[0][:70]
    url = github.open_pull_request(task["worktree"], branch_of(task), task["base"], title, describe(task, built, notes))
    store.step(task["id"], "pull request", url)
    store.update(task["id"], pr=url)  # on its own, so that it is saved also if the chat has just cancelled
    store.update(task["id"], state="following")


def findings_since(steps):
    breaks = [b for r in steps for b in r["data"].get("breaks", [])]
    can_go = [c for r in steps for c in r["data"].get("can_go", [])]
    return format_findings(breaks, can_go)


def update_comment(task, built, notes):
    steps = store.steps(task["id"])
    last_sent = max((i for i, s in enumerate(steps) if s["kind"] in ("pull request", "reply")), default=-1)
    reviews = [s for s in steps[last_sent + 1:] if s["kind"] == "from reviewer"]
    parts = [notes or built["data"]["text"]]
    if findings := findings_since(reviews):
        parts.append("**Reviewer findings raised during review:**\n" + findings)
    return "\n\n".join(parts)


def describe(task, built, notes):
    reviews = [s for s in store.steps(task["id"]) if s["kind"] == "from reviewer"]
    latest = reviews[-1]
    sections = [built["data"]["text"]]
    if notes:
        sections.append(f"**Notes from the chat:**\n{notes}")
    sections.append(f"**Tests:** {tests_summary(task)}")
    sections.append(f"**Review:** {latest['data']['summary']}")
    if findings := findings_since(reviews):
        sections.append("**Reviewer findings raised during review:**\n" + findings)
    sections.append(f"Built by {task['builder']}, reviewed by {task['reviewer']}. Factory task {task['id']}.")
    return "\n\n".join(sections)


def follow(task):
    pr = github.look(task["pr"])
    if pr["state"] != "OPEN":
        state, left, news, too_late = pr["state"].lower(), left_behind(task, pr), "", False
        if state == "closed":
            news = words.closed(task["pr"]) + left
        elif (base := base_now(task)) != task["base"] and github.missing(task["repo"], pr["mergeCommit"]["oid"], base):
            news = words.merged_too_late(task["pr"], task["base"], base)
            left, too_late = f" {news}{left}", True
        elif pr["in_line"]:
            news = words.landed(task["pr"], base)
        if not last_step(task, state):  # it is there already if the chat couldn't be told the last time
            store.step(task["id"], state, f"The pull request was {state}.{left}")
        # After that step, so that of two builds that land together, at least one sees that the other is merged too.
        if state == "merged" and not too_late and (chats := other_chats(task)):
            if news or t3.title(task["chat"], if_open=True):  # this alone is no reason to bring back a settled chat
                news = f"{news or words.merged(task['pr'])}\n\n{words.other_chats(chats)}"
        if news:
            tell_chat(task, news)
        if state == "merged":
            github.drop_copy(task["repo"], task["worktree"])
            if task["review_worktree"]:
                github.drop_copy(task["repo"], task["review_worktree"], f"{branch_of(task)}-review")
            state = "checking"
        return store.update(task["id"], state=state)
    if follow_base(task) != task:
        return  # what `pr` says about conflicts was about the old base

    seen, news = json.loads(task["seen"]), []
    line = last_step(task, "line")  # what `factory ship` last said about it: that it can land, or is on hold
    if unheard(task, line):
        if line["data"]["hold"]:
            github.leave_line(task["pr"])
        elif github.lands(task["repo"]):
            store.check_open(task["id"])
            github.join_line(task["pr"])
            seen.append(f"joined {line['id']}")
        seen.append(f"line {line['id']}")
        store.update(task["id"], seen=json.dumps(seen))
        return  # and look again, because it is in line or out of it now

    def add(key, kind, text):
        seen.append(key)
        news.append(text)
        store.step(task["id"], kind, text)

    for c in github.comments(task["pr"]):
        if c["id"] not in seen:
            text = words.comment(c["who"], c["where"], c["text"])
            if c["trusted"]:
                add(c["id"], "comment", text)
            else:
                seen.append(c["id"])
                store.step(task["id"], "note", f"Not sent to the chat, from someone without access to the repo. {text}")
    if pr["failed"] and not pr["running"] and (key := f"checks {pr['headRefOid']}") not in seen:
        logs = [words.failed_check(c["name"], c["result"], github.failed_log(task["pr"], c)) for c in pr["failed"]]
        add(key, "failed check", "\n\n".join(logs))
    # Of one that is in line, Landing says on the pull request what it conflicts with.
    if pr["mergeable"] == "CONFLICTING" and not pr["in_line"] and (key := f"conflict {pr['headRefOid']} {pr['baseRefOid']}") not in seen:
        add(key, "conflict", words.conflict(f"origin/{task['base']}"))

    if news and task["chat"]:
        t3.tell(task["chat"], words.pr_news_for_chat(task["id"], task["pr"], "\n\n".join(news)))
        store.update(task["id"], seen=json.dumps(seen))

    if pr["in_line"] and line and time.time() - line["at"] > IN_LINE_MINUTES * 60 and (key := f"waits {line['id']}") not in seen:
        tell_chat(task, words.still_in_line(task["pr"], IN_LINE_MINUTES))
        seen.append(key)
    handed_over = line and f"joined {line['id']}" in seen  # also when Landing sent it back
    ready = pr["mergeable"] == "MERGEABLE" and not pr["running"] and not pr["failed"]
    tell = ready and not handed_over and not news
    looked, key = f"looked {pr['headRefOid']}", f"ready {pr['headRefOid']}"
    if tell and looked not in seen:
        seen.append(looked)  # checks can take a moment to appear, so ready means two looks in a row
    elif tell and key not in seen:
        if (told := f"told {pr['headRefOid']}") not in seen:
            tell_chat(task, words.ready(task["id"], task["pr"], github.lands(task["repo"])), others(task))
            seen.append(told)
            store.update(task["id"], seen=json.dumps(seen))
        seen.append(key)
        store.step(task["id"], "ready", "The pull request is ready to merge.")
    # Each time main moves, GitHub works out again whether there is a conflict. Until it has, what it said before counts.
    before = task["state"] if pr["mergeable"] == "UNKNOWN" else ""
    conflict = pr["mergeable"] == "CONFLICTING" or before == "blocked"
    if handed_over and not pr["in_line"]:
        state = "sent back"
    elif (pr["failed"] and not pr["running"]) or (conflict and not pr["in_line"]):
        state = "blocked"
    elif pr["in_line"]:
        state = "in line"
    elif line and line["data"]["hold"]:
        state = "on hold"
    elif (ready and key in seen) or (before == "ready" and not pr["running"]):
        state = "ready"
    else:
        state = "following"
    store.update(task["id"], seen=json.dumps(seen), state=state)
    wait_to_look(lambda: spoken(task["id"]))


def unheard(task, line):
    return line and f"line {line['id']}" not in json.loads(task["seen"])


def spoken(task_id):
    """Whether the chat said something that follow() still has to act on, so it doesn't wait for the next look."""
    task = store.get(task_id)
    return task["state"] not in OPEN or unheard(task, last_step(task, "line"))


def left_behind(task, pr):
    """What to say about commits the builder made that never got to the pull request, if there are any."""
    commit = github.unpushed(task["repo"], branch_of(task), pr["headRefOid"])
    return words.unpushed(branch_of(task), commit, task["repo"]) if commit else ""


def after_merge(task):
    """Wait for what GitHub runs on the merge commit, then tell the chat if something needs attention."""
    pr = github.look(task["pr"])
    commit = pr["mergeCommit"]["oid"]
    checks = github.checks_on(task["pr"], commit)
    running = [c for c in checks if c["running"]]
    minutes = (time.time() - datetime.fromisoformat(pr["mergedAt"]).timestamp()) / 60
    if (running and minutes < AFTER_MERGE_MAX_MINUTES) or (not checks and minutes < AFTER_MERGE_START_MINUTES):
        return wait_to_look()
    if checks and not running:
        wait_to_look()  # one that starts when another ends takes a moment to appear
        if github.checks_on(task["pr"], commit) != checks:
            return
    failed = [c for c in checks if c["failed"]]
    left = left_behind(task, pr)
    outcome = words.after_merge(task["pr"], checks, failed, running, AFTER_MERGE_MAX_MINUTES) + left
    if failed or running or left:
        tell_chat(task, outcome)
    store.step(task["id"], "after merge", outcome, passed=False if failed else None)
    store.update(task["id"], state="merged")


def tell_chat(task, news, after=""):
    if task["chat"]:
        t3.tell(task["chat"], words.news_for_chat(task["id"], task["request"], news) + after)


def others(task):
    """What to say about other chats' builds in this project, open now or merged since this task started, if there are any."""
    builds = []
    for other in store.tasks():
        if other["repo"] != task["repo"] or other["chat"] == task["chat"] or other["state"] == "closed":
            continue
        merged = last_step(other, "merged")
        if merged and merged["at"] < task["created"]:
            continue
        stands = {**dict.fromkeys(OPEN, "pull request open"), "waiting": "waiting for its chat", "ready": "ready to merge"}
        builds.append((other, "merged" if merged else stands.get(other["state"], "being built"), t3.title(other["chat"])))
    return words.others(task["id"], builds) if builds else ""


def other_chats(task):
    """The other open chats that have built in this project, as (id, title). None while this chat has a build that isn't merged yet."""
    builds = [b for b in store.tasks() if b["state"] != "closed"]
    if any(b["chat"] == task["chat"] and not last_step(b, "merged") for b in builds):
        return []
    chats = dict.fromkeys(b["chat"] for b in builds if b["repo"] == task["repo"] and b["chat"] != task["chat"])
    return [(chat, title) for chat in chats if (title := t3.title(chat, if_open=True))]

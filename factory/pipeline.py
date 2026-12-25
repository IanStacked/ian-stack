"""What happens to a task, one move at a time.

Each move reads the task's row, does one thing and saves the result, so a restart carries on from the row.
"""

import json
import os
import subprocess
import time
from datetime import datetime

from . import addons, computer, github, guard, room, store, t3, words

POLL = int(os.environ["FACTORY_POLL"]) if "FACTORY_POLL" in os.environ else None  # instead of poll_seconds in the settings
OVER = ("merged", "closed")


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
            failures, check_old = failures + 1, True
            last = store.steps(task_id)[-1]
            if (last["kind"], last["text"]) != ("error", str(error)):
                store.step(task_id, "error", str(error))
            # A look at a pull request repeats anyway, so a short network failure there is no news.
            following = task["state"] in ("following", "ready", "checking")
            if not task["question"] and failures >= (30 if following else 3):
                failures = 0
                ask_chat(task, str(error), stopped=True)
            else:
                wait_to_look()


def wait_to_look():
    time.sleep(store.config()["poll_seconds"] if POLL is None else POLL)


def finish_old(task):
    """Nothing new starts on a task while a step from before a restart or an error is still at work.

    Its tests are stopped, because their result can't be read any more. An agent finishes its turn.
    """
    computer.end_scope(tests_scope(task))
    turns = [s for s in store.steps(task["id"]) if s["kind"] in ("to builder", "from builder", "to reviewer", "from reviewer")]
    if not turns or turns[-1]["kind"].startswith("from"):
        return
    if turns[-1]["kind"] == "to builder":
        thread = task["thread"] or t3.find(task["repo"], build_title(task))
    else:
        thread = t3.find(task["repo"], review_title(task, sum(s["kind"] == "to reviewer" for s in turns)))
    if thread:
        t3.wait_until_idle(thread)


def move(task):
    if task["question"]:
        wait_for_answer(task)
    elif task["state"] == "queued":
        start(task)
    elif task["state"] == "checking":
        after_merge(task)
    elif task["todo"]:
        build(task)
    elif task["state"] == "building":
        deliver(task)
    else:
        follow(task)


def branch_of(task):
    return f"factory/{task['id']}"


def build_title(task):
    return f"Factory {task['id']}: build"


def review_title(task, number):
    return f"Factory {task['id']}: review {number}"


def tests_scope(task):
    return f"factory-tests-{task['id']}"


def start(task):
    github.git(task["repo"], "fetch", "origin", task["base"])
    todo = words.build(task["request"], branch_of(task), f"origin/{task['base']}")
    store.update(task["id"], state="building", todo=f"{todo}\n\n{task['todo']}".strip())


# Building: the builder, the tests, the reviewer.


def ask_agent(task, role, message, schema, no_tool, **new):
    guard.attach(task["repo"])  # before the agent starts, because T3 Code makes its copy and starts it in one go
    thread, result = t3.ask(task["repo"], message, schema, **new)
    for _ in range(3):
        if result:
            break
        store.step(task["id"], "note", f"The {role} used its provider's own question tool. Told: {no_tool}")
        thread, result = t3.ask(task["repo"], no_tool, schema, thread=thread)
    if not result:
        raise RuntimeError(f"the {role} kept using its provider's own question tool")
    return thread, result


def ask_builder(task):
    title = build_title(task)
    thread, message = task["thread"] or t3.find(task["repo"], title), task["todo"]
    if task["sent"] and thread:
        message = words.no_result(message)  # whole, because it may never have arrived
    with room.step(task):
        if not thread:
            message = store.pages() + message
        store.step(task["id"], "to builder", message, model=task["builder"], effort=task["builder_effort"])
        store.update(task["id"], sent=1)
        new = {"thread": thread} if thread else {
            "model": task["builder"], "effort": task["builder_effort"], "title": title,
            "base": f"origin/{task['base']}", "branch": branch_of(task),
        }  # fmt: skip
        thread, result = ask_agent(task, "builder", message, words.BUILDER_RESULT, words.BUILDER_NO_TOOL, **new)
    if not task["worktree"]:
        store.update(task["id"], thread=thread, worktree=t3.folder(thread))
    store.step(task["id"], "from builder", result["text"], model=task["builder"], effort=task["builder_effort"], thread=thread, **result)
    return result


def build(task):
    result = ask_builder(task)
    task = store.get(task["id"])
    if result["status"] == "question":
        store.update(task["id"], todo="", sent=0)
        return ask_chat(task, result["text"])
    check(task, result)


def check(task, result):
    """Test and review what is committed. Problems go to the builder."""
    folder = task["worktree"]
    if status := github.git(folder, "status", "--porcelain"):
        return give_builder(task, words.uncommitted(status))
    commit = github.head(folder)
    if task["pr"] and commit == last_passed(task):
        return store.update(task["id"], todo="", sent=0, state="building")  # only a reply to post
    if not github.git(folder, "rev-list", f"origin/{task['base']}..HEAD"):
        store.update(task["id"], todo="", sent=0)
        return ask_chat(task, f"The builder finished without changing anything. It said:\n\n{result['text']}")
    tests = run_tests(task, task["tests"] or result["tests"])
    verdict = review(task, tests)
    if verdict["verdict"] == "pass":
        store.update(task["id"], todo="", sent=0, state="building")
    else:
        give_builder(task, words.problems(verdict["problems"]))
        rounds = rounds_since_question(task)
        if rounds >= store.config()["review_rounds"]:
            ask_chat(task, words.still_problems(rounds, verdict["problems"]), stopped=True)


def give_builder(task, message):
    store.update(task["id"], todo=message, sent=0)


def run_tests(task, command):
    if not command:
        text = "The project has no tests."
        store.step(task["id"], "tests", text, command="", passed=None)
        return text
    scope = tests_scope(task)
    with room.step(task) as step:
        limit = store.config()["test_timeout_minutes"]
        process = subprocess.Popen(
            computer.in_scope(scope, ["bash", "-lc", command]), cwd=task["worktree"], text=True, errors="replace",
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )  # fmt: skip
        step.scope = scope
        ending = ""
        while process.returncode is None:
            try:
                output, _ = process.communicate(timeout=1)
            except subprocess.TimeoutExpired:
                if step.ran() > limit * 60:
                    ending = f"FAILED, stopped at the {limit}-minute limit"
                    computer.end_scope(scope)
        computer.end_scope(scope)  # what the tests left running
    ending = ending or ("passed" if process.returncode == 0 else f"FAILED, exit {process.returncode}")
    text = f"`{command}` {ending}\n\n{output[-20000:].strip()}"
    store.step(task["id"], "tests", text, command=command, passed=process.returncode == 0, ending=ending)
    return text


def review(task, tests):
    done = store.steps(task["id"])
    number = 1 + sum(s["kind"] == "to reviewer" for s in done)
    since = "\n\n".join(s["text"] for s in done if s["kind"] in ("answer", "comment"))
    reviews = "\n\n".join(s["text"] for s in done if s["kind"] == "from reviewer")
    message = words.review(task["request"], since, f"origin/{task['base']}", tests, reviews)
    branch = f"{branch_of(task)}-review-{number}"
    # The commit, not the branch name: T3 Code takes GitHub's copy of a pushed branch, which is the older one.
    commit = github.head(task["worktree"])
    title = review_title(task, number)
    with room.step(task):
        message = store.pages() + message
        store.step(task["id"], "to reviewer", message, model=task["reviewer"], effort=task["reviewer_effort"])
        thread, result = ask_agent(
            task, "reviewer", message, words.REVIEWER_RESULT, words.REVIEWER_NO_TOOL,
            model=task["reviewer"], effort=task["reviewer_effort"], title=title, base=commit, branch=branch,
        )  # fmt: skip
    github.drop_copy(task["repo"], t3.folder(thread), branch)
    t3.settle(thread)
    if result["verdict"] == "problems" and not result["problems"]:
        result["problems"] = [result["summary"]]
    listed = "".join(f"\n- {p}" for p in result["problems"])
    text = f"{result['verdict']}: {result['summary']}{listed}"
    store.step(task["id"], "from reviewer", text, model=task["reviewer"], effort=task["reviewer_effort"], thread=thread, commit=commit, **result)
    return result


def last_passed(task):
    passed = [s["data"]["commit"] for s in store.steps(task["id"]) if s["data"].get("verdict") == "pass"]
    return passed[-1] if passed else ""


def rounds_since_question(task):
    rounds = 0
    for s in store.steps(task["id"]):
        if s["kind"] in ("question", "stopped") or s["data"].get("verdict") == "pass":
            rounds = 0
        elif s["data"].get("verdict") == "problems":
            rounds += 1
    return rounds


# Questions: to the add-on if there is one, else to the chat that asked.


def ask_chat(task, question, stopped=False):
    store.step(task["id"], "stopped" if stopped else "question", question, state=task["state"])
    store.update(task["id"], question=question, answer=None, state="waiting")


def wait_for_answer(task):
    asked = [s for s in store.steps(task["id"]) if s["kind"] in ("question", "stopped")][-1]
    if task["answer"] is not None:
        todo, sent = task["todo"], task["sent"]
        if task["answer"]:
            answer = words.answer(task["question"], task["answer"])
            store.step(task["id"], "answer", answer)
            todo, sent = f"{answer}\n\n{todo}".strip(), 0
        was = asked["data"]["state"]
        state = "building" if todo and was not in ("queued", "checking") else was
        return store.update(task["id"], question="", answer=None, todo=todo, sent=sent, state=state)
    last = store.steps(task["id"])[-1]
    if last["kind"] in ("question", "stopped", "error"):  # nobody has been given it yet
        if answer := addons.run("question", task):
            store.step(task["id"], "note", "The question add-on answered.")
            return store.update(task["id"], answer=answer)
        if task["chat"]:
            say = words.stopped_for_chat if asked["kind"] == "stopped" else words.question_for_chat
            t3.tell(task["chat"], say(task["id"], task["request"], task["question"]))
            store.step(task["id"], "note", "Sent to the chat that asked for the work.", chat=task["chat"])
        else:
            store.step(task["id"], "note", "No chat asked for this work, so the question waits here.")
    time.sleep(2)


# The pull request.


def last_step(task, kind):
    return next((s for s in reversed(store.steps(task["id"])) if s["kind"] == kind), None)


def deliver(task):
    """Push what passed, then open the pull request or reply on it."""
    built = last_step(task, "from builder")
    if task["pr"]:
        # First, because a merged or closed pull request may have no branch left to fetch.
        if github.look(task["pr"])["state"] != "OPEN":
            return store.update(task["id"], state="following")  # follow() records the ending
        github.take_pushed(task["worktree"], branch_of(task))
    if github.head(task["worktree"]) != last_passed(task):
        return check(task, built["data"])
    github.push(task["worktree"], branch_of(task))
    t3.settle(task["thread"])
    if task["pr"]:
        github.comment(task["pr"], built["data"]["text"])
        store.step(task["id"], "reply", built["data"]["text"])
        return store.update(task["id"], state="following")
    title = built["data"]["title"] or task["request"].strip().splitlines()[0][:70]
    url = github.open_pull_request(task["worktree"], branch_of(task), task["base"], title, describe(task, built))
    store.step(task["id"], "pull request", url)
    store.update(task["id"], pr=url, state="following")


def describe(task, built):
    tests, verdict = last_step(task, "tests"), last_step(task, "from reviewer")
    command = tests["data"]["command"]
    result = f"`{command}` {tests['data']['ending']}" if command else tests["text"]
    if tests["data"]["passed"] is False:
        output = tests["text"].partition("\n\n")[2].replace(f"{task['worktree']}/", "")
        end = "\n".join(output.splitlines()[-40:])
        result += f"\n\n~~~\n{end}\n~~~"
    return f"""{built["data"]["text"]}

**Tests:** {result}

**Review:** {verdict["data"]["summary"]}

Built by {task["builder"]}, reviewed by {task["reviewer"]}. Factory task {task["id"]}."""


def follow(task):
    pr = github.look(task["pr"])
    if pr["state"] != "OPEN":
        state = pr["state"].lower()
        if state == "closed":
            tell_chat(task, words.closed(task["pr"]))
        store.step(task["id"], state, f"The pull request was {state}.")
        if state == "merged":
            github.drop_copy(task["repo"], task["worktree"])
            state = "checking"
        return store.update(task["id"], state=state)

    seen, news = json.loads(task["seen"]), []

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
                store.step(task["id"], "note", f"Not given to the builder, from someone without access to the repo. {text}")
    if pr["failed"] and not pr["running"] and (key := f"checks {pr['headRefOid']}") not in seen:
        logs = [words.failed_check(c.get("name") or c.get("context"), github.failed_log(task["pr"], c)) for c in pr["failed"]]
        add(key, "failed check", "\n\n".join(logs))
    if pr["mergeable"] == "CONFLICTING" and (key := f"conflict {pr['headRefOid']} {pr['baseRefOid']}") not in seen:
        add(key, "conflict", words.conflict(f"origin/{task['base']}"))

    if news:
        github.git(task["worktree"], "fetch", "origin", task["base"], branch_of(task))
        github.git(task["worktree"], "merge", "--ff-only", f"origin/{branch_of(task)}")  # commits others pushed
        todo = words.pull_request(task["pr"], "\n\n".join(news))
        return store.update(task["id"], seen=json.dumps(seen), todo=todo, sent=0, state="building")

    ready = pr["mergeable"] == "MERGEABLE" and not pr["running"] and not pr["failed"]
    looked, key = f"looked {pr['headRefOid']}", f"ready {pr['headRefOid']}"
    if ready and looked not in seen:
        seen.append(looked)  # checks can take a moment to appear, so ready means two looks in a row
    elif ready and key not in seen:
        if (told := f"told {pr['headRefOid']}") not in seen:
            tell_chat(task, words.ready(task["pr"]))
            seen.append(told)  # saved now, so an add-on that fails doesn't repeat the message
            store.update(task["id"], seen=json.dumps(seen))
        said = addons.run("ready", task)
        seen.append(key)
        store.step(task["id"], "ready", "The pull request is ready to merge." + (f"\n\n{said}" if said else ""))
    state = "ready" if ready and key in seen else "following"
    store.update(task["id"], seen=json.dumps(seen), state=state)
    wait_to_look()


def after_merge(task):
    """Wait for what GitHub runs on the merge commit, then tell the chat how it went."""
    pr = github.look(task["pr"])
    commit = pr["mergeCommit"]["oid"]
    checks = github.checks_on(task["pr"], commit)
    running = [c for c in checks if c["running"]]
    minutes = (time.time() - datetime.fromisoformat(pr["mergedAt"]).timestamp()) / 60
    config = store.config()
    if (running and minutes < config["after_merge_max_minutes"]) or (not checks and minutes < config["after_merge_start_minutes"]):
        return wait_to_look()
    if checks and not running:
        wait_to_look()  # one that starts when another ends takes a moment to appear
        if github.checks_on(task["pr"], commit) != checks:
            return
    failed = [c for c in checks if c["failed"]]
    outcome = words.after_merge(task["pr"], checks, failed, running, config["after_merge_max_minutes"])
    tell_chat(task, outcome)
    store.step(task["id"], "after merge", outcome, passed=False if failed else None)
    store.update(task["id"], state="merged")


def tell_chat(task, news):
    if task["chat"]:
        t3.tell(task["chat"], words.news_for_chat(task["id"], task["request"], news))

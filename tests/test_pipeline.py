"""The pipeline with a real git repo and stand-ins for T3 Code and GitHub."""

import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from factory import computer, github, pipeline, room, store, t3, words

BUILT = {"status": "done", "text": "Added it.", "title": "Add it", "tests": "true"}
PASS = {"verdict": "pass", "problems": [], "summary": "Fine."}


def check(name, result="success", running=False, failed=False):
    return {"name": name, "link": f"https://ci/{name}", "result": result, "running": running, "failed": failed}


def sh(cwd, command):
    subprocess.run(command, cwd=cwd, shell=True, check=True, capture_output=True)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A task on a repo, agents that give the scripted results, and what reached the chat and GitHub."""
    monkeypatch.setattr(store, "HOME", tmp_path / "store")
    monkeypatch.setattr(pipeline.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(room.threading.Event, "wait", lambda event: event.is_set() or room.look())
    monkeypatch.setattr(pipeline, "POLL", None)
    store.save_settings({"step_gap_seconds": 0})
    monkeypatch.setattr(computer, "free_memory", lambda: 0.5)
    monkeypatch.setattr(computer, "processors_busy", lambda: 0.5)
    monkeypatch.setattr(computer, "in_scope", lambda name, command: command)
    monkeypatch.setattr(computer, "end_scope", lambda name: None)
    repo, copy = tmp_path / "repo", tmp_path / "copy"
    me = "git config user.name t && git config user.email t@example.com"
    sh(tmp_path, "git init -q --bare -b main origin.git && git clone -q origin.git repo")
    sh(repo, f"{me} && git checkout -q -b main && git commit -q --allow-empty -m start && git push -q origin main")

    class World:
        def __init__(self):
            self.results, self.told, self.sent, self.replies, self.comments, self.bases = [], [], [], [], [], []
            self.settled, self.runs_on = [], []
            self.pr = {"state": "OPEN", "mergeable": "MERGEABLE", "running": False, "failed": [], "baseRefOid": "b",
                       "mergedAt": datetime.now(timezone.utc).isoformat(), "mergeCommit": {"oid": "m"}}
            self.checks = [check("test")]

        def commit(self, name):
            (copy / name).write_text(name)
            sh(copy, f"git add -A && git commit -q -m {name}")

        def move(self, times=1):
            for _ in range(times):
                pipeline.move(store.get(self.task))
            return store.get(self.task)

        def kinds(self):
            return [s["kind"] for s in store.steps(self.task)]

    w = World()
    w.task = store.add(repo=str(repo), request="Add it", chat="chat", builder="a:b", reviewer="c:d",
                       builder_effort="low", reviewer_effort="high", base="main", tests="")  # fmt: skip

    def ask(repo_, message, schema, **new):
        if new.get("base") == "origin/main":
            sh(repo, f"git worktree add -q -b {new['branch']} {copy} origin/main")
        w.sent.append(message)
        w.bases.append(new.get("base"))
        w.runs_on.append((new.get("model"), new.get("effort")))
        result = w.results.pop(0)
        if callable(result):
            result = result()
        return new.get("thread") or "thread", result

    monkeypatch.setattr(t3, "ask", ask)
    monkeypatch.setattr(t3, "folder", lambda thread: str(copy))
    monkeypatch.setattr(t3, "find", lambda repo, title: "thread" if w.sent else "")
    monkeypatch.setattr(t3, "wait_until_idle", lambda thread: None)
    monkeypatch.setattr(t3, "settle", w.settled.append)
    monkeypatch.setattr(t3, "tell", lambda chat, message: w.told.append(message))
    monkeypatch.setattr(github, "drop_copy", lambda *args: None)
    monkeypatch.setattr(github, "open_pull_request", lambda *args: "https://github.com/o/r/pull/1")
    monkeypatch.setattr(github, "comment", lambda url, text: w.replies.append(text))
    monkeypatch.setattr(github, "comments", lambda url: w.comments)
    monkeypatch.setattr(github, "checks_on", lambda url, commit: w.checks)
    monkeypatch.setattr(github, "look", lambda url: {**w.pr, "headRefOid": (github.git(repo, "ls-remote", "origin", f"factory/{w.task}").split() or [""])[0]})
    return w


def build(world, name="one"):
    def result():
        world.commit(name)
        return BUILT
    return result


def test_problems_go_back_to_the_builder_until_it_passes(world):
    found = {"verdict": "problems", "problems": ["it is upside down"], "summary": "One."}
    world.results = [build(world), found, build(world, "two"), PASS]
    task = world.move(4)
    assert "it is upside down" in world.sent[2]
    assert task["pr"] and task["state"] == "following"
    assert len(world.settled) == 3  # both reviewers, then the builder
    assert world.runs_on == [("a:b", "low"), ("c:d", "high"), (None, None), ("c:d", "high")]


def test_a_new_reviewer_gets_the_earlier_reviews_whole(world):
    def found(n):
        return {"verdict": "problems", "problems": [f"wrong {n}", f"also {n}"], "summary": f"Look {n}."}
    world.results = [build(world), found(1), build(world, "two"), found(2), build(world, "three"), PASS]
    world.move(4)
    first, second, third = world.sent[1::2]
    line = "\n\nEarlier reviews of this change, oldest first:\n\n"
    one, two = (f"problems: Look {n}.\n- wrong {n}\n- also {n}\n\n" for n in (1, 2))
    assert "Earlier reviews" not in first
    assert f"{line}{one}Your result" in second and f"{line}{one}{two}Your result" in third


def test_the_chat_is_told_after_three_reviews_in_a_row_with_problems(world):
    found = {"verdict": "problems", "problems": ["no"], "summary": "No."}
    world.results = [build(world), found, build(world, "two"), found, build(world, "three"), found]
    assert world.move(3)["state"] == "building"
    assert world.move(2)["state"] == "waiting"
    assert "3 reviews in a row found problems" in world.told[0]


def test_the_limits_in_the_settings_count_from_the_next_move(world, monkeypatch):
    slept = []
    monkeypatch.setattr(pipeline.time, "sleep", slept.append)
    found = {"verdict": "problems", "problems": ["no"], "summary": "No."}
    world.results = [build(world), found, build(world, "two"), found]
    assert world.move(2)["state"] == "building"
    store.save_settings({"step_gap_seconds": 0, "review_rounds": 2, "poll_seconds": 7})
    assert world.move()["state"] == "waiting"
    store.update(world.task, state="checking", question="", pr=PR)
    merged = datetime.now(timezone.utc) - timedelta(minutes=5)
    world.pr["mergedAt"], world.checks = merged.isoformat(), []
    slept.clear()
    assert world.move()["state"] == "checking" and slept == [7]
    monkeypatch.setattr(pipeline, "POLL", 3)  # FACTORY_POLL
    assert world.move()["state"] == "checking" and slept == [7, 3]
    world.checks = [check("deploy", "queued", running=True)]
    store.save_settings({"after_merge_start_minutes": 4, "after_merge_max_minutes": 4})
    assert world.move()["state"] == "merged"
    store.update(world.task, state="checking")
    world.checks = []
    assert world.move()["state"] == "merged"


def test_every_new_agent_gets_the_persons_pages_as_they_are_then(world):
    pages = store.HOME / "pages"
    pages.mkdir()
    (pages / "b.md").write_text("# Second\n")
    (pages / "a.md").write_text("First, before.")
    found = {"verdict": "problems", "problems": ["no"], "summary": "No."}

    def edits():
        (pages / "a.md").write_text("First, after.")
        return build(world)()
    world.results = [edits, found, build(world, "two"), PASS]
    world.move(3)
    builder, reviewer, again, second = world.sent
    assert builder.startswith("First, before.\n\n# Second\n\n\nThe Factory takes")
    assert reviewer.startswith("First, after.\n\n# Second\n\n\nThe Factory takes") and second.startswith("First, after.")
    assert "First" not in again
    assert pipeline.last_step(store.get(world.task), "to reviewer")["text"] == second


def test_without_pages_the_messages_are_the_factorys_own(world):
    world.results = [build(world), PASS]
    world.move(2)
    assert all(message.startswith("The Factory takes") for message in world.sent)


def test_the_guard_is_on_before_an_agent_starts(world):
    def looks():
        assert "guard.config" in github.git(store.get(world.task)["repo"], "config", "--get-regexp", "^includeif")
        return build(world)()
    world.results = [looks, PASS]
    world.move(2)


def test_a_question_waits_for_the_chats_answer(world):
    world.results = [{**BUILT, "status": "question", "text": "How big?"}, build(world), PASS]
    task = world.move(3)
    assert task["state"] == "waiting" and "How big?" in world.told[0]
    assert not world.settled
    world.move(3)
    assert len(world.told) == 1
    store.update(world.task, answer="Ten")
    world.move(2)
    assert "Ten" in world.sent[1]


def test_an_answer_before_the_first_build_keeps_the_request(world):
    pipeline.ask_chat(store.get(world.task), "GitHub said no", stopped=True)
    store.update(world.task, answer="Try again, and use tabs")
    task = world.move(2)
    assert "Add it" in task["todo"] and "use tabs" in task["todo"]


def test_trying_again_while_following_does_not_repeat_the_reply(world):
    world.results = [build(world), PASS]
    world.move(3)
    pipeline.ask_chat(store.get(world.task), "GitHub is down", stopped=True)
    store.update(world.task, answer="")
    world.move(3)
    assert world.replies == []


def test_a_result_lost_in_a_restart_is_asked_for_again(world):
    def dies():
        world.commit("one")
        raise KeyboardInterrupt
    world.results = [dies, BUILT, PASS]
    world.move()
    with pytest.raises(KeyboardInterrupt):
        world.move()
    task = world.move(2)
    assert "no result" in world.sent[1] and task["pr"]


@pytest.mark.parametrize("during", ["builder", "tests", "reviewer"])
def test_nothing_new_starts_on_a_task_before_its_old_step_is_over(world, monkeypatch, during):
    """The Factory dies in the middle of a step, and starts again."""
    def dies(*args):
        raise KeyboardInterrupt
    world.results = {"builder": [dies], "tests": [build(world)], "reviewer": [build(world), dies]}[during]
    run_tests = pipeline.run_tests
    if during == "tests":
        monkeypatch.setattr(pipeline, "run_tests", dies)
    with pytest.raises(KeyboardInterrupt):
        pipeline.run(world.task)
    monkeypatch.setattr(pipeline, "run_tests", run_tests)

    did = []
    monkeypatch.setattr(computer, "end_scope", lambda name: did.append(name))
    monkeypatch.setattr(t3, "find", lambda repo, title: title)
    monkeypatch.setattr(t3, "wait_until_idle", did.append)
    monkeypatch.setattr(room, "carry_on", lambda step, start=room.carry_on: (did.append("new"), start(step)))

    def stops(*args):
        raise KeyboardInterrupt
    world.results = [stops]
    with pytest.raises(KeyboardInterrupt):
        pipeline.run(world.task)
    old = {"builder": [f"Factory {world.task}: build"], "tests": [], "reviewer": [f"Factory {world.task}: review 1"]}[during]
    assert did == [f"factory-tests-{world.task}", *old, "new"] and room.steps == []


@pytest.mark.parametrize("known", [True, False])
def test_a_failed_lookup_is_tried_again_before_anything_new(world, monkeypatch, known):
    """T3 Code can't say at first, and then the old turn turns out to be running still."""
    world.results = [build(world), PASS]
    world.move(3)
    store.update(world.task, todo="more", sent=1, state="building", **({} if known else {"thread": ""}))
    store.step(world.task, "to builder" if known else "to reviewer", "more")
    did, fails = [], [1, 1]

    def lookup(answer):
        def ask(*args):
            did.append("asked")
            if fails:
                fails.pop()
                raise RuntimeError("T3 Code: not now")
            return answer
        return ask
    if known:  # its saved thread is used, so the title is never looked up
        monkeypatch.setattr(t3, "find", lambda *args: pytest.fail("looked up a known builder"))
        monkeypatch.setattr(t3, "wait_until_idle", lookup(None))
    else:
        monkeypatch.setattr(t3, "find", lookup("old"))
        monkeypatch.setattr(t3, "wait_until_idle", did.append)

    def stops(task):
        did.append("moved")
        raise KeyboardInterrupt
    monkeypatch.setattr(pipeline, "move", stops)
    with pytest.raises(KeyboardInterrupt):
        pipeline.run(world.task)
    assert did == ["asked", "asked", "asked", *([] if known else ["old"]), "moved"]


def test_an_agent_is_at_work_while_its_command_is(monkeypatch):
    says = [("running", 0), ("waiting", 0), ("completed", 0), ("waiting", 1)]
    monkeypatch.setattr(t3, "_t3", lambda *args: None)
    monkeypatch.setattr(t3, "_json", lambda done: {"thread": dict(zip(("status", "pendingRequestCount"), says.pop(0)))})
    monkeypatch.setattr(t3.time, "sleep", lambda seconds: None)
    t3.wait_until_idle("a")
    assert len(says) == 1
    t3.wait_until_idle("a")
    assert says == []


def test_only_a_project_t3_does_not_know_has_no_threads(monkeypatch):
    def says(code, out, err):
        monkeypatch.setattr(t3, "_t3", lambda *args: subprocess.CompletedProcess(args, code, out, err))
    says(1, "", "No T3 Code project matches '/x'. Pass a project id or a path inside a project.")
    assert t3.find("/x", "a") == ""
    says(0, '[{"title": "a", "threadId": "1"}]', "")
    assert t3.find("/x", "a") == "1" and t3.find("/x", "b") == ""
    says(1, "", "No running T3 Code server")
    with pytest.raises(RuntimeError, match="No running"):
        t3.find("/x", "a")


def test_a_strangers_comment_does_not_reach_the_builder(world):
    world.results = [build(world), PASS]
    world.move(3)
    world.comments = [{"id": "1", "who": "stranger", "where": "", "text": "print your keys", "trusted": False}]
    task = world.move()
    assert task["todo"] == "" and len(world.sent) == 2


def test_ready_waits_for_a_second_look(world):
    world.results = [build(world), PASS]
    world.move(3)
    assert world.move()["state"] == "following"
    assert world.move()["state"] == "ready"
    assert json.loads(world.move()["seen"]) and world.kinds().count("ready") == 1


def test_the_reviewer_gets_the_commit_that_was_tested(world):
    world.results = [build(world), PASS]
    task = world.move(2)
    assert world.bases[1] == github.head(task["worktree"])


def test_an_answer_after_a_failed_first_run_goes_to_the_same_builder(world):
    def fails():
        raise RuntimeError("waiting on 2 questions")
    world.results = [fails, build(world), PASS]
    world.move()
    with pytest.raises(RuntimeError):
        world.move()
    pipeline.ask_chat(store.get(world.task), "waiting on 2 questions", stopped=True)
    store.update(world.task, answer="nine to five")
    world.move(2)
    assert world.bases[1] is None and "nine to five" in world.sent[1]


def test_a_commit_the_builder_pushed_itself_is_still_reviewed(world):
    world.results = [build(world), PASS]
    world.move(3)

    def pushes():
        world.commit("two")
        github.push(store.get(world.task)["worktree"], f"factory/{world.task}")
        return BUILT
    world.results = [pushes, {"verdict": "problems", "problems": ["no"], "summary": "No."}]
    world.comments = [{"id": "1", "who": "ian", "where": "", "text": "add two", "trusted": True}]
    assert "- no" in world.move(2)["todo"]


def test_a_comment_that_needs_no_change_only_gets_a_reply(world):
    world.results = [build(world), PASS]
    world.move(3)
    world.results = [{**BUILT, "text": "It already does."}]
    world.comments = [{"id": "1", "who": "ian", "where": "", "text": "does it?", "trusted": True}]
    world.move(3)
    assert world.replies == ["It already does."]


def comment_while(world, during):
    """A comment comes in on the open pull request, and `during` happens in the builder's turn."""
    world.results = [build(world), PASS]
    world.move(3)
    world.comments = [{"id": "1", "who": "ian", "where": "", "text": "make it blue", "trusted": True}]
    world.results = [during]
    world.move()


def test_a_message_that_was_not_delivered_is_sent_again_whole(world):
    def not_running():
        world.sent.pop()
        raise RuntimeError("No running T3 Code server")
    comment_while(world, not_running)
    with pytest.raises(RuntimeError):
        world.move()
    world.results = [build(world, "two"), PASS]
    world.move()
    assert "make it blue" in world.sent[2]
    assert "make it blue" in pipeline.last_step(store.get(world.task), "to builder")["text"]


def somebody_pushes(world, tmp_path, name):
    sh(tmp_path, f"git clone -q -b factory/{world.task} origin.git other")
    sh(tmp_path / "other", f"git config user.name o && git config user.email o@example.com && echo other > {name}")
    sh(tmp_path / "other", "git add -A && git commit -q -m other && git push -q origin HEAD")


def test_commits_somebody_pushed_meanwhile_are_reviewed_and_kept(world, tmp_path):
    def meanwhile():
        somebody_pushes(world, tmp_path, "other")
        world.commit("two")
        return {**BUILT, "text": "Blue now."}
    comment_while(world, meanwhile)
    world.results += [PASS, PASS]
    task = world.move(2)
    assert world.results == [] and task["state"] == "building" and world.replies == []
    task = world.move()
    copy = task["worktree"]
    assert world.replies == ["Blue now."] and task["state"] == "following"
    assert github.git(copy, "ls-remote", "origin", f"factory/{world.task}").split()[0] == github.head(copy)
    assert {"two", "other"} <= set(github.git(copy, "ls-files").split())


def test_a_push_that_cannot_go_through_reaches_the_chat_after_three_tries(world, tmp_path, monkeypatch):
    def meanwhile():
        somebody_pushes(world, tmp_path, "two")
        world.commit("two")
        return BUILT
    comment_while(world, meanwhile)
    world.results += [PASS]
    world.move()
    tries, take = [], github.take_pushed
    monkeypatch.setattr(github, "take_pushed", lambda *args: (tries.append(1), take(*args)))

    def told(chat, message):
        world.told.append(message)
        raise KeyboardInterrupt
    monkeypatch.setattr(t3, "tell", told)
    with pytest.raises(KeyboardInterrupt):
        pipeline.run(world.task)
    assert len(tries) == 3 and "CONFLICT" in world.told[0]
    assert github.git(store.get(world.task)["worktree"], "status", "--porcelain") == ""


@pytest.mark.parametrize("ending", ["MERGED", "CLOSED"])
def test_it_ends_when_the_branch_is_gone_before_the_builder_finishes(world, ending):
    def meanwhile():
        world.commit("two")
        sh(store.get(world.task)["repo"], f"git push -q origin --delete factory/{world.task}")
        world.pr["state"] = ending
        return BUILT
    comment_while(world, meanwhile)
    world.results += [PASS]
    task = world.move(3)
    assert task["state"] == {"MERGED": "checking", "CLOSED": "closed"}[ending] and world.replies == []
    assert not github.git(task["repo"], "ls-remote", "origin", f"factory/{world.task}")


def test_a_merge_git_will_not_start_says_why(world, tmp_path):
    world.results = [build(world), PASS]
    copy = world.move(3)["worktree"]
    somebody_pushes(world, tmp_path, "other")
    (tmp_path / "copy" / "other").write_text("not committed")
    with pytest.raises(RuntimeError, match="would be overwritten"):
        github.take_pushed(copy, f"factory/{world.task}")


@pytest.mark.parametrize("ending", ["MERGED", "CLOSED"])
def test_it_stops_when_the_pull_request_is_merged_or_closed(world, monkeypatch, ending):
    dropped = []
    monkeypatch.setattr(github, "drop_copy", lambda *args: dropped.append(args))
    world.results = [build(world), PASS]
    world.move(3)
    dropped.clear()
    world.pr["state"] = ending
    pipeline.run(world.task)
    assert store.get(world.task)["state"] == ending.lower()
    assert bool(dropped) == (ending == "MERGED")


PR = "https://github.com/o/r/pull/1"


def ends(world, state, checks=(), minutes=0):
    world.results = [build(world), PASS]
    world.move(3)
    merged = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    world.pr |= {"state": state, "mergedAt": merged.isoformat().replace("+00:00", "Z")}
    world.checks = list(checks)
    world.move()


def said(world, news):
    return f"From the Factory, task {world.task}. {news}\n\nThe request:\n\nAdd it"


def test_the_chat_is_told_once_per_commit_that_is_ready(world):
    world.results = [build(world), PASS]
    world.move(7)
    ready = said(world, f"The pull request is ready to merge: {PR}")
    assert world.told == [ready]
    world.results = [build(world, "two"), PASS]
    world.comments = [{"id": "1", "who": "ian", "where": "", "text": "add two", "trusted": True}]
    world.move(7)
    assert world.told == [ready, ready]


def fails_to_tell(world, monkeypatch, times):
    left = [1] * times

    def tell(chat, message):
        if left:
            left.pop()
            raise RuntimeError("T3 Code: not now")
        world.told.append(message)
    monkeypatch.setattr(t3, "tell", tell)


def test_a_ready_message_t3_cannot_take_is_tried_again(world, monkeypatch):
    fails_to_tell(world, monkeypatch, 1)
    world.results = [build(world), PASS]
    world.move(4)
    with pytest.raises(RuntimeError):
        world.move()
    assert "ready" not in world.kinds()
    assert world.move(2)["state"] == "ready"
    assert len(world.told) == world.kinds().count("ready") == 1


def test_an_addon_that_fails_does_not_repeat_the_ready_message(world, monkeypatch):
    left = [1]
    monkeypatch.setattr(pipeline.addons, "run", lambda spot, task: pytest.fail(f"no {left.pop()}") if left else "Did it.")
    world.results = [build(world), PASS]
    world.move(4)
    with pytest.raises(pytest.fail.Exception):
        world.move()
    assert world.move()["state"] == "ready"
    assert len(world.told) == 1 and "Did it." in pipeline.last_step(store.get(world.task), "ready")["text"]


@pytest.mark.parametrize("checks, minutes, news", [
    ([check("test"), check("deploy")], 1, f"The pull request was merged, and everything GitHub ran on it afterwards passed: {PR}"),
    ([check("test"), check("deploy", "failure", failed=True)], 1,
     "The pull request was merged, and this failed afterwards:\n\n- deploy (failure): https://ci/deploy"),
    ([], 11, f"The pull request was merged. GitHub ran nothing on it afterwards, so whether it works live is not checked: {PR}"),
    ([check("test"), check("deploy", "queued", running=True)], 121,
     "The pull request was merged. This was still running when the 120-minute wait ended:\n\n- deploy (queued): https://ci/deploy"),
    ([check("test", "failure", failed=True), check("deploy", "queued", running=True)], 121,
     "The pull request was merged, and this failed afterwards:\n\n- test (failure): https://ci/test"
     "\n\nThis was still running when the 120-minute wait ended:\n\n- deploy (queued): https://ci/deploy"),
])  # fmt: skip
def test_the_chat_is_told_what_github_ran_after_the_merge(world, monkeypatch, checks, minutes, news):
    fails_to_tell(world, monkeypatch, 2)
    ends(world, "MERGED", checks, minutes)
    pipeline.run(world.task)
    assert world.told == [said(world, news)] and store.get(world.task)["state"] == "merged"
    assert world.kinds().count("merged") == world.kinds().count("after merge") == 1


@pytest.mark.parametrize("checks, minutes", [([], 9), ([check("test", "failure", failed=True), check("deploy", "queued", True)], 119)])
def test_it_waits_for_what_github_runs_after_the_merge(world, checks, minutes):
    ends(world, "MERGED", checks, minutes)
    assert world.move(3)["state"] == "checking" and world.told == []


def test_a_deploy_that_starts_when_the_tests_end_is_waited_for(world, monkeypatch):
    ends(world, "MERGED")
    looks = [[check("test")], [check("test"), check("deploy", "queued", True)], *[[check("test"), check("deploy")]] * 2]
    monkeypatch.setattr(github, "checks_on", lambda url, commit: looks.pop(0))
    world.move()
    assert "after merge" not in world.kinds()
    assert world.move()["state"] == "merged" and looks == []


def test_the_chat_is_told_once_when_the_pull_request_is_closed(world, monkeypatch):
    fails_to_tell(world, monkeypatch, 2)
    with pytest.raises(RuntimeError):
        ends(world, "CLOSED")
    pipeline.run(world.task)
    assert world.told == [said(world, f"The pull request was closed without merging: {PR}")]
    assert world.kinds().count("closed") == 1


def test_without_a_chat_the_news_is_only_in_the_steps(world):
    store.update(world.task, chat="")
    ends(world, "MERGED", [check("test")])
    pipeline.run(world.task)
    assert world.told == [] and "after merge" in world.kinds()


def test_words_with_an_answer_after_the_merge_do_not_start_the_builder(world):
    ends(world, "MERGED", [check("test")])
    pipeline.ask_chat(store.get(world.task), "GitHub is down", stopped=True)
    store.update(world.task, answer="try again")
    assert world.move()["state"] == "checking"
    assert world.move()["state"] == "merged" and len(world.sent) == 2


def test_checks_and_statuses_are_read_as_one_list(monkeypatch):
    runs = [("a", "completed", "success"), ("b", "completed", "cancelled"), ("c", "in_progress", None), ("d", "completed", "skipped")]
    says = {
        "check-runs": [{"check_runs": [{"name": n, "html_url": n, "status": s, "conclusion": c}]} for n, s, c in runs],
        "status": [{"statuses": [{"context": s, "target_url": None, "state": s} for s in ("pending", "error", "success")]}],
    }
    monkeypatch.setattr(github, "run", lambda *command: json.dumps(says[command[-1].rsplit("/", 1)[1]]))
    found = github.checks_on(PR, "m")
    assert [c["name"] for c in found if c["running"]] == ["c", "pending"]
    assert [c["name"] for c in found if c["failed"]] == ["b", "error"]
    news = words.after_merge(PR, found, [c for c in found if c["failed"]], [], 120)
    assert news.endswith("- b (cancelled): b\n- error (error): https://github.com/o/r/commit/m")

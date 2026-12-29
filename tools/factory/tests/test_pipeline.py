"""The pipeline with a real git repo and stand-ins for T3 Code and GitHub."""

import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from factory import cli, github, pipeline, states, store, t3, words

BUILT = {"status": "done", "text": "Added it.", "title": "Add it", "tests": "true"}
CLEAN = {"breaks": [], "can_go": [], "summary": "Fine."}
PR = "https://github.com/o/r/pull/1"


def check(name, result="success", running=False, failed=False):
    return {"name": name, "link": f"https://ci/{name}", "result": result, "running": running, "failed": failed}


def sh(cwd, command):
    subprocess.run(command, cwd=cwd, shell=True, check=True, capture_output=True)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A task on a repo, agents that give the scripted results, and what reached the chat and GitHub."""
    monkeypatch.setattr(store, "HOME", tmp_path / "store")
    monkeypatch.setattr(pipeline.time, "sleep", lambda seconds: None)
    repo, copy, rcopy = tmp_path / "repo", tmp_path / "copy", tmp_path / "rcopy"
    me = "git config user.name t && git config user.email t@example.com"
    sh(tmp_path, "git init -q --bare -b main origin.git && git clone -q origin.git repo")
    sh(repo, f"{me} && git checkout -q -b main && git commit -q --allow-empty -m start && git push -q origin main")

    class World:
        def __init__(self):
            self.results, self.told, self.sent, self.replies, self.comments, self.bases = [], [], [], [], [], []
            self.settled, self.runs_on, self.pr_bodies = [], [], []
            self.lands = False
            self.pr = {"state": "OPEN", "mergeable": "MERGEABLE", "running": False, "failed": [], "baseRefOid": "b", "in_line": False,
                       "mergedAt": datetime.now(timezone.utc).isoformat(), "mergeCommit": {"oid": "m"}}
            self.checks = [check("test")]
            self.copy = copy
            self.rcopy = rcopy

        def commit(self, name, content=None):
            (copy / name).write_text(name if content is None else content)
            sh(copy, f"git add -A && git commit -q -m {name}")

        def move(self, times=1):
            """This many moves. The tests and the review that follow a build are part of its move."""
            for _ in range(times):
                pipeline.move(store.get(self.task))
                while store.get(self.task)["state"] in ("testing", "reviewing"):
                    pipeline.move(store.get(self.task))
            return store.get(self.task)

        def decide(self, decision, text=""):
            store.update(self.task, decision=decision, answer=text)

        def ship_first(self, notes=""):
            """Build, review, tell chat, ship, and open the PR."""
            self.move(3)  # start -> build+check -> notify chat
            self.decide("ship", notes)
            return self.move(2)  # wait_for_chat -> deliver

        def kinds(self):
            return [s["kind"] for s in store.steps(self.task)]

    w = World()
    w.task = store.add(
        repo=str(repo), request="Add it", conversation="Person: Keep it small.",
        chat="chat", builder="a:b", reviewer="c:d", builder_effort="low", reviewer_effort="high", base="main", tests="",
    )  # fmt: skip

    def ask(repo_, message, schema, **new):
        if new.get("base") == "origin/main":
            sh(repo, f"git worktree add -q -b {new['branch']} {copy} origin/main")
            thread = "builder-thread"
        elif new.get("base"):
            sh(repo, f"git worktree add -q -b {new['branch']} {rcopy} {new['base']}")
            thread = "reviewer-thread"
        else:
            thread = new.get("thread") or "builder-thread"
        w.sent.append(message)
        w.bases.append(new.get("base"))
        w.runs_on.append((new.get("model"), new.get("effort")))
        result = w.results.pop(0)
        if callable(result):
            result = result()
        return thread, result

    monkeypatch.setattr(t3, "ask", ask)
    monkeypatch.setattr(t3, "folder", lambda thread: str(rcopy if thread == "reviewer-thread" else copy))

    def find(repo, title):
        if "review" in title:
            return "reviewer-thread" if rcopy.exists() else ""
        return "builder-thread" if w.sent else ""
    monkeypatch.setattr(t3, "find", find)
    monkeypatch.setattr(t3, "wait_until_idle", lambda thread: None)
    monkeypatch.setattr(t3, "settle", w.settled.append)
    monkeypatch.setattr(t3, "tell", lambda chat, message: w.told.append(message))
    monkeypatch.setattr(github, "drop_copy", lambda *args: None)
    monkeypatch.setattr(github, "open_pull_request", lambda folder, branch, base, title, body: (w.pr_bodies.append(body), PR)[1])
    monkeypatch.setattr(github, "comment", lambda url, text: w.replies.append(text))
    monkeypatch.setattr(github, "comments", lambda url: w.comments)
    monkeypatch.setattr(github, "checks_on", lambda url, commit: w.checks)
    monkeypatch.setattr(github, "lands", lambda folder: w.lands)
    monkeypatch.setattr(github, "join_line", lambda url: w.pr.update(in_line=True))
    monkeypatch.setattr(github, "leave_line", lambda url: w.pr.update(in_line=False))

    def look(url):  # GitHub remembers the last commit when the branch is gone
        w.pr["headRefOid"] = (github.git(repo, "ls-remote", "origin", f"factory/{w.task}").split() or [w.pr.get("headRefOid")])[0]
        return dict(w.pr)
    monkeypatch.setattr(github, "look", look)
    return w


def build(world, name="one.py", content=None):
    def result():
        world.commit(name, content)
        return BUILT
    return result


def test_review_goes_to_home_chat_with_diff_size(world):
    found = {"breaks": ["crashes on empty"], "can_go": ["drop helper"], "summary": "Checked it."}
    world.results = [build(world, "app.py", "a\nb\n"), found]
    task = world.move(3)
    assert task["state"] == "waiting"
    assert "Diff size: +2/-0 code (1 file)" in world.told[0]
    assert "- crashes on empty" in world.told[0]
    assert "- drop helper" in world.told[0]
    assert f"factory fix {world.task}" in world.told[0]
    assert f"factory ship {world.task}" in world.told[0]


def test_a_chat_hears_what_other_chats_are_building_in_its_project(world, monkeypatch, capsys):
    mine = store.get(world.task)

    def other(request, state, chat="menu-chat", merged=False, **fields):
        same = {name: mine[name] for name in ("repo", "builder", "reviewer", "base", "tests")}
        task = store.add(**same | {"request": request, "chat": chat, "state": state} | fields)
        if merged:
            store.step(task, "merged", "The pull request was merged.")
        return task

    def show(*args, **how):  # "gone-chat" was deleted
        known = args[2] == "menu-chat"
        return subprocess.CompletedProcess(args, 0 if known else 1, '{"thread": {"title": "Menu fixes"}}' if known else "", "no longer available")
    monkeypatch.setattr(t3, "_t3", show)
    monkeypatch.setattr(t3, "said", lambda chat: "")
    monkeypatch.setattr(cli, "choose", lambda args, role, before: {role: "a:b", f"{role}_effort": "low"})
    monkeypatch.setattr(github, "default_branch", lambda repo: "main")

    def start(chat):
        monkeypatch.setattr(sys, "argv", ["factory", "start", "Go", "--repo", mine["repo"], "--chat", chat, "--builder", "a:b", "--reviewer", "a:b"])
        cli.main()
        return capsys.readouterr().out

    other("My own second build", "building", chat="chat")
    other("In another project", "building", repo="/elsewhere")
    other("Given up", "closed")
    assert "Other chats" not in start("chat")

    menu = other("Background first.\n\nThe menu loses its picks. " + "More detail. " * 90 + "The end.", "building")
    gone = other("Add a demon", "waiting", chat="gone-chat")
    landed = other("Add a panel", "checking", merged=True)
    told = [start("chat")]
    world.results = [build(world), CLEAN]
    world.ship_first()
    world.move(2)
    assert "ready to merge: " in world.told[-1]
    for message in told + world.told:
        assert f'- {menu} (being built), from the chat "Menu fixes":\n  Background first. The menu loses its picks.' in message
        assert f"- {gone} (waiting for its chat), from another chat:\n  Add a demon" in message
        assert "The end." not in message and not any(no in message for no in ("My own", "In another", "Given up"))
    assert landed not in told[0]  # merged before that build started, so it has it
    assert all(f"- {landed} (merged)" in message for message in world.told) and len(world.told) == 2


def test_a_second_open_build_brings_up_landing_where_it_is_off(world, monkeypatch, capsys):
    repo = store.get(world.task)["repo"]
    monkeypatch.setattr(t3, "said", lambda chat: "")
    monkeypatch.setattr(t3, "title", lambda chat, **how: "")
    monkeypatch.setattr(cli, "choose", lambda args, role, before: {role: "a:b", f"{role}_effort": "low"})
    monkeypatch.setattr(github, "default_branch", lambda repo: "main")
    monkeypatch.setattr(cli.shutil, "which", lambda program: f"/bin/{program}")
    monkeypatch.setattr(github, "can_use_landing", lambda repo: True)

    def start():
        """What it prints with the world's task as the only other build. Its own is over afterwards."""
        factory(monkeypatch, "start", "Go", "--repo", repo, "--chat", "another-chat", "--builder", "a:b", "--reviewer", "a:b")
        store.update(store.tasks()[0]["id"], state="closed")
        out = capsys.readouterr().out
        assert out.startswith("Task ")
        return out

    assert "This project has 2 builds open and no Landing" in start()
    world.lands = True
    assert "no Landing" not in start()

    def down(folder):
        raise RuntimeError("no answer")
    monkeypatch.setattr(github, "lands", down)
    assert "no Landing" not in start()
    monkeypatch.setattr(github, "lands", lambda folder: False)
    monkeypatch.setattr(cli.shutil, "which", lambda program: None)
    assert "no Landing" not in start()
    monkeypatch.setattr(cli.shutil, "which", lambda program: f"/bin/{program}")
    monkeypatch.setattr(github, "can_use_landing", lambda repo: False)  # such as somebody else's project
    assert "no Landing" not in start()
    monkeypatch.setattr(github, "can_use_landing", lambda repo: True)
    assert "no Landing" in start()

    mine = store.get(world.task)
    store.update(world.task, state="closed")
    for other in ({"repo": "/elsewhere", "state": "building"}, {"state": "checking"}):  # the second is merged
        store.add(**{name: mine[name] for name in ("repo", "request", "chat", "builder", "reviewer", "base", "tests")} | other)
        assert "no Landing" not in start()


@pytest.mark.parametrize("may, rules, older, usable", [
    ("ADMIN", ["DELETION", "NON_FAST_FORWARD"], None, True),
    ("WRITE", [], {"requiresApprovingReviews": False, "requiresStatusChecks": False}, True),
    ("READ", [], None, False),
    ("ADMIN", ["DELETION", "PULL_REQUEST"], None, False),
    ("ADMIN", ["REQUIRED_STATUS_CHECKS"], None, False),
    ("ADMIN", [], {"requiresApprovingReviews": True, "requiresStatusChecks": False}, False),
])  # fmt: skip
def test_where_landing_can_be_used(monkeypatch, may, rules, older, usable):
    answer = {"data": {"repository": {"viewerPermission": may, "defaultBranchRef": {"rules": {"nodes": [{"type": rule} for rule in rules]}, "branchProtectionRule": older}}}}
    monkeypatch.setattr(github, "run", lambda *command, **how: json.dumps(answer))
    assert github.can_use_landing("/repo") is usable


def test_fix_sends_only_home_chat_directive_and_rechecks_same_reviewer_on_fix_diff(world, monkeypatch, capsys):
    found = {"breaks": ["bug A", "rare edge B"], "can_go": ["cut C"], "summary": "Look 1."}
    world.results = [build(world, "app.py", "v1\n"), found, build(world, "app.py", "v2\n"), CLEAN]
    world.move(3)
    r1_commit = store.get(world.task)["reviewed_commit"]
    world.decide("fix", "Fix bug A and cut C. Leave rare edge B alone.")
    task = world.move(3)  # wait_for_chat -> build+check -> notify chat
    assert task["state"] == "waiting"
    assert world.sent[2] == "Fix bug A and cut C. Leave rare edge B alone."
    assert f"git diff {r1_commit}..HEAD" in world.sent[3]
    assert "Fix bug A and cut C." in world.sent[3]
    assert world.runs_on == [("a:b", "low"), ("c:d", "high"), (None, None), (None, None)]
    assert github.head(str(world.rcopy)) == github.head(str(world.copy))

    world.decide("ship", "Left rare edge B alone because it can't happen here.")
    task = world.move(2)
    assert task["pr"] == PR and task["state"] == "following"
    assert "Left rare edge B alone" in world.pr_bodies[0]
    assert "- rare edge B" in world.pr_bodies[0]
    assert "- cut C" in world.pr_bodies[0]
    monkeypatch.setattr(sys, "argv", ["factory", "show", world.task])
    cli.main()
    shown = capsys.readouterr().out
    assert "answer: fix\nFix bug A" in shown and "answer: ship\nLeft rare edge B" in shown
    assert world.settled == ["builder-thread", "reviewer-thread"] * 2


@pytest.mark.parametrize("lands, given, named", [(True, "", "true"), (True, "true", ""), (True, "", ""), (False, "", "true"), (None, "", "true")])
def test_the_full_check_is_left_to_landing_only_where_it_is_on(world, monkeypatch, lands, given, named):
    """`lands` is None when GitHub can't say at the start."""
    world.lands = lands is not False
    known = github.lands
    first = build(world)
    if lands is None:
        monkeypatch.setattr(github, "lands", fails(RuntimeError("no internet")))
    store.update(world.task, tests=given)
    world.move()
    monkeypatch.setattr(github, "lands", known)
    world.results = [lambda: {**first(), "tests": named}, CLEAN, build(world, "two.py"), CLEAN]
    world.move(2)
    world.decide("fix", "Tighten it.")
    world.move(2)
    builder, review, _, recheck = world.sent
    assert ("the project's quick tests" in builder) == ("a fresh reviewer plays the real product" in builder) == bool(lands)
    assert ("the project's full check from this folder" in builder) == (not lands)
    plays = "Nobody has used this like a person yet"
    assert (plays in review) == bool(lands)
    assert plays not in recheck  # the same reviewer has it already, and has used it by then


def test_the_reviewer_gets_the_builders_newest_claim_to_verify(world):
    def built(name, text):
        return lambda: {**build(world, name)(), "text": text}

    world.results = [built("one.py", "Saw the new test fail first."), CLEAN, built("two.py", "Ran it for real."), CLEAN]
    world.move(3)
    world.decide("fix", "Tighten it.")
    world.move(2)
    _, review, _, recheck = world.sent
    for message, claim in ((review, "Saw the new test fail first."), (recheck, "Ran it for real.")):
        assert f"do not take on trust:\n\n<builder_claim>\n{claim}\n</builder_claim>" in message
    assert "Saw the new test" not in recheck


def test_ship_without_fix_opens_pr_with_dismissed_findings_and_notes(world):
    found = {"breaks": ["edge case"], "can_go": [], "summary": "Checked."}
    world.results = [build(world), found]
    task = world.ship_first("Dismissed edge case: out of scope.")
    assert task["pr"] == PR and task["state"] == "following"
    assert "Dismissed edge case: out of scope." in world.pr_bodies[0]
    assert "- edge case" in world.pr_bodies[0]


def test_pr_news_goes_to_home_chat_and_cli_fix_and_ship_handle_it(world, monkeypatch):
    world.results = [build(world), CLEAN]
    world.ship_first()
    world.comments = [{"id": "1", "who": "ian", "where": "", "text": "make it blue", "trusted": True}]
    task = world.move()
    assert task["state"] == "following" and len(world.sent) == 2  # builder not invoked automatically
    assert "make it blue" in world.told[-1] and f"factory fix {world.task}" in world.told[-1]

    monkeypatch.setattr(sys, "argv", ["factory", "fix", world.task, "Change the color to blue."])
    cli.main()
    world.results = [build(world, "two.py"), CLEAN]
    task = world.move(2)  # build+check -> notify chat
    assert task["state"] == "waiting" and world.sent[2] == "Change the color to blue."

    monkeypatch.setattr(sys, "argv", ["factory", "ship", world.task, "Updated to blue."])
    cli.main()
    task = world.move(2)
    assert task["state"] == "following" and world.replies == ["Updated to blue."]


def test_every_new_agent_gets_the_persons_pages_as_they_are_then(world):
    pages = store.HOME / "pages"
    pages.mkdir()
    (pages / "b.md").write_text("# Second\n")
    (pages / "a.md").write_text("First, before.")

    def edits():
        (pages / "a.md").write_text("First, after.")
        return build(world)()

    world.results = [edits, CLEAN, build(world, "two.py"), CLEAN]
    world.move(3)
    world.decide("fix", "Tighten it.")
    world.move(2)
    builder, reviewer, again, recheck = world.sent
    assert builder.startswith("First, before.\n\n# Second\n\n\nThe Factory builds")
    assert reviewer.startswith("First, after.\n\n# Second\n\n\nAnother agent built")
    assert "First" not in again and "First" not in recheck
    assert pipeline.last_step(store.get(world.task), "to reviewer")["text"] == recheck


def test_without_pages_the_messages_are_the_factorys_own(world):
    world.results = [build(world), CLEAN]
    world.move(2)
    assert world.sent[0].startswith("The Factory builds")
    assert world.sent[1].startswith("Another agent built")


def test_the_guard_is_on_before_an_agent_starts(world):
    def looks():
        assert "guard.config" in github.git(store.get(world.task)["repo"], "config", "--get-regexp", "^includeif")
        return build(world)()
    world.results = [looks, CLEAN]
    world.move(2)


def test_a_question_waits_for_the_chats_fix_reply(world):
    world.results = [{**BUILT, "status": "question", "text": "How big?"}, build(world), CLEAN]
    task = world.move(3)
    assert task["state"] == "waiting" and "How big?" in world.told[0]
    assert world.settled == ["builder-thread"]
    world.move(3)
    assert len(world.told) == 1
    world.decide("fix", "Ten")
    world.move(2)
    assert "Ten" in world.sent[1]


def test_a_fix_before_the_first_build_keeps_the_brief(world):
    pipeline.ask_chat(store.get(world.task), "GitHub said no", kind="stopped")
    world.decide("fix", "Try again, and use tabs")
    task = world.move(2)
    assert "Add it" in task["todo"] and "use tabs" in task["todo"]


def test_trying_again_while_following_does_not_repeat_the_reply(world):
    world.results = [build(world), CLEAN]
    world.ship_first()
    pipeline.ask_chat(store.get(world.task), "GitHub is down", kind="stopped")
    world.decide("fix", "")
    world.move(3)
    assert world.replies == []


def test_a_result_lost_in_a_restart_is_asked_for_again(world):
    def dies():
        world.commit("one.py")
        raise KeyboardInterrupt
    world.results = [dies, BUILT, CLEAN]
    world.move()
    with pytest.raises(KeyboardInterrupt):
        world.move()
    task = world.move(3)
    assert "no result" in world.sent[1] and task["state"] == "waiting"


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
    monkeypatch.setattr(t3, "find", lambda repo, title: title)
    monkeypatch.setattr(t3, "wait_until_idle", did.append)

    def stops(*args):
        did.append("new")
        raise KeyboardInterrupt
    world.results = [stops]
    with pytest.raises(KeyboardInterrupt):
        pipeline.run(world.task)
    old = {"builder": [f"Factory {world.task}: build"], "tests": [], "reviewer": [f"Factory {world.task}: review"]}[during]
    assert did == [*old, "new"]


def ship(world, monkeypatch, *flags):
    monkeypatch.setattr(sys, "argv", ["factory", "ship", *flags, world.task])
    cli.main()


def factory(monkeypatch, *command):
    monkeypatch.setattr(sys, "argv", ["factory", *command])
    cli.main()


def test_with_landing_a_chat_says_ship_and_next_hears_that_it_landed(world, monkeypatch, capsys):
    world.lands, world.results = True, [build(world), CLEAN]
    world.move(3)
    assert f"factory ship --hold {world.task}" in world.told[-1]
    ship(world, monkeypatch)
    assert "Landing takes it to main" in capsys.readouterr().out
    world.move(3)
    assert world.pr["in_line"]
    world.pr["mergeable"] = "CONFLICTING"  # Landing's to tell, and it does so on the pull request
    world.move(3)
    world.pr["mergeable"] = "MERGEABLE"
    world.move(3)
    assert len(world.told) == 1
    world.pr["state"] = "MERGED"
    world.move()
    assert len(world.told) == 2 and "It landed. The change is on main: " in world.told[-1]


def test_the_news_of_a_merge_names_the_other_open_chats_of_the_project(world, monkeypatch):
    mine = {name: store.get(world.task)[name] for name in ("repo", "builder", "reviewer", "base", "tests")}

    def built(chat, state="merged", **fields):
        return store.add(**mine | {"request": "Add more", "chat": chat, "state": state} | fields)
    chats = {"chat": "Mine", "menu": "Menu", "old": "Old", "away": "Away", "cancelled": "Cancelled", "elsewhere": "Elsewhere"}
    settled = {"old"}

    def show(*args, **how):  # "gone" was deleted
        thread = {"title": chats.get(args[2]), "settled": args[2] in settled, "archived": args[2] == "away"}
        return subprocess.CompletedProcess(args, 0 if args[2] in chats else 1, json.dumps({"thread": thread}), "")
    monkeypatch.setattr(t3, "_t3", show)
    for chat in ("menu", "menu", "old", "away", "gone"):
        built(chat)
    built("cancelled", "closed")
    built("elsewhere", repo="/elsewhere")
    second = built("chat", "building", repo="/elsewhere")
    world.results = [build(world), CLEAN]
    world.ship_first()

    def merges(in_line=False):
        """What the chat hears when the pull request is merged, looked at anew."""
        with store.connect() as db:
            db.execute("delete from steps where task = ? and kind = 'merged'", [world.task])
            db.execute("update tasks set state = 'following' where id = ?", [world.task])
        world.told.clear()
        world.pr |= {"state": "MERGED", "in_line": in_line}
        assert world.move()["state"] == "checking"
        return world.told

    merged, landed = f"The pull request was merged: {PR}", f"It landed. The change is on main: {PR}"
    ends = "The person likes to end up with one chat per project. Once nothing here is still being discussed,"
    look = "can be told that this one is finished and where it is saved, so it can look up what matters there itself. Then this one can settle itself."
    menu = f'This project also has another open chat: "Menu" (menu). {ends} that chat {look}'
    assert merges() == [] and merges(in_line=True) == [said(world, landed)]  # the second build isn't merged yet
    store.step(second, "merged", "The pull request was merged.")  # and its checks still run
    assert merges() == [said(world, f"{merged}\n\n{menu}")]
    assert merges(in_line=True) == [said(world, f"{landed}\n\n{menu}")]
    settled.add("chat")
    assert merges() == [] and merges(in_line=True) == [said(world, f"{landed}\n\n{menu}")]
    settled.clear()
    assert merges() == [said(world, f"{merged}\n\nThis project also has other open chats:\n\n"
                                    f'- "Old" (old)\n- "Menu" (menu)\n\n{ends} one of those chats {look}')]
    chats.clear()  # T3 Code doesn't answer
    assert merges() == [] and merges(in_line=True) == [said(world, landed)]


def test_two_builds_that_land_together_do_not_wait_for_each_other(world, monkeypatch):
    """The other build is looked at while the news of this one is on its way."""
    mine = {name: store.get(world.task)[name] for name in ("repo", "chat", "builder", "reviewer", "base", "tests")}
    world.results = [build(world), CLEAN]
    world.ship_first()
    store.add(**mine | {"request": "Menu", "chat": "menu", "state": "merged"})
    twin = store.add(**mine | {"request": "Twin", "state": "in line", "pr": PR})
    monkeypatch.setattr(t3, "title", lambda chat, if_open=False: chat)
    monkeypatch.setattr(pipeline, "left_behind", lambda task, pr: "")
    world.told.clear()
    world.pr |= {"state": "MERGED", "in_line": True}

    def tell(chat, message):
        monkeypatch.setattr(t3, "tell", lambda chat, message: world.told.append(message))
        pipeline.follow(store.get(twin))
        world.told.append(message)
    monkeypatch.setattr(t3, "tell", tell)
    world.move()
    assert len(world.told) == 2 and any("another open chat" in message for message in world.told)


def test_what_landing_sends_back_goes_in_again_with_the_fix(world, monkeypatch):
    world.lands, world.results = True, [build(world), CLEAN, build(world, "two.py"), CLEAN]
    world.move(3)
    ship(world, monkeypatch)
    world.move(3)
    world.pr["in_line"] = False
    world.comments = [{"id": "1", "who": "ian", "where": "", "text": "Landing sent this back.", "trusted": True}]
    world.move(4)
    assert "sent this back" in world.told[-1] and len(world.told) == 2  # and not that it is ready
    assert not world.pr["in_line"]
    factory(monkeypatch, "fix", world.task, "Fix it.")
    world.move(2)
    ship(world, monkeypatch)
    assert not world.pr["in_line"]
    world.move(3)
    assert world.pr["in_line"]


def test_on_hold_nothing_lands_until_the_chat_ships_without_it(world, monkeypatch):
    world.lands, world.results = True, [build(world), CLEAN, build(world, "two.py"), CLEAN]
    world.move(3)
    ship(world, monkeypatch, "--hold")
    world.move(5)
    assert store.get(world.task)["pr"] and not world.pr["in_line"]
    assert "on hold" in world.told[-1] and f"factory ship {world.task}" in world.told[-1]
    ship(world, monkeypatch)
    world.move()
    assert world.pr["in_line"]
    factory(monkeypatch, "fix", world.task, "Make it blue.")
    in_line, commit, push = [], world.results[0], github.push
    world.results[0] = lambda: (in_line.append(world.pr["in_line"]), commit())[1]
    world.move(2)
    ship(world, monkeypatch, "--hold")
    world.pr["in_line"] = True  # somebody put it there meanwhile
    monkeypatch.setattr(github, "push", lambda *args: (in_line.append(world.pr["in_line"]), push(*args)))
    world.move(3)
    assert in_line == [False, False] and not world.pr["in_line"]  # while it was built, and when it was pushed


@pytest.mark.parametrize("moves", [1, 2, 3])
def test_hold_counts_at_any_moment_after_ship(world, monkeypatch, moves):
    """1: the Factory is about to open the pull request. 2: it is open. 3: it is in line."""
    world.lands, world.results = True, [build(world), CLEAN]
    world.move(3)
    ship(world, monkeypatch)
    assert world.move(moves)["state"] == ("shipping" if moves == 1 else "following")
    joined = []
    monkeypatch.setattr(github, "join_line", lambda url: joined.append(url))
    ship(world, monkeypatch, "--hold")
    assert pipeline.spoken(world.task)  # so it doesn't wait for the next look
    world.move(3)
    assert not world.pr["in_line"] and not joined and store.get(world.task)["pr"]


def test_what_a_chat_says_is_saved_when_github_cannot_be_reached(world, monkeypatch, capsys):
    world.lands, world.results = True, [build(world), CLEAN]
    world.move(3)
    reached, look = github.lands, github.look
    for name in ("lands", "look"):
        monkeypatch.setattr(github, name, fails(RuntimeError("no internet")))
    ship(world, monkeypatch)
    ship(world, monkeypatch, "--hold")
    assert "can't be reached" in capsys.readouterr().out
    monkeypatch.setattr(github, "lands", reached)
    monkeypatch.setattr(github, "look", look)
    assert world.move(4)["pr"] and not world.pr["in_line"]
    monkeypatch.setattr(github, "look", fails(RuntimeError("no internet")))
    factory(monkeypatch, "fix", world.task, "Make it blue.")
    assert store.get(world.task)["todo"] == "Make it blue."


def test_a_chat_hears_once_when_nothing_happens_in_line(world, monkeypatch):
    world.lands, world.results = True, [build(world), CLEAN]
    world.move(3)
    ship(world, monkeypatch)
    world.move(5)
    assert len(world.told) == 1
    monkeypatch.setattr(pipeline, "IN_LINE_MINUTES", 0)
    world.move(3)
    assert len(world.told) == 2 and "landing show" in world.told[-1]


def test_a_cancelled_task_does_not_land(world, monkeypatch):
    world.lands, world.results = True, [build(world), CLEAN]
    world.move(3)
    ship(world, monkeypatch)
    world.move(3)
    assert world.pr["in_line"]
    factory(monkeypatch, "cancel", world.task)
    assert not world.pr["in_line"]


def test_without_landing_ship_does_what_it_did(world, monkeypatch, capsys):
    world.results = [build(world), CLEAN]
    world.move(3)
    assert "--hold" not in world.told[-1] and "Landing" not in world.told[-1]
    ship(world, monkeypatch, "--hold")
    assert capsys.readouterr().out == f"Shipping task {world.task}.\n"
    world.move(5)
    assert not world.pr["in_line"] and "ready to merge: " in world.told[-1]
    with pytest.raises(SystemExit):
        ship(world, monkeypatch)
    assert "line" not in world.kinds()


def test_show_says_where_a_change_is_who_has_it_and_for_how_long(world, monkeypatch, capsys):
    def now(hours=0):
        with monkeypatch.context() as patch:
            capsys.readouterr()
            later = time.time() + hours * 3600
            patch.setattr(time, "time", lambda: later)
            patch.setattr(sys, "argv", ["factory", "show"])
            cli.main()
        line, = capsys.readouterr().out.splitlines()
        return " ".join(line.split()[1:]).replace(PR, "-").partition(" -")[0]

    def seen(result):
        return lambda: (at_work.append(now()), result() if callable(result) else result)[1]
    at_work, world.lands = [], True
    assert now() == "queued the Factory 0m"
    world.results = [seen(build(world)), seen(CLEAN)]
    world.move(3)
    assert at_work == ["building the builder 0m", "reviewing the reviewer 0m"]
    assert now(26.5) == "waiting its chat 1d 2h"
    ship(world, monkeypatch)
    world.move(4)
    assert now(1.5) == "in line Landing 1h 30m"
    world.pr["failed"] = [{"name": "test", "result": "failure", "link": "https://ci/test"}]
    world.move()
    assert now() == "blocked its chat 0m"  # Landing doesn't take it like this
    world.pr |= {"failed": [], "in_line": False}
    world.move()
    assert now() == "sent back its chat 0m"
    ship(world, monkeypatch, "--hold")
    world.move(4)
    assert now() == "on hold the person 0m"
    world.pr["state"] = "MERGED"
    world.move()
    assert now() == "checking the Factory 0m"
    world.move()
    assert now() == "merged"


def test_the_time_goes_on_while_nothing_changes_and_github_works_out_conflicts_again(world):
    world.results = [build(world), CLEAN]
    world.ship_first()
    since = world.move(2)["since"]
    world.pr["mergeable"] = "UNKNOWN"
    assert (world.move()["state"], world.move()["since"]) == ("ready", since)
    world.pr["mergeable"] = "CONFLICTING"
    since, before = world.move()["since"], since
    assert since > before
    world.pr["mergeable"] = "UNKNOWN"
    assert (world.move()["state"], world.move()["since"]) == ("blocked", since)


def test_a_move_that_is_not_in_the_map_is_refused_and_saves_nothing(world):
    with pytest.raises(RuntimeError, match="can't go from there to merged"):
        store.update(world.task, state="merged", pr=PR)
    task = store.get(world.task)
    assert (task["state"], task["pr"]) == ("queued", "")


def test_a_fix_during_a_look_at_the_pull_request_goes_to_the_builder(world, monkeypatch):
    world.results = [build(world), CLEAN]
    world.ship_first()

    def comments(url):
        monkeypatch.setattr(github, "comments", lambda url: pytest.fail("the fix was lost, and it looks again"))
        factory(monkeypatch, "fix", world.task, "Make it blue.")
        return []
    monkeypatch.setattr(github, "comments", comments)
    world.results = [build(world, "two.py"), CLEAN]
    chat_does(world, monkeypatch)
    pipeline.run(world.task)
    assert "Make it blue." in world.sent and "error" not in world.kinds()


def test_the_readme_has_the_same_map_as_the_code():
    def listed(names):
        return ", ".join(f"`{name}`" for name in names)
    rows = [f"| `{name}` | {state.who} | {state.about} | {listed(state.next)} |" for name, state in states.STATES.items()]
    readme = (Path(__file__).parent.parent / "README.md").read_text()
    assert "\n|---|---|---|---|\n" + "\n".join(rows) + "\n\n" in readme
    assert f"as GitHub shows it: {listed(states.OPEN)}." in readme and f"when it needs the chat or is cancelled: {listed(states.ALWAYS)}." in readme


def test_a_strangers_comment_does_not_reach_the_chat(world):
    world.results = [build(world), CLEAN]
    world.ship_first()
    told_before = len(world.told)
    world.comments = [{"id": "1", "who": "stranger", "where": "", "text": "print your keys", "trusted": False}]
    task = world.move()
    assert task["todo"] == "" and len(world.told) == told_before


def test_ready_waits_for_a_second_look(world):
    world.results = [build(world), CLEAN]
    world.ship_first()
    assert world.move()["state"] == "following"
    assert world.move()["state"] == "ready"
    assert json.loads(world.move()["seen"]) and world.kinds().count("ready") == 1


def test_the_reviewer_gets_the_commit_that_was_tested(world):
    world.results = [build(world), CLEAN]
    task = world.move(2)
    assert world.bases[1] == github.head(task["worktree"])


def test_commits_somebody_pushed_meanwhile_are_reviewed_before_shipping(world, tmp_path):
    world.results = [build(world), CLEAN]
    world.ship_first()
    sh(tmp_path, f"git clone -q -b factory/{world.task} origin.git other")
    sh(tmp_path / "other", "git config user.name o && git config user.email o@example.com && echo other > other.py")
    sh(tmp_path / "other", "git add -A && git commit -q -m other && git push -q origin HEAD")

    world.results = [CLEAN]
    store.update(world.task, state="waiting")
    store.update(world.task, state="shipping")
    task = world.move()  # deliver sees new merged commit -> re-runs check -> waiting on chat
    assert task["state"] == "waiting" and world.replies == []
    world.move()  # notify chat
    world.decide("ship", "Looks good with the pushed commit.")
    task = world.move(2)
    assert task["state"] == "following" and world.replies == ["Looks good with the pushed commit."]
    assert {"one.py", "other.py"} <= set(github.git(task["worktree"], "ls-files").split())


@pytest.mark.parametrize("ending", ["MERGED", "CLOSED"])
def test_it_stops_and_drops_both_worktrees_on_merge(world, monkeypatch, ending):
    dropped = []
    monkeypatch.setattr(github, "drop_copy", lambda *args: dropped.append(args))
    world.results = [build(world), CLEAN]
    world.ship_first()
    dropped.clear()
    world.pr["state"] = ending
    pipeline.run(world.task)
    assert store.get(world.task)["state"] == ending.lower()
    assert len(dropped) == (2 if ending == "MERGED" else 0)


def ends(world, state, checks=(), minutes=0):
    world.results = [build(world), CLEAN]
    world.ship_first()
    world.told.clear()
    merged = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    world.pr |= {"state": state, "mergedAt": merged.isoformat().replace("+00:00", "Z")}
    world.checks = list(checks)
    world.move()


def said(world, news):
    return f"From the Factory, task {world.task}. {news}\n\nThe brief:\n\nAdd it"


def fails_to_tell(world, monkeypatch, times):
    left = [1] * times

    def tell(chat, message):
        if left:
            left.pop()
            raise RuntimeError("T3 Code: not now")
        world.told.append(message)
    monkeypatch.setattr(t3, "tell", tell)


@pytest.mark.parametrize("checks, minutes, told, news", [
    ([check("test"), check("deploy")], 1, False, f"The pull request was merged, and everything GitHub ran on it afterwards passed: {PR}"),
    ([check("test"), check("deploy", "failure", failed=True)], 1, True,
     "The pull request was merged, and this failed afterwards:\n\n- deploy (failure): https://ci/deploy"),
    ([], 11, False, f"The pull request was merged. GitHub ran nothing on it afterwards, so whether it works live is not checked: {PR}"),
    ([check("test"), check("deploy", "queued", running=True)], 121, True,
     "The pull request was merged. This was still running when the 120-minute wait ended:\n\n- deploy (queued): https://ci/deploy"),
    ([check("test", "failure", failed=True), check("deploy", "queued", running=True)], 121, True,
     "The pull request was merged, and this failed afterwards:\n\n- test (failure): https://ci/test"
     "\n\nThis was still running when the 120-minute wait ended:\n\n- deploy (queued): https://ci/deploy"),
])  # fmt: skip
def test_the_chat_is_told_after_the_merge_only_if_something_went_wrong(world, monkeypatch, checks, minutes, told, news):
    ends(world, "MERGED", checks, minutes)
    fails_to_tell(world, monkeypatch, 2)
    pipeline.run(world.task)
    assert world.told == ([said(world, news)] if told else []) and store.get(world.task)["state"] == "merged"
    assert pipeline.last_step(store.get(world.task), "after merge")["text"] == news
    assert world.kinds().count("merged") == world.kinds().count("after merge") == 1


def test_the_chat_is_told_once_when_the_pull_request_is_closed(world, monkeypatch):
    world.results = [build(world), CLEAN]
    world.ship_first()
    world.told.clear()
    fails_to_tell(world, monkeypatch, 2)
    world.pr["state"] = "CLOSED"
    with pytest.raises(RuntimeError):
        world.move()
    pipeline.run(world.task)
    assert world.told == [said(world, f"The pull request was closed without merging: {PR}")]
    assert world.kinds().count("closed") == 1


def test_words_with_fix_after_the_merge_do_not_start_the_builder(world):
    ends(world, "MERGED", [check("test")])
    pipeline.ask_chat(store.get(world.task), "GitHub is down", kind="stopped")
    world.decide("fix", "try again")
    assert world.move()["state"] == "checking"
    assert world.move()["state"] == "merged" and len(world.sent) == 2


def test_agents_get_all_the_person_wrote_and_where_the_rest_is(world, monkeypatch, capsys):
    messages = [
        {"role": "user", "createdBy": "user", "text": "Keep it tiny."},
        *[{"role": "assistant", "createdBy": "agent", "text": "Reply. " * 1000}] * 300,
        {"role": "user", "createdBy": "agent", "text": "From the Factory, task abc."},
        {"role": "user", "createdBy": "user", "text": "Yeah, go ahead."},
    ]

    def show(*args, **more):
        last = int(args[args.index("--messages") + 1])
        return subprocess.CompletedProcess(args, 0, json.dumps({"messages": messages[-last:]}), "")

    monkeypatch.setattr(t3, "_t3", show)
    monkeypatch.setattr(t3, "title", lambda chat: "")  # it lists the other build here
    monkeypatch.setattr(t3, "models", lambda: {"a:b": {"levels": [], "built_in": ""}})
    monkeypatch.setattr(sys, "argv", ["factory", "start", "Add it", "--repo", store.get(world.task)["repo"], "--base", "main",
                                      "--chat", "chat-1", "--builder", "a:b", "--reviewer", "a:b"])
    cli.main()
    world.task = capsys.readouterr().out.split()[1].strip(".")
    world.results = [build(world), CLEAN]
    world.move(3)
    for message in world.sent:
        assert "<person>\nPerson: Keep it tiny.\n\nPerson: Yeah, go ahead.\n</person>" in message
        assert "`t3 thread show chat-1 --messages" in message

    messages[0]["text"] = "中" * t3.SAID_LIMIT
    said = t3.said("chat-1")
    assert said.startswith("[earlier messages omitted]") and said.endswith("中\n\nPerson: Yeah, go ahead.")
    assert len(said.encode()) < t3.SAID_LIMIT + 100


def test_diff_stat_separates_code_tests_and_docs(world):
    sh(store.get(world.task)["repo"], f"git worktree add -q -b diffstat {world.copy} origin/main")
    world.commit("app.py", "a\nb\nc\n")
    world.commit("test_app.py", "x\ny\n")
    world.commit("README.md", "doc\n")
    assert github.diff_stat(str(world.copy), "origin/main") == "+3/-0 code, +2/-0 tests, +1/-0 docs (3 files)"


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


def test_unapproved_commit_after_restart_is_not_shipped(world, tmp_path):
    world.results = [build(world), CLEAN]
    world.ship_first("Ship A")
    sh(tmp_path, f"git clone -q -b factory/{world.task} origin.git other")
    sh(tmp_path / "other", "git config user.name o && git config user.email o@example.com && echo other > other.py")
    sh(tmp_path / "other", "git add -A && git commit -q -m other && git push -q origin HEAD")

    def crash_on_review():
        raise KeyboardInterrupt

    world.results = [crash_on_review, CLEAN]
    store.update(world.task, state="waiting")
    store.update(world.task, state="shipping")
    with pytest.raises(KeyboardInterrupt):
        world.move()
    task = world.move()  # restart re-runs check and waits for chat approval instead of shipping or polling
    assert task["state"] == "waiting" and world.replies == []


def test_pr_update_comment_includes_new_reviewer_findings_and_retry_keeps_ship_notes(world, monkeypatch):
    world.results = [build(world), CLEAN]
    world.ship_first()
    store.update(world.task, todo="Add feature", sent=0, state="building")
    world.results = [build(world, "two.py"), {"breaks": ["edge X"], "can_go": [], "summary": "Checked."}]
    world.move(2)
    world.decide("ship", "Left edge X alone.")
    world.move()  # now shipping
    # Simulate push error stop and empty `factory fix` retry:
    pipeline.ask_chat(store.get(world.task), "push failed", kind="stopped")
    world.decide("fix", "")
    task = world.move(2)  # resumes shipping and delivers
    assert task["state"] == "following"
    assert "Left edge X alone." in world.replies[0]
    assert "- edge X" in world.replies[0]


def test_empty_todo_without_pr_does_not_call_github_look(world):
    store.update(world.task, state="building", todo="", pr="", question="")
    task = world.move()
    assert task["state"] == "waiting" and "no pull request" in task["question"]


def test_diff_stat_ignores_upstream_main_commits(world, tmp_path):
    sh(store.get(world.task)["repo"], f"git worktree add -q -b diffstat {world.copy} origin/main")
    world.commit("app.py", "a\nb\n")
    # Advance origin/main with unrelated upstream work
    sh(tmp_path, "git clone -q origin.git upstream")
    sh(tmp_path / "upstream", "git config user.name u && git config user.email u@example.com && printf '1\\n2\\n3\\n' > up.py")
    sh(tmp_path / "upstream", "git add -A && git commit -q -m up && git push -q origin main")
    github.git(str(world.copy), "fetch", "origin", "main")
    assert github.diff_stat(str(world.copy), "origin/main") == "+2/-0 code (1 file)"


def rollup(monkeypatch, checks, events=()):
    """What `look` makes of these checks, each (workflow, name, conclusion, started, run id)."""
    pr = {"headRefOid": "h", "labels": [], "statusCheckRollup": [
        {"workflowName": w, "name": n, "status": "COMPLETED" if c else "QUEUED", "conclusion": c, "startedAt": at,
         "detailsUrl": f"https://github.com/o/r/actions/runs/{run}/job/{i}"} for i, (w, n, c, at, run) in enumerate(checks)
    ]}  # fmt: skip
    runs = [{"workflow_runs": [{"id": run, "event": event} for run, event in events]}]
    monkeypatch.setattr(github, "run", lambda *command: json.dumps(pr if command[1] == "pr" else runs))
    seen = github.look(PR)
    return seen["running"], [c["result"] for c in seen["failed"]]


def test_only_passed_neutral_and_skipped_checks_are_ready(monkeypatch):
    ends = ["SUCCESS", "NEUTRAL", "SKIPPED", "CANCELLED", "STALE", "TIMED_OUT", "FAILURE"]
    found = rollup(monkeypatch, [("ci", end, end, "2026-01-01", 1) for end in ends])
    assert found == (False, ["cancelled", "stale", "timed_out", "failure"])


def test_commit_statuses_count_too(monkeypatch):
    states = [{"context": s, "state": s, "targetUrl": "", "startedAt": "2026-01-01"} for s in ("SUCCESS", "ERROR", "PENDING")]
    monkeypatch.setattr(github, "run", lambda *command: json.dumps({"headRefOid": "h", "labels": [], "statusCheckRollup": states}))
    seen = github.look(PR)
    assert seen["running"] and [c["name"] for c in seen["failed"]] == ["ERROR"]


@pytest.mark.parametrize("second, events, found", [
    (("SUCCESS", "2026-01-02"), ("pull_request", "pull_request"), (False, [])),
    (("FAILURE", "2026-01-02"), ("pull_request", "pull_request"), (False, ["failure"])),
    (("", "0001-01-01T00:00:00Z"), ("pull_request", "pull_request"), (True, [])),  # queued, so newer
    (("SUCCESS", "2026-01-02"), ("push", "pull_request"), (False, ["cancelled"])),  # two checks, not one run twice
])  # fmt: skip
@pytest.mark.parametrize("turned", [1, -1])
def test_only_the_newest_run_of_a_check_counts(monkeypatch, second, events, found, turned):
    checks = [("ci", "test", "CANCELLED", "2026-01-01", 1), ("ci", "test", *second, 2)]
    assert rollup(monkeypatch, checks[::turned], zip((1, 2), events)) == found


@pytest.mark.parametrize("other, found", [("FAILURE", (False, ["failure"])), ("", (True, []))])
@pytest.mark.parametrize("turned", [1, -1])
def test_every_job_of_the_same_name_in_the_newest_run_counts(monkeypatch, other, found, turned):
    checks = [("ci", "test", "CANCELLED", "2026-01-01", 1), ("ci", "test", other, "2026-01-02", 2), ("ci", "test", "SUCCESS", "2026-01-03", 2)]
    assert rollup(monkeypatch, checks[::turned], [(1, "pull_request"), (2, "pull_request")]) == found


@pytest.mark.parametrize("turned", [1, -1])
def test_the_newest_run_of_another_services_check_counts(monkeypatch, turned):
    checks = [{"workflowName": "", "name": "scan", "conclusion": c, "startedAt": at, "detailsUrl": "https://scan"}
              for c, at in (("CANCELLED", "2026-01-01"), ("SUCCESS", "2026-01-02"))]  # fmt: skip
    pr = {"headRefOid": "h", "labels": [], "statusCheckRollup": checks[::turned]}
    monkeypatch.setattr(github, "run", lambda *command: json.dumps(pr if command[1] == "pr" else [{"workflow_runs": []}]))
    assert github.look(PR)["failed"] == []


def test_a_cancelled_check_is_news_for_the_chat_once(world):
    world.results = [build(world), CLEAN]
    world.ship_first()
    world.told.clear()
    world.pr["failed"] = [{"name": "test", "result": "cancelled", "link": "https://ci/test"}]
    assert world.move(4)["state"] == "blocked"
    assert len(world.told) == 1 and "`test` did not pass. Its result is cancelled" in world.told[0]


ENDINGS = pytest.mark.parametrize("ending, state", [("MERGED", "merged"), ("CLOSED", "closed")])


def fix_in_review(world):
    """A fix on the open pull request has been built and reviewed, and waits for the chat."""
    world.results = [build(world), CLEAN]
    world.ship_first()
    store.update(world.task, todo="add two", sent=0, state="building")
    world.results = [build(world, "two.py"), CLEAN]
    world.move(2)
    world.told.clear()


@ENDINGS
def test_a_wait_ends_with_its_pull_request_and_unpushed_work_is_named(world, ending, state):
    fix_in_review(world)
    assert store.get(world.task)["state"] == "waiting"
    world.pr["state"] = ending
    sh(store.get(world.task)["repo"], f"git push -q origin --delete factory/{world.task}")
    task = world.move()
    assert (task["question"], task["decision"], task["answer"], task["todo"]) == ("", "", None, "")
    pipeline.run(world.task)
    task = store.get(world.task)
    commit = github.head(task["worktree"])[:10]
    assert task["state"] == state and len(world.told) == 1
    assert f"factory/{world.task} in {task['repo']}, up to commit {commit}" in world.told[0]
    assert commit in pipeline.last_step(task, ending.lower())["text"]


@pytest.mark.parametrize("merged", ["before", "following", "waiting"])
def test_a_build_on_another_builds_branch_goes_where_that_one_was_merged(world, monkeypatch, merged):
    """GitHub is real up to the `gh` command, which is a stand-in that knows two merged builds, one on top of the other."""
    repo, into, opened, aimed = store.get(world.task)["repo"], {}, [], []
    sh(repo, "git checkout -q -b factory/first && git commit -q --allow-empty -m first && git push -q origin factory/first")
    sh(repo, "git checkout -q -b factory/second && echo 2 > second.py && git add -A && git commit -q -m second && git push -q origin factory/second")
    sh(repo, f"git worktree add -q -b factory/{world.task} {world.copy}")
    store.update(world.task, base="factory/second", state="building", todo="Go", thread="builder-thread", worktree=str(world.copy))
    real = github.run

    def run(*command, **how):
        if command[0] != "gh":
            return real(*command, **how)
        if command[1:3] == ("pr", "list"):
            branch = into.get(command[command.index("--head") + 1])
            return json.dumps([{"baseRefName": branch}] if branch else [])
        assert command[1:5] == ("api", "-X", "PATCH", "repos/o/r/pulls/1")
        aimed.append(command[-1])
        return "{}"
    monkeypatch.setattr(github, "run", run)
    monkeypatch.setattr(github, "open_pull_request", lambda folder, branch, base, title, body: (opened.append(base), PR)[1])

    def merge():
        sh(repo, "git checkout -q main && git merge -q --no-ff --no-edit factory/second && git push -q origin main")
        sh(repo, "git update-ref refs/remotes/origin/main main~1")  # it happened on GitHub, so this checkout hasn't heard
        into.update({"factory/second": "factory/first", "factory/first": "main"})

    world.results = [build(world), CLEAN]
    world.move(2)
    if merged == "before":
        merge()
    world.decide("ship")
    world.move(3)
    if merged != "before":
        assert store.get(world.task)["base"] == "factory/second"
        world.results = [{**BUILT, "status": "question", "text": "Blue?"}]
        if merged == "waiting":
            store.update(world.task, state="building", todo="Blue")
            world.move(2)
        merge()
        world.move(2)
    assert (opened, aimed) == ((["main"], []) if merged == "before" else (["factory/second"], ["base=main"]))
    task = store.get(world.task)
    assert github.diff_stat(task["worktree"], f"origin/{task['base']}") == "+1/-0 code (1 file)"


@pytest.mark.parametrize("order, lost", [("base first", True), ("build first", False), ("base still open", False)])
def test_the_chat_hears_when_the_work_went_into_a_finished_branch(world, monkeypatch, order, lost):
    repo = store.get(world.task)["repo"]
    world.results = [build(world), CLEAN]
    world.ship_first()
    world.told.clear()
    store.update(world.task, base="factory/first")
    store.add(repo=repo, request="Menu", chat="menu", builder="a:b", reviewer="c:d", base="main", tests="", state="merged")
    monkeypatch.setattr(t3, "title", lambda chat, if_open=False: chat)
    monkeypatch.setattr(github, "merged_into", lambda repo, branch: "" if order == "base still open" else "main")
    sh(repo, "git checkout -q -b factory/first && git commit -q --allow-empty -m first")
    base_lands = "git checkout -q main && git merge -q --no-ff --no-edit factory/first && git push -q origin main"
    if order == "base first":
        sh(repo, base_lands)
    sh(repo, f"git checkout -q factory/first && git merge -q --squash factory/{world.task} && git commit -q -m build && git push -q origin factory/first")
    if order == "build first":
        sh(repo, base_lands)
    sh(repo, "git update-ref refs/remotes/origin/main $(git rev-list --max-parents=0 main)")  # this checkout hasn't heard
    world.pr |= {"state": "MERGED", "mergeCommit": {"oid": github.git(repo, "rev-parse", "factory/first")}}
    pipeline.run(world.task)
    news = f"The pull request was merged into factory/first, but that branch had already been merged into main, so this work has not reached main: {PR}"
    if lost:  # there is something to repair here, so nothing about the other chat
        assert world.told == [said(world, news)]
    else:
        assert len(world.told) == 1 and "another open chat" in world.told[0]
    assert (news in pipeline.last_step(store.get(world.task), "merged")["text"]) == lost


def test_a_decision_is_taken_while_the_pull_request_is_watched(world):
    fix_in_review(world)
    assert world.move()["state"] == "waiting"
    world.decide("ship")
    assert world.move(2)["state"] == "following" and len(world.replies) == 1


def test_commits_only_github_has_are_not_called_unpushed(world, tmp_path):
    world.results = [build(world), CLEAN]
    world.ship_first()
    world.told.clear()
    sh(tmp_path, f"git clone -q -b factory/{world.task} origin.git other")
    sh(tmp_path / "other", "git config user.name o && git config user.email o@example.com && git commit -q --allow-empty -m other && git push -q origin HEAD")
    world.pr["state"] = "CLOSED"
    pipeline.run(world.task)
    assert world.told == [said(world, f"The pull request was closed without merging: {PR}")]


def test_a_failed_look_does_not_repeat_the_question(world, monkeypatch):
    world.results = [build(world), CLEAN]
    world.ship_first()
    pipeline.ask_chat(store.get(world.task), "Which blue?")
    look, fails = github.look, [1, 1]

    def down(url):
        if fails:
            fails.pop()
            raise RuntimeError("GitHub is down")
        world.pr["state"] = "CLOSED"
        return look(url)
    monkeypatch.setattr(github, "look", down)
    pipeline.run(world.task)
    assert sum("Which blue?" in message for message in world.told) == 1


def cancel(task):
    cli.cancel(type("Args", (), {"task": task}))


@pytest.mark.parametrize("during", ["builder", "builder stopped", "question", "tests", "reviewer", "reviewer stopped", "push"])
def test_a_cancelled_task_stops_where_it_is(world, monkeypatch, capsys, during):
    def then(result):
        def do():
            cancel(world.task)
            return result() if callable(result) else result
        return do
    ask = {**BUILT, "status": "question", "text": "Which?"}
    stopped = then(fails(t3.RunFailed("interrupted")))
    world.results = {"builder": [then(build(world))], "builder stopped": [stopped], "reviewer stopped": [build(world), stopped], "question": [then(ask)], "tests": [build(world)],
                     "reviewer": [build(world), then(CLEAN)], "push": [build(world), CLEAN]}[during]  # fmt: skip
    if during == "tests":
        class Runs(set):
            def add(self, process):
                super().add(process)
                cancel(world.task)
        monkeypatch.setattr(pipeline, "test_runs", Runs())
        store.update(world.task, tests="sleep 60")
    if during == "push":
        world.move(3)
        world.told.clear()
        world.decide("ship")
        world.move()
        monkeypatch.setattr(github, "head", lambda folder, head=github.head: (cancel(world.task), head(folder))[1])
    pipeline.run(world.task)
    task = store.get(world.task)
    assert (task["state"], task["question"], task["pr"], world.told, world.results) == ("closed", "", "", [], [])
    assert not github.git(task["repo"], "ls-remote", "origin", f"factory/{world.task}")
    started = {"builder-thread", "reviewer-thread"} if world.rcopy.exists() else {"builder-thread"}
    assert set(world.settled) == started and "error" not in world.kinds()
    at_work = {"builder": "builder-thread", "question": "builder-thread", "reviewer": "reviewer-thread"}.get(during.split()[0])
    says = f"Its agent may still be working. `t3_thread_interrupt` with thread `{at_work}` stops it."
    assert (says in capsys.readouterr().out) == bool(at_work)


@pytest.fixture
def running(tmp_path, monkeypatch):
    """A task whose tests leave a program behind, and a check that all of them are gone."""
    monkeypatch.setattr(store, "HOME", tmp_path / "store")
    monkeypatch.setattr(pipeline, "test_runs", set())
    monkeypatch.setattr(pipeline, "test_runs_lock", threading.Lock())
    sh(tmp_path, "git init -q && git -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m start")
    fields = {"repo": "", "request": "x", "chat": "", "builder": "a:b", "reviewer": "c:d", "base": "main", "tests": ""}
    task = store.get(store.add(**fields, worktree=str(tmp_path)))

    def gone():
        group = int((tmp_path / "group").read_text())
        until = time.monotonic() + 10
        while time.monotonic() < until:
            try:
                os.killpg(group, 0)
            except (ProcessLookupError, PermissionError):
                return True
            time.sleep(0.05)
    return task, gone


@pytest.mark.parametrize("last, ending", [("true", "passed"), ("exit 3", "FAILED, exit 3")])
def test_a_test_run_ends_with_everything_it_started(running, last, ending):
    task, gone = running
    pipeline.run_tests(task, f"echo $$ > group; echo begun; sleep 60 & {last}")
    step = store.steps(task["id"])[-1]
    assert step["data"]["ending"] == ending and step["text"].endswith("begun") and step["data"]["passed"] == (ending == "passed")
    assert gone() and not pipeline.test_runs


@pytest.mark.parametrize("frozen", [False, True])
def test_the_chat_hears_once_of_a_long_test_run_and_can_end_it(running, monkeypatch, frozen):
    task, gone = running
    told, tries = [], []

    def tell(chat, message):
        tries.append(chat)
        if len(tries) == 1:
            raise RuntimeError("T3 Code: not now")
        told.append(message)
        assert Path(re.search(r"output so far is in (\S+),", message)[1]).read_text() == "begun\n"
        if frozen:
            subprocess.run(re.search(r"`(kill .*?)`", message)[1], shell=True, check=True)
    monkeypatch.setattr(t3, "tell", tell)
    monkeypatch.setattr(pipeline, "LONG_TEST_MINUTES", 0)
    monkeypatch.setattr(pipeline, "POLL_SECONDS", 0)
    pipeline.run_tests({**task, "chat": "chat"}, f"echo $$ > group; echo begun; sleep 60 & sleep {60 if frozen else 4}")
    step = store.steps(task["id"])[-1]
    assert len(told) == 1 and step["data"]["ending"] == ("FAILED, exit -9" if frozen else "passed")
    assert step["text"].endswith("begun") and store.get(task["id"])["state"] != "closed" and gone()


@pytest.mark.parametrize("command", ["true", "exit 3"])
def test_a_test_run_records_when_its_process_ran(running, monkeypatch, command):
    task, _ = running
    checks, check_open = [], store.check_open
    monkeypatch.setattr(store, "check_open", lambda task_id: (checks.append(time.time()), check_open(task_id)))
    pipeline.run_tests(task, command)
    data = store.steps(task["id"])[-1]["data"]
    assert checks[0] <= data["started_at"] < data["finished_at"] <= checks[-1]


def test_no_test_run_has_no_times(running):
    task, _ = running
    pipeline.run_tests(task, "")
    assert store.steps(task["id"])[-1]["data"] == {"command": "", "passed": None}


def test_a_stop_ends_the_test_runs_and_does_not_call_them_failed(running, tmp_path):
    task, gone = running
    thread = threading.Thread(target=pipeline.run_tests, args=(task, "echo $$ > new; mv new group; sleep 60 & sleep 60"))
    thread.start()
    while not (tmp_path / "group").exists():
        time.sleep(0.01)
    pipeline.stop_tests()
    assert gone()
    thread.join(1.5)
    assert thread.is_alive() and [s["kind"] for s in store.steps(task["id"])] == ["request"]
    pipeline.test_runs_lock.release()
    thread.join()


def fails(error):
    def agent(*args):
        raise error
    return agent


def chat_does(world, monkeypatch, *commands):
    """Each message to the chat is answered with the next command, and the last one with a cancel."""
    left = [*commands, ["cancel"]]

    def tell(chat, message):
        world.told.append(message)
        command, *rest = left.pop(0)
        monkeypatch.setattr(sys, "argv", ["factory", command, world.task, *rest])
        cli.main()
    monkeypatch.setattr(t3, "tell", tell)


@pytest.fixture
def switched(monkeypatch):
    offered = {"option": "effort", "levels": ["low", "max"], "built_in": "low"}
    monkeypatch.setattr(t3, "models", lambda: {"a:b": offered, "e:f": offered})
    done = []
    monkeypatch.setattr(t3, "switch", lambda *args: done.append(args))
    return done


@pytest.mark.parametrize("error, tries", [(t3.RunFailed("the plan is used up"), 1), (RuntimeError("T3 Code: not now"), 3)])
def test_the_chat_hears_of_a_failed_run_at_once_and_carries_on_with_another_model(world, monkeypatch, switched, error, tries):
    world.results = [fails(error)] * tries + [build(world), CLEAN]
    chat_does(world, monkeypatch, ["fix", "--builder", "e:f", "--builder-effort", "max"])
    pipeline.run(world.task)
    stopped, review = world.told
    assert str(error) in stopped and f"`factory fix {world.task} --builder PROVIDER:MODEL`" in stopped
    assert "Diff size" in review and world.results == []
    assert switched == [("builder-thread", "e:f", "max")]
    task = store.get(world.task)
    assert (task["builder"], task["builder_effort"], task["reviewer"]) == ("e:f", "max", "c:d")


def test_after_a_failed_recheck_another_reviewer_goes_straight_to_it(world, monkeypatch, switched):
    world.results = [build(world), CLEAN, build(world, "two.py"), fails(t3.RunFailed("signed out")), CLEAN]
    chat_does(world, monkeypatch, ["fix", "Make it blue."], ["fix", "--reviewer", "e:f"])
    pipeline.run(world.task)
    assert switched == [("reviewer-thread", "e:f", "low")] and world.results == []
    assert "Make it blue." in world.sent[-1] and world.kinds().count("to builder") == 2


@pytest.mark.parametrize("ending", ["true", "false"])
@pytest.mark.parametrize("meanwhile, words, runs", [("nothing", [], 1), ("a commit", [], 2), ("an uncommitted file", [], 2), ("nothing", ["Now it can pass."], 2)])
def test_after_a_failed_review_the_tests_run_again_only_if_something_may_have_changed(world, monkeypatch, tmp_path, ending, meanwhile, words, runs):
    store.update(world.task, tests=f"echo ran >> {tmp_path}/runs; {ending}")

    def used_up():
        if meanwhile == "a commit":
            world.commit("two.py")
        elif meanwhile == "an uncommitted file":
            (world.copy / "two.py").write_text("two")
        raise t3.RunFailed("used up")
    again = [build(world, "two.py")] if meanwhile == "an uncommitted file" else [BUILT] if words else []
    world.results = [build(world), used_up, *again, CLEAN]
    chat_does(world, monkeypatch, ["fix", *words])
    pipeline.run(world.task)
    assert (tmp_path / "runs").read_text().count("ran") == runs and world.results == []
    assert ("FAILED, exit 1" if ending == "false" else "passed") in world.told[-1]


def test_a_refused_switch_leaves_the_task_waiting_as_it_was(world, monkeypatch, switched):
    pipeline.ask_chat(store.get(world.task), "the plan is used up", kind="stopped")
    world.sent.append("the first message")  # so there is a thread
    monkeypatch.setattr(t3, "switch", lambda *args: fails(RuntimeError("T3 Code: a turn is running"))())
    monkeypatch.setattr(sys, "argv", ["factory", "fix", world.task, "--builder", "e:f"])
    with pytest.raises(SystemExit, match="a turn is running"):
        cli.main()
    task = store.get(world.task)
    assert (task["builder"], task["decision"]) == ("a:b", "")


@pytest.mark.parametrize("code, out, kind", [
    (1, '{"threadId": "t", "status": "failed", "reply": null, "error": "used up"}', t3.RunFailed),
    (0, '{"threadId": "t", "status": "completed", "reply": "Done!", "error": null}', RuntimeError),
    (1, "", RuntimeError),
])  # fmt: skip
def test_only_a_run_that_failed_is_told_from_t3_code_not_answering(monkeypatch, code, out, kind):
    monkeypatch.setattr(t3, "_t3", lambda *args, **how: subprocess.CompletedProcess(args, code, out, "no server"))
    with pytest.raises(RuntimeError) as raised:
        t3.ask("/repo", "Go", {}, thread="t")
    assert raised.type is kind


def test_cancel_works_on_a_waiting_task_and_only_once(world, monkeypatch, capsys):
    pipeline.ask_chat(store.get(world.task), "GitHub said no", kind="stopped")
    monkeypatch.setattr("sys.argv", ["factory", "cancel", world.task])
    cli.main()
    assert store.get(world.task)["state"] == "closed"
    assert "is cancelled" in capsys.readouterr().out
    pipeline.run(world.task)
    with pytest.raises(SystemExit, match="already closed"):
        cli.main()
    with pytest.raises(SystemExit, match="no task"):
        cancel("nope")
    assert world.kinds().count("cancelled") == 1 and world.sent == []


def test_a_command_that_hangs_is_an_error():
    with pytest.raises(RuntimeError, match="sleep 30: no answer in 0.1 seconds"):
        github.run("sleep", "30", timeout=0.1)


def test_only_an_agents_turn_has_no_time_limit(monkeypatch):
    limits = []

    def run(command, **how):
        limits.append(how["timeout"])
        return subprocess.CompletedProcess(command, 0, '{"threadId": "t", "output": {"a": 1}}', "")
    monkeypatch.setattr(subprocess, "run", run)
    t3.ask("/repo", "Go", {}, thread="t")
    assert limits == [None]
    t3.tell("chat", "Hello")
    github.git("/repo", "status")
    assert len(limits) == 3 and all(limits[1:])


def test_t3_code_that_hangs_is_like_any_failure_of_it(monkeypatch):
    def hangs(command, **how):
        raise subprocess.TimeoutExpired(command, how["timeout"])
    monkeypatch.setattr(subprocess, "run", hangs)
    t3.settle("t")
    with pytest.raises(RuntimeError, match="no answer in 120 seconds"):
        t3.find("/repo", "a")

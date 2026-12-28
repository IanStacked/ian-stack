"""Real git and a real ./check, with a stand-in for GitHub that does what the real one was seen to do."""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import landing  # noqa: E402

# Every change is a file t_NAME, and the check runs all of them. It counts its runs outside the project.
CHECK = '#!/bin/sh\necho run >> "$RUNS"\nfor f in t_*; do . "./$f" || { echo "$f broke"; exit 1; }; done\n'


def sh(cwd, command):
    return subprocess.run(command, cwd=cwd, shell=True, check=True, capture_output=True, text=True).stdout.strip()


class World:
    def __init__(self, folder):
        self.prs, self.runs, self.origin, self.mine = {}, folder / "runs", folder / "origin.git", folder / "mine"
        me = "git config user.name t && git config user.email t@example.com"
        sh(folder, "git init -q --bare -b main origin.git && git clone -q origin.git mine")
        (self.mine / "check").write_text(CHECK)
        sh(self.mine, f"{me} && chmod +x check && echo true > t_start && git add -A && git commit -qm start && git push -q origin HEAD:main")
        self.copy = landing.HOME / "o" / folder.name
        sh(folder, f"git clone -q origin.git {self.copy} && cd {self.copy} && {me}")

    def change(self, name, content="true", base="main", file=None, **more):
        """A pull request in line, that adds one file."""
        sh(self.mine, f"git fetch -q && git checkout -q -B {name} origin/{base}")
        self.push(name, content, file)
        number = len(self.prs) + 1
        self.prs[number] = {"number": number, "title": f"Add {name}", "url": f"https://x/{number}", "headRefName": name,
                            "baseRefName": base, "isCrossRepository": False, "in": True, "said": [], "checks": []} | more  # fmt: skip
        return self.prs[number]

    def push(self, name, content, file=None):
        (self.mine / (file or f"t_{name}")).write_text(content + "\n")
        sh(self.mine, f"git add -A && git commit -qm {name} && git push -q origin HEAD:{name}")

    def on(self, branch, file):
        return file in sh(self.origin, f"git ls-tree --name-only {branch}").split()

    def merged(self, pr):
        return not sh(self.origin, f"git rev-list {pr['baseRefName']}..{pr['headRefName']}")

    def gh(self, copy, kind, does, *args, text=None):
        if does == "list":
            return json.dumps([
                {**pr, "headRefOid": sh(self.origin, f"git rev-parse {pr['headRefName']}"),
                 "labels": [{"name": landing.LABEL}] if pr["in"] else []}
                for pr in self.prs.values() if not self.merged(pr)
            ])  # fmt: skip
        pr = self.prs[int(args[0])]
        if does == "checks":
            if not pr["checks"]:
                raise RuntimeError(f"no checks reported on the '{pr['headRefName']}' branch")
            return json.dumps([{"bucket": bucket} for bucket in pr["checks"]])
        if does == "comment":
            pr["said"].append(text)
        elif args[1] == "--remove-label":
            pr["in"] = False
        elif args[1] == "--base":
            pr["baseRefName"] = args[2]
            if self.merged(pr):
                raise RuntimeError("There are no new commits between base branch and head branch")

    def refuse_pushes(self):
        hook = self.origin / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\necho main is protected >&2\nexit 1\n")
        hook.chmod(0o755)
        return hook

    def turn(self):
        self.runs.write_text("")
        landing.turn(self.copy)
        return len(self.runs.read_text().split())


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(landing, "HOME", tmp_path / "home")
    for memory in ("errors", "passed", "said", "again"):
        monkeypatch.setattr(landing, memory, type(getattr(landing, memory))())
    w = World(tmp_path)
    monkeypatch.setenv("RUNS", str(w.runs))
    monkeypatch.setattr(landing, "gh", w.gh)
    return w


def test_all_that_wait_land_after_one_check_of_exactly_what_main_becomes(world):
    one, two, other = world.change("one"), world.change("two"), world.change("other", **{"in": False})
    assert world.turn() == 1
    assert world.merged(one) and world.merged(two) and not world.merged(other)
    assert sh(world.origin, "git rev-parse main") in landing.passed
    assert world.turn() == 0 and not one["said"]


def test_two_that_pass_alone_and_break_together(world):
    one, two = world.change("one"), world.change("two", "[ ! -e t_one ]")
    world.turn()
    assert world.merged(one) and not world.merged(two) and not two["in"]
    said, = two["said"]
    assert "failed twice. Main alone passes." in said and "Merge pull request #1 from o/one" in said


def test_one_bad_change_does_not_hold_up_the_rest_and_comes_back_in_when_it_is_fixed(world):
    one, bad, three = world.change("one"), world.change("bad", "false"), world.change("three")
    world.turn()
    assert world.merged(one) and world.merged(three) and not world.merged(bad)
    assert "t_bad broke" in landing.log_of(bad["url"]).read_text()
    assert "landing show https://x/2`" in bad["said"][0] and "t_bad" not in bad["said"][0]  # a pull request can be public
    assert world.turn() == 0
    sh(world.mine, "git checkout -q bad")
    world.push("bad", "true")
    bad["in"] = True
    world.turn()
    assert world.merged(bad) and len(bad["said"]) == 1


def test_a_change_is_not_blamed_for_what_is_broken_on_main(world):
    world.change("broken", "false", **{"in": False})
    sh(world.mine, "git push -q origin HEAD:main")
    one = world.change("one")
    world.turn()
    assert "Main alone failed too" in one["said"][0]


def test_a_clash_says_where_and_with_what(world):
    one, two = world.change("one", "true", file="t_same"), world.change("two", "true # two", file="t_same")
    world.turn()
    assert world.merged(one) and two["in"] and not two["said"]  # nobody has to act on it before the first one landed
    assert "waiting: #2, which clashes with main or what goes in before it: #1\n" in (landing.HOME / "log").read_text()
    world.turn()
    assert not two["in"] and "- t_same\n" in two["said"][0] and "Merge pull request #1 from o/one" in two["said"][0]


def test_a_check_that_fails_once_is_run_again(world):
    one = world.change("one", 'grep -c run "$RUNS" | grep -q 2')
    assert world.turn() == 2
    assert world.merged(one) and "failed once and then passed" in (landing.HOME / "log").read_text()


def test_a_check_that_could_not_tell_keeps_everything_in_line_and_runs_again_later(world):
    busy = world.runs.with_name("busy")
    one, two = world.change("one", f"if [ -e {busy} ]; then echo starting; echo too busy to judge; exit 75; fi"), world.change("two")
    busy.touch()
    for _ in range(landing.TRIES + 1):  # more often than errors are allowed
        assert world.turn() == 1
        assert world.turn() == 0  # not one check after another
        landing.again.clear()  # as if the time had passed
    assert one["in"] and two["in"] and not one["said"] + two["said"] and not world.on("main", "t_two")
    assert "in 5 minutes: too busy to judge\n" in (landing.HOME / "log").read_text()
    busy.unlink()
    assert world.turn() == 1
    assert world.merged(one) and world.merged(two)


def test_a_failure_and_then_a_check_that_could_not_tell_is_no_failure(world):
    one = world.change("one", 'grep -c run "$RUNS" | grep -q 1 && exit 1; exit 75')
    assert world.turn() == 2
    assert one["in"] and not one["said"] and "it gave no reason" in (landing.HOME / "log").read_text()


def test_nothing_is_claimed_about_main_if_its_check_could_not_tell(world):
    world.change("unsure", "[ -e t_bad ] || { echo a secret; exit 75; }", **{"in": False})
    sh(world.mine, "git push -q origin HEAD:main")
    bad = world.change("bad", "false")
    world.turn()
    said, = bad["said"]
    assert "failed twice. Whether main passes alone couldn't be told. Merging" in said and "secret" not in said
    assert not bad["in"]


@pytest.mark.parametrize("event", ["dropped", "closed", "pushed"])
def test_a_check_is_stopped_with_all_it_started_once_what_it_runs_for_changes(world, monkeypatch, capsys, event):
    monkeypatch.setattr(landing, "LOOK_SECONDS", 0.2)
    away = f"{sys.executable} -c 'import os, time; os.setsid(); time.sleep(99)'"  # as a browser does
    one, two = world.change("one", f'echo waiting; {away} & echo $! > "$RUNS.pid"; sleep 99'), world.change("two")
    pid, github, looks, shown = Path(f"{world.runs}.pid"), world.gh, [], []

    def gh(copy, kind, does, *args, **how):
        if does == "list" and pid.exists() and pid.read_text() and not shown:
            looks.append(1)
            if len(looks) == 1:
                raise RuntimeError("GitHub can't be reached")  # which is no reason to stop
            shown.append(1)
            landing.show(argparse.Namespace(pull_request=None))
            shown.append((landing.HOME / "output").read_text())
            if event == "dropped":
                one["in"] = False
            elif event == "closed":
                del world.prs[1]
            else:
                sh(world.mine, "git checkout -q one")
                world.push("one", "true")
        return github(copy, kind, does, *args, **how)

    monkeypatch.setattr(landing, "gh", gh)
    start = time.time()
    assert world.turn() == 1 and time.time() - start < 30
    assert shown[1] == "waiting\n" and not one["said"] + two["said"] and two["in"]
    said = capsys.readouterr().out
    assert "checking #1, #2 on top of" in said and f"its output so far is in {landing.HOME / 'output'}." in said
    state = subprocess.run(["ps", "-o", "stat=", "-p", pid.read_text().strip()], capture_output=True, text=True).stdout
    assert not state or state.startswith("Z")  # it can be dead and not yet cleared away
    landing.show(argparse.Namespace(pull_request=None))
    assert "still running" not in capsys.readouterr().out
    assert world.turn() == 1
    assert world.merged(two) and world.on("main", "t_one") == (event == "pushed")


def test_one_built_on_another_lands_with_it_and_never_before(world):
    top = world.change("filler", **{"in": False})
    base = world.change("base", **{"in": False})
    top = world.change("top", base="base")
    world.prs = {number: world.prs[number] for number in (3, 2, 1)}
    assert world.turn() == 0 and top["in"] and not top["said"]
    base["in"] = True
    assert world.turn() == 1
    assert world.merged(base) and world.merged(top) and world.on("main", "t_top")


@pytest.mark.parametrize("order", ["base first", "top first"])
@pytest.mark.parametrize("fixed", [False, True])
def test_a_refused_push_lets_nothing_on_hold_through(world, fixed, order):
    """The push fails after GitHub was told that the top one goes into main. Then the one below is put on hold."""
    base, top = world.change("base"), world.change("top", base="base")
    if order == "top first":  # its pull request was opened before the one it is built on
        base["number"], top["number"] = 2, 1
        world.prs = {1: top, 2: base}
    hook = world.refuse_pushes()
    with pytest.raises(RuntimeError):
        world.turn()
    assert top["baseRefName"] == "main"
    hook.unlink()
    base["in"] = False
    if fixed:  # so the top one doesn't have its newest commit
        sh(world.mine, "git checkout -q base")
        world.push("base", "true # fixed")
    assert world.turn() == 0 and not world.on("main", "t_base")
    assert f"waiting: #{top['number']} for #{base['number']}" in (landing.HOME / "log").read_text()
    base["in"] = True
    if fixed:  # nothing tells which of the two is the base now, until the top one takes the fix in
        assert world.turn() == 0
        sh(world.mine, "git checkout -q top && git merge -q origin/base && git push -q origin HEAD:top")
    world.turn()
    assert world.merged(base) and world.merged(top)


@pytest.mark.parametrize("shipped", [False, True])
def test_a_fix_to_the_base_does_not_wait_for_what_was_built_on_it_before(world, shipped):
    base = world.change("base")
    world.change("top", base="base", **{"in": shipped})
    sh(world.mine, "git checkout -q base")
    world.push("base", "true # fixed")
    assert world.turn() == 1
    assert world.merged(base) and world.on("main", "t_top") == shipped


def test_githubs_own_checks_have_to_be_done_and_good(world):
    one, bad, late = world.change("one", checks=["pass", "pending"]), world.change("bad", checks=["pass", "fail"]), world.change("late")
    assert world.turn() == 1
    assert world.merged(late) and not world.merged(one) and not world.merged(bad) and not one["said"] + bad["said"]
    one["checks"] = ["pass", "skipping"]
    world.turn()
    assert world.merged(one) and not world.merged(bad)


@pytest.mark.parametrize("event", ["pushed", "dropped", "main moved", "checks appeared"])
def test_what_changes_during_a_check_does_not_land_on_its_result(world, monkeypatch, event):
    one, check = world.change("one"), landing.check

    def during(copy, commit, group):
        monkeypatch.setattr(landing, "check", check)
        if event == "pushed":
            world.push("one", "true", "t_later")
        elif event == "dropped":
            one["in"] = False
        elif event == "checks appeared":
            one["checks"] = ["pending"]
        else:
            sh(world.mine, "git checkout -q -b direct origin/main && echo true > t_direct && git add -A && git commit -qm x && git push -q origin HEAD:main")
        return check(copy, commit, group)

    monkeypatch.setattr(landing, "check", during)
    world.turn()
    assert not world.on("main", "t_one") and not one["said"]
    world.turn()
    assert world.on("main", "t_one") == (event not in ("dropped", "checks appeared"))
    assert world.on("main", "t_later") == (event == "pushed") and world.on("main", "t_direct") == (event == "main moved")


def test_a_jam_reaches_everyone_who_waits(world):
    one, two = world.change("one"), world.change("two")
    world.refuse_pushes()
    for _ in range(landing.TRIES - 1):
        with pytest.raises(RuntimeError):
            world.turn()
        assert not one["said"]
    world.turn()
    assert all("3 times in a row" in pr["said"][0] and not pr["in"] for pr in (one, two))
    assert "main is protected" in landing.log_of(one["url"]).read_text()


def test_it_carries_on_after_being_killed_in_the_middle_of_a_merge(world):
    one = world.change("one", "true", file="t_same")
    world.change("two", "true # two", file="t_same", **{"in": False})
    subprocess.run("git fetch -q; git merge -q origin/one; git merge -q origin/two; touch .git/index.lock t_junk", cwd=world.copy, shell=True, check=True, capture_output=True)
    world.turn()
    assert world.merged(one) and not world.on("main", "t_junk") and not sh(world.origin, "git diff main one")


def test_a_fork_does_not_land(world):
    one = world.change("one", isCrossRepository=True)
    assert world.turn() == 0
    assert not world.merged(one) and not one["in"] and "fork" in one["said"][0]


OWNERS = "You can't push to o/new, so what lands there is up to its owners. Nothing changed."
CLOSED = "Landing can't be used for o/new, because GitHub only lets its main branch change through a pull request or after checks of its own. Nothing changed."


@pytest.mark.parametrize("may, rules, older, refused", [
    ("ADMIN", ["DELETION", "NON_FAST_FORWARD"], None, ""),
    ("WRITE", [], {"requiresApprovingReviews": False, "requiresStatusChecks": False}, ""),
    ("READ", [], None, OWNERS),
    ("ADMIN", ["DELETION", "PULL_REQUEST"], None, CLOSED),
    ("ADMIN", ["REQUIRED_STATUS_CHECKS"], None, CLOSED),
    ("ADMIN", [], {"requiresApprovingReviews": False, "requiresStatusChecks": True}, CLOSED),
])  # fmt: skip
def test_it_is_only_turned_on_where_it_could_push(world, monkeypatch, may, rules, older, refused):
    real, labels = landing.run, []

    def run(*command, **how):
        if command[:3] == ("gh", "repo", "view"):
            return "o/new"
        if command[:3] == ("gh", "repo", "clone"):
            return real("git", "clone", "-q", str(world.origin), command[4])
        if command[:3] == ("gh", "api", "graphql"):
            return json.dumps({"data": {"repository": {"viewerPermission": may, "defaultBranchRef": {"rules": {"nodes": [{"type": rule} for rule in rules]}, "branchProtectionRule": older}}}})
        return real(*command, **how)
    monkeypatch.setattr(landing, "run", run)
    monkeypatch.setattr(landing, "gh", lambda copy, *args, **how: labels.append(args[:2]))
    monkeypatch.setattr(sys, "argv", ["landing", "on"])
    said = ""
    try:
        landing.main()
    except SystemExit as stopped:
        said = stopped.code
    assert said == refused
    assert (landing.HOME / "o/new").exists() == (not refused) and labels == ([] if refused else [("label", "create")])


def test_the_real_program_with_two_projects_killed_in_the_middle_of_a_check(tmp_path, monkeypatch):
    """`a` never gets an answer from GitHub, and `b` has a change whose check hangs the first time."""
    monkeypatch.setattr(landing, "HOME", tmp_path / "home")
    worlds = []
    for project in ("a", "b"):
        (tmp_path / project).mkdir()
        worlds.append(World(tmp_path / project))
        worlds[-1].change("one", '[ -e "$RUNS.first" ] || { echo $$ > "$RUNS.first"; sleep 99; }')
    github = tmp_path / "bin/gh"
    github.parent.mkdir()
    github.write_text(f"#!{sys.executable}\nimport sys\nsys.path.insert(0, {str(Path(__file__).parent)!r})\nimport test_landing\ntest_landing.stand_in({str(tmp_path)!r})\n")
    github.chmod(0o755)
    prs, first = tmp_path / "b/prs.json", tmp_path / "runs.first"
    prs.write_text(json.dumps(worlds[1].prs))
    env = os.environ | {"LANDING_HOME": str(landing.HOME), "RUNS": str(tmp_path / "runs"), "PATH": f"{github.parent}:{os.environ['PATH']}"}
    start = lambda: subprocess.Popen([sys.executable, landing.__file__, "run"], env=env, stdout=subprocess.DEVNULL)

    def until(what):
        end = time.time() + 30
        while not what():
            assert time.time() < end, (landing.HOME / "log").read_text()
            time.sleep(0.05)

    running = start()
    try:
        until(lambda: first.exists() and first.read_text())
        assert subprocess.run([sys.executable, landing.__file__, "run"], env=env, capture_output=True, text=True, timeout=20).stderr == "Landing is already running.\n"
        running.kill()
        running.wait()
        running = start()
        log = landing.HOME / "log"
        until(lambda: "o/a: trying again after an error" in log.read_text() and "o/b: landed #1" in log.read_text())
        assert worlds[1].merged(worlds[1].prs[1])
    finally:
        running.terminate()
        os.killpg(os.getpgid(int(first.read_text())), signal.SIGKILL)  # as systemd does for the service
    assert running.wait(10) == 0


def stand_in(folder):
    """The `gh` that the real program runs: World.gh, with the pull requests kept in a file."""
    *args, _, project = sys.argv[1:]
    world, prs = World.__new__(World), Path(folder) / project.split("/")[1] / "prs.json"
    world.origin, world.prs = prs.parent / "origin.git", {int(number): pr for number, pr in json.loads(prs.read_text()).items()}
    print(world.gh(None, *args) or "")
    prs.write_text(json.dumps(world.prs))

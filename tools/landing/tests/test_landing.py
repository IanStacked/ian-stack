"""Real git and a real ./check, with a stand-in for GitHub that does what the real one was seen to do."""

import json
import subprocess
import sys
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
        self.copy = landing.HOME / "o/r"
        sh(folder, f"git clone -q origin.git {self.copy} && cd {self.copy} && {me}")

    def change(self, name, content="true", base="main", file=None, **more):
        """A pull request in line, that adds one file."""
        sh(self.mine, f"git fetch -q && git checkout -q -B {name} origin/{base}")
        self.push(name, content, file)
        number = len(self.prs) + 1
        self.prs[number] = {"number": number, "title": f"Add {name}", "url": f"https://x/{number}", "headRefName": name,
                            "baseRefName": base, "isCrossRepository": False, "in": True, "said": []} | more  # fmt: skip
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
        if does == "comment":
            pr["said"].append(text)
        elif args[1] == "--remove-label":
            pr["in"] = False
        elif args[1] == "--base":
            pr["baseRefName"] = args[2]
            if self.merged(pr):
                raise RuntimeError("There are no new commits between base branch and head branch")

    def turn(self):
        self.runs.write_text("")
        landing.turn(self.copy)
        return len(self.runs.read_text().split())


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(landing, "HOME", tmp_path / "home")
    for memory in ("errors", "passed", "said"):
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
    assert "passes by itself" in said and "Merge pull request #1 from o/one" in said and "t_two broke" in said


def test_one_bad_change_does_not_hold_up_the_rest_and_comes_back_in_when_it_is_fixed(world):
    one, bad, three = world.change("one"), world.change("bad", "false"), world.change("three")
    world.turn()
    assert world.merged(one) and world.merged(three) and not world.merged(bad)
    assert "the cause is in this change" in bad["said"][0] and "t_bad broke" in bad["said"][0]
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
    assert "fails on main without this change too" in one["said"][0]


def test_a_clash_says_where_and_with_what(world):
    one, two = world.change("one", "true", file="t_same"), world.change("two", "true # two", file="t_same")
    world.turn()
    assert world.merged(one) and two["in"] and not two["said"]  # nobody has to act on it before the first one landed
    world.turn()
    assert not two["in"] and "- t_same\n" in two["said"][0] and "Merge pull request #1 from o/one" in two["said"][0]


def test_a_check_that_fails_once_is_run_again(world):
    one = world.change("one", 'grep -c run "$RUNS" | grep -q 2')
    assert world.turn() == 2
    assert world.merged(one) and "failed once and then passed" in (landing.HOME / "log").read_text()


def test_a_check_that_hangs_is_ended_and_not_tried_again(world, monkeypatch):
    monkeypatch.setattr(landing, "LIMIT_MINUTES", 1 / 60)
    one = world.change("one", 'echo waiting; sleep 99 & echo $! > "$RUNS.pid"; sleep 99')
    assert world.turn() == 1
    assert "was stopped" in one["said"][0] and "waiting" in one["said"][0] and not one["in"]
    left = Path(f"{world.runs}.pid").read_text().strip()
    state = subprocess.run(["ps", "-o", "stat=", "-p", left], capture_output=True, text=True).stdout
    assert not state or state.startswith("Z")  # it can be dead and not yet cleared away


def test_one_built_on_another_lands_with_it_and_never_before(world):
    top = world.change("filler", **{"in": False})
    base = world.change("base", **{"in": False})
    top = world.change("top", base="base")
    world.prs = {number: world.prs[number] for number in (3, 2, 1)}
    assert world.turn() == 0 and top["in"] and not top["said"]
    base["in"] = True
    assert world.turn() == 1
    assert world.merged(base) and world.merged(top) and world.on("main", "t_top")


@pytest.mark.parametrize("event", ["pushed", "dropped", "main moved"])
def test_what_changes_during_a_check_does_not_land_on_its_result(world, monkeypatch, event):
    one, check = world.change("one"), landing.check

    def during(copy, commit):
        monkeypatch.setattr(landing, "check", check)
        if event == "pushed":
            world.push("one", "true", "t_later")
        elif event == "dropped":
            one["in"] = False
        else:
            sh(world.mine, "git checkout -q -b direct origin/main && echo true > t_direct && git add -A && git commit -qm x && git push -q origin HEAD:main")
        return check(copy, commit)

    monkeypatch.setattr(landing, "check", during)
    world.turn()
    assert not world.on("main", "t_one") and not one["said"]
    world.turn()
    assert world.on("main", "t_one") == (event != "dropped")
    assert world.on("main", "t_later") == (event == "pushed") and world.on("main", "t_direct") == (event == "main moved")


def test_a_jam_reaches_everyone_who_waits(world):
    one, two = world.change("one"), world.change("two")
    hook = world.origin / "hooks/pre-receive"
    hook.write_text("#!/bin/sh\necho main is protected >&2\nexit 1\n")
    hook.chmod(0o755)
    for _ in range(landing.TRIES - 1):
        with pytest.raises(RuntimeError):
            world.turn()
        assert not one["said"]
    world.turn()
    assert all("main is protected" in pr["said"][0] and not pr["in"] for pr in (one, two))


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

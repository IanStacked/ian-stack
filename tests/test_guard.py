"""The push guard with real git: a project, one of the Factory's copies of it, and the person's own checkout."""

import subprocess
from types import SimpleNamespace

import pytest

from factory import github, guard, store

ZERO = "0" * 40
git = github.git


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "HOME", tmp_path / "the store")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.com")
    repo, copy = tmp_path / "repo", tmp_path / "factory-0a1b2c-review-1-99"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    git(tmp_path, "clone", "-q", "origin.git", "repo")
    git(repo, "checkout", "-q", "-B", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "start")
    git(repo, "push", "-q", "origin", "main", "main:side")
    guard.install()
    guard.attach(repo)
    git(repo, "worktree", "add", "-q", "-b", "work", str(copy))
    git(copy, "commit", "-q", "--allow-empty", "-m", "work")
    return SimpleNamespace(repo=repo, copy=copy, hooks=store.HOME / "hooks")


def decide(world, new, branch, old):
    """What the guard says to the line git would give it. Nothing is pushed."""
    done = subprocess.run(
        [world.hooks / "pre-push", "origin", "url"], cwd=world.copy,
        input=f"HEAD {new} refs/heads/{branch} {old}\n", capture_output=True, text=True,
    )  # fmt: skip
    return done.returncode, done.stderr


def add_hook(folder, name, script):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(script)
    (folder / name).chmod(0o755)


def test_it_refuses_only_overwriting_commits_and_deleting_the_main_branch(world):
    new, old = github.head(world.copy), github.head(world.repo)
    assert decide(world, new, "side", old) == (0, "")
    assert decide(world, new, "new", ZERO) == (0, "")
    assert decide(world, ZERO, "side", old) == (0, "")
    assert "would overwrite" in decide(world, old, "side", new)[1]
    assert "would overwrite" in decide(world, new, "side", "1" * 40)[1]
    for main in ("main", "master"):
        assert decide(world, ZERO, main, old) == (1, f"Push refused: it would delete refs/heads/{main}.\n")


def test_one_refused_branch_refuses_the_push(world):
    new, old = github.head(world.copy), github.head(world.repo)
    assert decide(world, f"{old} refs/heads/a {new}\nHEAD {new}", "b", ZERO)[0] == 1


def test_git_uses_it_in_the_factorys_copies_only(world):
    with pytest.raises(RuntimeError, match="would delete refs/heads/main"):
        git(world.copy, "push", "origin", ":main")
    git(world.copy, "push", "origin", "HEAD:side", "HEAD:new")
    git(world.repo, "worktree", "add", "-q", "--detach", "../factory-button-fix")
    for own in (world.repo, world.repo.parent / "factory-button-fix"):
        assert git(own, "rev-parse", "--path-format=absolute", "--git-path", "hooks") == str(world.repo / ".git/hooks")


@pytest.mark.parametrize("where", ["", "../shared", ".githooks"])
@pytest.mark.parametrize("first", ["#!/bin/sh\n", ""])  # git also runs a hook that doesn't name its shell
def test_the_projects_own_hooks_run_and_can_refuse(world, where, first):
    if where:
        git(world.copy, "config", "core.hooksPath", where)  # what a project's setup does, in the shared config
    folder = world.copy / where if where else world.repo / ".git/hooks"
    add_hook(folder, "commit-msg", f'{first}grep -q good "$1"\n')
    add_hook(folder, "pre-push", f"{first}echo $1 > given; cat >> given; ! grep -q wrong given\n")
    git(world.copy, "commit", "--allow-empty", "-m", "good")
    with pytest.raises(RuntimeError):
        git(world.copy, "commit", "--allow-empty", "-m", "no")
    git(world.copy, "push", "origin", "HEAD:side")
    line = f"HEAD {github.head(world.copy)} refs/heads/side {github.head(world.repo)}"
    assert (world.copy / "given").read_text() == f"origin\n{line}\n"
    git(world.copy, "push", "origin", "HEAD:side")  # nothing to push
    assert (world.copy / "given").read_text() == "origin\n"
    with pytest.raises(RuntimeError):
        git(world.copy, "push", "origin", "HEAD:wrong")
    assert not git(world.copy, "ls-remote", "origin", "wrong")


def test_it_works_under_another_guard_that_runs_the_hooks_it_finds(world, monkeypatch):
    """One attached to the agent's commands runs first, then this one, then the project's own."""
    outer = world.repo.parent / "outer"
    add_hook(outer, "pre-push", """#!/bin/sh
echo outer >> ran
exec "$(env -u GIT_CONFIG_COUNT git rev-parse --git-path hooks/pre-push)" "$@"
""")
    add_hook(world.repo / ".git/hooks", "pre-push", "#!/bin/sh\necho own >> ran\n")
    for name, value in {"COUNT": "1", "KEY_0": "core.hooksPath", "VALUE_0": str(outer)}.items():
        monkeypatch.setenv(f"GIT_CONFIG_{name}", value)
    git(world.copy, "push", "origin", "HEAD:side")
    assert (world.copy / "ran").read_text() == "outer\nown\n"


def test_a_tool_cannot_change_the_hooks_and_a_restart_can(world):
    with pytest.raises(PermissionError):
        (world.hooks / "pre-push").write_text("")
    with pytest.raises(PermissionError):
        (world.hooks / "pre-push").unlink()
    guard.install()
    guard.attach(world.repo)
    assert git(world.repo, "config", "--get-regexp", "^includeif").count("\n") == 0

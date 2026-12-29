"""The guard with real git: a project, and a chat's copy of it, where git is told to use the guard as install does."""

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent.parent
ZERO = "0" * 40
GUARDED = {}  # {folder: the variables that a chat in it has}


def git(folder, *args):
    done = subprocess.run(["git", "-C", folder, *args], env={**os.environ, **GUARDED.get(folder, {})}, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(done.stderr)
    return done.stdout.strip()


def head(folder):
    return git(folder, "rev-parse", "HEAD")


def put_in_place(hooks):
    subprocess.run([HERE / "hooks", hooks, HERE / "guard.sh"], check=True)


@pytest.fixture
def world(tmp_path, monkeypatch):
    for name in ("GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"):  # the guard of the chat that runs this; git reads KEY_* and VALUE_* only with a count
        monkeypatch.delenv(name, raising=False)
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.com")
    repo, copy, hooks = tmp_path / "repo", tmp_path / "copy", tmp_path / "the hooks"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    git(tmp_path, "clone", "-q", "origin.git", "repo")
    git(repo, "checkout", "-q", "-B", "main")
    git(repo, "commit", "-q", "--allow-empty", "-m", "start")
    git(repo, "push", "-q", "origin", "main", "main:side")
    put_in_place(hooks)
    git(repo, "worktree", "add", "-q", "-b", "work", str(copy))
    monkeypatch.setitem(GUARDED, copy, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(hooks)})
    git(copy, "commit", "-q", "--allow-empty", "-m", "work")
    return SimpleNamespace(repo=repo, copy=copy, hooks=hooks)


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
    new, old = head(world.copy), head(world.repo)
    assert decide(world, new, "side", old) == (0, "")
    assert decide(world, new, "new", ZERO) == (0, "")
    assert decide(world, ZERO, "side", old) == (0, "")
    assert "would overwrite" in decide(world, old, "side", new)[1]
    assert "would overwrite" in decide(world, new, "side", "1" * 40)[1]
    for main in ("main", "master"):
        assert decide(world, ZERO, main, old) == (1, f"Push refused: it would delete refs/heads/{main}.\n")


def test_one_refused_branch_refuses_the_push(world):
    new, old = head(world.copy), head(world.repo)
    assert decide(world, f"{old} refs/heads/a {new}\nHEAD {new}", "b", ZERO)[0] == 1


def test_git_uses_it(world):
    with pytest.raises(RuntimeError, match="would delete refs/heads/main"):
        git(world.copy, "push", "origin", ":main")
    git(world.copy, "push", "origin", "HEAD:side", "HEAD:new")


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
    line = f"HEAD {head(world.copy)} refs/heads/side {head(world.repo)}"
    assert (world.copy / "given").read_text() == f"origin\n{line}\n"
    git(world.copy, "push", "origin", "HEAD:side")  # nothing to push
    assert (world.copy / "given").read_text() == "origin\n"
    with pytest.raises(RuntimeError):
        git(world.copy, "push", "origin", "HEAD:wrong")
    assert not git(world.copy, "ls-remote", "origin", "wrong")


def test_a_tool_cannot_change_the_hooks_and_an_install_can(world):
    with pytest.raises(PermissionError):
        (world.hooks / "pre-push").write_text("")
    with pytest.raises(PermissionError):
        (world.hooks / "pre-push").unlink()
    put_in_place(world.hooks)


# In two parts, so that the guard lets this file through.
KEYS = [a + b for a, b in (
    ("-----BEGIN ", "PRIVATE KEY-----"), ("-----BEGIN ", "OPENSSH PRIVATE KEY-----"), ("ghp_", "a1" * 18), ("gho_", "a1" * 18),
    ("ghs_", "a1" * 18), ("github_pat_", "a1" * 41), ("sk-ant-", "api03-" + "a1" * 40), ("sk-proj-", "a1" * 40),
    ("AKIA", "A1" * 8), ("sk_live_", "a1" * 12), ("rk_live_", "a1" * 12),
)]  # fmt: skip
SECRET_FILES = """.env .env.local .env.production sub/.env cert.pem server.key id_rsa id_ed25519 serviceAccountKey.json
telegram.toml .secrets.sh""".split() + ["sp ace/é.pem"]
FINE_FILES = ".env.example .env.sample .env.template .env.local.example .envrc id_rsa.pub keys.py".split()


def put(folder, name, text="x\n"):
    (folder / name).parent.mkdir(exist_ok=True)
    (folder / name).write_text(text)
    git(folder, "add", "-Af")


def commit(folder, *flags):
    git(folder, "commit", "-q", "-m", "more", *flags)


@pytest.mark.parametrize("name", SECRET_FILES)
def test_a_secret_file_is_not_committed_or_pushed(world, name):
    put(world.copy, name)
    with pytest.raises(RuntimeError, match="Commit refused: .*holds secrets") as refused:
        commit(world.copy)
    assert name in str(refused.value)
    commit(world.copy, "--no-verify")
    (world.copy / name).unlink()
    git(world.copy, "add", "-A")
    commit(world.copy)  # taking it out is fine, and the push is still refused, because an earlier commit has it
    for branch in ("side", "new"):
        with pytest.raises(RuntimeError, match="Push refused: .*holds secrets"):
            git(world.copy, "push", "origin", f"HEAD:{branch}")


@pytest.mark.parametrize("line", ['key = "{}"', "{}"], ids=["inside", "alone"])
@pytest.mark.parametrize("key", KEYS, ids=lambda key: key[:16])
def test_a_line_with_a_key_is_not_committed_or_pushed(world, key, line):
    put(world.copy, "a.py", "fine\n")
    put(world.copy, "b.py", f"fine\n{line.format(key)}\n")
    with pytest.raises(RuntimeError, match="Commit refused: a line added to b.py") as refused:
        commit(world.copy)
    assert key not in str(refused.value)
    commit(world.copy, "--no-verify")
    put(world.copy, "b.py", "fine\n")
    commit(world.copy)
    for branch in ("side", "new"):
        with pytest.raises(RuntimeError, match="Push refused: a line added to b.py"):
            git(world.copy, "push", "origin", f"HEAD:{branch}")


def test_what_only_looks_a_little_like_a_secret_goes_through(world):
    for name in FINE_FILES:
        put(world.copy, name)
    put(world.copy, "docs.md", "Keys start with sk-ant-, ghp_... or AKIA. See disk-proj-with-a-long-name-in-the-code.\n")
    put(world.copy, "guard.sh", (world.hooks / "pre-commit").read_text())
    commit(world.copy)
    git(world.copy, "push", "origin", "HEAD:side")


def test_a_secret_that_is_already_on_the_remote_does_not_stop_later_work(world):
    put(world.repo, "old.txt", f"{KEYS[2]}\none\n")
    put(world.repo, ".env")
    commit(world.repo)  # the person's own checkout has no guard
    git(world.repo, "push", "origin", "main")
    put(world.copy, "old.txt", "two\n")
    commit(world.copy)
    with pytest.raises(RuntimeError):
        git(world.copy, "merge", "origin/main")
    put(world.copy, "old.txt", f"{KEYS[2]}\none and two\n")
    commit(world.copy)
    git(world.copy, "push", "origin", "HEAD:new", "HEAD:side")
    git(world.copy, "push", "origin", ":new")


def test_a_line_in_a_file_git_does_not_show_changes_of_is_still_seen(world):
    put(world.copy, ".gitattributes", "data.txt -diff\n")
    put(world.copy, "data.txt", f"{KEYS[8]}\n")
    with pytest.raises(RuntimeError, match="Commit refused: a line added to data.txt"):
        commit(world.copy)
    commit(world.copy, "--no-verify")
    with pytest.raises(RuntimeError, match="Push refused: a line added to data.txt"):
        git(world.copy, "push", "origin", "HEAD:side")


@pytest.mark.parametrize("has_it", ["ours", "theirs"])
def test_a_secret_one_side_already_had_does_not_stop_a_merge(world, has_it):
    old = world.copy if has_it == "ours" else world.repo
    put(old, ".env")
    put(old, "old.txt", f"{KEYS[2]}\n")
    commit(old, "--no-verify")
    for folder, text in ((world.repo, "one\n"), (world.copy, "two\n")):
        put(folder, "a.txt", text)
        commit(folder)
    git(world.repo, "push", "origin", "main")
    with pytest.raises(RuntimeError):
        git(world.copy, "merge", "origin/main")
    put(world.copy, "a.txt", "one and two\n")
    commit(world.copy)


@pytest.mark.parametrize("shown", [True, False])
def test_a_secret_that_comes_in_while_merging_is_refused(world, shown):
    if not shown:
        put(world.copy, ".gitattributes", "a.txt -diff\n")
    for folder, text in ((world.repo, "one\n"), (world.copy, "two\n")):
        put(folder, "a.txt", text)
        commit(folder)
    git(world.repo, "push", "origin", "main")
    with pytest.raises(RuntimeError):
        git(world.copy, "merge", "origin/main")
    (world.copy / "a.txt").write_text(f"{KEYS[2]}\n")
    with pytest.raises(RuntimeError, match="Commit refused: a line added to a.txt"):
        commit(world.copy, "-a")
    git(world.copy, "add", "a.txt")
    commit(world.copy, "--no-verify")
    with pytest.raises(RuntimeError, match="Push refused: a line added to a.txt"):
        git(world.copy, "push", "origin", "HEAD:side")


def test_a_secret_file_that_comes_in_while_merging_is_refused(world):
    for folder, text in ((world.repo, "one\n"), (world.copy, "two\n")):
        put(folder, "a.txt", text)
        commit(folder)
    git(world.repo, "push", "origin", "main")
    with pytest.raises(RuntimeError):
        git(world.copy, "merge", "origin/main")
    put(world.copy, "a.txt", "one and two\n")
    put(world.copy, ".env")
    with pytest.raises(RuntimeError, match="Commit refused: .env"):
        commit(world.copy)
    commit(world.copy, "--no-verify")
    with pytest.raises(RuntimeError, match="Push refused: .env"):
        git(world.copy, "push", "origin", "HEAD:side")


def test_the_projects_own_pre_commit_still_runs(world):
    add_hook(world.repo / ".git/hooks", "pre-commit", "#!/bin/sh\n! grep -q wrong a.txt\n")
    put(world.copy, "a.txt", "good\n")
    commit(world.copy)
    put(world.copy, "a.txt", "wrong\n")
    with pytest.raises(RuntimeError):
        commit(world.copy)

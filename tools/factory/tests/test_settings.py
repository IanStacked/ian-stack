"""The default models and efforts in settings.json, and what a task runs with."""

import json
import sqlite3
import subprocess
import sys
import threading

import pytest

from factory import cli, github, store, t3


def option(id, *levels, built_in="", **more):
    """An option as T3 Code writes it down."""
    options = [{"id": level, "label": level.title(), **({"isDefault": True} if level == built_in else {})} for level in levels]
    return {"id": id, "type": "select", "options": options, **more}


PROVIDERS = {  # what T3 Code last saw: each model and its options
    "a": {"one": [option("effort", "low", "medium", "high", built_in="medium"), {"id": "fastMode", "type": "boolean"}]},
    "b": {"two": [option("serviceTier", "default", "fast", built_in="default"), option("reasoningEffort", "low", "ultra", built_in="low")]},
    "c": {"three": [option("thought_level", "low", "high", role="reasoning", currentValue="high")], "four": [], "five": None},
}


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "HOME", tmp_path / "store")
    home = tmp_path / "t3"
    (home / "caches").mkdir(parents=True)
    (home / "userdata").mkdir()
    instances = {name: {"enabled": True, "displayName": name.upper()} for name in PROVIDERS}
    (home / "userdata/settings.json").write_text(json.dumps({"providerInstances": instances}))
    for name, models in PROVIDERS.items():
        listed = [{"slug": slug, "capabilities": has if has is None else {"optionDescriptors": has}} for slug, has in models.items()]
        (home / "caches" / f"{name}.json").write_text(json.dumps({"driver": name, "enabled": True, "displayName": name.upper(), "models": listed}))
    monkeypatch.setenv("T3CODE_HOME", str(home))
    monkeypatch.setattr(github, "checkout_of", lambda folder: "/repo")
    monkeypatch.setattr(github, "default_branch", lambda repo: "main")
    monkeypatch.setattr(github, "lands", lambda repo: False)
    monkeypatch.setattr(github, "can_use_landing", lambda repo: True)
    monkeypatch.delenv(t3.CHAT_VARIABLE, raising=False)


def save(**settings):
    store.HOME.mkdir(exist_ok=True)
    (store.HOME / "settings.json").write_text(json.dumps(settings))


def start(monkeypatch, *flags):
    monkeypatch.setattr(sys, "argv", ["factory", "start", "Add it", *flags])
    cli.main()
    return store.tasks()[0]


def test_start_uses_the_defaults_unless_a_model_is_named(monkeypatch):
    with pytest.raises(SystemExit, match=r"no default builder.*--builder.*settings\.json"):
        start(monkeypatch)
    with pytest.raises(SystemExit, match="no default reviewer"):
        start(monkeypatch, "--builder", "a:one")
    save(builder="a:one", reviewer="a:one")
    task = start(monkeypatch)
    assert (task["builder"], task["reviewer"]) == ("a:one", "a:one")
    task = start(monkeypatch, "--reviewer", "b:two")
    assert (task["builder"], task["reviewer"]) == ("a:one", "b:two")


def t3_code(monkeypatch, settings, **saw):
    """A T3 Code with these setups in its settings (None: no file yet), and what it saw of each setup."""
    home = store.HOME.parent / "new"
    (home / "caches").mkdir(parents=True)
    (home / "userdata").mkdir()
    if settings is not None:
        (home / "userdata/settings.json").write_text(json.dumps(settings))
    for name, (driver, enabled, account, *slugs) in saw.items():
        auth = {"email": account} if "@" in account else {}
        kept = {"groupKey": name if auth else account}
        models = [{"slug": slug, "aliases": [f"{slug}-alias"]} for slug in slugs or ["one"]]
        seen = {"driver": driver, "enabled": enabled, "displayName": driver, "auth": auth, "continuation": kept, "models": models}
        (home / "caches" / f"{name}.json").write_text(json.dumps(seen))
    (home / "caches/probe.json").write_text('{"checked": 1}')  # not a setup
    monkeypatch.setenv("T3CODE_HOME", str(home))


def test_the_models_are_those_of_the_setups_t3_code_has_now(monkeypatch):
    saw = {"claude": ("claude", True, "me@"), "pi": ("pi", False, ""), "gone": ("claude", True, "me@"), "mine": ("claude", True, "me@")}
    t3_code(monkeypatch, None, **saw)
    assert list(t3.models()) == ["claude:one"]
    settings = store.HOME.parent / "new/userdata/settings.json"
    settings.write_text(json.dumps({"providerInstances": {"mine": {}, "pi": {}}}))
    assert list(t3.models()) == ["claude:one", "mine:one"]


def test_models_says_so_when_there_are_none(monkeypatch):
    t3_code(monkeypatch, None, pi=("pi", False, ""))
    with pytest.raises(RuntimeError, match="no models here yet"):
        t3.models()


@pytest.mark.parametrize("own, builtin, runs_on", [
    ("me@", ("claude", True, "me@"), "claude:one"),
    ("me@", ("claude", True, "work@"), "is:one"),  # somebody else's plan
    ("~/.claude", ("claude", True, "~/.claude"), "claude:one"),  # T3 Code knows no email yet
    ("me@", ("claude", False, "me@"), "is:one"),
    ("me@", ("claude", True, "me@", "two"), "is:one"),  # the chat's model was added to its own setup only
])  # fmt: skip
def test_without_settings_a_task_goes_by_the_model_of_its_chat(monkeypatch, own, builtin, runs_on):
    t3_code(monkeypatch, {"providerInstances": {"is": {}}}, claude=builtin, **{"is": ("claude", True, own)})
    chat = {"thread": {"providerInstanceId": "is", "model": "one"}, "messages": []}
    monkeypatch.setattr(t3, "_t3", lambda *args: subprocess.CompletedProcess(args, 0, json.dumps(chat), ""))
    monkeypatch.setattr(t3, "title", lambda *args, **more: "")
    task = start(monkeypatch, "--chat", "home")
    assert (task["builder"], task["reviewer"]) == (runs_on, runs_on)
    chat["thread"]["model"] = "one-alias"
    save(reviewer="is:one")
    task = start(monkeypatch, "--chat", "home")
    assert (task["builder"], task["reviewer"]) == (runs_on, "is:one")


# Effort: one of the model's own levels.


@pytest.mark.parametrize("flags, runs", [
    ([], ("a:one", "high", "b:two", "low")),
    (["--builder", "a:one"], ("a:one", "high", "b:two", "low")),
    (["--builder", "b:two"], ("b:two", "low", "b:two", "low")),
    (["--builder", "c:three"], ("c:three", "", "b:two", "low")),
    (["--builder", "c:four"], ("c:four", "", "b:two", "low")),
    (["--builder", "c:five"], ("c:five", "", "b:two", "low")),
    (["--builder-effort", "low", "--reviewer-effort", "ultra"], ("a:one", "low", "b:two", "ultra")),
    (["--reviewer", "a:one", "--reviewer-effort", "high"], ("a:one", "high", "a:one", "high")),
])  # fmt: skip
def test_a_task_runs_at_the_effort_named_or_saved_or_built_in(monkeypatch, capsys, flags, runs):
    save(builder="a:one", builder_effort="high", reviewer="b:two")
    task = start(monkeypatch, *flags)
    assert (task["builder"], task["builder_effort"], task["reviewer"], task["reviewer_effort"]) == runs
    says = [f"{runs[0]}, {runs[1] or 'built-in'} effort", f"{runs[2]}, {runs[3]} effort"]
    printed = capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["factory", "show", task["id"]])
    cli.main()
    shown = capsys.readouterr().out
    assert all(line in printed and line in shown for line in says)


def test_start_refuses_an_effort_the_model_does_not_offer(monkeypatch):
    save(builder="a:one", reviewer="a:one")
    with pytest.raises(SystemExit, match="a:one has no effort level ultra. It has low, medium, high.*factory models"):
        start(monkeypatch, "--builder-effort", "ultra")
    assert store.tasks() == []


def test_start_refuses_a_chat_it_cannot_read(monkeypatch):
    save(builder="a:one", reviewer="a:one")
    monkeypatch.setattr(t3, "_t3", lambda *args: subprocess.CompletedProcess(args, 1, "", "Thread typo is no longer available."))
    with pytest.raises(SystemExit, match="Thread typo is no longer available"):
        start(monkeypatch, "--chat", "typo")
    assert store.tasks() == []


def test_models_prints_the_levels(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["factory", "models"])
    cli.main()
    assert capsys.readouterr().out.splitlines()[:4] == [
        "a:one  (A)  effort: low, medium (built-in), high", "b:two  (B)  effort: low (built-in), ultra",
        "c:three  (C)  effort: low, high", "c:four  (C)  no effort levels",
    ]  # fmt: skip


def test_t3_code_gets_the_effort_as_the_option_of_that_model(monkeypatch):
    ran = []

    def run(*args, text=None):
        ran.append(args)
        return subprocess.CompletedProcess(args, 0, '{"threadId": "t", "output": {"a": 1}}', "")

    monkeypatch.setattr(t3, "_t3", run)
    for model, effort, options in (("a:one", "low", ["effort=low"]), ("b:two", "ultra", ["reasoningEffort=ultra"]), ("a:one", "", [])):
        t3.ask("/repo", "Go", {}, model=model, effort=effort)
        assert [value for flag, value in zip(ran[-1], ran[-1][1:]) if flag == "--option"] == options
    with pytest.raises(RuntimeError, match="no effort level gone"):
        t3.ask("/repo", "Go", {}, model="a:one", effort="gone")


def test_a_record_from_before_effort_keeps_working(monkeypatch, capsys):
    store.HOME.mkdir()
    old = "".join(line for line in store.SCHEMA.splitlines(True) if "_effort" not in line)
    db = sqlite3.connect(store.HOME / "factory.db")
    db.execute("pragma journal_mode = wal")
    db.executescript(old)
    db.execute(
        "insert into tasks (id, created, state, repo, request, chat, builder, reviewer, base, tests)"
        " values ('old', 1, 'merged', '/repo', 'Add it', '', 'a:one', 'b:two', 'main', '')"
    )
    db.commit()
    db.close()
    found, threads = [], [threading.Thread(target=lambda: found.append(store.get("old"))) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert [task["builder_effort"] for task in found] == [""] * 8
    store.step("old", "from reviewer", "pass: Fine.", verdict="pass", problems=[], summary="Fine.")
    monkeypatch.setattr(sys, "argv", ["factory", "show", "old"])
    cli.main()
    shown = capsys.readouterr().out
    assert "a:one, built-in effort" in shown and "pass: Fine." in shown

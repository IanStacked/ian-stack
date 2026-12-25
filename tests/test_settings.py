"""The settings: changed on the page or in the file, and used from then on."""

import json
import re
import sqlite3
import subprocess
import sys
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode, urljoin

import pytest

from factory import cli, github, page, pipeline, store, t3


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
    monkeypatch.setattr(pipeline, "POLL", None)
    home = tmp_path / "t3"
    (home / "caches").mkdir(parents=True)
    (home / "userdata").mkdir()
    instances = {name: {"enabled": True, "displayName": name.upper()} for name in PROVIDERS}
    (home / "userdata/settings.json").write_text(json.dumps({"providerInstances": instances}))
    for name, models in PROVIDERS.items():
        listed = [{"slug": slug, "capabilities": has if has is None else {"optionDescriptors": has}} for slug, has in models.items()]
        (home / "caches" / f"{name}.json").write_text(json.dumps({"models": listed}))
    monkeypatch.setenv("T3CODE_HOME", str(home))
    monkeypatch.setattr(github, "checkout_of", lambda folder: "/repo")
    monkeypatch.setattr(github, "default_branch", lambda repo: "main")
    monkeypatch.setattr(t3, "conversation", lambda chat: "")


@pytest.fixture
def ask():
    server = ThreadingHTTPServer(("127.0.0.1", 0), page.Page)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()

    def ask(method, path, headers=None, **form):
        to = HTTPConnection("127.0.0.1", server.server_port)
        to.request(method, path, urlencode(form), headers or {})
        reply = to.getresponse()
        return reply.status, reply.getheader("Location"), reply.read().decode()

    yield ask
    server.shutdown()
    server.server_close()


def start(monkeypatch, *flags):
    monkeypatch.setattr(sys, "argv", ["factory", "start", "Add it", *flags])
    cli.main()
    return store.tasks()[0]


def test_the_page_saves_shows_and_clears_the_defaults(ask):
    assert 'href="settings"' in ask("GET", "/")[2]
    assert " selected" not in ask("GET", "/settings")[2]
    assert ask("POST", "/settings", builder="a:one", reviewer="b:two")[:2] == (303, "settings?saved")
    assert store.settings() == {"builder": "a:one", "reviewer": "b:two"}
    shown = ask("GET", "/settings?saved")[2]
    assert "Saved." in shown and '"a:one" selected' in shown and '"b:two" selected' in shown
    ask("POST", "/settings", builder="", reviewer="b:two")
    assert store.settings() == {"reviewer": "b:two"}


def test_the_page_refuses_unknown_models_and_other_sites(ask):
    store.save_settings({"builder": "a:one"})
    status, _, body = ask("POST", "/settings", builder="<b>", reviewer="b:two")
    assert status == 400 and "&lt;b&gt; is not a model" in body
    assert ask("POST", "/settings", {"Origin": "https://elsewhere.example"}, builder="b:two")[0] == 403
    assert store.settings() == {"builder": "a:one"}


def test_a_default_that_is_no_longer_offered_is_shown_as_such(ask):
    store.save_settings({"builder": "c:gone"})
    assert "c:gone (not offered now)" in ask("GET", "/settings")[2]
    ask("POST", "/settings", reviewer="b:two")  # what a browser sends then
    assert store.settings() == {"builder": "c:gone", "reviewer": "b:two"}
    ask("POST", "/settings", builder="", reviewer="b:two")
    assert store.settings() == {"reviewer": "b:two"}


NUMBERS = {
    "test_timeout_minutes": 45, "poll_seconds": 90, "after_merge_start_minutes": 0, "after_merge_max_minutes": 60,
    "start_free_memory_pct": 30, "pause_free_memory_pct": 0, "max_cpu_busy_pct": 100, "step_gap_seconds": 0,
}  # fmt: skip


def test_the_page_shows_and_saves_every_number_in_one_tidy_file(ask):
    shown = ask("GET", "/settings")[2]
    assert all(f'name="{name}" value="{value}"' in shown for name, value in store.DEFAULTS.items())
    store.save_settings({"poll_seconds": 20, "reviewer": "b:two"})
    assert ask("POST", "/settings", **NUMBERS, reviewer="b:two", builder="a:one")[0] == 303
    assert store.config() == NUMBERS
    assert list(store.settings().items()) == [("builder", "a:one"), ("reviewer", "b:two"), *NUMBERS.items()]
    shown = ask("GET", "/settings?saved")[2]
    assert all(f'name="{name}" value="{value}"' in shown for name, value in NUMBERS.items())


@pytest.mark.parametrize("wrong, why", [
    ({"poll_seconds": "soon"}, "Seconds between looks at an open pull request: this must be a whole number."),
    ({"poll_seconds": "1.5"}, "must be a whole number"),
    ({"poll_seconds": ""}, "must be a whole number"),
    ({"test_timeout_minutes": 0}, "must be 1 or more"),
    ({"step_gap_seconds": -1}, "must be 0 or more"),
    ({"max_cpu_busy_pct": 101}, "must be from 1 to 100"),
    ({"pause_free_memory_pct": 30}, "must be less than the free memory needed"),
    ({"start_free_memory_pct": 10, "pause_free_memory_pct": 11}, "must be less than the free memory needed"),
    ({"after_merge_start_minutes": 61}, "shorter than the wait if no checks start"),
])  # fmt: skip
def test_the_page_refuses_numbers_that_cannot_work_and_saves_nothing(ask, wrong, why):
    store.save_settings(NUMBERS)
    status, _, body = ask("POST", "/settings", **{**NUMBERS, "builder": "a:one", **wrong})
    assert status == 400 and why in body and 'href="settings"' in body
    assert store.settings() == NUMBERS


def test_a_number_that_is_missing_or_cannot_be_used_is_its_default():
    assert store.config() == store.DEFAULTS
    store.save_settings({"builder": "a:one", "poll_seconds": "soon", "test_timeout_minutes": 0, "max_cpu_busy_pct": True, "step_gap_seconds": 5})
    assert store.config() == {**store.DEFAULTS, "step_gap_seconds": 5}
    (store.HOME / "settings.json").write_text('{"poll_seconds": 20,}')
    assert store.config() == store.DEFAULTS


@pytest.mark.parametrize("saved, used", [
    ({"start_free_memory_pct": 5}, {}),
    ({"pause_free_memory_pct": 25}, {}),
    ({"start_free_memory_pct": 5, "pause_free_memory_pct": 4}, {"start_free_memory_pct": 5, "pause_free_memory_pct": 4}),
    ({"after_merge_start_minutes": 150}, {}),
    ({"after_merge_max_minutes": 5}, {}),
    ({"after_merge_max_minutes": 10}, {"after_merge_max_minutes": 10}),
    ({"start_free_memory_pct": 5, "poll_seconds": 20}, {"poll_seconds": 20}),
])  # fmt: skip
def test_two_numbers_that_cannot_go_together_are_their_defaults(saved, used):
    store.save_settings(saved)
    assert store.config() == {**store.DEFAULTS, **used}


def test_the_page_says_when_factory_poll_is_used_and_keeps_the_saved_number(ask, monkeypatch):
    store.save_settings(NUMBERS)
    assert "FACTORY_POLL" not in ask("GET", "/settings")[2]
    monkeypatch.setattr(pipeline, "POLL", 3)
    shown = ask("GET", "/settings")[2]
    assert "FACTORY_POLL is set, so it is 3." in shown
    posted = dict(re.findall('type="number" name="([^"]*)" value="([^"]*)"', shown))  # what a browser sends
    ask("POST", "/settings", **{**posted, "test_timeout_minutes": 15})
    assert store.settings() == {**NUMBERS, "test_timeout_minutes": 15}


def test_every_link_works_on_its_own_and_under_a_path(ask):
    task = store.add(repo="/repo", request="Add it", chat="", builder="a:one", reviewer="b:two", base="main", tests="")
    for root in ("/", "/factory/"):
        reached = set()
        for path in ("", f"task/{task}", "settings"):
            for url in re.findall('(?:href|action)="([^"]*)"', ask("GET", f"/{path}")[2]):
                to = urljoin(f"http://host{root}{path}", url)
                assert to.startswith(f"http://host{root}")
                reached.add(to.removeprefix(f"http://host{root}"))
        assert reached == {"", f"task/{task}", "settings"}


def test_saves_at_the_same_time_do_not_mix():
    models = [{"builder": "a" * n, "reviewer": "b" * n} for n in (1, 50_000)]
    wrong = []

    def save(new):
        try:
            for _ in range(100):
                store.save_settings(new)
                assert store.settings() in models
        except Exception as error:  # noqa: BLE001 - a thread's error is not seen otherwise
            wrong.append(error)

    threads = [threading.Thread(target=save, args=(new,)) for new in models * 2]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not wrong and [f.name for f in store.HOME.iterdir()] == ["settings.json"]


def test_start_uses_the_defaults_unless_a_model_is_named(monkeypatch):
    with pytest.raises(SystemExit, match="no default builder.*--builder.*Settings"):
        start(monkeypatch)
    with pytest.raises(SystemExit, match="no default reviewer"):
        start(monkeypatch, "--builder", "a:one")
    store.save_settings({"builder": "a:one", "reviewer": "a:one"})
    task = start(monkeypatch)
    assert (task["builder"], task["reviewer"]) == ("a:one", "a:one")
    task = start(monkeypatch, "--reviewer", "b:two")
    assert (task["builder"], task["reviewer"]) == ("a:one", "b:two")


# Effort: one of the model's own levels.


def test_the_page_saves_an_effort_and_says_which_level_is_built_in(ask):
    shown = ask("GET", "/settings")[2]
    assert shown.count('<option value="">Choose a model first</option>') == 2
    store.save_settings({"builder": "a:one", "reviewer": "c:four"})  # a file from before there was an effort
    shown = ask("GET", "/settings")[2]
    assert '<option value="">Built-in: medium</option><option value="low">' in shown and "No levels to choose from</option></select>" in shown
    ask("POST", "/settings", builder="a:one", builder_effort="high", reviewer="c:three", reviewer_effort="")
    assert store.settings() == {"builder": "a:one", "builder_effort": "high", "reviewer": "c:three"}
    shown = ask("GET", "/settings")[2]
    assert '<option value="high" selected>' in shown and '<option value="">Built-in</option><option value="low">' in shown
    ask("POST", "/settings", builder="a:one", builder_effort="", reviewer="c:three", reviewer_effort="low")
    assert store.settings() == {"builder": "a:one", "reviewer": "c:three", "reviewer_effort": "low"}


def test_the_page_refuses_an_effort_the_model_does_not_offer(ask):
    store.save_settings({"builder": "a:one", "builder_effort": "high"})
    for model, why in (("b:two", "b:two has no effort level high. It has low, ultra."), ("c:four", "It has none to choose from.")):
        status, _, body = ask("POST", "/settings", builder=model, builder_effort="high")
        assert status == 400 and why in body
    assert store.settings() == {"builder": "a:one", "builder_effort": "high"}


def test_a_saved_effort_stays_only_with_its_model(ask):
    store.save_settings({"builder": "a:one", "builder_effort": "gone"})
    assert "gone (not offered now)" in ask("GET", "/settings")[2]
    ask("POST", "/settings", builder="a:one", test_timeout_minutes=15)  # a browser leaves out what isn't offered
    assert store.settings() == {"builder": "a:one", "builder_effort": "gone", "test_timeout_minutes": 15}
    ask("POST", "/settings", builder="b:two")
    assert store.settings() == {"builder": "b:two", "test_timeout_minutes": 15}
    ask("POST", "/settings", builder="", builder_effort="low")
    assert store.settings() == {"test_timeout_minutes": 15}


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
def test_a_task_runs_at_the_effort_named_or_saved_or_built_in(monkeypatch, capsys, ask, flags, runs):
    store.save_settings({"builder": "a:one", "builder_effort": "high", "reviewer": "b:two"})
    task = start(monkeypatch, *flags)
    assert (task["builder"], task["builder_effort"], task["reviewer"], task["reviewer_effort"]) == runs
    says = [f"{runs[0]}, {runs[1] or 'built-in'} effort", f"{runs[2]}, {runs[3]} effort"]
    printed, shown = capsys.readouterr().out, ask("GET", f"/task/{task['id']}")[2]
    assert all(line in printed and line in shown for line in says)


def test_start_refuses_an_effort_the_model_does_not_offer(monkeypatch):
    store.save_settings({"builder": "a:one", "reviewer": "a:one"})
    with pytest.raises(SystemExit, match="a:one has no effort level ultra. It has low, medium, high.*factory models"):
        start(monkeypatch, "--builder-effort", "ultra")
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


def test_a_record_from_before_effort_keeps_working(ask):
    store.HOME.mkdir()
    old = "".join(line for line in store.SCHEMA.splitlines(True) if "_effort" not in line)
    db = sqlite3.connect(store.HOME / "factory.db")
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
    store.step("old", "to builder", "Go", model="a:one")
    store.step("old", "from reviewer", "pass: Fine.", verdict="pass", problems=[], summary="Fine.")
    body = ask("GET", "/task/old")[2]
    assert body.count("a:one, built-in effort") == 2 and "Reviewer: pass" in body

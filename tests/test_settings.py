"""The settings: changed on the page or in the file, and used from then on."""

import re
import sys
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode, urljoin

import pytest

from factory import cli, github, page, pipeline, store, t3


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "HOME", tmp_path / "store")
    monkeypatch.setattr(pipeline, "POLL", None)
    monkeypatch.setattr(t3, "models", lambda: [("a:one", "A"), ("b:two", "B")])
    monkeypatch.setattr(github, "checkout_of", lambda folder: "/repo")
    monkeypatch.setattr(github, "default_branch", lambda repo: "main")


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
    assert "selected" not in ask("GET", "/settings")[2]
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
    "review_rounds": 5, "test_timeout_minutes": 45, "poll_seconds": 90, "after_merge_start_minutes": 0, "after_merge_max_minutes": 60,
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
    ({"review_rounds": 0}, "must be 1 or more"),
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
    store.save_settings({"builder": "a:one", "poll_seconds": "soon", "review_rounds": 0, "max_cpu_busy_pct": True, "step_gap_seconds": 5})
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
    ask("POST", "/settings", **{**posted, "review_rounds": 8})
    assert store.settings() == {**NUMBERS, "review_rounds": 8}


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

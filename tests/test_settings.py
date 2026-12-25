"""The default models: set on the page, used by `factory start`."""

import sys
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode

import pytest

from factory import cli, github, page, store, t3


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "HOME", tmp_path / "store")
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
    assert 'href="/settings"' in ask("GET", "/")[2]
    assert "selected" not in ask("GET", "/settings")[2]
    assert ask("POST", "/settings", builder="a:one", reviewer="b:two")[:2] == (303, "/settings?saved")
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

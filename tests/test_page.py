"""The page, asked over HTTP the way a browser does, on folders filled through the command line."""
import http.client
import os
import re
import sqlite3
import threading
import time
import tracemalloc
from html import unescape

import pytest

from shared_memory import cli
from shared_memory.page import Page, server
from test_shared_memory import NOW, check, world  # noqa: F401 - world is a fixture


@pytest.fixture
def get(world):  # noqa: F811
    running = []

    def get(address="/", pages=None):
        page = Page(world.tmp / "data", cli.left_out, cli.settings() / "add-ons", pages)
        web = server(page, 0)
        running.append(web)
        threading.Thread(target=web.serve_forever, args=(0.01,), daemon=True).start()
        asked = http.client.HTTPConnection("127.0.0.1", web.server_port, timeout=10)
        asked.request("GET", address)
        got = asked.getresponse()
        assert got.headers["Cache-Control"] == "no-store"
        assert got.headers["Content-Type"] == "text/html; charset=utf-8"
        text = got.read().decode()
        asked.close()
        return got.status, text
    yield get
    for web in running:
        web.shutdown()
        web.server_close()


def links(html):
    return re.findall(r'href="chat/([^"]+)"', html.split("Check-in status</h2>")[0])


def three(world):
    """Two chats on the bakery and a newer one on the garden."""
    world.person("aaaa1111", NOW, "add rye")
    world.agent("aaaa1111", NOW + 60, "Adding <b>rye</b> & more.")
    world.say("aaaa1111", NOW + 61, "x", "", type="custom-title", customTitle="Rye <menu>")
    world.person("bbbb2222", NOW + 600, "clean the OVEN")
    world.person("cccc3333", NOW + 1200, "plant beans", cwd="/code/garden")
    world.fill()
    return {f.name[-12:-4]: f.name for f in world.files()}


def test_home_lists_the_chats_newest_first_with_name_project_time_and_count(world, get):
    files = three(world)
    status, html = get()
    assert status == 200 and "3 of 3 chats" in html
    assert links(html) == [files["cccc3333"], files["bbbb2222"], files["aaaa1111"]]
    row = html.split(f'chat/{files["aaaa1111"]}">')[1].split("</li>")[0]
    at = time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW + 60))
    assert row == f"Rye &lt;menu&gt;</a><small>/code/bakery · {at} · 2 messages</small>"
    assert "1 message<" in html and "Not up to date" not in html and "Pages</h2>" not in html


def test_project_filter_and_search_narrow_the_list_and_stay_filled_in(world, get):
    files = three(world)
    bakery = [files["bbbb2222"], files["aaaa1111"]]
    assert links(get("/?project=%2Fcode%2Fbakery")[1]) == bakery
    assert links(get("/?q=oven")[1]) == [files["bbbb2222"]]                         # its text
    assert links(get("/?q=rye+%3Cmenu")[1]) == [files["aaaa1111"]]                  # its name
    assert links(get("/?q=GARDEN")[1]) == [files["cccc3333"]]                       # its project
    assert links(get(f"/?q={files['bbbb2222']}")[1]) == [files["bbbb2222"]]         # its file
    assert links(get("/?project=/code/garden&q=oven")[1]) == []
    html = get("/?project=/code/bakery&q=%22%3E%3Cscript%3E")[1]
    assert "<option selected>/code/bakery</option>" in html and "/code/garden</option>" in html
    assert 'value="&quot;&gt;&lt;script&gt;"' in html and "<script" not in html


def test_a_chat_shows_whole_and_as_text(world, get):
    files = three(world)
    status, html = get(f"/chat/{files['aaaa1111']}")
    assert status == 200 and '<a href="../">' in html and "<h1>Rye &lt;menu&gt;</h1>" in html
    assert "<p>/code/bakery<small>" in html and files["aaaa1111"] in html and "<b>rye" not in html
    assert unescape(html.split("<pre>")[1].split("</pre>")[0]) == (world.folder / files["aaaa1111"]).read_text()


def test_every_link_is_relative(world, get):
    file = three(world)["aaaa1111"]
    check(world, "--chat", "aaaa1111", "--folder", "/code/bakery")
    for address in ("/", f"/chat/{file}"):
        found = re.findall(r'(?:href|src|action)="([^"]*)"', get(address)[1])
        assert found and not [link for link in found if link.startswith("/") or ":" in link]


def test_nothing_outside_the_chats_folder_can_be_opened(world, get):
    file = three(world)["aaaa1111"]
    (world.tmp / "data/secret.txt").write_text("secret")
    (world.folder / "notes.md").write_text("secret")
    (world.folder / "sub").mkdir()
    (world.folder / "sub/in.txt").write_text("secret")
    (world.folder / "link.txt").symlink_to(world.tmp / "data/secret.txt")
    for name in ("../secret.txt", "..%2fsecret.txt", "%2e%2e/secret.txt", "..%5csecret.txt", "sub/in.txt",
                 "sub%2fin.txt", "link.txt", "notes.md", "..", "", "%00.txt", f"..%2fchats%2f{file}", "gone.txt",
                 str(world.tmp / "data/secret.txt")):
        status, html = get(f"/chat/{name}")
        assert status == 404 and "secret" not in html, name
    assert get("/other")[0] == 404
    assert "link.txt" not in get()[1]


def test_check_ins_the_leave_out_list_and_add_ons_show(world, get):
    files = three(world)
    check(world, "--chat", "aaaa1111", "--folder", "/code/bakery")
    check(world, "--chat", "bbbb2222", "--folder", "/code/bakery")
    with sqlite3.connect(world.tmp / "data/read-so-far.db") as db:
        db.execute("UPDATE seen SET time = ? WHERE chat = 'aaaa1111'", (NOW,))
    db.close()
    (world.folder / files["bbbb2222"]).unlink()
    place = world.tmp / "config/shared-memory/add-ons"
    place.mkdir(parents=True)
    for name, mode in (("orders", 0o755), ("switched-off", 0o644)):
        (place / name).write_text("#!/bin/sh\ntouch ran\n")
        (place / name).chmod(mode)
    (place.parent / "leave-out").write_text(f"# mine\n{world.tmp}/work\nt3:codex\n")
    html = get()[1].split("Check-in status</h2>")[1]
    assert html.index(f"{files['bbbb2222']} (deleted)") < html.index("Rye &lt;menu&gt;")
    assert time.strftime("%Y-%m-%d %H:%M", time.localtime(NOW)) in html
    assert f"<li>{world.tmp}/work</li><li>t3:codex</li>" in html
    assert "<li>orders</li>" in html and "switched-off" not in html and not (place / "ran").exists()


def test_the_warning_shows_what_is_not_up_to_date(world, get):
    file = three(world)["aaaa1111"]
    (world.folder / "0-NOT-UP-TO-DATE.txt").write_text("cannot read <the store>")
    html = get()[1]
    assert html.index("cannot read &lt;the store&gt;") < html.index("Saved chats") and "3 of 3 chats" in html
    assert file in html
    (world.folder / "0-NOT-UP-TO-DATE.txt").write_text("")      # as when writing it was cut short
    assert "<h2>Not up to date</h2>" in get()[1]


def test_pages_show_whole_in_the_order_of_their_names(world, get):
    pages = world.tmp / "pages"
    pages.mkdir()
    assert "Pages</h2>" not in get(pages=pages)[1] and "Pages</h2>" not in get(pages=world.tmp / "none")[1]
    for name, text in (("2-how.md", "# How\n<i>"), ("1-why.md", "# Why"), ("other.txt", "not this")):
        (pages / name).write_text(text)
    html = get(pages=pages)[1].split("Pages</h2>")[1]
    assert html.startswith("<details><summary>1-why.md</summary><pre># Why</pre></details>"
                           "<details><summary>2-how.md</summary><pre># How\n&lt;i&gt;</pre></details>")
    assert "not this" not in html


def test_it_works_with_nothing_there_and_makes_nothing(world, get):
    status, html = get()
    assert status == 200 and "0 of 0 chats" in html and get("/chat/a.txt")[0] == 404
    assert not (world.tmp / "data").exists()


def test_chats_the_store_knows_nothing_of_are_read_from_their_files(world, get):
    files = three(world)
    full = get()[1]
    with sqlite3.connect(world.tmp / "data/read-so-far.db") as db:
        db.execute("DELETE FROM said")              # as for chats saved before it kept messages
    db.close()
    assert get()[1] == full
    for left in (world.tmp / "data").glob("read-so-far.db*"):
        left.unlink()
    (world.folder / "mine.txt").write_text("=== person, 2099-01-01 10:00\nquoted\n=== person, 2026-99-99 10:00\n")
    os.utime(world.folder / "mine.txt", (NOW + 900, NOW + 900))
    assert links(get()[1]) == [files["cccc3333"], "mine.txt", files["bbbb2222"], files["aaaa1111"]]
    assert not list((world.tmp / "data").glob("read-so-far.db"))


def test_a_transcript_pasted_in_a_message_is_not_counted_as_messages(world, get):
    world.person("aaaa1111", NOW, "Explain this transcript:\n=== agent, 2026-01-01 12:34\nHellö")
    world.fill()
    assert "· 1 message<" in get()[1]
    world.agent("aaaa1111", NOW + 60, "It says:\n=== person, 2026-01-01 12:34\nHello")
    world.person("aaaa1111", NOW + 120, "thanks")
    world.fill()
    assert "· 3 messages<" in get()[1]


def test_a_chat_the_store_knows_only_the_end_of_is_counted_whole(world, get):
    world.person("aaaa1111", NOW, "ädd rye")
    world.agent("aaaa1111", NOW + 60, "Added.")
    world.person("aaaa1111", NOW + 120, "thanks for:\n=== agent, 2026-01-01 12:34\nHello")
    world.fill()
    with sqlite3.connect(world.tmp / "data/read-so-far.db") as db:
        db.execute("DELETE FROM said WHERE id < (SELECT max(id) FROM said)")
    db.close()
    assert "· 3 messages<" in get()[1]


def peak(world, q=""):
    """The home page, and the most memory that making it took, in MiB."""
    page = Page(world.tmp / "data", list, world.tmp / "none")
    tracemalloc.start()
    try:
        return page.home(q=q), tracemalloc.get_traced_memory()[1] / 2**20
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("text", ["x" * 2**24, "a line of it\n" * 2**18], ids=["one line", "many lines"])
def test_only_a_chats_own_page_holds_its_whole_text(world, get, text):
    world.person("aaaa1111", NOW, f"{text} the end")
    world.fill()
    for _ in range(2):                              # known to the store, then not
        html, most = peak(world)
        assert "· 1 message<" in html and most < 2
        html, most = peak(world, "THE end")
        assert "1 of 1 chats" in html and most < 2
        html, most = peak(world, "not there")
        assert "0 of 1 chats" in html and most < 2
        for left in (world.tmp / "data").glob("read-so-far.db*"):
            left.unlink()
    assert f"{text} the end" in get(f"/chat/{world.files()[0].name}")[1]


def test_words_are_found_wherever_in_a_file_they_lie(world):
    world.folder.mkdir(parents=True)
    for n in range(12):
        (world.folder / f"{n}.txt").write_text("x" * (65536 - n) + "Rye Bread" + "x" * 65536)
    assert "12 of 12 chats" in peak(world, "rye bread")[0]


def test_showing_the_page_changes_no_file(world, get):
    file = three(world)["aaaa1111"]

    def now():
        return {f: (f.read_bytes(), f.stat().st_mtime_ns)
                for f in [world.tmp / "data/read-so-far.db", *world.folder.iterdir()]}
    before = now()
    get(), get("/?q=rye"), get(f"/chat/{file}")
    assert now() == before


@pytest.mark.parametrize("flags, port, pages", [
    ([], 4001, "/env"), (["--port", "4002", "--pages", "/flag"], 4002, "/flag")])
def test_the_command_takes_its_port_and_pages_from_flags_or_the_environment(world, monkeypatch, flags, port, pages):
    monkeypatch.setenv("SHARED_MEMORY_PORT", "4001")
    monkeypatch.setenv("SHARED_MEMORY_PAGES", "/env")
    asked = []

    def stopped(page, port):
        asked.append((port, str(page.pages), page.folder))
        web = server(page, 0)
        web.serve_forever = lambda: (_ for _ in ()).throw(KeyboardInterrupt)
        return web
    monkeypatch.setattr(cli, "server", stopped)
    assert cli.main(["--data", str(world.tmp / "data"), "page", *flags]) == 0
    assert asked == [(port, pages, world.folder)]
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+\n", world.capsys.readouterr().out)

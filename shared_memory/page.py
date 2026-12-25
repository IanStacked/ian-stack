"""The page: the saved chats, who checked in, and a folder of Markdown pages, to read in a browser.

It only reads. Every link is relative, so it works the same at its own address and under a folder of another site.
"""
import contextlib
import re
import sqlite3
import time
from collections import namedtuple
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote

from .chats import PROBLEMS
from .check_in import programs, when
from .projects import project

RECENT = 20
PIECE = 65536                                       # how much of a file is read at once; a line can be any length
MESSAGE = re.compile(r"=== (?:person|agent(?: \(.*\))?)(?:, (\d{4}-\d\d-\d\d \d\d:\d\d))?\n")
FRAME = """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark }}
body {{ font: 16px/1.5 system-ui, sans-serif; max-width: 52rem; margin: 0 auto; padding: 1rem;
       overflow-wrap: anywhere }}
h1 {{ font-size: 1.4rem }} h2 {{ font-size: 1.1rem; margin-top: 2rem }} h3 {{ font-size: 1rem }}
ul {{ list-style: none; padding: 0 }} li {{ padding: .4rem 0; border-top: 1px solid #8884 }}
small {{ display: block; opacity: .7 }}
pre {{ white-space: pre-wrap; font: .85rem/1.5 ui-monospace, monospace }}
form {{ display: flex; flex-wrap: wrap; gap: .5rem }} form * {{ font: inherit; max-width: 100% }}
input {{ flex: 1 1 12rem; min-width: 0 }}
summary {{ cursor: pointer }}
.warning {{ border: 2px solid #c60; border-radius: .4rem; padding: 0 1rem }}
</style>
{body}
</html>
"""

Chat = namedtuple("Chat", "file name project time messages")


class Page:
    def __init__(self, data, left_out, add_ons, pages=None):
        """`left_out` is asked each time, so a change to the list shows without a restart."""
        data = Path(data).expanduser()
        self.folder, self.db, self.left_out, self.add_ons = data / "chats", data / "read-so-far.db", left_out, add_ons
        self.pages = Path(pages).expanduser() if pages else None

    def answer(self, address):
        """The HTML for an address, or None when there is nothing there."""
        path, _, query = address.partition("?")
        if path == "/":
            asked = parse_qs(query)
            return self.home(asked.get("project", [""])[0], asked.get("q", [""])[0].strip())
        if path.startswith("/chat/"):
            return self.chat(unquote(path.removeprefix("/chat/")))
        return None

    def home(self, chosen="", q=""):
        chats = sorted(self._chats(), key=lambda c: c.time, reverse=True)
        found = [c for c in chats if chosen in ("", c.project) and
                 (any(q.casefold() in words.casefold() for words in (c.name, c.project, c.file)) or
                  _says(self.folder / c.file, q))]
        projects = "".join(f"<option{' selected' if p == chosen else ''}>{escape(p)}</option>"
                           for p in sorted({c.project for c in chats if c.project}))
        pages = sorted(p for p in self.pages.glob("*.md") if p.is_file()) if self.pages else []
        body = ('<h1>Context layer</h1><p><a href="#check-ins">Check-in status</a>' +
                (' · <a href="#pages">Pages</a>' if pages else "") + "</p>")
        warning = self.folder / PROBLEMS
        if warning.exists():
            body += f'<div class="warning"><h2>Not up to date</h2><pre>{escape(_read(warning))}</pre></div>'
        body += (f'<h2>Saved chats</h2><form action="./"><select name="project" aria-label="Project">'
                 f'<option value="">All projects</option>{projects}</select>'
                 f'<input type="search" name="q" value="{escape(q)}" placeholder="Search" aria-label="Search">'
                 f"<button>Show</button></form><p>{len(found):,} of {len(chats):,} chats</p>")
        body += _list(f"{_link(c.file, c.name)}<small>{escape(c.project)} · {when(c.time)} · "
                      f"{c.messages:,} message{'' if c.messages == 1 else 's'}</small>" for c in found)
        body += '<h2 id="check-ins">Check-in status</h2>' + self._check_ins({c.file for c in chats})
        body += "<h3>Left out</h3>" + _list(escape(str(name)) for name in self.left_out())
        body += "<h3>Add-ons</h3>" + _list(escape(program.name) for program in programs(self.add_ons))
        if pages:
            body += '<h2 id="pages">Pages</h2>' + "".join(
                f"<details><summary>{escape(p.name)}</summary><pre>{escape(_read(p))}</pre></details>" for p in pages)
        return FRAME.format(title="Context layer", body=body)

    def chat(self, file):
        # Only a name the folder itself lists is ever opened, so no path can lead out of it.
        chat = next(self._chats(file), None)
        return chat and FRAME.format(title=escape(chat.name), body=(
            f'<p><a href="../">Back</a></p><h1>{escape(chat.name)}</h1>'
            f"<p>{escape(chat.project)}<small>{escape(chat.file)}</small></p>"
            f"<pre>{escape(_read(self.folder / file))}</pre>"))

    def _chats(self, only=None):
        """Each chat that has a file now, or only the one in that file."""
        known = {file: about for file, *about in self._rows("""SELECT file, name, max(time), count(s.id), min(start),
            (SELECT project FROM said p WHERE p.chat = c.chat AND who = 'person' ORDER BY id DESC LIMIT 1)
            FROM chats c LEFT JOIN said s USING (chat) GROUP BY c.chat""")}
        for path in self.folder.glob("*.txt"):
            if only not in (None, path.name) or path.name == PROBLEMS or ".." in path.name:
                continue
            if path.resolve().parent != self.folder.resolve() or not path.is_file():
                continue                            # a link that leads out of the folder
            name, last, kept, start, where = known.get(path.name, (None, None, 0, None, None))
            try:
                changed = path.stat().st_mtime
                # The store has no messages from before it kept them; those are found in the text ahead of its first.
                folder, older, said = _skim(path, start)
            except FileNotFoundError:
                continue                            # deleted just now
            if not last:
                last = changed
                with contextlib.suppress(ValueError):           # no message, or no time on it
                    last = time.mktime(time.strptime(said, "%Y-%m-%d %H:%M"))
            if where is None:
                where = project(folder)
            yield Chat(path.name, name or path.name, where, last, kept + older)

    def _check_ins(self, files):
        rows = self._rows("SELECT file, name, seen.time FROM seen JOIN chats USING (chat) "
                          f"ORDER BY seen.time DESC LIMIT {RECENT}")
        return "<h3>Latest check-ins</h3>" + _list(
            f"{_link(file, name or file) if file in files else escape(name or file) + ' (deleted)'}"
            f"<small>{when(at)}</small>" for file, name, at in rows)

    def _rows(self, query):
        if not self.db.exists():
            return []
        with contextlib.closing(sqlite3.connect(f"{self.db.absolute().as_uri()}?mode=ro", uri=True)) as db:
            return db.execute(query).fetchall()


def server(page, port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            html = page.answer(self.path)
            body = (html or FRAME.format(title="Not found", body="<h1>Not found</h1>")).encode(errors="replace")
            self.send_response(200 if html else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass                                    # it would write down every search

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def _read(path):
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def _skim(path, stop):
    """The folder a chat's file names, how many messages it has before byte `stop`, and the time on the last."""
    folder, messages, said, at, begins = "", 0, "", 0, True
    with open(path, "rb") as f:
        while piece := f.readline(PIECE if stop is None else min(PIECE, stop - at)):
            if begins and piece.startswith(b"folder ") and not folder and not messages:
                folder = piece[7:].decode(errors="replace").strip()
            if begins and piece.startswith(b"=== ") and (found := MESSAGE.fullmatch(piece.decode(errors="replace"))):
                messages, said = messages + 1, found[1] or ""
            at += len(piece)
            begins = piece.endswith(b"\n")
    return folder, messages, said


def _says(path, q):
    """Whether a file has these words, whatever their case."""
    q, end = q.casefold(), ""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            while piece := f.read(PIECE):
                piece = end + piece.casefold()
                if q in piece:
                    return True
                end = piece[-len(q):]               # the words can lie across two pieces
    except FileNotFoundError:
        pass                                        # deleted just now
    return False


def _link(file, name):
    return f'<a href="chat/{quote(file)}">{escape(name)}</a>'


def _list(items):
    rows = "".join(f"<li>{item}</li>" for item in items)
    return f"<ul>{rows}</ul>" if rows else "<p>None</p>"

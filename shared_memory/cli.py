import argparse
import contextlib
import json
import os
import sys
from pathlib import Path

from . import hooks
from .chats import Chats
from .check_in import check_in
from .page import Page, server
from .readers import found


def data_folder():
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    return os.environ.get("SHARED_MEMORY_DATA") or Path(base) / "shared-memory"


def settings():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "shared-memory"


def left_out():
    """What this person's own list names, one a line: folders, and T3 Code setups as `t3:<id>`."""
    try:
        lines = (settings() / "leave-out").read_text().splitlines()
    except FileNotFoundError:
        return []
    named = [line.strip() for line in lines if line.strip() and line[0] != "#"]
    return [name if name.startswith("t3:") else Path(name).expanduser().resolve() for name in named]


def main(argv=None):
    p = argparse.ArgumentParser(prog="shared-memory",
                                description="Keeps past agent chats as plain text files, one per chat.")
    p.add_argument("--data", default=data_folder(), metavar="FOLDER",
                   help="where the files are kept, in its chats folder (default: %(default)s)")
    p.add_argument("--chats", action="append", default=[], metavar="FOLDER",
                   help="a folder of Claude Code transcripts, instead of the usual places; may be repeated")
    p.add_argument("--t3", type=Path, default=Path.home() / ".t3/userdata/statev2.sqlite", metavar="FILE",
                   help="T3 Code's store, read if it is there (default: %(default)s)")
    do = p.add_subparsers(dest="do", required=True, metavar="COMMAND")
    do.add_parser("fill", help="adds what was said since the last time; prints how many chats that was and "
                               "what was read")
    c = do.add_parser("check-in", help="prints what the person said in their other chats on a project since their "
                                       "last message in this one, word for word; prints nothing when that is nothing",
                      description="Prints what the person said in their other chats on a project since their last "
                                  "message in this one: each message word for word, with the chat's name, the time, "
                                  "the agent message before it, and the file that holds the whole chat. "
                                  "Without --chat it reads the JSON that Claude Code, Codex and Antigravity write to "
                                  "a hook, and answers in the form that tool takes. A chat's first check-in covers "
                                  "the last 24 hours instead.")
    c.add_argument("--chat", help="the id of the chat the text is for")
    c.add_argument("--folder", default=os.getcwd(), help="where that chat is working (default: here)")
    w = do.add_parser("page", help="shows the saved chats and the check-in's status in a browser, on this computer "
                                   "only; changes nothing")
    w.add_argument("--port", type=int, default=os.environ.get("SHARED_MEMORY_PORT") or 3792,
                   help="(default: %(default)s)")
    w.add_argument("--pages", default=os.environ.get("SHARED_MEMORY_PAGES"), metavar="FOLDER",
                   help="a folder of Markdown files to show too")
    a = p.parse_args(argv)

    if a.do == "page":
        return _page(a)
    readers = found(a.chats, a.t3, left_out())
    if a.do == "check-in":
        return _check_in(a, readers)
    chats = Chats(a.data, readers)
    try:
        gained = chats.fill()
    finally:
        chats.close()
    print(f"{gained} chats gained text in {chats.folder}")
    print("read from " + (", ".join(str(place) for r in readers for place in r.places) or "nowhere"))
    for problem in chats.problems:
        print(problem, file=sys.stderr)
    return 1 if chats.problems else 0


def _page(a):
    with server(Page(a.data, left_out, settings() / "add-ons", a.pages), a.port) as web:
        print(f"http://127.0.0.1:{web.server_port}", flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            web.serve_forever()
    return 0


def _check_in(a, readers):
    hook = None if a.chat else json.load(sys.stdin)
    asked = hooks.asked(hook, readers, left_out()) if hook else (a.chat, a.folder)
    text = ""
    if asked:
        chats = Chats(a.data, readers, wait=2)
        try:
            # The first filling takes minutes and is not for a message to wait on.
            if chats.begun():
                if chats.ours:
                    chats.fill()
                text = check_in(chats, *asked, settings() / "add-ons")
        finally:
            chats.close()
    text = hooks.answer(hook, text) if hook else text
    if text:
        print(text)
    return 0

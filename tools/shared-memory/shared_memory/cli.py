import argparse
import json
import os
import sys
from pathlib import Path

from . import hooks
from .chats import Chats
from .check_in import check_in
from .readers import Unreadable, found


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
    do.add_parser("fill", help="adds what was said since the last time, and the first time starts from now; "
                               "prints how many chats that was and what was read")
    c = do.add_parser("check-in", help="runs the person's add-ons for a chat and prints what they print",
                      description="Runs the programs in the person's add-ons folder for a chat and prints what they "
                                  "print. Without --chat it reads the JSON that Claude Code, Codex and Antigravity "
                                  "write to a hook, and answers in the form that tool takes.")
    c.add_argument("--chat", help="the id of the chat the text is for")
    c.add_argument("--folder", default=os.getcwd(), help="where that chat is working (default: here)")
    a = p.parse_args(argv)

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


def _others(chat, readers):
    """What T3 Code says of the other chats: None when that can't be known, and nothing without T3 Code."""
    try:
        return next((reader.others(chat) for reader in readers if hasattr(reader, "others")), {"open": None, "left_out": []})
    except Unreadable:
        return None


def _check_in(a, readers):
    hook = None if a.chat else json.load(sys.stdin)
    asked = hooks.asked(hook, readers, left_out()) if hook else (a.chat, a.folder)
    others = _others(asked[0], readers) if asked else None
    if asked and others and asked[0] in others["left_out"]:
        asked = None
    text = check_in(*asked, settings() / "add-ons", others) if asked else ""
    text = hooks.answer(hook, text) if hook else text
    if text:
        print(text)
    return 0

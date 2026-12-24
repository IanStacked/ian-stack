import argparse
import os
import sys
from pathlib import Path

from .chats import Chats
from .readers import found


def data_folder():
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    return os.environ.get("SHARED_MEMORY_DATA") or Path(base) / "shared-memory"


def left_out():
    """The folders this person's own list names, one a line."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    try:
        lines = (Path(base) / "shared-memory" / "leave-out").read_text().splitlines()
    except FileNotFoundError:
        return []
    return [Path(line.strip()).expanduser().resolve() for line in lines if line.strip() and line[0] != "#"]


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
    a = p.parse_args(argv)

    readers = found(a.chats, a.t3, left_out())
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

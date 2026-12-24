import argparse
import datetime
import os

from .history import Repo
from .look import Look
from .readers import found
from .store import Store, default_place


def moment(text):
    return datetime.datetime.fromisoformat(text).timestamp()


def main(argv=None):
    p = argparse.ArgumentParser(prog="shared-memory",
                                description="What was said, which chat did it, and what came of it.")
    p.add_argument("--repo", default=".", help="the repo to ask about (default: this folder's)")
    p.add_argument("--chats", action="append", default=[], metavar="FOLDER",
                   help="a folder of transcripts, instead of the usual places; may be repeated")
    p.add_argument("--store", default=os.environ.get("SHARED_MEMORY_STORE") or default_place(),
                   help="where the links are kept (default: %(default)s)")
    p.add_argument("--until", type=moment, metavar="TIME",
                   help='leave out everything said from "YYYY-MM-DD HH:MM" on')
    do = p.add_subparsers(dest="do", required=True)
    look = do.add_parser("look", help="look something up")
    look.add_argument("thing", nargs="+", help="words, path, path:line, commit, #pull-request or chat:number")
    a = p.parse_args(argv)

    repo = Repo(a.repo)
    store = Store(a.store, found(a.chats), a.until)
    store.update()
    answers = Look(repo, store)
    print("\n".join(answers.up(" ".join(a.thing))).rstrip())
    return 0

"""One reader per harness. A reader finds that harness's chats and turns them into the records below.

A reader is an object with:
  name                    a short word stored with each chat
  files()                 every transcript file it can find
  read(path, offset)      (records, new offset): what was added to the file since `offset`
  text(path, offset)      the words of the message at `offset`
  command(path, offset)   the command at `offset`
"""
from typing import NamedTuple, Optional


class Message(NamedTuple):
    chat: str
    time: float
    who: str            # "person" or "agent"
    uid: str            # the harness's own id, so a chat copied on resume counts once
    offset: int
    text: str


class Command(NamedTuple):
    """A command that commits or opens a pull request."""
    chat: str
    time: float
    uid: str
    offset: int
    folder: str


class Outcome(NamedTuple):
    """What such a command printed: the commit it made, or the pull request's address."""
    uid: str
    commit: Optional[str]
    pull: Optional[str]


def found(chat_folders=()):
    from .claude import Claude
    return [Claude(chat_folders)]

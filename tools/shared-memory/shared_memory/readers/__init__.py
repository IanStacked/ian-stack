"""One reader per place chats are kept. A reader turns what it finds there into the records below.

A reader is an object with:
  places                 what it reads, to show a person
  grown(states, start)   (source, chat id) of each source that gained something; `states` holds what
                         `read` last returned for each source, and one not touched since `start` is passed over
  read(source, state)    (records, state): what the source gained since `state`; {} is its beginning

Either raises Unreadable when what it finds is not in a form it knows. Any other error from `read` counts
as that too, for the one chat.
"""
from typing import NamedTuple


class Unreadable(Exception):
    pass


class Message(NamedTuple):
    time: float
    who: str            # "person", "agent" or "program"
    text: str
    folder: str         # where the chat was working
    model: str = ""     # which model wrote it, for an agent's


class Note(NamedTuple):
    """Something that happened in a chat: a commit, a pull request, or the chat being given a name."""
    time: float
    what: str
    text: str


def found(chat_folders=(), t3_store=None, left_out=()):
    from .claude import Claude
    from .t3 import T3
    t3 = [T3(t3_store, left_out)] if t3_store and t3_store.exists() else []
    return [Claude(chat_folders, left_out, t3_has_its_own=bool(t3)), *t3]

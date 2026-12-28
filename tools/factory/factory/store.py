"""The record: one row per task, and every step of it, in one SQLite file."""

import fcntl
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path

from . import states

HOME = Path(os.environ.get("FACTORY_HOME") or Path.home() / ".local/share/factory")

SCHEMA = """
create table if not exists tasks (
  id text primary key,
  created real not null,
  state text not null,      -- one of states.py
  since real not null default 0,      -- when it got there; 0 if that was before this was kept
  repo text not null,       -- the checkout the request was made in
  request text not null,    -- the brief from the chat
  conversation text not null default '', -- what the person wrote in the home chat, saved at `factory start`
  chat text not null,       -- the chat that asked; reviews, questions and news go there
  builder text not null,    -- provider:model
  reviewer text not null,
  builder_effort text not null default '',   -- if empty, the model's built-in one is used
  reviewer_effort text not null default '',
  base text not null,       -- the branch the pull request goes into; changes when that is another build's and is merged
  tests text not null,      -- the test command, if given with the request
  quick integer not null default 0,   -- 1 if the builder was asked for quick tests, because Landing runs the full check
  thread text not null default '',
  worktree text not null default '',
  review_thread text not null default '',
  review_worktree text not null default '',
  reviewed_commit text not null default '',
  todo text not null default '',      -- the message the builder still has to act on
  sent integer not null default 0,    -- 1 once the builder has been given it
  question text not null default '',  -- what the task is waiting on the home chat for
  decision text not null default '',  -- fix or ship
  answer text,
  pr text not null default '',
  seen text not null default '[]'     -- what on the pull request has been dealt with
);
create table if not exists steps (
  id integer primary key,
  task text not null,
  at real not null,
  kind text not null,
  text text not null,
  data text not null default '{}'
);
create index if not exists steps_task on steps (task, id);
"""


def pages():
    """The person's own pages, whole, to go before an agent's first message. Empty if there are none."""
    return "".join(f"{page.read_text()}\n\n" for page in sorted((HOME / "pages").glob("[!.]*.md")))


def settings():
    """What settings.json says: the default models, as provider:model under "builder" and "reviewer",
    and their efforts under "builder_effort" and "reviewer_effort".

    What isn't set is left out.
    """
    file = HOME / "settings.json"
    return json.loads(file.read_text()) if file.exists() else {}


def connect():
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(HOME / "factory.db", timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("pragma journal_mode = wal")
    db.executescript(SCHEMA)
    there = [column["name"] for column in db.execute("pragma table_info(tasks)")]
    texts = ("builder_effort", "reviewer_effort", "conversation", "review_thread", "review_worktree", "reviewed_commit", "decision")
    numbers = [("since", "real not null default 0"), ("quick", "integer not null default 0")]
    for name, kind in [*((name, "text not null default ''") for name in texts), *numbers]:
        if name not in there:  # a record from before this column existed
            try:
                db.execute(f"alter table tasks add column {name} {kind}")
            except sqlite3.OperationalError as error:
                if "duplicate column" not in str(error):  # another connection has just added it
                    raise
    return db


def add(**fields):
    fields = {"id": secrets.token_hex(3), "created": time.time(), "since": time.time(), "state": "queued", **fields}
    names = ", ".join(fields)
    marks = ", ".join("?" * len(fields))
    db = connect()
    db.execute(f"insert into tasks ({names}) values ({marks})", list(fields.values()))
    db.close()
    step(fields["id"], "request", fields["request"], chat=fields["chat"])
    return fields["id"]


def _rows(sql, *values):
    db = connect()
    rows = [dict(r) for r in db.execute(sql, values)]
    db.close()
    return rows


def get(task_id):
    rows = _rows("select * from tasks where id = ?", task_id)
    return rows[0] if rows else None


def tasks():
    return _rows("select * from tasks order by created desc")


def update(task_id, **fields):
    """Change a task. A move that states.py doesn't have is refused, and then nothing of it is saved.

    That can happen to a step of the Factory's when `factory cancel` or `factory fix` moved the task while it was at work.
    """
    db = connect()
    db.execute("begin immediate")  # so that nobody else moves it between the look and the change
    was = db.execute("select state from tasks where id = ?", [task_id]).fetchone()["state"]
    to = fields.get("state", was)
    allowed = states.can_go(was, to)
    if allowed:
        if to != was:
            fields["since"] = time.time()
        names = ", ".join(f"{name} = ?" for name in fields)
        db.execute(f"update tasks set {names} where id = ?", [*fields.values(), task_id])
    db.execute("commit")
    db.close()
    if not allowed:
        raise RuntimeError(f"Task {task_id} is {was}, and can't go from there to {to}.")


def check_open(task_id):
    """Raise if the task was closed, so that nothing new starts on it."""
    if get(task_id)["state"] == "closed":
        raise RuntimeError(f"task {task_id} is closed")


def step(task_id, kind, text, /, **data):
    db = connect()
    db.execute(
        "insert into steps (task, at, kind, text, data) values (?, ?, ?, ?, ?)",
        (task_id, time.time(), kind, text, json.dumps(data)),
    )
    db.close()


def steps(task_id):
    rows = _rows("select * from steps where task = ? order by id", task_id)
    return [{**row, "data": json.loads(row["data"])} for row in rows]


def hold_lock():
    """The open lock file if this process is now the one running tasks, else None."""
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = open(HOME / "running.lock", "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return None
    return lock

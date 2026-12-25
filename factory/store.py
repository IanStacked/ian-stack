"""The record: one row per task, and every step of it, in one SQLite file."""

import fcntl
import json
import os
import secrets
import sqlite3
import tempfile
import time
from pathlib import Path

HOME = Path(os.environ.get("FACTORY_HOME") or Path.home() / ".local/share/factory")

SCHEMA = """
create table if not exists tasks (
  id text primary key,
  created real not null,
  state text not null,      -- queued, building, waiting, following, ready, checking (what runs after the merge), merged, closed
  repo text not null,       -- the checkout the request was made in
  request text not null,    -- the person's words, unchanged
  chat text not null,       -- the chat that asked; questions and news go there
  builder text not null,    -- provider:model
  reviewer text not null,
  base text not null,       -- the branch the pull request goes into
  tests text not null,      -- the test command, if given with the request
  thread text not null default '',
  worktree text not null default '',
  todo text not null default '',      -- the message the builder still has to act on
  sent integer not null default 0,    -- 1 once the builder has been given it
  question text not null default '',  -- what the task is waiting to have answered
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
    """The default models, as {"builder": provider:model, "reviewer": provider:model}. One that isn't set is left out."""
    file = HOME / "settings.json"
    return json.loads(file.read_text()) if file.exists() else {}


def save_settings(new):
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile("w", dir=HOME, prefix="settings.", delete=False) as file:
        file.write(json.dumps(new, indent=2) + "\n")
    os.replace(file.name, HOME / "settings.json")  # in one go, because another save or `factory start` may be reading it


def connect():
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(HOME / "factory.db", timeout=30, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("pragma journal_mode = wal")
    db.executescript(SCHEMA)
    return db


def add(**fields):
    fields = {"id": secrets.token_hex(3), "created": time.time(), "state": "queued", **fields}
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
    db = connect()
    names = ", ".join(f"{name} = ?" for name in fields)
    db.execute(f"update tasks set {names} where id = ?", [*fields.values(), task_id])
    db.close()


def step(task_id, kind, text, /, **data):
    """Save a step. Returns its row, for `reword`."""
    db = connect()
    row = db.execute(
        "insert into steps (task, at, kind, text, data) values (?, ?, ?, ?, ?)",
        (task_id, time.time(), kind, text, json.dumps(data)),
    ).lastrowid
    db.close()
    return row


def reword(row, text):
    db = connect()
    db.execute("update steps set text = ? where id = ?", (text, row))
    db.close()


def steps(task_id):
    rows = _rows("select * from steps where task = ? order by id", task_id)
    return [{**row, "data": json.loads(row["data"])} for row in rows]


def held(task_id):
    """The step that says this task is waiting for room or paused, and why. None if it is neither."""
    last = _rows("select * from steps where task = ? order by id desc limit 1", task_id)[0]
    return last if last["kind"] in ("waiting for room", "paused") else None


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

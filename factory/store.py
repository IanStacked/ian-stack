"""The record: one row per task, and every step of it, in one SQLite file."""

import fcntl
import json
import os
import secrets
import sqlite3
import tempfile
import time
from math import inf
from pathlib import Path

HOME = Path(os.environ.get("FACTORY_HOME") or Path.home() / ".local/share/factory")

DEFAULTS = {  # the numbers in settings.json, for when it leaves one out
    "test_timeout_minutes": 30,  # not counting time spent paused
    "poll_seconds": 60,  # between looks at a pull request
    "after_merge_start_minutes": 10,  # after a merge with nothing started
    "after_merge_max_minutes": 120,  # after a merge before the task ends anyway
    "start_free_memory_pct": 25,  # start or resume a step with at least this much memory free
    "pause_free_memory_pct": 10,  # pause test runs below this
    "max_cpu_busy_pct": 90,  # start or resume a step below this
    "step_gap_seconds": 10,  # after a start or resume before the next one, so that its use has begun to show
}
RANGES = {  # the lowest and highest each can be
    "test_timeout_minutes": (1, inf),
    "poll_seconds": (1, inf),
    "after_merge_start_minutes": (0, inf),
    "after_merge_max_minutes": (1, inf),
    "start_free_memory_pct": (1, 99),
    "pause_free_memory_pct": (0, 98),
    "max_cpu_busy_pct": (1, 100),
    "step_gap_seconds": (0, inf),
}

SCHEMA = """
create table if not exists tasks (
  id text primary key,
  created real not null,
  state text not null,      -- queued, building, waiting, shipping, following, ready, checking, merged, closed
  repo text not null,       -- the checkout the request was made in
  request text not null,    -- the brief from the chat
  conversation text not null default '', -- snapshot of the home chat at `factory start`
  chat text not null,       -- the chat that asked; reviews, questions and news go there
  builder text not null,    -- provider:model
  reviewer text not null,
  builder_effort text not null default '',   -- if empty, the model's built-in one is used
  reviewer_effort text not null default '',
  base text not null,       -- the branch the pull request goes into
  tests text not null,      -- the test command, if given with the request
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
    their efforts under "builder_effort" and "reviewer_effort", and the numbers in DEFAULTS.

    What isn't set is left out.
    """
    file = HOME / "settings.json"
    return json.loads(file.read_text()) if file.exists() else {}


def fits(name, value):
    low, high = RANGES[name]
    return type(value) is int and low <= value <= high


def config():
    """Every number in DEFAULTS, as settings.json has it now.

    One that is missing or can't be used is its default. So are two that can't go together.
    """
    try:
        saved = settings()
    except ValueError:  # a slip while editing the file by hand must not stop the tasks
        saved = {}
    now = {name: saved[name] if name in saved and fits(name, saved[name]) else default for name, default in DEFAULTS.items()}
    if now["pause_free_memory_pct"] >= now["start_free_memory_pct"]:
        now.update({name: DEFAULTS[name] for name in ("pause_free_memory_pct", "start_free_memory_pct")})
    if now["after_merge_max_minutes"] < now["after_merge_start_minutes"]:
        now.update({name: DEFAULTS[name] for name in ("after_merge_max_minutes", "after_merge_start_minutes")})
    return now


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
    there = [column["name"] for column in db.execute("pragma table_info(tasks)")]
    for name in ("builder_effort", "reviewer_effort", "conversation", "review_thread", "review_worktree", "reviewed_commit", "decision"):
        if name not in there:  # a record from before this column existed
            try:
                db.execute(f"alter table tasks add column {name} text not null default ''")
            except sqlite3.OperationalError as error:
                if "duplicate column" not in str(error):  # another connection has just added it
                    raise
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
    """A closed task stays closed, because `factory cancel` can close one while a step of it is still at work."""
    db = connect()
    names = ", ".join("state = case state when 'closed' then state else ? end" if name == "state" else f"{name} = ?" for name in fields)
    db.execute(f"update tasks set {names} where id = ?", [*fields.values(), task_id])
    db.close()


def check_open(task_id):
    """Raise if the task was closed, so that nothing new starts on it."""
    if get(task_id)["state"] == "closed":
        raise RuntimeError(f"task {task_id} is closed")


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

"""The folder of past chats: one plain text file for each chat a person typed in.

What has been read so far is kept beside the folder, not in it, so a deleted chat is known to be
deleted: its file was written once and is gone.

The folder starts at the moment of its first filling. What was said before then is never added.
"""
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path

from .projects import project
from .readers import Message, Unreadable

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (source TEXT PRIMARY KEY, chat TEXT, state TEXT);
CREATE INDEX IF NOT EXISTS sources_chat ON sources (chat);
CREATE TABLE IF NOT EXISTS chats (chat TEXT PRIMARY KEY, file TEXT, name TEXT);
CREATE TABLE IF NOT EXISTS said (id INTEGER PRIMARY KEY, chat TEXT, who TEXT, project TEXT, time REAL,
                                 start INTEGER, stop INTEGER);
CREATE INDEX IF NOT EXISTS said_chat ON said (chat, id);
CREATE INDEX IF NOT EXISTS said_time ON said (time);
CREATE TABLE IF NOT EXISTS seen (chat TEXT PRIMARY KEY, upto INTEGER, time REAL);
CREATE TABLE IF NOT EXISTS openings (opening TEXT, chat TEXT, PRIMARY KEY (opening, chat)) WITHOUT ROWID;
"""
# Programs also type into chats, and a harness marks that as a person's typing. A person seldom
# opens a long message with the same words in three chats; a program does.
LONG, OPENING, SAME = 100, 60, 3
PROBLEMS = "0-NOT-UP-TO-DATE.txt"


class Chats:
    def __init__(self, data, readers, wait=None):
        """`wait` is for how many seconds another filling may hold this one up; after that, `ours` is False."""
        data = Path(data).expanduser()
        self.folder, self.readers, self.problems = data / "chats", readers, []
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.folder.chmod(0o700)
        self.lock = os.open(data / "read-so-far.lock", os.O_CREAT | os.O_RDWR, 0o600)
        self.ours = self._take_turn(wait)
        place = data / "read-so-far.db"
        os.close(os.open(place, os.O_CREAT, 0o600))
        self.db = sqlite3.connect(place)
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = NORMAL")
        self.db.executescript(SCHEMA)

    def _take_turn(self, wait):
        """One filling at a time; the next waits its turn."""
        end = None if wait is None else time.monotonic() + wait
        while True:
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | (fcntl.LOCK_NB if end else 0))
                return True
            except BlockingIOError:
                if time.monotonic() > end:
                    return False
                time.sleep(0.05)

    def close(self):
        self.db.close()
        os.close(self.lock)

    def _start(self):
        """When the first filling began, in seconds; 1, so everything counts, in a folder older than this rule."""
        start = self.db.execute("PRAGMA user_version").fetchone()[0]
        if not start:
            start = int(time.time())
            self.db.execute(f"PRAGMA user_version = {start}")
        return start

    def fill(self):
        """Add what was said since last time. Returns how many chats gained something."""
        self.start = self._start()
        states = {source: json.loads(state) for source, state in self.db.execute("SELECT source, state FROM sources")}
        gained = 0
        for reader in self.readers:
            grown = {}
            try:
                for source, chat in reader.grown(states, self.start):
                    grown.setdefault(chat, []).append(source)
            except Unreadable as e:
                self.problems.append(str(e))
            gained += self._take_in(reader, grown, states)
        self._say_problems()
        return gained

    def _take_in(self, reader, grown, states):
        gained, unwritten = 0, []
        for chat, sources in grown.items():
            known = self.db.execute("SELECT file, name FROM chats WHERE chat = ?", (chat,)).fetchone()
            if known and not (self.folder / known[0]).exists():
                self.db.execute("UPDATE sources SET state = '{}' WHERE chat = ?", (chat,))
                self.db.commit()
                continue                            # deleted: what is new in it is not read
            try:
                records, reached = self._read(reader, sources, states)
            except Unreadable as e:
                self.problems.append(str(e))
                continue
            typed = {_opening(r.text) for r in records if isinstance(r, Message) and r.who == "person"}
            self.db.executemany("INSERT OR IGNORE INTO openings VALUES (?, ?)", [(o, chat) for o in typed if o])
            if known:
                gained += self._add(chat, records, *known)
            elif typed:
                unwritten.append((chat, typed, reached))
                continue
            self._save(chat, reached)
        # Every opening is counted by now, so one filling sees which ones repeat.
        for chat, typed, reached in unwritten:
            if not all(self._programs(opening) for opening in typed):
                before = {s: {} for s, in self.db.execute("SELECT source FROM sources WHERE chat = ?", (chat,))}
                try:
                    records, reached = self._read(reader, {**before, **reached}, {})
                except Unreadable as e:
                    self.problems.append(str(e))
                    continue
                self._write(chat, records)
                gained += 1
            self._save(chat, reached)
        return gained

    def _read(self, reader, sources, states):
        records, reached = [], {}
        for source in sources:
            try:
                new, reached[source] = reader.read(source, states.get(source, {}))
                records += [_writable(r) for r in new if not 0 < r.time < self.start]
            except OSError:
                pass                                # the harness deleted it just now
            except Unreadable:
                raise
            except Exception as e:                  # one odd chat holds up no other
                raise Unreadable(f"{source} is not in a form known here ({type(e).__name__}: {e})") from e
        return sorted(records, key=lambda r: r.time), reached

    def _save(self, chat, reached):
        self.db.executemany("INSERT OR REPLACE INTO sources VALUES (?, ?, ?)",
                            [(source, chat, json.dumps(state)) for source, state in reached.items()])
        self.db.commit()

    def _programs(self, opening):
        return bool(opening) and self.db.execute("SELECT count(*) FROM openings WHERE opening = ?",
                                                 (opening,)).fetchone()[0] >= SAME

    def _write(self, chat, records):
        """Start a chat's file, with all that was said in it since the folder's start."""
        first = next(r for r in records if isinstance(r, Message))
        id = re.sub(r"[^\w-]", "-", chat)
        head = f"chat {chat}\nfolder {first.folder}\n"
        file = f"{time.strftime('%Y-%m-%d_%H%M', time.localtime(first.time))}_{chat.split(':')[-1][:8]}.txt"
        if (self.folder / file).exists() and not (self.folder / file).read_bytes().startswith(head.encode()):
            file = f"{file[:15]}_{id}.txt"
        text, said, name = self._text(records, None)
        with open(os.open(self.folder / file, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "wb") as f:
            f.write(_bytes(head))
            self._said(chat, said, f.tell())
            f.write(text)
        self.db.execute("INSERT INTO chats VALUES (?, ?, ?)", (chat, file, name))

    def _add(self, chat, records, file, name):
        text, said, name = self._text(records, name)
        if not text:
            return 0
        try:
            with open(os.open(self.folder / file, os.O_WRONLY | os.O_APPEND), "wb") as f:
                self._said(chat, said, f.seek(0, os.SEEK_END))
                f.write(text)
        except FileNotFoundError:
            return 0                                # deleted just now, and it stays so
        self.db.execute("UPDATE chats SET name = ? WHERE chat = ?", (name, chat))
        return 1

    def _text(self, records, name):
        """The records as they read in the file, where in it each message is, and the chat's latest name."""
        out, said = bytearray(), []
        for r in records:
            if isinstance(r, Message):
                what = "program" if r.who == "person" and self._programs(_opening(r.text)) else r.who
                what += f" ({r.model})" if r.model else ""
            else:
                what = r.what
                if what == "name":
                    if r.text in ("", name):
                        continue                    # the harness repeats the name all through a transcript
                    name = r.text
            when = f", {time.strftime('%Y-%m-%d %H:%M', time.localtime(r.time))}" if r.time else ""
            start = len(out)
            out += _bytes(f"\n=== {what}{when}\n{r.text.strip()}\n")
            if isinstance(r, Message) and not what.startswith("program"):
                said.append((r, start, len(out)))
        return bytes(out), said, name

    def _said(self, chat, said, base):
        """Note where the file has each message, for the check-in to copy it from."""
        self.db.executemany("INSERT INTO said (chat, who, project, time, start, stop) VALUES (?, ?, ?, ?, ?, ?)",
                            [(chat, r.who, project(r.folder) if r.who == "person" else None, r.time,
                              base + start, base + stop) for r, start, stop in said])

    def words(self, file, who, start, stop):
        """A message, from the file; None when the file is gone or no longer has it there."""
        try:
            with open(self.folder / file, "rb") as f:
                f.seek(start)
                block = f.read(stop - start)
        except FileNotFoundError:
            return None
        if not block.startswith(b"\n=== %b" % who.encode()):
            return None
        return block.split(b"\n", 2)[2].decode(errors="replace").strip()

    def _say_problems(self):
        """Keep a file in the folder for as long as something cannot be read."""
        self.problems = list(dict.fromkeys(self.problems))
        place = self.folder / PROBLEMS
        if self.problems:
            text = "Some chats are not reaching this folder:\n\n" + "\n".join(self.problems) + "\n"
            with open(os.open(place, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "wb") as f:
                f.write(_bytes(text))
        else:
            place.unlink(missing_ok=True)


def _opening(text):
    """A fingerprint of how a long message opens; None for a short one."""
    return hashlib.sha256(_bytes(text[:OPENING])).hexdigest()[:16] if len(text) > LONG else None


def _writable(r):
    """The record with a "?" for what cannot be stored: half an emoji, or a NUL in a folder's name."""
    r = r._replace(text=_bytes(r.text).decode())
    return r._replace(folder=_bytes(r.folder).decode().replace("\0", "?")) if isinstance(r, Message) else r


def _bytes(text):
    return text.encode(errors="replace")

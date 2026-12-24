"""The thin store: which chat said something or committed something, and where in its transcript.

It keeps pointers, not text. The word index can say which message holds a word, but what was
said is read back from the transcript, so deleting a transcript takes its text with it.
"""
import concurrent.futures
import os
import re
import sqlite3
import zlib
from pathlib import Path

from .readers import Command, Message

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, harness TEXT, offset INTEGER);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, uid TEXT UNIQUE, chat TEXT, time REAL, who TEXT, path TEXT, offset INTEGER,
  start INTEGER);
CREATE INDEX IF NOT EXISTS messages_chat ON messages (chat, time);
CREATE INDEX IF NOT EXISTS messages_start ON messages (start);
CREATE TABLE IF NOT EXISTS commands (
  uid TEXT PRIMARY KEY, chat TEXT, time REAL, folder TEXT, path TEXT, offset INTEGER, made TEXT, pull TEXT);
CREATE INDEX IF NOT EXISTS commands_time ON commands (time);
CREATE INDEX IF NOT EXISTS commands_pull ON commands (pull);
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5 (text, content='', tokenize='porter unicode61');
"""
COMMON = set("""a about after all an and any are as at be because been before but by can could did do does for
from had has have he her his how i if in instead into is it its me my not of on or our out over she should so
some than that the their them then there these they this to up us was we were what when where which who why
will with would you your""".split())
FOREVER = 9e12
# Tools also type into chats. Long messages that keep opening the same way are a tool's, not a person's.
TYPED = "m.who = 'person' AND (m.start IS NULL OR (SELECT count(*) FROM messages s WHERE s.start = m.start) < 3)"


def default_place():
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share"
    return Path(base) / "shared-memory" / "links.db"


class Store:
    def __init__(self, place, readers, until=None):
        place = Path(place)
        place.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        place.touch(mode=0o600)
        self.db = sqlite3.connect(place, timeout=120)
        self.db.executescript(SCHEMA)
        self.readers = {r.name: r for r in readers}
        self.until = until or FOREVER       # answer as if nothing said later exists

    # reading the transcripts

    def update(self, workers=4):
        """Take in what the transcripts gained since last time."""
        seen = dict(self.db.execute("SELECT path, offset FROM files"))
        jobs = []
        for reader in self.readers.values():
            for path in reader.files():
                try:
                    if os.path.getsize(path) > seen.get(path, 0):
                        jobs.append((reader, path, seen.get(path, 0)))
                except OSError:
                    pass
        if len(jobs) < 40:
            for job in jobs:
                self._save(*_read(job))
        else:
            with concurrent.futures.ProcessPoolExecutor(workers) as pool:
                for done in pool.map(_read, jobs, chunksize=8):
                    self._save(*done)
        self.db.commit()

    def _save(self, harness, path, offset, records):
        run = self.db.execute
        for r in records:
            if isinstance(r, Message):
                start = zlib.crc32(r.text[:60].encode()) if r.who == "person" and len(r.text) > 200 else None
                row = run("INSERT OR IGNORE INTO messages (uid, chat, time, who, path, offset, start) "
                          "VALUES (?,?,?,?,?,?,?)", (r.uid, r.chat, r.time, r.who, path, r.offset, start))
                if row.rowcount:
                    run("INSERT INTO words (rowid, text) VALUES (?, ?)", (row.lastrowid, r.text))
            elif isinstance(r, Command):
                run("INSERT OR IGNORE INTO commands (uid, chat, time, folder, path, offset) VALUES (?,?,?,?,?,?)",
                    (r.uid, r.chat, r.time, r.folder, path, r.offset))
            else:
                run("UPDATE commands SET made = coalesce(?, made), pull = coalesce(?, pull) WHERE uid = ?",
                    (r.commit, r.pull, r.uid))
        run("INSERT OR REPLACE INTO files VALUES (?, ?, ?)", (path, harness, offset))

    def _reader(self, path):
        return self.readers[self.db.execute("SELECT harness FROM files WHERE path = ?", (path,)).fetchone()[0]]

    # which chat made a commit

    def makers(self, commit, time, subject):
        """[(chat, how it is known)]: by the id git printed, else by the message and the time."""
        near = self.db.execute("SELECT chat, path, offset, made FROM commands WHERE time BETWEEN ? AND ? AND time < ?",
                               (time - 900, time + 30, self.until)).fetchall()
        exact = {chat for chat, _, _, made in near if made and commit.startswith(made)}
        if exact:
            return [(c, "git printed this commit in the chat") for c in sorted(exact)]
        matched = set()
        for chat, path, offset, _ in near:
            try:
                if subject[:45] in self._reader(path).command(path, offset):
                    matched.add(chat)
            except (OSError, ValueError, KeyError):
                pass
        return [(c, "same message, same time") for c in sorted(matched)]

    def pull_makers(self, address):
        rows = self.db.execute("SELECT DISTINCT chat FROM commands WHERE pull = ? AND time < ?", (address, self.until))
        return [(c, "the chat opened this pull request") for c, in rows]

    # what was said

    def search(self, words, repo="", since=0, until=FOREVER, limit=5):
        """The exchanges that fit the words best: [(person's message id, agent's message id before it)].

        "Go with A" holds none of the words of the question it answers. So a match on what an
        agent said brings the person's next reply, and a match on what a person said brings
        what they were replying to.
        """
        terms = [t for t in re.findall(r"\w+", words.lower()) if t not in COMMON and len(t) > 1]
        if not terms:
            return []
        query = " OR ".join(f'"{t}"' for t in dict.fromkeys(terms))
        rows = self.db.execute(
            "SELECT m.id, m.chat, m.time, m.who, -bm25(words) FROM words JOIN messages m ON m.id = words.rowid "
            "WHERE words MATCH ? AND m.time >= ? AND m.time < ? ORDER BY bm25(words) LIMIT 600",
            (query, since, min(until, self.until))).fetchall()
        named = self._named(repo)
        best, talks = {}, {}
        for id, chat, time, who, score in rows:
            if chat not in talks:
                talks[chat] = self.db.execute(f"SELECT 1 FROM messages m WHERE m.chat = ? AND {TYPED} LIMIT 1",
                                              (chat,)).fetchone()
            # Things get decided in chats a person typed in, and what was said within the hour
            # of the repo's name is likely about the repo. Both count for more.
            near = any(abs(time - t) < 3600 for t in named.get(chat, ()))
            score *= (1.6 if talks[chat] else 1) * (1.2 if who == "person" else 1) * (1.6 if near else 1)
            if who == "person":
                turn = id, self._one("chat = ? AND who = 'agent' AND time < ? ORDER BY time DESC", chat, time)
            else:
                turn = self._one("chat = ? AND who = 'person' AND time >= ? AND time < ? ORDER BY time",
                                 chat, time, self.until), id
            place = turn[0] or turn                     # one entry for each thing a person said
            if score > best.get(place, (0,))[0]:
                best[place] = score, turn
        return [turn for _, turn in sorted(best.values(), key=lambda b: -b[0])[:limit]]

    def _named(self, repo):
        """When each chat said the repo's name: {chat: [times]}"""
        named = {}
        if re.search(r"\w", repo):
            for chat, time in self.db.execute("SELECT m.chat, m.time FROM words JOIN messages m ON m.id = words.rowid "
                                              "WHERE words MATCH ?", (f'"{repo}"',)):
                named.setdefault(chat, []).append(time)
        return named

    def _one(self, where, *values):
        row = self.db.execute(f"SELECT id FROM messages WHERE {where} LIMIT 1", values).fetchone()
        return row[0] if row else None

    def message(self, id):
        """(chat, time, who, text)"""
        row = self.db.execute("SELECT chat, time, who, path, offset FROM messages WHERE id = ? AND time < ?",
                              (id, self.until)).fetchone()
        if not row:
            return None
        chat, time, who, path, offset = row
        try:
            return chat, time, who, self._reader(path).text(path, offset)
        except (OSError, ValueError, KeyError):
            return chat, time, who, "(this transcript is gone)"

    def around(self, id, before=3, after=4):
        """The ids of the messages either side of one, in order."""
        chat, time = self.db.execute("SELECT chat, time FROM messages WHERE id = ?", (id,)).fetchone()
        earlier = self.db.execute("SELECT id FROM messages WHERE chat = ? AND time < ? ORDER BY time DESC LIMIT ?",
                                  (chat, time, before)).fetchall()[::-1]
        later = self.db.execute("SELECT id FROM messages WHERE chat = ? AND time >= ? AND time < ? ORDER BY time "
                                "LIMIT ?", (chat, time, self.until, after + 1)).fetchall()
        return [i for i, in earlier + later]

    def opening(self, chat):
        return self._one("chat = ? AND who = 'person' ORDER BY time", chat)


def _read(job):
    reader, path, offset = job
    try:
        records, offset = reader.read(path, offset)
    except OSError:
        records = []
    return reader.name, path, offset, records

"""The check-in: what the person said in their other chats on a project since their last message in this one, or
in the last 24 hours when this one has no mark yet.

It is the person's own words, copied from the chat files. Each chat has its own mark for how far it has been
told, so nothing comes twice and what reaches the files late still comes.
"""
import contextlib
import os
import signal
import subprocess
import tempfile
import time

from .projects import project

# Claude Code takes 10,000 characters a message and Codex about 2,500 tokens, some 10,000 bytes.
# The person's words get the room first; the agent's messages before them share what is left.
ROOM = 9500
ADD_ON, ADD_ONS, SECONDS = 1500, 4000, 2
DAY = 86400

HEADING = ("What the person said in their other chats on this project since their last message in this one. "
           "Their exact words, newest first.\n")
FIRST_HEADING = ("What the person said in their other chats on this project in the last 24 hours. "
                 "Their exact words, newest first.\n")


def check_in(chats, chat, folder, add_ons):
    """The text for `chat`, or "" when there is nothing new. Moves the chat's mark."""
    db, now = chats.db, time.time()
    reached = db.execute("SELECT coalesce(max(id), 0) FROM said").fetchone()[0]
    mark = db.execute("SELECT upto, time FROM seen WHERE chat = ?", (chat,)).fetchone()
    upto, since = mark or (0, now - DAY)
    # With a mark, what reached the files late still comes, however long ago it was said.
    heading, oldest = (HEADING, 0) if mark else (FIRST_HEADING, since)
    extra = _add_ons(add_ons, chat, folder, since)
    # A forked chat holds a copy of the messages before the fork, at the same times; the first one counts.
    news = db.execute("""SELECT id, chat, time, start, stop, file, name FROM said s JOIN chats USING (chat)
        WHERE who = 'person' AND project = ? AND chat != ? AND id > ? AND id <= ? AND time > ? AND NOT EXISTS
            (SELECT 1 FROM said e WHERE e.time = s.time AND e.who = 'person' AND e.id < s.id AND e.chat != s.chat)
        ORDER BY time DESC, id DESC""", (project(folder), chat, upto, reached, oldest)).fetchall()
    text = _news(chats, heading, news, ROOM - _size(extra)) + extra
    with db:
        db.execute("INSERT OR REPLACE INTO seen VALUES (?, ?, ?)", (chat, reached, now))
    return text


def _news(chats, heading, news, room):
    said = []                                       # newest first
    for id, chat, at, start, stop, file, name in news:
        words = chats.words(file, "person", start, stop)
        if words is not None:                       # else the person deleted or changed the file
            said.append((id, chat, at, file, name, words))
    if not said:
        return ""
    room -= _size(heading)
    sizes = [_size(_block(chats, message, message[-1])) for message in said]
    fit = len(said)
    if sum(sizes) > room:                           # then the line about the older ones needs room too
        fit, used = 0, 0
        while used + sizes[fit] + _size(_left(chats, said[fit + 1:])) <= room:
            used += sizes[fit]
            fit += 1
    shown = said[:fit or 1]
    words = [message[-1] for message in shown]
    left = _left(chats, said[len(shown):])
    if not fit:                                     # the newest is too big even alone: as much of it as fits
        whole, mark = words[0], " [cut: {:,} more characters, in the file]"
        spare = room - _size(_block(chats, shown[0], mark.format(len(whole))) + left)
        kept = len(whole.encode(errors="replace")[:max(spare, 0)].decode(errors="ignore"))
        words[0] = whole[:kept] + mark.format(len(whole) - kept)
    spare = room - sum(_size(_block(chats, m, w)) for m, w in zip(shown, words)) - _size(left)
    before = [_before(chats, message) for message in shown]
    endings = [""] * len(shown)
    # Shortest first, so what a short one does not need goes to the longer ones.
    order = sorted((i for i, text in enumerate(before) if text), key=lambda i: _size(before[i]))
    for done, i in enumerate(order):
        endings[i] = _ending(before[i], spare // (len(order) - done))
        spare -= _size(endings[i])
    return heading + "".join(_block(chats, m, w, e) for m, w, e in zip(shown, words, endings)) + left


def _block(chats, message, words, ending=""):
    _, _, at, file, name, _ = message
    return (f"\n=== {name or 'A chat with no name yet'}, {when(at)}\n{ending}"
            f"The person said: {words}\nThe whole chat is in {chats.folder / file}\n")


def _before(chats, message):
    """The agent's message right before the person's, if there is one."""
    id, chat, _, file, _, _ = message
    row = chats.db.execute("SELECT who, start, stop FROM said WHERE chat = ? AND id < ? ORDER BY id DESC",
                           (chat, id)).fetchone()
    return row and row[0] == "agent" and chats.words(file, *row)


def _ending(text, room):
    """The line with the agent's message, keeping its end when it is longer than `room`."""
    line = "The agent's message before it ended: {}\n"
    room -= _size(line.format(""))
    if _size(text) <= room:
        return line.format(text)
    room -= _size("[cut] ")
    kept = len(text.encode(errors="replace")[-room:].decode(errors="ignore")) if room > 0 else 0
    return line.format("[cut] " + text[-kept:]) if kept else ""


def _left(chats, older):
    """The line that says what did not fit."""
    if not older:
        return ""
    files = list(dict.fromkeys(message[3] for message in older))
    more = f" and {len(files) - 5} more" if len(files) > 5 else ""
    return (f"\n[no room for {len(older)} older, said from {when(older[-1][2])} to {when(older[0][2])}. "
            f"They are in {chats.folder}: {', '.join(files[:5])}{more}]\n")


def programs(place):
    """The person's add-ons: what in that folder can be run."""
    try:
        return sorted(p for p in place.iterdir() if p.is_file() and os.access(p, os.X_OK) and p.name[0] != ".")
    except OSError:
        return []


def _add_ons(place, chat, folder, since):
    """What each program in the person's add-ons folder prints, under its name. All run at once, for 2 seconds."""
    about = {"SHARED_MEMORY_CHAT": chat, "SHARED_MEMORY_FOLDER": folder, "SHARED_MEMORY_SINCE": str(int(since))}
    running, out = [], ""
    for program in programs(place):
        printed = tempfile.TemporaryFile()
        try:
            # Not started in the project's folder, where what lies around could change what it does.
            run = subprocess.Popen([program], stdin=subprocess.DEVNULL, stdout=printed, stderr=subprocess.DEVNULL,
                                   cwd=place, env={**os.environ, **about}, start_new_session=True)
        except OSError:
            run = None
        running.append((program.name, run, printed))
    end = time.monotonic() + SECONDS
    for name, run, printed in running:
        note = "[could not be started]"
        if run:
            try:
                code = run.wait(max(0, end - time.monotonic()))
                note = f"[failed with exit code {code}]" if code else ""
            except subprocess.TimeoutExpired:
                note = f"[stopped after {SECONDS} seconds]"
            with contextlib.suppress(ProcessLookupError):
                os.killpg(run.pid, signal.SIGKILL)  # and whatever it started
        printed.seek(0)
        text = printed.read(1_000_000).decode(errors="replace").strip()
        if len(text) > ADD_ON:
            text = f"{text[:ADD_ON]} [cut: {len(text) - ADD_ON:,} more characters]"
        text = "\n".join(t for t in (text, note) if t)
        if text:
            block = f"\n=== Add-on: {name}\n{text}\n"
            out += block if _size(out + block) <= ADD_ONS else f"\n=== Add-on: {name}\n[no room]\n"
    return out


def when(at):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def _size(text):
    return len(text.encode(errors="replace"))

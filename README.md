# shared-memory

Working name. Past agent chats are kept as plain text files on this computer, one file per chat, named by the date it started. Each message shows who wrote it and when, word for word, and which model wrote it where that is known. Commits and pull requests a chat made are noted where they happened. Command output is left out.

It reads Claude Code's transcripts and T3 Code's store, whichever model T3 ran. Everything stays local. It needs Python 3.11 or newer, on Linux or a Mac, and nothing else.

## Use

From this checkout with `python3 -m shared_memory`, or anywhere after `uv tool install .` as `shared-memory`:

```
shared-memory fill
```

It adds what was said since the last time to `~/.local/share/shared-memory/chats`. The first run reads every transcript, two to four minutes for 30,000 of them. A later run reads only what is new and takes a second or two, so the computer's own scheduler can run it every minute, as this line in `crontab -e` does. Removing the line stops it.

```
* * * * * /path/to/shared-memory fill >/dev/null
```

It runs apart from the chats, so it cannot hold up a message.

- `--data FOLDER`, or `SHARED_MEMORY_DATA`, keeps the files somewhere else: in `chats` inside that folder.
- `--chats FOLDER` reads Claude Code transcripts from that folder and not from the usual places, `~/.claude*/projects`. It can be repeated, and a folder that does not exist yet is read once it does.
- `--t3 FILE` is T3 Code's store, when it is not `~/.t3/userdata/statev2.sqlite`.

## Deleting and leaving out

Deleting a chat's file, or all of them, is enough: a chat whose file is gone is not written again. Moving or renaming a file counts as deleting it. A chat stays when the agent tool deletes its own copy.

`~/.config/shared-memory/leave-out` lists profiles that are never read, one folder a line, such as `~/.claude-work`. A T3 Code chat that ran on such a profile is left out too, and so, while anything is listed, is one that ran on a profile since removed from T3 Code. What was kept before a profile was listed stays until it is deleted.

Files and folder are readable only by their owner. A chat holds whatever was typed in it, passwords included.

## A file

```
chat 5cf24415-0085-4a33-950e-3805d39ca1b4
folder /home/pat/code/bakery

=== person, 2026-12-24 13:36
add rye to the menu

=== agent (model-name), 2026-12-24 13:37
Added.

=== commit abc1234, 2026-12-24 13:37
Add rye

=== name, 2026-12-24 13:38
Rye on the menu
```

`program` marks a message a program sent. `name` is what the chat is called from there on. A commit made with `git commit -q` prints no id, so it is noted by its message, and by its id if the command showed that afterwards.

Only chats a person typed in are kept. Agent tools mark what a program types as a person's, so a message of over 100 characters that opens with the same 60 in three chats or more counts as a program's. A program's message that is short, or worded anew each time, still counts as a person's, and the first two chats of a new kind are kept.

If something cannot be read, such as T3 Code's store after an update changed it, `0-NOT-UP-TO-DATE.txt` in the folder says so for as long as that lasts, and the command fails.

## How it works

- `readers/` has one reader per place chats are kept. `readers/__init__.py` says what a reader provides.
- `readers/commits.py` works out what a commit or pull request command made.
- `chats.py` writes the folder. Beside it, `read-so-far.db` holds how far each chat was read, which chats have a file, and fingerprints of long openings. Deleting it starts over: chats that were deleted come back.

## Test

```
uv run --no-project --with pytest python -m pytest -q
```

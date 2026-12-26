# shared-memory

Agent chats are kept as plain text files on this computer, one file per chat, named by the date it started. Each message shows who wrote it and when, word for word, and which model wrote it where that is known. Commits and pull requests a chat made are noted where they happened. Command output is left out.

Works with any model and in any repo. Our own checks run on our side, and anything a repo or GitHub adds is extra.

It reads Claude Code's transcripts and T3 Code's store, whichever model T3 ran. Everything stays local. It needs Python 3.11 or newer, on Linux or a Mac, and nothing else. On Windows it runs inside WSL (Windows Subsystem for Linux).

## Use

From this checkout with `python3 -m shared_memory`, or anywhere after `uv tool install .` as `shared-memory`:

```
shared-memory fill
```

It adds what was said since the last time to `~/.local/share/shared-memory/chats`. The first run is the start: what was said before it is never added, and a chat that was already going is kept from there on. A run reads only what is new and takes a second or two, so the computer's own scheduler can run it every minute, as this line in `crontab -e` does. Removing the line stops it.

```
* * * * * /path/to/shared-memory fill >/dev/null
```

It runs apart from the chats, so it cannot hold up a message.

- `--data FOLDER`, or `SHARED_MEMORY_DATA`, keeps the files somewhere else: in `chats` inside that folder.
- `--chats FOLDER` reads Claude Code transcripts from that folder and not from the usual places, `~/.claude*/projects`. It can be repeated, and a folder that does not exist yet is read once it does.
- `--t3 FILE` is T3 Code's store, when it is not `~/.t3/userdata/statev2.sqlite`.

## The check-in

`shared-memory check-in` prints what the person said in their other chats on a project since their last message in this one, or in the last 24 hours on a chat's first: each message word for word, newest first, with the chat's name, the time, the agent message before it, and the file that holds the whole chat. No model writes any of it. What is cut, and what there was no room for, is marked. When nothing was said it prints nothing.

An agent tool runs it each time a message is sent and gives the chat what it prints. Claude Code, Codex and Antigravity (Gemini) each do this with a hook that runs a command, in the terminal and in T3 Code, and the command is the same for all three:

```
/path/to/shared-memory check-in || exit 1
```

- **Claude Code**: under `hooks` in a settings file, or in a file or text passed with `--settings`.
  `"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "...", "timeout": 15}]}]`
- **Codex**: `hooks.json` in `~/.codex`, in the same form, or `-c 'hooks.UserPromptSubmit=[{hooks=[{type="command",command="...",timeout=15}]}]'` at launch. Codex runs a hook once it is trusted, which `/hooks` in Codex does.
- **Antigravity**: `~/.gemini/config/hooks.json`, or `.agents/hooks.json` in a project.
  `{"check-in": {"PreInvocation": [{"type": "command", "command": "...", "timeout": 15}]}}`

Any other tool can run `shared-memory check-in --chat ID --folder FOLDER`, which prints plain text.

- A project is a repo: its worktrees and clones count as one, by what `origin` is called. Outside git it is the folder.
- Each chat has its own mark for how far it has been told, so nothing comes twice. In T3 Code the mark belongs to the thread and stays when the thread changes model. A chat's first check-in has no mark to go by: it prints what was said in the last 24 hours, under a heading that says so, and sets the mark. That goes for a brand-new chat and for one that was already going when the check-in was connected. A message an agent sent gets nothing and does not move it.
- It first adds what is new to the chat files, as `shared-memory fill` does.
- All of it stays under 9,500 bytes. When not everything fits, the agents' messages are shortened first, keeping their ends, then the person's oldest are left out and listed with their files. One of theirs is cut only if it cannot fit alone. Claude Code takes 10,000 characters and Codex some 10,000 bytes.

### Add-ons

Each program in `~/.config/shared-memory/add-ons` adds what it prints, under its file's name. A script in any language works, once it is executable. It is given `SHARED_MEMORY_FOLDER`, `SHARED_MEMORY_CHAT` and `SHARED_MEMORY_SINCE`, the time of the chat's last check-in in seconds, or of 24 hours ago on its first. All run at once and are stopped after 2 seconds. One that prints nothing is not shown. Nothing is ever run from the project's own folder.

`add-ons/what-changed` in this repo prints the commits made since that time. It is off until it is copied there.

## The page

`shared-memory page` shows the saved chats in a browser, at `http://127.0.0.1:3792`, until it is stopped: filtered by project, searched by any words in them, and each one whole. It also shows which chats checked in last, what is left out, which add-ons are on, and a warning when the chats are not up to date. It only reads.

- `--port`, or `SHARED_MEMORY_PORT`, is another port.
- `--pages FOLDER`, or `SHARED_MEMORY_PAGES`, also shows each `.md` file in that folder, as plain text.

Only this computer can reach it, and it asks for no password. Its links are relative, so a proxy can serve it under a path such as `/context/`: the proxy takes that path off, and has to do the asking who may see it.

## Deleting and leaving out

Deleting a chat's file, or all of them, is enough: a chat whose file is gone is not written again. Moving or renaming a file counts as deleting it. A chat stays when the agent tool deletes its own copy.

`~/.config/shared-memory/leave-out` lists profiles that are never read, one folder a line, such as `~/.claude-work`. The check-in tells chats on them nothing. A T3 Code chat that ran on such a profile is left out too, and so, while anything is listed, is one that ran on a profile since removed from T3 Code. What was kept before a profile was listed stays until it is deleted.

A line can also name one T3 Code setup by its id, such as `t3:codex`, which leaves out that setup and not others that share its sign-in. The ids are the names under `providerInstances` in `~/.t3/userdata/settings.json`. Once a chat has run on such a setup, nothing more is added from it.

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
- `check_in.py` puts the check-in's text together. `hooks.py` is the part that knows the agent tools, and `projects.py` works out which project a folder belongs to.
- `page.py` is the page.
- `chats.py` writes the folder. Beside it, `read-so-far.db` holds when the first run was, how far each chat was read, which chats have a file, where in it each message is, how far each chat has been told, and fingerprints of long openings. Deleting it makes the next run a first run: the files stay, nothing said before that run is added, and a chat that goes on, even one whose file was deleted, gets a new file from there on.

## Test

GitHub runs these on every pull request, and again on `main` after each merge.

```
uv run --no-project --with pytest python -m pytest -q
```

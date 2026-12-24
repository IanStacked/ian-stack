# shared-memory

Working name. A new agent chat can look up what past chats said, which chat made a change, and what became of that change.

It reads the chats on this machine and a repo's git history, and keeps a small store of links between them. Everything stays local. It needs Python 3.11 or newer and git, and nothing else.

## Use

Run it inside a repo, from this checkout with `python3 -m shared_memory`, or anywhere after `uv tool install .` as `shared-memory`:

```
shared-memory look src/menu.py:12          # why is this line here?
shared-memory look "did we drop sourdough" # what was decided?
shared-memory look "#7"                    # a pull request; also a commit or a path
shared-memory look chat:1234               # read around a message another look showed
```

The first run reads every transcript: about a minute for 50 GB of them. Later runs read only what is new and take under a second.

`--chats FOLDER` reads transcripts from somewhere other than the usual places, `--repo` asks about another repo, and `--until "YYYY-MM-DD HH:MM"` leaves out everything said from then on.

## How it works

- `readers/` has one reader per harness, and only Claude Code's exists. `readers/__init__.py` says what a reader provides.
- `store.py` is the store of links: which chat said something or ran a commit, and where in its transcript. It also holds a word index. It holds no readable text: what was said is read back from the transcript.
- `history.py` asks git where a line came from, which branch commits a squash merge holds, and whether a change was reverted, edited or still stands. That is worked out on each look, so it is never out of date.
- `look.py` puts the two together.

A commit is tied to a chat by the commit id git printed in that chat, or else by its message and time. A squash merge is tied through its branch commits, or through the chat that opened its pull request. A decision that never reached a commit has no such tie, so it is found by words, and the output says which kind of tie it is showing.

The store is `~/.local/share/shared-memory/links.db`. Delete it to start over.

## Test

```
uv run --no-project --with pytest python -m pytest -q
```

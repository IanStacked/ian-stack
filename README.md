# Ian Stack

How Ian works with AI agents, and the one place to start from. Point an agent here to understand the whole stack, or to set it up on a new computer.

## The pieces

Each tool is its own repo and works without the others. This repo holds what connects them.

| Piece | Repo | What it does |
| --- | --- | --- |
| **Context layer** | [shared-memory](https://github.com/IanStacked/shared-memory) | Saves every chat as plain text, and tells each chat what Ian said in his other chats on the same project |
| **Factory** | [factory](https://github.com/IanStacked/factory) | Takes an approved request to a pull request that's ready to merge: one agent builds, a fresh one reviews |
| **Data page** | [agent-data](https://github.com/IanStacked/agent-data) | Shows what a merged change costs and how long it takes |
| **Backups** | [backups](https://github.com/IanStacked/backups) | Saves the chats and records every night, and restores them |
| **Ian Stack** | this one | Ian's pages, the connections, and one command that installs everything |

[T3 Code](https://t3.codes) is the app Ian talks to agents in. It isn't his. It runs Claude, ChatGPT and Gemini the same way, and the Factory runs its agents through it.

## How it fits together

1. Ian opens a chat in T3 Code with one of the **Fresh** setups: Claude, ChatGPT or Gemini.
2. The chat starts with Ian's pages. With each message, the context layer adds what he said in his other chats on that project.
3. When Ian approves a piece of work, the chat hands it to the Factory. The Factory's builder and reviewer get his first two pages too.
4. The Factory opens a pull request and tells the chat when it's ready or stuck. Ian decides on the merge.
5. The data page reads the Factory's record, and backups copies it all every night.

## What's in this repo

- `pages/` is what agents are told, in Ian's words: how he works, patterns agents fall into, and what a message to him looks like. **Changing these waits for Ian.**
- `connect/` is how each tool is plugged in:
  - `t3-setups.json`: the Fresh setups in T3 Code
  - `claude.json`: Claude's settings, with the check-in
  - `codex`: starts ChatGPT with the pages and the check-in
  - `factory.service`: keeps the Factory running
  - `backups.toml`: what a new computer backs up
- `install` puts all of it in place. Gemini's part is written by it directly.

Edit here, then run `./install`. The copies it makes in `~/.config/t3-setups` are overwritten each time.

## Set up a new computer

It needs Linux with systemd. An agent can do all of this except the sign-ins.

1. Install git, rsync, cron, Python 3.12 or newer, [the GitHub command line](https://cli.github.com), [uv](https://docs.astral.sh/uv/), [Claude Code](https://code.claude.com/docs) and [Codex](https://github.com/openai/codex). Gemini is optional, and T3 Code can install it.
2. Install T3 Code and keep it running:
   ```
   curl -fsSL https://t3.codes/install.sh | sh
   t3 up
   ```
3. Ian signs in: `gh auth login`, `claude`, and `codex login`. For the second Claude account: `CLAUDE_CONFIG_DIR=~/.claude-b claude`.
4. Get this repo and run it:
   ```
   gh repo clone IanStacked/ian-stack ~/dev/github.com/IanStacked/ian-stack
   ~/dev/github.com/IanStacked/ian-stack/install
   ```
5. Run `loginctl enable-linger`, so everything keeps running when nobody is signed in.
6. Open T3 Code, start a chat with **Fresh - Claude 1**, and ask it how Ian works. It should know.

`./install` ends with a list of checks, and `./install --check` shows it again. "The last backup is good" says NOT YET until the first night, or until `~/dev/github.com/IanStacked/backups/backups.py run`.

To bring the old chats back too, copy the newest dated folder from a backup drive before step 4: `saved-chats` goes to `~/fresh/data`, and `factory` holds the Factory's record, which goes in `~/.local/share/factory`. For T3 Code's own chats, stop T3 Code, then put what is in `t3-code` in `~/.t3/userdata`.

## What this doesn't bring back

- **Sign-ins, keys and passwords.** None are in any of these repos.
- **Ian's apps and websites.** Each has its own repo. Hosting them, renewing their keys, watching for errors and phone alerts are still done by everythingdev, the system before this one.
- **The second backup drive.** Add it to `~/.config/backups/list.toml`.

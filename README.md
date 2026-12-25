# Ian Stack

How Ian works with AI agents, and the one place to start from. Point an agent here to understand the whole stack, or to set it up on a new computer.

## Principles

What makes something fit in this stack. How Ian works with agents is separate, in [`pages/`](pages).

1. **One job each.** Every piece is its own repo and works without the others.
2. **Easy to make yours.** Each piece has one obvious place to add your own: a page, a number, a wake-up.
3. **Any model, any repo.** Nothing gets special handling for one of them.
4. **One chat is home for a task.** It sees the work through to the end, together with the Factory.
5. **An open chat means something.** What's finished gets out of the way.

## The pieces

Each tool is its own repo and works without the others. This repo holds what connects them.

| Piece | Repo | What it does |
| --- | --- | --- |
| **Context layer** | [shared-memory](https://github.com/IanStacked/shared-memory) | Saves Ian's chats as plain text, and tells each chat what Ian said in his other chats on the same project |
| **Intake** | [intake](https://github.com/IanStacked/intake) | Opens a chat when something breaks, and sends one line to the phone |
| **Factory** | [factory](https://github.com/IanStacked/factory) | Takes an approved request to a pull request that's ready to merge: one agent builds, a fresh one reviews |
| **Data page** | [agent-data](https://github.com/IanStacked/agent-data) | Shows what a merged change costs and how long it takes |
| **Backups** | [backups](https://github.com/IanStacked/backups) | Saves the chats and records every night, and restores them |
| **Ian Stack** | this one | Ian's pages, the connections, the hub, and one command that installs everything |

[T3 Code](https://t3.codes) is the app Ian talks to agents in. It isn't his. It runs Claude, ChatGPT and Gemini the same way, and the Factory runs its agents through it.

## How it fits together

1. Ian opens a chat in T3 Code with one of the **Ian Stack** setups: Claude, ChatGPT or Gemini.
2. The chat starts with Ian's pages. With each message, the context layer adds what he said in his other chats on that project.
3. When Ian approves a piece of work, the chat hands it to the Factory. The Factory's builder and reviewer get his first two pages too.
4. The Factory opens a pull request. It tells the chat when it's stuck, when the work is ready, and how the merge went. Ian decides on the merge.
5. When a site goes down, an app reports an error or a backup fails, Intake opens a chat in that project. That chat finds the cause, and a fix goes the same way as any other work.
6. The data page reads the Factory's record, and backups copies it all every night.

**Naked** setups are the plain models, for testing how they behave on their own. Their chats get none of the above, and what is typed in them isn't saved or passed on to other chats. They are still in T3 Code's own history and its backup. The Factory runs its agents on them and adds what each one needs.

## The hub

One private website with a tab for each page:

- **Factory**: Agent Trace, which shows what each task went through, and the Factory's settings.
- **Data**: what merged changes cost and how long they take.
- **Context**: the saved chats, the check-in's status, and Ian's pages.

On this computer it is at `http://127.0.0.1:3793`. On Ian's other devices it is at `https://stack.ianrodgers.dev`, once everythingdev's private-names proxy, which only Ian's Tailscale network can reach, has the name `stack` for port 3793. The hub has no password of its own, so nothing else should be pointed at it.

`hub.py` is all of it. It fetches each page from the tool that makes it and adds the tabs, so every page still works on its own: the Factory on port 3790, Data on 3791 and Context on 3792.

## What's in this repo

- `pages/` is Ian's own half of the context layer: what agents are told, in his words: how he works, patterns agents fall into, and what a message to him looks like. **Changing these waits for Ian.**
- `connect/` is how each tool is plugged in:
  - `t3-setups.json`: the Ian Stack setups in T3 Code.
  - `claude.json`: Claude's settings, with the check-in
  - `codex`: starts ChatGPT with the pages and the check-in
  - `add-ons/`: what the check-in adds to each message. `chat-title` shows a chat its own title, so it keeps the `[you]`, `[working]` or `[settle]` tag right
  - `leave-out`: keeps the Naked setups out of the saved chats
  - `factory.service`: keeps the Factory running
  - `shared-memory-page.service` and `ian-stack-hub.service`: keep the context page and the hub running
  - `wakes/`: what Intake looks at: Ian's live projects, the errors his apps report, and the backups
  - `intake.toml`: the setup Intake's chats use
  - `backups.toml`: what a new computer backs up
  - `factory-settings.json`: the models the Factory's builder and reviewer start with on a new computer
- `hub.py` is [the hub](#the-hub). Its tests: `python3 -m unittest discover tests`
- `install` puts all of it in place. Gemini's part is written by it directly.

Edit here, then run `./install`. It also reinstalls `shared-memory` and `factory` from their folders next to this one, so after pulling new code there, run it again. The copies it makes in `~/.config/t3-setups`, and `~/.config/shared-memory/leave-out`, are overwritten each time. Three things it leaves alone: a running Factory, which needs `systemctl --user restart factory` to pick up new code or a changed `factory.service`, and a backup list or Factory settings (`~/.local/share/factory/settings.json`) that are already there.

## Set up a new computer

It needs Linux with systemd. An agent can do all of this except the sign-ins and choosing how other devices reach T3 Code.

1. Install git, rsync, cron, Python 3.12 or newer, [the GitHub command line](https://cli.github.com), [uv](https://docs.astral.sh/uv/), [Claude Code](https://code.claude.com/docs) and [Codex](https://github.com/openai/codex). Gemini is optional, and T3 Code can install it.
2. Install T3 Code and keep it running:
   ```
   curl -fsSL https://t3.codes/install.sh | sh
   export PATH="$HOME/.local/bin:$PATH"
   t3 up
   ```
   `t3 up` asks how other devices may reach it. Ian picks. Keep `~/.local/bin` on the PATH for good, in `~/.profile`.
3. Ian signs in: `gh auth login`, `claude`, and `codex login`. For the second Claude account: `CLAUDE_CONFIG_DIR=~/.claude-b claude`. Gemini signs in inside T3 Code. Then tell git who he is: `git config --global user.name` and `user.email`.
4. Get this repo and run it:
   ```
   gh repo clone IanStacked/ian-stack ~/dev/github.com/IanStacked/ian-stack
   ~/dev/github.com/IanStacked/ian-stack/install
   ```
5. Run `loginctl enable-linger`, so everything keeps running when nobody is signed in.
6. Open T3 Code, start a chat with Claude under **IS** (Ian Stack; the blue badge is the second account), and ask it how Ian works. It should know.

`./install` ends with a list of checks, and `./install --check` shows it again. "The last backup is good" says NOT YET until the first night, or until `~/dev/github.com/IanStacked/backups/backups.py run`.

To bring the old chats back too, copy the newest dated folder from a backup drive before step 4: `saved-chats` goes to `~/ian-stack/data`, and `factory` holds the Factory's record, which goes in `~/.local/share/factory`. For T3 Code's own chats, stop T3 Code (`systemctl --user list-units` shows its name), then put what is in `t3-code` in `~/.t3/userdata`.

## What this doesn't bring back

- **Sign-ins, keys and passwords.** None are in any of these repos.
- **Ian's apps and websites.** Each has its own repo. Hosting them, renewing their keys, watching for errors and phone alerts are still done by everythingdev, the system before this one.
- **Intake's line to the phone,** until `~/.config/intake/telegram.toml` is there. Intake's `examples/phone` says what goes in it.
- **App errors.** Everythingdev still collects them, so on a computer without it Intake sees none.
- **The hub's address on other devices.** Everythingdev's proxy provides `stack.ianrodgers.dev`.
- **The data page's everythingdev tab.** Its numbers live on the old computer, so it shows an error there.
- **Codex and Gemini chats from a plain terminal.** The context layer only saves those from T3 Code.
- **The second backup drive.** Add it to `~/.config/backups/list.toml`.

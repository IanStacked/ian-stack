# Ian Stack

How Ian works with AI agents, and the one place to start from. Point an agent here to understand the whole stack, or to set it up on a new computer.

It has three parts:

- **The base** connects Claude, ChatGPT and Gemini to T3 Code. It has no opinions: with nothing added, a chat gets the same instructions as a plain model.
- **An add-on** is a folder in [`add-ons/`](add-ons) that does one thing, such as giving chats a page to read or keeping the Factory running. Everything that changes what an agent is told, or that acts on its own, is an add-on.
- **A config** is a list of add-ons. [Ian's](configs/ian/add-ons.txt) is one. Read it, copy it, or start from nothing.

## Principles

What makes something fit in this stack. How Ian works with agents is separate, in three pages: [how he works](add-ons/how-ian-works/page.md), [patterns agents fall into](add-ons/patterns-agents-fall-into/page.md) and [what reaches him](add-ons/what-reaches-ian/page.md).

1. **One job each.** Every piece is its own repo and works without the others.
2. **Easy to make yours.** Each piece has one obvious place to add your own: a page, a number, a wake-up. In this repo that is an add-on.
3. **Any model, any repo.** Nothing gets special handling for one of them.
4. **One chat is home for a task.** It sees the work through to the end, together with the Factory.
5. **An open chat means something.** What's finished gets out of the way.

## The pieces

Each tool is its own repo and works without the others. This repo holds what connects them, as add-ons.

| Piece | Repo | What it does |
| --- | --- | --- |
| **Context layer** | [shared-memory](https://github.com/IanStacked/shared-memory) | Saves Ian's chats as plain text, and tells each chat what Ian said in his other chats on the same project |
| **Intake** | [intake](https://github.com/IanStacked/intake) | Opens a chat when something breaks, and sends one line to the phone |
| **Factory** | [factory](https://github.com/IanStacked/factory) | Takes an approved request to a pull request that's ready to merge: one agent builds, a fresh one reviews |
| **Data page** | [agent-data](https://github.com/IanStacked/agent-data) | Shows what a merged change costs and how long it takes |
| **Backups** | [backups](https://github.com/IanStacked/backups) | Saves the chats and records every night, and restores them |
| **Ian Stack** | this one | The base, the add-ons, Ian's config, and one command that puts a config in place |

[T3 Code](https://t3.codes) is the app Ian talks to agents in. It isn't his. It runs Claude, ChatGPT and Gemini the same way, and the Factory runs its agents through it.

## How it fits together

With Ian's config:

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

[`hub.py`](add-ons/hub/hub.py) is all of it. It fetches each page from the tool that makes it and adds the tabs, so every page still works on its own: the Factory on port 3790, Data on 3791 and Context on 3792.

## Ian's config

[`configs/ian/add-ons.txt`](configs/ian/add-ons.txt) is the list. Each folder's `add-on.toml` says everything that add-on does.

| Add-on | What it does |
| --- | --- |
| `how-ian-works` | How Ian works with agents, in his words. The Factory's agents read it too |
| `patterns-agents-fall-into` | Patterns he has seen agents fall into. The Factory's agents read it too |
| `what-reaches-ian` | What a message to him looks like |
| `factory` | Installs the Factory, keeps it running, and tells chats about it |
| `factory-models` | The models its builder and reviewer start with |
| `context-layer` | Saves the chats every minute, and runs the check-in with each message. Keeps the Naked setups out of both |
| `chat-title` | Shows a chat its own title with each message, so it keeps the `[you]`, `[working]` or `[settle]` tag right |
| `push-guard` | The Factory's push guard, for chats too, and no forced pushes from Claude |
| `closed-to-other-chats` | A Claude chat refuses messages from other Claude sessions |
| `keep-transcripts` | Claude keeps its own transcripts for ten years |
| `second-claude-account` | A second Claude account, with a blue badge |
| `backups` | Saves the chats and records every night |
| `intake` | Runs Intake every minute |
| `intake-model` | The setup and model its chats use |
| `phone` | One line to the phone when Intake opens a chat |
| `app-error`, `backups-late`, `project-down` | What Intake looks for: errors Ian's apps report, late backups, and live projects that are down |
| `data-page`, `context-page`, `hub` | The pages to look at |

**Changing the words in Ian's three pages waits for Ian.**

To turn something off, delete its line and run `./install`. That takes away what the add-on put in place and nothing else. What belongs to you stays: files install didn't make, everything a tool saved (chats, the Factory's record, backups, sign-ins), the backup list, the Factory's settings, and each tool's folder of code. If another add-on on the list needs the one you deleted, install says which and changes nothing.

## Make your own config

```
mkdir configs/mine
cp configs/ian/add-ons.txt configs/mine/   # or start with an empty add-ons.txt
./install mine
```

After that, `./install` on its own uses the same config again. Chats read their pages in the order of the list. `#` starts a comment.

Several of Ian's add-ons are about him: his pages, his models, and what his Intake looks for. Copy their folders under another name and put yours in. Tools are fetched from Ian's GitHub account.

## Make an add-on

A folder in `add-ons/` with an `add-on.toml`. This is a whole one, `add-ons/plain-words`, for a page of your own:

```toml
about = "Asks for plain words"
page = "page.md"
```

Put your words in `page.md` beside it, add `plain-words` to your list, and run `./install`.

A script that runs with each message is one link, to where the context layer looks for them. Make the script executable:

```toml
about = "Shows each chat the weather"
needs = ["context-layer"]

[links]
"{home}/.config/shared-memory/add-ons/weather" = "weather"
```

Something for Intake to watch for is the same, with `needs = ["intake"]` and a link in `{home}/.config/intake/wakes/`. A page for the Factory's agents is a link in `{home}/.local/share/factory/pages/`, and one for the context page is a link in `{home}/ian-stack/pages/`.

Everything an `add-on.toml` can say, all of it optional:

| Key | What it does |
| --- | --- |
| `about` | One line that `./install --check` shows |
| `needs` | Other add-ons it can't work without |
| `programs` | Programs that have to be on the computer |
| `page` | A page that every chat starts with |
| `message` | A command that runs with each message and whose text the chat gets. One add-on can have it, and in Ian's config that is the context layer |
| `[claude]` | Settings for Claude, as in its own `settings.json` |
| `[environment]` | Environment variables for chats |
| `[setups.ID]` | Another setup in T3 Code, `like` one of the base's, with what is different |
| `repo`, `tool` | One of Ian's repos to fetch. A `tool` is also installed as a command, again on every install |
| `services`, `restart` | Names of systemd services to keep running, and of ones to restart on every install. Their files go in `{home}/.config/systemd/user/`, by `[files]` or `[links]` |
| `cron` | Lines for the crontab |
| `install`, `uninstall` | A command for each time it is put in place, and one for when it comes off the list |
| `[links]` | Links to make: `"where" = "what it leads to"` |
| `[files]` | Files to write. They are written again on every install |
| `[starters]` | Files to put there once. After that they are yours |
| `[checks]` | What `./install --check` runs: `"What is good" = ["command", "argument"]` |

`{home}` is your home folder, `{code}` is `~/dev/github.com/IanStacked`, where the tools are, and `{here}` is the add-on's own folder. They work in `add-on.toml` and in the files it writes. Any other path is inside the add-on's folder.

## How install works

[`install`](install) fetches the code of tools that aren't here yet, and works out everything that belongs in place: every file is read and every text is made. Only then does it write anything. So if an add-on doesn't exist, needs one that isn't there, has a mistake in it, or wants the same place as another, it stops there and nothing in place has changed. After that it takes away what came off the list, puts everything in place, and shows whether each add-on works. `./install --check` only does that last part.

- It only installs from `~/dev/github.com/IanStacked/ian-stack`, because links and services lead into the folder it runs from. Any other copy, such as a git worktree, refuses.
- It remembers what it put in place in `~/ian-stack/installed.json`. Only that is ever taken away.
- If something of yours is where a link should go, yours stays, and the check says NOT YET. A link that leads nowhere is replaced.
- If something else is where a file should be written, a copy of it is kept beside the new one, ending in `.before-ian-stack-` and a number.
- A running Factory keeps running. It needs `systemctl --user restart factory` to pick up new code or a changed `factory.service`.

Edit here, then run `./install`. It also installs `shared-memory` and `factory` again from their folders next to this one, so after pulling new code there, run it again. After pulling this repo, run it right away, because files that moved leave links that lead nowhere until then.

The base is [`connect/`](connect): the three setups in T3 Code, Claude's settings, and the script that starts ChatGPT. Gemini's part is written by `install` directly. The two settings for Claude keep out what it would add by itself: your personal `CLAUDE.md` files and its own memory.

## Test

```
python3 -m unittest discover tests
```

They run `install` on a made-up computer in a temporary folder, with stand-ins for every program that could reach the real one. Don't try `install` out with another `HOME`: `systemctl` and `crontab` would still change this computer.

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
   ~/dev/github.com/IanStacked/ian-stack/install ian
   ```
5. Run `loginctl enable-linger`, so everything keeps running when nobody is signed in.
6. Open T3 Code, start a chat with Claude under **IS** (Ian Stack; the blue badge is the second account), and ask it how Ian works. It should know.

`./install` ends with a list of checks, and `./install --check` shows it again. "The last backup is good" says NOT YET until the first night, or until `~/dev/github.com/IanStacked/backups/backups.py run`.

To bring the old chats back too, copy the newest dated folder from a backup drive before step 4: `saved-chats` goes to `~/ian-stack/data`, and `factory` holds the Factory's record, which goes in `~/.local/share/factory`. For T3 Code's own chats, stop T3 Code (`systemctl --user list-units` shows its name), then put what is in `t3-code` in `~/.t3/userdata`.

Before copying a restored SQLite database over the live one, stop the program that uses it and move aside any leftover `-wal` and `-shm` files beside it, or they can corrupt the restored one.

## What this doesn't bring back

- **Sign-ins, keys and passwords.** None are in any of these repos.
- **Ian's apps and websites.** Each has its own repo. Hosting them, renewing their keys, watching for errors and phone alerts are still done by everythingdev, the system before this one.
- **Intake's line to the phone,** until `~/.config/intake/telegram.toml` is there. Intake's `examples/phone` says what goes in it.
- **App errors.** Everythingdev still collects them, so on a computer without it Intake sees none.
- **The hub's address on other devices.** Everythingdev's proxy provides `stack.ianrodgers.dev`.
- **The data page's everythingdev tab.** Its numbers live on the old computer, so it shows an error there.
- **Codex and Gemini chats from a plain terminal.** The context layer only saves those from T3 Code.
- **The second backup drive.** Add it to `~/.config/backups/list.toml`.

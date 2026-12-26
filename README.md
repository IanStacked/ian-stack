# Ian Stack

One way to work with AI agents, in parts you can turn on and off. Point an agent here to understand the whole stack, or to [set it up on a new computer](#set-up-a-new-computer).

**Ian Stack sits on top of [T3 Code](https://t3.codes)**, the app you talk to agents in. It needs T3 Code and doesn't replace it. Some of the tools here, such as Backups, can also be used on their own. [Why it is built this way](WHY.md) says why, and explains the other choices behind it.

It has three parts:

- **The base** connects Claude, ChatGPT and Gemini to T3 Code. It has no opinions: with nothing added, a chat gets the same instructions as a plain model.
- **An add-on** is a folder in [`add-ons/`](add-ons) that does one thing, such as giving chats a page to read or keeping the Factory running. Everything that changes what an agent is told, or that acts on its own, is an add-on.
- **A config** is a list of add-ons, with any that are only yours. [The starter](configs/starter/add-ons.txt) is one. Yours can live in a folder or repo of its own.

It runs on Linux and macOS, and on Windows through WSL.

## Principles

What makes something fit in this stack. How to work with agents is separate, in one page: [working together](add-ons/working-together/page.md). It is how Ian, who made this, recommends doing it. Keep it, edit it, or replace it with [your own](#your-own-pages).

1. **One job each.** Every piece is its own repo and works without the others.
2. **Easy to make yours.** Each piece has one obvious place to add your own: a page, a number, a wake-up. In this repo that is an add-on.
3. **Any model, any repo.** Nothing gets special handling for one of them.
4. **One chat is home for a task.** It sees the work through to the end, together with the Factory.
5. **An open chat means something.** What's finished gets out of the way.

## The pieces

Each tool is its own repo and works without the others. This repo holds what connects them, as add-ons.

| Piece | Repo | What it does |
| --- | --- | --- |
| **Context layer** | [shared-memory](https://github.com/IanStacked/shared-memory) | Saves your chats as plain text, and tells each chat what you said in your other chats on the same project |
| **Intake** | [intake](https://github.com/IanStacked/intake) | Opens a chat when something breaks, and sends one line to the phone |
| **Factory** | [factory](https://github.com/IanStacked/factory) | Takes an approved request to a pull request that's ready to merge: one agent builds, a fresh one reviews |
| **Backups** | [backups](https://github.com/IanStacked/backups) | Saves the chats and records every night, and restores them |
| **Ian Stack** | this one | The base, the add-ons, a starter config, and one command that puts a config in place |

T3 Code is made by others and is the front end for all of this. It runs Claude, ChatGPT and Gemini the same way, and the Factory runs its agents through it.

## How it fits together

With the starter config:

1. You open a chat in T3 Code with one of the **IS** (Ian Stack) setups: Claude, ChatGPT or Gemini.
2. The chat starts with the pages on your list. With each message, the context layer adds what you said in your other chats on that project.
3. When you approve a piece of work, the chat hands it to the Factory. The Factory's builder and reviewer get the first page, `working-together`, too.
4. The Factory opens a pull request. It tells the chat when it's stuck, when the work is ready, and how the merge went. You decide on the merge.
5. When a backup fails, or anything else you have Intake look for, Intake opens a chat about it. That chat finds the cause, and a fix goes the same way as any other work.
6. Backups copies it all every night.

**Naked** setups are the plain models, for testing how they behave on their own. Their chats get none of the above, and what is typed in them isn't saved or passed on to other chats. They are still in T3 Code's own history and its backup. The Factory runs its agents on them and adds what each one needs. If you add a plain setup of your own, add it to `~/.config/shared-memory/leave-out` as well.

Everything can be read without a website: saved chats are text files in `~/ian-stack/data/chats`, and `factory show`, `intake.py show` and `backups.py status` print the rest.

## The add-ons

Each folder's `add-on.toml` says everything that add-on does.

| Add-on | What it does |
| --- | --- |
| `working-together` | How Ian recommends working with agents, and patterns they fall into. The Factory's agents read it too |
| `factory` | Installs the Factory, keeps it running, and tells chats about it |
| `context-layer` | Saves the chats every minute, runs the check-in with each message, and tells chats where the saved ones are. Keeps the Naked setups out of both |
| `chat-title` | Shows a chat its own title with each message, so it keeps the `[you]`, `[working]` or `[settle]` tag right |
| `push-guard` | Refuses a push that overwrites commits or deletes main, and a commit or push with a secret |
| `closed-to-other-chats` | A Claude chat refuses messages from other Claude sessions |
| `keep-transcripts` | Claude keeps its own transcripts for ten years |
| `backups` | Saves the chats and records every night |
| `intake` | Runs Intake every minute |
| `backups-late` | Intake looks for backups that are late or failed |
| `phone` | One line to the phone when Intake opens a chat. Off in the starter, because it needs a Telegram bot |

Three things are yours to set in the tools' own files:

- **The models the Factory uses**, in `~/.local/share/factory/settings.json`. `factory models` prints the names: `{"builder": "claudeAgent:claude-opus-5-6", "reviewer": "claudeAgent:claude-opus-5-6"}`
- **The model for the chats Intake opens**, in `~/.config/intake/settings.toml`. Without it, they use the project's own.
- **What is backed up, and to where**, in `~/.config/backups/list.toml`. It starts with one place on the same drive, so add a second one.

To turn something off, delete its line and run `./install`. That takes away what the add-on put in place and nothing else. What belongs to you stays: files install didn't make, everything a tool saved (chats, the Factory's record, backups, sign-ins), the backup list, the list of setups to leave out, the Factory's settings, and each tool's folder of code. If another add-on on the list needs the one you deleted, install says which and changes nothing.

## Your own pages

What a chat knows from the start and what it hears along the way come from two places:

- **A page** is text you wrote. Every **IS** chat gets the whole of it at its start, on any project, until you change it. How you like to work goes here.
- **The context layer** is what you said in your other chats on the same project. It comes by itself with each message, so there is nothing to write.

To add a page, put a folder in your own config:

1. Write the page in `~/my-config/add-ons/how-i-work/page.md`.
2. Beside it, make `add-on.toml`. The last two lines also give the page to the Factory's builder and reviewer. Leave them out if only chats should read it.
   ```toml
   about = "How I work"
   page = "page.md"

   [links]
   "{home}/.local/share/factory/pages/2-how-i-work.md" = "page.md"
   ```
3. Add `how-i-work` to `~/my-config/add-ons.txt`, where you want it read, and take `working-together` off if yours replaces it.
4. Run `./install`. New chats have it.

To edit `working-together` instead, copy its folder from `add-ons/` here to `~/my-config/add-ons/` and change the copy. Yours is then used in place of the one here.

Every chat reads the whole page, so keep it short. **Changing the words of `working-together` in this repo waits for Ian.** Your own pages are yours.

## Make your own config

There are two layers:

- **Ian Stack** is this repo, the shared base. Clone it and leave it as it is, with no fork and no changes. Then an update is a `git pull` here and in the tools' folders next to it, and then `./install` here.
- **Your config** is what is yours on top: your list, your pages and your add-ons. Call it what you like, such as "Pat's Ian Stack".

Keep the config in a folder of its own, outside this repo. Then it can be a private repo and grow as much as you like.

```
mkdir ~/my-config
cp configs/starter/add-ons.txt ~/my-config/   # or start with an empty add-ons.txt
./install ~/my-config
```

After that, `./install` on its own uses the same config again. Chats read their pages in the order of the list. `#` starts a comment.

```
my-config/
  README.md            what it is built on
  add-ons.txt          the list
  add-ons/             add-ons that are only yours
    how-i-work/
      add-on.toml
      page.md
```

An add-on in your config comes before one here with the same name. So to change one, copy its folder into yours and edit it. Tools are fetched from Ian's GitHub account.

Give it a short `README.md`, so whoever finds it knows where the rest comes from:

```
# Pat's Ian Stack

Built on [Ian Stack](https://github.com/IanStacked/ian-stack). This folder is only what is mine: my list of add-ons, my pages and my own add-ons.

To update, run `git pull` in the ian-stack folder and in the tools' folders next to it, then `./install` in ian-stack.
```

If your list came from an earlier starter, replace `how-ian-works`, `patterns-agents-fall-into` and `what-reaches-ian` with `working-together`, and drop `second-claude-account`. Or keep copies of the ones you want in your own config.

## Make an add-on

A folder in your config's `add-ons/` with an `add-on.toml`. Add its name to your list and run `./install`. The smallest is [a page](#your-own-pages).

A script that runs with each message is one link, to where the context layer looks for them. Make the script executable:

```toml
about = "Shows each chat the weather"
needs = ["context-layer"]

[links]
"{home}/.config/shared-memory/add-ons/weather" = "weather"
```

Something for Intake to watch for is the same, with `needs = ["intake"]` and a link in `{home}/.config/intake/wakes/`.

A program that keeps running is a service. It works on Linux and macOS alike, starts when you sign in, and starts again when it fails:

```toml
about = "Watches the weather"

[services.weather]
description = "Weather watcher"
command = ["/usr/bin/env", "python3", "{here}/weather.py"]
env.CITY = "Utrecht"
restart = true
```

`description`, `env` and `restart` can be left out. `restart = true` restarts it on every install, so new code goes in use right away. Without it, it keeps running, and a change waits until you restart it.

Everything an `add-on.toml` can say, all of it optional:

| Key | What it does |
| --- | --- |
| `about` | One line that `./install --check` shows |
| `needs` | Other add-ons it can't work without |
| `programs` | Programs that have to be on the computer |
| `page` | A page that every chat starts with |
| `message` | A command that runs with each message and whose text the chat gets. One add-on can have it, and in the starter that is the context layer |
| `[claude]` | Settings for Claude, as in its own `settings.json` |
| `[environment]` | Environment variables for chats |
| `[setups.ID]` | Another setup in T3 Code, `like` one of the base's, with what is different |
| `repo`, `tool` | One of Ian's repos to fetch. A `tool` is also installed as a command, again on every install |
| `[services.NAME]` | A program to keep running, as above |
| `services`, `restart` | The same for services you bring your own file for: lists of file names, to keep running and to restart on every install. The files go in `{home}/.config/systemd/user/`, or `{home}/Library/LaunchAgents/` on a Mac, by `[files]` or `[links]` |
| `cron` | Lines for the crontab |
| `install`, `uninstall` | A command for each time it is put in place, and one for when it comes off the list |
| `[links]` | Links to make: `"where" = "what it leads to"` |
| `[files]` | Files to write. They are written again on every install |
| `[starters]` | Files to put there once. After that they are yours |
| `[checks]` | What `./install --check` runs: `"What is good" = ["command", "argument"]` |

`{home}` is your home folder, `{code}` is the folder this repo is in, where the tools are too, and `{here}` is the add-on's own folder. They work in `add-on.toml` and in the files it writes. Any other path is inside the add-on's folder.

## Keep your config clean

- **One job per add-on.** Then you can turn any behavior off by deleting one line.
- **Look before you build.** Check what [T3 Code](https://t3.codes) and the tools here already do before you make a new service. Often a T3 Code feature, a small Intake check or a short page is enough.
- **Keep pages short and general.** Every chat reads them, on every project. What is only about one project goes in that project's repo.
- **Delete what you stop using.** Take it off the list, run `./install`, and then delete its folder if it is in your config.

## How install works

[`install`](install) fetches the code of tools that aren't here yet, and works out everything that belongs in place: every file is read and every text is made. Only then does it write anything. So if an add-on doesn't exist, needs one that isn't there, has a mistake in it, or wants the same place as another, it stops there and nothing in place has changed. After that it takes away what came off the list, puts everything in place, and shows whether each add-on works. `./install --check` only does that last part.

- Links and services lead into this folder and your config's, so keep both where they are. A git worktree of either refuses to install, because it would break when the worktree is deleted.
- It remembers what it put in place in `~/ian-stack/installed.json`. Only that is ever taken away.
- If something of yours is where a link should go, yours stays, and the check says NOT YET. A link that leads nowhere is replaced.
- If something else is where a file should be written, a copy of it is kept beside the new one, ending in `.before-ian-stack-` and a number.
- A running Factory keeps running. To pick up new code or a changed service, restart it: `systemctl --user restart factory`, or on a Mac `launchctl bootout gui/$(id -u)/com.ianstacked.factory` and then `./install`.
- Services are systemd's on Linux and launchd's on macOS, where they are named `com.ianstacked.NAME` and write what they print to `~/Library/Logs`.

Edit here, then run `./install`. It also installs `shared-memory` and `factory` again from their folders next to this one, so after pulling new code there, run it again. After pulling this repo, run it right away, because files that moved leave links that lead nowhere until then.

The base is [`connect/`](connect): the three setups in T3 Code, Claude's settings, and the script that starts ChatGPT. Gemini's part is written by `install` directly. The two settings for Claude keep out what it would add by itself: your personal `CLAUDE.md` files and its own memory.

## Test

```
python3 -m unittest discover tests
```

GitHub runs them on every pull request, and again on main after each merge. They run `install` on a made-up computer in a temporary folder, with stand-ins for every program that could reach the real one. The macOS part is tested the same way, on Linux: it hasn't run on a real Mac yet. Don't try `install` out with another `HOME`: `systemctl`, `launchctl` and `crontab` would still change this computer.

## Set up a new computer

It needs Linux with systemd, or macOS. On Windows, do all of it inside [WSL](https://learn.microsoft.com/windows/wsl/install), which is Linux, with [systemd on](https://learn.microsoft.com/windows/wsl/systemd). An agent can do all of this except the sign-ins and choosing how other devices reach T3 Code.

**If you are an agent setting this up for someone,** read [why it is built this way](WHY.md) first. Then ask them these, do the steps, and stop only for what is theirs to do.

- Which do they use: Claude, ChatGPT, Gemini? One is enough.
- Which of [the add-ons](#the-add-ons) in the starter do they want? Say in a line each what they do.
- Which models should the Factory build and review with, if they want the Factory?
- Where should their own config go? `~/my-config` is fine.
- How do they like to work with agents? [Working together](add-ons/working-together/page.md) is how Ian recommends it, and they are free to do it another way. Show it, and ask what they would keep, change or leave out.

If they already have a config of their own, get that and skip the questions.

1. Install git, rsync, cron, Python 3.12 or newer, [the GitHub command line](https://cli.github.com), and [uv](https://docs.astral.sh/uv/). macOS has cron already, but its own Python is too old, and its own rsync fails the night's backup when a busy database keeps changing: `brew install python rsync`.

   Then the ones the person uses: [Claude Code](https://code.claude.com/docs), [Codex](https://github.com/openai/codex) for ChatGPT, or Gemini, which T3 Code can install. T3 Code lists a setup for all three either way, and one works once its program is there and signed in.
2. Install T3 Code and keep it running:
   ```
   curl -fsSL https://t3.codes/install.sh | sh
   export PATH="$HOME/.local/bin:$PATH"
   t3 up
   ```
   `t3 up` asks how other devices may reach it. That is the person's choice. Keep `~/.local/bin` on the PATH for good, in `~/.profile`, or `~/.zprofile` on a Mac.
3. The person signs in: `gh auth login`, and `claude` or `codex login` for the ones they use. Gemini signs in inside T3 Code. Then tell git who they are: `git config --global user.name` and `user.email`.
4. Get this repo. The tools' repos are put next to it, so give it a folder where that is fine. Only `~/ian-stack` itself can't be it, because the saved chats go there.
   ```
   git clone https://github.com/IanStacked/ian-stack.git ~/code/ian-stack
   ```
   If you were given a copy of the folders instead, put them next to each other, named `ian-stack`, `factory`, `shared-memory`, `intake` and `backups`. `install` uses a tool's folder that is already there, and only fetches one that isn't.
5. Make their config, as [above](#make-your-own-config), and put it in place. Name it after them if they like, with the short `README.md` that says it is built on Ian Stack. Don't fork, rename or edit the `ian-stack` folder. Take the lines they don't want off the list. What they want told differently goes in [a page of their own](#your-own-pages). Let them read every line of it first, because it is what every chat will be told.
   ```
   mkdir ~/my-config
   cp ~/code/ian-stack/configs/starter/add-ons.txt ~/my-config/
   ~/code/ian-stack/install ~/my-config
   ```
   If they keep Backups without the Factory or the context layer, remove the matching `[[save]]` block (`factory` or `saved-chats`) from `~/.config/backups/list.toml` after install, or every night fails on what isn't there.
6. On Linux, run `loginctl enable-linger`, so everything keeps running when nobody is signed in. On a Mac it runs while you are signed in.
7. With the Factory, write the models they chose in its settings, as [above](#the-add-ons).
8. Open T3 Code, start a chat under **IS** (Ian Stack, with Claude, ChatGPT or Gemini), and ask it how you like to work. It should know what your pages say.

`./install` ends with a list of checks, and `./install --check` shows it again. "The last backup is good" says NOT YET until the first night, or until `~/code/backups/backups.py run`.

To bring the old chats back too, copy the newest dated folder from a backup drive before step 5: `saved-chats` goes to `~/ian-stack/data`, and `factory` holds the Factory's record, which goes in `~/.local/share/factory`. For T3 Code's own chats, stop T3 Code (on Linux, `systemctl --user list-units` shows its name), then put what is in `t3-code` in `~/.t3/userdata`.

Before copying a restored SQLite database over the live one, stop the program that uses it and move aside any leftover `-wal` and `-shm` files beside it, or they can corrupt the restored one.

## What this doesn't bring back

- **Sign-ins, keys and passwords.** None are in any of these repos.
- **A config of your own.** Get its repo too, and give `install` its folder.
- **Intake's line to the phone,** until `~/.config/intake/telegram.toml` is there. Intake's `examples/phone` says what goes in it.
- **Codex and Gemini chats from a plain terminal.** The context layer only saves those from T3 Code.
- **The second backup drive.** Add it to `~/.config/backups/list.toml`.

## License

[MIT](LICENSE). Use it and build on it, and keep the notice that says where it came from.

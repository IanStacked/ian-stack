# Make it yours

How to change Ian Stack once it is there: your own pages, config and add-ons, and how `install` works. [SETUP.md](SETUP.md) puts it on a computer.

## Your own pages

What a chat knows from the start and what it hears along the way come from two places:

- **A page** is text you wrote. Every **IS** chat gets the whole of it at its start, on any project, until you change it. How you like to work goes here.
- **The context layer** is what you said in your other chats on the same project. It comes by itself with each message, so there is nothing to write.

To add a page, put a folder in your own config:

1. Write the page in `~/my-config/add-ons/how-i-work/page.md`.
2. Beside it, make `add-on.toml`. The last two lines also give the page to the Factory's builder and reviewer. Leave them out if only chats should read it. Those agents read their pages in the order of the file names, so the `2-` puts yours after `1-working-together.md`.
   ```toml
   about = "How I work"
   page = "page.md"

   [links]
   "{home}/.local/share/factory/pages/2-how-i-work.md" = "page.md"
   ```
3. Add `how-i-work` to `~/my-config/add-ons.txt`, where you want it read, and take `working-together` off if yours replaces it.
4. Run `~/code/ian-stack/install`. New chats have it.

To edit `working-together` instead, copy its folder from `add-ons/` here to `~/my-config/add-ons/` and change the copy.

Every chat reads the whole page, so keep it short. **Changing the words of `working-together` in this repo waits for Ian.** Your own pages are yours.

## Make your own config

There are two layers:

- **Ian Stack** is this repo, the shared base. Clone it and leave it as it is, with no fork and no changes, so that [an update](#update) stays simple.
- **Your config** is what is yours on top: your list, your pages and your add-ons. Call it what you like, such as "Pat's Ian Stack".

Keep the config in a folder of its own, outside this repo. Then it can be a private repo and grow as much as you like.

```
mkdir ~/my-config
cp ~/code/ian-stack/configs/starter/add-ons.txt ~/my-config/   # or start with an empty add-ons.txt
~/code/ian-stack/install ~/my-config
```

After that, `~/code/ian-stack/install` on its own uses the same config again. Run it after every change in your config. If you move the folder, give `install` its new path once. Chats read their pages in the order of the list. `#` starts a comment.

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

Give it a short `README.md` that says it is built on [Ian Stack](https://github.com/IanStacked/ian-stack) and holds only what is yours, so whoever finds it knows where the rest comes from.

## Turn something off, or take it all out

To turn something off, delete its line and run `~/code/ian-stack/install`. That takes away what the add-on put in place and nothing else. What belongs to you stays: files install didn't make, everything a tool saved (chats, the Factory's record, backups, sign-ins), the backup list, the list of setups to leave out, the Factory's settings, and each tool's folder of code. If another add-on on the list needs the one you deleted, install says which and changes nothing.

If you turn off the Factory or the context layer and keep Backups, also remove the matching `[[save]]` block (`factory` or `saved-chats`) from `~/.config/backups/list.toml`, or every night fails on what isn't there.

`~/code/ian-stack/install --remove` takes out everything, the base and the three IS setups too. Run it from a terminal or a Naked chat, because IS chats stop working. It needs no config, and ends with a list of what is still there and where. That is yours, and it never deletes it.

Setup also did two things outside of `install`. If nothing else needs them, undo them with `loginctl disable-linger` on Linux, and by deleting the `~/.local/bin` line from `~/.profile`, or `~/.zprofile` on a Mac. T3 Code needs both to keep running in the background and to be found as `t3`.

## Update

Run `git pull` here and in the tools' folders next to this one, then `./install` here right away, because files that moved leave links that lead nowhere until then.

A running Factory keeps running with its old code. Restart it with `systemctl --user restart factory`, or on a Mac with `launchctl bootout gui/$(id -u)/com.ianstacked.factory` and then `./install`.

## The tools' own settings

- **The models the Factory uses**, in `~/.local/share/factory/settings.json`, and **the model for the chats Intake opens**, in `~/.config/intake/settings.toml`. [SETUP.md](SETUP.md#6-choose-the-models) has examples.
- **What is backed up, and to where**, in `~/.config/backups/list.toml`. It starts with one place on the same drive, so add a second one.
- **One line to the phone** when Intake opens a chat: turn on `phone` in your list, with a Telegram bot in `~/.config/intake/telegram.toml`. Intake's `examples/phone` says what goes in it.
- **Setups whose chats aren't saved**, in `~/.config/shared-memory/leave-out`. If you add a plain setup of your own, add it there.

## Make an add-on

A folder in your config's `add-ons/` with an `add-on.toml`. Add its name to your list and run `~/code/ian-stack/install`. The smallest is [a page](#your-own-pages).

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
- **Delete what you stop using.** Take it off the list, run `~/code/ian-stack/install`, and then delete its folder if it is in your config.

## How install works

[`install`](install) fetches the code of tools that aren't here yet, and works out everything that belongs in place: every file is read and every text is made. Only then does it write anything. So if an add-on doesn't exist, needs one that isn't there, has a mistake in it, or wants the same place as another, it stops there and nothing in place has changed. After that it takes away what came off the list, puts everything in place, and shows whether each add-on works. `./install --check` only does that last part.

- Links and services lead into this folder and your config's, so keep both where they are. A git worktree of either refuses to install, because it would break when the worktree is deleted.
- It remembers what it put in place in `~/ian-stack/installed.json`. Only that is ever taken away.
- If something of yours is where a link should go, yours stays, and the check says NOT YET. A link that leads nowhere is replaced.
- If something else is where a file should be written, a copy of it is kept beside the new one, ending in `.before-ian-stack-` and a number.
- Services are systemd's on Linux and launchd's on macOS, where they are named `com.ianstacked.NAME` and write what they print to `~/Library/Logs`.

The base is [`connect/`](connect): the three setups in T3 Code, Claude's settings, and the script that starts ChatGPT. Gemini's part is written by `install` directly. What Claude leaves out of an IS chat, and what it keeps, is in [SETUP.md](SETUP.md#2-tell-them-what-they-get-and-ask-one-thing).

## Test

```
python3 -m unittest discover tests
```

GitHub runs them on every pull request, and again on main after each merge. They run `install` on a made-up computer in a temporary folder, with stand-ins for every program that could reach the real one. The macOS part is tested the same way, on Linux: it hasn't run on a real Mac yet. Don't try `install` out with another `HOME`: `systemctl`, `launchctl` and `crontab` would still change this computer.

## Restore a computer

Follow [SETUP.md](SETUP.md), with your own config in place of the starter. To bring the old chats back too, copy the newest dated folder from a backup drive before the install step: `saved-chats` goes to `~/ian-stack/data`, and `factory` holds the Factory's record, which goes in `~/.local/share/factory`. For T3 Code's own chats, stop T3 Code (on Linux, `systemctl --user list-units` shows its name), then put what is in `t3-code` in `~/.t3/userdata`.

Before copying a restored SQLite database over the live one, stop the program that uses it and move aside any leftover `-wal` and `-shm` files beside it, or they can corrupt the restored one.

What this doesn't bring back:

- **Sign-ins, keys and passwords.** None are in any of these repos.
- **Intake's line to the phone,** until `~/.config/intake/telegram.toml` is there.
- **Codex and Gemini chats from a plain terminal.** The context layer only saves those from T3 Code.
- **The second backup drive.** Add it to `~/.config/backups/list.toml`.

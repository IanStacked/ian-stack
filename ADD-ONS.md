# Make it yours

What you can turn on and off, and how to add your own. The [README](README.md) says how to set Ian Stack up. Run `./install` in this repo's folder, wherever you cloned it.

Each add-on is a line in the `add-ons.txt` of your config. A line that starts with `#` is off. The [starter list](configs/starter/add-ons.txt) has nearly all of them, with the base on and the rest off.

## The base

These help from the first day and don't ask you to work differently.

| Add-on | What it does |
| --- | --- |
| `context-layer` | Saves the chats every minute, and tells chats where the saved ones are and why to look through them. It keeps the plain Claude, ChatGPT and Gemini setups, which we call Naked, out of both. It also runs the small scripts that go with each message, if you turn any on, such as `chat-title` |
| `backups` | Saves the chats and records every night at 03:00. A night that failed is only told to you by `./install --check`, unless you turn on `backups-late` |
| `push-guard` | Refuses a push from an IS chat that overwrites commits or deletes main, and a commit or push with a secret |

## Everything else

These are what Ian has in his own stack. He doesn't recommend them unless you explicitly want them, because they usually cover behavior that isn't better for everyone.

To turn one on, take away the `#` at the start of its line and run `./install`. If it needs another one, or a program that isn't there, install says which and changes nothing. Chats you start after that have it.

| Add-on | What it does | What it needs |
| --- | --- | --- |
| `working-together` | How Ian recommends working with agents, and patterns they fall into. Chats then wait for your yes before they start something new. The Factory's agents read it too | |
| `repo-layer` | Gives chats three questions a project should be able to answer: is it healthy, does it really work, and what makes a mistake harder to repeat | |
| `plan-limits` | Tells chats the command that shows what is left on each AI plan signed in to T3 Code | |
| `factory` | Installs the Factory, keeps it running, and tells chats about it | [GitHub](#the-factory-and-landing) |
| `landing` | Takes finished pull requests to main once they pass the project's `./check` together | [GitHub, and turning it on for each project](#the-factory-and-landing) |
| `intake` | Runs Intake every minute. It opens a chat when something you have it watch breaks, and watches nothing until you turn on `backups-late` or [add your own](tools/intake/README.md#add-your-own-wake) | [See below](#intake-and-the-phone) |
| `backups-late` | Intake looks for backups that are late or failed | `intake` |
| `phone` | One line to the phone when Intake opens a chat | `intake`, and [a Telegram bot](#intake-and-the-phone) |
| `clean-slate` | Claude chats leave out your own Claude setup: the settings, permission rules, `CLAUDE.md`, skills and MCP servers you have for all your projects, and Claude's memory. Without it they have all of that, plus what is on your list. What is in a project's folder counts either way. It also leaves out rules that protect you | |
| `chat-title` | Shows a chat its own title with each message, so it keeps the tag at the start right: `[you]` needs you, `[working]` is busy, `[settle]` is finished | |
| `page-changes` | Tells a chat that is already open which lines of its pages are new and which are gone, once, the next time it runs. After a big change it points to the whole text | |
| `closed-to-other-chats` | A Claude chat refuses messages from other Claude sessions | |
| `keep-transcripts` | Claude keeps its own transcripts for ten years | |
| `room` | The command `room`, which a project's heavy tests can start through, so they run side by side for as long as the computer keeps up | [A project that uses it](tools/room/README.md#in-a-test) |
| `keys` | The command `keys`, which gives a command one secret from Bitwarden without showing it to the chat, and makes Cloudflare keys that can do one job. It tells chats so | [Bitwarden Secrets Manager](tools/keys/README.md#set-it-up) |
| `other-chats` | Tells a chat, each time it runs, which of your other chats you have written in since it last ran, and which files they are saved in. Not in the starter yet, so add its line yourself | |

### The Factory and Landing

Both work on projects that are on GitHub.

1. Install GitHub's command line, `gh`, and sign in: `gh auth login`.
2. Turn on `factory`, `landing` or both, and run `./install`.
3. In a new IS chat, ask for a change in one of your projects, and tell it to use the Factory.

The Factory goes by the model of the chat that asked. To choose others, put them in `~/.local/share/factory/settings.json`, as [its README](tools/factory/README.md#run-it) shows. Use the plain setups, `claudeAgent`, `codex` or `antigravity` (Gemini), because the Factory tells its agents what they need. `factory models` prints what there is.

Landing changes nothing until you or a chat turns it on for a project, with `landing on` in its folder. A chat tells you when it did. Before you take it off your list, run `landing off` in each project, or the Factory keeps putting pull requests in a line that nobody works on.

### Intake and the phone

- **The model for the chats Intake opens:** T3 Code picks it, and that can be one you don't have. To choose it, write it in `~/.config/intake/settings.toml`, as [its README](tools/intake/README.md#install) says. Use an IS setup: `ian-stack-claude-1`, `ian-stack-chatgpt` or `ian-stack-gemini`.
- **Without the Factory:** Intake tells its chats to hand a fix to the Factory. If you don't use that, say in the chat how you want it fixed.
- **The phone:** make a Telegram bot and put it in `~/.config/intake/telegram.toml`. [`examples/phone`](tools/intake/examples/phone) says at the top what goes in it.

## Your own pages

A page is text you wrote. Every IS chat gets the whole of it at its start, on any project.

To add a page, put a folder in your own config:

1. Write the page in `~/my-config/add-ons/how-i-work/page.md`.
2. Beside it, make `add-on.toml`. The last two lines also give the page to the Factory's builder and reviewer. Leave them out if only chats should read it, or if you don't use the Factory. Those agents read their pages in the order of the file names, so the `2-` puts yours after `1-working-together.md`.
   ```toml
   about = "How I work"
   page = "page.md"

   [links]
   "{home}/.local/share/factory/pages/2-how-i-work.md" = "page.md"
   ```
3. Add `how-i-work` to `~/my-config/add-ons.txt`, where you want it read.
4. Run `./install`. New chats have it. With `page-changes` on, open ones hear of it the next time they run.

To start from Ian's page instead, turn on `working-together`. To change it, copy its folder from `add-ons/` here to `~/my-config/add-ons/` and change the copy.

Every chat reads the whole page, so keep it short. **Changing the words of `working-together` in this repo waits for Ian.** Your own pages are yours.

## Your config

Leave this repo as you cloned it, with no fork and no changes, so that [an update](#update) stays simple. What is yours goes in a folder outside it. That can be a private repo, under any name you like.

`./install ~/my-config` puts it in place. After that, `./install` on its own uses the same config again. Run it after every change in your config. If you move the folder, give `install` its new path once. Chats read their pages in the order of the list. `#` starts a comment.

```
my-config/
  README.md            what it is built on
  add-ons.txt          the list
  add-ons/             add-ons that are only yours
    how-i-work/
      add-on.toml
      page.md
```

An add-on in your config comes before one here with the same name. So to change one, copy its folder into yours and edit it. The seven tools are in this repo, and any other that an add-on names is fetched from Ian's GitHub account.

If it is in a repo, this sets up another computer with it. For a private one, sign in first with `gh auth login`:

```
curl -fsSL https://raw.githubusercontent.com/IanStacked/ian-stack/main/bootstrap.sh | sh -s -- YOU/YOUR-CONFIG
```

Give it a short `README.md` that says it is built on [Ian Stack](https://github.com/IanStacked/ian-stack) and holds only what is yours, so whoever finds it knows where the rest comes from.

## Turn something off, or take it all out

To turn something off, put a `#` before its line, or delete the line, and run `./install`. That takes away what the add-on put in place and nothing else. What belongs to you stays: files install didn't make, everything a tool saved (chats, the Factory's record, backups, sign-ins), the backup list, the list of setups to leave out, the Factory's settings, and the code of tools. If another add-on on the list needs the one you turned off, install says which and changes nothing.

`./install --remove` takes out everything, the three IS setups too. Run it from a terminal or a Naked chat, because IS chats stop working. It needs no config, and ends with a list of what is still there and where. That is yours, and it never deletes it.

On Linux, `loginctl disable-linger` undoes the one thing setup did outside of `install`. T3 Code needs it too, to keep running when you sign out.

## Update

Run `./install --update`. It pulls this repo, your config if it is in a repo with a remote, and the repos of other tools your config uses. Then it installs, and restarts the services on your list, such as the Factory, so they use the new code. The Factory picks up its tasks where they were.

Your list stays as it is, also when the starter list changes. It can already name an add-on that only the newest version here has.

If one of the repos has changes that aren't committed, commits that its remote doesn't have while the remote has new ones, or a file in the way of a new one, it says which, and nothing in place has changed. No repo has either, unless the one in the way is of a tool that only the newest version here uses: then this repo and your config's are already pulled. Solve it and run the update again.

It moves T3 Code only if your config [asks for a version](#t3-codes-version-theme-and-settings).

**If you set this up before December 27, 2026,** four of the tools were repos next to this one. Run `git pull` here, then `./install`, which switches to the ones in here. Keep the old folders until it is done, because it uses them to take the old timers away. Once every check says `ok`, you can delete them: `factory`, `shared-memory`, `intake` and `backups`. In an add-on of your own that names one of them, such as `{code}/intake`, write `{tools}/intake`.

**If you set this up before December 29, 2026,** Claude chats left out your own Claude setup. Now they have it. To keep them as they were, add `clean-slate` to your list.

After a plain `./install`, a running Factory keeps running with its old code. Restart it with `systemctl --user restart factory`, or on a Mac with `launchctl bootout gui/$(id -u)/com.ianstacked.factory` and then `./install`.

## T3 Code's version, theme and settings

An add-on in your config can hold these too, so another computer gets the same T3 Code:

```toml
about = "My T3 Code"

[t3]
version = "nightly"
theme = "night.json"

[t3.settings]
sidebarAutoSettleOnMerge = true
idleCompaction = {enabled = true}
```

All of it is optional, and the starter has none of it.

- **`version`** is an exact one, such as `"0.1.18"`, or a channel: `"stable"`, `"nightly"` or `"preview"`. An exact one is what you get, also if that is older. With a channel, `./install` only acts if T3 Code is on another one, and `./install --update` gets the newest.
- **`theme`** is the name of one that T3 Code has, such as `"ember"`, or a theme file in the add-on's folder. That one gets `ian-stack-` before its name in T3 Code, so it never takes the place of a theme you have there.
- **`[t3.settings]`** has keys from the top level of `~/.t3/userdata/settings.json`, each with its whole value. Change something in T3 Code and look there for what it is called. T3 Code leaves out what is the same as its default, so `./install --check` counts a setting that is missing as right once install has set it.

Restarting T3 Code interrupts the chats that are busy. In a terminal it asks first. From inside a chat it never restarts: the new version is ready, and the check says NOT YET until you run `t3 service restart`. If you start T3 Code in a way of your own, and not with `t3 service install` or `t3 up`, restart it that way, and make sure that doesn't name an older version.

If T3 Code can't get the version or set the theme, it says why, everything else is still put in place, and the check says NOT YET.

When it comes off the list, the theme and settings go back to what they were before, except those you changed since. T3 Code stays at the version it has.

## Settings outside your config

What the Factory, Landing, Intake and the phone need is [above](#everything-else).

- **Gemini's sign-in**, in T3 Code under Settings → Providers, where it is called Antigravity. After `./install`, sign in once more for the IS one.
- **Who can reach T3 Code.** `t3 up` asks how your other devices may. If only this computer should, run `t3 service install` in its place, which also keeps T3 Code running.
- **What is backed up, and to where**, in `~/.config/backups/list.toml`. It starts with one place on the same drive, so add a second drive or another computer.
- **Setups whose chats aren't saved**, in `~/.config/shared-memory/leave-out`. It has the plain Claude, ChatGPT and Gemini setups. Chats on any other setup in T3 Code, whether it came with it or you added it, are saved until you add it here, as `t3:` and its id. The ids are the names under `providerInstances` in `~/.t3/userdata/settings.json`. What was already saved stays until you delete it.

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
| `claude_flags` | Flags to start Claude with, as in `claude --help`. They count for every Claude setup that is `like` the base's too |
| `[environment]` | Environment variables for chats |
| `[setups.ID]` | Another setup in T3 Code, `like` one of the three IS setups, with what is different |
| `[t3]` | T3 Code's [version, theme and settings](#t3-codes-version-theme-and-settings) |
| `repo`, `tool` | One of Ian's repos to fetch next to this one, if it isn't in `tools/` here. A `tool` is also installed as a command, again on every install |
| `[services.NAME]` | A program to keep running, as above |
| `services`, `restart` | The same for services you bring your own file for: lists of file names, to keep running and to restart on every install. The files go in `{home}/.config/systemd/user/`, or `{home}/Library/LaunchAgents/` on a Mac, by `[files]` or `[links]` |
| `cron` | Lines for the crontab |
| `install`, `uninstall` | A command for each time it is put in place, and one for when it comes off the list |
| `[links]` | Links to make: `"where" = "what it leads to"` |
| `[files]` | Files to write. They are written again on every install |
| `[starters]` | Files to put there once. After that they are yours |
| `[checks]` | What `./install --check` runs: `"What is good" = ["command", "argument"]` |

`{home}` is your home folder, `{tools}` is `tools/` in this repo, `{code}` is the folder this repo is in, where tools from other repos go, and `{here}` is the add-on's own folder. They work in `add-on.toml` and in the files it writes. Any other path is inside the add-on's folder.

## Keep your config clean

- **One job per add-on.** Then you can turn any behavior off by deleting one line.
- **Look before you build.** Check what [T3 Code](https://t3.codes) and the tools here already do before you make a new service. Often a T3 Code feature, a small Intake check or a short page is enough.
- **Keep pages short and general.** Every chat reads them, on every project. What is only about one project goes in that project's repo.
- **Delete what you stop using.** Take it off the list, run `./install`, and then delete its folder if it is in your config.

## How install works

[`install`](install) fetches the code of tools from other repos that isn't there yet, and works out everything that belongs in place: every file is read and every text is made. Only then does it write anything. So if an add-on doesn't exist, needs one that isn't there, has a mistake in it, or wants the same place as another, it stops there and nothing in place has changed. After that it takes away what came off the list, puts everything in place, and shows whether each add-on works. `./install --check` only does that last part.

- Links and services lead into this folder and your config's, so keep both where they are. A git worktree of either refuses to install, because it would break when the worktree is deleted.
- It remembers what it put in place in `~/ian-stack/installed.json`. Only that is ever taken away.
- If something of yours is where a link should go, yours stays, and the check says NOT YET. A link that leads nowhere is replaced.
- If something else is where a file should be written, a copy of it is kept beside the new one, ending in `.before-ian-stack-` and a number.
- Services are systemd's on Linux and launchd's on macOS, where they are named `com.ianstacked.NAME` and write what they print to `~/Library/Logs`.

What is there without any add-on is [`connect/`](connect): the three setups in T3 Code, and the script that starts ChatGPT. Gemini's part is written by `install` directly. Claude and ChatGPT under IS start from what you set up for all your projects, such as your own `CLAUDE.md` or `AGENTS.md`, skills and MCP servers, and get your list on top. For Claude, `clean-slate` leaves yours out.

## Test

```
./check
```

It runs the tests here and those of each tool, and [ruff](https://docs.astral.sh/ruff/), which finds likely mistakes in the Python code. The last line says what failed. `./check tools/factory` runs only that part, and `./check ruff` only ruff.

GitHub runs the same parts, all but Room, on every pull request, and again on main after each merge, with Backups, the Factory and Landing on a Mac too. The tests here check that no tool imports from another, and run `install` on a made-up computer in a temporary folder, with stand-ins for every program that could reach the real one. The tests of `--update` and `bootstrap.sh` use the real git, with folders in place of GitHub. `install`'s macOS part is tested the same way, on Linux: it hasn't run on a real Mac yet. Don't try `install` out with another `HOME`: `systemctl`, `launchctl` and `crontab` would still change this computer.

## Restore a computer

Set it up with [the command for a config of your own](#your-config). To bring the old chats back too, copy from the newest dated folder on a backup drive before you install, or [from the other computer](tools/backups/README.md#getting-it-back-from-the-other-computer) if you send your nights to one: `saved-chats` goes to `~/ian-stack/data`, and `factory` holds the Factory's record, which goes in `~/.local/share/factory`. For T3 Code's own chats, stop T3 Code (on Linux, `systemctl --user list-units` shows its name), then put what is in `t3-code` in `~/.t3/userdata`.

Before copying a restored SQLite database over the live one, stop the program that uses it and move aside any leftover `-wal` and `-shm` files beside it, or they can corrupt the restored one.

What this doesn't bring back:

- **Sign-ins, keys and passwords.** None are in any of these repos.
- **Intake's line to the phone,** until `~/.config/intake/telegram.toml` is there.
- **Codex and Gemini chats from a plain terminal.** The context layer only saves those from T3 Code.
- **The second backup drive.** Add it to `~/.config/backups/list.toml`.

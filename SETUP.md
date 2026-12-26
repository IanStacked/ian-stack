# Set up Ian Stack

This is for the agent setting it up for someone. Work from top to bottom, and stop only where it says the person has to do something. The choices behind it are made already, and [WHY.md](WHY.md) explains them.

It needs Linux with systemd, or macOS. On Windows, do all of it inside [WSL](https://learn.microsoft.com/windows/wsl/install), which is Linux, with [systemd on](https://learn.microsoft.com/windows/wsl/systemd).

If they have a config from another computer, read [restoring a computer](ADD-ONS.md#restore-a-computer) too.

## 1. Get the code

Install git first if it isn't there. Then clone this repo to `~/code/ian-stack`. Don't use `~/ian-stack`, because the saved chats go there.

```
git clone https://github.com/IanStacked/ian-stack.git ~/code/ian-stack
```

The tools' repos are put next to it. If you were given a copy of the folders instead, put them next to each other in `~/code`, named `ian-stack`, `factory`, `shared-memory`, `intake` and `backups`.

## 2. Tell them what they get, and ask one thing

Before you install anything, tell them this in a few plain lines, and go on when they say yes:

- **Chats are saved.** From now on, IS chats and Claude Code chats in a terminal are saved as text in `~/ian-stack/data`, on this computer, with whatever is typed in them, passwords too. Old chats are not copied in. What they say in one chat is shown to their IS chats on the same project, which can be with another company's model.
- **Some things run by themselves.** Every minute, chats are saved, and Intake looks for trouble and opens a chat when it finds some. The Factory waits for changes they approve, and builds and reviews them. Backups run every night.
- **Their own setups stay as they are.** T3 Code keeps the plain Claude, ChatGPT and Gemini setups. The docs here call those Naked, and T3 Code chats on them aren't saved. The three new ones are called IS. All three show up whichever they use, and they can ignore the others.
- **Claude under IS doesn't use their personal Claude setup.** It leaves out what they set for all projects: their settings, with permission rules, hooks and plugins, their `CLAUDE.md` and rules, their skills, commands and subagents, their MCP servers, and Claude's own memory. What is in a project's own folder still counts, and so do connectors from their claude.ai account and settings their company manages.
- **Chats are told how to work with them.** Show them [the page](add-ons/working-together/page.md), because every IS chat follows it. They can change it at any time.
- **It can all be taken out again** with `~/code/ian-stack/install --remove`, run in a terminal or a Naked chat. That leaves their chats and other data, and lists where those are.

Then ask: **which do you use, Claude, ChatGPT or Gemini?** One is enough.

## 3. Install the programs

- rsync, cron, Python 3.12 or newer, [the GitHub command line](https://cli.github.com), and [uv](https://docs.astral.sh/uv/). macOS has cron, but its own Python is too old and its rsync can fail a backup: `brew install python rsync`.
- [Claude Code](https://code.claude.com/docs) for Claude, or [Codex](https://github.com/openai/codex) for ChatGPT. T3 Code installs what Gemini needs.
- T3 Code. On Linux, the first line keeps everything running when nobody is signed in. On a Mac, it runs while they are signed in.
  ```
  loginctl enable-linger   # only on Linux
  curl -fsSL https://t3.codes/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
  t3 up
  ```
  **The person chooses** how other devices may reach it. `t3 up` offers T3 Connect (their signed-in devices, from anywhere) and Local network (any device on it, with a code). If they don't know, suggest neither, so only this computer can reach it. Then run `t3 service install` in place of `t3 up`, which wouldn't keep T3 Code running. They can still run `t3 up` later. Keep `~/.local/bin` on the PATH for good, in `~/.profile`, or `~/.zprofile` on a Mac.

## 4. Sign in

**The person does this:** `gh auth login`, then `claude auth login` for Claude and `codex login` for ChatGPT, whichever they use. Gemini signs in inside T3 Code, under Settings → Providers, where it is called Antigravity.

If `git config --global user.name` or `user.email` isn't set yet, ask them which name and email to use, and set those. Never make one up.

## 5. Put it in place

```
mkdir ~/my-config
cp ~/code/ian-stack/configs/starter/add-ons.txt ~/my-config/
~/code/ian-stack/install ~/my-config
```

It ends with a list of checks, which should all say `ok`. `install --check` shows it again. With Gemini, **the person signs in once more**, for the new IS one under Settings → Providers.

## 6. Choose the models

`factory models` now prints the models T3 Code has found. If one of theirs is missing, turn it on under Settings → Providers, and sign in. Then write these two files, which aren't there yet, with models from that list. The examples are for Claude:

`~/.local/share/factory/settings.json`, for the agents that build and review. These run on the plain setups, because the Factory tells them what they need. The two can be different.

```json
{"builder": "claudeAgent:claude-opus-5-6", "reviewer": "claudeAgent:claude-opus-5-6"}
```

`~/.config/intake/settings.toml`, for the chats Intake opens. These are IS chats. Without this file T3 Code picks the model, and that can be one they don't have.

```toml
provider = "ian-stack-claude-1"
model = "claude-opus-5-6"
```

| They use | In the Factory's file | In Intake's file |
| --- | --- | --- |
| ChatGPT | `codex:gpt-6.3-astra` | `ian-stack-chatgpt`, `gpt-6.3-astra` |
| Gemini | `antigravity:gemini-4-neon` | `ian-stack-gemini`, `gemini-4-neon` |

## 7. Try it

Have them do this, in a project of theirs that is on GitHub:

1. Open T3 Code and start a chat with one of the **IS** setups.
2. Ask it: "What were you told about working with me?" It should know the page they read.
3. Ask for one small change, and say yes to what it proposes.
4. Keep talking, or do something else. The Factory builds it and has it reviewed, and the chat comes back with a pull request for them to merge.

## Later

Tell them these can wait, and that they can ask any IS chat for them. [Make it yours](ADD-ONS.md) says how:

- turn off parts they don't want
- change the page chats read, or write their own
- give their config another name, or its own private repo
- add a second drive for backups, because the first is on this computer
- get one line on their phone when Intake opens a chat
- update

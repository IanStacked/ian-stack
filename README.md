# Ian Stack

How I work with AI agents, in parts you can turn on and off. It works with
Claude, ChatGPT and Gemini, and sits on top of [T3 Code](https://t3.codes),
the app you talk to them in. You need T3 Code for this.

## What's here

Seven tools, each in its own folder in [`tools/`](tools). Each does one job and
works without the others:

- [Context layer](tools/shared-memory): saves your
  chats as text on your computer, where a new chat can look up what was
  decided or tried in the others.
- [Factory](tools/factory): takes a change you
  approved, has one agent build it and another review it, and brings back a
  pull request. Your project has to be on GitHub for this one.
- [Landing](tools/landing): takes finished pull requests to main, once they pass
  the project's tests together. You turn it on for each project.
- [Room](tools/room): lets heavy tests run side by side for as long as the
  computer keeps up, and holds back the rest.
- [Intake](tools/intake): opens a chat when something
  breaks. It starts out watching only your backups, and you add the rest.
- [Backups](tools/backups): saves it all every night.
- [Keys](tools/keys): lets agents use a secret, such as the key to publish
  with, without handling it. The secrets stay in Bitwarden.

And what connects them:

- [`add-ons/`](add-ons): one folder for each thing you can turn on. Its
  `add-on.toml` says everything it does.
- [`install`](install): puts the add-ons you chose in place.
- **Your config**: a folder of your own, with your list of add-ons and
  anything you make yourself. It starts as a copy of
  [the starter list](configs/starter/add-ons.txt).

## Set it up

On a new Linux or macOS computer, or on Windows inside WSL, one command does it:

```
curl -fsSL https://raw.githubusercontent.com/IanStacked/ian-stack/main/bootstrap.sh | sh
```

[`bootstrap.sh`](bootstrap.sh) gets T3 Code and `uv` if they are missing,
clones this repo to `~/code/ian-stack`, makes your config in `~/my-config` from
the starter list, and runs `./install`. If something else is missing, it says
what and stops. It never uses sudo. At the end it lists what only you can do,
such as signing in. From then on your chats are saved and backed up on this
computer, and the Factory and Intake run in the background.

If you already have a config in a repo of your own, name it. For a private one,
sign in first with `gh auth login`:

```
curl -fsSL https://raw.githubusercontent.com/IanStacked/ian-stack/main/bootstrap.sh | sh -s -- YOU/YOUR-CONFIG
```

## Or step by step

This way you can read everything before it runs. Do this yourself, or give an
agent the link to this page and ask it to set up Ian Stack.

1. **Read the source.** Clone this repo into any folder except your home folder
   itself, because `~/ian-stack` is where the saved chats go. Read `install`,
   `connect/`, the add-ons on the starter list, and the code in `tools/`. If you're an agent, tell the person what it will
   do on their computer, from the code and not from this page: what it saves,
   what runs by itself, what agents can do, and what changes for them. Go on
   when they say yes.
2. **Get what it needs.** T3 Code, git, `gh`, `uv`, rsync, cron, Python 3.12 or
   newer, and Claude Code or Codex if you use Claude or ChatGPT. Sign in to
   each. On Linux, also run `loginctl enable-linger`, so it keeps running when
   you sign out.
3. **Make your config.** Create a folder such as `~/my-config`, copy
   `configs/starter/add-ons.txt` into it, and delete the lines you don't want.
4. **Install.** In this repo's folder, run `./install ~/my-config`. Every check
   should say `ok`.
5. **Choose models and try it.** Set the models for the Factory and Intake, as
   their READMEs say. [Which ones to pick](ADD-ONS.md#settings-outside-your-config)
   differs for the two. Then open T3 Code and start a chat marked **IS**, for Ian
   Stack. Ask it what it knows about working with you.

The setups you already had in T3 Code stay as they are. We call those Naked.

## Make it yours

Everything of yours goes in your config, and this repo stays as it is, so
updating is easy.

- **Turn something off:** delete its line and run `./install`.
- **Tell chats how you work:** they start with
  [my page](add-ons/working-together/page.md). Change it or write your own.
- **Update:** run `./install --update`. It gets the newest of everything here and
  in your config.
- **Remove it all:** run `./install --remove` in a terminal. Your chats and
  data stay.

[ADD-ONS.md](ADD-ONS.md) shows how to do each of these, how to keep T3 Code's
version, theme and settings in your config, and how to make your own add-ons.
[WHY.md](WHY.md) says why it's built this way.

[MIT license](LICENSE).

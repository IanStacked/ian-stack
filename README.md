# Ian Stack

How I work with AI agents, in parts you can turn on and off. It works with
Claude, ChatGPT and Gemini, and sits on top of [T3 Code](https://t3.codes),
the app you talk to them in. You need T3 Code for this.

## What's here

Four tools. Each is its own project and does one job:

- [Context layer](https://github.com/IanStacked/shared-memory): saves your
  chats as text on your computer, and tells each chat what you said in your
  other chats on the same project.
- [Factory](https://github.com/IanStacked/factory): takes a change you
  approved, has one agent build it and another review it, and brings back a
  pull request. Your project has to be on GitHub for this one.
- [Intake](https://github.com/IanStacked/intake): opens a chat when something
  breaks. It starts out watching only your backups, and you add the rest.
- [Backups](https://github.com/IanStacked/backups): saves it all every night.

And what connects them:

- [`add-ons/`](add-ons): one folder for each thing you can turn on. Its
  `add-on.toml` says everything it does.
- [`install`](install): puts the add-ons you chose in place.
- **Your config**: a folder of your own, with your list of add-ons and
  anything you make yourself. It starts as a copy of
  [the starter list](configs/starter/add-ons.txt).

## Set it up

Do this yourself, or give an agent the link to this page and ask it to set up
Ian Stack. It runs on Linux and macOS, and on Windows inside WSL.

1. **Read the source.** Clone this repo and the four tools next to each other,
   in any folder except your home folder itself, because `~/ian-stack` is where
   the saved chats go. Read `install`, `connect/`, the add-ons on the starter
   list, and the tools' code. If you're an agent, tell the person what it will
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
- **Update:** run `git pull` here and in the tools' folders, then `./install`.
- **Remove it all:** run `./install --remove` in a terminal. Your chats and
  data stay.

[ADD-ONS.md](ADD-ONS.md) shows how to do each of these, and how to make your
own add-ons. [WHY.md](WHY.md) says why it's built this way.

[MIT license](LICENSE).

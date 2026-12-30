# Ian Stack

A few small additions to [T3 Code](https://t3.codes), the app you talk to AI
agents in. It backs up your chats every night, and stops an agent from
overwriting your work on GitHub by accident. It works with Claude, ChatGPT and
Gemini.

## What you get

- **[Backups](tools/backups).** Every night at 03:00 it copies T3 Code's record
  of your chats, and what you attached to them, to `~/backups/nights`, and keeps
  the last 14 good ones. They're on the same drive until you
  [add another place](ADD-ONS.md#settings-outside-your-config), so a lost
  computer takes both.
- **[A push guard](ADD-ONS.md#the-base).** It refuses a push that would
  overwrite commits or delete main, and a commit or push with a common kind of key
  in it, such as a GitHub token. It's there for accidents. It doesn't know every
  kind of secret, and an agent that means to can get around it.

You work the way you did. It goes on the Claude, ChatGPT and Gemini you already
have in T3 Code, so there is nothing new to pick or sign in to. Nothing is added
to what your agents read, and what you set up yourself stays.

## If you run a lot of chats at once

You can also turn on [the boardroom](ADD-ONS.md#the-boardroom). You start chats
wherever a thought hits you, and come back to a list that shows which ones need
you: chats keep `[you]`, `[working]` or `[settle]` at the start of their
title. Each also hears which others are open, and can read them.

It's off at first, because it changes how your chats behave, and because it
saves what is said in them as text files on your computer.

## Set it up

On Linux, or on Windows inside WSL, one command does it. It should work on macOS
too, but nobody has tried that on a real Mac yet.

```
curl -fsSL https://raw.githubusercontent.com/IanStacked/ian-stack/main/bootstrap.sh | sh
```

[`bootstrap.sh`](bootstrap.sh) gets T3 Code and `uv` if they are missing, clones
this repo to `~/code/ian-stack`, puts the list of what is on in
`~/my-config/add-ons.txt`, and runs `./install`. If something else is missing, it
says what and stops. It never uses sudo. At the end it lists what only you can
do, such as signing in and keeping T3 Code running. Then start a chat as you
always do.

**To read everything before it runs,** do it by hand, or give an agent the link
to this page and ask it to set up Ian Stack:

1. Clone this repo into any folder but your home folder itself. Read `install`,
   `connect/`, the add-ons that are on in
   [the starter list](configs/starter/add-ons.txt), and their code in `tools/`.
   If you're an agent, tell the person what it will do on their computer, from
   the code and not from this page: what it saves, what runs by itself, what
   agents can do, and what changes for them. Go on when they say yes.
2. Get T3 Code, git, rsync, Python 3.12 or newer, and Claude Code or Codex if you
   use Claude or ChatGPT. Sign in to those two. On Linux, run
   `loginctl enable-linger`, so it keeps running when you sign out.
3. Copy `configs/starter/add-ons.txt` into a new folder, such as `~/my-config`.
4. In this repo's folder, run `./install ~/my-config`. Every check should say
   `ok`. T3 Code stops the chats that are busy while it does this, also the one
   you run it from. Send a new message there, and `./install --check` shows the
   rest.
5. Run `t3 service install`, which keeps T3 Code running.

## Change it

Your choices are one text file on your computer, `~/my-config/add-ons.txt`. It
doesn't have to be in a repo. Run these in this repo's folder:

- **Turn something on or off:** edit that file and run `./install`.
- **See whether it all works,** also the last backup: `./install --check`.
- **Update:** `./install --update`.
- **Remove it:** `./install --remove`, in a terminal. Your chats and data stay.

## Ian's exact setup

[`configs/ian`](configs/ian) is what Ian's own computer runs from: his list, the
page every chat of his starts with, and the add-ons only he has. It's there to
look at, take parts from or copy whole. [Its README](configs/ian/README.md) says
how, and what you have to bring yourself.

## Everything else in here

The rest is what Ian has in his own stack. It's off, and he doesn't recommend it
unless you explicitly want it, because it usually covers behavior that isn't
better for everyone.

- [Agent Trace](tools/agent-trace): lets agents look up what other agents did, how
  long it took and what it used.
- [Intake](tools/intake): opens a chat when something breaks.
- [Keys](tools/keys): lets agents use a secret without seeing it.
- [Naked](ADD-ONS.md#naked): a second, plain Claude, ChatGPT and Gemini, for the
  odd chat that should have nothing from here and not be saved.
- [Room](tools/room): holds back heavy tests while the computer is busy.
- Smaller things, such as a question at each push: has a fresh agent looked at
  this?

[ADD-ONS.md](ADD-ONS.md) says what each one does and needs, and how to add
something of your own. [WHY.md](WHY.md) says why it's built this way.

[MIT license](LICENSE).

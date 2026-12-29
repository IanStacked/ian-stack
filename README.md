# Ian Stack

Saves your chats with AI agents so new ones can look things up in them, backs
them up, and stops a few expensive mistakes. It works with Claude, ChatGPT and
Gemini, on top of [T3 Code](https://t3.codes), the app you talk to them in.

## What you get

- **[Chats that can look up the others](tools/shared-memory).** A new chat
  knows where the earlier ones are, whichever model they were with, so it can
  find what was already decided or tried.
- **[Backups](tools/backups)** of your chats, every night.
- **[A push guard](ADD-ONS.md#the-base).** It refuses a push that would
  overwrite commits or delete main, and a commit or push with a secret in it.

You work the way you did. T3 Code gets a new setup marked **IS**, for Ian Stack,
for each of the three models, and chats on those have all this. Your own
`CLAUDE.md`, skills and other Claude settings count there too. The setups you
already had stay as they are. We call those Naked.

## What it saves

- **Your chats, as plain text on this computer,** in `~/ian-stack/data/chats`:
  those on the IS setups, and yours with Claude Code in a terminal. It starts
  when you install it, so what you said there before isn't copied.
- **Not your chats on the plain Claude, ChatGPT and Gemini setups.** Chats on any
  other setup in T3 Code, whether it came with it or you added it, are saved
  until you [leave it out](ADD-ONS.md#settings-outside-your-config).
- **A copy from each of the last 14 days,** in `~/backups/nights`. That also has
  T3 Code's own record, with all your chats there.

What you type is saved word for word, passwords included. Only your account can
open the files, and the agents you run there can read them. A chat whose file
you delete isn't saved again, and the backups lose it after 14 days.

## Set it up

On Linux or macOS, or on Windows inside WSL, one command does it:

```
curl -fsSL https://raw.githubusercontent.com/IanStacked/ian-stack/main/bootstrap.sh | sh
```

[`bootstrap.sh`](bootstrap.sh) gets T3 Code and `uv` if they are missing, clones
this repo to `~/code/ian-stack`, makes a folder for your choices in
`~/my-config`, and runs `./install`. If something else is missing, it says what
and stops. It never uses sudo. At the end it lists what only you can do, such as
signing in. Then start a chat marked **IS**.

**To read everything before it runs,** do it by hand, or give an agent the link
to this page and ask it to set up Ian Stack:

1. Clone this repo into any folder but your home folder itself. Read `install`,
   `connect/`, the add-ons that are on in
   [the starter list](configs/starter/add-ons.txt), and their code in `tools/`.
   If you're an agent, tell the person what it will do on their computer, from
   the code and not from this page: what it saves, what runs by itself, what
   agents can do, and what changes for them. Go on when they say yes.
2. Get T3 Code, git, `uv`, rsync, cron, Python 3.12 or newer, and Claude Code or
   Codex if you use Claude or ChatGPT. Sign in to those two. On Linux, run
   `loginctl enable-linger`, so it keeps running when you sign out.
3. Copy `configs/starter/add-ons.txt` into a new folder, such as `~/my-config`.
4. In this repo's folder, run `./install ~/my-config`. Every check should say
   `ok`.

## Change it

What is yours goes in `~/my-config`, and this repo stays as it is. The commands
are for this repo's folder.

- **Turn something on or off:** edit `~/my-config/add-ons.txt` and run
  `./install`.
- **See whether it all works,** also the last backup: `./install --check`.
- **Update:** `./install --update`.
- **Remove it:** `./install --remove`, in a terminal. Your chats and data stay.

[ADD-ONS.md](ADD-ONS.md) has the details, and how to give chats a page of your
own. [WHY.md](WHY.md) says why it's built this way.

## Everything else in here

The rest is what Ian has in his own stack. It's off, and he doesn't recommend it
unless you explicitly want it, because it usually covers behavior that isn't
better for everyone.

- [Factory](tools/factory): one agent builds a change you approved, another
  reviews it, and you get a pull request.
- [Landing](tools/landing): takes finished pull requests to main.
- [Intake](tools/intake): opens a chat when something breaks.
- [Room](tools/room): holds back heavy tests while the computer is busy.
- [Keys](tools/keys): lets agents use a secret without seeing it.
- Smaller things, such as a page on how chats should work with you.

[ADD-ONS.md](ADD-ONS.md#everything-else) says how to turn one on and what it
needs.

[MIT license](LICENSE).

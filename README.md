# Ian Stack

Ian Stack makes your AI agents work with you as one team, whether you use Claude, ChatGPT, Gemini or all three.

- **They know what you said.** Each chat hears what you said in your other chats on the same project, in your own words.
- **You decide, and it gets built.** Say yes to a change, and it comes back as a pull request, built by one agent and reviewed by a fresh one, while you keep talking.
- **Trouble gets looked at while you're away.** When something breaks, a chat opens and an agent looks for the cause.
- **Nothing is lost.** Your chats are saved as plain text on your computer, and backed up every night.

**It sits on top of [T3 Code](https://t3.codes)**, the app you talk to agents in. It needs T3 Code and doesn't replace it. It runs on Linux and macOS, and on Windows through WSL.

## Set it up

Paste this to an agent on your computer, such as Claude Code or Codex:

```
Read https://github.com/IanStacked/ian-stack/blob/main/SETUP.md and set up Ian Stack for me.
```

It tells you what gets saved and what changes before it installs anything. One command takes it all out again.

## How it fits together

1. You open a chat in T3 Code with one of the three new setups, called **IS** for Ian Stack: Claude, ChatGPT or Gemini.
2. The chat starts with a few short pages, such as how to work with you. With each message comes the **check-in**: what you said in your other chats on that project since the last one.
3. When you approve a piece of work, the chat hands it to the Factory. The Factory's builder and reviewer get the conversation, and the first page too.
4. The chat hears when the work is stuck, when the pull request is ready, and how the merge went. You decide on the merge.
5. When a backup fails, or anything else you have Intake look for, Intake opens a chat about it. That chat finds the cause, and a fix goes the same way as any other work.
6. Backups copies it all every night.

**Naked** is our name for the plain setups T3 Code already had, the ones you use today. They stay as they are, for seeing how a model behaves on its own. Their T3 Code chats get none of the above, and aren't saved or passed on to other chats. They are still in T3 Code's own history and its backup. The Factory runs its agents on them and adds what each one needs.

Everything can be read without a website: saved chats are text files in `~/ian-stack/data/chats`, and `factory show`, `~/code/intake/intake.py show` and `~/code/backups/backups.py status` print the rest.

## The pieces

Each tool is its own repo and works without the others. This repo holds what connects them, as add-ons.

| Piece | Repo | What it does |
| --- | --- | --- |
| **Context layer** | [shared-memory](https://github.com/IanStacked/shared-memory) | Saves your chats as plain text, and tells each chat what you said in your other chats on the same project |
| **Intake** | [intake](https://github.com/IanStacked/intake) | Opens a chat when something breaks, and sends one line to the phone |
| **Factory** | [factory](https://github.com/IanStacked/factory) | Takes an approved request to a pull request that's ready to merge: one agent builds, a fresh one reviews |
| **Backups** | [backups](https://github.com/IanStacked/backups) | Saves the chats and records every night, and restores them |
| **Ian Stack** | this one | The base, the add-ons, a starter config, and one command that puts a config in place |

T3 Code is made by others and is the front end for all of this. [Why it is built this way](WHY.md) explains the choices.

## The add-ons

Everything that changes what an agent is told, or that acts on its own, is an **add-on**: a folder in [`add-ons/`](add-ons) that does one thing. Its `add-on.toml` says everything it does. Under them is **the base**, which connects the three models to T3 Code and has no opinions. **A config** is a list of add-ons, and [the starter](configs/starter/add-ons.txt) is one. To turn something off, delete its line and run `./install`.

| Add-on | What it does |
| --- | --- |
| `working-together` | How Ian recommends working with agents, and patterns they fall into. The Factory's agents read it too |
| `factory` | Installs the Factory, keeps it running, and tells chats about it |
| `context-layer` | Saves the chats every minute, runs the check-in, and tells chats where the saved ones are. Keeps the Naked setups out of both |
| `chat-title` | Shows a chat its own title with each message, so it keeps the tag at the start right: `[you]` needs you, `[working]` is busy, `[settle]` is finished |
| `push-guard` | Refuses a push that overwrites commits or deletes main, and a commit or push with a secret |
| `closed-to-other-chats` | A Claude chat refuses messages from other Claude sessions |
| `keep-transcripts` | Claude keeps its own transcripts for ten years |
| `backups` | Saves the chats and records every night |
| `intake` | Runs Intake every minute |
| `backups-late` | Intake looks for backups that are late or failed |
| `phone` | One line to the phone when Intake opens a chat. Off in the starter, because it needs a Telegram bot |

[Make it yours](ADD-ONS.md) has the rest: your own pages, config and add-ons, updating, removing, how `install` works, and restoring a computer.

## Principles

What makes something fit in this stack. How to work with agents is separate, in one page: [working together](add-ons/working-together/page.md). It is how Ian, who made this, recommends doing it. Keep it, edit it, or replace it with [your own](ADD-ONS.md#your-own-pages).

1. **One job each.** Every piece is its own repo and works without the others.
2. **Easy to make yours.** Each piece has one obvious place to add your own: a page, a number, a wake-up. In this repo that is an add-on.
3. **Any model, any repo.** Nothing gets special handling for one of them.
4. **One chat is home for a task.** It sees the work through to the end, together with the Factory.
5. **An open chat means something.** What's finished gets out of the way.

## License

[MIT](LICENSE). Use it and build on it, and keep the notice that says where it came from.

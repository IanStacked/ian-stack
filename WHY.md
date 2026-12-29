# Why Ian Stack is built this way

What each piece does is in the [README](README.md). This is why it is that way, so you don't have to work it out again.

## It sits on top of T3 Code

[T3 Code](https://t3.codes) is the app you talk to agents in, and Ian Stack needs it. It doesn't replace T3 Code or compete with it. Some of the tools here, such as Backups, can also be used on their own.

Ian Stack uses what T3 Code does well and adds what goes around the chats: what they are told, what they know of each other, and who notices when something breaks. Intake opens its chats in T3 Code.

**To see everything T3 Code can do, with Ian Stack on top, look at T3 Code itself before you build anything new:** [its own site and docs](https://t3.codes), or the live tools it gives agents.

## The base is small

A new person gets two add-ons: backups and the push guard. They help from the first day, and nobody has to work differently for them.

The starter once turned on almost everything, and a new chat began with over a thousand words of instructions about how Ian works. Then Ian cut his own stack down too. So the rest is off. Most of it changes how a person works, or solves a problem that most people don't have. It stays in the same list, because then turning it on is one line, and Ian uses the same parts as everybody else.

## What Ian stopped using

Ian's stack grew for months, and most of what was added was meant to make agents work better: pages of advice, a fixed way to build and review, a line for merging. In December 2026 he took most of that out.

- **[The Factory](tools/factory)** had one agent build a change and another review it. The review was worth it: in 57 of 117 builds it found something real, mostly in the bigger changes. But a chat can start agents for that itself. What stays is a question at each push, `fresh-review`.
- **[Landing](tools/landing)** checked finished changes together before they went to main. It never caught two that clashed. Now a chat merges its own change, once the project's `./check` passes with the newest main in it.
- **Eleven pages, about 2,200 words,** became one of about 470.

What makes agents do better work is mostly in the project: a check or a real test that can tell them they are wrong. That belongs there, and not here.

## T3 Code has the scheduler

There is no scheduler here, because T3 Code has one. Which to use:

| You want | Use |
| --- | --- |
| An agent to do something at set times, once later, or when another service calls a link | T3 Code's scheduled tasks |
| Something looked at every minute, and a chat only when it is wrong | Intake. The looking is a small script, so no agent runs while all is well |
| A page, a check or a program of your own that keeps running | An add-on in your config |

## Room looks at the computer, not at the test

Browser tests took turns, one at a time, because some failed falsely on a busy computer. On December 27, 2026, eleven runs waited in that line while the computer was mostly idle.

Any fixed number of slots, or a guess at what a test needs, is wrong again with the next test. How busy the computer is right now can be measured, and it is the same measure for every test. So the next one starts while that is low, and the newest is stopped when it stays too high.

Two things from an earlier system of Ian's shaped it:

- **It counts how much of all processors is in use,** not how long work waits for one. That went up when a test kept to a few processors and queued behind itself, with most of the others idle.
- **It stops a test and never freezes it.** A game runs on real time, so one that was frozen would fail when nothing is broken.

## Keys stops accidents, and says so

Chats don't share keys, so every chat that published something asked Ian for a Cloudflare token again. An earlier system of Ian's had solved half of it: it made narrow keys by itself and kept them in Bitwarden. But using one was left to each project, and each had a script of its own that loaded every secret to get at one.

So Keys is mostly the other half: one command gets one key. It has no service, no queue and no timer, which the earlier one had, because nothing here needs them.

It isn't a wall. Agents run under your account, so whatever Keys can open, they can too. A separate user account would change that, and Ian chose to start without one, because these keys can be cancelled and made again.

## Memory is plain text

Each model's own memory works only for that model, and it is the model that chooses what to keep. Here chats are saved word for word, whichever model it was with, as text files on your computer that you can read, search and delete.

A chat starts with where those files are and why they are worth a look, and looks for itself. Nothing sums them up for it, because a summary can be wrong and the next chat would build on it.

T3 Code can search its own chats, and for most people that is enough, so this is off until you turn it on. Files have two things more: a plain text search finds every mention, and Claude Code chats from outside T3 Code are there too.

Two earlier versions did more. One had a lookup tool with a word index. It went: agents can already search text files. The other pasted what you had said in your other chats on the project into each message. Most of Ian's chats open in a folder of their own, so it almost never had anything to paste, and agents were already looking through the saved chats themselves.

## It goes on the setups you already have

Ian Stack once put three setups of its own in T3 Code, marked IS, next to the Claude, ChatGPT and Gemini that were there. That made sense when chats got pages of instructions, because the plain ones showed what a model does without them. But everybody had to learn which one to pick, and a chat on the wrong one had no push guard and didn't say so. Now that the base adds nothing to what an agent reads, there is one of each.

Naked is Ian's name for a plain one. He still uses them, for chats that should stay out of the saved ones and to see whether an add-on helps. So [`naked`](ADD-ONS.md#naked) is an add-on, for who wants that too.

## Light tools and add-ons, not one big one

The context layer, the Factory, Landing, Room, Intake, Backups and Keys each do one job and work without the others. You can take one, understand all of it, and leave the rest. A test refuses code in one that imports from another. What connects them is add-ons, so turning something off is deleting a line. The installer once had all of it built in, and then the only choice was everything or nothing. Most of them are off [until you turn them on](#the-base-is-small).

Four of them were once repos next to this one. That kept them apart, but one change to how they work together took several pull requests, the Factory saw only a part of it each time, and everybody had five repos to clone and update. In one repo, a change is one pull request, and the test does the keeping apart.

It stays small on purpose. A new tool has to be for something people keep running into, and that T3 Code or an add-on can't already do. What only you need goes in your own config.

## Principles

What makes something fit in this stack.

1. **One job each.** Every piece has its own folder and works without the others.
2. **Easy to make yours.** Each piece has one obvious place to add your own: a page, a number, a wake-up. In this repo that is an add-on.
3. **Any model, any repo.** Nothing gets special handling for one of them.
4. **One chat is home for a task.** It sees the work through to the end.
5. **An open chat means something.** What's finished gets out of the way.

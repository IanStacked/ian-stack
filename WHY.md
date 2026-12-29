# Why Ian Stack is built this way

What each piece does is in the [README](README.md). This is why it is that way, so you don't have to work it out again.

## It sits on top of T3 Code

[T3 Code](https://t3.codes) is the app you talk to agents in, and Ian Stack needs it. It doesn't replace T3 Code or compete with it. Some of the tools here, such as Backups, can also be used on their own.

Ian Stack uses what T3 Code does well and adds what goes around the chats: what they are told, what they know of each other, and who notices when something breaks. Intake opens its chats in T3 Code.

**To see everything T3 Code can do, with Ian Stack on top, look at T3 Code itself before you build anything new:** [its own site and docs](https://t3.codes), or the live tools it gives agents.

## The base is small

A new person gets two add-ons: backups and the push guard. They help from the first day, and nobody has to work differently for them.

The rest is off. Most of it changes how a person works, or solves a problem that most people don't have. It stays in the same list, because then turning it on is one line, and Ian uses the same parts as everybody else.

What makes agents do better work is mostly in the project: a check or a real test that can tell them they are wrong. That belongs there, and not here.

## T3 Code has the scheduler

There is no scheduler here, because T3 Code has one. Which to use:

| You want | Use |
| --- | --- |
| An agent to do something at set times, once later, or when another service calls a link | T3 Code's scheduled tasks |
| Something looked at every minute, and a chat only when it is wrong | Intake. The looking is a small script, so no agent runs while all is well |
| A page, a check or a program of your own that keeps running | An add-on in your config |

## Room looks at the computer, not at the test

Any fixed number of slots, or a guess at what a test needs, is wrong again with the next test: tests wait in line while the computer is idle, or fail falsely because it is too busy. How busy the computer is right now can be measured, and it is the same measure for every test. So the next one starts while that is low, and the newest is stopped when it stays too high.

- **It counts how much of all processors is in use,** not how long work waits for one. That goes up when a test keeps to a few processors and queues behind itself, with most of the others idle.
- **It stops a test and never freezes it.** A game runs on real time, so one that was frozen would fail when nothing is broken.

## Keys stops accidents, and says so

Chats don't share keys, so without this every chat that publishes something has to ask you for one. With it, one command gets one key, and not every secret you have. It has no service, no queue and no timer, because nothing here needs them.

It isn't a wall. Agents run under your account, so whatever Keys can open, they can too. A separate user account would change that, but these keys can be cancelled and made again, so it isn't worth the trouble.

## Memory is plain text

Each model's own memory works only for that model, and it is the model that chooses what to keep. Here chats are saved word for word, whichever model it was with, as text files on your computer that you can read, search and delete.

A chat starts with where those files are and why they are worth a look, and looks for itself. Nothing sums them up for it, because a summary can be wrong and the next chat would build on it.

T3 Code can search its own chats, and for most people that is enough, so this is off until you turn it on. Files have two things more: a plain text search finds every mention, and Claude Code chats from outside T3 Code are there too.

There is no lookup tool, because agents can already search text files.

## It goes on the setups you already have

There is one Claude, one ChatGPT and one Gemini to pick from, so nobody starts a chat on one without the push guard by mistake. That works because the base adds nothing to what an agent reads.

Naked is Ian's name for a plain one, for chats that should stay out of the saved ones and to see whether an add-on helps. [`naked`](ADD-ONS.md#naked) is an add-on, for who wants that too.

## Light tools and add-ons, not one big one

The context layer, Room, Intake, Backups and Keys each do one job and work without the others. You can take one, understand all of it, and leave the rest. A test refuses code in one that imports from another. What connects them is add-ons, so turning something off is deleting a line. Most of them are off [until you turn them on](#the-base-is-small).

They are in one repo, so there is one thing to clone and update, and a change to how they work together is one pull request.

It stays small on purpose. A new tool has to be for something people keep running into, and that T3 Code or an add-on can't already do. What only you need goes in your own config.

## Principles

What makes something fit in this stack.

1. **One job each.** Every piece has its own folder and works without the others.
2. **Easy to make yours.** Each piece has one obvious place to add your own: a page, a number, a wake-up. In this repo that is an add-on.
3. **Any model, any repo.** Nothing gets special handling for one of them.
4. **One chat is home for a task.** It sees the work through to the end.
5. **An open chat means something.** What's finished gets out of the way.

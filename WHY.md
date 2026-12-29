# Why Ian Stack is built this way

What each piece does is in the [README](README.md). This is why it is that way, so you don't have to work it out again.

## It sits on top of T3 Code

[T3 Code](https://t3.codes) is the app you talk to agents in, and Ian Stack needs it. It doesn't replace T3 Code or compete with it. Some of the tools here, such as Backups, can also be used on their own.

Ian Stack uses what T3 Code does well and adds what goes around the chats: what they are told, what they know of each other, how approved work gets built and reviewed, and who notices when something breaks. If you turn it on, the Factory covers some of the same ground, for [the reasons below](#why-not-t3-codes-own-subagents). It runs its agents as T3 Code chats, and Intake opens its chats there.

**To see everything T3 Code can do, with Ian Stack on top, look at T3 Code itself before you build anything new:** [its own site and docs](https://t3.codes), or the live tools it gives agents.

## The base is small

A new person gets three add-ons: the context layer, backups and the push guard. They help from the first day, and nobody has to work differently for them.

The starter once turned on almost everything, and a new chat began with over a thousand words of instructions: wait for a yes, hand building to the Factory, keep the title right. That is how Ian works. Somebody who only wants their chats to remember things shouldn't have to take that on, or read about it first.

So the rest is off. Most of it changes how a person works, or solves a problem that most people don't have. It stays in the same list, because then turning it on is one line, and Ian uses the same parts as everybody else.

## T3 Code has the scheduler

There is no scheduler here, because T3 Code has one. Which to use:

| You want | Use |
| --- | --- |
| An agent to do something at set times, once later, or when another service calls a link | T3 Code's scheduled tasks |
| Something looked at every minute, and a chat only when it is wrong | Intake. The looking is a small script, so no agent runs while all is well |
| A page, a check or a program of your own that keeps running | An add-on in your config |

## Building happens in the Factory, not in the chat

A chat is where you think and decide. If it also writes the code, that fills up with building, and the agent that made the change is the one judging it.

So the chat hands over what you agreed. A builder works in its own copy of the project, where it can't get in the way of yours, and gets your own words too, not only a summary of them. Then a reviewer that had no part in the building looks at the change.

The reviewer advises, and the chat decides. It used to be that a change went back to the builder until a reviewer passed it. Now the chat that knows what you wanted chooses what is worth fixing, and the pull request shows what was left alone. You decide on the merge.

### Why not T3 Code's own subagents?

They are good, and for research or a quick second opinion a chat should just use them. They run in parallel, on any model, each in its own copy of the project if the chat asks for that. One can review what another built, and T3 Code can watch a pull request and wake the chat until it is merged.

But the chat has to arrange all of that each time, and to remember to. In the Factory it is fixed:

- **The builder and the reviewer get your own words.** A subagent starts from what the chat writes for it, so what the chat got wrong or left out is lost. The Factory's agents get what you wrote in the chat and where to read the rest, and are told that your words count over the chat's brief.
- **The project's tests and a fresh review happen every time,** for every change, before there is a pull request.
- **What the reviewer found and the chat left alone is on the pull request,** so you see it before you merge.
- **It keeps watching after the merge,** until the checks that run then are done, such as a deploy. T3 Code's own watching ends at the merge.

You could build much of this yourself as a T3 Code workflow. The Factory is that, made already.

Two things from Ian's own use decided it. Several builds can go on at once without filling the chat where the deciding happens. And in a look at 19 merged tasks on December 25, 2026, the fresh reviewer had caught something the builder missed in 13.

## Landing moves main, and agents don't

On December 27, 2026, several chats each had several changes finished, and each chat had to work out by itself when to merge, in what order, and what to do when main had moved. Two changes to this repo that each passed their own tests went in within minutes, and together they broke main.

So agents make changes, find out what is wrong and fix it, and everything mechanical belongs to the Factory and Landing. A chat says once that a change should go in. What it hears next is that it landed, or what broke.

Uber does the same, and so does Bors, the merge bot that Rust used: check the exact combination that main will become, and only then move main. An earlier system of Ian's did it too. Three things from there shaped this one:

- **Everything waiting is checked together.** When it went one at a time, each change was checked again whenever main moved, and once nothing landed for almost seven hours.
- **It only lands.** Nearly every fix the earlier one needed was for something else it had taken on, such as approvals and deploys.
- **A jam has to be heard.** Those seven hours were long because nobody was told.

The line is a label on GitHub, and no other record of it is kept. So Landing works for any pull request, and after a crash nothing can disagree with GitHub. It sends a change back by taking the label off, so a later push never lands without somebody saying so again.

GitHub has a merge queue of its own, but not for repos that belong to a person instead of an organization.

## Room looks at the computer, not at the test

Browser tests took turns, one at a time, because some failed falsely on a busy computer. On December 27, 2026, eleven runs waited in that line while the computer was mostly idle, and Landing was one of them, so nothing landed in any project.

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

Two earlier versions did more. One had a lookup tool with a word index. It went: agents can already search text files. The other pasted what you had said in your other chats on the project into each message. Most of Ian's chats open in a folder of their own, so it almost never had anything to paste, and agents were already looking through the saved chats themselves.

## Naked setups stay separate

Naked is our name for T3 Code's plain Claude, ChatGPT and Gemini setups, with nothing from here. They let you see what a model does by itself, so you can tell whether an add-on helps. That only works if nothing leaks in either direction, so they get no pages and no check-in, and their chats aren't saved with the others. Chats on any other setup in T3 Code are saved until you [leave it out](ADD-ONS.md#settings-outside-your-config).

## Light tools and add-ons, not one big one

The context layer, the Factory, Landing, Room, Intake, Backups and Keys each do one job and work without the others. You can take one, understand all of it, and leave the rest. A test refuses code in one that imports from another. What connects them is add-ons, so turning something off is deleting a line. The installer once had all of it built in, and then the only choice was everything or nothing. Most of them are off [until you turn them on](#the-base-is-small).

The first four were once repos next to this one. That kept them apart, but one change to how they work together took several pull requests, the Factory saw only a part of it each time, and everybody had five repos to clone and update. In one repo, a change is one pull request, and the test does the keeping apart.

It stays small on purpose. A new tool has to be for something people keep running into, and that T3 Code or an add-on can't already do. What only you need goes in your own config.

## Principles

What makes something fit in this stack. How to work with agents is a page of its own: [working together](add-ons/working-together/page.md).

1. **One job each.** Every piece has its own folder and works without the others.
2. **Easy to make yours.** Each piece has one obvious place to add your own: a page, a number, a wake-up. In this repo that is an add-on.
3. **Any model, any repo.** Nothing gets special handling for one of them.
4. **One chat is home for a task.** It sees the work through to the end, together with the Factory.
5. **An open chat means something.** What's finished gets out of the way.

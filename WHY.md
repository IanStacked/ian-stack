# Why Ian Stack is built this way

What each piece does is in the [README](README.md). This is why it is that way, so you don't have to work it out again. If you are an agent setting this up for someone, treat these as choices already made, and spend the person's time on what is theirs to choose.

## It sits on top of T3 Code

[T3 Code](https://t3.codes) is the app you talk to agents in, and Ian Stack needs it. It doesn't replace T3 Code or compete with it. Some of the tools here, such as Backups, can also be used on their own.

Ian Stack doesn't build again what T3 Code already does. It adds what goes around the chats: what they are told, what they know of each other, how approved work gets built and reviewed, and who notices when something breaks. The Factory runs its agents as T3 Code chats, and Intake opens its chats there.

**To see everything T3 Code can do, with Ian Stack on top, look at T3 Code itself before you build anything new:** [its own site and docs](https://t3.codes), or the live tools it gives agents.

## T3 Code has the scheduler

There is no scheduler here, because T3 Code has one. Which to use:

| You want | Use |
| --- | --- |
| An agent to do something at set times, once later, or when another service calls a link | T3 Code's scheduled tasks |
| Something looked at every minute, and a chat only when it is wrong | Intake. The looking is a small script, so no agent runs while all is well |
| A page, a check or a program of your own that keeps running | An add-on in your config |

## Building happens in the Factory, not in the chat

A chat is where you think and decide. If it also writes the code, that fills up with building, and the agent that made the change is the one judging it.

So the chat hands over what you agreed. A builder works in its own copy of the project, where it can't get in the way of yours, and gets your conversation too, not only a summary of it. Then a reviewer that had no part in the building looks at the change.

The reviewer advises, and the chat decides. It used to be that a change went back to the builder until a reviewer passed it. Now the chat that knows what you wanted chooses what is worth fixing, and the pull request shows what was left alone. You decide on the merge.

## Memory is plain text

Each model's own memory works only for that model, and it is the model that chooses what to keep. Here every chat is saved word for word, whichever model it was with, as text files on your computer that you can read, search and delete.

With each message, the check-in tells a chat what you said in your other chats on the project. Those are your own words. No model sums them up, because a summary can be wrong and the next chat would build on it. An earlier version had a lookup tool with a word index. It went: agents can already search text files.

## Naked setups stay separate

They are the plain models, with nothing from here. They let you see what a model does by itself, so you can tell whether an add-on helps. That only works if nothing leaks in either direction, so they get no pages and no check-in, and their chats aren't saved with the others.

## Four light tools and add-ons, not one big one

The context layer, the Factory, Intake and Backups each do one job and work without the others. You can take one, understand all of it, and leave the rest. What connects them is add-ons, so turning something off is deleting a line. The installer once had all of it built in, and then the only choice was everything or nothing.

It stays small on purpose. A new tool has to be for something people keep running into, and that T3 Code or an add-on can't already do. What only you need goes in your own config.

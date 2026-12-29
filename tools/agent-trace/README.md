# Agent Trace

A record of what agents did in your T3 Code chats: every command and tool call, in order, with how long each took when that was recorded, and the tokens each request used. It is a command for agents to read with. There is no page.

You ask a chat something like "what did the bakery chats do last night, and where did they get stuck?" or "which chats used the most tokens this week?", and it looks here.

```sh
agent-trace                    # recent chats
agent-trace <id>               # one of them in full
agent-trace <id> <number>      # one command, uncut
agent-trace --hours 168 --json # everything in a week, as JSON lines
```

`agent-trace --help` explains the output and what the numbers do and don't mean.

T3 Code gives agents a tool to read one chat's activity too, with the messages and what commands printed. Agent Trace is for looking across chats, and for time and tokens.

## Install

Turn on the add-on [`agent-trace`](../../ADD-ONS.md#everything-else). Without Ian Stack, `uv tool install .` in this folder does it. It needs Python 3.11 and no packages.

## Questions across chats

They are a filter over the JSON lines. This lists the chats of a week by tokens, most first:

```sh
agent-trace --hours 168 --json | jq -r 'select(.line=="chat") | [.tokens.total, .tokens.complete, .name] | @tsv' | sort -rn
```

**Tokens are not prices.** Most of a total is usually the agent re-reading its own conversation, which costs far less per token than new text. So compare the parts, not only the totals. A `+` after a total (`"complete": false` in JSON) means it is known to leave something out, such as an agent started as a T3 thread of its own. A count nobody recorded shows as `?` or null, never as 0.

## What it reads

It opens T3 Code's store read-only, and keeps nothing of its own. The store belongs to T3 Code, so an update there can break it.

It goes back as far as that store does. These chats stay out, and that is settled before any activity is read:

- **Those on a setup you leave out,** even once. The list is `~/.config/shared-memory/leave-out`, the same one that keeps chats out of [the saved chats](../shared-memory/README.md#deleting-and-leaving-out).
- **Those on a setup that T3 Code no longer has,** because it may have been a private one.
- Deleted ones.

Another chat can name one of these, for example when it started it. Its id and title show as `[hidden]` there. An earlier title, or one under 12 characters, can still show inside a command.

This keeps them out of Agent Trace. It is no wall: an agent that opens T3 Code's store itself can find them.

## Commands can hold secrets

What looks like a key, token or password is replaced with `[hidden]` everywhere, the uncut view included. That goes by the short list in `SECRETS` and **does not catch everything**.

Message bodies, reasoning and command output are never printed. In tool inputs, the fields named in `MESSAGES`, titles included, show only their length. A message written inside a command, such as a commit message, is part of the command and shows.

# Factory

Takes a request to a pull request that is ready to merge.

Works with any model and in any repo. Our own checks run on our side, and anything a repo or GitHub adds is extra.

## How it works

1. A chat hands over a request with `factory start`. It is saved in the person's words.
2. One agent, the builder, works on it in its own copy of the project, on its own branch.
3. The Factory runs the project's own tests there. The builder says which command that is, unless the request came with one.
4. A fresh agent, the reviewer, gets the request, the change and the test results, and answers pass or a list of problems. Problems go back to the builder, and a new reviewer looks at the next result. After five reviews in a row with problems, the chat that asked is told.
5. The Factory pushes the branch and opens the pull request. A failing test is not hidden: the reviewer weighs it, and the pull request shows it.
6. It looks at the pull request every minute. Comments, failed checks and conflicts go to the builder, and what comes back goes through steps 3 and 4 again before it is pushed. Commits somebody else pushed to the branch meanwhile are merged in, tested and reviewed first. This lasts until the pull request is merged or closed. The Factory doesn't merge.

A question from the builder goes to the chat that asked for the work, and that task waits. So does anything that stops a task three times in a row, such as a failed push. Other tasks keep going.

Comments from people without access to the repo are saved but not given to the builder, because on a public repo anybody can write one.

## Room on the computer

A builder's turn, a review and a test run are the steps that take real memory and processors.

1. Before each step, the Factory checks for room. If there is none, the step waits. Steps start one at a time, ten seconds apart, with work underway going first.
2. An agent that has started finishes its turn. The Factory never reaches inside one, so every model is treated the same.
3. When memory gets low, nothing new starts, and the Factory's own test runs are paused, newest first. They resume when there is room. The oldest step always keeps running, so something always finishes.

Room means more than 25% of memory free and processors less than 90% busy over the last second, whoever is using them. Low means less than 10% of memory free. The numbers are at the top of `room.py`, and are guesses to tune on real runs. Agent Trace shows what is waiting or paused, and what for.

The limit: agents already running can still use more memory than expected, and the Factory then only holds back new work and pauses its test runs. A paused test run keeps its memory until Linux moves it to swap, so pausing needs swap.

After a restart, a task first stops its old test run and lets an agent that is still at work finish its turn. Only then does anything new start on it.

## Run it

It needs Linux with systemd, Python 3.11, git, the GitHub command line signed in, and T3 Code running. It uses no other packages.

```
uv tool install .
factory run
```

`factory run` works on the tasks and shows Agent Trace at http://127.0.0.1:3790: every task, every step of it, and the pull requests that skipped the Factory. If it stops, running it again carries on from the last saved step.

```
factory models
factory start --builder claudeAgent:claude-opus-5-6 --reviewer codex:gpt-6.2-sol "the request"
factory show
factory show <task>
factory answer <task> "the answer"
```

The builder and the reviewer can each be any model T3 Code offers. Both are ordinary T3 Code threads, so they can be opened there too.

Everything is saved in `~/.local/share/factory`, or the folder in `FACTORY_HOME`.

## Add-ons

An add-on is an executable file in `~/.local/share/factory/addons`. There are two spots, named for their file:

- `question`: a question came up. What the add-on prints is the answer. With no add-on, or if it prints nothing, the question goes to the chat.
- `ready`: a pull request is ready to merge. With no add-on, it stops there.

Each gets the task as JSON on its input.

## The code

- `pipeline.py` is what happens to a task, one move at a time.
- `room.py` is when a step may run, and `computer.py` is everything that knows about Linux. A Mac would need its own version of that file.
- `store.py` is the record: a row per task and a row per step.
- `words.py` and `page.md` are what agents read, along with the command's help in `cli.py`.
- `t3.py` is everything that knows about T3 Code. Another front end is another file like it.
- `github.py` is git and GitHub, `addons.py` the two spots, `page.py` Agent Trace.

## Test

```
uv run --with pytest python -m pytest -q
```

GitHub runs them on every pull request, and again on main after each merge.

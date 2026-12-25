# Factory

Takes a request to a pull request that is ready to merge.

Works with any model and in any repo. Our own checks run on our side, and anything a repo or GitHub adds is extra.

## How it works

1. A chat hands over a request with `factory start`. It is saved in the person's words.
2. One agent, the builder, works on it in its own copy of the project, on its own branch.
3. The Factory runs the project's own tests there. The builder says which command that is, unless the request came with one.
4. A fresh agent, the reviewer, gets the request, the change, the test results and the earlier reviews of the change, and answers pass or a list of problems. Something is a problem if it breaks in normal use, isn't safe, doesn't match the request, or is bigger or more complicated than the request needs. Anything else goes in the review's summary and doesn't hold up the change. Problems go back to the builder, and a new reviewer looks at the next result. After three reviews in a row with problems, the chat that asked is told.
5. The Factory pushes the branch and opens the pull request. A failing test is not hidden: the reviewer weighs it, and the pull request shows it.
6. It looks at the pull request every minute. Comments, failed checks and conflicts go to the builder, and what comes back goes through steps 3 and 4 again before it is pushed. Commits somebody else pushed to the branch meanwhile are merged in, tested and reviewed first. This lasts until the pull request is merged or closed.
7. The chat that asked is told when the pull request is ready to merge, once per commit, or when it is closed without merging. The Factory doesn't merge.
8. After the merge, it waits for the checks and commit statuses on the merge commit, which includes a publish or deploy that GitHub runs there. Then the chat is told that they passed, or which failed. If nothing starts within ten minutes, or something still runs after two hours, it is told that instead, and the task ends.

A question from the builder goes to the chat that asked for the work, and that task waits. So does anything that stops a task three times in a row, such as a failed push. Other tasks keep going.

Comments from people without access to the repo are saved but not given to the builder, because on a public repo anybody can write one.

## Your own pages

Markdown files (`.md`) in `~/.local/share/factory/pages` are given to every builder and every fresh reviewer, whichever model it is. They come whole, in order of file name, at the start of the agent's first message, with nothing added around them. The folder is read each time an agent starts, so an edited page counts from the next agent on, and Agent Trace shows what each one got.

The Factory comes with no pages. Without any, agents get only the Factory's own messages.

## The guard

A push from a builder's or a reviewer's copy of a project is refused if it would overwrite commits on any branch or delete the main branch. A commit or a push is refused if it adds a secret:

- a file named like one, such as `.env`, `*.pem`, `*.key` or `id_rsa`. `.env.example`, `.env.sample` and `.env.template` are fine.
- a line with a private key, or with what looks like a whole GitHub, Anthropic, OpenAI, AWS or live Stripe key.

A push is checked commit by commit, for the commits its remote doesn't have yet, so a secret that a later commit removes is still refused. The full lists are in `guard.sh`. Git itself does the refusing, so it is the same for every model and every project.

1. Before a commit or a push, git runs a small script called a hook. `factory run` puts the guard, `guard.sh`, in `~/.local/share/factory/hooks` under the name of every hook.
2. Before an agent starts, the Factory adds one entry to the project's `.git/config`. It tells git to use that folder in copies named the way T3 Code names the Factory's, such as `factory-54f14a-…`. It is there before the copy is, so the guard is on when the agent starts. The person's own checkout has another name, so git ignores the entry there.
3. After its own check, the guard runs the project's own hook, wherever the project keeps it. If that one refuses, git stops as usual.

The guard is for mistakes. `--no-verify` skips it, a main branch with a name other than `main` or `master` can be deleted, and a project that keeps separate git settings per checkout may not be covered. A checkout somebody names exactly like a Factory copy gets the guard too.

Tools that install hooks, such as `pre-commit install`, can't do so from inside a guarded copy; hooks installed in the person's own checkout run in the copies too.

## Room on the computer

A builder's turn, a review and a test run are the steps that take real memory and processors.

1. Before each step, the Factory checks for room. If there is none, the step waits. Steps start one at a time, ten seconds apart, with work underway going first.
2. An agent that has started finishes its turn. The Factory never reaches inside one, so every model is treated the same.
3. When memory gets low, nothing new starts, and the Factory's own test runs are paused, newest first. They resume when there is room. The oldest step always keeps running, so something always finishes.

Room means more than 25% of memory free and processors less than 90% busy over the last second, whoever is using them. Low means less than 10% of memory free. The numbers are in the settings, and are guesses to tune on real runs. Agent Trace shows what is waiting or paused, and what for.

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
factory start "the request"
factory start --builder claudeAgent:claude-opus-5-6 --reviewer codex:gpt-6.2-sol "the request"
factory start --reviewer-effort high "the request"
factory show
factory show <task>
factory answer <task> "the answer"
```

The builder and the reviewer can each be any model T3 Code offers. Each runs at an effort, which is one of its model's own levels. `factory models` prints them. Without the flags, a task uses the defaults in the settings. A default effort belongs to the default model: a task that names another model gets that one's built-in level, unless it names an effort too. Both are ordinary T3 Code threads, so they can be opened there too. The Factory settles each one when its part is done, so one that is still open is at work or stuck.

Everything is saved in `~/.local/share/factory`, or the folder in `FACTORY_HOME`.

## Settings

Every default is in one file, `~/.local/share/factory/settings.json`: the default builder and reviewer with their efforts, the limits for a task, and what counts as room on the computer. The numbers above are the built-in ones. Change them under Settings on Agent Trace, or in the file. A change counts from the next step or look, without a restart. A number that is missing or can't be used is its built-in default, listed in `store.py`. So are two that can't go together, such as pausing at more free memory than starting needs. `FACTORY_POLL`, if it is set, is used instead of `poll_seconds`.

Agent Trace works under a path such as `/factory/` too. The proxy has to remove that path and pass on the `Host` the browser sent, or saving is refused as coming from another site.

## Add-ons

An add-on is an executable file in `~/.local/share/factory/addons`. There are two spots, named for their file:

- `question`: a question came up. What the add-on prints is the answer. With no add-on, or if it prints nothing, the question goes to the chat.
- `ready`: a pull request is ready to merge. What it prints is saved as a step. The chat is told either way.

Each gets the task as JSON on its input.

## The code

- `pipeline.py` is what happens to a task, one move at a time.
- `room.py` is when a step may run, and `computer.py` is everything that knows about Linux. A Mac would need its own version of that file.
- `store.py` is the record, a row per task and a row per step, and the settings.
- `words.py` and `page.md` are what agents read, along with the command's help in `cli.py`.
- `guard.py` puts the guard in place, and `guard.sh` is the guard.
- `t3.py` is everything that knows about T3 Code. Another front end is another file like it.
- `github.py` is git and GitHub, `addons.py` the two spots, `page.py` Agent Trace.

## Test

```
uv run --with pytest python -m pytest -q
```

GitHub runs them on every pull request, and again on main after each merge.

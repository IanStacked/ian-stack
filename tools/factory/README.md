# Factory

Takes an approved change to a pull request ready to merge, while the chat that asked stays in charge of scope and what ships.

Works with any model and in any repo. Our own checks run on our side, and anything a repo or GitHub adds is extra.

## How it works

1. A chat hands over a short brief with `factory start`. The Factory also saves what the person wrote in that chat, so the builder and reviewer see their own words. The agent's replies are left out, because in a long chat they crowd out the person's, and the command that prints the whole chat is given instead.
2. One agent, the builder, works on it in its own copy of the project, on its own branch.
3. The Factory runs the project's own tests there. The builder says which command that is, unless the task came with one.
4. A fresh advisory reviewer gets the person's messages, the brief, the change and the test results, and reports **Breaks** (concrete failures in normal use) and **Can go** (code that could be cut or simplified). The reviewer has no veto.
5. The Factory sends the diff size, test result, builder's note and reviewer's findings straight to the chat that asked. That chat decides:
   - `factory fix <task> "<words>"` sends its own directive to the builder. After the fix, tests re-run and the same reviewer checks only the fix diff for regressions, then reports back to the chat.
   - `factory ship <task> "<notes>"` pushes the branch and opens (or updates) the pull request. Any reviewer findings raised during review are shown on the pull request beside the chat's notes, so the person sees what was left alone and why before merging.
6. Once the pull request is open, the Factory looks at it every minute. Comments, failed checks and conflicts are sent to the chat that asked, which decides whether to send a directive with `factory fix`. Commits somebody else pushed to the branch meanwhile are merged in, tested and reviewed before pushing. A check that finished in any way but passed, neutral or skipped, such as cancelled, counts as failed, and only the newest run of each check counts. This lasts until the pull request is merged or closed, also while the task waits for the chat.
   A build can start from another build's branch with `factory start --base factory/<id>`, and its pull request goes into that branch. Once that one is merged, the pull request goes into the branch it was merged into instead, usually main, also if it was already open. If it was merged into the finished branch before that, the chat is told that the work has not reached main.
7. The chat that asked is told when the pull request is ready to merge, once per commit, or when it is closed without merging. The Factory doesn't merge.
8. After the merge, it waits for the checks and commit statuses on the merge commit, which includes a publish or deploy that GitHub runs there. The chat is told about them only if one failed or still runs after two hours, so it can be settled once the pull request is merged. If they all pass, or nothing starts within ten minutes, the task ends without another message. `factory show <task>` has the result either way.

In a project where [Landing](../landing) is on, which the Factory knows by the label `ready to land`, steps 2, 3, 4 and 7 are different. The testing is divided: the builder runs the project's fast checks and the part it is changing, the reviewer also uses the real product the way a person would, and Landing runs the full check. The builder names the project's quick tests, and those run before the review. A command given with `factory start --tests` runs as it is. If GitHub can't say whether Landing is on when a task starts, the full check runs before the review. A real break can show up later this way, and goes back through the builder and the reviewer.

At step 7, `factory ship` also puts that label on, so the pull request lands without another step. The chat hears that it landed, or what Landing wrote when it sent it back, and not that it is ready or has a conflict. If neither happens for an hour, it hears that too. `factory ship --hold` opens the pull request without the label, for a change the person has to see first. It works at any moment until the change has landed, also while the pull request is being opened or waits in line. After that, `factory ship <task>` puts it in. `factory fix` with words and `factory cancel` take it out.

In a project without Landing, `factory start` says so when another build is open there, from whichever chat, so that Landing can be on before the work piles up. It says nothing if the `landing` command isn't installed, or in a project where `landing on` would refuse: you may not push there, or GitHub only lets main change through a pull request or after required checks.

## Where a change is

The code lays out a state machine. `states.py` lists every state a task can be in, who has it there, and where it can go from there, and the Factory runs on that list: the state picks what happens next, and a move that isn't in the list is refused. The code decides which moves are possible, so that no agent has to keep track of them. The agents decide what to do inside each step, such as how to build it and which findings to fix.

| State | Who has it | What it means | Goes on to |
|---|---|---|---|
| `queued` | the Factory | It is saved, and work on it hasn't started. | `building` |
| `building` | the builder | The builder works on the brief, or on what the chat said. | `testing` |
| `testing` | the Factory | The project's tests run on what was built. | `reviewing`, `building` |
| `reviewing` | the reviewer | The reviewer reads the change and the test result. | `waiting` |
| `waiting` | its chat | The chat has a review to decide on, a question from the builder, or an error that stopped the task. | `building`, `shipping`, `queued`, `testing`, `following`, `checking` |
| `shipping` | the Factory | It is pushed, and the pull request is opened or updated. | `following`, `testing` |
| `following` | the Factory | The pull request is open, and the Factory watches it, for example while its checks run. | `building`, `checking` |
| `blocked` | its chat | A check on the pull request failed, or it has a conflict. The chat was told. | `building`, `checking` |
| `ready` | its chat | The pull request can be merged. The chat was told. | `building`, `checking` |
| `in line` | Landing | The pull request has the label `ready to land`. | `building`, `checking` |
| `sent back` | its chat | Landing took the label off and said why on the pull request, or somebody else took it off. | `building`, `checking` |
| `on hold` | the person | It was shipped with `--hold`, so that the person sees it first. | `building`, `checking` |
| `checking` | the Factory | It is merged, and the Factory waits for the checks that run after that. | `merged` |
| `merged` | nobody | It is over. |  |
| `closed` | nobody | It is over: cancelled, or the pull request was closed without merging. |  |

While the pull request is open, it goes between these as GitHub shows it: `following`, `blocked`, `ready`, `in line`, `sent back`, `on hold`. From every state that isn't over, a task can also go to these, when it needs the chat or is cancelled: `waiting`, `closed`.

`factory show` prints where every change is, who has it now and for how long. A test compares this table with the code.

## Between chats

When other chats have builds in the same project, the review report ends with a list of them: those open now, and those merged since this one started. Each has its id, its chat's title, the start of its brief and where it stands. `factory start` prints the same list, and the message that a pull request is ready to merge has it too.

When a pull request has been merged and its work isn't stuck in a finished branch, its chat is told which other open chats have built in the project, so that it can point one of them to itself and settle. It sends no summary, because the next chat would build on what that got wrong. The chat decides whether and when. An open chat is one that isn't settled or archived in T3 Code. While the chat that asked has another build that isn't merged yet, in any project, it isn't told; the last one to be merged brings it. In a project without Landing this is the only message about a clean merge, and a chat that is already settled doesn't get it.

If the builder has commits that never got to the pull request before it was merged or closed, the chat is told, with the branch and the commit.

A question from the builder goes to the chat that asked, and that task waits for `factory fix`. So does a builder's or reviewer's run that fails, for whatever reason: the chat hears right away, with the reason. When git, GitHub or T3 Code gives an error, the Factory tries again quietly, and the chat hears after the third time in a row. Other tasks keep going.

`factory fix` can name another builder or reviewer to carry on with. The same thread goes on with the new model, so the conversation and the work so far stay. After a reviewer failed, the review follows without another turn of the builder. It gets the test result there already is, passed or failed, and the tests run again only if there is a new commit. `factory fix` with words goes through the builder, and then they always run again.

`factory cancel` ends a task at any point. Its tests are stopped and nothing new starts. The T3 Code command line can't interrupt an agent that is already at work, so the chat gets the thread to stop with T3 Code's own tool. Nothing is done with that agent's result. The branch and an open pull request stay as they are, except that Landing doesn't take it any more.

A test run has no limit, because a clock can't tell frozen from slow. When one has gone on for 30 minutes, the chat hears it once, with the file its output so far is in and the command that ends just that run. When a test run ends for any reason, everything still in its process group is stopped too. A process that detached itself into its own session is not. A git command that takes over ten minutes, or a GitHub or T3 Code one that takes over two, counts as an error and is tried again. An agent's turn has no limit.

Comments from people without access to the repo are saved but not sent to the chat, because on a public repo anybody can write one.

## Your own pages

Markdown files (`.md`) in `~/.local/share/factory/pages` are given to every builder and every reviewer, whichever model it is. They come whole, in order of file name, at the start of the agent's first message, with nothing added around them. The folder is read each time an agent starts, so an edited page counts from the next agent on, and `factory show <task>` prints what each one got.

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

## Run it

It needs Linux or macOS, Python 3.11, git, the GitHub command line signed in, and T3 Code running. It uses no other packages. On Windows, run it inside WSL (Windows Subsystem for Linux).

```
uv tool install .
factory run
```

`factory run` works on the tasks until it is stopped. Stopping it also stops its test runs, while agents finish their turns. Running it again carries on from the last saved step, once an agent still at work on the task is done.

```
factory models
factory start "the brief"
factory start --builder claudeAgent:claude-opus-5-6 --reviewer codex:gpt-6.3-astra "the brief"
factory start --reviewer-effort medium "the brief"
factory fix <task> "fix X, cut Y, leave Z alone"
factory fix <task> --builder claudeAgent:claude-opus-5-6
factory ship <task> "left Z alone because..."
factory ship --hold <task> "new words for agents, to read first"
factory cancel <task>
factory show
factory show <task>
```

The builder and the reviewer can each be any model T3 Code offers. Each runs at an effort, which is one of its model's own levels. `factory models` prints them. `factory start` refuses a chat it can't read, because the reports would reach nobody.

Without the flags, a task goes by the model of the chat that asked, at that model's built-in effort. A chat's setup can add instructions that are for chats, so its model runs on the provider's built-in setup in T3 Code (`claudeAgent`, `codex` or `antigravity`) if that is signed in to the same account, and otherwise on the chat's own setup.

To use other models, or efforts, put them in `~/.local/share/factory/settings.json`:

```json
{
  "builder": "claudeAgent:claude-opus-5-6",
  "builder_effort": "high",
  "reviewer": "codex:gpt-6.3-astra",
  "reviewer_effort": "medium"
}
```

A default effort belongs to the default model: a task that names another model gets that one's built-in level, unless it names an effort too.

The builder and the reviewer are ordinary T3 Code threads, so they can be opened there too. The Factory settles each one when its part is done, so one that is still open is at work or stuck.

`factory show` lists every task, those that aren't over first, and `factory show <task>` prints every step of one: the brief, what each agent was told and answered, the tests, the review, the decisions and the pull request. Everything is saved in `~/.local/share/factory`, or the folder in `FACTORY_HOME`.

## The code

- `pipeline.py` is what happens to a task, one move at a time.
- `states.py` is where a task can be, who has it there, and which moves there are.
- `store.py` is the record, a row per task and a row per step, and reads the models the person chose.
- `words.py` and `page.md` are what agents read, along with the command's help in `cli.py`.
- `guard.py` puts the guard in place, and `guard.sh` is the guard.
- `t3.py` is everything that knows about T3 Code. Another front end is another file like it.
- `github.py` is git and GitHub.

## Test

```
uv run --with pytest python -m pytest -q
```

GitHub runs them on every pull request, and again on main after each merge.

"""Every word the Factory says to an agent, except the command's help (cli.py) and page.md."""

import textwrap

BUILDER_RESULT = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["done", "question"]},
        "text": {"type": "string"},
        "title": {"type": "string"},
        "tests": {"type": "string"},
    },
    "required": ["status", "text", "title", "tests"],
    "additionalProperties": False,
}

REVIEWER_RESULT = {
    "type": "object",
    "properties": {
        "breaks": {"type": "array", "items": {"type": "string"}},
        "can_go": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["breaks", "can_go", "summary"],
    "additionalProperties": False,
}


def _context(brief, said, chat):
    brief = f"<brief>\n{brief}\n</brief>"
    if not chat:
        return f"The brief for this work:\n\n{brief}"
    return f"""This work was agreed in a chat. Below is what the person wrote there up to then, followed by a brief written by the agent in that chat. Where they differ, the person's messages count, because the agent may have misunderstood them.

The agent's replies are not here, nor is anything a program or another agent sent. A message such as "yeah, go ahead" may only make sense next to what it answered. `t3 thread show {chat} --messages 10000` prints the whole chat, which can be long.

<person>
{said or "[no messages]"}
</person>

{brief}"""


TESTS = "the command that runs the project's full check from this folder, including its real test if it has one. Empty if it has none."

TESTS_LANDS = "the command that runs the project's quick tests from this folder, such as the build and unit tests. The full check comes later, at Landing."

BUILDER_LANDS = """While you work, the project's fast checks and the small part you're changing are yours to run. After you, a fresh reviewer plays the real product the way a person would, and Landing runs the full check before this reaches main, so a full run here mostly repeats theirs.

A check is there to pass when the behavior is right and fail when it's wrong. When one fails, the first question is which of the two is off: the product or the check. A failure that comes and goes can be a real bug that comes and goes.

"""

REVIEWER_LANDS = """The builder ran the fast checks, and Landing runs the full one. Nobody has used this like a person yet, so that's your part, besides reading the change. Run the real product, go where the change shows and a bit beyond, and look at the screen. Anything wrong no matter what the product is meant to be is a break. Anything that's a matter of taste goes in your summary, for the person. Where this change adds or edits a check, see whether it still fails when the behavior is wrong.

"""


def build(brief, said, chat, branch, base, lands):
    return f"""The Factory builds changes in a separate copy of the project, while the chat that asked stays in charge of scope and opens the pull request.

{_context(brief, said, chat)}

The brief can ask for more than the person wants - if a smaller change gives them what they asked for, building the smaller one and saying why, or returning `question`, is a good result.

This folder is your own copy of the project, on the branch {branch}, started from {base}. When you finish, the Factory runs the project's own tests here, has a fresh reviewer look at the committed change, and sends the result to the chat that asked. Any follow-up comes from that chat.

{BUILDER_LANDS if lands else ""}Your result has four parts:
- status: `done`, or `question` if something needs an answer from the chat that asked. Your own question tool, if you have one, reaches nobody.
- text: with `done`, what changed, how you proved the changed behavior works (for any new test, how you confirmed it fails when the behavior breaks), and what stayed unverified. Temporary proof does not have to stay in the repo - a permanent test earns its keep by catching a realistic break from the outside, not by mirroring internal calls or mocks. With `question`, the question and what is needed to answer it.
- title: the pull request's title. Empty with a question.
- tests: {TESTS_LANDS if lands else TESTS}"""


def _claim(builder_text):
    if not builder_text.strip():
        return ""
    return (
        "What the builder claims it changed and proved - verify against the diff, do not take on trust:\n\n"
        f"<builder_claim>\n{builder_text}\n</builder_claim>\n\n"
    )


def review(brief, said, chat, base, tests, builder_text, quick):
    return f"""Another agent built this change, and you are the fresh reviewer looking at it (`git diff {base}...HEAD`). The chat that talked with the person reads your report and decides what is acted on.

{_context(brief, said, chat)}

The project's test results on this commit:

<tests>
{tests}
</tests>

{REVIEWER_LANDS if quick else ""}{_claim(builder_text)}Your result has three parts:
- breaks: concrete failures in normal use, data loss or secret leaks reachable by someone outside this computer, new or changed behavior that the project's real test should exercise and doesn't, or missed parts of what the person agreed to. For each, give where it is, the case you ran or traced, and whether you ran it. Someone who already has access to the person's own computer is not an attacker, and limits the person already accepted in the chat are settled. Empty if none.
- can_go: code, checks, abstractions, or tests in this diff that could be removed or simplified while keeping what the person asked for, with the simpler version. Flag any new test that would still pass if the behavior it claims to pin broke, pins internal mocks instead of outside behavior, or repeats what existing checks already catch. Empty if none.
- summary: what you checked and what you found. It is shown on the pull request.

Your own question tool, if you have one, reaches nobody."""


def recheck(directive, since_commit, tests, builder_text, quick):
    return f"""The chat that asked for this work read your earlier report and sent this directive to the builder:

<directive>
{directive}
</directive>

`git diff {since_commit}..HEAD` is what changed since your last look, and the new test result is below. The earlier findings are already settled by that chat, so this look is about whether the directive landed cleanly and broke anything.

<tests>
{tests}
</tests>

{REVIEWER_LANDS if quick else ""}{_claim(builder_text)}Return the same three parts (`breaks`, `can_go`, `summary`) for what changed in this diff."""


def _bullet(items):
    return "\n".join(f"- {item}" for item in items) if items else "None."


SHIP = """`factory ship {task_id} "<notes>"` opens or updates the pull request, with every finding the reviewer raised, fixed or not, shown beside your notes."""

SHIP_LANDS = """`factory ship {task_id} "<notes>"` opens or updates the pull request, with every finding the reviewer raised, fixed or not, shown beside your notes, and Landing takes it to main. This chat hears when it landed, or what broke.
`factory ship --hold {task_id} "<notes>"` opens or updates it and leaves it there, for a change the person has to see first. After their yes, `factory ship {task_id}` lands it."""


def review_for_chat(task_id, round_num, diff_stat, tests, builder_text, breaks, can_go, lands):
    ships = SHIP_LANDS if lands else SHIP
    return f"""From the Factory, task {task_id} (round {round_num}). The reviewer advises; this chat decides what ships. A finding that adds more machinery than the problem is worth can be left alone, and several findings on one new piece often mean that piece can come out.

Diff size: {diff_stat}

Tests: {tests}

Builder: {builder_text}

Breaks:
{_bullet(breaks)}

Can go:
{_bullet(can_go)}

`factory fix {task_id} "<words>"` sends your words to the builder.
{ships.format(task_id=task_id)}"""


def uncommitted(status):
    return f"These files are not committed, so they would not be in the pull request:\n\n{status}"


def comment(who, where, text):
    return f"A comment from {who}{where}:\n\n{text}"


def failed_check(name, result, log):
    return f"The check `{name}` did not pass. Its result is {result}. The end of its log:\n\n{log}"


def conflict(base):
    return f"The branch conflicts with {base}. Merging {base} into the branch and committing settles it; the Factory never force-pushes."


def pr_news_for_chat(task_id, url, news):
    return f"""From the Factory, task {task_id}. This came up on the pull request, {url}:

{news}

`factory fix {task_id} "<words>"` sends your directive to the builder."""


def no_result(message):
    return f"""The Factory has no result from you for the message below. It may not have reached you before. If it did, this asks for its result again.

{message}"""


BUILDER_NO_TOOL = "Nobody sees questions asked with this tool. A result with the status `question` reaches the chat that asked for the work."

REVIEWER_NO_TOOL = "Nobody sees questions asked with this tool. What can't be settled from the chat and the change can go in the result."


def question_for_chat(task_id, request, question):
    return f"""From the Factory, task {task_id}. The builder asked a question. This task waits for an answer; other tasks keep going.

The brief:

{request}

The question:

{question}

`factory fix {task_id} "<answer>"` sends the answer to the builder. `factory show {task_id}` prints every step so far."""


def stopped_for_chat(task_id, request, why):
    return f"""From the Factory, task {task_id}. The task has stopped:

{why}

The brief:

{request}

`factory fix {task_id}` tries again from where it stopped. `factory fix {task_id} "<words>"` also gives the words to the builder. `factory show {task_id}` prints every step so far.

`factory fix {task_id} --builder PROVIDER:MODEL` carries on with another model and keeps the work so far. `--reviewer` does the same for the reviewer."""


def cancelled(thread):
    return f"Its agent may still be working. `t3_thread_interrupt` with thread `{thread}` stops it."


def news_for_chat(task_id, request, news):
    return f"""From the Factory, task {task_id}. {news}

The brief:

{request}"""


def others(task_id, builds):
    """`builds` is (task, where it stands, the title of its chat or "") for each."""
    listed = "\n\n".join(
        f"- {task['id']} ({stands}), from " + (f'the chat "{title}"' if title else "another chat")
        + f":\n  {textwrap.shorten(task['request'], 400, placeholder=' ...')}"
        for task, stands, title in builds
    )  # fmt: skip
    return f"""

Other chats are changing this project too. These builds of theirs are open now, or were merged after task {task_id} started, so this build may not have been tried together with them:

{listed}

`factory show <id>` prints the full brief and every step so far."""


def no_landing(builds):
    return f"""
This project has {builds} builds open and no Landing, so nothing tests them together before they merge. `landing on` turns it on, once the project has a `./check` on main that runs its tests from a fresh clone. A small one that can be trusted is enough to start, and it can grow. This is quickest before the work piles up."""


def ready(task_id, url, lands):
    if lands:
        return f"The pull request is on hold, out of the line for Landing, and could land: {url}\n\n`factory ship {task_id}` puts it in line."
    return f"The pull request is ready to merge: {url}"


def shipped(task_id, hold):
    if hold:
        return f" It is kept out of the line for Landing until `factory ship {task_id}`."
    return f" Landing takes it to main, and this chat hears when it landed or what broke. `factory ship --hold {task_id}` keeps it out."


def long_tests(command, minutes, output, group):
    return f"""The tests have been running for {minutes} minutes and still are: `{command}`

They may be slow, waiting their turn or frozen, and nothing stops them by itself. Their output so far is in {output}, and their processes are in group {group}.

If they are frozen, `kill -KILL -{group}` ends only this run. It counts as failed, and the build goes on to its review."""


def landed(url, branch):
    return f"It landed. The change is on {branch}: {url}"


def merged(url):
    return f"The pull request was merged: {url}"


def other_chats(chats):
    """`chats` is (id, title) for each."""
    if len(chats) == 1:
        [(chat, title)] = chats
        there, where = f'another open chat: "{title}" ({chat}). ', "that chat"
    else:
        listed = "\n".join(f'- "{title}" ({chat})' for chat, title in chats)
        there, where = f"other open chats:\n\n{listed}\n\n", "one of those chats"
    return (
        f"This project also has {there}The person likes to end up with one chat per project. "
        f"Once nothing here is still being discussed, {where} can be told that this one is finished and where it is saved, "
        "so it can look up what matters there itself. Then this one can settle itself."
    )


def still_in_line(url, minutes):
    return f"The pull request has been in line for {minutes} minutes and hasn't landed or been sent back: {url}\n\n`landing show` prints who is in line and what Landing did lately."


def closed(url):
    return f"The pull request was closed without merging: {url}"


def merged_too_late(url, base, into):
    return f"The pull request was merged into {base}, but that branch had already been merged into {into}, so this work has not reached {into}: {url}"


def unpushed(branch, commit, repo):
    return f"\n\nThe builder's newest work is not part of it. That is on the branch {branch} in {repo}, up to commit {commit[:10]}, and was not pushed."


def after_merge(url, checks, failed, running, limit):
    def listed(some):
        return "\n".join(f"- {c['name']} ({c['result']}): {c['link']}" for c in some)

    if not checks:
        return f"The pull request was merged. GitHub ran nothing on it afterwards, so whether it works live is not checked: {url}"
    still = f"This was still running when the {limit}-minute wait ended:\n\n{listed(running)}"
    if failed:
        text = f"The pull request was merged, and this failed afterwards:\n\n{listed(failed)}"
        return f"{text}\n\n{still}" if running else text
    if running:
        return f"The pull request was merged. {still}"
    return f"The pull request was merged, and everything GitHub ran on it afterwards passed: {url}"

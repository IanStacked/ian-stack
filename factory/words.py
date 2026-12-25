"""Every word the Factory says to an agent, except the command's help (cli.py) and page.md."""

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
        "verdict": {"type": "string", "enum": ["pass", "problems"]},
        "problems": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["verdict", "problems", "summary"],
    "additionalProperties": False,
}


def build(request, branch, base):
    return f"""The Factory takes a request to a pull request that is ready to merge. You are the agent that builds this one. The request, in the person's own words:

<request>
{request}
</request>

This folder is your own copy of the project, on the branch {branch}, started from {base}. When you finish, the Factory runs the project's own tests in this folder, and a fresh agent compares what is committed with the request. Problems come back to you here. Once it passes, the Factory pushes this branch and opens the pull request, so until then GitHub doesn't have the newest commits. After the pull request opens, its comments, failed checks and conflicts come here too.

Your result has four parts:
- status: `done`, or `question` if you can't continue without an answer. A question goes to the chat that asked for the work, and the answer comes back here. Your own question tool, if you have one, reaches nobody.
- text: with `done`, what changed and what the person should know about it. It is shown on the pull request. With `question`, the question and what someone needs to know to answer it.
- title: the pull request's title. Empty with a question.
- tests: the command that runs the project's own tests from this folder. Empty if it has none."""


def review(request, since, base, tests, reviews):
    later = f"\n\nSaid about it since, oldest first:\n\n<since>\n{since}\n</since>" if since else ""
    earlier = f"\n\nEarlier reviews of this change, oldest first:\n\n{reviews}" if reviews else ""
    return f"""The Factory takes a request to a pull request that is ready to merge. Another agent built this one, and you are the fresh agent that compares the result with the request. The request, in the person's own words:

<request>
{request}
</request>{later}

This folder is your own copy of the project with the change committed. `git diff {base}...HEAD` shows the change. The Factory pushes this commit after a pass, so GitHub doesn't have it yet.

The project's own tests, run by the Factory on this commit:

<tests>
{tests}
</tests>{earlier}

Your result has three parts:
- verdict: `problems` if any of these is true, otherwise `pass`:
  - It breaks or gives a wrong result in normal use.
  - It can lose data, leak a secret, or be attacked by someone who can actually reach it, such as through what strangers send it. Someone who already has access to the person's own computer doesn't count.
  - It misses part of the request, or does something else.
  - It is bigger or more complicated than the request needs.

  A comment or note explaining one of these doesn't settle it.
- problems: with `problems`, each one with where it is and a case that shows it, or the simpler version. The builder gets this list as you write it, fixes it, and another fresh agent looks at the new result. Empty with `pass`.
- summary: what you checked and what you found, and anything else, which doesn't hold up the change. It is shown on the pull request.

Your own question tool, if you have one, reaches nobody. What can't be settled from the request and the change can go in the result."""


def problems(found):
    listed = "\n".join(f"- {p}" for p in found)
    return f"A fresh agent compared the change with the request and found these problems:\n\n{listed}"


def uncommitted(status):
    return f"These files are not committed, so they would not be in the pull request:\n\n{status}"


def answer(question, text):
    return f"The question was:\n\n{question}\n\nThe answer:\n\n{text}"


def pull_request(url, news):
    return f"""This came up on the pull request, {url}:

{news}

The `text` of your result is posted there as the reply. New commits on this branch are tested, compared with the request, and pushed."""


def comment(who, where, text):
    return f"A comment from {who}{where}:\n\n{text}"


def failed_check(name, log):
    return f"The check `{name}` failed. The end of its log:\n\n{log}"


def conflict(base):
    return f"The branch conflicts with {base}, which has been fetched. Merging {base} into this branch and committing the result settles it; the Factory never force-pushes, so a rebased branch can't be pushed."


def no_result(message):
    return f"""The Factory has no result from you for the message below. It may not have reached you before. If it did, this asks for its result again.

{message}"""

BUILDER_NO_TOOL = "Nobody sees questions asked with this tool. A result with the status `question` reaches the chat that asked for the work."

REVIEWER_NO_TOOL = "Nobody sees questions asked with this tool. What can't be settled from the request and the change can go in the result."


def question_for_chat(task_id, request, question):
    return f"""From the Factory, task {task_id}. The builder can't continue without an answer. This task waits for it; other tasks keep going.

The request:

{request}

The question:

{question}

`factory answer {task_id} "<answer>"` gives the answer to the builder. `factory show {task_id}` prints every step so far."""


def stopped_for_chat(task_id, request, why):
    return f"""From the Factory, task {task_id}. The task has stopped:

{why}

The request:

{request}

`factory answer {task_id}` tries again from where it stopped. `factory answer {task_id} "<words>"` also gives the words to the builder. `factory show {task_id}` prints every step so far."""


def still_problems(rounds, found):
    listed = "\n".join(f"- {p}" for p in found)
    return f"{rounds} reviews in a row found problems. The latest:\n\n{listed}"


def news_for_chat(task_id, request, news):
    return f"""From the Factory, task {task_id}. {news}

The request:

{request}"""


def ready(url):
    return f"The pull request is ready to merge: {url}"


def closed(url):
    return f"The pull request was closed without merging: {url}"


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

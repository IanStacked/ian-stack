"""The commits and pull requests a command made, from the command and what it printed."""
import re

from . import Note

COMMIT = re.compile(r"""(?:^|[\n;&|({]|\bthen\b|\bdo\b|\s-l?c\s+["'])\s*(?:\w+=\S*\s+)*"""
                    r"""git(?:\s+-[cC]\s+(?:"[^"]*"|'[^']*'|\S+))*\s+commit(?=\s|$)""")
SAID = re.compile(r"""[^;&|\n]*?\s(?:-[a-zA-Z]*m|--message)[\s=]*"""
                  r"""(?:"\$\(cat\s*<<-?\s*['"\\]*\w+['"]*\n\s*([^\n]*)|"((?:[^"\\]|\\.)*)|'([^']*))""")
MADE = re.compile(r"^\[[^\]\n]*?\b([0-9a-f]{7,40})\] ?(.*)", re.M)
ID_LINE = re.compile(r"^(?=\S*\d)(?=\S*[a-f])([0-9a-f]{7,40})(?: +(.*))?$", re.M)
NOTHING_MADE = re.compile(r"nothing to commit|nothing added to commit|no changes added to commit")
OPENS_PULL = re.compile(r"\bgh\s+pr\s+create\b")
PULL = re.compile(r"https://[\w.-]+/[\w.-]+/[\w.-]+/pull/\d+")


def makes(command):
    return bool(COMMIT.search(command) or OPENS_PULL.search(command))


def made(command, printed, failed, time):
    """Notes from git's own line, else (a quiet commit) from the command and any id shown after it."""
    commits = list(COMMIT.finditer(command))
    own = MADE.findall(printed) if commits else []
    for id, subject in own:
        yield Note(time, f"commit {id}", subject)
    if not own and not failed and not NOTHING_MADE.search(printed):
        for commit in commits:
            said = SAID.match(command, commit.end())
            said = next(filter(None, said.groups()), "").split("\n")[0] if said else ""
            shown = ID_LINE.search(printed) if len(commits) == 1 else None
            if shown and said and shown[2] and shown[2][:20] != said[:20]:
                shown = None                        # an id printed for some other commit
            yield Note(time, f"commit {shown[1]}" if shown else "commit",
                       said or shown and shown[2] or "(git printed no message)")
    pulls = PULL.findall(printed) if OPENS_PULL.search(command) and not failed else []
    if pulls:
        yield Note(time, "pull request", pulls[-1])

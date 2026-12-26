"""Everything that knows about T3 Code. Another front end is another file with these functions."""

import json
import subprocess

LONGEST_WAIT = 60  # seconds for one command
UNCLEAR = ("Could not reach the T3 Code server", "The server sent an unexpected")  # it may have done it all the same


class Error(Exception):
    """It didn't work, or nobody knows whether it did."""


class Refused(Error):
    """It clearly didn't happen."""


def _t3(*args, text=""):
    try:
        done = subprocess.run(
            ["t3", *args], input=text, capture_output=True, encoding="utf-8", errors="replace", timeout=LONGEST_WAIT
        )
    except subprocess.TimeoutExpired:
        raise Error(f"t3 {args[0]} {args[1]} took longer than {LONGEST_WAIT} seconds") from None
    except OSError as error:
        raise Refused(f"can't run t3: {error}") from None
    if done.returncode:
        why = (done.stderr or done.stdout).strip()[-2000:]
        raise (Error if any(words in why for words in UNCLEAR) else Refused)(why or f"t3 {args[0]} {args[1]} failed")
    return done.stdout.strip()


def start(project, title, message, provider="", model=""):
    """Open a chat in the project and return its id. Without a model, the project's own is used."""
    which = [f"--provider={provider}", f"--model={model}"] if model else []
    command = ["thread", "start", project, "-", f"--title={title}", *which]
    try:
        return _t3(*command, text=message)
    except Refused as error:
        if "No T3 Code project matches" not in str(error):
            raise
    _t3("project", "add", project)
    return _t3(*command, text=message)


def state(chat):
    """"gone" if it can't take a message, "asking" if the next message would answer its question, or "open"."""
    try:
        thread = json.loads(_t3("thread", "show", chat, "--json"))["thread"]
    except Refused as error:
        if "is no longer available" in str(error):
            return "gone"
        raise
    if thread["archived"]:
        return "gone"
    return "asking" if thread["pendingRequestCount"] else "open"


def send(chat, message):
    """A busy chat gets it as its next turn. A settled one comes back."""
    _t3("thread", "send", chat, "-", text=message)


def link(chat):
    """Where to open it, or its id if T3 Code can't say."""
    try:
        return json.loads(_t3("thread", "show", chat, "--json"))["thread"]["link"]
    except Error:
        return chat

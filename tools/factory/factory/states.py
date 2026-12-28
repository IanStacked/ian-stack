"""Where a task can be, who has it there, and where it can go from there. Any other move is refused in store.update()."""

from typing import NamedTuple


class State(NamedTuple):
    who: str  # who moves it on
    about: str
    next: tuple = ()


STATES = {
    "queued": State("the Factory", "It is saved, and work on it hasn't started.", ("building",)),
    "building": State("the builder", "The builder works on the brief, or on what the chat said.", ("testing",)),
    "testing": State("the Factory", "The project's tests run on what was built.", ("reviewing", "building")),
    "reviewing": State("the reviewer", "The reviewer reads the change and the test result.", ("waiting",)),
    "waiting": State(
        "its chat", "The chat has a review to decide on, a question from the builder, or an error that stopped the task.",
        ("building", "shipping", "queued", "testing", "following", "checking"),
    ),
    "shipping": State("the Factory", "It is pushed, and the pull request is opened or updated.", ("following", "testing")),
    "following": State("the Factory", "The pull request is open, and the Factory watches it, for example while its checks run.", ("building", "checking")),
    "blocked": State("its chat", "A check on the pull request failed, or it has a conflict. The chat was told.", ("building", "checking")),
    "ready": State("its chat", "The pull request can be merged. The chat was told.", ("building", "checking")),
    "in line": State("Landing", "The pull request has the label `ready to land`.", ("building", "checking")),
    "sent back": State("its chat", "Landing took the label off and said why on the pull request, or somebody else took it off.", ("building", "checking")),
    "on hold": State("the person", "It was shipped with `--hold`, so that the person sees it first.", ("building", "checking")),
    "checking": State("the Factory", "It is merged, and the Factory waits for the checks that run after that.", ("merged",)),
    "merged": State("nobody", "It is over."),
    "closed": State("nobody", "It is over: cancelled, or the pull request was closed without merging."),
}
OPEN = ("following", "blocked", "ready", "in line", "sent back", "on hold")  # the pull request is open, and goes between these as GitHub shows it
OVER = ("merged", "closed")
ALWAYS = ("waiting", "closed")  # where a task can go from any state that isn't over: it needs the chat, or was cancelled


def can_go(was, to):
    return was == to or to in STATES[was].next or was in OPEN and to in OPEN or was not in OVER and to in ALWAYS

"""The answers: from a line, file, commit, pull request, chat or plain words to who said what, and why."""
import datetime
import os
import re

from .history import NUMBER


def when(t):
    return datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def row(commit):
    return f"  {commit.id[:8]}  {when(commit.time)}  {commit.subject}"


def cut(text, size, terms=()):
    """At most `size` characters, taken from where most of the terms are."""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= size:
        return text
    low, stems = text.lower(), {t.lower()[:6] for t in terms}
    starts = range(0, len(text) - size + 1, size // 6)
    at = max(starts, key=lambda s: sum(t in low[s:s + size] for t in stems))
    return ("... " if at else "") + text[at:at + size] + " ..."


class Look:
    def __init__(self, repo, store):
        self.repo, self.store = repo, store

    def up(self, thing):
        """Work out what kind of thing was asked about, and answer it."""
        if found := re.fullmatch(r"chat:(\d+)", thing):
            return self.talk(int(found[1]))
        if found := re.fullmatch(r"(?:PR ?)?#(\d+)", thing, re.I):
            commit = self.repo.pull_commit(found[1])
            return self.change(commit) if commit else [f"No commit on this branch ends in (#{found[1]})."]
        if (found := re.fullmatch(r"(.+):(\d+)", thing)) and (path := self.path(found[1])):
            return self.line(path, found[2])
        if path := self.path(thing):
            return self.file(path)
        if re.fullmatch(r"[0-9a-f]{7,40}", thing) and (commit := self.repo.commit(thing)):
            return self.change(commit)
        return self.words(thing)

    def path(self, name):
        for base in (os.getcwd(), self.repo.root):
            full = os.path.realpath(os.path.join(base, name))
            if os.path.isfile(full) and full.startswith(self.repo.root + os.sep):
                return os.path.relpath(full, self.repo.root)
        return None

    def line(self, path, number):
        found = self.repo.line(path, number)
        if not found:
            return [f"{path} has no committed line {number}."]
        if not found[0].strip("0"):
            return [f"{path}:{number} is not committed yet."]
        return [f"{path}:{number}  {found[1].strip()}", "", *self.change(self.repo.commit(found[0]))]

    def file(self, path):
        commits = self.repo.commits("-12", "--", path)
        return [f"{path}, newest change first:", *map(row, commits), "",
                "Look up path:line or one of these commits for the why."]

    def change(self, commit):
        out = ["Commit" + row(commit)[1:]]
        if commit.body:
            out.append(cut(commit.body, 1500))
        out += ["", "Made by:", *self.makers(commit), "", "Since then:"]
        reverts, standing, added, touched = self.repo.later(commit)
        out += [f"  REVERTED by{row(c)[1:]}" for c in reverts]
        out.append(f"  {standing} of the {added} lines it added are still there." if added else "  It added no lines.")
        if touched:
            out.append(f"  {len(touched)} later commits touched its files, newest first:")
            out += ["  " + row(c) for c in touched[:6]]
        out += ["", "Said about it in the two weeks before (found by its words, not an exact link):"]
        return out + self.said(NUMBER.sub("", commit.subject), since=commit.time - 14 * 86400,
                               until=commit.time, limit=3)

    def makers(self, commit):
        found = dict(self.store.makers(commit.id, commit.time, commit.subject))
        if address := self.repo.pull_address(commit):
            found.update(self.store.pull_makers(address))
        for part in self.repo.squashed(commit):
            for chat, how in self.store.makers(part.id, part.time, part.subject):
                found.setdefault(chat, f"{how}, for branch commit {part.id[:8]}")
        out = []
        for chat, how in found.items():
            opening = self.store.opening(chat)
            out.append(f"  chat {chat[:8]}: {how}" + (f". It starts at chat:{opening}" if opening else ""))
        return out or ["  no chat found on this machine"]

    def words(self, words):
        exact, near = self.repo.about(words)
        out = ["Said in chats, best match first. chat:number reads around one.", "", *self.said(words)]
        if exact:
            out += ["Commits that added or removed those exact words:", *map(row, exact)]
        if near:
            out += ["Commits whose message fits:", *map(row, near)]
        return out

    def said(self, words, size=800, **limits):
        terms = re.findall(r"\w{3,}", words)
        out = []
        for person, agent in self.store.search(words, repo=self.repo.name, **limits):
            out += [self.quote(id, size, terms) for id in (agent, person) if id] + [""]
        return out or ["  nothing found", ""]

    def quote(self, id, size, terms=()):
        _, time, who, text = self.store.message(id)
        return f"  [chat:{id}] {when(time)} {who.upper()}: {cut(text, size, terms)}"

    def talk(self, id):
        if not self.store.message(id):
            return [f"No message chat:{id}."]
        return [self.quote(i, 3000) + "\n" for i in self.store.around(id)]

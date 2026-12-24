"""What git knows: where a line came from, what a squash held, and what happened to a change later."""
import concurrent.futures
import re
import subprocess
from typing import NamedTuple

NUMBER = re.compile(r"\s*\(#(\d+)\)$")         # a squash merge's subject ends "(#12)"


class Commit(NamedTuple):
    id: str
    time: float
    subject: str
    body: str


class Repo:
    def __init__(self, path):
        self.root = path
        self.root = self.git("rev-parse", "--show-toplevel").strip()
        if not self.root:
            raise SystemExit(f"{path} is not inside a git repo")
        address = re.search(r"([\w.-]+)[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$",
                            self.git("remote", "get-url", "origin").strip())
        self.web = f"https://{address[1]}/{address[2]}" if address else None
        shared = self.git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()
        self.name = shared.removesuffix("/.git").rsplit("/", 1)[-1].removesuffix(".git")

    def git(self, *args):
        try:
            return subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True,
                                  errors="replace", timeout=30).stdout
        except subprocess.TimeoutExpired:
            return ""

    def commits(self, *args):
        out = self.git("log", "--format=%H%x1f%ct%x1f%s%x1f%b%x1e", *args)
        rows = [r.strip("\n").split("\x1f") for r in out.split("\x1e") if r.strip()]
        return [Commit(r[0], float(r[1]), r[2], r[3].strip()) for r in rows]

    def commit(self, name):
        return next(iter(self.commits("-1", name, "--")), None)

    def pull_commit(self, number):
        return next((c for c in self.commits() if c.subject.endswith(f"(#{number})")), None)

    def line(self, path, number):
        """(commit id, the line's text) for a line as it stands now."""
        out = self.git("blame", "--porcelain", "-L", f"{number},{number}", "HEAD", "--", path).split("\n")
        return (out[0].split()[0], out[-2][1:]) if out[0] else None

    def pull_address(self, commit):
        found = NUMBER.search(commit.subject)
        return f"{self.web}/pull/{found[1]}" if found and self.web else None

    def squashed(self, commit):
        """The branch commits a squash merge was made from, where this clone still has them."""
        if not NUMBER.search(commit.subject):
            return []
        subjects = {NUMBER.sub("", commit.subject)}
        subjects |= {line[2:].strip() for line in commit.body.split("\n") if line.startswith("* ")}
        month_before = int(commit.time - 30 * 86400)
        return [c for c in self.commits("--all", f"--since={month_before}", f"--until={int(commit.time)}")
                if c.subject in subjects and c.id != commit.id]

    def later(self, commit):
        """(commits that reverted it, lines still standing, lines added, later commits to its files)"""
        reverts = [c for c in self.commits(f"{commit.id}..HEAD")
                   if f"This reverts commit {commit.id[:7]}" in c.body or c.subject.startswith(f'Revert "{commit.subject}')]
        added = self._added(commit.id)
        files = sorted(added, key=added.get, reverse=True)[:60]
        names = self._names_since(commit.id, files)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            standing = sum(pool.map(lambda f: self._standing(f, commit.id), names))
        touched = self.commits(f"{commit.id}..HEAD", "--", *names) if names else []
        return reverts, standing, sum(added[f] for f in files), touched

    # Both follow renames, because blame does: a moved line still belongs to the commit that wrote it.

    def _added(self, id):
        """{path: lines this commit added to it}"""
        added = {}
        parts = iter(self.git("show", "--numstat", "-z", "-M", "--format=", id).split("\0"))
        for part in parts:
            if part.count("\t") < 2:
                continue
            count, _, path = part.lstrip("\n").split("\t", 2)
            if not path:                        # a rename: the old name, then the new one, follow
                next(parts)
                path = next(parts)
            if count.isdigit() and int(count):
                added[path] = int(count)
        return added

    def _names_since(self, id, files):
        """These files, and every name they were given after this commit."""
        names = dict.fromkeys(files)
        out = self.git("log", "--topo-order", "--reverse", "--name-status", "-z", "-M", "--diff-filter=R",
                       "--format=", f"{id}..HEAD")
        parts = [p for p in out.split("\0") if p.strip("\n")]
        for old, new in zip(parts[1::3], parts[2::3]):
            if old in names:
                names[new] = None
        return list(names)

    def _standing(self, path, id):
        lines = self.git("blame", "-s", "-l", "HEAD", "--", path).split("\n")
        return sum(line.lstrip("^").startswith(id[:39]) for line in lines)

    def about(self, words, limit=4):
        """(commits that added or removed these exact words, commits whose message fits them)"""
        exact = self.commits(f"-S{words}") if len(words) > 8 else []
        terms = set(re.findall(r"\w{4,}", words.lower()))

        def fit(c):
            subject, body = c.subject.lower(), c.body.lower()
            return sum(2 * (t in subject) + (t in body) for t in terms)
        near = sorted(self.commits(), key=fit, reverse=True)[:limit]
        return exact[:limit], [c for c in near if fit(c) > 1 and c not in exact]

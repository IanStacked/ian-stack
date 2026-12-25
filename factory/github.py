"""Git and GitHub: branches, pull requests, and what happens on them."""

import contextlib
import json
import re
import subprocess

MARK = "<!-- from the Factory -->"  # how the Factory knows its own comments; it posts as the person
FAILED = {"FAILURE", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED", "ERROR"}
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}


def run(*command, cwd=None, text=None):
    done = subprocess.run(command, cwd=cwd, input=text, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"{' '.join(command[:4])}: {(done.stderr or done.stdout).strip()[-2000:]}")
    return done.stdout.strip()


def git(folder, *args):
    return run("git", *args, cwd=folder)


def checkout_of(path):
    """The project's main folder, also when asked from one of its worktrees."""
    common = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return common.removesuffix("/.git") if common.endswith("/.git") else git(path, "rev-parse", "--show-toplevel")


def default_branch(repo):
    return json.loads(run("gh", "repo", "view", "--json", "defaultBranchRef", cwd=repo))["defaultBranchRef"]["name"]


def head(folder):
    return git(folder, "rev-parse", "HEAD")


def diff_stat(folder, base):
    """Lines added and removed from `base` to HEAD, with code and tests counted separately."""
    out = git(folder, "diff", "--numstat", f"{base}...HEAD")
    if not out:
        return "0 files changed"
    lines = out.splitlines()
    code, tests, other = [0, 0], [0, 0], [0, 0]
    for line in lines:
        added, removed, path = line.split("\t", 2)
        if added == "-" or removed == "-":
            continue
        name = path.lower()
        bucket = tests if ("test" in name.split("/")[-1] or "/tests/" in f"/{name}") else other if name.endswith((".md", ".txt")) else code
        bucket[0] += int(added)
        bucket[1] += int(removed)
    parts = [f"+{code[0]}/-{code[1]} code"]
    if any(tests):
        parts.append(f"+{tests[0]}/-{tests[1]} tests")
    if any(other):
        parts.append(f"+{other[0]}/-{other[1]} docs")
    return f"{', '.join(parts)} ({len(lines)} {'file' if len(lines) == 1 else 'files'})"


def sync_copy(folder, commit):
    """Point a reviewer's worktree cleanly at `commit` for a second look."""
    git(folder, "reset", "--hard", commit)
    git(folder, "clean", "-fd")


def drop_copy(repo, folder, branch=""):
    """Remove a worktree if it holds nothing that isn't committed. Git refuses otherwise, and it stays."""
    try:
        commit = head(folder)
        git(repo, "worktree", "remove", folder)
        if branch:
            git(repo, "update-ref", "-d", f"refs/heads/{branch}", commit)
    except (RuntimeError, OSError):
        pass


def push(folder, branch):
    git(folder, "push", "origin", f"HEAD:refs/heads/{branch}")


def take_pushed(folder, branch):
    """Merge in commits others pushed to the branch, so the next push isn't rejected."""
    git(folder, "fetch", "origin", branch)
    if git(folder, "rev-list", f"HEAD..origin/{branch}"):
        try:
            git(folder, "merge", "--no-edit", f"origin/{branch}")
        except RuntimeError:
            with contextlib.suppress(RuntimeError):  # git may have refused to start: nothing to abort
                git(folder, "merge", "--abort")
            raise


def open_pull_request(folder, branch, base, title, body):
    known = json.loads(run("gh", "pr", "list", "--head", branch, "--state", "all", "--json", "url", cwd=folder))
    if known:
        return known[0]["url"]
    made = run("gh", "pr", "create", "--head", branch, "--base", base, "--title", title, "--body-file", "-",
               cwd=folder, text=body)  # fmt: skip
    return made.splitlines()[-1]


def comment(url, text):
    run("gh", "pr", "comment", url, "--body-file", "-", text=f"{text}\n\n{MARK}")


def look(url):
    """The pull request now: state, commits, conflict, checks, merge."""
    fields = "state,mergeable,headRefOid,baseRefOid,statusCheckRollup,mergeCommit,mergedAt"
    pr = json.loads(run("gh", "pr", "view", url, "--json", fields))
    checks = pr["statusCheckRollup"] or []
    results = [c.get("conclusion") or c.get("state") or "" for c in checks]
    pr["running"] = any(r in ("", "PENDING", "EXPECTED") for r in results)
    pr["failed"] = [c for c, r in zip(checks, results) if r in FAILED]
    return pr


def checks_on(url, commit):
    """Every check and commit status on a commit of the pull request's repo."""
    owner, repo = url.split("/")[3:5]
    page = f"{url.partition('/pull/')[0]}/commit/{commit}"  # for a status without a link of its own

    def read(kind, key):
        pages = json.loads(run("gh", "api", "--paginate", "--slurp", f"repos/{owner}/{repo}/commits/{commit}/{kind}"))
        return [c for page in pages for c in page[key]]

    found = [(c["name"], c["html_url"], c["conclusion"] or c["status"], c["status"] != "completed")
             for c in read("check-runs", "check_runs")]  # fmt: skip
    found += [(c["context"], c["target_url"], c["state"], c["state"] == "pending") for c in read("status", "statuses")]
    return [
        {"name": name, "link": link or page, "result": result, "running": running,
         "failed": not running and result not in ("success", "neutral", "skipped")}
        for name, link, result, running in found
    ]  # fmt: skip


def failed_log(url, check):
    link = check.get("detailsUrl") or check.get("targetUrl") or ""
    job = re.search(r"/actions/runs/\d+/job/(\d+)", link)
    if not job:
        return f"(not on GitHub Actions: {link})"
    repo = "/".join(url.split("/")[3:5])
    try:
        return run("gh", "run", "view", "--repo", repo, "--job", job[1], "--log-failed")[-8000:]
    except RuntimeError as error:
        return f"({error})"


def comments(url):
    """Every comment that isn't the Factory's own, oldest first, inline ones and reviews included.

    `trusted` is false for people with no access to the repo: on a public one anybody can comment,
    and what reaches the builder is acted on.
    """
    owner, repo, _, number = url.split("/")[3:7]
    found = []
    for kind in (f"issues/{number}/comments", f"pulls/{number}/reviews", f"pulls/{number}/comments"):
        pages = json.loads(run("gh", "api", "--paginate", "--slurp", f"repos/{owner}/{repo}/{kind}"))
        for c in (c for page in pages for c in page):
            if not c["body"] or MARK in c["body"] or c.get("state") == "PENDING":
                continue
            line = c.get("line") or c.get("original_line")
            found.append({
                "id": f"{kind.split('/')[0]}-{kind.split('/')[2]}-{c['id']}",
                "at": c.get("created_at") or c.get("submitted_at") or "",
                "who": c["user"]["login"],
                "where": f" on {c['path']}:{line}" if c.get("path") else "",
                "text": c["body"],
                "trusted": c["author_association"] in TRUSTED or c["user"]["type"] == "Bot",
            })  # fmt: skip
    return sorted(found, key=lambda c: c["at"])


def my_pull_requests():
    """The newest pull requests this GitHub account opened, in any repo."""
    fields = "url,title,state,createdAt,repository"
    return json.loads(run("gh", "search", "prs", "--author", "@me", "--sort", "created", "--limit", "50", "--json", fields))

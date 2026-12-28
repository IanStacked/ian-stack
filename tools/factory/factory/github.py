"""Git and GitHub: branches, pull requests, and what happens on them."""

import contextlib
import json
import re
import subprocess

MARK = "<!-- from the Factory -->"  # how the Factory knows its own comments; it posts as the person
PASSES = ("success", "neutral", "skipped")  # a check that finished any other way, such as cancelled, is not ready
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
LINE = "ready to land"  # the label that puts a pull request in line for Landing. A project uses Landing if it has it


def run(*command, cwd=None, text=None, timeout=120):
    try:
        done = subprocess.run(command, cwd=cwd, input=text, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{' '.join(command[:4])}: no answer in {timeout} seconds") from None
    if done.returncode:
        raise RuntimeError(f"{' '.join(command[:4])}: {(done.stderr or done.stdout).strip()[-2000:]}")
    return done.stdout.strip()


def git(folder, *args):
    return run("git", *args, cwd=folder, timeout=600)  # longer, because a commit or push also runs the project's own hooks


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


def unpushed(repo, branch, pushed):
    """The branch's newest commit here if it isn't part of `pushed`, the pull request's last one. Else ""."""
    here = git(repo, "for-each-ref", "--format=%(objectname)", f"refs/heads/{branch}")
    if not here or here == pushed:
        return ""
    git(repo, "fetch", "origin", pushed)  # somebody else may have pushed it, and the branch may be gone from GitHub
    return here if git(repo, "rev-list", f"{pushed}..{here}") else ""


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


def lands(folder):
    """Whether the project uses Landing."""
    return LINE in [label["name"] for label in json.loads(run("gh", "label", "list", "--limit", "1000", "--json", "name", cwd=folder))]


def can_use_landing(folder):
    """Whether Landing could push to the main branch: the person may, and GitHub doesn't want a pull request or checks first."""
    query = """query($owner: String!, $name: String!) { repository(owner: $owner, name: $name) { viewerPermission defaultBranchRef {
        rules(first: 100) { nodes { type } } branchProtectionRule { requiresApprovingReviews requiresStatusChecks } } } }"""
    asked = run("gh", "api", "graphql", "-f", f"query={query}", "-F", "owner={owner}", "-F", "name={repo}", cwd=folder)
    repo = json.loads(asked)["data"]["repository"]
    main = repo["defaultBranchRef"]
    rules = {rule["type"] for rule in main["rules"]["nodes"]}
    older = main["branchProtectionRule"] or {}  # branch protection, which isn't among the rules
    closed = rules & {"PULL_REQUEST", "REQUIRED_STATUS_CHECKS"} or any(older.values())
    return repo["viewerPermission"] in ("ADMIN", "MAINTAIN", "WRITE") and not closed


def join_line(url):
    run("gh", "pr", "edit", url, "--add-label", LINE)


def leave_line(url):
    pr = look(url)
    if pr["state"] == "OPEN" and pr["in_line"]:
        run("gh", "pr", "edit", url, "--remove-label", LINE)


def merged_into(repo, branch):
    """The branch that this one's pull request was merged into, or "" if it hasn't been merged."""
    merged = json.loads(run("gh", "pr", "list", "--head", branch, "--state", "merged", "--json", "baseRefName", cwd=repo))
    return merged[0]["baseRefName"] if merged else ""


def missing(repo, commit, branch):
    """Whether the branch on GitHub lacks this commit."""
    git(repo, "fetch", "origin", branch, commit)
    return bool(git(repo, "rev-list", "-1", commit, "--not", f"origin/{branch}"))


def aim(url, base):
    owner, repo, _, number = url.split("/")[3:7]
    run("gh", "api", "-X", "PATCH", f"repos/{owner}/{repo}/pulls/{number}", "-f", f"base={base}")


def comment(url, text):
    run("gh", "pr", "comment", url, "--body-file", "-", text=f"{text}\n\n{MARK}")


def look(url):
    """The pull request now: state, commits, conflict, checks, merge, and whether it is in line for Landing."""
    fields = "state,mergeable,headRefOid,baseRefOid,statusCheckRollup,mergeCommit,mergedAt,labels"
    pr = json.loads(run("gh", "pr", "view", url, "--json", fields))
    pr["in_line"] = LINE in [label["name"] for label in pr["labels"]]
    checks = [
        {"name": c.get("name") or c["context"], "workflow": c.get("workflowName"), "started": c.get("startedAt") or "",
         "link": c.get("detailsUrl") or c.get("targetUrl") or "", "result": (c.get("conclusion") or c.get("state") or "").lower()}
        for c in pr["statusCheckRollup"] or []
    ]  # fmt: skip
    for c in checks:
        c["running"] = c["result"] in ("", "pending", "expected")
    checks = newest_runs(url, pr["headRefOid"], checks)
    pr["running"] = any(c["running"] for c in checks)
    pr["failed"] = [c for c in checks if not c["running"] and c["result"] not in PASSES]
    return pr


def newest_runs(url, commit, checks):
    """Only the newest run of each check. The same job run for a push and for the pull request is two checks.

    One run can hold several jobs of the same name, and all of those count. GitHub already leaves out what a re-run replaced.
    """
    names = [(c["workflow"], c["name"]) for c in checks]
    if len(set(names)) == len(names):
        return checks
    repo = "/".join(url.split("/")[3:5])
    pages = json.loads(run("gh", "api", "--paginate", "--slurp", f"repos/{repo}/actions/runs?head_sha={commit}&per_page=100"))
    events = {str(r["id"]): r["event"] for page in pages for r in page["workflow_runs"]}
    newest, found = {}, []
    for c in checks:
        job = re.search(r"/actions/runs/(\d+)", c["link"])
        check = (c["workflow"], c["name"], events.get(job[1]) if job else None)
        ran = (int(job[1]),) if job else (0, c["running"], c["started"])  # run ids go up; other services have only the time
        found.append((check, ran, c))
        newest[check] = max(ran, newest.get(check, ran))
    return [c for check, ran, c in found if ran == newest[check]]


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
         "failed": not running and result not in PASSES}
        for name, link, result, running in found
    ]  # fmt: skip


def failed_log(url, check):
    job = re.search(r"/actions/runs/\d+/job/(\d+)", check["link"])
    if not job:
        return f"(not on GitHub Actions: {check['link']})"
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

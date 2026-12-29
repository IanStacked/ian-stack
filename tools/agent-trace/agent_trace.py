"""A record of what agents did in T3 Code chats."""

import argparse
import hashlib
import json
import os
import re
import signal
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

T3 = Path.home() / ".t3/userdata/statev2.sqlite"
LEAVE_OUT = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "shared-memory/leave-out"
HOMES = {"claudeAgent": "~/.claude", "codex": "~/.codex"}  # where a setup that names no folder keeps itself
P = "orchestration_v2_projection_"
SHOWN = 400  # characters of a command before `agent-trace <id>` cuts it

HELP = """\
A record of what agents did in T3 Code chats: every command and tool call, in order,
with how long each took when that was recorded, and the tokens used.

  agent-trace                       recent chats, latest activity first
  agent-trace <id>                  one chat in full: each request and what the agent ran for it
  agent-trace <id> <number>         one command or tool call, uncut
  agent-trace --json                everything in the period as JSON lines
  agent-trace <id> --json           one chat as JSON lines"""

NOTES = f"""\
An id is the six characters in the first column. The start of one works too, and so does
a whole T3 thread id.

--hours picks the chats that were active in that time. Each comes whole, including what it
did before then. When the records begin later than that, a line on stderr says so.

Reading the output
  "At work" is the time from the start to the end of each request, thinking included.
  Time that overlaps is counted once, both there and for time in tools.
  `agent-trace <id>` cuts commands at {SHOWN} characters and shows line breaks as ⏎.
  Folder names of 30 characters or more show as … there.
  "completed" is T3's word for a call that ended. A command can fail and still say so when
  its exit code was not recorded.
  "printed" is how many characters a command printed, as far as T3 kept them. It usually
  stops at about 30,000.
  One command can do several things, such as read, edit and test. Only the whole was timed.
  A call that started another agent has that agent's id beside it if its work is readable here.

Files changed
  T3 compares the git checkout before and after a request, so this counts what differs, whoever
  changed it. "?" and null mean it had nothing to compare: the folder is not a git checkout,
  or the request is not finished. Ignored files and files elsewhere are not seen.
  A count can be too low, and 0 can be wrong. T3 leaves out files it takes to have come from git,
  as with a pull, and a request that commits and then moves between commits can lose its own files
  that way. T3 also saves 0 when its comparison fails. `git show` on the commit or the pull
  request has the real change.

Tokens
  The total is everything the models read and wrote. Its parts:
    re-read  what was sent before and read again from the provider's cache. An agent sends its
             whole conversation again at every step, so this is usually most of the total.
    new      read for the first time, or put in the cache again
    written  the answers, thinking included
    other    work beside the main agent, such as compacting the conversation or agents running
             inside the request. It has no split, and only Claude's requests record it.
  These are not prices. A re-read token costs far less than a new one, a written one costs
  more, and models differ, so two equal totals can differ a lot in cost.
  "+" after a total, and "complete": false, mean it is known to leave something out: a request
  that is unfinished, was cut short or has no count, agents inside it that were not counted, or
  agents it started as T3 threads of their own. Those have their own totals, if readable here.
  "?", "not recorded" and null mean unknown, not zero.

JSON lines
  "line" says what each one is:
    chat     id, name, project, last (when it was last active), requests, work_ms,
             files_changed, tokens
    request  request (its number), model, status, ms, tools_ms, files_changed, tokens
    action   request, n (the number above), tool, input, ms, status, exit_code, printed
  The last two have "chat", the id they belong to, plus "project" and "at".
  They come in the same order as in `agent-trace <id>`, and "input" is not cut.
  A terminal command has the tool "command". For other tools "input" is JSON text.
  "tokens" is null or has total, reread, new, written, other and complete. A part is null when
  no request recorded it, and otherwise adds up the requests that did.
  Times are local, durations are milliseconds, and null means not recorded.
  A busy day is a few megabytes, most of it commands.

What is left out
  - Messages, reasoning, to-do lists and what commands printed. In tool inputs, fields
    that carry messages show only their length. Text inside a command stays.
  - Deleted chats, and chats that ever ran on a setup that ~/.config/shared-memory/leave-out
    names or that T3 Code no longer has. Where another chat names one, its id and title show as
    [hidden]. An earlier title, or a short one, can still show inside a command.
  - What looks like a key, token or password shows as [hidden]. That goes by a short list of
    patterns and does not catch everything.

It only reads T3's records on this computer, and changes nothing."""

# Tool inputs that hold a message to a person or an agent, something typed, or the title of what can be a private chat.
MESSAGES = {"answer", "answers", "body", "content", "htmlbody", "json", "message", "prompt", "question",
            "questions", "task", "text", "title", "value"}  # fmt: skip

NAMED = r"(?:password|passwd|passphrase|secret|token|credential|(?-i:_PASS)|(?:api|access|private|secret|auth)[_-]?key)"
# What a named secret can be. Nothing here crosses a line, so a mask can't take the steps after it.
VALUE = (
    r"""(?!\\?"?\$)"""  # $NAME gives nothing away
    r"""(?!\\?["'](?:\s|\\n|$|[;|&),\]}][^"'\n]*(?:\s|$)))"""  # a closing quote, as in: grep "token=" file
    r"""(?:"(?:\\[^\n]|[^"\\\n])*"?|'(?:(?!\\n)[^'\n])*'?|\\"(?:(?!\\n)[^"\n])*"?"""
    r"""|(?<!\w=[ ])[^\s"'\\`,;&|<>(){}\[\]]+(?![\w.]*[(\[]))"""  # not a call, nor the command in: TOKEN= make
)
# A private key without an END: the long runs that follow BEGIN, and headers like DEK-Info. Other text stays.
BEGIN = r"(-----BEGIN ([A-Z ]*PRIVATE KEY(?: BLOCK)?)-----)"
KEY_LINE = r"""(?:(?:\\+[nr]|\s|\\*["'],)[\s"'+\\]*)?(?:[\w+/=]{20,}|[\w-]+:[^\n\\]*)"""
SECRETS = [
    (re.compile(pattern, re.I), shown)
    for pattern, shown in (
        (rf"{BEGIN}[\s\S]*?(-----END \2-----)", r"\1[hidden]\3"),
        (rf"{BEGIN}(?:{KEY_LINE})+", r"\1[hidden]"),
        (r"\b(?:sk|rk|pk)[-_][\w-]{16,}|\b(?:gh[pousr]|github_pat|glpat|hf|npm|whsec|xox[a-z])[-_][\w-]{16,}", "[hidden]"),
        (r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bAIza[\w-]{30,}|\bya29\.[\w-]{20,}|\beyJ[\w-]{6,}\.[\w-]+\.[\w-]*", "[hidden]"),
        (r"(\bBearer[ \t]+)[\w.~+/=-]{8,}", r"\1[hidden]"),
        (r"(\bAuthorization\\?[\"']?\s*[:=]\s*\\?[\"']?(?:Basic|Token)[ \t]+)[\w.~+/=-]+", r"\1[hidden]"),
        (r"(://[^\s/:@\"']*:)[^\s/@\"'$]+(?=@)", r"\1[hidden]"),
        (rf"({NAMED}\\?[\"']?[ \t]*[:=][ \t]*){VALUE}", r"\1[hidden]"),
        (rf"((?<![\w-])--[\w-]*{NAMED}[ \t]+){VALUE}", r"\1[hidden]"),
        (r"(\s(?:-u|--user)[ \t]+[\"']?[^\s:\"'$]+:)[^\s\"'$]+", r"\1[hidden]"),
    )
]  # fmt: skip


def mask(text):
    for pattern, shown in SECRETS:
        text = pattern.sub(shown, text)
    return text


def connect(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("BEGIN")  # one moment in time for every query
    return db


def seconds(text):
    return datetime.fromisoformat(text).timestamp() if text else None


def local(at):
    return datetime.fromtimestamp(at).astimezone().isoformat(timespec="milliseconds")


def covered(spans):
    """Milliseconds inside at least one span."""
    last = total = 0
    for start, end in sorted(spans):
        total += max(0, end - max(start, last))
        last = max(last, end)
    return round(total * 1000)


def setups(db, t3, leave_out):
    """The setups whose chats may be read: those T3 Code has now, without the ones the person leaves out.

    A setup that is gone may have been a private one, so its chats stay out too."""
    try:
        named = [line.strip() for line in leave_out.read_text().splitlines()]
    except FileNotFoundError:
        named = []
    named = [name for name in named if name and name[0] != "#"]
    folders = {Path(name).expanduser().resolve() for name in named if not name.startswith("t3:")}
    if folders & {t3.resolve(), *t3.resolve().parents}:
        return []
    try:
        settings = json.loads((t3.parent / "settings.json").read_text())
    except FileNotFoundError:
        settings = {}
    # T3 Code has a setup for each kind of agent also without saying so in its settings. Its id is the kind's name.
    own = db.execute(f"SELECT DISTINCT driver FROM {P}provider_threads WHERE driver=provider_instance_id")
    found = []
    for name, setup in ({kind: {"driver": kind} for (kind,) in own} | settings.get("providerInstances", {})).items():
        home = (setup.get("config") or {}).get("homePath") or HOMES.get(setup.get("driver"))
        home = Path(home).expanduser().resolve() if home else None
        if f"t3:{name}" not in named and not (home and folders & {home / "projects", home, *home.parents}):
            found.append(name)
    return found


def private(db, ids):
    """Finds the thread ids and titles of the chats that may not be read, which other chats can name."""
    names = set()
    for tid, title in db.execute(f"SELECT thread_id,title FROM {P}threads"):
        if tid not in ids:
            # A short title, such as "Hi", is also an ordinary word. In JSON a title can be written with escapes.
            names |= {tid, *((title, json.dumps(title)[1:-1]) if title and len(title) >= 12 else ())}
    return re.compile("|".join(map(re.escape, sorted(names, key=len, reverse=True))) or "(?!)")


def collect(db, allowed, now):
    """Every chat that may be read, with its requests but not yet their actions."""
    # That is settled from the setup of every run, before any activity is read.
    threads = db.execute(
        f"""SELECT thread_id FROM {P}runs GROUP BY thread_id
            HAVING min(coalesce(provider_instance_id IN ({",".join("?" * len(allowed))}),0))=1""",
        allowed,
    ).fetchall()
    chats = []
    for (tid,) in threads:
        runs = db.execute(
            f"""SELECT r.run_id,r.status,r.completed_at,t.title,p.workspace_root,
                       coalesce(json_extract(r.payload_json,'$.startedAt'),r.requested_at) AS started,
                       json_extract(r.payload_json,'$.modelSelection.model') AS model
                FROM {P}runs r JOIN {P}threads t ON t.thread_id=r.thread_id
                LEFT JOIN projection_projects p ON p.project_id=t.project_id
                WHERE r.thread_id=? AND t.deleted_at IS NULL ORDER BY r.ordinal""",
            (tid,),
        ).fetchall()
        if not runs:
            continue
        requests = []
        for r in runs:
            start, end = seconds(r["started"]), seconds(r["completed_at"])
            requests.append({
                "run": r["run_id"], "model": r["model"], "status": r["status"], "start": start,
                "end": end or (now if r["status"] == "running" else start),
                "ms": round((end - start) * 1000) if end else None,
                "files": files_changed(db, r["run_id"]), "tokens": tokens_used(db, tid, r["run_id"]),
            })  # fmt: skip
        requests.sort(key=lambda r: r["start"])
        root, files = runs[0]["workspace_root"], [r["files"] for r in requests]
        chats.append({
            "id": hashlib.sha1(tid.encode()).hexdigest()[:6], "thread": tid, "name": mask(runs[0]["title"] or ""),
            "project": Path(root).name if root else "Scratch", "last": max(r["end"] for r in requests),
            "requests": requests, "work_ms": covered((r["start"], r["end"]) for r in requests),
            "files_changed": None if None in files else len(set().union(*files)),
            "tokens": add_tokens([r["tokens"] for r in requests]),
        })  # fmt: skip
    return sorted(chats, key=lambda c: -c["last"]), {c["thread"]: c["id"] for c in chats}


def tokens_used(db, tid, run):
    """What a request used. It can have had several attempts, and each one counts."""
    used = []
    for (usage,) in db.execute(
        f"""SELECT json_extract(p.payload_json,'$.turnTokenUsage') FROM {P}provider_turns p
            JOIN {P}run_attempts a ON a.attempt_id=p.run_attempt_id WHERE a.run_id=?""",
        (run,),
    ):
        u = json.loads(usage or "{}")
        read, again, written = (u.get(k) for k in ("inputTokens", "cachedInputTokens", "outputTokens"))
        other = u.get("otherUsage")  # not part of the counts above
        other = other and other["inputTokens"] + other["outputTokens"]
        known = [n for n in (read, written, other) if n is not None]
        used.append(known and {
            "total": sum(known), "reread": again, "new": None if None in (read, again) else read - again,
            "written": written, "other": other,
            "complete": u["usageStatus"] == "complete"
                        and (other is not None or not u["hasSubagents"]),
        })  # fmt: skip
    tokens = add_tokens(used)
    # An agent inside the request has a childThreadId too, but its tokens are in "other".
    elsewhere = db.execute(
        f"""SELECT 1 FROM {P}turn_items WHERE thread_id=? AND run_id=? AND type='subagent'
              AND json_extract(payload_json,'$.childThreadId') IS NOT NULL
              AND json_extract(payload_json,'$.origin')='app_owned'""",
        (tid, run),
    ).fetchone()
    return {**tokens, "complete": False} if tokens and elsewhere else tokens


def add_tokens(used):
    known = [u for u in used if u]
    if not known:
        return None
    parts = {k: [u[k] for u in known if u[k] is not None] for k in ("total", "reread", "new", "written", "other")}
    complete = len(known) == len(used) and all(u["complete"] for u in known)
    return {**{k: sum(v) if v else None for k, v in parts.items()}, "complete": complete}


def files_changed(db, run):
    """The files T3 found changed over the request, or None when it had no two snapshots to compare."""
    row = db.execute(
        f"""SELECT (SELECT json_group_array(json_extract(value,'$.path')) FROM json_each(now.payload_json,'$.files'))
            FROM {P}checkpoints now JOIN {P}checkpoints before
              ON before.checkpoint_id=json_extract(now.payload_json,'$.parentCheckpointId')
            WHERE now.run_id=? AND now.status='ready' AND before.status='ready'""",
        (run,),
    ).fetchone()
    return row and set(json.loads(row[0]))


def without_messages(value):
    if isinstance(value, list):
        return [without_messages(v) for v in value]
    if not isinstance(value, dict):
        return value
    return {
        k: f"({len(v if isinstance(v, str) else json.dumps(v))} characters left out)"
        if k.lower() in MESSAGES and v
        else without_messages(v)
        for k, v in value.items()
    }


def actions(db, chat, run, ids, hide):
    rows = db.execute(
        f"""SELECT type,status,updated_at,payload_json FROM {P}turn_items WHERE thread_id=? AND run_id=?
              AND type NOT IN ('assistant_message','user_message','reasoning','todo_list','checkpoint',
                               'notification','system_notice')
            ORDER BY coalesce(json_extract(payload_json,'$.startedAt'),updated_at),ordinal""",
        (chat["thread"], run),
    )
    for kind, status, updated, payload in rows:
        d = json.loads(payload)
        start, end = seconds(d.get("startedAt")), seconds(d.get("completedAt"))
        tool, given = kind, None
        if kind == "command_execution":
            tool, given = "command", d.get("input") or ""
            if given == "Preparing workspace":  # T3's own step, not something an agent ran
                tool, given = "workspace_setup", None
        elif kind == "dynamic_tool":
            tool, given = d.get("toolName") or kind, without_messages(d.get("input"))
        elif kind == "file_change":
            given = {"file": d.get("fileName"), "operation": d.get("operation")}
        elif kind == "web_search":
            given = d.get("patterns")
        elif kind == "subagent":
            child = d.get("childThreadId")
            given = {"title": "[hidden]" if child and child not in ids else d.get("title"), "id": ids.get(child)}
        if given is not None and not isinstance(given, str):
            given = json.dumps(given, ensure_ascii=False)
        yield {
            "at": start or end or seconds(updated),
            "ms": round((end - start) * 1000) if start and end else None,
            "tool": tool,
            "input": given and mask(hide.sub("[hidden]", given)),
            "status": status,
            "exit_code": d.get("exitCode"),
            "printed": len(d["output"]) if tool == "command" and d.get("output") is not None else None,
        }


def lines(db, chat, ids, hide):
    """A chat from start to end: each request followed by its actions."""
    number = 0
    for n, request in enumerate(chat["requests"], 1):
        about, at, end = {"chat": chat["id"], "project": chat["project"], "request": n}, request["start"], request["end"]
        found = list(actions(db, chat, request["run"], ids, hide))
        # What an agent started can outlast the request. Only the time inside it counts here.
        spans = [(max(a["at"], at), min(a["at"] + a["ms"] / 1000, end)) for a in found if a["ms"]]
        yield {
            "line": "request", **about, "at": at, "ms": request["ms"], "tools_ms": covered(spans),
            "model": request["model"], "status": request["status"],
            "files_changed": None if request["files"] is None else len(request["files"]),
            "tokens": request["tokens"],
        }  # fmt: skip
        for a in found:
            number += 1
            yield {"line": "action", **about, "n": number, **a}


def summary(chat):
    keys = ("id", "name", "project", "last", "work_ms", "files_changed", "tokens")
    return {"line": "chat", **{k: chat[k] for k in keys}, "requests": len(chat["requests"])}


def took(ms):
    if ms is None:
        return "time not recorded"
    if ms < 59950:
        return f"{ms / 1000:.1f}s"
    minutes, secs = divmod(round(ms / 1000), 60)
    return f"{minutes // 60}h {minutes % 60}m" if minutes >= 60 else f"{minutes}m {secs}s"


def short(n):
    return str(n) if n < 1000 else f"{n / 1000:.0f}k" if n < 999_500 else f"{n / 1e6:.1f}M"


def total(tokens):
    return short(tokens["total"]) + ("" if tokens["complete"] else "+") if tokens else "?"


def spent(tokens):
    if not tokens:
        return "tokens: not recorded"
    parts = (("reread", "re-read"), ("new", "new"), ("written", "written"), ("other", "other"))
    return f"tokens: {total(tokens)} ({', '.join(f'{short(tokens[k])} {name}' for k, name in parts if tokens[k] is not None)})"


def clock(at, day=True):
    return datetime.fromtimestamp(at).strftime("%b %d %H:%M:%S" if day else "%H:%M:%S")


def outcome(line):
    return f"exit {line['exit_code']}" if line["exit_code"] else line["status"]


def printed(line):
    return "" if line["printed"] is None else f"{line['printed']:,} printed"


def text(line):
    """A line of `agent-trace <id>`."""
    if line["line"] == "action":
        given = re.sub(r"(?<=/)[\w.%+-]{30,}(?=/)", "…", line["input"] or "").strip().replace("\n", " ⏎ ")
        if len(given) > SHOWN:
            given = f"{given[:SHOWN]}… ({len(given) - SHOWN} more characters)"
        given = f"$ {given}" if line["tool"] == "command" else f"{line['tool']} {given}"
        return f"{line['n']:>5}  {clock(line['at'], day=False)}  {took(line['ms']):>7}  {outcome(line):<9}  {printed(line):>14}  {given}"
    files = "not recorded" if line["files_changed"] is None else line["files_changed"]
    return (
        f"\n{clock(line['at'])}  request {line['request']}  {line['status']}, {took(line['ms'])}, "
        f"{took(line['tools_ms'])} of it in tools, files changed: {files}, {line['model']}, {spent(line['tokens'])}"
    )


def row(chat):
    requests = f"{len(chat['requests'])} request{'' if len(chat['requests']) == 1 else 's'}"
    files = "?" if chat["files_changed"] is None else chat["files_changed"]
    when, worked = clock(chat["last"])[:-3], took(chat["work_ms"])
    return f"{chat['id']}  {when}  {chat['project'][:16]:<16}  {requests:<12}  {worked:>7}  {total(chat['tokens']):>7}  {files:>5}  {chat['name']}"


def find(chats, wanted):
    found = [c for c in chats if wanted in (c["id"], c["thread"])] or [c for c in chats if c["id"].startswith(wanted)]
    if len(found) == 1:
        return found[0]
    if not found:
        sys.exit(f"No chat here has the id {wanted}. `agent-trace --hours 720` lists the last 30 days.")
    # Two chats can share a short id. Their whole thread ids still tell them apart.
    same = len({c["id"] for c in found}) == 1
    options = "\n".join(row(c) + (f"  {c['thread']}" if same else "") for c in found)
    sys.exit(f"{wanted} matches {len(found)} of them. Use more of the id, or the whole thread id:\n{options}")


def main(argv=None, t3=T3, leave_out=LEAVE_OUT):
    parser = argparse.ArgumentParser(
        prog="agent-trace", description=HELP, epilog=NOTES, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("id", nargs="?", help="a chat")
    parser.add_argument("number", nargs="?", type=int, help="one command or tool call in it")
    parser.add_argument("--hours", type=float, default=24, help="how far back to look without an id (default: 24)")
    parser.add_argument("--project", help="only this project, without an id")
    parser.add_argument("--json", action="store_true", help="JSON lines")
    args = parser.parse_args(argv)
    now = datetime.now().timestamp()

    def show(line):
        if args.json:
            line = {k: local(v) if k in ("at", "last") else v for k, v in line.items()}
            print(json.dumps(line, ensure_ascii=False))
        else:
            print(text(line))

    with closing(connect(t3)) as db:
        chats, ids = collect(db, setups(db, t3, leave_out), now)
        hide = private(db, ids)
        if args.id:
            chat = find(chats, args.id)
            if args.number is not None:
                line = next((x for x in lines(db, chat, ids, hide) if x.get("n") == args.number), None)
                if not line:
                    sys.exit(f"{chat['id']} has no command or tool call {args.number}.")
                if args.json:
                    show(line)
                else:
                    print(f"{clock(line['at'])}  {took(line['ms'])}  {outcome(line)}  {printed(line)}  {line['tool']}\n{line['input'] or ''}")
                return
            chats = [chat]
        else:
            since = now - args.hours * 3600
            begin = min((t["start"] for c in chats for t in c["requests"]), default=since)
            if begin > since:
                print(f"The records here begin {clock(begin)}, later than the {args.hours:g} hours asked for.", file=sys.stderr)
            chats = [c for c in chats if c["last"] >= since and args.project in (None, c["project"])]
        if args.json:
            for chat in chats:
                show(summary(chat))
                for line in lines(db, chat, ids, hide):
                    show(line)
        elif args.id:
            print(f"chat {chat['id']}  {chat['name']}\n{chat['project']}\n{spent(chat['tokens'])}")
            for line in lines(db, chat, ids, hide):
                show(line)
        elif chats:
            print(f"{'id':<6}  {'last active':<12}  {'project':<16}  {'':<12}  {'at work':>7}  {'tokens':>7}  {'files':>5}  name")
            print("\n".join(map(row, chats)))
        else:
            print(f"Nothing in the last {args.hours:g} hours{f' for the project {args.project}' if args.project else ''}.")


def run():
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # `agent-trace | head` ends quietly
    try:
        main()
    except (sqlite3.Error, OSError, ValueError) as error:
        sys.exit(f"Could not read the records: {error}")


if __name__ == "__main__":
    run()

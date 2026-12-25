"""`factory run`: starts each task's thread, and shows Agent Trace on a local page."""

import signal
import sys
import threading
import time
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import github, guard, pipeline, room, store

STYLE = """
:root { color-scheme: light dark; --line: #8884; --dim: #777; --accent: #b4530a; }
body { font: 16px/1.5 system-ui, sans-serif; max-width: 760px; margin: 0 auto; padding: 20px 16px 60px; }
h1 { font-size: 22px; } h2 { font-size: 16px; margin-top: 36px; }
a { color: inherit; } .dim { color: var(--dim); font-size: 14px; }
.row { display: block; padding: 12px 0; border-top: 1px solid var(--line); text-decoration: none; overflow-wrap: anywhere; }
.state { font-size: 13px; font-weight: 600; } .waiting, .held, .bad { color: var(--accent); }
details { border-top: 1px solid var(--line); padding: 10px 0; } summary { cursor: pointer; overflow-wrap: anywhere; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; font-size: 15px; margin: 10px 0 4px; }
.output { font: 13px/1.5 ui-monospace, monospace; }
"""

SAYS = {
    "request": "Request saved", "to builder": "Given to the builder", "from builder": "Builder finished",
    "tests": "Tests", "to reviewer": "Given to a fresh reviewer", "from reviewer": "Reviewer",
    "waiting for room": "Waiting for room", "paused": "Paused", "running": "Running",
    "question": "Question", "stopped": "Stopped", "answer": "Answer", "error": "Error, trying again",
    "pull request": "Pull request opened", "comment": "Comment on the pull request", "failed check": "Failed check",
    "conflict": "Conflict", "reply": "Reply posted", "ready": "Ready to merge", "merged": "Merged", "closed": "Closed",
    "after merge": "After the merge",
}  # fmt: skip


def shell(title, body):
    return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)}</title>
<style>{STYLE}</style>{body}</html>"""


def when(at):
    return f"{datetime.fromtimestamp(at):%b %d, %H:%M}"


def link(url, text):
    return f'<a href="{escape(url)}">{escape(text)}</a>'


def held(task):
    """Why a task is waiting for room or paused, if it is."""
    step = store.held(task["id"])
    return f'<br><span class="held">{escape(step["text"])}</span> <span class="dim">{when(step["at"])}</span>' if step else ""


def home():
    tasks = store.tasks()
    rows = "".join(
        f'<a class="row" href="/task/{t["id"]}"><span class="state {t["state"]}">{t["state"]}</span> '
        f'<span class="dim">{escape(t["repo"].rsplit("/", 1)[-1])}, {when(t["created"])}</span><br>'
        f"{escape(t['request'].strip()[:160])}{held(t)}</a>"
        for t in tasks
    )
    made = {t["pr"] for t in tasks}
    if isinstance(skipped.found, str):
        others = f'<p class="bad">Could not read GitHub: {escape(skipped.found)}</p>'
    else:
        others = "".join(
            f'<a class="row" href="{escape(p["url"])}">{escape(p["title"])}<br><span class="dim">'
            f"{escape(p['repository']['nameWithOwner'])}, {p['state'].lower()}, {p['createdAt'][:10]}</span></a>"
            for p in skipped.found if p["url"] not in made
        )  # fmt: skip
    return shell("Agent Trace", f"""<meta http-equiv="refresh" content="30"><h1>Agent Trace</h1>{rows or '<p class="dim">No tasks yet.</p>'}
<h2>Pull requests that skipped the Factory</h2>
<p class="dim">From the newest 50 this GitHub account opened, in any project.</p>{others}""")


def summary(s):
    data, label = s["data"], SAYS.get(s["kind"], s["kind"])
    if s["kind"] == "tests" and data["command"]:
        label += f": {data['ending']}"
    if s["kind"] == "from reviewer":
        label += ": pass" if data["verdict"] == "pass" else f": {len(data['problems'])} to fix"
    if s["kind"] == "from builder" and data["status"] == "question":
        label = "Builder asked a question"
    if s["kind"] == "note":
        label = s["text"].splitlines()[0][:120]
    bad = s["kind"] in ("question", "stopped", "error", "failed check", "conflict") or data.get("passed") is False
    who = f", {data['model']}" if data.get("model") else ""
    return f'<span class="{"bad" if bad else ""}">{escape(label)}</span> <span class="dim">{when(s["at"])}{escape(who)}</span>'


def trace(task):
    steps = store.steps(task["id"])
    rows = "".join(
        f"<details{' open' if s['kind'] in ('request', 'question', 'stopped', 'answer') else ''}>"
        f"<summary>{summary(s)}</summary><pre{' class="output"' if s['kind'] in ('tests', 'failed check') else ''}>{escape(s['text'])}</pre></details>"
        for s in steps
    )
    pr = f"<p>{link(task['pr'], task['pr'])}</p>" if task["pr"] else ""
    return shell(f"Task {task['id']}", f"""<p class="dim"><a href="/">Agent Trace</a></p>
<h1>Task {task["id"]}: <span class="{task["state"]}">{task["state"]}</span></h1>{pr}
<p class="dim">{escape(task["repo"])}<br>Builder {escape(task["builder"])}, reviewer {escape(task["reviewer"])}{held(task)}</p>{rows}""")


class skipped:
    """The account's pull requests, read every five minutes so the page never waits on GitHub."""

    found = []

    @classmethod
    def keep_reading(cls):
        while True:
            try:
                cls.found = github.my_pull_requests()
            except Exception as error:  # noqa: BLE001 - shown on the page
                cls.found = str(error)
            time.sleep(300)


class Page(BaseHTTPRequestHandler):
    def do_GET(self):
        task = store.get(self.path.removeprefix("/task/"))
        body = home() if self.path == "/" else trace(task) if task else None
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write((body or "Not found").encode())

    def log_message(self, *args):
        pass


def serve(args):
    lock = store.hold_lock()
    if not lock:
        sys.exit("The Factory is already running.")
    guard.install()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=skipped.keep_reading, daemon=True).start()
    threading.Thread(target=room.keep_looking, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())  # so that a stop gets to `finally`
    print(f"The Factory is running. Agent Trace: http://127.0.0.1:{args.port}", flush=True)
    try:
        work()
    finally:
        room.stop()


def work():
    running = {}
    while True:
        for task in store.tasks():
            alive = task["id"] in running and running[task["id"]].is_alive()
            if task["state"] not in pipeline.OVER and not alive:
                running[task["id"]] = threading.Thread(target=pipeline.run, args=(task["id"],), daemon=True)
                running[task["id"]].start()
        time.sleep(2)

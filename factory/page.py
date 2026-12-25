"""`factory run`: starts each task's thread, and shows Agent Trace on a local page."""

import json
import signal
import sys
import threading
import time
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import inf
from urllib.parse import parse_qs

from . import github, guard, pipeline, room, store, t3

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
.runs { margin: 0; } .runs dt { font-size: 14px; color: var(--dim); } .runs dd { margin: 0 0 8px; overflow-wrap: anywhere; }
fieldset { border: 1px solid var(--line); border-radius: 8px; margin: 20px 0; padding: 0 16px; min-width: 0; } legend { font-weight: 600; }
fieldset select { width: 100%; }
label { display: block; margin: 16px 0; } select, input { display: block; max-width: 100%; box-sizing: border-box; } select, input, button { font: inherit; }
"""

SAYS = {
    "request": "Request saved", "to builder": "Given to the builder", "from builder": "Builder finished",
    "tests": "Tests", "to reviewer": "Given to the reviewer", "from reviewer": "Reviewer",
    "review": "Sent to the home chat", "waiting for room": "Waiting for room", "paused": "Paused", "running": "Running",
    "question": "Question", "stopped": "Stopped", "answer": "Home chat decided", "error": "Error, trying again",
    "pull request": "Pull request opened", "comment": "Comment on the pull request", "failed check": "Failed check",
    "conflict": "Conflict", "reply": "Reply posted", "ready": "Ready to merge", "merged": "Merged", "closed": "Closed",
    "after merge": "After the merge", "cancelled": "Cancelled",
}  # fmt: skip

NUMBERS = {
    "Limits for a task": {
        "test_timeout_minutes": "Minutes before a test run is stopped, not counting time paused",
        "poll_seconds": "Seconds between looks at an open pull request",
        "after_merge_start_minutes": "Minutes to wait after a merge if no checks start",
        "after_merge_max_minutes": "Minutes to wait after a merge if checks are still running",
    },
    "Room on the computer": {
        "start_free_memory_pct": "Free memory needed to start or resume a step, in %",
        "pause_free_memory_pct": "Free memory below which test runs are paused, in %",
        "max_cpu_busy_pct": "Processor use at which no step starts or resumes, in %",
        "step_gap_seconds": "Seconds between starting steps",
    },
}
LABELS = {name: label for group in NUMBERS.values() for name, label in group.items()}

# A model has its own effort levels, so choosing another model shows that one's, at its built-in level.
EFFORT_SCRIPT = """<script>
for (const model of document.querySelectorAll("select[name=builder], select[name=reviewer]")) model.onchange = () => {
  const { builtIn, levels } = model.selectedOptions[0].dataset;
  model.form[model.name + "_effort"].replaceChildren(new Option(builtIn, ""), ...JSON.parse(levels).map(level => new Option(level, level)));
};
</script>"""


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
        f'<a class="row" href="task/{t["id"]}"><span class="state {t["state"]}">{t["state"]}</span> '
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
    return shell("Agent Trace", f"""<meta http-equiv="refresh" content="30"><h1>Agent Trace</h1><p class="dim"><a href="settings">Settings</a></p>{rows or '<p class="dim">No tasks yet.</p>'}
<h2>Pull requests that skipped the Factory</h2>
<p class="dim">From the newest 50 this GitHub account opened, in any project.</p>{others}""")


def summary(s):
    data, label = s["data"], SAYS.get(s["kind"], s["kind"])
    if s["kind"] == "tests" and data.get("command"):
        label += f": {data['ending']}"
    if s["kind"] == "from reviewer":
        if "verdict" in data:  # older records from before advisory reviews
            label += ": pass" if data["verdict"] == "pass" else f": {len(data.get('problems', []))} to fix"
        else:
            breaks, can_go = len(data.get("breaks", [])), len(data.get("can_go", []))
            if not breaks and not can_go:
                label += ": clean"
            else:
                parts = ([f"{breaks} breaks"] if breaks else []) + ([f"{can_go} can go"] if can_go else [])
                label += ": " + ", ".join(parts)
    if s["kind"] == "answer" and data.get("decision"):
        label = f"Home chat: {data['decision']}"
    if s["kind"] == "from builder" and data.get("status") == "question":
        label = "Builder asked a question"
    if s["kind"] == "note":
        label = s["text"].splitlines()[0][:120]
    bad = s["kind"] in ("question", "stopped", "error", "failed check", "conflict") or data.get("passed") is False
    who = f", {t3.named(data['model'], data.get('effort'))}" if data.get("model") else ""
    return f'<span class="{"bad" if bad else ""}">{escape(label)}</span> <span class="dim">{when(s["at"])}{escape(who)}</span>'


def trace(task):
    steps = store.steps(task["id"])
    rows = "".join(
        f"<details{' open' if s['kind'] in ('request', 'review', 'question', 'stopped', 'answer') else ''}>"
        f"<summary>{summary(s)}</summary><pre{' class="output"' if s['kind'] in ('tests', 'failed check') else ''}>{escape(s['text'])}</pre></details>"
        for s in steps
    )
    runs = "".join(f"<dt>{role.title()}</dt><dd>{escape(t3.named(task[role], task[f'{role}_effort']))}</dd>" for role in ("builder", "reviewer"))
    pr = f"<p>{link(task['pr'], task['pr'])}</p>" if task["pr"] else ""
    return shell(f"Task {task['id']}", f"""<p class="dim"><a href="../">Agent Trace</a></p>
<h1>Task {task["id"]}: <span class="{task["state"]}">{task["state"]}</span></h1>{pr}
<dl class="runs">{runs}</dl>
<p class="dim">{escape(task["repo"])}{held(task)}</p>{rows}""")


def settings(saved=False):
    offered, now, numbers = t3.models(), store.settings(), store.config()

    def built_in(model):
        if not model["levels"]:
            return "No levels to choose from"
        return f"Built-in: {model['built_in']}" if model["built_in"] else "Built-in"

    def pick(name, first, options, chosen):
        """A select with an empty first option. `options` is the text and attributes of each of the others."""
        others = "".join(
            f'<option value="{escape(value)}"{" selected" if value == chosen else ""}{attributes}>{escape(text)}</option>'
            for value, (text, attributes) in options.items()
        )
        if chosen and chosen not in options:
            others += f"<option selected disabled>{escape(chosen)} (not offered now)</option>"
        return f'<select name="{name}">{first}{others}</select>'

    def choice(role):
        no_model = "Choose a model first"
        model, effort = now.get(role, ""), now.get(f"{role}_effort", "")
        models = {
            name: (f"{name} ({m['label']})", f' data-built-in="{escape(built_in(m))}" data-levels="{escape(json.dumps(m["levels"]))}"')
            for name, m in offered.items()
        }
        text = built_in(offered[model]) if model in offered else "Built-in" if model else no_model
        levels = {level: (level, "") for level in offered[model]["levels"]} if model in offered else {}
        none = f'<option value="" data-built-in="{no_model}" data-levels="[]">None</option>'
        return f"""<fieldset><legend>Default {role}</legend>
<label>Model{pick(role, none, models, model)}</label>
<label>Effort{pick(f"{role}_effort", f'<option value="">{escape(text)}</option>', levels, effort)}</label></fieldset>"""

    def number(name, label):
        low, high = store.RANGES[name]
        most = "" if high == inf else f' max="{high}"'
        instead = ""
        if name == "poll_seconds" and pipeline.POLL is not None:
            instead = f'<span class="dim">Not used now: FACTORY_POLL is set, so it is {pipeline.POLL}.</span>'
        return f'<label>{label}<input type="number" name="{name}" value="{numbers[name]}" min="{low}"{most} required>{instead}</label>'

    groups = "".join(f"<h2>{title}</h2>{''.join(number(*field) for field in group.items())}" for title, group in NUMBERS.items())
    return shell("Settings", f"""<p class="dim"><a href="./">Agent Trace</a></p><h1>Settings</h1>
<p class="dim">A new task uses these models and efforts unless it names others.</p>{"<p>Saved.</p>" if saved else ""}
<form method="post" action="settings" autocomplete="off">{choice("builder")}{choice("reviewer")}{groups}<button>Save</button></form>{EFFORT_SCRIPT}""")


def save_settings(form):
    """Save the posted settings. Returns what is wrong with them, if anything.

    An empty model clears the default. What isn't posted stays: browsers leave out a choice that is not offered now.
    """
    offered, saved, chosen = t3.models(), store.settings(), {}
    for role in ("builder", "reviewer"):
        before, before_effort = saved.get(role, ""), saved.get(f"{role}_effort", "")
        model = form.get(role, [before])[0]
        # An effort belongs to its model, so without a new one it stays only if the model does.
        effort = form.get(f"{role}_effort", [before_effort if model == before else ""])[0] if model else ""
        if model and (model, effort) != (before, before_effort) and (why := t3.refusal(offered, model, effort)):
            return why
        chosen |= {role: model, f"{role}_effort": effort}
    numbers = {}
    for name in [name for name in LABELS if name in form]:
        try:
            numbers[name] = int(form[name][0])
        except ValueError:
            return f"{LABELS[name]}: this must be a whole number."
        if not store.fits(name, numbers[name]):
            low, high = store.RANGES[name]
            return f"{LABELS[name]}: this must be " + (f"{low} or more." if high == inf else f"from {low} to {high}.")
    now = {**store.config(), **numbers}
    if now["pause_free_memory_pct"] >= now["start_free_memory_pct"]:
        return "The free memory below which test runs are paused must be less than the free memory needed to start a step."
    if now["after_merge_max_minutes"] < now["after_merge_start_minutes"]:
        return "The wait after a merge if checks are still running can't be shorter than the wait if no checks start."
    in_order = dict.fromkeys(["builder", "builder_effort", "reviewer", "reviewer_effort", *store.DEFAULTS])
    new = {**in_order, **saved, **chosen, **numbers}
    store.save_settings({name: value for name, value in new.items() if value not in (None, "")})
    return ""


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
        if self.path in ("/settings", "/settings?saved"):
            return self.reply(200, settings(saved=self.path.endswith("saved")))
        task = store.get(self.path.removeprefix("/task/"))
        body = home() if self.path == "/" else trace(task) if task else None
        self.reply(200 if body else 404, body or "Not found")

    def do_POST(self):
        if self.path != "/settings":
            return self.reply(404, "Not found")
        # A browser says which site a form was on. Another site's form could otherwise post here.
        if self.headers.get("Origin", "").partition("://")[2] not in ("", self.headers.get("Host")):
            return self.reply(403, "This came from another site.")
        wrong = save_settings(parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode(), keep_blank_values=True))
        if wrong:
            return self.reply(400, shell("Settings", f'<p class="bad">{escape(wrong)}</p><p><a href="settings">Settings</a></p>'))
        self.send_response(303)
        self.send_header("Location", "settings?saved")
        self.end_headers()

    def reply(self, status, body):
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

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

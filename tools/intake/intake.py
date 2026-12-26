#!/usr/bin/env python3
"""Opens a chat when something breaks. See README.md."""

import argparse
import fcntl
import json
import os
import plistlib
import signal
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import t3
import words

HERE = Path(__file__).resolve().parent
CONFIG = Path.home() / ".config/intake"
RECORD = Path.home() / ".local/share/intake/record.json"
UNITS = Path.home() / ".config/systemd/user"  # Linux
AGENT = Path.home() / "Library/LaunchAgents/com.ianstacked.intake.plist"  # macOS

HOUR = 3600
WEEK = 7 * 24 * HOUR
TIME_LIMIT = 30  # seconds for a wake, and for the phone


class Broken(Exception):
    """A wake, the phone or a setting that doesn't work. The text says why."""


# The record: {"at": when the last run was, "homes": {...}}. A home is one wake in one project, and has one chat.
# A problem in it has "twice": two runs in a row saw it, "missed": how many runs in a row haven't seen it since,
# "told": the chat that knows about it, and "rang": whether the phone does. It stays until both know that it is over.


def load():
    record = json.loads(RECORD.read_text()) if RECORD.exists() else {"at": 0, "homes": {}}
    for home in record["homes"].values():  # one from before the phone had its own state
        if "called" not in home:
            home["called"] = 0
            for problem in home["problems"].values():
                problem |= {"missed": 0, "rang": False, "told": home["chat"] if problem["told"] else ""}
    return record


def save(record):
    new = RECORD.with_suffix(".new")
    new.write_text(json.dumps(record, indent=1))
    new.replace(RECORD)


# Running the wakes


def run_file(file, text=""):
    """Run one of the person's own programs and return what it printed."""
    pipe = subprocess.PIPE
    try:
        process = subprocess.Popen(
            [file], stdin=pipe, stdout=pipe, stderr=pipe, cwd=CONFIG, start_new_session=True,
            encoding="utf-8", errors="replace",
        )  # fmt: skip
    except OSError as error:
        raise Broken(f"It can't be started: {error}") from None
    with process:
        try:
            printed, complaint = process.communicate(text, TIME_LIMIT)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)  # and whatever it started
            raise Broken(f"It was stopped after {TIME_LIMIT} seconds.") from None
    if process.returncode:
        raise Broken(f"It failed with exit code {process.returncode}.\n{complaint[-1000:]}")
    return printed


def read_problems(printed):
    """What a wake printed, as {project: {id: problem}}."""
    found = {}
    try:
        listed = json.loads(printed)
        if not isinstance(listed, list):
            raise ValueError("not a list")
        for item in listed:
            name, project, title, text = (item[key] for key in ("id", "project", "title", "text"))
            folder = Path(project).expanduser()
            if not (isinstance(name, str) and words.title(title) and folder.is_absolute() and folder.is_dir()):
                raise ValueError("a problem needs an id, a title and the full path of a folder")
            problem = {"title": words.title(title), "text": words.body(text)}
            found.setdefault(str(folder.resolve()), {})[name] = problem
    except Exception as error:  # whatever a wake prints, the others keep working
        raise Broken(f"It didn't print a list of problems ({error!r}). It printed:\n{printed}") from None
    return found


def run_wakes():
    """Every wake at the same time. Returns {(wake, project): {id: problem}} and the names of the broken wakes."""

    def run_wake(file):
        try:
            return read_problems(run_file(file))
        except Broken as why:
            return why

    wakes = [f for f in sorted(CONFIG.glob("wakes/[!.]*")) if f.is_file() and os.access(f, os.X_OK)]
    with ThreadPoolExecutor(max(1, len(wakes))) as pool:
        results = list(pool.map(run_wake, wakes))
    found, broken = {}, {}
    for file, result in zip(wakes, results):
        if isinstance(result, Broken):
            title = words.title(f"The wake {file.name} is broken")
            broken[file.name] = {"title": title, "text": words.body(f"{file}\n{result}")}
        else:
            found |= {(file.name, project): problems for project, problems in result.items()}
    if broken:
        found["", str(HERE)] = broken  # Intake is the one reporting these, so they share one chat
    return found, set(broken)


def take_in(homes, found, broken):
    """Note for each problem whether two runs in a row have seen it, and how many have missed it since."""
    for wake, project in found:
        empty = {"wake": wake, "project": project, "chat": "", "tried": 0, "called": 0, "problems": {}}
        homes.setdefault(f"{wake}:{project}", empty)
    for home in homes.values():
        problems = home["problems"]
        if home["wake"] in broken:  # nobody knows what is over
            home["problems"] = {name: p for name, p in problems.items() if p["twice"] or p["told"] or p["rang"]}
            continue
        seen = found.get((home["wake"], home["project"]), {})
        for name, problem in problems.items():
            if name not in seen:
                problem["missed"] += 1
                problem["twice"] = problem["twice"] and problem["missed"] < 2
        for name, problem in seen.items():
            old = problems.get(name, {"twice": False, "missed": 1, "told": "", "rang": False})
            problems[name] = {**old, **problem, "twice": old["twice"] or not old["missed"], "missed": 0}


def is_new(problem):
    return problem["twice"] and not problem["missed"]


def is_over(problem):
    return problem["missed"] and not problem["twice"]


# Telling the chat and the phone


def headline(problems):
    return problems[0]["title"] + (f" and {len(problems) - 1} more" if len(problems) > 1 else "")


def settings():
    """The provider and model for new chats. Without the file, T3 Code uses the project's own."""
    file = CONFIG / "settings.toml"
    if not file.exists():
        return {}
    try:
        chosen = tomllib.loads(file.read_text())
    except ValueError as error:
        raise Broken(f"{file}: {error}") from None
    if set(chosen) != {"provider", "model"}:
        raise Broken(f"{file} needs provider and model, and nothing else")
    return chosen


def tell_chat(home, keep):
    """Tell the home's chat what it hasn't heard, or open one. At most one attempt an hour. `keep` saves the record."""
    now, before = time.time(), home["tried"]
    new = [problem for problem in home["problems"].values() if is_new(problem) and not problem["told"]]
    if not new or now - before < HOUR:
        return
    state = t3.state(home["chat"]) if home["chat"] and now - before <= WEEK else "gone"
    if state == "asking":
        return  # the report would be taken as the person's answer, so it waits for theirs
    if state == "gone":
        home["chat"] = ""
    chosen = settings()
    report = words.report(home["wake"], home["project"], new)
    home["tried"] = now
    keep()
    try:
        if home["chat"]:
            t3.send(home["chat"], words.LATER.format(report=report))
        else:
            home["chat"] = t3.start(home["project"], headline(new), words.OPENING.format(report=report), **chosen)
    except t3.Refused:
        home["tried"] = before
        raise
    for problem in new:
        problem["told"] = home["chat"]
    keep()


def tell_chat_it_is_over(home, keep):
    """Tell each chat which of the problems it was told are over."""
    over = [problem for problem in home["problems"].values() if problem["told"] and is_over(problem)]
    for chat in {problem["told"]: None for problem in over}:
        state = t3.state(chat)
        if state == "asking":
            continue
        ended = [problem for problem in over if problem["told"] == chat]
        for problem in ended:
            problem["told"] = ""
        keep()  # first, so that a note without an answer is not sent twice
        if state == "gone":
            continue
        titles = [{**problem, "text": ""} for problem in ended]
        try:
            t3.send(chat, words.RESOLVED.format(report=words.report(home["wake"], home["project"], titles)))
        except t3.Refused:
            for problem in ended:
                problem["told"] = chat
            raise


def call_phone(home, keep):
    """One line for what is over, and at most once an hour one for what is new."""
    file, now = CONFIG / "phone", time.time()
    problems = home["problems"].values()
    over = [problem for problem in problems if problem["rang"] and is_over(problem)]
    if not file.exists():
        for problem in over:
            problem["rang"] = False
        return
    new = [problem for problem in problems if is_new(problem) and not problem["rang"]]
    if now - home["called"] < HOUR:
        new = []
    project = words.one_line(os.path.basename(home["project"]))
    for some, line in ((over, f"Resolved in {project}"), (new, project)):
        if not some:
            continue
        try:
            run_file(file, f"{line}: {headline(some)}\n")
        except Broken as why:
            raise Broken(f"{file}: {why}") from None
        for problem in some:
            problem["rang"] = some is new
        if some is new:
            home["called"] = now
        keep()


def run():
    """One look at everything. Returns whether something couldn't be sent."""
    RECORD.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(RECORD.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        record = load()
        take_in(record["homes"], *run_wakes())
        record["at"] = time.time()
        failed = False
        homes = record["homes"].values()
        for step in (call_phone, tell_chat_it_is_over, tell_chat):  # every phone line goes before T3 Code is asked
            for home in homes:
                try:
                    step(home, lambda: save(record))
                except Exception as error:  # the other chats still get told
                    print(f"{home['wake'] or 'intake'}, {home['project']}: {type(error).__name__}: {error}", file=sys.stderr)
                    failed = True
        for home in homes:
            home["problems"] = {
                name: p for name, p in home["problems"].items() if p["told"] or p["rang"] or not is_over(p)
            }
        save(record)
    return failed


def show():
    record = load()
    if not record["at"]:
        print("Intake hasn't run yet.")
        return
    print(f"Last run: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(record['at']))}")
    homes = [(home, [p for p in home["problems"].values() if not is_over(p)]) for home in record["homes"].values()]
    homes = [(home, problems) for home, problems in homes if problems]
    for home, problems in homes:
        print(f"\n{words.one_line(home['project'])}, from {home['wake'] or 'Intake itself'}")
        if home["chat"]:
            print(f"Chat: {t3.link(home['chat'])}")
        for problem in problems:
            note = "" if problem["told"] else " (not told yet)" if problem["twice"] else " (seen once)"
            print(f"- {problem['title']}{note}")
    if not homes:
        print("Nothing is wrong.")


# The timer: systemd on Linux, launchd on macOS


def quoted(text):
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def unit_files():
    return {
        "intake.service": f"""[Unit]
Description=Intake: open a chat when something breaks

[Service]
Type=oneshot
Environment={quoted("PATH=" + os.environ["PATH"])}
ExecStart=/usr/bin/env python3 {quoted(HERE / "intake.py").replace("$", "$$")} run
""",
        "intake.timer": """[Unit]
Description=Run Intake every minute

[Timer]
OnCalendar=minutely
AccuracySec=1s

[Install]
WantedBy=timers.target
""",
    }


def systemctl(*args):
    subprocess.run(["systemctl", "--user", *args], check=True)


def launch_agent():
    return {
        "Label": AGENT.stem,
        "ProgramArguments": ["/usr/bin/env", "python3", str(HERE / "intake.py"), "run"],
        "EnvironmentVariables": {"PATH": os.environ["PATH"]},
        "StartInterval": 60,
        "StandardErrorPath": str(Path.home() / "Library/Logs/intake.log"),
    }


def launchctl(*args, **options):
    return subprocess.run(["launchctl", *args], **options)


def install():
    (CONFIG / "wakes").mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        AGENT.parent.mkdir(parents=True, exist_ok=True)
        AGENT.write_bytes(plistlib.dumps(launch_agent()))
        domain = f"gui/{os.getuid()}"
        job = f"{domain}/{AGENT.stem}"
        launchctl("bootout", job, capture_output=True)  # fails when it wasn't installed
        for _ in range(50):  # it can return before the job is gone, and bootstrap fails until then
            if launchctl("print", job, capture_output=True).returncode:
                break
            time.sleep(0.2)
        launchctl("bootstrap", domain, str(AGENT), check=True)
    else:
        UNITS.mkdir(parents=True, exist_ok=True)
        for name, text in unit_files().items():
            (UNITS / name).write_text(text)
        systemctl("daemon-reload")
        systemctl("enable", "--now", "intake.timer")
    print(f"Installed. Every minute it runs the wakes in {CONFIG / 'wakes'}")


def uninstall():
    if not (AGENT if sys.platform == "darwin" else UNITS / "intake.timer").exists():
        print("It wasn't installed.")
        return
    if sys.platform == "darwin":
        launchctl("bootout", f"gui/{os.getuid()}/{AGENT.stem}", check=True)
        AGENT.unlink()
    else:
        systemctl("disable", "--now", "intake.timer")
        for name in unit_files():
            (UNITS / name).unlink(missing_ok=True)
        systemctl("daemon-reload")
    print("Uninstalled. Your wakes, the settings and the record are still there.")


def main():
    parser = argparse.ArgumentParser(prog="intake", description="Opens a chat when something breaks.")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")
    for command, text in {
        run: "run every wake once, and tell the chats what is new",
        show: "print what is wrong now, and which chat has it",
        install: "run every minute",
        uninstall: "stop running every minute",
    }.items():
        commands.add_parser(command.__name__, help=text).set_defaults(command=command)
    try:
        return parser.parse_args().command()
    except (Broken, OSError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

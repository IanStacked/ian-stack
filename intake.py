#!/usr/bin/env python3
"""Opens a chat when something breaks. See README.md."""

import argparse
import fcntl
import json
import os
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
UNITS = Path.home() / ".config/systemd/user"

HOUR = 3600
WEEK = 7 * 24 * HOUR
TIME_LIMIT = 30  # seconds for a wake, and for the phone


class Broken(Exception):
    """A wake, the phone or a setting that doesn't work. The text says why."""


# The record: {"at": when the last run was, "homes": {...}}. A home is one wake in one project, and has one chat.


def load():
    return json.loads(RECORD.read_text()) if RECORD.exists() else {"at": 0, "homes": {}}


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
    """Note for each problem whether two runs in a row have seen it, and forget what is over."""
    for wake, project in found:
        empty = {"wake": wake, "project": project, "chat": "", "tried": 0, "phone": "", "problems": {}}
        homes.setdefault(f"{wake}:{project}", empty)
    for home in homes.values():
        old = home["problems"]
        if home["wake"] in broken:  # nobody knows what is over
            home["problems"] = {name: problem for name, problem in old.items() if problem["twice"]}
            continue
        home["problems"] = {
            name: {**problem, "twice": name in old, "told": name in old and old[name]["told"]}
            for name, problem in found.get((home["wake"], home["project"]), {}).items()
        }


# Telling the chat and the phone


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
    new = [problem for problem in home["problems"].values() if problem["twice"] and not problem["told"]]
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
            title = new[0]["title"] + (f" and {len(new) - 1} more" if len(new) > 1 else "")
            home["chat"] = t3.start(home["project"], title, words.OPENING.format(report=report), **chosen)
            if (CONFIG / "phone").exists():
                home["phone"] = f"{words.one_line(os.path.basename(home['project']))}: {title}"
    except t3.Refused:
        home["tried"] = before
        raise
    for problem in new:
        problem["told"] = True
    keep()


def call_phone(home, keep):
    file = CONFIG / "phone"
    if home["phone"] and file.exists():
        try:
            run_file(file, home["phone"] + "\n")
        except Broken as why:
            raise Broken(f"{file}: {why}") from None
        home["phone"] = ""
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
        for home in record["homes"].values():
            for step in (tell_chat, call_phone):
                try:
                    step(home, lambda: save(record))
                except Exception as error:  # the other chats still get told
                    print(f"{home['wake'] or 'intake'}, {home['project']}: {type(error).__name__}: {error}", file=sys.stderr)
                    failed = True
        save(record)
    return failed


def show():
    record = load()
    if not record["at"]:
        print("Intake hasn't run yet.")
        return
    print(f"Last run: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(record['at']))}")
    homes = [home for home in record["homes"].values() if home["problems"]]
    for home in homes:
        print(f"\n{words.one_line(home['project'])}, from {home['wake'] or 'Intake itself'}")
        if home["chat"]:
            print(f"Chat: {t3.link(home['chat'])}")
        for problem in home["problems"].values():
            note = "" if problem["told"] else " (not told yet)" if problem["twice"] else " (seen once)"
            print(f"- {problem['title']}{note}")
    if not homes:
        print("Nothing is wrong.")


# The timer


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


def install():
    (CONFIG / "wakes").mkdir(parents=True, exist_ok=True)
    UNITS.mkdir(parents=True, exist_ok=True)
    for name, text in unit_files().items():
        (UNITS / name).write_text(text)
    systemctl("daemon-reload")
    systemctl("enable", "--now", "intake.timer")
    print(f"Installed. Every minute it runs the wakes in {CONFIG / 'wakes'}")


def uninstall():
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

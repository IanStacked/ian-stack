#!/usr/bin/env python3
"""Saves a list of folders every night to more than one place, sends them to another computer, and restores them. See README.md."""

import argparse
import fcntl
import filecmp
import json
import os
import plistlib
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tarfile
import time
import tomllib
import traceback
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path

DEFAULT_LIST = Path.home() / ".config/backups/list.toml"
TIMER_MARKER = "Made by the backups program. Its uninstall command removes this file."
MAC_JOB = "com.ianstacked.backups"
MAC_SEND_JOB = "com.ianstacked.backups-send"
UNFINISHED = "unfinished"
MARKER = ".made-by-backups"  # only a folder holding this file is ever cleaned up
NIGHT = "%Y-%m-%d_%H%M%S"
LATE = timedelta(hours=26)
SEND_LATE = timedelta(days=3)  # longer, because the other computer may be off for a day
SENDING = "sending.tar.gz"
UNLOAD_WAIT = 10  # seconds to wait for launchd to let go of the timer
LOCK_WAIT = 30  # seconds to wait for a database someone holds locked
SQLITE_HEADER = b"SQLite format 3\0"
SQLITE_SIDE_FILES = ("-wal", "-shm", "-journal")
DATABASE_REMINDER = (
    "This includes SQLite databases. Before copying one over the live one, stop the program that uses it "
    "and move aside any -wal, -shm and -journal files beside the live one."
)


class Problem(Exception):
    """Something the person should read, without a traceback."""


# The list


def check(ok, message):
    if not ok:
        raise Problem(message)


def is_strings(value):
    return isinstance(value, list) and value and all(isinstance(v, str) and v for v in value)


def full_path(text, where):
    path = Path(str(text)).expanduser()
    check(path.is_absolute(), f"{where}: '{text}' must start with / or ~")
    check(".." not in path.parts, f"{where}: '{text}' can't contain '..'; write the full path")
    return path


def read_list(file):
    """Read the list. A misspelled key is refused, because ignoring it could save a secret."""
    try:
        data = tomllib.loads(file.read_text())
    except FileNotFoundError:
        raise Problem(f"There is no list at {file}. Copy list.example.toml there and edit it.") from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise Problem(f"{file}: {error}") from None

    def check_keys(table, needed, optional, where):
        check(isinstance(table, dict), f"{where} must be written as [[{where}]]")
        check(needed <= set(table), f"{where} needs {', '.join(sorted(needed))}")
        extra = set(table) - needed - optional
        check(not extra, f"{where} has an unknown setting: {', '.join(sorted(extra))}")

    check_keys(data, {"keep", "place", "save"}, {"send"}, "the list")
    check(type(data["keep"]) is int and data["keep"] > 0, "keep must be a number of nights, 1 or more")
    for key in ("place", "save"):
        check(isinstance(data[key], list) and data[key], f"{key} must be written as [[{key}]]")

    for place in data["place"]:
        check_keys(place, {"folder"}, {"drive"}, "place")
        place["folder"] = full_path(place["folder"], "place")
        if "drive" in place:
            place["drive"] = full_path(place["drive"], "drive")
            check(place["drive"] in place["folder"].parents, f"{place['folder']} is not inside {place['drive']}")

    check(isinstance(data.setdefault("send", []), list), "send must be written as [[send]]")
    for other in data["send"]:
        check_keys(other, {"to", "folder"}, set(), "send")
        check(is_strings([other["to"], other["folder"]]), "send: to and folder must be text in quotes")

    for item in data["save"]:
        check_keys(item, {"name", "path"}, {"only", "leave_out", "optional"}, "save")
        name = item["name"]
        check(isinstance(name, str) and name not in ("", ".", "..") and "/" not in name, f"'{name}' can't be a name")
        item["path"] = full_path(item["path"], name)
        for key in ("only", "leave_out"):
            check(key not in item or is_strings(item[key]), f"{name}: {key} must be a list of names in quotes")
        check(type(item.get("optional", False)) is bool, f"{name}: optional must be true or false")
        item["only"] = [Path(only) for only in item.get("only", [])]
        for only in item["only"]:
            inside = not only.is_absolute() and ".." not in only.parts and only.parts
            check(inside, f"{name}: '{only}' must be a path inside the folder")
        item["leave_out"] = [os.path.normpath(pattern.strip("/")) for pattern in item.get("leave_out", [])]
        for saved in [item["path"] / only for only in item["only"]] or [item["path"]]:
            for place in data["place"]:
                check(not place["folder"].resolve().is_relative_to(saved.resolve()), f"{name} would save the backups themselves")

    for values, what in (
        ([i["name"] for i in data["save"]], "name"),
        ([p["folder"] for p in data["place"]], "place"),
        ([send_name(other) for other in data["send"]], "send"),
    ):
        check(len(set(values)) == len(values), f"the same {what} is in the list twice")
    return data


# Saving


def is_database(path):
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return False
        with open(path, "rb") as file:
            return file.read(len(SQLITE_HEADER)) == SQLITE_HEADER
    except OSError:
        return False  # rsync will meet the same file and report it


def is_side_file(path):
    """SQLite's working files. What they hold is already in the copy SQLite makes."""
    return any(
        path.name.endswith(side) and is_database(path.parent / path.name.removesuffix(side))
        for side in SQLITE_SIDE_FILES
    )


def exclude(pattern):
    """The rsync option for a pattern in `leave_out`: a name anywhere, or a path from the top of the saved folder."""
    if "/" in pattern:
        pattern = "/" + re.sub(r"\*+", "**", pattern)  # in a path, rsync's single * would stop at a slash
    return f"--exclude={pattern}"


def rsync(*args, folder=None, fine=(0,)):
    """Only uses options that the rsync built into macOS has too."""
    command = ["rsync", "--recursive", "--links", "--perms", "--times", *map(str, args)]
    result = subprocess.run(command, cwd=folder, capture_output=True)
    if result.returncode not in fine:
        lines = result.stderr.decode(errors="replace").strip().splitlines()
        raise Problem("; ".join(lines[:3]) or f"rsync stopped with code {result.returncode}")


def make_folders_writable(top):
    """Let this program change and delete what is in a copy, even where the original folders are read-only."""
    top.chmod(top.stat().st_mode | 0o700)
    for folder, names, _ in os.walk(top):
        for path in (Path(folder, name) for name in names):
            if not path.is_symlink():
                path.chmod(path.stat().st_mode | 0o700)


def can_share(root, earlier, unfinished):
    """Whether unchanged files can safely be hard links to the ones in an earlier night."""
    trial = unfinished / MARKER
    try:
        os.link(earlier.parent.parent / MARKER, trial)
        trial.unlink()
    except OSError:
        return False  # the drive has no hard links, and the rsync built into macOS would skip files without failing
    # Where the earlier night has a link and there is a real folder now, rsync would follow the link out of the night.
    links = [root / path.relative_to(earlier) for path in earlier.rglob("*") if path.is_symlink()]
    return not any(now.is_dir() and not now.is_symlink() for now in links)


def copy_database(source, target):
    """Copy a database with SQLite's own backup, and check that the copy is whole."""
    deadline = time.monotonic() + LOCK_WAIT

    def give_up_when_locked(status, _remaining, _total):
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) and time.monotonic() > deadline:
            raise Problem(f"stayed locked for {LOCK_WAIT} seconds")

    with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True, timeout=1)) as original:
        with closing(sqlite3.connect(target)) as copy:
            original.backup(copy, progress=give_up_when_locked)
            (result,) = copy.execute("PRAGMA quick_check(1)").fetchone()
            check(result == "ok", f"the database is damaged: {result}")
    shutil.copystat(source, target)


def replace_with_whole_copy(source, copy, earlier):
    """Replace rsync's copy of a database, or share the one in the earlier night if it is the same."""
    copy.unlink()
    copy_database(source, copy)
    same = earlier and os.path.lexists(earlier) and earlier.lstat().st_mode == copy.lstat().st_mode
    if same and filecmp.cmp(earlier, copy, shallow=False):
        copy.unlink()
        os.link(earlier, copy)


def copy_item(item, target, earlier):
    """Copy one entry of the list into the new folder `target`. Returns what went wrong.

    `earlier` is the same entry in the last good night that holds it, or None.
    """
    root, tops = item["path"], item["only"]
    for path in [root, *(root / top for top in tops)]:
        check(os.path.lexists(path), f"{path} does not exist")
        check(path.resolve() == path, f"{path} is a link or goes through one; list the real path")
    if not root.is_dir():
        check(not tops, f"{root} is a file, so 'only' has nothing to choose from")
        root, tops = root.parent, [Path(root.name)]
    tops = tops or [Path(".")]

    problems = []
    target.mkdir()
    options = [exclude(pattern) for pattern in item["leave_out"]]
    share = earlier and can_share(root, earlier, target.parent)
    if share:
        options.append(f"--link-dest={earlier}")
    try:
        # 24 means a file was deleted while rsync ran, which is normal in a folder in use.
        rsync("--relative", *options, *(f"./{top}" for top in tops), f"{target}/", folder=root, fine=(0, 24))
    except Problem as problem:
        problems.append(str(problem))
    make_folders_writable(target)

    # In reverse, app.db-wal is gone before app.db is replaced, so SQLite can't mix the two.
    for copy in sorted((path for path in target.rglob("*") if not path.is_dir()), reverse=True):
        name = copy.relative_to(target)
        try:
            if is_side_file(root / name):
                copy.unlink()
            elif is_database(copy):
                replace_with_whole_copy(root / name, copy, earlier / name if share else None)
        except (Problem, OSError, sqlite3.Error) as error:
            if (root / name).exists():
                problems.append(f"{name}: {error}")
            else:
                copy.unlink(missing_ok=True)

    # Files inside a folder may come and go, but what the list names must be there from start to end.
    for top in tops:
        if not problems and not (os.path.lexists(root / top) and os.path.lexists(target / top)):
            problems.append(f"{root / top} was not saved: it was deleted during the copy, or leave_out matches it")
    return problems


def check_drive(place):
    if "drive" in place:
        check(os.path.ismount(place["drive"]), f"the drive is not mounted at {place['drive']}")


@contextmanager
def only_one_run(folder):
    """Hold a lock on the folder. The system lets go of it even if this program is killed."""
    handle = os.open(folder, os.O_RDONLY)
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Problem("another run is working here now") from None
        yield
    finally:
        os.close(handle)


def good_nights(folder):
    """The finished nights, oldest first. A night only gets its dated name once it is whole."""
    if not (folder / MARKER).exists():
        return []
    return sorted(p for p in folder.iterdir() if re.fullmatch(r"\d{4}-\d\d-\d\d_\d{6}", p.name) and p.is_dir())


def all_good_nights(data):
    nights = []
    for place in data["place"]:
        try:
            check_drive(place)
            nights += good_nights(place["folder"])
        except (Problem, OSError) as error:
            print(f"Can't look in {place['folder']}: {error}", file=sys.stderr)
    return nights


def names_to_keep(names, keep):
    """The newest night of each date, for the last `keep` dates."""
    return list({name[:10]: name for name in sorted(names)}.values())[-keep:]


def has_files(folder):
    return any(path.is_symlink() or not path.is_dir() or has_files(path) for path in folder.iterdir())


def claim(folder):
    """Make an empty folder this program's own, and private. Refuse one that holds anything else."""
    if not (folder / MARKER).exists():
        check(not os.listdir(folder), f"{folder} already holds other files. Choose a new or empty folder.")
        (folder / MARKER).touch()
    folder.chmod(0o700)


def save_night(place, items, keep, now):
    """Save everything on the list to one place, then delete nights past the last `keep`.

    Returns a line for each optional entry that was skipped.
    """
    check_drive(place)
    folder = place["folder"]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with only_one_run(folder):
        claim(folder)
        unfinished = folder / UNFINISHED
        if unfinished.exists():
            make_folders_writable(unfinished)
            shutil.rmtree(unfinished)
        unfinished.mkdir(mode=0o700)

        problems, skipped = [], []
        for item in items:
            name = item["name"]
            saved_before = [night / name for night in good_nights(folder) if (night / name).exists()]
            earlier = saved_before[-1] if saved_before else None
            if item.get("optional") and not earlier and not os.path.lexists(item["path"]):
                skipped.append(f"{name}: skipped, because {item['path']} isn't there")
                continue
            try:
                found = copy_item(item, unfinished / name, earlier)
                if not found and earlier and not has_files(unfinished / name):
                    check(not has_files(earlier), f"there are no files to save, but {earlier} has some")
            except (Problem, OSError) as error:
                found = [str(error)]
            problems += [f"{name}: {problem}" for problem in found]
        check(not problems, "\n".join(problems))

        os.sync()  # the files must be on the disk before the name says they are
        unfinished.rename(folder / now.strftime(NIGHT))

        kept = names_to_keep([night.name for night in good_nights(folder)], keep)
        for night in good_nights(folder):
            if night.name not in kept:
                night.rename(unfinished)  # so a half-deleted night never looks whole
                shutil.rmtree(unfinished)
    return "\n".join(skipped)


def run(data, record_file):
    record = {}
    for place in data["place"]:
        now, problem, skipped = datetime.now(), None, None
        try:
            skipped = save_night(place, data["save"], data["keep"], now)
        except (Problem, OSError) as error:
            problem = str(error)
        except Exception as error:  # a bug met in one place must not stop the others
            traceback.print_exc()
            problem = repr(error)
        record[str(place["folder"])] = {"time": f"{now:%Y-%m-%d %H:%M}", "problem": problem, "skipped": skipped}
        print(f"{place['folder']}: {'FAILED' if problem else 'saved'}")
        if problem or skipped:
            print(indent(problem or skipped))
    record_file.write_text(json.dumps(record, indent=2) + "\n")
    return any(result["problem"] for result in record.values())


# Sending to another computer


def send_name(other):
    return f"{other['to']}:{other['folder']}"


def sftp(other, *commands, folder=None):
    """Run sftp commands in the folder on the other computer. Returns the nights that are there afterwards."""
    there = re.sub(r'(["\\])', r"\\\1", other["folder"])
    batch = "\n".join([f'cd "{there}"', *commands, "ls -1"]) + "\n"
    options = ["-b", "-", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=15"]
    result = subprocess.run(["sftp", *options, other["to"]], input=batch.encode(), cwd=folder, capture_output=True)
    said = result.stderr.decode(errors="replace").strip().splitlines()
    check(result.returncode == 0, "; ".join(said[-3:]) or f"sftp stopped with code {result.returncode}")
    return re.findall(r"^(\d{4}-\d\d-\d\d_\d{6})\.tar\.gz\r?$", result.stdout.decode(errors="replace"), re.MULTILINE)


def send_night(other, night, there, keep):
    """Send a night as one file, and delete the nights there that are past the last `keep`."""
    archive = night.parent / SENDING
    old = set(there) - set(names_to_keep([*there, night.name], keep))
    try:
        with tarfile.open(archive, "w:gz", compresslevel=6) as tar:
            tar.add(night, night.name)
        # It gets its dated name once all of it is there. The - lets the rest go on if an old one can't be deleted.
        sftp(
            other,
            f"put -f {SENDING}",
            f"rename {SENDING} {night.name}.tar.gz",
            *(f"-rm {name}.tar.gz" for name in sorted(old)),
            folder=night.parent,
        )
    finally:
        archive.unlink(missing_ok=True)


def read_record(file):
    return json.loads(file.read_text()) if file.exists() else {}


def send(data, list_file, record_file):
    if not data["send"]:
        print("The list has no [[send]], so there is nowhere to send to.")
        return False
    with only_one_run(list_file):
        nights = all_good_nights(data)
        check(nights, "There is no good night to send yet")
        night = max(nights, key=lambda n: n.name)
        before, record = read_record(record_file), {}
        for other in data["send"]:
            name, problem = send_name(other), None
            newest = before.get(name, {}).get("night")
            try:
                there = sftp(other)
                newest = max(there, default=None)
                if not newest or newest < night.name:
                    send_night(other, night, there, data["keep"])
                    newest = night.name
            except (Problem, OSError) as error:
                problem = str(error)
            record[name] = {"time": f"{datetime.now():%Y-%m-%d %H:%M}", "night": newest, "problem": problem}
            print(f"{name}: {'NOT SENT' if problem else f'has {newest}'}")
            if problem:
                print(indent(problem))
        record_file.write_text(json.dumps(record, indent=2) + "\n")
    return any(result["problem"] for result in record.values())


# State


def indent(text):
    return "\n".join(f"  {line}" for line in text.splitlines())


def night_time(name):
    return datetime.strptime(name, NIGHT)


def place_state(place, last_run, now, waiting):
    """What is saved in one place, and what is wrong there."""
    folder, facts, problems = place["folder"], [], []
    if last_run and last_run["problem"]:
        problems.append(f"the run at {last_run['time']} failed:\n{indent(last_run['problem'])}")
    if last_run and last_run.get("skipped"):
        facts.append(last_run["skipped"])
    try:
        check_drive(place)
        nights = good_nights(folder)
        if nights:
            size = subprocess.run(["du", "-sk", folder], capture_output=True, text=True).stdout.split()[0]
            facts.append(f"last good night: {night_time(nights[-1].name):%Y-%m-%d %H:%M}")
            facts.append(f"nights kept: {len(nights)}, taking {int(size) / 1024:.1f} MB together")
        if not nights and not last_run and waiting:
            facts.append("nothing is saved yet; the first backup runs at 03:00")
        elif not nights:
            problems.append("no good night yet")
        elif now - night_time(nights[-1].name) > LATE:
            problems.append("late: the last good night is more than a day old")
        if (folder / UNFINISHED).exists():
            try:
                with only_one_run(folder):
                    if not (last_run and last_run["problem"]):
                        problems.append("a run stopped before it finished")
            except Problem as running:
                facts.append(str(running))
    except (Problem, OSError) as error:
        problems.append(str(error))
    return facts, problems


def status(data, record_file, now):
    record = read_record(record_file)
    # Every run writes the record, and so does the first install. A place missing from it has waited since then.
    installed = any(os.path.lexists(path) for path in timer_files(""))
    waiting = installed and record_file.exists() and now - datetime.fromtimestamp(record_file.stat().st_mtime) <= LATE
    wrong = False
    for place in data["place"]:
        facts, problems = place_state(place, record.get(str(place["folder"])), now, waiting)
        print(f"{place['folder']}: {'PROBLEM' if problems else 'good'}")
        for line in facts + problems:
            print(indent(line))
        wrong = wrong or bool(problems)
    return wrong


def send_status(data, record_file, now):
    """What each other computer had when it was last reached. Not reaching it is only a problem once it is late."""
    record, wrong = read_record(record_file), False
    for other in data["send"]:
        last = record.get(send_name(other), {})
        night = last.get("night")
        late = not night or now - night_time(night) > SEND_LATE
        print(f"{send_name(other)}: {'PROBLEM' if late else 'good'}")
        print(f"  last night there: {night_time(night):%Y-%m-%d %H:%M}" if night else "  no night is there")
        if night and late:
            print(f"  late: that is more than {SEND_LATE.days} days old")
        if last.get("problem"):
            print(f"  the last try, at {last['time']}, didn't work:\n{indent(indent(last['problem']))}")
        wrong = wrong or late
    return wrong


# Restoring


def restore(data, target, wanted_night, name):
    target = Path(os.path.abspath(target.expanduser()))
    partial = target.with_name(f"{target.name}.partial")
    check(not os.path.lexists(target), f"{target} already exists. Restore into a new folder.")
    check(not os.path.lexists(partial), f"{partial} already exists, maybe from a restore that stopped. Move or delete it first.")
    for place in data["place"]:
        inside = target.resolve().is_relative_to(place["folder"].resolve())
        check(not inside, f"{target} is inside the saved copies. Restore somewhere else.")

    nights = [n for n in all_good_nights(data) if wanted_night in (None, n.name, n.name[:10])]
    check(nights, f"There is no good night {wanted_night or 'yet'}")
    night = max(nights, key=lambda n: n.name)
    check(name is None or (name in os.listdir(night)), f"{night} has no '{name}'. It has: {', '.join(sorted(os.listdir(night)))}")

    partial.mkdir(mode=0o700, parents=True)
    try:
        rsync(night / name if name else f"{night}/", f"{partial}/")
    except Problem as problem:
        raise Problem(f"The restore did not finish. What it copied is in {partial}: {problem}") from None
    os.sync()  # the files must be on the disk before the name says they are
    partial.rename(target)
    print(f"Restored {night}{'/' + name if name else ''} to {target}")
    if any(is_database(path) for path in target.rglob("*")):
        print(DATABASE_REMINDER)


# The timer


def systemd_files(list_file):
    def quoted(path):
        return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'

    program = Path(__file__).resolve()
    # The retries are for a second drive that mounts after the timer starts, or a database locked for a while.
    service = f"""# {TIMER_MARKER}
[Unit]
Description=Save the list of folders to every place
StartLimitIntervalSec=2h
StartLimitBurst=3

[Service]
Type=oneshot
ExecStart=/usr/bin/env python3 {quoted(program)} --list {quoted(list_file)} run
Restart=on-failure
RestartSec=10min
"""
    timer = f"""# {TIMER_MARKER}
[Unit]
Description=Save the list of folders every night

[Timer]
OnCalendar=*-*-* 03:00:00
Persistent=true

[Install]
WantedBy=timers.target
"""
    # 1 is how it says that the other computer couldn't be reached, which is normal. `status` says when it is late.
    send_service = f"""# {TIMER_MARKER}
[Unit]
Description=Send the last good night to other computers

[Service]
Type=oneshot
ExecStart=/usr/bin/env python3 {quoted(program)} --list {quoted(list_file)} send
SuccessExitStatus=1
"""
    send_timer = f"""# {TIMER_MARKER}
[Unit]
Description=Send the last good night to other computers, every hour

[Timer]
OnCalendar=*-*-* *:20:00

[Install]
WantedBy=timers.target
"""
    folder = Path.home() / ".config/systemd/user"
    return {
        folder / "backups.service": service,
        folder / "backups.timer": timer,
        folder / "backups-send.service": send_service,
        folder / "backups-send.timer": send_timer,
    }


def launchd_files(list_file):
    files = {}
    for label, does, when in ((MAC_JOB, "run", {"Hour": 3, "Minute": 0}), (MAC_SEND_JOB, "send", {"Minute": 20})):
        job = {
            "Label": label,
            # The full path to Python, because launchd would only find the older one that comes with macOS.
            "ProgramArguments": [sys.executable, str(Path(__file__).resolve()), "--list", str(list_file), does],
            # So that an rsync installed with Homebrew is found before the one that comes with macOS.
            "EnvironmentVariables": {"PATH": os.environ["PATH"]},
            "StartCalendarInterval": when,
        }
        text = plistlib.dumps(job).decode().replace("<plist", f"<!-- {TIMER_MARKER} -->\n<plist", 1)
        files[Path.home() / f"Library/LaunchAgents/{label}.plist"] = text
    return files


def timer_files(list_file):
    return launchd_files(list_file) if sys.platform == "darwin" else systemd_files(list_file)


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True)
    check(result.returncode == 0, f"{' '.join(args)}: {result.stderr.strip()}")


def start_timers():
    files = list(timer_files(""))
    if sys.platform == "darwin":
        stop_timers(files)  # launchd refuses a job it already has
        for plist in files:
            command("launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist))
    else:
        command("systemctl", "--user", "daemon-reload")
        command("systemctl", "--user", "enable", "--now", *(path.name for path in files if path.suffix == ".timer"))


def stop_timers(files):
    if sys.platform == "darwin":
        for plist in files:
            unload(f"gui/{os.getuid()}/{plist.stem}")
    elif timers := [path.name for path in files if path.suffix == ".timer"]:
        command("systemctl", "--user", "disable", "--now", *timers)


def unload(job):
    def loaded():
        return subprocess.run(["launchctl", "print", job], capture_output=True).returncode == 0

    if loaded():
        command("launchctl", "bootout", job)
        deadline = time.monotonic() + UNLOAD_WAIT
        while loaded():  # bootout returns before launchd is done, and loading the job again then fails
            check(time.monotonic() < deadline, f"launchd did not unload {job} in {UNLOAD_WAIT} seconds")
            time.sleep(0.2)


def installed_files():
    """The timer files this program made. Refuses if someone else's file has one of their names."""
    found = [path for path in timer_files("") if os.path.lexists(path)]
    for path in found:
        ours = path.is_file() and not path.is_symlink() and TIMER_MARKER in path.read_text()
        check(ours, f"{path} was not made by this program. Nothing was changed.")
    return found


def install(list_file, record_file):
    installed_before = installed_files()
    for path, text in timer_files(list_file).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    start_timers()
    # `status` counts from the time of this file, so installing again must not change it.
    if not record_file.exists():
        record_file.write_text("{}\n")
    elif not installed_before:
        record_file.touch()
    print("Installed. It saves every night at 03:00, and sends every hour if the list has a [[send]]. To save now: ./backups.py run")


def uninstall():
    files = installed_files()
    stop_timers(files)
    for path in files:
        path.unlink()
    if sys.platform != "darwin":
        command("systemctl", "--user", "daemon-reload")
    print("Uninstalled. The saved copies and the list are still there.")


def main():
    parser = argparse.ArgumentParser(description="Saves a list of folders every night, and restores them.")
    parser.add_argument("--list", type=Path, default=DEFAULT_LIST, help=f"the list to use (normally {DEFAULT_LIST})")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="save everything on the list now")
    commands.add_parser("status", help="show the last good night in each place and on each other computer, and anything wrong")
    commands.add_parser("send", help="send the last good night to each other computer on the list")
    restoring = commands.add_parser("restore", help="copy a saved night into a new folder")
    restoring.add_argument("folder", type=Path, help="the new folder to make")
    restoring.add_argument("--night", help="a date such as 2026-01-31 (normally the latest)")
    restoring.add_argument("--name", help="one name from the list (normally everything)")
    commands.add_parser("install", help="run every night")
    commands.add_parser("uninstall", help="stop running every night; the saved copies stay")
    args = parser.parse_args()

    os.umask(0o077)
    list_file = Path(os.path.abspath(args.list.expanduser()))
    record_file, send_file = list_file.with_suffix(".last-run.json"), list_file.with_suffix(".last-send.json")
    try:
        if args.command == "uninstall":
            return uninstall()
        data = read_list(list_file)
        if args.command == "run":
            return run(data, record_file)
        if args.command == "status":
            now = datetime.now()
            wrong = status(data, record_file, now)
            return send_status(data, send_file, now) or wrong
        if args.command == "send":
            return send(data, list_file, send_file)
        if args.command == "restore":
            return restore(data, args.folder, args.night, args.name)
        return install(list_file, record_file)
    except (Problem, OSError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

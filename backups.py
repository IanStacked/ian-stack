#!/usr/bin/env python3
"""Saves a list of folders every night to more than one place, and restores them. See README.md."""

import argparse
import fcntl
import filecmp
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
import tomllib
import traceback
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from fnmatch import fnmatchcase
from pathlib import Path

DEFAULT_LIST = Path.home() / ".config/backups/list.toml"
UNITS = Path.home() / ".config/systemd/user"
UNIT_MARKER = "# Made by the backups program. Its uninstall command removes this file.\n"
UNFINISHED = "unfinished"
MARKER = ".made-by-backups"  # only a folder holding this file is ever cleaned up
NIGHT = "%Y-%m-%d_%H%M%S"
LATE = timedelta(hours=26)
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
        raise Problem(f"There is no list at {file}. Copy list.example.toml there and edit it.")
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise Problem(f"{file}: {error}")

    def check_keys(table, needed, optional, where):
        check(isinstance(table, dict), f"{where} must be written as [[{where}]]")
        check(needed <= set(table), f"{where} needs {', '.join(sorted(needed))}")
        extra = set(table) - needed - optional
        check(not extra, f"{where} has an unknown setting: {', '.join(sorted(extra))}")

    check_keys(data, {"keep", "place", "save"}, set(), "the list")
    check(type(data["keep"]) is int and data["keep"] > 0, "keep must be a number of nights, 1 or more")
    for key in ("place", "save"):
        check(isinstance(data[key], list) and data[key], f"{key} must be written as [[{key}]]")

    for place in data["place"]:
        check_keys(place, {"folder"}, {"drive"}, "place")
        place["folder"] = full_path(place["folder"], "place")
        if "drive" in place:
            place["drive"] = full_path(place["drive"], "drive")
            check(place["drive"] in place["folder"].parents, f"{place['folder']} is not inside {place['drive']}")

    for item in data["save"]:
        check_keys(item, {"name", "path"}, {"only", "leave_out"}, "save")
        name = item["name"]
        check(isinstance(name, str) and name not in ("", ".", "..") and "/" not in name, f"'{name}' can't be a name")
        item["path"] = full_path(item["path"], name)
        for key in ("only", "leave_out"):
            check(key not in item or is_strings(item[key]), f"{name}: {key} must be a list of names in quotes")
        item["only"] = [Path(only) for only in item.get("only", [])]
        for only in item["only"]:
            inside = not only.is_absolute() and ".." not in only.parts and only.parts
            check(inside, f"{name}: '{only}' must be a path inside the folder")
        item["leave_out"] = [os.path.normpath(pattern.strip("/")) for pattern in item.get("leave_out", [])]
        for saved in [item["path"] / only for only in item["only"]] or [item["path"]]:
            for place in data["place"]:
                check(not place["folder"].resolve().is_relative_to(saved.resolve()), f"{name} would save the backups themselves")

    for values, what in (([i["name"] for i in data["save"]], "name"), ([p["folder"] for p in data["place"]], "place")):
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


def contents(root, path, leave_out):
    """Everything to save at `path` and below it. Paths are relative to `root`."""
    for part in [path, *path.parents][:-1]:
        if any(fnmatchcase(part.name, pattern) or fnmatchcase(str(part), pattern) for pattern in leave_out):
            return
    if is_side_file(root / path):
        return
    try:
        mode = (root / path).lstat().st_mode
        children = sorted(os.listdir(root / path)) if stat.S_ISDIR(mode) else []
    except FileNotFoundError:
        return  # deleted since its folder was read
    if stat.S_ISDIR(mode) or stat.S_ISREG(mode) or stat.S_ISLNK(mode):
        yield path
    for child in children:
        yield from contents(root, path / child, leave_out)


def rsync(*args, names=None, fine=(0,)):
    result = subprocess.run(["rsync", "--links", "--perms", "--times", *map(str, args)], input=names, capture_output=True)
    if result.returncode not in fine:
        lines = result.stderr.decode(errors="replace").strip().splitlines()
        raise Problem("; ".join(lines[:3]) or f"rsync stopped with code {result.returncode}")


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


def copy_item(item, target):
    """Copy one entry of the list into the new folder `target`. Returns what went wrong."""
    root, tops = item["path"], item["only"]
    for path in [root, *(root / top for top in tops)]:
        check(os.path.lexists(path), f"{path} does not exist")
        check(path.resolve() == path, f"{path} is a link or goes through one; list the real path")
    if not root.is_dir():
        check(not tops, f"{root} is a file, so 'only' has nothing to choose from")
        root, tops = root.parent, [Path(root.name)]

    found = {
        path
        for top in tops or map(Path, os.listdir(root))
        for path in contents(root, top, item["leave_out"])
    }
    parents = {parent for path in found for parent in path.parents} - {Path(".")}

    problems = []
    target.mkdir()
    if found:
        options = ["--dirs", "--from0", "--files-from=-", "--ignore-missing-args", "--chmod=Du+rwx"]
        try:
            # 24 means a file was deleted while rsync ran, which is normal in a folder in use.
            names = b"\0".join(b"./" + os.fsencode(path) for path in sorted(found | parents))
            rsync(*options, f"{root}/", f"{target}/", names=names, fine=(0, 24))
        except Problem as problem:
            problems.append(str(problem))
    # Looking at the copies also catches a file that became a database after it was listed.
    for path in sorted(found):
        copy = target / path
        try:
            if is_side_file(root / path):
                copy.unlink(missing_ok=True)
            elif is_database(copy):
                copy.unlink()
                copy_database(root / path, copy)
        except (Problem, OSError, sqlite3.Error) as error:
            if (root / path).exists():
                problems.append(f"{path}: {error}")

    # Files inside a folder may come and go, but what the list names must be there from start to end.
    for top in tops or [Path(".")]:
        if not problems and not (os.path.lexists(root / top) and os.path.lexists(target / top)):
            problems.append(f"{root / top} was not saved: it was deleted during the copy, or leave_out matches it")
    return problems


def is_unchanged(new, earlier):
    a, b = new.lstat(), earlier.lstat()
    same = (a.st_mode, a.st_mtime_ns, a.st_size) == (b.st_mode, b.st_mtime_ns, b.st_size)
    return same and filecmp.cmp(new, earlier, shallow=False)


def share_unchanged(new, earlier, link):
    """Replace files in the new night with hard links to the same files in an earlier night.

    Both nights are walked together and only real folders are entered, so no link leads out of them.
    `link` is a path to make each hard link at before it takes the place of the new file.
    """
    times = new.stat()
    for path in list(new.iterdir()):
        match = earlier / path.name
        if path.is_symlink() or match.is_symlink():
            continue
        if path.is_dir() and match.is_dir():
            share_unchanged(path, match, link)
        elif path.is_file() and match.is_file():
            try:
                unchanged = is_unchanged(path, match)
            except OSError as error:
                raise Problem(f"can't compare {path} with {match}: {error}")
            if not unchanged:
                continue
            try:
                link.unlink(missing_ok=True)
                os.link(match, link)
                link.replace(path)
            except OSError:
                pass  # the new copy stays, and only takes more space
    os.utime(new, ns=(times.st_atime_ns, times.st_mtime_ns))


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
            raise Problem("another run is working here now")
        yield
    finally:
        os.close(handle)


def good_nights(folder):
    """The finished nights, oldest first. A night only gets its dated name once it is whole."""
    if not (folder / MARKER).exists():
        return []
    return sorted(p for p in folder.iterdir() if re.fullmatch(r"\d{4}-\d\d-\d\d_\d{6}", p.name) and p.is_dir())


def has_files(folder):
    return any(path.is_symlink() or not path.is_dir() or has_files(path) for path in folder.iterdir())


def check_not_emptied(new, name, nights):
    """Refuse an entry with no files if it had some in the last good night that holds it."""
    earlier = [night / name for night in nights if (night / name).exists()][-1:]
    if earlier and not has_files(new):
        check(not has_files(earlier[0]), f"there are no files to save, but {earlier[0]} has some")


def claim(folder):
    """Make an empty folder this program's own, and private. Refuse one that holds anything else."""
    if not (folder / MARKER).exists():
        check(not os.listdir(folder), f"{folder} already holds other files. Choose a new or empty folder.")
        (folder / MARKER).touch()
    folder.chmod(0o700)


def save_night(place, items, keep, now):
    """Save everything on the list to one place, then delete nights past the last `keep`."""
    check_drive(place)
    folder = place["folder"]
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with only_one_run(folder):
        claim(folder)
        unfinished = folder / UNFINISHED
        if unfinished.exists():
            shutil.rmtree(unfinished)
        unfinished.mkdir(mode=0o700)

        problems = []
        for item in items:
            name = item["name"]
            try:
                found = copy_item(item, unfinished / name)
                if not found:
                    check_not_emptied(unfinished / name, name, good_nights(folder))
            except (Problem, OSError) as error:
                found = [str(error)]
            problems += [f"{name}: {problem}" for problem in found]
        check(not problems, "\n".join(problems))

        for night in good_nights(folder)[-1:]:
            share_unchanged(unfinished, night, folder / "link")
        (folder / "link").unlink(missing_ok=True)
        os.sync()  # the files must be on the disk before the name says they are
        unfinished.rename(folder / now.strftime(NIGHT))

        newest_of_each_date = {night.name[:10]: night for night in good_nights(folder)}
        kept = list(newest_of_each_date.values())[-keep:]
        for night in good_nights(folder):
            if night not in kept:
                night.rename(unfinished)  # so a half-deleted night never looks whole
                shutil.rmtree(unfinished)


def run(data, record_file):
    record = {}
    for place in data["place"]:
        now, problem = datetime.now(), None
        try:
            save_night(place, data["save"], data["keep"], now)
        except (Problem, OSError) as error:
            problem = str(error)
        except Exception as error:  # a bug met in one place must not stop the others
            traceback.print_exc()
            problem = repr(error)
        record[str(place["folder"])] = {"time": f"{now:%Y-%m-%d %H:%M}", "problem": problem}
        print(f"{place['folder']}: {'FAILED' if problem else 'saved'}")
        if problem:
            print(indent(problem))
    record_file.write_text(json.dumps(record, indent=2) + "\n")
    return any(result["problem"] for result in record.values())


# State


def indent(text):
    return "\n".join(f"  {line}" for line in text.splitlines())


def night_time(night):
    return datetime.strptime(night.name, NIGHT)


def place_state(place, last_run, now):
    """What is saved in one place, and what is wrong there."""
    folder, facts, problems = place["folder"], [], []
    if last_run and last_run["problem"]:
        problems.append(f"the run at {last_run['time']} failed:\n{indent(last_run['problem'])}")
    try:
        check_drive(place)
        nights = good_nights(folder)
        if nights:
            size = subprocess.run(["du", "-sk", folder], capture_output=True, text=True).stdout.split()[0]
            facts.append(f"last good night: {night_time(nights[-1]):%Y-%m-%d %H:%M}")
            facts.append(f"nights kept: {len(nights)}, taking {int(size) / 1024:.1f} MB together")
        if not nights:
            problems.append("no good night yet")
        elif now - night_time(nights[-1]) > LATE:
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
    record = json.loads(record_file.read_text()) if record_file.exists() else {}
    wrong = False
    for place in data["place"]:
        facts, problems = place_state(place, record.get(str(place["folder"])), now)
        print(f"{place['folder']}: {'PROBLEM' if problems else 'good'}")
        for line in facts + problems:
            print(indent(line))
        wrong = wrong or bool(problems)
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

    nights = []
    for place in data["place"]:
        try:
            check_drive(place)
            nights += good_nights(place["folder"])
        except (Problem, OSError) as error:
            print(f"Can't look in {place['folder']}: {error}", file=sys.stderr)
    nights = [n for n in nights if wanted_night in (None, n.name, n.name[:10])]
    check(nights, f"There is no good night {wanted_night or 'yet'}")
    night = max(nights, key=lambda n: n.name)
    check(name is None or (name in os.listdir(night)), f"{night} has no '{name}'. It has: {', '.join(sorted(os.listdir(night)))}")

    partial.mkdir(mode=0o700, parents=True)
    try:
        rsync("--recursive", night / name if name else f"{night}/", f"{partial}/")
    except Problem as problem:
        raise Problem(f"The restore did not finish. What it copied is in {partial}: {problem}")
    os.sync()  # the files must be on the disk before the name says they are
    partial.rename(target)
    print(f"Restored {night}{'/' + name if name else ''} to {target}")
    if any(is_database(path) for path in target.rglob("*")):
        print(DATABASE_REMINDER)


# The timer


def unit_files(list_file):
    def quoted(path):
        return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'

    program = Path(__file__).resolve()
    # The retries are for a second drive that mounts after the timer starts, or a database locked for a while.
    service = f"""{UNIT_MARKER}[Unit]
Description=Save the list of folders to every place
StartLimitIntervalSec=2h
StartLimitBurst=3

[Service]
Type=oneshot
ExecStart=/usr/bin/env python3 {quoted(program)} --list {quoted(list_file)} run
Restart=on-failure
RestartSec=10min
"""
    timer = f"""{UNIT_MARKER}[Unit]
Description=Save the list of folders every night

[Timer]
OnCalendar=*-*-* 03:00:00
Persistent=true

[Install]
WantedBy=timers.target
"""
    return {"backups.service": service, "backups.timer": timer}


def systemctl(*args):
    result = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)
    check(result.returncode == 0, f"systemctl {' '.join(args)}: {result.stderr.strip()}")


def installed_units():
    """The unit files this program made. Refuses if someone else's file has one of their names."""
    found = [path for path in (UNITS / name for name in unit_files("")) if os.path.lexists(path)]
    for path in found:
        ours = path.is_file() and not path.is_symlink() and path.read_text().startswith(UNIT_MARKER)
        check(ours, f"{path} was not made by this program. Nothing was changed.")
    return found


def install(list_file):
    installed_units()
    UNITS.mkdir(parents=True, exist_ok=True)
    for name, text in unit_files(list_file).items():
        (UNITS / name).write_text(text)
    systemctl("daemon-reload")
    systemctl("enable", "--now", "backups.timer")
    print("Installed. It runs every night at 03:00. To save now: ./backups.py run")


def uninstall():
    units = installed_units()
    if UNITS / "backups.timer" in units:
        systemctl("disable", "--now", "backups.timer")
    for unit in units:
        unit.unlink()
    systemctl("daemon-reload")
    print("Uninstalled. The saved copies and the list are still there.")


def main():
    parser = argparse.ArgumentParser(description="Saves a list of folders every night, and restores them.")
    parser.add_argument("--list", type=Path, default=DEFAULT_LIST, help=f"the list to use (normally {DEFAULT_LIST})")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="save everything on the list now")
    commands.add_parser("status", help="show the last good night in each place, and anything wrong")
    restoring = commands.add_parser("restore", help="copy a saved night into a new folder")
    restoring.add_argument("folder", type=Path, help="the new folder to make")
    restoring.add_argument("--night", help="a date such as 2026-01-31 (normally the latest)")
    restoring.add_argument("--name", help="one name from the list (normally everything)")
    commands.add_parser("install", help="run every night")
    commands.add_parser("uninstall", help="stop running every night; the saved copies stay")
    args = parser.parse_args()

    os.umask(0o077)
    list_file = Path(os.path.abspath(args.list.expanduser()))
    record_file = list_file.with_suffix(".last-run.json")
    try:
        if args.command == "uninstall":
            return uninstall()
        data = read_list(list_file)
        if args.command == "run":
            return run(data, record_file)
        if args.command == "status":
            return status(data, record_file, datetime.now())
        if args.command == "restore":
            return restore(data, args.folder, args.night, args.name)
        return install(list_file)
    except (Problem, OSError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

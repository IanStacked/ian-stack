#!/usr/bin/env python3
"""Runs a command once the computer has room for it: room COMMAND...

Heavy tests that start through it run side by side for as long as the computer keeps up. The README says how.
"""

import ctypes
import fcntl
import os
import shutil
import signal
import sys
import time
from pathlib import Path

# What counts as too high. It describes the computer, not what runs on it.
PROCESSORS = 95  # % of all of them busy
MEMORY = 10  # % of the time that something stood still because memory was short
LOOK = 10  # seconds that one look at them takes

HOME = Path(os.environ.get("ROOM_HOME") or f"/tmp/room-{os.getuid()}")
STALLED = Path("/proc/pressure/memory")
CHILDREN = Path(f"/proc/self/task/{os.getpid()}/children")


def say(words):
    print(f"room: {words}", file=sys.stderr, flush=True)


def counters():
    """What Linux counts: processor time, how much of it went unused, and microseconds that something was stalled on memory."""
    with open("/proc/stat") as file:
        ticks = [int(word) for word in file.readline().split()[1:9]]
    return sum(ticks), ticks[3] + ticks[4], int(STALLED.read_text().split("total=")[1].split()[0])


def look(child=None):
    """Watch the computer for a moment. Returns the pressure and None, or None and the child's exit code if that ended."""
    before, began = counters(), time.monotonic()
    while (seconds := time.monotonic() - began) < LOOK:
        if child and (code := ended(child)) is not None:
            return None, code
        time.sleep(0.1)
    spent, unused, stalled = (now - then for now, then in zip(counters(), before))
    return (100 - 100 * unused / spent, stalled / seconds / 10_000), None


def high(pressure):
    return pressure[0] >= PROCESSORS or pressure[1] >= MEMORY


def ended(child):
    """The child's exit code, or None while it runs. Also clears away what it lost, which became this process's own."""
    while (found := os.waitpid(-1, os.WNOHANG))[0]:
        if found[0] == child:
            code = os.waitstatus_to_exitcode(found[1])
            return code if code >= 0 else 128 - code
    return None


def end():
    """End everything this process started. Whatever loses its parent becomes a child of this one, so nothing gets away."""
    try:
        while True:
            for child in CHILDREN.read_text().split():
                os.kill(int(child), signal.SIGKILL)
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
            time.sleep(0.02)
    except ChildProcessError:  # none left
        pass


def running():
    """The runs going on now, oldest first. Each holds a lock on its file, which ends with it however it ends."""
    found = []
    for file in sorted(HOME.glob("run-*")):
        try:
            with open(file) as probe:
                fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
            file.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
        except BlockingIOError:
            found.append(file)
    return found


def attempt(command):
    """Wait for room and run the command. Returns its exit code, or None if it was stopped to make room."""
    if running():
        say("waiting for room on this computer")
    began = time.monotonic()
    with open(HOME / "door", "w") as door:  # one at a time, so each start shows in what the next one sees
        fcntl.flock(door, fcntl.LOCK_EX)
        while running() and high(look()[0]):
            pass
        new, mine = HOME / "new", HOME / f"run-{time.monotonic_ns():020}"
        file = open(new, "w")
        fcntl.flock(file, fcntl.LOCK_EX)
        new.rename(mine)
        child = os.posix_spawnp(command[0], command, {**os.environ, "ROOM": "1"})
    if (waited := time.monotonic() - began) > 1:
        say(f"starting after {waited:.0f} s")
    with file:
        last = (0, 0)
        while True:
            pressure, code = look(child)
            if code is not None:
                return code
            newest = running()[1:][-1:] == [mine]  # and not the only one, so something always finishes
            if newest and high(last) and high(pressure):
                end()
                say("stopped to make room, because the computer is too busy (processors %.0f%% in use, %.0f%% of the time short of memory). It starts over" % pressure)
                return None
            last = pressure if newest else (0, 0)


def main():
    command = sys.argv[1:]
    if not command:
        sys.exit(__doc__.split("\n\n")[0])
    if not shutil.which(command[0], os.F_OK):
        say(f"{command[0]}: not found")
        sys.exit(127)  # as a shell does
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # Python ignores it, and the command would too
    if "ROOM" in os.environ or not (STALLED.exists() and CHILDREN.exists()):
        os.environ["ROOM"] = "1"  # or a script that starts itself again through room would never stop
        os.execvp(command[0], command)  # part of a run already, or not on Linux
    HOME.mkdir(exist_ok=True)
    ctypes.CDLL(None).prctl(36, 1)  # PR_SET_CHILD_SUBREAPER, which end() needs
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, lambda number, _: (end(), sys.exit(128 + number)))
    while (code := attempt(command)) is None:
        pass
    sys.exit(code)


if __name__ == "__main__":
    main()

"""Everything that knows about Linux. A Mac would be another file with these functions.

A scope is a named group of processes that systemd keeps together. It has a folder with a file that pauses all of them.
"""

import errno
import os
import subprocess
from pathlib import Path

SCOPES = Path(f"/sys/fs/cgroup/user.slice/user-{os.getuid()}.slice/user@{os.getuid()}.service/app.slice")
STAT = Path("/proc/stat")  # its first line is how all processors together have spent their time since the computer started
_asked = (0, 0)  # the working and the whole time, when last asked


def free_memory():
    """The share of the computer's memory that programs could still get, from 0 to 1."""
    lines = Path("/proc/meminfo").read_text().splitlines()
    kilobytes = {name: int(rest.split()[0]) for name, rest in (line.split(":") for line in lines)}
    return kilobytes["MemAvailable"] / kilobytes["MemTotal"]


def processors_busy():
    """The share of all processors' time spent working since this was last asked, from 0 to 1."""
    global _asked
    user, nice, system, idle, disk, *rest = map(int, STAT.read_text().split("\n", 1)[0].split()[1:9])
    working = user + nice + system + sum(rest)
    before, _asked = _asked, (working, working + idle + disk)  # a processor waiting for the disk is free for other work
    return (_asked[0] - before[0]) / max(1, _asked[1] - before[1])


def in_scope(name, command):
    """The command that runs `command` in a new scope, with everything it starts."""
    return [
        "systemd-run", "--user", "--scope", "--quiet", "--collect", "--slice=app.slice",
        f"--unit={name}", "--property=KillSignal=SIGKILL", *command,
    ]  # fmt: skip


def freeze(name, on):
    """Pause everything in a scope where it is, or let it carry on. False if there is no such scope."""
    try:
        (SCOPES / f"{name}.scope" / "cgroup.freeze").write_text("1" if on else "0")
    except FileNotFoundError:
        return False
    except OSError as error:
        if error.errno == errno.ENODEV:  # it ended just now
            return False
        raise
    return True


def end_scope(name):
    """Stop everything in a scope, also when it is paused. Does nothing if there is no such scope."""
    done = subprocess.run(["systemctl", "--user", "stop", f"{name}.scope"], capture_output=True, text=True, timeout=120)
    if done.returncode not in (0, 5):  # 5 is no such scope
        raise RuntimeError(f"{name} could not be stopped: {done.stderr.strip()}")

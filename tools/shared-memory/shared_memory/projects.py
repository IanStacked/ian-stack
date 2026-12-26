"""Which project a folder belongs to: the same for every worktree and every clone of one repo."""
import functools
import os
import re
import subprocess

URL = re.compile(r"^(?:\w+://)?(?:[^@/]+@)?[^/:]+(?::\d+(?=/))?[:/]+(.+?)(?:\.git)?/*$")


@functools.cache
def project(folder, hops=5):
    """What its origin is called there, such as `pat/bakery`; without an origin, where its git data is;
    outside git, the folder itself."""
    if not folder:
        return ""
    origin = _git(folder, "config", "--get", "remote.origin.url")
    if origin.startswith(("/", ".", "~", "file://")):       # a clone of a clone on this computer
        near = os.path.join(folder, os.path.expanduser(origin.removeprefix("file://")))
        return project(os.path.realpath(near), hops - 1) if hops else os.path.realpath(near)
    if URL.match(origin):
        return URL.match(origin)[1].lower()
    return _git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir") or os.path.realpath(folder)


def _git(folder, *command):
    try:
        return subprocess.run(["git", "-C", folder, *command], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""

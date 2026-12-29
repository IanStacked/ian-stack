"""The check-in: runs the person's add-ons when a message is sent, and gives the chat what they print."""
import contextlib
import json
import os
import signal
import subprocess
import tempfile
import time

ADD_ON, ADD_ONS, SECONDS = 1500, 4000, 2


def check_in(chat, folder, place, others=None):
    """What each program in the person's add-ons folder prints, under its name. All run at once, for 2 seconds."""
    try:
        programs = sorted(p for p in place.iterdir() if p.is_file() and os.access(p, os.X_OK) and p.name[0] != ".")
    except OSError:
        return ""
    about = {"SHARED_MEMORY_CHAT": chat, "SHARED_MEMORY_FOLDER": folder}
    running, out = [], ""
    for program in programs:
        printed, given = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        given.write(json.dumps(others).encode())  # too long for a variable once there are many chats
        given.seek(0)
        try:
            # Not started in the project's folder, where what lies around could change what it does.
            run = subprocess.Popen([program], stdin=given, stdout=printed, stderr=subprocess.DEVNULL,
                                   cwd=place, env={**os.environ, **about}, start_new_session=True)
        except OSError:
            run = None
        running.append((program.name, run, printed))
    end = time.monotonic() + SECONDS
    for name, run, printed in running:
        note = "[could not be started]"
        if run:
            try:
                code = run.wait(max(0, end - time.monotonic()))
                note = f"[failed with exit code {code}]" if code else ""
            except subprocess.TimeoutExpired:
                note = f"[stopped after {SECONDS} seconds]"
            with contextlib.suppress(ProcessLookupError):
                os.killpg(run.pid, signal.SIGKILL)  # and whatever it started
        printed.seek(0)
        text = printed.read(1_000_000).decode(errors="replace").strip()
        if len(text) > ADD_ON:
            text = f"{text[:ADD_ON]} [cut: {len(text) - ADD_ON:,} more characters]"
        text = "\n".join(t for t in (text, note) if t)
        if text:
            block = f"\n=== Add-on: {name}\n{text}\n"
            out += block if _size(out + block) <= ADD_ONS else f"\n=== Add-on: {name}\n[no room]\n"
    return out


def _size(text):
    return len(text.encode(errors="replace"))

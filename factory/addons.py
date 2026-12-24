"""The two add-on spots. An add-on is an executable file in the addons folder, named for its spot.

question: gets the task and its question. What it prints is the answer; printing nothing passes it to the chat.
ready:    gets the task, once per commit that is ready to merge. What it prints is saved as a step.

Both get JSON on stdin: the task's row, as in store.py.
"""

import json
import os
import subprocess

from . import store


def run(spot, task):
    file = store.HOME / "addons" / spot
    if not os.access(file, os.X_OK):
        return ""
    done = subprocess.run([str(file)], input=json.dumps(task), capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"the {spot} add-on failed: {done.stderr.strip()[-2000:]}")
    return done.stdout.strip()

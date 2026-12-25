"""When a step runs. A step is one agent's turn or one test run, the two things that take real memory and processors.

1. Room? Start the next step, one at a time, with work already underway going first.
2. An agent that has started finishes its turn. The Factory never reaches inside one, so every model is the same.
3. Memory getting low? Start nothing, and pause the newest of the Factory's own test runs. Room again? Resume it.

The oldest step always keeps running, so something always finishes.
`look` is those rules. `keep_looking` repeats it every second for as long as the Factory runs.
"""

import sys
import threading
import time
from contextlib import contextmanager

from . import computer, store

lock = threading.RLock()
steps = []
last = 0.0  # when a step last started or resumed


class Step:
    def __init__(self, task):
        held = store.held(task["id"]) or {"kind": "running", "id": None}  # a restart can leave one
        self.task = task
        self.started = 0.0  # 0 while it waits for room
        self.go = threading.Event()
        self.scope = ""  # a test run's scope, which is what can be paused
        self.paused = self.slept = 0.0  # since when it is paused, and the seconds it was paused before that
        self.kind, self.row, self.text = held["kind"], held["id"], ""  # what Agent Trace says now, and in which row

    def ran(self):
        """Seconds it has run for, without the time it was paused."""
        with lock:
            return (self.paused or time.time()) - self.started - self.slept


@contextmanager
def step(task):
    """Wait for room, then run the step inside, unless the task was closed meanwhile."""
    this = Step(task)
    with lock:
        steps.append(this)
    try:
        this.go.wait()
        store.check_open(task["id"])
        yield this
    finally:
        with lock:
            steps.remove(this)


def look():
    config = store.config()
    start, pause_below, too_busy = (config[name] / 100 for name in ("start_free_memory_pct", "pause_free_memory_pct", "max_cpu_busy_pct"))
    gap = config["step_gap_seconds"]
    with lock:
        free, busy = computer.free_memory(), computer.processors_busy()
        short = f"{free:.0%} of memory is free, and it takes {start:.0%}" if free < start else ""
        if busy >= too_busy:
            short = f"the processors are {busy:.0%} busy, and it takes less than {too_busy:.0%}"

        running, line = in_order()
        if running and running[0].paused:
            carry_on(running[0])
        elif free < pause_below:
            newest = (s for s in reversed(running[1:]) if s.scope and not s.paused)
            any(pause(s) for s in newest)  # stops at the first that pauses
        elif line and not short and time.time() - last >= gap:
            carry_on(line[0])

        try:
            running, line = in_order()
            for ahead, s in enumerate(line):
                tell(s, short or (f"there is room, and {ahead} ahead of it in line" if ahead else f"there is room, and steps start {gap} seconds apart"))
            for s in running:
                if not s.paused:
                    tell(s, f"{free:.0%} of memory is free")
        finally:
            for s in running:
                s.go.set()


def in_order():
    """The running steps, oldest first. Then the line for room: what is paused, then tasks underway, then new ones."""
    running = sorted((s for s in steps if s.started), key=lambda s: s.started)
    waiting = sorted((s for s in steps if not s.started), key=lambda s: (not s.task["thread"], s.task["created"]))
    return running, [s for s in running if s.paused] + waiting


def carry_on(step):
    """Start it, or resume it."""
    global last
    if step.paused:
        computer.freeze(step.scope, False)
        step.slept += time.time() - step.paused
        step.paused = 0.0
    last = time.time()
    step.started = step.started or last


def pause(step):
    if computer.freeze(step.scope, True):
        step.paused = time.time()
    return step.paused


def tell(step, why):
    """Keep Agent Trace right: a new row when a step starts to wait, pauses or runs again, and its reason up to date."""
    kind = "waiting for room" if not step.started else "paused" if step.paused else "running"
    text = f"{kind.capitalize()}: {why}."
    if kind != step.kind:
        step.row = store.step(step.task["id"], kind, text)
    elif text != step.text and kind != "running":
        store.reword(step.row, text)
    step.kind, step.text = kind, text


def stop():
    """Agents carry on without the Factory. Its test runs don't, because nothing would read their result."""
    lock.acquire()  # and never released, so no step starts, pauses or finishes from here on
    for s in steps:
        if s.scope:
            computer.end_scope(s.scope)


def keep_looking():
    computer.processors_busy()  # so that the first look sees the second before it
    while True:
        time.sleep(1)
        try:
            look()
        except Exception as error:  # noqa: BLE001 - one bad look must not end the looking
            print(f"room: {error!r}", file=sys.stderr, flush=True)

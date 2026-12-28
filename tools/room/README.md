# Room

Lets heavy tests run side by side for as long as the computer keeps up. `room COMMAND` waits until there is room, runs the command, and ends with its exit code. If it had to stop the command, it runs it again. So whoever called it sees that it took longer, and never a failure that came from the stop.

It counts no slots and knows nothing about what it runs. It looks at the computer, for 10 seconds at a time:

1. **The pressure is low:** the next one in line starts. The one after it looks for another 10 seconds first, so each sees what the last one added.
2. **The pressure is high:** nothing new starts, unless nothing is running.
3. **It stays high,** for two looks in a row: the newest one is stopped, with everything it started, and goes to the back of the line. The oldest is never stopped, so something always finishes.

High is 95% of all processors in use, or something standing still for lack of memory 10% of the time. Those lines at the top of [`room.py`](room.py) are the settings, and they are about the computer. On Ian's, with 24 processor threads and 29 GB, three full browser checks of a game ran together just under them. A fourth took free memory from 8 to 4 GB and went over both, so it was stopped and ran later.

## In a test

A test can put itself in line, so nobody has to remember to, and just run where `room` isn't installed. In a shell script:

```sh
[ -n "$ROOM" ] || ! command -v room > /dev/null || exec room "$0" "$@"
```

In Node, `process.execve` does what `exec` does here. `ROOM` is set in everything it runs. A `room` inside another one runs its command right away, because the outer one has the room already.

Put it around the heavy part and not the whole check, because all that is in it starts over after a stop.

It can be stopped at any moment and start over, without a chance to clean up, so it has to be a command that this can't hurt. What it printed before the stop stays above the new start.

## What it doesn't see

- **The graphics card.** Linux has no pressure for it. If tests fail together while `room` finds plenty of room, look there first.
- **Work that starts without it.** That counts in the pressure, but isn't held back or stopped.

It works on Linux. On a Mac it runs the command and does nothing else.

## Test

```
uv run --no-project --with pytest python -m pytest -q tests
```

The tests run real commands. Only the pressure is made up.

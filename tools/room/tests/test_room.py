"""Runs real commands through room. Only what Linux counts is made up, or the tests would need a computer that is out of room."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOM = Path(__file__).resolve().parent.parent / "room.py"
linux = pytest.mark.skipif(sys.platform != "linux", reason="elsewhere it only runs the command")
# room, with quick looks and with the pressure that a file says. Each look takes the next line of it, and then the first again.
MADE_UP = """
import sys, time
sys.path.insert(0, sys.argv.pop(1))
import room
past, count, calls = [time.monotonic()], [0, 0, 0], []
def line(i):
    lines = open(room.HOME / "pressure").read().splitlines()
    return map(float, lines[i % len(lines)].split())
def counters():
    busy, short, _ = line(len(calls) // 2)  # a look calls this twice
    calls.append(0)
    now = time.monotonic()
    ticks = (now - past[0]) * 1e6
    past[0] = now
    for i, more in enumerate((ticks, ticks * (1 - busy / 100), ticks * short / 100)):
        count[i] += more
    return tuple(count)
room.counters, room.card, room.LOOK = counters, lambda: [*line(len(calls) // 2 - 1)][2], 0.3
room.main()
"""


def until(true, seconds=10):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.02)


class Computer:
    def __init__(self, folder):
        self.folder, self.runs = folder, []
        self.pressure(20)

    def pressure(self, *processors, memory=0, card=0):
        (self.folder / "next").write_text("\n".join(f"{busy} {memory} {card}" for busy in processors))
        (self.folder / "next").rename(self.folder / "pressure")

    def run(self, name, command="sleep 60"):
        """A run that writes its name down each time it starts."""
        env = {**os.environ, "ROOM_HOME": str(self.folder)}
        env.pop("ROOM", None)
        script = f"echo {name} >> {self.folder}/started; {command}"
        with open(self.folder / f"{name}-said", "w") as said:
            run = subprocess.Popen([sys.executable, "-c", MADE_UP, str(ROOM.parent), "sh", "-c", script], env=env, stderr=said)
        self.runs.append(run)
        return run

    def started(self):
        file = self.folder / "started"
        return file.read_text().split() if file.exists() else []


@pytest.fixture
def computer(tmp_path):
    computer = Computer(tmp_path)
    yield computer
    for run in computer.runs:
        run.terminate()
        run.wait(10)


def alive(file):
    """Whether the process that wrote its number in this file still runs."""
    try:
        return Path(f"/proc/{int(file.read_text())}/stat").read_text().split(") ")[1][0] != "Z"
    except FileNotFoundError:
        return False


@linux
def test_they_run_side_by_side_while_there_is_room_and_start_one_by_one(computer):
    for name in "abc":
        computer.run(name, f"date +%s.%N >> {computer.folder}/times; sleep 60")
    until(lambda: sorted(computer.started()) == ["a", "b", "c"])
    until(lambda: len((computer.folder / "times").read_text().split()) == 3)
    first, second, third = map(float, (computer.folder / "times").read_text().split())
    assert second - first > 0.2 and third - second > 0.2  # so each sees what the last one added


@linux
@pytest.mark.parametrize(
    "processors, memory, card, why",
    [(99, 0, 0, "processors 99% in use"), (20, 50, 0, "short of memory 50% of the time"), (20, 0, 60, "graphics card 60% full")],
)
def test_nothing_new_starts_under_pressure_except_when_nothing_runs(computer, processors, memory, card, why):
    computer.pressure(processors, memory=memory, card=card)
    first = computer.run("a", "sleep 2")
    until(lambda: computer.started() == ["a"])
    computer.run("b")
    time.sleep(1)
    assert computer.started() == ["a"]
    assert (computer.folder / "b-said").read_text().splitlines()[1:] == [f"room: still waiting: {why}"]  # once, not each look
    first.wait()
    until(lambda: computer.started() == ["a", "b"])


@linux
def test_under_lasting_pressure_the_newest_starts_over_and_the_oldest_goes_on(computer):
    """Each leaves behind a process with its own group and one that lost its parent, as browsers and servers do."""
    leave = "setsid sleep 60 & echo $! > {0}/{1}-group; (sh -c 'echo $$ > {0}/{1}-lost; exec sleep 60' &); wait; sleep 60"
    old = computer.run("old", leave.format(computer.folder, "old"))
    until(lambda: computer.started() == ["old"])
    new = computer.run("new", f"[ -f {computer.folder}/again ] && exit 3; " + leave.format(computer.folder, "new"))
    until(lambda: (computer.folder / "new-lost").exists() and (computer.folder / "new-group").exists())
    computer.pressure(99)
    until(lambda: not alive(computer.folder / "new-lost") and not alive(computer.folder / "new-group"))
    (computer.folder / "again").touch()
    time.sleep(1)
    assert computer.started() == ["old", "new"] and old.poll() is None and new.poll() is None
    assert alive(computer.folder / "old-lost") and alive(computer.folder / "old-group")
    computer.pressure(20)
    assert new.wait(10) == 3  # who called it sees only how it ended
    assert computer.started() == ["old", "new", "new"]
    stopped = "room: stopped to make room, because the computer is too busy (processors 99% in use). It starts over"
    assert stopped in (computer.folder / "new-said").read_text().splitlines()


@linux
def test_a_short_spike_stops_nothing(computer):
    computer.run("old")
    until(lambda: computer.started() == ["old"])
    computer.run("new")
    until(lambda: computer.started() == ["old", "new"])
    computer.pressure(99, 20)  # every other look is high
    time.sleep(2)  # six looks
    assert computer.started() == ["old", "new"]


@linux
def test_a_card_that_two_fill_holds_back_a_third_but_stops_neither(computer):
    for name in "ab":
        computer.run(name)
    until(lambda: sorted(computer.started()) == ["a", "b"])
    computer.pressure(20, card=93)  # what two checks of Browser Zombies take together
    computer.run("c")
    time.sleep(2)  # six looks
    assert sorted(computer.started()) == ["a", "b"]


@linux
def test_a_moment_with_room_on_the_card_is_not_enough_to_start(computer):
    computer.run("a")
    until(lambda: computer.started() == ["a"])
    computer.pressure(20)
    lines = [f"20 0 {card}" for card in (60, 30, 30)]  # two looks with room between the full ones
    (computer.folder / "pressure").write_text("\n".join(lines))
    computer.run("b")
    time.sleep(3)
    assert computer.started() == ["a"]
    computer.pressure(20, card=30)
    until(lambda: computer.started() == ["a", "b"])


@linux
def test_a_card_that_is_all_but_full_stops_the_newest(computer):
    old = computer.run("old")
    until(lambda: computer.started() == ["old"])
    new = computer.run("new")
    until(lambda: computer.started() == ["old", "new"])
    computer.pressure(20, card=99)
    until(lambda: "(graphics card 99% full). It starts over" in (computer.folder / "new-said").read_text())
    computer.pressure(20)
    until(lambda: computer.started() == ["old", "new", "new"])
    assert old.poll() is None and new.poll() is None


@pytest.mark.parametrize(
    "script, full",
    [("echo '1000, 3000'; echo '3000, 1000'", 75), ("echo '[N/A], [N/A]'", 0), ("echo '9, 1'; exit 9", 0), (None, 0)],
)
def test_it_asks_the_fullest_card_and_does_without_an_answer(tmp_path, script, full):
    if script:
        (tmp_path / "nvidia-smi").write_text(f"#!/bin/sh\n{script}\n")
        (tmp_path / "nvidia-smi").chmod(0o755)
    ask = [sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOM.parent)!r}); import room; print(room.card())"]
    assert float(subprocess.run(ask, env={"PATH": str(tmp_path)}, capture_output=True, text=True, check=True).stdout) == full


@linux
def test_ending_it_ends_all_it_started(computer):
    run = computer.run("a", f"setsid sleep 60 & echo $! > {computer.folder}/group; wait")
    until(lambda: (computer.folder / "group").exists() and (computer.folder / "group").read_text())
    run.send_signal(signal.SIGTERM)
    assert run.wait(10) == 128 + signal.SIGTERM and not alive(computer.folder / "group")


@linux
def test_one_that_was_killed_holds_nobody_up(computer):
    computer.pressure(99)
    killed = computer.run("a", "sleep 1")
    until(lambda: computer.started() == ["a"])
    killed.kill()
    computer.run("b")
    until(lambda: computer.started() == ["a", "b"])


@pytest.mark.parametrize("script, code", [("echo said; exit 3", 3), (f"{ROOM} echo said", 0)])
def test_the_real_one_runs_a_command_as_if_it_wasnt_there(tmp_path, script, code):
    env = {**os.environ, "ROOM_HOME": str(tmp_path / "home")}
    env.pop("ROOM", None)
    done = subprocess.run([ROOM, "sh", "-c", script], env=env, capture_output=True, text=True)
    assert (done.returncode, done.stdout, done.stderr) == (code, "said\n", "")


def test_a_script_that_puts_itself_in_line_runs_once_where_nothing_can_be_measured(tmp_path):
    room, script = tmp_path / "room", tmp_path / "script"
    room.write_text(f"""#!{sys.executable}
import sys
sys.path.insert(0, {str(ROOM.parent)!r})
import room
room.STALLED = room.Path("/nonexistent")
room.main()
""")
    line = next(line for line in (ROOM.parent / "README.md").read_text().splitlines() if 'exec room "$0"' in line)
    script.write_text(f"#!/bin/sh\necho start >&2\n{line}\necho said $*\n")
    room.chmod(0o755)
    script.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"}
    env.pop("ROOM", None)
    done = subprocess.run([script, "it"], env=env, capture_output=True, text=True, timeout=10)
    assert (done.returncode, done.stdout, done.stderr) == (0, "said it\n", "start\nstart\n")  # itself, and once through room


def test_a_command_that_does_not_exist_ends_as_in_a_shell(tmp_path):
    done = subprocess.run([ROOM, "nonesuch"], env={**os.environ, "ROOM_HOME": str(tmp_path)}, capture_output=True, text=True)
    assert (done.returncode, done.stdout, done.stderr) == (127, "", "room: nonesuch: not found\n")

"""The rules, with a pretend computer. Then a real test run, really paused, where systemd is there to do it."""

import subprocess
import sys
import threading
import time

import pytest

from factory import computer, page, pipeline, room, store

REAL_BUSY = computer.processors_busy


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "HOME", tmp_path / "store")
    monkeypatch.setattr(room, "lock", threading.RLock())
    monkeypatch.setattr(room, "steps", [])
    monkeypatch.setattr(room, "last", 0.0)

    class World:
        free, busy, now, frozen = 0.5, 0.5, 1000.0, set()

        def step(self, started=0.0, tests=True, **fields):
            """A step of a new task, as `room.step` adds it."""
            fields = {"repo": "", "request": "x", "chat": "", "builder": "a:b", "reviewer": "c:d", "base": "main", "tests": "", **fields}
            step = room.Step(store.get(store.add(**fields)))
            step.started = started
            step.scope = step.task["id"] if started and tests else ""
            room.steps.append(step)
            return step

        def look(self, seconds=store.DEFAULTS["step_gap_seconds"]):
            self.now += seconds
            room.look()

        def said(self, step):
            return [s["kind"] for s in store.steps(step.task["id"])][1:]

    w = World()
    w.frozen = set()
    monkeypatch.setattr(computer, "free_memory", lambda: w.free)
    monkeypatch.setattr(computer, "processors_busy", lambda: w.busy)
    monkeypatch.setattr(computer, "freeze", lambda name, on: (w.frozen.add if on else w.frozen.discard)(name) or True)
    monkeypatch.setattr(room, "time", type("clock", (), {"time": lambda: w.now, "sleep": time.sleep}))
    return w


def locked(*args, **data):
    raise RuntimeError("database is locked")


def test_steps_start_one_at_a_time_with_work_underway_first(world):
    new, underway = world.step(created=1), world.step(created=2, thread="thread")
    world.look()
    assert underway.go.is_set() and not new.started
    world.look(9)
    assert not new.started
    world.look(1)
    assert new.go.is_set() and world.said(new) == ["waiting for room", "running"]
    assert world.said(underway) == []


def test_a_step_in_line_says_what_it_waits_for_now(world):
    first, second, third = (world.step(created=n) for n in (1, 2, 3))
    world.free = 0.2
    world.look()
    assert "20% of memory" in page.held(third.task)
    world.free = 0.5
    world.look()
    assert first.started and "steps start 10 seconds apart" in page.held(second.task)
    assert "there is room, and 1 ahead" in page.held(third.task) and "20%" not in page.held(third.task)
    world.look()
    assert "steps start 10 seconds apart" in page.held(third.task)
    assert world.said(third) == ["waiting for room"]


@pytest.mark.parametrize("short, why", [({"free": 0.24}, "24% of memory"), ({"busy": 0.95}, "processors are 95% busy")])
def test_a_step_waits_for_room_and_the_page_says_why(world, short, why):
    step = world.step()
    vars(world).update(short)
    world.look()
    world.look()
    assert not step.started and world.said(step) == ["waiting for room"]
    assert why in page.home() and why in page.trace(step.task).split("<details")[0]
    world.free = world.busy = 0.5
    world.look()
    assert step.started and store.held(step.task["id"]) is None
    assert why not in page.home()


def test_the_numbers_in_the_settings_count_from_the_next_look(world):
    oldest, tests, new = world.step(started=1), world.step(started=2), world.step()
    world.free, world.busy = 0.3, 0.7
    store.save_settings({"start_free_memory_pct": 40})
    world.look()
    assert not new.started and "it takes 40%" in page.held(new.task)
    store.save_settings({"max_cpu_busy_pct": 60})
    world.look()
    assert not new.started and "less than 60%" in page.held(new.task)
    store.save_settings({"start_free_memory_pct": 50, "pause_free_memory_pct": 35})
    world.look()
    assert world.frozen == {tests.scope}
    store.save_settings({"step_gap_seconds": 30})
    world.look()
    assert not tests.paused and not new.started
    world.look(29)
    assert not new.started
    world.look(1)
    assert new.started


def test_starts_follow_the_processors_as_they_fill_and_empty(world, tmp_path, monkeypatch):
    monkeypatch.setattr(computer, "processors_busy", REAL_BUSY)
    monkeypatch.setattr(computer, "STAT", tmp_path / "stat")
    spent = [0] * 10

    def second(user=0, idle=0, disk=0):
        for at, more in ((0, user), (3, idle), (4, disk)):
            spent[at] += more
        (tmp_path / "stat").write_text(f"cpu  {' '.join(map(str, spent))}\ncpu0 1 2 3\n")
        world.look()
    second(idle=1000)
    a, b, c = (world.step(created=n) for n in (1, 2, 3))
    second(user=95, idle=5)  # suddenly full
    assert not a.started and "95% busy" in page.held(a.task)
    second(user=50, idle=50)
    assert a.started and not b.started
    second(user=100)
    assert not b.started
    second(user=5, disk=95)  # programs wait for the disk, and the processors are free
    assert b.started and not c.started


def test_low_memory_pauses_the_newest_test_runs_and_never_an_agent_or_the_oldest(world):
    oldest, middle = world.step(started=1), world.step(started=2)
    agent, newest = world.step(started=3, tests=False), world.step(started=4)
    waiting = world.step()
    world.free = 0.09
    world.look(1)
    assert world.frozen == {newest.scope}
    for _ in range(3):
        world.look(1)
    assert world.frozen == {newest.scope, middle.scope}
    assert world.said(agent) == world.said(oldest) == [] and not waiting.started
    world.free = 0.2  # not low any more, and not room either
    world.look()
    assert len(world.frozen) == 2 and "Paused: 20% of memory is free" in page.home()


def test_paused_test_runs_resume_oldest_first_and_before_anything_starts(world):
    agent, middle, new = world.step(started=1, tests=False), world.step(started=2), world.step(started=3)
    waiting = world.step(thread="thread")
    world.free = 0.09
    world.look(1)
    world.look(1)
    world.free = 0.5
    world.look()
    assert world.frozen == {new.scope}
    world.look()
    assert world.frozen == set() and not waiting.started
    world.look()
    assert waiting.started


def test_a_paused_test_run_that_becomes_the_oldest_carries_on_without_room(world):
    agent, tests = world.step(started=1, tests=False), world.step(started=2)
    world.free = 0.05
    world.look(1)
    room.steps.remove(agent)
    world.look(1)
    world.look(1)
    assert world.frozen == set() and world.said(tests) == ["paused", "running"]


def test_a_test_run_that_just_ended_is_passed_over(world, monkeypatch):
    world.step(started=1)
    middle, new = world.step(started=2), world.step(started=3)
    freeze = computer.freeze
    monkeypatch.setattr(computer, "freeze", lambda name, on: name != new.scope and freeze(name, on))
    world.free = 0.05
    world.look(1)
    assert world.frozen == {middle.scope} and world.said(new) == []


def test_time_paused_is_not_time_run(world):
    world.step(started=1)
    step = world.step(started=world.now)
    world.free = 0.05
    world.look(5)
    world.now += 1000
    assert step.ran() == 5
    world.free = 0.5
    world.look(0)
    world.now += 2
    assert step.ran() == 7


def test_a_resume_that_fails_is_tried_again(world, monkeypatch):
    old, new = world.step(started=1), world.step(started=2)
    world.free = 0.05
    world.look(1)
    room.steps.remove(old)
    with monkeypatch.context() as broken:
        broken.setattr(computer, "freeze", locked)
        with pytest.raises(RuntimeError):
            world.look(1)
    assert new.paused and store.held(new.task["id"])
    world.look(1)
    assert world.frozen == set() and world.said(new) == ["paused", "running"]


def test_what_cannot_be_saved_still_happens_and_is_saved_later(world, monkeypatch):
    oldest, tests, waiting = world.step(started=1), world.step(started=2), world.step()

    def look_while_locked():
        with monkeypatch.context() as broken:
            broken.setattr(store, "step", locked)
            broken.setattr(store, "reword", locked)
            with pytest.raises(RuntimeError):
                world.look()
    world.free = 0.05
    look_while_locked()
    assert tests.paused and world.frozen == {tests.scope}
    world.look(1)
    assert world.said(tests) == ["paused"]
    world.free = 0.5
    look_while_locked()
    assert not tests.paused and world.frozen == set()
    world.look(1)
    assert world.said(tests) == ["paused", "running"]
    look_while_locked()
    assert waiting.go.is_set()
    world.look(1)
    assert world.said(waiting) == ["waiting for room", "running"]


def test_a_restart_carries_on_from_what_agent_trace_said(world):
    before = world.step()
    world.free = 0.2
    world.look()
    room.steps[:] = [again := room.Step(before.task)]
    world.free = 0.22
    world.look()
    assert "22%" in page.held(before.task) and world.said(before) == ["waiting for room"]
    world.free = 0.5
    world.look()
    assert again.go.is_set() and not page.held(before.task)


def test_a_stop_ends_the_test_runs(world, monkeypatch):
    ended = []
    monkeypatch.setattr(computer, "end_scope", ended.append)
    world.step(started=1, tests=False)
    tests = world.step(started=2)
    room.stop()
    assert ended == [tests.scope]


def scopes_work():
    try:
        return subprocess.run(computer.in_scope("factory-can-pause", ["true"]), capture_output=True).returncode == 0
    except OSError:
        return False


@pytest.fixture
def real(tmp_path, monkeypatch):
    """A task to run real tests for, and an older step, on a computer with as much room as the test says."""
    if not scopes_work():
        pytest.skip("needs Linux with a systemd user session")
    monkeypatch.setattr(store, "HOME", tmp_path / "store")
    store.save_settings({"step_gap_seconds": 0})
    monkeypatch.setattr(computer, "processors_busy", lambda: 0)
    fields = {"repo": "", "request": "x", "chat": "", "builder": "a:b", "reviewer": "c:d", "base": "main", "tests": ""}
    older = room.Step(store.get(store.add(**fields)))
    older.started = 1
    monkeypatch.setattr(room, "steps", [older])
    return store.get(store.add(**fields, worktree=str(tmp_path)))


def look_while(thread, free, monkeypatch, seconds):
    monkeypatch.setattr(computer, "free_memory", lambda: free)
    end = time.time() + seconds
    while time.time() < end and thread.is_alive():
        room.look()
        time.sleep(0.05)


def test_a_real_test_run_is_paused_and_carries_on(real, tmp_path, monkeypatch):
    monkeypatch.setattr(store, "config", lambda: {**store.DEFAULTS, "step_gap_seconds": 0, "test_timeout_minutes": 5 / 60})
    command = f"{sys.executable} -c 'import time; [(print(n, file=open(\"out\", \"a\")), time.sleep(.1)) for n in range(20)]'"
    thread = threading.Thread(target=pipeline.run_tests, args=(real, command))
    thread.start()
    look_while(thread, 0.5, monkeypatch, 1)
    look_while(thread, 0.05, monkeypatch, 0.5)
    lines = (tmp_path / "out").read_text()
    look_while(thread, 0.05, monkeypatch, 5)  # with the time it ran, longer than its limit
    assert (tmp_path / "out").read_text() == lines != "" and len(lines.split()) < 20
    look_while(thread, 0.5, monkeypatch, 20)
    assert len((tmp_path / "out").read_text().split()) == 20
    assert [s["kind"] for s in store.steps(real["id"])] == ["request", "paused", "running", "tests"]
    assert store.steps(real["id"])[-1]["data"]["ending"] == "passed"


def test_a_real_test_run_over_its_limit_is_stopped_whole(real, tmp_path, monkeypatch):
    monkeypatch.setattr(store, "config", lambda: {**store.DEFAULTS, "step_gap_seconds": 0, "test_timeout_minutes": 1 / 60})
    command = "echo begun; setsid bash -c 'sleep 4; touch late' & sleep 60"
    thread = threading.Thread(target=pipeline.run_tests, args=(real, command))
    thread.start()
    look_while(thread, 0.5, monkeypatch, 20)
    step = store.steps(real["id"])[-1]
    assert "stopped at" in step["data"]["ending"] and "begun" in step["text"]
    time.sleep(3)
    assert not (tmp_path / "late").exists()


def test_a_real_test_run_left_by_a_crash_is_stopped_even_if_paused(real):
    scope = pipeline.tests_scope(real)
    left = subprocess.Popen(computer.in_scope(scope, ["sleep", "60"]))
    while not computer.freeze(scope, True):
        time.sleep(0.05)
    pipeline.finish_old(real)
    assert left.wait(timeout=5) and not computer.freeze(scope, False)
    pipeline.finish_old(real)  # and nothing there is fine

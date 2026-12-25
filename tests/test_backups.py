import contextlib
import errno
import io
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backups  # noqa: E402

PROGRAM = Path(backups.__file__)
NOW = datetime(2026, 1, 20, 3)


class BackupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        self.source = self.top / "source"
        self.place = self.top / "saved"
        self.write("a.txt", "one")

    def write(self, name, text):
        path = Path(os.path.normpath(self.source / name))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def database(self, name, rows=1, wal=False):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.addCleanup(db.close)
        if wal:
            db.execute("pragma journal_mode=wal")
        db.execute("create table pair (a, b)")
        db.execute("begin")
        db.executemany("insert into pair values (?, ?)", [(n, n) for n in range(rows)])
        db.execute("commit")
        return db

    def list(self, extra="", places="", keep=14):
        file = self.top / "list.toml"
        file.write_text(
            f'keep = {keep}\n[[place]]\nfolder = "{self.place}"\n{places}\n'
            f'[[save]]\nname = "things"\npath = "{self.source}"\n{extra}\n'
        )
        return backups.read_list(file)

    def save(self, data, day=0, place=0):
        backups.save_night(data["place"][place], data["save"], data["keep"], NOW + timedelta(days=day))

    def nights(self):
        return [night.name[:10] for night in backups.good_nights(self.place)]

    def quietly(self, function, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            result = function(*args)
        return result, output.getvalue()

    def restore(self, data, night=None, name=None):
        target = self.top / f"restored-{time.monotonic_ns()}"
        self.quietly(backups.restore, data, target, night, name)
        return target

    def saved_names(self, data):
        self.save(data)
        saved = self.restore(data) / "things"
        return {str(path.relative_to(saved)) for path in saved.rglob("*")}


class Restore(BackupTest):
    def test_gives_back_what_was_saved(self):
        self.write("deep/er/b.txt", "two").chmod(0o640)
        self.write("#odd\nname; é", "three")
        (self.source / "empty").mkdir()
        (self.source / "link").symlink_to("a.txt")
        (self.source / "deep").chmod(0o555)
        self.addCleanup((self.source / "deep").chmod, 0o755)
        data = self.list()
        self.save(data)
        restored = self.restore(data)
        subprocess.run(["diff", "-r", "--no-dereference", self.source, restored / "things"], check=True)
        copy, original = restored / "things/deep/er/b.txt", self.source / "deep/er/b.txt"
        self.assertEqual(copy.stat().st_mode, original.stat().st_mode)
        self.assertEqual(copy.stat().st_mtime_ns, original.stat().st_mtime_ns)

    def test_chosen_night_and_name(self):
        other = self.write("../other/file.txt", "other")
        data = self.list(f'[[save]]\nname = "one file"\npath = "{other}"')
        self.save(data)
        self.write("a.txt", "changed")
        self.save(data, day=1)
        self.assertEqual((self.restore(data) / "things/a.txt").read_text(), "changed")
        old = self.restore(data, night="2026-01-20", name="things")
        self.assertEqual((old / "things/a.txt").read_text(), "one")
        self.assertEqual(os.listdir(old), ["things"])
        self.assertEqual((self.restore(data, name="one file") / "one file/file.txt").read_text(), "other")

    def test_never_writes_into_something_that_exists(self):
        data = self.list()
        self.save(data)
        self.write("a.txt", "newer")
        for target in (self.source, self.place / "inside"):
            with self.assertRaises(backups.Problem):
                backups.restore(data, target, None, None)
        self.assertEqual((self.source / "a.txt").read_text(), "newer")
        self.assertFalse((self.place / "inside").exists())

    def test_an_interrupted_restore_never_looks_finished(self):
        data = self.list()
        self.save(data)
        target, partial = self.top / "restored", self.top / "restored.partial"
        real = backups.rsync

        for error in (backups.Problem("the drive went away"), KeyboardInterrupt()):
            def copy_then_stop(*args, **options):
                real(*args, **options)
                raise error

            with self.subTest(repr(error)), mock.patch.object(backups, "rsync", copy_then_stop):
                with self.assertRaises(type(error)):
                    backups.restore(data, target, None, None)
                self.assertFalse(target.exists())
                self.assertTrue((partial / "things/a.txt").exists())
            with self.assertRaisesRegex(backups.Problem, "restored.partial already exists"):
                backups.restore(data, target, None, None)
            shutil.rmtree(partial)

        self.quietly(backups.restore, data, target, None, None)
        self.assertEqual((target / "things/a.txt").read_text(), "one")
        self.assertFalse(partial.exists())

    def test_reminds_about_working_files_only_when_there_is_a_database(self):
        data = self.list()
        self.save(data)
        _, text = self.quietly(backups.restore, data, self.top / "without", None, None)
        self.assertNotIn("-wal", text)
        for day, name in enumerate(("deep/app.db", "app.sqlite", "app.sqlite3"), 1):
            with self.subTest(name):
                self.database(name)
                self.save(data, day=day)
                _, text = self.quietly(backups.restore, data, self.top / f"with-{day}", None, None)
                self.assertEqual(text.splitlines()[1:], [backups.DATABASE_REMINDER])
                (self.source / name).unlink()


class Nights(BackupTest):
    def test_unchanged_files_and_databases_take_no_more_space(self):
        self.database("db.sqlite", wal=True)
        data = self.list()
        self.save(data)
        self.write("new.txt", "new")
        self.save(data, day=1)
        first, second = (night / "things" for night in backups.good_nights(self.place))
        for name in ("a.txt", "db.sqlite"):
            self.assertTrue((first / name).samefile(second / name), name)

    def test_never_shares_files_with_what_a_saved_link_pointed_to(self):
        live = self.write("../live/file.txt", "saved").parent
        self.database("../live/made.sqlite")
        # A copy made by SQLite's backup, so that backing it up again gives the same bytes.
        backups.copy_database(live / "made.sqlite", live / "db.sqlite")
        sub = self.source / "sub"
        sub.symlink_to(live)
        data = self.list()
        self.save(data)
        sub.unlink()
        shutil.copytree(live, sub)
        self.save(data, day=1)

        (live / "file.txt").write_text("edited")
        with contextlib.closing(sqlite3.connect(live / "db.sqlite")) as db, db:
            db.execute("insert into pair values (9, 9)")
        night = backups.good_nights(self.place)[-1] / "things/sub"
        for name in ("file.txt", "db.sqlite"):
            self.assertFalse((night / name).samefile(live / name), name)
        self.assertEqual((night / "file.txt").read_text(), "saved")
        with contextlib.closing(sqlite3.connect(night / "db.sqlite")) as copy:
            self.assertEqual(copy.execute("select count(*) from pair").fetchone(), (1,))

    def test_when_linking_fails_the_new_copy_stays(self):
        data = self.list()
        self.save(data)
        with mock.patch.object(os, "link", side_effect=OSError("no links here")):
            self.save(data, day=1)
        first, second = (night / "things/a.txt" for night in backups.good_nights(self.place))
        self.assertFalse(first.samefile(second))
        self.assertEqual(second.read_text(), "one")

    def test_a_read_error_in_the_last_night_fails_the_night(self):
        data = self.list()
        self.save(data)
        with mock.patch.object(backups.filecmp, "cmp", side_effect=OSError(errno.EIO, "Input/output error")):
            with self.assertRaisesRegex(backups.Problem, "2026-01-20.*a.txt: .*Input/output error"):
                self.save(data, day=1)
        self.assertEqual(self.nights(), ["2026-01-20"])

    def test_a_folder_that_lost_all_its_files_fails_the_night(self):
        empty = self.write("../other/sub/file.txt", "x")
        with_other = self.list(f'[[save]]\nname = "other"\npath = "{self.top}/other"')
        self.save(with_other)
        self.save(self.list(), day=1)  # a night without the folder doesn't hide that it had files
        empty.unlink()
        with self.assertRaisesRegex(backups.Problem, "^other: there are no files to save.*2026-01-20"):
            self.save(with_other, day=2)
        self.assertEqual(self.nights(), ["2026-01-20", "2026-01-21"])

    def test_a_folder_that_never_had_files_is_fine(self):
        (self.source / "a.txt").unlink()
        (self.source / "sub").mkdir()
        data = self.list()
        for day in (0, 1):
            self.save(data, day=day)
        self.assertEqual(self.nights(), ["2026-01-20", "2026-01-21"])

    def test_a_failed_replacement_leaves_nothing_behind(self):
        data = self.list()
        self.save(data)
        with mock.patch.object(Path, "replace", side_effect=OSError("can't replace")):
            self.save(data, day=1)
        nights = backups.good_nights(self.place)
        self.assertEqual(set(os.listdir(self.place)), {backups.MARKER, *(night.name for night in nights)})
        self.assertEqual((nights[-1] / "things/a.txt").read_text(), "one")

    def test_a_change_leaves_older_nights_alone(self):
        db = self.database("db.sqlite")
        data = self.list()
        self.save(data)
        self.write("a.txt", "changed")
        db.execute("insert into pair values (9, 9)")
        self.save(data, day=1)
        old = self.restore(data, night="2026-01-20") / "things"
        self.assertEqual((old / "a.txt").read_text(), "one")
        with contextlib.closing(sqlite3.connect(old / "db.sqlite")) as copy:
            self.assertEqual(copy.execute("select count(*) from pair").fetchone(), (1,))

    def test_a_change_that_keeps_size_and_time_is_saved(self):
        file = self.write("a.txt", "old")
        times = file.stat().st_atime_ns, file.stat().st_mtime_ns
        data = self.list(keep=1)
        self.save(data)
        file.write_text("new")
        os.utime(file, ns=times)
        self.save(data, day=1)
        self.assertEqual((self.restore(data) / "things/a.txt").read_text(), "new")

    def test_a_folder_with_other_files_is_refused_and_untouched(self):
        for name in ("unfinished", "2020-01-01_000000"):
            self.write(f"../saved/{name}/mine", "x")
        data = self.list(keep=1)
        with self.assertRaisesRegex(backups.Problem, "already holds other files"):
            self.save(data)
        self.assertEqual(sorted(os.listdir(self.place)), ["2020-01-01_000000", "unfinished"])
        self.assertTrue((self.place / "unfinished/mine").exists())
        self.assertEqual(self.nights(), [])

    def test_keeps_the_last_nights_and_one_per_date(self):
        data = self.list(keep=3)
        for day in (0, 1, 2, 3, 3.1):
            self.save(data, day=day)
        self.assertEqual(self.nights(), ["2026-01-21", "2026-01-22", "2026-01-23"])
        self.assertEqual(backups.good_nights(self.place)[-1].name, "2026-01-23_052400")

    def test_only_the_owner_can_read_even_if_the_folder_was_open_before(self):
        self.place.mkdir()
        self.place.chmod(0o755)
        self.save(self.list())
        for folder in (self.place, *backups.good_nights(self.place)):
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)

    def test_a_failed_night_keeps_the_good_ones_and_is_not_restored(self):
        gone = self.write("../other/file.txt", "other")
        data = self.list(f'[[save]]\nname = "gone"\npath = "{gone}"', keep=1)
        self.save(data)
        gone.unlink()
        self.write("a.txt", "newer")
        with self.assertRaisesRegex(backups.Problem, "gone: .* does not exist"):
            self.save(data, day=1)
        self.assertEqual(self.nights(), ["2026-01-20"])
        self.assertEqual((self.restore(data) / "things/a.txt").read_text(), "one")

    def test_what_the_list_names_must_not_vanish_during_the_copy(self):
        real = backups.rsync
        cases = (("/a.txt", "", "a.txt"), ("", 'only = ["sub"]', "sub"), ("", 'only = ["a.txt"]', "a.txt"), ("", "", "."))
        for number, (listed, only, vanishes) in enumerate(cases):
            with self.subTest(listed=listed, only=only):
                self.source, self.place = self.top / f"source-{number}", self.top / f"saved-{number}"
                self.write("a.txt", "one")
                self.write("sub/b.txt", "two")
                data = self.list(only, keep=1)
                data["save"][0]["path"] = Path(f"{self.source}{listed}")
                self.save(data)

                def vanish_then_copy(*args, **options):
                    (self.source / vanishes).rename(self.top / f"moved-{number}")
                    real(*args, **options)

                with mock.patch.object(backups, "rsync", vanish_then_copy):
                    with self.assertRaises(backups.Problem):
                        self.save(data, day=1)
                self.assertEqual(self.nights(), ["2026-01-20"])

    def test_a_file_inside_a_folder_may_vanish_during_the_copy(self):
        self.write("gone.txt", "x")
        real = backups.rsync

        def vanish_then_copy(*args, **options):
            (self.source / "gone.txt").unlink()
            real(*args, **options)

        data = self.list()
        with mock.patch.object(backups, "rsync", vanish_then_copy):
            self.save(data)
        self.assertEqual(os.listdir(self.restore(data) / "things"), ["a.txt"])

    def test_an_unreadable_file_fails_the_night(self):
        data = self.list(keep=1)
        self.save(data)
        self.write("secret", "x").chmod(0)
        with self.assertRaisesRegex(backups.Problem, "secret"):
            self.save(data, day=1)
        self.assertEqual(self.nights(), ["2026-01-20"])

    def test_a_night_killed_halfway(self):
        data = self.list(keep=1)
        self.save(data)
        with mock.patch.object(backups, "copy_item", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.save(data, day=1)
        self.assertEqual(self.nights(), ["2026-01-20"])
        wrong, text = self.quietly(backups.status, data, self.top / "none.json", NOW)
        self.assertTrue(wrong)
        self.assertIn("stopped before it finished", text)
        self.save(data, day=1)
        self.assertEqual(self.nights(), ["2026-01-21"])

    def test_two_runs_at_once(self):
        data = self.list()
        self.save(data)
        with backups.only_one_run(self.place):
            with self.assertRaisesRegex(backups.Problem, "another run"):
                self.save(data, day=1)


class Databases(BackupTest):
    def test_written_to_while_copied(self):
        for wal in (False, True):
            with self.subTest(wal=wal):
                name = f"busy-{wal}.sqlite"
                db = self.database(name, rows=50_000, wal=wal)
                data = self.list(f'only = ["{name}"]')
                stop = threading.Event()

                def write():
                    while not stop.is_set():
                        with contextlib.suppress(sqlite3.OperationalError):
                            db.execute("update pair set a = a + 1, b = b + 1")

                writer = threading.Thread(target=write)
                writer.start()
                try:
                    for day in range(3):
                        self.save(data, day=day + 10 * wal)
                finally:
                    stop.set()
                    writer.join()
                for night in backups.good_nights(self.place)[-3:]:
                    self.assertEqual(os.listdir(night / "things"), [name])
                    copy = self.restore(data, night=night.name) / "things" / name
                    with contextlib.closing(sqlite3.connect(copy)) as whole:
                        self.assertEqual(whole.execute("pragma integrity_check").fetchall(), [("ok",)])
                        rows = whole.execute("select count(*), sum(a - b), max(a) - min(a) from pair").fetchone()
                        self.assertEqual(rows, (50_000, 0, 49_999))

    def test_created_while_copying(self):
        real = backups.rsync
        for file in ("app.db", "app.db-wal"):
            self.write(file, "")

        def create_then_copy(*args, **options):
            db = sqlite3.connect(self.source / "app.db", isolation_level=None)
            self.addCleanup(db.close)
            db.execute("pragma journal_mode=wal")
            db.execute("create table note (text)")
            db.execute("insert into note values ('kept')")
            real(*args, **options)

        data = self.list()
        with mock.patch.object(backups, "rsync", create_then_copy):
            self.save(data)
        saved = self.restore(data) / "things"
        self.assertEqual(sorted(os.listdir(saved)), ["a.txt", "app.db"])
        with contextlib.closing(sqlite3.connect(saved / "app.db")) as copy:
            self.assertEqual(copy.execute("select text from note").fetchall(), [("kept",)])

    def test_a_damaged_one_fails_the_night(self):
        self.database("db.sqlite", rows=5_000).close()
        data = self.list()
        self.save(data)
        with open(self.source / "db.sqlite", "r+b") as file:
            file.seek(5 * 4096)
            file.write(b"\xff" * 4096)
        with self.assertRaisesRegex(backups.Problem, "db.sqlite: the database is damaged"):
            self.save(data, day=1)
        self.assertEqual(self.nights(), ["2026-01-20"])

    def test_locked_does_not_hang_and_the_rest_is_still_copied(self):
        self.database("db.sqlite").execute("begin exclusive")
        data = self.list()
        started = time.monotonic()
        with mock.patch.object(backups, "LOCK_WAIT", 0.2):
            with self.assertRaisesRegex(backups.Problem, "db.sqlite: stayed locked"):
                self.save(data)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(self.nights(), [])
        self.assertTrue((self.place / "unfinished/things/a.txt").exists())


class TheList(BackupTest):
    def test_what_is_left_out_stays_out(self):
        for name in ("secrets/key", "deep/secrets/key", "deep/x.tmp", "deep/keep", "top/token", "other/token"):
            self.write(name, "x")
        self.database("cache.sqlite", wal=True)
        self.database("deep/kept.sqlite", wal=True)
        data = self.list('leave_out = ["secrets/", "*.tmp", "/top/token", "cache.sqlite"]')
        self.assertEqual(
            self.saved_names(data), {"a.txt", "deep", "deep/keep", "deep/kept.sqlite", "top", "other", "other/token"}
        )

    def test_files_that_only_look_like_working_files_are_saved(self):
        names = {"-wal", "-shm", "-journal", ".-wal", "..-wal", "notes-journal"}
        for name in names:
            self.write(name, "x")
        self.assertEqual(self.saved_names(self.list()), names | {"a.txt"})

    def test_only_takes_nothing_else(self):
        for name in ("settings.json", "sub/yes", "sub/no.tmp", "deep/in/yes", "deep/no", "deep/in.txt"):
            self.write(name, "x")
        self.database("state.sqlite", wal=True)
        data = self.list('only = ["state.sqlite", "sub", "deep/in"]\nleave_out = ["*.tmp"]')
        self.assertEqual(self.saved_names(data), {"state.sqlite", "sub", "sub/yes", "deep", "deep/in", "deep/in/yes"})

    def test_a_link_in_the_list_does_not_bring_in_what_it_points_to(self):
        self.write("../private/secret", "x")
        notes, folder = self.top / "notes", self.top / "folder"
        notes.symlink_to("private/secret")
        folder.symlink_to("private")
        for path in (notes, folder, folder / "secret"):
            with self.subTest(path):
                data = self.list(f'[[save]]\nname = "linked"\npath = "{path}"')
                with self.assertRaisesRegex(backups.Problem, "linked: .* is a link"):
                    self.save(data)
                self.assertEqual(self.nights(), [])
                self.assertEqual(list(self.place.rglob("secret")), [])

    def test_a_saved_folder_that_became_a_link_can_still_be_restored(self):
        data = self.list()
        self.save(data)
        self.source.rename(self.top / "moved")
        self.source.symlink_to("moved")
        self.assertEqual((self.restore(self.list()) / "things/a.txt").read_text(), "one")

    def test_paths_with_dots_are_refused(self):
        # Through the link, shortcut/../notes is other/notes. Tidying the text would give the notes beside it.
        self.write("../notes", "beside the link")
        self.write("../other/notes", "through the link")
        (self.top / "other/sub").mkdir()
        (self.top / "shortcut").symlink_to("other/sub")
        dotted = f"{self.top}/shortcut/../notes"
        for extra, places in (
            (f'[[save]]\nname = "notes"\npath = "{dotted}"', ""),
            ("", f'[[place]]\nfolder = "{dotted}"'),
            ("", f'[[place]]\nfolder = "{self.top}/other/saved"\ndrive = "{self.top}/shortcut/.."'),
        ):
            with self.subTest(extra + places), self.assertRaisesRegex(backups.Problem, "can't contain"):
                self.list(extra, places)

    def test_mistakes_are_refused(self):
        for line in ('leave-out = ["x"]', 'leave_out = "x"', "only = []", 'only = ["../x"]', 'only = ["."]'):
            with self.subTest(line), self.assertRaises(backups.Problem):
                self.list(line)
        with self.assertRaises(backups.Problem):
            self.list(keep=0)
        self.place = self.source / "saved"
        with self.assertRaisesRegex(backups.Problem, "backups themselves"):
            self.list()

    def test_the_example_is_a_working_list(self):
        backups.read_list(PROGRAM.with_name("list.example.toml"))


class SecondDrive(BackupTest):
    def setUp(self):
        super().setUp()
        self.drive = self.top / "drive"
        self.drive.mkdir()
        self.data = self.list(places=f'[[place]]\nfolder = "{self.drive}/saved"\ndrive = "{self.drive}"')
        self.record = self.top / "last-run.json"

    def test_missing_writes_nothing_and_the_main_copy_still_happens(self):
        failed, text = self.quietly(backups.run, self.data, self.record)
        self.assertTrue(failed)
        self.assertIn("not mounted", text)
        self.assertEqual(list(self.drive.iterdir()), [])
        self.assertEqual(len(self.nights()), 1)
        wrong, text = self.quietly(backups.status, self.data, self.record, datetime.now())
        self.assertTrue(wrong)
        self.assertIn(f"{self.place}: good", text)
        self.assertIn(f"{self.drive}/saved: PROBLEM", text)

    def test_a_bug_in_one_place_does_not_stop_the_other(self):
        real = backups.save_night

        def broken_in_the_first(place, *rest):
            if place["folder"] == self.place:
                raise ValueError("a bug")
            real(place, *rest)

        with mock.patch.object(os.path, "ismount", lambda path: path == self.drive):
            with mock.patch.object(backups, "save_night", broken_in_the_first):
                failed, _ = self.quietly(backups.run, self.data, self.record)
        self.assertTrue(failed)
        self.assertEqual(len(backups.good_nights(self.drive / "saved")), 1)
        self.assertIn("a bug", self.record.read_text())

    def test_mounted_gets_its_own_copy_and_status_is_good_until_late(self):
        with mock.patch.object(os.path, "ismount", lambda path: path == self.drive):
            failed, _ = self.quietly(backups.run, self.data, self.record)
            self.assertFalse(failed)
            self.assertEqual(len(backups.good_nights(self.drive / "saved")), 1)
            now = datetime.now()
            self.assertFalse(self.quietly(backups.status, self.data, self.record, now)[0])
            wrong, text = self.quietly(backups.status, self.data, self.record, now + timedelta(days=2))
            self.assertTrue(wrong)
            self.assertIn("late", text)


class Install(BackupTest):
    """A stand-in for systemctl writes down how it was called. The real one is never used."""

    def setUp(self):
        super().setUp()
        self.calls = self.top / "calls"
        stand_in = self.top / "bin/systemctl"
        stand_in.parent.mkdir()
        stand_in.write_text(f'#!/bin/sh\necho "$@" >> "{self.calls}"\n')
        stand_in.chmod(0o755)
        self.save(self.list())
        self.env = {"HOME": str(self.top), "PATH": f"{stand_in.parent}:{os.environ['PATH']}"}
        self.units = self.top / ".config/systemd/user"
        self.units.mkdir(parents=True)

    def command(self, name):
        command = [sys.executable, PROGRAM, "--list", self.top / "list.toml", name]
        return subprocess.run(command, env=self.env, capture_output=True, text=True)

    def test_install_twice_and_undo(self):
        for _ in range(2):
            self.assertEqual(self.command("install").returncode, 0)
        self.assertEqual(sorted(os.listdir(self.units)), ["backups.service", "backups.timer"])
        self.assertIn("enable --now backups.timer", self.calls.read_text())
        self.assertEqual(self.command("uninstall").returncode, 0)
        self.assertEqual(os.listdir(self.units), [])
        self.assertIn("disable --now backups.timer", self.calls.read_text())
        self.assertEqual(self.nights(), ["2026-01-20"])

    def test_units_made_by_someone_else_are_left_alone(self):
        for unit in ("backups.service", "backups.timer"):
            theirs = self.units / unit
            theirs.write_text("[Unit]\nDescription=Someone else's\n")
            for name in ("install", "uninstall"):
                with self.subTest(unit=unit, command=name):
                    result = self.command(name)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("not made by this program", result.stderr)
                    self.assertEqual(os.listdir(self.units), [unit])
                    self.assertIn("Someone else's", theirs.read_text())
                    self.assertFalse(self.calls.exists())
            theirs.unlink()


if __name__ == "__main__":
    unittest.main()

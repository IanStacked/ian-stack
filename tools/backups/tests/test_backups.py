import contextlib
import io
import os
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backups  # noqa: E402

PROGRAM = Path(backups.__file__)
NOW = datetime(2026, 1, 20, 3)
MAC_RSYNC = "openrsync" in subprocess.run(["rsync", "--version"], capture_output=True, text=True).stdout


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
        self.assertEqual(int(copy.stat().st_mtime), int(original.stat().st_mtime))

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

    def test_a_drive_without_hard_links_still_gets_full_copies(self):
        self.database("db.sqlite")
        data = self.list()
        self.save(data)
        real = backups.rsync

        def rsync_without_links(*args, **options):
            self.assertFalse([arg for arg in args if str(arg).startswith("--link-dest")])
            real(*args, **options)

        with mock.patch.object(os, "link", side_effect=OSError("no links here")):
            with mock.patch.object(backups, "rsync", rsync_without_links):
                self.save(data, day=1)
        first, second = (night / "things" for night in backups.good_nights(self.place))
        self.assertEqual(sorted(os.listdir(second)), ["a.txt", "db.sqlite"])
        self.assertFalse((first / "a.txt").samefile(second / "a.txt"))

    def test_read_only_folders_can_be_saved_and_deleted(self):
        self.database("locked/db.sqlite").close()
        (self.source / "locked").chmod(0o555)
        self.addCleanup((self.source / "locked").chmod, 0o755)
        data = self.list(keep=1)
        for day in range(2):
            stopped = self.place / "unfinished/things/locked"
            if day:  # as if the last run was killed right after rsync
                stopped.mkdir(parents=True)
                (stopped / "file").touch()
                stopped.chmod(0o555)
            self.save(data, day=day)
        self.assertEqual(self.nights(), ["2026-01-21"])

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

    def test_something_optional_is_skipped_only_until_it_has_been_saved(self):
        other, record = self.top / "other", self.top / "last-run.json"
        data = self.list(f'[[save]]\nname = "other"\npath = "{other}"\noptional = true')
        failed, text = self.quietly(backups.run, data, record)
        self.assertFalse(failed)
        self.assertIn(f"other: skipped, because {other} isn't there", text)
        wrong, text = self.quietly(backups.status, data, record, datetime.now())
        self.assertFalse(wrong)
        self.assertIn("other: skipped", text)
        self.assertEqual(os.listdir(self.restore(data)), ["things"])

        self.write("../other/file.txt", "x")
        self.save(data, day=400)
        shutil.rmtree(other)
        with self.assertRaisesRegex(backups.Problem, "^other: .* does not exist"):
            self.save(data, day=401)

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
    @unittest.skipIf(MAC_RSYNC, "the rsync built into macOS fails when a file keeps changing, as the README says")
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
        for name in ("secrets/key", "deep/secrets/key", "deep/x.tmp", "deep/keep", "top/token", "other/token", "other/top/token", "logs/a/x.log"):
            self.write(name, "x")
        self.database("cache.sqlite", wal=True)
        self.database("deep/kept.sqlite", wal=True)
        data = self.list('leave_out = ["secrets/", "*.tmp", "/top/token", "cache.sqlite", "logs/*.log"]')
        self.assertEqual(
            self.saved_names(data),
            {"a.txt", "deep", "deep/keep", "deep/kept.sqlite", "top", "logs", "logs/a"}
            | {"other", "other/token", "other/top", "other/top/token"},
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

    def test_a_named_part_that_is_also_left_out_fails_the_night(self):
        self.write("sub/x", "x")
        with self.assertRaisesRegex(backups.Problem, "leave_out matches it"):
            self.save(self.list('only = ["a.txt", "sub"]\nleave_out = ["sub"]'))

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
        for line in ('leave-out = ["x"]', 'leave_out = "x"', "only = []", 'only = ["../x"]', 'only = ["."]', 'optional = "yes"'):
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


class Send(BackupTest):
    """The real sftp and its server, joined without a network. `line` says if it is on, off, or breaks after the file is sent."""

    def setUp(self):
        super().setUp()
        self.there = self.top / 'the "other" computer'
        self.there.mkdir()
        self.line = self.top / "line"
        self.line.write_text("on")
        servers = ("/usr/lib/openssh/sftp-server", "/usr/libexec/sftp-server", "/usr/lib/ssh/sftp-server")
        server = next(path for path in servers if os.path.exists(path))
        stand_in = self.top / "bin/sftp"
        stand_in.parent.mkdir()
        stand_in.write_text(f"""#!/bin/sh
            case $(cat "{self.line}") in
                on) exec {shutil.which("sftp")} -b - -D {server} ;;
                breaks) cat > "{self.top}/batch"
                    sed "/^rename/,\\$d" "{self.top}/batch" | {shutil.which("sftp")} -b - -D {server}
                    ! grep -q ^rename "{self.top}/batch" || {{ echo "Connection closed" >&2; exit 255; }} ;;
                off) echo "ssh: connect to host pc port 22: Connection timed out" >&2; exit 255 ;;
            esac
        """)
        stand_in.chmod(0o755)
        patch = mock.patch.dict(os.environ, {"PATH": f"{stand_in.parent}:{os.environ['PATH']}"})
        patch.start()
        self.addCleanup(patch.stop)

    def list(self, places="", keep=14):
        return super().list(f"[[send]]\nto = \"me@pc\"\nfolder = '{self.there}'", places, keep)

    def command(self, name, now=NOW):
        clock = mock.Mock(wraps=datetime, now=lambda: now)
        with mock.patch.object(sys, "argv", [str(PROGRAM), "--list", str(self.top / "list.toml"), name]):
            with mock.patch.object(backups, "datetime", clock):
                return self.quietly(backups.main)

    def sent(self):
        return sorted(path.name for path in self.there.iterdir())

    def about_the_other(self, now=NOW):
        """What status says about the other computer."""
        wrong, text = self.command("status", now)
        return text.partition("me@pc:")[2]

    def test_what_arrives_is_enough_to_get_everything_back(self):
        self.write("deep/é b.txt", "two").chmod(0o640)
        self.database("db.sqlite", rows=9, wal=True)
        self.save(self.list())
        self.assertFalse(self.command("send")[0])
        self.assertEqual(self.sent(), ["2026-01-20_030000.tar.gz"])
        self.assertFalse((self.there / self.sent()[0]).stat().st_mode & 0o077)
        shutil.copytree(self.place / "2026-01-20_030000", self.top / "saved-that-night")
        shutil.rmtree(self.place)
        shutil.rmtree(self.source)

        subprocess.run(["tar", "-xpzf", self.there / self.sent()[0], "-C", self.top], check=True)

        def contents(folder):
            """The Mac's tar writes é as e and an accent, which is the same name to a Mac."""
            paths = {unicodedata.normalize("NFC", str(path.relative_to(folder))): path for path in folder.rglob("*")}
            return {name: path.read_bytes() if path.is_file() else None for name, path in paths.items()}

        self.assertEqual(contents(self.top / "2026-01-20_030000"), contents(self.top / "saved-that-night"))
        self.assertEqual((self.top / "2026-01-20_030000/things/deep/é b.txt").stat().st_mode & 0o777, 0o640)

    def test_keeps_as_many_nights_there_and_touches_nothing_else(self):
        (self.there / "holiday.jpg").touch()
        data = self.list(keep=2)
        for day in (0, 1, 2, 2.1):
            self.save(data, day=day)
            self.assertFalse(self.command("send")[0])
        self.assertEqual(self.sent(), ["2026-01-21_030000.tar.gz", "2026-01-22_052400.tar.gz", "holiday.jpg"])
        self.assertNotIn("sending.tar.gz", os.listdir(self.place))

    def test_off_is_normal_until_it_has_been_off_for_days(self):
        data = self.list()
        self.save(data)
        self.command("send")
        self.save(data, day=1)
        self.line.write_text("off")
        failed, text = self.command("send", NOW + timedelta(days=1))
        self.assertTrue(failed)
        self.assertIn("Connection timed out", text)
        says = self.about_the_other(NOW + timedelta(days=2))
        for part in (": good", "last night there: 2026-01-20 03:00", "at 2026-01-21 03:00, didn't work", "Connection timed out"):
            self.assertIn(part, says)
        for day in range(2, 5):  # the nights here go on, so only the other computer is late
            self.save(data, day=day)
        late = NOW + timedelta(days=4)
        self.assertTrue(self.command("status", late)[0])
        self.assertIn("late: ", self.about_the_other(late))

        self.line.write_text("on")
        self.command("send", late)
        self.assertEqual(self.sent(), ["2026-01-20_030000.tar.gz", "2026-01-24_030000.tar.gz"])
        self.assertFalse(self.command("status", late)[0])

    def test_a_night_cut_off_on_the_way_never_looks_whole(self):
        self.save(self.list())
        self.line.write_text("breaks")
        self.assertTrue(self.command("send")[0])
        self.assertEqual(self.sent(), ["sending.tar.gz"])
        self.assertIn("PROBLEM\n  no night is there", self.about_the_other())
        self.line.write_text("on")
        self.assertFalse(self.command("send")[0])
        self.assertEqual(self.sent(), ["2026-01-20_030000.tar.gz"])

    def test_status_knows_a_night_is_gone_there_even_if_sending_it_again_fails(self):
        self.save(self.list())
        self.command("send")
        (self.there / self.sent()[0]).unlink()
        self.line.write_text("breaks")
        self.assertTrue(self.command("send")[0])
        self.assertIn("PROBLEM\n  no night is there", self.about_the_other())

    def test_sent_again_if_it_is_gone_there_but_not_when_a_newer_one_is(self):
        second = self.top / "second"
        data = self.list(places=f'[[place]]\nfolder = "{second}"')
        self.save(data)
        self.save(data, day=0.1, place=1)
        self.command("send")
        (self.there / self.sent()[0]).unlink()
        self.assertFalse(self.command("send")[0])
        self.assertEqual(self.sent(), ["2026-01-20_052400.tar.gz"])
        shutil.rmtree(second)
        self.assertFalse(self.command("send")[0])
        self.assertEqual(self.sent(), ["2026-01-20_052400.tar.gz"])


class Install(BackupTest):
    """Stand-ins for systemctl and launchctl write down how they were called. The real ones are never used."""

    def setUp(self):
        super().setUp()
        self.calls = self.top / "calls"
        self.calls.touch()
        stand_ins = self.top / "bin"
        stand_ins.mkdir()
        # Like launchd, the job stays loaded for a moment after bootout, and can't be loaded twice.
        self.loaded = self.top / "loaded"
        self.loaded.mkdir()
        launchd = f"""
            job="{self.loaded}/$(basename "${{3:-$2}}" .plist)"
            case $1 in
                print) [ -e "$job" ] || exit 113
                    if [ -e "$job.ending" ]; then rm "$job" "$job.ending"; fi ;;
                bootstrap) [ ! -e "$job" ] || exit 5; touch "$job" ;;
                bootout) touch "$job.ending" ;;
            esac
        """
        for name, does in (("systemctl", ""), ("launchctl", launchd)):
            (stand_ins / name).write_text(f'#!/bin/sh\necho {name} "$@" >> "{self.calls}"\n{does}\n')
            (stand_ins / name).chmod(0o755)
        self.save(self.list())
        env = {"HOME": str(self.top), "PATH": f"{stand_ins}:{os.environ['PATH']}"}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)

    def command(self, name, system):
        arguments = [str(PROGRAM), "--list", str(self.top / "list.toml"), name]
        with mock.patch.object(sys, "argv", arguments), mock.patch.object(sys, "platform", system):
            return self.quietly(backups.main)

    def called(self):
        calls = self.calls.read_text().splitlines()
        self.calls.write_text("")
        return calls

    def test_install_twice_and_undo_on_linux(self):
        units = self.top / ".config/systemd/user"
        for _ in range(2):
            self.assertEqual(self.command("install", "linux"), (None, mock.ANY))
            self.assertEqual(self.called()[-1], "systemctl --user enable --now backups.timer backups-send.timer")
        self.assertEqual(sorted(os.listdir(units)), ["backups-send.service", "backups-send.timer", "backups.service", "backups.timer"])
        self.assertEqual(self.command("uninstall", "linux"), (None, mock.ANY))
        self.assertEqual(os.listdir(units), [])
        self.assertEqual(self.called()[0], "systemctl --user disable --now backups.timer backups-send.timer")
        self.assertEqual(self.nights(), ["2026-01-20"])

    def test_install_twice_and_undo_on_a_mac(self):
        plist = self.top / "Library/LaunchAgents/com.ianstacked.backups.plist"
        send = plist.with_name("com.ianstacked.backups-send.plist")
        domain = f"gui/{os.getuid()}"
        for _ in range(2):
            self.assertEqual(self.command("install", "darwin"), (None, mock.ANY))
            self.assertEqual(self.called()[-2:], [f"launchctl bootstrap {domain} {file}" for file in (plist, send)])
        self.assertEqual(plistlib.loads(send.read_bytes())["ProgramArguments"][-1], "send")
        job = plistlib.loads(plist.read_bytes())
        self.assertEqual(job["StartCalendarInterval"], {"Hour": 3, "Minute": 0})
        self.assertEqual(
            job["ProgramArguments"], [sys.executable, str(PROGRAM), "--list", str(self.top / "list.toml"), "run"]
        )
        self.assertEqual(job["EnvironmentVariables"]["PATH"], os.environ["PATH"])
        self.assertEqual(self.command("uninstall", "darwin"), (None, mock.ANY))
        self.assertFalse(plist.exists() or send.exists())
        self.assertIn(f"launchctl bootout {domain}/com.ianstacked.backups", self.called())
        self.assertEqual(os.listdir(self.loaded), [])
        self.assertEqual(self.nights(), ["2026-01-20"])

    def test_nothing_saved_is_no_problem_until_the_first_night_is_missed(self):
        shutil.rmtree(self.place)
        record = self.top / "list.last-run.json"

        def waited(hours):
            then = time.time() - hours * 3600
            os.utime(record, (then, then))

        def status():
            wrong, text = self.command("status", "linux")
            self.assertEqual("first backup runs at 03:00" in text, not wrong)
            return "PROBLEM" if wrong else "good"

        self.assertEqual(status(), "PROBLEM")  # not installed, so no night is coming
        self.command("install", "linux")
        self.assertEqual(status(), "good")
        waited(25)
        self.assertEqual(status(), "good")
        waited(27)
        self.assertEqual(status(), "PROBLEM")
        self.command("install", "linux")
        self.assertEqual(status(), "PROBLEM")  # installing again doesn't start the wait again
        self.command("uninstall", "linux")
        self.assertEqual(status(), "PROBLEM")
        self.command("install", "linux")
        self.assertEqual(status(), "good")

        shutil.move(self.source, self.top / "gone")
        self.assertTrue(self.command("run", "linux")[0])
        self.assertEqual(status(), "PROBLEM")  # a failed run doesn't wait for the night

    def test_a_mac_job_that_does_not_unload_is_reported(self):
        self.command("install", "darwin")
        never_ends = self.top / "bin/launchctl"
        never_ends.write_text("#!/bin/sh\nexit 0\n")
        with mock.patch.object(backups, "UNLOAD_WAIT", 0.3):
            result, text = self.command("uninstall", "darwin")
        self.assertEqual(result, 1)
        self.assertIn("did not unload", text)
        self.assertTrue((self.top / "Library/LaunchAgents/com.ianstacked.backups.plist").exists())

    def test_files_made_by_someone_else_are_left_alone(self):
        for system, file in (
            ("linux", ".config/systemd/user/backups.service"),
            ("linux", ".config/systemd/user/backups.timer"),
            ("darwin", "Library/LaunchAgents/com.ianstacked.backups.plist"),
        ):
            theirs = self.top / file
            theirs.parent.mkdir(parents=True, exist_ok=True)
            theirs.write_text("Someone else's")
            for name in ("install", "uninstall"):
                with self.subTest(file=file, command=name):
                    result, text = self.command(name, system)
                    self.assertEqual(result, 1)
                    self.assertIn("not made by this program", text)
                    self.assertEqual(os.listdir(theirs.parent), [theirs.name])
                    self.assertEqual(theirs.read_text(), "Someone else's")
                    self.assertEqual(self.called(), [])
            theirs.unlink()


if __name__ == "__main__":
    unittest.main()

import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings

from desktop import auto_backup, config_store, recovery
from desktop.backup_history import BackupError


def make_db(path: Path, value: str):
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE t (v TEXT)")
        db.execute("INSERT INTO t VALUES (?)", [value])
        db.commit()


def value_of(path: Path) -> str:
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT v FROM t").fetchone()[0]


class DatabaseCopyTest(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "backups").mkdir()
        self.db = self.dir / "fixitlab.sqlite3"
        override = override_settings(DATA_DIR=self.dir)
        override.enable()
        self.addCleanup(override.disable)
        patcher = mock.patch.object(recovery, "database", return_value=self.db)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_restore_waits_for_the_next_start_and_keeps_the_replaced_file(self):
        make_db(self.db, "now")
        make_db(self.dir / "backups" / "before-1.0.0.sqlite3", "earlier")
        recovery.request_restore("before-1.0.0.sqlite3")
        self.assertEqual(value_of(self.db), "now")
        self.assertEqual(recovery.apply_pending(), "before-1.0.0.sqlite3")
        self.assertEqual(value_of(self.db), "earlier")
        replaced = list((self.dir / "backups").glob("replaced-*.sqlite3"))
        self.assertEqual([value_of(p) for p in replaced], ["now"])
        self.assertIsNone(recovery.pending())

    def test_a_damaged_or_unknown_copy_is_refused(self):
        make_db(self.db, "now")
        (self.dir / "backups" / "before-bad.sqlite3").write_bytes(b"not a database" * 100)
        for name in ("before-bad.sqlite3", "before-missing.sqlite3", "../fixitlab.sqlite3"):
            with self.assertRaises(BackupError):
                recovery.request_restore(name)
        self.assertEqual(value_of(self.db), "now")

    def test_damage_is_reported_and_starting_fresh_keeps_the_file(self):
        self.db.write_bytes(b"not a database" * 100)
        with self.assertRaises(sqlite3.DatabaseError):
            recovery.check_database()
        recovery.check_database("ignore")
        self.assertEqual(recovery.describe_failure(RuntimeError("x"))["reason"], "damaged")
        recovery.apply_choice("reset")
        self.assertFalse(self.db.exists())
        self.assertEqual(len(list((self.dir / "backups").glob("replaced-*.sqlite3"))), 1)


class AutoBackupTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        override = override_settings(DATA_DIR=self.dir)
        override.enable()
        self.addCleanup(override.disable)

    def _data(self, user=None, version=None):
        return {"scenarios": [{"slug": "a"}]}

    def test_weekly_and_only_its_own_oldest_files_are_removed(self):
        config_store.save({"backup_keep": 2})
        folder = auto_backup.default_folder()
        folder.mkdir(parents=True)
        for name in ("fixitlab-auto-20200101-000000.json", "fixitlab-auto-20200201-000000.json", "mine.json"):
            (folder / name).write_text("{}")
        with mock.patch.object(auto_backup.backup, "export_backup", self._data):
            written = auto_backup.run_if_due()
            self.assertIsNone(auto_backup.run_if_due())
        self.assertEqual(json.loads(written.read_text()), self._data())
        self.assertEqual(sorted(os.listdir(folder)),
                         sorted(["mine.json", "fixitlab-auto-20200201-000000.json", written.name]))

    def test_an_empty_install_writes_nothing_and_bad_input_is_refused(self):
        with mock.patch.object(auto_backup.backup, "export_backup", lambda *a: {"scenarios": []}):
            self.assertIsNone(auto_backup.run_if_due())
        self.assertEqual(auto_backup.list_files(), [])
        for bad in ("relative/dir", str(self.dir / "missing")):
            with self.assertRaises(BackupError):
                auto_backup.set_folder(bad)
        with self.assertRaises(BackupError):
            auto_backup.read("../config.json")

"""Tests for dbutil.backup_check using temporary SQLite files."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

from dbutil.backup_check import (
    create_backup,
    main,
    pre_backup_checklist,
    verify_backup,
)


class TestBackupCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.db_path = os.path.join(self.dir, "source.db")
        conn = sqlite3.connect(self.db_path)
        conn.executescript(
            """
            CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
            INSERT INTO items (name) VALUES ('one'), ('two'), ('three');
            CREATE TABLE other (id INTEGER PRIMARY KEY);
            """
        )
        conn.commit()
        conn.close()

    def tearDown(self):
        self.tmp.cleanup()

    # -- checklist ---------------------------------------------------------
    def test_checklist_healthy(self):
        items = pre_backup_checklist(self.db_path)
        self.assertTrue(all(item.ok for item in items), [i for i in items if not i.ok])
        names = [item.name for item in items]
        self.assertIn("source file exists", names)
        self.assertIn("source has a SQLite header", names)
        self.assertIn("integrity_check passes", names)

    def test_checklist_missing_file(self):
        items = pre_backup_checklist(os.path.join(self.dir, "missing.db"))
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0].ok)
        self.assertTrue(items[0].fatal)

    def test_checklist_non_sqlite_file(self):
        path = os.path.join(self.dir, "not-a-db.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("hello")
        items = {item.name: item for item in pre_backup_checklist(path)}
        self.assertFalse(items["source has a SQLite header"].ok)

    def test_checklist_destination_space(self):
        dest = os.path.join(self.dir, "backups")
        items = {item.name: item for item in pre_backup_checklist(self.db_path, dest)}
        self.assertTrue(items["destination has free space"].ok)
        self.assertTrue(os.path.isdir(dest))

    def test_checklist_warns_on_journal(self):
        journal = self.db_path + "-journal"
        with open(journal, "wb") as handle:
            handle.write(b"")
        items = {item.name: item for item in pre_backup_checklist(self.db_path)}
        self.assertFalse(items["no active -wal/-journal files"].ok)
        self.assertFalse(items["no active -wal/-journal files"].fatal)
        os.remove(journal)

    # -- backup ------------------------------------------------------------
    def test_create_backup_verifies(self):
        dest = os.path.join(self.dir, "copy.db")
        report = create_backup(self.db_path, dest)
        self.assertTrue(report.ok, report.render())
        self.assertTrue(report.copied)
        self.assertTrue(report.verified)
        self.assertEqual(report.source_integrity, "ok")
        self.assertEqual(report.destination_integrity, "ok")
        self.assertEqual(report.source_tables, report.destination_tables)
        self.assertEqual(report.source_tables, 2)
        # data really is in the copy
        conn = sqlite3.connect(dest)
        try:
            self.assertEqual(conn.execute("SELECT count(*) FROM items").fetchone()[0], 3)
        finally:
            conn.close()

    def test_create_backup_refuses_existing_destination(self):
        dest = os.path.join(self.dir, "copy.db")
        self.assertTrue(create_backup(self.db_path, dest).verified)
        second = create_backup(self.db_path, dest)
        self.assertFalse(second.ok)
        self.assertFalse(second.copied)
        self.assertTrue(any("already exists" in e for e in second.errors))

    def test_create_backup_missing_source(self):
        report = create_backup(os.path.join(self.dir, "missing.db"), os.path.join(self.dir, "x.db"))
        self.assertFalse(report.ok)
        self.assertFalse(report.copied)
        self.assertTrue(report.errors)

    def test_verify_existing_backup(self):
        dest = os.path.join(self.dir, "copy.db")
        create_backup(self.db_path, dest)
        report = verify_backup(self.db_path, dest)
        self.assertTrue(report.verified, report.render())
        self.assertEqual(report.errors, [])

    def test_verify_missing_backup(self):
        report = verify_backup(self.db_path, os.path.join(self.dir, "nope.db"))
        self.assertFalse(report.verified)
        self.assertTrue(any("backup not found" in e for e in report.errors))

    def test_verify_detects_mismatch(self):
        dest = os.path.join(self.dir, "tampered.db")
        create_backup(self.db_path, dest)
        conn = sqlite3.connect(dest)
        conn.execute("CREATE TABLE extra (id INTEGER)")
        conn.commit()
        conn.close()
        report = verify_backup(self.db_path, dest)
        self.assertFalse(report.verified)
        self.assertNotEqual(report.source_tables, report.destination_tables)

    def test_render_and_json(self):
        import json

        dest = os.path.join(self.dir, "copy.db")
        report = create_backup(self.db_path, dest)
        text = report.render()
        self.assertIn("[PASS]", text)
        self.assertIn("verified:               True", text)
        payload = json.loads(report.to_json())
        self.assertTrue(payload["verified"])
        self.assertEqual(payload["destination_tables"], 2)

    # -- CLI ---------------------------------------------------------------
    def test_cli_check(self):
        out = StringIO()
        with redirect_stdout(out):
            code = main([self.db_path, "--check"])
        self.assertEqual(code, 0)
        self.assertIn("checklist: PASS", out.getvalue())

    def test_cli_check_missing(self):
        out = StringIO()
        with redirect_stdout(out):
            code = main([os.path.join(self.dir, "missing.db"), "--check"])
        self.assertEqual(code, 1)
        self.assertIn("checklist: FAIL", out.getvalue())

    def test_cli_backup_to_directory(self):
        out = StringIO()
        with redirect_stdout(out):
            code = main([self.db_path, os.path.join(self.dir, "backups") + os.sep])
        self.assertEqual(code, 0, out.getvalue())
        files = os.listdir(os.path.join(self.dir, "backups"))
        self.assertEqual(len(files), 1)
        self.assertTrue(files[0].startswith("source-"))
        self.assertIn("verified:               True", out.getvalue())

    def test_cli_backup_json_and_verify_only(self):
        dest = os.path.join(self.dir, "copy.db")
        with redirect_stdout(StringIO()):
            main([self.db_path, dest])
        out = StringIO()
        with redirect_stdout(out):
            code = main([self.db_path, dest, "--verify-only", "--json"])
        self.assertEqual(code, 0)
        self.assertIn('"verified": true', out.getvalue())

    def test_cli_force_overwrites(self):
        dest = os.path.join(self.dir, "copy.db")
        with redirect_stdout(StringIO()):
            main([self.db_path, dest])
        out = StringIO()
        with redirect_stdout(out):
            code = main([self.db_path, dest, "--force"])
        self.assertEqual(code, 0, out.getvalue())


if __name__ == "__main__":
    unittest.main()

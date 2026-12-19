"""Tests for dbutil.conn_check using temporary SQLite files."""

import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

from dbutil.conn_check import check_database, main


class TestConnCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.db_path = os.path.join(self.dir, "demo.db")
        conn = sqlite3.connect(self.db_path)
        conn.executescript(
            """
            CREATE TABLE alpha (id INTEGER PRIMARY KEY, v TEXT);
            CREATE TABLE beta (id INTEGER PRIMARY KEY, alpha_id INTEGER REFERENCES alpha (id));
            INSERT INTO alpha (v) VALUES ('one'), ('two');
            """
        )
        conn.commit()
        conn.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_healthy_database(self):
        report = check_database(self.db_path)
        self.assertTrue(report.ok)
        self.assertTrue(report.passed)
        self.assertTrue(report.exists)
        self.assertTrue(report.header_valid)
        self.assertTrue(report.opened)
        self.assertTrue(report.readable)
        self.assertTrue(report.writable)
        self.assertEqual(report.integrity, "ok")
        self.assertEqual(report.table_count, 2)
        self.assertEqual(report.tables, ["alpha", "beta"])
        self.assertEqual(report.errors, [])

    def test_read_only_mode_skips_write_probe(self):
        report = check_database(self.db_path, read_only=True)
        self.assertTrue(report.ok)
        self.assertFalse(report.writable)
        self.assertTrue(any("write probe skipped" in w for w in report.warnings))

    def test_missing_file(self):
        report = check_database(os.path.join(self.dir, "nope.db"))
        self.assertFalse(report.ok)
        self.assertFalse(report.exists)
        self.assertTrue(any("does not exist" in e for e in report.errors))

    def test_directory_is_rejected(self):
        report = check_database(self.dir)
        self.assertFalse(report.ok)
        self.assertTrue(any("not a regular file" in e for e in report.errors))

    def test_non_sqlite_file(self):
        path = os.path.join(self.dir, "notes.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("this is not a database, just text\n")
        report = check_database(path)
        self.assertFalse(report.ok)
        self.assertFalse(report.header_valid)
        self.assertTrue(any("not a SQLite database" in e for e in report.errors))

    def test_corrupt_database(self):
        path = os.path.join(self.dir, "corrupt.db")
        with open(self.db_path, "rb") as src, open(path, "wb") as dst:
            data = src.read()
            # Keep the valid header, scramble the page content.
            dst.write(data[:100] + b"\xff" * (len(data) - 100))
        report = check_database(path)
        self.assertFalse(report.passed)
        self.assertTrue(report.errors)

    def test_empty_file(self):
        path = os.path.join(self.dir, "empty.db")
        open(path, "wb").close()
        report = check_database(path)
        self.assertFalse(report.ok)
        self.assertTrue(any("not a SQLite database" in e for e in report.errors))

    def test_json_serialization(self):
        report = check_database(self.db_path)
        import json

        payload = json.loads(report.to_json())
        self.assertEqual(payload["table_count"], 2)
        self.assertEqual(payload["integrity"], "ok")

    def test_cli_exit_codes(self):
        buffer = StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(main([self.db_path]), 0)
        self.assertIn("[PASS]", buffer.getvalue())

        buffer = StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(main([os.path.join(self.dir, "missing.db")]), 2)
        self.assertIn("[FAIL]", buffer.getvalue())

    def test_cli_read_only_requires_allow_warnings(self):
        buffer = StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(main([self.db_path, "--read-only"]), 1)
        buffer = StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(main([self.db_path, "--read-only", "--allow-warnings"]), 0)

    def test_cli_json(self):
        buffer = StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(main([self.db_path, "--json"]), 0)
        self.assertIn('"table_count": 2', buffer.getvalue())


if __name__ == "__main__":
    unittest.main()

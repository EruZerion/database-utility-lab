"""Tests for dbutil.csv_to_sql."""

import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from dbutil.csv_to_sql import (
    build_insert_sql,
    convert_csv,
    create_table_sql,
    infer_type,
    load_into_database,
    main,
    quote_identifier,
    sanitize_identifier,
    to_sql_script,
)

CSV_TEXT = """id,name,price,active,note
1,Widget,9.99,1,hello
2,Gadget,12.5,0,
3,"Thing, big",3,1,"a ""quoted"" value"
"""


class TestHelpers(unittest.TestCase):
    def test_infer_integer(self):
        self.assertEqual(infer_type(["1", "2", "-3", ""]), "INTEGER")

    def test_infer_real(self):
        self.assertEqual(infer_type(["1.5", "2", "1e3"]), "REAL")

    def test_infer_text(self):
        self.assertEqual(infer_type(["1", "abc"]), "TEXT")

    def test_infer_empty_column_is_text(self):
        self.assertEqual(infer_type(["", ""]), "TEXT")

    def test_leading_zero_values_stay_text(self):
        # Zip codes / zero-padded IDs must not be silently turned into integers.
        self.assertEqual(infer_type(["007", "010"]), "TEXT")
        self.assertEqual(infer_type(["0", "10"]), "INTEGER")
        self.assertEqual(infer_type(["007a"]), "TEXT")

    def test_quote_identifier(self):
        self.assertEqual(quote_identifier("users"), '"users"')
        self.assertEqual(quote_identifier('we"ird'), '"we""ird"')
        with self.assertRaises(ValueError):
            quote_identifier("")

    def test_sanitize_identifier(self):
        self.assertEqual(sanitize_identifier("Full Name"), "full_name")
        self.assertEqual(sanitize_identifier("123abc"), "c_123abc")
        self.assertEqual(sanitize_identifier("select"), "select_col")
        self.assertEqual(sanitize_identifier("  !!!  "), "column_col")  # fallback is a reserved word
        self.assertEqual(sanitize_identifier(""), "column_col")


class TestConvertCsv(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "people.csv")
        with open(self.path, "w", encoding="utf-8", newline="") as handle:
            handle.write(CSV_TEXT)

    def tearDown(self):
        self.tmp.cleanup()

    def test_types_and_coercion(self):
        result = convert_csv(self.path, table_name="items")
        self.assertEqual(result.table_name, "items")
        self.assertEqual(result.row_count, 3)
        types = {c.name: c.sql_type for c in result.columns}
        self.assertEqual(types["id"], "INTEGER")
        self.assertEqual(types["price"], "REAL")
        self.assertEqual(types["name"], "TEXT")
        self.assertEqual(result.rows[0], [1, "Widget", 9.99, 1, "hello"])
        # empty cell -> NULL
        self.assertIsNone(result.rows[1][4])

    def test_quoted_values_are_parsed(self):
        result = convert_csv(self.path, table_name="items")
        self.assertEqual(result.rows[2][1], "Thing, big")
        self.assertEqual(result.rows[2][4], 'a "quoted" value')

    def test_table_name_defaults_to_file_stem(self):
        result = convert_csv(self.path)
        self.assertEqual(result.table_name, "people")

    def test_duplicate_headers_are_disambiguated(self):
        path = os.path.join(self.tmp.name, "dup.csv")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write("name,name,name\n1,2,3\n")
        result = convert_csv(path)
        self.assertEqual([c.name for c in result.columns], ["name", "name_2", "name_3"])

    def test_reserved_word_header(self):
        path = os.path.join(self.tmp.name, "res.csv")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write("select,from\n1,2\n")
        result = convert_csv(path)
        self.assertEqual([c.name for c in result.columns], ["select_col", "from_col"])

    def test_empty_csv_raises(self):
        path = os.path.join(self.tmp.name, "empty.csv")
        open(path, "w", encoding="utf-8").close()
        with self.assertRaises(ValueError):
            convert_csv(path)

    def test_create_table_sql(self):
        result = convert_csv(self.path, table_name="items")
        sql = create_table_sql(result)
        self.assertIn('CREATE TABLE IF NOT EXISTS "items"', sql)
        self.assertIn('"id" INTEGER', sql)
        self.assertIn('"price" REAL', sql)
        self.assertTrue(sql.rstrip().endswith(");"))

    def test_insert_sql_is_parameterized(self):
        result = convert_csv(self.path, table_name="items")
        sql = build_insert_sql(result, batch_size=2)
        self.assertIn('INSERT INTO "items" ("id", "name", "price", "active", "note") VALUES', sql)
        self.assertIn("(?, ?, ?, ?, ?)", sql)
        self.assertEqual(sql.count("INSERT INTO"), 2)  # 3 rows, batch size 2
        # The executable statement lines hold placeholders only; literal
        # values are shown afterwards in the "-- values:" comment block.
        statements = re.findall(r"INSERT INTO[^;]*;", sql)
        self.assertEqual(len(statements), 2)
        for statement in statements:
            self.assertIn("?", statement)
            self.assertNotIn("'", statement)
        self.assertIn("-- values:", sql)

    def test_insert_sql_escapes_values(self):
        result = convert_csv(self.path, table_name="items")
        sql = build_insert_sql(result)
        self.assertIn("'a \"quoted\" value'", sql)
        self.assertIn("'Thing, big'", sql)

    def test_script_roundtrips_through_sqlite(self):
        result = convert_csv(self.path, table_name="items")
        script = to_sql_script(result)
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(script)
            count = conn.execute('SELECT count(*) FROM "items"').fetchone()[0]
            self.assertEqual(count, 3)
            row = conn.execute('SELECT name, note FROM "items" WHERE id = 3').fetchone()
            self.assertEqual(row, ("Thing, big", 'a "quoted" value'))
        finally:
            conn.close()

    def test_load_into_database(self):
        result = convert_csv(self.path, table_name="items")
        db_path = os.path.join(self.tmp.name, "loaded.db")
        inserted = load_into_database(result, db_path, batch_size=2)
        self.assertEqual(inserted, 3)
        conn = sqlite3.connect(db_path)
        try:
            self.assertEqual(conn.execute('SELECT count(*) FROM "items"').fetchone()[0], 3)
        finally:
            conn.close()

    def test_load_rejects_bad_batch_size(self):
        result = convert_csv(self.path)
        with self.assertRaises(ValueError):
            load_into_database(result, os.path.join(self.tmp.name, "x.db"), batch_size=0)


class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "items.csv")
        with open(self.path, "w", encoding="utf-8", newline="") as handle:
            handle.write(CSV_TEXT)

    def tearDown(self):
        self.tmp.cleanup()

    def test_dry_run(self):
        out = StringIO()
        with redirect_stdout(out):
            code = main([self.path, "--table", "items", "--dry-run"])
        self.assertEqual(code, 0)
        text = out.getvalue()
        self.assertIn("table: items", text)
        self.assertIn("rows:  3", text)
        self.assertIn("- price: REAL", text)

    def test_stdout_sql(self):
        out = StringIO()
        with redirect_stdout(out):
            code = main([self.path, "--table", "items"])
        self.assertEqual(code, 0)
        self.assertIn("CREATE TABLE", out.getvalue())
        self.assertIn("INSERT INTO", out.getvalue())

    def test_insert_only_and_output_file(self):
        out_path = os.path.join(self.tmp.name, "out.sql")
        err = StringIO()
        with redirect_stderr(err):
            code = main(
                [self.path, "--table", "items", "--insert-only", "-o", out_path]
            )
        self.assertEqual(code, 0)
        with open(out_path, encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("INSERT INTO", content)
        self.assertNotIn("CREATE TABLE", content)

    def test_load_option(self):
        db_path = os.path.join(self.tmp.name, "cli.db")
        err = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(err):
            code = main([self.path, "--table", "items", "--load", db_path])
        self.assertEqual(code, 0)
        self.assertIn("loaded 3 row(s)", err.getvalue())
        conn = sqlite3.connect(db_path)
        try:
            self.assertEqual(conn.execute("SELECT count(*) FROM items").fetchone()[0], 3)
        finally:
            conn.close()

    def test_missing_file(self):
        err = StringIO()
        with redirect_stderr(err):
            code = main([os.path.join(self.tmp.name, "missing.csv")])
        self.assertEqual(code, 2)
        self.assertIn("error:", err.getvalue())


if __name__ == "__main__":
    unittest.main()

"""Tests for dbutil.schema_docs using in-memory SQLite databases."""

import sqlite3
import unittest

from dbutil.schema_docs import introspect, main, to_markdown


def make_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE authors (
            id   INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            bio  TEXT DEFAULT 'n/a'
        );
        CREATE TABLE books (
            id        INTEGER PRIMARY KEY,
            author_id INTEGER NOT NULL REFERENCES authors (id) ON DELETE CASCADE,
            title     TEXT NOT NULL,
            year      INTEGER CHECK (year > 0)
        );
        CREATE INDEX idx_books_author ON books (author_id);
        CREATE UNIQUE INDEX idx_books_title ON books (title);
        CREATE TABLE tags (
            book_id INTEGER NOT NULL REFERENCES books (id),
            label   TEXT NOT NULL,
            PRIMARY KEY (book_id, label)
        );
        CREATE VIEW v_titles AS SELECT title FROM books;
        """
    )
    return conn


class TestIntrospect(unittest.TestCase):
    def setUp(self):
        self.conn = make_db()
        self.schema = introspect(self.conn, source="demo.db")

    def tearDown(self):
        self.conn.close()

    def test_objects_found(self):
        names = [t.name for t in self.schema.tables]
        self.assertEqual(names, ["authors", "books", "tags", "v_titles"])

    def test_table_kinds(self):
        self.assertEqual(self.schema.table("books").kind, "table")
        self.assertEqual(self.schema.table("v_titles").kind, "view")

    def test_columns(self):
        books = self.schema.table("books")
        self.assertEqual([c.name for c in books.columns], ["id", "author_id", "title", "year"])
        title = next(c for c in books.columns if c.name == "title")
        self.assertEqual(title.type, "TEXT")
        self.assertFalse(title.nullable)

    def test_primary_key(self):
        self.assertEqual(self.schema.table("authors").primary_key, ["id"])
        self.assertEqual(self.schema.table("tags").primary_key, ["book_id", "label"])

    def test_foreign_keys(self):
        fks = self.schema.table("books").foreign_keys
        self.assertEqual(len(fks), 1)
        self.assertEqual(fks[0].column, "author_id")
        self.assertEqual(fks[0].ref_table, "authors")
        self.assertEqual(fks[0].ref_column, "id")
        self.assertEqual(fks[0].on_delete, "CASCADE")

    def test_indexes(self):
        indexes = {i.name: i for i in self.schema.table("books").indexes}
        self.assertIn("idx_books_author", indexes)
        self.assertFalse(indexes["idx_books_author"].unique)
        self.assertEqual(indexes["idx_books_author"].columns, ["author_id"])
        self.assertTrue(indexes["idx_books_title"].unique)

    def test_default_value(self):
        bio = next(c for c in self.schema.table("authors").columns if c.name == "bio")
        self.assertEqual(bio.default, "'n/a'")

    def test_missing_table_raises(self):
        with self.assertRaises(KeyError):
            self.schema.table("nope")


class TestMarkdown(unittest.TestCase):
    def setUp(self):
        self.conn = make_db()
        self.schema = introspect(self.conn, source="demo.db")
        self.md = to_markdown(self.schema, title="Demo schema")

    def tearDown(self):
        self.conn.close()

    def test_title_and_source(self):
        self.assertTrue(self.md.startswith("# Demo schema"))
        self.assertIn("`demo.db`", self.md)

    def test_contains_tables_and_sections(self):
        for name in ("authors", "books", "tags", "v_titles"):
            self.assertIn(f"## {name}", self.md)
        self.assertIn("Primary key: `book_id, label`", self.md)
        self.assertIn("**Foreign keys**", self.md)
        self.assertIn("**Indexes**", self.md)

    def test_view_definition_rendered(self):
        self.assertIn("View definition:", self.md)
        self.assertIn("CREATE VIEW v_titles", self.md)

    def test_pipe_escaping(self):
        conn = sqlite3.connect(":memory:")
        conn.execute('CREATE TABLE "we|ird" ("a|b" TEXT)')
        md = to_markdown(introspect(conn))
        conn.close()
        self.assertIn("a\\|b", md)

    def test_cli_writes_file(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "demo.db")
            conn = sqlite3.connect(db_path)
            conn.executescript("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT);")
            conn.close()
            out_path = os.path.join(tmp, "SCHEMA.md")
            code = main([db_path, "-o", out_path, "--title", "T"])
            self.assertEqual(code, 0)
            with open(out_path, encoding="utf-8") as handle:
                content = handle.read()
            self.assertIn("## t", content)

    def test_cli_missing_database(self):
        self.assertEqual(main(["does-not-exist.db"]), 2)


if __name__ == "__main__":
    unittest.main()

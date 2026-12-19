"""Tests for dbutil.sql_format."""

import unittest

from dbutil.sql_format import format_sql, main, tokenize


class TestTokenize(unittest.TestCase):
    def test_splits_kinds_and_keeps_whitespace_flag(self):
        tokens = list(tokenize("select 'a b' -- note\n from t"))
        kinds = [t[0] for t in tokens]
        self.assertIn("string", kinds)
        self.assertIn("line_comment", kinds)
        string_token = next(t for t in tokens if t[0] == "string")
        self.assertEqual(string_token[1], "'a b'")

    def test_whitespace_is_dropped_but_flagged(self):
        tokens = list(tokenize("a - b"))
        self.assertEqual([t[1] for t in tokens], ["a", "-", "b"])
        self.assertTrue(tokens[1][2])  # space before '-'
        self.assertTrue(tokens[2][2])  # space before 'b'
        tight = list(tokenize("a-b"))
        self.assertFalse(tight[1][2])
        self.assertFalse(tight[2][2])


class TestFormatSql(unittest.TestCase):
    def test_uppercases_keywords(self):
        self.assertEqual(format_sql("select 1"), "SELECT 1")

    def test_preserves_string_literals(self):
        out = format_sql("select 'from where select' as x")
        self.assertIn("'from where select'", out)
        self.assertIn("SELECT", out)
        self.assertIn("AS x", out)

    def test_preserves_escaped_quotes_in_literals(self):
        out = format_sql("insert into t (name) values ('O''Brien')")
        self.assertIn("'O''Brien'", out)

    def test_preserves_quoted_identifiers(self):
        out = format_sql('select "select", `from`, [where] from t')
        self.assertIn('"select"', out)
        self.assertIn("`from`", out)
        self.assertIn("[where]", out)

    def test_preserves_line_comments(self):
        out = format_sql("select 1 -- keep me\nfrom t")
        self.assertIn("-- keep me", out)

    def test_preserves_block_comments(self):
        out = format_sql("select /* from where */ 1 from t")
        self.assertIn("/* from where */", out)

    def test_clause_layout(self):
        sql = (
            "select id, name from users where id = 1 and name = 'x' "
            "order by id desc limit 10;"
        )
        self.assertEqual(
            format_sql(sql),
            "SELECT id,\n"
            "    name\n"
            "FROM users\n"
            "WHERE id = 1\n"
            "    AND name = 'x'\n"
            "ORDER BY id DESC\n"
            "LIMIT 10;",
        )

    def test_configurable_indent(self):
        out = format_sql("select a, b from t", indent="  ")
        self.assertEqual(out, "SELECT a,\n  b\nFROM t")

    def test_tab_indent(self):
        out = format_sql("select a, b from t", indent="\t")
        self.assertIn("\tb", out)

    def test_multiple_statements(self):
        out = format_sql("select 1; select 2;")
        self.assertEqual(out.splitlines(), ["SELECT 1;", "SELECT 2;"])

    def test_function_call_has_no_space_before_paren(self):
        out = format_sql("select count(*) from t")
        self.assertIn("count(*)", out)

    def test_join_keeps_on_clause(self):
        out = format_sql("select 1 from a left join b on b.a_id = a.id")
        self.assertIn("LEFT JOIN b", out)
        self.assertIn("ON b.a_id = a.id", out)

    def test_empty_input(self):
        self.assertEqual(format_sql(""), "")

    def test_whitespace_only_input(self):
        self.assertEqual(format_sql("   \n\t "), "")

    def test_idempotent_on_formatted_output(self):
        once = format_sql("select id, name from users where id = 1 and x = 2")
        twice = format_sql(once)
        self.assertEqual(once, twice)

    def test_cli_reads_file(self):
        import io
        import os
        import tempfile
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "q.sql")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("select 1 from t")
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = main([path])
        self.assertEqual(code, 0)
        self.assertIn("SELECT 1", buffer.getvalue())

    def test_cli_in_place(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "q.sql")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("select 1 from t")
            self.assertEqual(main([path, "--in-place"]), 0)
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "SELECT 1\nFROM t\n")


if __name__ == "__main__":
    unittest.main()

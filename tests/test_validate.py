"""Tests for dbutil.validate."""

import csv
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from dbutil.validate import (
    ValidationError,
    parse_rule,
    validate_row,
    validate_rows,
    main,
)


def row(**kwargs):
    base = {"name": "Ada Dummy", "email": "ada@example.com", "date": "2025-01-12", "age": "30"}
    base.update(kwargs)
    return base


class TestParseRule(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(parse_rule("required"), ("required", ()))

    def test_with_params(self):
        self.assertEqual(parse_rule("range:0:120"), ("range", ("0", "120")))

    def test_case_and_spaces(self):
        self.assertEqual(parse_rule(" Range : 1 : 2 "), ("range", ("1", "2")))

    def test_unknown_rule(self):
        with self.assertRaises(ValidationError) as ctx:
            parse_rule("teleport")
        self.assertIn("unknown rule", str(ctx.exception))


class TestRules(unittest.TestCase):
    def errors_for(self, data, rules):
        return validate_row(data, 1, rules).errors

    def test_required(self):
        self.assertEqual(len(self.errors_for(row(email=""), {"email": ["required"]})), 1)
        self.assertEqual(len(self.errors_for(row(email="  "), {"email": ["required"]})), 1)
        self.assertEqual(self.errors_for(row(), {"email": ["required"]}), [])

    def test_missing_column_is_reported(self):
        errors = self.errors_for({"name": "x"}, {"email": ["required"]})
        self.assertEqual(errors[0].rule, "required")
        self.assertIn("missing", errors[0].message)

    def test_email(self):
        self.assertEqual(self.errors_for(row(email="nope"), {"email": ["email"]})[0].rule, "email")
        self.assertEqual(self.errors_for(row(email="a@b.co"), {"email": ["email"]}), [])
        # blank values are not email errors unless required
        self.assertEqual(self.errors_for(row(email=""), {"email": ["email"]}), [])

    def test_iso_date(self):
        self.assertEqual(self.errors_for(row(date="2025-01-12"), {"date": ["date"]}), [])
        self.assertEqual(len(self.errors_for(row(date="12/01/2025"), {"date": ["date"]})), 1)
        # matches YYYY-MM-DD shape but is not a real date
        self.assertEqual(len(self.errors_for(row(date="2025-02-30"), {"date": ["date"]})), 1)

    def test_numeric_range(self):
        self.assertEqual(self.errors_for(row(age="30"), {"age": ["range:0:120"]}), [])
        self.assertEqual(len(self.errors_for(row(age="150"), {"age": ["range:0:120"]})), 1)
        self.assertEqual(len(self.errors_for(row(age="abc"), {"age": ["range:0:120"]})), 1)
        # blank is allowed
        self.assertEqual(self.errors_for(row(age=""), {"age": ["range:0:120"]}), [])

    def test_range_bad_params(self):
        with self.assertRaises(ValidationError):
            self.errors_for(row(age="1"), {"age": ["range:0"]})
        with self.assertRaises(ValidationError):
            self.errors_for(row(age="1"), {"age": ["range:10:1"]})

    def test_int_and_float(self):
        self.assertEqual(self.errors_for(row(age="30"), {"age": ["int"]}), [])
        self.assertEqual(len(self.errors_for(row(age="3.5"), {"age": ["int"]})), 1)
        self.assertEqual(self.errors_for(row(age="3.5"), {"age": ["float"]}), [])

    def test_multiple_rules_on_one_column(self):
        errors = self.errors_for(row(email=""), {"email": ["required", "email"]})
        self.assertEqual([e.rule for e in errors], ["required"])

    def test_error_is_structured(self):
        error = self.errors_for(row(age="150"), {"age": ["range:0:120"]})[0]
        payload = error.to_dict()
        self.assertEqual(payload["column"], "age")
        self.assertEqual(payload["rule"], "range")
        self.assertEqual(payload["value"], "150")
        self.assertIn("outside", payload["message"])
        self.assertEqual(payload["row"], 1)


class TestReport(unittest.TestCase):
    def setUp(self):
        self.rows = [
            row(),
            row(email="bad"),
            row(age="999"),
            row(name="", email="also-bad"),
        ]
        self.report = validate_rows(self.rows, {"name": ["required"], "email": ["email"], "age": ["range:0:120"]})

    def test_counts(self):
        self.assertEqual(self.report.total, 4)
        self.assertEqual(self.report.valid, 1)
        self.assertEqual(self.report.invalid, 3)

    def test_row_numbers_start_at_two_by_default(self):
        self.assertEqual(self.report.rows[0].row, 2)
        self.assertEqual(self.report.rows[3].row, 5)

    def test_custom_start_row(self):
        report = validate_rows(self.rows, {"email": ["email"]}, start_row=1)
        self.assertEqual(report.rows[0].row, 1)

    def test_errors_by_rule(self):
        self.assertEqual(
            self.report.by_rule(), {"email": 2, "range": 1, "required": 1}
        )

    def test_json_report(self):
        payload = json.loads(self.report.to_json())
        self.assertEqual(payload["total_rows"], 4)
        self.assertEqual(payload["invalid_rows"], 3)
        self.assertEqual(payload["errors_by_rule"], {"email": 2, "range": 1, "required": 1})
        self.assertEqual(len(payload["errors"]), 4)

    def test_render(self):
        text = self.report.render()
        self.assertIn("rows checked: 4", text)
        self.assertIn("invalid:      3", text)
        self.assertIn("[email]", text)

    def test_clean_report(self):
        report = validate_rows([row()], {"email": ["email"]})
        self.assertEqual(report.invalid, 0)
        self.assertNotIn("errors:", report.render())


class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.csv_path = os.path.join(self.tmp.name, "people.csv")
        with open(self.csv_path, "w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["name", "email", "signup_date", "age"])
            writer.writerow(["Ada Dummy", "ada@example.com", "2025-01-12", "29"])
            writer.writerow(["Budi Contoh", "nope", "2025-02-03", "200"])
            writer.writerow(["", "citra@example.com", "2025-03-21", "27"])

    def tearDown(self):
        self.tmp.cleanup()

    def test_exit_code_on_errors(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    self.csv_path,
                    "--rule", "name=required",
                    "--rule", "email=email",
                    "--rule", "signup_date=date",
                    "--rule", "age=range:0:120",
                ]
            )
        self.assertEqual(code, 1)
        self.assertIn("invalid:      2", out.getvalue())

    def test_exit_code_clean(self):
        path = os.path.join(self.tmp.name, "clean.csv")
        with open(path, "w", encoding="utf-8", newline="") as handle:
            handle.write("email\nada@example.com\n")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main([path, "--rule", "email=email"]), 0)

    def test_json_output(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main([self.csv_path, "--rule", "email=email", "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["total_rows"], 3)
        self.assertEqual(payload["errors_by_rule"], {"email": 1})

    def test_bad_rule_syntax(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(main([self.csv_path, "--rule", "oops"]), 2)
        self.assertIn("expected COLUMN=RULE", err.getvalue())

    def test_unknown_rule(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(main([self.csv_path, "--rule", "email=teleport"]), 2)
        self.assertIn("unknown rule", err.getvalue())

    def test_no_rules(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(main([self.csv_path]), 2)

    def test_missing_file(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(main([os.path.join(self.tmp.name, "x.csv"), "--rule", "a=required"]), 2)
        self.assertIn("cannot read", err.getvalue())


if __name__ == "__main__":
    unittest.main()

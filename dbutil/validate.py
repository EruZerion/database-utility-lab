"""dbutil.validate -- row validators with structured, per-row errors.

Supports ``required``, ``email``, ``date`` (ISO 8601), ``int``, ``float`` and
``range`` checks.  Every error is reported as a structured record with the
row number, the column, the rule and a human-readable message, so the output
can be fed into logs or a JSON report.

Usage::

    python -m dbutil.validate examples/data.csv \\
        --rule email=email,required --rule signup_date=date --rule age=range:0:120
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Iterable, Sequence

__all__ = [
    "ValidationError",
    "RowResult",
    "ValidationReport",
    "RULES",
    "parse_rule",
    "validate_row",
    "validate_rows",
    "main",
]

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ValidationError(Exception):
    """A rule could not be applied (bad rule syntax, unknown rule name...)."""


@dataclass
class RowError:
    """One structured validation error."""

    row: int
    column: str
    rule: str
    value: object
    message: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RowResult:
    """Validation outcome for a single row."""

    row: int
    data: dict
    errors: list[RowError]

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass
class ValidationReport:
    """Aggregate outcome for a whole dataset."""

    rows: list[RowResult]

    @property
    def total(self) -> int:
        return len(self.rows)

    @property
    def valid(self) -> int:
        return sum(1 for row in self.rows if row.ok)

    @property
    def invalid(self) -> int:
        return self.total - self.valid

    @property
    def errors(self) -> list[RowError]:
        return [err for row in self.rows for err in row.errors]

    def by_rule(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for err in self.errors:
            counts[err.rule] = counts.get(err.rule, 0) + 1
        return dict(sorted(counts.items()))

    def to_dict(self) -> dict:
        return {
            "total_rows": self.total,
            "valid_rows": self.valid,
            "invalid_rows": self.invalid,
            "errors_by_rule": self.by_rule(),
            "errors": [err.to_dict() for err in self.errors],
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False, default=str)

    def render(self) -> str:
        lines = [
            f"rows checked: {self.total}",
            f"valid:        {self.valid}",
            f"invalid:      {self.invalid}",
        ]
        if self.errors:
            lines.append("errors:")
            for err in self.errors:
                lines.append(
                    f"  row {err.row} [{err.column}] {err.rule}: {err.message} "
                    f"(value={err.value!r})"
                )
        return "\n".join(lines)


def _is_blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _rule_required(value: object, column: str, *params: str) -> str | None:
    if _is_blank(value):
        return "value is required"
    return None


def _rule_email(value: object, column: str, *params: str) -> str | None:
    if _is_blank(value):
        return None
    if not isinstance(value, str) or not _EMAIL_RE.match(value.strip()):
        return "value is not a valid email address"
    return None


def _rule_date(value: object, column: str, *params: str) -> str | None:
    if _is_blank(value):
        return None
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        return "value is not an ISO date (YYYY-MM-DD)"
    try:
        date.fromisoformat(value.strip())
    except ValueError:
        return "value is not a real calendar date"
    return None


def _rule_int(value: object, column: str, *params: str) -> str | None:
    if _is_blank(value):
        return None
    if isinstance(value, bool):
        return "value is not an integer"
    if isinstance(value, int):
        return None
    try:
        int(str(value).strip())
    except (TypeError, ValueError):
        return "value is not an integer"
    return None


def _rule_float(value: object, column: str, *params: str) -> str | None:
    if _is_blank(value):
        return None
    if isinstance(value, bool):
        return "value is not a number"
    try:
        float(str(value).strip())
    except (TypeError, ValueError):
        return "value is not a number"
    return None


def _rule_range(value: object, column: str, *params: str) -> str | None:
    if _is_blank(value):
        return None
    if len(params) != 2:
        raise ValidationError("range rule needs two parameters: range:MIN:MAX")
    try:
        low, high = float(params[0]), float(params[1])
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return "value is not numeric and cannot be range-checked"
    if low > high:
        raise ValidationError(f"range rule has MIN > MAX ({low} > {high})")
    if not (low <= number <= high):
        return f"value {number:g} is outside [{low:g}, {high:g}]"
    return None


#: Registry of available rules: name -> (callable, number of parameters).
RULES: dict[str, Callable[..., str | None]] = {
    "required": _rule_required,
    "email": _rule_email,
    "date": _rule_date,
    "int": _rule_int,
    "float": _rule_float,
    "range": _rule_range,
}


def parse_rule(spec: str) -> tuple[str, tuple[str, ...]]:
    """Parse ``"range:0:120"`` into ``("range", ("0", "120"))``."""
    parts = spec.split(":")
    name = parts[0].strip().lower()
    if name not in RULES:
        raise ValidationError(
            f"unknown rule {name!r}; available: {', '.join(sorted(RULES))}"
        )
    return name, tuple(p.strip() for p in parts[1:])


def validate_row(
    row: dict,
    row_number: int,
    rules: dict[str, Sequence[str]],
) -> RowResult:
    """Validate one row against ``{column: [rule_spec, ...]}``."""
    errors: list[RowError] = []
    for column, specs in rules.items():
        value = row.get(column)
        if column not in row:
            errors.append(
                RowError(
                    row=row_number,
                    column=column,
                    rule="required",
                    value=None,
                    message="column is missing from the row",
                )
            )
            continue
        for spec in specs:
            name, params = parse_rule(spec)
            message = RULES[name](value, column, *params)
            if message:
                errors.append(
                    RowError(
                        row=row_number,
                        column=column,
                        rule=name,
                        value=value,
                        message=message,
                    )
                )
    return RowResult(row=row_number, data=dict(row), errors=errors)


def validate_rows(
    rows: Iterable[dict],
    rules: dict[str, Sequence[str]],
    start_row: int = 2,
) -> ValidationReport:
    """Validate every row; ``start_row`` is the reported number of the first row."""
    results = [
        validate_row(row, start_row + offset, rules)
        for offset, row in enumerate(rows)
    ]
    return ValidationReport(rows=results)


def _parse_assignments(items: list[str]) -> dict[str, list[str]]:
    rules: dict[str, list[str]] = {}
    for item in items:
        if "=" not in item:
            raise ValidationError(
                f"invalid rule {item!r}; expected COLUMN=RULE[:PARAM...]"
            )
        column, spec = item.split("=", 1)
        column = column.strip()
        if not column:
            raise ValidationError(f"invalid rule {item!r}: empty column name")
        rules.setdefault(column, []).append(spec.strip())
    return rules


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dbutil.validate",
        description="Validate CSV rows (required, email, ISO date, numeric range...).",
    )
    parser.add_argument("csv_file", help="CSV file with a header row")
    parser.add_argument(
        "--rule",
        action="append",
        default=[],
        metavar="COLUMN=RULE[:PARAM]",
        help="validation rule, repeatable (e.g. --rule email=required --rule age=range:0:120)",
    )
    parser.add_argument("--json", action="store_true", help="emit a JSON report")
    args = parser.parse_args(argv)

    try:
        rules = _parse_assignments(args.rule)
    except ValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not rules:
        print("error: at least one --rule is required", file=sys.stderr)
        return 2

    try:
        with open(args.csv_file, newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.DictReader(handle))
    except OSError as exc:
        print(f"error: cannot read {args.csv_file}: {exc}", file=sys.stderr)
        return 2

    headers = set(rows[0].keys()) if rows else set()
    unknown = sorted(set(rules) - headers)
    if rows and unknown:
        print(
            f"warning: rule column(s) not in CSV header: {', '.join(unknown)}",
            file=sys.stderr,
        )

    try:
        report = validate_rows(rows, rules)
    except ValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(report.to_json())
    else:
        print(report.render())

    if report.errors:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

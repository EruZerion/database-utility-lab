"""dbutil.csv_to_sql -- turn a CSV file into a CREATE TABLE and INSERTs.

Reads the CSV header, infers INTEGER / REAL / TEXT per column, quotes
identifiers safely and emits parameterized batched INSERT statements
(``?`` placeholders plus a bound-values block) so the generated SQL can be
executed with ``cursor.executemany``.

Usage::

    python -m dbutil.csv_to_sql examples/data.csv --table people
    python -m dbutil.csv_to_sql examples/data.csv --dry-run
    python -m dbutil.csv_to_sql data.csv --table t --load demo.db
"""

from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "ColumnSpec",
    "CsvResult",
    "infer_type",
    "quote_identifier",
    "sanitize_identifier",
    "read_csv",
    "convert_csv",
    "create_table_sql",
    "to_sql_script",
    "build_insert_sql",
    "load_into_database",
    "main",
]

_INT_RE = re.compile(r"^[+-]?\d+$")
_REAL_RE = re.compile(r"^[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?$")
# Numbers with a leading zero likely carry meaning (zip codes, phone parts,
# zero-padded IDs), so the column is kept as TEXT instead of losing them.
_CODE_LIKE_RE = re.compile(r"^[+-]?0\d+$")

SQLITE_RESERVED = frozenset(
    """
    ABORT ACTION ADD AFTER ALL ALTER ANALYZE AND AS ASC ATTACH AUTOINCREMENT BEFORE
    BEGIN BETWEEN BY CASCADE CASE CAST CHECK COLLATE COLUMN COMMIT CONFLICT CONSTRAINT
    CREATE CROSS CURRENT_DATE CURRENT_TIME CURRENT_TIMESTAMP DATABASE DEFAULT DEFERRABLE
    DEFERRED DELETE DESC DETACH DISTINCT DO DROP EACH ELSE END ESCAPE EXCEPT EXCLUDE
    EXCLUSIVE EXISTS EXPLAIN FAIL FILTER FIRST FOLLOWING FOR FOREIGN FROM FULL GENERATED
    GLOB GROUP GROUPS HAVING IF IGNORE IMMEDIATE IN INDEX INDEXED INITIALLY INNER INSERT
    INSTEAD INTERSECT INTO IS ISNULL JOIN KEY LAST LEFT LIKE LIMIT MATCH MATERIALIZED
    NATURAL NO NOT NOTHING NOTNULL NULL NULLS OF OFFSET ON OR ORDER OTHERS OUTER OVER
    PARTITION PLAN PRAGMA PRECEDING PRIMARY QUERY RAISE RANGE RECURSIVE REFERENCES REGEXP
    REINDEX RELEASE RENAME REPLACE RESTRICT RETURNING RIGHT ROLLBACK ROW ROWS SAVEPOINT
    SELECT SET TABLE TEMP TEMPORARY THEN TIES TO TRANSACTION TRIGGER UNBOUNDED UNION
    UNIQUE UPDATE USING VACUUM VALUES VIEW VIRTUAL WHEN WHERE WINDOW WITH WITHOUT
    """.split()
)


@dataclass
class ColumnSpec:
    """One inferred CSV column."""

    name: str
    sql_type: str
    source_index: int
    nullable: bool = True


@dataclass
class CsvResult:
    """Everything derived from one CSV file."""

    columns: list[ColumnSpec] = field(default_factory=list)
    rows: list[list[object]] = field(default_factory=list)
    table_name: str = ""

    @property
    def row_count(self) -> int:
        return len(self.rows)


def quote_identifier(name: str) -> str:
    """Quote an SQL identifier with double quotes, escaping embedded quotes."""
    if name == "":
        raise ValueError("identifier must not be empty")
    if "\x00" in name:
        raise ValueError("identifier must not contain NUL bytes")
    return '"' + name.replace('"', '""') + '"'


def sanitize_identifier(name: str, fallback: str = "column") -> str:
    """Turn arbitrary header text into a safe, readable identifier."""
    cleaned = re.sub(r"[^0-9A-Za-z_]+", "_", name.strip()).strip("_").lower()
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"c_{cleaned}"
    if cleaned.upper() in SQLITE_RESERVED:
        cleaned = f"{cleaned}_col"
    return cleaned


def infer_type(values: list[str]) -> str:
    """Infer ``INTEGER``, ``REAL`` or ``TEXT`` from raw CSV cell values.

    Empty strings are ignored (treated as NULL).  Any non-numeric value makes
    the column TEXT; integers win over reals only if every value is integral.
    Values with a leading zero (``007``) force TEXT so they are not mangled.
    """
    seen = False
    is_int = True
    is_real = True
    for raw in values:
        value = raw.strip()
        if value == "":
            continue
        if _CODE_LIKE_RE.match(value):
            return "TEXT"
        seen = True
        if is_int and not _INT_RE.match(value):
            is_int = False
        if is_real and not _REAL_RE.match(value):
            is_real = False
        if not is_int and not is_real:
            return "TEXT"
    if not seen:
        return "TEXT"
    if is_int:
        return "INTEGER"
    if is_real:
        return "REAL"
    return "TEXT"


def _coerce(raw: str, sql_type: str) -> object:
    value = raw.strip() if raw is not None else ""
    if value == "":
        return None
    try:
        if sql_type == "INTEGER":
            return int(value)
        if sql_type == "REAL":
            return float(value)
    except ValueError:
        return value
    return raw if raw is not None else None


def read_csv(path: str | Path, encoding: str = "utf-8-sig") -> tuple[list[str], list[list[str]]]:
    """Return ``(header, rows)`` from *path* (rows are lists of raw strings)."""
    with open(path, newline="", encoding=encoding) as handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration:
            raise ValueError(f"CSV file is empty: {path}") from None
        rows = [row for row in reader if any(cell.strip() for cell in row)]
    return header, rows


def convert_csv(
    path: str | Path,
    table_name: str | None = None,
    encoding: str = "utf-8-sig",
) -> CsvResult:
    """Read *path*, infer the schema and coerce every row to Python values."""
    header, raw_rows = read_csv(path, encoding=encoding)
    if not header:
        raise ValueError("CSV header is empty")

    stem = Path(path).stem
    table = table_name or sanitize_identifier(stem, fallback="data")
    used: set[str] = set()
    specs: list[ColumnSpec] = []
    for index, name in enumerate(header):
        base = sanitize_identifier(name, fallback=f"column_{index + 1}")
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}_{suffix}"
            suffix += 1
        used.add(candidate)
        column_values = [row[index] if index < len(row) else "" for row in raw_rows]
        specs.append(
            ColumnSpec(
                name=candidate,
                sql_type=infer_type(column_values),
                source_index=index,
                nullable=any(v.strip() == "" for v in column_values),
            )
        )

    result = CsvResult(columns=specs, table_name=table)
    for row in raw_rows:
        result.rows.append(
            [
                _coerce(row[spec.source_index] if spec.source_index < len(row) else "", spec.sql_type)
                for spec in specs
            ]
        )
    return result


def create_table_sql(result: CsvResult, if_not_exists: bool = True) -> str:
    """Return the CREATE TABLE statement for *result*."""
    columns = ",\n".join(
        f"    {quote_identifier(col.name)} {col.sql_type}" for col in result.columns
    )
    clause = "IF NOT EXISTS " if if_not_exists else ""
    return f"CREATE TABLE {clause}{quote_identifier(result.table_name)} (\n{columns}\n);"


def _sql_literal(value: object) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, bytes):
        return "X'" + value.hex() + "'"
    return "'" + str(value).replace("'", "''") + "'"


def build_insert_sql(result: CsvResult, batch_size: int = 500) -> str:
    """Return parameterized batched INSERT statements with bound values.

    Each batch looks like::

        INSERT INTO "t" ("a", "b") VALUES (?, ?), (?, ?); -- values:
          (1, 'x'),
          (2, 'y')
    """
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")
    if not result.rows:
        return ""
    columns = ", ".join(quote_identifier(col.name) for col in result.columns)
    placeholders = "(" + ", ".join("?" for _ in result.columns) + ")"
    prefix = (
        f"INSERT INTO {quote_identifier(result.table_name)} ({columns}) VALUES "
    )
    chunks: list[str] = []
    for start in range(0, len(result.rows), batch_size):
        batch = result.rows[start : start + batch_size]
        statement = prefix + ", ".join(placeholders for _ in batch) + ";\n-- values:\n"
        values = ",\n".join(
            "  (" + ", ".join(_sql_literal(v) for v in row) + ")" for row in batch
        )
        chunks.append(statement + values)
    return "\n\n".join(chunks)


def to_sql_script(result: CsvResult, batch_size: int = 500) -> str:
    """Full executable script: CREATE TABLE plus literal INSERT batches."""
    parts = [create_table_sql(result)]
    if result.rows:
        prefix = (
            "INSERT INTO "
            f"{quote_identifier(result.table_name)} ("
            + ", ".join(quote_identifier(c.name) for c in result.columns)
            + ") VALUES "
        )
        for start in range(0, len(result.rows), batch_size):
            batch = result.rows[start : start + batch_size]
            tuples = ",\n".join(
                "  (" + ", ".join(_sql_literal(v) for v in row) + ")" for row in batch
            )
            parts.append(prefix + "\n" + tuples + ";")
    return "\n\n".join(parts) + "\n"


def load_into_database(
    result: CsvResult, database: str | Path, batch_size: int = 500
) -> int:
    """Execute the generated schema + parameterized inserts; return row count."""
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")
    columns = ", ".join(quote_identifier(col.name) for col in result.columns)
    placeholders = "(" + ", ".join("?" for _ in result.columns) + ")"
    insert = (
        f"INSERT INTO {quote_identifier(result.table_name)} ({columns}) VALUES {placeholders}"
    )
    conn = sqlite3.connect(str(database))
    try:
        with conn:
            conn.execute(create_table_sql(result))
            inserted = 0
            for start in range(0, len(result.rows), batch_size):
                batch = result.rows[start : start + batch_size]
                conn.executemany(insert, batch)
                inserted += len(batch)
    finally:
        conn.close()
    return inserted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dbutil.csv_to_sql",
        description="Convert a CSV file into SQLite CREATE TABLE + parameterized INSERTs.",
    )
    parser.add_argument("csv_file", help="input CSV file (first row = header)")
    parser.add_argument("--table", help="table name (default: derived from the filename)")
    parser.add_argument("--batch-size", type=int, default=500, help="rows per INSERT batch")
    parser.add_argument("--encoding", default="utf-8-sig", help="CSV encoding (default: utf-8-sig)")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="parse and infer types but do not write SQL output",
    )
    parser.add_argument(
        "--load",
        metavar="DATABASE",
        help="execute the generated SQL against this SQLite database",
    )
    parser.add_argument(
        "--insert-only",
        action="store_true",
        help="print only the parameterized INSERT batches (no CREATE TABLE)",
    )
    parser.add_argument("-o", "--output", help="write the SQL to a file instead of stdout")
    args = parser.parse_args(argv)

    try:
        result = convert_csv(args.csv_file, table_name=args.table, encoding=args.encoding)
    except (OSError, ValueError, csv.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.dry_run:
        print(f"table: {result.table_name}")
        print(f"rows:  {result.row_count}")
        print("columns:")
        for col in result.columns:
            nullable = "NULL" if col.nullable else "NOT NULL"
            print(f"  - {col.name}: {col.sql_type} {nullable}")
        return 0

    if args.load:
        try:
            inserted = load_into_database(result, args.load, batch_size=args.batch_size)
        except sqlite3.Error as exc:
            print(f"error: cannot load into {args.load}: {exc}", file=sys.stderr)
            return 2
        print(
            f"loaded {inserted} row(s) into {result.table_name} in {args.load}",
            file=sys.stderr,
        )

    if args.insert_only:
        sql = build_insert_sql(result, batch_size=args.batch_size)
    else:
        sql = to_sql_script(result, batch_size=args.batch_size)

    if args.output:
        Path(args.output).write_text(sql, encoding="utf-8", newline="\n")
        print(f"wrote SQL to {args.output}", file=sys.stderr)
    elif sql:
        sys.stdout.write(sql)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

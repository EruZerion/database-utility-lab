"""dbutil.conn_check -- sanity-check a SQLite database file.

Opens the file, verifies it is readable and writable, runs
``PRAGMA integrity_check`` and reports how many tables it contains.
Every failure is reported as a clear message instead of a traceback.

Usage::

    python -m dbutil.conn_check demo.db
    python -m dbutil.conn_check demo.db --read-only --json
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

__all__ = ["CheckReport", "check_database", "main"]


@dataclass
class CheckReport:
    """Result of checking one database file."""

    path: str
    ok: bool = False
    exists: bool = False
    size_bytes: int = 0
    header_valid: bool = False
    opened: bool = False
    readable: bool = False
    writable: bool = False
    integrity: str = "not run"
    table_count: int = 0
    tables: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.ok and not self.errors

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    def render(self) -> str:
        mark = "PASS" if self.passed else "FAIL"
        lines = [f"[{mark}] {self.path}"]
        lines.append(f"  size:        {self.size_bytes} bytes")
        lines.append(f"  header:      {'valid SQLite header' if self.header_valid else 'NOT a SQLite header'}")
        lines.append(f"  opened:      {self.opened}")
        lines.append(f"  readable:    {self.readable}")
        lines.append(f"  writable:    {self.writable}")
        lines.append(f"  integrity:   {self.integrity}")
        lines.append(f"  tables:      {self.table_count}")
        for name in self.tables:
            lines.append(f"    - {name}")
        for warning in self.warnings:
            lines.append(f"  warning:     {warning}")
        for error in self.errors:
            lines.append(f"  error:       {error}")
        return "\n".join(lines)


_SQLITE_MAGIC = b"SQLite format 3\x00"


def check_database(path: str | Path, read_only: bool = False) -> CheckReport:
    """Check *path* and return a :class:`CheckReport`.

    ``read_only=True`` skips the write probe (useful for files on read-only
    media or inside containers).
    """
    path = Path(path)
    report = CheckReport(path=str(path))

    if not path.exists():
        report.errors.append(f"file does not exist: {path}")
        return report
    if not path.is_file():
        report.errors.append(f"not a regular file: {path}")
        return report

    report.exists = True
    try:
        report.size_bytes = path.stat().st_size
    except OSError as exc:  # pragma: no cover - unusual filesystem error
        report.errors.append(f"cannot stat file: {exc}")
        return report

    try:
        with path.open("rb") as handle:
            header = handle.read(len(_SQLITE_MAGIC))
        report.header_valid = header == _SQLITE_MAGIC
        if not report.header_valid:
            report.errors.append(
                "file is not a SQLite database (bad header); "
                "it may be a different format or corrupt"
            )
            return report
    except OSError as exc:
        report.errors.append(f"cannot read file: {exc}")
        return report

    mode = "ro" if read_only else "rw"
    uri = f"file:{path.as_posix()}?mode={mode}"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        report.opened = True

        try:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
            report.readable = True
        except sqlite3.Error as exc:
            report.errors.append(f"database is not readable: {exc}")
            return report

        try:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            report.tables = [row[0] for row in rows]
            report.table_count = len(report.tables)
        except sqlite3.Error as exc:
            report.errors.append(f"cannot list tables: {exc}")

        try:
            result = conn.execute("PRAGMA integrity_check").fetchall()
            messages = [row[0] for row in result]
            if messages == ["ok"]:
                report.integrity = "ok"
            else:
                report.integrity = "; ".join(messages)[:500]
                report.errors.append("integrity_check reported problems")
        except sqlite3.Error as exc:
            report.integrity = "error"
            report.errors.append(f"integrity_check failed: {exc}")

        if read_only:
            report.writable = False
            report.warnings.append("write probe skipped (--read-only)")
        else:
            # A real write probe inside a savepoint that is always rolled back:
            # TEMP tables would only prove the temp dir is writable.
            try:
                conn.execute("SAVEPOINT dbutil_write_probe")
                try:
                    conn.execute("CREATE TABLE _dbutil_write_probe (x INTEGER)")
                    conn.execute("INSERT INTO _dbutil_write_probe (x) VALUES (1)")
                    conn.execute("DROP TABLE _dbutil_write_probe")
                    report.writable = True
                finally:
                    conn.execute("ROLLBACK TO dbutil_write_probe")
                    conn.execute("RELEASE dbutil_write_probe")
            except sqlite3.Error as exc:
                report.writable = False
                report.warnings.append(f"database is not writable: {exc}")

        report.ok = True
    except sqlite3.Error as exc:
        report.errors.append(f"cannot open database: {exc}")
    finally:
        if conn is not None:
            conn.close()

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dbutil.conn_check",
        description="Check that a SQLite file is openable, readable, writable and intact.",
    )
    parser.add_argument("database", help="path to the SQLite database file")
    parser.add_argument("--read-only", action="store_true", help="skip the write probe")
    parser.add_argument("--json", action="store_true", help="emit a JSON report")
    parser.add_argument(
        "--allow-warnings",
        action="store_true",
        help="exit 0 even when the database is not writable",
    )
    args = parser.parse_args(argv)

    report = check_database(args.database, read_only=args.read_only)
    if args.json:
        print(report.to_json())
    else:
        print(report.render())

    if not report.ok or report.errors:
        return 2
    if report.warnings and not args.allow_warnings:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

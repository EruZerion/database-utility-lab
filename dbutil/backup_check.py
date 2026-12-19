"""dbutil.backup_check -- pre-backup checklist and safe SQLite backups.

Runs a checklist before copying (file exists, valid header, readable,
integrity ok, no lingering -wal/-journal files, destination space), then
copies the database with the online ``sqlite3.Connection.backup`` API and
verifies the copy with ``PRAGMA integrity_check`` and a table-count compare.

Usage::

    python -m dbutil.backup_check demo.db --check
    python -m dbutil.backup_check demo.db backups/demo-2026.db
    python -m dbutil.backup_check demo.db --destination backups/ --verify-only
"""

from __future__ import annotations

import argparse
import datetime as _dt
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "ChecklistItem",
    "BackupReport",
    "pre_backup_checklist",
    "create_backup",
    "verify_backup",
    "main",
]

_SQLITE_MAGIC = b"SQLite format 3\x00"
_SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")


@dataclass
class ChecklistItem:
    name: str
    ok: bool
    detail: str = ""
    fatal: bool = True


@dataclass
class BackupReport:
    source: str
    destination: str = ""
    checklist: list[ChecklistItem] = field(default_factory=list)
    copied: bool = False
    source_integrity: str = "not run"
    destination_integrity: str = "not run"
    source_tables: int = 0
    destination_tables: int = 0
    verified: bool = False
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors and all(item.ok or not item.fatal for item in self.checklist)

    def to_json(self) -> str:
        import json

        return json.dumps(
            {
                "source": self.source,
                "destination": self.destination,
                "copied": self.copied,
                "verified": self.verified,
                "source_integrity": self.source_integrity,
                "destination_integrity": self.destination_integrity,
                "source_tables": self.source_tables,
                "destination_tables": self.destination_tables,
                "checklist": [item.__dict__ for item in self.checklist],
                "errors": self.errors,
                "warnings": self.warnings,
            },
            indent=2,
        )

    def render(self) -> str:
        mark = "PASS" if self.ok else "FAIL"
        lines = [f"[{mark}] pre-backup checklist for {self.source}"]
        for item in self.checklist:
            state = "ok  " if item.ok else ("FAIL" if item.fatal else "warn")
            lines.append(f"  [{state}] {item.name}" + (f": {item.detail}" if item.detail else ""))
        lines.append("  integrity(source):      " + self.source_integrity)
        if self.destination:
            lines.append(f"  destination:            {self.destination}")
            lines.append(f"  copied:                 {self.copied}")
            lines.append("  integrity(destination): " + self.destination_integrity)
            lines.append(
                f"  tables:                 {self.source_tables} -> {self.destination_tables}"
            )
            lines.append(f"  verified:               {self.verified}")
        for warning in self.warnings:
            lines.append(f"  warning: {warning}")
        for error in self.errors:
            lines.append(f"  error: {error}")
        return "\n".join(lines)


def _count_tables(conn: sqlite3.Connection) -> int:
    return conn.execute(
        "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchone()[0]


def _integrity(conn: sqlite3.Connection) -> str:
    rows = conn.execute("PRAGMA integrity_check").fetchall()
    messages = [row[0] for row in rows]
    return "ok" if messages == ["ok"] else "; ".join(messages)[:500]


def pre_backup_checklist(source: str | Path, destination_dir: str | Path | None = None) -> list[ChecklistItem]:
    """Return the pre-backup checklist for *source*.

    Items marked ``fatal=True`` must pass before a backup is attempted; the
    others (e.g. leftover WAL files) are reported as warnings.
    """
    source = Path(source)
    items: list[ChecklistItem] = []

    exists = source.exists()
    items.append(ChecklistItem("source file exists", exists, str(source)))
    if not exists:
        return items

    is_file = source.is_file()
    items.append(ChecklistItem("source is a regular file", is_file))
    if not is_file:
        return items

    size = source.stat().st_size
    items.append(ChecklistItem("source is not empty", size > 0, f"{size} bytes"))

    header_ok = False
    try:
        with source.open("rb") as handle:
            header_ok = handle.read(len(_SQLITE_MAGIC)) == _SQLITE_MAGIC
    except OSError as exc:
        items.append(ChecklistItem("source is readable", False, str(exc)))
        return items
    items.append(ChecklistItem("source has a SQLite header", header_ok))

    try:
        conn = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
        try:
            integrity = _integrity(conn)
            tables = _count_tables(conn)
        finally:
            conn.close()
        items.append(ChecklistItem("source opens read-only", True))
        items.append(ChecklistItem("integrity_check passes", integrity == "ok", integrity))
        items.append(ChecklistItem("source has tables", tables > 0, f"{tables} table(s)"))
    except sqlite3.Error as exc:
        items.append(ChecklistItem("source opens read-only", False, str(exc)))
        return items

    sidecars = [
        suffix
        for suffix in _SIDECAR_SUFFIXES
        if Path(str(source) + suffix).exists()
    ]
    items.append(
        ChecklistItem(
            "no active -wal/-journal files",
            not sidecars,
            "found " + ", ".join(sidecars) if sidecars else "",
            fatal=False,
        )
    )

    if destination_dir is not None:
        dest = Path(destination_dir)
        try:
            dest.mkdir(parents=True, exist_ok=True)
            free = shutil.disk_usage(dest).free
            needed = max(size * 2, 1024 * 1024)
            items.append(
                ChecklistItem(
                    "destination has free space",
                    free > needed,
                    f"{free // (1024 * 1024)} MiB free, ~{needed // (1024 * 1024)} MiB needed",
                )
            )
        except OSError as exc:
            items.append(ChecklistItem("destination is usable", False, str(exc)))

    return items


def create_backup(source: str | Path, destination: str | Path) -> BackupReport:
    """Copy *source* to *destination* with the SQLite backup API and verify it."""
    source = Path(source)
    destination = Path(destination)
    report = BackupReport(source=str(source), destination=str(destination))
    report.checklist = pre_backup_checklist(source, destination.parent)

    failed = [item for item in report.checklist if not item.ok and item.fatal]
    if failed:
        report.errors.extend(f"{item.name}: {item.detail or 'failed'}" for item in failed)
        return report

    if destination.exists():
        report.errors.append(f"destination already exists: {destination}")
        return report

    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
        dst_conn = sqlite3.connect(str(destination))
        src_conn.backup(dst_conn)
        report.copied = True
        report.source_integrity = _integrity(src_conn)
        report.source_tables = _count_tables(src_conn)
        report.destination_integrity = _integrity(dst_conn)
        report.destination_tables = _count_tables(dst_conn)
    except sqlite3.Error as exc:
        report.errors.append(f"backup failed: {exc}")
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    if report.copied:
        report.verified = (
            report.destination_integrity == "ok"
            and report.source_tables == report.destination_tables
        )
        if not report.verified:
            report.errors.append("backup verification failed (integrity or table count mismatch)")
    return report


def verify_backup(source: str | Path, destination: str | Path) -> BackupReport:
    """Re-verify an existing backup copy against its source."""
    report = BackupReport(source=str(source), destination=str(destination))
    destination = Path(destination)
    if not destination.exists():
        report.errors.append(f"backup not found: {destination}")
        return report
    try:
        for path, attr in ((Path(source), "source"), (destination, "destination")):
            conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                setattr(report, f"{attr}_integrity", _integrity(conn))
                setattr(report, f"{attr}_tables", _count_tables(conn))
            finally:
                conn.close()
    except sqlite3.Error as exc:
        report.errors.append(f"cannot open database: {exc}")
        return report

    report.verified = (
        report.source_integrity == "ok"
        and report.destination_integrity == "ok"
        and report.source_tables == report.destination_tables
    )
    if not report.verified:
        report.errors.append("verification failed (integrity or table count mismatch)")
    return report


def _timestamped_name(source: Path) -> str:
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{source.stem}-{stamp}.backup{source.suffix or '.sqlite'}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dbutil.backup_check",
        description="Pre-backup checklist + safe SQLite backup with verification.",
    )
    parser.add_argument("database", help="source SQLite database")
    parser.add_argument(
        "destination",
        nargs="?",
        help="backup file (or directory when it ends with a separator)",
    )
    parser.add_argument("--check", action="store_true", help="only run the checklist")
    parser.add_argument("--verify-only", action="store_true", help="verify an existing backup")
    parser.add_argument("--json", action="store_true", help="emit a JSON report")
    parser.add_argument("--force", action="store_true", help="overwrite an existing backup")
    args = parser.parse_args(argv)

    source = Path(args.database)

    if args.check:
        items = pre_backup_checklist(source, Path(args.destination).parent if args.destination else None)
        ok = all(item.ok or not item.fatal for item in items)
        for item in items:
            state = "ok  " if item.ok else ("FAIL" if item.fatal else "warn")
            print(f"[{state}] {item.name}" + (f": {item.detail}" if item.detail else ""))
        print(f"\nchecklist: {'PASS' if ok else 'FAIL'} ({len(items)} checks)")
        return 0 if ok else 1

    destination = Path(args.destination) if args.destination else Path(_timestamped_name(source))
    if args.destination and (args.destination.endswith(("/", "\\")) or destination.is_dir()):
        destination = destination / _timestamped_name(source)

    if args.force and destination.exists():
        destination.unlink()

    if args.verify_only:
        report = verify_backup(source, destination)
    else:
        report = create_backup(source, destination)

    print(report.to_json() if args.json else report.render())
    return 0 if report.ok and report.verified else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

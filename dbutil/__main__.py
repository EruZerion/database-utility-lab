"""Executable entry point: ``python -m dbutil <module> ...``."""

from __future__ import annotations

import argparse
import importlib
import sys

MODULES = {
    "sql_format": "Format SQL (uppercase keywords, indent clauses)",
    "schema_docs": "Introspect a SQLite schema and export Markdown",
    "conn_check": "Check a SQLite file is openable/readable/writable/intact",
    "csv_to_sql": "Convert CSV to CREATE TABLE + parameterized INSERTs",
    "validate": "Validate CSV rows against rules",
    "backup_check": "Pre-backup checklist and verified SQLite backups",
}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(
        prog="python -m dbutil",
        description="Database utility toolkit. Run a subcommand with -h for its options.",
    )
    parser.add_argument("module", nargs="?", choices=sorted(MODULES), help="module to run")
    parser.add_argument("args", nargs=argparse.REMAINDER, help="arguments for the module")
    if not argv or argv[0] in {"-h", "--help"}:
        parser.parse_args(["--help"])
        return 0
    namespace = parser.parse_args([argv[0]])
    module = importlib.import_module(f"dbutil.{namespace.module}")
    return module.main(argv[1:])


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

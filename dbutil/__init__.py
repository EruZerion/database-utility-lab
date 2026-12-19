"""dbutil -- a small, dependency-free SQLite / data utility toolkit.

Modules
-------
sql_format     SQL formatter (uppercase keywords, indent, preserve literals)
schema_docs    SQLite schema introspection and Markdown export
conn_check     open/read/write/integrity checks for a SQLite file
csv_to_sql     CSV -> CREATE TABLE + parameterized batched INSERTs
validate       row validators with structured per-row errors
backup_check   pre-backup checklist and verified backups
"""

__version__ = "1.0.0"
__author__ = "EruZerion"

__all__ = ["__version__"]

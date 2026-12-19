"""dbutil.schema_docs -- introspect a SQLite schema and export Markdown docs.

Reads tables, columns, primary/foreign keys and indexes through
``sqlite_master`` and the ``PRAGMA`` functions, then renders Markdown (or
plain text) documentation.

Usage::

    python -m dbutil.schema_docs demo.db
    python -m dbutil.schema_docs demo.db --title "Shop DB" -o SCHEMA.md
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "Column",
    "ForeignKey",
    "Index",
    "Table",
    "Schema",
    "introspect",
    "to_markdown",
    "main",
]


@dataclass
class Column:
    name: str
    type: str
    notnull: bool
    default: object
    pk: int

    @property
    def nullable(self) -> bool:
        return not self.notnull and not self.pk


@dataclass
class ForeignKey:
    column: str
    ref_table: str
    ref_column: str | None
    on_delete: str = ""
    on_update: str = ""


@dataclass
class Index:
    name: str
    unique: bool
    origin: str
    columns: list[str] = field(default_factory=list)


@dataclass
class Table:
    name: str
    kind: str
    sql: str
    columns: list[Column] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    indexes: list[Index] = field(default_factory=list)

    @property
    def primary_key(self) -> list[str]:
        # PRAGMA table_info reports pk as 1-based position within the key.
        return [c.name for c in sorted(self.columns, key=lambda c: c.pk) if c.pk]


@dataclass
class Schema:
    source: str
    tables: list[Table] = field(default_factory=list)

    def table(self, name: str) -> Table:
        for table in self.tables:
            if table.name == name:
                return table
        raise KeyError(name)


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def introspect(conn: sqlite3.Connection, source: str = ":memory:") -> Schema:
    """Return a :class:`Schema` describing every user table/view in *conn*."""
    rows = conn.execute(
        "SELECT name, type, sql FROM sqlite_master "
        "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
        "ORDER BY name"
    ).fetchall()

    schema = Schema(source=source)
    for name, kind, sql in rows:
        table = Table(name=name, kind=kind, sql=sql or "")
        if kind == "table":
            for cid, col_name, col_type, notnull, default, pk in conn.execute(
                f"PRAGMA table_info({_quote(name)})"
            ):
                table.columns.append(
                    Column(
                        name=col_name,
                        type=col_type or "",
                        notnull=bool(notnull),
                        default=default,
                        pk=pk or 0,
                    )
                )
            for row in conn.execute(f"PRAGMA foreign_key_list({_quote(name)})"):
                # id, seq, table, from, to, on_update, on_delete, match
                table.foreign_keys.append(
                    ForeignKey(
                        column=row[3],
                        ref_table=row[2],
                        ref_column=row[4],
                        on_delete=row[6] or "",
                        on_update=row[5] or "",
                    )
                )
        for index_row in conn.execute(f"PRAGMA index_list({_quote(name)})"):
            # seq, name, unique, origin, partial
            index_name, unique, origin = index_row[1], bool(index_row[2]), index_row[3]
            columns = [
                info[2] for info in conn.execute(f"PRAGMA index_info({_quote(index_name)})")
            ]
            table.indexes.append(
                Index(name=index_name, unique=unique, origin=origin, columns=columns)
            )
        schema.tables.append(table)
    return schema


def _md_escape(text: object) -> str:
    if text is None:
        return ""
    return str(text).replace("|", "\\|").replace("\n", " ")


def to_markdown(schema: Schema, title: str | None = None) -> str:
    """Render *schema* as a Markdown document."""
    lines: list[str] = []
    lines.append(f"# {title or 'Database schema'}")
    lines.append("")
    lines.append(f"Source: `{schema.source}`")
    lines.append("")
    lines.append(f"Objects: **{len(schema.tables)}**")
    lines.append("")
    lines.append("## Contents")
    lines.append("")
    for table in schema.tables:
        label = "table" if table.kind == "table" else "view"
        lines.append(f"- [`{table.name}`](#{table.name.lower()}) ({label})")
    lines.append("")

    for table in schema.tables:
        lines.append(f"## {table.name}")
        lines.append("")
        if table.kind != "table":
            lines.append("View definition:")
            lines.append("")
            lines.append("```sql")
            lines.append(table.sql.strip())
            lines.append("```")
            lines.append("")
            continue

        if table.primary_key:
            lines.append(f"Primary key: `{', '.join(table.primary_key)}`")
            lines.append("")
        lines.append("| Column | Type | Nullable | Default | PK |")
        lines.append("| --- | --- | :---: | --- | :---: |")
        for column in table.columns:
            lines.append(
                "| `{name}` | {type} | {nullable} | {default} | {pk} |".format(
                    name=_md_escape(column.name),
                    type=_md_escape(column.type) or "(none)",
                    nullable="yes" if column.nullable else "no",
                    default=(
                        f"`{_md_escape(column.default)}`" if column.default is not None else ""
                    ),
                    pk="yes" if column.pk else "",
                )
            )
        lines.append("")

        if table.foreign_keys:
            lines.append("**Foreign keys**")
            lines.append("")
            lines.append("| Column | References | On delete | On update |")
            lines.append("| --- | --- | --- | --- |")
            for fk in table.foreign_keys:
                target = f"{fk.ref_table}.{fk.ref_column or '(pk)'}"
                lines.append(
                    f"| `{fk.column}` | `{target}` | {fk.on_delete or '-'} | {fk.on_update or '-'} |"
                )
            lines.append("")

        if table.indexes:
            lines.append("**Indexes**")
            lines.append("")
            lines.append("| Name | Columns | Unique | Origin |")
            lines.append("| --- | --- | :---: | --- |")
            for index in table.indexes:
                cols = ", ".join(f"`{c}`" for c in index.columns if c is not None) or "-"
                lines.append(
                    f"| `{index.name}` | {cols} | {'yes' if index.unique else 'no'} | {index.origin} |"
                )
            lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dbutil.schema_docs",
        description="Introspect a SQLite database and export Markdown schema docs.",
    )
    parser.add_argument("database", help="path to the SQLite database file")
    parser.add_argument("-o", "--output", help="write Markdown to this file (default: stdout)")
    parser.add_argument("--title", default=None, help="document title")
    args = parser.parse_args(argv)

    path = Path(args.database)
    if not path.exists():
        print(f"error: database not found: {path}", file=sys.stderr)
        return 2
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        print(f"error: cannot open database: {exc}", file=sys.stderr)
        return 2
    try:
        schema = introspect(conn, source=path.name)
    except sqlite3.Error as exc:
        print(f"error: cannot read schema: {exc}", file=sys.stderr)
        return 2
    finally:
        conn.close()

    markdown = to_markdown(schema, title=args.title)
    if args.output:
        Path(args.output).write_text(markdown, encoding="utf-8")
        print(f"wrote {len(schema.tables)} object(s) to {args.output}", file=sys.stderr)
    else:
        sys.stdout.write(markdown)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

"""dbutil.sql_format -- a dependency-free SQL formatter.

Uppercases SQL keywords, breaks statements into indented clauses and keeps
string literals, quoted identifiers and comments byte-for-byte intact.

Usage::

    python -m dbutil.sql_format query.sql --indent 2
    cat query.sql | python -m dbutil.sql_format
"""

from __future__ import annotations

import argparse
import re
import sys
from typing import Iterator

__all__ = ["KEYWORDS", "tokenize", "format_sql", "main"]

KEYWORDS = frozenset(
    """
    SELECT FROM WHERE GROUP BY ORDER HAVING LIMIT OFFSET UNION ALL EXCEPT INTERSECT
    INSERT INTO VALUES UPDATE SET DELETE RETURNING CREATE TABLE INDEX UNIQUE VIEW
    IF EXISTS ALTER ADD COLUMN DROP PRIMARY KEY FOREIGN REFERENCES CONSTRAINT
    DEFAULT NULL AND OR IN IS NOT LIKE GLOB BETWEEN CASE WHEN THEN ELSE END AS
    DISTINCT JOIN LEFT RIGHT INNER OUTER FULL CROSS ON USING ASC DESC
    INTEGER TEXT REAL BLOB NUMERIC VARCHAR CHAR BOOLEAN DATE TIMESTAMP
    AUTOINCREMENT WITH RECURSIVE BEGIN COMMIT ROLLBACK TRANSACTION PRAGMA
    ATTACH DETACH VACUUM ANALYZE CHECK COLLATE CAST ESCAPE WINDOW OVER PARTITION
    ROWS RANGE PRECEDING FOLLOWING UNBOUNDED CURRENT ROW
    """.split()
)

#: Keywords that start a new top-level clause (they get their own line).
BREAK_BEFORE = frozenset(
    """
    SELECT FROM WHERE GROUP ORDER HAVING LIMIT OFFSET UNION EXCEPT INTERSECT
    VALUES SET RETURNING JOIN LEFT RIGHT INNER OUTER FULL CROSS ON
    """.split()
)

#: Keywords that belong on the same line as a preceding clause keyword
#: (``GROUP BY``, ``LEFT JOIN``, ``UNION ALL`` ...).
PHRASE_CONTINUATIONS = frozenset(
    """
    BY JOIN INTO ALL OUTER FROM KEY TABLE INDEX VIEW EXISTS RECURSIVE
    """.split()
)

_TOKEN_RE = re.compile(
    r"""
      (?P<ws>\s+)
    | (?P<line_comment>--[^\n]*)
    | (?P<block_comment>/\*.*?\*/)
    | (?P<string>'(?:[^']|'')*')
    | (?P<quoted>"(?:[^"]|"")*"|`(?:[^`]|``)*`|\[[^\]]*\])
    | (?P<number>\d+\.\d+|\d+)
    | (?P<word>[A-Za-z_][A-Za-z0-9_$]*)
    | (?P<op><=|>=|<>|!=|\|\||::|[=<>+\-*/%])
    | (?P<punct>[(),;.])
    | (?P<other>.)
    """,
    re.S | re.X,
)


def tokenize(sql: str) -> Iterator[tuple[str, str, bool]]:
    """Yield ``(kind, text, had_leading_whitespace)`` tokens from *sql*.

    Whitespace itself is dropped, but each token remembers whether it was
    preceded by whitespace in the original text so the formatter can keep
    the author's intent around parentheses (``count(*)`` vs ``IN (1, 2)``).
    """
    pending_ws = False
    for match in _TOKEN_RE.finditer(sql):
        kind = match.lastgroup or "other"
        text = match.group()
        if kind == "ws":
            pending_ws = True
            continue
        yield kind, text, pending_ws
        pending_ws = False


class _Writer:
    """Small line-oriented writer that knows about indentation."""

    def __init__(self, indent: str) -> None:
        self.indent = indent
        self.lines: list[str] = []
        self.cur = ""
        self.depth = 0

    def at_line_start(self) -> bool:
        return not self.cur.strip()

    def add(self, text: str, space: bool = True) -> None:
        if self.at_line_start():
            self.cur += text
        elif space:
            self.cur += " " + text
        else:
            self.cur += text

    def newline(self, level: int = 0) -> None:
        if self.cur.strip():
            self.lines.append(self.cur.rstrip())
        self.cur = self.indent * level

    def finish(self) -> str:
        if self.cur.strip():
            self.lines.append(self.cur.rstrip())
        self.cur = ""
        return "\n".join(self.lines)


def format_sql(sql: str, indent: str = "    ") -> str:
    """Return *sql* formatted with uppercase keywords and clause indentation.

    ``indent`` is the string used for one indentation level (default four
    spaces).  String literals, quoted identifiers and comments are preserved
    exactly as written.
    """
    if indent is None:
        indent = "    "
    tokens = list(tokenize(sql))
    writer = _Writer(indent)
    prev_kind: str | None = None
    prev_text: str | None = None
    prev_kw: str | None = None
    glue_next = False
    unary_preceders = {
        None, "(", ",", "=", "<", ">", "<=", ">=", "<>", "!=", "+", "-", "*", "/", "%",
        "AND", "OR", "WHERE", "VALUES", "SET", "BETWEEN", "IN", "SELECT", "ON", "THEN",
    }

    for position, (kind, text, had_ws) in enumerate(tokens):
        glue, glue_next = glue_next, False

        if kind == "line_comment":
            if writer.at_line_start():
                writer.cur += text
            else:
                writer.cur += " " + text
            writer.lines.append(writer.cur.rstrip())
            writer.cur = indent
            prev_kind, prev_text, prev_kw = kind, text, None
            continue

        if kind == "block_comment":
            if writer.at_line_start():
                writer.cur += text
            else:
                writer.cur += " " + text
            if "\n" in text:
                writer.lines.append(writer.cur.rstrip())
                writer.cur = indent
            prev_kind, prev_text, prev_kw = kind, text, None
            continue

        if kind == "punct":
            if text == "(":
                writer.add("(", space=had_ws)
                writer.depth += 1
            elif text == ")":
                writer.depth = max(0, writer.depth - 1)
                writer.add(")", space=False)
            elif text == ",":
                writer.add(",", space=False)
                if writer.depth == 0:
                    writer.newline(1)
            elif text == ";":
                writer.add(";", space=False)
                writer.newline(0)
                prev_kind, prev_text, prev_kw = None, ";", None
                continue
            else:  # "."
                writer.add(".", space=False)
            prev_kind, prev_text, prev_kw = kind, text, None
            continue

        if kind == "word" and text.upper() in KEYWORDS:
            keyword = text.upper()
            if keyword in ("AND", "OR") and writer.depth == 0:
                writer.newline(1)
                writer.add(keyword)
            elif (
                keyword in BREAK_BEFORE
                and writer.depth == 0
                and prev_kind is not None
                and prev_kw not in PHRASE_CONTINUATIONS
                and prev_kw not in {"LEFT", "RIGHT", "INNER", "OUTER", "FULL", "CROSS"}
            ):
                writer.newline(0)
                writer.add(keyword)
                # SELECT introduces a column list: put it on the next line.
                # Other clauses read better with their first item inline.
                if keyword == "SELECT":
                    writer.newline(1)
            else:
                space = prev_text not in ("(", ".") if prev_text else True
                writer.add(keyword, space=space)
            prev_kind, prev_text, prev_kw = kind, keyword, keyword
            continue

        if kind == "op":
            unary = text in ("-", "+") and prev_text in unary_preceders
            writer.add(text, space=not glue and prev_text not in ("(", "."))
            glue_next = unary
        elif kind == "other":
            writer.add(text, space=False)
        else:
            space = False if glue else prev_text not in ("(", ".", "?")
            writer.add(text, space=space)
        prev_kind, prev_text = kind, text
        prev_kw = None

    return writer.finish()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m dbutil.sql_format",
        description="Format SQL: uppercase keywords, indent clauses, preserve literals.",
    )
    parser.add_argument("file", nargs="?", help="SQL file (reads stdin when omitted)")
    parser.add_argument("--indent", type=int, default=4, help="indent width in spaces (default: 4)")
    parser.add_argument("--indent-str", default=None, help="exact indent string, e.g. '\\t'")
    parser.add_argument("--in-place", action="store_true", help="rewrite the file in place")
    args = parser.parse_args(argv)

    indent = args.indent_str if args.indent_str is not None else " " * args.indent
    if args.file:
        with open(args.file, encoding="utf-8") as handle:
            source = handle.read()
    else:
        source = sys.stdin.read()

    formatted = format_sql(source, indent=indent)

    if args.in_place:
        if not args.file:
            parser.error("--in-place requires a file argument")
        with open(args.file, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(formatted + "\n")
        return 0

    sys.stdout.write(formatted + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

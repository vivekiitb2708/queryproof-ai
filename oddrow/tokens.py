"""A small SQL tokenizer: enough to find literals and a top-level ORDER BY."""
from __future__ import annotations

import re

_TOKEN = re.compile(r"""
    (?P<space>\s+|--[^\n]*|/\*.*?(?:\*/|\Z))
  | (?P<string>'(?:[^']|'')*')
  | (?P<name>"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]|[^\W\d][\w$]*)
  | (?P<parameter>\$\d+)
  | (?P<number>\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)
  | (?P<symbol>.)
""", re.S | re.X)

_CLOCK_FUNCTIONS = {"DATE", "TIME", "DATETIME", "JULIANDAY", "UNIXEPOCH", "STRFTIME"}


def tokens(sql: str) -> list[tuple[str, str]]:
    """Return (kind, text) without spaces and comments. Bare words are upper case."""
    found = []
    for match in _TOKEN.finditer(sql):
        kind, text = match.lastgroup, match.group()
        if kind == "string":
            text = text[1:-1].replace("''", "'")
        elif kind == "name" and text[0] not in "\"`[":
            text = text.upper()
        if kind != "space":
            found.append((kind, text))
    return found


def has_top_level_order(sql: str) -> bool:
    depth, previous = 0, ""
    for kind, text in tokens(sql):
        if kind == "symbol":
            depth += (text == "(") - (text == ")")
        elif depth == 0 and kind == "name" and text == "BY" and previous == "ORDER":
            return True
        previous = text if kind == "name" else ""
    return False


def highest_parameter(sql: str) -> int:
    """The n of the highest $n in a query, or 0."""
    return max((int(text[1:]) for kind, text in tokens(sql) if kind == "parameter"), default=0)


def reads_a_table(sql: str) -> bool:
    return ("name", "FROM") in tokens(sql)


def uses_current_time(sql: str) -> bool:
    """True if the answer depends on when the query runs."""
    found = tokens(sql)
    for i, (kind, text) in enumerate(found):
        if kind == "name" and text in ("CURRENT_DATE", "CURRENT_TIME", "CURRENT_TIMESTAMP"):
            return True
        if kind == "string" and text.strip().lower() == "now":
            return True
        if kind == "name" and text in _CLOCK_FUNCTIONS and [t for _, t in found[i + 1:i + 3]] == ["(", ")"]:
            return True
    return False


_PG_CLOCK_NAMES = {"LOCALTIME", "LOCALTIMESTAMP", "NOW", "CLOCK_TIMESTAMP", "STATEMENT_TIMESTAMP",
                   "TRANSACTION_TIMESTAMP", "TIMEOFDAY", "RANDOM", "RANDOM_NORMAL", "GEN_RANDOM_UUID", "NEXTVAL"}
_PG_KEYWORDS = {"LOCALTIME", "LOCALTIMESTAMP"}


def uses_current_time_postgres(sql: str) -> bool:
    """The same question for PostgreSQL, which also has random values and words like 'today'."""
    found = tokens(sql)
    for i, (kind, text) in enumerate(found):
        if kind == "string" and text.strip().lower() in ("today", "tomorrow", "yesterday"):
            return True
        if kind == "name" and text in _PG_CLOCK_NAMES and (
                text in _PG_KEYWORDS or found[i + 1:i + 2] == [("symbol", "(")]):
            return True
    return uses_current_time(sql)

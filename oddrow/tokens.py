"""A small SQL tokenizer: enough to find literals and a top-level ORDER BY."""
from __future__ import annotations

import re

_TOKEN = re.compile(r"""
    (?P<space>\s+|--[^\n]*|/\*.*?(?:\*/|\Z))
  | (?P<string>'(?:[^']|'')*')
  | (?P<name>"(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\]|[^\W\d]\w*)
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

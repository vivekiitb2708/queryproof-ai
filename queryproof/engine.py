"""Read-only bounded execution; finite fixture agreement is not a proof."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass, asdict
import math
import sqlite3
import time
from typing import Any
from .fixtures import FIXTURES, TABLES, make_db

MAX_SQL = 12_000
MAX_ROWS = 1_000
MAX_STEPS = 100_000
# Deliberately small allowlist. No I/O, random(), current time, extensions.
FUNCTIONS = frozenset({"count", "sum", "avg", "min", "max", "total",
    "coalesce", "ifnull", "nullif", "abs", "round", "lower", "upper",
    "length", "substr", "substring", "trim", "ltrim", "rtrim", "replace",
    "typeof", "like", "glob", "instr", "row_number", "rank", "dense_rank",
    "lag", "lead"})

@dataclass
class QueryResult:
    status: str
    columns: list[str]
    rows: list[list[Any]]
    detail: str = ""

class ResourceLimit(Exception):
    pass

def _run(sql: str, fixture: str) -> QueryResult:
    if not isinstance(sql, str) or not sql.strip() or len(sql) > MAX_SQL:
        return QueryResult("INVALID", [], [], "SQL must be nonempty and at most 12,000 characters.")
    db = make_db(fixture)
    denied: list[str] = []
    limit_hit = False
    steps = 0
    deadline = time.monotonic() + 0.5
    def authorize(action, arg1, arg2, database, source):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            table, column = (arg1 or "").lower(), (arg2 or "").lower()
            if table in TABLES and ((database == "main" and column in TABLES[table]) or (arg2 == "" and database in (None, "main"))):
                return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in FUNCTIONS:
            return sqlite3.SQLITE_OK
        denied.append(f"Operation or resource denied: {arg1 or ''} {arg2 or ''}".strip())
        return sqlite3.SQLITE_DENY
    def progress():
        nonlocal steps, limit_hit
        steps += 100
        limit_hit = steps >= MAX_STEPS or time.monotonic() > deadline
        return int(limit_hit)
    try:
        db.execute("PRAGMA query_only = ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 100_000)
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL * 4)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 64)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 50)
        db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 20)
        db.set_authorizer(authorize)
        db.set_progress_handler(progress, 100)
        cur = db.execute(sql)
        if cur.description is None:
            return QueryResult("UNSAFE", [], [], "No tabular result.")
        rows = []
        result_bytes = 0
        for row in cur:
            if limit_hit or time.monotonic() > deadline or len(rows) >= MAX_ROWS:
                raise ResourceLimit()
            if any(isinstance(x, bytes) or (isinstance(x, float) and not math.isfinite(x)) for x in row):
                return QueryResult("INVALID", [], [], "Binary and nonfinite values are unsupported.")
            result_bytes += sum(len(x.encode("utf-8")) if isinstance(x, str) else 16 for x in row)
            if result_bytes > 1_000_000:
                raise ResourceLimit()
            rows.append(list(row))
        return QueryResult("OK", [c[0] for c in cur.description], rows)
    except ResourceLimit:
        return QueryResult("LIMIT", [], [], "Row or time budget exceeded.")
    except (sqlite3.Error, UnicodeError, ValueError) as exc:
        status = "UNSAFE" if denied else "LIMIT" if limit_hit else "INVALID"
        return QueryResult(status, [], [], denied[0] if denied else str(exc)[:300])
    finally:
        db.close()

def _cell(value):
    # Treat equal numeric int/float values as equal, but keep strings and NULL distinct.
    return ("null", None) if value is None else ("number", value) if isinstance(value, (int, float)) else ("text", value)

def _equivalent(candidate: QueryResult, reference: QueryResult, ordered: bool, match_columns: bool) -> bool:
    if len(candidate.columns) != len(reference.columns):
        return False
    if match_columns and candidate.columns != reference.columns:
        return False
    left = [tuple(map(_cell, row)) for row in candidate.rows]
    right = [tuple(map(_cell, row)) for row in reference.rows]
    return left == right if ordered else Counter(left) == Counter(right)

def verify(candidate: str, reference: str, *, ordered: bool = False,
           match_columns: bool = False) -> dict:
    """Compare generated SQL with a trusted reference across fixed fixtures.
    An agreement verdict is evidence, not formal semantic equivalence."""
    evidence = []
    for fixture in FIXTURES:
        r = _run(reference, fixture)
        if r.status != "OK":
            return {"verdict": "REFERENCE_ERROR", "fixtures_passed": 0,
                "fixtures_total": len(FIXTURES), "evidence": [],
                "detail": f"Reference failed on {fixture}: {r.status}: {r.detail}"}
        c = _run(candidate, fixture)
        equal = c.status == "OK" and _equivalent(c, r, ordered, match_columns)
        evidence.append({"fixture": fixture, "matches": equal, "candidate": asdict(c),
                         "reference": asdict(r)})
    states = {e["candidate"]["status"] for e in evidence}
    verdict = ("UNSAFE" if "UNSAFE" in states else "LIMIT" if "LIMIT" in states else
               "INVALID" if "INVALID" in states else
               "AGREEMENT" if all(e["matches"] for e in evidence) else "MISMATCH")
    return {"verdict": verdict, "fixtures_passed": sum(e["matches"] for e in evidence),
            "fixtures_total": len(evidence), "evidence": evidence,
            "detail": "Finite synthetic-fixture comparison; not a formal proof or production security boundary."}

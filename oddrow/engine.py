"""Read-only bounded execution; finite fixture agreement is not a proof."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass, asdict
import math
import sqlite3
import time
from typing import Any
from .fixtures import PROFILES, TABLES, make_db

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

def _run(sql: str, fixture: str, *, factory=make_db, table_policy=TABLES, explain=False,
         functions=FUNCTIONS, on_deny=None, parameters=(), max_columns=64) -> QueryResult:
    if not isinstance(sql, str) or not sql.strip() or len(sql) > MAX_SQL:
        return QueryResult("INVALID", [], [], "SQL must be nonempty and at most 12,000 characters.")
    db = factory(fixture)
    denied: list[str] = []
    limit_hit = False
    steps = 0
    deadline = time.monotonic() + 2.0
    def authorize(action, arg1, arg2, database, source):
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            table, column = (arg1 or "").lower(), (arg2 or "").lower()
            if table in table_policy and table_policy[table] and ((database == "main" and column in table_policy[table]) or (arg2 == "" and database in (None, "main"))):
                return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in functions:
            return sqlite3.SQLITE_OK
        if on_deny:
            on_deny(action, arg1, arg2)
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
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, max_columns)
        db.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 50)
        db.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 20)
        db.set_authorizer(authorize)
        db.set_progress_handler(progress, 100)
        cur = db.execute(("EXPLAIN QUERY PLAN " if explain else "") + sql, parameters)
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
    if isinstance(value, dict) and "$decimal" in value:
        return ("decimal",value["$decimal"])
    if isinstance(value,bool):
        return ("boolean",value)
    return ("null", None) if value is None else ("number", value) if isinstance(value, (int, float)) else ("text", value)

def _equivalent(candidate: QueryResult, reference: QueryResult, ordered: bool, match_columns: bool) -> bool:
    if len(candidate.columns) != len(reference.columns):
        return False
    if match_columns and candidate.columns != reference.columns:
        return False
    left = [tuple(map(_cell, row)) for row in candidate.rows]
    right = [tuple(map(_cell, row)) for row in reference.rows]
    return left == right if ordered else Counter(left) == Counter(right)

def _difference(candidate: QueryResult, reference: QueryResult, ordered: bool,
                match_columns: bool, max_preview: int = 6) -> dict:
    """Return diagnostic evidence, with bounded preview and exact counts."""
    if candidate.status != "OK":
        return {"kind": "execution", "status": candidate.status, "detail": candidate.detail}
    if len(candidate.columns) != len(reference.columns):
        return {"kind": "column_count", "candidate": len(candidate.columns),
                "reference": len(reference.columns)}
    if match_columns and candidate.columns != reference.columns:
        return {"kind": "column_names", "candidate": candidate.columns,
                "reference": reference.columns}
    left = [tuple(map(_cell, row)) for row in candidate.rows]
    right = [tuple(map(_cell, row)) for row in reference.rows]
    a, b = Counter(left), Counter(right)
    extra, missing = a - b, b - a
    def preview(bag):
        return [{"row": [{"$decimal":item[1]} if item[0]=="decimal" else item[1] for item in key], "multiplicity": count}
                for key, count in list(bag.items())[:max_preview]]
    if extra or missing:
        return {"kind": "row_multiplicity", "extra_count": sum(extra.values()),
                "missing_count": sum(missing.values()), "extra": preview(extra),
                "missing": preview(missing)}
    if ordered and left != right:
        i = next(i for i, (a, b) in enumerate(zip(left, right)) if a != b)
        return {"kind": "row_order", "index_0based": i,
                "candidate": candidate.rows[i], "reference": reference.rows[i]}
    return {"kind": "none"}


def verify_on(candidate: str, reference: str, *, fixtures: tuple[str, ...],
              ordered: bool = False, match_columns: bool = False) -> dict:
    """Evaluate a specific nonempty fixture sequence (used by the baseline experiment)."""
    if not fixtures or any(name not in PROFILES["expanded"] for name in fixtures):
        raise ValueError("Unknown or empty fixture sequence")
    return compare_fixtures(candidate, reference, fixtures=fixtures, runner=_run,
                            ordered=ordered, match_columns=match_columns)


def compare_fixtures(candidate, reference, *, fixtures, runner, ordered=False, match_columns=False):
    """Shared typed result comparison, independent of the execution adapter."""
    evidence = []
    for fixture in fixtures:
        r = runner(reference, fixture)
        if r.status != "OK":
            return {"verdict": "REFERENCE_ERROR", "fixtures_passed": 0,
                "fixtures_total": len(fixtures), "evidence": [], "first_divergence": None,
                "detail": f"Reference failed on {fixture}: {r.status}: {r.detail}"}
        c = runner(candidate, fixture)
        equal = c.status == "OK" and _equivalent(c, r, ordered, match_columns)
        evidence.append({"fixture": fixture, "matches": equal, "candidate": asdict(c),
                         "reference": asdict(r),
                         "difference": _difference(c, r, ordered, match_columns)})
    states = {e["candidate"]["status"] for e in evidence}
    verdict = ("UNSAFE" if "UNSAFE" in states else "LIMIT" if "LIMIT" in states else
               "INVALID" if "INVALID" in states else
               "AGREEMENT" if all(e["matches"] for e in evidence) else "MISMATCH")
    first = next(({"fixture": e["fixture"], **e["difference"]}
                  for e in evidence if not e["matches"]), None)
    return {"verdict": verdict, "fixtures_passed": sum(e["matches"] for e in evidence),
            "fixtures_total": len(evidence), "evidence": evidence,
            "first_divergence": first,
            "detail": "Finite synthetic-fixture comparison; not a formal proof or production security boundary."}


def verify(candidate: str, reference: str, *, ordered: bool = False,
           match_columns: bool = False, profile: str = "standard") -> dict:
    """Compare generated SQL with a trusted reference; profile selects synthetic test fixtures."""
    if profile not in PROFILES:
        raise ValueError("profile must be standard or expanded")
    result = verify_on(candidate, reference, fixtures=PROFILES[profile],
                       ordered=ordered, match_columns=match_columns)
    result["profile"] = profile
    return result

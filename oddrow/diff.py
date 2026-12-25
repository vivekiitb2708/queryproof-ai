"""Search for rows on which two queries disagree, and say honestly how it went.

PASS never means the queries are equivalent. It means every generated database gave
the same answer, and that the answer changed from one database to another.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math
import re
import sqlite3
import time

from .engine import FUNCTIONS, QueryResult, _cell, _run
from .generate import Data, find_clues, generate, infer_dates, is_valid, open_database
from .schema import Schema, read_schema
from .tokens import has_top_level_order, reads_a_table, uses_current_time

PASS, FAIL, INCONCLUSIVE, ERROR = "PASS", "FAIL", "INCONCLUSIVE", "ERROR"
EXIT_CODES = {PASS: 0, FAIL: 1, INCONCLUSIVE: 2, ERROR: 3}
SCOPE = ("Tested with generated rows in SQLite. PASS is not proof that the queries are "
         "equivalent, and other databases can behave differently.")

# Pure functions only. group_concat stays out: its result depends on row order.
_FUNCTIONS = FUNCTIONS | {"date", "time", "datetime", "julianday", "strftime", "unixepoch",
    "ceil", "ceiling", "floor", "mod", "sign", "power", "pow", "sqrt", "exp", "ln", "log",
    "iif", "if", "concat", "concat_ws", "unicode", "char", "hex", "printf", "format",
    "first_value", "last_value", "nth_value", "ntile", "percent_rank", "cume_dist"}
_ROUNDING = 1e-9
_SHRINK_SECONDS = 2.0


class _Stop(Exception):
    """The comparison cannot continue; carries the verdict, reason and message."""


@dataclass
class _Pair:
    old: str
    new: str
    schema: Schema
    ordered: bool
    tolerance: float

    def _query(self, sql: str, which: str, data: Data, reverse: bool = False) -> QueryResult:
        denied = []
        result = _run(sql, "", factory=lambda _: open_database(self.schema, data, reverse=reverse),
                      table_policy=self.schema.policy, functions=_FUNCTIONS,
                      on_deny=lambda *what: denied.append(what))
        if result.status == "OK":
            return result
        name = f"The {which} query"
        if denied:
            action, table, function = denied[0]
            if action == sqlite3.SQLITE_FUNCTION:
                raise _Stop(INCONCLUSIVE, "unsupported", f"{name} uses {function}(), which is not supported yet.")
            if action == sqlite3.SQLITE_RECURSIVE:
                raise _Stop(INCONCLUSIVE, "unsupported", f"{name} is recursive, which is not supported yet.")
            if action == sqlite3.SQLITE_READ:
                raise _Stop(ERROR, "not_allowed", f"{name} reads '{table}', which is not in the schema.")
            raise _Stop(ERROR, "not_allowed", f"{name} is not a plain SELECT.")
        if result.status == "UNSAFE":  # It ran, but returned no table.
            raise _Stop(ERROR, "not_allowed", f"{name} is not a plain SELECT.")
        if result.status == "LIMIT":
            raise _Stop(INCONCLUSIVE, "limit", f"{name} reached the time or size limit.")
        if "no such function" in result.detail:
            raise _Stop(INCONCLUSIVE, "unsupported", f"{name} uses a function SQLite does not have: {result.detail}.")
        raise _Stop(ERROR, f"{which}_query_failed", f"{name} does not run in SQLite: {result.detail}")

    def answers(self, data: Data, reverse: bool = False) -> tuple[QueryResult, QueryResult]:
        # The old query goes first, so a broken reference is always reported as one.
        old = self._query(self.old, "old", data, reverse)
        return old, self._query(self.new, "new", data, reverse)

    def same(self, a: QueryResult, b: QueryResult, tolerance: float | None = None) -> bool:
        return _same(a, b, self.ordered, self.tolerance if tolerance is None else tolerance)

    def outcome(self, data: Data) -> tuple[str, QueryResult, QueryResult]:
        """'same', 'different', 'rounding' or 'unstable' for one database."""
        old, new = self.answers(data)
        if self.same(old, new):
            return "same", old, new
        # Ties and LIMIT without a full ORDER BY can legally give several answers.
        # Reading the same rows in the opposite order exposes that.
        old2, new2 = self.answers(data, reverse=True)
        if not (self.same(old, old2, _ROUNDING) and self.same(new, new2, _ROUNDING)):
            return "unstable", old, new
        if self.same(old, new, max(self.tolerance, _ROUNDING)):
            return "rounding", old, new
        return "different", old, new


def _close(a, b, tolerance: float) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b or math.isclose(a, b, rel_tol=tolerance, abs_tol=tolerance)
    return a == b


def _same(a: QueryResult, b: QueryResult, ordered: bool, tolerance: float) -> bool:
    if len(a.columns) != len(b.columns) or len(a.rows) != len(b.rows):
        return False
    left, right = [tuple(map(_cell, r)) for r in a.rows], [tuple(map(_cell, r)) for r in b.rows]
    if left == right or (not ordered and Counter(left) == Counter(right)):
        return True
    if not tolerance:
        return False
    def close(x, y):
        return all(p[0] == q[0] and _close(p[1], q[1], tolerance) for p, q in zip(x, y))
    if ordered:
        return all(map(close, left, right))
    # Match each row to an unused close row. Exact for tolerances smaller than row gaps.
    for row in left:
        match = next((i for i, other in enumerate(right) if close(row, other)), None)
        if match is None:
            return False
        del right[match]
    return True


def _simpler(value):
    if isinstance(value, bool) or value is None:
        return ()
    if isinstance(value, (int, float)):
        return tuple(v for v in (1, 0, 2) if v != value) if value not in (0, 1) else ()
    if re.match(r"\d{4}-\d\d", value):
        return ()  # A changed date is rarely easier to read.
    return ("a",) if value != "a" else ()


def _shrink(pair: _Pair, data: Data, deadline: float) -> Data:
    """Remove rows, then simplify values, while the same kind of difference remains."""
    def keeps(candidate: Data) -> bool:
        if time.monotonic() > deadline or not is_valid(pair.schema, candidate):
            return False
        try:
            return pair.outcome(candidate)[0] == "different"
        except _Stop:
            return False

    changed = True
    while changed and time.monotonic() < deadline:
        changed = False
        for name in reversed(list(data)):  # Children first, so parents can go too.
            for i in reversed(range(len(data[name]))):
                candidate = {**data, name: data[name][:i] + data[name][i + 1:]}
                if keeps(candidate):
                    data, changed = candidate, True
        for name in data:
            for i, row in enumerate(data[name]):
                for j in range(len(row)):
                    for value in _simpler(data[name][i][j]):
                        current = data[name][i]
                        simple = current[:j] + (value,) + current[j + 1:]
                        candidate = {**data, name: data[name][:i] + [simple] + data[name][i + 1:]}
                        if keeps(candidate):
                            data, changed = candidate, True
                            break
    return data


def _describe(old: QueryResult, new: QueryResult) -> str:
    if len(old.columns) != len(new.columns):
        return f"The old query returns {len(old.columns)} column(s) and the new query returns {len(new.columns)}."
    a, b = Counter(tuple(map(_cell, r)) for r in old.rows), Counter(tuple(map(_cell, r)) for r in new.rows)
    missing, extra = sum((a - b).values()), sum((b - a).values())
    if not missing and not extra:
        return "Both queries return the same rows in a different order."
    def count(n):
        return f"{n} row" + ("" if n == 1 else "s")
    if not extra:
        return f"The new query leaves out {count(missing)} that the old query returns."
    if not missing:
        return f"The new query returns {count(extra)} that the old query does not."
    return f"{count(missing)} from the old query and {count(extra)} from the new query do not match."


def diff(old: str, new: str, schema: str | Schema, *, ordered: bool | None = None,
         tolerance: float = 0.0, datasets: int = 200, seed: int = 0,
         time_limit: float = 5.0) -> dict:
    """Compare two SELECT queries on generated data. ``schema`` is CREATE TABLE text.

    ``ordered=None`` means row order matters when the old query has a top-level ORDER BY.
    Raises SchemaError if the schema cannot be used.
    """
    if not isinstance(old, str) or not isinstance(new, str):
        raise ValueError("Both queries must be text")
    if type(datasets) is not int or not 1 <= datasets <= 10_000:
        raise ValueError("datasets must be between 1 and 10,000")
    if not 0 <= tolerance < math.inf or not 0 < time_limit < math.inf:
        raise ValueError("tolerance and time limit must be finite and not negative")
    schema = schema if isinstance(schema, Schema) else read_schema(schema)
    schema, assumptions = infer_dates(schema, old, new)
    pair = _Pair(old, new, schema, has_top_level_order(old) if ordered is None else ordered, tolerance)
    report = {"verdict": "", "reason": "", "message": "", "datasets_requested": datasets,
              "datasets_compared": 0, "datasets_unstable": 0, "seed": seed, "max_rows_per_table": 0,
              "order_checked": pair.ordered, "tolerance": tolerance, "column_names_differ": None,
              "assumptions": assumptions,
              "engine": f"SQLite {sqlite3.sqlite_version}", "counterexample": None, "scope": SCOPE}

    def finish(verdict: str, reason: str, message: str) -> dict:
        report.update(verdict=verdict, reason=reason, message=message)
        return report

    try:
        for sql, which in ((old, "old"), (new, "new")):
            if uses_current_time(sql):
                raise _Stop(INCONCLUSIVE, "unsupported",
                            f"The {which} query depends on the current time, so its answer cannot be repeated.")
        return _search(pair, report, finish, datasets, seed, time.monotonic() + time_limit)
    except _Stop as stop:
        return finish(*stop.args)


def _search(pair: _Pair, report: dict, finish, datasets: int, seed: int, deadline: float) -> dict:
    clues = find_clues(pair.old, pair.new)
    answers_seen = set()
    rounding = False
    for number in range(datasets):
        if time.monotonic() > deadline:
            raise _Stop(INCONCLUSIVE, "limit", f"Time ran out after {number} of {datasets} databases, "
                                               "with no difference found so far.")
        data = generate(pair.schema, clues, seed * 1_000_003 + number)
        kind, old, new = pair.outcome(data)
        report["column_names_differ"] = old.columns != new.columns
        report["max_rows_per_table"] = max(report["max_rows_per_table"], *map(len, data.values()))
        if kind == "different":
            data = _shrink(pair, data, time.monotonic() + _SHRINK_SECONDS)
            kind, old, new = pair.outcome(data)  # Replay on fresh databases.
            if kind != "different":
                raise _Stop(ERROR, "checker_failed", "A difference was found but could not be repeated.")
            report["datasets_compared"] += 1
            report["counterexample"] = {
                "tables": [{"name": t.name, "columns": [c.name for c in t.columns],
                            "rows": [list(r) for r in data[t.name]]} for t in pair.schema.tables],
                "old": {"columns": old.columns, "rows": old.rows},
                "new": {"columns": new.columns, "rows": new.rows}}
            return finish(FAIL, "different", _describe(old, new))
        if kind == "unstable":
            report["datasets_unstable"] += 1
            continue
        rounding = rounding or kind == "rounding"
        report["datasets_compared"] += 1
        answers_seen.add(repr(sorted(map(repr, old.rows))))
    if rounding:
        return finish(INCONCLUSIVE, "rounding", "The answers differ only by tiny decimal rounding. "
                                                "Set a tolerance if that is acceptable.")
    if report["datasets_unstable"]:
        return finish(INCONCLUSIVE, "unstable", "The answers differed only where the SQL leaves row order open, "
                      "such as ties or LIMIT without a complete ORDER BY.")
    if len(answers_seen) < 2 and reads_a_table(pair.old + " " + pair.new):
        return finish(INCONCLUSIVE, "not_tested", "Both queries gave the same answer every time, whatever "
                      "the data, so the comparison tested nothing.")
    return finish(PASS, "no_difference_found",
                  f"No difference found in {report['datasets_compared']} generated databases.")

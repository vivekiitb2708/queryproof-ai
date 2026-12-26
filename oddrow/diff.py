"""Search for rows on which two queries disagree, and say honestly how it went.

PASS never means the queries are equivalent. It means every generated database gave
the same answer, and that the answer changed from one database to another.
"""
from __future__ import annotations

from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass, replace
from decimal import Decimal
import math
import re
import time

from .engine import QueryResult, _cell
from .engines import DATA_ERROR, ERROR, FAIL, INCONCLUSIVE, PASS, SqliteEngine, Stop
from .generate import PARAMETERS, Clues, Data, Typed, find_clues, infer_dates, limit_to_needed
from .schema import Schema, read_schema
from .tokens import has_top_level_order, reads_a_table

EXIT_CODES = {PASS: 0, FAIL: 1, INCONCLUSIVE: 2, ERROR: 3}
ENGINES = ("sqlite", "postgres")
_ROUNDING = 1e-9
_PATIENCE = 4


@dataclass
class _Pair:
    old: str
    new: str
    engine: object
    ordered: bool
    tolerance: float

    def answers(self, data: Data, layout: int = 0) -> tuple[QueryResult, QueryResult]:
        # The old query goes first, so a broken reference is always reported as one.
        old = self.engine.query(self.old, "old", data, layout)
        return old, self.engine.query(self.new, "new", data, layout)

    def same(self, a: QueryResult, b: QueryResult, tolerance: float | None = None) -> bool:
        return _same(a, b, self.ordered, self.tolerance if tolerance is None else tolerance)

    def outcome(self, data: Data, thorough: bool = False) -> tuple[str, QueryResult, QueryResult]:
        """'same', 'different', 'rounding', 'unstable' or 'failed' for one database."""
        old, new = self.answers(data)
        if old.status == DATA_ERROR:
            return "failed", old, new  # There is no trusted answer to compare with.
        if self.same(old, new):
            return "same", old, new
        # Ties and LIMIT without a full ORDER BY can legally give several answers.
        # Storing and reading the same rows in another order exposes that.
        for layout in range(1, self.engine.layouts(data, thorough)):
            old2, new2 = self.answers(data, layout)
            if not (self.same(old, old2, _ROUNDING) and self.same(new, new2, _ROUNDING)):
                return "unstable", old, new
        if self.same(old, new, max(self.tolerance, _ROUNDING)):
            return "rounding", old, new
        return "different", old, new


def _key(value):
    if isinstance(value, Typed) and value.key is not None:
        return value.key
    return ("number", value) if isinstance(value, Decimal) else _cell(value)


def _close(a, b, tolerance: float) -> bool:
    if isinstance(a, (int, float, Decimal)) and isinstance(b, (int, float, Decimal)):
        return a == b or math.isclose(a, b, rel_tol=tolerance, abs_tol=tolerance)
    return a == b


def _same(a: QueryResult, b: QueryResult, ordered: bool, tolerance: float) -> bool:
    if a.status != b.status:
        return False
    if len(a.columns) != len(b.columns) or len(a.rows) != len(b.rows):
        return False
    left, right = [tuple(map(_key, r)) for r in a.rows], [tuple(map(_key, r)) for r in b.rows]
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
    if isinstance(value, (bool, Typed)) or value is None:
        return ()
    if isinstance(value, (int, float, Decimal)):
        return tuple(v for v in (1, 0, 2) if v != value) if value not in (0, 1) else ()
    if re.match(r"\d{4}-\d\d", value):
        return ()  # A changed date is rarely easier to read.
    return ("a",) if value != "a" else ()


def _shrink(pair: _Pair, data: Data, deadline: float) -> Data:
    """Remove rows, then simplify values, while the same kind of difference remains."""
    def keeps(candidate: Data) -> bool:
        if time.monotonic() > deadline or not pair.engine.is_valid(candidate):
            return False
        try:
            return pair.outcome(candidate)[0] == "different"
        except Stop:
            return False

    changed = True
    while changed and time.monotonic() < deadline:
        changed = False
        for name in [t.name for t in reversed(pair.engine.schema.active)]:  # Children first, so parents can go too.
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


def _plain(rows) -> list[list]:
    """Rows as JSON values. Exact decimals keep their digits, as in the v0.4 API."""
    return [[{"$decimal": str(v)} if isinstance(v, Decimal) else v for v in row] for row in rows]


def _answer(result: QueryResult) -> dict:
    answer = {"columns": result.columns, "rows": _plain(result.rows)}
    return {**answer, "error": result.detail} if result.status == DATA_ERROR else answer


def _describe(old: QueryResult, new: QueryResult) -> str:
    if new.status == DATA_ERROR:
        return f"The new query stops with an error where the old query gives an answer: {new.detail}."
    if len(old.columns) != len(new.columns):
        return f"The old query returns {len(old.columns)} column(s) and the new query returns {len(new.columns)}."
    a, b = Counter(tuple(map(_key, r)) for r in old.rows), Counter(tuple(map(_key, r)) for r in new.rows)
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
         time_limit: float = 5.0, engine: str = "sqlite", time_zone: str = "UTC") -> dict:
    """Compare two SELECT queries on generated data. ``schema`` is CREATE TABLE text.

    ``ordered=None`` means row order matters when the old query has a top-level ORDER BY.
    ``engine="postgres"`` runs both queries in a disposable PostgreSQL 17 server.
    Raises SchemaError if the schema cannot be used.
    """
    if not isinstance(old, str) or not isinstance(new, str):
        raise ValueError("Both queries must be text")
    if type(datasets) is not int or not 1 <= datasets <= 10_000:
        raise ValueError("datasets must be between 1 and 10,000")
    if not 0 <= tolerance < math.inf or not 0 < time_limit < math.inf:
        raise ValueError("tolerance and time limit must be finite and not negative")
    if engine not in ENGINES:
        raise ValueError(f"engine must be one of {', '.join(ENGINES)}")
    if engine == "postgres":
        from .pg_engine import open_postgres
        source = open_postgres(schema.ddl if isinstance(schema, Schema) else schema, time_zone)
    else:
        source = nullcontext(SqliteEngine(schema if isinstance(schema, Schema) else read_schema(schema)))
    with source as chosen:
        return _compare(chosen, old, new, ordered, tolerance, datasets, seed, time_limit)


def _compare(engine, old: str, new: str, ordered: bool | None, tolerance: float,
             datasets: int, seed: int, time_limit: float) -> dict:
    engine.schema, assumptions = infer_dates(limit_to_needed(engine.schema, old, new), old, new)
    assumptions += [f"SQLite cannot check the key {t.name}({', '.join(k.columns)}), because its target in "
                    f"{k.parent} is not unique. The generated rows still follow it."
                    for t in engine.schema.active for k in t.foreign_keys if not k.enforced]
    pair = _Pair(old, new, engine, has_top_level_order(old) if ordered is None else ordered, tolerance)
    report = {"verdict": "", "reason": "", "message": "", "datasets_requested": datasets,
              "datasets_compared": 0, "datasets_unstable": 0, "seed": seed, "max_rows_per_table": 0,
              "order_checked": pair.ordered, "tolerance": tolerance, "column_names_differ": None,
              "assumptions": assumptions,
              "engine": engine.name, "counterexample": None, "scope": engine.scope, **engine.details}

    def finish(verdict: str, reason: str, message: str) -> dict:
        report.update(verdict=verdict, reason=reason, message=message)
        return report

    try:
        for sql, which in ((old, "old"), (new, "new")):
            if engine.changes_by_itself(sql):
                raise Stop(INCONCLUSIVE, "unsupported",
                            f"The {which} query depends on the current time, so its answer cannot be repeated.")
        clues = find_clues(old, new, schema=engine.schema, **engine.check(old, new))
        return _search(pair, clues, report, finish, datasets, seed, time.monotonic() + time_limit)
    except Stop as stop:
        return finish(*stop.args)


def _search(pair: _Pair, clues: Clues, report: dict, finish, datasets: int, seed: int, deadline: float) -> dict:
    answers_seen = set()
    rounding = False
    # If the answer never changes, keep looking for data that the queries react to.
    for number in range(datasets * _PATIENCE):
        if number >= datasets and (len(answers_seen) > 1 or not report["datasets_compared"] or report["datasets_unstable"] or rounding
                                   or not reads_a_table(pair.old + " " + pair.new)):
            break
        if time.monotonic() > deadline:
            raise Stop(INCONCLUSIVE, "limit", f"Time ran out after {number} databases, "
                                               "with no difference found so far.")
        data = pair.engine.generate(clues, seed * 1_000_003 + number, stretch=number >= datasets)
        kind, old, new = pair.outcome(data)
        if kind == "failed":
            report["datasets_failed"] += 1
            continue
        report["column_names_differ"] = old.columns != new.columns
        report["max_rows_per_table"] = max(report["max_rows_per_table"], 
                                           *(len(data[t.name]) for t in pair.engine.schema.tables))
        if kind == "different":  # Look harder for an open row order before reporting it.
            kind, old, new = pair.outcome(data, thorough=True)
        if kind == "different":
            small = _shrink(pair, data, time.monotonic() + pair.engine.shrink_seconds)
            if pair.outcome(small, thorough=True)[0] == "different":
                data = small
            with pair.engine.fresh() as fresh:  # Replay in a new database.
                kind, old, new = replace(pair, engine=fresh).outcome(data)
            if kind != "different":
                raise Stop(ERROR, "checker_failed", "A difference was found but could not be repeated.")
            report["datasets_compared"] += 1
            report["counterexample"] = {
                "tables": [{"name": t.name, "columns": [c.name for c in t.columns],
                            "rows": _plain(data[t.name])} for t in pair.engine.schema.tables],
                "old": _answer(old), "new": _answer(new)}
            if PARAMETERS in data:
                report["counterexample"]["parameters"] = _plain(data[PARAMETERS])[0]
            script = pair.engine.script(data)
            if script:
                report["counterexample"]["setup_sql"] = script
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
    if not report["datasets_compared"]:
        return finish(INCONCLUSIVE, "old_query_failed_on_data", "The old query stopped with an error on "
                      "every generated database, so there was nothing to compare with.")
    if len(answers_seen) < 2 and reads_a_table(pair.old + " " + pair.new):
        return finish(INCONCLUSIVE, "not_tested", "Both queries gave the same answer every time, whatever "
                      "the data, so the comparison tested nothing.")
    return finish(PASS, "no_difference_found",
                  f"No difference found in {report['datasets_compared']} generated databases.")

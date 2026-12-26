"""What the comparison needs from a database, and the SQLite version of it."""
from __future__ import annotations

from contextlib import contextmanager
import sqlite3

from .engine import FUNCTIONS, QueryResult, _run
from .generate import PARAMETERS, ROTATIONS, SHUFFLES, Clues, Data, generate, is_valid, open_database
from .schema import Schema
from .tokens import uses_current_time

PASS, FAIL, INCONCLUSIVE, ERROR = "PASS", "FAIL", "INCONCLUSIVE", "ERROR"
# A query that parses but stops on certain rows, such as division by zero.
DATA_ERROR = "DATA_ERROR"

# Pure functions only. group_concat stays out: its result depends on row order.
_FUNCTIONS = FUNCTIONS | {"date", "time", "datetime", "julianday", "strftime", "unixepoch",
    "ceil", "ceiling", "floor", "mod", "sign", "power", "pow", "sqrt", "exp", "ln", "log",
    "iif", "if", "concat", "concat_ws", "unicode", "char", "hex", "printf", "format",
    "first_value", "last_value", "nth_value", "ntile", "percent_rank", "cume_dist"}


class Stop(Exception):
    """The comparison cannot continue; carries the verdict, reason and message."""


class SqliteEngine:
    """Every call uses a new in-memory database."""

    shrink_seconds = 2.0
    changes_by_itself = staticmethod(uses_current_time)
    scope = ("Tested with generated rows in SQLite. PASS is not proof that the queries are "
             "equivalent, and other databases can behave differently.")

    def __init__(self, schema: Schema):
        self.schema = schema
        self.name = f"SQLite {sqlite3.sqlite_version}"
        self.details: dict = {}

    def check(self, old: str, new: str) -> dict:
        """SQLite reports a broken query on the first database, and has no types for parameters."""
        return {}

    def generate(self, clues: Clues, seed: int, stretch: bool = False) -> Data:
        return generate(self.schema, clues, seed, stretch)

    def layouts(self, data: Data, thorough: bool) -> int:
        """As generated, reversed, then rotated until every row has been first, then shuffled."""
        return 1 + ROTATIONS + (SHUFFLES if thorough else 0)

    def is_valid(self, data: Data) -> bool:
        return is_valid(self.schema, data)

    @contextmanager
    def fresh(self):
        yield self

    def script(self, data: Data) -> str | None:
        return None

    def query(self, sql: str, which: str, data: Data, layout: int = 0) -> QueryResult:
        denied = []
        result = _run(sql, "", factory=lambda _: open_database(self.schema, data, layout),
                      table_policy=self.schema.policy, functions=_FUNCTIONS,
                      on_deny=lambda *what: denied.append(what), max_columns=2_000,
                      parameters={str(n): v for n, v in enumerate(data.get(PARAMETERS, [()])[0], 1)})
        if result.status == "OK":
            return result
        name = f"The {which} query"
        if denied:
            action, table, function = denied[0]
            if action == sqlite3.SQLITE_FUNCTION:
                raise Stop(INCONCLUSIVE, "unsupported", f"{name} uses {function}(), which is not supported yet.")
            if action == sqlite3.SQLITE_RECURSIVE:
                raise Stop(INCONCLUSIVE, "unsupported", f"{name} is recursive, which is not supported yet.")
            if action == sqlite3.SQLITE_READ:
                raise Stop(ERROR, "not_allowed", f"{name} reads '{table}', which is not in the schema.")
            raise Stop(ERROR, "not_allowed", f"{name} is not a plain SELECT.")
        if result.status == "UNSAFE":  # It ran, but returned no table.
            raise Stop(ERROR, "not_allowed", f"{name} is not a plain SELECT.")
        if result.status == "LIMIT":
            raise Stop(INCONCLUSIVE, "limit", f"{name} reached the time or size limit.")
        if "binding" in result.detail.lower():
            raise Stop(INCONCLUSIVE, "unsupported", f"{name} uses parameters that are not written as $1, $2 and so on.")
        if "no such function" in result.detail:
            raise Stop(INCONCLUSIVE, "unsupported", f"{name} uses a function SQLite does not have: {result.detail}.")
        raise Stop(ERROR, f"{which}_query_failed", f"{name} does not run in SQLite: {result.detail}")

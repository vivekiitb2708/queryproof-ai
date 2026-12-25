"""Build small databases aimed at two queries.

Values come from the queries themselves (each literal and its near neighbours) mixed
with ordinary values, NULLs and duplicates. SQLite enforces every declared constraint
while rows are inserted, so a counterexample can never break the user's own schema.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from random import Random
import re
import sqlite3

from .schema import Column, Schema, Table, quote
from .tokens import tokens

Data = dict[str, list[tuple]]

_DATE = re.compile(r"(\d{4})-(\d\d)(?:-(\d\d))?(?:[ T].*)?\Z")
_MAX_CLUES = 60


@dataclass
class Clues:
    """Values worth trying, by column kind. Lists keep a fixed order so runs repeat."""
    numbers: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    dates: list = field(default_factory=list)
    sizes: list = field(default_factory=list)


def _near_dates(text: str) -> list[str]:
    match = _DATE.match(text)
    if match:
        year, month, day = int(match[1]), int(match[2]), int(match[3] or 1)
    elif re.fullmatch(r"(?:19|20)\d\d", text):
        year, month, day = int(text), 1, 1
    else:
        return []
    try:
        base = date(year, month, day)
        return [(base + timedelta(days=d)).isoformat() for d in (-1, 0, 1)]
    except (ValueError, OverflowError):
        return []


def find_clues(*queries: str) -> Clues:
    numbers, texts, dates, sizes = {}, {}, {}, {}
    for query in queries:
        for kind, text in tokens(query):
            if kind == "number":
                value = float(text) if re.search(r"[.eE]", text) else int(text)
                if abs(value) > 1e15:
                    continue
                for number in (value, -value) if value else (value,):
                    numbers.update(dict.fromkeys((number - 1, number, number + 1)))
                if isinstance(value, int) and 2 <= value <= 30:
                    sizes.update(dict.fromkeys((value, value + 1)))
                dates.update(dict.fromkeys(_near_dates(text)))
            elif kind == "string" and len(text) <= 200:
                found = _near_dates(text)
                dates.update(dict.fromkeys(found))
                plain = re.sub(r"[%_*?]", "", text)  # LIKE and GLOB patterns
                variants = [text, text.upper(), text.lower(), text + " ", plain,
                            plain + "x", "x" + plain]
                texts.update(dict.fromkeys(variants))
    return Clues(*(list(d)[:_MAX_CLUES] for d in (numbers, texts, dates, sizes)))


def infer_dates(schema: Schema, *queries: str) -> tuple[Schema, list[str]]:
    """Treat a text column as dates when a query compares it with a date literal.

    SQLite schemas often store dates as TEXT. Filling such a column with other text
    would report differences that cannot happen in the user's data. Every guess is
    returned as a sentence so that the report can show it.
    """
    guesses: dict[str, str] = {}
    for query in queries:
        found = tokens(query)
        for i, (kind, text) in enumerate(found):
            if kind == "string" and re.match(r"\d{4}-\d\d-\d\d", text) and _near_dates(text):
                is_time = len(text) > 10
                # Far enough back to reach the column in: placed BETWEEN 'x' AND 'y'
                for name in (t.strip('"`[]').lower() for k, t in found[max(0, i - 4):i] if k == "name"):
                    guesses[name] = "timestamp" if is_time or guesses.get(name) == "timestamp" else "date"
    notes, tables = [], []
    for table in schema.tables:
        columns = []
        for column in table.columns:
            guess = guesses.get(column.name.lower())
            if column.kind == "text" and guess:
                notes.append(f"Assumed {table.name}.{column.name} holds {guess}s, because a query compares it with one.")
                column = replace(column, kind=guess)
            columns.append(column)
        tables.append(Table(table.name, tuple(columns), table.foreign_keys))
    return Schema(schema.ddl, tuple(tables)), notes


_ORDINARY_DATES = ["2024-01-31", "2024-02-29", "2024-12-31", "2025-01-01", "2025-01-15"]


def _pools(column: Column, clues: Clues) -> tuple[list, list]:
    """(ordinary values, values suggested by the queries) for one column."""
    kind = column.kind
    if kind == "boolean":
        return [0, 1], []
    if kind == "integer":
        return [1, 2, 3, 0, -1, 10], [n for n in clues.numbers if n == int(n)]
    if kind == "exact":  # PostgreSQL NUMERIC without a scale, where 1.0 and 1.00 differ as text
        return ([1, Decimal("1.0"), Decimal("1.00"), 2, 0, -1, Decimal("0.1"), Decimal("10.25")],
                [n if isinstance(n, int) else Decimal(repr(n)) for n in clues.numbers])
    if kind in ("decimal", "real"):
        # Exact in binary, so ordinary sums do not differ through rounding alone.
        return [1, 2, 0, -1, 0.5, 10.25, 100], clues.numbers
    if kind == "date":
        return _ORDINARY_DATES, clues.dates
    if kind == "timestamp":
        return ([d + " 12:00:00" for d in _ORDINARY_DATES],
                [d + t for d in clues.dates for t in (" 00:00:00", " 23:59:59")])
    if kind == "timestamptz":
        return ([d + " 12:00:00+00" for d in _ORDINARY_DATES],
                [d + t for d in clues.dates for t in (" 00:00:00+00", " 23:59:59+00")])
    return ["a", "b", "A", "", "c"], clues.texts + clues.dates


def _unique_value(column: Column, position: int):
    if column.kind in ("date", "timestamp", "timestamptz"):
        day = (date(2024, 1, 1) + timedelta(days=position)).isoformat()
        return day + {"date": "", "timestamp": " 12:00:00", "timestamptz": " 12:00:00+00"}[column.kind]
    return f"k{position}" if column.kind == "text" else position


def _domain(column: Column, clues: Clues, rng: Random, shared: dict[str, list] | None) -> list:
    """A few values for this column in this database; small sets create duplicates."""
    if shared is not None and column.kind in shared:
        values = list(shared[column.kind])
        return values + [None] if column.nullable and rng.random() < 0.5 else values
    ordinary, suggested = _pools(column, clues)
    size = rng.choice((1, 2, 2, 3, 5))
    values = []
    for _ in range(size):
        pool = suggested if suggested and rng.random() < 0.6 else ordinary
        values.append(rng.choice(pool))
    if shared is not None:
        shared[column.kind] = list(values)
    if column.nullable and rng.random() < 0.5:
        values.append(None)
    return values


def open_database(schema: Schema, data: Data, *, reverse: bool = False) -> sqlite3.Connection:
    """Load rows. ``reverse`` flips insertion and scan order without changing the data."""
    db = sqlite3.connect(":memory:")
    try:
        db.executescript(schema.ddl)
        if reverse:
            db.execute("PRAGMA reverse_unordered_selects = ON")
        for table in schema.tables:
            rows = data.get(table.name, [])
            if rows:
                slots = ",".join("?" * len(table.columns))
                db.executemany(f"INSERT INTO {quote(table.name)} VALUES ({slots})",
                               reversed(rows) if reverse else rows)
        db.commit()
        return db
    except Exception:
        db.close()
        raise


def is_valid(schema: Schema, data: Data) -> bool:
    """True if the rows satisfy every constraint SQLite can enforce."""
    try:
        db = open_database(schema, data)
    except sqlite3.Error:
        return False
    try:
        return not db.execute("PRAGMA foreign_key_check").fetchall()
    finally:
        db.close()


def generate(schema: Schema, clues: Clues, seed: int) -> Data:
    """Return one small, valid database. The same inputs always give the same rows."""
    db = sqlite3.connect(":memory:")

    def insert(table: Table, values: tuple) -> bool:
        slots = ",".join("?" * len(values))
        try:
            db.execute(f"INSERT INTO {quote(table.name)} VALUES ({slots})", values)
        except sqlite3.IntegrityError:
            return False
        return True

    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(schema.ddl)
        return choose_rows(schema, clues, seed, insert)
    finally:
        db.close()


def choose_rows(schema: Schema, clues: Clues, seed: int,
                insert: Callable[[Table, tuple], bool]) -> Data:
    """Choose rows. ``insert`` stores one and returns False if it breaks a constraint."""
    rng = Random(seed)
    data: Data = {}
    # Often let columns of one kind share values, so that undeclared joins and IN match.
    shared: dict[str, list] | None = {} if rng.random() < 0.5 else None
    for table in schema.tables:
        size = rng.choice((0, 1, 2, 3, 4, 6, 8))
        if clues.sizes and rng.random() < 0.3:
            size = rng.choice(clues.sizes)
        names = [c.name for c in table.columns]
        domains = {c.name: _domain(c, clues, rng, shared) for c in table.columns}
        rows: list[tuple] = []
        for position in range(1, size + 1):
            row = {c.name: _unique_value(c, position) if c.unique and rng.random() < 0.7
                   else rng.choice(domains[c.name]) for c in table.columns}
            for key in table.foreign_keys:
                parent = next(t for t in schema.tables if t.name == key.parent)
                source = rows if key.parent == table.name else data[key.parent]
                where = [[c.name for c in parent.columns].index(c) for c in key.parent_columns]
                nullable = [c.name for c in table.columns if c.name in key.columns and c.nullable]
                if source and not (nullable and rng.random() < 0.2):
                    chosen = rng.choice(source)
                    row.update(zip(key.columns, (chosen[i] for i in where)))
                elif nullable:
                    # One NULL switches the whole key off, so the other parts may match nothing.
                    row[rng.choice(nullable)] = None
            values = tuple(row[n] for n in names)
            if insert(table, values):
                rows.append(values)
        data[table.name] = rows
    return data

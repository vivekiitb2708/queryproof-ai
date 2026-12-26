"""Build small databases aimed at two queries.

Values come from the queries themselves (each literal and its near neighbours) mixed
with ordinary values, NULLs and duplicates. A literal is tied to the column it is
compared with, so that one row can meet several exact conditions at once. The database
enforces every constraint, so a counterexample never breaks the user's own schema.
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
from .tokens import highest_parameter, tokens

Data = dict[str, list[tuple]]
PARAMETERS = "$ parameters"  # Data also holds the values of $1, $2, ... as one row under this name.
Store = Callable[[Table, list[tuple]], list[tuple]]

_DATE = re.compile(r"(\d{4})-(\d\d)(?:-(\d\d))?(?:[ T].*)?\Z")
_MAX_CLUES = 60
_COMPARISONS = {"=", "<", ">", "!", "~"}
_BOUNDARIES = {"AND", "OR", "WHERE", "ON", "HAVING", "SELECT", "WHEN", "THEN", "ELSE", "FROM", "JOIN", "BY"}
ROTATIONS = 8  # Row layouts tried for every difference; see ``arrange``.
SHUFFLES = 60  # Further layouts tried before a difference is reported.


class Typed(str):
    """A value of a special type in text form. ``key`` is equal exactly when the values are."""

    def __new__(cls, text: str, key=None):
        self = super().__new__(cls, text)
        self.key = key
        return self


@dataclass
class Pool:
    """Values of one special type."""
    ordinary: list[str]
    suggested: list[str]
    pattern: str | None = None  # Makes numbered values, for columns without repeats

    def numbered(self, position: int) -> Typed:
        if self.pattern:
            return Typed(self.pattern % position)
        values = self.ordinary + self.suggested
        return values[position % len(values)]


@dataclass
class Values:
    """Values worth trying, by kind. Lists keep a fixed order so runs repeat."""
    numbers: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    dates: list = field(default_factory=list)


@dataclass
class Parameter:
    kind: str  # A column kind, or "count" for LIMIT and OFFSET
    column: str | None = None  # Name of the column it is compared with


@dataclass
class Clues(Values):
    sizes: list = field(default_factory=list)
    large_sizes: list = field(default_factory=list)  # Slow, so used only when nothing else works
    exact: dict[str, Values] = field(default_factory=dict)  # Column name: values compared with it
    linked: dict[str, str] = field(default_factory=dict)  # Column name: name of its join group
    parameters: list[Parameter] = field(default_factory=list)
    pools: dict[str, Pool] = field(default_factory=dict)  # Column kind: values of that special type


def _near_dates(text: str) -> list[str]:
    match = _DATE.match(text)
    if match:
        year, month, day = int(match[1]), int(match[2]), int(match[3] or 1)
    elif re.fullmatch(r"(?:1[6-9]|20)\d\d", text):
        year, month, day = int(text), 1, 1
    else:
        return []
    try:
        base = date(year, month, day)
        return [(base + timedelta(days=d)).isoformat() for d in (-1, 0, 1)]
    except (ValueError, OverflowError):
        return []


def _number(text: str):
    try:
        value = float(text) if re.search(r"[.eE]", text) else int(text)
    except ValueError:
        return None
    return value if abs(value) <= 1e15 else None


def bare(name: str) -> str:
    return name.strip('"`[]').lower()


def _add(target: list, *values) -> None:
    for value in values:
        if value not in target:
            target.append(value)


def _column_for(found: list, i: int, columns: set[str]) -> str | None:
    """The column that the value at position i is compared with, if it is easy to tell."""
    def name_at(j: int) -> str | None:
        kind, text = found[j]
        return bare(text) if kind == "name" and bare(text) in columns else None

    if i + 2 < len(found) and found[i + 1][1] in _COMPARISONS:  # 'x' = column
        for j in range(i + 2, min(i + 6, len(found))):
            if name_at(j):
                return name_at(j)
            if found[j][0] == "string" or found[j][1] in _BOUNDARIES:
                break
    j, between = i - 1, False
    if j >= 1 and found[j][1] == "AND" and any(t == "BETWEEN" for _, t in found[max(0, j - 4):j]):
        between, j = True, j - 1
    in_list = compared = False
    for j in range(j, max(-1, j - (60 if not between else 8)), -1):
        kind, text = found[j]
        if kind == "name" and text == "IN":
            in_list = True
        elif text in _COMPARISONS or text in ("BETWEEN", "LIKE", "ILIKE", "GLOB", "IS"):
            compared = True
        elif kind == "name" and text in _BOUNDARIES:
            return None
        elif (compared or in_list) and name_at(j):
            return name_at(j)
        elif i - j > 14 and not (kind in ("string", "number") or text in (",", "(", "-")):
            return None
    return None


def find_clues(*queries: str, schema: Schema | None = None, kinds: dict[int, str] | None = None,
               pools: dict[str, Pool] | None = None) -> Clues:
    """``kinds`` holds parameter types that the database reported, and ``pools`` values of special types."""
    clues, sizes, large = Clues(pools=pools or {}), [], []
    columns = {c.name.lower() for t in schema.tables for c in t.columns} if schema else set()
    names = columns | ({t.name.lower() for t in schema.tables} if schema else set())
    for query in queries:
        found = [("string", text[1:-1].replace('""', '"'))
                 # SQLite reads "abc" as text when nothing has that name.
                 if schema and kind == "name" and text[0] == '"' and bare(text) not in names
                 and found_as_text(query, text) else (kind, text) for kind, text in tokens(query)]
        for i, (kind, text) in enumerate(found):
            if kind not in ("number", "string"):
                continue
            column = _column_for(found, i, columns)
            own = clues.exact.setdefault(column, Values()) if column else None
            value = _number(text) if kind == "number" or re.fullmatch(r"-?\d+(\.\d+)?", text) else None
            if value is not None:
                if kind == "number" and i and found[i - 1][1] == "-" and (i < 2 or found[i - 2][0] == "symbol"):
                    value = -value
                if kind == "number":
                    for number in (value, -value) if value else (value,):
                        _add(clues.numbers, number - 1, number, number + 1)
                    if isinstance(value, int) and 2 <= value <= 30:
                        _add(sizes, value, value + 1)
                    elif isinstance(value, int) and 30 < value <= 200:
                        _add(large, value, value + 1)
                if own is not None:
                    _add(own.numbers, value)
            if len(text) > 200:
                continue
            dates = _near_dates(text)
            _add(clues.dates, *dates)
            if own is not None:
                _add(own.dates, *dates[1:2])
            if kind == "string":
                plain = re.sub(r"[%_*?]", "", text)  # LIKE and GLOB patterns
                _add(clues.texts, text, text.upper(), text.lower(), text + " ", plain, plain + "x", "x" + plain)
            if own is not None:
                _add(own.texts, re.sub(r"[%*]", "", text) if re.search(r"[%*]", text) else text)
        for i in range(2, len(found) - 1):  # a.x = b.y joins two columns
            if found[i][1] == "=" and found[i - 1][0] == "name" and bare(found[i - 1][1]) in columns:
                j = i + 3 if i + 3 < len(found) and found[i + 2][1] == "." else i + 1
                if found[j][0] == "name" and bare(found[j][1]) in columns:
                    _link(clues.linked, bare(found[i - 1][1]), bare(found[j][1]))
        for i, (kind, text) in enumerate(found):
            if kind == "name" and text == "USING":
                for _, inner in found[i + 2:i + 8]:
                    if inner == ")":
                        break
                    if bare(inner) in columns:
                        _link(clues.linked, bare(inner), bare(inner))
    clues.numbers, clues.texts, clues.dates = (v[:_MAX_CLUES] for v in (clues.numbers, clues.texts, clues.dates))
    clues.sizes, clues.large_sizes = sizes[:_MAX_CLUES], large[:4]
    if schema:
        clues.parameters = _find_parameters(queries, schema, columns, kinds or {})
    return clues


def _find_parameters(queries, schema: Schema, columns: set[str], kinds: dict[int, str]) -> list[Parameter]:
    column_kinds = {c.name.lower(): c.kind for t in reversed(schema.active) for c in t.columns}
    known: dict[int, Parameter] = {}
    for query in queries:
        found = tokens(query)
        for i, (kind, text) in enumerate(found):
            if kind != "parameter":
                continue
            number = int(text[1:])
            column = _column_for(found, i, columns)
            if i and found[i - 1][1] in ("LIMIT", "OFFSET", "FIRST", "NEXT"):
                known[number] = Parameter("count")
            elif number not in known or (column and not known[number].column and known[number].kind != "count"):
                known[number] = Parameter(kinds.get(number) or column_kinds.get(column) or "integer", column)
    return [known.get(n, Parameter("integer")) for n in range(1, max(map(highest_parameter, queries), default=0) + 1)]


def found_as_text(query: str, quoted: str) -> bool:
    """False if a double-quoted word is an alias, so not a value."""
    return not re.search(r"\bAS\s+" + re.escape(quoted), query, re.I) and (quoted + ".") not in query


def _link(linked: dict[str, str], a: str, b: str) -> None:
    old, new = linked.get(b, b), linked.get(a, a)
    linked[a] = linked[b] = new
    for name, group in linked.items():
        if group == old:
            linked[name] = new


def limit_to_needed(schema: Schema, *queries: str) -> Schema:
    """Mark the tables that the queries name, and the tables their keys point to."""
    named = {bare(text) for query in queries for kind, text in tokens(query) if kind in ("name", "string")}
    by_name = {t.name: t for t in schema.tables}
    needed: set[str] = set()
    waiting = [t.name for t in schema.tables if t.name.lower() in named]
    while waiting:
        name = waiting.pop()
        if name not in needed:
            needed.add(name)
            waiting += [key.parent for key in by_name[name].foreign_keys]
    return replace(schema, needed=frozenset(needed))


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
                for name in (bare(t) for k, t in found[max(0, i - 4):i] if k == "name"):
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
        tables.append(replace(table, columns=tuple(columns)))
    return replace(schema, tables=tuple(tables)), notes


_ORDINARY_DATES = ["2024-01-31", "2024-02-29", "2024-12-31", "2025-01-01", "2025-01-15"]


def _fit(kind: str, values: Values, times: tuple[str, ...], pools: dict[str, Pool]) -> list:
    """The values that a column of this kind can hold."""
    if kind in pools:
        return pools[kind].suggested
    if kind == "integer":
        return [int(n) for n in values.numbers if n == int(n)]
    if kind == "exact":
        return [n if isinstance(n, int) else Decimal(repr(n)) for n in values.numbers]
    if kind in ("decimal", "real"):
        return values.numbers
    if kind == "date":
        return values.dates
    if kind == "timestamp":
        return [d + t for d in values.dates for t in times]
    if kind == "timestamptz":
        return [d + t + "+00" for d in values.dates for t in times]
    return values.texts if kind == "text" else []


def _pools(column: Column, clues: Clues) -> tuple[list, list]:
    """(ordinary values, values suggested by the queries) for one column."""
    kind = column.kind
    if kind == "boolean":
        return [0, 1], []
    if kind in clues.pools:
        return clues.pools[kind].ordinary, clues.pools[kind].suggested
    suggested = _fit(kind, clues, (" 00:00:00", " 23:59:59"), clues.pools)
    if kind == "integer":
        return [1, 2, 3, 0, -1, 10], suggested
    if kind == "exact":  # PostgreSQL NUMERIC without a scale, where 1.0 and 1.00 differ as text
        return [1, Decimal("1.0"), Decimal("1.00"), 2, 0, -1, Decimal("0.1"), Decimal("10.25")], suggested
    if kind in ("decimal", "real"):
        # Exact in binary, so ordinary sums do not differ through rounding alone.
        return [1, 2, 0, -1, 0.5, 10.25, 100], suggested
    if kind == "date":
        return _ORDINARY_DATES, suggested
    if kind == "timestamp":
        return [d + " 12:00:00" for d in _ORDINARY_DATES], suggested
    if kind == "timestamptz":
        return [d + " 12:00:00+00" for d in _ORDINARY_DATES], suggested
    return ["a", "b", "A", "", "c"], suggested + clues.dates


def _unique_value(column: Column, position: int, pools: dict[str, Pool]):
    if column.kind in pools:
        return pools[column.kind].numbered(position)
    if column.kind in ("date", "timestamp", "timestamptz"):
        day = (date(2024, 1, 1) + timedelta(days=position)).isoformat()
        return day + {"date": "", "timestamp": " 12:00:00", "timestamptz": " 12:00:00+00"}[column.kind]
    return f"k{position}" if column.kind == "text" else position


def _convert(kind: str, value):
    """A joined column's value in the form that this kind of column holds, or None."""
    if ":" in kind:  # A special type
        return value if isinstance(value, Typed) else None
    if kind == "text":
        return str(value)
    if isinstance(value, str):
        if kind in ("date", "timestamp", "timestamptz"):
            return value if _DATE.match(value) else None
        value = _number(value) if re.fullmatch(r"-?\d+(\.\d+)?", value) else None
    if value is None or kind in ("date", "timestamp", "timestamptz"):
        return None
    if kind == "boolean":
        return value if value in (0, 1) else None
    if kind == "integer":
        return int(value) if value == int(value) else None
    return value


class _Chooser:
    """The choices made for one database."""

    def __init__(self, clues: Clues, rng: Random, stretch: bool):
        self.clues, self.rng, self.stretch = clues, rng, stretch
        # In a focused database, columns mostly hold the values they are compared with.
        self.focused = bool(clues.exact or clues.linked) and rng.random() < 0.6
        # Otherwise, often let columns of one kind share values, so that they match by chance.
        self.shared: dict[str, list] | None = {} if not self.focused and rng.random() < 0.5 else None
        self.joined: dict[str, list] = {}  # Join group: values already stored

    def domain(self, column: Column) -> list:
        """A few values for this column in this database; small sets create duplicates."""
        rng = self.rng
        own = self.clues.exact.get(column.name.lower()) if self.focused else None
        exact = _fit(column.kind, own, (" 00:00:00", " 12:00:00"), self.clues.pools) if own else []
        if exact:
            values = rng.sample(exact, rng.randint(1, min(len(exact), 4)))
            if rng.random() < 0.5:
                ordinary, suggested = _pools(column, self.clues)
                values.append(rng.choice(suggested if suggested and rng.random() < 0.6 else ordinary))
        elif self.shared is not None and column.kind in self.shared:
            values = list(self.shared[column.kind])
        else:
            ordinary, suggested = _pools(column, self.clues)
            if self.focused:  # Not compared with anything, so plain values are enough.
                suggested = suggested if rng.random() < 0.2 or column.kind in self.clues.pools else []
            values = [rng.choice(suggested if suggested and rng.random() < 0.6 else ordinary)
                      for _ in range(rng.choice((1, 1, 1, 2, 3) if self.stretch else (1, 2, 2, 3, 5)))]
            if self.shared is not None:
                self.shared[column.kind] = list(values)
        if column.nullable and rng.random() < (0.25 if self.focused else 0.5):
            values.append(None)
        return values

    def value(self, column: Column, domain: list, position: int):
        rng = self.rng
        group = self.clues.linked.get(column.name.lower()) if self.focused else None
        if group and self.joined.get(group) and rng.random() < 0.8:
            match = _convert(column.kind, rng.choice(self.joined[group]))
            if match is not None:
                return match
        if column.unique and rng.random() < 0.7 and not (
                self.focused and column.name.lower() in self.clues.exact and rng.random() < 0.6):
            return _unique_value(column, position, self.clues.pools)
        return rng.choice(domain)

    def remember(self, table: Table, rows: list[tuple]) -> None:
        if self.focused:
            for i, column in enumerate(table.columns):
                group = self.clues.linked.get(column.name.lower())
                if group:
                    self.joined.setdefault(group, []).extend(r[i] for r in rows if r[i] is not None)


def _choose_parameters(schema: Schema, clues: Clues, rng: Random, data: Data) -> tuple:
    """Values for $1, $2, ... that mostly match stored rows."""
    # Values from one row per table let several conditions match together.
    guides = [(t, rng.choice(data[t.name]), data[t.name]) for t in schema.active if data[t.name]]
    values = []
    for parameter in clues.parameters:
        kind = parameter.kind
        if kind == "count":
            values.append(rng.choice((0, 1, 1, 2, 2, 3, 5)))
            continue
        near, stored = [], []
        for table, guide, rows in guides:
            for i, column in enumerate(table.columns):
                if column.name.lower() == parameter.column:
                    near += _for_parameter(kind, column.kind, [guide[i]])
                    stored += _for_parameter(kind, column.kind, [row[i] for row in rows])
                    if kind.endswith("[]") and not column.kind.endswith("[]"):  # x = ANY($1)
                        some = [row[i] for row in rows if row[i] is not None]
                        stored += _for_parameter(kind, column.kind, [some[:2]]) if some else []
        roll = rng.random()
        if roll < 0.04:
            values.append(None)
        elif near and roll < 0.6:
            values.append(rng.choice(near))
        elif stored and roll < 0.75:
            values.append(rng.choice(stored))
        elif stored and roll < 0.85:
            values.append(_neighbour(kind, rng.choice(stored), rng.choice((-1, 1))))
        else:
            ordinary, suggested = _pools(Column(parameter.column or "", kind, True), clues)
            values.append(rng.choice(suggested if suggested and rng.random() < 0.6 else ordinary))
    return tuple(values)


def _for_parameter(kind: str, column_kind: str, values: list) -> list:
    """Stored values in the form that a parameter takes, looking inside arrays when needed."""
    values = [v for v in values if v is not None]
    if kind.endswith("[]") and not column_kind.endswith("[]"):
        return [Typed("{" + ",".join('"' + str(e).replace("\\", "\\\\").replace('"', '\\"') + '"'
                                     for e in (v if isinstance(v, list) else [v])) + "}") for v in values]
    if column_kind.endswith("[]") and not kind.endswith("[]"):  # $1 = ANY(x)
        values = [e for v in values for e in re.findall(r'[^{},"\\]+', v) if e != "NULL"]
        return [v for v in (Typed(e) if ":" in kind else _convert(kind, e) for e in values) if v is not None]
    return [v for v in (_convert(kind, v) for v in values) if v is not None]


def _neighbour(kind: str, value, step: int):
    """A value just above or below."""
    if kind in ("integer", "exact", "decimal", "real"):
        return value + step
    if kind in ("date", "timestamp", "timestamptz"):
        try:
            return (date.fromisoformat(value[:10]) + timedelta(days=step)).isoformat() + value[10:]
        except (ValueError, OverflowError):
            return value
    return value


def choose_rows(schema: Schema, clues: Clues, seed: int, store: Store, stretch: bool = False) -> Data:
    """Choose rows. ``store`` saves a table's rows and returns those the database accepted.

    ``stretch`` makes large groups much more likely, for queries that nothing else reaches.
    """
    rng = Random(seed)
    data: Data = {t.name: [] for t in schema.tables}
    by_name = {t.name: t for t in schema.tables}
    chooser = _Chooser(clues, rng, stretch)
    for table in schema.active:
        size = rng.choice((0, 1, 2, 3, 4, 6, 8))
        if chooser.focused and size < 2:
            size = 2
        sizes = clues.sizes + clues.large_sizes if stretch else clues.sizes
        if sizes and rng.random() < (0.7 if stretch else 0.3):
            size = rng.choice(sizes)
        names = [c.name for c in table.columns]
        domains = {c.name: chooser.domain(c) for c in table.columns}
        keys = []
        for key in table.foreign_keys:
            where = [[c.name for c in by_name[key.parent].columns].index(c) for c in key.parent_columns]
            nullable = [c.name for c in table.columns if c.name in key.columns and c.nullable]
            # Sometimes most children share one parent, which makes groups large.
            keys.append((key, where, nullable, rng.random() < (0.7 if stretch else 0.3)))
        # Numbering one column of a wide key leaves room for many rows with the same other values.
        numbered = {rng.choice(columns) for columns in table.unique_sets if len(columns) > 1 and rng.random() < 0.5}
        in_keys = {c for key in table.foreign_keys for c in key.columns}
        taken: list[set] = [set() for _ in table.unique_sets]
        rows: list[tuple] = []
        for position in range(1, size + 1):
            row = {c.name: _unique_value(c, position, clues.pools) if c.name in numbered and c.kind != "boolean"
                   else chooser.value(c, domains[c.name], position) for c in table.columns}
            for key, where, nullable, crowded in keys:
                source = rows if key.parent == table.name else data[key.parent]
                if source and not (nullable and rng.random() < (0.1 if chooser.focused else 0.2)):
                    chosen = source[0] if crowded and rng.random() < 0.8 else rng.choice(source)
                    row.update(zip(key.columns, (chosen[i] for i in where)))
                elif nullable:
                    # One NULL switches the whole key off, so the other parts may match nothing.
                    row[rng.choice(nullable)] = None
            if not all(_key_holds(row, key, where, rows if key.parent == table.name else data[key.parent])
                       for key, where, _, _ in keys):
                continue
            for columns, seen in zip(table.unique_sets, taken):
                key = tuple(row[c] for c in columns)
                if None not in key and key in seen:  # Give a repeated key a new value.
                    free = [c for c in table.columns if c.name in columns and c.name not in in_keys and c.kind != "boolean"]
                    if free:
                        row[free[-1].name] = _unique_value(free[-1], 100 + position, clues.pools)
            # Skip most rows that the database would still reject.
            marks = [tuple(row[c] for c in columns) for columns in table.unique_sets]
            if any(None not in mark and mark in seen for mark, seen in zip(marks, taken)):
                continue
            for mark, seen in zip(marks, taken):
                seen.add(mark)
            rows.append(tuple(row[n] for n in names))
        data[table.name] = store(table, rows) if rows else []
        chooser.remember(table, data[table.name])
    if clues.parameters:
        data[PARAMETERS] = [_choose_parameters(schema, clues, rng, data)]
    return data


def _key_holds(row: dict, key, where: list[int], parents: list[tuple]) -> bool:
    values = [row[c] for c in key.columns]
    return None in values or any(all(p[i] == v for i, v in zip(where, values)) for p in parents)


def keys_hold(schema: Schema, data: Data, *, only_unenforced: bool = False) -> bool:
    """Check foreign keys in Python, for keys that the database cannot check."""
    by_name = {t.name: t for t in schema.tables}
    for table in schema.active:
        names = [c.name for c in table.columns]
        for key in table.foreign_keys:
            if only_unenforced and key.enforced:
                continue
            where = [[c.name for c in by_name[key.parent].columns].index(c) for c in key.parent_columns]
            if not all(_key_holds(dict(zip(names, row)), key, where, data[key.parent]) for row in data.get(table.name, [])):
                return False
    return True


def arrange(rows: list[tuple], layout: int) -> list[tuple]:
    """The same rows in another order: reversed, then rotated, then shuffled."""
    if not layout or len(rows) < 2:
        return rows
    if layout == 1:
        return rows[::-1]
    if layout > ROTATIONS:
        return Random(layout).sample(rows, len(rows))
    start = (layout - 1) % len(rows)
    return rows[start:] + rows[:start]


# SQLite


def open_database(schema: Schema, data: Data, layout: int = 0) -> sqlite3.Connection:
    """Load rows. ``layout`` changes the order of storing and scanning, not the data."""
    db = sqlite3.connect(":memory:")
    try:
        db.executescript("".join(t.ddl for t in schema.active))
        if layout % 2:
            db.execute("PRAGMA reverse_unordered_selects = ON")
        for table in schema.active:
            rows = data.get(table.name, [])
            if rows:
                slots = ",".join("?" * len(table.columns))
                db.executemany(f"INSERT INTO {quote(table.name)} VALUES ({slots})", arrange(rows, layout))
        db.commit()
        return db
    except Exception:
        db.close()
        raise


def is_valid(schema: Schema, data: Data) -> bool:
    """True if the rows satisfy every constraint in the schema."""
    try:
        db = open_database(schema, data)
    except sqlite3.Error:
        return False
    try:
        checkable = [t for t in schema.active if all(k.enforced for k in t.foreign_keys)]
        if any(db.execute(f"PRAGMA foreign_key_check({quote(t.name)})").fetchall() for t in checkable):
            return False
        return len(checkable) == len(schema.active) or keys_hold(schema, data)
    finally:
        db.close()


def generate(schema: Schema, clues: Clues, seed: int, stretch: bool = False) -> Data:
    """Return one small, valid database. The same inputs always give the same rows."""
    db = sqlite3.connect(":memory:")

    def store(table: Table, rows: list[tuple]) -> list[tuple]:
        statement = f"INSERT INTO {quote(table.name)} VALUES ({','.join('?' * len(table.columns))})"
        accepted = []
        for row in rows:
            try:
                db.execute(statement, row)
            except sqlite3.IntegrityError:
                continue  # It broke a rule such as CHECK, so this row is not allowed.
            accepted.append(row)
        return _without_orphans(table, accepted) if len(accepted) < len(rows) else accepted

    try:
        db.executescript("".join(t.ddl for t in schema.active))
        return choose_rows(schema, clues, seed, store, stretch)
    finally:
        db.close()


def _without_orphans(table: Table, rows: list[tuple]) -> list[tuple]:
    """Drop rows that pointed to a rejected row of the same table."""
    names = [c.name for c in table.columns]
    keys = [(k, [names.index(c) for c in k.parent_columns]) for k in table.foreign_keys if k.parent == table.name]
    while True:
        kept = [r for r in rows if all(_key_holds(dict(zip(names, r)), k, where, rows) for k, where in keys)]
        if len(kept) == len(rows):
            return rows
        rows = kept

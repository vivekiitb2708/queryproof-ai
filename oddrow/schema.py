"""Read CREATE TABLE text by letting SQLite parse it in an empty in-memory database."""
from __future__ import annotations

from dataclasses import dataclass
import re
import sqlite3

MAX_SCHEMA = 100_000
MAX_TABLES = 40
MAX_COLUMNS = 100

# First match wins, so the order matters: DATETIME before DATE, POINT never reaches INT.
_KINDS = (
    (r"INTERVAL|RANGE|CITEXT|POINT|BLOB|BYTEA|BINARY|JSON|ARRAY|\[|XML", None),
    (r"TIMESTAMP|DATETIME", "timestamp"),
    (r"^DATE$", "date"),
    (r"BOOL", "boolean"),
    (r"INT|SERIAL", "integer"),
    (r"DEC|NUMERIC|NUMBER|MONEY", "decimal"),
    (r"REAL|FLOAT|DOUBLE", "real"),
    (r"CHAR|TEXT|CLOB|STRING|UUID|ENUM", "text"),
)


class SchemaError(ValueError):
    """The schema is invalid or uses something that cannot be tested yet."""


@dataclass(frozen=True)
class Column:
    name: str
    kind: str
    nullable: bool
    # Alone in a primary key or UNIQUE constraint.
    unique: bool = False


@dataclass(frozen=True)
class ForeignKey:
    columns: tuple[str, ...]
    parent: str
    parent_columns: tuple[str, ...]


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[Column, ...]
    foreign_keys: tuple[ForeignKey, ...] = ()


@dataclass(frozen=True)
class Schema:
    ddl: str
    tables: tuple[Table, ...]  # Parents come before children.

    @property
    def policy(self) -> dict[str, set[str]]:
        """Table and column allowlist in the form used by the engine."""
        return {t.name.lower(): {c.name.lower() for c in t.columns} for t in self.tables}


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _statements(text: str):
    """Yield (line number, statement), using SQLite's own rule for where one ends."""
    start = 0
    for match in re.finditer(";", text):
        chunk = text[start:match.end()]
        if sqlite3.complete_statement(chunk):
            yield text.count("\n", 0, start) + 1, chunk
            start = match.end()
    if text[start:].strip():
        yield text.count("\n", 0, start) + 1, text[start:]


def _strip_leading(chunk: str) -> tuple[str, int]:
    """Remove leading space and comments; also return how many lines that skipped."""
    match = re.match(r"(?:\s+|--[^\n]*(?:\n|\Z)|/\*.*?\*/)*", chunk, re.S)
    return chunk[match.end():], chunk.count("\n", 0, match.end())


def _authorize(action, *_):
    allowed = {sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_INSERT,
               sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_READ, sqlite3.SQLITE_REINDEX,
               sqlite3.SQLITE_FUNCTION}
    return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY


def _kind(declared: str, where: str) -> str:
    for pattern, kind in _KINDS:
        if re.search(pattern, declared.upper()):
            if kind:
                return kind
            break
    raise SchemaError(f"{where}: type '{declared or '(none)'}' is not supported yet")


def _read_table(db, name: str) -> Table:
    info = db.execute(f"PRAGMA table_xinfo({quote(name)})").fetchall()
    if any(row[6] for row in info):
        raise SchemaError(f"{name}: generated columns are not supported yet")
    if len(info) > MAX_COLUMNS:
        raise SchemaError(f"{name}: at most {MAX_COLUMNS} columns are supported")
    primary = [row[1] for row in sorted(info, key=lambda r: r[5]) if row[5]]
    unique = {primary[0]} if len(primary) == 1 else set()
    for index in db.execute(f"PRAGMA index_list({quote(name)})").fetchall():
        members = db.execute(f"PRAGMA index_info({quote(index[1])})").fetchall()
        if index[2] and len(members) == 1:
            unique.add(members[0][2])
    columns = tuple(Column(row[1], _kind(row[2], f"{name}.{row[1]}"),
                           not (row[3] or row[5] or "SERIAL" in row[2].upper()),
                           row[1] in unique) for row in info)
    groups: dict[int, list] = {}
    for row in db.execute(f"PRAGMA foreign_key_list({quote(name)})").fetchall():
        groups.setdefault(row[0], []).append(row)
    keys = []
    for rows in groups.values():
        rows.sort(key=lambda r: r[1])
        parent = rows[0][2]
        targets = [r[4] for r in rows]
        if None in targets:  # REFERENCES parent, without naming its columns
            parent_info = db.execute(f"PRAGMA table_info({quote(parent)})").fetchall()
            targets = [r[1] for r in sorted(parent_info, key=lambda r: r[5]) if r[5]]
        keys.append((tuple(r[3] for r in rows), parent, tuple(targets)))
    return Table(name, columns, tuple(ForeignKey(*key) for key in keys))


def _resolve(tables: list[Table]) -> tuple[Table, ...]:
    """Check foreign keys, use each table's declared spelling and put parents first."""
    by_name = {t.name.lower(): t for t in tables}
    resolved = []
    for table in tables:
        keys = []
        for key in table.foreign_keys:
            parent = by_name.get(key.parent.lower())
            if parent is None:
                raise SchemaError(f"{table.name}: references '{key.parent}', which is not in the schema")
            names = {c.name.lower(): c.name for c in parent.columns}
            if (not key.parent_columns or len(key.parent_columns) != len(key.columns)
                    or any(c.lower() not in names for c in key.parent_columns)):
                raise SchemaError(f"{table.name}: its foreign key to '{parent.name}' "
                                  "does not match that table's columns")
            keys.append(ForeignKey(key.columns, parent.name,
                                   tuple(names[c.lower()] for c in key.parent_columns)))
        resolved.append(Table(table.name, table.columns, tuple(keys)))
    ordered: list[Table] = []
    waiting = resolved
    while waiting:
        done = {t.name for t in ordered}
        ready = [t for t in waiting if all(k.parent in done or k.parent == t.name
                                           for k in t.foreign_keys)]
        if not ready:
            names = ", ".join(t.name for t in waiting)
            raise SchemaError(f"Foreign keys form a circle ({names}); this is not supported yet")
        ordered += ready
        waiting = [t for t in waiting if t not in ready]
    return tuple(ordered)


def read_schema(text: str) -> Schema:
    """Return the tables declared in ``text``. Raises SchemaError with a line number."""
    if not isinstance(text, str) or not text.strip():
        raise SchemaError("The schema is empty")
    if len(text) > MAX_SCHEMA:
        raise SchemaError(f"The schema is longer than {MAX_SCHEMA:,} characters")
    db = sqlite3.connect(":memory:")
    try:
        db.set_authorizer(_authorize)
        kept = []
        for line, chunk in _statements(text):
            statement, skipped = _strip_leading(chunk)
            line += skipped
            if statement.strip(" \t\r\n;") == "":
                continue
            if not re.match(r"CREATE\s+TABLE\b", statement, re.I):
                raise SchemaError(f"Line {line}: only CREATE TABLE statements are supported")
            try:
                db.execute(statement)
            except sqlite3.DatabaseError as exc:
                reason = ("CREATE TABLE ... AS SELECT is not supported"
                          if "not authorized" in str(exc) else str(exc))
                raise SchemaError(f"Line {line}: SQLite could not read this table: {reason}") from exc
            kept.append(statement.rstrip().rstrip(";") + ";")
        db.set_authorizer(None)
        names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                          "AND name NOT LIKE 'sqlite\\_%' ESCAPE '\\' ORDER BY rowid")]
        if not names:
            raise SchemaError("The schema contains no CREATE TABLE statement")
        if len(names) > MAX_TABLES:
            raise SchemaError(f"At most {MAX_TABLES} tables are supported")
        return Schema("\n".join(kept), _resolve([_read_table(db, n) for n in names]))
    finally:
        db.close()

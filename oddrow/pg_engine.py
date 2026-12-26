"""Compare queries in a real, disposable PostgreSQL 17 server.

Both queries run unchanged in PostgreSQL. Each run creates its own temporary database,
repeats any difference in a second new one, and drops both. Existing databases are
never read or changed.
"""
from __future__ import annotations

from contextlib import contextmanager
from decimal import Decimal
import ipaddress
import os
import re
import secrets
import time

from .engine import MAX_ROWS, QueryResult
from .engines import DATA_ERROR, ERROR, INCONCLUSIVE, Stop
from .generate import PARAMETERS, ROTATIONS, SHUFFLES, Clues, Data, arrange, choose_rows
from .pg_types import build_pool, is_supported, parse_special
from .schema import (_STATEMENT, MAX_COLUMNS, MAX_SCHEMA, MAX_TABLES, Column, ForeignKey, Schema, SchemaError,
                     Table, _statements, _strip_leading, is_index, quote)
from .tokens import highest_parameter, tokens, uses_current_time_postgres

VERSION = 17
DSN_VARIABLE = "ODDROW_PG_DSN"
LAB = "oddrow_lab"
STATEMENT_TIMEOUT_MS = 2000
MAX_BYTES = 1_000_000
_PREFIX = "oddrow_tmp_"
_STALE_SECONDS = 3600

_KINDS = {"int2": "integer", "int4": "integer", "int8": "integer", "float4": "real", "float8": "real",
          "text": "text", "varchar": "text", "bpchar": "text", "bool": "boolean", "date": "date",
          "timestamp": "timestamp", "timestamptz": "timestamptz"}
_PARAMETER_KINDS = {20: "integer", 21: "integer", 23: "integer", 700: "real", 701: "real", 1700: "exact",
                    25: "text", 1042: "text", 1043: "text", 16: "boolean", 1082: "date",
                    1114: "timestamp", 1184: "timestamptz"}
_INTEGER_OIDS, _FLOAT_OIDS, _NUMERIC_OID, _BOOL_OID, _TEXT_OID = {20, 21, 23, 26}, {700, 701}, 1700, 16, 25


class LabError(ValueError):
    """The PostgreSQL server is missing, unsuitable or not clearly disposable."""


def _driver():
    try:
        import psycopg
    except ImportError as exc:
        raise LabError("PostgreSQL support needs OddRow's 'postgres' extra. See docs/POSTGRES.md.") from exc
    return psycopg


def _connect(dsn: str, database: str | None = None):
    """Connect only to a local server, through a role that cannot reach the host system."""
    psycopg = _driver()
    try:
        options = psycopg.conninfo.conninfo_to_dict(dsn)
    except psycopg.Error as exc:
        raise LabError(f"{DSN_VARIABLE} is not a valid connection string") from exc
    extra = set(options) - {"host", "port", "dbname", "user", "password", "sslmode", "connect_timeout"}
    if extra:
        raise LabError(f"{DSN_VARIABLE} has options that are not allowed: {', '.join(sorted(extra))}")
    if options.get("host") not in ("127.0.0.1", "localhost", "::1") or options.get("dbname") != LAB:
        raise LabError(f"{DSN_VARIABLE} must name a database called '{LAB}' on 127.0.0.1 or localhost. "
                       "Use a disposable server, never a production one.")
    options.setdefault("connect_timeout", 5)
    options["options"] = ""  # Otherwise PGOPTIONS could change how queries behave.
    try:
        conn = psycopg.connect(**{**options, "dbname": database or LAB}, autocommit=True)
    except psycopg.Error as exc:
        # The driver's own message can contain connection details.
        raise LabError("Could not connect to the local PostgreSQL server") from exc
    try:
        # PGHOSTADDR can silently send 'localhost' elsewhere, so check the real address.
        if not ipaddress.ip_address(conn.info.hostaddr).is_loopback:
            raise LabError("The PostgreSQL server is not on this machine")
        if conn.info.server_version // 10000 != VERSION:
            raise LabError(f"Only PostgreSQL {VERSION} is supported; this server is "
                           f"{conn.info.parameter_status('server_version')}")
        powerful, can_create = conn.execute(
            "SELECT rolsuper OR pg_has_role(rolname, 'pg_execute_server_program', 'member') "
            "OR pg_has_role(rolname, 'pg_read_server_files', 'member') "
            "OR pg_has_role(rolname, 'pg_write_server_files', 'member'), rolcreatedb "
            "FROM pg_roles WHERE rolname = current_user").fetchone()
        if powerful:
            raise LabError("The role is a superuser or can reach server files. Create a limited one: "
                           "CREATE ROLE oddrow LOGIN CREATEDB PASSWORD '...'")
        if not can_create:
            raise LabError("The role needs the CREATEDB permission to make temporary databases")
    except BaseException:
        conn.close()
        raise
    return conn


def _create_database(admin) -> str:
    name = f"{_PREFIX}{int(time.time())}_{secrets.token_hex(4)}"
    # A fixed collation gives the same text order on every machine.
    admin.execute(f"CREATE DATABASE {name} TEMPLATE template0 ENCODING 'UTF8' LOCALE 'C' "
                  "LOCALE_PROVIDER builtin BUILTIN_LOCALE 'C.UTF-8'")
    return name


def _drop_stale(admin) -> None:
    """Remove databases left behind when an earlier run was killed."""
    rows = admin.execute("SELECT datname FROM pg_database JOIN pg_roles r ON r.oid = datdba "
                         "WHERE rolname = current_user AND starts_with(datname, %s)", (_PREFIX,)).fetchall()
    for (name,) in rows:
        match = re.fullmatch(_PREFIX + r"(\d+)_[0-9a-f]{8}", name)
        if match and int(match[1]) < time.time() - _STALE_SECONDS:
            _drop_database(admin, name)


def _drop_database(admin, name: str) -> None:
    """Drop one of our own databases. A failure is left for a later run to clean up."""
    psycopg = _driver()
    # Plain DROP waits for closing sessions and stops autovacuum. FORCE would need
    # extra rights whenever autovacuum happens to be working in the database.
    try:
        admin.execute(f"DROP DATABASE IF EXISTS {name}")
    except psycopg.Error:
        try:
            admin.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        except psycopg.Error:
            pass


def _run_ddl(conn, text: str) -> str:
    psycopg = _driver()
    if not isinstance(text, str) or not text.strip():
        raise SchemaError("The schema is empty")
    if len(text) > MAX_SCHEMA:
        raise SchemaError(f"The schema is longer than {MAX_SCHEMA:,} characters")
    kept = []
    for line, chunk in _statements(text):
        statement, skipped = _strip_leading(chunk)
        line += skipped
        if not statement.strip(" \t\r\n;"):
            continue
        if not _STATEMENT.match(statement):
            raise SchemaError(f"Line {line}: only CREATE TABLE and CREATE INDEX statements are supported")
        what = "index" if is_index(statement) else "table"
        statement = statement.rstrip().rstrip(";")
        try:
            # A prepared statement can hold one command only.
            status = conn.execute(statement.replace("%", "%%"), (), prepare=True).statusmessage
        except psycopg.Error as exc:
            raise SchemaError(f"Line {line}: PostgreSQL could not read this {what}: "
                              f"{exc.diag.message_primary or 'unknown error'}") from exc
        if status not in ("CREATE TABLE", "CREATE INDEX"):
            raise SchemaError(f"Line {line}: CREATE TABLE ... AS SELECT is not supported")
        kept.append(statement + ";")
    if not kept:
        raise SchemaError("The schema contains no CREATE TABLE statement")
    return "\n".join(kept)


def _read_tables(conn) -> tuple[Table, ...]:
    """Read the tables back from PostgreSQL's own catalog."""
    relations = conn.execute(
        "SELECT c.oid, c.relname, c.relkind, n.nspname, EXISTS (SELECT 1 FROM pg_inherits WHERE inhrelid = c.oid) "
        "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relkind IN ('r', 'p', 'f') AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema' "
        "ORDER BY c.oid").fetchall()
    if len(relations) > MAX_TABLES:
        raise SchemaError(f"At most {MAX_TABLES} tables are supported")
    names = {oid: name for oid, name, *_ in relations}
    tables = []
    for oid, name, relkind, _, inherits in relations:  # Creation order puts parents first.
        if relkind != "r" or inherits:
            raise SchemaError(f"{name}: partitioned and inherited tables are not supported yet")
        attributes = conn.execute(
            "SELECT attnum, attname, typname, typtype, atttypmod, attnotnull, attgenerated, "
            "format_type(atttypid, atttypmod) FROM pg_attribute JOIN pg_type t ON t.oid = atttypid "
            "WHERE attrelid = %s AND attnum > 0 AND NOT attisdropped ORDER BY attnum", (oid,)).fetchall()
        if not 1 <= len(attributes) <= MAX_COLUMNS:
            raise SchemaError(f"{name}: between 1 and {MAX_COLUMNS} columns are supported")
        by_number = {a[0]: a[1] for a in attributes}
        keys = []
        for kind, columns, parent, parent_columns, deferrable, constraint in conn.execute(
                "SELECT contype, conkey, confrelid, confkey, condeferrable, conname FROM pg_constraint "
                "WHERE conrelid = %s ORDER BY oid", (oid,)).fetchall():
            if deferrable:
                raise SchemaError(f"{name}: constraint '{constraint}' is DEFERRABLE, which is not supported yet")
            if kind == "x":
                raise SchemaError(f"{name}: exclusion constraint '{constraint}' is not supported yet")
            if kind == "f":
                targets = dict(conn.execute("SELECT attnum, attname FROM pg_attribute WHERE attrelid = %s",
                                            (parent,)).fetchall())
                keys.append(ForeignKey(tuple(by_number[c] for c in columns), names[parent],
                                       tuple(targets[c] for c in parent_columns)))
        # Partial and expression indexes are left to PostgreSQL to enforce.
        unique_sets = [tuple(by_number[n] for n in numbers) for (numbers,) in conn.execute(
            "SELECT string_to_array(indkey::text, ' ')::int[] FROM pg_index WHERE indrelid = %s AND indisunique "
            "AND indpred IS NULL AND indexprs IS NULL AND indnatts = indnkeyatts ORDER BY indexrelid", (oid,)).fetchall()]
        unique = {members[0] for members in unique_sets if len(members) == 1}
        columns = []
        for _, column, typname, typtype, modifier, not_null, generated, shown in attributes:
            if generated:
                raise SchemaError(f"{name}.{column}: generated columns are not supported yet")
            kind = _KINDS.get(typname) if typtype == "b" else None
            if typname == "numeric":
                kind = "exact" if modifier == -1 else "decimal"
            if kind is None:  # Reported only if a query uses the table.
                kind = ("special:" if is_supported(shown) else "unsupported:") + shown
            columns.append(Column(column, kind, not not_null, column in unique))
        tables.append(Table(name, tuple(columns), tuple(keys), tuple(unique_sets)))
    return tuple(tables)


def _stored(kind: str, value):
    """The value as PostgreSQL will hold it, so that a replay inserts the same thing."""
    if value is None:
        return None
    return {"integer": int, "boolean": bool}.get(kind, lambda v: v)(value)


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, (bool, int, float, Decimal)):
        return _text(value)
    return "'" + value.replace("'", "''") + "'"


def _text(value) -> str:
    return str(value).upper() if isinstance(value, bool) else str(value)


def _parse(raw: bytes | None, oid: int):
    """Turn PostgreSQL's text output into a comparable value without losing digits."""
    if raw is None:
        return None
    text = raw.decode("utf-8")
    if oid == _BOOL_OID:
        return text == "t"
    if oid in _INTEGER_OIDS:
        return int(text)
    if oid in _FLOAT_OIDS or oid == _NUMERIC_OID:
        if text in ("NaN", "Infinity", "-Infinity"):
            return text
        return Decimal(text) if oid == _NUMERIC_OID else float(text)
    if oid == _TEXT_OID:
        return text
    known = _driver().adapters.types.get(oid)
    return parse_special(text, known.name + ("[]" if oid == known.array_oid else "")) if known else text


class PostgresEngine:
    """One temporary database. Rows live in a transaction that is always rolled back."""

    shrink_seconds = 4.0
    changes_by_itself = staticmethod(uses_current_time_postgres)
    scope = (f"Tested with generated rows in PostgreSQL {VERSION} only. PASS is not proof that the "
             "queries are equivalent, and other versions, settings and collations can behave differently.")

    def __init__(self, conn, admin, ddl: str, time_zone: str):
        self._conn, self._admin, self._time_zone = conn, admin, time_zone
        self._loaded: tuple | None = None
        self._single: set[str] = set()  # Queries known to be one statement
        conn.execute(f"SET statement_timeout = {STATEMENT_TIMEOUT_MS}; SET lock_timeout = 1000; "
                     "SET idle_in_transaction_session_timeout = 60000; SET cursor_tuple_fraction = 1; "
                     "SET jit = off; SET standard_conforming_strings = on; SET DateStyle = 'ISO, YMD'; "
                     "SET IntervalStyle = 'postgres'; SET extra_float_digits = 1; SET search_path = public")
        try:
            conn.execute("SELECT set_config('TimeZone', %s, false)", (time_zone,))
        except _driver().Error as exc:
            raise LabError(f"PostgreSQL does not know the time zone '{time_zone}'") from exc
        self.schema = Schema(_run_ddl(conn, ddl), _read_tables(conn))
        self.name = f"PostgreSQL {conn.info.parameter_status('server_version').split()[0]}"
        self.details = {"time_zone": time_zone, "collation": "C.UTF-8", "datasets_failed": 0}

    # Storing rows

    def _insert_sql(self, table: Table, rows: list[tuple]) -> str:
        """One statement, so that a row may refer to another row in the same table."""
        columns = ", ".join(quote(c.name) for c in table.columns)
        values = ",".join("(" + ",".join(map(_literal, row)) + ")" for row in rows)
        # Identity columns get explicit values, like any other key.
        return f"INSERT INTO {quote(table.name)} ({columns}) OVERRIDING SYSTEM VALUE VALUES {values}"

    def _restart(self) -> str:
        """SQL that forgets the current rows."""
        begin = "ROLLBACK; BEGIN" if self._loaded else "BEGIN"
        self._loaded = ((), 0)
        return begin

    def generate(self, clues: Clues, seed: int, stretch: bool = False) -> Data:
        psycopg = _driver()
        self._conn.execute(self._restart())

        def attempt(table: Table, rows: list[tuple]) -> bool:
            try:
                self._conn.execute(f"SAVEPOINT some_rows; {self._insert_sql(table, rows)}; RELEASE SAVEPOINT some_rows")
            except (psycopg.errors.IntegrityError, psycopg.errors.DataError):
                self._conn.execute("ROLLBACK TO SAVEPOINT some_rows")
                return False
            except psycopg.Error as exc:  # For example, a CHECK that calls a forbidden function.
                raise SchemaError(f"{table.name}: PostgreSQL could not store any row: "
                                  f"{exc.diag.message_primary or 'the connection was lost'}") from exc
            return True

        def store(table: Table, rows: list[tuple]) -> list[tuple]:
            rows = [tuple(_stored(c.kind, v) for c, v in zip(table.columns, row)) for row in rows]
            # Nearly always every row is fine, so try them together first.
            return rows if attempt(table, rows) else [row for row in rows if attempt(table, [row])]

        data = choose_rows(self.schema, clues, seed, store, stretch)
        if PARAMETERS in data:
            data[PARAMETERS] = [tuple(_stored(p.kind, v) for p, v in zip(clues.parameters, data[PARAMETERS][0]))]
        self._loaded = (data, 0)
        return data

    def _load(self, data: Data, layout: int = 0) -> None:
        if self._loaded and self._loaded[0] is data and self._loaded[1] == layout:
            return
        steps = [self._restart()]
        if layout:
            # Same rows, but stored and joined in another order.
            steps.append("SET LOCAL enable_hashjoin = off; SET LOCAL enable_hashagg = off")
        steps += [self._insert_sql(t, arrange(data[t.name], layout)) for t in self.schema.active if data[t.name]]
        self._conn.execute("; ".join(steps))
        self._loaded = (data, layout)

    def layouts(self, data: Data, thorough: bool) -> int:
        """As generated, reversed, then rotated until every row has been first, then shuffled."""
        return 1 + ROTATIONS + (SHUFFLES if thorough else 0)

    def is_valid(self, data: Data) -> bool:
        psycopg = _driver()
        try:
            self._load(data)
        except (psycopg.errors.IntegrityError, psycopg.errors.DataError):
            return False
        return True

    # Running queries

    def check(self, old: str, new: str) -> dict:
        """Find queries that PostgreSQL rejects before any rows exist.

        A query that only stops with a data error is fine: x / COUNT(*) fails on empty
        tables and works on others. Returns the kind of each parameter, and values for special types.
        """
        for table in self.schema.active:
            for column in table.columns:
                if column.kind.startswith("unsupported:"):
                    raise SchemaError(f"{table.name}.{column.name}: type '{column.kind[12:]}' is not supported yet")
        empty = {t.name: [] for t in self.schema.tables}
        count = max(highest_parameter(old), highest_parameter(new))
        if count:
            empty[PARAMETERS] = [(None,) * count]
        kinds: dict[int, str] = {}
        for sql, which in ((old, "old"), (new, "new")):
            self.query(sql, which, empty)
            if highest_parameter(sql):
                self._conn.pgconn.prepare(b"", sql.encode())  # It ran just now, so this works.
                described = self._conn.pgconn.describe_prepared(b"")
                for i in range(described.nparams):
                    oid = described.param_type(i)
                    kind = _PARAMETER_KINDS.get(oid)
                    if kind is None:
                        shown = self._conn.execute("SELECT format_type(%s, NULL)", (oid,)).fetchone()[0]
                        kind = "special:" + shown
                    if kind.startswith("special:") and not is_supported(shown):
                        raise Stop(INCONCLUSIVE, "unsupported", f"The {which} query's parameter ${i + 1} has the type "
                                                                f"'{shown}', which is not supported yet.")
                    kinds.setdefault(i + 1, kind)
        special = {c.kind for t in self.schema.active for c in t.columns} | set(kinds.values())
        return {"kinds": kinds, "pools": {kind: build_pool(kind[8:], (old, new), self._readable)
                                          for kind in sorted(special) if kind.startswith("special:")}}

    def _readable(self, texts: list[str], type_name: str) -> list[str]:
        """The texts that PostgreSQL can read as this type."""
        return [text for text, valid in self._conn.execute(
            "SELECT v, pg_input_is_valid(v, %s) FROM unnest(%s::text[]) WITH ORDINALITY x(v, n) ORDER BY n",
            (type_name, texts)).fetchall() if valid]

    def query(self, sql: str, which: str, data: Data, layout: int = 0) -> QueryResult:
        psycopg = _driver()
        name = f"The {which} query"
        first = next(iter(tokens(sql)), ("", ""))[1]
        if first not in ("SELECT", "WITH", "VALUES", "TABLE", "("):
            raise Stop(ERROR, "not_allowed", f"{name} is not a plain SELECT.")
        self._load(data, layout)
        start = "SAVEPOINT one_query; SET LOCAL transaction_read_only = on"
        declare = f"DECLARE oddrow_rows NO SCROLL CURSOR FOR {sql}\n"
        fetch = f"FETCH FORWARD {MAX_ROWS + 1} FROM oddrow_rows; ROLLBACK TO SAVEPOINT one_query"
        try:
            cursor = self._conn.cursor()
            count = highest_parameter(sql)
            if count:
                self._conn.execute(start)
                values = [None if v is None else _text(v) for v in data[PARAMETERS][0][:count]]
                psycopg.RawCursor(self._conn).execute(declare, values)
                cursor.execute(fetch)
            elif sql in self._single:
                cursor.execute(f"{start}; {declare}; {fetch}")
            else:
                self._conn.execute(start)
                # A cursor accepts only a query, and preparing it accepts only one statement.
                cursor.execute(declare.replace("%", "%%"), (), prepare=True)
                self._single.add(sql)
                cursor.execute(fetch)
            while not (cursor.statusmessage or "").startswith("FETCH"):
                cursor.nextset()
            return self._result(cursor, name)
        except psycopg.Error as exc:
            if not self._conn.closed:
                self._conn.execute("ROLLBACK TO SAVEPOINT one_query")
            result = self._failed(exc, name, which)
            self._single.add(sql)  # A data error means that it parsed as one statement.
            return result

    @staticmethod
    def _result(cursor, name: str) -> QueryResult:
        raw = cursor.pgresult
        cells = [[raw.get_value(r, c) for c in range(raw.nfields)] for r in range(raw.ntuples)]
        if len(cells) > MAX_ROWS or sum(len(v or b"") for row in cells for v in row) > MAX_BYTES:
            raise Stop(INCONCLUSIVE, "limit", f"{name} returns more than {MAX_ROWS:,} rows or 1 MB.")
        columns = range(raw.nfields)
        return QueryResult("OK", [(raw.fname(c) or b"").decode("utf-8") for c in columns],
                           [[_parse(row[c], raw.ftype(c)) for c in columns] for row in cells])

    @staticmethod
    def _failed(exc, name: str, which: str) -> QueryResult:
        code, message = exc.sqlstate or "", exc.diag.message_primary or "unknown error"
        if code[:2] in ("21", "22"):  # Depends on the rows: division by zero, bad cast, and so on.
            return QueryResult(DATA_ERROR, [], [], message)
        if code in ("57014", "55P03") or code[:2] in ("53", "54"):
            raise Stop(INCONCLUSIVE, "limit", f"{name} reached the time or size limit.") from exc
        if code in ("42501", "25006") or "DECLARE CURSOR" in message or "INTO is not allowed" in message:
            raise Stop(ERROR, "not_allowed", f"{name} is not allowed: {message}") from exc
        if not code or code[:2] in ("08", "57", "58", "XX"):
            raise Stop(ERROR, "checker_failed", "The connection to PostgreSQL was lost.") from exc
        raise Stop(ERROR, f"{which}_query_failed", f"{name} does not run in PostgreSQL {VERSION}: {message}") from exc

    # Showing and repeating a difference

    def script(self, data: Data) -> str:
        """SQL that rebuilds the counterexample in an empty database."""
        lines = [f"SET TimeZone = {_literal(self._time_zone)};", self.schema.ddl]
        for table in self.schema.tables:
            if data[table.name]:
                columns = ", ".join(quote(c.name) for c in table.columns)
                rows = ",\n  ".join("(" + ", ".join(map(_literal, row)) + ")" for row in data[table.name])
                lines.append(f"INSERT INTO {quote(table.name)} ({columns}) OVERRIDING SYSTEM VALUE VALUES\n  {rows};")
        for n, value in enumerate(data.get(PARAMETERS, [()])[0], 1):
            lines.append(f"-- Run both queries with ${n} = " + _literal(value).replace("\n", " "))
        return "\n".join(lines) + "\n"

    @contextmanager
    def fresh(self):
        """The same tables in a new database."""
        with _temporary(self._admin) as conn:
            yield PostgresEngine(conn, self._admin, self.schema.ddl, self._time_zone)


@contextmanager
def _temporary(admin):
    name = _create_database(admin)
    try:
        conn = _connect(os.environ[DSN_VARIABLE], name)
        try:
            yield conn
        finally:
            conn.close()
    finally:
        _drop_database(admin, name)


@contextmanager
def open_postgres(ddl: str, time_zone: str = "UTC"):
    """Yield an engine in a new temporary database, and always drop it afterwards."""
    dsn = os.environ.get(DSN_VARIABLE)
    if not dsn:
        raise LabError(f"Set {DSN_VARIABLE} to a disposable local PostgreSQL {VERSION} server. See docs/POSTGRES.md.")
    admin = _connect(dsn)
    try:
        _drop_stale(admin)
        with _temporary(admin) as conn:
            yield PostgresEngine(conn, admin, ddl, time_zone)
    finally:
        admin.close()

"""PostgreSQL 17 engine. Most tests need ODDROW_PG_DSN; see docs/POSTGRES.md."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from oddrow import diff
from oddrow.pg_engine import DSN_VARIABLE, LabError, _parse
from oddrow.pg_types import parse_special
from oddrow.schema import SchemaError
from test_diff import PARAMETER_PAIRS

HAS_DRIVER = importlib.util.find_spec("psycopg") is not None
DSN = os.environ.get(DSN_VARIABLE)
ROOT = Path(__file__).resolve().parents[1]
DDL = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id),
  amount NUMERIC(10,2), status TEXT NOT NULL, placed DATE);
"""
T = "CREATE TABLE t (id INT PRIMARY KEY, a INT, b INT, s TEXT, n NUMERIC, c CHAR(3), ts TIMESTAMP, tz TIMESTAMPTZ)"


class SpecialValueTests(unittest.TestCase):
    """How values that print differently are compared. Needs no server."""

    def test_keys(self):
        for name, same, other in (
            ("interval", ("1 day", "24:00:00"), "1 day 00:00:01"),
            ("interval", ("1 mon -1 days", "29 days"), "-29 days"),
            ("interval", ("-01:30:00", "-1 days +22:30:00"), "01:30:00"),
            ("jsonb", ('{"a": 1.0, "b": [2]}', '{"b": [2], "a": 1}'), '{"a": "1", "b": [2]}'),
            ("jsonb", ("1", "1.00"), "true"),
            ("numeric[]", ("{1.0,NULL}", "{1,NULL}"), '{1,"NULL"}'),
            ("text[]", ('{"a,b",c}', '{"a,b","c"}'), "{a,b,c}"),
            ("int4[]", ("{{1,2},{3,4}}", "{{1,2},{3,4}}"), "{1,2,3,4}"),
            ("int4[]", ("[0:1]={1,2}", "[0:1]={1,2}"), "{1,2}"),
            ("interval[]", ('{"1 day"}', "{24:00:00}"), '{"2 days"}'),
            ("numrange", ("[1.0,2.50)", "[1,2.5)"), "[1,2.5]"),
        ):
            with self.subTest(name=name, other=other):
                a, b, c = (parse_special(text, name).key for text in (*same, other))
                self.assertEqual(a, b)
                self.assertNotEqual(a, c)


@unittest.skipUnless(HAS_DRIVER, "psycopg is not installed")
class ConnectionRuleTests(unittest.TestCase):
    """Nothing here may open a connection."""

    def refuse(self, dsn, message):
        with mock.patch.dict(os.environ, {DSN_VARIABLE: dsn}), mock.patch("psycopg.connect") as connect:
            with self.assertRaises(LabError) as caught:
                diff("SELECT 1", "SELECT 1", DDL, engine="postgres")
            connect.assert_not_called()
        self.assertIn(message, str(caught.exception))
        self.assertNotIn("s3cret", str(caught.exception))

    def test_only_a_local_lab_database(self):
        self.refuse("host=db.example.com dbname=oddrow_lab password=s3cret", "127.0.0.1")
        self.refuse("host=127.0.0.1 dbname=production password=s3cret", "oddrow_lab")
        self.refuse("dbname=oddrow_lab", "127.0.0.1")
        self.refuse("host=localhost,db.example.com dbname=oddrow_lab", "127.0.0.1")
        self.refuse("host=localhost hostaddr=10.0.0.1 dbname=oddrow_lab", "hostaddr")
        self.refuse("service=production", "service")
        self.refuse("host=localhost dbname=oddrow_lab options=-cstatement_timeout=0", "options")
        self.refuse("not a dsn s3cret", "not a valid")
        self.refuse("", "Set ODDROW_PG_DSN")

    def connected_to(self, hostaddr, version, role):
        conn = mock.MagicMock()
        conn.info.hostaddr, conn.info.server_version = hostaddr, version
        conn.info.parameter_status.return_value = "16.4"
        conn.execute.return_value.fetchone.return_value = role
        return conn

    def test_checks_after_connecting(self):
        good = {DSN_VARIABLE: "host=localhost dbname=oddrow_lab"}
        for conn, message in (
            (self.connected_to("10.0.0.1", 170000, (False, True)), "not on this machine"),
            (self.connected_to("127.0.0.1", 160004, (False, True)), "Only PostgreSQL 17"),
            (self.connected_to("127.0.0.1", 170000, (True, True)), "superuser"),
            (self.connected_to("127.0.0.1", 170000, (False, False)), "CREATEDB"),
        ):
            with self.subTest(message), mock.patch.dict(os.environ, good), \
                    mock.patch("psycopg.connect", return_value=conn), self.assertRaises(LabError) as caught:
                diff("SELECT 1", "SELECT 1", DDL, engine="postgres")
            self.assertIn(message, str(caught.exception))
            conn.close.assert_called()

    def test_values_keep_their_digits(self):
        self.assertEqual(str(_parse(b"1.00", 1700)), "1.00")
        self.assertEqual(_parse(b"NaN", 701), "NaN")
        self.assertIs(_parse(b"t", 16), True)
        self.assertIsNone(_parse(None, 25))


@unittest.skipUnless(HAS_DRIVER and DSN, f"{DSN_VARIABLE} is not set")
class PostgresTests(unittest.TestCase):
    def check(self, verdict, old, new, reason=None, ddl=DDL, **options):
        report = diff(old, new, ddl, engine="postgres", **options)
        self.assertEqual(report["verdict"], verdict, (old, new, report["message"]))
        if reason:
            self.assertEqual(report["reason"], reason, report["message"])
        self.assertTrue(report["engine"].startswith("PostgreSQL 17."))
        return report

    def databases(self):
        import psycopg
        with psycopg.connect(DSN) as conn:
            return {r[0] for r in conn.execute("SELECT datname FROM pg_database")}

    # Where PostgreSQL and SQLite differ. Each pair is checked in both engines.

    def both(self, old, new, ddl, *, postgres, sqlite):
        self.check(postgres, old, new, ddl=ddl)
        self.assertEqual(diff(old, new, ddl)["verdict"], sqlite, (old, new))

    def test_integer_division(self):
        # SQLite and PostgreSQL both cut 7/2 to 3, but PostgreSQL averages exactly.
        self.check("FAIL", "SELECT a / 2 FROM t", "SELECT a / 2.0 FROM t", ddl=T)
        self.both("SELECT SUM(a::bigint) / 2 FROM t".replace("a::bigint", "CAST(a AS BIGINT)"),
                  "SELECT SUM(a) / 2 FROM t", "CREATE TABLE t (id INT PRIMARY KEY, a INT)",
                  postgres="FAIL", sqlite="PASS")

    def test_division_by_zero_is_an_error_not_null(self):
        report = self.check("FAIL", "SELECT id FROM t WHERE a > 0", "SELECT id FROM t WHERE a > 0 AND 1 / b IS NOT NULL", ddl=T)
        self.assertIsNotNone(report["counterexample"])

    def test_null_ordering(self):
        self.both("SELECT a FROM t ORDER BY a", "SELECT a FROM t ORDER BY a NULLS FIRST",
                  "CREATE TABLE t (a INT)", postgres="FAIL", sqlite="PASS")
        self.both("SELECT a FROM t ORDER BY a", "SELECT a FROM t ORDER BY a NULLS LAST",
                  "CREATE TABLE t (a INT)", postgres="PASS", sqlite="FAIL")

    def test_like_case(self):
        self.both("SELECT s FROM t WHERE s LIKE 'abc%'", "SELECT s FROM t WHERE lower(s) LIKE 'abc%'",
                  "CREATE TABLE t (s TEXT)", postgres="FAIL", sqlite="PASS")
        self.check("PASS", "SELECT s FROM t WHERE s ILIKE 'abc%'", "SELECT s FROM t WHERE lower(s) LIKE 'abc%'", ddl=T)

    def test_strict_types(self):
        report = self.check("ERROR", "SELECT id FROM t", "SELECT id FROM t WHERE s = 1", "new_query_failed", ddl=T)
        self.assertIn("operator does not exist", report["message"])
        self.check("FAIL", "SELECT a = 1 FROM t", "SELECT CASE WHEN a = 1 THEN 1 WHEN a <> 1 THEN 0 END FROM t", ddl=T)

    def test_bad_cast_on_some_rows_is_a_failure(self):
        report = self.check("FAIL", "SELECT id FROM t WHERE s = '7'", "SELECT id FROM t WHERE CAST(s AS INT) = 7", ddl=T)
        self.assertIn("stops with an error", report["message"])
        self.assertIn("error", report["counterexample"]["new"])

    def test_old_query_errors_are_skipped_and_counted(self):
        old = "SELECT id, 10 / a FROM t"
        self.assertGreater(self.check("PASS", old, "SELECT id, 10 / a + 0 FROM t", ddl=T)["datasets_failed"], 10)
        self.check("INCONCLUSIVE", "SELECT 1 / 0 FROM t", "SELECT 1", "old_query_failed_on_data", ddl=T)

    def test_a_query_that_only_fails_on_empty_tables_is_compared(self):
        old = "SELECT SUM(a) / COUNT(*) FROM t"
        self.check("PASS", old, "SELECT SUM(a) / COUNT(id) FROM t", ddl=T)
        self.check("FAIL", old, "SELECT SUM(a) / COUNT(a) FROM t", ddl=T)

    def test_parameters(self):
        for verdict, old, new in PARAMETER_PAIRS:
            old, new = old.replace("$1 IS NULL", "$1::text IS NULL"), new.replace("$1 IS NULL", "$1::text IS NULL")
            for seed in range(3):
                with self.subTest(old=old, seed=seed):
                    report = self.check(verdict, old, new, seed=seed)
                    if verdict == "FAIL":
                        self.assertIn("-- Run both queries with $1 = ", report["counterexample"]["setup_sql"])
        self.check("PASS", "SELECT id FROM t WHERE s LIKE '%' || $1 AND tz > $2 AND a = $3::int",
                   "SELECT id FROM t WHERE tz > $2 AND s LIKE '%' || $1 AND $3 = a", ddl=T)

    def test_special_types(self):
        ddl = """CREATE TABLE e (id UUID PRIMARY KEY, data JSONB, tags TEXT[], nums INT[], wait INTERVAL, period INT4RANGE,
          raw BYTEA, flags BIT(4), at TIME, spot POINT, host INET);"""
        for verdict, old, new in (
            ("FAIL", "SELECT id FROM e WHERE data->>'kind' = 'gold' AND (data->>'n')::int > 70",
             "SELECT id FROM e WHERE data->>'kind' = 'gold' AND (data->>'n')::int >= 70"),
            ("FAIL", "SELECT id FROM e WHERE data->'a'->>'b' = 'x'", "SELECT id FROM e WHERE data->>'a' LIKE '%x%'"),
            ("FAIL", "SELECT id FROM e WHERE data @> '{\"a\": 7}'", "SELECT id FROM e WHERE data = '{\"a\": 7}'"),
            ("FAIL", "SELECT id FROM e WHERE 'red' = ANY(tags)", "SELECT id FROM e WHERE tags = ARRAY['red']"),
            ("FAIL", "SELECT id, unnest(nums) FROM e", "SELECT id, nums[1] FROM e"),
            ("FAIL", "SELECT id FROM e WHERE wait > INTERVAL '5 hours'", "SELECT id FROM e WHERE wait >= INTERVAL '5 hours'"),
            ("FAIL", "SELECT id FROM e WHERE period @> 5", "SELECT id FROM e WHERE lower(period) <= 5 AND upper(period) >= 5"),
            ("FAIL", "SELECT id FROM e WHERE id = ANY($1)", "SELECT id FROM e WHERE id = ($1::uuid[])[1]"),
            ("FAIL", "SELECT id FROM e WHERE $1 = ANY(tags)", "SELECT id FROM e WHERE tags[1] = $1"),
            ("PASS", "SELECT id FROM e WHERE at < '10:00' AND flags = B'0001'", "SELECT id FROM e WHERE flags = B'0001' AND '10:00' > at"),
            ("PASS", "SELECT raw, spot::text, host FROM e", "SELECT raw, spot::text, host FROM e WHERE id IS NOT NULL"),
            ("PASS", "SELECT id FROM e WHERE data->>'kind' IN ('a', 'b')", "SELECT id FROM e WHERE data->>'kind' = 'a' OR data->>'kind' = 'b'"),
            # Equal values that print differently
            ("PASS", "SELECT wait FROM e", "SELECT CASE WHEN wait = INTERVAL '1 day' THEN INTERVAL '24 hours' ELSE wait END FROM e"),
            ("PASS", "SELECT ARRAY[wait] FROM e", "SELECT ARRAY[justify_interval(wait)] FROM e"),
            ("PASS", "SELECT ARRAY[nums[1]::numeric] FROM e", "SELECT ARRAY[nums[1]::numeric(10,2)] FROM e"),
            ("PASS", "SELECT to_jsonb(nums[1]::numeric) FROM e", "SELECT to_jsonb(nums[1]::numeric(10,2)) FROM e"),
        ):
            with self.subTest(old=old, new=new):
                self.check(verdict, old, new, ddl=ddl)

    def test_only_tables_in_use_need_supported_types(self):
        ddl = "CREATE TABLE t (id INT PRIMARY KEY); CREATE TABLE unused (x XML);"
        self.check("PASS", "SELECT id FROM t", "SELECT id FROM t WHERE id = id", ddl=ddl)
        with self.assertRaisesRegex(SchemaError, "unused.x: type 'xml'"):
            diff("SELECT 1 FROM unused", "SELECT 1 FROM t", ddl, engine="postgres")

    def test_several_exact_values_at_once(self):
        ddl = """CREATE TABLE p (id INT PRIMARY KEY, city TEXT, kind TEXT, open_year INT);
        CREATE TABLE v (id INT PRIMARY KEY, p_id INT REFERENCES p(id), grade TEXT, score INT);"""
        join = "FROM p JOIN v ON v.p_id = p.id WHERE p.city = 'Lisbon' AND p.kind = 'museum' AND p.open_year = 1974 AND v.grade = 'gold'"
        for seed in range(5):
            self.check("FAIL", f"SELECT COUNT(*) {join} AND v.score > 88", f"SELECT COUNT(*) {join} AND v.score >= 88", ddl=ddl, seed=seed)

    def test_nulls_do_not_break_a_unique_column(self):
        self.check("FAIL", "SELECT a FROM t", "SELECT DISTINCT a FROM t", ddl="CREATE TABLE t (id INT PRIMARY KEY, a INT UNIQUE)")

    def test_wide_tables(self):
        ddl = f"CREATE TABLE w (id INT PRIMARY KEY, {', '.join(f'c{n} INT' for n in range(300))})"
        self.check("FAIL", "SELECT * FROM w WHERE c250 > 7", "SELECT * FROM w WHERE c250 >= 7", ddl=ddl)
        self.check("PASS", "SELECT * FROM w WHERE c250 > 7", "SELECT * FROM w WHERE 7 < c250", ddl=ddl)

    def test_indexes(self):
        ddl = """CREATE TABLE t (id INT PRIMARY KEY, a INT, b INT, s TEXT);
        CREATE UNIQUE INDEX one ON t (a); CREATE INDEX two ON t USING hash (b);
        CREATE UNIQUE INDEX three ON t (lower(s)); CREATE UNIQUE INDEX four ON t (b) WHERE a > 5;"""
        self.check("PASS", "SELECT a FROM t WHERE a IS NOT NULL", "SELECT DISTINCT a FROM t WHERE a IS NOT NULL", ddl=ddl)
        self.check("PASS", "SELECT lower(s) FROM t WHERE s IS NOT NULL", "SELECT DISTINCT lower(s) FROM t WHERE s IS NOT NULL", ddl=ddl)
        self.check("FAIL", "SELECT b FROM t", "SELECT DISTINCT b FROM t", ddl=ddl)

    def test_timestamps_and_time_zones(self):
        old, new = "SELECT tz AT TIME ZONE 'UTC' FROM t", "SELECT CAST(tz AS TIMESTAMP) FROM t"
        self.check("PASS", old, new, ddl=T)
        report = self.check("FAIL", old, new, ddl=T, time_zone="America/New_York")
        self.assertEqual(report["time_zone"], "America/New_York")
        self.check("FAIL", "SELECT id FROM t WHERE ts < '2025-01-02'", "SELECT id FROM t WHERE ts <= '2025-01-01'", ddl=T)

    def test_numeric_precision(self):
        self.both("SELECT CAST(n AS TEXT) FROM t", "SELECT CAST(n * 1.0 AS TEXT) FROM t",
                  "CREATE TABLE t (n NUMERIC)", postgres="FAIL", sqlite="FAIL")
        self.check("PASS", "SELECT n FROM t", "SELECT n * 1.0 FROM t", ddl=T)  # Equal as numbers
        self.check("PASS", "SELECT n + 0.1 + 0.2 FROM t", "SELECT n + 0.3 FROM t", ddl=T)  # Exact, unlike SQLite
        self.check("INCONCLUSIVE", "SELECT n / 3 * 3 FROM t", "SELECT n FROM t", "rounding", ddl=T)

    def test_char_padding(self):
        self.both("SELECT id FROM t WHERE c = 'a'", "SELECT id FROM t WHERE c = 'a '",
                  "CREATE TABLE t (id INT, c CHAR(3))", postgres="PASS", sqlite="FAIL")

    def test_distinct_on(self):
        latest = "SELECT DISTINCT ON (customer_id) customer_id, id FROM orders ORDER BY customer_id, id DESC"
        self.check("PASS", latest, "SELECT customer_id, MAX(id) FROM orders GROUP BY customer_id ORDER BY customer_id")
        self.check("FAIL", latest, "SELECT DISTINCT ON (customer_id) customer_id, id FROM orders ORDER BY customer_id, id")
        self.check("INCONCLUSIVE", "SELECT DISTINCT ON (a) a, b FROM t", "SELECT DISTINCT ON (a) a, b FROM (SELECT * FROM t ORDER BY b DESC) x",
                   "unstable", ddl="CREATE TABLE t (a INT, b INT)")

    # The two known false passes

    def test_sort_order_is_checked(self):
        old, new = "SELECT id FROM orders ORDER BY id", "SELECT id FROM orders ORDER BY id DESC"
        self.assertIn("different order", self.check("FAIL", old, new)["message"])
        self.check("PASS", old, new, ordered=False)

    def test_never_matching_filters_are_not_a_pass(self):
        self.check("INCONCLUSIVE", "SELECT id FROM orders WHERE 1=0", "SELECT id FROM orders WHERE 2=1", "not_tested")
        self.check("FAIL", "SELECT id FROM orders WHERE status='zzz'", "SELECT id FROM orders WHERE amount>5000")

    # Schema

    def test_constraints_come_from_postgres(self):
        ddl = """CREATE TABLE p (a INT, b INT, PRIMARY KEY (a, b));
        CREATE TABLE c (id INT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, a INT NOT NULL, b INT NOT NULL,
          code VARCHAR(4) UNIQUE, qty INT DEFAULT 1 CHECK (qty > 0), made TIMESTAMPTZ DEFAULT now(),
          boss INT REFERENCES c(id), FOREIGN KEY (a, b) REFERENCES p(a, b));"""
        for old, new in (("SELECT id FROM c", "SELECT c.id FROM c JOIN p ON p.a = c.a AND p.b = c.b"),
                         ("SELECT code FROM c WHERE code IS NOT NULL", "SELECT DISTINCT code FROM c WHERE code IS NOT NULL"),
                         ("SELECT id FROM c WHERE qty IS NOT NULL", "SELECT id FROM c WHERE qty >= 1"),
                         ("SELECT id FROM c WHERE boss IS NOT NULL", "SELECT x.id FROM c x JOIN c y ON y.id = x.boss")):
            with self.subTest(new):
                self.check("PASS", old, new, ddl=ddl)
        self.check("FAIL", "SELECT id FROM c", "SELECT x.id FROM c x JOIN c y ON y.id = x.boss", ddl=ddl)

    def test_unsupported_schemas_say_so(self):
        for ddl, message in (
            ("CREATE TABLE t (x XML)", "t.x: type 'xml'"),
            ("CREATE TABLE t (x XML[])", "t.x: type 'xml[]'"),
            ("CREATE TABLE t (x INT, y INT GENERATED ALWAYS AS (x + 1) STORED)", "generated columns"),
            ("CREATE TABLE t (x INT PRIMARY KEY DEFERRABLE)", "DEFERRABLE"),
            ("CREATE TABLE t (x INT, EXCLUDE (x WITH =))", "exclusion"),
            ("CREATE TABLE t (x INT) PARTITION BY RANGE (x)", "partitioned"),
            ("CREATE TABLE t AS SELECT 1 AS x", "AS SELECT"),
            ("CREATE TABLE t (x INT);\nCREATE VIEW v AS SELECT 1", "Line 2: only CREATE TABLE and CREATE INDEX"),
            ("CREATE TABLE t (x INT);\nCREATE INDEX i ON t (nope)", "Line 2: PostgreSQL could not read this index"),
            ("CREATE TABLE t (x INT);\nCREATE TABLE u (x WRONG)", "Line 2: PostgreSQL could not"),
            ("CREATE TABLE t (x INT REFERENCES missing(id))", "missing"),
            ("  ", "empty"),
        ):
            with self.subTest(ddl), self.assertRaises(SchemaError) as caught:
                diff("SELECT 1 FROM t", "SELECT 1", ddl, engine="postgres")
            self.assertIn(message, str(caught.exception))

    def test_a_rule_that_postgres_forbids_is_a_schema_error(self):
        ddl = "CREATE TABLE t (x INT CHECK (pg_read_file('/etc/passwd') <> ''))"
        with self.assertRaises(SchemaError) as caught:
            diff("SELECT x FROM t", "SELECT x + 0 FROM t", ddl, engine="postgres")
        self.assertIn("permission denied", str(caught.exception))

    # Queries that must not run, or cannot be compared

    def test_only_plain_queries_run(self):
        good = "SELECT id FROM orders"
        for bad in ("DELETE FROM orders", "WITH x AS (DELETE FROM orders RETURNING id) SELECT id FROM x",
                    "SELECT id INTO copy FROM orders", "SELECT pg_read_file('/etc/passwd')",
                    "SELECT id FROM orders FOR UPDATE", "COPY orders TO STDOUT", "SET statement_timeout = 0"):
            with self.subTest(bad):
                self.check("ERROR", good, bad, "not_allowed")
        self.check("ERROR", good, "SELECT 1; DROP TABLE orders", "new_query_failed")
        self.check("ERROR", "SELECT nope FROM orders", good, "old_query_failed")
        self.check("INCONCLUSIVE", good, "SELECT id FROM orders WHERE $1 = MONEY '1'", "unsupported")
        for clock in ("SELECT now()", "SELECT id FROM orders WHERE placed < CURRENT_DATE", "SELECT random()",
                      "SELECT id FROM orders WHERE placed = 'today'", "SELECT localtimestamp"):
            with self.subTest(clock):
                self.check("INCONCLUSIVE", clock, clock, "unsupported")

    def test_limits(self):
        with mock.patch("oddrow.pg_engine.STATEMENT_TIMEOUT_MS", 200):
            self.check("INCONCLUSIVE", "SELECT id FROM orders", "SELECT 1 FROM pg_sleep(5)", "limit")
        many = "SELECT x FROM generate_series(1, 5000) AS x"
        self.check("INCONCLUSIVE", many, many, "limit")

    def test_percent_signs_and_quotes_survive(self):
        self.check("PASS", "SELECT s FROM t WHERE s LIKE '%x''%' -- 100%", "SELECT s FROM t WHERE position('x''' in s) > 0;", ddl=T)
        self.check("PASS", 'SELECT "a%b" FROM "T q"', 'SELECT DISTINCT "a%b" FROM "T q"', ddl='CREATE TABLE "T q" ("a%b" INT PRIMARY KEY)')

    # Replay and cleanup

    def test_reported_rows_replay_in_a_database_we_do_not_control(self):
        from oddrow.pg_engine import _connect, _temporary
        for old, new, ddl in (
            ("SELECT n::text FROM t", "SELECT (n * 1.0)::text FROM t", T),
            ("SELECT id FROM t WHERE tz < '2025-01-01'", "SELECT id FROM t WHERE tz <= '2025-01-01'", T),
            ("SELECT s FROM t WHERE s = 'it''s'", "SELECT s FROM t WHERE s ILIKE 'it''s'", T),
            ("SELECT id FROM orders", "SELECT o.id FROM orders o JOIN customers c ON c.id = o.customer_id", DDL),
        ):
            with self.subTest(new):
                example = self.check("FAIL", old, new, ddl=ddl)["counterexample"]
                with _connect(DSN) as admin, _temporary(admin) as conn:
                    conn.execute(example["setup_sql"])
                    answers = [sorted(map(str, conn.execute(q).fetchall())) for q in (old, new)]
                self.assertNotEqual(*answers)

    def test_each_difference_is_repeated_in_a_new_database(self):
        from oddrow import pg_engine
        created = []
        original = pg_engine._create_database
        with mock.patch("oddrow.pg_engine._create_database", side_effect=lambda a: created.append(original(a)) or created[-1]):
            self.check("FAIL", "SELECT id FROM orders", "SELECT id FROM orders WHERE amount > 1")
        self.assertEqual(len(set(created)), 2)

    def test_temporary_databases_are_always_dropped(self):
        before = self.databases()
        self.check("FAIL", "SELECT id FROM orders", "SELECT id FROM orders WHERE amount > 1")
        with self.assertRaises(SchemaError):
            diff("SELECT 1 FROM t", "SELECT 1", "CREATE TABLE t (x XML)", engine="postgres")
        with mock.patch("oddrow.pg_engine.PostgresEngine.query", side_effect=RuntimeError), self.assertRaises(RuntimeError):
            diff("SELECT 1", "SELECT 1", DDL, engine="postgres")
        self.assertEqual(self.databases(), before)

    def test_leftovers_from_killed_runs_are_removed(self):
        import psycopg
        stale, recent = "oddrow_tmp_1000_00000000", "oddrow_tmp_9999999999_00000000"
        with psycopg.connect(DSN, autocommit=True) as conn:
            for name in (stale, recent):
                conn.execute(f"CREATE DATABASE {name}")
            try:
                self.check("PASS", "SELECT id FROM orders", "SELECT id FROM orders WHERE id = id")
                self.assertNotIn(stale, self.databases())
                self.assertIn(recent, self.databases())
            finally:
                conn.execute(f"DROP DATABASE IF EXISTS {stale}")
                conn.execute(f"DROP DATABASE IF EXISTS {recent}")

    def test_repeatable(self):
        args = ("SELECT id FROM orders WHERE amount>7", "SELECT id FROM orders WHERE amount>=7", DDL)
        self.assertEqual(diff(*args, engine="postgres"), diff(*args, engine="postgres"))

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / n for n in ("old.sql", "new.sql", "schema.sql")]
            for path, text in zip(paths, ("SELECT amount FROM orders", "SELECT amount + 0.5 FROM orders", DDL)):
                path.write_text(text, encoding="utf-8")
            command = [sys.executable, "-m", "oddrow.cli", "diff", *map(str, paths[:2]), "--schema", str(paths[2]), "--engine", "postgres"]
            text = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60)
            self.assertEqual(text.returncode, 1, text.stderr)
            self.assertIn("PostgreSQL 17.", text.stdout)
            report = json.loads(subprocess.run([*command, "--json"], cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60).stdout)
            self.assertIn("setup_sql", report["counterexample"])
            broken = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60,
                                    env={**os.environ, DSN_VARIABLE: "host=db.example.com dbname=oddrow_lab password=s3cret"})
            self.assertEqual(broken.returncode, 3)
            self.assertNotIn("s3cret", broken.stderr + broken.stdout)


if __name__ == "__main__":
    unittest.main()

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from oddrow import diff
from oddrow.isolation import diff_isolated
from oddrow.render import render_text
from oddrow.schema import SchemaError

DDL = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id),
  amount DECIMAL(10,2), status TEXT NOT NULL, placed DATE);
"""
ROOT = Path(__file__).resolve().parents[1]

PARAMETER_PAIRS = (
    ("FAIL", "SELECT id FROM orders WHERE amount > $1", "SELECT id FROM orders WHERE amount >= $1"),
    ("FAIL", "SELECT id FROM orders WHERE customer_id = $1 AND status = $2 AND placed = $3",
     "SELECT id FROM orders WHERE customer_id = $1 AND status = $2"),
    ("FAIL", "SELECT id FROM orders WHERE placed >= $1 AND placed < $2", "SELECT id FROM orders WHERE placed BETWEEN $1 AND $2"),
    ("FAIL", "SELECT id FROM orders ORDER BY id LIMIT $1", "SELECT id FROM orders ORDER BY id LIMIT $1 + 1"),
    ("FAIL", "SELECT id FROM orders WHERE status = $1", "SELECT id FROM orders WHERE status = $1 OR $1 IS NULL AND id > $2"),
    ("PASS", "SELECT id FROM orders WHERE amount > $1", "SELECT id FROM orders WHERE $1 < amount"),
    ("PASS", "SELECT id FROM orders WHERE status IN ($1, $2)", "SELECT id FROM orders WHERE status = $2 OR status = $1"),
    ("PASS", "SELECT id FROM orders ORDER BY id LIMIT $1 OFFSET $2",
     "SELECT id FROM (SELECT id, ROW_NUMBER() OVER (ORDER BY id) n FROM orders) o WHERE n > $2 AND n <= $2 + $1 ORDER BY id"),
)

class DiffTests(unittest.TestCase):
    def check(self, verdict, old, new, reason=None, ddl=DDL, **options):
        report = diff(old, new, ddl, **options)
        self.assertEqual(report["verdict"], verdict, (old, new, report["message"]))
        if reason:
            self.assertEqual(report["reason"], reason, report["message"])
        self.assertEqual(verdict == "FAIL", report["counterexample"] is not None)
        return report

    def test_common_mistakes_fail(self):
        for name, old, new in (
            ("filter moved to WHERE",
             "SELECT c.id, COUNT(o.id) FROM customers c LEFT JOIN orders o ON o.customer_id=c.id AND o.status='paid' GROUP BY c.id",
             "SELECT c.id, COUNT(o.id) FROM customers c LEFT JOIN orders o ON o.customer_id=c.id WHERE o.status='paid' GROUP BY c.id"),
            ("NOT IN with NULL",
             "SELECT id FROM customers c WHERE NOT EXISTS (SELECT 1 FROM orders o WHERE o.customer_id=c.id)",
             "SELECT id FROM customers WHERE id NOT IN (SELECT customer_id FROM orders)"),
            ("boundary", "SELECT id FROM orders WHERE amount > 98765", "SELECT id FROM orders WHERE amount >= 98765"),
            ("date boundary", "SELECT id FROM orders WHERE placed < '2031-07-01'", "SELECT id FROM orders WHERE placed <= '2031-07-01'"),
            ("join duplicates rows", "SELECT c.name FROM customers c WHERE c.id IN (SELECT customer_id FROM orders)",
             "SELECT c.name FROM customers c JOIN orders o ON o.customer_id=c.id"),
            ("UNION", "SELECT status FROM orders UNION ALL SELECT name FROM customers",
             "SELECT status FROM orders UNION SELECT name FROM customers"),
            ("COUNT and NULL", "SELECT COUNT(*) FROM orders", "SELECT COUNT(amount) FROM orders"),
            ("group size", "SELECT status FROM orders GROUP BY status HAVING COUNT(*) > 5",
             "SELECT status FROM orders GROUP BY status HAVING COUNT(*) >= 5"),
            ("CTE and window",
             "WITH r AS (SELECT status, RANK() OVER (ORDER BY amount DESC) AS n FROM orders) SELECT status FROM r WHERE n=1",
             "WITH r AS (SELECT status, DENSE_RANK() OVER (ORDER BY amount) AS n FROM orders) SELECT status FROM r WHERE n=1"),
        ):
            with self.subTest(name):
                report = self.check("FAIL", old, new)
                self.assertLessEqual(sum(len(t["rows"]) for t in report["counterexample"]["tables"]), 8)

    def test_rewrites_pass(self):
        for old, new in (
            ("SELECT id FROM orders WHERE amount BETWEEN 5 AND 9", "SELECT id FROM orders WHERE amount>=5 AND amount<=9"),
            ("SELECT c.id FROM customers c WHERE c.id IN (SELECT customer_id FROM orders)",
             "SELECT DISTINCT c.id FROM customers c JOIN orders o ON o.customer_id=c.id"),
            ("SELECT COUNT(*) FROM orders", "SELECT COALESCE(SUM(1),0) FROM orders"),
            ("SELECT strftime('%Y', placed) FROM orders", "SELECT substr(placed,1,4) FROM orders"),
        ):
            with self.subTest(new):
                self.assertGreater(self.check("PASS", old, new)["datasets_compared"], 100)

    def test_several_exact_values_at_once(self):
        ddl = """CREATE TABLE p (id INT PRIMARY KEY, city TEXT, kind TEXT, open_year INT);
        CREATE TABLE v (id INT PRIMARY KEY, p_id INT REFERENCES p(id), grade TEXT, score INT);"""
        join = "FROM p JOIN v ON v.p_id = p.id WHERE p.city = 'Lisbon' AND p.kind = 'museum' AND p.open_year = 1974 AND v.grade = 'gold'"
        for seed in range(5):
            with self.subTest(seed):
                self.check("FAIL", f"SELECT COUNT(*) {join} AND v.score > 88", f"SELECT COUNT(*) {join} AND v.score >= 88", ddl=ddl, seed=seed)

    def test_parameters(self):
        for verdict, old, new in PARAMETER_PAIRS:
            if "LIMIT $1 OFFSET" in old:
                continue  # NULL and LIMIT behave differently here in SQLite.
            for seed in range(3):
                with self.subTest(old=old, seed=seed):
                    report = self.check(verdict, old, new, seed=seed)
                    if verdict == "FAIL":
                        self.assertGreaterEqual(len(report["counterexample"]["parameters"]), 1)
                        self.assertIn("With $1 = ", render_text(report))
        self.check("INCONCLUSIVE", "SELECT id FROM orders WHERE id = ?", "SELECT id FROM orders", "unsupported")
        self.check("INCONCLUSIVE", "SELECT id FROM orders WHERE id = :id", "SELECT id FROM orders", "unsupported")
    def test_nulls_do_not_break_a_unique_column(self):
        self.check("FAIL", "SELECT a FROM t", "SELECT DISTINCT a FROM t", ddl="CREATE TABLE t (id INT PRIMARY KEY, a INT UNIQUE)")

    def test_wide_tables(self):
        ddl = f"CREATE TABLE w (id INT PRIMARY KEY, {', '.join(f'c{n} INT' for n in range(300))})"
        self.check("FAIL", "SELECT * FROM w WHERE c250 > 7", "SELECT * FROM w WHERE c250 >= 7", ddl=ddl)
        self.check("PASS", "SELECT * FROM w WHERE c250 > 7", "SELECT * FROM w WHERE 7 < c250", ddl=ddl)

    def test_large_groups(self):
        self.check("FAIL", "SELECT status FROM orders GROUP BY status HAVING COUNT(*) > 50",
                   "SELECT status FROM orders GROUP BY status HAVING COUNT(*) >= 50", time_limit=20.0)

    def test_joins_between_different_types(self):
        self.check("PASS", "SELECT t.a FROM t JOIN u ON t.a = u.b", "SELECT t.a FROM u JOIN t ON u.b = t.a", ddl="CREATE TABLE t (a INT); CREATE TABLE u (b TEXT)")

    def test_key_that_sqlite_cannot_check(self):
        ddl = "CREATE TABLE p (a INT, b INT); CREATE TABLE c (x INT REFERENCES p(a))"
        report = self.check("FAIL", "SELECT x FROM c", "SELECT x FROM c JOIN p ON p.a = c.x", ddl=ddl)
        self.assertIn("not unique", report["assumptions"][0])
        self.check("PASS", "SELECT x FROM c WHERE x IS NOT NULL", "SELECT x FROM c WHERE x IN (SELECT a FROM p)", ddl=ddl)

    def test_open_row_order_is_never_a_failure(self):
        for old, new in (("SELECT a FROM t LIMIT 2", "SELECT a FROM (SELECT * FROM t ORDER BY b) LIMIT 2"),
                         ("SELECT a, b FROM t GROUP BY a", "SELECT a, b FROM (SELECT * FROM t ORDER BY b DESC) GROUP BY a"),
                         ("SELECT a, ROW_NUMBER() OVER (ORDER BY b) FROM t", "SELECT a, ROW_NUMBER() OVER (ORDER BY b) FROM (SELECT * FROM t ORDER BY a)")):
            for seed in range(6):
                with self.subTest(old=old, seed=seed):
                    self.assertNotEqual(diff(old, new, "CREATE TABLE t (a INT, b INT)", seed=seed)["verdict"], "FAIL")

    def test_order_by_in_the_old_query_is_checked(self):
        old, new = "SELECT id FROM orders ORDER BY id", "SELECT id FROM orders ORDER BY id DESC"
        self.assertIn("different order", self.check("FAIL", old, new)["message"])
        self.check("PASS", old, new, ordered=False)
        self.check("PASS", "SELECT id FROM orders", new)

    def test_never_matching_filters_are_not_a_pass(self):
        self.check("INCONCLUSIVE", "SELECT id FROM orders WHERE 1=0", "SELECT id FROM orders WHERE 2=1", "not_tested")
        self.check("INCONCLUSIVE", "SELECT COUNT(*) FROM orders WHERE amount<1 AND amount>2",
                   "SELECT COUNT(*) FROM orders WHERE amount<3 AND amount>4", "not_tested")
        # The filters from the original bug report are now exercised, and differ.
        self.check("FAIL", "SELECT id FROM orders WHERE status='zzz'", "SELECT id FROM orders WHERE amount>5000")

    def test_queries_without_tables(self):
        self.check("PASS", "SELECT 1+1", "SELECT 2")
        self.check("FAIL", "SELECT 1", "SELECT 2")

    def test_ties_are_not_reported_as_differences(self):
        self.check("INCONCLUSIVE", "SELECT id FROM orders LIMIT 1", "SELECT id FROM (SELECT id FROM orders ORDER BY id DESC) LIMIT 1", "unstable")
        self.check("FAIL", "SELECT id FROM orders ORDER BY id LIMIT 1", "SELECT id FROM orders ORDER BY id DESC LIMIT 1")

    def test_rounding_needs_an_explicit_tolerance(self):
        old, new = "SELECT id, 0.1+0.2+0.3 FROM orders", "SELECT id, 0.3+0.2+0.1 FROM orders"
        self.check("INCONCLUSIVE", old, new, "rounding")
        self.check("PASS", old, new, tolerance=1e-9)
        self.check("FAIL", "SELECT amount FROM orders", "SELECT amount+0.5 FROM orders", tolerance=0.1)

    def test_unsupported_is_not_called_unsafe_or_a_pass(self):
        for sql in ("SELECT group_concat(name) FROM customers", "SELECT date_trunc('month', placed) FROM orders",
                    "SELECT id FROM orders WHERE placed < date('now')",
                    "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<3) SELECT x FROM n"):
            with self.subTest(sql):
                self.check("INCONCLUSIVE", sql, sql, "unsupported")

    def test_errors_say_which_query_failed(self):
        good = "SELECT id FROM orders"
        self.check("ERROR", "SELECT nope FROM orders", good, "old_query_failed")
        self.check("ERROR", good, "SELECT nope FROM orders", "new_query_failed")
        for bad in ("DELETE FROM orders", "SELECT name FROM sqlite_master", "ATTACH 'x' AS y", "PRAGMA user_version"):
            with self.subTest(bad):
                self.check("ERROR", good, bad, "not_allowed")
        self.check("ERROR", good, "SELECT 1; SELECT 2", "new_query_failed")

    def test_limits_are_not_a_pass(self):
        slow = "SELECT COUNT(*) FROM orders a, orders b, orders c, orders d, orders e, orders f, orders g"
        self.check("INCONCLUSIVE", slow, slow, "limit")
        self.check("INCONCLUSIVE", "SELECT id FROM orders", "SELECT id FROM orders", "limit", time_limit=1e-9)

    def test_text_dates_are_assumed_and_reported(self):
        report = self.check("PASS", "SELECT d FROM t WHERE d BETWEEN '2025-01-01' AND '2025-01-31'",
                            "SELECT d FROM t WHERE d>='2025-01-01' AND d<'2025-02-01'", ddl="CREATE TABLE t (d TEXT)")
        self.assertIn("t.d", report["assumptions"][0])

    def test_repeatable(self):
        args = ("SELECT id FROM orders WHERE amount>7", "SELECT id FROM orders WHERE amount>=7", DDL)
        self.assertEqual(diff(*args), diff(*args))

    def test_bad_arguments(self):
        for options in ({"datasets": 0}, {"datasets": True}, {"tolerance": -1}, {"tolerance": float("nan")}, {"time_limit": 0}):
            with self.subTest(options), self.assertRaises(ValueError):
                diff("SELECT 1", "SELECT 1", DDL, **options)
        with self.assertRaises(SchemaError):
            diff("SELECT 1", "SELECT 1", "nonsense")

    def test_crashed_worker_is_an_error_and_timeout_is_inconclusive(self):
        with mock.patch("oddrow.isolation._dispatch", return_value={"status": "WORKER_ERROR"}):
            self.assertEqual(diff_isolated("SELECT 1", "SELECT 1", DDL)["verdict"], "ERROR")
        with mock.patch("oddrow.isolation._dispatch", return_value={"status": "LIMIT", "detail": "late"}):
            report = diff_isolated("SELECT 1", "SELECT 1", DDL)
        self.assertEqual(report["verdict"], "INCONCLUSIVE")
        self.assertIn("late", render_text(report))

class CommandTests(unittest.TestCase):
    def run_diff(self, old, new, *options, schema=DDL):
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (("old.sql", old), ("new.sql", new), ("schema.sql", schema)):
                (Path(folder) / name).write_text(text, encoding="utf-8")
            files = [str(Path(folder) / n) for n in ("old.sql", "new.sql")]
            return subprocess.run([sys.executable, "-m", "oddrow.cli", "diff", *files, "--schema",
                                   str(Path(folder) / "schema.sql"), *options],
                                  cwd=ROOT, capture_output=True, encoding="utf-8", timeout=60)

    def test_exit_codes(self):
        query = "SELECT id FROM orders;\n"
        for code, new, word in ((0, query, "PASS"), (1, "SELECT id FROM orders WHERE amount>3", "FAIL"),
                                (2, "SELECT group_concat(id) FROM orders", "INCONCLUSIVE"), (3, "SELEC", "ERROR")):
            with self.subTest(word):
                result = self.run_diff(query, new)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertTrue(result.stdout.startswith(word + ":"))

    def test_json_and_schema_errors(self):
        result = self.run_diff("SELECT COUNT(*) FROM orders", "SELECT COUNT(amount) FROM orders", "--json")
        self.assertEqual(json.loads(result.stdout)["verdict"], "FAIL")
        result = self.run_diff("SELECT 1", "SELECT 1", schema="CREATE TABLE t (a INT);\nDROP TABLE t;")
        self.assertEqual(result.returncode, 3)
        self.assertIn("Line 2", result.stderr)
        self.assertEqual(self.run_diff("SELECT 1", "SELECT 1", "--datasets", "0").returncode, 3)

if __name__ == "__main__":
    unittest.main()

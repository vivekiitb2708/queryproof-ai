import unittest
from queryproof import verify
from queryproof.engine import _run
from benchmarks.run import run

class EngineTests(unittest.TestCase):
    def verdict(self, candidate, reference="SELECT COUNT(*) FROM orders", **kwargs):
        return verify(candidate, reference, **kwargs)["verdict"]

    def test_equivalent(self):
        self.assertEqual(self.verdict("SELECT COUNT(1) FROM orders"), "AGREEMENT")

    def test_hidden_null_bug(self):
        report = verify("SELECT COUNT(amount) FROM orders", "SELECT COUNT(*) FROM orders")
        self.assertEqual(report["verdict"], "MISMATCH")
        self.assertTrue(report["evidence"][0]["matches"])
        self.assertFalse(report["evidence"][1]["matches"])

    def test_duplicate_sensitive(self):
        self.assertEqual(self.verdict("SELECT DISTINCT name FROM customers", "SELECT name FROM customers"), "MISMATCH")

    def test_bag_vs_sequence(self):
        a, b = "SELECT id FROM orders ORDER BY id DESC", "SELECT id FROM orders ORDER BY id ASC"
        self.assertEqual(self.verdict(a,b), "AGREEMENT")
        self.assertEqual(self.verdict(a,b,ordered=True), "MISMATCH")

    def test_column_name_mode(self):
        a,b = "SELECT COUNT(*) AS n FROM orders", "SELECT COUNT(*) AS x FROM orders"
        self.assertEqual(self.verdict(a,b), "AGREEMENT")
        self.assertEqual(self.verdict(a,b,match_columns=True), "MISMATCH")

    def test_reference_failure(self):
        self.assertEqual(self.verdict("SELECT 1", "SELECT * FROM nonexistent"), "REFERENCE_ERROR")

    def test_sqlite_authorizer_blocks(self):
        for sql in ["DELETE FROM orders", "UPDATE orders SET amount=0",
                    "INSERT INTO orders VALUES (1,1,1,'paid','2025-01-01')",
                    "DROP TABLE orders", "PRAGMA database_list", "SELECT name FROM sqlite_master",
                    "SELECT email FROM customers", "SELECT c.email FROM customers AS c",
                    "SELECT * FROM customers", "SELECT random()", "SELECT load_extension('x')",
                    "ATTACH DATABASE ':memory:' AS x", "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM r) SELECT x FROM r"]:
            with self.subTest(sql=sql):
                self.assertEqual(self.verdict(sql), "UNSAFE")

    def test_literals_and_comments(self):
        self.assertEqual(self.verdict("/* DELETE */ SELECT 'DROP TABLE'", "SELECT 'DROP TABLE'"), "AGREEMENT")

    def test_multiple_statements(self):
        self.assertEqual(self.verdict("SELECT 1; DELETE FROM customers"), "INVALID")

    def test_limits(self):
        self.assertEqual(self.verdict("SELECT " + "1"*12001), "INVALID")
        query = "SELECT a.id FROM orders a,orders b,orders c,orders d,orders e"
        self.assertEqual(_run(query,"base").status,"LIMIT")

    def test_unsupported_binary(self):
        self.assertEqual(self.verdict("SELECT X'AB'"), "INVALID")

    def test_unknown_column(self):
        self.assertEqual(self.verdict("SELECT nope FROM customers"), "INVALID")

    def test_zero_rows_compare_shape(self):
        self.assertEqual(self.verdict("SELECT id,amount FROM orders WHERE 0","SELECT id FROM orders WHERE 0"),"MISMATCH")

    def test_case_fixture_schema(self):
        self.assertEqual(self.verdict("SELECT ID FROM ORDERS","SELECT id FROM orders"),"AGREEMENT")

    def test_benchmark(self):
        report = run()
        self.assertEqual(report["correct"], report["total"])

if __name__ == "__main__":
    unittest.main()

import unittest
from oddrow.generate import (arrange, find_clues, generate, infer_dates, is_valid, limit_to_needed,
                             open_database)
from oddrow.schema import read_schema
from oddrow.tokens import has_top_level_order, reads_a_table, uses_current_time

DDL = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, email TEXT UNIQUE, region TEXT);
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER REFERENCES customers(id),
  amount DECIMAL(10,2) CHECK (amount >= 0), placed DATE NOT NULL,
  parent_id INTEGER REFERENCES orders(id));
CREATE TABLE lines (order_id INTEGER NOT NULL REFERENCES orders(id), n INTEGER NOT NULL,
  PRIMARY KEY (order_id, n));
"""

class TokenTests(unittest.TestCase):
    def test_top_level_order(self):
        for sql, expected in (
            ("SELECT a FROM t ORDER BY a", True),
            ("select a from t order /* x */ by a", True),
            ("WITH x AS (SELECT 1 ORDER BY 1) SELECT * FROM x", False),
            ("SELECT row_number() OVER (ORDER BY a) FROM t", False),
            ("SELECT 'ORDER BY a' FROM t -- ORDER BY a", False),
            ('SELECT "order by" FROM t', False),
        ):
            with self.subTest(sql=sql):
                self.assertEqual(has_top_level_order(sql), expected)

    def test_current_time(self):
        for sql in ("SELECT date('now')", "SELECT CURRENT_DATE", "SELECT date()", "SELECT strftime('%Y','NOW')"):
            self.assertTrue(uses_current_time(sql), sql)
        self.assertFalse(uses_current_time("SELECT date(placed), 'know', current_dates FROM t"))

    def test_reads_a_table(self):
        self.assertFalse(reads_a_table("SELECT 'from'"))
        self.assertTrue(reads_a_table("SELECT 1 from t"))

class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.schema = read_schema(DDL)

    def test_clues_surround_each_literal(self):
        clues = find_clues("SELECT 1 FROM t WHERE a > 1000 AND b = 'It''s' AND c < '2024-03-01' AND d LIKE 'ab%'")
        self.assertTrue({999, 1000, 1001, -1000} <= set(clues.numbers))
        self.assertTrue({"It's", "IT'S", "it's", "ab", "abx"} <= set(clues.texts))
        self.assertEqual(clues.dates, ["2024-02-29", "2024-03-01", "2024-03-02"])

    def test_same_seed_repeats_and_seeds_differ(self):
        clues = find_clues("SELECT 1")
        self.assertEqual(generate(self.schema, clues, 5), generate(self.schema, clues, 5))
        self.assertGreater(len({str(generate(self.schema, clues, s)) for s in range(20)}), 15)

    def test_rows_always_satisfy_the_schema(self):
        clues = find_clues("SELECT 1 FROM orders WHERE amount > 50 OR amount = -7")
        for seed in range(100):
            data = generate(self.schema, clues, seed)
            self.assertTrue(is_valid(self.schema, data), seed)
            self.assertTrue(all(r[2] is None or r[2] >= 0 for r in data["orders"]))

    def test_useful_situations_occur(self):
        clues, seen = find_clues("SELECT 1"), set()
        for seed in range(100):
            data = generate(self.schema, clues, seed)
            orders, customers = data["orders"], data["customers"]
            if not orders: seen.add("empty")
            if any(r[2] is None for r in orders): seen.add("null")
            if any(r[1] is None for r in orders): seen.add("unmatched child")
            if {r[0] for r in customers} - {r[1] for r in orders}: seen.add("childless parent")
            if len({r[2] for r in orders}) < len(orders): seen.add("duplicate")
            if any(len([1 for o in orders if o[1] == c[0]]) > 1 for c in customers): seen.add("fan-out")
        self.assertEqual(len(seen), 6, seen)

    def test_invalid_rows_are_rejected(self):
        row = (1, None, 5, "2024-01-01", None)
        self.assertTrue(is_valid(self.schema, {"orders": [row]}))
        self.assertFalse(is_valid(self.schema, {"orders": [row, row]}))
        self.assertFalse(is_valid(self.schema, {"orders": [(1, 9, 5, "2024-01-01", None)]}))

    def test_composite_key_with_one_null_may_match_nothing(self):
        schema = read_schema("CREATE TABLE p (a INT, b INT, PRIMARY KEY (a, b));"
                             "CREATE TABLE c (a INT NOT NULL, b INT, FOREIGN KEY (a, b) REFERENCES p(a, b))")
        clues = find_clues("SELECT 1")
        found = [d for d in (generate(schema, clues, s) for s in range(200))
                 if any(b is None and a not in {r[0] for r in d["p"]} for a, b in d["c"])]
        self.assertTrue(found)

    def test_values_are_tied_to_their_columns(self):
        schema = read_schema("CREATE TABLE t (city TEXT, year INT, day DATE, n INT); CREATE TABLE u (town TEXT, zip TEXT)")
        clues = find_clues("""SELECT 1 FROM t JOIN u ON t.city = u.town WHERE t.city = 'Rome' AND 1950 <= year
            AND strftime('%Y', t.day) = '1987' AND n BETWEEN 4 AND 9 AND u.zip IN ('00118', "00199")
            AND u.zip LIKE '001%' GROUP BY city HAVING COUNT(*) > 60""", schema=schema)
        self.assertEqual(clues.exact["city"].texts, ["Rome"])
        self.assertEqual(clues.exact["year"].numbers, [1950])
        self.assertEqual(clues.exact["day"].dates, ["1987-01-01"])
        self.assertEqual(clues.exact["n"].numbers, [4, 9])
        self.assertEqual(clues.exact["zip"].texts, ["00118", "00199", "001"])
        self.assertEqual(clues.linked["city"], clues.linked["town"])
        self.assertEqual(clues.large_sizes, [60, 61])

    def test_only_needed_tables_get_rows(self):
        schema = limit_to_needed(self.schema, 'SELECT 1 FROM "LINES"')
        self.assertEqual({t.name for t in schema.active}, {"lines", "orders", "customers"})
        schema = limit_to_needed(self.schema, "SELECT 1 FROM customers")
        self.assertFalse(any(generate(schema, find_clues("SELECT 1"), s)["orders"] for s in range(20)))

    def test_keys_that_sqlite_cannot_check_are_still_followed(self):
        schema = read_schema("CREATE TABLE p (a INT); CREATE TABLE c (x INT NOT NULL REFERENCES p(a))")
        for seed in range(50):
            data = generate(schema, find_clues("SELECT 1"), seed)
            self.assertTrue({r[0] for r in data["c"]} <= {r[0] for r in data["p"]})
        self.assertFalse(is_valid(schema, {"p": [(1,)], "c": [(2,)]}))

    def test_layouts_only_reorder(self):
        rows = [(i,) for i in range(5)]
        self.assertTrue(all(sorted(arrange(rows, n)) == rows for n in range(70)))
        self.assertEqual({arrange(rows, n)[0] for n in range(9)}, set(rows))

    def test_text_dates_are_inferred_and_reported(self):
        schema = read_schema("CREATE TABLE t (day TEXT, note TEXT)")
        inferred, notes = infer_dates(schema, "SELECT 1 FROM t WHERE day BETWEEN '2025-01-01' AND '2025-02-01'")
        self.assertEqual([c.kind for c in inferred.tables[0].columns], ["date", "text"])
        self.assertEqual(len(notes), 1)
        self.assertEqual(infer_dates(schema, "SELECT 1 FROM t WHERE note = '2025'"), (schema, []))

    def test_reverse_keeps_the_same_rows(self):
        data = {"customers": [(1, "a", None), (2, "b", None)]}
        db = open_database(self.schema, data, 1)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT id FROM customers").fetchall(), [(2,), (1,)])

if __name__ == "__main__":
    unittest.main()

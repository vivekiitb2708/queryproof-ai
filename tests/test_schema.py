import unittest
from oddrow.schema import ForeignKey, SchemaError, read_schema

SHOP = """-- a comment; with a semicolon
CREATE TABLE orders (
  id BIGINT PRIMARY KEY,
  customer INT NOT NULL REFERENCES Customers,
  total DECIMAL(10,2), paid BOOLEAN DEFAULT 0, placed DATE, seen TIMESTAMP,
  code VARCHAR(20) UNIQUE DEFAULT 'a;b'
);
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, score REAL)
"""

class SchemaTests(unittest.TestCase):
    def test_reads_types_keys_and_order(self):
        schema = read_schema(SHOP)
        self.assertEqual([t.name for t in schema.tables], ["customers", "orders"])
        orders = {c.name: c for c in schema.tables[1].columns}
        self.assertEqual([c.kind for c in orders.values()],
                         ["integer", "integer", "decimal", "boolean", "date", "timestamp", "text"])
        self.assertTrue(orders["id"].unique and orders["code"].unique)
        self.assertFalse(orders["id"].nullable or orders["customer"].nullable)
        self.assertTrue(orders["total"].nullable)
        self.assertEqual(schema.tables[1].foreign_keys,
                         (ForeignKey(("customer",), "customers", ("id",)),))
        self.assertEqual(schema.policy["customers"], {"id", "name", "score"})

    def test_composite_keys_are_not_marked_unique_alone(self):
        table = read_schema("CREATE TABLE t (a INT, b INT, PRIMARY KEY (a, b))").tables[0]
        self.assertFalse(any(c.unique or c.nullable for c in table.columns))

    def test_indexes(self):
        table = read_schema("""CREATE TABLE t (a INT, b INT, s TEXT);
            CREATE UNIQUE INDEX i1 ON t (a); CREATE UNIQUE INDEX i2 ON t (b, s); CREATE INDEX i3 ON t (s);
            CREATE UNIQUE INDEX i4 ON t (b) WHERE a > 0; CREATE UNIQUE INDEX i5 ON t (lower(s));""").tables[0]
        self.assertEqual(set(table.unique_sets), {("a",), ("b", "s")})
        self.assertEqual([c.name for c in table.columns if c.unique], ["a"])
        self.assertEqual(table.ddl.count("INDEX"), 5)

    def test_key_to_a_column_that_is_not_unique(self):
        schema = read_schema("CREATE TABLE p (a INT, b INT UNIQUE); CREATE TABLE c (x INT REFERENCES p(a), y INT REFERENCES p(b))")
        self.assertEqual({k.columns: k.enforced for k in schema.tables[1].foreign_keys}, {("x",): False, ("y",): True})

    def test_serial_is_never_null(self):
        self.assertFalse(read_schema("CREATE TABLE t (id SERIAL)").tables[0].columns[0].nullable)

    def test_self_reference(self):
        table = read_schema("CREATE TABLE e (id INT PRIMARY KEY, boss INT REFERENCES e(id))").tables[0]
        self.assertEqual(table.foreign_keys[0].parent, "e")

    def test_errors_name_the_problem(self):
        for sql, message in (
            ("", "empty"),
            ("-- nothing", "no CREATE TABLE"),
            ("CREATE TABLE a (x INT);\n\nDROP TABLE a;", "Line 3: only CREATE TABLE and CREATE INDEX"),
            ("CREATE TABLE a (x INT);\nCREATE INDEX i ON a (nope);", "Line 2: SQLite could not read this index"),
            ("CREATE TABLE a (x INT);\n-- note\nCREATE TABLE b (x INT,,);", "Line 3: SQLite could not"),
            ("CREATE TABLE a AS SELECT 1 AS x", "AS SELECT is not supported"),
            ("CREATE TABLE a (x JSONB)", "a.x: type 'JSONB'"),
            ("CREATE TABLE a (x INT4RANGE)", "a.x: type 'INT4RANGE'"),
            ("CREATE TABLE a (x)", "a.x: type '(none)'"),
            ("CREATE TABLE a (x INT REFERENCES missing(id))", "'missing', which is not in"),
            ("CREATE TABLE a (x INT REFERENCES b(nope)); CREATE TABLE b (id INT)", "does not match"),
            ("CREATE TABLE a (id INT PRIMARY KEY, b INT REFERENCES b(id));"
             "CREATE TABLE b (id INT PRIMARY KEY, a INT REFERENCES a(id))", "form a circle"),
            ("CREATE TABLE a (x INT, y INT AS (x + 1))", "generated columns"),
        ):
            with self.subTest(sql=sql), self.assertRaises(SchemaError) as caught:
                read_schema(sql)
            self.assertIn(message, str(caught.exception))

    def test_cannot_reach_files(self):
        for sql in ("ATTACH 'x.db' AS x", "CREATE VIRTUAL TABLE v USING fts5(a)", "PRAGMA user_version=3"):
            with self.subTest(sql=sql), self.assertRaises(SchemaError):
                read_schema(sql)

if __name__ == "__main__":
    unittest.main()

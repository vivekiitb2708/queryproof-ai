import importlib.util
import os
import unittest
from queryproof.postgres import check_query, PolicyError, verify_postgres, run_pg

HAS_DEPS=bool(importlib.util.find_spec("psycopg") and importlib.util.find_spec("pglast"))
DSN=os.environ.get("QP_PG_READER_DSN")

@unittest.skipUnless(HAS_DEPS,"optional PostgreSQL parser not installed")
class ParserTests(unittest.TestCase):
    def test_valid(self):
        for sql in ["SELECT count(*) FROM orders","WITH p AS (SELECT id FROM orders) SELECT id FROM p",
                    "SELECT c.id FROM customers c JOIN orders o ON c.id=o.customer_id"]:
            check_query(sql)
    def test_policy(self):
        for sql in ["DELETE FROM orders","SELECT id INTO x FROM orders",
                    "SELECT pg_sleep(1)","SELECT * FROM pg_catalog.pg_class",
                    "SELECT email FROM customers","SELECT id FROM orders FOR UPDATE",
                    "WITH x AS (DELETE FROM orders RETURNING id) SELECT * FROM x",
                    "SELECT 1; SELECT 2","SELECT current_user"]:
            with self.subTest(sql=sql),self.assertRaises(PolicyError):
                check_query(sql)

@unittest.skipUnless(HAS_DEPS and DSN,"disposable PostgreSQL integration service required")
class IntegrationTests(unittest.TestCase):
    def test_equivalence(self):
        self.assertEqual(verify_postgres("SELECT COUNT(1) FROM orders","SELECT COUNT(*) FROM orders",dsn=DSN)["verdict"],"AGREEMENT")
    def test_mismatch(self):
        self.assertEqual(verify_postgres("SELECT COUNT(amount) FROM orders","SELECT COUNT(*) FROM orders",dsn=DSN)["verdict"],"MISMATCH")
    def test_policy(self):
        self.assertEqual(run_pg("SELECT email FROM customers","base",DSN).status,"UNSAFE")
        self.assertEqual(run_pg("SELECT * FROM customers","base",DSN).status,"UNSAFE")
    def test_plan(self):
        self.assertEqual(run_pg("SELECT id FROM orders","base",DSN,explain=True).status,"OK")

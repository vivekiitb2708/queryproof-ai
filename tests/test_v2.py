import json
import unittest
from queryproof import verify
from queryproof.engine import _run
from queryproof.fixtures import PROFILES, STRESS_SEEDS, generate_fixture, make_db
from queryproof.isolation import verify_isolated
from benchmarks.experiment import evaluate

class V2Tests(unittest.TestCase):
    def test_generated_fixtures_deterministic_and_referentially_valid(self):
        for seed in STRESS_SEEDS:
            self.assertEqual(generate_fixture(seed), generate_fixture(seed))
            db = make_db(f"seed-{seed}")
            try:
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            finally:
                db.close()
        self.assertNotEqual(generate_fixture(11), generate_fixture(23))

    def test_new_profile_detects_case_fold(self):
        candidate = "SELECT SUM(amount) FROM orders WHERE lower(status)='paid'"
        reference = "SELECT SUM(amount) FROM orders WHERE status='paid'"
        old = verify(candidate,reference)
        new = verify(candidate,reference,profile="expanded")
        self.assertEqual(old["verdict"],"AGREEMENT")
        self.assertEqual(new["verdict"],"MISMATCH")
        self.assertEqual(new["fixtures_total"],12)
        self.assertTrue(new["first_divergence"]["fixture"].startswith("seed-"))
        self.assertEqual(new["first_divergence"]["kind"],"row_multiplicity")

    def test_profile_default_and_invalid(self):
        self.assertEqual(verify("SELECT 1","SELECT 1")["profile"],"standard")
        with self.assertRaises(ValueError):
            verify("SELECT 1","SELECT 1",profile="unknown")

    def test_multiplicity_difference(self):
        report=verify("SELECT DISTINCT name FROM customers", "SELECT name FROM customers")
        diff=report["first_divergence"]
        self.assertEqual(diff["kind"],"row_multiplicity")
        self.assertEqual(diff["missing_count"],1)
        self.assertEqual(diff["missing"][0],{"row":["Ada"],"multiplicity":1})

    def test_order_difference(self):
        r=verify("SELECT id FROM orders ORDER BY id DESC","SELECT id FROM orders ORDER BY id",ordered=True)
        self.assertEqual(r["first_divergence"]["kind"],"row_order")
        self.assertEqual(r["first_divergence"]["index_0based"],0)

    def test_shape_difference(self):
        r=verify("SELECT id,amount FROM orders","SELECT id FROM orders")
        self.assertEqual(r["first_divergence"]["kind"],"column_count")

    def test_blocked_worker(self):
        r=verify_isolated("SELECT email FROM customers","SELECT id FROM customers")
        self.assertEqual(r["verdict"],"UNSAFE")
        self.assertIn(r["isolation"],("wall_clock_only","linux_resource_limits"))

    def test_worker_wall_timeout(self):
        r=verify_isolated("SELECT 1","SELECT 1",timeout=0.001)
        self.assertEqual(r["verdict"],"LIMIT")
        self.assertEqual(r["evidence"],[])

    def test_label_witness_separate(self):
        self.assertNotIn("label-witness",PROFILES["expanded"])
        candidate = "SELECT id FROM orders WHERE amount IS NULL OR amount<>314159"
        reference = "SELECT id FROM orders"
        self.assertEqual(verify(candidate,reference,profile="expanded")["verdict"],"AGREEMENT")
        self.assertNotEqual(_run(candidate,"label-witness").rows,_run(reference,"label-witness").rows)

    def test_experiment_expected_baseline(self):
        m=evaluate()["methods"]
        self.assertEqual(m["execution_only"]["true_rejection"],0)
        self.assertEqual(m["single_fixture"]["true_rejection"],18)
        self.assertEqual(m["standard"]["true_rejection"],32)
        self.assertEqual(m["expanded"]["true_rejection"],46)
        self.assertEqual(m["expanded"]["false_acceptance"],2)
        self.assertEqual(m["expanded"]["false_rejection"],0)

if __name__ == "__main__":
    unittest.main()

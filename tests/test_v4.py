import copy
import json
from pathlib import Path
import tempfile
import unittest
from queryproof.catalog import validate, verify_custom
from queryproof.isolation import verify_isolated, inspect_isolated
from queryproof.batch import evaluate_batch,validate_batch
from queryproof.reports import csv_text,html_text,write_reports

ROOT=Path(__file__).resolve().parents[1]
CAT=json.loads((ROOT/"examples/retail-catalog.json").read_text())
CAND="SELECT COUNT(amount) FROM sales"
REF="SELECT COUNT(*) FROM sales"

class CatalogTests(unittest.TestCase):
    def test_custom_counterexample(self):
        r=verify_custom(CAND,REF,catalog=CAT)
        self.assertEqual(r["verdict"],"MISMATCH")
        self.assertEqual(r["first_divergence"]["fixture"],"edge")
    def test_custom_policy(self):
        for cand in ("SELECT internal_note FROM sales","SELECT * FROM sales","DROP TABLE sales",
                     "SELECT name FROM sqlite_master"):
            self.assertEqual(verify_custom(cand,REF,catalog=CAT)["verdict"],"UNSAFE")
    def test_catalog_validation(self):
        for mutate in ("identifier","type","width","table","null"):
            c=copy.deepcopy(CAT)
            if mutate=="identifier": c["tables"]["sales"][0]["name"]="x; DROP"
            elif mutate=="type": c["tables"]["sales"][0]["type"]="blob"
            elif mutate=="width": c["fixtures"]["normal"]["sales"][0].append(2)
            elif mutate=="table": del c["fixtures"]["normal"]["sales"]
            else: c["fixtures"]["normal"]["sales"][0][0]=None
            with self.subTest(mutate=mutate),self.assertRaises(ValueError): validate(c)
    def test_isolated_custom(self):
        r=verify_isolated(CAND,REF,profile="custom",catalog=CAT)
        self.assertEqual(r["verdict"],"MISMATCH")
    def test_plan(self):
        report=inspect_isolated("SELECT region,COUNT(*) FROM sales GROUP BY region",REF,catalog=CAT)
        self.assertEqual(report["candidate"]["status"],"OK")
        self.assertTrue(report["candidate"]["steps"])
        self.assertIsNotNone(report["candidate"]["median_ms"])
    def test_plan_denies_restricted(self):
        r=inspect_isolated("SELECT internal_note FROM sales",REF,catalog=CAT)
        self.assertEqual(r["candidate"]["status"],"UNSAFE")

class BatchTests(unittest.TestCase):
    def sample(self):
        return {"profile":"custom","catalog":CAT,"tasks":[{"id":"count","reference":REF}],
                "submissions":[{"task_id":"count","model":"Control","candidate":REF,"cost_usd":0.05},
                               {"task_id":"count","model":"Mutant","candidate":CAND,"cost_usd":0.03}]}
    def test_actual_batch(self):
        r=evaluate_batch(self.sample())
        self.assertEqual([m["agreed"] for m in r["models"]],[1,0])
        self.assertEqual(r["models"][0]["cost_per_agreement_usd"],0.05)
        self.assertEqual(r["models"][1]["cost_per_agreement_usd"],None)
    def test_duplicate(self):
        sample=self.sample()
        sample["submissions"].append(sample["submissions"][0])
        with self.assertRaises(ValueError): validate_batch(sample)
    def test_zero_budget(self):
        r=evaluate_batch(self.sample(),deadline_s=0)
        self.assertTrue(all(row["verdict"]=="NOT_RUN" for row in r["records"]))
        self.assertIsNone(r["models"][0]["agreement_rate"])
    def test_export_escape_and_no_overwrite(self):
        r=evaluate_batch(self.sample(),deadline_s=0)
        r["records"][0]["model"]="=SUM(1,2)"
        r["models"][0]["model"]="<script>alert(1)</script>"
        self.assertIn("'=SUM",csv_text(r))
        self.assertNotIn("<script>",html_text(r))
        with tempfile.TemporaryDirectory() as d:
            write_reports(r,d)
            self.assertEqual(len(list(Path(d).iterdir())),3)
            with self.assertRaises(FileExistsError): write_reports(r,d)

if __name__=="__main__": unittest.main()

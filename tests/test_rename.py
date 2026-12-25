"""The old QueryProof names must keep working until 1.0."""
import importlib
import os
from pathlib import Path
import subprocess
import sys
import unittest
import warnings

import oddrow

ROOT = Path(__file__).resolve().parents[1]
CATALOG = """{"tables":{"t":[{"name":"name","type":"text"}]},
 "fixtures":{"f":{"t":[["\u65e5\u672c"]]}}}"""

def run(*args, **env):
    return subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True,
                          timeout=60, env={**os.environ, **env})

class RenameTests(unittest.TestCase):
    def test_old_modules_are_the_new_modules(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for name in ("api", "batch", "catalog", "cli", "engine", "fixtures",
                         "isolation", "plans", "postgres", "reports"):
                with self.subTest(module=name):
                    self.assertIs(importlib.import_module("queryproof." + name),
                                  importlib.import_module("oddrow." + name))
            old = importlib.import_module("queryproof")
        self.assertIs(old.verify, oddrow.verify)
        self.assertEqual(old.__version__, oddrow.__version__)

    def test_old_import_warns(self):
        result = run("-c", "import queryproof")
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"now 'oddrow'", result.stderr)

    def test_old_and_new_commands_agree(self):
        args = ("--candidate", "SELECT COUNT(amount) FROM orders",
                "--reference", "SELECT COUNT(*) FROM orders")
        old, new = run("-m", "queryproof.cli", *args), run("-m", "oddrow.cli", *args)
        self.assertEqual((old.returncode, new.returncode), (1, 1))
        self.assertEqual(old.stdout, new.stdout)
        self.assertIn(b"MISMATCH", new.stdout)

class OutputEncodingTests(unittest.TestCase):
    def test_non_latin_text_with_legacy_encoding(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "catalog.json"
            path.write_text(CATALOG, encoding="utf-8")
            result = run("-m", "oddrow.cli", "--catalog", str(path),
                         "--candidate", "SELECT name FROM t", "--reference", "SELECT name FROM t",
                         PYTHONIOENCODING="cp1252")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("\u65e5\u672c", result.stdout.decode("utf-8"))

if __name__ == "__main__":
    unittest.main()

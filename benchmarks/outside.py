"""Run oddrow diff on query pairs written by another project.

The pairs are the pinned test pairs of datadog-labs/sqleq (Apache 2.0). They are not
bundled. Their labels say what PostgreSQL does, so --engine postgres is the fair test.

    git clone https://github.com/datadog-labs/sqleq && git -C sqleq checkout COMMIT
    python -m benchmarks.outside sqleq --output results.json
    python -m benchmarks.outside sqleq --recheck-passes 3000
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import time

from oddrow.diff import ENGINES, diff
from oddrow.schema import SchemaError, _statements, _strip_leading

COMMIT = "af495a7e01c25b5e1c56ca36b3b801f999d00964"


def load(root):
    for path in sorted((root / "tests/pairs").rglob("*.sql")):
        text = path.read_text(encoding="utf-8")
        label = re.search(r"^-- truth: (equivalent|not-equivalent)\s*$", text, re.M)
        parts = [_strip_leading(chunk)[0].rstrip().rstrip(";") for _, chunk in _statements(text)]
        tables = [p for p in parts if re.match(r"CREATE\s+TABLE\b", p, re.I)]
        queries = [p for p in parts if p.strip() and p not in tables and not re.match("declare", p, re.I)]
        if label and len(queries) == 2 and all(re.match(r"SELECT|WITH|\(", q, re.I) for q in queries):
            yield path.relative_to(root / "tests/pairs").as_posix(), label[1], queries, ";\n".join(tables)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--engine", choices=ENGINES, default="sqlite")
    parser.add_argument("--recheck-passes", type=int, metavar="DATASETS",
                        help="search again, much longer, where PASS disagrees with the label")
    args = parser.parse_args()
    commit = subprocess.run(["git", "-C", args.checkout, "rev-parse", "HEAD"],
                            capture_output=True, text=True, check=True).stdout.strip()
    if commit != COMMIT:
        print(f"Warning: recorded results used {COMMIT}, this is {commit}")
    records, longest, missed, rechecked = [], 0.0, [], 0
    for name, label, (old, new), schema in load(args.checkout):
        start = time.perf_counter()
        try:
            report = diff(old, new, schema, engine=args.engine)
        except SchemaError as exc:
            report = {"verdict": "ERROR", "reason": "schema", "message": str(exc)}
        longest = max(longest, time.perf_counter() - start)
        records.append({"pair": name, "label": label, **{k: report[k] for k in ("verdict", "reason", "message")}})
        if args.recheck_passes and label == "not-equivalent" and report["verdict"] == "PASS":
            rechecked += 1
            again = diff(old, new, schema, datasets=args.recheck_passes, seed=99, time_limit=30, engine=args.engine)
            if again["verdict"] == "FAIL":
                missed.append(name)
    counts = Counter((r["label"], r["verdict"]) for r in records)
    for (label, verdict), count in sorted(counts.items()):
        print(f"{label:15} {verdict:13} {count}")
    print(f"{len(records)} SELECT pairs; slowest {longest:.2f} s")
    if args.recheck_passes:
        print(f"Longer search on {rechecked} passes found {len(missed)} missed differences: {missed}")
    if args.output:
        args.output.write_text(json.dumps({"commit": commit, **({"engine": args.engine} if args.engine != "sqlite" else {}), "records": records}, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

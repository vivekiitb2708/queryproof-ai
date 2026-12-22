"""Run from a repo checkout: python -m benchmarks.run [--check|--write]."""
import argparse
from collections import Counter
import json
from pathlib import Path
from queryproof import verify

ROOT = Path(__file__).resolve().parents[1]

def run():
    cases = json.loads((ROOT/"benchmarks/cases.json").read_text())
    rows = []
    for case in cases:
        result = verify(case["candidate"], case["reference"], ordered=case["ordered"],
                        match_columns=case["match_columns"])
        rows.append({**case, "actual": result["verdict"], "correct": result["verdict"] == case["expected"],
                     "result": result})
    by_category = {}
    for category in sorted({case["category"] for case in cases}):
        subset = [r for r in rows if r["category"] == category]
        by_category[category] = {"total": len(subset), "correct": sum(r["correct"] for r in subset)}
    return {"dataset": "QueryProof Synthetic SQL-43 v0.1", "total": len(rows),
            "correct": sum(r["correct"] for r in rows), "by_category": by_category,
            "verdict_counts": dict(Counter(r["actual"] for r in rows)),
            "cases": rows}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = run()
    summary = {k:v for k,v in result.items() if k != "cases"}
    print(json.dumps(summary, indent=2))
    for r in result["cases"]:
        if not r["correct"]:
            print(f'{r["id"]}: expected {r["expected"]}, got {r["actual"]}')
    if args.write:
        (ROOT/"benchmarks/results.json").write_text(json.dumps(summary, indent=2)+"\n")
        # Demo uses measured outputs, not a simulated evaluator. Include representative cases.
        selected = {"QP-001","QP-010","QP-016","QP-024","QP-025","QP-032","QP-033","QP-040"}
        demo = {**summary, "cases": [r for r in result["cases"] if r["id"] in selected]}
        (ROOT/"docs/demo-data.json").write_text(json.dumps(demo, separators=(",", ":"))+"\n")
    if args.check:
        recorded = json.loads((ROOT/"benchmarks/results.json").read_text())
        if summary != recorded:
            print("Recorded summary differs; investigate before updating.")
            return 1
        return int(result["correct"] != result["total"])
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

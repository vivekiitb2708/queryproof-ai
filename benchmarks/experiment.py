"""Reproduce baseline and mutation results; inspect all per-case predictions."""
import argparse
import json
from pathlib import Path
from oddrow.engine import verify_on, _run, _equivalent
from oddrow.fixtures import PROFILES
from .mutations import cases

ROOT = Path(__file__).resolve().parents[1]
METHODS = ("execution_only", "single_fixture", "standard", "expanded")

def evaluate():
    records = []
    for case in cases():
        cand, ref = case["candidate"], case["reference"]
        opts = dict(ordered=case["ordered"], match_columns=case["match_columns"])
        base = verify_on(cand, ref, fixtures=("base",), **opts)
        standard = verify_on(cand, ref, fixtures=PROFILES["standard"], **opts)
        expanded = verify_on(cand, ref, fixtures=PROFILES["expanded"], **opts)
        if any(r["verdict"] not in ("AGREEMENT","MISMATCH") for r in (base,standard,expanded)):
            raise RuntimeError(f"Invalid experiment pair: {case['id']} {expanded['verdict']}")
        execution = "AGREEMENT" if base["evidence"][0]["candidate"]["status"] == "OK" else "MISMATCH"
        predictions = {"execution_only":execution, "single_fixture":base["verdict"],
                       "standard":standard["verdict"], "expanded":expanded["verdict"]}
        # Separate audit witness is not available to any evaluator method.
        a, b = _run(cand,"label-witness"), _run(ref,"label-witness")
        if a.status != "OK" or b.status != "OK":
            raise RuntimeError(f"Audit witness failed: {case['id']}")
        different = not _equivalent(a,b,**opts)
        witness = expanded["first_divergence"]["fixture"] if expanded["first_divergence"] else (
            "label-witness" if different else None)
        if case["expected"] == "MISMATCH" and witness is None:
            raise RuntimeError(f"No observed counterexample for authored non-equivalence: {case['id']}")
        if case["expected"] == "AGREEMENT" and witness is not None:
            raise RuntimeError(f"Authored equivalence contradicted: {case['id']} at {witness}")
        records.append({**case, "predictions":predictions, "label_audit_witness":witness,
                        "first_standard_difference":standard["first_divergence"],
                        "first_expanded_difference":expanded["first_divergence"]})
    stats = {}
    for method in METHODS:
        tp = sum(r["expected"] == "MISMATCH" and r["predictions"][method] == "MISMATCH" for r in records)
        fn = sum(r["expected"] == "MISMATCH" and r["predictions"][method] == "AGREEMENT" for r in records)
        fp = sum(r["expected"] == "AGREEMENT" and r["predictions"][method] == "MISMATCH" for r in records)
        tn = sum(r["expected"] == "AGREEMENT" and r["predictions"][method] == "AGREEMENT" for r in records)
        stats[method] = dict(correct=tp+tn, total=len(records), true_rejection=tp,
                             false_acceptance=fn, false_rejection=fp, true_acceptance=tn,
                             mutant_detection=round(tp/(tp+fn),6))
    return {"dataset":"QueryProof Mutation Suite 72 v0.2", "tasks":len({r["family"] for r in records}),
            "cases":len(records), "equivalent":sum(r["expected"] == "AGREEMENT" for r in records),
            "mutants":sum(r["expected"] == "MISMATCH" for r in records),
            "methods":stats, "records":records}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write",action="store_true")
    parser.add_argument("--check",action="store_true")
    args = parser.parse_args()
    result = evaluate()
    summary = {k:v for k,v in result.items() if k != "records"}
    print(json.dumps(summary, indent=2))
    if args.write:
        (ROOT/"benchmarks/mutation-cases.json").write_text(json.dumps(cases(),indent=2)+"\n")
        (ROOT/"benchmarks/mutation-results.json").write_text(json.dumps(result,indent=2)+"\n")
        (ROOT/"docs/experiment-data.json").write_text(json.dumps(summary,indent=2)+"\n")
    if args.check:
        assert json.loads((ROOT/"benchmarks/mutation-cases.json").read_text(encoding="utf-8")) == cases()
        recorded = json.loads((ROOT/"benchmarks/mutation-results.json").read_text(encoding="utf-8"))
        def signature(data):
            return {**{k:v for k,v in data.items() if k != "records"},
                "records":[{k:r[k] for k in ("id","expected","predictions","label_audit_witness")}
                    for r in data["records"]]}
        assert signature(recorded) == signature(result)
        assert json.loads((ROOT/"docs/experiment-data.json").read_text(encoding="utf-8")) == summary
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

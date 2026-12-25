"""Generate a compact recorded verification lab from real engine reports."""
import argparse
import json
from pathlib import Path
from oddrow import verify
from .run import run
from .mutations import cases

ROOT = Path(__file__).resolve().parents[1]

def build():
    regression = run()
    selected_ids = {"QP-001","QP-010","QP-016","QP-024","QP-025","QP-032","QP-033","QP-040"}
    selected = [case for case in regression["cases"] if case["id"] in selected_ids]
    selected += [case for case in cases() if case["id"] in {"QPM-02-2","QPM-06-3","QPM-12-3","QPM-23-2"}]
    recorded = []
    for case in selected:
        options = dict(ordered=case["ordered"], match_columns=case["match_columns"])
        record = {key:case[key] for key in ("id","intent","candidate","reference","ordered","match_columns")}
        record["profiles"] = {profile:verify(case["candidate"],case["reference"],profile=profile,**options)
                              for profile in ("standard","expanded")}
        recorded.append(record)
    return {**{k:v for k,v in regression.items() if k != "cases"}, "cases":recorded}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = build()
    path = ROOT/"docs/demo-data.json"
    if args.write:
        path.write_text(json.dumps(data,separators=(",",":"))+"\n")
    if args.check:
        # Compare report identity and verdicts across SQLite versions: engine error
        # message wording and internal row ordering may differ.
        old = json.loads(path.read_text(encoding="utf-8"))
        def signature(d):
            return {**{k:v for k,v in d.items() if k!="cases"},
                "cases":[{**{k:v for k,v in c.items() if k!="profiles"},
                    "profiles":{p:(r["verdict"],r["fixtures_passed"],r["fixtures_total"])
                        for p,r in c["profiles"].items()}} for c in d["cases"]]}
        assert signature(old)==signature(data)
    print(f"Recorded {len(data['cases'])} scenarios across 2 profiles.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

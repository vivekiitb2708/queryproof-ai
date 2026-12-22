import argparse
import json
from .engine import verify

def main():
    parser = argparse.ArgumentParser(description="Verify AI-generated SQLite queries against a trusted reference.")
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--ordered", action="store_true")
    parser.add_argument("--match-columns", action="store_true")
    args = parser.parse_args()
    report = verify(args.candidate, args.reference, ordered=args.ordered, match_columns=args.match_columns)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["verdict"] == "AGREEMENT" else 1

if __name__ == "__main__":
    raise SystemExit(main())

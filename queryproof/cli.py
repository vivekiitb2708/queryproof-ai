import argparse
import json
from .isolation import verify_isolated

def main():
    parser = argparse.ArgumentParser(description="Verify AI-generated SQLite queries against a trusted reference.")
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--ordered", action="store_true")
    parser.add_argument("--match-columns", action="store_true")
    parser.add_argument("--profile", choices=["standard", "expanded"], default="standard")
    args = parser.parse_args()
    report = verify_isolated(args.candidate, args.reference, ordered=args.ordered, match_columns=args.match_columns, profile=args.profile)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["verdict"] == "AGREEMENT" else 1

if __name__ == "__main__":
    raise SystemExit(main())

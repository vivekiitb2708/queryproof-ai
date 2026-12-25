import argparse
import json
from pathlib import Path
import sys
from .isolation import verify_isolated, inspect_isolated

def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def main():
    # Redirected output on Windows otherwise uses a legacy code page and can crash.
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv)>1 and sys.argv[1]=="batch":
        from .batch import evaluate_batch
        from .reports import write_reports
        p=argparse.ArgumentParser(description="Evaluate supplied model outputs")
        p.add_argument("input"); p.add_argument("--output",required=True)
        args=p.parse_args(sys.argv[2:])
        report=evaluate_batch(load_json(args.input))
        write_reports(report,args.output)
        print(json.dumps(report["models"],indent=2))
        return 0
    inspect=len(sys.argv)>1 and sys.argv[1]=="plan"
    p=argparse.ArgumentParser(description="Inspect SQLite plans" if inspect else "Verify AI-generated SQL")
    p.add_argument("--candidate",required=True); p.add_argument("--reference",required=True)
    p.add_argument("--catalog",help="Typed synthetic fixture JSON file")
    if inspect:
        p.add_argument("--fixture")
        p.add_argument("--repetitions",type=int,choices=range(1,6),default=3)
    else:
        p.add_argument("--ordered",action="store_true")
        p.add_argument("--match-columns",action="store_true")
        p.add_argument("--profile",choices=["standard","expanded","custom"],default="standard")
    args=p.parse_args(sys.argv[2:] if inspect else None)
    catalog=load_json(args.catalog) if args.catalog else None
    try:
        if inspect:
            report=inspect_isolated(args.candidate,args.reference,catalog=catalog,
                                    fixture=args.fixture,repetitions=args.repetitions)
            success=all(report.get(k,{}).get("status")=="OK" for k in ("candidate","reference"))
        else:
            profile="custom" if catalog else args.profile
            report=verify_isolated(args.candidate,args.reference,ordered=args.ordered,
                                   match_columns=args.match_columns,profile=profile,catalog=catalog)
            success=report["verdict"]=="AGREEMENT"
    except ValueError as exc:
        p.error(str(exc))
    print(json.dumps(report,indent=2,ensure_ascii=False))
    return 0 if success else 1

if __name__=="__main__":
    raise SystemExit(main())

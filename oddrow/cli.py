import argparse
import json
from pathlib import Path
import sys
from .diff import ENGINES, EXIT_CODES
from .isolation import diff_isolated, inspect_isolated, verify_isolated
from .render import render_text
from .pg_engine import LabError
from .schema import SchemaError

def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

class _DiffParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse exits with 2, which here would read as INCONCLUSIVE.
        self.print_usage(sys.stderr)
        self.exit(EXIT_CODES["ERROR"], f"{self.prog}: error: {message}\n")

def diff_command(argv):
    p=_DiffParser(prog="oddrow diff",
        description="Search for rows on which two SQL queries give different answers.",
        epilog="Exit codes: 0 PASS, 1 FAIL, 2 INCONCLUSIVE, 3 ERROR.")
    p.add_argument("old",help="file with the trusted query")
    p.add_argument("new",help="file with the query to check")
    p.add_argument("--schema",required=True,help="file with CREATE TABLE statements")
    p.add_argument("--engine",choices=ENGINES,default="sqlite",
                   help="postgres needs a disposable local PostgreSQL 17 server; see docs/POSTGRES.md (default: sqlite)")
    p.add_argument("--time-zone",default="UTC",help="PostgreSQL session time zone (default: UTC)")
    p.add_argument("--json",action="store_true",help="print the full report as JSON")
    order=p.add_mutually_exclusive_group()
    order.add_argument("--ordered",dest="ordered",action="store_true",default=None,help="always compare row order")
    order.add_argument("--unordered",dest="ordered",action="store_false",help="never compare row order")
    p.add_argument("--tolerance",type=float,default=0.0,help="largest accepted decimal difference (default: 0)")
    p.add_argument("--datasets",type=int,default=200,help="databases to try (default: 200)")
    p.add_argument("--seed",type=int,default=0,help="change this to try different data")
    args=p.parse_args(argv)
    if not 1<=args.datasets<=10_000:
        p.error("--datasets must be between 1 and 10,000")
    if not 0<=args.tolerance<float("inf"):
        p.error("--tolerance must be zero or more")
    try:
        old,new,schema=(Path(f).read_text(encoding="utf-8-sig") for f in (args.old,args.new,args.schema))
        report=diff_isolated(old,new,schema,ordered=args.ordered,tolerance=args.tolerance,
                             datasets=args.datasets,seed=args.seed,engine=args.engine,time_zone=args.time_zone)
    except LabError as exc:
        p.error(str(exc))
    except SchemaError as exc:
        p.error(f"{args.schema}: {exc}")
    except (OSError,UnicodeError) as exc:
        p.error(str(exc))
    print(json.dumps(report,indent=2,ensure_ascii=False) if args.json else render_text(report))
    return EXIT_CODES[report["verdict"]]

def main():
    # Redirected output on Windows otherwise uses a legacy code page and can crash.
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv)>1 and sys.argv[1]=="diff":
        return diff_command(sys.argv[2:])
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

"""Defense-in-depth process isolation for the local CLI and API."""
from __future__ import annotations
import json
import subprocess
import sys
from .fixtures import PROFILES
from .catalog import validate
from .pg_engine import LabError
from .schema import SchemaError, read_schema

DEFAULT_TIMEOUT = 12.0

def _dispatch(payload, timeout):
    try:
        result = subprocess.run([sys.executable, "-m", "oddrow.worker"],
            input=json.dumps(payload,allow_nan=False), capture_output=True, text=True,
            encoding="utf-8", timeout=timeout, check=False)
        if result.returncode==0:
            output=json.loads(result.stdout)
            if isinstance(output,dict):
                return output
        return {"status":"WORKER_ERROR","detail":"Worker exited without a valid report."}
    except subprocess.TimeoutExpired:
        return {"status":"LIMIT","detail":"Worker exceeded parent wall-clock deadline."}
    except (OSError,ValueError,UnicodeError):
        return {"status":"WORKER_ERROR","detail":"Worker unavailable or returned an invalid report."}

def verify_isolated(candidate: str, reference: str, *, ordered: bool = False,
                    match_columns: bool = False, profile: str = "standard",
                    timeout: float = DEFAULT_TIMEOUT, catalog=None) -> dict:
    if profile=="custom":
        validate(catalog)
        total=len(catalog["fixtures"])
    elif profile in PROFILES and catalog is None:
        total=len(PROFILES[profile])
    else:
        raise ValueError("Use standard/expanded or custom with catalog")
    payload=dict(operation="verify",candidate=candidate,reference=reference,ordered=ordered,
                 match_columns=match_columns,profile=profile,catalog=catalog)
    report=_dispatch(payload,timeout)
    if "verdict" in report:
        return report
    return {"verdict":report.get("status","WORKER_ERROR"),"fixtures_passed":0,"fixtures_total":total,
            "evidence":[],"first_divergence":None,"profile":profile,"detail":report.get("detail","Invalid worker report")}

def inspect_isolated(candidate,reference,*,catalog=None,fixture=None,repetitions=3,timeout=DEFAULT_TIMEOUT):
    if catalog is not None: validate(catalog)
    return _dispatch(dict(operation="plan",candidate=candidate,reference=reference,
                          catalog=catalog,fixture=fixture,repetitions=repetitions),timeout)

def diff_isolated(old, new, schema, *, timeout=20.0, **options):
    """Run oddrow.diff.diff in a worker process. Raises SchemaError for a bad schema
    and LabError if the PostgreSQL server cannot be used."""
    if options.get("engine","sqlite")=="sqlite":
        read_schema(schema)
    report=_dispatch(dict(operation="diff",old=old,new=new,schema=schema,**options),timeout)
    if "schema_error" in report:
        raise SchemaError(report["schema_error"])
    if "lab_error" in report:
        raise LabError(report["lab_error"])
    if "verdict" in report:
        return report
    timed_out=report.get("status")=="LIMIT"
    return {"verdict":"INCONCLUSIVE" if timed_out else "ERROR",
            "reason":"limit" if timed_out else "checker_failed",
            "message":report.get("detail","Invalid worker report"),"counterexample":None}

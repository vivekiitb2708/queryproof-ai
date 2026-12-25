"""Private subprocess entry point; no external database or model access."""
import json
import sys
from .engine import verify

def set_resource_limits(cpu_seconds=8):
    # Linux only: RLIMIT_AS behaves differently on other platforms. Never raise limits.
    if not sys.platform.startswith("linux"):
        return "wall_clock_only"
    try:
        import resource
        for name, requested in ((resource.RLIMIT_AS, 384 * 1024 * 1024),
                                (resource.RLIMIT_CPU, cpu_seconds),
                                (resource.RLIMIT_CORE, 0)):
            soft, hard = resource.getrlimit(name)
            ceiling = min(v for v in (requested, soft, hard) if v != resource.RLIM_INFINITY)
            resource.setrlimit(name, (ceiling, ceiling))
        return "linux_resource_limits"
    except (OSError, ValueError, ImportError):
        return "wall_clock_only"

def main():
    payload = json.load(sys.stdin)
    operation=payload.pop("operation","verify")
    isolation = set_resource_limits(20 if operation=="diff" else 8)
    if operation=="diff":
        from .diff import diff
        from .pg_engine import LabError
        from .schema import SchemaError
        try:
            result=diff(**payload)
        except SchemaError as exc:
            result={"schema_error":str(exc)}
        except LabError as exc:
            result={"lab_error":str(exc)}
    elif operation=="plan":
        from .plans import compare_plans
        result=compare_plans(**payload)
    elif operation=="verify":
        catalog=payload.pop("catalog",None)
        if payload.get("profile")=="custom":
            from .catalog import verify_custom
            payload.pop("profile")
            result=verify_custom(catalog=catalog,**payload)
        else:
            result=verify(**payload)
    else:
        raise ValueError("unknown worker operation")
    result["isolation"] = isolation
    print(json.dumps(result, allow_nan=False))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

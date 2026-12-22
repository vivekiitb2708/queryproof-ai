"""Defense-in-depth process isolation for the local CLI and API."""
from __future__ import annotations
import json
import subprocess
import sys
from .fixtures import PROFILES

DEFAULT_TIMEOUT = 12.0

def verify_isolated(candidate: str, reference: str, *, ordered: bool = False,
                    match_columns: bool = False, profile: str = "standard",
                    timeout: float = DEFAULT_TIMEOUT) -> dict:
    """Use a fresh Python interpreter and parent-enforced wall-clock timeout."""
    if profile not in PROFILES:
        raise ValueError("profile must be standard or expanded")
    payload = dict(candidate=candidate, reference=reference, ordered=ordered,
                   match_columns=match_columns, profile=profile)
    try:
        result = subprocess.run([sys.executable, "-m", "queryproof.worker"],
            input=json.dumps(payload), capture_output=True, text=True,
            encoding="utf-8", timeout=timeout, check=False)
        if result.returncode != 0:
            status, detail = "WORKER_ERROR", "Verification worker exited without a valid report."
        else:
            output = json.loads(result.stdout)
            if not isinstance(output, dict) or "verdict" not in output:
                raise ValueError("unexpected worker response")
            return output
    except subprocess.TimeoutExpired:
        status, detail = "LIMIT", "Verification process exceeded its wall-clock deadline."
    except (OSError, ValueError, UnicodeError):
        status, detail = "WORKER_ERROR", "Verification worker unavailable or returned an invalid report."
    return {"verdict": status, "fixtures_passed": 0, "fixtures_total": len(PROFILES[profile]),
            "evidence": [], "first_divergence": None, "profile": profile, "detail": detail}

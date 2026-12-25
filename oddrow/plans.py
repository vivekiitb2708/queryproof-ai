"""SQLite planner observations (not optimizer guarantees)."""
from statistics import median
from time import perf_counter_ns
from .engine import _run
from .catalog import runner_for

def _one(sql, fixture, runner, repetitions):
    plan = runner(sql,fixture,explain=True)
    if plan.status!="OK":
        return {"status":plan.status,"detail":plan.detail,"steps":[],"median_ms":None,
                "warnings":[]}
    details=[str(row[-1]) for row in plan.rows]
    warnings=[]
    if any("SCAN " in step and "USING INDEX" not in step and "USING COVERING INDEX" not in step for step in details):
        warnings.append("Full scan observed; may be appropriate for small fixtures.")
    if any("TEMP B-TREE" in step for step in details):
        warnings.append("Temporary B-tree observed (sort/group/distinct).")
    times=[]
    for _ in range(repetitions):
        start=perf_counter_ns()
        result=runner(sql,fixture)
        milliseconds=(perf_counter_ns()-start)/1e6
        if result.status!="OK":
            return {"status":result.status,"detail":result.detail,"steps":details,
                    "median_ms":None,"warnings":warnings}
        times.append(milliseconds)
    return {"status":"OK","detail":"","steps":details,"median_ms":round(median(times),4),
            "warnings":warnings,"observations":repetitions}

def compare_plans(candidate,reference,*,catalog=None,fixture=None,repetitions=3):
    if type(repetitions) is not int or not 1<=repetitions<=5:
        raise ValueError("repetitions must be 1–5")
    if catalog is None:
        from .fixtures import PROFILES
        fixture=fixture or "base"
        if fixture not in PROFILES["expanded"]:
            raise ValueError("Unknown built-in fixture")
        runner=_run
    else:
        runner=runner_for(catalog)
        fixture=fixture or next(iter(catalog["fixtures"]))
        if fixture not in catalog["fixtures"]:
            raise ValueError("Unknown custom fixture")
    return {"engine":"sqlite","fixture":fixture,
            "candidate":_one(candidate,fixture,runner,repetitions),
            "reference":_one(reference,fixture,runner,repetitions),
            "detail":"Observed SQLite EXPLAIN QUERY PLAN. Times include fixture setup and query execution; not production latency or optimizer cost."}

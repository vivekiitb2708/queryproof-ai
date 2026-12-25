"""Evaluate supplied candidate SQL, not provider API calls."""
from collections import Counter
import math
import time
from .isolation import verify_isolated
from .catalog import validate

MAX_PAIRS=36

def validate_batch(data):
    if not isinstance(data,dict):
        raise ValueError("Batch must be an object")
    tasks, submissions=data.get("tasks"),data.get("submissions")
    profile=data.get("profile","standard")
    if profile not in ("standard","expanded","custom"):
        raise ValueError("Unknown profile")
    catalog=data.get("catalog")
    if profile=="custom": validate(catalog)
    elif catalog is not None: raise ValueError("Catalog requires custom profile")
    if not isinstance(tasks,list) or not 1<=len(tasks)<=MAX_PAIRS or not isinstance(submissions,list) or not 1<=len(submissions)<=MAX_PAIRS:
        raise ValueError("Batch requires 1–36 tasks and submissions")
    by_id={}
    def valid_label(x): return isinstance(x,str) and bool(x.strip()) and len(x)<=100
    def valid_sql(x): return isinstance(x,str) and bool(x.strip()) and len(x)<=12000
    for t in tasks:
        if not isinstance(t,dict) or not valid_label(t.get("id")) or t["id"] in by_id or not valid_sql(t.get("reference")):
            raise ValueError("Task requires unique id and reference SQL")
        if any(k in t and type(t[k]) is not bool for k in ("ordered","match_columns")):
            raise ValueError("Task options must be boolean")
        by_id[t["id"]]=t
    seen=set()
    for s in submissions:
        if not isinstance(s,dict) or not valid_label(s.get("model")) or not valid_label(s.get("task_id")) or s["task_id"] not in by_id or not valid_sql(s.get("candidate")):
            raise ValueError("Submission requires model, known task_id and candidate SQL")
        key=(s["model"],s["task_id"])
        if key in seen: raise ValueError("Duplicate model/task submission")
        seen.add(key)
        for k in ("cost_usd","latency_ms"):
            if k in s and (type(s[k]) not in (int,float) or not math.isfinite(s[k]) or not 0<=s[k]<=1e9):
                raise ValueError("Cost and latency must be finite nonnegative numbers")
    return by_id

def evaluate_batch(data, *, evaluator=verify_isolated, deadline_s=40):
    tasks=validate_batch(data)
    profile=data.get("profile","standard")
    deadline=time.monotonic()+deadline_s
    records=[]
    for sub in data["submissions"]:
        task=tasks[sub["task_id"]]
        remaining=deadline-time.monotonic()
        if remaining<=0:
            result={"verdict":"NOT_RUN","fixtures_passed":0,"fixtures_total":0,"first_divergence":None}
        else:
            result=evaluator(sub["candidate"],task["reference"], profile=profile,
                catalog=data.get("catalog"),ordered=task.get("ordered",False),
                match_columns=task.get("match_columns",False),timeout=min(12,remaining))
        row={k:sub[k] for k in ("model","task_id","cost_usd","latency_ms") if k in sub}
        row.update({k:result.get(k) for k in ("verdict","fixtures_passed","fixtures_total","first_divergence")})
        records.append(row)
    models=[]
    for model in sorted({r["model"] for r in records}):
        group=[r for r in records if r["model"]==model]
        counts=Counter(r["verdict"] for r in group)
        agreed=counts["AGREEMENT"]
        evaluated=sum(counts[v] for v in ("AGREEMENT","MISMATCH","UNSAFE","INVALID"))
        costs=[r["cost_usd"] for r in group if "cost_usd" in r]
        models.append({"model":model,"submitted":len(group),"task_total":len(tasks),
            "evaluated":evaluated,"agreed":agreed,"verdicts":dict(counts),
            "agreement_rate":round(agreed/evaluated,6) if evaluated else None,
            "coverage":round(evaluated/len(tasks),6),
            "reported_cost_usd":round(sum(costs),8) if len(costs)==len(group) else None,
            "cost_per_agreement_usd":round(sum(costs)/agreed,8) if agreed and len(costs)==len(group) else None})
    return {"profile":profile,"task_count":len(tasks),"submission_count":len(records),
        "models":models,"records":records,
        "detail":"Agreement is finite-fixture evidence. Cost/latency are supplied metadata, not measured provider prices. Non-evaluated cases are excluded from agreement rate; compare coverage."}

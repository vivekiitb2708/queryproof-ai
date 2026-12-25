"""Build the recorded Studio demo; submissions are authored controls, not LLM outputs."""
import argparse
import json
from pathlib import Path
from oddrow import verify
from oddrow.batch import evaluate_batch
from oddrow.engine import _run
from .mutations import cases

ROOT=Path(__file__).resolve().parents[1]

def build():
    families={"paid_total","positive","calendar_year","paid_count","name_exact","refunded_orders","rare_amount","rare_region"}
    selected=[r for r in cases() if r["family"] in families]
    task_map={}
    submissions=[]
    for r in selected:
        task_map[r["family"]]={"id":r["family"],"reference":r["reference"],"ordered":r["ordered"]}
        submissions.append({"task_id":r["family"],"model":{
            "1":"Equivalent controls","2":"Mutation set A","3":"Mutation set B"}[r["id"][-1]],"candidate":r["candidate"]})
    payload={"profile":"expanded","tasks":list(task_map.values()),"submissions":submissions}
    def direct(a,b,*,catalog=None,timeout=None,**kw):
        return verify(a,b,**kw)
    report=evaluate_batch(payload,evaluator=direct,deadline_s=180)
    if any(m["evaluated"]!=len(task_map) for m in report["models"]):
        raise RuntimeError("Incomplete studio recording")
    cand="SELECT status, COUNT(*) FROM orders GROUP BY status"
    ref="SELECT status, COUNT(id) FROM orders GROUP BY status"
    plans={}
    for k,q in (("candidate",cand),("reference",ref)):
        p=_run(q,"base",explain=True)
        plans[k]={"status":p.status,"steps":[r[-1] for r in p.rows],"median_ms":None,
                  "warnings":["Plan includes a temporary B-tree"] if any("TEMP B-TREE" in r[-1] for r in p.rows) else []}
    return {"description":"Recorded self-authored synthetic controls and mutations; not actual model outputs.",
            "batch_input":payload,"batch_report":report,"plan_input":{"candidate":cand,"reference":ref},
            "plan_report":{"engine":"sqlite","fixture":"base",**plans,
                           "detail":"Recorded actual EXPLAIN QUERY PLAN; timing intentionally omitted."}}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--write",action="store_true");p.add_argument("--check",action="store_true")
    args=p.parse_args();data=build()
    path=ROOT/"docs/studio-data.json"
    if args.write:
        path.write_text(json.dumps(data,indent=2,allow_nan=False)+"\n")
        (ROOT/"examples/model-submissions.json").write_text(json.dumps(data["batch_input"],indent=2)+"\n")
    if args.check:
        old=json.loads(path.read_text(encoding="utf-8"))
        assert old["batch_input"]==data["batch_input"]
        assert old["batch_report"]["models"]==data["batch_report"]["models"]
        assert [(r["task_id"],r["model"],r["verdict"]) for r in old["batch_report"]["records"]]==[(r["task_id"],r["model"],r["verdict"]) for r in data["batch_report"]["records"]]
    print(json.dumps(data["batch_report"]["models"],indent=2))

if __name__=="__main__": main()

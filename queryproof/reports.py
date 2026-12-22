"""Portable, escaped model comparison reports."""
import csv
import html
import io
import json
from pathlib import Path

FIELDS=("model","task_id","verdict","fixtures_passed","fixtures_total","cost_usd","latency_ms")

def _safe_cell(value):
    if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")):
        return "'"+value
    return value

def csv_text(report):
    buf=io.StringIO(newline="")
    writer=csv.DictWriter(buf,fieldnames=FIELDS,extrasaction="ignore")
    writer.writeheader()
    for row in report["records"]:
        writer.writerow({k:_safe_cell(v) for k,v in row.items() if k in FIELDS})
    return buf.getvalue()

def html_text(report):
    esc=lambda x:html.escape(str(x))
    columns=("model","submitted","evaluated","agreed","agreement_rate","coverage","cost_per_agreement_usd")
    summaries="".join("<tr>"+"".join(f"<td>{esc(model.get(k,'—'))}</td>" for k in columns)+"</tr>" for model in report["models"])
    rows="".join("<tr>"+"".join(f"<td>{esc(row.get(k,'—'))}</td>" for k in FIELDS)+"</tr>" for row in report["records"])
    heads=lambda keys:"<tr>"+"".join(f"<th>{esc(k.replace('_',' ').title())}</th>" for k in keys)+"</tr>"
    return ("<!doctype html><html lang='en'><meta charset='utf-8'><title>QueryProof evaluation</title>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'><style>body{font:16px system-ui;color:#14233b;background:#f4f7fb;margin:2rem}table{border-collapse:collapse;background:white;width:100%;margin-bottom:2rem}td,th{padding:.6rem;border:1px solid #cbd5e1;text-align:left}th{background:#dce9f7}h1{color:#164e63}.scroll{overflow:auto}</style>"
        f"<h1>QueryProof evaluation report</h1><p>Profile: {esc(report['profile'])} · {report['task_count']} tasks · {report['submission_count']} submissions</p><p>{esc(report['detail'])}</p>"
        f"<h2>Model comparison</h2><div class='scroll'><table>{heads(columns)}{summaries}</table></div>"
        f"<h2>Case decisions</h2><div class='scroll'><table>{heads(FIELDS)}{rows}</table></div></html>")

def write_reports(report, directory):
    dest=Path(directory)
    dest.mkdir(parents=True,exist_ok=True)
    if any((dest/name).exists() for name in ("report.json","cases.csv","report.html")):
        raise FileExistsError("Report destination already contains an output")
    for name,content in (("report.json",json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)+"\n"),
                         ("cases.csv",csv_text(report)),("report.html",html_text(report))):
        with (dest/name).open("x",encoding="utf-8",newline="") as f:
            f.write(content)

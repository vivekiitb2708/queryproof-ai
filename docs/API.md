# Local API contract · v0.4

## Start
```bash
python -m oddrow.api --port 8080
```
The server binds to 127.0.0.1 only. No accounts, CORS support, or production deployment is implemented.

## POST /v1/verify
Content-Type: application/json. Request body ≤ 100,000 bytes.

```json
{
  "candidate": "SELECT COUNT(amount) FROM orders",
  "reference": "SELECT COUNT(*) FROM orders",
  "ordered": false,
  "match_columns": false,
  "profile": "expanded"
}
```

```bash
curl http://127.0.0.1:8080/v1/verify \
  -H 'Content-Type: application/json' \
  -d '{"candidate":"SELECT COUNT(amount) FROM orders","reference":"SELECT COUNT(*) FROM orders"}'
```

HTTP 200 reports semantic or policy verdicts, not transport failures. Fields:
- `verdict`: AGREEMENT, MISMATCH, UNSAFE, LIMIT, INVALID, REFERENCE_ERROR, WORKER_ERROR.
- `fixtures_passed`, `fixtures_total`: count of matching fixtures and total fixture count.
- `evidence`: per-fixture objects with `fixture`, `matches`, `candidate`, and `reference`.
- Each candidate/reference output has `status`, `columns`, `rows`, and `detail`.
- `profile`: standard (default, 4 fixtures) or expanded (12 fixtures).
- `first_divergence`: first failing fixture and structured difference, or null. Each evidence object also includes `difference`: execution, column_count, column_names, row_multiplicity (exact counts and up to 6 unique extra/missing rows), row_order or none.
- `isolation`: worker's Linux resource limits or wall-clock-only mode when a report was returned.
- `detail`: scope note or error.

If a reference fails, evaluation is invalidated; evidence is empty and fixtures_passed is zero. HTTP 400 indicates malformed inputs, 413 invalid body length, 415 incorrect content type, 404 unknown route.

## GET /health
Returns {"status":"ok","version":"<package version>"}.

## GET /
Interactive lab. A source checkout is required to serve demo assets. 

## Safety notes
The only database is a new synthetic, in-memory SQLite database per execution. Syntactically valid SELECT statements may still be denied if they reference restricted resources. No extensions are enabled. The worker adds a parent-enforced 12-second wall-clock deadline and attempts to apply 384 MiB address-space, 8 CPU-second and zero core-dump ceilings on Linux. On unsupported platforms, only the wall-clock deadline and SQLite controls apply. There is no network/filesystem namespace, privilege separation or production sandbox. Do not expose this API to untrusted network traffic.

## v0.4 extension (local API)

### POST /v1/verify — custom catalog

Set profile to "custom" and catalog to an object conforming to [ENTERPRISE.md](ENTERPRISE.md). The candidate and reference use only those typed, in-memory tables. The existing standard/expanded profiles remain unchanged.

### POST /v1/plan

```json
{"candidate":"SELECT id FROM orders","reference":"SELECT id FROM orders","fixture":"base","repetitions":3}
```

Returns candidate/reference status, plan steps, warnings and optional median_ms. Optionally include a typed custom catalog and its fixture name. Bad worker outcomes are returned as status/detail rather than a plan. Times include fixture construction.

### POST /v1/batch

```json
{"profile":"standard","tasks":[{"id":"count","reference":"SELECT COUNT(*) FROM orders"}],
 "submissions":[{"task_id":"count","model":"example-control","candidate":"SELECT COUNT(1) FROM orders"}]}
```

Returns models and records (including first divergence), task/submission counts and a scope note. Optional cost_usd and latency_ms attach supplied metadata. Up to 36 submissions total and 100 KB request body. The API does not persist requests or provide authentication; keep it loopback-only.

### GET /studio.html and /pilot.html

Evaluation workspace and proposed pilot landing page. On GitHub Pages, Studio displays recorded evidence and exports it; custom executions require the local API.

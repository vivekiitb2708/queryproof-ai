# Local API contract · v0.1

## Start
```bash
python -m queryproof.api --port 8080
```
The server binds to 127.0.0.1 only. No accounts, CORS support, or production deployment is implemented.

## POST /v1/verify
Content-Type: application/json. Request body ≤ 100,000 bytes.

```json
{
  "candidate": "SELECT COUNT(amount) FROM orders",
  "reference": "SELECT COUNT(*) FROM orders",
  "ordered": false,
  "match_columns": false
}
```

```bash
curl http://127.0.0.1:8080/v1/verify \
  -H 'Content-Type: application/json' \
  -d '{"candidate":"SELECT COUNT(amount) FROM orders","reference":"SELECT COUNT(*) FROM orders"}'
```

HTTP 200 reports semantic or policy verdicts, not transport failures. Fields:
- `verdict`: AGREEMENT, MISMATCH, UNSAFE, LIMIT, INVALID, REFERENCE_ERROR.
- `fixtures_passed`, `fixtures_total`: count of matching fixtures and total fixture count.
- `evidence`: per-fixture objects with `fixture`, `matches`, `candidate`, and `reference`.
- Each candidate/reference output has `status`, `columns`, `rows`, and `detail`.
- `detail`: scope note or reference error.

If a reference fails, evaluation is invalidated; evidence is empty and fixtures_passed is zero. HTTP 400 indicates malformed inputs, 413 invalid body length, 415 incorrect content type, 404 unknown route.

## GET /health
Returns {"status":"ok","version":"0.1.0"}.

## GET /
Interactive lab. A source checkout is required to serve demo assets. 

## Safety notes
The only database is a new synthetic, in-memory SQLite database per execution. Syntactically valid SELECT statements may still be denied if they reference restricted resources. No extensions are enabled. Deadline checks are cooperative; limits are not OS isolation. Do not expose this API to untrusted network traffic.

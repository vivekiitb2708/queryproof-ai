# QueryProof enterprise integration (v0.4)

## 1. Custom synthetic schema (SQLite)

Use a JSON catalog instead of attaching an existing database or importing arbitrary DDL.

```bash
python -m queryproof.cli --catalog examples/retail-catalog.json \
  --candidate "SELECT COUNT(amount) FROM sales" \
  --reference "SELECT COUNT(*) FROM sales"
```

A catalog contains `tables` (a map of table names to column specifications) and `fixtures` (a map of fixture names to table-row arrays). Types are integer, real and text. Optional `nullable:false` and `restricted:true` declare column policy. Identifiers are bounded, lower-case and quoted; values are inserted using parameters. The verifier uses fresh in-memory databases, not existing SQLite files. It does not infer keys, enforce foreign keys or generate custom fixtures automatically. Use only synthetic, authorized, non-sensitive values.

Limits: 1–8 tables; 1–12 columns/table; 1–12 fixtures; 200 rows/table/fixture; text up to 2,000 characters. Restricted column reads are denied by the SQLite authorizer. CLI/API worker applies a parent timeout and best-effort Linux process ceilings.

## 2. Query plan analysis

```bash
python -m queryproof.cli plan --candidate "SELECT status, COUNT(*) FROM orders GROUP BY status" \
  --reference "SELECT status, COUNT(id) FROM orders GROUP BY status"
```

Add `--catalog` and `--fixture` to use a custom schema. SQLite `EXPLAIN QUERY PLAN` emits planner steps without executing the candidate; the separately measured executions are bounded by the usual policy. Scan/sort observations are advisory. Median timings include fresh fixture construction, authorization, execution and materialization; they are not a production latency benchmark. Do not rank enterprise performance from these tiny fixtures.

## 3. Disposable PostgreSQL 16 lab

**Optional integration**, confined to a localhost database named `queryproof_lab` and the reader role `qp_reader`. Never point at a production server. Setup requires a fresh lab; it creates, does not drop or replace, schemas and a restricted reader. A separate admin connection is used only to seed fabricated data. The provided Compose service binds to loopback and contains development-only passwords. The API does not accept a PostgreSQL DSN.

Install optional packages and start the lab:

```bash
python -m pip install '.[postgres]'
docker compose up -d --wait
export QP_PG_ADMIN_DSN='host=127.0.0.1 port=55432 dbname=queryproof_lab user=qp_admin password=qp_dev_admin_only'
export QP_PG_READER_PASSWORD='qp_dev_reader_only'
export QP_PG_READER_DSN='host=127.0.0.1 port=55432 dbname=queryproof_lab user=qp_reader password=qp_dev_reader_only'
python -m queryproof.postgres setup
python -m queryproof.postgres verify --candidate 'SELECT COUNT(amount) FROM orders' \
  --reference 'SELECT COUNT(*) FROM orders' --profile expanded
python -m queryproof.postgres plan --query 'SELECT id FROM orders'
python -m unittest discover -s tests -p test_postgres.py -v
```

The parser permits a limited SELECT subset with known relations and functions; data-changing statements, qualified relation/function access, recursive CTEs, casts, locking and unsupported constructs are denied. Reader has column grants and read-only transactions, plus statement/lock timeouts. Result comparison is performed within PostgreSQL (not cross-dialect equivalence); nonintegral exact numeric values use tagged decimal strings, and unsupported outputs fail closed. PostgreSQL planning uses EXPLAIN without ANALYZE. Unsupported SQL is expected and may be conservatively rejected. This is a controlled synthetic fixture adapter; it is not a secure universal SQL sandbox or data connector.

Stop the disposable service using `docker compose down`. PostgreSQL service tests run in a dedicated GitHub Actions job; local test runs without dependencies or a database skip them.

## 4. Batch evaluation and model comparison

Import candidate SQL generated elsewhere, one unique model/task pair per submission. Each task contains a reference query supplied by a reviewer. Model identifiers are labels supplied by the caller; no model APIs or vendor pricing are invoked.

```bash
python -m queryproof.cli batch examples/model-submissions.json --output runs/example-001
```

Outputs: report.json, cases.csv (formula-prefix escaped), report.html (HTML escaped). Existing output filenames are not overwritten. Batch comparison reports agreed, evaluated, submitted, total tasks, verdict counts, agreement rate and task coverage. Optional supplied `cost_usd` and `latency_ms` are not measured by QueryProof; cost per agreement is calculated only if every submission in the model group supplies cost and at least one agrees. A 40-second overall budget marks unstarted submissions NOT_RUN. Reference errors, limits and worker errors do not count as evaluated and lower coverage.

The Studio sample uses authored equivalent controls and two mutation groups from the existing benchmark, explicitly not actual model results. Its JSON results are generated by the verifier. Use your own reviewed task data and real model outputs for a commercial evaluation.

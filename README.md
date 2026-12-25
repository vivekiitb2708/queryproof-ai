<div align="center">

# OddRow

**An independent verification engine for AI-generated SQL.**

Evidence-first evaluation · Counterexample analysis · Read-only execution · Reproducible benchmarks

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![SQLite](https://img.shields.io/badge/Engine-SQLite-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Verify](https://github.com/vivekiitb2708/queryproof-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/vivekiitb2708/queryproof-ai/actions/workflows/ci.yml)

[Quickstart](#quickstart) · [Architecture](#architecture) · [Benchmark](#benchmark-results) · [API](docs/API.md) · [Research note](docs/RESEARCH.md) · [Roadmap](docs/ROADMAP.md)

</div>

> **Renamed:** OddRow was previously QueryProof AI. `import queryproof`, `python -m queryproof.cli` and the `queryproof` command still work and will be removed in 1.0. The repository URL has not changed yet.

## Compare two queries

```bash
oddrow diff examples/diff/old.sql examples/diff/new.sql --schema examples/diff/schema.sql
```

Moving a filter from `ON` to `WHERE` looks harmless. OddRow finds one row that shows it is not:

```text
FAIL: The new query leaves out 1 row that the old query returns.

customers
  id  name
  --  ----
  1   'a'

Empty tables: orders

Old query returns:
  id  paid_orders
  --  -----------
  1   0

New query returns: no rows
```

It needs only your `CREATE TABLE` text. A PASS means no difference was found, not that the queries are proven equal. See [verdicts and limits](docs/DIFF.md) and the [test on outside query pairs](docs/OUTSIDE-TEST.md).

| Engine | Setup | Tested version |
|---|---|---|
| SQLite (default) | None | The version in your Python |
| [PostgreSQL](docs/POSTGRES.md), with `--engine postgres` | A disposable local server | PostgreSQL 17 only (17.11) |

Use the engine you deploy on. A PASS in SQLite says little about PostgreSQL.

The sections below describe the older `verify` tools, which compare queries on fixed or hand-written data.

## Why OddRow?

A generated SQL statement can run successfully and still answer the wrong question. A faulty `LEFT JOIN`, duplicate elimination, off-by-one date filter, or NULL-sensitive aggregate may pass one dataset and fail on another. OddRow checks candidate SQL independently of the model that generated it: execute against intentionally varied, synthetic fixtures and surface concrete evidence when the results disagree.

OddRow v0.4 supports **SQLite on built-in and custom typed synthetic data, plus an optional disposable PostgreSQL lab**. The default SQLite path uses no model API, credentials, customer data or external services; the separate PostgreSQL path uses a disposable local service.

| Verification capability | Implementation in v0.4 |
|---|---|
| Execution-based comparison | Candidate vs. trusted reference on four standard or twelve expanded fixture variants |
| Semantic bug evidence | Result columns, rows, multiplicity, optional row order/column names, first counterexample and bounded difference preview |
| Safety controls | SQLite authorizer, read-only connection, known table/column/function policy |
| Resource control | VM step, deadline, SQL size, result row and approximate output budgets |
| Reproducibility | 43 regression pairs + 72 mutation pairs (24 families), multiple baselines and committed results |
| Process containment | CLI/API worker with parent timeout; Linux resource ceilings where supported |
| Interfaces | Python library, CLI, local JSON HTTP API, interactive lab and Studio |
| Custom schema | Typed JSON catalogs, per-column policy, fresh in-memory database |
| Performance | SQLite plan steps, bounded local timing observations |
| Evaluation workflow | Batch import of supplied model SQL, coverage and exportable JSON/CSV/HTML reports |
| PostgreSQL | Optional fixture-only adapter with parser policy, reader grants and integration CI |

## v0.4 product workflow

- [Evaluation Studio](docs/studio.html): import model submissions, compare results, inspect plans and export evidence.
- [Enterprise integration guide](docs/ENTERPRISE.md): custom catalog, PostgreSQL lab, API and batch examples.
- [Pilot protocol](docs/PILOT.md): research design-partner proposal and feedback criteria.
- [Two-minute demo recording script](docs/DEMO.md).
- [Commercial landing page source](docs/pilot.html).

```bash
python -m oddrow.cli batch examples/model-submissions.json --output runs/example-001
python -m oddrow.cli plan --candidate "SELECT status, COUNT(*) FROM orders GROUP BY status" --reference "SELECT status, COUNT(id) FROM orders GROUP BY status"
```

## Quickstart

Requires Python 3.11+; the runtime has no third-party dependencies.

```bash
git clone https://github.com/vivekiitb2708/queryproof-ai.git
cd queryproof-ai
python -m oddrow.api
```

Open **http://127.0.0.1:8080** for the live web lab. The browser demo can also be served from `docs/` on GitHub Pages (Settings → Pages → Deploy from a branch → main → /docs); in static mode it displays recorded results for selected cases only, not arbitrary SQL execution.

Run the command-line verifier:

```bash
python -m oddrow.cli \
  --candidate "SELECT COUNT(amount) FROM orders" \
  --reference "SELECT COUNT(*) FROM orders"
```

Use `--profile expanded` for all 12 deterministic fixtures. For example:

```bash
python -m oddrow.cli --profile expanded \
  --candidate "SELECT SUM(amount) FROM orders WHERE lower(status)='paid'" \
  --reference "SELECT SUM(amount) FROM orders WHERE status='paid'"
```

The COUNT example agrees on the base fixture, but disagrees on an edge fixture containing NULL order amounts. The CLI emits structured JSON and exits nonzero on any verdict other than AGREEMENT.

Or integrate directly into Python:

```python
from oddrow import verify

result = verify(
    "SELECT COUNT(amount) FROM orders",
    "SELECT COUNT(*) FROM orders",
)
print(result["verdict"])  # MISMATCH
```

## Architecture

```mermaid
flowchart LR
    A[AI-generated SQL] --> C[Verifier]
    B[Trusted reference SQL] --> C
    C --> W[CLI/API isolated worker]
    W --> D[SQLite authorizer + limits]
    D --> E1[Base]
    D --> E2[Edge cases]
    D --> E3[Shifted data]
    D --> E4[Empty orders]
    D --> E5[8 seeded stress fixtures, expanded only]
    E1 --> F[Typed result comparison]
    E2 --> F
    E3 --> F
    E4 --> F
    E5 --> F
    F --> G[Verdict + per-fixture evidence]
    G --> H[Python / CLI / API / Web lab]
```

**Verification contract**

- AGREEMENT: all fixtures agree under the configured comparison policy.
- MISMATCH: at least one result differs, including duplicate multiplicity.
- UNSAFE: an authorizer policy violation was observed.
- INVALID: candidate execution or supported-result validation failed.
- LIMIT: execution or result budget was exceeded.
- REFERENCE_ERROR: the reference could not be evaluated; no comparison verdict is issued.
- WORKER_ERROR: the subprocess failed to provide a report; do not accept the query.

Column count is always checked. Column labels are ignored unless `match_columns` is enabled. Rows are compared as unordered multisets (bags) by default; choose `ordered` for order-sensitive questions. Integer and exactly equal real values compare equally; no general floating-point tolerance is applied.

## Benchmark results

Reproduced locally using the included fixtures and labels, not a third-party leaderboard.

| Expected verdict | Cases | Matched |
|---|---:|---:|
| AGREEMENT | 12 | 12 |
| MISMATCH | 19 | 19 |
| UNSAFE | 8 | 8 |
| INVALID | 4 | 4 |
| **Total** | **43** | **43** |

```bash
python -m unittest discover -s tests -v
python -m benchmarks.run --check
# Compare the four evaluation methods and verify recorded evidence:
python -m benchmarks.experiment --check
python -m benchmarks.demo --check
# Regenerate measured results and recording:
python -m benchmarks.run --write
python -m benchmarks.experiment --write
python -m benchmarks.demo --write
```

See [dataset card](benchmarks/DATASET.md), [labelled cases](benchmarks/cases.json), and [recorded results](benchmarks/results.json). These are intentionally curated, in-distribution regression cases — **not a measured claim of performance on real-world generated SQL or unseen tasks**.

## v0.2 comparative mutation experiment

A second self-authored benchmark evaluates 72 query pairs over 24 task families: 24 intended equivalent rewrites and 48 intentionally incorrect SQL mutations. All queries execute on the base fixture. The experiment measures rejection of the known non-equivalent pairs, not reported model accuracy.

| Evaluator | Incorrect SQL detected | False acceptance | Correct pairs accepted |
|---|---:|---:|---:|
| Successful execution only | 0/48 (0%) | 48 | 24/24 |
| Compare execution on one fixture | 18/48 (37.5%) | 30 | 24/24 |
| Standard profile (4 fixtures) | 32/48 (66.7%) | 16 | 24/24 |
| Expanded profile (12 fixtures) | **46/48 (95.8%)** | **2** | **24/24** |

The expanded profile detects 14 more mutants than standard, a 29.2 percentage-point increase in this experiment. Two rare-value mutants still agree on all evaluation fixtures. Both have explicit counterexamples in a separate label-audit fixture **excluded** from every evaluator; see [experiment report](docs/EXPERIMENT.md) and [per-case records](benchmarks/mutation-results.json). This is intentionally not presented as externally held-out or independent validation.

## Repository layout

```text
oddrow/                verifier, fixture factory, CLI, HTTP API
benchmarks/            synthetic labelled corpus, runner, results
tests/                 engine and HTTP regression tests
docs/                  interactive lab, API contract, research, roadmap
.github/workflows/     automated regression checks
```

## Commercial direction

Potential customers include AI evaluation teams, analytics copilots, data platform engineering teams and automated agent developers. A future commercial product could provide policy-managed verification, customer-schema adapters, CI integration and auditable evaluation reports. See the [roadmap](docs/ROADMAP.md).

## Limitations and responsible use

**Known false passes in the older commands.** `AGREEMENT` can be wrong in two ways. `oddrow diff` handles both; the older verdicts stay as they are for compatibility:

- A different `ORDER BY` passes unless you use `--ordered`.
- Two queries that return nothing on every fixture pass, although nothing was tested.

This prototype has no production database adapter, natural-language-to-SQL intent checker, cost optimizer, hosted authentication or production sandbox. Optional PostgreSQL support is limited to a disposable localhost synthetic fixture lab. The CLI/API subprocess is defense in depth only; the in-process Python library remains available for trusted local use. Fixture agreement is not mathematical proof; incorrect queries can agree by coincidence, and a flawed reference invalidates the task. SQLite safety controls are defense in depth, not a hardened multi-tenant security boundary. Run only locally on the supplied synthetic data. Do not deploy the HTTP server publicly.

## Author

Vivek Kumar Verma · IIT Bombay (BS Chemistry) · [GitHub](https://github.com/vivekiitb2708)

Research prototype. Licensed under [Apache 2.0](LICENSE).

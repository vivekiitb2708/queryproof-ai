<div align="center">

# QueryProof AI

**An independent verification engine for AI-generated SQL.**

Evidence-first evaluation · Counterexample analysis · Read-only execution · Reproducible benchmarks

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![SQLite](https://img.shields.io/badge/Engine-SQLite-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Verify](https://github.com/vivekiitb2708/queryproof-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/vivekiitb2708/queryproof-ai/actions/workflows/ci.yml)

[Quickstart](#quickstart) · [Architecture](#architecture) · [Benchmark](#benchmark-results) · [API](docs/API.md) · [Research note](docs/RESEARCH.md) · [Roadmap](docs/ROADMAP.md)

</div>

## Why QueryProof?

A generated SQL statement can run successfully and still answer the wrong question. A faulty `LEFT JOIN`, duplicate elimination, off-by-one date filter, or NULL-sensitive aggregate may pass one dataset and fail on another. QueryProof checks candidate SQL independently of the model that generated it: execute against intentionally varied, synthetic fixtures and surface concrete evidence when the results disagree.

The first release supports **SQLite on built-in synthetic data**. It uses no model API, credentials, customer data, or external services.

| Verification capability | Implementation in v0.1 |
|---|---|
| Execution-based comparison | Candidate vs. trusted reference on four fresh fixture variants |
| Semantic bug evidence | Result columns, rows, multiplicity and optional row order/column names |
| Safety controls | SQLite authorizer, read-only connection, known table/column/function policy |
| Resource control | VM step, deadline, SQL size, result row and approximate output budgets |
| Reproducibility | 43 labelled synthetic cases, benchmark runner, committed actual summary |
| Interfaces | Python library, CLI, local JSON HTTP API, interactive web lab |

## Quickstart

Requires Python 3.11+; the runtime has no third-party dependencies.

```bash
git clone https://github.com/vivekiitb2708/queryproof-ai.git
cd queryproof-ai
python -m queryproof.api
```

Open **http://127.0.0.1:8080** for the live web lab. The browser demo can also be served from `docs/` on GitHub Pages (Settings → Pages → Deploy from a branch → main → /docs); in static mode it displays recorded results for selected cases only, not arbitrary SQL execution.

Run the command-line verifier:

```bash
python -m queryproof.cli \
  --candidate "SELECT COUNT(amount) FROM orders" \
  --reference "SELECT COUNT(*) FROM orders"
```

The candidate agrees on the base fixture, but disagrees on an edge fixture containing NULL order amounts. The CLI emits structured JSON and exits nonzero on any verdict other than AGREEMENT.

Or integrate directly into Python:

```python
from queryproof import verify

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
    C --> D[SQLite authorizer + limits]
    D --> E1[Base]
    D --> E2[Edge cases]
    D --> E3[Shifted data]
    D --> E4[Empty orders]
    E1 --> F[Typed result comparison]
    E2 --> F
    E3 --> F
    E4 --> F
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
# Regenerate the result summary and recorded demo evidence:
python -m benchmarks.run --write
```

See [dataset card](benchmarks/DATASET.md), [labelled cases](benchmarks/cases.json), and [recorded results](benchmarks/results.json). These are intentionally curated, in-distribution regression cases — **not a measured claim of performance on real-world generated SQL or unseen tasks**.

## Repository layout

```text
queryproof/            verifier, fixture factory, CLI, HTTP API
benchmarks/            synthetic labelled corpus, runner, results
tests/                 engine and HTTP regression tests
docs/                  interactive lab, API contract, research, roadmap
.github/workflows/     automated regression checks
```

## Commercial direction

Potential customers include AI evaluation teams, analytics copilots, data platform engineering teams and automated agent developers. A future commercial product could provide policy-managed verification, customer-schema adapters, CI integration and auditable evaluation reports. See the [roadmap](docs/ROADMAP.md).

## Limitations and responsible use

This prototype has no external database adapter, SQL dialect migration, natural-language-to-SQL intent checker, cost optimizer, authentication or production sandbox. Fixture agreement is not mathematical proof; incorrect queries can agree by coincidence, and a flawed reference invalidates the task. SQLite safety controls are defense in depth, not a hardened multi-tenant security boundary. Run only locally on the supplied synthetic data. Do not deploy the HTTP server publicly.

## Author

Vivek Kumar Verma · IIT Bombay (BS Chemistry) · [GitHub](https://github.com/vivekiitb2708)

Research prototype, v0.1.0. License selection pending.

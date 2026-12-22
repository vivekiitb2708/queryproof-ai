# Execution-based verification of AI-generated SQL
## Technical note — QueryProof v0.1

### Hypothesis
Checking only syntactic validity or successful execution misses error classes common to SQL, especially NULL semantics, join cardinality, filtering boundaries, duplicate handling and ordered top-k queries.

### Method
We construct a controlled relational schema and four small counterexample-oriented fixture variants. Candidate and reference execute separately with the SQLite authorizer and bounded execution. Candidate and reference result widths are checked; optional column-name matching supports output contracts. Typed multisets preserve duplicate counts; ordered comparison is opt-in.

### Result
The included authored corpus contains 43 cases. Local execution reproduced all 43 authored verdicts: 12 agreement, 19 mismatch, 8 unsafe and 4 invalid. This demonstrates implemented behaviors on curated cases only. The API and engine suite additionally tests resource limits, reference failures and HTTP input validation.

### Counterexample
Reference: `SELECT COUNT(*) FROM orders`. Candidate: `SELECT COUNT(amount) FROM orders`. The ordinary base fixture contains no null amounts; both queries return 5. An edge fixture contains one null amount, resulting in reference 6 and candidate 5. A verification decision based only on successful execution or the ordinary fixture would miss this bug.

### Threats to validity
References are presumed correct but may encode the wrong business question. Synthetic fixture coverage is incomplete, both author and evaluation share the same design, and SQLite semantics may differ from PostgreSQL or other engines. Row equality does not prove relational equivalence. The benchmark is not evidence of production security, real-user accuracy, latency or reliability across unseen SQL.

### Next experiments
1. Create held-out task families and independently review reference SQL.
2. Compare against single-fixture execution, syntax-only validation, and multi-fixture execution.
3. Report per-family false-positive and false-negative rates plus uncertainty, with held-out results.
4. Study mutation generation and automatically constructed counterexample fixtures.
5. Measure performance under a defined workload and isolated process controls.

## v0.2 update

The mutation experiment adds a separate 72-case synthetic corpus and directly contrasts execution-only, single-fixture, standard and expanded verification. The expanded profile detects 46 of 48 known mutants; standard detects 32. The two undetected mutants are retained and have observed counterexamples outside the evaluation profiles. See [EXPERIMENT.md](EXPERIMENT.md) for the full reproducibility protocol and limitations.

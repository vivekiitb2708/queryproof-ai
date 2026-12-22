# QueryProof v0.2 — mutation detection experiment

## Research question

Does comparing candidate SQL with a trusted reference over deliberately diverse database instances detect more semantic defects than executing successfully or comparing one instance?

## Design and reproducibility

- **24 task families** covering NULL semantics, filtering, dates, joins, aggregation, duplicate handling, ordering, case/whitespace, and dirty data.
- **72 query pairs**: one intended meaning-preserving rewrite and two intentional non-equivalent mutations per family (24 positive controls, 48 mutants).
- All pairs are self-authored, deterministic and use only the synthetic customer/order/refund schema.
- Label domain: ISO dates represented as YYYY-MM-DD, bounded integer amounts (including negative adjustments and NULL), exact text comparisons, valid foreign keys or NULL order customer IDs, and deterministic ordered top-k. Equivalent labels express intended relational equivalence for this domain; they are not formal proofs.
- Incorrect labels have an observed counterexample in at least one expanded evaluation fixture or a separate label-audit witness. The witness contains rare sentinel values and **is excluded from all four evaluation methods**. It audits labels, not performance.
- Eight deterministic stress fixtures use seeds 11, 23, 47, 71, 101, 149, 211, and 307. They are fixed stress tests, not independent random samples from a production distribution.
- No LLM API, private data or external database was used.

Run from checkout:

```bash
python -m benchmarks.experiment --check
python -m benchmarks.experiment --write
```

Source cases: [mutation-cases.json](../benchmarks/mutation-cases.json). Per-case results, predictions and first counterexamples: [mutation-results.json](../benchmarks/mutation-results.json). Labels: [mutations.py](../benchmarks/mutations.py).

## Baselines

1. **Execution only:** accepts a candidate if it runs successfully on base. This intentionally weak baseline is a proxy for an execution-validity check, not a comparison to a competing commercial tool.
2. **Single fixture:** compares typed rows, multiplicity, and contract flags on base.
3. **Standard:** checks base, edges, shifted, empty.
4. **Expanded:** standard plus eight fixed stress instances.

Non-equivalent SQL is the positive class for defect detection. A false acceptance means a known incorrect query received AGREEMENT; a false rejection means an intended equivalent query received MISMATCH.

| Method | True rejection | False acceptance | False rejection | True acceptance | Mutation detection | Correct / all |
|---|---:|---:|---:|---:|---:|---:|
| Execution only | 0 | 48 | 0 | 24 | 0.0% | 24/72 |
| Single | 18 | 30 | 0 | 24 | 37.5% | 42/72 |
| Standard | 32 | 16 | 0 | 24 | 66.7% | 56/72 |
| Expanded | 46 | 2 | 0 | 24 | 95.8% | 70/72 |

The expanded profile finds 14 more of the 48 mutants than the standard profile (46−32), or +29.2 percentage points. It leaves 2/48 (4.2%) incorrectly accepted. No confidence interval is reported because these related, deliberately authored examples are not an independent representative random sample.

## Inspect concrete evidence

Case QPM-02-2 applies lower(status) instead of exact comparison with 'paid'. The standard fixtures contain only lowercase statuses, so the candidate agrees. Expanded fixtures include uppercase PAID and can expose the incorrect business rule. The report identifies the first divergent fixture and extra/missing output rows.

Two deliberately difficult cases are QPM-23-2 (excludes amount 314159) and QPM-24-2 (excludes region South). Both agree on all twelve evaluation fixtures. The reserved label-audit witness contains these values and shows why the candidates are not equivalent. Their misses demonstrate a real limit of finite testing, not an error to remove from the published corpus.

## Limitations

This experiment is an internal, synthetic, authored comparison. Fixtures and mutations were designed by the same project, including dirty-data stress patterns, so there is potential development-set bias. The control rewrites were not independently reviewed, the suite is not hidden or external, and results are not estimates of performance on customer SQL or LLM outputs. QueryProof does not currently verify natural-language intent, and SQLite controls plus subprocess limits do not constitute a secure multi-tenant sandbox. The next research phase should pre-register a distinct held-out corpus, obtain independent annotation, and test against PostgreSQL semantics.

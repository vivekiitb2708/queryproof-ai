# Test on query pairs written by others

Run in real PostgreSQL 17.11, OddRow agreed with the label on 468 of the 532 pairs it could decide. In SQLite it agreed on 199 of 285. It could not decide 103 of the 635 pairs in PostgreSQL, and 350 in SQLite.

**This is not an unseen test.** OddRow was improved after reading these pairs, so the numbers show progress, not how it does on new queries.

The pairs are the pinned test pairs of [sqleq](https://github.com/datadog-labs/sqleq) (Apache 2.0) at the commit named in `benchmarks/outside.py`, limited to pairs of `SELECT` queries. Their labels describe PostgreSQL. They were collected because they are hard cases, so these rates do not describe everyday queries.

| Engine | Label | PASS | FAIL | INCONCLUSIVE | ERROR | Total |
|---|---|---:|---:|---:|---:|---:|
| PostgreSQL 17.11 | Equivalent | 174 | 2 | 15 | 12 | 203 |
| PostgreSQL 17.11 | Not equivalent | 62 | 294 | 30 | 46 | 432 |
| SQLite | Equivalent | 91 | 10 | 35 | 67 | 203 |
| SQLite | Not equivalent | 76 | 108 | 64 | 184 | 432 |

## Compared with the first run

| PostgreSQL | First run | Now |
|---|---:|---:|
| Differences found in non-equivalent pairs | 235 | 294 |
| False passes among decided non-equivalent pairs | 28 of 263 | 62 of 356 |
| Not decided | 247 | 103 |

The first run could not decide 247 pairs, mostly because of `$1` parameters and unsupported types. Many of the pairs it can decide now are hard, so the share of false passes went up.

## PostgreSQL

- **False passes: 62.** Many depend on values OddRow does not try: `NaN`, infinity, negative zero, floating-point sums that round differently, very long decimals, and language collations.
- **Disagreements on equivalent pairs: 2.** Both are real differences in PostgreSQL 17: sqleq's notes record a PostgreSQL 17 bug with `CUBE` and `ROLLUP` that version 18 does not have.
- **Not decided: 103.** The largest causes are `CREATE SCHEMA`, queries that depend on the current time, and queries that PostgreSQL 17 itself rejects.
- **Speed:** the slowest pair took 0.9 seconds on a two-core Linux machine.

## SQLite

- **False passes against PostgreSQL: 76 of 184.** A search 15 times longer found no SQLite difference in any of them, which suggests that the two databases behave differently there.
- **False alarms against PostgreSQL: 10 of 101.** The two databases also differ in these.

No other tool was run for this test, so it supports no comparison with sqleq, SQLWitness or SpotIt+.

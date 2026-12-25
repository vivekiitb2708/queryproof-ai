# Test on query pairs written by others

Run in real PostgreSQL 17.11, OddRow agreed with the label on 357 of the 388 pairs it could decide. In SQLite it agreed on 164 of 243. It could not decide 247 of the 635 pairs in PostgreSQL, and 392 in SQLite.

The pairs are the pinned test pairs of [sqleq](https://github.com/datadog-labs/sqleq) (Apache 2.0) at the commit named in `benchmarks/outside.py`, limited to pairs of `SELECT` queries. Their labels describe PostgreSQL. They were collected because they are hard cases, so these rates do not describe everyday queries.

| Engine | Label | PASS | FAIL | INCONCLUSIVE | ERROR | Total |
|---|---|---:|---:|---:|---:|---:|
| PostgreSQL 17.11 | Equivalent | 122 | 3 | 48 | 30 | 203 |
| PostgreSQL 17.11 | Not equivalent | 28 | 235 | 73 | 96 | 432 |
| SQLite | Equivalent | 69 | 10 | 24 | 100 | 203 |
| SQLite | Not equivalent | 69 | 95 | 48 | 220 | 432 |

## PostgreSQL

- **False passes: 28 of 263** decided non-equivalent pairs. Many depend on values OddRow does not try: `NaN`, infinity, negative zero, floating-point sums that round differently, and language collations.
- **Disagreements on equivalent pairs: 3 of 125.** Two are real differences in PostgreSQL 17: sqleq's notes record a PostgreSQL 17 bug with `CUBE` and `ROLLUP` that version 18 does not have. The third compares the intervals `1 day` and `24 hours`, which are equal but print differently.
- **Not decided: 247.** The largest causes are `$1` parameters (84) and unsupported types or schemas (108).
- **Speed:** the slowest pair took 1.8 seconds on a two-core Linux machine.

This is the first complete run. Two earlier attempts stopped early on crashes, which were fixed: a table rule that calls a forbidden function, and a clean-up step blocked by autovacuum. Neither fix changes how answers are compared.

## SQLite

- **False passes against PostgreSQL: 69 of 164.** A search 15 times longer found no SQLite difference in any of them, which suggests that the two databases behave differently there.
- **False alarms against PostgreSQL: 10 of 79.**
- The SQLite search was adjusted after reading these pairs. Its first run had 76 false passes and 11 false alarms.

Neither run is an unseen test any more, because the results have been read. New claims need new pairs.

No other tool was run for this test, so it supports no comparison with sqleq, SQLWitness or SpotIt+.

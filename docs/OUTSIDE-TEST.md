# Test on query pairs written by others

OddRow agreed with the PostgreSQL label on 164 of the 243 pairs it could decide. It could not decide the other 392 of 635. Most disagreements come from running SQLite where the label describes PostgreSQL.

The pairs are the pinned test pairs of [sqleq](https://github.com/datadog-labs/sqleq) (Apache 2.0) at the commit named in `benchmarks/outside.py`, limited to pairs of `SELECT` queries. They were collected because they are hard cases for PostgreSQL tools, so these rates do not describe everyday queries.

| PostgreSQL label | PASS | FAIL | INCONCLUSIVE | ERROR | Total |
|---|---:|---:|---:|---:|---:|
| Equivalent | 69 | 10 | 24 | 100 | 203 |
| Not equivalent | 69 | 95 | 48 | 220 | 432 |

- **False passes against PostgreSQL: 69 of 164** decided non-equivalent pairs. A search 15 times longer found no difference in SQLite for any of them. This suggests, but does not prove, that the two queries agree in SQLite and differ only in PostgreSQL. Decimal scale, text padding and name rules are common causes.
- **False alarms against PostgreSQL: 10 of 79** decided equivalent pairs. Causes include NULL sort position and `CHAR` padding.
- **Not decided: 392.** The largest causes are PostgreSQL syntax, `$1` parameters, and types or functions SQLite lacks.
- **Speed:** the slowest pair took 0.16 seconds on a two-core Linux machine. Peak memory for the whole run, including the longer search, was about 23 MB.

## This is no longer an unseen test

The engine was written before these pairs were read. On that first run it had 76 false passes and 11 false alarms on the same 635 pairs. Reading the results led to four general fixes: partly NULL composite keys, `SERIAL` columns, range and `CITEXT` types, and shared values between columns. The table above is after those fixes, so new claims need new pairs.

## What it means

Do not rely on a PASS for PostgreSQL yet. Running the queries in a real PostgreSQL engine matters more than improving the SQLite search.

No other tool was run for this test, so it supports no comparison with sqleq, SQLWitness or SpotIt+.

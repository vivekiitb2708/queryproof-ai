# `oddrow diff`

Searches for a small set of rows on which two `SELECT` queries give different answers.

```bash
oddrow diff old.sql new.sql --schema schema.sql
```

`schema.sql` holds ordinary `CREATE TABLE` statements, and `CREATE INDEX` if you have them. No rows, credentials or network access are needed. From Python, use `oddrow.diff(old, new, schema)`.

## Verdicts

| Verdict | Exit code | Meaning |
|---|---:|---|
| PASS | 0 | Every generated database gave the same answer, and the answer changed between databases |
| FAIL | 1 | The answers differ on the rows shown, checked again on fresh databases |
| INCONCLUSIVE | 2 | The comparison could not be made fairly |
| ERROR | 3 | A query or the schema does not run, a query is not allowed, or the checker failed |

**PASS is not proof.** It says that this search found nothing. A rarer difference may exist.

The `reason` field explains INCONCLUSIVE:

| Reason | Cause |
|---|---|
| `not_tested` | The answer never changed, so nothing was tested. Example: a filter that can never match. |
| `unsupported` | A function or feature is not covered, or the answer depends on the current time |
| `unstable` | The answers differed only where SQL leaves row order open, such as ties or `LIMIT` without a complete `ORDER BY` |
| `rounding` | The answers differed only by tiny decimal rounding. Use `--tolerance` to accept it. |
| `limit` | Time or size ran out |
| `old_query_failed_on_data` | PostgreSQL only: the old query stopped with an error on every database |

## How it works

```mermaid
flowchart LR
    Q[Two queries] --> C[Collect literals and near values]
    S[CREATE TABLE text] --> G
    C --> G[Generate small valid databases]
    G --> R[Run both queries]
    R -->|same| G
    R -->|different| O{Same with the rows in other orders?}
    O -->|no| U[Skip: order is open]
    O -->|yes| K[Remove rows, simplify values]
    K --> F[Replay and report FAIL]
```

- Row order is compared when the old query has a top-level `ORDER BY`. Use `--ordered` or `--unordered` to override.
- SQLite enforces your keys, `NOT NULL`, `UNIQUE` and `CHECK` rules, so a counterexample always fits your schema.
- Queries can use `$1`, `$2` and so on. OddRow chooses the values, mostly from the generated rows, and shows them in the report. Other styles, such as `?` and `:name`, are not supported yet.
- A `TEXT` column compared with a date literal is assumed to hold dates. The report says so.
- The same seed gives the same result. Try another `--seed` to search different data.

## Limits

- **SQLite by default.** For PostgreSQL 17, use `--engine postgres`; see [POSTGRES.md](POSTGRES.md). Databases differ in decimal scale, integer division, `CHAR` padding, `LIKE` case, the position of NULL when sorting, and text ordering. A PASS here can be wrong there, and a FAIL can be specific to SQLite.
- Not covered in SQLite: recursive queries, `group_concat`, circular foreign keys, generated columns, and binary, JSON, array, interval and range types.
- A difference that needs many rows, or an exact sum across rows, can be missed.
- Column names are reported when they differ but do not cause FAIL.

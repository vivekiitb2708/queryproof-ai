# Changelog

## Unreleased
- Tables can have up to 1,000 columns. The limit was 100.
- PostgreSQL: `uuid`, `interval`, `json`, `jsonb`, `bytea`, `bit`, `time`, `inet`, `oid`, `point`, `box`, ranges and arrays are supported. Unsupported types matter only in tables that a query uses.
- PostgreSQL: intervals and JSON compare by value. `1 day` and `24 hours` were reported as different before.
- Queries can use `$1`, `$2` and so on, in both engines. OddRow chooses the values, uses the same ones in both queries, and shows them with every difference. PostgreSQL support now needs `psycopg` 3.2.
- `oddrow diff` reaches far more differences. Values in the queries are now tied to the columns they are compared with, so one row can meet several exact conditions at once. Larger groups are tried when nothing else changes the answer. The same seed gives different data than before.
- Schemas can contain `CREATE INDEX` and `CREATE UNIQUE INDEX`.
- A foreign key to a column that is not unique no longer stops the SQLite engine. The report says that SQLite cannot check it.
- SQLite now uses the same thorough row-order check as PostgreSQL, so ties are not reported as differences.
- PostgreSQL: a query that fails only on empty tables, such as `x / COUNT(*)`, is now compared. Runs are about four times faster.
- Added `oddrow diff --engine postgres`: runs both queries unchanged in a disposable local PostgreSQL 17 server. Any difference is repeated in a second new database. See `docs/POSTGRES.md`. SQLite stays the default, and its results are unchanged.
- Added `oddrow diff` and `oddrow.diff()`: compare two queries using only `CREATE TABLE` text. It generates and shrinks its own data and answers PASS, FAIL, INCONCLUSIVE or ERROR. See `docs/DIFF.md`.
- `oddrow diff` does not pass a different `ORDER BY`, or two queries whose answer never changes. The older commands keep their v0.4 verdicts.
- Renamed QueryProof AI to OddRow. The package, command and import name are now `oddrow`. The `queryproof` command and imports still work; importing the old package shows a warning. The old names will be removed in 1.0.
- Licensed under Apache 2.0.
- The version number is defined once, in `oddrow/__init__.py`.
- Command-line output is always UTF-8, so non-English text no longer depends on the Windows code page.
- CI runs on Linux, macOS and Windows, and tests the built package.
- Verdicts, fixtures, case IDs, API routes and published v0.4 benchmark results are unchanged.

## 0.4.0 (combined 0.3/0.4)
- Typed custom SQLite fixture catalogs, restricted columns and bounded input.
- SQLite plan inspection and local timing observations.
- Optional PostgreSQL fixture-only lab adapter and separate CI service.
- Batch evaluation of externally supplied SQL, with coverage and JSON/CSV/HTML reports.
- Studio, recorded controls, commercial pilot landing page and pilot protocol.
- Two-minute recording script (video still pending).

## 0.2.0
- Expanded fixture profile: 12 deterministic variants including 8 seeded stress fixtures.
- First divergence and structured per-fixture differences.
- CLI/API verification worker with enforced parent timeout and Linux resource ceilings.
- 72-pair mutation benchmark, four baseline methods, committed per-case predictions.
- Recorded profile-switching demo and comparative experiment visualization.
- Regression, mutation, demo and API checks integrated into CI.

## 0.1.0
- Initial SQLite verifier, four fixtures, 43-case regression benchmark, API, CLI and interactive lab.

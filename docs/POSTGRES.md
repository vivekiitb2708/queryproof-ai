# Comparing queries in PostgreSQL

```bash
oddrow diff old.sql new.sql --schema schema.sql --engine postgres
```

Both queries run unchanged in a real PostgreSQL server. Nothing is translated to SQLite.

**Supported version: PostgreSQL 17 only.** Tested on 17.11. Other versions are refused, and every report names the exact version used.

## Set up a disposable server

Use a throwaway server that holds nothing else.

```bash
docker run --rm -d --name oddrow-pg -p 127.0.0.1:55417:5432 -e POSTGRES_PASSWORD=local-only postgres:17
docker exec oddrow-pg psql -U postgres \
  -c "CREATE ROLE oddrow LOGIN CREATEDB PASSWORD 'oddrow'" \
  -c "CREATE DATABASE oddrow_lab OWNER oddrow"

pip install '.[postgres]'
export ODDROW_PG_DSN='host=127.0.0.1 port=55417 dbname=oddrow_lab user=oddrow password=oddrow'
```

Wait a few seconds after the first command for the server to start.

## Safety rules

OddRow refuses to run unless all of these are true:

- The server is on this machine and the database is called `oddrow_lab`.
- The role is not a superuser and cannot read or write server files.
- The role can create databases.

Each run creates its own temporary database, checks any difference in a second new one, and drops both. It never reads or changes another database. Queries run read-only, with a 2 second limit per statement and at most 1,000 rows or 1 MB. If a run is killed, a later run removes its databases after an hour.

**These rules reduce accidents. They do not make it safe to point OddRow at a server you care about.** A tunnel to a remote server can look local.

## Schema support

PostgreSQL reads your `CREATE TABLE` text, and OddRow reads the tables back from its catalog.

- **Constraints:** primary keys, foreign keys, `NOT NULL`, `UNIQUE` and `CHECK`, including keys of several columns, and indexes.
- **Types:** `smallint`, `integer`, `bigint`, `numeric`, `real`, `double precision`, `text`, `varchar`, `char`, `boolean`, `date`, `timestamp`, `timestamptz`, `time`, `interval`, `uuid`, `json`, `jsonb`, `bytea`, `bit`, `inet`, `oid`, `point`, `box`, ranges, and arrays of these.
- **JSON:** OddRow reads the keys your queries use, such as `data->>'status'`, and builds documents that contain them.
- **Rejected with a clear message:** other types in a table that a query uses, generated columns, deferrable and exclusion constraints, partitioned and inherited tables, and any statement other than `CREATE TABLE` and `CREATE INDEX`.

## What to know about results

- **Errors on some rows count.** If the new query stops on data that the old one handles, such as division by zero, the verdict is FAIL. Data on which the old query stops is skipped and counted.
- **Time zone** is UTC unless you set `--time-zone`. Results of `timestamptz` conversions can depend on it.
- **Text order** uses the `C.UTF-8` collation. A server with a language collation can sort differently.
- **Numbers, intervals and JSON** compare by value, so `1.0` equals `1.00`, `1 day` equals `24 hours`, and the order of JSON keys is ignored. Their text forms differ, and that is reported when a query returns text.
- **Not tried:** `NaN`, infinity and negative zero, and rounding that depends on the order of a floating-point sum.
- **Parameters:** `$1`, `$2` and so on get the types PostgreSQL infers. The same value goes to both queries, and NULL is tried too.
- **Not supported:** random values, and queries that depend on the current time.

With `--json`, a FAIL includes `setup_sql`: a script that rebuilds the example in an empty database so you can check it yourself.

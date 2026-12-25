"""Bounded, typed JSON fixture catalogs; no user-provided DDL or database files."""
from functools import partial
import math
import re
import sqlite3
from .engine import compare_fixtures, _run

IDENT = re.compile(r"[a-z][a-z0-9_]{0,47}\Z")
TYPES = {"integer": "INTEGER", "real": "REAL", "text": "TEXT"}

def ident(value):
    if not isinstance(value, str) or not IDENT.fullmatch(value) or value.startswith("sqlite_"):
        raise ValueError("Use lowercase identifiers beginning with a letter (max 48 chars)")
    return '"' + value + '"'

def validate(catalog):
    if not isinstance(catalog, dict) or set(catalog) != {"tables", "fixtures"}:
        raise ValueError("Catalog requires exactly tables and fixtures")
    tables, fixtures = catalog["tables"], catalog["fixtures"]
    if not isinstance(tables, dict) or not 1 <= len(tables) <= 8:
        raise ValueError("Catalog requires 1–8 tables")
    if not isinstance(fixtures, dict) or not 1 <= len(fixtures) <= 12:
        raise ValueError("Catalog requires 1–12 fixtures")
    columns = {}
    policy = {}
    for table, schema in tables.items():
        ident(table)
        if not isinstance(schema, list) or not 1 <= len(schema) <= 12:
            raise ValueError("Each table requires 1–12 columns")
        names = set()
        policy[table] = set()
        for col in schema:
            if not isinstance(col, dict) or not {"name","type"} <= set(col) <= {"name","type","restricted","nullable"}:
                raise ValueError("Each column requires name/type; optional restricted/nullable")
            name = col["name"]
            ident(name)
            if name in names or col["type"] not in TYPES:
                raise ValueError("Duplicate column or unsupported type")
            if any(key in col and type(col[key]) is not bool for key in ("nullable","restricted")):
                raise ValueError("Column options must be boolean")
            names.add(name)
            if not col.get("restricted",False):
                policy[table].add(name)
        columns[table] = schema
    for name, fixture in fixtures.items():
        ident(name)
        if not isinstance(fixture,dict) or set(fixture)!=set(tables):
            raise ValueError("Each fixture must provide every declared table")
        for table, rows in fixture.items():
            if not isinstance(rows,list) or len(rows)>200:
                raise ValueError("At most 200 rows per table per fixture")
            for row in rows:
                if not isinstance(row,list) or len(row)!=len(columns[table]):
                    raise ValueError("Row width differs from schema")
                for val,col in zip(row,columns[table]):
                    if val is None:
                        if not col.get("nullable",True):
                            raise ValueError("NULL in nonnullable column")
                    elif col["type"]=="integer":
                        if type(val) is not int or not -(2**63)<=val<2**63:
                            raise ValueError("Integer value out of range or invalid type")
                    elif col["type"]=="real":
                        if type(val) not in (int,float) or not math.isfinite(val) or abs(val)>1e100:
                            raise ValueError("Invalid finite real value")
                    elif not isinstance(val,str) or len(val)>2000:
                        raise ValueError("Invalid or oversized text")
    return policy

def runner_for(catalog):
    policy = validate(catalog)
    def factory(name):
        db = sqlite3.connect(":memory:")
        try:
            for table, schema in catalog["tables"].items():
                fields = ", ".join(ident(c["name"])+" "+TYPES[c["type"]]+
                       ("" if c.get("nullable",True) else " NOT NULL") for c in schema)
                db.execute(f"CREATE TABLE {ident(table)} ({fields})")
                slots = ",".join("?" for _ in schema)
                db.executemany(f"INSERT INTO {ident(table)} VALUES ({slots})",
                               catalog["fixtures"][name][table])
            db.commit()
            return db
        except Exception:
            db.close()
            raise
    return partial(_run, factory=factory, table_policy=policy)

def verify_custom(candidate, reference, *, catalog, ordered=False, match_columns=False):
    runner = runner_for(catalog)
    report = compare_fixtures(candidate, reference, fixtures=tuple(catalog["fixtures"]),
                              runner=runner, ordered=ordered,match_columns=match_columns)
    return {**report,"profile":"custom","engine":"sqlite"}

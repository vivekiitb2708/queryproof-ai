"""Opt-in PostgreSQL synthetic lab. Requires psycopg and pglast extras."""
from decimal import Decimal
import json
import math
import os
from .engine import QueryResult, compare_fixtures, MAX_SQL, MAX_ROWS
from .fixtures import FIXTURES, PROFILES, TABLES, SCHEMA, generate_fixture

PG_FUNCTIONS={"count","sum","avg","min","max","coalesce","nullif","abs","round",
    "lower","upper","length","substr","substring","trim","ltrim","rtrim","replace",
    "row_number","rank","dense_rank","lag","lead"}
DENY_NODES={"IntoClause","LockingClause","RangeFunction","RangeTableSample",
    "SQLValueFunction","TypeCast","CollateClause","ParamRef","RangeTableFunc",
    "TableFunc","XmlExpr","JsonFuncExpr","JsonTable","JsonExpr","GroupingFunc"}

class PolicyError(ValueError):
    pass

def _deps():
    try:
        import psycopg
        from psycopg import sql
        from pglast.parser import parse_sql_json
    except ImportError as exc:
        raise RuntimeError("Install optional dependencies: pip install '.[postgres]'") from exc
    return psycopg,sql,parse_sql_json

def check_query(query):
    if not isinstance(query,str) or not query.strip() or len(query)>MAX_SQL:
        raise ValueError("Invalid SQL size")
    _,_,parse=_deps()
    tree=json.loads(parse(query))
    statements=tree.get("stmts",[])
    if len(statements)!=1 or set(statements[0].get("stmt",{}))!={"SelectStmt"}:
        raise PolicyError("Only one SELECT statement is supported")
    ctes=set()
    def visit(obj,collect=False):
        if isinstance(obj,list):
            for child in obj: visit(child,collect)
        elif isinstance(obj,dict):
            for tag,value in obj.items():
                if collect:
                    if tag=="CommonTableExpr" and isinstance(value,dict):
                        ctes.add(value.get("ctename"))
                else:
                    if tag in DENY_NODES or (tag.endswith("Stmt") and tag!="SelectStmt"):
                        raise PolicyError("Unsupported or disallowed SQL construct: "+tag)
                    # libpg_query serializes some embedded AST fields without a node wrapper.
                    if tag in ("intoClause","lockingClause") and value:
                        raise PolicyError("SELECT INTO and row locking are disallowed")
                    if tag=="SelectStmt" and (value.get("intoClause") or value.get("lockingClause")):
                        raise PolicyError("SELECT INTO and row locking are disallowed")
                    if tag in ("WithClause","withClause") and isinstance(value,dict) and value.get("recursive"):
                        raise PolicyError("Recursive CTE is unsupported")
                    if tag=="RangeVar" and (value.get("schemaname") or value.get("catalogname") or value.get("relname") not in set(TABLES)|ctes):
                        raise PolicyError("Relation outside fixture allowlist")
                    if tag=="FuncCall":
                        names=[n.get("String",{}).get("sval") for n in value.get("funcname",[])]
                        if len(names)!=1 or names[0] not in PG_FUNCTIONS:
                            raise PolicyError("Function outside deterministic allowlist")
                    if tag=="A_Expr":
                        names=value.get("name",[])
                        if len(names)>1: raise PolicyError("Qualified operator unsupported")
                    if tag=="ColumnRef":
                        names=[n.get("String",{}).get("sval") for n in value.get("fields",[])]
                        if "email" in names: raise PolicyError("Restricted column")
                visit(value,collect)
    visit(tree,True); visit(tree)

def _schema(fixture):
    return "qp_"+fixture.replace("-","_")

def _connection(dsn, *, admin=False):
    pg,_,_=_deps()
    info=pg.conninfo.conninfo_to_dict(dsn)
    if info.get("dbname")!="queryproof_lab" or info.get("host") not in ("127.0.0.1","localhost"):
        raise ValueError("Only a localhost database named queryproof_lab is supported")
    if not admin and info.get("user")!="qp_reader":
        raise ValueError("Only qp_reader is allowed for verification")
    # Explicitly exclude options that alter startup settings or redirect a connection.
    if set(info)-{"dbname","host","port","user","password","sslmode","connect_timeout"}:
        raise ValueError("Unsupported DSN option")
    return pg.connect(dsn,connect_timeout=3)

def setup_lab(admin_dsn, password):
    """Create fixtures and a dedicated reader in a fresh disposable lab. Never drops data."""
    pg,sql,_=_deps()
    if not isinstance(password,str) or not password:
        raise ValueError("Reader password required")
    with _connection(admin_dsn,admin=True) as conn:
        with conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE ROLE qp_reader LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT").format(sql.Literal(password)))
            for fixture in PROFILES["expanded"]:
                name=_schema(fixture)
                cur.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
                cur.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(name)))
                for ddl in SCHEMA.split(";"):
                    if ddl.strip(): cur.execute(ddl)
                data=FIXTURES[fixture] if fixture in FIXTURES else generate_fixture(int(fixture[5:]))
                for table, rows in zip(("customers","orders","refunds"),data):
                    if rows:
                        slots=sql.SQL(",").join(sql.Placeholder() for _ in rows[0])
                        cur.executemany(sql.SQL("INSERT INTO {} VALUES ({})").format(sql.Identifier(table),slots),rows)
                cur.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO qp_reader").format(sql.Identifier(name)))
                for table,columns in TABLES.items():
                    cur.execute(sql.SQL("GRANT SELECT ({}) ON {}.{} TO qp_reader").format(
                        sql.SQL(",").join(sql.Identifier(c) for c in sorted(columns)),
                        sql.Identifier(name),sql.Identifier(table)))
    return {"fixtures":len(PROFILES["expanded"]),"reader":"qp_reader","database":"queryproof_lab"}

def _value(value):
    if isinstance(value,Decimal):
        if not value.is_finite() or abs(value.adjusted())>100:
            raise ValueError("Unsupported numeric value")
        if value==value.to_integral_value(): return int(value)
        return {"$decimal":format(value,"f").rstrip("0").rstrip(".")}
    if value is None or type(value) in (str,int,bool): return value
    if type(value) is float and math.isfinite(value): return value
    raise ValueError("Unsupported PostgreSQL output type")

def run_pg(query,fixture,dsn,*,explain=False):
    try:
        check_query(query)
    except PolicyError as exc:
        return QueryResult("UNSAFE",[],[],str(exc))
    except RuntimeError:
        raise
    except Exception:
        return QueryResult("INVALID",[],[],"PostgreSQL parser rejected the query")
    pg,sql,_=_deps()
    try:
        with _connection(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute("SET LOCAL statement_timeout = '1500ms'")
                cur.execute("SET LOCAL lock_timeout = '500ms'")
                cur.execute("SET LOCAL idle_in_transaction_session_timeout = '5000ms'")
                cur.execute(sql.SQL("SET LOCAL search_path TO pg_catalog, {}").format(sql.Identifier(_schema(fixture))))
                if explain:
                    cur.execute("EXPLAIN (FORMAT TEXT) "+query)
                    return QueryResult("OK",["plan"],[list(row) for row in cur.fetchall()])
            with conn.cursor(name="qp_result") as cur:
                cur.execute(query)
                rows=cur.fetchmany(MAX_ROWS+1)
                if len(rows)>MAX_ROWS:
                    return QueryResult("LIMIT",[],[],"Row limit exceeded")
                converted=[[_value(v) for v in row] for row in rows]
                if len(json.dumps(converted))>1_000_000:
                    return QueryResult("LIMIT",[],[],"Output budget exceeded")
                return QueryResult("OK",[c.name for c in cur.description],converted)
    except pg.Error as exc:
        code=exc.sqlstate
        status="UNSAFE" if code in ("42501","25006") else "LIMIT" if code in ("57014","55P03") else "INVALID"
        # Never include a DSN, server error payload, or credentials.
        return QueryResult(status,[],[],"PostgreSQL SQLSTATE "+str(code))
    except ValueError as exc:
        return QueryResult("INVALID",[],[],str(exc)[:160])

def verify_postgres(candidate,reference,*,dsn,profile="standard",ordered=False,match_columns=False):
    if profile not in PROFILES: raise ValueError("Unknown PostgreSQL fixture profile")
    result=compare_fixtures(candidate,reference,fixtures=PROFILES[profile],
        runner=lambda q,f:run_pg(q,f,dsn),ordered=ordered,match_columns=match_columns)
    return {**result,"engine":"postgresql","profile":profile}

def main():
    import argparse
    p=argparse.ArgumentParser(description="Disposable local PostgreSQL verification lab")
    sub=p.add_subparsers(dest="action",required=True)
    sub.add_parser("setup")
    verify_p=sub.add_parser("verify")
    verify_p.add_argument("--candidate",required=True);verify_p.add_argument("--reference",required=True)
    verify_p.add_argument("--profile",choices=PROFILES,default="standard")
    verify_p.add_argument("--ordered",action="store_true")
    verify_p.add_argument("--match-columns",action="store_true")
    plan=sub.add_parser("plan")
    plan.add_argument("--query",required=True);plan.add_argument("--fixture",choices=PROFILES["expanded"],default="base")
    a=p.parse_args()
    if a.action=="setup":
        report=setup_lab(os.environ["QP_PG_ADMIN_DSN"],os.environ["QP_PG_READER_PASSWORD"])
        status=0
    elif a.action=="verify":
        report=verify_postgres(a.candidate,a.reference,dsn=os.environ["QP_PG_READER_DSN"],
                               profile=a.profile,ordered=a.ordered,match_columns=a.match_columns)
        status=int(report["verdict"]!="AGREEMENT")
    else:
        from dataclasses import asdict
        report=asdict(run_pg(a.query,a.fixture,os.environ["QP_PG_READER_DSN"],explain=True))
        status=int(report["status"]!="OK")
    print(json.dumps(report,indent=2))
    return status

if __name__=="__main__":
    raise SystemExit(main())

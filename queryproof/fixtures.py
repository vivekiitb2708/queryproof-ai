"""Original synthetic data. No external or customer data."""
import sqlite3

SCHEMA = """
CREATE TABLE customers (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, region TEXT, email TEXT
);
CREATE TABLE orders (
  id INTEGER PRIMARY KEY, customer_id INTEGER, amount INTEGER,
  status TEXT NOT NULL, ordered_on TEXT NOT NULL,
  FOREIGN KEY(customer_id) REFERENCES customers(id)
);
CREATE TABLE refunds (
  id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, amount INTEGER NOT NULL,
  FOREIGN KEY(order_id) REFERENCES orders(id)
);
"""
TABLES = {"customers": {"id", "name", "region"},
          "orders": {"id", "customer_id", "amount", "status", "ordered_on"},
          "refunds": {"id", "order_id", "amount"}}
FIXTURES = {
    "base": (
        [(1,"Ada","West","ada@invalid.test"),(2,"Bo","East","bo@invalid.test"),
         (3,"Cy","West","cy@invalid.test"),(4,"Dee",None,"dee@invalid.test")],
        [(10,1,100,"paid","2025-01-01"),(11,1,200,"paid","2025-02-01"),
         (12,2,80,"pending","2025-01-15"),(13,3,100,"paid","2025-02-28"),
         (14,3,50,"cancelled","2025-03-01")],
        [(1,10,20),(2,13,10)]),
    "edges": (
        [(1,"Ada","West","a@invalid.test"),(2,"Ada","West","b@invalid.test"),
         (3,"Cy",None,"c@invalid.test"),(4,"Eli","East","e@invalid.test")],
        [(10,1,100,"paid","2025-01-01"),(11,1,100,"paid","2025-01-31"),
         (12,2,None,"paid","2025-02-01"),(13,2,0,"paid","2025-02-28"),
         (14,3,30,"pending","2025-03-01"),(15,None,50,"paid","2025-03-01")],
        [(1,10,5),(2,10,7),(3,13,0)]),
    "shifted": (
        [(1,"Ada","East","a@invalid.test"),(2,"Bo","West","b@invalid.test"),
         (3,"Cy","East","c@invalid.test"),(5,"Fran","West","f@invalid.test")],
        [(20,2,90,"paid","2024-12-31"),(21,1,200,"cancelled","2025-01-01"),
         (22,2,90,"paid","2025-02-01"),(23,5,120,"paid","2025-03-01"),
         (24,5,50,"pending","2025-03-01"),(25,None,15,"pending","2025-03-31")],
        [(1,20,45),(2,23,5),(3,23,10)]),
    "empty": ([(1,"Ada",None,"a@invalid.test")], [], []),
}

def make_db(name: str) -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.executescript(SCHEMA)
    customers, orders, refunds = FIXTURES[name]
    db.executemany("INSERT INTO customers VALUES (?,?,?,?)", customers)
    db.executemany("INSERT INTO orders VALUES (?,?,?,?,?)", orders)
    db.executemany("INSERT INTO refunds VALUES (?,?,?)", refunds)
    db.commit()
    return db

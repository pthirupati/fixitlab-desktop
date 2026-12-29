"""Starting data of the SQL lessons, one script per console fixture."""
from __future__ import annotations

_ORDERS = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
INSERT INTO customers (id, name) VALUES (1,'Northwind'),(2,'Contoso'),(3,'Fabrikam');
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, status TEXT NOT NULL, total INTEGER NOT NULL);
INSERT INTO orders (id, customer_id, status, total) VALUES
 (1,1,'open',120),(2,2,'shipped',80),(3,1,'open',45),(4,3,'cancelled',200),(5,2,'open',310),(6,3,'shipped',95);
"""

FIXTURES = {
    "inventory": """
CREATE TABLE hosts (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, role TEXT NOT NULL, ram_gb INTEGER NOT NULL);
INSERT INTO hosts (id, name, role, ram_gb) VALUES (1,'web01','web',16),(2,'web02','web',8),(3,'db01','database',64),(4,'app01','app',32);
""",
    "events": """
CREATE TABLE events (id INTEGER PRIMARY KEY, host TEXT NOT NULL, level TEXT NOT NULL, at TEXT NOT NULL);
INSERT INTO events (host, level, at) VALUES ('web01','info','09:00'),('web02','error','09:01'),('db01','warn','09:02'),
 ('web02','error','09:03'),('web01','info','09:04'),('web02','error','09:05'),('db01','info','09:06'),('app01','info','09:07');
CREATE TABLE accounts (name TEXT PRIMARY KEY, credit INTEGER NOT NULL CHECK (credit >= 0));
INSERT INTO accounts (name, credit) VALUES ('team-a',500),('team-b',100);
""",
    "orders": _ORDERS,
    "prices": """
CREATE TABLE products (id INTEGER PRIMARY KEY, sku TEXT NOT NULL, price INTEGER NOT NULL, category TEXT NOT NULL);
INSERT INTO products (id, sku, price, category) VALUES (1,'nic-25g',249,'network'),(2,'ssd-2t',189,'storage'),
 (3,'ssd-4t',339,'storage'),(4,'psu-1400',320,'power'),(5,'sfp-10g',39,'network');
""",
    "metrics": """
CREATE TABLE samples (host TEXT NOT NULL, minute INTEGER NOT NULL, latency_ms INTEGER NOT NULL);
INSERT INTO samples (host, minute, latency_ms) VALUES ('web01',1,40),('web01',2,44),('web01',3,42),('web01',4,46),
 ('web02',1,41),('web02',2,900),('web02',3,880),('web02',4,939),('web03',1,50),('web03',2,48),('web03',3,52),('web03',4,50);
""",
    "dirty": """
CREATE TABLE raw_assets (serial TEXT, host TEXT, site TEXT);
INSERT INTO raw_assets (serial, host, site) VALUES ('SN1','web01','lon'),('SN1','web01','lon'),('SN2',' WEB02 ','lon'),
 ('SN3','db01',NULL),('SN4','app01','fra'),(NULL,'ghost','fra'),('SN4','app01','fra');
""",
}

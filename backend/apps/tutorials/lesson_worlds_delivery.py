"""Consoles added for the delivery lessons (see lessons/rest_delivery.py).

The SQL consoles are the engines of lesson_consoles_more.py with databases written for these lessons.  Each command
is its own client session, as it is with the real `sqlite3`, `mysql -e` and `psql -c`: an unfinished transaction,
a session setting or `SET ROLE` does not survive to the next command.
"""
from __future__ import annotations

import sqlite3

from common import sql_guard

from .lesson_consoles_more import MysqlConsole, PostgresConsole, SqlConsole

_LIBRARY = """
CREATE TABLE members (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL);
INSERT INTO members (id, name, email) VALUES (1,'Asha','asha@example.test'),(2,'Ben','ben@example.test'),
 (3,'Chen','chen@example.test'),(4,'Benjamin','ben@example.test');
CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL, copies INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1);
INSERT INTO books (id, title, copies) VALUES (1,'Networks',3),(2,'Kernels',2),(3,'Databases',4),(4,'Compilers',1);
CREATE TABLE loans (id INTEGER PRIMARY KEY, member_id INTEGER NOT NULL, book_id INTEGER NOT NULL, loaned TEXT NOT NULL, returned TEXT);
INSERT INTO loans (id, member_id, book_id, loaned, returned) VALUES (1,1,1,'2026-11-02','2026-11-09'),
 (2,2,3,'2026-11-20',NULL),(3,3,1,'2026-12-01',NULL),(4,1,2,'2026-12-03','2026-12-10'),(5,4,3,'2026-12-12',NULL);
CREATE TABLE fines (member_id INTEGER PRIMARY KEY, amount INTEGER NOT NULL);
INSERT INTO fines (member_id, amount) VALUES (1,0),(2,12),(3,5),(4,0);
CREATE TABLE payments (member_id INTEGER NOT NULL, amount INTEGER NOT NULL, paid TEXT NOT NULL);
INSERT INTO payments (member_id, amount, paid) VALUES (1,8,'2026-12-29');
CREATE TABLE fines_nightly (member_id INTEGER PRIMARY KEY, amount INTEGER NOT NULL);
INSERT INTO fines_nightly (member_id, amount) VALUES (1,8),(2,12),(3,5),(4,20);
"""

_FLEET = """
CREATE TABLE devices (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, watts INTEGER NOT NULL,
 status TEXT NOT NULL, meta TEXT NOT NULL);
INSERT INTO devices (id, name, kind, watts, status, meta) VALUES
 (1,'sw-a1','switch',150,'ok','{"rack":"r1","owner":"net"}'),
 (2,'srv-a1','server',650,'ok','{"rack":"r1","owner":"platform"}'),
 (3,'srv-a2','server',700,'fault','{"rack":"r1","owner":"platform"}'),
 (4,'srv-b1','server',620,'ok','{"rack":"r2","owner":"data"}'),
 (5,'pdu-b1','pdu',40,'ok','{"rack":"r2","owner":"facilities"}'),
 (6,'srv-b2','server',710,'fault','{"rack":"r2","owner":"data"}');
CREATE TABLE places (id INTEGER PRIMARY KEY, name TEXT NOT NULL, parent_id INTEGER);
INSERT INTO places (id, name, parent_id) VALUES (1,'lon',NULL),(2,'hall-1',1),(3,'r1',2),(4,'r2',2),(5,'fra',NULL),(6,'r9',5);
CREATE TABLE tickets (id INTEGER PRIMARY KEY, device_id INTEGER NOT NULL REFERENCES devices(id), note TEXT NOT NULL);
INSERT INTO tickets (id, device_id, note) VALUES (1,3,'fan'),(2,6,'psu'),(3,42,'old import'),(4,77,'old import');
CREATE TABLE counters (name TEXT PRIMARY KEY, total INTEGER NOT NULL);
INSERT INTO counters (name, total) VALUES ('reboots',4),('alerts',9);
"""

_SHOP = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
INSERT INTO customers (id, name) VALUES (1,'Northwind'),(2,'Contoso'),(3,'Fabrikam');
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, total INTEGER NOT NULL, status TEXT NOT NULL);
INSERT INTO orders (id, customer_id, total, status) VALUES (1,1,120,'paid'),(2,2,80,'paid'),(3,1,45,'new'),
 (4,3,200,'cancelled'),(5,2,310,'paid'),(6,3,95,'new');
CREATE TABLE stock (sku VARCHAR(20) PRIMARY KEY, qty INT NOT NULL);
INSERT INTO stock (sku, qty) VALUES ('cable',40),('disk',6),('fan',0);
CREATE TABLE replica_positions (replica VARCHAR(20), reading_log VARCHAR(40));
INSERT INTO replica_positions (replica, reading_log) VALUES ('replica-1','mysql-bin.000009'),('replica-2','mysql-bin.000007');
CREATE USER 'batch'@'%' IDENTIFIED BY 'Lesson-Only-1';
GRANT ALL PRIVILEGES ON *.* TO 'batch'@'%';
CREATE USER 'intern'@'%' IDENTIFIED BY 'Lesson-Only-2';
GRANT SELECT ON lab.orders TO 'intern'@'%';
INSERT INTO information_schema.processlist VALUES (57,'batch','10.0.0.8','lab','Query',940,'executing','UPDATE orders SET total = total');
INSERT INTO information_schema.processlist VALUES (61,'app','10.0.0.9','lab','Query',300,'Waiting for table metadata lock','SELECT * FROM orders');
INSERT INTO information_schema.processlist VALUES (64,'app','10.0.0.9','lab','Sleep',2,'',NULL);
INSERT INTO __lab.binlogs (Log_name, File_size) VALUES ('mysql-bin.000005',1073741824),('mysql-bin.000006',1073741824),
 ('mysql-bin.000007',1073741824),('mysql-bin.000008',1073741824),('mysql-bin.000009',52428800);
"""

_HELPDESK = """
CREATE TABLE agents (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, team TEXT NOT NULL);
INSERT INTO agents (id, name, team) VALUES (1,'mira','network'),(2,'theo','platform'),(3,'noor','platform');
CREATE TABLE tickets (id INTEGER PRIMARY KEY, agent_id INTEGER, priority TEXT NOT NULL, status TEXT NOT NULL, title TEXT NOT NULL);
INSERT INTO tickets (id, agent_id, priority, status, title) VALUES (1,1,'high','open','uplink flapping'),
 (2,2,'low','closed','rename host'),(3,2,'high','open','disk full'),(4,NULL,'medium','open','new laptop'),
 (5,3,'high','open','certificate expiry'),(6,2,'medium','open','slow builds');
CREATE ROLE report LOGIN;
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, state, query) VALUES
 ('lab',5100,'report','export-job','idle in transaction','LOCK TABLE tickets');
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, wait_event_type, wait_event, state, query) VALUES
 ('lab',5101,'app','web','Lock','relation','active','ALTER TABLE tickets ADD COLUMN due TEXT');
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, state, query) VALUES
 ('lab',5102,'app','web','idle','SELECT 1');
INSERT INTO pg_catalog.pg_locks (locktype, relation, pid, mode, granted) VALUES ('relation','tickets',5100,'AccessExclusiveLock',1);
INSERT INTO pg_catalog.pg_locks (locktype, relation, pid, mode, granted) VALUES ('relation','tickets',5101,'AccessExclusiveLock',0);
"""

_TELEMETRY = """
CREATE TABLE daily (service TEXT NOT NULL, day INTEGER NOT NULL, requests INTEGER NOT NULL, errors INTEGER NOT NULL);
INSERT INTO daily (service, day, requests, errors) VALUES
 ('search',1,1000,10),('search',2,1100,11),('search',3,900,9),('search',4,1000,10),('search',5,1000,10),
 ('search',6,1100,11),('search',7,900,9),('search',8,1000,10),('search',9,4200,42),('search',10,1000,10),
 ('billing',1,100,4),('billing',2,100,6),('billing',3,100,5),('billing',4,100,5),('billing',5,100,5),
 ('billing',6,100,4),('billing',7,100,6),('billing',8,100,5),('billing',9,100,5),('billing',10,100,5);
CREATE TABLE timings (service TEXT NOT NULL, ms INTEGER NOT NULL);
INSERT INTO timings (service, ms) VALUES ('search',20),('search',22),('search',21),('search',23),('search',900),
 ('billing',180),('billing',190),('billing',200),('billing',210),('billing',220);
CREATE TABLE owners (service TEXT PRIMARY KEY, team TEXT NOT NULL);
INSERT INTO owners (service, team) VALUES ('search','discovery');
CREATE TABLE scores (id INTEGER PRIMARY KEY, actual INTEGER NOT NULL, predicted INTEGER NOT NULL);
INSERT INTO scores (id, actual, predicted) VALUES (1,1,1),(2,1,1),(3,1,1),(4,1,0),(5,1,0),(6,1,0),(7,0,1),
 (8,0,0),(9,0,0),(10,0,0),(11,0,0),(12,0,0);
CREATE TABLE sessions (source TEXT NOT NULL, region TEXT NOT NULL, users INTEGER NOT NULL);
INSERT INTO sessions (source, region, users) VALUES ('train','emea',500),('train','amer',400),('train','apac',100),
 ('live','emea',450),('live','amer',150),('live','apac',400);
"""


class _OwnData:
    """Fill the lesson's database from a script written here instead of the shared fixtures."""

    script = ""

    def open(self):
        from apps.labs import sql_dialect

        self.sql = sql_dialect
        self.con = sqlite3.connect(":memory:", isolation_level=None, factory=sql_guard.GuardedConnection,
                                   check_same_thread=False)
        self.db = sql_dialect.Engine(self.con, self.dialect)
        for stmt in sql_dialect.split_statements(self.script, self.dialect):
            self.db.execute(stmt)
        self.db.lock()
        sqlite3.Connection.set_authorizer(self.con, None)
        sql_guard.confine(self.con)

    def run(self, command):
        try:
            return super().run(command)
        finally:
            self._end_session()

    def _end_session(self):
        if self.con.in_transaction:
            self.con.execute("ROLLBACK")
        self.db.xact = False
        self.db.role = None
        self.db.session_vars.clear()
        self.db.user_vars.clear()
        if self.dialect == "sqlite":
            self.con.execute("PRAGMA foreign_keys=OFF")


class LibraryDb(_OwnData, SqlConsole):
    script = _LIBRARY


class FleetDb(_OwnData, SqlConsole):
    script = _FLEET


class TelemetryDb(_OwnData, SqlConsole):
    script = _TELEMETRY


class ShopDb(_OwnData, MysqlConsole):
    script = _SHOP


class HelpdeskDb(_OwnData, PostgresConsole):
    script = _HELPDESK


CONSOLES: dict = {
    "delivery-library": LibraryDb, "delivery-fleet": FleetDb, "delivery-telemetry": TelemetryDb,
    "delivery-shop": ShopDb, "delivery-helpdesk": HelpdeskDb,
}

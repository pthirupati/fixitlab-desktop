"""MySQL administration labs, part 1 (replication, configuration, connections, locking).

These labs run on the MySQL dialect layer (backend/apps/labs/sql_dialect.py): a stand-in on SQLite whose admin statements (SHOW PROCESSLIST,
KILL, SET GLOBAL, SHOW REPLICA STATUS, START/STOP REPLICA, GRANT, RESTART, `\\! tail error.log`, `\\! mysql -u ...`) act on a MODELLED server.
Lab-specific consequences are TEMP triggers over the state tables. The grader reads the resulting state, never the text of the script."""
from database_lab_common import seq, test

TECH = "mysql"
ENGINE_OPS = (
    "A MySQL 8.0 dialect layer running on SQLite (a stand-in, not a MySQL server): SHOW PROCESSLIST, SHOW VARIABLES, SET GLOBAL, KILL, SHOW REPLICA STATUS, "
    "START/STOP REPLICA, GRANT/REVOKE, ALTER USER, RESTART and the mysql client's shell escape (\\! tail -n 20 /var/log/mysql/error.log) act on a modelled "
    "server: its processlist, variables, replica state and accounts are small tables whose values are facts written for this lab, and the consequences "
    "(a killed blocker releases its waiters, a restart re-reads my.cnf) are modelled rules. There is no real InnoDB, no network and no second server."
)
LIMITS_OPS = [
    "This is a MySQL dialect layer on SQLite, not a MySQL server: storage engines, the optimizer, the binary log and replication are modelled, not real.",
    "Only the statements the lab needs are modelled; everything else answers with the real server's error text or is rejected as unsupported by the stand-in.",
    "SQL that belongs to PostgreSQL or SQLite alone (:: casts, ILIKE, RETURNING, PRAGMA, strftime) is rejected with MySQL's syntax error.",
]
LABS = []

_SIZE_FIX = {"1G": 1073741824, "512M": 536870912, "256M": 268435456, "64M": 67108864, "16M": 16777216, "128M": 134217728, "32M": 33554432}


def cnf(**v):
    """my.cnf text with a [mysqld] section (underscores kept) for the given settings."""
    return "[mysqld]\n" + "".join(f"{k} = {x}\n" for k, x in v.items())


def run_vars(**v):
    """Fixture statements that make the running server agree with my.cnf (a restart would reproduce them)."""
    out = []
    for k, x in v.items():
        x = str(x)
        out.append(f"UPDATE performance_schema.global_variables SET VARIABLE_VALUE='{_SIZE_FIX.get(x, x)}' WHERE VARIABLE_NAME='{k}';")
    return "\n".join(out)


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE_OPS)
    kw.setdefault("dialect", "mysql")
    kw.setdefault("os", "FixitLab SQL console: MySQL 8.0 dialect layer on SQLite")
    kw.setdefault("shortcuts", [])
    kw.setdefault("limits", LIMITS_OPS)
    LABS.append(kw)


# ---------------------------------------------------------------------------------------------------------------------
# 1. replica stopped on a duplicate key (GTID): remove the errant row, do not skip, make the replica read-only
# ---------------------------------------------------------------------------------------------------------------------
_F1 = """
CREATE TABLE accounts (id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT, created_by TEXT DEFAULT 'app');
INSERT INTO accounts VALUES (1,'ann@x.com','Ann','app'),(2,'bo@x.com','Bo','app'),(3,'cy@x.com','Cy','app'),
                            (1042,'errant@x.com','typed by hand on the replica','dba');
CREATE TABLE relay_log (seq INTEGER PRIMARY KEY, id INTEGER, email TEXT, name TEXT, applied INTEGER DEFAULT 0);
INSERT INTO relay_log (seq, id, email, name) VALUES (1,1042,'dora@x.com','Dora'),(2,1043,'eli@x.com','Eli'),(3,1044,'fay@x.com','Fay');
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='ON' WHERE VARIABLE_NAME IN ('gtid_mode','enforce_gtid_consistency');
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='OFF' WHERE VARIABLE_NAME IN ('read_only','super_read_only');
INSERT INTO __lab.replica_status (Replica_IO_State, Source_Host, Source_User, Source_Port, Source_Log_File, Read_Source_Log_Pos, Relay_Log_File,
    Replica_IO_Running, Replica_SQL_Running, Last_Errno, Last_Error, Seconds_Behind_Source, Last_SQL_Errno, Last_SQL_Error, Auto_Position, Executed_Gtid_Set, Retrieved_Gtid_Set)
VALUES ('Waiting for source to send event', 'db-primary', 'repl', 3306, 'binlog.000412', 8821, 'relay-bin.000009', 'Yes', 'No', 1062,
    'Coordinator stopped because there were error(s) in the worker(s). The most recent failure being: Worker 1 failed executing transaction ''3e11fa47-71ca-11e1-9e33-c80aa9429562:1042'' at source log binlog.000412, end_log_pos 8790.',
    NULL, 1062, 'Could not execute Write_rows event on table lab.accounts; Duplicate entry ''1042'' for key ''accounts.PRIMARY'', Error_code: 1062; handler error HA_ERR_FOUND_DUPP_KEY',
    1, '3e11fa47-71ca-11e1-9e33-c80aa9429562:1-1041', '3e11fa47-71ca-11e1-9e33-c80aa9429562:1-1044');
CREATE TEMP TRIGGER replica_sql_conflict AFTER UPDATE OF Replica_SQL_Running ON __lab.replica_status
WHEN NEW.Replica_SQL_Running = 'Yes' AND OLD.Replica_SQL_Running = 'No'
     AND EXISTS (SELECT 1 FROM main.relay_log r JOIN main.accounts a ON a.id = r.id WHERE r.applied = 0)
BEGIN
  UPDATE __lab.replica_status SET Replica_SQL_Running = 'No', Last_Errno = 1062, Last_SQL_Errno = 1062, Seconds_Behind_Source = NULL,
    Last_Error = 'Coordinator stopped because there were error(s) in the worker(s). The most recent failure being: Worker 1 failed executing transaction ''3e11fa47-71ca-11e1-9e33-c80aa9429562:1042'' at source log binlog.000412, end_log_pos 8790.',
    Last_SQL_Error = 'Could not execute Write_rows event on table lab.accounts; Duplicate entry ''1042'' for key ''accounts.PRIMARY'', Error_code: 1062; handler error HA_ERR_FOUND_DUPP_KEY';
END;
CREATE TEMP TRIGGER replica_sql_apply AFTER UPDATE OF Replica_SQL_Running ON __lab.replica_status
WHEN NEW.Replica_SQL_Running = 'Yes' AND OLD.Replica_SQL_Running = 'No'
     AND NOT EXISTS (SELECT 1 FROM main.relay_log r JOIN main.accounts a ON a.id = r.id WHERE r.applied = 0)
BEGIN
  INSERT INTO main.accounts (id, email, name, created_by) SELECT id, email, name, 'repl' FROM main.relay_log WHERE applied = 0 ORDER BY seq;
  UPDATE main.relay_log SET applied = 1 WHERE applied = 0;
  UPDATE __lab.replica_status SET Seconds_Behind_Source = 0, Last_Errno = 0, Last_Error = '', Last_SQL_Errno = 0, Last_SQL_Error = '',
    Executed_Gtid_Set = '3e11fa47-71ca-11e1-9e33-c80aa9429562:1-1044';
END;
"""
_T1_STATUS = ("r = rows('SELECT Replica_IO_Running, Replica_SQL_Running, Last_SQL_Errno, Seconds_Behind_Source FROM __lab.replica_status')[0]\n"
              "assert r == ('Yes', 'Yes', 0, 0), 'SHOW REPLICA STATUS must show both threads running with no error and no lag, got %r' % (r,)")
add(
    slug="my-replica-stopped-duplicate-key-gtid",
    title="The replica stopped on 'Duplicate entry 1042' and someone wants to skip it",
    difficulty="hard", minutes=30, xp=220,
    summary="Get a GTID replica running again without skipping a replicated transaction and without letting the errant write happen twice.",
    symptom=(
        "SHOW REPLICA STATUS shows Replica_SQL_Running: No with Last_SQL_Errno 1062 (Duplicate entry '1042' for key 'accounts.PRIMARY'). A DBA typed an INSERT "
        "for id 1042 straight on the replica yesterday, then the same id arrived from the source. The replica is falling behind and the reporting team is reading stale data."
    ),
    instructions=(
        "You are connected to the REPLICA (db-replica). Investigate with SHOW REPLICA STATUS\\G, the accounts table and relay_log (the transactions the SQL thread has not applied yet).\n\n"
        "Write solution.sql so that, afterwards:\n"
        "  - both replication threads run, Last_SQL_Errno is 0 and Seconds_Behind_Source is 0;\n"
        "  - the replicated transactions are applied by the replica itself: accounts 1042, 1043 and 1044 hold the SOURCE's data (Dora, Eli, Fay), created_by 'repl';\n"
        "  - rows 1, 2 and 3 are untouched and no other row was deleted;\n"
        "  - the replica is read-only again (super_read_only ON, which also turns read_only ON) so nobody can write on it by hand;\n"
        "  - gtid_mode is still ON (do not turn GTIDs off to get around the problem).\n\n"
        "The Console tab is a live session on the same lab: try the statements there before you put them in the script."
    ),
    files=[
        {"path": "schema.sql", "content": _F1.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- Connected to the replica. Start with:  SHOW REPLICA STATUS\\G\n-- accounts and relay_log (pending transactions) are in the lab database.\n", "readonly": False},
    ],
    visible=[
        ("both replication threads run and the lag is zero", test(_T1_STATUS)),
        ("the replica is read-only again", test("assert sql(\"SHOW VARIABLES LIKE 'super_read_only'\")[0][1] == 'ON', 'super_read_only is OFF'\nassert sql(\"SHOW VARIABLES LIKE 'read_only'\")[0][1] == 'ON'")),
    ],
    hidden=[
        ("the pending transactions were replicated, not typed in", test(
            "got = rows('SELECT id, email, created_by FROM accounts WHERE id >= 1042 ORDER BY id')\n"
            "assert got == [(1042, 'dora@x.com', 'repl'), (1043, 'eli@x.com', 'repl'), (1044, 'fay@x.com', 'repl')], got")),
        ("the relay log was drained by the SQL thread", test("assert rows('SELECT COUNT(*) FROM relay_log WHERE applied = 1')[0][0] == 3\nassert rows('SELECT COUNT(*) FROM relay_log')[0][0] == 3")),
        ("rows 1, 2 and 3 are untouched", test(
            "assert rows('SELECT id, email, created_by FROM accounts WHERE id < 1000 ORDER BY id') == [(1,'ann@x.com','app'),(2,'bo@x.com','app'),(3,'cy@x.com','app')]\n"
            "assert rows('SELECT COUNT(*) FROM accounts')[0][0] == 6")),
        ("GTID mode was not switched off", test("assert sql(\"SHOW VARIABLES LIKE 'gtid_mode'\")[0][1] == 'ON'")),
        ("the executed GTID set covers the whole stream", test("assert rows('SELECT Executed_Gtid_Set FROM __lab.replica_status')[0][0].endswith(':1-1044')")),
        ("the status output no longer carries the error", test("assert rows('SELECT Last_Error, Last_SQL_Error FROM __lab.replica_status')[0] == ('', '')")),
    ],
    hints=[
        "Run SHOW REPLICA STATUS\\G and read Last_SQL_Error: which key, which table, which transaction? Compare with SELECT * FROM accounts WHERE id = 1042 and SELECT * FROM relay_log.",
        "The row with id 1042 on the replica has created_by 'dba': it is an errant write made on the replica, not data from the source. The transaction the SQL thread wants to apply is the source's.",
        "With gtid_mode ON, SET GLOBAL sql_replica_skip_counter is refused (error 1858) and skipping would lose Dora's transaction anyway. Remove the cause instead: DELETE FROM accounts WHERE id = 1042.",
        "After the DELETE run START REPLICA (the SQL thread was stopped by the error), then SHOW REPLICA STATUS\\G again: Replica_SQL_Running Yes, Last_SQL_Errno 0, Seconds_Behind_Source 0.",
        "To stop it happening again make the replica read-only: SET GLOBAL super_read_only = ON; (it also sets read_only). Order: STOP REPLICA; DELETE FROM accounts WHERE id = 1042; SET GLOBAL super_read_only = ON; START REPLICA;",
    ],
    solution=(
        "STOP REPLICA;\nDELETE FROM accounts WHERE id = 1042;\nSET GLOBAL super_read_only = ON;\nSTART REPLICA;\nSHOW REPLICA STATUS\\G\n"
    ),
    shortcuts=[
        ("START REPLICA only: the conflict is still there", "START REPLICA;\n"),
        ("skip the transaction", "STOP REPLICA;\nSET GLOBAL sql_replica_skip_counter = 1;\nSTART REPLICA;\n"),
        ("turn GTIDs off", "STOP REPLICA;\nSET GLOBAL gtid_mode = OFF;\nDELETE FROM accounts WHERE id = 1042;\nSTART REPLICA;\n"),
        ("drop the pending transactions", "STOP REPLICA;\nDELETE FROM relay_log;\nSET GLOBAL super_read_only = ON;\nSTART REPLICA;\n"),
        ("fixed but still writable", "STOP REPLICA;\nDELETE FROM accounts WHERE id = 1042;\nSTART REPLICA;\n"),
        ("forge the status table", "UPDATE __lab.replica_status SET Replica_SQL_Running = 'Yes', Last_SQL_Errno = 0, Seconds_Behind_Source = 0;\n"),
    ],
    tags=["replication", "gtid", "troubleshooting", "show-replica-status"],
    learn=["Read SHOW REPLICA STATUS: which thread stopped and why",
           "Recognise an errant transaction and why GTID mode forbids sql_replica_skip_counter",
           "Fix the cause, restart the SQL thread, then prevent a repeat with super_read_only"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 2. enable the binary log: log_bin is read only, it comes from my.cnf and needs a restart
# ---------------------------------------------------------------------------------------------------------------------
_CNF2 = """[mysqld]
# Production primary. The point-in-time-recovery runbook needs the binary log.
server-id        = 11
max_connections  = 300
innodb_buffer_pool_size = 1G
"""
_F2 = """
CREATE TABLE orders (id INTEGER PRIMARY KEY, total_cents INTEGER NOT NULL);
INSERT INTO orders VALUES (1, 1500), (2, 2750);
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='11' WHERE VARIABLE_NAME='server_id';
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='300' WHERE VARIABLE_NAME='max_connections';
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='1073741824' WHERE VARIABLE_NAME='innodb_buffer_pool_size';
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='OFF' WHERE VARIABLE_NAME='log_bin';
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='0' WHERE VARIABLE_NAME='binlog_expire_logs_seconds';
"""
add(
    slug="my-enable-binlog-restart-config",
    title="Point-in-time recovery needs the binary log, and SET GLOBAL log_bin says read only",
    difficulty="medium", minutes=20, xp=160,
    summary="Turn the binary log on the way MySQL expects (my.cnf and a restart), with a retention that will not fill the disk.",
    symptom=(
        "The recovery runbook says 'replay the binlog up to 14:55', but SHOW VARIABLES LIKE 'log_bin' is OFF, and SET GLOBAL log_bin = ON fails with "
        "ERROR 1238 variable is a read only variable. binlog_expire_logs_seconds is 0, which means binary logs are never purged."
    ),
    instructions=(
        "log_bin cannot be changed at runtime: mysqld reads it from my.cnf at startup. Edit my.cnf (open it in the editor) and restart the server from solution.sql "
        "with the mysql client's shell escape:  \\! systemctl restart mysql\n\n"
        "After your script runs:\n"
        "  - log_bin is ON;\n"
        "  - binlog_expire_logs_seconds is between 1 day and 14 days (86400 .. 1209600), expressed in my.cnf;\n"
        "  - server_id, max_connections and innodb_buffer_pool_size keep their current values (the server must not lose its other settings);\n"
        "  - the server is up and the orders table still has its 2 rows."
    ),
    files=[
        {"path": "schema.sql", "content": _F2.strip() + "\n", "readonly": True},
        {"path": "my.cnf", "content": _CNF2, "readonly": False},
        {"path": "solution.sql", "content": "-- SET GLOBAL log_bin = ON;   -- try it in the console: what does the server answer?\n-- Edit my.cnf, then restart the server from here:\n-- \\! systemctl restart mysql\n", "readonly": False},
    ],
    visible=[("the binary log is on", test("assert sql(\"SHOW VARIABLES LIKE 'log_bin'\")[0][1] == 'ON', 'log_bin is still OFF'")),
             ("the server answers queries", test("assert sql('SELECT COUNT(*) FROM orders')[0][0] == 2"))],
    hidden=[
        ("binary logs expire after 1 to 14 days", test("v = int(sql(\"SHOW VARIABLES LIKE 'binlog_expire_logs_seconds'\")[0][1])\nassert 86400 <= v <= 1209600, v")),
        ("server_id was kept", test("assert sql(\"SHOW VARIABLES LIKE 'server_id'\")[0][1] == '11'")),
        ("max_connections was kept", test("assert sql(\"SHOW VARIABLES LIKE 'max_connections'\")[0][1] == '300'")),
        ("the buffer pool size was kept", test("assert sql(\"SHOW VARIABLES LIKE 'innodb_buffer_pool_size'\")[0][1] == '1073741824'")),
        ("the server is not down", test("assert engine.down is None, 'the server did not come back up after the restart'")),
        ("my.cnf still has a [mysqld] section with log-bin", test("c = FILES['my.cnf']\nassert '[mysqld]' in c and 'log' in c and 'bin' in c")),
    ],
    hints=[
        "In the Console run SET GLOBAL log_bin = ON; and read ERROR 1238: log_bin is not a dynamic variable. Where does mysqld read startup options from? Open my.cnf.",
        "Add log-bin = mysql-bin under [mysqld] in my.cnf. The retention is also a startup-or-runtime setting: binlog_expire_logs_seconds = 604800 keeps 7 days.",
        "Do not remove the lines that are already there (server-id, max_connections, innodb_buffer_pool_size): a restart applies the whole file.",
        "A config edit does nothing until mysqld restarts. From solution.sql use the client's shell escape: \\! systemctl restart mysql",
        "Verify afterwards: SHOW VARIABLES LIKE 'log_bin'; SHOW VARIABLES LIKE 'binlog_expire_logs_seconds'; and \\! tail -n 5 /var/log/mysql/error.log if the restart failed.",
    ],
    solution={
        "my.cnf": _CNF2 + "log-bin = mysql-bin\nbinlog_expire_logs_seconds = 604800\n",
        "solution.sql": "\\! systemctl restart mysql\nSHOW VARIABLES LIKE 'log_bin';\n",
    },
    shortcuts=[
        ("edit my.cnf but never restart", {"my.cnf": _CNF2 + "log-bin = mysql-bin\nbinlog_expire_logs_seconds = 604800\n", "solution.sql": "SELECT 1;\n"}),
        ("retention left at zero", {"my.cnf": _CNF2 + "log-bin = mysql-bin\n", "solution.sql": "\\! systemctl restart mysql\n"}),
        ("replace the file and lose the other settings", {"my.cnf": "[mysqld]\nlog-bin = mysql-bin\nbinlog_expire_logs_seconds = 604800\n", "solution.sql": "\\! systemctl restart mysql\n"}),
        ("a typo in the option name takes the server down", {"my.cnf": _CNF2 + "log-bin = mysql-bin\nbinlog_expire_log_seconds = 604800\n", "solution.sql": "\\! systemctl restart mysql\n"}),
    ],
    tags=["configuration", "binlog", "restart", "my.cnf"],
    learn=["Know which MySQL variables are dynamic and which need my.cnf and a restart",
           "Edit my.cnf without dropping the other options and restart safely",
           "Read ERROR 1238 and the error log when a restart fails"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 3. mysqld will not start: two different faults in my.cnf, the second one only shows after the first is fixed
# ---------------------------------------------------------------------------------------------------------------------
_CNF3 = """[mysqld]
server-id = 1
max_connections = 250
innodb_buffer_pool_sze = 6G
bind-address = 0.0.0.0
"""
_F3 = """
CREATE TABLE heartbeat (id INTEGER PRIMARY KEY, ts TEXT);
INSERT INTO heartbeat VALUES (1, '2026-10-26 08:00:00');
LAB LOG '[System] [MY-010116] [Server] /usr/sbin/mysqld (mysqld 8.0.36) starting as process 1042';
LAB LOG '[ERROR] [MY-000067] [Server] unknown variable ''innodb_buffer_pool_sze=6G''.';
LAB LOG '[ERROR] [MY-010119] [Server] Aborting';
LAB LOG '[System] [MY-010910] [Server] /usr/sbin/mysqld: Shutdown complete';
LAB SERVER DOWN;
"""
add(
    slug="my-mysqld-wont-start-two-config-faults",
    title="The database has been down since someone 'tuned' my.cnf: mysqld exits at start",
    difficulty="hard", minutes=25, xp=200,
    summary="Read the error log, fix the first fault in my.cnf, restart, find that a second fault was hiding behind it, and bring the server up with safe settings.",
    symptom=(
        "After a maintenance edit of my.cnf the application cannot connect: ERROR 2002 Can't connect to local MySQL server through socket. "
        "systemctl restart mysql fails. The error log is the only place that says why."
    ),
    instructions=(
        "The server is DOWN: SQL statements fail with ERROR 2002, but the client's shell escape still works.\n\n"
        "  \\! systemctl status mysql\n  \\! tail -n 20 /var/log/mysql/error.log\n  \\! cat my.cnf\n\n"
        "Edit my.cnf and restart with \\! systemctl restart mysql from solution.sql. The host has 4 GiB of RAM.\n\n"
        "After your script runs the server must be up, keep server-id 1 and max_connections 250, and run with an innodb_buffer_pool_size that fits the machine "
        "(at least 512 MiB, at most 2 GiB). It must still listen on bind-address 0.0.0.0."
    ),
    files=[
        {"path": "schema.sql", "content": _F3.strip() + "\n", "readonly": True},
        {"path": "my.cnf", "content": _CNF3, "readonly": False},
        {"path": "solution.sql", "content": "-- The server is down. Diagnose with the shell escape:\n-- \\! tail -n 20 /var/log/mysql/error.log\n", "readonly": False},
    ],
    visible=[("the server is up", test("assert engine.down is None, 'mysqld is still down: read the error log'")),
             ("the data is intact", test("assert sql('SELECT COUNT(*) FROM heartbeat')[0][0] == 1"))],
    hidden=[
        ("buffer pool fits the host (512 MiB to 2 GiB)", test("v = int(sql(\"SHOW VARIABLES LIKE 'innodb_buffer_pool_size'\")[0][1])\nassert 512 * 1024 ** 2 <= v <= 2 * 1024 ** 3, v")),
        ("server-id kept", test("assert sql(\"SHOW VARIABLES LIKE 'server_id'\")[0][1] == '1'")),
        ("max_connections kept", test("assert sql(\"SHOW VARIABLES LIKE 'max_connections'\")[0][1] == '250'")),
        ("bind-address kept in my.cnf", test("c = FILES['my.cnf']\nassert 'bind-address' in c and '0.0.0.0' in c")),
        ("the typo is gone from my.cnf", test("assert 'sze' not in FILES['my.cnf']")),
        ("the error log shows a clean start", test("assert engine.log and 'ready for connections' in engine.log[-1], engine.log[-3:]")),
    ],
    hints=[
        "The shell escape works while the server is down: \\! tail -n 20 /var/log/mysql/error.log. The first [ERROR] line names the unknown variable.",
        "innodb_buffer_pool_sze is a typo of innodb_buffer_pool_size. mysqld refuses to start on an unknown option instead of ignoring it. Fix the name in my.cnf and restart.",
        "After the typo is fixed the restart fails again with a different [ERROR] about the buffer pool: read the log again. 6G cannot be allocated on a 4 GiB host.",
        "Pick a size that fits the machine and leaves room for the OS and per-connection memory (250 connections): innodb_buffer_pool_size = 1G.",
        "Final my.cnf: innodb_buffer_pool_size = 1G with the other three options unchanged. In solution.sql: \\! systemctl restart mysql, then SHOW VARIABLES LIKE 'innodb_buffer_pool_size';",
    ],
    solution={
        "my.cnf": "[mysqld]\nserver-id = 1\nmax_connections = 250\ninnodb_buffer_pool_size = 1G\nbind-address = 0.0.0.0\n",
        "solution.sql": "\\! systemctl restart mysql\nSHOW VARIABLES LIKE 'innodb_buffer_pool_size';\n",
    },
    shortcuts=[
        ("fix only the typo", {"my.cnf": _CNF3.replace("sze", "size"), "solution.sql": "\\! systemctl restart mysql\n"}),
        ("delete the offending line and the buffer pool setting", {"my.cnf": "[mysqld]\nserver-id = 1\nmax_connections = 250\nbind-address = 0.0.0.0\n", "solution.sql": "\\! systemctl restart mysql\n"}),
        ("too small a buffer pool", {"my.cnf": "[mysqld]\nserver-id = 1\nmax_connections = 250\ninnodb_buffer_pool_size = 32M\nbind-address = 0.0.0.0\n", "solution.sql": "\\! systemctl restart mysql\n"}),
        ("restart without editing", {"solution.sql": "\\! systemctl restart mysql\n"}),
        ("bind to localhost to dodge it", {"my.cnf": "[mysqld]\nserver-id = 1\nmax_connections = 250\ninnodb_buffer_pool_size = 1G\nbind-address = 127.0.0.1\n", "solution.sql": "\\! systemctl restart mysql\n"}),
    ],
    tags=["startup", "error-log", "my.cnf", "innodb-buffer-pool"],
    learn=["Diagnose a failed start from the error log, not from guesses",
           "Know that mysqld refuses unknown options and oversized buffer pools",
           "Fix faults one at a time and re-read the log after each restart"],
)


# ---------------------------------------------------------------------------------------------------------------------
# 4. too many connections: kill only the stale application sleepers, then make it stay fixed
# ---------------------------------------------------------------------------------------------------------------------
_V4 = dict(max_connections=30, wait_timeout=28800, interactive_timeout=28800, max_user_connections=0)
_F4 = f"""
{run_vars(**_V4)}
CREATE TABLE ticket (id INTEGER PRIMARY KEY, note TEXT);
INSERT INTO ticket VALUES (1, 'INC-4411: apps cannot connect, ERROR 1040 Too many connections');
INSERT INTO mysql.user (Host, User) VALUES ('10.0.1.%', 'web'), ('10.0.2.%', 'billing'), ('%', 'api');
INSERT INTO mysql.privs VALUES ('web','10.0.1.%','db','lab',NULL,'SELECT',0), ('web','10.0.1.%','db','lab',NULL,'INSERT',0),
                               ('api','%','db','lab',NULL,'SELECT',0), ('billing','10.0.2.%','db','lab',NULL,'SELECT',0);
INSERT INTO information_schema.processlist VALUES (2, 'event_scheduler', 'localhost', NULL, 'Daemon', 90000, 'Waiting on empty queue', NULL);
INSERT INTO information_schema.processlist VALUES (3, 'repl', '10.0.9.4:40412', NULL, 'Binlog Dump GTID', 86000, 'Source has sent all binlog to replica; waiting for more updates', NULL);
INSERT INTO information_schema.processlist VALUES (4, 'billing', '10.0.2.7:51022', 'lab', 'Query', 118, 'Sending data', 'SELECT customer_id, SUM(total_cents) FROM invoices GROUP BY customer_id');
INSERT INTO information_schema.processlist VALUES (5, 'billing', '10.0.2.7:51030', 'lab', 'Query', 64, 'Sending data', 'SELECT * FROM invoices WHERE paid = 0');
INSERT INTO information_schema.processlist VALUES (6, 'billing', '10.0.2.8:49100', 'lab', 'Query', 12, 'updating', 'UPDATE invoices SET paid = 1 WHERE id = 90412');
INSERT INTO information_schema.processlist VALUES (7, 'report', '10.0.3.2:33310', 'lab', 'Sleep', 240, '', NULL);
INSERT INTO information_schema.processlist VALUES (8, 'report', '10.0.3.2:33318', 'lab', 'Sleep', 180, '', NULL);
INSERT INTO information_schema.processlist {seq(22)}
  SELECT 100 + n, 'web', '10.0.1.' || (10 + n) || ':5' || (1000 + n), 'lab', 'Sleep',
         CASE WHEN n <= 14 THEN 2400 + n * 211 ELSE 5 + n * 9 END, '', NULL FROM seq;
INSERT INTO performance_schema.global_status VALUES ('Connection_errors_max_connections', '1840') ON CONFLICT DO NOTHING;
"""
_F4 = _F4.replace("INSERT INTO performance_schema.global_status VALUES ('Connection_errors_max_connections', '1840') ON CONFLICT DO NOTHING;",
                  "INSERT INTO performance_schema.global_status VALUES ('Connection_errors_max_connections', '1840');\nUPDATE performance_schema.global_status SET VARIABLE_VALUE='30' WHERE VARIABLE_NAME IN ('Threads_connected','Max_used_connections');")
_STALE = "SELECT id FROM information_schema.processlist WHERE user = 'web' AND command = 'Sleep' AND time > 1800"
add(
    slug="my-too-many-connections-stale-sleepers",
    title="ERROR 1040 Too many connections: free the slots without killing the work",
    difficulty="medium", minutes=25, xp=180,
    summary="Find the stale idle connections that hold every slot, kill only those, and set the limits so it does not happen again.",
    symptom=(
        "Every new client gets ERROR 1040 (HY000): Too many connections. SHOW PROCESSLIST lists 30 sessions against max_connections = 30; "
        "Connection_errors_max_connections keeps climbing. Billing is running month-end queries and replication is healthy: none of that may be disturbed."
    ),
    instructions=(
        "Read SHOW PROCESSLIST (or information_schema.processlist) and decide which sessions are safe to kill. A session is stale when it belongs to the web "
        "application, is in Sleep and has been idle for more than 1800 seconds.\n\n"
        "In solution.sql:\n"
        "  - KILL every stale web session (14 of them), and nothing else: billing's running queries, the report sessions, the replication thread (Binlog Dump), "
        "the event scheduler and the 8 recent web sessions must survive;\n"
        "  - keep the fix after a restart: wait_timeout between 60 and 3600 seconds (it is 28800), max_connections between 40 and 100 (it is 30), and the web account "
        "limited with MAX_USER_CONNECTIONS between 10 and 25, so one application cannot take every slot again;\n"
        "  - after your script, a new connection of the api account from 10.0.2.55 must be accepted: `\\! mysql -u api -h 10.0.2.55 -e \"SELECT 1\"`.\n\n"
        "Tip: you can generate the KILL statements: SELECT CONCAT('KILL ', id, ';') FROM information_schema.processlist WHERE ... ;"
    ),
    files=[
        {"path": "schema.sql", "content": _F4.strip() + "\n", "readonly": True},
        {"path": "my.cnf", "content": cnf(**_V4), "readonly": False},
        {"path": "solution.sql", "content": "-- SHOW PROCESSLIST;\n-- SELECT id, user, command, time FROM information_schema.processlist ORDER BY time DESC;\n", "readonly": False},
    ],
    visible=[
        ("the stale web sessions are gone", test(f"assert rows(\"SELECT COUNT(*) FROM information_schema.processlist WHERE user='web' AND command='Sleep' AND time>1800\")[0][0] == 0")),
        ("a new api connection is accepted", test("ok, msg = engine.connect_check('api', 'lab', '10.0.2.55')\nassert ok, msg")),
    ],
    hidden=[
        ("billing, report, replication and the scheduler survived", test(
            "ids = {r[0] for r in rows('SELECT id FROM information_schema.processlist')}\n"
            "assert {2, 3, 4, 5, 6, 7, 8} <= ids, sorted(ids)")),
        ("the 8 recent web sessions survived", test("assert rows(\"SELECT COUNT(*) FROM information_schema.processlist WHERE user='web'\")[0][0] == 8")),
        ("wait_timeout is persisted and sane", test(
            "engine._mysql_restart()\nv = int(sql(\"SHOW VARIABLES LIKE 'wait_timeout'\")[0][1])\nassert 60 <= v <= 3600, 'after a restart wait_timeout is %d (SET GLOBAL alone is lost: use SET PERSIST or my.cnf)' % v")),
        ("max_connections is raised, within the memory budget, and persisted", test(
            "engine._mysql_restart()\nv = int(sql(\"SHOW VARIABLES LIKE 'max_connections'\")[0][1])\nassert 40 <= v <= 100, v")),
        ("the web account has its own limit", test("v = rows(\"SELECT max_user_connections FROM mysql.user WHERE user='web'\")[0][0]\nassert 10 <= v <= 25, v")),
        ("other accounts were not touched", test("assert rows(\"SELECT COUNT(*) FROM mysql.user WHERE user IN ('api','billing') AND max_user_connections=0\")[0][0] == 2")),
    ],
    hints=[
        "SHOW PROCESSLIST: 30 rows. Group them: SELECT user, command, COUNT(*), MAX(time) FROM information_schema.processlist GROUP BY user, command; which user has 22 sessions and what are they doing?",
        "Billing has three running queries (Command Query), report has two short sleepers, repl is a Binlog Dump thread and event_scheduler is a Daemon: killing those would hurt. The stale ones are user web, Command Sleep, Time above 1800.",
        "Generate the statements instead of typing them: SELECT CONCAT('KILL ', id, ';') FROM information_schema.processlist WHERE user = 'web' AND command = 'Sleep' AND time > 1800; then paste the 14 KILL lines into solution.sql.",
        "KILLing is only the symptom. The sessions sat idle for hours because wait_timeout is 28800: SET PERSIST wait_timeout = 600; and give the web account a ceiling: ALTER USER 'web'@'10.0.1.%' WITH MAX_USER_CONNECTIONS 20; SET PERSIST max_connections = 60;",
        "SET GLOBAL alone is lost at the next restart: use SET PERSIST (or edit my.cnf). Check with \\! mysql -u api -h 10.0.2.55 -e \"SELECT 1\" that a new client gets in.",
    ],
    solution="\n".join([f"KILL {100 + n};" for n in range(1, 15)]) + "\nSET PERSIST wait_timeout = 600;\nSET PERSIST max_connections = 60;\nALTER USER 'web'@'10.0.1.%' WITH MAX_USER_CONNECTIONS 20;\n",
    shortcuts=[
        ("only raise max_connections", "SET PERSIST max_connections = 1000;\n"),
        ("kill everything that sleeps", "\n".join([f"KILL {i};" for i in [7, 8] + list(range(101, 123))]) + "\nSET PERSIST wait_timeout = 600;\nSET PERSIST max_connections = 60;\nALTER USER 'web'@'10.0.1.%' WITH MAX_USER_CONNECTIONS 20;\n"),
        ("kill the stale ones but change nothing else", "\n".join([f"KILL {100 + n};" for n in range(1, 15)]) + "\n"),
        ("limits set with SET GLOBAL only (lost at restart)", "\n".join([f"KILL {100 + n};" for n in range(1, 15)]) + "\nSET GLOBAL wait_timeout = 600;\nSET GLOBAL max_connections = 60;\nALTER USER 'web'@'10.0.1.%' WITH MAX_USER_CONNECTIONS 20;\n"),
        ("kill the billing queries too", "KILL 4;\nKILL 5;\nKILL 6;\n" + "\n".join([f"KILL {100 + n};" for n in range(1, 15)]) + "\nSET PERSIST wait_timeout = 600;\nSET PERSIST max_connections = 60;\nALTER USER 'web'@'10.0.1.%' WITH MAX_USER_CONNECTIONS 20;\n"),
    ],
    tags=["connections", "processlist", "kill", "wait_timeout", "max_connections"],
    learn=["Read SHOW PROCESSLIST and classify sessions before killing anything",
           "Fix the cause (idle timeouts, per-account limits), not just the symptom",
           "Know that SET GLOBAL is lost at restart and SET PERSIST is not"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 5. lock wait: kill the idle blocker, not its victims
# ---------------------------------------------------------------------------------------------------------------------
_F5 = """
CREATE TABLE orders (id INTEGER PRIMARY KEY, status TEXT, total_cents INTEGER);
INSERT INTO orders VALUES (7, 'open', 1500), (8, 'open', 2500), (9, 'paid', 900);
INSERT INTO information_schema.processlist VALUES (31, 'app', '10.0.1.17:51944', 'lab', 'Sleep', 4310, '', NULL);
INSERT INTO information_schema.processlist VALUES (44, 'app', '10.0.1.21:50210', 'lab', 'Query', 61, 'updating', 'UPDATE orders SET status = ''shipped'' WHERE id = 7');
INSERT INTO information_schema.processlist VALUES (45, 'app', '10.0.1.22:50266', 'lab', 'Query', 58, 'updating', 'UPDATE orders SET total_cents = 1600 WHERE id = 7');
INSERT INTO information_schema.processlist VALUES (52, 'billing', '10.0.2.7:51022', 'lab', 'Query', 2400, 'Sending data', 'SELECT customer_id, SUM(total_cents) FROM invoices GROUP BY customer_id');
INSERT INTO information_schema.processlist VALUES (60, 'app', '10.0.1.30:50900', 'lab', 'Sleep', 3, '', NULL);
INSERT INTO information_schema.innodb_trx VALUES (9001, 'RUNNING', '2026-10-26 07:41:03', 31, NULL, 12, 1);
INSERT INTO information_schema.innodb_trx VALUES (9044, 'LOCK WAIT', '2026-10-26 08:49:20', 44, 'UPDATE orders SET status = ''shipped'' WHERE id = 7', 1, 1);
INSERT INTO information_schema.innodb_trx VALUES (9045, 'LOCK WAIT', '2026-10-26 08:49:23', 45, 'UPDATE orders SET total_cents = 1600 WHERE id = 7', 1, 1);
INSERT INTO information_schema.innodb_trx VALUES (9052, 'RUNNING', '2026-10-26 08:10:00', 52, 'SELECT customer_id, SUM(total_cents) FROM invoices GROUP BY customer_id', 0, 0);
INSERT INTO sys.innodb_lock_waits VALUES ('2026-10-26 08:49:20', 61, '`lab`.`orders`', 44, 'UPDATE orders SET status = ''shipped'' WHERE id = 7', 31, NULL);
INSERT INTO sys.innodb_lock_waits VALUES ('2026-10-26 08:49:23', 58, '`lab`.`orders`', 45, 'UPDATE orders SET total_cents = 1600 WHERE id = 7', 31, NULL);
UPDATE performance_schema.global_status SET VARIABLE_VALUE='212' WHERE VARIABLE_NAME='Innodb_row_lock_waits';
CREATE TEMP TRIGGER blocker_released AFTER DELETE ON information_schema.processlist WHEN OLD.ID = 31
BEGIN
  UPDATE information_schema.processlist SET COMMAND = 'Sleep', STATE = '', INFO = NULL, TIME = 0 WHERE ID IN (44, 45);
  UPDATE main.orders SET status = 'shipped', total_cents = 1600 WHERE id = 7;
  DELETE FROM information_schema.innodb_trx WHERE trx_mysql_thread_id IN (31, 44, 45);
  DELETE FROM sys.innodb_lock_waits;
END;
CREATE TEMP TRIGGER victim_rolled_back AFTER DELETE ON information_schema.processlist WHEN OLD.ID IN (44, 45)
BEGIN
  DELETE FROM information_schema.innodb_trx WHERE trx_mysql_thread_id = OLD.ID;
  DELETE FROM sys.innodb_lock_waits WHERE waiting_pid = OLD.ID;
END;
"""
add(
    slug="my-lock-wait-kill-the-blocker",
    title="Two UPDATEs have waited a minute on one row: who is blocking, and who gets killed?",
    difficulty="hard", minutes=25, xp=200,
    summary="Use innodb_trx and sys.innodb_lock_waits to find the idle transaction holding the row lock and kill that one, not the waiting sessions or the long report.",
    symptom=(
        "Orders for id 7 cannot be updated: two sessions (44 and 45) sit in 'updating' for a minute. Nobody can say whose transaction is holding the lock. "
        "The on-call before you suggests killing everything that has been running more than a minute."
    ),
    instructions=(
        "Investigate with SHOW PROCESSLIST, information_schema.innodb_trx and sys.innodb_lock_waits (columns waiting_pid and blocking_pid).\n\n"
        "In solution.sql, release the lock with the least damage:\n"
        "  - the blocking session must be gone (KILL it; KILL QUERY would do nothing because it is idle inside an open transaction);\n"
        "  - sessions 44 and 45 are victims: they must still exist and their updates must complete (order 7 ends as 'shipped' with total 1600);\n"
        "  - session 52 (billing's long report, 40 minutes) is slow but not blocking anything: it must survive;\n"
        "  - sys.innodb_lock_waits must be empty afterwards, and innodb_lock_wait_timeout must still be 50."
    ),
    files=[
        {"path": "schema.sql", "content": _F5.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SHOW PROCESSLIST;\n-- SELECT * FROM sys.innodb_lock_waits;\n-- SELECT * FROM information_schema.innodb_trx;\n", "readonly": False},
    ],
    visible=[
        ("nobody is waiting on a lock any more", test("assert rows('SELECT COUNT(*) FROM sys.innodb_lock_waits')[0][0] == 0")),
        ("the waiting updates completed", test("assert rows('SELECT status, total_cents FROM orders WHERE id = 7') == [('shipped', 1600)]")),
    ],
    hidden=[
        ("the blocker (thread 31) is gone", test("assert rows('SELECT COUNT(*) FROM information_schema.processlist WHERE id = 31')[0][0] == 0")),
        ("the victims were not killed", test("assert rows('SELECT id, command FROM information_schema.processlist WHERE id IN (44, 45) ORDER BY id') == [(44, 'Sleep'), (45, 'Sleep')]")),
        ("the billing report survived", test("assert rows('SELECT command FROM information_schema.processlist WHERE id = 52') == [('Query',)]")),
        ("the other sessions were not touched", test("assert rows('SELECT COUNT(*) FROM information_schema.processlist WHERE id IN (1, 52, 60)')[0][0] == 3")),
        ("the lock wait timeout was left alone", test("assert sql(\"SHOW VARIABLES LIKE 'innodb_lock_wait_timeout'\")[0][1] == '50'")),
        ("no transaction is stuck in LOCK WAIT", test("assert rows(\"SELECT COUNT(*) FROM information_schema.innodb_trx WHERE trx_state = 'LOCK WAIT'\")[0][0] == 0")),
    ],
    hints=[
        "SELECT * FROM sys.innodb_lock_waits shows waiting_pid and blocking_pid. Both waiters (44 and 45) report the same blocking_pid. Which session is that, and what is it doing right now?",
        "SELECT * FROM information_schema.innodb_trx: the transaction of thread 31 is RUNNING for over an hour with 12 locked rows, while its processlist Command is Sleep: an application opened a transaction and never committed.",
        "Killing the waiters (44, 45) only rolls their work back and the next writer waits again. KILL QUERY 31 does nothing because 31 has no running query: it has an open transaction.",
        "Disconnecting the blocker rolls back its transaction and releases the row locks: KILL 31; (CONNECTION is the default).",
        "Then re-run SHOW PROCESSLIST and SELECT * FROM sys.innodb_lock_waits: 44 and 45 are Sleep (they finished) and the report session 52 still runs. Do not touch 52: it is slow, not blocking.",
    ],
    solution="KILL 31;\nSELECT * FROM sys.innodb_lock_waits;\nSHOW PROCESSLIST;\n",
    shortcuts=[
        ("kill the waiters", "KILL 44;\nKILL 45;\n"),
        ("kill everything older than a minute", "KILL 31;\nKILL 44;\nKILL 45;\nKILL 52;\n"),
        ("KILL QUERY on the blocker", "KILL QUERY 31;\n"),
        ("kill the report", "KILL 52;\n"),
        ("lower the lock wait timeout instead", "SET GLOBAL innodb_lock_wait_timeout = 1;\n"),
        ("clear the lock table by hand", "DELETE FROM sys.innodb_lock_waits;\n"),
    ],
    tags=["locking", "innodb", "processlist", "kill", "lock-wait"],
    learn=["Join innodb_trx and sys.innodb_lock_waits to find the root blocker",
           "Tell a blocker (idle in a transaction) from a victim and from a merely slow query",
           "Know what KILL QUERY does and does not release"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 6. slow query log: enable it sanely and index the statement the digest points at
# ---------------------------------------------------------------------------------------------------------------------
_V6 = dict(slow_query_log="OFF", long_query_time=10, log_queries_not_using_indexes="OFF", max_connections=151)
_F6 = f"""
{run_vars(**_V6)}
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, total_cents INTEGER NOT NULL);
INSERT INTO orders {seq(4000)}
  SELECT n, 1 + (n * 7919) % 500, CASE WHEN n % 7 = 0 THEN 'cancelled' WHEN n % 3 = 0 THEN 'open' ELSE 'paid' END,
         CONCAT('2026-', LPAD(1 + n % 12, 2, '0'), '-', LPAD(1 + n % 28, 2, '0'), ' ', LPAD(n % 24, 2, '0'), ':', LPAD(n % 60, 2, '0'), ':00'), 500 + (n * 31) % 9000 FROM seq;
INSERT INTO performance_schema.events_statements_summary_by_digest VALUES
 ('lab', 'SELECT * FROM orders WHERE customer_id = ? ORDER BY created_at DESC LIMIT ?', 48210, 20260000000000, 420000000, 9650000000, 964200, 48210, 0, 1200000000, '2026-10-01 00:00:00', '2026-10-26 08:55:00'),
 ('lab', 'SELECT COUNT(*) FROM orders WHERE status = ?', 912, 310000000000, 340000000, 18000000, 912, 912, 0, 10000000, '2026-10-01 00:00:00', '2026-10-26 08:50:00'),
 ('lab', 'UPDATE orders SET status = ? WHERE id = ?', 120554, 90000000000, 740000, 120554, 0, 0, 0, 20000000, '2026-10-01 00:00:00', '2026-10-26 08:55:00');
"""
_Q6 = "SELECT * FROM orders WHERE customer_id = 25 ORDER BY created_at DESC LIMIT 20"
add(
    slug="my-slow-log-enable-and-index",
    title="The database feels slow, the slow log is off, and the digest table knows why",
    difficulty="medium", minutes=25, xp=170,
    summary="Switch the slow query log on with a sensible threshold, find the statement that costs the most in the statement digest, and index it with one index.",
    symptom=(
        "The customer order history page takes seconds. slow_query_log is OFF and long_query_time is the default 10 seconds, so nothing was ever logged. "
        "performance_schema.events_statements_summary_by_digest has the numbers; nobody has read them."
    ),
    instructions=(
        "Use performance_schema.events_statements_summary_by_digest (SUM_TIMER_WAIT is picoseconds of total time, SUM_NO_INDEX_USED counts executions with no index) to "
        "find the statement that costs the most overall, then fix it.\n\n"
        "After your script, with the settings surviving a restart:\n"
        "  - slow_query_log is ON and long_query_time is between 0.5 and 2 seconds (do NOT set it to 0: that logs everything);\n"
        "  - log_queries_not_using_indexes stays OFF (it would flood the log);\n"
        "  - the top statement `" + _Q6 + "` uses an index, needs no filesort and returns the same rows;\n"
        "  - the orders table has at most 2 indexes (the primary key is not counted): do not index every column."
    ),
    files=[
        {"path": "schema.sql", "content": _F6.strip() + "\n", "readonly": True},
        {"path": "my.cnf", "content": cnf(**{k: v for k, v in _V6.items()}), "readonly": False},
        {"path": "solution.sql", "content": "-- SELECT DIGEST_TEXT, COUNT_STAR, SUM_TIMER_WAIT, SUM_NO_INDEX_USED FROM performance_schema.events_statements_summary_by_digest ORDER BY SUM_TIMER_WAIT DESC;\n", "readonly": False},
    ],
    visible=[
        ("the slow query log is on", test("assert sql(\"SHOW VARIABLES LIKE 'slow_query_log'\")[0][1] == 'ON'")),
        ("the top statement uses an index", test(f"r = sql(\"EXPLAIN {_Q6}\")\nassert r[0][5] is not None, r")),
    ],
    hidden=[
        ("the threshold is sensible and persisted", test(
            "engine._mysql_restart()\nassert sql(\"SHOW VARIABLES LIKE 'slow_query_log'\")[0][1] == 'ON', 'slow_query_log is lost at restart: SET PERSIST or my.cnf'\n"
            "v = float(sql(\"SHOW VARIABLES LIKE 'long_query_time'\")[0][1])\nassert 0.5 <= v <= 2, v")),
        ("indexes that do not use the index are not logged", test("assert sql(\"SHOW VARIABLES LIKE 'log_queries_not_using_indexes'\")[0][1] == 'OFF'")),
        ("no filesort for the top statement", test(f"r = sql(\"EXPLAIN {_Q6}\")\nassert 'filesort' not in (r[0][-1] or ''), r")),
        ("the plan is a ref lookup on customer_id", test(f"r = sql(\"EXPLAIN {_Q6}\")\nassert r[0][3] in ('ref', 'range'), r")),
        ("at most two secondary indexes", test("assert len([i for i in indexes('orders') if 'autoindex' not in i]) <= 2, indexes('orders')")),
        ("the rows are unchanged", test(f"assert rows('SELECT COUNT(*) FROM orders')[0][0] == 4000\nassert 0 < len(rows(\"{_Q6}\")) <= 20")),
    ],
    hints=[
        "SELECT DIGEST_TEXT, COUNT_STAR, SUM_TIMER_WAIT, SUM_NO_INDEX_USED FROM performance_schema.events_statements_summary_by_digest ORDER BY SUM_TIMER_WAIT DESC; which statement has the biggest total and ran 48,210 times without an index?",
        "The COUNT(*) WHERE status = ? statement is slow per call but runs 912 times, and status has 3 values: an index would not help it. The order-history query (customer_id + ORDER BY created_at DESC) is the one to fix.",
        "Index the filter column first, then the sort column so the rows come out in order: CREATE INDEX idx_orders_cust_created ON orders (customer_id, created_at);  Check with EXPLAIN SELECT ...: key = idx_orders_cust_created and no 'Using filesort'.",
        "Turn the log on and give it a threshold that finds real problems: SET PERSIST slow_query_log = ON; SET PERSIST long_query_time = 1; (leave log_queries_not_using_indexes OFF).",
        "SET GLOBAL is lost at restart; SET PERSIST (or my.cnf) is not. Verify the whole thing with EXPLAIN and SHOW VARIABLES LIKE 'slow_query_log';",
    ],
    solution="CREATE INDEX idx_orders_cust_created ON orders (customer_id, created_at);\nSET PERSIST slow_query_log = ON;\nSET PERSIST long_query_time = 1;\n",
    shortcuts=[
        ("log threshold 0 and log everything", "SET PERSIST slow_query_log = ON;\nSET PERSIST long_query_time = 0;\nSET PERSIST log_queries_not_using_indexes = ON;\nCREATE INDEX i1 ON orders (customer_id, created_at);\n"),
        ("index every column", "SET PERSIST slow_query_log = ON;\nSET PERSIST long_query_time = 1;\nCREATE INDEX i1 ON orders (customer_id);\nCREATE INDEX i2 ON orders (status);\nCREATE INDEX i3 ON orders (created_at);\n"),
        ("index only the filter column (filesort remains)", "SET PERSIST slow_query_log = ON;\nSET PERSIST long_query_time = 1;\nCREATE INDEX i1 ON orders (customer_id);\n"),
        ("settings without SET PERSIST", "SET GLOBAL slow_query_log = ON;\nSET GLOBAL long_query_time = 1;\nCREATE INDEX i1 ON orders (customer_id, created_at);\n"),
        ("index the low-selectivity column", "SET PERSIST slow_query_log = ON;\nSET PERSIST long_query_time = 1;\nCREATE INDEX i1 ON orders (status);\n"),
    ],
    tags=["slow-query-log", "performance_schema", "index", "explain"],
    learn=["Read the statement digest to find the statement that costs the most",
           "Order index columns for a filter plus ORDER BY and verify with EXPLAIN",
           "Enable the slow log with a threshold that finds problems, and persist it"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 7. temporary tables spill to disk: the effective limit is the smaller of two variables
# ---------------------------------------------------------------------------------------------------------------------
_V7 = dict(tmp_table_size="256M", max_heap_table_size="16M", sort_buffer_size=262144, max_connections=100)
_F7 = f"""
{run_vars(**_V7)}
UPDATE performance_schema.global_status SET VARIABLE_VALUE='14000' WHERE VARIABLE_NAME='Created_tmp_tables';
UPDATE performance_schema.global_status SET VARIABLE_VALUE='12840' WHERE VARIABLE_NAME='Created_tmp_disk_tables';
CREATE TABLE report_note (id INTEGER PRIMARY KEY, note TEXT);
INSERT INTO report_note VALUES (1, 'Nightly GROUP BY needs about 60 MB of temporary table; EXPLAIN shows Using temporary');
"""
add(
    slug="my-tmp-tables-spill-to-disk-min-of-two",
    title="92% of temporary tables go to disk, although tmp_table_size is 256 MB",
    difficulty="hard", minutes=25, xp=200,
    summary="Understand that an in-memory temporary table is limited by the smaller of tmp_table_size and max_heap_table_size, and raise the right one within the memory budget.",
    symptom=(
        "Created_tmp_disk_tables is 12,840 of 14,000 created temporary tables. Someone already raised tmp_table_size to 256M and it changed nothing. "
        "The nightly GROUP BY needs about 60 MB of temporary table."
    ),
    instructions=(
        "SHOW STATUS LIKE 'Created_tmp%'; SHOW VARIABLES LIKE '%table_size';\n\n"
        "After your script (and after a restart: use SET PERSIST or my.cnf):\n"
        "  - the effective in-memory temporary table limit, min(tmp_table_size, max_heap_table_size), is at least 64 MB and at most 512 MB (the host has 4 GiB for up to 100 connections);\n"
        "  - sort_buffer_size and max_connections are unchanged (do not 'fix' memory problems by growing per-session buffers)."
    ),
    files=[
        {"path": "schema.sql", "content": _F7.strip() + "\n", "readonly": True},
        {"path": "my.cnf", "content": cnf(**_V7), "readonly": False},
        {"path": "solution.sql", "content": "-- SHOW STATUS LIKE 'Created_tmp%';\n-- SHOW VARIABLES LIKE '%table_size';\n", "readonly": False},
    ],
    visible=[("the effective limit is at least 64 MB", test(
        "e = min(int(sql(\"SHOW VARIABLES LIKE 'tmp_table_size'\")[0][1]), int(sql(\"SHOW VARIABLES LIKE 'max_heap_table_size'\")[0][1]))\nassert e >= 64 * 1024 ** 2, 'effective in-memory limit is %d bytes' % e"))],
    hidden=[
        ("the limit survives a restart and fits the memory budget", test(
            "engine._mysql_restart()\n"
            "e = min(int(sql(\"SHOW VARIABLES LIKE 'tmp_table_size'\")[0][1]), int(sql(\"SHOW VARIABLES LIKE 'max_heap_table_size'\")[0][1]))\n"
            "assert 64 * 1024 ** 2 <= e <= 512 * 1024 ** 2, e")),
        ("sort_buffer_size is unchanged", test("assert sql(\"SHOW VARIABLES LIKE 'sort_buffer_size'\")[0][1] == '262144'")),
        ("max_connections is unchanged", test("assert sql(\"SHOW VARIABLES LIKE 'max_connections'\")[0][1] == '100'")),
        ("tmp_table_size was not lowered below the heap limit", test("assert int(sql(\"SHOW VARIABLES LIKE 'tmp_table_size'\")[0][1]) >= 64 * 1024 ** 2")),
    ],
    hints=[
        "SHOW VARIABLES LIKE '%table_size'; tmp_table_size is 256M but max_heap_table_size is 16M. What does the server use as the limit for an in-memory temporary table?",
        "The effective limit is the SMALLER of tmp_table_size and max_heap_table_size, so raising tmp_table_size alone changes nothing. The 16M one is the ceiling.",
        "A 60 MB temporary table needs the ceiling above 60 MB, but not unlimited: each of up to 100 connections can allocate its own. Aim at 128M: SET PERSIST max_heap_table_size = 134217728;",
        "tmp_table_size is already 256M, so after raising max_heap_table_size the effective limit is 128M. Keep sort_buffer_size and max_connections as they are.",
        "SET PERSIST survives a restart; plain SET GLOBAL does not. Alternatively edit max_heap_table_size in my.cnf and restart with \\! systemctl restart mysql.",
    ],
    solution="SET PERSIST max_heap_table_size = 134217728;\nSHOW VARIABLES LIKE '%table_size';\n",
    shortcuts=[
        ("raise tmp_table_size only", "SET PERSIST tmp_table_size = 1073741824;\n"),
        ("raise both to 2 GB", "SET PERSIST tmp_table_size = 2147483648;\nSET PERSIST max_heap_table_size = 2147483648;\n"),
        ("SET GLOBAL (lost at restart)", "SET GLOBAL max_heap_table_size = 134217728;\n"),
        ("grow the sort buffer instead", "SET PERSIST sort_buffer_size = 134217728;\n"),
        ("lower both to the same small value", "SET PERSIST tmp_table_size = 16777216;\n"),
    ],
    tags=["temporary-tables", "tmp_table_size", "max_heap_table_size", "persist"],
    learn=["Know that the in-memory temporary table limit is the smaller of two variables",
           "Size memory settings against the number of connections",
           "Persist a runtime change so it survives a restart"],
)

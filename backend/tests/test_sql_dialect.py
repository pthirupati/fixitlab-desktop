"""The MySQL / PostgreSQL dialect layer (apps/labs/sql_dialect.py): translation, the other engine's syntax being rejected with the
engine's own error text, administration statements acting on the modelled server, configuration files read at restart/reload,
connection checks, the write guard on the server's state tables, and the shell escape. Everything here is stdlib sqlite3."""
import sqlite3

from django.test import SimpleTestCase

from apps.labs import sql_dialect as sd


def engine(dialect, files=None, files0=None, lock=False):
    con = sqlite3.connect(":memory:", isolation_level=None)
    eng = sd.Engine(con, dialect, files or {}, files0)
    if lock:
        eng.lock()
    return con, eng


def run(eng, src):
    """Execute a script; returns a list of ('ok', result) / ('err', message) per statement."""
    out = []
    for st in sd.split_statements(src, eng.dialect):
        try:
            out.append(("ok", eng.execute(st)))
        except sd.SqlError as exc:
            out.append(("err", exc.message))
    return out


def rows(eng, stmt):
    return eng.execute(sd.Stmt(stmt))["rows"]


class SplitterTests(SimpleTestCase):
    def test_semicolons_inside_strings_comments_and_trigger_bodies_do_not_split(self):
        src = "SELECT 'a;b'; -- x; y\nCREATE TRIGGER t AFTER INSERT ON x BEGIN SELECT 1; SELECT 2; END;\nSELECT 3;"
        texts = [s.text for s in sd.split_statements(src, "mysql")]
        self.assertEqual(len(texts), 3)
        self.assertIn("CREATE TRIGGER", texts[1])
        self.assertTrue(texts[1].endswith("END"))

    def test_mysql_backslash_g_and_shell_escape_and_psql_meta(self):
        my = sd.split_statements("SHOW REPLICA STATUS\\G\n\\! tail -n 3 /var/log/mysql/error.log\nSELECT 1;", "mysql")
        self.assertTrue(my[0].vertical and my[1].meta and not my[2].meta)
        pg = sd.split_statements("\\dt\nSELECT 1;\n\\! ls", "postgresql")
        self.assertTrue(pg[0].meta and not pg[1].meta and pg[2].meta)


class MysqlDialectTests(SimpleTestCase):
    def test_create_table_translation_describe_and_length_triggers(self):
        _, e = engine("mysql")
        res = run(e, "CREATE TABLE u (id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY, name VARCHAR(5) NOT NULL, st ENUM('a','b') DEFAULT 'a', KEY idx_name (name), UNIQUE KEY uq (st)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;\n"
                      "INSERT INTO u (name) VALUES ('bob');\nINSERT INTO u (name) VALUES ('toolong');")
        self.assertEqual([r[0] for r in res], ["ok", "ok", "err"])
        self.assertTrue(res[2][1].startswith("ERROR 1406 (22001): Data too long for column 'name'"))
        d = rows(e, "DESCRIBE u")
        self.assertEqual(d[0][:4], ["id", "int unsigned", "NO", "PRI"])
        self.assertEqual(d[1][1], "varchar(5)")
        self.assertEqual(sorted(r[2] for r in rows(e, "SHOW INDEX FROM u")), ["PRIMARY", "idx_name", "uq"])

    def test_postgresql_and_sqlite_syntax_is_rejected_with_mysql_errors(self):
        _, e = engine("mysql")
        for stmt in ("SELECT x::int FROM t", "SELECT 1 FROM t WHERE a ILIKE 'x'", "INSERT INTO t VALUES (1) RETURNING id", "PRAGMA journal_mode"):
            kind, msg = run(e, stmt + ";")[0]
            self.assertEqual(kind, "err", stmt)
            self.assertTrue(msg.startswith("ERROR 1064 (42000): You have an error in your SQL syntax"), (stmt, msg))
        kind, msg = run(e, "SELECT strftime('%Y', 'now');")[0]
        self.assertEqual(msg, "ERROR 1305 (42000): FUNCTION lab.strftime does not exist")

    def test_errors_are_translated_to_mysql_error_codes(self):
        _, e = engine("mysql")
        run(e, "CREATE TABLE t (id INT PRIMARY KEY, n INT NOT NULL);")
        self.assertTrue(run(e, "SELECT * FROM nope;")[0][1].startswith("ERROR 1146 (42S02): Table 'lab.nope'"))
        self.assertTrue(run(e, "SELECT zzz FROM t;")[0][1].startswith("ERROR 1054 (42S22): Unknown column 'zzz'"))
        run(e, "INSERT INTO t VALUES (1, 1);")
        self.assertTrue(run(e, "INSERT INTO t VALUES (1, 2);")[0][1].startswith("ERROR 1062 (23000): Duplicate entry"))
        self.assertTrue(run(e, "INSERT INTO t VALUES (2, NULL);")[0][1].startswith("ERROR 1048 (23000): Column 'n' cannot be null"))
        self.assertTrue(run(e, "SELCT 1;")[0][1].startswith("ERROR 1064 (42000)"))

    def test_upsert_functions_and_variables(self):
        _, e = engine("mysql")
        run(e, "CREATE TABLE p (sku VARCHAR(5) PRIMARY KEY, price INT);\nINSERT INTO p VALUES ('A', 1);")
        run(e, "INSERT INTO p VALUES ('A', 9) ON DUPLICATE KEY UPDATE price = VALUES(price);")
        self.assertEqual(rows(e, "SELECT price FROM p"), [[9]])
        self.assertEqual(rows(e, "SELECT CONCAT('a', 1), IFNULL(NULL, 'x'), IF(1 > 0, 'y', 'n'), DATE_FORMAT('2026-05-01 10:30:00', '%Y/%m/%d %H:%i')")[0],
                         ["a1", "x", "y", "2026/05/01 10:30"])
        self.assertEqual(rows(e, "SELECT @@global.max_connections")[0][0], 151)
        run(e, "SET @x = 5;")
        self.assertEqual(rows(e, "SELECT @x + 1")[0][0], 6)

    def test_set_global_rules_readonly_unknown_clamp_and_persist(self):
        _, e = engine("mysql")
        res = run(e, "SET GLOBAL log_bin = ON;\nSET GLOBAL nosuch = 1;\nSET GLOBAL max_connections = 0;\nSET PERSIST_ONLY log_bin = ON;")
        self.assertEqual(res[0][1], "ERROR 1238 (HY000): Variable 'log_bin' is a read only variable")
        self.assertEqual(res[1][1], "ERROR 1193 (HY000): Unknown system variable 'nosuch'")
        self.assertEqual(rows(e, "SHOW VARIABLES LIKE 'max_connections'"), [["max_connections", "1"]])
        self.assertEqual(rows(e, "SHOW WARNINGS")[0][:2], ["Warning", 1292])
        run(e, "SET PERSIST max_connections = 500;")
        self.assertEqual(rows(e, "SHOW VARIABLES LIKE 'max_connections'")[0][1], "500")
        ok, _ = e._mysql_restart()
        self.assertTrue(ok)
        self.assertEqual(rows(e, "SHOW VARIABLES LIKE 'max_connections'")[0][1], "500", "SET PERSIST survives a restart")
        run(e, "SET GLOBAL wait_timeout = 10;")
        e._mysql_restart()
        self.assertEqual(rows(e, "SHOW VARIABLES LIKE 'wait_timeout'")[0][1], "28800", "a plain SET GLOBAL does not")

    def test_gtid_rules(self):
        _, e = engine("mysql")
        run(e, "SET GLOBAL gtid_mode = OFF_PERMISSIVE;")
        self.assertTrue(run(e, "SET GLOBAL gtid_mode = ON;")[0][1].startswith("ERROR 3111"))
        run(e, "SET GLOBAL gtid_mode = ON_PERMISSIVE;\nSET GLOBAL gtid_mode = ON;")
        self.assertTrue(run(e, "SET GLOBAL sql_replica_skip_counter = 1;")[0][1].startswith("ERROR 1858"))

    def test_processlist_kill_and_connect_checks(self):
        _, e = engine("mysql")
        e.con.execute("INSERT INTO information_schema.processlist VALUES (7, 'app', '10.0.1.2:5000', 'lab', 'Sleep', 900, '', NULL)")
        self.assertEqual(len(rows(e, "SHOW PROCESSLIST")), 2)
        self.assertEqual(run(e, "KILL 99;")[0][1], "ERROR 1094 (HY000): Unknown thread id: 99")
        run(e, "KILL 7;")
        self.assertEqual(len(rows(e, "SHOW PROCESSLIST")), 1)
        run(e, "CREATE USER 'app'@'10.0.%' IDENTIFIED BY 'x';\nCREATE USER 'app'@'10.0.1.%' IDENTIFIED BY 'x';\nCREATE USER 'locked'@'%' IDENTIFIED BY 'x';\nALTER USER 'locked'@'%' ACCOUNT LOCK;")
        ok, msg = e.connect_check("app", "lab", "10.0.1.9")
        self.assertTrue(ok and "'10.0.1.%'" in msg, "the most specific host pattern is matched first")
        self.assertEqual(e.connect_check("locked", "lab", "1.2.3.4")[1], "ERROR 3118 (HY000): Access denied for user 'locked'@'1.2.3.4'. Account is locked.")
        self.assertTrue(e.connect_check("ghost", "lab", "1.2.3.4")[1].startswith("ERROR 1045 (28000)"))

    def test_grants_revoke_and_show_grants(self):
        _, e = engine("mysql")
        run(e, "CREATE USER 'r'@'%' IDENTIFIED BY 'x';\nGRANT ALL PRIVILEGES ON *.* TO 'r'@'%' WITH GRANT OPTION;")
        run(e, "REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'r'@'%';\nGRANT SELECT ON lab.* TO 'r'@'%';")
        g = [r[0] for r in rows(e, "SHOW GRANTS FOR 'r'@'%'")]
        self.assertEqual(g, ["GRANT USAGE ON *.* TO `r`@`%`", "GRANT SELECT ON `lab`.* TO `r`@`%`"])
        self.assertTrue(run(e, "GRANT SELECT ON lab.* TO 'ghost'@'%';")[0][1].startswith("ERROR 1410"))

    def test_replica_commands_and_change_source_rules(self):
        _, e = engine("mysql")
        e.con.execute("INSERT INTO __lab.replica_status (Replica_IO_Running, Replica_SQL_Running) VALUES ('Yes', 'Yes')")
        self.assertTrue(run(e, "CHANGE REPLICATION SOURCE TO SOURCE_HOST = 'h';")[0][1].startswith("ERROR 3081"))
        run(e, "STOP REPLICA;")
        self.assertTrue(run(e, "CHANGE REPLICATION SOURCE TO SOURCE_AUTO_POSITION = 1, SOURCE_LOG_FILE = 'f';")[0][1].startswith("ERROR 1776"))
        run(e, "CHANGE REPLICATION SOURCE TO SOURCE_HOST = 'h', SOURCE_USER = 'repl', SOURCE_AUTO_POSITION = 1;")
        r = e.con.execute("SELECT Source_Host, Source_User, Auto_Position, Replica_IO_Running FROM __lab.replica_status").fetchone()
        self.assertEqual(tuple(r), ("h", "repl", 1, "No"))

    def test_explain_is_mapped_to_mysql_columns(self):
        _, e = engine("mysql")
        run(e, "CREATE TABLE t (id INT PRIMARY KEY, a INT, b INT, KEY ia (a));")
        plan = e.execute(sd.Stmt("EXPLAIN SELECT * FROM t WHERE a = 1"))
        self.assertEqual(plan["columns"][:6], ["id", "select_type", "table", "type", "possible_keys", "key"])
        self.assertEqual((plan["rows"][0][3], plan["rows"][0][5]), ("ref", "ia"))
        full = e.execute(sd.Stmt("EXPLAIN SELECT * FROM t WHERE b = 1 ORDER BY a + 1"))
        self.assertEqual(full["rows"][0][3], "ALL")
        self.assertIn("filesort", full["rows"][0][-1])

    def test_utf8mb3_rejects_emoji_until_converted(self):
        _, e = engine("mysql")
        run(e, "CREATE TABLE r (id INT AUTO_INCREMENT PRIMARY KEY, body VARCHAR(20) CHARACTER SET utf8mb3) DEFAULT CHARSET=utf8mb3;")
        self.assertTrue(run(e, "INSERT INTO r (body) VALUES ('hi \U0001F600');")[0][1].startswith("ERROR 1366"))
        run(e, "ALTER TABLE r CONVERT TO CHARACTER SET utf8mb4;")
        self.assertEqual(run(e, "INSERT INTO r (body) VALUES ('hi \U0001F600');")[0][0], "ok")
        self.assertTrue(run(e, "INSERT INTO r (body) VALUES ('" + "x" * 30 + "');")[0][1].startswith("ERROR 1406"), "the length limit survives the conversion")

    def test_super_read_only_blocks_writes_from_the_learner_only(self):
        _, e = engine("mysql")
        run(e, "CREATE TABLE t (a INT);")
        e.lock()
        run(e, "SET GLOBAL super_read_only = ON;")
        self.assertEqual(rows(e, "SHOW VARIABLES LIKE 'read_only'")[0][1], "ON", "super_read_only turns read_only on")
        self.assertTrue(run(e, "INSERT INTO t VALUES (1);")[0][1].startswith("ERROR 1290"))
        run(e, "SET GLOBAL read_only = OFF;")
        self.assertEqual(run(e, "INSERT INTO t VALUES (1);")[0][0], "ok")


class WriteGuardTests(SimpleTestCase):
    def test_the_learner_cannot_write_the_servers_state_tables_but_the_fixture_can(self):
        _, e = engine("mysql")
        e.con.execute("INSERT INTO information_schema.processlist VALUES (9, 'x', 'h', NULL, 'Sleep', 1, '', NULL)")
        e.lock()
        for stmt in ("UPDATE performance_schema.global_variables SET VARIABLE_VALUE = '5' WHERE VARIABLE_NAME = 'max_connections'",
                     "DELETE FROM information_schema.processlist", "INSERT INTO mysql.user (Host, User) VALUES ('%', 'x')", "DROP TABLE information_schema.processlist"):
            kind, msg = run(e, stmt + ";")[0]
            self.assertEqual(kind, "err", stmt)
            self.assertTrue(msg.startswith("ERROR 1142 (42000)"), (stmt, msg))
        self.assertEqual(run(e, "ATTACH DATABASE '/tmp/x.db' AS evil;")[0][0], "err")
        run(e, "CREATE TABLE mine (a INT);\nINSERT INTO mine VALUES (1);")
        self.assertEqual(rows(e, "SELECT * FROM mine"), [[1]])

    def test_triggers_may_write_state_tables(self):
        _, e = engine("mysql")
        e.con.execute("INSERT INTO information_schema.processlist VALUES (31, 'a', 'h', NULL, 'Sleep', 1, '', NULL), (44, 'b', 'h', NULL, 'Query', 1, 'updating', 'x')")
        e.con.execute("CREATE TEMP TRIGGER rel AFTER DELETE ON information_schema.processlist WHEN OLD.ID = 31 BEGIN UPDATE information_schema.processlist SET COMMAND = 'Sleep' WHERE ID = 44; END")
        e.lock()
        run(e, "KILL 31;")
        self.assertEqual(rows(e, "SELECT command FROM information_schema.processlist WHERE id = 44"), [["Sleep"]])


class MysqlConfigAndShellTests(SimpleTestCase):
    def test_restart_applies_my_cnf_and_a_typo_takes_the_server_down(self):
        _, e = engine("mysql", {"my.cnf": "[mysqld]\nlog-bin = mysql-bin\nmax_connections = 400\n"})
        self.assertEqual(rows(e, "SHOW VARIABLES LIKE 'log_bin'")[0][1], "OFF")
        out = run(e, "\\! systemctl restart mysql\nSHOW VARIABLES LIKE 'log_bin';\nSHOW VARIABLES LIKE 'max_connections';")
        self.assertEqual([r[0] for r in out], ["ok", "ok", "ok"])
        self.assertEqual((out[1][1]["rows"][0][1], out[2][1]["rows"][0][1]), ("ON", "400"))
        _, bad = engine("mysql", {"my.cnf": "[mysqld]\ninnodb_buffer_pool_sze = 512M\n"})
        res = run(bad, "\\! systemctl restart mysql\nSELECT 1;\n\\! tail -n 5 /var/log/mysql/error.log\n\\! systemctl is-active mysql")
        self.assertIn("failed", res[0][1]["output"])
        self.assertEqual(res[1][1], "ERROR 2002 (HY000): Can't connect to local MySQL server through socket '/var/run/mysqld/mysqld.sock' (2)")
        self.assertIn("unknown variable 'innodb_buffer_pool_sze=512M'", res[2][1]["output"])
        self.assertEqual(res[3][1]["output"], "inactive")

    def test_a_buffer_pool_larger_than_the_host_fails_to_start(self):
        _, e = engine("mysql", {"my.cnf": "[mysqld]\ninnodb_buffer_pool_size = 6G\n"})
        res = run(e, "\\! systemctl restart mysql\n\\! tail -n 3 /var/log/mysql/error.log")
        self.assertIn("Cannot allocate memory for the buffer pool", res[1][1]["output"])

    def test_fixture_directives_start_the_lab_down_with_log_lines(self):
        _, e = engine("mysql")
        run(e, "LAB LOG 'line one';\nLAB SERVER DOWN;")
        self.assertTrue(e.down)
        e.lock()
        self.assertIn("line one", run(e, "\\! tail -n 2 /var/log/mysql/error.log")[0][1]["output"])
        self.assertEqual(run(e, "LAB SERVER DOWN;")[0][0], "err", "directives are fixture-only")

    def test_mysql_client_shell_checks_the_account(self):
        _, e = engine("mysql")
        run(e, "CREATE USER 'app'@'10.0.1.%' IDENTIFIED BY 'x';")
        ok = run(e, "\\! mysql -u app -h 10.0.1.9 -e \"SELECT 1\"")[0][1]
        self.assertIn("rows", ok)
        denied = run(e, "\\! mysql -u app -h 192.168.0.1 -e \"SELECT 1\"")[0][1]
        self.assertTrue(denied["output"].startswith("ERROR 1045"))


class PostgresDialectTests(SimpleTestCase):
    def test_translation_casts_serial_ilike_string_agg_and_error_text(self):
        _, e = engine("postgresql")
        res = run(e, "CREATE TABLE u (id SERIAL PRIMARY KEY, name TEXT NOT NULL UNIQUE, score NUMERIC(10,2));\n"
                     "INSERT INTO u (name, score) VALUES ('Bob', '12.5'::numeric), ('alice', 3);\n"
                     "SELECT name::text, score::int FROM u WHERE name ILIKE 'b%';\nSELECT string_agg(name, ',') FROM u;\nSELECT 1/0;")
        self.assertEqual([r[0] for r in res], ["ok", "ok", "ok", "ok", "err"])
        self.assertEqual(res[1][1]["tag"], "INSERT 0 2")
        self.assertEqual(res[2][1]["rows"], [["Bob", 12]])
        self.assertEqual(res[4][1], "ERROR:  division by zero")
        for stmt, near in (("SELECT `x` FROM u;", "`"), ("SELECT IFNULL(1, 2);", None), ("INSERT IGNORE INTO u VALUES (1);", None), ("SHOW TABLES;", "SHOW")):
            kind, msg = run(e, stmt)[0]
            self.assertEqual(kind, "err", stmt)
            self.assertTrue(msg.startswith("ERROR:  "), (stmt, msg))
        self.assertTrue(run(e, "SELECT * FROM nope;")[0][1] == 'ERROR:  relation "nope" does not exist')
        self.assertTrue(run(e, "INSERT INTO u (name) VALUES ('Bob');")[0][1].startswith("ERROR:  duplicate key value violates unique constraint"))

    def test_interval_arithmetic_is_translated(self):
        _, e = engine("postgresql")
        e.con.execute("CREATE TABLE t (id INTEGER, ts TEXT)")
        e.con.execute("INSERT INTO t VALUES (1, datetime('now', '-3 hours')), (2, datetime('now', '-30 seconds'))")
        self.assertEqual(rows(e, "SELECT id FROM t WHERE now() - ts > interval '1 hour'"), [[1]])
        self.assertEqual(rows(e, "SELECT COUNT(*) FROM t WHERE ts < now() - interval '1 minute'"), [[1]])

    def test_settings_context_units_reload_and_restart(self):
        _, e = engine("postgresql", {"postgresql.conf": "max_connections = 250\nwork_mem = 8MB\nshared_buffers = 256MB\n"})
        self.assertEqual(rows(e, "SHOW work_mem")[0][0], "4MB")
        run(e, "SET work_mem = '64MB';")
        self.assertEqual(rows(e, "SHOW work_mem")[0][0], "64MB")
        self.assertEqual(run(e, "SET max_connections = 5;")[0][1], 'ERROR:  parameter "max_connections" cannot be changed without restarting the server')
        run(e, "SELECT pg_reload_conf();")
        self.assertEqual(rows(e, "SELECT setting, pending_restart FROM pg_settings WHERE name = 'max_connections'")[0], ["100", 1])
        self.assertEqual(rows(e, "SELECT setting FROM pg_settings WHERE name = 'work_mem'")[0][0], "8192")
        run(e, "\\! systemctl restart postgresql")
        self.assertEqual(rows(e, "SHOW max_connections")[0][0], "250")
        self.assertEqual(rows(e, "SELECT pending_restart FROM pg_settings WHERE name = 'max_connections'")[0][0], 0)
        self.assertTrue(run(e, "SET work_mem = '10XB';")[0][1].startswith("ERROR:  invalid value for parameter"))

    def test_start_failures_wal_level_typo_and_memory(self):
        for conf, text in (("wal_level = minimal\nmax_wal_senders = 5\n", 'requires "wal_level" to be "replica" or "logical"'),
                           ("shared_bufers = 1GB\n", 'unrecognized configuration parameter "shared_bufers"'),
                           ("shared_buffers = 6GB\n", "could not map anonymous shared memory")):
            _, e = engine("postgresql", {"postgresql.conf": conf})
            res = run(e, "\\! systemctl restart postgresql\nSELECT 1;\n\\! tail -n 4 /var/log/postgresql/postgresql-16-main.log")
            self.assertTrue(res[1][1].startswith("psql: error: connection to server on socket"))
            self.assertIn(text, res[2][1]["output"])

    def test_pg_hba_first_match_wins_and_reload_keeps_old_rules_on_error(self):
        old = "local all all peer\nhost all all 10.0.0.0/8 reject\nhost appdb app 10.0.5.0/24 scram-sha-256\n"
        new = "local all all peer\nhost appdb app 10.0.5.0/24 scram-sha-256\nhost all all 10.0.0.0/8 reject\n"
        _, e = engine("postgresql", {"pg_hba.conf": new}, {"pg_hba.conf": old})
        run(e, "CREATE ROLE app LOGIN;")
        self.assertIn("rejects connection", e.connect_check("app", "appdb", "10.0.5.7")[1])
        run(e, "SELECT pg_reload_conf();")
        self.assertEqual(e.connect_check("app", "appdb", "10.0.5.7"), (True, ""))
        self.assertFalse(e.connect_check("app", "appdb", "10.0.9.9")[0])
        e.files["pg_hba.conf"] = "local all all peer\nhost appdb app 10.0.5.0/24 scram256\n"
        run(e, "SELECT pg_reload_conf();")
        self.assertEqual(e.connect_check("app", "appdb", "10.0.5.7"), (True, ""), "a file with errors is not loaded")
        self.assertEqual(rows(e, "SELECT error FROM pg_hba_file_rules")[1][0], 'invalid authentication method "scram256"')
        self.assertEqual(e.connect_check("app", "appdb", "192.0.2.1")[1], 'FATAL:  no pg_hba.conf entry for host "192.0.2.1", user "app", database "appdb", no encryption')

    def test_role_connection_limits_valid_until_and_slot_limits(self):
        _, e = engine("postgresql", {"pg_hba.conf": "host all all 10.0.0.0/8 scram-sha-256\n"})
        run(e, "CREATE ROLE app LOGIN CONNECTION LIMIT 1 VALID UNTIL '2030-01-01';\nCREATE ROLE old LOGIN VALID UNTIL '2020-01-01';\nCREATE ROLE nolog;")
        e.con.execute("INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, state) VALUES ('lab', 11, 'app', 'idle')")
        self.assertEqual(e.connect_check("app", "lab", "10.0.0.1")[1], 'FATAL:  too many connections for role "app"')
        self.assertEqual(e.connect_check("old", "lab", "10.0.0.1")[1], 'FATAL:  password authentication failed for user "old"')
        self.assertEqual(e.connect_check("nolog", "lab", "10.0.0.1")[1], 'FATAL:  role "nolog" is not permitted to log in')
        run(e, "ALTER ROLE app CONNECTION LIMIT 5;\nALTER ROLE old VALID UNTIL 'infinity';")
        self.assertTrue(e.connect_check("app", "lab", "10.0.0.1")[0] and e.connect_check("old", "lab", "10.0.0.1")[0])
        e.con.execute("UPDATE pg_catalog.pg_settings SET setting = '2' WHERE name = 'max_connections'")
        e.con.execute("UPDATE pg_catalog.pg_settings SET setting = '0' WHERE name = 'superuser_reserved_connections'")
        e.con.execute("INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, state) VALUES ('lab', 12, 'x', 'idle')")
        self.assertEqual(e.connect_check("app", "lab", "10.0.0.1")[1], "FATAL:  sorry, too many clients already")

    def test_vacuum_cannot_remove_what_an_old_snapshot_pins_and_terminate_backend(self):
        _, e = engine("postgresql")
        e.con.execute("INSERT INTO pg_catalog.pg_stat_user_tables (relname, n_live_tup, n_dead_tup) VALUES ('t', 10, 500)")
        e.con.execute("INSERT INTO __lab.dead_xid VALUES ('t', 600)")
        e.con.execute("INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, state, backend_xmin) VALUES ('lab', 77, 'app', 'idle in transaction', 100)")
        e.con.execute("CREATE TABLE t (a)")
        res = e.execute(sd.Stmt("VACUUM t"))
        self.assertIn("cannot be removed yet", res["notices"][0])
        self.assertEqual(rows(e, "SELECT n_dead_tup FROM pg_stat_user_tables"), [[500]])
        self.assertEqual(rows(e, "SELECT pg_cancel_backend(77)")[0][0], 1)
        self.assertEqual(rows(e, "SELECT COUNT(*) FROM pg_stat_activity WHERE pid = 77"), [[1]], "cancel does nothing to an idle-in-transaction session")
        self.assertEqual(rows(e, "SELECT pg_terminate_backend(77)")[0][0], 1)
        e.execute(sd.Stmt("VACUUM t"))
        self.assertEqual(rows(e, "SELECT n_dead_tup FROM pg_stat_user_tables"), [[0]])

    def test_lock_conflicts_and_blocking_chain(self):
        _, e = engine("postgresql")
        for pid, mode, granted in ((77, "AccessShareLock", 1), (81, "AccessExclusiveLock", 0), (90, "AccessShareLock", 0), (91, "AccessShareLock", 0)):
            e.con.execute("INSERT INTO pg_catalog.pg_locks (locktype, relation, pid, mode, granted) VALUES ('relation', 'orders', ?, ?, ?)", (pid, mode, granted))
        self.assertEqual(rows(e, "SELECT pg_blocking_pids(81)"), [["{77}"]])
        self.assertEqual(rows(e, "SELECT pg_blocking_pids(90)"), [["{81}"]], "a reader queues behind the waiting ALTER, not behind the idle reader")
        self.assertEqual(rows(e, "SELECT pg_blocking_pids(77)"), [["{}"]])

    def test_table_privileges_are_enforced_for_non_superuser_roles(self):
        _, e = engine("postgresql")
        run(e, "CREATE TABLE payroll (id INTEGER);\nCREATE TABLE orders (id INTEGER);\nCREATE ROLE app LOGIN;\nCREATE ROLE reporting LOGIN;\nGRANT SELECT ON orders TO reporting;\nGRANT SELECT ON payroll TO PUBLIC;")
        e.lock()
        run(e, "SET ROLE reporting;")
        self.assertEqual(run(e, "SELECT * FROM orders;")[0][0], "ok")
        self.assertEqual(run(e, "INSERT INTO orders VALUES (1);")[0][1], "ERROR:  permission denied for table orders")
        self.assertEqual(run(e, "SELECT * FROM payroll;")[0][0], "ok", "PUBLIC grant")
        run(e, "RESET ROLE;\nREVOKE ALL ON payroll FROM PUBLIC;\nSET ROLE app;")
        self.assertEqual(run(e, "SELECT * FROM payroll;")[0][1], "ERROR:  permission denied for table payroll")
        run(e, "RESET ROLE;\nALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO reporting;\nCREATE TABLE audit (id INTEGER);\nSET ROLE reporting;")
        self.assertEqual(run(e, "SELECT * FROM audit;")[0][0], "ok")
        run(e, "RESET ROLE;\nSET ROLE app;")
        self.assertEqual(run(e, "SELECT * FROM audit;")[0][1], "ERROR:  permission denied for table audit")

    def test_concurrent_index_rules_and_pg_index_validity(self):
        _, e = engine("postgresql")
        run(e, "CREATE TABLE o (id INTEGER PRIMARY KEY, c INTEGER);\nCREATE INDEX i_tmp ON o (c);")
        e.con.execute("INSERT INTO __lab.invalid_idx VALUES ('i_tmp')")
        self.assertEqual(rows(e, "SELECT indexname FROM pg_index WHERE NOT indisvalid"), [["i_tmp"]])
        res = run(e, "BEGIN;\nCREATE INDEX CONCURRENTLY i ON o (c);\nROLLBACK;")
        self.assertEqual(res[1][1], "ERROR:  CREATE INDEX CONCURRENTLY cannot run inside a transaction block")
        run(e, "DROP INDEX CONCURRENTLY i_tmp;\nCREATE INDEX CONCURRENTLY i ON o (c);")
        self.assertEqual(rows(e, "SELECT COUNT(*) FROM pg_index WHERE NOT indisvalid"), [[0]])
        self.assertTrue(any("CREATE INDEX CONCURRENTLY" in h for h in e.history))

    def test_extensions_preload_and_psql_meta(self):
        _, e = engine("postgresql")
        self.assertTrue(run(e, "CREATE EXTENSION nosuch;")[0][1].startswith("ERROR:  could not open extension control file"))
        e.lock()
        self.assertTrue(run(e, "SELECT * FROM pg_stat_statements;")[0][1].startswith('ERROR:  relation "pg_stat_statements" does not exist'))
        run(e, "CREATE EXTENSION pg_stat_statements;")
        self.assertEqual(run(e, "SELECT * FROM pg_stat_statements;")[0][1], 'ERROR:  pg_stat_statements must be loaded via "shared_preload_libraries"')
        run(e, "CREATE TABLE t (a INTEGER);")
        meta = run(e, "\\dt\n\\d t\n\\du\n\\conninfo")
        self.assertEqual(meta[0][1]["rows"][0][:2], ["public", "t"])
        self.assertEqual(meta[1][1]["rows"][0][0], "a")
        self.assertEqual(meta[2][1]["rows"][0][0], "postgres")

    def test_standby_promotion_logical_slots_and_archiver(self):
        _, e = engine("postgresql")
        e.con.execute("UPDATE __lab.server_state SET v = 't' WHERE k = 'in_recovery'")
        e.con.execute("INSERT INTO __lab.server_state VALUES ('replay_paused', 't'), ('receive_lsn', '0/5000000'), ('replay_lsn', '0/3A00000')")
        self.assertEqual(rows(e, "SELECT pg_promote()")[0][0], 0, "a paused standby does not promote")
        rows(e, "SELECT pg_wal_replay_resume()")
        self.assertEqual(e._state("replay_lsn"), "0/5000000")
        self.assertEqual(rows(e, "SELECT pg_promote()")[0][0], 1)
        self.assertEqual(e._state("in_recovery"), "f")
        self.assertTrue(run(e, "SELECT pg_wal_replay_resume();")[0][1].startswith("ERROR:  recovery is not in progress"))
        self.assertTrue(run(e, "SELECT pg_create_logical_replication_slot('d', 'pgoutput');")[0][1].startswith('ERROR:  logical decoding requires "wal_level"'))
        e.con.execute("UPDATE pg_catalog.pg_settings SET setting = 'logical' WHERE name = 'wal_level'")
        self.assertEqual(run(e, "SELECT pg_create_logical_replication_slot('d', 'pgoutput');")[0][0], "ok")
        e.con.execute("INSERT INTO pg_catalog.pg_replication_slots (slot_name, active, active_pid) VALUES ('busy', 1, 5)")
        self.assertEqual(run(e, "SELECT pg_drop_replication_slot('busy');")[0][1], 'ERROR:  replication slot "busy" is active for PID 5')

    def test_role_settings_apply_on_connect(self):
        _, e = engine("postgresql")
        run(e, "CREATE ROLE reporting LOGIN;\nALTER ROLE reporting SET work_mem = '128MB';")
        self.assertEqual(rows(e, "SHOW work_mem")[0][0], "4MB")
        run(e, "\\c lab reporting")
        self.assertEqual(rows(e, "SHOW work_mem")[0][0], "128MB")
        run(e, "\\c lab postgres")
        self.assertEqual(rows(e, "SHOW work_mem")[0][0], "4MB")

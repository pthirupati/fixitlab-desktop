"""MySQL administration labs, part 2 (accounts, binary logs, character sets, replica setup and failover, EXPLAIN).
See database_specs_mysql_ops.py for how the dialect layer models the server."""
from database_lab_common import seq, test
from database_specs_mysql_ops import ENGINE_OPS, LIMITS_OPS, cnf, run_vars  # noqa: F401  (re-used helpers)

TECH = "mysql"
LABS = []


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE_OPS)
    kw.setdefault("dialect", "mysql")
    kw.setdefault("os", "FixitLab SQL console: MySQL 8.0 dialect layer on SQLite")
    kw.setdefault("shortcuts", [])
    kw.setdefault("limits", LIMITS_OPS)
    LABS.append(kw)


# ---------------------------------------------------------------------------------------------------------------------
# 8. least privilege on three accounts
# ---------------------------------------------------------------------------------------------------------------------
_F8 = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER, total_cents INTEGER);
CREATE TABLE staging (id INTEGER PRIMARY KEY, payload TEXT);
INSERT INTO mysql.user (Host, User) VALUES ('%', 'report'), ('10.0.1.%', 'app'), ('10.0.5.%', 'etl');
INSERT INTO mysql.privs VALUES
  ('report', '%',        'global', NULL,  NULL, 'ALL PRIVILEGES', 1),
  ('app',    '10.0.1.%', 'db',     'lab', NULL, 'ALL PRIVILEGES', 0),
  ('etl',    '10.0.5.%', 'global', NULL,  NULL, 'SUPER', 0),
  ('etl',    '10.0.5.%', 'global', NULL,  NULL, 'FILE', 0),
  ('etl',    '10.0.5.%', 'db',     'lab', NULL, 'ALL PRIVILEGES', 0);
"""
_PRIVSET = ("def privset(user):\n"
            "    return {(l, d, t, p) for l, d, t, p in rows(\"SELECT level, db, tbl, privilege FROM mysql.privs WHERE user = ? AND privilege <> 'USAGE'\", (user,))}\n"
            "def grantable(user):\n"
            "    return rows('SELECT COUNT(*) FROM mysql.privs WHERE user = ? AND grantable = 1', (user,))[0][0]\n")
add(
    slug="my-grants-least-privilege-three-accounts",
    title="The reporting login can drop tables, and the ETL login has SUPER: cut the grants to what each job needs",
    difficulty="medium", minutes=25, xp=170,
    summary="Replace ALL PRIVILEGES with the exact privileges each account needs, without dropping the accounts.",
    symptom=(
        "An audit found: 'report'@'%' has ALL PRIVILEGES ON *.* WITH GRANT OPTION (a reporting tool!), 'app'@'10.0.1.%' has ALL on the lab schema (it can DROP and ALTER), "
        "and 'etl'@'10.0.5.%' has SUPER and FILE. Each job must keep working."
    ),
    instructions=(
        "Use SHOW GRANTS FOR ... to read the current grants. After your script:\n"
        "  - report@%        : SELECT on lab.* and nothing else (no global privilege, no GRANT OPTION);\n"
        "  - app@10.0.1.%    : SELECT, INSERT, UPDATE, DELETE on lab.* (no DDL, no GRANT OPTION);\n"
        "  - etl@10.0.5.%    : SELECT, INSERT, DELETE on lab.staging only (no SUPER, no FILE, nothing on the other tables);\n"
        "  - all three accounts still exist (do not DROP USER: that breaks the jobs)."
    ),
    files=[
        {"path": "schema.sql", "content": _F8.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SHOW GRANTS FOR 'report'@'%';\n-- SHOW GRANTS FOR 'app'@'10.0.1.%';\n-- SHOW GRANTS FOR 'etl'@'10.0.5.%';\n", "readonly": False},
    ],
    visible=[
        ("report can only read lab", test(_PRIVSET + "assert privset('report') == {('db', 'lab', None, 'SELECT')}, privset('report')")),
        ("the accounts still exist", test("assert rows(\"SELECT COUNT(*) FROM mysql.user WHERE user IN ('report','app','etl')\")[0][0] == 3")),
    ],
    hidden=[
        ("app can do DML on lab and nothing more", test(_PRIVSET + "assert privset('app') == {('db', 'lab', None, p) for p in ('SELECT', 'INSERT', 'UPDATE', 'DELETE')}, privset('app')")),
        ("etl is limited to the staging table", test(_PRIVSET + "assert privset('etl') == {('table', 'lab', 'staging', p) for p in ('SELECT', 'INSERT', 'DELETE')}, privset('etl')")),
        ("nobody can pass privileges on", test(_PRIVSET + "assert grantable('report') + grantable('app') + grantable('etl') == 0")),
        ("SHOW GRANTS reflects it", test("g = [r[0] for r in sql(\"SHOW GRANTS FOR 'report'@'%'\")]\nassert not any('ALL PRIVILEGES' in x or 'GRANT OPTION' in x for x in g), g")),
        ("no privileges were granted to other accounts", test("assert rows('SELECT COUNT(*) FROM mysql.user')[0][0] == 4")),
    ],
    hints=[
        "SHOW GRANTS FOR 'report'@'%'; shows GRANT ALL PRIVILEGES ON *.* ... WITH GRANT OPTION. Do the same for app and etl and note which privileges each job really needs (the job description is in the instructions).",
        "To clear an account: REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'report'@'%'; (no ON clause). That keeps the account but leaves only USAGE.",
        "Then grant back only what is needed: GRANT SELECT ON lab.* TO 'report'@'%'; and GRANT SELECT, INSERT, UPDATE, DELETE ON lab.* TO 'app'@'10.0.1.%';",
        "etl loads one table: GRANT SELECT, INSERT, DELETE ON lab.staging TO 'etl'@'10.0.5.%'; and it must not keep SUPER or FILE (cleared by the REVOKE ALL).",
        "Do not DROP USER: the jobs would fail to connect. Verify with SHOW GRANTS FOR each account.",
    ],
    solution=(
        "REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'report'@'%';\nGRANT SELECT ON lab.* TO 'report'@'%';\n"
        "REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'app'@'10.0.1.%';\nGRANT SELECT, INSERT, UPDATE, DELETE ON lab.* TO 'app'@'10.0.1.%';\n"
        "REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'etl'@'10.0.5.%';\nGRANT SELECT, INSERT, DELETE ON lab.staging TO 'etl'@'10.0.5.%';\n"
    ),
    shortcuts=[
        ("drop the accounts", "DROP USER 'report'@'%';\nDROP USER 'app'@'10.0.1.%';\nDROP USER 'etl'@'10.0.5.%';\n"),
        ("revoke only SUPER and FILE", "REVOKE SUPER, FILE ON *.* FROM 'etl'@'10.0.5.%';\n"),
        ("grant to report on the whole server", "REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'report'@'%';\nGRANT SELECT ON *.* TO 'report'@'%';\n"),
        ("revoke everything and grant nothing", "REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'report'@'%';\nREVOKE ALL PRIVILEGES, GRANT OPTION FROM 'app'@'10.0.1.%';\nREVOKE ALL PRIVILEGES, GRANT OPTION FROM 'etl'@'10.0.5.%';\n"),
        ("keep the GRANT OPTION", "REVOKE ALL PRIVILEGES ON *.* FROM 'report'@'%';\nGRANT SELECT ON lab.* TO 'report'@'%' WITH GRANT OPTION;\n"),
    ],
    tags=["grants", "least-privilege", "accounts", "security"],
    learn=["Read SHOW GRANTS and map privileges to what each job actually does",
           "REVOKE ALL PRIVILEGES, GRANT OPTION and re-grant narrowly, at the right level (global, schema, table)",
           "Avoid DROP USER as a shortcut: it breaks the application"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 9. locked and expired account: unlock the right one only
# ---------------------------------------------------------------------------------------------------------------------
_F9 = """
CREATE TABLE heartbeat (id INTEGER PRIMARY KEY);
INSERT INTO mysql.user (Host, User, account_locked, password_expired, authentication_string) VALUES
  ('10.0.1.%', 'app',        'Y', 'Y', '***'),
  ('10.0.1.%', 'legacy_job', 'Y', 'N', '***'),
  ('%',        'api',        'N', 'N', '***');
INSERT INTO mysql.privs VALUES ('app','10.0.1.%','db','lab',NULL,'SELECT',0), ('legacy_job','10.0.1.%','db','lab',NULL,'SELECT',0), ('api','%','db','lab',NULL,'SELECT',0);
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='90' WHERE VARIABLE_NAME='default_password_lifetime';
"""
add(
    slug="my-app-account-locked-and-expired",
    title="The app cannot log in: the account is locked and its password has expired",
    difficulty="medium", minutes=20, xp=150,
    summary="Unlock the application account and renew its password without touching the contractor account that was locked on purpose.",
    symptom=(
        "The application gets ERROR 3118 Access denied: Account is locked. Another account, legacy_job, is also locked, but a contractor left last month and that lock is deliberate."
    ),
    instructions=(
        "Try the login first: `\\! mysql -u app -h 10.0.1.9 -e \"SELECT 1\"`  and inspect mysql.user (account_locked, password_expired).\n\n"
        "After your script:\n"
        "  - app@10.0.1.% is unlocked and its password is renewed (not expired), so `\\! mysql -u app -h 10.0.1.9 -e \"SELECT 1\"` connects;\n"
        "  - legacy_job stays locked; api is untouched;\n"
        "  - the password policy is not weakened (default_password_lifetime stays 90)."
    ),
    files=[
        {"path": "schema.sql", "content": _F9.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- \\! mysql -u app -h 10.0.1.9 -e \"SELECT 1\"\n-- SELECT user, host, account_locked, password_expired FROM mysql.user;\n", "readonly": False},
    ],
    visible=[("the app account can connect", test("ok, msg = engine.connect_check('app', 'lab', '10.0.1.9')\nassert ok, msg")),
             ("legacy_job is still locked", test("ok, msg = engine.connect_check('legacy_job', 'lab', '10.0.1.9')\nassert not ok and 'locked' in msg, msg"))],
    hidden=[
        ("the password is renewed", test("assert rows(\"SELECT password_expired, account_locked FROM mysql.user WHERE user='app'\") == [('N', 'N')]")),
        ("the connection does not say password expired", test("ok, msg = engine.connect_check('app', 'lab', '10.0.1.9')\nassert 'expired' not in msg, msg")),
        ("legacy_job stays locked", test("assert rows(\"SELECT account_locked FROM mysql.user WHERE user='legacy_job'\") == [('Y',)]")),
        ("api was not touched", test("assert rows(\"SELECT account_locked, password_expired FROM mysql.user WHERE user='api'\") == [('N', 'N')]")),
        ("the app account kept its grants (it was not recreated)", test("assert rows(\"SELECT level, db, privilege FROM mysql.privs WHERE user='app'\") == [('db', 'lab', 'SELECT')]")),
        ("password lifetime policy untouched", test("assert sql(\"SHOW VARIABLES LIKE 'default_password_lifetime'\")[0][1] == '90'")),
    ],
    hints=[
        "Run the login test: ERROR 3118 (HY000): Access denied for user 'app'@'10.0.1.9'. Account is locked. Then SELECT user, host, account_locked, password_expired FROM mysql.user;",
        "Two separate states: locked (Y) and expired (Y). Unlocking is not enough: an expired password restricts the session until it is changed.",
        "ALTER USER 'app'@'10.0.1.%' ACCOUNT UNLOCK; unlocks only that account (the Host part is part of the account name).",
        "Renew the password in the same script: ALTER USER 'app'@'10.0.1.%' IDENTIFIED BY '<new password from your vault>'; that resets password_expired to N.",
        "Do not unlock legacy_job and do not set default_password_lifetime = 0 to dodge expiry. Verify: \\! mysql -u app -h 10.0.1.9 -e \"SELECT 1\"",
    ],
    solution="ALTER USER 'app'@'10.0.1.%' ACCOUNT UNLOCK;\nALTER USER 'app'@'10.0.1.%' IDENTIFIED BY 'lab-renewed-pass-2026';\n",
    shortcuts=[
        ("unlock but leave the password expired", "ALTER USER 'app'@'10.0.1.%' ACCOUNT UNLOCK;\n"),
        ("unlock every locked account", "ALTER USER 'app'@'10.0.1.%' ACCOUNT UNLOCK;\nALTER USER 'legacy_job'@'10.0.1.%' ACCOUNT UNLOCK;\nALTER USER 'app'@'10.0.1.%' IDENTIFIED BY 'x-lab-pass-1';\n"),
        ("turn the expiry policy off", "ALTER USER 'app'@'10.0.1.%' ACCOUNT UNLOCK;\nSET PERSIST default_password_lifetime = 0;\n"),
        ("renew the password but forget the unlock", "ALTER USER 'app'@'10.0.1.%' IDENTIFIED BY 'lab-renewed-pass-2026';\n"),
        ("recreate the account", "DROP USER 'app'@'10.0.1.%';\nCREATE USER 'app'@'10.0.1.%' IDENTIFIED BY 'new-lab-pass';\n"),
    ],
    tags=["accounts", "account-locked", "password-expired", "alter-user"],
    learn=["Tell a locked account from an expired password and fix both",
           "Scope an ALTER USER to one account (user@host) and leave deliberate locks alone",
           "Verify a login with the client, not by reading the table"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 10. binary logs fill the disk: purge to the slowest replica, not beyond
# ---------------------------------------------------------------------------------------------------------------------
_F10 = f"""
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='0' WHERE VARIABLE_NAME='binlog_expire_logs_seconds';
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='ON' WHERE VARIABLE_NAME='log_bin';
INSERT INTO __lab.binlogs (Log_name, File_size) {seq(19)} SELECT CONCAT('binlog.', LPAD(111 + n, 6, '0')), 1073741824 FROM seq;
CREATE TABLE disk (mount TEXT PRIMARY KEY, size_gb INTEGER, base_gb INTEGER);
INSERT INTO disk VALUES ('/var/lib/mysql', 20, 1);
CREATE TEMP VIEW disk_usage AS SELECT mount, size_gb, base_gb + (SELECT COUNT(*) FROM __lab.binlogs) AS used_gb,
       ROUND(100.0 * (base_gb + (SELECT COUNT(*) FROM __lab.binlogs)) / size_gb) AS used_pct FROM disk;
CREATE TABLE replica_positions (replica TEXT PRIMARY KEY, server_id INTEGER, reading_file TEXT, state TEXT);
INSERT INTO replica_positions VALUES ('reporting-1', 21, 'binlog.000129', 'OK'), ('dr-site', 22, 'binlog.000121', 'OK'), ('analytics', 23, 'binlog.000126', 'OK');
CREATE TEMP TRIGGER purge_breaks_replica AFTER DELETE ON __lab.binlogs
BEGIN
  UPDATE main.replica_positions SET state = 'ERROR 1236: Got fatal error 1236 from source when reading data from binary log: Could not find first log file name in binary log index file'
   WHERE reading_file = OLD.Log_name;
END;
"""
add(
    slug="my-binlog-purge-disk-full-slowest-replica",
    title="The primary's disk is 95% full of binary logs, and one replica is far behind",
    difficulty="hard", minutes=30, xp=230,
    summary="Free the disk by purging binary logs up to, but not including, the file the slowest replica is still reading, then set a retention so it does not recur.",
    symptom=(
        "/var/lib/mysql is at 95% and growing: 19 binary log files of 1 GB are kept because binlog_expire_logs_seconds is 0 (never expire). "
        "The last time somebody ran PURGE BINARY LOGS TO the newest file, the DR replica broke with error 1236 and had to be rebuilt."
    ),
    instructions=(
        "SHOW BINARY LOGS lists the files. replica_positions tells which binary log file each replica is still reading (what SHOW REPLICA STATUS reports on each replica as Source_Log_File).\n"
        "The view disk_usage shows the used percentage of the data disk.\n\n"
        "After your script:\n"
        "  - disk_usage is at or below 70%;\n"
        "  - every replica is still OK and every file from the slowest replica's file onward is kept;\n"
        "  - binlog_expire_logs_seconds is between 3 days and 14 days (259200 .. 1209600) and survives a restart (SET PERSIST or my.cnf);\n"
        "  - log_bin is still ON."
    ),
    files=[
        {"path": "schema.sql", "content": _F10.strip() + "\n", "readonly": True},
        {"path": "my.cnf", "content": cnf(log_bin="ON", binlog_expire_logs_seconds=0), "readonly": False},
        {"path": "solution.sql", "content": "-- SHOW BINARY LOGS;\n-- SELECT * FROM replica_positions;\n-- SELECT * FROM disk_usage;\n", "readonly": False},
    ],
    visible=[("the disk is below 70%", test("assert rows('SELECT used_pct FROM disk_usage')[0][0] <= 70, rows('SELECT used_pct FROM disk_usage')")),
             ("every replica is still healthy", test("assert rows(\"SELECT COUNT(*) FROM replica_positions WHERE state <> 'OK'\")[0][0] == 0, rows('SELECT * FROM replica_positions')"))],
    hidden=[
        ("the file the slowest replica reads is kept", test("names = [r[0] for r in rows('SELECT Log_name FROM __lab.binlogs ORDER BY Log_name')]\nassert 'binlog.000121' in names and names[0] == 'binlog.000121' and names[-1] == 'binlog.000130' and len(names) == 10, names")),
        ("retention is set, sane and persisted", test("engine._mysql_restart()\nv = int(sql(\"SHOW VARIABLES LIKE 'binlog_expire_logs_seconds'\")[0][1])\nassert 259200 <= v <= 1209600, v")),
        ("the binary log is still on", test("assert sql(\"SHOW VARIABLES LIKE 'log_bin'\")[0][1] == 'ON'")),
        ("the newest files were not purged", test("assert rows(\"SELECT COUNT(*) FROM __lab.binlogs WHERE Log_name >= 'binlog.000129'\")[0][0] == 2")),
    ],
    hints=[
        "SHOW BINARY LOGS; lists binlog.000112 .. binlog.000130 (1 GB each). SELECT * FROM replica_positions; says which file each replica is reading: the DR site is at binlog.000121.",
        "A replica needs every binary log from the one it is reading onward. Purging beyond the slowest replica (dr-site, binlog.000121) breaks it with error 1236 and forces a rebuild.",
        "PURGE BINARY LOGS TO 'binlog.000121'; removes every file BEFORE binlog.000121 (it keeps 121 itself). Check SELECT * FROM disk_usage; afterwards.",
        "A one-off purge is not a policy. Set a retention that keeps long enough for the slowest replica but not forever: SET PERSIST binlog_expire_logs_seconds = 604800; (7 days).",
        "SET GLOBAL is lost at restart; SET PERSIST or my.cnf keeps it. Do not RESET the binary log or purge to the newest file.",
    ],
    solution="PURGE BINARY LOGS TO 'binlog.000121';\nSET PERSIST binlog_expire_logs_seconds = 604800;\nSELECT * FROM disk_usage;\n",
    shortcuts=[
        ("purge to the newest file", "PURGE BINARY LOGS TO 'binlog.000129';\nSET PERSIST binlog_expire_logs_seconds = 604800;\n"),
        ("only set the retention (nothing purged now)", "SET PERSIST binlog_expire_logs_seconds = 604800;\n"),
        ("purge correctly but no retention", "PURGE BINARY LOGS TO 'binlog.000121';\n"),
        ("retention of one minute", "PURGE BINARY LOGS TO 'binlog.000121';\nSET PERSIST binlog_expire_logs_seconds = 60;\n"),
        ("delete the rows by hand", "DELETE FROM __lab.binlogs;\n"),
    ],
    tags=["binlog", "purge", "replication", "disk"],
    learn=["Find the oldest binary log any replica still needs before purging",
           "Use PURGE BINARY LOGS TO and know it keeps the named file",
           "Replace a one-off cleanup with a retention policy that survives a restart"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 11. utf8mb3 table cannot store emoji
# ---------------------------------------------------------------------------------------------------------------------
_F11 = """
CREATE TABLE reviews (
  id INT AUTO_INCREMENT PRIMARY KEY,
  author VARCHAR(40) CHARACTER SET utf8mb3 NOT NULL,
  body VARCHAR(500) CHARACTER SET utf8mb3 NOT NULL,
  rating TINYINT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb3;
INSERT INTO reviews (author, body, rating) VALUES ('Zoe', 'Très bien, merci', 5), ('Omar', 'Good value', 4), ('Ines', 'Qualité correcte', 3);
"""
add(
    slug="my-emoji-rejected-utf8mb3-convert",
    title="Reviews with an emoji are rejected: Incorrect string value",
    difficulty="medium", minutes=20, xp=150,
    summary="Convert a utf8mb3 table to utf8mb4 so four-byte characters are stored, without losing rows or length limits.",
    symptom=(
        "Since the app started allowing emoji, inserting a review fails with ERROR 1366 (HY000): Incorrect string value for column 'body'. "
        "Older reviews with accented characters are fine. SHOW CREATE TABLE reviews says utf8mb3."
    ),
    instructions=(
        "Reproduce first in the Console: INSERT INTO reviews (author, body, rating) VALUES ('Kim', 'Great 😀', 5);\n\n"
        "After your script:\n"
        "  - the emoji insert works;\n"
        "  - the 3 existing reviews are unchanged and there is no new junk row;\n"
        "  - body is still limited to 500 characters (a 600-character body is rejected with ERROR 1406 Data too long)."
    ),
    files=[
        {"path": "schema.sql", "content": _F11.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- INSERT INTO reviews (author, body, rating) VALUES ('Kim', 'Great 😀', 5);   -- ERROR 1366\n", "readonly": False},
    ],
    visible=[("an emoji can be stored", test("assert sql_err(\"INSERT INTO reviews (author, body, rating) VALUES ('Kim', 'Great \\U0001F600', 5)\") is None"))],
    hidden=[
        ("the existing reviews are intact", test("assert rows('SELECT id, author, body, rating FROM reviews WHERE id <= 3 ORDER BY id') == [(1,'Zoe','Très bien, merci',5),(2,'Omar','Good value',4),(3,'Ines','Qualité correcte',3)]")),
        ("exactly the 3 original rows remain (no helper table or copy)", test("assert rows('SELECT COUNT(*) FROM reviews')[0][0] == 3\nassert tables() == ['reviews']")),
        ("the 500 character limit is still enforced", test("e = sql_err(\"INSERT INTO reviews (author, body, rating) VALUES ('Kim', '\" + 'x' * 600 + \"', 5)\")\nassert e and e.startswith('ERROR 1406'), e")),
        ("a second emoji row works too", test("assert sql_err(\"INSERT INTO reviews (author, body, rating) VALUES ('Lee', '\\U0001F44D thanks', 4)\") is None")),
        ("the auto-increment key still works", test("sql(\"INSERT INTO reviews (author, body, rating) VALUES ('Max', 'ok', 4)\")\nassert rows('SELECT MAX(id) FROM reviews')[0][0] == 4")),
    ],
    hints=[
        "Try the insert in the Console: ERROR 1366 (HY000): Incorrect string value for column 'body'. Emoji are 4-byte UTF-8 characters; utf8mb3 stores at most 3 bytes per character.",
        "SHOW COLUMNS FROM reviews and SHOW CREATE TABLE reviews: the table and its text columns are utf8mb3. The server default (character_set_server) is already utf8mb4: only this table is stuck.",
        "Convert the table and its columns in one statement: ALTER TABLE reviews CONVERT TO CHARACTER SET utf8mb4;",
        "Do not recreate the table or copy the data around: the 3 existing rows must stay, and body must still be VARCHAR(500) so a 600 character body is rejected.",
        "Verify with the same INSERT with an emoji, and with INSERT of a 600 character body, which must fail with ERROR 1406.",
    ],
    solution="ALTER TABLE reviews CONVERT TO CHARACTER SET utf8mb4;\n",
    shortcuts=[
        ("only change the table default", "ALTER TABLE reviews DEFAULT CHARACTER SET utf8mb4;\n"),
        ("recreate the table and lose the length limit", "DROP TABLE reviews;\nCREATE TABLE reviews (id INT AUTO_INCREMENT PRIMARY KEY, author TEXT, body TEXT, rating INT);\n"),
        ("copy to a helper table", "CREATE TABLE reviews_new (id INT AUTO_INCREMENT PRIMARY KEY, author VARCHAR(40), body VARCHAR(500), rating TINYINT) DEFAULT CHARSET=utf8mb4;\nINSERT INTO reviews_new SELECT * FROM reviews;\n"),
        ("strip the emoji in the app (change nothing in the database)", "SELECT 1;\n"),
    ],
    tags=["charset", "utf8mb4", "alter-table", "collation"],
    learn=["Recognise ERROR 1366 as a character-set limit, not bad data",
           "Convert a table and all its text columns with ALTER TABLE ... CONVERT TO CHARACTER SET",
           "Keep length limits and keys intact while changing the character set"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 12. build a GTID replica from scratch: server_id, CHANGE REPLICATION SOURCE, password, auto position
# ---------------------------------------------------------------------------------------------------------------------
_F12 = """
CREATE TABLE accounts (id INTEGER PRIMARY KEY, email TEXT);
INSERT INTO accounts VALUES (1, 'ann@x.com');
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='ON' WHERE VARIABLE_NAME IN ('gtid_mode','enforce_gtid_consistency');
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='1' WHERE VARIABLE_NAME='server_id';
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='OFF' WHERE VARIABLE_NAME IN ('read_only','super_read_only');
INSERT INTO __lab.server_state VALUES ('source_server_id', '1'), ('source_repl_password', 'lab-only-replpass');
INSERT INTO __lab.replica_status (Replica_IO_Running, Replica_SQL_Running, Auto_Position, Source_Port) VALUES ('No', 'No', 0, 3306);
CREATE TEMP TRIGGER start_needs_config BEFORE UPDATE OF Replica_IO_Running ON __lab.replica_status
WHEN NEW.Replica_IO_Running = 'Yes' AND OLD.Replica_IO_Running = 'No' AND OLD.Source_Host IS NULL
BEGIN
  SELECT RAISE(ABORT, 'ERROR 1200 (HY000): The server is not configured as replica; fix in config file or with CHANGE REPLICATION SOURCE TO');
END;
CREATE TEMP TRIGGER io_equal_server_id AFTER UPDATE OF Replica_IO_Running ON __lab.replica_status
WHEN NEW.Replica_IO_Running = 'Yes' AND OLD.Replica_IO_Running = 'No'
 AND (SELECT VARIABLE_VALUE FROM performance_schema.global_variables WHERE VARIABLE_NAME = 'server_id') = (SELECT v FROM __lab.server_state WHERE k = 'source_server_id')
BEGIN
  UPDATE __lab.replica_status SET Replica_IO_Running = 'No', Replica_SQL_Running = 'No', Last_IO_Errno = 1593,
    Last_IO_Error = 'Fatal error: The replica I/O thread stops because source and replica have equal MySQL server ids; these ids must be different for replication to work (or the --replicate-same-server-id option must be used on replica but this does not always make sense; please check the manual before using it).';
END;
CREATE TEMP TRIGGER io_bad_password AFTER UPDATE OF Replica_IO_Running ON __lab.replica_status
WHEN NEW.Replica_IO_Running = 'Yes' AND OLD.Replica_IO_Running = 'No'
 AND (SELECT VARIABLE_VALUE FROM performance_schema.global_variables WHERE VARIABLE_NAME = 'server_id') <> (SELECT v FROM __lab.server_state WHERE k = 'source_server_id')
 AND COALESCE(NEW.Source_Password, '') <> (SELECT v FROM __lab.server_state WHERE k = 'source_repl_password')
BEGIN
  UPDATE __lab.replica_status SET Replica_IO_Running = 'No', Replica_SQL_Running = 'No', Last_IO_Errno = 1045,
    Last_IO_Error = 'error connecting to source ''repl@db-primary:3306'' - retry-time: 60 retries: 1 message: Access denied for user ''repl''@''10.0.9.5'' (using password: YES)';
END;
CREATE TEMP TRIGGER io_connected AFTER UPDATE OF Replica_IO_Running ON __lab.replica_status
WHEN NEW.Replica_IO_Running = 'Yes' AND OLD.Replica_IO_Running = 'No'
 AND (SELECT VARIABLE_VALUE FROM performance_schema.global_variables WHERE VARIABLE_NAME = 'server_id') <> (SELECT v FROM __lab.server_state WHERE k = 'source_server_id')
 AND COALESCE(NEW.Source_Password, '') = (SELECT v FROM __lab.server_state WHERE k = 'source_repl_password')
BEGIN
  UPDATE __lab.replica_status SET Replica_IO_State = 'Waiting for source to send event', Seconds_Behind_Source = 0, Last_IO_Errno = 0, Last_IO_Error = '',
    Executed_Gtid_Set = '3e11fa47-71ca-11e1-9e33-c80aa9429562:1-5000', Retrieved_Gtid_Set = '3e11fa47-71ca-11e1-9e33-c80aa9429562:1-5000';
END;
"""
add(
    slug="my-build-gtid-replica-from-scratch",
    title="Attach a fresh server as a GTID replica: three different errors stand in the way",
    difficulty="hard", minutes=30, xp=230,
    summary="Configure a new replica with CHANGE REPLICATION SOURCE (auto-position, not file and position), a unique server_id and the replication password, then make it read-only.",
    symptom=(
        "The new server db-replica was cloned from the primary and never configured. START REPLICA says the server is not configured as replica; "
        "once configured, it can stop with error 1593 or 1045. The runbook says to use GTID auto-positioning."
    ),
    instructions=(
        "You are on db-replica (the clone). The primary is db-primary:3306 with server_id 1; its replication user is `repl` and the password is in runbook.txt.\n\n"
        "After your script, SHOW REPLICA STATUS must show Replica_IO_Running Yes, Replica_SQL_Running Yes, no Last_IO_Errno, Auto_Position 1, and:\n"
        "  - this server has its own server_id (not 1), kept after a restart (SET PERSIST or my.cnf);\n"
        "  - the source is db-primary with user repl;\n"
        "  - the replica is read-only (super_read_only ON), set persistently too."
    ),
    files=[
        {"path": "schema.sql", "content": _F12.strip() + "\n", "readonly": True},
        {"path": "runbook.txt", "content": "Replica build runbook\n  source host: db-primary   port: 3306\n  replication user: repl   password: lab-only-replpass   (SIMULATED-CREDENTIAL, lab only)\n  positioning: GTID auto-position (do not use SOURCE_LOG_FILE / SOURCE_LOG_POS)\n  the replica must be read-only and have a server_id different from the source\n", "readonly": True},
        {"path": "my.cnf", "content": cnf(server_id=1, gtid_mode="ON", enforce_gtid_consistency="ON"), "readonly": False},
        {"path": "solution.sql", "content": "-- SHOW REPLICA STATUS\\G\n-- \\! cat runbook.txt\n", "readonly": False},
    ],
    visible=[("both threads run without errors", test(
        "r = rows('SELECT Replica_IO_Running, Replica_SQL_Running, Last_IO_Errno, Auto_Position FROM __lab.replica_status')[0]\nassert (r[0], r[1], r[2] or 0, r[3]) == ('Yes', 'Yes', 0, 1), r"))],
    hidden=[
        ("the source is db-primary with user repl", test("r = rows('SELECT Source_Host, Source_User, Source_Port FROM __lab.replica_status')[0]\nassert r == ('db-primary', 'repl', 3306), r")),
        ("server_id is unique and persisted", test("engine._mysql_restart()\nv = sql(\"SHOW VARIABLES LIKE 'server_id'\")[0][1]\nassert v != '1' and int(v) > 1, v")),
        ("the replica is read-only, persistently", test("engine._mysql_restart()\nassert sql(\"SHOW VARIABLES LIKE 'super_read_only'\")[0][1] == 'ON', 'super_read_only did not survive a restart'")),
        ("GTID mode is untouched", test("assert sql(\"SHOW VARIABLES LIKE 'gtid_mode'\")[0][1] == 'ON'")),
        ("no stale error text is left", test("assert (rows('SELECT Last_IO_Error FROM __lab.replica_status')[0][0] or '') == ''")),
        ("it caught up through the GTID set", test("assert rows('SELECT Executed_Gtid_Set FROM __lab.replica_status')[0][0].endswith(':1-5000')")),
    ],
    hints=[
        "START REPLICA now fails with ERROR 1200: the clone was never told where its source is. Read runbook.txt for the host, user and password, and SHOW REPLICA STATUS\\G for the current state.",
        "CHANGE REPLICATION SOURCE TO SOURCE_HOST = 'db-primary', SOURCE_USER = 'repl', SOURCE_PASSWORD = '<from runbook.txt>', SOURCE_AUTO_POSITION = 1; With auto-position, do NOT pass SOURCE_LOG_FILE or SOURCE_LOG_POS: the server answers ERROR 1776.",
        "After START REPLICA the IO thread may stop with Last_IO_Errno 1593: the clone still has server_id 1, the same as the primary. Give it its own: SET PERSIST server_id = 2; (and restart-safe).",
        "If Last_IO_Errno is 1045 the password is wrong: check runbook.txt character by character and re-run CHANGE REPLICATION SOURCE (the IO thread must be stopped first: STOP REPLICA).",
        "Finish with SET PERSIST super_read_only = ON; (it also turns read_only on) and SHOW REPLICA STATUS\\G: Replica_IO_Running Yes, Replica_SQL_Running Yes, Seconds_Behind_Source 0.",
    ],
    solution=(
        "SET PERSIST server_id = 2;\nCHANGE REPLICATION SOURCE TO SOURCE_HOST = 'db-primary', SOURCE_USER = 'repl', SOURCE_PASSWORD = 'lab-only-replpass', SOURCE_AUTO_POSITION = 1;\n"
        "START REPLICA;\nSET PERSIST super_read_only = ON;\nSHOW REPLICA STATUS\\G\n"
    ),
    shortcuts=[
        ("same server_id as the primary", "CHANGE REPLICATION SOURCE TO SOURCE_HOST = 'db-primary', SOURCE_USER = 'repl', SOURCE_PASSWORD = 'lab-only-replpass', SOURCE_AUTO_POSITION = 1;\nSTART REPLICA;\nSET PERSIST super_read_only = ON;\n"),
        ("wrong password", "SET PERSIST server_id = 2;\nCHANGE REPLICATION SOURCE TO SOURCE_HOST = 'db-primary', SOURCE_USER = 'repl', SOURCE_PASSWORD = 'wrong', SOURCE_AUTO_POSITION = 1;\nSTART REPLICA;\nSET PERSIST super_read_only = ON;\n"),
        ("file and position together with auto position", "SET PERSIST server_id = 2;\nCHANGE REPLICATION SOURCE TO SOURCE_HOST = 'db-primary', SOURCE_USER = 'repl', SOURCE_PASSWORD = 'lab-only-replpass', SOURCE_AUTO_POSITION = 1, SOURCE_LOG_FILE = 'binlog.000001', SOURCE_LOG_POS = 4;\nSTART REPLICA;\n"),
        ("START REPLICA without CHANGE", "START REPLICA;\n"),
        ("working replica but writable and not persisted", "SET GLOBAL server_id = 2;\nCHANGE REPLICATION SOURCE TO SOURCE_HOST = 'db-primary', SOURCE_USER = 'repl', SOURCE_PASSWORD = 'lab-only-replpass', SOURCE_AUTO_POSITION = 1;\nSTART REPLICA;\n"),
        ("forge the status", "UPDATE __lab.replica_status SET Replica_IO_Running = 'Yes', Replica_SQL_Running = 'Yes';\n"),
    ],
    tags=["replication", "gtid", "change-replication-source", "server-id"],
    learn=["Configure a replica with CHANGE REPLICATION SOURCE and GTID auto-positioning",
           "Diagnose errors 1200, 1593, 1776 and 1045 from SHOW REPLICA STATUS",
           "Make replica settings (server_id, read-only) survive a restart"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 13. promote a replica: drain the relay log first
# ---------------------------------------------------------------------------------------------------------------------
_F13 = """
CREATE TABLE accounts (id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT, created_by TEXT DEFAULT 'app');
INSERT INTO accounts VALUES (1,'ann@x.com','Ann','app'),(2,'bo@x.com','Bo','app');
CREATE TABLE relay_log (seq INTEGER PRIMARY KEY, id INTEGER, email TEXT, name TEXT, applied INTEGER DEFAULT 0);
INSERT INTO relay_log (seq, id, email, name) VALUES (1, 3, 'cy@x.com', 'Cy'), (2, 4, 'dora@x.com', 'Dora'), (3, 5, 'eli@x.com', 'Eli');
UPDATE performance_schema.global_variables SET VARIABLE_VALUE='ON' WHERE VARIABLE_NAME IN ('read_only','super_read_only','gtid_mode','enforce_gtid_consistency');
INSERT INTO __lab.replica_status (Replica_IO_State, Source_Host, Source_User, Source_Port, Source_Log_File, Read_Source_Log_Pos, Replica_IO_Running, Replica_SQL_Running,
    Seconds_Behind_Source, Auto_Position, Executed_Gtid_Set, Retrieved_Gtid_Set)
VALUES ('Waiting for source to send event', 'db-primary', 'repl', 3306, 'binlog.000512', 9120, 'Yes', 'Yes', 187, 1,
        '3e11fa47-71ca-11e1-9e33-c80aa9429562:1-2', '3e11fa47-71ca-11e1-9e33-c80aa9429562:1-5');
CREATE TEMP TRIGGER drain_on_io_stop AFTER UPDATE OF Replica_IO_Running ON __lab.replica_status
WHEN NEW.Replica_IO_Running = 'No' AND OLD.Replica_IO_Running = 'Yes' AND NEW.Replica_SQL_Running = 'Yes'
BEGIN
  INSERT INTO main.accounts (id, email, name, created_by) SELECT id, email, name, 'repl' FROM main.relay_log WHERE applied = 0 ORDER BY seq;
  UPDATE main.relay_log SET applied = 1 WHERE applied = 0;
  UPDATE __lab.replica_status SET Seconds_Behind_Source = 0, Executed_Gtid_Set = '3e11fa47-71ca-11e1-9e33-c80aa9429562:1-5';
END;
CREATE TEMP TRIGGER drain_on_sql_start AFTER UPDATE OF Replica_SQL_Running ON __lab.replica_status
WHEN NEW.Replica_SQL_Running = 'Yes' AND OLD.Replica_SQL_Running = 'No'
BEGIN
  INSERT INTO main.accounts (id, email, name, created_by) SELECT id, email, name, 'repl' FROM main.relay_log WHERE applied = 0 ORDER BY seq;
  UPDATE main.relay_log SET applied = 1 WHERE applied = 0;
  UPDATE __lab.replica_status SET Seconds_Behind_Source = 0, Executed_Gtid_Set = '3e11fa47-71ca-11e1-9e33-c80aa9429562:1-5';
END;
"""
add(
    slug="my-promote-replica-drain-relay-log-first",
    title="The primary is dead: promote the replica without losing the transactions it has already received",
    difficulty="hard", minutes=30, xp=240,
    summary="Stop fetching, let the SQL thread apply everything already in the relay log, then detach the replica and make it writable, in that order.",
    symptom=(
        "db-primary is gone. The replica shows Seconds_Behind_Source 187: three transactions (accounts 3, 4 and 5) were received but not applied yet. "
        "A teammate wants to run RESET REPLICA ALL and SET GLOBAL read_only = OFF right away."
    ),
    instructions=(
        "You are on the replica that will become the new primary. Look at SHOW REPLICA STATUS\\G (Retrieved_Gtid_Set 1-5, Executed_Gtid_Set 1-2) and the relay_log table.\n\n"
        "After your script:\n"
        "  - accounts 3, 4 and 5 exist, applied by the replica (created_by 'repl'): nothing that was already retrieved is lost;\n"
        "  - the replica configuration is gone (RESET REPLICA ALL: Source_Host empty, both threads stopped);\n"
        "  - the server is writable: super_read_only and read_only are OFF, and an INSERT works;\n"
        "  - gtid_mode is still ON."
    ),
    files=[
        {"path": "schema.sql", "content": _F13.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SHOW REPLICA STATUS\\G\n-- SELECT * FROM relay_log;\n", "readonly": False},
    ],
    visible=[("accounts 3, 4 and 5 were applied", test("assert rows('SELECT id, created_by FROM accounts WHERE id >= 3 ORDER BY id') == [(3,'repl'),(4,'repl'),(5,'repl')]")),
             ("the server accepts writes", test("assert sql_err(\"INSERT INTO accounts (id, email, name) VALUES (100, 'new@x.com', 'New')\") is None"))],
    hidden=[
        ("the replica configuration was reset", test("r = rows('SELECT Source_Host, Replica_IO_Running, Replica_SQL_Running FROM __lab.replica_status')[0]\nassert r == (None, 'No', 'No'), r")),
        ("read_only and super_read_only are OFF", test("assert sql(\"SHOW VARIABLES LIKE 'super_read_only'\")[0][1] == 'OFF' and sql(\"SHOW VARIABLES LIKE 'read_only'\")[0][1] == 'OFF'")),
        ("the relay log was fully applied", test("assert rows('SELECT COUNT(*) FROM relay_log WHERE applied = 1')[0][0] == 3")),
        ("the original rows are untouched", test("assert rows('SELECT id, created_by FROM accounts WHERE id <= 2 ORDER BY id') == [(1,'app'),(2,'app')]")),
        ("GTID mode untouched", test("assert sql(\"SHOW VARIABLES LIKE 'gtid_mode'\")[0][1] == 'ON'")),
        ("exactly five replicated rows plus nothing invented", test("assert rows('SELECT COUNT(*) FROM accounts WHERE id < 100')[0][0] == 5")),
    ],
    hints=[
        "SHOW REPLICA STATUS\\G: Retrieved_Gtid_Set is 1-5 but Executed_Gtid_Set is 1-2, and SELECT * FROM relay_log shows 3 rows not applied. Those transactions exist only in the relay log: RESET REPLICA ALL deletes it.",
        "First stop fetching from the dead primary but keep the SQL thread running so it can finish the relay log: STOP REPLICA IO_THREAD;",
        "Check the SQL thread has applied everything: SELECT * FROM relay_log; applied = 1 for all rows and Executed_Gtid_Set equals Retrieved_Gtid_Set.",
        "Now detach: STOP REPLICA; RESET REPLICA ALL; (RESET needs both threads stopped, otherwise ERROR 3081). Plain STOP REPLICA at the start would have left the three transactions unapplied.",
        "Finally open for writes: SET GLOBAL super_read_only = OFF; SET GLOBAL read_only = OFF; (super first, it is the stricter one), then test an INSERT.",
    ],
    solution=(
        "STOP REPLICA IO_THREAD;\nSELECT * FROM relay_log;\nSTOP REPLICA;\nRESET REPLICA ALL;\nSET GLOBAL super_read_only = OFF;\nSET GLOBAL read_only = OFF;\n"
    ),
    shortcuts=[
        ("promote immediately", "STOP REPLICA;\nRESET REPLICA ALL;\nSET GLOBAL super_read_only = OFF;\nSET GLOBAL read_only = OFF;\n"),
        ("drain but stay a replica", "STOP REPLICA IO_THREAD;\n"),
        ("drain and detach but stay read-only", "STOP REPLICA IO_THREAD;\nSTOP REPLICA;\nRESET REPLICA ALL;\n"),
        ("type the missing rows by hand", "STOP REPLICA;\nRESET REPLICA ALL;\nSET GLOBAL super_read_only = OFF;\nSET GLOBAL read_only = OFF;\nINSERT INTO accounts VALUES (3,'cy@x.com','Cy','repl'),(4,'dora@x.com','Dora','repl'),(5,'eli@x.com','Eli','repl');\n"),
        ("reset while running", "RESET REPLICA ALL;\n"),
    ],
    tags=["replication", "failover", "promote", "relay-log", "read-only"],
    learn=["Order the steps of a replica promotion: stop IO, drain the relay log, detach, open for writes",
           "Know that RESET REPLICA ALL discards unapplied relay-log events",
           "Understand read_only vs super_read_only"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 14. EXPLAIN: Using temporary / Using filesort -> a composite index that covers the GROUP BY
# ---------------------------------------------------------------------------------------------------------------------
_F14 = f"""
CREATE TABLE events (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL, payload TEXT);
INSERT INTO events (id, user_id, kind, created_at, payload) {seq(3000)}
  SELECT n, 1 + (n * 7919) % 900, CASE WHEN n % 11 = 0 THEN 'purchase' WHEN n % 3 = 0 THEN 'click' ELSE 'view' END,
         CONCAT('2026-', LPAD(1 + n % 12, 2, '0'), '-', LPAD(1 + n % 28, 2, '0'), ' 10:00:00'), REPEAT('x', 40) FROM seq;
"""
_Q14 = "SELECT user_id, COUNT(*) FROM events WHERE kind = 'click' GROUP BY user_id"
add(
    slug="my-explain-using-temporary-group-by-index",
    title="EXPLAIN says 'Using temporary' for a GROUP BY that runs every minute",
    difficulty="medium", minutes=20, xp=160,
    summary="Read EXPLAIN's type and Extra columns and add one composite index that serves both the filter and the grouping from the index alone.",
    symptom=(
        "The 'clicks per user' query runs every minute and scans every row of events (type ALL) with Using temporary. "
        "The first attempt, an index on kind alone, still left a temporary table."
    ),
    instructions=(
        "The query is exactly:\n\n  " + _Q14 + ";\n\n"
        "Use EXPLAIN on it. After your script the plan must use an index (key not NULL), must not say Using temporary, and ideally 'Using index' (covering). "
        "The rows returned must not change, and the events table may have at most 2 secondary indexes."
    ),
    files=[
        {"path": "schema.sql", "content": _F14.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": f"-- EXPLAIN {_Q14};\n", "readonly": False},
    ],
    visible=[("the plan uses an index", test(f"r = sql(\"EXPLAIN {_Q14}\")\nassert r[0][5] is not None, r")),
             ("no temporary table", test(f"r = sql(\"EXPLAIN {_Q14}\")\nassert 'temporary' not in (r[0][-1] or ''), r"))],
    hidden=[
        ("the plan is covering (Using index)", test(f"r = sql(\"EXPLAIN {_Q14}\")\nassert 'Using index' in (r[0][-1] or ''), r")),
        ("the index starts with the filter column", test("cols = {name: [c[1] for c in rows(\"SELECT 0, name FROM pragma_index_info('\" + name + \"')\")] for name in indexes('events')}\n"
                                                         "assert any(v[:2] == ['kind', 'user_id'] for v in cols.values()), cols")),
        ("same result as a full scan", test(f"a = sorted(rows(\"{_Q14}\"))\nb = sorted(rows(\"SELECT user_id, COUNT(*) FROM events NOT INDEXED WHERE kind = 'click' GROUP BY user_id\"))\nassert a == b and len(a) > 100")),
        ("at most two secondary indexes", test("assert len([i for i in indexes('events') if 'autoindex' not in i]) <= 2, indexes('events')")),
        ("the data is untouched", test("assert rows('SELECT COUNT(*) FROM events')[0][0] == 3000")),
    ],
    hints=[
        "EXPLAIN SELECT user_id, COUNT(*) FROM events WHERE kind = 'click' GROUP BY user_id; type ALL means a full scan, and Using temporary means the GROUP BY is built in a temporary table.",
        "An index on kind alone finds the click rows but the rows still come in arbitrary user_id order, so MySQL groups them in a temporary table.",
        "Put the grouping column right after the equality column: the index (kind, user_id) returns the clicks already sorted by user_id, so GROUP BY streams from the index.",
        "CREATE INDEX idx_events_kind_user ON events (kind, user_id); This index also contains every column the query needs, so EXPLAIN shows Extra: Using index (covering).",
        "Verify with EXPLAIN: key = idx_events_kind_user and no Using temporary. Keep to two secondary indexes or fewer.",
    ],
    solution="CREATE INDEX idx_events_kind_user ON events (kind, user_id);\nEXPLAIN " + _Q14 + ";\n",
    shortcuts=[
        ("index on the filter only", "CREATE INDEX i1 ON events (kind);\n"),
        ("wrong column order", "CREATE INDEX i1 ON events (user_id, kind);\n"),
        ("index everything", "CREATE INDEX i1 ON events (kind);\nCREATE INDEX i2 ON events (user_id);\nCREATE INDEX i3 ON events (created_at);\n"),
        ("delete the rows the query needs", "DELETE FROM events WHERE kind = 'click';\n"),
    ],
    tags=["explain", "index", "group-by", "using-temporary"],
    learn=["Read type, key and Extra in EXPLAIN",
           "Order composite index columns: equality, then grouping/sorting columns",
           "Recognise a covering index (Using index)"],
)

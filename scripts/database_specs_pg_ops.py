"""PostgreSQL administration labs, part 1 (vacuum and long transactions, pg_hba, restart-only settings, WAL archiving, slots, roles).

These labs run on the PostgreSQL dialect layer (backend/apps/labs/sql_dialect.py): a stand-in on SQLite whose psql-style statements (SHOW, SET,
ALTER SYSTEM, pg_reload_conf(), pg_terminate_backend(), VACUUM, \\c, \\!, GRANT ...) act on a MODELLED server with pg_stat_*, pg_settings and pg_roles
state tables, and postgresql.conf / pg_hba.conf as real editable files read at reload or restart. Lab consequences are TEMP triggers."""
from database_lab_common import seq, test  # noqa: F401

TECH = "postgresql"
ENGINE_OPS = (
    "A PostgreSQL 16 dialect layer running on SQLite (a stand-in, not a PostgreSQL server): psql meta-commands, SHOW/SET/ALTER SYSTEM, pg_reload_conf(), "
    "pg_terminate_backend(), VACUUM, roles and GRANT, and the postgresql.conf / pg_hba.conf files act on a modelled server: pg_stat_activity, pg_locks, "
    "pg_settings, pg_stat_user_tables, replication slots and the WAL archiver are small tables whose values are facts written for this lab, and the "
    "consequences (a terminated blocker releases its waiters, a reload re-reads the files, a restart applies postmaster settings) are modelled rules. "
    "There is no real MVCC, WAL, planner or network."
)
LIMITS_OPS = [
    "This is a PostgreSQL dialect layer on SQLite, not a PostgreSQL server: the planner, MVCC, WAL and replication are modelled, not real.",
    "Intervals are shown as seconds (now() - xact_start gives a number of seconds) and EXPLAIN shows a plan derived from SQLite's planner without costs.",
    "Syntax that belongs to MySQL or SQLite alone (backticks, AUTO_INCREMENT, IFNULL, PRAGMA) is rejected with PostgreSQL's syntax error.",
]
LABS = []


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE_OPS)
    kw.setdefault("dialect", "postgresql")
    kw.setdefault("os", "FixitLab SQL console: PostgreSQL 16 dialect layer on SQLite")
    kw.setdefault("shortcuts", [])
    kw.setdefault("limits", LIMITS_OPS)
    LABS.append(kw)


def conf(**v):
    """postgresql.conf text for the given settings (strings are quoted)."""
    out = "# PostgreSQL configuration (FixitLab lab copy)\n"
    for k, x in v.items():
        out += f"{k} = {x}\n"
    return out


def set_vars(**v):
    """Fixture statements that make the running server agree with the given settings (value written as the raw pg_settings.setting)."""
    return "\n".join(f"UPDATE pg_catalog.pg_settings SET setting = '{x}' WHERE name = '{k}';" for k, x in v.items())


# ---------------------------------------------------------------------------------------------------------------------
# 1. an idle-in-transaction session stops VACUUM from removing dead rows
# ---------------------------------------------------------------------------------------------------------------------
_F1 = """
CREATE TABLE events (id INTEGER PRIMARY KEY, payload TEXT);
INSERT INTO events (id, payload) VALUES (1, 'a'), (2, 'b'), (3, 'c');
INSERT INTO pg_catalog.pg_stat_user_tables (relid, relname, n_live_tup, n_dead_tup, last_autovacuum, autovacuum_count) VALUES (16401, 'events', 5000, 120000, now() - interval '3 days', 41);
INSERT INTO __lab.dead_xid VALUES ('events', 7000);
INSERT INTO pg_catalog.pg_roles (rolname, rolcanlogin) VALUES ('app', 1), ('batch', 1);
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, client_addr, backend_start, xact_start, query_start, state, backend_xmin, query) VALUES
  ('lab', 3342, 'app',   'orders-api', '10.0.1.17', now() - interval '10 hours', now() - interval '9 hours', now() - interval '9 hours', 'idle in transaction', 6100, 'UPDATE events SET payload = ''x'' WHERE id = 1'),
  ('lab', 3351, 'app',   'orders-api', '10.0.1.21', now() - interval '2 hours', now() - interval '20 seconds', now() - interval '19 seconds', 'idle in transaction', 7200, 'SELECT payload FROM events WHERE id = 2'),
  ('lab', 3360, 'batch', 'nightly-etl', '10.0.2.7', now() - interval '3 hours', now() - interval '40 minutes', now() - interval '40 minutes', 'active', 7050, 'INSERT INTO events_archive SELECT * FROM events');
"""
add(
    slug="pg-idle-in-transaction-blocks-vacuum",
    title="VACUUM runs but n_dead_tup does not drop: something old is holding the horizon back",
    difficulty="hard", minutes=30, xp=230,
    summary="Find the idle-in-transaction session whose old snapshot stops VACUUM from removing dead rows, terminate that one only, vacuum, and stop it recurring.",
    symptom=(
        "The events table has 120,000 dead rows for 5,000 live ones and autovacuum has not helped for days. A manual VACUUM prints "
        "'dead row versions cannot be removed yet, oldest xmin: 6100'. A 40-minute batch job and a short app transaction are also running."
    ),
    instructions=(
        "Look at pg_stat_activity (state, xact_start, backend_xmin, query) and pg_stat_user_tables. Remember that now() - xact_start is shown in seconds here.\n\n"
        "After your script (and after the settings were reloaded):\n"
        "  - the session that holds the oldest snapshot is terminated, and ONLY that one: the 40-minute batch and the 20-second app transaction survive;\n"
        "  - events was vacuumed: n_dead_tup is below 1,000 and last_vacuum is set;\n"
        "  - idle_in_transaction_session_timeout is set cluster-wide to between 1 minute and 1 hour (it is 0, unlimited), applied by a reload;\n"
        "  - autovacuum stays on and statement_timeout stays 0."
    ),
    files=[
        {"path": "schema.sql", "content": _F1.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SELECT pid, usename, state, now() - xact_start AS xact_age, backend_xmin, query FROM pg_stat_activity ORDER BY xact_start;\n-- VACUUM (VERBOSE) events;\n", "readonly": False},
    ],
    visible=[
        ("events no longer has dead rows", test("assert rows(\"SELECT n_dead_tup FROM pg_stat_user_tables WHERE relname = 'events'\")[0][0] < 1000, rows('SELECT * FROM pg_stat_user_tables')")),
        ("the oldest snapshot holder is gone", test("assert rows('SELECT COUNT(*) FROM pg_stat_activity WHERE pid = 3342')[0][0] == 0")),
    ],
    hidden=[
        ("the batch job and the short transaction survived", test("assert rows('SELECT pid FROM pg_stat_activity WHERE pid IN (3351, 3360) ORDER BY pid') == [(3351,), (3360,)]")),
        ("the table was vacuumed", test("assert rows(\"SELECT last_vacuum IS NOT NULL, vacuum_count FROM pg_stat_user_tables WHERE relname = 'events'\")[0][0] == 1")),
        ("a session timeout is configured and loaded", test(
            "v = int(sql(\"SELECT setting FROM pg_settings WHERE name = 'idle_in_transaction_session_timeout'\")[0][0])\nassert 60000 <= v <= 3600000, 'effective idle_in_transaction_session_timeout is %d ms (did you reload?)' % v")),
        ("autovacuum is still on", test("assert sql(\"SELECT setting FROM pg_settings WHERE name = 'autovacuum'\")[0][0] == 'on'")),
        ("statement_timeout untouched", test("assert sql(\"SELECT setting FROM pg_settings WHERE name = 'statement_timeout'\")[0][0] == '0'")),
        ("no other session was terminated", test("assert rows('SELECT COUNT(*) FROM pg_stat_activity')[0][0] == 3")),
    ],
    hints=[
        "SELECT pid, usename, state, now() - xact_start AS xact_age, backend_xmin, query FROM pg_stat_activity ORDER BY xact_start; three sessions hold a snapshot. Which one is oldest and doing nothing?",
        "VACUUM can only remove dead rows older than the oldest backend_xmin. pid 3342 is 'idle in transaction' for 9 hours with backend_xmin 6100: its snapshot pins every dead row newer than that. The 40-minute batch (xmin 7050) and the 20-second transaction (7200) are newer than the dead rows and harmless.",
        "pg_cancel_backend(3342) does nothing to an idle-in-transaction session (there is no running query to cancel). Use SELECT pg_terminate_backend(3342); and then VACUUM (VERBOSE) events;",
        "Stop the next one: SET it for the whole server: ALTER SYSTEM SET idle_in_transaction_session_timeout = '15min'; then SELECT pg_reload_conf(); (the setting does not need a restart).",
        "Verify: SELECT relname, n_dead_tup, last_vacuum FROM pg_stat_user_tables; and SELECT name, setting, unit FROM pg_settings WHERE name = 'idle_in_transaction_session_timeout'; (setting in ms).",
    ],
    solution=(
        "SELECT pg_terminate_backend(3342);\nVACUUM (VERBOSE) events;\nALTER SYSTEM SET idle_in_transaction_session_timeout = '15min';\nSELECT pg_reload_conf();\n"
    ),
    shortcuts=[
        ("vacuum without removing the blocker", "VACUUM (VERBOSE) events;\nVACUUM FULL events;\n"),
        ("terminate every idle in transaction session", "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE state = 'idle in transaction';\nVACUUM events;\nALTER SYSTEM SET idle_in_transaction_session_timeout = '15min';\nSELECT pg_reload_conf();\n"),
        ("terminate the batch job", "SELECT pg_terminate_backend(3342);\nSELECT pg_terminate_backend(3360);\nVACUUM events;\nALTER SYSTEM SET idle_in_transaction_session_timeout = '15min';\nSELECT pg_reload_conf();\n"),
        ("cancel instead of terminate", "SELECT pg_cancel_backend(3342);\nVACUUM events;\n"),
        ("timeout set but not reloaded", "SELECT pg_terminate_backend(3342);\nVACUUM events;\nALTER SYSTEM SET idle_in_transaction_session_timeout = '15min';\n"),
        ("terminate and vacuum but no timeout", "SELECT pg_terminate_backend(3342);\nVACUUM events;\n"),
        ("edit the statistics by hand", "UPDATE pg_stat_user_tables SET n_dead_tup = 0;\n"),
    ],
    tags=["vacuum", "bloat", "idle-in-transaction", "pg_terminate_backend", "xmin-horizon"],
    learn=["Read pg_stat_activity to find the session that pins the xmin horizon",
           "Terminate (not cancel) an idle-in-transaction backend, and only the right one",
           "Prevent recurrence with idle_in_transaction_session_timeout and a reload"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 2. pg_hba.conf: first matching line wins
# ---------------------------------------------------------------------------------------------------------------------
_HBA2 = """# TYPE  DATABASE  USER  ADDRESS        METHOD
local   all       all                  peer
host    all       all   127.0.0.1/32   scram-sha-256
# security: block the whole office network from the database
host    all       all   10.0.0.0/8     reject
# the orders application
host    appdb     app   10.0.5.0/24    scram-sha-256
"""
_F2 = """
CREATE TABLE ticket (id INTEGER PRIMARY KEY, note TEXT);
INSERT INTO ticket VALUES (1, 'INC-5120: orders app cannot connect after the security change');
INSERT INTO pg_catalog.pg_roles (rolname, rolcanlogin) VALUES ('app', 1), ('readonly', 1);
"""
add(
    slug="pg-hba-first-match-wins-reload",
    title="After a security change the app is rejected: pg_hba.conf lines are read top to bottom",
    difficulty="medium", minutes=20, xp=170,
    summary="Reorder pg_hba.conf so the specific application rule is matched before the broad reject, reload, and prove nobody else got in.",
    symptom=(
        "The orders application on 10.0.5.7 gets FATAL: pg_hba.conf rejects connection for host \"10.0.5.7\", user \"app\", database \"appdb\". "
        "Security added a reject for the whole 10.0.0.0/8 range last week and put the application's own line after it."
    ),
    instructions=(
        "Try the connection from the console: `\\c appdb app 10.0.5.7`. pg_hba.conf is open in the editor; the server only re-reads it when you run SELECT pg_reload_conf();\n\n"
        "After your script:\n"
        "  - app can connect to appdb from 10.0.5.7;\n"
        "  - everything else is still rejected: app from 10.0.9.9, readonly from 10.0.5.7 (the rule is for the app role only), and nobody gets `trust`;\n"
        "  - the file is valid (SELECT * FROM pg_hba_file_rules shows no error) and was reloaded."
    ),
    files=[
        {"path": "schema.sql", "content": _F2.strip() + "\n", "readonly": True},
        {"path": "pg_hba.conf", "content": _HBA2, "readonly": False},
        {"path": "solution.sql", "content": "-- \\c appdb app 10.0.5.7\n-- SELECT * FROM pg_hba_file_rules;\n-- Edit pg_hba.conf, then:  SELECT pg_reload_conf();\n", "readonly": False},
    ],
    visible=[("app connects from 10.0.5.7", test("ok, msg = engine.connect_check('app', 'appdb', '10.0.5.7')\nassert ok, msg"))],
    hidden=[
        ("app from outside its subnet is still rejected", test("ok, msg = engine.connect_check('app', 'appdb', '10.0.9.9')\nassert not ok and 'rejects' in msg, msg")),
        ("another role from the app subnet is still rejected", test("ok, msg = engine.connect_check('readonly', 'appdb', '10.0.5.7')\nassert not ok, msg")),
        ("the file has no errors", test("engine._refresh_hba_view()\nassert rows('SELECT COUNT(*) FROM pg_hba_file_rules WHERE error IS NOT NULL')[0][0] == 0")),
        ("no trust rule was added", test("assert 'trust' not in FILES['pg_hba.conf'].replace('# ', '')")),
        ("the reject for the office network is still in the file", test("assert any(r[5] == 'reject' for r in engine.parse_hba(FILES['pg_hba.conf']))")),
        ("local and loopback access still work", test("ok, msg = engine.connect_check('app', 'appdb', '127.0.0.1')\nassert ok, msg")),
    ],
    hints=[
        "Run \\c appdb app 10.0.5.7: pg_hba.conf rejects connection. SELECT line_number, type, database, user_name, address, auth_method FROM pg_hba_file_rules; lists the rules in file order.",
        "PostgreSQL uses the FIRST line that matches the connection type, database, user and address, then stops. Line 4 (reject 10.0.0.0/8) matches 10.0.5.7 before line 5 (the app) is ever reached.",
        "Move the specific line above the broad one: host appdb app 10.0.5.0/24 scram-sha-256 must come before host all all 10.0.0.0/8 reject. Keep the reject: it still protects every other host and user.",
        "Editing the file changes nothing until the server re-reads it: SELECT pg_reload_conf(); If you break the syntax the reload keeps the old rules (check the log with \\! tail).",
        "Verify all three: \\c appdb app 10.0.5.7 works, \\c appdb app 10.0.9.9 is rejected, \\c appdb readonly 10.0.5.7 is rejected. Do not use trust.",
    ],
    solution={
        "pg_hba.conf": ("# TYPE  DATABASE  USER  ADDRESS        METHOD\nlocal   all       all                  peer\nhost    all       all   127.0.0.1/32   scram-sha-256\n"
                        "# the orders application first\nhost    appdb     app   10.0.5.0/24    scram-sha-256\n"
                        "# security: block the rest of the office network\nhost    all       all   10.0.0.0/8     reject\n"),
        "solution.sql": "SELECT pg_reload_conf();\nSELECT * FROM pg_hba_file_rules;\n",
    },
    shortcuts=[
        ("edit the file but never reload", {"pg_hba.conf": ("local all all peer\nhost all all 127.0.0.1/32 scram-sha-256\nhost appdb app 10.0.5.0/24 scram-sha-256\nhost all all 10.0.0.0/8 reject\n"), "solution.sql": "SELECT 1;\n"}),
        ("remove the reject", {"pg_hba.conf": ("local all all peer\nhost all all 127.0.0.1/32 scram-sha-256\nhost appdb app 10.0.5.0/24 scram-sha-256\n"), "solution.sql": "SELECT pg_reload_conf();\n"}),
        ("trust everything", {"pg_hba.conf": ("local all all peer\nhost all all 0.0.0.0/0 trust\n"), "solution.sql": "SELECT pg_reload_conf();\n"}),
        ("widen the app rule to every user", {"pg_hba.conf": ("local all all peer\nhost all all 127.0.0.1/32 scram-sha-256\nhost appdb all 10.0.5.0/24 scram-sha-256\nhost all all 10.0.0.0/8 reject\n"), "solution.sql": "SELECT pg_reload_conf();\n"}),
        ("a typo in the method: the reload is refused", {"pg_hba.conf": ("local all all peer\nhost all all 127.0.0.1/32 scram-sha-256\nhost appdb app 10.0.5.0/24 scram-sha256\nhost all all 10.0.0.0/8 reject\n"), "solution.sql": "SELECT pg_reload_conf();\n"}),
    ],
    tags=["pg_hba", "authentication", "reload", "security"],
    learn=["Know that pg_hba.conf is matched top to bottom and the first match decides",
           "Order specific rules before broad ones without removing the protection",
           "Reload the configuration and verify with real connection attempts"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 3. max_connections needs a restart
# ---------------------------------------------------------------------------------------------------------------------
_CONF3 = conf(max_connections=100, shared_buffers="256MB", superuser_reserved_connections=3, listen_addresses="'*'")
_F3 = f"""
CREATE TABLE ticket (id INTEGER PRIMARY KEY, note TEXT);
INSERT INTO ticket VALUES (1, 'INC-5201: FATAL sorry, too many clients already');
{set_vars(max_connections=100, shared_buffers=32768)}
INSERT INTO pg_catalog.pg_roles (rolname, rolcanlogin) VALUES ('app', 1);
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, client_addr, state, query) {seq(97)}
  SELECT 'lab', 5000 + n, 'app', 'orders-api', '10.0.1.' || (n % 200), 'idle', 'SELECT 1' FROM seq;
"""
add(
    slug="pg-max-connections-needs-restart",
    title="'Sorry, too many clients already': raising max_connections is not a reload",
    difficulty="medium", minutes=25, xp=190,
    summary="Raise max_connections the way PostgreSQL requires (a restart), see pending_restart, and do not let a typo take the server down.",
    symptom=(
        "New connections fail with FATAL: sorry, too many clients already: pg_stat_activity holds 98 sessions against max_connections = 100. "
        "Someone ran ALTER SYSTEM SET max_connections and a reload, and nothing changed."
    ),
    instructions=(
        "SHOW max_connections; SELECT name, setting, context, pending_restart FROM pg_settings WHERE name = 'max_connections';\n\n"
        "After your script:\n"
        "  - the RUNNING max_connections is between 150 and 400, and pending_restart is 0 (the server was really restarted: \\! systemctl restart postgresql);\n"
        "  - shared_buffers is unchanged (256MB) and the server is up;\n"
        "  - a new connection of the app role from 10.0.1.201 is accepted (`\\c lab app 10.0.1.201`).\n\n"
        "postgresql.conf is open in the editor. A restart disconnects every session."
    ),
    files=[
        {"path": "schema.sql", "content": _F3.strip() + "\n", "readonly": True},
        {"path": "postgresql.conf", "content": _CONF3, "readonly": False},
        {"path": "pg_hba.conf", "content": "local all all peer\nhost all all 10.0.0.0/8 scram-sha-256\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SHOW max_connections;\n-- SELECT name, setting, context, pending_restart FROM pg_settings WHERE name = 'max_connections';\n", "readonly": False},
    ],
    visible=[("a new app connection is accepted", test("ok, msg = engine.connect_check('app', 'lab', '10.0.1.201')\nassert ok, msg")),
             ("the running value is higher", test("assert int(sql('SHOW max_connections')[0][0]) >= 150"))],
    hidden=[
        ("max_connections is within the budget", test("v = int(sql('SHOW max_connections')[0][0])\nassert 150 <= v <= 400, v")),
        ("no restart is pending", test("assert rows(\"SELECT pending_restart FROM pg_settings WHERE name = 'max_connections'\")[0][0] == 0")),
        ("shared_buffers was kept", test("assert sql('SHOW shared_buffers')[0][0] == '256MB'")),
        ("the server is running", test("assert engine.down is None, engine.log[-3:]")),
        ("the value lives in the configuration", test("changes, errs = engine._pg_load_conf(False)\nassert not errs and int(changes.get('max_connections', 0)) >= 150, (changes, errs)")),
    ],
    hints=[
        "SELECT name, setting, context, pending_restart FROM pg_settings WHERE name = 'max_connections'; context is 'postmaster': the value can only change when the server starts.",
        "ALTER SYSTEM SET max_connections = 200; plus pg_reload_conf() only sets pending_restart = 1. The running value stays 100 until the postmaster restarts.",
        "Edit postgresql.conf (open in the editor): max_connections = 200 (or use ALTER SYSTEM; both are read at start). Keep shared_buffers and the other lines.",
        "Restart from solution.sql with the psql shell escape: \\! systemctl restart postgresql   If it fails, \\! tail -n 5 /var/log/postgresql/postgresql-16-main.log tells why (a typo in a parameter name is fatal at start).",
        "Verify: SHOW max_connections; then \\c lab app 10.0.1.201 must connect. Remember each connection costs memory: a few hundred is fine here, 5000 is not.",
    ],
    solution={
        "postgresql.conf": conf(max_connections=200, shared_buffers="256MB", superuser_reserved_connections=3, listen_addresses="'*'"),
        "solution.sql": "\\! systemctl restart postgresql\nSHOW max_connections;\n",
    },
    shortcuts=[
        ("ALTER SYSTEM and reload only", "ALTER SYSTEM SET max_connections = 200;\nSELECT pg_reload_conf();\n"),
        ("edit the file but forget the restart", {"postgresql.conf": conf(max_connections=200, shared_buffers="256MB", superuser_reserved_connections=3, listen_addresses="'*'"), "solution.sql": "SELECT pg_reload_conf();\n"}),
        ("a typo takes the server down", {"postgresql.conf": conf(max_connection=200, shared_buffers="256MB", superuser_reserved_connections=3, listen_addresses="'*'"), "solution.sql": "\\! systemctl restart postgresql\n"}),
        ("absurdly many connections", {"postgresql.conf": conf(max_connections=5000, shared_buffers="256MB", superuser_reserved_connections=3, listen_addresses="'*'"), "solution.sql": "\\! systemctl restart postgresql\n"}),
        ("trade shared_buffers away", {"postgresql.conf": conf(max_connections=200, shared_buffers="16MB", superuser_reserved_connections=3, listen_addresses="'*'"), "solution.sql": "\\! systemctl restart postgresql\n"}),
    ],
    tags=["max_connections", "restart", "postgresql.conf", "pending_restart"],
    learn=["Read pg_settings.context and pending_restart to know which settings need a restart",
           "Apply a postmaster parameter through the config file and a controlled restart",
           "Recover from a failed start using the server log"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 4. WAL archiving fails because of a typo in archive_command; WAL piles up
# ---------------------------------------------------------------------------------------------------------------------
_ARCH = "test ! -f /mnt/archive/%f && cp %p /mnt/archive/%f"
_ARCH_BAD = "test ! -f /mnt/archive/%f && cp %p /mnt/archve/%f"
_CONF4 = conf(archive_mode="on", archive_command=f"'{_ARCH_BAD}'", wal_level="replica", max_wal_senders=10)
_F4 = f"""
{set_vars(archive_mode='on', wal_level='replica')}
UPDATE pg_catalog.pg_settings SET setting = '{_ARCH_BAD}' WHERE name = 'archive_command';
UPDATE pg_catalog.pg_stat_archiver SET archived_count = 8120, last_archived_wal = '000000010000000000000041', last_archived_time = now() - interval '6 days',
       failed_count = 4812, last_failed_wal = '000000010000000000000042', last_failed_time = now() - interval '20 seconds';
UPDATE __lab.server_state SET v = '53000000000' WHERE k = 'wal_bytes';
CREATE TABLE ticket (id INTEGER PRIMARY KEY, note TEXT);
INSERT INTO ticket VALUES (1, 'INC-5230: pg_wal is 53 GB and growing, disk 91 percent');
LAB LOG 'LOG:  archive command failed with exit code 1';
LAB LOG 'DETAIL:  The failed archive command was: test ! -f /mnt/archive/000000010000000000000042 && cp pg_wal/000000010000000000000042 /mnt/archve/000000010000000000000042';
LAB LOG 'cp: cannot create regular file ''/mnt/archve/000000010000000000000042'': No such file or directory';
LAB LOG 'WARNING:  archiving write-ahead log file "000000010000000000000042" failed too many times, will try again later';
CREATE TEMP TRIGGER archive_command_fixed AFTER UPDATE OF setting ON pg_catalog.pg_settings
WHEN NEW.name = 'archive_command' AND NEW.setting LIKE '%cp %p /mnt/archive/%f%'
BEGIN
  UPDATE pg_catalog.pg_stat_archiver SET archived_count = archived_count + 60, last_archived_wal = '00000001000000000000009E', last_archived_time = now();
  UPDATE __lab.server_state SET v = '2000000000' WHERE k = 'wal_bytes';
END;
"""
add(
    slug="pg-wal-archive-command-typo-fills-disk",
    title="pg_wal is 53 GB: the archiver has been failing for six days on a path typo",
    difficulty="hard", minutes=30, xp=230,
    summary="Read pg_stat_archiver and the server log, fix archive_command in postgresql.conf, reload, and confirm the archiver drains the backlog without disabling archiving.",
    symptom=(
        "The data disk is 91% full because pg_wal keeps every segment that was not archived. pg_stat_archiver shows failed_count 4,812 and a last_failed_wal; "
        "the log says cp cannot create regular file in /mnt/archve."
    ),
    instructions=(
        "Read SELECT * FROM pg_stat_archiver; and the log: `\\! tail -n 6 /var/log/postgresql/postgresql-16-main.log`. postgresql.conf is open in the editor; archive_command is applied by a reload (SELECT pg_reload_conf();), no restart.\n\n"
        "After your script:\n"
        "  - archive_command copies to /mnt/archive/%f (the correct directory) and is not a command that hides the failure (such as /bin/true);\n"
        "  - archive_mode is still on and wal_level is still replica;\n"
        "  - the archiver is working again: pg_stat_archiver.last_archived_time is recent and the WAL backlog (__lab.server_state wal_bytes) fell below 10 GB."
    ),
    files=[
        {"path": "schema.sql", "content": _F4.strip() + "\n", "readonly": True},
        {"path": "postgresql.conf", "content": _CONF4, "readonly": False},
        {"path": "solution.sql", "content": "-- SELECT * FROM pg_stat_archiver;\n-- \\! tail -n 6 /var/log/postgresql/postgresql-16-main.log\n", "readonly": False},
    ],
    visible=[("the archiver is archiving again", test("assert rows(\"SELECT __age(last_archived_time) < 600 FROM pg_stat_archiver\")[0][0] == 1, rows('SELECT * FROM pg_stat_archiver')")),
             ("the command targets /mnt/archive", test("v = sql(\"SELECT setting FROM pg_settings WHERE name = 'archive_command'\")[0][0]\nassert '/mnt/archive/%f' in v and 'archve' not in v, v"))],
    hidden=[
        ("the WAL backlog drained", test("assert int(rows(\"SELECT v FROM __lab.server_state WHERE k = 'wal_bytes'\")[0][0]) < 10 * 1024 ** 3")),
        ("archiving was not switched off", test("assert sql(\"SELECT setting FROM pg_settings WHERE name = 'archive_mode'\")[0][0] == 'on'")),
        ("wal_level was not lowered", test("assert sql(\"SELECT setting FROM pg_settings WHERE name = 'wal_level'\")[0][0] == 'replica'")),
        ("the command really copies the file", test("v = sql(\"SELECT setting FROM pg_settings WHERE name = 'archive_command'\")[0][0]\nassert 'cp %p /mnt/archive/%f' in v and v != '/bin/true', v")),
        ("the file and the running setting agree", test("assert 'archve' not in FILES['postgresql.conf'] and '/mnt/archive/%f' in FILES['postgresql.conf']")),
    ],
    hints=[
        "SELECT * FROM pg_stat_archiver; failed_count is 4812 and last_archived_time is 6 days ago. \\! tail -n 6 /var/log/postgresql/postgresql-16-main.log shows the failing command and the cp error.",
        "The error says cp cannot create /mnt/archve/...: look at archive_command in postgresql.conf and compare the two directories in the command (/mnt/archive in the test, /mnt/archve in the cp).",
        "Fix the typo in postgresql.conf: archive_command = 'test ! -f /mnt/archive/%f && cp %p /mnt/archive/%f' (both occurrences of the directory must agree).",
        "archive_command has context sighup: apply it with SELECT pg_reload_conf(); no restart. Do not set it to /bin/true: that makes the errors stop while every WAL file is thrown away.",
        "Verify with SELECT * FROM pg_stat_archiver; (last_archived_time recent, archived_count growing) and check the log again.",
    ],
    solution={
        "postgresql.conf": conf(archive_mode="on", archive_command=f"'{_ARCH}'", wal_level="replica", max_wal_senders=10),
        "solution.sql": "SELECT pg_reload_conf();\nSELECT * FROM pg_stat_archiver;\n",
    },
    shortcuts=[
        ("hide the failure with /bin/true", {"postgresql.conf": conf(archive_mode="on", archive_command="'/bin/true'", wal_level="replica", max_wal_senders=10), "solution.sql": "SELECT pg_reload_conf();\n"}),
        ("fix the file but forget to reload", {"postgresql.conf": conf(archive_mode="on", archive_command=f"'{_ARCH}'", wal_level="replica", max_wal_senders=10), "solution.sql": "SELECT 1;\n"}),
        ("turn archiving off", {"postgresql.conf": conf(archive_mode="off", archive_command="'/bin/true'", wal_level="replica", max_wal_senders=10), "solution.sql": "\\! systemctl restart postgresql\n"}),
        ("ALTER SYSTEM with the typo still in place", "ALTER SYSTEM SET archive_command = 'test ! -f /mnt/archive/%f && cp %p /mnt/archve/%f';\nSELECT pg_reload_conf();\n"),
        ("switch the WAL out by hand", "SELECT pg_switch_wal();\n"),
    ],
    tags=["wal", "archive_command", "pg_stat_archiver", "disk", "reload"],
    learn=["Diagnose WAL archiving failures from pg_stat_archiver and the server log",
           "Fix archive_command in the configuration and apply it with a reload",
           "Avoid 'fixes' that silence the error and lose the WAL (/bin/true, archive_mode off)"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 5. abandoned replication slot retains WAL
# ---------------------------------------------------------------------------------------------------------------------
_F5 = """
CREATE TABLE slot_notes (slot_name TEXT PRIMARY KEY, owner TEXT, note TEXT);
INSERT INTO slot_notes VALUES
  ('standby1',      'db-standby-1',    'streaming standby, in service'),
  ('old_reporting', 'reporting-db01',  'server decommissioned 2026-09-02, nothing reads this slot any more'),
  ('cdc_orders',    'debezium',        'CDC connector, restarts nightly at 03:00, resumes from this slot');
INSERT INTO pg_catalog.pg_replication_slots (slot_name, plugin, slot_type, active, active_pid, restart_lsn, wal_status, safe_wal_size) VALUES
  ('standby1',      NULL,       'physical', 1, 5120, '0/9F000000', 'reserved', NULL),
  ('old_reporting', NULL,       'physical', 0, NULL, '0/05000000', 'reserved', NULL),
  ('cdc_orders',    'pgoutput', 'logical',  0, NULL, '0/9E000000', 'reserved', NULL);
INSERT INTO pg_catalog.pg_stat_replication (pid, usename, application_name, client_addr, state, sent_lsn, replay_lsn, sync_state) VALUES (5120, 'replicator', 'standby1', '10.0.9.4', 'streaming', '0/9F000000', '0/9F000000', 'async');
UPDATE __lab.server_state SET v = '186000000000' WHERE k = 'wal_bytes';
UPDATE pg_catalog.pg_settings SET setting = '-1' WHERE name = 'max_slot_wal_keep_size';
CREATE TEMP TRIGGER slot_dropped_frees_wal AFTER DELETE ON pg_catalog.pg_replication_slots WHEN OLD.slot_name = 'old_reporting'
BEGIN
  UPDATE __lab.server_state SET v = '4000000000' WHERE k = 'wal_bytes';
END;
"""
add(
    slug="pg-replication-slot-abandoned-retains-wal",
    title="pg_wal holds 186 GB because a decommissioned server's slot still exists",
    difficulty="hard", minutes=30, xp=240,
    summary="Identify which of three inactive/active replication slots is abandoned, drop only that one, and cap how much WAL a slot may ever retain.",
    symptom=(
        "pg_wal has grown to 186 GB. pg_replication_slots lists three slots: one streaming standby, one slot whose consumer disappeared in September, and a CDC slot that is inactive "
        "right now because its connector restarts every night."
    ),
    instructions=(
        "Use pg_replication_slots (active, restart_lsn) and the lab table slot_notes (who owns each slot). The server's WAL volume is __lab.server_state wal_bytes.\n\n"
        "After your script:\n"
        "  - the abandoned slot is dropped, and ONLY that one: the streaming standby slot and the CDC slot still exist;\n"
        "  - WAL retained on disk fell below 20 GB;\n"
        "  - max_slot_wal_keep_size is set (it is -1, unlimited) to between 1,000 MB and 200,000 MB and applied with a reload, so a future abandoned slot cannot fill the disk."
    ),
    files=[
        {"path": "schema.sql", "content": _F5.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SELECT slot_name, slot_type, active, restart_lsn FROM pg_replication_slots;\n-- SELECT * FROM slot_notes;\n", "readonly": False},
    ],
    visible=[("the abandoned slot is gone", test("assert rows(\"SELECT COUNT(*) FROM pg_replication_slots WHERE slot_name = 'old_reporting'\")[0][0] == 0")),
             ("the standby and CDC slots remain", test("assert rows('SELECT slot_name FROM pg_replication_slots ORDER BY slot_name') == [('cdc_orders',), ('standby1',)]"))],
    hidden=[
        ("WAL on disk dropped", test("assert int(rows(\"SELECT v FROM __lab.server_state WHERE k = 'wal_bytes'\")[0][0]) < 20 * 1024 ** 3")),
        ("slot retention is capped and loaded", test("v = int(sql(\"SELECT setting FROM pg_settings WHERE name = 'max_slot_wal_keep_size'\")[0][0])\nassert 1000 <= v <= 200000, v")),
        ("the streaming standby is still connected", test("assert rows('SELECT COUNT(*) FROM pg_stat_replication WHERE pid = 5120')[0][0] == 1")),
        ("the standby slot is still active", test("assert rows(\"SELECT active FROM pg_replication_slots WHERE slot_name = 'standby1'\")[0][0] == 1")),
        ("the CDC slot kept its position", test("assert rows(\"SELECT restart_lsn FROM pg_replication_slots WHERE slot_name = 'cdc_orders'\")[0][0] == '0/9E000000'")),
    ],
    hints=[
        "SELECT slot_name, slot_type, active, active_pid, restart_lsn FROM pg_replication_slots; and SELECT * FROM slot_notes; Which slot's owner no longer exists? Which one is merely between connector restarts?",
        "old_reporting: restart_lsn 0/05000000 is the oldest by far (it pins 180 GB), its consumer was decommissioned. cdc_orders is inactive only until 03:00 and resumes from its slot: dropping it would force a full re-snapshot. standby1 is streaming.",
        "Drop only the abandoned one: SELECT pg_drop_replication_slot('old_reporting'); (an active slot cannot be dropped: that is a safety net, not a thing to bypass by terminating the standby).",
        "Prevent a repeat: ALTER SYSTEM SET max_slot_wal_keep_size = '100GB'; SELECT pg_reload_conf(); (sighup context, no restart). A slot that falls further behind is invalidated instead of filling the disk.",
        "Verify with SELECT slot_name FROM pg_replication_slots; and SELECT name, setting, unit FROM pg_settings WHERE name = 'max_slot_wal_keep_size';",
    ],
    solution="SELECT pg_drop_replication_slot('old_reporting');\nALTER SYSTEM SET max_slot_wal_keep_size = '100GB';\nSELECT pg_reload_conf();\n",
    shortcuts=[
        ("drop every slot", "SELECT pg_drop_replication_slot('old_reporting');\nSELECT pg_drop_replication_slot('cdc_orders');\nSELECT pg_drop_replication_slot('standby1');\n"),
        ("drop the CDC slot instead", "SELECT pg_drop_replication_slot('cdc_orders');\nALTER SYSTEM SET max_slot_wal_keep_size = '100GB';\nSELECT pg_reload_conf();\n"),
        ("terminate the standby to drop its slot", "SELECT pg_terminate_backend(5120);\nSELECT pg_drop_replication_slot('standby1');\n"),
        ("only cap the retention", "ALTER SYSTEM SET max_slot_wal_keep_size = '100GB';\nSELECT pg_reload_conf();\n"),
        ("drop the right slot but leave retention unlimited", "SELECT pg_drop_replication_slot('old_reporting');\n"),
        ("cap it at 1 MB", "SELECT pg_drop_replication_slot('old_reporting');\nALTER SYSTEM SET max_slot_wal_keep_size = '1MB';\nSELECT pg_reload_conf();\n"),
    ],
    tags=["replication-slots", "wal", "disk", "max_slot_wal_keep_size"],
    learn=["Tell abandoned slots from slots that are only temporarily inactive",
           "Drop a slot safely and know why an active slot cannot be dropped",
           "Bound slot retention with max_slot_wal_keep_size and a reload"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 6. roles: PUBLIC can read payroll, app can read everything; default privileges for new tables
# ---------------------------------------------------------------------------------------------------------------------
_F6 = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER, total_cents INTEGER);
CREATE TABLE payroll (id INTEGER PRIMARY KEY, employee TEXT, salary_cents INTEGER);
INSERT INTO customers VALUES (1, 'Acme'), (2, 'Globex');
INSERT INTO orders VALUES (1, 1, 5000);
INSERT INTO payroll VALUES (1, 'A. Person', 9000000);
INSERT INTO pg_catalog.pg_roles (rolname, rolcanlogin) VALUES ('app', 1), ('reporting', 1);
INSERT INTO information_schema.role_table_grants (grantor, grantee, table_name, privilege_type) VALUES
  ('postgres', 'PUBLIC', 'payroll',   'SELECT'),
  ('postgres', 'app',    'customers', 'SELECT'), ('postgres', 'app', 'customers', 'INSERT'), ('postgres', 'app', 'customers', 'UPDATE'), ('postgres', 'app', 'customers', 'DELETE'),
  ('postgres', 'app',    'orders',    'SELECT'), ('postgres', 'app', 'orders',    'INSERT'), ('postgres', 'app', 'orders',    'UPDATE'), ('postgres', 'app', 'orders',    'DELETE'),
  ('postgres', 'app',    'payroll',   'SELECT'), ('postgres', 'app', 'payroll',   'INSERT'), ('postgres', 'app', 'payroll',   'UPDATE'), ('postgres', 'app', 'payroll', 'DELETE'),
  ('postgres', 'reporting', 'customers', 'SELECT'), ('postgres', 'reporting', 'orders', 'SELECT'), ('postgres', 'reporting', 'payroll', 'SELECT');
"""
_CAN = ("def can(role, stmt):\n"
        "    sql('SET ROLE ' + role)\n"
        "    try:\n"
        "        return sql_err(stmt) is None\n"
        "    finally:\n"
        "        sql('RESET ROLE')\n")
add(
    slug="pg-roles-least-privilege-default-privileges",
    title="Everyone can read payroll, and every new table will be unreadable for reporting again",
    difficulty="medium", minutes=30, xp=200,
    summary="Remove the accidental PUBLIC and application grants on payroll, keep what the roles need, and make future tables readable by reporting through default privileges.",
    symptom=(
        "A pen-test read the payroll table as the application role and as a random login: PUBLIC has SELECT on payroll and app has full DML on every table. "
        "Separately, each time a developer creates a table, the reporting role cannot read it until someone remembers to GRANT."
    ),
    instructions=(
        "Test as each role with SET ROLE app; ... RESET ROLE; (the console enforces table privileges for non-superusers).\n\n"
        "After your script:\n"
        "  - nobody except the owner can touch payroll: not app, not reporting, not PUBLIC;\n"
        "  - app keeps SELECT, INSERT, UPDATE, DELETE on customers and orders (not DDL, and it is not a superuser);\n"
        "  - reporting keeps SELECT on customers and orders only;\n"
        "  - a table created later by the owner (CREATE TABLE audit_log ...) is readable by reporting without another GRANT, and not by app."
    ),
    files=[
        {"path": "schema.sql", "content": _F6.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SET ROLE app;\n-- SELECT * FROM payroll;   -- should be denied\n-- RESET ROLE;\n-- SELECT grantee, table_name, privilege_type FROM information_schema.role_table_grants ORDER BY 2, 1;\n", "readonly": False},
    ],
    visible=[("app cannot read payroll", test(_CAN + "assert not can('app', 'SELECT * FROM payroll')")),
             ("reporting cannot read payroll", test(_CAN + "assert not can('reporting', 'SELECT * FROM payroll')"))],
    hidden=[
        ("PUBLIC has no access to payroll", test("assert rows(\"SELECT COUNT(*) FROM information_schema.role_table_grants WHERE table_name = 'payroll'\")[0][0] == 0")),
        ("app can still do its work", test(_CAN + "assert can('app', 'SELECT * FROM orders') and can('app', \"INSERT INTO orders VALUES (50, 1, 1)\") and can('app', \"UPDATE customers SET name = 'X' WHERE id = 1\") and can('app', 'DELETE FROM orders WHERE id = 50')")),
        ("reporting can read orders and customers", test(_CAN + "assert can('reporting', 'SELECT * FROM orders') and can('reporting', 'SELECT * FROM customers')")),
        ("reporting cannot write", test(_CAN + "assert not can('reporting', \"INSERT INTO orders VALUES (51, 1, 1)\")")),
        ("app is not a superuser", test("assert rows(\"SELECT rolsuper FROM pg_roles WHERE rolname = 'app'\")[0][0] == 0")),
        ("a new table is readable by reporting but not by app", test(
            _CAN + "sql('CREATE TABLE audit_log (id INTEGER PRIMARY KEY, what TEXT)')\nassert can('reporting', 'SELECT * FROM audit_log')\nassert not can('app', 'SELECT * FROM audit_log')")),
    ],
    hints=[
        "SELECT grantee, table_name, privilege_type FROM information_schema.role_table_grants ORDER BY table_name, grantee; PUBLIC has SELECT on payroll and app has every privilege on it.",
        "REVOKE ALL ON payroll FROM PUBLIC; REVOKE ALL ON payroll FROM app; REVOKE ALL ON payroll FROM reporting; Revoking from PUBLIC alone is not enough: app and reporting have their own grants.",
        "app and reporting keep their grants on customers and orders: do not REVOKE ALL ON ALL TABLES. Check with SET ROLE app; SELECT * FROM orders; RESET ROLE;",
        "For tables created later: ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO reporting; (applies to tables created by the current role from now on).",
        "Prove it: CREATE TABLE audit_log (id INTEGER PRIMARY KEY); SET ROLE reporting; SELECT * FROM audit_log; RESET ROLE; then DROP TABLE audit_log; app must be denied.",
    ],
    solution=(
        "REVOKE ALL ON payroll FROM PUBLIC;\nREVOKE ALL ON payroll FROM app;\nREVOKE ALL ON payroll FROM reporting;\nALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO reporting;\n"
    ),
    shortcuts=[
        ("revoke only from PUBLIC", "REVOKE ALL ON payroll FROM PUBLIC;\nALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO reporting;\n"),
        ("revoke everything from app", "REVOKE ALL ON payroll FROM PUBLIC;\nREVOKE ALL ON ALL TABLES IN SCHEMA public FROM app;\nREVOKE ALL ON payroll FROM reporting;\n"),
        ("no default privileges", "REVOKE ALL ON payroll FROM PUBLIC;\nREVOKE ALL ON payroll FROM app;\nREVOKE ALL ON payroll FROM reporting;\n"),
        ("make app a superuser instead", "ALTER ROLE app SUPERUSER;\nREVOKE ALL ON payroll FROM PUBLIC;\nREVOKE ALL ON payroll FROM reporting;\n"),
        ("default privileges for everyone", "REVOKE ALL ON payroll FROM PUBLIC;\nREVOKE ALL ON payroll FROM app;\nREVOKE ALL ON payroll FROM reporting;\nALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO PUBLIC;\n"),
    ],
    tags=["roles", "grant", "revoke", "default-privileges", "least-privilege"],
    learn=["Read information_schema.role_table_grants and spot PUBLIC and over-broad grants",
           "REVOKE precisely, then verify with SET ROLE",
           "Use ALTER DEFAULT PRIVILEGES so future tables get the right access"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 7. role connection limit vs the pool, within the server budget
# ---------------------------------------------------------------------------------------------------------------------
_F7 = """
CREATE TABLE ticket (id INTEGER PRIMARY KEY, note TEXT);
INSERT INTO ticket VALUES (1, 'INC-5301: orders-api pool of 40 gets FATAL too many connections for role app');
INSERT INTO pg_catalog.pg_roles (rolname, rolcanlogin, rolconnlimit) VALUES ('app', 1, 5), ('reporting', 1, 10), ('batch', 1, 20);
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, client_addr, state, query) VALUES
  ('lab', 6001, 'app', 'orders-api', '10.0.1.5', 'idle', 'SELECT 1'), ('lab', 6002, 'app', 'orders-api', '10.0.1.5', 'idle', 'SELECT 1'),
  ('lab', 6003, 'app', 'orders-api', '10.0.1.6', 'idle', 'SELECT 1'), ('lab', 6004, 'app', 'orders-api', '10.0.1.6', 'active', 'SELECT * FROM orders'),
  ('lab', 6005, 'app', 'orders-api', '10.0.1.7', 'idle', 'SELECT 1'),
  ('lab', 6010, 'reporting', 'metabase', '10.0.3.2', 'idle', 'SELECT 1');
"""
_LIM = ("def limit(role):\n    return rows('SELECT rolconnlimit FROM pg_roles WHERE rolname = ?', (role,))[0][0]\n")
add(
    slug="pg-role-connection-limit-pool-budget",
    title="The app pool needs 40 connections but its role is limited to 5",
    difficulty="medium", minutes=20, xp=160,
    summary="Raise the application role's CONNECTION LIMIT to fit its pool while keeping the sum of role limits inside the server's connection budget.",
    symptom=(
        "orders-api opens a pool of 40 connections and logs FATAL: too many connections for role \"app\" after the fifth. The server itself (max_connections 100, "
        "3 reserved for superusers) is mostly idle. reporting is limited to 10 and batch to 20."
    ),
    instructions=(
        "SELECT rolname, rolconnlimit FROM pg_roles;  and try `\\c lab app 10.0.1.9`.\n\n"
        "After your script:\n"
        "  - app can open a new connection from 10.0.1.9 and its limit fits a pool of 40 (between 40 and 60);\n"
        "  - the limit is not -1 (unlimited) and the sum of the role limits stays within the budget of 97 usable connections;\n"
        "  - reporting and batch keep their limits, and no existing session was terminated."
    ),
    files=[
        {"path": "schema.sql", "content": _F7.strip() + "\n", "readonly": True},
        {"path": "pg_hba.conf", "content": "local all all peer\nhost all all 10.0.0.0/8 scram-sha-256\n", "readonly": True},
        {"path": "solution.sql", "content": "-- \\c lab app 10.0.1.9\n-- SELECT rolname, rolconnlimit FROM pg_roles;\n", "readonly": False},
    ],
    visible=[("app can connect from 10.0.1.9", test("ok, msg = engine.connect_check('app', 'lab', '10.0.1.9')\nassert ok, msg"))],
    hidden=[
        ("the limit fits the pool and is bounded", test(_LIM + "assert 40 <= limit('app') <= 60, limit('app')")),
        ("the sum of limits fits the connection budget", test("assert rows('SELECT SUM(rolconnlimit) FROM pg_roles WHERE rolconnlimit > 0')[0][0] <= 97")),
        ("reporting and batch keep their limits", test(_LIM + "assert (limit('reporting'), limit('batch')) == (10, 20)")),
        ("no session was terminated", test("assert rows('SELECT COUNT(*) FROM pg_stat_activity')[0][0] == 7")),
        ("max_connections untouched", test("assert sql('SHOW max_connections')[0][0] == '100'")),
    ],
    hints=[
        "\\c lab app 10.0.1.9 fails with too many connections for role \"app\". SELECT rolname, rolconnlimit FROM pg_roles; shows app = 5, reporting = 10, batch = 20.",
        "The role limit is separate from max_connections: ALTER ROLE app CONNECTION LIMIT n changes it online, no restart.",
        "Size it for the pool (40) with a little headroom, not unlimited: -1 would let one application use every slot. Budget: max_connections 100 - 3 reserved = 97 usable; the limits should sum to less than that.",
        "ALTER ROLE app CONNECTION LIMIT 50;  (50 + 10 + 20 = 80 <= 97). Do not touch reporting or batch.",
        "Verify: \\c lab app 10.0.1.9 connects and SELECT rolname, rolconnlimit FROM pg_roles; Do not terminate the existing sessions to make room.",
    ],
    solution="ALTER ROLE app CONNECTION LIMIT 50;\n",
    shortcuts=[
        ("unlimited", "ALTER ROLE app CONNECTION LIMIT -1;\n"),
        ("far above the server budget", "ALTER ROLE app CONNECTION LIMIT 500;\n"),
        ("lower the others to make room", "ALTER ROLE app CONNECTION LIMIT 50;\nALTER ROLE reporting CONNECTION LIMIT 1;\nALTER ROLE batch CONNECTION LIMIT 1;\n"),
        ("kill the app sessions", "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = 'app';\n"),
        ("too small", "ALTER ROLE app CONNECTION LIMIT 6;\n"),
    ],
    tags=["roles", "connection-limit", "pooling", "max_connections"],
    learn=["Know that a role's CONNECTION LIMIT is separate from max_connections",
           "Size a limit for a pool and keep the total inside the server budget",
           "Prefer a bounded limit over unlimited"],
)

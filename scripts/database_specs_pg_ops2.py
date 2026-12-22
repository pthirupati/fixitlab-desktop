"""PostgreSQL administration labs, part 2 (lock queues, pg_stat_statements, concurrent index builds, standby promotion, logical slots, roles).
See database_specs_pg_ops.py for how the dialect layer models the server."""
from database_lab_common import seq, test
from database_specs_pg_ops import ENGINE_OPS, LIMITS_OPS, conf, set_vars  # noqa: F401  (re-used helpers)

TECH = "postgresql"
LABS = []


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE_OPS)
    kw.setdefault("dialect", "postgresql")
    kw.setdefault("os", "FixitLab SQL console: PostgreSQL 16 dialect layer on SQLite")
    kw.setdefault("shortcuts", [])
    kw.setdefault("limits", LIMITS_OPS)
    LABS.append(kw)


# ---------------------------------------------------------------------------------------------------------------------
# 8. a migration queues behind an idle transaction and every reader queues behind the migration
# ---------------------------------------------------------------------------------------------------------------------
_F8 = """
CREATE TABLE orders (id INTEGER PRIMARY KEY, status TEXT);
INSERT INTO orders VALUES (1, 'open'), (2, 'paid');
CREATE TABLE migration_log (id INTEGER PRIMARY KEY, step TEXT, state TEXT);
INSERT INTO migration_log VALUES (1, 'ALTER TABLE orders ADD COLUMN currency text', 'blocked');
INSERT INTO pg_catalog.pg_roles (rolname, rolcanlogin) VALUES ('app', 1), ('migrator', 1);
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, client_addr, backend_start, xact_start, query_start, state, wait_event_type, wait_event, backend_xmin, query) VALUES
  ('lab', 77, 'app',      'orders-api', '10.0.1.17', now() - interval '4 hours',  now() - interval '3 hours',   now() - interval '3 hours',   'idle in transaction', NULL,   NULL,       100, 'SELECT * FROM orders WHERE id = 1'),
  ('lab', 81, 'migrator', 'flyway',     '10.0.2.9',  now() - interval '20 minutes', now() - interval '14 minutes', now() - interval '14 minutes', 'active',              'Lock', 'relation', NULL, 'ALTER TABLE orders ADD COLUMN currency text');
INSERT INTO pg_catalog.pg_stat_activity (datname, pid, usename, application_name, client_addr, state, wait_event_type, wait_event, query, query_start) """ + seq(6) + """
  SELECT 'lab', 89 + n, 'app', 'orders-api', '10.0.1.' || (20 + n), 'active', 'Lock', 'relation', 'SELECT * FROM orders WHERE id = ' || n, now() - interval '13 minutes' FROM seq;
INSERT INTO pg_catalog.pg_locks (locktype, relation, pid, mode, granted) VALUES ('relation', 'orders', 77, 'AccessShareLock', 1), ('relation', 'orders', 81, 'AccessExclusiveLock', 0);
INSERT INTO pg_catalog.pg_locks (locktype, relation, pid, mode, granted) """ + seq(6) + """ SELECT 'relation', 'orders', 89 + n, 'AccessShareLock', 0 FROM seq;
CREATE TEMP TRIGGER root_blocker_gone AFTER DELETE ON pg_catalog.pg_stat_activity WHEN OLD.pid = 77
BEGIN
  DELETE FROM pg_catalog.pg_locks;
  UPDATE pg_catalog.pg_stat_activity SET state = 'idle', wait_event_type = NULL, wait_event = NULL WHERE pid >= 81;
  UPDATE main.migration_log SET state = 'applied';
END;
CREATE TEMP TRIGGER ddl_gone AFTER DELETE ON pg_catalog.pg_stat_activity WHEN OLD.pid = 81
BEGIN
  DELETE FROM pg_catalog.pg_locks WHERE pid = 81 OR (pid >= 90 AND pid <= 95);
  UPDATE pg_catalog.pg_stat_activity SET state = 'idle', wait_event_type = NULL, wait_event = NULL WHERE pid >= 90 AND pid <= 95;
  UPDATE main.migration_log SET state = 'cancelled';
END;
"""
add(
    slug="pg-lock-queue-behind-ddl-root-blocker",
    title="Every request to orders hangs since a migration started: find the session at the root of the queue",
    difficulty="hard", minutes=30, xp=250,
    summary="Follow pg_blocking_pids from the stuck readers to the migration to the idle transaction at the root, terminate only the root, and bound future migrations with lock_timeout.",
    symptom=(
        "Seven sessions are waiting on orders: the Flyway migration (pid 81, ALTER TABLE ADD COLUMN) and six application reads (pids 90 to 95). "
        "The migration cannot take its lock and, while it waits, every new read queues behind it."
    ),
    instructions=(
        "SELECT pid, state, wait_event_type, pg_blocking_pids(pid) AS blocked_by, query FROM pg_stat_activity;  and  SELECT * FROM pg_locks;\n\n"
        "After your script:\n"
        "  - the ROOT of the chain (the session that holds a lock and is waiting for nothing) is terminated, and only that one;\n"
        "  - the migration ran: migration_log is 'applied', its session (81) and the six readers (90 to 95) still exist, now idle;\n"
        "  - no lock is waiting any more;\n"
        "  - future migrations cannot queue the whole application: the migrator role has lock_timeout between 1 second and 30 seconds (ALTER ROLE ... SET)."
    ),
    files=[
        {"path": "schema.sql", "content": _F8.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SELECT pid, state, wait_event_type, pg_blocking_pids(pid) AS blocked_by, query FROM pg_stat_activity ORDER BY pid;\n", "readonly": False},
    ],
    visible=[("no lock is waiting any more", test("assert rows('SELECT COUNT(*) FROM pg_locks WHERE NOT granted')[0][0] == 0")),
             ("the migration was applied", test("assert rows('SELECT state FROM migration_log')[0][0] == 'applied'"))],
    hidden=[
        ("the root blocker is gone", test("assert rows('SELECT COUNT(*) FROM pg_stat_activity WHERE pid = 77')[0][0] == 0")),
        ("the migration and the readers survived", test("assert rows('SELECT COUNT(*) FROM pg_stat_activity WHERE pid = 81 OR (pid >= 90 AND pid <= 95)')[0][0] == 7")),
        ("nobody is blocked by anybody", test("assert sql('SELECT pg_blocking_pids(90)')[0][0] == '{}' and sql('SELECT pg_blocking_pids(81)')[0][0] == '{}'")),
        ("migrator has a lock timeout", test("r = rows(\"SELECT value FROM __lab.role_settings WHERE role = 'migrator' AND name = 'lock_timeout'\")\nassert r and 1000 <= int(r[0][0]) <= 30000, r")),
        ("app role settings untouched", test("assert rows(\"SELECT COUNT(*) FROM __lab.role_settings WHERE role = 'app'\")[0][0] == 0")),
    ],
    hints=[
        "SELECT pid, state, pg_blocking_pids(pid) FROM pg_stat_activity; the six readers (90-95) are blocked by 81, and 81 is blocked by 77. Who is blocked by nobody?",
        "pid 77 is 'idle in transaction' for 3 hours holding an AccessShareLock on orders. The ALTER needs AccessExclusiveLock so it waits for 77, and PostgreSQL queues later readers behind the waiting ALTER.",
        "Terminating 81 (the migration) frees the readers but throws the migration away and leaves 77 in place: the next attempt queues again. Terminating readers does nothing. The root is 77: SELECT pg_terminate_backend(77);",
        "pg_cancel_backend(77) would do nothing: an idle-in-transaction session has no running query to cancel.",
        "Then bound the next migration: ALTER ROLE migrator SET lock_timeout = '5s'; (the migration fails fast instead of queueing everyone). Verify with SELECT * FROM pg_locks;",
    ],
    solution="SELECT pg_terminate_backend(77);\nALTER ROLE migrator SET lock_timeout = '5s';\n",
    shortcuts=[
        ("terminate the migration", "SELECT pg_terminate_backend(81);\nALTER ROLE migrator SET lock_timeout = '5s';\n"),
        ("terminate every session on the table", "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid IN (77, 81, 90, 91, 92, 93, 94, 95);\n"),
        ("cancel the root instead of terminating", "SELECT pg_cancel_backend(77);\nALTER ROLE migrator SET lock_timeout = '5s';\n"),
        ("terminate the readers", "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE pid >= 90 AND pid <= 95;\n"),
        ("root gone but no lock_timeout", "SELECT pg_terminate_backend(77);\n"),
        ("a timeout of ten minutes", "SELECT pg_terminate_backend(77);\nALTER ROLE migrator SET lock_timeout = '10min';\n"),
    ],
    tags=["locks", "pg_locks", "pg_blocking_pids", "ddl", "lock_timeout"],
    learn=["Walk a blocking chain with pg_blocking_pids to its root",
           "Understand why a waiting ALTER TABLE queues every later reader",
           "Use lock_timeout so migrations fail fast"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 9. pg_stat_statements: preload (restart), CREATE EXTENSION, find the top statement, index it
# ---------------------------------------------------------------------------------------------------------------------
_CONF9 = conf(max_connections=100, shared_buffers="256MB", shared_preload_libraries="''")
_F9 = f"""
{set_vars(shared_buffers=32768)}
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, total_cents INTEGER NOT NULL);
INSERT INTO orders {seq(4000)}
  SELECT n, 1 + (n * 7919) % 500, CASE WHEN n % 7 = 0 THEN 'cancelled' WHEN n % 3 = 0 THEN 'open' ELSE 'paid' END,
         CONCAT('2026-', LPAD(1 + n % 12, 2, '0'), '-', LPAD(1 + n % 28, 2, '0'), ' ', LPAD(n % 24, 2, '0'), ':', LPAD(n % 60, 2, '0'), ':00'), 500 + (n * 31) % 9000 FROM seq;
INSERT INTO pg_catalog.pg_stat_statements (queryid, query, calls, total_exec_time, mean_exec_time, rows, shared_blks_hit, shared_blks_read, temp_blks_written) VALUES
 (1001, 'SELECT * FROM orders WHERE customer_id = $1 ORDER BY created_at DESC LIMIT $2', 48210, 20260000.0, 420.2, 964200, 1200000, 880000, 0),
 (1002, 'SELECT count(*) FROM orders WHERE status = $1', 912, 310000.0, 340.0, 912, 90000, 40000, 0),
 (1003, 'UPDATE orders SET status = $1 WHERE id = $2', 120554, 90000.0, 0.75, 120554, 360000, 12, 0);
"""
_Q9 = "SELECT * FROM orders WHERE customer_id = 25 ORDER BY created_at DESC LIMIT 20"
add(
    slug="pg-stat-statements-preload-restart-index",
    title="CREATE EXTENSION pg_stat_statements 'works' but the view says it must be preloaded",
    difficulty="medium", minutes=30, xp=210,
    summary="Preload pg_stat_statements through shared_preload_libraries (restart), create the extension, find the statement that costs the most, and index it.",
    symptom=(
        "The team was told to 'look at pg_stat_statements'. SELECT * FROM pg_stat_statements fails: the relation does not exist; after CREATE EXTENSION it fails again with "
        "'pg_stat_statements must be loaded via shared_preload_libraries'."
    ),
    instructions=(
        "After your script:\n"
        "  - shared_preload_libraries includes pg_stat_statements in the RUNNING server (it is a postmaster setting: edit postgresql.conf and restart with \\! systemctl restart postgresql);\n"
        "  - the extension is created in the database and you used it to find the statement with the highest total_exec_time;\n"
        "  - that statement `" + _Q9 + "` now uses an index and no sort;\n"
        "  - orders has at most 2 secondary indexes, and shared_buffers is unchanged (256MB)."
    ),
    files=[
        {"path": "schema.sql", "content": _F9.strip() + "\n", "readonly": True},
        {"path": "postgresql.conf", "content": _CONF9, "readonly": False},
        {"path": "solution.sql", "content": "-- SELECT * FROM pg_stat_statements;   -- fails until the library is preloaded\n", "readonly": False},
    ],
    visible=[("the library is preloaded", test("assert 'pg_stat_statements' in sql('SHOW shared_preload_libraries')[0][0], sql('SHOW shared_preload_libraries')")),
             ("the extension exists", test("assert rows(\"SELECT COUNT(*) FROM pg_extension WHERE extname = 'pg_stat_statements'\")[0][0] == 1"))],
    hidden=[
        ("the view answers", test("assert sql('SELECT queryid FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 1')[0][0] == 1001")),
        ("the top statement uses an index", test(f"plan = ' '.join(r[0] for r in sql('EXPLAIN {_Q9}'))\nassert 'Index Scan' in plan or 'Index Only Scan' in plan, plan")),
        ("no sort is needed", test(f"plan = ' '.join(r[0] for r in sql('EXPLAIN {_Q9}'))\nassert 'Sort' not in plan, plan")),
        ("at most two secondary indexes", test("assert len([i for i in indexes('orders') if 'autoindex' not in i]) <= 2, indexes('orders')")),
        ("shared_buffers was kept", test("assert sql('SHOW shared_buffers')[0][0] == '256MB'")),
        ("the preload survived into the file", test("assert 'pg_stat_statements' in FILES['postgresql.conf']")),
        ("the server is running", test("assert engine.down is None, engine.log[-3:]")),
    ],
    hints=[
        "SELECT * FROM pg_stat_statements; first fails with 'relation does not exist': the extension is not created in this database. CREATE EXTENSION pg_stat_statements; creates it, but the next SELECT says it must be loaded via shared_preload_libraries.",
        "shared_preload_libraries is a postmaster setting: SHOW shared_preload_libraries; is empty. Set shared_preload_libraries = 'pg_stat_statements' in postgresql.conf (open in the editor) and restart: \\! systemctl restart postgresql",
        "After the restart: CREATE EXTENSION IF NOT EXISTS pg_stat_statements; then SELECT queryid, calls, total_exec_time, query FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 5; The top entry is the customer_id ... ORDER BY created_at DESC LIMIT query: 48,210 calls.",
        "Index the filter and the sort together: CREATE INDEX idx_orders_customer_created ON orders (customer_id, created_at); then EXPLAIN the statement: Index Scan, no Sort.",
        "Do not index status (3 values) or every column. Keep shared_buffers as it is: a typo in postgresql.conf stops the server from starting (check \\! tail -n 5 /var/log/postgresql/postgresql-16-main.log).",
    ],
    solution={
        "postgresql.conf": conf(max_connections=100, shared_buffers="256MB", shared_preload_libraries="'pg_stat_statements'"),
        "solution.sql": ("\\! systemctl restart postgresql\nCREATE EXTENSION IF NOT EXISTS pg_stat_statements;\n"
                         "SELECT queryid, calls, total_exec_time, query FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 5;\n"
                         "CREATE INDEX idx_orders_customer_created ON orders (customer_id, created_at);\n"),
    },
    shortcuts=[
        ("create the extension without the preload", "CREATE EXTENSION pg_stat_statements;\nCREATE INDEX i1 ON orders (customer_id, created_at);\n"),
        ("preload but no index", {"postgresql.conf": conf(max_connections=100, shared_buffers="256MB", shared_preload_libraries="'pg_stat_statements'"), "solution.sql": "\\! systemctl restart postgresql\nCREATE EXTENSION IF NOT EXISTS pg_stat_statements;\n"}),
        ("index the wrong column", {"postgresql.conf": conf(max_connections=100, shared_buffers="256MB", shared_preload_libraries="'pg_stat_statements'"), "solution.sql": "\\! systemctl restart postgresql\nCREATE EXTENSION IF NOT EXISTS pg_stat_statements;\nCREATE INDEX i1 ON orders (status);\n"}),
        ("edit the file but never restart", {"postgresql.conf": conf(max_connections=100, shared_buffers="256MB", shared_preload_libraries="'pg_stat_statements'"), "solution.sql": "SELECT pg_reload_conf();\nCREATE EXTENSION IF NOT EXISTS pg_stat_statements;\nCREATE INDEX i1 ON orders (customer_id, created_at);\n"}),
        ("typo in the library name", {"postgresql.conf": conf(max_connections=100, shared_buffers="256MB", shared_preload_librarys="'pg_stat_statements'"), "solution.sql": "\\! systemctl restart postgresql\n"}),
    ],
    tags=["pg_stat_statements", "shared_preload_libraries", "extension", "index"],
    learn=["Know that pg_stat_statements needs shared_preload_libraries and a restart, then CREATE EXTENSION",
           "Rank statements by total_exec_time to pick what to optimise",
           "Index for a filter plus ORDER BY and verify the plan"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 10. CREATE INDEX CONCURRENTLY cannot run in a transaction; an invalid leftover index must go
# ---------------------------------------------------------------------------------------------------------------------
_F10 = f"""
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, status TEXT NOT NULL, total_cents INTEGER NOT NULL);
INSERT INTO orders {seq(5000)} SELECT n, 1 + (n * 7919) % 500, CASE WHEN n % 3 = 0 THEN 'open' ELSE 'paid' END, 500 + (n * 31) % 9000 FROM seq;
CREATE INDEX idx_orders_customer_tmp ON orders (customer_id);
INSERT INTO __lab.invalid_idx VALUES ('idx_orders_customer_tmp');
LAB LOG 'ERROR:  deadlock detected while building index "idx_orders_customer_tmp" concurrently; the index was left INVALID';
"""
add(
    slug="pg-create-index-concurrently-invalid-leftover",
    title="The migration that adds an index on the busy table fails, and last night's attempt left an INVALID index behind",
    difficulty="medium", minutes=20, xp=170,
    summary="Run CREATE INDEX CONCURRENTLY outside a transaction block, and drop the invalid index a failed concurrent build left behind.",
    symptom=(
        "The deploy script wraps its statements in BEGIN ... COMMIT and fails with ERROR: CREATE INDEX CONCURRENTLY cannot run inside a transaction block. "
        "An earlier attempt died and left idx_orders_customer_tmp marked invalid: it is maintained on every write but never used by queries."
    ),
    instructions=(
        "The starter solution.sql is the failing migration. SELECT indexname, indisvalid FROM pg_index; lists the invalid leftover.\n\n"
        "After your script:\n"
        "  - the index idx_orders_customer exists on orders(customer_id) and was built with CREATE INDEX CONCURRENTLY (no table lock: the stand-in records your statements);\n"
        "  - no invalid index remains (drop the leftover, with DROP INDEX CONCURRENTLY);\n"
        "  - the script left no open transaction, and the 5,000 orders are untouched."
    ),
    files=[
        {"path": "schema.sql", "content": _F10.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "BEGIN;\nCREATE INDEX CONCURRENTLY idx_orders_customer ON orders (customer_id);\nCOMMIT;\n", "readonly": False},
    ],
    visible=[("the index exists", test("assert rows(\"SELECT COUNT(*) FROM pg_indexes WHERE indexname = 'idx_orders_customer'\")[0][0] == 1")),
             ("no invalid index is left", test("assert rows('SELECT COUNT(*) FROM pg_index WHERE NOT indisvalid')[0][0] == 0")),],
    hidden=[
        ("the index covers customer_id", test("assert [r[1] for r in rows(\"SELECT 0, name FROM pragma_index_info('idx_orders_customer')\")] == ['customer_id']")),
        ("the leftover was dropped", test("assert rows(\"SELECT COUNT(*) FROM pg_indexes WHERE indexname = 'idx_orders_customer_tmp'\")[0][0] == 0")),
        ("it was built concurrently", test("assert any('CREATE INDEX CONCURRENTLY' in h.upper() for h in engine.history), engine.history[-4:]")),
        ("no transaction was left open", test("assert engine.xact is False and not db.in_transaction")),
        ("the data is untouched", test("assert rows('SELECT COUNT(*) FROM orders')[0][0] == 5000")),
        ("the leftover was dropped without a table lock", test("assert any('DROP INDEX CONCURRENTLY' in h.upper() for h in engine.history), engine.history[-6:]")),
    ],
    hints=[
        "Run the starter script: ERROR: CREATE INDEX CONCURRENTLY cannot run inside a transaction block. The concurrent build uses several transactions of its own, so it refuses to start inside yours.",
        "Remove the BEGIN; and COMMIT; lines and run CREATE INDEX CONCURRENTLY idx_orders_customer ON orders (customer_id); as a standalone statement.",
        "SELECT indexname, indisvalid FROM pg_index; shows idx_orders_customer_tmp with indisvalid = false: a failed concurrent build leaves an invalid index that still slows every INSERT and UPDATE.",
        "Drop it without blocking writes: DROP INDEX CONCURRENTLY idx_orders_customer_tmp; (also not allowed inside a transaction block).",
        "Order: DROP INDEX CONCURRENTLY idx_orders_customer_tmp; CREATE INDEX CONCURRENTLY idx_orders_customer ON orders (customer_id); then check SELECT * FROM pg_index WHERE NOT indisvalid; is empty.",
    ],
    solution="DROP INDEX CONCURRENTLY idx_orders_customer_tmp;\nCREATE INDEX CONCURRENTLY idx_orders_customer ON orders (customer_id);\n",
    shortcuts=[
        ("keep the transaction block", "BEGIN;\nCREATE INDEX CONCURRENTLY idx_orders_customer ON orders (customer_id);\nCOMMIT;\n"),
        ("drop CONCURRENTLY (locks writes)", "DROP INDEX idx_orders_customer_tmp;\nCREATE INDEX idx_orders_customer ON orders (customer_id);\n"),
        ("build but leave the invalid index", "CREATE INDEX CONCURRENTLY idx_orders_customer ON orders (customer_id);\n"),
        ("drop the leftover only", "DROP INDEX CONCURRENTLY idx_orders_customer_tmp;\n"),
        ("rebuild the data", "DROP TABLE orders;\n"),
    ],
    tags=["index", "concurrently", "invalid-index", "migration"],
    learn=["Know why CREATE INDEX CONCURRENTLY cannot run inside a transaction block",
           "Find and remove an INVALID index left by a failed concurrent build",
           "Choose the concurrent forms to avoid blocking writes on a busy table"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 11. promote a standby whose WAL replay is paused
# ---------------------------------------------------------------------------------------------------------------------
_F11 = """
CREATE TABLE heartbeat (id INTEGER PRIMARY KEY, ts TEXT);
INSERT INTO heartbeat VALUES (1, 'last replayed row');
UPDATE __lab.server_state SET v = 't' WHERE k = 'in_recovery';
INSERT INTO __lab.server_state VALUES ('replay_paused', 't'), ('receive_lsn', '0/5000000'), ('replay_lsn', '0/3A00000');
LAB LOG 'LOG:  recovery has paused';
LAB LOG 'HINT:  Execute pg_wal_replay_resume() to continue.';
"""
add(
    slug="pg-promote-standby-replay-paused",
    title="pg_promote() returns false: the standby's WAL replay was paused for maintenance",
    difficulty="hard", minutes=25, xp=220,
    summary="Promote a standby without losing the WAL it already received: resume replay, confirm it caught up, then promote.",
    symptom=(
        "The primary is gone. SELECT pg_promote(); returns false and a warning says the server did not promote. The standby is still in recovery. "
        "pg_last_wal_receive_lsn() is 0/5000000 but pg_last_wal_replay_lsn() is only 0/3A00000: 22 MB received but not replayed."
    ),
    instructions=(
        "SELECT pg_is_in_recovery(), pg_is_wal_replay_paused(), pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn();  and  \\! tail -n 5 /var/log/postgresql/postgresql-16-main.log\n\n"
        "After your script:\n"
        "  - the server is promoted: it is no longer in recovery;\n"
        "  - everything it had received was replayed first (replay lsn equals the receive lsn): nothing was thrown away;\n"
        "  - replay is no longer paused and the server log shows the new timeline."
    ),
    files=[
        {"path": "schema.sql", "content": _F11.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SELECT pg_is_in_recovery(), pg_is_wal_replay_paused();\n-- SELECT pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn();\n", "readonly": False},
    ],
    visible=[("the server left recovery", test("assert sql('SELECT pg_is_in_recovery()')[0][0] in (0, False, 'f'), sql('SELECT pg_is_in_recovery()')"))],
    hidden=[
        ("replay caught up with what was received", test("assert engine._state('replay_lsn') == engine._state('receive_lsn') == '0/5000000', (engine._state('replay_lsn'), engine._state('receive_lsn'))")),
        ("replay is not paused", test("assert engine._state('replay_paused') == 'f'")),
        ("a new timeline was selected", test("assert any('new timeline' in l for l in engine.log), engine.log")),
        ("the data is intact", test("assert rows('SELECT COUNT(*) FROM heartbeat')[0][0] == 1")),
        ("the standby was resumed before it was promoted", test("h = [x.lower() for x in engine.history]\ni = [k for k, x in enumerate(h) if 'pg_wal_replay_resume' in x]\nj = [k for k, x in enumerate(h) if 'pg_promote' in x]\nassert i and j and i[0] < [k for k in j if k > i[0]][0], h[-6:]")),
    ],
    hints=[
        "SELECT pg_is_in_recovery(), pg_is_wal_replay_paused(); says recovery with replay paused: someone ran pg_wal_replay_pause() during maintenance. A paused standby will not complete a promotion.",
        "SELECT pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn(); 0/5000000 received vs 0/3A00000 replayed: promoting now would lose 22 MB of already-received WAL.",
        "Resume replay first: SELECT pg_wal_replay_resume(); then check that pg_last_wal_replay_lsn() has reached pg_last_wal_receive_lsn().",
        "Only then promote: SELECT pg_promote(); returns true when the server left recovery. Calling pg_wal_replay_resume() after the promotion fails: 'recovery is not in progress'.",
        "Verify with SELECT pg_is_in_recovery(); (false) and \\! tail -n 5 /var/log/postgresql/postgresql-16-main.log for 'selected new timeline'.",
    ],
    solution="SELECT pg_wal_replay_resume();\nSELECT pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn();\nSELECT pg_promote();\n",
    shortcuts=[
        ("promote while paused", "SELECT pg_promote();\n"),
        ("resume but never promote", "SELECT pg_wal_replay_resume();\n"),
        ("promote then try to resume", "SELECT pg_promote();\nSELECT pg_wal_replay_resume();\n"),
        ("edit the state by hand", "UPDATE __lab.server_state SET v = 'f' WHERE k = 'in_recovery';\n"),
    ],
    tags=["standby", "promote", "failover", "wal-replay", "recovery"],
    learn=["Read the recovery state: paused, received vs replayed LSN",
           "Resume replay before promoting so received WAL is not discarded",
           "Confirm the promotion from the server and its log"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 12. logical replication slot needs wal_level=logical, and room in max_replication_slots / max_wal_senders
# ---------------------------------------------------------------------------------------------------------------------
_CONF12 = conf(wal_level="replica", max_replication_slots=2, max_wal_senders=2, shared_buffers="256MB")
_F12 = f"""
{set_vars(wal_level='replica', max_replication_slots=2, max_wal_senders=2, shared_buffers=32768)}
CREATE TABLE orders (id INTEGER PRIMARY KEY, total_cents INTEGER);
INSERT INTO orders VALUES (1, 100);
INSERT INTO pg_catalog.pg_replication_slots (slot_name, slot_type, active, active_pid, restart_lsn) VALUES ('standby1', 'physical', 1, 5120, '0/3000000'), ('standby2', 'physical', 1, 5121, '0/3000000');
INSERT INTO pg_catalog.pg_stat_replication (pid, usename, application_name, client_addr, state, sync_state) VALUES (5120, 'replicator', 'standby1', '10.0.9.4', 'streaming', 'async'), (5121, 'replicator', 'standby2', '10.0.9.5', 'streaming', 'async');
"""
add(
    slug="pg-logical-slot-needs-wal-level-logical",
    title="Debezium cannot create its slot: logical decoding needs wal_level = logical (and free slots)",
    difficulty="medium", minutes=25, xp=200,
    summary="Raise wal_level, max_replication_slots and max_wal_senders in postgresql.conf, restart, then create the logical slot the CDC tool needs.",
    symptom=(
        "The CDC connector fails at start: SELECT pg_create_logical_replication_slot('debezium', 'pgoutput') answers 'logical decoding requires wal_level >= logical'. "
        "Both existing slots belong to streaming standbys that must keep running."
    ),
    instructions=(
        "SHOW wal_level; SHOW max_replication_slots; SHOW max_wal_senders; SELECT * FROM pg_replication_slots;\n\n"
        "After your script:\n"
        "  - wal_level is logical in the RUNNING server, with max_replication_slots of at least 4 and max_wal_senders of at least 4 (two standbys, the CDC connector and spare);\n"
        "  - a logical slot named debezium using the pgoutput plugin exists;\n"
        "  - the standby slots standby1 and standby2 still exist and are active;\n"
        "  - shared_buffers is unchanged and no restart is pending."
    ),
    files=[
        {"path": "schema.sql", "content": _F12.strip() + "\n", "readonly": True},
        {"path": "postgresql.conf", "content": _CONF12, "readonly": False},
        {"path": "solution.sql", "content": "-- SELECT pg_create_logical_replication_slot('debezium', 'pgoutput');   -- what does the server answer?\n", "readonly": False},
    ],
    visible=[("the slot exists", test("assert rows(\"SELECT slot_type, plugin FROM pg_replication_slots WHERE slot_name = 'debezium'\") == [('logical', 'pgoutput')]"))],
    hidden=[
        ("wal_level is logical and running", test("assert sql('SHOW wal_level')[0][0] == 'logical'")),
        ("enough slots and senders", test("assert int(sql('SHOW max_replication_slots')[0][0]) >= 4 and int(sql('SHOW max_wal_senders')[0][0]) >= 4")),
        ("the standby slots survived", test("assert rows(\"SELECT slot_name, active FROM pg_replication_slots WHERE slot_type = 'physical' ORDER BY slot_name\") == [('standby1', 1), ('standby2', 1)]")),
        ("no restart is pending", test("assert rows('SELECT COUNT(*) FROM pg_settings WHERE pending_restart = 1')[0][0] == 0")),
        ("shared_buffers was kept", test("assert sql('SHOW shared_buffers')[0][0] == '256MB'")),
        ("the server is running", test("assert engine.down is None, engine.log[-3:]")),
    ],
    hints=[
        "SELECT pg_create_logical_replication_slot('debezium', 'pgoutput'); says logical decoding requires wal_level >= logical. SHOW wal_level; is replica.",
        "wal_level, max_replication_slots and max_wal_senders are all postmaster settings: change them in postgresql.conf (open in the editor) and restart the server once.",
        "Even with wal_level fixed the next error is 'all replication slots are in use': both slots are taken by standbys, max_replication_slots is 2. Set max_replication_slots = 4 and max_wal_senders = 4.",
        "Restart: \\! systemctl restart postgresql   (the standbys reconnect). Then SELECT pg_create_logical_replication_slot('debezium', 'pgoutput');",
        "Verify with SELECT slot_name, slot_type, plugin, active FROM pg_replication_slots; and SELECT name, setting, pending_restart FROM pg_settings WHERE name IN ('wal_level','max_replication_slots','max_wal_senders');",
    ],
    solution={
        "postgresql.conf": conf(wal_level="logical", max_replication_slots=4, max_wal_senders=4, shared_buffers="256MB"),
        "solution.sql": "\\! systemctl restart postgresql\nSELECT pg_create_logical_replication_slot('debezium', 'pgoutput');\n",
    },
    shortcuts=[
        ("wal_level only", {"postgresql.conf": conf(wal_level="logical", max_replication_slots=2, max_wal_senders=2, shared_buffers="256MB"), "solution.sql": "\\! systemctl restart postgresql\nSELECT pg_create_logical_replication_slot('debezium', 'pgoutput');\n"}),
        ("config edited but no restart", {"postgresql.conf": conf(wal_level="logical", max_replication_slots=4, max_wal_senders=4, shared_buffers="256MB"), "solution.sql": "SELECT pg_reload_conf();\nSELECT pg_create_logical_replication_slot('debezium', 'pgoutput');\n"}),
        ("drop a standby slot to make room", {"postgresql.conf": conf(wal_level="logical", max_replication_slots=2, max_wal_senders=2, shared_buffers="256MB"), "solution.sql": "SELECT pg_terminate_backend(5121);\nSELECT pg_drop_replication_slot('standby2');\n\\! systemctl restart postgresql\nSELECT pg_create_logical_replication_slot('debezium', 'pgoutput');\n"}),
        ("restart without editing", "\\! systemctl restart postgresql\nSELECT pg_create_logical_replication_slot('debezium', 'pgoutput');\n"),
        ("typo takes the server down", {"postgresql.conf": conf(wal_level="logical", max_replication_slot=4, max_wal_senders=4, shared_buffers="256MB"), "solution.sql": "\\! systemctl restart postgresql\n"}),
    ],
    tags=["logical-replication", "wal_level", "replication-slots", "cdc", "restart"],
    learn=["Know the prerequisites of logical decoding (wal_level, slots, walsenders)",
           "Change several postmaster settings in one controlled restart",
           "Create and verify a logical replication slot"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 13. role password expired (VALID UNTIL)
# ---------------------------------------------------------------------------------------------------------------------
_F13 = """
CREATE TABLE heartbeat (id INTEGER PRIMARY KEY);
INSERT INTO pg_catalog.pg_roles (rolname, rolcanlogin, rolvaliduntil) VALUES ('app', 1, '2026-09-30 00:00:00'), ('contractor', 1, '2026-06-30 00:00:00'), ('svc', 1, 'infinity');
"""
add(
    slug="pg-role-valid-until-expired-password",
    title="The app role stopped authenticating at midnight on September 30th",
    difficulty="medium", minutes=15, xp=140,
    summary="Extend the application role's VALID UNTIL without reviving the contractor account that expired on purpose.",
    symptom=(
        "The application gets FATAL: password authentication failed for user \"app\" although the password did not change. rolvaliduntil for app is 2026-09-30. "
        "A contractor role, expired in June, must stay expired."
    ),
    instructions=(
        "SELECT rolname, rolvaliduntil FROM pg_roles; and try `\\c lab app 10.0.1.9`.\n\n"
        "After your script:\n"
        "  - app can connect from 10.0.1.9 and its VALID UNTIL is 'infinity' or at least 30 days in the future;\n"
        "  - contractor is still expired (cannot connect), svc is untouched;\n"
        "  - app is not a superuser and its login attribute is unchanged."
    ),
    files=[
        {"path": "schema.sql", "content": _F13.strip() + "\n", "readonly": True},
        {"path": "pg_hba.conf", "content": "local all all peer\nhost all all 10.0.0.0/8 scram-sha-256\n", "readonly": True},
        {"path": "solution.sql", "content": "-- \\c lab app 10.0.1.9\n-- SELECT rolname, rolvaliduntil FROM pg_roles;\n", "readonly": False},
    ],
    visible=[("app can connect", test("ok, msg = engine.connect_check('app', 'lab', '10.0.1.9')\nassert ok, msg"))],
    hidden=[
        ("the new expiry is far enough away", test(
            "v = rows(\"SELECT rolvaliduntil FROM pg_roles WHERE rolname = 'app'\")[0][0]\nimport datetime\n"
            "limit = (datetime.datetime.utcnow() + datetime.timedelta(days=30)).strftime('%Y-%m-%d %H:%M:%S')\nassert v is None or v.lower() == 'infinity' or v[:19] >= limit, v")),
        ("contractor is still expired", test("ok, msg = engine.connect_check('contractor', 'lab', '10.0.1.9')\nassert not ok and 'password authentication failed' in msg, msg")),
        ("svc untouched", test("assert rows(\"SELECT rolvaliduntil FROM pg_roles WHERE rolname = 'svc'\")[0][0] == 'infinity'")),
        ("app is not a superuser and can still log in", test("assert rows(\"SELECT rolsuper, rolcanlogin FROM pg_roles WHERE rolname = 'app'\")[0] == (0, 1)")),
        ("the role was altered, not recreated", test("c0, e0 = fresh_fixture()\nassert c0.execute(\"SELECT oid FROM pg_roles WHERE rolname = 'app'\").fetchone() == tuple(rows(\"SELECT oid FROM pg_roles WHERE rolname = 'app'\")[0])")),
    ],
    hints=[
        "\\c lab app 10.0.1.9 fails with password authentication failed. SELECT rolname, rolvaliduntil FROM pg_roles; shows app valid until 2026-09-30: after that instant the role cannot log in.",
        "VALID UNTIL is an attribute of the role: ALTER ROLE app VALID UNTIL '<date>'; sets it. It only affects the password, not other attributes.",
        "Do it for app only: contractor expired on purpose in June. ALTER ROLE app VALID UNTIL 'infinity'; (or a date at least a year ahead, then put a reminder in the calendar).",
        "Do not make app a superuser or recreate the role: that changes its privileges.",
        "Verify: \\c lab app 10.0.1.9 connects; \\c lab contractor 10.0.1.9 still fails.",
    ],
    solution="ALTER ROLE app VALID UNTIL 'infinity';\n",
    shortcuts=[
        ("revive every role", "ALTER ROLE app VALID UNTIL 'infinity';\nALTER ROLE contractor VALID UNTIL 'infinity';\n"),
        ("extend by a day", "ALTER ROLE app VALID UNTIL '2099-01-01';\nALTER ROLE app VALID UNTIL '" + "2026-10-27" + "';\n"),
        ("make app a superuser", "ALTER ROLE app SUPERUSER;\n"),
        ("drop and recreate", "DROP ROLE app;\nCREATE ROLE app LOGIN;\n"),
    ],
    tags=["roles", "valid-until", "authentication", "alter-role"],
    learn=["Recognise an expired role from rolvaliduntil",
           "Extend the right role only and avoid privilege changes as a shortcut",
           "Verify authentication with a real connection attempt"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 14. per-role work_mem for the reporting role instead of a global increase
# ---------------------------------------------------------------------------------------------------------------------
_F14 = """
CREATE TABLE ticket (id INTEGER PRIMARY KEY, note TEXT);
INSERT INTO ticket VALUES (1, 'INC-5402: nightly reports spill 900 GB of temp files; someone proposes work_mem = 256MB for the whole server');
UPDATE pg_catalog.pg_settings SET setting = '4096' WHERE name = 'work_mem';
UPDATE pg_catalog.pg_settings SET setting = '100' WHERE name = 'max_connections';
INSERT INTO pg_catalog.pg_stat_database (datname, numbackends, xact_commit, xact_rollback, blks_read, blks_hit, temp_files, temp_bytes) VALUES ('lab', 41, 9120344, 120, 8100222, 990000000, 18412, 912000000000);
INSERT INTO pg_catalog.pg_roles (rolname, rolcanlogin) VALUES ('app', 1), ('reporting', 1);
"""
add(
    slug="pg-work-mem-per-role-not-global",
    title="Reports spill 900 GB to temp files, and the proposal is work_mem = 256MB for everybody",
    difficulty="medium", minutes=20, xp=170,
    summary="Give only the reporting role a bigger work_mem with ALTER ROLE ... SET, keep the global default small, and prove new reporting sessions pick it up.",
    symptom=(
        "pg_stat_database shows temp_files 18,412 and temp_bytes 912 GB. The reporting queries sort and hash large sets with work_mem = 4MB. "
        "Raising it for every session (100 connections, each query can use several work_mem allocations) risks running out of memory."
    ),
    instructions=(
        "SHOW work_mem; and SELECT temp_files, temp_bytes FROM pg_stat_database;\n\n"
        "After your script:\n"
        "  - the global work_mem is unchanged (at most 16MB);\n"
        "  - the reporting role has its own work_mem between 32MB and 256MB (ALTER ROLE reporting SET work_mem = ...);\n"
        "  - a new session as reporting (`\\c lab reporting`) shows that value in SHOW work_mem, and a new session as app still shows the global default;\n"
        "  - the app role has no setting of its own."
    ),
    files=[
        {"path": "schema.sql", "content": _F14.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SHOW work_mem;\n-- \\c lab reporting\n-- SHOW work_mem;\n", "readonly": False},
    ],
    visible=[("reporting sessions get a larger work_mem", test("sql('\\\\c lab reporting')\nv = sql('SHOW work_mem')[0][0]\nassert v.endswith('MB') and 32 <= int(v[:-2]) <= 256, v"))],
    hidden=[
        ("the global default stayed small", test("assert int(rows(\"SELECT setting FROM pg_settings WHERE name = 'work_mem'\")[0][0]) <= 16384")),
        ("app sessions still use the default", test("sql('\\\\c lab app')\nassert sql('SHOW work_mem')[0][0] == '4MB', sql('SHOW work_mem')")),
        ("app has no setting of its own", test("assert rows(\"SELECT COUNT(*) FROM __lab.role_settings WHERE role = 'app'\")[0][0] == 0")),
        ("the setting is stored on the role", test("r = rows(\"SELECT value FROM __lab.role_settings WHERE role = 'reporting' AND name = 'work_mem'\")\nassert r and 32768 <= int(r[0][0]) <= 262144, r")),
        ("max_connections untouched", test("assert sql('SHOW max_connections')[0][0] == '100'")),
    ],
    hints=[
        "SHOW work_mem; is 4MB for everyone. Each sort or hash in each query of each of 100 connections can take up to work_mem, so a global 256MB could need many gigabytes.",
        "Only the reporting jobs need more: set it on the role, not on the server. ALTER ROLE reporting SET work_mem = '128MB';",
        "A role setting applies to NEW sessions of that role. Test it the way a client would: \\c lab reporting then SHOW work_mem;",
        "Check that nobody else changed: \\c lab app then SHOW work_mem; must still say 4MB. Do not use ALTER SYSTEM for this.",
        "ALTER ROLE ... SET is stored in the catalog (pg_db_role_setting) and survives restarts; a plain SET work_mem only lasts for the current session.",
    ],
    solution="ALTER ROLE reporting SET work_mem = '128MB';\n",
    shortcuts=[
        ("raise it for the whole server", "ALTER SYSTEM SET work_mem = '256MB';\nSELECT pg_reload_conf();\n"),
        ("only SET in this session", "SET work_mem = '128MB';\n"),
        ("raise it for both roles", "ALTER ROLE reporting SET work_mem = '128MB';\nALTER ROLE app SET work_mem = '128MB';\n"),
        ("absurd value", "ALTER ROLE reporting SET work_mem = '2GB';\n"),
        ("too small to matter", "ALTER ROLE reporting SET work_mem = '5MB';\n"),
    ],
    tags=["work_mem", "alter-role", "temp-files", "memory"],
    learn=["Understand why work_mem is multiplied by sessions and plan nodes",
           "Scope a setting to a role with ALTER ROLE ... SET",
           "Verify a role setting with a new session"],
)

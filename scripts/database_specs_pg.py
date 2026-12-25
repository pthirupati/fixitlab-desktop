"""PostgreSQL labs. SQL-semantics labs run on real SQLite as a documented stand-in; catalog-shaped labs (locks, autovacuum,
grants, pools, replicas) run on small MODELLED snapshots, and the lab says so."""
from database_lab_common import calc, seq, test

TECH = "postgresql"
ENGINE_SQL = (
    "SQLite is used as a documented stand-in for PostgreSQL: standard SQL, constraints, triggers, views and query plans run on a "
    "real engine, but this is not a PostgreSQL server and no PostgreSQL-only syntax is accepted."
)
ENGINE_MODEL = (
    "A modelled snapshot: the tables below imitate the shape of PostgreSQL's catalog and statistics views (values are fixed facts "
    "written for this lab), and your SQL runs for real on SQLite against them. It is not a PostgreSQL server."
)
LABS = []


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE_SQL)
    kw.setdefault("shortcuts", [])
    LABS.append(kw)


# ---------------------------------------------------------------------------------------------------------------------
# 1. partial index for a hot work queue
# ---------------------------------------------------------------------------------------------------------------------
_F1 = f"""
CREATE TABLE jobs (id INTEGER PRIMARY KEY, queue TEXT NOT NULL, status TEXT NOT NULL, run_at TEXT NOT NULL, payload TEXT NOT NULL);
INSERT INTO jobs {seq(40000)}
SELECT n, 'default',
       CASE WHEN n % 100 = 0 THEN 'queued' WHEN n % 100 = 1 THEN 'running' ELSE 'done' END,
       datetime('2026-06-01', '-' || (n % 5000) || ' minutes'),
       printf('%060d', n) FROM seq;
CREATE INDEX idx_jobs_status ON jobs(status);
"""
_Q1 = "SELECT id FROM jobs WHERE status = 'queued' AND run_at <= '2026-06-01 00:00:00' ORDER BY run_at, id LIMIT 20"
_R1 = "DROP INDEX idx_jobs_status;\nCREATE INDEX idx_jobs_ready ON jobs(run_at, id) WHERE status = 'queued';\n"
add(
    slug="pgx-partial-index-job-queue",
    title="The job worker polls 40,000 rows to find 400",
    difficulty="medium", minutes=20, xp=150,
    summary="Replace a low-selectivity index with a small partial index that serves the worker's poll query without a sort.",
    symptom=(
        "The queue worker polls every 100 ms. 99% of jobs are 'done', so the index on status barely narrows anything and "
        "every poll sorts the 400 queued rows."
    ),
    instructions=(
        "The worker polls with exactly this query:\n\n"
        f"  {_Q1};\n\n"
        "idx_jobs_status exists but status has three values and 99% of rows are 'done'. Create an index in solution.sql so that the "
        "poll is answered in index order with no temporary sort, and the index only contains the rows the worker cares about "
        "(a PARTIAL index: PRAGMA index_list shows partial = 1). Results and data must be unchanged. Queries for other statuses must keep working.\n\n"
        "The planner may keep preferring the old index on status; it is allowed to drop it (it helps no query here) and you may refresh statistics with ANALYZE."
    ),
    files=[
        {"path": "schema.sql", "content": _F1.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- jobs exists (see schema.sql). Run EXPLAIN QUERY PLAN on the poll query, then fix it.\n", "readonly": False},
    ],
    visible=[
        ("the poll does not sort", test(f"assert 'TEMP B-TREE' not in plan(\"{_Q1}\"), plan(\"{_Q1}\")")),
        ("a partial index exists on jobs", test(
            "assert any(r[4] == 1 for r in rows('PRAGMA index_list(jobs)')), rows('PRAGMA index_list(jobs)')")),
    ],
    hidden=[
        ("the poll is answered from the partial index", test(
            "p = plan(\"%s\")\nassert 'USING' in p and 'INDEX' in p and 'idx_jobs_status' not in p, p" % _Q1)),
        ("the poll returns the same rows as a table scan", test(
            "got = rows(\"%s\")\n"
            "want = rows(\"SELECT id FROM jobs NOT INDEXED WHERE status = 'queued' AND run_at <= '2026-06-01 00:00:00' ORDER BY run_at, id LIMIT 20\")\n"
            "assert len(got) == 20 and got == want" % _Q1)),
        ("a job that becomes queued is picked up", test(
            "db.execute(\"INSERT INTO jobs(queue, status, run_at, payload) VALUES ('default','queued','2000-01-01 00:00:00','x')\")\n"
            "assert rows(\"%s\")[0][0] == scalar('SELECT MAX(id) FROM jobs')" % _Q1)),
        ("other statuses still work", test(
            "assert scalar(\"SELECT COUNT(*) FROM jobs WHERE status = 'running'\") == 400\n"
            "assert scalar(\"SELECT COUNT(*) FROM jobs WHERE status = 'done'\") == 39200")),
        ("the table is intact", test("assert scalar('SELECT COUNT(*) FROM jobs') == 40000")),
    ],
    hints=[
        "Run EXPLAIN QUERY PLAN on the poll. idx_jobs_status finds status = 'queued', but what happens for ORDER BY run_at, id, and how much of that index is 'done' rows?",
        'The worker only ever looks at queued jobs. An index can contain just those rows if it carries a WHERE clause: a partial index.',
        "The planner may use a partial index when the query's WHERE implies its condition, here status = 'queued'. Status then does not need to be an indexed column.",
        'Index (run_at, id) so entries are already in the order of the ORDER BY and the run_at <= bound is a range on them. If the plan still picks idx_jobs_status, remove that index or run ANALYZE.',
        "In solution.sql: DROP INDEX idx_jobs_status; CREATE INDEX idx_jobs_ready ON jobs(run_at, id) WHERE status = 'queued';",
    ],
    solution=_R1,
    shortcuts=[
        ("a full index on (status, run_at, id)", "DROP INDEX idx_jobs_status;\nCREATE INDEX i ON jobs(status, run_at, id);\n"),
        ("partial index on the wrong status", "CREATE INDEX i ON jobs(run_at, id) WHERE status = 'done';\n"),
    ],
    tags=["index", "partial-index", "queues"],
    learn=["Spot an index that cannot narrow a skewed column",
           "Create a partial index whose predicate matches the hot query",
           "Verify with the plan and with the results"],
    limits=["PostgreSQL's planner and partial-index matching rules are stricter in details (the predicate must be provably implied); "
            "the technique is the same."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 2. write skew: the last doctor on call
# ---------------------------------------------------------------------------------------------------------------------
_F2 = """
CREATE TABLE roster (id INTEGER PRIMARY KEY, shift TEXT NOT NULL, doctor TEXT NOT NULL, on_call INTEGER NOT NULL DEFAULT 1 CHECK (on_call IN (0, 1)));
INSERT INTO roster(shift, doctor, on_call) VALUES
 ('night-1', 'Alice', 1), ('night-1', 'Bob', 1),
 ('night-2', 'Carol', 1), ('night-2', 'Dan', 1), ('night-2', 'Eve', 1),
 ('night-3', 'Frank', 1), ('night-3', 'Gina', 0);
"""
_R2 = """CREATE TRIGGER roster_keep_one_on_call_upd BEFORE UPDATE ON roster
WHEN OLD.on_call = 1 AND (NEW.on_call = 0 OR NEW.shift <> OLD.shift)
BEGIN
  SELECT RAISE(ABORT, 'a shift must keep at least one doctor on call')
  WHERE (SELECT COUNT(*) FROM roster WHERE shift = OLD.shift AND on_call = 1 AND id <> OLD.id) < 1;
END;

CREATE TRIGGER roster_keep_one_on_call_del BEFORE DELETE ON roster
WHEN OLD.on_call = 1
BEGIN
  SELECT RAISE(ABORT, 'a shift must keep at least one doctor on call')
  WHERE (SELECT COUNT(*) FROM roster WHERE shift = OLD.shift AND on_call = 1 AND id <> OLD.id) < 1;
END;
"""
add(
    slug="pgx-write-skew-last-on-call",
    title="Both doctors went off call at once and the ward was empty",
    difficulty="hard", minutes=30, xp=200,
    summary="Enforce 'at least one doctor on call per shift' in the database so two concurrent requests cannot both break it.",
    symptom=(
        "Alice and Bob each requested time off for night-1 within the same second. Each request checked 'is someone else still on "
        "call?', saw yes, and saved. Nobody was left. Each transaction was valid on its own snapshot: this is write skew."
    ),
    instructions=(
        "The application checks the rule in code (SELECT COUNT(*) ... then UPDATE). Under snapshot isolation two requests can both pass "
        "the check. Add database-side guards in solution.sql so the RULE holds no matter how requests interleave:\n\n"
        "  A shift must always keep at least one doctor with on_call = 1, if it has one now.\n\n"
        "That covers UPDATE (setting on_call = 0, or moving the doctor to another shift) and DELETE of an on-call doctor. Turning "
        "someone on, adding doctors, changing off-call rows and touching other shifts must keep working. Shift night-3 has Gina "
        "off call: Frank is the only one on call there, so he cannot leave.\n\n"
        "(On PostgreSQL you would use SERIALIZABLE isolation or a lock on the shift row; a trigger is the portable, always-on version.)"
    ),
    files=[
        {"path": "schema.sql", "content": _F2.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- roster exists (see schema.sql). Add the guard(s).\n", "readonly": False},
    ],
    visible=[
        ("one of two doctors can go off call", test(
            "db.execute(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Alice'\")\n"
            "assert scalar(\"SELECT on_call FROM roster WHERE doctor = 'Alice'\") == 0")),
        ("the second request for the same shift is rejected", test(
            "db.execute(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Alice'\")   # request 1\n"
            "assert raises(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Bob'\")   # request 2 would empty the shift\n"
            "assert scalar(\"SELECT SUM(on_call) FROM roster WHERE shift = 'night-1'\") == 1")),
    ],
    hidden=[
        ("a shift with three keeps two requests", test(
            "db.execute(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Carol'\")\n"
            "db.execute(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Dan'\")\n"
            "assert raises(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Eve'\")")),
        ("the only doctor on call cannot leave even if others are off", test(
            "assert raises(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Frank'\")")),
        ("deleting the last on-call doctor is rejected too", test(
            "assert raises(\"DELETE FROM roster WHERE doctor = 'Frank'\")\n"
            "db.execute(\"DELETE FROM roster WHERE doctor = 'Gina'\")  # off call: free to go")),
        ("moving the last doctor to another shift is rejected", test(
            "assert raises(\"UPDATE roster SET shift = 'night-2' WHERE doctor = 'Frank'\")")),
        ("someone can come back on call and then the other may leave", test(
            "db.execute(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Alice'\")\n"
            "db.execute(\"UPDATE roster SET on_call = 1 WHERE doctor = 'Alice'\")\n"
            "db.execute(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Bob'\")\n"
            "assert scalar(\"SELECT SUM(on_call) FROM roster WHERE shift = 'night-1'\") == 1")),
        ("other shifts are independent and inserts work", test(
            "db.execute(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Alice'\")\n"
            "db.execute(\"UPDATE roster SET on_call = 0 WHERE doctor = 'Carol'\")\n"
            "db.execute(\"INSERT INTO roster(shift, doctor, on_call) VALUES ('night-4', 'Hana', 0)\")\n"
            "assert scalar('SELECT COUNT(*) FROM roster') == 8")),
        ("the roster data is untouched", test(
            "assert rows('SELECT doctor, on_call FROM roster ORDER BY id') == [('Alice',1),('Bob',1),('Carol',1),('Dan',1),('Eve',1),('Frank',1),('Gina',0)]")),
    ],
    hints=[
        'Alice and Bob each saw the other still on call and each updated only their own roster row, so no row lock conflicted. Where would the rule have to be checked to see both changes?',
        'Check it in the database at write time, against the current rows of the same shift. A trigger on roster runs inside the writing statement and cannot be skipped by any client.',
        'The question to ask: is there another row with shift = OLD.shift, on_call = 1 and id <> OLD.id? If not, RAISE(ABORT, ...). Ask it only when the row being changed is on call now.',
        'Three ways to empty a shift: set on_call = 0, move the doctor to another shift, delete the row. The first two are one BEFORE UPDATE trigger; delete needs its own.',
        'In solution.sql: a BEFORE UPDATE ON roster trigger WHEN OLD.on_call = 1 AND (NEW.on_call = 0 OR NEW.shift <> OLD.shift), and a BEFORE DELETE trigger WHEN OLD.on_call = 1, both raising when the COUNT(*) of other on-call rows in OLD.shift is below 1.',
    ],
    solution=_R2,
    shortcuts=[
        ("a trigger that blocks all changes", "CREATE TRIGGER t BEFORE UPDATE ON roster BEGIN SELECT RAISE(ABORT, 'no'); END;\n"),
        ("only the update path", _R2.split("CREATE TRIGGER roster_keep_one_on_call_del")[0]),
    ],
    tags=["transactions", "isolation", "write-skew", "triggers"],
    learn=["Recognise write skew: two valid snapshot transactions that together break an invariant",
           "Enforce a cross-row invariant in the database",
           "Cover every write path that can break it (update, move, delete)"],
    limits=["SQLite serialises writers, so the interleaving is replayed in order; PostgreSQL SERIALIZABLE (SSI) or explicit locking are the "
            "engine-level alternatives and are not executed here."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 3. deadlock diagnosis on a modelled lock-wait graph
# ---------------------------------------------------------------------------------------------------------------------
_F3 = """
-- MODELLED snapshot shaped like pg_locks / pg_stat_activity: who waits for whom.
CREATE TABLE txns (txn INTEGER PRIMARY KEY, app TEXT NOT NULL, rows_changed INTEGER NOT NULL);
CREATE TABLE lock_waits (waiter INTEGER NOT NULL, holder INTEGER NOT NULL, resource TEXT NOT NULL);
INSERT INTO txns VALUES (101,'billing',40),(102,'billing',12),(201,'orders',500),(202,'orders',90),(203,'orders',90),(301,'report',0),(302,'report',3),(401,'etl',7);
INSERT INTO lock_waits VALUES
 (101,102,'invoice:7'),(102,101,'invoice:9'),
 (201,202,'order:1'),(202,203,'order:2'),(203,201,'order:3'),
 (301,302,'stock:5'),(302,201,'order:1'),
 (401,301,'stock:5');
"""
_R3 = """-- Transactions that can reach themselves by following waits are inside a deadlock.
CREATE VIEW deadlocked AS
WITH RECURSIVE reach(src, cur, depth) AS (
  SELECT waiter, holder, 1 FROM lock_waits
  UNION
  SELECT r.src, w.holder, r.depth + 1 FROM reach r JOIN lock_waits w ON w.waiter = r.cur WHERE r.depth < 50)
SELECT DISTINCT src AS txn FROM reach WHERE cur = src;

-- Members of one deadlock reach each other. Roll back the cheapest member of each (fewest rows changed, then lowest id).
CREATE VIEW deadlock_victims AS
WITH RECURSIVE reach(src, cur, depth) AS (
  SELECT waiter, holder, 1 FROM lock_waits
  UNION
  SELECT r.src, w.holder, r.depth + 1 FROM reach r JOIN lock_waits w ON w.waiter = r.cur WHERE r.depth < 50),
cyc AS (SELECT DISTINCT src AS txn FROM reach WHERE cur = src),
grp AS (
  SELECT a.txn, MIN(b.txn) AS deadlock_id
  FROM cyc a JOIN cyc b
    ON EXISTS (SELECT 1 FROM reach WHERE src = a.txn AND cur = b.txn)
   AND EXISTS (SELECT 1 FROM reach WHERE src = b.txn AND cur = a.txn)
  GROUP BY a.txn)
SELECT g.deadlock_id,
       (SELECT t.txn FROM grp g2 JOIN txns t ON t.txn = g2.txn
        WHERE g2.deadlock_id = g.deadlock_id ORDER BY t.rows_changed, t.txn LIMIT 1) AS victim
FROM (SELECT DISTINCT deadlock_id FROM grp) g;
"""
_PYREF3 = (
    "def expected():\n"
    "    waits = rows('SELECT waiter, holder FROM lock_waits')\n"
    "    nodes = set(a for a, b in waits) | set(b for a, b in waits)\n"
    "    reach = {n: set() for n in nodes}\n"
    "    for a, b in waits: reach[a].add(b)\n"
    "    changed = True\n"
    "    while changed:\n"
    "        changed = False\n"
    "        for n in nodes:\n"
    "            new = set().union(*[reach[m] for m in reach[n]]) if reach[n] else set()\n"
    "            if not new <= reach[n]:\n"
    "                reach[n] |= new; changed = True\n"
    "    cyc = sorted(n for n in nodes if n in reach[n])\n"
    "    cost = dict(rows('SELECT txn, rows_changed FROM txns'))\n"
    "    groups = {}\n"
    "    for n in cyc:\n"
    "        g = min(m for m in cyc if m in reach[n] and n in reach[m])\n"
    "        groups.setdefault(g, []).append(n)\n"
    "    victims = sorted((g, min(ms, key=lambda t: (cost[t], t))) for g, ms in groups.items())\n"
    "    return cyc, victims\n"
)
add(
    slug="pgx-deadlock-wait-graph",
    title="Which transactions are deadlocked, and which one do we kill?",
    difficulty="hard", minutes=35, xp=230,
    summary="From a snapshot of who-waits-for-whom, find the transactions inside a deadlock cycle and choose the cheapest victim of each.",
    symptom=(
        "The database log shows 'deadlock detected' storms and long lock waits. Eight sessions are blocked right now; "
        "some are in real cycles and some are just queued behind a cycle."
    ),
    instructions=(
        "lock_waits(waiter, holder, resource) is a MODELLED snapshot in the shape of pg_locks: waiter is blocked until holder finishes. "
        "txns(txn, app, rows_changed) says how much work each transaction has done.\n\n"
        "Create two views in solution.sql:\n\n"
        "  deadlocked(txn)                  every transaction that is part of a wait cycle. A transaction that is only waiting "
        "behind a cycle (it can never be reached again by following its own waits) is blocked, not deadlocked.\n"
        "  deadlock_victims(deadlock_id, victim)\n"
        "                                   one row per separate deadlock. deadlock_id is the lowest txn id in that cycle; victim is "
        "the member with the fewest rows_changed (cheapest to roll back), lowest txn id on a tie.\n\n"
        "Cycles can be any length and the checks add more waits after your script ran: do not hard-code ids."
    ),
    files=[
        {"path": "schema.sql", "content": _F3.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: lists every transaction that waits for anything, not only those in a cycle.\n"
            "CREATE VIEW deadlocked AS SELECT DISTINCT waiter AS txn FROM lock_waits;\n"
            "CREATE VIEW deadlock_victims AS SELECT MIN(waiter) AS deadlock_id, MIN(waiter) AS victim FROM lock_waits;\n"), "readonly": False},
    ],
    visible=[
        ("the transactions inside cycles", test(
            "r = [x[0] for x in rows('SELECT txn FROM deadlocked ORDER BY txn')]\nassert r == [101, 102, 201, 202, 203], r")),
        ("queued-behind sessions are not deadlocked", test(
            "r = [x[0] for x in rows('SELECT txn FROM deadlocked')]\nassert not ({301, 302, 401} & set(r)), r")),
    ],
    hidden=[
        ("one victim per deadlock, cheapest first", test(
            "assert rows('SELECT deadlock_id, victim FROM deadlock_victims ORDER BY deadlock_id') == [(101, 102), (201, 202)], rows('SELECT deadlock_id, victim FROM deadlock_victims')")),
        ("a new two-session cycle is detected", test(_PYREF3 +
            "db.execute(\"INSERT INTO lock_waits VALUES (302, 301, 'stock:9')\")   # 301 -> 302 and 302 -> 301\n"
            "cyc, victims = expected()\n"
            "assert [x[0] for x in rows('SELECT txn FROM deadlocked ORDER BY txn')] == cyc, (cyc, rows('SELECT txn FROM deadlocked'))\n"
            "assert rows('SELECT deadlock_id, victim FROM deadlock_victims ORDER BY deadlock_id') == victims, victims")),
        ("breaking a cycle clears it", test(
            "db.execute('DELETE FROM lock_waits WHERE waiter = 203')\n"
            "assert [x[0] for x in rows('SELECT txn FROM deadlocked ORDER BY txn')] == [101, 102]\n"
            "assert rows('SELECT deadlock_id, victim FROM deadlock_victims') == [(101, 102)]")),
        ("a long cycle is found and the graph matches an independent solver", test(_PYREF3 +
            "db.execute('DELETE FROM lock_waits')\n"
            "chain = [(10, 11), (11, 12), (12, 13), (13, 14), (14, 15), (15, 10), (20, 21), (21, 22), (22, 20), (30, 10)]\n"
            "for a, b in chain: db.execute('INSERT INTO lock_waits VALUES (?, ?, ?)', (a, b, 'r'))\n"
            "for t in (10, 11, 12, 13, 14, 15, 20, 21, 22, 30):\n"
            "    db.execute('INSERT OR IGNORE INTO txns VALUES (?, ?, ?)', (t, 'x', (t * 7) % 11))\n"
            "cyc, victims = expected()\n"
            "assert 30 not in cyc and len(cyc) == 9\n"
            "assert [x[0] for x in rows('SELECT txn FROM deadlocked ORDER BY txn')] == cyc\n"
            "assert rows('SELECT deadlock_id, victim FROM deadlock_victims ORDER BY deadlock_id') == victims, (victims, rows('SELECT * FROM deadlock_victims'))")),
        ("no waits means no deadlocks", test(
            "db.execute('DELETE FROM lock_waits')\n"
            "assert rows('SELECT * FROM deadlocked') == [] and rows('SELECT * FROM deadlock_victims') == []")),
        ("the snapshot tables were not edited", test(
            "assert scalar('SELECT COUNT(*) FROM txns') == 8 and scalar('SELECT COUNT(*) FROM lock_waits') == 8")),
    ],
    hints=[
        'Draw an arrow waiter -> holder for every lock_waits row. Which sessions lie on a loop, and which (look at 401, 301, 302) only queue behind one?',
        'Deadlocked means: following your own waits brings you back to yourself. That is graph reachability, which a recursive CTE computes.',
        "reach(src, cur) starts from lock_waits (waiter, holder) and extends cur to that transaction's holder; UNION stops repeats. deadlocked is every src with a row where cur = src.",
        'Two cycle members belong to the same deadlock when each reaches the other. Label a group with its smallest txn and order its members by txns.rows_changed, then txn, for the victim.',
        'In solution.sql: CREATE VIEW deadlocked over the recursive reach; then deadlock_victims(deadlock_id, victim) repeating the CTE, grouping mutually reachable members, MIN as deadlock_id, and a LIMIT 1 subquery on txns ORDER BY rows_changed, txn.',
    ],
    solution=_R3,
    shortcuts=[
        ("everything that waits", "CREATE VIEW deadlocked AS SELECT DISTINCT waiter AS txn FROM lock_waits;\nCREATE VIEW deadlock_victims AS SELECT 1 AS deadlock_id, 102 AS victim;\n"),
        ("hard-coded ids", "CREATE VIEW deadlocked AS SELECT 101 AS txn UNION ALL SELECT 102 UNION ALL SELECT 201 UNION ALL SELECT 202 UNION ALL SELECT 203;\nCREATE VIEW deadlock_victims AS SELECT 101 AS deadlock_id, 102 AS victim UNION ALL SELECT 201, 202;\n"),
    ],
    engine=ENGINE_MODEL,
    tags=["deadlock", "locks", "recursive-cte", "diagnosis"],
    learn=["Model blocking as a graph and find cycles with a recursive CTE",
           "Tell a deadlock from a queue behind one",
           "Pick the cheapest victim deterministically"],
    limits=["lock_waits and txns are a fixed written snapshot, not a live pg_locks. PostgreSQL's real deadlock detector picks the victim itself "
            "(the session whose deadlock_timeout fires); the cheapest-victim policy here is the operator's decision when killing sessions."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 4. which tables does autovacuum owe a vacuum? (modelled pg_stat_user_tables + reloptions)
# ---------------------------------------------------------------------------------------------------------------------
_F4 = """
-- MODELLED snapshot in the shape of pg_stat_user_tables, pg_settings and per-table reloptions.
CREATE TABLE table_stats (relname TEXT PRIMARY KEY, n_live_tup INTEGER NOT NULL, n_dead_tup INTEGER NOT NULL, n_mod_since_analyze INTEGER NOT NULL);
CREATE TABLE table_reloptions (relname TEXT PRIMARY KEY, autovacuum_vacuum_scale_factor REAL, autovacuum_vacuum_threshold INTEGER);
CREATE TABLE settings (name TEXT PRIMARY KEY, setting REAL NOT NULL);
INSERT INTO settings VALUES ('autovacuum_vacuum_threshold', 50), ('autovacuum_vacuum_scale_factor', 0.2),
                            ('autovacuum_analyze_threshold', 50), ('autovacuum_analyze_scale_factor', 0.1);
INSERT INTO table_stats VALUES
 ('orders',      1000000, 150000, 120000),
 ('customers',      5000,    900,   400),
 ('events',     20000000, 900000, 3000000),
 ('lookup',          100,     49,    10),
 ('sessions',      80000,  17500,  5000),
 ('audit_log',   5000000,  60000, 400000);
INSERT INTO table_reloptions VALUES ('events', 0.01, NULL), ('sessions', NULL, 1000);
"""
_R4 = """CREATE VIEW vacuum_due AS
SELECT s.relname,
       s.n_dead_tup AS dead,
       COALESCE(r.autovacuum_vacuum_threshold, (SELECT setting FROM settings WHERE name = 'autovacuum_vacuum_threshold'))
         + COALESCE(r.autovacuum_vacuum_scale_factor, (SELECT setting FROM settings WHERE name = 'autovacuum_vacuum_scale_factor')) * s.n_live_tup
         AS trigger_at
FROM table_stats s LEFT JOIN table_reloptions r ON r.relname = s.relname
WHERE s.n_dead_tup > trigger_at;

CREATE VIEW analyze_due AS
SELECT s.relname, s.n_mod_since_analyze AS modified,
       (SELECT setting FROM settings WHERE name = 'autovacuum_analyze_threshold')
         + (SELECT setting FROM settings WHERE name = 'autovacuum_analyze_scale_factor') * s.n_live_tup AS trigger_at
FROM table_stats s
WHERE s.n_mod_since_analyze > trigger_at;
"""
add(
    slug="pgx-autovacuum-trigger-math",
    title="Autovacuum is not keeping up, but which tables are actually overdue?",
    difficulty="medium", minutes=25, xp=170,
    summary="Compute, from statistics and per-table overrides, which tables have crossed the autovacuum vacuum and analyze triggers.",
    symptom=(
        "Queries on 'sessions' keep getting slower while 'events' (20 million rows) seems fine. The DBA wants a report of which tables "
        "autovacuum owes work to, using the real trigger formulas, including per-table overrides."
    ),
    instructions=(
        "table_stats, table_reloptions and settings are a MODELLED snapshot of PostgreSQL's statistics and configuration. "
        "PostgreSQL autovacuums a table when\n\n"
        "    dead tuples > vacuum threshold + vacuum scale factor * live tuples\n\n"
        "and auto-analyzes it when\n\n"
        "    rows modified since the last analyze > analyze threshold + analyze scale factor * live tuples.\n\n"
        "A table's own reloptions (table_reloptions) override the global value of the same name; a NULL reloption means 'use the global'. "
        "The comparison is strictly greater-than.\n\n"
        "Create in solution.sql:\n"
        "  vacuum_due(relname, dead, trigger_at)      tables that have crossed the vacuum trigger (trigger_at is the computed limit)\n"
        "  analyze_due(relname, modified, trigger_at)  tables that have crossed the analyze trigger (global analyze settings only)\n\n"
        "The checks change the statistics and overrides afterwards: do not hard-code table names."
    ),
    files=[
        {"path": "schema.sql", "content": _F4.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: a flat 20% rule that ignores the threshold and the per-table overrides.\n"
            "CREATE VIEW vacuum_due AS SELECT relname, n_dead_tup AS dead, 0.2 * n_live_tup AS trigger_at FROM table_stats WHERE n_dead_tup > 0.2 * n_live_tup;\n"
            "CREATE VIEW analyze_due AS SELECT relname, n_mod_since_analyze AS modified, 0.1 * n_live_tup AS trigger_at FROM table_stats WHERE n_mod_since_analyze > 0.1 * n_live_tup;\n"), "readonly": False},
    ],
    visible=[
        ("tables due for vacuum", test(
            "r = [x[0] for x in rows('SELECT relname FROM vacuum_due ORDER BY relname')]\nassert r == ['events', 'sessions'], r")),
        ("tables due for analyze", test(
            "r = [x[0] for x in rows('SELECT relname FROM analyze_due ORDER BY relname')]\nassert r == ['events', 'orders'], r")),
    ],
    hidden=[
        ("the computed limit is reported", test(
            "r = dict(rows('SELECT relname, trigger_at FROM vacuum_due'))\n"
            "assert abs(r['events'] - 200050.0) < 1e-6 or abs(r['events'] - 200000.0) < 1e-6, r\n"
            "assert abs(r['sessions'] - 1000 - 0.2 * 80000) < 1e-6, r")),
        ("a table exactly at the limit is not due", test(
            "db.execute(\"INSERT INTO table_stats VALUES ('edge', 1000, 250, 0)\")   # 50 + 0.2*1000 = 250\n"
            "assert 'edge' not in [x[0] for x in rows('SELECT relname FROM vacuum_due')]\n"
            "db.execute(\"UPDATE table_stats SET n_dead_tup = 251 WHERE relname = 'edge'\")\n"
            "assert 'edge' in [x[0] for x in rows('SELECT relname FROM vacuum_due')]")),
        ("a NULL reloption falls back to the global value", test(
            "db.execute(\"INSERT INTO table_stats VALUES ('mix', 10000, 2100, 0)\")\n"
            "db.execute(\"INSERT INTO table_reloptions VALUES ('mix', NULL, NULL)\")\n"
            "assert 'mix' in [x[0] for x in rows('SELECT relname FROM vacuum_due')]   # 50 + 0.2*10000 = 2050 < 2100")),
        ("an override can make a table due that the global rule would skip", test(
            "db.execute(\"INSERT INTO table_stats VALUES ('hot', 1000000, 20000, 0)\")\n"
            "assert 'hot' not in [x[0] for x in rows('SELECT relname FROM vacuum_due')]\n"
            "db.execute(\"INSERT INTO table_reloptions VALUES ('hot', 0.01, NULL)\")   # 50 + 0.01*1e6 = 10050\n"
            "assert 'hot' in [x[0] for x in rows('SELECT relname FROM vacuum_due')]")),
        ("changing a global setting changes the answer", test(
            "db.execute(\"UPDATE settings SET setting = 0.5 WHERE name = 'autovacuum_vacuum_scale_factor'\")\n"
            "assert [x[0] for x in rows('SELECT relname FROM vacuum_due ORDER BY relname')] == ['events']")),
        ("tables without a statistics row never appear", test(
            "db.execute(\"INSERT INTO table_reloptions VALUES ('ghost', 0.0, 0)\")\n"
            "assert 'ghost' not in [x[0] for x in rows('SELECT relname FROM vacuum_due')]")),
        ("the snapshot itself is unchanged", test("assert scalar('SELECT COUNT(*) FROM table_stats') == 6")),
    ],
    hints=[
        "Work 'sessions' by hand from table_stats and table_reloptions: 80,000 live, 17,500 dead, threshold overridden to 1,000. What is its vacuum trigger, and has it been crossed?",
        'trigger = threshold + scale_factor * n_live_tup, due only when strictly greater. Each of the two settings is overridden independently; NULL or a missing row means the global value.',
        'LEFT JOIN table_reloptions so tables without overrides remain, and use COALESCE(r.autovacuum_vacuum_threshold, value read from settings by name); same for the scale factor.',
        'analyze_due uses n_mod_since_analyze with autovacuum_analyze_threshold and autovacuum_analyze_scale_factor from settings; the vacuum reloptions do not apply to it.',
        'In solution.sql: vacuum_due(relname, dead, trigger_at) compares n_dead_tup with the COALESCE(...) + COALESCE(...) * n_live_tup limit; analyze_due(relname, modified, trigger_at) compares n_mod_since_analyze with the two global analyze settings.',
    ],
    solution=_R4,
    shortcuts=[
        ("ignore overrides", _R4.replace("COALESCE(r.autovacuum_vacuum_threshold, (SELECT setting FROM settings WHERE name = 'autovacuum_vacuum_threshold'))", "(SELECT setting FROM settings WHERE name = 'autovacuum_vacuum_threshold')").replace("COALESCE(r.autovacuum_vacuum_scale_factor, (SELECT setting FROM settings WHERE name = 'autovacuum_vacuum_scale_factor'))", "(SELECT setting FROM settings WHERE name = 'autovacuum_vacuum_scale_factor')")),
        ("hard-coded table names", "CREATE VIEW vacuum_due AS SELECT 'events' AS relname, 900000 AS dead, 200050 AS trigger_at UNION ALL SELECT 'sessions', 17500, 17000;\nCREATE VIEW analyze_due AS SELECT 'events', 3000000, 2000000.0 UNION ALL SELECT 'orders', 90000, 100050.0;\n"),
    ],
    engine=ENGINE_MODEL,
    tags=["vacuum", "autovacuum", "statistics", "capacity"],
    learn=["Use the autovacuum trigger formulas (threshold + scale factor * live rows)",
           "Apply per-table reloptions over global settings",
           "Write the report so it stays correct when statistics change"],
    limits=["The formulas are PostgreSQL's documented autovacuum rules; the statistics are a written snapshot, not read from a server. "
            "PostgreSQL also has insert-based vacuum triggers (13+) which are not modelled."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 5. role inheritance and PUBLIC: effective privileges (modelled catalog)
# ---------------------------------------------------------------------------------------------------------------------
_F5 = """
-- MODELLED catalog: roles, membership (INHERIT) and object privileges. effective_privileges is the rule the server applies.
CREATE TABLE roles (name TEXT PRIMARY KEY);
CREATE TABLE role_members (member TEXT NOT NULL, role TEXT NOT NULL, PRIMARY KEY (member, role));
CREATE TABLE grants (grantee TEXT NOT NULL, object TEXT NOT NULL, privilege TEXT NOT NULL, PRIMARY KEY (grantee, object, privilege));
INSERT INTO roles VALUES ('app_rw'), ('etl_reader'), ('dba'), ('readwrite_all'), ('readonly_all');
INSERT INTO role_members VALUES ('app_rw', 'readwrite_all'), ('etl_reader', 'readonly_all'), ('dba', 'readwrite_all');
INSERT INTO grants VALUES
 ('readwrite_all','orders','SELECT'),('readwrite_all','orders','INSERT'),('readwrite_all','orders','UPDATE'),('readwrite_all','orders','DELETE'),
 ('readwrite_all','customers','SELECT'),('readwrite_all','customers','INSERT'),('readwrite_all','customers','UPDATE'),('readwrite_all','customers','DELETE'),
 ('readwrite_all','products','SELECT'),('readwrite_all','products','INSERT'),('readwrite_all','products','UPDATE'),('readwrite_all','products','DELETE'),
 ('readwrite_all','payroll','SELECT'),('readwrite_all','payroll','INSERT'),('readwrite_all','payroll','UPDATE'),('readwrite_all','payroll','DELETE'),
 ('readonly_all','orders','SELECT'),('readonly_all','customers','SELECT'),('readonly_all','products','SELECT'),
 ('PUBLIC','payroll','SELECT'),
 ('app_rw','orders','TRUNCATE');
CREATE VIEW effective_privileges AS
WITH RECURSIVE member_of(member, role) AS (
  SELECT name, name FROM roles
  UNION
  SELECT m.member, rm.role FROM member_of m JOIN role_members rm ON rm.member = m.role)
SELECT DISTINCT m.member AS role, g.object, g.privilege
FROM member_of m JOIN grants g ON g.grantee = m.role OR g.grantee = 'PUBLIC';
"""
_R5 = """-- The shared group role is too broad for the app: take the app out of it and give it exactly what it needs.
DELETE FROM role_members WHERE member = 'app_rw' AND role = 'readwrite_all';
INSERT INTO grants VALUES
 ('app_rw','orders','SELECT'),('app_rw','orders','INSERT'),('app_rw','orders','UPDATE'),
 ('app_rw','customers','SELECT'),('app_rw','customers','INSERT'),('app_rw','customers','UPDATE'),
 ('app_rw','products','SELECT');
-- the direct TRUNCATE grant and the world-readable payroll are the other two leaks
DELETE FROM grants WHERE grantee = 'app_rw' AND privilege = 'TRUNCATE';
DELETE FROM grants WHERE grantee = 'PUBLIC' AND object = 'payroll';
"""
_NEED5 = [("orders", "SELECT"), ("orders", "INSERT"), ("orders", "UPDATE"), ("customers", "SELECT"), ("customers", "INSERT"), ("customers", "UPDATE"), ("products", "SELECT")]
add(
    slug="pgx-grant-least-privilege-roles",
    title="The app role can read payroll and truncate orders",
    difficulty="hard", minutes=30, xp=210,
    summary="Reduce an application role to exactly the privileges it needs through three different leaks, without breaking the ETL or DBA roles.",
    symptom=(
        "A security scan shows the application login can SELECT payroll and TRUNCATE orders. Nobody granted it directly: some of it "
        "arrives through a shared group role and some through PUBLIC."
    ),
    instructions=(
        "roles, role_members and grants are a MODELLED copy of the privilege catalog; the view effective_privileges(role, object, privilege) "
        "applies the server's rule: a role has what it was granted, what every role it is a member of was granted, and what PUBLIC was granted.\n\n"
        "In solution.sql, change the catalog (GRANT and REVOKE are modelled as INSERT and DELETE on these tables) so that:\n"
        "  - app_rw can exactly: SELECT, INSERT, UPDATE on orders and customers (UPDATE and INSERT included), and SELECT on products.\n"
        "    No DELETE, no TRUNCATE, nothing on payroll, nothing else.\n"
        "  - etl_reader and dba keep EXACTLY the privileges they have now (collateral damage fails the lab).\n"
        "  - nobody except dba can read payroll any more.\n"
        "Do not edit effective_privileges or the roles table. Verify with SELECT * FROM effective_privileges WHERE role = 'app_rw'."
    ),
    files=[
        {"path": "schema.sql", "content": _F5.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- GRANT = INSERT INTO grants, REVOKE = DELETE FROM grants, membership = role_members.\n", "readonly": False},
    ],
    visible=[
        ("app_rw has exactly the privileges the application needs", test(
            "got = sorted(rows(\"SELECT object, privilege FROM effective_privileges WHERE role = 'app_rw'\"))\n"
            f"want = sorted({_NEED5!r})\n"
            "assert got == want, (got, want)")),
        ("payroll is not readable by app_rw", test(
            "assert rows(\"SELECT 1 FROM effective_privileges WHERE role = 'app_rw' AND object = 'payroll'\") == []")),
    ],
    hidden=[
        ("etl_reader is unchanged", test(
            "o = orig()\n"
            "want = sorted(o.execute(\"SELECT object, privilege FROM effective_privileges WHERE role = 'etl_reader' AND object <> 'payroll'\").fetchall())\n"
            "got = sorted(rows(\"SELECT object, privilege FROM effective_privileges WHERE role = 'etl_reader' AND object <> 'payroll'\"))\n"
            "assert got == want and want, (got, want)", fixture=_F5)),
        ("dba keeps everything it had on the data tables and payroll", test(
            "o = orig()\n"
            "want = sorted(o.execute(\"SELECT object, privilege FROM effective_privileges WHERE role = 'dba'\").fetchall())\n"
            "got = sorted(rows(\"SELECT object, privilege FROM effective_privileges WHERE role = 'dba'\"))\n"
            "assert got == want and ('payroll', 'SELECT') in got, (set(want) - set(got))", fixture=_F5)),
        ("nobody but dba can read payroll", test(
            "r = [x[0] for x in rows(\"SELECT DISTINCT role FROM effective_privileges WHERE object = 'payroll' AND privilege = 'SELECT'\")]\n"
            "assert sorted(r) == ['dba', 'readwrite_all'], r")),
        ("app_rw cannot delete or truncate", test(
            "assert rows(\"SELECT 1 FROM effective_privileges WHERE role = 'app_rw' AND privilege IN ('DELETE', 'TRUNCATE')\") == []")),
        ("etl_reader still cannot write", test(
            "assert rows(\"SELECT 1 FROM effective_privileges WHERE role = 'etl_reader' AND privilege <> 'SELECT'\") == []")),
        ("the catalog definition and role list were not tampered with", test(
            "assert scalar('SELECT COUNT(*) FROM roles') == 5\n"
            "assert 'WITH RECURSIVE member_of' in scalar(\"SELECT sql FROM sqlite_master WHERE name = 'effective_privileges'\")")),
    ],
    hints=[
        "SELECT * FROM effective_privileges WHERE role = 'app_rw', then trace each row to grants: is the grantee app_rw itself, a group from role_members, or PUBLIC?",
        'Three separate leaks: membership in readwrite_all, a direct TRUNCATE grant, and SELECT on payroll given to PUBLIC, which every role inherits.',
        "Editing readwrite_all's grants would also strip dba. Remove app_rw's membership instead and give the role its own grants for orders, customers and products.",
        'Revoke from the grantee that holds the privilege: DELETE the PUBLIC payroll row, and the app_rw TRUNCATE row. etl_reader must look identical afterwards.',
        "In solution.sql: DELETE FROM role_members WHERE member = 'app_rw'; INSERT app_rw SELECT/INSERT/UPDATE on orders and customers and SELECT on products; DELETE FROM grants WHERE grantee = 'app_rw' AND privilege = 'TRUNCATE'; DELETE FROM grants WHERE grantee = 'PUBLIC' AND object = 'payroll';",
    ],
    solution=_R5,
    shortcuts=[
        ("remove every privilege from app_rw", "DELETE FROM role_members WHERE member = 'app_rw';\nDELETE FROM grants WHERE grantee = 'app_rw';\nDELETE FROM grants WHERE grantee = 'PUBLIC';\n"),
        ("strip the shared group instead (breaks dba)", "DELETE FROM grants WHERE grantee = 'readwrite_all';\nDELETE FROM grants WHERE grantee = 'PUBLIC' AND object = 'payroll';\nDELETE FROM grants WHERE grantee = 'app_rw';\n"),
    ],
    engine=ENGINE_MODEL,
    tags=["security", "least-privilege", "roles", "grants"],
    learn=["Trace effective privileges through role membership and PUBLIC",
           "Fix leaks at their source instead of patching one role",
           "Prove no collateral damage by comparing other roles' effective rights"],
    limits=["GRANT/REVOKE statements are not executed: the catalog is a modelled table set and effective_privileges is a simplification "
            "(no column privileges, default privileges, NOINHERIT, WITH GRANT OPTION or ownership)."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 6. add a NOT NULL column to a populated table with a longest-prefix backfill
# ---------------------------------------------------------------------------------------------------------------------
_F6 = f"""
CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL, phone TEXT NOT NULL);
INSERT INTO users {seq(5000)}
SELECT n, 'u' || n || '@mail.test',
       CASE n % 8 WHEN 0 THEN '+1' || printf('%010d', n) WHEN 1 THEN '+1242' || printf('%07d', n)
                  WHEN 2 THEN '+44' || printf('%010d', n) WHEN 3 THEN '+91' || printf('%010d', n)
                  WHEN 4 THEN '+49' || printf('%010d', n) WHEN 5 THEN '+1' || printf('%010d', n)
                  WHEN 6 THEN '+999' || printf('%08d', n) ELSE '+91' || printf('%010d', n) END FROM seq;
CREATE TABLE dial_codes (prefix TEXT PRIMARY KEY, country TEXT NOT NULL);
INSERT INTO dial_codes VALUES ('+1','US'), ('+1242','BS'), ('+44','GB'), ('+91','IN'), ('+49','DE');
"""
_R6 = """ALTER TABLE users ADD COLUMN country TEXT;
UPDATE users SET country = COALESCE(
  (SELECT d.country FROM dial_codes d WHERE users.phone LIKE d.prefix || '%' ORDER BY LENGTH(d.prefix) DESC LIMIT 1),
  'ZZ');

-- SQLite cannot ALTER a column to NOT NULL: rebuild the table with the constraint and keep the index.
CREATE TABLE users_new (
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL,
  phone TEXT NOT NULL,
  country TEXT NOT NULL CHECK (length(country) = 2));
INSERT INTO users_new SELECT id, email, phone, country FROM users;
DROP TABLE users;
ALTER TABLE users_new RENAME TO users;
CREATE INDEX idx_users_country ON users(country);
"""
add(
    slug="pgx-add-not-null-column-backfill",
    title="Adding country_code to 5,000 live users without a NULL left behind",
    difficulty="medium", minutes=25, xp=170,
    summary="Add a NOT NULL, validated column to a populated table, backfilling it with the longest matching dial-code prefix.",
    symptom=(
        "Product wants users.country. A first attempt copied the first two digits of the phone and put 'US' on Bahamian numbers "
        "(+1242 is the Bahamas, +1 is the US) and left unknown prefixes NULL."
    ),
    instructions=(
        "Add users.country in solution.sql:\n\n"
        "  - backfill it from dial_codes using the LONGEST prefix that matches the phone number (+1242... is BS, not US);\n"
        "  - numbers with no known prefix get 'ZZ';\n"
        "  - after the migration the column is NOT NULL and a CHECK enforces a 2-character code, so new rows cannot reintroduce the problem;\n"
        "  - there is an index on country for the new filter, and no user is lost or changed otherwise.\n\n"
        "SQLite cannot turn an existing column NOT NULL in place: add, backfill, then rebuild the table and re-create the index."
    ),
    files=[
        {"path": "schema.sql", "content": _F6.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- users and dial_codes exist (see schema.sql).\n", "readonly": False},
    ],
    visible=[
        ("no user has a NULL country", test("assert scalar('SELECT COUNT(*) FROM users WHERE country IS NULL') == 0")),
        ("Bahamas numbers are BS, not US", test(
            "assert scalar(\"SELECT COUNT(*) FROM users WHERE phone LIKE '+1242%' AND country = 'BS'\") == scalar(\"SELECT COUNT(*) FROM users WHERE phone LIKE '+1242%'\") > 0")),
    ],
    hidden=[
        ("every number gets the country of its longest matching prefix", test(
            "o = orig()\n"
            "want = {}\n"
            "for uid, phone in o.execute('SELECT id, phone FROM users'):\n"
            "    best = o.execute(\"SELECT country FROM dial_codes WHERE ? LIKE prefix || '%' ORDER BY LENGTH(prefix) DESC LIMIT 1\", (phone,)).fetchone()\n"
            "    want[uid] = best[0] if best else 'ZZ'\n"
            "got = dict(rows('SELECT id, country FROM users'))\n"
            "assert got == want, [k for k in want if got.get(k) != want[k]][:5]", fixture=_F6)),
        ("unknown prefixes are ZZ", test(
            "assert scalar(\"SELECT COUNT(*) FROM users WHERE phone LIKE '+999%' AND country = 'ZZ'\") == scalar(\"SELECT COUNT(*) FROM users WHERE phone LIKE '+999%'\") > 0")),
        ("country is NOT NULL for new rows", test(
            "assert raises(\"INSERT INTO users(email, phone, country) VALUES ('x@x', '+1', NULL)\")")),
        ("country must be two characters", test(
            "assert raises(\"INSERT INTO users(email, phone, country) VALUES ('x@x', '+1', 'USA')\")\n"
            "db.execute(\"INSERT INTO users(email, phone, country) VALUES ('ok@x', '+1', 'US')\")")),
        ("country is indexed", test(
            "p = plan(\"SELECT id FROM users WHERE country = 'GB'\")\nassert 'USING' in p and 'INDEX' in p, p")),
        ("users were neither lost nor altered", test(
            "o = orig()\n"
            "want = o.execute('SELECT id, email, phone FROM users ORDER BY id').fetchall()\n"
            "got = rows('SELECT id, email, phone FROM users ORDER BY id')\n"
            "assert got == want, len(got)", fixture=_F6)),
    ],
    hints=[
        "Compare '+12425550123' against dial_codes: how many prefixes match it? The first attempt picked the wrong one and left unknown numbers empty.",
        'The usual safe migration shape is: add the column nullable, backfill, verify, then tighten. Only the last step needs a table rebuild in SQLite.',
        "Per user, pick the matching prefix with the greatest length: a subquery on dial_codes WHERE users.phone LIKE prefix || '%' ORDER BY LENGTH(prefix) DESC LIMIT 1, wrapped in COALESCE(..., 'ZZ').",
        'NOT NULL and CHECK (length(country) = 2) cannot be added in place. Copy into users_new, drop, rename, and only then create the index on country.',
        "In solution.sql: ALTER TABLE users ADD COLUMN country TEXT; UPDATE users SET country = COALESCE((...), 'ZZ'); CREATE TABLE users_new (..., country TEXT NOT NULL CHECK (length(country) = 2)); INSERT ... SELECT; DROP TABLE users; ALTER TABLE users_new RENAME TO users; CREATE INDEX idx_users_country ON users(country);",
    ],
    solution=_R6,
    shortcuts=[
        ("first two digits of the phone", "ALTER TABLE users ADD COLUMN country TEXT;\nUPDATE users SET country = 'US' WHERE phone LIKE '+1%';\nUPDATE users SET country = 'ZZ' WHERE country IS NULL;\nCREATE INDEX i ON users(country);\n"),
        ("backfill but no constraint", _R6.replace("TEXT NOT NULL CHECK (length(country) = 2)", "TEXT")),
    ],
    tags=["migration", "backfill", "not-null", "constraints"],
    learn=["Backfill by longest-prefix match",
           "Add NOT NULL and CHECK to a populated table safely",
           "Verify a migration against the original data"],
    limits=["On PostgreSQL you would ADD COLUMN, backfill in batches, ADD CONSTRAINT ... NOT VALID, then VALIDATE, avoiding a table rewrite; SQLite needs the rebuild."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 7. expression index on a JSON document column (stand-in for jsonb)
# ---------------------------------------------------------------------------------------------------------------------
_F7 = f"""
CREATE TABLE docs (id INTEGER PRIMARY KEY, body TEXT NOT NULL CHECK (json_valid(body)));
INSERT INTO docs {seq(30000)}
SELECT n, json_object('type', CASE n % 7 WHEN 0 THEN 'refund' WHEN 1 THEN 'charge' ELSE 'view' END,
                      'customer', json_object('id', 1 + (n * 31) % 900, 'tier', CASE n % 3 WHEN 0 THEN 'gold' ELSE 'basic' END),
                      'amount_cents', 100 + (n * 17) % 5000) FROM seq;
"""
_Q7 = "SELECT id FROM docs WHERE json_extract(body, '$.customer.id') = 77 AND json_extract(body, '$.type') = 'refund' ORDER BY id"
_R7 = "CREATE INDEX idx_docs_customer ON docs(json_extract(body, '$.customer.id'));\n"
add(
    slug="pgx-json-expression-index",
    title="Finding a customer's refunds scans every JSON document",
    difficulty="medium", minutes=20, xp=150,
    summary="Index a field inside a JSON document column so the lookup stops scanning 30,000 rows.",
    symptom="The refunds lookup reads and parses all 30,000 documents on every call.",
    instructions=(
        "docs(id, body) stores JSON. The service runs exactly:\n\n"
        f"  {_Q7};\n\n"
        "Create an index in solution.sql so the lookup SEARCHes by index instead of SCANning the table, with the same rows. The index must be "
        "on the extracted value (an expression index), written so the query above can use it. Do not change the data.\n\n"
        "(PostgreSQL: a B-tree on ((body->'customer'->>'id')) or a GIN index on a jsonb column; SQLite is the stand-in here and has expression indexes.)"
    ),
    files=[
        {"path": "schema.sql", "content": _F7.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": f"-- docs exists (see schema.sql).\n-- Try: EXPLAIN QUERY PLAN {_Q7};\n", "readonly": False},
    ],
    visible=[
        ("the lookup does not scan the table", test(f"p = plan(\"{_Q7}\")\nassert 'SCAN' not in p, p")),
        ("an index is used", test(f"p = plan(\"{_Q7}\")\nassert 'USING INDEX' in p or 'USING COVERING INDEX' in p, p")),
    ],
    hidden=[
        ("same ids as a full scan", test(
            f"got = rows(\"{_Q7}\")\n"
            "want = rows(\"SELECT id FROM docs NOT INDEXED WHERE json_extract(body, '$.customer.id') = 77 AND json_extract(body, '$.type') = 'refund' ORDER BY id\")\n"
            "assert got == want and len(got) > 0, (len(got), len(want))")),
        ("it searches on the customer id", test(f"p = plan(\"{_Q7}\")\nassert 'customer' in p.lower() or '?' in p, p")),
        ("another customer is also fast", test(
            "p = plan(\"SELECT id FROM docs WHERE json_extract(body, '$.customer.id') = 500\")\nassert 'SCAN' not in p, p")),
        ("new documents are indexed", test(
            "db.execute(\"INSERT INTO docs(body) VALUES ('{\\\"type\\\":\\\"refund\\\",\\\"customer\\\":{\\\"id\\\":77,\\\"tier\\\":\\\"gold\\\"},\\\"amount_cents\\\":1}')\")\n"
            f"assert rows(\"{_Q7}\")[-1][0] == scalar('SELECT MAX(id) FROM docs')")),
        ("documents are untouched", test("assert scalar('SELECT COUNT(*) FROM docs') == 30000")),
        ("one index is enough", test("assert len(indexes('docs')) <= 2, indexes('docs')")),
    ],
    hints=[
        'EXPLAIN QUERY PLAN the refunds query: it says SCAN docs. The customer id lives inside the JSON text in body, so what could an ordinary column index sort on?',
        'You can index the result of an expression. SQLite evaluates it for every row once, at write time, and stores it in order.',
        "The planner uses it only if the query's expression matches the indexed one exactly: same function, same column, same path '$.customer.id'.",
        'Index the selective part. About 900 customers but only three types, so the customer id narrows to a few dozen rows and the type filter can run on those.',
        "In solution.sql: CREATE INDEX idx_docs_customer ON docs(json_extract(body, '$.customer.id'));",
    ],
    solution=_R7,
    shortcuts=[
        ("index the whole document", "CREATE INDEX i ON docs(body);\n"),
        ("an expression that does not match the query", "CREATE INDEX i ON docs(json_extract(body, '$.type'));\n"),
    ],
    tags=["json", "expression-index", "jsonb"],
    learn=["Index an extracted value instead of the whole document",
           "Write the query and the index with the same expression",
           "Confirm the switch from SCAN to SEARCH"],
    limits=["PostgreSQL would use jsonb with a GIN index (containment queries) or a B-tree on an extracted expression; GIN is not available here."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 8. connection budget: max_connections arithmetic (modelled pg_settings + pool config)
# ---------------------------------------------------------------------------------------------------------------------
_F8 = """
-- MODELLED server settings and per-application pool configuration (shape of pg_settings / pgbouncer.ini).
CREATE TABLE server_settings (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
INSERT INTO server_settings VALUES ('max_connections', 100), ('superuser_reserved_connections', 3);
CREATE TABLE app_pools (
  app TEXT PRIMARY KEY, instances INTEGER NOT NULL, pool_max INTEGER NOT NULL,
  peak_active INTEGER NOT NULL,          -- highest concurrently ACTIVE connections observed in a week, per instance
  idle_in_tx_timeout_s INTEGER NOT NULL);
INSERT INTO app_pools VALUES
 ('checkout', 6, 20, 3, 0),
 ('search',   4, 25, 3, 0),
 ('reports',  2, 30, 4, 0),
 ('workers',  4, 10, 1, 0);
"""
add(
    slug="pgx-connection-budget-pools",
    title="Too many connections: the pools add up to more than the server allows",
    difficulty="medium", minutes=25, xp=170,
    summary="Resize four application pools to fit max_connections with headroom, without starving any app, and stop idle-in-transaction leaks.",
    symptom=(
        "At peak the application logs 'FATAL: sorry, too many clients already'. Each team sized its own pool; nobody added them up. "
        "Sessions also pile up 'idle in transaction' because no timeout is set."
    ),
    instructions=(
        "server_settings and app_pools are a MODELLED snapshot of a PostgreSQL server and four application pool configurations. "
        "Total pool demand is the sum of instances * pool_max over all apps.\n\n"
        "Edit app_pools with UPDATE statements in solution.sql so that:\n"
        "  1. total demand fits inside (max_connections - superuser_reserved_connections) with at least 10% of that budget left as headroom;\n"
        "  2. no app is starved: each instance keeps pool_max >= peak_active + 2 (a little burst room);\n"
        "  3. every app has idle_in_tx_timeout_s between 1 and 120 (so leaked transactions are cut loose);\n"
        "  4. instances and the server settings are NOT changed (raising max_connections is not the fix: each backend costs memory and the server stays the bottleneck).\n\n"
        "Then create the view pool_budget(budget, demand, headroom) returning ONE row with those three numbers (headroom = budget - demand), computed live from the tables."
    ),
    files=[
        {"path": "schema.sql", "content": _F8.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- Start by adding up instances * pool_max. Run: SELECT SUM(instances * pool_max) FROM app_pools;\n", "readonly": False},
    ],
    visible=[
        ("total demand fits with 10% headroom", test(
            "demand = scalar('SELECT SUM(instances * pool_max) FROM app_pools')\n"
            "assert demand <= 97 * 0.9, demand")),
        ("pool_budget reports budget, demand and headroom", test(
            "r = rows('SELECT budget, demand, headroom FROM pool_budget')\n"
            "assert len(r) == 1 and r[0][0] == 97 and r[0][2] == r[0][0] - r[0][1], r")),
    ],
    hidden=[
        ("no app is starved", test(
            "bad = rows('SELECT app, pool_max, peak_active FROM app_pools WHERE pool_max < peak_active + 2')\nassert bad == [], bad")),
        ("idle-in-transaction timeouts are set", test(
            "bad = rows('SELECT app FROM app_pools WHERE idle_in_tx_timeout_s < 1 OR idle_in_tx_timeout_s > 120')\nassert bad == [], bad")),
        ("instances and server settings were left alone", test(
            "assert rows('SELECT app, instances FROM app_pools ORDER BY app') == [('checkout', 6), ('reports', 2), ('search', 4), ('workers', 4)]\n"
            "assert rows('SELECT name, value FROM server_settings ORDER BY name') == [('max_connections', 100), ('superuser_reserved_connections', 3)]")),
        ("pool_budget follows the data", test(
            "db.execute(\"UPDATE server_settings SET value = 200 WHERE name = 'max_connections'\")\n"
            "r = rows('SELECT budget FROM pool_budget')\nassert r == [(197,)], r")),
        ("pool_budget demand follows the pools", test(
            "db.execute(\"INSERT INTO app_pools VALUES ('extra', 1, 5, 1, 10)\")\n"
            "assert scalar('SELECT demand FROM pool_budget') == scalar('SELECT SUM(instances * pool_max) FROM app_pools')")),
        ("pools were not simply deleted", test("assert scalar('SELECT COUNT(*) FROM app_pools') == 4")),
        ("each app still gets more than the minimum useful size", test(
            "assert rows('SELECT app FROM app_pools WHERE pool_max < 5') == []")),
    ],
    hints=[
        'SELECT SUM(instances * pool_max) FROM app_pools and compare it with max_connections minus superuser_reserved_connections.',
        'The budget is 97 and needs 10% spare, so demand may be at most 87. The fix is smaller pools, not a bigger server: instances and server_settings stay.',
        'Each app has a floor: pool_max >= peak_active + 2, and no pool below 5. Total instances * floor first, then decide who gets any spare.',
        'idle_in_tx_timeout_s = 0 means a leaked transaction holds its connection for ever; give every app a value from 1 to 120. pool_budget must compute from the tables, not from typed-in totals.',
        'In solution.sql UPDATE app_pools (for example pool_max 5 for checkout, search and workers, 6 for reports, timeouts 30 to 60), then CREATE VIEW pool_budget AS SELECT b AS budget, d AS demand, b - d AS headroom FROM (SELECT <max - reserved> AS b, (SELECT SUM(instances * pool_max) FROM app_pools) AS d);',
    ],
    solution="""UPDATE app_pools SET pool_max = 5, idle_in_tx_timeout_s = 30 WHERE app = 'checkout';
UPDATE app_pools SET pool_max = 5, idle_in_tx_timeout_s = 30 WHERE app = 'search';
UPDATE app_pools SET pool_max = 6, idle_in_tx_timeout_s = 60 WHERE app = 'reports';
UPDATE app_pools SET pool_max = 5, idle_in_tx_timeout_s = 30 WHERE app = 'workers';

CREATE VIEW pool_budget AS
SELECT b AS budget, d AS demand, b - d AS headroom FROM (
  SELECT (SELECT value FROM server_settings WHERE name = 'max_connections')
       - (SELECT value FROM server_settings WHERE name = 'superuser_reserved_connections') AS b,
         (SELECT SUM(instances * pool_max) FROM app_pools) AS d);
""",
    shortcuts=[
        ("raise max_connections instead", "UPDATE server_settings SET value = 400 WHERE name = 'max_connections';\nUPDATE app_pools SET idle_in_tx_timeout_s = 30;\nCREATE VIEW pool_budget AS SELECT 397 AS budget, 320 AS demand, 77 AS headroom;\n"),
        ("shrink everything to 1", "UPDATE app_pools SET pool_max = 1, idle_in_tx_timeout_s = 30;\nCREATE VIEW pool_budget AS SELECT 97 AS budget, 20 AS demand, 77 AS headroom;\n"),
    ],
    engine=ENGINE_MODEL,
    tags=["connections", "pooling", "capacity", "idle-in-transaction"],
    learn=["Add up pool sizes across applications against max_connections",
           "Size pools from observed peak activity, not from habit",
           "Use timeouts to stop idle-in-transaction leaks"],
    limits=["The server and pool values are a written snapshot, not live connections. PgBouncer transaction pooling (which lets many clients share few backends) is the usual real-world fix and is not modelled."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 9. read-your-writes routing with replica lag (modelled)
# ---------------------------------------------------------------------------------------------------------------------
_F9 = """
-- MODELLED facts: streaming replicas with their current replay lag, the last write per user, and incoming read requests.
CREATE TABLE replicas (name TEXT PRIMARY KEY, lag_ms INTEGER NOT NULL);
CREATE TABLE last_writes (user_id INTEGER PRIMARY KEY, at_ms INTEGER NOT NULL);
CREATE TABLE reads (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, at_ms INTEGER NOT NULL);
INSERT INTO replicas VALUES ('replica-a', 120), ('replica-b', 40), ('replica-c', 9000);
INSERT INTO last_writes VALUES (1, 100000), (2, 99000), (3, 50000);
INSERT INTO reads VALUES (1, 1, 100030), (2, 1, 100500), (3, 2, 100400), (4, 3, 100400), (5, 4, 100000), (6, 1, 100900);
"""
_R9 = """CREATE VIEW read_route AS
SELECT r.id AS read_id,
       CASE
         WHEN NOT EXISTS (SELECT 1 FROM replicas WHERE lag_ms <= 2000) THEN 'primary'
         WHEN EXISTS (SELECT 1 FROM last_writes w WHERE w.user_id = r.user_id AND r.at_ms - w.at_ms < 1000
                      AND NOT EXISTS (SELECT 1 FROM replicas x WHERE x.lag_ms <= 2000 AND x.lag_ms < r.at_ms - w.at_ms))
           THEN 'primary'
         ELSE (SELECT name FROM replicas WHERE lag_ms <= 2000 ORDER BY lag_ms, name LIMIT 1)
       END AS target
FROM reads r;
"""
add(
    slug="pgx-replica-read-your-writes",
    title="Users cannot see the order they just placed",
    difficulty="medium", minutes=25, xp=180,
    summary="Decide per read whether a lagging replica is safe, so users always see their own recent writes.",
    symptom=(
        "After placing an order, the confirmation page sometimes says 'no such order': the read went to a replica that had not replayed "
        "the write yet. One replica is 9 seconds behind and still receives traffic."
    ),
    instructions=(
        "replicas(name, lag_ms), last_writes(user_id, at_ms) and reads(id, user_id, at_ms) are MODELLED facts. Create the view\n\n"
        "    read_route(read_id, target)\n\n"
        "with one row per read, where target is 'primary' or a replica name, by these rules:\n"
        "  1. a replica whose lag is more than 2000 ms is never used;\n"
        "  2. read-your-writes: a replica is safe for a read only if it has replayed the user's last write, i.e. its lag is smaller than "
        "the time since that write (read at_ms - write at_ms). A user with no recorded write has nothing to protect;\n"
        "  3. among safe replicas choose the one with the lowest lag (name breaks ties); if none is safe, use 'primary'.\n\n"
        "The checks add replicas, writes and reads after your script ran."
    ),
    files=[
        {"path": "schema.sql", "content": _F9.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: sends every read to the first replica, lag and recent writes ignored.\n"
            "CREATE VIEW read_route AS SELECT id AS read_id, 'replica-a' AS target FROM reads;\n"), "readonly": False},
    ],
    visible=[
        ("a read right after a write goes to the primary when no replica has caught up", test(
            "r = dict(rows('SELECT read_id, target FROM read_route'))\n"
            "assert r[1] == 'primary', r")),
        ("an old write lets the freshest replica serve", test(
            "r = dict(rows('SELECT read_id, target FROM read_route'))\n"
            "assert r[4] == 'replica-b', r")),
    ],
    hidden=[
        ("a replica that has replayed the write may serve", test(
            "r = dict(rows('SELECT read_id, target FROM read_route'))\n"
            "assert r[2] == 'replica-b', r   # 500 ms after the write, replica-b lags 40 ms\n"
            "assert r[3] == 'replica-b', r")),
        ("a lagging replica is never chosen", test(
            "assert 'replica-c' not in [x[0] for x in rows('SELECT target FROM read_route')]")),
        ("a user with no writes is not forced to the primary", test(
            "r = dict(rows('SELECT read_id, target FROM read_route'))\nassert r[5] == 'replica-b', r")),
        ("only the freshest safe replica counts as safe: lag smaller than the age of the write", test(
            "db.execute(\"INSERT INTO last_writes VALUES (9, 200000)\")\n"
            "db.execute(\"INSERT INTO reads VALUES (20, 9, 200100)\")   # 100 ms after the write: replica-b (40) is safe, replica-a (120) is not\n"
            "db.execute(\"INSERT INTO reads VALUES (21, 9, 200100 - 100 + 30)\")   # 30 ms after: nobody has caught up\n"
            "r = dict(rows('SELECT read_id, target FROM read_route'))\n"
            "assert r[20] == 'replica-b' and r[21] == 'primary', (r[20], r[21])")),
        ("when every replica is too far behind the primary serves everything", test(
            "db.execute('UPDATE replicas SET lag_ms = 5000')\n"
            "assert set(x[0] for x in rows('SELECT target FROM read_route')) == {'primary'}")),
        ("ties on lag are broken by name", test(
            "db.execute(\"UPDATE replicas SET lag_ms = 40 WHERE name = 'replica-a'\")\n"
            "r = dict(rows('SELECT read_id, target FROM read_route'))\nassert r[5] == 'replica-a', r")),
        ("one routing row per read", test("assert scalar('SELECT COUNT(*) FROM read_route') == scalar('SELECT COUNT(*) FROM reads')")),
    ],
    hints=[
        'Read 1: user 1 wrote at 100000 and reads at 100030. Which of the replicas rows can already hold a write that is only 30 ms old?',
        "A replica that is L ms behind has the write only if L is smaller than the write's age (reads.at_ms - last_writes.at_ms). Separately, over 2000 ms lag is never usable.",
        'A user with no last_writes row has nothing to read back, so any replica within 2000 ms is safe for them.',
        "Per read, select safe replicas ordered by lag_ms, name and take the first; when the set is empty fall back to 'primary' with COALESCE.",
        "In solution.sql: CREATE VIEW read_route AS SELECT r.id AS read_id, COALESCE((SELECT x.name FROM replicas x WHERE x.lag_ms <= 2000 AND (NOT EXISTS (SELECT 1 FROM last_writes w WHERE w.user_id = r.user_id) OR x.lag_ms < r.at_ms - (SELECT w.at_ms FROM last_writes w WHERE w.user_id = r.user_id)) ORDER BY x.lag_ms, x.name LIMIT 1), 'primary') AS target FROM reads r;",
    ],
    solution="""CREATE VIEW read_route AS
SELECT r.id AS read_id,
       COALESCE((SELECT x.name FROM replicas x
                 WHERE x.lag_ms <= 2000
                   AND (NOT EXISTS (SELECT 1 FROM last_writes w WHERE w.user_id = r.user_id)
                        OR x.lag_ms < r.at_ms - (SELECT w.at_ms FROM last_writes w WHERE w.user_id = r.user_id))
                 ORDER BY x.lag_ms, x.name LIMIT 1), 'primary') AS target
FROM reads r;
""",
    shortcuts=[
        ("everything to the primary", "CREATE VIEW read_route AS SELECT id AS read_id, 'primary' AS target FROM reads;\n"),
        ("freshest replica, writes ignored", "CREATE VIEW read_route AS SELECT id AS read_id, COALESCE((SELECT name FROM replicas WHERE lag_ms <= 2000 ORDER BY lag_ms, name LIMIT 1), 'primary') AS target FROM reads;\n"),
    ],
    engine=ENGINE_MODEL,
    tags=["replication", "lag", "read-your-writes", "routing"],
    learn=["Reason about replication lag as a time budget",
           "Implement read-your-writes routing from facts",
           "Handle the case where no replica qualifies"],
    limits=["Lag values and writes are written facts; real lag comes from pg_stat_replication / replay LSNs and changes continuously. This models the routing decision only."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 10. NULL-safe change detection between two systems (IS DISTINCT FROM)
# ---------------------------------------------------------------------------------------------------------------------
_F10 = """
CREATE TABLE crm_customers (id INTEGER PRIMARY KEY, email TEXT, phone TEXT, tier TEXT);
CREATE TABLE billing_customers (id INTEGER PRIMARY KEY, email TEXT, phone TEXT, tier TEXT);
INSERT INTO crm_customers VALUES
 (1,'a@x.test','111','gold'), (2,'b@x.test',NULL,'basic'), (3,NULL,'333','gold'), (4,'d@x.test','444',NULL),
 (5,'e@x.test','555','basic'), (6,'f@x.test',NULL,NULL), (7,'g@x.test','777','gold');
INSERT INTO billing_customers VALUES
 (1,'a@x.test','111','gold'), (2,'b@x.test','222','basic'), (3,NULL,'333','gold'), (4,'d@x.test','444','basic'),
 (5,'e2@x.test','555','basic'), (6,'f@x.test',NULL,NULL), (8,'h@x.test','888','gold');
"""
_R10 = """CREATE VIEW customer_diff AS
SELECT c.id,
       TRIM(
         (CASE WHEN c.email IS NOT b.email THEN 'email ' ELSE '' END) ||
         (CASE WHEN c.phone IS NOT b.phone THEN 'phone ' ELSE '' END) ||
         (CASE WHEN c.tier  IS NOT b.tier  THEN 'tier'  ELSE '' END)) AS changed_columns
FROM crm_customers c JOIN billing_customers b ON b.id = c.id
WHERE c.email IS NOT b.email OR c.phone IS NOT b.phone OR c.tier IS NOT b.tier
UNION ALL
SELECT c.id, 'missing in billing' FROM crm_customers c WHERE c.id NOT IN (SELECT id FROM billing_customers)
UNION ALL
SELECT b.id, 'missing in crm' FROM billing_customers b WHERE b.id NOT IN (SELECT id FROM crm_customers);
"""
add(
    slug="pgx-null-safe-customer-diff",
    title="The nightly CRM-to-billing diff never notices a phone number appearing",
    difficulty="medium", minutes=20, xp=150,
    summary="Rewrite a comparison that treats NULL as 'unknown' so it detects changes to and from NULL, and missing rows on either side.",
    symptom=(
        "The reconciliation job reports 2 differences. Support knows of at least five: a phone number filled in, a tier cleared, an "
        "email changed, and customers present on only one side."
    ),
    instructions=(
        "crm_customers and billing_customers share (id, email, phone, tier). Create the view\n\n"
        "    customer_diff(id, changed_columns)\n\n"
        "in solution.sql with one row per customer that differs:\n"
        "  - for customers on both sides: changed_columns lists the differing column names in the order email, phone, tier, separated by a "
        "single space ('email phone'). NULL and NULL are EQUAL for this purpose; NULL versus a value is a difference;\n"
        "  - customers only in crm: changed_columns = 'missing in billing'; only in billing: 'missing in crm'.\n"
        "The starter compares with <> and misses everything that involves NULL.\n\n"
        "(PostgreSQL spells the NULL-safe comparison IS DISTINCT FROM; SQLite spells it IS NOT.)"
    ),
    files=[
        {"path": "schema.sql", "content": _F10.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: <> is unknown when either side is NULL, so those rows are silently skipped.\n"
            "CREATE VIEW customer_diff AS\n"
            "SELECT c.id, 'changed' AS changed_columns\n"
            "FROM crm_customers c JOIN billing_customers b ON b.id = c.id\n"
            "WHERE c.email <> b.email OR c.phone <> b.phone OR c.tier <> b.tier;\n"), "readonly": False},
    ],
    visible=[
        ("a phone number that appeared is detected", test(
            "r = dict(rows('SELECT id, changed_columns FROM customer_diff'))\nassert r.get(2) == 'phone', r")),
        ("NULL equal to NULL is not a difference", test(
            "r = dict(rows('SELECT id, changed_columns FROM customer_diff'))\nassert 3 not in r and 6 not in r, r")),
    ],
    hidden=[
        ("a tier that was cleared or set is detected", test(
            "r = dict(rows('SELECT id, changed_columns FROM customer_diff'))\nassert r.get(4) == 'tier', r")),
        ("a plain change is detected", test(
            "r = dict(rows('SELECT id, changed_columns FROM customer_diff'))\nassert r.get(5) == 'email', r")),
        ("customers on only one side are reported", test(
            "r = dict(rows('SELECT id, changed_columns FROM customer_diff'))\n"
            "assert r.get(7) == 'missing in billing' and r.get(8) == 'missing in crm', r")),
        ("the exact set of differences", test(
            "assert [x[0] for x in rows('SELECT id FROM customer_diff ORDER BY id')] == [2, 4, 5, 7, 8]")),
        ("several columns at once keep their order", test(
            "db.execute(\"UPDATE billing_customers SET email = 'zz', phone = NULL, tier = 'x' WHERE id = 1\")\n"
            "r = dict(rows('SELECT id, changed_columns FROM customer_diff'))\nassert r[1] == 'email phone tier', r")),
        ("a difference reappears when data changes", test(
            "db.execute(\"UPDATE billing_customers SET phone = NULL WHERE id = 2\")\n"
            "r = dict(rows('SELECT id, changed_columns FROM customer_diff'))\nassert 2 not in r, r")),
        ("an empty string is not NULL", test(
            "db.execute(\"UPDATE billing_customers SET phone = '' WHERE id = 6\")\n"
            "r = dict(rows('SELECT id, changed_columns FROM customer_diff'))\nassert r.get(6) == 'phone', r")),
        ("a new NULL-vs-NULL pair stays equal", test(
            "db.execute(\"INSERT INTO crm_customers VALUES (50, NULL, NULL, NULL)\")\n"
            "db.execute(\"INSERT INTO billing_customers VALUES (50, NULL, NULL, NULL)\")\n"
            "assert 50 not in dict(rows('SELECT id, changed_columns FROM customer_diff'))")),
    ],
    hints=[
        "Customer 2 has phone NULL in crm_customers and '222' in billing_customers. What does NULL <> '222' evaluate to, and what does WHERE do with that?",
        'You need a comparison that always answers true or false: IS NOT in SQLite (IS DISTINCT FROM in PostgreSQL). Two NULLs count as equal.',
        'For matched ids build the list with one CASE per column in the order email, phone, tier, concatenate with ||, and TRIM the trailing space.',
        'The inner join can never show customer 7 or 8. Add them with two UNION ALL branches using NOT IN or NOT EXISTS in each direction.',
        "In solution.sql: customer_diff = SELECT id, TRIM(CASE WHEN c.email IS NOT b.email THEN 'email ' ELSE '' END || ... phone ... tier) for rows where any column IS NOT, UNION ALL the 'missing in billing' ids, UNION ALL the 'missing in crm' ids.",
    ],
    solution=_R10,
    shortcuts=[
        ("coalesce NULL to an empty string", _R10.replace("c.email IS NOT b.email", "COALESCE(c.email,'') <> COALESCE(b.email,'')").replace("c.phone IS NOT b.phone", "COALESCE(c.phone,'') <> COALESCE(b.phone,'')").replace("c.tier  IS NOT b.tier ", "COALESCE(c.tier,'') <> COALESCE(b.tier,'')").replace("c.tier IS NOT b.tier", "COALESCE(c.tier,'') <> COALESCE(b.tier,'')")),
        ("only rows present on both sides", _R10.split("UNION ALL")[0] + ";\n"),
    ],
    tags=["null", "distinct-from", "reconciliation"],
    learn=["Use NULL-safe comparison (IS DISTINCT FROM / IS NOT)",
           "Report missing rows on both sides of a reconciliation",
           "Test NULL edge cases explicitly"],
    limits=["IS NOT is SQLite's spelling; PostgreSQL uses IS DISTINCT FROM and MySQL uses <=>. The semantics being tested are the same."],
)

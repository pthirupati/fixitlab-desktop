"""SQLite coding labs: one distinct troubleshooting task per lab (see scripts/build_coding_labs.py for the format)."""

LABS = []

_RAISES = """def raises(stmt, params=()):
    try:
        db.execute(stmt, params)
    except sqlite3.IntegrityError:
        return True
    return False
"""


def lab(n, title, task, starter, ref, cases):
    LABS.append({"slug": f"academy-sqlite-{4 + 10 * (n - 1):03d}-troubleshoot-wal-{n}", "title": title, "task": task,
                 "starter": starter, "ref": ref,
                 "cases": [[name, (_RAISES if "raises(" in code else "") + code] for name, code in cases]})


# 2: an import that never commits
_schema = """CREATE TABLE readings (id INTEGER PRIMARY KEY, sensor TEXT NOT NULL, value REAL);
"""
lab(2, "SQLite: close the transaction that blocks every writer",
    """Fix the import script that leaves its write transaction open and never publishes its rows.
While it stays open, other writers get 'database is locked' and the WAL file cannot be checkpointed.

The script must:
  - end with no open transaction
  - keep the import atomic (leave the three inserts inside the BEGIN IMMEDIATE ... COMMIT block)
  - store all three rows (sensors t1, t2, t3)
  - set PRAGMA busy_timeout to at least 2000 milliseconds""",
    """-- The nightly import. Other services report 'database is locked' until it exits.
PRAGMA busy_timeout = 0;
""" + _schema + """BEGIN IMMEDIATE;
INSERT INTO readings(sensor, value) VALUES ('t1', 21.5);
INSERT INTO readings(sensor, value) VALUES ('t2', 19.0);
INSERT INTO readings(sensor, value) VALUES ('t3', 22.1);
-- TODO: finish the job
""",
    """PRAGMA busy_timeout = 5000;
""" + _schema + """BEGIN IMMEDIATE;
INSERT INTO readings(sensor, value) VALUES ('t1', 21.5);
INSERT INTO readings(sensor, value) VALUES ('t2', 19.0);
INSERT INTO readings(sensor, value) VALUES ('t3', 22.1);
COMMIT;
""",
    [("no transaction is left open", "assert not db.in_transaction, 'a write transaction is still open'"),
     ("rows are committed", "if db.in_transaction:\n    db.rollback()\nassert rows('SELECT sensor FROM readings ORDER BY sensor') == [('t1',), ('t2',), ('t3',)]"),
     ("writers wait for the lock", "assert scalar('PRAGMA busy_timeout') >= 2000, scalar('PRAGMA busy_timeout')")])

# 3: full scans keep the write lock long
_schema = """CREATE TABLE sessions (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, expires_at TEXT NOT NULL,
                       revoked INTEGER NOT NULL DEFAULT 0);
INSERT INTO sessions(user_id, expires_at) VALUES
  (1, '2025-12-01'), (2, '2025-12-15'), (3, '2026-03-01'), (1, '2026-04-01');
"""
lab(3, "SQLite: shorten the write lock held by cleanup statements",
    """Add indexes so the session cleanup statements stop scanning the whole table while holding the write lock.
Two statements run every minute:

  DELETE FROM sessions WHERE expires_at < '2026-01-01';
  UPDATE sessions SET revoked = 1 WHERE user_id = 1;

Requirements:
  - both statements must use an index (their query plans must not contain SCAN)
  - run the DELETE once in the script, so the two expired sessions are gone
  - do not revoke anything in the script (the UPDATE is run by the application)""",
    """-- Writers queue up behind the cleanup job.
""" + _schema + """-- TODO: index the lookups, then delete the expired sessions
""",
    _schema + """CREATE INDEX idx_sessions_expires ON sessions(expires_at);
CREATE INDEX idx_sessions_user ON sessions(user_id);
DELETE FROM sessions WHERE expires_at < '2026-01-01';
""",
    [("expiry delete uses an index", "plan = explain(\"DELETE FROM sessions WHERE expires_at < '2026-01-01'\")\nassert 'INDEX' in plan and 'SCAN' not in plan, plan"),
     ("revoke uses an index", "plan = explain('UPDATE sessions SET revoked = 1 WHERE user_id = 1')\nassert 'INDEX' in plan and 'SCAN' not in plan, plan"),
     ("expired sessions removed", "assert rows('SELECT expires_at FROM sessions ORDER BY expires_at') == [('2026-03-01',), ('2026-04-01',)]"),
     ("nothing revoked", "assert len(indexes('sessions')) >= 2, indexes('sessions')\nassert scalar('SELECT COUNT(*) FROM sessions WHERE revoked = 1') == 0")])

# 4: retried writes duplicated rows
_schema = """CREATE TABLE payments (id INTEGER PRIMARY KEY, request_id TEXT NOT NULL, amount INTEGER NOT NULL);
INSERT INTO payments(request_id, amount) VALUES
  ('r-1', 500), ('r-2', 250), ('r-1', 500), ('r-3', 900), ('r-2', 250), ('r-1', 500);
"""
lab(4, "SQLite: make retried writes idempotent",
    """Fix the payments table so a write retried after 'database is locked' cannot be stored twice.

Requirements:
  - delete the duplicate rows, keeping the row with the smallest id for each request_id
  - make request_id unique from now on (a second plain INSERT of the same request_id must fail)
  - the application retries with INSERT OR IGNORE (or ON CONFLICT DO NOTHING), which must then leave
    the original row unchanged""",
    """-- The client retried after timeouts and some payments were recorded several times.
""" + _schema + """-- TODO: remove duplicates and prevent new ones
""",
    _schema + """DELETE FROM payments WHERE id NOT IN (SELECT MIN(id) FROM payments GROUP BY request_id);
CREATE UNIQUE INDEX ux_payments_request ON payments(request_id);
""",
    [("duplicates removed", "assert rows('SELECT request_id, amount FROM payments ORDER BY id') == [('r-1', 500), ('r-2', 250), ('r-3', 900)]"),
     ("oldest rows kept", "assert [r[0] for r in rows('SELECT id FROM payments ORDER BY id')] == [1, 2, 4]"),
     ("repeat insert rejected", "assert raises(\"INSERT INTO payments(request_id, amount) VALUES ('r-1', 500)\")"),
     ("retry is harmless", "db.execute(\"INSERT OR IGNORE INTO payments(request_id, amount) VALUES ('r-2', 999)\")\nassert rows(\"SELECT amount FROM payments WHERE request_id = 'r-2'\") == [(250,)]\ndb.execute(\"INSERT OR IGNORE INTO payments(request_id, amount) VALUES ('r-9', 10)\")\nassert scalar('SELECT COUNT(*) FROM payments') == 4")])

# 5: WAL file and database never shrink
_tables = """CREATE TABLE events (id INTEGER PRIMARY KEY, day TEXT NOT NULL, payload TEXT);
CREATE INDEX idx_events_day ON events(day);
INSERT INTO events(day, payload) VALUES
  ('2026-01-01', 'a'), ('2026-01-02', 'b'), ('2026-02-01', 'c'), ('2026-02-02', 'd');
"""
lab(5, "SQLite: cap the WAL file size and reclaim free pages",
    """Fix the disk usage of the event store: the -wal file stays at its peak size and deleted rows free no space.

Requirements:
  - PRAGMA auto_vacuum = INCREMENTAL, set before the first table is created (it is ignored afterwards)
  - PRAGMA journal_size_limit of 67108864 bytes (64 MiB), so the WAL is truncated back after a checkpoint
  - delete the events with day earlier than '2026-02-01'
  - keep the events table and its index on day""",
    """-- The disk alert fires every week although old events are purged.
PRAGMA journal_size_limit = -1;
""" + _tables + """-- TODO: reclaim space and purge January
""",
    """PRAGMA auto_vacuum = INCREMENTAL;
PRAGMA journal_size_limit = 67108864;
""" + _tables + """DELETE FROM events WHERE day < '2026-02-01';
""",
    [("incremental vacuum enabled", "assert scalar('PRAGMA auto_vacuum') == 2, scalar('PRAGMA auto_vacuum')"),
     ("wal size is capped", "assert scalar('PRAGMA journal_size_limit') == 67108864, scalar('PRAGMA journal_size_limit')"),
     ("old events purged", "assert rows('SELECT day FROM events ORDER BY day') == [('2026-02-01',), ('2026-02-02',)]"),
     ("index kept", "assert 'idx_events_day' in indexes('events')")])

# 6: lost updates on a counter
_schema = """CREATE TABLE posts (id INTEGER PRIMARY KEY, title TEXT, comment_count INTEGER NOT NULL DEFAULT 0);
CREATE TABLE comments (id INTEGER PRIMARY KEY, post_id INTEGER NOT NULL, body TEXT);
INSERT INTO posts(id, title, comment_count) VALUES (1, 'WAL basics', 1), (2, 'Backups', 5), (3, 'Vacuum', 0);
INSERT INTO comments(post_id, body) VALUES (1, 'a'), (1, 'b'), (1, 'c'), (2, 'd');
"""
_sync = """UPDATE posts SET comment_count = (SELECT COUNT(*) FROM comments WHERE comments.post_id = posts.id);
CREATE TRIGGER comments_ai AFTER INSERT ON comments BEGIN
  UPDATE posts SET comment_count = comment_count + 1 WHERE id = NEW.post_id;
END;
CREATE TRIGGER comments_ad AFTER DELETE ON comments BEGIN
  UPDATE posts SET comment_count = comment_count - 1 WHERE id = OLD.post_id;
END;
CREATE TRIGGER comments_au AFTER UPDATE OF post_id ON comments BEGIN
  UPDATE posts SET comment_count = comment_count - 1 WHERE id = OLD.post_id;
  UPDATE posts SET comment_count = comment_count + 1 WHERE id = NEW.post_id;
END;
"""
lab(6, "SQLite: repair counters broken by concurrent writers",
    """Fix posts.comment_count, which drifted because the application read the value, added one and wrote it back.

Requirements:
  - recalculate comment_count for every post from the comments table (posts without comments get 0)
  - keep it correct inside the database from now on, for:
      inserting a comment, deleting a comment, and moving a comment to another post (post_id updated)""",
    """-- Two writers read the same count and one increment was lost.
""" + _schema + """-- TODO: repair the counts and let the database maintain them
""",
    _schema + _sync,
    [("counts repaired", "assert rows('SELECT comment_count FROM posts ORDER BY id') == [(3,), (1,), (0,)]"),
     ("insert increments", "db.execute(\"INSERT INTO comments(post_id, body) VALUES (3, 'x')\")\nassert scalar('SELECT comment_count FROM posts WHERE id = 3') == 1"),
     ("delete decrements", "db.execute(\"DELETE FROM comments WHERE body = 'a'\")\nassert scalar('SELECT comment_count FROM posts WHERE id = 1') == 2"),
     ("move updates both posts", "db.execute(\"UPDATE comments SET post_id = 2 WHERE body = 'b'\")\nassert rows('SELECT comment_count FROM posts ORDER BY id') == [(2,), (2,), (0,)]")])

# 7: stale overwrite, optimistic locking
_schema = """CREATE TABLE configs (name TEXT PRIMARY KEY, value TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1);
INSERT INTO configs(name, value) VALUES ('max_conn', '100'), ('timeout', '30');
"""
_guard = """CREATE TRIGGER configs_version BEFORE UPDATE ON configs
WHEN NEW.version <> OLD.version + 1
BEGIN
  SELECT RAISE(ABORT, 'stale version');
END;
"""
lab(7, "SQLite: reject stale overwrites with a version check",
    """Add a trigger that stops one writer from silently overwriting another writer's change.
Each row of configs has a version. A writer reads it and must write back version + 1.

Requirements:
  - an UPDATE is accepted only when NEW.version equals OLD.version + 1
  - any other UPDATE (same version, older version, skipped version) fails with an error raised by
    RAISE(ABORT, 'stale version')
  - inserting and reading rows is unaffected
  - keep the two existing rows with version 1""",
    """-- Two admins edited the same setting; the slower one erased the faster one's change.
""" + _schema + """-- TODO: enforce the version rule
""",
    _schema + _guard,
    [("next version accepted", "db.execute(\"UPDATE configs SET value = '200', version = 2 WHERE name = 'max_conn'\")\nassert rows(\"SELECT value, version FROM configs WHERE name = 'max_conn'\") == [('200', 2)]\nassert raises(\"UPDATE configs SET value = '150', version = 2 WHERE name = 'max_conn'\")"),
     ("write without a version bump rejected", "assert raises(\"UPDATE configs SET value = '1' WHERE name = 'timeout'\")\nassert scalar(\"SELECT value FROM configs WHERE name = 'timeout'\") == '30'"),
     ("skipped and older versions rejected", "assert raises(\"UPDATE configs SET version = 3 WHERE name = 'timeout'\")\nassert raises(\"UPDATE configs SET version = 0 WHERE name = 'timeout'\")"),
     ("rows intact and inserts work", "assert rows('SELECT name, version FROM configs ORDER BY name') == [('max_conn', 1), ('timeout', 1)]\ndb.execute(\"INSERT INTO configs(name, value) VALUES ('x', 'y')\")\nassert raises(\"UPDATE configs SET value = 'z' WHERE name = 'x'\")")])

# 8: queue double claim
_schema = """CREATE TABLE jobs (id INTEGER PRIMARY KEY, status TEXT NOT NULL DEFAULT 'queued', worker TEXT);
INSERT INTO jobs(status, worker) VALUES
  ('done', 'w1'), ('running', 'w1'), ('running', 'w1'), ('running', 'w2'), ('queued', NULL), ('queued', NULL);
"""
lab(8, "SQLite: stop workers claiming more than one job",
    """Fix the job queue: a race let one worker hold several running jobs.

Requirements:
  - for each worker keep only its running job with the smallest id; put the others back to
    status 'queued' with worker NULL
  - add a partial unique index so a worker can have at most one row with status 'running'
  - done jobs are untouched, and a worker may have any number of done jobs
  - the queue lookup SELECT id FROM jobs WHERE status = 'queued' ORDER BY id LIMIT 1 must use an index""",
    """-- Worker w1 is running two jobs at once.
""" + _schema + """-- TODO: repair the queue and make a double claim impossible
""",
    _schema + """UPDATE jobs SET status = 'queued', worker = NULL
WHERE status = 'running'
  AND id NOT IN (SELECT MIN(id) FROM jobs WHERE status = 'running' GROUP BY worker);
CREATE UNIQUE INDEX ux_jobs_running ON jobs(worker) WHERE status = 'running';
CREATE INDEX idx_jobs_status ON jobs(status);
""",
    [("extra claim released", "assert rows('SELECT id, status, worker FROM jobs ORDER BY id') == [(1, 'done', 'w1'), (2, 'running', 'w1'), (3, 'queued', None), (4, 'running', 'w2'), (5, 'queued', None), (6, 'queued', None)]"),
     ("second claim rejected", "assert raises(\"UPDATE jobs SET status = 'running', worker = 'w1' WHERE id = 5\")"),
     ("done jobs unrestricted", "db.execute(\"UPDATE jobs SET status = 'done' WHERE id = 2\")\ndb.execute(\"UPDATE jobs SET status = 'running', worker = 'w1' WHERE id = 5\")\ndb.execute(\"UPDATE jobs SET status = 'done' WHERE id = 5\")\nassert scalar(\"SELECT COUNT(*) FROM jobs WHERE worker = 'w1' AND status = 'done'\") == 3"),
     ("queue lookup is indexed", "plan = explain(\"SELECT id FROM jobs WHERE status = 'queued' ORDER BY id LIMIT 1\")\nassert 'INDEX' in plan, plan")])

# 9: orphan rows and unindexed foreign key
_schema = """CREATE TABLE accounts (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE api_keys (id INTEGER PRIMARY KEY,
                       account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                       label TEXT NOT NULL);
INSERT INTO accounts(id, name) VALUES (1, 'acme'), (2, 'globex');
INSERT INTO api_keys(account_id, label) VALUES (1, 'ci'), (2, 'deploy'), (7, 'ghost'), (9, 'old');
"""
lab(9, "SQLite: enforce foreign keys and clean up orphans",
    """Fix the database where foreign keys were never enforced and deleted accounts left their API keys behind.

Requirements:
  - turn foreign key enforcement on for this connection
  - delete the api_keys rows whose account does not exist
  - PRAGMA foreign_key_check must report nothing
  - deleting an account removes its keys
  - add an index on api_keys(account_id), so that cascade does not scan the table while holding the
    write lock""",
    """-- Keys of deleted accounts still authenticate.
PRAGMA foreign_keys = OFF;
""" + _schema + """-- TODO: enforce the relationship and repair the data
""",
    _schema + """PRAGMA foreign_keys = ON;
DELETE FROM api_keys WHERE account_id NOT IN (SELECT id FROM accounts);
CREATE INDEX idx_api_keys_account ON api_keys(account_id);
""",
    [("enforcement on", "assert scalar('PRAGMA foreign_keys') == 1\nassert raises(\"INSERT INTO api_keys(account_id, label) VALUES (42, 'x')\")"),
     ("orphans removed", "assert rows('SELECT label FROM api_keys ORDER BY id') == [('ci',), ('deploy',)]\nassert rows('PRAGMA foreign_key_check') == []"),
     ("delete cascades", "db.execute('DELETE FROM accounts WHERE id = 1')\nassert rows('SELECT label FROM api_keys') == [('deploy',)]"),
     ("child column indexed", "plan = explain('SELECT id FROM api_keys WHERE account_id = 2')\nassert 'INDEX' in plan and 'SCAN' not in plan, plan")])

# 10: half applied transfer
_schema = """CREATE TABLE wallets (id INTEGER PRIMARY KEY, balance INTEGER NOT NULL);
CREATE TABLE transfers (id INTEGER PRIMARY KEY, from_id INTEGER, to_id INTEGER, amount INTEGER,
                        credited INTEGER NOT NULL DEFAULT 0);
INSERT INTO wallets VALUES (1, 700), (2, 200), (3, 50);
INSERT INTO transfers(from_id, to_id, amount, credited) VALUES (1, 2, 100, 1), (1, 3, 200, 0), (2, 3, 25, 0);
"""
lab(10, "SQLite: finish transfers cut off by a crash",
    """Fix the wallets after a crash: each transfer had been debited in its own autocommit statement, and some were
never credited (credited = 0).

Requirements:
  - add the amount of every transfer with credited = 0 to the receiving wallet, then set credited = 1
    (both inside one transaction, so re-running the repair logic cannot half apply it)
  - several pending transfers to the same wallet must all be added
  - already credited transfers are not added again
  - end with no open transaction and PRAGMA synchronous = FULL so a committed transfer survives power loss""",
    """-- Money left the sender but never arrived.
PRAGMA synchronous = OFF;
""" + _schema + """-- TODO: repair the balances atomically
""",
    """PRAGMA synchronous = FULL;
""" + _schema + """BEGIN IMMEDIATE;
UPDATE wallets SET balance = balance +
  (SELECT COALESCE(SUM(amount), 0) FROM transfers WHERE to_id = wallets.id AND credited = 0);
UPDATE transfers SET credited = 1 WHERE credited = 0;
COMMIT;
""",
    [("pending amounts credited", "assert rows('SELECT balance FROM wallets ORDER BY id') == [(700,), (200,), (275,)], rows('SELECT * FROM wallets')"),
     ("transfers marked", "assert scalar('SELECT COUNT(*) FROM transfers WHERE credited = 1') == 3 and scalar('SELECT COUNT(*) FROM transfers') == 3"),
     ("transaction closed", "assert not db.in_transaction\nassert scalar('SELECT COUNT(*) FROM transfers WHERE credited = 0') == 0"),
     ("durable commits", "assert scalar('PRAGMA synchronous') >= 2, scalar('PRAGMA synchronous')")])

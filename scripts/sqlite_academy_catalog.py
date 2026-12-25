"""Real SQL labs for the academy SQLite pack (graded by the `sql` runtime).

Each lab is a SQL *script* the learner completes; hidden tests assert on real
query results / schema / query plans through the helpers the SQL harness puts in
scope (rows, scalar, tables, columns, indexes, explain, db, sqlite3). Nothing here
greps the SQL text, so any correct solution passes.

`catalog(topic, n)` -> dict(title_hint, stub, solution, instructions, visible, hidden, hints, description)
n (1..10) selects one of ten business domains so the ten repeats of a topic are
different schemas, not copies. `tests/test_sqlite_academy_labs.py` runs every
(topic, n): the stub must FAIL and the reference solution must PASS all tests.
"""
from __future__ import annotations

import re

# parent plural, parent singular, child plural, child singular, statuses (first = default)
DOMAINS = [
    ("customers", "customer", "orders", "order", ("new", "paid", "shipped")),
    ("members", "member", "loans", "loan", ("open", "returned", "overdue")),
    ("patients", "patient", "visits", "visit", ("booked", "seen", "cancelled")),
    ("agents", "agent", "tickets", "ticket", ("open", "pending", "closed")),
    ("students", "student", "enrollments", "enrollment", ("pending", "active", "dropped")),
    ("devices", "device", "readings", "reading", ("raw", "validated", "rejected")),
    ("suppliers", "supplier", "shipments", "shipment", ("packed", "in_transit", "delivered")),
    ("travelers", "traveler", "bookings", "booking", ("held", "confirmed", "cancelled")),
    ("clients", "client", "invoices", "invoice", ("draft", "sent", "paid")),
    ("players", "player", "matches", "match", ("scheduled", "played", "forfeited")),
]

TOPICS = (
    "learn-schema", "build-indexes", "operate-transactions", "troubleshoot-wal",
    "production-backup", "security-pragma", "automation-constraints",
    "observability-views", "backup-triggers", "integration-integrity",
)

# One concrete way bad or lost data shows up in each domain (same order as DOMAINS); used by the hints.
STORIES = [
    ("an order for a customer who was never created", "order value"),
    ("a loan against a member card that was never issued", "late fee"),
    ("a visit filed under an unregistered patient number", "consultation charge"),
    ("a ticket assigned to an agent who does not exist", "minutes logged"),
    ("an enrollment for a student who never registered", "tuition"),
    ("a reading from a device missing from the inventory", "measured value"),
    ("a shipment from a supplier that was never onboarded", "freight cost"),
    ("a booking held for a traveler with no profile", "fare"),
    ("an invoice addressed to a client who is not on file", "invoice amount"),
    ("a match result for a player who never signed up", "score"),
]


def _story(n: int) -> tuple[str, str]:
    return STORIES[(n - 1) % len(STORIES)]


# Prefix injected into every test: a tiny helper to assert a statement is rejected.
PRE = (
    "def raises(sql, params=()):\n"
    "    try:\n"
    "        db.execute(sql, params)\n"
    "    except sqlite3.IntegrityError:\n"
    "        return True\n"
    "    return False\n"
)


def _d(n: int) -> dict:
    p, ps, c, cs, st = DOMAINS[(n - 1) % len(DOMAINS)]
    return {"p": p, "ps": ps, "c": c, "cs": cs, "st": st, "fk": f"{ps}_id"}


def _seed(d: dict, n_parents: int, n_children: int) -> str:
    """Deterministic rows via recursive CTEs (no external files)."""
    p, c, fk, st = d["p"], d["c"], d["fk"], d["st"]
    return (
        f"INSERT INTO {p}(name, email) WITH RECURSIVE n(i) AS "
        f"(SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i < {n_parents}) "
        f"SELECT '{d['ps']}-' || i, '{d['ps']}' || i || '@example.test' FROM n;\n"
        f"INSERT INTO {c}({fk}, amount, status, created_at) WITH RECURSIVE n(i) AS "
        f"(SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i < {n_children}) "
        f"SELECT (i % {n_parents}) + 1, (i * 37) % 1000, "
        f"CASE i % 3 WHEN 0 THEN '{st[0]}' WHEN 1 THEN '{st[1]}' ELSE '{st[2]}' END, "
        f"datetime('2024-01-01', '+' || i || ' minutes') FROM n;\n"
    )


def _base_ddl(d: dict, *, fk_clause: str = "") -> str:
    p, c, fk, st = d["p"], d["c"], d["fk"], d["st"]
    return (
        f"CREATE TABLE {p} (\n  id INTEGER PRIMARY KEY,\n  name TEXT NOT NULL,\n  email TEXT NOT NULL\n);\n"
        f"CREATE TABLE {c} (\n  id INTEGER PRIMARY KEY,\n  {fk} INTEGER NOT NULL{fk_clause},\n"
        f"  amount INTEGER NOT NULL,\n  status TEXT NOT NULL DEFAULT '{st[0]}',\n"
        f"  created_at TEXT NOT NULL\n);\n"
    )


def _t(name: str, code: str) -> tuple[str, str]:
    return (name, PRE + code)


# ── 1. learn-schema ─────────────────────────────────────────────────────────
def _learn_schema(n: int) -> dict:
    d = _d(n)
    cs = d["cs"]
    p, ps, c, fk, st = d["p"], d["ps"], d["c"], d["fk"], d["st"]
    stub = (
        f"-- Design a schema for {p} and their {c}.\n"
        f"-- TODO: PRAGMA foreign_keys, CREATE TABLE {p}, CREATE TABLE {c}\n"
    )
    solution = (
        "PRAGMA foreign_keys = ON;\n"
        f"CREATE TABLE {p} (\n  id INTEGER PRIMARY KEY,\n  name TEXT NOT NULL,\n  email TEXT NOT NULL UNIQUE\n);\n"
        f"CREATE TABLE {c} (\n  id INTEGER PRIMARY KEY,\n  {fk} INTEGER NOT NULL REFERENCES {p}(id),\n"
        f"  amount INTEGER NOT NULL CHECK (amount >= 0),\n  status TEXT NOT NULL DEFAULT '{st[0]}',\n"
        f"  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP\n);\n"
    )
    ins_p = f"INSERT INTO {p}(name, email) VALUES ('a', 'a@x.test')"
    visible = [
        _t("both tables exist", f"assert {p!r} in tables() and {c!r} in tables(), tables()"),
        _t(f"{p} has id, name, email",
           f"assert columns({p!r}) == ['id', 'name', 'email'], columns({p!r})"),
        _t(f"{c} references {p}",
           f"assert {fk!r} in columns({c!r}), columns({c!r})"),
    ]
    hidden = [
        _t("email must be unique",
           f"db.execute({ins_p!r})\nassert raises(\"INSERT INTO {p}(name, email) VALUES ('b', 'a@x.test')\")"),
        _t("name is required",
           f"assert raises(\"INSERT INTO {p}(name, email) VALUES (NULL, 'n@x.test')\")"),
        _t("negative amount rejected",
           f"db.execute({ins_p!r})\n"
           f"assert raises(\"INSERT INTO {c}({fk}, amount) VALUES (1, -5)\")"),
        _t("orphan child rejected (foreign keys enforced)",
           f"assert raises(\"INSERT INTO {c}({fk}, amount) VALUES (999, 5)\")"),
        _t("status defaults and created_at defaults",
           f"db.execute({ins_p!r})\n"
           f"db.execute(\"INSERT INTO {c}({fk}, amount) VALUES (1, 5)\")\n"
           f"r = rows(\"SELECT status, created_at FROM {c}\")[0]\n"
           f"assert r[0] == {st[0]!r} and r[1], r"),
        _t("id is an integer primary key (auto-assigned)",
           f"db.execute({ins_p!r})\ndb.execute(\"INSERT INTO {p}(name, email) VALUES ('c', 'c@x.test')\")\n"
           f"assert scalar(\"SELECT MAX(id) FROM {p}\") == 2"),
    ]
    return dict(
        stub=stub, solution=solution, visible=visible, hidden=hidden,
        title=f"Design the {p}/{c} schema",
        instructions=(
            f"Design a small schema for {p} and their {c}.\n\n"
            f"  {p}: id (integer primary key), name (required), email (required, unique)\n"
            f"  {c}: id, {fk} (required, must reference an existing {ps}), amount (integer >= 0),\n"
            f"       status (default '{st[0]}'), created_at (default: now)\n\n"
            "SQLite does not enforce foreign keys unless you turn them on for the connection:\n"
            "start your script with PRAGMA foreign_keys = ON;\n"
        ),
        symptom=f"There is no schema yet; without constraints bad {c} data (duplicate emails, orphans, negative amounts) gets in.",
        hints=[
            f"List what a bad row looks like here: {_story(n)[0]}, one email registered to two {p}, a negative {_story(n)[1]}. "
            f"Which of the two tables should refuse each of these by itself?",
            f"{p} needs exactly the columns id, name, email, in that order: id INTEGER PRIMARY KEY numbers each {ps} automatically, "
            f"and a {ps} without a name, or with a repeated email, must be rejected by the column definitions.",
            f"In {c}, {fk} has to be NOT NULL and point at {p}(id), and amount (the {_story(n)[1]}) needs a CHECK so it cannot go below zero.",
            f"A hidden test inserts only {fk} and amount into {c} and expects status '{st[0]}' plus a filled created_at. Another inserts "
            f"{fk} = 999, which is rejected only if foreign keys are switched on for this connection.",
            f"In solution.sql: PRAGMA foreign_keys = ON; CREATE TABLE {p} (... email TEXT NOT NULL UNIQUE); then CREATE TABLE {c} with "
            f"{fk} INTEGER NOT NULL REFERENCES {p}(id), amount INTEGER NOT NULL CHECK (amount >= 0), status TEXT NOT NULL DEFAULT "
            f"'{st[0]}', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP.",
        ],
        summary=f"Declare {p} and {c} so SQLite itself rejects duplicate emails, orphan {c} and negative amounts.",
        learn=[
            f"Express the rules for a {ps} and a {cs} as NOT NULL, UNIQUE, CHECK and REFERENCES constraints",
            f"Turn on foreign-key enforcement so {fk} is actually checked",
            f"Give {c}.status ('{st[0]}') and created_at database-side defaults",
        ],
    )


# ── 2. build-indexes ────────────────────────────────────────────────────────
def _build_indexes(n: int) -> dict:
    d = _d(n)
    p, ps, c, fk, st = d["p"], d["ps"], d["c"], d["fk"], d["st"]
    q = (f"SELECT id, amount FROM {c} WHERE {fk} = 7 AND status = '{st[1]}' ORDER BY created_at")
    q_email = f"SELECT id FROM {p} WHERE email = '{ps}5@example.test'"
    stub = (
        _base_ddl(d) + _seed(d, 50, 3000)
        + f"\n-- Slow query 1:  {q}\n-- Slow query 2:  {q_email}\n"
        "-- TODO: add the indexes so both queries are index lookups, not table scans.\n"
    )
    solution = (
        _base_ddl(d) + _seed(d, 50, 3000)
        + f"CREATE INDEX idx_{c}_lookup ON {c}({fk}, status, created_at);\n"
        f"CREATE UNIQUE INDEX idx_{p}_email ON {p}(email);\n"
    )
    visible = [
        _t(f"{c} lookup uses an index",
           f"plan = explain({q!r})\nassert 'USING' in plan and 'INDEX' in plan, plan"),
        _t(f"{p} email lookup uses an index",
           f"plan = explain({q_email!r})\nassert 'INDEX' in plan, plan"),
    ]
    hidden = [
        _t("no full table scan on the child query",
           f"plan = explain({q!r})\nassert 'SCAN' not in plan, plan"),
        _t("ORDER BY is satisfied by the index (no temp b-tree sort)",
           f"plan = explain({q!r})\nassert 'TEMP B-TREE' not in plan, plan"),
        _t("email is unique",
           f"assert raises(\"INSERT INTO {p}(name, email) VALUES ('dup', '{ps}5@example.test')\")"),
        _t("data is intact",
           f"assert scalar('SELECT COUNT(*) FROM {c}') == 3000 and scalar('SELECT COUNT(*) FROM {p}') == 50"),
        _t("does not over-index",
           f"assert len(indexes({c!r})) <= 3, indexes({c!r})"),
    ]
    return dict(
        stub=stub, solution=solution, visible=visible, hidden=hidden,
        title=f"Index the {c} lookups",
        instructions=(
            f"Two hot queries are slow on a table with 3,000 {c}:\n\n  {q};\n  {q_email};\n\n"
            "Add indexes so BOTH are index lookups. The first also has an ORDER BY — choose the\n"
            "column order so SQLite does not need a separate sort. The grader checks the query\n"
            "plan (EXPLAIN QUERY PLAN), not the name of your index. Keep the data as it is.\n"
        ),
        symptom=f"The {c} lookup and the {p} email lookup scan the whole table.",
        hints=[
            f"Run EXPLAIN QUERY PLAN on the '{st[1]}' lookup for {fk} = 7. It should report a SCAN of {c} and a temporary b-tree "
            f"for the ORDER BY: which part of the query causes each line?",
            f"One composite index on {c} can serve both: the columns tested with = ({fk} and status) pin down a slice, and the next "
            f"column of the index decides the order inside that slice.",
            f"created_at must follow the two equality columns. An index on {fk} alone still has to filter '{st[1]}' rows and then sort them.",
            f"The email lookup for '{ps}5@example.test' is a second index, on {p}, and it must also refuse a duplicate address. "
            f"Leave the 3,000 {c} untouched and do not add more than three indexes to that table.",
            f"Append to solution.sql, after the INSERTs: CREATE INDEX idx_{c}_lookup ON {c}({fk}, status, created_at); "
            f"CREATE UNIQUE INDEX idx_{p}_email ON {p}(email);",
        ],
        summary=f"Index {c} and {p} so the '{st[1]}' lookup and the email lookup search instead of scanning, without a sort.",
        learn=[
            f"Read EXPLAIN QUERY PLAN output for a {c} query",
            f"Order composite index columns: {fk} and status first, created_at last",
            f"Use a UNIQUE index on {p}(email) for both speed and integrity",
        ],
    )


# ── 3. operate-transactions ─────────────────────────────────────────────────
def _operate_transactions(n: int) -> dict:
    d = _d(n)
    cs = d["cs"]
    p, c, fk, st = d["p"], d["c"], d["fk"], d["st"]
    setup = (
        f"CREATE TABLE {c} (id INTEGER PRIMARY KEY, {fk} INTEGER NOT NULL, amount INTEGER NOT NULL, status TEXT NOT NULL);\n"
        f"INSERT INTO {c}({fk}, amount, status) VALUES (1, 100, '{st[0]}'), (1, 250, '{st[0]}');\n"
    )
    stub = (
        setup
        + "\n-- TODO: in ONE transaction:\n"
        f"--   1. insert a '{st[1]}' row (amount 300)\n"
        f"--   2. open a SAVEPOINT, insert a tentative '{st[2]}' row (amount 999), then ROLL BACK TO the savepoint\n"
        f"--   3. insert a second '{st[1]}' row (amount 400)\n"
        "--   4. COMMIT\n"
    )
    solution = (
        setup + "BEGIN;\n"
        f"INSERT INTO {c}({fk}, amount, status) VALUES (1, 300, '{st[1]}');\n"
        "SAVEPOINT sp;\n"
        f"INSERT INTO {c}({fk}, amount, status) VALUES (1, 999, '{st[2]}');\n"
        "ROLLBACK TO sp;\nRELEASE sp;\n"
        f"INSERT INTO {c}({fk}, amount, status) VALUES (1, 400, '{st[1]}');\nCOMMIT;\n"
    )
    visible = [
        _t("both good rows are present",
           f"assert scalar(\"SELECT COUNT(*) FROM {c} WHERE status={st[1]!r}\") == 2"),
        _t("the tentative row was rolled back",
           f"assert scalar(\"SELECT COUNT(*) FROM {c} WHERE amount=999\") == 0"),
    ]
    hidden = [
        _t("original rows untouched",
           f"assert scalar(\"SELECT COUNT(*) FROM {c} WHERE status={st[0]!r}\") == 2"),
        _t("transaction was committed (none left open)",
           "assert db.in_transaction is False"),
        _t("total row count is exactly seed + 2",
           f"assert scalar('SELECT COUNT(*) FROM {c}') == 4"),
        _t("the tentative insert was really attempted, then undone",
           # total_changes counts rolled-back writes too: skipping the savepoint dance
           # (never inserting the tentative row) leaves fewer changes than the reference.
           f"ref = sqlite3.connect(':memory:'); ref.executescript({solution!r})\n"
           "assert db.total_changes >= ref.total_changes, (db.total_changes, ref.total_changes)"),
    ]
    return dict(
        stub=stub, solution=solution, visible=visible, hidden=hidden,
        title=f"Atomic {c} load with a savepoint",
        instructions=(
            f"The {c} table has two rows. Load new rows atomically, in ONE transaction:\n\n"
            f"  1. INSERT a '{st[1]}' row (amount 300)\n"
            f"  2. SAVEPOINT, INSERT a tentative '{st[2]}' row (amount 999), then ROLLBACK TO the savepoint\n"
            f"  3. INSERT a second '{st[1]}' row (amount 400)\n"
            "  4. COMMIT — do not leave the transaction open.\n\n"
            "The tentative row must be attempted and then undone, not simply skipped.\n"
        ),
        symptom="Rows are written one statement at a time with no atomicity; a failure mid-way leaves partial data.",
        hints=[
            f"{c} starts with two '{st[0]}' rows (100 and 250) for {fk} 1. The load adds two '{st[1]}' rows all-or-nothing and "
            f"tries a '{st[2]}' row that must be thrown away. What groups statements, and what undoes only part of a group?",
            f"Wrap the whole {cs} load in BEGIN ... COMMIT. The first insert is ({fk}, amount, status) = (1, 300, '{st[1]}'). "
            f"A script that ends with the transaction still open fails.",
            f"Set a SAVEPOINT just before the tentative 999 '{st[2]}' row. ROLLBACK TO that name undoes only the work after it; a plain "
            f"ROLLBACK would also lose the 300 '{st[1]}' row.",
            f"The 999 row has to be really inserted and then undone: the grader counts changes, so leaving the '{st[2]}' insert out fails. "
            f"After rolling back, RELEASE the savepoint and add the 400 row. {c} ends with four rows.",
            f"In solution.sql below the seed rows: BEGIN; INSERT (1,300,'{st[1]}'); SAVEPOINT sp; INSERT (1,999,'{st[2]}'); "
            f"ROLLBACK TO sp; RELEASE sp; INSERT (1,400,'{st[1]}'); COMMIT;  (each INSERT INTO {c}({fk}, amount, status)).",
        ],
        summary=f"Load two '{st[1]}' {c} atomically while rolling a tentative '{st[2]}' row back to a savepoint.",
        learn=[
            f"Group several {c} inserts into one transaction",
            f"Undo a tentative {cs} with SAVEPOINT and ROLLBACK TO without losing earlier work",
            "Check that no transaction is left open after the script",
        ],
    )


# ── 4. troubleshoot-wal ─────────────────────────────────────────────────────
def _troubleshoot_wal(n: int) -> dict:
    d = _d(n)
    c, fk, st = d["c"], d["fk"], d["st"]
    data = (f"CREATE TABLE {c} (id INTEGER PRIMARY KEY, {fk} INTEGER, status TEXT);\n"
            f"INSERT INTO {c}({fk}, status) VALUES (1, '{st[0]}'), (2, '{st[1]}');\n")
    stub = (
        "-- Production reports 'database is locked' under load, and the last power loss corrupted writes.\n"
        "PRAGMA journal_mode = DELETE;\nPRAGMA synchronous = OFF;\nPRAGMA busy_timeout = 0;\n"
        "PRAGMA wal_autocheckpoint = 0;\n" + data
    )
    solution = (
        "PRAGMA journal_mode = WAL;\nPRAGMA synchronous = NORMAL;\nPRAGMA busy_timeout = 5000;\n"
        "PRAGMA wal_autocheckpoint = 1000;\n" + data
    )
    visible = [
        _t("writers wait for locks instead of failing at once",
           "assert scalar('PRAGMA busy_timeout') >= 1000, scalar('PRAGMA busy_timeout')"),
        _t("durability is not disabled",
           "assert scalar('PRAGMA synchronous') != 0, 'synchronous=OFF risks corruption on power loss'"),
    ]
    hidden = [
        _t("busy timeout is sane (not unbounded)",
           "assert 1000 <= scalar('PRAGMA busy_timeout') <= 60000"),
        _t("synchronous is NORMAL or FULL",
           "assert scalar('PRAGMA synchronous') in (1, 2)"),
        _t("WAL auto-checkpoint is enabled and bounded",
           "assert 100 <= scalar('PRAGMA wal_autocheckpoint') <= 10000, scalar('PRAGMA wal_autocheckpoint')"),
        _t("data survived",
           f"assert scalar('SELECT COUNT(*) FROM {c}') == 2"),
    ]
    return dict(
        stub=stub, solution=solution, visible=visible, hidden=hidden,
        title="Tune SQLite for concurrent writers",
        instructions=(
            "Production reports 'database is locked' errors under load, and a power loss corrupted\n"
            "recent writes. The startup script sets risky pragmas. Fix it:\n\n"
            "  - use WAL journalling (readers no longer block the writer)\n"
            "  - keep durability on: synchronous NORMAL (safe with WAL) — never OFF\n"
            "  - make writers wait for a lock for a few seconds (busy_timeout, in milliseconds)\n"
            "  - let the WAL checkpoint automatically (wal_autocheckpoint, in pages) — 0 lets it grow forever\n\n"
            "Note: the browser grader uses an in-memory database, which always reports journal_mode\n"
            "'memory'; set journal_mode = WAL anyway — it is what you would run on the real file.\n"
            "The other three pragmas are verified.\n"
        ),
        symptom="Locked-database errors under load and risk of corruption after power loss.",
        hints=[
            f"solution.sql opens with four PRAGMA lines before the {c} table. Match them to the complaints: 'database is locked', "
            f"writes corrupted by a power loss, and a -wal file that only grows.",
            "busy_timeout = 0 makes a second writer fail immediately. It is in milliseconds; a few seconds is expected, not an hour.",
            f"synchronous = OFF skips the flush to disk, which is how recent {c} writes were damaged. With journal_mode = WAL, which level keeps durability without FULL's cost?",
            "wal_autocheckpoint = 0 means the log is never folded back into the database. Give it a bounded page count. "
            "journal_mode reads back as 'memory' in this editor, which is expected.",
            f"In solution.sql set journal_mode = WAL, synchronous = NORMAL, busy_timeout = 5000 and wal_autocheckpoint = 1000, and keep "
            f"the {c} table with its '{st[0]}' and '{st[1]}' rows.",
        ],
        summary=f"Fix the connection pragmas behind locked-database errors and lost {c} writes.",
        learn=[
            f"Relate busy_timeout and synchronous to the failures seen on the {c} database",
            "Keep the write-ahead log bounded with wal_autocheckpoint",
            "Read a pragma back to confirm what is in effect",
        ],
    )


# ── 5. production-backup ────────────────────────────────────────────────────
def _production_backup(n: int) -> dict:
    d = _d(n)
    cs, ps = d["cs"], d["ps"]
    p, c, fk = d["p"], d["c"], d["fk"]
    live = _base_ddl(d) + _seed(d, 20, 60)
    stub = live + "\n-- TODO: ATTACH a database named 'backup' and copy both tables (structure + rows) into it.\n"
    solution = (
        live + "ATTACH DATABASE ':memory:' AS backup;\n"
        f"CREATE TABLE backup.{p} (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL);\n"
        f"CREATE TABLE backup.{c} (id INTEGER PRIMARY KEY, {fk} INTEGER NOT NULL, amount INTEGER NOT NULL, "
        f"status TEXT NOT NULL, created_at TEXT NOT NULL);\n"
        f"INSERT INTO backup.{p} SELECT * FROM main.{p};\n"
        f"INSERT INTO backup.{c} SELECT * FROM main.{c};\n"
    )
    visible = [
        _t("a database named backup is attached",
           "names = [r[1] for r in rows('PRAGMA database_list')]\nassert 'backup' in names, names"),
        _t("row counts match",
           f"assert scalar('SELECT COUNT(*) FROM backup.{p}') == scalar('SELECT COUNT(*) FROM main.{p}')\n"
           f"assert scalar('SELECT COUNT(*) FROM backup.{c}') == scalar('SELECT COUNT(*) FROM main.{c}')"),
    ]
    hidden = [
        _t("backup rows are identical, not just the same count",
           f"for t in ({p!r}, {c!r}):\n"
           "    a = scalar(f'SELECT COUNT(*) FROM (SELECT * FROM main.{t} EXCEPT SELECT * FROM backup.{t})')\n"
           "    b = scalar(f'SELECT COUNT(*) FROM (SELECT * FROM backup.{t} EXCEPT SELECT * FROM main.{t})')\n"
           "    assert a == 0 and b == 0, (t, a, b)"),
        _t("backup keeps the primary keys",
           f"pk = [r for r in rows('PRAGMA backup.table_info({c})') if r[5]]\nassert pk, 'no primary key in backup'"),
        _t("backup passes integrity_check",
           "assert scalar('PRAGMA backup.integrity_check') == 'ok'"),
        _t("backup is an independent copy",
           f"db.execute('DELETE FROM main.{c}')\n"
           f"assert scalar('SELECT COUNT(*) FROM backup.{c}') == 60"),
        _t("live data untouched by the backup",
           f"assert scalar('SELECT COUNT(*) FROM main.{p}') == 20"),
    ]
    return dict(
        stub=stub, solution=solution, visible=visible, hidden=hidden,
        title=f"Snapshot the {p}/{c} database",
        instructions=(
            f"The live database has {p} (20 rows) and {c} (60 rows). Before a risky migration, take a\n"
            "snapshot inside the same connection:\n\n"
            "  1. ATTACH DATABASE ':memory:' AS backup   (on a real host this would be a file path)\n"
            "  2. create both tables in the backup schema WITH their primary keys\n"
            "  3. copy every row\n\n"
            "The grader compares row contents (EXCEPT both ways), the primary keys, and\n"
            "PRAGMA backup.integrity_check. On a real file you would also use VACUUM INTO or .backup.\n"
        ),
        symptom="No restorable copy exists before the migration.",
        hints=[
            f"The snapshot must be a second database holding its own {p} (20 rows) and {c} (60 rows). Deleting every {cs} from the "
            f"live side afterwards must leave the copy intact.",
            f"ATTACH DATABASE ':memory:' AS backup adds a schema called backup to this connection; a {ps} row in main.{p} and its copy in backup.{p} are then stored separately.",
            f"CREATE TABLE backup.{c} AS SELECT ... silently drops the PRIMARY KEY, and a hidden test reads backup.table_info({c}) for it. "
            f"Declare the columns yourself: id INTEGER PRIMARY KEY, {fk}, amount, status, created_at.",
            f"Copy each {ps} with INSERT INTO backup.{p} SELECT * FROM main.{p}, then each {cs} (with its {fk}) the same way. The check compares rows with EXCEPT in both "
            f"directions, so column order must match; finish by looking at PRAGMA backup.integrity_check.",
            f"In solution.sql after the seed data: ATTACH DATABASE ':memory:' AS backup; CREATE TABLE backup.{p} (id INTEGER PRIMARY KEY, "
            f"name TEXT NOT NULL, email TEXT NOT NULL); CREATE TABLE backup.{c} (id, {fk}, amount, status, created_at as in main); then one INSERT ... SELECT * per table.",
        ],
        summary=f"Snapshot {p} and {c} into an attached backup database with identical rows and primary keys.",
        learn=[
            f"Attach a second schema and copy {p} and {c} into it",
            f"Keep the primary key of {c} by declaring the backup table explicitly",
            "Verify a copy with EXCEPT and PRAGMA integrity_check",
        ],
    )


# ── 6. security-pragma ──────────────────────────────────────────────────────
def _security_pragma(n: int) -> dict:
    d = _d(n)
    cs = d["cs"]
    p, ps, c, fk = d["p"], d["ps"], d["c"], d["fk"]
    live = (
        f"CREATE TABLE {p} (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, api_token TEXT NOT NULL);\n"
        f"CREATE TABLE {c} (id INTEGER PRIMARY KEY, {fk} INTEGER NOT NULL REFERENCES {p}(id), amount INTEGER NOT NULL);\n"
        f"INSERT INTO {p}(name, email, api_token) VALUES ('ada', 'ada@x.test', 'tok-AAA'), ('bob', 'bob@x.test', 'tok-BBB');\n"
    )
    stub = live + (
        "\n-- TODO: harden this connection and expose a safe reporting view.\n"
    )
    solution = (
        "PRAGMA foreign_keys = ON;\nPRAGMA trusted_schema = OFF;\nPRAGMA secure_delete = ON;\n"
        + live
        + f"CREATE VIEW public_{p} AS SELECT id, name FROM {p};\n"
    )
    visible = [
        _t("foreign keys are enforced",
           "assert scalar('PRAGMA foreign_keys') == 1"),
        _t("schema is not trusted (untrusted views/triggers can't call risky functions)",
           "assert scalar('PRAGMA trusted_schema') == 0"),
        _t("deleted data is overwritten",
           "assert scalar('PRAGMA secure_delete') in (1, 2)"),
    ]
    hidden = [
        _t(f"public_{p} view exists",
           f"assert 'public_{p}' in [r[0] for r in rows(\"SELECT name FROM sqlite_master WHERE type='view'\")]"),
        _t("the view exposes only id and name",
           f"assert [r[1] for r in rows('PRAGMA table_info(public_{p})')] == ['id', 'name']"),
        _t("no secret reaches a report reader",
           f"flat = ' '.join(str(v) for r in rows('SELECT * FROM public_{p}') for v in r)\n"
           "assert 'tok-' not in flat and '@' not in flat, flat"),
        _t("view still returns the rows",
           f"assert scalar('SELECT COUNT(*) FROM public_{p}') == 2"),
        _t("orphan rows are rejected",
           f"assert raises(\"INSERT INTO {c}({fk}, amount) VALUES (99, 1)\")"),
    ]
    return dict(
        stub=stub, solution=solution, visible=visible, hidden=hidden,
        title=f"Harden the {p} database",
        instructions=(
            f"The {p} table holds an api_token and email. A reporting tool needs to read names only.\n\n"
            "Harden the connection and give reporting a safe interface:\n\n"
            "  - PRAGMA foreign_keys = ON            (referential integrity is enforced)\n"
            "  - PRAGMA trusted_schema = OFF         (defence against malicious views/triggers)\n"
            "  - PRAGMA secure_delete = ON           (deleted content is overwritten, not left in the file)\n"
            f"  - CREATE VIEW public_{p} exposing ONLY id and name (never email or api_token)\n"
        ),
        symptom="Reporting reads the raw table, including API tokens; deleted tokens stay recoverable in the file.",
        hints=[
            f"Each {ps} row carries an api_token ('tok-AAA', 'tok-BBB') and an email that reporting must never see. Separately, ask which "
            f"connection settings control orphan {c}, SQL hidden in views or triggers, and bytes left behind by deleted rows.",
            f"{c}.{fk} already declares REFERENCES {p}(id), but SQLite ignores it until PRAGMA foreign_keys = ON; "
            f"inserting a {cs} with {fk} = 99 must fail.",
            f"trusted_schema = OFF stops the schema of the {p} database from calling risky functions; secure_delete = ON overwrites a deleted {ps}'s api_token instead of leaving it in the file.",
            f"Reporting gets a view over {p} that names two columns, each {ps}'s id and name. SELECT * would publish api_token and email.",
            f"In solution.sql put the three PRAGMA lines first (foreign_keys = ON, trusted_schema = OFF, secure_delete = ON) and add "
            f"CREATE VIEW public_{p} AS SELECT id, name FROM {p};  Then confirm a {cs} with an unknown {fk} is refused.",
        ],
        summary=f"Harden the {p} database and expose a public_{p} view that hides api_token and email.",
        learn=[
            f"Enforce the {c} to {p} foreign key on the connection",
            "Use trusted_schema and secure_delete to reduce what a database file can do or leak",
            f"Publish only safe {p} columns through a view",
        ],
    )


# ── 7. automation-constraints ───────────────────────────────────────────────
def _automation_constraints(n: int) -> dict:
    d = _d(n)
    cs = d["cs"]
    c, fk, st = d["c"], d["fk"], d["st"]
    stub = (
        f"CREATE TABLE {c} (\n  id INTEGER PRIMARY KEY,\n  {fk} INTEGER,\n  qty INTEGER,\n  unit_cents INTEGER,\n"
        "  total_cents INTEGER,\n  status TEXT,\n  created_at TEXT\n);\n"
        "-- TODO: rebuild this table so the database itself guarantees the rules below.\n"
    )
    solution = (
        f"CREATE TABLE {c} (\n  id INTEGER PRIMARY KEY,\n  {fk} INTEGER NOT NULL,\n"
        "  qty INTEGER NOT NULL CHECK (qty > 0),\n  unit_cents INTEGER NOT NULL CHECK (unit_cents >= 0),\n"
        "  total_cents INTEGER GENERATED ALWAYS AS (qty * unit_cents) STORED,\n"
        f"  status TEXT NOT NULL DEFAULT '{st[0]}' CHECK (status IN ({', '.join(repr(s) for s in st)})),\n"
        "  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP\n);\n"
    )
    ins = f"INSERT INTO {c}({fk}, qty, unit_cents) VALUES (1, 3, 250)"
    visible = [
        _t("total is computed by the database",
           f"db.execute({ins!r})\nassert scalar('SELECT total_cents FROM {c}') == 750"),
        _t("qty must be positive",
           f"assert raises(\"INSERT INTO {c}({fk}, qty, unit_cents) VALUES (1, 0, 100)\")"),
    ]
    hidden = [
        _t("total follows an UPDATE",
           f"db.execute({ins!r})\ndb.execute('UPDATE {c} SET qty = 4')\n"
           f"assert scalar('SELECT total_cents FROM {c}') == 1000"),
        _t("negative price rejected",
           f"assert raises(\"INSERT INTO {c}({fk}, qty, unit_cents) VALUES (1, 1, -1)\")"),
        _t("status limited to the allowed values",
           f"assert raises(\"INSERT INTO {c}({fk}, qty, unit_cents, status) VALUES (1, 1, 1, 'bogus')\")\n"
           f"db.execute(\"INSERT INTO {c}({fk}, qty, unit_cents, status) VALUES (1, 1, 1, {st[2]!r})\")"),
        _t("status and created_at default",
           f"db.execute({ins!r})\nr = rows('SELECT status, created_at FROM {c}')[0]\n"
           f"assert r[0] == {st[0]!r} and r[1], r"),
        _t(f"{fk} is required",
           f"assert raises(\"INSERT INTO {c}(qty, unit_cents) VALUES (1, 1)\")"),
        _t("total can't be written by hand (it is a generated column)",
           "try:\n"
           f"    db.execute(\"INSERT INTO {c}({fk}, qty, unit_cents, total_cents) VALUES (1, 1, 1, 999)\")\n"
           "    ok = False\n"
           "except sqlite3.OperationalError:\n"
           "    ok = True\n"
           "assert ok"),
    ]
    return dict(
        stub=stub, solution=solution, visible=visible, hidden=hidden,
        title=f"Let the database enforce {c} rules",
        instructions=(
            f"The {c} table is loose: application bugs have stored zero quantities, negative prices and\n"
            "typo'd statuses, and totals drift out of sync. Rebuild the table so the DATABASE enforces:\n\n"
            f"  - {fk}, qty, unit_cents, status, created_at are all required\n"
            "  - qty > 0 and unit_cents >= 0\n"
            f"  - status is one of {', '.join(st)} (default '{st[0]}')\n"
            "  - created_at defaults to the current time\n"
            "  - total_cents is a GENERATED column = qty * unit_cents (never written by hand)\n"
        ),
        symptom="Invalid rows and out-of-date totals keep appearing from application code.",
        hints=[
            f"Zero quantities, negative prices, mistyped statuses and drifting totals: for a {cs}, each is a rule the {c} table itself can enforce. "
            f"Change its CREATE TABLE instead of adding checks around it.",
            f"{fk}, qty and unit_cents must be NOT NULL, with CHECK (qty > 0) and CHECK (unit_cents >= 0). A {cs} with qty 0 is one of the test inserts.",
            f"status needs NOT NULL, a default of '{st[0]}' and a CHECK ... IN list of exactly {', '.join(st)}; 'bogus' is rejected while "
            f"'{st[2]}' is accepted. created_at needs a default too.",
            f"total_cents of a {cs} must be a generated column: a DEFAULT or a trigger would not follow UPDATE qty = 4 (250 each gives 1000) "
            f"or stop someone writing 999 into it.",
            f"In solution.sql define {c}(id INTEGER PRIMARY KEY, {fk} ... NOT NULL, qty ... CHECK (qty > 0), unit_cents ... CHECK "
            f"(unit_cents >= 0), total_cents INTEGER GENERATED ALWAYS AS (qty * unit_cents) STORED, status ... DEFAULT '{st[0]}' CHECK "
            f"(status IN (...)), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP).",
        ],
        summary=f"Rebuild {c} so the database enforces quantities, prices, statuses and computes total_cents.",
        learn=[
            f"Stop invalid {c} with CHECK and NOT NULL constraints",
            f"Limit status to {', '.join(st)}",
            "Derive total_cents with a generated column so it cannot drift",
        ],
    )


# ── 8. observability-views ──────────────────────────────────────────────────
def _observability_views(n: int) -> dict:
    d = _d(n)
    cs = d["cs"]
    p, ps, c, fk, st = d["p"], d["ps"], d["c"], d["fk"], d["st"]
    live = _base_ddl(d) + _seed(d, 6, 40) + f"INSERT INTO {p}(name, email) VALUES ('idle', 'idle@example.test');\n"
    stub = live + "\n-- TODO: create the two reporting views described in the instructions.\n"
    solution = (
        live
        + f"CREATE VIEW v_{c}_by_status AS\n  SELECT status, COUNT(*) AS n, SUM(amount) AS total_amount,\n"
        f"         ROUND(AVG(amount), 2) AS avg_amount\n  FROM {c} GROUP BY status;\n"
        f"CREATE VIEW v_{p}_activity AS\n  SELECT {p}.name AS name, COUNT({c}.id) AS n_{c},\n"
        f"         COALESCE(SUM({c}.amount), 0) AS total_amount, MAX({c}.created_at) AS last_created_at\n"
        f"  FROM {p} LEFT JOIN {c} ON {c}.{fk} = {p}.id GROUP BY {p}.id, {p}.name;\n"
    )
    v1, v2 = f"v_{c}_by_status", f"v_{p}_activity"
    visible = [
        _t(f"{v1} has the right columns",
           f"assert [r[1] for r in rows('PRAGMA table_info({v1})')] == ['status', 'n', 'total_amount', 'avg_amount']"),
        _t(f"{v1} totals are correct",
           f"exp = rows('SELECT status, COUNT(*), SUM(amount), ROUND(AVG(amount),2) FROM {c} GROUP BY status ORDER BY status')\n"
           f"assert rows('SELECT * FROM {v1} ORDER BY status') == exp"),
    ]
    hidden = [
        _t(f"{v2} has the right columns",
           f"assert [r[1] for r in rows('PRAGMA table_info({v2})')] == ['name', 'n_{c}', 'total_amount', 'last_created_at']"),
        _t(f"{v2} includes {p} with no {c} (LEFT JOIN)",
           f"r = rows(\"SELECT n_{c}, total_amount, last_created_at FROM {v2} WHERE name='idle'\")\n"
           "assert r == [(0, 0, None)], r"),
        _t(f"{v2} counts match the base table",
           f"assert scalar('SELECT SUM(n_{c}) FROM {v2}') == scalar('SELECT COUNT(*) FROM {c}')"),
        _t("views are live (reflect new rows)",
           f"before = scalar('SELECT SUM(n) FROM {v1}')\n"
           f"db.execute(\"INSERT INTO {c}({fk}, amount, status, created_at) VALUES (1, 10, {st[0]!r}, '2030-01-01')\")\n"
           f"assert scalar('SELECT SUM(n) FROM {v1}') == before + 1"),
        _t("the idle one shows no activity but still appears",
           f"assert scalar('SELECT COUNT(*) FROM {v2}') == scalar('SELECT COUNT(*) FROM {p}')"),
    ]
    return dict(
        stub=stub, solution=solution, visible=visible, hidden=hidden,
        title=f"Reporting views for {c}",
        instructions=(
            f"Operations wants dashboards over {p}/{c}. Create two VIEWS (not tables):\n\n"
            f"  {v1}: status, n (rows), total_amount (SUM), avg_amount (AVG rounded to 2 decimals)\n"
            f"        — one row per status\n"
            f"  {v2}: name, n_{c} (count), total_amount (0 when none), last_created_at\n"
            f"        — one row per {ps}, INCLUDING {p} that have no {c} yet\n\n"
            "Column names and order matter; the grader checks them, the numbers, and that the views\n"
            "stay live when new rows are inserted.\n"
        ),
        symptom="Dashboards recompute ad-hoc queries by hand and disagree with each other.",
        hints=[
            f"Two saved queries over the same {c}: one row per status ('{st[0]}', '{st[1]}', '{st[2]}'), and one row per {ps}. "
            f"They must be views, so a newly inserted {cs} shows up immediately.",
            f"v_{c}_by_status is a GROUP BY status with columns status, n, total_amount, avg_amount, where each {cs} contributes its {_story(n)[1]} and the average is rounded to 2 decimals.",
            f"v_{p}_activity has to start from {p}: the {ps} called 'idle' has no {c} and still needs a row, which an inner join would drop.",
            f"For 'idle' the expected values are 0, 0 and NULL: COUNT({c}.id) rather than COUNT(*), COALESCE around the SUM, and "
            f"MAX(created_at) left as it is. Group by {p}.id and name.",
            f"In solution.sql: CREATE VIEW v_{c}_by_status AS SELECT status, COUNT(*) AS n, SUM(amount) AS total_amount, "
            f"ROUND(AVG(amount), 2) AS avg_amount FROM {c} GROUP BY status; then v_{p}_activity(name, n_{c}, total_amount, "
            f"last_created_at) FROM {p} LEFT JOIN {c} ON {c}.{fk} = {p}.id.",
        ],
        summary=f"Create live reporting views: {c} totals by status and activity per {ps}, including those with none.",
        learn=[
            f"Aggregate {c} by status in a view",
            f"Keep a {ps} with no {c} in the report with LEFT JOIN",
            "Get zeros instead of NULLs with COUNT(column) and COALESCE",
        ],
    )


# ── 9. backup-triggers ──────────────────────────────────────────────────────
def _backup_triggers(n: int) -> dict:
    d = _d(n)
    cs = d["cs"]
    p, c, fk, st = d["p"], d["c"], d["fk"], d["st"]
    live = (
        _base_ddl(d) + _seed(d, 3, 6)
        + f"CREATE TABLE {c}_audit (id INTEGER PRIMARY KEY, {d['cs']}_id INTEGER NOT NULL, "
          "old_status TEXT, new_status TEXT, changed_at TEXT NOT NULL);\n"
        f"CREATE TABLE {c}_archive (id INTEGER, {fk} INTEGER, amount INTEGER, status TEXT, created_at TEXT, "
        "deleted_at TEXT NOT NULL);\n"
    )
    stub = live + "\n-- TODO: create the audit trigger and the archive-on-delete trigger.\n"
    solution = (
        live
        + f"CREATE TRIGGER trg_{c}_status_audit AFTER UPDATE OF status ON {c}\nWHEN OLD.status IS NOT NEW.status\nBEGIN\n"
        f"  INSERT INTO {c}_audit({d['cs']}_id, old_status, new_status, changed_at)\n"
        "  VALUES (OLD.id, OLD.status, NEW.status, CURRENT_TIMESTAMP);\nEND;\n"
        f"CREATE TRIGGER trg_{c}_archive AFTER DELETE ON {c}\nBEGIN\n"
        f"  INSERT INTO {c}_archive(id, {fk}, amount, status, created_at, deleted_at)\n"
        f"  VALUES (OLD.id, OLD.{fk}, OLD.amount, OLD.status, OLD.created_at, CURRENT_TIMESTAMP);\nEND;\n"
    )
    a, ar = f"{c}_audit", f"{c}_archive"
    visible = [
        _t("a status change is audited",
           f"db.execute(\"UPDATE {c} SET status={st[2]!r} WHERE id=1\")\n"
           f"r = rows('SELECT {d['cs']}_id, old_status, new_status FROM {a}')\n"
           f"assert len(r) == 1 and r[0][0] == 1 and r[0][2] == {st[2]!r}, r"),
        _t("a deleted row is archived",
           f"db.execute('DELETE FROM {c} WHERE id=2')\n"
           f"assert scalar('SELECT COUNT(*) FROM {ar} WHERE id=2') == 1"),
    ]
    hidden = [
        _t("audit records the OLD status",
           f"old = scalar('SELECT status FROM {c} WHERE id=3')\n"
           f"db.execute(\"UPDATE {c} SET status='zzz' WHERE id=3\")\n"
           f"assert scalar('SELECT old_status FROM {a} WHERE {d['cs']}_id=3') == old"),
        _t("non-status updates are not audited",
           f"db.execute('UPDATE {c} SET amount = amount + 1')\n"
           f"assert scalar('SELECT COUNT(*) FROM {a}') == 0"),
        _t("setting the same status is not audited",
           f"s = scalar('SELECT status FROM {c} WHERE id=1')\n"
           f"db.execute('UPDATE {c} SET status=? WHERE id=1', (s,))\n"
           f"assert scalar('SELECT COUNT(*) FROM {a}') == 0"),
        _t("archive keeps the full row and a deletion time",
           f"row = rows('SELECT {fk}, amount, status, created_at FROM {c} WHERE id=4')[0]\n"
           f"db.execute('DELETE FROM {c} WHERE id=4')\n"
           f"got = rows('SELECT {fk}, amount, status, created_at, deleted_at FROM {ar} WHERE id=4')[0]\n"
           "assert got[:4] == row and got[4], got"),
        _t("bulk delete archives every row",
           f"n = scalar('SELECT COUNT(*) FROM {c}')\ndb.execute('DELETE FROM {c}')\n"
           f"assert scalar('SELECT COUNT(*) FROM {ar}') == n"),
    ]
    return dict(
        stub=stub, solution=solution, visible=visible, hidden=hidden,
        title=f"Audit and archive {c} with triggers",
        instructions=(
            f"Compliance needs history. Tables {a} and {ar} already exist (empty). Create triggers so the\n"
            "database records changes no matter which application made them:\n\n"
            f"  1. when a {d['cs']}'s status CHANGES, insert {a}(…_id, old_status, new_status, changed_at)\n"
            "     — not for other column updates, and not when the status is set to the same value\n"
            f"  2. when a {d['cs']} is DELETED, copy the whole row into {ar} with deleted_at = now\n\n"
            "OLD refers to the row before the change, NEW to the row after.\n"
        ),
        symptom=f"Nobody can say who changed a {d['cs']}'s status, and deleted {c} are gone for good.",
        hints=[
            f"Two events on {c} need a permanent record: a {cs} changing status (into {c}_audit) and a {cs} being deleted (into "
            f"{c}_archive). Both tables already exist; read their columns first.",
            f"Use one AFTER UPDATE OF status trigger on {c}. Changing amount, or writing '{st[0]}' over '{st[0]}', must leave {c}_audit "
            f"empty, so compare OLD and NEW in a WHEN clause.",
            f"The audit row is ({cs}_id, old_status, new_status, changed_at) taken from OLD.id, OLD.status, NEW.status; changed_at is "
            f"NOT NULL, so supply CURRENT_TIMESTAMP.",
            f"The second trigger is AFTER DELETE ON {c} and copies the whole OLD row of the {cs}, {fk} included, plus deleted_at. It fires once per row, so deleting "
            f"all {c} at once archives each of them.",
            f"In solution.sql: CREATE TRIGGER ... AFTER UPDATE OF status ON {c} WHEN OLD.status IS NOT NEW.status BEGIN INSERT INTO "
            f"{c}_audit(...) VALUES (...); END; and CREATE TRIGGER ... AFTER DELETE ON {c} BEGIN INSERT INTO {c}_archive(id, {fk}, "
            f"amount, status, created_at, deleted_at) VALUES (OLD.id, OLD.{fk}, ..., CURRENT_TIMESTAMP); END;",
        ],
        summary=f"Add triggers that audit {cs} status changes and archive deleted {c}.",
        learn=[
            f"Record real status changes of a {cs} using OLD and NEW",
            f"Skip no-op updates with a WHEN clause on {c}",
            f"Archive every deleted {cs} before it is gone",
        ],
    )


# ── 10. integration-integrity ───────────────────────────────────────────────
def _integration_integrity(n: int) -> dict:
    d = _d(n)
    cs = d["cs"]
    p, ps, c, fk = d["p"], d["ps"], d["c"], d["fk"]
    live = (
        f"CREATE TABLE {p} (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\n"
        f"CREATE TABLE {c} (id INTEGER PRIMARY KEY, {fk} INTEGER NOT NULL REFERENCES {p}(id), amount INTEGER NOT NULL);\n"
        f"INSERT INTO {p}(name) VALUES ('a'), ('b'), ('c'), ('d'), ('e');\n"
        f"INSERT INTO {c}({fk}, amount) VALUES (1,10),(1,20),(2,30),(3,40),(3,50),(4,60),(5,70),(5,80),(5,90),(2,15),(4,25),(1,35);\n"
        "-- A bulk import ran with foreign keys off and let orphans in:\n"
        f"INSERT INTO {c}({fk}, amount) VALUES (77, 1), (88, 2), (99, 3);\n"
    )
    stub = live + "\n-- TODO: find the orphans, repair the data, and make the database refuse new ones.\n"
    solution = (
        live
        + f"DELETE FROM {c} WHERE {fk} NOT IN (SELECT id FROM {p});\nPRAGMA foreign_keys = ON;\n"
    )
    visible = [
        _t("no foreign-key violations remain",
           "assert rows('PRAGMA foreign_key_check') == [], rows('PRAGMA foreign_key_check')"),
        _t("foreign keys are enforced from now on",
           "assert scalar('PRAGMA foreign_keys') == 1"),
    ]
    hidden = [
        _t("valid rows were preserved (only orphans removed)",
           f"assert scalar('SELECT COUNT(*) FROM {c}') == 12, scalar('SELECT COUNT(*) FROM {c}')"),
        _t("parents untouched",
           f"assert scalar('SELECT COUNT(*) FROM {p}') == 5"),
        _t("new orphans are refused",
           f"assert raises(\"INSERT INTO {c}({fk}, amount) VALUES (555, 1)\")"),
        _t(f"a {ps} that still has {c} cannot be deleted",
           f"assert raises('DELETE FROM {p} WHERE id = 1')"),
        _t("the orphan amounts are gone, the valid ones are not",
           f"assert scalar('SELECT COUNT(*) FROM {c} WHERE amount IN (1,2,3)') == 0\n"
           f"assert scalar('SELECT SUM(amount) FROM {c}') == 10+20+30+40+50+60+70+80+90+15+25+35"),
    ]
    return dict(
        stub=stub, solution=solution, visible=visible, hidden=hidden,
        title=f"Repair orphaned {c}",
        instructions=(
            f"A bulk import ran with foreign keys off and loaded {c} that point at {p} that do not\n"
            "exist. Repair the database:\n\n"
            f"  1. find the orphans (PRAGMA foreign_key_check lists them)\n"
            "  2. remove ONLY the orphans — the 12 valid rows must survive\n"
            "  3. turn foreign-key enforcement on so it cannot happen again\n\n"
            "The grader re-runs PRAGMA foreign_key_check, checks the surviving data, and tries to\n"
            "insert a new orphan and delete a parent that still has children.\n"
        ),
        symptom=f"Reports show {c} belonging to {p} that do not exist.",
        hints=[
            f"{c} holds 15 rows but only 12 belong to one of the five {p}. PRAGMA foreign_key_check names each offending row of "
            f"{c}, even while enforcement is off.",
            f"The orphans are the rows whose {fk} has no matching {p}.id (the import used 77, 88 and 99). Inventing {p} to adopt them "
            f"fails: the test expects exactly five.",
            f"Delete only those, using a NOT IN (SELECT id FROM {p}) condition on {fk}, so the twelve real {c} and their amounts survive.",
            f"Cleaning up does not stop the next import. Enforcement must be on afterwards: a new {cs} with {fk} = 555 is rejected, and so "
            f"is deleting {ps} 1 while it still has {c}.",
            f"Append to solution.sql: DELETE FROM {c} WHERE {fk} NOT IN (SELECT id FROM {p}); PRAGMA foreign_keys = ON;",
        ],
        summary=f"Remove the three orphaned {c} without losing valid rows and enforce the foreign key from now on.",
        learn=[
            f"Find orphan {c} with PRAGMA foreign_key_check",
            f"Repair only the rows whose {fk} is invalid",
            f"Enforce the {c} to {p} relationship for future writes",
        ],
    )


_BUILDERS = {
    "learn-schema": _learn_schema,
    "build-indexes": _build_indexes,
    "operate-transactions": _operate_transactions,
    "troubleshoot-wal": _troubleshoot_wal,
    "production-backup": _production_backup,
    "security-pragma": _security_pragma,
    "automation-constraints": _automation_constraints,
    "observability-views": _observability_views,
    "backup-triggers": _backup_triggers,
    "integration-integrity": _integration_integrity,
}


def _articles(text: str) -> str:
    """'a invoice' -> 'an invoice' for the domain nouns that start with a vowel."""
    return re.sub(r"\b([Aa]) (?=(?:agent|enrollment|invoice|order)\b)", r"\1n ", text)


def catalog(topic: str, n: int) -> dict | None:
    fn = _BUILDERS.get(topic)
    if not fn:
        return None
    spec = fn(n)
    spec["hints"] = [_articles(h) for h in spec["hints"]]
    spec["summary"] = _articles(spec["summary"])
    spec["learn"] = [_articles(x) for x in spec["learn"]]
    return spec

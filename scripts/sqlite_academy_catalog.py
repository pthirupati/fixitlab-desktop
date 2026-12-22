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
            "Start from the entities: which columns are required, unique, or references to another table?",
            "Constraints live in CREATE TABLE: NOT NULL, UNIQUE, CHECK(...), REFERENCES parent(id).",
            "Try inserting a bad row by hand — a good schema rejects it with an IntegrityError.",
            "Foreign keys are OFF by default in SQLite: run PRAGMA foreign_keys = ON; first.",
            "Defaults: DEFAULT 'value' for status and DEFAULT CURRENT_TIMESTAMP for created_at.",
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
            "Run EXPLAIN QUERY PLAN on the query — SCAN means every row is read.",
            "A composite index helps when the WHERE columns are equality tests: put those first.",
            "Rows come back already sorted if the ORDER BY column is next in the index.",
            "Equality columns first (fk, status), then the ORDER BY column (created_at).",
            "A UNIQUE index both speeds the email lookup and prevents duplicates.",
        ],
    )


# ── 3. operate-transactions ─────────────────────────────────────────────────
def _operate_transactions(n: int) -> dict:
    d = _d(n)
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
            "A transaction groups statements so they all apply, or none do.",
            "BEGIN starts one; COMMIT makes it permanent; ROLLBACK discards it.",
            "SAVEPOINT name marks a point inside a transaction you can undo to without abandoning it.",
            "ROLLBACK TO name undoes work since the savepoint; RELEASE name removes the marker.",
            "Order: BEGIN; insert; SAVEPOINT; insert; ROLLBACK TO; RELEASE; insert; COMMIT.",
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
            "PRAGMA name; (with no value) reads a setting; PRAGMA name = value; changes it.",
            "busy_timeout = 0 means 'fail immediately' when another writer holds the lock.",
            "synchronous = OFF skips fsync: fast, but a power loss can corrupt the file.",
            "With WAL, synchronous = NORMAL is the recommended balance.",
            "wal_autocheckpoint = 0 disables checkpoints; the -wal file then grows without bound.",
        ],
    )


# ── 5. production-backup ────────────────────────────────────────────────────
def _production_backup(n: int) -> dict:
    d = _d(n)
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
            "ATTACH DATABASE <file> AS <alias> gives the connection a second schema.",
            "Qualify tables with the alias: backup.mytable vs main.mytable.",
            "CREATE TABLE backup.t (...) first, so primary keys are preserved (CREATE TABLE AS drops them).",
            "INSERT INTO backup.t SELECT * FROM main.t copies the rows.",
            "Verify: PRAGMA backup.integrity_check returns 'ok'.",
        ],
    )


# ── 6. security-pragma ──────────────────────────────────────────────────────
def _security_pragma(n: int) -> dict:
    d = _d(n)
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
            "PRAGMA settings are per connection — set them at the top of your script.",
            "trusted_schema=OFF stops views/triggers from running unsafe SQL functions.",
            "secure_delete=ON zero-fills freed pages so removed secrets can't be carved out of the file.",
            "A view is a stored SELECT: list only the columns that are safe to share.",
            f"CREATE VIEW public_{p} AS SELECT id, name FROM {p};",
        ],
    )


# ── 7. automation-constraints ───────────────────────────────────────────────
def _automation_constraints(n: int) -> dict:
    d = _d(n)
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
            "Constraints on the table beat validation in every client.",
            "CHECK (expr) rejects rows where expr is false.",
            "CHECK (status IN ('a','b','c')) is an enum.",
            "GENERATED ALWAYS AS (expr) STORED computes a column from others, automatically.",
            "DEFAULT CURRENT_TIMESTAMP fills created_at.",
        ],
    )


# ── 8. observability-views ──────────────────────────────────────────────────
def _observability_views(n: int) -> dict:
    d = _d(n)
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
            "A VIEW is a saved SELECT: CREATE VIEW name AS SELECT ...",
            "GROUP BY status gives one row per status; aggregate the rest.",
            f"To keep {p} with no {c}, use LEFT JOIN from {p} to {c}.",
            "COUNT(child.id) ignores NULLs from the join, so unmatched parents get 0.",
            "COALESCE(SUM(x), 0) turns NULL into 0.",
        ],
    )


# ── 9. backup-triggers ──────────────────────────────────────────────────────
def _backup_triggers(n: int) -> dict:
    d = _d(n)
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
            "A trigger runs SQL automatically when a row is inserted, updated or deleted.",
            "AFTER UPDATE OF status fires only when the status column is in the UPDATE.",
            "OLD.col / NEW.col give the row before / after. WHEN OLD.status IS NOT NEW.status skips no-ops.",
            "AFTER DELETE ... INSERT INTO archive VALUES (OLD.id, OLD.x, ...).",
            "Use CURRENT_TIMESTAMP for the time columns.",
        ],
    )


# ── 10. integration-integrity ───────────────────────────────────────────────
def _integration_integrity(n: int) -> dict:
    d = _d(n)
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
            "PRAGMA foreign_key_check returns one row per violating row.",
            f"Orphans are {c} whose {fk} has no matching {p}.id.",
            f"DELETE FROM {c} WHERE {fk} NOT IN (SELECT id FROM {p}) removes just those.",
            "Foreign keys are enforced only when PRAGMA foreign_keys = ON for the connection.",
            "Re-run PRAGMA foreign_key_check — it must come back empty.",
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


def catalog(topic: str, n: int) -> dict | None:
    fn = _BUILDERS.get(topic)
    return fn(n) if fn else None

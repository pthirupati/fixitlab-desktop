"""Database Administration labs: engine-neutral SQL skills, executed on a real SQLite engine (a documented stand-in; no server is simulated)."""
from database_lab_common import calc, seq, test

TECH = "database"
ENGINE = (
    "A real SQLite engine (Python's sqlite3) running standard SQL. It is a stand-in for 'a relational database': nothing here is MySQL, "
    "PostgreSQL or any other server, and server administration (replication, grants, backups of a live server) is out of scope."
)
LABS = []


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE)
    kw.setdefault("shortcuts", [])
    LABS.append(kw)


# ---------------------------------------------------------------------------------------------------------------------
# 1. sargable predicate
# ---------------------------------------------------------------------------------------------------------------------
_F1 = f"""
CREATE TABLE logins (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, at TEXT NOT NULL);
INSERT INTO logins {seq(50000)}
SELECT n, 1 + (n * 31) % 700,
       CASE WHEN n % 3 = 0 THEN datetime('2026-02-01', '+' || (n % 40) || ' days', '+' || (n % 1440) || ' minutes')
            WHEN n % 3 = 1 THEN strftime('%Y-%m-%dT%H:%M:%S', datetime('2026-02-01', '+' || (n % 40) || ' days', '+' || (n % 1440) || ' minutes'))
            ELSE strftime('%Y-%m-%d %H:%M:%f', datetime('2026-02-01', '+' || (n % 40) || ' days', '+' || (n % 1440) || ' minutes')) END
FROM seq;
CREATE INDEX idx_logins_at ON logins(at);
"""
_R1 = """DROP VIEW IF EXISTS logins_on_feb_14;
CREATE VIEW logins_on_feb_14 AS
SELECT id, user_id, at FROM logins
WHERE at >= '2026-02-14' AND at < '2026-02-15';
"""
add(
    slug="dbx-sargable-day-filter",
    title="Wrapping the column in a function makes the index useless",
    difficulty="medium", minutes=20, xp=140,
    summary="Rewrite a day filter that applies a function to the indexed column into a range the index can use, with identical results.",
    symptom="'Logins on February 14th' scans 50,000 rows although there is an index on the timestamp.",
    instructions=(
        "solution.sql defines the view logins_on_feb_14 with  WHERE substr(at, 1, 10) = '2026-02-14'.  The column is indexed (idx_logins_at) but the "
        "database cannot use the index through a function.\n\n"
        "Rewrite the view so  SELECT * FROM logins_on_feb_14  SEARCHes the index (no table SCAN) and returns exactly the same rows. Timestamps are stored as text "
        "in three formats ('2026-02-14 10:00:00', '2026-02-14T10:00:00' and '2026-02-14 10:00:00.123'), so think about the first and last possible values of the day. "
        "Do not change the table or the data."
    ),
    files=[
        {"path": "schema.sql", "content": _F1.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "CREATE VIEW logins_on_feb_14 AS\n"
            "SELECT id, user_id, at FROM logins WHERE substr(at, 1, 10) = '2026-02-14';\n"), "readonly": False},
    ],
    visible=[
        ("the day filter searches the index", test("p = plan('SELECT * FROM logins_on_feb_14')\nassert 'SEARCH' in p and 'SCAN' not in p, p")),
        ("it still returns the rows of the day", test(
            "want = scalar(\"SELECT COUNT(*) FROM logins NOT INDEXED WHERE substr(at, 1, 10) = '2026-02-14'\")\n"
            "assert want > 100 and scalar('SELECT COUNT(*) FROM logins_on_feb_14') == want, (want, scalar('SELECT COUNT(*) FROM logins_on_feb_14'))")),
    ],
    hidden=[
        ("exactly the same ids as the function version", test(
            "got = rows('SELECT id FROM logins_on_feb_14 ORDER BY id')\n"
            "want = rows(\"SELECT id FROM logins NOT INDEXED WHERE substr(at, 1, 10) = '2026-02-14' ORDER BY id\")\n"
            "assert got == want, (len(got), len(want))")),
        ("midnight is in, the next midnight is out", test(
            "db.execute(\"INSERT INTO logins(user_id, at) VALUES (1, '2026-02-14 00:00:00'), (1, '2026-02-15 00:00:00'), (1, '2026-02-13 23:59:59.999'), (1, '2026-02-15'), (1, '2026-02-14')\")\n"
            "ats = [r[0] for r in rows('SELECT at FROM logins_on_feb_14')]\n"
            "assert '2026-02-14 00:00:00' in ats and '2026-02-14' in ats, ats[:3]\n"
            "assert '2026-02-15 00:00:00' not in ats and '2026-02-15' not in ats and '2026-02-13 23:59:59.999' not in ats")),
        ("the last moment of the day is in", test(
            "db.execute(\"INSERT INTO logins(user_id, at) VALUES (1, '2026-02-14 23:59:59.999'), (1, '2026-02-14T23:59:59')\")\n"
            "ats = [r[0] for r in rows('SELECT at FROM logins_on_feb_14')]\n"
            "assert '2026-02-14 23:59:59.999' in ats and '2026-02-14T23:59:59' in ats")),
        ("it does not use a function on the column", test(
            "sql = scalar(\"SELECT sql FROM sqlite_master WHERE name = 'logins_on_feb_14'\").lower()\n"
            "assert 'substr(' not in sql and 'date(' not in sql and 'strftime(' not in sql, sql")),
        ("the table and index are untouched", test(
            "assert scalar('SELECT COUNT(*) FROM logins') == 50000 and 'idx_logins_at' in indexes('logins')")),
        ("the view exposes the same columns", test("assert columns('logins_on_feb_14') == ['id', 'user_id', 'at']")),
    ],
    hints=[
        "Run EXPLAIN QUERY PLAN SELECT * FROM logins_on_feb_14. idx_logins_at is on the column at, but what does the view's WHERE clause actually compare?",
        "An index is ordered by the raw stored value. substr(at, 1, 10) is a different value, so every row has to be read and converted. Express 'on the 14th' as a condition on at itself.",
        'A day is a range of strings: everything from the first possible text of the 14th up to, but excluding, the first text of the 15th. A half-open range avoids guessing the last moment.',
        "Text compares character by character, so the bare date '2026-02-14' sorts before every timestamp of that day, whether the separator is a space or 'T' and with or without .123 milliseconds. BETWEEN with '23:59:59' would miss some.",
        "In solution.sql redefine logins_on_feb_14 as SELECT id, user_id, at FROM logins WHERE at >= '2026-02-14' AND at < '2026-02-15'.",
    ],
    solution=_R1,
    shortcuts=[
        ("date() on the column", "CREATE VIEW logins_on_feb_14 AS SELECT id, user_id, at FROM logins WHERE date(at) = '2026-02-14';\n"),
        ("closed range (includes the next midnight)", "CREATE VIEW logins_on_feb_14 AS SELECT id, user_id, at FROM logins WHERE at >= '2026-02-14' AND at <= '2026-02-15';\n"),
    ],
    tags=["index", "sargable", "ranges", "query-plan"],
    learn=["Recognise a non-sargable predicate",
           "Rewrite it as a half-open range on the raw column",
           "Verify identical results at the day boundaries"],
    limits=["Text timestamps compare lexicographically; engines with real DATETIME types behave the same for this rewrite."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 2. gaps and islands
# ---------------------------------------------------------------------------------------------------------------------
_F2 = """
CREATE TABLE invoices (number INTEGER PRIMARY KEY, issued_on TEXT NOT NULL);
INSERT INTO invoices(number, issued_on) VALUES
 (1000,'2026-01-02'),(1001,'2026-01-02'),(1002,'2026-01-03'),(1005,'2026-01-05'),(1006,'2026-01-05'),(1010,'2026-01-09'),(1011,'2026-01-09'),(1013,'2026-01-10');
CREATE TABLE activity (user_id INTEGER NOT NULL, day TEXT NOT NULL, PRIMARY KEY (user_id, day));
INSERT INTO activity VALUES
 (1,'2026-03-01'),(1,'2026-03-02'),(1,'2026-03-03'),(1,'2026-03-05'),(1,'2026-03-06'),
 (2,'2026-03-02'),(2,'2026-03-04'),(2,'2026-03-05'),(2,'2026-03-06'),(2,'2026-03-07'),
 (3,'2026-02-28'),(3,'2026-03-01'),(3,'2026-03-02');
"""
_R2 = """CREATE VIEW invoice_gaps AS
SELECT number + 1 AS first_missing, next_number - 1 AS last_missing, next_number - number - 1 AS missing_count
FROM (SELECT number, LEAD(number) OVER (ORDER BY number) AS next_number FROM invoices)
WHERE next_number - number > 1;

CREATE VIEW activity_streaks AS
SELECT user_id, MIN(day) AS start_day, MAX(day) AS end_day, COUNT(*) AS days
FROM (SELECT user_id, day,
             julianday(day) - ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY day) AS grp
      FROM activity)
GROUP BY user_id, grp;
"""
add(
    slug="dbx-gaps-and-islands",
    title="Which invoice numbers are missing, and how long were the daily streaks?",
    difficulty="medium", minutes=25, xp=170,
    summary="Find ranges of missing invoice numbers and runs of consecutive active days with window functions.",
    symptom=(
        "The auditor needs every range of skipped invoice numbers. Marketing wants each user's streaks of consecutive active days. Both "
        "teams currently export to a spreadsheet and look by eye."
    ),
    instructions=(
        "Create two views in solution.sql:\n\n"
        "  invoice_gaps(first_missing, last_missing, missing_count)\n"
        "      one row per RANGE of consecutive missing numbers between the lowest and highest invoice number (a single missing number has first = last).\n"
        "  activity_streaks(user_id, start_day, end_day, days)\n"
        "      one row per run of consecutive calendar days on which the user was active; a day with no activity breaks the run.\n\n"
        "Use window functions or joins, not a loop. The checks insert more invoices and activity afterwards."
    ),
    files=[
        {"path": "schema.sql", "content": _F2.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: lists the invoices that exist, one per row, and the days of activity as one-day streaks.\n"
            "CREATE VIEW invoice_gaps AS SELECT number AS first_missing, number AS last_missing, 1 AS missing_count FROM invoices;\n"
            "CREATE VIEW activity_streaks AS SELECT user_id, day AS start_day, day AS end_day, 1 AS days FROM activity;\n"), "readonly": False},
    ],
    visible=[
        ("missing invoice ranges", test(
            "r = rows('SELECT first_missing, last_missing, missing_count FROM invoice_gaps ORDER BY first_missing')\n"
            "assert r == [(1003, 1004, 2), (1007, 1009, 3), (1012, 1012, 1)], r")),
        ("daily streaks of user 1", test(
            "r = rows('SELECT start_day, end_day, days FROM activity_streaks WHERE user_id = 1 ORDER BY start_day')\n"
            "assert r == [('2026-03-01', '2026-03-03', 3), ('2026-03-05', '2026-03-06', 2)], r")),
    ],
    hidden=[
        ("a streak that crosses a month boundary", test(
            "r = rows('SELECT start_day, end_day, days FROM activity_streaks WHERE user_id = 3 ORDER BY start_day')\n"
            "assert r == [('2026-02-28', '2026-03-02', 3)], r")),
        ("a user with isolated days and a long run", test(
            "r = rows('SELECT start_day, end_day, days FROM activity_streaks WHERE user_id = 2 ORDER BY start_day')\n"
            "assert r == [('2026-03-02', '2026-03-02', 1), ('2026-03-04', '2026-03-07', 4)], r")),
        ("a new invoice closes a gap", test(
            "db.execute(\"INSERT INTO invoices VALUES (1003, '2026-01-04'), (1004, '2026-01-04')\")\n"
            "r = rows('SELECT first_missing, last_missing, missing_count FROM invoice_gaps ORDER BY first_missing')\n"
            "assert r == [(1007, 1009, 3), (1012, 1012, 1)], r")),
        ("no gaps means no rows", test(
            "db.execute('DELETE FROM invoices')\n"
            "db.execute(\"INSERT INTO invoices VALUES (1, 'x'), (2, 'x'), (3, 'x')\")\n"
            "assert rows('SELECT * FROM invoice_gaps') == []")),
        ("a gap of exactly one number", test(
            "db.execute('DELETE FROM invoices')\n"
            "db.execute(\"INSERT INTO invoices VALUES (10, 'x'), (12, 'x')\")\n"
            "assert rows('SELECT first_missing, last_missing, missing_count FROM invoice_gaps') == [(11, 11, 1)]")),
        ("adding a day merges two streaks", test(
            "db.execute(\"INSERT INTO activity VALUES (1, '2026-03-04')\")\n"
            "r = rows('SELECT start_day, end_day, days FROM activity_streaks WHERE user_id = 1')\n"
            "assert r == [('2026-03-01', '2026-03-06', 6)], r")),
        ("streak days add up to the activity rows", test(
            "assert scalar('SELECT SUM(days) FROM activity_streaks') == scalar('SELECT COUNT(*) FROM activity')")),
    ],
    hints=[
        'Both views are about neighbouring rows. For invoices: how do you know from number 1002 that 1003 and 1004 are missing? For activity: what makes 2026-03-05 start a new streak for user 1?',
        'invoice_gaps: give each invoice its successor with LEAD(number) OVER (ORDER BY number); only rows where the successor is more than 1 away describe a gap.',
        'For such a row the range is number + 1 to next_number - 1, containing next_number - number - 1 numbers. The last invoice has a NULL successor and drops out of the comparison by itself.',
        'activity_streaks: within one user_id, julianday(day) minus ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY day) stays constant across consecutive dates and changes after a missed day, also across the Feb/Mar boundary.',
        'In solution.sql: CREATE VIEW activity_streaks AS SELECT user_id, MIN(day), MAX(day), COUNT(*) FROM (subquery computing that difference AS grp) GROUP BY user_id, grp, with the column names start_day, end_day, days; write invoice_gaps as a filtered SELECT over the LEAD() subquery.',
    ],
    solution=_R2,
    shortcuts=[
        ("only the first gap, hard-coded", "CREATE VIEW invoice_gaps AS SELECT 1003 AS first_missing, 1004 AS last_missing, 2 AS missing_count UNION ALL SELECT 1007, 1009, 3 UNION ALL SELECT 1012, 1012, 1;\nCREATE VIEW activity_streaks AS SELECT user_id, day AS start_day, day AS end_day, 1 AS days FROM activity;\n"),
    ],
    tags=["window-functions", "gaps-and-islands", "lead", "reporting"],
    learn=["Detect gaps with LEAD",
           "Group consecutive runs with the row-number difference trick",
           "Check boundaries: month ends, single-value gaps, empty results"],
    limits=["Window functions need SQLite 3.25+, MySQL 8+, PostgreSQL; julianday() is SQLite-specific, other engines use date arithmetic."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 3. atomic transfer through an INSTEAD OF trigger
# ---------------------------------------------------------------------------------------------------------------------
_F3 = """
CREATE TABLE accounts (id INTEGER PRIMARY KEY, owner TEXT NOT NULL, balance_cents INTEGER NOT NULL CHECK (balance_cents >= 0));
CREATE TABLE ledger (id INTEGER PRIMARY KEY, transfer_id INTEGER NOT NULL, account_id INTEGER NOT NULL REFERENCES accounts(id), delta_cents INTEGER NOT NULL);
INSERT INTO accounts VALUES (1, 'ana', 10000), (2, 'ben', 500), (3, 'cat', 0);
"""
_R3 = """CREATE VIEW transfers AS SELECT 0 AS from_id, 0 AS to_id, 0 AS amount_cents WHERE 0;

CREATE TRIGGER transfers_insert INSTEAD OF INSERT ON transfers
BEGIN
  SELECT RAISE(ABORT, 'amount must be positive') WHERE NEW.amount_cents IS NULL OR NEW.amount_cents <= 0;
  SELECT RAISE(ABORT, 'cannot transfer to the same account') WHERE NEW.from_id = NEW.to_id;
  SELECT RAISE(ABORT, 'unknown account') WHERE (SELECT COUNT(*) FROM accounts WHERE id IN (NEW.from_id, NEW.to_id)) <> 2;
  INSERT INTO ledger(transfer_id, account_id, delta_cents)
    VALUES ((SELECT COALESCE(MAX(transfer_id), 0) + 1 FROM ledger), NEW.from_id, -NEW.amount_cents);
  INSERT INTO ledger(transfer_id, account_id, delta_cents)
    VALUES ((SELECT MAX(transfer_id) FROM ledger), NEW.to_id, NEW.amount_cents);
  UPDATE accounts SET balance_cents = balance_cents - NEW.amount_cents WHERE id = NEW.from_id;
  UPDATE accounts SET balance_cents = balance_cents + NEW.amount_cents WHERE id = NEW.to_id;
END;
"""
add(
    slug="dbx-atomic-transfer-trigger",
    title="Money left one account and never arrived in the other",
    difficulty="hard", minutes=35, xp=230,
    summary="Make a funds transfer a single all-or-nothing statement that writes both ledger legs and both balances, or nothing at all.",
    symptom=(
        "The transfer service runs four statements. A crash between them left 40.00 debited from Ana with no matching credit, and a "
        "transfer larger than the balance wrote the ledger leg before the balance check failed."
    ),
    instructions=(
        "Tables: accounts(id, owner, balance_cents CHECK >= 0) and ledger(id, transfer_id, account_id, delta_cents). The application should do ONE statement:\n\n"
        "    INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (1, 2, 2500);\n\n"
        "Create in solution.sql the view transfers(from_id, to_id, amount_cents) and an INSTEAD OF INSERT trigger on it so that one INSERT:\n"
        "  - writes two ledger rows with the SAME new transfer_id (-amount for from_id, +amount for to_id) and updates both balances;\n"
        "  - is rejected (and changes nothing at all, not even a half-written ledger) when the amount is not positive, the accounts are the same, "
        "an account does not exist, or the source balance would go below zero.\n\n"
        "Any statement that fails must leave accounts and ledger exactly as they were."
    ),
    files=[
        {"path": "schema.sql", "content": _F3.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- accounts and ledger exist (see schema.sql). Create the transfers view and its INSTEAD OF trigger.\n", "readonly": False},
    ],
    visible=[
        ("a transfer writes both legs and both balances", test(
            "db.execute('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (1, 2, 2500)')\n"
            "assert rows('SELECT id, balance_cents FROM accounts ORDER BY id') == [(1, 7500), (2, 3000), (3, 0)]\n"
            "r = rows('SELECT transfer_id, account_id, delta_cents FROM ledger ORDER BY id')\n"
            "assert len(r) == 2 and r[0][0] == r[1][0] and sorted(x[2] for x in r) == [-2500, 2500], r")),
        ("an overdraft is rejected and leaves nothing behind", test(
            "assert raises('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (2, 1, 501)')\n"
            "assert scalar('SELECT COUNT(*) FROM ledger') == 0\n"
            "assert rows('SELECT balance_cents FROM accounts ORDER BY id') == [(10000,), (500,), (0,)]")),
    ],
    hidden=[
        ("each transfer gets its own id", test(
            "db.execute('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (1, 2, 100)')\n"
            "db.execute('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (2, 3, 50)')\n"
            "assert scalar('SELECT COUNT(DISTINCT transfer_id) FROM ledger') == 2 and scalar('SELECT COUNT(*) FROM ledger') == 4")),
        ("zero and negative amounts are rejected", test(
            "assert raises('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (1, 2, 0)')\n"
            "assert raises('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (1, 2, -5)')\n"
            "assert scalar('SELECT COUNT(*) FROM ledger') == 0")),
        ("a transfer to the same account is rejected", test(
            "assert raises('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (1, 1, 10)')\nassert scalar('SELECT COUNT(*) FROM ledger') == 0")),
        ("an unknown account is rejected", test(
            "assert raises('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (1, 99, 10)')\n"
            "assert raises('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (98, 1, 10)')\n"
            "assert scalar('SELECT COUNT(*) FROM ledger') == 0 and scalar('SELECT SUM(balance_cents) FROM accounts') == 10500")),
        ("spending the exact balance is allowed", test(
            "db.execute('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (2, 3, 500)')\n"
            "assert rows('SELECT balance_cents FROM accounts ORDER BY id') == [(10000,), (0,), (500,)]")),
        ("money is conserved and the ledger nets to zero", test(
            "for a, b, c in ((1, 2, 3000), (2, 3, 1000), (3, 1, 200), (1, 3, 99)):\n"
            "    db.execute('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (?, ?, ?)', (a, b, c))\n"
            "assert scalar('SELECT SUM(balance_cents) FROM accounts') == 10500\n"
            "assert scalar('SELECT SUM(delta_cents) FROM ledger') == 0\n"
            "assert rows('SELECT transfer_id FROM ledger GROUP BY transfer_id HAVING COUNT(*) <> 2 OR SUM(delta_cents) <> 0') == []")),
        ("balances equal the opening balance plus the ledger", test(
            "db.execute('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (1, 3, 1234)')\n"
            "db.execute('INSERT INTO transfers(from_id, to_id, amount_cents) VALUES (1, 2, 66)')\n"
            "opening = {1: 10000, 2: 500, 3: 0}\n"
            "for acc, bal in rows('SELECT id, balance_cents FROM accounts'):\n"
            "    assert bal == opening[acc] + scalar('SELECT COALESCE(SUM(delta_cents), 0) FROM ledger WHERE account_id = ?', (acc,)), acc")),
    ],
    hints=[
        'The service debits accounts.balance_cents, credits it and writes two ledger rows as four separate statements, so a crash or a failed check can fall between any two. What would the database guarantee if the whole transfer were one statement?',
        'A single statement is atomic, including everything its triggers do. So the application needs one INSERT, and the database has to fan it out into both ledger legs and both balance updates.',
        'There is no transfers table to fill: make transfers a view with columns from_id, to_id, amount_cents (it can be empty) and put an INSTEAD OF INSERT trigger on it.',
        "In the trigger, refuse bad input first with SELECT RAISE(ABORT, '...') WHERE ...: amount_cents <= 0 or NULL, from_id = to_id, fewer than 2 matching rows in accounts. Both legs need the same new transfer_id: COALESCE(MAX(transfer_id), 0) + 1 for the first, MAX(transfer_id) for the second. Overdrafts need no test of yours: CHECK (balance_cents >= 0) aborts the whole statement.",
        'In solution.sql: CREATE VIEW transfers AS SELECT 0 AS from_id, 0 AS to_id, 0 AS amount_cents WHERE 0; then CREATE TRIGGER ... INSTEAD OF INSERT ON transfers BEGIN <three RAISE guards>; INSERT INTO ledger(transfer_id, account_id, delta_cents) VALUES (next_id, NEW.from_id, -NEW.amount_cents); INSERT ... (same id, NEW.to_id, NEW.amount_cents); UPDATE accounts SET balance_cents = balance_cents - NEW.amount_cents WHERE id = NEW.from_id; UPDATE ... + NEW.amount_cents WHERE id = NEW.to_id; END;',
    ],
    solution=_R3,
    shortcuts=[
        ("balances only, no ledger", "CREATE VIEW transfers AS SELECT 0 AS from_id, 0 AS to_id, 0 AS amount_cents WHERE 0;\nCREATE TRIGGER t INSTEAD OF INSERT ON transfers BEGIN UPDATE accounts SET balance_cents = balance_cents - NEW.amount_cents WHERE id = NEW.from_id; UPDATE accounts SET balance_cents = balance_cents + NEW.amount_cents WHERE id = NEW.to_id; END;\n"),
        ("credit first, no validation", _R3.replace("  SELECT RAISE(ABORT, 'amount must be positive') WHERE NEW.amount_cents IS NULL OR NEW.amount_cents <= 0;\n", "").replace("  SELECT RAISE(ABORT, 'cannot transfer to the same account') WHERE NEW.from_id = NEW.to_id;\n", "")),
    ],
    tags=["transactions", "atomicity", "triggers", "ledger"],
    learn=["Make a multi-step business operation one atomic statement",
           "Use INSTEAD OF triggers on a view as an API",
           "Prove conservation of money with ledger invariants"],
    limits=["SQLite's INSTEAD OF triggers and RAISE(ABORT) are SQLite syntax; other engines would use a stored procedure inside a transaction."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 4. soft delete + unique email
# ---------------------------------------------------------------------------------------------------------------------
_F4 = f"""
CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, deleted_at TEXT);
INSERT INTO users {seq(200)}
SELECT n, 'person' || n || '@mail.test', 'Person ' || n, CASE WHEN n % 7 = 0 THEN datetime('2026-05-01', '+' || n || ' minutes') END FROM seq;
"""
_R4 = """CREATE TABLE users_new (id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT NOT NULL, deleted_at TEXT);
INSERT INTO users_new SELECT id, email, name, deleted_at FROM users;
DROP TABLE users;
ALTER TABLE users_new RENAME TO users;
CREATE UNIQUE INDEX users_active_email ON users(email) WHERE deleted_at IS NULL;
"""
add(
    slug="dbx-soft-delete-unique-email",
    title="A deleted customer can never sign up again",
    difficulty="medium", minutes=25, xp=170,
    summary="Keep soft-deleted rows but let their email be reused, while still refusing two ACTIVE users with the same email.",
    symptom=(
        "Support deletes accounts by setting deleted_at. When the same person returns, signup fails with a duplicate-email error, because "
        "the deleted row still holds the UNIQUE slot."
    ),
    instructions=(
        "users has email UNIQUE and a soft-delete marker deleted_at (NULL = active). Change the schema in solution.sql so that:\n"
        "  - an email may be reused once its previous owner is soft-deleted;\n"
        "  - two ACTIVE users still cannot share an email, including when someone is undeleted (deleted_at set back to NULL);\n"
        "  - the old rows are kept exactly as they are (ids, emails, names, deleted_at): no data may be lost or changed.\n\n"
        "SQLite cannot drop an inline UNIQUE constraint from a column, so the table has to be rebuilt; a partial UNIQUE index is the idiomatic replacement."
    ),
    files=[
        {"path": "schema.sql", "content": _F4.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- users exists (see schema.sql).\n", "readonly": False},
    ],
    visible=[
        ("a deleted user's email can be reused", test(
            "db.execute(\"INSERT INTO users(email, name) VALUES ('person7@mail.test', 'Returning')\")\n"
            "assert scalar(\"SELECT COUNT(*) FROM users WHERE email = 'person7@mail.test'\") == 2")),
        ("two active users still cannot share an email", test(
            "assert raises(\"INSERT INTO users(email, name) VALUES ('person8@mail.test', 'Clash')\")")),
    ],
    hidden=[
        ("undeleting into a clash is refused", test(
            "db.execute(\"INSERT INTO users(email, name) VALUES ('person7@mail.test', 'Returning')\")\n"
            "assert raises(\"UPDATE users SET deleted_at = NULL WHERE id = 7\")")),
        ("an email cannot be reused twice among active users", test(
            "db.execute(\"INSERT INTO users(email, name) VALUES ('person14@mail.test', 'Again')\")\n"
            "assert raises(\"INSERT INTO users(email, name) VALUES ('person14@mail.test', 'Third')\")")),
        ("deleting the new owner frees the email again", test(
            "db.execute(\"INSERT INTO users(email, name) VALUES ('person21@mail.test', 'A')\")\n"
            "db.execute(\"UPDATE users SET deleted_at = '2026-06-01' WHERE name = 'A'\")\n"
            "db.execute(\"INSERT INTO users(email, name) VALUES ('person21@mail.test', 'B')\")")),
        ("no user was lost or altered", test(
            "o = orig()\n"
            "want = o.execute('SELECT id, email, name, deleted_at FROM users ORDER BY id').fetchall()\n"
            "got = rows('SELECT id, email, name, deleted_at FROM users ORDER BY id')\n"
            "assert got == want, len(got)", fixture=_F4)),
        ("the uniqueness is a partial unique index", test(
            "ix = [r for r in rows('PRAGMA index_list(users)') if r[2] == 1 and r[4] == 1]\nassert ix, rows('PRAGMA index_list(users)')")),
        ("ids stay stable and new rows get new ids", test(
            "db.execute(\"INSERT INTO users(email, name) VALUES ('fresh@mail.test', 'Fresh')\")\nassert scalar('SELECT MAX(id) FROM users') == 201")),
        ("emails are still required", test("assert raises(\"INSERT INTO users(email, name) VALUES (NULL, 'x')\")")),
    ],
    hints=[
        'Look at the users definition: email TEXT NOT NULL UNIQUE. Does that constraint know anything about deleted_at?',
        "The rule you want is 'unique among rows where deleted_at IS NULL'. A partial unique index says exactly that, and it is also re-checked when a row is undeleted.",
        'SQLite cannot drop the inline UNIQUE from a column, so rebuild: create users_new without it, copy id, email, name, deleted_at, drop users, rename.',
        'Carry the ids over explicitly and keep NOT NULL on email and name. Create the index after the rename; an index made on the old table disappears with it.',
        'In solution.sql: CREATE TABLE users_new (id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT NOT NULL, deleted_at TEXT); INSERT INTO users_new SELECT id, email, name, deleted_at FROM users; DROP TABLE users; ALTER TABLE users_new RENAME TO users; CREATE UNIQUE INDEX users_active_email ON users(email) WHERE deleted_at IS NULL;',
    ],
    solution=_R4,
    shortcuts=[
        ("drop uniqueness completely", "CREATE TABLE users_new (id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT NOT NULL, deleted_at TEXT);\nINSERT INTO users_new SELECT id, email, name, deleted_at FROM users;\nDROP TABLE users;\nALTER TABLE users_new RENAME TO users;\n"),
        ("hard delete the old rows", "DELETE FROM users WHERE deleted_at IS NOT NULL;\n"),
    ],
    tags=["constraints", "partial-index", "soft-delete", "migration"],
    learn=["Scope a uniqueness rule to active rows with a partial unique index",
           "Rebuild a table to remove an inline constraint",
           "Verify that migrations keep all data"],
    limits=["Partial indexes exist in SQLite and PostgreSQL; MySQL needs a generated column or a nullable unique helper column for the same effect."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 5. split a full-name column
# ---------------------------------------------------------------------------------------------------------------------
_F5 = """
CREATE TABLE contacts (id INTEGER PRIMARY KEY, full_name TEXT);
INSERT INTO contacts VALUES
 (1,'Ada Lovelace'),(2,'Grace Brewster Hopper'),(3,'Cher'),(4,'  Alan Turing  '),(5,'van der Berg, Anna'),(6,NULL),(7,''),
 (8,'Margaret Hamilton'),(9,'Okafor, Chinedu Emeka'),(10,'Jean-Luc Picard'),(11,'   '),(12,'Linus Benedict Torvalds');
"""
_PYREF5 = (
    "def expected(name):\n"
    "    if name is None: return ('', '')\n"
    "    s = name.strip()\n"
    "    if not s: return ('', '')\n"
    "    if ',' in s:\n"
    "        last, first = s.split(',', 1)\n"
    "        return (first.strip(), last.strip())\n"
    "    if ' ' not in s: return (s, '')\n"
    "    first, last = s.rsplit(' ', 1)\n"
    "    return (first.strip(), last)\n"
)
_R5 = """CREATE TABLE contacts_new (
  id INTEGER PRIMARY KEY,
  full_name TEXT,
  first_name TEXT NOT NULL,
  last_name TEXT NOT NULL);

WITH RECURSIVE
  t(id, s) AS (SELECT id, trim(COALESCE(full_name, '')) FROM contacts),
  p(id, s, first_name, last_name) AS (
    SELECT id, s,
      CASE WHEN s = '' THEN ''
           WHEN instr(s, ',') > 0 THEN trim(substr(s, instr(s, ',') + 1))
           WHEN instr(s, ' ') = 0 THEN s
           ELSE trim(substr(s, 1, length(s) - length(replace(s, ' ', '')) + 0 * 1)) END,
      '' FROM t)
SELECT 1 WHERE 0;
"""
# A correct, readable reference using a helper that finds the position of the last space.
_R5 = """CREATE TABLE contacts_new (
  id INTEGER PRIMARY KEY,
  full_name TEXT,
  first_name TEXT NOT NULL,
  last_name TEXT NOT NULL);

WITH RECURSIVE
t(id, full_name, s) AS (SELECT id, full_name, trim(COALESCE(full_name, '')) FROM contacts),
-- pos walks along the string and remembers the position of the last space seen so far
scan(id, full_name, s, i, last_space) AS (
  SELECT id, full_name, s, 1, 0 FROM t
  UNION ALL
  SELECT id, full_name, s, i + 1, CASE WHEN substr(s, i, 1) = ' ' THEN i ELSE last_space END FROM scan WHERE i <= length(s)),
done AS (SELECT id, full_name, s, MAX(last_space) AS last_space FROM scan GROUP BY id)
INSERT INTO contacts_new
SELECT id, full_name,
  CASE WHEN s = '' THEN ''
       WHEN instr(s, ',') > 0 THEN trim(substr(s, instr(s, ',') + 1))
       WHEN last_space = 0 THEN s
       ELSE trim(substr(s, 1, last_space - 1)) END,
  CASE WHEN s = '' THEN ''
       WHEN instr(s, ',') > 0 THEN trim(substr(s, 1, instr(s, ',') - 1))
       WHEN last_space = 0 THEN ''
       ELSE substr(s, last_space + 1) END
FROM done;

DROP TABLE contacts;
ALTER TABLE contacts_new RENAME TO contacts;
"""
add(
    slug="dbx-split-full-name-migration",
    title="Splitting one name column into first and last without mangling anyone",
    difficulty="hard", minutes=35, xp=230,
    summary="Backfill first_name and last_name from messy full names (middle names, 'Last, First', spaces, NULL) and make them NOT NULL.",
    symptom=(
        "A quick split on the first space made 'Grace Brewster Hopper' into first 'Grace', last 'Brewster' and could not handle "
        "'van der Berg, Anna'. Mailing labels went out wrong."
    ),
    instructions=(
        "contacts(id, full_name) has messy names. After your migration contacts has the columns id, full_name, first_name, last_name, where:\n\n"
        "  - names are trimmed of leading and trailing whitespace first;\n"
        "  - 'Last, First' (contains a comma): last_name is the text before the first comma, first_name the text after it (each trimmed);\n"
        "  - otherwise the last_name is the LAST space-separated word and first_name is everything before it ('Grace Brewster Hopper' -> 'Grace Brewster' / 'Hopper');\n"
        "  - a single word is the first_name and last_name is the empty string; NULL, empty and blank names give '' and '';\n"
        "  - first_name and last_name are NOT NULL; full_name keeps its original text (even NULL or blank) and every contact keeps its id.\n\n"
        "SQLite cannot add NOT NULL to a new column without a default, so build the final table and copy into it. There is no 'last index of' string function: "
        "a recursive CTE, or replace()/length() arithmetic, will find the last space."
    ),
    files=[
        {"path": "schema.sql", "content": _F5.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- contacts exists (see schema.sql).\n", "readonly": False},
    ],
    visible=[
        ("the columns exist", test("assert columns('contacts') == ['id', 'full_name', 'first_name', 'last_name'], columns('contacts')")),
        ("a middle name stays with the first name", test(
            "assert rows(\"SELECT first_name, last_name FROM contacts WHERE id = 2\") == [('Grace Brewster', 'Hopper')]")),
    ],
    hidden=[
        ("every original name splits as specified", test(_PYREF5 +
            "o = orig()\n"
            "for cid, name in o.execute('SELECT id, full_name FROM contacts'):\n"
            "    got = rows('SELECT first_name, last_name FROM contacts WHERE id = ?', (cid,))\n"
            "    assert got == [expected(name)], (cid, name, got, expected(name))", fixture=_F5)),
        ("Last, First is reversed", test(
            "assert rows('SELECT first_name, last_name FROM contacts WHERE id IN (5, 9) ORDER BY id') == [('Anna', 'van der Berg'), ('Chinedu Emeka', 'Okafor')]")),
        ("NULL, empty and blank names give empty parts", test(
            "assert rows('SELECT first_name, last_name FROM contacts WHERE id IN (6, 7, 11) ORDER BY id') == [('', ''), ('', ''), ('', '')]")),
        ("full_name is preserved byte for byte", test(
            "o = orig()\nassert rows('SELECT id, full_name FROM contacts ORDER BY id') == o.execute('SELECT id, full_name FROM contacts ORDER BY id').fetchall()", fixture=_F5)),
        ("the new columns are NOT NULL", test(
            "assert raises(\"INSERT INTO contacts(full_name, first_name, last_name) VALUES ('x', NULL, 'y')\")\n"
            "assert raises(\"INSERT INTO contacts(full_name, first_name, last_name) VALUES ('x', 'y', NULL)\")")),
        ("no contact was lost", test("assert scalar('SELECT COUNT(*) FROM contacts') == 12")),
    ],
    hints=[
        "SELECT id, quote(full_name) FROM contacts and list the shapes: two words, three words ('Grace Brewster Hopper'), one ('Cher'), 'Last, First', padded with spaces, NULL, empty and blank.",
        "Normalise before splitting: trim(COALESCE(full_name, '')) folds NULL and blank into ''. Then decide in order: empty, has a comma, has no space, otherwise split at the last space. full_name itself stays untouched.",
        "For the comma form, instr(s, ',') gives the cut: trim the left part into last_name and the right part into first_name.",
        "SQLite has no 'last position of'. A recursive CTE can walk i from 1 to length(s), remembering the latest i where substr(s, i, 1) = ' '; MAX of that per id is the split point (0 means a single word).",
        'In solution.sql: create contacts_new(id INTEGER PRIMARY KEY, full_name TEXT, first_name TEXT NOT NULL, last_name TEXT NOT NULL), INSERT ... SELECT with a CASE for each part built on the CTE, DROP TABLE contacts, ALTER TABLE contacts_new RENAME TO contacts.',
    ],
    solution=_R5,
    shortcuts=[
        ("split on the first space", "CREATE TABLE contacts_new (id INTEGER PRIMARY KEY, full_name TEXT, first_name TEXT NOT NULL, last_name TEXT NOT NULL);\nINSERT INTO contacts_new SELECT id, full_name, COALESCE(substr(trim(full_name), 1, instr(trim(full_name) || ' ', ' ') - 1), ''), COALESCE(trim(substr(trim(full_name), instr(trim(full_name) || ' ', ' '))), '') FROM contacts;\nDROP TABLE contacts;\nALTER TABLE contacts_new RENAME TO contacts;\n"),
    ],
    tags=["migration", "strings", "recursive-cte", "backfill"],
    learn=["Parse messy text with explicit rules and test every shape",
           "Find the last occurrence of a character with a recursive CTE",
           "Make a migration lossless and verifiable"],
    limits=["String functions differ between engines (substring_index in MySQL, split_part / regexp in PostgreSQL); the rules and edge cases are the point."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 6. the smallest set of indexes for a workload
# ---------------------------------------------------------------------------------------------------------------------
_F6 = f"""
CREATE TABLE tickets (id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, assignee_id INTEGER NOT NULL, status TEXT NOT NULL, priority INTEGER NOT NULL, created_at TEXT NOT NULL, title TEXT NOT NULL);
INSERT INTO tickets {seq(30000)}
SELECT n, 1 + (n * 7919 + n / 9) % 60, 1 + (n * 31 + n / 13) % 400,
       CASE (n * 17 + n / 7) % 4 WHEN 0 THEN 'open' WHEN 1 THEN 'blocked' WHEN 2 THEN 'review' ELSE 'closed' END,
       n % 5, datetime('2026-01-01', '+' || n || ' minutes'), printf('Ticket %05d', n) FROM seq;
CREATE TABLE workload (id INTEGER PRIMARY KEY, label TEXT NOT NULL, sql TEXT NOT NULL);
INSERT INTO workload VALUES
 (1, 'board: newest open tickets of a project', 'SELECT id, title FROM tickets WHERE project_id = 12 AND status = ''open'' ORDER BY created_at DESC LIMIT 20'),
 (2, 'badge: open tickets per project', 'SELECT COUNT(*) FROM tickets WHERE project_id = 12 AND status = ''open'''),
 (3, 'my queue: what is assigned to me and open', 'SELECT id, title FROM tickets WHERE assignee_id = 77 AND status = ''open'''),
 (4, 'my total load', 'SELECT COUNT(*) FROM tickets WHERE assignee_id = 77'),
 (5, 'recent in a project and status', 'SELECT id FROM tickets WHERE project_id = 12 AND status = ''review'' AND created_at >= ''2026-01-15''');
"""
_R6 = """CREATE INDEX idx_tickets_project_status_created ON tickets(project_id, status, created_at);
CREATE INDEX idx_tickets_assignee_status ON tickets(assignee_id, status);
"""
add(
    slug="dbx-minimal-index-set",
    title="Five slow queries, and a rule: no more than two new indexes",
    difficulty="hard", minutes=35, xp=230,
    summary="Choose the smallest set of composite indexes that serves a whole workload, proving each query by its plan.",
    symptom=(
        "Five hot queries on tickets are slow. An engineer proposed one index per column (6 indexes); the writes team refuses: every extra index "
        "slows down ticket creation."
    ),
    instructions=(
        "The workload table lists the five queries (read it with SELECT id, label, sql FROM workload). Create AT MOST TWO new indexes on tickets in solution.sql such that, for every "
        "query in the workload, EXPLAIN QUERY PLAN SEARCHes an index (no full table SCAN) and builds no temporary sort. Results do not change.\n\n"
        "Hint for the method, not the answer: queries that share a leading column and filter style can share an index; put equality columns first and ordering/range columns last."
    ),
    files=[
        {"path": "schema.sql", "content": _F6.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- tickets and workload exist (see schema.sql). At most two new indexes on tickets.\n", "readonly": False},
    ],
    visible=[
        ("the board query is searched and not sorted", test(
            "p = plan(scalar('SELECT sql FROM workload WHERE id = 1'))\nassert 'SEARCH' in p and 'TEMP B-TREE' not in p, p")),
        ("at most two new indexes", test("assert len(indexes('tickets')) <= 2, indexes('tickets')")),
    ],
    hidden=[
        ("every query in the workload is served by an index", test(
            "o = orig()\n"
            "bad = []\n"
            "for wid, sql in o.execute('SELECT id, sql FROM workload ORDER BY id').fetchall():\n"
            "    p = plan(sql)\n"
            "    if 'SEARCH' not in p or 'SCAN' in p or 'TEMP B-TREE' in p:\n"
            "        bad.append((wid, p))\n"
            "assert not bad, bad", fixture=_F6)),
        ("results are unchanged", test(
            "o = orig()\n"
            "for wid, sql in o.execute('SELECT id, sql FROM workload ORDER BY id').fetchall():\n"
            "    assert sorted(rows(sql)) == sorted(o.execute(sql).fetchall()), wid", fixture=_F6)),
        ("the workload list itself was not edited to get a pass", test(
            "o = orig()\nassert rows('SELECT id, label, sql FROM workload ORDER BY id') == o.execute('SELECT id, label, sql FROM workload ORDER BY id').fetchall()", fixture=_F6)),
        ("the data is intact", test("assert scalar('SELECT COUNT(*) FROM tickets') == 30000")),
        ("a different project and assignee behave the same", test(
            "for sql in ('SELECT id, title FROM tickets WHERE project_id = 3 AND status = \\'open\\' ORDER BY created_at DESC LIMIT 20',\n"
            "            'SELECT id, title FROM tickets WHERE assignee_id = 5 AND status = \\'open\\''):\n"
            "    p = plan(sql)\n"
            "    assert 'SEARCH' in p and 'SCAN' not in p and 'TEMP B-TREE' not in p, p")),
    ],
    hints=[
        'Read the workload first: SELECT id, label, sql FROM workload. For each of the five queries note which tickets columns are compared with =, which with a range, and which appear in ORDER BY.',
        'An index serves any query that uses a left prefix of its columns, so queries that start with the same equality column can share one. Two shared leading columns cover all five: one family by project, one by assignee.',
        'Queries 1, 2 and 5 all fix project_id and status; query 1 then sorts by created_at and query 5 ranges over it. Which single column order suits all three?',
        'Queries 3 and 4 fix assignee_id, and only 3 also fixes status, so assignee_id must come first. One index per column (what was proposed) cannot remove the sort in the board query.',
        'In solution.sql: CREATE INDEX ... ON tickets(project_id, status, created_at); CREATE INDEX ... ON tickets(assignee_id, status); then run EXPLAIN QUERY PLAN on each workload query and check for SEARCH with no TEMP B-TREE.',
    ],
    solution=_R6,
    shortcuts=[
        ("one index per column", "CREATE INDEX a ON tickets(project_id);\nCREATE INDEX b ON tickets(status);\nCREATE INDEX c ON tickets(assignee_id);\nCREATE INDEX d ON tickets(created_at);\n"),
        ("only one of the two indexes", "CREATE INDEX a ON tickets(project_id, status, created_at);\n"),
    ],
    tags=["index", "workload", "composite-index", "query-plan"],
    learn=["Design composite indexes for several queries at once",
           "Use left-prefix reasoning to reuse an index",
           "Prove coverage by checking every query's plan"],
    limits=["SQLite plan wording differs from MySQL/PostgreSQL; leftmost-prefix and equality-then-range ordering are the same on all of them."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 7. subtree rollup over a hierarchy that contains a bad cycle
# ---------------------------------------------------------------------------------------------------------------------
_F7 = """
CREATE TABLE departments (id INTEGER PRIMARY KEY, parent_id INTEGER, name TEXT NOT NULL, budget_cents INTEGER NOT NULL);
INSERT INTO departments VALUES
 (1, NULL, 'Company', 1000), (2, 1, 'Engineering', 5000), (3, 2, 'Platform', 3000), (4, 2, 'Apps', 2000), (5, 3, 'SRE', 700),
 (6, 1, 'Sales', 4000), (7, 6, 'EMEA', 1500), (8, 6, 'APAC', 1200),
 (20, 21, 'Legacy A', 100), (21, 22, 'Legacy B', 200), (22, 20, 'Legacy C', 400);   -- someone created a loop in the legacy data
"""
_R7 = """CREATE VIEW dept_rollup AS
WITH RECURSIVE tree(root_id, node_id) AS (
  SELECT id, id FROM departments
  UNION
  SELECT t.root_id, d.id FROM tree t JOIN departments d ON d.parent_id = t.node_id)
SELECT r.id AS dept_id, r.name,
       SUM(n.budget_cents) AS subtree_budget_cents,
       COUNT(*) - 1 AS descendants
FROM tree t
JOIN departments r ON r.id = t.root_id
JOIN departments n ON n.id = t.node_id
GROUP BY r.id, r.name;
"""
_PYREF7 = (
    "def expected_rollup():\n"
    "    deps = {i: (p, b) for i, p, b in rows('SELECT id, parent_id, budget_cents FROM departments')}\n"
    "    kids = {}\n"
    "    for i, (p, b) in deps.items():\n"
    "        kids.setdefault(p, []).append(i)\n"
    "    out = {}\n"
    "    for root in deps:\n"
    "        seen, stack = {root}, [root]\n"
    "        while stack:\n"
    "            for k in kids.get(stack.pop(), []):\n"
    "                if k not in seen:\n"
    "                    seen.add(k); stack.append(k)\n"
    "        out[root] = (sum(deps[x][1] for x in seen), len(seen) - 1)\n"
    "    return out\n"
)
add(
    slug="dbx-department-rollup-cycle",
    title="The org-chart budget rollup never finishes: someone created a loop",
    difficulty="hard", minutes=35, xp=230,
    summary="Sum budgets over each department's whole subtree with a recursive query that terminates even when the data contains a cycle.",
    symptom=(
        "The rollup report hangs. Three legacy departments point at each other in a circle, and the recursive query keeps going round it."
    ),
    instructions=(
        "departments(id, parent_id, name, budget_cents) is a hierarchy (parent_id NULL is the top). Create the view\n\n"
        "    dept_rollup(dept_id, name, subtree_budget_cents, descendants)\n\n"
        "with one row per department: subtree_budget_cents is its own budget plus the budget of every department below it, any depth; descendants is how many other departments "
        "are below it. Each department is counted once per subtree even if the data loops back (the legacy loop 20 -> 21 -> 22 -> 20 must terminate: every member of "
        "a loop has all the other members below it, and each one's subtree includes itself exactly once).\n\n"
        "The checks add departments (deeper chains, new loops) afterwards."
    ),
    files=[
        {"path": "schema.sql", "content": _F7.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: only the direct children, and no recursion.\n"
            "CREATE VIEW dept_rollup AS\n"
            "SELECT d.id AS dept_id, d.name, d.budget_cents + COALESCE((SELECT SUM(c.budget_cents) FROM departments c WHERE c.parent_id = d.id), 0) AS subtree_budget_cents,\n"
            "       (SELECT COUNT(*) FROM departments c WHERE c.parent_id = d.id) AS descendants\n"
            "FROM departments d;\n"), "readonly": False},
    ],
    visible=[
        ("the whole company rolls up", test(
            "r = rows('SELECT subtree_budget_cents, descendants FROM dept_rollup WHERE dept_id = 1')\nassert r == [(1000 + 5000 + 3000 + 2000 + 700 + 4000 + 1500 + 1200, 7)], r")),
        ("a leaf is just its own budget", test(
            "assert rows('SELECT subtree_budget_cents, descendants FROM dept_rollup WHERE dept_id = 5') == [(700, 0)]")),
    ],
    hidden=[
        ("every department matches an independent traversal", test(_PYREF7 +
            "got = {r[0]: r[1:] for r in rows('SELECT dept_id, subtree_budget_cents, descendants FROM dept_rollup')}\n"
            "assert got == expected_rollup(), {k: (got.get(k), v) for k, v in expected_rollup().items() if got.get(k) != v}")),
        ("the loop terminates and counts each member once", test(
            "r = rows('SELECT dept_id, subtree_budget_cents, descendants FROM dept_rollup WHERE dept_id IN (20, 21, 22) ORDER BY dept_id')\n"
            "assert r == [(20, 700, 2), (21, 700, 2), (22, 700, 2)], r")),
        ("a deeper chain is followed to the bottom", test(_PYREF7 +
            "db.execute(\"INSERT INTO departments VALUES (30, 5, 'a', 10), (31, 30, 'b', 20), (32, 31, 'c', 30), (33, 32, 'd', 40)\")\n"
            "got = {r[0]: r[1:] for r in rows('SELECT dept_id, subtree_budget_cents, descendants FROM dept_rollup')}\n"
            "assert got == expected_rollup() and got[5] == (700 + 100, 4), got[5]")),
        ("a newly introduced loop is handled", test(_PYREF7 +
            "db.execute(\"UPDATE departments SET parent_id = 5 WHERE id = 1\")   # company now reports to SRE, which reports up to the company\n"
            "got = {r[0]: r[1:] for r in rows('SELECT dept_id, subtree_budget_cents, descendants FROM dept_rollup')}\n"
            "assert got == expected_rollup()")),
        ("every department appears exactly once", test(
            "assert scalar('SELECT COUNT(*) FROM dept_rollup') == scalar('SELECT COUNT(*) FROM departments') == scalar('SELECT COUNT(DISTINCT dept_id) FROM dept_rollup')")),
        ("a department with no budget row changes nothing", test(
            "db.execute(\"INSERT INTO departments VALUES (50, 8, 'zero', 0)\")\n"
            "assert rows('SELECT subtree_budget_cents, descendants FROM dept_rollup WHERE dept_id = 8') == [(1200, 1)]")),
    ],
    hints=[
        'The starter view only looks one level down. Work out Engineering by hand (itself, Platform, Apps and SRE under Platform) and then follow parent_id from department 20: what happens with 20, 21 and 22?',
        'A hierarchy of unknown depth needs a recursive CTE, not more joins. Build the set of (ancestor, member) pairs, starting with every department as a member of its own subtree.',
        'tree(root_id, node_id): the anchor is SELECT id, id FROM departments; the recursive part joins departments d ON d.parent_id = tree.node_id and carries root_id along.',
        'The loop is why UNION matters: it discards a (root_id, node_id) pair that was already produced, so recursion ends after one lap. UNION ALL, or a depth column in the CTE, makes every lap look new.',
        'In solution.sql define dept_rollup over that tree: join departments once as the root (name) and once as the node (budget), GROUP BY the root, take SUM(node.budget_cents) as subtree_budget_cents and COUNT(*) - 1 as descendants.',
    ],
    solution=_R7,
    shortcuts=[
        ("UNION ALL (never terminates on the loop)", _R7.replace("UNION\n", "UNION ALL\n")),
        ("two levels only", "CREATE VIEW dept_rollup AS SELECT d.id AS dept_id, d.name, d.budget_cents + COALESCE((SELECT SUM(c.budget_cents) FROM departments c WHERE c.parent_id = d.id), 0) AS subtree_budget_cents, (SELECT COUNT(*) FROM departments c WHERE c.parent_id = d.id) AS descendants FROM departments d;\n"),
    ],
    tags=["recursive-cte", "hierarchy", "rollup", "cycles"],
    learn=["Roll up a tree of any depth with a recursive CTE",
           "Make recursion terminate on cyclic data by using UNION set semantics",
           "Verify against an independent traversal"],
    limits=["PostgreSQL needs a CYCLE clause or an explicit path to detect loops; SQLite's UNION de-duplication is the shortcut used here."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 8. append-only audit history written by triggers
# ---------------------------------------------------------------------------------------------------------------------
_F8 = """
CREATE TABLE prices (sku TEXT PRIMARY KEY, price_cents INTEGER NOT NULL, updated_by TEXT NOT NULL);
CREATE TABLE price_history (id INTEGER PRIMARY KEY, sku TEXT NOT NULL, action TEXT NOT NULL, old_cents INTEGER, new_cents INTEGER, changed_by TEXT, changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
INSERT INTO prices VALUES ('A-1', 1000, 'seed'), ('B-2', 2500, 'seed'), ('C-3', 99, 'seed');
"""
_R8 = """CREATE TRIGGER prices_audit_insert AFTER INSERT ON prices
BEGIN
  INSERT INTO price_history(sku, action, old_cents, new_cents, changed_by) VALUES (NEW.sku, 'insert', NULL, NEW.price_cents, NEW.updated_by);
END;

CREATE TRIGGER prices_audit_update AFTER UPDATE OF price_cents ON prices
WHEN OLD.price_cents IS NOT NEW.price_cents
BEGIN
  INSERT INTO price_history(sku, action, old_cents, new_cents, changed_by) VALUES (NEW.sku, 'update', OLD.price_cents, NEW.price_cents, NEW.updated_by);
END;

CREATE TRIGGER prices_audit_delete AFTER DELETE ON prices
BEGIN
  INSERT INTO price_history(sku, action, old_cents, new_cents, changed_by) VALUES (OLD.sku, 'delete', OLD.price_cents, NULL, OLD.updated_by);
END;

CREATE TRIGGER price_history_no_update BEFORE UPDATE ON price_history
BEGIN SELECT RAISE(ABORT, 'price_history is append-only'); END;

CREATE TRIGGER price_history_no_delete BEFORE DELETE ON price_history
BEGIN SELECT RAISE(ABORT, 'price_history is append-only'); END;
"""
add(
    slug="dbx-audit-history-triggers",
    title="Who changed the price? Nobody knows, and the log can be edited",
    difficulty="medium", minutes=30, xp=190,
    summary="Record every real price change (insert, update, delete) in an audit table automatically, and make the audit table append-only.",
    symptom=(
        "A price dropped to 0.99 for two days. The application log is incomplete and nobody can say what the old value was or who "
        "made the change. The audit table exists but nothing writes to it."
    ),
    instructions=(
        "prices(sku, price_cents, updated_by) and price_history(id, sku, action, old_cents, new_cents, changed_by, changed_at) exist. Write the triggers in solution.sql so that:\n\n"
        "  - INSERT into prices adds a history row: action 'insert', old NULL, new = the price, changed_by = updated_by;\n"
        "  - UPDATE that really changes price_cents adds one row per changed row: action 'update', old and new price, changed_by = the new updated_by. "
        "An UPDATE that sets the same price, or changes only other columns, must NOT write history;\n"
        "  - DELETE adds action 'delete', old = the price, new NULL, changed_by = the row's updated_by;\n"
        "  - price_history itself is append-only: any UPDATE or DELETE on it is rejected."
    ),
    files=[
        {"path": "schema.sql", "content": _F8.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- prices and price_history exist (see schema.sql). Add the triggers.\n", "readonly": False},
    ],
    visible=[
        ("a price change is recorded with old and new value", test(
            "db.execute(\"UPDATE prices SET price_cents = 1200, updated_by = 'dana' WHERE sku = 'A-1'\")\n"
            "assert rows(\"SELECT action, old_cents, new_cents, changed_by FROM price_history WHERE sku = 'A-1'\") == [('update', 1000, 1200, 'dana')]")),
        ("the history cannot be rewritten", test(
            "db.execute(\"UPDATE prices SET price_cents = 1 WHERE sku = 'A-1'\")\n"
            "assert raises(\"UPDATE price_history SET new_cents = 1000\")\nassert raises('DELETE FROM price_history')")),
    ],
    hidden=[
        ("inserts are recorded", test(
            "db.execute(\"INSERT INTO prices VALUES ('D-4', 700, 'erin')\")\n"
            "assert rows(\"SELECT action, old_cents, new_cents, changed_by FROM price_history WHERE sku = 'D-4'\") == [('insert', None, 700, 'erin')]")),
        ("deletes are recorded", test(
            "db.execute(\"DELETE FROM prices WHERE sku = 'B-2'\")\n"
            "assert rows(\"SELECT action, old_cents, new_cents FROM price_history WHERE sku = 'B-2'\") == [('delete', 2500, None)]")),
        ("a no-op update writes nothing", test(
            "db.execute(\"UPDATE prices SET price_cents = 1000 WHERE sku = 'A-1'\")\n"
            "assert scalar('SELECT COUNT(*) FROM price_history') == 0")),
        ("changing only another column writes nothing", test(
            "db.execute(\"UPDATE prices SET updated_by = 'zed' WHERE sku = 'A-1'\")\n"
            "assert scalar('SELECT COUNT(*) FROM price_history') == 0")),
        ("a bulk update writes one row per changed row", test(
            "db.execute('UPDATE prices SET price_cents = price_cents + 1')\n"
            "r = rows('SELECT sku, old_cents, new_cents FROM price_history ORDER BY sku')\n"
            "assert r == [('A-1', 1000, 1001), ('B-2', 2500, 2501), ('C-3', 99, 100)], r")),
        ("a bulk update that changes only some rows records only those", test(
            "db.execute(\"UPDATE prices SET price_cents = 99 WHERE sku IN ('A-1', 'C-3')\")\n"
            "assert rows('SELECT sku FROM price_history') == [('A-1',)]")),
        ("history keeps its timestamps", test(
            "db.execute(\"UPDATE prices SET price_cents = 5 WHERE sku = 'A-1'\")\n"
            "assert scalar('SELECT changed_at FROM price_history') is not None")),
        ("the prices themselves were not changed by the setup", test(
            "assert rows('SELECT sku, price_cents FROM prices ORDER BY sku') == [('A-1', 1000), ('B-2', 2500), ('C-3', 99)]\nassert scalar('SELECT COUNT(*) FROM price_history') == 0")),
    ],
    hints=[
        'price_history exists but nothing writes to it. List the events on prices that must leave a row there, and decide what old_cents, new_cents and changed_by should hold for each.',
        'Put the logging in the database, not the application: one trigger per event (AFTER INSERT, AFTER UPDATE, AFTER DELETE). Inside them OLD is the row before and NEW the row after; only one of them exists for insert and delete.',
        'An UPDATE that writes the same price, or only changes updated_by, must log nothing: AFTER UPDATE OF price_cents ON prices with WHEN OLD.price_cents IS NOT NEW.price_cents handles both, once per changed row of a bulk update.',
        'Append-only is a second job: BEFORE UPDATE and BEFORE DELETE triggers on price_history whose body is SELECT RAISE(ABORT, ...). For a delete, changed_by has to come from OLD.updated_by because there is no NEW row.',
        "In solution.sql create five triggers: prices insert -> (NEW.sku, 'insert', NULL, NEW.price_cents, NEW.updated_by); the guarded price update -> (NEW.sku, 'update', OLD.price_cents, NEW.price_cents, NEW.updated_by); delete -> (OLD.sku, 'delete', OLD.price_cents, NULL, OLD.updated_by); plus the two RAISE triggers on price_history.",
    ],
    solution=_R8,
    shortcuts=[
        ("log every update including no-ops", _R8.replace("WHEN OLD.price_cents IS NOT NEW.price_cents\n", "")),
        ("no append-only protection", _R8.split("CREATE TRIGGER price_history_no_update")[0]),
    ],
    tags=["triggers", "audit", "history", "compliance"],
    learn=["Capture insert, update and delete history with triggers",
           "Avoid noise: only real changes are logged",
           "Protect the audit trail from modification"],
    limits=["Audit triggers belong in the database so no application can forget them; MySQL and PostgreSQL triggers use different syntax (NEW/OLD are the same idea)."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 9. data-driven order state machine
# ---------------------------------------------------------------------------------------------------------------------
_F9 = """
CREATE TABLE allowed_transitions (from_status TEXT NOT NULL, to_status TEXT NOT NULL, PRIMARY KEY (from_status, to_status));
INSERT INTO allowed_transitions VALUES
 ('new','paid'), ('new','cancelled'), ('paid','shipped'), ('paid','refunded'), ('shipped','delivered'), ('shipped','returned'), ('returned','refunded');
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer TEXT NOT NULL, status TEXT NOT NULL, note TEXT);
INSERT INTO orders VALUES (1,'ana','new',NULL),(2,'ben','paid',NULL),(3,'cat','shipped',NULL),(4,'dan','delivered',NULL),(5,'eve','cancelled',NULL);
"""
_R9 = """CREATE TRIGGER orders_status_insert BEFORE INSERT ON orders
BEGIN
  SELECT RAISE(ABORT, 'new orders must start as new') WHERE NEW.status <> 'new';
END;

CREATE TRIGGER orders_status_transition BEFORE UPDATE OF status ON orders
WHEN NEW.status IS NOT OLD.status
BEGIN
  SELECT RAISE(ABORT, 'illegal status transition')
  WHERE NOT EXISTS (SELECT 1 FROM allowed_transitions WHERE from_status = OLD.status AND to_status = NEW.status);
END;
"""
add(
    slug="dbx-order-state-machine",
    title="Orders jumped from 'cancelled' to 'shipped'",
    difficulty="medium", minutes=25, xp=170,
    summary="Enforce a state machine in the database from a transitions table, so rules can change without changing code.",
    symptom=(
        "A buggy admin script moved a cancelled order to 'shipped' and a delivered one back to 'new'. The valid transitions are written down in "
        "allowed_transitions but nothing enforces them."
    ),
    instructions=(
        "allowed_transitions(from_status, to_status) lists every legal status change. Write triggers in solution.sql so that, on orders:\n\n"
        "  - a new order must be inserted with status 'new';\n"
        "  - an UPDATE that changes status must follow a row of allowed_transitions, otherwise it is rejected and the row is unchanged;\n"
        "  - updates that keep the same status, and updates of other columns (note, customer), are always allowed;\n"
        "  - the rule is DATA-DRIVEN: the checks add and remove rows in allowed_transitions and expect the trigger to follow, so do not hard-code the list of transitions."
    ),
    files=[
        {"path": "schema.sql", "content": _F9.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- orders and allowed_transitions exist (see schema.sql). Add the triggers.\n", "readonly": False},
    ],
    visible=[
        ("a legal transition succeeds", test(
            "db.execute(\"UPDATE orders SET status = 'paid' WHERE id = 1\")\nassert scalar('SELECT status FROM orders WHERE id = 1') == 'paid'")),
        ("an illegal transition is rejected and changes nothing", test(
            "assert raises(\"UPDATE orders SET status = 'shipped' WHERE id = 5\")\nassert scalar('SELECT status FROM orders WHERE id = 5') == 'cancelled'")),
    ],
    hidden=[
        ("a delivered order cannot go back", test("assert raises(\"UPDATE orders SET status = 'new' WHERE id = 4\")")),
        ("skipping a step is rejected", test("assert raises(\"UPDATE orders SET status = 'shipped' WHERE id = 1\")")),
        ("the full happy path works step by step", test(
            "for s in ('paid', 'shipped', 'delivered'):\n"
            "    db.execute('UPDATE orders SET status = ? WHERE id = 1', (s,))\n"
            "assert scalar('SELECT status FROM orders WHERE id = 1') == 'delivered'")),
        ("same-status and other-column updates are fine", test(
            "db.execute(\"UPDATE orders SET status = 'paid', note = 'ok' WHERE id = 2\")\n"
            "db.execute(\"UPDATE orders SET note = 'call customer' WHERE id = 5\")\n"
            "assert scalar('SELECT note FROM orders WHERE id = 5') == 'call customer'")),
        ("new orders start as new", test(
            "assert raises(\"INSERT INTO orders(customer, status) VALUES ('x', 'paid')\")\n"
            "db.execute(\"INSERT INTO orders(customer, status) VALUES ('x', 'new')\")")),
        ("adding a transition to the table changes behaviour", test(
            "assert raises(\"UPDATE orders SET status = 'paid' WHERE id = 5\")\n"
            "db.execute(\"INSERT INTO allowed_transitions VALUES ('cancelled', 'paid')\")\n"
            "db.execute(\"UPDATE orders SET status = 'paid' WHERE id = 5\")")),
        ("removing a transition from the table also changes behaviour", test(
            "db.execute(\"DELETE FROM allowed_transitions WHERE from_status = 'new' AND to_status = 'cancelled'\")\n"
            "assert raises(\"UPDATE orders SET status = 'cancelled' WHERE id = 1\")")),
        ("a bulk update is all or nothing", test(
            "assert raises(\"UPDATE orders SET status = 'refunded' WHERE id IN (2, 3)\")   # 2 may refund, 3 may not\n"
            "assert rows('SELECT id, status FROM orders WHERE id IN (2, 3) ORDER BY id') == [(2, 'paid'), (3, 'shipped')]")),
    ],
    hints=[
        'The legal moves are rows of allowed_transitions, but nothing consults them when orders.status changes. Which two kinds of write on orders can put an illegal status there?',
        "Enforce it with triggers: one for INSERT (only 'new' may be a first status) and one for changes of status. Updates of note or customer, and rewriting the same status, must pass.",
        'BEFORE UPDATE OF status ON orders WHEN NEW.status IS NOT OLD.status fires only on a real status change; because it aborts the statement, a bulk update with one bad row changes nothing.',
        'Do not list transitions in the trigger. The checks add and delete rows in allowed_transitions, so look up the pair (OLD.status, NEW.status) there each time.',
        "In solution.sql: the insert trigger does SELECT RAISE(ABORT, 'new orders must start as new') WHERE NEW.status <> 'new'; the update trigger does SELECT RAISE(ABORT, 'illegal status transition') WHERE NOT EXISTS (SELECT 1 FROM allowed_transitions WHERE from_status = OLD.status AND to_status = NEW.status).",
    ],
    solution=_R9,
    shortcuts=[
        ("hard-coded transitions", "CREATE TRIGGER t BEFORE UPDATE OF status ON orders WHEN NEW.status IS NOT OLD.status BEGIN SELECT RAISE(ABORT, 'x') WHERE NOT ((OLD.status='new' AND NEW.status IN ('paid','cancelled')) OR (OLD.status='paid' AND NEW.status IN ('shipped','refunded')) OR (OLD.status='shipped' AND NEW.status IN ('delivered','returned')) OR (OLD.status='returned' AND NEW.status='refunded')); END;\nCREATE TRIGGER i BEFORE INSERT ON orders BEGIN SELECT RAISE(ABORT, 'x') WHERE NEW.status <> 'new'; END;\n"),
        ("forbid every status change", "CREATE TRIGGER t BEFORE UPDATE OF status ON orders WHEN NEW.status IS NOT OLD.status BEGIN SELECT RAISE(ABORT, 'x'); END;\n"),
    ],
    tags=["triggers", "state-machine", "constraints", "data-driven"],
    learn=["Enforce lifecycle rules in the database",
           "Drive a trigger from a transitions table instead of hard-coding",
           "Limit the trigger to real status changes"],
    limits=["A table-driven trigger is portable in spirit; MySQL/PostgreSQL would signal with SIGNAL SQLSTATE or RAISE EXCEPTION."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 10. no double booking
# ---------------------------------------------------------------------------------------------------------------------
_F10 = """
CREATE TABLE reservations (id INTEGER PRIMARY KEY, room_id INTEGER NOT NULL, starts_at TEXT NOT NULL, ends_at TEXT NOT NULL, booked_by TEXT NOT NULL);
INSERT INTO reservations VALUES
 (1, 1, '2026-06-01 09:00', '2026-06-01 10:00', 'ana'),
 (2, 1, '2026-06-01 10:00', '2026-06-01 11:30', 'ben'),
 (3, 2, '2026-06-01 09:30', '2026-06-01 10:30', 'cat');
"""
_R10 = """CREATE TRIGGER reservations_valid_insert BEFORE INSERT ON reservations
BEGIN
  SELECT RAISE(ABORT, 'a reservation must end after it starts') WHERE NEW.ends_at <= NEW.starts_at;
  SELECT RAISE(ABORT, 'room already booked in that period')
  WHERE EXISTS (SELECT 1 FROM reservations r WHERE r.room_id = NEW.room_id AND r.starts_at < NEW.ends_at AND r.ends_at > NEW.starts_at);
END;

CREATE TRIGGER reservations_valid_update BEFORE UPDATE ON reservations
BEGIN
  SELECT RAISE(ABORT, 'a reservation must end after it starts') WHERE NEW.ends_at <= NEW.starts_at;
  SELECT RAISE(ABORT, 'room already booked in that period')
  WHERE EXISTS (SELECT 1 FROM reservations r WHERE r.id <> OLD.id AND r.room_id = NEW.room_id AND r.starts_at < NEW.ends_at AND r.ends_at > NEW.starts_at);
END;
"""
add(
    slug="dbx-no-double-booking",
    title="Two teams booked the same meeting room at the same time",
    difficulty="medium", minutes=30, xp=190,
    summary="Make overlapping reservations of the same room impossible in the database, for inserts and for moves, with back-to-back bookings allowed.",
    symptom=(
        "Two teams turned up for room 1 at 10:00. The booking form checked availability and then inserted; a second request slipped in between "
        "the check and the insert."
    ),
    instructions=(
        "reservations(id, room_id, starts_at, ends_at, booked_by) uses text timestamps that compare correctly as text ('YYYY-MM-DD HH:MM'). Enforce in the database, with triggers in solution.sql:\n\n"
        "  - ends_at must be later than starts_at;\n"
        "  - two reservations of the SAME room must not overlap. Intervals are half-open: a booking that ends at 10:00 and another that starts at 10:00 do not overlap;\n"
        "  - the rule holds for INSERT and for UPDATE (moving or lengthening a booking); an update must not conflict with the row itself;\n"
        "  - different rooms never conflict, and existing rows are untouched."
    ),
    files=[
        {"path": "schema.sql", "content": _F10.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- reservations exists (see schema.sql). Add the triggers.\n", "readonly": False},
    ],
    visible=[
        ("an overlapping booking is rejected", test(
            "assert raises(\"INSERT INTO reservations(room_id, starts_at, ends_at, booked_by) VALUES (1, '2026-06-01 09:30', '2026-06-01 10:30', 'x')\")")),
        ("back-to-back bookings are allowed", test(
            "db.execute(\"INSERT INTO reservations(room_id, starts_at, ends_at, booked_by) VALUES (1, '2026-06-01 11:30', '2026-06-01 12:00', 'x')\")")),
    ],
    hidden=[
        ("the same room, a booking inside an existing one", test(
            "assert raises(\"INSERT INTO reservations(room_id, starts_at, ends_at, booked_by) VALUES (1, '2026-06-01 09:15', '2026-06-01 09:45', 'x')\")")),
        ("the same room, a booking that swallows an existing one", test(
            "assert raises(\"INSERT INTO reservations(room_id, starts_at, ends_at, booked_by) VALUES (1, '2026-06-01 08:00', '2026-06-01 12:00', 'x')\")")),
        ("a booking that ends exactly when another starts", test(
            "db.execute(\"INSERT INTO reservations(room_id, starts_at, ends_at, booked_by) VALUES (1, '2026-06-01 08:00', '2026-06-01 09:00', 'x')\")")),
        ("a different room is independent", test(
            "db.execute(\"INSERT INTO reservations(room_id, starts_at, ends_at, booked_by) VALUES (3, '2026-06-01 09:00', '2026-06-01 10:00', 'x')\")\n"
            "db.execute(\"INSERT INTO reservations(room_id, starts_at, ends_at, booked_by) VALUES (2, '2026-06-01 10:30', '2026-06-01 11:00', 'x')\")")),
        ("ends must be after starts", test(
            "assert raises(\"INSERT INTO reservations(room_id, starts_at, ends_at, booked_by) VALUES (4, '2026-06-02 10:00', '2026-06-02 10:00', 'x')\")\n"
            "assert raises(\"INSERT INTO reservations(room_id, starts_at, ends_at, booked_by) VALUES (4, '2026-06-02 10:00', '2026-06-02 09:00', 'x')\")")),
        ("lengthening a booking into its neighbour is rejected", test(
            "assert raises(\"UPDATE reservations SET ends_at = '2026-06-01 10:30' WHERE id = 1\")\n"
            "assert scalar('SELECT ends_at FROM reservations WHERE id = 1') == '2026-06-01 10:00'")),
        ("moving a booking to a free slot works and does not clash with itself", test(
            "db.execute(\"UPDATE reservations SET starts_at = '2026-06-01 09:10', ends_at = '2026-06-01 09:50' WHERE id = 1\")\n"
            "assert rows('SELECT starts_at, ends_at FROM reservations WHERE id = 1') == [('2026-06-01 09:10', '2026-06-01 09:50')]")),
        ("moving a booking to another room's busy slot is rejected", test(
            "assert raises(\"UPDATE reservations SET room_id = 2 WHERE id = 1\")")),
        ("the existing reservations are untouched", test("assert scalar('SELECT COUNT(*) FROM reservations') == 3")),
    ],
    hints=[
        'The booking form checks and then inserts, leaving a window between the two. The rule has to be checked by the database as part of the write to reservations. Which writes can create a clash?',
        'Two half-open intervals of one room overlap when each starts before the other ends: r.starts_at < NEW.ends_at AND r.ends_at > NEW.starts_at. Strict comparisons let 10:00-11:30 follow 09:00-10:00.',
        'A BEFORE INSERT trigger can SELECT RAISE(ABORT, ...) WHERE EXISTS (an overlapping row with room_id = NEW.room_id). Add a separate guard for ends_at <= starts_at.',
        'Moving or lengthening a booking is an UPDATE, including a change of room_id, so it needs its own trigger, and that one must ignore the row being edited: r.id <> OLD.id.',
        'In solution.sql create reservations_valid_insert (BEFORE INSERT) and reservations_valid_update (BEFORE UPDATE), each with two statements: RAISE when NEW.ends_at <= NEW.starts_at, and RAISE when EXISTS (SELECT 1 FROM reservations r WHERE r.room_id = NEW.room_id AND r.starts_at < NEW.ends_at AND r.ends_at > NEW.starts_at), adding r.id <> OLD.id in the update trigger.',
    ],
    solution=_R10,
    shortcuts=[
        ("closed intervals", _R10.replace("r.starts_at < NEW.ends_at AND r.ends_at > NEW.starts_at", "r.starts_at <= NEW.ends_at AND r.ends_at >= NEW.starts_at")),
        ("inserts only", _R10.split("CREATE TRIGGER reservations_valid_update")[0]),
    ],
    tags=["triggers", "constraints", "intervals", "concurrency"],
    learn=["State the interval-overlap test precisely (half-open intervals)",
           "Enforce a cross-row rule with triggers on every write path",
           "Exclude the row itself when validating an update"],
    limits=["PostgreSQL has EXCLUDE constraints with range types for exactly this; SQLite and MySQL need triggers or a locking protocol."],
)

"""SQLite labs: the learner runs real SQL on a real SQLite engine; grading is on rows, schema and query plans."""
from database_lab_common import calc, seq, test

TECH = "sqlite"
ENGINE = (
    "A real SQLite engine (Python's sqlite3). Check Solution builds the read-only fixture, applies your solution.sql, "
    "then runs hidden queries against the result."
)
LABS = []


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE)
    kw.setdefault("shortcuts", [])
    LABS.append(kw)


# ---------------------------------------------------------------------------------------------------------------------
# 1. composite index: filter + sort
# ---------------------------------------------------------------------------------------------------------------------
_F1 = f"""
CREATE TABLE orders (
  id INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  total_cents INTEGER NOT NULL
);
INSERT INTO orders {seq(40000)}
SELECT n, 1 + (n * 7919 + n / 7) % 500,
       CASE (n * 13 + n / 11) % 5 WHEN 0 THEN 'open' WHEN 1 THEN 'paid' ELSE 'shipped' END,
       datetime('2026-01-01', '+' || n || ' minutes'),
       1000 + (n * 31) % 9000
FROM seq;
CREATE INDEX idx_orders_customer ON orders(customer_id);
"""
_Q1 = "SELECT id, created_at, total_cents FROM orders WHERE customer_id = 42 AND status = 'open' ORDER BY created_at DESC LIMIT 10"
_Q1B = "SELECT id, created_at, total_cents FROM orders WHERE customer_id = 7 AND status = 'paid' ORDER BY created_at DESC LIMIT 10"
add(
    slug="sq-index-filter-and-sort",
    title="The orders page sorts thousands of rows on every request",
    difficulty="medium", minutes=20, xp=140,
    summary="Make the 'open orders for a customer, newest first' query use an index for both filtering and ordering.",
    symptom=(
        "The customer orders page is slow. EXPLAIN QUERY PLAN shows the query finds the customer through "
        "idx_orders_customer and then builds a temporary b-tree to sort what it found."
    ),
    instructions=(
        "The page runs exactly this query (customer 42 here, any customer in production):\n\n"
        f"  {_Q1};\n\n"
        "Today it uses idx_orders_customer and then 'USE TEMP B-TREE FOR ORDER BY'. Run it with EXPLAIN QUERY PLAN in the "
        "editor to see that.\n\n"
        "Add the index (or indexes) so the same query is answered by walking an index in order: no temporary sort, and the "
        "plan must search on BOTH customer_id and status. Do not change the data or the query, and do not index every "
        "column - every index slows down inserts.\n\n"
        "schema.sql is the read-only fixture (40,000 orders). Write your statements in solution.sql."
    ),
    files=[
        {"path": "schema.sql", "content": _F1.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- schema.sql has already created and filled `orders`.\n"
            "-- Try:  EXPLAIN QUERY PLAN " + _Q1 + ";\n"
            "-- then add the missing index below.\n"), "readonly": False},
    ],
    visible=[
        ("the query no longer sorts", test(f"assert 'TEMP B-TREE' not in plan(\"{_Q1}\"), plan(\"{_Q1}\")")),
        ("the plan searches on customer_id and status", test(
            f"p = plan(\"{_Q1}\")\nassert 'customer_id=? AND status=?' in p, p")),
    ],
    hidden=[
        ("same rows as a full scan", test(
            f"got = rows(\"{_Q1}\")\n"
            "want = rows(\"SELECT id, created_at, total_cents FROM orders NOT INDEXED WHERE customer_id = 42 AND status = 'open' "
            "ORDER BY created_at DESC LIMIT 10\")\n"
            "assert len(got) == 10 and got == want, (got[:2], want[:2])")),
        ("another customer and status behave the same", test(
            f"p = plan(\"{_Q1B}\")\nassert 'TEMP B-TREE' not in p and 'USING INDEX' in p, p")),
        ("no data was changed", test(
            "assert scalar('SELECT COUNT(*) FROM orders') == 40000\n"
            "assert scalar('SELECT SUM(total_cents) FROM orders') == %d" % calc(_F1, "SELECT SUM(total_cents) FROM orders"))),
        ("new rows are still found through the index", test(
            "db.execute(\"INSERT INTO orders(customer_id, status, created_at, total_cents) VALUES (42, 'open', '2099-01-01 00:00:00', 1)\")\n"
            f"r = rows(\"{_Q1}\")\nassert r[0][1] == '2099-01-01 00:00:00', r[:1]")),
        ("it did not index every column", test(
            "assert len(indexes('orders')) <= 3, indexes('orders')")),
    ],
    hints=[
        "EXPLAIN QUERY PLAN the page query on orders. One line shows how idx_orders_customer finds rows, another shows 'USE TEMP B-TREE FOR ORDER BY'. Why does that index not help with the order?",
        'Index entries are sorted by the indexed columns from left to right. If all matching entries already sit next to each other in created_at order, nothing is left to sort.',
        'The columns compared with = (customer_id, status) must come first so they pin down one contiguous slice; the ORDER BY column comes right after them.',
        'SQLite can walk an index backwards, so DESC needs no special declaration. Three columns are enough; indexing total_cents or every column only slows inserts.',
        'In solution.sql: CREATE INDEX idx_orders_cust_status_created ON orders(customer_id, status, created_at); then re-run the plan and check it searches on customer_id=? AND status=?.',
    ],
    solution="CREATE INDEX idx_orders_cust_status_created ON orders(customer_id, status, created_at);\n",
    shortcuts=[
        ("index on the sort column only", "CREATE INDEX i ON orders(created_at);\n"),
        ("index that stops before the sort column", "CREATE INDEX i ON orders(customer_id, status);\n"),
        ("deleting the data", "DELETE FROM orders;\n"),
    ],
    tags=["index", "query-plan", "sorting"],
    learn=["Read EXPLAIN QUERY PLAN and recognise a temporary sort",
           "Order composite index columns: equality columns first, ordering column last",
           "Prove an optimisation did not change results or data"],
    limits=["SQLite's planner differs from MySQL/PostgreSQL in cost details; the column-order rule is the same."],
)


# ---------------------------------------------------------------------------------------------------------------------
# 2. NULL semantics in four HR report views
# ---------------------------------------------------------------------------------------------------------------------
_F2 = """
CREATE TABLE employees (id INTEGER PRIMARY KEY, name TEXT NOT NULL, manager_id INTEGER, salary INTEGER NOT NULL, bonus INTEGER);
CREATE TABLE reviews (id INTEGER PRIMARY KEY, employee_id INTEGER, score INTEGER);
INSERT INTO employees VALUES
 (1,'Priya',NULL,9000,2000),(2,'Marco',1,7000,NULL),(3,'Aiko',1,7200,500),(4,'Tomas',2,5000,NULL),(5,'Lena',2,5200,300);
INSERT INTO reviews VALUES (1,2,4),(2,2,5),(3,3,3),(4,5,NULL),(5,NULL,5);
"""
_S2 = """-- Each view below has a NULL bug. Fix the four definitions (keep the view names and column names).
-- Business rules are in the instructions panel.

CREATE VIEW v_unreviewed AS
SELECT id, name FROM employees
WHERE id NOT IN (SELECT employee_id FROM reviews);

CREATE VIEW v_avg_score AS
SELECT employee_id, SUM(score) * 1.0 / COUNT(*) AS avg_score, COUNT(*) AS scored
FROM reviews
GROUP BY employee_id;

CREATE VIEW v_no_manager AS
SELECT id, name FROM employees WHERE manager_id = NULL;

CREATE VIEW v_total_comp AS
SELECT id, name, salary + bonus AS total_comp FROM employees;
"""
_R2 = """CREATE VIEW v_unreviewed AS
SELECT e.id, e.name FROM employees e
WHERE NOT EXISTS (SELECT 1 FROM reviews r WHERE r.employee_id = e.id);

CREATE VIEW v_avg_score AS
SELECT employee_id, AVG(score) AS avg_score, COUNT(score) AS scored
FROM reviews
WHERE employee_id IS NOT NULL
GROUP BY employee_id
HAVING COUNT(score) > 0;

CREATE VIEW v_no_manager AS
SELECT id, name FROM employees WHERE manager_id IS NULL;

CREATE VIEW v_total_comp AS
SELECT id, name, salary + COALESCE(bonus, 0) AS total_comp FROM employees;
"""
add(
    slug="sq-null-semantics-report-views",
    title="Four HR report views that lie when NULL shows up",
    difficulty="medium", minutes=20, xp=140,
    summary="Repair four report views whose results are wrong as soon as a column contains NULL.",
    symptom=(
        "HR dashboards disagree with payroll: nobody appears under 'not yet reviewed' since a legacy review row with no "
        "employee was loaded, 'no manager' is always empty, averages are too low, and some people have no total pay."
    ),
    instructions=(
        "solution.sql defines four views. Each one has a NULL bug. Rewrite them (same view and column names):\n\n"
        "  v_unreviewed(id, name)        employees with NO review row at all.\n"
        "  v_avg_score(employee_id, avg_score, scored)\n"
        "                                average of the scores that were actually given; `scored` counts those scores.\n"
        "                                A pending review (score NULL) is not a zero. Reviews with no employee are ignored.\n"
        "                                Employees with no given score do not appear.\n"
        "  v_no_manager(id, name)        employees without a manager.\n"
        "  v_total_comp(id, name, total_comp)\n"
        "                                salary plus bonus; a missing bonus means 0.\n\n"
        "The reviews table already contains a row with employee_id NULL and one with score NULL. The checks also insert more "
        "NULL rows after your script ran, so the views must be right for NULLs in general, not for today's data."
    ),
    files=[
        {"path": "schema.sql", "content": _F2.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": _S2, "readonly": False},
    ],
    visible=[
        ("employees without a review", test("assert rows('SELECT id FROM v_unreviewed ORDER BY id') == [(1,), (4,)], rows('SELECT id FROM v_unreviewed')")),
        ("people without a manager", test("assert rows('SELECT id FROM v_no_manager') == [(1,)], rows('SELECT id FROM v_no_manager')")),
        ("total pay with a missing bonus", test(
            "assert rows('SELECT id, total_comp FROM v_total_comp ORDER BY id') == [(1,11000),(2,7000),(3,7700),(4,5000),(5,5500)], rows('SELECT id, total_comp FROM v_total_comp ORDER BY id')")),
        ("average of given scores only", test(
            "r = rows('SELECT employee_id, avg_score, scored FROM v_avg_score ORDER BY employee_id')\n"
            "assert r == [(2, 4.5, 2), (3, 3.0, 1)], r")),
    ],
    hidden=[
        ("NULL employee_id in reviews must not hide anyone", test(
            "db.execute('INSERT INTO reviews(employee_id, score) VALUES (NULL, 1)')\n"
            "assert rows('SELECT id FROM v_unreviewed ORDER BY id') == [(1,), (4,)]")),
        ("a reviewed employee leaves the unreviewed list", test(
            "db.execute('INSERT INTO reviews(employee_id, score) VALUES (4, NULL)')\n"
            "assert rows('SELECT id FROM v_unreviewed ORDER BY id') == [(1,)]")),
        ("a new manager-less employee is listed", test(
            "db.execute(\"INSERT INTO employees(name, manager_id, salary, bonus) VALUES ('Zed', NULL, 1, NULL)\")\n"
            "assert sorted(r[1] for r in rows('SELECT id, name FROM v_no_manager')) == ['Priya', 'Zed']")),
        ("an employee with only pending reviews has no average", test(
            "r = rows('SELECT employee_id FROM v_avg_score ORDER BY employee_id')\n"
            "assert r == [(2,), (3,)], r  # employee 5 only has a NULL score")),
        ("a later score changes the average and the count", test(
            "db.execute('INSERT INTO reviews(employee_id, score) VALUES (5, 2)')\n"
            "db.execute('INSERT INTO reviews(employee_id, score) VALUES (5, NULL)')\n"
            "r = rows('SELECT avg_score, scored FROM v_avg_score WHERE employee_id = 5')\n"
            "assert r == [(2.0, 1)], r")),
        ("a NULL bonus never makes total pay NULL", test(
            "db.execute(\"INSERT INTO employees(name, manager_id, salary, bonus) VALUES ('Q', 1, 100, NULL)\")\n"
            "assert scalar('SELECT COUNT(*) FROM v_total_comp WHERE total_comp IS NULL') == 0")),
        ("views read live data (they are not snapshots)", test(
            "kinds = [r[0] for r in db.execute(\"SELECT type FROM sqlite_master WHERE name IN ('v_unreviewed','v_avg_score','v_no_manager','v_total_comp')\")]\n"
            "assert kinds == ['view'] * 4, kinds")),
    ],
    hints=[
        'All four views trip on the same idea: comparing with NULL yields unknown, and WHERE keeps only true rows. Look at the reviews rows with employee_id NULL and score NULL.',
        'v_unreviewed: one NULL in the NOT IN list makes the whole test unknown for everybody. NOT EXISTS with a correlated subquery is immune. v_no_manager needs IS NULL, not = NULL.',
        'v_total_comp: salary + NULL is NULL, so wrap bonus in COALESCE(bonus, 0).',
        'v_avg_score: COUNT(*) counts pending reviews. AVG(score) and COUNT(score) skip NULLs; also exclude employee_id IS NULL and drop groups with no given score via HAVING COUNT(score) > 0.',
        'In solution.sql keep the four view and column names and rewrite the bodies: NOT EXISTS (... r.employee_id = e.id); AVG(score), COUNT(score) with WHERE employee_id IS NOT NULL ... HAVING COUNT(score) > 0; manager_id IS NULL; salary + COALESCE(bonus, 0).',
    ],
    solution=_R2,
    shortcuts=[
        ("hard-code today's answers", "CREATE VIEW v_unreviewed AS SELECT 1 AS id, 'Priya' AS name UNION ALL SELECT 4, 'Tomas';\n"
         "CREATE VIEW v_avg_score AS SELECT 2 AS employee_id, 4.5 AS avg_score, 2 AS scored UNION ALL SELECT 3, 3.0, 1;\n"
         "CREATE VIEW v_no_manager AS SELECT 1 AS id, 'Priya' AS name;\n"
         "CREATE VIEW v_total_comp AS SELECT id, name, salary + COALESCE(bonus,0) AS total_comp FROM employees;\n"),
        ("delete the NULL rows", "DELETE FROM reviews WHERE employee_id IS NULL OR score IS NULL;\n" + _S2.replace("= NULL", "IS NULL")),
    ],
    tags=["null", "views", "three-valued-logic"],
    learn=["Predict how NULL behaves in =, NOT IN, aggregates and arithmetic",
           "Choose IS NULL, NOT EXISTS and COALESCE correctly",
           "Make a report correct for data that does not exist yet"],
    limits=["NULL semantics are standard SQL and identical in MySQL and PostgreSQL."],
)


# ---------------------------------------------------------------------------------------------------------------------
# 3. migration: orphans + duplicates -> quarantine, merge, constraints
# ---------------------------------------------------------------------------------------------------------------------
_F3 = f"""
CREATE TABLE customers (id INTEGER PRIMARY KEY, email TEXT, name TEXT);
INSERT INTO customers {seq(120)}
SELECT n, 'user' || (CASE WHEN n <= 100 THEN n ELSE n - 100 END) || '@shop.test', 'Customer ' || n FROM seq;
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER, total_cents INTEGER);
INSERT INTO orders {seq(600)}
SELECT n,
       CASE WHEN n % 16 = 0 THEN 900 + n WHEN n % 97 = 0 THEN NULL ELSE 1 + (n * 37) % 120 END,
       500 + (n * 53) % 4000
FROM seq;
"""
_ORPH3 = calc(_F3, "SELECT id FROM orders WHERE customer_id IS NULL OR customer_id NOT IN (SELECT id FROM customers) ORDER BY id")
_R3 = """PRAGMA foreign_keys = OFF;

-- 1. Keep what cannot be attached to a customer.
CREATE TABLE orders_quarantine AS
  SELECT id, customer_id, total_cents, 'customer missing' AS reason
  FROM orders
  WHERE customer_id IS NULL OR customer_id NOT IN (SELECT id FROM customers);
DELETE FROM orders WHERE id IN (SELECT id FROM orders_quarantine);

-- 2. Merge duplicate customers into the lowest id per email, repointing their orders.
UPDATE orders SET customer_id = (
  SELECT MIN(c2.id) FROM customers c2
  WHERE c2.email = (SELECT c1.email FROM customers c1 WHERE c1.id = orders.customer_id));
DELETE FROM customers WHERE id NOT IN (SELECT MIN(id) FROM customers GROUP BY email);

-- 3. Rebuild both tables with the constraints.
CREATE TABLE customers_new (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT);
INSERT INTO customers_new SELECT id, email, name FROM customers;
DROP TABLE customers;
ALTER TABLE customers_new RENAME TO customers;

CREATE TABLE orders_new (
  id INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  total_cents INTEGER NOT NULL);
INSERT INTO orders_new SELECT id, customer_id, total_cents FROM orders;
DROP TABLE orders;
ALTER TABLE orders_new RENAME TO orders;

PRAGMA foreign_keys = ON;
"""
add(
    slug="sq-migration-orphans-and-duplicates",
    title="A foreign-key migration that cannot lose a single order",
    difficulty="hard", minutes=35, xp=220,
    summary="Add the missing foreign key and unique email to a legacy schema without losing the orders that violate them.",
    symptom=(
        "The legacy shop schema has no constraints. 37 orders point at customers that do not exist (or at nobody), and 20 "
        "customers exist twice under the same email. Finance wants the constraints, and wants every cent accounted for."
    ),
    instructions=(
        "Write the migration in solution.sql. schema.sql (read-only) is the legacy database: customers(id, email, name) and "
        "orders(id, customer_id, total_cents), with no constraints.\n\n"
        "After your script:\n"
        "  1. orders.customer_id is NOT NULL and a declared FOREIGN KEY to customers(id); PRAGMA foreign_key_check is empty.\n"
        "  2. customers.email is NOT NULL and UNIQUE. Duplicate customers are merged into the one with the LOWEST id and their\n"
        "     orders are repointed to it.\n"
        "  3. Orders that belong to no customer are NOT deleted: copy them (id, customer_id, total_cents, reason) into a new table\n"
        "     orders_quarantine first, then remove them from orders.\n"
        "  4. Every other order keeps its id, its total and the same customer EMAIL it had before.\n\n"
        "SQLite cannot add a constraint to an existing table: rebuild it (create new, copy, drop old, rename). "
        "Remember that foreign keys are only enforced when PRAGMA foreign_keys is ON for the connection."
    ),
    files=[
        {"path": "schema.sql", "content": _F3.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Legacy tables customers and orders already exist (see schema.sql).\n"
            "-- Plan: quarantine orphans, merge duplicate customers, rebuild both tables with constraints.\n"), "readonly": False},
    ],
    visible=[
        ("no foreign key violations remain", test("assert rows('PRAGMA foreign_key_check') == [], rows('PRAGMA foreign_key_check')")),
        ("orders declares a foreign key to customers", test(
            "fk = rows('PRAGMA foreign_key_list(orders)')\nassert any(r[2] == 'customers' and r[3] == 'customer_id' for r in fk), fk")),
        ("orphan orders are kept in orders_quarantine", test(
            "assert 'orders_quarantine' in tables(), tables()\n"
            "assert scalar('SELECT COUNT(*) FROM orders_quarantine') == %d" % len(_ORPH3))),
    ],
    hidden=[
        ("the quarantine holds exactly the orphan orders", test(
            "got = [r[0] for r in rows('SELECT id FROM orders_quarantine ORDER BY id')]\n"
            "assert got == %r, got[:5]\n"
            "assert {'id', 'customer_id', 'total_cents', 'reason'} <= set(columns('orders_quarantine')), columns('orders_quarantine')" % [r[0] for r in _ORPH3])),
        ("no valid order was lost or changed", test(
            "o = orig()\n"
            "want = {r[0]: (r[1], r[2]) for r in o.execute('SELECT o.id, c.email, o.total_cents FROM orders o JOIN customers c ON c.id = o.customer_id')}\n"
            "got = {r[0]: (r[1], r[2]) for r in rows('SELECT o.id, c.email, o.total_cents FROM orders o JOIN customers c ON c.id = o.customer_id')}\n"
            "assert got == want, (len(got), len(want))", fixture=_F3)),
        ("money adds up across orders and quarantine", test(
            "total = scalar('SELECT SUM(total_cents) FROM orders') + scalar('SELECT SUM(total_cents) FROM orders_quarantine')\n"
            "assert total == %d, total" % calc(_F3, "SELECT SUM(total_cents) FROM orders"))),
        ("duplicate customers were merged into the lowest id", test(
            "assert scalar('SELECT COUNT(*) FROM customers') == 100\n"
            "assert sorted(r[0] for r in rows('SELECT id FROM customers')) == list(range(1, 101))")),
        ("a duplicate email is rejected", test(
            "assert raises(\"INSERT INTO customers(email, name) VALUES ('user5@shop.test', 'dup')\")")),
        ("an order for a missing customer is rejected", test(
            "db.execute('PRAGMA foreign_keys = ON')\n"
            "assert raises('INSERT INTO orders(customer_id, total_cents) VALUES (424242, 1)')\n"
            "assert raises('INSERT INTO orders(customer_id, total_cents) VALUES (NULL, 1)')")),
        ("a customer needs an email", test("assert raises(\"INSERT INTO customers(email, name) VALUES (NULL, 'x')\")")),
    ],
    hints=[
        'Measure before changing: how many orders have customer_id NULL or missing from customers, and how many customers.email values occur twice? The migration must account for both without losing money.',
        'Order of work: copy orphans to orders_quarantine and remove them, repoint orders of duplicate customers to the lowest id per email, delete the extra customers, and only then add constraints.',
        'Orphans include NULL: WHERE customer_id IS NULL OR customer_id NOT IN (SELECT id FROM customers). Quarantine needs id, customer_id, total_cents and a reason.',
        'SQLite cannot add constraints to an existing table. With PRAGMA foreign_keys = OFF, build customers_new (email TEXT NOT NULL UNIQUE) and orders_new (customer_id INTEGER NOT NULL REFERENCES customers(id)), copy, drop, rename, then turn foreign keys back ON.',
        "In solution.sql: CREATE TABLE orders_quarantine AS SELECT ..., 'customer missing' AS reason FROM orders WHERE <orphan>; DELETE those; UPDATE orders SET customer_id = (MIN id with the same email); DELETE FROM customers WHERE id NOT IN (SELECT MIN(id) FROM customers GROUP BY email); rebuild both tables; verify with PRAGMA foreign_key_check.",
    ],
    solution=_R3,
    shortcuts=[
        ("delete the orphans instead of keeping them", "DELETE FROM orders WHERE customer_id IS NULL OR customer_id NOT IN (SELECT id FROM customers);\n"),
        ("skip the constraint", _R3.replace("INTEGER NOT NULL REFERENCES customers(id)", "INTEGER").replace("TEXT NOT NULL UNIQUE", "TEXT")),
    ],
    tags=["migration", "foreign-key", "constraints", "data-quality"],
    learn=["Quarantine bad rows instead of deleting them",
           "Merge duplicates and repoint children before adding UNIQUE",
           "Rebuild a table to add constraints in SQLite and verify with foreign_key_check"],
    limits=["SQLite cannot ADD CONSTRAINT or VALIDATE one later; MySQL and PostgreSQL can, the data-repair order is the same."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 4. case-insensitive unique email
# ---------------------------------------------------------------------------------------------------------------------
_F4 = f"""
CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT);
INSERT INTO users {seq(150)}
SELECT n,
       CASE WHEN n <= 130 THEN 'user' || n || '@example.test' ELSE 'USER' || (n - 130) || '@Example.Test' END,
       'User ' || n FROM seq;
CREATE UNIQUE INDEX users_email ON users(email);
CREATE TABLE logins (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, at TEXT NOT NULL);
INSERT INTO logins {seq(900)}
SELECT n, 1 + (n * 31) % 150, datetime('2026-02-01', '+' || n || ' hours') FROM seq;
"""
_R4 = """-- Merge the accounts that differ only by letter case, keeping the lowest id and repointing logins.
UPDATE logins SET user_id = (
  SELECT MIN(u2.id) FROM users u2
  WHERE lower(u2.email) = (SELECT lower(u1.email) FROM users u1 WHERE u1.id = logins.user_id));
DELETE FROM users WHERE id NOT IN (SELECT MIN(id) FROM users GROUP BY lower(email));

-- Enforce it from now on, with an index the case-insensitive lookup can use.
DROP INDEX users_email;
CREATE UNIQUE INDEX users_email_ci ON users(lower(email));
"""
_LOOK4A = "SELECT id FROM users WHERE lower(email) = lower('USER5@EXAMPLE.TEST')"
_LOOK4B = "SELECT id FROM users WHERE email = 'USER5@EXAMPLE.TEST' COLLATE NOCASE"
add(
    slug="sq-case-insensitive-unique-email",
    title="Two accounts, one person: emails that differ only by case",
    difficulty="medium", minutes=25, xp=170,
    summary="Merge accounts whose emails differ by letter case and make the database refuse new ones, with a fast lookup.",
    symptom=(
        "Support found 20 customers with two accounts: 'user7@example.test' and 'USER7@Example.Test'. The UNIQUE index on "
        "email treats them as different strings, and login history is split across the pair."
    ),
    instructions=(
        "schema.sql (read-only) holds users(id, email, name) with a case-sensitive UNIQUE index, and logins(id, user_id, at).\n\n"
        "In solution.sql:\n"
        "  1. Merge each pair of accounts whose emails are equal ignoring case into the one with the LOWEST id. No login may be\n"
        "     lost: every login must end up on a user that still exists.\n"
        "  2. Make the database itself reject a new email that equals an existing one ignoring case.\n"
        "  3. Looking a user up ignoring case must be answered from an index. The checks try both common forms:\n"
        f"       {_LOOK4A}\n"
        f"       {_LOOK4B}\n"
        "     at least one of them must search an index, and both must return the right user."
    ),
    files=[
        {"path": "schema.sql", "content": _F4.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- users and logins already exist (see schema.sql).\n", "readonly": False},
    ],
    visible=[
        ("duplicate accounts are merged", test("assert scalar('SELECT COUNT(*) FROM users') == 130, scalar('SELECT COUNT(*) FROM users')")),
        ("a case variant of an existing email is rejected", test(
            "assert raises(\"INSERT INTO users(email, name) VALUES ('User5@EXAMPLE.test', 'x')\")")),
    ],
    hidden=[
        ("survivors are the lowest ids", test("assert sorted(r[0] for r in rows('SELECT id FROM users')) == list(range(1, 131))")),
        ("no login was lost and none points at a deleted user", test(
            "assert scalar('SELECT COUNT(*) FROM logins') == 900\n"
            "assert scalar('SELECT COUNT(*) FROM logins WHERE user_id NOT IN (SELECT id FROM users)') == 0")),
        ("a merged account keeps its logins", test(
            "o = orig()\n"
            "want = o.execute(\"SELECT COUNT(*) FROM logins WHERE user_id IN (SELECT id FROM users WHERE lower(email) = 'user5@example.test')\").fetchone()[0]\n"
            "got = scalar('SELECT COUNT(*) FROM logins WHERE user_id = 5')\n"
            "assert got == want and got > 0, (got, want)", fixture=_F4)),
        ("a genuinely new email is accepted in any case", test(
            "db.execute(\"INSERT INTO users(email, name) VALUES ('Brand.New@Example.test', 'n')\")\n"
            "assert scalar('SELECT COUNT(*) FROM users') == 131")),
        ("a case-insensitive lookup returns the right user", test(
            f"assert rows(\"{_LOOK4A}\") == [(5,)] and rows(\"{_LOOK4B}\") == [(5,)], (rows(\"{_LOOK4A}\"), rows(\"{_LOOK4B}\"))")),
        ("the lookup is answered from an index", test(
            f"pa, pb = plan(\"{_LOOK4A}\"), plan(\"{_LOOK4B}\")\n"
            "ok = lambda p: 'USING' in p and 'INDEX' in p and 'SCAN' not in p\n"
            "assert ok(pa) or ok(pb), (pa, pb)")),
        ("users are not dropped and rebuilt without data", test("assert columns('users') == ['id', 'email', 'name']")),
    ],
    hints=[
        "users_email is UNIQUE, yet 'user7@example.test' and 'USER7@Example.Test' both exist. What does SQLite compare when it checks that index? Group users by lower(email) to see the affected pairs.",
        "Three jobs, in this order: move each pair's logins to the lower id, delete the other account, then enforce case-insensitive uniqueness. Deleting first leaves logins pointing at nobody.",
        "Repoint with a correlated UPDATE on logins.user_id: the MIN(users.id) whose lower(email) equals the lower(email) of the login's current user.",
        'Replace users_email with a unique index on lower(email) (or on email COLLATE NOCASE). An expression index is only used when the query repeats the expression: WHERE lower(email) = lower(?).',
        'In solution.sql: UPDATE logins SET user_id = (...MIN(id) by lower(email)...); DELETE FROM users WHERE id NOT IN (SELECT MIN(id) FROM users GROUP BY lower(email)); DROP INDEX users_email; CREATE UNIQUE INDEX users_email_ci ON users(lower(email));',
    ],
    solution=_R4,
    shortcuts=[
        ("only merge, no constraint", _R4.split("-- Enforce")[0]),
        ("only constrain, keep duplicates", "DROP INDEX users_email;\nCREATE UNIQUE INDEX users_email_ci ON users(lower(email));\n"),
    ],
    tags=["collation", "unique", "dedupe", "expression-index"],
    learn=["Merge duplicates and repoint dependents safely",
           "Enforce case-insensitive uniqueness with an expression or NOCASE index",
           "Make the lookup match the index so it is not a scan"],
    limits=["MySQL's default collations are already case-insensitive and PostgreSQL's are not; here you make the rule explicit "
            "in the schema, which is correct on every engine."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 5. lost update -> optimistic locking enforced by the engine
# ---------------------------------------------------------------------------------------------------------------------
_F5 = """
CREATE TABLE accounts (
  id INTEGER PRIMARY KEY,
  owner TEXT NOT NULL,
  balance_cents INTEGER NOT NULL,
  version INTEGER NOT NULL DEFAULT 1
);
INSERT INTO accounts(id, owner, balance_cents) VALUES (1, 'north', 10000), (2, 'south', 5000), (3, 'east', 750);
"""
_R5 = """CREATE TRIGGER accounts_guard BEFORE UPDATE ON accounts
BEGIN
  SELECT RAISE(ABORT, 'stale or missing version: write version = version you read + 1')
  WHERE NEW.version <> OLD.version + 1;
  SELECT RAISE(ABORT, 'insufficient funds') WHERE NEW.balance_cents < 0;
END;
"""
add(
    slug="sq-lost-update-version-guard",
    title="Two tellers, one balance: the lost update",
    difficulty="hard", minutes=30, xp=200,
    summary="Make concurrent read-modify-write updates safe by enforcing a version check inside the database.",
    symptom=(
        "Two tellers opened account 1 at the same time, both saw 10,000, both saved a new balance. The second save silently "
        "overwrote the first: a withdrawal vanished."
    ),
    instructions=(
        "Every writer follows the same protocol: read (balance, version), compute the new balance, then\n\n"
        "    UPDATE accounts SET balance_cents = :new, version = :version_read + 1 WHERE id = :id;\n\n"
        "Today nothing checks that the row is still at the version the writer read, so the later of two concurrent writers wins "
        "and the earlier write is lost. You cannot rely on every application to be careful: enforce it in the database with a "
        "trigger in solution.sql.\n\n"
        "Rules for an UPDATE of accounts:\n"
        "  - it must carry version = (current version) + 1; anything else (a stale version, no version bump, skipping ahead) "
        "is rejected with an error and changes nothing;\n"
        "  - a balance below zero is rejected;\n"
        "  - inserts, and writers that follow the protocol, keep working, on every account independently."
    ),
    files=[
        {"path": "schema.sql", "content": _F5.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- accounts exists (see schema.sql). Add the guard.\n", "readonly": False},
    ],
    visible=[
        ("a writer that follows the protocol succeeds", test(
            "db.execute('UPDATE accounts SET balance_cents = 9000, version = 2 WHERE id = 1')\n"
            "assert rows('SELECT balance_cents, version FROM accounts WHERE id = 1') == [(9000, 2)]")),
        ("a stale writer is rejected and the first write survives", test(
            "# both tellers read version 1\n"
            "db.execute('UPDATE accounts SET balance_cents = 9000, version = 2 WHERE id = 1')   # teller A\n"
            "assert raises('UPDATE accounts SET balance_cents = 8500, version = 2 WHERE id = 1')  # teller B, stale\n"
            "assert rows('SELECT balance_cents, version FROM accounts WHERE id = 1') == [(9000, 2)]")),
    ],
    hidden=[
        ("a rejected writer can re-read and retry", test(
            "db.execute('UPDATE accounts SET balance_cents = 9000, version = 2 WHERE id = 1')\n"
            "assert raises('UPDATE accounts SET balance_cents = 8500, version = 2 WHERE id = 1')\n"
            "v = scalar('SELECT version FROM accounts WHERE id = 1')\n"
            "db.execute('UPDATE accounts SET balance_cents = 8500, version = ? WHERE id = 1', (v + 1,))\n"
            "assert rows('SELECT balance_cents, version FROM accounts WHERE id = 1') == [(8500, 3)]")),
        ("a writer that forgets the version is rejected", test(
            "assert raises('UPDATE accounts SET balance_cents = balance_cents - 10 WHERE id = 1')\n"
            "assert scalar('SELECT balance_cents FROM accounts WHERE id = 1') == 10000")),
        ("skipping versions ahead is rejected", test("assert raises('UPDATE accounts SET balance_cents = 1, version = 5 WHERE id = 1')")),
        ("overdrafts are rejected even with the right version", test(
            "assert raises('UPDATE accounts SET balance_cents = -1, version = 2 WHERE id = 3')\n"
            "assert rows('SELECT balance_cents, version FROM accounts WHERE id = 3') == [(750, 1)]")),
        ("accounts are independent", test(
            "db.execute('UPDATE accounts SET balance_cents = 4000, version = 2 WHERE id = 2')\n"
            "db.execute('UPDATE accounts SET balance_cents = 9500, version = 2 WHERE id = 1')\n"
            "assert scalar('SELECT SUM(version) FROM accounts') == 2 + 2 + 1")),
        ("new accounts can still be opened and then updated", test(
            "db.execute(\"INSERT INTO accounts(owner, balance_cents) VALUES ('west', 100)\")\n"
            "assert scalar(\"SELECT version FROM accounts WHERE owner = 'west'\") == 1\n"
            "db.execute(\"UPDATE accounts SET balance_cents = 50, version = 2 WHERE owner = 'west'\")\n"
            "assert scalar(\"SELECT balance_cents FROM accounts WHERE owner = 'west'\") == 50")),
        ("the data itself was not altered by the fix", test(
            "assert rows('SELECT id, balance_cents, version FROM accounts ORDER BY id') == [(1, 10000, 1), (2, 5000, 1), (3, 750, 1)]")),
    ],
    hints=[
        "Replay it: both tellers read account 1 at version 1. After A saves version 2, B saves a balance computed from the old row. What in B's UPDATE reveals that it is stale?",
        'A writer that follows the protocol always sends version = current version + 1. A stale one sends a number the row has already reached. The database can compare NEW.version with OLD.version itself.',
        "A BEFORE UPDATE trigger on accounts may run SELECT RAISE(ABORT, 'message') WHERE <condition>, which cancels the statement and leaves the row unchanged.",
        'Two conditions: NEW.version <> OLD.version + 1 (covers stale, missing bump and skipping ahead) and NEW.balance_cents < 0.',
        "In solution.sql: CREATE TRIGGER accounts_guard BEFORE UPDATE ON accounts BEGIN SELECT RAISE(ABORT, 'stale version') WHERE NEW.version <> OLD.version + 1; SELECT RAISE(ABORT, 'insufficient funds') WHERE NEW.balance_cents < 0; END;",
    ],
    solution=_R5,
    shortcuts=[
        ("a trigger that rejects every update", "CREATE TRIGGER t BEFORE UPDATE ON accounts BEGIN SELECT RAISE(ABORT, 'no'); END;\n"),
        ("only the overdraft check", "CREATE TRIGGER t BEFORE UPDATE ON accounts BEGIN SELECT RAISE(ABORT, 'x') WHERE NEW.balance_cents < 0; END;\n"),
    ],
    tags=["transactions", "concurrency", "lost-update", "triggers"],
    learn=["Recognise the lost-update anomaly in a read-modify-write cycle",
           "Enforce optimistic locking in the database instead of trusting clients",
           "Use RAISE(ABORT) so a rejected statement leaves no partial effect"],
    limits=["SQLite serialises writers, so the race is replayed deterministically by interleaving statements in the test. "
            "MySQL and PostgreSQL would also offer SELECT ... FOR UPDATE and isolation levels."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 6. bloat after a purge: VACUUM + statistics gathered AFTER the delete
# ---------------------------------------------------------------------------------------------------------------------
_F6 = f"""
CREATE TABLE events (id INTEGER PRIMARY KEY, day TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL);
INSERT INTO events {seq(30000)}
SELECT n, date('2026-01-01', '+' || (n % 150) || ' days'),
       CASE n % 4 WHEN 0 THEN 'click' WHEN 1 THEN 'view' WHEN 2 THEN 'scroll' ELSE 'buy' END,
       printf('%080d', n) FROM seq;
CREATE INDEX idx_events_day ON events(day);
"""
_PAGES6 = calc(_F6, "PRAGMA page_count")
_KEPT6 = calc(_F6, "SELECT COUNT(*) FROM events WHERE day >= '2026-05-01'")
_R6 = """-- Retention job: purge everything before May.
DELETE FROM events WHERE day < '2026-05-01';
-- Give the pages back to the file, then let the planner see the real size.
VACUUM;
ANALYZE;
"""
add(
    slug="sq-purge-vacuum-analyze",
    title="The purge ran, the file did not shrink, the planner is lying",
    difficulty="medium", minutes=20, xp=150,
    summary="After a bulk delete, return the free pages to the file and refresh statistics so they describe the rows that remain.",
    symptom=(
        "Ops purged 80% of the events table, yet the database file is the same size and the free-page count is huge. "
        "The planner statistics still describe 30,000 rows."
    ),
    instructions=(
        "schema.sql builds events (30,000 rows) and an index on day. solution.sql starts with the retention job, which stays:\n\n"
        "    DELETE FROM events WHERE day < '2026-05-01';\n\n"
        "Finish the job so that, after your script:\n"
        "  - the free list is empty (PRAGMA freelist_count = 0) and the database uses less than 40% of the pages it had before "
        "the purge (PRAGMA page_count);\n"
        "  - sqlite_stat1 has statistics for events and its row estimate equals the rows that REMAIN, not the rows before the purge;\n"
        "  - the surviving rows and the index are untouched.\n\n"
        "Use Run to look at PRAGMA freelist_count and PRAGMA page_count before and after."
    ),
    files=[
        {"path": "schema.sql", "content": _F6.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Retention job (keep this statement):\n"
            "DELETE FROM events WHERE day < '2026-05-01';\n\n"
            "-- Now reclaim the space and refresh the statistics.\n"), "readonly": False},
    ],
    visible=[
        ("the free list is empty", test("assert scalar('PRAGMA freelist_count') == 0, scalar('PRAGMA freelist_count')")),
        ("statistics exist for events", test(
            "assert scalar(\"SELECT COUNT(*) FROM sqlite_stat1 WHERE tbl = 'events'\") >= 1, 'run ANALYZE'")),
    ],
    hidden=[
        ("the file really shrank", test(
            f"assert scalar('PRAGMA page_count') < {_PAGES6} * 0.4, (scalar('PRAGMA page_count'), {_PAGES6})")),
        ("statistics describe the remaining rows", test(
            "stat = scalar(\"SELECT stat FROM sqlite_stat1 WHERE tbl = 'events' AND idx = 'idx_events_day'\")\n"
            f"assert stat and int(stat.split()[0]) == {_KEPT6}, stat")),
        ("only the old rows were purged", test(f"assert scalar('SELECT COUNT(*) FROM events') == {_KEPT6}\n"
                                               "assert scalar(\"SELECT MIN(day) FROM events\") >= '2026-05-01'")),
        ("the index survived", test("assert 'idx_events_day' in indexes('events'), indexes('events')")),
        ("the surviving data is intact", test(
            "o = orig()\n"
            "want = o.execute(\"SELECT COUNT(*), SUM(id), MIN(payload) FROM events WHERE day >= '2026-05-01'\").fetchone()\n"
            "got = db.execute('SELECT COUNT(*), SUM(id), MIN(payload) FROM events').fetchone()\n"
            "assert got == want, (got, want)", fixture=_F6)),
    ],
    hints=[
        "After the DELETE on events, run PRAGMA freelist_count and PRAGMA page_count. Where did the deleted rows' space go, and what still believes there are 30,000 rows?",
        'Deleting only marks pages as free inside the file, and it does not update planner statistics. Each needs its own maintenance command after the purge.',
        'VACUUM rebuilds the file without the free pages. It cannot run inside a transaction, so do not wrap the script in BEGIN ... COMMIT.',
        'ANALYZE writes sqlite_stat1; its first number for idx_events_day is the row estimate. It must run after the DELETE, or it records the old size.',
        "In solution.sql keep DELETE FROM events WHERE day < '2026-05-01'; and add VACUUM; then ANALYZE; below it.",
    ],
    solution=_R6,
    shortcuts=[
        ("vacuum without analyze", "DELETE FROM events WHERE day < '2026-05-01';\nVACUUM;\n"),
        ("analyze before the purge", "ANALYZE;\nDELETE FROM events WHERE day < '2026-05-01';\nVACUUM;\n"),
        ("recreate the table empty", "DROP TABLE events;\nCREATE TABLE events (id INTEGER PRIMARY KEY, day TEXT, kind TEXT, payload TEXT);\nVACUUM;\nANALYZE;\n"),
    ],
    tags=["vacuum", "analyze", "statistics", "storage"],
    learn=["Explain why a delete does not shrink the file",
           "Use VACUUM and ANALYZE in the right order",
           "Read freelist_count, page_count and sqlite_stat1"],
    limits=["VACUUM/ANALYZE are SQLite commands; PostgreSQL's VACUUM and ANALYZE and MySQL's OPTIMIZE/ANALYZE TABLE solve the same problem differently."],
)


# ---------------------------------------------------------------------------------------------------------------------
# 7. least privilege through views, enforced by SQLite's authorizer
# ---------------------------------------------------------------------------------------------------------------------
_F7 = f"""
CREATE TABLE patients (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, ssn TEXT NOT NULL, dob TEXT NOT NULL, ward TEXT NOT NULL, diagnosis TEXT NOT NULL);
INSERT INTO patients {seq(60)}
SELECT n, 'Patient ' || n, printf('%03d-%02d-%04d', n, n % 100, n * 7),
       date('1950-01-01', '+' || (n * 97) || ' days'),
       CASE WHEN n <= 12 THEN 'A' WHEN n <= 21 THEN 'B' WHEN n <= 25 THEN 'C' WHEN n <= 30 THEN 'D' WHEN n <= 33 THEN 'E' ELSE 'F' END,
       CASE n % 3 WHEN 0 THEN 'fracture' WHEN 1 THEN 'asthma' ELSE 'diabetes' END FROM seq;
"""
_R7 = """CREATE VIEW v_ward_census AS
SELECT ward, COUNT(*) AS patients FROM patients GROUP BY ward HAVING COUNT(*) >= 5;

CREATE VIEW v_patient_directory AS
SELECT id, name, ward FROM patients;
"""
_AUTH7 = (
    "ALLOWED = {'v_ward_census', 'v_patient_directory'}\n"
    "def reporting_role(action, a1, a2, a3, a4):\n"
    "    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION):\n"
    "        return sqlite3.SQLITE_OK\n"
    "    if action == sqlite3.SQLITE_READ:\n"
    "        if a1 in ALLOWED and a4 is None:      # the view's own columns\n"
    "            return sqlite3.SQLITE_OK\n"
    "        if a4 in ALLOWED:                     # base-table reads done on behalf of an allowed view\n"
    "            return sqlite3.SQLITE_OK\n"
    "    return sqlite3.SQLITE_DENY\n"
    "def as_reporting(sql):\n"
    "    db.set_authorizer(reporting_role)\n"
    "    try:\n"
    "        return db.execute(sql).fetchall()\n"
    "    finally:\n"
    "        db.set_authorizer(None)\n"
    "def denied(sql):\n"
    "    try:\n"
    "        as_reporting(sql)\n"
    "    except sqlite3.DatabaseError as e:\n"
    "        return 'not authorized' in str(e) or 'prohibited' in str(e)\n"
    "    return False\n"
)
add(
    slug="sq-least-privilege-reporting-views",
    title="The reporting app can read Social Security numbers",
    difficulty="medium", minutes=25, xp=170,
    summary="Give the reporting role exactly two views and nothing else, so PII cannot be read even by mistake.",
    symptom=(
        "The reporting dashboard connects with a login that can read the whole patients table, including ssn, dob and "
        "diagnosis. A security review rejects that."
    ),
    instructions=(
        "The reporting application may only read two views that you create in solution.sql:\n\n"
        "  v_ward_census(ward, patients)      the number of patients per ward, but ONLY wards with 5 or more patients "
        "(small groups could identify people).\n"
        "  v_patient_directory(id, name, ward) exactly these three columns.\n\n"
        "The checks run queries as the reporting role: SQLite's authorizer allows SELECT on those two views only and denies "
        "every other read, every write and every schema change. Reading patients directly must therefore fail, and the views "
        "must work. The base table keeps all its columns: the clinical team still needs them.\n\n"
        "(In MySQL and PostgreSQL you would GRANT SELECT on the views to the role; here the engine's authorizer plays the role of the grants.)"
    ),
    files=[
        {"path": "schema.sql", "content": _F7.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- patients exists (see schema.sql). Create the two views.\n", "readonly": False},
    ],
    visible=[
        ("the census view hides small wards", test(_AUTH7 +
            "r = as_reporting('SELECT ward, patients FROM v_ward_census ORDER BY ward')\n"
            "assert r == [('A', 12), ('B', 9), ('D', 5), ('F', 27)], r")),
        ("the directory exposes only id, name and ward", test(
            "assert columns('v_patient_directory') == ['id', 'name', 'ward'], columns('v_patient_directory')")),
    ],
    hidden=[
        ("the reporting role cannot read the base table", test(_AUTH7 +
            "assert denied('SELECT ssn FROM patients')\nassert denied('SELECT * FROM patients')\nassert denied('SELECT diagnosis FROM patients')")),
        ("the role cannot write or change the schema", test(_AUTH7 +
            "assert denied(\"INSERT INTO patients VALUES (999,'x','x','x','A','x')\")\n"
            "assert denied('DROP VIEW v_ward_census')\nassert denied('CREATE VIEW sneaky AS SELECT ssn FROM patients')")),
        ("the directory lists every patient", test(_AUTH7 +
            "r = as_reporting('SELECT id, name, ward FROM v_patient_directory ORDER BY id')\n"
            "assert len(r) == 60 and r[0] == (1, 'Patient 1', 'A'), r[:2]")),
        ("a small ward appears once it reaches 5 patients", test(_AUTH7 +
            "db.execute(\"INSERT INTO patients(name, ssn, dob, ward, diagnosis) VALUES ('n1','1','1','E','x'), ('n2','2','2','E','x')\")\n"
            "r = as_reporting(\"SELECT patients FROM v_ward_census WHERE ward = 'E'\")\n"
            "assert r == [(5,)], r")),
        ("sensitive columns are not reachable through the views", test(
            "for v in ('v_ward_census', 'v_patient_directory'):\n"
            "    assert not ({'ssn', 'dob', 'diagnosis'} & set(columns(v))), (v, columns(v))")),
        ("the clinical table is untouched", test(
            "assert columns('patients') == ['id', 'name', 'ssn', 'dob', 'ward', 'diagnosis']\n"
            "assert scalar('SELECT COUNT(*) FROM patients') == 60")),
    ],
    hints=[
        'The dashboard needs a head-count per ward and a name directory. Which columns of patients does neither of those need?',
        'A view exposes only what it selects, so the reporting role can be allowed the views and nothing else. The base table stays as it is for the clinical team.',
        'v_patient_directory must list id, name, ward by name: SELECT * would publish ssn, dob and diagnosis, and any column added later.',
        'A ward with one or two patients identifies them. The census has to filter small groups inside the view, and a condition on COUNT(*) belongs in HAVING, not WHERE.',
        'In solution.sql: CREATE VIEW v_ward_census AS SELECT ward, COUNT(*) AS patients FROM patients GROUP BY ward HAVING COUNT(*) >= 5; CREATE VIEW v_patient_directory AS SELECT id, name, ward FROM patients;',
    ],
    solution=_R7,
    shortcuts=[
        ("census without the small-group filter", _R7.replace(" HAVING COUNT(*) >= 5", "")),
        ("directory with every column", _R7.replace("SELECT id, name, ward FROM patients;", "SELECT * FROM patients;")),
    ],
    tags=["security", "least-privilege", "views", "authorizer"],
    learn=["Apply least privilege with views that select explicit columns and rows",
           "Suppress small groups in the data layer",
           "Prove access control by running queries as the restricted role"],
    limits=["SQLite has no users or GRANT. The test installs SQLite's authorizer to play the restricted role; the MySQL/PostgreSQL privilege "
            "model (roles, GRANT SELECT ON view) is not executed."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 8. restore a logical backup without dropping rows, duplicating audit rows or reusing ids
# ---------------------------------------------------------------------------------------------------------------------
_CUST8 = ",\n".join(f"  ({i}, 'Customer {i}', 'c{i}@mail.test')" for i in range(1, 9))
_ORD8 = ",\n".join(f"  ({i * 3 + (i % 2)}, {1 + (i * 5) % 8}, {1500 + i * 317})" for i in range(1, 13))
_BACKUP8 = f"""-- logical backup taken 2026-06-01 from the live shop (orders ids went up to 40, then rows were deleted)
PRAGMA foreign_keys = ON;

CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE);
CREATE TABLE orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  total_cents INTEGER NOT NULL);
CREATE TABLE audit_log (id INTEGER PRIMARY KEY, event TEXT NOT NULL, order_id INTEGER, at TEXT NOT NULL);
CREATE TRIGGER trg_orders_audit AFTER INSERT ON orders
BEGIN
  INSERT INTO audit_log(event, order_id, at) VALUES ('created', NEW.id, datetime('now'));
END;

INSERT INTO orders (id, customer_id, total_cents) VALUES
{_ORD8};

INSERT INTO customers (id, name, email) VALUES
{_CUST8};

INSERT INTO audit_log (id, event, order_id, at) VALUES
  (1, 'created', 4, '2026-03-02 10:00:00'),
  (2, 'cancelled', 4, '2026-03-05 09:30:00'),
  (3, 'created', 40, '2026-05-30 17:45:00');
"""
_R8 = _BACKUP8.replace("PRAGMA foreign_keys = ON;\n", "PRAGMA foreign_keys = OFF;\n", 1)
# reference: customers first, trigger after the data, sequence restored
_R8 = f"""PRAGMA foreign_keys = ON;

CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE);
CREATE TABLE orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  total_cents INTEGER NOT NULL);
CREATE TABLE audit_log (id INTEGER PRIMARY KEY, event TEXT NOT NULL, order_id INTEGER, at TEXT NOT NULL);

INSERT INTO customers (id, name, email) VALUES
{_CUST8};

INSERT INTO orders (id, customer_id, total_cents) VALUES
{_ORD8};

INSERT INTO audit_log (id, event, order_id, at) VALUES
  (1, 'created', 4, '2026-03-02 10:00:00'),
  (2, 'cancelled', 4, '2026-03-05 09:30:00'),
  (3, 'created', 40, '2026-05-30 17:45:00');

-- the live database had handed out ids up to 40: never reuse them
UPDATE sqlite_sequence SET seq = 40 WHERE name = 'orders';

-- the trigger goes in LAST so loading history does not write new audit rows
CREATE TRIGGER trg_orders_audit AFTER INSERT ON orders
BEGIN
  INSERT INTO audit_log(event, order_id, at) VALUES ('created', NEW.id, datetime('now'));
END;
"""
_ORDERS_TOTAL8 = sum(1500 + i * 317 for i in range(1, 13))
add(
    slug="sq-restore-logical-backup",
    title="Restoring last night's backup makes a mess of the audit trail",
    difficulty="hard", minutes=30, xp=210,
    summary="Repair a logical backup script so it restores every row, keeps the audit log exact and never reuses an order id.",
    symptom=(
        "The restore script stops with 'FOREIGN KEY constraint failed'. When someone forced it through, the audit log "
        "gained 12 phantom 'created' entries and the next new order reused the id of a deleted one."
    ),
    instructions=(
        "solution.sql contains the logical backup (schema, trigger and data). Restoring it must produce the database exactly as "
        "it was when the backup was taken:\n\n"
        "  - the script runs to the end with PRAGMA foreign_keys = ON at the start and keeps every foreign key declared;\n"
        "  - 8 customers, 12 orders and EXACTLY the 3 audit rows of the backup (loading history must not create new audit rows);\n"
        "  - the audit trigger exists afterwards and works: a new order writes one 'created' row;\n"
        "  - orders is AUTOINCREMENT and ids went up to 40 in the live system: the next new order must get id 41, not 13.\n\n"
        "Do not change the data, do not remove constraints, and do not delete rows to make the load succeed. "
        "Use Run to see which statement fails first."
    ),
    files=[{"path": "solution.sql", "content": _BACKUP8, "readonly": False}],
    visible=[
        ("the restore loads without error", test("assert scalar('SELECT COUNT(*) FROM orders') == 12, scalar('SELECT COUNT(*) FROM orders')")),
        ("customers, orders and audit rows are all restored", test(
            "assert scalar('SELECT COUNT(*) FROM customers') == 8\n"
            "assert scalar('SELECT COUNT(*) FROM audit_log') == 3, scalar('SELECT COUNT(*) FROM audit_log')")),
    ],
    hidden=[
        ("the audit log is exactly the backed-up history", test(
            "r = rows('SELECT id, event, order_id FROM audit_log ORDER BY id')\n"
            "assert r == [(1, 'created', 4), (2, 'cancelled', 4), (3, 'created', 40)], r")),
        ("the next order id is 41", test(
            "db.execute('INSERT INTO orders(customer_id, total_cents) VALUES (1, 100)')\n"
            "assert scalar('SELECT MAX(id) FROM orders') == 41, rows('SELECT id FROM orders ORDER BY id DESC LIMIT 2')")),
        ("the audit trigger works after the restore", test(
            "db.execute('INSERT INTO orders(customer_id, total_cents) VALUES (2, 100)')\n"
            "assert scalar('SELECT COUNT(*) FROM audit_log') == 4\n"
            "assert scalar(\"SELECT COUNT(*) FROM audit_log WHERE event = 'created' AND order_id = 41\") == 1")),
        ("every order total is intact", test(f"assert scalar('SELECT SUM(total_cents) FROM orders') == {_ORDERS_TOTAL8}")),
        ("the foreign key and unique constraints are still declared", test(
            "fk = rows('PRAGMA foreign_key_list(orders)')\n"
            "assert any(r[2] == 'customers' for r in fk), fk\n"
            "assert raises(\"INSERT INTO customers(name, email) VALUES ('x', 'c1@mail.test')\")")),
        ("no orphan rows", test("assert rows('PRAGMA foreign_key_check') == []")),
        ("a new order for a missing customer is rejected", test(
            "db.execute('PRAGMA foreign_keys = ON')\nassert raises('INSERT INTO orders(customer_id, total_cents) VALUES (999, 1)')")),
    ],
    hints=[
        'Run the dump as it is and note the first statement that fails. Which table is being loaded, and which row does its foreign key need to exist already?',
        'Three restore problems hide in the statement order: parents must load before children, a trigger created early fires on restored rows, and AUTOINCREMENT forgets ids that were deleted.',
        "Move the customers INSERT above the orders INSERT, and move CREATE TRIGGER trg_orders_audit below all data so loading does not add 'created' rows to audit_log.",
        "The last id handed out lives in sqlite_sequence. After loading, ids go to 36, but the live system had reached 40, so that row for 'orders' has to be raised.",
        "In solution.sql order it: tables, customers, orders, audit_log, UPDATE sqlite_sequence SET seq = 40 WHERE name = 'orders'; and the trigger last. Keep PRAGMA foreign_keys = ON and every constraint.",
    ],
    solution=_R8,
    shortcuts=[
        ("turn foreign keys off and drop the declaration", _BACKUP8.replace("PRAGMA foreign_keys = ON;", "").replace(" REFERENCES customers(id)", "")),
        ("skip the orders that fail", _R8.replace("INSERT INTO orders (id", "INSERT OR IGNORE INTO orders (id").replace("UPDATE sqlite_sequence SET seq = 40 WHERE name = 'orders';", "")),
    ],
    tags=["backup", "restore", "triggers", "autoincrement", "foreign-key"],
    learn=["Order a logical restore by dependency",
           "Keep triggers from rewriting history while loading it",
           "Restore AUTOINCREMENT counters so ids are never reused"],
    limits=["A SQL-text dump on SQLite; mysqldump/pg_dump differ in syntax (SET FOREIGN_KEY_CHECKS, session_replication_role) but "
            "the three failure modes are the same."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 9. top-N per group as ONE set-based view
# ---------------------------------------------------------------------------------------------------------------------
_F9 = f"""
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
INSERT INTO customers {seq(40)} SELECT n, 'Customer ' || n FROM seq;
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, total_cents INTEGER NOT NULL);
INSERT INTO orders {seq(400)}
SELECT n, 1 + (n * 17) % 38, 1000 + ((n * 37) % 20) * 100 FROM seq;
"""
_R9 = """CREATE VIEW top_orders AS
SELECT customer_id, rank_in_customer, order_id, total_cents FROM (
  SELECT customer_id, id AS order_id, total_cents,
         ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY total_cents DESC, id ASC) AS rank_in_customer
  FROM orders)
WHERE rank_in_customer <= 3;
"""
add(
    slug="sq-top-orders-per-customer-window",
    title="The dashboard asks the database 40 questions to show 3 orders each",
    difficulty="medium", minutes=20, xp=150,
    summary="Replace a per-customer loop with one view that returns each customer's three biggest orders, ties broken deterministically.",
    symptom=(
        "The account page loops over customers and runs 'top 3 orders' once for each (an N+1 pattern). The attempt to fold it into one "
        "query returned the top 3 orders of the whole table."
    ),
    instructions=(
        "Replace the view top_orders in solution.sql. It must return, for every customer, that customer's 3 largest orders:\n\n"
        "  top_orders(customer_id, rank_in_customer, order_id, total_cents)\n\n"
        "rank_in_customer is 1, 2, 3 with no gaps. Ties on total_cents are broken by the lower order id first, so a customer never "
        "gets more than 3 rows. A customer with fewer than 3 orders gets what they have; one with none gets no rows. "
        "The query must be a single set-based statement (no correlated per-customer subquery in the plan)."
    ),
    files=[
        {"path": "schema.sql", "content": _F9.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: this is the top 3 of the WHOLE table, not of each customer.\n"
            "CREATE VIEW top_orders AS\n"
            "SELECT customer_id, 1 AS rank_in_customer, id AS order_id, total_cents\n"
            "FROM orders ORDER BY total_cents DESC LIMIT 3;\n"), "readonly": False},
    ],
    visible=[
        ("every customer with orders gets rows", test(
            "assert scalar('SELECT COUNT(DISTINCT customer_id) FROM top_orders') == scalar('SELECT COUNT(DISTINCT customer_id) FROM orders')")),
        ("at most three rows per customer, ranked 1..3", test(
            "assert scalar('SELECT MAX(c) FROM (SELECT COUNT(*) c FROM top_orders GROUP BY customer_id)') == 3\n"
            "assert sorted(set(r[0] for r in rows('SELECT rank_in_customer FROM top_orders'))) == [1, 2, 3]")),
    ],
    hidden=[
        ("the rows are the real top three, ties by lower id", test(
            "want = []\n"
            "for (cid,) in rows('SELECT DISTINCT customer_id FROM orders ORDER BY 1'):\n"
            "    best = rows('SELECT id, total_cents FROM orders WHERE customer_id = ? ORDER BY total_cents DESC, id ASC LIMIT 3', (cid,))\n"
            "    want += [(cid, i + 1, oid, t) for i, (oid, t) in enumerate(best)]\n"
            "got = rows('SELECT customer_id, rank_in_customer, order_id, total_cents FROM top_orders ORDER BY customer_id, rank_in_customer')\n"
            "assert got == want, (got[:4], want[:4])")),
        ("ties never produce a fourth row", test(
            "db.execute(\"INSERT INTO customers VALUES (600, 'ties')\")\n"
            "for _ in range(6):\n"
            "    db.execute('INSERT INTO orders(customer_id, total_cents) VALUES (600, 5000)')\n"
            "r = rows('SELECT rank_in_customer, total_cents FROM top_orders WHERE customer_id = 600 ORDER BY rank_in_customer')\n"
            "ids = [x[0] for x in rows('SELECT order_id FROM top_orders WHERE customer_id = 600 ORDER BY rank_in_customer')]\n"
            "lowest = [x[0] for x in rows('SELECT id FROM orders WHERE customer_id = 600 ORDER BY id LIMIT 3')]\n"
            "assert len(r) == 3 and ids == lowest, (r, ids, lowest)")),
        ("a customer with one order gets one row", test(
            "db.execute(\"INSERT INTO customers VALUES (500, 'solo')\")\n"
            "db.execute('INSERT INTO orders(customer_id, total_cents) VALUES (500, 1)')\n"
            "assert rows('SELECT rank_in_customer, total_cents FROM top_orders WHERE customer_id = 500') == [(1, 1)]")),
        ("a customer with no orders gets none", test(
            "db.execute(\"INSERT INTO customers VALUES (501, 'none')\")\n"
            "assert rows('SELECT * FROM top_orders WHERE customer_id = 501') == []")),
        ("a new biggest order takes rank 1 and pushes one out", test(
            "before = rows('SELECT order_id FROM top_orders WHERE customer_id = 3 ORDER BY rank_in_customer')\n"
            "db.execute('INSERT INTO orders(customer_id, total_cents) VALUES (3, 999999)')\n"
            "after = rows('SELECT order_id FROM top_orders WHERE customer_id = 3 ORDER BY rank_in_customer')\n"
            "assert len(after) == 3 and after[1:] == before[:2], (before, after)")),
        ("it is one set-based statement", test(
            "p = plan('SELECT * FROM top_orders')\nassert 'CORRELATED' not in p, p")),
        ("it is a view over live data", test(
            "assert [r[0] for r in db.execute(\"SELECT type FROM sqlite_master WHERE name = 'top_orders'\")] == ['view']")),
    ],
    hints=[
        "The starter's ORDER BY total_cents DESC LIMIT 3 limits the whole result. You need a limit that restarts for every customer_id.",
        'Top-N per group is a ranking inside each group. A window function numbers rows per partition without collapsing them.',
        'ROW_NUMBER() OVER (PARTITION BY customer_id ORDER BY total_cents DESC, id ASC) restarts at 1 for each customer. RANK() would give ties the same number and could return four rows.',
        'A window result cannot be filtered in the WHERE of the same SELECT; put the ranking in a subquery and filter rank_in_customer <= 3 outside.',
        'In solution.sql: CREATE VIEW top_orders AS SELECT customer_id, rank_in_customer, order_id, total_cents FROM (SELECT customer_id, id AS order_id, total_cents, ROW_NUMBER() OVER (...) AS rank_in_customer FROM orders) WHERE rank_in_customer <= 3;',
    ],
    solution=_R9,
    shortcuts=[
        ("RANK with no tie-breaker", _R9.replace("ROW_NUMBER()", "RANK()").replace("ORDER BY total_cents DESC, id ASC", "ORDER BY total_cents DESC")),
        ("global top three", "CREATE VIEW top_orders AS SELECT customer_id, 1 AS rank_in_customer, id AS order_id, total_cents FROM orders ORDER BY total_cents DESC LIMIT 3;\n"),
    ],
    tags=["window-functions", "n+1", "views", "top-n"],
    learn=["Turn an N+1 loop into a single set-based query",
           "Use ROW_NUMBER with a tie-breaker for deterministic top-N per group",
           "Test boundary groups: one row, no rows, ties"],
    limits=["Window functions need SQLite 3.25+, MySQL 8+ and any supported PostgreSQL; the SQL is the same."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 10. join fan-out and the missing foreign-key indexes
# ---------------------------------------------------------------------------------------------------------------------
_F10 = f"""
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
INSERT INTO customers {seq(300)} SELECT n, 'Customer ' || n FROM seq;
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, placed_at TEXT NOT NULL);
INSERT INTO orders {seq(3000)} SELECT n, 1 + (n * 13) % 250, datetime('2026-03-01', '+' || n || ' minutes') FROM seq;
CREATE TABLE order_items (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, sku TEXT NOT NULL, qty INTEGER NOT NULL, unit_cents INTEGER NOT NULL);
INSERT INTO order_items {seq(9000)} SELECT n, 1 + (n * 7) % 2900, 'SKU' || (n % 40), 1 + n % 4, 199 + (n * 11) % 1500 FROM seq;
"""
_R10 = """CREATE INDEX idx_orders_customer ON orders(customer_id);
CREATE INDEX idx_items_order ON order_items(order_id);

CREATE VIEW customer_spend AS
SELECT c.id AS customer_id, c.name,
       COUNT(DISTINCT o.id) AS orders,
       COALESCE(SUM(i.qty), 0) AS items,
       COALESCE(SUM(i.qty * i.unit_cents), 0) AS spend_cents
FROM customers c
LEFT JOIN orders o ON o.customer_id = c.id
LEFT JOIN order_items i ON i.order_id = o.id
GROUP BY c.id, c.name;
"""
add(
    slug="sq-join-fanout-and-fk-indexes",
    title="Customer spend double-counts orders and takes seconds",
    difficulty="hard", minutes=30, xp=200,
    summary="Fix a three-table report that inflates counts, hides customers and scans tables, by correcting the joins and indexing the foreign keys.",
    symptom=(
        "The spend report shows too many orders for customers with several items, omits customers who never ordered, and its "
        "plan scans order_items for every customer."
    ),
    instructions=(
        "solution.sql defines the view customer_spend(customer_id, name, orders, items, spend_cents):\n\n"
        "  orders       how many DISTINCT orders the customer placed (0 when none)\n"
        "  items        total quantity ordered (0 when none)\n"
        "  spend_cents  sum of qty * unit_cents (0 when none)\n\n"
        "Every customer appears exactly once, including customers with no orders and orders with no items. The starter view uses "
        "inner joins and counts one row per item.\n\n"
        "Then make a lookup of ONE customer cheap: EXPLAIN QUERY PLAN for  SELECT * FROM customer_spend WHERE customer_id = 17  must not "
        "contain a table SCAN (other than the single-row primary-key lookup) and must not build an AUTOMATIC index on the fly: "
        "add the indexes the foreign keys need."
    ),
    files=[
        {"path": "schema.sql", "content": _F10.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: inner joins drop customers, COUNT(o.id) counts one row per item.\n"
            "CREATE VIEW customer_spend AS\n"
            "SELECT c.id AS customer_id, c.name, COUNT(o.id) AS orders, SUM(i.qty) AS items,\n"
            "       SUM(i.qty * i.unit_cents) AS spend_cents\n"
            "FROM customers c\n"
            "JOIN orders o ON o.customer_id = c.id\n"
            "JOIN order_items i ON i.order_id = o.id\n"
            "GROUP BY c.id, c.name;\n"), "readonly": False},
    ],
    visible=[
        ("every customer appears once", test("assert scalar('SELECT COUNT(*) FROM customer_spend') == 300, scalar('SELECT COUNT(*) FROM customer_spend')")),
        ("orders are counted once each", test(
            "r = rows('SELECT orders FROM customer_spend WHERE customer_id = 17')\n"
            "want = scalar('SELECT COUNT(*) FROM orders WHERE customer_id = 17')\n"
            "assert r == [(want,)], (r, want)")),
    ],
    hidden=[
        ("totals match an independent calculation for every customer", test(
            "want = {}\n"
            "for cid, name in rows('SELECT id, name FROM customers'):\n"
            "    n = scalar('SELECT COUNT(*) FROM orders WHERE customer_id = ?', (cid,))\n"
            "    items = scalar('SELECT COALESCE(SUM(qty), 0) FROM order_items WHERE order_id IN (SELECT id FROM orders WHERE customer_id = ?)', (cid,))\n"
            "    spend = scalar('SELECT COALESCE(SUM(qty * unit_cents), 0) FROM order_items WHERE order_id IN (SELECT id FROM orders WHERE customer_id = ?)', (cid,))\n"
            "    want[cid] = (name, n, items, spend)\n"
            "got = {r[0]: r[1:] for r in rows('SELECT customer_id, name, orders, items, spend_cents FROM customer_spend')}\n"
            "bad = [k for k in want if got.get(k) != want[k]]\n"
            "assert not bad, (bad[:3], got.get(bad[0]) if bad else None, want.get(bad[0]) if bad else None)")),
        ("customers without orders show zeros, not NULL", test(
            "r = rows('SELECT orders, items, spend_cents FROM customer_spend WHERE customer_id = 300')\n"
            "assert r == [(0, 0, 0)], r")),
        ("an order without items still counts as an order", test(
            "db.execute(\"INSERT INTO orders(id, customer_id, placed_at) VALUES (99999, 300, '2027-01-01')\")\n"
            "assert rows('SELECT orders, items, spend_cents FROM customer_spend WHERE customer_id = 300') == [(1, 0, 0)]")),
        ("a customer lookup does not scan or build an automatic index", test(
            "p = plan('SELECT * FROM customer_spend WHERE customer_id = 17')\n"
            "assert 'AUTOMATIC' not in p, p\n"
            "scans = [seg for seg in p.split(' | ') if seg.strip().startswith('SCAN') and 'customer_spend' not in seg]\n"
            "assert not scans, p")),
        ("the foreign-key columns are indexed", test(
            "assert any(r[0] == 'orders' for r in rows(\"SELECT tbl_name FROM sqlite_master WHERE type='index' AND tbl_name='orders' AND sql LIKE '%customer_id%'\"))\n"
            "assert any(r[0] == 'order_items' for r in rows(\"SELECT tbl_name FROM sqlite_master WHERE type='index' AND tbl_name='order_items' AND sql LIKE '%order_id%'\"))")),
        ("no rows were deleted to make the numbers match", test(
            "assert scalar('SELECT COUNT(*) FROM orders') == 3000 and scalar('SELECT COUNT(*) FROM order_items') == 9000\n"
            "assert scalar('SELECT COUNT(*) FROM customers') == 300")),
    ],
    hints=[
        'Compare customer_spend for one customer with a hand count from orders and order_items. Is the error in which customers appear, in the order count, or both?',
        'Joining order_items repeats each order once per item, so COUNT(o.id) counts items. The inner joins also drop customers without orders and orders without items.',
        'Use LEFT JOIN from customers to orders to order_items, COUNT(DISTINCT o.id) for orders, and COALESCE(..., 0) around both sums so they are never NULL.',
        'The single-customer lookup scans because the join columns orders.customer_id and order_items.order_id have no index; SQLite otherwise builds an AUTOMATIC one on every run.',
        'In solution.sql: CREATE INDEX idx_orders_customer ON orders(customer_id); CREATE INDEX idx_items_order ON order_items(order_id); then the view with c.id AS customer_id, c.name, COUNT(DISTINCT o.id), COALESCE(SUM(i.qty), 0), COALESCE(SUM(i.qty * i.unit_cents), 0), GROUP BY c.id, c.name.',
    ],
    solution=_R10,
    shortcuts=[
        ("correct numbers but no indexes", _R10.split("CREATE VIEW")[0].replace("CREATE INDEX idx_orders_customer ON orders(customer_id);\nCREATE INDEX idx_items_order ON order_items(order_id);\n", "") + "CREATE VIEW" + _R10.split("CREATE VIEW")[1]),
        ("indexes but still inflated counts", _R10.replace("COUNT(DISTINCT o.id)", "COUNT(o.id)")),
    ],
    tags=["joins", "fan-out", "foreign-key-index", "n+1"],
    learn=["Recognise join fan-out and fix it with DISTINCT or pre-aggregation",
           "Choose LEFT JOIN where absence is meaningful",
           "Index foreign keys and read the plan to prove it"],
    limits=["Plan text is SQLite's; MySQL shows type=ALL/ref and PostgreSQL shows Seq Scan/Index Scan, the rule (index the join column) is identical."],
)

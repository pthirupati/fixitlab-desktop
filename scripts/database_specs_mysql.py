"""MySQL labs. SQL-semantics labs run on real SQLite as a documented stand-in for MySQL; labs about server behaviour that SQLite does
not have (accounts and hosts, locks, replication status, processlist, slow log) run on small MODELLED snapshots and say so."""
from database_lab_common import calc, seq, test

TECH = "mysql"
ENGINE_SQL = (
    "SQLite is used as a documented stand-in for MySQL: standard SQL, constraints, triggers, views and query plans run on a real "
    "engine, but this is not a MySQL server and MySQL-only syntax (ENGINE=InnoDB, ON DUPLICATE KEY, backticks) is not accepted."
)
ENGINE_MODEL = (
    "A modelled snapshot: the tables imitate the shape of MySQL's mysql.* grant tables, SHOW REPLICA STATUS, SHOW PROCESSLIST or "
    "the slow query log (values are fixed facts written for this lab), and your SQL runs for real on SQLite against them. It is not a MySQL server."
)
LABS = []


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE_SQL)
    kw.setdefault("shortcuts", [])
    LABS.append(kw)


# ---------------------------------------------------------------------------------------------------------------------
# 1. covering index for a wide table
# ---------------------------------------------------------------------------------------------------------------------
_F1 = f"""
CREATE TABLE page_views (
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, url TEXT NOT NULL, viewed_at TEXT NOT NULL,
  duration_ms INTEGER NOT NULL, user_agent TEXT NOT NULL, referrer TEXT NOT NULL);
INSERT INTO page_views {seq(30000)}
SELECT n, 1 + (n * 7919 + n / 5) % 400, '/p/' || (n % 90), datetime('2026-04-01', '+' || n || ' minutes'),
       50 + (n * 13) % 4000, printf('Mozilla/5.0 %060d', n), printf('https://ref.example/%040d', n) FROM seq;
CREATE INDEX idx_pv_user ON page_views(user_id);
"""
_Q1 = "SELECT viewed_at, duration_ms FROM page_views WHERE user_id = 25 AND viewed_at >= '2026-04-10' ORDER BY viewed_at"
add(
    slug="my-covering-index-wide-table",
    title="A 400-byte row is read from disk to return two columns",
    difficulty="medium", minutes=20, xp=150,
    summary="Build a covering index so the dashboard query is answered from the index alone, without touching the wide table rows.",
    symptom=(
        "The 'my recent visits' tile is slow and the buffer pool is churning. EXPLAIN shows the query finds rows through idx_pv_user and then "
        "fetches every full row (with user_agent and referrer) just to return two small columns."
    ),
    instructions=(
        "The tile runs exactly:\n\n"
        f"  {_Q1};\n\n"
        "Create an index in solution.sql so the query is answered entirely from the index: EXPLAIN QUERY PLAN must say COVERING INDEX, "
        "must search on user_id and the time range, and must not sort. The rows returned must not change. Keep the number of indexes on the "
        "table at 2 or fewer (replace idx_pv_user if you like: the new one can serve the same lookups)."
    ),
    files=[
        {"path": "schema.sql", "content": _F1.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": f"-- page_views exists (see schema.sql).\n-- EXPLAIN QUERY PLAN {_Q1};\n", "readonly": False},
    ],
    visible=[
        ("the query is a covering index lookup", test(f"p = plan(\"{_Q1}\")\nassert 'COVERING INDEX' in p, p")),
        ("no sort is needed", test(f"p = plan(\"{_Q1}\")\nassert 'TEMP B-TREE' not in p, p")),
    ],
    hidden=[
        ("it searches on user and time", test(f"p = plan(\"{_Q1}\")\nassert 'user_id=?' in p and 'viewed_at>?' in p, p")),
        ("same rows as a table scan", test(
            f"got = rows(\"{_Q1}\")\n"
            "want = rows(\"SELECT viewed_at, duration_ms FROM page_views NOT INDEXED WHERE user_id = 25 AND viewed_at >= '2026-04-10' ORDER BY viewed_at\")\n"
            "assert got == want and len(got) > 3, (len(got), len(want))")),
        ("another user is also covered", test(
            "p = plan(\"SELECT viewed_at, duration_ms FROM page_views WHERE user_id = 300 AND viewed_at >= '2026-04-12' ORDER BY viewed_at\")\n"
            "assert 'COVERING INDEX' in p and 'TEMP B-TREE' not in p, p")),
        ("at most two indexes", test("assert len(indexes('page_views')) <= 2, indexes('page_views')")),
        ("data untouched", test("assert scalar('SELECT COUNT(*) FROM page_views') == 30000")),
        ("a query needing another column is not covered (and still works)", test(
            "r = rows('SELECT url FROM page_views WHERE user_id = 25 LIMIT 3')\nassert len(r) == 3")),
    ],
    hints=[
        'EXPLAIN the tile query: idx_pv_user narrows by user_id, then each match is fetched from page_views with its long user_agent and referrer. Which columns does the query really need?',
        'If an index holds every column a query mentions, the table is never visited: the plan says COVERING INDEX.',
        'The query filters on user_id (equality) and viewed_at (range and ORDER BY) and returns viewed_at and duration_ms. Column order decides whether the range and the sort can use the index.',
        'Equality first, then the range column, then the returned-only column. The new index starts with user_id, so idx_pv_user becomes redundant and keeps you within two indexes.',
        'In solution.sql: CREATE INDEX idx_pv_user_time ON page_views(user_id, viewed_at, duration_ms); DROP INDEX idx_pv_user;',
    ],
    solution="CREATE INDEX idx_pv_user_time ON page_views(user_id, viewed_at, duration_ms);\nDROP INDEX idx_pv_user;\n",
    shortcuts=[
        ("index without the returned column", "CREATE INDEX i ON page_views(user_id, viewed_at);\nDROP INDEX idx_pv_user;\n"),
        ("wrong column order", "CREATE INDEX i ON page_views(viewed_at, user_id, duration_ms);\nDROP INDEX idx_pv_user;\n"),
    ],
    tags=["index", "covering-index", "performance"],
    learn=["Read 'USING COVERING INDEX' in a plan and know what it saves",
           "Order index columns: equality, range, then returned columns",
           "Replace a redundant index instead of piling another one on"],
    limits=["MySQL InnoDB shows 'Using index' in EXPLAIN for the same idea; secondary indexes there implicitly include the primary key."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 2. revenue double counting through two one-to-many joins
# ---------------------------------------------------------------------------------------------------------------------
_F2 = """
CREATE TABLE categories (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE products (id INTEGER PRIMARY KEY, category_id INTEGER NOT NULL, name TEXT NOT NULL);
CREATE TABLE orders (id INTEGER PRIMARY KEY, placed_on TEXT NOT NULL);
CREATE TABLE order_lines (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, product_id INTEGER NOT NULL, qty INTEGER NOT NULL, price_cents INTEGER NOT NULL);
CREATE TABLE payments (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, amount_cents INTEGER NOT NULL);
INSERT INTO categories VALUES (1,'books'),(2,'games'),(3,'garden');
INSERT INTO products VALUES (1,1,'novel'),(2,1,'atlas'),(3,2,'chess'),(4,2,'cards'),(5,3,'spade');
INSERT INTO orders VALUES (1,'2026-05-01'),(2,'2026-05-02'),(3,'2026-05-03'),(4,'2026-05-04');
INSERT INTO order_lines VALUES (1,1,1,2,1500),(2,1,3,1,2500),(3,2,2,1,4000),(4,2,4,3,500),(5,3,5,1,3000),(6,4,1,1,1500);
-- order 1 is paid in two instalments, order 2 in three, order 4 not yet at all
INSERT INTO payments VALUES (1,1,3000),(2,1,2500),(3,2,2000),(4,2,2000),(5,2,1500),(6,3,3000);
"""
_R2 = """CREATE VIEW revenue_by_category AS
SELECT c.name AS category, COALESCE(SUM(l.qty * l.price_cents), 0) AS revenue_cents, COUNT(DISTINCT l.order_id) AS orders,
       COALESCE(SUM(l.qty), 0) AS units
FROM categories c
LEFT JOIN products p ON p.category_id = c.id
LEFT JOIN order_lines l ON l.product_id = p.id
GROUP BY c.id, c.name;

CREATE VIEW order_balance AS
SELECT o.id AS order_id,
       COALESCE((SELECT SUM(qty * price_cents) FROM order_lines WHERE order_id = o.id), 0) AS billed_cents,
       COALESCE((SELECT SUM(amount_cents) FROM payments WHERE order_id = o.id), 0) AS paid_cents,
       COALESCE((SELECT SUM(qty * price_cents) FROM order_lines WHERE order_id = o.id), 0)
         - COALESCE((SELECT SUM(amount_cents) FROM payments WHERE order_id = o.id), 0) AS due_cents
FROM orders o;
"""
add(
    slug="my-report-double-counts-instalments",
    title="Finance says revenue is 40% higher than the bank statement",
    difficulty="medium", minutes=25, xp=170,
    summary="Fix two reports that multiply amounts when an order has several lines AND several payments.",
    symptom=(
        "The order balance report prints order 1 as billed 11,000 although its lines add up to 5,500, and orders paid in "
        "instalments look overpaid. Orders with no payment yet vanish from the report."
    ),
    instructions=(
        "Schema in schema.sql: categories, products, orders, order_lines, payments (an order has many lines and may be paid in many payments).\n\n"
        "Create two views in solution.sql:\n"
        "  revenue_by_category(category, revenue_cents, orders, units)\n"
        "      qty * price_cents summed per category; `orders` counts DISTINCT orders; categories with no sales appear with 0.\n"
        "  order_balance(order_id, billed_cents, paid_cents, due_cents)\n"
        "      one row for EVERY order: billed = sum of its lines, paid = sum of its payments (0 when none), due = billed - paid.\n\n"
        "The starter joins lines and payments in one query, so each line is repeated once per payment."
    ),
    files=[
        {"path": "schema.sql", "content": _F2.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: lines x payments fan-out, and inner joins that drop unpaid orders and empty categories.\n"
            "CREATE VIEW revenue_by_category AS\n"
            "SELECT c.name AS category, SUM(l.qty * l.price_cents) AS revenue_cents, COUNT(l.order_id) AS orders, SUM(l.qty) AS units\n"
            "FROM categories c JOIN products p ON p.category_id = c.id JOIN order_lines l ON l.product_id = p.id\n"
            "JOIN payments pay ON pay.order_id = l.order_id GROUP BY c.id, c.name;\n\n"
            "CREATE VIEW order_balance AS\n"
            "SELECT o.id AS order_id, SUM(l.qty * l.price_cents) AS billed_cents, SUM(pay.amount_cents) AS paid_cents,\n"
            "       SUM(l.qty * l.price_cents) - SUM(pay.amount_cents) AS due_cents\n"
            "FROM orders o JOIN order_lines l ON l.order_id = o.id JOIN payments pay ON pay.order_id = o.id GROUP BY o.id;\n"), "readonly": False},
    ],
    visible=[
        ("order balances count each line and each payment once", test(
            "r = rows('SELECT order_id, billed_cents, paid_cents, due_cents FROM order_balance ORDER BY order_id')\n"
            "assert r[0] == (1, 5500, 5500, 0) and r[1] == (2, 5500, 5500, 0), r")),
        ("category revenue matches the lines", test(
            "r = rows('SELECT category, revenue_cents FROM revenue_by_category ORDER BY category')\n"
            "assert r == [('books', 8500), ('games', 4000), ('garden', 3000)], r")),
    ],
    hidden=[
        ("an unpaid order still appears", test(
            "r = dict((x[0], x[1:]) for x in rows('SELECT order_id, billed_cents, paid_cents, due_cents FROM order_balance'))\n"
            "assert r[4] == (1500, 0, 1500), r")),
        ("orders with payments but one line", test(
            "r = dict((x[0], x[1:]) for x in rows('SELECT order_id, billed_cents, paid_cents, due_cents FROM order_balance'))\n"
            "assert r[3] == (3000, 3000, 0), r")),
        ("an order without lines has zero billed", test(
            "db.execute(\"INSERT INTO orders VALUES (9, '2026-06-01')\")\n"
            "r = dict((x[0], x[1:]) for x in rows('SELECT order_id, billed_cents, paid_cents, due_cents FROM order_balance'))\n"
            "assert r[9] == (0, 0, 0), r")),
        ("a category with no sales shows zero", test(
            "db.execute(\"INSERT INTO categories VALUES (4, 'music')\")\n"
            "r = dict((x[0], x[1:]) for x in rows('SELECT category, revenue_cents, orders, units FROM revenue_by_category'))\n"
            "assert r['music'] == (0, 0, 0), r")),
        ("orders and units are counted once per category", test(
            "r = dict((x[0], x[1:]) for x in rows('SELECT category, revenue_cents, orders, units FROM revenue_by_category'))\n"
            "assert r['books'] == (8500, 3, 4) and r['games'] == (4000, 2, 4) and r['garden'] == (3000, 1, 1), r")),
        ("more instalments never change billed", test(
            "db.execute('INSERT INTO payments(order_id, amount_cents) VALUES (1, 1), (1, 1), (1, 1)')\n"
            "r = rows('SELECT billed_cents, paid_cents, due_cents FROM order_balance WHERE order_id = 1')\n"
            "assert r == [(5500, 5503, -3)], r")),
        ("the totals tie out to the raw tables", test(
            "assert scalar('SELECT SUM(revenue_cents) FROM revenue_by_category') == scalar('SELECT SUM(qty * price_cents) FROM order_lines')\n"
            "assert scalar('SELECT SUM(billed_cents) FROM order_balance') == scalar('SELECT SUM(qty * price_cents) FROM order_lines')")),
    ],
    hints=[
        'Order 1 has two order_lines and two payments. How many rows does joining both to it produce, and what does SUM do with them?',
        'Lines and payments are two independent one-to-many branches of an order. Aggregate each on its own before putting them side by side.',
        'order_balance: start from orders and take billed and paid from two separate scalar subqueries, each wrapped in COALESCE(..., 0), so unpaid orders stay and nothing multiplies.',
        'revenue_by_category does not involve payments at all. LEFT JOIN categories to products to order_lines so a category with no sales still appears with zero, and count orders with COUNT(DISTINCT order_id).',
        'In solution.sql: order_balance selects o.id, billed, paid and billed - paid from orders o using SUM(qty * price_cents) and SUM(amount_cents) subqueries; revenue_by_category groups by c.id with COALESCE(SUM(l.qty * l.price_cents), 0), COUNT(DISTINCT l.order_id), COALESCE(SUM(l.qty), 0).',
    ],
    solution=_R2,
    shortcuts=[
        ("divide by the number of payments", "CREATE VIEW revenue_by_category AS SELECT c.name AS category, SUM(l.qty*l.price_cents) AS revenue_cents, COUNT(DISTINCT l.order_id) AS orders, SUM(l.qty) AS units FROM categories c JOIN products p ON p.category_id=c.id JOIN order_lines l ON l.product_id=p.id GROUP BY c.id;\nCREATE VIEW order_balance AS SELECT o.id AS order_id, SUM(l.qty*l.price_cents) AS billed_cents, 0 AS paid_cents, 0 AS due_cents FROM orders o JOIN order_lines l ON l.order_id=o.id GROUP BY o.id;\n"),
    ],
    tags=["joins", "fan-out", "aggregation", "reporting"],
    learn=["Spot fan-out when two one-to-many joins meet",
           "Aggregate each side before joining or use scalar subqueries",
           "Keep parents with no children using LEFT JOIN and COALESCE"],
    limits=["Standard SQL semantics; identical in MySQL."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 3. retried payments: idempotency key dedupe, NULL keys must survive
# ---------------------------------------------------------------------------------------------------------------------
_F3 = f"""
CREATE TABLE payments (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, amount_cents INTEGER NOT NULL, idem_key TEXT, created_at TEXT NOT NULL);
INSERT INTO payments {seq(400)}
SELECT n, 1 + (n % 120), 500 + (n * 7) % 3000,
       CASE WHEN n <= 40 THEN NULL ELSE 'pay-' || (CASE WHEN n % 9 = 0 THEN n - 1 ELSE n END) END,
       datetime('2026-05-01', '+' || n || ' minutes') FROM seq;
"""
_DUP3 = calc(_F3, "SELECT COUNT(*) FROM payments WHERE idem_key IS NOT NULL AND id NOT IN (SELECT MIN(id) FROM payments WHERE idem_key IS NOT NULL GROUP BY idem_key)")
_TOT3 = calc(_F3, "SELECT SUM(amount_cents) FROM payments")
_DUPSUM3 = calc(_F3, "SELECT SUM(amount_cents) FROM payments WHERE idem_key IS NOT NULL AND id NOT IN (SELECT MIN(id) FROM payments WHERE idem_key IS NOT NULL GROUP BY idem_key)")
_R3 = """-- Keep the earliest payment of each idempotency key. Legacy rows without a key are different payments and must all stay.
DELETE FROM payments
WHERE idem_key IS NOT NULL
  AND id NOT IN (SELECT MIN(id) FROM payments WHERE idem_key IS NOT NULL GROUP BY idem_key);
CREATE UNIQUE INDEX idx_payments_idem ON payments(idem_key);
"""
add(
    slug="my-duplicate-payments-idempotency-key",
    title="Customers were charged twice when the gateway retried",
    difficulty="medium", minutes=25, xp=170,
    summary="Remove the duplicate charges created by retries and make duplicates impossible, without touching the legacy payments that have no key.",
    symptom=(
        "A gateway timeout made clients retry. Payments with the same idem_key were inserted twice. Finance wants the duplicates gone, "
        "and wants the database to refuse them in future. 40 old payments predate idem_key and have NULL there."
    ),
    instructions=(
        f"payments(id, order_id, amount_cents, idem_key, created_at) has {_DUP3} duplicate rows: the same idem_key stored more than once.\n\n"
        "In solution.sql:\n"
        "  1. keep the EARLIEST row (lowest id) of each idem_key and delete the other copies;\n"
        "  2. make a duplicate idem_key impossible from now on;\n"
        "  3. the 40 legacy payments with idem_key NULL are separate real payments: all of them must stay, and several NULLs must still be allowed.\n\n"
        "The checks replay a retry with INSERT ... ON CONFLICT DO NOTHING (the portable form of MySQL's INSERT IGNORE / ON DUPLICATE KEY)."
    ),
    files=[
        {"path": "schema.sql", "content": _F3.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- payments exists (see schema.sql).\n", "readonly": False},
    ],
    visible=[
        ("each idempotency key appears once", test(
            "assert rows('SELECT idem_key FROM payments WHERE idem_key IS NOT NULL GROUP BY idem_key HAVING COUNT(*) > 1') == []")),
        ("a retry is refused", test(
            "assert raises(\"INSERT INTO payments(order_id, amount_cents, idem_key, created_at) VALUES (1, 1, 'pay-100', '2026-06-01')\")")),
    ],
    hidden=[
        ("only the copies were deleted", test(f"assert scalar('SELECT COUNT(*) FROM payments') == {400 - _DUP3}")),
        ("the earliest copy survived", test(
            "o = orig()\n"
            "want = [r[0] for r in o.execute('SELECT MIN(id) FROM payments WHERE idem_key IS NOT NULL GROUP BY idem_key ORDER BY 1')]\n"
            "got = [r[0] for r in rows('SELECT id FROM payments WHERE idem_key IS NOT NULL ORDER BY id')]\n"
            "assert got == want", fixture=_F3)),
        ("legacy NULL-key payments are all kept", test(
            "assert scalar('SELECT COUNT(*) FROM payments WHERE idem_key IS NULL') == 40")),
        ("more rows without a key can still be inserted", test(
            "db.execute(\"INSERT INTO payments(order_id, amount_cents, idem_key, created_at) VALUES (1, 5, NULL, '2026-06-01')\")\n"
            "db.execute(\"INSERT INTO payments(order_id, amount_cents, idem_key, created_at) VALUES (1, 5, NULL, '2026-06-01')\")\n"
            "assert scalar('SELECT COUNT(*) FROM payments WHERE idem_key IS NULL') == 42")),
        ("ON CONFLICT DO NOTHING makes a retry harmless", test(
            "before = scalar('SELECT COUNT(*) FROM payments')\n"
            "db.execute(\"INSERT INTO payments(order_id, amount_cents, idem_key, created_at) VALUES (1, 1, 'pay-200', '2026-06-01') ON CONFLICT(idem_key) DO NOTHING\")\n"
            "assert scalar('SELECT COUNT(*) FROM payments') == before")),
        ("a new key is accepted", test(
            "db.execute(\"INSERT INTO payments(order_id, amount_cents, idem_key, created_at) VALUES (1, 1, 'brand-new', '2026-06-01')\")\n"
            "assert scalar(\"SELECT COUNT(*) FROM payments WHERE idem_key = 'brand-new'\") == 1")),
        ("money is reduced by exactly the duplicates", test(f"assert scalar('SELECT SUM(amount_cents) FROM payments') == {_TOT3 - _DUPSUM3}")),
    ],
    hints=[
        'SELECT idem_key, COUNT(*) FROM payments GROUP BY idem_key HAVING COUNT(*) > 1. Notice the NULL group: are those 40 rows duplicates of each other?',
        'Clean up and then prevent: delete the later copies of each non-NULL idem_key, keeping the smallest id, then let a UNIQUE index refuse new copies.',
        "GROUP BY puts all NULL keys in one group, so a plain 'keep MIN(id) per key' would delete 39 real legacy payments. Restrict the DELETE to idem_key IS NOT NULL.",
        'A UNIQUE index treats NULLs as distinct, so legacy and future keyless rows stay allowed. Building it before the delete fails on the existing duplicates.',
        'In solution.sql: DELETE FROM payments WHERE idem_key IS NOT NULL AND id NOT IN (SELECT MIN(id) FROM payments WHERE idem_key IS NOT NULL GROUP BY idem_key); CREATE UNIQUE INDEX idx_payments_idem ON payments(idem_key);',
    ],
    solution=_R3,
    shortcuts=[
        ("delete the NULL-key payments too", "DELETE FROM payments WHERE id NOT IN (SELECT MIN(id) FROM payments GROUP BY idem_key);\nCREATE UNIQUE INDEX i ON payments(idem_key);\n"),
        ("dedupe but no constraint", _R3.split("CREATE UNIQUE")[0]),
    ],
    tags=["idempotency", "dedupe", "unique", "null"],
    learn=["Deduplicate with a deterministic survivor",
           "Add a UNIQUE constraint that tolerates NULL",
           "Protect legacy rows from an over-eager GROUP BY"],
    limits=["Uses ON CONFLICT DO NOTHING (SQLite/PostgreSQL); MySQL spells it INSERT IGNORE or ON DUPLICATE KEY UPDATE."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 4. InnoDB deadlocks from inconsistent lock order (modelled transaction steps)
# ---------------------------------------------------------------------------------------------------------------------
_F4 = """
-- MODELLED: the row locks each transaction takes, in order (one application code path = one txn).
CREATE TABLE txn_steps (txn INTEGER NOT NULL, step INTEGER NOT NULL, tbl TEXT NOT NULL, row_id INTEGER NOT NULL, PRIMARY KEY (txn, step));
INSERT INTO txn_steps VALUES
 (1,1,'orders',10),(1,2,'orders',20),
 (2,1,'orders',20),(2,2,'orders',10),
 (3,1,'orders',10),(3,2,'customers',5),
 (4,1,'customers',5),(4,2,'orders',10),
 (5,1,'orders',10),(5,2,'orders',20),
 (6,1,'stock',1);
"""
_R4 = """CREATE VIEW lock_order_conflicts AS
SELECT a1.txn AS txn_a, b1.txn AS txn_b,
       a1.tbl || ':' || a1.row_id AS first_resource, a2.tbl || ':' || a2.row_id AS second_resource
FROM txn_steps a1
JOIN txn_steps a2 ON a2.txn = a1.txn AND a2.step > a1.step
JOIN txn_steps b1 ON b1.txn > a1.txn AND b1.tbl = a2.tbl AND b1.row_id = a2.row_id
JOIN txn_steps b2 ON b2.txn = b1.txn AND b2.step > b1.step AND b2.tbl = a1.tbl AND b2.row_id = a1.row_id;

CREATE VIEW canonical_lock_order AS
SELECT s.txn, (SELECT COUNT(*) FROM txn_steps t
               WHERE t.txn = s.txn AND (t.tbl < s.tbl OR (t.tbl = s.tbl AND t.row_id < s.row_id))) + 1 AS new_step,
       s.tbl || ':' || s.row_id AS resource
FROM txn_steps s;
"""
_PYREF4 = (
    "def expected_conflicts():\n"
    "    seqs = {}\n"
    "    for t, st, tbl, rid in rows('SELECT txn, step, tbl, row_id FROM txn_steps ORDER BY txn, step'):\n"
    "        seqs.setdefault(t, []).append('%s:%s' % (tbl, rid))\n"
    "    out = []\n"
    "    for a in sorted(seqs):\n"
    "        for b in sorted(seqs):\n"
    "            if b <= a: continue\n"
    "            for i, x in enumerate(seqs[a]):\n"
    "                for y in seqs[a][i + 1:]:\n"
    "                    if x in seqs[b] and y in seqs[b] and seqs[b].index(y) < seqs[b].index(x):\n"
    "                        out.append((a, b, x, y))\n"
    "    return sorted(out)\n"
)
add(
    slug="my-deadlock-lock-order-audit",
    title="Two code paths take the same two row locks in opposite order",
    difficulty="hard", minutes=35, xp=230,
    summary="Audit transaction code paths for opposite lock ordering (the classic InnoDB deadlock) and compute the safe canonical order.",
    symptom=(
        "'Deadlock found when trying to get lock; try restarting transaction' appears a few times an hour. The team wants to find "
        "every pair of code paths that can deadlock before it happens again."
    ),
    instructions=(
        "txn_steps(txn, step, tbl, row_id) is a MODELLED description of the row locks each application transaction takes, in order. "
        "Two transactions can deadlock when one locks resource X before Y while the other locks Y before X.\n\n"
        "Create in solution.sql:\n"
        "  lock_order_conflicts(txn_a, txn_b, first_resource, second_resource)\n"
        "      one row for every pair with txn_a < txn_b and every pair of resources X, Y that txn_a locks in the order X then Y\n"
        "      while txn_b locks Y then X. first_resource = X, second_resource = Y, each written 'table:row_id'.\n"
        "  canonical_lock_order(txn, new_step, resource)\n"
        "      the same locks re-sequenced so every transaction takes them in ONE global order: ascending table name, then row_id. new_step is 1, 2, ...\n\n"
        "Applying canonical_lock_order everywhere must make lock_order_conflicts empty. The checks edit txn_steps afterwards."
    ),
    files=[
        {"path": "schema.sql", "content": _F4.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: reports every pair of transactions that merely touch a common row.\n"
            "CREATE VIEW lock_order_conflicts AS\n"
            "SELECT a.txn AS txn_a, b.txn AS txn_b, a.tbl || ':' || a.row_id AS first_resource, a.tbl || ':' || a.row_id AS second_resource\n"
            "FROM txn_steps a JOIN txn_steps b ON a.txn < b.txn AND a.tbl = b.tbl AND a.row_id = b.row_id;\n\n"
            "CREATE VIEW canonical_lock_order AS SELECT txn, step AS new_step, tbl || ':' || row_id AS resource FROM txn_steps;\n"), "readonly": False},
    ],
    visible=[
        ("opposite-order pairs are found", test(
            "r = rows('SELECT txn_a, txn_b, first_resource, second_resource FROM lock_order_conflicts ORDER BY txn_a, txn_b, first_resource')\n"
            "assert (1, 2, 'orders:10', 'orders:20') in r and (3, 4, 'orders:10', 'customers:5') in r, r")),
        ("same-order transactions are not conflicts", test(
            "r = [(a, b) for a, b, x, y in rows('SELECT * FROM lock_order_conflicts')]\nassert (1, 5) not in r and (1, 3) not in r, r")),
    ],
    hidden=[
        ("exactly the conflicting pairs", test(_PYREF4 +
            "got = sorted(rows('SELECT txn_a, txn_b, first_resource, second_resource FROM lock_order_conflicts'))\n"
            "assert got == expected_conflicts(), (got, expected_conflicts())")),
        ("a longer interleaving is found", test(_PYREF4 +
            "db.execute(\"INSERT INTO txn_steps VALUES (7,1,'a',1),(7,2,'b',2),(7,3,'c',3),(8,1,'c',3),(8,2,'x',9),(8,3,'a',1)\")\n"
            "got = sorted(rows('SELECT txn_a, txn_b, first_resource, second_resource FROM lock_order_conflicts'))\n"
            "assert got == expected_conflicts() and (7, 8, 'a:1', 'c:3') in got, got")),
        ("a single-lock transaction never conflicts", test(
            "assert rows('SELECT 1 FROM lock_order_conflicts WHERE txn_a = 6 OR txn_b = 6') == []")),
        ("the canonical order sorts by table then row", test(
            "r = rows('SELECT new_step, resource FROM canonical_lock_order WHERE txn = 3 ORDER BY new_step')\n"
            "assert r == [(1, 'customers:5'), (2, 'orders:10')], r")),
        ("every transaction keeps all its locks, numbered from 1", test(
            "assert scalar('SELECT COUNT(*) FROM canonical_lock_order') == scalar('SELECT COUNT(*) FROM txn_steps')\n"
            "assert scalar('SELECT MIN(new_step) FROM canonical_lock_order') == 1")),
        ("applying the canonical order removes every conflict", test(_PYREF4 +
            "new = rows('SELECT txn, new_step, resource FROM canonical_lock_order')\n"
            "db.execute('DELETE FROM txn_steps')\n"
            "for t, st, res in new:\n"
            "    tbl, rid = res.split(':')\n"
            "    db.execute('INSERT INTO txn_steps VALUES (?, ?, ?, ?)', (t, st, tbl, int(rid)))\n"
            "assert rows('SELECT * FROM lock_order_conflicts') == []\n"
            "assert expected_conflicts() == []")),
    ],
    hints=[
        'In txn_steps compare transactions 1 and 2: in which order does each lock orders:10 and orders:20? Then check whether 1 and 5, which share both rows, can deadlock.',
        'A deadlock needs opposite order on the same two resources. Sharing a row, or taking two rows in the same order, is harmless.',
        "Self-join txn_steps four times: two steps of txn A (a1 before a2) and two steps of txn B > A that lock a2's resource before a1's.",
        "For canonical_lock_order, each lock's new position is 1 + the number of locks in the same txn that sort before it by (tbl, row_id). One global order leaves no opposite pairs.",
        "In solution.sql: lock_order_conflicts selects a1.txn, b1.txn, a1.tbl || ':' || a1.row_id, a2.tbl || ':' || a2.row_id with a2.step > a1.step, b2.step > b1.step, b1 matching a2, b2 matching a1; canonical_lock_order uses a correlated COUNT(*) + 1 as new_step.",
    ],
    solution=_R4,
    shortcuts=[
        ("report every shared row", "CREATE VIEW lock_order_conflicts AS SELECT a.txn, b.txn, a.tbl || ':' || a.row_id, a.tbl || ':' || a.row_id FROM txn_steps a JOIN txn_steps b ON a.txn < b.txn AND a.tbl = b.tbl AND a.row_id = b.row_id;\nCREATE VIEW canonical_lock_order AS SELECT txn, step, tbl || ':' || row_id FROM txn_steps;\n"),
    ],
    engine=ENGINE_MODEL,
    tags=["deadlock", "innodb", "lock-order", "self-join"],
    learn=["Explain the classic two-resource deadlock",
           "Detect inverted lock order with a self-join over step numbers",
           "Remove the whole class of deadlock with a global lock order"],
    limits=["txn_steps is a written description of code paths, not InnoDB's lock table; gap and next-key locks, which also cause deadlocks, are not modelled."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 5. MySQL accounts: the most specific host wins and privileges are NOT merged (modelled grant tables)
# ---------------------------------------------------------------------------------------------------------------------
_F5 = """
-- MODELLED: mysql.user host patterns, schema-level grants, and who connects from where.
CREATE TABLE accounts (user TEXT NOT NULL, host TEXT NOT NULL, PRIMARY KEY (user, host));
CREATE TABLE db_grants (user TEXT NOT NULL, host TEXT NOT NULL, db TEXT NOT NULL, priv TEXT NOT NULL, PRIMARY KEY (user, host, db, priv));
CREATE TABLE clients (user TEXT NOT NULL, client_host TEXT NOT NULL, PRIMARY KEY (user, client_host));
INSERT INTO accounts VALUES ('app','%'), ('app','10.0.%'), ('report','%'), ('report','10.0.5.%'), ('backup','localhost');
INSERT INTO db_grants VALUES
 ('app','%','shop','SELECT'), ('app','%','shop','INSERT'), ('app','%','shop','UPDATE'), ('app','%','shop','DELETE'),
 ('app','10.0.%','shop','SELECT'),
 ('report','%','shop','SELECT'),
 ('report','10.0.5.%','analytics','SELECT'),
 ('backup','localhost','shop','SELECT'), ('backup','localhost','shop','LOCK TABLES');
INSERT INTO clients VALUES ('app','10.0.3.7'), ('app','192.168.1.9'), ('report','10.0.5.20'), ('report','172.16.0.4'), ('backup','localhost');
-- MySQL picks ONE account per connection (the most specific host pattern that matches) and uses only that account's privileges.
CREATE VIEW connection_privileges AS
WITH match AS (
  SELECT c.user, c.client_host, a.host,
         ROW_NUMBER() OVER (PARTITION BY c.user, c.client_host ORDER BY LENGTH(REPLACE(a.host, '%', '')) DESC, a.host) AS rn
  FROM clients c JOIN accounts a ON a.user = c.user AND c.client_host LIKE a.host)
SELECT m.user, m.client_host, g.db, g.priv FROM match m JOIN db_grants g ON g.user = m.user AND g.host = m.host WHERE m.rn = 1;
"""
_R5 = """-- app: the subnet account shadows 'app'@'%', so give it the write privileges and remove the world-open account.
INSERT INTO db_grants VALUES ('app','10.0.%','shop','INSERT'), ('app','10.0.%','shop','UPDATE');
DELETE FROM db_grants WHERE user = 'app' AND host = '%';
DELETE FROM accounts WHERE user = 'app' AND host = '%';
-- report: the specific account shadows 'report'@'%' as well, so it needs shop access itself.
INSERT INTO db_grants VALUES ('report','10.0.5.%','shop','SELECT');
"""
add(
    slug="my-account-host-shadowing",
    title="The app works from a laptop but not from the app servers",
    difficulty="hard", minutes=30, xp=210,
    summary="Untangle MySQL's 'most specific host wins, privileges are not merged' rule: fix two shadowed accounts and close an over-broad one.",
    symptom=(
        "Inserts fail with 'command denied' only from the 10.0.x.x app servers, yet the same user works from a laptop. The analytics user "
        "lost access to the shop schema after someone created a subnet account for it."
    ),
    instructions=(
        "accounts, db_grants and clients are a MODELLED copy of MySQL's grant tables. connection_privileges shows, for every client, the "
        "privileges it actually gets: MySQL picks ONE account per connection (the most specific matching host pattern) and uses only that account's "
        "privileges. 'app'@'10.0.%' therefore hides everything granted to 'app'@'%'.\n\n"
        "Fix it with INSERT/DELETE statements in solution.sql (GRANT = INSERT INTO db_grants, REVOKE = DELETE FROM db_grants; accounts are rows in accounts) so that:\n"
        "  - app connecting from 10.0.3.7 has exactly SELECT, INSERT, UPDATE on shop (no DELETE);\n"
        "  - app connecting from outside the subnet (192.168.1.9) can do nothing: there must be no 'app'@'%' account at all;\n"
        "  - report from 10.0.5.20 has SELECT on shop AND analytics; report from 172.16.0.4 keeps SELECT on shop;\n"
        "  - backup@localhost is unchanged.\n"
        "Do not edit the connection_privileges view."
    ),
    files=[
        {"path": "schema.sql", "content": _F5.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- GRANT = INSERT INTO db_grants(user, host, db, priv); REVOKE = DELETE FROM db_grants.\n", "readonly": False},
    ],
    visible=[
        ("the app servers can read and write shop", test(
            "got = sorted(rows(\"SELECT db, priv FROM connection_privileges WHERE user = 'app' AND client_host = '10.0.3.7'\"))\n"
            "assert got == [('shop', 'INSERT'), ('shop', 'SELECT'), ('shop', 'UPDATE')], got")),
        ("a client outside the subnet gets nothing", test(
            "assert rows(\"SELECT 1 FROM connection_privileges WHERE client_host = '192.168.1.9'\") == []")),
    ],
    hidden=[
        ("report keeps shop and gains analytics in the subnet", test(
            "got = sorted(rows(\"SELECT db, priv FROM connection_privileges WHERE user = 'report' AND client_host = '10.0.5.20'\"))\n"
            "assert got == [('analytics', 'SELECT'), ('shop', 'SELECT')], got")),
        ("report from elsewhere is unchanged", test(
            "got = sorted(rows(\"SELECT db, priv FROM connection_privileges WHERE user = 'report' AND client_host = '172.16.0.4'\"))\n"
            "assert got == [('shop', 'SELECT')], got")),
        ("backup is unchanged", test(
            "o = orig()\n"
            "want = sorted(o.execute(\"SELECT db, priv FROM connection_privileges WHERE user = 'backup'\").fetchall())\n"
            "assert sorted(rows(\"SELECT db, priv FROM connection_privileges WHERE user = 'backup'\")) == want and want, want", fixture=_F5)),
        ("there is no world-open app account", test(
            "assert rows(\"SELECT 1 FROM accounts WHERE user = 'app' AND host = '%'\") == []\n"
            "assert rows(\"SELECT 1 FROM db_grants WHERE user = 'app' AND host = '%'\") == []")),
        ("app cannot delete anywhere", test(
            "assert rows(\"SELECT 1 FROM connection_privileges WHERE user = 'app' AND priv = 'DELETE'\") == []")),
        ("nothing was granted to the whole world", test(
            "assert rows(\"SELECT 1 FROM db_grants WHERE host = '%' AND priv NOT IN ('SELECT')\") == []")),
        ("the view that models the server was not tampered with", test(
            "assert 'ROW_NUMBER() OVER' in scalar(\"SELECT sql FROM sqlite_master WHERE name = 'connection_privileges'\")\n"
            "assert scalar('SELECT COUNT(*) FROM clients') == 5")),
    ],
    hints=[
        "SELECT * FROM connection_privileges WHERE user = 'app'. Compare 10.0.3.7 with 192.168.1.9: why does the same user name get different rights?",
        "MySQL authenticates a connection as exactly one user@host account, the most specific match, and ignores grants on every other. 'app'@'10.0.%' therefore hides 'app'@'%'.",
        "Put the rights on the account that is actually used: add INSERT and UPDATE on shop to 'app'@'10.0.%' (GRANT is modelled as INSERT INTO db_grants).",
        "'app'@'%' must disappear completely, both its db_grants rows and its accounts row. report has the same shadowing: 'report'@'10.0.5.%' has analytics but not shop.",
        "In solution.sql: INSERT INTO db_grants VALUES ('app','10.0.%','shop','INSERT'), ('app','10.0.%','shop','UPDATE'), ('report','10.0.5.%','shop','SELECT'); DELETE FROM db_grants WHERE user = 'app' AND host = '%'; DELETE FROM accounts WHERE user = 'app' AND host = '%';",
    ],
    solution=_R5,
    shortcuts=[
        ("grant everything to the world-open account instead", "INSERT INTO db_grants VALUES ('app','%','analytics','SELECT');\n"),
        ("delete every app grant", "DELETE FROM db_grants WHERE user = 'app';\nDELETE FROM accounts WHERE user = 'app' AND host = '%';\n"),
    ],
    engine=ENGINE_MODEL,
    tags=["security", "grants", "accounts", "least-privilege"],
    learn=["Explain how MySQL selects one account per connection",
           "Find privileges hidden by a more specific host pattern",
           "Fix the account that is used and remove the over-broad one"],
    limits=["The grant tables are a modelled subset (schema-level privileges, LIKE-style host patterns, specificity by literal length). Real MySQL sorts "
            "by host then user and also handles roles, table/column grants and skip_name_resolve."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 6. restore that silently dropped rows (INSERT OR IGNORE) + a live verification view
# ---------------------------------------------------------------------------------------------------------------------
_CUST6 = [
    (1, "ann@shop.test"), (2, "Ann@Shop.test"), (3, "bob@shop.test"), (4, "BOB@shop.test"), (5, "cy@shop.test"), (6, "dee@shop.test"),
    (7, "Dee@shop.test"), (8, "eli@shop.test"), (9, "fay@shop.test"), (10, "FAY@shop.test"), (11, "gus@shop.test"), (12, "GUS@shop.test"),
]
_ORD6 = [(i, 1 + (i * 5) % 12, 1000 + i * 111) for i in range(1, 21)]
_DUMP6 = (
    "-- mysqldump-style logical backup (schema as it was in production)\n"
    "CREATE TABLE customers (id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE COLLATE NOCASE);\n"
    "CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, total_cents INTEGER NOT NULL);\n"
    "CREATE TABLE backup_manifest (table_name TEXT PRIMARY KEY, row_count INTEGER NOT NULL, id_sum INTEGER NOT NULL);\n\n"
    "INSERT OR IGNORE INTO customers (id, email) VALUES\n" + ",\n".join(f"  ({i}, '{e}')" for i, e in _CUST6) + ";\n\n"
    "INSERT OR IGNORE INTO orders (id, customer_id, total_cents) VALUES\n" + ",\n".join(f"  ({i}, {c}, {t})" for i, c, t in _ORD6) + ";\n\n"
    f"INSERT INTO backup_manifest VALUES ('customers', {len(_CUST6)}, {sum(i for i, _ in _CUST6)}), ('orders', {len(_ORD6)}, {sum(i for i, _, _ in _ORD6)});\n"
)
_R6_DUMP = _DUMP6.replace(" UNIQUE COLLATE NOCASE", " UNIQUE").replace("INSERT OR IGNORE INTO", "INSERT INTO")
_R6 = _R6_DUMP + """
CREATE VIEW restore_check AS
SELECT m.table_name, m.row_count AS expected_rows, a.n AS actual_rows, m.id_sum AS expected_id_sum, a.s AS actual_id_sum,
       CASE WHEN m.row_count = a.n AND m.id_sum = a.s THEN 1 ELSE 0 END AS ok
FROM backup_manifest m
JOIN (SELECT 'customers' AS t, COUNT(*) AS n, COALESCE(SUM(id), 0) AS s FROM customers
      UNION ALL SELECT 'orders', COUNT(*), COALESCE(SUM(id), 0) FROM orders) a ON a.t = m.table_name;
"""
_STARTER6 = _DUMP6 + """
-- Verification that always says everything is fine (broken).
CREATE VIEW restore_check AS
SELECT table_name, row_count AS expected_rows, row_count AS actual_rows, id_sum AS expected_id_sum, id_sum AS actual_id_sum, 1 AS ok FROM backup_manifest;
"""
add(
    slug="my-restore-silently-loses-rows",
    title="The restore 'succeeded' and 5 customers are gone",
    difficulty="hard", minutes=30, xp=210,
    summary="Find why INSERT OR IGNORE dropped rows during a restore, restore every row, and write a verification view that would have caught it.",
    symptom=(
        "The restore finished without a single error. A week later support cannot find 5 customers who exist in the backup. The restore "
        "checklist item 'row counts match' was ticked from a view that always says yes."
    ),
    instructions=(
        "solution.sql is the restore script: the dump, then a view restore_check. Two things are wrong:\n\n"
        "  1. The restore must load EVERY row of the dump (12 customers, 20 orders) into a schema equivalent to production's. The dump was taken "
        "from a database where email is UNIQUE but compared case-sensitively ('ann@shop.test' and 'Ann@Shop.test' were two customers). "
        "Find out which rows disappear and why, and correct the restore without deleting or editing any customer. A restore script must fail loudly "
        "when a row does not load, so it must not use INSERT OR IGNORE.\n"
        "  2. restore_check(table_name, expected_rows, actual_rows, expected_id_sum, actual_id_sum, ok) must compare backup_manifest with the "
        "tables AS THEY ARE NOW (live counts and sums of id), ok = 1 only when both match. It must go to ok = 0 when a row goes missing later."
    ),
    files=[{"path": "solution.sql", "content": _STARTER6, "readonly": False}],
    visible=[
        ("all customers and orders are restored", test(
            "assert scalar('SELECT COUNT(*) FROM customers') == 12 and scalar('SELECT COUNT(*) FROM orders') == 20, (scalar('SELECT COUNT(*) FROM customers'), scalar('SELECT COUNT(*) FROM orders'))")),
        ("the verification view passes after a correct restore", test(
            "r = rows('SELECT table_name, ok FROM restore_check ORDER BY table_name')\nassert r == [('customers', 1), ('orders', 1)], r")),
    ],
    hidden=[
        ("every customer id and email is exactly as backed up", test(
            "got = rows('SELECT id, email FROM customers ORDER BY id')\n"
            f"assert got == {_CUST6!r}, got")),
        ("the verification view notices a missing row", test(
            "db.execute('DELETE FROM customers WHERE id = 4')\n"
            "r = dict(rows('SELECT table_name, ok FROM restore_check'))\nassert r == {'customers': 0, 'orders': 1}, r")),
        ("the verification view notices a changed id sum with the same count", test(
            "db.execute('UPDATE orders SET id = 999 WHERE id = 1')\n"
            "r = dict(rows('SELECT table_name, ok FROM restore_check'))\nassert r['orders'] == 0, r")),
        ("expected and actual columns are the real numbers", test(
            "r = rows(\"SELECT expected_rows, actual_rows, expected_id_sum, actual_id_sum FROM restore_check WHERE table_name = 'customers'\")\n"
            f"assert r == [({len(_CUST6)}, {len(_CUST6)}, {sum(i for i, _ in _CUST6)}, {sum(i for i, _ in _CUST6)})], r")),
        ("a manifest that expects more rows than exist makes ok = 0", test(
            "db.execute(\"UPDATE backup_manifest SET row_count = 21 WHERE table_name = 'orders'\")\n"
            "r = dict(rows('SELECT table_name, ok FROM restore_check'))\nassert r['orders'] == 0 and r['customers'] == 1, r")),
        ("the manifest was not edited to match", test(
            f"assert rows('SELECT table_name, row_count FROM backup_manifest ORDER BY table_name') == [('customers', {len(_CUST6)}), ('orders', {len(_ORD6)})]")),
        ("uniqueness of email is still enforced (exact match)", test(
            "assert raises(\"INSERT INTO customers(email) VALUES ('ann@shop.test')\")")),
    ],
    hints=[
        'Run the script and count customers against the 12 rows in the dump. Which ids are missing, and what do their email values have in common with rows that did load?',
        'Two things combine: the restored column compares emails ignoring case (COLLATE NOCASE), and INSERT OR IGNORE throws away any row that breaks UNIQUE without an error.',
        "Restore production's schema, UNIQUE with the default case-sensitive comparison, and use plain INSERT for customers and orders so a future conflict stops the restore.",
        "The check view must measure the tables now: COUNT(*) and SUM(id) from customers and from orders, not the manifest's own numbers repeated.",
        "In solution.sql remove COLLATE NOCASE and both OR IGNOREs, then CREATE VIEW restore_check joining backup_manifest to (SELECT 'customers' AS t, COUNT(*), SUM(id) FROM customers UNION ALL the same for orders) with ok = 1 only when both count and sum match.",
    ],
    solution=_R6,
    shortcuts=[
        ("delete the case-variant customers from the dump", _STARTER6.replace("(2, 'Ann@Shop.test'),\n", "").replace("(4, 'BOB@shop.test'),\n", "")),
        ("fix the restore but keep the verification that always passes", _R6_DUMP + _STARTER6.split("-- Verification that always says everything is fine (broken).")[1]),
    ],
    tags=["backup", "restore", "verification", "collation"],
    learn=["Treat 'no error' as unproven: reconcile counts and checksums",
           "Understand how INSERT OR IGNORE / INSERT IGNORE hides data loss",
           "Restore into the schema the backup came from"],
    limits=["A SQL-text dump; mysqldump output differs in syntax (backticks, ENGINE=, LOCK TABLES) but INSERT IGNORE hiding duplicate-key rows works the same way."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 7. daily report in local time across a DST change
# ---------------------------------------------------------------------------------------------------------------------
_F7 = """
CREATE TABLE events (id INTEGER PRIMARY KEY, ts_utc TEXT NOT NULL);
CREATE TABLE tz_rules (valid_from_utc TEXT PRIMARY KEY, offset_minutes INTEGER NOT NULL);   -- Europe/Berlin-like
INSERT INTO tz_rules VALUES ('1970-01-01 00:00:00', 60), ('2026-03-29 01:00:00', 120), ('2026-10-25 01:00:00', 60);
INSERT INTO events(ts_utc) VALUES
 ('2026-03-28 10:00:00'), ('2026-03-28 22:30:00'), ('2026-03-28 23:30:00'), ('2026-03-29 00:30:00'),
 ('2026-03-29 00:59:59'), ('2026-03-29 01:00:00'), ('2026-03-29 12:00:00'), ('2026-03-29 21:59:59'),
 ('2026-03-29 22:00:00'), ('2026-03-30 05:00:00'), ('2026-10-24 21:59:59'), ('2026-10-24 22:00:00'),
 ('2026-10-25 00:30:00'), ('2026-10-25 01:00:00'), ('2026-10-25 22:59:59'), ('2026-10-25 23:00:00');
"""
_R7 = """CREATE VIEW daily_activity AS
SELECT date(e.ts_utc, (SELECT r.offset_minutes FROM tz_rules r WHERE r.valid_from_utc <= e.ts_utc
                       ORDER BY r.valid_from_utc DESC LIMIT 1) || ' minutes') AS local_day,
       COUNT(*) AS events
FROM events e
GROUP BY local_day;
"""
_PYREF7 = (
    "import datetime\n"
    "def expected_days():\n"
    "    rules = rows('SELECT valid_from_utc, offset_minutes FROM tz_rules ORDER BY valid_from_utc')\n"
    "    out = {}\n"
    "    for (ts,) in rows('SELECT ts_utc FROM events'):\n"
    "        off = [o for f, o in rules if f <= ts][-1]\n"
    "        d = (datetime.datetime.strptime(ts, '%Y-%m-%d %H:%M:%S') + datetime.timedelta(minutes=off)).strftime('%Y-%m-%d')\n"
    "        out[d] = out.get(d, 0) + 1\n"
    "    return sorted(out.items())\n"
)
add(
    slug="my-daily-report-timezone-dst",
    title="Orders 'placed on Sunday' depend on who is counting, and on DST",
    difficulty="medium", minutes=25, xp=170,
    summary="Group UTC timestamps into the business's local calendar days using the UTC offset that was valid at each moment, across a DST change.",
    symptom=(
        "The daily activity report groups by the UTC date. Berlin's evening events land on the next day, and the day the clocks changed "
        "looks 1 hour short or long depending on who checks."
    ),
    instructions=(
        "events(id, ts_utc) are stored in UTC. tz_rules(valid_from_utc, offset_minutes) lists the UTC offset of the business's time zone: each "
        "rule applies from its valid_from_utc (inclusive) until the next rule starts (here +60 minutes in winter, +120 in summer).\n\n"
        "Create the view daily_activity(local_day, events) in solution.sql: the number of events per LOCAL calendar day (YYYY-MM-DD), where an event's "
        "local time is its UTC time plus the offset of the rule in force at that UTC instant. Do not hard-code offsets or dates: the checks add "
        "events and rules afterwards. (MySQL does this with CONVERT_TZ; here you apply the rules table yourself.)"
    ),
    files=[
        {"path": "schema.sql", "content": _F7.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: groups by the UTC date.\n"
            "CREATE VIEW daily_activity AS SELECT date(ts_utc) AS local_day, COUNT(*) AS events FROM events GROUP BY 1;\n"), "readonly": False},
    ],
    visible=[
        ("late-evening UTC events belong to the next local day (winter)", test(
            "r = dict(rows('SELECT local_day, events FROM daily_activity'))\nassert r.get('2026-03-29', 0) >= 1 and '2026-03-28' in r, r")),
        ("the view reports local days", test(_PYREF7 + "assert rows('SELECT local_day, events FROM daily_activity ORDER BY 1') == expected_days(), (rows('SELECT local_day, events FROM daily_activity ORDER BY 1'), expected_days())")),
    ],
    hidden=[
        ("the spring DST boundary is respected to the second", test(_PYREF7 +
            "db.execute(\"INSERT INTO events(ts_utc) VALUES ('2026-03-28 22:59:59'), ('2026-03-28 23:00:00'), ('2026-03-29 01:00:01')\")\n"
            "assert rows('SELECT local_day, events FROM daily_activity ORDER BY 1') == expected_days()")),
        ("the autumn DST boundary is respected", test(_PYREF7 +
            "db.execute(\"INSERT INTO events(ts_utc) VALUES ('2026-10-25 00:59:59'), ('2026-10-25 01:00:01'), ('2026-10-24 21:59:59')\")\n"
            "assert rows('SELECT local_day, events FROM daily_activity ORDER BY 1') == expected_days()")),
        ("a new rule is honoured without editing the view", test(_PYREF7 +
            "db.execute(\"INSERT INTO tz_rules VALUES ('2027-03-28 01:00:00', 120)\")\n"
            "db.execute(\"INSERT INTO events(ts_utc) VALUES ('2027-03-28 21:59:59'), ('2027-03-28 22:00:00'), ('2027-06-01 22:00:00')\")\n"
            "assert rows('SELECT local_day, events FROM daily_activity ORDER BY 1') == expected_days()")),
        ("every event is counted exactly once", test(
            "assert scalar('SELECT SUM(events) FROM daily_activity') == scalar('SELECT COUNT(*) FROM events')")),
        ("days with no events do not appear", test(
            "assert scalar(\"SELECT COUNT(*) FROM daily_activity WHERE events = 0\") == 0")),
        ("the data and the rules were not edited", test(
            "assert scalar('SELECT COUNT(*) FROM events') == 16 and scalar('SELECT COUNT(*) FROM tz_rules') == 3\n"
            "assert scalar(\"SELECT COUNT(*) FROM events WHERE ts_utc = '2026-03-28 23:30:00'\") == 1")),
    ],
    hints=[
        "Take the event '2026-03-28 23:30:00' UTC. What date and time is that in Berlin, and which day does the current view count it on?",
        'Convert first, group second: local time = ts_utc + the offset in force at that instant, and the calendar day is taken from the converted value.',
        'The rule in force is the newest tz_rules row whose valid_from_utc <= ts_utc: ORDER BY valid_from_utc DESC LIMIT 1. Nothing about 60, 120 or the 2026 switch dates should appear in your view.',
        "date(ts_utc, modifier) accepts text like '120 minutes', so the modifier can be built from a correlated subquery returning offset_minutes. Check 00:59:59 and 01:00:00 on 2026-03-29.",
        "In solution.sql: CREATE VIEW daily_activity AS SELECT date(e.ts_utc, (SELECT r.offset_minutes FROM tz_rules r WHERE r.valid_from_utc <= e.ts_utc ORDER BY r.valid_from_utc DESC LIMIT 1) || ' minutes') AS local_day, COUNT(*) AS events FROM events e GROUP BY local_day;",
    ],
    solution=_R7,
    shortcuts=[
        ("a fixed +60 minute shift", "CREATE VIEW daily_activity AS SELECT date(ts_utc, '+60 minutes') AS local_day, COUNT(*) AS events FROM events GROUP BY 1;\n"),
        ("a fixed +120 minute shift", "CREATE VIEW daily_activity AS SELECT date(ts_utc, '+120 minutes') AS local_day, COUNT(*) AS events FROM events GROUP BY 1;\n"),
    ],
    tags=["time", "timezone", "dst", "reporting"],
    learn=["Convert UTC to local days using the offset valid at each instant",
           "Look up the rule in force with an ordered scalar subquery",
           "Test the exact switchover seconds"],
    limits=["The offsets table is a minimal written rule set for one zone; MySQL's CONVERT_TZ uses the server's time zone tables."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 8. slow query log digest: which statements need an index, which are waiting on locks
# ---------------------------------------------------------------------------------------------------------------------
_F8 = """
-- MODELLED slow query log rows (one row per logged execution), already normalised into digests.
CREATE TABLE slow_log (id INTEGER PRIMARY KEY, digest TEXT NOT NULL, user TEXT NOT NULL, query_ms INTEGER NOT NULL, lock_ms INTEGER NOT NULL, rows_sent INTEGER NOT NULL, rows_examined INTEGER NOT NULL);
INSERT INTO slow_log(digest, user, query_ms, lock_ms, rows_sent, rows_examined) VALUES
 ('SELECT * FROM orders WHERE customer_id = ?', 'app', 1800, 0, 12, 480000),
 ('SELECT * FROM orders WHERE customer_id = ?', 'app', 2100, 0, 8, 480000),
 ('SELECT * FROM orders WHERE customer_id = ?', 'app', 1900, 0, 15, 480000),
 ('SELECT * FROM orders WHERE customer_id = ?', 'app', 2000, 0, 9, 480000),
 ('UPDATE stock SET qty = qty - ? WHERE sku = ?', 'app', 3000, 2900, 0, 1),
 ('UPDATE stock SET qty = qty - ? WHERE sku = ?', 'app', 2500, 2400, 0, 1),
 ('UPDATE stock SET qty = qty - ? WHERE sku = ?', 'app', 2800, 2700, 0, 1),
 ('SELECT COUNT(*) FROM events WHERE kind = ?', 'report', 5000, 0, 1, 2000000),
 ('SELECT COUNT(*) FROM events WHERE kind = ?', 'report', 5200, 0, 1, 2000000),
 ('SELECT COUNT(*) FROM events WHERE kind = ?', 'report', 4900, 0, 1, 2000000),
 ('DELETE FROM sessions WHERE expires_at < ?', 'cron', 900, 0, 0, 60000),
 ('DELETE FROM sessions WHERE expires_at < ?', 'cron', 950, 0, 0, 60000),
 ('DELETE FROM sessions WHERE expires_at < ?', 'cron', 880, 0, 0, 60000),
 ('SELECT id FROM users WHERE email = ?', 'app', 700, 0, 1, 30),
 ('SELECT id FROM users WHERE email = ?', 'app', 650, 0, 1, 30),
 ('SELECT * FROM report_big', 'report', 90000, 0, 500000, 500000),
 ('SELECT * FROM report_big', 'report', 88000, 0, 500000, 500000),
 ('SELECT * FROM report_big', 'report', 91000, 0, 500000, 500000);
"""
_R8 = """CREATE VIEW index_candidates AS
SELECT digest, COUNT(*) AS calls, SUM(query_ms) AS total_ms, SUM(query_ms) * 1.0 / COUNT(*) AS avg_ms,
       SUM(rows_examined) * 1.0 / MAX(SUM(rows_sent), 1) AS examined_per_sent
FROM slow_log
GROUP BY digest
HAVING COUNT(*) >= 3
   AND SUM(rows_examined) * 1.0 / MAX(SUM(rows_sent), 1) >= 100
   AND SUM(lock_ms) * 1.0 / SUM(query_ms) < 0.5;

CREATE VIEW lock_bound AS
SELECT digest, SUM(lock_ms) * 1.0 / SUM(query_ms) AS lock_share
FROM slow_log
GROUP BY digest
HAVING COUNT(*) >= 3 AND SUM(lock_ms) * 1.0 / SUM(query_ms) >= 0.5;
"""
add(
    slug="my-slow-log-index-candidates",
    title="Which slow statements need an index, and which are just waiting for a lock?",
    difficulty="medium", minutes=25, xp=170,
    summary="Digest a slow query log into the statements that scan far more rows than they return, separating them from lock-bound ones.",
    symptom=(
        "The slow log has thousands of lines. The team added an index for the statement at the top of a raw sort by time, and nothing improved: "
        "it was waiting on a row lock, not scanning."
    ),
    instructions=(
        "slow_log is a MODELLED slow query log: one row per logged execution with the statement digest, total query_ms, the part spent waiting for locks "
        "(lock_ms), rows_sent and rows_examined.\n\n"
        "Create in solution.sql:\n"
        "  index_candidates(digest, calls, total_ms, avg_ms, examined_per_sent)\n"
        "      digests logged at least 3 times that examine at least 100 rows per row sent AND whose lock time is below 50% of their query time. "
        "examined_per_sent = SUM(rows_examined) / SUM(rows_sent), but a digest that sent nothing must still be judged (treat SUM(rows_sent) as at least 1).\n"
        "  lock_bound(digest, lock_share)\n"
        "      digests logged at least 3 times whose lock time is at least 50% of their query time; lock_share is that fraction.\n\n"
        "Unused indexes do not help a statement that waits on a lock; that is why the two lists must be disjoint. The checks add log rows."
    ),
    files=[
        {"path": "schema.sql", "content": _F8.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: every digest, ordered by nothing, and a division that blows up on zero rows sent.\n"
            "CREATE VIEW index_candidates AS SELECT digest, COUNT(*) AS calls, SUM(query_ms) AS total_ms, AVG(query_ms) AS avg_ms,\n"
            "  SUM(rows_examined) * 1.0 / SUM(rows_sent) AS examined_per_sent FROM slow_log GROUP BY digest;\n"
            "CREATE VIEW lock_bound AS SELECT digest, 0.0 AS lock_share FROM slow_log GROUP BY digest HAVING 0;\n"), "readonly": False},
    ],
    visible=[
        ("statements that scan much more than they return", test(
            "r = sorted(x[0] for x in rows('SELECT digest FROM index_candidates'))\n"
            "assert r == ['DELETE FROM sessions WHERE expires_at < ?', 'SELECT * FROM orders WHERE customer_id = ?', 'SELECT COUNT(*) FROM events WHERE kind = ?'], r")),
        ("the lock-bound statement is separated", test(
            "assert [x[0] for x in rows('SELECT digest FROM lock_bound')] == ['UPDATE stock SET qty = qty - ? WHERE sku = ?']")),
    ],
    hidden=[
        ("zero rows sent is judged, not skipped", test(
            "r = dict(rows('SELECT digest, examined_per_sent FROM index_candidates'))\n"
            "assert r['DELETE FROM sessions WHERE expires_at < ?'] == 180000.0, r")),
        ("statements that return what they read are not candidates", test(
            "r = [x[0] for x in rows('SELECT digest FROM index_candidates')]\n"
            "assert 'SELECT * FROM report_big' not in r and 'SELECT id FROM users WHERE email = ?' not in r, r")),
        ("calls, total and average are right", test(
            "r = rows(\"SELECT calls, total_ms, avg_ms FROM index_candidates WHERE digest = 'SELECT * FROM orders WHERE customer_id = ?'\")\n"
            "assert r == [(4, 7800, 1950.0)], r")),
        ("a digest with fewer than 3 calls is ignored", test(
            "db.execute(\"INSERT INTO slow_log(digest, user, query_ms, lock_ms, rows_sent, rows_examined) VALUES ('SELECT rare', 'app', 9999, 0, 1, 9999999), ('SELECT rare', 'app', 9999, 0, 1, 9999999)\")\n"
            "assert 'SELECT rare' not in [x[0] for x in rows('SELECT digest FROM index_candidates')]")),
        ("a third call makes it a candidate", test(
            "db.execute(\"INSERT INTO slow_log(digest, user, query_ms, lock_ms, rows_sent, rows_examined) VALUES ('SELECT rare', 'app', 9999, 0, 1, 9999999), ('SELECT rare', 'app', 9999, 0, 1, 9999999), ('SELECT rare', 'app', 9999, 0, 1, 9999999)\")\n"
            "assert 'SELECT rare' in [x[0] for x in rows('SELECT digest FROM index_candidates')]")),
        ("the lists are disjoint and lock share is a fraction", test(
            "a = set(x[0] for x in rows('SELECT digest FROM index_candidates'))\n"
            "b = dict(rows('SELECT digest, lock_share FROM lock_bound'))\n"
            "assert not (a & set(b)) and all(0.5 <= v <= 1.0 for v in b.values()), (a, b)")),
        ("exactly half lock time counts as lock-bound", test(
            "db.execute(\"INSERT INTO slow_log(digest, user, query_ms, lock_ms, rows_sent, rows_examined) VALUES ('half', 'a', 100, 50, 1, 100000), ('half', 'a', 100, 50, 1, 100000), ('half', 'a', 100, 50, 1, 100000)\")\n"
            "assert 'half' in [x[0] for x in rows('SELECT digest FROM lock_bound')] and 'half' not in [x[0] for x in rows('SELECT digest FROM index_candidates')]")),
    ],
    hints=[
        'Total time alone mixes two diseases. In slow_log compare the stock UPDATE (lock_ms close to query_ms) with the orders SELECT (480,000 rows examined to send about 10).',
        'Judge each digest, not each row: an index helps when it examines at least 100 rows per row sent and is not mostly waiting on locks. Both lists need at least 3 calls.',
        'DELETE rows report rows_sent = 0, and SQLite returns NULL for division by zero, silently dropping the digest. Use MAX(SUM(rows_sent), 1).',
        'Lock share is SUM(lock_ms) * 1.0 / SUM(query_ms): below 0.5 may be an index candidate, 0.5 or above is lock_bound. Conditions on sums go in HAVING.',
        'In solution.sql: index_candidates(digest, calls, total_ms, avg_ms, examined_per_sent) GROUP BY digest HAVING COUNT(*) >= 3 AND ratio >= 100 AND share < 0.5; lock_bound(digest, lock_share) HAVING COUNT(*) >= 3 AND share >= 0.5.',
    ],
    solution=_R8,
    shortcuts=[
        ("no lock split", _R8.split("CREATE VIEW lock_bound")[0].replace("\n   AND SUM(lock_ms) * 1.0 / SUM(query_ms) < 0.5", "") + "CREATE VIEW lock_bound AS SELECT digest, 1.0 AS lock_share FROM slow_log WHERE 0 GROUP BY digest;\n"),
    ],
    engine=ENGINE_MODEL,
    tags=["slow-log", "digest", "indexing", "locks"],
    learn=["Rank slow statements by selectivity (rows examined per row sent)",
           "Separate scan-bound from lock-bound statements",
           "Guard aggregates against division by zero"],
    limits=["slow_log is a written sample; real logs need pt-query-digest or performance_schema.events_statements_summary_by_digest to normalise statements."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 9. Seconds_Behind_Source lies: idle replicas, stopped threads, NULL
# ---------------------------------------------------------------------------------------------------------------------
_F9 = """
-- MODELLED SHOW REPLICA STATUS rows. Positions are bytes in the source's binary log; times are epoch seconds.
CREATE TABLE replica_status (
  channel TEXT PRIMARY KEY, io_running INTEGER NOT NULL, sql_running INTEGER NOT NULL,
  source_pos INTEGER NOT NULL, exec_pos INTEGER NOT NULL, last_event_ts INTEGER NOT NULL, now_ts INTEGER NOT NULL, last_error TEXT);
INSERT INTO replica_status VALUES
 ('busy-ok',      1, 1, 9000, 8800, 1000000, 1000004, NULL),
 ('busy-lagging', 1, 1, 9000, 4000, 1000000, 1000300, NULL),
 ('idle-caught',  1, 1, 5000, 5000,  900000, 1000000, NULL),
 ('sql-stopped',  1, 0, 7000, 3000,  999000, 1000000, NULL),
 ('io-stopped',   0, 1, 7000, 7000,  999900, 1000000, NULL),
 ('broken',       1, 0, 8000, 2000,  990000, 1000000, 'Duplicate entry 77 for key PRIMARY');
"""
_R9 = """CREATE VIEW replica_health AS
SELECT channel,
       CASE
         WHEN last_error IS NOT NULL AND (io_running = 0 OR sql_running = 0) THEN 'error'
         WHEN io_running = 0 OR sql_running = 0 THEN 'stopped'
         WHEN exec_pos >= source_pos THEN 'ok'
         WHEN now_ts - last_event_ts > 30 THEN 'lagging'
         ELSE 'ok'
       END AS state,
       CASE
         WHEN io_running = 0 OR sql_running = 0 THEN NULL
         WHEN exec_pos >= source_pos THEN 0
         ELSE now_ts - last_event_ts
       END AS seconds_behind
FROM replica_status;
"""
add(
    slug="my-replica-seconds-behind-lies",
    title="The replica 'is 10,000 seconds behind' but nothing is wrong, and the broken one says nothing",
    difficulty="medium", minutes=25, xp=170,
    summary="Classify replicas correctly: an idle caught-up replica is healthy, a stopped one has no lag number, and an errored one is an incident.",
    symptom=(
        "The lag alert fires for a quiet replica that has applied every event, and stays silent for a replica whose SQL thread died on a duplicate key, "
        "because its lag is NULL."
    ),
    instructions=(
        "replica_status is a MODELLED copy of SHOW REPLICA STATUS (one row per channel; positions are byte offsets in the source's binary log, times are "
        "epoch seconds). Create the view\n\n"
        "    replica_health(channel, state, seconds_behind)\n\n"
        "with these rules, evaluated in order:\n"
        "  - if either thread is not running (io_running or sql_running = 0): seconds_behind is NULL and state is 'error' when last_error is not NULL, "
        "otherwise 'stopped';\n"
        "  - else if exec_pos >= source_pos the replica has applied everything the source has: state 'ok' and seconds_behind 0, however old the last event is;\n"
        "  - else seconds_behind = now_ts - last_event_ts, state 'lagging' when that is more than 30 seconds, otherwise 'ok'.\n"
        "The checks change the rows afterwards."
    ),
    files=[
        {"path": "schema.sql", "content": _F9.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: lag from the timestamps only.\n"
            "CREATE VIEW replica_health AS SELECT channel, CASE WHEN now_ts - last_event_ts > 30 THEN 'lagging' ELSE 'ok' END AS state,\n"
            "       now_ts - last_event_ts AS seconds_behind FROM replica_status;\n"), "readonly": False},
    ],
    visible=[
        ("an idle replica that applied everything is ok with zero lag", test(
            "r = dict((x[0], x[1:]) for x in rows('SELECT channel, state, seconds_behind FROM replica_health'))\n"
            "assert r['idle-caught'] == ('ok', 0), r")),
        ("a replica with a dead SQL thread and an error is an error", test(
            "r = dict((x[0], x[1:]) for x in rows('SELECT channel, state, seconds_behind FROM replica_health'))\n"
            "assert r['broken'] == ('error', None), r")),
    ],
    hidden=[
        ("a replica that is really behind is lagging", test(
            "r = dict((x[0], x[1:]) for x in rows('SELECT channel, state, seconds_behind FROM replica_health'))\n"
            "assert r['busy-lagging'] == ('lagging', 300), r")),
        ("small lag is ok", test(
            "r = dict((x[0], x[1:]) for x in rows('SELECT channel, state, seconds_behind FROM replica_health'))\n"
            "assert r['busy-ok'] == ('ok', 4), r")),
        ("stopped threads have no lag number", test(
            "r = dict((x[0], x[1:]) for x in rows('SELECT channel, state, seconds_behind FROM replica_health'))\n"
            "assert r['sql-stopped'] == ('stopped', None) and r['io-stopped'] == ('stopped', None), r")),
        ("exactly 30 seconds is still ok, 31 is lagging", test(
            "db.execute(\"INSERT INTO replica_status VALUES ('x30', 1, 1, 10, 5, 100, 130, NULL), ('x31', 1, 1, 10, 5, 100, 131, NULL)\")\n"
            "r = dict((x[0], x[1]) for x in rows('SELECT channel, state FROM replica_health'))\n"
            "assert r['x30'] == 'ok' and r['x31'] == 'lagging', r")),
        ("catching up flips the state", test(
            "db.execute(\"UPDATE replica_status SET exec_pos = 9000 WHERE channel = 'busy-lagging'\")\n"
            "r = dict((x[0], x[1:]) for x in rows('SELECT channel, state, seconds_behind FROM replica_health'))\n"
            "assert r['busy-lagging'] == ('ok', 0), r")),
        ("restarting the thread without clearing the error", test(
            "db.execute(\"UPDATE replica_status SET sql_running = 1 WHERE channel = 'broken'\")\n"
            "r = dict((x[0], x[1:]) for x in rows('SELECT channel, state, seconds_behind FROM replica_health'))\n"
            "assert r['broken'][0] in ('lagging',), r")),
        ("one row per channel", test("assert scalar('SELECT COUNT(*) FROM replica_health') == scalar('SELECT COUNT(*) FROM replica_status')")),
    ],
    hints=[
        "Compare the channels 'idle-caught' and 'broken' in replica_status. One has old timestamps but nothing left to apply; the other has a dead SQL thread. What does the current view say about each?",
        'Timestamps alone cannot describe health. Ask in order: are both threads running? has exec_pos reached source_pos? only then, how old is the last applied event?',
        "A stopped thread means seconds_behind is NULL and the state says so: 'error' if last_error is set, otherwise 'stopped'. The alert should key on state, not on a number.",
        "Caught up (exec_pos >= source_pos) is 'ok' with 0, whatever the age. Otherwise the lag is now_ts - last_event_ts and only more than 30 is 'lagging'.",
        'In solution.sql create replica_health(channel, state, seconds_behind) with two CASE expressions that test the conditions in the same order: thread stopped, then exec_pos >= source_pos, then the time difference.',
    ],
    solution=_R9,
    shortcuts=[
        ("timestamps only", "CREATE VIEW replica_health AS SELECT channel, CASE WHEN now_ts - last_event_ts > 30 THEN 'lagging' ELSE 'ok' END AS state, now_ts - last_event_ts AS seconds_behind FROM replica_status;\n"),
    ],
    engine=ENGINE_MODEL,
    tags=["replication", "lag", "monitoring", "null"],
    learn=["Judge replication health from positions, not just clocks",
           "Treat a NULL lag as a state to alert on",
           "Order CASE branches so earlier rules take precedence"],
    limits=["The status rows are written facts; real SHOW REPLICA STATUS has many more columns (GTID sets, relay log positions, multi-source channels) and Seconds_Behind_Source has further quirks."],
)

# ---------------------------------------------------------------------------------------------------------------------
# 10. connection exhaustion from the processlist
# ---------------------------------------------------------------------------------------------------------------------
_F10 = """
-- MODELLED SHOW PROCESSLIST and server variables.
CREATE TABLE variables (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
INSERT INTO variables VALUES ('max_connections', 100), ('wait_timeout', 300);
CREATE TABLE processlist (id INTEGER PRIMARY KEY, user TEXT NOT NULL, host TEXT NOT NULL, db TEXT, command TEXT NOT NULL, time_s INTEGER NOT NULL, state TEXT);
INSERT INTO processlist(user, host, db, command, time_s, state) VALUES
 ('app','10.0.1.5','shop','Sleep',900,NULL),('app','10.0.1.5','shop','Sleep',700,NULL),('app','10.0.1.6','shop','Sleep',400,NULL),
 ('app','10.0.1.6','shop','Sleep',30,NULL),('app','10.0.1.7','shop','Query',2,'Sending data'),('app','10.0.1.7','shop','Sleep',301,NULL),
 ('app','10.0.1.8','shop','Sleep',10,NULL),('app','10.0.1.8','shop','Sleep',500,NULL),('app','10.0.1.9','shop','Sleep',299,NULL),
 ('app','10.0.1.9','shop','Sleep',900,NULL),('app','10.0.1.9','shop','Sleep',1000,NULL),('app','10.0.1.9','shop','Sleep',1100,NULL),
 ('app','10.0.1.9','shop','Sleep',1200,NULL),('app','10.0.1.9','shop','Sleep',1300,NULL),('app','10.0.1.9','shop','Sleep',1400,NULL),
 ('app','10.0.1.9','shop','Sleep',1500,NULL),('app','10.0.1.9','shop','Sleep',1600,NULL),('app','10.0.1.9','shop','Sleep',1700,NULL),
 ('app','10.0.1.9','shop','Sleep',1800,NULL),('app','10.0.1.9','shop','Sleep',1900,NULL),
 ('report','10.0.2.2','shop','Query',120,'Sending data'),('report','10.0.2.2','shop','Sleep',3000,NULL),
 ('repl','10.0.3.3',NULL,'Binlog Dump',99999,'Master has sent all binlog to slave'),
 ('system user','',NULL,'Connect',99999,'Replica has read all relay log'),
 ('event_scheduler','localhost',NULL,'Daemon',99999,'Waiting on empty queue'),
 ('root','localhost',NULL,'Query',0,'executing');
"""
_R10 = """CREATE VIEW connection_share AS
SELECT user, COUNT(*) AS total,
       SUM(CASE WHEN command = 'Sleep' THEN 1 ELSE 0 END) AS sleeping,
       100.0 * COUNT(*) / (SELECT value FROM variables WHERE name = 'max_connections') AS pct_of_max
FROM processlist
WHERE command NOT IN ('Binlog Dump', 'Connect', 'Daemon') AND user NOT IN ('system user', 'event_scheduler')
GROUP BY user
HAVING 100.0 * COUNT(*) / (SELECT value FROM variables WHERE name = 'max_connections') >= 20;

CREATE VIEW kill_candidates AS
SELECT id FROM processlist
WHERE command = 'Sleep'
  AND time_s > (SELECT value FROM variables WHERE name = 'wait_timeout')
  AND user NOT IN ('system user', 'event_scheduler', 'repl', 'root');
"""
add(
    slug="my-processlist-connection-hogs",
    title="Too many connections: who holds them and which can be killed safely?",
    difficulty="medium", minutes=25, xp=170,
    summary="From a processlist snapshot, find the users holding a fifth of max_connections and the idle sessions that are safe to kill.",
    symptom=(
        "Error 1040 'Too many connections' at peak. Someone proposed killing everything in Sleep; that would also kill replication and the "
        "event scheduler."
    ),
    instructions=(
        "processlist and variables are a MODELLED SHOW PROCESSLIST and server variables.\n\n"
        "Create in solution.sql:\n"
        "  connection_share(user, total, sleeping, pct_of_max)\n"
        "      users that hold at least 20% of max_connections (pct_of_max = 100.0 * total / max_connections). Only count real client connections: "
        "ignore replication threads (command 'Binlog Dump'), the replica's internal threads (user 'system user', command 'Connect') and the event scheduler "
        "(user 'event_scheduler', command 'Daemon'). `sleeping` counts the user's connections whose command is 'Sleep'.\n"
        "  kill_candidates(id)\n"
        "      sessions that are safe to kill: command = 'Sleep' and idle for MORE than wait_timeout seconds (the variable, not a constant), "
        "never the users system user, event_scheduler, repl or root.\n\n"
        "The checks change the snapshot and the variables afterwards."
    ),
    files=[
        {"path": "schema.sql", "content": _F10.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": (
            "-- Broken: counts every row and kills every sleeping session, including replication.\n"
            "CREATE VIEW connection_share AS SELECT user, COUNT(*) AS total, 0 AS sleeping, COUNT(*) AS pct_of_max FROM processlist GROUP BY user;\n"
            "CREATE VIEW kill_candidates AS SELECT id FROM processlist WHERE command = 'Sleep';\n"), "readonly": False},
    ],
    visible=[
        ("the app user holds a fifth of the connections", test(
            "r = rows('SELECT user, total, sleeping, pct_of_max FROM connection_share')\nassert r == [('app', 20, 19, 20.0)], r")),
        ("only long-idle client sessions can be killed", test(
            "ids = [x[0] for x in rows('SELECT id FROM kill_candidates')]\n"
            "users = set(x[0] for x in rows('SELECT user FROM processlist WHERE id IN (%s)' % ','.join(map(str, ids or [0]))))\n"
            "assert users == {'app', 'report'} and len(ids) == 17, (users, len(ids))")),
    ],
    hidden=[
        ("replication and scheduler threads are never candidates", test(
            "bad = rows(\"SELECT p.user FROM processlist p JOIN kill_candidates k ON k.id = p.id WHERE p.user IN ('repl','system user','event_scheduler','root')\")\n"
            "assert bad == [], bad")),
        ("a session idle for exactly wait_timeout is not killed", test(
            "db.execute(\"INSERT INTO processlist(user, host, command, time_s) VALUES ('x', 'h', 'Sleep', 300), ('x', 'h', 'Sleep', 301)\")\n"
            "ids = [x[0] for x in rows('SELECT id FROM kill_candidates')]\n"
            "assert scalar(\"SELECT time_s FROM processlist WHERE id = ?\", (max(ids),)) == 301 and 300 not in [scalar('SELECT time_s FROM processlist WHERE id = ?', (i,)) for i in ids if i > 26]")),
        ("the timeout comes from the variable", test(
            "db.execute(\"UPDATE variables SET value = 1000 WHERE name = 'wait_timeout'\")\n"
            "t = [scalar('SELECT time_s FROM processlist WHERE id = ?', (i[0],)) for i in rows('SELECT id FROM kill_candidates')]\n"
            "assert t and min(t) > 1000, t")),
        ("the percentage follows max_connections", test(
            "db.execute(\"UPDATE variables SET value = 200 WHERE name = 'max_connections'\")\n"
            "assert rows('SELECT user FROM connection_share') == []   # app is now 10%")),
        ("a second heavy user is listed", test(
            "db.execute(\"UPDATE variables SET value = 8 WHERE name = 'max_connections'\")\n"
            "r = dict((x[0], x[1]) for x in rows('SELECT user, total FROM connection_share'))\n"
            "assert r == {'app': 20, 'report': 2}, r")),
        ("exactly 20 percent counts", test(
            "db.execute(\"UPDATE variables SET value = 10 WHERE name = 'max_connections'\")\n"
            "r = dict((x[0], x[3]) for x in rows('SELECT user, total, sleeping, pct_of_max FROM connection_share'))\n"
            "assert 'report' in r and r['report'] == 20.0, r")),
        ("the snapshot has its internal threads", test("assert scalar('SELECT COUNT(*) FROM processlist') >= 26")),
    ],
    hints=[
        "Not every processlist row is a client. Identify the replication dump thread, the replica's 'system user' thread and the event_scheduler daemon before counting anything.",
        "A user's share is 100.0 * client connections / max_connections, with max_connections read from variables, and only shares of 20 or more are listed.",
        "'Safe to kill' is narrower than 'Sleep': idle strictly longer than the wait_timeout variable, and not owned by system user, event_scheduler, repl or root.",
        "Filter the server threads in WHERE (by command and user), count sleepers with SUM(CASE WHEN command = 'Sleep' ...), and test the percentage in HAVING.",
        "In solution.sql: connection_share(user, total, sleeping, pct_of_max) grouped by user with WHERE command NOT IN ('Binlog Dump','Connect','Daemon') and HAVING pct >= 20; kill_candidates: command = 'Sleep' AND time_s > (SELECT value FROM variables WHERE name = 'wait_timeout') AND user NOT IN ('system user','event_scheduler','repl','root').",
    ],
    solution=_R10,
    shortcuts=[
        ("kill every sleeping session", "CREATE VIEW connection_share AS SELECT user, COUNT(*) AS total, SUM(command='Sleep') AS sleeping, 100.0*COUNT(*)/100 AS pct_of_max FROM processlist GROUP BY user HAVING pct_of_max >= 20;\nCREATE VIEW kill_candidates AS SELECT id FROM processlist WHERE command = 'Sleep';\n"),
    ],
    engine=ENGINE_MODEL,
    tags=["connections", "processlist", "max_connections", "operations"],
    learn=["Read a processlist like an operator: clients versus server threads",
           "Compute connection share against max_connections",
           "Define 'safe to kill' conservatively and from configuration"],
    limits=["The processlist is a written snapshot, not SHOW PROCESSLIST; thread pooling and max_user_connections limits are not modelled."],
)

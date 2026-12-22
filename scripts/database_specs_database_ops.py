"""Database administration labs that cross engines: porting scripts between the MySQL and PostgreSQL dialects (the stand-in engines reject the
other engine's syntax with its own error text), backup planning, index audits, capacity, replication incidents, retention and pool sizing.
Labs with a `dialect` run on apps/labs/sql_dialect.py; the others on real SQLite."""
from database_lab_common import seq, test

TECH = "database"
ENGINE_SQLITE = (
    "A real SQLite engine (Python's sqlite3): the tables below stand in for the metadata a database administrator would query (backup catalogue, index usage statistics, "
    "capacity samples). Check Solution applies the read-only fixture and your solution.sql, then runs hidden queries against the result."
)
ENGINE_PG = (
    "A PostgreSQL 16 dialect layer on SQLite (a stand-in, not a PostgreSQL server): PostgreSQL syntax (SERIAL, ::casts, ILIKE, RETURNING, ON CONFLICT, string_agg) is accepted "
    "and translated; MySQL syntax (backticks, AUTO_INCREMENT, IFNULL, ON DUPLICATE KEY, GROUP_CONCAT) is rejected with PostgreSQL's own syntax error."
)
ENGINE_MY = (
    "A MySQL 8.0 dialect layer on SQLite (a stand-in, not a MySQL server): MySQL syntax (AUTO_INCREMENT, backticks, IFNULL, ON DUPLICATE KEY UPDATE, GROUP_CONCAT) is accepted "
    "and translated; PostgreSQL syntax (:: casts, ILIKE, RETURNING, SERIAL, ON CONFLICT, string_agg) is rejected with MySQL's own ERROR 1064."
)
LIMITS_SQLITE = ["Real SQLite in memory. The metadata tables are modelled facts written for the lab, not the output of a live server."]
LIMITS_DIALECT = [
    "This is a dialect layer on SQLite, not the real server: types, the optimizer and many functions are not modelled; unsupported statements fail with the real server's error text.",
    "Only syntax listed in the lab is translated; anything else the real server would accept may be rejected here.",
]
LABS = []


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE_SQLITE)
    kw.setdefault("shortcuts", [])
    kw.setdefault("limits", LIMITS_SQLITE)
    LABS.append(kw)


# ---------------------------------------------------------------------------------------------------------------------
# 1. port a MySQL script to PostgreSQL
# ---------------------------------------------------------------------------------------------------------------------
_MY_SCRIPT = """CREATE TABLE `products` (
  `id` INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  `sku` VARCHAR(20) NOT NULL,
  `name` VARCHAR(80) NOT NULL,
  `price_cents` INT NOT NULL,
  UNIQUE KEY `uq_sku` (`sku`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO `products` (`sku`, `name`, `price_cents`) VALUES ('A1', 'Widget', 1000), ('B2', 'Gadget', 2500), ('C3', 'Doohickey', 700);

INSERT INTO `products` (`sku`, `name`, `price_cents`) VALUES ('A1', 'Widget v2', 1100)
  ON DUPLICATE KEY UPDATE `name` = VALUES(`name`), `price_cents` = VALUES(`price_cents`);

CREATE VIEW `catalogue` AS
  SELECT `sku`, IFNULL(`name`, 'unnamed') AS `label`, `price_cents` FROM `products` ORDER BY `price_cents` DESC LIMIT 0, 2;

CREATE VIEW `sku_list` AS SELECT GROUP_CONCAT(`sku` ORDER BY `sku` SEPARATOR ',') AS skus FROM `products`;
"""
add(
    slug="database-port-mysql-script-to-postgresql",
    title="Migrating to PostgreSQL: the MySQL install script fails on its first line",
    difficulty="medium", minutes=25, xp=190,
    summary="Rewrite a MySQL schema-and-data script in PostgreSQL syntax: identity column, quoting, upsert, COALESCE, LIMIT/OFFSET and string_agg.",
    symptom=(
        "The team is moving the product catalogue from MySQL to PostgreSQL. The install script in solution.sql fails with ERROR: syntax error at or near \"`\". "
        "Every construct that is MySQL-only has to be rewritten, not just the first one."
    ),
    instructions=(
        "The starter solution.sql is the MySQL script (it is not valid PostgreSQL). Port it so that, on PostgreSQL, it produces the same result:\n"
        "  - table products with an auto-generated integer id, unique sku, name and price_cents;\n"
        "  - the three products, with sku A1 upserted to name 'Widget v2' and price 1100 (so 3 rows);\n"
        "  - view catalogue(sku, label, price_cents): the 2 most expensive products (offset 0, limit 2) with COALESCE for a missing name;\n"
        "  - view sku_list with one column skus: 'A1,B2,C3' (an aggregated, ordered list).\n"
        "Run it in the Console first: every error you get is PostgreSQL's real syntax error for that construct."
    ),
    files=[
        {"path": "solution.sql", "content": _MY_SCRIPT, "readonly": False},
    ],
    visible=[("the script runs and creates 3 products", test("assert rows('SELECT COUNT(*) FROM products')[0][0] == 3")),
             ("A1 was upserted", test("assert rows(\"SELECT name, price_cents FROM products WHERE sku = 'A1'\") == [('Widget v2', 1100)]"))],
    hidden=[
        ("catalogue lists the two most expensive", test("assert rows('SELECT sku, label, price_cents FROM catalogue ORDER BY price_cents DESC') == [('B2','Gadget',2500),('A1','Widget v2',1100)]")),
        ("sku_list aggregates in order", test("assert rows('SELECT skus FROM sku_list') == [('A1,B2,C3',)]")),
        ("the id is generated", test("sql(\"INSERT INTO products (sku, name, price_cents) VALUES ('D4', 'Thing', 1)\")\nassert rows(\"SELECT id FROM products WHERE sku = 'D4'\")[0][0] == 4")),
        ("sku stays unique", test("e = sql_err(\"INSERT INTO products (sku, name, price_cents) VALUES ('A1', 'dup', 1)\")\nassert e and 'duplicate key' in e, e")),
        ("it is PostgreSQL syntax, not MySQL", test("script = '\\n'.join(engine.history)\nassert '`' not in script and 'AUTO_INCREMENT' not in script.upper() and 'IFNULL' not in script.upper() and 'ON DUPLICATE KEY' not in script.upper() and 'GROUP_CONCAT' not in script.upper()")),
    ],
    hints=[
        "Run the starter in the Console: ERROR:  syntax error at or near \"`\". PostgreSQL quotes identifiers with double quotes (or not at all); backticks are MySQL only. Dropping the quotes is simplest here.",
        "AUTO_INCREMENT, UNSIGNED, ENGINE=... and UNIQUE KEY name (col) are MySQL. In PostgreSQL: id SERIAL PRIMARY KEY (or GENERATED ALWAYS AS IDENTITY), sku VARCHAR(20) NOT NULL UNIQUE, and no table options.",
        "INSERT ... ON DUPLICATE KEY UPDATE x = VALUES(x) becomes INSERT ... ON CONFLICT (sku) DO UPDATE SET name = EXCLUDED.name, price_cents = EXCLUDED.price_cents.",
        "IFNULL(a, b) is COALESCE(a, b). LIMIT 0, 2 (offset, count) is LIMIT 2 OFFSET 0.",
        "GROUP_CONCAT(sku ORDER BY sku SEPARATOR ',') is string_agg(sku, ',' ORDER BY sku) in PostgreSQL (the stand-in accepts string_agg(sku, ',') over an ordered subquery).",
    ],
    solution=(
        "CREATE TABLE products (\n  id SERIAL PRIMARY KEY,\n  sku VARCHAR(20) NOT NULL UNIQUE,\n  name VARCHAR(80) NOT NULL,\n  price_cents INT NOT NULL\n);\n\n"
        "INSERT INTO products (sku, name, price_cents) VALUES ('A1', 'Widget', 1000), ('B2', 'Gadget', 2500), ('C3', 'Doohickey', 700);\n\n"
        "INSERT INTO products (sku, name, price_cents) VALUES ('A1', 'Widget v2', 1100)\n  ON CONFLICT (sku) DO UPDATE SET name = EXCLUDED.name, price_cents = EXCLUDED.price_cents;\n\n"
        "CREATE VIEW catalogue AS\n  SELECT sku, COALESCE(name, 'unnamed') AS label, price_cents FROM products ORDER BY price_cents DESC LIMIT 2 OFFSET 0;\n\n"
        "CREATE VIEW sku_list AS SELECT string_agg(sku, ',') AS skus FROM (SELECT sku FROM products ORDER BY sku) s;\n"
    ),
    shortcuts=[
        ("leave the MySQL script as it is", _MY_SCRIPT),
        ("fix only the quoting", _MY_SCRIPT.replace("`", "")),
        ("keep AUTO_INCREMENT and IFNULL", "CREATE TABLE products (id INT AUTO_INCREMENT PRIMARY KEY, sku VARCHAR(20) UNIQUE, name VARCHAR(80), price_cents INT);\n"),
        ("no upsert: insert A1 twice", "CREATE TABLE products (id SERIAL PRIMARY KEY, sku VARCHAR(20) NOT NULL UNIQUE, name VARCHAR(80) NOT NULL, price_cents INT NOT NULL);\nINSERT INTO products (sku, name, price_cents) VALUES ('A1', 'Widget', 1000), ('B2', 'Gadget', 2500), ('C3', 'Doohickey', 700);\nINSERT INTO products (sku, name, price_cents) VALUES ('A1', 'Widget v2', 1100);\n"),
    ],
    engine=ENGINE_PG, dialect="postgresql", os="FixitLab SQL console: PostgreSQL 16 dialect layer on SQLite", limits=LIMITS_DIALECT,
    tags=["migration", "dialect", "mysql-to-postgresql", "upsert"],
    learn=["Recognise the MySQL-only constructs and their PostgreSQL equivalents",
           "Rewrite identity columns, upserts, NULL handling, paging and string aggregation",
           "Use the engine's own syntax errors to find what is left"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 2. port a PostgreSQL script to MySQL
# ---------------------------------------------------------------------------------------------------------------------
_PG_SCRIPT = """CREATE TABLE customers (
  id SERIAL PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  full_name TEXT NOT NULL,
  credit_limit NUMERIC(10,2) NOT NULL
);

INSERT INTO customers (email, full_name, credit_limit) VALUES ('ann@example.com', 'Ann Lee', '500.00'::numeric), ('BO@Example.com', 'Bo Park', '1200.50'::numeric);

INSERT INTO customers (email, full_name, credit_limit) VALUES ('ann@example.com', 'Ann Lee-Smith', 750)
  ON CONFLICT (email) DO UPDATE SET full_name = EXCLUDED.full_name, credit_limit = EXCLUDED.credit_limit;

CREATE VIEW example_customers AS SELECT id, full_name FROM customers WHERE email ILIKE '%@example.com';

CREATE VIEW limits AS SELECT string_agg(full_name, '; ') AS names, SUM(credit_limit::int) AS total_limit FROM customers;
"""
add(
    slug="database-port-postgresql-script-to-mysql",
    title="Moving a PostgreSQL script to MySQL: casts, ILIKE, SERIAL, upsert and string_agg",
    difficulty="medium", minutes=25, xp=190,
    summary="Rewrite a PostgreSQL script in MySQL syntax and confirm MySQL's own errors on the constructs it does not have.",
    symptom=(
        "A reporting job written for PostgreSQL has to run on the MySQL replica of a partner. The first statement already fails with ERROR 1064 near the :: cast, and ILIKE, "
        "ON CONFLICT and string_agg will fail too."
    ),
    instructions=(
        "The starter solution.sql is PostgreSQL. Port it so that on MySQL it produces:\n"
        "  - table customers with an auto-increment id, unique email, full_name and credit_limit (DECIMAL);\n"
        "  - both customers, with ann@example.com upserted to 'Ann Lee-Smith' and 750 (so 2 rows);\n"
        "  - view example_customers(id, full_name): customers whose email ends with @example.com, case-insensitively;\n"
        "  - view limits with names ('Ann Lee-Smith; Bo Park') and total_limit (the sum of the limits as whole numbers).\n"
        "MySQL has no :: cast, ILIKE, ON CONFLICT, SERIAL or string_agg."
    ),
    files=[{"path": "solution.sql", "content": _PG_SCRIPT, "readonly": False}],
    visible=[("two customers exist and ann was upserted", test("assert rows(\"SELECT COUNT(*), MAX(full_name) FROM customers WHERE full_name LIKE 'Ann%'\") == [(1, 'Ann Lee-Smith')]\nassert rows('SELECT COUNT(*) FROM customers')[0][0] == 2"))],
    hidden=[
        ("the view finds both mixed-case addresses", test("assert sorted(rows('SELECT full_name FROM example_customers')) == [('Ann Lee-Smith',), ('Bo Park',)]")),
        ("limits aggregates names and the total", test("r = rows('SELECT names, total_limit FROM limits')[0]\nassert r[0] in ('Ann Lee-Smith; Bo Park', 'Bo Park; Ann Lee-Smith') and int(r[1]) == 1950, r")),
        ("the id is auto-generated", test("sql(\"INSERT INTO customers (email, full_name, credit_limit) VALUES ('cy@x.com', 'Cy', 1)\")\nassert rows(\"SELECT id FROM customers WHERE email = 'cy@x.com'\")[0][0] == 3")),
        ("email stays unique", test("e = sql_err(\"INSERT INTO customers (email, full_name, credit_limit) VALUES ('ann@example.com', 'x', 1)\")\nassert e and e.startswith('ERROR 1062'), e")),
        ("it is MySQL syntax, not PostgreSQL", test("script = '\\n'.join(engine.history)\nassert '::' not in script and 'ILIKE' not in script.upper() and 'ON CONFLICT' not in script.upper() and 'STRING_AGG' not in script.upper() and 'SERIAL' not in script.upper()")),
    ],
    hints=[
        "Run the starter in the Console and read MySQL's ERROR 1064 near '::numeric'. MySQL casts with CAST(x AS DECIMAL(10,2)); a plain numeric literal needs no cast at all.",
        "SERIAL becomes id INT AUTO_INCREMENT PRIMARY KEY. TEXT NOT NULL UNIQUE is not allowed on a TEXT column in real MySQL without a key length: use VARCHAR(255) for email.",
        "ON CONFLICT (email) DO UPDATE SET x = EXCLUDED.x becomes ON DUPLICATE KEY UPDATE x = VALUES(x).",
        "ILIKE does not exist: MySQL's LIKE is case-insensitive for the default collations, so email LIKE '%@example.com' is enough.",
        "string_agg(full_name, '; ') is GROUP_CONCAT(full_name SEPARATOR '; '). credit_limit::int is CAST(credit_limit AS SIGNED).",
    ],
    solution=(
        "CREATE TABLE customers (\n  id INT AUTO_INCREMENT PRIMARY KEY,\n  email VARCHAR(255) NOT NULL UNIQUE,\n  full_name VARCHAR(255) NOT NULL,\n  credit_limit DECIMAL(10,2) NOT NULL\n);\n\n"
        "INSERT INTO customers (email, full_name, credit_limit) VALUES ('ann@example.com', 'Ann Lee', 500.00), ('BO@Example.com', 'Bo Park', 1200.50);\n\n"
        "INSERT INTO customers (email, full_name, credit_limit) VALUES ('ann@example.com', 'Ann Lee-Smith', 750)\n  ON DUPLICATE KEY UPDATE full_name = VALUES(full_name), credit_limit = VALUES(credit_limit);\n\n"
        "CREATE VIEW example_customers AS SELECT id, full_name FROM customers WHERE email LIKE '%@example.com';\n\n"
        "CREATE VIEW limits AS SELECT GROUP_CONCAT(full_name SEPARATOR '; ') AS names, SUM(CAST(credit_limit AS SIGNED)) AS total_limit FROM customers;\n"
    ),
    shortcuts=[
        ("leave the PostgreSQL script as it is", _PG_SCRIPT),
        ("fix only the cast", _PG_SCRIPT.replace("'500.00'::numeric", "500.00").replace("'1200.50'::numeric", "1200.50")),
        ("drop the upsert and the views", "CREATE TABLE customers (id INT AUTO_INCREMENT PRIMARY KEY, email VARCHAR(255) NOT NULL UNIQUE, full_name VARCHAR(255) NOT NULL, credit_limit DECIMAL(10,2) NOT NULL);\nINSERT INTO customers (email, full_name, credit_limit) VALUES ('ann@example.com', 'Ann Lee-Smith', 750), ('BO@Example.com', 'Bo Park', 1200.50);\n"),
    ],
    engine=ENGINE_MY, dialect="mysql", os="FixitLab SQL console: MySQL 8.0 dialect layer on SQLite", limits=LIMITS_DIALECT,
    tags=["migration", "dialect", "postgresql-to-mysql", "upsert"],
    learn=["Recognise the PostgreSQL-only constructs and their MySQL equivalents",
           "Rewrite casts, case-insensitive matching, upserts and aggregation",
           "Account for MySQL's key-length rule for unique text columns"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 3. point-in-time recovery plan from the backup catalogue
# ---------------------------------------------------------------------------------------------------------------------
_F3 = """
CREATE TABLE backups (id INTEGER PRIMARY KEY, taken_at TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('full', 'incremental')), file TEXT NOT NULL, verified INTEGER NOT NULL);
INSERT INTO backups (id, taken_at, kind, file, verified) VALUES
  (1, '2026-10-18 02:00:00', 'full',        'full-1018.tar',   1),
  (2, '2026-10-19 02:00:00', 'incremental', 'inc-1019.tar',    1),
  (3, '2026-10-20 02:00:00', 'incremental', 'inc-1020.tar',    0),
  (4, '2026-10-21 02:00:00', 'incremental', 'inc-1021.tar',    1),
  (5, '2026-10-25 02:00:00', 'full',        'full-1025.tar',   1),
  (6, '2026-10-26 02:00:00', 'incremental', 'inc-1026.tar',    1);
CREATE TABLE binlogs (file TEXT PRIMARY KEY, first_event_at TEXT NOT NULL, last_event_at TEXT NOT NULL);
INSERT INTO binlogs VALUES
  ('binlog.000101', '2026-10-25 02:00:05', '2026-10-25 14:00:00'), ('binlog.000102', '2026-10-25 14:00:01', '2026-10-26 02:00:00'),
  ('binlog.000103', '2026-10-26 02:00:01', '2026-10-26 13:10:00'), ('binlog.000104', '2026-10-26 13:10:01', '2026-10-26 15:30:00');
CREATE TABLE restore_request (target_time TEXT NOT NULL);
INSERT INTO restore_request VALUES ('2026-10-26 14:55:00');
"""
add(
    slug="database-pitr-restore-plan-from-catalogue",
    title="Restore to 14:55 yesterday: which backups and binary logs, in which order, and is the chain intact?",
    difficulty="hard", minutes=30, xp=230,
    summary="Build the point-in-time restore plan from the backup catalogue: the newest verified full backup before the target, the incrementals that form an unbroken verified chain, then the binary logs that cover the rest, and report what makes the plan unsafe.",
    symptom=(
        "A bad DELETE ran at 14:57 and the target is 14:55 on 2026-10-26. The catalogue has weekly full and daily incremental backups, one incremental that failed verification, "
        "and binary logs. The runbook is 'restore the last full, apply incrementals, replay binlogs to the target', but nobody has written the plan as data."
    ),
    instructions=(
        "Create a view restore_plan(step, kind, file) with the exact ordered list to execute:\n"
        "  - step 1: the newest VERIFIED full backup taken before the target time (restore_request.target_time);\n"
        "  - then the incremental backups that form an unbroken verified chain: those taken after that full and before the target, oldest first, stopping BEFORE the first incremental that "
        "failed verification (an incremental cannot be applied after a missing one);\n"
        "  - then every binary log that overlaps the interval from the last restored backup's time to the target (it ends after that time and starts before the target), oldest first, kind 'binlog'.\n"
        "Steps are numbered 1, 2, 3 ... Also create plan_problems(problem), one row per reason the plan is unsafe: 'unverified backup <file>' for each unverified incremental taken between the chosen full and the "
        "target, and 'no binary log covers <last restored time> to <target>' when the last restored backup is older than the target and no binary log overlaps that interval.\n\n"
        "Expected here: full-1025.tar, inc-1026.tar, binlog.000103, binlog.000104 and no problems."
    ),
    files=[
        {"path": "schema.sql", "content": _F3.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE VIEW restore_plan AS ...   (read restore_request.target_time, do not hard-code the time)\n-- CREATE VIEW plan_problems AS ...\n", "readonly": False},
    ],
    visible=[("the plan lists the right files in order", test("assert rows('SELECT step, kind, file FROM restore_plan ORDER BY step') == [(1,'full','full-1025.tar'),(2,'incremental','inc-1026.tar'),(3,'binlog','binlog.000103'),(4,'binlog','binlog.000104')]")),
             ("no problems for this target", test("assert rows('SELECT problem FROM plan_problems') == []"))],
    hidden=[
        ("a broken chain stops at the unverified incremental and is reported", test(
            "db.execute(\"UPDATE restore_request SET target_time = '2026-10-21 12:00:00'\")\n"
            "assert [x[0] for x in rows('SELECT file FROM restore_plan ORDER BY step')] == ['full-1018.tar', 'inc-1019.tar']\n"
            "pr = sorted(x[0] for x in rows('SELECT problem FROM plan_problems'))\n"
            "assert pr == ['no binary log covers 2026-10-19 02:00:00 to 2026-10-21 12:00:00', 'unverified backup inc-1020.tar'], pr")),
        ("an unverified full is never chosen", test("db.execute(\"UPDATE backups SET verified = 0 WHERE id = 5\")\nassert rows('SELECT file FROM restore_plan WHERE step = 1') == [('full-1018.tar',)]")),
        ("steps are consecutive from 1", test("s = [x[0] for x in rows('SELECT step FROM restore_plan ORDER BY step')]\nassert s == list(range(1, len(s) + 1)), s")),
        ("the plan follows restore_request, not a literal time", test("db.execute(\"UPDATE restore_request SET target_time = '2026-10-26 01:00:00'\")\nassert [x[0] for x in rows('SELECT file FROM restore_plan ORDER BY step')] == ['full-1025.tar', 'binlog.000101', 'binlog.000102']")),
        ("tables untouched", test("assert scalar('SELECT COUNT(*) FROM backups') == 6 and scalar('SELECT COUNT(*) FROM binlogs') == 4")),
    ],
    hints=[
        "Break it into pieces. The full: SELECT id, taken_at FROM backups WHERE kind = 'full' AND verified = 1 AND taken_at < (SELECT target_time FROM restore_request) ORDER BY taken_at DESC LIMIT 1. Make it a view (chosen_full) so the later pieces can use it.",
        "Incrementals: kind = 'incremental', taken_at after the full and before the target, and NOT after the first unverified one: first_break = (SELECT MIN(taken_at) FROM backups WHERE kind = 'incremental' AND verified = 0 AND taken_at > full.taken_at); keep rows with taken_at < first_break when it is not NULL.",
        "The binary logs start where the last restored backup ends: last_restored = the later of the full's time and the last chained incremental's time. A log is needed when last_event_at > last_restored AND first_event_at < target.",
        "Number the steps with ROW_NUMBER() OVER (ORDER BY phase, t) where phase is 1 for the full, 2 for incrementals, 3 for binlogs (UNION ALL the three parts).",
        "plan_problems has two sources: unverified incrementals between the full and the target, and a gap row when NOT EXISTS (a binlog overlapping last_restored..target) and last_restored < target. Build the text with || so it names the file or the times.",
    ],
    solution=(
        "CREATE VIEW chosen_full AS SELECT id, taken_at, file FROM backups WHERE kind = 'full' AND verified = 1 AND taken_at < (SELECT target_time FROM restore_request) ORDER BY taken_at DESC LIMIT 1;\n\n"
        "CREATE VIEW chain AS\nSELECT b.taken_at, b.file FROM backups b, chosen_full f\n WHERE b.kind = 'incremental' AND b.verified = 1 AND b.taken_at > f.taken_at AND b.taken_at < (SELECT target_time FROM restore_request)\n"
        "   AND b.taken_at < COALESCE((SELECT MIN(x.taken_at) FROM backups x WHERE x.kind = 'incremental' AND x.verified = 0 AND x.taken_at > f.taken_at), '9999-12-31');\n\n"
        "CREATE VIEW last_restored AS SELECT MAX(t) AS t FROM (SELECT taken_at AS t FROM chosen_full UNION ALL SELECT taken_at FROM chain);\n\n"
        "CREATE VIEW restore_plan AS\nWITH parts AS (\n  SELECT 1 AS phase, taken_at AS t, 'full' AS kind, file FROM chosen_full\n  UNION ALL SELECT 2, taken_at, 'incremental', file FROM chain\n  UNION ALL\n"
        "  SELECT 3, first_event_at, 'binlog', file FROM binlogs WHERE last_event_at > (SELECT t FROM last_restored) AND first_event_at < (SELECT target_time FROM restore_request)\n)\n"
        "SELECT ROW_NUMBER() OVER (ORDER BY phase, t) AS step, kind, file FROM parts;\n\n"
        "CREATE VIEW plan_problems AS\nSELECT 'unverified backup ' || b.file AS problem FROM backups b, chosen_full f\n WHERE b.kind = 'incremental' AND b.verified = 0 AND b.taken_at > f.taken_at AND b.taken_at < (SELECT target_time FROM restore_request)\n"
        "UNION ALL\nSELECT 'no binary log covers ' || (SELECT t FROM last_restored) || ' to ' || (SELECT target_time FROM restore_request)\n WHERE (SELECT t FROM last_restored) < (SELECT target_time FROM restore_request)\n"
        "   AND NOT EXISTS (SELECT 1 FROM binlogs WHERE last_event_at > (SELECT t FROM last_restored) AND first_event_at < (SELECT target_time FROM restore_request));\n"
    ),
    shortcuts=[
        ("hard-coded plan", "CREATE VIEW restore_plan AS SELECT 1 AS step, 'full' AS kind, 'full-1025.tar' AS file UNION ALL SELECT 2,'incremental','inc-1026.tar' UNION ALL SELECT 3,'binlog','binlog.000103' UNION ALL SELECT 4,'binlog','binlog.000104';\nCREATE VIEW plan_problems AS SELECT 'x' AS problem WHERE 0;\n"),
        ("ignore verification", "CREATE VIEW restore_plan AS SELECT ROW_NUMBER() OVER (ORDER BY taken_at) AS step, kind, file FROM backups WHERE taken_at < (SELECT target_time FROM restore_request);\nCREATE VIEW plan_problems AS SELECT 'x' AS problem WHERE 0;\n"),
        ("all binary logs", "CREATE VIEW restore_plan AS SELECT ROW_NUMBER() OVER (ORDER BY first_event_at) AS step, 'binlog' AS kind, file FROM binlogs;\nCREATE VIEW plan_problems AS SELECT 'x' AS problem WHERE 0;\n"),
        ("skip the broken incremental but keep chaining", "CREATE VIEW chosen_full AS SELECT id, taken_at, file FROM backups WHERE kind = 'full' AND verified = 1 AND taken_at < (SELECT target_time FROM restore_request) ORDER BY taken_at DESC LIMIT 1;\nCREATE VIEW restore_plan AS WITH parts AS (SELECT 1 AS phase, taken_at AS t, 'full' AS kind, file FROM chosen_full UNION ALL SELECT 2, b.taken_at, 'incremental', b.file FROM backups b, chosen_full f WHERE b.kind='incremental' AND b.verified=1 AND b.taken_at > f.taken_at AND b.taken_at < (SELECT target_time FROM restore_request)) SELECT ROW_NUMBER() OVER (ORDER BY phase, t) AS step, kind, file FROM parts;\nCREATE VIEW plan_problems AS SELECT 'x' AS problem WHERE 0;\n"),
    ],
    tags=["backup", "point-in-time-recovery", "restore-plan", "window-functions"],
    learn=["Choose the newest verified full backup and an unbroken incremental chain",
           "Select the binary logs that overlap the interval to the target time",
           "Report why a plan is unsafe: a broken chain or a gap in the logs"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 4. index audit: drop what is unused, keep what constraints and foreign keys need
# ---------------------------------------------------------------------------------------------------------------------
_F4 = f"""
CREATE TABLE customers (id INTEGER PRIMARY KEY, email TEXT NOT NULL, region TEXT NOT NULL);
CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), status TEXT NOT NULL, created_at TEXT NOT NULL, total_cents INTEGER NOT NULL);
INSERT INTO customers {seq(300)} SELECT n, 'c' || n || '@x.com', 'r' || (n % 5) FROM seq;
INSERT INTO orders {seq(3000)} SELECT n, 1 + n % 300, CASE WHEN n % 3 = 0 THEN 'open' ELSE 'paid' END, '2026-' || substr('0' || (1 + n % 12), -2) || '-01', 100 + n FROM seq;
CREATE UNIQUE INDEX uq_customers_email ON customers (email);
CREATE INDEX idx_customers_region ON customers (region);
CREATE INDEX idx_orders_customer ON orders (customer_id);
CREATE INDEX idx_orders_customer_created ON orders (customer_id, created_at);
CREATE INDEX idx_orders_status ON orders (status);
CREATE INDEX idx_orders_created ON orders (created_at);
CREATE INDEX idx_orders_total ON orders (total_cents);
CREATE TABLE index_usage (index_name TEXT PRIMARY KEY, scans_90d INTEGER NOT NULL, note TEXT);
INSERT INTO index_usage VALUES
  ('uq_customers_email', 0, 'enforces uniqueness of email'), ('idx_customers_region', 0, NULL), ('idx_orders_customer', 12, 'prefix of idx_orders_customer_created'),
  ('idx_orders_customer_created', 48210, 'customer history page'), ('idx_orders_status', 3, 'low selectivity: 2 values'), ('idx_orders_created', 0, NULL), ('idx_orders_total', 0, NULL);
"""
add(
    slug="database-index-audit-drop-the-dead-weight",
    title="Seven indexes, writes are slow: drop the dead weight without breaking uniqueness or the order history page",
    difficulty="medium", minutes=25, xp=190,
    summary="Use scan counts and the index definitions to drop unused and redundant indexes, keeping the unique constraint and the one that serves the busy query (and the foreign key).",
    symptom=(
        "Inserts into orders maintain six secondary indexes. index_usage shows which ones were scanned in the last 90 days. Some indexes are unused, one is a prefix of another, "
        "and one enforces a business rule even though it is never scanned."
    ),
    instructions=(
        "Read index_usage and the index definitions (PRAGMA index_list / index_info or sqlite_master). In solution.sql DROP the indexes that only cost writes, so that afterwards:\n"
        "  - uq_customers_email is kept (it enforces uniqueness);\n"
        "  - idx_orders_customer_created is kept: it serves the history page AND, as its first column is customer_id, the foreign key lookups;\n"
        "  - the redundant prefix index, the unused indexes and the useless low-selectivity indexes are dropped;\n"
        "  - the query `SELECT * FROM orders WHERE customer_id = 7 ORDER BY created_at` still uses an index, and deleting a customer's orders by customer_id does too;\n"
        "  - no data changes."
    ),
    files=[
        {"path": "schema.sql", "content": _F4.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- SELECT * FROM index_usage ORDER BY scans_90d;\n-- DROP INDEX ...;\n", "readonly": False},
    ],
    visible=[("the unique index survived", test("assert 'uq_customers_email' in indexes('customers')")),
             ("the history query still uses an index", test("p = plan('SELECT * FROM orders WHERE customer_id = 7 ORDER BY created_at')\nassert 'idx_orders_customer_created' in p and 'TEMP B-TREE' not in p, p"))],
    hidden=[
        ("exactly the useful indexes remain on orders", test("assert sorted(i for i in indexes('orders') if 'autoindex' not in i) == ['idx_orders_customer_created']")),
        ("customers keeps only the unique index", test("assert sorted(i for i in indexes('customers') if 'autoindex' not in i) == ['uq_customers_email']")),
        ("uniqueness is still enforced", test("assert raises(\"INSERT INTO customers VALUES (9999, 'c1@x.com', 'r1')\")")),
        ("deleting by customer uses an index", test("p = plan('DELETE FROM orders WHERE customer_id = 7')\nassert 'USING' in p and 'INDEX' in p, p")),
        ("no data was changed", test("assert scalar('SELECT COUNT(*) FROM orders') == 3000 and scalar('SELECT COUNT(*) FROM customers') == 300")),
    ],
    hints=[
        "SELECT * FROM index_usage ORDER BY scans_90d; and PRAGMA index_list(orders). An index with 0 scans costs every INSERT and UPDATE and helps no query. Check each index's note too.",
        "idx_orders_customer (customer_id) is a prefix of idx_orders_customer_created (customer_id, created_at): the longer one can answer everything the shorter one can, so the prefix is redundant. The history query needs the longer one (filter + sort).",
        "idx_orders_status has 3 scans and only two distinct values: a scan through half the table via the index is no better than reading the table. idx_orders_created and idx_orders_total are unused.",
        "Do NOT drop uq_customers_email: it has 0 scans because it enforces a rule, not because it is dead. And keep idx_orders_customer_created: without a (customer_id ...) index every parent delete scans orders.",
        "DROP INDEX idx_customers_region; DROP INDEX idx_orders_customer; DROP INDEX idx_orders_status; DROP INDEX idx_orders_created; DROP INDEX idx_orders_total;",
    ],
    solution="DROP INDEX idx_customers_region;\nDROP INDEX idx_orders_customer;\nDROP INDEX idx_orders_status;\nDROP INDEX idx_orders_created;\nDROP INDEX idx_orders_total;\n",
    shortcuts=[
        ("drop every index with zero scans (including the unique one)", "DROP INDEX uq_customers_email;\nDROP INDEX idx_customers_region;\nDROP INDEX idx_orders_created;\nDROP INDEX idx_orders_total;\n"),
        ("drop the busy index", "DROP INDEX idx_orders_customer_created;\nDROP INDEX idx_orders_status;\nDROP INDEX idx_orders_created;\nDROP INDEX idx_orders_total;\nDROP INDEX idx_customers_region;\n"),
        ("keep the prefix index", "DROP INDEX idx_customers_region;\nDROP INDEX idx_orders_status;\nDROP INDEX idx_orders_created;\nDROP INDEX idx_orders_total;\n"),
        ("drop everything", "DROP INDEX uq_customers_email;\nDROP INDEX idx_customers_region;\nDROP INDEX idx_orders_customer;\nDROP INDEX idx_orders_customer_created;\nDROP INDEX idx_orders_status;\nDROP INDEX idx_orders_created;\nDROP INDEX idx_orders_total;\n"),
    ],
    tags=["index", "audit", "write-amplification", "foreign-keys"],
    learn=["Separate unused, redundant and constraint-enforcing indexes",
           "Keep the index that serves both a hot query and the foreign key",
           "Verify the plans after dropping"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 5. capacity: days until the volume is full
# ---------------------------------------------------------------------------------------------------------------------
_F5 = f"""
CREATE TABLE volumes (db TEXT PRIMARY KEY, size_gb INTEGER NOT NULL);
INSERT INTO volumes VALUES ('orders', 500), ('events', 2000), ('archive', 4000), ('sessions', 100);
CREATE TABLE usage_samples (db TEXT NOT NULL, day TEXT NOT NULL, used_gb REAL NOT NULL, PRIMARY KEY (db, day));
INSERT INTO usage_samples (db, day, used_gb) {seq(30)} SELECT 'orders', date('2026-09-27', '+' || n || ' days'), 300 + n * 3.5 FROM seq;
INSERT INTO usage_samples (db, day, used_gb) {seq(30)} SELECT 'events', date('2026-09-27', '+' || n || ' days'), 900 + n * 31 + (n % 5) * 8 FROM seq;
INSERT INTO usage_samples (db, day, used_gb) {seq(30)} SELECT 'archive', date('2026-09-27', '+' || n || ' days'), 3000 + n * 0.5 FROM seq;
INSERT INTO usage_samples (db, day, used_gb) {seq(30)} SELECT 'sessions', date('2026-09-27', '+' || n || ' days'), CASE WHEN n <= 24 THEN 45 ELSE 45 + (n - 24) * 6 END FROM seq;
"""
add(
    slug="database-capacity-days-until-full",
    title="Which database volume fills first? Forecast from the last 7 days, not the last 30",
    difficulty="medium", minutes=25, xp=190,
    summary="Compute each volume's growth rate from the last 7 samples and the days left until it is full, so a recent change (sessions) is not averaged away.",
    symptom=(
        "The capacity dashboard averages growth over the whole month. The sessions volume looked safe at 0.2 GB per day, but it started growing at 6 GB per day last week "
        "and will fill within days. Orders and events are steady, archive is nearly flat."
    ),
    instructions=(
        "Create a view days_to_full(db, used_gb, growth_gb_per_day, days_left):\n"
        "  - used_gb is the latest sample; growth_gb_per_day is (latest used - used 6 days earlier) / 6 using the last 7 daily samples;\n"
        "  - days_left is (size_gb - used_gb) / growth_gb_per_day, rounded down to a whole number of days; for a volume that is not growing (growth <= 0) days_left is NULL;\n"
        "  - one row per volume, ordered in queries by days_left (smallest first, NULLs last)."
    ),
    files=[
        {"path": "schema.sql", "content": _F5.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE VIEW days_to_full AS ...\n", "readonly": False},
    ],
    visible=[("sessions is the first to fill", test("r = rows('SELECT db FROM days_to_full ORDER BY days_left IS NULL, days_left LIMIT 1')\nassert r == [('sessions',)], r"))],
    hidden=[
        ("growth is measured over the last 7 samples", test("r = {d: round(g, 2) for d, g in rows('SELECT db, growth_gb_per_day FROM days_to_full')}\nassert r['sessions'] == 6.0 and abs(r['orders'] - 3.5) < 0.01 and abs(r['archive'] - 0.5) < 0.01, r")),
        ("days left are whole days", test("r = {d: x for d, x in rows('SELECT db, days_left FROM days_to_full')}\nassert r['sessions'] == 3 and r['orders'] == 27, r\nassert all(v is None or isinstance(v, int) for v in r.values())")),
        ("latest usage is reported", test("r = {d: u for d, u in rows('SELECT db, used_gb FROM days_to_full')}\nassert abs(r['orders'] - (300 + 30 * 3.5)) < 0.01, r")),
        ("a shrinking volume has NULL days_left", test("db.execute(\"UPDATE usage_samples SET used_gb = 3100 - CAST(julianday(day) - julianday('2026-09-27') AS INTEGER) WHERE db = 'archive'\")\nassert rows(\"SELECT days_left FROM days_to_full WHERE db = 'archive'\") == [(None,)]")),
        ("one row per volume", test("assert scalar('SELECT COUNT(*) FROM days_to_full') == 4")),
    ],
    hints=[
        "For each db you need the latest day and the sample six days earlier. ROW_NUMBER() OVER (PARTITION BY db ORDER BY day DESC) numbers the samples newest first: rn = 1 is the latest, rn = 7 is six days earlier.",
        "Pivot the two samples with conditional aggregation: MAX(CASE WHEN rn = 1 THEN used_gb END) AS latest, MAX(CASE WHEN rn = 7 THEN used_gb END) AS week_ago. Growth is (latest - week_ago) / 6.",
        "Join volumes for size_gb. days_left = CAST((size_gb - latest) / growth AS INTEGER) when growth > 0, else NULL (a CASE expression).",
        "Do not average the whole month: the 30-day average hides the change on sessions; the last-7-samples window exposes it (6 GB per day).",
        "Verify: SELECT * FROM days_to_full ORDER BY days_left IS NULL, days_left; sessions first with a few days left.",
    ],
    solution=(
        "CREATE VIEW days_to_full AS\nWITH ranked AS (\n  SELECT db, day, used_gb, ROW_NUMBER() OVER (PARTITION BY db ORDER BY day DESC) AS rn FROM usage_samples\n),\n"
        "pivot AS (\n  SELECT db, MAX(CASE WHEN rn = 1 THEN used_gb END) AS latest, MAX(CASE WHEN rn = 7 THEN used_gb END) AS week_ago FROM ranked WHERE rn <= 7 GROUP BY db\n)\n"
        "SELECT p.db AS db, p.latest AS used_gb, (p.latest - p.week_ago) / 6.0 AS growth_gb_per_day,\n"
        "       CASE WHEN (p.latest - p.week_ago) / 6.0 > 0 THEN CAST((v.size_gb - p.latest) / ((p.latest - p.week_ago) / 6.0) AS INTEGER) END AS days_left\n"
        "FROM pivot p JOIN volumes v ON v.db = p.db;\n"
    ),
    shortcuts=[
        ("30 day average", "CREATE VIEW days_to_full AS SELECT u.db AS db, MAX(u.used_gb) AS used_gb, (MAX(u.used_gb) - MIN(u.used_gb)) / 29.0 AS growth_gb_per_day, CAST((v.size_gb - MAX(u.used_gb)) / ((MAX(u.used_gb) - MIN(u.used_gb)) / 29.0) AS INTEGER) AS days_left FROM usage_samples u JOIN volumes v ON v.db = u.db GROUP BY u.db;\n"),
        ("hard-coded", "CREATE VIEW days_to_full AS SELECT 'sessions' AS db, 81.0 AS used_gb, 6.0 AS growth_gb_per_day, 3 AS days_left UNION ALL SELECT 'orders', 405.0, 3.5, 27 UNION ALL SELECT 'events', 1900.0, 31.0, 3 UNION ALL SELECT 'archive', 3015.0, 0.5, 1970;\n"),
        ("ignore flat volumes", "CREATE VIEW days_to_full AS WITH r AS (SELECT db, used_gb, ROW_NUMBER() OVER (PARTITION BY db ORDER BY day DESC) AS rn FROM usage_samples), p AS (SELECT db, MAX(CASE WHEN rn=1 THEN used_gb END) AS latest, MAX(CASE WHEN rn=7 THEN used_gb END) AS week_ago FROM r WHERE rn<=7 GROUP BY db) SELECT p.db AS db, p.latest AS used_gb, (p.latest-p.week_ago)/6.0 AS growth_gb_per_day, CAST((v.size_gb-p.latest)/((p.latest-p.week_ago)/6.0) AS INTEGER) AS days_left FROM p JOIN volumes v ON v.db=p.db;\n"),
    ],
    tags=["capacity", "forecast", "window-functions", "monitoring"],
    learn=["Compute growth over a recent window instead of an all-time average",
           "Pivot ranked samples with conditional aggregation",
           "Handle non-growing volumes explicitly"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 6. replication lag incidents: consecutive samples above the threshold
# ---------------------------------------------------------------------------------------------------------------------
_F6 = """
CREATE TABLE lag_samples (replica TEXT NOT NULL, ts TEXT NOT NULL, lag_seconds INTEGER NOT NULL, PRIMARY KEY (replica, ts));
INSERT INTO lag_samples VALUES
 ('r1','2026-10-26 10:00:00',2),('r1','2026-10-26 10:01:00',3),('r1','2026-10-26 10:02:00',75),('r1','2026-10-26 10:03:00',140),('r1','2026-10-26 10:04:00',210),('r1','2026-10-26 10:05:00',90),
 ('r1','2026-10-26 10:06:00',4),('r1','2026-10-26 10:07:00',65),('r1','2026-10-26 10:08:00',3),('r1','2026-10-26 10:09:00',2),
 ('r2','2026-10-26 10:00:00',1),('r2','2026-10-26 10:01:00',1),('r2','2026-10-26 10:02:00',61),('r2','2026-10-26 10:03:00',62),('r2','2026-10-26 10:04:00',63),('r2','2026-10-26 10:05:00',2),
 ('r2','2026-10-26 10:06:00',2),('r2','2026-10-26 10:07:00',2),('r2','2026-10-26 10:08:00',500),('r2','2026-10-26 10:09:00',800);
"""
add(
    slug="database-replication-lag-incident-windows",
    title="The lag alert fires on every blip: report real incidents (3 or more consecutive minutes above 60 s)",
    difficulty="hard", minutes=30, xp=230,
    summary="Find runs of consecutive samples above the threshold with a gaps-and-islands query and report each incident's start, end, length and worst lag.",
    symptom=(
        "The pager fires whenever a single sample exceeds 60 seconds, including one-minute blips. The SRE team wants an incident report: only runs of at least three consecutive "
        "one-minute samples above 60 seconds count, and each should show how bad it got."
    ),
    instructions=(
        "Create a view lag_incidents(replica, started_at, ended_at, minutes, worst_lag_seconds): one row per run of CONSECUTIVE samples (per replica, ordered by ts) with lag_seconds > 60 "
        "and at least 3 samples in the run. An incident that is still open at the last sample is reported with the last sample as ended_at.\n\n"
        "Expected: r1 10:02 to 10:05 (4 minutes, worst 210) and r2 10:08 to 10:09 is only 2 samples: not an incident; r2 10:02-10:04 (3 minutes, worst 63) is one."
    ),
    files=[
        {"path": "schema.sql", "content": _F6.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE VIEW lag_incidents AS ... (gaps and islands: ROW_NUMBER differences)\n", "readonly": False},
    ],
    visible=[("the incidents found", test("assert rows('SELECT replica, started_at, ended_at, minutes, worst_lag_seconds FROM lag_incidents ORDER BY replica, started_at') == [('r1','2026-10-26 10:02:00','2026-10-26 10:05:00',4,210),('r2','2026-10-26 10:02:00','2026-10-26 10:04:00',3,63)]"))],
    hidden=[
        ("a single blip is not an incident", test("assert rows(\"SELECT COUNT(*) FROM lag_incidents WHERE replica = 'r1' AND started_at = '2026-10-26 10:07:00'\")[0][0] == 0")),
        ("two samples are not enough", test("assert rows(\"SELECT COUNT(*) FROM lag_incidents WHERE replica = 'r2' AND started_at = '2026-10-26 10:08:00'\")[0][0] == 0")),
        ("an open incident ends at the last sample once it has three samples", test("db.execute(\"INSERT INTO lag_samples VALUES ('r2','2026-10-26 10:10:00',900)\")\nassert rows(\"SELECT started_at, ended_at, minutes, worst_lag_seconds FROM lag_incidents WHERE replica = 'r2' AND started_at = '2026-10-26 10:08:00'\") == [('2026-10-26 10:08:00','2026-10-26 10:10:00',3,900)]")),
        ("exactly 60 seconds is not above the threshold", test("db.execute(\"UPDATE lag_samples SET lag_seconds = 60 WHERE replica = 'r1' AND ts = '2026-10-26 10:03:00'\")\nassert rows(\"SELECT COUNT(*) FROM lag_incidents WHERE replica = 'r1'\")[0][0] == 0")),
        ("samples are untouched", test("assert scalar('SELECT COUNT(*) FROM lag_samples') == 20")),
    ],
    hints=[
        "Mark the samples above the threshold, then group consecutive ones. The classic trick: ROW_NUMBER() OVER (PARTITION BY replica ORDER BY ts) minus ROW_NUMBER() over only the high samples gives a constant per run.",
        "WITH hi AS (SELECT replica, ts, lag_seconds, ROW_NUMBER() OVER (PARTITION BY replica ORDER BY ts) AS rn_all FROM lag_samples) then for the high rows: rn_all - ROW_NUMBER() OVER (PARTITION BY replica ORDER BY ts) AS grp (computed over a CTE that keeps only lag_seconds > 60).",
        "Because the ROW_NUMBER over ALL samples is taken before filtering, a run of consecutive high samples shares the same (rn_all - rn_high) value. Group by replica and that value.",
        "Aggregate: MIN(ts) AS started_at, MAX(ts) AS ended_at, COUNT(*) AS minutes, MAX(lag_seconds) AS worst_lag_seconds, then HAVING COUNT(*) >= 3.",
        "Strictly greater than 60 (exactly 60 is fine). Check r1 gives one incident of 4 minutes, r2 gives one of 3, and the single 65 s blip is ignored.",
    ],
    solution=(
        "CREATE VIEW lag_incidents AS\nWITH numbered AS (\n  SELECT replica, ts, lag_seconds, ROW_NUMBER() OVER (PARTITION BY replica ORDER BY ts) AS rn_all FROM lag_samples\n),\n"
        "high AS (\n  SELECT replica, ts, lag_seconds, rn_all, ROW_NUMBER() OVER (PARTITION BY replica ORDER BY ts) AS rn_high FROM numbered WHERE lag_seconds > 60\n)\n"
        "SELECT replica, MIN(ts) AS started_at, MAX(ts) AS ended_at, COUNT(*) AS minutes, MAX(lag_seconds) AS worst_lag_seconds\nFROM high GROUP BY replica, rn_all - rn_high HAVING COUNT(*) >= 3;\n"
    ),
    shortcuts=[
        ("every high sample is an incident", "CREATE VIEW lag_incidents AS SELECT replica, ts AS started_at, ts AS ended_at, 1 AS minutes, lag_seconds AS worst_lag_seconds FROM lag_samples WHERE lag_seconds > 60;\n"),
        ("group by replica only (merges separate runs)", "CREATE VIEW lag_incidents AS SELECT replica, MIN(ts) AS started_at, MAX(ts) AS ended_at, COUNT(*) AS minutes, MAX(lag_seconds) AS worst_lag_seconds FROM lag_samples WHERE lag_seconds > 60 GROUP BY replica HAVING COUNT(*) >= 3;\n"),
        ("threshold of 60 or more", "CREATE VIEW lag_incidents AS WITH n AS (SELECT replica, ts, lag_seconds, ROW_NUMBER() OVER (PARTITION BY replica ORDER BY ts) AS a FROM lag_samples), h AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY replica ORDER BY ts) AS b FROM n WHERE lag_seconds >= 60) SELECT replica, MIN(ts) AS started_at, MAX(ts) AS ended_at, COUNT(*) AS minutes, MAX(lag_seconds) AS worst_lag_seconds FROM h GROUP BY replica, a - b HAVING COUNT(*) >= 3;\n"),
    ],
    tags=["replication", "lag", "gaps-and-islands", "monitoring", "window-functions"],
    learn=["Turn noisy samples into incidents with a gaps-and-islands query",
           "Apply a minimum-duration rule with HAVING",
           "Handle boundaries: strict threshold and an incident still open at the end"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 7. retention: roll up, verify and purge in one transaction
# ---------------------------------------------------------------------------------------------------------------------
_F7 = f"""
CREATE TABLE metrics_raw (id INTEGER PRIMARY KEY, host TEXT NOT NULL, ts TEXT NOT NULL, cpu_pct REAL NOT NULL);
INSERT INTO metrics_raw (host, ts, cpu_pct) {seq(2400)}
  SELECT 'h' || (n % 4), datetime('2026-10-01 00:00:00', '+' || (n * 15) || ' minutes'), 10 + (n % 50) FROM seq;
CREATE TABLE metrics_daily (host TEXT NOT NULL, day TEXT NOT NULL, samples INTEGER NOT NULL, avg_cpu REAL NOT NULL, max_cpu REAL NOT NULL, PRIMARY KEY (host, day));
CREATE TABLE settings (k TEXT PRIMARY KEY, v TEXT);
INSERT INTO settings VALUES ('today', '2026-10-26'), ('keep_raw_days', '7');
"""
add(
    slug="database-retention-rollup-then-purge",
    title="metrics_raw keeps every 15-minute sample forever: roll up to daily, then purge what is older than 7 days",
    difficulty="medium", minutes=25, xp=190,
    summary="Aggregate old raw samples into metrics_daily and delete exactly those raw rows, losing no information and never touching the recent 7 days.",
    symptom=(
        "metrics_raw holds 25 days of 15-minute samples for 4 hosts. The dashboard only needs daily averages beyond a week. A previous purge deleted rows first and rolled up "
        "afterwards, so the daily table was built from nothing."
    ),
    instructions=(
        "'Today' is settings.today (2026-10-26) and raw samples are kept for settings.keep_raw_days (7) days: samples older than 2026-10-19 00:00:00 are 'old'.\n\n"
        "In solution.sql, in this order and as one atomic unit (use a transaction):\n"
        "  1. insert into metrics_daily one row per (host, day) of the OLD samples: samples, avg_cpu and max_cpu;\n"
        "  2. delete from metrics_raw exactly the old samples;\n"
        "After your script: no old raw sample remains, all samples from 2026-10-19 on remain, and the sum of samples across metrics_daily equals the number of deleted rows."
    ),
    files=[
        {"path": "schema.sql", "content": _F7.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- BEGIN;\n-- INSERT INTO metrics_daily ... SELECT host, date(ts), COUNT(*), AVG(cpu_pct), MAX(cpu_pct) ... WHERE ts < ... GROUP BY ...;\n-- DELETE FROM metrics_raw WHERE ts < ...;\n-- COMMIT;\n", "readonly": False},
    ],
    visible=[("no old samples remain and recent ones are kept", test("assert scalar(\"SELECT COUNT(*) FROM metrics_raw WHERE ts < '2026-10-19 00:00:00'\") == 0\nassert scalar(\"SELECT COUNT(*) FROM metrics_raw WHERE ts >= '2026-10-19 00:00:00'\") > 0"))],
    hidden=[
        ("the daily table accounts for every deleted sample", test(
            "deleted = 2400 - scalar('SELECT COUNT(*) FROM metrics_raw')\nassert scalar('SELECT SUM(samples) FROM metrics_daily') == deleted > 0, (scalar('SELECT SUM(samples) FROM metrics_daily'), deleted)")),
        ("daily averages are correct", test(
            "import sqlite3 as _s\nc = _s.connect(':memory:')\nc.executescript(\"CREATE TABLE metrics_raw (id INTEGER PRIMARY KEY, host TEXT, ts TEXT, cpu_pct REAL);\")\n"
            "for n in range(1, 2401):\n    c.execute(\"INSERT INTO metrics_raw (host, ts, cpu_pct) VALUES (?, datetime('2026-10-01 00:00:00', ?), ?)\", ('h' + str(n % 4), '+' + str(n * 15) + ' minutes', 10 + (n % 50)))\n"
            "want = c.execute(\"SELECT host, date(ts), COUNT(*), AVG(cpu_pct), MAX(cpu_pct) FROM metrics_raw WHERE ts < '2026-10-19 00:00:00' GROUP BY 1, 2 ORDER BY 1, 2\").fetchall()\n"
            "got = rows('SELECT host, day, samples, avg_cpu, max_cpu FROM metrics_daily ORDER BY host, day')\nassert len(got) == len(want) and all(g[:3] == w[:3] and abs(g[3] - w[3]) < 1e-9 and g[4] == w[4] for g, w in zip(got, want))")),
        ("days at the boundary are whole", test("assert rows(\"SELECT MIN(day), MAX(day) FROM metrics_daily\") == [('2026-10-01', '2026-10-18')]")),
        ("recent days were not rolled up", test("assert scalar(\"SELECT COUNT(*) FROM metrics_daily WHERE day >= '2026-10-19'\") == 0")),
        ("the settings table is untouched", test("assert rows('SELECT k, v FROM settings ORDER BY k') == [('keep_raw_days','7'),('today','2026-10-26')]")),
    ],
    hints=[
        "Order matters: roll up first, delete second, otherwise there is nothing left to aggregate. Wrap both in BEGIN; ... COMMIT; so a failure cannot leave half the work done.",
        "Old means ts < '2026-10-19 00:00:00' (today minus 7 days). Use the same condition in both statements, ideally computed from settings: date((SELECT v FROM settings WHERE k = 'today'), '-7 days').",
        "INSERT INTO metrics_daily (host, day, samples, avg_cpu, max_cpu) SELECT host, date(ts), COUNT(*), AVG(cpu_pct), MAX(cpu_pct) FROM metrics_raw WHERE ts < <cutoff> GROUP BY host, date(ts);",
        "Cutting at midnight keeps every rolled-up day complete, so tomorrow's job cannot insert a second row for the same (host, day) and hit the primary key.",
        "DELETE FROM metrics_raw WHERE ts < <cutoff>; Verify SUM(samples) in metrics_daily equals the number of deleted rows.",
    ],
    solution=(
        "BEGIN;\nINSERT INTO metrics_daily (host, day, samples, avg_cpu, max_cpu)\n  SELECT host, date(ts), COUNT(*), AVG(cpu_pct), MAX(cpu_pct) FROM metrics_raw\n"
        "  WHERE ts < date((SELECT v FROM settings WHERE k = 'today'), '-7 days') GROUP BY host, date(ts);\n"
        "DELETE FROM metrics_raw WHERE ts < date((SELECT v FROM settings WHERE k = 'today'), '-7 days');\nCOMMIT;\n"
    ),
    shortcuts=[
        ("delete first, roll up after", "DELETE FROM metrics_raw WHERE ts < '2026-10-19 00:00:00';\nINSERT INTO metrics_daily SELECT host, date(ts), COUNT(*), AVG(cpu_pct), MAX(cpu_pct) FROM metrics_raw WHERE ts < '2026-10-19 00:00:00' GROUP BY host, date(ts);\n"),
        ("roll up but never delete", "INSERT INTO metrics_daily SELECT host, date(ts), COUNT(*), AVG(cpu_pct), MAX(cpu_pct) FROM metrics_raw WHERE ts < '2026-10-19 00:00:00' GROUP BY host, date(ts);\n"),
        ("delete the whole table", "DELETE FROM metrics_raw;\n"),
        ("cut mid-day (partial days)", "INSERT INTO metrics_daily SELECT host, date(ts), COUNT(*), AVG(cpu_pct), MAX(cpu_pct) FROM metrics_raw WHERE ts < '2026-10-19 06:00:00' GROUP BY host, date(ts);\nDELETE FROM metrics_raw WHERE ts < '2026-10-19 06:00:00';\n"),
    ],
    tags=["retention", "rollup", "transaction", "purge"],
    learn=["Roll up before you delete, in one transaction",
           "Choose a cutoff that keeps rolled-up days complete",
           "Verify that the rollup accounts for every purged row"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 8. connection pool budget
# ---------------------------------------------------------------------------------------------------------------------
_F8 = """
CREATE TABLE servers (name TEXT PRIMARY KEY, max_connections INTEGER NOT NULL, reserved_superuser INTEGER NOT NULL, headroom_pct INTEGER NOT NULL);
INSERT INTO servers VALUES ('db-primary', 200, 5, 10);
CREATE TABLE services (name TEXT PRIMARY KEY, instances INTEGER NOT NULL, weight INTEGER NOT NULL, min_pool INTEGER NOT NULL);
INSERT INTO services VALUES ('orders-api', 12, 5, 2), ('billing', 4, 3, 2), ('reports', 2, 1, 1), ('admin-ui', 3, 1, 1);
"""
add(
    slug="database-connection-pool-budget",
    title="Four services, 21 instances, 200 connections: size every pool so the server never refuses a client",
    difficulty="hard", minutes=30, xp=230,
    summary="Compute a per-instance pool size from the server's connection budget, a headroom percentage, service weights and minimums, and prove the total fits.",
    symptom=(
        "Each team picked its own pool size, and after a deploy added instances the total exceeded max_connections: clients get 'too many connections'. "
        "The platform team wants pool sizes derived from a budget."
    ),
    instructions=(
        "Create a view pool_plan(service, instances, pool_per_instance, total_connections):\n"
        "  - budget = max_connections - reserved_superuser, reduced by headroom_pct percent (rounded down): (200 - 5) * 90% = 175;\n"
        "  - split the budget across services in proportion to weight (weight * 1.0 / sum of weights), converted to a per-instance pool: floor(share / instances), but never below the service's min_pool;\n"
        "  - total_connections = instances * pool_per_instance.\n"
        "Then the sum of total_connections over all services must be <= the budget. If the minimum pools make the budget impossible, the view must still return the minimum (do not hide it)."
    ),
    files=[
        {"path": "schema.sql", "content": _F8.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE VIEW pool_plan AS ...   (use the servers and services tables: do not hard-code 175)\n", "readonly": False},
    ],
    visible=[("the plan fits the budget", test("assert rows('SELECT SUM(total_connections) FROM pool_plan')[0][0] <= 175, rows('SELECT * FROM pool_plan')"))],
    hidden=[
        ("per-instance pools", test("assert {r[0]: r[1] for r in rows('SELECT service, pool_per_instance FROM pool_plan')} == {'orders-api': 7, 'billing': 13, 'reports': 8, 'admin-ui': 5}")),
        ("proportional shares (by weight)", test("r = {s: t for s, t in rows('SELECT service, total_connections FROM pool_plan')}\nassert r['orders-api'] >= r['billing'] >= r['reports'], r\nassert r['orders-api'] <= 175 * 5 // 10 + 12, r")),
        ("minimum pools are respected", test("assert all(p >= m for p, m in rows('SELECT p.pool_per_instance, s.min_pool FROM pool_plan p JOIN services s ON s.name = p.service'))")),
        ("it follows the data", test("db.execute(\"UPDATE servers SET max_connections = 100\")\nassert rows('SELECT SUM(total_connections) FROM pool_plan')[0][0] <= int((100 - 5) * 90 / 100)")),
        ("adding an instance keeps the total inside the budget", test("db.execute(\"UPDATE services SET instances = instances + 4 WHERE name = 'orders-api'\")\nassert rows('SELECT SUM(total_connections) FROM pool_plan')[0][0] <= 175")),
        ("an impossible budget still returns the minimums", test("db.execute(\"UPDATE servers SET max_connections = 20\")\nassert all(p == m for p, m in rows('SELECT p.pool_per_instance, s.min_pool FROM pool_plan p JOIN services s ON s.name = p.service'))\nassert rows('SELECT COUNT(*) FROM pool_plan')[0][0] == 4")),
    ],
    hints=[
        "Start with the budget as a single number from the server row: (max_connections - reserved_superuser) * (100 - headroom_pct) / 100, rounded down (integer arithmetic).",
        "Each service's share is budget * weight / (SELECT SUM(weight) FROM services). Divide by instances to get a per-instance pool and round down: share / instances with integer division.",
        "Apply the floor of min_pool with MAX(per_instance, min_pool) (in SQLite use the scalar MAX(a, b), or a CASE). total_connections = instances * pool_per_instance.",
        "Rounding down means the sum of totals cannot exceed the budget, except when min_pool forces a value above the share: that is the 'impossible budget' case and must stay visible, not clipped.",
        "Check SELECT SUM(total_connections) FROM pool_plan; <= 175 and that changing max_connections or instances in the tables changes the plan (the view must not hard-code numbers).",
    ],
    solution=(
        "CREATE VIEW pool_plan AS\nWITH b AS (SELECT (max_connections - reserved_superuser) * (100 - headroom_pct) / 100 AS budget FROM servers LIMIT 1),\n"
        "w AS (SELECT SUM(weight) AS total_weight FROM services)\nSELECT s.name AS service, s.instances AS instances,\n"
        "       MAX((b.budget * s.weight / w.total_weight) / s.instances, s.min_pool) AS pool_per_instance,\n"
        "       s.instances * MAX((b.budget * s.weight / w.total_weight) / s.instances, s.min_pool) AS total_connections\nFROM services s, b, w;\n"
    ),
    shortcuts=[
        ("everyone gets the same pool", "CREATE VIEW pool_plan AS SELECT name AS service, instances, 10 AS pool_per_instance, instances * 10 AS total_connections FROM services;\n"),
        ("hard-coded budget", "CREATE VIEW pool_plan AS SELECT name AS service, instances, MAX(175 * weight / 10 / instances, min_pool) AS pool_per_instance, instances * MAX(175 * weight / 10 / instances, min_pool) AS total_connections FROM services;\n"),
        ("ignore the minimum", "CREATE VIEW pool_plan AS WITH b AS (SELECT (max_connections - reserved_superuser) * (100 - headroom_pct) / 100 AS budget FROM servers LIMIT 1), w AS (SELECT SUM(weight) AS tw FROM services) SELECT s.name AS service, s.instances AS instances, (b.budget * s.weight / w.tw) / s.instances AS pool_per_instance, s.instances * ((b.budget * s.weight / w.tw) / s.instances) AS total_connections FROM services s, b, w;\n"),
    ],
    tags=["connection-pooling", "capacity", "max_connections", "budget"],
    learn=["Derive pool sizes from a connection budget with headroom",
           "Allocate proportionally and round down so the total cannot exceed the budget",
           "Keep minimums visible when the budget is impossible"],
)

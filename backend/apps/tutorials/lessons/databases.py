"""SQL lessons.  Every statement really runs on a private database; the checks read the data and the catalogue."""
from __future__ import annotations

from .base import Lesson, quiz, run, task
from .util import no_setup

_LITE = 'sqlite3 lab.db'


def _has(console: str, query: str, expected: list, message: str):
    """Task check: the query returns exactly these rows."""
    def check(env):
        return env.consoles[console].rows(query) == expected, message
    return check


def _uses_index(console: str, query: str, message: str):
    def check(env):
        plan = " ".join(str(r[-1]) for r in env.consoles[console].rows("EXPLAIN QUERY PLAN " + query))
        return "INDEX" in plan and "SCAN" not in plan, message
    return check


def _columns(env, table: str) -> list:
    return [r[1] for r in env.consoles["sqlite"].rows(f"PRAGMA table_info({table})")]


def _incidents_table(env):
    cols = set(_columns(env, "incidents"))
    refs = [r[2] for r in env.consoles["sqlite"].rows("PRAGMA foreign_key_list(incidents)")]
    return {"id", "host_id", "title"} <= cols and "hosts" in refs, "Create incidents(id, host_id, title) with host_id referencing hosts."


SCHEMA = Lesson(
    slug="sqlite-tables-and-queries", tech="SQLite", title="Tables, keys and joins", level="beginner", minutes=20,
    summary="Read an inventory database, add a related table and join the two.",
    simple="A database keeps facts in tables; a key in one table points at a row in another so a fact is written once.",
    analogy="A library keeps one card per book and one per borrower; a loan only names the two cards.",
    why="Inventories, ticket systems and most applications sit on tables like these, and you will be asked to read them in an incident.",
    words=(("primary key", "the column that identifies a row"), ("foreign key", "a column holding another table's key"),
           ("join", "rows of two tables matched on a key")),
    diagram="erDiagram\n  hosts ||--o{ incidents : has\n  hosts {\n    int id\n    text name\n    text role\n  }\n  incidents {\n    int id\n    int host_id\n    text title\n  }",
    parts=(("table", "holds one kind of thing", "facts get repeated and drift apart"),
           ("primary key", "names each row", "updates hit the wrong rows"),
           ("foreign key", "ties rows together", "orphan records appear")),
    failures=(("no such table", "SELECT name FROM sqlite_master", "check the name and that you opened the right database"),
              ("A join returns far too many rows", "look at the ON clause", "join on the key, not on a shared word"),
              ("NOT NULL constraint failed", "read which column it names", "supply a value for it")),
    real_world="SQLite is a file inside many agents and appliances; the same SQL carries to server databases.",
    setup=no_setup, consoles=(("sqlite", "inventory"),),
    steps=(
        run("tables", "See what is there", "List the tables and read the hosts.",
            [f'{_LITE} "SELECT name FROM sqlite_master"', f'{_LITE} "SELECT * FROM hosts ORDER BY name"'],
            [r"sqlite3\s+.*sqlite_master", r"sqlite3\s+.*FROM hosts"], how="sqlite_master is the catalogue of the database itself."),
        task("schema", "Add an incidents table", "Create incidents with id, host_id and title; host_id must reference hosts.",
             _incidents_table,
             [f'{_LITE} "CREATE TABLE incidents (id INTEGER PRIMARY KEY, host_id INTEGER NOT NULL REFERENCES hosts(id), title TEXT NOT NULL)"'],
             ["CREATE TABLE name (column type constraints, ...)", "REFERENCES hosts(id)"]),
        task("insert", "Record two incidents", "Record 'disk full' for db01 (id 3) and 'high load' for web02 (id 2).",
             _has("sqlite", "SELECT host_id, title FROM incidents ORDER BY host_id", [(2, "high load"), (3, "disk full")],
                  "Expected 'high load' for host 2 and 'disk full' for host 3."),
             [f"{_LITE} \"INSERT INTO incidents (host_id, title) VALUES (3,'disk full'),(2,'high load')\""],
             ["INSERT INTO table (columns) VALUES (...), (...)", "Text goes in single quotes."]),
        run("join", "Join them", "Show each incident with its host name.",
            [f'{_LITE} "SELECT h.name, i.title FROM incidents i JOIN hosts h ON h.id = i.host_id"'],
            [r"sqlite3\s+.*JOIN"], how="The ON clause says which rows belong together."),
        quiz("quiz", "Check your understanding", "Why store host_id in incidents and not the host's role and memory?",
             ["Numbers print faster", "So each fact about the host is stored once", "SQL cannot store text", "To avoid joins"], 1,
             "Repeated copies drift apart; a key keeps one source of truth."),
    ),
)


def _moved(env):
    rows = env.consoles["sqlite"].rows("SELECT name, credit FROM accounts ORDER BY name")
    return rows == [("team-a", 300), ("team-b", 300)], "Move exactly 200 from team-a to team-b."


INDEXES = Lesson(
    slug="sqlite-indexes-transactions", tech="SQLite", title="Indexes and transactions", level="intermediate", minutes=20,
    summary="Read a query plan, remove a table scan and change two rows as one unit.",
    simple="An index is a sorted shortcut to rows. A transaction makes several changes happen together or not at all.",
    analogy="The index at the back of a book, and a bank transfer that never leaves money in the air.",
    why="Slow queries and half-applied changes are two of the most common database incidents.",
    words=(("query plan", "how the engine intends to find the rows"), ("table scan", "reading every row"),
           ("commit", "make the transaction's changes permanent")),
    diagram="flowchart LR\n  q[\"WHERE host = 'web02'\"] --> p{\"index on host?\"}\n  p -- no --> scan[\"read every row\"]\n  p -- yes --> seek[\"jump to matching rows\"]",
    parts=(("index", "finds rows quickly", "latency grows with the table"), ("BEGIN and COMMIT", "group changes", "a crash leaves half a change"),
           ("CHECK constraint", "refuses impossible values", "negative credit is stored")),
    failures=(("Query gets slower every week", "EXPLAIN QUERY PLAN", "index the filtered column"),
              ("database is locked", "look for a long transaction", "commit or roll it back"),
              ("CHECK constraint failed", "read the constraint", "fix the amount, do not remove the rule")),
    real_world="Every index speeds reads and costs writes, so add the ones the plans ask for.",
    setup=no_setup, consoles=(("sqlite", "events"),),
    steps=(
        run("plan", "Read the plan", "Ask how the error search for web02 would run.",
            [f"{_LITE} \"EXPLAIN QUERY PLAN SELECT * FROM events WHERE host = 'web02'\""], [r"sqlite3\s+.*EXPLAIN QUERY PLAN"],
            how="SCAN means every row is read."),
        task("index", "Add the index", "Make searches by host use an index.",
             _uses_index("sqlite", "SELECT * FROM events WHERE host='web02'", "Searching by host still scans the table."),
             [f'{_LITE} "CREATE INDEX idx_events_host ON events(host)"'], ["CREATE INDEX name ON table(column)"]),
        run("count", "Find the noisy host", "Count errors per host.",
            [f"{_LITE} \"SELECT host, COUNT(*) FROM events WHERE level='error' GROUP BY host\""], [r"sqlite3\s+.*GROUP BY"],
            how="GROUP BY makes one output row per host."),
        task("transfer", "Transfer as one unit", "Move 200 credit from team-a to team-b inside a transaction.", _moved,
             [f"{_LITE} \"BEGIN; UPDATE accounts SET credit = credit - 200 WHERE name='team-a'; "
              f"UPDATE accounts SET credit = credit + 200 WHERE name='team-b'; COMMIT\""],
             ["BEGIN; two UPDATE statements; COMMIT", "Each UPDATE needs its own WHERE."]),
        quiz("quiz", "Check your understanding", "What does ROLLBACK do?",
             ["Restores last night's backup", "Discards the open transaction's changes", "Drops the last table", "Restarts the server"], 1,
             "Nothing from the open transaction is kept."),
    ),
)


def _grants(env):
    rows = env.consoles["mysql"].rows("SELECT tbl, privilege FROM mysql.privs WHERE user='report' AND privilege <> 'USAGE'")
    return rows == [("orders", "SELECT")], "report should hold SELECT on lab.orders and nothing else."


MYSQL_USERS = Lesson(
    slug="mysql-users-and-grants", tech="MySQL", title="Accounts with only the rights they need", level="beginner", minutes=15,
    summary="Create a reporting account and grant it read access to one table.",
    simple="A MySQL account is a name plus the host it connects from, and it can do only what has been granted.",
    analogy="A visitor badge that opens one door.",
    why="Applications running as root turn a small bug into a lost database.",
    words=(("'user'@'host'", "the account, including where it may connect from"), ("GRANT", "give a privilege"),
           ("least privilege", "only what the job needs")),
    diagram="flowchart LR\n  app[\"reporting job\"] --> acc[\"'report'@'localhost'\"] -- SELECT --> t[\"lab.orders\"]\n  acc -.x o[\"everything else\"]",
    parts=(("account", "identifies the client", "everyone shares root"), ("grant", "limits actions", "a report can delete data"),
           ("SHOW GRANTS", "the evidence", "nobody knows who can do what")),
    failures=(("ERROR 1045 access denied", "check user, host part and secret", "create the account for that host"),
              ("SELECT command denied", "SHOW GRANTS FOR the account", "grant the missing privilege on that table"),
              ("An account can do too much", "SHOW GRANTS", "REVOKE and grant narrowly")),
    real_world="On a real server the account would also have a secret issued from a vault, and TLS would be required.",
    setup=no_setup, consoles=(("mysql", "orders"),),
    steps=(
        run("look", "Look at the data", "List the tables.", ['mysql -e "SHOW TABLES"'], [r"mysql\s+.*SHOW TABLES"],
            how="Two tables: the job only needs one."),
        task("account", "Create the account", "Create 'report'@'localhost'.",
             _has("mysql", "SELECT Host FROM mysql.user WHERE User='report'", [("localhost",)], "No account 'report'@'localhost' yet."),
             ["mysql -e \"CREATE USER 'report'@'localhost'\""], ["CREATE USER 'name'@'host'"]),
        task("grant", "Grant read access", "Allow it to read lab.orders only.", _grants,
             ["mysql -e \"GRANT SELECT ON lab.orders TO 'report'@'localhost'\""], ["GRANT SELECT ON db.table TO account", "Not ALL, not *.*"]),
        run("prove", "Prove it", "Show the grants.", ["mysql -e \"SHOW GRANTS FOR 'report'@'localhost'\""], [r"mysql\s+.*SHOW GRANTS"],
            how="This output is what an auditor asks for."),
        quiz("quiz", "Check your understanding", "Are 'report'@'localhost' and 'report'@'%' the same account?",
             ["Yes", "No, the host part is part of the account", "Only after FLUSH", "Only for root"], 1,
             "They can have different secrets and different grants."),
    ),
)

MYSQL_TUNE = Lesson(
    slug="mysql-slow-query", tech="MySQL", title="Make a slow lookup use an index", level="intermediate", minutes=15,
    summary="Read EXPLAIN, index the filtered column and publish a view for the open orders.",
    simple="EXPLAIN shows how the server will search; type ALL means it reads the whole table.",
    analogy="Looking for a name in a phone book that is not sorted.",
    why="One missing index can saturate a database host.",
    words=(("EXPLAIN", "show the plan"), ("type ALL", "full table scan"), ("view", "a saved query with a table's shape")),
    diagram="flowchart LR\n  q[\"SELECT ... WHERE customer_id = 1\"] --> e[\"EXPLAIN\"] --> a{\"type\"}\n  a -- ALL --> i[\"add index\"] --> r[\"type ref\"]",
    parts=(("index", "narrows the search", "CPU and disk climb"), ("view", "one definition of 'open'", "reports disagree"),
           ("EXPLAIN", "evidence before and after", "tuning by guesswork")),
    failures=(("High CPU on the database", "SHOW PROCESSLIST", "find the query and EXPLAIN it"),
              ("Index is not used", "a function wraps the column", "compare the bare column"),
              ("Writes slow down", "too many indexes", "drop the unused ones")),
    real_world="Add large indexes in a change window and watch replication while they build.",
    setup=no_setup, consoles=(("mysql", "orders"),),
    steps=(
        run("explain", "Explain the lookup", "Ask for the plan of one customer's orders.",
            ['mysql -e "EXPLAIN SELECT * FROM orders WHERE customer_id = 1"'], [r"mysql\s+.*EXPLAIN"], how="type ALL is a full scan."),
        task("index", "Index the column", "Make that lookup use an index.",
             _uses_index("mysql", "SELECT * FROM orders WHERE customer_id=1", "The lookup by customer_id still scans."),
             ['mysql -e "CREATE INDEX idx_orders_customer ON orders(customer_id)"'], ["CREATE INDEX name ON orders(column)"]),
        run("again", "Explain again", "Confirm the plan changed.",
            ['mysql -e "EXPLAIN SELECT * FROM orders WHERE customer_id = 1"'], [r"mysql\s+.*EXPLAIN"], how="Compare type and key."),
        task("view", "Publish a view", "Create open_orders with the orders whose status is open.",
             _has("mysql", "SELECT id FROM open_orders ORDER BY id", [(1,), (3,), (5,)], "open_orders should list orders 1, 3 and 5."),
             ["mysql -e \"CREATE VIEW open_orders AS SELECT * FROM orders WHERE status = 'open'\""], ["CREATE VIEW name AS SELECT ..."]),
        quiz("quiz", "Check your understanding", "What is the cost of an index?",
             ["None", "Extra work on writes and extra space", "Reads get slower", "The table is locked forever"], 1,
             "Every insert and update maintains it."),
    ),
)


def _pg_role(env):
    rows = env.consoles["postgresql"].rows("SELECT rolcanlogin, rolsuper FROM pg_catalog.pg_roles WHERE rolname='app'")
    return rows == [(1, 0)], "app should exist, be able to log in and not be a superuser."


def _pg_grant(env):
    rows = env.consoles["postgresql"].rows(
        "SELECT table_name, privilege_type FROM information_schema.role_table_grants WHERE grantee='app' ORDER BY 1, 2")
    return rows == [("orders", "SELECT")], "app should hold SELECT on orders and nothing else."


PG_ROLES = Lesson(
    slug="postgresql-roles", tech="PostgreSQL", title="Roles and table privileges", level="beginner", minutes=15,
    summary="Create a login role and give it read access to one table.",
    simple="PostgreSQL has roles; a role that can log in is what other systems call a user.",
    analogy="A job title that may or may not come with a key to the front door.",
    why="Permission errors after a deployment are almost always a missing or wrong grant.",
    words=(("role", "a user or group"), ("LOGIN", "may open a session"), ("GRANT", "give a privilege on an object")),
    diagram="flowchart LR\n  app[\"application\"] --> r[\"role app (LOGIN)\"] -- SELECT --> t[\"public.orders\"]",
    parts=(("role", "identity", "the app runs as postgres"), ("grant", "permission", "permission denied for table"),
           ("pg_hba.conf", "who may connect and how", "connections are refused")),
    failures=(("permission denied for table", "\\dp the table", "GRANT the privilege"),
              ("role is not permitted to log in", "\\du", "ALTER ROLE ... LOGIN"),
              ("password authentication failed", "check pg_hba.conf and the client secret", "correct the one that is wrong")),
    real_world="Group roles hold the grants and login roles join them, so people come and go without re-granting.",
    setup=no_setup, consoles=(("postgresql", "orders"),),
    steps=(
        run("roles", "List roles", "See which roles exist.", ['psql -c "\\du"'], [r"psql\s+.*du"], how="Only postgres so far."),
        task("role", "Create the login role", "Create role app with LOGIN.", _pg_role, ['psql -c "CREATE ROLE app LOGIN"'],
             ["CREATE ROLE name LOGIN"]),
        task("grant", "Grant SELECT", "Allow app to read orders only.", _pg_grant, ['psql -c "GRANT SELECT ON orders TO app"'],
             ["GRANT SELECT ON table TO role"]),
        run("tables", "Review the tables", "List them.", ['psql -c "\\dt"'], [r"psql\s+.*dt"], how="customers stays closed to app."),
        quiz("quiz", "Check your understanding", "What makes a role able to open a session?",
             ["SUPERUSER", "The LOGIN attribute", "Owning a table", "A grant on a table"], 1, "Without LOGIN it is only a group."),
    ),
)

PG_VIEWS = Lesson(
    slug="postgresql-views-and-indexes", tech="PostgreSQL", title="Plans, indexes and reporting views", level="intermediate",
    minutes=15, summary="Index a filtered column and give the report a stable view of revenue per customer.",
    simple="The planner chooses how to read a table; an index gives it a cheaper choice.",
    analogy="Adding a shortcut to a map.",
    why="Reports written directly against tables break when the tables change.",
    words=(("Seq Scan", "read every row"), ("view", "a named query"), ("aggregate", "one result from many rows")),
    diagram="flowchart LR\n  t[\"orders\"] --> i[\"index on status\"]\n  t --> v[\"view revenue\"] --> rep[\"report\"]",
    parts=(("index", "faster filtering", "slow dashboards"), ("view", "stable interface", "every report repeats the SQL"),
           ("GROUP BY", "per-customer totals", "one meaningless grand total")),
    failures=(("Seq Scan on a large table", "EXPLAIN", "index the filter"), ("column must appear in GROUP BY", "read the error",
              "group by it or aggregate it"), ("Numbers include cancelled orders", "check the WHERE clause", "filter them out")),
    real_world="Build indexes CONCURRENTLY on a busy production table so writers are not blocked.",
    setup=no_setup, consoles=(("postgresql", "orders"),),
    steps=(
        run("explain", "Explain", "Plan the search for open orders.",
            ["psql -c \"EXPLAIN SELECT * FROM orders WHERE status = 'open'\""], [r"psql\s+.*EXPLAIN"], how="Seq Scan reads all rows."),
        task("index", "Index status", "Make that search use an index.",
             _uses_index("postgresql", "SELECT * FROM orders WHERE status='open'", "The search by status still scans."),
             ['psql -c "CREATE INDEX idx_orders_status ON orders(status)"'], ["CREATE INDEX name ON orders(status)"]),
        task("view", "Revenue view", "Create view revenue(customer_id, total) summing totals, without cancelled orders.",
             _has("postgresql", "SELECT customer_id, total FROM revenue ORDER BY customer_id", [(1, 165), (2, 390), (3, 95)],
                  "revenue should give 165, 390 and 95 for customers 1, 2 and 3."),
             ["psql -c \"CREATE VIEW revenue AS SELECT customer_id, SUM(total) AS total FROM orders WHERE status <> 'cancelled' GROUP BY customer_id\""],
             ["SUM(total) AS total ... GROUP BY customer_id", "Exclude status 'cancelled'."]),
        run("read", "Read the report", "Query the view.", ['psql -c "SELECT * FROM revenue"'], [r"psql\s+.*FROM revenue"],
            how="The report no longer needs to know the rules."),
        quiz("quiz", "Check your understanding", "Does a plain view store its own copy of the rows?",
             ["Yes", "No, it runs its query when read", "Only after ANALYZE", "Only with an index"], 1,
             "A materialised view is the kind that stores rows."),
    ),
)


def _copied(env):
    rows = env.consoles["sqlite"].rows("SELECT id, price FROM products_backup ORDER BY id")
    return rows == [(1, 249), (2, 189), (3, 339), (4, 320), (5, 39)], "products_backup must hold the prices as they were before."


def _raised(env):
    rows = env.consoles["sqlite"].rows("SELECT id, price FROM products ORDER BY id")
    return rows == [(1, 249), (2, 208), (3, 373), (4, 320), (5, 39)], "Only the storage products should be 10 percent higher."


DATA_CHANGE = Lesson(
    slug="database-safe-data-change", tech="Databases", title="Change production data without regret", level="production",
    minutes=20, summary="Preview, back up, change in a transaction, verify and keep the way back.",
    simple="Before changing rows, look at exactly which rows will change and keep a copy of them.",
    analogy="Photographing a wall before repainting it.",
    why="An UPDATE with a wrong WHERE clause is one of the fastest ways to cause a major incident.",
    words=(("preview", "a SELECT with the same WHERE"), ("backup table", "the old rows kept aside"), ("verification", "proof after the change")),
    diagram="flowchart LR\n  s[\"SELECT preview\"] --> b[\"copy rows\"] --> u[\"UPDATE in a transaction\"] --> v[\"verify\"] --> c[\"record\"]",
    parts=(("preview", "shows the blast radius", "surprises"), ("backup", "way back", "restore of the whole database"),
           ("transaction", "all or nothing", "partial change")),
    failures=(("Every row changed", "no WHERE clause", "ROLLBACK, or restore from the copy"),
              ("Rounded values differ", "integer arithmetic", "state the rounding rule in the ticket"),
              ("No way back after COMMIT", "no copy was taken", "take the copy first next time")),
    real_world="The change ticket should carry the preview count, the statement and the verification output.",
    setup=no_setup, consoles=(("sqlite", "prices"),),
    steps=(
        run("preview", "Preview", "The ticket: raise storage prices by 10 percent. See which rows that is.",
            [f"{_LITE} \"SELECT * FROM products WHERE category='storage'\""], [r"sqlite3\s+.*storage"], how="Two rows are expected to change."),
        task("backup", "Keep a copy", "Copy the whole table to products_backup.", _copied,
             [f'{_LITE} "CREATE TABLE products_backup AS SELECT * FROM products"'], ["CREATE TABLE name AS SELECT ..."]),
        task("change", "Apply the change", "Raise storage prices by 10 percent, rounded to whole units.", _raised,
             [f"{_LITE} \"BEGIN; UPDATE products SET price = CAST(ROUND(price * 1.1) AS INTEGER) WHERE category='storage'; COMMIT\""],
             ["ROUND(price * 1.1)", "Keep the same WHERE as the preview."]),
        run("verify", "Verify", "Compare old and new.",
            [f'{_LITE} "SELECT p.sku, b.price, p.price FROM products p JOIN products_backup b ON b.id = p.id WHERE p.price <> b.price"'],
            [r"sqlite3\s+.*products_backup b"], how="Exactly the previewed rows should appear."),
        quiz("quiz", "Check your understanding", "The preview returns 2 rows and the UPDATE reports 5. What now?",
             ["Commit and tell nobody", "Roll back and compare the WHERE clauses", "Run it again", "Drop the backup"], 1,
             "A count that differs from the preview is a stop signal."),
    ),
)


def _summary_table(env):
    rows = env.consoles["sqlite"].rows("SELECT host, CAST(ROUND(mean_ms) AS INTEGER) FROM summary ORDER BY host")
    return rows == [("web01", 43), ("web02", 690), ("web03", 50)], "summary should hold host and mean_ms for all three hosts."


ANALYSIS = Lesson(
    slug="data-science-latency-outlier", tech="Data science", title="Find the outlier in latency data", level="beginner",
    minutes=15, summary="Profile samples, summarise per group and decide which host is unusual and why.",
    simple="Look at the spread before trusting an average; then compare groups.",
    analogy="One slow queue in a shop raises the average wait for everyone.",
    why="Capacity and incident questions are answered from samples like these.",
    words=(("mean", "sum divided by count"), ("outlier", "a value far from the rest"), ("group", "rows sharing a key")),
    diagram="flowchart LR\n  raw[\"samples\"] --> prof[\"profile: count, min, max\"] --> grp[\"per host\"] --> find[\"outlier\"] --> rep[\"summary table\"]",
    parts=(("profile", "shows range and size", "bad data goes unnoticed"), ("grouping", "locates the problem", "a global average hides it"),
           ("saved summary", "repeatable result", "numbers cannot be checked")),
    failures=(("Average looks fine but users complain", "look at max and per group", "report the tail too"),
              ("A group has very few rows", "COUNT per group", "do not over-read it"), ("Units are mixed", "check min and max", "convert first")),
    real_world="The same questions are asked of metrics stores with their own query languages.",
    setup=no_setup, consoles=(("sqlite", "metrics"),),
    steps=(
        run("profile", "Profile", "Count, minimum, maximum and mean over all samples.",
            [f'{_LITE} "SELECT COUNT(*), MIN(latency_ms), MAX(latency_ms), AVG(latency_ms) FROM samples"'], [r"sqlite3\s+.*MAX\("],
            how="The maximum is far above the minimum: something is bimodal."),
        run("groups", "Per host", "Break it down by host.",
            [f'{_LITE} "SELECT host, COUNT(*), AVG(latency_ms), MAX(latency_ms) FROM samples GROUP BY host"'], [r"sqlite3\s+.*GROUP BY host"],
            how="One host stands apart."),
        task("save", "Save the summary", "Create table summary(host, mean_ms) from the per-host means.", _summary_table,
             [f'{_LITE} "CREATE TABLE summary AS SELECT host, AVG(latency_ms) AS mean_ms FROM samples GROUP BY host"'],
             ["CREATE TABLE summary AS SELECT ...", "Name the column mean_ms."]),
        task("outlier", "Name the outlier", "Create table finding(host) holding the host with the highest mean.",
             _has("sqlite", "SELECT host FROM finding", [("web02",)], "finding should hold the one outlier host."),
             [f'{_LITE} "CREATE TABLE finding AS SELECT host FROM summary ORDER BY mean_ms DESC LIMIT 1"'], ["ORDER BY mean_ms DESC LIMIT 1"]),
        quiz("quiz", "Check your understanding", "web02 was fast in minute 1 and slow afterwards. What does that suggest?",
             ["It was always slow", "Something changed after minute 1", "The data is random", "The other hosts are broken"], 1,
             "A step change points at an event: a deployment, a failover or a noisy neighbour."),
    ),
)


def _clean(env):
    rows = env.consoles["sqlite"].rows("SELECT serial, host, COALESCE(site, '') FROM assets ORDER BY serial")
    return (rows == [("SN1", "web01", "lon"), ("SN2", "web02", "lon"), ("SN3", "db01", "unknown"), ("SN4", "app01", "fra")],
            "assets should have one row per serial, trimmed lower-case hosts and 'unknown' for a missing site.")


CLEANING = Lesson(
    slug="data-science-clean-inventory", tech="Data science", title="Clean a messy inventory export", level="intermediate",
    minutes=20, summary="Count duplicates and gaps, then build a clean table with stated rules.",
    simple="Decide the rules first: what identifies a row, how text is normalised and what a missing value means.",
    analogy="Sorting a drawer: remove doubles, relabel, and mark what you do not know.",
    why="Models and reports trained on dirty data give confident wrong answers.",
    words=(("deduplicate", "keep one row per thing"), ("normalise", "one spelling for one value"), ("imputation", "a stated stand-in for a gap")),
    diagram="flowchart LR\n  raw[\"raw_assets\"] --> r1[\"drop rows with no serial\"] --> r2[\"trim and lower host\"] --> r3[\"fill site\"] --> d[\"distinct\"] --> out[\"assets\"]",
    parts=(("identity rule", "serial is the key", "double counting"), ("normalisation", "matches joins", "WEB02 and web02 differ"),
           ("missing values", "made visible", "gaps silently vanish")),
    failures=(("Totals are too high", "GROUP BY serial HAVING COUNT(*) > 1", "deduplicate"),
              ("Join loses rows", "compare spelling and spaces", "TRIM and LOWER"), ("Group totals miss rows", "look for NULL", "name the unknown")),
    real_world="Keep the raw export untouched so the rules can be rerun and reviewed.",
    setup=no_setup, consoles=(("sqlite", "dirty"),),
    steps=(
        run("dupes", "Find duplicates", "Which serials repeat?",
            [f'{_LITE} "SELECT serial, COUNT(*) FROM raw_assets GROUP BY serial HAVING COUNT(*) > 1"'], [r"sqlite3\s+.*HAVING"],
            how="SN1 and SN4 appear twice."),
        run("gaps", "Find gaps", "Which rows lack a serial or a site?",
            [f'{_LITE} "SELECT * FROM raw_assets WHERE serial IS NULL OR site IS NULL"'], [r"sqlite3\s+.*IS NULL"],
            how="A row with no serial cannot be identified."),
        task("clean", "Build the clean table",
             "Create assets(serial, host, site): skip rows without a serial, trim and lower-case host, use 'unknown' for a missing site, one row per serial.",
             _clean, [f"{_LITE} \"CREATE TABLE assets AS SELECT DISTINCT serial, LOWER(TRIM(host)) AS host, COALESCE(site,'unknown') AS site "
                      "FROM raw_assets WHERE serial IS NOT NULL\""],
             ["SELECT DISTINCT", "LOWER(TRIM(host)) and COALESCE(site,'unknown')"]),
        quiz("quiz", "Check your understanding", "Why keep raw_assets after cleaning?",
             ["To use more disk", "So the rules can be checked and rerun", "SQL requires it", "To hide errors"], 1,
             "Cleaning is a transformation you must be able to reproduce."),
    ),
)

LESSONS = (SCHEMA, INDEXES, MYSQL_USERS, MYSQL_TUNE, PG_ROLES, PG_VIEWS, DATA_CHANGE, ANALYSIS, CLEANING)

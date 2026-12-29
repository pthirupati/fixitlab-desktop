"""Track lessons: databases, MySQL, PostgreSQL, SQLite and data science, each on a private database."""
from __future__ import annotations

from ._kit import lesson, run, task


def _rows(env, console: str, query: str) -> list:
    return env.consoles[console].rows(query)


def _sql(console: str, query: str, expected: list, why: str):
    def check(env):
        return _rows(env, console, query) == expected, why
    return check


def _index_on(console: str, table: str, *columns: str):
    """Some index on `table` starts with exactly these columns."""
    def check(env):
        for name, in _rows(env, console, f"SELECT name FROM pragma_index_list('{table}')"):
            got = [r[0] for r in _rows(env, console, f"SELECT name FROM pragma_index_info('{name}') ORDER BY seqno")]
            if got[:len(columns)] == list(columns):
                return True, ""
        return False, f"{table} needs an index on ({', '.join(columns)}), in that order."
    return check


def _catalog(console: str, query: str, expected: list, why: str):
    """A check that reads the server's own catalogue tables."""
    def check(env):
        c = env.consoles[console]
        c.db.refresh_catalog()
        return c.rows(query) == expected, why
    return check


def S(text: str) -> str:
    return f'sqlite3 lab.db "{text}"'


def M(text: str) -> str:
    return f'mysql -e "{text}"'


def P(text: str) -> str:
    return f'psql -c "{text}"'


_SQ, _MY, _PG = r"sqlite3\s+.*", r"mysql\s+.*", r"psql\s+.*"

# --------------------------------------------------------------------------- Databases
DB_BEGINNER = lesson(
    "database-model-and-keys", "Databases", "beginner", "Tables, keys and one fact in one place",
    "Split a list that repeats itself into two tables joined by a key.",
    simple="A database keeps each kind of thing in its own table. A key is the short label another table uses to point at a row.",
    analogy="A phone contact list: you store the number once and every call log points at the contact.",
    why="When the same fact is typed in many rows, the copies disagree sooner or later.",
    words={"primary key": "the column that identifies one row", "foreign key": "a column holding another table's key",
           "normalisation": "storing each fact once", "join": "putting rows of two tables side by side"},
    diagram="erDiagram\n  sites ||--o{ hosts : contains\n  sites {int id PK\n text name}\n  hosts {int id PK\n text name\n int site_id FK}",
    parts=[("sites table", "one row per site", "site names are retyped and differ"), ("hosts table", "one row per machine", "nothing to manage"),
           ("foreign key", "links a host to its site", "orphan rows that point nowhere")],
    failures=[("UNIQUE constraint failed", "SELECT the existing row", "update it instead of inserting a second one"),
              ("A join returns too many rows", "look at the ON condition", "join on the key, not on a repeated value"),
              ("A join returns nothing", "compare the key values", "insert the missing parent row")],
    real="Schema changes are written as migration files, reviewed like code and applied in order.",
    consoles=(("sqlite", "inventory"),),
    steps=[
        run("look", "Look at what you have", "The inventory has hosts, but no sites yet.", [S("SELECT * FROM hosts")], [_SQ + "SELECT"], how="Four hosts."),
        task("sites", "Create the parent table", "Create sites(id, name) and add london as id 1.",
             _sql("sqlite", "SELECT id, name FROM sites", [(1, "london")], "sites should hold exactly (1, 'london')."),
             [S("CREATE TABLE sites (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)"), S("INSERT INTO sites (id, name) VALUES (1,'london')")],
             ["id INTEGER PRIMARY KEY", "name TEXT NOT NULL UNIQUE"]),
        task("link", "Link the hosts", "Add hosts.site_id referring to sites, and put all four hosts in site 1.",
             _sql("sqlite", "SELECT COUNT(*) FROM hosts h JOIN sites s ON s.id = h.site_id", [(4,)], "All four hosts must join to a site."),
             [S("ALTER TABLE hosts ADD COLUMN site_id INTEGER REFERENCES sites(id)"), S("UPDATE hosts SET site_id = 1")],
             ["ALTER TABLE ... ADD COLUMN", "Then UPDATE every row."]),
        run("join", "Read across tables", "Show each host with its site name.",
            [S("SELECT h.name, s.name AS site FROM hosts h JOIN sites s ON s.id = h.site_id")], [_SQ + "JOIN"], how="The site name is stored once."),
    ],
    ask=("The london office is renamed. How many rows do you update?", "One, in sites", ["Every host row", "None", "Every table"],
         "The fact is stored once, so one update changes it everywhere."),
)

DB_INTERMEDIATE = lesson(
    "database-constraints-and-transactions", "Databases", "intermediate", "Let the database refuse bad data",
    "Use a CHECK constraint and a transaction so a transfer is all or nothing.",
    simple="A constraint is a rule the database enforces itself. A transaction is a group of changes that succeed together or not at all.",
    analogy="A bank counter that will not hand over cash unless the withdrawal is also written down.",
    why="Application bugs and crashes happen. Rules inside the database still hold.",
    words={"constraint": "a rule on the data", "transaction": "BEGIN ... COMMIT", "rollback": "undo an unfinished transaction",
           "atomic": "all or nothing"},
    diagram="sequenceDiagram\n  app->>db: BEGIN\n  app->>db: subtract from team-a\n  app->>db: add to team-b\n  app->>db: COMMIT\n  db-->>app: both or neither",
    parts=[("CHECK", "rejects impossible values", "negative balances appear"), ("transaction", "groups changes", "money vanishes on a crash"),
           ("primary key", "one account per name", "duplicates split the balance")],
    failures=[("CHECK constraint failed", "read the values", "the request is wrong; do not remove the rule"),
              ("database is locked", "who holds a transaction open?", "keep transactions short"),
              ("Only half the change is there", "no transaction was used", "wrap both statements")],
    real="Services retry a whole transaction, never half of one.",
    consoles=(("sqlite", "events"),),
    steps=[
        run("look", "Balances", "Note both balances.", [S("SELECT * FROM accounts")], [_SQ + "accounts"], how="team-a 500, team-b 100."),
        run("refuse", "Try to overdraw", "Take 900 from team-b.", [S("UPDATE accounts SET credit = credit - 900 WHERE name = 'team-b'") ],
            [_SQ + "UPDATE"], ok_codes=(1,), how="CHECK constraint failed, so nothing changed."),
        task("transfer", "Transfer safely", "Move 200 from team-a to team-b inside one transaction.",
             _sql("sqlite", "SELECT name, credit FROM accounts ORDER BY name", [("team-a", 300), ("team-b", 300)],
                  "team-a and team-b should both end with 300."),
             [S("BEGIN; UPDATE accounts SET credit = credit - 200 WHERE name='team-a'; UPDATE accounts SET credit = credit + 200 WHERE name='team-b'; COMMIT;")],
             ["BEGIN; ...; ...; COMMIT;", "Give both UPDATE statements in one command."]),
        run("verify", "Verify", "The total must be unchanged.", [S("SELECT SUM(credit) FROM accounts")], [_SQ + "SUM"], how="600, as before."),
    ],
    ask=("The program crashes after the first UPDATE and before COMMIT. What is saved?", "Neither change",
         ["The first change", "Both changes", "A random one"], "Uncommitted work is rolled back."),
)

DB_ADVANCED = lesson(
    "database-indexes-and-plans", "Databases", "advanced", "Read the plan before you add an index",
    "Find a full scan, add a composite index and prove the query uses it.",
    simple="Without an index the database reads every row. An index is a sorted copy of some columns that lets it jump to the matches.",
    analogy="The index at the back of a book against reading every page.",
    why="A query that is fine with a thousand rows stops the service with fifty million.",
    words={"full scan": "reading every row", "index": "a sorted lookup structure", "query plan": "how the engine will run a query",
           "selectivity": "how much a condition narrows the rows"},
    diagram="flowchart LR\n  q[\"WHERE host AND level\"] --> p{\"plan\"}\n  p -->|no index| scan[\"SCAN events\"]\n  p -->|index host,level| seek[\"SEARCH using index\"]",
    parts=[("planner", "chooses the access path", "slow paths go unnoticed"), ("composite index", "serves both conditions", "the engine filters by hand"),
           ("EXPLAIN", "shows the choice", "you guess")],
    failures=[("Index exists but is not used", "EXPLAIN the query", "the leading column must be in the WHERE clause"),
              ("Writes became slow", "count the indexes", "drop unused ones"),
              ("Plan changed after data grew", "refresh statistics", "run ANALYZE")],
    real="Add large indexes online where the server supports it, outside peak hours.",
    consoles=(("sqlite", "events"),),
    steps=[
        run("plan", "Read the plan", "Ask how the engine would run the query.",
            [S("EXPLAIN QUERY PLAN SELECT * FROM events WHERE host='web02' AND level='error'")], [_SQ + "EXPLAIN"], how="SCAN means every row is read."),
        task("index", "Add the index", "Index events on host, then level.", _index_on("sqlite", "events", "host", "level"),
             [S("CREATE INDEX events_host_level ON events (host, level)")], ["CREATE INDEX name ON events (host, level)"]),
        run("after", "Read the plan again", "The same question, a different path.",
            [S("EXPLAIN QUERY PLAN SELECT * FROM events WHERE host='web02' AND level='error'")], [_SQ + "EXPLAIN"],
            how="SEARCH ... USING INDEX events_host_level."),
    ],
    ask=("The index is on (host, level). Which query cannot seek with it?", "WHERE level = 'error'",
         ["WHERE host = 'web02'", "WHERE host = 'web02' AND level = 'error'", "WHERE level = 'error' AND host = 'web02'"],
         "A composite index is usable from its leftmost column."),
)

# --------------------------------------------------------------------------- MySQL
MYSQL_ADVANCED = lesson(
    "mysql-composite-indexes", "MySQL", "advanced", "Composite indexes and EXPLAIN",
    "Make a filtered, sorted query use one index.",
    simple="InnoDB finds rows through B-tree indexes. A composite index helps when the query uses its columns from the left.",
    analogy="A phone book sorted by surname then first name helps with surnames, not with first names alone.",
    why="Most MySQL performance incidents are a missing or wrongly ordered index.",
    words={"EXPLAIN": "shows the chosen plan", "type: ALL": "a full table scan", "key": "the index chosen", "filesort": "an extra sorting pass"},
    diagram="flowchart LR\n  c[\"client\"] --> o[\"optimizer\"] --> i[\"secondary index (status, total)\"] --> pk[\"clustered primary key\"] --> r[\"row\"]",
    parts=[("optimizer", "picks an index", "full scans"), ("secondary index", "finds matching keys", "every row is examined"),
           ("clustered index", "holds the rows by primary key", "nothing to return")],
    failures=[("type ALL in EXPLAIN", "is the filtered column indexed?", "add an index that starts with it"),
              ("Using filesort", "compare ORDER BY with the index order", "append the sort column to the index"),
              ("Duplicate key name", "SHOW INDEX FROM the table", "reuse or rename the index")],
    real="Test the plan against production-sized data; small tables mislead the optimizer.",
    consoles=(("mysql", "orders"),),
    steps=[
        run("plan", "Explain the query", "Open orders, biggest first.", [M("EXPLAIN SELECT id, total FROM orders WHERE status='open' ORDER BY total DESC")],
            [_MY + "EXPLAIN"], how="No key is used."),
        task("index", "Create one index for both", "Index orders on status, then total.", _index_on("mysql", "orders", "status", "total"),
             [M("CREATE INDEX idx_status_total ON orders (status, total)")], ["CREATE INDEX name ON orders (status, total)"]),
        run("after", "Explain again", "Check the chosen key.", [M("EXPLAIN SELECT id, total FROM orders WHERE status='open' ORDER BY total DESC")],
            [_MY + "EXPLAIN"], how="The new index appears as the key."),
        run("list", "Review the indexes", "List what the table now carries.", [M("SHOW INDEX FROM orders")], [_MY + "SHOW"],
            how="Every index costs something on each write."),
    ],
    ask=("Why put status before total?", "status is filtered by equality, total is used for the order",
         ["total is larger", "MySQL requires alphabetical order", "It makes writes free"], "Equality columns first, then the sort column."),
)

MYSQL_PRODUCTION = lesson(
    "mysql-safe-production-change", "MySQL", "production", "Change production data with a way back",
    "Copy the affected rows, change them in a transaction and verify the count.",
    simple="Before a data fix, save what you are about to change, make the change in one transaction and count what moved.",
    analogy="Photograph the wiring before you move a cable.",
    why="An UPDATE with a wrong WHERE clause is a classic outage.",
    words={"backup table": "a copy of the rows you will touch", "COMMIT": "make changes permanent", "least privilege": "only the rights needed",
           "rollback plan": "how you undo it"},
    diagram="flowchart LR\n  count[\"count rows\"] --> copy[\"copy to backup table\"] --> tx[\"BEGIN, UPDATE, COMMIT\"] --> verify[\"verify\"]\n  verify -. wrong .-> restore[\"restore from copy\"]",
    parts=[("dry count", "predicts the impact", "surprises"), ("backup table", "undo source", "no way back"), ("read-only account", "lets others check", "people use root to look")],
    failures=[("Rows affected is higher than expected", "compare with your count", "ROLLBACK before committing"),
              ("Lock wait timeout exceeded", "SHOW PROCESSLIST", "find the long transaction"),
              ("Replica lag after a large change", "SHOW REPLICA STATUS", "change in small batches")],
    real="Binary logs plus a full backup give point-in-time recovery; the copy table is only the quick undo.",
    consoles=(("mysql", "orders"),),
    steps=[
        run("count", "Count first", "How many orders are open?", [M("SELECT COUNT(*) FROM orders WHERE status='open'")], [_MY + "COUNT"], how="3 rows."),
        task("copy", "Save the rows", "Create orders_backup holding the open orders.",
             _sql("mysql", "SELECT COUNT(*) FROM orders_backup", [(3,)], "orders_backup should hold the 3 rows that are open now."),
             [M("CREATE TABLE orders_backup AS SELECT * FROM orders WHERE status='open'")], ["CREATE TABLE ... AS SELECT ..."]),
        task("change", "Apply in a transaction", "Mark open orders under 100 as cancelled.",
             _sql("mysql", "SELECT id FROM orders WHERE status='cancelled' ORDER BY id", [(3,), (4,)],
                  "Only order 3 should be newly cancelled (order 4 already was)."),
             [M("START TRANSACTION; UPDATE orders SET status='cancelled' WHERE status='open' AND total < 100; COMMIT;")],
             ["START TRANSACTION; UPDATE ...; COMMIT;", "status='open' AND total < 100"]),
        run("verify", "Verify against the copy", "Show what differs from the saved rows.",
            [M("SELECT b.id, b.status AS before_change, o.status AS after_change FROM orders_backup b JOIN orders o ON o.id=b.id WHERE b.status <> o.status")],
            [_MY + "JOIN"], how="Exactly one row."),
        run("account", "Give auditors read-only access", "Create an account that can only read.",
            [M("CREATE USER 'auditor'@'%' IDENTIFIED BY 'Use-A-Secret-Store-1'"), M("GRANT SELECT ON lab.orders TO 'auditor'@'%'")],
            [_MY + "CREATE USER", _MY + "GRANT"], how="SELECT only."),
    ],
    ask=("Your UPDATE reports 300 rows but you expected 3, and you have not committed. What now?", "ROLLBACK",
         ["COMMIT and fix later", "Restart the server", "Drop the table"], "Uncommitted changes can be thrown away safely."),
)

# --------------------------------------------------------------------------- PostgreSQL
PG_ADVANCED = lesson(
    "postgresql-activity-and-indexes", "PostgreSQL", "advanced", "What is the server doing, and why is it slow?",
    "Read pg_stat_activity, explain a query and index it.",
    simple="PostgreSQL publishes what every connection is doing in views you can query with SQL.",
    analogy="The departures board: who is running, who is waiting.",
    why="During an incident you need facts about sessions and plans before restarting anything.",
    words={"backend": "the process serving one connection", "pg_stat_activity": "one row per backend", "Seq Scan": "reads the whole table",
           "MVCC": "readers see a snapshot, so reads do not block writes"},
    diagram="flowchart LR\n  c[\"clients\"] --> pm[\"postmaster\"] --> be[\"backend per connection\"] --> sb[\"shared buffers\"] --> disk[\"tables, indexes, WAL\"]",
    parts=[("backend", "runs your SQL", "no connection"), ("statistics views", "show activity", "you guess"), ("index", "shortens the path", "sequential scans")],
    failures=[("too many clients already", "count pg_stat_activity", "use a connection pooler"),
              ("Query hangs", "check wait_event", "find and end the blocker"),
              ("Index not used", "EXPLAIN", "run ANALYZE and check the column order")],
    real="Use CREATE INDEX CONCURRENTLY on a busy table so writes are not blocked.",
    consoles=(("postgresql", "orders"),),
    steps=[
        run("who", "Who is connected?", "Look at the activity view.", [P("SELECT pid, usename, state, query FROM pg_stat_activity")],
            [_PG + "pg_stat_activity"], how="Your own session appears."),
        run("plan", "Explain", "How is the query run?", [P("EXPLAIN SELECT * FROM orders WHERE customer_id = 1")], [_PG + "EXPLAIN"], how="A scan of the table."),
        task("index", "Index the join column", "Create an index on orders(customer_id).", _index_on("postgresql", "orders", "customer_id"),
             [P("CREATE INDEX CONCURRENTLY orders_customer_idx ON orders (customer_id)")], ["CREATE INDEX CONCURRENTLY name ON orders (customer_id)"]),
        run("after", "Confirm", "List the indexes.", [P("SELECT indexname, indexdef FROM pg_indexes WHERE tablename='orders'")],
            [_PG + "pg_indexes"], how="PostgreSQL does not index foreign key columns for you."),
    ],
    ask=("Why CONCURRENTLY?", "It builds the index without blocking writes",
         ["It is faster", "It skips the disk", "It makes the index unique"], "It takes longer but the table stays writable."),
)

PG_PRODUCTION = lesson(
    "postgresql-production-care", "PostgreSQL", "production", "Vacuum, statistics and safe settings",
    "Refresh statistics, reclaim dead rows and stop idle transactions from holding them.",
    simple="Updates leave old row versions behind. VACUUM makes the space reusable, and ANALYZE tells the planner what the data looks like.",
    analogy="Clearing used plates so the tables can be seated again.",
    why="Neglected vacuum leads to bloat, bad plans and in the worst case a forced shutdown to prevent transaction ID wraparound.",
    words={"dead tuple": "an old row version", "autovacuum": "the background cleaner", "ANALYZE": "collects planner statistics",
           "ALTER SYSTEM": "persists a setting"},
    diagram="flowchart LR\n  upd[\"UPDATE / DELETE\"] --> dead[\"dead tuples\"] --> av[\"autovacuum\"] --> free[\"reusable space\"]\n  idle[\"idle in transaction\"] -. blocks .-> av",
    parts=[("autovacuum", "cleans continuously", "bloat"), ("statistics", "guide the planner", "bad plans"),
           ("timeout", "ends forgotten transactions", "vacuum cannot remove anything")],
    failures=[("Table keeps growing", "n_dead_tup and last_autovacuum", "find what holds old snapshots"),
              ("Setting had no effect", "pg_settings pending_restart", "reload, or restart if required"),
              ("Plan suddenly bad", "last_analyze", "ANALYZE the table")],
    real="Watch dead tuples and the oldest transaction age in monitoring, not after users complain.",
    consoles=(("postgresql", "orders"),),
    steps=[
        run("churn", "Make dead rows", "Change every order once.", [P("UPDATE orders SET total = total + 1")], [_PG + "UPDATE"], how="Six old versions remain."),
        run("vacuum", "Clean and analyse", "Vacuum the table and refresh statistics.", [P("VACUUM ANALYZE orders")], [_PG + "VACUUM"], how="Space is now reusable."),
        task("timeout", "Stop forgotten transactions", "Persist idle_in_transaction_session_timeout = '5min' and reload.",
             _catalog("postgresql", "SELECT setting FROM pg_catalog.pg_settings WHERE name='idle_in_transaction_session_timeout'", [("300000",)],
                      "The running setting is not 5 minutes yet: ALTER SYSTEM, then pg_reload_conf()."),
             [P("ALTER SYSTEM SET idle_in_transaction_session_timeout = '5min'"), P("SELECT pg_reload_conf()")],
             ["ALTER SYSTEM SET name = 'value'", "SELECT pg_reload_conf()"]),
        run("check", "Verify", "Read the live value.", [P("SHOW idle_in_transaction_session_timeout")], [_PG + "SHOW"], how="300000ms, which is 5 minutes."),
    ],
    ask=("What most often stops vacuum from removing dead rows?", "A long-open transaction",
         ["Too many indexes", "A full buffer cache", "Using UTF8"], "Rows still visible to an old snapshot cannot be removed."),
)

# --------------------------------------------------------------------------- SQLite
SQLITE_ADVANCED = lesson(
    "sqlite-views-and-windows", "SQLite", "advanced", "Views and window functions",
    "Answer a ranking question once and give it a name.",
    simple="A window function calculates across related rows without collapsing them. A view saves a query under a name.",
    analogy="Ranking runners inside each age group while keeping every runner on the list.",
    why="Reports need 'top per group', which plain GROUP BY cannot return.",
    words={"window": "the rows a calculation sees", "PARTITION BY": "restart per group", "view": "a named query"},
    diagram="flowchart LR\n  t[\"products\"] --> w[\"RANK() OVER (PARTITION BY category ORDER BY price DESC)\"] --> v[\"view top_price\"] --> app[\"report\"]",
    parts=[("window function", "ranks within a group", "one query per category"), ("view", "one definition", "copied SQL drifts"),
           ("base table", "holds the data", "nothing to report")],
    failures=[("misuse of window function", "it is in WHERE", "rank in a subquery, then filter"),
              ("Ties give two winners", "RANK against ROW_NUMBER", "add a tie-break column"),
              ("view already exists", "list sqlite_master", "DROP VIEW first")],
    real="SQLite runs inside the application, so views ship with the app's migrations.",
    consoles=(("sqlite", "prices"),),
    steps=[
        run("rank", "Rank within a group", "Rank products by price in each category.",
            [S("SELECT category, sku, price, RANK() OVER (PARTITION BY category ORDER BY price DESC) AS r FROM products")],
            [_SQ + "RANK"], how="r restarts for each category."),
        task("view", "Name the answer", "Create view top_price with the dearest sku of each category (columns category, sku).",
             _sql("sqlite", "SELECT category, sku FROM top_price ORDER BY category",
                  [("network", "nic-25g"), ("power", "psu-1400"), ("storage", "ssd-4t")], "top_price should list one dearest sku per category."),
             [S("CREATE VIEW top_price AS SELECT category, sku FROM (SELECT category, sku, RANK() OVER (PARTITION BY category ORDER BY price DESC) AS r FROM products) WHERE r = 1")],
             ["Rank in a subquery, then keep r = 1.", "CREATE VIEW name AS SELECT ..."]),
        run("use", "Use it", "Query the view like a table.", [S("SELECT * FROM top_price")], [_SQ + "top_price"], how="Three rows."),
    ],
    ask=("Does a plain view store its rows?", "No, it runs its query each time", ["Yes, a copy", "Only the first run", "Only in WAL mode"],
         "A view is a saved query."),
)

SQLITE_PRODUCTION = lesson(
    "sqlite-production-integrity", "SQLite", "production", "Triggers and an audit trail",
    "Record every price change inside the database and verify the file.",
    simple="A trigger is SQL the database runs by itself when a row changes.",
    analogy="A door that logs each opening without anyone remembering to.",
    why="In production you must be able to say what changed and when, even for manual fixes.",
    words={"trigger": "automatic action on a change", "OLD / NEW": "the row before and after", "integrity_check": "verifies the file's structure"},
    diagram="flowchart LR\n  app[\"UPDATE products\"] --> t[\"trigger\"] --> a[\"price_audit\"]\n  app --> p[\"products\"]",
    parts=[("trigger", "writes the audit row", "changes go unrecorded"), ("audit table", "history", "no evidence"),
           ("integrity check", "detects a damaged file", "corruption is found by users")],
    failures=[("Audit is empty", "was the trigger created before the change?", "create it first"),
              ("database is locked", "one writer at a time", "keep writes short and set a busy timeout"),
              ("database disk image is malformed", "PRAGMA integrity_check", "restore from a backup taken with .backup or VACUUM INTO")],
    real="Never copy a live SQLite file with cp while it is being written; use the backup API, .backup or VACUUM INTO.",
    consoles=(("sqlite", "prices"),),
    steps=[
        run("table", "Create the audit table", "It holds the old and new price.",
            [S("CREATE TABLE price_audit (sku TEXT, old_price INTEGER, new_price INTEGER, at TEXT DEFAULT CURRENT_TIMESTAMP)")],
            [_SQ + "price_audit"], how="Empty for now."),
        task("trigger", "Record every change", "Add an AFTER UPDATE OF price trigger on products that inserts into price_audit.",
             _sql("sqlite", "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND tbl_name='products'", [(1,)], "products needs one trigger."),
             [S("CREATE TRIGGER log_price AFTER UPDATE OF price ON products BEGIN INSERT INTO price_audit (sku, old_price, new_price) VALUES (OLD.sku, OLD.price, NEW.price); END")],
             ["CREATE TRIGGER name AFTER UPDATE OF price ON products BEGIN ...; END", "Use OLD.price and NEW.price."]),
        task("change", "Change a price", "Set nic-25g to 229.",
             _sql("sqlite", "SELECT sku, old_price, new_price FROM price_audit", [("nic-25g", 249, 229)], "The audit should show 249 to 229 once."),
             [S("UPDATE products SET price = 229 WHERE sku = 'nic-25g'")], ["UPDATE products SET price = ... WHERE sku = ..."]),
        run("check", "Verify the file", "Ask SQLite to check itself.", [S("PRAGMA integrity_check")], [_SQ + "integrity_check"], how="ok."),
    ],
    ask=("Someone updates the price with a manual query, bypassing the application. Is it audited?", "Yes, the trigger runs in the database",
         ["No", "Only for the app user", "Only after a restart"], "The rule lives with the data."),
)

# --------------------------------------------------------------------------- Data science
DS_ADVANCED = lesson(
    "data-science-rolling-average", "Data science", "advanced", "Features over time: moving averages",
    "Smooth noisy latency and find the host that changed.",
    simple="A moving average replaces each point with the mean of the last few, so a lasting change stands out from a blip.",
    analogy="Judging your commute by the last week, not by one bad morning.",
    why="Models and alerts built on raw points react to noise.",
    words={"feature": "a number computed for a model", "window": "the points averaged", "leakage": "using future data by mistake"},
    diagram="flowchart LR\n  raw[\"samples\"] --> win[\"AVG over previous 3\"] --> feat[\"feature table\"] --> model[\"model or alert\"]",
    parts=[("raw samples", "the truth", "nothing to learn from"), ("window", "smooths", "noise drives decisions"), ("feature table", "reused by training and serving", "they disagree")],
    failures=[("Good offline, bad live", "does the window include future rows?", "use ROWS BETWEEN n PRECEDING AND CURRENT ROW"),
              ("Hosts mixed together", "missing PARTITION BY", "partition by host"), ("Jagged result", "window too small", "widen it")],
    real="Compute training and serving features with the same code.",
    consoles=(("sqlite", "metrics"),),
    steps=[
        run("raw", "See the raw data", "One host behaves differently.", [S("SELECT * FROM samples ORDER BY host, minute")], [_SQ + "samples"], how="Four points per host."),
        task("feature", "Build the feature table", "Create features(host, minute, avg3): the mean of this and the two previous samples of the same host.",
             _sql("sqlite", "SELECT COUNT(*), CAST(MAX(avg3) AS INTEGER) FROM features WHERE host='web02'", [(4, 906)],
                  "features should hold a trailing 3-sample average per host."),
             [S("CREATE TABLE features AS SELECT host, minute, AVG(latency_ms) OVER (PARTITION BY host ORDER BY minute ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS avg3 FROM samples")],
             ["PARTITION BY host ORDER BY minute", "ROWS BETWEEN 2 PRECEDING AND CURRENT ROW"]),
        run("flag", "Find the change", "Which hosts' latest average is above 200 ms?",
            [S("SELECT host, avg3 FROM features WHERE minute = 4 AND avg3 > 200")], [_SQ + "avg3"], how="Only web02."),
    ],
    ask=("Why must the window end at the current row?", "Future values are not known when the model runs",
         ["It is faster", "SQL forbids anything else", "To save disk"], "Using them in training is leakage."),
)

DS_PRODUCTION = lesson(
    "data-science-quality-gate", "Data science", "production", "A data quality gate before the model",
    "Reject duplicate and incomplete records, and publish the counts.",
    simple="A quality gate checks new data against rules and only lets clean rows through, keeping the rest with a reason.",
    analogy="Inspection at the loading dock.",
    why="A model fed bad data gives confident wrong answers and nobody sees an error.",
    words={"schema check": "required fields and types", "deduplication": "one record per key", "quarantine": "rejected rows kept for review"},
    diagram="flowchart LR\n  raw[\"raw_assets\"] --> gate{\"rules\"}\n  gate -->|pass| clean[\"assets_clean\"]\n  gate -->|fail| q[\"assets_rejected\"]\n  clean --> train[\"training or scoring\"]",
    parts=[("rules", "define good data", "anything gets in"), ("clean table", "input to the model", "garbage results"), ("quarantine", "evidence", "silent loss")],
    failures=[("Row counts do not add up", "count in, clean and rejected", "every row goes somewhere"),
              ("Duplicates survive", "case and spaces differ", "normalise before DISTINCT"), ("Gate passes everything", "NULL comparisons", "use IS NULL")],
    real="Alert when the rejected share jumps: it usually means an upstream change.",
    consoles=(("sqlite", "dirty"),),
    steps=[
        run("profile", "Profile the input", "Count rows, missing serials and missing sites.",
            [S("SELECT COUNT(*) AS rows_in, SUM(serial IS NULL) AS no_serial, SUM(site IS NULL) AS no_site FROM raw_assets")], [_SQ + "rows_in"], how="7 rows, 1 and 1."),
        task("clean", "Let good rows through", "Create assets_clean: distinct rows with a serial and a site, host trimmed and lower case.",
             _sql("sqlite", "SELECT serial, host, site FROM assets_clean ORDER BY serial", [("SN1", "web01", "lon"), ("SN2", "web02", "lon"), ("SN4", "app01", "fra")],
                  "assets_clean should hold SN1, SN2 and SN4 once each, with host names normalised."),
             [S("CREATE TABLE assets_clean AS SELECT DISTINCT serial, lower(trim(host)) AS host, site FROM raw_assets WHERE serial IS NOT NULL AND site IS NOT NULL")],
             ["DISTINCT, lower(trim(host))", "WHERE serial IS NOT NULL AND site IS NOT NULL"]),
        task("reject", "Quarantine the rest", "Create assets_rejected with the rows that have no serial or no site.",
             _sql("sqlite", "SELECT COUNT(*) FROM assets_rejected", [(2,)], "assets_rejected should hold the 2 incomplete rows."),
             [S("CREATE TABLE assets_rejected AS SELECT * FROM raw_assets WHERE serial IS NULL OR site IS NULL")], ["WHERE serial IS NULL OR site IS NULL"]),
        run("report", "Publish the counts", "State what happened to each row.",
            [S("SELECT (SELECT COUNT(*) FROM raw_assets) AS rows_in, (SELECT COUNT(*) FROM assets_clean) AS clean, (SELECT COUNT(*) FROM assets_rejected) AS rejected")],
            [_SQ + "rejected"], how="7 in, 3 clean, 2 rejected, 2 duplicates."),
    ],
    ask=("Why keep rejected rows?", "To explain the loss and fix the source", ["To train on them", "To save space", "SQL requires it"],
         "A silent filter hides upstream faults."),
)

LESSONS = (DB_BEGINNER, DB_INTERMEDIATE, DB_ADVANCED, MYSQL_ADVANCED, MYSQL_PRODUCTION, PG_ADVANCED, PG_PRODUCTION,
           SQLITE_ADVANCED, SQLITE_PRODUCTION, DS_ADVANCED, DS_PRODUCTION)

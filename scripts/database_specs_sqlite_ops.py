"""SQLite labs, part 2: features that make SQLite a serious embedded database (FTS5, JSON, upsert, STRICT tables, generated columns,
recursive CTEs, window functions, WITHOUT ROWID). Everything runs on a real SQLite engine; grading is on rows, schema and query plans."""
from database_lab_common import calc, seq, test

TECH = "sqlite"
ENGINE = (
    "A real SQLite engine (Python's sqlite3, SQLite 3.37 or newer in the sandbox). Check Solution builds the read-only fixture, applies your solution.sql, "
    "then runs hidden queries against the result."
)
LABS = []


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE)
    kw.setdefault("shortcuts", [])
    kw.setdefault("limits", ["Real SQLite in memory: no file locking, WAL or crash behaviour is exercised here (journal_mode reports 'memory')."])
    LABS.append(kw)


# ---------------------------------------------------------------------------------------------------------------------
# 1. FTS5 search with triggers that keep the index in sync
# ---------------------------------------------------------------------------------------------------------------------
_F1 = """
CREATE TABLE articles (id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL);
INSERT INTO articles (id, title, body) VALUES
 (1, 'WAL mode explained', 'SQLite write-ahead logging lets readers and one writer work at the same time. The wal file is checkpointed back into the database.'),
 (2, 'Choosing a journal mode', 'DELETE, TRUNCATE, PERSIST, MEMORY, WAL and OFF are the journal modes of SQLite. Use WAL for concurrent readers.'),
 (3, 'Backups with VACUUM INTO', 'VACUUM INTO writes a compacted copy of the database file. It is a safe way to take an online backup.'),
 (4, 'Index design for filters', 'Put equality columns first, then the range column. Covering indexes avoid reading table rows.'),
 (5, 'Replication is not built in', 'SQLite has no replication. Litestream streams the wal file to object storage for disaster recovery.'),
 (6, 'Foreign keys are off by default', 'Run PRAGMA foreign_keys = ON for every connection. Without it SQLite accepts orphan rows.'),
 (7, 'Full text search with FTS5', 'FTS5 virtual tables index text. Use MATCH to search and bm25 to rank results. Prefix queries use a star.'),
 (8, 'Date and time functions', 'SQLite stores dates as text, real numbers or integers. strftime and date functions convert between them.');
"""
add(
    slug="sq-fts5-search-index-with-triggers",
    title="Search is a LIKE '%word%' scan and ranks nothing: build a full-text index that stays in sync",
    difficulty="medium", minutes=25, xp=180,
    summary="Create an FTS5 index over articles, keep it in step with INSERT, UPDATE and DELETE using triggers, and rank results with bm25.",
    symptom=(
        "The help-centre search runs WHERE body LIKE '%word%' over every article, finds only exact substrings, and returns results in id order, not relevance order. "
        "Someone tried a copy of the table for search and it went stale the first time an article was edited."
    ),
    instructions=(
        "Create an FTS5 virtual table named articles_fts over articles(title, body), using the articles table as its external content (content='articles', content_rowid='id'), "
        "and fill it from the existing rows. Keep it in sync with three triggers on articles (after insert, after delete, after update).\n\n"
        "After your script:\n"
        "  - SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'wal' ORDER BY bm25(articles_fts, 10.0, 1.0) returns the matching articles, most relevant first with the title weighted ten times the body (article 1, whose title has WAL, comes first);\n"
        "  - a prefix search 'repl*' finds article 5;\n"
        "  - inserting, updating and deleting rows in articles is reflected in search results immediately;\n"
        "  - articles itself is unchanged (8 rows)."
    ),
    files=[
        {"path": "schema.sql", "content": _F1.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE VIRTUAL TABLE articles_fts USING fts5(...);\n-- then INSERT the existing rows into the index and add the three sync triggers\n", "readonly": False},
    ],
    visible=[("a search returns the most relevant article first", test("r = rows(\"SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'wal' ORDER BY bm25(articles_fts, 10.0, 1.0)\")\nassert r and r[0][0] == 1, r")),
             ("prefix search works", test("assert [x[0] for x in rows(\"SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'repl*'\")] == [5]"))],
    hidden=[
        ("it is an FTS5 table over the articles content", test("sql_ = scalar(\"SELECT sql FROM sqlite_master WHERE name = 'articles_fts'\")\nassert 'fts5' in sql_.lower() and 'content' in sql_.lower(), sql_")),
        ("every existing article is searchable", test("assert sorted(x[0] for x in rows(\"SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'sqlite OR fts5 OR index OR vacuum'\")) == [1, 2, 3, 4, 5, 6, 7, 8]")),
        ("an inserted article is found at once", test("db.execute(\"INSERT INTO articles (id, title, body) VALUES (9, 'Tuning checkpoints', 'Adjust wal_autocheckpoint to control checkpoint frequency.')\")\nassert [x[0] for x in rows(\"SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'checkpoint*' ORDER BY rowid\")][-1] == 9")),
        ("an updated article is re-indexed", test("db.execute(\"UPDATE articles SET body = 'Nothing about that topic remains here.' WHERE id = 5\")\nassert rows(\"SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'litestream'\") == []\nassert 5 in [x[0] for x in rows(\"SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'remains'\")]")),
        ("a deleted article disappears from search", test("db.execute('DELETE FROM articles WHERE id = 1')\nassert 1 not in [x[0] for x in rows(\"SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'wal'\")]")),
        ("three sync triggers exist on articles", test("assert scalar(\"SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'articles'\") == 3")),
        ("the base table is unchanged", test("assert scalar('SELECT COUNT(*) FROM articles') == 8")),
    ],
    hints=[
        "A LIKE '%word%' scan cannot use an index and has no relevance. SQLite's full-text engine is FTS5: CREATE VIRTUAL TABLE articles_fts USING fts5(title, body, content='articles', content_rowid='id');",
        "content='articles' makes it an external-content index: it stores only the index, not a second copy of the text, so it is your job to keep it in sync. First load it: INSERT INTO articles_fts(rowid, title, body) SELECT id, title, body FROM articles;",
        "Insert trigger: CREATE TRIGGER articles_ai AFTER INSERT ON articles BEGIN INSERT INTO articles_fts(rowid, title, body) VALUES (new.id, new.title, new.body); END;",
        "Delete and update need the special 'delete' command with the OLD values: INSERT INTO articles_fts(articles_fts, rowid, title, body) VALUES ('delete', old.id, old.title, old.body); then (for update) insert the new values.",
        "Rank with ORDER BY bm25(articles_fts, 10.0, 1.0) (one weight per column: title counts 10x; lower is better). Check: SELECT rowid FROM articles_fts WHERE articles_fts MATCH 'wal' ORDER BY bm25(articles_fts); and the prefix form MATCH 'repl*'.",
    ],
    solution=(
        "CREATE VIRTUAL TABLE articles_fts USING fts5(title, body, content='articles', content_rowid='id');\n"
        "INSERT INTO articles_fts(rowid, title, body) SELECT id, title, body FROM articles;\n"
        "CREATE TRIGGER articles_ai AFTER INSERT ON articles BEGIN\n  INSERT INTO articles_fts(rowid, title, body) VALUES (new.id, new.title, new.body);\nEND;\n"
        "CREATE TRIGGER articles_ad AFTER DELETE ON articles BEGIN\n  INSERT INTO articles_fts(articles_fts, rowid, title, body) VALUES ('delete', old.id, old.title, old.body);\nEND;\n"
        "CREATE TRIGGER articles_au AFTER UPDATE ON articles BEGIN\n  INSERT INTO articles_fts(articles_fts, rowid, title, body) VALUES ('delete', old.id, old.title, old.body);\n"
        "  INSERT INTO articles_fts(rowid, title, body) VALUES (new.id, new.title, new.body);\nEND;\n"
    ),
    shortcuts=[
        ("index without triggers (goes stale)", "CREATE VIRTUAL TABLE articles_fts USING fts5(title, body, content='articles', content_rowid='id');\nINSERT INTO articles_fts(rowid, title, body) SELECT id, title, body FROM articles;\n"),
        ("copy table instead of FTS", "CREATE TABLE articles_fts AS SELECT id AS rowid, title, body FROM articles;\n"),
        ("FTS5 without loading the old rows", "CREATE VIRTUAL TABLE articles_fts USING fts5(title, body, content='articles', content_rowid='id');\nCREATE TRIGGER articles_ai AFTER INSERT ON articles BEGIN INSERT INTO articles_fts(rowid, title, body) VALUES (new.id, new.title, new.body); END;\n"),
        ("insert trigger only", "CREATE VIRTUAL TABLE articles_fts USING fts5(title, body, content='articles', content_rowid='id');\nINSERT INTO articles_fts(rowid, title, body) SELECT id, title, body FROM articles;\nCREATE TRIGGER articles_ai AFTER INSERT ON articles BEGIN INSERT INTO articles_fts(rowid, title, body) VALUES (new.id, new.title, new.body); END;\n"),
    ],
    tags=["fts5", "full-text-search", "triggers", "bm25"],
    learn=["Build an FTS5 external-content index and load it",
           "Keep it in sync with insert, update and delete triggers (the 'delete' command)",
           "Rank with bm25 and use prefix queries"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 2. JSON payloads: report over json_each and an expression index
# ---------------------------------------------------------------------------------------------------------------------
_F2 = f"""
CREATE TABLE events (id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
INSERT INTO events (id, payload) {seq(3000)}
  SELECT n, json_object('type', CASE WHEN n % 5 = 0 THEN 'purchase' ELSE 'view' END,
                        'user', json_object('id', 1 + (n * 7919) % 300, 'country', CASE n % 4 WHEN 0 THEN 'DE' WHEN 1 THEN 'FR' WHEN 2 THEN 'ES' ELSE NULL END),
                        'items', CASE WHEN n % 5 = 0 THEN json_array(json_object('sku', 'A' || (n % 7), 'qty', 1 + n % 3, 'price_cents', 1000 + (n % 5) * 100),
                                                                    json_object('sku', 'B' || (n % 4), 'qty', 1, 'price_cents', 500)) ELSE json_array() END)
  FROM seq;
"""
add(
    slug="sq-json-payload-report-and-index",
    title="The event payloads are JSON: revenue per country, and a lookup by user that scans 3,000 documents",
    difficulty="medium", minutes=25, xp=180,
    summary="Report revenue from nested JSON items with json_each and index the user id with an expression index so lookups stop scanning.",
    symptom=(
        "Analytics asks for revenue per country from the purchase events (each has an items array with qty and price_cents). Support looks up all events of one user, "
        "and EXPLAIN QUERY PLAN says SCAN events. Some events have no country at all."
    ),
    instructions=(
        "Create a view purchases_by_country(country, orders, revenue_cents):\n"
        "  - only events whose type is 'purchase';\n"
        "  - revenue is the sum over the items array of qty * price_cents; orders counts purchase events;\n"
        "  - events with no country are reported as 'unknown' (not dropped, not NULL).\n\n"
        "And make this lookup use an index instead of scanning:  SELECT id FROM events WHERE json_extract(payload, '$.user.id') = 42;  (an index on the same expression). "
        "The events table must not change."
    ),
    files=[
        {"path": "schema.sql", "content": _F2.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE VIEW purchases_by_country AS ... json_extract / json_each\n-- CREATE INDEX ... ON events (json_extract(payload, '$.user.id'));\n", "readonly": False},
    ],
    visible=[("the view reports every country including unknown", test("assert sorted(x[0] for x in rows('SELECT country FROM purchases_by_country')) == ['DE', 'ES', 'FR', 'unknown']")),
             ("the user lookup uses an index", test("p = plan(\"SELECT id FROM events WHERE json_extract(payload, '$.user.id') = 42\")\nassert p.startswith('SEARCH') and 'INDEX' in p, p"))],
    hidden=[
        ("revenue matches a hand computation", test(
            "want = {}\nimport json\nfor (pl,) in rows('SELECT payload FROM events'):\n    d = json.loads(pl)\n    if d['type'] != 'purchase': continue\n"
            "    c = d['user'].get('country') or 'unknown'\n    o, r = want.get(c, (0, 0))\n    want[c] = (o + 1, r + sum(i['qty'] * i['price_cents'] for i in d['items']))\n"
            "got = {c: (o, r) for c, o, r in rows('SELECT country, orders, revenue_cents FROM purchases_by_country')}\nassert got == want, (got, want)")),
        ("views and clicks are not counted", test("assert sum(x[0] for x in rows('SELECT orders FROM purchases_by_country')) == scalar(\"SELECT COUNT(*) FROM events WHERE json_extract(payload, '$.type') = 'purchase'\")")),
        ("the index answers with the right rows", test("a = sorted(rows(\"SELECT id FROM events WHERE json_extract(payload, '$.user.id') = 42\"))\nb = sorted(rows(\"SELECT id FROM events NOT INDEXED WHERE json_extract(payload, '$.user.id') = 42\"))\nassert a == b and len(a) > 3")),
        ("a different user is also served by the index", test("p = plan(\"SELECT id FROM events WHERE json_extract(payload, '$.user.id') = 250\")\nassert p.startswith('SEARCH') and 'INDEX' in p, p")),
        ("events were not modified", test("assert scalar('SELECT COUNT(*) FROM events') == 3000")),
    ],
    hints=[
        "json_extract(payload, '$.type') reads one value. For the items array use the table-valued function json_each: FROM events e, json_each(e.payload, '$.items') AS i, then json_extract(i.value, '$.qty').",
        "Do not join the items rows to the events and then COUNT(*): an order with two items would count twice. Aggregate revenue from the items, count orders with COUNT(DISTINCT e.id) (or compute revenue in a subquery per event first).",
        "Missing country: json_extract returns NULL for a JSON null or a missing key. COALESCE(json_extract(payload, '$.user.country'), 'unknown'). Purchases without items (none here) would vanish from an inner json_each join: use a LEFT JOIN or a per-event subquery to be safe.",
        "The lookup scans because the expression is not indexed. SQLite supports indexes on expressions: CREATE INDEX idx_events_user ON events (json_extract(payload, '$.user.id'));  the query must use exactly the same expression.",
        "Verify: EXPLAIN QUERY PLAN SELECT id FROM events WHERE json_extract(payload, '$.user.id') = 42; should say SEARCH events USING INDEX idx_events_user.",
    ],
    solution=(
        "CREATE VIEW purchases_by_country AS\nSELECT COALESCE(json_extract(e.payload, '$.user.country'), 'unknown') AS country,\n       COUNT(*) AS orders,\n"
        "       SUM((SELECT COALESCE(SUM(json_extract(i.value, '$.qty') * json_extract(i.value, '$.price_cents')), 0) FROM json_each(e.payload, '$.items') AS i)) AS revenue_cents\n"
        "FROM events e\nWHERE json_extract(e.payload, '$.type') = 'purchase'\nGROUP BY 1;\n\n"
        "CREATE INDEX idx_events_user ON events (json_extract(payload, '$.user.id'));\n"
    ),
    shortcuts=[
        ("join to the items and count rows (double counts orders)", "CREATE VIEW purchases_by_country AS SELECT COALESCE(json_extract(e.payload,'$.user.country'),'unknown') AS country, COUNT(*) AS orders, SUM(json_extract(i.value,'$.qty')*json_extract(i.value,'$.price_cents')) AS revenue_cents FROM events e, json_each(e.payload,'$.items') i WHERE json_extract(e.payload,'$.type')='purchase' GROUP BY 1;\nCREATE INDEX idx_events_user ON events (json_extract(payload, '$.user.id'));\n"),
        ("drop events without a country", "CREATE VIEW purchases_by_country AS SELECT json_extract(e.payload,'$.user.country') AS country, COUNT(*) AS orders, SUM((SELECT SUM(json_extract(i.value,'$.qty')*json_extract(i.value,'$.price_cents')) FROM json_each(e.payload,'$.items') i)) AS revenue_cents FROM events e WHERE json_extract(e.payload,'$.type')='purchase' AND json_extract(e.payload,'$.user.country') IS NOT NULL GROUP BY 1;\nCREATE INDEX idx_events_user ON events (json_extract(payload, '$.user.id'));\n"),
        ("view only, no index", "CREATE VIEW purchases_by_country AS SELECT COALESCE(json_extract(e.payload,'$.user.country'),'unknown') AS country, COUNT(*) AS orders, SUM((SELECT SUM(json_extract(i.value,'$.qty')*json_extract(i.value,'$.price_cents')) FROM json_each(e.payload,'$.items') i)) AS revenue_cents FROM events e WHERE json_extract(e.payload,'$.type')='purchase' GROUP BY 1;\n"),
        ("index with a different expression", "CREATE INDEX idx_events_user ON events (payload);\n"),
    ],
    tags=["json", "json_each", "expression-index", "report"],
    learn=["Read nested JSON with json_extract and expand arrays with json_each",
           "Avoid double counting when joining a parent to its array items",
           "Index an expression and keep the query's expression identical"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 3. upsert: the newest price wins, duplicates inside the batch collapse
# ---------------------------------------------------------------------------------------------------------------------
_F3 = """
CREATE TABLE prices (sku TEXT PRIMARY KEY, price_cents INTEGER NOT NULL, updated_at TEXT NOT NULL);
INSERT INTO prices VALUES ('A1', 1000, '2026-10-01 00:00:00'), ('A2', 2000, '2026-10-01 00:00:00'), ('A3', 3000, '2026-10-20 00:00:00');
CREATE TABLE staging_prices (id INTEGER PRIMARY KEY, sku TEXT NOT NULL, price_cents INTEGER NOT NULL, updated_at TEXT NOT NULL);
INSERT INTO staging_prices (sku, price_cents, updated_at) VALUES
  ('A1', 1100, '2026-10-10 00:00:00'),
  ('A1', 1150, '2026-10-12 00:00:00'),
  ('A2', 1900, '2026-09-15 00:00:00'),
  ('A3', 3100, '2026-10-21 00:00:00'),
  ('A4', 4000, '2026-10-22 00:00:00'),
  ('A4', 4200, '2026-10-23 00:00:00'),
  ('A5', 500,  '2026-10-02 00:00:00');
"""
add(
    slug="sq-upsert-newest-price-wins",
    title="The nightly price import overwrites newer prices with stale ones and breaks on repeated SKUs",
    difficulty="medium", minutes=20, xp=160,
    summary="Merge staging_prices into prices with one UPSERT: new SKUs inserted, the newest row per SKU used, and an older import never replaces a newer price.",
    symptom=(
        "INSERT OR REPLACE from staging replaced A2 (current price from October 1) with a September price, and the batch contains the same SKU twice (A1 and A4), so which row "
        "won depended on insertion order."
    ),
    instructions=(
        "Write one INSERT ... ON CONFLICT statement (an upsert) that loads staging_prices into prices. After it:\n"
        "  - A1 = 1150 (the newer of two staging rows beats the table), A2 stays 2000 (the staging row is older), A3 = 3100 (newer), A4 = 4200 (new SKU: its newest row), A5 = 500 (new);\n"
        "  - updated_at holds the winning row's timestamp; prices has exactly 5 rows;\n"
        "  - staging_prices is left as it was."
    ),
    files=[
        {"path": "schema.sql", "content": _F3.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- INSERT INTO prices (...) SELECT ... FROM staging_prices ... ON CONFLICT (sku) DO UPDATE SET ... WHERE ...;\n", "readonly": False},
    ],
    visible=[("the newest staging price wins for A1", test("assert rows(\"SELECT price_cents FROM prices WHERE sku = 'A1'\") == [(1150,)]")),
             ("an older staging price never replaces a newer one", test("assert rows(\"SELECT price_cents FROM prices WHERE sku = 'A2'\") == [(2000,)]"))],
    hidden=[
        ("all five SKUs hold the expected price and timestamp", test(
            "assert rows('SELECT sku, price_cents, updated_at FROM prices ORDER BY sku') == [('A1',1150,'2026-10-12 00:00:00'),('A2',2000,'2026-10-01 00:00:00'),('A3',3100,'2026-10-21 00:00:00'),('A4',4200,'2026-10-23 00:00:00'),('A5',500,'2026-10-02 00:00:00')]")),
        ("exactly five rows", test("assert scalar('SELECT COUNT(*) FROM prices') == 5")),
        ("staging is untouched", test("assert scalar('SELECT COUNT(*) FROM staging_prices') == 7")),
        ("the table still has its primary key", test("assert [r[1] for r in rows('PRAGMA table_info(prices)') if r[5]] == ['sku']")),
        ("the load is repeatable", test("db.execute(\"INSERT INTO prices (sku, price_cents, updated_at) SELECT sku, price_cents, updated_at FROM staging_prices WHERE 1 ORDER BY updated_at ON CONFLICT (sku) DO UPDATE SET price_cents = excluded.price_cents, updated_at = excluded.updated_at WHERE excluded.updated_at > prices.updated_at\")\nassert rows('SELECT sku, price_cents FROM prices ORDER BY sku') == [('A1',1150),('A2',2000),('A3',3100),('A4',4200),('A5',500)]")),
    ],
    hints=[
        "INSERT OR REPLACE deletes the old row and inserts the staging row whatever its date, so it cannot know which is newer. An upsert can decide per row: INSERT ... ON CONFLICT (sku) DO UPDATE SET ... WHERE <condition>.",
        "In the DO UPDATE clause the proposed row is called excluded: SET price_cents = excluded.price_cents, updated_at = excluded.updated_at WHERE excluded.updated_at > prices.updated_at.",
        "That handles the table-vs-staging comparison, but the batch itself has two rows for A1 and A4. Feed the upsert only the latest row per SKU: SELECT sku, price_cents, updated_at FROM staging_prices s WHERE updated_at = (SELECT MAX(updated_at) FROM staging_prices WHERE sku = s.sku).",
        "Or order the source so the oldest comes first (ORDER BY updated_at): each conflicting row then updates only if it is newer than what is stored, so the last newest wins. SQLite needs WHERE true (or a join) to avoid a parsing ambiguity between ON and ON CONFLICT.",
        "Check: SELECT sku, price_cents, updated_at FROM prices ORDER BY sku; expect A1 1150, A2 2000, A3 3100, A4 4200, A5 500.",
    ],
    solution=(
        "INSERT INTO prices (sku, price_cents, updated_at)\nSELECT sku, price_cents, updated_at FROM staging_prices s\nWHERE updated_at = (SELECT MAX(updated_at) FROM staging_prices WHERE sku = s.sku)\n"
        "ON CONFLICT (sku) DO UPDATE SET price_cents = excluded.price_cents, updated_at = excluded.updated_at\nWHERE excluded.updated_at > prices.updated_at;\n"
    ),
    shortcuts=[
        ("INSERT OR REPLACE", "INSERT OR REPLACE INTO prices (sku, price_cents, updated_at) SELECT sku, price_cents, updated_at FROM staging_prices ORDER BY id;\n"),
        ("upsert without the date guard", "INSERT INTO prices (sku, price_cents, updated_at) SELECT sku, price_cents, updated_at FROM staging_prices WHERE true ORDER BY updated_at ON CONFLICT (sku) DO UPDATE SET price_cents = excluded.price_cents, updated_at = excluded.updated_at;\n"),
        ("insert only new SKUs", "INSERT OR IGNORE INTO prices (sku, price_cents, updated_at) SELECT sku, price_cents, updated_at FROM staging_prices WHERE true ORDER BY updated_at;\n"),
        ("delete and reload", "DELETE FROM prices;\nINSERT INTO prices SELECT sku, MAX(price_cents), MAX(updated_at) FROM staging_prices GROUP BY sku;\n"),
    ],
    tags=["upsert", "on-conflict", "idempotent", "etl"],
    learn=["Write INSERT ... ON CONFLICT DO UPDATE with the excluded pseudo-table and a WHERE guard",
           "Collapse duplicates inside a batch before merging",
           "See why INSERT OR REPLACE is not a merge"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 4. STRICT table migration with a quarantine for rows that do not convert
# ---------------------------------------------------------------------------------------------------------------------
_F4 = """
CREATE TABLE readings (id INTEGER PRIMARY KEY, sensor TEXT, celsius, taken_at TEXT);
INSERT INTO readings (id, sensor, celsius, taken_at) VALUES
  (1, 's1', 21.5, '2026-10-01 10:00:00'), (2, 's1', '22.0', '2026-10-01 11:00:00'), (3, 's2', 19, '2026-10-01 10:00:00'),
  (4, 's2', 'n/a', '2026-10-01 11:00:00'), (5, 's3', '', '2026-10-01 10:00:00'), (6, 's3', 'twenty', '2026-10-01 11:00:00'), (7, 's1', 23.25, '2026-10-01 12:00:00');
"""
add(
    slug="sq-strict-table-migration-quarantine",
    title="'celsius' holds 21.5, '22.0', 'n/a' and '': move to a STRICT table without losing the bad rows",
    difficulty="medium", minutes=25, xp=180,
    summary="Recreate the table as STRICT with proper types, convert what converts, and quarantine what does not instead of dropping it.",
    symptom=(
        "SQLite accepted text in the numeric column, so AVG(celsius) silently treats 'n/a' as 0 and the dashboard shows a cold sensor. "
        "The team wants a STRICT table that refuses wrong types, but nothing may be lost."
    ),
    instructions=(
        "After your script:\n"
        "  - readings is a STRICT table: id INTEGER PRIMARY KEY, sensor TEXT NOT NULL, celsius REAL NOT NULL, taken_at TEXT NOT NULL; inserting text into celsius fails;\n"
        "  - the 4 rows that convert (ids 1, 2, 3, 7) are in readings with celsius as a REAL number (22.0, 19.0 ...);\n"
        "  - the rows that cannot be converted (ids 4, 5, 6) are kept in a table readings_rejected(id, sensor, celsius, taken_at, reason) with a non-empty reason;\n"
        "  - nothing else changed: 7 rows in total across both tables."
    ),
    files=[
        {"path": "schema.sql", "content": _F4.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- Create the STRICT table, copy convertible rows, quarantine the rest, then swap the names.\n", "readonly": False},
    ],
    visible=[("readings is STRICT", test("assert 'STRICT' in scalar(\"SELECT sql FROM sqlite_master WHERE name = 'readings'\").upper()")),
             ("celsius refuses text", test("try:\n    db.execute(\"INSERT INTO readings (sensor, celsius, taken_at) VALUES ('s9', 'warm', '2026-10-02')\")\n    raise AssertionError('text was accepted')\nexcept sqlite3.IntegrityError:\n    pass"))],
    hidden=[
        ("the convertible rows are numbers", test("assert rows('SELECT id, celsius, typeof(celsius) FROM readings ORDER BY id') == [(1,21.5,'real'),(2,22.0,'real'),(3,19.0,'real'),(7,23.25,'real')]")),
        ("the bad rows are quarantined with a reason", test("r = rows('SELECT id, celsius, reason FROM readings_rejected ORDER BY id')\nassert [x[0] for x in r] == [4, 5, 6] and all(x[2] for x in r), r")),
        ("nothing was lost", test("assert scalar('SELECT COUNT(*) FROM readings') + scalar('SELECT COUNT(*) FROM readings_rejected') == 7")),
        ("the average is no longer poisoned", test("assert abs(scalar('SELECT AVG(celsius) FROM readings') - 21.4375) < 1e-9")),
        ("the old untyped table is gone", test("assert not [t for t in tables() if t not in ('readings', 'readings_rejected')]")),
        ("NOT NULL is enforced", test("try:\n    db.execute(\"INSERT INTO readings (sensor, celsius, taken_at) VALUES (NULL, 1.0, 'x')\")\n    raise AssertionError('NULL sensor accepted')\nexcept sqlite3.IntegrityError:\n    pass")),
    ],
    hints=[
        "SELECT id, celsius, typeof(celsius) FROM readings; shows real, integer and text values side by side: SQLite columns without a declared type have no affinity and keep whatever you insert.",
        "A STRICT table enforces its declared types: CREATE TABLE readings_new (id INTEGER PRIMARY KEY, sensor TEXT NOT NULL, celsius REAL NOT NULL, taken_at TEXT NOT NULL) STRICT;",
        "Convert with CAST only when the text really is a number. A safe test is typeof(celsius) IN ('real','integer') OR (typeof(celsius)='text' AND celsius <> '' AND CAST(celsius AS REAL) || '' <> '0.0' ...) or compare CAST(celsius AS REAL) with the text. Simpler: use celsius GLOB '*[0-9]*' AND celsius NOT GLOB '*[^0-9.-]*'.",
        "Copy the convertible rows with CAST(celsius AS REAL), and put the others into readings_rejected(id, sensor, celsius, taken_at, reason) with a reason such as 'not numeric'. Use the exact opposite condition so every row lands in exactly one table.",
        "Finish: DROP TABLE readings; ALTER TABLE readings_new RENAME TO readings; Verify typeof(celsius) is real for all rows and 3 rows are in readings_rejected.",
    ],
    solution=(
        "CREATE TABLE readings_new (id INTEGER PRIMARY KEY, sensor TEXT NOT NULL, celsius REAL NOT NULL, taken_at TEXT NOT NULL) STRICT;\n"
        "CREATE TABLE readings_rejected (id INTEGER PRIMARY KEY, sensor TEXT, celsius, taken_at TEXT, reason TEXT NOT NULL);\n"
        "INSERT INTO readings_new SELECT id, sensor, CAST(celsius AS REAL), taken_at FROM readings\n WHERE typeof(celsius) IN ('real', 'integer') OR (typeof(celsius) = 'text' AND celsius <> '' AND celsius NOT GLOB '*[^0-9.-]*' AND celsius GLOB '*[0-9]*');\n"
        "INSERT INTO readings_rejected SELECT id, sensor, celsius, taken_at, 'not a number: ' || quote(celsius) FROM readings\n WHERE id NOT IN (SELECT id FROM readings_new);\n"
        "DROP TABLE readings;\nALTER TABLE readings_new RENAME TO readings;\n"
    ),
    shortcuts=[
        ("STRICT table, delete what fails", "CREATE TABLE readings_new (id INTEGER PRIMARY KEY, sensor TEXT NOT NULL, celsius REAL NOT NULL, taken_at TEXT NOT NULL) STRICT;\nINSERT INTO readings_new SELECT id, sensor, celsius, taken_at FROM readings WHERE typeof(celsius) IN ('real','integer');\nDROP TABLE readings;\nALTER TABLE readings_new RENAME TO readings;\n"),
        ("cast everything (n/a becomes 0.0)", "CREATE TABLE readings_new (id INTEGER PRIMARY KEY, sensor TEXT NOT NULL, celsius REAL NOT NULL, taken_at TEXT NOT NULL) STRICT;\nINSERT INTO readings_new SELECT id, sensor, CAST(celsius AS REAL), taken_at FROM readings;\nCREATE TABLE readings_rejected (id INTEGER, sensor TEXT, celsius, taken_at TEXT, reason TEXT);\nDROP TABLE readings;\nALTER TABLE readings_new RENAME TO readings;\n"),
        ("typed but not STRICT", "CREATE TABLE readings_new (id INTEGER PRIMARY KEY, sensor TEXT NOT NULL, celsius REAL NOT NULL, taken_at TEXT NOT NULL);\nINSERT INTO readings_new SELECT id, sensor, CAST(celsius AS REAL), taken_at FROM readings WHERE typeof(celsius) IN ('real','integer');\nDROP TABLE readings;\nALTER TABLE readings_new RENAME TO readings;\n"),
        ("quarantine without a reason", "CREATE TABLE readings_new (id INTEGER PRIMARY KEY, sensor TEXT NOT NULL, celsius REAL NOT NULL, taken_at TEXT NOT NULL) STRICT;\nINSERT INTO readings_new SELECT id, sensor, CAST(celsius AS REAL), taken_at FROM readings WHERE id IN (1,2,3,7);\nCREATE TABLE readings_rejected (id INTEGER, sensor TEXT, celsius, taken_at TEXT, reason TEXT);\nINSERT INTO readings_rejected SELECT id, sensor, celsius, taken_at, '' FROM readings WHERE id IN (4,5,6);\nDROP TABLE readings;\nALTER TABLE readings_new RENAME TO readings;\n"),
    ],
    tags=["strict", "types", "migration", "data-quality"],
    learn=["Know SQLite's type affinity and what STRICT tables enforce",
           "Convert what converts and quarantine the rest with a reason",
           "Swap a rebuilt table in with DROP and RENAME"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 5. generated columns + index
# ---------------------------------------------------------------------------------------------------------------------
_F5 = f"""
CREATE TABLE customers (id INTEGER PRIMARY KEY, email TEXT NOT NULL, signup_date TEXT NOT NULL);
INSERT INTO customers (id, email, signup_date) {seq(3000)}
  SELECT n, 'user' || n || '@' || CASE n % 4 WHEN 0 THEN 'Example.com' WHEN 1 THEN 'example.org' WHEN 2 THEN 'MAIL.test' ELSE 'corp.example.com' END,
         '2026-' || substr('0' || (1 + n % 12), -2) || '-' || substr('0' || (1 + n % 28), -2) FROM seq;
"""
add(
    slug="sq-generated-column-domain-index",
    title="Counting signups per mail domain scans every row and the case of the domain splits the groups",
    difficulty="easy", minutes=20, xp=130,
    summary="Add a generated column holding the normalised domain and the signup month, and index it so the report and the lookup stop scanning.",
    symptom=(
        "The marketing report groups by substr(email, instr(email, '@') + 1) and 'Example.com' and 'example.org' are different from 'example.com'. "
        "WHERE lower(substr(...)) = 'example.com' is a full scan on 3,000 (in production 30 million) rows."
    ),
    instructions=(
        "Without changing the existing columns' data, add two generated (virtual) columns to customers:\n"
        "  - domain: the lower-cased part of email after the @;\n"
        "  - signup_month: the first 7 characters of signup_date (YYYY-MM).\n"
        "Index domain so `SELECT id FROM customers WHERE domain = 'example.com'` is a SEARCH using the index. The customers table keeps its 3,000 rows."
    ),
    files=[
        {"path": "schema.sql", "content": _F5.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- ALTER TABLE customers ADD COLUMN domain TEXT GENERATED ALWAYS AS (...) VIRTUAL;\n", "readonly": False},
    ],
    visible=[("domain is lower-case and correct", test("assert rows('SELECT email, domain FROM customers WHERE id IN (1, 4, 3) ORDER BY id') == [('user1@example.org','example.org'),('user3@corp.example.com','corp.example.com'),('user4@Example.com','example.com')]")),
             ("the lookup uses an index", test("p = plan(\"SELECT id FROM customers WHERE domain = 'example.com'\")\nassert 'USING' in p and 'INDEX' in p, p"))],
    hidden=[
        ("both columns are generated", test("hidden = {r[1]: r[6] for r in rows('PRAGMA table_xinfo(customers)')}\nassert hidden['domain'] in (2, 3) and hidden['signup_month'] in (2, 3), hidden")),
        ("signup_month is YYYY-MM", test("assert rows('SELECT signup_date, signup_month FROM customers WHERE id = 5') == [(rows('SELECT signup_date FROM customers WHERE id = 5')[0][0], rows('SELECT substr(signup_date, 1, 7) FROM customers WHERE id = 5')[0][0])]")),
        ("grouping by domain gives four groups", test("assert sorted(x[0] for x in rows('SELECT domain FROM customers GROUP BY domain')) == ['corp.example.com', 'example.com', 'example.org', 'mail.test']")),
        ("the index lookup returns the same rows as a scan", test("a = sorted(rows(\"SELECT id FROM customers WHERE domain = 'example.com'\"))\nb = sorted(rows(\"SELECT id FROM customers NOT INDEXED WHERE lower(substr(email, instr(email, '@') + 1)) = 'example.com'\"))\nassert a == b and len(a) == 750")),
        ("no data was lost", test("assert scalar('SELECT COUNT(*) FROM customers') == 3000")),
    ],
    hints=[
        "A generated column is computed from other columns, so it cannot drift: ALTER TABLE customers ADD COLUMN domain TEXT GENERATED ALWAYS AS (...) VIRTUAL;",
        "The expression: lower(substr(email, instr(email, '@') + 1)). instr finds the @, substr takes everything after it, lower fixes 'Example.com'.",
        "ALTER TABLE can add VIRTUAL generated columns (not STORED ones). The second: signup_month TEXT GENERATED ALWAYS AS (substr(signup_date, 1, 7)) VIRTUAL.",
        "A virtual column can be indexed, which stores the computed values in the index: CREATE INDEX idx_customers_domain ON customers (domain);",
        "Check EXPLAIN QUERY PLAN SELECT id FROM customers WHERE domain = 'example.com'; it should say SEARCH ... USING INDEX idx_customers_domain.",
    ],
    solution=(
        "ALTER TABLE customers ADD COLUMN domain TEXT GENERATED ALWAYS AS (lower(substr(email, instr(email, '@') + 1))) VIRTUAL;\n"
        "ALTER TABLE customers ADD COLUMN signup_month TEXT GENERATED ALWAYS AS (substr(signup_date, 1, 7)) VIRTUAL;\nCREATE INDEX idx_customers_domain ON customers (domain);\n"
    ),
    shortcuts=[
        ("ordinary column filled once (drifts)", "ALTER TABLE customers ADD COLUMN domain TEXT;\nALTER TABLE customers ADD COLUMN signup_month TEXT;\nUPDATE customers SET domain = lower(substr(email, instr(email, '@') + 1)), signup_month = substr(signup_date, 1, 7);\nCREATE INDEX idx_customers_domain ON customers (domain);\n"),
        ("generated but not indexed", "ALTER TABLE customers ADD COLUMN domain TEXT GENERATED ALWAYS AS (lower(substr(email, instr(email, '@') + 1))) VIRTUAL;\nALTER TABLE customers ADD COLUMN signup_month TEXT GENERATED ALWAYS AS (substr(signup_date, 1, 7)) VIRTUAL;\n"),
        ("domain without lower()", "ALTER TABLE customers ADD COLUMN domain TEXT GENERATED ALWAYS AS (substr(email, instr(email, '@') + 1)) VIRTUAL;\nALTER TABLE customers ADD COLUMN signup_month TEXT GENERATED ALWAYS AS (substr(signup_date, 1, 7)) VIRTUAL;\nCREATE INDEX idx_customers_domain ON customers (domain);\n"),
    ],
    tags=["generated-columns", "index", "normalisation"],
    learn=["Add a virtual generated column with ALTER TABLE",
           "Index a generated column so computed lookups stop scanning",
           "Normalise values (lower-casing) at the schema level"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 6. recursive CTE over a task graph: earliest finish day
# ---------------------------------------------------------------------------------------------------------------------
_F6 = """
CREATE TABLE tasks (id INTEGER PRIMARY KEY, name TEXT NOT NULL, days INTEGER NOT NULL);
CREATE TABLE depends_on (task_id INTEGER NOT NULL, needs_id INTEGER NOT NULL, PRIMARY KEY (task_id, needs_id));
INSERT INTO tasks VALUES (1,'design',3),(2,'schema',2),(3,'api',5),(4,'ui',4),(5,'integration',3),(6,'load test',2),(7,'release',1);
INSERT INTO depends_on VALUES (2,1),(3,1),(3,2),(4,1),(5,3),(5,4),(6,5),(7,6),(7,5);
"""
add(
    slug="sq-recursive-cte-critical-path",
    title="When can each task finish? A dependency graph needs a recursive query, not a loop in the app",
    difficulty="hard", minutes=30, xp=220,
    summary="Compute every task's earliest finish day over a dependency graph with a recursive CTE (longest path), and the project length.",
    symptom=(
        "The release planner computes finish dates in application code with N+1 queries and gets 'integration' wrong when two predecessors finish on different days. "
        "The graph is stored as tasks (with a duration in days) and depends_on (task needs another task finished first)."
    ),
    instructions=(
        "Create a view earliest_finish(task_id, finish_day): a task starts the day after its slowest prerequisite finishes (day 0 if it has none) and finishes `days` later; "
        "every task appears once. Create a second view project_length(days) with one row: the day the last task finishes.\n\n"
        "Expected for this data: design 3, schema 5, api 10, ui 7, integration 13, load test 15, release 16 (project length 16)."
    ),
    files=[
        {"path": "schema.sql", "content": _F6.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE VIEW earliest_finish AS WITH RECURSIVE ...\n-- CREATE VIEW project_length AS SELECT ...\n", "readonly": False},
    ],
    visible=[("each task appears once with its earliest finish", test("assert rows('SELECT task_id, finish_day FROM earliest_finish ORDER BY task_id') == [(1,3),(2,5),(3,10),(4,7),(5,13),(6,15),(7,16)]")),
             ("the project length", test("assert rows('SELECT days FROM project_length') == [(16,)]"))],
    hidden=[
        ("a task with two paths takes the slowest one", test("assert rows('SELECT finish_day FROM earliest_finish WHERE task_id = 5') == [(13,)]")),
        ("the views follow the data", test("db.execute('UPDATE tasks SET days = 9 WHERE id = 4')\nassert rows('SELECT finish_day FROM earliest_finish WHERE task_id = 5')[0][0] == 15\nassert rows('SELECT days FROM project_length')[0][0] == 18")),
        ("a new independent task is handled", test("db.execute(\"INSERT INTO tasks VALUES (8, 'docs', 20)\")\nassert rows('SELECT finish_day FROM earliest_finish WHERE task_id = 8') == [(20,)]\nassert rows('SELECT days FROM project_length') == [(20,)]")),
        ("no duplicate rows per task", test("assert scalar('SELECT COUNT(*) FROM earliest_finish') == scalar('SELECT COUNT(DISTINCT task_id) FROM earliest_finish') == 7")),
        ("base tables untouched", test("assert scalar('SELECT COUNT(*) FROM depends_on') == 9 and scalar('SELECT COUNT(*) FROM tasks') == 7")),
    ],
    hints=[
        "A task's finish depends on the finish of its prerequisites, which depend on theirs: that is a recursion over depends_on. Start from tasks with no prerequisite.",
        "WITH RECURSIVE path(task_id, finish_day) AS (SELECT id, days FROM tasks WHERE id NOT IN (SELECT task_id FROM depends_on) UNION ALL SELECT d.task_id, p.finish_day + t.days FROM path p JOIN depends_on d ON d.needs_id = p.task_id JOIN tasks t ON t.id = d.task_id) ...",
        "That produces one row per PATH to a task (integration has several). The earliest finish of a task is the LONGEST path to it: GROUP BY task_id with MAX(finish_day).",
        "Tasks with no prerequisite appear as the start of the recursion with finish_day = days; every other task gets its rows from the recursive step.",
        "project_length: SELECT MAX(finish_day) AS days FROM earliest_finish; (a view over the first view). Check design 3, schema 5, api 10, ui 7, integration 13, load test 15, release 16.",
    ],
    solution=(
        "CREATE VIEW earliest_finish AS\nWITH RECURSIVE path(task_id, finish_day) AS (\n  SELECT id, days FROM tasks WHERE id NOT IN (SELECT task_id FROM depends_on)\n  UNION ALL\n"
        "  SELECT d.task_id, p.finish_day + t.days FROM path p JOIN depends_on d ON d.needs_id = p.task_id JOIN tasks t ON t.id = d.task_id\n)\n"
        "SELECT task_id, MAX(finish_day) AS finish_day FROM path GROUP BY task_id;\n\nCREATE VIEW project_length AS SELECT MAX(finish_day) AS days FROM earliest_finish;\n"
    ),
    shortcuts=[
        ("shortest path instead of longest", "CREATE VIEW earliest_finish AS WITH RECURSIVE path(task_id, finish_day) AS (SELECT id, days FROM tasks WHERE id NOT IN (SELECT task_id FROM depends_on) UNION ALL SELECT d.task_id, p.finish_day + t.days FROM path p JOIN depends_on d ON d.needs_id = p.task_id JOIN tasks t ON t.id = d.task_id) SELECT task_id, MIN(finish_day) AS finish_day FROM path GROUP BY task_id;\nCREATE VIEW project_length AS SELECT MAX(finish_day) AS days FROM earliest_finish;\n"),
        ("hard-coded answers", "CREATE VIEW earliest_finish AS SELECT 1 AS task_id, 3 AS finish_day UNION ALL SELECT 2,5 UNION ALL SELECT 3,10 UNION ALL SELECT 4,7 UNION ALL SELECT 5,13 UNION ALL SELECT 6,15 UNION ALL SELECT 7,16;\nCREATE VIEW project_length AS SELECT 16 AS days;\n"),
        ("duplicates per path", "CREATE VIEW earliest_finish AS WITH RECURSIVE path(task_id, finish_day) AS (SELECT id, days FROM tasks WHERE id NOT IN (SELECT task_id FROM depends_on) UNION ALL SELECT d.task_id, p.finish_day + t.days FROM path p JOIN depends_on d ON d.needs_id = p.task_id JOIN tasks t ON t.id = d.task_id) SELECT task_id, finish_day FROM path;\nCREATE VIEW project_length AS SELECT MAX(finish_day) AS days FROM earliest_finish;\n"),
    ],
    tags=["recursive-cte", "graph", "critical-path", "views"],
    learn=["Write a recursive CTE over a dependency graph",
           "Reduce many paths to the longest one with GROUP BY and MAX",
           "Build views that follow the data instead of hard-coding results"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 7. sessionization with window functions
# ---------------------------------------------------------------------------------------------------------------------
_F7 = """
CREATE TABLE page_events (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, ts TEXT NOT NULL, url TEXT NOT NULL);
INSERT INTO page_events (user_id, ts, url) VALUES
  (1, '2026-10-01 09:00:00', '/'), (1, '2026-10-01 09:10:00', '/pricing'), (1, '2026-10-01 09:35:00', '/signup'),
  (1, '2026-10-01 11:00:00', '/'), (1, '2026-10-01 11:05:00', '/docs'),
  (2, '2026-10-01 09:20:00', '/'), (2, '2026-10-02 08:00:00', '/'), (2, '2026-10-02 08:29:00', '/docs'), (2, '2026-10-02 09:30:00', '/pricing'),
  (3, '2026-10-01 12:00:00', '/');
"""
add(
    slug="sq-window-sessionization-30-minute-gap",
    title="How many sessions did each user have? A new session starts after 30 minutes of silence",
    difficulty="hard", minutes=30, xp=220,
    summary="Assign session numbers with LAG and a running SUM over a window, then summarise each session.",
    symptom=(
        "Analytics counts distinct days as sessions, so a user who visits at 09:00 and again at 11:00 is one session. The product definition is: a session ends after 30 minutes "
        "without an event, and the next event starts a new one."
    ),
    instructions=(
        "Create a view sessions(user_id, session_no, started_at, ended_at, events) with one row per session (session_no counts from 1 for each user, in time order). "
        "A gap of MORE than 30 minutes (strictly greater) between two consecutive events of the same user starts a new session; exactly 30 minutes does not.\n\n"
        "Expected: user 1 has 2 sessions (09:00-09:35 with 3 events and 11:00-11:05 with 2 events), user 2 has 3, user 3 has 1."
    ),
    files=[
        {"path": "schema.sql", "content": _F7.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE VIEW sessions AS ... LAG(ts) OVER (PARTITION BY user_id ORDER BY ts) ... SUM(new_session) OVER (...)\n", "readonly": False},
    ],
    visible=[("session counts per user", test("assert rows('SELECT user_id, COUNT(*) FROM sessions GROUP BY user_id ORDER BY user_id') == [(1, 2), (2, 3), (3, 1)]"))],
    hidden=[
        ("session boundaries and sizes", test(
            "assert rows('SELECT user_id, session_no, started_at, ended_at, events FROM sessions ORDER BY user_id, session_no') == [\n"
            "(1,1,'2026-10-01 09:00:00','2026-10-01 09:35:00',3),(1,2,'2026-10-01 11:00:00','2026-10-01 11:05:00',2),\n"
            "(2,1,'2026-10-01 09:20:00','2026-10-01 09:20:00',1),(2,2,'2026-10-02 08:00:00','2026-10-02 08:29:00',2),(2,3,'2026-10-02 09:30:00','2026-10-02 09:30:00',1),\n"
            "(3,1,'2026-10-01 12:00:00','2026-10-01 12:00:00',1)]")),
        ("exactly 30 minutes does not split a session", test("db.execute(\"INSERT INTO page_events (user_id, ts, url) VALUES (3, '2026-10-01 12:30:00', '/docs')\")\nassert rows('SELECT COUNT(*) FROM sessions WHERE user_id = 3')[0][0] == 1")),
        ("31 minutes does", test("db.execute(\"INSERT INTO page_events (user_id, ts, url) VALUES (3, '2026-10-01 12:31:00', '/docs')\")\nassert rows('SELECT COUNT(*) FROM sessions WHERE user_id = 3')[0][0] == 2")),
        ("every event belongs to exactly one session", test("assert scalar('SELECT SUM(events) FROM sessions') == scalar('SELECT COUNT(*) FROM page_events')")),
        ("the source table is untouched", test("assert scalar('SELECT COUNT(*) FROM page_events') == 10")),
    ],
    hints=[
        "Per user, order the events by time and look at the previous event: LAG(ts) OVER (PARTITION BY user_id ORDER BY ts). Compute the gap in whole seconds with strftime('%s', ts) - strftime('%s', previous): julianday() differences are floating point, and an event exactly 30 minutes later can come out as 30.0000001 minutes.",
        "Mark the first event of a session with 1: CASE WHEN prev IS NULL OR gap_seconds > 1800 THEN 1 ELSE 0 END AS starts_session. Strictly greater than 1800 seconds.",
        "A running sum of those marks numbers the sessions: SUM(starts_session) OVER (PARTITION BY user_id ORDER BY ts) AS session_no (use ROWS UNBOUNDED PRECEDING to be explicit).",
        "Then aggregate: SELECT user_id, session_no, MIN(ts) AS started_at, MAX(ts) AS ended_at, COUNT(*) AS events FROM numbered GROUP BY user_id, session_no.",
        "Use two CTEs (gap marking, then numbering) inside the view. Verify user 1 -> 2 sessions, user 2 -> 3, user 3 -> 1; and that an event exactly 30 minutes later stays in the session.",
    ],
    solution=(
        "CREATE VIEW sessions AS\nWITH marked AS (\n  SELECT user_id, ts,\n         CASE WHEN LAG(ts) OVER (PARTITION BY user_id ORDER BY ts) IS NULL\n"
        "                OR (strftime('%s', ts) - strftime('%s', LAG(ts) OVER (PARTITION BY user_id ORDER BY ts))) > 1800 THEN 1 ELSE 0 END AS starts_session\n  FROM page_events\n),\n"
        "numbered AS (\n  SELECT user_id, ts, SUM(starts_session) OVER (PARTITION BY user_id ORDER BY ts ROWS UNBOUNDED PRECEDING) AS session_no FROM marked\n)\n"
        "SELECT user_id, session_no, MIN(ts) AS started_at, MAX(ts) AS ended_at, COUNT(*) AS events FROM numbered GROUP BY user_id, session_no;\n"
    ),
    shortcuts=[
        ("one session per day", "CREATE VIEW sessions AS SELECT user_id, ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY date(ts)) AS session_no, MIN(ts) AS started_at, MAX(ts) AS ended_at, COUNT(*) AS events FROM page_events GROUP BY user_id, date(ts);\n"),
        ("gap of 30 minutes or more splits", "CREATE VIEW sessions AS WITH m AS (SELECT user_id, ts, CASE WHEN LAG(ts) OVER (PARTITION BY user_id ORDER BY ts) IS NULL OR (julianday(ts)-julianday(LAG(ts) OVER (PARTITION BY user_id ORDER BY ts)))*1440 >= 30 THEN 1 ELSE 0 END AS s FROM page_events), n AS (SELECT user_id, ts, SUM(s) OVER (PARTITION BY user_id ORDER BY ts) AS session_no FROM m) SELECT user_id, session_no, MIN(ts) AS started_at, MAX(ts) AS ended_at, COUNT(*) AS events FROM n GROUP BY user_id, session_no;\n"),
        ("gap measured across users (no partition)", "CREATE VIEW sessions AS WITH m AS (SELECT user_id, ts, CASE WHEN LAG(ts) OVER (ORDER BY ts) IS NULL OR (julianday(ts)-julianday(LAG(ts) OVER (ORDER BY ts)))*1440 > 30 THEN 1 ELSE 0 END AS s FROM page_events), n AS (SELECT user_id, ts, SUM(s) OVER (PARTITION BY user_id ORDER BY ts) AS session_no FROM m) SELECT user_id, session_no, MIN(ts) AS started_at, MAX(ts) AS ended_at, COUNT(*) AS events FROM n GROUP BY user_id, session_no;\n"),
    ],
    tags=["window-functions", "lag", "sessionization", "analytics"],
    learn=["Use LAG over a partition to compare an event with the previous one",
           "Turn boundary flags into group numbers with a running SUM",
           "Handle the strict-versus-inclusive threshold in the definition"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 8. WITHOUT ROWID + composite primary key, duplicates merged
# ---------------------------------------------------------------------------------------------------------------------
_F8 = f"""
CREATE TABLE daily_stats (id INTEGER PRIMARY KEY, site TEXT NOT NULL, day TEXT NOT NULL, hits INTEGER NOT NULL);
CREATE UNIQUE INDEX idx_daily_site_day ON daily_stats (site, day);
INSERT INTO daily_stats (site, day, hits) {seq(2000)}
  SELECT 'site' || (n % 40), '2026-' || substr('0' || (1 + (n / 40) % 12), -2) || '-' || substr('0' || (1 + (n / 480) % 28), -2), n % 977 FROM seq GROUP BY 2, 3;
"""
_F8FULL = (_F8.strip() + "\nCREATE TABLE late_import (site TEXT NOT NULL, day TEXT NOT NULL, hits INTEGER NOT NULL);\n"
           "INSERT INTO late_import SELECT site, day, hits FROM daily_stats WHERE id % 50 = 0;\nINSERT INTO late_import VALUES ('site_new', '2026-10-01', 7);\n")
_EXPECT_TOTAL = calc(_F8FULL, "SELECT (SELECT SUM(hits) FROM daily_stats) + (SELECT SUM(hits) FROM late_import)")
add(
    slug="sq-without-rowid-composite-primary-key",
    title="A table keyed by (site, day) stores every row twice: once in the table, once in the unique index",
    difficulty="medium", minutes=25, xp=170,
    summary="Rebuild daily_stats as a WITHOUT ROWID table whose primary key is (site, day), keep every day's hits, and drop the redundant index.",
    symptom=(
        "daily_stats has a surrogate id nobody uses and a UNIQUE index on (site, day) that duplicates the data. Lookups by (site, day) go through the index and then the table. "
        "A late import also added a few rows for days that already exist; the key must absorb those by summing hits."
    ),
    instructions=(
        "Rebuild daily_stats as a WITHOUT ROWID table: PRIMARY KEY (site, day), columns site, day, hits (the surrogate id goes away). Keep all data; the old table may contain several rows for "
        "the same (site, day) after the late import below, which must be merged by summing hits.\n\n"
        "The fixture already has the old table and its unique index. The late import is in the table late_import(site, day, hits). Merge it: after your script daily_stats holds one row per "
        "(site, day) with hits = old hits + late hits, `SELECT hits FROM daily_stats WHERE site = ? AND day = ?` uses the PRIMARY KEY (no separate index), and the table has no secondary index."
    ),
    files=[
        {"path": "schema.sql", "content": _F8FULL, "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE TABLE daily_stats_new (...) WITHOUT ROWID;\n-- copy the old rows, add late_import, swap the names\n", "readonly": False},
    ],
    visible=[("the table is WITHOUT ROWID with the composite key", test("s = scalar(\"SELECT sql FROM sqlite_master WHERE name = 'daily_stats'\").upper()\nassert 'WITHOUT ROWID' in s and 'PRIMARY KEY (SITE, DAY)' in s.replace('  ', ' '), s")),
             ("the lookup uses the primary key", test("p = plan(\"SELECT hits FROM daily_stats WHERE site = 'site1' AND day = '2026-01-01'\")\nassert 'PRIMARY KEY' in p, p"))],
    hidden=[
        ("the late import was added to the existing days", test(
            "late = rows('SELECT site, day, hits FROM late_import ORDER BY site, day')\nassert len(late) > 10, len(late)\n"
            "for s_, d_, h_ in late:\n    got = rows('SELECT hits FROM daily_stats WHERE site = ? AND day = ?', (s_, d_))\n    assert len(got) == 1, (s_, d_, got)\n"
            "    if s_ == 'site_new':\n        assert got == [(7,)]\n    else:\n        assert got[0][0] == 2 * h_, (s_, d_, got, h_)")),
        ("one row per (site, day)", test("assert scalar('SELECT COUNT(*) FROM daily_stats') == scalar('SELECT COUNT(*) FROM (SELECT DISTINCT site, day FROM daily_stats)')")),
        ("no secondary index remains", test("assert [r for r in rows('PRAGMA index_list(daily_stats)') if r[3] != 'pk'] == []")),
        ("no surrogate id column", test("assert [r[1] for r in rows('PRAGMA table_info(daily_stats)')] == ['site', 'day', 'hits']")),
        ("hits were summed, not overwritten", test(f"assert scalar('SELECT SUM(hits) FROM daily_stats') == {_EXPECT_TOTAL}")),
    ],
    hints=[
        "Two problems: the surrogate id is unused, and the UNIQUE index stores (site, day) a second time. A WITHOUT ROWID table stores rows in the primary-key B-tree itself, so the key and the data are one structure.",
        "CREATE TABLE daily_stats_new (site TEXT NOT NULL, day TEXT NOT NULL, hits INTEGER NOT NULL, PRIMARY KEY (site, day)) WITHOUT ROWID;",
        "Combine the old rows and the late import in one statement, summing duplicates: INSERT INTO daily_stats_new SELECT site, day, SUM(hits) FROM (SELECT site, day, hits FROM daily_stats UNION ALL SELECT site, day, hits FROM late_import) GROUP BY site, day;",
        "Use UNION ALL, not UNION: UNION would drop a late row whose hits equals an existing one. Then DROP TABLE daily_stats; ALTER TABLE daily_stats_new RENAME TO daily_stats; (the old unique index goes with the old table).",
        "Verify: EXPLAIN QUERY PLAN SELECT hits FROM daily_stats WHERE site='site1' AND day='2026-01-01'; should say SEARCH daily_stats USING PRIMARY KEY (site=? AND day=?), and PRAGMA index_list(daily_stats) shows only the pk.",
    ],
    solution=(
        "CREATE TABLE daily_stats_new (site TEXT NOT NULL, day TEXT NOT NULL, hits INTEGER NOT NULL, PRIMARY KEY (site, day)) WITHOUT ROWID;\n"
        "INSERT INTO daily_stats_new SELECT site, day, SUM(hits) FROM (SELECT site, day, hits FROM daily_stats UNION ALL SELECT site, day, hits FROM late_import) GROUP BY site, day;\n"
        "DROP TABLE daily_stats;\nALTER TABLE daily_stats_new RENAME TO daily_stats;\n"
    ),
    shortcuts=[
        ("keep the old table and index", "SELECT 1;\n"),
        ("UNION instead of UNION ALL", "CREATE TABLE daily_stats_new (site TEXT NOT NULL, day TEXT NOT NULL, hits INTEGER NOT NULL, PRIMARY KEY (site, day)) WITHOUT ROWID;\nINSERT INTO daily_stats_new SELECT site, day, SUM(hits) FROM (SELECT site, day, hits FROM daily_stats UNION SELECT site, day, hits FROM late_import) GROUP BY site, day;\nDROP TABLE daily_stats;\nALTER TABLE daily_stats_new RENAME TO daily_stats;\n"),
        ("ordinary rowid table with the key", "CREATE TABLE daily_stats_new (site TEXT NOT NULL, day TEXT NOT NULL, hits INTEGER NOT NULL, PRIMARY KEY (site, day));\nINSERT INTO daily_stats_new SELECT site, day, SUM(hits) FROM (SELECT site, day, hits FROM daily_stats UNION ALL SELECT site, day, hits FROM late_import) GROUP BY site, day;\nDROP TABLE daily_stats;\nALTER TABLE daily_stats_new RENAME TO daily_stats;\n"),
        ("ignore the late import", "CREATE TABLE daily_stats_new (site TEXT NOT NULL, day TEXT NOT NULL, hits INTEGER NOT NULL, PRIMARY KEY (site, day)) WITHOUT ROWID;\nINSERT INTO daily_stats_new SELECT site, day, hits FROM daily_stats;\nDROP TABLE daily_stats;\nALTER TABLE daily_stats_new RENAME TO daily_stats;\n"),
    ],
    tags=["without-rowid", "primary-key", "migration", "storage"],
    learn=["Know when a WITHOUT ROWID table with a composite key saves space and lookups",
           "Merge duplicate keys by aggregating with UNION ALL",
           "Rebuild a table safely with CREATE, INSERT SELECT, DROP and RENAME"],
)

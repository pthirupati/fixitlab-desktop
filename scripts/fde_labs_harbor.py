"""Engagement 3, Harbor Foods: moving warehouse stock data into a platform the business can trust."""
from fde_common import add

ENG = "Harbor Foods"

# ---------------------------------------------------------------------------------------------- 9. data contract
_FEED = '''
"""Units per case, agreed with Harbor's purchasing team (read-only)."""

CASE_SIZE = {"HF-1001": 12, "HF-1002": 6, "HF-2001": 24}
'''

_CONTRACT_STARTER = '''
"""Contract for the warehouse stock feed.

normalise(rows) -> (clean, quarantine)
    Each row is a dict of strings: sku, warehouse, qty, unit, updated_at, contact.
    A row is rejected with the first failing reason:
        sku                not HF- followed by four digits
        warehouse          not HAM, RTM or GDN
        qty                not a non-negative whole number
        unit               not "case" or "each"
        timestamp          not ISO 8601 with a UTC offset (or Z)
        unknown_case_size  unit is "case" and the sku has no entry in CASE_SIZE
    quarantine = [{"row": the original row, "reason": code}] in input order.
    clean = one dict per (sku, warehouse), the one with the latest instant, sorted by (sku, warehouse):
        {"sku", "warehouse", "units": int (cases converted), "updated_at": "YYYY-MM-DDTHH:MM:SSZ" in UTC,
         "contact": "***@domain", or "" when there is no address}
"""


def normalise(rows):
    clean = [{"sku": r["sku"], "warehouse": r["warehouse"], "units": int(r["qty"]), "updated_at": r["updated_at"],
              "contact": r["contact"]} for r in rows]
    return clean, []
'''

_CONTRACT_SOLUTION = '''
import re
from datetime import datetime, timezone


def _instant(text):
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when.astimezone(timezone.utc) if when.tzinfo else None


def _reason(r, when):
    if not re.fullmatch(r"HF-[0-9]{4}", r["sku"]):
        return "sku"
    if r["warehouse"] not in ("HAM", "RTM", "GDN"):
        return "warehouse"
    if not re.fullmatch(r"[0-9]+", r["qty"]):
        return "qty"
    if r["unit"] not in ("case", "each"):
        return "unit"
    if when is None:
        return "timestamp"
    if r["unit"] == "case" and r["sku"] not in CASE_SIZE:
        return "unknown_case_size"
    return None


def normalise(rows):
    latest, quarantine = {}, []
    for r in rows:
        when = _instant(r["updated_at"])
        reason = _reason(r, when)
        if reason:
            quarantine.append({"row": r, "reason": reason})
            continue
        key = (r["sku"], r["warehouse"])
        if key in latest and latest[key][0] >= when:
            continue
        units = int(r["qty"]) * (CASE_SIZE[r["sku"]] if r["unit"] == "case" else 1)
        contact = "***@" + r["contact"].split("@", 1)[1] if "@" in r["contact"] else ""
        latest[key] = (when, {"sku": r["sku"], "warehouse": r["warehouse"], "units": units,
                              "updated_at": when.strftime("%Y-%m-%dT%H:%M:%SZ"), "contact": contact})
    return [latest[k][1] for k in sorted(latest)], quarantine
'''

add(
    slug="fde-data-contract-harbor", engagement=ENG, stage="Data engineering", language="python",
    title="Harbor's stock totals are wrong before they reach the warehouse",
    difficulty="medium", minutes=40, xp=240,
    summary="Validate, convert, deduplicate and redact a messy feed, and quarantine what cannot be trusted with a reason.",
    ticket="Buyers reorder from a report nobody believes: cases are added to single units, older records overwrite newer "
           "ones across time zones, and supplier emails are copied into analytics. Put a contract at the door.",
    objectives=["Reject bad rows with a reason instead of dropping or guessing them",
                "Convert cases to units and compare timestamps as instants",
                "Keep the newest record per item and warehouse, with contacts redacted"],
    edit="solution.py",
    files={"reference.py": _FEED, "solution.py": _CONTRACT_STARTER},
    prelude="""
        def row(sku="HF-1001", warehouse="HAM", qty="2", unit="case", updated_at="2026-12-01T10:00:00+01:00", contact="jo@supplier.example"):
            return dict(sku=sku, warehouse=warehouse, qty=qty, unit=unit, updated_at=updated_at, contact=contact)
    """,
    visible=[("a good case row becomes units in UTC", """
        clean, bad = normalise([row()])
        assert bad == [] and clean == [{"sku": "HF-1001", "warehouse": "HAM", "units": 24,
                                        "updated_at": "2026-12-01T09:00:00Z", "contact": "***@supplier.example"}], clean
    """)],
    hidden=[
        ("each failure has its reason and the original row", """
            bad_rows = [row(sku="HF-10"), row(warehouse="BER"), row(qty="-3"), row(qty="1.5"), row(qty=""), row(unit="pallet"),
                        row(updated_at="2026-12-01T10:00:00"), row(updated_at="yesterday"), row(sku="HF-9999")]
            clean, bad = normalise(bad_rows)
            assert clean == [], clean
            assert [b["reason"] for b in bad] == ["sku", "warehouse", "qty", "qty", "qty", "unit", "timestamp", "timestamp",
                                                  "unknown_case_size"], [b["reason"] for b in bad]
            assert [b["row"] for b in bad] == bad_rows
        """),
        ("the newest instant wins across offsets", """
            newer = row(qty="5", unit="each", updated_at="2026-12-01T09:30:00Z")
            older = row(qty="9", unit="each", updated_at="2026-12-01T10:15:00+01:00")
            for order in ([newer, older], [older, newer]):
                clean, _ = normalise(order)
                assert len(clean) == 1 and clean[0]["units"] == 5, clean
        """),
        ("output is sorted and per warehouse", """
            clean, _ = normalise([row(sku="HF-2001", unit="each"), row(warehouse="RTM"), row(warehouse="GDN", contact="none")])
            assert [(c["sku"], c["warehouse"]) for c in clean] == [("HF-1001", "GDN"), ("HF-1001", "RTM"), ("HF-2001", "HAM")]
            assert clean[0]["contact"] == ""
        """),
        ("unknown case size only matters for cases", """
            clean, bad = normalise([row(sku="HF-9999", unit="each", qty="0")])
            assert bad == [] and clean[0]["units"] == 0, (clean, bad)
        """),
    ],
    hints=[
        (0, "solution.py trusts every row. Write a function that returns the first failing reason, in the order the docstring lists."),
        (10, "datetime.fromisoformat() accepts offsets and Z. A result with tzinfo None has no offset and must be rejected."),
        (25, "Convert to UTC with astimezone(timezone.utc) before comparing: the text '10:15+01:00' is earlier than '09:30Z'."),
        (40, "int() accepts '-3'. Check quantities with a digits-only pattern instead."),
        (60, "Keep a dict keyed by (sku, warehouse) holding (instant, record); replace only when the new instant is later, then emit sorted keys."),
    ],
    solution=_CONTRACT_SOLUTION,
    explanation="A contract at the boundary turns silent corruption into a visible quarantine the customer can act on.",
    learn=["Quarantine instead of guess", "Unit conversion with agreed reference data", "Time zones", "Data minimisation"],
    limits=["The feed is a list in memory; a production pipeline would read files or a stream and persist the quarantine."],
)

# ---------------------------------------------------------------------------------------------- 10. incremental load (SQL)
_INC_SCHEMA = """
CREATE TABLE stock (sku TEXT NOT NULL, warehouse TEXT NOT NULL, qty INTEGER NOT NULL, version INTEGER NOT NULL,
                    deleted INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (sku, warehouse));
CREATE TABLE changes (seq INTEGER PRIMARY KEY, sku TEXT NOT NULL, warehouse TEXT NOT NULL, qty INTEGER, version INTEGER NOT NULL, op TEXT NOT NULL);
CREATE TABLE load_state (name TEXT PRIMARY KEY, watermark INTEGER NOT NULL);
INSERT INTO stock (sku, warehouse, qty, version) VALUES ('HF-1001','HAM',50,3), ('HF-1002','HAM',10,7), ('HF-2001','RTM',80,2), ('HF-3001','GDN',5,1);
INSERT INTO load_state VALUES ('stock', 100);
INSERT INTO changes VALUES
  (99,  'HF-3001','GDN', 999, 9, 'upsert'),
  (101, 'HF-1001','HAM', 40, 4, 'upsert'),
  (102, 'HF-1001','HAM', 35, 5, 'upsert'),
  (103, 'HF-1002','HAM', 99, 6, 'upsert'),
  (104, 'HF-2001','RTM', NULL, 3, 'delete'),
  (105, 'HF-4001','HAM', 12, 1, 'upsert'),
  (106, 'HF-1001','HAM', 70, 4, 'upsert'),
  (107, 'HF-5001','GDN', NULL, 2, 'delete'),
  (108, 'HF-5001','GDN', 8, 1, 'upsert');
"""

_INC_STARTER = """
-- Apply the change feed to stock.
--   * Only changes with seq above the 'stock' watermark are new.
--   * For each (sku, warehouse) the highest version wins, whatever order the changes arrived in,
--     and nothing may replace a row that already has that version or a newer one.
--   * A delete keeps the row as a tombstone: deleted = 1 and qty = 0.
--   * New keys are inserted. Finally move the watermark to the highest seq in the feed.
INSERT OR REPLACE INTO stock (sku, warehouse, qty, version)
SELECT sku, warehouse, COALESCE(qty, 0), version FROM changes;
"""

_INC_SOLUTION = """
WITH latest AS (
  SELECT sku, warehouse, qty, version, op,
         ROW_NUMBER() OVER (PARTITION BY sku, warehouse ORDER BY version DESC, seq DESC) AS rn
  FROM changes
  WHERE seq > (SELECT watermark FROM load_state WHERE name = 'stock')
)
INSERT INTO stock (sku, warehouse, qty, version, deleted)
SELECT sku, warehouse,
       CASE WHEN op = 'delete' THEN 0 ELSE qty END,
       version,
       CASE WHEN op = 'delete' THEN 1 ELSE 0 END
FROM latest
WHERE rn = 1
ON CONFLICT (sku, warehouse) DO UPDATE
  SET qty = excluded.qty, version = excluded.version, deleted = excluded.deleted
  WHERE excluded.version > stock.version;

UPDATE load_state SET watermark = (SELECT MAX(seq) FROM changes) WHERE name = 'stock';
"""

add(
    slug="fde-incremental-load-harbor", engagement=ENG, stage="Data engineering", language="sql",
    title="Late and repeated changes are rewinding Harbor's stock",
    difficulty="hard", minutes=45, xp=300,
    summary="Apply a change feed with watermarks, versions and tombstones so late or redelivered records cannot undo newer ones.",
    ticket="After every network hiccup the loader replays messages and stock figures jump back to last week's values; deleted "
           "items reappear. Replace the load statement with one that survives replay and disorder.",
    objectives=["Read only changes past the watermark and keep the highest version per key",
                "Keep deletes as tombstones and never overwrite a newer row",
                "Advance the watermark after applying"],
    edit="solution.sql",
    files={"schema.sql": _INC_SCHEMA, "solution.sql": _INC_STARTER},
    visible=[("the newest version of a changed item wins", """
        assert rows("SELECT qty, version FROM stock WHERE sku = 'HF-1001'") == [(35, 5)]
    """)],
    hidden=[
        ("an older version never replaces a newer row", """
            assert rows("SELECT qty, version, deleted FROM stock WHERE sku = 'HF-1002'") == [(10, 7, 0)]
        """),
        ("changes already loaded are ignored", """
            assert rows("SELECT qty, version FROM stock WHERE sku = 'HF-3001'") == [(5, 1)]
        """),
        ("deletes are tombstones, including for items not seen before", """
            assert rows("SELECT qty, version, deleted FROM stock WHERE sku = 'HF-2001'") == [(0, 3, 1)]
            assert rows("SELECT qty, version, deleted FROM stock WHERE sku = 'HF-5001'") == [(0, 2, 1)]
        """),
        ("new items are inserted once", """
            assert rows("SELECT qty, version, deleted FROM stock WHERE sku = 'HF-4001'") == [(12, 1, 0)]
            assert scalar("SELECT COUNT(*) FROM stock") == 6
        """),
        ("the watermark moves to the end of the feed", """
            assert scalar("SELECT watermark FROM load_state WHERE name = 'stock'") == 108
        """),
    ],
    hints=[
        (0, "solution.sql replays the whole feed in arrival order. Filter changes by the watermark in load_state first."),
        (10, "Reduce the feed to one row per (sku, warehouse) with ROW_NUMBER() OVER (PARTITION BY sku, warehouse ORDER BY version DESC)."),
        (25, "Use INSERT ... ON CONFLICT (sku, warehouse) DO UPDATE with a WHERE excluded.version > stock.version guard."),
        (40, "A delete is not a DELETE statement: write qty 0 and deleted 1, so a later replay of an older upsert still loses."),
        (60, "CTE latest (seq above watermark, ranked), insert rn = 1 with the upsert guard, then UPDATE load_state to MAX(seq)."),
    ],
    solution=_INC_SOLUTION,
    explanation="Delivery is at least once and unordered. Versions, tombstones and a watermark make the load safe to repeat.",
    learn=["Watermarks", "Upsert with a version guard", "Soft deletes", "Idempotent loads"],
    limits=["SQLite stands in for the customer's warehouse; the same pattern is written with MERGE on most of them."],
)

# ---------------------------------------------------------------------------------------------- 11. reconciliation (SQL)
_REC_SCHEMA = """
CREATE TABLE source_stock (sku TEXT NOT NULL, warehouse TEXT NOT NULL, qty INTEGER NOT NULL, unit_cost REAL NOT NULL, PRIMARY KEY (sku, warehouse));
CREATE TABLE target_stock (sku TEXT NOT NULL, warehouse TEXT NOT NULL, qty INTEGER NOT NULL, unit_cost REAL NOT NULL, PRIMARY KEY (sku, warehouse));
CREATE TABLE movements (sku TEXT NOT NULL, warehouse TEXT NOT NULL, delta INTEGER NOT NULL);
INSERT INTO source_stock VALUES ('A','HAM',10,2.5), ('B','HAM',20,4.0), ('C','RTM',30,1.1), ('D','RTM',40,3.0), ('E','GDN',50,0.9);
INSERT INTO target_stock VALUES ('A','HAM',10,2.5), ('B','HAM',25,4.0), ('C','RTM',30,1.25), ('E','GDN',50,0.9000001), ('F','GDN',7,5.0);
INSERT INTO movements VALUES ('A','HAM',1), ('A','HAM',-1), ('A','HAM',3), ('E','GDN',5), ('E','GDN',-5);
"""

_REC_STARTER = """
-- Sign-off evidence for the migration.
--   recon_diff(sku, warehouse, issue, source_qty, target_qty), one row per problem:
--       missing_in_target   (target_qty NULL)
--       missing_in_source   (source_qty NULL)
--       qty_mismatch
--       cost_mismatch       quantities agree but unit_cost differs by more than 0.005
--   warehouse_totals(warehouse, source_qty, target_qty): total quantity per warehouse on both sides,
--       with every warehouse that appears on either side.
-- The draft below was used for the last status report.
CREATE VIEW warehouse_totals AS
SELECT s.warehouse, SUM(s.qty) AS source_qty, SUM(t.qty) AS target_qty
FROM source_stock s
JOIN target_stock t ON t.sku = s.sku AND t.warehouse = s.warehouse
LEFT JOIN movements m ON m.sku = s.sku AND m.warehouse = s.warehouse
GROUP BY s.warehouse;
"""

_REC_SOLUTION = """
CREATE VIEW recon_diff AS
SELECT s.sku, s.warehouse,
       CASE WHEN t.sku IS NULL THEN 'missing_in_target'
            WHEN t.qty <> s.qty THEN 'qty_mismatch'
            ELSE 'cost_mismatch' END AS issue,
       s.qty AS source_qty, t.qty AS target_qty
FROM source_stock s
LEFT JOIN target_stock t ON t.sku = s.sku AND t.warehouse = s.warehouse
WHERE t.sku IS NULL OR t.qty <> s.qty OR ABS(t.unit_cost - s.unit_cost) > 0.005
UNION ALL
SELECT t.sku, t.warehouse, 'missing_in_source', NULL, t.qty
FROM target_stock t
WHERE NOT EXISTS (SELECT 1 FROM source_stock s WHERE s.sku = t.sku AND s.warehouse = t.warehouse);

CREATE VIEW warehouse_totals AS
SELECT warehouse, SUM(source_qty) AS source_qty, SUM(target_qty) AS target_qty
FROM (SELECT warehouse, qty AS source_qty, 0 AS target_qty FROM source_stock
      UNION ALL
      SELECT warehouse, 0, qty FROM target_stock)
GROUP BY warehouse;
"""

add(
    slug="fde-reconciliation-harbor", engagement=ENG, stage="Data engineering", language="sql",
    title="The migration report says Harbor's numbers match. They do not",
    difficulty="hard", minutes=40, xp=280,
    summary="Replace a report that hides missing rows and multiplies totals with a reconciliation the customer can sign.",
    ticket="Harbor's finance lead counted one pallet by hand and it disagrees with the migration status report. Build the "
           "reconciliation: every row that differs, and totals that are right.",
    objectives=["List rows missing on either side and rows whose quantity or cost differ",
                "Produce warehouse totals that cannot be multiplied by a join",
                "Tolerate floating point noise but not real cost differences"],
    edit="solution.sql",
    files={"schema.sql": _REC_SCHEMA, "solution.sql": _REC_STARTER},
    visible=[("totals are not inflated by movement rows", """
        assert rows("SELECT source_qty, target_qty FROM warehouse_totals WHERE warehouse = 'HAM'") == [(30, 35)]
    """)],
    hidden=[
        ("totals include rows that exist on one side only", """
            got = sorted(rows("SELECT warehouse, source_qty, target_qty FROM warehouse_totals"))
            assert got == [("GDN", 50, 57), ("HAM", 30, 35), ("RTM", 70, 30)], got
        """),
        ("every difference is listed once with its kind", """
            got = sorted(rows("SELECT sku, issue FROM recon_diff"))
            assert got == [("B", "qty_mismatch"), ("C", "cost_mismatch"), ("D", "missing_in_target"), ("F", "missing_in_source")], got
        """),
        ("quantities are shown from the side that has them", """
            got = {r[0]: r[1:] for r in rows("SELECT sku, source_qty, target_qty FROM recon_diff")}
            assert got["B"] == (20, 25) and got["D"] == (40, None) and got["F"] == (None, 7), got
        """),
        ("the diff follows the data", """
            db.execute("UPDATE target_stock SET qty = 20 WHERE sku = 'B'")
            db.execute("INSERT INTO target_stock VALUES ('D','RTM',40,3.0)")
            assert sorted(r[0] for r in rows("SELECT sku FROM recon_diff")) == ["C", "F"]
        """),
    ],
    hints=[
        (0, "In solution.sql, the draft view inner joins the two sides, so missing rows vanish, and joins movements, which repeats rows before SUM."),
        (10, "Totals need no join at all: UNION ALL the two tables into (warehouse, source_qty, target_qty) and group."),
        (25, "For missing_in_target use a LEFT JOIN from source_stock; for missing_in_source use NOT EXISTS from target_stock."),
        (40, "Compare costs with ABS(t.unit_cost - s.unit_cost) > 0.005, not with <>."),
        (60, "DROP nothing: replace the draft with two views, recon_diff (two SELECTs joined by UNION ALL) and warehouse_totals."),
    ],
    solution=_REC_SOLUTION,
    explanation="Sign-off needs row-level differences and totals computed independently of them.",
    learn=["Join fan-out", "Anti-joins", "Reconciliation as acceptance evidence", "Floating point tolerance"],
    limits=["Money is held as floating point here to show the tolerance problem; store currency as integers or decimals in real systems."],
)

# ---------------------------------------------------------------------------------------------- 12. slow dashboard (SQL)
_SLOW_SCHEMA = """
CREATE TABLE orders (id INTEGER PRIMARY KEY, warehouse TEXT NOT NULL CHECK (warehouse = upper(warehouse)), status TEXT NOT NULL,
                     created_at TEXT NOT NULL, customer TEXT NOT NULL, total INTEGER NOT NULL);
WITH RECURSIVE seq(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM seq WHERE n < 6000)
INSERT INTO orders
SELECT n,
       CASE n % 3 WHEN 0 THEN 'HAM' WHEN 1 THEN 'RTM' ELSE 'GDN' END,
       CASE n % 7 WHEN 0 THEN 'open' ELSE 'closed' END,
       datetime('2026-11-28 00:00:00', '+' || (n * 97) || ' seconds'),
       'c' || (n % 50),
       (n * 13) % 900
FROM seq;
CREATE VIEW open_orders_today AS
SELECT id, customer, total, created_at FROM orders
WHERE date(created_at) = '2026-12-01' AND upper(warehouse) = 'HAM' AND status = 'open'
ORDER BY created_at;
"""

_SLOW_STARTER = """
-- The dispatch screen reads: SELECT * FROM open_orders_today
-- It takes too long on the customer's full table. Make it use an index:
--   * it must return the same rows, in the same order;
--   * you may drop and recreate the view and add indexes; do not copy data into other tables.
"""

_SLOW_SOLUTION = """
DROP VIEW open_orders_today;

CREATE INDEX orders_dispatch ON orders (warehouse, status, created_at);

CREATE VIEW open_orders_today AS
SELECT id, customer, total, created_at FROM orders
WHERE warehouse = 'HAM' AND status = 'open'
  AND created_at >= '2026-12-01' AND created_at < '2026-12-02'
ORDER BY created_at;
"""

add(
    slug="fde-slow-dashboard-harbor", engagement=ENG, stage="Performance", language="sql",
    title="Harbor's dispatch screen times out every morning",
    difficulty="medium", minutes=30, xp=220,
    summary="Make a dashboard query use an index by removing functions from its filtered columns, without changing its results.",
    ticket="Dispatchers wait half a minute for the list of today's open orders. Adding an index on created_at, tried last week, "
           "changed nothing. Find out why and fix it.",
    objectives=["Read the query plan and see why no index can be used",
                "Rewrite the filters so they can use an index and add one that also serves the ordering",
                "Keep the rows and their order identical"],
    edit="solution.sql",
    files={"schema.sql": _SLOW_SCHEMA, "solution.sql": _SLOW_STARTER},
    prelude="""
        WANT = ("SELECT id, customer, total, created_at FROM orders NOT INDEXED WHERE date(created_at) = '2026-12-01' "
                "AND upper(warehouse) = 'HAM' AND status = 'open' ORDER BY created_at")
        def plan():
            return " | ".join(str(r[-1]) for r in db.execute("EXPLAIN QUERY PLAN SELECT * FROM open_orders_today"))
    """,
    visible=[("the screen shows the same orders", """
        expected = rows(WANT)
        assert len(expected) > 10 and rows("SELECT * FROM open_orders_today") == expected
        assert "USING" in plan() and "INDEX" in plan(), plan()
    """)],
    hidden=[
        ("the table is searched, not scanned", """
            p = plan()
            assert "SEARCH orders USING" in p and "SCAN orders" not in p, p
        """),
        ("the filter narrows on all three columns", """
            p = plan()
            assert "warehouse=?" in p and "status=?" in p and "created_at>?" in p, p
        """),
        ("no separate sorting step", """
            assert "TEMP B-TREE" not in plan(), plan()
        """),
        ("new orders appear, at both edges of the day", """
            db.execute("INSERT INTO orders VALUES (9001, 'HAM', 'open', '2026-12-01 00:00:00', 'edge', 1)")
            db.execute("INSERT INTO orders VALUES (9002, 'HAM', 'open', '2026-12-01 23:59:59', 'edge', 1)")
            db.execute("INSERT INTO orders VALUES (9003, 'HAM', 'open', '2026-12-02 00:00:00', 'edge', 1)")
            got = [r[0] for r in rows("SELECT * FROM open_orders_today")]
            assert 9001 in got and 9002 in got and 9003 not in got
            assert got == [r[0] for r in rows(WANT)]
        """),
    ],
    hints=[
        (0, "Run EXPLAIN QUERY PLAN SELECT * FROM open_orders_today; from solution.sql. A SCAN of orders means every row is read."),
        (10, "date(created_at) and upper(warehouse) hide the columns from any index on them."),
        (25, "warehouse is already constrained to upper case. A day is the half-open range from '2026-12-01' up to but excluding '2026-12-02'."),
        (40, "Put the equality columns first and the range column last: (warehouse, status, created_at). The same index then delivers the ORDER BY."),
        (60, "DROP VIEW open_orders_today; CREATE INDEX on orders (warehouse, status, created_at); recreate the view with plain comparisons."),
    ],
    solution=_SLOW_SOLUTION,
    explanation="An index helps only when the query compares the indexed column itself; column order decides how much it helps.",
    learn=["Sargable predicates", "Composite index column order", "Reading a query plan"],
    limits=["Plans come from SQLite; other databases word them differently but the two rules taught here carry over."],
)

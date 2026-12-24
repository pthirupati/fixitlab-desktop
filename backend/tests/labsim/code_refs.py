"""Known-correct solutions for the "fix this function" SQL-flavoured and data labs. Never shipped to learners."""

CODE: dict[str, str] = {}


def _add(slug, src):
    CODE[slug] = src


_add("mysql-backup-failed", '''
def solution(conn, chunk_size):
    ids = [r[0] for r in conn.execute("SELECT id FROM rows ORDER BY id")]
    return [(ids[i], ids[min(i + chunk_size, len(ids)) - 1]) for i in range(0, len(ids), chunk_size)]
''')
_add("mysql-charset-mismatch", '''
def solution(conn):
    return sorted(n for n, c in conn.execute("SELECT table_name, charset FROM tbl") if c.lower() != "utf8mb4")
''')
_add("mysql-explain-full-scan", '''
def solution(conn, column):
    n = conn.execute("SELECT COUNT(*) FROM idx WHERE column_name = ? AND seq_in_index = 1", (column,)).fetchone()[0]
    return "ref" if n else "ALL"
''')
_add("mysql-fix-inner-vs-left-join", '''
def solution(conn):
    return conn.execute("SELECT c.name, COALESCE(SUM(o.amount), 0) FROM customers c LEFT JOIN orders o "
                        "ON o.customer_id = c.id GROUP BY c.id, c.name ORDER BY c.name").fetchall()
''')
_add("mysql-grant-revoked", '''
def solution(conn, user):
    rows = conn.execute("SELECT table_name, priv FROM required WHERE user = ? EXCEPT "
                        "SELECT table_name, priv FROM grants WHERE user = ?", (user, user))
    return sorted("%s ON %s" % (p, t) for t, p in rows)
''')
_add("mysql-index-missing", '''
def solution(conn):
    conn.execute("CREATE INDEX idx_orders_customer_created ON orders(customer_id, created_at)")
    return "idx_orders_customer_created"
''')
_add("mysql-join-customer-orders", '''
def solution(conn):
    return conn.execute("SELECT c.name, o.id, o.amount FROM customers c JOIN orders o ON o.customer_id = c.id "
                        "ORDER BY c.name, o.id").fetchall()
''')
_add("mysql-partition-prune", '''
def solution(conn, start_month, end_month):
    return sorted(r[0] for r in conn.execute("SELECT part_name FROM part WHERE month BETWEEN ? AND ?", (start_month, end_month)))
''')
_add("mysql-replication-lag", '''
def solution(conn):
    cfg = dict(conn.execute("SELECT key, value FROM cfg"))
    return max(1, min(cfg["write_concurrency"], cfg["cpu_count"]))
''')
_add("mysql-revenue-by-category", '''
def solution(conn):
    return conn.execute("SELECT category, SUM(price * quantity) AS revenue FROM order_items GROUP BY category "
                        "ORDER BY revenue DESC, category").fetchall()
''')
_add("mysql-transaction-deadlock", '''
def solution(conn, row_ids):
    return sorted(set(row_ids))
''')
_add("mysql-trigger-loop", '''
def solution(conn, event_ids):
    conn.execute("CREATE TRIGGER events_audit AFTER INSERT ON events BEGIN INSERT INTO audit (event_id) VALUES (NEW.id); END")
    for eid in event_ids:
        conn.execute("INSERT INTO events (id) VALUES (?)", (eid,))
    return conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
''')
_add("mysql-view-broken", '''
def solution(conn):
    conn.execute("DROP VIEW IF EXISTS customer_summary")
    conn.execute("CREATE VIEW customer_summary AS SELECT customer_id, COUNT(*) AS order_count FROM orders "
                 "WHERE deleted_at IS NULL GROUP BY customer_id ORDER BY customer_id")
    return conn.execute("SELECT * FROM customer_summary").fetchall()
''')
_add("mysql-dedup-row-number", '''
def solution(conn):
    conn.execute("CREATE INDEX IF NOT EXISTS idx_events_user_ts ON events(user_id, ts)")
    return conn.execute("WITH r AS (SELECT user_id, status, ts, ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY ts DESC, id DESC) rn "
                        "FROM events) SELECT user_id, status, ts FROM r WHERE rn = 1 ORDER BY user_id").fetchall()
''')
_add("mysql-running-total-window", '''
def solution(conn):
    return conn.execute("SELECT day, amount, SUM(amount) OVER (ORDER BY day) FROM daily_sales ORDER BY day").fetchall()
''')

_add("pg-connection-pool", '''
def solution(conn, budget):
    apps = list(conn.execute("SELECT app_name, peak_need FROM apps ORDER BY app_name"))
    share = budget // len(apps)
    return {n: max(1, min(share, p)) for n, p in apps}
''')
_add("pg-extension-missing", '''
def solution(conn):
    return conn.execute("SELECT id, COALESCE(external_ref, printf('rec-%08d', id)) FROM records ORDER BY id").fetchall()
''')
_add("pg-fix-having-aggregate-filter", '''
def solution(conn):
    return conn.execute("SELECT category, SUM(quantity) AS total_qty FROM sales GROUP BY category HAVING SUM(quantity) >= 10 "
                        "ORDER BY total_qty DESC, category").fetchall()
''')
_add("pg-fix-join-fanout-double-count", '''
def solution(conn):
    return conn.execute("SELECT customer_id, SUM(amount) FROM orders WHERE EXISTS (SELECT 1 FROM order_items i WHERE i.order_id = orders.id) "
                        "GROUP BY customer_id ORDER BY customer_id").fetchall()
''')
_add("pg-hba-reject", '''
import ipaddress


def ip_in_cidr(ip, cidr):
    return ipaddress.ip_address(ip) in ipaddress.ip_network(cidr)


def solution(conn, ip):
    for line_no, cidr, method in conn.execute("SELECT line_no, cidr, method FROM hba ORDER BY line_no"):
        if ip_in_cidr(ip, cidr):
            return method
    return "reject"
''')
_add("pg-jsonb-index", '''
import json

def solution(conn, key, value):
    return [i for i, m in conn.execute("SELECT id, metadata FROM docs ORDER BY id") if json.loads(m).get(key) == value]
''')
_add("pg-lock-wait", '''
def solution(conn):
    n = conn.execute("SELECT COUNT(*) FROM locks WHERE mode <> 'AccessShareLock'").fetchone()[0]
    return "defer" if n else "run"
''')
_add("pg-null-safe-customer-match", '''
def solution(conn):
    return conn.execute("SELECT id FROM shipments WHERE assigned_wh IS NOT shipped_wh ORDER BY id").fetchall()
''')
_add("pg-partition-key", '''
def solution(conn):
    return [(i, "logs_%s_%s" % tuple(c.split("-")[:2])) for i, c in conn.execute("SELECT id, created_at FROM logs ORDER BY id")]
''')
_add("pg-recursive-cte-category-rollup", '''
def solution(conn):
    conn.execute("INSERT INTO categories (id, parent_id, direct_count) SELECT id, NULL, direct_count FROM incoming WHERE true "
                 "ON CONFLICT(id) DO UPDATE SET direct_count = excluded.direct_count")
    return conn.execute("WITH RECURSIVE t(root, id) AS (SELECT id, id FROM categories UNION ALL SELECT t.root, c.id FROM t "
                        "JOIN categories c ON c.parent_id = t.id) SELECT t.root, SUM(c.direct_count) FROM t "
                        "JOIN categories c ON c.id = t.id GROUP BY t.root ORDER BY t.root").fetchall()
''')
_add("pg-replication-slot", '''
def solution(conn, threshold):
    return [r[0] for r in conn.execute("SELECT slot_name FROM slots WHERE active = 0 AND retained_bytes > ? ORDER BY slot_name", (threshold,))]
''')
_add("pg-sequence-gap", '''
def solution(conn):
    nxt = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM orders").fetchone()[0]
    conn.execute("UPDATE seq SET next_val = ? WHERE name = 'orders_id_seq'", (nxt,))
    return nxt
''')
_add("pg-statistics-stale", '''
def solution(conn):
    n = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    return "nested_loop" if n < 100 else "hash_join"
''')
_add("pg-vacuum-bloat", '''
def solution(conn):
    return sorted(n for n, live, dead in conn.execute("SELECT relname, live_tuples, dead_tuples FROM stats")
                  if live + dead and dead >= 1000 and dead / (live + dead) > 0.2)
''')
_add("pg-window-rank-top-earner-per-dept", '''
def solution(conn):
    return conn.execute("WITH r AS (SELECT dept, name, salary, RANK() OVER (PARTITION BY dept ORDER BY salary DESC) k FROM employees) "
                        "SELECT dept, name, salary FROM r WHERE k = 1 ORDER BY dept, name").fetchall()
''')

_add("sql-fix-between-range", '''
def solution(conn):
    def filter_price_range(c, low, high):
        return c.execute("SELECT name FROM products WHERE price BETWEEN ? AND ? ORDER BY price, name", (low, high)).fetchall()
    return filter_price_range
''')
_add("sqlite-attach-db", '''
def solution(conn, db_path):
    conn.execute("ATTACH DATABASE ? AS archive", (db_path,))
    return sorted({r[0] for r in conn.execute("SELECT id FROM orders UNION SELECT id FROM archive.orders")})
''')
_add("sqlite-busy-timeout", '''
def solution(conn, base_ms, cap_ms, attempts):
    return [min(cap_ms, base_ms * 2 ** i) for i in range(attempts)]
''')
_add("sqlite-corrupt-recover", '''
def solution(conn):
    return sorted(r[0] for r in conn.execute("SELECT table_name FROM integrity WHERE total_pages > 0 AND corrupt_pages < total_pages"))
''')
_add("sqlite-foreign-keys", '''
def solution(conn, child_id, parent_id):
    conn.commit()
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute("INSERT INTO child VALUES (?,?)", (child_id, parent_id))
        return "inserted"
    except Exception:
        return "rejected"
''')
_add("sqlite-index-unique", '''
def solution(conn):
    n = conn.execute("DELETE FROM users WHERE id NOT IN (SELECT MIN(id) FROM users GROUP BY email)").rowcount
    conn.execute("CREATE UNIQUE INDEX idx_users_email ON users(email)")
    return n
''')
_add("sqlite-migration", '''
def solution(conn):
    conn.execute("ALTER TABLE accounts ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
    return conn.execute("SELECT COUNT(*) FROM accounts WHERE status='active'").fetchone()[0]
''')
_add("sqlite-pragma-cache", '''
def solution(conn, target_mb, page_size):
    return -target_mb * 1024
''')
_add("sqlite-trigger-update", '''
def solution(conn, new_stamp):
    conn.execute("CREATE TRIGGER items_touch AFTER UPDATE ON items BEGIN "
                 "UPDATE items SET updated_at = '%s' WHERE id = NEW.id; END" % new_stamp)
    return "items_touch"
''')
_add("sqlite-vacuum", '''
def solution(conn):
    pages, free = conn.execute("SELECT page_count, freelist_count FROM dbstat").fetchone()
    return round(free / pages, 2) if pages else 0.0
''')
_add("sqlite-wal-mode", '''
def solution(conn):
    conn.execute("UPDATE settings SET value='wal' WHERE key='journal_mode'")
    return "wal"
''')
_add("sql-group-by-category-counts", '''
def solution(conn):
    return conn.execute("SELECT category, COUNT(*) AS n FROM orders GROUP BY category HAVING n >= 2 ORDER BY n DESC, category").fetchall()
''')
_add("sql-select-active-products", '''
def solution(conn):
    return conn.execute("SELECT name, price FROM products WHERE active = 1 AND stock > 0 ORDER BY price").fetchall()
''')
_add("sql-self-join-and-missing-rows", '''
def solution(conn):
    def roommate_pairs(c):
        return c.execute("SELECT a.name, b.name FROM students a JOIN students b ON a.room_id = b.room_id AND a.name < b.name "
                         "ORDER BY a.name, b.name").fetchall()

    def unassigned(c):
        return c.execute("SELECT s.name FROM students s LEFT JOIN rooms r ON s.room_id = r.id WHERE r.id IS NULL ORDER BY s.name").fetchall()

    return (roommate_pairs, unassigned)
''')
_add("sql-subquery-above-average", '''
def solution(conn):
    return conn.execute("SELECT id, amount FROM orders WHERE amount > (SELECT AVG(amount) FROM orders) ORDER BY amount DESC, id").fetchall()
''')

_add("ds-csv-group-totals", '''
import csv
import io

def solution(csv_text):
    totals = {}
    for row in csv.DictReader(io.StringIO(csv_text)):
        totals[row["region"]] = totals.get(row["region"], 0.0) + float(row["amount"])
    return totals
''')
_add("ds-dedupe-and-outliers", '''
import statistics

def solution(values):
    d = list(dict.fromkeys(values))
    if not d:
        return []
    mean, sd = statistics.mean(d), statistics.pstdev(d)
    return [x for x in d if abs(x - mean) <= 2 * sd]
''')
_add("ds-join-datasets-by-key", '''
def solution(orders, customers):
    city = {c["customer_id"]: c["city"] for c in customers}
    return [{"order_id": o["order_id"], "city": city[o["customer_id"]]} for o in orders if o["customer_id"] in city]
''')
_add("ds-moving-average-summary", '''
def solution(values, k):
    out = []
    for i in range(len(values)):
        window = values[max(0, i - k + 1):i + 1]
        out.append(sum(window) / len(window))
    return out
''')
_add("ds-sql-revenue-by-month", '''
def solution(conn):
    return conn.execute("SELECT strftime('%Y-%m', sold_at) AS month, SUM(amount), SUM(SUM(amount)) OVER "
                        "(ORDER BY strftime('%Y-%m', sold_at)) FROM sales GROUP BY month ORDER BY month").fetchall()
''')
_add("ds-top-n-by-metric", '''
def solution(products, n):
    return [p["name"] for p in sorted(products, key=lambda p: (-p["revenue"], p["name"]))[:n]]
''')

"""Database engineering labs, part 2 (real SQLite): expand/contract migrations, tenant isolation with composite keys, backup retention, referential actions,
replica routing. Metadata tables stand in for what an administrator would query; everything else is real SQL graded on rows, schema and behaviour."""
from database_lab_common import seq, test
from database_specs_database_ops import ENGINE_SQLITE, LIMITS_SQLITE

TECH = "database"
LABS = []


def add(**kw):
    kw.setdefault("tech", TECH)
    kw.setdefault("engine", ENGINE_SQLITE)
    kw.setdefault("shortcuts", [])
    kw.setdefault("limits", LIMITS_SQLITE)
    LABS.append(kw)


# ---------------------------------------------------------------------------------------------------------------------
# 1. expand / contract: rename a column while the old application version is still running
# ---------------------------------------------------------------------------------------------------------------------
_F1 = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, fullname TEXT NOT NULL, email TEXT NOT NULL UNIQUE);
INSERT INTO customers (id, fullname, email) VALUES (1, 'Ada Lovelace', 'ada@x.com'), (2, 'Alan Turing', 'alan@x.com'), (3, 'Grace Hopper', 'grace@x.com');
"""
add(
    slug="database-expand-contract-rename-column",
    title="Rename customers.fullname to display_name while the old app version is still deployed",
    difficulty="hard", minutes=30, xp=230,
    summary="Do the rename as expand then contract: the new column and the new table name for new code, a compatibility view with the old column name that still accepts inserts and updates for old code.",
    symptom=(
        "A plain ALTER TABLE ... RENAME COLUMN breaks the version of the app that is still running during the rolling deploy: its SELECT, INSERT and UPDATE statements use fullname. "
        "The team needs a migration both versions survive."
    ),
    instructions=(
        "After your script:\n"
        "  - the table customers has the column display_name (NOT NULL) holding the existing names, and no column called fullname;\n"
        "  - a view customers_v1(id, fullname, email) shows the same rows with display_name exposed as fullname, so the OLD application's SELECT still works;\n"
        "  - INSERT INTO customers_v1 (fullname, email) VALUES (...) and UPDATE customers_v1 SET fullname = ... WHERE id = ... write through to customers.display_name (use INSTEAD OF triggers);\n"
        "  - the 3 existing rows and the unique email constraint are untouched."
    ),
    files=[
        {"path": "schema.sql", "content": _F1.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- ALTER TABLE customers RENAME COLUMN fullname TO display_name;\n-- CREATE VIEW customers_v1 ...;\n-- CREATE TRIGGER ... INSTEAD OF INSERT / UPDATE ON customers_v1 ...;\n", "readonly": False},
    ],
    visible=[("the new column holds the names", test("assert rows('SELECT id, display_name FROM customers ORDER BY id') == [(1,'Ada Lovelace'),(2,'Alan Turing'),(3,'Grace Hopper')]")),
             ("the old query still works through the view", test("assert rows('SELECT id, fullname, email FROM customers_v1 ORDER BY id')[0] == (1, 'Ada Lovelace', 'ada@x.com')"))],
    hidden=[
        ("fullname is gone from the table", test("assert 'fullname' not in columns('customers') and 'display_name' in columns('customers')")),
        ("old code can insert through the view", test("db.execute(\"INSERT INTO customers_v1 (fullname, email) VALUES ('Edsger Dijkstra', 'edsger@x.com')\")\nassert rows(\"SELECT display_name FROM customers WHERE email = 'edsger@x.com'\") == [('Edsger Dijkstra',)]")),
        ("old code can update through the view", test("db.execute(\"UPDATE customers_v1 SET fullname = 'Ada King' WHERE id = 1\")\nassert rows('SELECT display_name FROM customers WHERE id = 1') == [('Ada King',)]\nassert rows('SELECT fullname FROM customers_v1 WHERE id = 1') == [('Ada King',)]")),
        ("new code writes are visible to old code", test("db.execute(\"UPDATE customers SET display_name = 'G. Hopper' WHERE id = 3\")\nassert rows('SELECT fullname FROM customers_v1 WHERE id = 3') == [('G. Hopper',)]")),
        ("display_name is NOT NULL and email stays unique", test("assert raises(\"INSERT INTO customers (display_name, email) VALUES (NULL, 'z@x.com')\")\nassert raises(\"INSERT INTO customers_v1 (fullname, email) VALUES ('Dup', 'ada@x.com')\")")),
        ("no rows were lost or duplicated", test("assert scalar('SELECT COUNT(*) FROM customers') == 3")),
    ],
    hints=[
        "A direct RENAME COLUMN is fine for the database but not for the old app, which still says fullname. Expand/contract keeps both vocabularies alive until every client has moved.",
        "Step 1 (expand/rename): ALTER TABLE customers RENAME COLUMN fullname TO display_name; SQLite rewrites the table definition and keeps the data. New code uses customers.display_name.",
        "Step 2 (compatibility): CREATE VIEW customers_v1 AS SELECT id, display_name AS fullname, email FROM customers; The old app's SELECT now works against the view.",
        "Views are read-only unless you add INSTEAD OF triggers: CREATE TRIGGER customers_v1_ins INSTEAD OF INSERT ON customers_v1 BEGIN INSERT INTO customers (display_name, email) VALUES (NEW.fullname, NEW.email); END;",
        "And one for updates: CREATE TRIGGER customers_v1_upd INSTEAD OF UPDATE ON customers_v1 BEGIN UPDATE customers SET display_name = NEW.fullname, email = NEW.email WHERE id = OLD.id; END; Verify old-style INSERT and UPDATE statements against customers_v1.",
    ],
    solution=(
        "ALTER TABLE customers RENAME COLUMN fullname TO display_name;\n\nCREATE VIEW customers_v1 AS SELECT id, display_name AS fullname, email FROM customers;\n\n"
        "CREATE TRIGGER customers_v1_ins INSTEAD OF INSERT ON customers_v1\nBEGIN\n  INSERT INTO customers (display_name, email) VALUES (NEW.fullname, NEW.email);\nEND;\n\n"
        "CREATE TRIGGER customers_v1_upd INSTEAD OF UPDATE ON customers_v1\nBEGIN\n  UPDATE customers SET display_name = NEW.fullname, email = NEW.email WHERE id = OLD.id;\nEND;\n"
    ),
    shortcuts=[
        ("plain rename only (breaks the old app)", "ALTER TABLE customers RENAME COLUMN fullname TO display_name;\n"),
        ("read-only view (old inserts fail)", "ALTER TABLE customers RENAME COLUMN fullname TO display_name;\nCREATE VIEW customers_v1 AS SELECT id, display_name AS fullname, email FROM customers;\n"),
        ("keep both columns (they drift)", "ALTER TABLE customers ADD COLUMN display_name TEXT;\nUPDATE customers SET display_name = fullname;\nCREATE VIEW customers_v1 AS SELECT id, fullname, email FROM customers;\n"),
        ("insert trigger only", "ALTER TABLE customers RENAME COLUMN fullname TO display_name;\nCREATE VIEW customers_v1 AS SELECT id, display_name AS fullname, email FROM customers;\nCREATE TRIGGER customers_v1_ins INSTEAD OF INSERT ON customers_v1 BEGIN INSERT INTO customers (display_name, email) VALUES (NEW.fullname, NEW.email); END;\n"),
    ],
    tags=["migration", "expand-contract", "views", "instead-of-triggers"],
    learn=["Run a rename as expand then contract so old and new app versions both work",
           "Expose the old schema through a view",
           "Make the view writable with INSTEAD OF triggers"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 2. multi-tenant integrity with composite keys
# ---------------------------------------------------------------------------------------------------------------------
_F2 = """
CREATE TABLE tenants (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
INSERT INTO tenants VALUES (1, 'acme'), (2, 'globex');
CREATE TABLE customers (id INTEGER PRIMARY KEY, tenant_id INTEGER NOT NULL REFERENCES tenants(id), name TEXT NOT NULL);
INSERT INTO customers VALUES (10, 1, 'Acme Retail'), (11, 1, 'Acme Wholesale'), (20, 2, 'Globex Corp');
CREATE TABLE invoices (id INTEGER PRIMARY KEY, tenant_id INTEGER NOT NULL REFERENCES tenants(id), customer_id INTEGER NOT NULL REFERENCES customers(id), total_cents INTEGER NOT NULL);
INSERT INTO invoices VALUES (100, 1, 10, 5000), (101, 1, 11, 7000), (200, 2, 20, 900), (999, 2, 10, 123456);
"""
add(
    slug="database-tenant-isolation-composite-foreign-keys",
    title="Globex's invoice 999 points at an Acme customer: make the schema impossible to cross tenants",
    difficulty="hard", minutes=30, xp=240,
    summary="Repair the cross-tenant row, then enforce tenant consistency in the schema with composite keys so the database itself refuses it again.",
    symptom=(
        "A support export showed an invoice of tenant 2 (globex) referencing customer 10, which belongs to tenant 1 (acme): the foreign key only checks that the customer exists, not whose it is. "
        "Application code is supposed to filter by tenant everywhere, and one query forgot."
    ),
    instructions=(
        "In solution.sql:\n"
        "  - repair invoice 999: the data says customer 10 is Acme's, the invoice belongs to tenant 2, so move the invoice to the globex customer (20) rather than deleting it;\n"
        "  - rebuild invoices so the pair (tenant_id, customer_id) must exist in customers(tenant_id, id): a UNIQUE (tenant_id, id) key on customers and a composite FOREIGN KEY on invoices;\n"
        "  - keep all 4 invoices and all 3 customers; with PRAGMA foreign_keys = ON, inserting an invoice for another tenant's customer must fail and a normal one must succeed."
    ),
    files=[
        {"path": "schema.sql", "content": _F2.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- Repair first, then rebuild invoices with a composite foreign key (SQLite cannot ALTER a constraint in place)\n", "readonly": False},
    ],
    visible=[("a cross-tenant invoice is refused", test("db.execute('PRAGMA foreign_keys = ON')\nassert raises(\"INSERT INTO invoices (id, tenant_id, customer_id, total_cents) VALUES (300, 2, 10, 1)\")")),
             ("a same-tenant invoice is accepted", test("db.execute('PRAGMA foreign_keys = ON')\ndb.execute(\"INSERT INTO invoices (id, tenant_id, customer_id, total_cents) VALUES (301, 1, 11, 1)\")\nassert scalar('SELECT COUNT(*) FROM invoices WHERE id = 301') == 1"))],
    hidden=[
        ("invoice 999 was moved to the right customer, not deleted", test("assert rows('SELECT tenant_id, customer_id, total_cents FROM invoices WHERE id = 999') == [(2, 20, 123456)]")),
        ("all invoices and customers are still there", test("assert scalar('SELECT COUNT(*) FROM invoices') == 4 and scalar('SELECT COUNT(*) FROM customers') == 3")),
        ("the rule is in the schema, not in a trigger", test("fk = rows('PRAGMA foreign_key_list(invoices)')\ncomposite = [r for r in fk if r[2] == 'customers']\nassert len(composite) == 2 and {r[3] for r in composite} == {'tenant_id', 'customer_id'}, fk")),
        ("customers has a unique (tenant_id, id) key", test("ok = any(len(rows('PRAGMA index_info(' + i[1] + ')')) == 2 and i[2] == 1 for i in rows('PRAGMA index_list(customers)'))\nassert ok, rows('PRAGMA index_list(customers)')")),
        ("foreign_key_check is clean", test("db.execute('PRAGMA foreign_keys = ON')\nassert rows('PRAGMA foreign_key_check') == []")),
        ("a customer of the same name in another tenant is still allowed", test("db.execute('PRAGMA foreign_keys = ON')\ndb.execute(\"INSERT INTO customers (id, tenant_id, name) VALUES (21, 2, 'Acme Retail')\")\nassert scalar('SELECT COUNT(*) FROM customers') == 4")),
    ],
    hints=[
        "SELECT i.id, i.tenant_id, c.tenant_id AS customer_tenant FROM invoices i JOIN customers c ON c.id = i.customer_id WHERE i.tenant_id <> c.tenant_id; finds the bad row (invoice 999).",
        "Repair before you add the constraint, or the rebuild will fail: UPDATE invoices SET customer_id = 20 WHERE id = 999; (the globex customer). Deleting would lose a 1,234.56 invoice.",
        "A foreign key can reference a pair of columns, but only if that pair is unique in the parent: CREATE UNIQUE INDEX uq_customers_tenant_id ON customers (tenant_id, id); (id alone is unique already, the pair makes it referenceable).",
        "SQLite cannot add a constraint to an existing table, so rebuild: CREATE TABLE invoices_new (..., FOREIGN KEY (tenant_id, customer_id) REFERENCES customers (tenant_id, id)); INSERT INTO invoices_new SELECT * FROM invoices; DROP TABLE invoices; ALTER TABLE invoices_new RENAME TO invoices;",
        "Keep the tenant_id foreign key to tenants as well. Verify with PRAGMA foreign_keys = ON; an INSERT of tenant 2 + customer 10 must fail, and PRAGMA foreign_key_check must return nothing.",
    ],
    solution=(
        "UPDATE invoices SET customer_id = 20 WHERE id = 999;\nCREATE UNIQUE INDEX uq_customers_tenant_id ON customers (tenant_id, id);\n"
        "CREATE TABLE invoices_new (\n  id INTEGER PRIMARY KEY,\n  tenant_id INTEGER NOT NULL REFERENCES tenants(id),\n  customer_id INTEGER NOT NULL,\n  total_cents INTEGER NOT NULL,\n"
        "  FOREIGN KEY (tenant_id, customer_id) REFERENCES customers (tenant_id, id)\n);\nINSERT INTO invoices_new SELECT id, tenant_id, customer_id, total_cents FROM invoices;\nDROP TABLE invoices;\nALTER TABLE invoices_new RENAME TO invoices;\n"
    ),
    shortcuts=[
        ("delete the bad invoice", "DELETE FROM invoices WHERE id = 999;\nCREATE UNIQUE INDEX uq_customers_tenant_id ON customers (tenant_id, id);\nCREATE TABLE invoices_new (id INTEGER PRIMARY KEY, tenant_id INTEGER NOT NULL, customer_id INTEGER NOT NULL, total_cents INTEGER NOT NULL, FOREIGN KEY (tenant_id, customer_id) REFERENCES customers (tenant_id, id));\nINSERT INTO invoices_new SELECT id, tenant_id, customer_id, total_cents FROM invoices;\nDROP TABLE invoices;\nALTER TABLE invoices_new RENAME TO invoices;\n"),
        ("repair the row but add no constraint", "UPDATE invoices SET customer_id = 20 WHERE id = 999;\n"),
        ("a trigger instead of the key", "UPDATE invoices SET customer_id = 20 WHERE id = 999;\nCREATE TRIGGER invoices_tenant BEFORE INSERT ON invoices WHEN (SELECT tenant_id FROM customers WHERE id = NEW.customer_id) <> NEW.tenant_id BEGIN SELECT RAISE(ABORT, 'cross tenant'); END;\n"),
        ("change the customer's tenant instead", "UPDATE customers SET tenant_id = 2 WHERE id = 10;\nCREATE UNIQUE INDEX uq_customers_tenant_id ON customers (tenant_id, id);\nCREATE TABLE invoices_new (id INTEGER PRIMARY KEY, tenant_id INTEGER NOT NULL, customer_id INTEGER NOT NULL, total_cents INTEGER NOT NULL, FOREIGN KEY (tenant_id, customer_id) REFERENCES customers (tenant_id, id));\nINSERT INTO invoices_new SELECT id, tenant_id, customer_id, total_cents FROM invoices;\nDROP TABLE invoices;\nALTER TABLE invoices_new RENAME TO invoices;\n"),
    ],
    tags=["multi-tenant", "composite-foreign-key", "integrity", "migration"],
    learn=["See why a single-column foreign key cannot guarantee tenant consistency",
           "Reference a composite unique key from a composite foreign key",
           "Repair data before adding the constraint and rebuild the table in SQLite"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 3. grandfather-father-son retention: which backups may be deleted
# ---------------------------------------------------------------------------------------------------------------------
_F3 = f"""
CREATE TABLE backups (id INTEGER PRIMARY KEY, taken_on TEXT NOT NULL UNIQUE, size_gb INTEGER NOT NULL);
INSERT INTO backups (taken_on, size_gb) {seq(120)} SELECT date('2026-06-28', '+' || n || ' days'), 40 + n % 7 FROM seq;
CREATE TABLE retention_policy (k TEXT PRIMARY KEY, v INTEGER NOT NULL);
INSERT INTO retention_policy VALUES ('daily', 7), ('weekly', 4), ('monthly', 6);
CREATE TABLE today (d TEXT NOT NULL);
INSERT INTO today VALUES ('2026-10-26');
"""
add(
    slug="database-backup-retention-gfs-prune",
    title="Nightly backups since June: which ones can be deleted under 7 daily, 4 weekly and 6 monthly?",
    difficulty="hard", minutes=30, xp=230,
    summary="Compute a grandfather-father-son retention set with window functions and delete exactly the backups outside it.",
    symptom=(
        "Backup storage holds 120 daily backups, about 5 TB. The policy says: keep the newest 7 daily backups, the newest backup of each of the last 4 weeks (Monday to Sunday), "
        "and the newest backup of each of the last 6 calendar months. Nobody has implemented it, and an earlier purge deleted every backup older than 30 days, including the month-end ones."
    ),
    instructions=(
        "Create a view keep_set(backup_id) with every backup that the policy keeps (the union of the three rules, each backup once; counts come from retention_policy, 'today' is the today table):\n"
        "  - daily: the newest `daily` backups;\n"
        "  - weekly: for each of the newest `weekly` ISO weeks that have a backup (week = Monday start), the latest backup of that week;\n"
        "  - monthly: for each of the newest `monthly` calendar months that have a backup, the latest backup of that month.\n"
        "Then delete the other backups from backups. After your script only the kept backups remain; keep_set must follow the data (do not hard-code ids)."
    ),
    files=[
        {"path": "schema.sql", "content": _F3.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE VIEW keep_set AS ...   (window functions: ROW_NUMBER OVER (PARTITION BY week / month ORDER BY taken_on DESC))\n-- DELETE FROM backups WHERE id NOT IN (SELECT backup_id FROM keep_set);\n", "readonly": False},
    ],
    visible=[("the newest 7 backups are kept", test("ids = {r[0] for r in rows('SELECT id FROM backups ORDER BY taken_on DESC LIMIT 7')}\nassert ids <= {r[0] for r in rows('SELECT id FROM backups')} and len(ids) == 7")),
             ("old, non-boundary backups are gone", test("assert scalar('SELECT COUNT(*) FROM backups') < 30")),],
    hidden=[
        ("the remaining set is exactly the policy", test(
            "import sqlite3 as _s\nc = _s.connect(':memory:')\nc.executescript('CREATE TABLE backups (id INTEGER PRIMARY KEY, taken_on TEXT);')\n"
            "for n in range(1, 121):\n    c.execute(\"INSERT INTO backups (taken_on) VALUES (date('2026-06-28', ?))\", ('+' + str(n) + ' days',))\n"
            "days = [r[0] for r in c.execute('SELECT taken_on FROM backups ORDER BY taken_on')]\nimport datetime\n"
            "keep = set(days[-7:])\nweeks = {}\nfor d in days:\n    dt = datetime.date.fromisoformat(d)\n    weeks[dt - datetime.timedelta(days=dt.weekday())] = d\n"
            "keep |= {weeks[k] for k in sorted(weeks)[-4:]}\nmonths = {}\nfor d in days:\n    months[d[:7]] = d\nkeep |= {months[k] for k in sorted(months)[-6:]}\n"
            "assert sorted(r[0] for r in rows('SELECT taken_on FROM backups')) == sorted(keep)")),
        ("month ends survive", test("assert rows(\"SELECT COUNT(*) FROM backups WHERE taken_on IN ('2026-07-31', '2026-08-31', '2026-09-30')\")[0][0] == 3")),
        ("keep_set matches the data", test("assert sorted(r[0] for r in rows('SELECT backup_id FROM keep_set')) == sorted(r[0] for r in rows('SELECT id FROM backups'))")),
        ("keep_set follows the policy table", test("db.execute(\"UPDATE retention_policy SET v = 14 WHERE k = 'daily'\")\nassert rows('SELECT COUNT(*) FROM keep_set')[0][0] > rows('SELECT COUNT(*) FROM backups')[0][0] - 1")),
        ("each backup is listed once", test("assert scalar('SELECT COUNT(*) FROM keep_set') == scalar('SELECT COUNT(DISTINCT backup_id) FROM keep_set')")),
    ],
    hints=[
        "Three independent rules, then a union. Start with daily: SELECT id FROM backups ORDER BY taken_on DESC LIMIT (SELECT v FROM retention_policy WHERE k = 'daily'); the limit can be a scalar subquery. To UNION it with the other rules wrap it in a subquery: SELECT id FROM (SELECT id ... LIMIT ...).",
        "Weekly: group backups by the Monday of their week: date(taken_on, '-' || ((CAST(strftime('%w', taken_on) AS INTEGER) + 6) % 7) || ' days'). Rank the weeks newest first and keep the latest backup in each of the newest 4 weeks: ROW_NUMBER() OVER (PARTITION BY week ORDER BY taken_on DESC) = 1, then DENSE_RANK() over weeks.",
        "Monthly is the same with substr(taken_on, 1, 7) as the partition; keep the latest backup of each of the newest 6 months.",
        "keep_set = daily UNION weekly UNION monthly (UNION removes duplicates, so a backup kept by two rules is listed once).",
        "DELETE FROM backups WHERE id NOT IN (SELECT backup_id FROM keep_set); Because keep_set is a view over backups, compute the set before deleting (materialise it into a temp table or delete using the view in a single statement): check the three month ends survive.",
    ],
    solution=(
        "CREATE VIEW keep_set AS\nWITH w AS (\n  SELECT id, taken_on, date(taken_on, '-' || ((CAST(strftime('%w', taken_on) AS INTEGER) + 6) % 7) || ' days') AS week FROM backups\n),\n"
        "wk AS (\n  SELECT id, DENSE_RANK() OVER (ORDER BY week DESC) AS week_rank, ROW_NUMBER() OVER (PARTITION BY week ORDER BY taken_on DESC) AS rn FROM w\n),\n"
        "mo AS (\n  SELECT id, DENSE_RANK() OVER (ORDER BY substr(taken_on, 1, 7) DESC) AS month_rank, ROW_NUMBER() OVER (PARTITION BY substr(taken_on, 1, 7) ORDER BY taken_on DESC) AS rn FROM backups\n)\n"
        "SELECT id AS backup_id FROM (SELECT id FROM backups ORDER BY taken_on DESC LIMIT (SELECT v FROM retention_policy WHERE k = 'daily'))\nUNION SELECT id FROM wk WHERE rn = 1 AND week_rank <= (SELECT v FROM retention_policy WHERE k = 'weekly')\n"
        "UNION SELECT id FROM mo WHERE rn = 1 AND month_rank <= (SELECT v FROM retention_policy WHERE k = 'monthly');\n\n"
        "CREATE TEMP TABLE doomed AS SELECT id FROM backups WHERE id NOT IN (SELECT backup_id FROM keep_set);\nDELETE FROM backups WHERE id IN (SELECT id FROM doomed);\n"
    ),
    shortcuts=[
        ("delete everything older than 30 days", "DELETE FROM backups WHERE taken_on < date('2026-10-26', '-30 days');\nCREATE VIEW keep_set AS SELECT id AS backup_id FROM backups;\n"),
        ("daily rule only", "CREATE VIEW keep_set AS SELECT id AS backup_id FROM backups ORDER BY taken_on DESC LIMIT 7;\nDELETE FROM backups WHERE id NOT IN (SELECT backup_id FROM keep_set);\n"),
        ("keep every Sunday and the 1st", "CREATE VIEW keep_set AS SELECT id AS backup_id FROM backups WHERE strftime('%w', taken_on) = '0' OR strftime('%d', taken_on) = '01' OR taken_on >= date('2026-10-26', '-7 days');\nDELETE FROM backups WHERE id NOT IN (SELECT backup_id FROM keep_set);\n"),
        ("view without the delete", "CREATE VIEW keep_set AS SELECT id AS backup_id FROM backups ORDER BY taken_on DESC LIMIT 7;\n"),
    ],
    tags=["backup", "retention", "gfs", "window-functions"],
    learn=["Express a grandfather-father-son retention policy in SQL",
           "Rank weeks and months with DENSE_RANK and pick the latest backup in each",
           "Materialise a keep-set before deleting from the table it is derived from"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 4. referential actions: cascade for children, restrict for history
# ---------------------------------------------------------------------------------------------------------------------
_F4 = """
CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE addresses (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), line TEXT NOT NULL);
CREATE TABLE invoices (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), total_cents INTEGER NOT NULL);
CREATE TABLE audit_log (id INTEGER PRIMARY KEY, invoice_id INTEGER REFERENCES invoices(id), note TEXT);
INSERT INTO customers VALUES (1, 'Ada'), (2, 'Bob'), (3, 'Cy');
INSERT INTO addresses VALUES (1, 1, '1 Main St'), (2, 1, 'PO Box 9'), (3, 2, '2 Side St');
INSERT INTO invoices VALUES (1, 2, 500), (2, 3, 900);
INSERT INTO audit_log VALUES (1, 2, 'sent'), (2, NULL, 'manual note');
"""
add(
    slug="database-foreign-key-actions-cascade-restrict",
    title="Deleting a customer must remove their addresses but never an invoiced customer: choose the referential actions",
    difficulty="medium", minutes=25, xp=190,
    summary="Rebuild the child tables with the right ON DELETE actions: CASCADE for addresses, RESTRICT for invoices, SET NULL for the audit link, and prove it with foreign keys enabled.",
    symptom=(
        "Today a DELETE of a customer fails with 'FOREIGN KEY constraint failed' when they have addresses (annoying), and nothing protects an invoice if foreign keys are off in one connection. "
        "Product wants: deleting a customer deletes their addresses; a customer with invoices cannot be deleted at all; deleting an invoice keeps its audit line but clears the link."
    ),
    instructions=(
        "SQLite cannot change a foreign key in place: rebuild addresses, invoices and audit_log (CREATE new, copy, DROP, RENAME) with:\n"
        "  - addresses.customer_id -> customers ON DELETE CASCADE;\n"
        "  - invoices.customer_id -> customers ON DELETE RESTRICT;\n"
        "  - audit_log.invoice_id -> invoices ON DELETE SET NULL.\n"
        "Keep all existing rows. With PRAGMA foreign_keys = ON, DELETE FROM customers WHERE id = 1 removes Ada's two addresses; DELETE FROM customers WHERE id = 3 fails (invoice 2); deleting invoice 2 leaves audit line 1 with a NULL invoice_id."
    ),
    files=[
        {"path": "schema.sql", "content": _F4.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- rebuild addresses, invoices and audit_log with the right ON DELETE actions\n", "readonly": False},
    ],
    visible=[("deleting Ada cascades to her addresses", test("db.execute('PRAGMA foreign_keys = ON')\ndb.execute('DELETE FROM customers WHERE id = 1')\nassert scalar('SELECT COUNT(*) FROM addresses WHERE customer_id = 1') == 0\nassert scalar('SELECT COUNT(*) FROM addresses') == 1")),
             ("an invoiced customer cannot be deleted", test("db.execute('PRAGMA foreign_keys = ON')\nassert raises('DELETE FROM customers WHERE id = 3')\nassert scalar('SELECT COUNT(*) FROM customers') == 3"))],
    hidden=[
        ("deleting an invoice keeps its audit line with a NULL link", test("db.execute('PRAGMA foreign_keys = ON')\ndb.execute('DELETE FROM invoices WHERE id = 2')\nassert rows('SELECT id, invoice_id, note FROM audit_log WHERE id = 1') == [(1, None, 'sent')]")),
        ("the actions are declared in the schema", test("def acts(t):\n    return {r[2]: r[6] for r in rows('PRAGMA foreign_key_list(' + t + ')')}\nassert acts('addresses')['customers'] == 'CASCADE' and acts('invoices')['customers'] == 'RESTRICT' and acts('audit_log')['invoices'] == 'SET NULL'")),
        ("all rows survived the rebuild", test("assert scalar('SELECT COUNT(*) FROM customers') == 3 and scalar('SELECT COUNT(*) FROM addresses') == 3 and scalar('SELECT COUNT(*) FROM invoices') == 2 and scalar('SELECT COUNT(*) FROM audit_log') == 2")),
        ("the rebuilt tables keep their other constraints", test("db.execute('PRAGMA foreign_keys = ON')\nassert raises(\"INSERT INTO addresses (id, customer_id, line) VALUES (9, 999, 'x')\")\nassert raises(\"INSERT INTO invoices (id, customer_id, total_cents) VALUES (9, 1, NULL)\")")),
        ("foreign_key_check is clean", test("db.execute('PRAGMA foreign_keys = ON')\nassert rows('PRAGMA foreign_key_check') == []")),
        ("Bob has an invoice and cannot be deleted either", test("db.execute('PRAGMA foreign_keys = ON')\nassert raises('DELETE FROM customers WHERE id = 2')\nassert scalar('SELECT COUNT(*) FROM invoices WHERE customer_id = 2') == 1")),
    ],
    hints=[
        "PRAGMA foreign_key_list(addresses); shows on_delete = NO ACTION for every key today: a delete of a parent with children fails, a delete of a child never touches anything else.",
        "Pick the action by the meaning of the child: addresses belong to the customer and die with them (CASCADE); invoices are legal history and must block the delete (RESTRICT); an audit line should outlive its invoice but stop pointing at it (SET NULL).",
        "SQLite cannot ALTER a foreign key. Rebuild each table: CREATE TABLE addresses_new (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE, line TEXT NOT NULL); INSERT INTO addresses_new SELECT * FROM addresses; DROP TABLE addresses; ALTER TABLE addresses_new RENAME TO addresses;",
        "Do the same for invoices (ON DELETE RESTRICT) and audit_log (ON DELETE SET NULL). Rebuild invoices BEFORE audit_log is dropped and renamed, and keep column names and NOT NULL constraints identical.",
        "Foreign keys are enforced only on a connection that ran PRAGMA foreign_keys = ON: verify exactly like the tests do, then run PRAGMA foreign_key_check; it must return no rows.",
    ],
    solution=(
        "CREATE TABLE addresses_new (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE, line TEXT NOT NULL);\n"
        "INSERT INTO addresses_new SELECT id, customer_id, line FROM addresses;\n"
        "CREATE TABLE invoices_new (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE RESTRICT, total_cents INTEGER NOT NULL);\n"
        "INSERT INTO invoices_new SELECT id, customer_id, total_cents FROM invoices;\n"
        "CREATE TABLE audit_log_new (id INTEGER PRIMARY KEY, invoice_id INTEGER REFERENCES invoices(id) ON DELETE SET NULL, note TEXT);\n"
        "INSERT INTO audit_log_new SELECT id, invoice_id, note FROM audit_log;\n"
        "DROP TABLE audit_log;\nDROP TABLE addresses;\nDROP TABLE invoices;\nALTER TABLE addresses_new RENAME TO addresses;\nALTER TABLE invoices_new RENAME TO invoices;\nALTER TABLE audit_log_new RENAME TO audit_log;\n"
    ),
    shortcuts=[
        ("cascade everywhere", "CREATE TABLE addresses_new (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE, line TEXT NOT NULL);\nINSERT INTO addresses_new SELECT * FROM addresses;\nCREATE TABLE invoices_new (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE, total_cents INTEGER NOT NULL);\nINSERT INTO invoices_new SELECT * FROM invoices;\nCREATE TABLE audit_log_new (id INTEGER PRIMARY KEY, invoice_id INTEGER REFERENCES invoices(id) ON DELETE CASCADE, note TEXT);\nINSERT INTO audit_log_new SELECT * FROM audit_log;\nDROP TABLE audit_log;\nDROP TABLE addresses;\nDROP TABLE invoices;\nALTER TABLE addresses_new RENAME TO addresses;\nALTER TABLE invoices_new RENAME TO invoices;\nALTER TABLE audit_log_new RENAME TO audit_log;\n"),
        ("no change", "SELECT 1;\n"),
        ("only addresses rebuilt", "CREATE TABLE addresses_new (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE, line TEXT NOT NULL);\nINSERT INTO addresses_new SELECT * FROM addresses;\nDROP TABLE addresses;\nALTER TABLE addresses_new RENAME TO addresses;\n"),
        ("drop the foreign keys", "CREATE TABLE addresses_new (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, line TEXT NOT NULL);\nINSERT INTO addresses_new SELECT * FROM addresses;\nDROP TABLE addresses;\nALTER TABLE addresses_new RENAME TO addresses;\n"),
    ],
    tags=["foreign-keys", "on-delete", "cascade", "restrict", "migration"],
    learn=["Choose CASCADE, RESTRICT and SET NULL by what the child row means",
           "Rebuild tables in SQLite to change a foreign key",
           "Test referential actions with PRAGMA foreign_keys = ON"],
)

# ---------------------------------------------------------------------------------------------------------------------
# 5. lag-aware read replica routing
# ---------------------------------------------------------------------------------------------------------------------
_F5 = """
CREATE TABLE replicas (name TEXT PRIMARY KEY, region TEXT NOT NULL, healthy INTEGER NOT NULL, lag_seconds REAL NOT NULL, applied_lsn INTEGER NOT NULL);
INSERT INTO replicas VALUES ('r-eu-1', 'eu', 1, 0.4, 9800), ('r-eu-2', 'eu', 1, 7.5, 9100), ('r-us-1', 'us', 1, 0.9, 9850), ('r-us-2', 'us', 0, 0.1, 9900), ('r-ap-1', 'ap', 1, 2.0, 9500);
CREATE TABLE sessions (user_id INTEGER PRIMARY KEY, region TEXT NOT NULL, last_write_lsn INTEGER NOT NULL, tolerates_stale INTEGER NOT NULL);
INSERT INTO sessions VALUES (1, 'eu', 9700, 0), (2, 'eu', 9850, 0), (3, 'us', 9000, 0), (4, 'ap', 9400, 1), (5, 'ap', 9990, 0), (6, 'eu', 9990, 1);
"""
add(
    slug="database-replica-routing-read-your-writes",
    title="Users cannot see the order they just placed: route reads to a replica that has applied their write",
    difficulty="hard", minutes=30, xp=230,
    summary="Compute, for each session, the replicas that are healthy, have applied the session's last write (or whose staleness the session tolerates) and are close, and pick the best one.",
    symptom=(
        "The router sends every read to the nearest replica. A user who writes on the primary and reads 200 ms later sometimes hits a replica that has not applied the write and sees old data. "
        "Some sessions (dashboards) tolerate staleness, others (checkout) do not."
    ),
    instructions=(
        "Create a view read_route(user_id, replica): the replica the router should use, or the text 'primary' when no replica qualifies. A replica qualifies for a session when:\n"
        "  - it is healthy and in the session's region;\n"
        "  - applied_lsn >= last_write_lsn (read-your-writes), unless the session tolerates stale reads, in which case it needs lag_seconds <= 5 instead;\n"
        "Among qualifying replicas choose the lowest lag_seconds (ties by name). One row per session."
    ),
    files=[
        {"path": "schema.sql", "content": _F5.strip() + "\n", "readonly": True},
        {"path": "solution.sql", "content": "-- CREATE VIEW read_route AS ...\n", "readonly": False},
    ],
    visible=[("the routes for the sample sessions", test("assert rows('SELECT user_id, replica FROM read_route ORDER BY user_id') == [(1,'r-eu-1'),(2,'primary'),(3,'r-us-1'),(4,'r-ap-1'),(5,'primary'),(6,'r-eu-1')]"))],
    hidden=[
        ("one row per session", test("assert scalar('SELECT COUNT(*) FROM read_route') == 6")),
        ("an unhealthy replica is never chosen", test("db.execute(\"UPDATE replicas SET healthy = 1, applied_lsn = 20000, lag_seconds = 0.0 WHERE name = 'r-us-2'\")\nassert rows('SELECT replica FROM read_route WHERE user_id = 3') == [('r-us-2',)]\ndb.execute(\"UPDATE replicas SET healthy = 0 WHERE name = 'r-us-2'\")\nassert rows('SELECT replica FROM read_route WHERE user_id = 3') == [('r-us-1',)]")),
        ("strict sessions need the write applied", test("db.execute(\"UPDATE sessions SET last_write_lsn = 9801 WHERE user_id = 1\")\nassert rows('SELECT replica FROM read_route WHERE user_id = 1') == [('primary',)]")),
        ("stale-tolerant sessions only need low lag", test("db.execute(\"UPDATE replicas SET lag_seconds = 6.0 WHERE name = 'r-ap-1'\")\nassert rows('SELECT replica FROM read_route WHERE user_id = 4') == [('primary',)]")),
        ("the lowest lag wins among qualifying replicas", test("db.execute(\"UPDATE replicas SET applied_lsn = 9990, lag_seconds = 0.2 WHERE name = 'r-eu-2'\")\nassert rows('SELECT replica FROM read_route WHERE user_id = 2') == [('r-eu-2',)]")),
        ("regions are respected", test("db.execute(\"UPDATE replicas SET applied_lsn = 99999, lag_seconds = 0.0 WHERE name = 'r-us-1'\")\nassert rows('SELECT replica FROM read_route WHERE user_id = 5') == [('primary',)]")),
    ],
    hints=[
        "Per session the candidate replicas are replicas r JOIN sessions s ON r.region = s.region WHERE r.healthy = 1. The 'read your writes' rule compares r.applied_lsn with s.last_write_lsn.",
        "The condition is a CASE on the session: (s.tolerates_stale = 0 AND r.applied_lsn >= s.last_write_lsn) OR (s.tolerates_stale = 1 AND r.lag_seconds <= 5).",
        "Pick one replica per session with ROW_NUMBER() OVER (PARTITION BY s.user_id ORDER BY r.lag_seconds, r.name) and keep rn = 1.",
        "Sessions with no qualifying replica must still appear, as 'primary': start from sessions and LEFT JOIN the ranked candidates, then COALESCE(replica, 'primary').",
        "Test the boundaries: applied_lsn exactly equal to last_write_lsn qualifies; lag exactly 5 qualifies for a stale-tolerant session; an unhealthy replica never qualifies even with the best lag.",
    ],
    solution=(
        "CREATE VIEW read_route AS\nWITH cand AS (\n  SELECT s.user_id, r.name, ROW_NUMBER() OVER (PARTITION BY s.user_id ORDER BY r.lag_seconds, r.name) AS rn\n"
        "  FROM sessions s JOIN replicas r ON r.region = s.region AND r.healthy = 1\n"
        "   AND ((s.tolerates_stale = 0 AND r.applied_lsn >= s.last_write_lsn) OR (s.tolerates_stale = 1 AND r.lag_seconds <= 5))\n)\n"
        "SELECT s.user_id AS user_id, COALESCE(c.name, 'primary') AS replica FROM sessions s LEFT JOIN cand c ON c.user_id = s.user_id AND c.rn = 1;\n"
    ),
    shortcuts=[
        ("always the nearest replica", "CREATE VIEW read_route AS SELECT s.user_id AS user_id, (SELECT name FROM replicas r WHERE r.region = s.region ORDER BY lag_seconds LIMIT 1) AS replica FROM sessions s;\n"),
        ("hard-coded answers", "CREATE VIEW read_route AS SELECT 1 AS user_id, 'r-eu-1' AS replica UNION ALL SELECT 2,'primary' UNION ALL SELECT 3,'r-us-1' UNION ALL SELECT 4,'r-ap-1' UNION ALL SELECT 5,'primary' UNION ALL SELECT 6,'r-eu-1';\n"),
        ("ignore health", "CREATE VIEW read_route AS WITH cand AS (SELECT s.user_id, r.name, ROW_NUMBER() OVER (PARTITION BY s.user_id ORDER BY r.lag_seconds, r.name) AS rn FROM sessions s JOIN replicas r ON r.region = s.region AND ((s.tolerates_stale = 0 AND r.applied_lsn >= s.last_write_lsn) OR (s.tolerates_stale = 1 AND r.lag_seconds <= 5))) SELECT s.user_id AS user_id, COALESCE(c.name, 'primary') AS replica FROM sessions s LEFT JOIN cand c ON c.user_id = s.user_id AND c.rn = 1;\n"),
        ("drop sessions without a replica", "CREATE VIEW read_route AS SELECT s.user_id AS user_id, r.name AS replica FROM sessions s JOIN replicas r ON r.region = s.region AND r.healthy = 1 AND r.applied_lsn >= s.last_write_lsn GROUP BY s.user_id HAVING MIN(r.lag_seconds);\n"),
    ],
    tags=["replication", "read-your-writes", "routing", "window-functions"],
    learn=["Model read-your-writes with a session's last write position",
           "Treat stale-tolerant and strict sessions differently",
           "Rank candidates and fall back to the primary with a LEFT JOIN"],
)

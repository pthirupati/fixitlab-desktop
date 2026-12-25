"""Topic tickets: indexes, query plans / slow queries, partitioning, storage (plain SQLite, portable)."""
from database_lab_common import seq
from practice_topic_lib import rows_sql, sql_family


@sql_family("idx-filter-sort", "indexes query-plan slow-query performance-schema")
def _f(v):
    t = f"{v.t}_feed"
    g = v.pick(v.groups)
    n = v.num(1500, 2600)
    k = v.num(4, 7)
    schema = f"""CREATE TABLE {t} (id INTEGER PRIMARY KEY, area TEXT NOT NULL, created INTEGER NOT NULL, amount INTEGER NOT NULL);
INSERT INTO {t} {seq(n)}
SELECT n, CASE n % 4 WHEN 0 THEN '{v.groups[0]}' WHEN 1 THEN '{v.groups[1]}' WHEN 2 THEN '{v.groups[2]}' ELSE '{v.groups[3]}' END,
       (n * {v.num(7, 97) * 2 + 1}) % 100000, (n * {k}) % 900 + 1 FROM seq;"""
    q = f"SELECT id, amount FROM {t} WHERE area = '{g}' ORDER BY created DESC LIMIT 20"
    return dict(
        title=f"The {v.one} feed sorts the whole table on every page load",
        symptom=f"{q}; runs thousands of times a minute for the {v.team} team and EXPLAIN QUERY PLAN shows a full SCAN plus USE TEMP B-TREE FOR ORDER BY.",
        goal=f"Index {t} so the newest 20 {v.t} of one area are read in order without a sort",
        ask=(f"Add one index on {t} that both finds the rows of one area and returns them already ordered by created, newest first. "
             f"The query must keep returning the same rows; do not delete data."),
        schema=schema,
        ref=f"CREATE INDEX ix_{t}_area_created ON {t}(area, created DESC);",
        visible=[("the plan neither scans nor sorts", f"p = plan(\"{q}\")\nassert 'USING' in p and 'INDEX' in p, p\nassert 'TEMP B-TREE' not in p, p")],
        hidden=[("every area is served in order by the index", f"for a in {list(v.groups)!r}:\n    p = plan(\"SELECT id FROM {t} WHERE area = ? ORDER BY created DESC LIMIT 5\", (a,))\n    assert 'INDEX' in p and 'TEMP B-TREE' not in p, p"),
                ("the answer is unchanged", f"a = rows(\"{q}\")\nb = orig().execute(\"{q}\").fetchall()\nassert a == b, 'the feed now returns different rows'"),
                ("no row was removed", f"assert scalar('SELECT COUNT(*) FROM {t}') == {n}")],
        hints=[f"Run EXPLAIN QUERY PLAN on the feed query of {t}: which two things does it say it has to do?",
               "A B-tree index is ordered. Put the column compared with = first and the ORDER BY column second.",
               f"CREATE INDEX ix_{t}_area_created ON {t}(area, created DESC);"],
        learn="order index columns as equality filter first, then sort key",
        why="An index on (area, created) finds the area and already holds its rows in created order, so LIMIT stops after 20 entries.")


@sql_family("idx-unique-ci", "indexes schemas charset backup")
def _f(v):
    t = f"{v.t}_contacts"
    names = v.pick(["ada", "bo", "chen", "dia", "eli", "fay", "gus", "hana", "ivo", "jun", "kai", "lee", "mia", "noor"], 9)
    dom = f"{v.one}.example"
    rows = [(i + 1, f"{n}@{dom}", v.num(1, 90)) for i, n in enumerate(names[:7])]
    dups = [(8, f"{names[0].capitalize()}@{dom}", 3), (9, f"{names[2].upper()}@{dom}", 5), (10, f"{names[4].capitalize()}@{dom.upper()}", 2)]
    return dict(
        title=f"Two {v.who} accounts, one address: {v.t} contacts differ only by letter case",
        symptom=f"{t} holds the same e-mail address more than once with different capitals, so {v.team} messages go to the wrong account.",
        goal=f"Remove the case-only duplicates from {t} and make the database refuse new ones",
        ask=(f"Keep the row with the lowest id of each address (ignore letter case) and delete the later copies. Then make {t} reject a new "
             "address that differs only by case, on INSERT and on UPDATE."),
        schema=f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, email TEXT NOT NULL, logins INTEGER NOT NULL);\n" + rows_sql(t, "id, email, logins", rows + dups),
        ref=(f"DELETE FROM {t} WHERE id NOT IN (SELECT MIN(id) FROM {t} GROUP BY lower(email));\n"
             f"CREATE UNIQUE INDEX ux_{t}_email ON {t}(lower(email));"),
        visible=[("no case-only duplicates remain", f"assert rows('SELECT lower(email) FROM {t} GROUP BY 1 HAVING COUNT(*) > 1') == []")],
        hidden=[("the oldest account of each address survived", f"assert rows('SELECT id FROM {t} ORDER BY id') == [(i,) for i in range(1, 8)]"),
                ("a new copy in capitals is rejected", f"assert raises(\"INSERT INTO {t}(email, logins) VALUES ('{names[1].upper()}@{dom.upper()}', 1)\"), 'duplicate accepted'"),
                ("renaming onto an existing address is rejected", f"assert raises(\"UPDATE {t} SET email = '{names[3].upper()}@{dom}' WHERE id = 1\"), 'duplicate accepted'"),
                ("a new address still works", f"db.execute(\"INSERT INTO {t}(email, logins) VALUES ('new.person@{dom}', 1)\")\nassert scalar('SELECT COUNT(*) FROM {t}') == 8")],
        hints=[f"Group {t} by lower(email) and look for counts above 1.",
               "Delete first (keep MIN(id) per lower(email)), then let a unique index on the same expression guard the future.",
               f"CREATE UNIQUE INDEX ux_{t}_email ON {t}(lower(email)); after deleting the ids that are not MIN(id) of their group."],
        learn="enforce case-insensitive uniqueness with a unique expression index",
        why="A unique index on lower(email) compares addresses the way people do; the duplicates have to go before it can be built.")


@sql_family("idx-covering", "indexes storage innodb query-plan slow-query")
def _f(v):
    t = f"{v.t}_wide"
    n = v.num(900, 1600)
    lim = v.num(100, 700)
    q = f"SELECT owner_id, SUM(amount) FROM {t} WHERE state = 'open' AND owner_id BETWEEN 10 AND 20 GROUP BY owner_id"
    schema = f"""CREATE TABLE {t} (id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, state TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT NOT NULL);
INSERT INTO {t} {seq(n)}
SELECT n, n % {v.num(30, 60)}, CASE WHEN n % 3 = 0 THEN 'closed' ELSE 'open' END, (n * {v.num(11, 37)}) % {lim} + 1,
       printf('%.200c', 'x') FROM seq;"""
    return dict(
        title=f"The {v.one} totals report reads every wide row to add up two columns",
        symptom=f"The {v.team} dashboard runs {q}; and reads the 200-byte note column of every row although it never asks for it.",
        goal=f"Make the totals query on {t} answer from a covering index alone",
        ask=(f"Create an index on {t} from which this query is answered without touching the table: EXPLAIN QUERY PLAN must say "
             "COVERING INDEX. The totals must not change."),
        schema=schema,
        ref=f"CREATE INDEX ix_{t}_cover ON {t}(state, owner_id, amount);",
        visible=[("the plan uses a covering index", f"p = plan(\"{q}\")\nassert 'COVERING INDEX' in p, p")],
        hidden=[("the totals are unchanged", f"assert rows(\"{q}\") == orig().execute(\"{q}\").fetchall()"),
                ("the filter is a search, not a walk of the index", f"p = plan(\"{q}\")\nassert 'SEARCH' in p, p"),
                ("the long column is not copied into the index", f"for i in indexes('{t}'):\n    cols = [r[2] for r in db.execute('PRAGMA index_info(%s)' % i)]\n    assert 'note' not in cols, cols")],
        hints=["Which columns does the query actually read? Count the ones in WHERE, GROUP BY and SUM.",
               "An index that contains every column the query needs is 'covering'; equality column first, then the range column, then the summed one.",
               f"CREATE INDEX ix_{t}_cover ON {t}(state, owner_id, amount);"],
        learn="design a covering index so a report never touches the table",
        why="With state, owner_id and amount in the index the wide rows are never read.")


@sql_family("plan-sargable", "query-plan slow-query indexes partitioning monitoring")
def _f(v):
    t = f"{v.t}_events"
    y = v.num(2023, 2025)
    m = v.num(3, 10)
    lo, hi = f"{y}-{m:02d}-01", f"{y}-{m + 1:02d}-01"
    n = v.num(1800, 2400)
    schema = f"""CREATE TABLE {t} (id INTEGER PRIMARY KEY, at TEXT NOT NULL, amount INTEGER NOT NULL);
INSERT INTO {t} {seq(n)}
SELECT n, datetime('{y}-01-01', '+' || ((n * {v.num(3, 9) * 2 + 1} * 61) % 525000) || ' minutes'), n % {v.num(40, 99)} + 1 FROM seq;
CREATE VIEW v_{t}_month AS SELECT id, at, amount FROM {t} WHERE strftime('%Y-%m', at) = '{y}-{m:02d}';"""
    return dict(
        title=f"The monthly {v.one} report scans a whole year because the date is wrapped in a function",
        symptom=f"v_{t}_month filters with strftime('%Y-%m', at), so no index on at can be used and every run scans {t}.",
        goal=f"Rewrite v_{t}_month so it is answered by a range search on an index",
        ask=(f"Replace the view v_{t}_month (same name and columns) with a condition that leaves the column bare, and index the column. "
             f"It must return exactly the rows of {y}-{m:02d}."),
        schema=schema,
        ref=(f"CREATE INDEX ix_{t}_at ON {t}(at);\nDROP VIEW v_{t}_month;\n"
             f"CREATE VIEW v_{t}_month AS SELECT id, at, amount FROM {t} WHERE at >= '{lo}' AND at < '{hi}';"),
        visible=[("the view searches an index", f"p = plan('SELECT * FROM v_{t}_month')\nassert 'SEARCH' in p and 'INDEX' in p, p")],
        hidden=[("exactly the rows of the month", f"want = orig().execute('SELECT id FROM v_{t}_month ORDER BY id').fetchall()\nassert rows('SELECT id FROM v_{t}_month ORDER BY id') == want"),
                ("the month edges are right for new rows", f"db.execute(\"INSERT INTO {t} VALUES (900001, '{lo} 00:00:00', 1), (900002, '{hi} 00:00:00', 1), (900003, '{lo[:8]}28 23:59:59', 1)\")\nassert rows('SELECT id FROM v_{t}_month WHERE id > 900000 ORDER BY id') == [(900001,), (900003,)]")],
        hints=[f"EXPLAIN QUERY PLAN SELECT * FROM v_{t}_month: why can the function result not be looked up in an index?",
               "Express the month as a half-open range on the raw column: >= first day, < first day of the next month.",
               f"CREATE INDEX ix_{t}_at ON {t}(at); then DROP VIEW v_{t}_month and recreate it with at >= '{lo}' AND at < '{hi}'."],
        learn="write sargable date filters as half-open ranges",
        why="An index orders the stored value; a range on the bare column can seek, a function of the column cannot.")


@sql_family("plan-join-index", "query-plan slow-query indexes performance-schema locks")
def _f(v):
    p, c = f"{v.t}_owners", f"{v.t}_items"
    np_, nc = v.num(120, 220), v.num(2000, 3000)
    g = v.pick(v.groups)
    schema = f"""CREATE TABLE {p} (id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE, area TEXT NOT NULL);
CREATE TABLE {c} (id INTEGER PRIMARY KEY, owner_code TEXT NOT NULL, amount INTEGER NOT NULL);
INSERT INTO {p} {seq(np_)} SELECT n, 'C' || n, CASE WHEN n % 5 = 0 THEN '{g}' ELSE 'other' END FROM seq;
INSERT INTO {c} {seq(nc)} SELECT n, 'C' || (n % {np_} + 1), n % {v.num(50, 90)} + 1 FROM seq;"""
    q = f"SELECT i.id, i.amount FROM {p} o JOIN {c} i ON i.owner_code = o.code WHERE o.code = 'C{v.num(3, 90)}'"
    return dict(
        title=f"Looking up one {v.who}'s {v.t} reads every item row",
        symptom=f"The join between {p} and {c} has no index on the joining column of {c}: one {v.who} costs a scan of {nc} rows.",
        goal=f"Index the join column of {c} and clean up nothing else",
        ask=f"Make the lookup of one owner's items a search on both tables. Do not change the data or the existing tables.",
        schema=schema,
        ref=f"CREATE INDEX ix_{c}_owner ON {c}(owner_code);",
        visible=[("both sides of the join are searched", f"p = plan(\"{q}\")\nassert 'SCAN' not in p, p")],
        hidden=[("same rows as before", f"assert sorted(rows(\"{q}\")) == sorted(orig().execute(\"{q}\").fetchall())"),
                ("any owner is a search", f"for code in ('C1', 'C{np_}'):\n    p = plan('SELECT i.id FROM {p} o JOIN {c} i ON i.owner_code = o.code WHERE o.code = ?', (code,))\n    assert 'SCAN' not in p, p")],
        hints=[f"EXPLAIN QUERY PLAN the join: which of {p} and {c} is scanned?",
               "The parent side is found through its UNIQUE constraint; the child side needs its own index on the column used in ON.",
               f"CREATE INDEX ix_{c}_owner ON {c}(owner_code);"],
        learn="index the child side of a join",
        why="Without an index on the joining column the engine reads every child row for each parent.")


@sql_family("plan-slow-digest", "slow-query performance-schema monitoring")
def _f(v):
    t = f"{v.t}_digest"
    names = ["lookup", "report", "search", "export", "login", "cleanup", "sync", "ping"]
    v.r.shuffle(names)
    rows = []
    for i, nm in enumerate(names):
        calls = v.num(5, 40) * 10
        avg = v.num(2, 30)
        rows.append((i + 1, f"{v.one}_{nm}", calls, calls * avg, calls * v.num(1, 3)))
    hot = v.num(0, 7)
    rows[hot] = (hot + 1, rows[hot][1], 90000, 90000 * 40, 90000)          # high total, moderate average
    rare = (hot + 3) % 8
    rows[rare] = (rare + 1, rows[rare][1], 2, 2 * 9000, 2)                 # slow but rare
    return dict(
        title=f"Which {v.one} statement is really costing the server time?",
        symptom=f"{t} holds per-statement totals. The team keeps tuning the slowest single call, which runs twice a day, while the server stays busy.",
        goal=f"Build a view that ranks {v.one} statements by total time with their share of all time",
        ask=(f"Create view v_top_{t}(name, total_ms, avg_ms, pct) with the three statements that use the most total time, largest first. "
             "avg_ms = total_ms / calls rounded to 1 decimal; pct = share of the total time of ALL statements, rounded to 1 decimal."),
        schema=f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, name TEXT NOT NULL, calls INTEGER NOT NULL, total_ms INTEGER NOT NULL, rows_sent INTEGER NOT NULL);\n" + rows_sql(t, "id, name, calls, total_ms, rows_sent", rows),
        ref=(f"CREATE VIEW v_top_{t} AS SELECT name, total_ms, ROUND(1.0 * total_ms / calls, 1) AS avg_ms,\n"
             f"  ROUND(100.0 * total_ms / (SELECT SUM(total_ms) FROM {t}), 1) AS pct FROM {t} ORDER BY total_ms DESC LIMIT 3;"),
        visible=[("the top statement is the one with the most total time", f"assert rows('SELECT name FROM v_top_{t} LIMIT 1') == [('{rows[hot][1]}',)]")],
        hidden=[("the three rows and their numbers", f"tot = scalar('SELECT SUM(total_ms) FROM {t}')\nwant = [(n, tm, round(tm / c, 1), round(100 * tm / tot, 1)) for n, c, tm in orig().execute('SELECT name, calls, total_ms FROM {t} ORDER BY total_ms DESC LIMIT 3')]\ngot = rows('SELECT name, total_ms, avg_ms, pct FROM v_top_{t}')\nassert got == want, got"),
                ("the view follows new traffic", f"db.execute(\"INSERT INTO {t} VALUES (99, 'burst', 10, 99000000, 10)\")\nassert rows('SELECT name FROM v_top_{t} LIMIT 1') == [('burst',)]")],
        hints=[f"Sort {t} by total_ms, then by total_ms / calls. They name different statements.",
               "Rank on the total; the share is total_ms divided by a scalar subquery with SUM(total_ms). Multiply by 100.0 to avoid integer division.",
               f"CREATE VIEW v_top_{t} AS SELECT name, total_ms, ROUND(1.0*total_ms/calls,1) AS avg_ms, ROUND(100.0*total_ms/(SELECT SUM(total_ms) FROM {t}),1) AS pct FROM {t} ORDER BY total_ms DESC LIMIT 3;"],
        learn="rank slow statements by total time, not by one call",
        why="Total time is what the server spends; a slow statement that runs twice matters less than a quick one that runs 90,000 times.")


def _months(v):
    y = v.num(2023, 2025)
    m = v.num(2, 8)
    return y, [f"{y}-{m + i:02d}" for i in range(4)]


@sql_family("part-route", "partitioning")
def _f(v):
    t = f"{v.t}_log"
    y, ms = _months(v)
    a, b, c = ms[:3]
    parts = [f"{t}_{x.replace('-', '_')}" for x in (a, b, c)]
    bounds = [(f"{ms[i]}-01", f"{ms[i + 1]}-01") for i in range(3)]
    schema = "".join(f"CREATE TABLE {p} (id INTEGER PRIMARY KEY, day TEXT NOT NULL CHECK (day >= '{lo}' AND day < '{hi}'), amount INTEGER NOT NULL);\n"
                     for p, (lo, hi) in zip(parts, bounds))
    schema += rows_sql(parts[0], "id, day, amount", [(1, f"{a}-05", v.num(5, 90)), (2, f"{a}-19", v.num(5, 90))]) + "\n"
    schema += rows_sql(parts[1], "id, day, amount", [(3, f"{b}-02", v.num(5, 90))])
    union = " UNION ALL ".join(f"SELECT id, day, amount FROM {p}" for p in parts)
    trig = "".join(f"CREATE TRIGGER {t}_to_{i} INSTEAD OF INSERT ON {t} WHEN NEW.day >= '{lo}' AND NEW.day < '{hi}'\n"
                   f"BEGIN INSERT INTO {p}(id, day, amount) VALUES (NEW.id, NEW.day, NEW.amount); END;\n"
                   for i, (p, (lo, hi)) in enumerate(zip(parts, bounds)))
    trig += (f"CREATE TRIGGER {t}_reject INSTEAD OF INSERT ON {t} WHEN NEW.day < '{bounds[0][0]}' OR NEW.day >= '{bounds[2][1]}'\n"
             f"BEGIN SELECT RAISE(ABORT, 'no partition for this day'); END;")
    return dict(
        title=f"The {v.one} log was split by month but the application still writes to one name",
        symptom=f"Three monthly tables ({', '.join(parts)}) exist; the application inserts into and reads from '{t}', which does not exist.",
        goal=f"Present the monthly tables as one {t} that routes every insert to the right month",
        ask=(f"Create a view {t}(id, day, amount) over the three monthly tables and INSTEAD OF INSERT trigger(s) on it that store each row in "
             "the month its day belongs to. A day outside every month must be rejected with an error, not dropped."),
        schema=schema, ref=f"CREATE VIEW {t} AS {union};\n{trig}",
        visible=[("the view shows the existing rows", f"assert rows('SELECT id FROM {t} ORDER BY id') == [(1,), (2,), (3,)]")],
        hidden=[("inserts land in the right month, including both edges", f"db.execute(\"INSERT INTO {t} VALUES (10, '{a}-01', 1)\")\ndb.execute(\"INSERT INTO {t} VALUES (11, '{b}-28', 2)\")\ndb.execute(\"INSERT INTO {t} VALUES (12, '{c}-01', 3)\")\nassert rows('SELECT id FROM {parts[0]} WHERE id >= 10') == [(10,)]\nassert rows('SELECT id FROM {parts[1]} WHERE id >= 10') == [(11,)]\nassert rows('SELECT id FROM {parts[2]} WHERE id >= 10') == [(12,)]"),
                ("a day with no partition is refused loudly", f"assert raises(\"INSERT INTO {t} VALUES (20, '{ms[3]}-01', 1)\"), 'silently lost'\nassert raises(\"INSERT INTO {t} VALUES (21, '{y - 1}-12-31', 1)\"), 'silently lost'")],
        hints=[f"Check the CHECK constraints of {', '.join(parts)}: they tell you each month's half-open range.",
               "A UNION ALL view reads the partitions; a view becomes writable with one INSTEAD OF INSERT trigger per range, each with a WHEN clause.",
               f"Add a last trigger WHEN NEW.day is outside {bounds[0][0]} .. {bounds[2][1]} that does SELECT RAISE(ABORT, 'no partition for this day'). Start with CREATE VIEW {t} AS {union};"],
        learn="route rows into range partitions and refuse rows that fit none",
        why="The view hides the split; each trigger's range mirrors the CHECK of its table and the fourth makes gaps visible.")


@sql_family("part-default", "partitioning")
def _f(v):
    t = f"{v.t}_hist"
    y, ms = _months(v)
    a, b = ms[0], ms[1]
    pa, pb, pd = f"{t}_{a.replace('-', '_')}", f"{t}_{b.replace('-', '_')}", f"{t}_default"
    stray = [(i + 10, f"{(a, b)[i % 2]}-{v.num(1, 28):02d}", v.num(1, 99)) for i in range(v.num(5, 8))]
    other = [(40, f"{ms[3]}-04", 7), (41, f"{y - 1}-12-30", 9)]
    schema = (f"CREATE TABLE {pa} (id INTEGER PRIMARY KEY, day TEXT NOT NULL CHECK (day >= '{a}-01' AND day < '{b}-01'), amount INTEGER NOT NULL);\n"
              f"CREATE TABLE {pb} (id INTEGER PRIMARY KEY, day TEXT NOT NULL CHECK (day >= '{b}-01' AND day < '{ms[2]}-01'), amount INTEGER NOT NULL);\n"
              f"CREATE TABLE {pd} (id INTEGER PRIMARY KEY, day TEXT NOT NULL, amount INTEGER NOT NULL);\n" + rows_sql(pd, "id, day, amount", stray + other))
    ref = "".join(f"INSERT INTO {p} SELECT id, day, amount FROM {pd} WHERE day >= '{x}-01' AND day < '{z}-01';\n"
                  f"DELETE FROM {pd} WHERE day >= '{x}-01' AND day < '{z}-01';\n" for p, x, z in ((pa, a, b), (pb, b, ms[2])))
    keep = sorted(i for i, *_ in other)
    return dict(
        title=f"{v.t.capitalize()} rows piled up in the default partition",
        symptom=f"The monthly partitions of {t} were created late: rows of {a} and {b} sit in {pd}, so reports on the monthly tables miss them.",
        goal=f"Move the stray rows from {pd} into their monthly partitions without losing or copying any",
        ask=(f"Move every row of {pd} whose day belongs to {pa} or {pb} into that table. Rows that belong to neither month stay in the default. "
             "No row may be lost or exist twice."),
        schema=schema, ref=ref,
        visible=[("the monthly tables now hold the rows", f"assert scalar('SELECT COUNT(*) FROM {pa}') + scalar('SELECT COUNT(*) FROM {pb}') == {len(stray)}")],
        hidden=[("only the rows without a partition stay behind", f"assert rows('SELECT id FROM {pd} ORDER BY id') == {[(i,) for i in keep]!r}"),
                ("every original row exists exactly once", f"got = sorted(rows('SELECT * FROM {pa}') + rows('SELECT * FROM {pb}') + rows('SELECT * FROM {pd}'))\nassert got == sorted(orig().execute('SELECT * FROM {pd}').fetchall()), got")],
        hints=[f"Count the rows of {pd} per substr(day, 1, 7).",
               "For each month: INSERT INTO the partition SELECT the range from the default, then DELETE the same range. Use half-open ranges.",
               f"Start with INSERT INTO {pa} SELECT * FROM {pd} WHERE day >= '{a}-01' AND day < '{b}-01'; and the matching DELETE."],
        learn="rescue rows from a default partition into range partitions",
        why="Copy and delete use the same predicate, so each row moves exactly once; rows without a month remain visible in the default.")


@sql_family("part-retention", "partitioning storage backup")
def _f(v):
    t = f"{v.t}_parts"
    y, ms = _months(v)
    names = [f"{v.t}_p{x.replace('-', '')}" for x in ms]
    schema = "".join(f"CREATE TABLE {p} (id INTEGER PRIMARY KEY, amount INTEGER NOT NULL);\n" + rows_sql(p, "id, amount", [(i * 100 + j, v.num(1, 500)) for j in range(1, v.num(3, 6))]) + "\n"
                     for i, p in enumerate(names))
    schema += f"CREATE TABLE {t} (part TEXT PRIMARY KEY, month TEXT NOT NULL);\n" + rows_sql(t, "part, month", list(zip(names, ms)))
    schema += f"\nCREATE TABLE {t}_totals (month TEXT PRIMARY KEY, rows_n INTEGER NOT NULL, amount INTEGER NOT NULL);"
    old = list(zip(names[:2], ms[:2]))
    ref = "".join(f"INSERT INTO {t}_totals SELECT '{m}', COUNT(*), SUM(amount) FROM {p};\nDROP TABLE {p};\nDELETE FROM {t} WHERE part = '{p}';\n" for p, m in old)
    return dict(
        title=f"Retention for the {v.one} partitions: drop old months without losing their totals",
        symptom=f"Policy keeps the months {ms[2]} and {ms[3]} only. Older partitions of {v.t} still use space, and finance needs their row count and sum.",
        goal="Summarise, drop and unregister the partitions older than the retention window",
        ask=(f"For each partition listed in {t} with month before {ms[2]}: insert its month, row count and SUM(amount) into {t}_totals, "
             f"DROP the table and remove its line from {t}. Newer partitions must stay untouched."),
        schema=schema, ref=ref,
        visible=[("the old tables are gone", f"assert not set(tables()) & {set(names[:2])!r}, tables()")],
        hidden=[("totals match what was dropped", f"o = orig()\nwant = [(m,) + tuple(o.execute('SELECT COUNT(*), SUM(amount) FROM ' + p).fetchone()) for p, m in {old!r}]\nassert rows('SELECT month, rows_n, amount FROM {t}_totals ORDER BY month') == want"),
                ("the registry lists only the kept months", f"assert rows('SELECT month FROM {t} ORDER BY month') == {[(ms[2],), (ms[3],)]!r}"),
                ("kept partitions are intact", f"o = orig()\nfor p in {names[2:]!r}:\n    assert rows('SELECT * FROM ' + p) == o.execute('SELECT * FROM ' + p).fetchall()")],
        hints=[f"SELECT * FROM {t}: which months are older than {ms[2]}?",
               "Order matters: write the summary while the table still exists, then drop it, then delete its registry line.",
               f"For {names[0]}: INSERT INTO {t}_totals SELECT '{ms[0]}', COUNT(*), SUM(amount) FROM {names[0]}; DROP TABLE {names[0]}; DELETE FROM {t} WHERE part = '{names[0]}';"],
        learn="apply retention to partitions by dropping whole tables after summarising them",
        why="Dropping a partition is instant compared with deleting rows; the summary has to be taken first.")


@sql_family("store-bloat", "storage monitoring vacuum innodb")
def _f(v):
    t = f"{v.t}_tables"
    base = v.num(40, 60)
    frac = v.pick([0.1, 0.2])
    rows = []
    names = [f"{v.one}_{x}" for x in ("main", "history", "queue", "audit", "cache", "staging", "archive")]
    for i, nm in enumerate(names):
        live = v.num(2, 90) * 100
        thr = base + int(frac * live)
        dead = thr + v.pick([-30, -1, 1, 25, 400]) if i < 5 else (thr if i == 5 else thr + v.num(5, 60))
        rows.append((nm, live, dead, v.num(8, 900)))
    return dict(
        title=f"Which {v.one} tables are overdue for cleanup?",
        symptom=f"{t} has live and dead row counts. A table is overdue when dead rows exceed {base} + {frac} x live rows; nobody has a report of them.",
        goal="Build the overdue-table view from the autovacuum-style threshold",
        ask=(f"Create view v_overdue_{t}(name, dead_rows, threshold, bloat_pct): only tables with dead_rows > threshold, where threshold = {base} + {frac} * live_rows "
             "(rounded down) and bloat_pct = 100 * dead / (live + dead) rounded to 1 decimal. Worst bloat_pct first."),
        schema=f"CREATE TABLE {t} (name TEXT PRIMARY KEY, live_rows INTEGER NOT NULL, dead_rows INTEGER NOT NULL, size_mb INTEGER NOT NULL);\n" + rows_sql(t, "name, live_rows, dead_rows, size_mb", rows),
        ref=(f"CREATE VIEW v_overdue_{t} AS SELECT name, dead_rows, CAST({base} + {frac} * live_rows AS INTEGER) AS threshold,\n"
             f"  ROUND(100.0 * dead_rows / (live_rows + dead_rows), 1) AS bloat_pct FROM {t}\n"
             f"  WHERE dead_rows > CAST({base} + {frac} * live_rows AS INTEGER) ORDER BY bloat_pct DESC;"),
        visible=[("only tables over their own threshold are listed", f"o = orig()\nwant = {{n for n, l, d in o.execute('SELECT name, live_rows, dead_rows FROM {t}') if d > int({base} + {frac} * l)}}\nassert {{r[0] for r in rows('SELECT name FROM v_overdue_{t}')}} == want")],
        hidden=[("columns and order", f"want = sorted(((n, d, int({base} + {frac} * l), round(100 * d / (l + d), 1)) for n, l, d in orig().execute('SELECT name, live_rows, dead_rows FROM {t}') if d > int({base} + {frac} * l)), key=lambda r: -r[3])\nassert rows('SELECT * FROM v_overdue_{t}') == want"),
                ("a table exactly on the line is not overdue", f"db.execute(\"INSERT INTO {t} VALUES ('edge', 1000, {base + int(frac * 1000)}, 1)\")\nassert rows(\"SELECT * FROM v_overdue_{t} WHERE name = 'edge'\") == []")],
        hints=["The limit is different for each table: it grows with the number of live rows.",
               f"Compare dead_rows with CAST({base} + {frac} * live_rows AS INTEGER), strictly greater.",
               f"CREATE VIEW v_overdue_{t} AS SELECT name, dead_rows, CAST({base} + {frac}*live_rows AS INTEGER) AS threshold, ROUND(100.0*dead_rows/(live_rows+dead_rows),1) AS bloat_pct FROM {t} WHERE dead_rows > CAST({base} + {frac}*live_rows AS INTEGER) ORDER BY bloat_pct DESC;"],
        learn="compute autovacuum-style thresholds instead of looking at raw dead row counts",
        why="A fixed number of dead rows is meaningless without the table size.")


@sql_family("store-archive", "storage backup restore innodb")
def _f(v):
    t, a = f"{v.t}_ledger", f"{v.t}_archive"
    cut = v.num(300, 600)
    n = v.num(60, 90)
    rows = [(i, v.pick(v.groups), v.num(1, 1000), v.num(1, 900)) for i in range(1, n + 1)]
    return dict(
        title=f"Archive old {v.t} without changing what finance sees",
        symptom=f"{t} keeps growing. Rows with day < {cut} must move to {a}; the last attempt deleted them before copying and totals changed.",
        goal=f"Move {v.t} older than day {cut} to the archive and keep a combined view",
        ask=(f"Move rows of {t} with day < {cut} into {a} (same columns), then create view v_all_{t} that returns all rows from both tables. "
             "Every original row must be in exactly one table."),
        schema=(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, area TEXT NOT NULL, day INTEGER NOT NULL, amount INTEGER NOT NULL);\n"
                f"CREATE TABLE {a} (id INTEGER PRIMARY KEY, area TEXT NOT NULL, day INTEGER NOT NULL, amount INTEGER NOT NULL);\n" + rows_sql(t, "id, area, day, amount", rows)),
        ref=f"INSERT INTO {a} SELECT * FROM {t} WHERE day < {cut};\nDELETE FROM {t} WHERE day < {cut};\nCREATE VIEW v_all_{t} AS SELECT * FROM {t} UNION ALL SELECT * FROM {a};",
        visible=[("old rows left the hot table", f"assert scalar('SELECT COUNT(*) FROM {t} WHERE day < {cut}') == 0\nassert scalar('SELECT COUNT(*) FROM {a}') > 0")],
        hidden=[("the archive holds only old rows", f"assert scalar('SELECT COUNT(*) FROM {a} WHERE day >= {cut}') == 0"),
                ("the combined view equals the original data", f"assert sorted(rows('SELECT * FROM v_all_{t}')) == sorted(orig().execute('SELECT * FROM {t}').fetchall())")],
        hints=[f"How many rows of {t} have day < {cut}, and what do they add up to? That total must survive.",
               "Copy first, delete second, both with the same condition; a UNION ALL view gives readers the old picture.",
               f"INSERT INTO {a} SELECT * FROM {t} WHERE day < {cut}; DELETE FROM {t} WHERE day < {cut}; then CREATE VIEW v_all_{t}."],
        learn="archive rows without changing totals",
        why="Copy-then-delete with one predicate moves rows exactly once; UNION ALL keeps reports unchanged.")


@sql_family("store-volumes", "storage")
def _f(v):
    t = f"{v.t}_space"
    cap = v.num(5, 8) * 100
    items = [(f"{v.one}_{x}", "vol_old", sz) for x, sz in zip(("data", "index", "history", "blob", "temp"), (v.num(150, 240), v.num(60, 140), v.num(150, 240), v.num(80, 150), v.num(20, 60)))]
    fixed = [(f"{v.one}_wal", "vol_new", v.num(40, 90))]
    total_old = sum(s for _, _, s in items)
    limit = total_old // 2
    return dict(
        title=f"The old {v.one} volume is full: plan which tables move",
        symptom=f"{t} lists each object with its volume and size in GB. vol_old must hold at most {limit} GB; vol_new has {cap} GB in total.",
        goal="Reassign objects so both volumes are within capacity",
        ask=(f"UPDATE the volume column of {t} so that vol_old holds at most {limit} GB and vol_new at most {cap} GB. Do not delete or resize anything, "
             f"and leave {fixed[0][0]} on vol_new."),
        schema=f"CREATE TABLE {t} (name TEXT PRIMARY KEY, volume TEXT NOT NULL CHECK (volume IN ('vol_old', 'vol_new')), gb INTEGER NOT NULL);\n" + rows_sql(t, "name, volume, gb", items + fixed),
        ref=f"UPDATE {t} SET volume = 'vol_new' WHERE name IN ('{v.one}_data', '{v.one}_history');\nUPDATE {t} SET volume = 'vol_new' WHERE name = '{v.one}_blob' AND (SELECT SUM(gb) FROM {t} WHERE volume = 'vol_old') > {limit};",
        visible=[("the old volume is within its limit", f"assert scalar(\"SELECT COALESCE(SUM(gb),0) FROM {t} WHERE volume = 'vol_old'\") <= {limit}")],
        hidden=[("the new volume is not overfilled", f"assert scalar(\"SELECT SUM(gb) FROM {t} WHERE volume = 'vol_new'\") <= {cap}"),
                ("sizes and objects are unchanged", f"assert sorted(rows('SELECT name, gb FROM {t}')) == sorted(orig().execute('SELECT name, gb FROM {t}').fetchall())"),
                ("the log stayed where it was", f"assert scalar(\"SELECT volume FROM {t} WHERE name = '{fixed[0][0]}'\") == 'vol_new'")],
        hints=[f"SELECT volume, SUM(gb) FROM {t} GROUP BY volume.",
               "Move the largest objects first; check both sums after each UPDATE.",
               f"UPDATE {t} SET volume = 'vol_new' WHERE name IN ('{v.one}_data', '{v.one}_history'); then see whether one more object has to move."],
        learn="plan a data move against capacity limits on both sides",
        why="Both constraints are on sums, so the plan is verified by the sums, whichever objects were chosen.")


@sql_family("part-hash", "partitioning")
def _f(v):
    t = f"{v.t}_hash"
    k = v.pick([3, 4])
    rows = [(i, v.pick(v.groups), v.num(1, 700)) for i in range(1, v.num(19, 27))]
    parts = [f"{t}_p{i}" for i in range(k)]
    schema = f"CREATE TABLE {t}_all (id INTEGER PRIMARY KEY, area TEXT NOT NULL, amount INTEGER NOT NULL);\n" + rows_sql(t + "_all", "id, area, amount", rows) + "\n"
    schema += "".join(f"CREATE TABLE {p} (id INTEGER PRIMARY KEY CHECK (id % {k} = {i}), area TEXT NOT NULL, amount INTEGER NOT NULL);\n" for i, p in enumerate(parts))
    ref = "".join(f"INSERT INTO {p} SELECT * FROM {t}_all WHERE id % {k} = {i};\n" for i, p in enumerate(parts))
    ref += f"DROP TABLE {t}_all;\nCREATE VIEW {t}_all AS " + " UNION ALL ".join(f"SELECT * FROM {p}" for p in parts) + ";"
    return dict(
        title=f"Hash-partition the hot {v.one} table into {k} pieces",
        symptom=f"Every writer contends on {t}_all. {k} empty partitions exist, keyed by id modulo {k}, but nothing has been moved.",
        goal=f"Spread the rows of {t}_all over its hash partitions and keep the old name readable",
        ask=(f"Move every row of {t}_all into the partition that matches id % {k} ({', '.join(parts)}), drop the table {t}_all and create a view "
             f"{t}_all over all partitions."),
        schema=schema, ref=ref,
        visible=[("every partition has rows", f"for p in {parts!r}:\n    assert scalar('SELECT COUNT(*) FROM ' + p) > 0, p")],
        hidden=[("each partition holds exactly its own keys", f"o = orig()\nfor i, p in enumerate({parts!r}):\n    assert rows('SELECT * FROM %s ORDER BY id' % p) == o.execute('SELECT * FROM {t}_all WHERE id % {k} = ? ORDER BY id', (i,)).fetchall(), p"),
                ("the old name is now a view with all rows", f"assert '{t}_all' not in tables()\nassert sorted(rows('SELECT * FROM {t}_all')) == sorted(orig().execute('SELECT * FROM {t}_all').fetchall())")],
        hints=[f"Read the CHECK constraint of each partition of {t}.",
               "One INSERT ... SELECT ... WHERE id % k = n per partition, then replace the table with a UNION ALL view.",
               f"INSERT INTO {parts[0]} SELECT * FROM {t}_all WHERE id % {k} = 0; repeat for the rest, DROP TABLE {t}_all; CREATE VIEW {t}_all AS ... UNION ALL ..."],
        learn="redistribute rows into hash partitions",
        why="The modulus decides the partition, so each row has exactly one home.")


@sql_family("part-boundary", "partitioning")
def _f(v):
    t = f"{v.t}_range"
    edge = v.pick([1000, 5000, 10000])
    lo, hi = f"{t}_low", f"{t}_high"
    low = sorted(v.pick(range(1, edge), 5))
    high = sorted(v.pick(range(edge + 1, edge * 2), 5))
    a = low + [edge, high[0]]                    # the edge and one high key were routed to the low partition
    b = [low[0] + edge * 2] + high[1:]
    b[0] = low[-1] - 1 if low[-1] - 1 not in low else low[-1] - 2
    keys = a + b
    rows = lambda ks: [(k, v.num(1, 99)) for k in ks]
    ra, rb = rows(a), rows(b)
    ref = (f"INSERT INTO {hi} SELECT * FROM {lo} WHERE k >= {edge};\nDELETE FROM {lo} WHERE k >= {edge};\n"
           f"INSERT INTO {lo} SELECT * FROM {hi} WHERE k < {edge};\nDELETE FROM {hi} WHERE k < {edge};")
    return dict(
        title=f"{v.one.capitalize()} rows sit in the wrong range partition after a routing bug",
        symptom=f"{lo} must hold k < {edge} and {hi} k >= {edge}. A bug used <= and reversed some writes, so queries that prune to one partition miss rows.",
        goal=f"Put every row of {t} on the right side of the boundary {edge}",
        ask=f"Move rows between {lo} and {hi} until {lo} holds only k < {edge} and {hi} only k >= {edge}. Lose nothing and copy nothing twice.",
        schema=(f"CREATE TABLE {lo} (k INTEGER PRIMARY KEY, amount INTEGER NOT NULL);\n{rows_sql(lo, 'k, amount', ra)}\n"
                f"CREATE TABLE {hi} (k INTEGER PRIMARY KEY, amount INTEGER NOT NULL);\n{rows_sql(hi, 'k, amount', rb)}"),
        ref=ref,
        visible=[("the low partition holds only low keys", f"assert scalar('SELECT COUNT(*) FROM {lo} WHERE k >= {edge}') == 0")],
        hidden=[("the high partition holds only high keys", f"assert scalar('SELECT COUNT(*) FROM {hi} WHERE k < {edge}') == 0"),
                ("every row survived exactly once", f"assert sorted(rows('SELECT * FROM {lo}') + rows('SELECT * FROM {hi}')) == {sorted(ra + rb)!r}")],
        hints=[f"SELECT MAX(k) FROM {lo}; SELECT MIN(k) FROM {hi}: compare both with {edge}.",
               "Move in both directions: insert into the right partition, then delete from the wrong one with the same condition. The boundary belongs to the high side.",
               f"INSERT INTO {hi} SELECT * FROM {lo} WHERE k >= {edge}; DELETE FROM {lo} WHERE k >= {edge}; and the mirror image."],
        learn="repair rows that violate a range partition boundary",
        why="Pruning trusts the boundary, so a misplaced row is invisible to queries.")

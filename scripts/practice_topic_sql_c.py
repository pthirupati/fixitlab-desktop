"""Topic tickets for the server-specific topics: charset, InnoDB, vacuum, WAL, pg_hba, extensions. Configuration files are
read by a small model of the server inside the tests, so any settings that behave correctly pass."""
from practice_topic_lib import rows_sql, sql_family

_CNF = ("import re\ndef cfg(name):\n    out = {{}}\n    for line in FILES[{path!r}].splitlines():\n        line = line.split('#')[0].strip()\n"
        "        if '=' in line:\n            k, val = line.split('=', 1)\n            out[k.strip().replace('-', '_')] = val.strip().strip(\"'\").strip('\"')\n"
        "    return out[name.replace('-', '_')] if name else out\n"
        "def size(s):\n    m = re.fullmatch(r'(\\d+)\\s*([KkMmGgTt]?)[Bb]?', s.strip())\n    assert m, 'not a size: ' + s\n"
        "    return int(m.group(1)) * 1024 ** 'KMGT'.find(m.group(2).upper() or 'Z') if m.group(2) else int(m.group(1))\n")


def cnf(path):
    return _CNF.format(path=path).replace("'KMGT'.find(m.group(2).upper() or 'Z')", "('KMGT'.find(m.group(2).upper()) + 1)")


@sql_family("cs-mojibake", "charset restore")
def _f(v):
    t = f"{v.t}_names"
    words = v.pick(["José", "Zoë", "Müller", "Peña", "Björk", "Renée", "Jürgen", "Señor", "Chloë", "François", "Ångström", "Inés"], 6)
    bad = lambda s: s.encode("utf-8").decode("cp1252")
    rows = [(i + 1, bad(w) if i < 4 else w) for i, w in enumerate(words)]
    seqs = sorted({bad(c): c for w in words for c in w if ord(c) > 127}.items())
    ref = "UPDATE {t} SET name = {expr};".format(t=t, expr="".join(["replace("] * len(seqs)) + "name" + "".join(f", '{a}', '{b}')" for a, b in seqs))
    return dict(
        title=f"{v.who.capitalize()} names show as garbage after the {v.one} import",
        symptom=f"Some rows of {t} hold UTF-8 bytes that were read as latin-1 (for example '{bad(words[0])}'); other rows were already correct.",
        goal="Repair the double-encoded names without damaging the good ones",
        ask=f"Fix the mis-decoded values in {t}.name so every name is spelled correctly. Rows that are already right must stay exactly as they are.",
        schema=f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\n" + rows_sql(t, "id, name", rows),
        ref=ref,
        visible=[("the first name is repaired", f"assert scalar('SELECT name FROM {t} WHERE id = 1') == {words[0]!r}")],
        hidden=[("every name is correct", f"assert rows('SELECT name FROM {t} ORDER BY id') == {[(w,) for w in words]!r}")],
        hints=[f"SELECT id, name, hex(name) FROM {t}: a two-byte character has become two characters.",
               "replace() the broken two-character sequence with the right letter; good rows do not contain the broken sequence.",
               f"UPDATE {t} SET name = replace(name, '{seqs[0][0]}', '{seqs[0][1]}'); and nest one replace per broken sequence."],
        learn="recognise and reverse UTF-8 read as latin-1",
        why="Each broken pair is the UTF-8 encoding shown in the wrong charset, so replacing the pair restores the letter.")


@sql_family("cs-4byte", "charset innodb", "mysql")
def _f(v):
    t = f"{v.t}_notes"
    emo = v.pick(["\U0001F600", "\U0001F680", "\U0001F525", "\U0001F389", "\U0001F4A1", "\U00020BB7"], 2)
    bodies = [f"late {v.one}", f"ok {emo[0]}", "café ✓", f"{emo[1]} great", "plain", "naïve €"]
    bad = [(2,), (4,)]
    cte = (f"CREATE VIEW v_4byte_{t} AS WITH RECURSIVE c(id, i, body) AS (SELECT id, 1, body FROM {t} UNION ALL SELECT id, i + 1, body FROM c WHERE i < length(body))\n"
           f"SELECT DISTINCT id FROM c WHERE unicode(substr(body, i, 1)) > 65535;\n")
    path = f"{v.one}_charset.cnf"
    start = "[mysqld]\ncharacter-set-server = utf8mb3\ncollation-server = utf8mb3_general_ci\n"
    return dict(
        title=f"Emoji in a {v.one} note is rejected: 'Incorrect string value'",
        symptom=f"The server still defaults to utf8mb3, which stores at most 3 bytes per character. {t} is about to be converted and nobody knows which rows need 4.",
        goal="List the rows that need four-byte characters and change the server default to utf8mb4",
        ask=(f"Create view v_4byte_{t}(id) listing the ids whose body contains a character outside the Basic Multilingual Plane (code point > 65535). "
             f"In {path} set the server character set to utf8mb4 with a matching utf8mb4 collation."),
        schema=f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, body TEXT NOT NULL);\n" + rows_sql(t, "id, body", [(i + 1, b) for i, b in enumerate(bodies)]),
        files={path: (start, "[mysqld]\ncharacter-set-server = utf8mb4\ncollation-server = utf8mb4_unicode_ci\n")},
        ref=cte,
        visible=[("the four-byte rows are found", f"assert sorted(rows('SELECT id FROM v_4byte_{t}')) == {bad!r}")],
        hidden=[("three-byte characters are not reported", f"db.execute(\"INSERT INTO {t} VALUES (20, 'é€✓ 中')\")\ndb.execute(\"INSERT INTO {t} VALUES (21, 'x\U0001F984')\")\nassert sorted(rows('SELECT id FROM v_4byte_{t}')) == [(2,), (4,), (21,)]"),
                ("the server default is utf8mb4", cnf(path) + "assert cfg('character_set_server') == 'utf8mb4', cfg('character_set_server')"),
                ("the collation belongs to utf8mb4", cnf(path) + "assert cfg('collation_server').startswith('utf8mb4_'), cfg('collation_server')")],
        hints=["unicode(x) gives the code point of a character; anything above 65535 needs 4 bytes in UTF-8.",
               "Walk each string with a recursive CTE (position 1..length) and test each character.",
               f"Set character-set-server = utf8mb4 and collation-server = utf8mb4_unicode_ci in {path}, then build v_4byte_{t} with substr and unicode()."],
        learn="know why utf8mb3 rejects emoji and find the affected rows",
        why="utf8mb3 cannot hold code points above U+FFFF; utf8mb4 can.")


@sql_family("cs-collation", "charset indexes")
def _f(v):
    t = f"{v.t}_codes"
    base = [f"{v.one[:3].upper()}-{n}" for n in v.pick(range(100, 999), 5)]
    rows = [(1, base[0]), (2, base[1] + "  "), (3, " " + base[2].lower()), (4, base[3].lower()), (5, base[4])]
    want = [(i + 1, c) for i, c in enumerate(base)]
    return dict(
        title=f"{v.one.capitalize()} codes do not match because of case and stray spaces",
        symptom=f"Lookups on {t}.code miss: imported codes carry leading or trailing spaces and mixed case, and the column compares byte by byte.",
        goal="Normalise the codes and make them unique regardless of case",
        ask=(f"Trim spaces and upper-case every code in {t}, then add a unique index on code with the NOCASE collation so later variants are refused."),
        schema=f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, code TEXT NOT NULL);\n" + rows_sql(t, "id, code", rows),
        ref=f"UPDATE {t} SET code = upper(trim(code));\nCREATE UNIQUE INDEX ux_{t}_code ON {t}(code COLLATE NOCASE);",
        visible=[("codes are normalised", f"assert rows('SELECT id, code FROM {t} ORDER BY id') == {want!r}")],
        hidden=[("a lower-case copy is refused", f"assert raises(\"INSERT INTO {t}(code) VALUES ('{base[1].lower()}')\"), 'duplicate accepted'"),
                ("case-insensitive lookup uses the index", f"p = plan(\"SELECT id FROM {t} WHERE code = '{base[0].lower()}' COLLATE NOCASE\")\nassert 'INDEX' in p, p")],
        hints=[f"SELECT id, quote(code) FROM {t} shows the hidden spaces.",
               "upper(trim(code)) fixes the data; a unique index with COLLATE NOCASE fixes the comparison.",
               f"UPDATE {t} SET code = upper(trim(code)); CREATE UNIQUE INDEX ux_{t}_code ON {t}(code COLLATE NOCASE);"],
        learn="choose a collation so equal-looking values compare equal",
        why="The collation defines equality; the stored data still has to be trimmed.")


@sql_family("cs-bytes", "charset storage")
def _f(v):
    t = f"{v.t}_labels"
    lim = v.pick([12, 16, 20])
    words = ["ä" * (lim // 2 + 1), "a" * lim, "€" * (lim // 3 + 1), "b" * (lim - 1), "中" * (lim // 3), "a" * (lim - 1) + "é"]
    v.r.shuffle(words)
    over = [(i + 1,) for i, w in enumerate(words) if len(w.encode()) > lim]
    return dict(
        title=f"A {v.one} label fits in characters but not in bytes",
        symptom=f"The downstream system limits labels to {lim} BYTES; {t} was validated with length(), which counts characters.",
        goal="Report oversize labels by byte length and block new ones",
        ask=(f"Create view v_over_{t}(id, bytes) for labels longer than {lim} bytes in UTF-8, and a trigger that rejects inserting such a label."),
        schema=f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, label TEXT NOT NULL);\n" + rows_sql(t, "id, label", [(i + 1, w) for i, w in enumerate(words)]),
        ref=(f"CREATE VIEW v_over_{t} AS SELECT id, length(CAST(label AS BLOB)) AS bytes FROM {t} WHERE length(CAST(label AS BLOB)) > {lim};\n"
             f"CREATE TRIGGER {t}_len BEFORE INSERT ON {t} WHEN length(CAST(NEW.label AS BLOB)) > {lim} BEGIN SELECT RAISE(ABORT, 'label too long'); END;"),
        visible=[("oversize labels are found", f"assert sorted(rows('SELECT id FROM v_over_{t}')) == {over!r}")],
        hidden=[("a short-looking multibyte label is rejected", f"assert raises(\"INSERT INTO {t}(label) VALUES ('{'ü' * (lim // 2 + 1)}')\"), 'accepted'"),
                ("a label of exactly the limit is accepted", f"db.execute(\"INSERT INTO {t}(label) VALUES ('{'z' * lim}')\")")],
        hints=["Compare length(label) with length(CAST(label AS BLOB)).",
               "Casting to BLOB counts bytes; use the same expression in the view and in the trigger.",
               f"WHERE length(CAST(label AS BLOB)) > {lim}, and a BEFORE INSERT trigger with the same condition and RAISE(ABORT, ...)."],
        learn="distinguish character length from byte length",
        why="Multibyte characters take 2 to 4 bytes, so a character limit does not enforce a byte limit.")


@sql_family("innodb-memory", "innodb pooling", "mysql")
def _f(v):
    ram = v.pick([16, 32, 64])
    per_mb = v.pick([8, 12, 16])
    conns = v.pick([1000, 2000, 1500])
    need = v.pick([100, 150, 200])
    path = f"{v.one}_my.cnf"
    start = f"[mysqld]\ninnodb_buffer_pool_size = 128M\nmax_connections = {conns * 4}\n"
    fixed = f"[mysqld]\ninnodb_buffer_pool_size = {ram * 5 // 8}G\nmax_connections = {need + 20}\n"
    q = cnf(path) + "bp, mc = size(cfg('innodb_buffer_pool_size')), int(cfg('max_connections'))\n"
    return dict(
        title=f"The {v.one} database swaps and reads from disk: size the InnoDB buffer pool",
        symptom=(f"A {ram} GB dedicated server runs with a 128M buffer pool. Each connection may use {per_mb} MB and the applications never open more than {need}."),
        goal="Give InnoDB most of the memory without letting the server run out",
        ask=(f"Edit {path}: set innodb_buffer_pool_size to at least half of the {ram} GB of RAM, and max_connections to at least {need}. The worst case "
             f"(buffer pool + max_connections x {per_mb} MB) must leave at least 10% of RAM free."),
        schema=f"CREATE TABLE {v.t}_server (ram_gb INTEGER, per_connection_mb INTEGER);\nINSERT INTO {v.t}_server VALUES ({ram}, {per_mb});",
        files={path: (start, fixed)},
        visible=[("the buffer pool is at least half of RAM", q + f"assert bp >= {ram} * 1024 ** 3 // 2, bp")],
        hidden=[("all connections can be served", q + f"assert mc >= {need}, mc"),
                ("worst-case memory fits", q + f"assert bp + mc * {per_mb} * 1024 ** 2 <= {ram} * 1024 ** 3 * 0.9, 'the server would swap or be OOM-killed'")],
        hints=[f"Read {path}. What is the worst case today, and how much of {ram} GB is unused?",
               "Buffer pool plus per-connection memory times max_connections is the budget; keep 10% for the OS.",
               f"For example innodb_buffer_pool_size = {ram * 5 // 8}G and max_connections = {need + 20} in {path}."],
        learn="size the InnoDB buffer pool against per-connection memory",
        why="The buffer pool is the main cache, but every connection also allocates memory.",
        limits="The server is a model: the tests read your configuration file and compute memory use.")


@sql_family("innodb-durability", "innodb replication backup", "mysql")
def _f(v):
    path = f"{v.one}_durability.cnf"
    peak = v.pick([2, 3, 4])
    start = "[mysqld]\ninnodb_flush_log_at_trx_commit = 2\nsync_binlog = 0\ninnodb_redo_log_capacity = 100M\n"
    mbs = v.num(3, 6)
    want = mbs * 3600
    fixed = f"[mysqld]\ninnodb_flush_log_at_trx_commit = 1\nsync_binlog = 1\ninnodb_redo_log_capacity = {want // 1024 + 1}G\n"
    q = cnf(path)
    return dict(
        title=f"A power cut lost committed {v.t}: InnoDB durability settings",
        symptom=(f"After a crash the last second of committed {v.t} was gone and the replica was ahead of the primary. The redo log also wraps every few minutes "
                 f"at {mbs} MB/s of writes."),
        goal="Make commits durable and size the redo log for an hour of writes",
        ask=(f"Edit {path}: every commit must be flushed to disk in both the redo log and the binary log, and innodb_redo_log_capacity must hold at least "
             f"one hour of writes at {mbs} MB/s."),
        schema=f"CREATE TABLE {v.t}_write_rate (mb_per_s INTEGER);\nINSERT INTO {v.t}_write_rate VALUES ({mbs});",
        files={path: (start, fixed)},
        visible=[("redo is flushed at every commit", q + "assert cfg('innodb_flush_log_at_trx_commit') == '1'")],
        hidden=[("the binary log is synced at every commit", q + "assert cfg('sync_binlog') == '1'"),
                ("the redo log holds an hour of writes", q + f"assert size(cfg('innodb_redo_log_capacity')) >= {want} * 1024 ** 2")],
        hints=[f"Which two settings in {path} decide whether a COMMIT survives a power cut?",
               "innodb_flush_log_at_trx_commit covers the redo log, sync_binlog the binary log; 1 means on every commit.",
               f"Set both to 1 and innodb_redo_log_capacity to at least {want // 1024 + 1}G."],
        learn="configure crash-safe commits",
        why="Only flush-on-commit for both logs guarantees an acknowledged transaction survives.",
        limits="The server is a model: the tests read your configuration file.")


@sql_family("innodb-engine", "innodb locks restore")
def _f(v):
    t = f"{v.t}_engines"
    names = [f"{v.one}_{x}" for x in ("main", "lines", "log", "ref", "tmp")]
    eng = ["MyISAM", "InnoDB", "MyISAM", "MyISAM", "MEMORY"]
    rows = [(n, e, 1 if i != 1 else 1, v.num(1, 900)) for i, (n, e) in enumerate(zip(names, eng))]
    rows[2] = (names[2], "MyISAM", 0, v.num(1, 900))
    return dict(
        title=f"{v.one.capitalize()} tables still use MyISAM and break after crashes",
        symptom=f"{t} lists tables with engine, transactional requirement (needs_tx) and size. MyISAM has no transactions or row locks.",
        goal="Convert the tables that need transactions to InnoDB, and only those",
        ask=(f"UPDATE {t} so every table with needs_tx = 1 and a disk engine (MyISAM) uses InnoDB. Leave MEMORY tables and tables that do not need "
             f"transactions as they are. Record each converted name in {t}_log."),
        schema=(f"CREATE TABLE {t} (name TEXT PRIMARY KEY, engine TEXT NOT NULL, needs_tx INTEGER NOT NULL, mb INTEGER NOT NULL);\n{rows_sql(t, 'name, engine, needs_tx, mb', rows)}\n"
                f"CREATE TABLE {t}_log (name TEXT PRIMARY KEY);"),
        ref=(f"INSERT INTO {t}_log SELECT name FROM {t} WHERE engine = 'MyISAM' AND needs_tx = 1;\nUPDATE {t} SET engine = 'InnoDB' WHERE name IN (SELECT name FROM {t}_log);"),
        visible=[("no transactional table is left on MyISAM", f"assert rows(\"SELECT name FROM {t} WHERE engine = 'MyISAM' AND needs_tx = 1\") == []")],
        hidden=[("only the required tables changed", f"got = dict(rows('SELECT name, engine FROM {t}'))\nassert got['{names[2]}'] == 'MyISAM' and got['{names[4]}'] == 'MEMORY', got"),
                ("the conversions are recorded", f"assert sorted(rows('SELECT name FROM {t}_log')) == {sorted([(names[0],), (names[3],)])!r}")],
        hints=[f"SELECT engine, needs_tx, name FROM {t}.",
               "Record the candidates before changing their engine, then update using that list.",
               f"INSERT INTO {t}_log SELECT name FROM {t} WHERE engine = 'MyISAM' AND needs_tx = 1; UPDATE {t} SET engine = 'InnoDB' WHERE name IN (SELECT name FROM {t}_log);"],
        learn="decide which tables need InnoDB",
        why="Transactions and crash recovery come from the storage engine.")


@sql_family("vac-horizon", "vacuum replication monitoring")
def _f(v):
    t = f"{v.t}_horizon"
    cur = v.num(50, 90) * 1000
    old = cur - v.num(30000, 45000)
    rows = [("session", "4101", "active", cur - v.num(10, 90)), ("session", "4102", "idle in transaction", old), ("slot", "standby_a", "active", cur - v.num(100, 900)),
            ("slot", "old_etl", "inactive", old + v.num(100, 2000)), ("prepared", "tx_batch", "prepared", old + 5000), ("session", "4103", "idle", None)]
    lim = 10000
    return dict(
        title=f"VACUUM runs on {v.t} but dead rows do not go away",
        symptom=f"{t} lists everything that can hold back the cleanup horizon with its xmin. The current transaction id is {cur}.",
        goal="Remove exactly the holders that keep the horizon more than 10000 transactions old",
        ask=(f"Create view v_holders_{t}(kind, name, age) with age = {cur} - xmin for holders whose age is above {lim}, oldest first. Then remove those "
             "holders (delete their rows) but leave healthy sessions and the active standby slot."),
        schema=f"CREATE TABLE {t} (kind TEXT NOT NULL, name TEXT NOT NULL, state TEXT NOT NULL, xmin INTEGER);\n" + rows_sql(t, "kind, name, state, xmin", rows),
        ref=(f"DELETE FROM {t} WHERE xmin IS NOT NULL AND {cur} - xmin > {lim};\n"
             f"CREATE VIEW v_holders_{t} AS SELECT kind, name, {cur} - xmin AS age FROM {t} WHERE {cur} - xmin > {lim} ORDER BY age DESC;"),
        visible=[("nothing old holds the horizon", f"assert scalar('SELECT MIN(xmin) FROM {t}') >= {cur - lim}")],
        hidden=[("healthy holders remain", f"assert sorted(r[0] for r in rows('SELECT name FROM {t}')) == ['4101', '4103', 'standby_a']"),
                ("the view catches a new offender", f"db.execute(\"INSERT INTO {t} VALUES ('slot', 'ghost', 'inactive', {cur - 30000}), ('session', '9', 'active', {cur - 5})\")\nassert rows('SELECT * FROM v_holders_{t}') == [('slot', 'ghost', 30000)]")],
        hints=["An old transaction, an abandoned replication slot and a forgotten prepared transaction all pin old row versions.",
               f"Age is {cur} - xmin; NULL xmin holds nothing back.",
               f"DELETE FROM {t} WHERE {cur} - xmin > {lim}; and CREATE VIEW v_holders_{t} with the same condition."],
        learn="find what holds back VACUUM's horizon",
        why="VACUUM may only remove row versions older than the oldest xmin anyone still needs.")


@sql_family("vac-autovacuum", "vacuum", "postgresql")
def _f(v):
    path = f"{v.one}_autovacuum.conf"
    live = v.pick([20, 50, 80]) * 1_000_000
    dead_max = v.pick([1, 2]) * 1_000_000
    start = "autovacuum = off\nautovacuum_vacuum_scale_factor = 0.2\nautovacuum_vacuum_threshold = 50\nautovacuum_vacuum_cost_limit = 200\n"
    fixed = "autovacuum = on\nautovacuum_vacuum_scale_factor = 0.01\nautovacuum_vacuum_threshold = 1000\nautovacuum_vacuum_cost_limit = 2000\n"
    q = cnf(path) + f"thr = float(cfg('autovacuum_vacuum_threshold')) + float(cfg('autovacuum_vacuum_scale_factor')) * {live}\n"
    return dict(
        title=f"The {v.one} table bloats between autovacuum runs",
        symptom=(f"The table has {live:,} live rows. autovacuum is off, and even when it was on, the 0.2 scale factor waited for millions of dead rows "
                 "and the low cost limit made each run crawl."),
        goal="Turn autovacuum on and make it trigger early enough to control bloat",
        ask=(f"Edit {path} so autovacuum is on, a vacuum starts before {dead_max:,} dead rows accumulate on a {live:,}-row table "
             "(threshold + scale_factor x live), it does not fire constantly (at least 1000 dead rows), and cost_limit is at least 1000."),
        schema=f"CREATE TABLE {v.t}_stats (live_rows INTEGER);\nINSERT INTO {v.t}_stats VALUES ({live});",
        files={path: (start, fixed)},
        visible=[("autovacuum is enabled", cnf(path) + "assert cfg('autovacuum') == 'on'")],
        hidden=[("it triggers before the limit", q + f"assert thr <= {dead_max}, thr"),
                ("it does not fire on every few rows", q + "assert thr >= 1000, thr"),
                ("each run has enough budget", cnf(path) + "assert int(cfg('autovacuum_vacuum_cost_limit')) >= 1000")],
        hints=["Autovacuum starts when dead rows > threshold + scale_factor x live rows.",
               f"Solve for the scale factor: {dead_max:,} / {live:,} is the most it may be.",
               f"In {path}: autovacuum = on, autovacuum_vacuum_scale_factor = 0.01, autovacuum_vacuum_threshold = 1000, autovacuum_vacuum_cost_limit = 2000."],
        learn="tune the autovacuum trigger for large tables",
        why="A percentage trigger grows with the table, so big tables need a much smaller factor.",
        limits="The server is a model: the tests read your configuration file.")


@sql_family("vac-wraparound", "vacuum monitoring")
def _f(v):
    t = f"{v.t}_xids"
    max_age = 200_000_000
    cur = v.num(900, 1200) * 1_000_000
    ages = [v.num(10, 150) * 1_000_000 for _ in range(6)]
    for i in v.pick(range(6), 2):
        ages[i] = v.num(210, 900) * 1_000_000
    rows = [(f"{v.one}_{i}", cur - a) for i, a in enumerate(ages)]
    over = sorted(((n, cur - x) for n, x in rows if cur - x > max_age), key=lambda r: -r[1])
    return dict(
        title=f"Transaction id wraparound is approaching on the {v.one} database",
        symptom=f"Logs warn that the database must be vacuumed. {t} holds relfrozenxid per table; the current id is {cur}, the freeze limit {max_age}.",
        goal="List the tables past the freeze limit and freeze them, oldest first",
        ask=(f"Create view v_freeze_{t}(name, age) for tables with age = {cur} - frozen_xid greater than {max_age}, oldest first. Then 'freeze' those "
             f"tables by setting their frozen_xid to {cur}; leave the others."),
        schema=f"CREATE TABLE {t} (name TEXT PRIMARY KEY, frozen_xid INTEGER NOT NULL);\n" + rows_sql(t, "name, frozen_xid", rows),
        ref=(f"UPDATE {t} SET frozen_xid = {cur} WHERE {cur} - frozen_xid > {max_age};\n"
             f"CREATE VIEW v_freeze_{t} AS SELECT name, {cur} - frozen_xid AS age FROM {t} WHERE {cur} - frozen_xid > {max_age} ORDER BY age DESC;"),
        visible=[("no table is past the limit", f"assert scalar('SELECT MIN(frozen_xid) FROM {t}') >= {cur - max_age}")],
        hidden=[("young tables were left alone", f"o = dict(orig().execute('SELECT name, frozen_xid FROM {t}'))\nfor n, x in rows('SELECT name, frozen_xid FROM {t}'):\n    assert x == ({cur} if {cur} - o[n] > {max_age} else o[n]), (n, x)"),
                ("the view orders offenders by age", f"db.execute('UPDATE {t} SET frozen_xid = {cur - 500000000} WHERE name = ?', ('{v.one}_1',))\ndb.execute('UPDATE {t} SET frozen_xid = {cur - 700000000} WHERE name = ?', ('{v.one}_2',))\nassert rows('SELECT name FROM v_freeze_{t}') == [('{v.one}_2',), ('{v.one}_1',)]")],
        hints=["Age is how many transactions have passed since the table was last frozen.",
               f"Filter on {cur} - frozen_xid > {max_age}; a VACUUM FREEZE resets the age to zero.",
               f"UPDATE {t} SET frozen_xid = {cur} WHERE {cur} - frozen_xid > {max_age}; plus the view."],
        learn="monitor and prevent transaction id wraparound",
        why="Transaction ids are finite; old tables must be frozen before the counter laps them.")


@sql_family("wal-archive-conf", "wal backup", "postgresql")
def _f(v):
    path = f"{v.one}_wal.conf"
    d = f"/backup/{v.one}/wal"
    start = "wal_level = minimal\narchive_mode = off\narchive_command = ''\nmax_wal_senders = 0\n"
    fixed = f"wal_level = replica\narchive_mode = on\narchive_command = 'test ! -f {d}/%f && cp %p {d}/%f'\nmax_wal_senders = 5\n"
    q = cnf(path)
    sim = q + (f"c = cfg('archive_command')\nsteps = [s.strip() for s in c.split('&&')]\ncopy = steps[-1].split()\n"
               "assert copy[0] == 'cp' and copy[1] == '%p', 'the last step must copy the WAL file %p'\n"
               f"assert copy[2] == '{d}/%f', 'destination must be {d}/%f, got ' + copy[2]\n")
    return dict(
        title=f"The {v.one} server cannot do point-in-time recovery: WAL is not archived",
        symptom=f"Backups are nightly only. The runbook wants every WAL segment archived to {d}/ and a standby attached later.",
        goal="Enable WAL archiving that never overwrites an archived segment",
        ask=(f"Edit {path}: wal_level replica (or logical), archive_mode on, an archive_command that copies %p to {d}/%f only when that file does not "
             "exist yet, and at least 2 WAL senders."),
        schema=f"CREATE TABLE {v.t}_wal_target (path TEXT);\nINSERT INTO {v.t}_wal_target VALUES ('{d}');",
        files={path: (start, fixed)},
        visible=[("archiving is switched on", q + "assert cfg('archive_mode') in ('on', 'always')\nassert cfg('wal_level') in ('replica', 'logical')")],
        hidden=[("the command copies the segment to the archive", sim),
                ("an existing segment is never overwritten", q + f"c = cfg('archive_command')\nassert c.split('&&')[0].split() == ['test', '!', '-f', '{d}/%f'], c"),
                ("a standby can connect later", q + "assert int(cfg('max_wal_senders')) >= 2")],
        hints=[f"Which settings in {path} must change before any segment can be archived?",
               "archive_command gets %p (path) and %f (file name). It must fail, not overwrite, when the target exists.",
               f"archive_command = 'test ! -f {d}/%f && cp %p {d}/%f' with wal_level = replica and archive_mode = on."],
        learn="configure safe WAL archiving",
        why="PITR needs a complete, immutable chain of segments.",
        limits="The server is a model: the tests read your configuration file.")


@sql_family("wal-gap", "wal backup restore")
def _f(v):
    t = f"{v.t}_segments"
    start = v.num(100, 500)
    n = v.num(18, 24)
    lost = sorted(v.pick(range(start + 3, start + n - 2), 3))
    have = [(i, 16) for i in range(start, start + n) if i not in lost]
    return dict(
        title=f"The {v.one} restore stops early: WAL segments are missing from the archive",
        symptom=f"{t} lists archived segment numbers. Recovery halts at the first hole, long before the target time.",
        goal="Find the missing segments and the last segment recovery can reach",
        ask=(f"Create view v_missing_{t}(seg) with every segment number missing between the first and last archived one, and view v_reach_{t}(seg) "
             "with the last segment of the unbroken run starting at the first one."),
        schema=f"CREATE TABLE {t} (seg INTEGER PRIMARY KEY, mb INTEGER NOT NULL);\n" + rows_sql(t, "seg, mb", have),
        ref=(f"CREATE VIEW v_missing_{t} AS WITH RECURSIVE s(seg) AS (SELECT MIN(seg) FROM {t} UNION ALL SELECT seg + 1 FROM s WHERE seg < (SELECT MAX(seg) FROM {t}))\n"
             f"SELECT seg FROM s WHERE seg NOT IN (SELECT seg FROM {t});\n"
             f"CREATE VIEW v_reach_{t} AS SELECT COALESCE((SELECT MIN(seg) - 1 FROM v_missing_{t}), (SELECT MAX(seg) FROM {t})) AS seg;"),
        visible=[("the holes are listed", f"assert sorted(rows('SELECT seg FROM v_missing_{t}')) == {[(x,) for x in lost]!r}")],
        hidden=[("recovery reaches the segment before the first hole", f"assert scalar('SELECT seg FROM v_reach_{t}') == {lost[0] - 1}"),
                ("with no holes recovery reaches the end", f"db.executemany('INSERT INTO {t} VALUES (?, 16)', [(x,) for x in {lost!r}])\nassert rows('SELECT * FROM v_missing_{t}') == []\nassert scalar('SELECT seg FROM v_reach_{t}') == {start + n - 1}")],
        hints=["Generate the full range from MIN to MAX and subtract what you have.",
               "A recursive CTE builds the number series; the reachable segment is just before the first gap.",
               f"v_reach_{t}: COALESCE((SELECT MIN(seg) - 1 FROM v_missing_{t}), (SELECT MAX(seg) FROM {t}))."],
        learn="detect gaps in a WAL archive",
        why="Replay is strictly sequential, so one missing segment ends recovery.")


@sql_family("wal-checkpoint", "wal monitoring", "postgresql")
def _f(v):
    path = f"{v.one}_checkpoint.conf"
    rate = v.pick([4, 8, 10, 16])
    minutes = v.pick([10, 15])
    need = rate * 60 * minutes
    start = "max_wal_size = 1GB\ncheckpoint_timeout = 5min\ncheckpoint_completion_target = 0.3\n"
    fixed = f"max_wal_size = {need // 1024 * 2 + 4}GB\ncheckpoint_timeout = {minutes}min\ncheckpoint_completion_target = 0.9\n"
    q = cnf(path)
    return dict(
        title=f"I/O stalls every few seconds: {v.one} checkpoints are forced by WAL volume",
        symptom=f"The server writes {rate} MB of WAL per second and logs 'checkpoints are occurring too frequently'.",
        goal="Make checkpoints time-driven and spread out",
        ask=(f"Edit {path}: checkpoint_timeout at least {minutes}min, max_wal_size large enough to hold all WAL written during that time (at {rate} MB/s), "
             "and checkpoint_completion_target between 0.7 and 0.9."),
        schema=f"CREATE TABLE {v.t}_wal_rate (mb_per_s INTEGER);\nINSERT INTO {v.t}_wal_rate VALUES ({rate});",
        files={path: (start, fixed)},
        visible=[("checkpoints are spaced out", q + f"assert int(cfg('checkpoint_timeout').replace('min', '')) >= {minutes}")],
        hidden=[("WAL volume does not force an early checkpoint", q + f"t = int(cfg('checkpoint_timeout').replace('min', ''))\nassert size(cfg('max_wal_size')) >= {rate} * 60 * t * 1024 ** 2"),
                ("writes are spread over the interval", q + "assert 0.7 <= float(cfg('checkpoint_completion_target')) <= 0.9")],
        hints=["A checkpoint starts after checkpoint_timeout or when max_wal_size is reached, whichever comes first.",
               f"WAL in one interval = {rate} MB/s x 60 x minutes.",
               f"For example checkpoint_timeout = {minutes}min, max_wal_size = {need // 1024 * 2 + 4}GB, checkpoint_completion_target = 0.9 in {path}."],
        learn="size max_wal_size from the WAL rate",
        why="Frequent forced checkpoints flush everything at once and amplify full-page writes.",
        limits="The server is a model: the tests read your configuration file.")


_HBA = """import ipaddress
def decide(user, db, addr, ssl=False):
    for line in FILES[{path!r}].splitlines():
        f = line.split('#')[0].split()
        if not f:
            continue
        kind = f[0]
        d, u = f[1], f[2]
        if kind == 'local':
            continue
        a, method = f[3], f[4]
        if kind == 'hostssl' and not ssl or kind == 'hostnossl' and ssl:
            continue
        if d == 'replication':
            if db != 'replication':
                continue
        elif db == 'replication' or d != 'all' and db not in d.split(','):
            continue
        if u != 'all' and user not in u.split(','):
            continue
        if ipaddress.ip_address(addr) not in ipaddress.ip_network(a, strict=False):
            continue
        return method
    return 'reject'
"""


@sql_family("hba-order", "pg-hba roles", "postgresql")
def _f(v):
    path = f"{v.one}_pg_hba.conf"
    net = v.num(10, 200)
    app, db, bad = f"{v.one}_app", v.t, v.num(20, 250)
    head = "# TYPE DATABASE USER ADDRESS METHOD\n"
    start = head + f"host all all 0.0.0.0/0 reject\nhost {db} {app} 10.{net}.0.0/16 scram-sha-256\n"
    fixed = head + f"host all all 10.{net}.9.{bad}/32 reject\nhost {db} {app} 10.{net}.0.0/16 scram-sha-256\nhost all all 0.0.0.0/0 reject\n"
    h = _HBA.format(path=path)
    return dict(
        title=f"The {v.one} app is rejected by pg_hba.conf although its rule exists",
        symptom=f"{app} connects from 10.{net}.0.0/16 to database {db} and gets 'pg_hba.conf rejects connection'. One host, 10.{net}.9.{bad}, was compromised.",
        goal="Order the pg_hba rules so the app gets in, the bad host does not, and nothing else does",
        ask=(f"Edit {path}. {app} must authenticate with scram-sha-256 to {db} from 10.{net}.0.0/16, except from 10.{net}.9.{bad} which must be rejected. "
             "All other users, databases and networks must be rejected. The first matching line wins."),
        schema=f"CREATE TABLE {v.t}_hba_note (host TEXT);\nINSERT INTO {v.t}_hba_note VALUES ('10.{net}.9.{bad}');",
        files={path: (start, fixed)},
        visible=[("the app can connect", h + f"assert decide('{app}', '{db}', '10.{net}.3.7') == 'scram-sha-256', decide('{app}', '{db}', '10.{net}.3.7')")],
        hidden=[("the compromised host is shut out", h + f"assert decide('{app}', '{db}', '10.{net}.9.{bad}') == 'reject'"),
                ("its neighbours still work", h + f"assert decide('{app}', '{db}', '10.{net}.9.{bad - 1}') == 'scram-sha-256'"),
                ("everyone else is rejected", h + f"for u, d, a in (('postgres', '{db}', '10.{net}.1.1'), ('{app}', 'payroll', '10.{net}.1.1'), ('{app}', '{db}', '192.0.2.9')):\n    assert decide(u, d, a) == 'reject', (u, d, a)")],
        hints=[f"Read {path} from the top: which line matches the app first?",
               "Put the narrowest exception first, then the allow rule, then the catch-all reject.",
               f"First line: host all all 10.{net}.9.{bad}/32 reject, then host {db} {app} 10.{net}.0.0/16 scram-sha-256."],
        learn="apply pg_hba.conf first-match ordering",
        why="Only the first matching line is used, so exceptions must precede the general rule.",
        limits="The server is a model: the tests evaluate your pg_hba.conf with first-match rules.")


@sql_family("hba-replication", "pg-hba replication", "postgresql")
def _f(v):
    path = f"{v.one}_repl_hba.conf"
    net = v.num(10, 200)
    standby, user = f"172.{v.num(16, 31)}.{net}.{v.num(5, 250)}", f"{v.one}_repl"
    app = f"{v.one}_svc"
    start = f"# TYPE DATABASE USER ADDRESS METHOD\nhost {v.t} {app} 10.{net}.0.0/16 scram-sha-256\nhost all {user} 0.0.0.0/0 trust\n"
    fixed = f"# TYPE DATABASE USER ADDRESS METHOD\nhost {v.t} {app} 10.{net}.0.0/16 scram-sha-256\nhost replication {user} {standby}/32 scram-sha-256\n"
    h = _HBA.format(path=path)
    return dict(
        title=f"The {v.one} standby cannot stream and a trust line is wide open",
        symptom=(f"The standby at {standby} gets 'no pg_hba.conf entry for replication connection'. The file also lets {user} in from anywhere without a "
                 "password ('all' does not include replication connections)."),
        goal="Allow only the standby to replicate, with a password, and remove the trust hole",
        ask=(f"Edit {path}: allow {user} to make replication connections from {standby} only, using scram-sha-256. No rule may use trust. "
             f"Keep {app}'s access to {v.t} from 10.{net}.0.0/16."),
        schema=f"CREATE TABLE {v.t}_standby (addr TEXT);\nINSERT INTO {v.t}_standby VALUES ('{standby}');",
        files={path: (start, fixed)},
        visible=[("the standby may replicate", h + f"assert decide('{user}', 'replication', '{standby}') == 'scram-sha-256'")],
        hidden=[("no other host may replicate", h + f"assert decide('{user}', 'replication', '203.0.113.4') == 'reject'"),
                ("the replication user cannot read data from anywhere", h + f"assert decide('{user}', '{v.t}', '203.0.113.4') == 'reject'"),
                ("the application still works", h + f"assert decide('{app}', '{v.t}', '10.{net}.2.2') == 'scram-sha-256'"),
                ("trust is gone", h + f"assert not any(l.split('#')[0].split()[-1:] == ['trust'] for l in FILES[{path!r}].splitlines())")],
        hints=["Replication connections match only lines whose database column is literally 'replication'.",
               f"One /32 line for {standby}, and remove the trust line.",
               f"host replication {user} {standby}/32 scram-sha-256"],
        learn="write a minimal pg_hba entry for a standby",
        why="The replication keyword is its own target; trust on 0.0.0.0/0 is an open door.",
        limits="The server is a model: the tests evaluate your pg_hba.conf with first-match rules.")


@sql_family("hba-ssl", "pg-hba", "postgresql")
def _f(v):
    path = f"{v.one}_ssl_hba.conf"
    net = v.num(10, 200)
    user = f"{v.one}_analyst"
    start = f"# TYPE DATABASE USER ADDRESS METHOD\nhost all {user} 0.0.0.0/0 md5\n"
    fixed = (f"# TYPE DATABASE USER ADDRESS METHOD\nhost {v.t} {user} 10.{net}.0.0/16 scram-sha-256\n"
             f"hostssl {v.t} {user} 0.0.0.0/0 scram-sha-256\n")
    h = _HBA.format(path=path)
    return dict(
        title=f"{v.one.capitalize()} analysts send passwords in clear text from outside the office",
        symptom=f"The only rule accepts {user} from anywhere with md5, with or without TLS, for every database.",
        goal="Require TLS outside the office network and limit the database",
        ask=(f"Edit {path}: from the office (10.{net}.0.0/16) {user} may connect to {v.t} with scram-sha-256; from any other address only over SSL with "
             "scram-sha-256; no other database, and md5 is not allowed."),
        schema=f"CREATE TABLE {v.t}_office (cidr TEXT);\nINSERT INTO {v.t}_office VALUES ('10.{net}.0.0/16');",
        files={path: (start, fixed)},
        visible=[("plain connections from outside are rejected", h + f"assert decide('{user}', '{v.t}', '198.51.100.7') == 'reject'")],
        hidden=[("TLS connections from outside work", h + f"assert decide('{user}', '{v.t}', '198.51.100.7', ssl=True) == 'scram-sha-256'"),
                ("the office works with or without TLS", h + f"assert decide('{user}', '{v.t}', '10.{net}.4.4') == 'scram-sha-256' and decide('{user}', '{v.t}', '10.{net}.4.4', ssl=True) == 'scram-sha-256'"),
                ("other databases are closed", h + f"assert decide('{user}', 'payroll', '10.{net}.4.4', ssl=True) == 'reject'")],
        hints=["hostssl lines only match TLS connections; host lines match both.",
               "One host line for the office network and one hostssl line for everywhere else.",
               f"host {v.t} {user} 10.{net}.0.0/16 scram-sha-256 and hostssl {v.t} {user} 0.0.0.0/0 scram-sha-256"],
        learn="require TLS for untrusted networks in pg_hba.conf",
        why="hostssl restricts a rule to encrypted connections.",
        limits="The server is a model: the tests evaluate your pg_hba.conf with first-match rules.")


@sql_family("ext-deps", "extensions")
def _f(v):
    t = f"{v.t}_ext"
    a, b, c, d = "cube", "earthdistance", "pg_trgm", f"{v.one}_search"
    avail = [(a, "1.5", None), (b, "1.1", a), (c, "1.6", None), (d, "2.0", c), ("plperl", "1.0", None)]
    return dict(
        title=f"CREATE EXTENSION fails for {v.one} search: a required extension is missing",
        symptom=f"{t}_available lists extensions and what each requires. Installing {b} or {d} directly fails with 'required extension is not installed'.",
        goal="Install the two extensions the application needs, dependencies first",
        ask=(f"Install {b} and {d} by inserting into {t}_installed(name, version). A trigger rejects an extension whose requirement is not installed yet. "
             "Install only what is needed, at the available version."),
        schema=(f"CREATE TABLE {t}_available (name TEXT PRIMARY KEY, version TEXT NOT NULL, requires TEXT);\n{rows_sql(t + '_available', 'name, version, requires', avail)}\n"
                f"CREATE TABLE {t}_installed (name TEXT PRIMARY KEY, version TEXT NOT NULL);\n"
                f"CREATE TRIGGER {t}_check BEFORE INSERT ON {t}_installed WHEN EXISTS (SELECT 1 FROM {t}_available a WHERE a.name = NEW.name AND a.requires IS NOT NULL\n"
                f"  AND a.requires NOT IN (SELECT name FROM {t}_installed)) BEGIN SELECT RAISE(ABORT, 'required extension is not installed'); END;"),
        ref="".join(f"INSERT INTO {t}_installed SELECT name, version FROM {t}_available WHERE name = '{x}';\n" for x in (a, b, c, d)),
        visible=[("the two extensions are installed", f"assert {{'{b}', '{d}'}} <= {{r[0] for r in rows('SELECT name FROM {t}_installed')}}")],
        hidden=[("with their requirements and nothing else", f"assert sorted(rows('SELECT name, version FROM {t}_installed')) == sorted([('{a}', '1.5'), ('{b}', '1.1'), ('{c}', '1.6'), ('{d}', '2.0')])"),
                ("the dependency check was not removed", f"db.execute(\"DELETE FROM {t}_installed\")\nassert raises(\"INSERT INTO {t}_installed VALUES ('{b}', '1.1')\")")],
        hints=[f"SELECT * FROM {t}_available: follow the requires column.",
               "Install the requirement before the extension that needs it.",
               f"INSERT {a} before {b}, and {c} before {d}, taking the version from {t}_available."],
        learn="install extensions in dependency order",
        why="An extension's objects build on those of its requirements.")


@sql_family("ext-preload", "extensions monitoring", "postgresql")
def _f(v):
    path = f"{v.one}_preload.conf"
    libs = ["pg_stat_statements", v.pick(["auto_explain", "pgaudit", "pg_cron"])]
    mem = v.num(8, 20)
    start = f"shared_preload_libraries = ''\nmax_connections = {mem * 10}\n"
    fixed = f"shared_preload_libraries = '{','.join(libs)}'\nmax_connections = {mem * 10}\npg_stat_statements.track = all\n"
    q = cnf(path)
    return dict(
        title=f"The {v.one} extensions install but do nothing: they are not preloaded",
        symptom=f"CREATE EXTENSION succeeded, yet {libs[0]} says it 'must be loaded via shared_preload_libraries' and {libs[1]} is silent.",
        goal="Preload both libraries and track every statement without changing other settings",
        ask=(f"Edit {path}: shared_preload_libraries must load {libs[0]} and {libs[1]}, pg_stat_statements.track must be all, and max_connections must "
             f"stay {mem * 10}."),
        schema=f"CREATE TABLE {v.t}_libs (name TEXT);\n" + rows_sql(f"{v.t}_libs", "name", [(x,) for x in libs]),
        files={path: (start, fixed)},
        visible=[("both libraries are preloaded", q + f"got = [x.strip() for x in cfg('shared_preload_libraries').split(',')]\nassert set({libs!r}) <= set(got), got")],
        hidden=[("all statements are tracked", q + "assert cfg('pg_stat_statements.track') == 'all'"),
                ("other settings are unchanged", q + f"assert cfg('max_connections') == '{mem * 10}'")],
        hints=["Some extensions hook into the server and must be loaded when it starts.",
               "shared_preload_libraries takes a comma-separated list and needs a restart.",
               f"shared_preload_libraries = '{','.join(libs)}' and pg_stat_statements.track = all in {path}."],
        learn="preload extension libraries",
        why="Hooks and shared memory can only be set up at server start.",
        limits="The server is a model: the tests read your configuration file.")


@sql_family("ext-upgrade", "extensions")
def _f(v):
    t = f"{v.t}_extver"
    names = ["postgis", "pg_trgm", "hstore", "citext", "pgcrypto"]
    ver = {n: (v.num(1, 3), v.num(0, 8)) for n in names}
    behind = v.pick(names, 2)
    rows = [(n, f"{a}.{b + (9 if n not in behind else 0)}", f"{a}.{b + 9 + (2 if n in behind else 0)}") for n, (a, b) in ver.items()]
    rows = [(n, i if n not in behind else f"{ver[n][0]}.9", d if n not in behind else f"{ver[n][0]}.10") for n, i, d in rows]
    return dict(
        title=f"After the server upgrade, {v.one} extensions are still on the old version",
        symptom=f"{t} holds installed_version and default_version. Comparing them as text says 1.9 is newer than 1.10.",
        goal="List the outdated extensions correctly and upgrade them",
        ask=(f"Create view v_outdated_{t}(name, installed, target) comparing the version parts as numbers, then set installed_version = default_version "
             "for the outdated ones."),
        schema=f"CREATE TABLE {t} (name TEXT PRIMARY KEY, installed_version TEXT NOT NULL, default_version TEXT NOT NULL);\n" + rows_sql(t, "name, installed_version, default_version", rows),
        ref=(f"UPDATE {t} SET installed_version = default_version WHERE installed_version <> default_version;\n"
             f"CREATE VIEW v_outdated_{t} AS SELECT name, installed_version AS installed, default_version AS target FROM {t} WHERE\n"
             f"  CAST(installed_version AS INTEGER) < CAST(default_version AS INTEGER) OR (CAST(installed_version AS INTEGER) = CAST(default_version AS INTEGER)\n"
             f"  AND CAST(substr(installed_version, instr(installed_version, '.') + 1) AS INTEGER) < CAST(substr(default_version, instr(default_version, '.') + 1) AS INTEGER));"),
        visible=[("nothing is outdated any more", f"assert rows('SELECT name FROM {t} WHERE installed_version <> default_version') == []")],
        hidden=[("the view compares numbers, not text", f"db.execute(\"INSERT INTO {t} VALUES ('a', '1.9', '1.10'), ('b', '1.10', '1.9'), ('c', '2.0', '10.0'), ('d', '3.1', '3.1')\")\nassert sorted(rows(\"SELECT name FROM v_outdated_{t} WHERE name IN ('a','b','c','d')\")) == [('a',), ('c',)]")],
        hints=["'1.10' < '1.9' as text. Split the version at the dot.",
               "CAST(v AS INTEGER) gives the major part; substr after instr(v, '.') the minor.",
               "Compare major first, then minor when the majors are equal; then UPDATE the rows that differ."],
        learn="compare extension versions and upgrade them",
        why="Version parts are numbers; ALTER EXTENSION ... UPDATE is needed after an upgrade.")

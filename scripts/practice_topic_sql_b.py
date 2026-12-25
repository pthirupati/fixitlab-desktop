"""Topic tickets: replication, backup, restore, grants/roles/schemas, locks, monitoring, pooling."""
from practice_topic_lib import rows_sql, sql_family


@sql_family("repl-apply", "replication restore")
def _f(v):
    src, dst, log = f"{v.t}_primary", f"{v.t}_replica", f"{v.t}_changes"
    base = [(i, v.pick(v.groups), v.num(10, 500)) for i in range(1, 7)]
    ch = [(101, "update", 2, None, v.num(600, 700)), (102, "delete", 4, None, None), (103, "insert", 7, v.pick(v.groups), v.num(10, 99)),
          (104, "update", 7, None, v.num(100, 199)), (105, "insert", 8, v.pick(v.groups), v.num(10, 99)), (106, "delete", 1, None, None)]
    done = 101
    after = {r[0]: list(r[1:]) for r in base}
    after[2][1] = ch[0][4]
    replica0 = [(k, *x) for k, x in after.items()]
    for pos, op, i, area, amt in ch[1:]:
        if op == "delete":
            after.pop(i)
        elif op == "insert":
            after[i] = [area, amt]
        else:
            after[i][1] = amt
    want = sorted((k, *x) for k, x in after.items())
    schema = (f"CREATE TABLE {dst} (id INTEGER PRIMARY KEY, area TEXT NOT NULL, amount INTEGER NOT NULL);\n{rows_sql(dst, 'id, area, amount', replica0)}\n"
              f"CREATE TABLE {log} (pos INTEGER PRIMARY KEY, op TEXT NOT NULL, id INTEGER NOT NULL, area TEXT, amount INTEGER);\n{rows_sql(log, 'pos, op, id, area, amount', ch)}\n"
              f"CREATE TABLE {dst}_state (applied_pos INTEGER NOT NULL);\nINSERT INTO {dst}_state VALUES ({done});")
    ref = (f"DELETE FROM {dst} WHERE id = 4;\nINSERT INTO {dst} VALUES (7, '{ch[2][3]}', {ch[2][4]});\nUPDATE {dst} SET amount = {ch[3][4]} WHERE id = 7;\n"
           f"INSERT INTO {dst} VALUES (8, '{ch[4][3]}', {ch[4][4]});\nDELETE FROM {dst} WHERE id = 1;\nUPDATE {dst}_state SET applied_pos = 106;")
    return dict(
        title=f"The {v.one} replica stopped applying changes at position {done}",
        symptom=f"{dst} is behind: {log} holds changes up to position 106 but {dst}_state says {done} is the last one applied.",
        goal=f"Apply the pending changes to {dst} in order and record the new position",
        ask=(f"Apply every change of {log} with pos greater than {dst}_state.applied_pos to {dst}, in position order, and set applied_pos to the last one. "
             "Do not apply a change twice and do not rebuild the replica with different data."),
        schema=schema, ref=ref,
        visible=[("the applied position caught up", f"assert scalar('SELECT applied_pos FROM {dst}_state') == 106")],
        hidden=[("the replica matches the primary after the whole stream", f"assert rows('SELECT id, area, amount FROM {dst} ORDER BY id') == {want!r}"),
                ("the change log was left alone", f"assert scalar('SELECT COUNT(*) FROM {log}') == 6")],
        hints=[f"Compare {dst}_state.applied_pos with MAX(pos) in {log}; change {done} is already in the table.",
               "Work through positions 102..106 one statement at a time; row 7 is inserted and then updated, so order matters.",
               f"Start with DELETE FROM {dst} WHERE id = 4; (pos 102) and finish with UPDATE {dst}_state SET applied_pos = 106;"],
        learn="apply a change stream in order from the last applied position",
        why="Replication is replaying the log after the stored position; replaying earlier or out of order diverges.")


@sql_family("repl-lag", "replication monitoring wal")
def _f(v):
    t = f"{v.t}_replicas"
    head = v.num(5, 9) * 100000
    lim = v.pick([2000, 5000, 8000])
    names = [f"{g}-standby" for g in v.groups]
    rows = [(names[0], "streaming", head - v.num(0, lim // 2), 1), (names[1], "streaming", head - lim - v.num(1, 900), 4),
            (names[2], "stopped", head - v.num(10, 100), 90000), (names[3], "streaming", head - lim, 2), (v.one + "-dr", "streaming", head - lim * 3, 12)]
    return dict(
        title=f"The {v.one} replication alert misses a stopped replica",
        symptom=f"The only check compares delay_s of streaming replicas. One replica of {v.team} stopped days ago and another is far behind in bytes.",
        goal="List every replica that needs attention, with its byte lag and reason",
        ask=(f"Create view v_bad_{t}(name, lag_bytes, reason). lag_bytes = {t}_primary.head_pos - applied_pos. Include a replica if its state is not "
             f"'streaming' (reason 'stopped') or else if lag_bytes is greater than {lim} (reason 'lagging')."),
        schema=(f"CREATE TABLE {t}_primary (head_pos INTEGER NOT NULL);\nINSERT INTO {t}_primary VALUES ({head});\n"
                f"CREATE TABLE {t} (name TEXT PRIMARY KEY, state TEXT NOT NULL, applied_pos INTEGER NOT NULL, delay_s INTEGER NOT NULL);\n" + rows_sql(t, "name, state, applied_pos, delay_s", rows)),
        ref=(f"CREATE VIEW v_bad_{t} AS SELECT name, p.head_pos - applied_pos AS lag_bytes,\n  CASE WHEN state <> 'streaming' THEN 'stopped' ELSE 'lagging' END AS reason\n"
             f"FROM {t}, {t}_primary p WHERE state <> 'streaming' OR p.head_pos - applied_pos > {lim};"),
        visible=[("the stopped replica is reported", f"assert ('{names[2]}', 'stopped') in rows('SELECT name, reason FROM v_bad_{t}')")],
        hidden=[("exactly the bad ones", f"assert sorted(rows('SELECT name, reason FROM v_bad_{t}')) == sorted([('{names[1]}', 'lagging'), ('{names[2]}', 'stopped'), ('{v.one}-dr', 'lagging')])"),
                ("lag follows the primary", f"db.execute('UPDATE {t}_primary SET head_pos = head_pos + 1')\nassert ('{names[3]}', {lim + 1}, 'lagging') in rows('SELECT * FROM v_bad_{t}')")],
        hints=[f"SELECT name, state, (SELECT head_pos FROM {t}_primary) - applied_pos FROM {t}; a stopped replica can look 'close'.",
               "Two conditions joined by OR, and a CASE that decides which reason applies (state wins).",
               f"CREATE VIEW v_bad_{t} AS SELECT name, p.head_pos - applied_pos AS lag_bytes, CASE WHEN state <> 'streaming' THEN 'stopped' ELSE 'lagging' END AS reason FROM {t}, {t}_primary p WHERE state <> 'streaming' OR p.head_pos - applied_pos > {lim};"],
        learn="measure replication lag in log position and treat a stopped replica as its own alarm",
        why="Delay in seconds of a stopped replica says nothing; the log position and the thread state do.")


@sql_family("repl-purge", "replication wal storage backup")
def _f(v):
    log, rep = f"{v.t}_binlog", f"{v.t}_consumers"
    n = v.num(9, 13)
    files = [(i, f"{v.one}-bin.{i:06d}", v.num(50, 400)) for i in range(1, n + 1)]
    low = v.num(4, 6)
    reps = [("standby-a", low + 3, 1), ("standby-b", low, 1), ("standby-c", n, 1), ("old-reporting", 1, 0)]
    keep = [(i,) for i in range(low, n + 1)]
    return dict(
        title=f"The {v.one} log disk is filling: purge only what every replica has read",
        symptom=f"{log} lists log files on the primary and {rep} the file each consumer is reading. A decommissioned consumer (active = 0) still appears.",
        goal="Delete the log files no active consumer needs, and nothing newer",
        ask=(f"Delete from {log} every file with seq lower than the smallest reading_seq of the ACTIVE consumers. The file a consumer is reading "
             f"must stay. Then remove the inactive consumer from {rep}."),
        schema=(f"CREATE TABLE {log} (seq INTEGER PRIMARY KEY, name TEXT NOT NULL, mb INTEGER NOT NULL);\n{rows_sql(log, 'seq, name, mb', files)}\n"
                f"CREATE TABLE {rep} (name TEXT PRIMARY KEY, reading_seq INTEGER NOT NULL, active INTEGER NOT NULL);\n{rows_sql(rep, 'name, reading_seq, active', reps)}"),
        ref=f"DELETE FROM {log} WHERE seq < (SELECT MIN(reading_seq) FROM {rep} WHERE active = 1);\nDELETE FROM {rep} WHERE active = 0;",
        visible=[("old files were purged", f"assert scalar('SELECT MIN(seq) FROM {log}') > 1")],
        hidden=[("exactly the files still needed remain", f"assert rows('SELECT seq FROM {log} ORDER BY seq') == {keep!r}"),
                ("active consumers are intact and the dead one is gone", f"assert rows('SELECT name FROM {rep} ORDER BY name') == [('standby-a',), ('standby-b',), ('standby-c',)]")],
        hints=[f"SELECT MIN(reading_seq) FROM {rep} with and without WHERE active = 1.",
               "Purge strictly below the slowest active consumer; an inactive one must not hold the log for ever.",
               f"DELETE FROM {log} WHERE seq < (SELECT MIN(reading_seq) FROM {rep} WHERE active = 1); DELETE FROM {rep} WHERE active = 0;"],
        learn="purge replication logs by the slowest active consumer",
        why="A file is needed while any live replica has not passed it.")


@sql_family("repl-errant", "replication restore locks")
def _f(v):
    src, dst = f"{v.t}_source", f"{v.t}_copy"
    base = [(i, f"{v.one}-{i}", v.num(10, 900)) for i in range(1, 9)]
    drop, chg = sorted(v.pick(range(1, 9), 2))
    copy = [r for r in base if r[0] != drop]
    copy = [(r[0], r[1], r[2] + 7) if r[0] == chg else r for r in copy] + [(50, f"{v.one}-manual", 1), (51, f"{v.one}-test", 2)]
    return dict(
        title=f"The {v.one} replica drifted from its source",
        symptom=f"Checksums of {src} and {dst} differ: someone wrote on the replica and one replicated row never arrived.",
        goal=f"Make {dst} identical to {src} by repairing only the rows that differ, then keep it read-only",
        ask=(f"Change {dst} until it holds exactly the rows of {src}: remove errant rows, add missing ones, correct changed ones. Do not modify {src}. "
             f"Afterwards block further writes on {dst} with triggers for INSERT, UPDATE and DELETE."),
        schema=(f"CREATE TABLE {src} (id INTEGER PRIMARY KEY, ref TEXT NOT NULL, amount INTEGER NOT NULL);\n{rows_sql(src, 'id, ref, amount', base)}\n"
                f"CREATE TABLE {dst} (id INTEGER PRIMARY KEY, ref TEXT NOT NULL, amount INTEGER NOT NULL);\n{rows_sql(dst, 'id, ref, amount', copy)}"),
        ref=(f"DELETE FROM {dst} WHERE id NOT IN (SELECT id FROM {src});\n"
             f"INSERT OR REPLACE INTO {dst} SELECT * FROM {src} s WHERE NOT EXISTS (SELECT 1 FROM {dst} d WHERE d.id = s.id AND d.ref = s.ref AND d.amount = s.amount);\n"
             + "".join(f"CREATE TRIGGER {dst}_ro_{op.lower()} BEFORE {op} ON {dst} BEGIN SELECT RAISE(ABORT, 'replica is read-only'); END;\n" for op in ("INSERT", "UPDATE", "DELETE"))),
        visible=[("source and replica match", f"assert rows('SELECT * FROM {dst} ORDER BY id') == rows('SELECT * FROM {src} ORDER BY id')")],
        hidden=[("the source was not touched", f"assert rows('SELECT * FROM {src} ORDER BY id') == orig().execute('SELECT * FROM {src} ORDER BY id').fetchall()"),
                ("the replica refuses writes", f"for s in (\"INSERT INTO {dst} VALUES (99, 'x', 1)\", \"UPDATE {dst} SET amount = 0 WHERE id = 1\", \"DELETE FROM {dst} WHERE id = 1\"):\n    assert raises(s), s")],
        hints=[f"SELECT * FROM {dst} EXCEPT SELECT * FROM {src}; then the other way round.",
               "Delete ids the source does not have, then copy the source rows that are missing or different. Add the read-only triggers last.",
               f"DELETE FROM {dst} WHERE id NOT IN (SELECT id FROM {src}); INSERT OR REPLACE INTO {dst} SELECT * FROM {src}; then three BEFORE triggers with RAISE(ABORT, 'replica is read-only')."],
        learn="reconcile a drifted replica and stop it from drifting again",
        why="The source is the truth; fixing only the difference and then refusing writes restores and protects the copy.")


@sql_family("backup-incremental", "backup replication")
def _f(v):
    t = f"{v.t}_live"
    mark = v.num(400, 600)
    rows = [(i, v.num(1, 999), mark - v.num(1, 300)) for i in range(1, 9)]
    for i in v.pick(range(8), 3):
        rows[i] = (rows[i][0], rows[i][1], mark + v.num(1, 200))
    changed = sorted((r[0],) for r in rows if r[2] > mark)
    return dict(
        title=f"The nightly {v.one} backup copies everything or nothing",
        symptom=f"The last full backup of {t} ran at sequence {mark} ({t}_marks). The job needs an incremental set: only rows changed since then.",
        goal="Build the incremental backup and advance the watermark",
        ask=(f"Copy into {t}_incr (same columns) the rows of {t} with updated_seq greater than {t}_marks.last_seq, then set last_seq to the highest "
             f"updated_seq in {t}."),
        schema=(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, amount INTEGER NOT NULL, updated_seq INTEGER NOT NULL);\n{rows_sql(t, 'id, amount, updated_seq', rows)}\n"
                f"CREATE TABLE {t}_incr (id INTEGER PRIMARY KEY, amount INTEGER NOT NULL, updated_seq INTEGER NOT NULL);\n"
                f"CREATE TABLE {t}_marks (last_seq INTEGER NOT NULL);\nINSERT INTO {t}_marks VALUES ({mark});"),
        ref=f"INSERT INTO {t}_incr SELECT * FROM {t} WHERE updated_seq > (SELECT last_seq FROM {t}_marks);\nUPDATE {t}_marks SET last_seq = (SELECT MAX(updated_seq) FROM {t});",
        visible=[("only the changed rows were copied", f"assert rows('SELECT id FROM {t}_incr ORDER BY id') == {changed!r}")],
        hidden=[("the copies carry the current values", f"assert rows('SELECT i.id FROM {t}_incr i JOIN {t} l USING (id) WHERE i.amount <> l.amount') == []"),
                ("the watermark moved to the newest change", f"assert scalar('SELECT last_seq FROM {t}_marks') == scalar('SELECT MAX(updated_seq) FROM {t}')"),
                ("the live table is unchanged", f"assert rows('SELECT * FROM {t} ORDER BY id') == orig().execute('SELECT * FROM {t} ORDER BY id').fetchall()")],
        hints=[f"SELECT last_seq FROM {t}_marks; which rows of {t} are newer?",
               "Copy first, move the watermark second; the other order copies nothing.",
               f"INSERT INTO {t}_incr SELECT * FROM {t} WHERE updated_seq > (SELECT last_seq FROM {t}_marks); UPDATE {t}_marks SET last_seq = (SELECT MAX(updated_seq) FROM {t});"],
        learn="take an incremental backup with a watermark",
        why="The watermark defines what is new; it may only advance after the rows are safely copied.")


@sql_family("backup-retention", "backup storage")
def _f(v):
    t = f"{v.t}_backups"
    rows, i = [], 0
    for chain in range(1, 5):
        i += 1
        rows.append((i, chain, "full", chain * 10, 1))
        for k in range(1, v.num(2, 4)):
            i += 1
            rows.append((i, chain, "incr", chain * 10 + k, 1))
    bad = max(r[0] for r in rows if r[1] == 4)
    rows.append((i + 1, 5, "full", 50, 0))
    rows = [(r[0], r[1], r[2], r[3], r[4]) for r in rows]
    keep = sorted((r[0],) for r in rows if r[1] in (3, 4))
    return dict(
        title=f"Prune {v.one} backups without breaking a restore chain",
        symptom=f"{t} lists full and incremental backups grouped in chains. The newest full (chain 5) failed verification (verified = 0). Old sets fill the store.",
        goal="Keep the two newest chains with a verified full backup and delete everything else",
        ask=(f"Delete from {t} every backup that is not part of the two newest chains whose FULL backup is verified. A chain is kept or removed "
             "as a whole; an unverified full must not count as one of the two."),
        schema=f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, chain INTEGER NOT NULL, kind TEXT NOT NULL, day INTEGER NOT NULL, verified INTEGER NOT NULL);\n" + rows_sql(t, "id, chain, kind, day, verified", rows),
        ref=f"DELETE FROM {t} WHERE chain NOT IN (SELECT chain FROM {t} WHERE kind = 'full' AND verified = 1 ORDER BY day DESC LIMIT 2);",
        visible=[("two chains remain", f"assert scalar(\"SELECT COUNT(*) FROM {t} WHERE kind = 'full'\") == 2")],
        hidden=[("they are the newest verified chains, complete", f"assert rows('SELECT id FROM {t} ORDER BY id') == {keep!r}")],
        hints=[f"SELECT chain, day, verified FROM {t} WHERE kind = 'full' ORDER BY day DESC.",
               "First pick the chain numbers to keep (verified fulls only, newest two), then delete by chain, never by single row or age.",
               f"DELETE FROM {t} WHERE chain NOT IN (SELECT chain FROM {t} WHERE kind = 'full' AND verified = 1 ORDER BY day DESC LIMIT 2);"],
        learn="apply retention to whole backup chains and ignore unverified fulls",
        why="An incremental without its full is useless, and a backup that failed verification is not a backup.")


@sql_family("backup-verify", "backup restore monitoring")
def _f(v):
    t = f"{v.t}_src"
    n = v.num(30, 45)
    rows = [(i, v.pick(v.groups), v.num(1, 500)) for i in range(1, n + 1)]
    lost = sorted(v.pick(range(1, n + 1), 3))
    bad = v.pick([i for i in range(1, n + 1) if i not in lost])
    copy = [(i, a, m + 1 if i == bad else m) for i, a, m in rows if i not in lost]
    return dict(
        title=f"The {v.one} backup reports success: prove it",
        symptom=f"{t}_copy was produced by last night's job, which exited 0. Nobody compared it with {t}.",
        goal="Write a verification view that lists every missing or altered row",
        ask=(f"Create view v_diff_{t}(id, problem) listing every id of {t} that is absent from {t}_copy (problem 'missing') or has another area or amount "
             f"there (problem 'different'). Then repair {t}_copy so that the view is empty."),
        schema=(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, area TEXT NOT NULL, amount INTEGER NOT NULL);\n{rows_sql(t, 'id, area, amount', rows)}\n"
                f"CREATE TABLE {t}_copy (id INTEGER PRIMARY KEY, area TEXT NOT NULL, amount INTEGER NOT NULL);\n{rows_sql(t + '_copy', 'id, area, amount', copy)}"),
        ref=(f"CREATE VIEW v_diff_{t} AS SELECT s.id, CASE WHEN c.id IS NULL THEN 'missing' ELSE 'different' END AS problem\n"
             f"FROM {t} s LEFT JOIN {t}_copy c ON c.id = s.id WHERE c.id IS NULL OR c.area <> s.area OR c.amount <> s.amount;\n"
             f"INSERT OR REPLACE INTO {t}_copy SELECT * FROM {t} WHERE id IN (SELECT id FROM v_diff_{t});"),
        visible=[("the copy now equals the source", f"assert rows('SELECT * FROM {t}_copy ORDER BY id') == orig().execute('SELECT * FROM {t} ORDER BY id').fetchall()"),
                 ("the view is empty afterwards", f"assert rows('SELECT * FROM v_diff_{t}') == []")],
        hidden=[("the view detects new damage", f"db.execute('DELETE FROM {t}_copy WHERE id = 2')\ndb.execute('UPDATE {t}_copy SET amount = amount + 5 WHERE id = 3')\nassert sorted(rows('SELECT id, problem FROM v_diff_{t}')) == [(2, 'missing'), (3, 'different')]"),
                ("the source is untouched", f"assert rows('SELECT * FROM {t} ORDER BY id') == orig().execute('SELECT * FROM {t} ORDER BY id').fetchall()")],
        hints=[f"Count and SUM(amount) of {t} and {t}_copy.",
               "A LEFT JOIN from the source finds both missing rows (NULL on the right) and rows whose columns differ.",
               f"CREATE VIEW v_diff_{t} AS SELECT s.id, CASE WHEN c.id IS NULL THEN 'missing' ELSE 'different' END AS problem FROM {t} s LEFT JOIN {t}_copy c ON c.id = s.id WHERE c.id IS NULL OR c.area <> s.area OR c.amount <> s.amount; then INSERT OR REPLACE the listed rows."],
        learn="verify a backup by comparing content, not exit codes",
        why="An exit code proves the job ran, not that the rows are right.")


@sql_family("restore-rows", "restore backup")
def _f(v):
    t = f"{v.t}_book"
    rows = [(i, v.pick(v.groups), v.num(10, 800)) for i in range(1, 11)]
    g = rows[v.num(0, 9)][1]
    gone = [r for r in rows if r[1] == g]
    live = [r for r in rows if r[1] != g]
    upd = (live[0][0], live[0][1], live[0][2] + 1000)
    live = [upd] + live[1:] + [(20, g + "_new", 5)]
    want = sorted(live + gone)
    return dict(
        title=f"An unfiltered DELETE removed the {g} {v.t}: restore them without rolling back the day",
        symptom=f"All {g} rows of {t} are gone. {t}_bak is last night's copy. Since the backup, other rows were changed and added and must survive.",
        goal="Restore only the deleted rows from the backup",
        ask=f"Put back the rows that are in {t}_bak and missing from {t}. Do not overwrite rows that still exist and do not remove new ones.",
        schema=(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, area TEXT NOT NULL, amount INTEGER NOT NULL);\n{rows_sql(t, 'id, area, amount', live)}\n"
                f"CREATE TABLE {t}_bak (id INTEGER PRIMARY KEY, area TEXT NOT NULL, amount INTEGER NOT NULL);\n{rows_sql(t + '_bak', 'id, area, amount', rows)}"),
        ref=f"INSERT INTO {t} SELECT * FROM {t}_bak WHERE id NOT IN (SELECT id FROM {t});",
        visible=[("the deleted rows are back", f"assert scalar(\"SELECT COUNT(*) FROM {t} WHERE area = '{g}'\") == {len(gone)}")],
        hidden=[("today's changes survived", f"assert rows('SELECT id, area, amount FROM {t} ORDER BY id') == {want!r}"),
                ("the backup is intact", f"assert scalar('SELECT COUNT(*) FROM {t}_bak') == 10")],
        hints=[f"SELECT * FROM {t}_bak WHERE id NOT IN (SELECT id FROM {t}).",
               "Restore the difference only. Replacing the whole table loses the changes made since the backup.",
               f"INSERT INTO {t} SELECT * FROM {t}_bak WHERE id NOT IN (SELECT id FROM {t});"],
        learn="restore lost rows surgically",
        why="Only the missing keys are copied, so later updates and inserts stay.")


@sql_family("restore-pitr", "restore backup replication wal")
def _f(v):
    t = f"{v.t}_acct"
    base = [(i, v.num(100, 900)) for i in range(1, 6)]
    bad_at = v.num(14, 18) * 100 + v.num(10, 50)
    ops = [(bad_at - 300, "set", 1, v.num(1, 99)), (bad_at - 120, "add", 6, v.num(100, 500)), (bad_at - 5, "set", 3, v.num(1, 99)),
           (bad_at, "wipe", 0, None), (bad_at + 4, "set", 2, 7)]
    state = dict(base)
    for at, op, i, val in ops:
        if at >= bad_at:
            break
        state[i] = val
    want = sorted(state.items())
    return dict(
        title=f"Point-in-time restore of the {v.one} balances to just before {bad_at}",
        symptom=f"At time {bad_at} a script wiped the balances (op 'wipe' in {t}_oplog). {t}_full is the last full backup, taken before any logged operation.",
        goal="Rebuild the table from the full backup plus the log, stopping before the damage",
        ask=(f"Fill the empty table {t} from {t}_full and replay {t}_oplog in time order for every entry strictly before {bad_at}. "
             "'set' replaces a balance, 'add' creates a row."),
        schema=(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, balance INTEGER NOT NULL);\n"
                f"CREATE TABLE {t}_full (id INTEGER PRIMARY KEY, balance INTEGER NOT NULL);\n{rows_sql(t + '_full', 'id, balance', base)}\n"
                f"CREATE TABLE {t}_oplog (at INTEGER PRIMARY KEY, op TEXT NOT NULL, id INTEGER NOT NULL, balance INTEGER);\n{rows_sql(t + '_oplog', 'at, op, id, balance', ops)}"),
        ref=(f"INSERT INTO {t} SELECT * FROM {t}_full;\nUPDATE {t} SET balance = {ops[0][3]} WHERE id = 1;\nINSERT INTO {t} VALUES (6, {ops[1][3]});\n"
             f"UPDATE {t} SET balance = {ops[2][3]} WHERE id = 3;"),
        visible=[("the table is populated", f"assert scalar('SELECT COUNT(*) FROM {t}') == 6")],
        hidden=[("the balances are those just before the accident", f"assert rows('SELECT id, balance FROM {t} ORDER BY id') == {want!r}"),
                ("backup and log are intact", f"assert scalar('SELECT COUNT(*) FROM {t}_oplog') == 5 and scalar('SELECT COUNT(*) FROM {t}_full') == 5")],
        hints=[f"SELECT * FROM {t}_oplog ORDER BY at: which entry is the accident, and what comes after it?",
               "Load the full backup, then apply the entries with at lower than the accident, oldest first. Later entries are not replayed.",
               f"INSERT INTO {t} SELECT * FROM {t}_full; then apply the three operations before {bad_at}."],
        learn="perform a point-in-time restore from a base backup and an operation log",
        why="The recovery target is the moment before the damage; anything after it is discarded.")


@sql_family("restore-fk-order", "restore schemas")
def _f(v):
    p, c = f"{v.t}_parent", f"{v.t}_child"
    parents = [(i, f"{v.who}-{i}") for i in range(1, 5)]
    kids = [(10 + i, v.num(1, 4), v.num(5, 300)) for i in range(1, v.num(8, 11))]
    orphan = (99, 9, 1)
    good = sorted(kids)
    return dict(
        title=f"The {v.one} restore fails on a foreign key and leaves orphans",
        symptom=f"The dump was loaded into staging tables. Loading {c} before {p} fails, and one staged row points at a {v.who} that does not exist.",
        goal="Load the staged data in dependency order and set the orphan aside",
        ask=(f"With foreign keys on, load {p} from {p}_stage, then {c} from {c}_stage. Rows of {c}_stage whose parent_id has no parent go to "
             f"{c}_rejects instead."),
        schema=(f"PRAGMA foreign_keys = ON;\nCREATE TABLE {p} (id INTEGER PRIMARY KEY, name TEXT NOT NULL);\n"
                f"CREATE TABLE {c} (id INTEGER PRIMARY KEY, parent_id INTEGER NOT NULL REFERENCES {p}(id), amount INTEGER NOT NULL);\n"
                f"CREATE TABLE {p}_stage (id INTEGER, name TEXT);\n{rows_sql(p + '_stage', 'id, name', parents)}\n"
                f"CREATE TABLE {c}_stage (id INTEGER, parent_id INTEGER, amount INTEGER);\n{rows_sql(c + '_stage', 'id, parent_id, amount', kids + [orphan])}\n"
                f"CREATE TABLE {c}_rejects (id INTEGER, parent_id INTEGER, amount INTEGER);"),
        ref=(f"INSERT INTO {p} SELECT * FROM {p}_stage;\nINSERT INTO {c}_rejects SELECT * FROM {c}_stage WHERE parent_id NOT IN (SELECT id FROM {p});\n"
             f"INSERT INTO {c} SELECT * FROM {c}_stage WHERE parent_id IN (SELECT id FROM {p});"),
        visible=[("parents and children are loaded", f"assert scalar('SELECT COUNT(*) FROM {p}') == 4 and scalar('SELECT COUNT(*) FROM {c}') == {len(good)}")],
        hidden=[("every valid child arrived unchanged", f"assert rows('SELECT * FROM {c} ORDER BY id') == {good!r}"),
                ("the orphan is kept for review", f"assert rows('SELECT * FROM {c}_rejects') == [{orphan!r}]"),
                ("the foreign key still exists and holds", f"assert rows('PRAGMA foreign_key_check') == []\nassert raises('INSERT INTO {c} VALUES (500, 500, 1)'), 'foreign key was removed'")],
        hints=[f"Which table references which? SELECT * FROM {c}_stage WHERE parent_id NOT IN (SELECT id FROM {p}_stage).",
               "Parents first. Split the staged children into valid and orphaned with IN and NOT IN.",
               f"INSERT INTO {p} SELECT * FROM {p}_stage; then the rejects into {c}_rejects, then the rest into {c}."],
        learn="restore related tables in dependency order without dropping constraints",
        why="Referential integrity decides the load order; orphans are a finding to keep, not to hide.")


@sql_family("restore-sequence", "restore indexes")
def _f(v):
    t = f"{v.t}_docs"
    top = v.num(5, 9) * 100 + v.num(1, 40)
    ids = sorted(v.pick(range(top - 200, top), 7)) + [top]
    stale = ids[2]
    return dict(
        title=f"After the restore, new {v.t} collide with old numbers",
        symptom=f"{t}_ids.next_id says {stale}, but rows up to {top} were restored. New rows fail with a duplicate key.",
        goal="Reset the counter and make it follow the data from now on",
        ask=(f"Set {t}_ids.next_id to one more than the highest id in {t}, and add a trigger so that inserting a row with an explicit id at or above "
             "next_id moves next_id past it. next_id must never go down."),
        schema=(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, label TEXT NOT NULL);\n{rows_sql(t, 'id, label', [(i, f'{v.one}-{i}') for i in ids])}\n"
                f"CREATE TABLE {t}_ids (next_id INTEGER NOT NULL);\nINSERT INTO {t}_ids VALUES ({stale});"),
        ref=(f"UPDATE {t}_ids SET next_id = (SELECT MAX(id) + 1 FROM {t});\n"
             f"CREATE TRIGGER {t}_bump AFTER INSERT ON {t} BEGIN UPDATE {t}_ids SET next_id = MAX(next_id, NEW.id + 1); END;"),
        visible=[("the counter is past the data", f"assert scalar('SELECT next_id FROM {t}_ids') == {top + 1}")],
        hidden=[("an imported higher id moves the counter", f"db.execute(\"INSERT INTO {t} VALUES ({top + 50}, 'x')\")\nassert scalar('SELECT next_id FROM {t}_ids') == {top + 51}"),
                ("a lower id does not move it back", f"db.execute(\"INSERT INTO {t} VALUES (1, 'low')\")\nassert scalar('SELECT next_id FROM {t}_ids') == {top + 1}")],
        hints=[f"Compare {t}_ids.next_id with MAX(id) of {t}.",
               "Fix the value once, then keep it right with an AFTER INSERT trigger that takes the larger of the two numbers.",
               f"UPDATE {t}_ids SET next_id = (SELECT MAX(id)+1 FROM {t}); CREATE TRIGGER {t}_bump AFTER INSERT ON {t} BEGIN UPDATE {t}_ids SET next_id = MAX(next_id, NEW.id + 1); END;"],
        learn="reset sequences after a restore",
        why="A restore brings rows but not necessarily the sequence that produced them.")


@sql_family("grant-least", "grants users-grants roles extensions")
def _f(v):
    t = f"{v.t}_grants"
    app, rep = f"{v.one}_app", f"{v.one}_report"
    need = [(app, v.t, "SELECT"), (app, v.t, "INSERT"), (app, v.t, "UPDATE"), (rep, v.t, "SELECT")]
    extra = [(app, v.t, "DELETE"), (app, "payroll", "SELECT"), (rep, v.t, "UPDATE"), (rep, "payroll", "SELECT"), ("public", "payroll", "SELECT"), ("intern", v.t, "DELETE")]
    have = need[:3] + extra
    return dict(
        title=f"The {v.one} service accounts can read payroll and delete data",
        symptom=f"{t} is the catalogue of granted privileges. The application needs SELECT, INSERT, UPDATE on {v.t}; the reporting login only SELECT on {v.t}.",
        goal="Reduce the grants to exactly what each login needs",
        ask=(f"Edit {t}(grantee, object, privilege) so that {app} has SELECT, INSERT, UPDATE on {v.t}, {rep} has SELECT on {v.t}, and nobody else has "
             "anything. Add what is missing and revoke everything beyond that."),
        schema=f"CREATE TABLE {t} (grantee TEXT NOT NULL, object TEXT NOT NULL, privilege TEXT NOT NULL, PRIMARY KEY (grantee, object, privilege));\n" + rows_sql(t, "grantee, object, privilege", have),
        ref=(f"DELETE FROM {t} WHERE NOT ((grantee = '{app}' AND object = '{v.t}' AND privilege IN ('SELECT','INSERT','UPDATE')) OR (grantee = '{rep}' AND object = '{v.t}' AND privilege = 'SELECT'));\n"
             f"INSERT OR IGNORE INTO {t} VALUES ('{rep}', '{v.t}', 'SELECT');"),
        visible=[("nobody can touch payroll", f"assert rows(\"SELECT * FROM {t} WHERE object = 'payroll'\") == []")],
        hidden=[("the grants are exactly the required set", f"assert sorted(rows('SELECT * FROM {t}')) == {sorted(need)!r}")],
        hints=[f"SELECT * FROM {t} ORDER BY grantee; mark each line needed or not.",
               "Revoking is not enough: check that every needed line is actually there.",
               f"DELETE the rows outside the two allowed sets, then INSERT OR IGNORE the reporting SELECT for {rep}."],
        learn="apply least privilege by comparing what is granted with what is needed",
        why="Least privilege means no extra grant and no missing one.")


@sql_family("grant-inherit", "grants users-grants roles schemas")
def _f(v):
    t = f"{v.t}_rolemap"
    a, b, c, d = (f"{g}_{v.one}" for g in v.groups)
    members = [("maria", a), ("li", b), ("sam", c), (a, b), (b, c)]
    perms = [(c, "read", v.t), (b, "write", v.t), (a, "drop", v.t), (d, "admin", v.t)]
    return dict(
        title=f"Who can really drop the {v.t} table? Roles inside roles",
        symptom=f"{t} records role membership (roles can be members of roles). Audits only look at direct grants and miss inherited rights.",
        goal="Build a view of effective permissions through nested roles",
        ask=(f"Create view v_effective_{t}(user, perm, object) for the people (members that are never used as a role): every permission of every role "
             "they belong to directly or through other roles, without duplicates."),
        schema=(f"CREATE TABLE {t} (member TEXT NOT NULL, role TEXT NOT NULL);\n{rows_sql(t, 'member, role', members)}\n"
                f"CREATE TABLE {t}_perms (role TEXT NOT NULL, perm TEXT NOT NULL, object TEXT NOT NULL);\n{rows_sql(t + '_perms', 'role, perm, object', perms)}"),
        ref=(f"CREATE VIEW v_effective_{t} AS WITH RECURSIVE r(user, role) AS (\n  SELECT member, role FROM {t} WHERE member NOT IN (SELECT role FROM {t})\n"
             f"  UNION SELECT r.user, m.role FROM r JOIN {t} m ON m.member = r.role)\nSELECT DISTINCT r.user, p.perm, p.object FROM r JOIN {t}_perms p ON p.role = r.role;"),
        visible=[("inherited rights appear", f"assert ('maria', 'read', '{v.t}') in rows('SELECT * FROM v_effective_{t}')")],
        hidden=[("the full effective set", f"want = sorted([('maria', p, '{v.t}') for p in ('drop', 'write', 'read')] + [('li', p, '{v.t}') for p in ('write', 'read')] + [('sam', 'read', '{v.t}')])\nassert sorted(rows('SELECT * FROM v_effective_{t}')) == want"),
                ("a new membership is followed", f"db.execute(\"INSERT INTO {t} VALUES ('{c}', '{d}')\")\nassert ('sam', 'admin', '{v.t}') in rows('SELECT * FROM v_effective_{t}')")],
        hints=[f"Follow maria through {t}: her role is itself a member of another role.",
               "A recursive CTE starts with direct memberships and repeatedly joins role -> member.",
               f"WITH RECURSIVE r(user, role) AS (SELECT member, role FROM {t} WHERE member NOT IN (SELECT role FROM {t}) UNION SELECT r.user, m.role FROM r JOIN {t} m ON m.member = r.role) joined to {t}_perms."],
        learn="resolve inherited role permissions",
        why="Membership is transitive, so an audit must walk the whole chain.")


@sql_family("grant-offboard", "grants users-grants roles schemas")
def _f(v):
    t = f"{v.t}_access"
    gone, heir = v.pick(["dana", "omar", "priya", "ruth", "tom"], 2)
    owned = [(f"{v.one}_{x}", gone) for x in ("report", "export", "feed")] + [(f"{v.one}_admin", heir), (f"{v.one}_raw", "zed")]
    mem = [(gone, "analyst"), (gone, "dba"), (heir, "analyst"), ("zed", "dba")]
    return dict(
        title=f"{gone.capitalize()} left, but still owns {v.one} objects and roles",
        symptom=f"The account {gone} is disabled in HR. {t}_owners and {t}_members still list it; dropping the login fails while it owns objects.",
        goal=f"Hand {gone}'s objects to {heir} and remove every membership",
        ask=(f"In {t}_owners reassign every object owned by {gone} to {heir}; in {t}_members delete all memberships of {gone}; then delete {gone} "
             f"from {t}_users. Foreign keys are on. Do not touch anyone else."),
        schema=(f"PRAGMA foreign_keys = ON;\nCREATE TABLE {t}_users (name TEXT PRIMARY KEY);\n{rows_sql(t + '_users', 'name', [(x,) for x in (gone, heir, 'zed')])}\n"
                f"CREATE TABLE {t}_owners (object TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES {t}_users(name));\n{rows_sql(t + '_owners', 'object, owner', owned)}\n"
                f"CREATE TABLE {t}_members (member TEXT NOT NULL REFERENCES {t}_users(name), role TEXT NOT NULL);\n{rows_sql(t + '_members', 'member, role', mem)}"),
        ref=(f"UPDATE {t}_owners SET owner = '{heir}' WHERE owner = '{gone}';\nDELETE FROM {t}_members WHERE member = '{gone}';\nDELETE FROM {t}_users WHERE name = '{gone}';"),
        visible=[("the account is gone", f"assert rows(\"SELECT * FROM {t}_users WHERE name = '{gone}'\") == []")],
        hidden=[("its objects moved, none vanished", f"assert scalar(\"SELECT COUNT(*) FROM {t}_owners WHERE owner = '{heir}'\") == 4 and scalar('SELECT COUNT(*) FROM {t}_owners') == 5"),
                ("other memberships are intact", f"assert sorted(rows('SELECT * FROM {t}_members')) == sorted([('{heir}', 'analyst'), ('zed', 'dba')])")],
        hints=[f"Try DELETE FROM {t}_users WHERE name = '{gone}' in the console and read the error.",
               "Reassign ownership and remove memberships before removing the account.",
               f"UPDATE {t}_owners SET owner = '{heir}' WHERE owner = '{gone}'; DELETE the memberships; then DELETE the user."],
        learn="offboard a database account safely",
        why="Ownership must move before the account can be dropped, or objects are lost.")


@sql_family("schema-migrate", "schemas")
def _f(v):
    t = f"{v.t}_public"
    a, b = v.groups[0], v.groups[1]
    rows = [(i, v.pick((a, b)), v.num(1, 600)) for i in range(1, v.num(11, 15))]
    ta, tb = f"{a}__{v.t}", f"{b}__{v.t}"
    return dict(
        title=f"Split the shared {v.t} table into one schema per tenant",
        symptom=f"Both tenants ({a}, {b}) share {t}. Security requires separate per-tenant tables (named <tenant>__{v.t}), and the old name must keep working for reports.",
        goal="Move each tenant's rows into its own table and keep a compatibility view",
        ask=(f"Create tables {ta} and {tb} (id INTEGER PRIMARY KEY, amount INTEGER NOT NULL) and move each tenant's rows into its table. Drop {t} and "
             f"create a view named {t}(id, tenant, amount) over both."),
        schema=f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, amount INTEGER NOT NULL);\n" + rows_sql(t, "id, tenant, amount", rows),
        ref=("".join(f"CREATE TABLE {x} (id INTEGER PRIMARY KEY, amount INTEGER NOT NULL);\nINSERT INTO {x} SELECT id, amount FROM {t} WHERE tenant = '{n}';\n" for x, n in ((ta, a), (tb, b)))
             + f"DROP TABLE {t};\nCREATE VIEW {t} AS SELECT id, '{a}' AS tenant, amount FROM {ta} UNION ALL SELECT id, '{b}', amount FROM {tb};"),
        visible=[("both tenant tables exist", f"assert {{'{ta}', '{tb}'}} <= set(tables()), tables()")],
        hidden=[("the view shows the original data", f"assert sorted(rows('SELECT id, tenant, amount FROM {t}')) == sorted(orig().execute('SELECT * FROM {t}').fetchall())"),
                ("each table holds only its tenant", f"o = orig()\nfor x, n in (('{ta}', '{a}'), ('{tb}', '{b}')):\n    assert rows('SELECT id, amount FROM %s ORDER BY id' % x) == o.execute('SELECT id, amount FROM {t} WHERE tenant = ? ORDER BY id', (n,)).fetchall()"),
                ("the old name is no longer a table", f"assert '{t}' not in tables()")],
        hints=[f"SELECT tenant, COUNT(*) FROM {t} GROUP BY tenant.",
               "Create and fill the new tables before dropping the old one; the view then takes over the old name.",
               f"CREATE TABLE {ta} ...; INSERT INTO {ta} SELECT id, amount FROM {t} WHERE tenant = '{a}'; same for {b}; DROP TABLE {t}; CREATE VIEW {t} AS ... UNION ALL ..."],
        learn="split a shared table per tenant behind a compatibility view",
        why="The data moves first and the old name is replaced by a view, so readers keep working.")


@sql_family("schema-searchpath", "schemas extensions")
def _f(v):
    t = f"{v.t}_catalog"
    a, b = v.groups[2], "public"
    objs = [(b, v.t), (a, v.t), (b, "config"), ("audit", "config"), (b, "now_utc"), ("audit", v.t + "_log")]
    path = [(1, a), (2, b)]
    return dict(
        title=f"Unqualified names resolve to the wrong {v.one} table",
        symptom=f"{t} lists objects per schema and {t}_path the search_path order. Queries hit public objects although a tenant schema should win.",
        goal="Model search_path resolution and list shadowed objects",
        ask=(f"Create view v_resolve_{t}(name, schema) giving, for every object name that is visible on the path in {t}_path, the schema that wins "
             f"(lowest position). Names that exist only in schemas outside the path must not appear."),
        schema=(f"CREATE TABLE {t} (schema TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY (schema, name));\n{rows_sql(t, 'schema, name', objs)}\n"
                f"CREATE TABLE {t}_path (pos INTEGER PRIMARY KEY, schema TEXT NOT NULL);\n{rows_sql(t + '_path', 'pos, schema', path)}"),
        ref=(f"CREATE VIEW v_resolve_{t} AS SELECT name, schema FROM (SELECT o.name, o.schema, ROW_NUMBER() OVER (PARTITION BY o.name ORDER BY p.pos) AS rn\n"
             f"  FROM {t} o JOIN {t}_path p ON p.schema = o.schema) WHERE rn = 1;"),
        visible=[("the tenant table wins", f"assert ('{v.t}', '{a}') in rows('SELECT name, schema FROM v_resolve_{t}')")],
        hidden=[("one winner per visible name", f"assert sorted(rows('SELECT name, schema FROM v_resolve_{t}')) == sorted([('{v.t}', '{a}'), ('config', 'public'), ('now_utc', 'public')])"),
                ("changing the path changes the answer", f"db.execute(\"INSERT INTO {t}_path VALUES (0, 'audit')\")\nassert ('config', 'audit') in rows('SELECT name, schema FROM v_resolve_{t}')")],
        hints=[f"SELECT o.name, o.schema, p.pos FROM {t} o JOIN {t}_path p USING (schema) ORDER BY name, pos.",
               "Join to the path (which removes schemas not on it), then keep the first row per name with ROW_NUMBER.",
               f"CREATE VIEW v_resolve_{t} AS SELECT name, schema FROM (SELECT o.name, o.schema, ROW_NUMBER() OVER (PARTITION BY o.name ORDER BY p.pos) AS rn FROM {t} o JOIN {t}_path p ON p.schema = o.schema) WHERE rn = 1;"],
        learn="predict how search_path resolves an unqualified name",
        why="The first schema on the path that has the name wins; schemas off the path are invisible.")


@sql_family("lock-chain", "locks monitoring performance-schema innodb")
def _f(v):
    t = f"{v.t}_waits"
    pids = v.pick(range(200, 900), 8)
    root, a, b, c, d, e, other, w = pids
    sess = [(root, "idle in transaction", f"UPDATE {v.t} SET n = 1"), (a, "active", "ALTER TABLE"), (b, "active", "SELECT"), (c, "active", "UPDATE"),
            (d, "active", "SELECT"), (e, "idle", "SELECT"), (other, "idle in transaction", "DELETE"), (w, "active", "INSERT")]
    waits = [(a, root), (b, a), (c, a), (d, c), (w, other)]
    return dict(
        title=f"Everything on {v.t} hangs: find the session at the root of the lock queue",
        symptom=f"{t} lists who waits for whom. Killing waiting sessions changed nothing; the queue re-forms behind the same blocker.",
        goal="Report the root blockers with the number of sessions stuck behind each, and end the worst one",
        ask=(f"Create view v_roots_{t}(pid, waiting) with every session that blocks others but waits for nobody, and how many sessions are blocked directly "
             f"or indirectly. Then end the root that blocks the most sessions: delete it from {t}_sessions and delete the waits on it."),
        schema=(f"CREATE TABLE {t}_sessions (pid INTEGER PRIMARY KEY, state TEXT NOT NULL, query TEXT NOT NULL);\n{rows_sql(t + '_sessions', 'pid, state, query', sess)}\n"
                f"CREATE TABLE {t} (waiter INTEGER NOT NULL, blocker INTEGER NOT NULL);\n{rows_sql(t, 'waiter, blocker', waits)}"),
        ref=(f"CREATE VIEW v_roots_{t} AS WITH RECURSIVE chain(root, pid) AS (\n  SELECT blocker, waiter FROM {t} WHERE blocker NOT IN (SELECT waiter FROM {t})\n"
             f"  UNION SELECT chain.root, w.waiter FROM chain JOIN {t} w ON w.blocker = chain.pid)\nSELECT root AS pid, COUNT(*) AS waiting FROM chain GROUP BY root;\n"
             f"DELETE FROM {t}_sessions WHERE pid = {root};\nDELETE FROM {t} WHERE blocker = {root};"),
        visible=[("the worst blocker was ended", f"assert rows('SELECT * FROM {t}_sessions WHERE pid = {root}') == []")],
        hidden=[("only that session was killed", f"assert scalar('SELECT COUNT(*) FROM {t}_sessions') == 7"),
                ("the view now shows the remaining roots", f"assert sorted(rows('SELECT pid, waiting FROM v_roots_{t}')) == sorted([({a}, 3), ({other}, 1)])"),
                ("indirect waiters are counted", f"db.execute('INSERT INTO {t} VALUES ({e}, {d})')\nassert ({a}, 4) in rows('SELECT pid, waiting FROM v_roots_{t}')")],
        hints=[f"In {t}, which blockers never appear in the waiter column?",
               "A recursive CTE that carries the root along counts direct and indirect waiters.",
               f"WITH RECURSIVE chain(root, pid) AS (SELECT blocker, waiter FROM {t} WHERE blocker NOT IN (SELECT waiter FROM {t}) UNION SELECT chain.root, w.waiter FROM chain JOIN {t} w ON w.blocker = chain.pid); then delete session {root}."],
        learn="find the root blocker of a lock queue",
        why="Only ending the head of the chain releases the sessions behind it.")


@sql_family("lock-version", "locks innodb pooling")
def _f(v):
    t = f"{v.t}_stock"
    q = v.num(20, 80)
    return dict(
        title=f"Two workers update the same {v.one} and one change disappears",
        symptom=f"Both read qty {q} and version 1, then write. The second write silently overwrites the first (lost update) on {t}.",
        goal="Make the database reject stale writes using the version column",
        ask=(f"Add a trigger on {t} that rejects any UPDATE whose new version is not exactly old version + 1. Then apply worker A's change "
             f"(qty - 3) and worker B's change (qty - 5) correctly, so qty ends at {q - 8} and version at 3."),
        schema=f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, qty INTEGER NOT NULL, version INTEGER NOT NULL);\nINSERT INTO {t} VALUES (1, {q}, 1), (2, {q + 4}, 1);",
        ref=(f"CREATE TRIGGER {t}_version BEFORE UPDATE ON {t} WHEN NEW.version <> OLD.version + 1 BEGIN SELECT RAISE(ABORT, 'stale write'); END;\n"
             f"UPDATE {t} SET qty = qty - 3, version = version + 1 WHERE id = 1 AND version = 1;\nUPDATE {t} SET qty = qty - 5, version = version + 1 WHERE id = 1 AND version = 2;"),
        visible=[("both changes are applied", f"assert rows('SELECT qty, version FROM {t} WHERE id = 1') == [({q - 8}, 3)]")],
        hidden=[("a write based on an old version is rejected", f"assert raises('UPDATE {t} SET qty = 0, version = 2 WHERE id = 1'), 'stale write accepted'"),
                ("a write that ignores the version is rejected", f"assert raises('UPDATE {t} SET qty = 0 WHERE id = 2'), 'unversioned write accepted'"),
                ("a correct write still works", f"db.execute('UPDATE {t} SET qty = qty - 1, version = version + 1 WHERE id = 2')\nassert scalar('SELECT version FROM {t} WHERE id = 2') == 2")],
        hints=["If each writer states which version it read, the database can tell that it is out of date.",
               "A BEFORE UPDATE trigger with WHEN NEW.version <> OLD.version + 1 raising ABORT enforces optimistic locking.",
               f"CREATE TRIGGER {t}_version BEFORE UPDATE ON {t} WHEN NEW.version <> OLD.version + 1 BEGIN SELECT RAISE(ABORT, 'stale write'); END; then two UPDATEs that bump version."],
        learn="prevent lost updates with optimistic locking",
        why="The version check turns a silent overwrite into an error the client can retry.")


@sql_family("lock-claim", "locks pooling")
def _f(v):
    t = f"{v.t}_jobs"
    n = v.num(6, 9)
    rows = [(i, "queued", None, v.num(1, 5)) for i in range(1, n + 1)]
    rows[0] = (1, "running", "w9", 5)
    return dict(
        title=f"Two workers process the same {v.one} job",
        symptom=f"Workers pick a queued row of {t} and set themselves as owner; the second worker overwrites the first and the job runs twice.",
        goal="Forbid re-claiming a job and claim the next jobs in priority order",
        ask=(f"Add a trigger that rejects changing the worker of a job whose state is 'running'. Then let worker w1 claim the queued job with the highest "
             "priority (lowest id on a tie) and w2 the next one: set state 'running' and worker."),
        schema=f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, state TEXT NOT NULL, worker TEXT, priority INTEGER NOT NULL);\n" + rows_sql(t, "id, state, worker, priority", rows),
        ref=(f"CREATE TRIGGER {t}_owned BEFORE UPDATE OF worker ON {t} WHEN OLD.state = 'running' AND NEW.worker IS NOT OLD.worker BEGIN SELECT RAISE(ABORT, 'job already claimed'); END;\n"
             + "".join(f"UPDATE {t} SET state = 'running', worker = '{w}' WHERE id = (SELECT id FROM {t} WHERE state = 'queued' ORDER BY priority DESC, id LIMIT 1);\n" for w in ("w1", "w2"))),
        visible=[("two more jobs are running", f"assert scalar(\"SELECT COUNT(*) FROM {t} WHERE state = 'running'\") == 3")],
        hidden=[("they were taken in priority order", f"want = [r[0] for r in orig().execute(\"SELECT id FROM {t} WHERE state = 'queued' ORDER BY priority DESC, id LIMIT 2\")]\nassert rows(\"SELECT id, worker FROM {t} WHERE worker IN ('w1','w2') ORDER BY worker\") == [(want[0], 'w1'), (want[1], 'w2')]"),
                ("a claimed job cannot be stolen", f"assert raises(\"UPDATE {t} SET worker = 'w7' WHERE id = 1\"), 'job stolen'"),
                ("a running job can still finish", f"db.execute(\"UPDATE {t} SET state = 'done' WHERE id = 1\")")],
        hints=["The claim must select and mark in one statement, and the database should refuse a second owner.",
               "UPDATE ... WHERE id = (SELECT id ... WHERE state = 'queued' ORDER BY priority DESC, id LIMIT 1).",
               f"CREATE TRIGGER {t}_owned BEFORE UPDATE OF worker ON {t} WHEN OLD.state = 'running' AND NEW.worker IS NOT OLD.worker BEGIN SELECT RAISE(ABORT, 'job already claimed'); END;"],
        learn="claim queue rows atomically",
        why="One statement that selects and updates, plus a guard, gives each job exactly one worker.")


@sql_family("mon-consecutive", "monitoring performance-schema")
def _f(v):
    t = f"{v.t}_samples"
    lim = v.num(70, 85)
    pattern = v.pick(["LHLHHHLLHHLH", "HHLLHHHHLHLL", "LLHHHLHLHHHL", "HLHHHHHLLHHH"])
    vals = [(i + 1, lim + v.num(1, 15) if ch == "H" else lim - v.num(1, 30)) for i, ch in enumerate(pattern)]
    hits = [i + 1 for i in range(len(pattern)) if pattern[max(0, i - 2):i + 1] == "HHH"]
    return dict(
        title=f"The {v.one} CPU alert fires on every blip",
        symptom=f"{t} has one sample per minute. The alert triggers on any sample above {lim}; on-call wants it only after three minutes in a row.",
        goal="Alert only on three consecutive samples above the threshold",
        ask=(f"Create view v_alert_{t}(minute) listing every minute at which the value and the two previous minutes are all above {lim}."),
        schema=f"CREATE TABLE {t} (minute INTEGER PRIMARY KEY, value INTEGER NOT NULL);\n" + rows_sql(t, "minute, value", vals),
        ref=(f"CREATE VIEW v_alert_{t} AS SELECT minute FROM (SELECT minute, COUNT(*) OVER w AS n, MIN(value) OVER w AS low FROM {t}\n"
             f"  WINDOW w AS (ORDER BY minute ROWS 2 PRECEDING)) WHERE n = 3 AND low > {lim};"),
        visible=[("only sustained load alerts", f"assert rows('SELECT minute FROM v_alert_{t} ORDER BY minute') == {[(h,) for h in hits]!r}")],
        hidden=[("new samples are evaluated", f"db.executemany('INSERT INTO {t} VALUES (?, ?)', [(20, 99), (21, 99)])\ndb.execute('INSERT INTO {t} VALUES (22, {lim})')\ndb.executemany('INSERT INTO {t} VALUES (?, ?)', [(23, 99), (24, 99), (25, 99)])\ngot = [r[0] for r in rows('SELECT minute FROM v_alert_{t}') if r[0] >= 22]\nassert got == [25], got")],
        hints=["Look at a window of the current row and the two before it.",
               "MIN(value) over ROWS 2 PRECEDING above the limit, and COUNT(*) = 3 so the first rows do not count.",
               f"SELECT minute, MIN(value) OVER (ORDER BY minute ROWS 2 PRECEDING) AS low, COUNT(*) OVER (ORDER BY minute ROWS 2 PRECEDING) AS n FROM {t}; keep n = 3 AND low > {lim}."],
        learn="turn noisy thresholds into sustained-condition alerts",
        why="A window function states the rule directly: the minimum of three samples must exceed the limit.")


@sql_family("mon-counter-rate", "monitoring performance-schema")
def _f(v):
    t = f"{v.t}_counters"
    start = v.num(1000, 9000)
    deltas = [v.num(60, 600) * 1 for _ in range(7)]
    reset = v.num(2, 5)
    cur, rows = start, [(0, start)]
    for i, d in enumerate(deltas, 1):
        cur = d if i == reset else cur + d
        rows.append((i * 60, cur))
    want = [(i * 60, round(d / 60, 2)) for i, d in enumerate(deltas, 1)]
    return dict(
        title=f"The {v.one} throughput graph shows a huge negative spike",
        symptom=f"{t} stores a counter that only goes up, sampled every 60 s. It restarts from zero when the server restarts, and the graph subtracts blindly.",
        goal="Compute per-second rates that survive a counter reset",
        ask=(f"Create view v_rate_{t}(at, per_s) for every sample after the first: the increase since the previous sample divided by the seconds between them, "
             "rounded to 2 decimals. If the value went down the server restarted: the increase is then the new value itself."),
        schema=f"CREATE TABLE {t} (at INTEGER PRIMARY KEY, value INTEGER NOT NULL);\n" + rows_sql(t, "at, value", rows),
        ref=(f"CREATE VIEW v_rate_{t} AS SELECT at, ROUND(1.0 * CASE WHEN value >= pv THEN value - pv ELSE value END / (at - pa), 2) AS per_s\n"
             f"FROM (SELECT at, value, LAG(value) OVER (ORDER BY at) AS pv, LAG(at) OVER (ORDER BY at) AS pa FROM {t}) WHERE pv IS NOT NULL;"),
        visible=[("no rate is negative", f"assert scalar('SELECT MIN(per_s) FROM v_rate_{t}') >= 0\nassert scalar('SELECT COUNT(*) FROM v_rate_{t}') == 7")],
        hidden=[("every rate is right, the reset included", f"assert rows('SELECT at, per_s FROM v_rate_{t} ORDER BY at') == {want!r}"),
                ("uneven sampling is handled", f"last = scalar('SELECT value FROM {t} ORDER BY at DESC LIMIT 1')\ndb.execute('INSERT INTO {t} VALUES (540, ?)', (last + 600,))\nassert scalar('SELECT per_s FROM v_rate_{t} WHERE at = 540') == 5.0")],
        hints=[f"Order {t} by at and look for the sample that is smaller than the one before.",
               "LAG gives the previous value and time; a CASE handles the reset.",
               f"CREATE VIEW v_rate_{t} AS SELECT at, ROUND(1.0*CASE WHEN value >= pv THEN value - pv ELSE value END/(at - pa), 2) AS per_s FROM (SELECT at, value, LAG(value) OVER (ORDER BY at) pv, LAG(at) OVER (ORDER BY at) pa FROM {t}) WHERE pv IS NOT NULL;"],
        learn="derive rates from monotonic counters and handle resets",
        why="A counter is only meaningful as a difference over time, and a drop means a restart.")


@sql_family("mon-disk-forecast", "monitoring storage")
def _f(v):
    t = f"{v.t}_disks"
    vols = [f"{g}-vol" for g in v.groups]
    rows, info = [], {}
    for i, name in enumerate(vols):
        cap = v.num(5, 9) * 100
        g = [2, 9, 0, 5][i] + v.num(0, 2) * (i != 2)
        used = v.num(200, 320)
        info[name] = (cap, used + 6 * g, g)
        rows += [(name, d, used + d * g, cap) for d in range(7)]
    want = sorted(((n, round((c - u) / g, 1)) for n, (c, u, g) in info.items() if g > 0), key=lambda x: (x[1], x[0]))
    return dict(
        title=f"Which {v.one} volume fills first?",
        symptom=f"{t} has seven daily size samples per volume. The alert only looks at percent used today and misses fast growth.",
        goal="Forecast days until each volume is full",
        ask=(f"Create view v_full_{t}(volume, days_left) for volumes that are growing: growth per day = (last - first) / days between them, "
             "days_left = (capacity - latest used) / growth, 1 decimal. Soonest first (ties by volume name); volumes that do not grow are left out."),
        schema=f"CREATE TABLE {t} (volume TEXT NOT NULL, day INTEGER NOT NULL, used_gb INTEGER NOT NULL, cap_gb INTEGER NOT NULL, PRIMARY KEY (volume, day));\n" + rows_sql(t, "volume, day, used_gb, cap_gb", rows),
        ref=(f"CREATE VIEW v_full_{t} AS SELECT volume, ROUND((cap - last) / growth, 1) AS days_left FROM (\n"
             f"  SELECT volume, MAX(cap_gb) AS cap, MAX(used_gb) AS last, 1.0 * (MAX(used_gb) - MIN(used_gb)) / (MAX(day) - MIN(day)) AS growth\n"
             f"  FROM {t} GROUP BY volume) WHERE growth > 0 ORDER BY days_left, volume;"),
        visible=[("flat volumes are left out", f"assert scalar('SELECT COUNT(*) FROM v_full_{t}') == {len(want)}")],
        hidden=[("forecast and order", f"got = rows('SELECT volume, days_left FROM v_full_{t}')\nassert [g[0] for g in got] == {[n for n, _ in want]!r}, got\nassert all(abs(g[1] - w) < 0.11 for g, w in zip(got, {[d for _, d in want]!r})), got")],
        hints=["Group by volume: first and last day, first and last size.",
               "growth = change / days; guard against zero growth before dividing.",
               f"GROUP BY volume with MAX(used_gb) - MIN(used_gb) over MAX(day) - MIN(day), then (cap - latest)/growth, WHERE growth > 0 ORDER BY days_left."],
        learn="forecast capacity from the growth rate",
        why="Time until full depends on free space and growth, not on the current percentage.")


@sql_family("pool-sizing", "pooling")
def _f(v):
    t = f"{v.t}_pools"
    max_conn, reserved = v.pick([(200, 20), (150, 10), (300, 30), (100, 10)])
    budget = max_conn - reserved
    apps = [f"{v.one}-{x}" for x in ("api", "worker", "report", "admin")]
    inst = [v.num(3, 6), v.num(2, 4), v.num(1, 3), 1]
    need = [budget // (3 * inst[0]) - 1, budget // (5 * inst[1]), 4, 2]
    rows = [(a, i, budget // 4, n) for a, i, n in zip(apps, inst, need)]
    sets = "".join(f"UPDATE {t} SET pool_size = {n} WHERE app = '{a}';\n" for a, n in zip(apps, need))
    return dict(
        title=f"'Too many connections': the {v.one} pools add up to more than the server allows",
        symptom=f"The server allows {max_conn} connections and reserves {reserved} for operators. Each application instance opens its own pool ({t}).",
        goal="Size every pool so the total fits and every app keeps its minimum",
        ask=(f"UPDATE pool_size in {t} so that SUM(instances * pool_size) <= {budget} and every app's pool_size is at least its min_size. "
             "Do not change instances or min_size."),
        schema=f"CREATE TABLE {t} (app TEXT PRIMARY KEY, instances INTEGER NOT NULL, pool_size INTEGER NOT NULL, min_size INTEGER NOT NULL);\n" + rows_sql(t, "app, instances, pool_size, min_size", rows),
        ref=sets,
        visible=[("the total fits the server", f"assert scalar('SELECT SUM(instances * pool_size) FROM {t}') <= {budget}")],
        hidden=[("every app keeps its minimum", f"assert rows('SELECT app FROM {t} WHERE pool_size < min_size') == []"),
                ("instances and minimums are unchanged", f"assert rows('SELECT app, instances, min_size FROM {t} ORDER BY app') == orig().execute('SELECT app, instances, min_size FROM {t} ORDER BY app').fetchall()")],
        hints=[f"SELECT SUM(instances * pool_size) FROM {t} and compare with {max_conn} - {reserved}.",
               "The server sees instances x pool_size per app; start from the minimums and check the sum.",
               f"UPDATE {t} SET pool_size = min_size; then verify SUM(instances*pool_size) <= {budget}."],
        learn="budget connection pools across application instances",
        why="Pools multiply by instance count; the sum, not each pool, has to fit under max connections.")


@sql_family("pool-idle", "pooling locks monitoring")
def _f(v):
    t = f"{v.t}_backends"
    lim = v.pick([120, 300, 600])
    apps = [f"{v.one}-{x}" for x in ("api", "worker", "cron")]
    rows = []
    for i in range(1, 13):
        st = v.pick(["active", "idle", "idle in transaction", "idle in transaction"])
        rows.append((100 + i, v.pick(apps), st, v.num(1, lim * 2), 0))
    rows[0] = (101, apps[0], "idle in transaction", lim + 30, 0)
    rows[1] = (102, apps[1], "idle", lim * 3, 0)
    rows[2] = (103, apps[2], "active", lim * 4, 0)
    bad = [(r[0],) for r in rows if r[2] == "idle in transaction" and r[3] > lim]
    return dict(
        title=f"Leaked transactions hold the {v.one} connection pool",
        symptom=f"{t} shows the server sessions. Some have been 'idle in transaction' for minutes and hold locks and pool slots.",
        goal="Mark only the leaked sessions for termination and report them per application",
        ask=(f"Set terminate = 1 for sessions that are 'idle in transaction' for more than {lim} seconds (seconds column), and create view "
             f"v_leaks_{t}(app, leaked) counting the marked sessions per app. Do not mark idle or active sessions."),
        schema=f"CREATE TABLE {t} (pid INTEGER PRIMARY KEY, app TEXT NOT NULL, state TEXT NOT NULL, seconds INTEGER NOT NULL, terminate INTEGER NOT NULL);\n" + rows_sql(t, "pid, app, state, seconds, terminate", rows),
        ref=(f"UPDATE {t} SET terminate = 1 WHERE state = 'idle in transaction' AND seconds > {lim};\n"
             f"CREATE VIEW v_leaks_{t} AS SELECT app, COUNT(*) AS leaked FROM {t} WHERE terminate = 1 GROUP BY app;"),
        visible=[("leaked sessions are marked", f"assert scalar('SELECT terminate FROM {t} WHERE pid = 101') == 1")],
        hidden=[("exactly the leaks", f"assert rows('SELECT pid FROM {t} WHERE terminate = 1 ORDER BY pid') == {bad!r}"),
                ("the per-app counts match", f"assert sorted(rows('SELECT app, leaked FROM v_leaks_{t}')) == sorted(rows('SELECT app, COUNT(*) FROM {t} WHERE terminate = 1 GROUP BY app'))")],
        hints=["'idle' is a free connection; 'idle in transaction' is one that never finished.",
               f"Both conditions are needed: the state and more than {lim} seconds.",
               f"UPDATE {t} SET terminate = 1 WHERE state = 'idle in transaction' AND seconds > {lim}; then a GROUP BY app view."],
        learn="tell idle connections from idle transactions",
        why="Only open transactions hold locks and pinned pool slots; idle connections are healthy.")


@sql_family("pool-queue", "pooling monitoring")
def _f(v):
    t = f"{v.t}_requests"
    size = v.num(2, 3)
    reqs, t0 = [], 0
    for i in range(1, 10):
        t0 += v.num(0, 4)
        reqs.append((i, t0, t0 + v.num(5, 14)))
    ev = sorted([(a, 1) for _, a, _ in reqs] + [(b, -1) for _, _, b in reqs], key=lambda x: (x[0], x[1]))
    cur = peak = 0
    for _, d in ev:
        cur += d
        peak = max(peak, cur)
    return dict(
        title=f"How big does the {v.one} pool really need to be?",
        symptom=f"{t} logs when each request held a connection (start_s inclusive, end_s exclusive). The pool is {size} and requests time out waiting.",
        goal="Compute the peak concurrency and set the pool to it",
        ask=(f"Create view v_peak_{t}(peak) with the highest number of requests holding a connection at the same moment (a request ending at second s "
             f"does not overlap one starting at s). Then set {t}_pool.size to that number."),
        schema=(f"CREATE TABLE {t} (id INTEGER PRIMARY KEY, start_s INTEGER NOT NULL, end_s INTEGER NOT NULL);\n{rows_sql(t, 'id, start_s, end_s', reqs)}\n"
                f"CREATE TABLE {t}_pool (size INTEGER NOT NULL);\nINSERT INTO {t}_pool VALUES ({size - 1});"),
        ref=(f"CREATE VIEW v_peak_{t} AS SELECT MAX(n) AS peak FROM (SELECT (SELECT COUNT(*) FROM {t} b WHERE b.start_s <= a.start_s AND b.end_s > a.start_s) AS n FROM {t} a);\n"
             f"UPDATE {t}_pool SET size = (SELECT peak FROM v_peak_{t});"),
        visible=[("the pool matches the measured peak", f"assert scalar('SELECT size FROM {t}_pool') == {peak}")],
        hidden=[("the view measures the peak", f"assert scalar('SELECT peak FROM v_peak_{t}') == {peak}"),
                ("back-to-back requests do not overlap", f"db.execute('DELETE FROM {t}')\ndb.execute('INSERT INTO {t} VALUES (1, 0, 5), (2, 5, 9), (3, 9, 12)')\nassert scalar('SELECT peak FROM v_peak_{t}') == 1")],
        hints=["Concurrency only rises when a request starts.",
               "For each start time count the requests with start_s <= that time and end_s > that time; take the maximum.",
               f"SELECT MAX(n) FROM (SELECT (SELECT COUNT(*) FROM {t} b WHERE b.start_s <= a.start_s AND b.end_s > a.start_s) AS n FROM {t} a);"],
        learn="size a pool from measured concurrency",
        why="The pool must cover the peak number of simultaneous holders, which is measured at request starts.")

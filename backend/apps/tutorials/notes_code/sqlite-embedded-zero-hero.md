reading: The SQLite documentation at sqlite.org.

@@ 1 Embedded database fundamentals
== why
Most databases are a program you connect to. PostgreSQL and MySQL run as server processes, listen on a socket, check your password and answer requests. SQLite is different: it is a C library that your program links against. When your code runs a query, a function call inside your own process reads and writes an ordinary file. There is nothing to start, no port to open and no account to create.

That design solves a specific problem. A phone app, a browser, a car head unit or a command-line tool needs to keep structured data safely, survive a crash and search it quickly, but cannot ask its user to run a database server. Before SQLite, programs invented private file formats and discovered, usually after a power cut, that writing a file safely is hard. SQLite gives them SQL, indexes and atomic transactions in exchange for one dependency.

It matters because the choice shapes your whole architecture. Queries have no network round trip, so many small queries are cheap. On the other hand, the file must be reachable through the local filesystem, and only one connection can write at any moment. A learner who understands those two facts can predict most of what SQLite is good and bad at: excellent for an application that owns its data, poor as a shared server for many machines that all write.
== inside
A statement passes through several layers. The tokenizer and parser turn SQL text into a tree. The code generator, which includes the query planner, turns the tree into bytecode. A small virtual machine executes that bytecode one instruction at a time. The virtual machine asks the B-tree layer for rows; the B-tree layer asks the pager for pages; the pager reads and writes the file through the VFS, the thin layer that hides operating system differences.

The file is an array of fixed-size pages, 4096 bytes by default. Page 1 starts with a 100-byte header whose first bytes spell `SQLite format 3`, and it holds the root of the schema table, which records every table and index and the page where each one starts. Each table is its own B-tree, keyed by a 64-bit rowid.

| Part | Server database | SQLite |
|---|---|---|
| Where queries run | A separate server process | Inside your process |
| Access control | Users and grants | Filesystem permissions |
| Concurrent writers | Many | One at a time per database |
| Setup | Install, configure, start | Link the library, open a path |
| Moving the data | Dump and restore | Copy the file safely |

> **Key idea:** the pager is where safety lives. Before it changes a page it arranges, through a rollback journal or a write-ahead log, to be able to undo or redo the change, so a crash leaves either the old database or the new one and never a mixture.
== diagram
type: layers
title: From SQL text to bytes on disk
- Parser: turns the SQL string into a syntax tree and reports syntax errors
- Planner and code generator: picks indexes and emits bytecode
- Virtual machine: runs the bytecode and produces result rows
- B-tree: finds and stores rows in table and index trees
- Pager: caches pages, locks the file and manages the journal
- VFS and file: reads and writes fixed-size pages through the operating system
== examples
### A database with no server
The `sqlite3` shell links the same library your application would. Give it no file and the database lives in memory.

```sql
CREATE TABLE note(id INTEGER PRIMARY KEY, body TEXT);
INSERT INTO note(body) VALUES ('buy milk'), ('call Sam');
SELECT id, body FROM note;
PRAGMA page_size;
```

```output
1|buy milk
2|call Sam
4096
```

### The database is one file
Here one process creates the file and exits, and another opens it afterwards. The file starts with a readable magic string and is exactly two pages: one for the schema and one for the table.

```bash
sqlite3 app.db "CREATE TABLE t(x); INSERT INTO t VALUES (1),(2),(3);"
head -c 15 app.db; echo
wc -c < app.db
sqlite3 app.db "SELECT sum(x) FROM t;"
```

```output
SQLite format 3
8192
6
```

### Two connections, one truth
Connections do not share uncommitted changes, even inside one program. Python opens a transaction before the insert, so the reader sees nothing until the commit.

```python
import sqlite3

writer = sqlite3.connect("shop.db")
writer.execute("CREATE TABLE sale(amount INTEGER)")
writer.commit()
reader = sqlite3.connect("shop.db")

writer.execute("INSERT INTO sale VALUES (50)")
print("before commit:", reader.execute("SELECT count(*) FROM sale").fetchone()[0])
writer.commit()
print("after commit:", reader.execute("SELECT count(*) FROM sale").fetchone()[0])
```

```output
before commit: 0
after commit: 1
```
== fail
**1. Error: unable to open database file**

Cause: the directory in the path does not exist, or the process may not write to it. SQLite creates a missing file but never a missing directory.

Fix: create the directory first, check its permissions, and pass an absolute path so the result does not depend on the working directory.

**2. The program runs but the tables are empty or "no such table: note"**

Cause: a relative path was resolved against a different working directory, so SQLite silently created a new empty database there.

Fix: build the path from a known base directory. To refuse creation, open a URI with `mode=rw`, for example `sqlite3.connect("file:app.db?mode=rw", uri=True)`.

**3. Error: file is not a database**

Cause: the path points at something else, such as a CSV, a truncated download or an encrypted database opened without its key.

Fix: check the first 16 bytes of the file for the `SQLite format 3` header, then restore from a known good copy if it is damaged.

**4. Writes are lost after the script ends**

Cause: Python's `sqlite3` module opened a transaction for your insert and the program exited without calling `commit()`.

Fix: call `commit()`, or wrap writes in `with connection:` which commits on success and rolls back on an exception.
== practice
Create a file database with a `contact` table and add three rows from the shell. Then read them from a Python script that uses `mode=rw`. You have succeeded when the script prints three rows, and when changing the filename to one that does not exist raises `unable to open database file` instead of creating an empty file.
== real
SQLite ships inside Android, iOS, the major browsers and a great many desktop applications. Teams use it as an application file format, as a local cache of data fetched from a server, as the store for device settings and telemetry, and for test fixtures. Server-side use is reasonable when one machine owns the data and reads dominate; several web frameworks support it for small and medium sites.

The questions asked before adopting it are practical. Will more than one host need to write? If so, choose a server database. Is the file on a network filesystem? The SQLite documentation warns against that, because locking on network filesystems is often unreliable. Who backs the file up, and with which method? A plain copy of a database that is being written can be corrupt, which is why later lessons use the backup API.
== quiz
? What actually executes your query when you use SQLite?
+ Library code running inside your own process
- A background daemon that SQLite starts on first use
- A server listening on a local socket
- The operating system kernel
= SQLite is linked into the application, so queries are function calls with no separate process.
? A script opens "data.db" with a relative path and finds no tables, although the data exists. What is the likely reason?
+ It ran from another directory and created a new empty file there
- SQLite hides tables from new connections until they are granted
- The tables are only loaded after PRAGMA page_size is read
- The file was locked, and locked files appear empty
= Opening a path that does not exist creates a database, so the wrong working directory looks like lost data.
? Which workload is the weakest fit for SQLite?
+ Many application servers on different machines writing to one database
- A mobile app storing its user's records
- A command-line tool keeping a local index
- A single web server that mostly reads
= Writers must share a local filesystem and take turns, which suits one host and not a fleet of writers.
? What is the role of the pager?
+ It reads, caches and safely writes fixed-size pages
- It splits query results into screens for the client
- It parses SQL into bytecode
- It assigns user permissions to tables
= The pager handles page caching, locking and journaling beneath the B-tree layer.
? Why can a reader on a second connection not see an uncommitted insert?
+ Changes become visible to other connections only at commit
- The second connection caches the schema forever
- Inserts are queued until the first connection closes
- Python connections each use a private copy of the file
= Transaction isolation hides unfinished work from other connections.

@@ 2 Schema design and constraints
== why
A database is the last place that sees every write. Application checks can be bypassed by a second script, an old app version or a manual fix at midnight, while a constraint in the schema applies to all of them. Good schema design turns rules such as "every order has a customer" or "stock never goes negative" into things the database refuses to break.

SQLite needs particular care here because two of its defaults surprise people coming from other systems. First, a column type is mostly a preference, not a rule: an `INTEGER` column will happily keep the text `forty`. Second, foreign key constraints are parsed but not enforced until a connection turns them on. Neither is a bug. Both exist so that very old database files keep working.

The tools that close those gaps are `STRICT` tables, `CHECK`, `NOT NULL`, `UNIQUE` and `PRAGMA foreign_keys`. Learning them early is far cheaper than cleaning bad rows later, because a column that already contains mixed types cannot be trusted by sorting, arithmetic or indexes.
== inside
Every value carries its own storage class: NULL, INTEGER, REAL, TEXT or BLOB. A column has a type affinity derived from the declared type name. On insert, SQLite tries to convert the value toward the affinity when the conversion is lossless, and otherwise stores the value as it arrived. So `'42'` entering an integer column becomes the number 42, while `'forty'` stays text.

| Declared type contains | Affinity | Stores `'42'` as |
|---|---|---|
| INT | INTEGER | integer |
| CHAR, CLOB or TEXT | TEXT | text |
| BLOB or no type | BLOB | text, unchanged |
| REAL, FLOA or DOUB | REAL | real |
| anything else | NUMERIC | integer |

A `STRICT` table (SQLite 3.37 and later) replaces this leniency with an error, and allows only INT, INTEGER, REAL, TEXT, BLOB and ANY as types. A column declared exactly `INTEGER PRIMARY KEY` is special: it is the rowid itself, so it costs no extra index.

Constraints are checked as each row is written. `UNIQUE` and non-rowid primary keys are enforced by an automatic index. Foreign keys are checked against the parent table when enabled, at statement end by default, or at commit when declared `DEFERRABLE INITIALLY DEFERRED`.

> **Warning:** `PRAGMA foreign_keys = ON` applies to one connection only. Run it every time you open the database, and outside any transaction, because inside one it silently does nothing.
== diagram
type: flow
title: What happens to an inserted value
- Receive value: the statement supplies a value with its own storage class
- Apply affinity: convert it toward the column type if that loses nothing
- Check strictness: a STRICT table rejects a value of the wrong type
- Test row rules: NOT NULL and CHECK are evaluated for the new row
- Probe indexes: UNIQUE and PRIMARY KEY look for an existing key
- Verify references: enabled foreign keys require a matching parent row
== examples
### Affinity in action
One integer column, four inputs, and the storage class each one ends up with.

```sql
CREATE TABLE loose(n INTEGER);
INSERT INTO loose VALUES ('42'), ('forty'), (3.0), (3.5);
SELECT n, typeof(n) FROM loose;
```

```output
42|integer
forty|text
3|integer
3.5|real
```

### Make the database say no
A STRICT table with row rules rejects each bad write and names the rule that failed.

```python
import sqlite3

db = sqlite3.connect(":memory:")
db.execute("""CREATE TABLE item(
  sku TEXT NOT NULL UNIQUE,
  qty INTEGER NOT NULL CONSTRAINT qty_not_negative CHECK (qty >= 0)
) STRICT""")
db.execute("INSERT INTO item VALUES ('A1', 5)")

for row in [("A2", "lots"), ("A1", 1), (None, 1), ("A3", -4)]:
    try:
        db.execute("INSERT INTO item VALUES (?, ?)", row)
    except sqlite3.IntegrityError as error:
        print(error)
```

```output
cannot store TEXT value in INTEGER column item.qty
UNIQUE constraint failed: item.sku
NOT NULL constraint failed: item.sku
CHECK constraint failed: qty_not_negative
```

### Turn references on
The same orphan insert succeeds with enforcement off and fails with it on. A cascading delete then removes the children.

```python
import sqlite3

db = sqlite3.connect(":memory:", isolation_level=None)
db.execute("CREATE TABLE author(id INTEGER PRIMARY KEY)")
db.execute("CREATE TABLE book(author_id INTEGER REFERENCES author(id) ON DELETE CASCADE)")
print("enforced:", db.execute("PRAGMA foreign_keys").fetchone()[0])
db.execute("INSERT INTO book VALUES (99)")
print("orphan accepted")

db.execute("DELETE FROM book")
db.execute("PRAGMA foreign_keys = ON")
try:
    db.execute("INSERT INTO book VALUES (99)")
except sqlite3.IntegrityError as error:
    print(error)
db.execute("INSERT INTO author VALUES (1)")
db.execute("INSERT INTO book VALUES (1)")
db.execute("DELETE FROM author")
print("books left:", db.execute("SELECT count(*) FROM book").fetchone()[0])
```

```output
enforced: 0
orphan accepted
FOREIGN KEY constraint failed
books left: 0
```
== fail
**1. Sums and sorting give strange results**

Cause: a column with integer affinity holds some text values, and text sorts after all numbers.

Fix: find them with `SELECT rowid, n FROM t WHERE typeof(n) <> 'integer'`, repair the rows, then rebuild the table as `STRICT` or add `CHECK (typeof(n) = 'integer')`.

**2. FOREIGN KEY constraint failed**

Cause: a child row points at a parent that does not exist, or a parent with children is deleted while the key has no `ON DELETE` action.

Fix: insert parents first inside one transaction, or declare the key deferrable. To audit data written while enforcement was off, run `PRAGMA foreign_key_check`.

**3. foreign key mismatch - "child" referencing "parent"**

Cause: the referenced columns are not the parent's primary key and have no unique index.

Fix: add a `UNIQUE` index on exactly the referenced columns, or reference the primary key.

**4. unknown datatype for t.created: "DATETIME"**

Cause: a STRICT table accepts only its short list of type names.

Fix: store timestamps as `TEXT` in ISO 8601 form or as `INTEGER` Unix seconds, and add a CHECK if the format matters.
== practice
Design `member` and `loan` tables for a small library. Require a unique email, forbid a return date earlier than the loan date, and cascade nothing: deleting a member with open loans must fail. Prove it by writing one insert or delete that violates each rule. The task is complete when every one raises an error that names the rule.
== real
Production SQLite schemas usually declare `STRICT` for new tables, run `PRAGMA foreign_keys = ON` in the single function that opens connections, and name important constraints so that logs are readable. Money is stored as integer minor units, since `REAL` is binary floating point. Booleans are integers with a `CHECK (flag IN (0, 1))`.

Changing a constraint later is not a simple `ALTER TABLE`; it means creating a new table and copying the rows. That is why reviewers look hard at the first version of a schema that will be installed on thousands of devices: every mistake must be migrated on each of them, including the ones that have been offline for a year.
== quiz
? An ordinary (not STRICT) INTEGER column receives the text 'seven'. What happens?
+ The value is stored as text
- The insert fails with a type error
- The value is stored as 0
- The value is stored as NULL
= Affinity converts only when nothing is lost; otherwise the original value is kept.
? Orphan rows appear although the schema declares REFERENCES. What should you check first?
+ Whether each connection enables PRAGMA foreign_keys
- Whether the parent table has an AUTOINCREMENT key
- Whether the child table has been analyzed
- Whether the database file uses 4096-byte pages
= Enforcement is off by default and is a per-connection setting.
? Which column declaration makes the column an alias for the rowid?
+ id INTEGER PRIMARY KEY
- id INT PRIMARY KEY
- id BIGINT PRIMARY KEY
- id TEXT PRIMARY KEY
= Only the exact type name INTEGER with PRIMARY KEY becomes the rowid.
? Why prefer integer cents to REAL for money?
+ Binary floating point cannot represent many decimal amounts exactly
- REAL columns cannot be indexed
- REAL values are stored as text on disk
- SUM ignores REAL values
= Rounding error accumulates in floating point, while integers add exactly.
? How is a UNIQUE constraint enforced?
+ Through an index that SQLite creates automatically
- By scanning the whole table on every insert
- By a trigger you must write yourself
- Only when ANALYZE has been run
= The automatic index lets SQLite find an existing key quickly and reject the duplicate.

@@ 3 WAL mode and concurrency
== why
In SQLite's original rollback journal mode, a writer that is committing must lock out every reader. For a desktop tool that is unnoticeable. For a web application, or an app with a background sync thread and a scrolling list, it produces stalls and `database is locked` errors.

Write-ahead logging changes the arrangement. Instead of editing the main file and keeping the old pages elsewhere, the writer leaves the main file alone and appends new page versions to a second file, the WAL. Readers keep reading the version that existed when their transaction started, while the writer continues. Readers no longer block the writer and the writer no longer blocks readers.

One limit remains: there is still only one writer at a time. WAL is not a way to get parallel writes. It is a way to stop reads and writes getting in each other's way, and to make commits cheaper. Knowing which problem it solves tells you what to do about lock errors that survive the switch, namely shorter write transactions and a busy timeout.
== inside
A commit in WAL mode appends changed pages to `app.db-wal` as frames, with the last frame of the transaction marked as a commit. A shared memory file, `app.db-shm`, holds an index from page number to the newest frame, so readers need not scan the log.

When a read transaction starts it notes the last committed frame, its end mark. For each page it wants, it uses the newest frame at or before that mark, and falls back to the main file. Later commits are invisible to it, which is snapshot isolation.

A checkpoint copies frames back into the main file. By default SQLite attempts one when the log reaches 1000 pages. A checkpoint cannot copy past the oldest active reader's end mark, so a reader that never finishes lets the log grow without limit.

| Behaviour | Rollback journal | WAL |
|---|---|---|
| Reader while writer commits | Blocked | Continues |
| Writer while readers are active | Cannot commit | Commits |
| Simultaneous writers | One | One |
| Extra files | `-journal` during a write | `-wal` and `-shm` |
| Network filesystem | Discouraged | Does not work |

> **Note:** journal mode WAL is stored in the database file and persists. `busy_timeout` and `synchronous` are settings of each connection and must be set every time.
== diagram
type: flow
title: Life of a change in WAL mode
- Begin write: one connection takes the write lock
- Append frames: new page versions go to the end of the WAL
- Commit mark: the final frame is flagged and the index is updated
- Readers choose: each reader uses frames up to its own end mark
- Checkpoint: finished frames are copied back into the database file
- Reuse log: once no reader needs it, the WAL is written from the start again
== examples
### Switch on WAL
The pragma returns the mode that is now in force, and the setting is still there for the next process.

```bash
sqlite3 app.db "PRAGMA journal_mode=WAL;"
sqlite3 app.db "CREATE TABLE t(x); PRAGMA journal_mode;"
```

```output
wal
wal
```

### A reader keeps its snapshot
The reader starts a transaction and reads. The writer commits, yet the reader still sees its original view until it ends the transaction.

```python
import sqlite3

def connect():
    return sqlite3.connect("feed.db", isolation_level=None, timeout=0)

writer = connect()
writer.execute("PRAGMA journal_mode=WAL")
writer.execute("CREATE TABLE post(n INTEGER)")
reader = connect()
count = lambda: reader.execute("SELECT count(*) FROM post").fetchone()[0]

reader.execute("BEGIN")
print("snapshot:", count())
writer.execute("INSERT INTO post VALUES (1)")
print("same transaction:", count())
reader.execute("COMMIT")
print("new transaction:", count())
```

```output
snapshot: 0
same transaction: 0
new transaction: 1
```

### Still one writer, then a checkpoint
A second writer is refused while the first holds the lock. `BEGIN IMMEDIATE` asks for the lock at the start, so the refusal happens before any work is done. A truncating checkpoint then empties the log.

```python
import os
import sqlite3

def connect():
    return sqlite3.connect("jobs.db", isolation_level=None, timeout=0)

first = connect()
first.execute("PRAGMA journal_mode=WAL")
first.execute("CREATE TABLE job(n INTEGER)")
second = connect()

first.execute("BEGIN IMMEDIATE")
try:
    second.execute("BEGIN IMMEDIATE")
except sqlite3.OperationalError as error:
    print("second writer:", error)
first.execute("INSERT INTO job VALUES (1)")
first.execute("COMMIT")

print("checkpoint:", first.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())
print("wal bytes:", os.path.getsize("jobs.db-wal"))
```

```output
second writer: database is locked
checkpoint: (0, 0, 0)
wal bytes: 0
```
== fail
**1. database is locked**

Cause: another connection holds the write lock for longer than this connection is willing to wait. With `busy_timeout` at zero it does not wait at all.

Fix: set `PRAGMA busy_timeout = 5000`, keep write transactions short, and never wait for a network call or user input while one is open.

**2. database is locked, immediately, despite a busy timeout**

Cause: a transaction started as a reader and tried to write after another connection had committed. Its snapshot is stale, so waiting cannot help and SQLite fails at once with the extended code `SQLITE_BUSY_SNAPSHOT`.

Fix: start transactions that will write with `BEGIN IMMEDIATE`, and retry the whole transaction if it fails.

**3. The -wal file grows to many gigabytes**

Cause: a long-running or forgotten read transaction stops checkpoints from finishing, or write traffic never leaves a gap.

Fix: end read transactions promptly, close idle cursors, and run `PRAGMA wal_checkpoint(TRUNCATE)` during a quiet period.

**4. Data is missing after copying only app.db**

Cause: recent commits were still in `app.db-wal` and had not been checkpointed.

Fix: copy with `.backup` or `VACUUM INTO`, which read through the log. Do not delete a `-wal` file by hand.
== practice
Write two Python connections against one WAL database. Hold a read transaction open on one while the other inserts 2000 rows in separate commits, then print the size of the `-wal` file. End the reader, run a truncating checkpoint and print the size again. Success means a large first number and a second number of zero.
== real
Server applications that use SQLite almost always enable WAL, set a busy timeout of a few seconds and set `synchronous=NORMAL`. With NORMAL in WAL mode the database stays consistent after a power failure, but the most recent commits may be rolled back; use `FULL` when a confirmed write must survive.

A common design funnels all writes through one connection or one queue inside the application and gives readers their own pool. That turns lock contention into ordinary queueing, which is easy to measure. Operators watch the size of the WAL file as a health signal, because steady growth nearly always means a reader that never ends.
== quiz
? What does WAL mode change about concurrency?
+ Readers and the single writer can proceed at the same time
- Any number of writers can commit at once
- Readers see uncommitted data for speed
- Locks are removed entirely
= The writer appends to a log while readers use their snapshot, but writers still take turns.
? The WAL file keeps growing. What is the most likely cause?
+ A read transaction that stays open and pins old frames
- Too many indexes on an empty table
- A busy timeout that is set too high
- Using BEGIN IMMEDIATE for writes
= A checkpoint cannot pass the oldest reader's end mark.
? Why does BEGIN IMMEDIATE help a transaction that reads and then writes?
+ It takes the write lock before reading, so the snapshot cannot go stale
- It lets two writers share the lock
- It skips writing to the WAL
- It disables checkpoints until commit
= A deferred transaction can discover too late that someone else committed.
? Which statement about PRAGMA journal_mode=WAL is true?
+ The mode is recorded in the database and survives reconnecting
- It must be run by every connection before each query
- It only affects the connection until it closes
- It requires a server restart
= WAL is a persistent property of the database file.
? Why is copying just the main file risky for a live WAL database?
+ Committed changes may still exist only in the WAL
- The main file is encrypted while WAL is on
- The main file contains only indexes
- Copying deletes the shared memory index
= Until a checkpoint, the newest versions of pages live in the log.

@@ 4 Indexes and query plans
== why
Without an index, finding the orders of one customer means reading every order. That is fine for a hundred rows and painful for ten million. An index is a second B-tree sorted by the columns you search on, so SQLite can jump to the matching entries instead of examining everything.

Indexes are not free. Each one takes space and must be updated by every insert, delete and relevant update. An index nobody uses is pure cost, and an index on the wrong columns looks helpful in the schema while doing nothing for the query. So the skill is not "add indexes" but "read the plan, then add the one the query needs".

SQLite tells you what it intends to do through `EXPLAIN QUERY PLAN`. It is the most useful performance habit you can form: run it on any query that matters, before and after a change, and believe it over intuition.
== inside
A table is a B-tree keyed by rowid, holding whole rows in its leaves. An index is a separate B-tree whose keys are the indexed column values followed by the rowid. A lookup searches the index, reads each matching rowid, then searches the table again for the full row. If the index already contains every column the query uses, that second search is skipped, and the index is called covering.

A multi-column index is sorted by the first column, then the second within equal firsts, and so on, like a phone book ordered by surname and then given name. It can serve conditions on a leftmost prefix: equality on the first columns, then at most one range. A condition on the second column alone generally cannot use it.

| Plan text | Meaning |
|---|---|
| `SCAN orders` | Read every row |
| `SEARCH ... USING INDEX` | Seek in the index, then fetch rows |
| `SEARCH ... USING COVERING INDEX` | Answer from the index alone |
| `USING INTEGER PRIMARY KEY` | Seek directly by rowid |
| `USE TEMP B-TREE FOR ORDER BY` | Sort the results separately |

> **Tip:** without statistics the planner guesses how selective each index is. Running `ANALYZE` records real figures in `sqlite_stat1`, and `PRAGMA optimize` keeps them reasonably fresh.
== diagram
type: flow
title: An indexed lookup
- Plan: match WHERE and ORDER BY against the available indexes
- Seek index: descend the index B-tree to the first matching key
- Walk entries: read neighbouring entries while the key still matches
- Fetch row: use each rowid to search the table tree
- Skip fetch: a covering index returns values without touching the table
== examples
### From scan to search
The same query, before and after an index. No rows are needed to see the plan change.

```sql
CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER, status TEXT, total INTEGER, note TEXT);
EXPLAIN QUERY PLAN SELECT note FROM orders WHERE customer_id = 7;
CREATE INDEX idx_customer ON orders(customer_id);
EXPLAIN QUERY PLAN SELECT note FROM orders WHERE customer_id = 7;
```

```output
QUERY PLAN
`--SCAN orders
QUERY PLAN
`--SEARCH orders USING INDEX idx_customer (customer_id=?)
```

### Column order and covering
This index covers the first query. The second filters on a column that is not leftmost and asks for a column the index lacks, so it scans.

```sql
CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER, status TEXT, total INTEGER, note TEXT);
CREATE INDEX idx_cust_status_total ON orders(customer_id, status, total);
EXPLAIN QUERY PLAN SELECT total FROM orders WHERE customer_id = 7 AND status = 'open';
EXPLAIN QUERY PLAN SELECT note FROM orders WHERE status = 'open';
```

```output
QUERY PLAN
`--SEARCH orders USING COVERING INDEX idx_cust_status_total (customer_id=? AND status=?)
QUERY PLAN
`--SCAN orders
```

### Remove the sort step
An index on the filter column alone leaves SQLite to sort. Adding the sort column as the second key delivers rows already in order.

```sql
CREATE TABLE msg(id INTEGER PRIMARY KEY, room INTEGER, sent_at TEXT, body TEXT);
CREATE INDEX idx_room ON msg(room);
EXPLAIN QUERY PLAN SELECT body FROM msg WHERE room = 3 ORDER BY sent_at;
DROP INDEX idx_room;
CREATE INDEX idx_room_time ON msg(room, sent_at);
EXPLAIN QUERY PLAN SELECT body FROM msg WHERE room = 3 ORDER BY sent_at;
```

```output
QUERY PLAN
|--SEARCH msg USING INDEX idx_room (room=?)
`--USE TEMP B-TREE FOR ORDER BY
QUERY PLAN
`--SEARCH msg USING INDEX idx_room_time (room=?)
```
== fail
**1. The index exists but the plan says SCAN**

Cause: the column is wrapped in a function or expression, such as `WHERE lower(email) = ?`, and the index is on the raw column.

Fix: create an index on the same expression, `CREATE INDEX i ON users(lower(email))`, and write the query with that exact expression.

**2. A LIKE 'abc%' search scans the table**

Cause: `LIKE` is case-insensitive by default, while an ordinary index uses case-sensitive `BINARY` ordering.

Fix: index the column `COLLATE NOCASE`, or express the prefix as a range: `name >= 'abc' AND name < 'abd'`.

**3. UNIQUE constraint failed: users.email while creating an index**

Cause: `CREATE UNIQUE INDEX` found duplicate values already in the table.

Fix: list them with `SELECT email, count(*) FROM users GROUP BY email HAVING count(*) > 1`, decide which rows to keep, then build the index.

**4. The planner picks a poor index**

Cause: it has no statistics, so it cannot know that `status` has two values and `customer_id` has thousands.

Fix: run `ANALYZE`. Drop indexes that no important query uses.
== practice
Create a table with 5000 generated rows using a recursive CTE, then write a query that filters on two columns and sorts by a third. Record the plan. Add one index that removes both the scan and the temporary sort. You know it worked when the plan has a single `SEARCH` line and no `TEMP B-TREE`.
== real
Teams keep the handful of queries that dominate an application in a test that runs `EXPLAIN QUERY PLAN` and fails if a large table is scanned. That catches the common regression where someone adds a condition that no index serves.

Partial indexes are a frequent production tool: `CREATE INDEX i ON job(created) WHERE done = 0` stays tiny because finished jobs leave it, and it serves the queue query that runs constantly. On devices with limited storage, removing redundant indexes matters as much as adding useful ones; an index on `(a)` is usually redundant beside one on `(a, b)`.
== quiz
? An index exists on (city, age). Which condition can seek in it most directly?
+ city = 'Oslo' AND age > 30
- age > 30
- age = 30
- age BETWEEN 20 AND 30
= A multi-column index is usable from its leftmost column.
? What makes an index covering for a query?
+ It contains every column the query reads
- It includes every row of the table
- It is declared UNIQUE
- It has been analyzed
= When all needed values are in the index, the table tree is never searched.
? What does USE TEMP B-TREE FOR ORDER BY tell you?
+ SQLite must sort the results after finding them
- The index is corrupt and being rebuilt
- A temporary table was left behind by another connection
- The sort column is stored as text
= No available index delivers rows in the requested order.
? Why can too many indexes hurt?
+ Every write must update each affected index
- Queries must read all indexes before choosing one
- SQLite allows only one index per table to be used at all times
- Indexes prevent transactions from committing
= Index maintenance adds write work and storage.
? A query uses WHERE upper(code) = 'X1' and there is an index on code. What happens?
+ The plain index cannot be used for that expression
- SQLite rewrites the function away automatically
- The query returns an error
- The index is used but returns wrong rows
= The indexed keys are raw values, not the function results.

@@ 5 Backup and migration
== why
A single-file database tempts people to back it up with `cp`. If a write is in progress, the copy can hold some old pages and some new ones, or miss the journal that makes the file consistent. The backup looks fine until the day it is restored.

Migration is the other half of the same problem. Applications change, so schemas change, and the database you must upgrade lives on a user's machine where you cannot inspect it. It may be several versions behind, because someone skipped three releases. An upgrade that assumes "the previous version" will fail for exactly those users.

SQLite provides the pieces for both: an online backup API and `VACUUM INTO` for consistent copies, `integrity_check` to prove a copy is usable, transactional DDL so a schema change can be all or nothing, and `PRAGMA user_version`, an integer in the file header for your own version number.
== inside
The backup API copies the database page by page while holding only brief read locks. If another connection modifies the source during the copy, the backup restarts or is updated so that the result is a single consistent snapshot. The shell's `.backup` command and Python's `Connection.backup` use it. `VACUUM INTO 'file'` reads one snapshot and writes a freshly packed database.

A migration system compares `user_version` with the number of steps the application knows. It runs each missing step in order, inside a transaction, and writes the new number in the same transaction. A crash leaves the old schema and the old number.

| Method | Consistent while in use | Output |
|---|---|---|
| `cp app.db` | No | Byte copy, may be corrupt |
| `.backup` | Yes | Binary database |
| `VACUUM INTO` | Yes | Compacted database |
| `.dump` | Yes | SQL text |

`ALTER TABLE` can rename a table or column, add a column and drop some columns. Other changes, such as altering a constraint, require building a new table, copying rows, dropping the old one and renaming.

> **Warning:** during a table rebuild, turn `foreign_keys` off before `BEGIN`, or dropping the old table can cascade into child tables. Run `PRAGMA foreign_key_check` before committing.
== diagram
type: flow
title: Upgrading a database from any old version
- Back up: copy the database with the backup API before changing it
- Read version: user_version says how many steps have been applied
- Select steps: take every step after that number, in order
- Apply in transaction: run the DDL and data changes together
- Record version: set user_version before the commit
- Verify: run integrity_check and foreign_key_check
== examples
### A consistent copy and a proof
Take the backup with the shell command, check it, then count the rows in it.

```bash
sqlite3 live.db "CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT); INSERT INTO t(name) VALUES ('ada'),('linus');"
sqlite3 live.db ".backup copy.db"
sqlite3 copy.db "PRAGMA integrity_check;"
sqlite3 copy.db "SELECT count(*) FROM t;"
```

```output
ok
2
```

### A dump is readable SQL
`.dump` writes the statements that rebuild the database, which is useful for moving to another system or reviewing content.

```sql
CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT);
INSERT INTO t VALUES (1, 'ada');
.dump
```

```output
PRAGMA foreign_keys=OFF;
BEGIN TRANSACTION;
CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT);
INSERT INTO t VALUES(1,'ada');
COMMIT;
```

### Upgrade from whatever version the user has
The same function brings a brand new file and a one-step-old file to version 3, applying every missing step in order.

```python
import sqlite3

STEPS = [
    "CREATE TABLE user(id INTEGER PRIMARY KEY, name TEXT)",
    "ALTER TABLE user ADD COLUMN email TEXT",
    "CREATE INDEX idx_user_email ON user(email)",
]

def migrate(db):
    start = db.execute("PRAGMA user_version").fetchone()[0]
    for version, sql in enumerate(STEPS[start:], start + 1):
        db.execute("BEGIN IMMEDIATE")
        db.execute(sql)
        db.execute(f"PRAGMA user_version = {version}")
        db.execute("COMMIT")
        print("applied step", version)

fresh = sqlite3.connect(":memory:", isolation_level=None)
migrate(fresh)

old = sqlite3.connect(":memory:", isolation_level=None)
old.execute(STEPS[0])
old.execute("PRAGMA user_version = 1")
print("upgrading old file")
migrate(old)
print("version:", old.execute("PRAGMA user_version").fetchone()[0])
```

```output
applied step 1
applied step 2
applied step 3
upgrading old file
applied step 2
applied step 3
version: 3
```
== fail
**1. database disk image is malformed**

Cause: a file copied while being written, a deleted or mismatched journal, or failing storage.

Fix: restore from a verified backup. If none exists, try the shell's `.recover` command into a new database and check what was salvaged.

**2. Cannot add a NOT NULL column with default value NULL**

Cause: existing rows would have no value for the new required column.

Fix: give it a non-null default, `ADD COLUMN plan TEXT NOT NULL DEFAULT 'free'`, or add it nullable and fill it in the same migration.

**3. duplicate column name: email**

Cause: a migration ran twice because the version number was not updated in the same transaction as the change.

Fix: set `user_version` inside the transaction, so both happen or neither does.

**4. Users on very old releases cannot upgrade**

Cause: the upgrade script only handles the step from the previous version, or old steps were deleted from the code.

Fix: keep every step forever and apply all missing ones in sequence. Test by upgrading a saved database from each released version.
== practice
Write three migration steps, the last of which rebuilds a table to add a CHECK constraint. Save a copy of the database after step one. Upgrade both that copy and an empty file, and compare their `.schema` output. Success means identical schemas, `integrity_check` printing `ok`, and no rows lost.
== real
Desktop and mobile applications take a backup next to the database before migrating, then delete it after a few successful launches. They refuse to open a file whose `user_version` is higher than they understand, which protects data when a user downgrades.

On servers, scheduled jobs run `VACUUM INTO` or `.backup` to a new file, verify it, compress it and ship it off the machine, keeping several generations. Tools such as Litestream replicate the WAL continuously to object storage for a smaller loss window. In every arrangement the restore is rehearsed, because an unrestored backup is only a hope.
== quiz
? Why is a plain file copy of a live database unsafe?
+ It can capture pages from different moments
- It always drops the indexes
- It resets user_version to zero
- It encrypts the copy with the host key
= Writes may happen while the copy is being made.
? Where should PRAGMA user_version be updated?
+ In the same transaction as the schema change
- Before starting any migration
- After the application has closed the database
- In a separate file beside the database
= Atomicity keeps the number and the schema in step even after a crash.
? A user jumps from version 2 to version 6 of your app. What should happen?
+ Steps 3, 4, 5 and 6 run in order
- Only step 6 runs
- The database is deleted and recreated
- Steps 1 through 6 run again
= Each missing step depends on the ones before it, and applied steps must not repeat.
? What does VACUUM INTO produce?
+ A compacted, consistent copy in a new file
- A text script of INSERT statements
- A second WAL file
- An in-place rebuild of the original
= It writes a new packed database and leaves the source unchanged.
? Which check tells you a restored file is structurally sound?
+ PRAGMA integrity_check
- PRAGMA page_size
- SELECT sqlite_version()
- PRAGMA user_version
= integrity_check examines the B-trees and indexes and prints ok when they agree.

@@ 6 Application integration
== why
Most SQLite bugs are not in the database. They are in the code around it: a query built by joining strings, a transaction that was never committed, a connection shared between threads, or an error that was caught and ignored halfway through a two-step change.

Integration is about deciding four things once and applying them everywhere. How values reach SQL (always as bound parameters). Where transactions begin and end. How connections are created and configured. And what the program does when the database says no.

It matters because SQLite runs inside your process. There is no server to enforce a connection limit or to reap an idle transaction. If your code leaves a write transaction open while it waits for an HTTP response, every other writer waits too. A small data access layer that owns these decisions prevents a whole family of failures.
== inside
A query goes through two phases. Preparing compiles SQL text into bytecode, called a prepared statement. Stepping runs it and yields rows. Between the two, values are bound to placeholders such as `?` or `:name`. A bound value is passed to the virtual machine as data and is never parsed as SQL, which is why binding defeats injection. Python caches prepared statements per connection, so repeating a parameterised query avoids compiling it again.

Python's `sqlite3` module by default opens a transaction implicitly before `INSERT`, `UPDATE`, `DELETE` and `REPLACE`. Using a connection as a context manager commits if the block succeeds and rolls back if it raises. It does not close the connection.

| Concern | Poor habit | Sound habit |
|---|---|---|
| Values | String formatting | Placeholders |
| Transactions | Left to chance | `with connection:` around one unit of work |
| Threads | One global connection | One connection per thread or request |
| Lock waits | Default behaviour unexamined | Explicit `busy_timeout` |
| Names from users | Inserted into SQL | Checked against an allow list |

> **Note:** placeholders stand for values only. A table name, column name or sort direction cannot be bound, so choose those from a fixed set in your code.
== diagram
type: flow
title: One unit of work
- Open: create a configured connection with pragmas applied
- Begin: the first change starts a transaction
- Prepare: compile the SQL or take it from the statement cache
- Bind: attach values as data to the placeholders
- Step: execute and read the result rows
- Finish: commit on success or roll back on error, then close
== examples
### Binding versus formatting
The formatted query lets the input rewrite the condition. The bound query treats the same characters as a name that nobody has.

```python
import sqlite3

db = sqlite3.connect(":memory:")
db.execute("CREATE TABLE account(name TEXT, balance INTEGER)")
db.executemany("INSERT INTO account VALUES (?, ?)", [("ann", 10), ("bob", 20)])

evil = "x' OR '1'='1"
unsafe = f"SELECT name FROM account WHERE name = '{evil}' ORDER BY name"
print("formatted:", [r[0] for r in db.execute(unsafe)])
safe = "SELECT name FROM account WHERE name = ?"
print("bound:", [r[0] for r in db.execute(safe, (evil,))])
```

```output
formatted: ['ann', 'bob']
bound: []
```

### A transfer that cannot half happen
The second update violates a CHECK, so the context manager undoes the first one too.

```python
import sqlite3

db = sqlite3.connect(":memory:")
db.execute("CREATE TABLE account(name TEXT PRIMARY KEY, balance INTEGER CHECK (balance >= 0))")
with db:
    db.executemany("INSERT INTO account VALUES (?, ?)", [("ann", 10), ("bob", 20)])

def transfer(src, dst, amount):
    try:
        with db:
            db.execute("UPDATE account SET balance = balance + ? WHERE name = ?", (amount, dst))
            db.execute("UPDATE account SET balance = balance - ? WHERE name = ?", (amount, src))
        return "ok"
    except sqlite3.IntegrityError:
        return "refused"

print(transfer("ann", "bob", 4))
print(transfer("ann", "bob", 100))
print(db.execute("SELECT name, balance FROM account ORDER BY name").fetchall())
```

```output
ok
refused
[('ann', 6), ('bob', 24)]
```

### A small access layer
One function opens connections the same way every time, rows are readable by name, and `RETURNING` gives back the new key.

```python
import sqlite3
from contextlib import closing

def connect(path):
    db = sqlite3.connect(path, timeout=5)
    db.execute("PRAGMA foreign_keys = ON")
    db.row_factory = sqlite3.Row
    return db

with closing(connect("todo.db")) as db:
    db.execute("CREATE TABLE todo(id INTEGER PRIMARY KEY, title TEXT, done INTEGER DEFAULT 0)")
    with db:
        row = db.execute("INSERT INTO todo(title) VALUES (:t) RETURNING id, done", {"t": "ship"}).fetchone()
    print(row["id"], row["done"])

with closing(connect("todo.db")) as db:
    print(dict(db.execute("SELECT * FROM todo").fetchone()))
```

```output
1 0
{'id': 1, 'title': 'ship', 'done': 0}
```
== fail
**1. SQLite objects created in a thread can only be used in that same thread.**

Cause: a connection made at startup is used by a request or worker thread. The message continues with both thread ids.

Fix: open a connection in the thread that uses it. Passing `check_same_thread=False` only removes the guard; you must then serialise access yourself.

**2. Incorrect number of bindings supplied. The current statement uses 1, and there are 5 supplied.**

Cause: a string was passed where a sequence of parameters was expected, so each character became a parameter.

Fix: pass a one-element tuple, `(name,)`, or a list.

**3. near "?": syntax error**

Cause: a placeholder was used for a table or column name.

Fix: map the user's choice through a dictionary of permitted identifiers and build the statement from your own constants.

**4. cannot start a transaction within a transaction**

Cause: an explicit `BEGIN` ran while the module had already opened one implicitly.

Fix: choose one style. Either set `isolation_level=None` and write `BEGIN` and `COMMIT` yourself, or let `with connection:` manage it.
== practice
Build a `notes` module with `add`, `rename` and `search` functions and a single `connect` helper. Make `rename` write an audit row and change the note in one transaction. Test by forcing the audit insert to fail: the note must keep its old title. Also search for a title containing a quote character and confirm it is found.
== real
Web services open a connection per request or keep a small pool, set `journal_mode=WAL` once and apply per-connection pragmas in a connection hook. Frameworks and ORMs do much of this, but the same choices still sit underneath, so read their settings for transaction behaviour and timeouts.

Mobile apps usually put all writes on one background queue, which keeps the user interface thread free and removes writer contention. Production code logs the failing statement and SQLite's error message but never the bound values when they are personal data.
== quiz
? Why does a bound parameter prevent SQL injection?
+ It is delivered as a value after the SQL has been compiled
- The library strips quote characters from it
- It is encrypted before execution
- SQLite rejects values that contain keywords
= The statement's structure is fixed at prepare time, so data cannot change it.
? What does "with connection:" do in Python's sqlite3?
+ Commits or rolls back the transaction, leaving the connection open
- Closes the connection at the end of the block
- Opens a new connection for the block
- Locks the database file exclusively until exit
= The context manager manages transactions, not the connection lifetime.
? A user chooses the sort column. How should the query be built?
+ Map the choice to a column name from a fixed allow list
- Bind the column name with a ? placeholder
- Format the raw input after removing spaces
- Wrap the input in single quotes
= Identifiers cannot be bound, so only your own constants should reach the SQL text.
? Why avoid a network call inside a write transaction?
+ Other writers are blocked for as long as it takes
- SQLite cancels transactions after one second
- The network call would be rolled back twice
- Readers would see partial data
= The single write lock is held until the transaction ends.
? db.execute("SELECT * FROM t WHERE a = ?", "abc") raises a bindings error. Why?
+ The string is treated as a sequence of three parameters
- Text values cannot be bound
- The query needs a semicolon
- The column must be indexed first
= A string is itself a sequence, so it must be wrapped in a tuple.

@@ 7 Performance tuning
== why
SQLite is fast when used the way it was designed and surprisingly slow when not. The classic example is loading rows one transaction at a time: each commit must reach durable storage, so the disk, not the database engine, sets the pace. Grouping the same inserts into one transaction can change the run time by orders of magnitude.

Tuning is therefore mostly about removing waste: fewer commits, fewer pages read, fewer rows examined. The order of work matters. Fix the transaction boundaries, then the query plans, and only then adjust pragmas. A larger cache will not rescue a query that scans a large table on every keystroke.

It also pays to know which settings trade safety for speed. Some popular advice found online turns off durability or journaling entirely, which is acceptable for a throwaway import file and dangerous for user data.
== inside
The cost of a query is largely the number of pages it touches. Recently used pages sit in the page cache, whose default size is set by `cache_size = -2000`, meaning about 2000 KiB per connection. Pages not in the cache come from the operating system, or directly from mapped memory if `mmap_size` is set.

The cost of a commit depends on how often SQLite asks the operating system to flush data to disk. The `synchronous` setting controls that.

| synchronous | Flushes | Risk on power loss |
|---|---|---|
| FULL (2) | At each commit | Committed data survives |
| NORMAL (1) in WAL | Mainly at checkpoints | Recent commits may be lost |
| OFF (0) | Left to the OS | Database may be corrupted |

The planner chooses between indexes using estimates. `ANALYZE` stores in `sqlite_stat1` the table size and the average number of rows per index key. Deleted rows leave free pages inside the file, which later inserts reuse; only `VACUUM` or auto-vacuum returns the space to the filesystem.

> **Tip:** call `PRAGMA optimize` before closing a long-lived connection, or periodically. It runs `ANALYZE` only where SQLite judges it useful.
== diagram
type: flow
title: An order of work for tuning
- Measure: time the real operation with realistic data
- Batch writes: put related changes in one transaction
- Read plans: find scans and temporary sorts
- Index or rewrite: change the query or add the missing index
- Adjust pragmas: cache, synchronous and journal mode last
- Measure again: keep a change only if the figure improved
== examples
### Know the defaults before changing them
A fresh in-memory database in the shell reports its durability level and cache size.

```sql
PRAGMA synchronous;
PRAGMA cache_size;
PRAGMA page_size;
```

```output
2
-2000
4096
```

### One transaction, many rows
Trace the statements that SQLite actually executes. A thousand inserts share a single BEGIN and COMMIT.

```python
import sqlite3

db = sqlite3.connect(":memory:")
db.execute("CREATE TABLE reading(n INTEGER)")
seen = []
db.set_trace_callback(seen.append)
with db:
    db.executemany("INSERT INTO reading VALUES (?)", ((i,) for i in range(1000)))
print("commits:", sum(s.startswith("COMMIT") for s in seen))
print("inserts:", sum(s.startswith("INSERT") for s in seen))
print("rows:", db.execute("SELECT count(*) FROM reading").fetchone()[0])
```

```output
commits: 1
inserts: 1000
rows: 1000
```

### Statistics and reclaimed space
`ANALYZE` records that 1000 rows share 10 distinct keys, about 100 rows each. Deleting most rows leaves free pages until `VACUUM`.

```python
import sqlite3

db = sqlite3.connect("metrics.db", isolation_level=None)
db.execute("CREATE TABLE m(kind INTEGER, pad TEXT)")
db.execute("""INSERT INTO m
  WITH RECURSIVE c(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM c WHERE i < 1000)
  SELECT i % 10, printf('%0200d', i) FROM c""")
db.execute("CREATE INDEX idx_kind ON m(kind)")
db.execute("ANALYZE")
print(db.execute("SELECT tbl, idx, stat FROM sqlite_stat1").fetchone())

db.execute("DELETE FROM m WHERE kind > 0")
print("free pages after delete:", db.execute("PRAGMA freelist_count").fetchone()[0] > 0)
db.execute("VACUUM")
print("free pages after vacuum:", db.execute("PRAGMA freelist_count").fetchone()[0])
```

```output
('m', 'idx_kind', '1000 100')
free pages after delete: True
free pages after vacuum: 0
```
== fail
**1. Importing data takes minutes**

Cause: each insert runs in its own transaction, so each waits for a flush.

Fix: wrap the batch in one transaction and use `executemany`. For very large loads, create secondary indexes after the data is in.

**2. The file does not shrink after deleting data**

Cause: freed pages go to a free list inside the file.

Fix: run `VACUUM` in a maintenance window. It needs free disk space, up to about twice the database size, and cannot run inside a transaction.

**3. cannot VACUUM from within a transaction**

Cause: the Python module or your code already opened a transaction.

Fix: commit first, or use a connection with `isolation_level=None`.

**4. Corruption after a power cut on a tuned system**

Cause: `synchronous=OFF` or `journal_mode=OFF` was copied from a benchmark recipe.

Fix: restore from backup, then use WAL with `synchronous=NORMAL` or `FULL` according to how much recent data you may lose.
== practice
Time inserting 5000 rows into a file database twice: with autocommit, then inside one transaction. Print both durations and the ratio. Then add a query that filters the data, record its plan, index it and record the plan again. You have finished when you can state which change mattered more and why.
== real
Production tuning starts with logging slow operations in the application, since SQLite has no server-side slow query log. The command-line tool `sqlite3_analyzer`, distributed with SQLite, reports how space is split between tables and indexes.

A typical configuration for a server is WAL, `synchronous=NORMAL`, a busy timeout and a cache sized to hold the frequently read index pages. Reporting queries that must read everything are often moved to a copy of the database so that they do not hold back checkpoints on the primary.
== quiz
? Why are many single-row transactions slow on disk?
+ Each commit waits for data to be flushed to storage
- SQLite recompiles the whole schema per commit
- Each transaction opens a new database file
- Indexes are rebuilt from scratch at every commit
= Durability costs a flush, and batching shares one flush across many rows.
? Which setting risks corrupting the database on power loss?
+ synchronous=OFF
- synchronous=FULL
- A larger cache_size
- Running ANALYZE
= With OFF SQLite does not ensure writes reach disk in a safe order.
? You delete 90 percent of the rows and the file size is unchanged. What explains it?
+ The freed pages are kept in the file for reuse
- The delete was not committed
- SQLite compresses files only on reboot
- The indexes still contain the deleted rows
= Space returns to the filesystem through VACUUM or auto-vacuum.
? What does ANALYZE give the planner?
+ Estimates of table size and how selective each index is
- Cached copies of recent query results
- New indexes chosen automatically
- A faster journal format
= The statistics in sqlite_stat1 guide the choice between plans.
? What should be examined before increasing cache_size for a slow query?
+ Whether the query plan scans or sorts unnecessarily
- Whether the page size is an even number
- Whether the table name is short
- Whether foreign keys are enabled
= A better plan removes work, while a cache only makes the same work somewhat cheaper.

@@ 8 Security and encryption
== why
SQLite has no users, passwords or `GRANT`. Whoever can read the file can read every row, and whoever can write it can change anything. That is a reasonable design for a library, but it moves the whole security question to you: file permissions, encryption, and the code that turns outside input into queries.

Three threats are worth separating. Someone obtains the file, from a stolen laptop or a copied backup. Someone sends input that changes the meaning of your SQL. Or your program opens a database file that an attacker crafted. Each needs a different defence, and a single tool rarely covers more than one.

The standard SQLite library does not encrypt data at rest. Saying so plainly avoids a common and costly assumption that a binary file is unreadable. Text stored in it is visible to any tool that can print strings.
== inside
Encryption for SQLite comes from the outside or from a modified build. Full-disk or filesystem encryption protects a powered-off device. SQLCipher, an open-source fork, and the SQLite Encryption Extension, a commercial product from the SQLite authors, encrypt each page as the pager writes it and decrypt it on read, so the key is needed to open the database at all.

Inside the process, the authorizer callback is consulted while a statement is being compiled. For each action, such as reading a column or deleting from a table, your function returns allow, deny or ignore. Because it runs at compile time, a denied statement never executes.

| Threat | Defence | Does not protect against |
|---|---|---|
| Stolen disk | Disk or database encryption | A compromised running app |
| Copied backup | Encrypt the backup itself | Someone holding the key |
| SQL injection | Bound parameters | A stolen file |
| Curious query code | Authorizer, read-only mode | Direct file access |
| Hostile database file | `trusted_schema=OFF`, limits | Bugs in an old library |

> **Warning:** an encrypted database is only as safe as its key. A key written in source code or stored next to the file protects almost nothing; use the operating system keystore or a secrets service.
== diagram
type: layers
title: Defences from outside to inside
- Device and disk: full-disk encryption protects a powered-off machine
- Operating system: file ownership and mode limit which accounts can open it
- Database encryption: an encrypting build keeps pages unreadable without a key
- Connection mode: read-only and query-only connections cannot modify data
- Authorizer: individual actions are allowed or denied at compile time
- Query code: bound parameters keep input from becoming SQL
== examples
### Plain files are readable
A value stored by SQLite can be found by searching the raw bytes. Restricting the mode limits other local accounts but does not hide content from anyone who gets the file.

```bash
sqlite3 vault.db "CREATE TABLE s(v TEXT); INSERT INTO s VALUES ('hunter2-token');"
grep -q hunter2-token vault.db && echo "readable in the raw file"
chmod 600 vault.db
stat -c %a vault.db
```

```output
readable in the raw file
600
```

### Open for reading only
A URI with `mode=ro` gives a connection that cannot change the database, which suits reporting code.

```python
import sqlite3

setup = sqlite3.connect("shop.db")
setup.execute("CREATE TABLE item(name TEXT)")
setup.execute("INSERT INTO item VALUES ('lamp')")
setup.commit()

report = sqlite3.connect("file:shop.db?mode=ro", uri=True)
print(report.execute("SELECT name FROM item").fetchone()[0])
try:
    report.execute("DELETE FROM item")
except sqlite3.OperationalError as error:
    print(error)
```

```output
lamp
attempt to write a readonly database
```

### Fence in a column
An authorizer lets a feature query user names while the password hash column stays out of reach.

```python
import sqlite3

db = sqlite3.connect(":memory:")
db.execute("CREATE TABLE user(name TEXT, pw_hash TEXT)")
db.execute("INSERT INTO user VALUES ('mia', 'x9f')")

def guard(action, table, column, database, trigger):
    if action == sqlite3.SQLITE_READ and (table, column) == ("user", "pw_hash"):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK

db.set_authorizer(guard)
print(db.execute("SELECT name FROM user").fetchall())
try:
    db.execute("SELECT pw_hash FROM user")
except sqlite3.DatabaseError as error:
    print(error)
```

```output
[('mia',)]
access to user.pw_hash is prohibited
```
== fail
**1. file is not a database**

Cause: with SQLCipher, the wrong key or no key was supplied, so the decrypted header is meaningless.

Fix: issue `PRAGMA key` immediately after opening, before any other statement, and check the key source. A lost key cannot be recovered.

**2. PRAGMA key is accepted but the file is still plain text**

Cause: the program is linked with standard SQLite, which ignores unknown pragmas silently.

Fix: run `PRAGMA cipher_version`; an empty result means SQLCipher is not in use. Verify by searching the file for a known value.

**3. attempt to write a readonly database**

Cause: the connection is read-only, or the file or its directory is not writable by the process. SQLite needs to create journal files in the directory.

Fix: grant the service account write access to the directory as well as the file, or keep the connection read-only on purpose.

**4. Secrets remain in the file after DELETE**

Cause: deleted content can stay in free space until overwritten.

Fix: set `PRAGMA secure_delete = ON` before deleting, or rebuild the file with `VACUUM`. Older backups and storage-level copies are unaffected.
== practice
Take a database holding a fake API token. Show that `grep` finds it, then delete the row and search again. Enable `secure_delete`, repeat with a new token and compare. Finally write an authorizer that blocks all `DELETE` actions and confirm a delete raises `not authorized`.
== real
Mobile apps keep sensitive databases in the platform's app-private storage and, when policy requires more, use SQLCipher with a random key held in the Android Keystore or iOS Keychain. Server deployments usually rely on volume encryption plus strict file ownership, and encrypt backups separately before they leave the host.

When a program must open database files supplied by others, the SQLite documentation recommends precautions such as keeping the library current, disabling trusted schema, running `PRAGMA quick_check` and lowering resource limits. Treat such a file like any other hostile input.
== quiz
? What protects SQLite data if someone copies the file from a backup share?
+ Encryption applied to the database or the backup
- The database password set at creation
- PRAGMA foreign_keys
- Parameterised queries
= Standard SQLite has no password, so only encryption keeps a copied file unreadable.
? When does the authorizer callback run?
+ While a statement is being compiled
- After the rows have been returned
- Only when the database is closed
- Each time a page is read from disk
= Denial at compile time means the statement never executes.
? A program sets PRAGMA key on ordinary SQLite. What is the result?
+ The pragma is silently ignored and data stays unencrypted
- An error stops the program
- The file is encrypted with a weak default
- The database becomes read-only
= Unknown pragmas do not raise errors, so encryption must be verified.
? Why might a read and write process fail even though the database file is writable?
+ It cannot create journal or WAL files in the directory
- SQLite requires the file to be executable
- Writes need administrator rights
- The page size must be changed first
= Journal files are created beside the database.
? What do bound parameters not protect against?
+ Theft of the database file
- Input containing quote characters
- Input that looks like SQL keywords
- A value ending in a comment marker
= Parameters secure query construction only.

@@ 9 Testing and CI patterns
== why
SQLite makes database testing cheap: a test can create a real database, with real constraints and real SQL, in memory and in a fraction of a second. There is no container to start and no leftover state for the next test to trip over.

That convenience is only valuable if the test database behaves like the real one. A test that builds its schema by hand drifts from the schema that migrations produce. A test that forgets `PRAGMA foreign_keys` passes with data production would reject. A suite that only ever creates new databases never notices that upgrading an old one is broken.

Good testing practice answers three questions. Does the code work against the current schema? Does every released schema upgrade cleanly to the current one without losing data? And if the application runs on a different database in production, which behaviours does SQLite fail to imitate? The last matters because types, locking and SQL dialect differ between engines.
== inside
The name `:memory:` creates a database that lives only as long as its connection. Each such connection gets a separate, empty database. A shared one can be named with a URI such as `file:t1?mode=memory&cache=shared`, and disappears when the last connection closes.

The backup API can copy a prepared template into each new test database, which is faster than replaying migrations hundreds of times. A savepoint around each test is another way to reset, though it breaks if the code under test commits.

| Isolation method | Speed | Handles code that commits |
|---|---|---|
| Fresh `:memory:` per test | Fast for small schemas | Yes |
| Template copied with backup | Fast | Yes |
| Savepoint and rollback | Fastest | No |
| Temporary file per test | Slower | Yes, and allows several connections |

Two pragmas turn a test's final state into an assertion: `integrity_check` for structural soundness and `foreign_key_check`, which returns one row per broken reference.

> **Key idea:** build the test schema by running the same migrations that production runs. Then a broken migration fails the test suite instead of a user's device.
== diagram
type: flow
title: A CI job for a SQLite application
- Build template: run all migrations on an empty database once
- Copy per test: each test gets its own copy of the template
- Exercise code: call the functions with real SQL and constraints
- Upgrade fixtures: migrate saved databases from earlier releases
- Check invariants: run integrity_check and foreign_key_check
- Compare schemas: upgraded and fresh databases must match
== examples
### One template, isolated tests
Each test copies the template, so changes made by one are invisible to the next.

```python
import sqlite3

template = sqlite3.connect(":memory:")
template.executescript("CREATE TABLE cart(item TEXT); INSERT INTO cart VALUES ('seed');")

def fresh():
    db = sqlite3.connect(":memory:")
    template.backup(db)
    return db

def size(db):
    return db.execute("SELECT count(*) FROM cart").fetchone()[0]

first = fresh()
first.execute("INSERT INTO cart VALUES ('book')")
first.commit()
second = fresh()
print(size(first), size(second), size(template))
```

```output
2 1 1
```

### Audit references after a data change
Data loaded with enforcement off can be checked afterwards. Each row names the table, the rowid, the missing parent table and the key number.

```sql
CREATE TABLE team(id INTEGER PRIMARY KEY);
CREATE TABLE player(name TEXT, team_id INTEGER REFERENCES team(id));
INSERT INTO team VALUES (1);
INSERT INTO player VALUES ('kim', 1), ('lee', 9);
PRAGMA foreign_key_check;
```

```output
player|2|team|0
```

### Prove that upgrades match fresh installs
The upgraded database has the same columns as the new one only if the migration list is complete.

```python
import sqlite3

V1 = "CREATE TABLE doc(id INTEGER PRIMARY KEY, title TEXT)"
STEPS = [V1, "ALTER TABLE doc ADD COLUMN starred INTEGER NOT NULL DEFAULT 0"]

def migrate(db):
    for n in range(db.execute("PRAGMA user_version").fetchone()[0], len(STEPS)):
        db.execute(STEPS[n])
        db.execute(f"PRAGMA user_version = {n + 1}")
    return db

def columns(db):
    return [row[1] for row in db.execute("PRAGMA table_info(doc)")]

released = sqlite3.connect(":memory:", isolation_level=None)
released.execute(V1)
released.execute("PRAGMA user_version = 1")
released.execute("INSERT INTO doc(title) VALUES ('old notes')")

upgraded = migrate(released)
new = migrate(sqlite3.connect(":memory:", isolation_level=None))
assert columns(upgraded) == columns(new)
print(columns(upgraded))
print(upgraded.execute("SELECT * FROM doc").fetchall())
print(upgraded.execute("PRAGMA integrity_check").fetchone()[0])
```

```output
['id', 'title', 'starred']
[(1, 'old notes', 0)]
ok
```
== fail
**1. no such table: cart in the second connection**

Cause: each `:memory:` connection opens its own empty database.

Fix: pass one connection to the code under test, use a shared-cache memory URI, or use a temporary file.

**2. Tests pass, production raises FOREIGN KEY constraint failed**

Cause: the test connection did not enable foreign keys, while the application does.

Fix: create test connections through the application's own connection function.

**3. Tests fail only when run in parallel**

Cause: they share one database file and lock each other or see each other's rows.

Fix: give each test its own temporary directory or memory database.

**4. CI passes, a developer machine fails on RETURNING or STRICT**

Cause: the linked SQLite library differs between machines; `RETURNING` needs 3.35 and `STRICT` needs 3.37.

Fix: print `sqlite3.sqlite_version` in the job, set a minimum supported version and check it at startup.
== practice
Add a `tests/fixtures` folder holding a small database created by each past version of your schema. Write one test that upgrades every fixture and checks row counts, `integrity_check` and columns. Then delete a migration step on purpose: the test must fail and name the fixture that broke.
== real
Projects commit fixture databases, or the SQL dumps that create them, at each release, so that upgrade tests cover users who skipped versions. The matrix often includes the oldest SQLite library the product supports.

Teams whose production database is PostgreSQL or MySQL sometimes use SQLite only for pure logic tests and run the data layer against the real engine in CI. SQLite accepts values and SQL that stricter servers reject, and its single-writer locking cannot reproduce their concurrency bugs.
== quiz
? Two connections each open ":memory:". What do they share?
+ Nothing, each has a private database
- The same tables but separate transactions
- The schema but not the rows
- The same data after either commits
= A plain memory database belongs to its connection.
? Why build test schemas by running migrations?
+ The tests then exercise the path users actually take
- Migrations make queries faster
- Hand-written CREATE statements are not allowed in tests
- It enables shared memory automatically
= A separate test schema drifts and hides migration errors.
? When does savepoint-and-rollback isolation stop working?
+ When the code under test commits the outer transaction
- When a test reads more than one table
- When foreign keys are enabled
- When the database is in memory
= A real commit makes changes that rollback can no longer undo.
? What does an empty result from PRAGMA foreign_key_check mean?
+ No broken references were found
- Foreign keys are disabled
- The database has no tables
- The check could not run
= The pragma returns a row only for each violation.
? Which upgrade test best protects a user who skipped several releases?
+ Migrating a saved database from each old version to the latest
- Creating a new database at the latest version
- Running only the newest migration on the previous version
- Checking that the migration list is not empty
= Every starting point a user can have should be exercised.

@@ 10 Enterprise edge deployments
== why
Point-of-sale terminals, factory gateways, vehicles and field tablets must keep working when the network is gone. SQLite suits them well because the database is part of the application: there is no server process to crash on an unattended device and no administrator to call.

The difficulty moves elsewhere. You now have thousands of small databases instead of one large one. You cannot log in to most of them. They run different application versions, some are offline for months, and each holds data that eventually has to reach a central system exactly once.

Enterprise edge work is therefore about operations at a distance: upgrades that succeed from any old version, a sync protocol that tolerates repeats and interruptions, health reporting that finds sick devices before users do, and a plan for a device whose storage has failed.
== inside
A common pattern is the transactional outbox. When the application records a sale, the same transaction inserts a row describing it into an outbox table. A sync process reads unsent rows in order, sends them, and marks them sent after the server acknowledges. If the acknowledgement is lost, the row is sent again, so the server must treat a repeated event identifier as already done. That property is called idempotency.

Identifiers must be unique across the fleet. Autoincrementing integers collide between devices, so events use a UUID or a device identifier combined with a local sequence.

| Problem at the edge | Mechanism |
|---|---|
| Network down | Write locally, send later |
| Lost acknowledgement | Resend, server deduplicates |
| Duplicate ids between devices | Device id plus sequence, or UUID |
| Mixed app versions | `user_version` and versioned payloads |
| Failing storage | `quick_check`, backups, reprovision |

SQLite can also attach several database files to one connection, which helps a collector merge uploads. The session extension records changesets for synchronisation, but it must be compiled in and applications must still define how conflicts are resolved.

> **Warning:** never synchronise by copying the database file over another one. Whatever the other side wrote since the last copy is destroyed.
== diagram
type: flow
title: Outbox synchronisation
- Local transaction: business row and outbox row commit together
- Read pending: the sync agent selects unsent rows in order
- Send: deliver each event with its fleet-unique id
- Apply once: the server ignores ids it has already stored
- Acknowledge: the device marks the event as sent
- Prune: old sent rows are deleted on a schedule
== examples
### Record the change and the message together
If either insert fails, neither survives, so there is never a sale without its event.

```python
import sqlite3

db = sqlite3.connect(":memory:")
db.executescript("""
CREATE TABLE sale(id TEXT PRIMARY KEY, cents INTEGER CHECK (cents > 0));
CREATE TABLE outbox(seq INTEGER PRIMARY KEY, event_id TEXT UNIQUE, sent INTEGER DEFAULT 0);
""")

def record(sale_id, cents):
    try:
        with db:
            db.execute("INSERT INTO outbox(event_id) VALUES (?)", (sale_id,))
            db.execute("INSERT INTO sale VALUES (?, ?)", (sale_id, cents))
    except sqlite3.IntegrityError:
        print("rejected", sale_id)

record("till7-1", 500)
record("till7-2", -1)
print(db.execute("SELECT event_id, sent FROM outbox").fetchall())
```

```output
rejected till7-2
[('till7-1', 0)]
```

### A resend does no harm
The server's primary key and `ON CONFLICT DO NOTHING` make delivery safe to repeat after a lost acknowledgement.

```sql
CREATE TABLE central_sale(event_id TEXT PRIMARY KEY, cents INTEGER);
INSERT INTO central_sale VALUES ('till7-1', 500) ON CONFLICT DO NOTHING;
INSERT INTO central_sale VALUES ('till7-1', 500) ON CONFLICT DO NOTHING;
INSERT INTO central_sale VALUES ('till9-1', 250) ON CONFLICT DO NOTHING;
SELECT count(*), sum(cents) FROM central_sale;
```

```output
2|750
```

### Collect uploaded device files
A collector attaches each device's database and merges only what it does not have yet.

```bash
for d in a b; do
  sqlite3 $d.db "CREATE TABLE ev(id TEXT PRIMARY KEY); INSERT INTO ev VALUES ('$d-1');"
done
sqlite3 hub.db "CREATE TABLE ev(id TEXT PRIMARY KEY);"
for d in a b a; do
  sqlite3 hub.db "ATTACH '$d.db' AS dev; INSERT OR IGNORE INTO ev SELECT id FROM dev.ev;"
done
sqlite3 hub.db "SELECT id FROM ev ORDER BY id;"
```

```output
a-1
b-1
```
== fail
**1. The central system shows the same sale twice**

Cause: an event was resent after a timeout and the server inserted it again.

Fix: enforce a unique event id on the server and make the insert ignore conflicts.

**2. database or disk is full**

Cause: the device's storage filled, often with an outbox that is never pruned or a WAL held open.

Fix: delete acknowledged rows on a schedule, monitor free space and alert while there is still room to act.

**3. Records from two devices overwrite each other**

Cause: both used local integer keys, so row 42 means two different things.

Fix: include the device id in the key or generate UUIDs on the device.

**4. A device offline for months fails after updating**

Cause: the upgrade assumed the previous schema version, or the server dropped the old payload format.

Fix: keep all migration steps in order, version every payload and let the server accept older versions until telemetry shows none remain.
== practice
Simulate two devices and one hub with three database files. Record events on each device while "offline", sync, then deliberately sync one device a second time and kill the script between sending and marking. After rerunning, the hub must hold each event exactly once and every device row must be marked sent.
== real
Fleet operators ship the database schema with the application and report `user_version`, file size, outbox depth and the age of the oldest unsent event with each check-in. Outbox age is the figure that reveals a device which is running but silently not syncing.

Recovery is planned before rollout: a device with a corrupt database runs recovery or is reprovisioned from the central copy, which is only possible if unsent data is small because syncing has been frequent. Upgrades are released in rings, a few devices first, with a backup taken before migration.
== quiz
? Why must the server side of a sync be idempotent?
+ The device may send an event again when an acknowledgement is lost
- SQLite sends every row twice by design
- Networks reorder bytes inside a message
- Transactions on the device are not atomic
= Retrying is unavoidable, so repeats must have no extra effect.
? Why write the outbox row in the same transaction as the business row?
+ So one can never exist without the other
- To make the network call faster
- So the server can read the device file directly
- To avoid needing primary keys
= Atomic commit keeps data and pending messages consistent.
? What is wrong with INTEGER PRIMARY KEY values as fleet-wide identifiers?
+ Different devices generate the same numbers
- Integers cannot be sent over a network
- They stop at 1000 rows
- They change after every VACUUM on all tables
= Each device counts independently.
? A device is running normally but its data never arrives. Which metric reveals it soonest?
+ Age of the oldest unsent outbox row
- Database page size
- Number of indexes
- Application uptime
= A growing age shows sync has stalled even though the app works.
? Why is copying the whole database file over the server's copy a bad sync method?
+ It discards changes made on the other side
- SQLite files cannot be transferred
- It only copies the schema
- It disables foreign keys permanently
= A file overwrite has no notion of merging.

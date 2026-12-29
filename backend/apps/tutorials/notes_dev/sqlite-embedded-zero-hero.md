@@ 1 Embedded database fundamentals
== why
SQLite is a library linked into your program, not a server. The whole database is one ordinary file, and a query is a function call with no network, account or daemon. That makes it a fit for phones, browsers, appliances and command-line tools. It also means file permissions are your access control, and only programs that can reach the file can use the data.

```mermaid
flowchart LR
  app["application process"] --> lib["SQLite library"] --> f["app.db on local disk"]
```
== concepts
- **In-process engine** — SQL runs inside your program's address space, so there is no server to start, stop or connect to.
- **Single-file database** — Tables, indexes and schema live in one cross-platform file that begins with the header `SQLite format 3`.
- **Type affinity** — In an ordinary table a column type is a preference, not a rule: an `INTEGER` column will accept text that does not look like a number.
- **Dot commands** — `.mode`, `.tables` and `.schema` belong to the `sqlite3` shell, not to SQL, and do not work through a program's database driver.
== example
Creating a database is just opening a file name that does not exist yet and writing to it.

```bash
$ sqlite3 shop.db
sqlite> CREATE TABLE notes(id INTEGER PRIMARY KEY, body TEXT);
sqlite> INSERT INTO notes(body) VALUES('hello');
sqlite> .mode box
sqlite> SELECT * FROM notes;
┌────┬───────┐
│ id │ body  │
├────┼───────┤
│ 1  │ hello │
└────┴───────┘
```

The `id` was assigned automatically because an `INTEGER PRIMARY KEY` column is the table's rowid.
== fail
**1. The program starts and reports `no such table`, although the table was created.**

A relative path was resolved against a different working directory, and SQLite silently created a new empty file there. Build an absolute path, and open with the URI option `mode=rw` so a missing file is an error.

**2. `Error: ... file is not a database (26)`.**

The file is something else, is damaged in its header, or is encrypted. Check the first 16 bytes and restore from a backup if the header is wrong.

**3. Data written from the program is gone after it exits.**

The driver opened a transaction and the connection closed before a commit, so the change was rolled back. Commit explicitly, or wrap writes in the driver's transaction block.
== real
Desktop and mobile applications keep settings, history and offline data in SQLite. Engineers also use the shell to load a CSV export and query it without standing up a server.
== quiz
? Where does the SQLite engine run?
+ Inside the application's own process
- In a background daemon on port 5432
- On a remote database host
= SQLite is a library, so there is no server process.
? What does sqlite3 do when given a file name that does not exist?
+ Opens it and creates the file once something is written
- Fails with a permission error
- Asks for a password
= This is why a wrong path looks like an empty database.
? Which of these is a shell command rather than SQL?
+ .schema
- SELECT
- PRAGMA journal_mode
= Dot commands are interpreted by the sqlite3 program only.

@@ 2 Schema design and constraints
== why
Constraints let the database refuse bad rows no matter which code path wrote them. SQLite has the usual `NOT NULL`, `UNIQUE`, `CHECK` and foreign keys, but two defaults surprise people: foreign keys are not enforced until a connection turns them on, and ordinary tables accept mismatched types. `STRICT` tables, available since 3.37.0, close the second gap.
== concepts
- **STRICT table** — A table declared with `STRICT` rejects values that cannot be stored as the column's declared type.
- **PRAGMA foreign_keys** — Enforcement is off by default and is set per connection, so every connection must run `PRAGMA foreign_keys=ON`.
- **CHECK constraint** — A boolean expression tested on each insert and update, such as `CHECK(qty>0)`.
- **WITHOUT ROWID** — Stores the table directly in primary-key order, useful for small rows with a text or composite key.
== example
A strict order table is given three bad rows after customer 1 has been inserted.

```bash
sqlite> PRAGMA foreign_keys=ON;
sqlite> CREATE TABLE orders(id INTEGER PRIMARY KEY,
   ...>   customer_id INTEGER NOT NULL REFERENCES customer(id),
   ...>   qty INTEGER NOT NULL CHECK(qty>0)) STRICT;
sqlite> INSERT INTO orders VALUES(1,1,0);
Runtime error: CHECK constraint failed: qty>0 (19)
sqlite> INSERT INTO orders VALUES(2,99,1);
Runtime error: FOREIGN KEY constraint failed (19)
sqlite> INSERT INTO orders VALUES(3,1,'two');
Runtime error: cannot store TEXT value in INTEGER column orders.qty (19)
```

Each rule fired separately, and no bad row reached the table.
== fail
**1. Child rows point at parents that no longer exist.**

The writing connection never enabled foreign keys. Set the pragma right after opening, then run `PRAGMA foreign_key_check;` to list the existing orphans and repair them.

**2. `PRAGMA foreign_keys=ON` appears to do nothing.**

It was issued inside an open transaction, where the setting cannot change. Run it before `BEGIN`, and read the pragma back to confirm it reports 1.

**3. You need to change a column's type or add a constraint, and `ALTER TABLE` has no syntax for it.**

SQLite's `ALTER TABLE` is limited. Create a new table with the wanted definition, copy the rows, drop the old table and rename the new one inside one transaction, following the documented procedure.
== real
Teams declare constraints in the first migration, because adding them later means rebuilding tables on devices already in the field. The connection factory in the application sets the foreign key pragma in one place.
== quiz
? Are foreign keys enforced on a new connection by default?
+ No, the connection must enable them
- Yes, always
- Only in WAL mode
= The setting is per connection and off by default.
? What does STRICT change?
+ Values of the wrong type are rejected
- Writes become encrypted
- Indexes are created automatically
= Without it, column types are only affinities.
? Which command lists rows that already violate a foreign key?
+ PRAGMA foreign_key_check;
- PRAGMA journal_mode;
- VACUUM;
= It scans existing data rather than new writes.

@@ 3 WAL mode and concurrency
== why
SQLite allows many readers but only one writer at a time per database file. In the default rollback journal mode, a committing writer also blocks readers. Write-ahead logging changes that: new pages are appended to a `-wal` file, readers keep seeing a consistent snapshot, and one writer can proceed alongside them. Most multi-threaded applications want WAL.

```mermaid
flowchart LR
  w["one writer"] --> wal["app.db-wal"] -- "checkpoint" --> db["app.db"]
  r["readers"] --> db
  r --> wal
```
== concepts
- **Journal mode** — `PRAGMA journal_mode=WAL` switches the file to write-ahead logging, and the setting persists across connections.
- **Checkpoint** — Copies committed pages from the WAL back into the main database; by default it runs automatically at about 1000 pages.
- **busy_timeout** — Makes a connection wait for the given milliseconds for a lock before returning `SQLITE_BUSY`.
- **BEGIN IMMEDIATE** — Takes the write lock at the start of the transaction instead of at the first write.
== example
Switch a database to WAL and force a checkpoint that empties the log.

```bash
$ sqlite3 w.db "PRAGMA journal_mode=WAL; CREATE TABLE t(x); INSERT INTO t VALUES(1); PRAGMA wal_checkpoint(TRUNCATE);"
wal
0|0|0
```

The first line confirms the mode. In the checkpoint row, the leading 0 means it was not blocked, and the two counts are zero because a truncating checkpoint leaves an empty log.
== fail
**1. `database is locked` under light concurrent load.**

The connection has no busy timeout, so it gives up immediately when another writer holds the lock. Set `PRAGMA busy_timeout=5000;` on every connection and keep write transactions short.

**2. A transaction that reads and then writes fails with `SQLITE_BUSY` even with a timeout set.**

It started as a reader and could not upgrade because another connection committed in between, which waiting cannot fix. Start such transactions with `BEGIN IMMEDIATE`, and retry the whole transaction on failure.

**3. The `-wal` file grows to many gigabytes.**

A long-lived read transaction keeps the checkpoint from finishing. Close idle cursors and transactions, then run `PRAGMA wal_checkpoint(TRUNCATE);`.
== real
Web applications on SQLite enable WAL, set a busy timeout and send writes through a short queue. WAL needs shared memory between processes, so the file stays on local disk, not on a network share.
== quiz
? How many writers can WAL mode have at the same moment on one file?
+ One
- One per table
- Unlimited
= WAL lets readers run alongside the writer, not multiple writers.
? What does a checkpoint do?
+ Moves WAL content into the main database file
- Creates an off-site backup
- Rebuilds every index
= It keeps the log from growing without limit.
? Why can a network filesystem be a problem for WAL?
+ WAL requires shared memory on the same host
- Network files cannot exceed 2 GB
- SQL syntax changes over the network
= All processes using a WAL database must be on one machine.

@@ 4 Indexes and query plans
== why
Without a suitable index SQLite reads every row to find a few. `EXPLAIN QUERY PLAN` shows which choice the planner made before you guess. A composite index can serve both the filter and the sort, and a covering index answers the query without touching the table at all. Each index costs extra work on every write, so add one for a query you have measured.
== concepts
- **SCAN versus SEARCH** — `SCAN` visits every row of a table or index; `SEARCH` jumps to a subset using a key.
- **Composite index order** — Put equality columns first, then the column used for a range or `ORDER BY`.
- **Covering index** — When the index holds every column the query needs, the plan says `USING COVERING INDEX`.
- **Expression index** — An index on something like `lower(email)` is used only when the query writes the same expression.
== example
The same query is planned before and after adding a two-column index.

```bash
sqlite> EXPLAIN QUERY PLAN SELECT total FROM orders WHERE customer_id=7 ORDER BY created_at;
QUERY PLAN
|--SCAN orders
`--USE TEMP B-TREE FOR ORDER BY
sqlite> CREATE INDEX orders_cust_created ON orders(customer_id, created_at);
sqlite> EXPLAIN QUERY PLAN SELECT total FROM orders WHERE customer_id=7 ORDER BY created_at;
QUERY PLAN
`--SEARCH orders USING INDEX orders_cust_created (customer_id=?)
```

The full scan and the temporary sort both disappeared, because the index already returns one customer's rows in date order.
== fail
**1. An index exists but the plan still says `SCAN`.**

The query wraps the column in a function, such as `date(created_at)='2026-01-01'`. Compare the raw column against a range, or create an index on that exact expression.

**2. `LIKE 'abc%'` is slow on an indexed text column.**

`LIKE` is case-insensitive by default, so an ordinary binary index cannot serve it. Declare the column or index `COLLATE NOCASE`, or use `GLOB` for case-sensitive prefixes.

**3. The planner picks a poor index after the data grew.**

It has no statistics about how selective each index is. Run `ANALYZE` or `PRAGMA optimize` and check the plan again.
== real
Reviewers ask for the query plan alongside any new query on a large table. Unused indexes are dropped, since each one slows every insert and update.
== quiz
? What does "USE TEMP B-TREE FOR ORDER BY" tell you?
+ SQLite is sorting the results itself
- The table is corrupt
- The query used a covering index
= An index in the right order would remove that step.
? Which index best serves WHERE customer_id=? ORDER BY created_at?
+ (customer_id, created_at)
- (created_at, customer_id)
- (total)
= Equality column first, sort column second.
? What makes an index covering?
+ It contains all columns the query reads
- It is declared UNIQUE
- It spans every table
= The table itself then need not be visited.

@@ 5 Backup and migration
== why
A SQLite database in use may consist of the main file plus a journal or WAL, so copying one file with `cp` can capture a torn or stale state. SQLite provides safe methods: the online backup API, the shell's `.backup` and `VACUUM INTO`. Schema changes also need a version marker so each installed copy knows which migrations it still lacks.
== concepts
- **.backup** — A shell command using the online backup API to copy a live database consistently.
- **VACUUM INTO** — Writes a compact copy of the database to a new file; the target must not already contain data.
- **user_version** — An integer in the file header that applications use to record their schema version.
- **.recover** — A shell command that salvages what it can from a corrupted file as SQL text.
== example
Record the schema version, take a copy and verify the copy.

```bash
$ sqlite3 shop.db "PRAGMA user_version; PRAGMA user_version=2; PRAGMA user_version; VACUUM INTO 'bk.db';"
0
2
$ sqlite3 bk.db "PRAGMA integrity_check;"
ok
```

The database started at version 0, moved to 2, and the copy passed a structural check.
== fail
**1. A restored copy is missing the most recent transactions.**

Only the `.db` file was copied while committed pages were still in the `-wal` file. Use `.backup` or `VACUUM INTO`, which read a consistent view including the WAL.

**2. A migration runs twice and fails with `duplicate column name`.**

The version number was not updated together with the change. Put the DDL and `PRAGMA user_version=N` in the same transaction, and skip steps at or below the current version.

**3. `database disk image is malformed`.**

Pages are damaged, often by copying a live file, faulty storage or deleting a hot journal. Restore the last verified backup; if there is none, pipe `sqlite3 bad.db .recover` into a new database and check the result.
== real
Applications run pending migrations at startup, after taking a copy of the user's file. Backup jobs run `integrity_check` on the copy and alert when the answer is not `ok`.
== quiz
? Why is plain cp risky on a database in use?
+ It can miss the WAL or catch a half-written state
- It changes the SQL dialect
- It drops all indexes
= A consistent copy needs SQLite's own locking.
? Where can an application keep its schema version?
+ PRAGMA user_version
- PRAGMA page_size
- The file name only
= It is stored in the database header.
? What does PRAGMA integrity_check return for a healthy file?
+ ok
- 0 rows
- true
= Any other output describes the problems found.

@@ 6 Application integration
== why
Application code reaches SQLite through a driver, such as Python's built-in `sqlite3` module. The driver decides how transactions start, how values are bound and how connections are shared between threads. Most integration bugs come from those three areas and not from SQL itself. Binding parameters and owning transaction boundaries prevents the common ones.
== concepts
- **Parameter binding** — Placeholders such as `?` or `:name` send values separately from SQL, which blocks injection.
- **Transaction context** — In Python, `with conn:` commits on success and rolls back on an exception; it does not close the connection.
- **Thread affinity** — Python refuses by default to use a connection in a thread other than the one that created it.
- **Row factory** — `conn.row_factory = sqlite3.Row` lets code read columns by name.
== example
A lookup binds the name as a one-element tuple.

```python
import sqlite3

conn = sqlite3.connect("app.db", timeout=5.0)
conn.execute("PRAGMA foreign_keys=ON")
conn.row_factory = sqlite3.Row

with conn:
    conn.execute("CREATE TABLE IF NOT EXISTS u(name TEXT)")
    conn.execute("INSERT INTO u(name) VALUES (?)", ("bob",))

row = conn.execute("SELECT name FROM u WHERE name = ?", ("bob",)).fetchone()
print(row["name"])   # bob
conn.close()
```

The `with` block committed both statements together before the read.
== fail
**1. `ProgrammingError: Incorrect number of bindings supplied. The current statement uses 1, and there are 3 supplied.`**

A bare string such as `'bob'` was passed where a sequence is expected, so each character became a value. Pass a tuple with a trailing comma: `('bob',)`.

**2. `SQLite objects created in a thread can only be used in that same thread`.**

One connection is shared across request threads. Open a connection per thread or per request; turning off `check_same_thread` requires you to serialise access yourself.

**3. A search box with a quote character breaks the query or returns every row.**

The SQL was built by string formatting. Replace the formatting with placeholders; table or column names, which cannot be bound, must come from a fixed allow list.
== real
A small data access layer opens connections with the same pragmas and timeout everywhere. Code review rejects any SQL assembled from user input.
== quiz
? What does "with conn:" do in Python's sqlite3?
+ Commits or rolls back the transaction
- Closes the connection
- Creates a new database
= The connection stays open afterwards.
? Which call is safe from injection?
+ execute("SELECT * FROM u WHERE name=?", (n,))
- execute("SELECT * FROM u WHERE name='%s'" % n)
- execute(f"SELECT * FROM u WHERE name='{n}'")
= Bound values are never parsed as SQL.
? What can parameter placeholders not stand for?
+ Table names
- Integers
- Text values
= Placeholders replace values, not identifiers.

@@ 7 Performance tuning
== why
Most SQLite slowness is self-inflicted: each insert in its own transaction forces a separate durable commit to disk. Grouping writes, choosing WAL with a suitable `synchronous` level and sizing the page cache usually matter far more than rewriting SQL. Measure with `.timer on` before and after each change so that you keep only what helps.
== concepts
- **Transaction batching** — Wrapping thousands of inserts in one `BEGIN ... COMMIT` pays the disk sync cost once.
- **synchronous** — In WAL mode, `NORMAL` syncs less than `FULL`: the database stays consistent, but the last commits can be lost on power failure.
- **cache_size** — A negative value is a size in KiB, so `-20000` asks for about 20 MB of page cache per connection.
- **PRAGMA optimize** — Refreshes planner statistics where SQLite judges it worthwhile; run it before closing long-lived connections.
== example
A sensor database is configured for frequent small writes, reading the settings back.

```bash
sqlite> PRAGMA journal_mode=WAL;
wal
sqlite> PRAGMA synchronous;
2
sqlite> PRAGMA synchronous=NORMAL;
sqlite> PRAGMA synchronous;
1
sqlite> PRAGMA cache_size=-20000;
sqlite> PRAGMA cache_size;
-20000
```

The value 2 means `FULL` and 1 means `NORMAL`. These two settings apply to this connection, so the application must set them each time it opens.
== fail
**1. Loading 100,000 rows takes minutes.**

The driver is in autocommit mode, so every row is its own transaction. Wrap the load in one transaction and use `executemany`.

**2. Settings were tuned in the shell but the application is no faster.**

`synchronous`, `cache_size` and `busy_timeout` are per connection; only choices such as WAL mode persist in the file. Apply the pragmas in the connection setup code.

**3. After a bulk delete the file is still the same size.**

Freed pages are kept for reuse. Run `VACUUM` in a maintenance window if the space must return to the operating system; it needs free disk space for a temporary copy.
== real
Teams record a baseline with realistic data volume and keep the slowest queries under watch. Durability settings are chosen per product: a cache can lose a second of writes, a payment log cannot.
== quiz
? Why are inserts in one transaction much faster?
+ The durable commit happens once, not per row
- Indexes are removed
- The data is not written to disk
= Syncing to storage is the slow part.
? What does PRAGMA cache_size=-20000 request?
+ About 20,000 KiB of page cache
- 20,000 pages deleted
- A 20,000-row limit
= Negative numbers are sizes in KiB.
? What can be lost with WAL and synchronous=NORMAL after power failure?
+ The most recently committed transactions
- The whole schema
- Nothing, ever
= Consistency is kept, durability of the last commits is not guaranteed.

@@ 8 Security and encryption
== why
SQLite has no users or passwords: anyone who can read the file can read the data. Protection therefore comes from filesystem permissions, disk encryption and, when the file itself must be unreadable, an encryption layer such as SQLCipher or the SQLite Encryption Extension, both of which are separate builds. Files from outside sources also need to be treated as hostile input.
== concepts
- **File permissions** — Restrict the database, its journal files and their directory to the account that runs the application.
- **Encryption builds** — The standard library does not encrypt; SQLCipher and SEE add page-level encryption with a key supplied at open.
- **trusted_schema=OFF** — Stops views and triggers in a database file from calling functions that are not marked safe.
- **secure_delete** — Overwrites deleted content with zeros so it does not linger in free pages.
== example
A quick check shows whether a database file is readable without a key.

```bash
$ head -c 16 shop.db | xxd
00000000: 5351 4c69 7465 2066 6f72 6d61 7420 3300  SQLite format 3.
$ chmod 600 shop.db
$ ls -l shop.db
-rw-------  1 app  app  8192 Jan  5 10:00 shop.db
```

The plain header proves the file is not encrypted, so the `600` mode is the only thing keeping other local accounts out.
== fail
**1. A key is set with `PRAGMA key`, yet the file still starts with `SQLite format 3`.**

The program is linked against standard SQLite, where that pragma does not encrypt anything. Link the encryption build, confirm `PRAGMA cipher_version;` returns a value in SQLCipher, and re-export the data into an encrypted file.

**2. The encryption key is found in the source repository.**

A key shipped with the code protects nothing. Fetch it from the operating system keychain or a secrets service at runtime and rotate the exposed one.

**3. Deleted customer records can still be found with `strings` on the file.**

Free pages and the WAL keep old bytes. Enable `secure_delete`, checkpoint with `TRUNCATE` and run `VACUUM` to rewrite the file.
== real
Mobile and point-of-sale applications use encrypted builds with keys held by the platform keystore. Services that accept uploaded database files run the documented defensive settings before querying them.
== quiz
? What does standard SQLite use to control who reads the data?
+ Operating system file permissions
- GRANT statements
- A password in the header
= There is no built-in user system.
? How can you tell at a glance that a file is unencrypted?
+ It begins with the text SQLite format 3
- It ends in .db
- It is larger than 4 KB
= Encrypted pages do not show that header.
? Which setting overwrites deleted content?
+ PRAGMA secure_delete=ON
- PRAGMA foreign_keys=ON
- PRAGMA synchronous=OFF
= It trades some write speed for erasure.

@@ 9 Testing and CI patterns
== why
SQLite makes database tests cheap: a fresh database can live in memory and vanish when the test ends. The value depends on testing what ships, with the same migrations, pragmas and SQLite version. If production runs a different database engine, SQLite tests can pass while the real system fails. A good suite also proves that an old database file can be upgraded without losing rows.
== concepts
- **:memory: database** — Exists only for one connection, so each new connection starts empty.
- **Real migrations** — Build the test schema by running the migration scripts, not by hand-writing tables in fixtures.
- **Integrity gates** — `PRAGMA integrity_check` and `PRAGMA foreign_key_check` make cheap assertions after a migration test.
- **Upgrade tests** — Keep a small database from each released schema version and migrate it forward in CI.
== example
A pytest fixture builds a schema in memory and proves a constraint.

```python
import sqlite3, pytest

@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript("CREATE TABLE item(qty INTEGER CHECK(qty>0));")
    yield conn
    conn.close()

def test_zero_qty_rejected(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO item VALUES (0)")
```

```bash
$ pytest -q test_item.py
.                                                                        [100%]
1 passed in 0.01s
```

The dot means the insert raised the expected error; a silently accepted row would have failed the test.
== fail
**1. Tables created in setup are missing inside the code under test.**

The code opened its own `:memory:` connection, which is a separate database. Pass the fixture's connection into the code, or use a temporary file per test.

**2. Tests pass on a laptop and fail in CI with a syntax error near `STRICT` or `RETURNING`.**

The CI image carries an older SQLite library. Print `sqlite3.sqlite_version` in the job and pin an image at or above the version your SQL needs.

**3. Tests fail only when run together.**

They share one database file and leave rows behind. Give each test its own `tmp_path` database.
== real
Pipelines run the migration chain against stored old databases before each release. Teams that deploy on a server database keep a second test job against that engine.
== quiz
? What does a second :memory: connection see?
+ Its own empty database
- The first connection's tables
- The last saved file
= Plain in-memory databases are private to a connection.
? Which Python value shows the library version in use?
+ sqlite3.sqlite_version
- sys.version
- sqlite3.paramstyle
= SQL features depend on the SQLite library, not on Python alone.
? How should an upgrade test start?
+ From a database at an older released schema
- From an empty production copy
- By deleting all migrations
= That is the path installed users actually take.

@@ 10 Enterprise edge deployments
== why
Stores, factories, vehicles and kiosks must keep working when the network does not. A local SQLite file takes the writes, and a separate process ships them to a central system later. The hard parts are not SQL: they are unreliable power, many versions in the field, syncing without duplicates and recovering a device nobody can log into.

```mermaid
flowchart LR
  d["device app"] --> db["local SQLite + outbox"] -- "when online" --> api["central API"] --> c["central database"]
```
== concepts
- **Outbox table** — The business row and an "unsent" event are written in one transaction, so neither exists without the other.
- **Idempotent upload** — Each event carries a unique ID, letting the server ignore a repeat after a lost reply.
- **Durability choice** — On devices that lose power, `synchronous=FULL` protects the last committed sale.
- **Single host rule** — Keep the file on the device's own storage; share data between devices through an API, not a shared folder.
== example
A sale and its sync event are committed together, then the sender reads what is pending.

```sql
CREATE TABLE sale(id TEXT PRIMARY KEY, total INTEGER NOT NULL);
CREATE TABLE outbox(event_id TEXT PRIMARY KEY, sale_id TEXT NOT NULL, sent_at TEXT);

BEGIN IMMEDIATE;
INSERT INTO sale VALUES('till3-000481', 1250);
INSERT INTO outbox(event_id, sale_id) VALUES('till3-000481-created', 'till3-000481');
COMMIT;

SELECT event_id FROM outbox WHERE sent_at IS NULL;
-- till3-000481-created
```

The sender sets `sent_at` only after the server acknowledges, so a crash leads to a resend and not to a lost sale.
== fail
**1. The central system shows the same sale twice.**

The device resent after a timeout and the server inserted blindly. Make the event ID unique on the server and treat a conflict as success.

**2. Two devices create records with the same ID.**

Each used its own autoincrementing integer. Include the device identity in the key or generate UUIDs.

**3. A device stops accepting writes with `database or disk is full`.**

Sent events and logs were never pruned. Delete acknowledged rows on a schedule, reserve space and report free disk in device health checks.
== real
Retail and industrial teams roll upgrades out in waves, with migrations that tolerate skipped versions. Devices report schema version, outbox depth and last integrity check so support can see trouble early.
== quiz
? Why write the sale and the outbox row in one transaction?
+ So a crash cannot keep one without the other
- To make the query faster
- To avoid needing a primary key
= Atomicity is what makes later sync reliable.
? What protects against duplicate uploads?
+ A unique event ID checked by the server
- A faster network
- Deleting the outbox first
= Retries are expected, so the receiver must recognise them.
? How should two stores share data?
+ Through a central service they sync with
- By opening one SQLite file over a network share
- By emailing the WAL file
= SQLite locking is not reliable across network filesystems.

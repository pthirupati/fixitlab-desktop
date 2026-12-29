reading: The PostgreSQL, MySQL, SQLite, MongoDB and Redis manuals on their official sites.

@@ 1 Relational model and ACID
== why
A database is where an organisation keeps the facts it cannot afford to get wrong: who owns what, who paid, what is in stock. The relational model, introduced by E. F. Codd in 1970, organises those facts into tables of rows, identified by keys and connected by shared values. Each fact is stored once, and questions nobody anticipated can still be answered by joining tables.

Storing facts correctly is only half of it. Many users change them at the same moment and machines fail halfway through. Transactions address that with four guarantees known as ACID: atomicity, consistency, isolation and durability.

These ideas outlast any product. Whether the engine is PostgreSQL, MySQL or something newer, you will ask the same questions: what identifies a row, which rules must always hold, what happens if the process dies here, and what can another user see while I am working.
== inside
A primary key identifies each row. A foreign key says that a value in one table must exist in another. Normalisation is the discipline of putting each fact in exactly one place, so that an update cannot leave two copies disagreeing.

A transaction groups statements. Atomicity means all of them take effect or none does, which engines achieve by keeping enough history to undo. Durability means a committed change survives a crash, usually because a log record reaches disk before the commit is confirmed. Consistency means declared constraints hold at the end of every transaction. Isolation controls how concurrent transactions see each other.

| Isolation level | Dirty read | Non-repeatable read | Phantom |
|---|---|---|---|
| Read uncommitted | Possible | Possible | Possible |
| Read committed | No | Possible | Possible |
| Repeatable read | No | No | Possible |
| Serializable | No | No | No |

This table is the SQL standard's minimum. Real engines may be stricter: PostgreSQL never performs dirty reads, and its repeatable read also prevents phantoms. Defaults differ too, read committed in PostgreSQL and repeatable read in MySQL InnoDB.

> **Key idea:** consistency in ACID covers only the rules you declare. A rule that lives only in application code is not protected by the database.
== diagram
type: flow
title: The life of a transaction
- Begin: statements now belong to one unit
- Change: rows are modified and undo information is kept
- Check: constraints reject anything that breaks a rule
- Log: the change records are flushed to durable storage
- Commit: the result becomes visible to others
- Or roll back: on any failure every change is discarded
== examples
### A transfer that cannot half happen
Bob is credited first, then the debit breaks a rule. The `COMMIT` that follows can only roll back, so the credit disappears too.

```psql
CREATE TABLE account(id int PRIMARY KEY, owner text NOT NULL, balance int NOT NULL CHECK (balance >= 0));
INSERT INTO account VALUES (1, 'ann', 100), (2, 'bob', 50);
BEGIN;
UPDATE account SET balance = balance + 500 WHERE id = 2;
UPDATE account SET balance = balance - 500 WHERE id = 1;
COMMIT;
SELECT * FROM account ORDER BY id;
```

```output
CREATE TABLE
INSERT 0 2
BEGIN
UPDATE 1
ERROR:  new row for relation "account" violates check constraint "account_balance_check"
DETAIL:  Failing row contains (1, ann, -400).
ROLLBACK
 id | owner | balance
----+-------+---------
  1 | ann   |     100
  2 | bob   |      50
(2 rows)
```

### Keys connect facts and protect them
An outer join keeps the customer who has no invoices, and the foreign key refuses an invoice for a customer who does not exist.

```psql
CREATE TABLE customer(id int PRIMARY KEY, name text NOT NULL);
CREATE TABLE invoice(id int PRIMARY KEY, customer_id int NOT NULL REFERENCES customer, cents int NOT NULL);
INSERT INTO customer VALUES (1, 'Acme'), (2, 'Birch');
INSERT INTO invoice VALUES (10, 1, 500), (11, 1, 250);
SELECT c.name, count(i.id) AS invoices, coalesce(sum(i.cents), 0) AS cents
FROM customer c LEFT JOIN invoice i ON i.customer_id = c.id
GROUP BY c.name ORDER BY c.name;
INSERT INTO invoice VALUES (12, 9, 100);
```

```output
CREATE TABLE
CREATE TABLE
INSERT 0 2
INSERT 0 2
 name  | invoices | cents
-------+----------+-------
 Acme  |        2 |   750
 Birch |        0 |     0
(2 rows)

ERROR:  insert or update on table "invoice" violates foreign key constraint "invoice_customer_id_fkey"
DETAIL:  Key (customer_id)=(9) is not present in table "customer".
```

### A lost update
Two buyers read the stock before either writes. Each subtracts one from the same old number, so one sale vanishes. An atomic decrement does not.

```python
stock = 10
a_saw, b_saw = stock, stock
stock = a_saw - 1
stock = b_saw - 1
print("read then write:", stock)

stock = 10
for _ in ("a", "b"):
    stock -= 1
print("atomic decrement:", stock)
```

```output
read then write: 9
atomic decrement: 8
```
== fail
**1. current transaction is aborted, commands ignored until end of transaction block**

Cause: in PostgreSQL one failed statement poisons the whole transaction, and the code kept going.

Fix: roll back and start again, or place a savepoint before a statement that is allowed to fail.

**2. could not serialize access due to concurrent update**

Cause: at repeatable read or serializable, another transaction changed data yours depended on.

Fix: this is expected behaviour. Retry the whole transaction, including the reads.

**3. deadlock detected**

Cause: two transactions each hold a lock the other needs, typically updating the same rows in opposite order.

Fix: update rows in a consistent order, keep transactions short and retry the one that was cancelled.

**4. Totals disagree between two tables**

Cause: a fact was copied into both and updated separately, with no transaction or constraint.

Fix: store it once and derive the other, or change both in one transaction.
== practice
Design tables for a cinema booking: films, showings, seats and bookings. Declare constraints so that the same seat cannot be booked twice for a showing. Then open two sessions and try. The exercise succeeds when the second booking fails in the database, with no application check involved.
== real
Teams treat the schema as the contract: primary keys everywhere, foreign keys unless there is a measured reason not to, and checks for rules that must never break. Read and write patterns that need stronger protection use `SELECT ... FOR UPDATE` or serializable transactions with retries.

Deliberate denormalisation is common in reporting and caching. It is safe when one source of truth is named and the copies can be rebuilt from it.
== quiz
? Which guarantee means a half finished transfer is never left behind?
+ Atomicity
- Durability
- Isolation
- Availability
= All statements apply or none do.
? What does durability promise?
+ A committed change survives a crash
- Queries always finish quickly
- Two users never wait for each other
- Data is encrypted
= Commit is confirmed only after the change is safely recorded.
? A rule exists only in application code. Which is true?
+ Another program writing to the database can break it
- ACID consistency still enforces it
- The database infers it from past data
- Transactions reject violations automatically
= The database checks only declared constraints.
? Two transactions read a value and each writes value minus one. What is the risk?
+ One update overwrites the other
- Both are rejected by the primary key
- The value doubles
- The table is truncated
= Writing a computed value from a stale read loses work.
? Why normalise?
+ So each fact is stored in one place
- To make every query avoid joins
- To remove the need for keys
- To allow duplicate rows
= One copy cannot contradict itself.

@@ 2 PostgreSQL administration
== why
PostgreSQL does a great deal on its own, and the administrator's work is to keep the conditions under which it can: enough memory but not too much, vacuum keeping up, connections under control, the disk not filling and settings changed deliberately.

Much of its behaviour follows from one design choice. An update does not overwrite a row; it writes a new version and leaves the old one for transactions that may still need it. Readers therefore never block writers. The cost is that old versions accumulate until vacuum removes them, and a single long-running transaction can prevent that for every table.

An administrator who understands that, the write-ahead log and how settings take effect can explain most production problems: tables that keep growing, disks filling with log files, and configuration changes that appear to do nothing.
== inside
A server process, the postmaster, accepts connections and starts one backend process per connection. All share `shared_buffers`, a page cache, and the write-ahead log. Background processes write dirty pages, run checkpoints and run autovacuum.

Each row version carries the transaction that created it and the one that removed it. A query takes a snapshot and sees only the versions valid for it. Vacuum marks space from versions no snapshot can see as reusable, and also freezes old transaction ids to prevent wraparound.

| Setting context | Takes effect | Example |
|---|---|---|
| postmaster | Restart | max_connections, shared_buffers |
| sighup | Reload | autovacuum, log_min_duration_statement |
| superuser or user | Per session or transaction | work_mem |

`work_mem` applies to each sort or hash operation, not to each server, so a high value multiplied by many queries can exhaust memory.

> **Warning:** never delete files in `pg_wal` by hand to free space. They may be needed for crash recovery, replication or archiving, and removing them can destroy the cluster.
== diagram
type: flow
title: What an UPDATE does in PostgreSQL
- Find row: locate the current version visible to the transaction
- Write new: add a new version and mark the old one as replaced
- Log: record the change in the write-ahead log
- Commit: flush the log and make the new version visible
- Linger: the old version stays while any snapshot may need it
- Vacuum: the dead version's space is marked reusable
== examples
### Watch a new row version appear
`ctid` is the physical position of a row version, as page and slot. After an update the visible row sits in a new slot.

```psql
CREATE TABLE t(id int, v text);
INSERT INTO t VALUES (1, 'a');
SELECT ctid, v FROM t;
UPDATE t SET v = 'b';
SELECT ctid, v FROM t;
```

```output
CREATE TABLE
INSERT 0 1
 ctid  | v
-------+---
 (0,1) | a
(1 row)

UPDATE 1
 ctid  | v
-------+---
 (0,2) | b
(1 row)
```

### Which changes need a restart
The server tells you, per setting, when a change takes effect.

```psql
SELECT name, context FROM pg_settings
WHERE name IN ('max_connections', 'shared_buffers', 'work_mem')
ORDER BY name;
```

```output
      name       |  context
-----------------+------------
 max_connections | postmaster
 shared_buffers  | postmaster
 work_mem        | user
(3 rows)
```

### Raise memory for one job only
`SET LOCAL` lasts until the end of the transaction, so a heavy report does not change the setting for anyone else.

```psql
SET work_mem = '4MB';
BEGIN;
SET LOCAL work_mem = '64MB';
SHOW work_mem;
COMMIT;
SHOW work_mem;
```

```output
SET
BEGIN
SET
 work_mem
----------
 64MB
(1 row)

COMMIT
 work_mem
----------
 4MB
(1 row)
```
== fail
**1. FATAL: sorry, too many clients already**

Cause: connections reached `max_connections`, often because each application instance keeps a large pool.

Fix: size pools down and put a pooler such as PgBouncer in front. Raising the limit costs memory and needs a restart.

**2. A table keeps growing although its row count is stable**

Cause: vacuum cannot remove dead versions, commonly because of a session idle in a transaction or an abandoned replication slot.

Fix: find the oldest transaction in `pg_stat_activity` and check `pg_replication_slots`, end what is stale and set `idle_in_transaction_session_timeout`.

**3. No space left on device**

Cause: the write-ahead log or data grew; a failing `archive_command` keeps every segment.

Fix: add space, then repair archiving or remove an unused slot through SQL, not the filesystem.

**4. A setting was edited and nothing changed**

Cause: the file was not reloaded, or the setting needs a restart.

Fix: run `SELECT pg_reload_conf();` and check `pending_restart` in `pg_settings`.
== practice
Create a table, update every row ten times and record its size with `pg_relation_size`. Hold a transaction open in another session, repeat, and run `VACUUM (VERBOSE)`. Then commit and vacuum again. You have succeeded when you can point to the line showing dead tuples that could not be removed.
== real
Administrators monitor connections, cache hit behaviour, dead tuples and last autovacuum per table, transaction id age, replication lag and free disk. `pg_stat_statements` is the usual first stop for finding expensive queries.

Configuration lives in version control, changes are applied to a standby first, and autovacuum is tuned per table for the busiest ones rather than disabled.
== quiz
? Why can a long-running transaction cause table growth?
+ Vacuum must keep versions it might still see
- It copies the table on each query
- It disables checkpoints permanently
- It doubles shared_buffers
= Old snapshots hold back cleanup.
? Changing max_connections requires what?
+ A server restart
- Only a reload
- A new session
- Running ANALYZE
= Its context is postmaster.
? Why is a very large global work_mem dangerous?
+ It applies per operation and many can run at once
- It is reserved entirely at startup
- It shrinks the write-ahead log
- It disables indexes
= Total use is multiplied by concurrent sorts and hashes.
? What should you do when pg_wal fills the disk?
+ Find why segments are retained, such as archiving or a slot
- Delete the oldest files by hand
- Turn off fsync
- Drop the largest index
= Retention has a cause, and manual deletion is destructive.
? How does PostgreSQL perform an update?
+ By writing a new row version
- By overwriting the row in place in every case
- By locking the whole table and rewriting it
- By changing only the index
= This is multiversion concurrency control.

@@ 3 MySQL and InnoDB tuning
== why
MySQL with its default storage engine, InnoDB, runs a very large share of web applications. It performs well out of the box for small datasets and then, as data outgrows memory, its specific design starts to matter more than generic database advice.

The defining feature is that an InnoDB table is its primary key index. Rows are stored inside that B+tree in key order. Every secondary index refers to rows by primary key value. So the choice of primary key affects the size of every index, the locality of inserts and the cost of lookups.

The other large factor is the buffer pool, the memory where pages are cached. Tuning InnoDB is mostly making sure the hot data fits there, that queries touch few pages and that the redo log can absorb bursts of writes without forcing frantic flushing.
== inside
A secondary index entry holds the indexed columns plus the primary key. A lookup through it finds the key, then descends the clustered index to fetch the row, unless the secondary index already contains every column needed.

Changes go first to the buffer pool and the redo log. Dirty pages are written later. Undo logs keep earlier versions for rollback and for consistent reads. To stop one large scan from flushing the whole cache, the buffer pool keeps a young and an old sublist and inserts newly read pages at the head of the old part.

| Variable | Controls | Note |
|---|---|---|
| `innodb_buffer_pool_size` | Page cache | The most important memory setting |
| `innodb_redo_log_capacity` | Redo space (8.0.30 and later) | Larger absorbs write bursts |
| `innodb_flush_log_at_trx_commit` | Durability at commit | 1 is fully durable |
| `max_connections` | Concurrent sessions | Each uses memory |

The default isolation level is repeatable read, and locking reads and writes may lock gaps between index entries to prevent phantoms.

> **Tip:** a long random value such as a text UUID as primary key is copied into every secondary index and scatters inserts across the tree. An increasing integer or time-ordered identifier is kinder to InnoDB.
== diagram
type: flow
title: A lookup through a secondary index
- Parse: the optimiser chooses an index
- Secondary tree: find the entry for the searched value
- Get key: the entry holds the primary key value
- Clustered tree: descend it to the leaf containing the row
- Buffer pool: pages come from memory, or from disk on a miss
- Return: the row is sent to the client
== examples
### Inspect what the optimiser does
Run these on a MySQL server. There is no MySQL in the example runner, so no output is shown.

```conf
EXPLAIN SELECT total FROM orders WHERE customer_id = 42;

-- MySQL 8.0.18 and later: execute and report actual rows and time
EXPLAIN ANALYZE SELECT total FROM orders WHERE customer_id = 42;

-- covering index: the query no longer visits the clustered index
CREATE INDEX idx_cust_total ON orders (customer_id, total);

SHOW VARIABLES LIKE 'innodb_buffer_pool_size';
SHOW GLOBAL STATUS LIKE 'Innodb_buffer_pool_read%';
SHOW ENGINE INNODB STATUS;
```

### Count the tree descents
A model of the clustered design. A covering index saves one descent for every matching row.

```python
def descents(matching_rows, covering):
    secondary = 1
    clustered = 0 if covering else matching_rows
    return secondary + clustered

for rows in (1, 500):
    print(rows, "rows:", descents(rows, False), "without covering,", descents(rows, True), "with")
```

```output
1 rows: 2 without covering, 1 with
500 rows: 501 without covering, 1 with
```

### Why a scan does not have to empty the cache
This simplified model inserts new pages partway down the list. A page becomes young only on a second access.

```python
def run(midpoint):
    young, old = ["hot1", "hot2"], []
    for page in ["s1", "s2", "s3", "s4"]:
        if midpoint:
            old = [page, *old][:2]
        else:
            young = [page, *young][:4]
    return young + old

print("plain LRU:", run(False))
print("midpoint:", run(True))
```

```output
plain LRU: ['s4', 's3', 's2', 's1']
midpoint: ['hot1', 'hot2', 's4', 's3']
```
== fail
**1. ERROR 1205: Lock wait timeout exceeded; try restarting transaction**

Cause: another transaction held a row lock longer than `innodb_lock_wait_timeout`, 50 seconds by default.

Fix: find the blocker with `SHOW ENGINE INNODB STATUS` or the `sys.innodb_lock_waits` view and shorten transactions.

**2. ERROR 1213: Deadlock found when trying to get lock; try restarting transaction**

Cause: two transactions locked rows or gaps in conflicting order.

Fix: retry the transaction, access rows in a consistent order and index the columns used by updates so fewer rows are locked.

**3. ERROR 1040: Too many connections**

Cause: the connection limit was reached, often by slow queries piling up.

Fix: find why sessions are stuck with `SHOW PROCESSLIST`, then pool connections before raising the limit.

**4. An update without an index blocks the whole table's writers**

Cause: InnoDB locks the index records it scans, and with no suitable index it scans them all.

Fix: index the `WHERE` columns and verify with `EXPLAIN`.
== practice
Load a million orders into MySQL in a container. Time a query by customer before an index, with a single-column index and with a covering index, using `EXPLAIN ANALYZE`. Then halve the buffer pool and repeat. You have finished when you can explain each figure in terms of pages visited.
== real
Dedicated database hosts commonly give the buffer pool the majority of memory, leaving room for connections and the operating system. Teams enable the slow query log, summarise it regularly and use the `sys` schema to find unused and redundant indexes.

Schema changes on large tables use online DDL where the operation supports it, or tools that copy the table gradually, rehearsed on a replica first.
== quiz
? What does a secondary index entry point with?
+ The primary key value
- The disk address of the row
- A pointer to the buffer pool slot
- The row number at insert time
= Rows are found through the clustered index.
? Why can a random text primary key hurt InnoDB?
+ It bloats every secondary index and scatters inserts
- It cannot be unique
- It disables transactions
- It prevents replication
= The key is both the storage order and part of each index.
? What does the old sublist in the buffer pool protect against?
+ One large scan evicting frequently used pages
- Loss of committed data
- Deadlocks between writers
- Running out of connections
= New pages must prove useful before being treated as hot.
? innodb_flush_log_at_trx_commit set to 1 means
+ The log is written and flushed at each commit
- Commits are flushed once a minute
- Logging is disabled
- Only the first transaction is durable
= It is the fully durable setting.
? An application receives a deadlock error. What should it do?
+ Retry the transaction
- Restart the database
- Ignore it, the changes were saved
- Raise the isolation level to read uncommitted
= InnoDB rolled the victim back so it can be run again.

@@ 4 SQLite embedded workloads
== why
A database engineer is asked which engine to use far more often than how to tune one. SQLite is the answer that is most often forgotten on one side and overused on the other. It is a library writing a local file, so it removes a server, a network and a set of credentials from the design. It also removes the ability for many machines to write to the same data.

The useful question is about the shape of the workload. Who writes, how often and from where? Data that belongs to one application instance, such as device state, a local catalogue or a per-tenant file, fits well. Data that many independent services update does not.

Choosing it well means knowing how to work with its single writer, how to store semi-structured data in it and what you must build yourself that a server would have provided.
== inside
Each database is a file and each file has one write lock. Throughput for writes therefore depends on how short transactions are and how many changes each carries. An application with many threads usually does best by sending writes to one writer thread through a queue, which batches them and never competes for the lock.

Semi-structured payloads can be stored as JSON text. The `->>` operator, available from 3.38, extracts a value, and a generated column can expose it for indexing without storing it twice.

| Need | Server database | Embedded approach |
|---|---|---|
| Many writers | Built in | Queue into one writer |
| Network access | Built in | Your application exposes an API |
| Tenant separation | Schemas or rows | One file per tenant |
| High availability | Replication | External tools or rebuild from source |
| User permissions | Roles | Application and filesystem |

> **Key idea:** one file per tenant gives independent locks, simple deletion and per-customer backup, at the price of migrating many files and joining across them with difficulty.
== diagram
type: flow
title: Funnelling writes through one connection
- Producers: many threads create changes
- Queue: changes wait in arrival order
- Writer: a single connection takes a batch
- Transaction: the batch is committed once
- Readers: separate connections query concurrently in WAL mode
== examples
### JSON payloads with an indexed field
The device name stays inside the payload, and a generated column makes it searchable.

```sql
CREATE TABLE event(
  id INTEGER PRIMARY KEY,
  payload TEXT CHECK (json_valid(payload)),
  device TEXT GENERATED ALWAYS AS (payload ->> '$.device') VIRTUAL
);
INSERT INTO event(payload) VALUES
  ('{"device":"d1","temp":20}'),
  ('{"device":"d2","temp":25}'),
  ('{"device":"d1","temp":22}');
SELECT device, count(*), max(payload ->> '$.temp') FROM event GROUP BY device ORDER BY device;
CREATE INDEX idx_device ON event(device);
EXPLAIN QUERY PLAN SELECT payload FROM event WHERE device = 'd1';
```

```output
d1|2|22
d2|1|25
QUERY PLAN
`--SEARCH event USING INDEX idx_device (device=?)
```

### Many producers, one writer
Four threads hand rows to a queue. Only the writer touches the database, so no thread can meet a lock.

```python
import queue
import sqlite3
import threading

jobs = queue.Queue()

def producer(n):
    for i in range(50):
        jobs.put((n, i))

threads = [threading.Thread(target=producer, args=(n,)) for n in range(4)]
for t in threads:
    t.start()
for t in threads:
    t.join()

db = sqlite3.connect("ingest.db")
db.execute("CREATE TABLE row(producer INTEGER, seq INTEGER)")
batches = 0
while not jobs.empty():
    batch = [jobs.get() for _ in range(min(80, jobs.qsize()))]
    with db:
        db.executemany("INSERT INTO row VALUES (?, ?)", batch)
    batches += 1
print(db.execute("SELECT count(*), count(DISTINCT producer) FROM row").fetchone(), batches)
```

```output
(200, 4) 3
```

### One file per tenant
Deleting a customer is deleting a file, and no query can leak rows across tenants by forgetting a filter.

```bash
mkdir tenants
for t in acme globex; do
  sqlite3 tenants/$t.db "CREATE TABLE doc(title TEXT); INSERT INTO doc VALUES ('$t plan');"
done
sqlite3 tenants/acme.db "SELECT title FROM doc;"
rm tenants/globex.db
ls tenants
```

```output
acme plan
acme.db
```
== fail
**1. Lock errors appear only under load**

Cause: several threads each write in their own transaction and wait on the single lock.

Fix: enable WAL, set a busy timeout, and funnel writes through one writer when contention persists.

**2. The service is scaled to two instances and data diverges**

Cause: each instance has its own local file.

Fix: move to a server database, or make one instance the sole owner of writes. Do not share the file over a network filesystem.

**3. Data disappears after a redeploy**

Cause: the file lived in a container's temporary filesystem.

Fix: put it on a persistent volume and back it up elsewhere.

**4. malformed JSON**

Cause: a JSON function met text that is not valid JSON in a column with no check.

Fix: add `CHECK (json_valid(payload))` and repair existing rows.
== practice
Take a feature you know and write down its writers, write rate, data size and recovery needs. Decide between SQLite and a server engine and list what you would have to build yourself in each case. The decision is sound when you can state the specific change in requirements that would reverse it.
== real
Common embedded workloads are mobile and desktop application data, gateways that buffer readings while offline, local caches of remote catalogues, build tool indexes and read-mostly web sites on one host.

Teams that run SQLite on servers add continuous replication to object storage, scripts that migrate every tenant file with a record of which succeeded, and monitoring of file and WAL size.
== quiz
? Which workload fits an embedded database best?
+ State owned by a single device application
- A ledger written by dozens of services
- A shared inventory updated from many regions
- A multi-host job queue
= One owner of the data avoids the single-writer and locality limits.
? Why funnel writes through one thread?
+ It removes lock contention and allows batching
- SQLite refuses connections from several threads
- It makes reads impossible to block the disk
- It enables replication
= One writer never competes with another.
? What is a cost of one database file per tenant?
+ Migrations must be applied to many files
- Tenants can see each other's rows
- Backups become impossible
- Indexes are shared between tenants
= Operational work multiplies with the number of files.
? What does a virtual generated column do?
+ Computes a value on read and can be indexed
- Stores a second copy of the payload
- Creates a new table
- Validates foreign keys
= The index stores the computed values, the table does not.
? Why not place the file on a network share for two servers?
+ File locking there is often unreliable and can corrupt data
- SQLite cannot open long paths
- Network shares forbid binary files
- The page size changes
= Correct locking is assumed by the library.

@@ 5 MongoDB document design
== why
In a relational database you model the data and then write whatever queries you need. In a document database you do better by starting from the queries, because the shape of the document decides how many reads a page costs and which updates are atomic.

The central choice is between embedding related data inside a document and referencing it from another collection. Embedding reads everything in one operation and updates it atomically. Referencing avoids duplication and unbounded growth, at the cost of further queries or a `$lookup`.

Neither is correct in general. Good design comes from knowing how large each relationship grows, how often each part changes, and what is read together. A few named patterns cover most cases where the simple answer fails.
== inside
The server reads and writes whole documents and caches them in memory. A large document makes each access heavier even if only one field is wanted. The hard limit is 16 MiB, but designs run into cost long before that.

The extended reference pattern copies a few stable fields, such as a customer's name, beside the reference, so that the common read needs no join. The bucket pattern groups many small readings into one document per device and period. The computed pattern stores a running total updated at write time instead of recalculating on every read.

| Relationship | Usual design | Watch for |
|---|---|---|
| One to one | Embed | Rarely read bulky fields |
| One to few | Embed an array | Growth beyond expectation |
| One to many | Reference from the child | Index on the reference |
| One to very many | Child collection or buckets | Never an unbounded array |
| Many to many | Array of ids or a link collection | Which side is queried |

> **Note:** duplication is a choice with an obligation. Write down which copy is authoritative and what refreshes the others, or accept that the copy records the value at that time, as an invoice address should.
== diagram
type: flow
title: Designing from access patterns
- List operations: what the application reads and writes, and how often
- Size relationships: how many children a parent can ever have
- Group together: embed what is read and changed together
- Split off: reference what grows without bound or changes alone
- Apply patterns: bucket, extended reference or computed values
- Validate: enforce the agreed shape and index the lookups
== examples
### Keep the name, keep the reference
The order shows the customer's name without a second query. The order records the name as it was when placed.

```mongo
db.customer.insertOne({ _id: "c1", name: "Ada", email: "ada@x.test", notes: "long history" });
const c = db.customer.findOne({ _id: "c1" });
db.purchase.insertOne({ _id: 1, customer: { id: c._id, name: c.name }, total: 40 });
db.customer.updateOne({ _id: "c1" }, { $set: { name: "Ada L." } });
console.log(JSON.stringify(db.purchase.findOne({ _id: 1 })));
console.log(db.customer.findOne({ _id: "c1" }).name);
```

```output
{"_id":1,"customer":{"id":"c1","name":"Ada"},"total":40}
Ada L.
```

### Buckets of bounded size
Each bucket takes at most three readings. The filter skips full buckets, so the upsert starts a new one.

```mongo
let next = 0;
for (const temp of [20, 21, 23, 22, 25]) {
  db.bucket.updateOne(
    { device: "d1", count: { $lt: 3 } },
    { $push: { temps: temp }, $inc: { count: 1, sum: temp }, $setOnInsert: { _id: ++next } },
    { upsert: true }
  );
}
for (const b of db.bucket.find({}, { device: 0 }).sort({ _id: 1 }).toArray()) console.log(JSON.stringify(b.temps), b.count, b.sum);
```

```output
[20,21,23] 3 64
[22,25] 2 47
```

### Maintain a total at write time
One atomic update records the rating and keeps the figures needed for an average.

```mongo
db.product.insertOne({ _id: "p1", ratings: 0, stars: 0 });
for (const s of [5, 3, 4]) db.product.updateOne({ _id: "p1" }, { $inc: { ratings: 1, stars: s } });
const p = db.product.findOne({ _id: "p1" });
console.log(p.ratings, p.stars, p.stars / p.ratings);
```

```output
3 12 4
```
== fail
**1. Writes to popular documents keep getting slower**

Cause: an array inside them grows with every event, so each change handles an ever larger document.

Fix: move the items to a child collection or bucket them.

**2. Copies of a name disagree**

Cause: duplicated data was updated in one place only.

Fix: decide whether the copy is historical. If it must follow, update it from a change stream or in the same transaction.

**3. A page needs five queries in a loop**

Cause: a relational model was carried over unchanged, one collection per entity.

Fix: embed what that page reads, or use one `$lookup` with an index on the foreign field.

**4. Upserts create many half empty buckets**

Cause: concurrent upserts found no matching bucket at the same moment, and nothing made the bucket key unique.

Fix: tolerate a few extra buckets, or key the bucket by device and period with a unique index and retry on duplicate key.
== practice
Design the storage for a course platform with courses, lessons, enrolments and per-lesson progress. List the five main operations first, then draw the documents. Justify each embed or reference. It works when the dashboard needs no more than two queries and no array can grow without limit.
== real
Design reviews for document databases ask for the operation list with expected volumes before any collection is created. Validators fix the agreed shape and a version field lets old documents be upgraded as they are read.

Teams revisit the model when access patterns change, using a migration that writes both shapes for a while, backfills and then removes the old one.
== quiz
? What should drive a document design first?
+ How the data is read and written
- Third normal form
- The alphabetical order of fields
- The number of servers
= The document shape determines the cost of each operation.
? Which relationship should never be an embedded array?
+ One that can grow without limit
- One with two or three items
- Items always read with the parent
- Values that are changed atomically with the parent
= Unbounded arrays become slow and can hit the size limit.
? What does the extended reference pattern copy?
+ A few frequently read, rarely changing fields
- The entire related document
- Only the _id
- All indexes
= It removes the common join while keeping duplication small.
? Why store a running sum and count?
+ Reads need not recompute over every item
- It makes writes unnecessary
- It replaces the need for _id
- Sums cannot be aggregated later
= Work moves to write time where it is cheap and atomic.
? When is outdated duplicated data correct?
+ When it records the value at the time, as on an invoice
- When nobody has reported it
- When the collection has no index
- When the document is smaller than 1 MiB
= Some copies are history, not a mirror.

@@ 6 Redis caching patterns
== why
Putting Redis in front of a database is easy to do and hard to do correctly, because there is no transaction spanning the two. Any write touches one system and then the other, and a crash, a timeout or an unlucky interleaving between those steps leaves them disagreeing.

This lesson looks at the cache from the database engineer's side: not which commands to use, but how long a wrong value can survive and how to bound it. The answer differs by data. A product description may be stale for minutes. A permission that was just revoked may not be stale at all.

The goal is to state the guarantee your design actually gives, then decide whether the feature can live with it. A design that cannot be described in those terms will fail in a way nobody predicted.
== inside
The classic race has two actors. A reader misses the cache and reads version 1 from the database. A writer commits version 2 and deletes the key. The reader, delayed, now stores version 1. The cache holds old data until it expires, although every step looked correct.

One defence is to store a version with the value and let Redis accept only newer ones, checked atomically in a script. Another is to drive invalidation from the database itself: the transaction writes an outbox row, or a consumer follows the change log, so that an invalidation cannot be forgotten even if the application crashes after committing.

| Design | Stale window | Cost |
|---|---|---|
| TTL only | Up to the TTL | None |
| Delete after write | Race or crash, up to TTL | Small |
| Versioned set | Older values refused | A version column |
| Outbox or change log invalidation | Processing delay | A relay process |
| No cache | None | Full database load |

> **Warning:** do not cache authorisation decisions or balances used to approve a write unless you have decided, explicitly, how stale they may be.
== diagram
type: flow
title: Invalidation that survives a crash
- Commit: the data change and an outbox row are saved together
- Relay: a worker reads unprocessed outbox rows
- Invalidate: it deletes the cache key in Redis
- Mark done: the row is marked only after the delete succeeds
- Retry: after a failure the same delete is repeated harmlessly
- Backstop: a lifetime removes anything still missed
== examples
### The race, step by step
No server is needed to see it. Each line of code is one moment in time.

```python
db, cache = {"price": (1, 100)}, {}

reader_copy = db["price"]
db["price"] = (2, 120)
cache.pop("price", None)
cache["price"] = reader_copy

print("database:", db["price"])
print("cache:", cache["price"])
```

```output
database: (2, 120)
cache: (1, 100)
```

### Accept only newer versions
The script compares versions and writes in one atomic step, so the late reader is refused.

```redis
EVAL "local v=redis.call('HGET',KEYS[1],'v') if v and tonumber(v)>=tonumber(ARGV[1]) then return 0 end redis.call('HSET',KEYS[1],'v',ARGV[1],'price',ARGV[2]) return 1" 1 cache:price 2 120
EVAL "local v=redis.call('HGET',KEYS[1],'v') if v and tonumber(v)>=tonumber(ARGV[1]) then return 0 end redis.call('HSET',KEYS[1],'v',ARGV[1],'price',ARGV[2]) return 1" 1 cache:price 1 100
HGET cache:price price
```

```output
(integer) 1
(integer) 0
"120"
```

### An outbox relay
The application writes only to the database. The relay removes the cached copy, and running it again does nothing.

```python
import sqlite3
import redis

r = redis.Redis(db=12, decode_responses=True)
r.flushdb()
r.set("product:7", "old name")

db = sqlite3.connect(":memory:")
db.execute("CREATE TABLE product(id INTEGER PRIMARY KEY, name TEXT)")
db.execute("CREATE TABLE outbox(seq INTEGER PRIMARY KEY, cache_key TEXT, done INTEGER DEFAULT 0)")
db.execute("INSERT INTO product VALUES (7, 'old name')")
with db:
    db.execute("UPDATE product SET name = 'new name' WHERE id = 7")
    db.execute("INSERT INTO outbox(cache_key) VALUES ('product:7')")

def relay():
    rows = db.execute("SELECT seq, cache_key FROM outbox WHERE done = 0 ORDER BY seq").fetchall()
    for seq, key in rows:
        r.delete(key)
        with db:
            db.execute("UPDATE outbox SET done = 1 WHERE seq = ?", (seq,))
    return len(rows)

print("cached before:", r.get("product:7"))
print("relayed:", relay())
print("cached after:", r.get("product:7"))
print("second run:", relay())
```

```output
cached before: old name
relayed: 1
cached after: None
second run: 0
```
== fail
**1. Values stay wrong until the TTL although writes delete the key**

Cause: a slow reader stored an older value after the delete.

Fix: compare versions on write, keep lifetimes short, or delete a second time after a delay as a mitigation.

**2. Cache and database disagree after a deployment crash**

Cause: the process died between the commit and the invalidation.

Fix: derive invalidations from an outbox or the change log instead of in-request code.

**3. A rolled back change appears in the cache**

Cause: the cache was updated before the transaction committed.

Fix: touch the cache only after commit.

**4. A replica read refills the cache with old data**

Cause: after invalidation the miss was served by a lagging database replica.

Fix: refill from the primary, or include a version and refuse older ones.
== practice
For three kinds of data in an application you know, write the longest acceptable staleness. Choose a design from the table for each. Then inject a failure, by killing the process after the commit, and check that the stale window stays within what you wrote.
== real
Mature systems describe cache guarantees per data type, always set lifetimes and compare a sample of cached values with the database to measure real disagreement. That measurement often reveals a writer nobody knew about, such as a batch job updating tables directly.

Invalidation from the change log is popular because it covers every writer. The relay is monitored like any consumer, with an alert on its delay.
== quiz
? Why can delete-after-write still leave stale data?
+ A reader that loaded the old row can store it afterwards
- Deletes in Redis are not permanent
- The database ignores the commit
- TTLs stop working after a delete
= The reader and writer interleave between two systems.
? What does an outbox guarantee?
+ The invalidation is recorded if and only if the change commits
- The cache is updated inside the database transaction
- No stale read is ever possible
- Redis becomes durable
= It closes the gap left by a crash after commit, not the processing delay.
? Why must the relay's action be repeatable?
+ It may crash after acting and before marking the row
- Redis executes each command twice
- The outbox stores no keys
- Transactions replay automatically
= Deleting a key again is harmless.
? When should the cache be changed relative to the transaction?
+ After it commits
- Before it begins
- While it holds locks, whatever the outcome
- Only if it rolls back
= Uncommitted data may never become true.
? What is the role of a TTL in an invalidation design?
+ A limit on how long a missed invalidation can matter
- A replacement for versions in every case
- A way to make writes atomic
- A guarantee of freshness
= It is the backstop.

@@ 7 Backups, PITR, and restore drills
== why
Every storage system eventually loses data: a bad migration, a mistaken `DELETE` without a `WHERE`, a failed disk, an attacker or a region outage. The backup strategy decides whether that is an inconvenient afternoon or the end of the business.

Two targets make the strategy measurable. The recovery point objective is how much data may be lost, expressed as time. The recovery time objective is how long recovery may take. They are business decisions, and each tightening costs money.

Point-in-time recovery answers the most common disaster, the human one. Instead of returning to last night, you restore to the second before the mistake. It works on the same principle in every major engine: a base copy plus a complete, ordered record of changes. Break that chain anywhere and recovery stops at the break.
== inside
The engine logs every change before applying it to data files: the write-ahead log in PostgreSQL, the binary log in MySQL (alongside InnoDB's redo log), the oplog in MongoDB. Recovery loads a base backup and replays the log up to a chosen time or position.

In PostgreSQL the base comes from `pg_basebackup` or a snapshot taken between backup start and stop calls, and `archive_command` copies each finished log segment, 16 MB by default, elsewhere. Because a segment is archived only when full, a quiet server also needs `archive_timeout` or streaming of the log to meet a tight recovery point.

| Backup type | Restores to | Restore speed | Notes |
|---|---|---|---|
| Logical dump | Dump time | Slow, rebuilds indexes | Portable across versions |
| Physical base backup | Backup end | Fast | Same major version |
| Base plus log archive | Any later moment | Base plus replay | Needs an unbroken chain |
| Storage snapshot | Snapshot time | Very fast | Must be atomic |

> **Warning:** a replica is not a backup, and a backup reachable with the same credentials as the database can be destroyed by the same attacker.
== diagram
type: flow
title: Point-in-time recovery
- Incident: identify the time of the damaging change
- Pick base: the newest backup that finished before that time
- Restore: unpack it on a separate server
- Replay: apply archived log up to the target
- Inspect: verify the data before anyone uses it
- Cut over: redirect the application or copy rows back
== examples
### Configure archiving and a recovery target
PostgreSQL settings, shown without output because they need a server restart and real archive storage.

```conf
# postgresql.conf on the primary
wal_level = replica
archive_mode = on
archive_command = 'test ! -f /archive/%f && cp %p /archive/%f'
archive_timeout = 60

# on the restored server, then create an empty file named recovery.signal
restore_command = 'cp /archive/%f %p'
recovery_target_time = '2026-03-14 09:26:00+00'
recovery_target_action = 'pause'
```

### Measure log volume
Log positions are byte addresses, so their difference is the amount of log produced between two moments. This is how archive storage is estimated.

```psql
SELECT pg_wal_lsn_diff('0/3000000', '0/1000000') AS bytes;
SELECT pg_size_pretty(pg_wal_lsn_diff('0/3000000', '0/1000000')) AS size;
```

```output
  bytes
----------
 33554432
(1 row)

 size
-------
 32 MB
(1 row)
```

### Choose the recovery chain
The planner takes the newest base before the target and checks that no log segment is missing after it.

```python
bases = {"mon": 10, "wed": 30, "fri": 50}
segments = set(range(1, 61)) - {44}

def plan(target):
    name, start = max(((n, s) for n, s in bases.items() if s <= target), key=lambda b: b[1])
    missing = [i for i in range(start, target + 1) if i not in segments]
    if missing:
        return f"{name}: recovery stops before segment {missing[0]}"
    return f"{name}: replay segments {start} to {target}"

print(plan(42))
print(plan(48))
print(plan(55))
```

```output
wed: replay segments 30 to 42
wed: recovery stops before segment 44
fri: replay segments 50 to 55
```
== fail
**1. Recovery ends before the requested time**

Cause: a log file is missing from the archive or archiving stopped days ago.

Fix: monitor `pg_stat_archiver` or its equivalent for failures and age, and take a new base backup after any gap.

**2. requested recovery stop point is before consistent recovery point**

Cause: the chosen base backup finished after the target time.

Fix: start from an earlier base backup.

**3. The dump file exists and is empty or truncated**

Cause: the job failed and only the file's existence was checked.

Fix: check the exit status, size and a restore. In shell pipelines use `set -o pipefail`.

**4. The restore works but takes far longer than promised**

Cause: index rebuilding or log replay was never timed with realistic volume.

Fix: rehearse at full size, take base backups more often or use physical backups.
== practice
Run PostgreSQL with archiving in a container. Take a base backup, insert rows, note the time, delete the table's contents, and recover to the noted time on a second instance. The drill passes when the rows are back, and you have recorded the elapsed time and every command for a runbook.
== real
Organisations keep multiple generations, encrypt them, copy them to another account and region, and make some immutable for a retention period. Tools such as pgBackRest or Barman, or a managed service's continuous backup, handle archiving and retention.

Restore drills are automated where possible: restore last night's backup to a scratch server, run integrity checks and row counts, report the duration and alert on failure.
== quiz
? What two things does point-in-time recovery need?
+ A base backup and an unbroken log after it
- A replica and a cache
- A logical dump and the indexes
- Two primaries
= Replay starts from a known copy and follows the changes.
? A segment is missing from the archive. What can be recovered?
+ Only up to the point before the gap
- Everything except that segment's rows
- Nothing at all, including the base backup
- The latest state
= Log records must be applied in order.
? What does the recovery time objective limit?
+ How long restoring may take
- How much data may be lost
- How many backups are kept
- How large the database may grow
= It is a duration of unavailability.
? Why is a successful backup job not proof?
+ Only a restore shows the copy is usable
- Jobs cannot report errors
- Backups expire within hours
- Exit codes are always zero
= Many faults appear only at restore time.
? Why store copies under separate credentials?
+ A compromise of the database account cannot delete them
- Restores become faster
- It compresses the files
- It removes the need for drills
= Isolation protects against attacks and mistakes alike.

@@ 8 Replication and high availability
== why
High availability means the service keeps working when a component fails. For a database that requires a second copy that is nearly current, a way to promote it, a way to send clients to it and a guarantee that the old primary cannot keep accepting writes.

Replication supplies only the first. The rest is where real outages happen: a promotion that nobody triggered, clients still connected to the dead host, or two servers both believing they are primary.

The central trade is between waiting and losing. If commit waits for a standby, a failover loses nothing, but a slow or unreachable standby slows or stops writes. If it does not wait, writes stay fast and the newest ones can vanish. No configuration removes the trade; you choose a side for each kind of data.
== inside
Physical replication ships the log and replays it, producing a byte-level copy. Logical replication decodes the log into row changes, which can feed selected tables to a different version or system.

In PostgreSQL, `synchronous_commit` together with `synchronous_standby_names` decides what a commit waits for.

| synchronous_commit | With a synchronous standby, commit waits for |
|---|---|
| off | Nothing, not even the local flush |
| local | Local flush only |
| remote_write | Standby has written to its operating system |
| on | Standby has flushed to disk |
| remote_apply | Standby has applied it, so reads there see it |

Automatic failover needs a decision maker that cannot itself split, usually a consensus store used by a manager such as Patroni, and fencing: a way to make sure the old primary stops, for example by losing a lease, being powered off or being rejected by a proxy.

> **Key idea:** availability and durability settings are separate. A standby that is synchronous and alone becomes a new point of failure, so synchronous setups normally have at least two candidates.
== diagram
type: flow
title: A safe failover
- Detect: health checks fail for longer than the threshold
- Agree: a quorum confirms the primary is gone
- Fence: the old primary is prevented from writing
- Choose: the most advanced standby is selected
- Promote: it becomes the new primary
- Redirect: the proxy or DNS sends clients to it
- Rebuild: the old server rejoins as a standby
== examples
### Ask a server what it is
A primary is not in recovery. The second query shows what commits wait for on this server.

```psql
SELECT pg_is_in_recovery();
SHOW synchronous_commit;
```

```output
 pg_is_in_recovery
-------------------
 f
(1 row)

 synchronous_commit
--------------------
 on
(1 row)
```

### What a crash loses
The primary dies after confirming three writes while the standby has received two. Synchronous commit would never have confirmed the third.

```python
def crash(synchronous):
    standby_received = 2
    confirmed = [n for n in (1, 2, 3) if not synchronous or n <= standby_received]
    lost = [n for n in confirmed if n > standby_received]
    return f"confirmed={confirmed} lost={lost}"

print("async:", crash(False))
print("sync: ", crash(True))
```

```output
async: confirmed=[1, 2, 3] lost=[3]
sync:  confirmed=[1, 2] lost=[]
```

### Fencing with a rising token
Storage accepts a write only from the newest leader. A paused old primary that wakes up is refused.

```python
class Storage:
    term = 0
    def write(self, term, value):
        if term < self.term:
            return f"rejected {value} from term {term}"
        self.term = term
        return f"stored {value} from term {term}"

disk = Storage()
print(disk.write(1, "a"))
print(disk.write(2, "b"))
print(disk.write(1, "c"))
```

```output
stored a from term 1
stored b from term 2
rejected c from term 1
```
== fail
**1. cannot execute INSERT in a read-only transaction**

Cause: the client is connected to a standby, often after a failover.

Fix: route writes through an endpoint that follows the primary, or use `target_session_attrs=read-write` in the connection string.

**2. All writes hang**

Cause: synchronous replication is configured and no synchronous standby is available.

Fix: restore a standby or deliberately change `synchronous_standby_names`, knowing that protection is reduced.

**3. Two primaries with different data**

Cause: a standby was promoted while the old primary was only unreachable, and nothing fenced it.

Fix: stop one, reconcile the differences by hand and add fencing with quorum before enabling automation again.

**4. The primary's disk fills with log**

Cause: a replication slot belongs to a standby that no longer exists.

Fix: drop the slot with `pg_drop_replication_slot` and alert on inactive slots.
== practice
Set up a primary and a streaming standby in containers. Stop the primary, promote the standby with `pg_promote()`, and point a looping insert script at it. Then start the old primary and explain why it must not accept writes. Success includes a list of acknowledged rows that were lost, if any.
== real
Production designs spread members across zones, keep a third voter somewhere independent and put clients behind a proxy or virtual endpoint. Failover is exercised on purpose, because untested automation tends to fail during the first real event.

Disaster recovery in another region usually replicates asynchronously, with a stated amount of possible loss and a human decision to switch.
== quiz
? What is fencing for?
+ Ensuring the old primary cannot accept writes
- Encrypting replication traffic
- Speeding up log replay
- Blocking read queries on standbys
= It prevents split brain.
? A single synchronous standby fails. What happens to writes?
+ They wait, because confirmation cannot arrive
- They continue asynchronously by default
- They are written to the standby's disk later and confirmed now
- The primary shuts down
= Synchronous means commit depends on the standby.
? Which setting makes a standby's reads reflect a confirmed commit?
+ remote_apply
- local
- off
- remote_write
= Only apply makes the change visible there.
? How can logical replication differ from physical?
+ It can copy selected tables as row changes
- It copies files byte by byte
- It cannot cross versions
- It needs no log
= Logical decoding works at the level of changes.
? Why is a replica alone not high availability?
+ Someone or something still has to promote it and move clients safely
- Replicas cannot hold all the data
- Replicas are always read-only forever
- A replica shares the primary's memory
= Failover is more than copying.

@@ 9 Security, auditing, and compliance
== why
Databases hold the information that laws and contracts care about: personal details, payments, health and credentials. A breach is measured in customers, fines and trust. An auditor asks three questions: who can see this data, how do you know, and what did they actually do.

The engineering answers are least privilege, separation of duties, encryption, and records that cannot quietly be altered. Frameworks such as GDPR, PCI DSS and HIPAA differ in detail but keep returning to these controls.

Security work fails when it is added at the end. An application that connects as the superuser cannot be restricted later without finding every query it makes. Roles, ownership and auditing are cheap to design at the start and expensive to retrofit.
== inside
In PostgreSQL, roles own objects and hold privileges, and login roles inherit from group roles. Row-level security attaches a predicate to a table so that each role sees only permitted rows. Table owners and superusers bypass it unless `FORCE ROW LEVEL SECURITY` is set for owners.

Auditing can use triggers for data changes, or the pgAudit extension for statement logging. Either way the records should leave the database host, where the people being audited cannot edit them.

| Control | Protects against | Gap it leaves |
|---|---|---|
| Least-privilege roles | Excess access | Misuse within the grant |
| Row-level security | Cross-tenant reads | Owners and superusers |
| TLS | Network interception | Data at rest |
| Disk encryption | Stolen media | A logged-in user |
| Column encryption | Curious administrators | Key handling mistakes |
| Audit log | Undetected actions | Nothing is prevented |

> **Note:** compliance is evidence, not intention. If you cannot show who had access last quarter, an auditor will treat the control as absent.
== diagram
type: layers
title: Defence in depth for data
- Network: only application and admin hosts can reach the database
- Identity: individual accounts with strong authentication
- Privilege: roles grant the minimum on each object
- Rows and columns: policies and masking narrow what is visible
- Encryption: data is protected in transit and at rest
- Audit: actions are recorded and shipped elsewhere
== examples
### Each tenant sees only its rows
The policy filters reads and checks writes. No delete privilege was granted at all.

```psql
CREATE ROLE dbeng_tenant NOLOGIN;
CREATE TABLE doc(tenant text NOT NULL, title text NOT NULL);
INSERT INTO doc VALUES ('acme', 'plan'), ('globex', 'budget');
GRANT USAGE ON SCHEMA public TO dbeng_tenant;
GRANT SELECT, INSERT ON doc TO dbeng_tenant;
ALTER TABLE doc ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_rows ON doc USING (tenant = current_setting('app.tenant'));
SET ROLE dbeng_tenant;
SET app.tenant = 'acme';
SELECT title FROM doc;
INSERT INTO doc VALUES ('globex', 'forged');
DELETE FROM doc;
RESET ROLE;
DROP TABLE doc;
REVOKE USAGE ON SCHEMA public FROM dbeng_tenant;
DROP ROLE dbeng_tenant;
```

```output
CREATE ROLE
CREATE TABLE
INSERT 0 2
GRANT
GRANT
ALTER TABLE
CREATE POLICY
SET
SET
 title
-------
 plan
(1 row)

ERROR:  new row violates row-level security policy for table "doc"
ERROR:  permission denied for table doc
RESET
DROP TABLE
REVOKE
DROP ROLE
```

### Record what changed
A trigger writes the old and new values in the same transaction as the change.

```psql
CREATE TABLE salary(emp text PRIMARY KEY, amount int);
CREATE TABLE audit(seq serial, emp text, old_amount int, new_amount int);
CREATE FUNCTION log_salary() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO audit(emp, old_amount, new_amount) VALUES (NEW.emp, OLD.amount, NEW.amount);
  RETURN NEW;
END $$;
CREATE TRIGGER salary_audit AFTER UPDATE ON salary FOR EACH ROW EXECUTE FUNCTION log_salary();
INSERT INTO salary VALUES ('kim', 100);
UPDATE salary SET amount = 120;
SELECT * FROM audit;
```

```output
CREATE TABLE
CREATE TABLE
CREATE FUNCTION
CREATE TRIGGER
INSERT 0 1
UPDATE 1
 seq | emp | old_amount | new_amount
-----+-----+------------+------------
   1 | kim |        100 |        120
(1 row)
```

### Make tampering detectable
Each record's hash includes the previous one, so editing history changes every later value.

```python
import hashlib

def chain(entries):
    previous, out = "", []
    for entry in entries:
        previous = hashlib.sha256((previous + entry).encode()).hexdigest()
        out.append(previous)
    return out

original = chain(["grant ann", "read salary", "revoke ann"])
edited = chain(["grant ann", "read nothing", "revoke ann"])
print([a == b for a, b in zip(original, edited)])
```

```output
[True, False, False]
```
== fail
**1. permission denied for schema public**

Cause: since PostgreSQL 15 ordinary roles can no longer create objects in `public` by default.

Fix: create a dedicated schema and grant rights on it, rather than restoring broad access.

**2. Row-level security appears to do nothing**

Cause: the test connected as the table owner or a superuser, which bypass policies.

Fix: test with the application's role, and add `FORCE ROW LEVEL SECURITY` if the owner must be limited.

**3. permission denied for table orders after a new table was added**

Cause: grants apply to existing objects only.

Fix: set `ALTER DEFAULT PRIVILEGES` for the role that creates tables.

**4. The audit log contains passwords or personal data**

Cause: full statements with literal values were logged.

Fix: use parameterised queries, configure what is logged, and protect and expire the logs as sensitive data.
== practice
Create an owner role that runs migrations, an application role that can read and write rows, and a reporting role limited to a view that hides email addresses. Attempt a forbidden action with each. It passes when all three attempts fail and the error names the missing privilege.
== real
Organisations give people individual accounts through their identity provider, grant elevated access for a limited time with an approval, rotate application secrets from a vault and review grants every quarter.

Data is classified, retention periods are enforced by jobs, and test environments use masked or synthetic data instead of production copies.
== quiz
? Why should an application not connect as a superuser?
+ A flaw in it would expose and change everything
- Superusers cannot run queries
- It disables indexes
- It prevents backups
= Least privilege bounds the damage.
? Who is not restricted by row-level security by default?
+ The table owner and superusers
- Roles with only SELECT
- Members of a group role
- New login roles
= Owners need FORCE to be limited.
? Why ship audit records off the database host?
+ So the people being audited cannot alter them
- To make queries faster
- Databases cannot store text
- To avoid using TLS
= Independence gives the record its value.
? What does disk encryption not protect against?
+ A user who can log in and query
- A stolen powered-off drive
- A discarded disk
- A copied raw volume without the key
= The running server decrypts for its users.
? What does a hash chain provide?
+ Evidence that earlier entries were changed
- Encryption of the entries
- Prevention of all deletion
- Faster log search
= Any edit breaks the hashes that follow, given a trusted copy of the latest one.

@@ 10 Enterprise DBA operations
== why
At scale the database team owns dozens or thousands of instances that other teams depend on. The work moves from fixing individual servers to building routines: provisioning, change management, capacity planning, monitoring, incident response and lifecycle upgrades.

The goal is predictable service. That is expressed as objectives, for example a share of queries that succeed within a latency limit, and an error budget that says how much failure is tolerable before reliability work takes priority over new features.

Most incidents follow changes. A schema change that takes a lock at the wrong moment can stop an application although the statement itself is correct. An operator therefore needs to know not only what a change does but what it blocks, for how long, and how to stop it.
== inside
In PostgreSQL many `ALTER TABLE` forms take an access exclusive lock. Even a fast one must first wait for running queries, and while it waits, new queries queue behind it. A short `lock_timeout` makes the change give up instead of causing a pile-up.

Safe schema changes are split. Add a constraint as `NOT VALID`, which checks new rows immediately, then `VALIDATE` it later under a weaker lock. Build indexes with `CONCURRENTLY`, which avoids blocking writes but takes longer and can leave an invalid index if it fails.

| Change | Risky form | Safer form |
|---|---|---|
| New index | `CREATE INDEX` | `CREATE INDEX CONCURRENTLY` |
| New check or foreign key | Validated at once | `NOT VALID` then `VALIDATE` |
| Rename a column | In place | Add, copy, switch, drop later |
| Big data fix | One statement | Batches with pauses |

> **Tip:** every change needs a stated abort condition, such as lag above a limit or error rate above baseline, decided before it starts and not during.
== diagram
type: flow
title: Change management for a schema change
- Propose: statement, locks taken, expected duration and rollback
- Review: a second person checks it
- Rehearse: run on a recent copy of production
- Schedule: choose a window and tell the owners
- Execute: with timeouts and live monitoring
- Verify: confirm the result and close or revert
== examples
### Add a rule to a table with bad data
New rows are checked at once. Validation succeeds only after the old bad row is repaired.

```psql
CREATE TABLE orders(id int, qty int);
INSERT INTO orders VALUES (1, 5), (2, -1);
ALTER TABLE orders ADD CONSTRAINT qty_positive CHECK (qty > 0) NOT VALID;
INSERT INTO orders VALUES (3, 0);
ALTER TABLE orders VALIDATE CONSTRAINT qty_positive;
UPDATE orders SET qty = 1 WHERE id = 2;
ALTER TABLE orders VALIDATE CONSTRAINT qty_positive;
```

```output
CREATE TABLE
INSERT 0 2
ALTER TABLE
ERROR:  new row for relation "orders" violates check constraint "qty_positive"
DETAIL:  Failing row contains (3, 0).
ERROR:  check constraint "qty_positive" of relation "orders" is violated by some row
UPDATE 1
ALTER TABLE
```

### Build an index without blocking writers
Set a lock limit first, then confirm that the finished index is valid.

```psql
SET lock_timeout = '2s';
CREATE TABLE parcel(id int, region text);
CREATE INDEX CONCURRENTLY idx_parcel_region ON parcel(region);
SELECT indisvalid FROM pg_index WHERE indexrelid = 'idx_parcel_region'::regclass;
```

```output
SET
CREATE TABLE
CREATE INDEX
 indisvalid
------------
 t
(1 row)
```

### Forecast when the disk fills
A straight line through recent growth is crude, but it turns a surprise into a dated task.

```python
size_gb = [610, 618, 627, 634, 642]
capacity_gb, alert_at = 1000, 0.8

weekly = (size_gb[-1] - size_gb[0]) / (len(size_gb) - 1)
weeks = (capacity_gb * alert_at - size_gb[-1]) / weekly
print(f"growth per week: {weekly:.1f} GB")
print(f"weeks until alert level: {weeks:.1f}")
```

```output
growth per week: 8.0 GB
weeks until alert level: 19.8
```
== fail
**1. canceling statement due to lock timeout**

Cause: the change could not get its lock because long queries held the table.

Fix: this is the protection working. Find the blockers, then retry at a quieter time.

**2. CREATE INDEX CONCURRENTLY cannot run inside a transaction block**

Cause: a migration tool wraps each migration in a transaction.

Fix: mark that migration as non-transactional in the tool.

**3. A failed concurrent build leaves an invalid index**

Cause: an error or cancellation stopped it, and it still costs writes.

Fix: find it through `pg_index.indisvalid`, drop it with `DROP INDEX CONCURRENTLY` and retry.

**4. The same alert fires daily and is ignored**

Cause: it has no action or its threshold is wrong.

Fix: give every alert an owner and a runbook, and delete or retune those that need no response.
== practice
Write a runbook for adding a non-null column that the application fills. Split it into steps that each release can tolerate, state the lock each step takes, set timeouts and define the abort condition. Rehearse with a load generator running. It passes if no request fails during the change.
== real
Enterprise teams provision databases from code so that every instance has the same settings, backups and monitoring. They keep an inventory with owner, data classification and version, and retire versions before their end of support, stepping through releases deliberately rather than leaving an instance many versions behind.

Incidents are reviewed without blame, and each review produces a change to tooling or process. Capacity is reviewed monthly and restore drills are on the calendar.
== quiz
? Why can a quick ALTER TABLE still cause an outage?
+ While waiting for its lock, later queries queue behind it
- It always rewrites the whole database
- It disables authentication
- It deletes the indexes
= The lock queue blocks otherwise harmless queries.
? What does NOT VALID do to new rows?
+ They are still checked
- They are accepted without checking
- They are rejected entirely
- They are checked only at night
= Only the existing rows are left unverified.
? What is the trade with CREATE INDEX CONCURRENTLY?
+ Writes continue, but the build takes longer and can leave an invalid index
- It is faster but locks reads
- It cannot be used on large tables
- It builds only on a replica
= It scans more and waits for transactions.
? What should be decided before a change starts?
+ The condition under which it will be aborted
- Which logs to delete afterwards
- How to disable monitoring
- That no rollback is needed
= Deciding under pressure goes badly.
? What is an error budget?
+ The amount of failure the service objective allows
- The money set aside for licences
- The number of bugs in the schema
- The size of the error log
= It balances reliability against the pace of change.

@@ 1 Relational model and ACID
== why
A relational database stores facts in tables linked by keys, and groups changes into transactions. ACID names the promises: atomicity, consistency, isolation and durability. They are what stop a failed transfer from debiting one account without crediting the other. Knowing which promise covers which problem tells you where to look when data goes wrong.
== concepts
- **Primary and foreign keys** — A primary key identifies a row, and a foreign key forces a reference to point at a row that exists.
- **Atomicity** — Every statement in a transaction takes effect, or none of them does.
- **Isolation level** — Controls what a transaction can see of others; PostgreSQL defaults to Read Committed and MySQL InnoDB to Repeatable Read.
- **Normalisation** — Storing each fact once, so an update cannot leave two copies disagreeing.
== example
A transfer is attempted in PostgreSQL where `balance` carries `CHECK (balance >= 0)` and account 1 holds 50.

```sql
BEGIN;
UPDATE account SET balance = balance + 80 WHERE id = 2;
-- UPDATE 1
UPDATE account SET balance = balance - 80 WHERE id = 1;
-- ERROR:  new row for relation "account" violates check constraint "account_balance_check"
COMMIT;
-- ROLLBACK
```

The `COMMIT` answered `ROLLBACK`: the credit that had already succeeded was undone along with the failed debit.
== fail
**1. Two requests both sell the last ticket.**

Each read the stock, then wrote a value computed in the application. Do the change in one statement such as `UPDATE ... SET qty = qty - 1 WHERE qty > 0`, or lock the row with `SELECT ... FOR UPDATE`.

**2. `ERROR: deadlock detected`.**

Two transactions locked the same rows in opposite order. Update rows in a consistent order and retry the transaction that was aborted.

**3. `ERROR: could not serialize access due to concurrent update`.**

Under Repeatable Read or Serializable, PostgreSQL rejects a transaction that conflicts with one already committed. Retry the whole transaction from the beginning, including its reads.
== real
Engineers put invariants into constraints so that every service and script obeys them. Design reviews ask where each transaction starts and ends, and what happens if it is retried.
== quiz
? Which property undoes the credit when the debit fails?
+ Atomicity
- Durability
- Indexing
= A transaction is all or nothing.
? What does durability promise?
+ Committed data survives a crash
- Queries are fast
- Tables are normalised
= The log is made safe before commit is acknowledged.
? What is the default isolation level in PostgreSQL?
+ Read Committed
- Serializable
- Read Uncommitted
= Each statement sees data committed before it began.

@@ 2 PostgreSQL administration
== why
Administering PostgreSQL means controlling who connects, how memory and connections are sized, and whether vacuum keeps up. Updates and deletes leave dead row versions behind, and autovacuum reclaims them. The system views show what the server is doing right now, so diagnosis starts from evidence. The same views show which session is blocking another and which table is collecting dead rows.
== concepts
- **pg_hba.conf** — Rules matched top to bottom that decide which user may connect from where, and how they authenticate.
- **pg_stat_activity** — One row per backend with its state, wait event and current query.
- **Autovacuum** — Removes dead tuples, refreshes statistics and prevents transaction ID wraparound.
- **Reload versus restart** — `SELECT pg_reload_conf();` applies many settings; others, such as `shared_buffers`, need a restart.
== example
A blocked update is traced to the session holding the lock.

```sql
SELECT pid, state, pg_blocking_pids(pid) AS blocked_by, left(query, 30) AS query
FROM pg_stat_activity
WHERE datname = 'shop' AND pid <> pg_backend_pid();
--  pid  |        state        | blocked_by |             query
-- ------+---------------------+------------+--------------------------------
--  4101 | idle in transaction | {}         | UPDATE item SET qty=1 WHERE id
--  4188 | active              | {4101}     | UPDATE item SET qty=2 WHERE id
```

Session 4101 finished its statement but never committed, so 4188 waits. `SELECT pg_terminate_backend(4101);` releases it if the owner cannot.
== fail
**1. `FATAL: sorry, too many clients already`.**

Connections exceeded `max_connections`, often from many application instances each with a pool. Cap pool sizes or put a pooler such as PgBouncer in front before raising the limit.

**2. A table and its indexes keep growing while the row count is flat.**

Dead tuples are not being removed, commonly because of an old open transaction. Find it by `xact_start` in `pg_stat_activity`, end it, and tune autovacuum for that table.

**3. `FATAL: no pg_hba.conf entry for host ...`.**

No rule matches that address, user and database. Add a narrow rule with `scram-sha-256` and reload.
== real
A DBA watches connection counts, dead tuples, long transactions and disk space. Settings changes are reviewed and recorded, then confirmed with `SHOW` after the reload.
== quiz
? Which view lists current sessions and their queries?
+ pg_stat_activity
- pg_tables
- pg_indexes
= It is the first stop for blocking and load.
? What does VACUUM reclaim?
+ Space held by dead row versions
- Unused database users
- Old backup files
= Updates and deletes create dead tuples.
? How are pg_hba.conf rules applied?
+ The first matching line wins
- All matching lines are combined
- The last line wins
= Order matters when rules overlap.

@@ 3 MySQL and InnoDB tuning
== why
InnoDB performance depends mostly on whether the working data fits in the buffer pool and whether queries use indexes. Each table is clustered on its primary key, and secondary indexes store that key. Tuning starts by measuring slow queries and cache behaviour, not by copying a configuration file from the internet.
== concepts
- **innodb_buffer_pool_size** — Memory for caching data and index pages; it can be resized while the server runs.
- **Redo log** — Records changes before data pages are flushed, so committed work survives a crash.
- **Slow query log** — Records statements slower than `long_query_time`.
- **Clustered index** — Rows live in primary key order, so a wide or random key makes every secondary index larger and inserts scattered.
== example
Two counters show how often reads miss the buffer pool.

```sql
SHOW GLOBAL STATUS LIKE 'Innodb_buffer_pool_read%';
-- Innodb_buffer_pool_read_requests   48000000
-- Innodb_buffer_pool_reads             960000

EXPLAIN SELECT * FROM orders WHERE customer_id = 7;
-- type: ALL   key: NULL   rows: 2400000
```

Only the relevant rows of the first output are shown. About 2% of page requests went to disk, and `type: ALL` shows a full table scan, so an index on `customer_id` should come before buying more memory.
== fail
**1. The server is killed by the operating system after raising memory settings.**

The buffer pool plus per-connection buffers exceeded physical memory. Lower the pool, keep sort and join buffers small globally and watch swap use.

**2. `ERROR 1205 (HY000): Lock wait timeout exceeded`.**

A transaction held row locks too long, or an `UPDATE` without a usable index locked far more rows than intended. Check `SHOW ENGINE INNODB STATUS`, shorten the transaction and index the predicate.

**3. Writes stall periodically under load.**

A small redo log forces aggressive page flushing. Increase `innodb_redo_log_capacity` and confirm with write latency measurements.
== real
Teams review the slow query log or Performance Schema digests each week and fix the queries with the largest total time. Configuration changes are tried one at a time against a recorded baseline.
== quiz
? What does the InnoDB buffer pool cache?
+ Data and index pages
- Client passwords
- Binary logs only
= Serving pages from memory avoids disk reads.
? What does type ALL mean in MySQL EXPLAIN?
+ A full table scan
- All indexes are used
- The query is cached
= Every row is examined.
? What does a secondary index entry use to locate the row?
+ The primary key value
- The disk sector
- The table name
= A large primary key is repeated in every secondary index.

@@ 4 SQLite embedded workloads
== why
SQLite suits data that lives beside one application: device storage, caches, test fixtures and small sites. As a database engineer your job is to say when that is the right tool. The deciding factors are write concurrency, whether clients are on other machines, and who will back up the file.
== concepts
- **Serverless design** — The engine is a library, so capacity and access are bounded by the host process and filesystem.
- **One writer** — Writes to a database file are serialised, even though WAL lets readers continue.
- **Local storage** — SQLite's documentation advises a client/server database when many computers access the data over a network.
- **ATTACH** — One connection can query several database files, handy for splitting reference data from user data.
== example
A nightly job attaches an archive file and moves old events across.

```sql
ATTACH DATABASE 'archive.db' AS arc;
CREATE TABLE IF NOT EXISTS arc.event(id INTEGER PRIMARY KEY, day TEXT, payload TEXT);

BEGIN;
INSERT INTO arc.event SELECT * FROM main.event WHERE day < '2026-01-01';
DELETE FROM main.event WHERE day < '2026-01-01';
COMMIT;
SELECT changes();
-- 1842
```

`changes()` reports the rows removed by the delete. Note that in WAL mode a transaction spanning attached files is atomic per file, not across both, so verify the archive before deleting in critical systems.
== fail
**1. Request errors with `database is locked` appear as traffic grows.**

Several workers write at once and transactions are long. Shorten them and set a busy timeout; if sustained concurrent writing is the norm, move to a server database.

**2. Each application replica shows different data.**

Every container has its own local file. Use a shared database server when more than one host must see the same rows.

**3. All data disappears on redeploy.**

The file was inside the container's writable layer. Place it on a persistent volume and include it in backups.
== real
Architects choose SQLite for edge devices and single-node tools, and write down the growth point at which they would migrate. The schema is kept portable so that the move stays practical.
== quiz
? Which workload fits SQLite best?
+ One application storing its own data locally
- Hundreds of hosts writing one shared dataset
- A cluster needing automatic failover
= SQLite has no network server or built-in replication.
? How many writes can commit at once to one database file?
+ One
- One per CPU
- Ten
= Writers take turns on the file.
? What does ATTACH DATABASE do?
+ Lets one connection use another database file
- Starts a replica server
- Encrypts the file
= The attached file is addressed by a schema name.

@@ 5 MongoDB document design
== why
MongoDB stores documents that can nest arrays and objects. Good design follows how the application reads and writes: data used together is often embedded in one document, while data that grows without bound or is shared gets its own collection and a reference. A flexible schema still needs deliberate decisions and validation.
== concepts
- **Embedding** — Nesting related data lets one read return it, and a single-document write is atomic.
- **Referencing** — Storing an ID in place of the data avoids duplication and unbounded growth.
- **16 MiB limit** — No BSON document may exceed it.
- **Compound index** — Order fields as equality, then sort, then range.
== example
Explain a query for one customer's latest orders after indexing it.

```javascript
db.orders.createIndex({ customerId: 1, createdAt: -1 })
// customerId_1_createdAt_-1

db.orders.find({ customerId: 7 }).sort({ createdAt: -1 }).limit(10)
  .explain("executionStats").executionStats
// { nReturned: 10, totalKeysExamined: 10, totalDocsExamined: 10, ... }
```

Ten keys and ten documents examined for ten returned means the index did both the filtering and the sorting. A collection scan would examine every order.
== fail
**1. Updates to a popular document get slower and eventually fail on size.**

An array such as comments or events grows forever inside it. Move those items into their own collection with a reference back, or bucket them.

**2. Query latency climbs as the collection grows, and explain shows `COLLSCAN`.**

No index matches the filter. Create one for the query shape and confirm that `IXSCAN` appears.

**3. The same customer name differs between orders.**

It was copied into each order and only some copies were updated. Decide which copies are historical snapshots on purpose; reference or bulk-update the rest.
== real
Teams list the main queries before drawing the document shape. Schema validation rules on the collection stop one service from writing a type that breaks another.
== quiz
? When is embedding usually right?
+ The data is read with its parent and stays bounded
- The list grows without limit
- Many parents share and update it
= One read and one atomic write are the benefits.
? What is the maximum BSON document size?
+ 16 MiB
- 1 GiB
- 64 KiB
= Unbounded arrays eventually hit it.
? What does COLLSCAN in a plan mean?
+ Every document is being examined
- The collection is sharded
- The index is covering
= It points to a missing or unused index.

@@ 6 Redis caching patterns
== why
Redis keeps data in memory and answers very quickly, which makes it a common cache in front of a database. The difficulty is correctness, not speed: deciding when cached data expires, what happens after an update and what the database faces when the cache is empty. The database remains the source of truth.

```mermaid
flowchart LR
  a["app"] -- "1 get" --> r["Redis"]
  a -- "2 on miss, query" --> d["database"]
  a -- "3 set with TTL" --> r
```
== concepts
- **Cache-aside** — The application reads the cache, falls back to the database on a miss and stores the result.
- **TTL** — An expiry bounds how long a stale value can survive.
- **maxmemory-policy** — Decides what is evicted when memory is full; `allkeys-lru` suits a pure cache, `noeviction` rejects writes.
- **Invalidation** — After the database commit, delete the key so the next read reloads it.
== example
A product is cached for five minutes and dropped after a price change.

```bash
$ redis-cli
127.0.0.1:6379> GET product:42
(nil)
127.0.0.1:6379> SET product:42 '{"price":10}' EX 300
OK
127.0.0.1:6379> TTL product:42
(integer) 300
127.0.0.1:6379> DEL product:42
(integer) 1
```

`(nil)` is the miss that sends the application to the database, and `(integer) 1` confirms one stale key was removed.
== fail
**1. The database is overwhelmed the moment a popular key expires.**

Many requests miss together and run the same query. Let one request rebuild it using a short lock with `SET key token NX EX 10`, and add random jitter to TTLs.

**2. `OOM command not allowed when used memory > 'maxmemory'`.**

The policy is `noeviction` or no key is eligible. Choose an eviction policy that fits, set TTLs and find the large keys with `redis-cli --bigkeys`.

**3. Old values keep being served after updates.**

The key was not deleted, or a slow reader re-cached the old row. Delete after commit and keep a TTL as a backstop.
== real
Services publish hit ratio from `keyspace_hits` and `keyspace_misses` in `INFO stats`. Load tests include a cold cache, since a restart should not take the database down.
== quiz
? What is cache-aside?
+ The application loads and stores cache entries itself
- The database pushes every row to Redis
- Redis writes to the database automatically
= The application handles both the hit and the miss.
? Why set a TTL even when you invalidate explicitly?
+ It limits the damage if an invalidation is missed
- It makes reads faster
- It encrypts the value
= Stale data then expires by itself.
? What does (nil) from GET mean?
+ The key does not exist
- The server is down
- The value is the number zero
= It is the cache miss signal.

@@ 7 Backups, PITR, and restore drills
== why
A backup is only useful if it restores. Point-in-time recovery combines a base backup with the archived write-ahead log, so you can return to the moment just before a bad `DELETE`. Two targets drive the design: how much data you may lose (RPO) and how long recovery may take (RTO).
== concepts
- **Logical backup** — `pg_dump` exports objects and data from one database and can restore selected tables.
- **Physical base backup** — `pg_basebackup` copies the whole cluster's files and is the starting point for PITR.
- **WAL archiving** — `archive_mode=on` and `archive_command` copy each finished segment to safe storage.
- **Recovery target** — `recovery_target_time` tells PostgreSQL where to stop replaying.
== example
After a mistaken delete at 14:32, a base backup is restored into an empty data directory with these settings.

```bash
$ pg_verifybackup /restore/pgdata
backup successfully verified

$ cat >> /restore/pgdata/postgresql.conf <<'EOF'
restore_command = 'cp /archive/%f %p'
recovery_target_time = '2026-03-10 14:31:00+00'
recovery_target_action = 'pause'
EOF
$ touch /restore/pgdata/recovery.signal
$ pg_ctl -D /restore/pgdata start
```

The `recovery.signal` file starts targeted recovery. The server pauses at the target so you can inspect the rows before calling `SELECT pg_wal_replay_resume();`.
== fail
**1. Recovery stops early with a missing WAL file.**

Segments were not archived or were pruned too soon. Monitor `pg_stat_archiver` for failures and keep all WAL needed since the oldest retained base backup.

**2. The archive fills the disk of the primary.**

`archive_command` keeps failing, so PostgreSQL retains every segment. Fix the destination; do not delete files from `pg_wal` by hand.

**3. The restore works but takes far longer than promised.**

Nobody had timed it at current size. Run scheduled drills, measure each phase and take base backups more often to shorten replay.
== real
Teams restore to an isolated host on a schedule, run sanity queries and record the elapsed time. Copies are kept in another account or region so one compromised credential cannot remove them all.
== quiz
? What does PITR need besides a base backup?
+ The archived WAL since that backup
- A copy of the indexes only
- A second primary
= Replaying WAL reaches the chosen moment.
? What does RPO measure?
+ How much recent data may be lost
- How long a restore takes
- The size of the backup
= RTO is the measure of recovery time.
? Why is a replica not a backup?
+ A bad delete is replicated to it
- It cannot be read
- It uses too little disk
= Replication copies mistakes as faithfully as good data.

@@ 8 Replication and high availability
== why
Replication keeps a second copy of the database current by shipping changes from the primary. High availability adds the decision of when and how to promote that copy. Asynchronous replication is fast but can lose the last transactions; synchronous replication waits for a standby and trades latency for safety. You also need to decide which reads may safely go to a copy that is slightly behind.

```mermaid
flowchart LR
  app --> p["primary"] -- "WAL stream" --> s["standby: read only"]
```
== concepts
- **Streaming replication** — A PostgreSQL standby receives WAL from the primary and replays it.
- **Replication lag** — The delay between a commit on the primary and its replay on a standby.
- **Replication slot** — Keeps WAL until the standby has received it, at the risk of filling disk if the standby stays away.
- **Fencing** — Making sure the old primary cannot accept writes after a promotion.
== example
The primary reports on its standby.

```sql
SELECT application_name, state, sync_state, replay_lag
FROM pg_stat_replication;
--  application_name |   state   | sync_state |   replay_lag
-- ------------------+-----------+------------+-----------------
--  standby1         | streaming | async      | 00:00:00.004512

-- on the standby
SELECT pg_is_in_recovery();
--  t
```

The standby is streaming about 4.5 ms behind, asynchronously. `t` confirms it is still in recovery and therefore read only.
== fail
**1. A user saves a change and the next page shows the old value.**

The read went to a lagging replica. Send reads that must see the caller's own writes to the primary.

**2. Two servers both accept writes after a failover.**

The old primary came back and was never fenced. Block or stop it before promoting, and rebuild it as a standby with `pg_rewind` or a new base backup.

**3. The primary's disk fills while a standby is offline.**

An inactive replication slot holds WAL. Bring the standby back, or drop the slot and re-create the standby; `max_slot_wal_keep_size` bounds the risk.
== real
Teams use a tested failover manager and rehearse switchover during quiet hours. Alerts cover lag, a missing standby and inactive slots.
== quiz
? What can asynchronous replication lose on primary failure?
+ Recently committed transactions not yet shipped
- The schema
- Nothing under any circumstances
= The commit did not wait for the standby.
? What is split brain?
+ Two nodes both acting as primary
- A table split into partitions
- A replica that is read only
= Fencing prevents it.
? Which view on the primary shows connected standbys?
+ pg_stat_replication
- pg_stat_user_tables
- pg_locks
= It reports state and lag per standby.

@@ 9 Security, auditing, and compliance
== why
A database usually holds the most sensitive data a company has. Security means each account can do only what it needs, traffic and storage are encrypted, and there is a record of who did what. Auditors ask for evidence, so the controls have to be queryable and not just described.
== concepts
- **Least privilege** — Grant specific rights to group roles and make login users members; applications do not connect as superuser.
- **Row-level security** — Policies filter which rows a role can see or change.
- **Encryption in transit** — TLS with `sslmode=verify-full` on the client checks both encryption and server identity.
- **Audit logging** — Extensions such as `pgaudit` write structured records of statements by class.
== example
Each tenant may see only its own invoices (the table has an identity `id`), using a setting the application supplies per transaction.

```sql
ALTER TABLE invoice ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant_only ON invoice
  USING (tenant_id = current_setting('app.tenant')::int);
GRANT SELECT, INSERT ON invoice TO app_rw;

-- connected as a member of app_rw
BEGIN;
SET LOCAL app.tenant = '1';
INSERT INTO invoice(tenant_id, total) VALUES (2, 50);
-- ERROR:  new row violates row-level security policy for table "invoice"
```

The `USING` expression also checks new rows when no `WITH CHECK` is given, so the cross-tenant insert was refused.
== fail
**1. A policy is enabled but the application still sees every row.**

It connects as the table owner or a role with `BYPASSRLS`, which skip policies. Use a separate non-owner role, or apply `FORCE ROW LEVEL SECURITY` for the owner.

**2. `ERROR: permission denied for table` after a release added tables.**

Grants applied only to tables that existed then. Set `ALTER DEFAULT PRIVILEGES` for the role that creates objects.

**3. Passwords show up in the server log.**

Statement logging captured `CREATE ROLE ... PASSWORD`. Use psql's `\password`, restrict log access and rotate the exposed secret.
== real
Teams review role memberships regularly and ship audit logs off the host, where database administrators cannot edit them. Production data is masked before it reaches test environments.
== quiz
? Who bypasses row-level security by default?
+ Superusers and the table owner
- Any user with SELECT
- Read-only roles
= Application roles should be neither.
? What does sslmode=verify-full check?
+ Encryption and that the server matches its certificate name
- Only the password
- That the disk is encrypted
= It protects against impersonated servers.
? Why grant to group roles?
+ Access can be reviewed and changed in one place
- Queries run faster
- It removes the need for passwords
= People join and leave roles, not individual grants.

@@ 10 Enterprise DBA operations
== why
At scale the work shifts from fixing one server to running many predictably. That means standard builds, reviewed schema changes, capacity forecasts, monitoring that pages on symptoms and written runbooks. A change that is safe on a small table can block a busy one for minutes, so how you apply it matters as much as what it does.
== concepts
- **Online schema change** — Techniques such as `CREATE INDEX CONCURRENTLY` avoid blocking writes.
- **lock_timeout** — Makes DDL give up quickly instead of queueing and blocking everyone behind it.
- **Expand and contract** — Add the new structure, move the code and data, then remove the old one in a later release.
- **Error budget signals** — Track latency, errors, saturation and replication lag against agreed targets.
== example
An index is added to a live PostgreSQL table with a bounded lock wait.

```sql
SET lock_timeout = '2s';
CREATE INDEX CONCURRENTLY orders_customer_idx ON orders (customer_id);
-- CREATE INDEX

SELECT indisvalid FROM pg_index
WHERE indexrelid = 'orders_customer_idx'::regclass;
--  t
```

`t` means the index is usable. A concurrent build that fails leaves an invalid index behind, so this check is part of the change.
== fail
**1. A quick `ALTER TABLE` freezes the whole application.**

It waited behind a long query for an exclusive lock, and new queries queued behind it. Set `lock_timeout`, retry and run DDL when long transactions are absent.

**2. `CREATE INDEX CONCURRENTLY cannot run inside a transaction block`.**

The migration tool wrapped it in a transaction. Mark that migration as non-transactional and run the statement alone.

**3. A disk fills with no warning.**

The alert fired at a fixed percentage too late to act. Alert on the growth rate and projected days remaining, and review the forecast monthly.
== real
DBA teams keep database configuration in version control and review migrations like code. After an incident the runbook is updated with the query or check that would have found it sooner.
== quiz
? What is the benefit of CREATE INDEX CONCURRENTLY?
+ Writes continue while the index builds
- It builds in half the disk space
- It runs inside any transaction
= It takes longer but does not block writers.
? Why set lock_timeout before DDL?
+ So a waiting change does not stall other queries
- To speed up the index
- To skip WAL
= Giving up and retrying is safer than queueing.
? In expand and contract, when is the old column removed?
+ After no running code uses it
- Before adding the new one
- In the same statement
= Old and new application versions overlap during deploys.

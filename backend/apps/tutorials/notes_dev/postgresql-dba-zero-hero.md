@@ 1 Installation and psql essentials
== why
PostgreSQL runs a server (the postmaster) that forks one backend process per connection. A "cluster" is one data directory holding several databases. `psql` is the standard client, and most administration can be done from it.

```mermaid
flowchart LR
  c["client: psql or app"] -- "port 5432" --> pm["postmaster"] --> be["one backend per connection"] --> sb["shared buffers"] --> d["data directory + WAL"]
```
== concepts
- **Cluster** — One data directory and one running instance, sharing roles and a port across all its databases.
- **Role** — The single concept for users and groups; a role with the `LOGIN` attribute can connect.
- **Configuration files** — `postgresql.conf` holds server settings and `pg_hba.conf` authentication rules; `ALTER SYSTEM` writes overrides to `postgresql.auto.conf`.
- **Reload and restart** — Most settings apply on reload, but some such as `max_connections` need a restart; `pg_settings.context` tells you which.
- **Meta-commands** — Backslash commands such as `\d` and `\l` are interpreted by psql itself, and `-E` shows the SQL behind them.
== example
```bash
$ pg_isready -h localhost -p 5432
localhost:5432 - accepting connections
$ psql -h localhost -U app -d shop
shop=> \conninfo
You are connected to database "shop" as user "app" on host "localhost" at port "5432".
shop=> \dt
        List of relations
 Schema |  Name  | Type  | Owner
--------+--------+-------+-------
 public | orders | table | app
shop=> SHOW data_directory;
```

`\d orders` describes a table, `\l` lists databases, `\x` switches wide rows to vertical. `SHOW data_directory` needs a superuser or the `pg_read_all_settings` role.
== fail
**1. `connection refused`.**

The server is not running or not listening on that address. Check the service and `listen_addresses`.

**2. `no pg_hba.conf entry for host` or `password authentication failed`.**

`pg_hba.conf` controls who may connect from where and how. Add a rule and reload with `SELECT pg_reload_conf();`.

**3. `FATAL: sorry, too many clients already`.**

`max_connections` is exhausted. Find idle sessions and put a pooler in front.
== real
Administrators keep `pg_hba.conf` and settings in configuration management and give applications their own role, never the superuser.
== quiz
? Which file controls who may connect?
+ pg_hba.conf
- postmaster.pid
- pg_ident.conf only
- PG_VERSION
= Host-based authentication rules live there.
? What does \d orders show?
+ The columns, indexes and constraints of the table
- The disk usage of the server
- All users
- The query plan
= \d describes a relation.

@@ 2 Schemas, types, and constraints
== why
The database is the last place that can stop bad data. A schema namespaces objects, types restrict what a column holds, and constraints (NOT NULL, UNIQUE, CHECK, foreign key) enforce rules for every application that writes.

```mermaid
flowchart LR
  cust["customers (id PK, email UNIQUE)"] -- "1 to many" --> ord["orders (customer_id FK, total_cents CHECK >= 0)"]
```
== concepts
- **search_path** — The list of schemas searched for unqualified names, which decides which table a query actually reaches.
- **Identity column** — The standard SQL way to generate keys from a sequence; `GENERATED ALWAYS` rejects hand-supplied values unless overridden.
- **jsonb** — A binary JSON type that can be indexed, suited to variable attributes but not a replacement for columns you constrain or join on.
- **CHECK constraint** — A condition every new or updated row must not make false; a NULL result passes, so add `NOT NULL` where needed.
- **Foreign key index** — PostgreSQL does not create one on the referencing column, so add it to keep joins and parent deletes fast.
== example
```bash
$ psql shop
shop=# CREATE TABLE customers (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, email text NOT NULL UNIQUE);
CREATE TABLE
shop=# CREATE TABLE orders (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
shop(#   customer_id bigint NOT NULL REFERENCES customers(id),
shop(#   total_cents bigint NOT NULL CHECK (total_cents >= 0),
shop(#   created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE
shop=# INSERT INTO orders (customer_id, total_cents) VALUES (999, 100);
ERROR:  insert or update on table "orders" violates foreign key constraint "orders_customer_id_fkey"
DETAIL:  Key (customer_id)=(999) is not present in table "customers".
```

Use `timestamptz` for moments in time and integers or `numeric` for money, never floating point.
== fail
**1. Deleting a customer fails or removes too much.**

The foreign key's `ON DELETE` rule decides. Choose `RESTRICT`, `CASCADE` or `SET NULL` deliberately.

**2. Adding a constraint locks a large table for a long time.**

Add it `NOT VALID`, then run `ALTER TABLE ... VALIDATE CONSTRAINT`, which allows reads and writes.

**3. `permission denied for schema public`.**

Since PostgreSQL 15 ordinary users cannot create in `public` by default. Grant it or use an application schema.
== real
Schema changes are migration files in version control, reviewed and run by the pipeline.
== quiz
? Which type suits a point in time?
+ timestamptz
- text
- float8
- char(10)
= It stores an absolute instant.
? Why add a constraint NOT VALID first?
+ To avoid a long blocking check, then validate separately
- To disable it forever
- To make it apply only to old rows
- It removes duplicates
= New rows are checked immediately; old ones are checked later.

@@ 3 Indexes and EXPLAIN plans
== why
Without an index, finding rows means reading the whole table. An index is a sorted structure (B-tree by default) that leads to them quickly, at the price of disk and slower writes. `EXPLAIN` shows the planner's choice, so you can stop guessing.

```mermaid
flowchart LR
  q["query"] --> p["planner: estimate costs from statistics"] --> s{"cheaper?"}
  s --> seq["Seq Scan"]
  s --> idx["Index Scan / Bitmap Scan"]
```
== concepts
- **B-tree** — The default index type, supporting equality, ranges and ordered retrieval on its leading columns.
- **GIN and BRIN** — GIN suits values with many elements such as jsonb or full text; BRIN is tiny and suits very large tables stored in column order.
- **Partial index** — An index with a `WHERE` clause covering only the rows queries care about, such as unprocessed orders.
- **Cost and rows** — Plan costs are in arbitrary planner units, so compare estimated with actual row counts to find mistakes.
- **Index-only scan** — When the index holds all needed columns and the visibility map marks pages all-visible, the table need not be read.
== example
```bash
$ psql shop
shop=# EXPLAIN ANALYZE SELECT * FROM orders WHERE customer_id = 42;
 Seq Scan on orders  (cost=0.00..1887.00 rows=21 width=32) (actual time=0.031..9.112 rows=20 loops=1)
   Filter: (customer_id = 42)
   Rows Removed by Filter: 99980
shop=# CREATE INDEX CONCURRENTLY orders_customer_idx ON orders (customer_id);
CREATE INDEX
shop=# EXPLAIN ANALYZE SELECT * FROM orders WHERE customer_id = 42;
 Bitmap Heap Scan on orders  (actual time=0.028..0.064 rows=20 loops=1)
   ->  Bitmap Index Scan on orders_customer_idx
```

Plans and timings are abridged and depend on your data. `EXPLAIN ANALYZE` really runs the statement, so wrap a write in a transaction and roll it back.
== fail
**1. The index exists but is not used.**

The query returns a large share of the table, or wraps the column in a function. Index the expression, or accept the sequential scan.

**2. Estimated rows are far from actual.**

Statistics are stale. Run `ANALYZE orders;`.

**3. `CREATE INDEX CONCURRENTLY` fails and leaves an INVALID index.**

Drop it and create it again; it also cannot run inside a transaction block.
== real
Teams review the slowest queries from `pg_stat_statements` each week and drop indexes that are never scanned.
== quiz
? What does EXPLAIN ANALYZE do that EXPLAIN does not?
+ Executes the query and reports actual rows and time
- Creates an index
- Rewrites the query
- Updates statistics
= Plain EXPLAIN only estimates.
? Why create an index CONCURRENTLY?
+ So writes are not blocked while it builds
- It builds a smaller index
- It needs no disk
- It is required for primary keys
= The normal build blocks writes to the table.

@@ 4 Transactions, MVCC, and locks
== why
A transaction makes several statements succeed or fail together. PostgreSQL keeps old row versions (MVCC), so readers do not block writers. Writers to the same row do block each other, and long transactions keep old versions alive.

```mermaid
sequenceDiagram
  participant A as session A
  participant R as row id=1
  participant B as session B
  A->>R: UPDATE (row lock held)
  B->>R: SELECT sees the old version
  B->>R: UPDATE waits
  A->>R: COMMIT
  B->>R: UPDATE proceeds
```
== concepts
- **ACID** — Atomicity, consistency, isolation and durability: the guarantees that make a commit all-or-nothing and permanent.
- **Isolation levels** — Read Committed takes a new snapshot per statement; Repeatable Read and Serializable keep one for the transaction and may raise errors you must retry.
- **SELECT FOR UPDATE** — Locks the selected rows until commit, so a read-then-write sequence cannot be overtaken.
- **SKIP LOCKED** — Lets several workers take different rows from a queue table without waiting on each other.
- **Savepoint** — A marker inside a transaction that can be rolled back to without abandoning the earlier statements.
== example
```bash
$ psql shop
shop=# SELECT pid, pg_blocking_pids(pid) AS blocked_by, state, left(query, 40) FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0;
  pid  | blocked_by |  state  |                   left
-------+------------+---------+------------------------------------------
  2211 | {2199}     | active  | UPDATE orders SET total_cents = 1 WHERE
shop=# SELECT state, now() - xact_start AS age, query FROM pg_stat_activity WHERE pid = 2199;
        state        |   age    |               query
---------------------+----------+-----------------------------------
 idle in transaction | 00:14:02 | UPDATE orders SET ... WHERE id = 1
shop=# SELECT pg_terminate_backend(2199);
```

Terminating rolls that transaction back; agree with the owner first. The default isolation level is Read Committed.
== fail
**1. `ERROR: deadlock detected`.**

Two transactions locked the same rows in opposite order. Lock in one consistent order and retry the failed transaction.

**2. Sessions sit `idle in transaction`.**

The application opened a transaction and did not finish. Fix the code and set `idle_in_transaction_session_timeout`.

**3. An `ALTER TABLE` hangs and then everything queues behind it.**

It needs a strong lock and waits for running queries, while new queries wait for it. Set `lock_timeout` for migrations and retry.
== real
"The site is frozen" is often one forgotten transaction. The blocking query above is worth keeping in the runbook.
== quiz
? Under MVCC, does a SELECT block on a row being updated?
+ No, it reads the last committed version
- Yes, until commit
- Only on indexes
- Only for superusers
= Readers and writers do not block each other.
? How do you prevent most deadlocks?
+ Lock rows in a consistent order
- Use more connections
- Disable MVCC
- Increase work_mem
= A cycle needs two different orders.

@@ 5 Replication and streaming standby
== why
A standby receives the primary's write-ahead log (WAL) and replays it, giving a near-current copy for failover and read traffic. By default it is asynchronous: a failover can lose the last transactions.

```mermaid
flowchart LR
  app["writes"] --> p["primary"] -- "WAL stream" --> s["standby (read only)"]
  reads["reporting reads"] --> s
```
== concepts
- **WAL** — Every change is logged before the data files are updated, which serves both crash recovery and replication.
- **Replication slot** — A record on the primary of how far a consumer has read, preventing needed WAL from being removed.
- **Synchronous replication** — With `synchronous_standby_names` set, commits wait for a standby; `synchronous_commit` sets how far the record must have got.
- **Logical replication** — Publishes row changes of selected tables, which works across major versions, unlike physical streaming.
- **Promotion** — `pg_ctl promote` or `pg_promote()` ends recovery and makes the standby a writable primary on a new timeline.
== example
On the standby host, with an empty data directory and a replication role on the primary:

```bash
$ pg_basebackup -h primary -U replicator -D /var/lib/postgresql/17/main -R -X stream -P
$ psql -c "SELECT pg_is_in_recovery();"
 t
```

`-R` writes `standby.signal` and the connection settings. On the primary:

```bash
$ psql -c "SELECT application_name, state, sync_state, replay_lag FROM pg_stat_replication;"
 walreceiver | streaming | async |
```

An empty `replay_lag` means there is nothing waiting to be replayed at that moment.
== fail
**1. `requested WAL segment has already been removed`.**

The standby fell too far behind. Use a replication slot or a WAL archive; rebuild the standby if the WAL is gone.

**2. The primary's disk fills with WAL.**

An unused replication slot holds it. Check `pg_replication_slots` and drop slots nobody reads.

**3. A long query on the standby is cancelled with `conflict with recovery`.**

Replay needed rows the query was reading. Adjust `max_standby_streaming_delay` or `hot_standby_feedback`, knowing each has a cost.
== real
Teams alert on replication lag and rehearse promotion, because a standby nobody has promoted is an untested plan.
== quiz
? What does the standby replay?
+ The write-ahead log
- SQL text from the application
- Nightly dumps
- Index files only
= Streaming replication ships WAL.
? Risk of an abandoned replication slot?
+ WAL is retained until the disk fills
- Data is deleted
- Indexes corrupt
- Connections are refused at once
= The slot promises to keep WAL for its consumer.

@@ 6 Backups with pg_dump and PITR
== why
Replication copies mistakes too: a dropped table drops on the standby. A dump is a logical copy of one database. Point-in-time recovery combines a physical base backup with archived WAL, so you can restore to the moment before the mistake.

```mermaid
flowchart LR
  base["base backup"] --> r["restore"]
  wal["archived WAL"] --> r --> t["stop at recovery_target_time"]
  dump["pg_dump file"] --> one["restore one database or table"]
```
== concepts
- **Dump formats** — Plain SQL is loaded with `psql`, while custom (`-Fc`) and directory formats work with `pg_restore` and allow selective restore.
- **Base backup** — A physical copy of the whole cluster taken while it runs; recovery always starts from one.
- **WAL archiving** — `archive_command` copies each completed segment elsewhere, and it must report success only when the copy is safe.
- **Recovery target** — A time, transaction or named restore point at which replay stops, followed by the configured action such as pause or promote.
- **Timeline** — Each recovery that ends in promotion starts a new WAL history, so earlier archives are not overwritten.
== example
```bash
$ pg_dump -Fc -f shop.dump shop
$ pg_restore --list shop.dump | grep 'TABLE DATA'
$ createdb shop_check
$ pg_restore -d shop_check shop.dump
$ psql shop_check -c "SELECT count(*) FROM orders;"
```

For PITR: set `wal_level=replica`, `archive_mode=on` and an `archive_command` (changing archive_mode needs a restart); take `pg_basebackup`; to recover, restore the base backup, set `restore_command` and `recovery_target_time`, create `recovery.signal` and start the server.
== fail
**1. The backup job succeeded for months and the restore fails.**

Nobody tested it. Restore automatically to a scratch server and check row counts.

**2. PITR stops early.**

A WAL file is missing from the archive. Monitor `pg_stat_archiver` for failures.

**3. `role "app" does not exist` during restore.**

`pg_dump` does not include roles. Save them with `pg_dumpall --globals-only`.
== real
State the recovery point and recovery time objectives first; they decide whether nightly dumps are enough.
== quiz
? A table was dropped at 14:05. What restores to 14:04?
+ Base backup plus archived WAL (PITR)
- The streaming standby
- VACUUM FULL
- REINDEX
= The standby replays the drop as well.
? What does pg_dump leave out?
+ Roles and tablespaces
- Table data
- Indexes definitions
- Views
= Global objects need pg_dumpall.

@@ 7 Connection pooling and PgBouncer
== why
Each PostgreSQL connection is a process with its own memory. Thousands of mostly idle application connections waste it. PgBouncer keeps a small set of server connections and lends them out.

```mermaid
flowchart LR
  apps["500 app connections"] --> pb["PgBouncer :6432"] --> pg["20 PostgreSQL connections"]
```

In transaction mode a server connection is assigned only for one transaction, which saves the most and breaks features that rely on session state.
== concepts
- **Pool mode** — Session mode holds a server connection until the client leaves, transaction mode until commit, statement mode for one statement.
- **default_pool_size** — The server connections allowed per user and database pair, so several pairs multiply the total.
- **max_client_conn** — The number of client connections PgBouncer accepts, far larger than the server pool behind it.
- **auth_file and auth_query** — PgBouncer authenticates clients itself, from a file of users or by asking the database.
- **PAUSE and RESUME** — Admin commands that hold client queries while server connections are released, useful during a database restart.
== example
```bash
$ cat /etc/pgbouncer/pgbouncer.ini
[databases]
shop = host=127.0.0.1 port=5432 dbname=shop
[pgbouncer]
listen_port = 6432
pool_mode = transaction
default_pool_size = 20
max_client_conn = 1000
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/userlist.txt
$ psql -h localhost -p 6432 -U admin pgbouncer -c "SHOW POOLS;"
```

`SHOW POOLS` lists `cl_active`, `cl_waiting`, `sv_active` and `sv_idle`; a persistently non-zero `cl_waiting` means clients are queueing. The admin user must be listed in `admin_users` or `stats_users`.
== fail
**1. Errors about a prepared statement not existing.**

The statement was prepared on another server connection. Use a PgBouncer version with prepared statement support configured (`max_prepared_statements`), or disable them in the client.

**2. A `SET` setting seems to leak or vanish.**

Session state does not follow the client in transaction mode. Use `SET LOCAL` inside the transaction.

**3. Clients wait although the database is idle.**

Transactions are held open while the application does other work. Shorten them or enlarge the pool.
== real
Size the server pool from the database's CPU capacity, not from the number of application instances.
== quiz
? In transaction pooling, when is the server connection returned?
+ At the end of each transaction
- When the client disconnects
- After an hour
- Never
= That is what makes the pool small.
? Which column shows clients queueing?
+ cl_waiting
- sv_idle
- cl_active
- maxwait is always zero
= Waiting clients have no server connection yet.

@@ 8 Vacuum, bloat, and autovacuum tuning
== why
Updates and deletes leave dead row versions behind. VACUUM marks that space reusable and updates the visibility map; autovacuum does it automatically. If it cannot keep up, tables bloat, and transaction ID wraparound protection eventually forces action.

```mermaid
flowchart LR
  u["UPDATE / DELETE"] --> dead["dead tuples"] --> av["autovacuum"] --> free["space reused"]
  long["old open transaction"] -. blocks cleanup .-> av
```
== concepts
- **Dead tuple** — A row version no transaction can need any more, still occupying space until vacuum processes it.
- **Visibility map** — Marks pages whose rows are visible to everyone, letting vacuum skip them and index-only scans avoid the table.
- **Autovacuum trigger** — A table qualifies when dead rows exceed a base threshold plus the scale factor times its size.
- **Freezing** — Vacuum marks old rows as permanently visible so the 32-bit transaction ID counter can safely wrap around.
- **Cost delay** — Vacuum pauses after a budget of work to limit I/O impact; raising the limit lets it keep pace on busy systems.
== example
```bash
$ psql shop
shop=# SELECT relname, n_live_tup, n_dead_tup, last_autovacuum FROM pg_stat_user_tables ORDER BY n_dead_tup DESC LIMIT 2;
 relname  | n_live_tup | n_dead_tup |        last_autovacuum
----------+------------+------------+-------------------------------
 sessions |      12000 |     480000 | 
shop=# VACUUM (VERBOSE, ANALYZE) sessions;
shop=# ALTER TABLE sessions SET (autovacuum_vacuum_scale_factor = 0.02);
ALTER TABLE
```

The default scale factor is 0.2: a table is vacuumed after about 20% of it changes, which is late for large busy tables.
== fail
**1. Dead tuples do not go down after VACUUM.**

An old transaction, replication slot or `hot_standby_feedback` still needs them. Find the oldest `xact_start` and check slots.

**2. The file stays large after vacuum.**

Plain VACUUM reuses space but rarely returns it to the OS. `VACUUM FULL` rewrites the table under an exclusive lock; tools such as pg_repack avoid the long lock.

**3. Warnings about wraparound.**

Vacuum has been blocked for a long time. Clear the blocker and vacuum the oldest tables; do not turn autovacuum off.
== real
Alert on dead-tuple ratio and on the age of `datfrozenxid`, long before the database forces the issue.
== quiz
? What does plain VACUUM do with dead tuples?
+ Makes their space reusable
- Returns all space to the OS
- Deletes the table
- Rebuilds every index
= VACUUM FULL is the one that rewrites.
? Which can stop vacuum from cleaning?
+ A long-running transaction
- A new index
- A read replica with no slot or feedback
- ANALYZE
= It may still need the old versions.

@@ 9 Monitoring with pg_stat views
== why
PostgreSQL counts what it does. The `pg_stat_*` views show current sessions, table and index use, replication and archiving; the `pg_stat_statements` extension shows which queries cost the most in total.

```mermaid
flowchart LR
  pg["server statistics"] --> a["pg_stat_activity: now"]
  pg --> t["pg_stat_user_tables/indexes: access"]
  pg --> s["pg_stat_statements: cost per query"]
  a & t & s --> m["exporter and dashboards"]
```
== concepts
- **pg_stat_activity** — One row per server process with its state, current query, transaction start and what it is waiting on.
- **Wait events** — `wait_event_type` and `wait_event` show whether a session is blocked on a lock, I/O, the client or something internal.
- **Cumulative counters** — Scans, tuples and blocks accumulate in the statistics views, so rates come from differences between samples.
- **Query normalisation** — `pg_stat_statements` replaces constants with placeholders and totals calls of the same shape.
- **Slow query log** — `log_min_duration_statement` records statements over a threshold together with their actual text.
== example
`pg_stat_statements` must be in `shared_preload_libraries` (restart), then `CREATE EXTENSION pg_stat_statements;`.

```bash
$ psql shop
shop=# SELECT calls, round(total_exec_time) AS total_ms, round(mean_exec_time::numeric,1) AS mean_ms, left(query,45) FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 2;
 calls  | total_ms | mean_ms |                  left
--------+----------+---------+-----------------------------------------------
 918000 |   734400 |     0.8 | SELECT * FROM sessions WHERE token = $1
     12 |   240000 | 20000.0 | SELECT customer_id, sum(total_cents) FROM ord
shop=# SELECT round(100.0*sum(blks_hit)/nullif(sum(blks_hit)+sum(blks_read),0),1) AS hit_pct FROM pg_stat_database;
```

The first query costs more in total even though each call is fast. Figures are illustrative.
== fail
**1. `relation "pg_stat_statements" does not exist`.**

The extension was not created in this database.

**2. Another user's query shows `<insufficient privilege>`.**

Grant the monitoring role `pg_monitor`.

**3. Numbers look huge and never fall.**

They are totals since the last reset. Compare two samples over time.
== real
A dashboard with connections, lag, dead tuples, cache hit ratio and top queries answers most on-call questions.
== quiz
? Which column finds the queries that cost the server most overall?
+ total_exec_time
- mean_exec_time only
- calls only
- queryid
= A fast query run very often can dominate.
? Which role is meant for monitoring access?
+ pg_monitor
- postgres
- pg_write_all_data
- public
= It grants read access to statistics without superuser.

@@ 10 High-availability Patroni patterns
== why
Replication alone does not decide when to fail over. Patroni runs beside each PostgreSQL node, keeps a leader lock in a distributed store (etcd, Consul or ZooKeeper), promotes a replica when the leader is lost and stops the old one from acting as primary.

```mermaid
flowchart TB
  dcs[("etcd: leader lock")]
  p1["node1: Patroni + primary"] <--> dcs
  p2["node2: Patroni + replica"] <--> dcs
  p3["node3: Patroni + replica"] <--> dcs
  lb["HAProxy: health check asks who is leader"] --> p1
```
== concepts
- **Distributed configuration store** — A consensus service holding the cluster state and the leader key, which expires unless renewed.
- **TTL and heartbeat** — The leader refreshes its lock every loop; if it cannot before the time limit, the others hold a new election.
- **REST API** — Each Patroni exposes endpoints such as `/primary` and `/replica`, which load balancers use as health checks.
- **Watchdog** — A device that resets the node if Patroni stops responding, guarding against two writable primaries.
- **pg_rewind** — Resynchronises a former primary by copying only the blocks changed since the histories diverged.
== example
```bash
$ patronictl -c /etc/patroni.yml list
+ Cluster: shop --------+---------+-----------+----+-----------+
| Member | Host        | Role    | State     | TL | Lag in MB |
| node1  | 10.0.0.11   | Leader  | running   |  3 |           |
| node2  | 10.0.0.12   | Replica | streaming |  3 |         0 |
| node3  | 10.0.0.13   | Replica | streaming |  3 |         0 |
$ patronictl -c /etc/patroni.yml switchover shop
```

A switchover is planned and prompts for the candidate; a failover is what happens when the leader disappears. Output is abridged.
== fail
**1. No leader, all nodes read only.**

The distributed store has lost quorum. Restore it first; Patroni refuses to guess.

**2. An old primary will not rejoin.**

Its timeline diverged. Enable `use_pg_rewind` or reinitialise with `patronictl reinit`.

**3. Data is missing after failover.**

Replication was asynchronous. Consider synchronous mode, accepting slower writes and less availability.
== real
Teams run three or five store members across failure domains and practise switchover during working hours.
== quiz
? Why does Patroni need a distributed store?
+ To agree on a single leader
- To store table data
- To cache queries
- To compress WAL
= The lock prevents two primaries.
? A planned change of primary is called?
+ Switchover
- Failover
- Vacuum
- Rewind
= Failover is the unplanned case.

@@ 1 Installation and mysql client
== why
MySQL is a server process (`mysqld`) that applications reach over TCP (port 3306) or a local socket. The `mysql` client is the quickest way to see what the server thinks.

```mermaid
flowchart LR
  c["client"] -- "socket or 3306" --> m["mysqld: thread per connection"] --> e["InnoDB"] --> d["datadir + redo log + binlog"]
```
== concepts
- **Socket or TCP** — On Linux the client uses the Unix socket when the host is `localhost`, while `-h 127.0.0.1` forces a TCP connection.
- **Option files** — Settings for server and client are read from files such as `my.cnf`, in groups like `[mysqld]` and `[client]`.
- **System and status variables** — `SHOW VARIABLES` reports how the server is configured; `SHOW STATUS` reports counters about what it has been doing.
- **Error log** — The server writes startup, shutdown and crash messages there, so it is the first place to look when `mysqld` will not start.
== example
```bash
$ systemctl is-active mysql
active
$ mysql -u root -p
mysql> SELECT VERSION(), CURRENT_USER();
mysql> SHOW DATABASES;
mysql> SHOW VARIABLES LIKE 'datadir';
mysql> \s
```

`\s` prints connection details and character sets. The service is named `mysqld` on Red Hat systems.
== fail
**1. `ERROR 2002 (HY000): Can't connect to local MySQL server through socket`.**

The server is down or the socket path differs. Check the service and error log.

**2. `ERROR 1045 (28000): Access denied for user`.**

Wrong password, or the account is defined for another host.

**3. Remote connections fail while local ones work.**

`bind-address` is 127.0.0.1, or a firewall blocks 3306.
== real
Set the root account to local only and give each application its own user.
== quiz
? Default MySQL port?
+ 3306
- 5432
- 1433
- 6379
= 5432 is PostgreSQL.
? What makes 'app'@'localhost' differ from 'app'@'%'?
+ They are separate accounts by host
- Nothing
- Only the password length
- The storage engine
= The account is user plus host.

@@ 2 Schemas, engines, and charset
== why
InnoDB, the default engine, gives transactions, row locks and crash recovery. The character set decides what text can be stored: `utf8mb4` holds all Unicode; the old `utf8mb3` does not.

```mermaid
flowchart LR
  db["database (utf8mb4)"] --> t1["table ENGINE=InnoDB"] --> pk["clustered primary key"]
```
== concepts
- **Schema** — In MySQL `DATABASE` and `SCHEMA` are synonyms: one namespace for tables, views and routines.
- **Storage engine** — The layer that stores and retrieves a table's rows; it is chosen per table and determines transaction and locking behaviour.
- **Collation** — The rules for comparing and sorting text in a character set; `utf8mb4_0900_ai_ci`, the 8.0 default, ignores case and accents.
- **Clustered index** — The primary key B-tree holds the full row, and every secondary index entry carries the primary key to find it.
- **Strict SQL mode** — With it enabled, out-of-range or too-long values raise errors instead of being silently adjusted.
== example
```bash
$ mysql -p shop
mysql> CREATE TABLE customers (id BIGINT AUTO_INCREMENT PRIMARY KEY, email VARCHAR(255) NOT NULL UNIQUE, name VARCHAR(100)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
mysql> SHOW CREATE TABLE customers\G
mysql> SELECT table_name, engine, table_collation FROM information_schema.tables WHERE table_schema='shop';
```

InnoDB stores rows in primary key order, so a short, increasing key is a good default.
== fail
**1. `Incorrect string value: '\xF0\x9F...'`.**

The column or connection is not utf8mb4.

**2. `ERROR 1071: Specified key was too long`.**

The indexed column is too wide for the row format. Use a shorter length or a prefix index.

**3. Foreign keys ignored.**

The tables are MyISAM.
== real
Set server defaults to utf8mb4 and InnoDB so nobody has to remember.
== quiz
? Which charset stores emoji?
+ utf8mb4
- latin1
- utf8mb3
- ascii
= It uses up to four bytes.
? InnoDB table rows are organised by?
+ The primary key
- Insert time only
- The table name
- A random hash
= It is a clustered index.

@@ 3 Indexes and query optimization
== why
An index lets MySQL find rows without scanning. A composite index serves conditions that use its leftmost columns. `EXPLAIN` shows which index is chosen.

```mermaid
flowchart LR
  q["WHERE customer_id=? AND created_at>?"] --> idx["index (customer_id, created_at)"] --> rows["few rows"]
```
== concepts
- **Composite index order** — Put columns tested for equality before the column used for a range, because lookups stop narrowing after the first range condition.
- **Covering index** — When the index holds every column a query needs, InnoDB answers from the index alone and `EXPLAIN` shows `Using index`.
- **Selectivity** — An index helps most when a value matches a small share of rows; a flag with two values rarely narrows enough.
- **Optimizer statistics** — Row and cardinality estimates drive plan choice, and `ANALYZE TABLE` refreshes them after large data changes.
- **EXPLAIN ANALYZE** — It reports actual row counts and timing next to the estimates, which shows where the planner guessed wrong.
== example
```bash
$ mysql -p shop
mysql> EXPLAIN SELECT * FROM orders WHERE customer_id = 42\G
         type: ALL
          key: NULL
         rows: 99870
mysql> CREATE INDEX idx_cust_created ON orders (customer_id, created_at);
mysql> EXPLAIN SELECT * FROM orders WHERE customer_id = 42\G
         type: ref
          key: idx_cust_created
         rows: 20
```

`type: ALL` is a full scan. Output abridged; `EXPLAIN ANALYZE` (8.0.18+) also runs the query.
== fail
**1. The index is not used.**

A function on the column, a type mismatch (string column compared with a number) or a leading `%` in `LIKE`.

**2. Writes became slow.**

Too many indexes. `sys.schema_unused_indexes` lists candidates.

**3. Slow queries are unknown.**

Enable the slow query log with `long_query_time`.
== real
Fix the queries with the highest total time first, not the single slowest.
== quiz
? Index (a,b) helps which condition?
+ WHERE a = 1
- WHERE b = 1 only
- WHERE c = 1
- None
= Leftmost prefix.
? EXPLAIN type ALL means?
+ Full table scan
- All indexes used
- Perfect plan
- Only primary key
= Every row is read.

@@ 4 Replication: async and semi-sync
== why
The source writes changes to the binary log; replicas copy and apply them. Asynchronous replication does not wait for replicas. Semi-synchronous waits until at least one has received the change.

```mermaid
flowchart LR
  src["source: binlog"] --> io["replica receiver thread"] --> relay["relay log"] --> sql["applier thread"] --> data["replica data"]
```
== concepts
- **Binary log format** — Row-based logging, the default, records the changed rows rather than the SQL text, so replicas apply the same result.
- **GTID** — A global transaction identifier lets a replica work out which transactions it lacks without tracking file names and positions.
- **Relay log** — The replica's local copy of received events, which separates fetching them from applying them.
- **Semi-sync timeout** — If no replica acknowledges within the configured time, the source falls back to asynchronous replication and continues.
- **Read-only replica** — `super_read_only` blocks writes even from administrative accounts, while replication itself still applies changes.
== example
On a replica with GTID enabled (MySQL 8.0.23+ syntax):

```bash
mysql> CHANGE REPLICATION SOURCE TO SOURCE_HOST='db1', SOURCE_USER='repl', SOURCE_PASSWORD='...', SOURCE_AUTO_POSITION=1, SOURCE_SSL=1;
mysql> START REPLICA;
mysql> SHOW REPLICA STATUS\G
           Replica_IO_Running: Yes
          Replica_SQL_Running: Yes
        Seconds_Behind_Source: 0
mysql> SET GLOBAL super_read_only = ON;
```
== fail
**1. `Replica_IO_Running: Connecting`.**

Network, credentials or TLS. Read `Last_IO_Error`.

**2. SQL thread stops with a duplicate key error.**

Someone wrote to the replica. Keep it `super_read_only` and rebuild if data diverged.

**3. Lag grows.**

Large transactions or single-threaded apply. Break up batches and check parallel apply.
== real
Monitor both threads as well as lag; lag can read zero while nothing is arriving.
== quiz
? What do replicas read from the source?
+ The binary log
- The buffer pool
- Table files directly
- The slow log
= Changes are shipped as events.
? Which threads must both run?
+ Receiver (IO) and applier (SQL)
- Vacuum and checkpoint
- DNS and NTP
- Query cache threads
= One fetches, one applies.

@@ 5 Backups with mysqldump and binlog
== why
A dump gives a logical copy at one moment; the binary logs record every change after it. Together they restore to just before a mistake.

```mermaid
flowchart LR
  dump["dump + its binlog position"] --> restore --> replay["replay binlog up to before the DROP"] --> data
```
== concepts
- **Logical backup** — `mysqldump` writes SQL that recreates objects and rows; it is portable between versions but slow to reload at scale.
- **Physical backup** — A copy of the data files made by a tool that understands InnoDB, which restores faster but is tied to compatible versions.
- **Binary log coordinates** — The file name and position recorded with a dump tell you where replay must start, passed as `--start-position`.
- **Binary log retention** — `binlog_expire_logs_seconds` (default 30 days) controls when old logs are purged, which bounds how far you can roll forward.
- **RPO and RTO** — How much data you may lose and how long recovery may take; copying logs off the server often shrinks the first.
== example
```bash
$ mysqldump --single-transaction --source-data=2 --routines --triggers shop > shop.sql
$ grep -m1 'CHANGE REPLICATION SOURCE' shop.sql
$ mysql -e 'SHOW BINARY LOGS'
$ mysql -h scratch -e 'CREATE DATABASE shop'
$ mysql -h scratch shop < shop.sql
$ mysqlbinlog --start-position=157 --stop-datetime='2026-03-02 14:04:59' binlog.000007 | mysql -h scratch
```

`--single-transaction` gives a consistent InnoDB snapshot without locking writes (avoid schema changes during it). `--source-data` is 8.0.26+; older releases use `--master-data`. Start replay at the position recorded in the dump (157 is an example), or changes already in the dump are applied again. Replay into a scratch server first: events for all databases in that log are applied.
== fail
**1. Restore gives inconsistent data.**

Dump without `--single-transaction`.

**2. Binlogs already purged.**

Retention shorter than the gap between backups.

**3. The restore was never tried.**

Test it on a schedule and time it.
== real
For large databases, physical backup tools restore much faster than replaying SQL.
== quiz
? Why --single-transaction?
+ A consistent InnoDB snapshot without blocking writes
- To compress
- To include users
- To encrypt
= It reads from one transaction.
? What gets you to 14:04 after a 14:05 drop?
+ Restore the dump then replay binlogs up to before it
- The replica
- OPTIMIZE TABLE
- Restarting mysqld
= The replica dropped it too.

@@ 6 Users, grants, and least privilege
== why
Each account should be able to do only its job, from only the hosts it connects from. That limits what a stolen password or an injection can reach.

```mermaid
flowchart LR
  role["role app_rw: SELECT, INSERT, UPDATE, DELETE on shop.*"] --> u["user shop_app@10.0.%"]
```
== concepts
- **Account identity** — `'user'@'host'` is matched on both parts, and each such account has its own password and privileges.
- **Privilege levels** — Grants can apply globally (`*.*`), to a schema, to a table or to individual columns.
- **Roles** — A named set of privileges that is granted to accounts, so a permission change is made once.
- **REVOKE** — It removes specific privileges from an account or role without dropping it.
- **Authentication plugin** — The method that verifies the password; `caching_sha2_password` is the default from MySQL 8.0.
== example
```bash
mysql> CREATE ROLE app_rw;
mysql> GRANT SELECT, INSERT, UPDATE, DELETE ON shop.* TO app_rw;
mysql> CREATE USER 'shop_app'@'10.0.%' IDENTIFIED BY 'change-me';
mysql> GRANT app_rw TO 'shop_app'@'10.0.%';
mysql> SET DEFAULT ROLE app_rw TO 'shop_app'@'10.0.%';
mysql> SHOW GRANTS FOR 'shop_app'@'10.0.%' USING app_rw;
```

Without a default (or activated) role the user has none of its privileges after connecting.
== fail
**1. Granted a role, still `command denied`.**

The role is not active. Set a default role.

**2. An application with `ALL ON *.*`.**

Reduce it; review with `SHOW GRANTS`.

**3. Passwords in shell history.**

Use `mysql_config_editor` or prompt with `-p`.
== real
Separate accounts for application, migrations, backup and monitoring.
== quiz
? Why does a role need SET DEFAULT ROLE?
+ Otherwise it is not active at login
- To create the role
- To encrypt it
- To delete it
= Granting does not activate.
? Which grant suits an ordinary application?
+ DML on its own schema
- ALL PRIVILEGES ON *.*
- SUPER
- FILE
= Least privilege.

@@ 7 InnoDB tuning and buffer pool
== why
The buffer pool caches data and index pages in memory. If the working set fits, reads avoid disk. It is usually the most important setting on a dedicated server.

```mermaid
flowchart LR
  q["read"] --> bp{"page in buffer pool?"}
  bp -- yes --> fast["memory"]
  bp -- no --> disk["disk read"] --> bp
```
== concepts
- **Buffer pool hit** — A logical read request served from memory; only misses become physical reads from the data files.
- **Dirty pages and flushing** — Changed pages are written to disk later in the background, after the change is already safe in the redo log.
- **Redo log capacity** — `innodb_redo_log_capacity` (8.0.30 and later) sets how much redo may accumulate before flushing has to speed up.
- **Commit durability** — `innodb_flush_log_at_trx_commit=1`, the default, flushes redo to disk at every commit; other values trade safety for speed.
- **Per-connection memory** — Sort, join and read buffers are allocated as sessions need them, so many busy connections add up beyond the buffer pool.
== example
```bash
mysql> SHOW VARIABLES LIKE 'innodb_buffer_pool_size';
mysql> SHOW GLOBAL STATUS LIKE 'Innodb_buffer_pool_read%';
mysql> SET GLOBAL innodb_buffer_pool_size = 4294967296;
```

`Innodb_buffer_pool_reads` (from disk) divided by `Innodb_buffer_pool_read_requests` is the miss rate. A starting point on a dedicated host is 50 to 75% of memory, leaving room for connections and the OS. Persist the value in the configuration file or with `SET PERSIST`.
== fail
**1. The server is killed for memory.**

Buffer pool plus per-connection buffers exceed RAM.

**2. Slow after restart.**

The cache is cold.

**3. Writes stall periodically.**

The redo log is too small for the write rate.
== real
Change one setting, measure the same workload, keep or revert.
== quiz
? What does the buffer pool cache?
+ Data and index pages
- DNS answers
- Binary logs only
- User passwords
= It is InnoDB's main memory area.
? Swapping on a database host suggests?
+ Memory is over-allocated
- Disk is too big
- Too few indexes only
- Network loss
= Swapping destroys latency.

@@ 8 ProxySQL and connection routing
== why
A proxy between application and databases pools connections and sends writes to the source and reads to replicas, so a failover does not require changing the application.

```mermaid
flowchart LR
  app --> p["ProxySQL :6033"]
  p -- "writes (hostgroup 10)" --> src
  p -- "reads (hostgroup 20)" --> rep
```
== concepts
- **Hostgroup** — A numbered set of backend servers that rules and users point to, such as one for writes and one for reads.
- **Query rules** — Rules are evaluated in `rule_id` order, and `apply=1` stops processing once a rule matches.
- **Configuration layers** — The admin interface holds MEMORY (edited), RUNTIME (in use) and DISK (persisted) copies of the settings.
- **Multiplexing** — ProxySQL can share a backend connection among many clients, but disables that for a session holding state such as an open transaction.
- **Monitor module** — It checks backends and their `read_only` value, which lets replication hostgroups move a server after promotion.
== example
On the admin interface (port 6032):

```bash
$ mysql -u admin -p -h 127.0.0.1 -P 6032
mysql> INSERT INTO mysql_servers(hostgroup_id,hostname,port) VALUES (10,'db1',3306),(20,'db2',3306);
mysql> INSERT INTO mysql_query_rules(rule_id,active,match_digest,destination_hostgroup,apply) VALUES (1,1,'^SELECT.*FOR UPDATE',10,1),(2,1,'^SELECT',20,1);
mysql> LOAD MYSQL SERVERS TO RUNTIME; LOAD MYSQL QUERY RULES TO RUNTIME;
mysql> SAVE MYSQL SERVERS TO DISK; SAVE MYSQL QUERY RULES TO DISK;
```

Users must also be defined in `mysql_users` with a default hostgroup.
== fail
**1. Changes have no effect.**

Not loaded to runtime.

**2. A user reads stale data right after writing.**

Replica lag. Keep those reads on the source.

**3. All queries go to one group.**

Rules not matching; check `stats_mysql_query_digest`.
== real
Start with all traffic on the source and move specific, lag-tolerant queries to replicas.
== quiz
? Why route SELECT FOR UPDATE to the source?
+ It takes locks for a write
- It is slow
- Replicas cannot select
- ProxySQL forbids it
= It belongs to a write transaction.
? Command that activates configuration?
+ LOAD ... TO RUNTIME
- SAVE TO DISK only
- COMMIT
- FLUSH TABLES
= Disk keeps it across restarts; runtime applies it.

@@ 9 Monitoring with performance_schema
== why
The Performance Schema records what statements and waits cost; the `sys` schema presents it readably.

```mermaid
flowchart LR
  server --> ps["performance_schema"] --> sys["sys views"] --> dash["dashboard / alerts"]
```
== concepts
- **Statement digest** — Queries are normalised by replacing literal values, so all executions of one shape are totalled together.
- **sys schema** — A set of views and procedures that turn Performance Schema tables into readable units and rankings.
- **Wait events** — Instrumented waits on file I/O, locks and mutexes show what a statement was doing when it was not running on CPU.
- **Metadata lock** — A lock that protects a table's definition; a pending `ALTER` queued for it makes later queries on that table wait too.
- **Threads_running** — The number of threads actively executing, a better sign of overload than the count of open connections.
== example
```bash
mysql> SELECT query, exec_count, total_latency FROM sys.statement_analysis LIMIT 3;
mysql> SHOW FULL PROCESSLIST;
mysql> SELECT waiting_query, blocking_pid, wait_age FROM sys.innodb_lock_waits;
mysql> SHOW ENGINE INNODB STATUS\G
```

`sys.innodb_lock_waits` names the blocker of each waiting statement; `KILL <pid>` ends it after you have agreed to lose its work.
== fail
**1. Everything waits on one table.**

A metadata lock behind a long transaction while an `ALTER` queues.

**2. Deadlock errors.**

The latest one is in the InnoDB status. Lock in a consistent order.

**3. `Too many connections`.**

Find sleeping sessions and fix the pool.
== real
Alert on threads running, replication state, disk space and lock waits.
== quiz
? Which view shows who blocks whom?
+ sys.innodb_lock_waits
- mysql.user
- information_schema.engines
- SHOW DATABASES
= It joins waiter and blocker.
? Where is the latest deadlock described?
+ SHOW ENGINE INNODB STATUS
- The dump file
- /etc/hosts
- SHOW GRANTS
= It has a latest detected deadlock section.

@@ 10 Galera / Group Replication intro
== why
In these clusters several nodes agree on each transaction before it commits, so a node can be lost without losing committed data. The price is extra latency and conflicts when two nodes write the same rows.

```mermaid
flowchart LR
  n1["node 1"] <--> n2["node 2"] <--> n3["node 3"] <--> n1
  app --> r["router sends writes to one node"] --> n1
```
== concepts
- **Quorum** — A group proceeds only while a majority of members can communicate, which prevents two halves accepting different writes.
- **Certification** — Each transaction's row changes are checked against concurrent ones, and the later conflicting transaction is rolled back.
- **Single-primary mode** — Group Replication's default: one member accepts writes and another is elected automatically if it fails.
- **State transfer** — A new or long-absent node is brought up to date by replaying missed transactions or copying the whole dataset.
- **Flow control** — A member that falls behind causes writers to be slowed, so one weak node can reduce cluster throughput.
== example
```bash
mysql> SELECT member_host, member_state, member_role FROM performance_schema.replication_group_members;
mysql> SHOW STATUS LIKE 'wsrep_cluster_size';
```

The first is MySQL Group Replication, the second Galera (MariaDB or Percona XtraDB Cluster). A healthy three-node Group Replication shows three `ONLINE` members; Galera shows size 3.
== fail
**1. The cluster refuses writes after losing two nodes.**

No majority. That is deliberate.

**2. Frequent certification errors or deadlocks.**

Writing to several nodes. Use a single writer.

**3. A joining node takes hours.**

A full state transfer of a large dataset.
== real
Use an odd number of members in separate failure domains, on a low-latency network.
== quiz
? Why at least three nodes?
+ A majority survives the loss of one
- Two cannot connect
- Licensing
- Faster writes
= Quorum.
? Simplest way to avoid write conflicts?
+ Direct writes to one node
- Write everywhere at once
- Disable transactions
- Use MyISAM
= No concurrent certification on the same rows.

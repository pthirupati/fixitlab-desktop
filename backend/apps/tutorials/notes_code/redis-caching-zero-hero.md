reading: The Redis documentation at redis.io/docs.

@@ 1 Data structures and key design
== why
Redis is an in-memory server that stores values under string keys, and the values are not just strings. They can be hashes, lists, sets, sorted sets and streams, each with commands that operate on them inside the server. Incrementing a counter, adding to a leaderboard or popping a job from a queue is one command, performed atomically, with no read-modify-write round trip from your application.

Choosing the right structure is the design work. Store a user profile as one JSON string and changing a single field means reading it, decoding it, editing it and writing it back, with a race between two writers. Store it as a hash and `HSET` changes exactly one field. Store a ranking as a sorted set and the server keeps it ordered for you.

Key names matter just as much. Redis has one flat keyspace and no tables, so the name is your only schema. A consistent pattern such as `user:42:cart` lets people read the data, find related keys and predict which service owns them.
== inside
Command execution happens on a single main thread. Each command runs to completion before the next begins, which is why individual commands are atomic, and also why one slow command delays every client. Extra I/O threads can help with network reads and writes, but they do not run your commands in parallel.

The top level is a hash table from key name to value object. Each type has more than one internal encoding: small collections are packed into a compact `listpack`, and Redis converts them to a hash table or skiplist when they grow past configured limits.

| Type | Typical use | Compact encoding | Large encoding |
|---|---|---|---|
| String | Cached value, counter | int, embstr | raw |
| Hash | Object with fields | listpack | hashtable |
| Set | Unique members, tags | intset, listpack | hashtable |
| Sorted set | Ranking, time index | listpack | skiplist |
| List | Queue, recent items | listpack | quicklist |

A command's cost depends on its complexity, not on the type alone. `HGET` is constant time, while `HGETALL`, `SMEMBERS` and `KEYS` grow with the number of elements they touch.

> **Warning:** `KEYS pattern` walks the entire keyspace on the main thread. On a large production instance use `SCAN`, which returns results in small batches.
== diagram
type: map
title: Choosing a structure from the question you ask
center: What will you ask of this data?
- String: get or set one value, or count with INCR
- Hash: read or change individual fields of one object
- Set: test membership and combine groups
- Sorted set: fetch the top or a score range in order
- List: push at one end and pop at the other
- Stream: append events and let consumers track their position
== examples
### Strings and their encodings
A counter is a string that Redis can treat as a number. `OBJECT ENCODING` shows how it is stored.

```redis
SET page:home:views 41
INCR page:home:views
TYPE page:home:views
OBJECT ENCODING page:home:views
SET greeting hello
OBJECT ENCODING greeting
```

```output
OK
(integer) 42
string
"int"
OK
"embstr"
```

### A profile as a hash
Fields change independently. A value longer than 64 bytes pushes the hash out of its compact encoding under default limits.

```redis
HSET user:42 name Ada plan free
HINCRBY user:42 logins 1
HMGET user:42 name plan logins
OBJECT ENCODING user:42
HSET user:42 bio "Writes compilers, keeps bees, and answers questions about both of them at length."
OBJECT ENCODING user:42
```

```output
(integer) 2
(integer) 1
1) "Ada"
2) "free"
3) "1"
"listpack"
(integer) 1
"hashtable"
```

### A leaderboard that stays sorted
Scores are updated in place and the ranking is read directly, highest first.

```redis
ZADD board:week 100 ann 250 bob 180 cat
ZINCRBY board:week 200 ann
ZRANGE board:week 0 1 REV WITHSCORES
ZREVRANK board:week cat
```

```output
(integer) 3
"300"
1) "ann"
2) "300"
3) "bob"
4) "250"
(integer) 2
```
== fail
**1. WRONGTYPE Operation against a key holding the wrong kind of value**

Cause: a command for one type was used on a key holding another, often because two features chose the same key name.

Fix: check with `TYPE key`, then give each feature its own prefix. Do not delete the key until you know who wrote it.

**2. ERR value is not an integer or out of range**

Cause: `INCR` was applied to a string such as `12.5` or `abc`.

Fix: store plain integers in counters, or use `INCRBYFLOAT` for decimals.

**3. The application stalls when listing keys**

Cause: `KEYS *` or `HGETALL` on a huge collection occupies the main thread.

Fix: iterate with `SCAN`, `HSCAN` or `ZSCAN`, and split very large collections into several keys.

**4. Updates to a JSON string are being lost**

Cause: two clients read the same value and each wrote back its own version.

Fix: use a hash with per-field commands, or protect the read and write with `WATCH` and `MULTI`.
== practice
Model a shopping cart, a set of online users and a "latest ten articles" list. Write the key pattern for each before writing commands, and use `LTRIM` to cap the list. You are done when `OBJECT ENCODING` and `TYPE` match your intentions and pushing an eleventh article still leaves a length of ten.
== real
Teams write down a key naming convention with a service prefix, an entity and an identifier, such as `billing:invoice:981`. They avoid giant keys, because deleting or moving one takes noticeable time; `UNLINK` frees memory in the background where `DEL` does it inline.

Hashes are popular for objects because small ones are memory efficient. Sorted sets carry rankings, delayed job schedules (score equals the run time) and sliding windows. When reviewing a design, ask what command each screen needs and how large each key can become in a year.
== quiz
? Why is a single Redis command atomic?
+ Commands execute one at a time on the main thread
- Every key has its own operating system lock
- Redis writes to disk before replying
- Clients are queued by the network card
= No other command can run in the middle of one that is executing.
? Which structure best serves "top 10 players by score"?
+ Sorted set
- List
- Set
- Hash
= A sorted set keeps members ordered by score and returns ranges directly.
? What is the risk of KEYS in production?
+ It blocks other clients while it walks every key
- It deletes keys that match
- It returns only expired keys
- It resets key expiry times
= Its cost grows with the whole keyspace and it runs on the main thread.
? A small hash is reported as "listpack" and later as "hashtable". What happened?
+ It exceeded the size limits for the compact encoding
- The server was restarted
- A second client read the key
- The key was given an expiry
= Redis converts the encoding when the entry count or value length passes a threshold.
? Why prefer a hash to a JSON string for an object updated field by field?
+ One field can change without rewriting the others
- Hashes can never expire
- JSON cannot be stored in Redis
- Hashes are kept only on disk
= Per-field commands avoid the read, edit and write race.

@@ 2 TTL, eviction, and memory policies
== why
Memory is finite, and a cache that only grows eventually fails. Redis gives you two separate tools for this, and confusing them causes incidents. Expiry is something you decide per key: this one-time code is worthless after five minutes. Eviction is something the server does when it reaches its memory limit: it must free space now and picks a victim according to a policy.

A time to live also bounds how stale cached data can be. If an invalidation message is lost, the wrong value still disappears eventually.

The policy matters because Redis is used for both disposable caches and data you cannot lose, such as queues. A policy that is perfect for the first will silently destroy the second. You need to know what your instance holds before choosing, and you need a memory limit, because without one the operating system may kill the process.
== inside
An expiry is stored as an absolute time beside the key. Removal happens in two ways. Passive expiry deletes a key when a client touches it after its deadline. An active cycle samples keys with expiries many times a second and removes those that are due, so that untouched keys are reclaimed too.

When `maxmemory` is set and a command would need more, Redis evicts keys according to `maxmemory-policy` before running it. LRU and LFU are approximations: Redis samples a few keys (`maxmemory-samples`, default 5) and evicts the best candidate among them, rather than maintaining a perfect list.

| Policy | Candidates | Victim |
|---|---|---|
| noeviction | none | writes are refused |
| allkeys-lru | every key | least recently used |
| allkeys-lfu | every key | least frequently used |
| volatile-lru | keys with expiry | least recently used |
| volatile-ttl | keys with expiry | shortest remaining life |

There are also `random` variants of the allkeys and volatile policies. The default is `noeviction`.

> **Key idea:** under a `volatile-*` policy, a key without an expiry is never evicted. If no key has one, Redis behaves like `noeviction` when full.
== diagram
type: flow
title: A write arriving at a full instance
- Command arrives: it may need more memory
- Check limit: used memory is compared with maxmemory
- Sample keys: a few candidates are taken according to the policy
- Evict best: the least valuable sample is deleted
- Repeat: continue until memory is under the limit
- Refuse: with nothing eligible, writes that need memory get an OOM error
== examples
### Reading and changing expiry
`TTL` returns -1 for a key with no expiry and -2 for a key that does not exist. The options restrict when a new expiry applies.

```redis
SET otp:7 991
TTL otp:7
TTL otp:missing
EXPIRE otp:7 300
EXPIRE otp:7 100 NX
EXPIRE otp:7 100 GT
EXPIRE otp:7 600 GT
PERSIST otp:7
TTL otp:7
```

```output
OK
(integer) -1
(integer) -2
(integer) 1
(integer) 0
(integer) 0
(integer) 1
(integer) 1
(integer) -1
```

### Overwriting can remove the expiry
A plain `SET` discards the old expiry. `KEEPTTL` preserves it, shown here by `PERSIST` finding something to remove.

```redis
SET session:1 a EX 500
SET session:1 b
TTL session:1
SET session:1 c EX 500
SET session:1 d KEEPTTL
PERSIST session:1
```

```output
OK
OK
(integer) -1
OK
OK
(integer) 1
```

### Why frequency can beat recency
This small model has room for three keys. One scan over rarely used data pushes the popular key out under LRU, but not under LFU.

```python
def run(policy, requests, size=3):
    cache, hits = {}, {}
    for tick, key in enumerate(requests):
        hits[key] = hits.get(key, 0) + 1
        if key not in cache and len(cache) == size:
            rank = (lambda k: cache[k]) if policy == "lru" else (lambda k: (hits[k], cache[k]))
            del cache[min(cache, key=rank)]
        cache[key] = tick
    return sorted(cache)

requests = ["hot"] * 5 + ["s1", "s2", "s3"]
print("lru keeps", run("lru", requests))
print("lfu keeps", run("lfu", requests))
```

```output
lru keeps ['s1', 's2', 's3']
lfu keeps ['hot', 's2', 's3']
```
== fail
**1. OOM command not allowed when used memory > 'maxmemory'.**

Cause: the instance is full and the policy cannot evict, either `noeviction` or a volatile policy with no expiring keys.

Fix: decide what the data is. For a pure cache choose `allkeys-lru` or `allkeys-lfu`; for durable data add memory or remove data, and alert before the limit.

**2. Sessions that should expire live forever**

Cause: a later `SET` without `EX` or `KEEPTTL` removed the expiry.

Fix: set value and expiry together on every write, or use `KEEPTTL`. Audit with `TTL` on sampled keys.

**3. A queue loses jobs**

Cause: the queue shares an instance configured with an `allkeys-*` policy.

Fix: run durable data and caches on separate instances with their own policies.

**4. The database is overloaded every hour on the hour**

Cause: many keys were loaded together with identical lifetimes and expire together.

Fix: add random jitter to each TTL, for example a base of 3600 seconds plus up to 300.
== practice
Start a disposable Redis with `maxmemory 5mb` and `allkeys-lru`. Write 100,000 small keys, then compare `DBSIZE` with the number written and read `evicted_keys` from `INFO stats`. Repeat with `noeviction` and record the error. You have succeeded when you can explain both results.
== real
Cache instances are given an explicit `maxmemory` below the machine's RAM, leaving room for client buffers, replication buffers and the copy-on-write memory used while persisting. Operators watch `used_memory`, `evicted_keys`, `expired_keys` and the hit ratio computed from `keyspace_hits` and `keyspace_misses`.

A sudden rise in evictions usually means the working set outgrew memory or a new feature is writing keys without expiry. `redis-cli --bigkeys` helps find the culprit without blocking the server for long.
== quiz
? What is the difference between expiry and eviction?
+ Expiry follows a per-key deadline; eviction frees memory when the limit is reached
- They are two names for the same mechanism
- Expiry is manual and eviction only happens at restart
- Eviction applies only to keys that have already expired
= One is a lifetime you set, the other a response to memory pressure.
? The policy is volatile-lru and no key has an expiry. What happens when memory is full?
+ Writes needing memory are rejected
- The oldest key is evicted anyway
- Redis adds an expiry to every key
- The server restarts
= Only keys with expiries are candidates.
? SET k v1 EX 60 followed by SET k v2 leaves k with what lifetime?
+ No expiry
- 60 seconds
- The remaining time of the first
- An expired state
= SET replaces the key and its expiry unless KEEPTTL is used.
? How does Redis choose an LRU victim?
+ It samples some keys and evicts the oldest of the sample
- It keeps a fully ordered list of all keys
- It evicts in alphabetical order
- It asks the client which key to drop
= Sampling gives a close approximation at low cost.
? Why add jitter to TTLs?
+ To stop many keys expiring at the same moment
- To make keys harder to guess
- To reduce the size of each value
- To keep the clock in sync
= Spreading expiry smooths the load on the source of truth.

@@ 3 Pub/Sub and streams
== why
Services need to tell each other that something happened. Redis offers two tools that look alike and behave very differently. Pub/Sub delivers a message to whoever is listening at that instant and then forgets it. A stream appends the event to a log that stays until you trim it, and lets consumers read at their own pace.

The difference decides whether data can be lost. With Pub/Sub, a subscriber that is restarting misses everything published meanwhile, with no error anywhere. That is acceptable for a hint such as "drop your local copy of this value, it changed", and unacceptable for an order to be shipped.

Streams also solve work sharing. A consumer group lets several workers split one stream, remembers which entries each worker has taken but not finished, and allows another worker to take over when one dies. These are the features people expect from a message queue.
== inside
`PUBLISH` walks the list of subscribers for the channel and writes the message into each connection's output buffer. Nothing is stored. The reply is the number of subscribers that received it. A subscriber too slow to drain its buffer is disconnected when it exceeds the client output buffer limit.

A stream is an ordered log. Each entry has an id of the form milliseconds-sequence, which must increase. A consumer group keeps a last-delivered id and a pending entries list. `XREADGROUP` with `>` delivers new entries and records them as pending for that consumer; `XACK` removes them.

| Feature | Pub/Sub | Stream |
|---|---|---|
| Message retained | No | Until trimmed |
| Replay old messages | No | Yes, by id |
| Several readers | All receive every message | All, or split within a group |
| Acknowledgement | None | XACK |
| Recovery after a crash | Lost | Pending entries can be claimed |

> **Note:** delivery through a consumer group is at least once. A worker may finish a job and die before acknowledging it, so processing must tolerate a repeat.
== diagram
type: flow
title: An entry in a consumer group
- XADD: the producer appends an entry with a new id
- XREADGROUP: one consumer in the group receives it
- Pending: the group records the entry against that consumer
- Process: the consumer does the work
- XACK: the entry leaves the pending list
- XAUTOCLAIM: if never acknowledged, another consumer takes it over
== examples
### Published into the air, or kept in a log
Publishing with no subscriber reaches nobody. Stream entries remain readable.

```redis
PUBLISH orders:new book
XADD orders 1-1 item book
XADD orders 2-1 item pen
XLEN orders
XRANGE orders - +
```

```output
(integer) 0
"1-1"
"2-1"
(integer) 2
1) 1) "1-1"
   2) 1) "item"
      2) "book"
2) 1) "2-1"
   2) 1) "item"
      2) "pen"
```

### Two workers share the stream
Each gets a different entry. The pending summary shows the count, the id range and how many each consumer holds.

```redis
XADD orders 1-1 item book
XADD orders 2-1 item pen
XGROUP CREATE orders shippers 0
XREADGROUP GROUP shippers alice COUNT 1 STREAMS orders >
XREADGROUP GROUP shippers bob COUNT 1 STREAMS orders >
XPENDING orders shippers
XACK orders shippers 2-1
```

```output
"1-1"
"2-1"
OK
1) 1) "orders"
   2) 1) 1) "1-1"
         2) 1) "item"
            2) "book"
1) 1) "orders"
   2) 1) 1) "2-1"
         2) 1) "item"
            2) "pen"
1) (integer) 2
2) "1-1"
3) "2-1"
4) 1) 1) "alice"
      2) "1"
   2) 1) "bob"
      2) "1"
(integer) 1
```

### Take over abandoned work
Alice reads and never acknowledges. Bob claims entries idle for at least the given milliseconds, here zero so the example is immediate.

```redis
XADD jobs 1-1 task resize
XGROUP CREATE jobs workers 0
XREADGROUP GROUP workers alice STREAMS jobs >
XAUTOCLAIM jobs workers bob 0 0
```

```output
"1-1"
OK
1) 1) "jobs"
   2) 1) 1) "1-1"
         2) 1) "task"
            2) "resize"
1) "0-0"
2) 1) 1) "1-1"
      2) 1) "task"
         2) "resize"
3) (empty array)
```
== fail
**1. BUSYGROUP Consumer Group name already exists**

Cause: every worker tries to create the group at startup.

Fix: treat this specific error as success and continue.

**2. ERR The XGROUP subcommand requires the key to exist.**

Cause: the group is created before any entry was added. The message goes on to suggest the option to use.

Fix: add `MKSTREAM` to `XGROUP CREATE`.

**3. ERR The ID specified in XADD is equal or smaller than the target stream top item**

Cause: the producer supplies its own ids and one went backwards, often from a clock change.

Fix: use `*` and let the server assign ids, keeping your own business key as a field.

**4. Memory grows although every job is acknowledged**

Cause: `XACK` removes the pending record, not the entry.

Fix: cap the stream with `XADD key MAXLEN ~ 10000 * ...` or trim with `XTRIM`.
== practice
Write a producer that adds 20 jobs and two workers in one group. Kill one worker after it reads but before it acknowledges. Then have the survivor claim the stale entries. The task is complete when `XPENDING` shows zero and every job number appears in your output at least once.
== real
Pub/Sub is used for cache invalidation hints, live dashboards and pushing chat messages to connected web servers, where losing a message costs little. Streams carry background jobs, audit trails and event feeds where each item must be processed.

Production consumers record a delivery count, move an entry that keeps failing to a separate dead-letter stream, and alert on the size and age of the pending list. Teams needing long retention or very high throughput across many partitions usually move to a dedicated log system.
== quiz
? A subscriber restarts while messages are published. What does it receive afterwards?
+ Only messages published after it resubscribes
- All missed messages in order
- Only the last missed message
- Missed messages once the publisher retries
= Pub/Sub stores nothing.
? What does XACK do?
+ Removes the entry from the group's pending list
- Deletes the entry from the stream
- Resends the entry to another consumer
- Deletes the consumer group
= The stream keeps the entry until it is trimmed.
? In one consumer group with two consumers, how is a new entry delivered?
+ To one of them
- To both of them
- To neither until both are idle
- To the oldest consumer only
= A group divides entries among its consumers.
? Why must stream processing be idempotent?
+ An entry can be processed again after a crash before acknowledgement
- Redis duplicates every entry for safety
- Ids are not unique
- Pub/Sub and streams share a buffer
= At-least-once delivery permits repeats.
? What is returned by PUBLISH?
+ The number of subscribers that received the message
- A message id usable for replay
- The number of messages stored in the channel
- OK only after all subscribers acknowledge
= It is a delivery count at that moment, with no storage.

@@ 4 Persistence: RDB vs AOF
== why
Redis keeps its data in memory, so a restart starts from nothing unless something was written to disk. For a disposable cache that may be fine, although refilling it can flatten the database behind it. For sessions, queues or counters it is not fine at all.

There are two mechanisms. RDB writes a compact snapshot of the whole dataset at intervals. AOF, the append-only file, logs each write command so that it can be replayed. They trade differently: snapshots are small and load quickly but lose everything since the last one, while the log loses little but is larger and slower to replay.

The real question is how much recent data you can afford to lose and how long a restart may take. Answer that first; the configuration follows. And remember that persistence is not a backup: a `FLUSHALL` is faithfully persisted too.
== inside
For a snapshot, the server calls `fork`. The child process sees the memory exactly as it was at that instant and writes it to a temporary file, then renames it over the old one. The parent keeps serving clients. The operating system shares memory pages between them and copies a page only when the parent modifies it, which is called copy-on-write. Heavy writing during a snapshot therefore increases memory use.

With AOF, each write is appended to a buffer and then to the file. `appendfsync` decides when the operating system is forced to flush. Since Redis 7 the AOF is stored as a base file plus incremental files listed in a manifest, and a background rewrite compacts it.

| Setting | Loss window after power failure | Cost |
|---|---|---|
| RDB only | Since the last snapshot | Fork spikes |
| appendfsync always | Almost nothing | A flush before replying |
| appendfsync everysec | About a second | Small, the usual choice |
| appendfsync no | Decided by the OS | Smallest |

> **Warning:** when AOF is enabled, Redis loads the AOF at startup, not the RDB. Switching it on by editing the file and restarting can therefore start empty; enable it on the running server with `CONFIG SET appendonly yes` first.
== diagram
type: flow
title: How a write reaches disk
- Execute: the command changes data in memory
- Append: the write is added to the AOF buffer
- Flush: fsync runs according to appendfsync
- Snapshot: on a save trigger the server forks a child
- Dump: the child writes a new RDB file and renames it
- Restart: the server rebuilds memory from AOF, or from RDB if AOF is off
== examples
### Configuration for both mechanisms
These are `redis.conf` directives. They are shown without output because they configure server startup.

```conf
# snapshot if 3600s passed with 1 change, 300s with 100, or 60s with 10000
save 3600 1 300 100 60 10000
dbfilename dump.rdb

appendonly yes
appendfsync everysec
auto-aof-rewrite-percentage 100
auto-aof-rewrite-min-size 64mb
```

### Why a forked child gets a stable snapshot
The same operating system call that Redis uses. The parent changes data after forking, and the child still sees the old values.

```python
import os

data = {"stock": 5}
wait_end, signal_end = os.pipe()
pid = os.fork()
if pid == 0:
    os.read(wait_end, 1)
    print("child writes:", data, flush=True)
    os._exit(0)

data["stock"] = 4
data["sold"] = 1
os.write(signal_end, b"x")
os.waitpid(pid, 0)
print("parent holds:", data)
```

```output
child writes: {'stock': 5}
parent holds: {'stock': 4, 'sold': 1}
```

### Replaying a log with a torn tail
A crash can leave half a record at the end. Replay applies the complete records and stops at the broken one.

```python
log = "SET a 1\nINCR a\nINCR a\nSET b x\nINC"
store = {}
for line in log.split("\n"):
    parts = line.split()
    if parts[0] == "SET" and len(parts) == 3:
        store[parts[1]] = parts[2]
    elif parts[0] == "INCR" and len(parts) == 2:
        store[parts[1]] = str(int(store[parts[1]]) + 1)
    else:
        print("discarding incomplete record:", line)
        break
print(store)
```

```output
discarding incomplete record: INC
{'a': '3', 'b': 'x'}
```
== fail
**1. MISCONF Redis is configured to save RDB snapshots, but it's currently unable to persist to disk.**

Cause: a background save failed, often from a full disk or wrong permissions, and `stop-writes-on-bgsave-error` refuses writes. The message continues with advice to check the logs.

Fix: read the server log, free space or repair permissions, run `BGSAVE` and confirm success. Do not just disable the protection.

**2. Background save fails with Cannot allocate memory**

Cause: the Linux kernel refused the fork.

Fix: set `vm.overcommit_memory = 1`, as the Redis documentation advises, and leave free memory for copy-on-write.

**3. The server will not start after a crash because the AOF is damaged**

Cause: the file ends in, or contains, a malformed record.

Fix: copy the files first, then run `redis-check-aof --fix` on the manifest and review how much it will cut.

**4. Data is gone after enabling AOF and restarting**

Cause: an empty AOF took priority over the existing snapshot.

Fix: restore the RDB, start with AOF off, run `CONFIG SET appendonly yes`, wait for the rewrite to finish, then persist the setting.
== practice
Run Redis in a container with a mounted data directory. Write a counter, kill the process with `SIGKILL`, restart and read it. Do this with RDB only and then with `appendfsync everysec`. Success is being able to predict each result before you look, and to name the files that appeared.
== real
Many deployments run both: AOF for a small loss window and periodic RDB files copied off the host as restorable points. On a replicated setup persistence is often enabled on replicas to spare the primary the fork cost, with one caution: a primary without persistence must not restart automatically, because it comes back empty and its replicas copy that emptiness.

Operators watch `rdb_last_bgsave_status`, `aof_last_write_status` and fork duration in `latest_fork_usec`, and they rehearse loading a snapshot onto a fresh server.
== quiz
? Why can the parent keep serving writes during a snapshot?
+ The child sees the pages as they were, thanks to copy-on-write
- Writes are queued until the snapshot finishes
- The snapshot locks one key at a time
- The child asks the parent for each value again
= Modified pages are copied, leaving the child's view intact.
? With appendfsync everysec, what can a power failure lose?
+ Roughly the last second or so of writes
- Nothing under any circumstances
- Everything since the last RDB save
- Only keys with expiry
= The log is flushed about once a second.
? Both RDB and AOF exist and AOF is enabled. What is loaded at startup?
+ The AOF
- The RDB
- Whichever file is smaller
- Both, merged key by key
= The AOF is normally the more complete record.
? Why is persistence not a backup?
+ Mistaken deletes are persisted as well
- Persisted files cannot be copied
- RDB files cannot be loaded elsewhere
- AOF is removed at every restart
= A backup is a separate earlier copy that later commands cannot alter.
? What makes memory use rise during a background save?
+ Pages modified by the parent are duplicated
- The child loads the dataset from disk into RAM
- All keys are temporarily converted to strings
- Expired keys are restored
= Copy-on-write costs memory in proportion to what changes.

@@ 5 Replication and read replicas
== why
A single Redis server is a single point of failure and has one main thread for commands. Replication keeps copies of the data on other servers. A replica can take over when the primary dies, serve reads that tolerate slight delay, and run backups without disturbing the primary.

The word "slight" deserves attention. Replication in Redis is asynchronous: the primary replies to the client without waiting for any replica. If it fails in that moment, the write it just confirmed can be lost when a replica is promoted. An application reading from a replica can also see older data than it wrote a millisecond earlier.

Replication is therefore about availability and read capacity, not about making every acknowledged write durable. Knowing what can be stale and what can be lost lets you decide which reads may go to replicas and which must not.
== inside
The primary has a replication id and an offset that counts the bytes of the command stream it has produced. A replica connects and sends `PSYNC` with the id and offset it knows. If the primary still holds everything after that offset in its replication backlog, a fixed-size circular buffer, it sends only the missing part. This is partial resynchronisation.

Otherwise a full synchronisation happens: the primary produces an RDB snapshot, sends it, then streams the writes that accumulated meanwhile. From then on every write is forwarded as it happens. Replicas report the offset they have processed.

| Situation on reconnect | Result |
|---|---|
| Same id, offset still in backlog | Partial resync |
| Offset older than the backlog | Full resync |
| Unknown replication id | Full resync |
| New replica with no data | Full resync |

Replicas are read-only by default. They do not expire keys on their own; the primary sends a delete when a key expires, although a replica reports a logically expired key as missing to readers.

> **Note:** `WAIT n timeout` blocks until n replicas acknowledge the preceding writes, or the timeout passes, and returns how many did. It narrows the loss window but does not make Redis a strongly consistent store.
== diagram
type: flow
title: A replica joining or rejoining
- Connect: the replica reaches the primary and authenticates
- PSYNC: it sends the replication id and offset it has
- Decide: the primary checks its backlog
- Partial: missing bytes are sent if they are still buffered
- Full: otherwise a snapshot is created and transferred
- Stream: later writes are forwarded and offsets are acknowledged
== examples
### Set up a replica
The commands need two servers, so no output is shown. The first runs on the replica, the second on either side to watch progress.

```conf
# on the replica
REPLICAOF 10.0.0.5 6379
CONFIG SET masterauth <password>

# on either server
INFO replication

# stop replicating and become a primary
REPLICAOF NO ONE
```

### A primary with no replicas
`ROLE` reports the role, offset and replica list. `WAIT` asks for one acknowledgement and returns the count that arrived before 100 ms passed.

```redis
ROLE
SET order:1 paid
WAIT 1 100
```

```output
1) "master"
2) (integer) 0
3) (empty array)
OK
(integer) 0
```

### Why the backlog size matters
A model of the decision. A short outage is patched from the buffer; a long one forces a full copy.

```python
def resync(primary_offset, replica_offset, backlog_size):
    oldest = max(0, primary_offset - backlog_size)
    if replica_offset >= oldest:
        return f"partial: send {primary_offset - replica_offset} bytes"
    return "full: send a snapshot"

backlog = 1_000_000
print(resync(5_000_000, 4_700_000, backlog))
print(resync(5_000_000, 3_200_000, backlog))
print(resync(5_000_000, 3_200_000, 4_000_000))
```

```output
partial: send 300000 bytes
full: send a snapshot
partial: send 1800000 bytes
```
== fail
**1. READONLY You can't write against a read only replica.**

Cause: the client is connected to a replica, often after a failover changed which server is primary.

Fix: discover the primary through Sentinel or your platform's endpoint and reconnect. Do not make replicas writable.

**2. NOAUTH Authentication required.**

Cause: the primary requires a password and the replica has none configured, visible as the link staying down.

Fix: set `masterauth`, and `masteruser` if ACL users are used.

**3. Replicas perform a full resync again and again**

Cause: the backlog is too small for the write rate during brief disconnects, or the output buffer limit for replicas is exceeded during the transfer.

Fix: raise `repl-backlog-size` and review `client-output-buffer-limit replica`.

**4. A user does not see their own change**

Cause: the write went to the primary and the read came from a lagging replica.

Fix: read from the primary immediately after writes, or for data that must be current.
== practice
Start a primary and a replica with Docker. Write on one and read on the other. Stop the replica briefly, write more, restart it and find in the log whether the resync was partial or full. Then repeat with a very small backlog and many writes. You have succeeded when you can trigger each outcome on purpose.
== real
Production setups place replicas in other failure zones and alert on `master_link_status` and on the difference between the primary's offset and each replica's. `min-replicas-to-write` with `min-replicas-max-lag` makes a primary refuse writes when too few replicas are reachable, limiting the loss during a network split.

Read scaling works well for catalogue lookups and dashboards. It works badly for locks, rate limits and anything that reads a value in order to decide what to write.
== quiz
? A primary confirms a write and crashes before replicating it. What can happen?
+ The write is lost when a replica is promoted
- The client is sent a delayed error
- Replicas recover it from the client buffer
- The cluster waits for the primary forever
= Replication is asynchronous.
? When is a partial resynchronisation possible?
+ When the missing data is still in the replication backlog
- When the replica has an empty dataset
- When the primary has restarted with a new replication id
- When AOF is disabled on the replica
= The backlog holds only the most recent part of the stream.
? What does WAIT 2 500 return if only one replica acknowledges in time?
+ 1
- An error
- 0, and the write is rolled back
- 2
= WAIT reports the number of replicas reached and never undoes a write.
? Which read is safest to send to a replica?
+ A product description that may be seconds old
- A lock check before acting
- The balance just updated by the same request
- A rate limit counter used to allow or deny
= Only data that tolerates staleness belongs on replicas.
? Who decides that an expired key should be deleted on replicas?
+ The primary, which sends a delete
- Each replica's own active expiry cycle
- The client library
- Sentinel
= This keeps replicas consistent with the primary's command stream.

@@ 6 Redis Sentinel failover
== why
Replication gives you a copy, but somebody still has to notice that the primary is dead, choose a replica, promote it and tell every client. Done by hand at three in the morning, that takes a long time and is easy to get wrong. Sentinel is the Redis program that automates it for a non-sharded deployment.

The hard part is not promotion, which is a single command. It is being sure. From one machine's point of view, a dead primary and a broken network link look identical. If a lone monitor promotes a replica while the old primary is still serving others, two servers accept writes and the data diverges, a split brain.

Sentinel reduces that risk by requiring agreement among several independent processes before acting, and a majority before anyone performs the failover.
== inside
Each Sentinel pings the servers it watches. If one does not answer within `down-after-milliseconds`, that Sentinel marks it subjectively down. It then asks the others. When at least `quorum` of them agree, the primary is objectively down.

Deciding it is down is not enough to act. One Sentinel must be elected leader for this failover, and that needs votes from a majority of all Sentinels. The leader picks a replica, skipping those that are disconnected for too long or have priority 0, preferring the lowest `replica-priority`, then the highest replication offset, then the lexicographically smallest run id. It promotes that replica, repoints the others and publishes the new address.

| Sentinels | Majority | Failures tolerated |
|---|---|---|
| 1 | 1 | 0 |
| 2 | 2 | 0 |
| 3 | 2 | 1 |
| 5 | 3 | 2 |

> **Key idea:** quorum controls how many must agree that the primary is down. Authorising the failover always needs a majority, so two Sentinels cannot survive the loss of one.
== diagram
type: flow
title: From silence to a new primary
- Subjective down: one Sentinel gets no valid reply in time
- Objective down: quorum Sentinels agree
- Elect leader: a majority votes for one Sentinel to act
- Choose replica: priority, then offset, then run id
- Promote: the chosen replica runs REPLICAOF NO ONE
- Reconfigure: other replicas and the old primary follow the new one
- Notify: clients learn the new address from Sentinel
== examples
### A Sentinel configuration
Run at least three of these on separate machines. No output is shown because it needs a live deployment.

```conf
port 26379
sentinel monitor mymaster 10.0.0.5 6379 2
sentinel down-after-milliseconds mymaster 5000
sentinel failover-timeout mymaster 60000
sentinel parallel-syncs mymaster 1
```

Ask any Sentinel where the primary is, or rehearse a failover, with `redis-cli -p 26379 SENTINEL get-master-addr-by-name mymaster` and `redis-cli -p 26379 SENTINEL failover mymaster`.

### Detection is not authority
The function applies both thresholds. Note the third line: enough agree it is down, but no majority exists to act.

```python
def decide(total, reachable, quorum):
    majority = total // 2 + 1
    if reachable < quorum:
        return "not objectively down"
    if reachable < majority:
        return "down, but cannot fail over"
    return "fail over"

print(decide(total=3, reachable=2, quorum=2))
print(decide(total=3, reachable=1, quorum=2))
print(decide(total=5, reachable=2, quorum=2))
```

```output
fail over
not objectively down
down, but cannot fail over
```

### Which replica wins
The ordering rule as a sort key. Priority 0 removes a replica from consideration.

```python
replicas = [
    {"name": "r1", "priority": 100, "offset": 900, "runid": "c3"},
    {"name": "r2", "priority": 100, "offset": 950, "runid": "f9"},
    {"name": "r3", "priority": 0, "offset": 999, "runid": "a1"},
    {"name": "r4", "priority": 100, "offset": 950, "runid": "b2"},
]
eligible = [r for r in replicas if r["priority"] != 0]
ranked = sorted(eligible, key=lambda r: (r["priority"], -r["offset"], r["runid"]))
print([r["name"] for r in ranked])
```

```output
['r4', 'r2', 'r1']
```
== fail
**1. The primary is down and nothing is promoted**

Cause: fewer than a majority of Sentinels are alive or can reach each other. The log shows the master as down with no leader elected.

Fix: run three or more on independent hosts and check connectivity on port 26379.

**2. NOGOODSLAVE No suitable replica to promote**

Cause: every replica is disconnected, too far behind or has priority 0.

Fix: restore replica links and check `replica-priority`.

**3. Failover works but the application keeps writing to the old address**

Cause: the client has a hard-coded primary address.

Fix: use a Sentinel-aware client configured with the Sentinel addresses and the service name.

**4. Sentinel cannot reach servers behind container port mapping**

Cause: Sentinels and replicas announce internal addresses that others cannot route to.

Fix: set `sentinel announce-ip` and `replica-announce-ip`, or use host networking.
== practice
With Docker Compose run one primary, two replicas and three Sentinels. Stop the primary and time how long until `get-master-addr-by-name` changes. Start the old primary again and check its role. The exercise is complete when it rejoins as a replica and a looping client resumes writing without being restarted.
== real
Teams spread Sentinels across zones, often one beside each application tier, and test failover on a schedule so that the first real one is not the first ever. They pair Sentinel with `min-replicas-to-write 1` so that an isolated old primary stops accepting writes.

Clients should treat a failover as a short outage: reconnect with backoff and expect `READONLY` errors for a moment. Alerts are attached to Sentinel events such as `+switch-master`. Managed Redis services provide the same function behind a single endpoint.
== quiz
? What does the quorum setting control?
+ How many Sentinels must agree the primary is down
- How many replicas must receive each write
- How many clients must reconnect
- The number of primaries in the deployment
= Quorum is for detection; leader election separately needs a majority.
? Why are two Sentinels a poor choice?
+ Losing one leaves no majority to authorise a failover
- Sentinel refuses to start with an even number
- Two Sentinels promote two replicas every time
- Quorum cannot be set below three
= The majority of two is two.
? Which replica is preferred among equal priorities?
+ The one with the highest replication offset
- The one that joined most recently
- The one with the fewest keys
- The one with the longest run id
= A higher offset means less lost data.
? What happens to the old primary when it returns?
+ Sentinel reconfigures it as a replica of the new primary
- It resumes as primary because it is older
- It is deleted from the network
- Its newer writes are merged into the new primary
= Its divergent writes are discarded when it resynchronises.
? How should a client find the current primary?
+ Ask the Sentinels for the service name
- Keep the address from the first deployment
- Try replicas until one accepts a write
- Read it from the RDB file
= Sentinel is the source of truth for the address after failovers.

@@ 7 Redis Cluster sharding
== why
Replication copies the same data to more machines, so it does not help when the data no longer fits in one machine's memory or writes exceed what one main thread can do. Redis Cluster splits the keyspace across several primaries, each with its own replicas, and handles failover itself.

Sharding changes what your application may do. Keys live on different servers, so an operation touching two keys only works if both are on the same one. Design that ignored this works perfectly on a laptop and fails with an error on the first day in a cluster.

You also need a client that understands the topology, because the cluster does not forward requests. A node that does not own a key answers with a redirection, and the client is expected to follow it and remember.
== inside
There are 16384 hash slots. A key's slot is the CRC16 of the key modulo 16384, and each slot is assigned to one primary. If the key contains a non-empty section between the first `{` and the following `}`, only that section is hashed. This hash tag lets you force related keys into the same slot.

Nodes exchange state over a separate cluster bus. A client may send a command to any node. If the slot belongs elsewhere, the reply is `MOVED slot host:port`, and the client updates its slot map. While a slot is being migrated, a node may answer `ASK`, which means try the other node once, after sending `ASKING`, without updating the map.

| Reply | Meaning | Update slot map |
|---|---|---|
| MOVED | Slot now lives on another node | Yes |
| ASK | Key may already be on the migration target | No |
| CROSSSLOT error | Keys map to different slots | Not a redirect |
| CLUSTERDOWN | Cluster cannot serve | Wait and retry |

> **Note:** by default `cluster-require-full-coverage` is yes, so if any slot has no live owner the whole cluster stops accepting queries.
== diagram
type: flow
title: Routing one key
- Extract: take the hash tag if present, otherwise the whole key
- Hash: compute CRC16 and reduce it modulo 16384
- Look up: the client finds the node for that slot
- Send: the command goes to that node
- Redirect: MOVED or ASK is followed if the map was stale
- Execute: the owning primary runs the command and replicates it
== examples
### Compute hash slots yourself
This is the CRC16 variant from the cluster specification. The first line is the specification's check value.

```python
def crc16(data):
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc

def slot(key):
    start = key.find("{")
    if start >= 0:
        end = key.find("}", start + 1)
        if end > start + 1:
            key = key[start + 1:end]
    return crc16(key.encode()) % 16384

print(hex(crc16(b"123456789")))
print(slot("foo"), slot("bar"))
print(slot("cart:{u7}") == slot("profile:{u7}"))
print(slot("{}foo") == slot("foo"))
```

```output
0x31c3
12182 5061
True
False
```

### A client that learns from redirects
A model of MOVED handling. The first request costs two hops, and the next goes straight to the owner.

```python
owner = {12182: "node-c"}
client_map = {12182: "node-a"}

def get(slot):
    node, hops = client_map[slot], 1
    if node != owner[slot]:
        node = client_map[slot] = owner[slot]
        hops += 1
    return f"served by {node} in {hops} hop(s)"

print(get(12182))
print(get(12182))
```

```output
served by node-c in 2 hop(s)
served by node-c in 1 hop(s)
```

### Create a six-node cluster
Three primaries with one replica each. It needs six running servers with `cluster-enabled yes`, so no output is shown.

```conf
redis-cli --cluster create 10.0.0.1:6379 10.0.0.2:6379 10.0.0.3:6379 \
  10.0.0.4:6379 10.0.0.5:6379 10.0.0.6:6379 --cluster-replicas 1
redis-cli -c -h 10.0.0.1 CLUSTER KEYSLOT "cart:{u7}"
redis-cli --cluster check 10.0.0.1:6379
```
== fail
**1. CROSSSLOT Keys in request don't hash to the same slot**

Cause: `MGET`, a transaction or a script touched keys in different slots.

Fix: give keys that must be used together a shared hash tag, or issue separate commands.

**2. MOVED 12182 10.0.0.3:6379**

Cause: the client is not cluster aware and received a redirect as an error.

Fix: use a cluster client, or `redis-cli -c`.

**3. CLUSTERDOWN The cluster is down**

Cause: a primary and all its replicas are unavailable, or a majority of primaries cannot be reached.

Fix: restore the node, keep replicas on different hosts from their primaries, and check with `redis-cli --cluster check`.

**4. One shard is far busier than the others**

Cause: a popular hash tag or a single very hot key concentrates traffic.

Fix: choose a tag with many values, such as the user id, and split hot keys into several.
== practice
Using the slot function above, generate 10,000 keys of the form `user:{id}:cart` and count them per third of the slot range. Then change the tag to a constant such as `{shop}` and count again. You have finished when you can show the even spread, the collapse, and explain the difference.
== real
Clusters are run with at least three primaries, replicas placed in other zones, and capacity added by moving slots with `redis-cli --cluster reshard` or `rebalance` while serving traffic.

Teams test against a cluster in CI, since a single server never raises `CROSSSLOT`. They monitor memory and command rate per shard, not only in total, because an average hides the one shard about to run out. If the data fits on one machine, Sentinel is usually simpler than Cluster.
== quiz
? How is a key's slot chosen?
+ CRC16 of the key or its hash tag, modulo 16384
- The alphabetical range of the key name
- Round robin as keys are created
- A random choice stored by the client
= Placement is computed, so every client agrees without a lookup service.
? Which two keys are certain to share a slot?
+ a:{9}:x and b:{9}:y
- user:9 and user:10
- {a}b and a{b}
- cart and cart:1
= Both hash only the tag 9.
? What should a client do on MOVED?
+ Update its slot map and resend to the named node
- Send ASKING and keep the old map
- Treat the key as deleted
- Reconnect to the same node
= MOVED means the ownership has changed permanently.
? Why does Cluster not help with one extremely hot key?
+ A key lives in exactly one slot on one primary
- Hot keys are excluded from replication
- The slot count is too small to hold it
- Cluster clients cannot read popular keys
= Sharding spreads keys, not the load of a single key.
? What does ASK indicate?
+ A slot migration is in progress for this request
- The password is missing
- The node is a replica
- The command is unknown in cluster mode
= It is a one-time redirect during resharding.

@@ 8 Caching patterns for web apps
== why
A cache keeps a copy of something expensive to compute or fetch so that the next request gets it cheaply. It can cut latency and protect a database from repeated identical queries. It also creates a second copy of the truth, and every hard question about caching is about the gap between the copies.

When is the copy filled, when is it thrown away, and what happens if both of those go wrong? A page showing yesterday's price is a caching bug. So is a database that collapses because a popular key expired and a thousand requests rebuilt it at once.

Patterns exist so that these answers are chosen deliberately. The most common one, cache-aside, is a few lines of code, and its weaknesses are well understood.
== inside
In cache-aside the application reads the cache first. On a miss it loads from the database, stores the result with a lifetime and returns it. On a write it updates the database and then deletes the cached entry. Deleting is safer than writing the new value, because two concurrent writers could store their values in the wrong order.

A race remains: a reader that missed can fetch the old row, be delayed, and store it after a writer has already deleted the key. The lifetime limits how long that stale entry survives.

| Pattern | Who fills the cache | Main risk |
|---|---|---|
| Cache-aside | Application on a miss | Brief staleness |
| Write-through | Every write updates cache and store | Caching data never read |
| Write-behind | Cache first, store later | Losing unflushed writes |
| Refresh-ahead | Background job before expiry | Wasted refreshes |

A stampede happens when many requests miss the same key together. A short lock taken with `SET key token NX EX seconds` lets one of them rebuild while others wait or serve an older value.

> **Tip:** cache the absence of a record too, with a short lifetime. Otherwise requests for ids that do not exist reach the database every time.
== diagram
type: flow
title: Cache-aside read and write
- Read cache: look up the key for the requested item
- Hit: return the cached value
- Miss: load the row from the database
- Fill: store it with a lifetime plus some jitter
- Write: update the database first
- Invalidate: delete the key so the next read refills it
== examples
### Cache-aside with a counted database
The dictionary stands in for a table. Only misses reach it, and an update invalidates the key.

```python
import redis

r = redis.Redis(db=8, decode_responses=True)
r.flushdb()
table, queries = {"7": "lamp"}, []

def read(item_id):
    value = r.get(f"item:{item_id}")
    if value is None:
        queries.append(item_id)
        value = table[item_id]
        r.set(f"item:{item_id}", value, ex=300)
    return value

print(read("7"), read("7"), len(queries))
table["7"] = "desk lamp"
print(read("7"))
r.delete("item:7")
print(read("7"), len(queries))
```

```output
lamp lamp 1
lamp
desk lamp 2
```

### Only one rebuilder
`SET` with `NX` succeeds for a single caller. The release script deletes the lock only if the token still matches.

```redis
SET lock:report token-a NX EX 30
SET lock:report token-b NX EX 30
EVAL "if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('DEL',KEYS[1]) end return 0" 1 lock:report token-b
EVAL "if redis.call('GET',KEYS[1])==ARGV[1] then return redis.call('DEL',KEYS[1]) end return 0" 1 lock:report token-a
EXISTS lock:report
```

```output
OK
(nil)
(integer) 0
(integer) 1
(integer) 0
```

### Invalidate a whole group with a version
Changing one counter makes every old key unreachable without scanning. The old entries expire on their own.

```redis
SET catalog:version 1
SET catalog:v1:page:1 "old listing" EX 600
INCR catalog:version
GET catalog:v2:page:1
EXISTS catalog:v1:page:1
```

```output
OK
OK
(integer) 2
(nil)
(integer) 1
```
== fail
**1. Users see old data after saving**

Cause: the write path updates the database but forgets the cache, or one of several writers bypasses it.

Fix: invalidate in one data access function used by all writers, and always set a lifetime as a backstop.

**2. The database is hit hard when a popular key expires**

Cause: concurrent misses all rebuild the same value.

Fix: rebuild under a `NX` lock with an expiry, or refresh before expiry while still serving the old value.

**3. One user receives another user's page**

Cause: the key omits something the response depends on, such as the user, language or permissions.

Fix: include every input that changes the output in the key, and do not cache private responses under shared keys.

**4. An outage of Redis takes down the whole site**

Cause: cache errors propagate as request failures, or clients wait without a timeout.

Fix: set short connection and command timeouts, treat errors as misses, and limit how much traffic may fall through to the database.
== practice
Add cache-aside to one slow query in a small web app. Log hit or miss on each request. Then reproduce a stampede with 50 concurrent requests on an empty key and count database queries. Add the lock and repeat. Success is a count that drops from about fifty to one.
== real
Teams measure the hit ratio per feature, because a global figure hides a key space that never hits. Serialised values carry a version so that a deployment that changes their shape does not read old entries incorrectly.

Invalidation across services is often driven by database change events rather than by every writer remembering to delete. And the database is sized to survive a cold cache for at least the most important paths, since restarts and flushes do happen.
== quiz
? In cache-aside, what should follow a database update?
+ Delete the cached key
- Write the new value and remove the TTL
- Nothing, the cache updates itself
- Flush the whole cache
= Deleting avoids concurrent writers storing values out of order.
? What is a cache stampede?
+ Many requests rebuilding the same missing entry at once
- The cache evicting all keys during a restart
- Replicas copying the dataset together
- Clients sending oversized values
= A single expiry can unleash many identical loads.
? Why store a random token in a lock?
+ So only the holder can release it
- To encrypt the cached value
- So the lock never expires
- To select the database shard
= Without it a slow client could delete a lock now owned by another.
? What does caching "not found" prevent?
+ Repeated database queries for ids that do not exist
- Duplicate primary keys
- Writes to missing records
- Eviction of hot keys
= A short negative entry absorbs repeated misses.
? Redis becomes unreachable. What is the best default for a pure cache?
+ Time out quickly and treat it as a miss with limits on the fallback
- Block requests until it returns
- Return empty pages to everyone
- Restart the application servers
= A cache should degrade performance, not availability.

@@ 9 Rate limiting and session stores
== why
Two jobs come to Redis in almost every web system. A rate limiter decides whether this request may proceed, based on how many arrived recently. A session store remembers who a browser is between requests, so that any application server can handle any request.

Both need the same things: very fast reads and writes, automatic expiry and atomic updates shared by many servers. A counter in each application process cannot enforce a limit across ten processes, and a session in one server's memory is lost when the load balancer picks another.

Getting them wrong is a security matter. A limiter with a race lets attackers guess passwords faster than intended. A session that never expires, or survives logout, is an open door.
== inside
A fixed window limiter increments a key named after the client and sets an expiry on the first increment. It is cheap, but a client can use the full allowance at the end of one window and again at the start of the next. A sliding window log stores one sorted set member per request, scored by time, removes old ones and counts the rest, which is exact but uses memory per request.

The increment and the expiry must happen together. If they are two separate calls and the client dies between them, the counter lives forever. A Lua script runs atomically on the server and solves this.

| Method | Memory per client | Burst at boundary |
|---|---|---|
| Fixed window | One counter | Up to twice the limit |
| Sliding log | One entry per request | None |
| Sliding counter | Two counters | Approximated |
| Token bucket | Two fields | Allowed up to bucket size |

A session is a random identifier in a cookie that points to server-side data, typically a hash with a lifetime refreshed on activity.

> **Warning:** the session id is a credential. Generate it with a cryptographically secure generator and issue a new one after login, so an identifier planted beforehand becomes useless.
== diagram
type: flow
title: A request passing both checks
- Receive: the request carries a session cookie
- Count: the limiter increments atomically for this client
- Reject: over the limit returns HTTP 429
- Load session: fetch the hash named by the cookie value
- Refresh: extend its lifetime on activity
- Serve: handle the request as that user
== examples
### A fixed window that cannot leak
The script sets the expiry in the same atomic step as the first increment.

```redis
EVAL "local n=redis.call('INCR',KEYS[1]) if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[1]) end return n" 1 rl:login:ip9 60
EVAL "local n=redis.call('INCR',KEYS[1]) if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[1]) end return n" 1 rl:login:ip9 60
PERSIST rl:login:ip9
```

```output
(integer) 1
(integer) 2
(integer) 1
```

### A sliding window
Timestamps are passed in, so the result is repeatable. Three requests are allowed in any ten seconds, and rejected ones are not recorded.

```python
import redis

r = redis.Redis(db=9, decode_responses=True)
r.flushdb()
ALLOW = r.register_script("""
local now, window, limit = tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
if redis.call('ZCARD', KEYS[1]) >= limit then return 0 end
redis.call('ZADD', KEYS[1], now, ARGV[1])
redis.call('EXPIRE', KEYS[1], window)
return 1
""")

for second in [1, 2, 3, 4, 11, 12]:
    ok = ALLOW(keys=["rl:u1"], args=[second, 10, 3])
    print(second, "allowed" if ok else "blocked")
```

```output
1 allowed
2 allowed
3 allowed
4 blocked
11 allowed
12 allowed
```

### A session from login to logout
The data is a hash with a half hour lifetime. Logout deletes it on the server, so a copied cookie stops working.

```redis
HSET sess:9f2c uid 42 role editor
EXPIRE sess:9f2c 1800
HGET sess:9f2c uid
DEL sess:9f2c
EXISTS sess:9f2c
```

```output
(integer) 2
(integer) 1
"42"
(integer) 1
(integer) 0
```
== fail
**1. A client stays blocked forever**

Cause: `INCR` succeeded but the separate `EXPIRE` never ran, leaving a permanent counter.

Fix: do both in one script or use `SET key 0 EX 60 NX` before `INCR` inside a transaction. Find existing strays where `TTL` is -1.

**2. NOSCRIPT No matching script. Please use EVAL.**

Cause: `EVALSHA` referred to a script lost from the cache after a restart or failover.

Fix: fall back to `EVAL`; client helpers such as redis-py's registered scripts do this.

**3. Everyone is rate limited together**

Cause: the key uses the proxy's address, so all users share it.

Fix: take the client address from a trusted proxy header, or key on the account.

**4. Users are logged out at random**

Cause: session keys were evicted because they share a full instance with cache data.

Fix: give sessions their own instance with enough memory and a suitable eviction policy.
== practice
Protect a login route with a limit of five attempts per minute per account and per address. Return 429 with a `Retry-After` header taken from `TTL`. Fire twenty requests in parallel: exactly five must be accepted. Then log out and replay the old cookie, which must be refused.
== real
Limits are layered: a coarse one at the gateway and finer ones per account or endpoint. Teams decide in advance whether the limiter fails open or closed when Redis is unavailable, usually closed for login and password reset.

Sessions get both an idle timeout, refreshed on use, and an absolute maximum. A set per user listing active session ids makes "sign out everywhere" possible after a password change.
== quiz
? Why run INCR and EXPIRE in one script?
+ So a failure cannot leave a counter with no expiry
- Scripts run on a separate thread
- EXPIRE cannot be called directly
- It makes the counter persistent
= Atomic execution removes the gap between the two commands.
? What weakness does a fixed window have?
+ Bursts across the boundary can reach about twice the limit
- It needs one entry per request
- It cannot expire
- It only works with a single client
= Each window is counted separately.
? Why keep session data on the server with only an id in the cookie?
+ The server can revoke it and the client cannot edit it
- Cookies cannot hold text
- It removes the need for HTTPS
- Redis encrypts cookies automatically
= Server-side state is under your control.
? When should a new session id be issued?
+ After the user authenticates
- On every static file request
- Only when Redis restarts
- Never, to keep the cache warm
= Rotating at login defeats session fixation.
? The session instance is full and uses allkeys-lru. What can users experience?
+ Unexpected logouts
- Longer sessions
- Duplicate accounts
- Faster logins
= Eviction can remove live sessions.

@@ 10 Production monitoring and slowlog
== why
Redis usually answers in well under a millisecond, so when it does slow down, everything that depends on it slows at once, and the cause is often not obvious from the application. One large command, one oversized key, memory pressure or a fork for persistence can all look like "the site is slow".

Monitoring means having the evidence before you need it: how many commands run, how much memory is used, how often lookups miss, which commands took too long and whether clients are being rejected. The slow log in particular is a built-in record of expensive commands, kept in memory and ready to read.

Without it you are guessing, and the usual guess, restarting the server, destroys the evidence along with the cache.
== inside
The slow log records commands whose execution time exceeds `slowlog-log-slower-than`, in microseconds, 10000 by default. That time covers only execution on the server: not network transfer, not time waiting in the queue behind other commands. The log keeps the newest `slowlog-max-len` entries, 128 by default, each with an id, timestamp, duration, arguments and client details.

So a client can see high latency while the slow log is empty, because its command waited behind another or the delay is in the network. `redis-cli --latency` measures round trips, and the latency monitor, enabled with `latency-monitor-threshold`, records spikes by event, such as fork.

| Question | Where to look |
|---|---|
| Which commands are expensive | SLOWLOG GET |
| What is the hit ratio | INFO stats: keyspace_hits, keyspace_misses |
| Is memory running out | INFO memory, evicted_keys |
| Are clients refused | rejected_connections |
| Which commands dominate | INFO commandstats |
| Which keys are huge | redis-cli --bigkeys |

> **Warning:** `MONITOR` streams every command to you and can cut throughput sharply. Use it only briefly, and remember it shows data that may be sensitive.
== diagram
type: flow
title: Investigating a latency complaint
- Confirm: measure round-trip latency from the application host
- Slow log: look for long-running commands
- Command stats: find what dominates total time
- Memory: check the limit, evictions and swapping
- Persistence: compare spikes with fork and fsync activity
- Fix and watch: change one thing and compare the same measures
== examples
### Read the slow log settings
These are the defaults on a fresh server. Resetting empties the log.

```redis
CONFIG GET slowlog-log-slower-than
CONFIG GET slowlog-max-len
SLOWLOG RESET
```

```output
1) "slowlog-log-slower-than"
2) "10000"
1) "slowlog-max-len"
2) "128"
OK
```

### Capture entries on a test server
A threshold of zero logs everything, which makes the structure visible. The original setting is restored afterwards. Do not do this on production.

```python
import redis

r = redis.Redis(db=10)
r.flushdb()
previous = r.config_get("slowlog-log-slower-than")["slowlog-log-slower-than"]
r.slowlog_reset()
r.config_set("slowlog-log-slower-than", 0)
try:
    r.set("slowdemo:key", "v")
    r.strlen("slowdemo:key")
    entries = r.slowlog_get(128)
finally:
    r.config_set("slowlog-log-slower-than", previous)

for entry in reversed(entries):
    command = entry["command"].decode()
    if "slowdemo:key" in command:
        print(command)
r.delete("slowdemo:key")
```

```output
SET slowdemo:key v
STRLEN slowdemo:key
```

### Find big keys without blocking
`SCAN` walks the keyspace in small steps, so other clients keep being served between them.

```python
import redis

r = redis.Redis(db=11, decode_responses=True)
r.flushdb()
r.rpush("list:big", *range(5000))
r.rpush("list:small", 1, 2)
r.set("note", "hi")

big = []
for key in r.scan_iter(count=100):
    if r.type(key) == "list" and r.llen(key) > 1000:
        big.append((key, r.llen(key)))
print(sorted(big))
r.flushdb()
```

```output
[('list:big', 5000)]
```
== fail
**1. Latency is high but SLOWLOG GET is empty**

Cause: the delay is queueing, network, swapping or client side, none of which the slow log measures.

Fix: run `redis-cli --latency` from the client host, check pipeline sizes and connection pool waits, and enable the latency monitor.

**2. ERR max number of clients reached**

Cause: connections exceed `maxclients`, usually from a leak or a pool created per request.

Fix: reuse one pool per process, inspect with `CLIENT LIST`, and set sensible pool limits.

**3. LOADING Redis is loading the dataset in memory**

Cause: the server is still reading its persistence files after a restart.

Fix: retry with backoff and make health checks wait until loading finishes.

**4. BUSY Redis is busy running a script.**

Cause: a Lua script has run past the time threshold and blocks other commands.

Fix: `SCRIPT KILL` if it has not written anything, then make scripts small and bounded.
== practice
Create a list with a million elements on a test server and run `LRANGE key 0 -1`. Find the command in the slow log and compare its duration with the latency a second client sees during the call. You have succeeded when you can explain why the second client was delayed although its own command was trivial.
== real
Production instances export `INFO` figures to a metrics system, commonly through an exporter, and alert on memory above a set fraction of the limit, evictions, rejected connections, replication link state and failed saves. The slow log is collected periodically, since it lives in memory and wraps around.

Reviews of entries usually lead to the same remedies: replace `KEYS` with `SCAN`, page through large collections, split oversized keys and use `UNLINK` for deleting them.
== quiz
? What time does the slow log measure?
+ Execution of the command on the server
- The full round trip seen by the client
- Time the command waited in the queue
- Network transfer of the reply
= Waiting and transfer are excluded.
? The unit of slowlog-log-slower-than is
+ microseconds
- milliseconds
- seconds
- CPU cycles
= The default of 10000 means 10 milliseconds.
? Why is SCAN preferred over KEYS for finding large keys?
+ It works in small batches between other commands
- It is exact while KEYS is approximate
- It only reads expired keys
- It runs on a replica automatically
= Each call does a bounded amount of work.
? Which figures give the cache hit ratio?
+ keyspace_hits and keyspace_misses
- expired_keys and evicted_keys
- connected_clients and blocked_clients
- used_memory and maxmemory
= Hits divided by hits plus misses.
? Why is MONITOR risky on a busy server?
+ It reduces throughput and exposes command data
- It deletes the slow log
- It disables replication
- It forces a snapshot
= Every command must also be streamed to the monitoring client.

@@ 1 Data structures and key design
== why
Redis stores values as typed structures, not just strings: hashes, lists, sets, sorted sets and streams each have commands that run inside the server. Choosing the right type turns a read-modify-write in application code into one atomic command. Key names are your only schema, so a convention such as `object:id:field` decides whether you can find, expire and migrate data later. A hash also avoids re-serialising a JSON blob each time one attribute of an object changes.

```mermaid
flowchart LR
  app["app"] --> k1["user:42 (hash)"]
  app --> k2["board:weekly (sorted set)"]
```
== concepts
- **Hash** — A map of field to value under one key. `HSET` and `HINCRBY` change one field without rewriting the whole object.
- **Sorted set** — Unique members ordered by a floating-point score. It serves leaderboards, priority queues and time-ordered indexes.
- **Encoding** — The internal layout Redis picks for a value, such as `listpack` for small hashes and `hashtable` for large ones. `OBJECT ENCODING` shows it.
- **SCAN** — A cursor-based walk of the keyspace in small steps. It replaces `KEYS`, which blocks the server while it visits every key.
- **Big key** — A single key holding millions of elements or many megabytes. Reading or deleting it stalls other clients because commands execute one at a time.
== example
A user profile is stored as a hash and a weekly score board as a sorted set.

```bash
127.0.0.1:6379> HSET user:42 name "Asha" plan pro logins 1
(integer) 3
127.0.0.1:6379> HINCRBY user:42 logins 1
(integer) 2
127.0.0.1:6379> OBJECT ENCODING user:42
"listpack"
127.0.0.1:6379> ZADD board:weekly 310 asha 275 ben 402 chen
(integer) 3
127.0.0.1:6379> ZRANGE board:weekly 0 1 REV WITHSCORES
1) "chen"
2) "402"
3) "asha"
4) "310"
```

`HSET` reports the number of new fields, and `ZRANGE ... REV` returns the two highest scores first.
== fail
**1. `WRONGTYPE Operation against a key holding the wrong kind of value`.**

Two code paths use the same key name for different types, for example `SET user:42` in one service and `HSET user:42` in another. Check with `TYPE user:42`, then give each use its own prefix and delete or migrate the clashing key.

**2. Latency spikes every time a dashboard lists keys.**

The code runs `KEYS user:*`, which scans the whole keyspace in one blocking command. Iterate with `SCAN 0 MATCH user:* COUNT 500` until the cursor returns 0, or keep a set of user ids and read that instead.

**3. Deleting one old key freezes the server for a moment.**

The key is a huge list or set and `DEL` frees every element on the main thread. Find such keys with `redis-cli --bigkeys`, remove them with `UNLINK`, which reclaims memory in the background, and split the data across several keys.
== real
Teams agree on prefixes such as `cart:{userId}` and document the type and lifetime of each one. Reviews reject `KEYS` in application code, and large collections are bucketed by day or by id range before they become a problem.
== quiz
? Which type fits a leaderboard that needs the top ten at any moment?
+ Sorted set
- List
- Hash
- Set
= A sorted set keeps members ordered by score, so the top entries are a range read.
? What does `HINCRBY cart:7 sku:99 1` change?
+ Only the sku:99 field of the hash
- Every field of the hash
- The time to live of the key
= Hash commands act on individual fields atomically.
? Why is `SCAN` preferred over `KEYS` in production?
+ It does the work in small batches so other commands can run between them
- It returns keys in alphabetical order
- It only returns keys that have no expiry
= KEYS holds the command thread until the full keyspace has been examined.

@@ 2 TTL, eviction, and memory policies
== why
A cache is useful only if stale and unwanted data leaves it. Expiry removes keys when their lifetime ends; eviction removes keys when memory reaches `maxmemory`, whether or not they have expired. The policy you choose decides whether a full instance keeps serving by discarding old entries or starts rejecting writes. Set both deliberately on every instance, because defaults rarely match how an application really uses the cache.
== concepts
- **TTL** — The remaining lifetime of a key in seconds. `TTL` returns -1 for a key with no expiry and -2 for a key that does not exist.
- **maxmemory** — The memory ceiling at which eviction starts. A value of 0 means no limit on 64-bit systems.
- **noeviction** — The default policy. Writes that need memory fail with an error while reads keep working.
- **allkeys-lru and allkeys-lfu** — Evict any key, chosen by least recent use or least frequent use. Both are approximations based on sampling.
- **volatile policies** — `volatile-lru`, `volatile-lfu`, `volatile-ttl` and `volatile-random` consider only keys that have an expiry set.
== example
The instance is capped at 100 MB and told to evict the least recently used keys.

```bash
127.0.0.1:6379> CONFIG SET maxmemory 100mb
OK
127.0.0.1:6379> CONFIG SET maxmemory-policy allkeys-lru
OK
127.0.0.1:6379> SET page:/pricing "<html>..." EX 300
OK
127.0.0.1:6379> TTL page:/pricing
(integer) 300
127.0.0.1:6379> SET page:/pricing "<html>v2"
OK
127.0.0.1:6379> TTL page:/pricing
(integer) -1
```

The second `SET` removed the expiry; `SET ... KEEPTTL` would have preserved it. Run `CONFIG REWRITE` to save the two settings to redis.conf.
== fail
**1. `OOM command not allowed when used memory > 'maxmemory'`.**

The instance is full and the policy is `noeviction`, or a `volatile-` policy has no keys with an expiry to remove. For a pure cache switch to `allkeys-lru` or `allkeys-lfu`; for data that must not be lost, add memory or move it elsewhere.

**2. Cache entries never disappear and memory climbs week after week.**

Keys are written without `EX`, or later overwritten by a plain `SET` that clears the TTL. Check `INFO keyspace`, compare `keys` with `expires`, and set the lifetime in the same command that writes the value.

**3. `evicted_keys` rises quickly and the hit rate drops.**

The working set is larger than `maxmemory`, so useful keys are pushed out and immediately reloaded. Read `INFO stats` for `evicted_keys`, `keyspace_hits` and `keyspace_misses`, then raise the limit, shorten TTLs on bulky low-value entries or compress values.
== real
Cache instances usually run with an `allkeys` policy, while instances holding sessions or queues run `noeviction` with alerts on memory. Keeping those two workloads in separate instances avoids one policy having to suit both.
== quiz
? What does `TTL` return for an existing key with no expiry?
+ -1
- -2
- 0
= -2 means the key is missing; -1 means it exists and will not expire.
? With `volatile-lru` and no key carrying a TTL, what happens when memory is full?
+ Writes fail as they would under noeviction
- Redis evicts the oldest key anyway
- The server restarts
= Volatile policies have no candidates when nothing has an expiry.
? Which policy keeps frequently requested keys even if they were idle for a short while?
+ allkeys-lfu
- allkeys-random
- volatile-ttl
= LFU ranks keys by how often they are accessed, not only by the last access.

@@ 3 Pub/Sub and streams
== why
Redis offers two ways to move messages. Pub/Sub pushes each message to whoever is subscribed at that instant and keeps nothing. A stream is an append-only log stored in a key, with consumer groups that track what each worker has received and acknowledged. Picking Pub/Sub for work that must not be lost is a common and expensive mistake. Both run in the same server, so the difference lies in delivery guarantees rather than in infrastructure.

```mermaid
flowchart LR
  p["XADD"] --> s["stream orders"] --> g["group billing"] --> c1["worker-1"]
  g --> c2["worker-2"]
```
== concepts
- **Channel** — A named Pub/Sub topic. `PUBLISH` returns how many clients received the message.
- **Entry ID** — A stream identifier made of a millisecond timestamp and a sequence number, such as `1767000000000-0`. Using `*` lets the server assign it.
- **Consumer group** — A shared cursor over a stream. Each new entry goes to one consumer in the group.
- **Pending entries list** — Entries delivered but not yet acknowledged with `XACK`. `XPENDING` and `XAUTOCLAIM` work on it.
- **Trimming** — Streams grow until told otherwise. `XADD ... MAXLEN ~ 10000` caps the length approximately and cheaply.
== example
An order event is added to a stream and processed by a worker in the billing group.

```bash
127.0.0.1:6379> XGROUP CREATE orders billing $ MKSTREAM
OK
127.0.0.1:6379> XADD orders * id 1001 total 49
"1767000000000-0"
127.0.0.1:6379> XREADGROUP GROUP billing worker-1 COUNT 1 STREAMS orders >
1) 1) "orders"
   2) 1) 1) "1767000000000-0"
         2) 1) "id"
            2) "1001"
            3) "total"
            4) "49"
127.0.0.1:6379> XACK orders billing 1767000000000-0
(integer) 1
```

The `>` asks for entries never delivered to this group, and `XACK` removes the entry from the pending list without deleting it from the stream.
== fail
**1. Messages vanish whenever a subscriber restarts.**

Pub/Sub does not store messages, so anything published while the subscriber was away is gone. Use a stream with a consumer group when delivery matters, and keep Pub/Sub for disposable signals such as cache invalidation hints.

**2. `NOGROUP No such key 'orders' or consumer group 'billing'`.**

The group was never created, or the stream key was deleted and the group went with it. Run `XGROUP CREATE orders billing $ MKSTREAM` at worker startup and ignore the `BUSYGROUP` error when it already exists.

**3. Some orders are never completed after a worker crashes.**

The crashed consumer still owns them in the pending list, and reading with `>` only returns new entries. Have healthy workers call `XAUTOCLAIM orders billing worker-2 60000 0` to take over entries idle for more than 60 seconds, and make processing safe to repeat.
== real
Streams carry background jobs such as email sending and audit events in systems that already run Redis and do not need a separate broker. Operators watch `XLEN` and `XPENDING` to see backlog before users notice delays.
== quiz
? A Pub/Sub message is published with no subscribers. What happens to it?
+ It is discarded
- It waits in the channel until someone subscribes
- It is written to the append-only file for later delivery
= Pub/Sub keeps no history.
? What does `XACK` do?
+ Removes the entry from the group's pending list
- Deletes the entry from the stream
- Sends the entry to another consumer
= Deletion is a separate operation, XDEL or trimming.
? Two consumers in the same group each read with `>`. What do they get?
+ Different entries
- The same entries
- Only the first consumer receives anything
= A group distributes new entries among its members.

@@ 4 Persistence: RDB vs AOF
== why
Redis serves data from memory, so persistence decides what survives a restart. RDB writes a compact point-in-time snapshot at intervals. AOF logs every write command and replays it at startup. They trade recovery point against file size and restart time, and both can be enabled together. The right setting depends on how much recent data the application can afford to lose.
== concepts
- **RDB snapshot** — A binary `dump.rdb` produced by `BGSAVE` or by `save` rules. Writes made after the last snapshot are lost on a crash.
- **AOF** — Append-only files under `appenddirname`, made of a base file, incremental files and a manifest since Redis 7.
- **appendfsync** — How often the AOF is flushed to disk: `always`, `everysec` (default) or `no`.
- **AOF rewrite** — `BGREWRITEAOF` rebuilds the log from current data so it does not grow forever.
- **Fork** — Both background operations fork a child process. Copy-on-write means memory use can rise while writes continue.
== example
AOF is enabled on a running server that was using snapshots only.

```bash
127.0.0.1:6379> CONFIG SET appendonly yes
OK
127.0.0.1:6379> CONFIG REWRITE
OK
127.0.0.1:6379> INFO persistence
# Persistence
rdb_last_bgsave_status:ok
aof_enabled:1
aof_rewrite_in_progress:0
aof_last_bgrewrite_status:ok
aof_last_write_status:ok
$ sudo ls /var/lib/redis/appendonlydir
appendonly.aof.1.base.rdb  appendonly.aof.1.incr.aof  appendonly.aof.manifest
```

The output is trimmed to the status lines; all of them read `ok`, and the base plus incremental files show the multi-part layout.
== fail
**1. The data set is empty or old after enabling AOF by editing redis.conf and restarting.**

With `appendonly yes` set, Redis loads the AOF at startup and ignores the RDB file, and no AOF existed yet. Restore the RDB copy, start with AOF off, run `CONFIG SET appendonly yes` so the AOF is built from memory, then persist the setting.

**2. `MISCONF Redis is configured to save RDB snapshots, but it's currently not able to persist to disk`.**

The last background save failed, so writes are refused to protect you. Read the Redis log for the cause, usually a full disk or wrong ownership of the data directory, fix it and run `BGSAVE` again.

**3. Log shows `Can't save in background: fork: Cannot allocate memory`.**

The kernel refused the fork because memory overcommit is restricted. Set `vm.overcommit_memory=1` with `sysctl`, make it permanent in `/etc/sysctl.d/`, and leave free memory for copy-on-write pages.
== real
A pure cache may run with persistence off, while queues and sessions commonly use AOF with `everysec`. Operators copy snapshot files off the host on a schedule, because persistence on the same disk is not a backup.
== quiz
? With `appendfsync everysec`, roughly how much can a power failure lose?
+ About one second of writes
- Nothing at all
- Everything since the last RDB snapshot
= The log is flushed to disk once per second.
? Which file is loaded at startup when both RDB and AOF are enabled?
+ The AOF
- The RDB
- Whichever is smaller
= The AOF is normally the more complete record.
? What does `BGREWRITEAOF` achieve?
+ A smaller log that reproduces the current data set
- Deletion of expired keys from replicas
- Conversion of the log into a cluster snapshot
= The rewrite replaces long command history with the present state.

@@ 5 Replication and read replicas
== why
A replica holds a copy of a primary's data and receives its write stream. It gives you a standby for failover and extra capacity for reads that tolerate slight staleness. Replication is asynchronous: the primary answers the client before replicas have applied the write. Knowing that delay exists shapes every decision about what may safely be read from a replica.

```mermaid
flowchart LR
  w["writes"] --> p["primary"] --> r1["replica 1"]
  p --> r2["replica 2"]
```
== concepts
- **REPLICAOF** — The command and config directive that points a server at a primary. `REPLICAOF NO ONE` promotes it.
- **Full synchronisation** — The primary sends a snapshot, then the writes that arrived meanwhile.
- **Replication backlog** — A ring buffer on the primary that lets a briefly disconnected replica resume with a partial sync. Its size is `repl-backlog-size`.
- **masterauth and masteruser** — Credentials a replica uses to authenticate to a protected primary.
- **min-replicas-to-write** — Makes the primary refuse writes when too few replicas are connected with low enough lag.
== example
A second server is attached to the primary at 10.0.0.11.

```bash
10.0.0.12:6379> CONFIG SET masterauth S3cretPass
OK
10.0.0.12:6379> REPLICAOF 10.0.0.11 6379
OK
10.0.0.11:6379> INFO replication
# Replication
role:master
connected_slaves:1
slave0:ip=10.0.0.12,port=6379,state=online,offset=1204,lag=0
master_repl_offset:1204
```

`state=online` with matching offsets means the replica has caught up; the field names still use the older master and slave terms.
== fail
**1. Replica reports `master_link_status:down` and logs an authentication error.**

The primary requires a password that the replica does not send. Set `masterauth`, plus `masteruser` when an ACL user is used, on the replica and check `INFO replication` again.

**2. Writing to the replica returns `READONLY You can't write against a read only replica`.**

The application connects to the replica address for writes, often after a failover swapped roles. Send writes to the current primary, ideally discovered through Sentinel or Cluster, and leave `replica-read-only` on.

**3. The primary log repeats full resynchronisation after every short network blip.**

The backlog is too small to cover the writes made during the gap, so partial sync is impossible. Raise `repl-backlog-size` to cover peak write rate multiplied by the longest expected disconnect.
== real
Applications read their own recent writes from the primary and send reports or browsing traffic to replicas. Monitoring compares `master_repl_offset` with each replica offset and alerts when the gap keeps growing.
== quiz
? A client receives OK for a write and the primary dies at once. Is the write guaranteed on a replica?
+ No, replication is asynchronous
- Yes, always
- Only if the replica is read only
= The reply does not wait for replicas unless the client issues WAIT, which still is not a full guarantee.
? Which command turns a replica into a standalone primary?
+ REPLICAOF NO ONE
- CONFIG RESETSTAT
- SHUTDOWN NOSAVE
= It stops replication and keeps the data already received.
? What allows a reconnecting replica to avoid a full copy?
+ The missed writes are still in the replication backlog
- The replica has AOF enabled
- The primary has no expiring keys
= A partial resynchronisation replays only the missing part of the stream.

@@ 6 Redis Sentinel failover
== why
Replication alone does not promote anyone when the primary dies. Sentinel is a separate process that watches the primary, agrees with its peers that it is down, promotes a replica and tells clients the new address. Run at least three Sentinels on independent hosts so a majority survives a failure. It provides high availability for a single data set; it does not spread that data across machines.

```mermaid
flowchart TD
  s["3 sentinels"] -- monitor --> p["primary"]
  p --> r["replica"]
  c["client"] -- "ask for mymaster" --> s
```
== concepts
- **Quorum** — The number of Sentinels that must agree the primary is unreachable before it is declared objectively down.
- **Majority** — A failover also needs most Sentinels to authorise a leader, whatever the quorum is.
- **down-after-milliseconds** — How long without a valid reply before one Sentinel considers an instance down.
- **Service name** — The label such as `mymaster` that clients ask Sentinel about instead of a fixed IP.
- **Config rewrite** — Sentinel updates its own file as it discovers replicas and new primaries, so the file must be writable.
== example
Each Sentinel host gets the same monitor lines and is then queried for the current primary.

```bash
$ cat /etc/redis/sentinel.conf
port 26379
sentinel monitor mymaster 10.0.0.11 6379 2
sentinel down-after-milliseconds mymaster 5000
sentinel failover-timeout mymaster 60000
$ redis-cli -p 26379 SENTINEL get-master-addr-by-name mymaster
1) "10.0.0.11"
2) "6379"
$ redis-cli -p 26379 SENTINEL ckquorum mymaster
OK 3 usable Sentinels. Quorum and failover authorization can be reached
```

`ckquorum` confirms a failover could be carried out right now; `SENTINEL failover mymaster` can then rehearse it.
== fail
**1. Sentinel logs `+sdown` for the primary but never fails over.**

Too few Sentinels agree or can authorise: perhaps only two exist and one died with the primary. Deploy three or more on separate machines, open port 26379 between them and verify with `SENTINEL ckquorum mymaster`.

**2. After failover the application still writes to the old address.**

The client is configured with a fixed primary IP. Use a Sentinel-aware client, give it the Sentinel addresses and the service name, and let it re-resolve after connection errors.

**3. The old primary returns and its recent writes disappear.**

During the partition it kept accepting writes, then Sentinel reconfigured it as a replica and it resynchronised from the new primary. Set `min-replicas-to-write 1` and `min-replicas-max-lag 10` so an isolated primary stops accepting writes.
== real
Sentinel suits a data set that fits on one machine but must survive host loss. Teams schedule failover drills and check that applications recover without a restart.
== quiz
? With five Sentinels and quorum 2, how many are needed to authorise the failover itself?
+ 3
- 2
- 5
= Quorum only detects the failure; a majority must elect the leader.
? What should a client be configured with?
+ Sentinel addresses and the service name
- The primary IP only
- The IP of one replica
= The client asks Sentinel where the primary is now.
? Why are two Sentinels not enough?
+ Losing one leaves no majority
- Sentinel refuses to start with an even number
- They cannot share a service name
= One of two is not a majority.

@@ 7 Redis Cluster sharding
== why
Redis Cluster spreads keys across several primaries so memory and write load scale beyond one machine. The key space is divided into 16384 hash slots, each owned by one primary, with replicas taking over if it fails. Clients must follow redirects, and multi-key commands work only within one slot. Plan the key layout before migrating, because it is hard to change afterwards.

```mermaid
flowchart LR
  k["key"] --> h["CRC16 mod 16384"] --> n1["shard A: 0-5460"]
  h --> n2["shard B: 5461-10922"]
  h --> n3["shard C: 10923-16383"]
```
== concepts
- **Hash slot** — The bucket a key maps to. Moving slots between nodes is how a cluster is resharded.
- **Hash tag** — When a key contains `{...}`, only the text inside is hashed, so related keys share a slot.
- **MOVED** — A redirect saying a slot permanently belongs to another node. Cluster-aware clients update their map.
- **ASK** — A temporary redirect used while a slot is migrating.
- **Cluster bus** — Node-to-node gossip on the data port plus 10000 by default, which firewalls must allow.
== example
Six instances with `cluster-enabled yes` are formed into three primaries and three replicas.

```bash
$ redis-cli --cluster create 10.0.0.1:6379 10.0.0.2:6379 10.0.0.3:6379 10.0.0.4:6379 10.0.0.5:6379 10.0.0.6:6379 --cluster-replicas 1
[OK] All nodes agree about slots configuration.
[OK] All 16384 slots covered.
$ redis-cli -c -h 10.0.0.1
10.0.0.1:6379> SET foo bar
-> Redirected to slot [12182] located at 10.0.0.3:6379
OK
10.0.0.3:6379> CLUSTER KEYSLOT {user:42}:cart
(integer) 15880
10.0.0.3:6379> CLUSTER KEYSLOT {user:42}:profile
(integer) 15880
```

The `-c` flag follows redirects, and the matching slot numbers show the hash tag keeping both keys together.
== fail
**1. `CROSSSLOT Keys in request don't hash to the same slot`.**

A multi-key command or transaction names keys that live in different slots. Give keys that must be used together a common hash tag such as `{user:42}`, or issue separate commands.

**2. `CLUSTERDOWN The cluster is down`.**

A primary failed without a usable replica, leaving slots uncovered. Run `redis-cli --cluster check 10.0.0.1:6379`, bring the node back or repair coverage, and keep one replica per primary.

**3. Nodes stay in handshake and cluster creation hangs on `Waiting for the cluster to join`.**

The cluster bus port is blocked. Allow TCP 16379 between all nodes, as well as 6379, and in NAT or container setups set the `cluster-announce-ip` options so nodes advertise reachable addresses.
== real
Cluster is adopted when one primary can no longer hold the data or absorb the writes. Teams review key design first, since hot keys and oversized hash tags put load on a single shard however many nodes exist.
== quiz
? How many hash slots does Redis Cluster have?
+ 16384
- 1024
- 65536
= Every key maps to one of 16384 slots.
? Which pair of keys is guaranteed to share a slot?
+ {order:9}:items and {order:9}:total
- order:9:items and order:9:total
- order{9} and order{10}
= Identical text inside the braces hashes to the same slot.
? What does a MOVED reply tell the client?
+ Send this slot's requests to the named node from now on
- Retry the command on the same node later
- The key has expired
= MOVED is a permanent change in slot ownership.

@@ 8 Caching patterns for web apps
== why
A cache pattern defines who loads data, when it is refreshed and what happens on a write. The usual choice is cache-aside: read Redis, fall back to the database on a miss and store the result with a TTL. The hard parts are invalidation and protecting the database when many requests miss at once. Measure the hit ratio, since a cache that rarely hits only adds a network round trip and another thing to fail.

```mermaid
flowchart LR
  r["request"] --> c{"in Redis?"}
  c -- yes --> out["respond"]
  c -- no --> db["query database"] --> set["SET with TTL"] --> out
```
== concepts
- **Cache-aside** — The application populates the cache on a miss and deletes the entry after changing the database.
- **Write-through** — Every write updates the database and the cache together, trading write cost for warm reads.
- **Stampede** — Many simultaneous misses for one popular key all query the database.
- **TTL jitter** — A random addition to lifetimes so keys created together do not expire together.
- **Negative caching** — Storing a short-lived marker for "not found" so repeated lookups for missing records stay off the database.
== example
The first request misses, takes a short lock, rebuilds the entry, and later requests hit.

```bash
127.0.0.1:6379> GET product:88
(nil)
127.0.0.1:6379> SET lock:product:88 req-7f3 NX EX 10
OK
127.0.0.1:6379> SET product:88 '{"name":"Desk","price":149}' EX 327
OK
127.0.0.1:6379> GET product:88
"{\"name\":\"Desk\",\"price\":149}"
127.0.0.1:6379> DEL product:88
(integer) 1
```

`NX` lets only one request rebuild, 327 is a 300-second lifetime plus jitter, and `DEL` is what the application runs after updating the price.
== fail
**1. Users see the old price long after an update.**

The write path changes the database but leaves the cached copy, or a background job edits rows without invalidating. Delete the key after the database commit in every write path and keep a TTL as the backstop.

**2. Database load spikes sharply at regular intervals.**

A popular key, or a batch loaded at the same moment, expires and all requests miss together. Add jitter, allow one rebuilder with `SET NX EX`, and have the others wait briefly or serve the previous value.

**3. The site goes down when Redis is restarted.**

The code treats a cache error as a request error, or the database cannot take uncached traffic. Set short client timeouts, fall through to the database on failure, limit concurrent rebuilds and warm the hottest keys after a restart.
== real
Product pages, permission lookups and expensive aggregates are typical candidates. Teams track hit ratio from `keyspace_hits` and `keyspace_misses` per instance and remove caches that rarely hit.
== quiz
? In cache-aside, what should happen after the database row changes?
+ Delete the cached key
- Wait for eviction
- Restart Redis
= The next read reloads the new value.
? Why add random jitter to TTLs?
+ To stop many keys expiring at the same moment
- To compress the stored values
- To make reads strongly consistent
= Spreading expiry spreads the reload work.
? What does `SET lock:x v NX EX 10` do if the lock already exists?
+ Returns nil and changes nothing
- Overwrites the lock
- Extends the old lock by ten seconds
= NX sets the key only when it is absent.

@@ 9 Rate limiting and session stores
== why
Because Redis increments atomically and expires keys itself, it is a natural shared counter for request limits and a shared store for login sessions. Every application server sees the same state, so a user is limited and stays logged in no matter which server handles the request. Getting the expiry wrong either locks legitimate users out or leaves old sessions usable for too long.
== concepts
- **Fixed window** — One counter per client per time window. It is cheap but allows a burst across the window boundary.
- **Sliding window** — Timestamps kept in a sorted set, trimmed and counted on each request for a smoother limit.
- **Atomicity** — A Lua script or `MULTI`/`EXEC` runs several steps without other clients interleaving.
- **Session key** — A long random token mapped to user data, sent to the browser in a cookie.
- **Sliding expiry** — Calling `EXPIRE` on each authenticated request so only idle sessions end.
== example
A script limits an address to 100 requests a minute and a session is stored for 30 minutes.

```bash
127.0.0.1:6379> EVAL "local n=redis.call('INCR',KEYS[1]) if n==1 then redis.call('EXPIRE',KEYS[1],ARGV[1]) end return n" 1 rate:203.0.113.7 60
(integer) 1
127.0.0.1:6379> TTL rate:203.0.113.7
(integer) 60
127.0.0.1:6379> HSET sess:9f2c1e user 42 role admin
(integer) 2
127.0.0.1:6379> EXPIRE sess:9f2c1e 1800
(integer) 1
127.0.0.1:6379> DEL sess:9f2c1e
(integer) 1
```

The application rejects the request with HTTP 429 when the returned count exceeds 100, and `DEL` is the logout.
== fail
**1. One client stays blocked forever.**

The code ran `INCR` and then `EXPIRE` separately and crashed between them, leaving a counter with no TTL. Put both in one Lua script as above, or use `EXPIRE key 60 NX` inside a transaction.

**2. All users are limited together.**

The limiter keys on the address it sees, which is the load balancer. Take the client address from a forwarded header set by your own proxy, ignoring values supplied by the client, or key on the authenticated user.

**3. Users are logged out at random during busy periods.**

Sessions share an instance with a cache running an `allkeys` policy and are being evicted. Give sessions their own instance with `noeviction`, enough memory and persistence.
== real
API gateways keep per-key quotas in Redis and return the remaining allowance in response headers. Web applications store sessions there so deployments and autoscaling do not sign anyone out.
== quiz
? What weakness does a fixed window counter have?
+ A burst straddling two windows can reach twice the limit
- It cannot expire
- It needs a separate database
= Each window counts independently.
? Why wrap INCR and EXPIRE in a script?
+ So both happen or the key is never left without a lifetime by a client crash
- So the counter is replicated synchronously
- So the key moves to another slot
= The script executes on the server as one unit.
? How is a session revoked immediately?
+ Delete its key
- Shorten the browser cache
- Change the eviction policy
= Without the server-side entry the token is worthless.

@@ 10 Production monitoring and slowlog
== why
Redis executes commands on one main thread, so a single slow command delays everyone. The slow log records commands that exceeded a time threshold, and `INFO` exposes memory, clients, hit rate and replication state. Together they separate a bad command from a network or memory problem. Capture this evidence during the incident, before a restart clears it from memory.
== concepts
- **slowlog-log-slower-than** — Threshold in microseconds; the default 10000 is 10 ms.
- **SLOWLOG entry** — An id, Unix timestamp, execution time in microseconds, the arguments, and the client address and name. Network time is not included.
- **Latency monitor** — Enabled with `latency-monitor-threshold`; records spikes such as fork or expiry cycles.
- **Fragmentation ratio** — Resident memory divided by used memory, reported as `mem_fragmentation_ratio`.
- **blocked_clients and connected_clients** — Counters that reveal connection leaks or workers stuck on blocking reads.
== example
An operator investigates a latency alert.

```bash
127.0.0.1:6379> CONFIG SET slowlog-log-slower-than 5000
OK
127.0.0.1:6379> SLOWLOG GET 1
1) 1) (integer) 14
   2) (integer) 1767000000
   3) (integer) 48211
   4) 1) "KEYS"
      2) "session:*"
   5) "10.0.0.31:51544"
   6) "report-job"
$ redis-cli --latency
min: 0, max: 51, avg: 0.42 (1873 samples)
```

The third field shows 48 ms spent executing `KEYS`, issued by a client named `report-job`, which matches the latency maximum.
== fail
**1. Clients time out but the slow log is empty.**

The delay is outside command execution: network, host swapping or fork pauses. Compare `redis-cli --latency` from the application host and the server host, check `latest_fork_usec` in `INFO stats` and make sure Redis memory is not swapped.

**2. `ERR max number of clients reached`.**

Connections are opened per request and never closed, or `maxclients` is too low for the fleet. Inspect `CLIENT LIST` for many idle connections from one host, use a connection pool and set a sensible `timeout`.

**3. Host memory is far above `used_memory`.**

Fragmentation after heavy churn keeps freed pages resident. If `mem_fragmentation_ratio` stays well above 1.5 on a large instance, enable `activedefrag yes` where the build supports it, or fail over to a freshly synced replica.
== real
An exporter scrapes `INFO` into Prometheus with alerts on memory, evictions, replication lag and rejected connections. The slow log is reviewed after releases to catch new expensive commands early.
== quiz
? In what unit is `slowlog-log-slower-than` expressed?
+ Microseconds
- Milliseconds
- Seconds
= The default of 10000 means ten milliseconds.
? Does a slow log duration include time spent sending the reply over a slow network?
+ No, only command execution
- Yes, the full round trip
- Only for Pub/Sub commands
= Network and queueing time are excluded.
? Which command shows who is connected and how long each has been idle?
+ CLIENT LIST
- MEMORY PURGE
- DBSIZE
= Each line reports the address, name, age and idle time.

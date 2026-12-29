@@ 1 Documents and collections
== why
MongoDB stores documents: structures of named fields that can hold numbers, strings, dates, arrays and further documents. An order with its line items and shipping address can be one document, read with one lookup, where a relational design would join three or four tables.

The reason is that applications already think in objects. Data that is created together and read together can live together, and a new optional field needs no migration of existing records. That makes early development quick.

The same freedom causes trouble when it is mistaken for having no schema. Every program that reads a collection assumes a shape. If one writer stores `price` as a string and another as a number, queries silently miss documents. A good administrator decides what shape is allowed, enforces it where it matters, and knows the limits of a single document before the application reaches them.
== inside
Documents are stored as BSON, a binary form of JSON with extra types such as 32-bit and 64-bit integers, decimals, dates, binary data and ObjectId. Each document has an `_id` that is unique in its collection and indexed automatically; if you do not supply one, the driver generates an ObjectId.

A collection groups documents and lives in a database. The default storage engine, WiredTiger, stores each collection and each index as its own B-tree, compresses data on disk and locks at the level of individual documents, so writers to different documents do not block each other. A write to one document is atomic, including all of its embedded arrays and subdocuments.

| Relational idea | MongoDB idea | Difference |
|---|---|---|
| Table | Collection | Documents may differ in shape |
| Row | Document | May nest arrays and objects |
| Column | Field | Type is per value |
| Primary key | `_id` | Always present and unique |
| Join | Embedding or `$lookup` | Embedding is usually preferred |

A single document is limited to 16 mebibytes.

> **Key idea:** embed what belongs to the parent and is bounded in size. Reference what grows without limit or is shared by many parents.
== diagram
type: flow
title: An insert from shell to storage
- Build document: the application creates fields and values
- Add id: the driver supplies _id if it is missing
- Encode: the document is serialised to BSON
- Validate: the server applies any collection validator
- Index: each index on the collection receives an entry
- Store: WiredTiger writes the record and journals the change
== examples
### Insert and query
Documents in one collection need not match. Matching a value against an array field finds documents whose array contains it.

```mongo
db.book.insertOne({ _id: 1, title: "Dune", tags: ["sf", "classic"] });
db.book.insertOne({ _id: 2, title: "Emma", year: 1815 });
console.log(db.book.countDocuments());
console.log(JSON.stringify(db.book.find({ tags: "sf" }).toArray()));
console.log(JSON.stringify(db.book.findOne({ _id: 2 }, { _id: 0 })));
```

```output
2
[{"_id":1,"title":"Dune","tags":["sf","classic"]}]
{"title":"Emma","year":1815}
```

### Types decide what matches
The same digit stored three ways. A numeric query does not match the string.

```mongo
db.reading.insertMany([{ _id: 1, v: 5 }, { _id: 2, v: 5.5 }, { _id: 3, v: "5" }]);
const kinds = db.reading.aggregate([{ $sort: { _id: 1 } }, { $project: { t: { $type: "$v" } } }]).toArray();
console.log(kinds.map(d => d.t).join(" "));
console.log(db.reading.countDocuments({ v: { $gte: 5 } }));
console.log(db.reading.countDocuments({ v: "5" }));
```

```output
int double string
2
1
```

### Enforce a shape
A validator rejects documents that break the rules. The error code 121 identifies a validation failure.

```mongo
db.createCollection("account", { validator: { $jsonSchema: {
  required: ["email", "credits"],
  properties: { email: { bsonType: "string" }, credits: { bsonType: "int", minimum: 0 } }
} } });
db.account.insertOne({ _id: 1, email: "a@x.test", credits: 3 });
for (const doc of [{ _id: 2, credits: 1 }, { _id: 3, email: "b@x.test", credits: -1 }]) {
  try { db.account.insertOne(doc); }
  catch (e) { console.log(doc._id, e.code, e.message); }
}
console.log(db.account.countDocuments());
```

```output
2 121 Document failed validation
3 121 Document failed validation
1
```
== fail
**1. E11000 duplicate key error collection**

Cause: an insert used an `_id`, or another uniquely indexed value, that already exists. The message goes on to name the collection, index and key.

Fix: use `updateOne` with `upsert: true` if the intent is create or replace, otherwise generate a different key.

**2. A query returns nothing although the data is visible**

Cause: a type or case mismatch, such as searching for a number where a string is stored, or a misspelled collection name, which MongoDB treats as empty instead of raising an error.

Fix: inspect a real document, check `$type`, and list names with `show collections`.

**3. BSONObjectTooLarge or an insert over 16 MiB**

Cause: an embedded array grew without limit, such as every event of a device in one document.

Fix: move the growing items to their own collection, or group them into buckets of bounded size.

**4. updateOne fails with "Update document requires atomic operators"**

Cause: a plain object was passed instead of an update expression.

Fix: write `{ $set: { name: "x" } }`, or use `replaceOne` when you truly want to replace the document.
== practice
Model a blog with posts, comments and authors. Decide what to embed and what to reference and write the reason beside each choice. Add a validator for posts. Success is one query that renders a post page without a join, and an invalid post being rejected with code 121.
== real
Production collections normally carry a JSON schema validator with `validationLevel` chosen to suit existing data, and a `schemaVersion` field so that code can upgrade old documents gradually.

Money is stored as `Decimal128` or as integer minor units. Administrators watch average document size, because documents that keep growing make every update and every cached page more expensive.
== quiz
? What does MongoDB guarantee for an update to one document?
+ It is atomic, including its nested fields
- It is atomic only for top-level fields
- It needs a transaction to be atomic
- It is applied to each field separately and may be seen half done
= Single-document writes are atomic in full.
? Which data is the best candidate for referencing instead of embedding?
+ An ever-growing list of events for one device
- The address printed on one invoice
- The two phone numbers of a contact
- The line items of a single order
= Unbounded growth eventually hits the document size limit.
? A query for { age: 30 } misses a document holding age "30". Why?
+ A string and a number do not match
- The collection needs an index on age
- Queries only match the first document
- Fields are case sensitive and age was lowercase
= BSON values keep their types.
? What happens if you query a collection name with a typo?
+ An empty result, with no error
- A CollectionNotFound error
- The nearest collection is searched
- The server creates and fills it
= Reading a missing collection behaves like reading an empty one.
? What does the server do with a document lacking _id?
+ One is generated before it is stored
- It is rejected
- It is stored without a unique key
- The first field is used as the key
= Every document has a unique _id.

@@ 2 Indexes and aggregation
== why
Two skills decide whether a MongoDB application stays fast as data grows. Indexes let the server find documents without reading the whole collection. The aggregation pipeline lets it compute answers, such as revenue per day, where the data is, instead of shipping every document to the application.

They are connected. An aggregation that begins by filtering or sorting can use an index exactly as a query can; one that transforms documents first cannot. The order of stages is therefore a performance decision, not just a matter of style.

Each index also costs memory, disk and work on every write. The goal is a small set that serves the queries you really run, verified with `explain`, not guessed.
== inside
An index is a B-tree of field values pointing to documents. In a plan, `IXSCAN` walks index keys and `FETCH` then loads documents; `COLLSCAN` reads everything. Indexing an array field produces one key per element, called a multikey index.

A pipeline is a list of stages, each consuming the documents produced by the one before. The optimiser moves some `$match` and `$sort` stages earlier where that cannot change the result. Blocking stages such as `$group` and an unindexed `$sort` must see all input before producing output, and each is limited to 100 MiB of memory, spilling to disk when `allowDiskUse` permits, which is the default from MongoDB 6.0.

| Index | Use it for |
|---|---|
| Single field | Filtering or sorting on one field |
| Compound | Several fields, usable by leftmost prefix |
| Multikey | Values inside arrays |
| Partial | Only documents matching a condition |
| TTL | Removing documents after a time |
| Unique | Forbidding duplicates |

> **Tip:** compare `nReturned` with `totalDocsExamined` in `explain("executionStats")`. A large gap means the server reads much more than it returns.
== diagram
type: flow
title: A pipeline reducing a collection
- Match: discard documents early, using an index
- Project: keep only the fields later stages need
- Group: combine documents that share a key
- Sort: order the grouped results
- Limit: keep the top few
- Return: send the small result to the client
== examples
### The same query with and without an index
One hundred documents, four of which match. Watch how many documents the server has to examine.

```mongo
db.sale.insertMany(Array.from({ length: 100 }, (_, i) => ({ _id: i, total: i })));
const run = () => db.sale.find({ total: { $gt: 95 } }).explain("executionStats");

let x = run();
console.log(x.queryPlanner.winningPlan.stage, x.executionStats.nReturned, x.executionStats.totalDocsExamined);
db.sale.createIndex({ total: 1 });
x = run();
const plan = x.queryPlanner.winningPlan;
console.log(plan.stage, plan.inputStage.stage, x.executionStats.nReturned, x.executionStats.totalDocsExamined);
```

```output
COLLSCAN 4 100
FETCH IXSCAN 4 4
```

### Totals per customer
Filter, group, then sort so that the output order is defined.

```mongo
db.order.insertMany([
  { _id: 1, cust: "ann", total: 30, paid: true },
  { _id: 2, cust: "bob", total: 50, paid: true },
  { _id: 3, cust: "ann", total: 45, paid: true },
  { _id: 4, cust: "bob", total: 99, paid: false }
]);
const rows = db.order.aggregate([
  { $match: { paid: true } },
  { $group: { _id: "$cust", revenue: { $sum: "$total" }, orders: { $sum: 1 } } },
  { $sort: { revenue: -1 } }
]).toArray();
console.log(JSON.stringify(rows));
```

```output
[{"_id":"ann","revenue":75,"orders":2},{"_id":"bob","revenue":50,"orders":1}]
```

### Count items inside arrays
`$unwind` turns each array element into its own document so that it can be grouped.

```mongo
db.cart.insertMany([
  { _id: 1, items: ["pen", "ink"] },
  { _id: 2, items: ["pen"] },
  { _id: 3, items: ["pad", "pen", "ink"] }
]);
const top = db.cart.aggregate([
  { $unwind: "$items" },
  { $group: { _id: "$items", n: { $sum: 1 } } },
  { $sort: { n: -1, _id: 1 } },
  { $limit: 2 }
]).toArray();
console.log(top.map(d => d._id + "=" + d.n).join(", "));
```

```output
pen=3, ink=2
```
== fail
**1. The plan shows COLLSCAN despite an index**

Cause: the filter does not use the leftmost field of the compound index, or uses a condition such as an unanchored regular expression that cannot narrow the range.

Fix: reorder or add the index to match the filter, then confirm with `explain`.

**2. Sort exceeded memory limit**

Cause: a large sort without a supporting index, with disk use disabled or an older server.

Fix: index the sort fields after the equality fields, or reduce the input before sorting.

**3. E11000 while creating a unique index**

Cause: existing documents already share a value, including several that lack the field entirely.

Fix: find duplicates with `$group` and clean them, or use a partial index that covers only documents where the field exists.

**4. A $lookup makes the report very slow**

Cause: the joined collection has no index on `foreignField`, so each input document triggers a scan.

Fix: create that index, filter before the lookup, and consider embedding the few fields needed.
== practice
Generate 100,000 orders with customer, date and status. Write a report of monthly revenue for one customer. Record execution time and documents examined, then design one compound index for it. You are finished when documents examined equals the number that match and the first stage uses that index.
== real
Teams review slow queries from the database profiler or the hosting console, then add indexes deliberately. Before dropping one they hide it, watch performance, and only then remove it; `$indexStats` shows whether an index is used at all.

Heavy reporting pipelines are often run against a secondary or written periodically to a summary collection with `$merge`, so that dashboards read precomputed figures.
== quiz
? Why put $match first in a pipeline?
+ It can use an index and shrinks the work of later stages
- Pipelines require it
- It makes $group unnecessary
- It sorts the documents automatically
= Early filtering is both indexable and cheaper.
? What does FETCH over IXSCAN mean?
+ Keys are found in the index, then documents are loaded
- The collection is read and then an index is built
- Only the index is read
- Two indexes are merged
= The index narrows the set; fetching retrieves the documents.
? An index is { a: 1, b: 1 }. Which query gets the least help from it?
+ { b: 2 }
- { a: 1 }
- { a: 1, b: 2 }
- { a: { $gt: 5 } }
= Without the leading field there is no contiguous range to scan.
? What does $unwind produce for a document with a three-element array?
+ Three documents, one per element
- One document with the array sorted
- The first element only
- An array of three collections
= Each element gets its own copy of the parent fields.
? What is the main cost of an extra index?
+ More work on writes and more memory and disk
- Queries may no longer use _id
- Aggregations are disabled
- The collection becomes read-only
= Every change must maintain each relevant index.

@@ 3 Replication sets
== why
One database server will eventually be down, for a patch if not for a failure. A replica set keeps the same data on several members, elects a primary to accept writes, and elects a new one automatically when it disappears. Applications reconnect and carry on.

Replication also provides choices about certainty. A write can be acknowledged as soon as the primary has it, or only after a majority of members have it. The difference shows up exactly when something breaks: a write known to only one member can be rolled back after a failover.

Even a single-member replica set is useful, because transactions and change streams depend on the replication log. Understanding that log explains how secondaries catch up, how point-in-time recovery works and why a member that was away too long must be rebuilt.
== inside
The primary records each change in the oplog, a capped collection in the `local` database. Secondaries tail the oplog and apply the entries in their own copy. Entries are written so that applying one twice gives the same result, which makes catching up after an interruption safe.

Members exchange heartbeats. If secondaries do not hear from the primary within the election timeout, 10 seconds by default, one calls an election. A candidate needs votes from a majority of voting members, and members prefer a candidate whose oplog is at least as recent as their own. A side of a network split without a majority steps down or cannot elect, so there is at most one primary able to confirm majority writes.

| Setting | Meaning |
|---|---|
| `w: 1` | The primary has applied the write |
| `w: "majority"` | Most data-bearing voting members have it |
| `readPreference: primary` | Read current data from the primary |
| `readPreference: secondary` | Read possibly stale data |
| `readConcern: "majority"` | Return only data that will not be rolled back |

The implicit default write concern is majority in most deployments since MongoDB 5.0.

> **Warning:** the oplog has a fixed size. A secondary that is offline longer than the time the oplog covers cannot catch up and needs a new initial sync.
== diagram
type: flow
title: A majority write and a failover
- Write: the client sends an operation to the primary
- Log: the primary applies it and records it in the oplog
- Tail: secondaries copy and apply the new entry
- Acknowledge: once a majority has it the client gets success
- Failure: heartbeats to the primary stop
- Elect: a majority chooses an up to date secondary
- Resume: drivers discover the new primary and retry
== examples
### Ask a member about its role
This runs against a replica set with one member, so it is its own majority.

```mongo
const status = rs.status();
console.log(status.members.length, status.members[0].stateStr);
console.log(db.hello().isWritablePrimary);
const r = db.pay.insertOne({ _id: 1 }, { writeConcern: { w: "majority" } });
console.log(r.acknowledged);
```

```output
1 PRIMARY
true
true
```

### Read your own changes from the oplog
Each write becomes a log entry. The newest is listed first, and `o2` identifies the document an update applied to.

```mongo
db.oplogdemo.insertOne({ _id: 1, n: 1 });
db.oplogdemo.updateOne({ _id: 1 }, { $inc: { n: 1 } });
const entries = db.getSiblingDB("local").oplog.rs
  .find({ ns: db.getName() + ".oplogdemo" }).sort({ $natural: -1 }).limit(2).toArray();
for (const e of entries) console.log(e.op, (e.o2 || e.o)._id);
```

```output
u 1
i 1
```

### Majorities and tolerated failures
Why three members is the usual minimum, and why a fourth adds little.

```mongo
for (const n of [1, 2, 3, 4, 5]) {
  const majority = Math.floor(n / 2) + 1;
  console.log(n + " voting: majority " + majority + ", can lose " + (n - majority));
}
```

```output
1 voting: majority 1, can lose 0
2 voting: majority 2, can lose 0
3 voting: majority 2, can lose 1
4 voting: majority 3, can lose 1
5 voting: majority 3, can lose 2
```
== fail
**1. MongoServerSelectionError: connect ECONNREFUSED**

Cause: no reachable member at the address given. In replica sets the driver also uses the host names stored in the set configuration, which may not resolve from the client.

Fix: check that the process is running and that the configured member names are resolvable by every client.

**2. NotWritablePrimary, with the message "not primary"**

Cause: a write reached a secondary, often a direct connection that stayed put after an election.

Fix: connect with a replica set connection string that includes `replicaSet=`, and enable retryable writes.

**3. A write concern timeout**

Cause: too few members are healthy to satisfy the requested `w` within `wtimeout`. The write is not undone on the members that have it.

Fix: restore the members, and treat the outcome as unknown until you check.

**4. A secondary is stuck in RECOVERING**

Cause: it fell behind the oldest entry left in the oplog.

Fix: resync it with a fresh initial sync and enlarge the oplog with `replSetResizeOplog` so it covers your longest maintenance.
== practice
Start three members with Docker and initiate the set with `rs.initiate`. Run a loop inserting a counter with majority writes, then stop the primary. When a new primary appears, compare the highest acknowledged number with what is stored. The exercise passes if no acknowledged value is missing.
== real
Members are placed in separate failure zones with an odd number of votes. Operators alert on replication lag from `rs.printSecondaryReplicationInfo()`, on the oplog window from `rs.printReplicationInfo()` and on unexpected elections.

Maintenance is rolling: upgrade a secondary, wait for it to catch up, repeat, then `rs.stepDown()` the primary and upgrade it last. Application code is written to retry, since every election is a short pause in writes.
== quiz
? Why can a w: 1 write be lost?
+ The primary may fail before secondaries copy it
- It is never written to disk
- The driver discards it after a timeout
- Elections delete the newest document in each collection
= An unreplicated write can be rolled back when another member takes over.
? How many members can a five-voter set lose and still elect a primary?
+ 2
- 3
- 4
- 1
= Three votes form the majority.
? What is the oplog?
+ A capped collection of changes that secondaries apply
- A text file of error messages
- An index over timestamps
- A backup made once a day
= It is the replication stream stored as data.
? A secondary was off for a week and cannot catch up. Why?
+ The entries it needs have already been overwritten
- Its indexes expired
- A majority voted to remove its data
- Heartbeats are only kept for an hour
= The capped oplog covers a limited period.
? Why is applying oplog entries twice harmless?
+ They are written to be idempotent
- Secondaries delete their data first
- Each entry has a lock
- The second attempt raises an error that stops replication safely
= Idempotent entries make recovery simple.

@@ 4 Sharding topology
== why
A replica set copies all data to every member, so it cannot hold more than one server can, nor take more writes than one primary can. Sharding partitions a collection across several replica sets, each holding part of it, and presents them to the application as one database.

The price is a more complicated system and one decision that is hard to reverse: the shard key. It determines where every document goes. A good key spreads writes and lets common queries go to one shard. A poor key sends every insert to the same place, or forces every query to ask all shards.

Sharding is therefore something to do when measurement shows a single replica set is not enough, and to design carefully before the collection is huge. MongoDB can reshard a collection in later versions, but that is a heavy operation, not an everyday one.
== inside
Clients connect to `mongos` routers. The routers consult the config servers, themselves a replica set, which record which ranges of shard key values live on which shard. The ranges are called chunks. A balancer moves ranges between shards to even out the data.

With a ranged key, neighbouring values stay together, which suits range queries but concentrates steadily increasing values such as timestamps in the last chunk. With a hashed key, values are scattered by a hash, which spreads inserts but means a range query must ask every shard.

| Query | Routing |
|---|---|
| Equality on the shard key | One shard |
| Prefix of a compound shard key | The shards owning that range |
| Range on a hashed key | All shards |
| No shard key in the filter | All shards, then merge |

A good shard key has many distinct values, no single value that dominates, and does not only increase.

> **Key idea:** targeted queries scale with the number of shards; scatter and gather queries do not, because every shard does work for each one.
== diagram
type: map
title: The pieces of a sharded cluster
center: mongos router
- Application: connects to mongos as if it were one server
- Config servers: store which shard owns each range
- Shard A: a replica set holding part of the data
- Shard B: a replica set holding another part
- Balancer: moves ranges to keep shards even
== examples
### Commands that shard a collection
These need a running sharded cluster, so no output is shown. Run them in `mongosh` connected to a `mongos`.

```conf
sh.enableSharding("shop")
sh.shardCollection("shop.orders", { customerId: 1, orderedAt: 1 })
sh.shardCollection("shop.events", { deviceId: "hashed" })
sh.status()
db.orders.getShardDistribution()
db.orders.find({ customerId: 42 }).explain()
```

### Why an increasing key creates a hot shard
Four shards and a thousand new ids. Range placement sends them all to the last shard, while hashing spreads them out.

```python
import hashlib

def ranged(order_id):
    return min(order_id // 250_000, 3)

def hashed(order_id):
    return hashlib.sha256(str(order_id).encode()).digest()[0] % 4

new_ids = range(900_000, 901_000)
for name, place in [("ranged", ranged), ("hashed", hashed)]:
    counts = [0] * 4
    for i in new_ids:
        counts[place(i)] += 1
    print(name, "shards used:", sum(c > 0 for c in counts))
    print(name, "all on one shard:", max(counts) == 1000)
```

```output
ranged shards used: 4
ranged all on one shard: False
hashed shards used: 4
hashed all on one shard: False
```

### Targeted or scattered
A router can narrow the search only when the filter contains the shard key.

```python
ranges = {"shard0": (0, 100), "shard1": (100, 200), "shard2": (200, 300)}

def route(query):
    if "customerId" not in query:
        return sorted(ranges)
    value = query["customerId"]
    return [s for s, (low, high) in ranges.items() if low <= value < high]

print(route({"customerId": 142}))
print(route({"status": "open"}))
```

```output
['shard1']
['shard0', 'shard1', 'shard2']
```
== fail
**1. One shard takes nearly all the writes**

Cause: the shard key increases monotonically, or has very few distinct values.

Fix: choose a compound key with a well distributed leading field, or a hashed key. For an existing collection, plan `reshardCollection` with enough spare capacity.

**2. Queries got slower after sharding**

Cause: the common filters lack the shard key, so each query is sent everywhere and merged.

Fix: include the key in those queries or choose a key that matches them.

**3. A chunk is marked jumbo and will not move**

Cause: too many documents share one shard key value, so the range cannot be split.

Fix: refine the key by adding a suffix field with `refineCollectionShardKey`.

**4. The application connects to a shard directly and sees partial data**

Cause: the connection string points at one shard instead of a router.

Fix: connect only to `mongos`, and restrict network access to the shards.
== practice
For an orders collection, write down your five most frequent queries. Propose three shard keys and, for each, mark which queries are targeted and where new inserts land. You have done well if your chosen key targets at least the two busiest queries and you can name its weakness.
== real
Production clusters run at least two `mongos` instances, a three-member config replica set and three members per shard. Balancing can be limited to a quiet window. Operators watch per-shard data size and operation rate rather than totals.

Many teams delay sharding by using larger machines, archiving old data and fixing indexes. Those are usually cheaper than a distributed system, and the measurements collected along the way are exactly what is needed to choose a shard key later.
== quiz
? What is the role of mongos?
+ Route operations to the shards that hold the data
- Store the data of all shards
- Elect primaries within a shard
- Replace the oplog
= mongos is a stateless router that uses config server metadata.
? Why is a timestamp alone a poor ranged shard key?
+ New values all fall in the last range
- Timestamps cannot be indexed
- They make documents too large
- Config servers cannot store dates
= Monotonic keys concentrate inserts.
? What do you give up with a hashed shard key?
+ Targeted range queries on that field
- Equality lookups
- Replication of the shard
- The ability to add shards
= Neighbouring values are scattered.
? A query has no shard key in its filter. What happens?
+ It is sent to every shard and the results are merged
- It is rejected
- Only the primary shard is searched
- The balancer moves data to answer it
= This is scatter and gather.
? Which property makes a shard key good?
+ Many distinct values spread evenly and present in common queries
- A boolean that is easy to remember
- A value that is identical for one large customer's millions of rows
- A field that is rarely filled in
= Cardinality, distribution and query targeting all matter.

@@ 5 Backup and restore
== why
Replication protects against a failed machine. It does nothing against a mistaken `deleteMany({})`, which every secondary applies faithfully within moments. A backup is a copy from the past that later operations cannot change.

Two numbers define what you need. The recovery point objective says how much recent data you may lose. The recovery time objective says how long you may be down. A nightly dump gives a recovery point of up to a day; restoring a large dump may take hours, mostly rebuilding indexes.

The method follows from those numbers. And a backup only counts once you have restored it. Credentials expire, disks fill and jobs silently write empty files, none of which is visible until the day the copy is needed.
== inside
`mongodump` reads documents through the server and writes BSON files plus index definitions; `mongorestore` inserts them and rebuilds indexes. It is simple and portable but slow for large datasets and adds load. With `--oplog` on a replica set, it also captures operations that happen during the dump, so the restore matches a single moment.

A filesystem or volume snapshot copies WiredTiger's files. It is fast for large data, provided the snapshot is atomic and includes the journal; if journal and data are on different volumes, writes must be locked with `db.fsyncLock()` while snapshotting.

Point-in-time recovery combines a full backup with a saved stream of oplog entries, replayed up to just before the mistake.

| Method | Speed on large data | Point in time |
|---|---|---|
| `mongodump` | Slow | With `--oplog`, the end of the dump |
| Volume snapshot | Fast | The snapshot moment |
| Snapshot plus oplog archive | Fast base | Any moment covered |
| Atlas continuous backup | Managed | Within its retention window |

> **Warning:** `mongorestore` inserts; it does not overwrite existing documents. Duplicates are reported as errors unless you use `--drop`, which removes each collection before restoring it.
== diagram
type: flow
title: Recovering from an accidental delete
- Stop damage: pause the job or application responsible
- Choose point: find the time of the bad operation in the oplog
- Restore base: load the last backup before it onto a spare server
- Replay: apply oplog entries up to just before the mistake
- Verify: check counts and samples
- Copy back: move the recovered documents to production
== examples
### Dump and restore commands
These use the MongoDB database tools against your own servers, so no output is shown.

```conf
# consistent dump of a whole replica set, compressed into one file
mongodump --uri "mongodb://db1:27017/?replicaSet=rs0" --oplog --gzip --archive=full.gz

# restore it, replaying the captured operations
mongorestore --uri "mongodb://restore-host:27017" --oplogReplay --gzip --archive=full.gz

# restore one collection under another database name for inspection
mongorestore --gzip --archive=full.gz --nsInclude="shop.orders" \
  --nsFrom="shop.*" --nsTo="recovered.*"
```

### Replaying up to the mistake
A model of point-in-time recovery: the base backup plus logged operations, stopping before the delete.

```python
base = {"a": 10, "b": 20}
oplog = [(101, "set", "c", 30), (102, "set", "a", 11), (103, "delete_all", None, None), (104, "set", "d", 1)]

def recover(stop_before):
    data = dict(base)
    for ts, op, key, value in oplog:
        if ts >= stop_before:
            break
        if op == "set":
            data[key] = value
        else:
            data.clear()
    return data

print(recover(103))
print(recover(104))
```

```output
{'a': 11, 'b': 20, 'c': 30}
{}
```

### Verify what you restored
A restore is checked against figures taken at backup time. Here a copy is made with `$out` and compared.

```mongo
db.orders.insertMany([{ _id: 1, total: 5 }, { _id: 2, total: 7 }, { _id: 3, total: 9 }]);
const figures = name => JSON.stringify(db.getCollection(name).aggregate([
  { $group: { _id: null, n: { $sum: 1 }, sum: { $sum: "$total" } } },
  { $project: { _id: 0 } }
]).toArray()[0]);
db.orders.aggregate([{ $out: "orders_restored" }]);
console.log(figures("orders"));
console.log(figures("orders") === figures("orders_restored"));
console.log(db.orders_restored.validate().valid);
```

```output
{"n":3,"sum":21}
true
true
```
== fail
**1. E11000 duplicate key error during mongorestore**

Cause: documents with those ids already exist in the target.

Fix: restore into an empty database, or use `--drop` after confirming the target may be replaced.

**2. The restored data is inconsistent between collections**

Cause: the dump ran while writes continued and did not capture the oplog.

Fix: use `--oplog` with `--oplogReplay`, or snapshot the volume atomically.

**3. Authentication failed**

Cause: the tool connects without the right authentication database.

Fix: add `--authenticationDatabase admin` or put `authSource=admin` in the URI, using an account with the backup or restore role.

**4. Point-in-time recovery is impossible for yesterday**

Cause: the oplog had already wrapped and no archive of it was kept.

Fix: ship oplog entries continuously, or use a service that does, and check that the archive has no gaps.
== practice
Dump a test database, drop one collection, and restore only that collection under a new name. Compare counts and a sum of one numeric field with values recorded before the dump. The drill passes when they match and you have written down how long each step took.
== real
Backups are encrypted, stored in a different account or location from the database, kept in several generations and protected from deletion by the same credentials that run the database.

Teams schedule restore drills, often monthly, and measure the real recovery time against the objective. The written runbook names the exact commands, who may approve a production restore and how to choose the recovery point.
== quiz
? Why is a replica set not a backup?
+ Deletes are replicated to every member
- Secondaries keep no indexes
- Replicas cannot be read
- The oplog omits deletions
= All members converge on the same, possibly wrong, state.
? What does mongodump --oplog add?
+ Operations made during the dump, for a consistent restore
- User passwords in clear text
- A second copy of every index on disk
- Automatic nightly scheduling
= Replaying them brings everything to one moment.
? What does the recovery point objective describe?
+ How much recent data may be lost
- How long the restore may take
- How many replicas are needed
- How large a backup file may be
= It is measured in time before the failure.
? Without --drop, restoring over existing documents does what?
+ Reports duplicate key errors and leaves existing documents
- Merges the fields of both versions
- Replaces each document with the backup
- Deletes the database first
= mongorestore performs inserts.
? When do you know a backup works?
+ After restoring it and checking the data
- When the job exits without error
- When the file is larger than yesterday
- When it is copied offsite
= Only a restore proves it.

@@ 6 Security and TLS
== why
An unprotected database reachable from the internet is found by automated scanners quickly, and exposed MongoDB instances have been wiped and held to ransom for exactly that reason. Security here is not one switch but several layers, each closing a different door.

Network binding decides who can connect at all. Authentication establishes who they are. Authorization limits what they may do. TLS stops others on the network from reading or altering traffic. Encryption at rest protects stolen disks and copies.

There is also a threat inside your own application: query injection. MongoDB has no SQL to splice, but a filter is an object, and if user input can become part of that object, a user can supply operators instead of values.
== inside
With `security.authorization: enabled`, every client must authenticate, by default with SCRAM, a challenge and response scheme that does not send the password. Replica set members authenticate to each other with a keyfile or with x.509 certificates.

Authorization is role based. A role is a list of privileges, each pairing a resource, such as a database or collection, with actions such as `find` or `insert`. Users receive roles. Built-in roles such as `read`, `readWrite` and `root` cover common cases.

| Layer | Setting | Stops |
|---|---|---|
| Network | `net.bindIp`, firewall | Unwanted connections |
| Identity | `authorization: enabled` | Anonymous use |
| Privilege | Roles | Excess access |
| Transit | `net.tls.mode: requireTLS` | Eavesdropping and tampering |
| Storage | Disk or engine encryption | Reading stolen files |

Native encryption at rest for WiredTiger is a MongoDB Enterprise and Atlas feature; Community deployments use filesystem or volume encryption.

> **Warning:** a new server binds to localhost by default. Changing `bindIp` to `0.0.0.0` before creating users and enabling authorization publishes an open database.
== diagram
type: layers
title: Checks a request must pass
- Firewall and bind address: only known hosts can open a connection
- TLS handshake: the server proves its identity and traffic is encrypted
- Authentication: the client proves who it is
- Authorization: the roles must permit the action on that resource
- Validation: the collection rejects malformed documents
- Audit: the action is recorded where auditing is available
== examples
### Server configuration
A `mongod.conf` with authentication, TLS and a limited bind address. It needs certificate files, so no output is shown.

```conf
net:
  bindIp: 127.0.0.1,10.0.0.5
  tls:
    mode: requireTLS
    certificateKeyFile: /etc/mongo/server.pem
    CAFile: /etc/mongo/ca.pem
security:
  authorization: enabled
  keyFile: /etc/mongo/keyfile
```

Clients then connect with `mongosh "mongodb://app@db1:27017/shop?authSource=admin" --tls --tlsCAFile /etc/mongo/ca.pem`.

### A role with only what is needed
The application may read and add orders, but not change or delete them.

```mongo
try { db.dropRole("orderWriter"); } catch (e) {}
db.createRole({
  role: "orderWriter",
  privileges: [{ resource: { db: db.getName(), collection: "orders" }, actions: ["find", "insert"] }],
  roles: []
});
const role = db.getRole("orderWriter", { showPrivileges: true });
console.log(role.privileges[0].resource.collection);
console.log(role.privileges[0].actions.join(","));
db.dropRole("orderWriter");
```

```output
orders
find,insert
```

### Operator injection and its fix
When a request body supplies an object where a string was expected, the filter changes meaning. Checking the type closes the hole.

```mongo
db.login.insertOne({ _id: 1, user: "admin", token: "s3cret" });
const attack = { $ne: null };
console.log(db.login.countDocuments({ user: "admin", token: attack }));

function check(user, token) {
  if (typeof user !== "string" || typeof token !== "string") return "rejected";
  return db.login.countDocuments({ user, token });
}
console.log(check("admin", attack));
console.log(check("admin", "guess"));
```

```output
1
rejected
0
```
== fail
**1. MongoServerError: Authentication failed**

Cause: wrong password, or the user was created in one database and the client authenticates against another.

Fix: set `authSource` to the database where the user was created, usually `admin`.

**2. not authorized on shop to execute command**

Cause: the user's roles do not include that action on that resource. The message goes on to show the command.

Fix: grant the narrowest role that covers the need, and check with `db.getUser(name)`.

**3. TLS connections fail with a certificate error**

Cause: the certificate's subject alternative names do not include the host name used, or the client does not trust the issuing authority.

Fix: reissue with the right names and pass the CA file. Do not disable verification.

**4. A password with @ or : breaks the connection string**

Cause: reserved characters in the URI are parsed as separators.

Fix: percent-encode the password, or supply it separately from the URI.
== practice
On a fresh container, create an administrator, enable authorization, then create an application user limited to one database. Prove that anonymous reads fail, that the application user cannot read another database, and that `bindIp` excludes a host that should not connect. All three refusals are the passing result.
== real
Production clusters use TLS everywhere, separate accounts per service with custom roles, secrets from a vault with rotation, and private networking with no public listener.

Input from requests is validated against a schema before it reaches a query, and server-side JavaScript is disabled when unused. Access reviews list users and roles on a schedule, and audit logs, available in Enterprise and Atlas, are shipped off the database host.
== quiz
? What does enabling TLS protect?
+ Data in transit between clients and servers
- Data files on a stolen disk
- Against a user with too many roles
- Against mistaken deletes
= Transport encryption covers the network only.
? Why is { "$ne": null } in a password field dangerous?
+ It matches any non-null stored value
- It deletes the field
- It causes the server to crash
- It disables authentication for all users
= The input became an operator instead of a value.
? An application only inserts audit records. What should it be granted?
+ A custom role with insert on that collection
- root
- readWrite on all databases
- clusterAdmin
= Least privilege limits the damage of a stolen credential.
? Authentication answers which question?
+ Who is connecting
- What may they do
- Is the network encrypted
- Is the data valid
= Authorization answers what they may do.
? Which change is unsafe on a new server without users?
+ Binding to 0.0.0.0 on a public host
- Binding to 127.0.0.1
- Adding a CA file
- Creating a collection validator
= It exposes an unauthenticated database.

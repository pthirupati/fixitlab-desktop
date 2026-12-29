reading: The MongoDB Manual at mongodb.com/docs.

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
ranged shards used: 1
ranged all on one shard: True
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

@@ 7 Performance tuning
== why
A MongoDB deployment usually slows down for a small number of reasons: a query scans far more than it returns, an index does not match the sort, documents are much larger than needed, or the frequently used data no longer fits in memory. Buying a bigger server hides these for a while and then they return.

Tuning is the practice of finding which one you have, with evidence. The server can tell you what a query did, which operations are slow and how hard the cache is working. Guessing wastes effort and often adds indexes that make writes slower without helping reads.

The single most valuable skill is reading an execution plan. It shows, for one query, the path chosen and the work done, so that a change can be judged by numbers instead of by how the application feels.
== inside
The query planner considers indexes that could serve a query, tries the candidates for a short period, and caches the winner for queries of the same shape. The plan is a tree of stages executed from the inside out.

WiredTiger keeps recently used data and indexes in its cache, by default the larger of 256 MB or half of the memory above 1 GB. When the working set fits, reads come from memory. When it does not, pages are repeatedly read from disk and evicted.

A compound index serves a query best when its fields are ordered Equality, Sort, Range. Equality fields narrow to one contiguous block, the sort field then delivers that block already ordered, and range conditions filter as the index is walked.

| Signal | Likely problem |
|---|---|
| `COLLSCAN` on a large collection | No usable index |
| Keys or documents examined far above returned | Unselective index or order |
| `SORT` stage in the plan | Index does not provide the order |
| High cache eviction and disk reads | Working set exceeds cache |
| Many slow writes | Too many indexes or a hot document |

> **Tip:** operations slower than 100 milliseconds are logged by default. The profiler can record them in `system.profile`, but use level 1 with a threshold, not level 2, on busy servers.
== diagram
type: flow
title: A tuning loop
- Find: take the slowest or most frequent query shape
- Explain: run it with executionStats
- Compare: look at returned against keys and documents examined
- Change: reorder an index, add one or rewrite the query
- Explain again: confirm the stage and the counts changed
- Observe: watch latency and write cost in production
== examples
### Index order decides whether there is a sort
Both indexes return the same rows. Only the one with the sort field before the range field avoids a separate sort.

```mongo
db.ticket.insertMany(Array.from({ length: 60 }, (_, i) => ({ _id: i, status: i % 2 ? "open" : "done", score: i, created: 100 - i })));
db.ticket.createIndex({ status: 1, score: 1, created: 1 }, { name: "esr_wrong" });
db.ticket.createIndex({ status: 1, created: 1, score: 1 }, { name: "esr_right" });
for (const name of ["esr_wrong", "esr_right"]) {
  const x = db.ticket.find({ status: "open", score: { $gt: 40 } }).sort({ created: 1 }).hint(name).explain("executionStats");
  const sorts = JSON.stringify(x.queryPlanner.winningPlan).includes('"stage":"SORT"');
  console.log(name, "sort stage:", sorts, "returned:", x.executionStats.nReturned);
}
```

```output
esr_wrong sort stage: true returned: 10
esr_right sort stage: false returned: 10
```

### A query answered by the index alone
Projecting only indexed fields and excluding `_id` means no documents are fetched.

```mongo
db.user.insertMany(Array.from({ length: 30 }, (_, i) => ({ _id: i, age: i, name: "u" + i })));
db.user.createIndex({ age: 1, name: 1 });
const x = db.user.find({ age: { $gte: 27 } }, { _id: 0, age: 1, name: 1 }).explain("executionStats");
console.log(x.executionStats.nReturned, x.executionStats.totalKeysExamined, x.executionStats.totalDocsExamined);
```

```output
3 3 0
```

### Find what is running now
`currentOp` and the profiler belong to live investigation, so no output is shown.

```conf
db.currentOp({ active: true, secs_running: { $gt: 5 } })
db.killOp(<opid>)
db.setProfilingLevel(1, { slowms: 100 })
db.system.profile.find().sort({ ts: -1 }).limit(5)
db.serverStatus().wiredTiger.cache
```
== fail
**1. An index was added and nothing got faster**

Cause: the plan still uses another index, or the new one does not match the filter and sort.

Fix: read `explain`, compare rejected plans, and remove the index if it is never chosen.

**2. Performance falls off sharply at a certain data size**

Cause: the working set outgrew the cache.

Fix: reduce it with better indexes, smaller documents or archiving, or add memory.

**3. Pagination gets slower on later pages**

Cause: `skip` walks past all the skipped entries every time.

Fix: page by range, `find({ _id: { $gt: lastId } }).sort({ _id: 1 }).limit(20)`.

**4. A regular expression search scans everything**

Cause: an unanchored or case-insensitive pattern cannot narrow the index range.

Fix: anchor with `^` on a case-consistent field, or use a text or search index made for it.
== practice
Load 500,000 documents and write a query that filters on one field, ranges over another and sorts on a third. Try all reasonable compound index orders and record keys examined, documents examined and whether a sort stage appears. Your result is a table that shows why one order wins.
== real
Performance work starts from the slow query log or the hosting console's query profiler, grouped by query shape so that one frequent moderate query is not overlooked next to a rare slow one.

Index changes are built on large collections with an eye on disk and load, then verified in production. Unused indexes are found with `$indexStats`, hidden first and dropped later. Capacity plans track working set size against cache.
== quiz
? In the ESR guideline, which field comes first?
+ The field matched by equality
- The field used for sorting
- The field with a range condition
- The largest field
= Equality narrows to a block that the sort field can then order.
? A query returns 10 documents and examines 100,000. What does it indicate?
+ The index or lack of one is not selective for this query
- The cache is too large
- The write concern is too high
- The oplog is too small
= Most of the work produces nothing.
? What makes a query covered?
+ All filtered and returned fields are in the index
- It uses the _id index
- It returns a single document
- It has a limit
= No FETCH stage is needed.
? Why avoid large skip values?
+ The server still walks the skipped entries
- skip disables indexes entirely
- skip locks the collection
- Results become random
= Cost grows with the page number.
? What does hint() do?
+ Forces the planner to use a given index
- Creates an index temporarily
- Reads from a secondary
- Raises the cache size
= It is useful for comparing plans.

@@ 8 Change streams
== why
Many systems need to react when data changes: update a search index, invalidate a cache, send a notification or copy records to a warehouse. Polling the database every few seconds is wasteful and misses deletions entirely.

A change stream is a subscription to changes. The server sends an event for each insert, update, replacement or delete, in order, and each event carries a token that lets a consumer resume where it stopped after a restart or a network failure.

Reading the oplog yourself would give similar information with many traps: its format is internal, it may include data that will be rolled back, and in a sharded cluster there are several. Change streams solve those problems and obey your permissions, which is why they are the supported way.
== inside
A change stream is an aggregation that begins with `$changeStream`, reading the oplog on your behalf. It requires a replica set or sharded cluster. Events are returned once the change is majority committed, so a consumer never acts on a write that is later rolled back.

Each event has an `_id` that is the resume token. A consumer stores the token after processing and passes it as `resumeAfter` or `startAfter` when reopening. This works only while the corresponding entry is still in the oplog.

| Field | Contents |
|---|---|
| `operationType` | insert, update, replace, delete and others |
| `documentKey` | The `_id` of the affected document |
| `fullDocument` | The document on insert; on update only if requested |
| `updateDescription` | Changed and removed fields |
| `_id` | Resume token |

With `fullDocument: "updateLookup"` the server reads the current document when producing the event, so it may include later changes. From version 6.0, collections can record pre and post images for exact before and after states.

> **Key idea:** process first, then save the token. A crash between the two repeats an event, so handlers must be idempotent, while saving first would lose events.
== diagram
type: flow
title: A resumable consumer
- Open: watch a collection, with the last saved token if there is one
- Receive: wait for the next majority committed event
- Handle: apply the effect in the other system
- Save token: record it only after the effect succeeded
- Disconnect: a restart or election interrupts the stream
- Resume: reopen after the saved token and continue
== examples
### Three operations, three events
The stream is opened before the writes, so all of them are seen in order.

```mongo
db.createCollection("job");
const stream = db.job.watch();
stream.disableBlockWarnings();
db.job.insertOne({ _id: 1, state: "new" });
db.job.updateOne({ _id: 1 }, { $set: { state: "done" } });
db.job.deleteOne({ _id: 1 });
for (let i = 0; i < 3; i++) {
  const e = stream.next();
  const detail = e.fullDocument || (e.updateDescription && e.updateDescription.updatedFields) || null;
  console.log(e.operationType, JSON.stringify(e.documentKey), JSON.stringify(detail));
}
stream.close();
```

```output
insert {"_id":1} {"_id":1,"state":"new"}
update {"_id":1} {"state":"done"}
delete {"_id":1} null
```

### Resume after stopping
The token from the first event lets a new stream continue with the second, although the first stream is closed.

```mongo
db.createCollection("feed");
const first = db.feed.watch();
first.disableBlockWarnings();
db.feed.insertOne({ _id: "a" });
db.feed.insertOne({ _id: "b" });
const seen = first.next();
console.log("first run:", seen.documentKey._id);
first.close();

const again = db.feed.watch([], { resumeAfter: seen._id });
again.disableBlockWarnings();
console.log("after resume:", again.next().documentKey._id);
again.close();
```

```output
first run: a
after resume: b
```

### Let the server filter
A pipeline removes uninteresting events before they are sent. Here only large inserts arrive.

```mongo
db.createCollection("payment");
const big = db.payment.watch([{ $match: { operationType: "insert", "fullDocument.amount": { $gt: 100 } } }]);
big.disableBlockWarnings();
db.payment.insertMany([{ _id: 1, amount: 20 }, { _id: 2, amount: 500 }, { _id: 3, amount: 90 }, { _id: 4, amount: 101 }]);
console.log(big.next().documentKey._id);
console.log(big.next().documentKey._id);
big.close();
```

```output
2
4
```
== fail
**1. The $changeStream stage is only supported on replica sets**

Cause: the server is a standalone instance.

Fix: start it with `--replSet` and run `rs.initiate()`. One member is enough for development.

**2. ChangeStreamHistoryLost**

Cause: the saved token points to an oplog entry that has been overwritten because the consumer was down too long.

Fix: rebuild the target from a full read, then start a new stream. Enlarge the oplog and alert on consumer lag.

**3. Update events lack the full document**

Cause: only the changed fields are sent by default.

Fix: request `fullDocument: "updateLookup"`, or enable pre and post images when the exact version matters.

**4. Events are processed twice after a restart**

Cause: the consumer crashed after acting but before saving the token.

Fix: make the handler idempotent, for example an upsert keyed by the document id.
== practice
Write a consumer that mirrors a collection into a second one. Kill it, make ten changes including a delete, and restart it from the stored token. The two collections must be identical afterwards. Then repeat the restart with a deliberately old token processed twice and show nothing breaks.
== real
Change streams feed search indexes, caches, analytics pipelines and outbox style integration events. A single consumer per stream keeps ordering simple; splitting work by a hash of the document id preserves per-document order when more throughput is needed.

Operators monitor the delay between the event's cluster time and now, store tokens durably, and keep a tested procedure for a full resynchronisation when history is lost.
== quiz
? When should the resume token be saved?
+ After the event has been processed successfully
- Before processing starts
- Once an hour regardless of progress
- Only when the server shuts down
= That order can repeat an event but never skip one.
? Why do change streams deliver only majority committed changes?
+ So consumers never act on writes that are rolled back
- To make them arrive faster
- Because secondaries cannot store tokens
- To compress events
= A rolled back write never happened from the system's view.
? What limits how far back a stream can resume?
+ How much history the oplog still holds
- The number of indexes
- The size of the connection pool
- The collection's validator
= Resume tokens refer to oplog positions.
? What can updateLookup return?
+ A newer version of the document than the update produced
- The exact document before the update
- Only the changed fields
- The oplog entry in binary form
= The lookup happens later than the change.
? Which deployment cannot use change streams?
+ A standalone server
- A one-member replica set
- A three-member replica set
- A sharded cluster
= They depend on the replication log.

@@ 9 Atlas vs self-hosted
== why
MongoDB can be run by you on machines you manage, or as Atlas, the managed service from MongoDB, on a cloud provider. The database engine is the same. What differs is who does the work and who carries the risk: patching, backups, failover, monitoring, capacity and security configuration.

The choice is rarely only about price. A managed service costs more per unit of hardware and saves engineering time that is easy to underestimate, especially the time spent at night. Self-hosting gives full control of versions, placement, storage and configuration, which some regulatory or network constraints require.

A good decision lists the duties, assigns each to a person or a provider, and prices them honestly. The worst outcome is a self-hosted database that nobody has been assigned to operate.
== inside
Atlas provisions replica sets or sharded clusters in a chosen provider and region, enables authentication and TLS, restricts access by an IP access list or private networking, takes backups and performs rolling upgrades. Your applications normally connect with a `mongodb+srv` string, which uses DNS records to list the current hosts, so they need no change when hosts do.

Some things are restricted in a managed service: you have no shell on the database hosts, certain administrative commands are unavailable, and the smallest tiers have further limits.

| Duty | Self-hosted | Atlas |
|---|---|---|
| OS and MongoDB patching | You | Provider, on your schedule settings |
| Backups | You build and test | Configured service |
| Failover | Built into replica sets, you repair members | Automatic repair |
| Schema, indexes, queries | You | You |
| Restore drills | You | You |
| Access control | You | Shared |

> **Note:** no provider fixes a missing index, a poor shard key or an application that deletes the wrong documents. Those remain your responsibility in both models.
== diagram
type: map
title: What the decision depends on
center: Where should this database run?
- People: who will operate it at night and during upgrades
- Cost: hardware, licences, transfer and engineering time
- Control: need for specific versions, storage or settings
- Compliance: rules on location, keys and provider access
- Network: distance and private connectivity to the application
- Exit: how you would move the data elsewhere later
== examples
### Two kinds of connection string
Only the form differs for the application. No output is shown because the hosts are placeholders.

```conf
# self-hosted replica set, members listed explicitly
mongodb://app@db1.internal:27017,db2.internal:27017,db3.internal:27017/shop?replicaSet=rs0&tls=true&authSource=admin

# Atlas, hosts discovered through DNS
mongodb+srv://app@cluster0.example.mongodb.net/shop?retryWrites=true&w=majority
```

### Put the hidden cost on paper
The figures are invented inputs for the method, not prices. Replace them with your own quotes and hours.

```js
const monthly = o => o.infrastructure + o.hoursPerMonth * o.hourlyRate;
const selfHosted = { infrastructure: 600, hoursPerMonth: 20, hourlyRate: 80 };
const managed = { infrastructure: 1400, hoursPerMonth: 4, hourlyRate: 80 };
console.log("self-hosted", monthly(selfHosted));
console.log("managed", monthly(managed));
const breakEven = (managed.infrastructure - selfHosted.infrastructure) / selfHosted.hourlyRate + managed.hoursPerMonth;
console.log("same cost at", breakEven, "self-hosted hours");
```

```output
self-hosted 2200
managed 1720
same cost at 14 self-hosted hours
```

### Check compatibility before moving
Record the version and compare document counts and indexes on both sides of a migration.

```mongo
console.log("major version", db.version().split(".")[0]);
db.item.insertMany([{ _id: 1, sku: "a" }, { _id: 2, sku: "b" }]);
db.item.createIndex({ sku: 1 }, { unique: true });
console.log(db.item.countDocuments(), db.item.getIndexes().map(i => i.name).join(","));
```

```output
major version 8
2 _id_,sku_1
```
== fail
**1. The application cannot connect to a new Atlas cluster**

Cause: the client's address is not on the project's IP access list, so connections are refused and the driver reports a server selection timeout.

Fix: add the application's egress address or set up private networking. Avoid opening access to every address.

**2. querySrv ENOTFOUND**

Cause: the DNS resolver cannot look up SRV records, or the cluster host name is wrong.

Fix: verify the name, test DNS from the same host, or use the standard connection string listing hosts.

**3. A command is rejected on the managed cluster**

Cause: the service or tier does not permit that administrative operation.

Fix: check the documentation on unsupported commands before migrating scripts, and use the provider's equivalent.

**4. The bill is far above the estimate**

Cause: storage growth, backup retention and data transfer across regions were left out.

Fix: estimate each, keep applications in the same region, and set billing alerts.
== practice
Write a one-page decision record for a system you know: each operational duty, who owns it under both options, a monthly cost with your own figures and an exit plan. It is complete when another person can see which single assumption would reverse the decision.
== real
Many teams use Atlas for new services and keep self-hosted clusters where data must stay in particular facilities, or where large steady workloads make their own operations worthwhile. The MongoDB Kubernetes operators are a middle path that automates parts of self-hosting.

Migrations are rehearsed, use a live sync tool or dump and restore according to the downtime allowed, and verify counts, indexes and application behaviour before the old cluster is retired.
== quiz
? Which duty stays with you on a managed service?
+ Designing indexes and queries
- Replacing failed disks
- Installing operating system patches
- Racking servers
= The provider cannot know your application's intent.
? What does a mongodb+srv string do?
+ Looks up the current hosts in DNS
- Disables TLS
- Connects to exactly one fixed server
- Uses HTTP instead of the MongoDB protocol
= SRV records list the members.
? What is a common reason a first connection to Atlas fails?
+ The client address is not on the access list
- The database has no documents
- The oplog is empty
- The driver needs root on the host
= Network access is restricted by default.
? Why count engineering hours in the comparison?
+ Operating a database is a real and recurring cost
- Hours reduce the licence fee
- Managed services charge per engineer
- It is required to create a cluster
= Hardware price alone favours self-hosting misleadingly.
? When might self-hosting be required?
+ Rules demand that data stays in facilities you control
- The application uses transactions
- The collection has more than one index
- Documents contain arrays
= Placement and control requirements can rule out a public cloud service.

@@ 10 Enterprise DBA operations
== why
In a large organisation the database administrator looks after many clusters used by many teams. The challenge is less about any one command and more about doing changes safely and repeatably: upgrades, index builds, large data corrections, access reviews and incidents.

Most serious outages in mature systems are caused by a change. A script updates far more documents than intended, an index is dropped while a nightly job needs it, or an upgrade is run on a cluster that was already unhealthy. Good operations make such mistakes unlikely and recoverable.

That means written runbooks, pre-checks, small steps that can be stopped, a way back, and monitoring that says whether the change was harmful. None of this is glamorous, and it is what separates a service people trust from one they fear touching.
== inside
Several server features support careful change. `hideIndex` keeps an index maintained but invisible to the planner, so dropping it can be rehearsed and instantly undone. Batched writes with pauses keep replication lag small. `featureCompatibilityVersion` lets new binaries run while keeping on-disk features of the previous version until you are satisfied.

Rolling maintenance upgrades secondaries one at a time, then steps down the primary. Health is checked before each step.

| Change | Safe technique | Way back |
|---|---|---|
| Drop an index | Hide, observe, drop | Unhide |
| Mass update | Batch by `_id`, check lag | Saved copy of old values |
| Version upgrade | Rolling, FCV raised last | Downgrade per release notes |
| New validator | `validationAction: "warn"` first | Remove the validator |
| Delete old data | Archive, then TTL or batches | Restore the archive |

> **Warning:** check the upgrade path in the release notes before any major upgrade. Versions are upgraded in supported steps, and a client that skipped several releases cannot always jump directly to the newest.
== diagram
type: flow
title: A safe change
- Request: describe the change, owner and risk
- Rehearse: run it on a restored copy with realistic volume
- Pre-check: replication healthy, recent backup, free disk
- Apply small: one member or one batch first
- Observe: latency, errors and lag against the baseline
- Continue or revert: decide with criteria written in advance
== examples
### Rehearse an index drop
Hiding the index changes the plan immediately, without rebuilding anything.

```mongo
db.log.insertMany(Array.from({ length: 50 }, (_, i) => ({ _id: i, level: i })));
db.log.createIndex({ level: 1 });
const stage = () => {
  const p = db.log.find({ level: { $gt: 45 } }).explain().queryPlanner.winningPlan;
  return p.inputStage ? p.inputStage.stage : p.stage;
};
console.log(stage());
db.log.hideIndex("level_1");
console.log(stage());
db.log.unhideIndex("level_1");
console.log(stage());
```

```output
IXSCAN
COLLSCAN
IXSCAN
```

### Backfill in restartable batches
Each pass handles a few documents that still lack the field, so stopping and rerunning is harmless.

```mongo
db.person.insertMany(Array.from({ length: 7 }, (_, i) => ({ _id: i })));
let batch = 0;
while (true) {
  const ids = db.person.find({ active: { $exists: false } }, { _id: 1 }).sort({ _id: 1 }).limit(3).toArray().map(d => d._id);
  if (ids.length === 0) break;
  const r = db.person.updateMany({ _id: { $in: ids } }, { $set: { active: true } });
  console.log("batch", ++batch, "modified", r.modifiedCount);
}
console.log(db.person.countDocuments({ active: true }));
```

```output
batch 1 modified 3
batch 2 modified 3
batch 3 modified 1
7
```

### Introduce a rule without breaking writers
In warn mode bad documents are accepted and logged, which shows who still needs fixing. Switching to error then enforces it.

```mongo
db.createCollection("lead");
const validator = { email: { $type: "string" } };
db.runCommand({ collMod: "lead", validator, validationAction: "warn" });
db.lead.insertOne({ _id: 1 });
console.log("warn mode count", db.lead.countDocuments());
db.runCommand({ collMod: "lead", validationAction: "error" });
try { db.lead.insertOne({ _id: 2 }); }
catch (e) { console.log(e.message); }
console.log("violations", db.lead.countDocuments({ $nor: [validator] }));
```

```output
warn mode count 1
Document failed validation
violations 1
```
== fail
**1. A mass update causes replication lag and timeouts**

Cause: one huge operation floods the oplog and the cache.

Fix: update in small batches, wait for majority acknowledgement and pause when lag rises.

**2. An index build fills the disk**

Cause: building needs extra space for temporary files and the new index.

Fix: check free space against the estimated index size first, and remove unused indexes beforehand.

**3. The upgraded server refuses to start**

Cause: the upgrade skipped a required intermediate version or feature compatibility version.

Fix: return to the previous binaries, follow the documented path one supported step at a time.

**4. Nobody can say who dropped a collection**

Cause: shared administrator credentials and no auditing.

Fix: give each operator a named account, restrict destructive actions to a role granted when needed, and record changes.
== practice
Write a runbook for adding a required field to a large collection used by two applications. Include pre-checks, batch size, the lag limit that pauses the job, and the revert step. Rehearse it on a copy, interrupt it halfway and rerun it. It passes if the second run finishes correctly.
== real
Mature teams keep database changes in version control, review them like code and apply them through a pipeline with a manual approval for production. Alerts cover lag, oplog window, disk, connections and backup age, each linked to a runbook.

After incidents they write what happened and add a guard, such as requiring a filter on every mass operation or a second person for drops. The administrator's aim is that routine work is boring.
== quiz
? Why hide an index before dropping it?
+ The effect can be observed and undone at once
- Hidden indexes use no disk
- Dropping requires it
- It stops writes to the collection
= The index stays maintained, so unhiding is instant.
? Why batch a large backfill?
+ To limit lag and allow stopping safely
- Because updateMany accepts only 100 documents
- To avoid creating oplog entries
- To bypass validators
= Small steps keep the system responsive and resumable.
? What makes a batch job restartable?
+ It selects only documents not yet processed
- It runs once with a very high timeout
- It sorts the results randomly
- It drops the collection on failure
= Rerunning then continues rather than repeats.
? What does validationAction "warn" do?
+ Accepts violating writes and logs them
- Rejects violating writes silently
- Fixes documents automatically
- Disables the validator
= It reveals offenders before enforcement.
? What should be true before starting rolling maintenance?
+ All members are healthy and a recent backup exists
- The primary has been shut down
- Indexes have been dropped
- The application is using w: 1
= Never reduce redundancy when it is already reduced.

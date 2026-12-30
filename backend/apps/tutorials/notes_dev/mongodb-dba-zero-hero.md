@@ 1 Documents and collections
== why
MongoDB stores records as BSON documents grouped in collections. A document can nest objects and arrays, so data read together can be stored together instead of joined across tables. The flexibility is real but not free: without validation and a deliberate model, one collection accumulates several incompatible shapes. Design the document shape from the queries the application runs, not from an entity diagram borrowed from a relational system.

```mermaid
flowchart LR
  db["database shop"] --> c["collection orders"] --> d["document: customer, items[]"]
```
== concepts
- **_id** — The required unique key of every document. If you omit it, the driver generates an `ObjectId`.
- **BSON types** — Dates, 64-bit integers and `Decimal128` are distinct types; a number stored as a string does not compare as a number.
- **Embedding and referencing** — Embed data owned by and read with its parent; reference data that grows without bound or is shared.
- **Schema validation** — A `$jsonSchema` rule on a collection that rejects writes not matching the required shape.
- **16 MB limit** — The maximum size of one document, which makes ever-growing arrays a design error.
== example
A validated collection receives one order with embedded items.

```javascript
shop> db.createCollection("orders", { validator: { $jsonSchema: { required: ["customer","total"], properties: { total: { bsonType: "decimal" } } } } })
{ ok: 1 }
shop> db.orders.insertOne({ customer: "Asha", total: Decimal128("49.90"), items: [{ sku: "A1", qty: 2 }] })
{ acknowledged: true, insertedId: ObjectId('6951f0c2a1b2c3d4e5f60718') }
shop> db.orders.updateOne({ customer: "Asha" }, { $push: { items: { sku: "B7", qty: 1 } } })
{ acknowledged: true, insertedId: null, matchedCount: 1, modifiedCount: 1, upsertedCount: 0 }
```

`matchedCount` shows the filter found the order and `modifiedCount` that it changed.
== fail
**1. `MongoServerError: Document failed validation`.**

The write breaks the validator, often because `total` was sent as a double or string. Read `errInfo.details` in the error to find the rule, and send the right BSON type from the application.

**2. `E11000 duplicate key error collection: shop.orders index: _id_`.**

The application reused an `_id`, typically by inserting an object it had already inserted. Remove the field to let the driver create one, or use `updateOne` with `upsert: true` when replacing is intended.

**3. Updates on a busy document become slow and finally fail on size.**

An array such as an event history grows without limit toward 16 MB. Move the events to their own collection with a reference to the parent, and keep only a small recent subset embedded if the page needs it.
== real
Developers model around the queries each screen runs. DBAs add validators to important collections and sample documents to spot fields whose types have drifted.
== quiz
? When is embedding the better choice?
+ The child data is bounded and read with its parent
- The child list grows forever
- Many parents share and edit the same child
= Embedding serves it in a single read.
? What does `$push` do?
+ Appends a value to an array field
- Creates a new collection
- Replaces the whole document
= It modifies the array in place.
? Which type should hold money?
+ Decimal128
- Double
- String
= Decimal128 keeps exact decimal values.

@@ 2 Indexes and aggregation
== why
Without a suitable index MongoDB reads every document in a collection to answer a query. Indexes make filters and sorts fast at the cost of write overhead and memory. The aggregation pipeline then reshapes and summarises documents on the server through a sequence of stages. Choosing indexes and ordering stages well is most of everyday MongoDB performance work, and both can be checked with explain.

```mermaid
flowchart LR
  m["$match"] --> g["$group"] --> s["$sort"] --> o["result"]
```
== concepts
- **Compound index** — An index over several fields. Order them by equality, then sort, then range.
- **IXSCAN and COLLSCAN** — Plan stages showing whether an index or a full collection scan was used.
- **Covered query** — One answered entirely from the index, with `totalDocsExamined` of 0.
- **Pipeline stage** — One step such as `$match`, `$group` or `$lookup` whose output feeds the next.
- **TTL index** — A single-field date index with `expireAfterSeconds` that removes old documents in the background.
== example
A query for a customer's recent orders is indexed and then totals are computed per customer.

```javascript
shop> db.orders.createIndex({ customer: 1, createdAt: -1 })
customer_1_createdAt_-1
shop> db.orders.find({ customer: "Asha" }).sort({ createdAt: -1 }).explain("executionStats").executionStats
{ nReturned: 12, totalKeysExamined: 12, totalDocsExamined: 12, executionTimeMillis: 0 }
shop> db.orders.aggregate([ { $match: { status: "paid" } }, { $group: { _id: "$customer", spend: { $sum: "$total" } } }, { $sort: { spend: -1 } }, { $limit: 1 } ])
[ { _id: 'Asha', spend: Decimal128('612.40') } ]
```

The explain output is trimmed; equal returned, key and document counts show the index did no wasted work.
== fail
**1. `explain` shows `COLLSCAN` although an index exists.**

The query does not filter on the index's leading field, for example filtering only on `createdAt` against `{customer:1, createdAt:-1}`. Create an index that starts with the queried field, or include the prefix field in the filter.

**2. A sorted query is slow and its plan contains a `SORT` stage.**

No index supports the order, so results are sorted after retrieval, spilling to disk when they exceed the 100 MB memory limit. Add an index matching the filter and then the sort, and reduce documents with an earlier `$match` in pipelines.

**3. `E11000` while building a unique index.**

Existing documents already contain duplicates. Group on the field and `$match` counts above 1 to list them, clean the data, then create the index again.
== real
DBAs review the slowest query shapes, add one compound index that serves several of them and drop unused ones found with `$indexStats`. Reporting pipelines often run on a secondary to keep load off the primary.
== quiz
? Which field order follows the equality, sort, range guideline for `status = x, sort by date, amount > y`?
+ status, date, amount
- amount, status, date
- date, amount, status
= Equality narrows first, the sort field then comes pre-ordered and the range is last.
? What does `totalDocsExamined: 0` with results returned indicate?
+ A covered query
- A collection scan
- An empty collection
= All requested fields came from the index.
? Where should `$match` normally sit in a pipeline?
+ As early as possible
- After `$group`
- Last
= Early filtering can use an index and shrinks later work.

@@ 3 Replication sets
== why
A replica set is a group of `mongod` processes holding the same data. One primary accepts writes and secondaries apply its operation log. If the primary fails, the remaining voting members elect a new one, so applications keep working without manual promotion. It also lets you patch one server at a time, provided clients connect to the set rather than to one host.

```mermaid
flowchart LR
  app["driver"] --> p["primary"] --> s1["secondary"]
  p --> s2["secondary"]
```
== concepts
- **Oplog** — A capped collection of changes that secondaries replay. Its length in time is the replication window.
- **Election** — The vote that picks a primary; it needs a majority of voting members.
- **Write concern** — How many members must acknowledge a write. `majority` protects it against rollback.
- **Read preference** — Where the driver reads from, such as `primary` or `secondaryPreferred`.
- **Replication lag** — The delay between a write on the primary and its application on a secondary.
== example
Three members started with `--replSet rs0` are initiated and checked.

```javascript
test> rs.initiate({ _id: "rs0", members: [ {_id:0, host:"db1:27017"}, {_id:1, host:"db2:27017"}, {_id:2, host:"db3:27017"} ] })
{ ok: 1 }
rs0 [direct: primary] test> rs.status().members.map(m => m.name + " " + m.stateStr)
[ 'db1:27017 PRIMARY', 'db2:27017 SECONDARY', 'db3:27017 SECONDARY' ]
rs0 [direct: primary] test> rs.printSecondaryReplicationInfo()
source: db2:27017
{ syncedTo: 'Tue Dec 29 2026 10:00:02 GMT+0000', replLag: '0 secs (0 hrs) behind the primary ' }
```

One member of the output list is shown; zero lag means db2 is current.
== fail
**1. All members are SECONDARY and writes fail with `not primary`.**

Fewer than a majority of voting members can reach each other, so no election can succeed. Restore network access or the stopped members, check `rs.status()` for unreachable hosts, and keep an odd number of voters.

**2. A secondary sits in `RECOVERING` with `too stale to catch up`.**

It was offline longer than the oplog window. Resynchronise it from scratch by emptying its data directory and restarting, then enlarge the oplog with `replSetResizeOplog`.

**3. Applications cannot connect after `rs.initiate` although the shell on the server can.**

Members were registered as `localhost` or names clients cannot resolve, and drivers use the names in the replica set configuration. Change the hosts with `rs.reconfig()` to resolvable DNS names.
== real
Production deployments run at least three data-bearing members across zones and connect with `replicaSet=rs0` in the URI. Maintenance is done one secondary at a time, finishing with `rs.stepDown()` on the primary.
== quiz
? A three-member set loses two members. What can the survivor do?
+ Serve reads as a secondary but not accept writes
- Elect itself primary
- Delete the lost members automatically
= One of three is not a majority.
? What does write concern `majority` guarantee?
+ The write was acknowledged by most voting data-bearing members
- Every member has applied it
- It is stored only in memory
= Such writes survive a normal failover.
? What limits how long a secondary can be offline and still catch up?
+ The oplog window
- The number of indexes
- The read preference
= Missed operations must still be in the oplog.

@@ 4 Sharding topology
== why
Sharding splits a collection across several replica sets when one cannot hold the data or the write load. Applications connect to a `mongos` router, which uses metadata on the config servers to send each operation to the right shards. The shard key decides whether that routing is efficient. Because it adds several moving parts and operational cost, shard only when measurements show a single replica set cannot cope.

```mermaid
flowchart LR
  a["app"] --> m["mongos"] --> s1["shard 1 replica set"]
  m --> s2["shard 2 replica set"]
  m -.-> cfg["config servers"]
```
== concepts
- **Shard key** — The indexed field or fields that determine where each document lives.
- **Chunk (range)** — A contiguous span of shard key values assigned to one shard.
- **Balancer** — The background process that moves ranges to even out data between shards.
- **Targeted and broadcast** — A query containing the shard key goes to the relevant shards; one without it goes to all.
- **Hashed sharding** — Distributes by a hash of the key, spreading monotonically increasing values.
== example
A collection is sharded on a hashed customer id through `mongos`.

```javascript
[direct: mongos] test> sh.addShard("shard1/s1a:27018,s1b:27018,s1c:27018")
{ shardAdded: 'shard1', ok: 1 }
[direct: mongos] test> sh.shardCollection("shop.orders", { customerId: "hashed" })
{ collectionsharded: 'shop.orders', ok: 1 }
[direct: mongos] test> db.getSiblingDB("shop").orders.getShardDistribution()
Totals
{ data: '2.1GiB', docs: 4000000, chunks: 4,
  'Shard shard1': [ '50.1 % data', '50.1 % docs in cluster' ],
  'Shard shard2': [ '49.9 % data', '49.9 % docs in cluster' ] }
```

The replies are trimmed to their key fields; a near equal split shows the key spreads documents well.
== fail
**1. One shard takes nearly all inserts.**

The key increases monotonically, such as a timestamp or ObjectId with ranged sharding, so new values always land in the last range. Use a hashed or compound key; an existing collection can be changed with `reshardCollection`.

**2. Queries get slower as shards are added.**

They omit the shard key and are broadcast to every shard. Confirm with `explain()` on `mongos`, include the key in frequent filters or choose a key matching the main access path.

**3. A range is marked jumbo and data stays unbalanced.**

Too many documents share one shard key value, so the range cannot be split or moved. Refine the key with `refineCollectionShardKey` to add a more selective suffix, then let the balancer work.
== real
Teams shard late and after testing the key against real query logs. Each shard is itself a replica set, and several `mongos` routers run close to the applications.
== quiz
? Which component do applications connect to in a sharded cluster?
+ mongos
- A config server
- Any shard primary directly
= The router hides the distribution.
? Why can a hashed key help insert-heavy workloads?
+ Consecutive values are spread across shards
- It removes the need for indexes
- It makes range queries targeted
= Hashing scatters monotonic values, though ranges then broadcast.
? What makes a query targeted?
+ It filters on the shard key
- It runs at night
- It uses a projection
= The router can work out which shards hold the matches.

@@ 5 Backup and restore
== why
Replication copies mistakes instantly, so a dropped collection is gone from every member. Backups are what let you return to an earlier point. `mongodump` produces logical BSON exports that suit smaller deployments; large ones rely on filesystem or cloud snapshots or a managed backup service. A backup only counts once you have restored it and checked the result, and timed how long that took.
== concepts
- **mongodump and mongorestore** — Tools that export and load BSON data plus index definitions.
- **--oplog** — On a replica set, captures changes made during a full dump so the restore is consistent to one moment.
- **--archive and --gzip** — Write the dump as a single compressed file.
- **Snapshot** — A storage-level copy of the data directory including the journal.
- **Recovery point objective** — The amount of recent data you can afford to lose, which sets the backup frequency.
== example
A consistent compressed dump is taken and one collection is restored under a new name.

```bash
$ mongodump --uri="mongodb://backup@db1:27017,db2:27017/?replicaSet=rs0&authSource=admin" --oplog --gzip --archive=/backup/rs0-2026-12-29.gz
2026-12-29T01:00:41.102+0000	done dumping shop.orders (4000000 documents)
$ mongorestore --uri="mongodb://admin@db1:27017/?authSource=admin&directConnection=true" --gzip --archive=/backup/rs0-2026-12-29.gz --nsInclude="shop.orders" --nsFrom="shop.orders" --nsTo="restore.orders"
2026-12-29T09:14:03.551+0000	4000000 document(s) restored successfully. 0 document(s) failed to restore.
```

Restoring into a separate namespace lets you check the data before copying anything back over production. This restore does not replay the captured oplog, so the collection is not rolled forward to the moment the dump finished.
== fail
**1. `mongorestore` prints many `E11000 duplicate key error` lines and data is unchanged.**

It only inserts, so existing documents with the same `_id` are skipped. Restore into a new namespace, or use `--drop` to remove each target collection first when replacement is really intended.

**2. `--oplog mode only supported on full dumps`.**

The command combines `--oplog` with `--db` or `--collection`. Dump the whole replica set member with `--oplog`, or drop the flag for a single collection and accept that it is not a point-in-time copy.

**3. Restore takes many hours in a real incident.**

Logical restores rebuild every index after loading data. Measure restore time in advance, move large data sets to volume snapshots or managed backups, and increase `--numInsertionWorkersPerCollection` for logical loads.
== real
Backups are shipped to storage outside the cluster with limited delete rights. DBAs run scheduled test restores and record how long they took, since that figure is the real recovery time.
== quiz
? Why is a replica set not a backup?
+ Deletes and drops replicate to all members
- Secondaries do not store data
- Replication stops at night
= A mistake is copied as faithfully as a good write.
? What does `--oplog` add to a dump?
+ Changes made while the dump ran
- User passwords only
- Query plans
= Replaying them brings the data to a single consistent time.
? Which restore option deletes a target collection before loading it?
+ --drop
- --gzip
- --nsInclude
= It applies only to collections present in the backup.

@@ 6 Security and TLS
== why
A MongoDB server with no access control lets anyone who reaches port 27017 read and delete everything. Securing it means requiring authentication, granting least privilege through roles, encrypting connections with TLS and limiting which network interfaces and hosts can connect. None of these replaces another, so a production deployment needs all of them in place before it holds real data.
== concepts
- **Authorization** — Turned on with `security.authorization: enabled`; users then need roles for each action.
- **SCRAM** — The default password-based authentication mechanism.
- **Role** — A set of privileges such as `readWrite` on one database or `clusterMonitor`.
- **Internal authentication** — Replica set members prove identity with a keyfile or x.509 certificates.
- **requireTLS** — A `net.tls.mode` that rejects any unencrypted connection.
== example
The configuration enables TLS and access control, then an application user is created.

```yaml
net:
  bindIp: 127.0.0.1,10.0.0.11
  tls:
    mode: requireTLS
    certificateKeyFile: /etc/mongo/tls/db1.pem
    CAFile: /etc/mongo/tls/ca.pem
security:
  authorization: enabled
  keyFile: /etc/mongo/keyfile
```

```javascript
admin> db.createUser({ user: "shopapp", pwd: passwordPrompt(), roles: [ { role: "readWrite", db: "shop" } ] })
Enter password
********{ ok: 1 }
```

The application connects with `tls=true&authSource=admin` and can touch only the `shop` database.
== fail
**1. `MongoServerError: Authentication failed`.**

The password is wrong or the client authenticates against a different database from the one where the user was created. Add `authSource=admin` to the connection string.

**2. `MongoServerSelectionError` mentioning that the certificate is not valid for the host name.**

The server certificate's subject alternative names do not include the name in the URI. Reissue it with every hostname clients and members use; do not paper over it with `tlsAllowInvalidHostnames`.

**3. `mongod` exits at startup complaining that keyfile permissions are too open.**

The keyfile is readable by group or others. Set its owner to the `mongod` service account and run `chmod 400 /etc/mongo/keyfile`, then start the service.
== real
Each service gets its own user, human access goes through separate audited accounts and the port is reachable only from application subnets. Certificate expiry dates are monitored well ahead.
== quiz
? What does `bindIp` control?
+ Which local addresses the server listens on
- Which users may log in
- Which collections are encrypted
= It limits network exposure but is not a substitute for firewalling.
? Which role lets an application read and write only its own database?
+ readWrite on that database
- root
- clusterAdmin
= Scope the role to the one database.
? What protects passwords and data on the wire?
+ TLS
- The keyfile alone
- Schema validation
= TLS encrypts the client and member connections.

@@ 7 Performance tuning
== why
Slow MongoDB is usually a query without a fitting index or a working set that no longer fits in cache. Tuning starts by measuring: find the slow operations, read their plans, then check memory, disk and connections before changing any server setting. Changing one thing at a time and measuring again keeps you from fixing the wrong layer of the system.
== concepts
- **Database profiler** — Records slow operations in `system.profile`; level 1 captures those over `slowms`.
- **WiredTiger cache** — In-memory cache of data and indexes, by default about half of RAM minus 1 GB or 256 MB, whichever is larger.
- **Working set** — The documents and index pages in regular use.
- **currentOp** — Lists operations running now, with their duration and namespace.
- **mongostat and mongotop** — Command-line views of operation rates and time spent per collection.
== example
Profiling is switched on for a slow database and the worst operation is read.

```javascript
shop> db.setProfilingLevel(1, { slowms: 100 })
{ was: 0, slowms: 100, sampleRate: 1, ok: 1 }
shop> db.system.profile.find({}, { ns:1, millis:1, planSummary:1, docsExamined:1, nreturned:1 }).sort({ millis: -1 }).limit(1)
[ { ns: 'shop.orders', millis: 1840, planSummary: 'COLLSCAN', docsExamined: 4000000, nreturned: 3 } ]
```

Examining four million documents to return three shows exactly which query needs an index.
== fail
**1. Latency rose as the data grew although queries did not change.**

The working set exceeds the cache, so reads go to disk. Compare `bytes currently in the cache` and pages read into cache in `db.serverStatus().wiredTiger.cache`, remove unused indexes and add memory or shard.

**2. One report query drags down the whole primary.**

A long aggregation consumes cache and CPU. Find it with `db.currentOp({ secs_running: { $gt: 30 } })`, stop it with `db.killOp(opid)`, then index it or route it to a secondary with `maxTimeMS` set.

**3. Connection counts climb into the thousands and the server slows.**

The application creates a new `MongoClient` per request. Create one client per process, set `maxPoolSize` and watch `db.serverStatus().connections`.
== real
Teams keep slow-operation logging on, group log entries by query shape and fix the ones with the largest total time. Changes are tested against production-sized data, where plan problems actually appear.
== quiz
? What does a high ratio of documents examined to returned suggest?
+ A missing or poorly ordered index
- A healthy query
- Too many replicas
= The server is reading far more than it needs.
? What does profiling level 1 record?
+ Operations slower than the threshold
- Every operation
- Only failed logins
= Level 2 records everything.
? Which command stops a runaway operation?
+ db.killOp
- db.dropDatabase
- rs.freeze
= It takes the opid shown by currentOp.

@@ 8 Change streams
== why
Change streams let an application subscribe to inserts, updates and deletes as they happen, without polling or reading the oplog by hand. They are used to invalidate caches, feed search indexes and trigger workflows. They require a replica set or sharded cluster. Because events can be replayed after a restart, consumers should be written so that handling the same change twice is harmless.

```mermaid
flowchart LR
  w["writes"] --> db["replica set"] --> cs["change stream"] --> c["consumer + saved resume token"]
```
== concepts
- **watch()** — Opens a stream on a collection, a database or the whole deployment.
- **Resume token** — The `_id` of each event; passing it to `resumeAfter` continues from that point.
- **fullDocument** — With `updateLookup`, update events also carry the current document, which may be newer than the change.
- **Pipeline filter** — `$match` stages given to `watch` so only relevant events are delivered.
- **Oplog window** — A stream can resume only while its position is still in the oplog.
== example
A consumer watches for orders that become paid.

```javascript
rs0 [direct: primary] shop> const cs = db.orders.watch([{ $match: { "updateDescription.updatedFields.status": "paid" } }], { fullDocument: "updateLookup" })
rs0 [direct: primary] shop> db.orders.updateOne({ orderNo: 1001 }, { $set: { status: "paid" } })
{ acknowledged: true, insertedId: null, matchedCount: 1, modifiedCount: 1, upsertedCount: 0 }
rs0 [direct: primary] shop> cs.tryNext()
{ _id: { _data: '826951F0C2000000012B0229296E04' }, operationType: 'update',
  ns: { db: 'shop', coll: 'orders' },
  updateDescription: { updatedFields: { status: 'paid' }, removedFields: [], truncatedArrays: [] } }
```

The event is trimmed; its `_id` is the token to store after processing.
== fail
**1. `The $changeStream stage is only supported on replica sets`.**

The server is a standalone. Convert it to a replica set, even a single-member one for development, by starting with `--replSet` and running `rs.initiate()`.

**2. Events are missed whenever the consumer restarts.**

It opens a fresh stream that starts at the present. Persist the resume token after each event is handled and pass it as `resumeAfter`, accepting that an event may be processed twice.

**3. Resuming fails with `ChangeStreamHistoryLost`.**

The consumer was down longer than the oplog window, so the token no longer exists. Rebuild the downstream data from a full read, open a new stream, and size the oplog for the longest outage you expect.
== real
A small service tails changes and publishes them to a queue or search engine. It is monitored for lag between the event cluster time and the current time.
== quiz
? Which value lets a restarted consumer continue where it stopped?
+ The resume token
- The collection name
- The primary's hostname
= The token identifies a position in the change history.
? Do change streams work on a standalone server?
+ No
- Yes, always
- Only for deletes
= They are built on replication.
? What does `fullDocument: "updateLookup"` add?
+ The current version of the updated document
- A backup of the collection
- The previous password of the user
= Without it update events carry mainly the changed fields.

@@ 9 Atlas vs self-hosted
== why
Atlas is MongoDB's managed service: it provisions replica sets, patches them, takes backups and exposes metrics. Self-hosting gives full control of hosts, files and settings, and makes you responsible for all of it. The decision is about who does operations, what you may configure and where data must live. Compare the two on the work your team would otherwise do itself, such as patching, failover testing and restore drills.
== concepts
- **IP access list** — Atlas accepts connections only from listed addresses or private networking.
- **SRV connection string** — A `mongodb+srv://` URI that discovers members through DNS.
- **Cluster tier** — The size class that sets memory, CPU, storage options and features.
- **Restricted commands** — Atlas blocks some administrative commands and gives no operating system access.
- **Shared responsibility** — The provider runs the servers; schema, indexes, users and queries remain yours.
== example
The Atlas CLI lists a cluster and returns the address applications should use.

```bash
$ atlas clusters list
ID                         NAME    MDB VER   STATE
6951f0c2a1b2c3d4e5f60718   shop    8.0.4     IDLE
$ atlas accessLists create 203.0.113.10/32 --type cidrBlock
$ atlas clusters connectionStrings describe shop
STANDARD CONNECTION STRING                                    SRV CONNECTION STRING
mongodb://shop-shard-00-00.ab1cd.mongodb.net:27017,...        mongodb+srv://shop.ab1cd.mongodb.net
```

`IDLE` means no change is in progress; version, ids and hostnames will differ for your project.
== fail
**1. The application times out with a server selection error right after deployment.**

Its outbound address is not on the Atlas IP access list. Add the egress address or set up private connectivity, and avoid opening the list to `0.0.0.0/0`.

**2. `querySrv ENOTFOUND` when using the SRV string.**

The client's DNS cannot resolve SRV records, or the hostname is mistyped. Check with `nslookup -type=SRV _mongodb._tcp.shop.ab1cd.mongodb.net`, fix the resolver or use the standard string.

**3. A migration script fails with `not allowed to do action` or `not authorized`.**

It relies on privileges or commands Atlas does not grant, such as server-level administration. Replace them with the Atlas UI, CLI or API equivalents, and test scripts against an Atlas cluster before cutover.
== real
Small teams usually choose Atlas to avoid running upgrades and backups; organisations with strict placement or customisation needs self-host or use MongoDB's Kubernetes operator. Both still need someone who owns indexes and data models.
== quiz
? What stays your responsibility on Atlas?
+ Schema, indexes and query design
- Patching the operating system
- Replacing failed disks
= The service runs infrastructure, not your data model.
? What does an SRV connection string provide?
+ Member discovery through DNS
- Automatic index creation
- A connection without TLS
= The host list is looked up, so it need not be hardcoded.
? A new server cannot connect to Atlas but an old one can. What do you check first?
+ The IP access list
- The document size limit
- The profiler level
= Each source address must be allowed or use private networking.

@@ 10 Enterprise DBA operations
== why
Operating MongoDB at scale is routine work done safely: rolling upgrades, maintenance without downtime, capacity tracking, access reviews and incident response. The replica set makes most of it possible while the application stays online, provided changes go one member at a time and each step is verified. The DBA's job is to make those steps repeatable and to know how to reverse each one.

```mermaid
flowchart LR
  a["secondary 1"] --> b["secondary 2"] --> c["stepDown, then old primary"]
```
== concepts
- **Rolling maintenance** — Patch secondaries one by one, then step down the primary and patch it.
- **Feature compatibility version** — A setting that holds back persisted new-version features until you raise it.
- **Maintenance window headroom** — The oplog must cover the time a member is down.
- **Runbook** — Written steps, checks and rollback for a recurring operation.
- **Capacity trend** — Growth of data, indexes and connections tracked over months.
== example
Before patching a secondary, the DBA checks the version setting and oplog window, then hands over the primary role.

```javascript
rs0 [direct: primary] admin> db.adminCommand({ getParameter: 1, featureCompatibilityVersion: 1 }).featureCompatibilityVersion
{ version: '8.0' }
rs0 [direct: primary] admin> rs.printReplicationInfo()
actual oplog size
'51200 MB'
configured oplog size
'51200 MB'
log length start to end
'259200 secs (72 hrs)'
rs0 [direct: primary] admin> rs.stepDown(120)
{ ok: 1 }
```

A 72-hour window is far longer than a patch, and `stepDown` is run only once both secondaries are healthy.
== fail
**1. Writes fail for the application during a planned step down.**

The driver has retryable writes disabled or connects to a single host. Use a replica set URI, keep `retryWrites=true` and make the code retry transient errors.

**2. A rollback to the previous version is refused after an upgrade.**

The feature compatibility version was raised immediately, allowing newer data formats to be written. Leave it at the old value for a burn-in period and raise it only once the release is accepted. MongoDB does not support downgrading Community Edition binaries at all, and an Enterprise deployment whose feature compatibility version has changed needs help from MongoDB support, so plan the way back as a restore.

**3. A disk fills and a member shuts down.**

Data and index growth was not tracked. Alert on free space early, extend the volume or add a shard, and reclaim space from large deletions with `compact` or a fresh resync, one secondary at a time.
== real
DBAs schedule quarterly patching and restore drills, review users and roles with service owners and write post-incident notes that update the runbooks.
== quiz
? In a rolling upgrade, which member is done last?
+ The primary, after stepping down
- The first secondary
- Any member, all at once
= This limits disruption to one short election.
? Why delay raising the feature compatibility version?
+ To keep a downgrade path open
- To speed up elections
- To shrink the oplog
= New persisted formats are not enabled until it is raised.
? What must be checked before taking a secondary offline for hours?
+ That the oplog window exceeds the outage
- That profiling is at level 2
- That the balancer has been deleted
= Otherwise it cannot catch up on return.

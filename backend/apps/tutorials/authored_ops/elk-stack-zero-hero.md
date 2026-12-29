@@ elk-stack-zero-hero-m01-elasticsearch-cluster-topology
summary: Learn how nodes, shards and replicas fit together and read cluster health before it becomes an outage.
minutes: 35
== overview
The Elastic Stack (often still called ELK) is Elasticsearch for storage and search, Logstash for processing, Kibana for exploration, plus Beats and Elastic Agent for collection. Everything rests on the Elasticsearch cluster, so it is where to begin.

A cluster spreads each index over **shards** on several **nodes** and keeps **replica** copies on different nodes. That gives two things a single server cannot: capacity beyond one machine, and survival when a machine dies. The price is coordination. Nodes must elect a master, agree on cluster state and move data when membership changes.

A single node is fine for a laptop or a disposable test. It cannot hold replicas, and losing it loses everything since the last snapshot. Elasticsearch is also not a replacement for a transactional database: it has no multi-document transactions, and replicas are not backups.
== how
The **master-eligible** nodes elect one master, which maintains the cluster state: index definitions, mappings and where every shard lives. Elections need a majority of the voting configuration, so three master-eligible nodes tolerate one failure.

A document is routed to a **primary shard** by a hash of its routing value (by default its `_id`). The primary indexes it and forwards it to the replicas. A search is sent to one copy of every relevant shard and the results are merged.

Node roles are set with `node.roles`. Data tiers (`data_hot`, `data_warm`, `data_cold`, `data_frozen`, plus `data_content`) let indices move to cheaper hardware as they age.

| Health | Meaning | Action |
|---|---|---|
| green | all primaries and replicas allocated | none |
| yellow | all primaries, some replicas missing | data is available, redundancy is not |
| red | at least one primary missing | some data cannot be searched or written |

> [!GOTCHA] `cluster.initial_master_nodes` is only for bootstrapping a brand-new cluster. Remove it after the cluster forms; leaving it on nodes risks them forming a second cluster after data loss.
== diagram map | Roles in a small production cluster | Cluster
Master-eligible 1 :: votes and may lead
Master-eligible 2 :: votes and may lead
Master-eligible 3 :: votes and may lead
Hot data nodes :: take writes and recent searches
Warm data nodes :: hold older indices
Coordinating path :: any node routes requests
== walkthrough
Configure a node's identity and roles, then ask the cluster how it is doing and why a shard is unassigned.
== example A hot data node configuration
```yaml
cluster.name: logs-prod
node.name: es-hot-1
node.roles: [ data_hot, data_content, ingest ]
network.host: 10.0.0.21
discovery.seed_hosts: ["es-master-1", "es-master-2", "es-master-3"]
path.data: /var/lib/elasticsearch
```
== example Health and nodes
Secured clusters need `-u` and `--cacert`; they are omitted here for readability.
```bash
$ curl -s 'http://localhost:9200/_cluster/health?pretty' | grep -E 'status|unassigned_shards|number_of_nodes'
  "status" : "yellow",
  "number_of_nodes" : 1,
  "unassigned_shards" : 4,
$ curl -s 'http://localhost:9200/_cat/nodes?v&h=name,node.role,master'
name     node.role master
es-hot-1 hsi       -
```
== example Ask why a shard is not allocated
```bash
$ curl -s 'http://localhost:9200/_cluster/allocation/explain?pretty'
{
  "index" : "app-logs",
  "shard" : 0,
  "primary" : false,
  "current_state" : "unassigned",
  ...
          "decider" : "same_shard",
  ...
}
```
== fail A single-node cluster stays yellow
cause: Indices ask for one replica, and a replica is never placed on the same node as its primary.
fix: Add a data node, or set `number_of_replicas` to 0 for indices on a throwaway single node.
check: curl -s 'http://localhost:9200/_cat/shards?v&h=index,shard,prirep,state' | grep UNASSIGNED | head -2
```output
app-logs 0 r UNASSIGNED
web-logs 0 r UNASSIGNED
```
== fail Requests fail with master_not_discovered_exception
cause: Too few master-eligible nodes can reach each other to form a majority, because nodes are down or `discovery.seed_hosts` or the network is wrong.
fix: Restore a majority of the master-eligible nodes. Do not re-bootstrap an existing cluster.
check: curl -s http://localhost:9200/_cat/master
```output
{"error":{"root_cause":[{"type":"master_not_discovered_exception",...}],...},"status":503}
```
== fail Elasticsearch exits at startup over a bootstrap check
cause: Binding to a non-loopback address enables production checks; a common failure is `vm.max_map_count` being too low.
fix: Raise the kernel setting persistently on the host.
check: sysctl vm.max_map_count
```output
vm.max_map_count = 65530
```
== practice
Run a three-node cluster with containers. Create an index with three primaries and one replica, list where each shard sits, then stop one node. Watch health go yellow and return to green, and note where the copies moved. Stop a second node and explain the different behaviour.
== real
Production clusters typically use three dedicated master-eligible nodes once data nodes are busy, spread across failure zones with shard allocation awareness. Snapshots to object storage are scheduled from the start. Trouble at scale usually comes from too many small shards, which inflate cluster state and heap, or from data nodes filling unevenly until disk watermarks stop allocation.
== takeaways
- Primaries take writes first; replicas give redundancy and extra read capacity.
- A majority of master-eligible nodes must be present.
- Yellow means reduced redundancy, red means missing data.
- Replicas are not backups; take snapshots.

> [!TIP] Run allocation explain before changing anything on a red or yellow cluster. It names the exact rule that is blocking the shard.
== quiz
? A one-node cluster shows yellow. What is the reason?
+ A replica cannot live with its primary
- The node has no master role
- Snapshots are not configured
- Kibana has not connected yet
= Replicas require a second node.
? How many of three master-eligible nodes can fail while a master can still be elected?
+ One
- Two
- None
- Three
= A majority, two of three, is needed.
? What does red health mean?
+ At least one primary shard is unallocated
- One replica is missing
- Disk usage is above fifty percent
- The cluster has no hot nodes
= Data in that shard is unavailable.
? Why are replicas not a backup?
+ Deletions are replicated too
- Replicas are stored in memory
- They cannot be searched
- They hold only mappings
= A bad delete reaches every copy.
? Which tool explains an unassigned shard?
+ The cluster allocation explain API
- The cat indices listing
- The Logstash monitoring API
- The Kibana Discover view
= It reports the deciders that refused allocation.

@@ elk-stack-zero-hero-m02-index-templates-and-mappings
summary: Control field types with templates and mappings so log data is searchable, aggregatable and predictable.
minutes: 35
== overview
A **mapping** states the type of each field: `keyword` for exact values, `text` for full-text search, `date`, numeric types, `ip`, `boolean` and more. An **index template** applies settings and mappings to new indices whose names match a pattern.

This matters because a field's type cannot be changed once data is indexed. If the first document makes `status` a string, range queries on it will compare text until you reindex. **Data streams**, the usual shape for logs and metrics, depend on a template: each write goes to the newest backing index, and new backing indices take the current template.

Dynamic mapping is fine for exploring. It is a poor choice for production logs with arbitrary keys, since every new key adds a field and can grow the cluster state until indexing fails.
== how
When a document arrives with an unknown field, dynamic mapping guesses a type. A string usually becomes `text` with a `keyword` sub-field, doubling the work. Templates let you declare types in advance and restrict surprises with `"dynamic": false` (keep in the source, do not index) or `"strict"` (reject).

Composable templates are assembled from reusable **component templates**. When several index templates match, only the one with the highest `priority` applies. Elasticsearch ships built-in templates for patterns such as `logs-*-*`, so your own must have a higher priority to win.

| Type | Use for | Cannot |
|---|---|---|
| keyword | IDs, hosts, levels | match individual words |
| text | messages | aggregate or sort by default |
| long, double | sizes, durations | prefix match |
| date | timestamps | parse unexpected formats |
| flattened | unpredictable key sets | numeric ranges on subkeys |

> [!GOTCHA] Editing a template changes nothing in existing indices. For a data stream, roll it over so the next backing index picks up the change.
== diagram flow | How a new backing index gets its mapping
Component templates :: reusable settings and fields
Index template :: pattern, priority, composition
Rollover or first write :: creates the index
Mapping :: fixed types for its fields
== walkthrough
Create a template for a data stream, preview what an index would get, then write a document and check the types.
== example A template for application logs
```json
{
  "index_patterns": ["logs-shop-*"],
  "data_stream": {},
  "priority": 500,
  "template": {
    "mappings": {
      "dynamic": false,
      "properties": {
        "@timestamp": {"type": "date"},
        "log.level": {"type": "keyword"},
        "http.response.status_code": {"type": "short"},
        "client.ip": {"type": "ip"},
        "message": {"type": "text"}
      }
    }
  }
}
```
== example Install and simulate
The file above is saved as `shop-template.json`.
```bash
$ curl -s -X PUT http://localhost:9200/_index_template/logs-shop -H 'Content-Type: application/json' -d @shop-template.json
{"acknowledged":true}
$ curl -s -X POST 'http://localhost:9200/_index_template/_simulate_index/logs-shop-prod?filter_path=template.mappings'
{"template":{"mappings":{"dynamic":"false","properties":{"@timestamp":{"type":"date"},...}}}}
```
== example Write and confirm
Writing to a data stream uses `_doc` with a POST and needs `@timestamp`.
```bash
$ curl -s -X POST http://localhost:9200/logs-shop-prod/_doc -H 'Content-Type: application/json' -d '{"@timestamp":"2026-12-29T10:00:00Z","log.level":"error","http.response.status_code":502,"message":"upstream timeout"}'
{"_index":".ds-logs-shop-prod-2026.12.29-000001",...,"result":"created",...}
```
== fail Documents are rejected for a field type conflict
cause: The index mapped the field as a number and a later document sends text, for example `"status":"OK"`.
fix: Normalise the value in the pipeline or use separate fields. Changing the type needs a rollover or reindex.
check: curl -s http://localhost:9200/logs-shop-prod/_mapping/field/http.response.status_code
```output
{".ds-logs-shop-prod-...":{"mappings":{"http.response.status_code":{...,"mapping":{"status_code":{"type":"short"}}}}}}
```
== fail An aggregation on a field fails with an illegal_argument_exception
cause: The field is `text`, which has no doc values for sorting or aggregating.
fix: Aggregate on the `keyword` sub-field or map the field as `keyword`.
check: curl -s -X POST 'http://localhost:9200/app-logs/_search' -H 'Content-Type: application/json' -d '{"size":0,"aggs":{"h":{"terms":{"field":"host"}}}}'
```output
{"error":{"root_cause":[{"type":"illegal_argument_exception","reason":"Fielddata is disabled on [host] in [app-logs]. ...
```
== fail Indexing stops with a total fields limit error
cause: Dynamic mapping created a field for every unique key, such as request parameters, and reached `index.mapping.total_fields.limit` (1000 by default).
fix: Map the subtree as `flattened` or set it non-dynamic. Raising the limit only postpones the problem.
check: curl -s 'http://localhost:9200/app-logs/_field_caps?fields=*' | jq '.fields | length'
```output
1043
```
== practice
Index one document without a template into `scratch-1` and inspect the guessed mapping. Write a template that fixes three of the types and sets `dynamic: strict`, apply it to `scratch-*`, index into `scratch-2` and compare. Then send a document with an extra field and read the rejection.
== real
Teams adopting the Elastic Common Schema (ECS) get consistent field names across sources, which makes dashboards reusable. Mappings live in version control with the pipeline that produces the data, and changes are simulated before they are installed. The recurring incidents are one service logging user-defined keys, and two services using the same field name with different types.
== takeaways
- Types are fixed per index; plan them before the data arrives.
- Data streams take mappings from templates at rollover.
- Highest priority wins among index templates.
- Limit dynamic fields for unpredictable JSON.

> [!TIP] Simulate the index name before writing to it. It shows which template wins, which is quicker than discovering it from a bad mapping.
== quiz
? A string field must be used in a terms aggregation. Which mapping suits it?
+ keyword
- text
- date
- boolean
= Keyword fields have doc values for exact grouping.
? A template was updated but the field type in today's index is unchanged. Why?
+ Templates apply only to newly created indices
- Templates need a cluster restart
- Kibana caches mappings for a day
- Replicas keep the previous template
= Roll over the data stream to use the new definition.
? Two index templates match an index name. Which applies?
+ The one with the higher priority
- Both, merged in creation order
- The one created first
- Neither, and indexing fails
= Only one composable template is used.
? What does dynamic false do with an unknown field?
+ Keeps it in the source without indexing it
- Rejects the whole document
- Deletes it from the source
- Maps it as text
= strict rejects; false ignores for indexing.
? Why is uncontrolled dynamic mapping risky?
+ Field counts grow the cluster state until limits hit
- Documents become read only
- Shards cannot be replicated
- Timestamps lose precision
= Each new key becomes a mapped field.

@@ elk-stack-zero-hero-m03-logstash-pipelines-and-grok
summary: Parse raw log lines into typed fields with grok, handle failures and keep the pipeline from stalling.
minutes: 40
== overview
Logstash reads events from **inputs**, transforms them with **filters** and sends them to **outputs**. Its common job in a log pipeline is turning a line of text into fields: an IP address, a status code, a duration and a real event timestamp.

**Grok** matches text against named patterns built on regular expressions. It is the right tool for irregular, human-oriented formats. When fields are separated by a fixed delimiter, **dissect** is simpler and cheaper, and when the application can log JSON, parsing problems mostly disappear.

You do not always need Logstash. Elasticsearch ingest pipelines cover light parsing without another service to run. Logstash earns its place with several outputs, external lookups, heavy transformation or buffering between sources and the cluster.
== how
Each pipeline has inputs, a queue, worker threads that run filters and outputs in batches, and the outputs themselves. The default queue is in memory, so events in flight are lost on a crash; a **persistent queue** (`queue.type: persisted`) writes them to disk. A **dead letter queue** can keep events Elasticsearch rejects because of mapping errors.

Grok syntax is `%{PATTERN:field}`, optionally `%{PATTERN:field:int}`. With ECS compatibility (the default in current releases) field names are often written in the nested form `[source][ip]`. A failed match adds the `_grokparsefailure` tag and the event continues unparsed. The `date` filter sets `@timestamp` from the log's own time.

| Filter | Best for | Cost |
|---|---|---|
| dissect | fixed delimiters | low |
| grok | variable text | higher, regex backtracking |
| json | JSON lines | low |
| mutate | rename, convert, remove | low |

> [!GOTCHA] Without a `date` filter, `@timestamp` is the time Logstash received the line. Replaying yesterday's logs then puts them all in today's graph.
== diagram flow | One event through the pipeline
Input :: receives the raw line
Queue :: memory or persisted to disk
Filters :: grok, date, mutate
Output :: bulk request to Elasticsearch
Dead letter queue :: holds rejected events
== walkthrough
Parse an access log line, test it from standard input, then look at pipeline statistics.
== example A pipeline for an access log
```text
input { stdin {} }

filter {
  grok {
    match => { "message" => "%{IPORHOST:[source][ip]} %{WORD:[http][request][method]} %{URIPATHPARAM:[url][original]} %{NUMBER:[http][response][status_code]:int} %{NUMBER:duration_ms:int} %{TIMESTAMP_ISO8601:ts}" }
  }
  date {
    match => ["ts", "ISO8601"]
    remove_field => ["ts"]
  }
}

output { stdout { codec => rubydebug } }
```
== example Run it on one line
Saved as `access.conf`.
```bash
$ echo '203.0.113.7 GET /cart?id=9 502 1840 2026-12-29T10:15:00Z' | bin/logstash -f access.conf
...
{
     "@timestamp" => 2026-12-29T10:15:00.000Z,
    "duration_ms" => 1840,
           "http" => {
         "request" => { "method" => "GET" },
        "response" => { "status_code" => 502 }
    },
  ...
}
```
== example Check throughput and failures
The monitoring API listens on port 9600.
```bash
$ curl -s 'http://localhost:9600/_node/stats/pipelines/main?pretty' | grep -E '"(in|out|filtered)" :'
      "in" : 182000,
      "filtered" : 181990,
      "out" : 181990,
```
== fail Events arrive tagged _grokparsefailure
cause: The pattern does not match this line, often because one optional field is missing or there is an extra space.
fix: Build the pattern one field at a time in Kibana's Grok Debugger using a failing line, and add a second pattern for the variant.
check: curl -s 'http://localhost:9200/logs-*/_count?q=tags:_grokparsefailure'
```output
{"count":5213,...}
```
== fail Logstash will not start because the data directory is in use
cause: A second Logstash process, such as a manual test beside the service, uses the same `path.data`.
fix: Stop the extra process or give the test its own `--path.data` directory.
check: bin/logstash -f access.conf
```output
[FATAL] ... Logstash could not be started because there is already another instance using the configured data directory. ...
```
== fail Ingestion slows badly and CPU is high
cause: A grok pattern with several `GREEDYDATA` parts backtracks heavily on lines that do not match.
fix: Anchor the pattern with `^`, replace greedy parts with precise patterns or dissect, and check per-plugin time in the node stats.
check: curl -s 'http://localhost:9600/_node/hot_threads?human=true' | grep -m2 -i grok
== practice
Take twenty lines from a real log with at least two shapes. Write a pipeline that parses both with no `_grokparsefailure`, converts numbers to integers and sets `@timestamp` from the line. Verify with `rubydebug`, then add one malformed line and route tagged events to a separate output.
== real
Teams test pipelines with `bin/logstash --config.test_and_exit` in CI and keep sample lines next to the configuration as fixtures. Persistent queues absorb brief cluster slowdowns. The frequent failure in practice is an application upgrade changing its log format, so an alert on the parse-failure rate pays for itself. Where possible, teams push applications toward structured JSON and delete grok rules.
== takeaways
- Prefer JSON, then dissect, then grok.
- Set the event time with the date filter.
- Parse failures are tags, not crashes; monitor them.
- Persisted queues protect in-flight events.

> [!TIP] Keep the original `message` until the parser has run cleanly in production. You cannot re-parse what you removed.
== quiz
? All replayed logs appear at the time of replay. What is missing?
+ A date filter for the log's timestamp
- A persistent queue
- A second worker thread
- A dead letter queue
= @timestamp defaults to receipt time.
? A format with fixed delimiters parses slowly with grok. What is better?
+ The dissect filter
- A longer GREEDYDATA pattern
- More output plugins
- A stdin codec
= Dissect splits without regular expressions.
? What happens to an event grok cannot match?
+ It continues with a failure tag
- It is dropped silently
- The pipeline stops
- It returns to the input
= The default adds _grokparsefailure.
? What protects queued events across a Logstash crash?
+ A persisted queue
- A larger batch size
- A higher worker count
- The rubydebug codec
= The memory queue is lost with the process.
? Why anchor a grok pattern?
+ Non-matching lines fail quickly
- It enables JSON parsing
- It changes field types
- It encrypts the output
= Without an anchor the engine retries from many positions.

@@ elk-stack-zero-hero-m04-kibana-dashboards-and-discover
summary: Search logs with KQL in Discover, build panels that answer operational questions and avoid misleading graphs.
minutes: 35
== overview
Kibana is the interface to Elasticsearch. **Discover** shows individual documents with filtering and field statistics. **Lens** builds charts by dragging fields, and **dashboards** arrange panels that share a time range and filters. A **data view** tells Kibana which indices or data streams to query and which field is the timestamp.

The point is to shorten the path from "something is wrong" to the lines that explain it. A good dashboard answers a specific question, such as whether the error rate of checkout rose after a deploy, and lets you click through to documents.

A dashboard is not an alerting system on its own; nobody is watching at night, so use rules for that. It is also a poor place for thirty panels "just in case", since every panel is a query against your cluster.
== how
Kibana sends queries to Elasticsearch and stores dashboards, data views and visualisations as **saved objects** in its own system indices, organised into **spaces**. Panels run when opened or refreshed, limited by the global time picker.

**KQL** is the default query bar language. `field : value` filters, `and`, `or`, `not` combine, `*` is a wildcard, and ranges use `>`, `>=`. KQL filters but does not transform. **ES|QL** is a piped language for transforming and aggregating, available from Discover.

| Need | Tool |
|---|---|
| read individual events | Discover |
| chart a metric over time | Lens |
| share a fixed view | dashboard |
| compute new columns ad hoc | ES QL |
| page someone | alerting rule |

> [!GOTCHA] A data view built on the wrong time field, or a browser set to another time zone, makes recent data appear to be missing or in the future. Check the time picker and field first.
== diagram layers | What a panel depends on
Dashboard :: time range and filters
Panel :: a Lens or saved search
Data view :: index pattern and time field
Elasticsearch :: runs the aggregation
== walkthrough
Filter in Discover with KQL, then aggregate with ES|QL, then create a data view through the API so it can be versioned.
== example KQL for failing checkout requests
```text
service.name : "checkout" and http.response.status_code >= 500 and not url.path : "/health*"
```
== example ES|QL error counts per service
The same query can be run through the API.
```bash
$ curl -s -X POST 'http://localhost:9200/_query?format=txt' -H 'Content-Type: application/json' -d '{"query":"FROM logs-* | WHERE log.level == \"error\" | STATS errors = COUNT(*) BY service.name | SORT errors DESC | LIMIT 3"}'
    errors     |service.name
---------------+---------------
1204           |checkout
310            |payments
12             |search
```
== example Create a data view as code
```bash
$ curl -s -X POST http://localhost:5601/api/data_views/data_view -H 'kbn-xsrf: true' -H 'Content-Type: application/json' -d '{"data_view":{"title":"logs-shop-*","timeFieldName":"@timestamp"}}'
{"data_view":{"id":"...","title":"logs-shop-*","timeFieldName":"@timestamp",...}}
```
== fail Discover shows no results although documents are indexed
cause: The time range does not include the events, the data view pattern does not match, or `@timestamp` carries a wrong time zone.
fix: Widen the range to the last year, check the pattern, then fix the parsing of timestamps.
check: curl -s 'http://localhost:9200/logs-shop-*/_search?size=1&sort=@timestamp:desc&filter_path=hits.hits._source.@timestamp'
```output
{"hits":{"hits":[{"_source":{"@timestamp":"2027-01-02T03:00:00.000Z"}}]}}
```
== fail A new field is not offered in the Lens field list
cause: The field is not mapped (for example `dynamic: false`), or the data view has not refreshed its field list.
fix: Map the field in the template and roll over, then refresh the data view.
check: curl -s 'http://localhost:9200/logs-shop-*/_field_caps?fields=cart.size'
```output
{"indices":[".ds-logs-shop-prod-2026.12.29-000001"],"fields":{}}
```
== fail Kibana shows "Kibana server is not ready yet"
cause: Kibana cannot reach Elasticsearch, authentication failed, or its system indices are not yet available.
fix: Read the Kibana log for the first error and fix connectivity, credentials or cluster health.
check: curl -s http://localhost:5601/api/status | head -c 120
== practice
Build a dashboard with three panels for one service: requests over time split by status class, the five slowest URL paths by median duration, and a saved search of errors. Add a filter control for environment. Success is that a colleague can find the failing path of an injected error using only the dashboard.
== real
Teams export dashboards as saved objects into Git and import them per space, because hand-edited production dashboards drift. The most useful ones are small and tied to an on-call question. Slow dashboards usually come from long default time ranges, high-cardinality terms panels and auto-refresh left running on wall screens.
== takeaways
- A data view defines what is searched and which time it uses.
- KQL filters; ES|QL transforms and aggregates.
- Every panel is cluster load.
- Check time range and mappings before suspecting lost data.

> [!TIP] Put the deploy time on the dashboard as an annotation. Most "what changed" questions end there.
== quiz
? Data is indexed but Discover is empty. What do you check first?
+ The time picker and the time field
- The number of replicas
- The Logstash worker count
- The dashboard colour settings
= Events outside the range are not shown.
? Which tool computes a grouped count with a pipeline of commands?
+ ES|QL
- KQL
- The data view
- A saved object export
= KQL only filters.
? A field exists in documents but not in the field list. What is a likely reason?
+ It is not mapped in the index
- Kibana hides numeric fields
- The dashboard has no time filter
- Discover limits to ten fields
= Unmapped fields are not searchable or aggregatable.
? Why keep dashboards small?
+ Each panel adds query load and noise
- Kibana limits dashboards to four panels
- Elasticsearch cannot run parallel queries
- Saved objects cannot exceed one page
= Each panel queries the cluster.
? What tells the team about a problem overnight?
+ An alerting rule
- A wall dashboard
- A saved search
- A data view
= Rules notify without anyone watching.

@@ elk-stack-zero-hero-m05-beats-and-elastic-agent
summary: Ship logs reliably with Filebeat or Elastic Agent and understand how they remember what was already sent.
minutes: 40
== overview
Collectors run next to the data and forward it. **Beats** are single-purpose shippers such as Filebeat for files and Metricbeat for metrics. **Elastic Agent** is one agent that runs those collection capabilities under one policy, managed centrally through **Fleet** in Kibana or configured standalone.

The hard problems of shipping are not reading a file. They are resuming after a restart without duplicates, surviving log rotation, keeping multi-line stack traces together and slowing down safely when the destination is unavailable.

Choose Elastic Agent with Fleet for many hosts that need consistent integrations. Filebeat remains reasonable for a few hosts or a container image where a small YAML file is easier to review. If your organisation already standardises on OpenTelemetry collectors, adding a second agent needs a reason.
== how
Filebeat's `filestream` input follows files and records progress in a **registry**. It identifies a file by a fingerprint of its content (the default since 9.0), so renames by rotation do not look like new data. Each input needs a unique `id`; changing it can re-read everything.

Delivery is at-least-once: an offset advances only after the output acknowledges. A crash between acknowledgement and saving can resend events. If the output blocks, Filebeat stops reading, so the files themselves act as the buffer, until rotation deletes them.

| | Filebeat | Elastic Agent |
|---|---|---|
| configuration | local YAML | Fleet policy or standalone YAML |
| scope | logs | logs, metrics, more |
| upgrades | your tooling | Fleet can drive them |
| parsing | processors, ingest pipelines | integration pipelines |

> [!GOTCHA] The `log` input was disabled in Filebeat 9. Old configurations need `filestream`, and running both on the same files duplicates events.
== diagram flow | From file to index
Log file :: application appends lines
filestream :: reads and joins multiline
Registry :: stores acknowledged offsets
Output :: Elasticsearch or Logstash
== walkthrough
Configure a filestream input with multiline handling, test configuration and connectivity, then see the Agent equivalent commands.
== example Filebeat for a Java service
```yaml
filebeat.inputs:
  - type: filestream
    id: payments-app
    paths: ["/var/log/payments/*.log"]
    parsers:
      - multiline:
          type: pattern
          pattern: '^\d{4}-\d{2}-\d{2}'
          negate: true
          match: after
output.elasticsearch:
  hosts: ["https://es.example.com:9200"]
  api_key: "${ES_API_KEY}"
```
== example Test before starting
```bash
$ filebeat test config -c /etc/filebeat/filebeat.yml
Config OK
$ filebeat test output -c /etc/filebeat/filebeat.yml
elasticsearch: https://es.example.com:9200...
  ...
  talk to server... OK
```
== example Enrol an Elastic Agent in Fleet
The URL and token come from Fleet in Kibana.
```bash
$ sudo ./elastic-agent install --url=https://fleet.example.com:8220 --enrollment-token=EXAMPLEtoken==
...
Successfully enrolled the Elastic Agent.
$ sudo elastic-agent status
...
```
== fail Every restart or config change resends old lines
cause: The input `id` changed or the registry under the data path was not persisted, common in containers without a volume.
fix: Keep a stable `id` and mount the data directory on persistent storage.
check: docker inspect -f '{{ range .Mounts }}{{ .Destination }} {{ end }}' filebeat
```output
/var/log/payments /usr/share/filebeat/filebeat.yml
```
== fail Stack traces appear as one document per line
cause: No multiline parser, or a pattern that does not match how a new record begins.
fix: Define the start of a record, here a date at column one, and attach other lines to the previous one.
check: curl -s 'http://localhost:9200/filebeat-*/_search?q=message:%22at+com.example%22&size=1&filter_path=hits.hits._source.message'
```output
{"hits":{"hits":[{"_source":{"message":"\tat com.example.Pay.charge(Pay.java:42)"}}]}}
```
== fail A second Filebeat refuses to start
cause: Another instance holds the lock on the same data directory.
fix: Use the service that is already running, or give the test instance a separate `--path.data`.
check: filebeat -e -c test.yml
```output
Exiting: data path already locked by another beat. Please make sure that multiple beats are not sharing the same data path (path.data)
```
== practice
Ship a rotating log file that contains multi-line exceptions. Restart Filebeat mid-stream and count documents against source records to measure duplicates or gaps. Then stop Elasticsearch for two minutes while writing, start it again and confirm that everything arrives. Finally rotate aggressively during an outage and observe what is lost.
== real
Fleet makes hundreds of hosts manageable, but a bad policy then reaches all of them, so teams stage policy changes on a canary group. Collectors are given API keys with write-only privileges. The usual surprises are containers losing their registry, log rotation faster than the outage, and one debug-level service producing most of the volume.
== takeaways
- The registry is what makes restarts safe.
- Delivery is at-least-once; design for possible duplicates.
- Multiline rules belong at the collector.
- Rotation limits how long an outage you can absorb.

> [!TIP] Size log rotation from your worst expected output outage, not from disk tidiness.
== quiz
? Filebeat restarted in a container and re-sent everything. Why?
+ The registry was not persisted
- The output used TLS
- The multiline pattern was wrong
- The index had replicas
= Without saved offsets it starts from the beginning.
? What happens when the output is unreachable?
+ Reading pauses and resumes later
- Events are discarded at once
- Filebeat deletes the source files
- Offsets advance anyway
= Offsets move only on acknowledgement.
? Why must each filestream input have a unique id?
+ It keys the saved state for that input
- It names the destination index
- It selects the TLS certificate
- It sets the multiline pattern
= State is tracked per input id.
? Where should multi-line exceptions be joined?
+ At the collector reading the file
- In the Kibana data view
- In the index template
- In the replica shard
= Once split into events they are hard to rejoin.
? What does Fleet add over standalone agents?
+ Central policies and upgrades
- Exactly-once delivery
- A replacement for Elasticsearch
- Automatic log format changes by applications
= Fleet manages agents from Kibana.

@@ elk-stack-zero-hero-m06-ilm-and-retention-policies
summary: Automate rollover, tiering and deletion with ILM so clusters do not fill and shards stay a sensible size.
minutes: 40
== overview
Logs grow without end; disks do not. **Index lifecycle management (ILM)** moves indices through phases (hot, warm, cold, frozen, delete) and performs actions such as rollover, shrinking, force merging, moving to cheaper nodes and deleting.

The unit of deletion is an index. Deleting documents one by one is expensive and frees space only after merges, while dropping an index is immediate. That is why time-series data is written through data streams that roll over to new backing indices.

For simple keep-for-N-days needs, a **data stream lifecycle** setting is less to configure than ILM. ILM is for when you need tiers, snapshots as storage or specific shard management. Neither is a backup: deletion is final unless snapshots exist.
== how
The policy is attached through the index template. **Rollover** creates a new write index when a condition is met, such as `max_primary_shard_size` or `max_age`; `min_age` of later phases counts from rollover, not from creation.

The master checks policies periodically (every 10 minutes by default), so actions are not instant. Warm and later phases migrate to nodes with the matching data tier role automatically. A step that fails leaves the index in an `ERROR` step until the cause is fixed and it is retried.

| Phase | Typical actions | Hardware |
|---|---|---|
| hot | rollover, priority | fast disks |
| warm | shrink, force merge | denser nodes |
| cold | fewer replicas or searchable snapshot | cheap |
| delete | wait for snapshot, delete | none |

> [!GOTCHA] With `min_age: 30d` in the delete phase and rollover after up to 7 days, a document can live up to 37 days. Account for that when retention is a legal limit.
== diagram flow | A backing index over time
Hot :: writable until rollover
Warm :: read only, merged
Cold :: rarely searched
Delete :: index removed
== walkthrough
Define a policy, attach it through the template settings, and inspect where an index is in its lifecycle.
== example A four-phase policy
```json
{
  "policy": {
    "phases": {
      "hot": {"actions": {"rollover": {"max_primary_shard_size": "50gb", "max_age": "7d"}}},
      "warm": {"min_age": "3d", "actions": {"forcemerge": {"max_num_segments": 1}}},
      "cold": {"min_age": "10d", "actions": {"set_priority": {"priority": 0}}},
      "delete": {"min_age": "30d", "actions": {"delete": {}}}
    }
  }
}
```
== example Install it and reference it
Add `"settings": {"index.lifecycle.name": "logs-shop-30d"}` to the template of the data stream.
```bash
$ curl -s -X PUT http://localhost:9200/_ilm/policy/logs-shop-30d -H 'Content-Type: application/json' -d @policy.json
{"acknowledged":true}
```
== example Explain an index
```bash
$ curl -s 'http://localhost:9200/logs-shop-prod/_ilm/explain?filter_path=indices.*.phase,indices.*.action,indices.*.step,indices.*.age'
{"indices":{".ds-logs-shop-prod-2026.12.22-000004":{"age":"6.9d","phase":"hot","action":"rollover","step":"check-rollover-ready"}}}
```
== fail An index is stuck in the ERROR step about a rollover alias
cause: A plain index uses a policy with rollover but has no `index.lifecycle.rollover_alias`, or it was not created as part of a data stream.
fix: Use a data stream, or create the alias with `is_write_index` and set the setting, then retry.
check: curl -s 'http://localhost:9200/app-000001/_ilm/explain?filter_path=indices.*.step,indices.*.step_info.reason'
```output
{"indices":{"app-000001":{"step":"ERROR","step_info":{"reason":"setting [index.lifecycle.rollover_alias] for index [app-000001] is empty or not defined"}}}}
```
== fail Indices do not move to warm nodes
cause: No node has the `data_warm` role, so allocation has nowhere to go.
fix: Add warm nodes or remove the warm phase.
check: curl -s 'http://localhost:9200/_cat/nodes?h=name,node.role'
```output
es-hot-1 hs
es-hot-2 hs
```
== fail Writes are blocked by the flood-stage watermark
cause: Retention is longer than the disks can hold, so deletion did not run in time.
fix: Delete the oldest backing indices by hand to recover, then shorten the delete age or add capacity.
check: curl -s -X POST http://localhost:9200/logs-shop-prod/_doc -H 'Content-Type: application/json' -d '{"@timestamp":"2026-12-29T00:00:00Z"}'
```output
{"error":{..."type":"cluster_block_exception","reason":"index [...] blocked by: [TOO_MANY_REQUESTS/12/disk usage exceeded flood-stage watermark, index has read-only-allow-delete block];"}...
```
== practice
In a test cluster set `indices.lifecycle.poll_interval` to `10s`, create a policy with rollover at `max_docs: 100` and delete after five minutes, and attach it to a data stream. Index a few hundred documents, watch backing indices appear and disappear with the explain API, then restore the poll interval.
== real
Teams define a few retention classes (short for debug, medium for application logs, long for audit) and map data streams to them instead of inventing a policy per service. Shard size targets of a few tens of gigabytes keep recovery and search reasonable. Compliance deletes need the arithmetic of rollover plus delete age, and snapshot retention counts too.
== takeaways
- Delete whole indices, not documents.
- Phase ages count from rollover.
- Tiers need nodes with matching roles.
- ILM errors wait for a fix and retry.

> [!TIP] Check `_ilm/explain` with `only_errors=true` on a schedule. A stuck policy is silent until the disk fills.
== quiz
? Rollover max_age is 7d and delete min_age is 30d. What is the oldest a document can be at deletion, roughly?
+ 37 days
- 30 days
- 23 days
- 7 days
= Delete age is measured from rollover.
? Why delete by index instead of by query?
+ It frees space immediately and cheaply
- Delete by query is unsupported
- Documents cannot be removed individually
- It keeps replicas intact
= Per-document deletes need merges to reclaim space.
? A warm phase exists but nothing moves. What is likely missing?
+ Nodes with the data_warm role
- A Kibana data view
- A Logstash output
- A second master
= Allocation needs a matching tier.
? An index is in the ERROR step after you fix the cause. What next?
+ Retry the policy step
- Restart every node
- Delete the policy
- Reindex all data
= The ILM retry API resumes the step.
? When is a data stream lifecycle enough?
+ When you only need to keep data for a set time
- When you need four hardware tiers
- When you need searchable snapshots
- When you need cross-cluster search
= It covers simple retention.

@@ elk-stack-zero-hero-m07-security-and-rbac
summary: Secure the stack with TLS, roles and API keys, and restrict who can read which logs and fields.
minutes: 45
== overview
Log clusters contain credentials pasted into messages, customer identifiers and a detailed picture of your systems. Elasticsearch security covers **authentication** (who you are), **authorisation** (what you may do, through roles) and **encryption** on the HTTP and transport layers. Recent versions enable it by default on a new installation.

Role-based access control limits users to indices, and optionally to particular documents and fields. Machines should use **API keys** scoped to what they do, so a stolen shipper key cannot read anything.

Turning security off to "get it working" is the mistake that leaves clusters open to the internet. And field-level restrictions are not a substitute for keeping secrets out of logs: privileged users and snapshots still contain them.
== how
A role lists cluster privileges, index privileges on name patterns, and Kibana feature privileges per space. Users receive roles directly or through **role mappings** from SAML, OIDC or LDAP groups. Privileges add up: there is no deny, so a broad role granted elsewhere cancels a narrow one.

The transport layer between nodes requires TLS with certificates so that a stranger cannot join. The HTTP layer should use TLS for clients. Document-level and field-level security depend on your licence tier.

| Actor | Credential | Privileges |
|---|---|---|
| Filebeat | API key | create documents on its streams |
| Logstash | API key or user | write and create indices it needs |
| analyst | SSO role | read, Discover in one space |
| admin | individual account | manage cluster |

> [!GOTCHA] The `elastic` superuser should not appear in any shipper or dashboard configuration. One leaked config file then gives away the whole cluster.
== diagram layers | Checks on a request
TLS :: encrypts the connection
Authentication :: API key, password or SSO token
Roles :: cluster and index privileges
Document and field rules :: narrow what is returned
Audit log :: records security events
== walkthrough
Create a read role and a write-only API key, then prove the key cannot read.
== example A role for one team's logs
```json
{
  "indices": [
    {
      "names": ["logs-shop-*"],
      "privileges": ["read", "view_index_metadata"],
      "field_security": {"grant": ["*"], "except": ["client.ip", "user.email"]}
    }
  ]
}
```
== example Create a write-only API key
```bash
$ curl -s -u elastic --cacert ca.crt -X POST https://es.example.com:9200/_security/api_key -H 'Content-Type: application/json' -d '{"name":"filebeat-shop","role_descriptors":{"w":{"index":[{"names":["logs-shop-*"],"privileges":["create_doc","auto_configure"]}]}}}'
Enter host password for user 'elastic':
{"id":"VuaCfGcBCdbkQm-e5aOx","name":"filebeat-shop","api_key":"<the-secret>","encoded":"<base64-of-id:api_key>"}
```
== example The key cannot search
```bash
$ curl -s --cacert ca.crt -H "Authorization: ApiKey $ENCODED" https://es.example.com:9200/logs-shop-prod/_search
{"error":{"root_cause":[{"type":"security_exception","reason":"action [indices:data/read/search] is unauthorized for API key id [VuaCfGcBCdbkQm-e5aOx] ..."}],...},"status":403}
```
== fail A shipper is refused with 403 on bulk writes
cause: The role or key covers a different index pattern, or lacks the create privilege for the data stream.
fix: Grant the privileges on the exact pattern written, then issue a new key.
check: curl -s --cacert ca.crt -H "Authorization: ApiKey $ENCODED" https://es.example.com:9200/_security/_authenticate
```output
{"username":"elastic",...,"authentication_type":"api_key",...}
```
== fail Clients report an untrusted certificate
cause: The cluster uses its own CA, which the client does not trust.
fix: Give the client the CA certificate. Do not disable verification.
check: curl -s https://es.example.com:9200
```output
curl: (60) SSL certificate problem: unable to get local issuer certificate
```
== fail A user sees more data than the role you gave
cause: Another role or role mapping also applies, and privileges are the union of all of them.
fix: List the user's effective roles and remove the broad one.
check: curl -s -u analyst --cacert ca.crt https://es.example.com:9200/_security/_authenticate
```output
{"username":"analyst","roles":["shop_reader","superuser"],...}
```
== practice
Create a space and a role limited to one data stream, plus a user with it. Verify that the user sees only that stream in Discover. Create a write-only API key for Filebeat and prove with two requests that it can write and cannot read. Then add a second role that grants `logs-*` and watch the restriction disappear.
== real
Organisations connect single sign-on and map groups to a small set of roles kept in code. API keys are given expiry dates and an owner, and unused ones are invalidated. Audit logging is enabled where regulation requires it. The exposure that reaches the news is usually a cluster or Kibana reachable from the internet with security disabled or a default password.
== takeaways
- Give machines scoped API keys.
- Privileges accumulate; there is no deny.
- Use TLS on transport and HTTP.
- Field rules do not remove secrets from storage.

> [!TIP] Call `_security/_authenticate` with the exact credential in question. It settles who the cluster thinks is calling.
== quiz
? A user has a narrow role and also a broad one. What can they read?
+ Everything either role allows
- Only the intersection
- Only the narrow role's data
- Nothing until one is removed
= Roles are additive.
? Which privileges suit a log shipper?
+ Creating documents on its own streams
- Full superuser access
- Read access to all indices
- Cluster management
= Least privilege limits the damage of a leak.
? curl reports an issuer certificate problem. What is the right fix?
+ Supply the cluster's CA certificate
- Use the insecure flag permanently
- Disable security on the cluster
- Change to port 9300
= The client must trust the signing CA.
? Why does the transport layer require TLS?
+ To stop unauthorised nodes joining and reading traffic
- To speed up indexing
- To enable Lens charts
- To compress snapshots
= Transport carries cluster traffic.
? Does field-level security delete a password that was logged?
+ No, it only hides the field from that role
- Yes, at index time
- Yes, after rollover
- Only in replica shards
= The data remains stored.

@@ elk-stack-zero-hero-m08-cross-cluster-search
summary: Query several clusters from one place, secure the connection and handle a remote that is down.
minutes: 40
== overview
**Cross-cluster search (CCS)** lets one cluster search indices held by others without copying them. You write `eu:logs-*` beside local index names, and results merge.

It solves cases where data must stay where it is produced: regional clusters for data residency or network cost, separate clusters for separate teams, or a security team that searches them all. It avoids one giant cluster that fails or upgrades as a unit.

It is not replication: if the remote is down, its data is unavailable. Use cross-cluster replication or snapshots for copies. CCS also adds latency and ties clusters to version compatibility rules, so do not use it merely to organise indices that could live in one cluster.
== how
The local cluster (the one you query) registers each remote under an alias. In **sniff** mode it connects to several remote nodes directly; in **proxy** mode it connects through one address such as a load balancer. Two security models exist: certificate trust over the transport port (9300), and the API key model, where the remote opens a dedicated remote cluster server port (9443 by default) and the local cluster holds a cross-cluster API key in its keystore.

With `skip_unavailable: true`, the default since 8.15, an unreachable remote is skipped and the response says so in `_clusters`. With false, the whole search fails.

| Setting | Effect |
|---|---|
| mode sniff | many connections, needs node reachability |
| mode proxy | one endpoint, works through load balancers |
| skip_unavailable true | partial results, silently smaller |
| skip_unavailable false | error if the remote is missing |

> [!GOTCHA] A skipped cluster returns a successful response with fewer hits. A dashboard or alert that ignores `_clusters` will report a quiet region when it is really an unreachable one.
== diagram map | One search, several clusters | Local cluster
Kibana :: sends the query
Local indices :: searched directly
eu remote :: searched over the connection
us remote :: searched over the connection
Merged result :: with a cluster summary
== walkthrough
Register a remote in proxy mode, check the connection, then search it and read the cluster summary.
== example Register a remote with an API key
On the local cluster, after adding `cluster.remote.eu.credentials` to the keystore.
```bash
$ curl -s -X PUT http://localhost:9200/_cluster/settings -H 'Content-Type: application/json' -d '{"persistent":{"cluster.remote.eu.mode":"proxy","cluster.remote.eu.proxy_address":"eu-es.example.com:9443"}}'
{"acknowledged":true,...}
$ curl -s 'http://localhost:9200/_remote/info?filter_path=eu.connected,eu.mode,eu.skip_unavailable'
{"eu":{"connected":true,"mode":"proxy","skip_unavailable":true}}
```
== example Search local and remote together
```bash
$ curl -s 'http://localhost:9200/logs-*,eu:logs-*/_count?q=log.level:error'
{"count":1843,"_shards":{...},"_clusters":{"total":2,"successful":2,"skipped":0,...}}
```
== example The key that the remote issues
Run on the remote cluster; store the returned `encoded` value in the local keystore.
```json
{
  "name": "from-central",
  "access": {
    "search": [ {"names": ["logs-*"]} ]
  }
}
```
== fail Results suddenly shrink and the response is still 200
cause: A remote is unreachable and was skipped.
fix: Restore connectivity; make checks read `_clusters.skipped`, or set `skip_unavailable: false` where partial answers are unacceptable.
check: curl -s 'http://localhost:9200/_remote/info?filter_path=*.connected'
```output
{"eu":{"connected":false}}
```
== fail The remote never connects
cause: The address points at the wrong port for the security model, or a firewall blocks it. API key connections use the remote cluster server port, not 9200.
fix: Enable `remote_cluster_server.enabled` on the remote and open its port.
check: nc -zv eu-es.example.com 9443
```output
nc: connect to eu-es.example.com port 9443 (tcp) failed: Connection refused
```
== fail A search is rejected with a security_exception for remote data
cause: The cross-cluster key does not cover the index pattern, or the user's local role lacks remote index privileges.
fix: Widen the key's `access` on the remote and grant `remote_indices` to the role on the local cluster.
check: curl -s -u analyst 'http://localhost:9200/eu:audit-logs/_search?size=0'
```output
{"error":{"root_cause":[{"type":"security_exception",...
```
== practice
Run two single-node clusters and connect one to the other. Index different documents in each, count across both, then stop the remote and repeat the count with `skip_unavailable` true and then false. Record the difference in status code and in `_clusters`.
== real
Central teams often keep Kibana on a small local cluster and leave data in regional ones. They monitor remote connectivity separately and state on dashboards which regions are included. Performance depends on the slowest remote, so long ranges across oceans are slow. Version upgrades are planned with the compatibility matrix in hand, local and remote together.
== takeaways
- CCS searches in place and does not copy data.
- API key mode uses its own server port.
- Skipped remotes make results partial without failing.
- Privileges are needed on both sides.

> [!TIP] For alerts over remote data, decide explicitly whether a missing cluster should raise an error. The default favours availability over completeness.
== quiz
? A remote is down and the search still succeeds with fewer hits. Which setting explains it?
+ skip_unavailable is true
- number_of_replicas is zero
- The mode is sniff
- The local cluster is red
= Unavailable remotes are skipped and noted in _clusters.
? How do you detect that results are partial?
+ Inspect the _clusters section of the response
- Check the Logstash queue
- Read the index template
- Count local shards only
= It reports successful and skipped clusters.
? Which port does API key based CCS use by default on the remote?
+ 9443
- 9200
- 5601
- 5044
= It is the remote cluster server port.
? When is proxy mode preferable?
+ When remote nodes are only reachable through one address
- When there is no network between clusters
- When data must be copied locally
- When security is disabled
= Sniff mode needs direct node access.
? Which feature gives you a copy that survives a remote outage?
+ Cross-cluster replication
- Cross-cluster search
- A Kibana space
- A data view
= Replication keeps follower indices locally.

@@ elk-stack-zero-hero-m09-performance-tuning
summary: Find indexing and search bottlenecks and tune shards, bulk requests, refresh and mappings from measurements.
minutes: 45
== overview
Elasticsearch performance problems nearly always trace to a few causes: too many or too large shards, small or oversized bulk requests, mappings that index more than anyone queries, expensive queries, or hardware that is simply full. Tuning means finding which one applies.

Indexing and search pull in opposite directions. A longer refresh interval and fewer replicas help ingestion; they delay visibility and reduce read capacity and safety. State the goal first: documents per second, query latency or cost.

Do not copy settings from a blog. Heap, thread pool and merge settings are usually right by default, and overriding them often makes things worse. Measure, change one thing, measure again.
== how
A bulk request is split by shard. Writes go to an in-memory buffer and the **translog** (for durability); a **refresh** (every second by default on actively searched indices) makes them searchable as new **segments**, and background **merges** combine segments. Full queues cause rejections with status 429, which clients must retry with backoff.

Heap holds working memory and the filesystem cache holds index data, so give the heap no more than about half the RAM and leave the rest to the cache. Let Elasticsearch size the heap automatically unless you have evidence.

| Lever | Helps | Costs |
|---|---|---|
| longer refresh_interval | indexing | delayed visibility |
| larger bulk (a few MB) | indexing | memory per request |
| fewer, larger shards | heap, search overhead | less parallelism |
| keyword instead of text | storage, indexing | no full-text match |
| force merge old indices | search | heavy IO |

> [!GOTCHA] Force merging an index that still receives writes creates huge segments that merge poorly later. Only merge indices that are finished.
== diagram flow | What a bulk request goes through
Coordinating node :: splits by shard
Write thread pool :: queues the operations
Buffer and translog :: durable, not yet searchable
Refresh :: creates searchable segments
Merge :: compacts segments later
== walkthrough
Look for rejections and uneven shards, change a refresh interval, then profile a slow query.
== example Rejections and shard sizes
```bash
$ curl -s 'http://localhost:9200/_cat/thread_pool/write?v&h=node_name,active,queue,rejected'
node_name active queue rejected
es-hot-1       8   512    24811
es-hot-2       1     0        0
$ curl -s 'http://localhost:9200/_cat/shards/logs-*?v&h=index,shard,prirep,store,node&s=store:desc' | head -3
index                                  shard prirep store node
.ds-logs-shop-prod-2026.12.29-000009   0     p      88gb  es-hot-1
...
```
== example Relax refresh on a heavy stream
Put the same setting in the template so new backing indices keep it.
```bash
$ curl -s -X PUT http://localhost:9200/logs-shop-prod/_settings -H 'Content-Type: application/json' -d '{"index.refresh_interval":"30s"}'
{"acknowledged":true}
```
== example Profile a slow search
```bash
$ curl -s 'http://localhost:9200/logs-shop-*/_search' -H 'Content-Type: application/json' -d '{"profile":true,"size":0,"query":{"wildcard":{"message":"*timeout*"}}}' | jq '.took'
4820
```
== fail Clients receive es_rejected_execution_exception
cause: The write queue on one or more nodes is full, often a hot spot where one shard takes all the writes.
fix: Retry with backoff, spread the write index over more primaries on more nodes, and reduce concurrency.
check: curl -s 'http://localhost:9200/_cat/thread_pool/write?h=node_name,rejected'
```output
es-hot-1 24811
es-hot-2 0
```
== fail Searches fail with circuit_breaking_exception
cause: A request would push memory past a breaker limit, typically huge aggregations over high-cardinality fields.
fix: Narrow the range, reduce bucket counts, and fix oversharding before adding memory.
check: curl -s 'http://localhost:9200/_nodes/stats/breaker?filter_path=nodes.*.breakers.parent.tripped'
```output
{"nodes":{"q1":{"breakers":{"parent":{"tripped":37}}}}}
```
== fail Creating a new index is refused because of the open shard limit
cause: The cluster reached `cluster.max_shards_per_node` (1000 per non-frozen data node by default) with many tiny indices.
fix: Roll over by size instead of daily per service, shrink or delete old indices; raising the limit treats the symptom.
check: curl -s 'http://localhost:9200/_cluster/health?filter_path=active_shards,number_of_data_nodes'
```output
{"number_of_data_nodes":3,"active_shards":2998}
```
== practice
Index the same million documents three times: with bulk size 100, with 5 MB bulks, and with 5 MB bulks plus a 30s refresh. Record the time of each and explain the differences. Then run a leading-wildcard search and a `match` query for the same word and compare `took`.
== real
Operators follow a few trends: indexing latency, rejections, heap pressure, disk use and query latency percentiles. Most large wins come from fewer shards, dropping unused fields and stopping one query pattern, such as leading wildcards in a popular dashboard. Capacity tests with real documents beat any sizing formula.
== takeaways
- Measure where the queue forms before tuning.
- Shard count and size drive much of the cost.
- Refresh interval trades visibility for throughput.
- 429 means back off and retry.

> [!TIP] The slow log for searches and indexing names the offending requests; set thresholds before the next incident.
== quiz
? Only one node rejects writes. What is the likely cause?
+ A shard hot spot on that node
- Kibana is set to auto refresh
- The cluster has too many masters
- Snapshots are disabled
= Load is concentrated on shards it holds.
? What does a longer refresh interval trade away?
+ How quickly new documents become searchable
- Durability of acknowledged writes
- Replica count
- Mapping accuracy
= The translog still protects writes.
? Why leave about half of RAM outside the heap?
+ The filesystem cache serves index data
- The JVM cannot use more than half
- Replicas live only there
- Kibana reserves it
= Search speed depends on the cache.
? A client gets 429 responses. What should it do?
+ Retry with backoff
- Retry immediately in a loop
- Drop the documents silently
- Switch to single-document requests
= Rejections are back-pressure.
? Which index is safe to force merge?
+ One that no longer receives writes
- The current write index
- Any index during peak load
- A data view
= Merging active indices harms later merging.

@@ elk-stack-zero-hero-m10-enterprise-log-analytics
summary: Design a multi-team log platform with data stream naming, cost tiers, snapshots and tested recovery.
minutes: 45
== overview
An enterprise log platform serves many teams with one operating model: how data arrives, how it is named, who may see it, how long it is kept, what it costs and how it comes back after a disaster. Earlier modules give the parts; the design joins them.

The central decision is standardisation. Shared field names (ECS), a data stream naming scheme and a few retention classes let one set of dashboards, roles and policies serve everyone. Without them each new team is a bespoke project.

A central platform is not automatically right. Very different security or residency needs may call for separate clusters joined by cross-cluster search. And not all data deserves indexing: debug output and rarely read archives can go to cheaper storage.
== how
Data streams follow `type-dataset-namespace`, for example `logs-nginx.access-prod`. Templates, lifecycle policies and role patterns key off those parts. Ingest passes through collectors and, where transformation or buffering is needed, Logstash or a queue such as Kafka.

**Snapshots** copy indices to a repository such as object storage, incrementally at segment level. Snapshot lifecycle management (SLM) schedules and expires them. Restoring is the only proof that they work.

| Concern | Mechanism |
|---|---|
| naming | data stream scheme and ECS |
| access | roles on stream patterns, spaces |
| retention | ILM classes |
| recovery | SLM snapshots, restore drills |
| cost | tiers, field pruning, volume reports |
| health | monitoring in a separate cluster |

> [!GOTCHA] Monitoring data stored only in the cluster it describes disappears exactly when that cluster fails. Send it to a separate monitoring cluster.
== diagram layers | Platform from source to recovery
Sources :: apps, hosts, network devices
Collection and buffering :: agents, queue, Logstash
Elasticsearch tiers :: hot to frozen by retention class
Access :: SSO, roles, spaces
Recovery :: snapshots in object storage
== walkthrough
Register a repository, schedule snapshots, restore into a different name and report volume per stream.
== example Register a repository and schedule snapshots
```bash
$ curl -s -X PUT http://localhost:9200/_snapshot/logs-repo -H 'Content-Type: application/json' -d '{"type":"s3","settings":{"bucket":"example-es-snapshots"}}'
{"acknowledged":true}
$ curl -s -X PUT http://localhost:9200/_slm/policy/nightly -H 'Content-Type: application/json' -d '{"schedule":"0 30 1 * * ?","name":"<nightly-{now/d}>","repository":"logs-repo","config":{"indices":["logs-*"]},"retention":{"expire_after":"30d","min_count":7}}'
{"acknowledged":true}
```
== example Restore drill under a new name
```bash
$ curl -s -X POST 'http://localhost:9200/_snapshot/logs-repo/nightly-2026.12.29-abc123/_restore' -H 'Content-Type: application/json' -d '{"indices":"logs-shop-prod","include_global_state":false,"rename_pattern":"(.+)","rename_replacement":"drill-$1"}'
{"accepted":true}
```
== example Volume by data stream
```bash
$ curl -s 'http://localhost:9200/_data_stream/logs-*/_stats?human=true&filter_path=data_streams.data_stream,data_streams.store_size'
{"data_streams":[{"data_stream":"logs-shop-prod","store_size":"412gb"},{"data_stream":"logs-debug.api-prod","store_size":"1.9tb"}]}
```
== fail Snapshots have silently not run for weeks
cause: Repository credentials expired or the bucket policy changed, and nobody watched the SLM status.
fix: Fix access and alert on the policy's last success and last failure.
check: curl -s http://localhost:9200/_slm/policy/nightly
```output
{"nightly":{...,"last_failure":{"snapshot_name":"nightly-2026.12.29-...","details":"..."},...}}
```
== fail A restore fails because an index with that name exists
cause: Restoring over an open index is not allowed.
fix: Restore with `rename_pattern` and `rename_replacement`, or remove the target first after confirming it is safe.
check: curl -s 'http://localhost:9200/_cat/indices/*logs-shop*?h=index,status'
```output
.ds-logs-shop-prod-2026.12.29-000001 open
```
== fail One team's debug logging raises everyone's latency
cause: All streams share hot nodes with no volume visibility or limits.
fix: Report volume per stream, drop or sample noisy events at the collector, and give heavy data its own retention class.
check: curl -s 'http://localhost:9200/_cat/indices/.ds-*?h=index,store.size&s=store.size:desc' | head -2
```output
.ds-logs-debug.api-prod-2026.12.29-000041 190gb
.ds-logs-shop-prod-2026.12.29-000009 88gb
```
== practice
Write a one-page design for five teams: stream names, three retention classes with ILM phases, roles, ingest path and a snapshot schedule with recovery objectives. Then prove recovery: snapshot a data stream, delete it, restore it, and time the whole procedure. Compare the time with your stated objective.
== real
Successful platforms publish a short onboarding contract (format, naming, retention class, owner) and show each team its volume and cost. Upgrades are routine and rehearsed, because staying far behind makes the next jump risky. Audit and security data usually get separate access and longer retention than application logs. The drill that finds a missing permission is far cheaper than the incident that would.
== takeaways
- Naming and field standards make the platform reusable.
- Snapshots are proven only by restoring.
- Show volume per team.
- Monitor the cluster from outside it.

> [!TIP] Schedule the restore drill like any other maintenance, with an owner and a recorded duration.
== quiz
? What is the only reliable evidence that backups work?
+ A successful restore
- A green cluster
- A configured repository
- Replica shards
= Configuration does not prove recoverability.
? Why use a consistent data stream naming scheme?
+ Templates, policies and roles can key off it
- Elasticsearch rejects other names
- It removes the need for mappings
- It avoids all shard limits
= Patterns apply management automatically.
? Why keep monitoring data in a separate cluster?
+ It survives a failure of the monitored one
- Kibana cannot read local indices
- Metrics need a different license by law
- It halves storage cost
= You need the data most during an outage.
? A restore into an existing open index name fails. What is a safe approach?
+ Restore under a renamed index
- Delete the whole cluster state
- Disable security first
- Increase replica count
= Renaming avoids touching live data.
? What best addresses one team's runaway debug logs?
+ Visibility per stream and filtering at the source
- Longer retention for all teams
- More Kibana spaces
- Lowering every team's replicas
= Measure who sends what, then limit it.

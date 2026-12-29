@@ loki-logging-zero-hero-m01-loki-architecture-and-labels
summary: How Loki indexes labels instead of log text, and how to choose labels that keep streams few and queries fast.
minutes: 30
== overview
Loki stores logs from many machines so you can search them in one place. Unlike search engines that index every word, Loki indexes only a small set of **labels** per log stream and keeps the lines themselves as compressed **chunks**. A query first picks streams by label, then scans their text.

This makes ingestion and storage cheap, especially on object storage, at the price of doing more work at query time. It suits operational logs that are usually searched by application, environment and time.

Loki is a weak choice when you need to search all history for an arbitrary word with no idea which system produced it, or to run complex analytics over fields. It is also not an audit database: retention and deletion are coarse, and it does not by itself guarantee that entries cannot be altered.
== how
A **stream** is the set of entries sharing exactly the same labels. The write path: a **distributor** validates entries and hashes the labels to choose **ingesters**, normally three replicas with a quorum of two for success. Ingesters keep a write-ahead log, build chunks in memory and flush them to object storage, along with index files (TSDB index, schema v13).

The read path: a **query frontend** splits and queues the query, **queriers** ask ingesters for recent data and object storage for older data, and an **index gateway** can serve index lookups. The **compactor** merges index files and applies retention. A **ruler** evaluates alert rules. All of these can run in one process (monolithic mode) or separately.

| Data | Indexed | Example |
|---|---|---|
| Stream labels | yes | `app`, `namespace`, `env` |
| Structured metadata | no, stored with each entry | `trace_id`, `pod` |
| Line content | no | the message text |

Structured metadata needs schema v13 and carries high cardinality values without creating streams.

> [!GOTCHA] Each new label value multiplies streams. A `request_id` label creates a stream per request, each with its own tiny chunk, which slows ingestion and queries and fills the index.
== diagram flow | Write path of a log line
Collector :: tails the file and attaches labels
Distributor :: validates and hashes the label set
Ingesters :: replicate, log to the WAL and build chunks
Object storage :: receives flushed chunks and index files
== walkthrough
Start a single process Loki, push an entry by hand, and read back the labels.
== example Check that Loki is ready
```bash
$ curl -s http://localhost:3100/ready
ready
```
== example Push one entry through the HTTP API
The timestamp is Unix nanoseconds as a string. Success returns status 204 with no body.
```bash
$ curl -s -o /dev/null -w '%{http_code}\n' -X POST http://localhost:3100/loki/api/v1/push -H 'Content-Type: application/json' -d "{\"streams\":[{\"stream\":{\"app\":\"shop\",\"env\":\"dev\"},\"values\":[[\"$(date +%s)000000000\",\"order 981 created\"]]}]}"
204
```
== example Look at labels and read the line
```bash
$ export LOKI_ADDR=http://localhost:3100
$ logcli labels --quiet
app
env
$ logcli query --quiet --since=5m '{app="shop"}'
2026-12-29T10:20:01Z {} order 981 created
```
== fail Push is rejected with maximum active stream limit exceeded
cause: A label with many values created more streams than max_global_streams_per_user allows.
fix: Remove that label in the collector and send it as structured metadata or keep it in the line.
check: logcli series --analyze-labels '{env="prod"}'
```output
Total Streams:  25017
Unique Labels:  4

Label Name  Unique Values  Found In Streams
request_id  24653          24979
app         12             25017
...
```
== fail Old entries are refused as too far behind
cause: The entry's timestamp is older than the newest entry already in that stream by more than the allowed out of order window, or older than reject_old_samples_max_age.
fix: Ship logs promptly, check the clocks on the sender, and do not replay old files into active streams without adjusting limits.
check: date -u +%Y-%m-%dT%H:%M:%SZ
```output
2026-12-29T03:11:40Z
```
== fail Queries return nothing right after switching to multi-tenant mode
cause: Entries were written under one tenant ID and are queried under another.
fix: Send the same X-Scope-OrgID header when writing and reading.
check: logcli labels --org-id=shop-team
```output
```
== practice
Run Loki in monolithic mode with Docker. Push entries for two applications and two environments, then predict the number of streams before running `logcli series '{env=~".+"}'`. Add a third label with a unique value per entry, push 50 lines and count again. Success: your prediction matches, and you can explain the growth.
== real
Teams agree a short label set such as cluster, namespace, app and level and reject the rest in the collector. Everything else is searched with filters or stored as structured metadata. The most common production problem is a developer adding a helpful looking label; per tenant stream limits turn that into a clear error instead of an outage for everyone.
== takeaways
- Loki indexes labels and scans line content at query time.
- One unique label set equals one stream.
- High cardinality values go in structured metadata or the line.
- Writes are replicated through ingesters before chunks reach object storage.

> [!TIP] Before adding a label, ask whether you would pick it from a drop-down to narrow a search. A value nobody can guess does not belong there.
== quiz
? What does Loki index?
+ The labels of each stream
- Every word of every line
- Only lines containing the word error
- The hostname of the querier
= Content is scanned at query time, labels are looked up.
? Why is user_id a bad stream label?
+ It creates a separate stream and chunks for each user
- Label values cannot be numbers
- Queriers cannot filter lines by user
- Object storage rejects long keys
= Cardinality multiplies streams.
? Where can a trace_id go without creating new streams?
+ In structured metadata
- In a label named after the service
- In the tenant ID
- In the chunk file name
= Structured metadata travels with the entry and is not indexed as a stream label.
? Which component decides which ingesters receive a stream?
+ The distributor
- The compactor
- The ruler
- The query frontend
= It hashes the label set onto the ring.
? A search for one string across a year of all logs is slow. Why is that expected?
+ Loki must read and decompress every chunk the selector matches
- Loki rebuilds its full text index for each query
- Queries older than a day are run one line at a time by design
- The compactor deletes chunks while they are searched
= Narrow selectors and time ranges are what keep queries cheap.
@@ loki-logging-zero-hero-m02-promtail-and-log-shipping
summary: Ship logs with Grafana Alloy, understand what Promtail did, and migrate an existing Promtail configuration.
minutes: 35
== overview
Loki does not collect anything by itself. An agent on each host or cluster reads log sources, attaches labels and pushes batches to Loki. For years that agent was **Promtail**. It reached end of life on 2 March 2026, and **Grafana Alloy** is its successor. Grafana Agent is also end of life.

You will still meet Promtail in running systems, so it pays to read its `scrape_configs` and to know how to convert them. For new work use Alloy, or an OpenTelemetry Collector sending OTLP to Loki.

An agent is not always needed: an application can send OTLP directly, but then buffering and retries become the application's problem. Heavy parsing in the agent costs CPU on every host, so extract only what you need for labels and leave the rest to query time.
== how
Alloy is configured as **components** wired together: a discovery component finds targets, a source reads them, a process component transforms entries and a write component pushes them.

For files, the source records how far it has read in a positions file under Alloy's storage path, so a restart continues where it stopped. If that storage is lost, files are read again from the start or from the end, depending on settings, producing duplicates or a gap. The writer batches entries and retries with backoff when Loki answers 429 or 5xx; other 4xx responses mean the data is invalid and is dropped.

| Task | Promtail | Alloy |
|---|---|---|
| Find files | `static_configs` with `__path__` | `local.file_match` |
| Read | built in | `loki.source.file` |
| Transform | `pipeline_stages` | `loki.process` stages |
| Send | `clients` | `loki.write` |
| Kubernetes pods | `kubernetes_sd_configs` | `discovery.kubernetes` with `loki.source.kubernetes` |

Order matters in a pipeline: a value must be extracted before it can become a label.

> [!GOTCHA] Rotating a log by copy and truncate can lose lines written between the copy and the truncate. Prefer rename and reopen rotation for files an agent tails.
== diagram flow | Alloy log pipeline
local.file_match :: expands the path pattern into targets
loki.source.file :: tails files and remembers positions
loki.process :: parses, labels and filters entries
loki.write :: batches, retries and pushes to Loki
== walkthrough
Write a pipeline that tails application logs, run it, and check it is sending. Then convert an old Promtail file.
== example Tail files and label by level
Save as `config.alloy`. `trace_id` is kept as structured metadata.
```alloy
local.file_match "app" {
  path_targets = [{"__path__" = "/var/log/shop/*.log", "app" = "shop"}]
}

loki.source.file "app" {
  targets    = local.file_match.app.targets
  forward_to = [loki.process.app.receiver]
}

loki.process "app" {
  stage.json {
    expressions = {level = "level", trace_id = "trace_id"}
  }
  stage.labels {
    values = {level = ""}
  }
  stage.structured_metadata {
    values = {trace_id = ""}
  }
  forward_to = [loki.write.default.receiver]
}

loki.write "default" {
  endpoint {
    url = "http://loki:3100/loki/api/v1/push"
  }
}
```
== example Confirm entries are leaving
Alloy serves its own metrics on port 12345 by default.
```bash
$ curl -s http://localhost:12345/metrics | grep -E '^loki_write_(sent|dropped)_entries_total'
loki_write_dropped_entries_total{component_id="loki.write.default",host="loki:3100",reason="rate_limited",...} 0
loki_write_sent_entries_total{component_id="loki.write.default",host="loki:3100",...} 5821
```
== example Convert a Promtail configuration
The command writes the new file. Review it before use, especially positions and relabel rules.
```bash
$ alloy convert --source-format=promtail --output=config.alloy promtail.yaml
$ grep -c '^loki\.' config.alloy
4
```
== fail Alloy runs but nothing reaches Loki
cause: The path pattern matches no file, often because the container does not mount the host log directory.
fix: Mount the directory into the Alloy container and check the pattern.
check: docker exec alloy ls /var/log/shop
```output
ls: cannot access '/var/log/shop': No such file or directory
```
== fail Alloy logs permission denied for a log file
cause: The agent's user cannot read the file, for example a root-only directory.
fix: Add the agent to the owning group or adjust file permissions; avoid running it as root unless required.
check: sudo -u alloy head -n1 /var/log/shop/app.log
```output
head: cannot open '/var/log/shop/app.log' for reading: Permission denied
```
== fail Entries are dropped with status 400
cause: Loki refuses them, for instance for too many labels on a stream (the default limit is 15) or timestamps that are too old.
fix: Reduce labels or correct the timestamp stage, then watch the dropped counter.
check: journalctl -u alloy | grep -m1 'status=400'
```output
... msg="final error sending batch" component_id=loki.write.default status=400 error="server returned HTTP status 400 Bad Request (400): ... has 17 label names; limit 15 ..."
```
== practice
Run Alloy against a directory where a script appends JSON lines with a level and a trace ID. Restart Alloy while the script is running. Success: every line appears once in Loki (compare `count_over_time` with `wc -l`), only `app`, `level` and the automatic labels are stream labels, and the trace ID is filterable.
== real
In Kubernetes Alloy usually runs as a DaemonSet so each node ships its own pods' logs, with configuration from version control. Teams drop debug noise at the agent because it is the cheapest place. Monitor the dropped and retried counters and the lag, since a silent shipping failure is discovered only when someone needs the logs that are not there.
== takeaways
- Promtail and Grafana Agent are end of life; use Alloy for new pipelines.
- Positions let a tailer resume after restarts.
- Extract before labelling, and keep labels few.
- Watch sent and dropped counters on the agent.

> [!TIP] Keep Alloy's storage path on persistent disk, including in Kubernetes, so a restarted pod does not resend every file.
== quiz
? Which agent should a new log shipping deployment use from Grafana?
+ Grafana Alloy
- Promtail
- Grafana Agent
- Loki table manager
= Promtail and Grafana Agent have reached end of life.
? Why does the tailer keep a positions file?
+ To continue from the last read offset after a restart
- To store a second copy of every line
- To hold the label index for Loki
- To record which queries were run
= Without it the agent cannot know what was already sent.
? Which response should a sender retry?
+ 429 Too Many Requests
- 400 Bad Request
- 204 No Content
- 404 for a wrong push path
= Rate limiting is temporary; invalid data is not.
? A label stage runs before the parser that extracts the value. What happens?
+ The label is not set because the value does not exist yet
- Alloy reorders the stages automatically
- Loki extracts it at query time and adds the label to the stream
- The entry is duplicated
= Stages apply in order.
? Where is the cheapest place to discard useless debug lines?
+ In the agent before they are sent
- In a Grafana panel filter
- With a short query time range
- In the alert rule expression
= Dropped lines cost no network, ingestion or storage.
@@ loki-logging-zero-hero-m03-logql-queries
summary: Select streams, filter and parse lines, and turn logs into numbers with LogQL.
minutes: 40
== overview
LogQL is Loki's query language. It starts with a **stream selector** in braces and adds a **pipeline** of filters and parsers. A **metric query** wraps that in a function to produce numbers over time.

A good query narrows in the order of cost: labels first, then cheap text filters, then parsing, then conditions on parsed fields. Written that way, most of the data is discarded before the expensive steps.

LogQL is not SQL. It has no general joins between streams and no view of the past without scanning it. For numbers needed constantly, record them with a ruler rule or instrument the application with real metrics.
== how
The selector uses the index to find chunks. Each following stage processes the entries in order, so a line filter before a parser saves parsing lines that will be discarded anyway.

| Stage | Syntax | Purpose |
|---|---|---|
| Line filter | `\|= "x"`, `!= "x"`, `\|~ "re"`, `!~ "re"` | keep or remove by text |
| Parser | `json`, `logfmt`, `pattern`, `regexp` | extract fields as labels |
| Label filter | `\| status >= 500`, `\| duration > 1s` | compare extracted values |
| Formatting | `line_format`, `label_format` | rewrite output |

Range functions such as `count_over_time`, `rate` and `bytes_over_time` count entries or bytes per window. `unwrap` takes a numeric label as the sample value, which allows `quantile_over_time` or `sum_over_time` on durations. Vector aggregations (`sum by`, `topk`) then work as in PromQL.

A line that a parser cannot handle stays in the result with an `__error__` label. In a metric query such errors can fail the query, so filter them out with `| __error__=""`.

> [!GOTCHA] Line filters are case sensitive. `|= "error"` misses `ERROR`; use `|~ "(?i)error"` when the case is unknown.
== diagram flow | Order of a LogQL pipeline
Stream selector :: the index picks the chunks
Line filter :: cheap text match removes most lines
Parser :: fields are extracted
Label filter :: conditions on those fields
Range aggregation :: entries become numbers
== walkthrough
Find failing requests, count them by status, and compute a latency percentile from a logged field.
== example Filter parsed logfmt lines
```bash
$ logcli query --quiet --no-labels --limit=2 --since=1h '{app="api"} |= "POST" | logfmt | status >= 500 and duration > 1s | line_format "{{.status}} {{.path}} {{.duration}}"'
2026-12-29T10:02:14Z 502 /pay 3.1s
2026-12-29T09:58:40Z 504 /pay 5.0s
```
== example Count errors by status
```bash
$ logcli instant-query --quiet 'sum by (status) (count_over_time({app="api"} | logfmt | status >= 500 | __error__="" [1h]))' | jq -c '.[] | [.metric.status, .value[1]]'
["502","41"]
["504","7"]
```
== example Latency percentile from logs
`unwrap duration()` converts values such as `120ms` to seconds.
```bash
$ logcli instant-query --quiet 'quantile_over_time(0.95, {app="api"} | logfmt | unwrap duration(duration) | __error__="" [15m]) by (path)' | jq -c '.[] | [.metric.path, .value[1]]'
["/cart","0.21"]
["/pay","3.4"]
```
== fail Query fails with parse error
cause: The selector is missing, or a matcher could match the empty string such as {app=~".*"}, which Loki rejects.
fix: Give at least one matcher that requires a value, for example {app=~".+"}.
check: logcli query --quiet '{app=~".*"}'
```output
... parse error ... queries require at least one regexp or equality matcher that does not have an empty-compatible value ...
```
== fail Metric query fails with a pipeline error
cause: Some lines are not in the parser's format or the unwrapped field is not a number, leaving an __error__ label.
fix: Add | __error__="" after the parsing and unwrap stages, and investigate the odd lines separately.
check: curl -sG http://localhost:3100/loki/api/v1/query_range --data-urlencode 'query={app="api"} | json | __error__!=""' --data-urlencode 'limit=1' | jq -c '.data.result[0].stream | {app, __error__}'
```output
{"app":"api","__error__":"JSONParserErr"}
```
== fail A filter on a parsed field returns nothing
cause: The parser gave the field another name, for instance nested JSON keys become response_status.
fix: Run the parser alone and read the extracted label names, then filter on the right one.
check: curl -sG http://localhost:3100/loki/api/v1/query_range --data-urlencode 'query={app="web"} | json' --data-urlencode 'limit=1' | jq -c '.data.result[0].stream'
```output
{"app":"web","response_status":"500"}
```
== practice
Generate logs with method, path, status and duration. Write queries for: all 5xx lines for one path; requests per second by status; the three slowest paths by p95. Success: the counts agree with what your generator sent, and moving the line filter before the parser reduces the processing time shown by `--stats`.
== real
Teams keep a shared list of useful queries per service and teach the order rule, because the same question written badly can read ten times more and time out for others too. Logging in a consistent structured format makes parsers reliable. Regular expression parsing of free text is the slowest and most fragile option.
== takeaways
- Narrow by labels, then text, then parsed fields.
- Parsers create query time labels without changing the index.
- `unwrap` turns a logged number into samples.
- Filter `__error__` in metric queries over mixed logs.

> [!TIP] Develop a query over five minutes of data and only then widen the range.
== quiz
? Which query is cheapest for finding timeouts in one app?
+ {app="api"} |= "timeout" | json
- {env=~".+"} | json | msg=~".*timeout.*"
- {app="api"} | json | msg=~".*timeout.*"
- {env=~".+"} |= "timeout"
= A narrow selector plus a line filter before parsing reads and parses the least.
? What does unwrap do?
+ Uses the numeric value of a label as the sample in a range function
- Removes the JSON braces from a line
- Expands a stream selector to all tenants
- Decompresses chunks before filtering
= It is needed for sums and quantiles of logged values.
? Why add | __error__="" to a metric query?
+ To exclude entries that failed parsing or conversion
- To hide lines containing the word error
- To skip streams without a level label
- To make the query frontend cache the result
= __error__ marks pipeline failures.
? Which operator keeps lines matching a regular expression?
+ |~
- |=
- !=
- =~
= |~ is the regex line filter; =~ is a label matcher.
? Why can {app=~".*"} be rejected?
+ It could match an empty value, so it selects nothing specific
- Regexes are not allowed in selectors
- The app label is reserved
- Loki needs two labels in every query
= At least one matcher must require a non-empty value.
@@ loki-logging-zero-hero-m04-retention-and-compaction
summary: Control how long logs are kept per tenant and stream, and handle targeted deletion requests.
minutes: 35
== overview
Logs grow without limit unless something removes them. Retention balances cost against how far back investigations and regulations need to look. Loki's **compactor** does two jobs: it merges the many small index files into fewer ones, and, when enabled, applies **retention** by marking expired chunks and deleting them later.

Retention can differ by tenant and by stream selector, so noisy debug logs can live three days while payment logs live ninety.

Retention is not backup, and it is not enabled by default: without configuration, data is kept forever. Do not rely on a bucket lifecycle rule alone, since it removes objects the index still points to unless it is set well beyond Loki's longest retention.
== how
The compactor runs as a single instance. For each index table it looks for chunks older than the retention that applies to their stream, removes their index entries and writes **marker** files. A sweeper deletes the marked chunk objects after `retention_delete_delay` (2 hours by default), which gives other components time to refresh their index. Deletion needs index periods of 24 hours and, when retention is enabled, a `delete_request_store`.

| Setting | Scope | Meaning |
|---|---|---|
| `retention_period` | global or tenant | default age limit, 0 keeps forever |
| `retention_stream` | selector with priority | override for matching streams, minimum 24h |
| `retention_delete_delay` | compactor | wait before chunk deletion |
| `working_directory` | compactor | markers and temporary files, keep persistent |

Per tenant settings take precedence over global ones; among matching stream rules the higher `priority` wins. The **delete API** removes specific lines by query, for cases such as a leaked secret. Requests can be cancelled for a period before the compactor processes them.

> [!GOTCHA] Changing `retention_period` acts on old data too. Shortening it from 90 to 7 days removes 83 days of logs on the next runs, and there is no undo.
== diagram flow | How expired data is removed
Compact :: merge index files for a day
Mark :: find chunks past retention and record them
Delay :: wait retention_delete_delay
Sweep :: delete chunk objects from storage
== walkthrough
Enable retention with a per stream exception, confirm the compactor runs, and submit a deletion request.
== example Retention configuration
```yaml
compactor:
  working_directory: /loki/compactor
  compaction_interval: 10m
  retention_enabled: true
  retention_delete_delay: 2h
  delete_request_store: s3
limits_config:
  retention_period: 744h
  retention_stream:
    - selector: '{level="debug"}'
      priority: 1
      period: 72h
    - selector: '{app="payments"}'
      priority: 2
      period: 2160h
```
== example Check that retention is running
```bash
$ curl -s http://localhost:3100/metrics | grep '^loki_compactor_apply_retention_last_successful_run_timestamp_seconds'
loki_compactor_apply_retention_last_successful_run_timestamp_seconds 1.767e+09
```
== example Request deletion of leaked lines
The request is accepted with status 204 and processed later. `start` is Unix seconds.
```bash
$ curl -s -o /dev/null -w '%{http_code}\n' -X POST -G http://localhost:3100/loki/api/v1/delete -H 'X-Scope-OrgID: shop' --data-urlencode 'query={app="api"} |= "password="' --data-urlencode 'start=1766900000'
204
$ curl -s http://localhost:3100/loki/api/v1/delete -H 'X-Scope-OrgID: shop' | jq -c '.[] | [.query, .status]'
["{app=\"api\"} |= \"password=\"","received"]
```
== fail Storage keeps growing although retention_period is set
cause: retention_enabled is not true on the compactor, so it only compacts.
fix: Enable retention, set delete_request_store and keep the working directory on persistent disk.
check: curl -s http://localhost:3100/config | grep -E 'retention_enabled|retention_period'
```output
  retention_enabled: false
  retention_period: 31d
```
== fail Loki refuses to start after a retention rule was added
cause: A retention_stream period is shorter than 24h, or retention is enabled without a delete_request_store.
fix: Use at least 24h and name the object store for delete requests.
check: loki -config.file=loki.yaml -verify-config
```output
... level=error msg="validating config" err="... retention period must be >= 24h was 12h ..."
```
== fail Queries on old data fail with missing object errors
cause: A bucket lifecycle rule deleted chunks that the index still references.
fix: Remove the rule or make it far longer than the longest retention, and let the compactor manage deletion.
check: aws s3api get-bucket-lifecycle-configuration --bucket loki-chunks
```output
{
    "Rules": [ { "Expiration": { "Days": 14 }, "Status": "Enabled", ... } ]
}
```
== practice
On a test Loki with filesystem or MinIO storage, set 48h retention globally and 24h for `{level="debug"}`, with a short compaction interval. Push backdated test data within the accepted age window. Success: the compactor's last successful run timestamp updates, the effective limits shown by `/config` match your file, and after the rules take effect old debug lines are gone while others remain.
== real
Teams publish a retention table per log class and set it in configuration reviewed like code, with legal or security signing off the long ones. Cost conversations usually find that debug output dominates volume, so shortening or dropping it saves more than any tuning. Deletion through the API is kept to administrators and recorded, since it destroys evidence.
== takeaways
- Retention is off until the compactor enables it.
- Stream rules override the default by priority.
- Deletion is delayed and irreversible once swept.
- Bucket lifecycle rules must never be shorter than Loki retention.

> [!TIP] Alert when the retention success timestamp is older than a day; a stopped compactor shows up first as a storage bill.
== quiz
? Which component applies retention in Loki with TSDB storage?
+ The compactor
- The distributor
- The query frontend
- The Alloy agent
= It marks and sweeps expired chunks.
? Chunks are still in the bucket an hour after they expired. Why can that be normal?
+ Deletion waits for retention_delete_delay after marking
- Object storage cannot delete compressed files
- Retention only runs when a query touches the data
- Ingesters restore deleted chunks from memory
= The default delay is two hours.
? Two stream rules match one stream. Which applies?
+ The one with the higher priority
- The one written first
- The one with the longer selector
- Both periods added together
= Priority decides.
? What is the risk of a 14 day bucket lifecycle rule with 31 day retention?
+ Objects vanish while the index still points to them
- The compactor stops merging index files
- New data is refused by the distributor
- Retention rules lose their priority
= Loki does not know the objects were removed.
? A password was logged. What removes only those lines?
+ A delete request with a selector and line filter
- Lowering the global retention to 24h
- Restarting the ingesters
- Removing the app label in the agent
= The delete API targets matching entries.
@@ loki-logging-zero-hero-m05-multi-tenant-isolation
summary: Separate teams with tenant IDs, give each its own limits, and keep one noisy tenant from harming the rest.
minutes: 35
== overview
Several teams or customers can share one Loki cluster without seeing each other's logs. Each request carries a **tenant ID** in the `X-Scope-OrgID` header, and Loki keeps streams, index, limits and rules separate per tenant.

Tenancy buys two things: data separation and fair use. A tenant that suddenly logs ten times more hits its own limit instead of filling the shared ingesters.

The header is a label of ownership, not authentication. Loki trusts whatever it receives, so something in front must set it. If everyone who queries is allowed to see everything, one tenant is simpler; many tiny tenants add overhead and make cross team searches awkward.
== how
With `auth_enabled: true`, requests without the header are rejected. With it disabled, everything is stored under the tenant `fake`. Turning authentication on later therefore hides old data unless it is queried with that ID.

Limits in `limits_config` are defaults. A **runtime configuration** file holds per tenant `overrides`, which Loki reloads periodically without restart. Ingestion rate limits are divided across distributors, and stream limits are counted globally across ingesters.

| Override | Protects against |
|---|---|
| `ingestion_rate_mb`, `ingestion_burst_size_mb` | log floods |
| `max_global_streams_per_user` | cardinality mistakes |
| `max_query_series` | huge aggregations |
| `max_query_length` | very long time ranges |
| `retention_period` | storage growth |

Querying several tenants at once, `X-Scope-OrgID: a|b`, works only when `multi_tenant_queries_enabled` is on, and results gain a `__tenant_id__` label.

> [!GOTCHA] Anyone who can reach Loki's HTTP port can send any tenant ID. Do not expose it; let a gateway authenticate callers and overwrite the header.
== diagram map | What is separate per tenant | Tenant ID
Streams and chunks :: stored under the tenant's own path
Index :: lookups never cross tenants by default
Limits :: rate, stream and query ceilings
Rules :: alert and recording rules in a tenant directory
Retention :: period and stream rules per tenant
== walkthrough
Turn on tenancy, give one team a larger limit, and compare what each tenant sees.
== example Per tenant overrides
`loki.yaml` points at the runtime file; the second document is that file.
```yaml
auth_enabled: true
runtime_config:
  file: /etc/loki/runtime.yaml
  period: 10s
---
# /etc/loki/runtime.yaml
overrides:
  payments:
    ingestion_rate_mb: 16
    ingestion_burst_size_mb: 32
    max_global_streams_per_user: 20000
    retention_period: 2160h
  sandbox:
    ingestion_rate_mb: 1
    retention_period: 72h
```
== example Requests with and without a tenant
```bash
$ curl -s http://localhost:3100/loki/api/v1/labels
no org id
$ curl -s -H 'X-Scope-OrgID: payments' http://localhost:3100/loki/api/v1/labels
{"status":"success","data":["app","level"]}
```
== example Confirm the override is loaded
```bash
$ curl -s 'http://localhost:3100/runtime_config' | grep -A3 'payments:'
    payments:
        ingestion_rate_mb: 16
        ingestion_burst_size_mb: 32
        max_global_streams_per_user: 20000
```
== fail Agent pushes fail with 429 ingestion rate limit exceeded
cause: The tenant sends more bytes per second than its ingestion limit allows.
fix: Find and drop the noisy source, or raise that tenant's rate and burst after checking capacity.
check: curl -s http://localhost:3100/metrics | grep 'loki_discarded_bytes_total{.*reason="rate_limited"'
```output
loki_discarded_bytes_total{reason="rate_limited",tenant="sandbox",...} 8.4e+07
```
== fail Old logs vanished when authentication was enabled
cause: They were written under the tenant fake while authentication was off.
fix: Query them with X-Scope-OrgID: fake until they age out, or include fake in a multi tenant query.
check: logcli labels --org-id=fake
```output
app
env
```
== fail An override has no effect
cause: The tenant ID in the file differs from the header, or the runtime file failed to parse and the previous version remains.
fix: Match the ID exactly and check the reload metric and logs.
check: curl -s http://localhost:3100/metrics | grep '^loki_runtime_config_last_reload_successful'
```output
loki_runtime_config_last_reload_successful 0
```
== practice
Create tenants `blue` and `green`, give `blue` a very low ingestion rate and flood it while `green` writes steadily. Success: `blue` receives 429 responses, `green` is unaffected, neither can see the other's lines, and the discarded bytes metric names `blue`.
== real
Platform teams usually create a tenant per business unit or environment, not per microservice, and manage overrides in version control with a request process for increases. Gateways map an identity to a tenant. The capacity risk is the sum of all limits exceeding what the cluster can take, so defaults are kept modest and raised on evidence.
== takeaways
- The tenant header separates data; it does not authenticate anyone.
- Per tenant overrides reload from the runtime configuration file.
- Disabled authentication means tenant `fake`.
- Limits stop one tenant from harming others.

> [!TIP] Send each tenant its own discarded-samples alert, so the team causing drops hears about it before the platform team does.
== quiz
? What identifies the tenant of a request?
+ The X-Scope-OrgID header
- A label named tenant on each stream
- The source IP address
- The name of the bucket
= Loki reads the header on writes and reads.
? Why put an authenticating gateway in front of multi tenant Loki?
+ Loki accepts whatever tenant ID the caller sends
- Loki cannot parse the header itself
- The gateway builds the label index
- Without it chunks are stored unencrypted in memory only
= Authentication is outside Loki's responsibility.
? A tenant's cardinality mistake should not affect others. Which limit helps?
+ max_global_streams_per_user for that tenant
- max_query_length for the query frontend
- retention_delete_delay on the compactor
- The replication factor
= It caps the number of active streams per tenant.
? After enabling auth_enabled, where is the old data?
+ Under the tenant ID fake
- Deleted at the next compaction
- Under every new tenant
- In the runtime configuration file
= That ID is used while authentication is off.
? How can a per tenant limit be changed without restarting Loki?
+ Edit the runtime configuration file, which is reloaded periodically
- Send a new header value from the agent
- Change the label set of the streams
- Restart only the Grafana server
= Runtime overrides are read on a period.
@@ loki-logging-zero-hero-m06-alerting-from-logs
summary: Alert on log patterns and missing logs with the Loki ruler, and record log-derived metrics.
minutes: 35
== overview
Some failures appear only in logs: a panic message, a certificate error, a third party response that no metric counts. The Loki **ruler** evaluates LogQL metric queries on a schedule and sends alerts to Alertmanager, using the same rule format as Prometheus.

It can also run **recording rules** that turn log counts into metrics and write them to Prometheus compatible storage, so dashboards no longer scan logs repeatedly.

Prefer a metric alert when the application can expose a counter; it is cheaper and does not break when someone rewords a message. Log alerts are best for software you cannot change and for rare, specific events. Do not page on every line containing "error", since many libraries log recoverable errors routinely.
== how
The ruler loads rule groups per tenant, from local files or object storage. At each interval it runs the query over the window in the expression and treats each returned series as an alert, with `for` and `labels` behaving as in Prometheus. Alerts go to `alertmanager_url`.

Ingestion delay matters: if logs arrive a minute late, the newest part of the window is still empty when the rule runs, so windows should be generous.

| Need | Expression shape |
|---|---|
| Any occurrence | `count_over_time({...} \|= "panic" [5m]) > 0` |
| Ratio | error rate divided by total rate |
| Silence | `absent_over_time({...}[10m])` |
| Metric from logs | recording rule with `sum by` |

`count_over_time` returns nothing when no line matches, which is the healthy state for an occurrence alert. It also returns nothing when shipping is broken, so a separate absence rule is needed. Recording rules require the ruler's remote write to be configured, since Loki does not store metrics.

> [!GOTCHA] Grouping by a parsed field in an alert, such as the error message, creates one alert per distinct message and can flood Alertmanager. Group by bounded labels.
== diagram flow | From log line to notification
Logs ingested :: lines arrive in streams
Ruler :: evaluates the LogQL expression each interval
Pending :: the condition must hold for the set time
Alertmanager :: routes and groups the alert
== walkthrough
Configure the ruler with local rule files, add an occurrence alert and an absence alert, and confirm they are loaded.
== example Ruler configuration
With local storage, a tenant's files live in a directory named after it. Single tenant Loki uses `fake`.
```yaml
ruler:
  storage:
    type: local
    local:
      directory: /loki/rules
  rule_path: /loki/rules-temp
  alertmanager_url: http://alertmanager:9093
  enable_api: true
  ring:
    kvstore:
      store: inmemory
```
== example Rules for panics and for silence
Save as `/loki/rules/fake/api.yaml`.
```yaml
groups:
  - name: api-logs
    interval: 1m
    rules:
      - alert: ApiPanic
        expr: sum by (app) (count_over_time({app="api"} |= "panic:" [5m])) > 0
        labels:
          severity: critical
        annotations:
          summary: "{{ $labels.app }} logged a panic"
      - alert: ApiLogsMissing
        expr: absent_over_time({app="api"}[10m])
        for: 5m
        labels:
          severity: warning
```
== example Confirm the rules are loaded
```bash
$ curl -s http://localhost:3100/prometheus/api/v1/rules | jq -r '.data.groups[].rules[] | [.name, .state] | @tsv'
ApiPanic	inactive
ApiLogsMissing	inactive
```
== fail The ruler shows no rules
cause: The rule file is outside the tenant subdirectory, so it is not loaded for any tenant.
fix: Place files under directory/<tenant>/ and check the ruler logs for parse errors.
check: find /loki/rules -type f
```output
/loki/rules/api.yaml
```
== fail An alert never fires although the lines exist
cause: The line filter differs in case or punctuation from the real message, or the selector does not match the stream.
fix: Run the exact expression in Explore or logcli over the incident period and adjust it.
check: logcli query --quiet --no-labels --limit=1 --since=1h '{app="api"} |~ "(?i)panic"'
```output
2026-12-29T09:12:03Z PANIC: nil pointer dereference
```
== fail Recording rule results are not in Prometheus
cause: Remote write for the ruler is not enabled, or Prometheus is not accepting remote writes.
fix: Configure ruler.remote_write with the receiving URL and, for Prometheus itself, start it with --web.enable-remote-write-receiver.
check: curl -s -o /dev/null -w '%{http_code}\n' -X POST http://prometheus:9090/api/v1/write
```output
404
```
== practice
Load the two rules, write a `panic:` line, and watch the alert reach Alertmanager. Then stop the agent for a quarter of an hour. Success: `ApiPanic` fires for the line and later resolves when it leaves the window, and `ApiLogsMissing` fires while shipping is stopped.
== real
Teams keep log alerts few and specific, review them when log messages change and prefer to ask developers for a metric once an alert proves useful. Rules are stored in version control per tenant. Because each rule scans data repeatedly, selectors are kept narrow and intervals no shorter than needed.
== takeaways
- The ruler evaluates LogQL and hands alerts to Alertmanager.
- Empty results are healthy for occurrence alerts, so add an absence alert.
- Rule files belong in the tenant's directory.
- Recorded metrics need a remote write destination.

> [!TIP] Match on a stable error code or field rather than a sentence; wording changes silently disable text alerts.
== quiz
? What detects that an application stopped sending logs?
+ absent_over_time on its stream selector
- count_over_time greater than zero
- A topk over error messages
- A longer retention period
= It returns a result only when no entries exist.
? Where does Loki send alerts?
+ To an Alertmanager
- Directly to each dashboard viewer
- To the distributor ring
- Into a new log stream only
= The ruler uses the Alertmanager API.
? Why add slack to a log alert's time window?
+ Entries can arrive after the time they were written
- LogQL windows below one hour are rejected
- Alertmanager needs a full window to group
- Chunks are searchable only after they are flushed
= Ingestion delay leaves the newest period incomplete.
? Where are recorded log metrics stored?
+ In a Prometheus compatible system that receives remote write
- In Loki's label index
- In the ruler's memory permanently
- In the compactor's working directory
= Loki stores logs, not the recorded series.
? An alert groups by the parsed msg field and floods the channel. What is the fix?
+ Aggregate by bounded labels such as app
- Add more parsed fields to the grouping
- Shorten the evaluation interval
- Disable the for clause
= Unbounded grouping creates one alert per message.
@@ loki-logging-zero-hero-m07-grafana-integration
summary: Connect Loki to Grafana as a tenant aware datasource and link log lines to traces, metrics and dashboards.
minutes: 30
== overview
Grafana is where most people read Loki. The integration is more than a connection URL: it decides which tenant is queried, how many lines come back, which fields become links and how logs sit beside metrics.

Done well, an engineer goes from an error spike to the lines behind it, and from a line to its trace, without copying identifiers. Each tenant is normally a separate datasource whose header is fixed by the server, so users cannot choose it.

Grafana adds no security to Loki by itself. Anyone allowed to query the datasource can read everything that tenant holds. If different people need different slices, use separate tenants and datasources, or a product with label based access control.
== how
The Loki datasource runs in proxy mode, so the Grafana server calls `/loki/api/v1/query_range` and related endpoints. Extra headers such as the tenant ID are set in `jsonData.httpHeaderName1` and `secureJsonData.httpHeaderValue1`.

`maxLines` sets how many lines a log query returns. **Derived fields** extract a value from each line, or read it from a label, and show it as an internal or external link. In Explore, the log volume histogram runs an extra metric query, and live tail streams new entries over a WebSocket, so proxies in between must allow the upgrade.

| Feature | Configured in | Depends on |
|---|---|---|
| Tenant header | datasource | gateway not overwriting it |
| Line limit | datasource `maxLines`, panel option | Loki `max_entries_limit_per_query` |
| Trace links | derived fields | trace ID present |
| Volume graph | automatic in Explore | `volume_enabled` in Loki limits |

Dashboards can use a datasource variable so one dashboard works across tenants the user may query.

> [!GOTCHA] Raising `maxLines` above Loki's `max_entries_limit_per_query` (5000 by default) makes queries fail instead of returning more.
== diagram map | What the datasource provides | Loki datasource
Tenant header :: fixed per datasource by the server
Derived fields :: turn IDs in lines into links
Line limit :: bounds the size of a result
Explore :: ad hoc search with volume and live tail
Dashboards :: metric queries and log panels
== walkthrough
Provision one tenant datasource, test it, and query through Grafana's proxy exactly as a panel does.
== example Provision a tenant datasource
```yaml
apiVersion: 1
datasources:
  - name: Loki payments
    uid: loki-payments
    type: loki
    access: proxy
    url: http://loki-gateway
    jsonData:
      maxLines: "1000"
      httpHeaderName1: X-Scope-OrgID
      derivedFields:
        - name: runbook
          matcherRegex: 'code=(E\d+)'
          url: 'https://wiki.example.com/errors/$${__value.raw}'
    secureJsonData:
      httpHeaderValue1: payments
```
== example Test the connection
```bash
$ curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/datasources/uid/loki-payments/health
{"message":"Data source successfully connected.","status":"OK"}
```
== example Query through the Grafana proxy
This proves what Grafana itself can see, including the header.
```bash
$ curl -s -H "Authorization: Bearer $GRAFANA_TOKEN" http://localhost:3000/api/datasources/proxy/uid/loki-payments/loki/api/v1/labels
{"status":"success","data":["app","level","namespace"]}
```
== fail Datasource test reports no org id
cause: Loki runs with auth_enabled and no X-Scope-OrgID header is sent.
fix: Add the header name and value to the datasource.
check: curl -s http://loki-gateway/loki/api/v1/labels
```output
no org id
```
== fail Query fails after raising the line limit
cause: maxLines asks for more entries than Loki permits per query.
fix: Lower it, or raise max_entries_limit_per_query deliberately for that tenant.
check: curl -s http://loki:3100/config | grep max_entries_limit_per_query
```output
  max_entries_limit_per_query: 5000
```
== fail Live tail disconnects behind a reverse proxy
cause: The proxy does not forward the WebSocket upgrade headers.
fix: Configure the proxy to pass Upgrade and Connection headers for Grafana's live and datasource proxy paths.
check: nginx -T 2>/dev/null | grep -ci 'proxy_set_header Upgrade'
```output
0
```
== practice
Provision two Loki datasources for two tenants, each with a derived field linking an error code. Put one dashboard with a datasource variable over both. Success: switching the variable changes the data, the link opens the expected URL, and a query through one datasource cannot return the other tenant's lines.
== real
Organizations provision datasources per tenant and restrict who may use each with datasource permissions where their Grafana edition offers them, or separate organizations where it does not. Links in log lines to runbooks and traces are a small setting that saves minutes in every incident. Slow log dashboards are fixed by narrowing selectors, not by raising timeouts.
== takeaways
- The tenant header is a datasource setting applied by the Grafana server.
- Derived fields connect lines to traces and documentation.
- Line limits are bounded by Loki's own limit.
- Testing through the proxy shows exactly what Grafana sees.

> [!TIP] Name each datasource after its tenant so nobody investigates the wrong team's logs by accident.
== quiz
? How does a user of a provisioned datasource get the right tenant?
+ The Grafana server adds the configured header to each request
- The user types the tenant into the query
- Loki guesses it from the dashboard title
- The browser stores it in local storage and sends it to Loki
= The header is part of the datasource settings.
? What do derived fields do?
+ Extract values from log entries and show them as links
- Add new stream labels to Loki's index
- Rewrite lines before they are stored
- Compute retention per dashboard
= They act at display time.
? Raising the panel line limit to 20000 fails. Why?
+ Loki's per query entry limit is lower
- Grafana cannot draw more than 1000 lines
- The datasource uid is too short
- The tenant header only allows 5000 bytes
= Loki enforces its own maximum.
? What must a reverse proxy allow for live tail?
+ WebSocket upgrades
- Request bodies over 1 GB
- Anonymous admin access
- UDP forwarding
= Tailing uses a long lived WebSocket.
? Why can anyone with query access to a tenant datasource read all its logs?
+ Loki separates by tenant, not by individual user or label
- Grafana caches every line for every user
- Derived fields disable permissions
- Explore queries all tenants by default
= Finer restrictions need separate tenants or additional features.
@@ loki-logging-zero-hero-m08-performance-tuning
summary: Measure where Loki queries and writes spend their effort, then tune labels, chunks, splitting and caches.
minutes: 40
== overview
Loki performance has two sides. Writes must keep up with the incoming volume without memory pressure. Reads must scan the selected bytes quickly enough for a person to wait.

The largest gains usually cost nothing: fewer, well chosen streams, narrow selectors and early filters. Infrastructure tuning (more queriers, caches, larger limits) helps after the queries and labels are sensible.

Do not tune without a measurement. Settings copied from a larger cluster can raise memory use or create many tiny chunks. And some questions, such as scanning a year of everything, are better answered by shorter ranges, recording rules or another tool.
== how
Query cost is roughly the **bytes scanned**. The query frontend splits a range into intervals (`split_queries_by_interval`) and shards them so queriers work in parallel; a cache can hold results and chunks, commonly in memcached.

On the write side, ingesters hold one open chunk per stream. A chunk is flushed when it reaches `chunk_target_size`, has been idle for `chunk_idle_period` or reaches `max_chunk_age`. Many low volume streams flush small chunks, which means more objects to fetch per query.

| Symptom | Look at | Lever |
|---|---|---|
| Slow queries | bytes processed, chunks fetched | selectors, filters, parallelism |
| High ingester memory | active streams | reduce labels |
| Many tiny objects | chunk size at flush | fewer streams, idle period |
| Queries queueing | queue length | more queriers |

The index stats endpoint tells how much a selector would touch before you run it. Statistics returned with each query show what it actually did.

> [!GOTCHA] Adding queriers does not speed up a query that is not being split or sharded, for example a log query that returns the newest matching lines from a small range.
== diagram flow | Where a range query spends time
Query frontend :: splits the range and checks the results cache
Queue :: subqueries wait for a free querier
Querier :: uses the index to list chunks
Fetch :: chunks come from cache or object storage
Filter :: lines are decompressed and matched
== walkthrough
Estimate a query, run it with statistics, and apply settings that control parallelism and chunks.
== example Estimate before running
`start` and `end` are Unix seconds.
```bash
$ curl -sG http://localhost:3100/loki/api/v1/index/stats --data-urlencode 'query={namespace="shop"}' --data-urlencode "start=$(($(date +%s)-86400))" --data-urlencode "end=$(date +%s)"
{"streams":412,"chunks":9180,"bytes":68719476736,"entries":214900551}
```
== example Compare narrow and broad selectors
`--stats` prints query statistics to standard error.
```bash
$ logcli query --stats --quiet --limit=10 --since=1h '{namespace="shop",app="api"} |= "timeout"' 2>&1 >/dev/null | grep -E 'TotalBytesProcessed|ExecTime'
Summary.TotalBytesProcessed: 310 MB
Summary.ExecTime: 1.2s
$ logcli query --stats --quiet --limit=10 --since=1h '{namespace="shop"} |= "timeout"' 2>&1 >/dev/null | grep -E 'TotalBytesProcessed|ExecTime'
Summary.TotalBytesProcessed: 2.9 GB
Summary.ExecTime: 9.8s
```
== example Parallelism and chunk settings
```yaml
ingester:
  chunk_target_size: 1572864
  chunk_idle_period: 30m
  max_chunk_age: 2h
limits_config:
  split_queries_by_interval: 30m
  max_query_parallelism: 32
querier:
  max_concurrent: 4
query_range:
  cache_results: true
  results_cache:
    cache:
      embedded_cache:
        enabled: true
        max_size_mb: 256
```
== fail Queries over long ranges time out
cause: Too many bytes are scanned for the available queriers and the timeout.
fix: Narrow the selector, shorten the range or record the number with the ruler; then add queriers if subqueries are queueing.
check: curl -s http://localhost:3100/loki/api/v1/index/stats -G --data-urlencode 'query={env="prod"}' --data-urlencode "start=$(($(date +%s)-2592000))"
```output
{"streams":18220,"chunks":2210044,"bytes":31885837205504,"entries":99100422031}
```
== fail Ingesters are killed for running out of memory
cause: Too many active streams, each holding an open chunk, or a sudden volume spike without limits.
fix: Remove high cardinality labels, set stream and ingestion limits and add ingesters.
check: curl -s http://localhost:3100/metrics | grep '^loki_ingester_memory_streams'
```output
loki_ingester_memory_streams{tenant="fake"} 412887
```
== fail Queries are slow although little data is selected
cause: The selected data is spread over huge numbers of tiny chunks from low volume streams.
fix: Merge streams by dropping labels such as pod, keeping them as structured metadata.
check: curl -s -G http://localhost:3100/loki/api/v1/index/stats --data-urlencode 'query={app="cron"}' --data-urlencode "start=$(($(date +%s)-86400))"
```output
{"streams":9021,"chunks":9043,"bytes":12582912,"entries":40110}
```
== practice
Take your slowest log query. Record bytes processed and duration, then improve it in three steps: a more specific selector, a line filter before the parser, and a shorter window or recording rule. Success: a table of the three measurements showing which step helped most.
== real
Operators watch request latency, discarded samples, active streams and queue length on the Loki mixin dashboards. They set query limits so one heavy request cannot starve others, and review label sets when streams grow. Caches pay off for dashboards that repeat the same queries, much less for one-off searches.
== takeaways
- Read cost follows bytes scanned; write cost follows streams and volume.
- Check index stats and query statistics before changing settings.
- Small chunks from many streams slow queries.
- Parallelism helps only queries that can be split.

> [!TIP] Run the index stats call for a new dashboard's selector; the bytes figure tells you what every refresh will read.
== quiz
? Which figure best predicts a log query's cost?
+ Bytes in the chunks its selector and time range cover
- The number of characters in the query
- The number of Grafana users
- The retention period of the tenant
= Loki scans the selected data.
? Why do many low volume streams hurt queries?
+ They produce many small chunks that must each be fetched
- They force the index to include every word
- They disable the results cache
- They move ingestion to the compactor
= Object requests and overhead grow with chunk count.
? Where should a line filter go?
+ Before parsers, so fewer lines are parsed
- After all aggregations
- Inside the tenant header
- After unwrap
= Early filtering reduces later work.
? Adding queriers did not help a queued workload's single small query. Why?
+ A query with little to split cannot use more workers
- Queriers only serve metric queries
- Extra queriers must first rebuild the chunks
- The cache is shared with ingesters
= Parallelism needs divisible work.
? What should you check before raising limits for slow queries?
+ Index stats and query statistics to see how much data is read
- The Grafana colour theme
- The age of the positions file
- The number of alert contact points
= Measure first, then change.
@@ loki-logging-zero-hero-m09-security-and-access-control
summary: Put authentication and TLS in front of Loki, keep secrets out of logs, and restrict destructive endpoints.
minutes: 35
== overview
Logs often contain the most sensitive data a company has: identifiers, addresses, sometimes tokens and passwords written by mistake. Loki has no user accounts and does not authenticate requests. Securing it means securing everything around it.

Four layers matter: who can reach the network ports, who is authenticated and which tenant they get, what is removed from lines before storage, and how stored objects are protected.

Masking at query time protects nothing, because the data is already stored and readable by anyone with access to the bucket or API. Remove secrets before they are written, and fix the application that logs them; an agent rule is a safety net, not the cure.
== how
A gateway (nginx, an API gateway or the chart's gateway) terminates TLS, authenticates the caller and **sets** `X-Scope-OrgID`, replacing any value sent by the client. Agents get write paths only; people, through Grafana, get read paths.

Ingestion traffic between Loki components uses gRPC and a gossip ring, which belong on a private network. Object storage access uses a dedicated identity limited to its buckets, with encryption and public access blocked.

| Endpoint | Risk if open | Allow |
|---|---|---|
| `/loki/api/v1/push` | forged or flooding logs | agents |
| `/loki/api/v1/query_range` | data disclosure | Grafana, authorised users |
| `/loki/api/v1/delete` | evidence destroyed | administrators |
| `/config`, `/metrics` | information about the system | operators |

In Alloy, `stage.replace` rewrites matching text and `stage.drop` discards whole lines before they leave the host. Fine grained, label based access rules are offered by Grafana Enterprise Logs and Grafana Cloud rather than open source Loki.

> [!GOTCHA] A gateway that passes through a client supplied `X-Scope-OrgID` lets any authenticated user read any tenant. Always overwrite the header from the authenticated identity.
== diagram layers | Defence around Loki
Network :: component and API ports are private
Gateway :: TLS, authentication and tenant assignment
Agent pipeline :: secrets are masked before sending
Storage :: private encrypted bucket with a narrow identity
== walkthrough
Map each gateway user to a tenant, verify that spoofing fails, and mask tokens in the agent.
== example Gateway that assigns the tenant
The tenant is derived from the authenticated user name; anything the client sent is replaced.
```nginx
map $remote_user $loki_tenant {
    payments-agent payments;
    shop-agent     shop;
}

server {
    listen 443 ssl;
    ssl_certificate     /etc/nginx/tls/loki.crt;
    ssl_certificate_key /etc/nginx/tls/loki.key;

    auth_basic           "loki";
    auth_basic_user_file /etc/nginx/loki.htpasswd;

    location = /loki/api/v1/push {
        proxy_set_header X-Scope-OrgID $loki_tenant;
        proxy_pass http://loki:3100;
    }

    location / {
        return 403;
    }
}
```
== example Verify that only pushing is possible
```bash
$ curl -s -o /dev/null -w '%{http_code}\n' https://loki.example.com/loki/api/v1/labels -u shop-agent:$PASS
403
$ curl -s -o /dev/null -w '%{http_code}\n' https://loki.example.com/loki/api/v1/labels
401
```
== example Mask bearer tokens before shipping
The capture group is the part that gets replaced.
```alloy
loki.process "mask" {
  stage.replace {
    expression = "Bearer ([A-Za-z0-9._-]+)"
    replace    = "REDACTED"
  }
  forward_to = [loki.write.default.receiver]
}
```
== fail Another team's logs are readable with an ordinary account
cause: The gateway forwards the client's X-Scope-OrgID, or Loki's own port is reachable and bypasses the gateway.
fix: Set the header from the identity at the gateway and block direct access to port 3100.
check: curl -s -o /dev/null -w '%{http_code}\n' -H 'X-Scope-OrgID: payments' http://loki:3100/loki/api/v1/labels
```output
200
```
== fail Agents receive 401 after the gateway is added
cause: The agent's write configuration has no credentials or the wrong ones.
fix: Add a basic_auth block to the loki.write endpoint and supply the password from a file or secret.
check: journalctl -u alloy | grep -m1 'status=401'
```output
... msg="final error sending batch" component_id=loki.write.default status=401 error="server returned HTTP status 401 Unauthorized (401): ..."
```
== fail Tokens still appear in stored lines
cause: The mask expression does not match the real format, or the source forwards to loki.write without passing through the process stage.
fix: Test the expression against real samples and chain the components correctly, then delete the affected entries and rotate the exposed tokens.
check: logcli query --quiet --no-labels --limit=1 --since=10m '{app="api"} |~ "Bearer [A-Za-z0-9]"'
```output
2026-12-29T10:30:12Z authorization="Bearer abc123fake" status=200
```
== practice
Put the gateway in front of a multi tenant test Loki and block its direct port. Try to read as a writer, write without credentials, and spoof another tenant header. Success: all three fail with the expected status, a legitimate push succeeds, and a test line containing a fake token arrives masked.
== real
Organizations treat log access like database access: authenticated through the identity provider, granted per team, reviewed, and audited at the gateway. Developers are given logging rules about what never to log. When a secret does land in Loki, the response is rotate first, then delete, because you cannot know who already read it.
== takeaways
- Loki relies on the surrounding layers for authentication.
- The gateway must assign, not forward, the tenant ID.
- Mask before storage and fix the source.
- Guard delete and configuration endpoints.

> [!TIP] Test the gateway by sending a forged tenant header yourself; it takes one command and catches the most serious misconfiguration.
== quiz
? Who should set X-Scope-OrgID in a secured deployment?
+ A trusted gateway based on the authenticated identity
- The end user in a query parameter
- Each application in its log lines
- The object storage service
= Anything client controlled can be forged.
? Why is query time masking insufficient?
+ The original text remains stored and accessible
- LogQL cannot replace text
- Masking removes the stream labels
- Queriers ignore line_format for tokens
= Protection must happen before storage.
? A leaked token is found in logs. What is the first action?
+ Rotate the token
- Wait for retention to remove it
- Rename the application's label
- Increase the replication factor
= Assume it has been seen.
? Which endpoint should be limited to administrators?
+ /loki/api/v1/delete
- /ready
- /loki/api/v1/push
- /loki/api/v1/labels
= It destroys stored data.
? Agents suddenly get 401 after a gateway rollout. What is missing?
+ Credentials on the agent's write endpoint
- A tenant label in every line
- A compactor working directory
- A derived field in Grafana
= The gateway now requires authentication.
@@ loki-logging-zero-hero-m10-enterprise-log-platforms
summary: Choose a deployment mode, size storage, survive zone failures and run Loki as a shared platform.
minutes: 45
== overview
A company wide log platform must absorb spikes, survive the loss of a node or zone, keep costs predictable and give teams self service without letting one of them hurt the rest.

The design choices are deployment mode, storage, replication, tenancy and limits, plus the processes around them: onboarding, upgrades and capacity review.

Operating Loki at this level is real work. If log volume is small, a single monolithic instance with object storage, or a hosted service, is more sensible than a fleet of microservices. Also decide what the platform will not do, such as long term audit archives or business analytics.
== how
**Monolithic** mode runs everything in one process and suits small volumes. **Microservices** mode runs each component separately, scaled and upgraded independently, and is the target for large installations. **Simple scalable** mode, with read, write and backend targets, is deprecated and will be removed in Loki 4.0, so do not start new deployments on it.

With a replication factor of 3, a write succeeds when two ingesters accept it. **Zone aware replication** places the copies in different zones, so one zone can fail. Chunks and index live in object storage, which provides durability; ingester write-ahead logs need persistent disks.

| Concern | Mechanism |
|---|---|
| Node or zone loss | replication factor, zone awareness, WAL |
| Fair use | per tenant limits |
| Cost | retention classes, label discipline, dropping noise |
| Query load | query frontend and scheduler queues per tenant |
| Upgrades | rolling restart, one schema period at a time |

Schema changes are made by adding a new `schema_config` entry with a `from` date in the future; existing entries must not be edited.

> [!GOTCHA] Editing the dates or format of an existing schema entry makes Loki read old data with the wrong layout. Always append a new period.
== diagram layers | A shared log platform
Agents :: collect, label and filter at the source
Gateway :: authenticates and assigns tenants
Write and read components :: scale independently
Object storage :: durable chunks and index
Operations :: limits, monitoring and capacity reviews
== walkthrough
Estimate storage, add a schema period safely and check ring health.
== example Size the stored data
200 GB of raw logs a day, an assumed 10 to 1 compression and 30 days of retention. Measure your own ratio.
```bash
$ awk 'BEGIN { printf "%.0f GB\n", 200 / 10 * 30 }'
600 GB
```
== example Add a new schema period
The first entry stays as it was; the new one starts on a future date (UTC).
```yaml
schema_config:
  configs:
    - from: "2024-01-01"
      store: tsdb
      object_store: s3
      schema: v12
      index: {prefix: index_, period: 24h}
    - from: "2027-02-01"
      store: tsdb
      object_store: s3
      schema: v13
      index: {prefix: index_, period: 24h}
```
== example Check the ingester ring
```bash
$ curl -s -H 'Accept: application/json' http://loki:3100/ring | jq -r '.shards[] | [.id, .state, .zone] | @tsv'
ingester-zone-a-0	ACTIVE	zone-a
ingester-zone-b-0	ACTIVE	zone-b
ingester-zone-c-0	ACTIVE	zone-c
```
== fail Writes fail after two ingesters are lost
cause: With replication factor 3 a write needs two healthy replicas, and both losses hit the same streams.
fix: Restore ingesters, spread replicas across zones and add pod disruption budgets so maintenance never removes two at once.
check: curl -s -H 'Accept: application/json' http://loki:3100/ring | jq -r '.shards[].state' | sort | uniq -c
```output
   2 Unhealthy
   1 ACTIVE
```
== fail Structured metadata is rejected after an upgrade
cause: The active schema period is older than v13 while structured metadata is allowed by the limits.
fix: Add a v13 schema period starting in the future, and until then set allow_structured_metadata to false.
check: loki -config.file=loki.yaml -verify-config
```output
... level=error ... err="... schema v13 is required to store Structured Metadata and use native OTLP ingestion, your schema version is v12 ..."
```
== fail One team's dashboard makes everyone's queries slow
cause: A heavy tenant fills the queriers because its parallelism and query limits are unbounded.
fix: Set per tenant max_query_parallelism, max_query_series and max_query_length, and fix the dashboard.
check: curl -s http://loki:3100/metrics | grep '^loki_query_scheduler_queue_length'
```output
loki_query_scheduler_queue_length{user="marketing"} 4096
loki_query_scheduler_queue_length{user="payments"} 3
```
== practice
Write a one page design for your own volume: deployment mode with the reason, replication and zones, object storage, tenants, default limits, retention classes and monthly storage estimate. Then test one assumption by stopping an ingester in a test cluster. Success: writes and queries continue, and your estimate states its compression ratio and where it was measured.
== real
Platform teams run Loki from a Helm chart or operator in microservices mode, monitor it with a separate Prometheus, and never let its only logs live inside itself. They publish onboarding steps and default limits, and review top talkers monthly. Upgrades are read carefully for removed storage backends and changed defaults, and rehearsed in a staging cluster first.
== takeaways
- Use monolithic for small volumes and microservices at scale; avoid new simple scalable installs.
- Replication and zones keep writes available; object storage keeps data.
- Append schema periods, never rewrite them.
- Limits and label rules keep the platform fair and affordable.

> [!TIP] Monitor Loki from outside Loki: when ingestion is broken, its own logs are the ones you cannot search.
== quiz
? Which deployment mode is deprecated and due for removal in Loki 4.0?
+ Simple scalable
- Monolithic
- Microservices
- Single tenant
= New deployments should choose monolithic or microservices.
? With replication factor 3, how many ingesters must accept a write?
+ Two
- One
- Three
- Six
= A quorum is required.
? How do you move to schema v13 on an existing cluster?
+ Add a new schema entry with a future start date
- Change the version in the existing entry
- Delete the old index and restart
- Rename the object storage bucket
= Old data keeps being read with its original schema.
? What makes one zone's failure survivable for writes?
+ Zone aware replication placing copies in different zones
- A longer retention period
- A larger results cache
- More Grafana replicas
= Losing a zone removes only one copy of each stream.
? What keeps one tenant's heavy queries from starving others?
+ Per tenant query limits and parallelism bounds
- Disabling the query frontend
- Sharing a single tenant ID
- Removing labels from all streams
= Limits bound what each tenant can consume.

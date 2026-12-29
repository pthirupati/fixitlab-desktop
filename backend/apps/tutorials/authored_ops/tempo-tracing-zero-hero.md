@@ tempo-tracing-zero-hero-m01-tracing-fundamentals
summary: Read a trace as a tree of timed spans and send your first one to Tempo with nothing but curl.
minutes: 30
== overview
A distributed trace is the record of one request as it crosses processes. Each unit of work, such as an HTTP handler, a database call or a queue publish, is a **span** with a start time, an end time, a status and a set of key/value attributes. Spans that share a 128-bit trace ID form one trace, and each span except the root names its parent, so the backend can rebuild the call tree.

Tracing answers questions that the other signals cannot: which of eleven services added the 800 ms, whether two calls ran in sequence or in parallel, and which downstream error caused the 502 the user saw. Grafana Tempo is a trace backend that keeps spans in object storage and is queried with TraceQL.

Tracing is the wrong tool for counting all events (sampling removes some), for alerting on resource saturation (use metrics), or for an audit record (traces expire and can be dropped under load). A single process with no remote calls usually gets more from a profiler.
== how
A service creates a span when work starts and ends it when work finishes. Only finished spans are exported. When the service calls another one, it puts its own trace ID and span ID into the request, normally in the W3C `traceparent` header, whose format is `version-traceid-parentid-flags`. The callee reads it and creates a child span. Nothing central assembles the trace at request time: each process ships its own spans independently, and the backend joins them by trace ID when you query.

Spans travel as OTLP, the OpenTelemetry protocol, over gRPC (port 4317) or HTTP (port 4318, path `/v1/traces`). Tempo accepts OTLP directly, though production setups usually put a collector in between.

| Part of a span | What it holds | Used for |
|---|---|---|
| trace ID / span ID / parent ID | 16, 8 and 8 bytes | building the tree |
| name | a low-cardinality operation such as `GET /orders/{id}` | grouping and search |
| kind | server, client, producer, consumer, internal | telling inbound from outbound |
| attributes | span values such as `http.response.status_code` | filtering |
| resource | process values such as `service.name` | finding the emitter |
| status and events | unset, ok or error, plus timestamped notes | failure analysis |

The duration of a parent includes the time it waited for its children. The time not covered by any child is the parent's own work, or work nobody instrumented.

> [!GOTCHA] Span timestamps come from each host's own clock. If two nodes disagree by 200 ms, a child can appear to start before its parent. Check NTP synchronisation before you believe a surprising ordering between hosts.
== diagram flow | One checkout request
Browser :: sends the request, no parent yet
API gateway :: opens the root span
Orders service :: child span, reads traceparent
Database call :: client span under orders
Tempo :: joins all spans by trace ID
== walkthrough
The first command hand-writes a single span and posts it to a Tempo that listens for OTLP over HTTP on localhost. The second searches for it by service name.
== example Send one span with curl
The timestamps are Unix nanoseconds; replace them with recent ones or the span falls outside the default search window.
```bash
$ NOW=$(date +%s); curl -s http://localhost:4318/v1/traces -H 'Content-Type: application/json' -d '{"resourceSpans":[{"resource":{"attributes":[{"key":"service.name","value":{"stringValue":"demo-shop"}}]},"scopeSpans":[{"spans":[{"traceId":"5b8efff798038103d269b633813fc60c","spanId":"eee19b7ec3c1b174","name":"GET /cart","kind":2,"startTimeUnixNano":"'$NOW'000000000","endTimeUnixNano":"'$NOW'250000000"}]}]}]}'
{"partialSuccess":{}}
```
== example Find the span again
An empty `partialSuccess` above means nothing was rejected. Give Tempo a few seconds, then search.
```bash
$ curl -sG http://localhost:3200/api/search --data-urlencode 'q={ resource.service.name = "demo-shop" }'
{"traces":[{"traceID":"5b8efff798038103d269b633813fc60c","rootServiceName":"demo-shop","rootTraceName":"GET /cart","startTimeUnixNano":"1798531200000000000","durationMs":250,...}],"metrics":{...}}
```
== fail The POST is accepted but search returns no traces
cause: The span's timestamps are hours or months old, typically because a sample payload was copied unchanged. The search covers a recent time range by default, so the span is stored but outside the window.
fix: Generate the timestamps at send time, or pass `start` and `end` (Unix seconds) that cover the span.
check: curl -s http://localhost:3200/api/v2/traces/5b8efff798038103d269b633813fc60c | head -c 80
```output
{"trace":{"resourceSpans":[{"resource":{"attributes":[{"key":"service.name"...
```
== fail curl reports "Connection refused" on port 4318
cause: Tempo has no OTLP receiver enabled, or it is bound to 127.0.0.1 inside a container, so the published port reaches nothing.
fix: Configure `distributor.receivers.otlp.protocols.http.endpoint: 0.0.0.0:4318`, publish the port and restart Tempo.
check: curl -s -o /dev/null -w '%{http_code}\n' http://localhost:3200/ready
```output
200
```
== fail Each service shows up as its own one-span trace
cause: The callee never received or never read the caller's context, so it started a new trace. A proxy that strips unknown headers, or an HTTP client that is not instrumented, produces this.
fix: Log the incoming `traceparent` header at the callee. Instrument the outbound client of the caller and allow the header through any proxy between them.
check: curl -sG http://localhost:3200/api/search --data-urlencode 'q={ trace:rootService = "orders" }'
```output
{"traces":[{"traceID":"9a1c...","rootServiceName":"orders","rootTraceName":"POST /orders",...
```
== practice
Extend the curl payload to three spans with the same trace ID: a server span `GET /cart`, a child `SELECT cart` of kind 3 (client) carrying `parentSpanId` equal to the server span's ID, and a second child that starts after the first ends and has `"status":{"code":2}`. You have succeeded when a search for `{ status = error }` returns the trace and the trace view in Grafana shows two sequential bars under one parent.
== real
Teams start by tracing the request path that pages them most often, not every service at once. The first useful result is usually unglamorous: a loop that makes forty identical queries, or a retry hidden inside a client library. The cost is real too. Each hop needs instrumentation, one uninstrumented proxy or queue splits traces, and storage grows with request volume, which forces a sampling decision sooner than most teams expect.
== takeaways
- A trace is a set of spans sharing a trace ID; parent IDs turn the set into a tree.
- Context must travel inside the request itself, or the next service starts a new trace.
- `service.name` is a resource attribute and is the first thing you search on.
- Gaps between a parent and its children are either local work or missing instrumentation.

> [!TIP] When a trace looks too short, compare the root span's duration with the latency the load balancer logged for the same request. A large difference means time was spent before your first instrumented handler ran.
== quiz
? A child span appears to start 150 ms before its parent on another host. What is the most likely explanation?
+ The two hosts' clocks disagree
- The parent ID was generated twice
- Tempo reorders spans by arrival time
- The child was sampled and the parent was not
= Each process stamps spans with its own clock and the backend does not correct the values it stores.
? Which field lets Tempo place a database span under the HTTP handler span that issued it?
+ The parent span ID
- The span kind
- The resource attributes
- The span status
= All spans of a trace share the trace ID; only the parent span ID expresses the tree.
? Two services each produce complete spans, but every request yields two unrelated traces. Where do you look first?
+ Whether the traceparent header reaches the callee
- Whether both services use the same service name
- Whether the object storage bucket has a lifecycle rule
- Whether the spans have an explicit ok status
= A new trace ID on the callee means it did not receive or did not extract the context.
? Why should a span name be `GET /users/{id}` and not `GET /users/4821`?
+ Templated names keep operations groupable and low in cardinality
- Tempo rejects any span name that contains digits
- Span names are limited to the route prefix by OTLP
- The raw ID would be used as the trace ID
= Names are used to group operations; put the concrete ID in an attribute.
? For which need is tracing alone a poor fit?
+ Counting every failed payment for an audit
- Finding which hop added latency to one request
- Seeing whether two downstream calls ran in parallel
- Locating the service that first returned an error
= Traces can be sampled or dropped and they expire, so they are not a complete record.

@@ tempo-tracing-zero-hero-m02-tempo-architecture
summary: Follow a span from distributor to object storage and run a single-binary Tempo you can inspect.
minutes: 30
== overview
Tempo's design choice is to keep almost no index. Spans are written as Apache Parquet blocks into object storage (S3, GCS, Azure Blob, or a local directory for testing), and queries scan the columns they need in parallel. That makes retention cheap and ingestion simple, at the price of queries that cost CPU and reads in proportion to the data in the time range.

The same binary runs in two shapes. In **monolithic** mode (`-target=all`, the default) one process does everything and needs no other service. In **microservices** mode each role is scaled separately and a Kafka-compatible queue sits between writing and storing. Tempo 3.0 introduced this layout and removed the old ingester and compactor, so configuration written for 2.x needs changes before it starts.

Start monolithic. Move to microservices when one process cannot take the write rate or you cannot accept that a restart interrupts both ingestion and queries. Tempo is a poor choice if you need instant lookup by arbitrary attribute over months of data on small compute.
== how
The **distributor** receives spans, checks tenant limits and forwards them. In microservices mode it shards by trace ID into Kafka partitions and acknowledges once Kafka has the write. Three independent consumers then read the queue: the **live-store** serves recent data to queries, the **block-builder** turns the stream into Parquet blocks in object storage, and the optional **metrics-generator** derives request metrics. In monolithic mode the distributor hands data to the live-store in-process and no Kafka is involved.

On the read side the **query frontend** splits a query into jobs over time ranges and blocks. **Queriers** execute them against live-stores for recent data and object storage for older data, and the frontend merges the results. A **backend scheduler** and **backend worker** compact small blocks into larger ones, apply retention and maintain the blocklist.

| Component | Stateful data | If it stops |
|---|---|---|
| distributor | none | ingestion fails at the edge |
| live-store | recent traces and its WAL | the newest data is not queryable |
| block-builder | its Kafka position | blocks are delayed, Kafka holds the data |
| backend worker | none | block count grows, queries slow |
| query frontend and querier | caches | queries fail, ingestion continues |

> [!GOTCHA] `backend: local` is only for monolithic mode. Separate processes cannot see each other's disks, so a microservices deployment needs a real object store.
== diagram flow | Write path in microservices mode
Distributor :: validates and shards by trace ID
Kafka :: durable queue, acknowledges the write
Block-builder :: builds Parquet blocks
Object storage :: long-term home of all traces
Querier :: reads blocks when asked
== walkthrough
The first example is a complete monolithic configuration. The second asks the running process what it loaded.
== example Minimal monolithic configuration
```yaml
server:
  http_listen_port: 3200

distributor:
  receivers:
    otlp:
      protocols:
        grpc:
          endpoint: 0.0.0.0:4317
        http:
          endpoint: 0.0.0.0:4318

storage:
  trace:
    backend: local
    wal:
      path: /var/tempo/wal
    local:
      path: /var/tempo/blocks

usage_report:
  reporting_enabled: false
```
== example Ask Tempo about itself
```bash
$ curl -s http://localhost:3200/status/services
...
$ curl -s http://localhost:3200/ready
ready
```
== fail Tempo 3.x exits at startup on a configuration that worked on 2.x
cause: The file still has `ingester`, `ingester_client`, `compactor` or `metrics_generator_client` sections. Those components no longer exist and the parser rejects unknown fields.
fix: Delete the removed sections, move compaction settings to the backend scheduler and worker, and check overrides are in the scoped format (`tempo-cli migrate overrides-config`).
check: tempo -config.file=/etc/tempo.yaml
```output
failed parsing config: failed to parse configFile /etc/tempo.yaml: yaml: unmarshal errors:
  line 14: field ingester not found in type app.Config
```
== fail Ingestion succeeds but traces disappear after the container is recreated
cause: The local backend and WAL point at a directory inside the container's writable layer.
fix: Mount a volume at `/var/tempo`, or use an object storage backend.
check: docker inspect -f '{{ range .Mounts }}{{ .Destination }} {{ end }}' tempo
```output
/etc/tempo.yaml
```
== fail A recent trace is missing while older ones are found
cause: Recent data is served by live-stores. In microservices mode a live-store that is down or far behind Kafka leaves the newest window unanswered.
fix: Restore the live-store and let it catch up; watch consumer lag on the partition before blaming the client.
check: curl -s -o /dev/null -w '%{http_code}\n' http://live-store-0:3200/ready
```output
503
```
== practice
Run Tempo with the configuration above and a volume on `/var/tempo`. Send a few spans, then list the files under `/var/tempo/blocks` over the next few minutes. Restart the container and confirm that a trace sent before the restart is still returned by ID. Finally add an `ingester:` section and read the startup error, so you recognise it in an upgrade.
== real
Small teams often run one monolithic Tempo with S3 for a long time, and that is a sound choice. The move to microservices brings Kafka, which is a system in its own right with partitions, retention and lag to watch. Teams that already run Kafka find this cheap; others should count the operating cost. Upgrades across major versions deserve a staging run with the real configuration file, because removed blocks stop the process instead of being ignored.
== takeaways
- Tempo stores Parquet blocks in object storage and keeps very little index.
- Monolithic mode needs no Kafka; microservices mode requires it.
- Live-stores answer for recent data, object storage answers for the rest.
- Compaction and retention belong to the backend scheduler and worker.

> [!TIP] `/status/config?mode=diff` prints only the settings that differ from the defaults, which is the fastest way to see what an inherited Tempo actually changes.
== quiz
? In a microservices deployment, at what point does the distributor acknowledge a write?
+ Once the queue has accepted it
- Once the block-builder has flushed a Parquet block
- Once a querier has read the span back
- Once the backend worker has compacted the block
= The Kafka-compatible queue is the durable log; the consumers read from it afterwards.
? Traces older than an hour are searchable but the last few minutes are empty. Which component do you inspect first?
+ Live-store
- Backend worker
- Object storage bucket policy
- Backend scheduler
= Live-stores serve recent data; older data already sits in object storage and is unaffected.
? Why can a microservices deployment not use the local storage backend?
+ Separate processes cannot read each other's disks
- The local backend cannot write Parquet
- Kafka refuses to start without an object store
- Local storage has no write-ahead log
= Block-builders write and queriers read, so both need the same store.
? What grows if backend workers are stopped for a day?
+ The number of small blocks a query must open
- The number of Kafka partitions
- The size of each individual span
- The number of tenants in the overrides file
= Workers compact blocks; without them the blocklist gets long and queries slow down.
? A team has one small service and low traffic. Which deployment fits best?
+ Monolithic mode with object storage
- Microservices mode with a Kafka cluster
- Microservices mode with local disks
- Two distributors and no storage backend
= Monolithic mode avoids Kafka and is adequate until one process can no longer keep up.

@@ tempo-tracing-zero-hero-m03-opentelemetry-instrumentation
summary: Instrument a Python service automatically, add the spans that matter by hand, and verify what leaves the process.
minutes: 35
== overview
Instrumentation is the code that creates spans. OpenTelemetry splits it into an **API** that application and library code calls, an **SDK** that decides what to sample, batch and export, and **instrumentation libraries** that wrap common frameworks so you get server, client and database spans without editing handlers. The API does nothing until an SDK is configured, which is why libraries can depend on it safely.

Zero-code (automatic) instrumentation gives you the edges of a service quickly: requests in, calls out. It knows nothing about your business, so it cannot tell you that the slow part was pricing a basket of 400 items. Manual spans and attributes fill that gap.

Do not wrap every function in a span. Each one costs memory, export bandwidth and storage, and a trace of 5,000 trivial spans is harder to read than one of twelve meaningful ones. Instrument boundaries first, then the few internal steps whose duration you would act on.
== how
The SDK holds a `TracerProvider` with a resource (who you are), a sampler (whether to record) and span processors (what to do with finished spans). The usual processor batches spans in a bounded queue and exports them on a background thread, so a slow backend does not block requests. When the queue is full, new spans are dropped, not buffered without limit.

Context lives in the running execution (thread-local or async context). A span started with "start as current span" becomes the parent of anything created inside its scope. Instrumented clients read that context and inject `traceparent`; instrumented servers extract it.

Most SDKs read the same environment variables, so configuration can stay out of code.

| Variable | Effect |
|---|---|
| `OTEL_SERVICE_NAME` | sets `service.name` |
| `OTEL_RESOURCE_ATTRIBUTES` | extra resource pairs, `k=v,k2=v2` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | base URL of the receiver |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `grpc` or `http/protobuf` |
| `OTEL_TRACES_EXPORTER` | `otlp`, `console` or `none` |
| `OTEL_TRACES_SAMPLER` | for example `parentbased_traceidratio` |

> [!GOTCHA] With HTTP, the general endpoint variable is a base URL and the SDK appends `/v1/traces`. The signal-specific `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` is used exactly as written, so it must include the path.
== diagram layers | Inside an instrumented process
Your code :: manual spans and attributes through the API
Instrumentation libraries :: spans for framework and client calls
SDK :: sampler, resource, batch processor
OTLP exporter :: sends to collector or Tempo
== walkthrough
The first block installs the Python agent and runs an app with console export, which shows spans without any backend. The second adds one manual span where automatic instrumentation is blind.
== example Run a Flask app under zero-code instrumentation
```bash
$ pip install opentelemetry-distro opentelemetry-exporter-otlp
$ opentelemetry-bootstrap -a install
$ OTEL_SERVICE_NAME=orders OTEL_TRACES_EXPORTER=console OTEL_METRICS_EXPORTER=none OTEL_LOGS_EXPORTER=none opentelemetry-instrument flask --app app run -p 8000
...
{
    "name": "GET /orders/<int:order_id>",
    "kind": "SpanKind.SERVER",
    "parent_id": null,
    "resource": { "attributes": { "service.name": "orders", ... } }
    ...
}
```
== example Add a manual span with attributes and error status
```python
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

tracer = trace.get_tracer("orders.pricing")

def price_basket(items):
    with tracer.start_as_current_span("price_basket") as span:
        span.set_attribute("basket.items", len(items))
        try:
            return sum(i["qty"] * i["unit_price"] for i in items)
        except KeyError as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, "bad basket line"))
            raise
```
== fail The service logs export failures with status 404
cause: `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` was set to the base URL without `/v1/traces`, or the general variable already contained the path and the SDK appended it a second time.
fix: Set `OTEL_EXPORTER_OTLP_ENDPOINT=http://tempo:4318` and unset the signal-specific one.
check: env | grep '^OTEL_EXPORTER'
```output
OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://tempo:4318
OTEL_EXPORTER_OTLP_PROTOCOL=http/protobuf
```
== fail Traces appear under the name unknown_service
cause: No `service.name` was given, so the SDK used its default.
fix: Set `OTEL_SERVICE_NAME` in the deployment manifest, one distinct value per service.
check: curl -s http://localhost:3200/api/v2/search/tag/resource.service.name/values
```output
{"tagValues":[{"type":"string","value":"unknown_service:python"}],...}
```
== fail Manual spans start a new trace inside a background thread
cause: The current context does not automatically follow work handed to a thread pool in every runtime or library, so the new span has no parent.
fix: Capture the context before submitting (`opentelemetry.context.get_current()`), attach it in the worker and detach afterwards, or use the threading instrumentation package.
check: curl -sG http://localhost:3200/api/search --data-urlencode 'q={ name = "price_basket" }'
```output
{"traces":[{"traceID":"71be...","rootServiceName":"orders","rootTraceName":"price_basket",...
```
== practice
Write a two-route Flask app where one route calls the other with `requests`. Run both under `opentelemetry-instrument` with different service names and export to a local Tempo. Then add the `price_basket` span with one business attribute. Success means a single trace with a server span, a client span, a second server span and your manual span, and `{ span.basket.items > 3 }` finds it.
== real
Platform teams usually ship instrumentation as a default: the agent in the base image or an operator that injects it, plus a small set of required resource attributes such as environment and version. Application teams then add a handful of manual spans. Trouble at scale comes from attribute sprawl, where each team invents its own key for customer or region. Agree on names early and prefer the OpenTelemetry semantic conventions where one exists.
== takeaways
- The API is a no-op until an SDK is configured.
- Automatic instrumentation covers boundaries; business steps need manual spans.
- The batch processor drops spans when its queue fills, it does not block requests.
- Set the service name explicitly in every deployment.

> [!TIP] Run with `OTEL_TRACES_EXPORTER=console` when a span is missing in Tempo. If it prints locally, the problem is in the export path; if it does not, the problem is in the instrumentation or the sampler.
== quiz
? A library calls the OpenTelemetry API, but the application never configures an SDK. What happens to its spans?
+ They are discarded by the no-op implementation
- They are written to a local spool file
- They are sent to localhost port 4317 by the API
- They raise an error at the first call
= The API alone does nothing, which makes it safe for libraries to depend on.
? Which setting is used exactly as written, with no path appended?
+ OTEL_EXPORTER_OTLP_TRACES_ENDPOINT
- OTEL_EXPORTER_OTLP_ENDPOINT
- OTEL_SERVICE_NAME
- OTEL_EXPORTER_OTLP_PROTOCOL
= Signal-specific endpoints are full URLs; the general one is a base URL for HTTP.
? The backend is unreachable for ten minutes under heavy load. What should you expect from the batch processor?
+ Spans are dropped once its queue is full
- Requests block until the backend returns
- The queue grows until the process is killed
- Spans are resent from disk on recovery
= The queue is bounded and in memory.
? An exception is handled inside a manual span. How do you make the span show as failed?
+ Set the span status to error
- Add an attribute named failed
- End the span twice
- Rename the span to include the word error
= Status is what TraceQL's status intrinsic and error highlighting read.
? Automatic instrumentation shows a 2 s server span with a 50 ms database child. What is the best next step?
+ Add manual spans around the costly internal steps
- Raise the sampling ratio to one hundred percent
- Switch the exporter from gRPC to HTTP
- Increase the batch queue size
= The unexplained time is inside your own code, which no library wraps.

@@ tempo-tracing-zero-hero-m04-trace-ingestion-and-storage
summary: Put a collector in front of Tempo, understand its limits, and read the discard counters when spans go missing.
minutes: 35
== overview
Ingestion is the path from a process to a stored block. You can point SDKs straight at Tempo, but most setups send to an OpenTelemetry Collector (or Grafana Alloy) first. The collector gives one place to batch, retry, drop or redact data, and lets you change backends without redeploying applications.

Tempo then protects itself with per-tenant limits: how many bytes per second a tenant may send, how many traces may be live at once, and how large one trace may grow. When a limit is hit, data is refused or discarded, and the only honest answer to "where is my trace" is in the counters.

Storage is time-boxed. Blocks are immutable Parquet files; the backend workers merge small ones and delete those past retention. A collector adds a hop and a component to run, so for a single service on a laptop it is unnecessary.
== how
A collector pipeline is receivers, then processors in the listed order, then exporters. `memory_limiter` should come first so it can refuse data before the process runs out of memory, and `batch` or exporter batching reduces the number of requests. Exporters have a sending queue with retries; when the queue is full, data is lost and the failure counter rises.

In Tempo the distributor enforces the byte rate. Per-trace and live-trace limits are enforced later, by the live-store and block-builder, so a sender can receive success and still have part of a trace discarded. All drops are counted in `tempo_discarded_spans_total` with a `reason` label.

| reason | Meaning | Limit |
|---|---|---|
| `rate_limited` | tenant byte rate exceeded | `ingestion.rate_limit_bytes`, `burst_size_bytes` |
| `live_traces_exceeded` | too many traces open at once | `ingestion.max_traces_per_user` |
| `trace_too_large` | one trace over the size cap | `global.max_bytes_per_trace`, default 5 MB |

Retention is the backend's block retention, which a tenant override (`compaction.block_retention`) can change.

> [!GOTCHA] A tenant entry in the per-tenant overrides file does not inherit missing fields from `defaults`. Raising only the rate limit for one tenant can leave its other limits at unintended values, so write each block completely.
== diagram flow | From SDK to block
SDK :: batches and exports OTLP
Collector :: limits memory, batches, retries
Distributor :: applies the tenant byte rate
Block-builder :: writes Parquet blocks
Retention :: workers delete expired blocks
== walkthrough
The first example is a collector configuration that forwards to Tempo. The second sets tenant limits, and the third reads the discard counter.
== example Collector in front of Tempo
```yaml
receivers:
  otlp:
    protocols:
      grpc:
        endpoint: 0.0.0.0:4317
      http:
        endpoint: 0.0.0.0:4318

processors:
  memory_limiter:
    check_interval: 1s
    limit_mib: 800
    spike_limit_mib: 200
  batch: {}

exporters:
  otlp:
    endpoint: tempo:4317
    tls:
      insecure: true

service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [memory_limiter, batch]
      exporters: [otlp]
```
== example Limits and retention in Tempo
```yaml
overrides:
  defaults:
    ingestion:
      rate_limit_bytes: 15000000
      burst_size_bytes: 20000000
      max_traces_per_user: 10000
    global:
      max_bytes_per_trace: 5000000
    compaction:
      block_retention: 336h
```
== example Watch for discarded data
```bash
$ curl -s http://localhost:3200/metrics | grep -E '^tempo_(distributor_spans_received|discarded_spans)_total'
tempo_distributor_spans_received_total{tenant="single-tenant"} 182430
tempo_discarded_spans_total{reason="rate_limited",tenant="single-tenant"} 1204
```
== fail The collector reports ResourceExhausted from Tempo
cause: The tenant's byte rate is above `rate_limit_bytes`, often after a new service starts sending large attributes such as whole request bodies.
fix: Find the noisy sender first. Then trim its attributes or raise the limit and burst for that tenant.
check: docker logs tempo 2>&1 | grep RATE_LIMITED | tail -1
```output
... msg="pusher failed to consume trace data" err="rpc error: code = ResourceExhausted desc = RATE_LIMITED: ingestion rate limit (15000000 bytes) exceeded while adding 48211 bytes"
```
== fail A long batch job's trace is incomplete
cause: The trace exceeded `max_bytes_per_trace`. The sender saw success because this limit is applied after the distributor.
fix: Split the job into one trace per unit of work and connect them with span links, rather than raising the cap without bound.
check: curl -s http://localhost:3200/metrics | grep 'reason="trace_too_large"'
```output
tempo_discarded_spans_total{reason="trace_too_large",tenant="single-tenant"} 3891
```
== fail The collector log shows a TLS handshake error to Tempo
cause: The exporter defaults to TLS and Tempo's receiver is listening in plain text.
fix: Set `tls.insecure: true` only on a trusted network, or enable TLS on the Tempo receiver and give the exporter the CA.
check: docker logs otelcol 2>&1 | grep -m1 handshake
```output
... "error": "rpc error: code = Unavailable desc = connection error: desc = \"transport: authentication handshake failed: tls: first record does not look like a TLS handshake\"" ...
```
== practice
Run the collector in front of Tempo. Set `rate_limit_bytes` and `burst_size_bytes` to 10000, then run `telemetrygen traces --otlp-insecure --rate 500 --duration 30s` against the collector. Confirm that `tempo_discarded_spans_total{reason="rate_limited"}` rises, restore the limit, and confirm the counter stops moving.
== real
Teams alert on the discard counter and on collector export failures, because both mean traces are vanishing while applications look healthy. Limits are sized from measured bytes per second with headroom for a deploy spike. At larger scale the collector is split into agents near the workloads and a gateway tier, which keeps retry queues and credentials in fewer places. Retention is a cost decision: most investigations use the last few days.
== takeaways
- Put `memory_limiter` first in the pipeline.
- Rate limits reject at the distributor; size and live-trace limits discard later.
- `tempo_discarded_spans_total` by `reason` explains missing data.
- Tenant override blocks must be complete.

> [!TIP] Compare the collector's sent spans with Tempo's received spans over the same interval. A gap between them locates the loss on the network or in the collector before you touch Tempo's limits.
== quiz
? The sender got success responses, yet parts of very large traces are missing. Which limit explains this?
+ Maximum bytes per trace
- Ingestion rate limit
- Maximum receive message size of the SDK
- Collector memory limit
= The per-trace limit is enforced after the distributor has already accepted the data.
? Why is memory_limiter placed first among processors?
+ It can refuse data before later stages hold it
- Processors after it run on separate threads
- It is the only processor that may follow a receiver
- It compresses data for the next processor
= Refusing early pushes back on senders while memory is still available.
? A tenant override sets only rate_limit_bytes. What is the risk?
+ Other fields are not inherited from the defaults
- Tempo refuses all data for that tenant
- The default rate still takes precedence
- The override applies to every tenant
= A matching tenant entry replaces the defaults rather than merging with them.
? Which counter is the direct evidence that Tempo dropped spans?
+ tempo_discarded_spans_total
- tempo_distributor_spans_received_total
- up
- process_resident_memory_bytes
= It is labelled with the reason for the drop.
? A nightly job produces one trace with millions of spans. What is the better design?
+ One trace per work item, joined by span links
- A larger trace size limit every time it fails
- A lower sampling rate for the whole company
- Sending the job's spans twice for safety
= Smaller traces stay within limits and remain readable.

@@ tempo-tracing-zero-hero-m05-traceql-queries
summary: Go from a vague complaint to the exact span with TraceQL filters, structural operators and trace metrics.
minutes: 35
== overview
TraceQL is Tempo's query language. A query selects **spansets**: braces hold conditions on a single span, operators relate spansets inside one trace, and pipelines aggregate them. The result is a list of traces with the spans that matched, not a list of log lines.

It matters because opening traces one at a time does not scale. With TraceQL you can ask for checkout requests over two seconds in which the payments service returned an error somewhere below, which would be impossible from a trace ID alone.

It also turns spans into time series with functions such as `rate()`, useful for questions nobody created a metric for in advance. Those queries scan stored data at query time, so they cost far more than reading a pre-computed Prometheus metric. Do not build a permanent wallboard or an alert rule of record on them when a counter would do.
== how
Attributes are addressed by scope: `resource.` for process attributes and `span.` for span attributes. A leading dot (`.name`) searches both and is slower. **Intrinsics** are built-in fields written with a colon form (`span:duration`, `span:status`, `span:name`, `trace:duration`, `trace:rootService`), and the short forms `duration`, `status`, `name` and `kind` also work.

All conditions inside one pair of braces must be true of the same span. `{ A } && { B }` only requires that the trace contains a span matching each. Structural operators add shape, and they return the spans from the right-hand side.

| Operator | Matches |
|---|---|
| `{A} >> {B}` | B is a descendant of A |
| `{A} > {B}` | B is a direct child of A |
| `{A} ~ {B}` | B is a sibling of A |
| `{A} && {B}` | both exist anywhere in the trace |

Queries run over a time range. The frontend splits it into jobs, so a narrow range and a resource attribute filter are the two cheapest ways to make a query fast. Parquet lets Tempo read only the referenced columns.

> [!GOTCHA] String values need double quotes and numbers must not have them. `span.http.response.status_code = "500"` compares a string and silently matches nothing when the attribute is stored as an integer.
== diagram map | What a TraceQL query is built from | Query
Spanset filter :: conditions on one span in braces
Structural operator :: relates spans by ancestry
Aggregate :: count, avg, max, min, sum
Select :: extra fields to return
Metrics function :: rate or quantile over time
== walkthrough
Start broad, then tighten. The examples filter by service and latency, then by relationship, then turn spans into a metric.
== example Slow requests with a failing dependency
```text
{ resource.service.name = "checkout" && span:kind = server && span:duration > 2s }
  >> { resource.service.name = "payments" && span:status = error }
  | select(span.http.response.status_code, resource.service.version)
```
== example The same idea over the HTTP API
```bash
$ curl -sG http://localhost:3200/api/search --data-urlencode 'q={ resource.service.name = "payments" && status = error }' --data-urlencode 'limit=2'
{"traces":[{"traceID":"2f3e0cee77ae5dc9c17ade3689eb2e54","rootServiceName":"checkout","rootTraceName":"POST /checkout","durationMs":2411,...},...],"metrics":{...}}
```
== example Spans as time series
The first line graphs error rate per operation; the second graphs the 99th percentile latency per service; the third finds chatty traces.
```text
{ resource.service.name = "checkout" && status = error } | rate() by (name)
{ kind = server } | quantile_over_time(span:duration, .99) by (resource.service.name)
{ resource.service.name = "orders" && span.db.system.name = "postgresql" } | count() > 20
```
== fail The query returns a parse error
cause: A condition was written outside the braces, a string was left unquoted, or SQL-style `and` was used instead of `&&`.
fix: Put all span conditions inside braces and combine with `&&` or `||`.
check: curl -sG http://localhost:3200/api/search --data-urlencode 'q={ status = error and duration > 1s }'
```output
invalid TraceQL query: parse error at line 1, col 20: syntax error: unexpected IDENTIFIER
```
== fail A filter you know should match returns nothing
cause: The attribute has a different name or scope. Older instrumentation emits `http.status_code` while newer emits `http.response.status_code`.
fix: List the tag names that actually exist and use the real one.
check: curl -s 'http://localhost:3200/api/v2/search/tags?scope=span'
```output
{"scopes":[{"name":"span","tags":["http.method","http.status_code",...
```
== fail The query times out over a week of data
cause: An unscoped, unfiltered query has to scan every block in the range.
fix: Shorten the range, add `resource.service.name`, and use scoped attributes instead of the leading-dot form.
check: curl -s http://localhost:3200/metrics | grep -c '^tempodb_blocklist_length'
```output
1
```
== practice
Generate traffic where one route sometimes errors in a downstream service. Write three queries: one that lists error spans by service, one using `>>` that returns only traces where the frontend request led to the downstream error, and one with `rate()` by `name`. Verify the structural query returns fewer traces than the plain error query after you also send a direct call to the downstream service.
== real
In incidents, engineers usually start from a metric alert, then use TraceQL to find representative failing traces from that window. Teams keep a short list of saved queries per service: slowest requests, errors by dependency, excessive database calls. The common mistake is searching a long range with no service filter and concluding Tempo is slow. Another is trusting a trace-derived rate on sampled data as though it counted every request.
== takeaways
- Conditions within one pair of braces apply to one span.
- `>>` and `>` express causality that `&&` cannot.
- Scoped attributes and a service filter make queries cheaper.
- Quote strings, leave numbers bare.

> [!TIP] When you do not know the attribute name, open one matching trace in Grafana and copy the key from the span detail. It takes less time than guessing across two naming conventions.
== quiz
? What does `{ name = "a" && status = error }` require?
+ One span that is both named a and in error
- A span named a and any other span in error
- A trace whose root is named a and has an error
- Two sibling spans with those properties
= Conditions in one pair of braces are evaluated against the same span.
? In `{ resource.service.name = "web" } >> { status = error }`, which spans are returned?
+ The error spans that descend from web
- The web spans that have error descendants
- Every span of every matching trace
- Only root spans from web
= Structural operators return the right-hand side.
? A filter `span.http.response.status_code = "503"` finds nothing although 503s exist. What is the likely reason?
+ A string is compared with an integer attribute
- Status codes are only searchable as resource attributes
- TraceQL cannot filter values above 500
- The operator should be a double equals sign
= The type of the literal must match the stored type.
? Which change usually reduces query cost the most for a broad search?
+ Narrowing the time range and filtering on service
- Adding a select stage with many fields
- Switching to the leading-dot attribute form
- Raising the result limit
= Fewer blocks and more selective columns mean less data scanned.
? Why be careful reading `rate()` over trace data?
+ Sampled traffic makes it undercount requests
- It only works on root spans
- It reports bytes, not spans
- It ignores the selected time range
= The function counts stored spans, and sampling removes some before storage.

@@ tempo-tracing-zero-hero-m06-grafana-correlation
summary: Wire Grafana so you can jump from a metric spike to a trace and from that trace to its logs.
minutes: 35
== overview
A trace shows where time went but rarely why a line of code failed; logs do. Metrics show that something is wrong but not which request. Correlation is the set of links that lets you move between the three without copying IDs by hand.

Grafana provides them as data source settings: **trace to logs** and **trace to metrics** on the Tempo data source, **derived fields** on the Loki data source to turn a trace ID in a log line into a link, and **exemplars** on the Prometheus data source so a point on a latency graph opens the trace that produced it. The metrics-generator can also build request metrics and a service graph from the spans themselves.

The links are only as good as the shared names. If logs label a service `app` and spans call it `service.name`, a link produces an empty result. Correlation is not worth configuring before the three signals agree on identifiers.
== how
Each link is a query template. When you click a span, Grafana takes the span's attributes and time range, fills the template and runs it against the other data source. The tag mapping says which span attribute becomes which log label, and the time shifts widen the window because log lines can be written slightly after a span ends.

In the other direction the application must write the trace ID into its logs; most logging libraries have an OpenTelemetry integration for that. Exemplars need the metrics producer to attach a trace ID to samples and Prometheus to store them (`--enable-feature=exemplar-storage`).

The metrics-generator consumes spans inside Tempo and remote-writes `traces_spanmetrics_*` and `traces_service_graph_*` series to a Prometheus-compatible store. It is off until a processor is enabled for the tenant.

| Jump | Configured on | Needs |
|---|---|---|
| trace to logs | Tempo data source | matching labels |
| log to trace | Loki data source | trace ID in the line |
| metric to trace | Prometheus data source | exemplars |
| service graph | Tempo data source | generator metrics |

> [!GOTCHA] In a provisioning file, write `$${__value.raw}` with two dollar signs. With one, Grafana expands it as an environment variable while loading the file and the link ends up empty.
== diagram flow | From alert to root cause
Latency graph :: exemplar dot on the p99 spike
Trace view :: shows the slow span
Logs link :: query for that service and trace ID
Log line :: the exception that explains it
== walkthrough
The first file provisions both data sources with links in each direction. The second enables generated metrics in Tempo.
== example Provision the links
```yaml
apiVersion: 1
datasources:
  - name: Tempo
    type: tempo
    uid: tempo
    url: http://tempo:3200
    jsonData:
      tracesToLogsV2:
        datasourceUid: loki
        spanStartTimeShift: -5m
        spanEndTimeShift: 5m
        tags:
          - key: service.name
            value: service_name
        filterByTraceID: true
      serviceMap:
        datasourceUid: prometheus
      nodeGraph:
        enabled: true
  - name: Loki
    type: loki
    uid: loki
    url: http://loki:3100
    jsonData:
      derivedFields:
        - name: TraceID
          matcherRegex: 'trace_id=(\w+)'
          url: '$${__value.raw}'
          datasourceUid: tempo
```
== example Turn on the metrics-generator
```yaml
metrics_generator:
  storage:
    path: /var/tempo/generator/wal
    remote_write:
      - url: http://prometheus:9090/api/v1/write
        send_exemplars: true
overrides:
  defaults:
    metrics_generator:
      processors: [service-graphs, span-metrics]
```
== example Confirm the generated series arrive
Prometheus must run with `--web.enable-remote-write-receiver` to accept the push.
```bash
$ curl -sG http://localhost:9090/api/v1/query --data-urlencode 'query=sum by (client, server) (rate(traces_service_graph_request_total[5m]))'
{"status":"success","data":{"resultType":"vector","result":[{"metric":{"client":"checkout","server":"payments"},"value":[1798531200.1,"4.2"]}]}}
```
== fail "Logs for this span" returns no lines
cause: The mapped label does not exist in Loki, for example the span has `service.name=orders` while the log stream is labelled `app="orders"`.
fix: Set the tag mapping `value` to the real label name, or make the log pipeline add `service_name`.
check: curl -s http://localhost:3100/loki/api/v1/labels
```output
{"status":"success","data":["app","namespace","pod"]}
```
== fail The service graph tab is empty
cause: The processor is not enabled for the tenant, or Prometheus rejects the remote write because its receiver is off.
fix: Add `service-graphs` to the tenant's processors and start Prometheus with the receiver flag.
check: curl -s -o /dev/null -w '%{http_code}\n' -X POST http://localhost:9090/api/v1/write
```output
404
```
== fail The trace ID in a log line is not clickable
cause: The regex does not match the log format, for example JSON logs write `"trace_id":"abc"` and the pattern expects `trace_id=`.
fix: Change `matcherRegex` to fit the real line, with exactly one capture group for the ID.
check: logcli query --limit=1 '{app="orders"} |= "trace_id"'
```output
... {"level":"error","trace_id":"5b8efff798038103d269b633813fc60c","msg":"charge failed"}
```
== practice
Bring up Tempo, Loki, Prometheus and Grafana with the provisioning above. Make one service log the current trace ID on each request. Prove both directions: click a span and get its log lines, then click the ID in a log line and land on the same trace. Then enable the generator and check that the service graph shows an edge between two of your services.
== real
Teams that benefit most standardise a few resource attributes across all three signals and enforce them in the collector. Generated span metrics are convenient, but their series count grows with every span name and dimension, so teams keep names templated and watch active series. Where applications already expose request metrics, some skip span-metrics and use the generator only for the service graph.
== takeaways
- Each link is a templated query built from span attributes and time.
- Label names must match across signals or links return nothing.
- Service graphs need the metrics-generator and a store that accepts remote write.
- Escape Grafana variables as `$$` in provisioning files.

> [!TIP] After changing a tag mapping, open the link and read the generated query in Explore before judging it. The wrong label is usually visible in the first line.
== quiz
? Trace to logs runs but returns nothing, while the logs exist. What is the most common cause?
+ The mapped label name differs from the log labels
- Tempo cannot link to Loki without exemplars
- The logs were written in JSON
- The trace is older than five minutes
= The template queries whatever label you mapped, whether or not it exists.
? What lets a point on a latency graph open a specific trace?
+ An exemplar carrying the trace ID
- The service graph processor
- A derived field on the Loki source
- The trace to metrics setting
= Exemplars attach trace IDs to metric samples.
? Why widen the time shifts for trace to logs?
+ Log lines can be stamped just outside the span window
- Loki only indexes whole hours
- Tempo stores timestamps in local time
- The shift sets how long traces are retained
= A narrow window can miss lines written slightly before or after the span.
? Which component produces traces_service_graph_request_total here?
+ Tempo's metrics-generator
- The Loki ruler
- Grafana's query engine
- The application's OpenTelemetry SDK
= The generator derives these series from the spans it receives.
? A derived field link is empty after provisioning. What should you check?
+ Whether the dollar sign was doubled in the file
- Whether Tempo has a metrics-generator
- Whether the Prometheus receiver is enabled
- Whether the service name is unique
= A single dollar is expanded as an environment variable at load time.

@@ tempo-tracing-zero-hero-m07-sampling-strategies
summary: Keep the traces worth having by combining head sampling with tail sampling in a two-tier collector.
minutes: 40
== overview
Sampling decides which traces are kept. At high request rates, storing everything costs more than the questions it answers, and most of what is stored is fast successful requests that look alike.

**Head sampling** decides when the trace starts, usually from the trace ID, and every service follows that decision through the sampled flag. It is cheap and drops data before it is ever exported, but it cannot know whether the request will fail. **Tail sampling** waits until the spans have arrived and then decides using the whole trace, so it can keep all errors and slow requests. It needs the spans to be generated, shipped and held in memory first.

Do not sample at all if your volume is small: a missing trace during an incident is worse than a slightly larger bucket. And never sample away data that someone treats as a complete record.
== how
With `parentbased_traceidratio`, a root service applies the ratio and downstream services obey the parent's sampled flag, so traces stay whole. If each service rolled its own dice without honouring the parent, traces would have holes.

The collector's `tail_sampling` processor groups spans by trace ID, waits `decision_wait` (default 30 s) and evaluates its policies. A trace is kept if any sampling policy says so. It holds up to `num_traces` traces (default 50000); beyond that the oldest are evicted before their decision. Spans arriving after the decision are late, and a decision cache can preserve the outcome for them.

All spans of a trace must reach the same tail-sampling instance. With more than one replica you need a first tier using the load balancing exporter with `routing_key: traceID` in front of the sampling tier.

| Approach | Decided | Keeps errors reliably | Cost carried |
|---|---|---|---|
| head | at root | no | only kept spans |
| tail | after wait | yes | all spans until decision |
| both | root, then collector | only within the head share | middle |

> [!GOTCHA] Metrics generated from traces after sampling describe the sample, not the traffic. Generate request metrics before the tail sampler, or take them from the application.
== diagram flow | Two-tier tail sampling
SDKs :: export every span
Routing collectors :: hash the trace ID
Sampling collectors :: hold spans, apply policies
Tempo :: receives only kept traces
== walkthrough
The first block shows head sampling by environment variable. The second is the routing tier and the third the sampling tier.
== example Head sampling at ten percent
```bash
$ export OTEL_TRACES_SAMPLER=parentbased_traceidratio OTEL_TRACES_SAMPLER_ARG=0.1
$ env | grep OTEL_TRACES_SAMPLER
OTEL_TRACES_SAMPLER=parentbased_traceidratio
OTEL_TRACES_SAMPLER_ARG=0.1
```
== example Routing tier
The exporter is named `load_balancing` in current releases; older ones call it `loadbalancing`.
```yaml
exporters:
  load_balancing:
    routing_key: traceID
    protocol:
      otlp:
        tls:
          insecure: true
    resolver:
      dns:
        hostname: otel-sampler-headless.observability.svc.cluster.local
        port: 4317
```
== example Sampling tier policies
```yaml
processors:
  tail_sampling:
    decision_wait: 20s
    num_traces: 100000
    policies:
      - name: keep-errors
        type: status_code
        status_code:
          status_codes: [ERROR]
      - name: keep-slow
        type: latency
        latency:
          threshold_ms: 2000
      - name: baseline
        type: probabilistic
        probabilistic:
          sampling_percentage: 5
```
== fail Stored traces are missing spans from some services
cause: Spans of one trace were sent to different sampling replicas, typically because a Kubernetes Service round-robins them, and each replica decided alone.
fix: Add the routing tier with the load balancing exporter and a headless service for the sampling tier.
check: kubectl get svc otel-sampler-headless -n observability -o jsonpath='{.spec.clusterIP}'
```output
None
```
== fail Errors are still missing although a keep-errors policy exists
cause: An SDK-side ratio sampler discarded those traces before they reached the collector. Tail sampling can only choose from what it receives.
fix: Export everything to the collector (`parentbased_always_on`) for services covered by tail sampling.
check: kubectl get deploy orders -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="OTEL_TRACES_SAMPLER_ARG")].value}'
```output
0.01
```
== fail Traces are dropped before a decision under load
cause: New traces arrive faster than `num_traces` can hold for `decision_wait` seconds, so the oldest are evicted.
fix: Raise `num_traces` with memory to match, shorten the wait, or add replicas.
check: curl -s http://localhost:8888/metrics | grep sampling_trace_dropped_too_early
```output
otelcol_processor_tail_sampling_sampling_trace_dropped_too_early_total{...} 18342
```
== practice
Run one sampling collector with the three policies above. Send 1000 normal traces and 20 error traces. Count what Tempo returns for `{ status = error }` and for all traces: all errors should be present and roughly five percent of the rest. Then set a 0.1 head ratio in the sender and show how the error count changes.
== real
A common arrangement keeps errors, slow requests and a small baseline, with a higher rate for a newly released service. Memory sizing follows from spans per second times wait time, plus headroom for restarts, because a restarting sampler loses its undecided traces. Policies drift as traffic changes, so teams review the kept fraction and the eviction counters rather than setting them once.
== takeaways
- Head sampling is cheap and blind to outcomes.
- Tail sampling sees outcomes but must receive every span of a trace in one place.
- A head ratio upstream limits what tail policies can keep.
- Capacity is roughly arrival rate times decision wait.

> [!TIP] Keep a probabilistic baseline policy even when you keep all errors. Without normal traces you have nothing to compare a slow one against.
== quiz
? Why can head sampling not guarantee that failed requests are kept?
+ It decides before the outcome is known
- It only samples spans of kind client
- It runs in the storage backend
- It ignores the trace ID
= The decision is made when the trace starts.
? Tail sampling is scaled to three replicas behind a round-robin service. What goes wrong?
+ Each replica sees only part of a trace
- Replicas store every trace three times
- Policies are applied in alphabetical order
- The decision wait triples
= All spans of a trace must reach the same instance.
? What does parent-based sampling protect against?
+ Holes caused by services deciding independently
- Clock skew between hosts
- Exporter queue overflow
- Attribute values that are too long
= Children follow the parent's decision, so a trace is kept or dropped whole.
? Span-derived request rates dropped to a twentieth after enabling tail sampling. Why?
+ They are computed from the sampled spans
- The generator stopped supporting counters
- Tempo lowered its ingestion limit
- The histogram buckets changed
= Generate request metrics before sampling.
? Which change directly reduces evictions before decision, without new hardware?
+ Shortening the decision wait
- Adding more sampling policies
- Lowering num_traces
- Raising the baseline percentage
= Fewer traces are held at once when each waits less, at the cost of missing late spans.

@@ tempo-tracing-zero-hero-m08-performance-at-scale
summary: Size a distributed Tempo, find the slow stage on each path, and tune queries and blocks from evidence.
minutes: 40
== overview
At scale, two different loads compete for attention. The write path must absorb a steady and sometimes spiky stream of bytes. The read path is bursty: one broad query can touch thousands of blocks. Tuning the wrong one wastes money.

The levers are the number of Kafka partitions and consumers, live-store and block-builder memory, the size and number of blocks, querier parallelism, caching, and dedicated columns for attributes that are queried constantly. Each has a cost, and each is only worth pulling after a metric shows that stage is the limit.

Much of the work is on the producer side. Large attributes such as full SQL text or payloads inflate every block and every scan. Cutting them is often cheaper than adding queriers. Do not move to a distributed deployment to fix a slow query caused by an unfiltered search over a month.
== how
The distributor spreads traces over Kafka partitions by trace ID. Each partition has a consumer in the live-store and block-builder roles, so the partition count bounds how far the write path can scale out. Consumer lag is the health signal: if it grows, the consumers cannot keep up, and recent data becomes stale.

On reads, the query frontend cuts a search into jobs of about a target byte size and queues them; queriers pull jobs. More queriers shorten a query only while jobs are waiting. Caches (memcached or Redis) avoid re-reading bloom filters and Parquet footers from object storage.

| Symptom | Stage | Lever |
|---|---|---|
| consumer lag grows | block-builder or live-store | more partitions and instances |
| job queue stays long | queriers | more queriers or concurrency |
| many tiny blocks | compaction | more backend workers |
| high object store latency | storage reads | caching |
| one attribute always filtered | block layout | dedicated column |

> [!GOTCHA] Dedicated columns apply to blocks written after the change. Old blocks keep the previous layout, so a query over last week does not speed up.
== diagram map | Where time goes in a large query | Query frontend
Job splitting :: range divided by target bytes
Queue :: jobs wait for a free querier
Queriers :: execute jobs in parallel
Live-stores :: answer the recent window
Object storage :: serves older blocks
Cache :: saves repeated footer and bloom reads
== walkthrough
Look before tuning. The first block reads block count and discards, the second shows a configuration for dedicated columns and attribute size, and the third measures a query.
== example Read the blocklist length
```bash
$ curl -s http://querier:3200/metrics | grep -E '^tempodb_blocklist_length'
tempodb_blocklist_length{tenant="shop"} 412
```
== example Promote a hot attribute and bound attribute size
```yaml
distributor:
  max_attribute_bytes: 2048
overrides:
  defaults:
    storage:
      parquet_dedicated_columns:
        - scope: resource
          name: k8s.namespace.name
          type: string
        - scope: span
          name: db.query.text
          type: string
```
== example Time a representative query
Run the same query before and after a change, over the same range.
```bash
$ time curl -sG http://query-frontend:3200/api/search --data-urlencode 'q={ resource.service.name = "checkout" && duration > 2s }' --data-urlencode "start=$(($(date +%s)-21600))" --data-urlencode "end=$(date +%s)" -o /dev/null
curl -sG ...  0.01s user 0.01s system 0% cpu 3.412 total
```
== fail Queries fail with "too many outstanding requests"
cause: The frontend's per-tenant job queue is full: queries produce more jobs than queriers drain, often from a dashboard that refreshes several wide searches.
fix: Narrow the dashboard ranges, add queriers, and only then consider raising `query_frontend.max_outstanding_per_tenant`.
check: curl -s http://query-frontend:3200/metrics | grep query_frontend_queue_length
```output
tempo_query_frontend_queue_length{user="shop"} 2000
```
== fail Queries slow down week after week with flat traffic
cause: Compaction is not keeping up, so the number of blocks per query rises.
fix: Add backend workers and check their logs for object storage permission errors on delete or write.
check: curl -s http://querier:3200/metrics | grep '^tempodb_blocklist_length'
```output
tempodb_blocklist_length{tenant="shop"} 9731
```
== fail Live-store pods are killed for memory
cause: Too many live traces or very large ones per instance, commonly from high `max_traces_per_user` combined with few partitions.
fix: Add partitions and live-store instances, set memory requests from observed usage, and keep the live-trace limit honest.
check: kubectl get pod -l app=live-store -o jsonpath='{.items[0].status.containerStatuses[0].lastState.terminated.reason}'
```output
OOMKilled
```
== practice
Load a test deployment with `telemetrygen traces --rate 2000 --duration 20m` with several workers. Record blocklist length, discard counters and the time of one fixed query. Stop the backend worker, keep loading, and record them again. Restart it and confirm that the block count falls and the query time recovers.
== real
Operators at volume watch a small set of signals: bytes received per tenant, discards by reason, consumer lag, blocklist length and query latency. Capacity is planned from bytes per second, not span count, because attribute size varies enormously between services. The usual failure at scale is one team's new high-volume instrumentation raising everyone's cost, which is why per-tenant limits and attribute caps exist.
== takeaways
- Diagnose the write path and read path separately.
- Kafka partitions bound write-side scale-out.
- A rising blocklist points to compaction, not queriers.
- Smaller attributes reduce cost on both paths.

> [!TIP] Keep one benchmark query with a fixed service, filter and range length. A number you can compare across changes is worth more than an impression that things feel faster.
== quiz
? Query latency creeps up while ingest volume is unchanged. Which metric is most telling?
+ Blocklist length
- Distributor received spans
- Number of tenants
- Collector batch size
= More blocks per query usually means compaction is behind.
? Adding queriers has no effect on a slow query. Why might that be?
+ The job queue was never backed up
- Queriers cannot run in parallel
- Object storage rejects more than one reader
- The distributor is the query bottleneck
= Extra workers help only when jobs are waiting.
? A dedicated column was added but last week's queries are no faster. Why?
+ Existing blocks keep their old layout
- Dedicated columns apply only to metrics
- The column must be set on the SDK
- The setting needs a week to activate
= Layout is fixed when a block is written.
? What bounds how many block-builders can usefully consume?
+ The Kafka partition count
- The number of query frontends
- The retention period
- The number of dedicated columns
= Partitions are the unit of parallel consumption.
? Which change helps both ingestion and query cost?
+ Trimming oversized attribute values
- Increasing query result limits
- Lengthening retention
- Refreshing dashboards more often
= Fewer bytes are written, compacted and scanned.

@@ tempo-tracing-zero-hero-m09-security-and-pii
summary: Keep personal data out of spans, encrypt the pipeline and separate tenants so one team cannot read another's traces.
minutes: 40
== overview
Traces quietly collect sensitive data. HTTP instrumentation records full URLs with query strings, database instrumentation records statements, exception events carry messages that quote user input, and a developer adds an email address "for debugging". Once written to an immutable block, removing one value is impractical: you wait for retention or delete data wholesale.

So the control belongs before storage: do not record it in the SDK, and redact in the collector as a safety net. Alongside that, encrypt data in transit and at rest, authenticate senders and readers, and separate tenants.

Tempo does not authenticate users by itself. Multi-tenancy is a header that Tempo trusts, so an authenticating proxy or gateway must set it. Redaction rules are not a substitute for a data classification decision, because a pattern only catches what someone thought of.
== how
The collector offers the `attributes` processor (delete or hash named keys), the `transform` processor (rewrite values with OTTL), and the `redaction` processor (allow-list keys and mask values matching patterns). Run them before batching and export, in the same pipeline every signal passes through.

With `multitenancy_enabled: true`, Tempo requires an `X-Scope-OrgID` header on writes and reads and keeps each tenant's blocks separately. The header is an identifier, not a credential: whoever can reach Tempo can claim any tenant. A gateway must authenticate the caller, set the header itself and overwrite any value the client sent.

| Layer | Control |
|---|---|
| application | do not attach the value |
| collector | delete, hash or mask |
| transport | TLS, mutual TLS between tiers |
| gateway | authentication, sets tenant header |
| storage | bucket policy, encryption, retention |

Hashing keeps equality searches possible but is not anonymity: low-entropy values such as phone numbers can be recovered by hashing every candidate.

> [!GOTCHA] Redacting span attributes does not touch span events. Exception messages and stack traces live in events and need their own rule.
== diagram layers | Controls from process to bucket
Application :: capture less
Collector :: redact before export
Gateway :: authenticate and set tenant
Tempo :: per-tenant blocks and limits
Object storage :: encrypted, restricted, expiring
== walkthrough
The first file strips and rewrites sensitive values. The others enable tenancy and show that reads without a tenant are refused.
== example Redact in the collector
```yaml
processors:
  attributes/drop:
    actions:
      - key: http.request.header.authorization
        action: delete
      - key: enduser.id
        action: hash
  transform/scrub:
    trace_statements:
      - replace_pattern(span.attributes["url.full"], "token=[^&]+", "token=REDACTED")
      - replace_pattern(spanevent.attributes["exception.message"], "[\\w.+-]+@[\\w-]+\\.[\\w.]+", "REDACTED")
```
== example Require a tenant
```yaml
multitenancy_enabled: true
```
== example Reads need the tenant header
```bash
$ curl -s http://tempo:3200/api/search
no org id
$ curl -s -H 'X-Scope-OrgID: shop' 'http://tempo:3200/api/search?limit=1'
{"traces":[...],"metrics":{...}}
```
== fail Every exporter fails after enabling multi-tenancy
cause: The collector sends no tenant header, so Tempo rejects each batch.
fix: Set the header on the exporter (`headers: {X-Scope-OrgID: shop}`), or have the gateway add it from the caller's identity.
check: docker logs otelcol 2>&1 | grep -m1 'no org id'
```output
... "error": "rpc error: code = Unauthenticated desc = no org id" ...
```
== fail A token still appears in traces after adding the redaction rule
cause: The processor was defined but not listed in the traces pipeline, or the value sits under a different key such as `http.url`.
fix: Add it to `service.pipelines.traces.processors` before the exporter and cover the key the instrumentation really uses.
check: curl -sG -H 'X-Scope-OrgID: shop' http://tempo:3200/api/search --data-urlencode 'q={ span.http.url =~ ".*token=[0-9a-f]+.*" }'
```output
{"traces":[{"traceID":"c41d...","rootServiceName":"auth",...
```
== fail One team can read another team's traces in Grafana
cause: Both data sources reach Tempo directly and anyone who can edit a data source can type another tenant ID.
fix: Put an authenticating proxy in front, have it overwrite the header, and block direct network access to Tempo.
check: curl -s -o /dev/null -w '%{http_code}\n' -H 'X-Scope-OrgID: finance' http://tempo:3200/api/search
```output
200
```
== practice
Instrument a route that receives `?token=abc123` and raises an exception containing an email address. Confirm both values are visible in Tempo. Add the processors, send again, and confirm that neither value can be found by search or in the event detail. Then enable multi-tenancy and prove that a request without the header fails.
== real
Mature teams treat instrumentation changes like code that handles personal data: reviewed, with an allow-list of attributes for the riskiest services. They scan recent traces for email and card-number patterns on a schedule, because new libraries add fields without announcement. When something leaks, the response is to fix the pipeline, then expire the affected tenant's data, which is why short retention is itself a control.
== takeaways
- Stored blocks are hard to edit, so remove data before export.
- The tenant header separates data but does not authenticate anyone.
- Events and URLs leak as often as obvious attributes.
- Short retention limits the damage of a mistake.

> [!TIP] Test redaction with a canary string that can only come from your test request. Searching for it afterwards gives a plain pass or fail.
== quiz
? What does the X-Scope-OrgID header provide on its own?
+ Data separation by tenant name, without authentication
- Encryption of spans in transit
- Proof of the caller's identity
- Automatic removal of personal data
= Tempo trusts the header, so a gateway must control it.
? Why redact before storage rather than at query time?
+ Stored blocks cannot practically be edited
- Queries cannot filter attributes
- Object storage rejects personal data
- Grafana caches traces forever
= Once written, a value stays until the block expires or is deleted.
? An email address appears in an exception message despite attribute rules. Where is it?
+ In a span event
- In the trace ID
- In the tenant header
- In the Parquet footer
= Exceptions are recorded as events, which need separate statements.
? What is the weakness of hashing a phone number?
+ Candidates can be hashed and compared
- The hash cannot be searched
- Hashes make blocks unreadable
- The collector stores the original as well
= Low-entropy inputs can be enumerated.
? A redaction processor is configured but has no effect. What do you verify first?
+ That the pipeline lists it
- That Tempo has a metrics-generator
- That sampling is at one hundred percent
- That the bucket is encrypted
= Defining a processor does nothing until a pipeline uses it.

@@ tempo-tracing-zero-hero-m10-enterprise-apm-design
summary: Design a multi-team tracing platform with tenancy, budgets, standards and a plan for when the platform itself fails.
minutes: 45
== overview
An enterprise tracing platform is a shared service: many teams send data, one team runs it, and everyone expects it during incidents. The technical parts are those of earlier modules. The design work is deciding who is a tenant, what each may send, which attributes are mandatory, how much is kept and for how long, and how you notice that the platform is losing data.

Tempo provides traces and derived metrics. A full application performance view also needs logs, metrics, alerting on service level objectives and ownership information, so the design is about how these fit, not only about Tempo.

Do not build a large platform before there are users. Central teams that design for a hundred services while three are instrumented tend to set standards nobody follows.
== how
A typical layout has collector agents beside workloads, a gateway tier that authenticates, redacts, samples and attaches the tenant, and Tempo behind it. The gateway is the policy point: rules applied there do not depend on each team's code.

Tenancy should follow who needs isolation and separate budgets, often a business unit or environment. Too many tenants make cross-team traces hard to see, because a request that crosses tenants is split. Cross-tenant queries (`X-Scope-OrgID: a|b`) help readers who are allowed both.

The platform needs its own objectives, measured from outside the path it measures.

| Objective | Indicator |
|---|---|
| accept data | refused and discarded spans as a share of received |
| freshness | time from span end to searchable |
| query | latency of a fixed set of searches |
| durability | object storage errors, consumer lag |

Cost follows bytes stored times retention, plus compute for queries. Budget per tenant in bytes per second and enforce it with overrides, so an overrun affects its owner.

> [!GOTCHA] Monitoring Tempo only with traces and dashboards hosted on the same cluster means an outage removes the evidence too. Send the platform's metrics somewhere that survives it.
== diagram layers | Shared tracing platform
Workloads and SDKs :: standard resource attributes
Agent collectors :: local batching and enrichment
Gateway collectors :: auth, redaction, sampling, tenant
Tempo cluster :: per-tenant limits and retention
Grafana and alerting :: queries, links, SLOs
== walkthrough
The files show per-tenant budgets, an alert on lost data and a synthetic freshness probe.
== example Per-tenant budgets
Each tenant block is complete, since blocks do not inherit from the defaults.
```yaml
overrides:
  "payments":
    ingestion:
      rate_limit_bytes: 30000000
      burst_size_bytes: 40000000
      max_traces_per_user: 20000
    global:
      max_bytes_per_trace: 5000000
    compaction:
      block_retention: 720h
  "internal-tools":
    ingestion:
      rate_limit_bytes: 5000000
      burst_size_bytes: 8000000
      max_traces_per_user: 3000
    global:
      max_bytes_per_trace: 2000000
    compaction:
      block_retention: 168h
```
== example Alert when data is being lost
```yaml
groups:
  - name: tracing-platform
    rules:
      - alert: TempoDiscardingSpans
        expr: sum by (tenant, reason) (rate(tempo_discarded_spans_total[5m])) > 0
        for: 10m
        labels:
          severity: warning
        annotations:
          summary: "Tempo discards spans for {{ $labels.tenant }} ({{ $labels.reason }})"
```
== example Probe end to end
Send a marked trace, then look it up; run this on a schedule.
```bash
$ telemetrygen traces --otlp-endpoint gateway:4317 --otlp-insecure --traces 1 --service synthetic-probe
... traces generated {"worker": 0, "traces": 1}
$ sleep 30; curl -sG -H 'X-Scope-OrgID: platform' http://tempo:3200/api/search --data-urlencode 'q={ resource.service.name = "synthetic-probe" }'
{"traces":[{"traceID":"b7c2...","rootServiceName":"synthetic-probe",...
```
== fail A team's traces vanish during another team's load test
cause: Both share one tenant, so they share one rate limit and the noisy sender consumes it.
fix: Give them separate tenants with their own limits, and require load tests to use a test tenant.
check: curl -s http://tempo:3200/metrics | grep 'reason="rate_limited"'
```output
tempo_discarded_spans_total{reason="rate_limited",tenant="shared"} 88120
```
== fail A request across two business units shows only half the trace
cause: The two halves were written to different tenants and the data source queries only one.
fix: For readers entitled to both, configure the query with both tenant IDs separated by `|`; otherwise accept the boundary and document it.
check: curl -s -H 'X-Scope-OrgID: retail|payments' 'http://tempo:3200/api/search?limit=1'
```output
{"traces":[...],"metrics":{...}}
```
== fail Gateway collectors lose data during a Tempo upgrade
cause: The exporter queue is in memory and too small for the length of the interruption, or the collector was restarted at the same time.
fix: Size the sending queue and retry window for the longest expected outage, use a persistent queue through the file storage extension, and upgrade tiers separately.
check: curl -s http://gateway:8888/metrics | grep exporter_send_failed_spans
```output
otelcol_exporter_send_failed_spans_total{exporter="otlp"} 52311
```
== practice
Write a two-page design for three teams: tenant boundaries, the mandatory resource attributes, per-tenant byte budgets derived from a stated request rate and span size, retention, sampling policy, and two platform objectives with their alert expressions. Then test one claim: run a load generator for one tenant above its budget and show the other tenant is unaffected.
== real
Platform teams succeed when joining is cheap: a base collector configuration, an SDK default and a self-service dashboard showing each team its own volume and discards. They fail when the platform is a gatekeeper that reviews every attribute by hand. Showback of bytes per tenant changes behaviour more than policy documents. Plan version upgrades as projects, since major Tempo releases have changed architecture and configuration.
== takeaways
- Choose tenants by isolation and budget needs, knowing traces do not merge automatically.
- Enforce policy in a gateway tier rather than in every application.
- Alert on discards and export failures, and probe freshness end to end.
- Complete per-tenant override blocks make budgets predictable.

> [!TIP] Publish each team's discard count next to its volume. Teams fix noisy instrumentation faster when they can see it costing them their own data.
== quiz
? Why give separate teams separate tenants?
+ So limits and data access are isolated
- So trace IDs cannot collide
- So queries run without a time range
- So sampling is no longer needed
= Each tenant has its own budget and data.
? What is a cost of very fine-grained tenancy?
+ Cross-service requests are split across tenants
- Object storage cannot hold many prefixes
- Spans lose their parent IDs
- TraceQL stops working
= A reader must query several tenants to see the whole request.
? Which indicator tells you data is being lost inside Tempo?
+ Rate of discarded spans by reason
- Number of Grafana users
- Count of saved queries
- CPU of the application pods
= The discard counter records drops and why they happened.
? What does a synthetic probe catch that component health checks may miss?
+ A broken path between sending and searching
- A developer using an unapproved attribute
- A dashboard with a poor layout
- A tenant exceeding its contract
= Every component can be up while data still does not arrive.
? Where is a redaction rule most dependably enforced across many teams?
+ In the gateway collector tier
- In each developer's local settings
- In the Grafana panel
- In the query frontend
= All data passes the gateway before storage.

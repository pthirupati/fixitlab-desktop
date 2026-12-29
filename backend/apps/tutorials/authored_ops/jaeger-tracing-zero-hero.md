@@ jaeger-tracing-zero-hero-m01-distributed-tracing-concepts
summary: Learn Jaeger's view of traces, spans, references and tags by sending real spans to a local all-in-one.
minutes: 30
== overview
Jaeger is an open source distributed tracing system, a CNCF graduated project that began at Uber. It receives spans from your services, stores them and shows each request as a timeline and as a map of which service called which.

The problem it solves is that a request in a service-based system leaves evidence in many places. Each service's logs show its own slice, and matching them by time is guesswork. A shared trace ID carried with the request joins the slices, and parent links give their order and nesting.

Jaeger v2 is built on the OpenTelemetry Collector. Version 1 has reached end of life, so its separate agent, collector and query binaries and its environment-variable configuration should not be used for new work. Instrumentation today means OpenTelemetry SDKs.

Jaeger is a tracing backend only. It does not collect logs, and it is not a general metrics or alerting system.
== how
A **span** is one timed operation with a name, start, duration, tags and timestamped logs (OpenTelemetry calls these attributes and events). A **trace** is the set of spans with one trace ID. Each span points to its parent, so the spans form a tree. Spans may also carry **links** to spans elsewhere, used when one consumer processes a batch of messages from many requests.

Every span belongs to a **process**, identified by its service name. The Jaeger UI organises everything around service and operation: you pick a service, then an operation, then a time range.

| OpenTelemetry term | Jaeger UI term | Example |
|---|---|---|
| resource `service.name` | Service | `checkout` |
| span name | Operation | `POST /orders` |
| attribute | Tag | `http.response.status_code=500` |
| event | Log | exception recorded |
| status error | error tag | red marker |

The trace's duration runs from the earliest span start to the latest span end. The **critical path** is the chain of spans that actually determines that duration; speeding up anything outside it does not make the request faster.

> [!GOTCHA] Jaeger draws what it receives. If the root span is never exported, for instance because the process crashed before flushing, its children appear with a warning about an invalid parent and the trace looks as if it starts halfway.
== diagram flow | Life of a span
Start :: operation begins, IDs assigned
Finish :: duration fixed
Export :: batched and sent over OTLP
Store :: Jaeger writes it to the backend
Assemble :: UI joins spans by trace ID
== walkthrough
Start Jaeger v2 with its built-in in-memory storage, send synthetic spans, and ask the query API which services exist.
== example Run Jaeger and send test traces
```bash
$ docker run -d --name jaeger -p 16686:16686 -p 4317:4317 -p 4318:4318 cr.jaegertracing.io/jaegertracing/jaeger:2.23.0
...
$ telemetrygen traces --otlp-insecure --traces 3 --child-spans 2 --service checkout
... traces generated {"worker": 0, "traces": 3}
```
== example Ask which services Jaeger has seen
```bash
$ curl -s http://localhost:16686/api/services
{"data":["checkout"],"total":1,"limit":0,"offset":0,"errors":null}
```
== fail The service dropdown does not list your service
cause: No span has reached storage yet. The usual reasons are an SDK pointed at the wrong host or port, or a short-lived script that exits before the batch is flushed.
fix: Verify the endpoint, and call the tracer provider's `shutdown()` before a script exits.
check: curl -s http://localhost:16686/api/services
```output
{"data":[],"total":0,"limit":0,"offset":0,"errors":null}
```
== fail All traces vanish after restarting the container
cause: The default configuration stores traces in memory, which is lost with the process and also capped in size.
fix: Use memory only for experiments; configure a persistent backend for anything you need to keep.
check: docker inspect -f '{{.State.StartedAt}}' jaeger
```output
2026-12-29T09:14:03.112Z
```
== fail The UI does not open on port 16686
cause: The port was not published, or another process already holds it on the host.
fix: Publish `-p 16686:16686`, or map a free host port to 16686.
check: docker port jaeger 16686
```output
0.0.0.0:16686
```
== practice
Run the container, generate traces with four child spans each, open one trace in the UI and write down its duration, depth and span count. Then stop the generator, restart the container and confirm the service list is empty, which proves where the data lived.
== real
Teams bring Jaeger in when questions such as "which service made this slow" take meetings to answer. The early wins are finding sequential calls that could run in parallel and unexpected dependencies that nobody documented. The hard part is coverage: a trace is only as complete as the least instrumented service on the path, and gaps make people distrust the tool.
== takeaways
- A trace is a tree of spans joined by one trace ID and parent links.
- Jaeger indexes the world by service and operation.
- Jaeger v2 is the current line; v1 is end of life.
- In-memory storage is for learning only.

> [!TIP] In a long trace, look at the critical path before anything else. A 300 ms span that runs beside a 900 ms one is not what made the request slow.
== quiz
? Which value does the Jaeger UI call the Service?
+ The service.name resource attribute
- The span name
- The trace ID
- The host name of the collector
= The process's service name is how spans are grouped.
? A trace shows children but no root span. What is a likely cause?
+ The root process died before exporting its span
- Jaeger hides roots by default
- The children were sampled twice
- The service name was too long
= Spans are exported on completion, so a crashed process can lose its own.
? Why does the service list empty after a restart of the all-in-one?
+ Traces were held only in memory
- The UI caches services for one day
- The SDKs unregister on restart
- OTLP does not persist service names
= The default storage backend is in-memory.
? Which change will not reduce end-to-end latency?
+ Speeding up a span off the critical path
- Removing a sequential call on the critical path
- Running two serial calls in parallel
- Shortening the slowest leaf on the path
= Only work that determines the finish time matters.
? What is a span link for?
+ Relating spans that are not parent and child
- Connecting Jaeger to a log system
- Joining two Jaeger clusters
- Recording an exception message
= Batch consumers link to the many producing spans.

@@ jaeger-tracing-zero-hero-m02-jaeger-components
summary: Read a Jaeger v2 configuration as receivers, processors, exporters and extensions, and split it into roles.
minutes: 35
== overview
Jaeger v2 is one binary, `jaeger`, assembled from OpenTelemetry Collector components plus Jaeger's own. What it does is decided by the YAML you give it, not by which executable you start. One file can make it an all-in-one; others make it a collector that only writes or a query service that only reads.

This matters for operations because every question ("why are spans not stored", "why is the UI empty") maps to a section of that file. It also means collector knowledge transfers directly.

Splitting into roles is worth it when ingestion and querying need to scale or fail independently, or when a queue must absorb bursts. For a development environment, one all-in-one process is enough; splitting it early only adds ports to debug.
== how
Data flows through a **pipeline**: receivers accept spans (OTLP, legacy Jaeger, Zipkin), processors act on them, exporters send them on. **Extensions** provide services beside the pipeline: `jaeger_storage` declares named storage backends, `jaeger_query` serves the UI and API, and `remote_sampling` serves sampling strategies to SDKs. The `jaeger_storage_exporter` writes pipeline data into one of the named backends.

The collector and query roles therefore meet only at storage. That is why memory and Badger, which live inside one process, cannot be shared between separate collector and query deployments. For buffering, a collector can export to Kafka, and an ingester (the same binary with a `kafka` receiver) writes to storage.

| Role | Pipeline | Extensions |
|---|---|---|
| all-in-one | receivers to storage | storage, query, sampling |
| collector | receivers to storage or Kafka | storage, sampling |
| ingester | Kafka to storage | storage |
| query | none for traces | storage, query |

Default ports: 4317 and 4318 (OTLP), 16686 (UI and HTTP API), 16685 (gRPC query), 5778 (sampling), 9411 (Zipkin).

> [!GOTCHA] A component defined in the file but absent from `service.extensions` or a pipeline is never started. Jaeger does not warn that your new block is unused in the way you might expect.
== diagram map | Inside the jaeger binary | jaeger
Receivers :: OTLP, Jaeger and Zipkin input
Processors :: change or observe spans
Storage exporter :: writes to a named backend
jaeger_storage :: declares the backends
jaeger_query :: UI and query API
remote_sampling :: strategies for SDKs
== walkthrough
The first file is a small all-in-one with every part visible. The second example starts it and checks the health endpoint.
== example Minimal all-in-one configuration
```yaml
service:
  extensions: [healthcheckv2, jaeger_storage, jaeger_query]
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [jaeger_storage_exporter]
extensions:
  healthcheckv2:
    use_v2: true
    http:
      endpoint: 0.0.0.0:13133
  jaeger_storage:
    backends:
      main_store:
        memory:
          max_traces: 100000
  jaeger_query:
    storage:
      traces: main_store
receivers:
  otlp:
    protocols:
      grpc:
        endpoint: 0.0.0.0:4317
      http:
        endpoint: 0.0.0.0:4318
exporters:
  jaeger_storage_exporter:
    trace_storage: main_store
```
== example Start it and check health
```bash
$ docker run -d --name jaeger -p 16686:16686 -p 13133:13133 -p 4317:4317 -v $PWD/jaeger.yaml:/etc/jaeger/config.yaml cr.jaegertracing.io/jaegertracing/jaeger:2.23.0 --config /etc/jaeger/config.yaml
...
$ curl -s http://localhost:13133/status
{"start_time":"...","healthy":true,"status":"StatusOK","status_time":"..."}
```
== fail Jaeger exits saying a pipeline references an unconfigured component
cause: The name under `service.pipelines` has no matching top-level definition, usually a typo or a missing block.
fix: Define the component, or correct the name so both places match.
check: docker logs jaeger 2>&1 | grep -m1 'which is not configured'
```output
Error: invalid configuration: service::pipelines::traces: references exporter "jaeger_storage_exporters" which is not configured
```
== fail Spans are accepted but the UI stays empty
cause: The exporter writes to one backend name and `jaeger_query.storage.traces` reads another.
fix: Point both at the same backend.
check: grep -nE 'trace_storage|traces:' jaeger.yaml
```output
6:    traces:
18:      traces: archive_store
29:    trace_storage: main_store
```
== fail Clients on other hosts get connection refused on the OTLP ports
cause: Recent collector versions bind receivers to localhost unless an endpoint is set.
fix: Set `endpoint: 0.0.0.0:4317` (and 4318) on the receiver, and restrict access with network policy.
check: kubectl run t --rm -i --restart=Never --image=curlimages/curl -- -sS -X POST http://jaeger:4318/v1/traces
```output
curl: (7) Failed to connect to jaeger port 4318 after 3 ms: Couldn't connect to server
```
== practice
Run the configuration above. Then make two copies: a collector without `jaeger_query`, and a query process without receivers. Try them with memory storage and observe that the query process shows nothing. Explain why in two sentences, then note which backend would fix it.
== real
Production setups usually run several stateless collectors behind a load balancer, one or two query instances and a shared database. Kafka is added when storage slowness during peaks would otherwise cause drops. Because the configuration is a collector configuration, teams keep it in version control and validate changes in a staging instance before rollout.
== takeaways
- One binary; the YAML decides its role.
- Extensions host storage, query and sampling; pipelines move spans.
- Separate roles can only meet in a shared storage backend.
- Listen addresses must be set for remote clients.

> [!TIP] Read an unfamiliar Jaeger file from `service:` outward. It lists what actually runs, and everything else is only a definition.
== quiz
? What makes a Jaeger v2 process act as a query service only?
+ Its configuration enables jaeger_query without ingest pipelines
- Starting the jaeger-query binary
- Setting SPAN_STORAGE_TYPE to query
- Publishing only port 16686
= Roles come from configuration in the single binary.
? Why can a separate collector and query not share memory storage?
+ Memory belongs to one process
- Memory storage is write-only
- The UI requires Kafka
- OTLP cannot reach memory storage
= The two processes meet only in an external backend.
? A new extension block has no effect. What is the usual reason?
+ It is not listed in service.extensions
- Extensions need a restart of the SDKs
- It must be listed under receivers
- Jaeger reads extensions once a day
= Only listed components are started.
? What does the ingester role consume?
+ Spans from a Kafka topic
- Metrics from Prometheus
- Sampling files from disk
- Traces from the query API
= It decouples ingestion bursts from storage writes.
? Which port serves the Jaeger UI by default?
+ 16686
- 4318
- 5778
- 13133
= 4318 is OTLP/HTTP, 5778 sampling and 13133 health.

@@ jaeger-tracing-zero-hero-m03-instrumentation-libraries
summary: Instrument services with OpenTelemetry for Jaeger and migrate away from the retired Jaeger client libraries.
minutes: 35
== overview
The Jaeger client libraries (`jaeger-client-go`, `jaeger-client-java` and others) have been retired. Jaeger now expects services to use OpenTelemetry SDKs and send OTLP. The backend accepts the old Jaeger protocols for migration, but new code should not depend on them.

OpenTelemetry offers two levels. Agents and auto-instrumentation wrap frameworks and clients without code changes. The API lets you add spans for work only you know about. Java has a bytecode agent, Python a launcher, and Node.js a set of packages loaded at startup; Go needs explicit wrapping of handlers and clients in code.

Choose automatic instrumentation for a quick, uniform baseline. Avoid it where startup time or footprint is tightly constrained, or where you need only two or three spans and would rather not pull in dozens of libraries.
== how
An instrumentation library intercepts a known call, such as an incoming servlet request or a JDBC query, starts a span with semantic-convention attributes, and ends it when the call returns or fails. It also handles injecting and extracting context for network calls.

The SDK batches finished spans and exports them. Configuration is by environment variable, which keeps endpoints out of builds.

| Old Jaeger client | OpenTelemetry replacement |
|---|---|
| `JAEGER_SERVICE_NAME` | `OTEL_SERVICE_NAME` |
| `JAEGER_AGENT_HOST` over UDP | `OTEL_EXPORTER_OTLP_ENDPOINT` |
| `JAEGER_SAMPLER_TYPE` | `OTEL_TRACES_SAMPLER` |
| `uber-trace-id` header | `traceparent` header |
| `span.SetTag` | `span.SetAttributes` |

There is no Jaeger agent in v2. Applications send OTLP to a collector, which may be Jaeger itself or an OpenTelemetry Collector running nearby.

> [!GOTCHA] Java agent 2.x exports OTLP over HTTP by default, so its endpoint should be port 4318. Pointing it at 4317 fails even though Jaeger is healthy.
== diagram layers | A Java service with the agent
Application code :: unchanged business logic
Frameworks and drivers :: servlet, HTTP client, JDBC
OpenTelemetry Java agent :: wraps them at load time
OTLP exporter :: sends to Jaeger on 4318
== walkthrough
The first command runs a Java service with the agent. The second file instruments a Go handler by hand. The last asks Jaeger which operations appeared.
== example Java without code changes
```bash
$ OTEL_SERVICE_NAME=inventory OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4318 java -javaagent:opentelemetry-javaagent.jar -jar inventory.jar
[otel.javaagent ...] INFO io.opentelemetry.javaagent.tooling.VersionLogger - opentelemetry-javaagent - version: 2...
```
== example Go handler with explicit instrumentation
```go
exp, err := otlptracegrpc.New(ctx,
    otlptracegrpc.WithEndpoint("jaeger:4317"),
    otlptracegrpc.WithInsecure())
if err != nil {
    log.Fatal(err)
}
tp := sdktrace.NewTracerProvider(sdktrace.WithBatcher(exp))
defer tp.Shutdown(ctx)
otel.SetTracerProvider(tp)
otel.SetTextMapPropagator(propagation.TraceContext{})

mux := http.NewServeMux()
mux.Handle("/stock", otelhttp.NewHandler(http.HandlerFunc(stock), "GET /stock"))
log.Println(http.ListenAndServe(":8080", mux))
```
== example Confirm the operations
```bash
$ curl -s http://localhost:16686/api/services/inventory/operations
{"data":["GET /stock","SELECT inventory.items"],"total":2,"limit":0,"offset":0,"errors":null}
```
== fail The Java agent logs that it failed to export spans
cause: The endpoint port does not match the protocol, for example HTTP export sent to 4317.
fix: Use 4318 for `http/protobuf`, or set `OTEL_EXPORTER_OTLP_PROTOCOL=grpc` with 4317.
check: env | grep OTEL_EXPORTER_OTLP
```output
OTEL_EXPORTER_OTLP_ENDPOINT=http://jaeger:4317
```
== fail A Go service produces no spans and no errors
cause: No global tracer provider was set, so instrumentation used the no-op default.
fix: Call `otel.SetTracerProvider` before building handlers and clients, and shut the provider down on exit.
check: grep -rn 'SetTracerProvider' cmd/ internal/
== fail Metric cardinality and the operation list explode
cause: Span names include raw IDs, for example `GET /stock/88231`, so each request creates a new operation.
fix: Name spans after the route template and record the ID as an attribute.
check: curl -s http://localhost:16686/api/services/inventory/operations | head -c 120
```output
{"data":["GET /stock/88231","GET /stock/88232","GET /stock/88233",...
```
== practice
Take a service that still uses a Jaeger client, or write a small one. Replace it with OpenTelemetry, keeping the service name identical so history remains searchable. Add one attribute to one span. Verify in the UI that both the old and new traces appear under the same service and that the new ones carry the scope name of your instrumentation as a tag.
== real
Migration is usually done service by service, which means old and new clients talk to each other for a while, so propagation format has to be planned (the next module). Platform teams provide the agent through base images or the OpenTelemetry Operator. The recurring problem is version drift: services pinned to old SDKs emit older attribute names, and saved searches silently miss them.
== takeaways
- Jaeger client libraries are retired; use OpenTelemetry SDKs.
- Match exporter protocol to port.
- Go needs explicit wrapping and a registered tracer provider.
- Keep span names templated.

> [!TIP] Migrate a leaf service first. It exercises export, naming and propagation on the inbound side with nothing downstream to break.
== quiz
? A Java agent 2.x service points at jaeger:4317 with no protocol set. What happens?
+ Export fails because it speaks HTTP by default
- Jaeger converts HTTP to gRPC automatically
- Spans are sent over UDP instead
- The agent disables instrumentation
= The port must match the protocol.
? What replaces the Jaeger agent's UDP endpoint in v2?
+ OTLP sent to a collector
- The Zipkin receiver only
- Direct writes to the database
- The remote sampling port
= Applications export OTLP to Jaeger or an OpenTelemetry Collector.
? A Go service wraps its handler but emits nothing. What is missing?
+ Registering a tracer provider with an exporter
- A javaagent argument
- A restart of the query service
- A Jaeger tag on each request
= Without a provider the API is a no-op.
? Why keep the same service name during migration?
+ Searches and history stay under one service
- Jaeger rejects new service names
- Trace IDs are derived from it
- Sampling cannot work otherwise
= The UI groups traces by service name.
? What is wrong with a span named GET /stock/88231?
+ Every ID creates a separate operation
- Jaeger cannot store slashes
- The name is ignored by the UI
- It prevents context propagation
= Operations should be low in cardinality.

@@ jaeger-tracing-zero-hero-m04-context-propagation
summary: Keep traces whole across HTTP, proxies and queues by controlling which headers carry context.
minutes: 35
== overview
Context propagation is how a trace crosses a process boundary. The caller writes the trace ID, its span ID and the sampling decision into the outgoing request; the callee reads them and continues the same trace. Break this once and Jaeger shows two unrelated traces, both of which look healthy.

Several header formats exist. W3C `traceparent` is the OpenTelemetry default. The old Jaeger clients used `uber-trace-id`, and Zipkin-style systems use B3. During a migration, services speaking different formats break the chain.

**Baggage** is a separate mechanism that carries your own key/value pairs downstream. It is convenient for a tenant or test flag, but it travels on every subsequent request and is visible to anyone who receives it, so it must not carry secrets or large values.
== how
A **propagator** has two operations: inject (context to carrier) and extract (carrier to context). The carrier is HTTP headers, gRPC metadata or message headers. A composite propagator tries several formats, which is what makes mixed estates work.

`OTEL_PROPAGATORS` chooses them; the default is `tracecontext,baggage`. Values include `b3`, `b3multi` and `jaeger`, where the SDK has the propagator available.

| Format | Header | Shape |
|---|---|---|
| W3C | `traceparent` | `00-<32 hex>-<16 hex>-01` |
| Jaeger | `uber-trace-id` | `trace:span:parent:flags` |
| B3 single | `b3` | `trace-span-sampled` |
| B3 multi | `X-B3-TraceId` and others | one value per header |
| Baggage | `baggage` | `k=v,k2=v2` |

For messaging, the producer injects into the message headers and the consumer extracts. A consumer that handles a batch should usually link to the producer contexts instead of picking one parent. Baggage is not automatically copied onto spans; code or a processor must do that.

> [!GOTCHA] The last two hex digits of `traceparent` are flags. `00` means the caller did not sample, and a parent-based sampler downstream will not record, so a test request with `00` seems to vanish.
== diagram flow | Context across two hops
Caller :: injects traceparent
Proxy :: must forward the header
API :: extracts and starts a child
Queue message :: context in message headers
Worker :: extracts and continues
== walkthrough
Send a request with a hand-written context and follow it, then enable a second format for an older neighbour.
== example Supply your own trace ID
The request is sampled, so the service continues this trace and you can look it up directly.
```bash
$ curl -s -o /dev/null -w '%{http_code}\n' -H 'traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01' http://localhost:8080/stock
200
$ curl -s http://localhost:16686/api/traces/4bf92f3577b34da6a3ce929d0e0e4736 | head -c 90
{"data":[{"traceID":"4bf92f3577b34da6a3ce929d0e0e4736","spans":[{"traceID":"4bf92f35...
```
== example Accept old and new formats during migration
```bash
$ export OTEL_PROPAGATORS=tracecontext,baggage,jaeger
$ echo $OTEL_PROPAGATORS
tracecontext,baggage,jaeger
```
== example Inject into a message header
```python
from opentelemetry import propagate, trace

tracer = trace.get_tracer("billing")

def publish(producer, payload):
    with tracer.start_as_current_span("publish invoices", kind=trace.SpanKind.PRODUCER):
        carrier = {}
        propagate.inject(carrier)
        producer.send("invoices", payload,
                      headers=[(k, v.encode()) for k, v in carrier.items()])
```
== fail A trace ends at one service and a new one begins at the next
cause: The caller injects a format the callee does not extract, for example an old Jaeger client sending only `uber-trace-id`.
fix: Add the matching propagator to the newer service until the old one is migrated.
check: kubectl exec deploy/api -- printenv OTEL_PROPAGATORS
```output
tracecontext,baggage
```
== fail The break happens only for requests through the gateway
cause: The proxy drops or overwrites trace headers because of a header allow-list, or starts its own context.
fix: Allow `traceparent`, `tracestate` and `baggage`, or configure the proxy's own tracing to continue the context.
check: kubectl logs deploy/api | grep -m1 'headers='
```output
... headers={'host': 'api', 'x-request-id': '6d1c...'}
```
== fail Consumer spans are not connected to the producer
cause: The consumer library did not extract from message headers, or the producer never injected.
fix: Instrument both sides, or extract manually with `propagate.extract` and pass the context when starting the span.
check: kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic invoices --max-messages 1 --from-beginning --property print.headers=true
```output
NO_HEADERS	{"invoice":1042}
```
== practice
Chain three small services. Make the middle one use only the `jaeger` propagator and observe where the trace splits. Fix it by configuration, not code. Then add a baggage entry in the first service, read it in the third, and copy it onto a span attribute there.
== real
Mixed formats are normal for months during a migration, so teams set a composite propagator everywhere first and remove formats afterwards. Public edges need a decision: accepting a client's `traceparent` lets outsiders choose your trace IDs and force sampling, so many gateways start a fresh context there. Baggage gets the same scrutiny, since it can leak internal values to third-party APIs.
== takeaways
- Both sides must agree on a propagation format.
- Proxies and queues are the common places for context to be lost.
- The sampled flag travels with the context.
- Baggage is visible downstream and is not a span attribute.

> [!TIP] A known trace ID in a test request turns "is propagation working" into a single API lookup.
== quiz
? A service sends uber-trace-id and the next one extracts only tracecontext. What appears in Jaeger?
+ Two separate traces
- One trace with a red span
- One trace missing its root tag
- An error in the query service
= The callee starts a new trace because it sees no context it understands.
? A test request with flags 00 is not recorded by a parent-based sampler. Why?
+ The parent is marked as not sampled
- The trace ID is too short
- Zero flags disable propagation
- Jaeger filters IDs that begin with 00
= Parent-based samplers follow the incoming decision.
? Why is baggage unsuitable for an API key?
+ It is forwarded to every downstream service
- It is limited to numeric values
- Jaeger refuses requests that carry it
- It is dropped after one hop
= Anyone receiving the request can read it.
? How should a batch consumer relate to many producing requests?
+ With span links to each producer context
- By reusing the first producer's trace only
- By copying all trace IDs into one header
- By disabling propagation on the queue
= A span has one parent but may link to many.
? Why might a public gateway discard an incoming traceparent?
+ Outsiders could control trace IDs and sampling
- Browsers cannot send that header
- It conflicts with TLS
- Jaeger stores only internal IDs
= Untrusted context should not steer internal telemetry.

@@ jaeger-tracing-zero-hero-m05-storage-backends
summary: Choose between memory, Badger, Cassandra, Elasticsearch or OpenSearch and set retention that really expires data.
minutes: 40
== overview
Jaeger's storage backend decides how long traces live, how you can search them and most of your operating cost. The supported choices include memory, Badger, Cassandra, Elasticsearch, OpenSearch and ClickHouse, with Kafka used as a buffer in front of storage rather than as something you query.

Memory is for development. Badger is an embedded database: persistent and simple, but single node only. Cassandra and Elasticsearch or OpenSearch are the usual choices for production, where collectors and query instances run separately and data must survive a node failure.

Do not pick a database because it is fashionable. A team that already operates Elasticsearch well will run Jaeger on it far better than a new Cassandra cluster nobody knows how to repair.
== how
Backends are declared by name under `jaeger_storage.backends`, then referenced by the query extension and the storage exporter. A second backend can serve as the **archive**, where a single trace you want to keep is copied from the UI.

Expiry differs by backend. Badger takes a `ttl` for spans. Cassandra relies on table TTLs set when the schema is created. Elasticsearch has no per-document TTL, so Jaeger writes time-based indices (daily by default, such as `jaeger-span-2026-12-29`) and something must delete old ones: the `jaeger-es-index-cleaner`, or rollover aliases with a lifecycle policy.

| Backend | Scale | Expiry | Watch |
|---|---|---|---|
| memory | one process | `max_traces` cap | lost on restart |
| Badger | one node | `ttl.spans` | disk space |
| Cassandra | cluster | table TTL | compaction, tombstones |
| Elasticsearch / OpenSearch | cluster | delete indices | shard count, heap |

> [!GOTCHA] Installing Jaeger on Elasticsearch without any cleanup job works well for weeks, then the cluster fills its disks and turns indices read-only. Plan deletion on the first day.
== diagram map | Storage around the Jaeger roles | Storage
Collector :: writes spans
Ingester :: writes from Kafka
Query :: reads for UI and API
Archive backend :: keeps chosen traces
Cleaner job :: removes old indices
== walkthrough
The first file configures Badger. The second points Jaeger at Elasticsearch. The third runs the index cleaner.
== example Badger with a two-day lifetime
```yaml
extensions:
  jaeger_storage:
    backends:
      main_store:
        badger:
          directories:
            keys: /badger/keys
            values: /badger/values
          ephemeral: false
          ttl:
            spans: 48h
```
== example Elasticsearch as the backend
```yaml
extensions:
  jaeger_storage:
    backends:
      main_store:
        elasticsearch:
          server_urls: ["http://elasticsearch:9200"]
          indices:
            index_prefix: prod
            spans:
              date_layout: "2006-01-02"
              rollover_frequency: day
              shards: 3
              replicas: 1
```
== example Delete indices older than 14 days
```bash
$ curl -s 'http://elasticsearch:9200/_cat/indices/prod-jaeger-span-*?h=index,store.size&s=index'
prod-jaeger-span-2026-12-01 18.2gb
...
$ docker run --rm --net=host -e INDEX_PREFIX=prod cr.jaegertracing.io/jaegertracing/jaeger-es-index-cleaner:latest 14 http://localhost:9200
...
```
== fail Elasticsearch rejects writes and new traces stop appearing
cause: A data node crossed the flood-stage disk watermark and indices were marked read-only-allow-delete.
fix: Delete old indices or add disk; the block is lifted automatically once usage falls below the high watermark. Then add scheduled cleanup.
check: curl -s 'http://elasticsearch:9200/_cat/allocation?v&h=node,disk.percent'
```output
node  disk.percent
es-0            96
```
== fail Badger data disappears after each pod restart
cause: The directories are on the container filesystem, or `ephemeral: true` is set.
fix: Mount a persistent volume at the key and value directories and set `ephemeral: false`.
check: kubectl get pod -l app=jaeger -o jsonpath='{.items[0].spec.volumes[*].name}'
```output
config
```
== fail Traces older than a day are not found although indices exist
cause: The query only looks back a limited span of time, or reads a different `index_prefix` from the one the collector writes.
fix: Use the same prefix on both roles and widen the lookback in the UI.
check: curl -s 'http://elasticsearch:9200/_cat/indices/*jaeger-span*?h=index' | sed 's/-jaeger.*//' | sort | uniq -c
```output
     14 prod
      3 staging
```
== practice
Run Jaeger with Badger on a mounted volume and `ttl.spans: 1h`. Send traces, restart, and confirm they remain. Check again after more than an hour and confirm they are gone. Then write the cron schedule and command you would use to hold Elasticsearch retention at seven days.
== real
Teams size storage from spans per second times average span size times retention, then add replicas and headroom. Daily indices with too many shards are the common Elasticsearch mistake for small deployments. Cassandra operators watch repair and tombstones. Many keep short retention and archive only the traces attached to incident reviews.
== takeaways
- Memory and Badger are single-process options.
- Elasticsearch needs an explicit deletion mechanism.
- Writer and reader must agree on backend and index prefix.
- Archive storage preserves selected traces beyond normal retention.

> [!TIP] Record daily index size for a week before fixing retention. Measured growth beats any estimate made from span counts.
== quiz
? Which backend fits a single node that must survive restarts?
+ Badger on a persistent volume
- Memory with a larger max_traces
- Kafka without a database
- Zipkin receiver
= Badger is embedded and persistent but not clustered.
? What removes old trace data in a default Elasticsearch setup?
+ A cleaner job or lifecycle policy you configure
- Elasticsearch document TTL
- The query service on startup
- The SDK after export
= Indices must be deleted by something you run.
? Why can Kafka not be your only storage?
+ The query service cannot search it
- It cannot hold protobuf data
- It deletes messages immediately
- Collectors cannot write to it
= Kafka buffers; an ingester writes to a queryable store.
? The collector writes prefix prod and the query reads none. What is seen?
+ No traces in the UI despite data in storage
- Duplicate traces
- A rejected write on the collector
- Traces with wrong timestamps
= The reader looks in different indices.
? What is the archive backend for?
+ Keeping selected traces beyond normal retention
- Buffering spans during outages
- Holding sampling strategies
- Compressing the primary indices
= A trace can be copied there from the UI.

@@ jaeger-tracing-zero-hero-m06-ui-and-dependency-graphs
summary: Search and compare traces efficiently, read the dependency graph, and know where its data comes from.
minutes: 35
== overview
The Jaeger UI on port 16686 has three working views: **Search** to find traces by service, operation, tags and duration; the **trace view** to examine one timeline; and **System Architecture** to show which services call which. A **Compare** view puts two traces side by side, and an optional **Monitor** tab shows request rate, errors and latency derived from spans.

The UI answers "show me an example" very well. It does not answer "how many" reliably, because search returns a limited number of traces and sampling hides most requests.

The dependency graph is useful for discovering calls nobody documented. It reflects only instrumented, sampled traffic inside the chosen window, so a missing edge does not prove that two services never talk.
== how
Search sends the filters to the query service, which asks the storage backend for matching trace IDs and loads those traces. Tag search uses `key=value` pairs, for example `error=true` or `http.response.status_code=503`. Results are capped by the limit you choose.

Dependency edges come from parent-child pairs whose spans belong to different services. With memory storage they are computed from the traces held. With Cassandra or Elasticsearch they are pre-aggregated by a separate batch job, `spark-dependencies`, which reads spans and writes daily dependency records.

Monitor relies on a metrics store: the `spanmetrics` connector turns spans into metrics, Prometheus scrapes them, and `jaeger_query` reads that as its metrics backend.

| View | Data needed |
|---|---|
| Search, trace | spans in storage |
| Compare | two trace IDs |
| System Architecture | dependency records |
| Monitor | span metrics in Prometheus |

> [!GOTCHA] An empty dependency graph on a production backend is usually not a UI fault. Nobody scheduled the dependency job.
== diagram flow | How a dependency edge is produced
Spans stored :: parent and child carry services
Dependency job :: pairs parents with children
Dependency records :: written per day
Query API :: serves edges and call counts
Graph :: drawn in the UI
== walkthrough
Use the API behind the UI for a search and for dependencies, then run the aggregation job.
== example Find slow erroring traces
```bash
$ curl -sG http://localhost:16686/api/traces --data-urlencode 'service=checkout' --data-urlencode 'tags={"error":"true"}' --data-urlencode 'minDuration=1s' --data-urlencode 'lookback=1h' --data-urlencode 'limit=5' | jq -r '.data[] | "\(.traceID) \(.spans|length)"'
4bf92f3577b34da6a3ce929d0e0e4736 14
9a1c0de2f4b84a0c8e1d2c3b4a5f6e70 11
```
== example Read the dependency edges
Times are in milliseconds.
```bash
$ curl -s "http://localhost:16686/api/dependencies?endTs=$(date +%s)000&lookback=3600000"
{"data":[{"parent":"checkout","child":"payments","callCount":412},{"parent":"checkout","child":"inventory","callCount":430}],...}
```
== example Aggregate dependencies from Elasticsearch
```bash
$ docker run --rm --net=host -e STORAGE=elasticsearch -e ES_NODES=http://localhost:9200 ghcr.io/jaegertracing/spark-dependencies/spark-dependencies
...
```
== fail System Architecture says there is no data
cause: With a persistent backend the dependency records are produced by the batch job, which has not run.
fix: Schedule `spark-dependencies`, at least daily, with the same storage and index prefix.
check: curl -s 'http://elasticsearch:9200/_cat/indices/*jaeger-dependencies*?h=index,docs.count'
== fail Search misses a trace that you know exists
cause: The lookback window, the result limit or a tag value does not match; tag matching is exact, so `http.response.status_code=5xx` matches nothing.
fix: Search by trace ID first, then adjust the filters against the tags you see on the span.
check: curl -s -o /dev/null -w '%{http_code}\n' http://localhost:16686/api/traces/4bf92f3577b34da6a3ce929d0e0e4736
```output
200
```
== fail A very large trace makes the browser unresponsive
cause: Tens of thousands of spans are rendered at once, often from a job that traces every row it processes.
fix: Change the instrumentation to create spans per batch, and use the collapse controls or the API to inspect the existing one.
check: curl -s http://localhost:16686/api/traces/9a1c0de2f4b84a0c8e1d2c3b4a5f6e70 | jq '.data[0].spans | length'
```output
48211
```
== practice
Generate traffic through three services with occasional errors. Find an error trace by tag, find a successful one for the same operation and compare them. Record which span differs. Then fetch the dependency API and check that every edge you expect is present; for one missing edge, explain whether it is instrumentation or window.
== real
During incidents people paste a trace link into the chat, so teams keep retention long enough for those links to survive until the review, or archive the trace. Log systems are linked by trace ID so engineers move from a span to log lines. At scale, unbounded searches by tag are expensive on the storage cluster, and teams teach a habit of service plus operation plus short window.
== takeaways
- Search returns a capped sample of matching traces, not a count.
- Persistent backends need a job for dependency records.
- Comparing a good and a bad trace shows the structural difference quickly.
- Monitor needs span metrics in a metrics store.

> [!TIP] Copy the trace URL before retention removes it, and archive the traces cited in a post-incident review.
== quiz
? The graph is empty on Elasticsearch while search works. What is missing?
+ The dependency aggregation job
- A larger UI result limit
- A second query instance
- The Zipkin receiver
= Edges are pre-computed from stored spans by a batch job.
? Why is search result count a poor measure of error frequency?
+ Results are limited and traces are sampled
- Errors are never indexed
- The UI deduplicates by service
- Only root spans are searched
= Neither cap nor sampling preserves totals.
? Which pairs create a dependency edge?
+ Parent and child spans from different services
- Two spans with equal duration
- Any spans sharing a tag
- A span and its log events
= Edges represent calls across services.
? The Monitor tab is empty. Which data source does it need?
+ Span-derived metrics in a metrics store
- The archive storage
- The sampling file
- Kafka consumer offsets
= It reads rates and latencies from a metrics backend.
? A tag search for 5xx returns nothing although 503s exist. Why?
+ Tag values are matched exactly
- Status codes are never tags
- Jaeger stores them as logs only
- The limit must be above one thousand
= Search for the specific value.

@@ jaeger-tracing-zero-hero-m07-kubernetes-deployment
summary: Deploy Jaeger v2 on Kubernetes with Helm or the OpenTelemetry Operator and verify it from inside the cluster.
minutes: 40
== overview
On Kubernetes, Jaeger v2 runs as ordinary Deployments of the single `jaeger` image with configuration from a ConfigMap. The two documented routes are the Jaeger Helm chart and the OpenTelemetry Operator, which manages it as an `OpenTelemetryCollector` resource. The old Jaeger Operator belongs to v1 and should not be used for new installations.

The work that matters is not starting pods but everything around them: a storage backend that survives rescheduling, a service name applications can reach, cleanup jobs, resource limits and controlled access to the UI.

A single all-in-one pod is reasonable for a development cluster. It is not a production design: it loses data when rescheduled if it uses memory, and cannot be scaled out if it uses Badger.
== how
Applications send OTLP to a ClusterIP Service in front of the collectors. Collectors are stateless when storage is external, so they can be replicated. Query pods are separate and only they need to be reached by people, normally through an Ingress with authentication.

gRPC needs care: a connection is long-lived, so a plain ClusterIP Service balances connections rather than requests, and one collector pod can receive most of the traffic. A headless service with client-side balancing, an L7 proxy or OTLP over HTTP spreads it better.

| Piece | Kubernetes object |
|---|---|
| configuration | ConfigMap or CR `config` |
| collectors, query | Deployment |
| credentials | Secret, mounted or as env |
| index cleanup, dependencies | CronJob |
| UI exposure | Ingress |

> [!GOTCHA] Scaling an in-memory Jaeger to two replicas gives each pod a different half of the data. The UI then shows incomplete or intermittently missing traces.
== diagram layers | Traffic in the cluster
Application pods :: OTLP to the collector service
Collector Deployment :: stateless, replicated
Storage cluster :: Elasticsearch or Cassandra
Query Deployment :: reads storage
Ingress :: authenticated access to the UI
== walkthrough
Install with Helm and check the objects, or declare the same thing through the OpenTelemetry Operator.
== example Install with the Helm chart
```bash
$ helm repo add jaegertracing https://jaegertracing.github.io/helm-charts
"jaegertracing" has been added to your repositories
$ helm install jaeger jaegertracing/jaeger -n observability --create-namespace
NAME: jaeger
...
STATUS: deployed
$ kubectl get pods,svc -n observability
NAME                          READY   STATUS    RESTARTS   AGE
pod/jaeger-6c9d8b7f5d-q2m4x   1/1     Running   0          40s
...
```
== example Operator-managed instance
Requires the OpenTelemetry Operator to be installed.
```yaml
apiVersion: opentelemetry.io/v1beta1
kind: OpenTelemetryCollector
metadata:
  name: jaeger
  namespace: observability
spec:
  image: cr.jaegertracing.io/jaegertracing/jaeger:2.23.0
  ports:
    - name: jaeger-ui
      port: 16686
  config:
    service:
      extensions: [jaeger_storage, jaeger_query]
      pipelines:
        traces:
          receivers: [otlp]
          exporters: [jaeger_storage_exporter]
    extensions:
      jaeger_storage:
        backends:
          main_store:
            memory:
              max_traces: 50000
      jaeger_query:
        storage:
          traces: main_store
    receivers:
      otlp:
        protocols:
          grpc:
            endpoint: 0.0.0.0:4317
          http:
            endpoint: 0.0.0.0:4318
    exporters:
      jaeger_storage_exporter:
        trace_storage: main_store
```
== fail Applications cannot resolve or reach the collector
cause: The endpoint uses a service name from another namespace without qualification, or a NetworkPolicy blocks 4317 or 4318.
fix: Use `jaeger.observability.svc.cluster.local` (adjust to your service name) and allow the ports from application namespaces.
check: kubectl run t --rm -i --restart=Never --image=busybox -- nslookup jaeger.observability.svc.cluster.local
```output
** server can't find jaeger.observability.svc.cluster.local: NXDOMAIN
```
== fail The pod is in CrashLoopBackOff after a configuration change
cause: The YAML refers to a component that is not defined or uses an unknown key, and the process exits at startup.
fix: Read the previous container's log, correct the file and test it in a local container first.
check: kubectl logs -n observability deploy/jaeger --previous | tail -2
```output
Error: failed to get config: cannot unmarshal the configuration: decoding failed due to the following error(s):
...
```
== fail One collector pod is busy and the others idle
cause: gRPC connections stick to the pod chosen at connect time.
fix: Balance per request with a headless service and client-side round robin or an L7 proxy, or export over HTTP.
check: kubectl top pod -n observability -l app.kubernetes.io/name=jaeger
```output
NAME                      CPU(cores)   MEMORY(bytes)
jaeger-collector-0x1      920m         810Mi
jaeger-collector-0x2      15m          120Mi
```
== practice
On a local cluster install the chart, send traces from a pod using the service DNS name, and reach the UI with `kubectl port-forward`. Delete the Jaeger pod and observe what happened to your traces. Then write the `userconfig` values that would move storage to an external Elasticsearch, and state what must be scheduled alongside it.
== real
Teams keep the chart values or custom resource in Git and pin the image version. The database is usually a managed service or a separately operated cluster, since mixing stateful storage into the tracing release complicates upgrades. Collectors get memory limits and autoscaling; the UI gets single sign-on at the ingress.
== takeaways
- Use the Helm chart or OpenTelemetry Operator for v2.
- Replicas require external storage.
- gRPC load balancing needs attention.
- Cleanup and dependency jobs are CronJobs you must add or enable.

> [!TIP] `kubectl port-forward` to port 16686 tests the query service without an ingress, which separates application problems from routing problems.
== quiz
? Two replicas with memory storage show traces intermittently. Why?
+ Each pod holds only the spans it received
- Kubernetes duplicates the ports
- The UI requires three replicas
- Memory storage ignores OTLP
= The pods do not share state.
? Which approach is meant for new Jaeger v2 installs?
+ Helm chart or OpenTelemetry Operator
- The v1 Jaeger Operator
- A DaemonSet of Jaeger agents
- One static pod per node
= The v1 operator and agent belong to the retired line.
? Why does gRPC overload one collector pod?
+ Long-lived connections are balanced once
- gRPC ignores Kubernetes services
- OTLP forbids multiple backends
- Jaeger pins each service name to one pod
= Requests follow the existing connection.
? A pod crashloops after editing the config. What gives the reason fastest?
+ Logs of the previous container
- The UI search page
- The sampling endpoint
- The service's endpoints list
= The exiting process prints its configuration error.
? Who should reach the query service from outside?
+ Authenticated users through an ingress
- Any client on the internet
- Only the application SDKs
- The storage cluster
= Traces can contain sensitive data.

@@ jaeger-tracing-zero-hero-m08-performance-tuning
summary: Control trace volume with sampling, size export queues and find where spans are being lost.
minutes: 40
== overview
Jaeger performance work has two parts: not creating more data than is useful, and making sure the data you do want is not lost between the application and storage. Volume is controlled by sampling. Loss is controlled by batching, queues and backend capacity.

The symptom of trouble is rarely an error on screen. It is traces with missing spans, or a UI that lags behind real time, while applications stay healthy because export is asynchronous.

Tune after measuring. Raising queue sizes without fixing a slow database only delays the drop and uses more memory. And do not lower sampling to hide a storage sizing problem for services where rare failures matter.
== how
Jaeger's **remote sampling** lets SDKs fetch strategies from the collector (port 5778 for HTTP). Strategies can come from a JSON file, reloaded when it changes, or be computed by **adaptive sampling**, which observes traffic and adjusts probabilities toward a target number of traces per second per operation. With no configuration the served default is a probability of 0.001.

On the way to storage, the exporter holds a sending queue and batches spans. Consumers take batches and write them. If writes are slower than arrivals the queue fills; with `block_on_overflow` senders are pushed back, otherwise data is rejected.

| Symptom | Likely stage | Lever |
|---|---|---|
| SDK drops spans | client batch queue | SDK batch settings, collector reachability |
| queue near capacity | storage writes | storage capacity, consumers, batch size |
| refused spans | receiver or memory | more collectors, memory limits |
| slow searches | storage reads | narrower queries, index layout |

> [!GOTCHA] Remote sampling only affects SDKs configured to ask for it. Editing the strategy file changes nothing for a service using a fixed ratio sampler.
== diagram flow | Where spans can be lost
SDK queue :: full queue drops spans
Receiver :: may refuse under memory pressure
Exporter queue :: fills if storage is slow
Storage write :: rejections and errors
== walkthrough
Configure strategies per service, verify what an SDK will receive, then read the queue metrics.
== example Sampling strategies file
```json
{
  "service_strategies": [
    {
      "service": "checkout",
      "type": "probabilistic",
      "param": 0.5,
      "operation_strategies": [
        {"operation": "GET /health", "type": "probabilistic", "param": 0.001}
      ]
    },
    {"service": "batch-worker", "type": "ratelimiting", "param": 5}
  ],
  "default_strategy": {"type": "probabilistic", "param": 0.05}
}
```
== example Ask what a service will be told
The collector has `remote_sampling` with `file.path` pointing at the file and `http` enabled.
```bash
$ curl -s 'http://localhost:5778/sampling?service=checkout'
{"strategyType":"PROBABILISTIC","probabilisticSampling":{"samplingRate":0.5},"operationSampling":{...}}
```
== example Watch the export queue
```bash
$ curl -s http://localhost:8888/metrics | grep -E 'otelcol_exporter_(queue_size|queue_capacity|send_failed_spans)'
otelcol_exporter_queue_capacity{exporter="jaeger_storage_exporter",...} 8192
otelcol_exporter_queue_size{exporter="jaeger_storage_exporter",...} 8120
otelcol_exporter_send_failed_spans_total{exporter="jaeger_storage_exporter",...} 5310
```
== fail Traces have random missing spans during peaks
cause: The exporter queue fills because storage writes are slower than ingestion, or the SDK queue overflows.
fix: Check storage write latency and rejections first, then add capacity or collectors, or put Kafka in front to absorb bursts.
check: curl -s 'http://elasticsearch:9200/_cat/thread_pool/write?v&h=node_name,queue,rejected'
```output
node_name queue rejected
es-0        200    88213
```
== fail A changed strategy file has no effect on a service
cause: The SDK uses its own sampler and never polls, or it polls with a different service name.
fix: Set `OTEL_TRACES_SAMPLER=parentbased_jaeger_remote` with `OTEL_TRACES_SAMPLER_ARG=endpoint=http://jaeger:5778/sampling` in SDKs that support it.
check: kubectl exec deploy/checkout -- printenv OTEL_TRACES_SAMPLER
```output
parentbased_traceidratio
```
== fail Almost nothing is sampled after enabling remote sampling
cause: No strategy file and no adaptive data, so the default probability of 0.001 is served, or the SDK's initial rate applies.
fix: Provide a `default_strategy` that matches your intent.
check: curl -s 'http://localhost:5778/sampling?service=unknown'
```output
{"strategyType":"PROBABILISTIC","probabilisticSampling":{"samplingRate":0.001}}
```
== practice
Give one service a 100 percent strategy and another 1 percent, confirm each with the sampling endpoint, and send equal traffic to both. Compare trace counts. Then stop the storage backend under load and record queue size and failed spans over two minutes, restart it, and describe what recovered and what did not.
== real
Operators usually begin with per-service probabilities and move to adaptive sampling once traffic differs widely between endpoints. They alert on queue fill ratio and failed spans, which lead user complaints. Health checks and readiness probes are excluded early because they can be a large share of all traces. Kafka earns its place when bursts are large relative to steady load.
== takeaways
- Sampling controls volume; queues and storage control loss.
- Remote strategies need SDKs that poll for them.
- A full exporter queue points downstream.
- Set an explicit default strategy.

> [!TIP] Look at the busiest operations before choosing ratios. Lowering one noisy health endpoint often saves more than halving everything else.
== quiz
? The exporter queue stays full. What should you examine first?
+ Storage write throughput and rejections
- The UI result limit
- The propagation format
- The archive backend
= Full queues mean the consumer of the queue is too slow.
? Why does editing the strategy file not change a service's rate?
+ The service does not use a remote sampler
- Files are read only at startup of the SDK
- Strategies apply to the query service
- Probabilistic type ignores param
= Only SDKs that poll follow served strategies.
? What does adaptive sampling adjust toward?
+ A target number of samples per second
- A fixed storage size
- A constant trace duration
- An equal span count per trace
= Probabilities change with observed traffic.
? What is Kafka's role in a high-volume pipeline?
+ Buffering bursts between collectors and storage
- Serving searches for the UI
- Computing sampling strategies
- Compressing spans in the SDK
= An ingester drains it at the pace storage allows.
? Why is a larger queue alone a weak fix for slow storage?
+ It only delays drops and costs memory
- It disables batching
- It breaks context propagation
- It lowers the sampling rate
= The sustained rate still exceeds what storage accepts.

@@ jaeger-tracing-zero-hero-m09-security-practices
summary: Put TLS and authentication on Jaeger's receivers, UI and storage, and keep secrets out of spans.
minutes: 40
== overview
A trace store holds a map of your architecture and often fragments of user data: URLs with identifiers, database statements, error messages. By default Jaeger's query listener binds with no TLS and no authentication, so anyone who can reach port 16686 can read all of it. Open receivers let anyone write false or flooding data.

Securing Jaeger means three connections: applications to collectors, users and tools to query, and Jaeger to storage. Jaeger uses OpenTelemetry Collector settings for TLS and authenticator extensions.

Network policy is a useful layer but not a substitute: a compromised pod inside the cluster is already on the network. And TLS does nothing about a password that was recorded as a span attribute.
== how
Each receiver protocol accepts a `tls` block; adding `client_ca_file` requires client certificates (mutual TLS). The query extension has separate `http` and `grpc` blocks with `tls` and `auth`, where `auth.authenticator` names an extension such as `basicauth`. Basic authentication is only acceptable over TLS. Many organisations instead put an identity-aware proxy in front of the UI and block direct access.

Storage connections have their own TLS and credentials. Give the collector write access and the query service read access to the trace indices only, with the cleanup job holding delete rights.

| Connection | Protect with |
|---|---|
| SDK to collector | TLS, mTLS |
| browser to UI and API | TLS plus authentication or SSO proxy |
| Jaeger to storage | TLS, per-role credentials |
| span content | SDK and collector redaction |

> [!GOTCHA] Securing the HTTP port 16686 leaves the gRPC query port 16685 as open as before. Configure both, or do not expose 16685.
== diagram layers | Protected path
Application SDKs :: client certificate
Collector receivers :: TLS, client CA check
Attribute processor :: removes secrets
Storage :: TLS and least privilege
Query :: authenticated HTTPS and gRPC
== walkthrough
The first file secures receiving and querying. The second removes a sensitive attribute in the pipeline. The third proves the UI refuses anonymous requests.
== example TLS on receivers and login on the UI
Add `basicauth/query` to `service.extensions`.
```yaml
extensions:
  basicauth/query:
    htpasswd:
      file: /etc/jaeger/query.htpasswd
  jaeger_query:
    http:
      endpoint: 0.0.0.0:16686
      auth:
        authenticator: basicauth/query
      tls:
        cert_file: /etc/jaeger/tls/server.crt
        key_file: /etc/jaeger/tls/server.key
receivers:
  otlp:
    protocols:
      grpc:
        endpoint: 0.0.0.0:4317
        tls:
          cert_file: /etc/jaeger/tls/server.crt
          key_file: /etc/jaeger/tls/server.key
          client_ca_file: /etc/jaeger/tls/clients-ca.crt
```
== example Strip secrets in the pipeline
```yaml
processors:
  attributes/secrets:
    actions:
      - key: http.request.header.authorization
        action: delete
      - key: db.query.text
        action: delete
service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [attributes/secrets]
      exporters: [jaeger_storage_exporter]
```
== example Verify the UI requires credentials
```bash
$ curl -s -o /dev/null -w '%{http_code}\n' --cacert ca.crt https://jaeger.example.com:16686/api/services
401
$ curl -s -o /dev/null -w '%{http_code}\n' --cacert ca.crt -u oncall:"$PASS" https://jaeger.example.com:16686/api/services
200
```
== fail SDKs stop exporting after TLS is enabled
cause: Clients still connect in plain text, or do not trust the issuing CA.
fix: Use an `https://` endpoint and set `OTEL_EXPORTER_OTLP_CERTIFICATE` to the CA file; for mTLS also set the client certificate and key variables.
check: openssl s_client -connect jaeger.example.com:4317 -CAfile ca.crt </dev/null 2>&1 | grep 'Verify return code'
```output
Verify return code: 0 (ok)
```
== fail Clients are rejected with a certificate required error
cause: `client_ca_file` turns on mutual TLS and the client presents no certificate.
fix: Issue client certificates to senders, or remove `client_ca_file` if only server authentication is intended.
check: grep -n 'client_ca_file' /etc/jaeger/config.yaml
```output
24:          client_ca_file: /etc/jaeger/tls/clients-ca.crt
```
== fail The UI is still open although an authenticator was defined
cause: The extension is defined but not referenced under `jaeger_query.http.auth`, or another address such as the pod IP bypasses the proxy.
fix: Reference it for both `http` and `grpc`, and restrict direct access with NetworkPolicy.
check: curl -s -o /dev/null -w '%{http_code}\n' http://10.42.1.17:16686/api/services
```output
200
```
== practice
Create a private CA, secure the OTLP gRPC receiver with it and add basic authentication to the UI. Prove three things with commands: a plaintext sender fails, an anonymous API request returns 401, and an authorised one returns 200. Then send a span with an authorization header attribute and confirm it is not stored.
== real
Teams typically terminate user access at a single sign-on proxy and use a service mesh or certificate manager for service-to-collector TLS, because rotating certificates by hand fails eventually. Access to traces is often limited by environment. Periodic sampling of stored spans for tokens and personal data catches what new instrumentation introduced.
== takeaways
- The default query listener has no TLS or authentication.
- Protect receivers, both query ports and storage.
- mTLS is switched on by a client CA setting.
- Remove secrets before they are stored.

> [!TIP] Test from the place an attacker would be, another pod in the cluster, not only through your ingress.
== quiz
? Who can read traces from a default Jaeger deployment?
+ Anyone who can reach the query port
- Only users of the host that runs it
- Only services that sent them
- Nobody until a user is created
= No authentication is configured by default.
? Which setting requires senders to present a certificate?
+ client_ca_file on the receiver
- cert_file on the receiver
- key_file on the query listener
- auth on the storage exporter
= A client CA enables verification of client certificates.
? The HTTP UI asks for a password but data still leaks. What was overlooked?
+ The gRPC query port
- The sampling strategy file
- The dependency job
- The index prefix
= It is a separate listener with its own settings.
? Why delete secrets in the pipeline as well as in code?
+ A new library may record them without anyone noticing
- Storage cannot encrypt attributes
- SDKs cannot omit attributes
- The UI would display them in red
= The pipeline is a central safety net.
? Which account needs delete rights on trace indices?
+ The cleanup job
- The query service
- The application SDK
- The browser user
= Least privilege keeps readers and writers from destroying data.

@@ jaeger-tracing-zero-hero-m10-enterprise-tracing-ops
summary: Run Jaeger as a monitored, upgradable shared platform with tenant separation, capacity figures and runbooks.
minutes: 45
== overview
Running Jaeger for many teams turns it into a service with users, expectations and failures of its own. The questions change from "how do I find this trace" to "are we losing spans right now", "who is using the capacity", "can we upgrade on Tuesday" and "what happens when the database is down".

The answers come from monitoring Jaeger's own metrics, a buffering design that survives storage outages, rules for onboarding and a routine for upgrades.

If nobody can own those routines, a hosted tracing service may be a better choice than operating storage clusters yourself. The open source software is free; the operation is not.
== how
Collectors accept spans and write to Kafka; ingesters write to storage; query instances read. During a storage outage Kafka retains data up to its retention period, and ingesters catch up afterwards. Every component exposes Prometheus metrics (port 8888 by default) and a health endpoint.

Jaeger supports **multi-tenancy**: when enabled in the configuration, requests carry a tenant header (`x-tenant` by default) and missing or unknown tenants are refused. As with any header-based scheme, a trusted gateway should set it.

| Failure | Effect with Kafka | Effect without |
|---|---|---|
| storage down | search fails, ingest continues | spans queue, then drop |
| ingester down | lag grows, no new traces | not applicable |
| collector down | SDKs retry briefly, then drop | same |
| query down | no UI, data still stored | same |

Capacity planning uses spans per second, mean span size, retention, replicas and index overhead, measured on your own data.

> [!GOTCHA] Kafka hides a storage outage from senders but not from readers. Alert on consumer lag, or the first sign is an engineer finding no recent traces mid-incident.
== diagram flow | Buffered platform
SDKs :: OTLP to gateway
Collectors :: validate, write to Kafka
Kafka :: holds spans through outages
Ingesters :: write to storage
Query :: serves teams
== walkthrough
The files show the two halves of the buffered pipeline and the alerts that watch them.
== example Collector writes to Kafka
```yaml
exporters:
  kafka:
    brokers: ["kafka:9092"]
    traces:
      topic: jaeger-spans
      encoding: otlp_proto
service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [kafka]
```
== example Ingester reads from Kafka
```yaml
receivers:
  kafka:
    brokers: ["kafka:9092"]
    traces:
      topics: ["jaeger-spans"]
      encoding: otlp_proto
    initial_offset: earliest
exporters:
  jaeger_storage_exporter:
    trace_storage: main_store
service:
  pipelines:
    traces:
      receivers: [kafka]
      exporters: [jaeger_storage_exporter]
```
== example Check lag
The default consumer group is `otel-collector` unless `group_id` is set.
```bash
$ kafka-consumer-groups.sh --bootstrap-server kafka:9092 --describe --group otel-collector
GROUP           TOPIC         PARTITION  CURRENT-OFFSET  LOG-END-OFFSET  LAG
otel-collector  jaeger-spans  0          8812001         8812040         39
otel-collector  jaeger-spans  1          7990112         9120455         1130343
```
== fail Recent traces are missing while older ones appear
cause: Ingesters are behind or stopped, so spans wait in Kafka.
fix: Restore ingesters and storage write capacity; add ingesters up to the partition count.
check: kubectl get deploy jaeger-ingester
```output
NAME              READY   UP-TO-DATE   AVAILABLE   AGE
jaeger-ingester   0/3     3            0           41d
```
== fail Data is lost after a long storage outage despite Kafka
cause: The outage lasted longer than the topic's retention, or the retention size limit was reached first.
fix: Size retention in both time and bytes for the longest outage you intend to survive, and alert on lag age.
check: kafka-configs.sh --bootstrap-server kafka:9092 --describe --entity-type topics --entity-name jaeger-spans
```output
Dynamic configs for topic jaeger-spans are:
  retention.ms=3600000 sensitive=false ...
```
== fail A team sees an empty UI after multi-tenancy was enabled
cause: Their requests lack the tenant header, or use a tenant name that is not allowed.
fix: Have the gateway set the header from their identity and add the tenant to the allowed list.
check: curl -s -o /dev/null -w '%{http_code}\n' http://jaeger-query:16686/api/services
```output
401
```
== practice
Write a runbook for "new traces are not appearing": the order of checks from SDK export errors, through collector metrics, Kafka lag and storage health, to the query service, with the command for each. Then rehearse it: stop the storage backend for ten minutes under load, follow the runbook, restore, and record how long the backlog took to drain.
== real
Mature platforms publish simple onboarding (an endpoint, required resource attributes, a sampling default) and a per-team usage view. Upgrades are tested against a copy of production configuration, because component options change between releases and the v1 to v2 move was a change of configuration model, not a version bump. Ownership of the storage cluster is agreed in advance, since most serious tracing outages are database outages.
== takeaways
- Kafka turns storage outages into delay, within its retention.
- Alert on lag, failed exports and storage health.
- Tenant headers need a trusted setter.
- Upgrades and capacity are routines, not one-off tasks.

> [!TIP] Time how fast ingesters drain a backlog. That number tells you how long after a storage recovery your traces are current again.
== quiz
? Search works for yesterday but not the last hour, and collectors report no failures. Where do you look?
+ Kafka consumer lag and ingesters
- The UI theme settings
- The SDK propagators
- The archive backend
= Collectors succeeded in writing to Kafka, so the delay is after it.
? What limits how long a storage outage Kafka can cover?
+ Topic retention in time and size
- The number of query instances
- The sampling probability of the UI
- The collector's HTTP port
= Messages older than retention are deleted whether or not they were read.
? How far can adding ingesters in one group speed consumption?
+ Up to the number of partitions
- Without any limit
- Up to the number of brokers only
- Up to the number of collectors
= Extra consumers beyond the partitions stay idle.
? Why should a gateway set the tenant header?
+ Clients could otherwise claim any tenant
- Jaeger cannot read client headers
- SDKs cannot send headers
- It reduces span size
= The header identifies but does not authenticate.
? Why treat the v1 to v2 upgrade as a migration project?
+ Binaries and configuration model changed
- Traces must be re-instrumented in the UI
- v2 cannot use any v1 storage type
- v2 removes OTLP support
= v2 is configured as an OpenTelemetry Collector.

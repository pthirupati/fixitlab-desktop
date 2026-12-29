@course
title: OpenTelemetry: Zero to Hero
topic: OpenTelemetry
summary: Traces, metrics and logs from instrumentation through the Collector, with sampling, pipelines and fault finding.
reading: the OpenTelemetry documentation (opentelemetry.io/docs), especially Collector configuration and semantic conventions.

@@ 1 Signals, spans and context
== why
When a request crosses several services, one service's log cannot tell you where the time went. OpenTelemetry is a vendor-neutral standard for three signals: traces (the path of one request), metrics (numbers over time) and logs. You instrument once and choose the storage later.

```mermaid
flowchart LR
  app["App with OTel SDK"] -- OTLP --> col["OpenTelemetry Collector"]
  col --> tr["Trace store"]
  col --> me["Metrics store"]
  col --> lo["Log store"]
```

A trace is a tree of spans. Each span has a trace ID, its own span ID, its parent's ID, a start and end time, attributes and a status.
== concepts
| Term | Meaning | Example |
|---|---|---|
| Span | one timed operation | `GET /checkout`, a SQL query |
| Context propagation | passing trace identity between processes | `traceparent` header |
| Resource | what produced the telemetry | `service.name=checkout` |
| Semantic conventions | agreed attribute names | `http.request.method` |
== example
The W3C `traceparent` header is version, trace ID (32 hex), parent span ID (16 hex) and flags. Setting it by hand shows propagation without any tooling.

```bash
$ curl -s http://localhost:8080/checkout -H 'traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01'
{"status":"ok"}
$ grep 4bf92f3577b34da6 checkout.log
level=info msg="order placed" trace_id=4bf92f3577b34da6a3ce929d0e0e4736 span_id=9a1c5e77b0d24f10
```

The log line carries the same trace ID with a new span ID: the service continued the trace and did not start another.
== flow
```mermaid
sequenceDiagram
  participant W as web
  participant C as checkout
  participant P as payments
  W->>C: request + traceparent
  C->>C: start child span
  C->>P: request + traceparent (parent = checkout span)
  P-->>C: response
  C-->>W: response
```
== fail
**1. Each service shows its own separate traces.**

Context is not propagated. Check that both sides use the same propagator and that the outgoing HTTP client is instrumented.

**2. Everything appears as `unknown_service`.**

`service.name` is not set. Set `OTEL_SERVICE_NAME` in the service's environment.

**3. Queries across services return nothing for the same field.**

Teams invented different attribute names. Use the semantic convention names.
== real
Teams start with the service at the edge, so every request gets a trace ID, put that ID into application logs, and then instrument inwards along the slowest path.
== quiz
? Which header carries W3C trace context?
+ traceparent
- x-request-time
- authorization
- content-type
= The W3C Trace Context standard defines traceparent and tracestate.
? Services report as unknown_service. What is missing?
+ The service.name resource attribute
- A sampling rule
- A dashboard
- TLS on the exporter
= service.name identifies the producer of the telemetry.

@@ 2 Instrumenting an application
== why
There are two ways to get spans. Zero-code (automatic) instrumentation wraps common libraries such as web frameworks, HTTP clients and database drivers. Manual instrumentation adds spans and attributes for your own business steps. Most services need both: automatic for coverage, manual for meaning.

```mermaid
flowchart TB
  code["Your code"] --> api["OTel API"]
  libs["Frameworks and drivers"] --> auto["Instrumentation libraries"] --> api
  api --> sdk["SDK: sampling, batching"] --> exp["OTLP exporter"]
```

The API does nothing on its own; without an SDK configured, spans are dropped silently.
== concepts
| Item | Purpose | Set with |
|---|---|---|
| Endpoint | where OTLP is sent | `OTEL_EXPORTER_OTLP_ENDPOINT` |
| Service name | identifies the service | `OTEL_SERVICE_NAME` |
| Exporters | where each signal goes | `OTEL_TRACES_EXPORTER` |
| Ports | OTLP gRPC 4317, OTLP HTTP 4318 | Collector receivers |
== example
Automatic instrumentation for a Python web service:

```bash
$ pip install opentelemetry-distro opentelemetry-exporter-otlp
$ opentelemetry-bootstrap -a install
$ OTEL_SERVICE_NAME=checkout OTEL_TRACES_EXPORTER=console opentelemetry-instrument python app.py
```

```bash
$ curl -s http://localhost:8080/checkout
{"status":"ok"}
```

Each handled request then prints a span as JSON with a `name`, `context.trace_id`, `parent_id`, times and attributes. A manual span around a business step:

```python
from opentelemetry import trace

tracer = trace.get_tracer("checkout")

def price_cart(cart):
    with tracer.start_as_current_span("price_cart") as span:
        span.set_attribute("cart.items", len(cart))
        return sum(line.price * line.qty for line in cart)
```
== flow
```mermaid
sequenceDiagram
  participant R as request
  participant A as auto instrumentation
  participant H as handler
  participant X as exporter
  R->>A: HTTP request
  A->>H: server span is current
  H->>H: price_cart child span
  H-->>A: return
  A->>X: batch and export spans
```
== fail
**1. The console shows spans but the backend receives nothing.**

The exporter points at the wrong port or protocol. gRPC is 4317, HTTP is 4318; match `OTEL_EXPORTER_OTLP_PROTOCOL` to the receiver.

**2. A short script exits and its spans are lost.**

Spans are sent in batches. Shut down the tracer provider before exit so the batch is flushed.

**3. The metrics bill explodes after adding an attribute.**

A user ID or full URL was used as a metric attribute. Keep metric attributes low in cardinality; put unique values on spans.
== real
A shared library or base image sets the endpoint, service name and resource attributes, so a new service is visible on day one and nobody copies settings by hand.
== quiz
? Which port is OTLP over gRPC by default?
+ 4317
- 4318
- 9090
- 16686
= 4318 is OTLP over HTTP.
? Where should a unique order ID go?
+ On a span attribute
- On a metric attribute
- In the service name
- In the Collector port
= High-cardinality values create a new metric series each time.

@@ 3 The Collector pipeline
== why
Sending from every application straight to a vendor couples your code to that vendor and leaves no place to filter, batch or redact. The Collector receives telemetry, processes it and exports it, configured in one file.

```mermaid
flowchart LR
  subgraph col["Collector"]
    r["receivers"] --> p["processors"] --> e["exporters"]
  end
  apps["apps"] --> r
  e --> back["backends"]
```

A component does nothing until it is listed in a pipeline under `service`.
== concepts
| Part | Job | Common choices |
|---|---|---|
| Receiver | take data in | `otlp`, `prometheus`, `filelog` |
| Processor | change it | `memory_limiter`, `batch`, `attributes` |
| Exporter | send it on | `otlp`, `otlphttp`, `debug` |
| Deployment | where it runs | agent next to apps, or a central gateway |
== example
```bash
$ cat config.yaml
receivers:
  otlp:
    protocols:
      grpc: {endpoint: 0.0.0.0:4317}
      http: {endpoint: 0.0.0.0:4318}
processors:
  memory_limiter: {check_interval: 1s, limit_mib: 400}
  batch: {}
exporters:
  debug: {verbosity: basic}
  otlp: {endpoint: tempo:4317, tls: {insecure: true}}
service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [memory_limiter, batch]
      exporters: [debug, otlp]
$ otelcol validate --config=config.yaml
$ otelcol --config=config.yaml
```

`validate` prints nothing when the file is good. Put `memory_limiter` first among the processors. `insecure: true` is for a lab only.
== flow
```mermaid
sequenceDiagram
  participant A as app
  participant C as collector
  participant B as backend
  A->>C: OTLP export
  C->>C: limit memory, batch
  C->>B: export
  B-->>C: error or unavailable
  C->>C: retry from the sending queue
```
== fail
**1. The Collector starts, but one signal never arrives.**

There is no pipeline for that signal, or the component is defined and not listed. Check the `service.pipelines` section.

**2. `connection refused` when apps send from another container.**

The receiver listens on `localhost`. Bind `0.0.0.0` (or the pod IP) when clients are elsewhere, and restrict access with the network.

**3. The Collector is killed for using too much memory.**

The backend is slow and the queue grows. Add `memory_limiter`, size the queue, and scale the Collector.
== real
A gateway Collector is where a team drops health-check spans, removes secrets from attributes and changes backend without touching a single service.
== quiz
? A processor is defined but not listed in any pipeline. What happens?
+ It has no effect
- It applies to all pipelines
- The Collector refuses to start
- It applies to traces only
= Only components referenced in a pipeline are used.
? Which processor protects the Collector from running out of memory?
+ memory_limiter
- batch
- attributes
- debug
= memory_limiter refuses data when usage crosses its limit so clients can retry.

@@ 4 Sampling
== why
Keeping every trace of a busy system is expensive, and most are identical successes. Sampling keeps a useful subset. Head sampling decides when the trace starts: cheap, but it cannot know the request will fail. Tail sampling decides after the spans arrive, so it can keep all errors and slow requests, at the cost of holding spans in memory.

```mermaid
flowchart LR
  start["trace starts"] --> head{"head sampler: keep this ID?"}
  head -- no --> drop1["not recorded"]
  head -- yes --> col["Collector"] --> tail{"tail policy: error or slow?"}
  tail -- yes --> keep["store"]
  tail -- no --> few["keep a small percentage"]
```

Tail sampling needs all spans of one trace at the same Collector.
== concepts
| Kind | Decides | Trade-off |
|---|---|---|
| Head, ratio based | at the root span | may miss rare errors |
| Parent based | follows the caller's decision | keeps traces whole |
| Tail | after the trace completes | memory and routing by trace ID |
== example
```bash
$ export OTEL_TRACES_SAMPLER=parentbased_traceidratio
$ export OTEL_TRACES_SAMPLER_ARG=0.1
$ env | grep OTEL_TRACES_SAMPLER
OTEL_TRACES_SAMPLER=parentbased_traceidratio
OTEL_TRACES_SAMPLER_ARG=0.1
```

Keeps about 10% of new traces and respects the caller's choice. A tail policy in the contrib Collector:

```yaml
processors:
  tail_sampling:
    decision_wait: 10s
    policies:
      - {name: errors, type: status_code, status_code: {status_codes: [ERROR]}}
      - {name: slow, type: latency, latency: {threshold_ms: 2000}}
      - {name: rest, type: probabilistic, probabilistic: {sampling_percentage: 5}}
```

A trace is kept if any policy says keep.
== flow
```mermaid
sequenceDiagram
  participant S as services
  participant L as load-balancing collector
  participant T as tail sampling collector
  S->>L: spans
  L->>T: all spans of one trace to one instance
  T->>T: wait decision_wait
  T->>T: apply policies, keep or drop
```
== fail
**1. Traces are stored with missing spans.**

Services decide independently. Use a parent-based sampler so children follow the root.

**2. Tail sampling keeps half a trace.**

Its spans went to different Collectors. Put a load-balancing exporter that routes by trace ID in front.

**3. Error rate computed from traces looks too low or too high.**

Sampled traces are not a fair count. Compute rates from metrics recorded before sampling.
== real
A typical starting point is 100% in development, parent-based ratio in production, and tail sampling only once someone needs "every error" and is willing to run the extra Collector tier.
== quiz
? Why can head sampling miss errors?
+ It decides before the request has finished
- It only samples successful services
- Errors are never traced
- It runs in the storage backend
= The outcome is unknown when the root span starts.
? What must be true for tail sampling to work across many Collectors?
+ All spans of a trace reach the same instance
- Every service uses gRPC
- Metrics are disabled
- The batch processor is removed
= The decision needs the whole trace in one place.

@@ 5 Metrics and log correlation
== why
Traces explain one request; metrics tell you how many are failing and since when; logs give detail. They are most useful joined: an alert from a metric, a trace from the same time and service, and that trace's ID to filter logs.

```mermaid
flowchart LR
  alert["metric alert"] --> ex["example trace (exemplar)"] --> logs["logs filtered by trace_id"] --> fix["cause"]
```

The metric instruments are counter (only goes up), up-down counter, histogram (distributions such as latency) and gauge (a current value).
== concepts
| Instrument | Use for | Do not use for |
|---|---|---|
| Counter | requests served, errors | values that fall |
| UpDownCounter | items in a queue | totals |
| Histogram | latency, sizes | unique events |
| Gauge | temperature, current value | sums over time |
== example
```python
from opentelemetry import metrics

meter = metrics.get_meter("checkout")
orders = meter.create_counter("shop.orders", unit="{order}")
latency = meter.create_histogram("shop.checkout.duration", unit="s")

orders.add(1, {"payment.method": "card"})
latency.record(0.42, {"payment.method": "card"})
```

Adding trace context to Python logs without code changes:

```bash
$ OTEL_PYTHON_LOG_CORRELATION=true opentelemetry-instrument python app.py
```

```bash
$ grep -c 'trace_id=' app.log
42
```

Log lines then include the trace and span IDs of the request being handled (the count depends on your traffic).
== flow
```mermaid
sequenceDiagram
  participant M as metrics
  participant O as on-call
  participant T as traces
  participant L as logs
  M->>O: error rate above target
  O->>T: open a failed trace from that minute
  T-->>O: failing span: payments timeout
  O->>L: search trace_id
  L-->>O: connection pool exhausted
```
== fail
**1. Logs and traces cannot be joined.**

The logs have no `trace_id`. Enable log correlation or add the current span context in the logging formatter.

**2. Percentiles look wrong.**

Histogram buckets do not suit the values. Configure bucket boundaries around your latency target.

**3. A counter graph only climbs.**

That is what a counter does. Graph its rate over time.
== real
An on-call runbook names the dashboard, the service label and the trace query, so the next person goes from alert to cause without knowing the code.
== quiz
? Which instrument records request latency?
+ Histogram
- Counter
- UpDownCounter
- Gauge only
= A histogram keeps the distribution, which percentiles need.
? What field joins a log line to its trace?
+ The trace ID
- The host name
- The log level
- The metric unit
= The trace ID is shared by every span and log of the request.

@@ 6 Finding why telemetry is missing
== why
"No data" can fail at five places: the SDK never recorded it, sampling dropped it, export failed, the Collector rejected or filtered it, or the backend query is wrong. Check them in order rather than changing several settings at once.

```mermaid
flowchart LR
  a["SDK records?"] --> b["sampled?"] --> c["export succeeds?"] --> d["Collector receives and exports?"] --> e["query correct?"]
```
== concepts
| Check | How | Good sign |
|---|---|---|
| SDK records | `OTEL_TRACES_EXPORTER=console` | spans printed |
| Collector receives | `debug` exporter | span counts in its log |
| Collector health | internal metrics | accepted rises, refused stays 0 |
| Backend | search by service name and time | traces listed |
== example
```bash
$ curl -s -o /dev/null -w '%{http_code}\n' -X POST http://otel-collector:4318/v1/traces -H 'Content-Type: application/json' -d '{"resourceSpans":[]}'
200
$ curl -s http://otel-collector:8888/metrics | grep -E 'receiver_accepted_spans|exporter_send_failed_spans'
otelcol_receiver_accepted_spans{receiver="otlp",transport="grpc"} 1520
otelcol_exporter_send_failed_spans{exporter="otlp"} 1520
```

Here the Collector accepted 1520 spans and failed to send 1520: the fault is between the Collector and the backend. Metric names can carry a `_total` suffix and extra labels depending on version and configuration.
== flow
```mermaid
sequenceDiagram
  participant Y as you
  participant A as app
  participant C as collector
  participant B as backend
  Y->>A: print spans to console
  Y->>C: compare accepted and sent counts
  Y->>B: query by service.name and time
  Y->>Y: fix the first broken stage only
```
== fail
**1. The HTTP endpoint returns 404.**

The path is wrong. OTLP/HTTP uses `/v1/traces`, `/v1/metrics` and `/v1/logs`.

**2. `send_failed` rises and the log shows a TLS or connection error.**

The exporter cannot reach the backend. Check address, port and TLS settings from the Collector host.

**3. Data appears hours in the past or future.**

The host clock is wrong. Fix time synchronisation; queries by time range will miss skewed data.
== real
Teams monitor the Collector like any other service and alert on failed exports, so missing telemetry is noticed before an incident needs it.
== quiz
? Accepted spans rise and send-failed spans rise by the same amount. Where is the fault?
+ Between the Collector and the backend
- In the application SDK
- In head sampling
- In the browser query
= The data reached the Collector, so the stages before it work.
? Which path receives traces over OTLP/HTTP?
+ /v1/traces
- /metrics
- /api/traces/v2
- /health
= Each signal has its own /v1 path.

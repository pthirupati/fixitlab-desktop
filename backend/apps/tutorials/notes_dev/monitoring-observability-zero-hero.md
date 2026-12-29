@@ 1 Metrics, logs, and traces overview
== why
Monitoring answers "is it working?"; observability lets you ask new questions about why not. Metrics are cheap numbers over time, logs are detailed events, traces follow one request across services. Each answers a different question.

```mermaid
flowchart LR
  svc["service"] --> m["metrics: how many, how slow"]
  svc --> l["logs: what happened"]
  svc --> t["traces: where the time went"]
  m --> al["alert"] --> t --> l
```
== example
Four golden signals for a web service: latency, traffic, errors, saturation.

```bash
$ curl -s localhost:8080/metrics | grep http_requests_total
http_requests_total{method="GET",code="200"} 10233
http_requests_total{method="GET",code="500"} 41
$ grep ' 500 ' access.log | tail -1
10.0.0.7 - - [02/Mar/2026:10:14:02 +0000] "GET /checkout HTTP/1.1" 500 162 "-" "curl/8.5.0"
```

The counter says errors exist and how often; the log says which request.
== fail
**1. Dashboards are green while users complain.**

You measure the server, not the user's request. Measure success and latency at the edge.

**2. Logging costs more than the service.**

Everything is logged at debug level. Sample or drop noise.

**3. Averages look fine.**

A few very slow requests hide in the mean. Use percentiles.
== real
Teams agree the handful of signals that represent the user experience and page only on those.
== quiz
? Which signal shows where time was spent across services?
+ Traces
- Metrics
- Logs only
- Uptime checks
= A trace records each step's duration.
? Name the four golden signals.
+ Latency, traffic, errors, saturation
- CPU, RAM, disk, fan
- Logs, metrics, traces, events
- DNS, TLS, HTTP, TCP
= They come from the SRE practice of watching user-facing services.

@@ 2 Prometheus scrape and PromQL
== why
Prometheus pulls metrics from HTTP endpoints at intervals and stores them as time series identified by a name and labels. Pulling means a target that stops answering is itself a signal (`up == 0`).

```mermaid
flowchart LR
  cfg["scrape_configs"] --> p["Prometheus"] -- "GET /metrics" --> t["targets"]
  p --> db["time series database"] --> q["PromQL"] --> g["Grafana / rules"]
```
== example
```bash
$ cat prometheus.yml
global: {scrape_interval: 15s}
scrape_configs:
  - job_name: web
    static_configs: [{targets: ["web-01:9100", "web-02:9100"]}]
$ promtool check config prometheus.yml
$ promtool query instant http://localhost:9090 'up{job="web"}'
up{instance="web-01:9100", job="web"} => 1 @[1760000000]
up{instance="web-02:9100", job="web"} => 0 @[1760000000]
```

Useful queries: `rate(http_requests_total[5m])` is requests per second; `sum by (code) (rate(http_requests_total[5m]))` splits by status.
== fail
**1. A target is DOWN with `connection refused`.**

The exporter is not running or listens elsewhere. Request the URL from the Prometheus host.

**2. `rate()` returns nothing.**

The range holds fewer than two samples. Use a window at least four times the scrape interval.

**3. Memory use grows without limit.**

A label has unbounded values (user IDs, full paths). Remove it.
== real
Label discipline is the main design decision: every new label value is a new series to store.
== quiz
? What does up == 0 mean?
+ Prometheus could not scrape the target
- The target has no errors
- The metric is a counter
- The alert is silenced
= up is set by Prometheus for every scrape.
? Which function turns a counter into per-second values?
+ rate
- sum
- max
- abs
= Counters only rise, so their rate is what you graph.

@@ 3 Grafana dashboards and variables
== why
A dashboard is for answering a question quickly. Variables let one dashboard serve every service or environment, instead of a copy for each that drifts.

```mermaid
flowchart LR
  var["variable $instance = label_values(up, instance)"] --> panel["panel query uses instance=~\"$instance\""] --> ds["data source"]
```
== example
Create a query variable named `instance` with `label_values(up{job="web"}, instance)`, then use it:

```bash
$ cat panel.promql
sum by (code) (rate(http_requests_total{instance=~"$instance"}[$__rate_interval]))
```

`$__rate_interval` is chosen by Grafana to suit both the zoom level and the scrape interval. Use `=~` so that selecting several values works.
== fail
**1. "No data" after selecting two values.**

The query uses `=` with a multi-value variable. Use `=~`.

**2. The graph changes shape when zooming.**

The range window is fixed. Use `$__rate_interval`.

**3. A dashboard disappears after a redeploy.**

It was only in the container's database. Provision dashboards from files in Git.
== real
A good service dashboard puts user-facing signals in the top row and resources below, and links to logs for the same instance.
== quiz
? Which matcher works with a multi-select variable?
+ =~
- =
- ==
- !=
= Grafana expands several values into a regular expression.
? How do dashboards survive rebuilding Grafana?
+ Provision them from version-controlled files or a persistent database
- Bookmark them
- Increase retention in Prometheus
- Use fewer panels
= Container storage is temporary.

@@ 4 Alertmanager routing and silences
== why
Prometheus decides that something is wrong; Alertmanager decides who hears about it. It groups related alerts, routes them by label, suppresses duplicates and honours silences during planned work.

```mermaid
flowchart LR
  rule["alert rule firing"] --> am["Alertmanager"]
  am --> g["group by alertname, service"] --> r{"route on severity"}
  r -- page --> pd["pager"]
  r -- ticket --> sl["chat or ticket"]
```
== example
```bash
$ cat alertmanager.yml
route:
  receiver: team-chat
  group_by: [alertname, service]
  group_wait: 30s
  repeat_interval: 4h
  routes:
    - matchers: ['severity="page"']
      receiver: pager
receivers:
  - name: team-chat
  - name: pager
$ amtool check-config alertmanager.yml
$ amtool silence add alertname=DiskFull instance=db-01 -d 2h -c "resize in progress" --alertmanager.url=http://localhost:9093
```

The last command prints the new silence ID. Real receivers need their integration settings.
== fail
**1. Hundreds of notifications for one outage.**

Grouping is missing or too fine. Group by service, and use inhibition so a dead node hides its service alerts.

**2. An alert fires in Prometheus and nobody is told.**

Prometheus has no `alerting.alertmanagers` entry, or a silence matches. Check both.

**3. Alerts flap on and off.**

Add a `for:` duration to the rule.
== real
Every paging alert has an owner and a runbook link; alerts that need no action are deleted.
== quiz
? Which component sends notifications?
+ Alertmanager
- The exporter
- Grafana's database
- promtool
= Prometheus evaluates rules and hands alerts over.
? What should a silence have?
+ An expiry and a comment
- No end date
- The same name as the alert only
- A new receiver
= Silences that never expire hide real problems.

@@ 5 SLOs, error budgets, and burn rates
== why
An SLO is a target such as "99.9% of requests succeed over 30 days". What remains, 0.1%, is the error budget. Burn rate is how fast it is being spent; alerting on burn rate catches fast outages quickly and slow leaks eventually, without paging for every blip.

```mermaid
flowchart LR
  sli["SLI: good / total"] --> slo["SLO 99.9%"] --> budget["budget 0.1%"] --> burn["burn rate = error ratio / 0.001"]
  burn --> page{"high over 1h and 5m?"}
```
== example
99.9% over 30 days allows 43.2 minutes of total failure. A burn rate of 14.4 spends 2% of the budget in one hour.

```bash
$ cat slo-rules.yml
groups:
- name: slo
  rules:
  - alert: CheckoutBudgetFastBurn
    expr: |
      sum(rate(http_requests_total{job="checkout",code=~"5.."}[1h])) / sum(rate(http_requests_total{job="checkout"}[1h])) > 14.4 * 0.001
      and
      sum(rate(http_requests_total{job="checkout",code=~"5.."}[5m])) / sum(rate(http_requests_total{job="checkout"}[5m])) > 14.4 * 0.001
    labels: {severity: page}
$ promtool check rules slo-rules.yml
  SUCCESS: 1 rules found
```

The short window makes the alert stop soon after the problem stops.
== fail
**1. The SLO is 100%.**

It leaves no budget, so every error is a breach and nothing can ship. Choose what users actually need.

**2. The objective is met and users are unhappy.**

The indicator counts the wrong requests, such as health checks. Measure real user operations.

**3. The budget is exhausted and nothing changes.**

No policy. Agree beforehand what pauses when it is spent.
== real
The budget is the shared argument between delivery speed and reliability work.
== quiz
? How much downtime does 99.9% over 30 days allow?
+ About 43 minutes
- About 7 hours
- About 4 seconds
- None
= 0.1% of 43,200 minutes.
? A burn rate of 1 means?
+ The budget lasts exactly the SLO window
- The service is down
- Nothing is spent
- The budget is already gone
= Spending at exactly the allowed rate.

@@ 6 Loki log aggregation
== why
Loki stores logs from many hosts and indexes only their labels, not the full text, which keeps it cheap. You select streams by label and then filter the content.

```mermaid
flowchart LR
  agent["Alloy agent on each host"] --> loki["Loki: index labels, store chunks"] --> q["LogQL"] --> g["Grafana"]
```

Promtail, the older agent, has been replaced by Grafana Alloy.
== example
```bash
$ logcli query --limit=2 '{job="nginx"} |= " 500 "'
$ logcli query 'sum by (host) (count_over_time({job="nginx"} |= " 500 " [5m]))'
```

The first prints matching lines with their labels; the second turns them into a count per host that can be graphed or alerted on. `| json` or `| logfmt` extracts fields at query time.
== fail
**1. `maximum of series (500) reached for a single query`.**

Too many distinct label values are returned. Aggregate with `sum by`.

**2. Queries are very slow.**

The label selector is too broad, or the time range too long. Narrow both before filtering text.

**3. Ingestion errors about too many streams.**

A request ID or timestamp became a label. Keep labels few and static.
== real
Use the same labels (service, environment, instance) as in metrics, so you can jump from a graph to its logs.
== quiz
? What does Loki index?
+ Labels
- Every word
- Only timestamps of errors
- Nothing at all
= Content is filtered at query time.
? Which makes a bad label?
+ request_id
- environment
- job
- host
= Unbounded values create a stream each.

@@ 7 OpenTelemetry instrumentation
== why
If each backend needs its own agent and library, changing vendor means changing code. OpenTelemetry gives one API, SDK and wire protocol (OTLP), with a Collector to route the data.

```mermaid
flowchart LR
  app["app + OTel SDK"] -- OTLP --> col["Collector"] --> prom["metrics backend"]
  col --> tempo["trace backend"]
```
== example
```bash
$ pip install opentelemetry-distro opentelemetry-exporter-otlp
$ opentelemetry-bootstrap -a install
$ export OTEL_SERVICE_NAME=checkout OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317
$ opentelemetry-instrument python app.py
```

Common libraries are now traced without code changes. The OpenTelemetry course in this library covers sampling and Collector pipelines in depth.
== fail
**1. Nothing arrives.**

Wrong endpoint or protocol: 4317 is gRPC, 4318 is HTTP.

**2. The service shows as unknown_service.**

Set `OTEL_SERVICE_NAME`.

**3. Traces break between services.**

One side does not propagate context.
== real
Platform teams publish a base configuration so every service reports the same resource attributes.
== quiz
? What is OTLP?
+ The OpenTelemetry wire protocol
- A log format for nginx
- A Prometheus query language
- An alerting rule
= It carries traces, metrics and logs.
? Which variable names the service?
+ OTEL_SERVICE_NAME
- SERVICE
- OTEL_PORT
- APP_ID
= It sets the service.name attribute.

@@ 8 On-call runbooks and incident response
== why
During an incident people think badly. A runbook states what to check and do; an incident process states who decides, who communicates and when to escalate. Restoring service comes before finding the root cause.

```mermaid
flowchart LR
  a["alert"] --> ack["acknowledge"] --> sev{"severity"} --> mit["mitigate: roll back, fail over, scale"] --> ver["verify with user-facing signal"] --> rev["blameless review"]
```
== example
A runbook entry short enough to use at 3 a.m.:

```bash
$ cat runbooks/checkout-5xx.md
Alert: CheckoutBudgetFastBurn
Check:  kubectl -n shop get pods ; kubectl -n shop logs deploy/checkout --tail=50
Was there a release in the last hour?  kubectl -n shop rollout history deploy/checkout
Mitigate:  kubectl -n shop rollout undo deploy/checkout
Verify:  error ratio below 0.1% for 10 minutes
Escalate after 15 minutes: payments on-call
```
== fail
**1. Several people change things at once.**

No incident lead. Name one; others report to them.

**2. Evidence is gone by the time of review.**

Services were restarted before logs were saved. Capture first when it costs seconds.

**3. The same incident returns.**

Review actions have no owner or date.
== real
Teams practise with exercises, and every incident ends with at least one change to an alert, runbook or system.
== quiz
? First priority during an outage?
+ Restore service for users
- Find the person responsible
- Write the report
- Upgrade everything
= Root cause analysis follows mitigation.
? What makes a review blameless?
+ It examines how the system allowed the mistake
- No notes are taken
- Only managers attend
- It skips the timeline
= People report honestly when not punished.

@@ 9 Capacity planning from metrics
== why
Running out of disk, memory or connections is usually visible weeks earlier in the trend. Capacity planning compares growth with limits and lead time.

```mermaid
flowchart LR
  use["usage over weeks"] --> trend["trend and peaks"] --> lim["hard limit"] --> date["date it will be hit"] --> act["order or scale before lead time"]
```
== example
```bash
$ cat capacity.promql
# filesystem full within 4 days at the last 6 hours' rate
predict_linear(node_filesystem_avail_bytes{mountpoint="/"}[6h], 4*24*3600) < 0
# 95th percentile CPU busy fraction over a week
quantile_over_time(0.95, (1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m])))[7d:5m])
```

A straight-line prediction is rough: it misses weekly cycles and sudden steps. Use it as a prompt to look, not as a forecast.
== fail
**1. Planned on averages, failed at the peak.**

Use peak or high percentiles, including seasonal peaks.

**2. CPU is low but requests queue.**

Another limit is binding: connections, threads, disk or a quota. Measure saturation of each.

**3. No history for last year's peak.**

Retention was short. Keep downsampled long-term data.
== real
A monthly review lists each service's tightest limit and the date it would be reached.
== quiz
? What does predict_linear do?
+ Extrapolates a straight line from recent samples
- Forecasts weekly patterns
- Reduces cardinality
- Sends an alert
= It fits a simple linear trend.
? Plan capacity against?
+ Peaks, with headroom
- The monthly average
- Night-time usage
- The newest sample only
= Failures happen at the peak.

@@ 10 Observability in Kubernetes
== why
Pods come and go, so monitoring must discover targets automatically and keep logs after a pod is gone. Node exporters report machines, kube-state-metrics reports object state, and the kubelet reports container usage.

```mermaid
flowchart LR
  ne["node-exporter"] --> p["Prometheus"]
  ksm["kube-state-metrics"] --> p
  kubelet["kubelet / cAdvisor"] --> p
  sm["ServiceMonitor"] -. tells what to scrape .-> p
  logs["agent DaemonSet"] --> loki["log store"]
```
== example
```bash
$ kubectl top pod -n shop
NAME                        CPU(cores)   MEMORY(bytes)
checkout-6f7d9c8b5-8kq2m    120m         210Mi
$ kubectl get servicemonitors -A
$ kubectl get events -n shop --sort-by=.lastTimestamp | tail -3
$ kubectl logs -n shop checkout-6f7d9c8b5-8kq2m --previous
```

`kubectl top` needs metrics-server. `--previous` shows the log of the container that just crashed. Events are kept only for a short time, so ship them if you need history.
== fail
**1. A ServiceMonitor is ignored.**

Its labels do not match the Prometheus object's `serviceMonitorSelector`.

**2. A pod restarts with `OOMKilled`.**

It exceeded its memory limit. Compare working set with the limit and fix the leak or raise the limit.

**3. Logs vanish after a redeploy.**

They lived only on the node. Collect them centrally.
== real
The standard starting point is the kube-prometheus-stack chart plus a log agent, then service-specific SLOs on top.
== quiz
? Which component exposes the state of Kubernetes objects as metrics?
+ kube-state-metrics
- metrics-server
- etcd-backup
- kube-proxy
= metrics-server only provides current CPU and memory.
? How do you read the log of a crashed container?
+ kubectl logs --previous
- kubectl top
- kubectl get svc
- kubectl drain
= It shows the previous instance.

@@ prometheus-grafana-zero-hero-m01-metrics-model-and-promql-basics
summary: Series, labels and the four metric types, and how to ask PromQL for rates and totals that are correct.
minutes: 30
== overview
Prometheus collects **metrics**: numbers sampled over time. A **time series** is one metric name plus one exact set of label key and value pairs, such as `http_requests_total{method="GET", code="200"}`. Each sample is a timestamp and a floating point value (or a native histogram).

The model answers questions about many things at once: how many requests per second, what share failed, which instance is different. **PromQL** selects series by label and computes over them.

Metrics are aggregates. They tell you that 2 percent of requests failed, not which user's request or why; that needs logs or traces. They also suit values with a bounded set of labels. Putting a user ID, email address or full URL in a label creates a new series for every value and can exhaust the server's memory.
== how
The server **pulls**: on each scrape interval it requests `/metrics` over HTTP from every target and stores what it reads. It adds `job` and `instance` labels, and records `up` as 1 or 0 for the scrape itself.

New samples go into an in-memory head block protected by a write-ahead log, and are later written to immutable blocks on local disk. An index maps each label pair to the series that carry it, which is why matching on labels is fast and why the number of active series drives memory use.

| Type | Behaviour | Typical query |
|---|---|---|
| Counter | only increases, resets to 0 on restart | `rate()`, `increase()` |
| Gauge | goes up and down | the value itself, `avg_over_time()` |
| Histogram | counts observations in buckets (`_bucket`, `_sum`, `_count`) | `histogram_quantile()` |
| Summary | quantiles computed by the client | read directly; quantiles cannot be merged |

A selector like `metric{a="b"}` returns an **instant vector**: the latest sample of each series. Adding `[5m]` returns a **range vector**, all samples in the window, which functions such as `rate` turn back into an instant vector. Matchers are `=`, `!=`, `=~` and `!~`; regex matchers are fully anchored.

> [!GOTCHA] Apply `rate` before `sum`, never after. Summing raw counters first hides each instance's restart, so the reset is read as a huge jump.
== diagram flow | From application to answer
Instrumentation :: the application counts events in memory
Scrape :: Prometheus pulls /metrics on an interval
TSDB :: samples are appended to series identified by labels
PromQL :: selectors and functions compute the answer
== walkthrough
Look at the raw exposition text, then query it: first the current value, then a per second rate.
== example What a target exposes
```bash
$ curl -s http://localhost:8080/metrics | grep http_requests_total
# HELP http_requests_total Requests handled.
# TYPE http_requests_total counter
http_requests_total{code="200",method="GET"} 10482
http_requests_total{code="500",method="GET"} 17
```
== example Query the stored series
`promtool` talks to the running server.
```bash
$ promtool query instant http://localhost:9090 'http_requests_total{job="api"}'
http_requests_total{code="200", instance="localhost:8080", job="api", method="GET"} => 10482 @[1767000000.000]
http_requests_total{code="500", instance="localhost:8080", job="api", method="GET"} => 17 @[1767000000.000]
```
== example Error ratio from two counters
```bash
$ promtool query instant http://localhost:9090 'sum(rate(http_requests_total{code=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))'
{} => 0.0016 @[1767000015.000]
```
== fail rate returns an empty result
cause: The range is shorter than two scrape intervals, so the window holds fewer than two samples.
fix: Use a range of at least four times the scrape interval, for example 2m for a 30 second scrape.
check: promtool query instant http://localhost:9090 'count_over_time(http_requests_total{code="200"}[30s])'
```output
{code="200", instance="localhost:8080", job="api", method="GET"} => 1 @[1767000000.000]
```
== fail A query returns nothing although the metric exists
cause: A label value differs in case or spelling, or a regex such as code=~"5" was expected to match a substring although regexes are anchored.
fix: List the real values and write the matcher to match the whole value, such as 5.. for all server errors.
check: curl -s http://localhost:9090/api/v1/label/code/values
```output
{"status":"success","data":["200","500","503"]}
```
== fail Prometheus memory climbs until it is killed
cause: A label with unbounded values, such as a request ID, creates a new series per value.
fix: Remove the label in the application, or drop it with metric_relabel_configs, and put that detail in logs.
check: curl -s http://localhost:9090/api/v1/status/tsdb | jq -c '.data.seriesCountByMetricName[0]'
```output
{"name":"http_requests_total","value":812443}
```
== practice
Start Prometheus scraping itself. Write queries for: the number of scrape targets that are up, HTTP requests per second by `handler`, and the 95th percentile of `prometheus_http_request_duration_seconds`. Success: all three return data, and you can say for each whether the metric involved is a gauge, counter or histogram.
== real
Teams agree naming rules (`_total` for counters, base units such as seconds and bytes) and review new labels, because one careless label can multiply storage overnight. Since Prometheus 3.8 native histograms are stable and can replace fixed bucket layouts with one series of finer resolution, but they must be enabled in scrape configuration and supported by the client library.
== takeaways
- A series is a metric name plus its exact label set; series count drives cost.
- Counters are read with `rate` or `increase`, gauges as they are.
- Rate each series first, then aggregate.
- Unbounded label values belong in logs, not metrics.

> [!TIP] When a number looks wrong, drop the functions and look at the raw selector first; the labels you see there explain most surprises.
== quiz
? Why is user_id a poor metric label?
+ Every distinct user creates a new series that must be indexed and held in memory
- Label values may not contain digits
- PromQL cannot group results by a label it did not define
- Scrapes are limited to one label per metric
= Cardinality multiplies with each distinct value.
? What should you use to see requests per second from a counter?
+ rate over a range of several scrape intervals
- The counter's current value divided by the scrape interval
- max_over_time of the counter
- delta applied to the sum of all instances
= rate handles counter resets and normalises to per second.
? Why is sum(rate(x[5m])) preferred to rate(sum(x)[5m:])?
+ Each series keeps its own reset handling before being added
- sum cannot be applied to counters at all
- The first form reads fewer labels from the index
- The second form only works with gauges named total
= Summing first mixes restarts into the total.
? A selector uses code=~"50" and returns nothing while 500 exists. Why?
+ Regex matchers must match the entire label value
- Regex matchers only work on the job label
- Status codes are stored as numbers that regexes skip
- The counter has reset since the last scrape
= PromQL anchors regular expressions at both ends.
? Which signal tells you Prometheus could not scrape a target?
+ up has the value 0 for that instance
- The counter values turn negative
- A new label named error appears on all series
- The scrape interval doubles
= up is written for every scrape attempt.
@@ prometheus-grafana-zero-hero-m02-exporters-and-service-discovery
summary: Get metrics out of hosts and third party software, and let Prometheus find targets and relabel them automatically.
minutes: 35
== overview
Not every system exposes Prometheus metrics. An **exporter** is a small program that reads a system's own statistics and serves them on `/metrics`: node_exporter for Linux hosts, blackbox_exporter to probe URLs and ports from outside, and others for databases and hardware.

**Service discovery** keeps the target list current. Instead of editing addresses by hand, Prometheus asks a source such as Kubernetes, EC2, Consul or a file what exists, and **relabeling** turns the answers into the targets and labels you want.

Instrument your own code directly with a client library instead of writing an exporter for it. For short batch jobs that end before a scrape, the Pushgateway can hold a final result; it is not a general way to push metrics, since it keeps serving old values until they are deleted and `up` then describes the gateway, not the job.
== how
Each discovery mechanism produces targets carrying `__meta_*` labels describing them. `relabel_configs` runs before the scrape: it can keep or drop targets, rewrite `__address__`, and copy metadata into permanent labels. Labels starting with `__` are removed afterwards. `metric_relabel_configs` runs after the scrape, on each sample, and is used to drop noisy metrics.

A scrape has a timeout (10 seconds by default) and stores samples with the scrape time. When a series disappears from a target, Prometheus marks it stale so queries stop returning it instead of repeating the last value.

| Discovery | Source of truth | Fits |
|---|---|---|
| `static_configs` | the config file | a few fixed hosts |
| `file_sd_configs` | JSON or YAML files watched for changes | inventory generated by another tool |
| `kubernetes_sd_configs` | Kubernetes API | pods, services, nodes |
| `ec2_sd_configs` and similar | cloud provider API | virtual machines |

For probing, the blackbox exporter needs the URL as a parameter. Relabeling moves the listed address into `__param_target`, keeps it as `instance` and points `__address__` at the exporter.

> [!GOTCHA] A dropped target does not appear as down. It vanishes, so an alert on `up == 0` stays silent. Alert on `absent()` or on the expected target count too.
== diagram flow | How a discovered object becomes a target
Discovery :: returns objects with __meta_ labels
relabel_configs :: keeps, drops and renames before scraping
Scrape :: HTTP request to __address__ and the metrics path
metric_relabel_configs :: filters individual samples
Storage :: series saved with the final labels
== walkthrough
Expose host metrics, discover hosts from a file with a relabel rule, and probe a web page.
== example Read host metrics from node_exporter
```bash
$ curl -s http://web1:9100/metrics | grep -E '^node_filesystem_avail_bytes\{.*mountpoint="/"'
node_filesystem_avail_bytes{device="/dev/sda1",fstype="ext4",mountpoint="/"} 2.1474836e+10
```
== example File based discovery with relabeling
`targets/web.yml` contains `- targets: ['web1:9100','web2:9100']` with `labels: {env: prod}`. The rule makes `instance` the host without its port.
```yaml
scrape_configs:
  - job_name: node
    file_sd_configs:
      - files: ['targets/*.yml']
    relabel_configs:
      - source_labels: [__address__]
        regex: '([^:]+):\d+'
        target_label: instance
        replacement: '$1'
```
== example Probe a URL through the blackbox exporter
```bash
$ curl -s 'http://localhost:9115/probe?module=http_2xx&target=https://shop.example.com' | grep -E '^probe_(success|http_status_code|duration_seconds) '
probe_duration_seconds 0.184
probe_http_status_code 200
probe_success 1
```
== fail Target is DOWN with context deadline exceeded
cause: The exporter did not answer within the scrape timeout, because of a firewall, an overloaded host or a slow collector.
fix: Check connectivity from the Prometheus host, disable the slow collector or raise scrape_timeout for that job.
check: curl -s http://localhost:9090/api/v1/targets | jq -r '.data.activeTargets[] | select(.health=="down") | [.scrapeUrl, .lastError] | @tsv'
```output
http://web2:9100/metrics	Get "http://web2:9100/metrics": context deadline exceeded
```
== fail A new host never appears on the Targets page
cause: A keep rule in relabel_configs drops it because the metadata it matches is missing or spelled differently.
fix: Open the Service Discovery page to see the discovered labels and dropped targets, then correct the label on the object or the regex.
check: curl -s 'http://localhost:9090/api/v1/targets?state=dropped' | jq '.data.droppedTargets[0].discoveredLabels'
```output
{
  "__address__": "web3:9100",
  "env": "production",
  "job": "node",
  ...
}
```
== fail Configuration reload is rejected
cause: The YAML has a wrong indentation or an unknown field, and Prometheus keeps running the previous configuration.
fix: Validate the file before reloading and watch prometheus_config_last_reload_successful.
check: promtool check config prometheus.yml
```output
Checking prometheus.yml
  FAILED: parsing YAML file prometheus.yml: yaml: unmarshal errors:
  line 4: field relabel_config not found in type config.ScrapeConfig
```
== practice
Run node_exporter on two machines or containers and discover them with `file_sd_configs`. Add a third target by editing only the targets file, without reloading Prometheus. Then add a `drop` rule for `env="test"`. Success: the new host appears on its own, the dropped one is listed under dropped targets, and every `instance` label has no port.
== real
In clouds and clusters, discovery driven by tags or annotations means a new machine is monitored without a ticket, and an untagged one is silently not. Teams therefore compare discovered counts with inventory. Exporters run next to what they measure and need the same care as other software: pinned versions, limited database privileges and no exposure to the public internet.
== takeaways
- Exporters translate a system's statistics into the exposition format.
- `relabel_configs` shapes targets; `metric_relabel_configs` shapes samples.
- A dropped target produces no `up` series at all.
- Validate configuration before every reload.

> [!TIP] Use the Service Discovery page while writing relabel rules; it shows each target's labels before and after, which removes the guesswork.
== quiz
? Which stage can drop a whole target before any request is made?
+ relabel_configs
- metric_relabel_configs
- recording rules
- the Alertmanager route
= Target relabeling happens before the scrape.
? A short nightly job should report when it last succeeded. What fits?
+ Push the result to a Pushgateway that Prometheus scrapes
- Add the job's address to static_configs
- Increase the scrape interval to 24 hours
- Probe the job with the blackbox exporter while it is idle
= The job may end before any scrape, so the gateway holds the value.
? A host was filtered out by a keep rule. What does up show for it?
+ Nothing, because no series exists for a target that is not scraped
- 0 until the rule is removed
- 1 with a label saying dropped
- The value of the last successful scrape, forever
= up is recorded only for scraped targets.
? Why does a blackbox job rewrite __address__?
+ Prometheus must call the exporter, passing the probed URL as a parameter
- The probed website must receive the scrape directly
- The label is required to store histograms
- It encrypts the target URL in storage
= The listed address is what to probe, not what to scrape.
? After a bad edit the server still scrapes as before. Why?
+ The reload failed, so the previous configuration remains active
- Prometheus applies changes only after a day
- Discovery files override the whole configuration
- The write-ahead log replays old configuration
= A rejected configuration is not loaded.
@@ prometheus-grafana-zero-hero-m03-recording-rules-and-alerting
summary: Precompute expensive expressions, write alerting rules that do not flap, and unit test both with promtool.
minutes: 35
== overview
Rules are PromQL expressions that Prometheus evaluates on a schedule. A **recording rule** stores the result as a new series, so dashboards and alerts read a cheap precomputed value. An **alerting rule** turns every series returned by its expression into an alert and sends it to Alertmanager.

Record expressions that are slow or repeated in several places. Alert on conditions that need a person to act, preferably symptoms users feel. An expression that fires daily and is ignored is worse than none, because it trains people to skip the channel.

Do not record everything: each rule adds series and evaluation work. A recording rule also does not fill in the past; its series starts when the rule is added, unless you backfill with `promtool tsdb create-blocks-from rules`.
== how
Rules are listed in files named by `rule_files` and organised in **groups**. Rules in one group run in order at the group's interval, so a later rule can read an earlier one. Different groups run independently.

An alert is **inactive**, then **pending** while the expression returns it but `for` has not elapsed, then **firing**. If the series is missing from one evaluation the pending timer starts again. `keep_firing_for` holds a firing alert for a while after the condition clears, which reduces flapping. Prometheus re-sends firing alerts to Alertmanager; delivery to people is Alertmanager's job.

| Field | Purpose |
|---|---|
| `expr` | series that exist are alerts |
| `for` | how long it must hold |
| `keep_firing_for` | how long to hold after it clears |
| `labels` | used for routing and grouping |
| `annotations` | human text, templated with `$labels` and `$value` |

Recorded series are conventionally named `level:metric:operations`, for example `job:http_requests:rate5m`.

> [!GOTCHA] An alert expression returns nothing when its metric disappears entirely. `up == 0` cannot fire for a job with no targets; pair it with `absent(up{job="api"})`.
== diagram flow | Life of an alerting rule
Evaluate :: the group runs the expression each interval
Pending :: the series is returned but for has not passed
Firing :: the alert is sent to Alertmanager
Resolved :: the series is no longer returned
== walkthrough
One rule file records an error ratio and alerts on it. Validate it, then test its timing without waiting for real errors.
== example Recording and alerting rules
Save as `rules/api.yml`.
```yaml
groups:
  - name: api
    interval: 30s
    rules:
      - record: job:http_errors:ratio_rate5m
        expr: |
          sum by (job) (rate(http_requests_total{code=~"5.."}[5m]))
          / sum by (job) (rate(http_requests_total[5m]))
      - alert: HighErrorRatio
        expr: job:http_errors:ratio_rate5m > 0.05
        for: 5m
        keep_firing_for: 5m
        labels:
          severity: critical
        annotations:
          summary: "{{ $labels.job }} error ratio {{ $value | humanizePercentage }}"
```
== example Unit test the alert
Save as `rules/api_test.yml`. Input values expand as start+step x count.
```yaml
rule_files: [api.yml]
evaluation_interval: 30s
tests:
  - interval: 1m
    input_series:
      - series: 'http_requests_total{job="api",code="500"}'
        values: '0+10x20'
      - series: 'http_requests_total{job="api",code="200"}'
        values: '0+90x20'
    alert_rule_test:
      - eval_time: 15m
        alertname: HighErrorRatio
        exp_alerts:
          - exp_labels: {job: api, severity: critical}
            exp_annotations: {summary: "api error ratio 10%"}
```
== example Validate the rules and run the test
```bash
$ promtool check rules rules/api.yml
Checking rules/api.yml
  SUCCESS: 2 rules found
$ promtool test rules rules/api_test.yml
Unit Testing:  rules/api_test.yml
  SUCCESS
```
== fail Alert stays pending and never fires
cause: The expression drops out for single evaluations, for instance with a short rate window on a spiky error, which restarts the for timer.
fix: Use a longer rate window or a shorter for, so brief gaps do not reset the alert.
check: curl -s http://localhost:9090/api/v1/alerts | jq -c '.data.alerts[] | [.labels.alertname, .state, .activeAt]'
```output
["HighErrorRatio","pending","2026-12-29T10:14:30Z"]
```
== fail Rule group evaluations are being missed
cause: The group takes longer to evaluate than its interval.
fix: Split the group, record intermediate results and narrow selectors.
check: curl -s http://localhost:9090/metrics | grep '^prometheus_rule_group_iterations_missed_total'
```output
prometheus_rule_group_iterations_missed_total{rule_group="/etc/prometheus/rules/api.yml;api"} 37
```
== fail Alerts fire in Prometheus but Alertmanager shows none
cause: No alertmanagers are configured in the alerting section, or Prometheus cannot reach them.
fix: Add the alerting.alertmanagers block with the right address and reload.
check: curl -s http://localhost:9090/api/v1/alertmanagers | jq .data.activeAlertmanagers
```output
[]
```
== practice
Add the rule file to a server scraping a test service. Extend the unit test with a case at `eval_time: 3m` expecting `exp_alerts: []`. Success: both tests pass, and after causing real errors you see the alert go pending and then firing on the Alerts page.
== real
Rule files live in the application's or platform team's repository, and CI runs `promtool check rules` and the unit tests. Each paging alert carries a runbook link in its annotations. The recurring problem at scale is heavy rules that evaluate slowly and lag behind, so teams monitor rule evaluation duration and missed iterations like any other production signal.
== takeaways
- Recording rules trade a little storage for fast repeated queries.
- Every series returned by an alert expression is one alert.
- `for` delays firing and `keep_firing_for` delays resolving.
- Test timing with `promtool test rules` before relying on it.

> [!TIP] Put a recorded ratio and its alert in the same group, record first, so the alert reads the value computed in that same pass.
== quiz
? What creates separate alerts for two failing jobs from one rule?
+ The expression returns one series per job
- Each job needs its own rule file
- Alertmanager splits a single alert by hostname
- The for duration is divided between the jobs
= Each returned series is an alert with its labels.
? A new recording rule's graph is empty for last week. Why?
+ The series is only produced from the moment the rule started evaluating
- Recording rules keep one hour of history
- Recorded names cannot be queried over long ranges
- The rule needs a for clause to store history
= Rules do not backfill on their own.
? What does for: 5m mean?
+ The alert must be returned at every evaluation for five minutes before firing
- The expression looks at the last five minutes of data
- Notifications repeat every five minutes
- The alert resolves five minutes after it fired
= It is a persistence requirement, separate from range selectors.
? Why can up == 0 miss a total disappearance of a job?
+ With no targets there is no up series to compare
- The comparison only works on counters
- Alertmanager drops alerts with value 0
- up is reset when the server reloads
= absent() is needed to detect missing series.
? How do you verify alert timing without breaking production?
+ Write input series and expected alerts for promtool test rules
- Lower the threshold to zero on the live server
- Restart Prometheus and watch the logs
- Delete the metric and wait for the alert
= Unit tests simulate time and samples.
@@ prometheus-grafana-zero-hero-m04-grafana-dashboards-and-variables
summary: Turn Prometheus data into service dashboards with correct rate windows, histogram quantiles and label driven variables.
minutes: 30
== overview
Grafana is the usual display for Prometheus. The skill is less in clicking panels together than in choosing queries that stay correct when the reader zooms, filters or looks at a long range.

A practical service dashboard follows the RED method: **Rate** of requests, **Errors** and **Duration**. For resources such as CPU or disks, USE (utilisation, saturation, errors) fits better. Variables for job and instance let one definition serve every service that exposes the same metric names.

Grafana is not where metrics are kept or computed permanently. If a panel needs a heavy expression, move it to a recording rule. The Prometheus expression browser is enough for one-off checks; build a dashboard only for questions asked repeatedly.
== how
For each panel Grafana sends a **range query** with a start, end and step. Prometheus evaluates the expression once per step. The range selector inside the expression is independent of the step: if the step is larger than the range, samples between evaluations are never looked at.

`$__rate_interval` solves this. It is at least four times the datasource's configured scrape interval and grows with the step, so `rate` windows always overlap enough. Set **Scrape interval** in the datasource to match Prometheus.

| Panel need | Query pattern | Note |
|---|---|---|
| Traffic | `sum by (route) (rate(x_total[$__rate_interval]))` | stack to show the total |
| Error ratio | errors rate divided by all rate | unit percent (0.0-1.0) |
| Latency | `histogram_quantile(0.95, sum by (le) (rate(x_bucket[$__rate_interval])))` | keep `le` in the aggregation |
| Current value | instant query in a stat panel | avoids averaging the range |

Variables use `label_values(metric, label)`. The legend format `{{route}}` names series by label. A heatmap panel over bucket rates shows the whole latency distribution, which a single percentile hides.

> [!GOTCHA] Percentiles cannot be averaged. Aggregate the buckets with `sum by (le)` and then compute the quantile; averaging each instance's p95 gives a number that describes no request.
== diagram layers | RED dashboard rows
Rate :: requests per second by route
Errors :: share of responses with a 5xx code
Duration :: p50, p95 and a heatmap of buckets
Resources :: CPU and memory of the instances behind the service
== walkthrough
Check the latency query and variable values against Prometheus before putting them in a panel, then provision the panel.
== example Verify the percentile query
```bash
$ promtool query instant http://localhost:9090 'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{job="api"}[5m])))'
{} => 0.4375 @[1767000000.000]
```
== example Latency panel definition
Both queries use the dashboard's `$job` variable; the panel unit is seconds.
```json
{
  "type": "timeseries",
  "title": "Latency",
  "fieldConfig": {"defaults": {"unit": "s"}},
  "targets": [
    {"refId": "A", "legendFormat": "p95",
     "expr": "histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{job=\"$job\"}[$__rate_interval])))"},
    {"refId": "B", "legendFormat": "p50",
     "expr": "histogram_quantile(0.5, sum by (le) (rate(http_request_duration_seconds_bucket{job=\"$job\"}[$__rate_interval])))"}
  ]
}
```
== example Check which buckets exist
Quantiles can only be estimated within these bounds.
```bash
$ curl -sG http://localhost:9090/api/v1/label/le/values --data-urlencode 'match[]=http_request_duration_seconds_bucket{job="api"}'
{"status":"success","data":["+Inf","0.1","0.25","0.5","1.0","2.5","5.0"]}
```
== fail histogram_quantile returns nothing
cause: The aggregation removed the le label, so the function has no buckets to interpolate.
fix: Include le in the by clause.
check: promtool query instant http://localhost:9090 'sum(rate(http_request_duration_seconds_bucket{job="api"}[5m]))'
```output
{} => 1204.5 @[1767000000.000]
```
== fail p99 is a flat line at the largest finite bucket
cause: More than one percent of requests exceed the highest finite bucket, so the estimate is capped at that bound.
fix: Add larger buckets in the application, or move to native histograms, so slow requests can be told apart.
check: promtool query instant http://localhost:9090 '1 - sum(rate(http_request_duration_seconds_bucket{le="5.0"}[5m])) / sum(rate(http_request_duration_seconds_count[5m]))'
```output
{} => 0.031 @[1767000000.000]
```
== fail Variable drop-down is empty
cause: The variable query names a metric that does not exist in the time range or in the selected datasource.
fix: Query a metric that every target exposes, such as up, and confirm the datasource.
check: curl -sG http://localhost:9090/api/v1/label/job/values --data-urlencode 'match[]=up'
```output
{"status":"success","data":["api","node"]}
```
== practice
Build a RED dashboard for one service with a `job` variable. Add artificial latency to a fraction of requests. Success: the p95 panel and the heatmap show the slow group while p50 hardly moves, and changing `job` updates every panel.
== real
Teams generate a standard RED dashboard for every service from the same template, which works only when services use the same metric and label names, so the naming convention is agreed first. Long range panels on raw buckets become slow, and recording rules for the bucket rates (`sum by (le, job)`) are the usual remedy.
== takeaways
- Use `$__rate_interval` for every `rate` in a panel.
- Keep `le` when aggregating histogram buckets.
- Percentile accuracy is limited by bucket boundaries.
- Standard metric names make one dashboard serve many services.

> [!TIP] Show p50 next to p95: the gap between them tells whether everyone is slow or only a tail.
== quiz
? Why keep le in sum by (...) before histogram_quantile?
+ The function needs the bucket boundaries to estimate the quantile
- le holds the request route that the legend shows
- Without it the rate function cannot detect resets
- Grafana uses le to choose the panel colour
= le identifies each bucket's upper bound.
? Average of per instance p95 values is 300 ms. What can you conclude about the service p95?
+ Little, because percentiles from different sources cannot be averaged
- It is exactly 300 ms
- It is always below 300 ms
- It equals 300 ms multiplied by the instance count
= Aggregate buckets first.
? What problem does $__rate_interval prevent?
+ Rate windows too small to contain enough samples when zoomed in
- Variables losing their value on refresh
- Queries running against the wrong datasource
- Legends repeating the metric name
= It scales with the step but never drops below four scrape intervals.
? p99 sits exactly on the top finite bucket. What does it suggest?
+ Many requests are slower than the largest bucket boundary
- The service always answers in exactly that time
- The scrape interval is too short
- The counter has overflowed
= The estimate cannot exceed the highest finite bound.
? When should a dashboard expression become a recording rule?
+ When it is slow to run and used repeatedly
- When it uses a variable for the job
- When the panel is a stat panel
- When the metric is a gauge
= Precomputation pays off for expensive repeated queries.
@@ prometheus-grafana-zero-hero-m05-alertmanager-routing
summary: Route, group, inhibit and silence alerts so the right team gets one useful notification.
minutes: 35
== overview
Prometheus decides that something is wrong; **Alertmanager** decides who hears about it and how often. It removes duplicates, groups related alerts into one message, routes by label, suppresses alerts that are only consequences of others, and accepts silences during planned work.

Without it, a failing database could produce two hundred messages, one for every service that depends on it. With good grouping and inhibition the on-call engineer gets one page naming the database.

Alertmanager is not a ticket system or an escalation scheduler. Rotations, acknowledgement and escalation belong to tools such as PagerDuty or similar services that receive its webhooks. It also cannot improve a bad alert rule: routing noise to a different channel only moves the noise.
== how
Configuration is a **tree of routes**. An alert enters at the root and descends into the first child whose matchers match; with `continue: true` it also tries later siblings. The deepest match determines the receiver, and unset options are inherited from the parent.

`group_by` puts alerts with the same values into one notification. `group_wait` delays the first message so related alerts can join, `group_interval` paces updates when the group changes, and `repeat_interval` re-sends an unchanged group.

**Inhibition** mutes target alerts while a source alert fires, if the labels listed in `equal` match. **Silences** mute by matchers for a set period and are created at runtime. In a cluster, Alertmanager replicas gossip silences and notification state; every Prometheus must send to all replicas, not through a load balancer.

| Timer | Default | Effect |
|---|---|---|
| `group_wait` | 30s | wait before first notification of a new group |
| `group_interval` | 5m | wait before notifying changes to the group |
| `repeat_interval` | 4h | reminder for unchanged firing alerts |

> [!GOTCHA] Inhibition with `equal` on a label that neither alert has still matches, because two missing labels are equal. Make sure the labels you list exist.
== diagram flow | What happens to an incoming alert
Deduplicate :: identical label sets from replicas become one
Inhibit and silence :: muted alerts are held back
Route :: matchers select a branch and receiver
Group :: alerts with equal group_by values are batched
Notify :: the integration sends and later repeats
== walkthrough
Write a two team routing tree, check it offline, ask which receiver a label set reaches, then silence one instance.
== example Routing tree with inhibition
Save as `alertmanager.yml`.
```yaml
route:
  receiver: platform-chat
  group_by: [alertname, cluster]
  routes:
    - matchers: ['team="payments"', 'severity="critical"']
      receiver: payments-pager
      repeat_interval: 1h
receivers:
  - name: platform-chat
    webhook_configs:
      - url: http://chat-bridge.example.com/platform
  - name: payments-pager
    pagerduty_configs:
      - routing_key_file: /etc/alertmanager/payments.key
inhibit_rules:
  - source_matchers: ['alertname="DatabaseDown"']
    target_matchers: ['severity="warning"']
    equal: [cluster]
```
== example Validate and test the routes
```bash
$ amtool check-config alertmanager.yml
Checking 'alertmanager.yml'  SUCCESS
Found:
 - global config
 - route
 - 1 inhibit rules
 - 2 receivers
 - 0 templates
$ amtool config routes test --config.file=alertmanager.yml team=payments severity=critical
payments-pager
```
== example Silence during maintenance
The command prints the silence ID.
```bash
$ amtool silence add --alertmanager.url=http://localhost:9093 instance="db2:9100" --duration=2h --comment="disk replacement" --author=ana
7d8f2b1c-0000-4000-8000-000000000001
```
== fail Payments alerts arrive in the platform channel
cause: The alert's labels do not satisfy all matchers, for example severity is page instead of critical, so it stays at the root receiver.
fix: Align the labels set by alert rules with the route matchers and test each combination.
check: amtool config routes test --config.file=alertmanager.yml team=payments severity=page
```output
platform-chat
```
== fail Hundreds of separate messages for one outage
cause: group_by includes a label that is unique per alert, such as instance, or is set to '...', which disables grouping.
fix: Group by the labels that describe the incident, such as alertname and cluster.
check: amtool config show --alertmanager.url=http://localhost:9093 | grep group_by
```output
  group_by: ['alertname', 'instance']
```
== fail Notifications are duplicated with two Alertmanager replicas
cause: The replicas did not form a cluster, so neither knows what the other sent.
fix: Start each with --cluster.peer pointing at the others and allow the cluster port over TCP and UDP.
check: curl -s http://localhost:9093/api/v2/status | jq .cluster.status,'(.cluster.peers|length)'
```output
"ready"
1
```
== practice
Using the configuration above and `amtool alert add`, create a `DatabaseDown` alert and a warning with the same `cluster`, then a warning in another cluster. Success: the first warning shows as inhibited, the second notifies, and a silence you add appears in `amtool silence query` and expires on time.
== real
Organizations route on `team` and `severity`, keep a catch-all receiver that someone actually reads, and require a comment and author on silences. Long silences hide real failures, so review them. The routing file is tested in CI with `amtool config routes test --verify.receivers`, which fails the build when a label set would reach the wrong team.
== takeaways
- The route tree matches labels; the first matching child wins unless `continue` is set.
- Grouping decides message count; the three timers decide pace.
- Inhibition hides consequences while the cause is firing.
- Replicas need clustering and must each receive every alert.

> [!TIP] Draw the tree with `amtool config routes show` after every change; a misplaced indentation is obvious there.
== quiz
? Which setting combines alerts from many instances into one message?
+ group_by without the instance label
- repeat_interval set to zero
- continue set to true on the root route
- A silence matching every instance
= Alerts sharing the grouped label values are batched.
? Why should Prometheus send to every Alertmanager replica rather than a load balancer?
+ Each replica needs all alerts so clustering can deduplicate and survive a failure
- Load balancers cannot forward HTTP POST requests
- Only the replica with the lowest address can send email
- Silences are stored in Prometheus
= The design expects all replicas to receive all alerts.
? What does inhibition do?
+ Mutes target alerts while a matching source alert is firing
- Deletes alert rules that fire too often
- Delays every alert by group_wait
- Forwards alerts to a second team
= It suppresses consequences of a known cause.
? A route has two matching sibling branches and no continue. Which receives the alert?
+ The first matching branch
- Both branches
- The last matching branch
- Only the root receiver
= Matching stops at the first child by default.
? During planned maintenance, what is the right tool?
+ A silence with matchers, duration and a comment
- Removing the alert rules from Prometheus
- Raising repeat_interval permanently
- Stopping Alertmanager
= Silences are scoped, temporary and recorded.
@@ prometheus-grafana-zero-hero-m06-slos-and-error-budgets
summary: Define a service level objective from real metrics and page on how fast the error budget is burning.
minutes: 40
== overview
A **service level indicator** (SLI) measures what users experience, usually the share of good events: successful requests, or requests faster than a limit. A **service level objective** (SLO) is the target over a window, such as 99.9 percent over 30 days. The **error budget** is the remainder: 0.1 percent of requests may fail.

The budget turns reliability into a decision. While budget remains, the team can release quickly; when it is spent, work shifts to stability. Alerts on budget consumption page for problems that threaten the objective and ignore blips that do not.

SLOs are not useful for every metric, nor for services with so little traffic that one failure swings the ratio. A target of 100 percent leaves no budget and makes every change a violation.
== how
The SLI is computed from counters: bad events divided by all events. **Burn rate** is the observed error ratio divided by the allowed ratio. A burn rate of 1 uses the whole budget exactly over the window; 14.4 on a 30 day, 99.9 percent SLO means 1.44 percent errors and spends 2 percent of the budget in one hour.

Alerting uses two windows together. The long window shows the problem is significant; the short window shows it is still happening, so the alert resolves soon after a fix.

| Severity | Long / short window | Burn rate | Budget spent |
|---|---|---|---|
| Page | 1h / 5m | 14.4 | 2% in 1h |
| Page | 6h / 30m | 6 | 5% in 6h |
| Ticket | 3d / 6h | 1 | 10% in 3d |

Ratios for each window are stored by recording rules. Computing 30 day totals directly is expensive and needs retention longer than the Prometheus default of 15 days.

> [!GOTCHA] Availability measured by the service itself misses requests that never reached it. Measure at the load balancer or add an outside probe when that matters.
== diagram flow | From events to a page
SLI :: bad requests divided by all requests
Objective :: 99.9 percent over 30 days
Burn rate :: error ratio divided by 0.001
Two windows :: long and short must both exceed the factor
Page :: on-call acts before the budget is gone
== walkthrough
Record the error ratio over two windows, alert on fast burn, and compute how much budget remains.
== example Fast burn rules
```yaml
groups:
  - name: slo-api
    rules:
      - record: job:slo_errors:ratio_rate5m
        expr: |
          sum by (job) (rate(http_requests_total{job="api",code=~"5.."}[5m]))
          / sum by (job) (rate(http_requests_total{job="api"}[5m]))
      - record: job:slo_errors:ratio_rate1h
        expr: |
          sum by (job) (rate(http_requests_total{job="api",code=~"5.."}[1h]))
          / sum by (job) (rate(http_requests_total{job="api"}[1h]))
      - alert: ErrorBudgetFastBurn
        expr: |
          job:slo_errors:ratio_rate1h > (14.4 * 0.001)
          and job:slo_errors:ratio_rate5m > (14.4 * 0.001)
        labels:
          severity: critical
```
== example Current burn rate
```bash
$ promtool query instant http://localhost:9090 'job:slo_errors:ratio_rate1h{job="api"} / 0.001'
{job="api"} => 22.4 @[1767000000.000]
```
== example Budget left in the window
Requires at least 30 days of retention. A value of 1 means untouched, below 0 means overspent.
```bash
$ promtool query instant http://localhost:9090 '1 - (sum(increase(http_requests_total{job="api",code=~"5.."}[30d])) / sum(increase(http_requests_total{job="api"}[30d]))) / 0.001'
{} => 0.63 @[1767000000.000]
```
== fail Budget query covers only about two weeks
cause: Retention is shorter than the SLO window, so the range silently contains less data than asked.
fix: Raise --storage.tsdb.retention.time or send the SLI series to long term storage and query them there.
check: curl -s http://localhost:9090/api/v1/status/flags | jq -r '.data["storage.tsdb.retention.time"]'
```output
15d
```
== fail Fast burn alert pages at night for two failed requests
cause: With very low traffic a couple of errors make a large ratio.
fix: Add a minimum request rate to the alert, combine related services, or use synthetic traffic.
check: promtool query instant http://localhost:9090 'sum(rate(http_requests_total{job="api"}[1h]))'
```output
{} => 0.0033 @[1767000000.000]
```
== fail SLI ratio is missing when there are no errors
cause: No series with a 5xx code exists yet, so the numerator is empty and the division returns nothing.
fix: Have the application initialise the error counters at zero, or append or with a zero vector of the same labels.
check: promtool query instant http://localhost:9090 'count(http_requests_total{job="api",code=~"5.."})'
```output
```
== practice
Choose a 99.5 percent objective for a test service. Work out the allowed error ratio, write 1h and 5m rules with factor 14.4, and test them with `promtool test rules` using a 10 percent error input. Success: the test shows firing during errors, and you can state how long the full budget would last at that burn rate.
== real
Product and operations agree the objective together and write down what happens when the budget is exhausted, otherwise the number changes nothing. Teams start with one or two SLIs per critical user journey. Targets are set from measured history, not wishes, then tightened. Generators such as Sloth or Pyrra can produce the recording and alerting rules from a short definition.
== takeaways
- An SLO needs a user-facing indicator, a target and a window.
- Burn rate expresses how fast the budget is being spent.
- Require a long and a short window before alerting.
- Retention must cover the window you report on.

> [!TIP] State the budget in user terms when agreeing it: 99.9 percent over 30 days is about 43 minutes of total outage.
== quiz
? For a 99.9 percent objective, what is the error budget?
+ 0.1 percent of events in the window
- 99.9 percent of events in the window
- One failed request per day
- Ten minutes per calendar year
= The budget is one minus the target.
? What does a burn rate of 1 mean?
+ At this pace the budget is used up exactly at the end of the window
- One percent of all requests are failing
- The budget is already exhausted
- One alert has fired in the window
= It is the ratio of observed to allowed error rate.
? Why does the alert also require the 5 minute window?
+ So it stops firing soon after the problem ends
- So it can detect errors before they occur
- So the one hour rule is evaluated less often
- So low traffic services never page
= The short window confirms the burn is current.
? Why is a 100 percent target impractical?
+ It leaves no budget, so any failure or risky change breaks it
- PromQL cannot divide by one
- Counters cannot reach a ratio of zero
- Alertmanager rejects the severity label
= There is no room to trade reliability for change.
? The 30 day budget looks better than expected and retention is 15 days. What is wrong?
+ The query only sees half of the window
- The rate function doubles old samples
- Recording rules delete failed requests
- The burn rate factor was applied twice
= Ranges beyond retention return partial data without error.
@@ prometheus-grafana-zero-hero-m07-long-term-storage-and-federation
summary: Keep metrics beyond local retention and get a global view across servers with remote write, federation or Thanos.
minutes: 40
== overview
One Prometheus keeps data on its local disk, by default for 15 days, and knows only its own targets. Two needs outgrow that: keeping months of history, and querying across clusters or regions.

**Federation** lets a central Prometheus scrape selected series from others. **Remote write** streams samples as they arrive to a system such as Grafana Mimir, Thanos Receive or a hosted service. **Thanos sidecar** uploads the local blocks to object storage and answers queries across servers.

Do not add any of these if two weeks on one server answers your questions. Federation is for a small set of aggregates, not for copying everything. A distributed store is another system to run, with its own limits, cost and failures, and the local server should still alert on its own when that system is unreachable.
== how
Remote write reads the write-ahead log and sends batches through a set of **shards**, a queue per shard. The number of shards adapts to the send rate. If the remote end is down, Prometheus retries, but the log is only kept for about two hours, so a longer outage loses data at the destination while local data remains.

`external_labels`, such as `cluster`, are attached to data leaving the server and are what tell sources apart centrally. HA pairs add a replica label that the backend or querier uses to deduplicate.

| Approach | Moves | Global query | Good for |
|---|---|---|---|
| Federation | chosen series, by scraping `/federate` | on the central server | a few aggregates |
| Remote write | every selected sample, continuously | in the remote store | multi-cluster platforms |
| Thanos sidecar | two hour blocks to object storage | Thanos Query | long retention with existing servers |

Federation should use `honor_labels: true` so the original `job` and `instance` survive, and match recorded aggregates. Agent mode (`--agent`) is a stripped down server that only scrapes and remote writes, with no local querying or rules.

> [!GOTCHA] Two clusters that send the same `external_labels` write into the same series. The store then rejects samples as out of order or mixes the data.
== diagram map | Ways to get a global view | Local Prometheus
Local TSDB :: recent data and alerting stay here
Federation :: central server scrapes selected aggregates
Remote write :: samples are streamed to a central store
Sidecar :: completed blocks are uploaded to object storage
External labels :: identify which server the data came from
== walkthrough
Configure remote write with a filter, check that the queue keeps up, and query the federation endpoint.
== example Remote write with external labels
Only the series that are not Go runtime internals are sent.
```yaml
global:
  external_labels:
    cluster: eu-1
    replica: prom-a
remote_write:
  - url: https://mimir.example.com/api/v1/push
    headers:
      X-Scope-OrgID: platform
    write_relabel_configs:
      - source_labels: [__name__]
        regex: 'go_.*'
        action: drop
```
== example Measure how far behind the remote is
The value is in seconds.
```bash
$ promtool query instant http://localhost:9090 'prometheus_remote_storage_highest_timestamp_in_seconds - ignoring(remote_name, url) group_right prometheus_remote_storage_queue_highest_sent_timestamp_seconds'
{instance="localhost:9090", job="prometheus", remote_name="0a1b2c", url="https://mimir.example.com/api/v1/push"} => 6 @[1767000000.000]
```
== example Fetch aggregates for federation
```bash
$ curl -sG http://prom-eu:9090/federate --data-urlencode 'match[]={__name__=~"job:.*"}'
# TYPE job:http_errors:ratio_rate5m untyped
job:http_errors:ratio_rate5m{job="api",instance="",cluster="eu-1",replica="prom-a"} 0.0016 1767000000000
```
== fail Remote store lags further and further behind
cause: The destination is slow or rate limiting, or max_shards is too low for the sample rate.
fix: Check the responses from the remote, raise its limits, send fewer series and only then tune queue_config.
check: curl -s http://localhost:9090/metrics | grep -E '^prometheus_remote_storage_(samples_failed_total|shards_desired|shards_max)'
```output
prometheus_remote_storage_samples_failed_total{remote_name="0a1b2c",url="..."} 0
prometheus_remote_storage_shards_desired{remote_name="0a1b2c",url="..."} 312
prometheus_remote_storage_shards_max{remote_name="0a1b2c",url="..."} 50
```
== fail Central server shows all federated series with its own job name
cause: honor_labels is false, so scraped job and instance are renamed to exported_job and exported_instance.
fix: Set honor_labels: true on the federation scrape job.
check: promtool query instant http://central:9090 'count by (job, exported_job) ({__name__=~"job:.*"})'
```output
{job="federate", exported_job="api"} => 12 @[1767000000.000]
```
== fail Federation scrape times out
cause: The match selector asks for every series, which is far too large for a single scrape.
fix: Federate only recorded aggregates, or use remote write for raw data.
check: curl -sG http://prom-eu:9090/federate --data-urlencode 'match[]={__name__=~".+"}' | wc -l
```output
1284031
```
== practice
Run two Prometheus servers with different `cluster` external labels and a third that federates their recorded series. Stop one source for a few minutes. Success: the central server tells the clusters apart, shows a gap only for the stopped one, and you can explain why the gap is not filled later by federation.
== real
Larger platforms keep short retention near the targets for alerting and ship everything to a central store for dashboards and capacity planning. Cost follows active series and query range, so teams filter before sending and set per tenant limits. Downsampling in Thanos keeps long range graphs usable. Always alert on the shipping lag itself, or history quietly develops holes.
== takeaways
- Local storage is bounded; choose federation for aggregates and remote write or sidecars for raw data.
- External labels identify the source and must be unique.
- A long remote outage loses data remotely even though it remains local.
- Alert locally so central outages do not silence alerts.

> [!TIP] Decide the `cluster` and `replica` labels before the first byte is shipped; renaming them later splits history.
== quiz
? What identifies which server a remotely written series came from?
+ The external_labels configured on that server
- The IP address stored in each sample
- The order in which requests arrive
- The scrape interval of the job
= External labels are attached to outgoing data.
? What is federation best suited to?
+ Pulling a limited set of aggregated series into a central server
- Copying every raw series for years of retention
- Replicating alert rules between clusters
- Backing up the write-ahead log
= Scraping everything through one endpoint does not scale.
? The remote store was unreachable for six hours. What is expected?
+ Local data is intact while the store is missing part of that period
- Both local and remote data for the period are deleted
- Prometheus stops scraping until the store returns
- All six hours are replayed from alert state
= Remote write reads a log that only reaches back a limited time.
? Why set honor_labels on a federation job?
+ So the original job and instance labels are kept
- So the central server ignores authentication
- So samples are stored for longer
- So duplicate servers are merged
= Without it they are renamed with an exported_ prefix.
? What is lost when running Prometheus in agent mode?
+ Local querying and rule evaluation
- Service discovery
- Relabeling of targets
- Sending samples to a remote store
= The agent only collects and forwards.
@@ prometheus-grafana-zero-hero-m08-kubernetes-monitoring-stack
summary: Deploy kube-prometheus-stack and make the operator scrape your services and load your rules.
minutes: 40
== overview
Kubernetes moves pods constantly, so monitoring has to discover them. The **Prometheus Operator** lets you describe monitoring as Kubernetes objects: a `ServiceMonitor` says which services to scrape, a `PrometheusRule` holds rules, and the operator writes the Prometheus configuration.

The **kube-prometheus-stack** Helm chart installs the operator, Prometheus, Alertmanager, Grafana, node_exporter and kube-state-metrics with ready dashboards and alerts. kube-state-metrics reports the state of objects (desired replicas, restart counts); the kubelet's cAdvisor endpoint reports container resource use.

The full stack uses real memory and brings many default alerts. On a tiny cluster, or where a hosted monitoring service already collects data, a lighter agent may be the better choice. Some managed control planes also hide etcd or the scheduler, and their default alerts need disabling.
== how
The operator watches its custom resources and generates a configuration that uses `kubernetes_sd_configs`. A `Prometheus` object chooses which monitors and rules it accepts through `serviceMonitorSelector`, `ruleSelector` and namespace selectors.

With the chart's defaults, only objects labelled `release: <release name>` are selected. A `ServiceMonitor` selects **Services** by label, then scrapes each endpoint behind them on the named port. Three things must line up: the Prometheus selector matches the ServiceMonitor, the ServiceMonitor selector matches the Service, and the port name matches the Service's port name.

| Object | Selects | Produces |
|---|---|---|
| `ServiceMonitor` | Services | scrape targets for their endpoints |
| `PodMonitor` | Pods | scrape targets without a Service |
| `PrometheusRule` | selected by label | recording and alerting rules |
| `AlertmanagerConfig` | selected by label | namespaced routing |

Data survives restarts only if `storageSpec` gives Prometheus a persistent volume.

> [!GOTCHA] `port:` in a ServiceMonitor is the port's **name** in the Service, not its number. An unnamed Service port can never match it.
== diagram flow | How a ServiceMonitor becomes a scrape
ServiceMonitor :: created by the application team with the release label
Operator :: notices it and regenerates the configuration
Service :: matched by labels and named port
Endpoints :: each ready pod becomes a target
Prometheus :: scrapes and stores the series
== walkthrough
Install the chart, register an application, and confirm Prometheus picked it up.
== example Install the stack
```bash
$ helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
"prometheus-community" has been added to your repositories
$ helm install mon prometheus-community/kube-prometheus-stack -n monitoring --create-namespace
NAME: mon
NAMESPACE: monitoring
STATUS: deployed
REVISION: 1
...
```
== example Register an application
The Service `shop-api` has the label `app: shop-api` and a port named `http-metrics`.
```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: shop-api
  namespace: shop
  labels:
    release: mon
spec:
  selector:
    matchLabels:
      app: shop-api
  endpoints:
    - port: http-metrics
      path: /metrics
      interval: 30s
```
== example Confirm the targets
Forward the operator's Prometheus service first.
```bash
$ kubectl -n monitoring port-forward svc/prometheus-operated 9090 >/dev/null &
$ curl -s http://localhost:9090/api/v1/targets | jq -r '.data.activeTargets[] | select(.labels.namespace=="shop") | [.labels.pod, .health] | @tsv'
shop-api-7c9d8b6f4-2xk8p	up
shop-api-7c9d8b6f4-mn4qz	up
```
== fail The ServiceMonitor has no effect
cause: It lacks the label the Prometheus object's serviceMonitorSelector requires.
fix: Add release: mon to the ServiceMonitor, or change the chart value serviceMonitorSelectorNilUsesHelmValues to false to select all.
check: kubectl -n monitoring get prometheus -o jsonpath='{.items[0].spec.serviceMonitorSelector}'
```output
{"matchLabels":{"release":"mon"}}
```
== fail Target list is empty although the monitor is selected
cause: The Service labels or port name do not match, or the Service has no ready endpoints.
fix: Compare the selector and port name with the Service and check the pods' readiness.
check: kubectl -n shop get svc shop-api -o jsonpath='{.metadata.labels}{"\n"}{.spec.ports[*].name}{"\n"}'
```output
{"app":"shop-api"}
http
```
== fail Metrics history disappears after a pod restart
cause: Prometheus uses an emptyDir volume.
fix: Set prometheus.prometheusSpec.storageSpec with a volume claim template and reinstall or upgrade.
check: kubectl -n monitoring get pvc
```output
No resources found in monitoring namespace.
```
== practice
In a local cluster, install the chart, deploy any app exposing `/metrics`, and add a ServiceMonitor and a `PrometheusRule` alerting when fewer than two replicas are available (`kube_deployment_status_replicas_available`). Success: targets are up, and scaling to one replica makes the alert fire.
== real
The platform team owns the chart and the Prometheus object; application teams ship their ServiceMonitor and rules in the same chart as the service, so monitoring arrives with the deployment. Trade-offs show up as cardinality: pod names change with every rollout and create new series, so large clusters drop unused container metrics and cap samples per scrape.
== takeaways
- The operator turns custom resources into Prometheus configuration.
- Selectors must match at both levels and ports are matched by name.
- kube-state-metrics describes objects; cAdvisor describes resource use.
- Persistent storage is opt-in.

> [!TIP] When a target is missing, walk the chain in order: Prometheus selector, ServiceMonitor, Service, endpoints.
== quiz
? A new ServiceMonitor is ignored by a default chart install. What is most likely missing?
+ The release label that the Prometheus selector requires
- A restart of every node
- A Grafana datasource for the namespace
- A recording rule with the same name
= The default selection is by release label.
? What does port: http-metrics refer to in a ServiceMonitor?
+ The name of a port in the Service
- The number of the container port
- The Prometheus web port
- The name of the Deployment
= It is matched against the Service port name.
? Which component reports how many replicas a Deployment wants?
+ kube-state-metrics
- node_exporter
- cAdvisor in the kubelet
- Alertmanager
= It exposes the state of Kubernetes objects.
? Why does history vanish when the Prometheus pod is rescheduled?
+ No persistent volume was configured
- The operator rotates data every restart
- ServiceMonitors delete old series
- Grafana holds the only copy
= Without storageSpec the data lives with the pod.
? How does an application team add alert rules under the operator?
+ By creating a PrometheusRule that the ruleSelector matches
- By editing the Prometheus ConfigMap in the running pod
- By adding annotations to each pod
- By uploading a file through the Alertmanager API
= The operator loads selected PrometheusRule objects.
@@ prometheus-grafana-zero-hero-m09-incident-response-from-alerts
summary: Work a page from the notification to mitigation using labels, queries, silences and an honest timeline.
minutes: 40
== overview
An alert is the start of a procedure, not the answer. The responder has to confirm that users are affected, find the scope, stop the harm and only then look for the root cause. Prometheus supplies the evidence for each step: when it began, which label values are involved and whether the action worked.

The order matters. Rolling back a deploy that coincides with the start is often right even before you understand the bug. A silence stops repeated pages while you work, but it does not fix anything and must expire.

Metrics alone will not settle every incident. When a ratio says one instance fails and not why, move to its logs or traces. When the monitoring itself looks wrong, check the targets before trusting a graph that shows zero.
== how
A useful alert carries routing labels (`team`, `severity`), identifying labels (`job`, `cluster`) and annotations with a summary and a runbook link. Prometheus also records alert history as series: `ALERTS{alertstate="firing"}` shows which alerts were pending or firing at any past time, and `ALERTS_FOR_STATE` holds the activation time.

`offset` compares now with an earlier period, `changes(process_start_time_seconds[1h])` counts restarts, and a `group_left` join with an info metric such as `app_build_info` splits errors by version.

| Question | PromQL approach |
|---|---|
| Since when | graph the alert expression; query `ALERTS` |
| How wide | `sum by (instance)` or `by (route)` |
| Is this normal | compare with `offset 1w` |
| Did something restart | `changes(process_start_time_seconds[1h])` |
| Did the fix work | the SLI, not the alert state alone |

A resolved alert can lag the fix because of rate windows and `keep_firing_for`.

> [!GOTCHA] A crashed service exports nothing, and its error rate drops to zero. Always read traffic and `up` next to the error ratio.
== diagram flow | Order of work after a page
Acknowledge :: say you are on it and open the runbook
Confirm :: check user impact with the SLI
Scope :: split by instance, route and version
Mitigate :: roll back, restart or shift traffic
Verify :: watch the indicator recover and record times
== walkthrough
Investigate a firing error alert: see what is firing, narrow to a version, then silence the noisy instance while it is drained.
== example See active alerts
```bash
$ amtool alert query --alertmanager.url=http://alertmanager:9093 team=payments
Alertname        Starts At                Summary                        State
HighErrorRatio   2026-12-29 10:14:30 UTC  api error ratio 8.4%           active
```
== example Split the errors by build version
`app_build_info` is a gauge with value 1 and a `version` label.
```bash
$ promtool query instant http://prometheus:9090 'sum by (version) (rate(http_requests_total{job="api",code=~"5.."}[5m]) * on(instance) group_left(version) app_build_info{job="api"})'
{version="2.14.0"} => 4.82 @[1767000000.000]
{version="2.13.4"} => 0.0067 @[1767000000.000]
```
== example Silence only what you are handling
```bash
$ amtool silence add --alertmanager.url=http://alertmanager:9093 alertname=HighErrorRatio job=api --duration=30m --author=ana --comment="rolling back 2.14.0"
5b0e2a9d-0000-4000-8000-000000000007
```
== fail Error ratio returns to normal but the service is down
cause: All instances crashed, so no requests are counted and the ratio has no traffic behind it.
fix: Check up and request rate, and add an alert for absent or zero traffic.
check: promtool query instant http://prometheus:9090 'sum(up{job="api"})'
```output
{} => 0 @[1767000000.000]
```
== fail The version join errors with many-to-many matching
cause: More than one app_build_info series exists per instance, for example during a rollout where an old series has not gone stale or an extra label differs.
fix: Aggregate the info metric first with max by (instance, version), or match on more labels.
check: promtool query instant http://prometheus:9090 'count by (instance) (app_build_info{job="api"}) > 1'
```output
{instance="api-1:8080"} => 2 @[1767000000.000]
```
== fail The alert does not resolve minutes after the rollback
cause: The five minute rate window still contains errors and keep_firing_for holds the alert longer.
fix: Judge recovery on a short window and wait for the rule to clear; do not roll back twice.
check: promtool query instant http://prometheus:9090 'sum(rate(http_requests_total{job="api",code=~"5.."}[1m]))'
```output
{} => 0 @[1767000000.000]
```
== practice
Break a test service in a way you choose (bad config, stopped dependency) while its alerts are loaded. Work the five steps and write a timeline with the first bad sample, the page, the mitigation and the recovery, each backed by a query. Success: another person can rerun your queries and reach the same times.
== real
Teams keep runbooks short: what the alert means, three queries to scope it, the safe mitigations and who to call. After the incident the review asks why detection took as long as it did and which alert should be added, changed or removed. Separate people for command, investigation and communication help once more than two are involved.
== takeaways
- Confirm impact, scope, mitigate, then diagnose.
- Labels and joins turn one ratio into a specific culprit.
- A silence is temporary and states who and why.
- Check traffic and `up` before trusting a zero error rate.

> [!TIP] Write times into the incident record as you go; reconstructing them from memory afterwards is unreliable.
== quiz
? Errors start right after a deploy and users are affected. What comes first?
+ Roll back, then study the cause with the system stable
- Read the whole diff until the bug is found
- Delete the alert rule that fired
- Raise the alert threshold
= Mitigation reduces harm before diagnosis.
? The error rate is zero and users report an outage. What should you check?
+ Whether there is any traffic and whether targets are up
- Whether repeat_interval has passed
- Whether the dashboard theme changed
- Whether recording rules have a for clause
= Dead services produce no error samples.
? What does a silence do?
+ Stops notifications for matching alerts for a set time
- Stops Prometheus evaluating the rule
- Resolves the underlying failure
- Deletes the alert history
= It acts only on notification.
? Which series shows when an alert was firing yesterday?
+ ALERTS with alertstate firing
- up with alertstate firing
- scrape_duration_seconds
- prometheus_build_info
= Prometheus records alert state as the ALERTS series.
? The join with app_build_info fails with many-to-many. Why?
+ The right side has several series for the same match labels
- The left side is a counter
- The query lacks a for duration
- The version label contains dots
= One side of a group_left join must be unique per match group.
@@ prometheus-grafana-zero-hero-m10-enterprise-observability-design
summary: Plan capacity, sharding, tenancy and ownership for metrics across many teams and clusters.
minutes: 45
== overview
An organization with many clusters needs metrics that are dependable, affordable and clearly owned. Design covers how servers are split, where history lives, who may query what, and how cardinality is kept within a budget.

A common shape: each cluster runs its own Prometheus pair for scraping and alerting, ships samples to a central store that offers long retention and global queries, and Grafana reads from the central store. Teams own their instrumentation and alerts; a platform team owns the pipeline.

Resist building the large design early. A company with a handful of services is better served by one well monitored pair. Also avoid a single giant server for everything: its failure blinds every team, and its restarts take longer as the write-ahead log grows.
== how
Memory and disk follow **active series** and **sample rate**. Ingest rate is series divided by scrape interval: 2 million series at 30 seconds is about 67,000 samples per second. Disk need is roughly retention seconds times samples per second times bytes per sample, where Prometheus documents an average of 1 to 2 bytes.

High availability is two identical servers scraping the same targets. They sample at different moments, so their data is close but not identical; the store or Thanos Query deduplicates using the replica label. Both send alerts and Alertmanager removes duplicates.

| Split | How | Use when |
|---|---|---|
| By function | a server per domain or team | clear ownership boundaries |
| By cluster | a pair inside each cluster | failure isolation |
| Hashmod | `relabel_configs` assign targets to shards | one job too big for one server |

Guard rails per scrape job (`sample_limit`, `label_limit`) fail a scrape that exceeds them, which is better than losing the server. Central stores add per tenant series and rate limits.

> [!GOTCHA] When `sample_limit` is exceeded the whole scrape is rejected and `up` becomes 0. The target looks down although it is running.
== diagram layers | A multi cluster metrics platform
Cluster Prometheus pairs :: scrape locally and evaluate alerts
Remote write :: ships samples with cluster and replica labels
Central store :: long retention, tenants and deduplication
Grafana :: one place for teams to query
Alertmanager cluster :: one routing tree for notifications
== walkthrough
Measure the current load, find the expensive metrics, and apply a shard and a limit.
== example Measure series and ingest rate
```bash
$ promtool query instant http://localhost:9090 'prometheus_tsdb_head_series'
prometheus_tsdb_head_series{instance="localhost:9090", job="prometheus"} => 1843201 @[1767000000.000]
$ promtool query instant http://localhost:9090 'rate(prometheus_tsdb_head_samples_appended_total[5m])'
{instance="localhost:9090", job="prometheus", type="float"} => 61440 @[1767000000.000]
```
== example Find the heaviest metric names
```bash
$ curl -s 'http://localhost:9090/api/v1/status/tsdb?limit=3' | jq -r '.data.seriesCountByMetricName[] | [.name, .value] | @tsv'
http_request_duration_seconds_bucket	611240
container_network_receive_bytes_total	88120
apiserver_request_duration_seconds_bucket	74004
```
== example Shard one job and cap its samples
This server keeps shard 0 of 2; the second uses `regex: '1'`.
```yaml
scrape_configs:
  - job_name: api
    sample_limit: 20000
    kubernetes_sd_configs:
      - role: pod
    relabel_configs:
      - source_labels: [__address__]
        modulus: 2
        target_label: __tmp_shard
        action: hashmod
      - source_labels: [__tmp_shard]
        regex: '0'
        action: keep
```
== fail A healthy service suddenly shows as down after a release
cause: The release added labels that pushed the scrape over sample_limit.
fix: Fix the instrumentation; raise the limit only after agreeing the new series budget.
check: curl -s http://localhost:9090/api/v1/targets | jq -r '.data.activeTargets[] | select(.health=="down") | .lastError'
```output
sample limit exceeded
```
== fail Central graphs show doubled totals
cause: Both HA replicas are stored as separate series because deduplication is not configured or the replica label differs from what the store expects.
fix: Set the replica label name in the querier or enable HA deduplication in the store.
check: promtool query instant http://central:9090 'count by (cluster, replica) (up{job="api"})'
```output
{cluster="eu-1", replica="prom-a"} => 6 @[1767000000.000]
{cluster="eu-1", replica="prom-b"} => 6 @[1767000000.000]
```
== fail Prometheus takes many minutes to become ready after a restart
cause: It is replaying a large write-ahead log for too many series on one server.
fix: Reduce cardinality or shard, and run a pair so one serves while the other replays.
check: curl -s http://localhost:9090/-/ready
```output
Service Unavailable
```
== practice
From your own server, compute samples per second and estimate disk for 30 days at 2 bytes per sample. List the three largest metrics and decide for each whether to keep, drop labels or drop the metric. Success: a one page plan with numbers, an owner for each metric and a limit you would set.
== real
Successful platforms publish a series budget per team and show each team its own usage, because nobody trims what they cannot see. Onboarding is a template: metric naming, required labels, a RED dashboard and SLO alerts. The central store is treated as important but not as the alerting path, so a regional link failure still leaves local alerts working.
== takeaways
- Size by active series and sample rate, and measure both.
- Keep scraping and alerting close to targets; centralise querying and history.
- Deduplicate HA pairs using a replica label.
- Limits protect the server but fail the whole scrape.

> [!TIP] Review the top ten metric names monthly; one histogram with too many labels usually dominates the bill.
== quiz
? What mainly determines Prometheus memory use?
+ The number of active series
- The number of Grafana dashboards
- The length of metric help texts
- The count of configured receivers
= Each active series has in-memory state and index entries.
? Why alert from the cluster-local Prometheus?
+ Alerts keep working if the link to the central store fails
- Central stores cannot evaluate PromQL
- Local servers keep data for longer
- Alertmanager accepts only one sender
= Fewer dependencies lie between the problem and the page.
? Two HA replicas make a central sum twice as large. What is needed?
+ Deduplication based on the replica label
- A longer scrape interval on one replica
- A second Grafana datasource
- Removing the cluster label
= The store must know the two series describe the same thing.
? What happens when a target exceeds sample_limit?
+ The entire scrape fails and up becomes 0
- Only the extra samples are discarded silently
- The server restarts the target
- The limit is raised automatically
= The limit applies to the scrape as a whole.
? What does hashmod relabeling achieve here?
+ Splits the targets of a job between several servers
- Encrypts the target address
- Averages samples from two shards
- Removes duplicate alerts
= Each server keeps only the targets whose hash falls in its shard.

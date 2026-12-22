"""Prometheus / Alertmanager labs (slugs `prom-*`). Each plants a fault in files the learner edits, then reloads."""

from __future__ import annotations

import copy

from . import monitoring_promql as pq
from . import monitoring_world as W
from .monitoring_labs import (
    AM_OK, AM_YML, ALERTS_YML, LABS, LIM_COMMON, PROM_OK, PROM_YML, RECORD_YML, D, alerts, all_of, am_loaded, files_loaded,
    instant, new_mon, parsed, route_for, running_job, running_rule, targets, what_if,
)

LIM = LIM_COMMON


def reg(slug, title, ticket, setup, tasks, constraints=None, limits=None):
    LABS.register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints,
                  limitations=LIM + (limits or []))


def _alert_rows(d, name, **want):
    return [a for a in alerts(d, name) if all(a["labels"].get(k) == v for k, v in want.items())]


def _fire_notify(name, receiver, **want):
    """The alert is firing and Alertmanager is notifying `receiver`."""
    def pred(state):
        d = D(state)
        rows = _alert_rows(d, name, **want)
        if not rows:
            return False, f"{name} has no active alert yet: its expression returns nothing"
        firing = [a for a in rows if a["state"] == "firing"]
        if not firing:
            return False, f"{name} is pending: wait for its for: duration to elapse (Wait button), then check again"
        got = {r for a in firing for r in a["delivery"]["receivers"]}
        if receiver not in got:
            return False, f"{name} is firing but not delivered to {receiver}: {firing[0]['delivery']['detail']}"
        return True, ""
    return pred


def _loaded(state):
    return files_loaded(state)


def _all_targets_up(state):
    d = D(state)
    down = [t for t in d["targets"] if t["health"] != "up"]
    return (False, f"{down[0]['job']} / {down[0]['instance']} is DOWN: {down[0]['last_error']}") if down else (True, "")


# ── 1. wrong port + a rule that cannot match ────────────────────────────────

P1_RULES = """\
groups:
  - name: availability
    rules:
      - alert: NodeDown
        expr: up{job="nodes"} == 0
        for: 2m
        labels:
          severity: critical
          team: infra
        annotations:
          summary: "{{ $labels.instance }} is down"
"""


def _p1():
    prom = PROM_OK.replace("['node-1:9100', 'node-2:9100', 'node-3:9100']", "['node-1:9100', 'node-2:9101', 'node-3:9100']")
    prom = prom.replace("  - job_name: node\n", "  # node_exporter listens on :9100 on every host (ansible role node_exporter)\n  - job_name: node\n")
    return {"files": {PROM_YML: prom, ALERTS_YML: P1_RULES, AM_YML: AM_OK}}


def p1_target(state):
    ok, why = _loaded(state)
    d = D(state)
    row = next((t for t in targets(d, "node") if t["instance"].startswith("node-2")), None)
    if row is None:
        return False, "the node job no longer scrapes node-2"
    if row["health"] != "up":
        extra = "" if ok else f" ({why})"
        return False, f"node-2 target {row['instance']} is DOWN: {row['last_error']}{extra}"
    return True, ""


def p1_alert(state):
    def outage(w):
        w["listeners"].pop("node-1:9100", None)  # promtool-style: feed the rule an outage of another node
    d = what_if(state, outage)
    rows = [a for a in alerts(d, "NodeDown") if a["labels"].get("instance") == "node-1:9100"]
    if not rows:
        return False, "NodeDown would not fire if a node in job \"node\" went down: check the rule's label matcher against the real job name"
    return True, ""


def p1_verify(state):
    for pred in (p1_target, p1_alert):
        ok, why = pred(state)
        if not ok:
            return False, why
    d = D(state)
    up = instant(state, 'count(up{job="node"} == 1)', d)
    if not up or float(up[0]["value"][1]) != 3:
        return False, "not all three node exporters report up == 1 yet"
    return True, ""


def p1_scope(state):
    job = running_job(state, "node")
    hosts = sorted(t.split(":")[0] for sc in job.get("static_configs") or [] for t in sc.get("targets") or [])
    if hosts != ["node-1", "node-2", "node-3"]:
        return False, "the node job must still scrape node-1, node-2 and node-3 (do not delete the broken target)"
    return True, ""


reg("prom-scrape-port-down", "Node target DOWN and nobody was paged",
    "node-2 has shown DOWN on the Targets page since this morning, and nobody was paged. Find out why the target is down, "
    "and why the NodeDown alert stayed silent. Fix both, reload Prometheus, and confirm all three node exporters are up.",
    lambda s: s.__setitem__("mon", new_mon(**_p1())),
    [("target", "node-2 is scraped successfully", "Open Status > Targets: read the error for node-2, compare its port with the other node targets, edit prometheus.yml, then reload.", p1_target),
     ("alert", "NodeDown would fire if a node went down", "Look at the matcher in the NodeDown expression and compare it to the job name on the Targets page; edit alerts.yml and reload.", p1_alert),
     ("verify", "All three node exporters report up and NodeDown is armed", "Query count(up{job=\"node\"} == 1): it must return 3.", p1_verify)],
    [p1_scope], ["The exporters are healthy in this lab; only the configuration is wrong."])


# ── 2. wrong metrics_path and an untrusted CA ───────────────────────────────

P2_README = """\
/etc/prometheus/certs
  internal-ca.pem   issuer of every *.internal service certificate (platform CA, rotated 2026-09)
  other-ca.pem      legacy vendor CA, decommissioned
"""


def _p2():
    prom = PROM_OK.replace("  - job_name: api\n", "  - job_name: api\n    metrics_path: /metric\n")
    prom += """
  - job_name: payments
    scheme: https
    tls_config:
      ca_file: /etc/prometheus/certs/other-ca.pem
    static_configs:
      - targets: ['payments.internal:8443']
        labels: {env: prod}
"""
    return {"files": {PROM_YML: prom, ALERTS_YML: "groups: []\n", AM_YML: AM_OK, "/etc/prometheus/certs/README": P2_README}}


def p2_api(state):
    d = D(state)
    rows = targets(d, "api")
    bad = [t for t in rows if t["health"] != "up"]
    if len(rows) != 2:
        return False, "the api job must still scrape api-1 and api-2"
    if bad:
        _, why = _loaded(state)
        return False, f"{bad[0]['instance']} is DOWN: {bad[0]['last_error']}" + ("" if _ else f" ({why})")
    return True, ""


def p2_pay(state):
    d = D(state)
    rows = targets(d, "payments")
    if not rows:
        return False, "the payments job has no target"
    if rows[0]["health"] != "up":
        return False, f"payments target is DOWN: {rows[0]['last_error']}"
    return True, ""


def p2_verify(state):
    for p in (p2_api, p2_pay):
        ok, why = p(state)
        if not ok:
            return False, why
    rows = instant(state, "sum by (job) (rate(http_requests_total[2m]))")
    if {r["metric"].get("job") for r in rows} != {"api", "payments"}:
        return False, "rate(http_requests_total[2m]) does not return data for both api and payments"
    return True, ""


def p2_tls_on(state):
    for j in state["mon"]["running"]["prom"].get("scrape_configs") or []:
        if (j.get("tls_config") or {}).get("insecure_skip_verify"):
            return False, f"job {j['job_name']} disables TLS verification: trust the right CA instead (insecure_skip_verify is not a fix)"
    return True, ""


reg("prom-scrape-path-tls", "Two jobs DOWN: 404 and an unknown CA",
    "After the platform change, the api job and the payments job are both DOWN and their dashboards are empty. Work out what each "
    "error means, fix the scrape configuration without turning TLS verification off, reload, and prove both jobs return data.",
    lambda s: s.__setitem__("mon", new_mon(**_p2(), readonly=["/etc/prometheus/certs/README"])),
    [("api", "Both api targets are up", "The Targets page says 404 Not Found: compare metrics_path with what the app serves (the other jobs use the default).", p2_api),
     ("payments", "The payments target is up with certificate verification on", "The error names an unknown certificate authority; the README next to the certs says which CA signs *.internal.", p2_pay),
     ("verify", "rate(http_requests_total[2m]) returns data for api and payments", "Run the query in the Graph page after reloading.", p2_verify)],
    [p2_tls_on], ["Certificates are modelled as a CA identity and a common name, not parsed X.509."])


# ── 3. relabeling drops every target ────────────────────────────────────────

P3_RULES = """\
groups:
  - name: node.alerts
    rules:
      - alert: NodeHot
        expr: host:node_cpu_busy:ratio > 0.9
        for: 5m
        labels:
          severity: critical
          team: infra
        annotations:
          summary: "{{ $labels.host }} CPU is {{ $value }}"
"""
P3_REC = """\
groups:
  - name: node.rules
    rules:
      - record: host:node_cpu_busy:ratio
        expr: 1 - avg by (host) (rate(node_cpu_seconds_total{mode="idle"}[5m]))
"""


def _p3():
    prom = PROM_OK.replace("""        labels: {env: prod}

  - job_name: api""", """        labels: {env: prod}
    relabel_configs:
      - source_labels: [env]
        regex: production
        action: keep
      - source_labels: [__address__]
        regex: '([^:]+):\\d+'
        target_label: hostname
        replacement: $1

  - job_name: api""")
    return {"files": {PROM_YML: prom, ALERTS_YML: P3_RULES, RECORD_YML: P3_REC, AM_YML: AM_OK}}


def p3_targets(state):
    d = D(state)
    rows = targets(d, "node")
    if len(rows) != 3:
        return False, f"job node has {len(rows)} active targets (the other {3 - len(rows)} were dropped by relabeling)"
    down = [t for t in rows if t["health"] != "up"]
    return (False, f"{down[0]['instance']} is DOWN") if down else (True, "")


def p3_labels(state):
    rows = instant(state, "host:node_cpu_busy:ratio")
    hosts = {r["metric"].get("host") for r in rows}
    if hosts != {"node-1", "node-2", "node-3"}:
        return False, f"host:node_cpu_busy:ratio has host labels {sorted(h for h in hosts if h) or 'none'}; every node series must carry host=<hostname>"
    return True, ""


def p3_alert(state):
    ok, why = p3_targets(state)
    if not ok:
        return False, why
    ok, why = p3_labels(state)
    if not ok:
        return False, why
    return _fire_notify("NodeHot", "team-pager", host="node-3")(state)


def p3_instance(state):
    inst = {t["instance"] for t in targets(D(state), "node")}
    if inst and inst != {"node-1:9100", "node-2:9100", "node-3:9100"}:
        return False, "the instance label must stay host:port (other rules and dashboards use it); do not rewrite it"
    return True, ""


reg("prom-relabel-drops-targets", "Relabeling hardening blanked the node dashboards",
    "Since last week's relabeling hardening, the node job shows zero targets and every node dashboard is blank. A recording rule "
    "groups CPU by a `host` label that the same change was meant to add. Repair the relabeling so all three nodes are scraped and "
    "labelled, then make sure the NodeHot alert pages for the hot node.",
    lambda s: s.__setitem__("mon", new_mon(**_p3())),
    [("targets", "The node job has three active targets", "relabel `keep` compares the joined source labels against the whole regex (it is anchored): compare it with the env value on the targets.", p3_targets),
     ("labels", "Every node series carries host=<hostname>", "The replace rule writes a label with a different name than the recording rule groups by.", p3_labels),
     ("page", "NodeHot is firing for node-3 and notifying team-pager", "After reloading, press Wait until the for: duration passes.", p3_alert)],
    [p3_instance], [])


# ── 4. recording rules that do not load / do not match ──────────────────────

P4_REC_OLD = """\
groups:
  - name: api.rules
    rules:
      - record: job:http_requests:rate5m
        expr: sum by (job) (rate(http_requests_total[5m]))
"""
P4_REC_NEW = """\
groups:
  - name: api.rules
    rules:
      - record: job:http_requests:rate5m
        expr: sum by (job) (rate(http_requests_total[5m]))
      - record: job:http errors:ratio_rate5m
        expr: sum by (job) (rate(http_requests_total{code="5xx"}[5m])) / sum by (job) (rate(http_requests_total[5m]))
"""
P4_ALERTS = """\
groups:
  - name: api.alerts
    rules:
      - alert: HighErrorRatio
        expr: job:http_errors:ratio_rate5m{job="api"} > 0.05
        for: 5m
        labels:
          severity: critical
          team: api
        annotations:
          summary: "{{ $labels.job }} error ratio is {{ $value }}"
"""


def _p4():
    return {"files": {PROM_YML: PROM_OK, ALERTS_YML: P4_ALERTS, RECORD_YML: P4_REC_NEW, AM_YML: AM_OK},
            "running_files": {RECORD_YML: P4_REC_OLD}}


def p4_loaded(state):
    return _loaded(state)


def p4_value(state):
    ok, why = _loaded(state)
    if not ok:
        return False, why
    rows = instant(state, 'job:http_errors:ratio_rate5m{job="api"}')
    if not rows:
        return False, "job:http_errors:ratio_rate5m returns no data for job api: check the label matcher in its expression"
    v = float(rows[0]["value"][1])
    if abs(v - 0.12) > 0.005:
        return False, f"the recorded ratio is {v:g}, but api is really failing about 12% of requests"
    return True, ""


def p4_keep(state):
    rows = instant(state, "job:http_requests:rate5m")
    if not rows:
        return False, "the existing job:http_requests:rate5m recording rule no longer produces data"
    return True, ""


reg("prom-recording-rule-broken", "Recording rule never reached the alert",
    "The API is failing about 12% of requests, but HighErrorRatio never fired. It is built on a recording rule a colleague added "
    "yesterday; the reload was refused and the old rule set is still running. Get the rule file loading, make the recorded ratio "
    "correct, and confirm the page goes out.",
    lambda s: s.__setitem__("mon", new_mon(**_p4())),
    [("loads", "The rule files validate and are loaded", "Use the promtool check button: read the error, fix the rule name (Prometheus metric names have no spaces), reload.", p4_loaded),
     ("value", "job:http_errors:ratio_rate5m reports the real error ratio", "5xx are the codes 500, 502...: a PromQL label matcher needs a regex for that.", p4_value),
     ("page", "HighErrorRatio is firing and notifying team-pager", "Wait for the for: duration, then read the alert's delivery.", _fire_notify("HighErrorRatio", "team-pager", job="api"))],
    [p4_keep], [])


# ── 5. an alert that can never fire ─────────────────────────────────────────

P5_RULES = """\
groups:
  - name: api.alerts
    rules:
      - alert: HighErrorRate
        expr: sum by (job) (rate(http_requests_total{code=~"5.."}[5m])) / sum by (job) (rate(http_requests_total[5m])) > 5
        for: 6h
        labels:
          severity: critical
          team: api
        annotations:
          summary: "{{ $labels.job }} error rate is {{ $value }}"
"""


def p5_expr(state):
    rows = _alert_rows(D(state), "HighErrorRate", job="api")
    return (True, "") if rows else (False, "HighErrorRate returns nothing while api fails ~12% of requests: its threshold is on the wrong scale")


def p5_for(state):
    rule = running_rule(state, "HighErrorRate")
    if not rule:
        return False, "HighErrorRate is not loaded"
    if W.dur(rule["for"]) > 900:
        return False, f"for: {rule['for']} means the page can only go out after that long: use 15m or less"
    return True, ""


def p5_quiet(state):
    d = what_if(state, lambda w: [w["listeners"][k]["params"].update(err_ratio=0.004) for k in ("api-1:8080", "api-2:8080")])
    if alerts(d, "HighErrorRate"):
        return False, "HighErrorRate fires even when the error ratio is healthy (0.4%): the threshold is too low"
    return True, ""


def p5_page(state):
    for p in (p5_expr, p5_for):
        ok, why = p(state)
        if not ok:
            return False, why
    return _fire_notify("HighErrorRate", "team-pager", job="api")(state)


reg("prom-alert-never-fires", "HighErrorRate has never paged anyone",
    "Production has been failing about 12% of API requests for 25 minutes and HighErrorRate is still green. Find every reason the "
    "alert cannot fire in time, fix the rule without making it fire when the service is healthy, and see the page go out.",
    lambda s: s.__setitem__("mon", new_mon(files={PROM_YML: PROM_OK, ALERTS_YML: P5_RULES, AM_YML: AM_OK})),
    [("expr", "The expression matches the live incident", "The expression yields a ratio between 0 and 1: compare it with the number it is checked against.", p5_expr),
     ("for", "The pending period is at most 15 minutes", "A page that needs six hours of continuous failure is not a page.", p5_for),
     ("page", "HighErrorRate is firing and notifying team-pager", "Reload, press Wait for the for: duration, then read the delivery.", p5_page)],
    [p5_quiet], [])


# ── 6. aggregation hides the hot node ───────────────────────────────────────

P6_RULES = """\
groups:
  - name: node.alerts
    rules:
      - alert: NodeHighCPU
        expr: avg(1 - rate(node_cpu_seconds_total{mode="idle"}[5m])) > 0.9
        for: 5m
        labels:
          severity: warning
          team: infra
        annotations:
          summary: "CPU above 90% on {{ $labels.host }}"
"""


def p6_instance(state):
    rows = alerts(D(state), "NodeHighCPU")
    if not rows:
        return False, "NodeHighCPU returns nothing: node-3 is pinned at ~96% but the expression averages across the whole fleet"
    inst = {a["labels"].get("instance") for a in rows}
    if inst != {"node-3:9100"}:
        return False, f"the alert must fire per node and only for node-3; it carries instance labels {sorted(i or '(none)' for i in inst)}"
    return True, ""


def p6_summary(state):
    rows = alerts(D(state), "NodeHighCPU")
    if not rows:
        return False, "no NodeHighCPU alert to read the summary from yet"
    if not any("node-3" in a["annotations"].get("summary", "") for a in rows):
        return False, f"the summary renders as {rows[0]['annotations'].get('summary', '')!r}: it does not name the node"
    return True, ""


def p6_threshold(state):
    d = what_if(state, lambda w: [v["params"].update(cpu_busy=0.5) for k, v in w["listeners"].items() if v["kind"] == "node"])
    if alerts(d, "NodeHighCPU"):
        return False, "NodeHighCPU fires with every node at 50% busy: keep the 90% threshold"
    return True, ""


def p6_page(state):
    for p in (p6_instance, p6_summary):
        ok, why = p(state)
        if not ok:
            return False, why
    return _fire_notify("NodeHighCPU", "team-slack", instance="node-3:9100")(state)


reg("prom-alert-missing-by", "The hot node never alerts",
    "node-3 has been at ~96% CPU for half an hour. NodeHighCPU never fires, and the summary template was already empty in testing. "
    "Fix the aggregation and the template, keep the 90% threshold, then see the warning reach the right channel.",
    lambda s: s.__setitem__("mon", new_mon(files={PROM_YML: PROM_OK, ALERTS_YML: P6_RULES, AM_YML: AM_OK})),
    [("instance", "NodeHighCPU fires per node, only for node-3", "avg(...) with no by() collapses every node into one number: what do you want to keep?", p6_instance),
     ("summary", "The summary names the node", "A template can only print labels the result still has: check the label name in the template.", p6_summary),
     ("page", "NodeHighCPU is firing for node-3 and notifying team-slack", "Reload, Wait for the for: duration, read the delivery.", p6_page)],
    [p6_threshold], [])


# ── 7. Alertmanager routing ─────────────────────────────────────────────────

P7_RULES = """\
groups:
  - name: infra.alerts
    rules:
      - alert: DBDiskFull
        expr: node_filesystem_avail_bytes{mountpoint="/var",instance="node-2:9100"} / node_filesystem_size_bytes{mountpoint="/var",instance="node-2:9100"} < 0.1
        for: 5m
        labels:
          severity: critical
          team: db
        annotations:
          summary: "/var is nearly full on {{ $labels.instance }}"
      - alert: NodeHighCPU
        expr: avg by (instance) (1 - rate(node_cpu_seconds_total{mode="idle"}[5m])) > 0.9
        for: 5m
        labels:
          severity: warning
          team: infra
        annotations:
          summary: "CPU above 90% on {{ $labels.instance }}"
"""
P7_AM_OLD = """\
route:
  receiver: default-email
  group_by: [alertname]
receivers:
  - name: default-email
    email_configs:
      - to: oncall@example.test
  - name: infra-slack
    webhook_configs:
      - url: http://pager-bridge:9094/alert
"""
P7_AM_NEW = """\
route:
  receiver: default-email
  group_by: [alertname, env]
  routes:
    - matchers: ['team="db"']
      receiver: db-slack
      routes:
        - matchers: ['severity=~"crit"']
          receiver: db-pager
    - matchers: ['team="infra"']
      receiver: infra-slack

receivers:
  - name: default-email
    email_configs:
      - to: oncall@example.test
  - name: db-slack
    webhook_configs:
      - url: http://pager-bridge:9094/alert
  - name: infra-slack
    webhook_configs:
      - url: http://pager-bridge:9094/alert
"""


def p7_loaded(state):
    return am_loaded(state)


def p7_routes(state):
    ok, why = am_loaded(state)
    if not ok:
        return False, why
    cases = [({"team": "db", "severity": "critical"}, "db-pager"), ({"team": "db", "severity": "warning"}, "db-slack"),
             ({"team": "infra", "severity": "warning"}, "infra-slack"), ({"team": "api", "severity": "critical"}, "default-email")]
    for labels, want in cases:
        got = route_for(state, labels)
        if got != [want]:
            return False, f"an alert with {labels} goes to {got or 'nobody'}, expected {want}"
    return True, ""


def p7_page(state):
    ok, why = p7_routes(state)
    if not ok:
        return False, why
    rcv = next((r for r in state["mon"]["running_am"].get("receivers") or [] if r.get("name") == "db-pager"), {})
    if not any(rcv.get(k) for k in rcv if k.endswith("_configs")):
        return False, "receiver db-pager exists but has no integration (webhook, pagerduty...): a receiver with no config pages nobody"
    return _fire_notify("DBDiskFull", "db-pager", team="db")(state)


def p7_others(state):
    d = D(state)
    rows = [a for a in alerts(d, "NodeHighCPU") if a["state"] == "firing"]
    ok, why = am_loaded(state)
    if not ok:
        return True, ""
    if rows and "infra-slack" not in rows[0]["delivery"]["receivers"]:
        return False, "infra warnings must still reach infra-slack"
    return True, ""


def _p7():
    return {"files": {PROM_YML: PROM_OK, ALERTS_YML: P7_RULES, AM_YML: P7_AM_NEW}, "running_files": {AM_YML: P7_AM_OLD}}


reg("prom-alertmanager-routing", "The database page goes to Slack",
    "DBDiskFull has been firing for 25 minutes on the database host and nobody was paged: it landed in the default mailbox. A new "
    "routing tree was written but never loaded. Make the tree loadable, route database criticals to a real pager receiver, keep "
    "the infra routing intact, reload, and confirm the page leaves.",
    lambda s: s.__setitem__("mon", new_mon(**_p7())),
    [("loads", "alertmanager.yml validates and is loaded", "Use the amtool check button and read the error: every receiver a route names must be defined.", p7_loaded),
     ("routes", "Routing tests give db-pager, db-slack, infra-slack, default-email", "Run the route test with the labels of each alert. Matcher regexes are anchored: crit does not match critical.", p7_routes),
     ("page", "DBDiskFull is delivered to db-pager", "The new receiver needs an integration, not just a name.", p7_page)],
    [p7_others], [])


# ── 8. silence masking a real alert, inhibition backwards ───────────────────

P8_RULES = """\
groups:
  - name: availability
    rules:
      - alert: ApiDown
        expr: up{job="api"} == 0
        for: 2m
        labels:
          severity: critical
          team: api
        annotations:
          summary: "{{ $labels.instance }} is down"
      - alert: NodeHighCPU
        expr: avg by (instance, env) (1 - rate(node_cpu_seconds_total{mode="idle"}[5m])) > 0.9
        for: 5m
        labels:
          severity: warning
          team: infra
        annotations:
          summary: "CPU above 90% on {{ $labels.instance }}"
"""
P8_AM = AM_OK + """
inhibit_rules:
  - source_matchers: ['severity="warning"']
    target_matchers: ['severity="critical"']
    equal: ['env']
"""
P8_SILENCES = [
    {"id": "sil-001", "matchers": [{"name": "env", "value": ".+", "isRegex": True}], "created_by": "j.editor",
     "comment": "DB migration window: silence everything", "starts_in": -79200, "ends_in": 518400},
    {"id": "sil-002", "matchers": [{"name": "instance", "value": "node-2:9100", "isRegex": False}], "created_by": "ops",
     "comment": "node-2 /var cleanup, until 12:30", "starts_in": -1800, "ends_in": 6300},
]


def _p8():
    def ls(w):
        w.pop("api-2:8080", None)
    return {"files": {PROM_YML: PROM_OK, ALERTS_YML: P8_RULES, AM_YML: P8_AM}, "listeners": ls, "silences": P8_SILENCES}


def _active(mon, sid):
    return any(s["id"] == sid and s["state"] == "active" and s["starts_at"] <= mon["clock"] < s["ends_at"] for s in mon["silences"])


def p8_silence(state):
    mon = state["mon"]
    d = D(state)
    rows = alerts(d, "ApiDown")
    if not rows:
        return False, "ApiDown is not firing: api-2 is really down in this lab"
    if rows[0]["delivery"]["state"] == "silenced":
        return False, f"ApiDown is {rows[0]['delivery']['detail']}"
    return True, ""


def p8_inhibit(state):
    ok, why = am_loaded(state)
    if not ok:
        return False, why
    for ir in state["mon"]["running_am"].get("inhibit_rules") or []:
        src, tgt = " ".join(ir.get("source_matchers") or []), " ".join(ir.get("target_matchers") or [])
        if "critical" in src and "warning" in tgt:
            return True, ""
    return False, "no inhibit rule lets a critical alert suppress warnings (the loaded rule works the other way round)"


def p8_page(state):
    for p in (p8_silence, p8_inhibit):
        ok, why = p(state)
        if not ok:
            return False, why
    d = D(state)
    api = alerts(d, "ApiDown")[0]
    if api["delivery"]["state"] != "notifying" or "team-pager" not in api["delivery"]["receivers"]:
        return False, f"ApiDown is not being delivered to team-pager: {api['delivery']['detail']}"
    cpu = alerts(d, "NodeHighCPU")
    if cpu and cpu[0]["delivery"]["state"] != "inhibited":
        return False, "while a critical is firing in the same env, the NodeHighCPU warning should be inhibited"
    return True, ""


def p8_legit(state):
    if not _active(state["mon"], "sil-002"):
        return False, "the node-2 maintenance silence (sil-002) is legitimate and must stay active"
    return True, ""


reg("prom-silence-inhibit", "api-2 is down and the page was swallowed",
    "api-2 has been down for 25 minutes. ApiDown is firing in Prometheus but nobody was paged. Two things hide it: an overly broad "
    "silence left from a migration, and an inhibition rule. Restore the page without removing the legitimate node-2 maintenance silence.",
    lambda s: s.__setitem__("mon", new_mon(**_p8())),
    [("silence", "ApiDown is no longer silenced", "Open the Silences list: read each matcher against the alert's labels, expire only the one that is too broad.", p8_silence),
     ("inhibit", "A critical alert inhibits warnings, not the reverse", "Inhibit rules suppress the TARGET while a SOURCE alert is firing and the `equal` labels match.", p8_inhibit),
     ("page", "ApiDown notifies team-pager and the warning is inhibited", "Edit alertmanager.yml, reload, then read each alert's delivery.", p8_page)],
    [p8_legit], ["The api-2 outage is part of the scenario and is not something configuration can repair."])


# ── 9. cardinality explosion ────────────────────────────────────────────────

P9_RULES = """\
groups:
  - name: platform.alerts
    rules:
      - alert: TSDBHeadSeriesHigh
        expr: prometheus_tsdb_head_series > 1000
        for: 5m
        labels:
          severity: warning
          team: platform
        annotations:
          summary: "Prometheus head series is {{ $value }}"
"""


def _p9():
    def ls(w):
        for k in ("api-1:8080", "api-2:8080"):
            w[k]["params"]["user_series"] = 600
    return {"files": {PROM_YML: PROM_OK, ALERTS_YML: P9_RULES, AM_YML: AM_OK}, "listeners": ls}


def _count_series(d, name):
    return sum(1 for e in d["store"] if e["labels"].get("__name__") == name)


def p9_user(state):
    n = _count_series(D(state), "http_requests_by_user_total")
    return (True, "") if n <= 2 else (False, f"{n} series of http_requests_by_user_total are still ingested (one per user_id)")


def p9_head(state):
    d = D(state)
    if d["head_series"] >= 500:
        return False, f"the head holds {d['head_series']} series (the alert fires above 1000, the budget here is 500)"
    if alerts(d, "TSDBHeadSeriesHigh"):
        return False, "TSDBHeadSeriesHigh is still active"
    return True, ""


def p9_core(state):
    for p in (p9_user, p9_head):
        ok, why = p(state)
        if not ok:
            return False, why
    d = D(state)
    bad = [t for t in d["targets"] if t["health"] != "up"]
    if bad:
        return False, f"{bad[0]['job']}/{bad[0]['instance']} went DOWN: {bad[0]['last_error']}"
    if _count_series(d, "http_requests_total") != 6:
        return False, "http_requests_total lost series: only the debug per-user metric should go, not the request counters"
    if not instant(state, "sum(rate(http_requests_total[5m]))"):
        return False, "sum(rate(http_requests_total[5m])) returns nothing"
    return True, ""


reg("prom-cardinality-explosion", "Head series quadrupled overnight",
    "Prometheus memory is climbing and TSDBHeadSeriesHigh is firing. Find which metric multiplied the series count, stop ingesting "
    "the part that does the damage without losing the request counters the dashboards use, and keep every target healthy.",
    lambda s: s.__setitem__("mon", new_mon(**_p9())),
    [("metric", "The per-user debug metric is no longer ingested at scale", "Which metric has a label with hundreds of values? Use the top-series view or query count by (__name__).", p9_user),
     ("head", "The head holds fewer than 500 series and the alert is clear", "Use metric_relabel_configs on the api job: it runs after the scrape and before storage.", p9_head),
     ("intact", "Request counters and every target are intact", "Check that http_requests_total still has its 6 series and no target went DOWN.", p9_core)],
    [], ["`labeldrop` of user_id leaves duplicate label sets: as in Prometheus only the first sample per label set is kept."])


# ── 10. rate() window too short for the scrape interval ─────────────────────

P10_PROM = PROM_OK.replace("  - job_name: api\n", "  - job_name: api\n    scrape_interval: 1m\n")
P10_REC = """\
groups:
  - name: api.rules
    rules:
      - record: job:http_requests:rate1m
        expr: sum by (job) (rate(http_requests_total[1m]))
"""
P10_RULES = """\
groups:
  - name: api.alerts
    rules:
      - alert: ApiTrafficLow
        expr: job:http_requests:rate1m{job="api"} < 5
        for: 5m
        labels:
          severity: critical
          team: api
        annotations:
          summary: "api traffic is {{ $value }} req/s"
"""


def _p10():
    def ls(w):
        for k in ("api-1:8080", "api-2:8080"):
            w[k]["params"].update(rps=1.2, err_ratio=0.004)
    return {"files": {PROM_YML: P10_PROM, ALERTS_YML: P10_RULES, RECORD_YML: P10_REC, AM_YML: AM_OK}, "listeners": ls}


def p10_data(state):
    recs = [r for r in state["mon"]["running"]["rules"] if r["kind"] == "record"]
    for r in recs:
        rows = instant(state, f'{r["name"]}{{job="api"}}')
        if rows:
            return True, ""
    return False, "the recording rule produces nothing for the api job: with a 1m scrape interval a 1m window holds a single sample, and rate() needs two"


def p10_name(state):
    r = next((r for r in state["mon"]["running"]["rules"] if r["kind"] == "record"), None)
    if r is None:
        return False, "no recording rule is loaded"
    try:
        node = pq.parse(r["expr"])
    except pq.PromQLError:
        return False, "the recording rule does not parse"
    wins = []

    def walk(n):
        if isinstance(n, tuple):
            if n and n[0] == "sel" and n[3]:
                wins.append(int(n[3]))
            for x in n[1:]:
                walk(x)
        elif isinstance(n, list):
            for x in n:
                walk(x)
    walk(node)
    if not wins:
        return False, "the recording rule has no range window"
    w = wins[0]
    label = f"{w // 60}m" if w % 60 == 0 else f"{w}s"
    if not r["name"].endswith(f"rate{label}"):
        return False, f"the rule computes a {label} rate but is named {r['name']}: the name should say what it records (…:rate{label})"
    return True, ""


def p10_quiet(state):
    d = what_if(state, lambda w: [w["listeners"][k]["params"].update(rps=40.0) for k in ("api-1:8080", "api-2:8080")])
    if alerts(d, "ApiTrafficLow"):
        return False, "ApiTrafficLow fires at healthy traffic (80 req/s): do not change the 5 req/s threshold"
    return True, ""


def p10_page(state):
    for p in (p10_data, p10_name):
        ok, why = p(state)
        if not ok:
            return False, why
    return _fire_notify("ApiTrafficLow", "team-pager", job="api")(state)


reg("prom-rate-window-no-data", "Traffic collapsed and the alert is silent",
    "api traffic dropped to about 2 requests per second 25 minutes ago. ApiTrafficLow was written for exactly this and has stayed "
    "green. Find out why the query behind it returns nothing, repair it properly (including what the recording rule is called), "
    "and make the page go out.",
    lambda s: s.__setitem__("mon", new_mon(**_p10())),
    [("data", "The api recording rule returns data", "The api job is scraped once a minute. How many samples does a [1m] window hold?", p10_data),
     ("name", "The recording rule's name states its window", "Prometheus naming convention is level:metric:operations: rate5m means a 5m window.", p10_name),
     ("page", "ApiTrafficLow is firing and notifying team-pager", "If you rename the recorded series, the alert must follow.", p10_page)],
    [p10_quiet], [])

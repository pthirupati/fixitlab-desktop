"""Prometheus practice labs: independent faults planted in prometheus.yml, the rule files and alertmanager.yml.

Every fault owns its own scrape job, rule or route. It has a `brk` mutation (what the lab starts with) and a `ref`
mutation (what a correct setup contains) over the same healthy base, so any set of faults with different slots composes.
"""

from __future__ import annotations

import copy

import yaml

from .monitoring_labs import (
    ALERTS_YML, AM_OK, AM_YML, LABS, LIM_COMMON, PROM_OK, PROM_YML, RECORD_YML, D, new_mon, what_if_mon, instant,
)
from .practice_ctr_combo import Fault, tasks_of, ticket_of, title_of
from .practice_prometheus_plan import PLAN

PAGER = "http://pager-bridge:9094/alert"
INTERNAL_CA = "/etc/prometheus/certs/internal-ca.pem"
FAULTS: list[Fault] = []
MUT: dict[str, dict] = {}


def fault(key, title, topics, *, brk=None, ref=None, listeners=None, fix, **kw):
    MUT[key] = {"brk": brk, "ref": ref, "listeners": listeners or {}}
    FAULTS.append(Fault(key=key, title=title, topics=tuple(topics.split()), setup=None, fix=(fix,), **kw))


# -- building blocks -----------------------------------------------------

def _listener(kind="app", scheme="http", path="/metrics", response_s=0.05, tls=None, **params):
    out = {"kind": kind, "scheme": scheme, "path": path, "response_s": response_s, "params": params}
    if tls:
        out["tls"] = {"cn": tls, "ca": "internal-ca"}
    return out


def _job(cfg, name, targets, env="prod", **extra):
    static = {"targets": list(targets)}
    if env:
        static["labels"] = {"env": env}
    cfg["prom"]["scrape_configs"].append({"job_name": name, **extra, "static_configs": [static]})


def _rule(cfg, group, alert, expr, *, severity="critical", summary="{{ $labels.instance }} needs attention", hold="5m"):
    body = {"alert": alert, "expr": expr, "for": hold, "labels": {"severity": severity} if severity else {},
            "annotations": {"summary": summary}}
    cfg["alerts"].append({"name": group, "rules": [body]})


def _record(cfg, group, record, expr):
    cfg["record"].append({"name": group, "rules": [{"record": record, "expr": expr}]})


def _route(cfg, team, receiver, **extra):
    cfg["am"]["route"]["routes"].insert(0, {"matchers": [f'team="{team}"'], "receiver": receiver, **extra})


def _receiver(cfg, name, url=PAGER):
    if not any(r["name"] == name for r in cfg["am"]["receivers"]):
        cfg["am"]["receivers"].append({"name": name, "webhook_configs": [{"url": url}]})


# -- predicates ----------------------------------------------------------

def _up(job, *addresses, series=None):
    def pred(state):
        d = D(state)
        rows = [t for t in d["targets"] if t["job"] == job]
        got = sorted(t["instance"] for t in rows)
        if got != sorted(addresses):
            return False, f"job {job} must scrape {', '.join(addresses)} (it currently has: {', '.join(got) or 'no targets'})"
        down = next((t for t in rows if t["health"] != "up"), None)
        if down:
            return False, f"{job} / {down['instance']} is DOWN: {down['last_error']}"
        if series and not instant(state, f'{series}{{job="{job}"}}', d):
            return False, f"job {job} is up but {series} is not stored"
        return True, ""
    return pred


def _firing(state, alert, patch=None):
    d = what_if_mon(state, patch or (lambda mon: None))
    return [a for a in d["alerts"] if a["rule"] == alert and a["state"] == "firing"]


def _params(address, **values):
    def patch(mon):
        mon["world"]["listeners"][address]["params"].update(values)
    return patch


def _gone(address):
    def patch(mon):
        mon["world"]["listeners"].pop(address, None)
    return patch


def _alerting(alert, address, healthy, *, bad=None, severity="critical", summary=False, max_for=None):
    """`alert` fires while the service is in trouble and stays quiet when it is healthy."""
    def pred(state):
        rows = _firing(state, alert, bad)
        if not rows:
            return False, f"{alert} does not fire although the problem it watches for is present (check the expression, then reload)"
        if _firing(state, alert, healthy):
            return False, f"{alert} also fires on a healthy service"
        if severity and rows[0]["labels"].get("severity") != severity:
            return False, f"{alert} must carry severity={severity}"
        if summary and address not in rows[0]["annotations"].get("summary", ""):
            return False, f"the summary of {alert} does not name the instance: {rows[0]['annotations'].get('summary', '')!r}"
        if max_for and rows[0]["for_s"] > max_for:
            return False, f"{alert} waits {int(rows[0]['for_s'] // 60)} minutes before firing"
        if max_for and rows[0]["for_s"] < 60:
            return False, f"{alert} must still wait at least a minute so one bad scrape does not page"
        return True, ""
    return pred


def _running_job(state, name):
    return next((j for j in state["mon"]["running"]["prom"].get("scrape_configs") or [] if j.get("job_name") == name), {})


def _routed(labels, *receivers):
    def pred(state):
        from .monitoring_labs import route_for
        got = sorted(set(route_for(state, labels)))
        want = sorted(receivers)
        shown = ", ".join(f'{k}="{v}"' for k, v in labels.items())
        return got == want, f"an alert with {shown} is delivered to {', '.join(got) or 'nobody'}, expected {', '.join(want)} (reload Alertmanager after editing)"
    return pred


# -- scraping ------------------------------------------------------------

fault("port", "redis exporter on the wrong port", "scrape-config service-discovery targets",
      brk=lambda c: _job(c, "redis", ["redis-1:9122"]), ref=lambda c: _job(c, "redis", ["redis-1:9121"]),
      listeners={"redis-1:9121": _listener()}, check=_up("redis", "redis-1:9121"),
      task="redis-1 is scraped successfully", hint="redis_exporter listens on 9121 on this platform.",
      symptom="The redis job has been DOWN since it was added.", look="Status > Targets, job redis", cause="the redis target uses a port nothing listens on.",
      fix="In prometheus.yml point job redis at redis-1:9121, then reload Prometheus.",
      objective="Read a scrape error and correct the target", learn="connection refused versus name lookup failures")

fault("path", "load balancer metrics path", "scrape-config targets exporters",
      brk=lambda c: _job(c, "haproxy", ["lb-1:8405"], metrics_path="/metric"), ref=lambda c: _job(c, "haproxy", ["lb-1:8405"]),
      listeners={"lb-1:8405": _listener()}, check=_up("haproxy", "lb-1:8405"),
      task="lb-1 is scraped successfully", hint="The load balancer serves the default /metrics path.",
      symptom="The haproxy target answers 404 to every scrape.", look="the scrape URL of job haproxy", cause="metrics_path is misspelled.",
      fix="Remove `metrics_path: /metric` from job haproxy (or set /metrics), then reload.",
      objective="Fix a metrics_path", learn="metrics_path")

fault("scheme", "vault scraped in plain HTTP", "tls scrape-config security",
      brk=lambda c: _job(c, "vault", ["vault-1:8200"]),
      ref=lambda c: _job(c, "vault", ["vault-1:8200"], scheme="https", tls_config={"ca_file": INTERNAL_CA}),
      listeners={"vault-1:8200": _listener(scheme="https", tls="vault-1")}, check=_up("vault", "vault-1:8200"),
      task="vault-1 is scraped over verified HTTPS", hint=f"Set scheme https and trust {INTERNAL_CA}.",
      symptom="The vault target returns HTTP 400 on every scrape.", look="the scheme of job vault", cause="vault only serves TLS, and the job speaks plain HTTP.",
      fix=f"Give job vault `scheme: https` and `tls_config: {{ca_file: {INTERNAL_CA}}}`, then reload.",
      objective="Scrape a TLS-only exporter", learn="scheme and tls_config")

fault("ca", "registry certificate distrusted", "tls security targets",
      brk=lambda c: _job(c, "registry", ["registry-1:5001"], scheme="https", tls_config={"ca_file": "/etc/prometheus/certs/other-ca.pem"}),
      ref=lambda c: _job(c, "registry", ["registry-1:5001"], scheme="https", tls_config={"ca_file": INTERNAL_CA}),
      listeners={"registry-1:5001": _listener(scheme="https", tls="registry-1")}, check=_up("registry", "registry-1:5001"),
      task="registry-1 is scraped with its certificate verified", hint="Point ca_file at the platform CA, do not switch verification off.",
      symptom="The registry target fails with an unknown-authority certificate error.", look="the tls_config of job registry",
      cause="the job trusts a decommissioned CA.", fix=f"Set ca_file of job registry to {INTERNAL_CA}, then reload.",
      objective="Trust the correct certificate authority", learn="ca_file")

fault("sni", "etcd certificate name", "tls targets security",
      brk=lambda c: _job(c, "etcd", ["etcd-1:2379"], scheme="https", tls_config={"ca_file": INTERNAL_CA}),
      ref=lambda c: _job(c, "etcd", ["etcd-1:2379"], scheme="https", tls_config={"ca_file": INTERNAL_CA, "server_name": "etcd.internal"}),
      listeners={"etcd-1:2379": _listener(scheme="https", tls="etcd.internal")}, check=_up("etcd", "etcd-1:2379"),
      task="etcd-1 is scraped with its certificate name verified", hint="The certificate is issued to etcd.internal: tell Prometheus to verify that name.",
      symptom="The etcd target reports that its certificate is valid for a different name.", look="the error text of job etcd",
      cause="the certificate is for etcd.internal but the target is addressed as etcd-1.", fix="Add `server_name: etcd.internal` to the tls_config of job etcd, then reload.",
      objective="Verify a certificate under its real name", learn="server_name")

fault("timeout", "slow SNMP exporter timing out", "scrape-config performance targets",
      brk=lambda c: _job(c, "snmp", ["snmp-1:9116"], scrape_timeout="5s"), ref=lambda c: _job(c, "snmp", ["snmp-1:9116"], scrape_timeout="10s"),
      listeners={"snmp-1:9116": _listener(response_s=8.0)}, check=_up("snmp", "snmp-1:9116"),
      task="snmp-1 is scraped within its timeout", hint="It needs about 8 seconds; the timeout may not exceed the scrape interval.",
      symptom="The snmp target fails with 'context deadline exceeded'.", look="scrape_timeout of job snmp", cause="the exporter needs 8s and the job allows 5s.",
      fix="Set `scrape_timeout: 10s` on job snmp, then reload.", objective="Size a scrape timeout", learn="scrape_timeout")

fault("limit", "kubelet rejected by sample_limit", "cardinality performance scrape-config",
      brk=lambda c: _job(c, "kubelet", ["kube-1:10250"], sample_limit=5), ref=lambda c: _job(c, "kubelet", ["kube-1:10250"], sample_limit=500),
      listeners={"kube-1:10250": _listener()},
      check=lambda s: _up("kubelet", "kube-1:10250")(s) if 0 < int(_running_job(s, "kubelet").get("sample_limit") or 0) <= 1000
      else (False, "job kubelet must keep a sample_limit between 1 and 1000 as a guard rail"),
      task="kubelet is scraped and still has a sample limit", hint="Raise the limit to fit the exporter (under 1000); do not remove it.",
      symptom="The kubelet target is DOWN with 'sample limit exceeded'.", look="sample_limit of job kubelet", cause="the limit is far below what the exporter returns.",
      fix="Set `sample_limit: 500` on job kubelet, then reload.", objective="Keep a sample limit that fits the target", learn="sample_limit")

fault("nojob", "database exporters not scraped", "service-discovery scrape-config exporters",
      brk=None, ref=lambda c: _job(c, "mysql", ["mysql-1:9104", "mysql-2:9104"]),
      listeners={"mysql-1:9104": _listener(), "mysql-2:9104": _listener()},
      check=lambda s: _up("mysql", "mysql-1:9104", "mysql-2:9104")(s) if instant(s, 'count(up{job="mysql",env="prod"}) == 2')
      else (False, "job mysql with targets mysql-1:9104 and mysql-2:9104 labelled env=prod is not being scraped"),
      task="Both MySQL exporters are scraped by a job named mysql with env=prod", hint="Add a scrape_configs entry with static_configs and labels.",
      symptom="The new MySQL servers mysql-1 and mysql-2 (exporter on :9104) do not appear in Prometheus at all.", look="the list of scrape jobs",
      cause="nobody added a job for them.", fix="Add job `mysql` with targets mysql-1:9104 and mysql-2:9104 and label env: prod, then reload.",
      objective="Add a scrape job", learn="static_configs and target labels")

fault("relabel", "JVM targets dropped by relabeling", "relabeling service-discovery targets",
      brk=lambda c: _job(c, "jmx", ["jmx-1:9404"], relabel_configs=[{"source_labels": ["__address__"], "regex": "jvm-.*", "action": "keep"}]),
      ref=lambda c: _job(c, "jmx", ["jmx-1:9404"], relabel_configs=[{"source_labels": ["__address__"], "regex": "jmx-.*", "action": "keep"}]),
      listeners={"jmx-1:9404": _listener()}, check=_up("jmx", "jmx-1:9404"),
      task="jmx-1 is kept by relabeling and scraped", hint="Compare the keep regex with the target address; see Status > Service Discovery.",
      symptom="The jmx job shows zero targets although one is configured.", look="Service Discovery: dropped targets of job jmx",
      cause="a keep rule matches a host prefix that does not exist.", fix="Change the keep regex of job jmx to `jmx-.*`, then reload.",
      objective="Debug dropped targets", learn="relabel_configs keep")

_DROP_GO = {"source_labels": ["__name__"], "regex": "go_.*", "action": "drop"}


def _nginx_ok(state):
    ok = _up("nginx", "nginx-1:9113", series="http_requests_total")(state)
    if not ok[0]:
        return ok
    return (not instant(state, 'go_goroutines{job="nginx"}'), "the go_ runtime series of nginx must still be dropped")


fault("mrelabel", "request metrics thrown away", "relabeling cardinality recording-rules",
      brk=lambda c: _job(c, "nginx", ["nginx-1:9113"], metric_relabel_configs=[{"source_labels": ["__name__"], "regex": "(go|http_requests)_.*", "action": "drop"}]),
      ref=lambda c: _job(c, "nginx", ["nginx-1:9113"], metric_relabel_configs=[dict(_DROP_GO)]),
      listeners={"nginx-1:9113": _listener()}, check=_nginx_ok,
      task="nginx request counters are stored while its go_ series stay dropped", hint="Only the go_ runtime metrics were meant to be dropped.",
      symptom="nginx is up but it has no request metrics at all.", look="metric_relabel_configs of job nginx",
      cause="the drop regex also matches http_requests_total.", fix="Make the drop regex of job nginx `go_.*`, then reload.",
      objective="Drop only the unwanted series", learn="metric_relabel_configs")


def _search_ok(state):
    ok = _up("search", "search-1:8080", series="http_requests_total")(state)
    if not ok[0]:
        return ok
    return (not instant(state, 'http_requests_by_user_total{job="search"}'), "the per-user series of search are still being stored")


fault("cardinality", "per-user series flooding storage", "cardinality performance relabeling",
      brk=lambda c: _job(c, "search", ["search-1:8080"]),
      ref=lambda c: _job(c, "search", ["search-1:8080"], metric_relabel_configs=[{"source_labels": ["__name__"], "regex": "http_requests_by_user_total", "action": "drop"}]),
      listeners={"search-1:8080": _listener(user_series=200)}, check=_search_ok,
      task="The per-user series of search are dropped at scrape time, the other metrics stay", hint="Drop http_requests_by_user_total with metric_relabel_configs.",
      symptom="Series count jumped: the search service exports one series per user id.", look="count by (__name__) ({job=\"search\"})",
      cause="http_requests_by_user_total has a user_id label.", fix="Add a metric_relabel_configs drop rule for http_requests_by_user_total to job search, then reload.",
      objective="Control label cardinality", learn="dropping series at ingestion")

fault("envlabel", "cart targets missing env", "labels service-discovery promql",
      brk=lambda c: _job(c, "cart", ["cart-1:8080"], env=""), ref=lambda c: _job(c, "cart", ["cart-1:8080"]),
      listeners={"cart-1:8080": _listener()},
      check=lambda s: (bool(instant(s, 'up{job="cart",env="prod"} == 1')), "no healthy series of job cart carries env=\"prod\""),
      task="The cart series carry env=prod", hint="Add labels under the static_configs entry, as the other jobs do.",
      symptom="The cart service is missing from every dashboard filtered on env=\"prod\".", look="the labels of job cart",
      cause="the target group has no env label.", fix="Add `labels: {env: prod}` to the static_configs of job cart, then reload.",
      objective="Attach target labels", learn="static labels")


# -- alerting rules ------------------------------------------------------

def _mem(metric):
    def mutate(c):
        _job(c, "mem", ["mem-1:9100"])
        _rule(c, "memory", "HighMemory", f'{metric}{{job="mem"}} / node_memory_MemTotal_bytes{{job="mem"}} < 0.10')
    return mutate


fault("metricname", "memory alert on a missing metric", "alerting-rules promql alerts",
      brk=_mem("node_memory_Available_bytes"), ref=_mem("node_memory_MemAvailable_bytes"),
      listeners={"mem-1:9100": _listener("node", mem_free=0.04)},
      check=_alerting("HighMemory", "mem-1:9100", _params("mem-1:9100", mem_free=0.6)),
      task="HighMemory fires for mem-1 and only when memory is low", hint="Query the metric name on its own and see what exists.",
      symptom="mem-1 is out of memory and HighMemory never fired.", look="the HighMemory expression in alerts.yml", cause="the expression uses a metric name no exporter exposes.",
      fix="Use node_memory_MemAvailable_bytes in HighMemory, then reload.", objective="Validate metric names in rules", learn="an empty vector never alerts")


def _disk(value):
    def mutate(c):
        _job(c, "storage", ["disk-1:9100"])
        _rule(c, "disk", "DiskAlmostFull", f'node_filesystem_avail_bytes{{job="storage",mountpoint="/"}} / node_filesystem_size_bytes{{job="storage",mountpoint="/"}} < {value}')
    return mutate


fault("threshold", "disk threshold in the wrong unit", "alerting-rules alerts promql",
      brk=_disk("0.001"), ref=_disk("0.10"), listeners={"disk-1:9100": _listener("node", disk_free=0.03)},
      check=_alerting("DiskAlmostFull", "disk-1:9100", _params("disk-1:9100", disk_free=0.5)),
      task="DiskAlmostFull fires below 10 percent free and stays quiet on a half empty disk", hint="The expression is a ratio between 0 and 1.",
      symptom="disk-1 has 3 percent free and no disk alert fired.", look="the threshold of DiskAlmostFull", cause="the threshold is a hundred times too small.",
      fix="Compare the DiskAlmostFull ratio with 0.10, then reload.", objective="Choose thresholds in the right unit", learn="ratios versus percentages")


def _queue(hold):
    def mutate(c):
        _job(c, "worker", ["worker-1:9100"])
        _rule(c, "load", "WorkerOverloaded", 'node_load1{job="worker"} > 4', hold=hold)
    return mutate


fault("forlong", "overload alert waiting for hours", "alerting-rules alerts alert-fatigue",
      brk=_queue("6h"), ref=_queue("5m"), listeners={"worker-1:9100": _listener("node", load1=9.0)},
      check=_alerting("WorkerOverloaded", "worker-1:9100", _params("worker-1:9100", load1=0.5), max_for=900),
      task="WorkerOverloaded fires after between 1 and 15 minutes", hint="Look at the for: duration of the rule.",
      symptom="worker-1 has been overloaded all afternoon and the alert is still only pending.", look="the Alerts page: WorkerOverloaded",
      cause="for: is six hours.", fix="Set `for: 5m` on WorkerOverloaded, then reload.", objective="Tune the pending period", learn="for:")


def _down(job_in_rule):
    def mutate(c):
        _job(c, "payments-db", ["pg-1:9187"])
        _rule(c, "database", "DatabaseDown", f'up{{job="{job_in_rule}"}} == 0', hold="2m")
    return mutate


fault("matcher", "database-down alert watching no job", "alerting-rules alerts absent",
      brk=_down("payments_db"), ref=_down("payments-db"), listeners={"pg-1:9187": _listener()},
      check=_alerting("DatabaseDown", "pg-1:9187", None, bad=_gone("pg-1:9187")),
      task="DatabaseDown would fire if pg-1 stopped answering", hint="Compare the job matcher of the rule with the job name on the Targets page.",
      symptom="A failover drill stopped the database exporter and DatabaseDown stayed silent.", look="the matcher in DatabaseDown",
      cause="the rule selects a job name that does not exist.", fix="Match job=\"payments-db\" in DatabaseDown, then reload.",
      objective="Test that an alert can actually fire", learn="label matchers")


def _sev(severity):
    def mutate(c):
        _job(c, "gateway", ["gw-1:9100"])
        _rule(c, "gateway", "GatewaySaturated", 'node_load1{job="gateway"} > 4', severity=severity)
    return mutate


fault("severity", "gateway alert without severity", "alerting-rules routing alerts",
      brk=_sev(""), ref=_sev("critical"), listeners={"gw-1:9100": _listener("node", load1=8.0)},
      check=_alerting("GatewaySaturated", "gw-1:9100", _params("gw-1:9100", load1=0.5)),
      task="GatewaySaturated is labelled severity=critical", hint="Routing decides by labels; give the rule a severity label.",
      symptom="GatewaySaturated fires but only lands in the default mailbox instead of paging.", look="the labels of GatewaySaturated",
      cause="the rule has no severity label, so no route matches it.", fix="Add `severity: critical` to the labels of GatewaySaturated, then reload.",
      objective="Label alerts for routing", learn="alert labels")


def _annot(template):
    def mutate(c):
        _job(c, "queue", ["mq-1:9100"])
        _rule(c, "queue", "BrokerBusy", 'node_load1{job="queue"} > 4', summary=template)
    return mutate


fault("annotation", "alert summary without a host", "alerting-rules annotations alerts",
      brk=_annot("{{ $labels.host }} is overloaded"), ref=_annot("{{ $labels.instance }} is overloaded"),
      listeners={"mq-1:9100": _listener("node", load1=7.0)},
      check=_alerting("BrokerBusy", "mq-1:9100", _params("mq-1:9100", load1=0.4), summary=True),
      task="The BrokerBusy summary names the broken instance", hint="Template with a label the series really has.",
      symptom="The BrokerBusy page reads ' is overloaded' without saying which broker.", look="the annotations of BrokerBusy",
      cause="the template refers to a label that does not exist.", fix="Use {{ $labels.instance }} in the BrokerBusy summary, then reload.",
      objective="Write useful alert annotations", learn="templating $labels")


def _ratio(expr):
    def mutate(c):
        _job(c, "checkout", ["checkout-1:8080"])
        _rule(c, "errors", "CheckoutErrors", expr)
    return mutate


_E = 'rate(http_requests_total{job="checkout",code=~"5.."}[5m])'
_T = 'rate(http_requests_total{job="checkout"}[5m])'
fault("ratio", "error ratio that is always one", "promql alerting-rules aggregation",
      brk=_ratio(f"{_E} / {_T} > 0.05"), ref=_ratio(f"sum by (job) ({_E}) / sum by (job) ({_T}) > 0.05"),
      listeners={"checkout-1:8080": _listener(err_ratio=0.2)},
      check=_alerting("CheckoutErrors", "checkout-1:8080", _params("checkout-1:8080", err_ratio=0.001)),
      task="CheckoutErrors fires above 5 percent errors and is quiet on a healthy service", hint="Aggregate numerator and denominator before dividing.",
      symptom="CheckoutErrors fires all the time, even when almost every request succeeds.", look="run both halves of the CheckoutErrors expression",
      cause="without sum() each 5xx series is only divided by itself.", fix="Divide sum by (job) of the 5xx rate by sum by (job) of all requests in CheckoutErrors, then reload.",
      objective="Compute an error ratio", learn="vector matching and aggregation")


def _raw(expr):
    def mutate(c):
        _job(c, "login", ["login-1:8080"])
        _rule(c, "login", "LoginFailures", expr)
    return mutate


fault("counter", "alert on a raw counter", "promql rate alerting-rules",
      brk=_raw('http_requests_total{job="login",code="500"} > 100'), ref=_raw('rate(http_requests_total{job="login",code="500"}[5m]) > 1'),
      listeners={"login-1:8080": _listener(err_ratio=0.3)},
      check=_alerting("LoginFailures", "login-1:8080", _params("login-1:8080", err_ratio=0.0005)),
      task="LoginFailures alerts on the current error rate, not the lifetime total", hint="Counters only ever grow: alert on rate(), here more than 1 error per second.",
      symptom="LoginFailures has been firing for weeks although logins work.", look="the LoginFailures expression",
      cause="it compares the ever-growing counter with a fixed number.", fix="Use rate(http_requests_total{job=\"login\",code=\"500\"}[5m]) > 1 in LoginFailures, then reload.",
      objective="Alert on rates", learn="rate() on counters")


# -- recording rules -----------------------------------------------------

def _agg(expr):
    def mutate(c):
        _job(c, "billing", ["billing-1:8080", "billing-2:8080"])
        _record(c, "billing", "instance:http_requests:rate5m", expr)
    return mutate


fault("recordagg", "recording rule losing the instance", "recording-rules aggregation promql",
      brk=_agg('sum(rate(http_requests_total{job="billing"}[5m]))'),
      ref=_agg('sum by (instance) (rate(http_requests_total{job="billing"}[5m]))'),
      listeners={"billing-1:8080": _listener(), "billing-2:8080": _listener(rps=10.0)},
      check=lambda s: (sorted(r["metric"].get("instance", "") for r in instant(s, "instance:http_requests:rate5m")) == ["billing-1:8080", "billing-2:8080"],
                       "instance:http_requests:rate5m must hold one series per billing instance"),
      task="instance:http_requests:rate5m has one series per billing instance", hint="Keep the instance label in the aggregation.",
      symptom="The per-instance request panel shows a single nameless line for billing.", look="query instance:http_requests:rate5m",
      cause="sum() without by (instance) removes the label.", fix="Use sum by (instance) (rate(...)) in the recording rule, then reload.",
      objective="Aggregate without losing labels", learn="by ()")


def _p95(expr):
    def mutate(c):
        _job(c, "catalog", ["catalog-1:8080"])
        _record(c, "latency", "job:request_seconds:p95", expr)
    return mutate


_B = 'rate(http_request_duration_seconds_bucket{job="catalog"}[5m])'


def _p95_ok(state):
    rows = instant(state, "job:request_seconds:p95")
    ok = len(rows) == 1 and rows[0]["metric"].get("job") == "catalog" and 0 < float(rows[0]["value"][1]) < 5
    return ok, "job:request_seconds:p95 must return the catalog 95th percentile in seconds"


fault("quantile", "latency percentile without buckets", "recording-rules histograms promql",
      brk=_p95(f"histogram_quantile(0.95, sum by (job) ({_B}))"), ref=_p95(f"histogram_quantile(0.95, sum by (job, le) ({_B}))"),
      listeners={"catalog-1:8080": _listener()}, check=_p95_ok,
      task="job:request_seconds:p95 returns a real percentile", hint="histogram_quantile needs the le label.",
      symptom="The recorded p95 latency of catalog returns nothing.", look="the job:request_seconds:p95 rule",
      cause="the aggregation drops le.", fix="Aggregate with sum by (job, le) before histogram_quantile, then reload.",
      objective="Query percentiles from histograms", learn="histogram_quantile and le")


def _chain(expr):
    def mutate(c):
        _job(c, "ledger", ["ledger-1:8080"])
        _record(c, "ledger", "job:http_errors:ratio", 'sum by (job) (rate(http_requests_total{job="ledger",code=~"5.."}[5m])) / sum by (job) (rate(http_requests_total{job="ledger"}[5m]))')
        _rule(c, "ledger-slo", "LedgerSLOBurn", expr)
    return mutate


fault("chain", "alert reading a misnamed recording", "recording-rules slo alerting-rules",
      brk=_chain("job:http_errors:ratio5m > 0.02"), ref=_chain("job:http_errors:ratio > 0.02"),
      listeners={"ledger-1:8080": _listener(err_ratio=0.1)},
      check=_alerting("LedgerSLOBurn", "ledger-1:8080", _params("ledger-1:8080", err_ratio=0.001), summary=False),
      task="LedgerSLOBurn fires from the recorded error ratio", hint="Compare the name the alert queries with the name the recording rule writes.",
      symptom="The ledger error budget burned down and LedgerSLOBurn never fired.", look="recording.yml next to the LedgerSLOBurn expression",
      cause="the alert queries a series name that is never recorded.", fix="Make LedgerSLOBurn query job:http_errors:ratio, then reload.",
      objective="Chain an alert onto a recording rule", learn="recorded series names")


# -- alertmanager --------------------------------------------------------

def _am(*steps):
    def mutate(c):
        for step in steps:
            step(c)
    return mutate


def _recv(name, url=PAGER):
    return lambda c: _receiver(c, name, url)


def _rt(team, receiver, **extra):
    return lambda c: _route(c, team, receiver, **copy.deepcopy(extra))


fault("receiver", "database alerts going to chat", "alertmanager routing alerts",
      brk=_am(_recv("db-pager"), _rt("db", "team-slack")), ref=_am(_recv("db-pager"), _rt("db", "db-pager")),
      check=_routed({"team": "db", "severity": "critical"}, "db-pager"),
      task="team=db alerts are delivered to db-pager", hint="Check the receiver of the team=\"db\" route.",
      symptom="A critical database alert showed up in chat instead of paging the database on-call.", look="the team=\"db\" route in alertmanager.yml",
      cause="the route names the wrong receiver.", fix="Set the receiver of the team=\"db\" route to db-pager and reload Alertmanager.",
      objective="Route alerts to the owning team", learn="routes and receivers")


def _url(url):
    def pred(state):
        ok = _routed({"team": "sec"}, "sec-webhook")(state)
        if not ok[0]:
            return ok
        recv = next((r for r in state["mon"]["running_am"].get("receivers") or [] if r.get("name") == "sec-webhook"), {})
        urls = [w.get("url") for w in recv.get("webhook_configs") or []]
        return urls == [url], f"sec-webhook posts to {urls}, which is not the pager bridge endpoint {url}"
    return pred


fault("url", "security webhook pointing nowhere", "alertmanager routing webhooks",
      brk=_am(_recv("sec-webhook", "http://pager-bridge:9095/alert"), _rt("sec", "sec-webhook")),
      ref=_am(_recv("sec-webhook"), _rt("sec", "sec-webhook")), check=_url(PAGER),
      task="sec-webhook posts to the pager bridge", hint=f"The pager bridge listens at {PAGER}.",
      symptom="Security alerts are routed but the webhook never arrives.", look="the sec-webhook receiver",
      cause="the webhook URL has the wrong port.", fix=f"Set the sec-webhook url to {PAGER} and reload Alertmanager.",
      objective="Fix a webhook receiver", learn="webhook_configs")

fault("typo", "payments route never matching", "alertmanager routing",
      brk=_am(_recv("payments-pager"), _rt("paymnets", "payments-pager")), ref=_am(_recv("payments-pager"), _rt("payments", "payments-pager")),
      check=_routed({"team": "payments", "severity": "warning"}, "payments-pager"),
      task="team=payments alerts are delivered to payments-pager", hint="Use the routing test with team=payments.",
      symptom="The payments team never receives its warnings.", look="the matchers of the payments route", cause="the matcher value is misspelled.",
      fix="Correct the matcher to team=\"payments\" and reload Alertmanager.", objective="Test routing with real labels", learn="matchers")


def _audit(cont):
    return _am(_recv("finance-pager"), _recv("audit-log"), _rt("fin", "finance-pager"), _rt("fin", "audit-log", **({"continue": True} if cont else {})))


fault("continue", "finance alerts skipping a receiver", "alertmanager routing",
      brk=_audit(False), ref=_audit(True), check=_routed({"team": "fin", "severity": "critical"}, "audit-log", "finance-pager"),
      task="team=fin alerts reach both audit-log and finance-pager", hint="Sibling routes are only tried when the first match says to go on.",
      symptom="Finance alerts are written to the audit log but never page finance.", look="the two team=\"fin\" routes",
      cause="the first matching route stops evaluation.", fix="Add `continue: true` to the audit-log route and reload Alertmanager.",
      objective="Deliver to several receivers", learn="continue")


def _order(first):
    catch = {"matchers": ['team=~"infra|platform"'], "receiver": "team-slack"}
    crit = {"matchers": ['team="platform"', 'severity="critical"'], "receiver": "platform-pager"}

    def mutate(c):
        _receiver(c, "platform-pager")
        routes = [crit, catch] if first else [catch, crit]
        c["am"]["route"]["routes"][0:0] = copy.deepcopy(routes)
    return mutate


def _order_ok(state):
    ok = _routed({"team": "platform", "severity": "critical"}, "platform-pager")(state)
    if not ok[0]:
        return ok
    return _routed({"team": "platform", "severity": "warning"}, "team-slack")(state)


fault("order", "critical route shadowed", "alertmanager routing",
      brk=_order(False), ref=_order(True), check=_order_ok,
      task="Critical platform alerts page platform-pager while warnings stay in team-slack", hint="The first matching route wins: put the more specific one first.",
      symptom="Critical platform alerts only reach chat.", look="the order of the platform routes", cause="a broad route stands before the specific one.",
      fix="Move the team=\"platform\", severity=\"critical\" route above the team=~\"infra|platform\" route and reload Alertmanager.",
      objective="Order a routing tree", learn="first match wins")


def _repeat(value):
    return _am(_recv("ops-pager"), _rt("ops", "ops-pager", repeat_interval=value))


def _repeat_ok(state):
    from . import monitoring_world as W
    routes = [r for r in state["mon"]["running_am"]["route"].get("routes") or [] if r.get("receiver") == "ops-pager"]
    hours = W.dur(routes[0].get("repeat_interval", "4h"), 0) / 3600 if routes else 0
    return (bool(routes) and 1 <= hours <= 12, "the ops route must repeat an unresolved alert every 1 to 12 hours")


fault("repeat", "unacknowledged pages repeating weekly", "alertmanager grouping alert-fatigue",
      brk=_repeat("168h"), ref=_repeat("4h"), check=_repeat_ok,
      task="The ops route repeats unresolved alerts every 1 to 12 hours", hint="Look at repeat_interval on the ops route.",
      symptom="An ops alert paged once and was not sent again for a week while it kept firing.", look="the team=\"ops\" route",
      cause="repeat_interval is a week.", fix="Set repeat_interval: 4h on the team=\"ops\" route and reload Alertmanager.",
      objective="Tune notification repetition", learn="repeat_interval")


def _group(by):
    return _am(_recv("net-pager"), _rt("net", "net-pager", group_by=by))


def _group_ok(state):
    routes = [r for r in state["mon"]["running_am"]["route"].get("routes") or [] if r.get("receiver") == "net-pager"]
    by = routes[0].get("group_by") if routes else []
    return (bool(by) and "alertname" in by and "instance" in by, "the net route must group by alertname and instance")


fault("group", "network alerts merged into one page", "alertmanager grouping",
      brk=_group(["env"]), ref=_group(["alertname", "instance"]), check=_group_ok,
      task="The net route groups notifications by alertname and instance", hint="group_by decides which alerts share a notification.",
      symptom="Unrelated network problems on different devices arrive as one unreadable notification.", look="group_by of the team=\"net\" route",
      cause="everything with the same env is grouped together.", fix="Set group_by: [alertname, instance] on the team=\"net\" route and reload Alertmanager.",
      objective="Group notifications sensibly", learn="group_by")


def _inhibit(equal):
    def mutate(c):
        rule = {"source_matchers": ['severity="critical"'], "target_matchers": ['severity="warning"']}
        if equal:
            rule["equal"] = equal
        c["am"]["inhibit_rules"] = [rule]
    return mutate


def _inhibit_ok(state):
    rules = state["mon"]["running_am"].get("inhibit_rules") or []
    ok = bool(rules) and all("instance" in (r.get("equal") or []) for r in rules)
    return ok, "a critical alert must only silence warnings of the same instance (and the inhibition must stay)"


fault("inhibit", "one critical silencing all warnings", "alertmanager inhibition",
      brk=_inhibit(None), ref=_inhibit(["instance"]), check=_inhibit_ok,
      task="Inhibition only applies between alerts of the same instance", hint="An inhibit rule needs an equal: list.",
      symptom="While any critical alert fires, every warning in the company goes quiet.", look="inhibit_rules in alertmanager.yml",
      cause="the inhibit rule has no equal: list.", fix="Add `equal: [instance]` to the inhibit rule and reload Alertmanager.",
      objective="Scope an inhibit rule", learn="inhibit_rules equal")

BY_KEY = {f.key: f for f in FAULTS}


def chosen(slug):
    return [BY_KEY[k] for k in PLAN[slug]]


def build(keys, which):
    """which = 'brk' or 'ref' -> {path: text} for the four files of the lab."""
    cfg = {"prom": yaml.safe_load(PROM_OK), "alerts": [], "record": [], "am": yaml.safe_load(AM_OK)}
    for k in keys:
        if MUT[k][which]:
            MUT[k][which](cfg)
    dump = lambda doc: yaml.safe_dump(doc, sort_keys=False, width=1000)
    return {PROM_YML: dump(cfg["prom"]), ALERTS_YML: dump({"groups": cfg["alerts"]}), RECORD_YML: dump({"groups": cfg["record"]}),
            AM_YML: dump(cfg["am"])}


def reference_steps(slug):
    return [("write", path, text) for path, text in build(PLAN[slug], "ref").items()] + [("reload",), ("reload_am",)]


def _hosts(keys):
    return {addr: spec for k in keys for addr, spec in MUT[k]["listeners"].items()}


def _nothing_removed(slug):
    ref = yaml.safe_load(build(PLAN[slug], "ref")[PROM_YML])
    brk = build(PLAN[slug], "brk")
    jobs = {j["job_name"] for j in yaml.safe_load(brk[PROM_YML])["scrape_configs"]}
    alerts = {r["alert"] for g in yaml.safe_load(brk[ALERTS_YML])["groups"] for r in g["rules"]}
    assert jobs <= {j["job_name"] for j in ref["scrape_configs"]}

    def pred(state):
        running = state["mon"]["running"]
        have = {j["job_name"] for j in running["prom"].get("scrape_configs") or []}
        if jobs - have:
            return False, f"scrape job(s) {', '.join(sorted(jobs - have))} were removed"
        names = {r["name"] for r in running["rules"] if r["kind"] == "alert"}
        if alerts - names:
            return False, f"alert rule(s) {', '.join(sorted(alerts - names))} were removed"
        if any((j.get("tls_config") or {}).get("insecure_skip_verify") for j in running["prom"].get("scrape_configs") or []):
            return False, "certificate verification was switched off (insecure_skip_verify)"
        return True, ""
    return pred


def _register(slug):
    faults = chosen(slug)
    keys = PLAN[slug]

    def lab_setup(state):
        extra = _hosts(keys)

        def world(w):
            for n, address in enumerate(sorted(extra), 1):
                w["hosts"].setdefault(address.rsplit(":", 1)[0], f"10.0.20.{n}")
                w["listeners"][address] = copy.deepcopy(extra[address])
        state["mon"] = new_mon(build(keys, "brk"), world=world)

    LABS.register(slug, title=title_of("Prometheus", faults), ticket=ticket_of(faults, "The monitoring stack is not doing its job."),
                  setup=lab_setup, tasks=tasks_of(faults), constraints=[_nothing_removed(slug)], limitations=LIM_COMMON)


for _slug in PLAN:
    _register(_slug)


# academy series -> the faults that teach the topic in its name
TOPICS = {
    'exporters': ('port', 'path', 'scheme', 'timeout'),
    'recording-rules': ('recordagg', 'chain', 'quantile'),
    'service-discovery': ('nojob', 'relabel'),
    'promql': ('ratio', 'counter', 'recordagg', 'quantile'),
    'tsdb': ('cardinality', 'limit', 'mrelabel'),
    'labels': ('envlabel', 'severity', 'relabel'),
}

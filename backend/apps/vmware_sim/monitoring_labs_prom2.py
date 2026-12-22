"""Prometheus / Alertmanager labs, second set (slugs `prom-*`): slow scrapes, service discovery, blackbox probing, Pushgateway,
federation, remote_write, histograms, predict_linear, Alertmanager grouping / continue / time intervals, recording-rule
aggregation, sample limits, greedy metric relabeling, instance rewriting and vector matching.

Same contract as monitoring_labs_prom: the fault is in the files the learner edits, every task is a predicate over what the
world derives (targets, query results, alert states, delivery, shipped series), nothing is a flag.
"""

from __future__ import annotations

import calendar
import json
import re

from . import monitoring_promql as pq
from . import monitoring_world as W
from .monitoring_labs import (
    AM_OK, AM_YML, ALERTS_YML, LABS, LIM_COMMON, PROM_OK, PROM_YML, RECORD_YML, D, alerts, am_loaded, files_loaded, instant,
    new_mon, route_for, running_job, targets, what_if, what_if_mon,
)
from .monitoring_labs_prom import _fire_notify

LIM = LIM_COMMON


def reg(slug, title, ticket, setup, tasks, constraints=None, limits=None):
    LABS.register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints, limitations=LIM + (limits or []))


def _chain(*preds):
    def pred(state):
        for p in preds:
            ok, why = p(state)
            if not ok:
                return False, why
        return True, ""
    return pred


def _loaded_ok(state):
    ok, why = files_loaded(state)
    return (True, "") if ok else (False, why)


def _jobs_intact(*jobs):
    def pred(state):
        have = {j.get("job_name") for j in state["mon"]["running"]["prom"].get("scrape_configs") or []}
        missing = [j for j in jobs if j not in have]
        return (False, f"job {missing[0]} was removed from the running configuration: repair it, do not delete it") if missing else (True, "")
    return pred


def _setup(**kw):
    return lambda s: s.__setitem__("mon", new_mon(**kw))


def _ts(y, mo, d, h=0, mi=0):
    return float(calendar.timegm((y, mo, d, h, mi, 0)))


def _num(expr_text):
    """Evaluate a constant PromQL expression (for example `4 * 3600`) to a number, or None."""
    try:
        res = pq.run(expr_text, pq.Context(lambda n, m: [], 0.0))
        return float(res["result"][1]) if res["resultType"] == "scalar" else None
    except Exception:
        return None


def _vals(rows):
    return {tuple(sorted((k, v) for k, v in r["metric"].items())): float(r["value"][1]) for r in rows}


# ── 11. a slow exporter and a scrape timeout ───────────────────────────────

P11_RULES = """\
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
"""


def _p11():
    def ls(w):
        w["api-2:8080"]["response_s"] = 14.0  # a heavy /metrics page: takes 14 s to render
    return {"files": {PROM_YML: PROM_OK, ALERTS_YML: P11_RULES, AM_YML: AM_OK}, "listeners": ls}


def p11_up(state):
    rows = [t for t in targets(D(state), "api") if t["instance"].startswith("api-2")]
    if not rows:
        return False, "the api job no longer scrapes api-2"
    if rows[0]["health"] != "up":
        ok, why = files_loaded(state)
        return False, f"api-2 is DOWN: {rows[0]['last_error']}" + ("" if ok else f" ({why})")
    return True, ""


def p11_bounds(state):
    ok, why = p11_up(state)
    if not ok:
        return False, why
    rows = [t for t in targets(D(state), "api")]
    if any(t["interval_s"] > 60 for t in rows):
        return False, f"the api job now scrapes every {int(rows[0]['interval_s'])}s: keep the scrape interval at 60s or less so alerts and rate() windows keep working"
    if any(t["timeout_s"] > t["interval_s"] for t in rows):
        return False, "the scrape timeout must not be greater than the scrape interval"
    return True, ""


def p11_clear(state):
    ok, why = p11_bounds(state)
    if not ok:
        return False, why
    d = D(state)
    if alerts(d, "ApiDown"):
        return False, "ApiDown is still active"
    if not instant(state, 'rate(http_requests_total{instance="api-2:8080"}[2m])', d):
        return False, "rate(http_requests_total[2m]) returns nothing for api-2: the window must hold two samples at the new interval"
    return True, ""


def p11_rule_kept(state):
    r = next((x for x in state["mon"]["running"]["rules"] if x["name"] == "ApiDown"), None)
    if r is None or "up" not in r["expr"]:
        return False, "the ApiDown rule must stay: fix the scrape, do not remove the alert"
    return True, ""


reg("prom-scrape-timeout-slow", "api-2 flaps DOWN with 'context deadline exceeded'",
    "ApiDown has been firing for api-2 since the last release even though the service answers users. The Targets page says "
    "'context deadline exceeded'. Find out why Prometheus gives up, fix the scrape settings of that job without hiding the problem, "
    "reload, and make sure the false page clears.",
    _setup(**_p11()),
    [("up", "api-2 is scraped successfully", "Read the error and the 'Scrape duration' idea: a scrape is cancelled at scrape_timeout. The global default is 10s.", p11_up),
     ("bounds", "The interval stays at 60s or less and the timeout fits inside it", "scrape_timeout may never exceed scrape_interval, and the interval drives alert latency.", p11_bounds),
     ("clear", "ApiDown is clear and rate() has data for api-2", "Reload, then query rate(http_requests_total{instance=\"api-2:8080\"}[2m]).", p11_clear)],
    [_jobs_intact("prometheus", "node", "api"), p11_rule_kept], ["The slow page is a property of the exporter in this lab; only the Prometheus side can be changed."])


# ── 12. file-based service discovery ───────────────────────────────────────

TARGETS_JSON_BAD = """\
[
  {
    "targets": ["api-1:8080", "api-2:8080"],
    "labels": {"enviroment": "prod", "team": "api"},
  }
]
"""
P12_PROM = PROM_OK.replace("""  - job_name: api
    static_configs:
      - targets: ['api-1:8080', 'api-2:8080']
        labels: {env: prod}
""", """  - job_name: api
    file_sd_configs:
      - files:
          - /etc/prometheus/targets/*.yml
""")
P12_RULES = """\
groups:
  - name: availability
    rules:
      - alert: ApiDown
        expr: up{job="api", env="prod"} == 0
        for: 2m
        labels:
          severity: critical
          team: api
        annotations:
          summary: "{{ $labels.instance }} is down"
"""
TGT_API = "/etc/prometheus/targets/api.json"


def _p12():
    return {"files": {PROM_YML: P12_PROM, ALERTS_YML: P12_RULES, AM_YML: AM_OK, TGT_API: TARGETS_JSON_BAD}}


def p12_discover(state):
    ok, why = files_loaded(state)
    d = D(state)
    rows = targets(d, "api")
    if len(rows) != 2:
        errs = [e["error"] for e in d["sd_errors"] if e["job"] == "api"]
        return False, (errs[0] if errs else "the api job discovers no targets") + ("" if ok else f" ({why})")
    return True, ""


def p12_labels(state):
    ok, why = p12_discover(state)
    if not ok:
        return False, why
    for t in targets(D(state), "api"):
        if t["labels"].get("env") != "prod":
            return False, f"{t['instance']} has no env=\"prod\" label (labels: {sorted(t['labels'])}): the alert and the dashboards select on env"
    return True, ""


def p12_verify(state):
    ok, why = p12_labels(state)
    if not ok:
        return False, why
    d = D(state)
    up = instant(state, 'count(up{job="api", env="prod"} == 1)', d)
    if not up or float(up[0]["value"][1]) != 2:
        return False, "count(up{job=\"api\", env=\"prod\"} == 1) is not 2: both api targets must be up with the prod label"

    def down(mon):
        mon["world"]["listeners"].pop("api-2:8080", None)
    rows = alerts(what_if_mon(state, down), "ApiDown")
    if not any(a["labels"].get("instance") == "api-2:8080" for a in rows):
        return False, "ApiDown would not fire if api-2 went down"
    return True, ""


def p12_static(state):
    job = running_job(state, "api")
    if not job.get("file_sd_configs"):
        return False, "the api job must keep using file-based service discovery: do not paste the targets back as static_configs"
    return True, ""


reg("prom-file-sd-targets", "The api job discovers no targets after the move to file SD",
    "The platform team moved the api job from static_configs to file-based service discovery and the job now has no targets at all, "
    "so ApiDown cannot fire either. Find why nothing is discovered, repair the discovery file so that both targets are scraped with "
    "the labels the alert expects, and prove the alert is armed.",
    _setup(**_p12()),
    [("discover", "The api job discovers both targets", "Check the Service Discovery errors first: is the file even matched by the pattern, and does it parse?", p12_discover),
     ("labels", "Both targets carry env=\"prod\"", "A discovery file is JSON: compare its label names with what the alert selects.", p12_labels),
     ("verify", "count(up{job=\"api\", env=\"prod\"} == 1) is 2 and ApiDown is armed", "Discovery files are re-read without a reload; prometheus.yml changes need one.", p12_verify)],
    [p12_static, _jobs_intact("prometheus", "node", "api")], ["File discovery is modelled as a read of the files shown in the Lab workbench; refresh_interval is not modelled."])


# ── 13. a job that vanished: absent() ──────────────────────────────────────

P13_README = """\
api targets (inventory export, 2026-10-27)
  api-1:8080   env=prod team=api
  api-2:8080   env=prod team=api
The file api.json is generated by the deploy job. A bad run wrote [] last night.
"""
P13_RULES = P12_RULES


def _p13():
    return {"files": {PROM_YML: P12_PROM.replace("/etc/prometheus/targets/*.yml", "/etc/prometheus/targets/*.json"), ALERTS_YML: P13_RULES,
                      AM_YML: AM_OK, TGT_API: "[]\n", "/etc/prometheus/targets/README": P13_README},
            "readonly": ["/etc/prometheus/targets/README"]}


def _absent_rules(state):
    return [r for r in state["mon"]["running"]["rules"] if r["kind"] == "alert" and ("absent(" in r["expr"] or "absent_over_time(" in r["expr"])]


def p13_restore(state):
    rows = targets(D(state), "api")
    if len(rows) != 2:
        return False, "the api job still discovers no targets: api.json was emptied by the failed deploy run (see the README for the inventory)"
    if any(t["labels"].get("env") != "prod" for t in rows):
        return False, "restored targets need env=\"prod\""
    return True, ""


def p13_absent_rule(state):
    ok, why = files_loaded(state)
    if not ok:
        return False, why
    if not _absent_rules(state):
        return False, "no alerting rule uses absent(): when a job disappears up == 0 never matches anything, so ApiDown stays silent"

    def wipe(mon):
        mon["files"][TGT_API] = "[]\n"
    rows = what_if_mon(state, wipe)["alerts"]
    hit = [a for a in rows if a["rule"] != "ApiDown" and a["rule"] in {r["name"] for r in _absent_rules(state)}]
    if not hit:
        return False, "with api.json emptied again, none of your absent() rules fires: the selector must match the job that vanished"
    return True, ""


def p13_page(state):
    ok, why = _chain(p13_restore, p13_absent_rule)(state)
    if not ok:
        return False, why

    def wipe(mon):
        mon["files"][TGT_API] = "[]\n"
    d2 = what_if_mon(state, wipe)
    hit = [a for a in d2["alerts"] if a["rule"] in {r["name"] for r in _absent_rules(state)}]
    sev = hit[0]["labels"].get("severity", "")
    if sev != "critical":
        return False, f"a vanished production job is a critical page, the rule labels it severity={sev or '(none)'}"
    if route_for(state, hit[0]["labels"]) != ["team-pager"]:
        return False, f"the absent() alert would be routed to {route_for(state, hit[0]['labels']) or 'nobody'}, expected team-pager"
    return True, ""


def p13_quiet(state):
    d = D(state)
    ok, _ = p13_restore(state)
    if ok and [a for a in d["alerts"] if a["rule"] in {r["name"] for r in _absent_rules(state)}]:
        return False, "the absent() alert fires while both api targets are present: it must only fire when the job has no series"

    def down(mon):
        mon["world"]["listeners"].pop("api-2:8080", None)
    r = alerts(what_if_mon(state, down), "ApiDown")
    if ok and not any(a["labels"].get("instance") == "api-2:8080" for a in r):
        return False, "ApiDown (up == 0) must keep working for a single dead target"
    return True, ""


reg("prom-absent-vanished-job", "api was down for 40 minutes and nothing fired",
    "api-1 and api-2 were unreachable for 40 minutes last night and ApiDown never fired. The Targets page shows no api job at all. "
    "Restore the targets, then make Prometheus page when the whole job disappears (up == 0 cannot see a series that does not exist) "
    "without paging while the job is healthy.",
    _setup(**_p13()),
    [("restore", "api.json lists both api targets again", "The discovery file was overwritten with an empty list. The README beside it holds the inventory.", p13_restore),
     ("absent", "A rule fires when the api job has no series", "absent(up{job=\"api\"}) returns 1 only when nothing matches the selector.", p13_absent_rule),
     ("page", "That alert is critical and reaches team-pager", "Give the rule severity: critical and a for: of a few minutes, then use the routing test on its labels.", p13_page)],
    [p13_quiet, _jobs_intact("prometheus", "node", "api")], [])


# ── 14. blackbox probing ───────────────────────────────────────────────────

BB_PROM = PROM_OK + """
  - job_name: blackbox-http
    metrics_path: /metrics
    params:
      module: [http_2xxx]
    static_configs:
      - targets:
          - https://payments.internal:8443/health
          - http://api-1:8080/healthz
          - http://api-2:8080/healthz
    relabel_configs:
      - source_labels: [__address__]
        target_label: __param_target
      - target_label: __address__
        replacement: blackbox:9115
"""
BB_RULES = """\
groups:
  - name: probes
    rules:
      - alert: ProbeDown
        expr: up{job="blackbox-http"} == 0
        for: 2m
        labels:
          severity: critical
          team: api
        annotations:
          summary: "{{ $labels.instance }} fails its HTTP probe"
"""
BB_TARGETS = ["https://payments.internal:8443/health", "http://api-1:8080/healthz", "http://api-2:8080/healthz"]


def _p14():
    def ls(w):
        w["blackbox:9115"] = {"kind": "blackbox", "path": "/probe", "scheme": "http", "response_s": 0.2, "probe_targets": {
            "https://payments.internal:8443/health": {"http_status": 200, "ssl_days": 11, "duration": 0.18},
            "http://api-1:8080/healthz": {"http_status": 200, "duration": 0.03},
            "http://api-2:8080/healthz": {"http_status": 503, "duration": 0.9}}}
    return {"files": {PROM_YML: BB_PROM, ALERTS_YML: BB_RULES, AM_YML: AM_OK}, "listeners": ls}


def p14_scrape(state):
    rows = targets(D(state), "blackbox-http")
    if len(rows) != 3:
        return False, "the blackbox-http job must scrape three targets"
    bad = [t for t in rows if t["health"] != "up"]
    if bad:
        ok, why = files_loaded(state)
        return False, f"{bad[0]['scrape_url']} is DOWN: {bad[0]['last_error']}" + ("" if ok else f" ({why})")
    return True, ""


def p14_labels(state):
    ok, why = p14_scrape(state)
    if not ok:
        return False, why
    d = D(state)
    rows = instant(state, 'probe_success{job="blackbox-http"}', d)
    inst = sorted(r["metric"].get("instance", "") for r in rows)
    if inst != sorted(BB_TARGETS):
        return False, (f"probe_success is labelled instance={inst}: each series must carry the URL that was probed as its instance label, "
                       "otherwise three probes collapse into one")
    return True, ""


def p14_alert(state):
    ok, why = p14_labels(state)
    if not ok:
        return False, why
    d = D(state)
    rows = alerts(d, "ProbeDown")
    inst = {a["labels"].get("instance") for a in rows}
    if inst != {"http://api-2:8080/healthz"}:
        return False, (f"ProbeDown is active for {sorted(i or '(none)' for i in inst) or 'nothing'}: it must fire only for the endpoint that answers 503 "
                       "(up stays 1 for a failing probe: alert on probe_success)")
    return _fire_notify("ProbeDown", "team-pager", instance="http://api-2:8080/healthz")(state)


reg("prom-blackbox-probe-relabel", "The HTTP probes are DOWN and the one real outage is not paging",
    "Synthetic checks were added with the blackbox exporter, but every probe target shows DOWN or the three probes look like one. "
    "api-2's health endpoint really returns 503 and nobody was paged. Make Prometheus probe each URL through the exporter, keep the "
    "probed URL as the instance label, and alert on the probe result.",
    _setup(**_p14()),
    [("scrape", "All three probe targets are scraped through the exporter", "Read each error: the exporter listens on /probe, not /metrics, and only knows certain module names.", p14_scrape),
     ("labels", "probe_success has one series per probed URL", "Relabeling must copy the URL into __param_target, then into instance, before __address__ is replaced.", p14_labels),
     ("alert", "ProbeDown fires only for api-2 and pages team-pager", "up is 1 when the exporter answered, even if the probe failed: use probe_success == 0.", p14_alert)],
    [_jobs_intact("prometheus", "node", "api")],
    ["The exporter is modelled with three fixed probe targets and the modules http_2xx, http_post_2xx, tcp_connect and icmp; no packets are sent."])


# ── 15. Pushgateway and honor_labels ───────────────────────────────────────

PG_PROM = PROM_OK + """
  - job_name: pushgateway
    static_configs:
      - targets: ['pushgateway:9091']
"""
PG_RULES = """\
groups:
  - name: batch
    rules:
      - alert: BackupStale
        expr: time() - backup_last_success_timestamp_seconds{job="nightly_backup"} > 86400
        for: 5m
        labels:
          severity: warning
          team: db
        annotations:
          summary: "no successful backup of {{ $labels.instance }} for over a day"
"""


def _p15():
    def ls(w):
        w["pushgateway:9091"] = {"kind": "pushgateway", "params": {"groups": [
            {"job": "nightly-backup", "labels": {"instance": "db-1"}, "metric": "backup_last_success_timestamp_seconds", "is_timestamp": True, "ago_s": 30 * 3600},
            {"job": "nightly-backup", "labels": {"instance": "db-2"}, "metric": "backup_last_success_timestamp_seconds", "is_timestamp": True, "ago_s": 2 * 3600}]}}
    return {"files": {PROM_YML: PG_PROM, ALERTS_YML: PG_RULES, AM_YML: AM_OK}, "listeners": ls}


def p15_labels(state):
    rows = instant(state, 'backup_last_success_timestamp_seconds{job="nightly-backup"}')
    inst = sorted(r["metric"].get("instance", "") for r in rows)
    if inst != ["db-1", "db-2"]:
        ok, why = files_loaded(state)
        cur = instant(state, "backup_last_success_timestamp_seconds")
        got = sorted((r["metric"].get("job", ""), r["metric"].get("instance", "")) for r in cur)
        return False, (f"no series with job=\"nightly-backup\" and the pushed instances: Prometheus stored {got}. Prometheus overwrites labels "
                       "that clash with its own target labels unless honor_labels is true" + ("" if ok else f" ({why})"))
    return True, ""


def p15_rule(state):
    ok, why = p15_labels(state)
    if not ok:
        return False, why
    rows = alerts(D(state), "BackupStale")
    inst = {a["labels"].get("instance") for a in rows}
    if not rows:
        return False, "BackupStale returns nothing: db-1 has not pushed a success for 30 hours. Compare the job matcher in the rule with the pushed job name"
    if inst != {"db-1"}:
        return False, f"BackupStale is active for {sorted(i or '(none)' for i in inst)}: only db-1 is stale (db-2 pushed 2 hours ago)"
    return True, ""


def p15_page(state):
    ok, why = p15_rule(state)
    if not ok:
        return False, why
    return _fire_notify("BackupStale", "team-slack", instance="db-1")(state)


def p15_scope(state):
    for j in state["mon"]["running"]["prom"].get("scrape_configs") or []:
        if j.get("honor_labels") and j.get("job_name") != "pushgateway":
            return False, f"job {j['job_name']} has honor_labels: true: only the Pushgateway job should trust the labels of what it scrapes"
    if not any(j.get("job_name") == "pushgateway" for j in state["mon"]["running"]["prom"].get("scrape_configs") or []):
        return False, "the pushgateway job must stay"
    return True, ""


reg("prom-pushgateway-honor-labels", "The nightly backup alert has never evaluated",
    "BackupStale was written for the batch jobs that push to the Pushgateway, but it never returns anything. db-1 has not pushed a "
    "successful backup for 30 hours. Find why the pushed series do not look like the ones the rule expects and make the page go out, "
    "without letting db-2 (healthy) alert.",
    _setup(**_p15()),
    [("labels", "Pushed series keep job=\"nightly-backup\" and their own instance", "Query the metric without a job selector and read the job and exported_job labels it was stored with.", p15_labels),
     ("rule", "BackupStale is active for db-1 and only db-1", "Two things differ between the rule and the data: the stored labels, and the exact job spelling.", p15_rule),
     ("page", "BackupStale is delivered to team-slack", "Reload, wait for the 5 minute for: period, then read the delivery.", p15_page)],
    [p15_scope], ["The Pushgateway is modelled as a fixed set of pushed groups; pushing and deleting groups is not modelled."])


# ── 16. federation ─────────────────────────────────────────────────────────

FED_PROM = PROM_OK + """
  - job_name: federate-eu
    metrics_path: /metrics
    static_configs:
      - targets: ['prom-eu:9090']
"""
FED_RULES = """\
groups:
  - name: global
    rules:
      - alert: GlobalApiTrafficLow
        expr: sum(job:http_requests:rate5m{job="api"}) < 20
        for: 5m
        labels:
          severity: warning
          team: api
        annotations:
          summary: "global api traffic is only {{ $value }} req/s"
"""


def _p16():
    series = [{"name": "job:http_requests:rate5m", "labels": {"job": "api", "region": "eu"}, "value": 6.0},
              {"name": "job:http_requests:rate5m", "labels": {"job": "payments", "region": "eu"}, "value": 12.0},
              {"name": "job:http_errors:ratio_rate5m", "labels": {"job": "api", "region": "eu"}, "value": 0.12}]
    series += [{"name": "http_requests_by_pod_total", "labels": {"pod": f"p-{i:03d}", "job": "api"}, "kind": "counter", "rate": 0.2} for i in range(60)]

    def ls(w):
        w["prom-eu:9090"] = {"kind": "federate", "path": "/federate", "scheme": "http", "response_s": 0.2, "params": {"series": series}}
    return {"files": {PROM_YML: FED_PROM, ALERTS_YML: FED_RULES, AM_YML: AM_OK}, "listeners": ls}


def p16_up(state):
    rows = targets(D(state), "federate-eu")
    if not rows:
        return False, "the federate-eu job has no target"
    if rows[0]["health"] != "up":
        ok, why = files_loaded(state)
        return False, f"federation target is DOWN: {rows[0]['last_error']}" + ("" if ok else f" ({why})")
    return True, ""


def p16_labels(state):
    ok, why = p16_up(state)
    if not ok:
        return False, why
    rows = instant(state, 'job:http_requests:rate5m{job="api", region="eu"}')
    if not rows:
        got = sorted({(r["metric"].get("job", ""), r["metric"].get("exported_job", "")) for r in instant(state, "job:http_requests:rate5m")})
        return False, (f"no job:http_requests:rate5m with job=\"api\": federated series were stored as (job, exported_job) {got}. "
                       "Federation must keep the labels of the source Prometheus (honor_labels)")
    return True, ""


def p16_scope(state):
    ok, why = p16_labels(state)
    if not ok:
        return False, why
    t = targets(D(state), "federate-eu")[0]
    if t["samples"] > 10:
        return False, f"{t['samples']} samples are pulled from the other Prometheus on every scrape: federate only the aggregated job:* series, never everything"
    names = {e["labels"]["__name__"] for e in D(state)["store"] if e["labels"].get("job") in ("api", "payments") and e["labels"].get("region") == "eu"}
    if not names or any(not n.startswith("job:") for n in names):
        return False, f"federated metric names {sorted(names)}: only recording-rule series (job:...) belong in the global view"
    return True, ""


def p16_alert(state):
    ok, why = p16_scope(state)
    if not ok:
        return False, why
    rows = instant(state, 'sum(job:http_requests:rate5m{job="api"})')
    if not rows or float(rows[0]["value"][1]) != 6:
        return False, "sum(job:http_requests:rate5m{job=\"api\"}) must return 6 (the EU api traffic)"
    return _fire_notify("GlobalApiTrafficLow", "team-slack")(state)


reg("prom-federation-honor-labels", "The global Prometheus federates but the global dashboards are empty",
    "The global Prometheus should pull the aggregated job:* series from the EU Prometheus. The federation target is DOWN, and once it "
    "answers the series look wrong: the global traffic alert can never match. Fix the federation job properly: right endpoint, a "
    "match[] that selects only the aggregates, and labels preserved.",
    _setup(**_p16()),
    [("up", "The federation target is scraped successfully", "Federation has its own endpoint, and it refuses requests that do not say which series to return.", p16_up),
     ("labels", "Federated series keep job and region from the source", "A scraped label that clashes with the target's own label is renamed to exported_<name> unless you trust the source.", p16_labels),
     ("scope", "Only the aggregated job:* series are pulled", "match[] takes selectors: '{__name__=~\"job:.*\"}' selects every recording-rule series by naming convention.", p16_scope),
     ("alert", "The global traffic alert evaluates and notifies team-slack", "EU api traffic is 6 req/s: below the alert's threshold.", p16_alert)],
    [_jobs_intact("prometheus", "node", "api")], ["The remote Prometheus is a fixed set of series; staleness markers and timestamps of federated samples are not modelled."])


# ── 17. remote_write ───────────────────────────────────────────────────────

RW_RECORD = """\
groups:
  - name: aggregates
    rules:
      - record: job:http_requests:rate5m
        expr: sum by (job) (rate(http_requests_total[5m]))
      - record: job:http_errors:ratio_rate5m
        expr: sum by (job) (rate(http_requests_total{code=~"5.."}[5m])) / sum by (job) (rate(http_requests_total[5m]))
"""
RW_PROM = PROM_OK + """
remote_write:
  - url: http://metrics.internal:9201/api/v1/write
    name: long-term-store
    basic_auth:
      username: prometheus
      password_file: /etc/prometheus/secrets/old_password
"""
RW_URL = "https://metrics.internal:9201/api/v1/write"
RW_README = """\
/etc/prometheus/secrets
  remote_write_password   credential issued to the user prom-shipper (rotated 2026-10)
  old_password            retired credential, no longer accepted
Billing note: the long-term store charges per active series. Ship the job:* aggregates only.
"""


def _p17():
    def world(w):
        w["remote_endpoints"] = {RW_URL: {"auth": "basic", "user": "prom-shipper", "secret": "rw-current"}}
        w["secret_files"] = {"/etc/prometheus/secrets/remote_write_password": "rw-current", "/etc/prometheus/secrets/old_password": "rw-retired"}
    return {"files": {PROM_YML: RW_PROM, RECORD_YML: RW_RECORD, ALERTS_YML: "groups: []\n", AM_YML: AM_OK, "/etc/prometheus/secrets/README": RW_README},
            "world": world, "readonly": ["/etc/prometheus/secrets/README"]}


def _rw(state):
    rows = D(state)["remote_write"]
    return rows[0] if rows else None


def p17_accept(state):
    rw = _rw(state)
    if rw is None:
        return False, "the remote_write block was removed: the long-term store still needs the data"
    if not rw["ok"]:
        ok, why = files_loaded(state)
        return False, f"remote write to {rw['url']} fails: {rw['error']}" + ("" if ok else f" ({why})")
    return True, ""


def p17_scope(state):
    ok, why = p17_accept(state)
    if not ok:
        return False, why
    rw = _rw(state)
    bad = [n for n in rw["metric_names"] if not n.startswith("job:")]
    if bad:
        return False, f"{rw['series_shipped']} series are shipped including {bad[:3]}: ship only the job:* aggregates (write_relabel_configs with a keep rule)"
    if len(rw["metric_names"]) < 2:
        return False, f"only {rw['metric_names']} is shipped: both aggregates (rate and error ratio) belong in the long-term store"
    return True, ""


def p17_local(state):
    ok, why = p17_scope(state)
    if not ok:
        return False, why
    if not instant(state, "count(node_cpu_seconds_total)", D(state)):
        return False, "local data was dropped: filter what is SENT with write_relabel_configs, not what is scraped"
    return True, ""


reg("prom-remote-write-shipping", "Long-term storage is empty and the bill is huge",
    "Nothing arrives in the long-term metrics store and the remote_write queue is failing. The vendor also warned that you were "
    "about to be billed for every raw series. Repair the connection (it needs HTTPS and the credentials issued to prom-shipper) and "
    "ship only the aggregated job:* series, without dropping anything locally.",
    _setup(**_p17()),
    [("accept", "The remote endpoint accepts writes", "Read the remote_write error: scheme, user and the credential file are all different from what the store expects.", p17_accept),
     ("scope", "Only the two job:* aggregates are shipped", "write_relabel_configs run before sending: keep what matches '^job:.*' on __name__.", p17_scope),
     ("local", "Local series are untouched", "Check that count(node_cpu_seconds_total) still returns a value locally.", p17_local)],
    [_jobs_intact("prometheus", "node", "api")],
    ["remote_write is modelled as an accept-or-reject check against the endpoint and the list of series that would be shipped; queues, sharding and retries are not modelled."])


# ── 18. histogram_quantile ─────────────────────────────────────────────────

HQ_RECORD = """\
groups:
  - name: latency
    rules:
      - record: job:request_latency_seconds:p99_5m
        expr: histogram_quantile(0.99, sum(rate(http_request_duration_seconds_bucket[5m])) by (job))
"""
HQ_ALERTS = """\
groups:
  - name: latency.alerts
    rules:
      - alert: ApiLatencyHigh
        expr: job:request_latency_seconds:p99_5m{job="api"} > 800
        for: 5m
        labels:
          severity: warning
          team: api
        annotations:
          summary: "api p99 latency is {{ $value }}s"
"""
FAST_CDF = [0.1, 0.3, 0.6, 0.85, 0.95, 0.985, 0.995, 0.999, 1.0, 1.0, 1.0]


def _p18():
    return {"files": {PROM_YML: PROM_OK, RECORD_YML: HQ_RECORD, ALERTS_YML: HQ_ALERTS, AM_YML: AM_OK}}


def p18_record(state):
    ok, why = files_loaded(state)
    rows = instant(state, 'job:request_latency_seconds:p99_5m{job="api"}')
    if not rows:
        return False, ("job:request_latency_seconds:p99_5m has no series for job=\"api\": histogram_quantile needs the le label on its input "
                       "(sum by (job, le), not sum by (job))" + ("" if ok else f" ({why})"))
    v = float(rows[0]["value"][1])
    if not 0.1 <= v <= 5:
        return False, f"the recorded p99 is {v:g}s: expected a latency of a few seconds in this incident"
    return True, ""


def p18_alert(state):
    ok, why = p18_record(state)
    if not ok:
        return False, why
    rows = alerts(D(state), "ApiLatencyHigh")
    if not rows:
        return False, "ApiLatencyHigh does not fire for a 1.7s p99: the recorded value is in seconds, the threshold in the rule is 800"
    return _fire_notify("ApiLatencyHigh", "team-slack", job="api")(state)


def p18_quiet(state):
    ok, why = p18_alert(state)
    if not ok:
        return False, why

    def fast(mon):
        for k, v in mon["world"]["listeners"].items():
            if v["kind"] == "app":
                v["params"]["lat_cdf"] = FAST_CDF
    if alerts(what_if_mon(state, fast), "ApiLatencyHigh"):
        return False, "ApiLatencyHigh fires when p99 is about 0.4s: a threshold of a few hundred milliseconds belongs near 0.8 to 1 second"
    return True, ""


reg("prom-histogram-quantile-p99", "p99 latency is 1.7 seconds and the alert is silent",
    "Customers report slow API calls. The p99 recording rule shows nothing on dashboards and ApiLatencyHigh never fires. Repair the "
    "histogram_quantile aggregation, correct the unit of the threshold, and make sure the alert stays quiet when latency is healthy.",
    _setup(**_p18()),
    [("record", "job:request_latency_seconds:p99_5m returns a p99 for job api", "Buckets are identified by the le label: whatever you aggregate with, le must survive.", p18_record),
     ("alert", "ApiLatencyHigh fires and notifies team-slack", "The histogram is in seconds. Compare 800 with the recorded value.", p18_alert),
     ("quiet", "The alert does not fire when p99 is about 0.4s", "A good threshold fires on a bad day and not on a normal one.", p18_quiet)],
    [], ["Bucket counts are authored constants; histogram_quantile interpolates within a bucket exactly as Prometheus does, but there is no native-histogram support."])


# ── 19. predict_linear ─────────────────────────────────────────────────────

PL_RULES = """\
groups:
  - name: capacity
    rules:
      - alert: DiskWillFill
        expr: predict_linear(node_filesystem_avail_bytes{mountpoint="/"}[1h], 4) < 0
        for: 10m
        labels:
          severity: warning
          team: infra
        annotations:
          summary: "{{ $labels.mountpoint }} on {{ $labels.instance }} will run out of space soon"
"""
SLOPE_3H = -2.0e9 / (3 * 3600.0)  # node-2 /var: 2 GB free, shrinking so that it is empty in about 3 hours


def _p19():
    def ls(w):
        w["node-2:9100"]["params"].update(disk_slope=SLOPE_3H, slope_mount="/var")
    return {"files": {PROM_YML: PROM_OK, ALERTS_YML: PL_RULES, AM_YML: AM_OK}, "listeners": ls}


def _with_slope(hours):
    def patch(mon):
        mon["world"]["listeners"]["node-2:9100"]["params"]["disk_slope"] = -2.0e9 / (hours * 3600.0)
    return patch


def p19_fires(state):
    ok, why = files_loaded(state)
    rows = alerts(D(state), "DiskWillFill")
    if not rows:
        return False, "DiskWillFill is not active: /var on node-2 will be full in about 3 hours. Which filesystem does the selector watch, and how far ahead does the second argument look (seconds)?" + ("" if ok else f" ({why})")
    keys = {(a["labels"].get("instance"), a["labels"].get("mountpoint")) for a in rows}
    if keys != {("node-2:9100", "/var")}:
        return False, f"DiskWillFill is active for {sorted(keys)}: only /var on node-2 is filling"
    return True, ""


def p19_horizon(state):
    ok, why = p19_fires(state)
    if not ok:
        return False, why
    if alerts(what_if_mon(state, _with_slope(12)), "DiskWillFill"):
        return False, "DiskWillFill fires for a disk that has 12 hours left: the lookahead is too long for a 4-hour warning"
    if not alerts(what_if_mon(state, _with_slope(2)), "DiskWillFill"):
        return False, "DiskWillFill does not fire for a disk that is full in 2 hours"
    return True, ""


def p19_page(state):
    ok, why = p19_horizon(state)
    if not ok:
        return False, why
    return _fire_notify("DiskWillFill", "team-slack", instance="node-2:9100", mountpoint="/var")(state)


def p19_quiet(state):
    def flat(mon):
        mon["world"]["listeners"]["node-2:9100"]["params"]["disk_slope"] = 0.0
    if alerts(what_if_mon(state, flat), "DiskWillFill"):
        return False, "DiskWillFill fires on a disk that is not shrinking: a prediction needs a trend, not a low value"
    return True, ""


reg("prom-predict-linear-disk", "/var fills up in three hours and the predictor is blind",
    "The capacity alert DiskWillFill was supposed to warn four hours before a disk fills. node-2's /var is shrinking fast and the "
    "alert never fires. Repair the prediction (what it watches and how far it looks ahead) and keep it quiet for disks that are not shrinking.",
    _setup(**_p19()),
    [("fires", "DiskWillFill is active for /var on node-2 only", "predict_linear(v[window], t) extrapolates t SECONDS ahead. The two mount points behave differently.", p19_fires),
     ("horizon", "It fires at 2 hours left and not at 12 hours left", "Four hours is 4 * 3600 seconds.", p19_horizon),
     ("page", "The warning is delivered to team-slack", "Reload, wait for the for: period and read the delivery.", p19_page)],
    [p19_quiet], ["Disk trends are constant slopes authored for the lab (node-2 /var only); real disks are noisier and predict_linear fits a least-squares line."])


# ── 20. notification grouping ──────────────────────────────────────────────

GR_RULES = """\
groups:
  - name: pages
    rules:
      - alert: NodeCPUPinned
        expr: 1 - rate(node_cpu_seconds_total{mode="idle"}[5m]) > 0.9
        for: 5m
        labels:
          severity: critical
          team: infra
        annotations:
          summary: "cpu {{ $labels.cpu }} on {{ $labels.instance }} is pinned"
      - alert: VarDiskFull
        expr: node_filesystem_avail_bytes{mountpoint="/var",instance="node-2:9100"} / node_filesystem_size_bytes{mountpoint="/var",instance="node-2:9100"} < 0.1
        for: 5m
        labels:
          severity: critical
          team: db
        annotations:
          summary: "/var is nearly full on {{ $labels.instance }}"
"""
GR_AM = """\
route:
  receiver: default-email
  group_by: ['...']
  group_wait: 30s
  group_interval: 1m
  repeat_interval: 1m
  routes:
    - matchers: ['severity="critical"']
      receiver: team-pager

receivers:
  - name: default-email
    email_configs:
      - to: oncall@example.test
  - name: team-pager
    webhook_configs:
      - url: http://pager-bridge:9094/alert
"""


def _p20():
    def ls(w):
        for k in ("node-1:9100", "node-2:9100", "node-3:9100"):
            w[k]["params"]["cpu_busy"] = 0.96
    return {"files": {PROM_YML: PROM_OK, ALERTS_YML: GR_RULES, AM_YML: GR_AM}, "listeners": ls}


def _pager_groups(state):
    return [g for g in D(state)["notification_groups"] if g["receiver"] == "team-pager"]


def p20_count(state):
    ok, why = am_loaded(state)
    if not ok:
        return False, why
    groups = _pager_groups(state)
    n = len(groups)
    if n == 0:
        return False, "no alert is being delivered to team-pager: check that the critical route still exists"
    if n > 2:
        return False, f"team-pager would receive {n} separate notifications: group_by splits every series into its own page"
    return True, ""


def p20_split(state):
    ok, why = p20_count(state)
    if not ok:
        return False, why
    groups = _pager_groups(state)
    if len(groups) != 2:
        return False, "NodeCPUPinned and VarDiskFull merged into one notification: group_by must still contain alertname so unrelated incidents page separately"
    return True, ""


def p20_repeat(state):
    ok, why = p20_split(state)
    if not ok:
        return False, why
    routed = [r for a in D(state)["alerts"] for r in (a["delivery"].get("routes") or []) if r["receiver"] == "team-pager"]
    bad = [r for r in routed if W.dur(r.get("repeat_interval"), 0) < 1800]
    if bad:
        return False, f"repeat_interval is {bad[0].get('repeat_interval')}: an unresolved alert would page again every {bad[0].get('repeat_interval')}; use 30 minutes or more"
    return True, ""


def p20_all(state):
    d = D(state)
    ok, _ = p20_count(state)
    if not ok:
        return True, ""
    for name in ("NodeCPUPinned", "VarDiskFull"):
        rows = [a for a in alerts(d, name) if a["state"] == "firing"]
        if not rows or any("team-pager" not in a["delivery"]["receivers"] for a in rows):
            return False, f"every {name} alert must still reach team-pager"
    return True, ""


reg("prom-alertmanager-grouping-storm", "Six pages in one minute and then six more",
    "All three nodes pinned their CPUs during a load test and the on-call engineer got a separate page for every CPU of every node, "
    "repeated every minute. Fix the Alertmanager grouping so an incident is one page per alert type, and make a still-open alert "
    "page again only after a sensible interval.",
    _setup(**_p20()),
    [("count", "team-pager receives at most two notifications", "group_by: ['...'] disables grouping entirely: every alert becomes its own notification.", p20_count),
     ("split", "NodeCPUPinned and VarDiskFull still page separately", "Group by the labels that identify an incident, not by nothing and not by every label.", p20_split),
     ("repeat", "An open alert repeats no more often than every 30 minutes", "repeat_interval applies per group after the first notification.", p20_repeat)],
    [p20_all], ["Grouping is derived from group_by of the route each alert reaches; group_wait / group_interval timing and notification batching are not modelled, only how many groups would be notified."])


# ── 21. continue: notify two receivers ─────────────────────────────────────

CT_RULES = """\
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
"""
CT_AM = """\
route:
  receiver: default-email
  group_by: [alertname]
  routes:
    - matchers: ['team="db"']
      receiver: db-slack
      routes:
        - matchers: ['severity="critical"']
          receiver: db-pager

receivers:
  - name: default-email
    email_configs:
      - to: oncall@example.test
  - name: db-slack
    webhook_configs:
      - url: http://pager-bridge:9094/alert
  - name: db-pager
    webhook_configs:
      - url: http://pager-bridge:9094/alert
"""


def p21_routes(state):
    ok, why = am_loaded(state)
    if not ok:
        return False, why
    cases = [({"team": "db", "severity": "critical"}, {"db-pager", "db-slack"}), ({"team": "db", "severity": "warning"}, {"db-slack"}),
             ({"team": "web", "severity": "critical"}, {"default-email"})]
    for labels, want in cases:
        got = set(route_for(state, labels))
        if got != want:
            return False, f"an alert with {labels} goes to {sorted(got) or 'nobody'}, expected {sorted(want)}"
    return True, ""


def p21_live(state):
    ok, why = p21_routes(state)
    if not ok:
        return False, why
    rows = [a for a in alerts(D(state), "DBDiskFull") if a["state"] == "firing"]
    if not rows:
        return False, "DBDiskFull is not firing yet: reload and press Wait"
    got = set(rows[0]["delivery"]["receivers"])
    if got != {"db-pager", "db-slack"}:
        return False, f"DBDiskFull is delivered to {sorted(got)}, expected both db-pager and db-slack"
    return True, ""


def p21_no_dup(state):
    ok, _ = am_loaded(state)
    if ok:
        got = route_for(state, {"team": "db", "severity": "critical"})
        if len(got) != len(set(got)):
            return False, "a critical database alert would be delivered twice to the same receiver"
    return True, ""


reg("prom-alertmanager-continue", "The DBA channel never sees the page that wakes the on-call",
    "DBDiskFull pages db-pager but the #db-oncall Slack receiver never hears about criticals, so the team lead cannot follow the "
    "incident. Database criticals must go to the pager AND to Slack, database warnings only to Slack, and other teams stay as they are.",
    _setup(files={PROM_YML: PROM_OK, ALERTS_YML: CT_RULES, AM_YML: CT_AM}),
    [("routes", "Routing tests: db critical -> pager + slack, db warning -> slack, others -> email", "In Alertmanager the first matching sibling wins unless it says continue.", p21_routes),
     ("live", "DBDiskFull is delivered to db-pager and db-slack", "A child route replaces its parent's receiver. To also reach the parent's receiver you need another child that matches.", p21_live)],
    [p21_no_dup], [])


# ── 22. time intervals ─────────────────────────────────────────────────────

TI_RULES = """\
groups:
  - name: node.alerts
    rules:
      - alert: NodeHighCPU
        expr: avg by (instance) (1 - rate(node_cpu_seconds_total{mode="idle"}[5m])) > 0.9
        for: 5m
        labels:
          severity: warning
          team: infra
        annotations:
          summary: "CPU above 90% on {{ $labels.instance }}"
"""
TI_AM = """\
route:
  receiver: default-email
  group_by: [alertname]
  routes:
    - matchers: ['severity="critical"']
      receiver: team-pager
    - matchers: ['severity="warning"']
      receiver: team-slack
      mute_time_intervals: [quiet-weekend]

time_intervals:
  - name: quiet-weekend
    time_intervals:
      - weekdays: ['monday:friday']

receivers:
  - name: default-email
    email_configs:
      - to: oncall@example.test
  - name: team-pager
    webhook_configs:
      - url: http://pager-bridge:9094/alert
  - name: team-slack
    webhook_configs:
      - url: http://pager-bridge:9094/alert
"""
SAT = _ts(2026, 10, 31, 12, 0)
FRI_NIGHT = _ts(2026, 10, 30, 23, 0)


def _muted_at(state, labels, ts):
    am = state["mon"]["running_am"]
    recv = {r.get("name") for r in am.get("receivers") or []}
    routed = W.route_alert(am["route"], labels, (am.get("mute_time_intervals") or []) + (am.get("time_intervals") or []), ts, recv)
    return all(r["muted_by"] for r in routed) if routed else False


def p22_now(state):
    ok, why = am_loaded(state)
    if not ok:
        return False, why
    rows = [a for a in alerts(D(state), "NodeHighCPU") if a["state"] == "firing"]
    if not rows:
        return False, "NodeHighCPU is not firing yet: wait for its for: period"
    if rows[0]["delivery"]["state"] != "notifying":
        return False, f"NodeHighCPU on a Tuesday morning is {rows[0]['delivery']['state']}: {rows[0]['delivery']['detail']}"
    return True, ""


def p22_weekend(state):
    ok, why = am_loaded(state)
    if not ok:
        return False, why
    warn = {"severity": "warning", "team": "infra"}
    if not _muted_at(state, warn, SAT):
        return False, "warnings are not muted on a Saturday at 12:00: the intent is quiet weekends for warnings"
    for ts, label in ((FRI_NIGHT, "Friday 23:00"), (SAT - 4 * 86400 + 3600, "Tuesday morning")):
        if _muted_at(state, warn, ts):
            return False, f"warnings are muted on {label}: the interval must cover Saturday and Sunday only"
    return True, ""


def p22_critical(state):
    ok, _ = am_loaded(state)
    if ok and _muted_at(state, {"severity": "critical", "team": "api"}, SAT):
        return False, "critical alerts must never be muted: they must page on weekends"
    return True, ""


def p22_chain(state):
    return _chain(p22_now, p22_weekend)(state)


reg("prom-alertmanager-mute-weekend", "Business-day warnings vanished after the 'quiet weekend' change",
    "Someone added a quiet-weekend time interval so warnings stop disturbing people on Saturdays and Sundays. Since then NodeHighCPU "
    "on node-3 is firing but nothing is delivered on weekdays. Repair the interval so that it silences warnings on weekends only, "
    "and never silences criticals.",
    _setup(files={PROM_YML: PROM_OK, ALERTS_YML: TI_RULES, AM_YML: TI_AM}),
    [("now", "NodeHighCPU is delivered on a Tuesday", "Read the delivery state: it says which interval muted the alert.", p22_now),
     ("weekend", "Warnings are muted on Saturday and delivered on Friday night and Tuesday", "weekdays accepts ranges like saturday:sunday.", p22_weekend)],
    [p22_critical], ["Time intervals are evaluated in UTC; location and months/days_of_month are not modelled."])


# ── 23. recording-rule aggregation ─────────────────────────────────────────

RA_RECORD = """\
groups:
  - name: traffic
    rules:
      - record: job:http_requests:rate5m
        expr: sum(rate(http_requests_total[5m]))
"""
RA_ALERTS = """\
groups:
  - name: traffic.alerts
    rules:
      - alert: ApiTrafficDrop
        expr: job:http_requests:rate5m{job="api"} < 20
        for: 5m
        labels:
          severity: warning
          team: api
        annotations:
          summary: "api traffic fell to {{ $value }} req/s"
"""


def _p23():
    def ls(w):
        for k in ("api-1:8080", "api-2:8080"):
            w[k]["params"]["rps"] = 3.0
    prom = PROM_OK + """
  - job_name: payments
    scheme: https
    tls_config:
      ca_file: /etc/prometheus/certs/internal-ca.pem
    static_configs:
      - targets: ['payments.internal:8443']
        labels: {env: prod}
"""
    return {"files": {PROM_YML: prom, RECORD_YML: RA_RECORD, ALERTS_YML: RA_ALERTS, AM_YML: AM_OK}, "listeners": ls}


def p23_series(state):
    rows = _vals(instant(state, "job:http_requests:rate5m"))
    api = [v for k, v in rows.items() if dict(k).get("job") == "api"]
    pay = [v for k, v in rows.items() if dict(k).get("job") == "payments"]
    if not api or not pay:
        ok, why = files_loaded(state)
        return False, (f"job:http_requests:rate5m has series {[dict(k) for k in rows]}: one series per job is expected "
                       "(sum without by() collapses every job into one unlabelled number)" + ("" if ok else f" ({why})"))
    if abs(api[0] - 6.0) > 0.01 or abs(pay[0] - 12.0) > 0.01:
        return False, f"recorded values api={api[0]:g}, payments={pay[0]:g}: expected 6 and 12 req/s; do not hard-code a job label in the rule"
    return True, ""


def p23_alert(state):
    ok, why = p23_series(state)
    if not ok:
        return False, why
    rows = alerts(D(state), "ApiTrafficDrop")
    inst = {a["labels"].get("job") for a in rows}
    if inst != {"api"}:
        return False, f"ApiTrafficDrop is active for {sorted(i or '(none)' for i in inst) or 'nothing'}: api serves 6 req/s (threshold 20), payments 12 req/s"
    return _fire_notify("ApiTrafficDrop", "team-slack", job="api")(state)


def p23_naming(state):
    for r in state["mon"]["running"]["rules"]:
        if r["kind"] == "record" and not re.fullmatch(r"[a-z_]+:[a-zA-Z0-9_]+:[a-zA-Z0-9_]+", r["name"]):
            return False, f"recording rule {r['name']} does not follow level:metric:operations naming"
    return True, ""


reg("prom-recording-rule-aggregation", "The traffic-drop alert reads a recording rule that has lost its labels",
    "API traffic has collapsed to a few requests per second and ApiTrafficDrop is silent. It reads job:http_requests:rate5m, a "
    "recording rule written last week. Look at what the rule actually records, repair it so there is one series per job with the "
    "right numbers, and see the warning delivered.",
    _setup(**_p23()),
    [("series", "job:http_requests:rate5m exists per job with the right values", "An aggregation without by() or without keeps no labels at all.", p23_series),
     ("alert", "ApiTrafficDrop fires for job api only and reaches team-slack", "Reload, wait for the for: period.", p23_alert)],
    [p23_naming], [])


# ── 24. sample_limit guard ─────────────────────────────────────────────────

SL_PROM = PROM_OK.replace("  - job_name: api\n", "  - job_name: api\n    sample_limit: 50\n")


def _p24():
    def ls(w):
        for k in ("api-1:8080", "api-2:8080"):
            w[k]["params"]["user_series"] = 40
    return {"files": {PROM_YML: SL_PROM, ALERTS_YML: "groups: []\n", AM_YML: AM_OK}, "listeners": ls}


def p24_up(state):
    bad = [t for t in targets(D(state), "api") if t["health"] != "up"]
    if bad:
        ok, why = files_loaded(state)
        return False, f"{bad[0]['instance']} is DOWN: {bad[0]['last_error']}" + ("" if ok else f" ({why})")
    return True, ""


def p24_guard(state):
    ok, why = p24_up(state)
    if not ok:
        return False, why
    lim = int(running_job(state, "api").get("sample_limit") or 0)
    if not 1 <= lim <= 200:
        return False, "the sample_limit guard was removed or made meaningless: keep it between 1 and 200 and remove the cause instead"
    return True, ""


def p24_cause(state):
    ok, why = p24_guard(state)
    if not ok:
        return False, why
    if any(e["labels"].get("__name__") == "http_requests_by_user_total" for e in D(state)["store"]):
        return False, "the per-user debug metric is still ingested: drop it with metric_relabel_configs (they run before sample_limit is checked)"
    if not instant(state, "sum(rate(http_requests_total[5m]))"):
        return False, "the request counters disappeared: only the per-user metric should be dropped"
    return True, ""


reg("prom-sample-limit-guard", "A new debug metric tripped the sample_limit and took api offline",
    "Since yesterday's release both api targets are DOWN with a 'sample limit exceeded' error. The platform team set that limit on "
    "purpose to protect the server. Find what pushed the sample count over it and fix the cause without raising or removing the guard.",
    _setup(**_p24()),
    [("up", "Both api targets are scraped again", "Read the error: it states how many samples were scraped and what the limit is.", p24_up),
     ("guard", "The sample_limit guard is still in place", "Raising the limit to a huge number defeats its purpose.", p24_guard),
     ("cause", "The per-user debug metric is gone and request counters are intact", "metric_relabel_configs with action: drop and a regex on __name__.", p24_cause)],
    [_jobs_intact("prometheus", "node", "api")], [])


# ── 25. greedy metric_relabel_configs ──────────────────────────────────────

GM_PROM = PROM_OK.replace("""  - job_name: node
    static_configs:
      - targets: ['node-1:9100', 'node-2:9100', 'node-3:9100']
        labels: {env: prod}
""", """  - job_name: node
    static_configs:
      - targets: ['node-1:9100', 'node-2:9100', 'node-3:9100']
        labels: {env: prod}
    metric_relabel_configs:
      # drop only node_memory_MemTotal_bytes: it never changes
      - source_labels: [__name__]
        regex: node_memory_.*
        action: drop
""").replace("""  - job_name: api
    static_configs:
      - targets: ['api-1:8080', 'api-2:8080']
        labels: {env: prod}
""", """  - job_name: api
    static_configs:
      - targets: ['api-1:8080', 'api-2:8080']
        labels: {env: prod}
    metric_relabel_configs:
      # drop only the per-user debug metric
      - source_labels: [__name__]
        regex: http_requests_.*
        action: drop
""")
GM_ALERTS = """\
groups:
  - name: capacity
    rules:
      - alert: HostLowMemory
        expr: node_memory_MemAvailable_bytes / 8e9 < 0.1
        for: 5m
        labels:
          severity: warning
          team: infra
        annotations:
          summary: "memory is low on {{ $labels.instance }}"
"""


def _p25():
    def ls(w):
        for k in ("api-1:8080", "api-2:8080"):
            w[k]["params"]["user_series"] = 300
    return {"files": {PROM_YML: GM_PROM, ALERTS_YML: GM_ALERTS, AM_YML: AM_OK}, "listeners": ls}


def _names(state):
    return {e["labels"]["__name__"] for e in D(state)["store"]}


def p25_node(state):
    names = _names(state)
    if "node_memory_MemAvailable_bytes" not in names:
        ok, why = files_loaded(state)
        return False, "node_memory_MemAvailable_bytes is not stored: the regex node_memory_.* also matches it (regexes are anchored but .* is greedy)" + ("" if ok else f" ({why})")
    if "node_memory_MemTotal_bytes" in names:
        return False, "node_memory_MemTotal_bytes is stored again: the intent was to drop exactly that one metric"
    return True, ""


def p25_api(state):
    names = _names(state)
    if "http_requests_total" not in names or "http_request_duration_seconds_bucket" not in names:
        ok, why = files_loaded(state)
        return False, "http_requests_total (or the latency histogram) is not stored: the drop regex is wider than the debug metric" + ("" if ok else f" ({why})")
    if "http_requests_by_user_total" in names:
        return False, "the per-user debug metric is stored again: it must stay dropped (600 series)"
    return True, ""


def p25_all(state):
    ok, why = _chain(p25_node, p25_api)(state)
    if not ok:
        return False, why
    bad = [t for t in D(state)["targets"] if t["health"] != "up"]
    if bad:
        return False, f"{bad[0]['job']}/{bad[0]['instance']} is DOWN"
    if not instant(state, "node_memory_MemAvailable_bytes / 8e9 < 0.9"):
        return False, "queries on node_memory_MemAvailable_bytes return nothing"
    return True, ""


reg("prom-metric-relabel-too-greedy", "Two 'drop' rules ate the memory and request metrics",
    "After a cardinality clean-up the memory alert and the request-rate panels went blank. The change added two metric_relabel_configs "
    "drop rules whose comments say they remove one metric each. Make each rule drop exactly what its comment says and nothing more.",
    _setup(**_p25()),
    [("node", "node_memory_MemAvailable_bytes is stored, MemTotal is dropped", "Prometheus anchors relabel regexes, but 'node_memory_.*' still matches every memory metric.", p25_node),
     ("api", "Request counters and latency buckets are stored, the per-user metric is dropped", "Use the exact metric name instead of a prefix.", p25_api),
     ("all", "Everything is healthy and queries return data again", "After reload, run node_memory_MemAvailable_bytes and sum(rate(http_requests_total[5m])).", p25_all)],
    [_jobs_intact("prometheus", "node", "api")], [])


# ── 26. rewriting the instance label ───────────────────────────────────────

IR_ALERTS = """\
groups:
  - name: node.alerts
    rules:
      - alert: NodeHighCPU
        expr: avg by (instance) (1 - rate(node_cpu_seconds_total{mode="idle"}[5m])) > 0.9
        for: 5m
        labels:
          severity: warning
          team: infra
        annotations:
          summary: "CPU above 90% on {{ $labels.instance }}"
"""


def p26_labels(state):
    rows = targets(D(state), "node")
    got = sorted(t["labels"].get("instance", "") for t in rows)
    if got != ["node-1", "node-2", "node-3"]:
        ok, why = files_loaded(state)
        return False, f"node instance labels are {got}: the CMDB and the alert summaries use plain hostnames" + ("" if ok else f" ({why})")
    return True, ""


def p26_scrape(state):
    ok, why = p26_labels(state)
    if not ok:
        return False, why
    rows = targets(D(state), "node")
    if any(t["health"] != "up" or not t["scrape_url"].endswith(":9100/metrics") for t in rows):
        bad = next(t for t in rows if t["health"] != "up" or not t["scrape_url"].endswith(":9100/metrics"))
        return False, f"{bad['instance']} is scraped at {bad['scrape_url']} ({bad['last_error'] or 'wrong address'}): only the label changes, not where Prometheus scrapes"
    return True, ""


def p26_alert(state):
    ok, why = p26_scrape(state)
    if not ok:
        return False, why
    rows = [a for a in alerts(D(state), "NodeHighCPU") if a["state"] == "firing"]
    if not rows:
        return False, "NodeHighCPU is not firing for node-3 yet: reload and wait"
    if rows[0]["labels"].get("instance") != "node-3" or "node-3" not in rows[0]["annotations"].get("summary", "") or ":9100" in rows[0]["annotations"].get("summary", ""):
        return False, f"the summary reads {rows[0]['annotations'].get('summary')!r}: it must name node-3 without a port"
    return True, ""


def p26_scope(state):
    got = sorted(t["labels"].get("instance", "") for t in targets(D(state), "api"))
    if got != ["api-1:8080", "api-2:8080"]:
        return False, f"api instance labels changed to {got}: only the node job is in scope"
    return True, ""


reg("prom-instance-label-rewrite", "Alerts say node-3:9100 but the CMDB only knows node-3",
    "The ticketing integration matches alerts to hosts by hostname, but every alert carries instance=\"node-3:9100\" with the exporter "
    "port. Rewrite the instance label of the node job to the plain hostname with relabeling, keep scraping the same address, and "
    "leave other jobs alone.",
    _setup(files={PROM_YML: PROM_OK, ALERTS_YML: IR_ALERTS, AM_YML: AM_OK}),
    [("labels", "Node instance labels are node-1, node-2, node-3", "relabel_configs run before the scrape and can write the instance label from __address__.", p26_labels),
     ("scrape", "The node targets are still scraped on :9100", "A replace rule that targets __address__ would break the scrape; target the instance label.", p26_scrape),
     ("alert", "NodeHighCPU fires for node-3 and its summary has no port", "Reload and wait for the for: period.", p26_alert)],
    [p26_scope], [])


# ── 27. vector matching with group_left ────────────────────────────────────

VM_RULES = """\
groups:
  - name: node.alerts
    rules:
      - alert: NodeHighCPU
        expr: (1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m]))) > 0.9 * on(instance) node_team_info
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "CPU above 90% on {{ $labels.instance }}"
      - alert: NodeDiskLow
        expr: (node_filesystem_avail_bytes{mountpoint="/var"} / node_filesystem_size_bytes{mountpoint="/var"} < 0.1) * on(instance) node_team_info
        for: 5m
        labels:
          severity: critical
        annotations:
          summary: "/var is nearly full on {{ $labels.instance }}"
"""
VM_AM = """\
route:
  receiver: default-email
  group_by: [alertname]
  routes:
    - matchers: ['team="infra"']
      receiver: infra-slack
    - matchers: ['team="db"']
      receiver: db-pager

receivers:
  - name: default-email
    email_configs:
      - to: oncall@example.test
  - name: infra-slack
    webhook_configs:
      - url: http://pager-bridge:9094/alert
  - name: db-pager
    webhook_configs:
      - url: http://pager-bridge:9094/alert
"""


def _p27():
    def ls(w):
        w["node-2:9100"]["params"]["team"] = "db"
    return {"files": {PROM_YML: PROM_OK, ALERTS_YML: VM_RULES, AM_YML: VM_AM}, "listeners": ls}


def p27_cpu(state):
    rows = alerts(D(state), "NodeHighCPU")
    ok, why = files_loaded(state)
    if not rows:
        return False, ("NodeHighCPU never fires although node-3 is at 96%: `a > 0.9 * on(instance) b` multiplies first and then compares two "
                       "vectors with different label sets. Compare the plain number, then join the team label onto the result" + ("" if ok else f" ({why})"))
    return True, ""


def p27_labels(state):
    ok, why = p27_cpu(state)
    if not ok:
        return False, why
    d = D(state)
    for name in ("NodeHighCPU", "NodeDiskLow"):
        rows = alerts(d, name)
        if not rows:
            return False, f"{name} is not active: node-2's /var is nearly full and node-3's CPU is pinned"
        if any(not a["labels"].get("team") for a in rows):
            return False, f"{name} carries no team label (labels {sorted(rows[0]['labels'])}): a one-to-one match keeps the left side's labels only, copy team with group_left(team)"
    return True, ""


def p27_routes(state):
    ok, why = p27_labels(state)
    if not ok:
        return False, why
    d = D(state)
    want = {"NodeHighCPU": ("infra-slack", "node-3:9100"), "NodeDiskLow": ("db-pager", "node-2:9100")}
    for name, (rcv, inst) in want.items():
        rows = [a for a in alerts(d, name) if a["labels"].get("instance") == inst and a["state"] == "firing"]
        if not rows:
            return False, f"{name} is not firing for {inst}: reload and press Wait"
        if rows[0]["delivery"]["receivers"] != [rcv]:
            return False, f"{name} for {inst} is delivered to {rows[0]['delivery']['receivers'] or 'nobody'}, expected {rcv}"
    return True, ""


def p27_severity(state):
    for r in state["mon"]["running"]["rules"]:
        if r["name"] == "NodeDiskLow" and r["labels"].get("severity") != "critical":
            return False, "NodeDiskLow must stay critical"
        if r["name"] == "NodeHighCPU" and r["labels"].get("severity") != "warning":
            return False, "NodeHighCPU must stay a warning"
    return True, ""


reg("prom-vector-matching-group-left", "Alerts are missing the team label that routing depends on",
    "Routing is driven by a team label that only the node_team_info metric knows. The CPU alert never fires and the disk alert fires but "
    "goes to the default mailbox. Repair both expressions with correct vector matching so each alert carries its team and reaches the "
    "right receiver.",
    _setup(**_p27()),
    [("cpu", "NodeHighCPU fires for the pinned node", "Operator precedence: * binds tighter than >. Put the comparison in parentheses before joining.", p27_cpu),
     ("labels", "Both alerts carry a team label from node_team_info", "on(instance) group_left(team) copies labels from the right-hand side.", p27_labels),
     ("route", "NodeHighCPU goes to infra-slack and NodeDiskLow to db-pager", "Reload, press Wait, read each delivery.", p27_routes)],
    [p27_severity], [])

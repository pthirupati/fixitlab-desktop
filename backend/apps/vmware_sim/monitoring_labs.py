"""Graded Grafana / Prometheus labs: the registry, the base world every lab starts from, and predicate helpers.

A lab plants a fault in the world model (`monitoring_world`): configuration text that does not match what the exporters
really expose, rules that cannot fire, routing that pages the wrong receiver, a Grafana datasource or panel that points at
nothing. Every task is a predicate over what the world DERIVES from the learner's files and objects (targets, query
results, alert state, delivery), never over a flag. The documented answers live in the closures of the family modules,
not in the state the browser receives.

Families (registered at import): monitoring_labs_prom (slugs `prom-*`), monitoring_labs_graf (slugs `graf-*`).
"""

from __future__ import annotations

import copy
import json
from typing import Callable

from . import graded_labs
from . import monitoring_grafana as G
from . import monitoring_promql as pq
from . import monitoring_world as W

LABS = graded_labs.LabSet("monitoring", families=("monitoring_labs_prom", "monitoring_labs_graf", "monitoring_labs_prom2", "monitoring_labs_graf2", "practice_prometheus", "practice_grafana"))
Pred = Callable[[dict], "tuple[bool, str]"]

PROM_YML = "/etc/prometheus/prometheus.yml"
ALERTS_YML = "/etc/prometheus/rules/alerts.yml"
RECORD_YML = "/etc/prometheus/rules/recording.yml"
AM_YML = "/etc/alertmanager/alertmanager.yml"

LIM_COMMON = [
    "A training model of Prometheus, Alertmanager and Grafana, not the real products: configuration is validated by this model's "
    "own checks (modelled on promtool/amtool messages), never by a real binary.",
    "Series are authored for the lab: counters have a constant slope and gauges a constant value, there is no history, and "
    "rate()/increase() need two samples in the window (window >= 2x the scrape interval) but do not model edge extrapolation.",
    "A virtual clock only moves when you press Wait, so `for:` durations, silences and mute timings are deterministic. Nothing "
    "is sent anywhere: delivery is computed against a catalogue of endpoints defined by the lab.",
]
LIM_GRAFANA = [
    "Grafana objects are edited as the JSON model (dashboard JSON, alert rule, contact point, policy tree), not through the form UI. "
    "Panels show the first series of a query; the time range is fixed at 6h and the minimum step at 15s.",
]


# ── the base world ──────────────────────────────────────────────────────────

HOSTS = {"localhost": "127.0.0.1", "prometheus": "10.0.0.5", "alertmanager": "10.0.0.6", "grafana": "10.0.0.7",
         "node-1": "10.0.1.11", "node-2": "10.0.1.12", "node-3": "10.0.1.13", "node-s1": "10.0.4.11",
         "api-1": "10.0.2.11", "api-2": "10.0.2.12", "payments.internal": "10.0.3.10", "pager-bridge": "10.0.0.9",
         "blackbox": "10.0.0.8", "pushgateway": "10.0.0.10", "prom-eu": "10.0.5.6", "metrics.internal": "10.0.6.1",
         "prometheus-stg": "10.9.0.5", "mimir-gw.internal": "10.0.6.2"}


def base_listeners() -> dict:
    ls = {"localhost:9090": {"kind": "prom"}, "alertmanager:9093": {"kind": "alertmanager"},
          "node-1:9100": {"kind": "node", "params": {"cpu_busy": 0.12}},
          "node-2:9100": {"kind": "node", "params": {"cpu_busy": 0.18, "disk_free": 0.04}},
          "node-3:9100": {"kind": "node", "params": {"cpu_busy": 0.96, "load1": 3.1}},
          "node-s1:9100": {"kind": "node", "params": {"cpu_busy": 0.05}},
          "api-1:8080": {"kind": "app", "params": {"rps": 40.0, "err_ratio": 0.12}},
          "api-2:8080": {"kind": "app", "params": {"rps": 38.0, "err_ratio": 0.12}},
          "payments.internal:8443": {"kind": "app", "scheme": "https", "tls": {"cn": "payments.internal", "ca": "internal-ca"},
                                     "params": {"rps": 12.0, "err_ratio": 0.002}}}
    for v in ls.values():
        v.setdefault("scheme", "http")
        v.setdefault("path", "/metrics")
        v.setdefault("response_s", 0.05)
    return ls


def base_world() -> dict:
    return {"hosts": dict(HOSTS), "listeners": base_listeners(),
            "cert_files": {"/etc/prometheus/certs/internal-ca.pem": "internal-ca",
                           "/etc/prometheus/certs/other-ca.pem": "other-ca"},
            "prom_backends": ["prometheus:9090"], "alertmanagers": ["alertmanager:9093"],
            "endpoints": {
                "webhook": {"http://pager-bridge:9094/alert": {"methods": ["POST"]},
                            "https://alerts.example.test/pagerduty/v2/enqueue": {"methods": ["POST"]}},
                "slack": {"https://hooks.example.test/slack/T0LAB/B0LAB": {"channels": ["#prod-alerts", "#db-oncall"]}},
                "pagerduty_keys": ["lab-pd-key-ops-0001", "lab-pd-key-db-0002"],
                "email_domains": ["example.test"]}}


PROM_OK = """\
global:
  scrape_interval: 30s
  scrape_timeout: 10s
  evaluation_interval: 30s

rule_files:
  - /etc/prometheus/rules/*.yml

alerting:
  alertmanagers:
    - static_configs:
        - targets: ['alertmanager:9093']

scrape_configs:
  - job_name: prometheus
    static_configs:
      - targets: ['localhost:9090']

  - job_name: node
    static_configs:
      - targets: ['node-1:9100', 'node-2:9100', 'node-3:9100']
        labels: {env: prod}

  - job_name: api
    static_configs:
      - targets: ['api-1:8080', 'api-2:8080']
        labels: {env: prod}
"""

AM_OK = """\
global:
  resolve_timeout: 5m

route:
  receiver: default-email
  group_by: [alertname, env]
  group_wait: 30s
  group_interval: 5m
  repeat_interval: 4h
  routes:
    - matchers: ['severity="critical"']
      receiver: team-pager
    - matchers: ['severity="warning"']
      receiver: team-slack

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


def base_grafana() -> dict:
    return {
        "datasources": [{"uid": "prom-main", "name": "Prometheus", "type": "prometheus", "url": "http://prometheus:9090",
                         "access": "proxy", "isDefault": True, "jsonData": {"timeInterval": "30s", "httpMethod": "POST"}}],
        "dashboards": [],
        "alert_rules": [],
        "contact_points": [
            {"name": "email-default", "type": "email", "settings": {"addresses": "oncall@example.test"}},
            {"name": "oncall-pager", "type": "webhook", "settings": {"url": "https://alerts.example.test/pagerduty/v2/enqueue", "httpMethod": "POST"}},
            {"name": "team-slack", "type": "slack", "settings": {"url": "https://hooks.example.test/slack/T0LAB/B0LAB", "recipient": "#prod-alerts"}}],
        "policy": {"receiver": "email-default", "group_by": ["alertname"], "routes": [
            {"object_matchers": [["severity", "=", "critical"]], "receiver": "oncall-pager", "routes": []},
            {"object_matchers": [["severity", "=", "warning"]], "receiver": "team-slack", "routes": []}]},
        "mute_timings": [],
    }


def dash_node(**kw) -> dict:
    return {"uid": "node-overview", "title": "Node Exporter / Overview", "folder": "Infrastructure", "tags": ["node"],
            "templating": [{"name": "instance", "type": "query", "label": "Instance", "query": "label_values(up{job=\"node\"}, instance)",
                            "current": "node-1:9100", "multi": False, "includeAll": False}],
            "panels": [
                {"id": 1, "title": "CPU busy", "type": "timeseries", "datasource": "prom-main", "unit": "percent",
                 "expr": '100 * (1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle",instance=~"$instance"}[$__rate_interval])))'},
                {"id": 2, "title": "Memory available", "type": "stat", "datasource": "prom-main", "unit": "bytes",
                 "expr": 'node_memory_MemAvailable_bytes{instance=~"$instance"}'},
                {"id": 3, "title": "Root filesystem free", "type": "stat", "datasource": "prom-main", "unit": "percentunit",
                 "expr": 'node_filesystem_avail_bytes{mountpoint="/",instance=~"$instance"} / node_filesystem_size_bytes{mountpoint="/",instance=~"$instance"}'}],
            **kw}


def dash_api(**kw) -> dict:
    return {"uid": "api-slo", "title": "API / SLO", "folder": "Applications", "tags": ["api"], "templating": [],
            "panels": [
                {"id": 1, "title": "Request rate", "type": "timeseries", "datasource": "prom-main", "unit": "reqps",
                 "expr": 'sum(rate(http_requests_total{job="api"}[$__rate_interval]))'},
                {"id": 2, "title": "Error ratio", "type": "stat", "datasource": "prom-main", "unit": "percentunit",
                 "expr": 'sum(rate(http_requests_total{job="api",code=~"5.."}[$__rate_interval])) / sum(rate(http_requests_total{job="api"}[$__rate_interval]))',
                 "thresholds": [{"value": 0.01, "color": "orange"}, {"value": 0.05, "color": "red"}]},
                {"id": 3, "title": "p95 latency", "type": "timeseries", "datasource": "prom-main", "unit": "s",
                 "expr": 'histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket{job="api"}[$__rate_interval])))'}],
            **kw}


def new_mon(files: dict, *, running_files: dict | None = None, listeners: Callable[[dict], None] | None = None,
            silences: list | None = None, grafana: dict | None = None, clock: float | None = None,
            onset_s: float = 1500.0, world: Callable[[dict], None] | None = None, readonly: list | None = None) -> dict:
    """Build `state["mon"]`. `running_files` (default: same as files) is what the services actually loaded."""
    w = base_world()
    if listeners:
        listeners(w["listeners"])
    if world:
        world(w)
    for v in w["listeners"].values():
        v.setdefault("scheme", "http")
        v.setdefault("path", "/metrics")
        v.setdefault("response_s", 0.05)
    files = dict(files)
    files.setdefault(AM_YML, AM_OK)
    mon: dict = {"clock": float(clock if clock is not None else W.EPOCH0), "files": files, "world": w, "readonly": list(readonly or []),
                 "silences": copy.deepcopy(silences or []), "grafana": grafana or base_grafana(),
                 "reload": {"prometheus": {"ok": True, "error": "", "at": 0}, "alertmanager": {"ok": True, "error": "", "at": 0}},
                 "alerts_since": {}, "galerts_since": {}}
    run_src = dict(files)
    run_src.update(running_files or {})
    probe = {**mon, "files": run_src}
    loaded, err = W.load_prom(probe)
    assert not err, f"lab setup: the running prometheus config must load: {err}"
    mon["running"] = loaded
    cfg, err = W.parse_am_config(run_src.get(AM_YML, AM_OK))
    assert not err, f"lab setup: the running alertmanager config must load: {err}"
    mon["running_am"] = cfg
    for s in mon["silences"]:
        s.setdefault("state", "active")
        s["starts_at"] = mon["clock"] + float(s.get("starts_in", -3600))
        s["ends_at"] = mon["clock"] + float(s.get("ends_in", 7200))
    d = W.derive(mon, True, first_seen_ago=onset_s)
    G.derive_grafana(mon, d, True)
    for k in list(mon["galerts_since"]):
        mon["galerts_since"][k] = mon["clock"] - onset_s
    return mon


def setup_with(**kw) -> Callable[[dict], None]:
    def setup(state: dict) -> None:
        state["mon"] = new_mon(**kw)
    return setup


# ── predicate helpers ───────────────────────────────────────────────────────

def mon_of(state: dict) -> dict:
    return state["mon"]


def D(state: dict) -> dict:
    """Derived view of the live world (alert since-bookkeeping is read, never written)."""
    mon = copy.deepcopy(state["mon"])
    return W.derive(mon, False)


def GD(state: dict) -> dict:
    mon = copy.deepcopy(state["mon"])
    d = W.derive(mon, False)
    return {"mon": mon, "d": d, "g": G.derive_grafana(mon, d, False)}


def instant(state: dict, expr: str, d: dict | None = None) -> list[dict]:
    d = d or D(state)
    try:
        res = W.run_query(state["mon"], d["full"], expr)
    except pq.PromQLError:
        return []
    return res["result"] if res["resultType"] == "vector" else []


def targets(d: dict, job: str) -> list[dict]:
    return [t for t in d["targets"] if t["job"] == job]


def alerts(d: dict, name: str) -> list[dict]:
    return [a for a in d["alerts"] if a["rule"] == name]


def what_if(state: dict, patch: Callable[[dict], None]) -> dict:
    """Derive the world again with a modified reality (promtool-style: feed the rules other data)."""
    mon = copy.deepcopy(state["mon"])
    patch(mon["world"])
    mon["alerts_since"] = {}
    return W.derive(mon, False, first_seen_ago=10 ** 7)


def what_if_mon(state: dict, patch: Callable[[dict], None]) -> dict:
    """Derive again after changing ANY part of a copy of the world (files, listeners, clock): 'what would this config do if...'.
    The running configuration is reloaded from the on-disk files when `patch` edits them."""
    mon = copy.deepcopy(state["mon"])
    patch(mon)
    mon["alerts_since"] = {}
    return W.derive(mon, False, first_seen_ago=10 ** 7)


def parsed(state: dict, path: str) -> dict:
    doc, err = W.load_yaml(state["mon"]["files"].get(path, ""), path)
    return doc if isinstance(doc, dict) else {}


def running_job(state: dict, job: str) -> dict:
    return next((j for j in state["mon"]["running"]["prom"].get("scrape_configs") or [] if j.get("job_name") == job), {})


def running_rule(state: dict, name: str) -> dict:
    return next((r for r in state["mon"]["running"]["rules"] if r["name"] == name), {})


def files_loaded(state: dict) -> tuple[bool, str]:
    """True when the files on disk validate AND the running rule set equals them (the service was reloaded)."""
    mon = state["mon"]
    loaded, err = W.load_prom(mon)
    if err:
        return False, f"the configuration on disk does not validate: {err}"
    if json.dumps(loaded, sort_keys=True, default=str) != json.dumps(mon["running"], sort_keys=True, default=str):
        return False, "the files on disk are valid but Prometheus is still running the previous configuration: reload it"
    return True, ""


def am_loaded(state: dict) -> tuple[bool, str]:
    mon = state["mon"]
    cfg, err = W.parse_am_config(mon["files"].get(AM_YML, ""))
    if err:
        return False, f"alertmanager.yml does not validate: {err}"
    if json.dumps(cfg, sort_keys=True, default=str) != json.dumps(mon["running_am"], sort_keys=True, default=str):
        return False, "alertmanager.yml is valid but Alertmanager is still running the previous configuration: reload it"
    return True, ""


def route_for(state: dict, labels: dict) -> list[str]:
    am = state["mon"]["running_am"]
    recv = {r.get("name") for r in am.get("receivers") or []}
    routed = W.route_alert(am["route"], labels, (am.get("mute_time_intervals") or []) + (am.get("time_intervals") or []), state["mon"]["clock"], recv)
    return [r["receiver"] for r in routed if not r["muted_by"]]


def graf_route_for(state: dict, labels: dict) -> list[dict]:
    g = state["mon"]["grafana"]
    names = {c["name"] for c in g["contact_points"]}
    return W.route_alert(g["policy"], labels, g.get("mute_timings") or [], state["mon"]["clock"], names)


def all_of(*preds: Pred) -> Pred:
    def pred(state: dict) -> tuple[bool, str]:
        for p in preds:
            ok, why = p(state)
            if not ok:
                return False, why
        return True, ""
    return pred

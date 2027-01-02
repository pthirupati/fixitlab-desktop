"""Grafana practice labs: independent faults planted in datasources, dashboards, alert rules and notifications.

Every fault owns its own Grafana objects. It has a `brk` mutation (what the lab starts with) and a `ref` mutation (what a
correct setup contains) over the same healthy base, so any set of faults composes. The reference actions are the
difference between the two.
"""

from __future__ import annotations

import copy
import json

import yaml

from . import monitoring_grafana as G
from . import monitoring_world as W
from .monitoring_labs import LABS, LIM_COMMON, LIM_GRAFANA, PROM_OK, PROM_YML, ALERTS_YML, base_grafana, new_mon
from .practice_ctr_combo import Fault, tasks_of, ticket_of, title_of
from .practice_grafana_plan import PLAN

PD = "https://alerts.example.test/pagerduty/v2/enqueue"
SLACK = "https://hooks.example.test/slack/T0LAB/B0LAB"
FAULTS: list[Fault] = []
MUT: dict[str, dict] = {}


def fault(key, title, topics, *, brk, ref, listeners=None, jobs=None, world=None, files=None, fix, **kw):
    """``files`` maps a provisioning file to (the text the lab starts with, a correct text)."""
    MUT[key] = {"brk": brk, "ref": ref, "listeners": listeners or {}, "jobs": jobs or {}, "world": world, "files": files or {}}
    FAULTS.append(Fault(key=key, title=title, topics=tuple(topics.split()), setup=None, fix=(fix,), **kw))


# -- building blocks -----------------------------------------------------

def _ds(uid, name, **over):
    return {"uid": uid, "name": name, "type": "prometheus", "url": "http://prometheus:9090", "access": "proxy",
            "isDefault": False, "jsonData": {"timeInterval": "30s"}, **over}


def _panel(pid, title, expr, **over):
    return {"id": pid, "title": title, "type": "stat", "datasource": "prom-main", "unit": "short", "expr": expr, **over}


def _dash(g, uid, title, panels, folder="Operations", templating=None):
    g["dashboards"].append({"uid": uid, "title": title, "folder": folder, "tags": [], "templating": templating or [], "panels": panels})


def _with_dash(uid, title, *panels, **kw):
    def mutate(g):
        _dash(g, uid, title, [copy.deepcopy(p) for p in panels], **{k: copy.deepcopy(v) for k, v in kw.items()})
    return mutate


def _ds_dash(uid, name, dash_uid, **over):
    def mutate(g):
        g["datasources"].append(_ds(uid, name, **copy.deepcopy(over)))
        _dash(g, dash_uid, f"{name} overview", [_panel(1, "Targets up", "count(up == 1)", datasource=uid)])
    return mutate


def _rule(uid, title, expr, value, *, op="gt", hold="5m", severity="critical", **over):
    def mutate(g):
        g["alert_rules"].append({"uid": uid, "title": title, "folder": "Operations", "datasource": "prom-main", "expr": expr,
                                 "threshold": {"type": op, "value": value}, "for": hold, "no_data_state": "NoData",
                                 "exec_err_state": "Error", "labels": {"severity": severity} if severity else {},
                                 "annotations": {"summary": title}, **copy.deepcopy(over)})
    return mutate


def _cp(g, name, typ, **settings):
    g["contact_points"].append({"name": name, "type": typ, "settings": settings})


def _route(g, team, receiver, **extra):
    g["policy"]["routes"].insert(0, {"object_matchers": [["team", "=", team]], "receiver": receiver, "routes": [], **extra})


def _notify(team, name, typ, **settings):
    def mutate(g):
        _cp(g, name, typ, **copy.deepcopy(settings))
        _route(g, team, name)
    return mutate


# -- predicates ----------------------------------------------------------

def _graf(state):
    return state["mon"]["grafana"]


def _derived(state, patch=None):
    mon = copy.deepcopy(state["mon"])
    if patch:
        patch(mon)
    return mon, W.derive(mon, False)


def _view(state, dash_uid, pid):
    """(panel model, evaluation, variable details) of one panel, or (None, {}, {})."""
    mon, d = _derived(state)
    graf = mon["grafana"]
    dash = next((x for x in graf["dashboards"] if x["uid"] == dash_uid), None)
    panel = next((p for p in (dash or {}).get("panels") or [] if p.get("id") == pid), None)
    if panel is None:
        return None, {}, {}
    selected, detail = G.resolve_variables(mon, graf, dash, d["full"])
    return panel, G.eval_panel(mon, graf, dash, panel, selected, d["full"]), detail


def _panel_ok(dash_uid, pid, test, why):
    def pred(state):
        panel, ev, detail = _view(state, dash_uid, pid)
        if panel is None:
            return False, f"panel {pid} of dashboard {dash_uid} is missing"
        if ev.get("status") != "ok":
            return False, f"panel {panel.get('title')!r} shows {ev.get('error') or ev.get('status')}"
        return bool(test(panel, ev, detail)), why
    return pred


def _ds_ok(uid, dash_uid):
    def pred(state):
        ds = next((d for d in _graf(state)["datasources"] if d["uid"] == uid), None)
        if ds is None:
            return False, f"datasource {uid} is missing"
        ok, msg = G.ds_test(state["mon"], ds)
        if not ok:
            return False, f"Save & test of {ds['name']} fails: {msg}"
        return _panel_ok(dash_uid, 1, lambda p, e, v: p.get("datasource") == uid and e.get("value", 0) >= 3,
                         f"the panel on {ds['name']} returns no data: does this datasource point at the Prometheus that scrapes production?")(state)
    return pred


def _evaluate(state, uid, patch=None):
    """The alert rule evaluated as if its condition had already held for a long time."""
    mon, d = _derived(state, patch)
    graf = mon["grafana"]
    rule = next((r for r in graf["alert_rules"] if r["uid"] == uid), None)
    if rule is None:
        return None, {"instances": []}
    since: dict = {}
    G.eval_rule(mon, graf, rule, d["full"], since, set())
    since = {k: mon["clock"] - 10 ** 7 for k in since}
    return rule, G.eval_rule(mon, graf, rule, d["full"], since, set())


def _firing(state, uid, patch=None):
    rule, out = _evaluate(state, uid, patch)
    return rule, [i for i in out["instances"] if i["state"] == "Alerting"]


def _params(address, **values):
    def patch(mon):
        mon["world"]["listeners"][address]["params"].update(values)
    return patch


def _gone(address):
    def patch(mon):
        mon["world"]["listeners"].pop(address, None)
    return patch


def _alerting(uid, healthy, *, bad=None, severity="critical", max_for=None):
    def pred(state):
        rule, rows = _firing(state, uid, bad)
        if rule is None:
            return False, f"alert rule {uid} is missing"
        if not rows:
            return False, f"{rule['title']} does not fire although the problem it watches for is present"
        if _firing(state, uid, healthy)[1]:
            return False, f"{rule['title']} also fires when the service is healthy"
        if severity and rows[0]["labels"].get("severity") != severity:
            return False, f"{rule['title']} must carry severity={severity}"
        if max_for and not 60 <= W.dur(rule.get("for"), 0) <= max_for:
            return False, f"the pending period of {rule['title']} is {rule.get('for')}: use between 1 and {max_for // 60} minutes"
        return True, ""
    return pred


def _delivered(labels, receiver):
    def pred(state):
        graf = _graf(state)
        names = {c["name"] for c in graf["contact_points"]}
        routed = W.route_alert(graf["policy"], labels, graf.get("mute_timings") or [], state["mon"]["clock"], names)
        got = [r["receiver"] for r in routed if not r["muted_by"]]
        shown = ", ".join(f"{k}={v}" for k, v in labels.items())
        if got != [receiver]:
            muted = any(r["muted_by"] for r in routed)
            return False, f"an alert with {shown} goes to {', '.join(got) or ('nobody (muted)' if muted else 'nobody')}, expected {receiver}"
        cp = next(c for c in graf["contact_points"] if c["name"] == receiver)
        ok, msg = G.cp_test(state["mon"], cp)
        return ok, f"the test notification of {receiver} fails: {msg}"
    return pred


# -- datasources ---------------------------------------------------------

def _ds_fault(key, title, bad, hint, symptom, cause, fix, objective, learn, name, world=None, topics="datasources connectivity provisioning"):
    uid = f"ds-{key}"
    fault(key, title, topics, brk=_ds_dash(uid, name, f"d-{key}", **bad), ref=_ds_dash(uid, name, f"d-{key}"), world=world,
          check=_ds_ok(uid, f"d-{key}"), task=f"The {name} datasource answers and its dashboard shows data", hint=hint,
          symptom=symptom, look=f"Save & test on the {name} datasource", cause=cause, fix=fix, objective=objective, learn=learn)


_ds_fault("dsport", "datasource on the wrong port", {"url": "http://prometheus:9009"}, "Prometheus listens on 9090.",
          "Every panel on the Platform datasource says connection refused.", "the datasource URL has the wrong port.",
          "Set the url of the Platform datasource to http://prometheus:9090.", "Repair a datasource URL", "datasource testing", "Platform")
_ds_fault("dshost", "datasource with a mistyped host", {"url": "http://promethues:9090"}, "Read the host name in the error.",
          "The Network datasource fails with 'no such host'.", "the host name is misspelled.",
          "Set the url of the Network datasource to http://prometheus:9090.", "Read a name-resolution error", "container DNS names", "Network")
_ds_fault("dsaccess", "datasource in browser access mode", {"access": "direct"}, "Grafana, not the browser, must call Prometheus.",
          "The Storage datasource cannot resolve its host although Prometheus is up.", "the datasource uses browser access.",
          "Set access to proxy on the Storage datasource.", "Use server access mode", "proxy versus direct access", "Storage")
_ds_fault("dsscheme", "datasource speaking TLS to plain HTTP", {"url": "https://prometheus:9090"}, "This Prometheus serves plain HTTP.",
          "The Security datasource fails with 'server gave HTTP response to HTTPS client'.", "the URL says https.",
          "Set the url of the Security datasource to http://prometheus:9090.", "Match the protocol of the backend", "URL schemes", "Security")
_ds_fault("dspath", "datasource with a stray path", {"url": "http://prometheus:9090/prometheus"}, "Prometheus is served at the root.",
          "The Finance datasource answers 404.", "the URL carries a path prefix Prometheus does not use.",
          "Set the url of the Finance datasource to http://prometheus:9090.", "Fix a route prefix error", "web.route-prefix", "Finance")


def _staging_world(w):
    w["prom_backends"] = list(w["prom_backends"]) + ["prometheus-stg:9090"]
    w["empty_backends"] = ["prometheus-stg:9090"]


_ds_fault("dsstaging", "production datasource reading staging", {"url": "http://prometheus-stg:9090"}, "Compare the URL with the other datasources.",
          "The Retail datasource tests fine but all of its panels are empty.", "it points at the staging Prometheus, which scrapes nothing.",
          "Set the url of the Retail datasource to http://prometheus:9090.", "Check which backend a datasource reads", "a passing test is not data", "Retail",
          world=_staging_world)


# -- Loki ----------------------------------------------------------------

def _loki_world(w):
    for host, n in (("loki", 1), ("loki-gateway", 2)):
        w["hosts"].setdefault(host, f"10.0.31.{n}")
    w["loki_backends"] = ["loki:3100", "loki-gateway:3100"]
    w["loki_tenants"] = {"loki-gateway:3100": ["shop"]}


def _loki_ds(uid, name, **over):
    def mutate(g):
        g["datasources"].append(_ds(uid, name, **{"type": "loki", "url": "http://loki:3100", "jsonData": {}, **copy.deepcopy(over)}))
    return mutate


def _loki_ok(uid):
    def pred(state):
        ds = next((d for d in _graf(state)["datasources"] if d["uid"] == uid), None)
        if ds is None or ds.get("type") != "loki":
            return False, f"Loki datasource {uid} is missing"
        ok, msg = G.ds_test(state["mon"], ds)
        return ok, "" if ok else f"Save & test of {ds['name']} fails: {msg}"
    return pred


def _loki_fault(key, title, bad, good, hint, symptom, cause, fix, objective, learn, name):
    uid = f"ds-{key}"
    fault(key, title, "loki observability backup", brk=_loki_ds(uid, name, **bad), ref=_loki_ds(uid, name, **good), world=_loki_world,
          check=_loki_ok(uid), task=f"The {name} Loki datasource passes Save & test", hint=hint, symptom=symptom,
          look=f"Save & test on the {name} datasource", cause=cause, fix=fix, objective=objective, learn=learn)


_loki_fault("lokiport", "Loki datasource on the gRPC port", {"url": "http://loki:9095"}, {}, "Loki serves its HTTP API on 3100.",
            "Log queries on the Application logs datasource fail with connection refused.", "the URL points at Loki's gRPC port 9095.",
            "Set the url of the Application logs datasource to http://loki:3100.", "Connect Grafana to Loki", "Loki's HTTP and gRPC ports",
            "Application logs")
_loki_fault("lokiaccess", "Loki datasource in browser access mode", {"access": "direct"}, {}, "Grafana, not the browser, must call Loki.",
            "The Audit logs datasource cannot resolve its host although Loki is up.", "the datasource uses browser access.",
            "Set access to proxy on the Audit logs datasource.", "Reach Loki through the Grafana server", "server access mode for Loki",
            "Audit logs")
_loki_fault("lokitenant", "Loki datasource without a tenant header", {"url": "http://loki-gateway:3100"},
            {"url": "http://loki-gateway:3100", "jsonData": {"httpHeaderName1": "X-Scope-OrgID"},
             "secureJsonData": {"httpHeaderValue1": "shop"}},
            "Multi-tenant Loki wants a custom HTTP header.",
            "The Shop logs datasource answers 401 Unauthorized: no org id.",
            "the gateway serves the tenant shop and the datasource sends no X-Scope-OrgID header.",
            "On the Shop logs datasource add jsonData httpHeaderName1 = X-Scope-OrgID and secureJsonData httpHeaderValue1 = shop.",
            "Query a multi-tenant Loki", "the X-Scope-OrgID header", "Shop logs")


# -- panels --------------------------------------------------------------

def panel_fault(key, title, topics, dash, ptitle, bad, good, test, why, **kw):
    uid = f"d-{key}"
    fault(key, title, topics, brk=_with_dash(uid, dash, _panel(1, ptitle, **bad)), ref=_with_dash(uid, dash, _panel(1, ptitle, **good)),
          check=_panel_ok(uid, 1, test, why), **kw)


panel_fault("metric", "panel querying a missing metric", "panels queries dashboards", "Memory", "Available memory",
            {"expr": 'node_memory_Available_bytes{instance="node-1:9100"}', "unit": "bytes"},
            {"expr": 'node_memory_MemAvailable_bytes{instance="node-1:9100"}', "unit": "bytes"},
            lambda p, e, v: abs(e["value"] - 4.4e9) < 1e8, "the panel must show the available memory of node-1",
            task="The Available memory panel shows node-1's available memory", hint="Look up the metric name in Explore.",
            symptom="The Available memory panel on the Memory dashboard says No data.", look="the query of the Available memory panel",
            cause="the metric name is wrong.", fix="Query node_memory_MemAvailable_bytes{instance=\"node-1:9100\"} in that panel.",
            objective="Debug an empty panel", learn="Explore")

panel_fault("jobname", "panel filtering on a wrong job", "queries panels variables", "Fleet", "Healthy nodes",
            {"expr": 'count(up{job="nodes"} == 1)'}, {"expr": 'count(up{job="node"} == 1)'},
            lambda p, e, v: e["value"] == 3, "the panel must count the 3 healthy node exporters",
            task="The Healthy nodes panel counts the node exporters", hint="Check the job label on the up metric.",
            symptom="The Healthy nodes panel on the Fleet dashboard is empty.", look="the query of Healthy nodes",
            cause="the job label value is wrong.", fix="Use count(up{job=\"node\"} == 1) in Healthy nodes.",
            objective="Filter with the right labels", learn="label matchers")

panel_fault("rawcounter", "request panel showing a lifetime total", "queries rate panels", "Traffic", "Requests per second",
            {"expr": 'sum(http_requests_total{job="api"})', "unit": "reqps"}, {"expr": 'sum(rate(http_requests_total{job="api"}[$__rate_interval]))', "unit": "reqps"},
            lambda p, e, v: 60 < e["value"] < 100, "the panel must show the current requests per second of the api",
            task="The Requests per second panel shows a rate", hint="Apply rate() to the counter before summing.",
            symptom="The Traffic dashboard claims the api serves millions of requests per second.", look="the query of Requests per second",
            cause="a counter is shown without rate().", fix="Use sum(rate(http_requests_total{job=\"api\"}[$__rate_interval])).",
            objective="Turn counters into rates", learn="$__rate_interval")

panel_fault("unit", "memory panel with the wrong unit", "units panels formatting", "Capacity", "Total memory",
            {"expr": 'node_memory_MemTotal_bytes{instance="node-1:9100"}', "unit": "ms"}, {"expr": 'node_memory_MemTotal_bytes{instance="node-1:9100"}', "unit": "bytes"},
            lambda p, e, v: p.get("unit") == "bytes" and e["display"].endswith("GB"), "the panel must format its value as bytes",
            task="The Total memory panel is formatted in bytes", hint="Set the panel unit.",
            symptom="The Capacity dashboard reports total memory in milliseconds.", look="the unit of Total memory",
            cause="the panel unit is wrong.", fix="Set unit to bytes on Total memory.", objective="Set panel units", learn="units")


def _red(panel, ev, var):
    return ev["color"] == "red" and G.threshold_color(0.001, panel) == "green"


_ERR = 'sum(rate(http_requests_total{job="api",code=~"5.."}[5m])) / sum(rate(http_requests_total{job="api"}[5m]))'
panel_fault("threshold", "error panel that never turns red", "thresholds panels alerting", "Reliability", "Error ratio",
            {"expr": _ERR, "unit": "percentunit", "thresholds": [{"value": 5, "color": "red"}]},
            {"expr": _ERR, "unit": "percentunit", "thresholds": [{"value": 0.05, "color": "red"}]},
            _red, "the error ratio is 12 percent: it must be red, and green near zero",
            task="The Error ratio panel is red above 5 percent and green near zero", hint="percentunit values run from 0 to 1.",
            symptom="12 percent of requests fail and the Error ratio panel stays green.", look="the thresholds of Error ratio",
            cause="the threshold was written as 5 instead of 0.05.", fix="Set the red threshold of Error ratio to 0.05.",
            objective="Set thresholds in the query's unit", learn="threshold steps")

panel_fault("dsref", "panel bound to a deleted datasource", "datasources panels dashboards", "Latency", "Scraped targets",
            {"expr": "count(up)", "datasource": "prom-old"}, {"expr": "count(up)"},
            lambda p, e, v: e["value"] >= 6, "the panel must count the scraped targets",
            task="The Scraped targets panel reads from the Prometheus datasource", hint="Panels name their datasource by uid: prom-main.",
            symptom="The Scraped targets panel says its datasource was not found.", look="the datasource of Scraped targets",
            cause="the panel references a datasource that was removed.", fix="Set datasource to prom-main on Scraped targets.",
            objective="Re-point a panel", learn="datasource uids")

_Q = 'histogram_quantile(0.95, sum by (%s) (rate(http_request_duration_seconds_bucket{job="api"}[5m])))'
panel_fault("quantile", "p95 panel without buckets", "histograms queries panels", "Performance", "p95 latency",
            {"expr": _Q % "job", "unit": "s"}, {"expr": _Q % "le", "unit": "s"},
            lambda p, e, v: 0 < e["value"] < 5, "the panel must show the 95th percentile latency in seconds",
            task="The p95 latency panel shows a percentile", hint="histogram_quantile needs the le label.",
            symptom="The p95 latency panel on the Performance dashboard is empty.", look="the aggregation in p95 latency",
            cause="the le label is aggregated away.", fix="Aggregate with sum by (le) inside histogram_quantile.",
            objective="Chart histogram percentiles", learn="le buckets")


def _mapped(panel, ev, var):
    return ev["display"] == "UP" and G.map_value(0.0, panel) == "DOWN"


panel_fault("mapping", "status panel showing bare numbers", "value-mappings panels formatting", "Status", "node-1 state",
            {"expr": 'up{job="node",instance="node-1:9100"}'},
            {"expr": 'up{job="node",instance="node-1:9100"}', "mappings": [{"type": "value", "value": 1, "text": "UP"}, {"type": "value", "value": 0, "text": "DOWN"}]},
            _mapped, "the panel must read UP for 1 and DOWN for 0",
            task="The node-1 state panel reads UP or DOWN", hint="Add value mappings for 1 and 0.",
            symptom="The Status wall shows 1 where operators expect UP or DOWN.", look="the mappings of node-1 state",
            cause="the panel has no value mappings.", fix="Add mappings 1 -> UP and 0 -> DOWN to node-1 state.",
            objective="Map values to words", learn="value mappings")


def _varmut(query, expr):
    return _with_dash("d-variable", "Hosts", _panel(1, "Load", expr), templating=[
        {"name": "host", "type": "query", "label": "Host", "query": query, "current": "node-3:9100", "multi": False, "includeAll": False}])


fault("variable", "empty host drop-down", "variables templating dashboards",
      brk=_varmut('label_values(up{job="nodes"}, instance)', 'node_load1{instance=~"$host"}'),
      ref=_varmut('label_values(up{job="node"}, instance)', 'node_load1{instance=~"$host"}'),
      check=_panel_ok("d-variable", 1, lambda p, e, v: len(v.get("host", {}).get("options") or []) == 3 and "$host" in p.get("expr", ""),
                      "the host variable must list the 3 node exporters and the panel must use it"),
      task="The host variable lists the node exporters and drives the panel", hint="Fix the label_values query of the variable.",
      symptom="The Host drop-down on the Hosts dashboard is empty.", look="the templating query of the Hosts dashboard",
      cause="the variable query selects a job that does not exist.", fix="Use label_values(up{job=\"node\"}, instance) for variable host.",
      objective="Repair a template variable", learn="label_values")


def _pin(expr):
    return _with_dash("d-pinned", "Drilldown", _panel(1, "Selected host load", expr), templating=[
        {"name": "node", "type": "query", "label": "Node", "query": 'label_values(up{job="node"}, instance)', "current": "node-3:9100",
         "multi": False, "includeAll": False}])


fault("pinned", "panel ignoring the drop-down", "variables templating queries",
      brk=_pin('node_load1{instance="node-1:9100"}'), ref=_pin('node_load1{instance=~"$node"}'),
      check=_panel_ok("d-pinned", 1, lambda p, e, v: "$node" in p.get("expr", "") or "${node}" in p.get("expr", ""),
                      "the panel must follow the node variable instead of a fixed host"),
      task="The Selected host load panel follows the node variable", hint="Match instance with $node.",
      symptom="Choosing another node on the Drilldown dashboard does not change the load panel.", look="the query of Selected host load",
      cause="the instance is hard-coded.", fix="Use node_load1{instance=~\"$node\"} in Selected host load.",
      objective="Use variables in queries", learn="$variable interpolation")


def _lib(ref_uid):
    def mutate(g):
        g.setdefault("library_panels", []).append({"uid": "lib-up", "name": "Targets up", "type": "stat", "datasource": "prom-main", "unit": "short", "expr": "count(up == 1)"})
        _dash(g, "d-library", "Shared", [{"id": 1, "title": "Targets up", "libraryPanel": ref_uid}])
    return mutate


fault("library", "broken library panel link", "library-panels dashboards panels",
      brk=_lib("lib-targets"), ref=_lib("lib-up"),
      check=_panel_ok("d-library", 1, lambda p, e, v: p.get("libraryPanel") == "lib-up", "the panel must use the shared library panel"),
      task="The Shared dashboard uses the Targets up library panel again", hint="Look up the uid of the library panel.",
      symptom="The Shared dashboard shows 'Library panel was not found'.", look="the libraryPanel reference",
      cause="the dashboard points at a uid that does not exist.", fix="Set libraryPanel to lib-up on the Shared dashboard.",
      objective="Reconnect a library panel", learn="library panels")


def _perm(entries):
    def mutate(g):
        g.setdefault("users", []).extend([{"login": "dana", "role": "Viewer"}, {"login": "sam", "role": "Viewer"}])
        g.setdefault("teams", []).append({"name": "billing-team", "members": ["dana"]})
        g.setdefault("folders", []).append({"title": "Billing", "permissions": copy.deepcopy(entries)})
    return mutate


fault("folder", "team locked out of its folder", "permissions folders rbac",
      brk=_perm([{"role": "Editor", "permission": "Edit"}]),
      ref=_perm([{"role": "Editor", "permission": "Edit"}, {"team": "billing-team", "permission": "View"}]),
      check=lambda s: (G.folder_access(_graf(s), "dana", "Billing") == "View" and G.folder_access(_graf(s), "sam", "Billing") == "",
                       "billing-team member dana needs View on folder Billing, and sam (not in the team) must still have no access"),
      task="The billing team can view the Billing folder and nobody else gains access", hint="Grant the permission to the team, not to the Viewer role.",
      symptom="dana from billing-team cannot open the Billing folder.", look="the permissions of folder Billing",
      cause="the folder has no entry for the team.", fix="Add {team: billing-team, permission: View} to folder Billing.",
      objective="Grant least-privilege access", learn="folder permissions")


# -- alert rules ---------------------------------------------------------

def _node(address, job, **params):
    return {address: {"kind": "node", "scheme": "http", "path": "/metrics", "response_s": 0.05, "params": params}}, {job: [address]}


def alert_fault(key, title, topics, address, job, params, brk, ref, check, **kw):
    listeners, jobs = _node(address, job, **params)
    fault(key, title, topics, brk=brk, ref=ref, listeners=listeners, jobs=jobs, check=check, **kw)


def _r_load(uid, title, job, **over):
    args = {"value": 4, **over}
    value = args.pop("value")
    expr = args.pop("expr", f'node_load1{{job="{job}"}}')
    return _rule(uid, title, expr, value, **args)


alert_fault("athreshold", "alert threshold out of reach", "alerting alert-rules thresholds", "cache-1:9100", "cache", {"load1": 9.0},
            _r_load("r-cache", "Cache overloaded", "cache", value=400), _r_load("r-cache", "Cache overloaded", "cache"),
            _alerting("r-cache", _params("cache-1:9100", load1=0.5)),
            task="Cache overloaded fires above a load of 4 and not on an idle host", hint="The host has a load of 9 when saturated.",
            symptom="cache-1 is saturated and the Cache overloaded rule is Normal.", look="the threshold of Cache overloaded",
            cause="the threshold is far above anything the host reaches.", fix="Set the threshold of Cache overloaded to greater than 4.",
            objective="Set a reachable threshold", learn="rule thresholds")

alert_fault("afor", "alert pending for a day", "alerting alert-rules pending-period", "batch-1:9100", "batch", {"load1": 9.0},
            _r_load("r-batch", "Batch host overloaded", "batch", hold="24h"), _r_load("r-batch", "Batch host overloaded", "batch"),
            _alerting("r-batch", _params("batch-1:9100", load1=0.5), max_for=900),
            task="Batch host overloaded alerts after 1 to 15 minutes", hint="Look at the pending period.",
            symptom="batch-1 has been overloaded since morning and its alert is still Pending.", look="the for value of the rule",
            cause="the pending period is a full day.", fix="Set for to 5m on Batch host overloaded.",
            objective="Tune the pending period", learn="pending versus alerting")


def _r_heartbeat(mode):
    return _rule("r-heart", "Ingest heartbeat", 'up{job="ingest"}', 1, op="lt", hold="2m", no_data_state=mode)


alert_fault("nodata", "silent failure hidden as OK", "alerting no-data alert-rules", "ingest-1:9100", "ingest", {},
            _r_heartbeat("OK"), _r_heartbeat("Alerting"),
            lambda s: ((bool(_firing(s, "r-heart", _no_series("ingest"))[1]) and not _firing(s, "r-heart")[1]),
                       "Ingest heartbeat must alert when the series disappears, and stay quiet while it is healthy"),
            task="Ingest heartbeat alerts when its series disappears", hint="Decide what 'no data' means for a heartbeat.",
            symptom="The ingest job vanished from service discovery and Ingest heartbeat stayed green.", look="the no data handling of the rule",
            cause="no data is treated as OK.", fix="Set no_data_state to Alerting on Ingest heartbeat.",
            objective="Handle missing data", learn="no_data_state")


def _no_series(job):
    def patch(mon):
        mon["running"]["prom"]["scrape_configs"] = [j for j in mon["running"]["prom"]["scrape_configs"] if j["job_name"] != job]
    return patch


alert_fault("alabel", "alert missing its severity", "alerting notification-policies routing", "edge-1:9100", "edge", {"load1": 9.0},
            _r_load("r-edge", "Edge saturated", "edge", severity=""), _r_load("r-edge", "Edge saturated", "edge"),
            _alerting("r-edge", _params("edge-1:9100", load1=0.5)),
            task="Edge saturated is labelled severity=critical", hint="The notification policy routes on the severity label.",
            symptom="Edge saturated fires but only reaches the default mailbox.", look="the labels of Edge saturated",
            cause="the rule has no severity label.", fix="Add the label severity=critical to Edge saturated.",
            objective="Label rules for routing", learn="rule labels")

alert_fault("aquery", "alert watching a missing metric", "alerting alert-rules queries", "stream-1:9100", "stream", {"mem_free": 0.04},
            _rule("r-stream", "Stream memory low", 'node_memory_Free{job="stream"} / node_memory_MemTotal_bytes{job="stream"}', 0.1, op="lt"),
            _rule("r-stream", "Stream memory low", 'node_memory_MemAvailable_bytes{job="stream"} / node_memory_MemTotal_bytes{job="stream"}', 0.1, op="lt"),
            _alerting("r-stream", _params("stream-1:9100", mem_free=0.6)),
            task="Stream memory low fires below 10 percent available memory", hint="Run the query in Explore; it must return a value.",
            symptom="stream-1 ran out of memory while Stream memory low showed No data.", look="the query of Stream memory low",
            cause="the query uses a metric that does not exist.", fix="Divide node_memory_MemAvailable_bytes by node_memory_MemTotal_bytes in the rule query.",
            objective="Validate alert queries", learn="Explore before alerting")

alert_fault("ads", "alert bound to a missing datasource", "alerting datasources alert-rules", "mail-1:9100", "mail", {"load1": 9.0},
            _r_load("r-mail", "Mail relay busy", "mail", datasource="prom-legacy"), _r_load("r-mail", "Mail relay busy", "mail"),
            _alerting("r-mail", _params("mail-1:9100", load1=0.5)),
            task="Mail relay busy evaluates against the Prometheus datasource", hint="The datasource uid is prom-main.",
            symptom="Mail relay busy is in state Error.", look="the datasource of Mail relay busy",
            cause="the rule references a datasource that does not exist.", fix="Set datasource to prom-main on Mail relay busy.",
            objective="Repair an erroring rule", learn="rule datasources")

alert_fault("aop", "disk alert comparing backwards", "alerting alert-rules thresholds", "nas-1:9100", "nas", {"disk_free": 0.03},
            _rule("r-nas", "NAS disk low", 'node_filesystem_avail_bytes{job="nas",mountpoint="/"} / node_filesystem_size_bytes{job="nas",mountpoint="/"}', 0.1, op="gt"),
            _rule("r-nas", "NAS disk low", 'node_filesystem_avail_bytes{job="nas",mountpoint="/"} / node_filesystem_size_bytes{job="nas",mountpoint="/"}', 0.1, op="lt"),
            _alerting("r-nas", _params("nas-1:9100", disk_free=0.6)),
            task="NAS disk low fires when free space drops under 10 percent", hint="Check the direction of the comparison.",
            symptom="NAS disk low fires on healthy disks and is quiet on nas-1, which is nearly full.", look="the threshold type",
            cause="the rule tests for greater than instead of less than.", fix="Set the threshold type of NAS disk low to lt (below 0.1).",
            objective="Choose the comparison direction", learn="gt and lt")


# -- notifications -------------------------------------------------------

def _cp_fault(key, title, team, name, typ, bad, good, hint, symptom, cause, fix, objective, learn):
    labels = {"team": team, "severity": "critical"}
    fault(key, title, "contact-points notifications alerting", brk=_notify(team, name, typ, **bad), ref=_notify(team, name, typ, **good),
          check=_delivered(labels, name), task=f"Critical {team} alerts are delivered by {name}", hint=hint, symptom=symptom,
          look=f"Test on contact point {name}", cause=cause, fix=fix, objective=objective, learn=learn)


_cp_fault("webhook", "dead webhook contact point", "db", "db-webhook", "webhook", {"url": "https://alerts.example.test/pagerduty/enqueue", "httpMethod": "POST"},
          {"url": PD, "httpMethod": "POST"}, "The on-call endpoint path contains /pagerduty/v2/enqueue.",
          "Database alerts fire but no page arrives.", "the webhook URL path is wrong.", f"Set the db-webhook url to {PD}.",
          "Test a webhook contact point", "contact point testing")
_cp_fault("slack", "Slack channel that does not exist", "web", "web-slack", "slack", {"url": SLACK, "recipient": "#web-alert"},
          {"url": SLACK, "recipient": "#prod-alerts"}, "The workspace has #prod-alerts and #db-oncall.",
          "The web team's Slack notifications fail with channel_not_found.", "the recipient channel does not exist.",
          "Set the recipient of web-slack to #prod-alerts.", "Fix a Slack contact point", "Slack recipients")
_cp_fault("pdkey", "rejected paging key", "sre", "sre-pagerduty", "pagerduty", {"integrationKey": "lab-pd-key-old"},
          {"integrationKey": "lab-pd-key-ops-0001"}, "The current operations routing key is lab-pd-key-ops-0001.",
          "SRE pages fail with 'Invalid routing key'.", "the integration key was rotated.",
          "Set the integrationKey of sre-pagerduty to lab-pd-key-ops-0001.", "Rotate an integration key", "PagerDuty routing keys")
_cp_fault("email", "mail relayed to a foreign domain", "hr", "hr-email", "email", {"addresses": "hr-oncall@exmaple.test"},
          {"addresses": "hr-oncall@example.test"}, "The company mail domain is example.test.",
          "HR system alerts bounce with 'relay access denied'.", "the mail domain is misspelled.",
          "Set the addresses of hr-email to hr-oncall@example.test.", "Fix an email contact point", "email addresses")


def _policy(team, receiver):
    def mutate(g):
        _cp(g, f"{team}-pager", "webhook", url=PD, httpMethod="POST")
        _route(g, team, receiver)
    return mutate


fault("policy", "team routed to the wrong contact point", "notification-policies routing alerting",
      brk=_policy("search", "team-slack"), ref=_policy("search", "search-pager"),
      check=_delivered({"team": "search", "severity": "critical"}, "search-pager"),
      task="Critical search alerts are delivered by search-pager", hint="Look at the policy for team=search.",
      symptom="Critical search alerts only show up in Slack.", look="the notification policy tree",
      cause="the team=search policy names the wrong contact point.", fix="Set the contact point of the team=search policy to search-pager.",
      objective="Fix a notification policy", learn="policy matchers")


def _mute(muted):
    def mutate(g):
        g["mute_timings"].append({"name": "always", "time_intervals": [{"times": [{"start_time": "00:00", "end_time": "24:00"}]}]})
        _cp(g, "api-pager", "webhook", url=PD, httpMethod="POST")
        _route(g, "api", "api-pager", **({"mute_time_intervals": ["always"]} if muted else {}))
    return mutate


fault("mute", "pages swallowed by a mute timing", "mute-timings notification-policies silences",
      brk=_mute(True), ref=_mute(False), check=_delivered({"team": "api", "severity": "critical"}, "api-pager"),
      task="Critical api alerts are delivered and not muted", hint="A mute timing is attached to the team=api policy.",
      symptom="The api team has not received a single page this week although alerts fired.", look="mute timings on the team=api policy",
      cause="a mute timing covering the whole day is attached.", fix="Remove the mute timing from the team=api policy.",
      objective="Find muted notifications", learn="mute timings")


# -- data source provisioning files --------------------------------------

def _prov_file(name, uid, url="http://prometheus:9090", key="datasources"):
    entry = {"name": name, "uid": uid, "type": "prometheus", "access": "proxy", "url": url, "jsonData": {"timeInterval": "30s"}}
    return f"# Provisioned by configuration management. Data sources made here are read only in the UI.\n" + yaml.safe_dump(
        {"apiVersion": 1, key: [entry]}, sort_keys=False)


def _provisioned_ok(uid, dash_uid):
    def pred(state):
        ds = next((d for d in _graf(state)["datasources"] if d["uid"] == uid), None)
        if ds is not None and not ds.get("provisioned"):
            return False, f"data source {uid} was not provisioned from its file, so the next rebuild will lose it"
        return _ds_ok(uid, dash_uid)(state)
    return pred


def _prov_fault(key, title, *, stem, name, uid, dash_uid, broken, task, hint, symptom, look, cause, fix, objective, learn):
    path = f"{G.PROVISIONING_DIR}{stem}.yaml"

    def mutate(g):
        _dash(g, dash_uid, f"{name} overview", [_panel(1, "Targets up", "count(up == 1)", datasource=uid)])
    fault(key, title, "provisioning datasources", brk=mutate, ref=mutate,
          files={path: (_prov_file(name, **{"uid": uid, **broken}), _prov_file(name, uid))},
          check=_provisioned_ok(uid, dash_uid), task=task, hint=hint, symptom=symptom, look=look, cause=cause,
          fix=f"{fix} Then press Reload provisioning.", objective=objective, learn=learn)


_prov_fault("prvurl", "provisioned datasource with a wrong port", stem="edge-metrics", name="Edge metrics", uid="edge-metrics",
            dash_uid="edge-overview", broken={"url": "http://prometheus:9091"},
            task="The provisioned Edge metrics datasource answers and its panel shows data",
            hint="Prometheus listens on 9090. The UI refuses edits to a provisioned datasource.",
            symptom="The Edge metrics overview shows a connection error and the datasource cannot be edited in the UI.",
            look="Save & test on Edge metrics, then /etc/grafana/provisioning/datasources/edge-metrics.yaml",
            cause="the provisioning file points at port 9091.", fix="Set url to http://prometheus:9090 in edge-metrics.yaml.",
            objective="Repair a datasource at its source file", learn="read-only provisioned datasources")
_prov_fault("prvuid", "provisioned datasource uid that no dashboard uses", stem="billing-metrics", name="Billing metrics",
            uid="billing-metrics", dash_uid="billing-overview", broken={"uid": "billing-metrics-v2"},
            task="The Billing dashboard finds its datasource by the uid it was built with",
            hint="The dashboard panel asks for the datasource uid billing-metrics.",
            symptom="Every panel of the Billing metrics overview says its datasource was not found, although Save & test passes.",
            look="the panel's datasource uid and the uid in billing-metrics.yaml",
            cause="the file gives the datasource a different uid from the one the dashboard refers to.",
            fix="Set uid to billing-metrics in billing-metrics.yaml.",
            objective="Keep datasource uids stable across rebuilds", learn="datasource uids")
_prov_fault("prvkey", "provisioning file that provisions nothing", stem="search-metrics", name="Search metrics",
            uid="search-metrics", dash_uid="search-overview", broken={"key": "datasource"},
            task="The Search metrics datasource is provisioned from its file and answers",
            hint="Reload provisioning reports how many datasources came from files. Compare the top-level keys with another file.",
            symptom="The Search metrics datasource does not exist after the rebuild, although its file is on the server.",
            look="the datasource list and /etc/grafana/provisioning/datasources/search-metrics.yaml",
            cause="the list is under `datasource`, a key Grafana does not read; it must be `datasources`.",
            fix="Rename the top-level key to datasources in search-metrics.yaml.",
            objective="Check what a provisioning run applied", learn="provisioning file format")

BY_KEY = {f.key: f for f in FAULTS}


def chosen(slug):
    return [BY_KEY[k] for k in PLAN[slug]]


def build(keys, which):
    """which = 'brk' or 'ref' -> the Grafana objects of the lab."""
    g = base_grafana()
    for k in keys:
        MUT[k][which](g)
    return g


_KINDS = (("datasource", "datasources", "uid"), ("contact_point", "contact_points", "name"), ("mute_timing", "mute_timings", "name"),
          ("library_panel", "library_panels", "uid"), ("team", "teams", "name"), ("folder", "folders", "title"),
          ("dashboard", "dashboards", "uid"), ("alert_rule", "alert_rules", "uid"))


def reference_steps(slug):
    brk, ref = build(PLAN[slug], "brk"), build(PLAN[slug], "ref")
    steps = []
    for kind, coll, key in _KINDS:
        old = {o[key]: o for o in brk.get(coll) or []}
        steps += [("save", kind, o) for o in ref.get(coll) or [] if o != old.get(o[key])]
    if brk["policy"] != ref["policy"]:
        steps.append(("save", "policy", ref["policy"]))
    files = [(path, text) for k in PLAN[slug] for path, (_, text) in MUT[k]["files"].items()]
    if files:
        steps += [("write", path, text) for path, text in files] + [("provision",)]
    return steps


def _nothing_removed(slug):
    start = build(PLAN[slug], "brk")

    def pred(state):
        graf = _graf(state)
        for kind, coll, key in _KINDS:
            gone = {o[key] for o in start.get(coll) or []} - {o[key] for o in graf.get(coll) or []}
            if gone:
                return False, f"{kind.replace('_', ' ')} {', '.join(sorted(gone))} was deleted or renamed"
        if graf["policy"].get("receiver") != start["policy"]["receiver"]:
            return False, "the default contact point of the notification policy was changed"
        return True, ""
    return pred


def _register(slug):
    faults = chosen(slug)
    keys = PLAN[slug]

    def lab_setup(state):
        prom = yaml.safe_load(PROM_OK)
        listeners: dict = {}
        for k in keys:
            listeners.update(MUT[k]["listeners"])
            for job, addresses in MUT[k]["jobs"].items():
                prom["scrape_configs"].append({"job_name": job, "static_configs": [{"targets": list(addresses), "labels": {"env": "prod"}}]})

        def world(w):
            for n, address in enumerate(sorted(listeners), 1):
                w["hosts"].setdefault(address.rsplit(":", 1)[0], f"10.0.30.{n}")
                w["listeners"][address] = copy.deepcopy(listeners[address])
            for k in keys:
                if MUT[k]["world"]:
                    MUT[k]["world"](w)
        files = {PROM_YML: yaml.safe_dump(prom, sort_keys=False), ALERTS_YML: "groups: []\n"}
        for k in keys:
            files.update({path: broken for path, (broken, _) in MUT[k]["files"].items()})
        state["mon"] = new_mon(files, world=world, grafana=build(keys, "brk"))
        _, err = G.provision(state["mon"])
        assert not err, err

    LABS.register(slug, title=title_of("Grafana", faults), ticket=ticket_of(faults, "The Grafana estate has problems."),
                  setup=lab_setup, tasks=tasks_of(faults), constraints=[_nothing_removed(slug)], limitations=LIM_COMMON + LIM_GRAFANA)


for _slug in PLAN:
    _register(_slug)


# academy series -> the faults that teach the topic in its name
TOPICS = {
    'datasources': ('dsport', 'dshost', 'dsaccess', 'dsscheme', 'dspath', 'dsstaging'),
    'dashboards': ('library', 'dsref', 'variable', 'metric'),
    'variables': ('variable', 'pinned'),
    'panels': ('metric', 'unit', 'threshold', 'mapping', 'quantile', 'rawcounter'),
    'alerting': ('athreshold', 'afor', 'nodata', 'alabel', 'aquery', 'ads', 'aop'),
    'contact-points': ('webhook', 'slack', 'pdkey', 'email'),
    'auth': ('folder',),
    'sharing': ('library',),
    'provisioning': ('prvurl', 'prvuid', 'prvkey'),
    'loki': ('lokiport', 'lokiaccess', 'lokitenant'),
    'grafana-loki-datasource-down': ('lokiport', 'lokiaccess', 'lokitenant'),
}

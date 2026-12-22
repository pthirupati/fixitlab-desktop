"""Grafana labs, second set (slugs `graf-*`): multi-tenant datasources, default datasource, thresholds, value mappings, library
panels, folder permissions, alert annotation templates, notification-policy continue, error handling, annotations, interval variables,
datasource uid migration, aggregation in panels, mute timings, email contact points and comparison direction in alert rules.

Same contract as monitoring_labs_graf: objects are edited as JSON models, every task is a predicate over what the world derives.
"""

from __future__ import annotations

import calendar
import copy

from . import monitoring_grafana as G
from . import monitoring_world as W
from .monitoring_labs import (
    ALERTS_YML, LABS, LIM_COMMON, LIM_GRAFANA, PROM_OK, PROM_YML, base_grafana, dash_api, dash_node, graf_route_for, new_mon,
)
from .monitoring_labs_graf import EMPTY_ALERTS, ERR_EXPR, _delivered, _panels_ok, _rule_view, ev, mon_for, panel_status, rule

LIM = LIM_COMMON + LIM_GRAFANA


def reg(slug, title, ticket, setup, tasks, constraints=None, limits=None):
    LABS.register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints, limitations=LIM + (limits or []))


def _setup(**kw):
    return lambda s: s.__setitem__("mon", mon_for(**kw))


def _chain(*preds):
    def pred(state):
        for p in preds:
            ok, why = p(state)
            if not ok:
                return False, why
        return True, ""
    return pred


def _eval_in(state, patch):
    """Grafana's derived view of a copy of the world after `patch(mon)` (what would the dashboards / rules do if...)."""
    mon = copy.deepcopy(state["mon"])
    patch(mon)
    d = W.derive(mon, False)
    return {"mon": mon, "d": d, "g": G.derive_grafana(mon, d, False)}


def _ts(y, mo, d, h=0, mi=0):
    return float(calendar.timegm((y, mo, d, h, mi, 0)))


def _ds_ok(state, uid="prom-main"):
    ds = next((d for d in state["mon"]["grafana"]["datasources"] if d["uid"] == uid), None)
    if ds is None:
        return False, f"datasource {uid} is missing"
    ok, msg = G.ds_test(state["mon"], ds)
    return (True, "") if ok else (False, f"Save & test fails: {msg}")


def _ds_identity(state):
    ds = next((d for d in state["mon"]["grafana"]["datasources"] if d["uid"] == "prom-main"), None)
    if ds is None or ds.get("type") != "prometheus":
        return False, "keep the datasource uid prom-main: dashboards and alert rules reference it (edit it, do not recreate it)"
    return True, ""


# ── 11. multi-tenant gateway: tenant header ────────────────────────────────

def _g11():
    g = base_grafana()
    g["datasources"][0].update(url="http://mimir-gw.internal:9090", jsonData={"timeInterval": "30s", "httpMethod": "POST", "httpHeaderName1": "X-Org-ID"},
                               secureJsonData={"httpHeaderValue1": "team_a"})
    g["dashboards"] = [dash_node(), dash_api()]
    g["alert_rules"] = [rule("rule-high-error", "HighErrorRate", ERR_EXPR)]

    def world(w):
        w["prom_tenants"] = ["team-a", "team-b"]
        w["prom_backends"].append("mimir-gw.internal:9090")
    return {"grafana": g, "world": world}


def g11_test(state):
    return _ds_ok(state)


def g11_panels(state):
    ok, why = g11_test(state)
    if not ok:
        return False, why
    for uid in ("node-overview", "api-slo"):
        ok, why = _panels_ok(state, uid)
        if not ok:
            return False, why
    return True, ""


def g11_rule(state):
    ok, why = g11_panels(state)
    if not ok:
        return False, why
    rv, _ = _rule_view(state, "rule-high-error")
    if rv["health"] == "error" or rv["state"] not in ("Pending", "Alerting"):
        return False, f"HighErrorRate is {rv['state']}" + (f": {rv['error']}" if rv["error"] else ": it must see the live 12% error ratio")
    return True, ""


reg("graf-datasource-tenant-header", "Everything is empty since we moved to the multi-tenant metrics gateway",
    "Metrics now sit behind a multi-tenant gateway that identifies the tenant by an HTTP header. Since the move the Prometheus "
    "datasource fails its test, every panel is empty and HighErrorRate is erroring. Repair the datasource in place: the gateway wants "
    "the standard tenant header and the tenant id issued to this team.",
    _setup(**_g11()),
    [("test", "The datasource test succeeds", "Read the first error: the gateway says it received no org id. Which header name does a Mimir-style gateway read?", g11_test),
     ("panels", "Every panel on both dashboards shows data", "After the header name is right the gateway may still refuse the tenant: read the new error.", g11_panels),
     ("rule", "HighErrorRate evaluates and sees the incident", "The rule uses the default datasource.", g11_rule)],
    [_ds_identity], ["The tenant id is stored in the datasource JSON here; real Grafana keeps header values write-only in secureJsonData."])


# ── 12. the wrong default datasource ───────────────────────────────────────

def _g12():
    g = base_grafana()
    g["datasources"][0].update(name="Prometheus-prod", isDefault=False)
    g["datasources"].append({"uid": "prom-stg", "name": "Prometheus-staging", "type": "prometheus", "url": "http://prometheus-stg:9090",
                             "access": "proxy", "isDefault": True, "jsonData": {"timeInterval": "30s", "httpMethod": "POST"}})
    node, api = dash_node(), dash_api()
    for d in (node, api):
        for p in d["panels"]:
            p.pop("datasource", None)
        for v in d["templating"]:
            v.pop("datasource", None)
    g["dashboards"] = [node, api]
    r = rule("rule-high-error", "HighErrorRate", ERR_EXPR)
    r.pop("datasource")
    g["alert_rules"] = [r]

    def world(w):
        w["prom_backends"].append("prometheus-stg:9090")
        w["empty_backends"] = ["prometheus-stg:9090"]
    return {"grafana": g, "world": world}


def g12_default(state):
    dss = state["mon"]["grafana"]["datasources"]
    default = [d for d in dss if d.get("isDefault")]
    if len(default) != 1 or default[0]["uid"] != "prom-main":
        return False, f"the default datasource is {default[0]['name'] if default else 'not set'}: panels without an explicit datasource read it, and staging has no data"
    return True, ""


def g12_panels(state):
    ok, why = g12_default(state)
    if not ok:
        return False, why
    for uid in ("node-overview", "api-slo"):
        ok, why = _panels_ok(state, uid)
        if not ok:
            return False, why
    return True, ""


def g12_rule(state):
    ok, why = g12_panels(state)
    if not ok:
        return False, why
    rv, _ = _rule_view(state, "rule-high-error")
    if rv["state"] not in ("Pending", "Alerting"):
        return False, f"HighErrorRate is {rv['state']}: it should read production and see the 12% error ratio"
    return True, ""


def g12_keep(state):
    uids = {d["uid"] for d in state["mon"]["grafana"]["datasources"]}
    if not {"prom-main", "prom-stg"} <= uids:
        return False, "both datasources must stay: staging is still used by the staging team"
    for d in state["mon"]["grafana"]["dashboards"]:
        for p in d["panels"]:
            if p.get("datasource") not in (None, "", "prom-main"):
                return False, "panels must follow the default datasource or point at prom-main, not at staging"
    return True, ""


reg("graf-default-datasource-staging", "Production dashboards read the staging Prometheus",
    "Since yesterday's provisioning run every production dashboard is empty and HighErrorRate says it sees no data. The dashboards were "
    "never changed. Work out which datasource they actually query and fix it without breaking the staging team's datasource.",
    _setup(**_g12()),
    [("default", "The production Prometheus is the default datasource", "Panels and rules with no datasource of their own use the default. Look at the flags in the datasource list.", g12_default),
     ("panels", "Every panel shows data again", "Check both dashboards after saving.", g12_panels),
     ("rule", "HighErrorRate sees the live incident", "The alert rule also has no datasource of its own.", g12_rule)],
    [g12_keep], [])


# ── 13. thresholds: low is bad ──────────────────────────────────────────────

def _g13():
    g = base_grafana()
    dash = dash_node()
    dash["panels"] = [{"id": 1, "title": "Root filesystem free", "type": "stat", "datasource": "prom-main", "unit": "percent",
                       "expr": 'node_filesystem_avail_bytes{mountpoint="/var",instance=~"$instance"} / node_filesystem_size_bytes{mountpoint="/var",instance=~"$instance"}',
                       "base_color": "green", "thresholds": [{"value": 0.1, "color": "orange"}, {"value": 0.25, "color": "red"}]}]
    g["dashboards"] = [dash]
    return {"grafana": g}


def _g13_panel(state):
    return state["mon"]["grafana"]["dashboards"][0]["panels"][0]


def g13_unit(state):
    st = panel_status(state, "node-overview", 1)
    if st["status"] != "ok":
        return False, f"the panel shows {st['status'].replace('_', ' ')}: {st.get('error') or 'no data'}"
    if st["display"] != "62.00%":
        return False, f"node-1 has 62% free but the tile reads {st['display']}: the query returns a 0-1 ratio and the unit must scale it"
    return True, ""


def g13_colors(state):
    ok, why = g13_unit(state)
    if not ok:
        return False, why
    p = _g13_panel(state)
    for v, want in ((0.04, "red"), (0.15, "orange"), (0.62, "green")):
        got = G.threshold_color(v, p)
        if got != want:
            return False, f"{v * 100:.0f}% free renders {got}, expected {want}: this tile gets worse as the value FALLS, so the base colour is the bad one"
    return True, ""


def g13_node2(state):
    ok, why = g13_colors(state)
    if not ok:
        return False, why

    def pick(mon):
        mon["grafana"]["dashboards"][0]["templating"][0]["current"] = "node-2:9100"
    st = _eval_in(state, pick)["g"]["dashboards"]["node-overview"]["panels"]["1"]
    if st.get("color") != "red" or st.get("display") != "4.00%":
        return False, f"selecting node-2 (4% free) the tile reads {st.get('display')} in {st.get('color')}: it must read 4.00% in red"
    return True, ""


def g13_query(state):
    if "node_filesystem_avail_bytes" not in str(_g13_panel(state).get("expr")):
        return False, "the tile must keep reading the filesystem metrics, not a constant"
    return True, ""


reg("graf-thresholds-low-is-bad", "The disk tile is green at 4% free",
    "On-call looked at the Root filesystem free tile during a disk incident: node-2 showed '0.04%' in green. The tile should read 4.00% "
    "and turn red below 10%, orange below 25% and green above. Fix the unit and the thresholds.",
    _setup(**_g13()),
    [("unit", "node-1 reads 62.00%", "The query yields a ratio between 0 and 1: which unit multiplies by 100?", g13_unit),
     ("colors", "4% is red, 15% orange, 62% green", "Thresholds are steps upwards from the base colour. For 'low is bad', the base is the bad colour.", g13_colors),
     ("node2", "Selecting node-2 shows 4.00% in red", "Use the Instance selector on the dashboard after saving.", g13_node2)],
    [g13_query], [])


# ── 14. value mappings ──────────────────────────────────────────────────────

def _g14():
    g = base_grafana()
    g["dashboards"] = [{"uid": "service-health", "title": "Service health", "folder": "Applications", "tags": ["health"], "templating": [],
                        "panels": [
                            {"id": 1, "title": "API fleet", "type": "stat", "datasource": "prom-main", "unit": "short", "expr": 'min(up{job="api"})',
                             "base_color": "green", "thresholds": [{"value": 1, "color": "red"}],
                             "mappings": [{"type": "value", "value": "true", "text": "UP"}, {"type": "value", "value": "false", "text": "DOWN"}]},
                            {"id": 2, "title": "node-1 exporter", "type": "stat", "datasource": "prom-main", "unit": "short", "expr": 'up{job="node",instance="node-1:9100"}',
                             "base_color": "green", "thresholds": [{"value": 1, "color": "red"}],
                             "mappings": [{"type": "value", "value": "true", "text": "UP"}, {"type": "value", "value": "false", "text": "DOWN"}]}]}]

    def ls(w):
        w.pop("api-2:8080", None)
    return {"grafana": g, "listeners": ls}


def g14_text(state):
    p1, p2 = panel_status(state, "service-health", 1), panel_status(state, "service-health", 2)
    if p1.get("status") != "ok" or p2.get("status") != "ok":
        return False, "a status tile shows no data"
    if p1["display"] != "DOWN":
        return False, f"the API fleet tile reads {p1['display']!r} while api-2 is down: map the value 0 to DOWN"
    if p2["display"] != "UP":
        return False, f"the node-1 exporter tile reads {p2['display']!r}: map the value 1 to UP"
    return True, ""


def g14_colors(state):
    ok, why = g14_text(state)
    if not ok:
        return False, why
    p1, p2 = panel_status(state, "service-health", 1), panel_status(state, "service-health", 2)
    if p1["color"] != "red" or p2["color"] != "green":
        return False, f"DOWN is {p1['color']} and UP is {p2['color']}: DOWN must be red and UP green (base colour covers 0, steps start at 1)"
    return True, ""


def g14_all_up(state):
    ok, why = g14_colors(state)
    if not ok:
        return False, why

    def healthy(mon):
        mon["world"]["listeners"]["api-2:8080"] = {"kind": "app", "scheme": "http", "path": "/metrics", "response_s": 0.05, "params": {"rps": 38.0}}
    st = _eval_in(state, healthy)["g"]["dashboards"]["service-health"]["panels"]["1"]
    if st.get("display") != "UP" or st.get("color") != "green":
        return False, f"with api-2 back the API tile must read UP in green, it reads {st.get('display')} in {st.get('color')}"
    return True, ""


reg("graf-value-mappings-up-down", "The status tiles show 0 and 1 and the colours are upside down",
    "The service health tiles were meant to say UP in green and DOWN in red. Instead api-2's outage shows as a green '0'. Repair the "
    "value mappings and the colour thresholds so each state reads and looks right, including after api-2 recovers.",
    _setup(**_g14()),
    [("text", "DOWN and UP are shown as words", "up is the number 0 or 1: value mappings match numbers, not booleans.", g14_text),
     ("colors", "DOWN is red and UP is green", "The base colour applies below the first threshold step.", g14_colors),
     ("recover", "After api-2 recovers the fleet tile reads UP in green", "The tile is a min() over every api target.", g14_all_up)],
    [], [])


# ── 15. library panel ───────────────────────────────────────────────────────

LIB = {"uid": "lib-reqrate", "name": "Request rate", "type": "timeseries", "datasource": "prom-main", "unit": "reqps",
       "expr": 'sum(rate(http_requests_total{job="apis"}[$__rate_interval]))'}


def _g15():
    g = base_grafana()
    g["library_panels"] = [copy.deepcopy(LIB)]

    def dash(uid, title, folder):
        return {"uid": uid, "title": title, "folder": folder, "tags": ["api"], "templating": [],
                "panels": [{"id": 1, "title": "Request rate", "libraryPanel": {"uid": "lib-reqrate"}},
                           {"id": 2, "title": "Memory", "type": "stat", "datasource": "prom-main", "unit": "bytes", "expr": "avg(process_resident_memory_bytes)"}]}
    g["dashboards"] = [dash("api-overview", "API / Overview", "Applications"), dash("api-oncall", "API / On-call", "Applications"),
                       dash("exec-summary", "Executive summary", "Management")]
    return {"grafana": g}


def _lib_panels_ok(state):
    for uid in ("api-overview", "api-oncall", "exec-summary"):
        st = panel_status(state, uid, 1)
        if st["status"] != "ok":
            return False, f"dashboard {uid}: the Request rate panel shows {st['status'].replace('_', ' ')}: {st.get('error') or 'its query returns nothing'}"
    return True, ""


def g15_library(state):
    lib = next((x for x in state["mon"]["grafana"].get("library_panels", []) if x.get("uid") == "lib-reqrate"), None)
    if lib is None:
        return False, "the library panel lib-reqrate was deleted: three dashboards depend on it"
    return _lib_panels_ok(state)


def g15_all(state):
    ok, why = g15_library(state)
    if not ok:
        return False, why
    st = panel_status(state, "api-overview", 1)
    if abs(st.get("value", 0) - 78.0) > 0.5:
        return False, f"the panel reads {st.get('display')}: total api traffic is 78 req/s"
    return True, ""


def g15_linked(state):
    ok, why = g15_all(state)
    if not ok:
        return False, why
    for d in state["mon"]["grafana"]["dashboards"]:
        p = next(x for x in d["panels"] if x["id"] == 1)
        if not p.get("libraryPanel") or p.get("expr"):
            return False, f"dashboard {d['uid']} no longer uses the library panel (it holds its own copy of the query): fix the shared panel once instead"
    return True, ""


reg("graf-library-panel-shared-fix", "Three dashboards show No data for request rate at once",
    "The Request rate panel is empty on three dashboards at the same time. It is a shared library panel. Fix the problem where it lives, "
    "once, so that all three dashboards recover, and do not unlink the panels.",
    _setup(**_g15()),
    [("library", "The library panel itself returns data", "Look at the library panel's JSON model: compare its selector with the job names on the Targets page.", g15_library),
     ("all", "All three dashboards show the total of 78 req/s", "A library panel is edited in one place and every dashboard follows.", g15_all),
     ("linked", "The dashboards still use the library panel", "Copying the query into each dashboard hides the fault, it does not fix it.", g15_linked)],
    [], [])


# ── 16. folder permissions ──────────────────────────────────────────────────

def _g16():
    g = base_grafana()
    g["users"] = [{"login": "alice", "role": "Viewer"}, {"login": "bob", "role": "Editor"}, {"login": "carol", "role": "Admin"},
                  {"login": "dave", "role": "Viewer"}, {"login": "erin", "role": "Viewer"}]
    g["teams"] = [{"name": "support", "members": ["dave"]}, {"name": "platform", "members": ["bob"]}]
    g["folders"] = [{"title": "Infrastructure", "permissions": [{"role": "Editor", "permission": "Edit"}, {"team": "platform", "permission": "Admin"}]},
                    {"title": "Applications", "permissions": [{"role": "Viewer", "permission": "View"}, {"role": "Editor", "permission": "Edit"}]}]
    g["dashboards"] = [dash_node(), dash_api()]
    return {"grafana": g}


def _access(state, login, folder="Infrastructure"):
    return G.folder_access(state["mon"]["grafana"], login, folder)


def g16_view(state):
    got = _access(state, "alice")
    if got not in ("View", "Edit", "Admin"):
        teams = [t["name"] for t in state["mon"]["grafana"]["teams"] if "alice" in t.get("members", [])]
        return False, f"alice cannot see the Infrastructure folder (teams: {teams or 'none'}): she is a support engineer, and the support team has no access to it"
    return True, ""


def g16_least(state):
    ok, why = g16_view(state)
    if not ok:
        return False, why
    if _access(state, "alice") != "View":
        return False, f"alice has {_access(state, 'alice')} on Infrastructure: support may only View it"
    for login in ("erin",):
        if _access(state, login):
            return False, f"{login} (a plain Viewer outside support) can now access Infrastructure: grant the team, not the Viewer role"
    return True, ""


def g16_others(state):
    ok, why = g16_least(state)
    if not ok:
        return False, why
    want = {"bob": "Admin", "carol": "Admin"}
    for login, perm in want.items():
        if _access(state, login) != perm:
            return False, f"{login} must keep {perm} on Infrastructure (has '{_access(state, login) or 'nothing'}')"
    if _access(state, "dave") != "View":
        return False, "dave (support) must also have View"
    return True, ""


def g16_apps(state):
    for login in ("alice", "erin"):
        if _access(state, login, "Applications") != "View":
            return False, f"{login} lost access to the Applications folder: the change must not touch other folders"
    return True, ""


reg("graf-folder-permissions-support", "Support engineers cannot open the Infrastructure dashboards",
    "During an incident alice, a support engineer, could not open any dashboard in the Infrastructure folder. Support must be able to "
    "view those dashboards (not edit them), no other Viewer should gain access, and the platform team keeps its rights. Fix the team and "
    "the folder permissions.",
    _setup(**_g16()),
    [("view", "alice can view the Infrastructure folder", "Two things are missing: team membership, and a permission for the team on the folder.", g16_view),
     ("least", "alice has View only and a Viewer outside support still has no access", "Give the team View. Do not give the Viewer role access.", g16_least),
     ("others", "Platform and admins keep their rights and dave (support) can view it too", "Check the effective access table for every user.", g16_others)],
    [g16_apps], ["Permissions are modelled as folder entries for a role, a team or a user; inherited dashboard-level permissions and service accounts are not modelled."])


# ── 17. alert annotation templates ──────────────────────────────────────────

SVC_ERR = 'sum by (job) (rate(http_requests_total{code=~"5.."}[5m])) / sum by (job) (rate(http_requests_total[5m]))'


def _g17():
    g = base_grafana()
    g["alert_rules"] = [rule("rule-high-error", "HighErrorRate", SVC_ERR, annotations={
        "summary": "{{ $labels.service }} error ratio is above 5%", "description": "Error ratio is {{ $valu }}, check recent deploys"})]
    return {"grafana": g}


def _instances(state, uid="rule-high-error"):
    rv, _ = _rule_view(state, uid)
    return [i for i in rv["instances"] if i["state"] in ("Pending", "Alerting")]


def g17_summary(state):
    insts = _instances(state)
    if not insts:
        return False, "HighErrorRate has no active instance"
    s = insts[0].get("annotations", {}).get("summary", "")
    if "<no value>" in s or "api" not in s:
        return False, f"the summary renders as {s!r}: it must name the job (labels available: {sorted(insts[0]['labels'])})"
    return True, ""


def g17_desc(state):
    ok, why = g17_summary(state)
    if not ok:
        return False, why
    d = _instances(state)[0].get("annotations", {}).get("description", "")
    if "0.12" not in d:
        return False, f"the description renders as {d!r}: it must show the measured value (0.12)"
    return True, ""


def g17_notify(state):
    ok, why = g17_desc(state)
    if not ok:
        return False, why
    return _delivered(state, "rule-high-error", "oncall-pager")


reg("graf-alert-annotation-template", "The page says '<no value> error ratio' and nothing about how bad it is",
    "HighErrorRate pages on-call correctly, but the message reads '<no value> error ratio is above 5%' and the description shows a raw "
    "template. Fix the annotation templates of the rule so that the page names the job and the measured value, without touching the "
    "alert condition.",
    _setup(**_g17()),
    [("summary", "The summary names the job", "Only labels that the query result carries exist in a template: look at the instance's labels.", g17_summary),
     ("desc", "The description shows the measured value", "The value of a rule's query is {{ $value }} (or $values.<RefID> in newer templates).", g17_desc),
     ("notify", "The corrected alert is delivered to oncall-pager", "Wait for the pending period and read the delivery.", g17_notify)],
    [lambda s: (True, "") if next(r for r in s["mon"]["grafana"]["alert_rules"] if r["uid"] == "rule-high-error")["expr"] == SVC_ERR
     else (False, "the query of the rule must stay as it is: only the annotations are wrong")],
    [])


# ── 18. notification policy: continue ───────────────────────────────────────

def _g18():
    g = base_grafana()
    g["policy"] = {"receiver": "email-default", "group_by": ["alertname"], "routes": [
        {"object_matchers": [["severity", "=", "critical"]], "receiver": "oncall-pager", "routes": []},
        {"object_matchers": [["team", "=", "DB"]], "receiver": "team-slack", "routes": []}]}
    g["alert_rules"] = [rule("rule-db-disk", "DBDiskLow", 'node_filesystem_avail_bytes{mountpoint="/var"} / node_filesystem_size_bytes{mountpoint="/var"}',
                             threshold={"type": "lt", "value": 0.1}, labels={"severity": "critical", "team": "db"})]
    return {"grafana": g}


def g18_routes(state):
    cases = [({"severity": "critical", "team": "db"}, {"oncall-pager", "team-slack"}), ({"severity": "warning", "team": "db"}, {"team-slack"}),
             ({"severity": "critical", "team": "api"}, {"oncall-pager"}), ({"severity": "warning", "team": "web"}, {"email-default"})]
    for labels, want in cases:
        got = {r["receiver"] for r in graf_route_for(state, labels) if not r["muted_by"]}
        if got != want:
            return False, f"an alert with {labels} goes to {sorted(got) or 'nobody'}, expected {sorted(want)}"
    return True, ""


def g18_live(state):
    ok, why = g18_routes(state)
    if not ok:
        return False, why
    rv, _ = _rule_view(state, "rule-db-disk")
    live = [i for i in rv["instances"] if i["state"] == "Alerting"]
    if not live:
        return False, "DBDiskLow is not Alerting yet: wait for its pending period"
    got = set(live[0]["delivery"]["receivers"])
    if got != {"oncall-pager", "team-slack"}:
        return False, f"DBDiskLow is delivered to {sorted(got)}, expected oncall-pager and team-slack"
    return True, ""


def g18_policy_valid(state):
    names = {c["name"] for c in state["mon"]["grafana"]["contact_points"]}
    if not {"oncall-pager", "team-slack", "email-default"} <= names:
        return False, "the contact points must stay"
    return True, ""


reg("graf-policy-continue-team", "The DBA Slack channel never sees the critical database alerts",
    "DBDiskLow is critical for the database team and it pages oncall-pager, but the team's Slack channel never hears about it. "
    "Critical database alerts must notify both, database warnings Slack only, other criticals only the pager. Repair the "
    "notification policy tree.",
    _setup(**_g18()),
    [("routes", "Preview routing: db critical -> pager + slack, db warning -> slack, other critical -> pager, rest -> email", "A matching child stops matching unless it has continue. Label values are case-sensitive.", g18_routes),
     ("live", "DBDiskLow is delivered to oncall-pager and team-slack", "Wait for the pending period after saving the policy.", g18_live)],
    [g18_policy_valid], [])


# ── 19. error handling ──────────────────────────────────────────────────────

def _g19():
    g = base_grafana()
    g["datasources"][0].update(url="http://prometheus:9091")
    g["alert_rules"] = [rule("rule-high-error", "HighErrorRate", ERR_EXPR, no_data_state="OK", exec_err_state="OK", **{"for": "5m"})]
    return {"grafana": g}


def g19_ds(state):
    return _ds_ok(state)


def g19_state(state):
    ok, why = g19_ds(state)
    if not ok:
        return False, why
    r = next(r for r in state["mon"]["grafana"]["alert_rules"] if r["uid"] == "rule-high-error")
    if r.get("exec_err_state", "Error") == "OK":
        return False, "the rule treats a failing query as OK: an outage of the datasource would look like a healthy system"
    if r.get("exec_err_state") != "Alerting":
        return False, f"error handling is {r.get('exec_err_state')}: set it to Alerting so a failing query raises an alert that follows the notification policy"
    return True, ""


def g19_breaks(state):
    ok, why = g19_state(state)
    if not ok:
        return False, why

    def broken(mon):
        mon["grafana"]["datasources"][0]["url"] = "http://prometheus:9091"
        mon["galerts_since"] = {}
        d = W.derive(mon, True)
        G.derive_grafana(mon, d, True)
        mon["clock"] += 1800
    x = _eval_in(state, broken)
    rv = x["g"]["rules"]["rule-high-error"]
    live = [i for i in rv["instances"] if i["state"] == "Alerting"]
    if not live:
        return False, f"when the datasource fails the rule is {rv['state']} and raises no alert"
    if "oncall-pager" not in live[0]["delivery"]["receivers"]:
        return False, f"the datasource-error alert is delivered to {live[0]['delivery']['receivers'] or 'nobody'}, expected oncall-pager"
    return True, ""


reg("graf-alert-error-state-handling", "The alert said OK for six hours while Prometheus was unreachable",
    "HighErrorRate showed green during the last incident because Grafana could not reach Prometheus, and the rule was told to treat "
    "errors as OK. Repair the datasource and set the rule's error handling so that the next datasource failure raises an alert that "
    "reaches the on-call pager.",
    _setup(**_g19()),
    [("ds", "The datasource test succeeds", "Read the datasource error.", g19_ds),
     ("state", "The rule raises an alert when its query fails", "Error handling offers Error, Alerting and OK: which one produces a notification instance?", g19_state),
     ("breaks", "If the datasource fails again the alert reaches oncall-pager after the pending period", "The policy routes by severity: the error instance inherits the rule's labels.", g19_breaks)],
    [_ds_identity], [])


# ── 20. dashboard annotations ───────────────────────────────────────────────

def _g20():
    g = base_grafana()
    api = dash_api()
    api["annotations"] = [{"name": "Outages", "datasource": "prom-old", "expr": 'up{job="apis"} == 0', "enable": False,
                           "text": "{{ $labels.instance }} was down"}]
    g["dashboards"] = [api]

    def ls(w):
        w.pop("api-2:8080", None)
    return {"grafana": g, "listeners": ls}


def _ann(state):
    return ev(state)["g"]["dashboards"]["api-slo"]["annotations"]["Outages"]


def g20_enabled(state):
    a = next(a for a in state["mon"]["grafana"]["dashboards"][0]["annotations"] if a["name"] == "Outages")
    if a.get("enable") is False:
        return False, "the Outages annotation is switched off: enable it"
    return True, ""


def g20_ds(state):
    ok, why = g20_enabled(state)
    if not ok:
        return False, why
    a = _ann(state)
    if a["status"] == "error":
        return False, f"the annotation query fails: {a['error']}"
    return True, ""


def g20_marks(state):
    ok, why = g20_ds(state)
    if not ok:
        return False, why
    a = _ann(state)
    if a["count"] != 1 or not any("api-2:8080 was down" in t for t in a.get("text", [])):
        return False, f"the annotation marks {a['count']} events ({a.get('text')}): it must mark the outage of api-2 with the text 'api-2:8080 was down'"
    return True, ""


reg("graf-dashboard-annotations", "The outage markers disappeared from the API dashboard",
    "The API / SLO dashboard used to draw a vertical marker whenever an api instance was down. After the datasource migration there are "
    "no markers, even though api-2 is down right now. Repair the annotation query so that it marks api-2's outage with a readable label.",
    _setup(**_g20()),
    [("enabled", "The Outages annotation is enabled", "Annotation queries have an enable switch in their settings.", g20_enabled),
     ("datasource", "The annotation query runs without an error", "The annotation names a datasource uid: does it exist?", g20_ds),
     ("marks", "It marks api-2's outage with 'api-2:8080 was down'", "The query selects the job by name: check the spelling against the Targets.", g20_marks)],
    [], [])


# ── 21. interval variable ───────────────────────────────────────────────────

def _g21():
    g = base_grafana()
    dash = {"uid": "api-rate", "title": "API / Rates", "folder": "Applications", "tags": ["api"],
            "templating": [{"name": "window", "type": "custom", "label": "Window", "query": "15s,1m,5m", "current": "15s", "multi": False, "includeAll": False}],
            "panels": [{"id": 1, "title": "Request rate", "type": "timeseries", "datasource": "prom-main", "unit": "reqps",
                        "expr": 'sum(rate(http_requests_total{job="api"}[$interval]))'},
                       {"id": 2, "title": "Errors per second", "type": "timeseries", "datasource": "prom-main", "unit": "reqps",
                        "expr": 'sum(rate(http_requests_total{job="api",code=~"5.."}[$interval]))'}]}
    g["dashboards"] = [dash]
    return {"grafana": g}


def _with_window(state, value):
    def patch(mon):
        for v in mon["grafana"]["dashboards"][0]["templating"]:
            v["current"] = value
    return _eval_in(state, patch)["g"]["dashboards"]["api-rate"]


def g21_parse(state):
    for pid in ("1", "2"):
        st = ev(state)["g"]["dashboards"]["api-rate"]["panels"][pid]
        if st["status"] == "error":
            return False, f"panel {pid} fails: {st['error']} (the panels use a variable that is not defined under that name)"
    return True, ""


def g21_options(state):
    ok, why = g21_parse(state)
    if not ok:
        return False, why
    dash = state["mon"]["grafana"]["dashboards"][0]
    opts = [o.strip() for v in dash["templating"] for o in str(v.get("query", "")).split(",") if o.strip()]
    if not opts:
        return False, "the window variable has no options"
    for o in opts:
        d = _with_window(state, o)
        for pid, st in d["panels"].items():
            if st["status"] != "ok":
                return False, f"with the window set to {o} panel {pid} shows {st['status'].replace('_', ' ')}: a window shorter than two scrape intervals (30s) holds fewer than two samples"
    return True, ""


def g21_default(state):
    ok, why = g21_options(state)
    if not ok:
        return False, why
    st = ev(state)["g"]["dashboards"]["api-rate"]["panels"]["1"]
    if st["status"] != "ok":
        return False, "with the default window the Request rate panel shows no data"
    if "[5m]" not in st.get("resolved", ""):
        return False, f"the default window resolves to {st.get('resolved')}: operators expect the default to be 5m"
    return True, ""


reg("graf-interval-variable", "The rate panels fail with a duration error and the 15s choice shows nothing",
    "The API / Rates dashboard has a Window picker for its rate() panels. Both panels fail with a duration parse error, and when someone "
    "forced them to work the 15s choice showed nothing. Repair the variable wiring and its options so that every choice works, with 5m as the default.",
    _setup(**_g21()),
    [("parse", "Both panels evaluate without an error", "The panels and the variable must use the same name.", g21_parse),
     ("options", "Every option of the window variable returns data", "rate() needs two samples in its window: Prometheus scrapes every 30s.", g21_options),
     ("default", "The default window is 5m", "The variable's current value is what the dashboard opens with.", g21_default)],
    [], [])


# ── 22. datasource uid migration ────────────────────────────────────────────

def _g22():
    g = base_grafana()
    node, api = dash_node(), dash_api()
    for d in (node, api):
        for p in d["panels"]:
            p["datasource"] = "prom-legacy"
        for v in d["templating"]:
            v["datasource"] = "prom-legacy"
    g["dashboards"] = [node, api]
    g["alert_rules"] = [rule("rule-high-error", "HighErrorRate", ERR_EXPR, datasource="prom-legacy")]
    return {"grafana": g}


def g22_panels(state):
    for uid in ("node-overview", "api-slo"):
        ok, why = _panels_ok(state, uid)
        if not ok:
            return False, why
    return True, ""


def g22_vars(state):
    ok, why = g22_panels(state)
    if not ok:
        return False, why
    x = ev(state)
    opts = x["g"]["dashboards"]["node-overview"]["variables"]["instance"]["options"]
    if not opts:
        return False, "the Instance variable has no options: its query still names the old datasource"
    return True, ""


def g22_rule(state):
    ok, why = g22_vars(state)
    if not ok:
        return False, why
    rv, _ = _rule_view(state, "rule-high-error")
    if rv["health"] == "error" or rv["state"] not in ("Pending", "Alerting"):
        return False, f"HighErrorRate is {rv['state']}" + (f": {rv['error']}" if rv["error"] else "")
    return True, ""


def g22_single(state):
    dss = state["mon"]["grafana"]["datasources"]
    if len(dss) != 1 or dss[0]["uid"] != "prom-main":
        return False, "there must be exactly one Prometheus datasource, prom-main: pointing the objects at the real uid is the fix, not recreating the old one"
    return True, ""


reg("graf-datasource-uid-migrated", "After the datasource was recreated every object says 'Datasource prom-legacy was not found'",
    "The Prometheus datasource was deleted and recreated during a migration; it now has the uid prom-main instead of prom-legacy. Every "
    "panel, the Instance variable and the alert rule still name the old uid. Repair the references (do not recreate the old datasource).",
    _setup(**_g22()),
    [("panels", "All panels on both dashboards show data", "Panel JSON names its datasource by uid.", g22_panels),
     ("vars", "The Instance variable lists the nodes", "Variables carry their own datasource reference.", g22_vars),
     ("rule", "HighErrorRate evaluates and sees the incident", "Alert rules have a datasource uid in their JSON too.", g22_rule)],
    [g22_single], [])


# ── 23. missing aggregation in panels ───────────────────────────────────────

def _g23():
    g = base_grafana()
    g["dashboards"] = [{"uid": "api-slo", "title": "API / SLO", "folder": "Applications", "tags": ["api"], "templating": [],
                        "panels": [
                            {"id": 1, "title": "Request rate", "type": "stat", "datasource": "prom-main", "unit": "reqps",
                             "expr": 'rate(http_requests_total{job="api"}[$__rate_interval])'},
                            {"id": 2, "title": "Error ratio", "type": "stat", "datasource": "prom-main", "unit": "percentunit",
                             "expr": 'rate(http_requests_total{job="api",code=~"5.."}[$__rate_interval]) / rate(http_requests_total{job="api"}[$__rate_interval])',
                             "thresholds": [{"value": 0.01, "color": "orange"}, {"value": 0.05, "color": "red"}]}]}]
    return {"grafana": g}


def g23_rate(state):
    st = panel_status(state, "api-slo", 1)
    if st["status"] != "ok":
        return False, f"the Request rate tile shows {st['status'].replace('_', ' ')}"
    if abs(st["value"] - 78.0) > 0.5:
        return False, f"the Request rate tile reads {st['display']}: it shows one series, not the total of 78 req/s over every api instance"
    return True, ""


def g23_ratio(state):
    ok, why = g23_rate(state)
    if not ok:
        return False, why
    st = panel_status(state, "api-slo", 2)
    if st["status"] != "ok":
        return False, f"the Error ratio tile shows {st['status'].replace('_', ' ')}"
    if st["display"] != "12.00%":
        return False, f"the Error ratio tile reads {st['display']}: expected the fleet-wide 12.00% (without aggregation the 5xx series is divided by itself)"
    return True, ""


def g23_color(state):
    ok, why = g23_ratio(state)
    if not ok:
        return False, why
    if panel_status(state, "api-slo", 2)["color"] != "red":
        return False, "12% errors must render red"
    return True, ""


reg("graf-panel-missing-aggregation", "The API tiles show half the traffic and the error ratio is blank",
    "The Request rate tile of the SLO dashboard reads 35 req/s while the load balancer shows 78, and the Error ratio tile says 100%. "
    "The panels display only the first series their queries return. Fix both queries so they report fleet-wide numbers.",
    _setup(**_g23()),
    [("rate", "Request rate reads the 78 req/s total", "A stat panel shows the first series: sum the rate over the instances.", g23_rate),
     ("ratio", "Error ratio reads 12.00%", "Dividing two vectors matches series by ALL their labels, including code: the 5xx series is divided by itself. Aggregate both sides first.", g23_ratio),
     ("color", "The error ratio tile is red", "12% is above the 5% red threshold already configured.", g23_color)],
    [], [])


# ── 24. mute timing: maintenance window ─────────────────────────────────────

MT_BAD = {"name": "sunday-maintenance", "time_intervals": [{"weekdays": ["sunday"], "times": [{"start_time": "02:00", "end_time": "04:00"}]}]}


def _g24():
    g = base_grafana()
    g["mute_timings"] = [{"name": "sunday-maintenance", "time_intervals": [{"weekdays": ["saturday"], "times": [{"start_time": "02:00", "end_time": "06:00"}]}]}]
    g["policy"] = {"receiver": "email-default", "group_by": ["alertname"], "routes": [
        {"object_matchers": [["severity", "=", "critical"]], "receiver": "oncall-pager", "mute_time_intervals": ["sunday-maintenance"], "routes": []},
        {"object_matchers": [["severity", "=~", "warning|info"]], "receiver": "team-slack", "routes": []}]}
    g["alert_rules"] = [rule("rule-cpu", "NodeHighCPU", CPU_EXPR_G, threshold={"type": "gt", "value": 0.9}, labels={"severity": "warning", "team": "infra"})]
    return {"grafana": g}


CPU_EXPR_G = 'avg by (instance) (1 - rate(node_cpu_seconds_total{mode="idle"}[5m]))'
SUN_03 = _ts(2026, 11, 1, 3, 0)
SUN_05 = _ts(2026, 11, 1, 5, 0)
TUE_03 = _ts(2026, 10, 27, 3, 0)


def _routed_at(state, labels, ts):
    g = state["mon"]["grafana"]
    names = {c["name"] for c in g["contact_points"]}
    routed = W.route_alert(g["policy"], labels, g.get("mute_timings") or [], ts, names)
    return [r for r in routed if not r["muted_by"]]


def g24_warning(state):
    w = {"severity": "warning", "team": "infra"}
    if _routed_at(state, w, SUN_03):
        return False, "a warning on Sunday 03:00 UTC is still delivered: the maintenance window is Sundays 02:00-04:00 for non-critical alerts"
    if not _routed_at(state, w, SUN_05):
        return False, "a warning on Sunday 05:00 is muted: the window ends at 04:00"
    if not _routed_at(state, w, TUE_03):
        return False, "a warning on a Tuesday at 03:00 is muted: the window is on Sundays only"
    return True, ""


def g24_critical(state):
    ok, why = g24_warning(state)
    if not ok:
        return False, why
    if not _routed_at(state, {"severity": "critical", "team": "infra"}, SUN_03):
        return False, "critical alerts are muted during the window: criticals must always page"
    return True, ""


def g24_live(state):
    ok, why = g24_critical(state)
    if not ok:
        return False, why
    return _delivered(state, "rule-cpu", "team-slack")


reg("graf-mute-timing-maintenance-window", "The Sunday maintenance window mutes the pager and not the noise",
    "The Sunday 02:00-04:00 maintenance window was created to quiet warnings while backups run. Warnings still arrive on Sunday night and, "
    "worse, critical alerts are muted when they should always page. Fix the mute timing and where it is attached in the policy tree.",
    _setup(**_g24()),
    [("warning", "A warning is muted Sunday 03:00 and delivered on Sunday 05:00 and Tuesday 03:00", "Compare the weekday and the clock times in the timing with the stated window.", g24_warning),
     ("critical", "A critical alert is never muted", "Mute timings attach to a route in the policy tree.", g24_critical),
     ("live", "NodeHighCPU (a warning) is delivered to team-slack right now", "It is Tuesday morning in the lab clock.", g24_live)],
    [], ["Mute timings are evaluated in UTC."])


# ── 25. e-mail contact point ────────────────────────────────────────────────

def _g25():
    g = base_grafana()
    g["contact_points"].append({"name": "ops-email", "type": "email", "settings": {"addresses": "ops-team@example.tst; oncall@@example.test, sre@corp.example"}})
    g["policy"] = {"receiver": "email-default", "group_by": ["alertname"], "routes": [
        {"object_matchers": [["severity", "=", "critical"]], "receiver": "oncall-pager", "routes": []},
        {"object_matchers": [["severity", "=", "warning"]], "receiver": "ops-email", "routes": []}]}
    g["alert_rules"] = [rule("rule-cpu", "NodeHighCPU", CPU_EXPR_G, threshold={"type": "gt", "value": 0.9}, labels={"severity": "warning", "team": "infra"})]
    return {"grafana": g}


def _recipients(state):
    cp = next(c for c in state["mon"]["grafana"]["contact_points"] if c["name"] == "ops-email")
    import re as _re
    return [a.strip() for a in _re.split(r"[;,\n]", str(cp["settings"].get("addresses", ""))) if a.strip()]


def g25_test(state):
    cp = next((c for c in state["mon"]["grafana"]["contact_points"] if c["name"] == "ops-email"), None)
    if cp is None:
        return False, "the ops-email contact point was deleted"
    ok, msg = G.cp_test(state["mon"], cp)
    return (True, "") if ok else (False, f"the test notification fails: {msg}")


def g25_keep(state):
    ok, why = g25_test(state)
    if not ok:
        return False, why
    got = set(_recipients(state))
    need = {"ops-team@example.test", "oncall@example.test"}
    if not need <= got:
        return False, f"the contact point must still notify {sorted(need)} (has {sorted(got)}): repair the addresses, do not drop them"
    return True, ""


def g25_live(state):
    ok, why = g25_keep(state)
    if not ok:
        return False, why
    return _delivered(state, "rule-cpu", "ops-email")


reg("graf-contact-email-recipients", "The warning e-mails never arrive",
    "NodeHighCPU warnings are routed to the ops-email contact point and nobody receives them. The test notification fails. Repair the "
    "recipient list (typos and a recipient outside the mail relay's allowed domain) and keep the two team addresses on it.",
    _setup(**_g25()),
    [("test", "The ops-email test notification succeeds", "The test reports the first bad address. Read it again after each fix.", g25_test),
     ("keep", "ops-team@example.test and oncall@example.test are still recipients", "Fix the spelling, do not delete the addresses.", g25_keep),
     ("live", "NodeHighCPU is delivered to ops-email", "Wait for the pending period.", g25_live)],
    [], ["The relay only accepts recipients in the example.test domain in this lab."])


# ── 26. comparison direction ────────────────────────────────────────────────

DISK_EXPR = 'node_filesystem_avail_bytes{mountpoint="/var"} / node_filesystem_size_bytes{mountpoint="/var"}'


def _g26():
    g = base_grafana()
    g["alert_rules"] = [rule("rule-disk", "DiskLow", DISK_EXPR, threshold={"type": "gt", "value": 0.1}, labels={"severity": "warning", "team": "infra"},
                             **{"for": "5m"})]
    return {"grafana": g}


def g26_fires(state):
    rv, _ = _rule_view(state, "rule-disk")
    insts = [i for i in rv["instances"] if i["state"] in ("Pending", "Alerting")]
    hosts = {i["labels"].get("instance") for i in insts}
    if hosts != {"node-2:9100"}:
        return False, f"DiskLow is active for {sorted(h or '(none)' for h in hosts) or 'nothing'}: only node-2 (4% free) is low, the healthy nodes have 62% free"
    return True, ""


def g26_quiet(state):
    ok, why = g26_fires(state)
    if not ok:
        return False, why

    def healthy(mon):
        mon["world"]["listeners"]["node-2:9100"]["params"]["disk_free"] = 0.62
    x = _eval_in(state, healthy)
    if x["g"]["rules"]["rule-disk"]["instances"]:
        return False, "DiskLow is active when every node has 62% free: the alert must only fire when free space is LOW"
    return True, ""


def g26_notify(state):
    ok, why = g26_quiet(state)
    if not ok:
        return False, why
    return _delivered(state, "rule-disk", "team-slack", instance="node-2:9100")


reg("graf-alert-comparison-direction", "DiskLow pages for every healthy disk and ignores the full one",
    "The DiskLow alert is firing for every node with plenty of space and is silent for node-2, whose /var is 96% full. Repair the "
    "condition of the rule and make sure the page for node-2 goes out.",
    _setup(**_g26()),
    [("fires", "DiskLow is active for node-2 only", "'IS ABOVE' versus 'IS BELOW' in the threshold: which direction means low?", g26_fires),
     ("quiet", "DiskLow is quiet when every node has 62% free", "A condition that is true for healthy disks is inverted.", g26_quiet),
     ("notify", "The warning for node-2 is delivered to team-slack", "Wait for the pending period.", g26_notify)],
    [], [])

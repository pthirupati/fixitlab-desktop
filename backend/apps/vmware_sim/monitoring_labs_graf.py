"""Grafana labs (slugs `graf-*`): datasources, variables, panels, alert rules, contact points, policy and mute timings,
all evaluated against the Prometheus series the same world serves. Objects are edited as JSON in the Lab workbench."""

from __future__ import annotations

import copy

from . import monitoring_grafana as G
from . import monitoring_world as W
from .monitoring_labs import (
    ALERTS_YML, LABS, LIM_COMMON, LIM_GRAFANA, PROM_OK, PROM_YML, GD, base_grafana, dash_api, dash_node, graf_route_for,
    new_mon, what_if,
)

LIM = LIM_COMMON + LIM_GRAFANA
EMPTY_ALERTS = "groups: []\n"


def reg(slug, title, ticket, setup, tasks, constraints=None, limits=None):
    LABS.register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints, limitations=LIM + (limits or []))


def rule(uid, title, expr, **kw):
    base = {"uid": uid, "title": title, "folder": "Applications", "group": "slo", "expr": expr, "datasource": "prom-main",
            "threshold": {"type": "gt", "value": 0.05}, "for": "5m", "eval_interval": "1m", "no_data_state": "NoData",
            "exec_err_state": "Error", "labels": {"severity": "critical", "team": "api"},
            "annotations": {"summary": title}}
    base.update(kw)
    return base


ERR_EXPR = ('sum(rate(http_requests_total{job="api",code=~"5.."}[5m])) / sum(rate(http_requests_total{job="api"}[5m]))')
CPU_EXPR = 'avg by (instance) (1 - rate(node_cpu_seconds_total{mode="idle"}[5m]))'


def mon_for(grafana, **kw):
    kw.setdefault("files", {PROM_YML: PROM_OK, ALERTS_YML: EMPTY_ALERTS})
    return new_mon(grafana=grafana, **kw)


def ev(state):
    return GD(state)


def panel_status(state, dash_uid, panel_id):
    x = ev(state)
    return x["g"]["dashboards"][dash_uid]["panels"].get(str(panel_id), {"status": "missing", "error": "no such panel"})


def _panels_ok(state, dash_uid):
    x = ev(state)
    dash = x["g"]["dashboards"].get(dash_uid)
    if dash is None:
        return False, f"dashboard {dash_uid} is missing"
    for pid, p in dash["panels"].items():
        title = next((q.get("title") for d in x["mon"]["grafana"]["dashboards"] if d["uid"] == dash_uid for q in d["panels"] if str(q["id"]) == pid), pid)
        if p["status"] != "ok":
            return False, f"panel '{title}' shows {p['status'].replace('_', ' ')}: {p.get('error') or 'its query returns nothing'}"
    return True, ""


def _rule_view(state, uid):
    x = ev(state)
    return x["g"]["rules"].get(uid), x


def _delivered(state, uid, receiver, **labels):
    rv, x = _rule_view(state, uid)
    if rv is None:
        return False, f"rule {uid} is missing"
    if rv["health"] == "error":
        return False, f"rule {uid} fails to evaluate: {rv['error']}"
    insts = [i for i in rv["instances"] if all(i["labels"].get(k) == v for k, v in labels.items())]
    if not insts:
        return False, f"rule {uid} has no active alert instance: nothing to deliver"
    live = [i for i in insts if i["state"] == "Alerting"]
    if not live:
        return False, "the alert is Pending: wait for its pending period (Wait button), then check again"
    got = {r for i in live for r in i["delivery"]["receivers"]}
    if receiver not in got:
        return False, f"the alert is Alerting but not delivered to {receiver}: {live[0]['delivery']['detail']}"
    return True, ""


# ── 1. datasource connection ────────────────────────────────────────────────

def _g1():
    g = base_grafana()
    g["datasources"][0].update(url="http://prometheus:9091", access="direct")
    g["dashboards"] = [dash_node(), dash_api()]
    g["alert_rules"] = [rule("rule-high-error", "HighErrorRate", ERR_EXPR)]
    return {"grafana": g}


def g1_test(state):
    ds = state["mon"]["grafana"]["datasources"][0]
    ok, msg = G.ds_test(state["mon"], ds)
    return (True, "") if ok else (False, f"Save & test fails: {msg}")


def g1_panels(state):
    ok, why = g1_test(state)
    if not ok:
        return False, why
    for uid in ("node-overview", "api-slo"):
        ok, why = _panels_ok(state, uid)
        if not ok:
            return False, why
    return True, ""


def g1_rule(state):
    ok, why = g1_panels(state)
    if not ok:
        return False, why
    rv, _ = _rule_view(state, "rule-high-error")
    if rv["health"] == "error":
        return False, f"HighErrorRate still errors: {rv['error']}"
    if rv["state"] not in ("Pending", "Alerting"):
        return False, f"HighErrorRate evaluates but is {rv['state']}: it should see the live 12% error ratio"
    return True, ""


def g1_identity(state):
    dss = state["mon"]["grafana"]["datasources"]
    ds = next((d for d in dss if d["uid"] == "prom-main"), None)
    if ds is None or ds.get("name") != "Prometheus" or not ds.get("isDefault") or ds.get("type") != "prometheus":
        return False, "dashboards and alert rules reference datasource uid prom-main: keep its uid, name, type and default flag (edit it, do not recreate it)"
    return True, ""


reg("graf-datasource-connection", "Every dashboard says No data",
    "After a network change every Grafana panel is empty and the HighErrorRate alert rule is erroring. The Prometheus datasource "
    "'Save & test' fails. Repair the datasource in place (dashboards and rules reference its uid), and prove the panels and the alert rule work.",
    lambda s: s.__setitem__("mon", mon_for(**_g1())),
    [("test", "The Prometheus datasource test succeeds", "Read the test error. Two settings are wrong: the URL's port and how Grafana reaches it (server vs browser).", g1_test),
     ("panels", "Every panel on both dashboards shows data", "Check each dashboard after saving the datasource.", g1_panels),
     ("rule", "HighErrorRate evaluates and sees the live incident", "The rule uses the default datasource: once it works the 12% error ratio exceeds the 5% threshold.", g1_rule)],
    [g1_identity], [])


# ── 2. rate interval and scrape interval ────────────────────────────────────

def _g2():
    g = base_grafana()
    g["datasources"][0]["jsonData"]["timeInterval"] = "15s"
    api = dash_api()
    api["panels"][0]["expr"] = 'sum(rate(http_requests_total{job="api"}[1m]))'
    g["dashboards"] = [api, dash_node()]
    prom = PROM_OK.replace("scrape_interval: 30s", "scrape_interval: 1m").replace("evaluation_interval: 30s", "evaluation_interval: 1m")
    return {"grafana": g, "files": {PROM_YML: prom, ALERTS_YML: EMPTY_ALERTS}}


def g2_interval(state):
    ds = state["mon"]["grafana"]["datasources"][0]
    want = W.dur(state["mon"]["running"]["prom"]["global"].get("scrape_interval"))
    got = G.scrape_interval_of(ds)
    return (True, "") if got == want else (False, f"the datasource Scrape interval is {int(got)}s but Prometheus scrapes every {int(want)}s: $__rate_interval is derived from it")


def g2_window(state):
    st = panel_status(state, "api-slo", 1)
    if st["status"] == "ok":
        return True, ""
    return False, "the Request rate panel shows no data: its range window holds fewer than two samples at the real scrape interval"


def g2_all(state):
    for p in (g2_interval, g2_window):
        ok, why = p(state)
        if not ok:
            return False, why
    for uid in ("api-slo", "node-overview"):
        ok, why = _panels_ok(state, uid)
        if not ok:
            return False, why
    return True, ""


def g2_keep(state):
    dash = next(d for d in state["mon"]["grafana"]["dashboards"] if d["uid"] == "api-slo")
    if len(dash["panels"]) != 3:
        return False, "the API dashboard must keep its three panels"
    return True, ""


reg("graf-rate-interval-gaps", "Rate panels show gaps and No data",
    "Every rate()-based panel is empty or full of gaps since Prometheus moved to a one-minute scrape interval. Work out why "
    "$__rate_interval and one panel's hard-coded window both fail, fix them where the cause is, and bring every panel back.",
    lambda s: s.__setitem__("mon", mon_for(**_g2())),
    [("interval", "The datasource scrape interval matches Prometheus", "Grafana sizes $__rate_interval from the datasource's Scrape interval (jsonData.timeInterval).", g2_interval),
     ("window", "The Request rate panel returns data", "One panel hard-codes a short window instead of using $__rate_interval.", g2_window),
     ("all", "All panels on the API and node dashboards show data", "Check both dashboards.", g2_all)],
    [g2_keep], [])


# ── 3. multi-value variable ─────────────────────────────────────────────────

def _g3():
    g = base_grafana()
    node = dash_node()
    node["templating"] = [{"name": "instance", "type": "query", "label": "Instance", "query": "label_values(node_cpu_seconds_total, host)",
                           "current": ["All"], "multi": True, "includeAll": True}]
    for p in node["panels"]:
        p["expr"] = p["expr"].replace('instance=~"$instance"', 'instance="$instance"')
    g["dashboards"] = [node]
    return {"grafana": g}


def _var_options(state):
    x = ev(state)
    return x["g"]["dashboards"]["node-overview"]["variables"]["instance"]["options"]


def g3_var(state):
    opts = _var_options(state)
    if opts != ["node-1:9100", "node-2:9100", "node-3:9100"]:
        return False, f"the instance variable offers {opts or 'no options'}: its query must return the instance label values"
    return True, ""


def g3_panels(state):
    ok, why = g3_var(state)
    if not ok:
        return False, why
    panels = _with_selection(state, ["All"])  # judged with All selected, whatever the learner happens to have picked
    for pid, p in panels.items():
        if p["status"] != "ok":
            return False, f"with All selected, panel {pid} shows {p['status'].replace('_', ' ')}: {p.get('error') or 'its matcher cannot match a multi-value selection'}"
    if panels["1"]["series"] != 3:
        return False, "with All selected the CPU panel should draw three series"
    return True, ""


def _with_selection(state, value):
    mon = copy.deepcopy(state["mon"])
    var = mon["grafana"]["dashboards"][0]["templating"][0]
    var["current"] = value
    d = W.derive(mon, False)
    return G.derive_grafana(mon, d, False)["dashboards"]["node-overview"]["panels"]


def g3_single(state):
    ok, why = g3_panels(state)
    if not ok:
        return False, why
    panels = _with_selection(state, ["node-2:9100"])
    if panels["1"]["status"] != "ok" or panels["1"]["series"] != 1:
        return False, "selecting only node-2:9100 should leave exactly one series on the CPU panel"
    return True, ""


def g3_flags(state):
    var = state["mon"]["grafana"]["dashboards"][0]["templating"][0]
    if not (var.get("multi") and var.get("includeAll")):
        return False, "keep Multi-value and Include All on the variable: operators need them"
    return True, ""


reg("graf-variable-multi-all", "The Instance picker is empty",
    "The node dashboard's Instance picker lists nothing and every panel says No data, even with All selected. Fix the variable "
    "query and the way the panels use the variable so All shows every node and a single pick shows one.",
    lambda s: s.__setitem__("mon", mon_for(**_g3())),
    [("var", "The Instance variable lists the three nodes", "Which label identifies a scrape target? Look at the labels in the Explore results.", g3_var),
     ("panels", "With All selected every panel shows data and CPU draws three series", "With a multi-value variable Grafana substitutes (a|b|c): which matcher operator understands that?", g3_panels),
     ("single", "Picking one node narrows the CPU panel to one series", "Use the variable selector with a single value after fixing the panels.", g3_single)],
    [g3_flags], [])


# ── 4. stat panel: query, unit, thresholds ─────────────────────────────────

def _g4():
    g = base_grafana()
    g["dashboards"] = [{"uid": "slo-overview", "title": "SLO overview", "folder": "Applications", "tags": ["slo"], "templating": [],
                        "panels": [{"id": 1, "title": "Availability", "type": "stat", "datasource": "prom-main", "unit": "percent",
                                    "expr": 'avg(slo_availability_ratio{job="api-server"})',
                                    "base_color": "red", "thresholds": [{"value": 99.9, "color": "green"}]}]}]

    def ls(ls_):
        for k in ("api-1:8080", "api-2:8080"):
            ls_[k]["params"]["slo"] = 0.9993
    return {"grafana": g, "listeners": ls}


def g4_data(state):
    st = panel_status(state, "slo-overview", 1)
    return (True, "") if st["status"] == "ok" else (False, f"the Availability panel shows {st['status'].replace('_', ' ')}: no series matches its selector")


def g4_unit(state):
    ok, why = g4_data(state)
    if not ok:
        return False, why
    st = panel_status(state, "slo-overview", 1)
    if st["display"] != "99.93%":
        return False, f"the panel reads {st['display']}: the value is a 0-1 ratio and the unit must scale it to 99.93%"
    return True, ""


def g4_color(state):
    ok, why = g4_unit(state)
    if not ok:
        return False, why
    st = panel_status(state, "slo-overview", 1)
    if st["color"] != "green":
        return False, f"the panel is {st['color']} although 99.93% meets the 99.9% objective: the threshold is on another scale"
    return True, ""


def g4_still_alarms(state):
    panel = state["mon"]["grafana"]["dashboards"][0]["panels"][0]
    if "slo_availability_ratio" not in str(panel.get("expr")):
        return False, "the panel must keep reading slo_availability_ratio, not a constant"

    def below(w):
        for k in ("api-1:8080", "api-2:8080"):
            w["listeners"][k]["params"]["slo"] = 0.99
    mon = copy.deepcopy(state["mon"])
    below(mon["world"])
    d = W.derive(mon, False)
    st = G.derive_grafana(mon, d, False)["dashboards"]["slo-overview"]["panels"]["1"]
    if st.get("color") == "green":
        return False, "at 99% availability the panel must not be green: keep a threshold that alarms when the objective is missed"
    return True, ""


reg("graf-stat-unit-threshold", "The SLO tile is red and reads 1%",
    "The Availability tile on the SLO dashboard is empty. Once it had data it read '1%' and was red, though availability is 99.93% "
    "and the objective is 99.9%. Fix the query, the unit and the thresholds, and keep the tile able to turn red when the objective is missed.",
    lambda s: s.__setitem__("mon", mon_for(**_g4())),
    [("data", "The Availability tile shows data", "The job label in the selector is not the scrape job's name.", g4_data),
     ("unit", "It reads 99.93%", "The metric is a 0-1 ratio: Grafana has a unit that multiplies by 100.", g4_unit),
     ("color", "It is green at 99.93%", "Threshold steps are in the unit of the raw value (before unit scaling).", g4_color)],
    [g4_still_alarms], [])


# ── 5. Grafana-managed alert rule ───────────────────────────────────────────

def _g5():
    g = base_grafana()
    g["alert_rules"] = [rule("rule-high-error", "HighErrorRate", ERR_EXPR, datasource="prom-legacy", threshold={"type": "gt", "value": 5}, **{"for": "3h"})]
    return {"grafana": g}


def g5_ds(state):
    rv, _ = _rule_view(state, "rule-high-error")
    if rv["health"] == "error":
        return False, f"the rule errors: {rv['error']}"
    return True, ""


def g5_cond(state):
    ok, why = g5_ds(state)
    if not ok:
        return False, why
    rv, _ = _rule_view(state, "rule-high-error")
    if not rv["instances"]:
        return False, "the rule evaluates but its condition is false while api fails ~12% of requests: compare the threshold's scale with the ratio the query returns"
    return True, ""


def g5_for(state):
    r = next(x for x in state["mon"]["grafana"]["alert_rules"] if x["uid"] == "rule-high-error")
    if W.dur(r.get("for")) > 900:
        return False, f"the pending period is {r.get('for')}: an incident would run that long before anyone is paged"
    return True, ""


def g5_page(state):
    for p in (g5_ds, g5_cond, g5_for):
        ok, why = p(state)
        if not ok:
            return False, why
    return _delivered(state, "rule-high-error", "oncall-pager")


def g5_quiet(state):
    mon = copy.deepcopy(state["mon"])
    for k in ("api-1:8080", "api-2:8080"):
        mon["world"]["listeners"][k]["params"]["err_ratio"] = 0.004
    d = W.derive(mon, False)
    rv = G.derive_grafana(mon, d, False)["rules"]["rule-high-error"]
    if rv["instances"]:
        return False, "the rule fires at a healthy 0.4% error ratio: the threshold is too low"
    return True, ""


reg("graf-alert-rule-threshold", "The 12% error rate paged nobody",
    "The HighErrorRate rule in Grafana is in an error state, and the 12% error ratio of the last 25 minutes never paged anyone. "
    "Find every reason in the rule, repair it without making it fire when the service is healthy, and see the page reach the pager.",
    lambda s: s.__setitem__("mon", mon_for(**_g5())),
    [("datasource", "The rule evaluates without error", "The rule's datasource uid no longer exists: list the datasources.", g5_ds),
     ("condition", "The condition is true for the live incident", "The query returns a 0-1 ratio.", g5_cond),
     ("pending", "The pending period is at most 15 minutes", "Edit `for` in the rule.", g5_for),
     ("page", "The alert is Alerting and delivered to oncall-pager", "Save the rule, then Wait for the pending period.", g5_page)],
    [g5_quiet], [])


# ── 6. contact point delivery ───────────────────────────────────────────────

def _g6():
    g = base_grafana()
    g["alert_rules"] = [rule("rule-high-error", "HighErrorRate", ERR_EXPR, **{"for": "5m"}),
                        rule("rule-cpu", "NodeHighCPU", CPU_EXPR, threshold={"type": "gt", "value": 0.9}, labels={"severity": "warning", "team": "infra"})]
    for c in g["contact_points"]:
        if c["name"] == "oncall-pager":
            c["settings"] = {"url": "https://alerts.example.test/pagerduty/v2/enque", "httpMethod": "PUT"}
        if c["name"] == "team-slack":
            c["settings"]["recipient"] = "#prod-alert"
    return {"grafana": g}


def _cp_ok(state, name):
    cp = next((c for c in state["mon"]["grafana"]["contact_points"] if c["name"] == name), None)
    if cp is None:
        return False, f"contact point {name} is missing"
    ok, msg = G.cp_test(state["mon"], cp)
    return (True, "") if ok else (False, f"testing {name} fails: {msg}")


def g6_pager(state):
    return _cp_ok(state, "oncall-pager")


def g6_slack(state):
    return _cp_ok(state, "team-slack")


def g6_deliver(state):
    for p in (g6_pager, g6_slack):
        ok, why = p(state)
        if not ok:
            return False, why
    ok, why = _delivered(state, "rule-high-error", "oncall-pager")
    if not ok:
        return False, why
    return _delivered(state, "rule-cpu", "team-slack", instance="node-3:9100")


def g6_shape(state):
    cps = {c["name"]: c for c in state["mon"]["grafana"]["contact_points"]}
    if cps.get("oncall-pager", {}).get("type") != "webhook" or cps.get("team-slack", {}).get("type") != "slack":
        return False, "keep oncall-pager a webhook and team-slack a Slack contact point: fix their settings, do not swap their type"
    crit = [r["receiver"] for r in graf_route_for(state, {"severity": "critical"})]
    if crit != ["oncall-pager"]:
        return False, "criticals must still route to oncall-pager"
    return True, ""


reg("graf-contact-point-delivery", "Alerts fire but nothing arrives",
    "HighErrorRate and NodeHighCPU are Alerting in Grafana, but neither the pager nor Slack receives anything. The notification "
    "policy is correct: test each contact point, read its error, fix the settings, and confirm both alerts are delivered.",
    lambda s: s.__setitem__("mon", mon_for(**_g6())),
    [("pager", "oncall-pager's test notification succeeds", "A 404 means the path is wrong, a 405 means the HTTP method is not accepted there.", g6_pager),
     ("slack", "team-slack's test notification succeeds", "Slack answers channel_not_found when the recipient does not exist.", g6_slack),
     ("deliver", "Both live alerts are delivered to their contact points", "Read each alert instance's delivery after fixing the settings.", g6_deliver)],
    [g6_shape], [])


# ── 7. notification policy and mute timing ──────────────────────────────────

OVERNIGHT = {"name": "overnight", "time_intervals": [{"times": [{"start_time": "00:00", "end_time": "07:00"}, {"start_time": "22:00", "end_time": "24:00"}]}]}


def _g7():
    g = base_grafana()
    g["contact_points"].append({"name": "db-oncall", "type": "slack", "settings": {"url": "https://hooks.example.test/slack/T0LAB/B0LAB", "recipient": "#db-oncall"}})
    g["mute_timings"] = [copy.deepcopy(OVERNIGHT)]
    g["policy"] = {"receiver": "email-default", "group_by": ["alertname"], "routes": [
        {"object_matchers": [["Team", "=", "db"]], "receiver": "db-oncall", "routes": []},
        {"object_matchers": [["severity", "=", "critical"]], "receiver": "oncall-pager", "mute_time_intervals": ["overnight"], "routes": []},
        {"object_matchers": [["severity", "=", "warning"]], "receiver": "team-slack", "routes": []}]}
    g["alert_rules"] = [rule("rule-high-error", "HighErrorRate", ERR_EXPR, **{"for": "5m"}),
                        rule("rule-cpu", "NodeHighCPU", CPU_EXPR, threshold={"type": "gt", "value": 0.9}, labels={"severity": "warning", "team": "infra"})]
    return {"grafana": g, "clock": W.EPOCH0 - (8 * 3600 + 27 * 60)}  # Tuesday 02:15 UTC


def g7_crit(state):
    got = graf_route_for(state, {"severity": "critical", "team": "api", "alertname": "HighErrorRate"})
    if len(got) != 1 or got[0]["receiver"] != "oncall-pager":
        return False, f"a critical alert routes to {[r['receiver'] for r in got]}, expected oncall-pager"
    if got[0]["muted_by"]:
        return False, f"it is muted right now by '{got[0]['muted_by'][0]}': criticals must page at any hour"
    return True, ""


def g7_team(state):
    got = graf_route_for(state, {"team": "db", "severity": "warning", "alertname": "PostgresSlow"})
    if [r["receiver"] for r in got] != ["db-oncall"]:
        return False, f"an alert with team=db routes to {[r['receiver'] for r in got]}, expected db-oncall: label names are case-sensitive"
    return True, ""


def g7_deliver(state):
    for p in (g7_crit, g7_team):
        ok, why = p(state)
        if not ok:
            return False, why
    ok, why = _delivered(state, "rule-high-error", "oncall-pager")
    if not ok:
        return False, why
    got = graf_route_for(state, {"severity": "warning", "team": "infra", "alertname": "NodeHighCPU"})
    if not got or not got[0]["muted_by"]:
        return False, "warnings must still be muted overnight (the mute timing belongs on the warning route)"
    return True, ""


def g7_timing(state):
    t = next((x for x in state["mon"]["grafana"].get("mute_timings") or [] if x["name"] == "overnight"), None)
    if t is None or t["time_intervals"] != OVERNIGHT["time_intervals"]:
        return False, "the 'overnight' mute timing must keep its name and its 22:00-07:00 intervals"
    return True, ""


reg("graf-policy-mute-timing", "Criticals are swallowed overnight",
    "It is 02:15 and HighErrorRate is Alerting, but the pager is silent. Warnings are meant to be muted from 22:00 to 07:00; "
    "criticals must always page. Database alerts should go to the db-oncall channel but do not. Repair the policy tree and keep the mute timing's definition.",
    lambda s: s.__setitem__("mon", mon_for(**_g7())),
    [("critical", "A critical alert routes to oncall-pager and is not muted now", "Look at which route carries the mute timing.", g7_crit),
     ("team", "team=db alerts route to db-oncall", "The matcher label is spelled differently from the alerts' label.", g7_team),
     ("deliver", "HighErrorRate is delivered, and warnings stay muted overnight", "Move the mute timing to the warning route, do not delete it.", g7_deliver)],
    [g7_timing], ["The clock starts at Tuesday 02:15 UTC: mute timings are evaluated in UTC."])


# ── 8. no-data state hides an outage ────────────────────────────────────────

def _g8():
    g = base_grafana()
    g["alert_rules"] = [rule("rule-node2-load", "Node2HighLoad", 'node_load1{instance="node-2:9100"}', threshold={"type": "gt", "value": 4},
                             no_data_state="OK", labels={"severity": "critical", "team": "infra"})]
    return {"grafana": g, "listeners": lambda ls: ls.pop("node-2:9100", None)}


def g8_setting(state):
    r = state["mon"]["grafana"]["alert_rules"][0]
    if r.get("no_data_state") == "OK":
        return False, "no_data_state is OK: when node-2's exporter stops, the query returns nothing and the rule reports Normal"
    return True, ""


def g8_state(state):
    ok, why = g8_setting(state)
    if not ok:
        return False, why
    rv, _ = _rule_view(state, "rule-node2-load")
    if rv["state"] not in ("Pending", "Alerting"):
        return False, f"the rule is {rv['state']}: when there is no data it should alert, not wait for someone to notice"
    return True, ""


def g8_page(state):
    ok, why = g8_state(state)
    if not ok:
        return False, why
    return _delivered(state, "rule-node2-load", "oncall-pager")


def g8_rule_intact(state):
    r = state["mon"]["grafana"]["alert_rules"][0]
    if r["expr"].replace(" ", "") != 'node_load1{instance="node-2:9100"}' or r["threshold"] != {"type": "gt", "value": 4}:
        return False, "keep the rule's query and threshold: only its no-data handling is wrong"
    return True, ""


reg("graf-nodata-hides-outage", "The dead exporter never alerts",
    "node-2's exporter has been dead for 25 minutes. The load alert for node-2 is green. A dashboard shows the gap, but nothing paged. "
    "Fix how the alert rule treats a missing series, without changing what it measures, and see the page go out.",
    lambda s: s.__setitem__("mon", mon_for(**_g8())),
    [("setting", "The rule no longer treats No data as healthy", "Open the rule's JSON model: the state used when the query returns no data.", g8_setting),
     ("state", "The rule is Pending or Alerting for the missing series", "Save the rule and read its state.", g8_state),
     ("page", "The alert is Alerting and delivered to oncall-pager", "Wait for the pending period, then read the delivery.", g8_page)],
    [g8_rule_intact], ["The NoData state is modelled as: no state alert instance, and `Alerting` makes the rule itself alert. The DatasourceNoData alert is not modelled."])


# ── 9. chained variables ────────────────────────────────────────────────────

PROM_G9 = PROM_OK.replace("""        labels: {env: prod}

  - job_name: api""", """        labels: {env: prod}
      - targets: ['node-s1:9100']
        labels: {env: staging}

  - job_name: api""")


def _g9():
    g = base_grafana()
    g["dashboards"] = [{"uid": "service-overview", "title": "Service overview", "folder": "Applications", "tags": ["svc"],
                        "templating": [
                            {"name": "env", "type": "query", "label": "Environment", "query": "label_values(up, env)", "current": "prod"},
                            {"name": "job", "type": "query", "label": "Job", "query": 'label_values(up{env="$env"}, job)', "current": "api"},
                            {"name": "instance", "type": "query", "label": "Instance", "query": 'label_values(up{env="$environment",job="$jobs"}, instance)',
                             "current": ["All"], "multi": True, "includeAll": True}],
                        "panels": [
                            {"id": 1, "title": "Targets up", "type": "stat", "datasource": "prom-main", "unit": "short",
                             "expr": 'sum(up{env="$env",job="$job",instance=~"$instance"})'},
                            {"id": 2, "title": "Scrape samples", "type": "timeseries", "datasource": "prom-main", "unit": "short",
                             "expr": 'scrape_samples_scraped{env="$env",job="$job",instance=~"$instance"}'}]}]
    return {"grafana": g, "files": {PROM_YML: PROM_G9, ALERTS_YML: EMPTY_ALERTS}}


def _opts(state, selection, name="instance"):
    mon = copy.deepcopy(state["mon"])
    dash = mon["grafana"]["dashboards"][0]
    for v in dash["templating"]:
        if v["name"] in selection:
            v["current"] = selection[v["name"]]
    d = W.derive(mon, False)
    return G.derive_grafana(mon, d, False)["dashboards"]["service-overview"]


def g9_chain(state):
    got = _opts(state, {})["variables"]["instance"]["options"]
    if got != ["api-1:8080", "api-2:8080"]:
        return False, f"with env=prod and job=api the Instance variable offers {got or 'nothing'}, expected the two api instances: its query must reference the variables by their real names"
    return True, ""


def g9_scope(state):
    ok, why = g9_chain(state)
    if not ok:
        return False, why
    got = _opts(state, {"env": "staging", "job": "node"})["variables"]["instance"]["options"]
    if got != ["node-s1:9100"]:
        return False, f"with env=staging and job=node the Instance variable offers {got or 'nothing'}, expected node-s1:9100"
    return True, ""


def g9_panels(state):
    ok, why = g9_scope(state)
    if not ok:
        return False, why
    dv = _opts(state, {"env": "prod", "job": "api", "instance": ["All"]})
    for pid, p in dv["panels"].items():
        if p["status"] != "ok":
            return False, f"panel {pid} shows {p['status'].replace('_', ' ')}"
    if dv["panels"]["1"].get("value") != 2:
        return False, "Targets up should read 2 for the prod api job"
    return True, ""


def g9_dynamic(state):
    dash = state["mon"]["grafana"]["dashboards"][0]
    for v in dash["templating"]:
        if v.get("type") != "query" or "label_values" not in str(v.get("query")):
            return False, f"variable {v['name']} must stay a query variable (a hard-coded list would not follow the chain)"
    return True, ""


reg("graf-chained-variables", "Environment, job and instance pickers do not chain",
    "On the Service overview dashboard the Instance picker stays empty and both panels say No data. The pickers should narrow each "
    "other: environment, then job, then instance. Repair the chain so it follows the selection for any environment.",
    lambda s: s.__setitem__("mon", mon_for(**_g9())),
    [("chain", "env=prod, job=api offers the two api instances", "A query variable refers to another by the name it was given.", g9_chain),
     ("scope", "env=staging, job=node offers node-s1", "Check the chain reacts to a different selection.", g9_scope),
     ("panels", "Both panels show data and Targets up reads 2", "Reload the dashboard after saving.", g9_panels)],
    [g9_dynamic], [])


# ── 10. alert pipeline, end to end ──────────────────────────────────────────

def _g10():
    g = base_grafana()
    for c in g["contact_points"]:
        if c["name"] == "oncall-pager":
            c.clear()
            c.update({"name": "oncall-pager", "type": "pagerduty", "settings": {"integrationKey": "lab-pd-key-ops-001"}})
    g["alert_rules"] = [rule("rule-high-error", "HighErrorRate", ERR_EXPR, labels={"Severity": "critical", "team": "api"})]
    return {"grafana": g}


def _live_labels(state):
    rv, _ = _rule_view(state, "rule-high-error")
    return rv["instances"][0]["labels"] if rv and rv["instances"] else {"alertname": "HighErrorRate", "severity": "critical"}


def g10_route(state):
    got = [r["receiver"] for r in graf_route_for(state, _live_labels(state))]
    if got != ["oncall-pager"]:
        return False, f"the alert routes to {got}: the policy matches severity=critical, compare it with the labels on the alert instance"
    return True, ""


def g10_cp(state):
    cp = next((c for c in state["mon"]["grafana"]["contact_points"] if c["name"] == "oncall-pager"), None)
    if cp is None:
        return False, "contact point oncall-pager is missing"
    ok, msg = G.cp_test(state["mon"], cp)
    return (True, "") if ok else (False, f"testing oncall-pager fails: {msg}")


def g10_e2e(state):
    for p in (g10_route, g10_cp):
        ok, why = p(state)
        if not ok:
            return False, why
    return _delivered(state, "rule-high-error", "oncall-pager")


def g10_policy(state):
    crit = [r["receiver"] for r in graf_route_for(state, {"severity": "critical"})]
    if crit != ["oncall-pager"]:
        return False, "the policy must keep routing severity=critical to oncall-pager (fix the alert's labels, not the policy's intent)"
    cp = next((c for c in state["mon"]["grafana"]["contact_points"] if c["name"] == "oncall-pager"), {})
    if cp.get("type") != "pagerduty":
        return False, "oncall-pager must stay a PagerDuty contact point"
    return True, ""


reg("graf-alert-pipeline", "A firing alert that reaches the wrong inbox",
    "HighErrorRate is Alerting in Grafana, but the on-call engineer never got paged: a mail arrived in the shared mailbox instead. "
    "Trace the alert through the policy tree to its contact point and repair every hop, without changing what the policy is meant to do.",
    lambda s: s.__setitem__("mon", mon_for(**_g10())),
    [("route", "The alert's labels route it to oncall-pager", "Compare the alert instance's label names with the policy's matcher, character by character.", g10_route),
     ("contact", "oncall-pager's test notification succeeds", "A PagerDuty integration rejects an unknown routing key.", g10_cp),
     ("e2e", "HighErrorRate is Alerting and delivered to oncall-pager", "Wait for the pending period after saving.", g10_e2e)],
    [g10_policy], [])

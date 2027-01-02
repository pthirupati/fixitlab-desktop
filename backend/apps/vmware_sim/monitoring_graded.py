"""Engine glue for graded monitoring labs: state view, actions and the shortcut refusals.

`monitoring_engine` delegates here when a session was created by a registered lab (`state["graded"]`). The browser gets
two views of the same truth: the legacy `grafana` / `prometheus` blocks (so the existing Grafana and Prometheus pages keep
working, now showing DERIVED data) and `mon_view`, the data behind the Lab workbench (config files, reload status, alerts
with delivery, silences, Grafana objects and what each evaluates to).
"""

from __future__ import annotations

import copy
import json
from urllib.parse import parse_qs, urlparse

from . import graded_labs
from . import monitoring_grafana as G
from . import monitoring_promql as pq
from . import monitoring_world as W
from . import monitoring_views as V
from .monitoring_labs import LABS
from .monitoring_v2_facades import seed_v2

# Legacy one-click training tools: each used to clear a fault flag or fake a result without the work.
SHORTCUTS = {"mark_fix_applied", "reload_config", "toggle_alert_rule", "add_scrape_target", "delete_scrape_target",
             "add_alert_rule", "add_recording_rule", "add_datasource", "update_panel", "add_panel", "remove_panel",
             "reorder_panels", "add_dashboard", "create_grafana_alert_rule", "create_contact_point", "blackbox_probe",
             "pushgateway_push", "create_playlist", "create_snapshot", "create_library_panel", "create_folder",
             "create_grafana_user", "create_grafana_team", "create_service_account"}
REFUSAL = (graded_labs.GRADED_REFUSAL + " Edit the configuration files and Grafana objects in the Lab workbench, then reload, "
           "exactly as you would on the servers.")


def _signature(mon: dict) -> str:
    return json.dumps([mon.get("alerts_since"), mon.get("galerts_since")], sort_keys=True)


def refresh(entry: dict) -> bool:
    """Record first-seen times of alerts at the current clock. Returns True when the stored state changed."""
    mon = entry["state"]["mon"]
    before = _signature(mon)
    d = W.derive(mon, True)
    G.derive_grafana(mon, d, True)
    return _signature(mon) != before


def _alert_state_for_rule(d: dict, name: str) -> str:
    states = {a["state"] for a in d["alerts"] if a["rule"] == name}
    return "firing" if "firing" in states else ("pending" if "pending" in states else "inactive")


def view(entry: dict) -> dict:
    """The complete response for a graded session (the persisted state is not modified)."""
    st = entry["state"]
    slug = entry.get("scenario_slug") or st.get("lab_slug") or ""
    mon = copy.deepcopy(st["mon"])
    d = W.derive(mon, False)
    g = G.derive_grafana(mon, d, False)
    graf, now = mon["grafana"], mon["clock"]
    rstat = d["rule_status"]

    targets = [{**t, "last_scrape": W.iso(now), "instance": t["instance"]} for t in d["targets"]]
    rec = [{"group": r["group"], "name": r["name"], "expr": r["expr"], "interval": f"{int(r['interval'] or 30)}s",
            "health": rstat.get((r["file"], r["name"]), {}).get("health", "ok"),
            "last_error": rstat.get((r["file"], r["name"]), {}).get("error", "")} for r in mon["running"]["rules"] if r["kind"] == "record"]
    arules = [{"group": r["group"], "name": r["name"], "expr": r["expr"], "for": r["for"], "labels": r["labels"],
               "annotations": r["annotations"], "state": _alert_state_for_rule(d, r["name"]),
               "health": rstat.get((r["file"], r["name"]), {}).get("health", "ok"),
               "last_error": rstat.get((r["file"], r["name"]), {}).get("error", "")} for r in mon["running"]["rules"] if r["kind"] == "alert"]
    am = mon["running_am"]
    sils = [{**s, "starts_at": W.iso(s["starts_at"]), "ends_at": W.iso(s["ends_at"]),
             "state": ("expired" if s["state"] == "expired" or s["ends_at"] <= now else ("pending" if s["starts_at"] > now else "active"))}
            for s in mon["silences"]]
    seeds = seed_v2()
    ds_ok = {x["uid"]: x for x in g["datasources"]}
    dashboards = []
    for dash in graf["dashboards"]:
        dv = g["dashboards"][dash["uid"]]
        dashboards.append({**dash, "panels": [{**G.effective_panel(graf, p), "datasource": p.get("datasource") if isinstance(p.get("datasource"), str) else (p.get("datasource") or {}).get("uid", ""),
                                               "gridPos": p.get("gridPos", {"w": 12, "h": 8}), "eval": dv["panels"].get(str(p.get("id")))}
                                              for p in dash.get("panels") or []],
                           "templating": [{**v, "options": dv["variables"][v["name"]]["options"],
                                           "current": (dv["variables"][v["name"]]["selected"][0] if dv["variables"][v["name"]]["selected"] and not v.get("multi") else v.get("current"))}
                                          for v in dash.get("templating") or []],
                           "variable_detail": dv["variables"]})
    g_rules = []
    for r in graf["alert_rules"]:
        rv = g["rules"][r["uid"]]
        g_rules.append({**r, "condition": f"{r.get('expr')}  {'>' if (r.get('threshold') or {}).get('type', 'gt') == 'gt' else '<'}  {(r.get('threshold') or {}).get('value')}",
                        "severity": (r.get("labels") or {}).get("severity", ""), "state": rv["state"], "health": rv["health"], "error": rv["error"],
                        "instances": rv["instances"], "contact_point": next((i["delivery"]["receivers"][0] for i in rv["instances"] if i.get("delivery", {}).get("receivers")), "")})
    cps = [{**c, "configured": g["contact_points"][c["name"]][0], "address": json.dumps(c.get("settings") or {}), "health": g["contact_points"][c["name"]][1]}
           for c in graf["contact_points"]]
    head = d["head_series"]
    summary = {
        "datasources_total": len(graf["datasources"]), "datasources_failing": sum(1 for x in g["datasources"] if not x["ok"]),
        "dashboards_total": len(graf["dashboards"]), "alert_rules_total": len(graf["alert_rules"]),
        "alerts_firing": sum(1 for r in g_rules if r["state"] == "Alerting"),
        "targets_total": len(targets), "targets_down": sum(1 for t in targets if t["health"] == "down"),
        "recording_rules_total": len(rec), "alerting_rules_total": len(arules),
        "alerting_rules_firing": sum(1 for r in arules if r["state"] == "firing"),
        "alerting_rules_pending": sum(1 for r in arules if r["state"] == "pending"),
        "head_series": head, "high_cardinality": False, "fix_applied": False, "fault_summary": "",
        "silences_active": sum(1 for s in sils if s["state"] == "active"),
    }
    files = [{"path": p, "text": t, "kind": "grafana" if p.startswith(G.PROVISIONING_DIR) else "alertmanager" if p == "/etc/alertmanager/alertmanager.yml" else ("prometheus" if p.endswith("prometheus.yml") else "rules")}
             for p, t in sorted(mon["files"].items(), key=lambda kv: (0 if kv[0].endswith("prometheus.yml") else 1 if "rules" in kv[0] else 2, kv[0]))]
    wb = {
        "clock": W.clock_str(now), "clock_epoch": now, "files": files, "reload": mon["reload"],
        "targets": targets, "dropped": d["dropped"],
        "rules": [{"file": r["file"], "group": r["group"], "name": r["name"], "kind": r["kind"], "expr": r["expr"], "for": r["for"],
                   **rstat.get((r["file"], r["name"]), {"health": "ok", "samples": 0, "error": ""})} for r in mon["running"]["rules"]],
        "alerts": [{"rule": a["rule"], "state": a["state"], "labels": a["labels"], "annotations": a["annotations"], "value": a["value"],
                    "active_since": W.iso(a["active_since"]), "delivery": a["delivery"]} for a in d["alerts"]],
        "silences": sils, "head_series": head, "sd_errors": d["sd_errors"], "remote_write": d["remote_write"],
        "notification_groups": d["notification_groups"],
        "receivers": [r.get("name") for r in am.get("receivers") or []],
        "grafana": {"datasources": graf["datasources"], "dashboards": graf["dashboards"], "alert_rules": graf["alert_rules"],
                    "contact_points": graf["contact_points"], "policy": graf["policy"], "mute_timings": graf.get("mute_timings") or [],
                    "library_panels": graf.get("library_panels") or [], "folders": graf.get("folders") or [], "teams": graf.get("teams") or [],
                    "users": graf.get("users") or [],
                    "eval": {"datasources": g["datasources"], "dashboards": g["dashboards"], "access": g["access"],
                             "rules": g["rules"], "contact_points": {k: {"ok": v[0], "message": v[1]} for k, v in g["contact_points"].items()}}},
    }
    lab = LABS.lab_block(st, slug)
    return {
        "session_id": entry["session_id"], "scenario_slug": slug, "graded": True,
        "lab": lab, "lab_limitations": LABS.labs[slug.lower()]["limitations"], "goal": st.get("goal"),
        "grafana": {"version": "10.4.2", "org": "FixitLab",
                    "datasources": [{**ds, "is_default": bool(ds.get("isDefault")), "status": "ok" if ds_ok[ds["uid"]]["ok"] else "error",
                                     "message": ds_ok[ds["uid"]]["message"]} for ds in graf["datasources"]],
                    "folders": [{"uid": f"f-{i}", "title": t} for i, t in enumerate(sorted({x.get("folder", "General") for x in graf["dashboards"]}))],
                    "dashboards": dashboards, "alert_rules": g_rules, "contact_points": cps,
                    "notification_policies": {"root": graf["policy"]}},
        "prometheus": {"version": "2.52.0", "scrape_interval": mon["running"]["prom"].get("global", {}).get("scrape_interval", "1m"),
                       "evaluation_interval": mon["running"]["prom"].get("global", {}).get("evaluation_interval", "1m"),
                       "targets": targets, "recording_rules": rec, "alerting_rules": arules,
                       "alertmanager": {"url": "http://alertmanager:9093", "route": am.get("route"), "receivers": [{"name": r.get("name"), "type": "configured", "configured": True} for r in am.get("receivers") or []],
                                        "silences": sils, "inhibit_rules": am.get("inhibit_rules") or [], "cluster_status": "Ready", "peers": 1,
                                        "config_yaml": mon["files"].get("/etc/alertmanager/alertmanager.yml", "")},
                       "remote_write": [{"url": r["url"], "name": r["name"], "health": "up" if r["ok"] else "down", "error": r["error"], "series_shipped": r["series_shipped"],
                                         "metric_names": r["metric_names"]} for r in d["remote_write"]],
                       "config_yaml": V.config_yaml(mon), "tsdb_status": V.tsdb(d), "rule_groups": V.rule_groups(mon, d),
                       "service_discovery": V.service_discovery(d), "runtime": V.runtime(mon, d), "federation": {"enabled": False, "match": []},
                       "tsdb": {"head_series": head, "wal_corruptions": 0, "retention": "15d"}},
        "broken": {"summary": (st.get("goal") or {}).get("objective", ""), "targets_down": [], "no_data_metrics": [], "high_cardinality_metric": None,
                   "panels_no_data": [], "alert_misrouted": False},
        "exporters": seeds["exporters"], "prom_runtime": seeds["prom_runtime"], "prom_flags": seeds["prom_flags"],
        "service_discovery": d["sd_errors"], "grafana_browse": seeds["grafana_browse"], "grafana_admin": seeds["grafana_admin"],
        "summary": summary, "mon_view": wb,
    }


def _query(mon: dict, expr: str) -> dict:
    d = W.derive(copy.deepcopy(mon), False)
    try:
        res = W.run_query(mon, d["full"], expr)
        return {"status": "success", "data": res}
    except pq.PromQLError as exc:
        return {"status": "error", "errorType": "bad_data", "error": str(exc), "data": {"resultType": "vector", "result": []}}


def prometheus_http(mon: dict, url_or_path: str) -> tuple[int, dict]:
    raw = (url_or_path or "").strip()
    if not raw:
        return 400, {"status": "error", "error": "empty URL", "data": None}
    parsed = urlparse(raw if "://" in raw else "http://prometheus:9090" + (raw if raw.startswith("/") else "/" + raw))
    path, qs = parsed.path.rstrip("/") or "/", parse_qs(parsed.query)
    d = W.derive(copy.deepcopy(mon), False)
    if path.endswith("/api/v1/query") or path.endswith("/api/v1/query_range"):
        res = _query(mon, (qs.get("query") or [""])[0])
        return (200 if res["status"] == "success" else 400), res
    if path.endswith("/api/v1/targets"):
        active = [{"labels": t["labels"], "scrapePool": t["job"], "scrapeUrl": t["scrape_url"], "health": t["health"],
                   "lastError": t["last_error"]} for t in d["targets"]]
        return 200, {"status": "success", "data": {"activeTargets": active, "droppedTargets": [{"discoveredLabels": x["labels"]} for x in d["dropped"]]}}
    if path.endswith("/api/v1/alerts"):
        return 200, {"status": "success", "data": {"alerts": [{"labels": a["labels"], "annotations": a["annotations"], "state": a["state"],
                                                                "value": str(a["value"])} for a in d["alerts"]]}}
    if path.endswith("/api/v1/rules"):
        return 200, {"status": "success", "data": {"groups": [{"name": r["group"], "file": r["file"], "rules": [{"name": r["name"], "query": r["expr"], "type": "recording" if r["kind"] == "record" else "alerting"}]}
                                                              for r in mon["running"]["rules"]]}}
    if path.endswith("/-/healthy") or path.endswith("/-/ready"):
        return 200, {"status": "success"}
    return 404, {"status": "error", "error": f"unknown path {path}", "data": None}


def apply(entry: dict, action: str, payload: dict) -> dict:
    """Run one action against a graded session. Mutates entry["state"]["mon"]; the caller saves when `changed` is true."""
    mon = entry["state"]["mon"]
    if action == "query":
        expr = payload.get("expr", "") or payload.get("query", "")
        return {"ok": True, "query": expr, "result": _query(mon, expr), "changed": False}
    if action in ("prometheus_http", "prom_http", "http_api"):
        status, body = prometheus_http(mon, payload.get("url") or payload.get("path") or "")
        return {"ok": status < 400, "status": status, "body": body, "changed": False}
    if action == "test_datasource":
        action, payload = "mon_graf_test_datasource", {"uid": payload.get("uid")}
    if action == "silence_alert":
        action = "mon_am_create_silence"
    if action in SHORTCUTS:
        return {"ok": False, "error": REFUSAL, "changed": False}
    for handler in (W.act, G.act):
        res = handler(mon, action, payload)
        if res is not None:
            res["changed"] = True
            refresh(entry)
            return res
    return {"ok": False, "error": f"unknown action: {action}", "changed": False}

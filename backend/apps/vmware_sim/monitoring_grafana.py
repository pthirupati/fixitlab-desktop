"""Grafana half of the graded monitoring world: datasources, dashboard variables and panels, alert rules, contact points,
notification policy and mute timings, all evaluated against the same Prometheus series store the Prometheus labs use.

Model limits (repeated in each lab's limitations): the query editor is a PromQL expression box (no query builder), a panel
shows the first series of its query, time ranges and refresh are fixed (6h window, 15s minimum step), contact points are
"delivered" to a catalogue of endpoints defined by the lab and nothing leaves the process, and dashboards/alert rules are
edited as the JSON model Grafana itself exposes, not through the form UI.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

import yaml

from . import monitoring_promql as pq
from . import monitoring_world as W

PANEL_TYPES = ("timeseries", "stat", "gauge", "table", "bargauge", "barchart", "piechart", "heatmap", "text")
CP_TYPES = ("webhook", "slack", "email", "pagerduty")


# ── datasources ─────────────────────────────────────────────────────────────

def resolve_ds(graf: dict, ref: Any) -> dict | None:
    if isinstance(ref, dict):
        ref = ref.get("uid") or ref.get("name")
    dss = graf.get("datasources") or []
    if not ref:
        return next((d for d in dss if d.get("isDefault")), None)
    return next((d for d in dss if d.get("uid") == ref), None) or next((d for d in dss if d.get("name") == ref), None)


def _loki_test(world: dict, ds: dict) -> tuple[bool, str]:
    """What 'Save & test' answers for a Loki datasource (the connection only: LogQL is not modelled)."""
    url = str(ds.get("url") or "")
    m = re.match(r"^(https?)://([^/:]+)(?::(\d+))?/?$", url)
    if not m:
        return False, f"Unable to connect with Loki: {url or '(empty)'} is not a base URL"
    scheme, host, port = m.group(1), m.group(2), m.group(3) or ("443" if m.group(1) == "https" else "80")
    if ds.get("access", "proxy") != "proxy":
        return False, f"Browser access mode: your browser cannot resolve {host}. Use Server (default) access."
    if host not in world["hosts"]:
        return False, f"Unable to connect with Loki: lookup {host}: no such host"
    if f"{host}:{port}" not in (world.get("loki_backends") or []):
        return False, f"Unable to connect with Loki: dial tcp {world['hosts'][host]}:{port}: connection refused"
    if scheme == "https":
        return False, "Unable to connect with Loki: server gave HTTP response to HTTPS client"
    tenants = (world.get("loki_tenants") or {}).get(f"{host}:{port}")
    if tenants:
        jd, sj = ds.get("jsonData") or {}, ds.get("secureJsonData") or {}
        headers = {str(jd.get(f"httpHeaderName{i}", "")).lower(): str(sj.get(f"httpHeaderValue{i}", ""))
                   for i in range(1, 6) if jd.get(f"httpHeaderName{i}")}
        if headers.get("x-scope-orgid") not in tenants:
            return False, "Unable to connect with Loki: 401 Unauthorized: no org id (send the X-Scope-OrgID header of this tenant)"
    return True, "Data source successfully connected."


def ds_test(mon: dict, ds: dict) -> tuple[bool, str]:
    """What 'Save & test' answers for a datasource."""
    world = mon["world"]
    if ds.get("type") == "loki":
        return _loki_test(world, ds)
    url = str(ds.get("url") or "")
    m = re.match(r"^(https?)://([^/:]+)(?::(\d+))?(/.*)?$", url)
    if not m:
        return False, f"Post \"{url}/api/v1/query\": unsupported protocol scheme"
    scheme, host, port, path = m.group(1), m.group(2), m.group(3) or ("443" if m.group(1) == "https" else "80"), m.group(4) or ""
    if ds.get("access", "proxy") != "proxy":
        return False, (f"Browser access mode: the request is sent from your browser, which cannot resolve {host}"
                       f" (net::ERR_NAME_NOT_RESOLVED). Use Server (default) access.")
    if host not in world["hosts"]:
        return False, f"Post \"{url}/api/v1/query\": dial tcp: lookup {host} on 127.0.0.11:53: no such host"
    if f"{host}:{port}" not in world["prom_backends"]:
        return False, f"Post \"{url}/api/v1/query\": dial tcp {world['hosts'][host]}:{port}: connect: connection refused"
    if scheme == "https":
        return False, f"Post \"{url}/api/v1/query\": http: server gave HTTP response to HTTPS client"
    if path not in ("", "/"):
        return False, f"Post \"{url}/api/v1/query\": 404 Not Found: Prometheus has no web.route-prefix {path}"
    tenants = world.get("prom_tenants")
    if tenants:
        jd = ds.get("jsonData") or {}
        sj = ds.get("secureJsonData") or {}
        headers = {str(jd.get(f"httpHeaderName{i}", "")).lower(): str(sj.get(f"httpHeaderValue{i}", "")) for i in range(1, 6) if jd.get(f"httpHeaderName{i}")}
        tenant = headers.get("x-scope-orgid")
        if tenant is None:
            return False, "Post \"%s/api/v1/query\": 401 Unauthorized: no org id (the gateway requires an X-Scope-OrgID header)" % url
        if tenant not in tenants:
            return False, f"Post \"{url}/api/v1/query\": 403 Forbidden: tenant {tenant or '(empty)'!r} is not provisioned on this gateway"
    want_user = world.get("prom_basic_user")
    if want_user:
        if not ds.get("basicAuth"):
            return False, f"Post \"{url}/api/v1/query\": 401 Unauthorized: basic authentication is required"
        if str(ds.get("basicAuthUser", "")) != want_user:
            return False, f"Post \"{url}/api/v1/query\": 401 Unauthorized: invalid username"
    return True, "Successfully queried the Prometheus API."


def ds_store(mon: dict, ds: dict | None, full_store: list[dict]) -> list[dict]:
    """The series a datasource can read: a backend marked empty (a staging Prometheus with nothing scraped) returns none."""
    m = re.match(r"^https?://([^/:]+)(?::(\d+))?", str((ds or {}).get("url") or ""))
    if m and f"{m.group(1)}:{m.group(2) or '80'}" in (mon["world"].get("empty_backends") or []):
        return []
    return full_store


def scrape_interval_of(ds: dict) -> float:
    return W.dur((ds.get("jsonData") or {}).get("timeInterval"), 15.0)


# ── variables and interpolation ─────────────────────────────────────────────

_LV = re.compile(r"^\s*label_values\(\s*(?:(.+?)\s*,\s*)?([a-zA-Z_]\w*)\s*\)\s*$", re.S)


def _interp_builtin(text: str, ds: dict | None) -> str:
    si = scrape_interval_of(ds or {})
    interval = max(15.0, si)
    rate_interval = max(interval + si, 4 * si)
    rep = {"__rate_interval": f"{int(rate_interval)}s", "__interval": f"{int(interval)}s", "__range": "6h"}
    return re.sub(r"\$\{?(__rate_interval|__interval|__range)\}?", lambda m: rep[m.group(1)], text)


def interpolate(text: str, selected: dict[str, Any], ds: dict | None) -> str:
    text = _interp_builtin(text, ds)

    def repl(m):
        name = m.group(1) or m.group(2) or m.group(3)
        if name not in selected:
            return m.group(0)
        return selected[name]
    return re.sub(r"\$\{(\w+)\}|\$(\w+)|\[\[(\w+)\]\]", repl, text)


def variable_options(mon: dict, graf: dict, var: dict, selected: dict, full_store: list[dict]) -> list[str]:
    if var.get("type") in ("custom", "interval"):
        opts = [s.strip() for s in str(var.get("query", "")).split(",") if s.strip()]
    elif var.get("type") in ("constant", "textbox"):
        opts = [str(var.get("query") or var.get("current") or "")] if (var.get("query") or var.get("current")) else []
    elif var.get("type") == "datasource":
        kind = str(var.get("query") or "prometheus")
        opts = [d["name"] for d in graf.get("datasources") or [] if d.get("type") == kind]
    else:
        ds = resolve_ds(graf, var.get("datasource"))
        if ds is None or not ds_test(mon, ds)[0]:
            return []
        full_store = ds_store(mon, ds, full_store)
        q = interpolate(str(var.get("query", "")), selected, ds)
        m = _LV.match(q)
        if not m:
            return []
        selector, label = m.group(1), m.group(2)
        try:
            rows = pq.evaluate(pq.parse(selector), pq.Context(W.make_fetch(full_store), mon["clock"])) if selector else None
        except pq.PromQLError:
            return []
        if rows is None:
            vals = {e["labels"].get(label) for e in full_store if label in e["labels"]}
        else:
            vals = {s["labels"].get(label) for s in (rows[1] if rows[0] == "vector" else []) if label in s["labels"]}
        opts = sorted(v for v in vals if v)
    rx = str(var.get("regex") or "").strip()
    if rx:
        body = rx[1:-1] if len(rx) >= 2 and rx[0] == "/" and rx.endswith("/") else rx
        try:
            opts = [o for o in opts if re.search(body, o)]
        except re.error:
            pass
    return opts


def resolve_variables(mon: dict, graf: dict, dash: dict, full_store: list[dict]) -> tuple[dict, dict]:
    """-> (selected interpolation strings by name, details by name {options, current, all})."""
    selected: dict[str, str] = {}
    detail: dict[str, dict] = {}
    for var in dash.get("templating") or []:
        name = var.get("name")
        opts = variable_options(mon, graf, var, selected, full_store)
        cur = var.get("current")
        cur_list = cur if isinstance(cur, list) else ([cur] if cur not in (None, "") else [])
        is_all = bool(var.get("includeAll")) and any(c in ("All", "$__all") for c in cur_list)
        if is_all:
            val = str(var.get("allValue")) if var.get("allValue") else ("(" + "|".join(re.escape(o) for o in opts) + ")" if opts else "")
            picked = list(opts)
        else:
            picked = [c for c in cur_list if c in opts] if opts else []
            if not picked and opts:
                picked = [opts[0]]
            if not var.get("multi"):
                picked = picked[:1]
            val = picked[0] if len(picked) == 1 else ("(" + "|".join(re.escape(o) for o in picked) + ")" if picked else "")
        selected[name] = val
        detail[name] = {"options": opts, "selected": picked, "all": is_all, "value": val}
    return selected, detail


# ── panels ──────────────────────────────────────────────────────────────────

def fmt_unit(v: float, unit: str) -> str:
    if v != v:
        return "NaN"
    if unit == "percent":
        return f"{v:.2f}%"
    if unit == "percentunit":
        return f"{v * 100:.2f}%"
    if unit == "bytes":
        for lim, suf in ((1e12, "TB"), (1e9, "GB"), (1e6, "MB"), (1e3, "kB")):
            if abs(v) >= lim:
                return f"{v / lim:.2f} {suf}"
        return f"{v:.0f} B"
    if unit == "s":
        return f"{v:.3f} s" if abs(v) < 60 else f"{v / 60:.1f} min"
    if unit == "ms":
        return f"{v:.1f} ms"
    if unit == "reqps":
        return f"{v:.2f} req/s"
    return f"{v:g}"


def threshold_color(v: float, panel: dict) -> str:
    color = panel.get("base_color", "green")
    for step in sorted(panel.get("thresholds") or [], key=lambda s: float(s.get("value", 0))):
        if v >= float(step.get("value", 0)):
            color = step.get("color", color)
    return color


def effective_panel(graf: dict, panel: dict) -> dict:
    """A panel that points at a library panel takes its model (query, unit, thresholds...) from it."""
    ref = panel.get("libraryPanel")
    if not ref:
        return panel
    lib = next((x for x in graf.get("library_panels") or [] if x.get("uid") == (ref.get("uid") if isinstance(ref, dict) else ref)), None)
    if lib is None:
        return {**panel, "_lib_missing": True}
    merged = {**{k: v for k, v in lib.items() if k not in ("uid", "name", "folder")}, **{k: v for k, v in panel.items() if k in ("id", "title", "gridPos", "libraryPanel")}}
    merged.setdefault("title", lib.get("name"))
    return merged


def map_value(v: float, panel: dict) -> str | None:
    for m in panel.get("mappings") or []:
        if m.get("type", "value") == "value" and str(m.get("value")) == (str(int(v)) if v == int(v) else str(v)):
            return str(m.get("text", ""))
        if m.get("type") == "range" and float(m.get("from", float("-inf"))) <= v <= float(m.get("to", float("inf"))):
            return str(m.get("text", ""))
    return None


def eval_panel(mon: dict, graf: dict, dash: dict, panel: dict, selected: dict, full_store: list[dict]) -> dict:
    panel = effective_panel(graf, panel)
    if panel.get("_lib_missing"):
        return {"status": "error", "error": f"Library panel {panel['libraryPanel']} was not found", "series": 0}
    dref = panel.get("datasource")
    if isinstance(dref, dict):
        dref = dref.get("uid") or dref.get("name")
    if isinstance(dref, str) and dref.startswith("$"):
        name = dref.strip("${}")
        dref = selected.get(name) or None
        if dref is None:
            return {"status": "error", "error": f"Datasource variable ${name} has no value (no datasource of that type, or the variable is not defined)", "series": 0}
    ds = resolve_ds(graf, dref)
    if ds is None:
        return {"status": "error", "error": f"Datasource {dref or '(default)'} was not found", "series": 0}
    ok, msg = ds_test(mon, ds)
    if not ok:
        return {"status": "error", "error": f"{ds.get('name')}: {msg}", "series": 0}
    full_store = ds_store(mon, ds, full_store)
    expr = interpolate(str(panel.get("expr") or ""), selected, ds)
    try:
        res = W.run_query(mon, full_store, expr)
    except pq.PromQLError as exc:
        return {"status": "error", "error": str(exc), "series": 0, "resolved": expr}
    rows = res["result"] if res["resultType"] == "vector" else ([{"metric": {}, "value": res["result"]}] if res["resultType"] == "scalar" else [])
    if not rows:
        return {"status": "no_data", "error": "", "series": 0, "resolved": expr}
    v = float(rows[0]["value"][1]) if rows[0]["value"][1] != "NaN" else float("nan")
    mapped = map_value(v, panel)
    unit = panel.get("unit", "short")
    series = []
    for r in rows[:8]:
        rv = float(r["value"][1]) if r["value"][1] != "NaN" else float("nan")
        m = map_value(rv, panel)
        series.append({"labels": r["metric"], "value": rv, "display": m if m is not None else fmt_unit(rv, unit), "color": threshold_color(rv, panel)})
    return {"status": "ok", "error": "", "series": len(rows), "value": v, "display": mapped if mapped is not None else fmt_unit(v, unit),
            "mapped": mapped is not None, "color": threshold_color(v, panel), "resolved": expr, "rows": series}


def eval_annotation(mon: dict, graf: dict, ann: dict, selected: dict, full_store: list[dict]) -> dict:
    """An annotation query marks the time series' events on every panel: it needs a working datasource and rows to mark."""
    if ann.get("enable") is False:
        return {"status": "disabled", "count": 0, "error": ""}
    ds = resolve_ds(graf, ann.get("datasource"))
    if ds is None:
        return {"status": "error", "count": 0, "error": f"Datasource {ann.get('datasource') or '(default)'} was not found"}
    ok, msg = ds_test(mon, ds)
    if not ok:
        return {"status": "error", "count": 0, "error": msg}
    expr = interpolate(str(ann.get("expr") or ""), selected, ds)
    try:
        res = W.run_query(mon, ds_store(mon, ds, full_store), expr)
    except pq.PromQLError as exc:
        return {"status": "error", "count": 0, "error": str(exc)}
    rows = res["result"] if res["resultType"] == "vector" else []
    return {"status": "ok" if rows else "no_data", "count": len(rows), "error": "", "resolved": expr,
            "text": [render_g(str(ann.get("text") or ann.get("name") or ""), r["metric"], float(r["value"][1])) for r in rows][:5]}


# ── folders, teams and who can see what ─────────────────────────────────────

PERM_RANK = {"": 0, "View": 1, "Edit": 2, "Admin": 3}


def folder_access(graf: dict, login: str, folder_title: str) -> str:
    """Highest permission `login` has on the folder: org Admins always Admin; otherwise the best of the matching role,
    team and user entries on the folder (a folder with no entries is visible to nobody but admins)."""
    user = next((u for u in graf.get("users") or [] if u.get("login") == login), None)
    if user is None:
        return ""
    if user.get("role") == "Admin":
        return "Admin"
    folder = next((f for f in graf.get("folders") or [] if f.get("title") == folder_title), None)
    if folder is None:
        return ""
    teams = {t["name"] for t in graf.get("teams") or [] if login in (t.get("members") or [])}
    best = ""
    for e in folder.get("permissions") or []:
        hit = (e.get("role") and e["role"] == user.get("role")) or (e.get("team") and e["team"] in teams) or (e.get("user") and e["user"] == login)
        if hit and PERM_RANK.get(e.get("permission", ""), 0) > PERM_RANK[best]:
            best = e["permission"]
    return best


# ── alert rules, contact points, policy ─────────────────────────────────────

def cp_test(mon: dict, cp: dict) -> tuple[bool, str]:
    ep = mon["world"]["endpoints"]
    typ, st = cp.get("type"), cp.get("settings") or {}
    if typ in ("webhook", "slack"):
        url = str(st.get("url") or "")
        known = ep["webhook"] if typ == "webhook" else ep["slack"]
        if url not in known:
            host = re.sub(r"^https?://", "", url).split("/")[0]
            if host not in mon["world"]["hosts"]:
                return False, f"failed to send notification: Post \"{url}\": dial tcp: lookup {host}: no such host"
            return False, f"failed to send notification: unexpected status code 404 from {url}"
        if typ == "webhook":
            method = str(st.get("httpMethod", "POST")).upper()
            if method not in known[url]["methods"]:
                return False, f"failed to send notification: unexpected status code 405 (Method Not Allowed) for {method} {url}"
        else:
            chan = str(st.get("recipient") or "")
            if chan not in known[url]["channels"]:
                return False, f"failed to send notification: slack API error: channel_not_found ({chan or 'no recipient'})"
        return True, "Test notification sent"
    if typ == "pagerduty":
        if str(st.get("integrationKey") or "") not in ep["pagerduty_keys"]:
            return False, "failed to send notification: PagerDuty responded 400 Invalid routing key"
        return True, "Test notification sent"
    if typ == "email":
        addrs = [a.strip() for a in re.split(r"[;,\n]", str(st.get("addresses") or "")) if a.strip()]
        if not addrs:
            return False, "failed to send notification: no recipient addresses configured"
        for a in addrs:
            if not re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", a):
                return False, f"failed to send notification: invalid address {a!r}"
            if a.split("@")[1] not in ep["email_domains"]:
                return False, f"failed to send notification: 550 relay access denied for {a}"
        return True, "Test notification sent"
    return False, f"unsupported contact point type {typ}"


def render_g(text: str, labels: dict, value: float) -> str:
    """Grafana alert templating for annotations: unknown labels render as <no value>."""
    def lab(m):
        return str(labels[m.group(1)]) if m.group(1) in labels else "<no value>"
    text = re.sub(r"\{\{\s*\$labels\.(\w+)\s*\}\}", lab, text)
    text = re.sub(r"\{\{\s*\$values\.(\w+)(?:\.Value)?\s*\}\}", lambda m: f"{value:g}", text)
    text = re.sub(r"\{\{\s*\$value\s*\}\}", lambda m: f"{value:g}", text)
    text = re.sub(r"\{\{\s*printf\s+\"%\.(\d)f\"\s+\$values\.\w+(?:\.Value)?\s*\}\}", lambda m: f"{value:.{m.group(1)}f}", text)
    return text


def eval_rule(mon: dict, graf: dict, rule: dict, full_store: list[dict], since_map: dict, seen: set) -> dict:
    now = mon["clock"]
    out = {"state": "Normal", "health": "ok", "error": "", "instances": []}
    ds = resolve_ds(graf, rule.get("datasource"))
    rows, err = None, ""
    if ds is None:
        err = f"datasource {rule.get('datasource')} not found"
    else:
        ok, msg = ds_test(mon, ds)
        if not ok:
            err = msg
        else:
            expr = interpolate(str(rule.get("expr") or ""), {}, ds)
            try:
                res = W.run_query(mon, ds_store(mon, ds, full_store), expr)
                rows = res["result"] if res["resultType"] == "vector" else []
            except pq.PromQLError as exc:
                err = str(exc)
    base = {**(rule.get("labels") or {}), "alertname": rule.get("title", ""), "grafana_folder": rule.get("folder", "")}
    hold = W.dur(rule.get("for"), 0)

    def tracked(labels: dict, tag: str) -> str:
        key = f"{rule['uid']}:{tag}:{json.dumps(sorted(labels.items()))}:{rule.get('for')}:{rule.get('expr')}"
        seen.add(key)
        since_map.setdefault(key, now)
        return "Alerting" if now - since_map[key] >= hold else "Pending"

    if err:
        mode = rule.get("exec_err_state", "Error")
        out.update(health="error", error=err, state={"Error": "Error", "OK": "Normal"}.get(mode, "Error"))
        if mode == "Alerting":
            lab = {**base, "datasource_error": "true"}
            out["instances"] = [{"labels": lab, "state": tracked(lab, "err")}]
            out["state"] = out["instances"][0]["state"]
        return out
    if not rows:
        mode = rule.get("no_data_state", "NoData")
        out.update(health="nodata", state={"NoData": "NoData", "OK": "Normal"}.get(mode, "NoData"))
        if mode == "Alerting":
            lab = {**base, "nodata": "true"}
            out["instances"] = [{"labels": lab, "state": tracked(lab, "nodata")}]
            out["state"] = out["instances"][0]["state"]
        return out
    th = rule.get("threshold") or {"type": "gt", "value": 0}
    insts = []
    for row in rows:
        v = float(row["value"][1]) if row["value"][1] != "NaN" else float("nan")
        hit = v > float(th["value"]) if th.get("type", "gt") == "gt" else v < float(th["value"])
        labels = {**{k: x for k, x in row["metric"].items() if k != "__name__"}, **base}
        if not hit:
            continue
        key = f"{rule['uid']}:{json.dumps(sorted(labels.items()))}:{rule.get('for')}:{rule.get('expr')}:{th.get('type')}:{th.get('value')}"
        seen.add(key)
        since_map.setdefault(key, now)
        insts.append({"labels": labels, "value": v, "state": "Alerting" if now - since_map[key] >= hold else "Pending",
                      "annotations": {k: render_g(str(t), labels, v) for k, t in (rule.get("annotations") or {}).items()}})
    out["instances"] = insts
    if any(i["state"] == "Alerting" for i in insts):
        out["state"] = "Alerting"
    elif insts:
        out["state"] = "Pending"
    return out


def derive_grafana(mon: dict, derived: dict, commit: bool = True) -> dict:
    graf = mon["grafana"]
    full = derived["full"]
    now = mon["clock"]
    ds_view = []
    for ds in graf["datasources"]:
        ok, msg = ds_test(mon, ds)
        ds_view.append({"uid": ds["uid"], "ok": ok, "message": msg})
    dash_view = {}
    for dash in graf["dashboards"]:
        selected, detail = resolve_variables(mon, graf, dash, full)
        panels = {str(p.get("id")): eval_panel(mon, graf, dash, p, selected, full) for p in dash.get("panels") or []}
        dash_view[dash["uid"]] = {"variables": detail, "panels": panels,
                                  "annotations": {a.get("name", f"annotation-{i}"): eval_annotation(mon, graf, a, selected, full)
                                                  for i, a in enumerate(dash.get("annotations") or [])}}
    since_map = mon.setdefault("galerts_since", {}) if commit else dict(mon.get("galerts_since", {}))
    seen: set = set()
    rules_view = {r["uid"]: eval_rule(mon, graf, r, full, since_map, seen) for r in graf["alert_rules"]}
    for k in [k for k in since_map if k not in seen]:
        since_map.pop(k)
    cps = {c["name"]: cp_test(mon, c) for c in graf["contact_points"]}
    intervals = graf.get("mute_timings") or []
    pol_receivers = {c["name"] for c in graf["contact_points"]}
    for rv, rule in zip(rules_view.values(), graf["alert_rules"]):
        for inst in rv["instances"]:
            if inst["state"] != "Alerting":
                inst["delivery"] = {"state": "pending", "detail": "not firing yet", "receivers": []}
                continue
            routed = W.route_alert(graf["policy"], inst["labels"], intervals, now, pol_receivers)
            sent, notes = [], []
            for r in routed:
                if r["muted_by"]:
                    notes.append(f"muted by {r['muted_by'][0]}")
                elif r["missing_receiver"]:
                    notes.append(f"contact point {r['receiver']!r} does not exist")
                elif not cps[r["receiver"]][0]:
                    notes.append(f"contact point {r['receiver']} failing: {cps[r['receiver']][1]}")
                else:
                    sent.append(r["receiver"])
            inst["delivery"] = ({"state": "notifying", "detail": "delivered to " + ", ".join(sent), "receivers": sent} if sent else
                                {"state": "not_delivered", "detail": "; ".join(notes) or "no route", "receivers": []})
    access = {f["title"]: {u["login"]: folder_access(graf, u["login"], f["title"]) for u in graf.get("users") or []} for f in graf.get("folders") or []}
    return {"datasources": ds_view, "dashboards": dash_view, "rules": rules_view, "contact_points": cps, "access": access}


# ── actions ─────────────────────────────────────────────────────────────────

def _json_obj(p: dict) -> tuple[Any, str]:
    raw = p.get("json", p.get("object"))
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            return None, f"invalid JSON: {exc.msg} (line {exc.lineno})"
    if not isinstance(raw, dict):
        return None, "expected a JSON object"
    return raw, ""


def _validate(kind: str, obj: dict, graf: dict) -> str:
    if kind == "datasource":
        if not obj.get("uid") or not obj.get("name"):
            return "a datasource needs a uid and a name"
        if obj.get("access", "proxy") not in ("proxy", "direct"):
            return "access must be proxy or direct"
        if not isinstance(obj.get("url", ""), str):
            return "url must be a string"
        if any(d["name"] == obj["name"] and d["uid"] != obj["uid"] for d in graf["datasources"]):
            return f"data source with the name '{obj['name']}' already exists"
    elif kind == "dashboard":
        if not obj.get("uid") or not obj.get("title"):
            return "a dashboard needs a uid and a title"
        ids = [p.get("id") for p in obj.get("panels") or []]
        if len(set(ids)) != len(ids) or any(i is None for i in ids):
            return "every panel needs a unique id"
        for p in obj.get("panels") or []:
            if p.get("type", "timeseries") not in PANEL_TYPES:
                return f"unknown panel type {p.get('type')}"
        names = [v.get("name") for v in obj.get("templating") or []]
        if len(set(names)) != len(names) or not all(names):
            return "template variables need unique names"
    elif kind == "alert_rule":
        if not obj.get("uid") or not obj.get("title"):
            return "an alert rule needs a uid and a title"
        if (obj.get("threshold") or {}).get("type", "gt") not in ("gt", "lt"):
            return "threshold type must be gt or lt"
        try:
            float((obj.get("threshold") or {"value": 0})["value"])
        except (TypeError, ValueError, KeyError):
            return "threshold value must be a number"
        if W.dur(obj.get("for"), -1) < 0:
            return "invalid pending period (for)"
        if obj.get("no_data_state", "NoData") not in ("NoData", "Alerting", "OK"):
            return "no_data_state must be NoData, Alerting or OK"
        if obj.get("exec_err_state", "Error") not in ("Error", "Alerting", "OK"):
            return "exec_err_state must be Error, Alerting or OK"
    elif kind == "contact_point":
        if not obj.get("name") or obj.get("type") not in CP_TYPES:
            return f"a contact point needs a name and a type in {', '.join(CP_TYPES)}"
        if not isinstance(obj.get("settings", {}), dict):
            return "settings must be an object"
    elif kind == "policy":
        names = {c["name"] for c in graf["contact_points"]}
        timings = {t["name"] for t in graf.get("mute_timings") or []}

        def walk(node, root):
            if root and not node.get("receiver"):
                return "the root policy needs a default contact point"
            if node.get("receiver") and node["receiver"] not in names:
                return f"contact point '{node['receiver']}' does not exist"
            try:
                W.route_matchers(node)
            except ValueError as exc:
                return str(exc)
            for t in node.get("mute_time_intervals") or []:
                if t not in timings:
                    return f"mute timing '{t}' does not exist"
            for sub in node.get("routes") or []:
                err = walk(sub, False)
                if err:
                    return err
            return ""
        return walk(obj, True)
    elif kind == "mute_timing":
        if not obj.get("name") or not isinstance(obj.get("time_intervals"), list):
            return "a mute timing needs a name and time_intervals"
        err = W.validate_intervals([obj])
        if err:
            return err
    elif kind == "library_panel":
        if not obj.get("uid") or not obj.get("name"):
            return "a library panel needs a uid and a name"
        if obj.get("type", "timeseries") not in PANEL_TYPES:
            return f"unknown panel type {obj.get('type')}"
    elif kind == "folder":
        if not obj.get("title"):
            return "a folder needs a title"
        for e in obj.get("permissions") or []:
            if not isinstance(e, dict) or e.get("permission") not in ("View", "Edit", "Admin") or sum(1 for k in ("role", "team", "user") if e.get(k)) != 1:
                return "each permission needs exactly one of role / team / user and a permission of View, Edit or Admin"
            if e.get("role") and e["role"] not in ("Viewer", "Editor", "Admin"):
                return "role must be Viewer, Editor or Admin"
            if e.get("team") and e["team"] not in {t["name"] for t in graf.get("teams") or []}:
                return f"team '{e['team']}' does not exist"
    elif kind == "team":
        if not obj.get("name"):
            return "a team needs a name"
        known = {u["login"] for u in graf.get("users") or []}
        for m in obj.get("members") or []:
            if m not in known:
                return f"user '{m}' does not exist in this organisation"
    return ""


_KEY = {"datasource": ("datasources", "uid"), "dashboard": ("dashboards", "uid"), "alert_rule": ("alert_rules", "uid"),
        "contact_point": ("contact_points", "name"), "mute_timing": ("mute_timings", "name"),
        "library_panel": ("library_panels", "uid"), "folder": ("folders", "title"), "team": ("teams", "name")}


# ── data source provisioning files ──────────────────────────────────────────

PROVISIONING_DIR = "/etc/grafana/provisioning/datasources/"
PROVISIONED_REFUSAL = ("data source '{name}' is provisioned from a file and cannot be changed in the UI: "
                       "edit the file under " + PROVISIONING_DIR + " and reload provisioning")


def provision(mon: dict) -> tuple[int, str]:
    """Apply the data source files, as a start or a provisioning reload does. (number applied, error).

    A data source is matched by name and replaced; one that a file no longer names stays, as in Grafana
    without `deleteDatasources`. A file with no `datasources` list provisions nothing and is not an error.
    """
    wanted = []
    for path, text in sorted(mon["files"].items()):
        if not path.startswith(PROVISIONING_DIR):
            continue
        try:
            doc = yaml.safe_load(text) or {}
        except yaml.YAMLError as exc:
            return 0, f"{path}: {exc}"
        entries = doc.get("datasources") if isinstance(doc, dict) else None
        if not isinstance(doc, dict) or (entries is not None and not isinstance(entries, list)):
            return 0, f"{path}: expected a mapping with a `datasources` list"
        for e in entries or []:
            if not isinstance(e, dict) or not all(isinstance(e.get(k), str) and e[k] for k in ("name", "type", "url")):
                return 0, f"{path}: every data source needs a name, a type and a url"
            uid = str(e.get("uid") or re.sub(r"[^a-z0-9]+", "-", e["name"].lower()).strip("-"))
            wanted.append({"access": "proxy", "isDefault": False, "jsonData": {}, **{k: v for k, v in e.items() if k != "editable"},
                           "uid": uid, "provisioned": True, "readOnly": not e.get("editable", False)})
    items = copy.deepcopy(mon["grafana"]["datasources"])
    for ds in wanted:
        others = [x for x in items if x["name"] != ds["name"]]
        if any(x["uid"] == ds["uid"] for x in others):
            return 0, f"data source {ds['name']!r}: another data source already has the uid {ds['uid']!r}"
        items = others + [ds]
    mon["grafana"]["datasources"] = items
    return len(wanted), ""


def act(mon: dict, action: str, p: dict) -> dict | None:
    graf = mon["grafana"]
    if action == "mon_graf_reload_provisioning":
        count, err = provision(mon)
        if err:
            return {"ok": True, "applied": False, "message": f"provisioning failed, the data sources are unchanged: {err}"}
        return {"ok": True, "applied": True, "message": f"Data source provisioning reloaded: {count} provisioned from files"}
    if action == "mon_graf_save":
        kind = str(p.get("kind", ""))
        if kind not in _KEY and kind != "policy":
            return {"ok": False, "error": f"unknown object kind {kind}"}
        obj, err = _json_obj(p)
        if err:
            return {"ok": False, "error": err}
        err = _validate(kind, obj, graf)
        if err:
            return {"ok": False, "error": err}
        if kind == "policy":
            graf["policy"] = obj
            return {"ok": True, "message": "Notification policy tree saved"}
        coll, idk = _KEY[kind]
        orig = p.get("original")
        items = graf.setdefault(coll, [])
        if kind == "datasource":
            for it in items:
                if it.get("readOnly") and (it["uid"] in (orig, obj.get("uid")) or it["name"] == obj.get("name")):
                    return {"ok": False, "error": PROVISIONED_REFUSAL.format(name=it["name"])}
            obj = {k: v for k, v in obj.items() if k not in ("provisioned", "readOnly")}
        if orig and orig != obj.get(idk):
            if kind in ("datasource", "dashboard", "alert_rule", "library_panel"):
                return {"ok": False, "error": f"the {idk} of an existing {kind.replace('_', ' ')} cannot be changed"}
            if kind == "contact_point":
                _rename_receiver(graf["policy"], orig, obj["name"])
            elif kind == "mute_timing":
                _rename_timing(graf["policy"], orig, obj["name"])
        for i, it in enumerate(items):
            if it.get(idk) == (orig or obj.get(idk)):
                items[i] = obj
                break
        else:
            items.append(obj)
        if kind == "datasource" and obj.get("isDefault"):
            for it in items:
                if it is not obj and it.get("uid") != obj["uid"]:
                    it["isDefault"] = False
        return {"ok": True, "message": f"Saved {kind.replace('_', ' ')} {obj.get(idk)}"}
    if action == "mon_graf_delete":
        kind, key = str(p.get("kind", "")), str(p.get("key", ""))
        if kind not in _KEY:
            return {"ok": False, "error": f"unknown object kind {kind}"}
        coll, idk = _KEY[kind]
        if kind == "contact_point" and _policy_uses(graf["policy"], key):
            return {"ok": False, "error": f"contact point '{key}' is used by the notification policy and cannot be deleted"}
        if kind == "mute_timing" and _policy_uses_timing(graf["policy"], key):
            return {"ok": False, "error": f"mute timing '{key}' is used by the notification policy and cannot be deleted"}
        if kind == "datasource":
            locked = next((i for i in graf.get(coll, []) if i.get("uid") == key and i.get("readOnly")), None)
            if locked:
                return {"ok": False, "error": PROVISIONED_REFUSAL.format(name=locked["name"])}
        before = len(graf.get(coll, []))
        graf[coll] = [i for i in graf.get(coll, []) if i.get(idk) != key]
        if len(graf[coll]) == before:
            return {"ok": False, "error": f"{kind} {key} not found"}
        return {"ok": True, "message": f"Deleted {kind.replace('_', ' ')} {key}"}
    if action == "mon_graf_preview_panel":
        # What the panel editor shows before "Apply": evaluate an unsaved panel model against the dashboard's variables.
        dash = next((d for d in graf["dashboards"] if d["uid"] == p.get("dashboard_uid")), None)
        panel, err = _json_obj({"json": p.get("panel")})
        if dash is None or err:
            return {"ok": False, "error": err or "dashboard not found"}
        derived = W.derive(copy.deepcopy(mon), False)
        selected, _ = resolve_variables(mon, graf, dash, derived["full"])
        return {"ok": True, "eval": eval_panel(mon, graf, dash, panel, selected, derived["full"]), "message": "Preview"}
    if action == "mon_graf_explore":
        # Explore queries THROUGH a datasource: a failing or empty datasource answers like it would in Grafana.
        ds = resolve_ds(graf, p.get("uid"))
        if ds is None:
            return {"ok": False, "error": "datasource not found"}
        ok, msg = ds_test(mon, ds)
        if not ok:
            return {"ok": True, "result": {"status": "error", "errorType": "datasource", "error": f"{ds.get('name')}: {msg}", "data": {"resultType": "vector", "result": []}}}
        derived = W.derive(copy.deepcopy(mon), False)
        try:
            res = W.run_query(mon, ds_store(mon, ds, derived["full"]), str(p.get("expr") or ""))
            return {"ok": True, "result": {"status": "success", "data": res}}
        except pq.PromQLError as exc:
            return {"ok": True, "result": {"status": "error", "errorType": "bad_data", "error": str(exc), "data": {"resultType": "vector", "result": []}}}
    if action == "mon_graf_test_datasource":
        ds = resolve_ds(graf, p.get("uid"))
        if ds is None:
            return {"ok": False, "error": "datasource not found"}
        ok, msg = ds_test(mon, ds)
        return {"ok": True, "status": "ok" if ok else "error", "success": ok, "message": msg}
    if action == "mon_graf_test_contact_point":
        cp = next((c for c in graf["contact_points"] if c["name"] == p.get("name")), None)
        if cp is None:
            return {"ok": False, "error": "contact point not found"}
        ok, msg = cp_test(mon, cp)
        return {"ok": True, "success": ok, "message": msg}
    if action == "mon_graf_route_test":
        labels = {str(k): str(v) for k, v in (p.get("labels") or {}).items()}
        names = {c["name"] for c in graf["contact_points"]}
        routed = W.route_alert(graf["policy"], labels, graf.get("mute_timings") or [], mon["clock"], names)
        return {"ok": True, "routes": routed, "receivers": [r["receiver"] for r in routed],
                "message": "Matched contact point(s): " + ", ".join(r["receiver"] for r in routed)}
    if action == "mon_graf_set_variable":
        dash = next((d for d in graf["dashboards"] if d["uid"] == p.get("dashboard_uid")), None)
        var = next((v for v in (dash or {}).get("templating", []) if v.get("name") == p.get("name")), None)
        if var is None:
            return {"ok": False, "error": "variable not found"}
        var["current"] = p.get("value")
        return {"ok": True, "message": f"{var['name']} set"}
    return None


def _policy_uses(node: dict, name: str) -> bool:
    return node.get("receiver") == name or any(_policy_uses(s, name) for s in node.get("routes") or [])


def _policy_uses_timing(node: dict, name: str) -> bool:
    return name in (node.get("mute_time_intervals") or []) or any(_policy_uses_timing(s, name) for s in node.get("routes") or [])


def _rename_receiver(node: dict, old: str, new: str) -> None:
    if node.get("receiver") == old:
        node["receiver"] = new
    for sub in node.get("routes") or []:
        _rename_receiver(sub, old, new)


def _rename_timing(node: dict, old: str, new: str) -> None:
    node["mute_time_intervals"] = [new if t == old else t for t in node.get("mute_time_intervals") or []] or node.get("mute_time_intervals", [])
    for sub in node.get("routes") or []:
        _rename_timing(sub, old, new)

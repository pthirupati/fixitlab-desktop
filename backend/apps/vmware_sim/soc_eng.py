"""SOC detection-engineering actions: rule tuning with replay, log-source health, and MITRE ATT&CK technique mapping.

Rules are replayed over the indexed logs: a rule that groups denied connections by source and fires at N distinct
destination ports fires for exactly the sources the logs give it, so a tuning change has a computed consequence (a
noisy source stops firing, the real attacker must still fire). Log sources are healthy only when their destination port,
time zone and parser match what the collector expects; a repaired source releases the events that were stuck behind it.
A training model: no SIEM, collector or EDR exists behind it.
"""

from __future__ import annotations

import ipaddress

from . import soc_casework as cw

TECHNIQUES = {
    "T1566.001": "Phishing: Spearphishing Attachment", "T1059.001": "Command and Scripting Interpreter: PowerShell",
    "T1003.001": "OS Credential Dumping: LSASS Memory", "T1021.002": "Remote Services: SMB/Windows Admin Shares",
    "T1041": "Exfiltration Over C2 Channel", "T1486": "Data Encrypted for Impact", "T1071.001": "Application Layer Protocol: Web Protocols",
    "T1110.003": "Brute Force: Password Spraying", "T1048.003": "Exfiltration Over Alternative Protocol: Unencrypted Non-C2",
    "T1490": "Inhibit System Recovery", "T1078": "Valid Accounts", "T1595": "Active Scanning",
}


def replay(state: dict, rule: dict) -> list[str]:
    """Sources the rule would fire for over the current log index."""
    if not rule.get("enabled", True):
        return []
    ports: dict[str, set] = {}
    for row in state.get("log_index", []):
        if row.get("event") != rule.get("event") or not row.get("src_ip"):
            continue
        if row["src_ip"] in rule.get("exclude_ips", []):
            continue
        ports.setdefault(row["src_ip"], set()).add(row.get("dst_port"))
    return sorted(ip for ip, p in ports.items() if len(p) >= int(rule.get("threshold", 5)))


def _refresh_rule(state: dict, rule: dict) -> None:
    rule["fires"] = replay(state, rule)


def _tune(state, p, ev):
    rule = cw.find(state.get("det_rules", []), "id", p.get("rule_id"))
    if not rule:
        return {"ok": False, "error": f"Rule {p.get('rule_id')!r} not found"}
    if "threshold" in p:
        try:
            t = int(p["threshold"])
        except (TypeError, ValueError):
            return {"ok": False, "error": "threshold must be a number"}
        if t < 1 or t > 200:
            return {"ok": False, "error": "threshold must be between 1 and 200"}
        rule["threshold"] = t
    for key in ("add_exclusion", "remove_exclusion"):
        if p.get(key):
            raw = str(p[key]).strip()
            try:
                ip = ipaddress.ip_address(raw)
            except ValueError:
                return {"ok": False, "error": "an exclusion is one IP address; a range or a name would blind the rule to attackers inside it"}
            if key == "add_exclusion" and str(ip) not in rule["exclude_ips"]:
                rule["exclude_ips"].append(str(ip))
            if key == "remove_exclusion":
                rule["exclude_ips"] = [x for x in rule["exclude_ips"] if x != str(ip)]
    if "enabled" in p:
        rule["enabled"] = bool(p["enabled"])
    _refresh_rule(state, rule)
    cw.journal(state, "tune_rule", target=rule["id"], threshold=rule["threshold"], exclusions=list(rule["exclude_ips"]), enabled=rule["enabled"])
    ev(state, f"Detection rule {rule['name']} tuned: threshold {rule['threshold']}, exclusions {', '.join(rule['exclude_ips']) or 'none'}", "info")
    return {"ok": True, "message": f"{rule['name']}: would now fire for {', '.join(rule['fires']) or 'nothing'}"}


def _replay(state, p, ev):
    rule = cw.find(state.get("det_rules", []), "id", p.get("rule_id"))
    if not rule:
        return {"ok": False, "error": f"Rule {p.get('rule_id')!r} not found"}
    _refresh_rule(state, rule)
    cw.journal(state, "replay_rule", target=rule["id"], fires=list(rule["fires"]))
    return {"ok": True, "message": f"Replay over {len(state.get('log_index', []))} events: fires for {', '.join(rule['fires']) or 'nothing'}", "fires": rule["fires"]}


# ── log sources ─────────────────────────────────────────────────────────────

def source_problem(src: dict) -> str:
    if int(src["dest_port"]) != int(src["expected_port"]):
        return f"silent: sending to collector port {src['dest_port']}, the collector listens on {src['expected_port']}"
    if src["tz"] != "UTC":
        return f"skewed: timestamps are in {src['tz']}, events land hours in the future and miss correlation windows"
    if src["parser"] != src["expected_parser"]:
        return f"parse errors: parser {src['parser']} does not match the {src['expected_parser']} format"
    return ""


def _release(state: dict, src: dict) -> None:
    if src.get("released") or source_problem(src):
        return
    src["released"] = True
    rows = src.pop("backlog", [])
    if rows:
        state["log_index"] = sorted(state.get("log_index", []) + rows, key=lambda r: r["time"])
        cw.assign_log_ids(state["log_index"])
    al = src.pop("backlog_alert", None)
    if al:
        state.setdefault("alerts", []).append(al)
    for rule in state.get("det_rules", []):
        _refresh_rule(state, rule)


def _view_sources(state, p, ev):
    cw.journal(state, "view_log_sources")
    return {"ok": True, "message": "Log source health refreshed"}


def _configure(state, p, ev):
    src = cw.find(state.get("log_sources", []), "name", p.get("name"))
    if not src:
        return {"ok": False, "error": f"Log source {p.get('name')!r} not found"}
    if "dest_port" in p:
        try:
            port = int(p["dest_port"])
        except (TypeError, ValueError):
            return {"ok": False, "error": "dest_port must be a number"}
        if not 1 <= port <= 65535:
            return {"ok": False, "error": "dest_port must be between 1 and 65535"}
        src["dest_port"] = port
    if "tz" in p:
        if p["tz"] not in ("UTC", "UTC+5", "UTC-5", "Europe/Berlin", "America/New_York"):
            return {"ok": False, "error": "unknown time zone"}
        src["tz"] = p["tz"]
    if "parser" in p:
        if p["parser"] not in ("syslog", "cef", "winevt", "json", "csv"):
            return {"ok": False, "error": "unknown parser"}
        src["parser"] = p["parser"]
    cw.journal(state, "configure_log_source", target=src["name"])
    _release(state, src)
    why = source_problem(src)
    ev(state, f"Log source {src['name']} reconfigured: " + (why or "healthy, backlog ingested"), "info" if not why else "warning")
    return {"ok": True, "message": f"{src['name']}: " + (why or "healthy; stuck events were ingested")}


# ── MITRE mapping ───────────────────────────────────────────────────────────

def _map(state, p, ev):
    alert, err = cw._need_alert(state, p)
    if err:
        return err
    tech = str(p.get("technique") or "").strip()
    if tech not in TECHNIQUES:
        return {"ok": False, "error": f"technique must be one of {', '.join(TECHNIQUES)}"}
    ids, why = cw._check_evidence(state, p.get("evidence"))
    if ids is None:
        return {"ok": False, "error": why}
    if not ids:
        return {"ok": False, "error": "cite at least one retrieved log line that shows the technique"}
    alert["technique"], alert["technique_evidence"] = tech, ids
    cw.journal(state, "map_technique", alert_id=alert["id"], technique=tech, evidence=ids)
    ev(state, f"Alert {alert['id']} mapped to {tech} ({TECHNIQUES[tech]})", "info")
    return {"ok": True, "message": f"{alert['id']} mapped to {tech}"}


# ── SIEM component restarts ─────────────────────────────────────────────────

def siem(state: dict) -> dict:
    import time
    now = time.time()
    return state.setdefault("siem", {"components": {"forwarder": {"boot_epoch": 1, "started": now - 3 * 86400}, "indexer": {"boot_epoch": 1, "started": now - 6 * 86400}},
                                     "search_cache": 0, "gap_events": 0, "replayed": 0})


def _restart(state, p, ev):
    import time
    name = p.get("component")
    sm = siem(state)
    comp = sm["components"].get(name)
    if comp is None:
        return {"ok": False, "error": "component must be forwarder or indexer"}
    comp["boot_epoch"] += 1
    comp["started"] = time.time()
    if name == "indexer":
        sm["search_cache"] = 0           # volatile: the search result cache is empty after a restart
    else:
        sm["gap_events"] += 40           # events produced while the forwarder was down are queued on the sources...
        sm["replayed"] += 40             # ...and replayed from disk when it comes back: a gap, not a loss
    cw.journal(state, "restart_component", target=name)
    ev(state, f"SIEM {name} restarted (boot {comp['boot_epoch']}): " + ("search cache emptied, rules and data persist" if name == "indexer" else "queued events replayed from disk"), "warning")
    return {"ok": True, "message": f"{name} restarted; uptime restarted (boot {comp['boot_epoch']})"}


ACTIONS = {"restart_component": _restart, "tune_rule": _tune, "replay_rule": _replay, "view_log_sources": _view_sources, "configure_log_source": _configure,
           "map_technique": _map}


def view(state: dict) -> dict:
    import time
    sm = siem(state)
    out = {"techniques": TECHNIQUES, "siem": {"search_cache": sm["search_cache"], "gap_events": sm["gap_events"], "replayed": sm["replayed"],
                                              "components": {k: {"boot_epoch": c["boot_epoch"], "uptime_h": round((time.time() - c["started"]) / 3600, 1)}
                                                             for k, c in sm["components"].items()}}}
    if state.get("log_sources") is not None:
        out["source_status"] = {s["name"]: source_problem(s) or "healthy" for s in state["log_sources"]}
    return out

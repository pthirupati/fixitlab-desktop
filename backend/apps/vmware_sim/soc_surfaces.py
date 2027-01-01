"""SOC console surfaces: threat map, MITRE heatmap, live feed, correlation rules, UEBA, PAM, a PAN-OS style firewall,
network detection (flows, DNS, packet capture), cloud posture, entitlements and compliance.

Everything shown is computed from the session's own logs and configuration; no network is involved. None of it changes
an alert disposition, containment or any other value a graded lab reads.
"""
from __future__ import annotations

import copy
import math
import re
import time

from . import soc_correlation as corr
from . import soc_panos as panos


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ── seed ────────────────────────────────────────────────────────────────────

CHECKS = [
    # id, severity, provider, resource type, attribute, safe value, title, fix, {framework: control}
    ("CSPM-001", "critical", "aws", "s3_bucket", "public_access", False, "S3 bucket is readable by anyone", "Block public access", {"cis": "3.3", "nist": "PR.AA-05", "pci": "1.4.4"}),
    ("CSPM-002", "high", "aws", "s3_bucket", "encrypted", True, "S3 bucket is not encrypted with a managed key", "Enable default encryption", {"cis": "3.11", "nist": "PR.DS-01", "pci": "3.5.1"}),
    ("CSPM-003", "critical", "aws", "security_group", "ssh_open_to_world", False, "Security group allows SSH from 0.0.0.0/0", "Restrict the source range", {"cis": "4.4", "nist": "PR.IR-01", "pci": "1.3.1"}),
    ("CSPM-004", "critical", "aws", "iam_root", "mfa", True, "Root account has no MFA", "Enable MFA on the root user", {"cis": "6.5", "nist": "PR.AA-03", "pci": "8.4.2"}),
    ("CSPM-005", "high", "aws", "cloudtrail", "multi_region_logging", True, "CloudTrail is not logging all regions", "Enable a multi-region trail", {"cis": "8.2", "nist": "DE.CM-09", "pci": "10.2.1"}),
    ("CSPM-006", "medium", "aws", "rds_instance", "backup_enabled", True, "Database has no automated backup", "Set a backup retention period", {"cis": "11.2", "nist": "PR.DS-11"}),
    ("CSPM-007", "high", "azure", "storage_account", "https_only", True, "Storage account accepts plain HTTP", "Require secure transfer", {"cis": "3.10", "nist": "PR.DS-02", "pci": "4.2.1"}),
    ("CSPM-008", "critical", "azure", "nsg", "rdp_open_to_world", False, "Network security group allows RDP from the internet", "Remove the Any source rule", {"cis": "4.4", "nist": "PR.IR-01", "pci": "1.3.1"}),
    ("CSPM-009", "high", "azure", "sql_server", "auditing", True, "SQL auditing is off", "Enable auditing", {"cis": "8.2", "nist": "DE.CM-09", "pci": "10.2.1"}),
    ("CSPM-010", "high", "gcp", "gcs_bucket", "public_access", False, "Cloud Storage bucket grants allUsers", "Remove allUsers and enforce public access prevention", {"cis": "3.3", "nist": "PR.AA-05", "pci": "1.4.4"}),
    ("CSPM-011", "medium", "gcp", "compute_instance", "serial_port", False, "Interactive serial console is enabled", "Set serial-port-enable to false", {"cis": "4.8", "nist": "PR.PS-01"}),
    ("CSPM-012", "high", "gcp", "service_account", "old_keys", False, "Service account key older than 90 days", "Rotate and delete the old key", {"cis": "5.2", "nist": "PR.AA-01", "pci": "8.6.3"}),
]
FRAMEWORKS = (("cis", "CIS Controls v8"), ("nist", "NIST CSF 2.0"), ("pci", "PCI DSS v4.0"))


def _resources() -> list:
    def res(rid, provider, kind, **attrs):
        return {"id": rid, "provider": provider, "type": kind, "attrs": attrs}
    return [
        res("acme-exports", "aws", "s3_bucket", public_access=True, encrypted=False),
        res("acme-logs", "aws", "s3_bucket", public_access=False, encrypted=True),
        res("sg-bastion", "aws", "security_group", ssh_open_to_world=True),
        res("root", "aws", "iam_root", mfa=True),
        res("org-trail", "aws", "cloudtrail", multi_region_logging=False),
        res("orders-db", "aws", "rds_instance", backup_enabled=True),
        res("stacmefinance", "azure", "storage_account", https_only=False),
        res("nsg-jump", "azure", "nsg", rdp_open_to_world=True),
        res("sql-erp", "azure", "sql_server", auditing=True),
        res("acme-public-site", "gcp", "gcs_bucket", public_access=False),
        res("etl-worker-1", "gcp", "compute_instance", serial_port=True),
        res("sa-etl", "gcp", "service_account", old_keys=True),
    ]


def seed() -> dict:
    return {
        "cloud_resources": _resources(),
        "cloud_identities": [
            {"name": "ci-deployer", "provider": "aws", "granted": ["s3:PutObject", "ecs:UpdateService", "iam:PassRole", "iam:CreateUser"],
             "used_90d": ["s3:PutObject", "ecs:UpdateService", "iam:PassRole"]},
            {"name": "report-reader", "provider": "azure", "granted": ["Reader", "Owner"], "used_90d": ["Reader"]},
            {"name": "sa-etl", "provider": "gcp", "granted": ["roles/bigquery.dataEditor", "roles/editor"],
             "used_90d": ["roles/bigquery.dataEditor"]},
        ],
        "pam_targets": [
            {"name": "SQLSERVER-PROD-01", "protocol": "DB-SQL", "dual_control": True},
            {"name": "LINUX-DB-01", "protocol": "SSH", "dual_control": True},
            {"name": "WIN-SRV-03", "protocol": "RDP", "dual_control": False},
        ],
        "pam_requests": [],
        "panos": panos.seed(),
        "correlation_disabled": [],
    }


# ── threat map, heatmap, feed ───────────────────────────────────────────────

# Invented locations for documentation and lab address ranges; no lookup of real addresses takes place.
_GEO = (("203.0.113.", "Rotterdam, NL", 51.9, 4.5), ("198.51.100.", "Sao Paulo, BR", -23.5, -46.6),
        ("192.0.2.", "Singapore, SG", 1.35, 103.8), ("185.220.", "Frankfurt, DE", 50.1, 8.7),
        ("45.", "Toronto, CA", 43.7, -79.4), ("91.", "Warsaw, PL", 52.2, 21.0))
SITE = {"name": "Head office", "lat": 47.6, "lon": -122.3}
_INTERNAL = re.compile(r"^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|127\.|169\.254\.)")
_IPV4 = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


def external(ip) -> bool:
    text = str(ip or "")
    return bool(_IPV4.match(text)) and not _INTERNAL.match(text)


def threat_map(state: dict) -> dict:
    seen: dict = {}

    def add(ip, kind):
        if external(ip):
            entry = seen.setdefault(str(ip), {"ip": str(ip), "alerts": 0, "events": 0})
            entry[kind] += 1

    for a in state.get("alerts") or []:
        add(a.get("source_ip"), "alerts")
    for row in state.get("log_index") or []:
        for field in ("src_ip", "dst_ip"):
            add(row.get(field), "events")
    for entry in seen.values():
        place = next((g for g in _GEO if entry["ip"].startswith(g[0])), None)
        entry.update({"place": place[1], "lat": place[2], "lon": place[3]} if place else {"place": "unlocated"})
        entry["blocked"] = entry["ip"] in (state.get("blocked_ips") or [])
    points = sorted(seen.values(), key=lambda e: (-e["alerts"], -e["events"], e["ip"]))[:40]
    return {"site": SITE, "points": points, "note": "Locations are invented for the lab's documentation addresses."}


def feed(state: dict) -> list:
    rows = [{"time": r.get("time", ""), "kind": "log", "source": r.get("source", ""), "host": r.get("host", ""),
             "text": r.get("message", "")} for r in (state.get("log_index") or [])]
    rows.sort(key=lambda r: r["time"], reverse=True)
    heads = [{"time": "", "kind": "alert", "source": a.get("severity", ""), "host": a.get("asset", ""), "text": a.get("title", "")}
             for a in (state.get("alerts") or []) if a.get("status") != "closed"]
    return heads[:15] + rows[:25]


# ── UEBA ────────────────────────────────────────────────────────────────────

def ueba(state: dict) -> list:
    users: dict = {}
    for row in state.get("log_index") or []:
        user = row.get("user")
        if user:
            users.setdefault(str(user), []).append(row)
    out = []
    for user, rows in users.items():
        failures = sum(1 for r in rows if r.get("outcome") == "failure" or r.get("event") == "4625")
        sources = sorted({str(r["src_ip"]) for r in rows if r.get("src_ip")})
        outside = [s for s in sources if external(s)]
        hosts = sorted({str(r["host"]) for r in rows if r.get("host")})
        off = sum(1 for r in rows if str(r.get("time", ""))[11:13].isdigit() and not 6 <= int(str(r["time"])[11:13]) < 20)
        sent = sum(int(r["bytes_out"]) for r in rows if str(r.get("bytes_out", "")).isdigit())
        factors = []
        if failures >= 3:
            factors.append((min(30, failures * 4), f"{failures} failed logons"))
        if outside:
            factors.append((min(30, 15 * len(outside)), f"activity from outside: {', '.join(outside[:3])}"))
        if len(hosts) >= 3:
            factors.append((15, f"active on {len(hosts)} hosts"))
        if off:
            factors.append((min(20, off * 4), f"{off} events outside 06:00-20:00 UTC"))
        if sent >= 100_000_000:
            factors.append((25, f"{sent // 1_000_000} MB sent"))
        out.append({"user": user, "score": min(100, sum(f[0] for f in factors)), "events": len(rows),
                    "reasons": [f[1] for f in factors], "hosts": hosts[:10], "sources": sources[:10]})
    return sorted(out, key=lambda e: (-e["score"], e["user"]))[:30]


# ── network detection ───────────────────────────────────────────────────────

def _entropy(text: str) -> float:
    if not text:
        return 0.0
    return -sum((n / len(text)) * math.log2(n / len(text)) for n in (text.count(c) for c in set(text)))


def flows(state: dict) -> list:
    ips = {a.get("name"): a.get("ip") for a in state.get("assets") or []}
    out = []
    for row in state.get("log_index") or []:
        dst = row.get("dst_ip") or row.get("domain")
        if not dst or row.get("event") == "dns":
            continue
        port = str(row.get("dst_port") or ("443" if row.get("event") == "web" else ""))
        out.append({"time": row.get("time", ""), "src": str(row.get("src_ip") or ips.get(row.get("host")) or row.get("host", "")),
                    "dst": str(dst), "port": port, "proto": "udp" if port == "53" else "tcp",
                    "bytes": int(row["bytes_out"]) if str(row.get("bytes_out", "")).isdigit() else 0,
                    "action": "deny" if row.get("event") == "deny" else "allow"})
    return out


def dns_analytics(state: dict) -> list:
    zones: dict = {}
    for row in state.get("log_index") or []:
        name = str(row.get("domain") or "")
        if row.get("event") != "dns" or not name:
            continue
        zones.setdefault(".".join(name.split(".")[-2:]), []).append(name)
    out = []
    for zone, names in zones.items():
        labels = [n.split(".")[0] for n in names]
        longest = max(labels, key=len)
        entry = {"zone": zone, "queries": len(names), "unique_names": len(set(names)), "longest_label": len(longest),
                 "entropy": round(_entropy(longest), 2)}
        reasons = []
        if entry["unique_names"] >= 20:
            reasons.append("many unique names")
        if len(longest) >= 30:
            reasons.append("very long label")
        if len(longest) >= 20 and entry["entropy"] >= 3.5:
            reasons.append("random-looking label")
        entry["verdict"] = "suspicious" if reasons else "normal"
        entry["reasons"] = reasons
        out.append(entry)
    return sorted(out, key=lambda e: (e["verdict"] != "suspicious", -e["queries"], e["zone"]))


_BPF_ERROR = "tcpdump: can't parse filter expression: syntax error"


def bpf(expression: str):
    """A predicate for the modelled pcap-filter primitives: [not] [src|dst] host|port X, tcp, udp, joined by and/or."""
    tokens = str(expression or "").split()
    terms, joins = [], []
    while tokens:
        negate = tokens[0] == "not"
        if negate:
            tokens.pop(0)
        side = tokens.pop(0) if tokens and tokens[0] in ("src", "dst") else ""
        if not tokens:
            raise ValueError(_BPF_ERROR)
        word = tokens.pop(0)
        if word in ("tcp", "udp") and not side:
            test = (lambda f, p=word: f["proto"] == p)
        elif word in ("host", "port") and tokens:
            value = tokens.pop(0)
            if (word == "port" and not value.isdigit()) or (word == "host" and value in ("and", "or", "not")):
                raise ValueError(_BPF_ERROR)
            keys = {"host": ((side,) if side else ("src", "dst")), "port": (("port",) if side != "src" else ())}[word]
            test = (lambda f, k=keys, v=value: any(f[x] == v for x in k))
        else:
            raise ValueError(_BPF_ERROR)
        terms.append((lambda f, t=test: not t(f)) if negate else test)
        if tokens:
            join = tokens.pop(0)
            if join not in ("and", "or") or not tokens:
                raise ValueError(_BPF_ERROR)
            joins.append(join)

    def match(flow) -> bool:
        if not terms:
            return True
        value = terms[0](flow)
        for join, term in zip(joins, terms[1:]):
            value = (value and term(flow)) if join == "and" else (value or term(flow))
        return value
    return match


# ── cloud posture and compliance ────────────────────────────────────────────

def findings(state: dict) -> list:
    out = []
    for cid, severity, provider, kind, attr, safe, title, fix, controls in CHECKS:
        for res in state.get("cloud_resources") or []:
            if res["provider"] == provider and res["type"] == kind:
                out.append({"id": f"{cid}:{res['id']}", "check": cid, "severity": severity, "provider": provider,
                            "resource": res["id"], "title": title, "fix": fix, "controls": controls,
                            "status": "PASS" if res["attrs"].get(attr) == safe else "FAIL"})
    return out


def frameworks(state: dict, found: "list | None" = None) -> list:
    found = findings(state) if found is None else found
    last = state.get("compliance_checked", "")
    out = []
    for key, name in FRAMEWORKS:
        mapped = [f for f in found if key in f["controls"]]
        passed = sum(1 for f in mapped if f["status"] == "PASS")
        out.append({"id": key, "name": name, "passed": passed, "total": len(mapped),
                    "score_pct": round(100 * passed / len(mapped)) if mapped else 0, "last_check": last,
                    "failing_controls": sorted({f["controls"][key] for f in mapped if f["status"] == "FAIL"})})
    return out


def entitlements(state: dict) -> list:
    return [{**i, "unused": [p for p in i["granted"] if p not in i["used_90d"]]} for i in state.get("cloud_identities") or []]


# ── view ────────────────────────────────────────────────────────────────────

def view(state: dict, matcher) -> dict:
    logs = state.get("log_index") or []
    off = set(state.get("correlation_disabled") or [])
    rules, heat = [], {}
    for rule in corr.RULES:
        hits = [] if rule["id"] in off else corr.evaluate(rule, logs, matcher)
        rules.append({**rule, "enabled": rule["id"] not in off, "hits": hits})
        if hits:
            entry = heat.setdefault(rule["technique"], {"technique": rule["technique"], "count": 0, "rules": []})
            entry["count"] += sum(h["count"] for h in hits)
            entry["rules"].append(rule["id"])
    found = findings(state)
    return {
        "threat_map": threat_map(state), "heatmap": sorted(heat.values(), key=lambda e: e["technique"]), "feed": feed(state),
        "correlation": rules, "ueba": ueba(state), "flows": flows(state)[:200], "dns": dns_analytics(state),
        "findings": found, "frameworks": frameworks(state, found), "entitlements": entitlements(state),
    }


# ── actions ─────────────────────────────────────────────────────────────────

def _fail(message: str) -> dict:
    return {"ok": False, "error": message}


def _find(rows, key, value):
    return next((r for r in rows or [] if r.get(key) == value), None)


def _next_id(rows: list, prefix: str) -> str:
    return f"{prefix}-{len(rows) + 1001}"


def handle(state: dict, action: str, payload: dict, matcher) -> "dict | None":
    for key, value in seed().items():
        state.setdefault(key, copy.deepcopy(value))
    user = (state.get("session") or {}).get("user") or "analyst"

    if action in ("corr_toggle", "corr_promote", "corr_run"):
        rule = _find(corr.RULES, "id", payload.get("rule_id"))
        if not rule:
            return _fail(f"Unknown correlation rule {payload.get('rule_id')!r}")
        off = state["correlation_disabled"]
        if action == "corr_toggle":
            enabled = bool(payload.get("enabled"))
            if enabled and rule["id"] in off:
                off.remove(rule["id"])
            elif not enabled and rule["id"] not in off:
                off.append(rule["id"])
            return {"ok": True, "message": f"{rule['id']} {'enabled' if enabled else 'disabled'}"}
        if rule["id"] in off:
            return _fail(f"{rule['id']} is disabled")
        hits = corr.evaluate(rule, state.get("log_index") or [], matcher)
        if action == "corr_run":
            return {"ok": True, "message": f"{rule['id']}: {len(hits)} result(s)", "hits": hits}
        if state.get("graded"):
            return _fail("This lab grades the alerts it was given; rules cannot add new ones here")
        if not hits:
            return _fail(f"{rule['id']} has no results to raise an alert from")
        alert_id = f"AL-{rule['id']}"
        if _find(state.get("alerts"), "id", alert_id):
            return _fail(f"Alert {alert_id} already exists")
        first = hits[0]
        row = _find(state.get("log_index"), "id", (first["ids"] or [None])[0]) or {}
        state.setdefault("alerts", []).append({
            "id": alert_id, "title": rule["name"], "severity": rule["severity"], "asset": (first["hosts"] or [""])[0],
            "status": "new", "acknowledged": False, "source_ip": row.get("src_ip", ""), "technique": rule["technique"]})
        return {"ok": True, "message": f"Alert {alert_id} raised", "alert_id": alert_id}

    if action == "pam_request":
        target = _find(state["pam_targets"], "name", payload.get("target"))
        reason = str(payload.get("reason") or "").strip()
        if not target:
            return _fail(f"Unknown target {payload.get('target')!r}")
        if not reason:
            return _fail("A business reason is required")
        item = {"id": _next_id(state["pam_requests"], "REQ"), "user": user, "target": target["name"], "reason": reason[:300],
                "status": "Pending", "approver": "", "created": _now()}
        state["pam_requests"].append(item)
        return {"ok": True, "message": f"Access request {item['id']} submitted", "request": item}

    if action == "pam_decide":
        req = _find(state["pam_requests"], "id", payload.get("id"))
        approver = str(payload.get("approver") or "").strip()
        decision = payload.get("decision")
        if not req or req["status"] != "Pending":
            return _fail("There is no pending request with that id")
        if decision not in ("approve", "deny"):
            return _fail("decision must be approve or deny")
        if not approver:
            return _fail("Name the approver")
        if approver.lower() == req["user"].lower():
            return _fail("Dual control: a requester cannot approve their own request")
        req.update(status="Approved" if decision == "approve" else "Denied", approver=approver)
        return {"ok": True, "message": f"{req['id']} {req['status'].lower()} by {approver}", "request": req}

    if action == "start_pam_session":
        target = _find(state["pam_targets"], "name", payload.get("target"))
        if not target:
            return _fail(f"Unknown target {payload.get('target')!r}")
        req = next((r for r in state["pam_requests"] if r["target"] == target["name"] and r["user"] == user
                    and r["status"] == "Approved"), None)
        if target["dual_control"] and not req:
            return _fail(f"{target['name']} needs an approved access request before a session can start")
        if req:
            req["status"] = "Used"
        sessions = state.setdefault("pam_sessions", [])
        item = {"id": _next_id(sessions, "PSM"), "user": user, "target": target["name"], "protocol": target["protocol"],
                "status": "Active", "started": _now(), "request": req["id"] if req else "", "suspicious": 0,
                "recording": [{"time": _now(), "text": f"session opened to {target['name']} over {target['protocol']}"}]}
        sessions.insert(0, item)
        return {"ok": True, "message": f"PAM session {item['id']} started (recorded)", "session": item}

    if action in ("end_pam_session", "pam_command"):
        sess = _find(state.get("pam_sessions"), "id", payload.get("id"))
        if not sess:
            return _fail("PAM session not found")
        if sess.get("status") != "Active":
            return _fail(f"{sess['id']} has already ended")
        record = sess.setdefault("recording", [])
        if action == "end_pam_session":
            sess["status"] = "Ended"
            record.append({"time": _now(), "text": f"session terminated by {user}"})
            return {"ok": True, "message": f"Terminated {sess['id']}", "session": sess}
        command = str(payload.get("command") or "").strip()[:500]
        if not command:
            return _fail("Type a command to record")
        risky = bool(re.search(r"rm -rf|drop table|mimikatz|vssadmin|net user .*/add|chmod 777", command, re.I))
        record.append({"time": _now(), "text": command, "risky": risky})
        del record[:-200]
        sess["suspicious"] = int(sess.get("suspicious") or 0) + int(risky)
        return {"ok": True, "message": "Keystrokes recorded" + (" and flagged" if risky else ""), "session": sess}

    if action == "panos_cli":
        output, ok = panos.run(state["panos"], str(payload.get("line") or ""), user)
        return {"ok": ok, "save": True, "message": "firewall CLI", "output": output, **({} if ok else {"error": output})}

    if action == "start_pcap":
        expression = str(payload.get("filter") or "").strip()
        try:
            bpf(expression)
        except ValueError as exc:
            return _fail(str(exc))
        captures = state.setdefault("packet_captures", [])
        item = {"id": _next_id(captures, "PCAP"), "iface": payload.get("iface") or "ethernet1/1", "filter": expression,
                "status": "Capturing", "packets": 0, "bytes": 0, "rows": []}
        captures.insert(0, item)
        return {"ok": True, "message": f"Capture {item['id']} started", "pcap": item}

    if action == "stop_pcap":
        cap = _find(state.get("packet_captures"), "id", payload.get("id"))
        if not cap or cap.get("status") != "Capturing":
            return _fail("No running capture with that id")
        match = bpf(cap["filter"])
        hit = [f for f in flows(state) if match(f)]
        cap.update(status="Completed", packets=len(hit), bytes=sum(f["bytes"] for f in hit), rows=hit[:100])
        return {"ok": True, "message": f"Capture {cap['id']} stopped: {len(hit)} packets", "pcap": cap}

    if action == "cspm_remediate":
        finding = _find(findings(state), "id", payload.get("id"))
        if not finding:
            return _fail("Finding not found")
        if finding["status"] == "PASS":
            return _fail(f"{finding['id']} already passes")
        check = next(c for c in CHECKS if c[0] == finding["check"])
        _find(state["cloud_resources"], "id", finding["resource"])["attrs"][check[4]] = check[5]
        return {"ok": True, "message": f"{finding['fix']} on {finding['resource']}"}

    if action == "ciem_revoke":
        identity = _find(state["cloud_identities"], "name", payload.get("identity"))
        permission = payload.get("permission")
        if not identity or permission not in identity["granted"]:
            return _fail("That identity does not hold that permission")
        if permission in identity["used_90d"]:
            return _fail(f"{permission} was used in the last 90 days; removing it would break {identity['name']}")
        identity["granted"].remove(permission)
        return {"ok": True, "message": f"Removed {permission} from {identity['name']}"}

    if action == "run_compliance_check":
        state["compliance_checked"] = _now()
        return {"ok": True, "message": "Compliance assessment refreshed", "frameworks": frameworks(state)}

    return None

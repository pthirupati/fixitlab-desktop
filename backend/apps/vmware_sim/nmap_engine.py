"""
In-memory Nmap network-scanning simulator for training labs.

A MODEL of nmap over a simulated lab network: the learner types real nmap command lines (or builds one with the
chips), the model answers the way the Nmap reference guide says nmap would for the options it supports, and refuses
the options it does not (see `nmap_model.parse_options`). Nothing is ever sent to a real network.

  - Host discovery follows nmap's real default probes: ARP on the local LAN when privileged, ICMP echo + TCP 443 SYN +
    TCP 80 ACK + ICMP timestamp to remote hosts, TCP connect to 80/443 when not root; -Pn skips discovery.
  - Port states come from the target's packet filter: closed = a RST came back, filtered = a drop or an ICMP
    prohibited answer, open|filtered for UDP silence; -sS/-sT/-sU/-sA/-sI each behave as documented.
  - -sV identifies what really listens (a mislabelled service is only exposed this way), -O needs an open AND a
    closed port, NSE scripts report modelled facts or fail honestly.
  - Authorised scope, fragile hosts, an IDS and a maintenance-window budget turn careless scanning into failures.

A graded lab (`nmap_labs.LABS`) plants its own network and is judged on the EVIDENCE of scans actually run and the
findings the learner recorded, never on a flag the engine clears. Sessions live in the Django cache (Redis in
production) for multi-worker safety (SESSION_TTL=7200).
"""

from __future__ import annotations

import copy
import re
import shlex
import time
from typing import Any

from apps.labs.provisioner.simulation import sim_adapters, sim_store

from . import company_segment

from . import nmap_ext
from . import nmap_model as nm
from . import nmap_scan
from .nmap_labs import LABS
from .nmap_model import NmapError
from .nmap_v2_facades import apply_v2_action, ensure_v2, note_scan, v2_public

SESSION_TTL = 7200  # 2-hour TTL matching the other simulator engines

# Wall-clock delay (seconds) before a listener the learner starts/stops in the free-play sandbox is reflected.
PORT_TRANSITION_SECONDS = 8

SUBNET = "10.10.10.0/24"
GATEWAY = "10.10.10.1"

GRADED_REFUSAL = ("This lab is graded on what your scans actually found and what you recorded. Changing the target network "
                  "or resetting the lab is disabled here: a scanner does not administer the hosts it scans.")


def _session_key(session_id: str) -> str:
    return f"nmap_session:{session_id}"


def _load_session(session_id: str) -> dict | None:
    return sim_store.load(session_id, "nmap")


def _save_session(session_id: str, entry: dict) -> None:
    sim_store.save(session_id, "nmap", entry)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _now() -> float:
    return time.time()


_port = nm.port
_host = nm.host
_find_host = nm.find_host


def _find_port(host: dict, port: int, proto: str = "tcp") -> dict | None:
    for p in host.get("ports", []):
        if p["port"] == int(port) and p.get("proto", "tcp") == proto:
            return p
    return None


def _base_inventory() -> dict:
    """The free-play /24 (the sandbox used when a session has no graded lab)."""
    return {
        "subnet": SUBNET, "networks": [SUBNET], "gateway": GATEWAY, "scanner_ip": "10.10.10.250",
        "firewall": {"name": "edge-fw-01", "ip": "10.10.10.254",
                     "policy": "default-deny inbound; drops unsolicited SYN to protected hosts", "drops_icmp": True},
        "hosts": [
            _host("10.10.10.1", "gw.lab.local", "00:0c:29:3a:11:01", "Cisco Systems", "Cisco IOS 15.2", "ios",
                  [_port(22, "open", "ssh", "1.25", "Cisco SSH"), _port(80, "open", "http", "", "Cisco IOS httpd"),
                   _port(443, "closed", "https")]),
            _host("10.10.10.10", "web01.lab.local", "00:0c:29:3a:11:0a", "VMware, Inc.", "Ubuntu 22.04 (Linux 5.15)", "linux",
                  [_port(22, "open", "ssh", "8.9p1", "OpenSSH", extra="Ubuntu 3"), _port(80, "open", "http", "1.18.0", "nginx"),
                   _port(443, "open", "https", "1.18.0", "nginx", tunnel="ssl"), _port(3306, "closed", "mysql")]),
            _host("10.10.10.20", "db01.lab.local", "00:0c:29:3a:11:14", "VMware, Inc.", "Debian 12 (Linux 6.1)", "linux",
                  [_port(22, "open", "ssh", "9.2p1", "OpenSSH", extra="Debian 2"), _port(5432, "open", "postgresql", "15.3", "PostgreSQL DB"),
                   _port(8080, "closed", "http-proxy")], firewalled=True),
            _host("10.10.10.30", "win-app01.lab.local", "00:0c:29:3a:11:1e", "Microsoft Corp.", "Windows Server 2019", "windows",
                  [_port(135, "open", "msrpc", "", "Microsoft Windows RPC"), _port(139, "open", "netbios-ssn", "", "Microsoft Windows netbios-ssn"),
                   _port(445, "open", "microsoft-ds", "", "Windows Server 2019 microsoft-ds"),
                   _port(3389, "open", "ms-wbt-server", "", "Microsoft Terminal Services")]),
            _host("10.10.10.40", "bastion.lab.local", "00:0c:29:3a:11:28", "VMware, Inc.", "Alpine Linux 3.18", "linux",
                  [_port(22, "open", "ssh", "9.3", "OpenSSH", extra="Alpine"), _port(8443, "open", "https-alt", "2.8", "HAProxy")],
                  icmp_blocked=True),
            _host("10.10.10.99", "", "", "", "", "unknown", [], live=False),
        ],
    }


# ---------------------------------------------------------------------------
# Wall-clock port-state transitions (free-play sandbox only)
# ---------------------------------------------------------------------------

def _advance_ports(inv: dict, now: float | None = None) -> bool:
    now = _now() if now is None else now
    changed = False
    for host in inv.get("hosts", []):
        for port in host.get("ports", []):
            pending, eff = port.get("pending_state"), port.get("transition_at")
            if pending and eff is not None and now >= float(eff):
                port["state"] = pending
                port.pop("pending_state", None)
                port.pop("transition_at", None)
                changed = True
    return changed


def _schedule_port_transition(host: dict, port_num: int, target_state: str, now: float | None = None,
                              service: str = "") -> tuple[bool, str]:
    now = _now() if now is None else now
    target_state = "open" if str(target_state).lower() == "open" else "closed"
    port = _find_port(host, port_num)
    if port is None:
        if target_state == "closed":
            return False, f"port {port_num} is not listening on {host['ip']}"
        port = _port(int(port_num), "closed", service or nm.guess_service(int(port_num)))
        host.setdefault("ports", []).append(port)
    if port.get("pending_state") == target_state:
        return True, f"port {port_num} already transitioning to {target_state}"
    if port["state"] == target_state and not port.get("pending_state"):
        return True, f"port {port_num} is already {target_state}"
    port["pending_state"] = target_state
    port["transition_at"] = now + PORT_TRANSITION_SECONDS
    verb = "starting" if target_state == "open" else "stopping"
    return True, f"{verb} service on {host['ip']}:{port_num} — the port will read '{target_state}' on a re-scan in ~{PORT_TRANSITION_SECONDS}s"


# ---------------------------------------------------------------------------
# Session lifecycle
# ---------------------------------------------------------------------------

def _free_play_goal(state: dict) -> None:
    state["goal"] = {"kind": "live_hosts", "title": "Free-play scanning lab",
                     "require_live_ips": ["10.10.10.10"],
                     "objective": "No graded lab is attached to this session. Scan 10.10.10.0/24 to explore; Check passes once 10.10.10.10 has answered a scan."}


@sim_store.locked
def _ensure_session(session_id: str, scenario_slug: str = "") -> dict:
    key = str(session_id)
    entry = _load_session(key)
    if entry is None:
        state = {"inventory": _base_inventory(), "policy": {"sudo_allowed": True},
                 "discovered": {"live_hosts": {}, "ports": {}, "versions": {}, "os": {}, "scans": []},
                 "evidence": [], "findings": [], "incidents": [], "scope_violations": []}
        if LABS.has_lab(scenario_slug):
            LABS.setup_lab(state, scenario_slug)
        else:
            _free_play_goal(state)
        entry = {"session_id": key, "scenario_slug": scenario_slug, "state": state, "created_at": _now_iso()}
        _save_session(key, entry)
    if not entry["state"].get("graded"):
        company_segment.join_nmap(key, entry["state"])
    return entry


_ensure = _ensure_session


def _port_key(p: dict) -> str:
    """Knowledge keys: TCP ports keep the bare number (the capture simulator reads them); UDP gets a /udp suffix."""
    return f"{p['port']}" if p.get("proto", "tcp") == "tcp" else f"{p['port']}/udp"


@sim_store.locked
def get_state(session_id: str, scenario_slug: str = "") -> dict:
    entry = _ensure_session(session_id, scenario_slug)
    if _advance_ports(entry["state"]["inventory"]):
        _save_session(str(session_id), entry)
    ensure_v2(entry["state"])
    _save_session(str(session_id), entry)
    state = copy.deepcopy(entry["state"])
    inv = state["inventory"]
    disc = state.get("discovered", {})
    goal = state.get("goal", {})
    graded = bool(state.get("graded"))
    slug = state.get("lab_slug") or ""
    lab = LABS.lab_block(state, slug) if graded else None

    disc_hosts = []
    for ip, meta in sorted(disc.get("live_hosts", {}).items(), key=lambda kv: nm.ip_key(kv[0])):
        ports = []
        for pn, pd in disc.get("ports", {}).get(ip, {}).items():
            num, _, proto = pn.partition("/")
            ports.append({"port": int(num), "proto": proto or "tcp", **pd, "version": disc.get("versions", {}).get(ip, {}).get(pn, "")})
        ports.sort(key=lambda x: (x["proto"], x["port"]))
        disc_hosts.append({"ip": ip, "hostname": meta.get("hostname", ""), "mac": meta.get("mac", ""),
                           "os": disc.get("os", {}).get(ip, ""), "traceroute": v2_public(state)["traceroute_cache"].get(ip),
                           "ports": ports})
    live_total = sum(1 for h in inv["hosts"] if h.get("live"))
    open_found = sum(1 for ports in disc.get("ports", {}).values() for pd in ports.values() if pd.get("state") == "open")
    out = {
        "session_id": str(session_id),
        "scenario_slug": entry.get("scenario_slug") or scenario_slug,
        "inventory": {"subnet": inv["subnet"], "networks": inv.get("networks") or [inv["subnet"]], "gateway": inv["gateway"],
                      "scanner_ip": inv["scanner_ip"], "firewall": inv["firewall"],
                      "hosts_total": None if graded else live_total, "discovered_hosts": disc_hosts},
        "goal": goal, "graded": graded,
        "pending_transitions": [] if graded else [
            {"ip": h["ip"], "port": p["port"], "to": p.get("pending_state"), "service": p.get("service", "")}
            for h in inv["hosts"] for p in h.get("ports", []) if p.get("pending_state")],
        "scan_log": disc.get("scans", []), "events": disc.get("scans", []),
        "policy": {"sudo_allowed": (state.get("policy") or {}).get("sudo_allowed", True),
                   "budget_seconds": (state.get("policy") or {}).get("budget_seconds"),
                   "scan_seconds": state.get("scan_seconds", 0.0)},
        "scope": state.get("scope"), "scope_violations": state.get("scope_violations", []),
        "files": [{"name": k, "size": len(v)} for k, v in sorted((state.get("files") or {}).items())],
        "findings": state.get("findings", []), "incidents": state.get("incidents", []),
        "summary": {"hosts_discovered": len(disc.get("live_hosts", {})), "hosts_total": None if graded else live_total,
                    "open_ports_found": open_found, "versions_found": sum(len(v) for v in disc.get("versions", {}).values()),
                    "os_identified": len(disc.get("os", {})), "scans_run": len(disc.get("scans", [])),
                    "goal_title": goal.get("title", ""), "objective": goal.get("objective", "")},
        **v2_public(state),
    }
    if lab is not None:
        out["lab"] = lab
        out["lab_limitations"] = LABS.labs[slug]["limitations"]
        out["lab_ticket"] = LABS.labs[slug]["ticket"]
    return out


@sim_store.locked
def drop_session(session_id: str) -> None:
    sim_store.delete(session_id, "nmap")


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

_FINDING_STATES = ("open", "closed", "filtered", "unfiltered", "open|filtered", "closed|filtered", "up")


def _parse_command(raw: str) -> tuple[list[str], bool]:
    try:
        toks = shlex.split(str(raw or ""))
    except ValueError as exc:
        raise NmapError(f"could not parse the command line: {exc}")
    sudo = False
    if toks and toks[0] == "sudo":
        sudo, toks = True, toks[1:]
    if not toks or toks[0] != "nmap":
        raise NmapError(f"{toks[0] if toks else ''}: command not found. This console runs nmap commands only.")
    return toks[1:], sudo


def _shell_action(state: dict, raw: str) -> dict:
    """cat / ls / grep / wc / ndiff, and `nmap ... | grep ...` pipelines (the scan inside a pipeline is still recorded)."""
    files = state.setdefault("files", {})
    try:
        parts = nmap_ext.split_pipe(raw)
        initial, scan = None, None
        if parts and re.match(r"^(sudo\s+)?nmap\b", parts[0]):
            res = _scan_action(state, {"command": parts[0]})
            if not res.get("ok"):
                return res
            scan = res["scan"]
            initial = scan.get("stdout") or scan.get("normal_output") or scan["output"]
            parts = parts[1:]
            if not parts:
                return res
        text = nmap_ext.run_shell(" | ".join(parts), files, initial, state)
    except NmapError as exc:
        return {"ok": False, "error": str(exc)}
    log = state.setdefault("shell_log", [])
    log.append({"cmd": raw, "out": text[:4000], "files": sorted(files)})
    del log[:-60]
    return {"ok": True, "message": "ok", "scan": None, "shell_output": text, "command": raw}


def _scan_action(state: dict, payload: dict) -> dict:
    flags = payload.get("flags", payload.get("args", ""))
    sudo = bool(payload.get("sudo", False))
    targets = payload.get("targets") or payload.get("target") or ""
    raw = payload.get("command")
    if raw and (nmap_ext.is_shell(raw) or (nmap_ext.has_pipe(raw) and not re.match(r"^\s*(sudo\s+)?nmap\b[^|]*$", raw))):
        return _shell_action(state, raw)
    try:
        if raw:
            toks, sudo_cmd = _parse_command(raw)
            flags, targets, sudo = toks, "", sudo or sudo_cmd
        else:
            ports_spec = payload.get("ports")
            if ports_spec not in (None, ""):
                fl = list(flags) if isinstance(flags, (list, tuple)) else nm.tokenize(flags)
                if not any(f == "-p" or (f.startswith("-p") and len(f) > 2) for f in fl):
                    fl += ["-p", str(ports_spec)]
                flags = fl
        scan = nmap_scan.run_scan(state, targets, flags, sudo)
    except NmapError as exc:
        return {"ok": False, "error": str(exc)}
    if scan.get("stdout"):
        scan["normal_output"], scan["output"] = scan["output"], scan["stdout"]
    note_scan(state, scan)
    return {"ok": True, "message": scan["summary"], "scan": scan}


def _record_finding(state: dict, p: dict) -> dict:
    ip = str(p.get("host") or "").strip()
    proto = str(p.get("proto") or "tcp").lower()
    risk = str(p.get("risk") or "").lower()
    fstate = str(p.get("state") or "").lower().strip()
    service = str(p.get("service") or "").strip().lower()[:80]
    note = str(p.get("note") or "").strip()[:300]
    port_raw = p.get("port")
    if nm.find_host(state["inventory"], ip) is None and not nm.in_networks(ip, state["inventory"]):
        return {"ok": False, "error": f"'{ip}' is not an address on the lab network"}
    if risk not in nmap_scan.RISKS:
        return {"ok": False, "error": "choose a risk rating: " + ", ".join(nmap_scan.RISKS)}
    if proto not in ("tcp", "udp"):
        return {"ok": False, "error": "protocol must be tcp or udp"}
    has_port = port_raw not in (None, "")
    if has_port:
        try:
            port = int(port_raw)
        except (TypeError, ValueError):
            return {"ok": False, "error": "port must be a number"}
        if not 1 <= port <= 65535:
            return {"ok": False, "error": "port must be 1-65535"}
        fstate = fstate or "open"
        if fstate not in _FINDING_STATES or fstate == "up":
            return {"ok": False, "error": "state must be one of: open, closed, filtered, unfiltered, open|filtered, closed|filtered"}
        if not service:
            return {"ok": False, "error": "name the service you found on that port"}
        supported = any(
            (ev["hosts"].get(ip) or {}).get("ports", {}).get(f"{proto}/{port}", {}).get("state") == fstate
            or ((ev["hosts"].get(ip) or {}).get("default", {}).get(proto, {}).get("state") == fstate
                and (ev["hosts"].get(ip) or {}).get("default", {}).get(proto, {}).get("count") and nmap_scan.covers(ev, proto, port)
                and f"{proto}/{port}" not in (ev["hosts"].get(ip) or {}).get("ports", {}))
            for ev in state.get("evidence", []))
        if not supported:
            return {"ok": False, "error": f"No scan you ran reported {ip} {port}/{proto} as {fstate}. Scan it first, then record what you saw."}
        key = (ip, port, proto, fstate)
    else:
        port = None
        fstate = "up"
        if not any((ev["hosts"].get(ip) or {}).get("responded") for ev in state.get("evidence", [])):
            return {"ok": False, "error": f"No scan you ran got an answer from {ip}. Find the host first, then record it."}
        key = (ip, None, "", "up")
        if not service:
            service = "device"
    fl = state.setdefault("findings", [])
    fl[:] = [f for f in fl if (f["host"], f["port"], f["proto"] if f["port"] else "", f["state"]) != key]
    if len(fl) >= 40:
        return {"ok": False, "error": "finding list is full (40): remove some before adding more"}
    fid = int(state.get("finding_seq", 0)) + 1
    state["finding_seq"] = fid
    fl.append({"id": fid, "host": ip, "port": port, "proto": proto if has_port else "", "state": fstate, "service": service,
               "risk": risk, "note": note, "at": _now_iso()})
    return {"ok": True, "message": f"Finding #{fid} recorded: {ip}{':' + str(port) + '/' + proto if has_port else ''} {service} ({risk})"}


@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    """Interactive actions. The headline action is `scan` (an nmap run): {command} or {targets, flags, ports, sudo}.

    Others: record_finding / remove_finding (the report), traceroute, run_nse, compare actions; in the free-play
    sandbox also stop_service / start_service / reset (refused in graded labs).
    """
    payload = payload or {}
    entry = _load_session(str(session_id))
    if not entry:
        return {"ok": False, "error": "Nmap session not found"}
    state = entry["state"]
    company_segment.join_nmap(str(session_id), state)
    inv = state["inventory"]
    graded = bool(state.get("graded"))
    _advance_ports(inv)

    if action == "scan":
        res = _scan_action(state, payload)
        _save_session(str(session_id), entry)
        return res

    if action == "traceroute":
        ip = (payload.get("ip") or payload.get("target") or "").strip()
        if not ip:
            return {"ok": False, "error": "target IP required"}
        res = _scan_action(state, {"command": f"nmap -sn -Pn --traceroute {ip}", "sudo": bool(payload.get("sudo"))})
        _save_session(str(session_id), entry)
        if res.get("ok"):
            hops = next((h.get("traceroute") for h in res["scan"]["hosts"] if h["ip"] == ip), None)
            return {**res, "message": f"Traceroute to {ip} complete", "traceroute": hops}
        return res

    if action == "run_nse":
        ip = (payload.get("ip") or payload.get("target") or "").strip()
        script = (payload.get("script") or payload.get("name") or "http-title").strip()
        if not ip:
            return {"ok": False, "error": "target IP required"}
        known = state.get("discovered", {}).get("ports", {}).get(ip, {})
        open_ports = sorted(int(k.split("/")[0]) for k, v in known.items() if v.get("state") == "open" and "/" not in k)
        if not open_ports:
            return {"ok": False, "error": f"No open TCP ports are known on {ip}: scan it first, then run scripts against what you found."}
        res = _scan_action(state, {"command": f"nmap -sT -sV -Pn -p {','.join(map(str, open_ports))} --script {script} {ip}"})
        _save_session(str(session_id), entry)
        return res

    if action == "read_file":
        name = str(payload.get("name") or "")
        files = state.get("files") or {}
        if name not in files:
            return {"ok": False, "error": f"{name}: No such file or directory"}
        return {"ok": True, "name": name, "content": files[name]}

    if action == "record_finding":
        res = _record_finding(state, payload)
        if res.get("ok"):
            _save_session(str(session_id), entry)
        return res

    if action == "remove_finding":
        fid = payload.get("id")
        before = len(state.get("findings", []))
        state["findings"] = [f for f in state.get("findings", []) if str(f["id"]) != str(fid)]
        if len(state["findings"]) == before:
            return {"ok": False, "error": f"no finding #{fid}"}
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"Finding #{fid} removed"}

    if action in ("stop_service", "close_port", "start_service", "open_port", "reset"):
        if graded:
            return {"ok": False, "error": GRADED_REFUSAL}
    if action in ("stop_service", "close_port", "start_service", "open_port"):
        ip = payload.get("ip") or payload.get("target")
        host = _find_host(inv, ip) if ip else None
        if not host:
            return {"ok": False, "error": f"host {ip} not found on {inv['subnet']}"}
        port_num = payload.get("port")
        if port_num in (None, ""):
            return {"ok": False, "error": "a port is required"}
        closing = action in ("stop_service", "close_port")
        ok, msg = _schedule_port_transition(host, int(port_num), "closed" if closing else "open", service=payload.get("service", ""))
        _save_session(str(session_id), entry)
        return {"ok": ok, "message": msg} if ok else {"ok": False, "error": msg}

    if action == "reset":
        state["discovered"] = {"live_hosts": {}, "ports": {}, "versions": {}, "os": {}, "scans": []}
        state["evidence"], state["findings"], state["compare_baseline"], state["compare_last"] = [], [], None, None
        _save_session(str(session_id), entry)
        return {"ok": True, "message": "Discovery state reset"}

    v2 = apply_v2_action(state, action, payload)
    if v2 is not None:
        if v2.get("ok"):
            _save_session(str(session_id), entry)
        return v2
    return {"ok": False, "error": f"unknown action: {action}"}


# ---------------------------------------------------------------------------
# Grading
# ---------------------------------------------------------------------------

@sim_store.locked
def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    entry = _load_session(str(session_id)) or _ensure_session(session_id, scenario_slug)
    state = entry["state"]
    return LABS.task_results(state, state.get("lab_slug") or scenario_slug)


def validate_nmap_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return False, "This lab has no per-task checks"
    for r in results:
        if r["id"] == task_id:
            return (True, f"Done: {r['text']}") if r["done"] else (False, r["detail"] or f"Not done yet: {r['text']}")
    return False, f"Unknown task '{task_id}'"


@sim_store.locked
def validate_nmap_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    entry = _load_session(str(session_id)) or _ensure_session(session_id, scenario_slug)
    state = entry["state"]
    verdict = LABS.validate(state, state.get("lab_slug") or scenario_slug)
    if verdict is not None:
        return verdict
    if scenario_slug and not state.get("graded"):
        return False, "This scenario has no graded checks in the Nmap lab (it was a template clone and has been retired)."
    goal = state.get("goal") or {}
    if goal.get("kind") == "live_hosts":
        found = set(state.get("discovered", {}).get("live_hosts", {}).keys())
        missing = [ip for ip in goal.get("require_live_ips", []) if ip not in found]
        if missing:
            return False, "Free-play check: scan the network until " + ", ".join(missing) + " answers"
        return True, "Free-play check passed: 10.10.10.10 answered a scan"
    return False, "No validation goal configured for this scenario"


sim_store.register("nmap", prefix="nmap_session", ttl=SESSION_TTL, drop=drop_session,
                   resources=sim_adapters.nmap)

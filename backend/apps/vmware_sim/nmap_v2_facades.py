"""Nmap V2 panels — NSE catalogue, scan comparison, last script results and traceroutes.

Everything here is derived from the scans the learner actually ran (the evidence list in session state) or from the
scripts the model really implements (`nmap_scan.NSE`); nothing is invented for display.
Learner language: Lab Environment / Lab Server — never Simulation/Sandbox/Mock.
"""

from __future__ import annotations

from datetime import datetime, timezone

from . import nmap_ext, nmap_scan

_DESC = {
    "http-title": "Shows the title of the default web page",
    "http-server-header": "Reads the HTTP Server header",
    "ssl-cert": "Retrieves a TLS certificate: subject, issuer, validity dates",
    "ssh-hostkey": "Shows the SSH host keys",
    "banner": "Grabs the service banner",
    "ftp-anon": "Checks whether the FTP server allows anonymous login",
    "smb-os-discovery": "Learns the OS, computer and domain name over SMB",
    "smb-vuln-ms17-010": "Checks for the MS17-010 SMBv1 remote code execution flaw",
    "smb-vuln-regsvc-dos": "Checks a legacy Windows regsvc crash. INTRUSIVE: can take the service down",
    "ssl-heartbleed": "Checks for the OpenSSL Heartbleed flaw",
    "snmp-info": "Reads basic SNMP system information (UDP 161, community public)",
}


_DESC.update(nmap_ext.DESC_EXT)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ensure_v2(state: dict) -> None:
    state.setdefault("compare_baseline", None)
    state.setdefault("compare_last", None)
    state.setdefault("evidence", [])


def nse_catalog() -> list[dict]:
    return [{"name": n, "categories": list(s["cats"]), "desc": _DESC.get(n, ""), "intrusive": bool(s.get("intrusive"))}
            for n, s in sorted(nmap_scan.NSE.items())]


def note_scan(state: dict, scan: dict) -> None:
    state["compare_last"] = {
        "at": _now(), "command": scan.get("command"), "hosts_up": scan.get("hosts_up"),
        "addresses_scanned": scan.get("addresses_scanned"),
        "open_ports": sum(1 for h in scan.get("hosts") or [] for p in h.get("ports") or [] if p.get("state") == "open"),
        "host_ips": sorted(h["ip"] for h in scan.get("hosts") or [] if h.get("responded")),
    }


def _snapshot(state: dict) -> dict:
    disc = state.get("discovered") or {}
    return {"at": _now(), "command": "(discovery snapshot)", "hosts_up": len(disc.get("live_hosts") or {}),
            "open_ports": sum(1 for ports in (disc.get("ports") or {}).values() for pd in ports.values()
                              if (pd or {}).get("state") == "open"),
            "host_ips": sorted((disc.get("live_hosts") or {}).keys())}


def apply_v2_action(state: dict, action: str, payload: dict | None = None) -> dict | None:
    ensure_v2(state)
    if action == "save_compare_baseline":
        state["compare_baseline"] = dict(state.get("compare_last") or _snapshot(state))
        return {"ok": True, "message": "Compare baseline saved", "baseline": state["compare_baseline"]}
    if action == "compare_scans":
        base = state.get("compare_baseline") or {}
        cur = state.get("compare_last") or _snapshot(state)
        b, c = set(base.get("host_ips") or []), set(cur.get("host_ips") or [])
        return {"ok": True, "message": "Scan compare ready",
                "compare": {"new_hosts": sorted(c - b), "missing_hosts": sorted(b - c),
                            "open_ports_delta": int(cur.get("open_ports") or 0) - int(base.get("open_ports") or 0),
                            "baseline": base, "current": cur}}
    return None


def v2_public(state: dict) -> dict:
    ensure_v2(state)
    results, trace = [], {}
    for ev in state.get("evidence") or []:
        for ip, h in (ev.get("hosts") or {}).items():
            for sc in h.get("scripts") or []:
                results.append({"id": f"nse-{ev['seq']}-{ip}-{sc['id']}-{sc['port']}", "host": ip, "script": sc["id"],
                                "port": f"{sc['port']}/{sc['proto']}", "output": "\n".join(sc["output"]), "at": ev.get("time")})
            if h.get("trace"):
                trace[ip] = h["trace"]
    return {"nse_catalog": nse_catalog(), "nse_results": results[-20:], "traceroute_cache": trace,
            "compare_baseline": state.get("compare_baseline"), "compare_last": state.get("compare_last")}

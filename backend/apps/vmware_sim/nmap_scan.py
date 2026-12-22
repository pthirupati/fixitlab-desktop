"""The scan model: host discovery, TCP/UDP/ACK/idle port scans, -sV, -O, NSE scripts, traceroute, timing side effects.

`run_scan(state, targets, flags, sudo)` mutates the session state (evidence, discovery knowledge, incidents, scope
violations, simulated scan seconds) and returns a result dict carrying the nmap-format `output` text. Every
behaviour follows the Nmap reference guide for the options in `nmap_model.parse_options`; anything else is refused.
Nothing here touches a network: the "targets" are dictionaries.
"""

from __future__ import annotations

import re
import time
from collections import Counter

from . import nmap_ext as ext
from . import nmap_model as nm
from .nmap_model import NmapError

PRIV_MSG = "You requested a scan type which requires root privileges.\nQUITTING!"
OS_PRIV_MSG = "TCP/IP fingerprinting (for OS scan) requires root privileges.\nQUITTING!"
RISKS = ("informational", "low", "medium", "high", "critical")


def _today():
    return time.gmtime()


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ---------------------------------------------------------------------------
# NSE scripts (a small, honest catalogue; everything else fails loudly)
# ---------------------------------------------------------------------------

def _cert_dates(days_left: int) -> tuple[str, str]:
    now = time.time()
    fmt = "%Y-%m-%dT%H:%M:%S"
    return (time.strftime(fmt, time.gmtime(now + (days_left - 365) * 86400)),
            time.strftime(fmt, time.gmtime(now + days_left * 86400)))


def _s_http_title(h, p, ctx):
    d = p.get("data") or {}
    return [d.get("http_title") or "(no title found)"] if (p.get("service") or "").startswith("http") else None


def _s_http_server_header(h, p, ctx):
    d = p.get("data") or {}
    return [d["server_header"]] if d.get("server_header") else None


def _s_ssl_cert(h, p, ctx):
    c = (p.get("data") or {}).get("cert")
    if not c:
        return None
    nb, na = _cert_dates(int(c.get("days_left", 200)))
    out = [f"Subject: commonName={c['cn']}"]
    if c.get("sans"):
        out.append("Subject Alternative Name: " + ", ".join(f"DNS:{s}" for s in c["sans"]))
    out += [f"Issuer: commonName={c.get('issuer', c['cn'])}", f"Public Key type: rsa", f"Public Key bits: {c.get('bits', 2048)}",
            f"Signature Algorithm: {c.get('sig', 'sha256WithRSAEncryption')}", f"Not valid before: {nb}", f"Not valid after:  {na}"]
    return out


def _s_ssh_hostkey(h, p, ctx):
    keys = (p.get("data") or {}).get("ssh_hostkeys")
    return [f"{k['bits']} {k['fp']} ({k['type']})" for k in keys] if keys else None


def _s_banner(h, p, ctx):
    b = (p.get("data") or {}).get("banner")
    return [b] if b else None


def _s_ftp_anon(h, p, ctx):
    d = p.get("data") or {}
    if d.get("ftp_anon"):
        return ["Anonymous FTP login allowed (FTP code 230)"] + [f"-rw-r--r--   1 ftp  ftp  {n}" for n in d.get("ftp_files", [])]
    return None


def _s_smb_os(h, p, ctx):
    s = h.get("smb")
    if not s:
        return None
    return [f"OS: {s['os']}", f"Computer name: {s['computer']}", f"NetBIOS computer name: {s['computer'].upper()}\\x00",
            f"Domain name: {s.get('domain', 'WORKGROUP')}", "System time: (lab clock)"]


def _s_smb_ms17(h, p, ctx):
    s = h.get("smb") or {}
    if "ms17-010" in (s.get("vulns") or []):
        return ["VULNERABLE:", "Remote Code Execution vulnerability in Microsoft SMBv1 servers (ms17-010)",
                "  State: VULNERABLE", "  IDs:  CVE:CVE-2017-0143", "  Risk factor: HIGH"]
    return None


def _s_smb_regsvc(h, p, ctx):
    s = h.get("smb") or {}
    if "regsvc-dos" in (s.get("vulns") or []):
        return ["VULNERABLE:", "Microsoft Windows system vulnerable to denial of service (regsvc null dereference)",
                "  State: VULNERABLE", "  The service has crashed."]
    return None


def _s_heartbleed(h, p, ctx):
    if "heartbleed" in ((p.get("data") or {}).get("vulns") or []):
        return ["VULNERABLE:", "The Heartbleed Bug is a serious vulnerability in OpenSSL (CVE-2014-0160)", "  State: VULNERABLE"]
    return None


def _s_snmp_info(h, p, ctx):
    d = (p.get("data") or {}).get("snmp")
    if not d:
        return None
    return [f"enterprise: {d['enterprise']}", f"sysDescr: {d['descr']}", f"community: {d['community']}"]


_HTTP = ("http", "https", "http-proxy", "http-alt", "https-alt")
NSE = {
    "http-title": {"cats": ("default", "discovery", "safe"), "svc": _HTTP, "fn": _s_http_title},
    "http-server-header": {"cats": ("discovery", "safe"), "svc": _HTTP, "fn": _s_http_server_header},
    "ssl-cert": {"cats": ("default", "safe", "discovery"), "svc": ("https", "https-alt", "imaps", "pop3s", "smtps", "ldaps", "http", "ssh"),
                 "ssl": True, "fn": _s_ssl_cert},
    "ssh-hostkey": {"cats": ("default", "safe", "discovery"), "svc": ("ssh",), "fn": _s_ssh_hostkey},
    "banner": {"cats": ("discovery", "safe"), "svc": None, "fn": _s_banner},
    "ftp-anon": {"cats": ("default", "auth", "safe"), "svc": ("ftp",), "fn": _s_ftp_anon},
    "smb-os-discovery": {"cats": ("default", "discovery", "safe"), "svc": ("microsoft-ds", "netbios-ssn"), "fn": _s_smb_os},
    "smb-vuln-ms17-010": {"cats": ("vuln", "safe"), "svc": ("microsoft-ds",), "fn": _s_smb_ms17},
    "smb-vuln-regsvc-dos": {"cats": ("vuln", "intrusive", "dos"), "svc": ("microsoft-ds", "netbios-ssn"), "fn": _s_smb_regsvc,
                            "intrusive": True},
    "ssl-heartbleed": {"cats": ("vuln", "safe"), "svc": ("https", "https-alt", "imaps", "pop3s", "smtps", "http"), "ssl": True,
                       "fn": _s_heartbleed},
    "snmp-info": {"cats": ("default", "version"), "svc": ("snmp",), "proto": "udp", "fn": _s_snmp_info},
}
NSE.update(ext.NSE_EXT)
_REAL_UNMODELLED = set(ext.UNMODELLED)
_CATEGORIES = {"auth", "broadcast", "brute", "default", "discovery", "dos", "exploit", "external", "fuzzer", "intrusive",
               "malware", "safe", "version", "vuln"}


def resolve_scripts(o: dict) -> list[str]:
    names: list[str] = []
    wanted = list(o["scripts"]) + (["default"] if o["default_scripts"] else [])
    for w in wanted:
        if w == "all":
            raise NmapError("--script all is not supported by this lab environment: it would run every script, including intrusive ones")
        if w in NSE:
            names.append(w)
        elif w in _REAL_UNMODELLED:
            raise NmapError(f"NSE: script '{w}' exists in real Nmap but is not modelled by this lab environment, "
                            "so the lab will not invent output for it. Modelled scripts: " + ", ".join(sorted(NSE)))
        elif w in _CATEGORIES or "*" in w or "?" in w or any(c in w for c in " ()"):
            members = ext.select_scripts(w, NSE, _CATEGORIES)
            if not members:
                if w in _CATEGORIES:
                    raise NmapError(f"NSE: the '{w}' category has no scripts modelled in this lab environment "
                                    "(real nmap would run some). Name a modelled script instead.")
                raise NmapError(f"NSE: no modelled script matches '{w}'. Modelled scripts: " + ", ".join(sorted(NSE)))
            names.extend(members)
        else:
            raise NmapError("NSE: failed to initialize the script engine:\n"
                            f"/usr/bin/../share/nmap/nse_main.lua:829: '{w}' did not match a category, filename, or directory\n"
                            "stack traceback: ...\nQUITTING!")
    return list(dict.fromkeys(names))


# ---------------------------------------------------------------------------
# Scope, scanner source
# ---------------------------------------------------------------------------

def scope_allowed(state: dict) -> set[str] | None:
    sc = state.get("scope")
    if not sc:
        return None
    inv = state["inventory"]
    allowed: set[str] = set()
    for s in sc.get("include", []):
        allowed.update(nm.expand_spec(s, inv))
    for s in sc.get("exclude", []):
        allowed.difference_update(nm.expand_spec(s, inv))
    return allowed


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def _tcp_reply(h: dict, port_no: int, src: str, unpriv: bool):
    """Response of a host to one TCP SYN probe: (kind, reason) or None for silence."""
    act = nm.fw_action(h, "tcp", port_no, src)
    if act != "allow":
        return None
    p = next((x for x in h["ports"] if x["port"] == port_no and x.get("proto", "tcp") == "tcp"), None)
    if p and p["state"] == "open":
        return "up", "syn-ack"
    return "up", "conn-refused" if unpriv else "reset"


def discover(inv: dict, ip: str, o: dict, src: str, blocked: bool) -> tuple[bool, bool, str]:
    """-> (up, assumed, reason). `assumed` is True for -Pn hosts nothing answered."""
    h = nm.find_host(inv, ip)
    live = bool(h and h.get("live")) and not blocked
    if o["pn"]:
        return True, not live, "user-set"
    if not live:
        return False, False, "no-response"
    priv = o["sudo"]
    if priv and nm.is_local(ip, inv):
        return True, False, "nd-response" if ":" in ip else "arp-response"
    probes = [p for p in o["probes"] if p[0] != "PR"]
    if not probes:
        probes = ([("PE", []), ("PS", [443]), ("PA", [80]), ("PP", [])] if priv else [("PS", [80]), ("PS", [443])])
    fw = nm.host_fw(h)
    for kind, plist in probes:
        if kind in ("PE", "PP") and priv and fw["icmp"] == "allow":
            return True, False, "echo-reply" if kind == "PE" else "timestamp-reply"
        if kind == "PS":
            for pn in plist:
                r = _tcp_reply(h, pn, src, not priv)
                if r:
                    return True, False, r[1]
        if kind == "PA" and priv and not fw["stateful"]:
            for pn in plist:
                if nm.fw_action(h, "tcp", pn, src) == "allow":
                    return True, False, "reset"
        if kind == "PA" and not priv:  # unprivileged -PA falls back to a connect() probe
            for pn in plist:
                r = _tcp_reply(h, pn, src, True)
                if r:
                    return True, False, r[1]
        if kind == "PU" and priv:
            for pn in plist:
                if nm.fw_action(h, "udp", pn, src) == "allow" and not any(
                        x["port"] == pn and x.get("proto") == "udp" and x["state"] == "open" for x in h["ports"]):
                    return True, False, "port-unreach"
    return False, False, "no-response"


# ---------------------------------------------------------------------------
# Port states
# ---------------------------------------------------------------------------

def _state_tcp(h: dict, p: dict | None, port_no: int, kind: str, src: str, timing: int, sport: int | None = None) -> tuple[str, str]:
    act = nm.fw_action(h, "tcp", port_no, src, sport)
    fw = nm.host_fw(h)
    if kind in ("F", "N", "X"):
        # FIN / NULL / Xmas probes carry no SYN: a stateful filter drops them as out-of-state packets, a stateless one
        # lets them reach the stack. RFC 793 stacks answer RST on closed ports and stay silent on open ones; Windows
        # (and other stacks that ignore RFC 793) answer RST everywhere.
        if fw["stateful"] or act == "drop":
            return "open|filtered", "no-response"
        if act == "reject":
            return "filtered", "admin-prohibited"
        if h.get("rfc793") is False or h.get("os_family") == "windows":
            return "closed", "reset"
        if p and p["state"] == "open":
            return "open|filtered", "no-response"
        return "closed", "reset"
    if kind == "W":
        if fw["stateful"] or act == "drop":
            return "filtered", "no-response"
        if act == "reject":
            return "filtered", "admin-prohibited"
        if p and p["state"] == "open" and h.get("window_quirk"):
            return "open", "reset"
        return "closed", "reset"
    if kind == "A":
        if fw["stateful"] and act != "allow":
            return "filtered", "no-response"
        if fw["stateful"]:
            return "filtered", "no-response"  # a stateful filter drops an ACK that belongs to no connection
        return ("unfiltered", "reset") if act == "allow" else ("filtered", "admin-prohibited" if act == "reject" else "no-response")
    if act == "drop":
        return "filtered", "no-response"
    if act == "reject":
        return "filtered", "admin-prohibited"
    if p and p["state"] == "open":
        if p.get("flaky") and timing >= 5:
            return "filtered", "no-response"
        return "open", "syn-ack"
    return "closed", "conn-refused" if kind == "T" else "reset"


def _state_udp(h: dict, p: dict | None, port_no: int, src: str, version: bool) -> tuple[str, str]:
    act = nm.fw_action(h, "udp", port_no, src)
    if act == "reject":
        return "filtered", "admin-prohibited"
    if act == "drop":
        return "open|filtered", "no-response"
    if p and p["state"] == "open":
        if p.get("replies") or version:
            return "open", "udp-response"
        return "open|filtered", "no-response"
    if h.get("icmp_unreach", True) is False:
        return "open|filtered", "no-response"
    return "closed", "port-unreach"


def _probe_ports(o: dict, proto: str) -> frozenset | set:
    if o["ports"] is not None and o["ports"].get(proto) is not None:
        return o["ports"][proto]
    if o["ports"] is not None and o["ports"].get("explicit_proto"):
        return set()
    if o["ports"] is not None:
        return set()
    rank = nm.TOP_TCP if proto == "tcp" else nm.TOP_UDP
    if o["top"]:
        return set(rank[:o["top"]])
    if o["fast"]:
        return set(rank[:100])
    return nm.DEFAULT_TCP if proto == "tcp" else nm.DEFAULT_UDP


def _fmt_version(p: dict) -> str:
    prod, ver, extra = (p.get("product") or "").strip(), (p.get("version") or "").strip(), (p.get("extra") or "").strip()
    s = ver if (prod and prod.lower() in ver.lower()) else f"{prod} {ver}".strip()
    return f"{s} ({extra})" if (extra and s) else s


def _versioned(p: dict, o: dict, proto_open: bool) -> dict:
    """-sV on one open port: what service it really is, if the probe intensity is high enough to recognise it."""
    need = int(p.get("intensity", 7))
    if o["intensity"] < need:
        return {"service": "unknown", "product": "", "version": "", "tunnel": "", "unrecognised": True}
    svc = p["service"]
    return {"service": svc, "product": p.get("product", ""), "version": _fmt_version(p), "tunnel": p.get("tunnel", ""),
            "unrecognised": False}


_TCP_KINDS = ("S", "T", "A", "I", "F", "N", "X", "W")
_RAW_KINDS = ("S", "A", "U", "I", "F", "N", "X", "W")


def scan_ports_for_host(h: dict | None, o: dict, kinds: list[str], src: str, zombie: str | None) -> dict:
    """Run the port-scan phase against one host. -> {proto: {obs, default, count}, ...} (obs keyed by port number)."""
    out: dict = {}
    ghost = h or {"ip": "", "ports": [], "live": False, "fw": {"tcp": {"default": "drop"}, "udp": {"default": "drop"}, "icmp": "drop"}}
    for proto in ("tcp", "udp"):
        if proto == "tcp":
            tcp_kind = next((k for k in kinds if k in _TCP_KINDS), None)
            if tcp_kind is None:
                continue
        elif "U" not in kinds:
            continue
        probed = _probe_ports(o, proto)
        if not probed:
            continue
        known = {p["port"]: p for p in ghost["ports"] if p.get("proto", "tcp") == proto}
        for k in (nm.host_fw(ghost)[proto]).keys():
            if k.isdigit() and int(k) not in known:
                known[int(k)] = None
        obs: dict[int, tuple[str, str]] = {}
        for pn, p in known.items():
            if pn not in probed:
                continue
            if proto == "udp":
                obs[pn] = _state_udp(ghost, p, pn, src, o["version"])
            elif tcp_kind == "I":
                act = nm.fw_action(ghost, "tcp", pn, zombie or src)
                obs[pn] = ("open", "ipid-delta") if (act == "allow" and p and p["state"] == "open") else ("closed|filtered", "no-ipid-change")
            else:
                obs[pn] = _state_tcp(ghost, p, pn, tcp_kind, src, o["timing"], None if tcp_kind == "T" else o.get("sport"))
        if proto == "udp":
            dflt = _state_udp(ghost, None, -1, src, False)
        elif tcp_kind == "I":
            dflt = ("closed|filtered", "no-ipid-change")
        else:
            dflt = _state_tcp(ghost, None, -1, tcp_kind, src, o["timing"], None if tcp_kind == "T" else o.get("sport"))
        out[proto] = {"obs": obs, "default": dflt, "count": len(probed), "kind": tcp_kind if proto == "tcp" else "U",
                      "default_count": len(probed) - len(obs)}
    return out


# ---------------------------------------------------------------------------
# Timing model (simulated wall-clock seconds; nothing here sleeps)
# ---------------------------------------------------------------------------

_SERIAL_DELAY = {0: 300.0, 1: 15.0, 2: 0.4}
_PARALLEL_COST = {3: 0.0025, 4: 0.0012, 5: 0.0006}
_UDP_COST = {0: 300.0, 1: 15.0, 2: 0.4, 3: 1.0, 4: 0.6, 5: 0.3}
_FILTER_PENALTY = {3: 8.0, 4: 4.0, 5: 2.0}


def estimate_seconds(o: dict, n_addr: int, hosts_scanned: list[dict]) -> float:
    t = o["timing"]
    secs = 0.5 + 0.015 * n_addr
    for hs in hosts_scanned:
        for proto, r in hs["ports"].items():
            cnt = r["count"]
            if proto == "udp":
                secs += cnt * _UDP_COST[t] * (1.0 if hs.get("ratelimit", True) else 0.15)
                continue
            if t in _SERIAL_DELAY and not o.get("min_rate"):
                secs += cnt * max(_SERIAL_DELAY[t], o.get("scan_delay") or 0.0)
            else:
                tt = max(t, 3)
                filt = sum(1 for s, _ in r["obs"].values() if s == "filtered") + (r["default_count"] if r["default"][0] == "filtered" else 0)
                retries = o.get("max_retries")
                rf = 1.0 if retries is None else (retries + 1) / ({3: 10, 4: 6, 5: 2}[tt] + 1)
                secs += cnt / ext.effective_pps(o) * (1 + _FILTER_PENALTY[tt] * rf * (filt / max(cnt, 1)))
        secs += hs.get("fixed", 0.0)
        secs += hs.get("open_versioned", 0) * 0.8 + (2.5 if hs.get("os") else 0) + hs.get("script_runs", 0) * 1.2 + (0.6 if hs.get("traced") else 0)
    return round(secs, 2)


# ---------------------------------------------------------------------------
# The scan
# ---------------------------------------------------------------------------

def _latency(ip: str) -> str:
    return f"{0.0002 + (nm.ip_key(ip) % 60) / 100000:.5f}s"


def _tally_lines(proto: str, tally: Counter) -> str:
    parts = [f"{n} {state} {proto} ports ({reason})" for (state, reason), n in sorted(tally.items(), key=lambda kv: -kv[1])]
    return ", ".join(parts)


def _read_list(state: dict, name: str | None, what: str) -> list[str]:
    if not name:
        return []
    files = state.get("files") or {}
    if name not in files:
        raise NmapError(f"Failed to open {what} file {name} for reading")
    out: list[str] = []
    for line in files[name].splitlines():
        line = line.split("#", 1)[0]
        out.extend(line.split())
    return out


def _list_scan(state: dict, inv: dict, ips: list[str], o: dict, specs: list[str]) -> dict:
    """-sL: print the targets and their reverse-DNS names. No probe leaves the scanner, so scope is not touched."""
    state["scan_seq"] = int(state.get("scan_seq", 0)) + 1
    seq = state["scan_seq"]
    names = {}
    for ip in ips:
        h = nm.find_host(inv, ip)
        names[ip] = (h or {}).get("hostname", "") if not o["no_dns"] else ""
    cmd = format_command(o, specs, False)
    ts = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    lines = [f"Starting Nmap {nm.NMAP_VERSION} ( https://nmap.org ) at {ts}"]
    for ip in ips:
        lines.append(f"Nmap scan report for {names[ip]} ({ip})" if names[ip] else f"Nmap scan report for {ip}")
    secs = round(0.2 + 0.004 * len(ips), 2)
    summary = f"Nmap done: {len(ips)} IP address{'es' if len(ips) != 1 else ''} (0 hosts up) scanned in {secs:.2f} seconds"
    lines.append(summary)
    state["scan_seconds"] = round(float(state.get("scan_seconds", 0.0)) + secs, 2)
    scan = {"command": cmd, "seq": seq, "scan_type": "list_scan", "hosts": [], "hosts_up": 0, "addresses_scanned": len(ips),
            "warning": None, "scope_warnings": [], "summary": summary, "caps": {"list_scan": True}, "sudo": False, "duration": secs,
            "timing": o["timing"], "port_count": 0, "host_count": len(ips), "incidents": [], "zombie": "",
            "listed": [{"ip": ip, "hostname": names[ip]} for ip in ips], "output": "\n".join(lines)}
    evidence = {"seq": seq, "command": cmd, "sudo": False, "kinds": ["list"], "ping_only": False, "list_scan": True, "pn": False,
                "timing": o["timing"], "version": False, "intensity": o["intensity"], "os": False, "scripts": [], "reason": False,
                "traceroute": False, "probes": [], "targets": ips, "hosts": {}, "ports": {}, "duration": secs, "zombie": None,
                "scope_ok": True, "time": _now_iso(), "listed": names, "opts": _opts_summary(o)}
    _finish_outputs(state, o, scan, evidence)
    state.setdefault("evidence", []).append(evidence)
    del state["evidence"][:-150]
    return scan


def _opts_summary(o: dict) -> dict:
    return {k: o.get(k) for k in ("frag", "mtu", "data_length", "decoys", "sport", "min_rate", "max_rate", "max_retries", "host_timeout",
                                  "scan_delay", "packet_trace", "ipv6", "input_list", "exclude_file", "script_args", "exclude",
                                  "osscan_limit", "open_only", "top", "fast", "outputs")} | {"pps": round(ext.effective_pps(o), 2)}


def _finish_outputs(state: dict, o: dict, scan: dict, evidence: dict) -> None:
    files = ext.output_files(o["outputs"], scan)
    if files:
        state.setdefault("files", {}).update(files)
        scan["saved"] = sorted(files)
    out = ext.stdout_text(o["outputs"], scan)
    if out is not None:
        scan["stdout"] = out
    evidence["outputs"] = [list(x) for x in o["outputs"]]
    evidence["saved_files"] = sorted(files)


def run_scan(state: dict, targets, flags, sudo: bool) -> dict:
    inv = state["inventory"]
    pol = state.get("policy") or {}
    o = nm.parse_options(flags, sudo)
    specs = list(o["targets"])
    if isinstance(targets, (list, tuple)):
        specs += [str(t) for t in targets if t]
    elif targets:
        specs += str(targets).split()
    specs += _read_list(state, o["input_list"], "input")
    specs = [inv["subnet"] if s in ("all", "*") else s for s in specs]
    o["exclude"] = list(o["exclude"]) + _read_list(state, o["exclude_file"], "exclude")
    if not specs:
        raise NmapError("WARNING: No targets were specified, so 0 hosts scanned.")
    v4_inv = inv
    if o["ipv6"]:
        inv = ext.v6_inventory(v4_inv)
        for sp in specs:
            if re.fullmatch(r"[\d.,\-/]+", sp):
                raise NmapError(f"Failed to resolve \"{sp}\": this is an IPv4 target but -6 was given. Use the host's IPv6 address or name.")
    elif any(":" in sp for sp in specs):
        raise NmapError("Failed to resolve an IPv6 target: specify -6 to scan over IPv6.")
    if sudo and pol.get("sudo_allowed") is False:
        raise NmapError("sudo: a password is required, and this account is not in the sudoers file. "
                        "This jump host gives you an unprivileged shell only: use scan types that need no raw sockets.")
    kinds = list(dict.fromkeys(o["types"]))
    tcp_kinds = [k for k in kinds if k in _TCP_KINDS]
    if len(tcp_kinds) > 1:
        raise NmapError("Specifying two TCP scan types at once is not supported (use one of -sS, -sT, -sA, -sF, -sN, -sX, -sW, -sI, optionally with -sU).")
    if o["list_scan"]:
        ips = nm.expand_targets(specs, o["exclude"], inv)
        if not ips:
            raise NmapError("WARNING: No targets were specified, so 0 hosts scanned.")
        return _list_scan(state, inv, ips, o, specs)
    if not o["ping_only"] and not kinds:
        kinds = ["S"] if sudo else ["T"]
    if not sudo and (any(k in _RAW_KINDS for k in kinds) and not o["ping_only"]):
        raise NmapError(PRIV_MSG)
    if not sudo and (o["frag"] or o["decoys"] or o["data_length"]):
        raise NmapError("Packet fragmentation, decoys and --data-length need raw sockets. " + PRIV_MSG)
    if "T" in kinds and (o["frag"] or o["decoys"]):
        raise NmapError("Fragmentation and decoys only apply to raw-packet scans (-sS, -sF, -sN, -sX, -sA, -sW); -sT uses connect().")
    if not sudo and o["os"]:
        raise NmapError(OS_PRIV_MSG)
    scripts = resolve_scripts(o)
    ips = nm.expand_targets(specs, o["exclude"], inv)
    if not ips:
        raise NmapError("WARNING: No targets were specified, so 0 hosts scanned.")

    src = inv["scanner_ip"]
    zombie_ip, zombie_note = None, ""
    if "I" in kinds:
        zspec = str(o["idle"] or "")
        zip_, _, zport = zspec.partition(":")
        zport_n = int(zport) if zport.isdigit() else 80
        zh = nm.find_host(inv, zip_) if zip_ else None
        if zh is None or not zh.get("live"):
            raise NmapError(f"Idle scan zombie {zip_ or '?'} is not usable: it did not answer the initial probes. Pick another proxy.")
        if nm.fw_action(zh, "tcp", zport_n, src) != "allow":
            raise NmapError(f"Idle scan zombie {zip_} port {zport_n} cannot be used: the probes are filtered. Try another port.")
        ipid = zh.get("ipid", "random")
        if ipid != "incremental":
            raise NmapError(f"Idle scan zombie {zip_} ({zip_}) port {zport_n} cannot be used because IP ID sequence class is: "
                            f"{ipid.capitalize()}.  Try another proxy.")
        zombie_ip = zip_
        zombie_note = f"Idle scan using zombie {zip_} ({zip_}:{zport_n}); Class: Incremental"
        if o["version"] or o["os"] or scripts:
            raise NmapError("Idle scan (-sI) cannot be combined with -sV, -O or scripts: it never talks to the target from your address.")

    allowed = scope_allowed(state)
    if o["ipv6"] and allowed is not None:
        allowed = {h["ip6"] for h in v4_inv["hosts"] if h.get("ip6") and h["ip"] in allowed}
    probed_ips = list(ips) + ([zombie_ip] if zombie_ip else [])
    violations = [ip for ip in probed_ips if allowed is not None and ip not in allowed]
    scope_warnings = []
    for ip in violations:
        scope_warnings.append(f"SCOPE VIOLATION: {ip} is outside the authorised scope of this engagement.")
    state["scan_seq"] = int(state.get("scan_seq", 0)) + 1
    seq = state["scan_seq"]
    if violations:
        sv = state.setdefault("scope_violations", [])
        for ip in violations:
            if not any(v["ip"] == ip for v in sv):
                sv.append({"ip": ip, "scan": seq, "command": ""})

    warnings: list[str] = []
    if not sudo and any(p[0] in ("PE", "PP", "PU") for p in o["probes"]):
        warnings.append("Not root: ICMP and UDP ping probes need raw sockets and were skipped.")
    if o["probes"] and any(p[0] == "PR" for p in o["probes"]) and not sudo:
        warnings.append("Not root: ARP ping needs raw sockets and was skipped.")

    blocked = bool(state.get("scanner_blocked"))
    ids_trip: list[str] = []
    crashed: list[str] = []
    result_hosts: list[dict] = []
    evid_hosts: dict = {}
    est_inputs: list[dict] = []
    hosts_up = 0
    ping_only = o["ping_only"]

    for ip in ips:
        h = nm.find_host(inv, ip)
        up, assumed, reason = discover(inv, ip, o, src, blocked)
        if not up:
            continue
        responded = not assumed
        hosts_up += 1  # -Pn counts every address as up, as nmap does
        entry = {"ip": ip, "hostname": (h or {}).get("hostname", ""), "mac": (h or {}).get("mac", "") if (sudo and nm.is_local(ip, inv)) else "",
                 "vendor": (h or {}).get("vendor", "") if (sudo and nm.is_local(ip, inv)) else "", "state": "up", "reason": reason,
                 "latency": _latency(ip), "responded": responded, "assumed": assumed, "ports": [], "scripts": []}
        ev = {"up": True, "assumed": assumed, "responded": responded, "reason": reason, "ports": {}, "scripts": [], "os": None,
              "trace": None, "service_unrecognised": []}
        if ping_only:
            result_hosts.append(entry)
            evid_hosts[ip] = ev
            est_inputs.append({"ports": {}, "traced": o["traceroute"]})
            if o["traceroute"] and h and h.get("live") and responded:
                _trace(entry, ev, h, inv, o)
            continue

        # side effects on the target that depend on how hard it was hit
        ids_why = None
        if h and h.get("live") and not blocked:
            n_ports = len(_probe_ports(o, "tcp")) + len(_probe_ports(o, "udp"))
            ids_why = ext.ids_trip_reason(h.get("ids") or {}, o, n_ports)
            if ids_why and o["decoys"] and (h.get("ids") or {}).get("blocks_source"):
                ids_why = None  # the IDS blocks a decoy address instead of the scanner
            if ids_why:
                ids_trip.append(ip)
            why = ext.crash_reason(h.get("fragile") or {}, o, any(NSE[x].get("intrusive") for x in scripts))
            if why:
                crashed.append(ip)
                h["live"] = False
                h["crashed"] = True
                state.setdefault("incidents", []).append({"kind": "crash", "host": ip, "seq": seq, "detail": f"{ip} went down: {why}"})
                entry["crashed"] = True
                entry["warning"] = f"{ip} stopped responding during the scan ({why})."
                result_hosts.append(entry)
                evid_hosts[ip] = {**ev, "crashed": True}
                est_inputs.append({"ports": {}})
                continue
        if ip in ids_trip or blocked:
            hh = None
        else:
            hh = h if (h and h.get("live")) else None
        res = scan_ports_for_host(hh, o, kinds, src, zombie_ip)
        if hh is not None and o["host_timeout"]:
            one = estimate_seconds(o, 1, [{"ports": res}]) - 0.515
            if one > o["host_timeout"]:
                entry["warning"] = f"Skipping host {ip} due to host timeout ({int(o['host_timeout'])}s): this scan would need about {int(one)}s on it."
                entry["timed_out"] = True
                result_hosts.append(entry)
                evid_hosts[ip] = {**ev, "timed_out": True}
                est_inputs.append({"ports": {}, "fixed": float(o["host_timeout"])})
                continue
        if o["packet_trace"] and "tcp" in res:
            entry["packet_trace"] = ext.packet_trace(ip, src, res["tcp"]["obs"], res["tcp"]["kind"], o)
            ev["packet_trace"] = True
        if h and h.get("live") and ip in ids_trip:
            state.setdefault("incidents", []).append({"kind": "ids", "host": ip, "seq": seq,
                                                     "detail": f"the IDS in front of {ip} tripped on {ids_why or 'the scan'} and blocked {src}"})
            state["scanner_blocked"] = True
            entry["warning"] = f"No further replies from {ip}: your scanner address was blocked mid-scan."
        _fill_ports(entry, ev, res, hh, o, scripts, src)
        if o["os"] and hh is not None:
            _os_detect(entry, ev, hh, res)
        if o["traceroute"] and h and h.get("live") and not entry.get("crashed") and (
                responded or any(p["state"] in ("open", "closed", "unfiltered") for p in entry["ports"])):
            _trace(entry, ev, h, inv, o)
        result_hosts.append(entry)
        evid_hosts[ip] = ev
        est_inputs.append({"ports": res, "ratelimit": (h or {}).get("icmp_ratelimit", True),
                           "open_versioned": sum(1 for p in entry["ports"] if p["state"] == "open") if o["version"] else 0,
                           "os": bool(o["os"]), "script_runs": len(entry["scripts"]), "traced": bool(o["traceroute"])})

    if state.get("scanner_blocked") and blocked:
        warnings.append("No replies from any host: this scanner's address is on the IDS block list.")

    duration = estimate_seconds(o, len(ips), est_inputs)
    state["scan_seconds"] = round(float(state.get("scan_seconds", 0.0)) + duration, 2)
    cmd = format_command(o, specs, sudo)
    for v in state.get("scope_violations", []):
        if not v.get("command") and v["scan"] == seq:
            v["command"] = cmd
    port_count = max([r["count"] for e in est_inputs for r in e["ports"].values()] + [0])
    scan = {
        "command": cmd, "seq": seq,
        "scan_type": "ping_sweep" if ping_only else "port_scan",
        "hosts": result_hosts, "hosts_up": hosts_up, "addresses_scanned": len(ips),
        "warning": " ".join(warnings) or None, "scope_warnings": scope_warnings,
        "summary": f"Nmap done: {len(ips)} IP address{'es' if len(ips) != 1 else ''} ({hosts_up} host{'s' if hosts_up != 1 else ''} up) scanned in {duration:.2f} seconds",
        "caps": {"ping_sweep": ping_only, "syn_scan": "S" in kinds, "connect_scan": "T" in kinds, "udp_scan": "U" in kinds,
                 "ack_scan": "A" in kinds, "idle_scan": "I" in kinds, "fin_scan": "F" in kinds, "null_scan": "N" in kinds,
                 "xmas_scan": "X" in kinds, "window_scan": "W" in kinds, "version": o["version"], "os_detect": o["os"],
                 "aggressive": o["aggressive"], "no_ping": o["pn"], "timing": o["timing"], "scripts": scripts},
        "sudo": bool(sudo), "duration": duration, "timing": o["timing"], "port_count": port_count or 1000,
        "host_count": len(ips), "incidents": [i for i in state.get("incidents", []) if i["seq"] == seq],
        "zombie": zombie_note,
        "packet_trace": [ln for hh_ in result_hosts for ln in (hh_.get("packet_trace") or [])],
    }
    scan["output"] = render_output(scan, o, zombie_note)
    evidence = {
        "seq": seq, "command": cmd, "sudo": bool(sudo), "kinds": kinds if not ping_only else ["ping"], "ping_only": ping_only,
        "pn": o["pn"], "timing": o["timing"], "version": o["version"], "intensity": o["intensity"], "os": o["os"],
        "scripts": scripts, "reason": o["reason"], "traceroute": o["traceroute"], "probes": [(a, b) for a, b in o["probes"]],
        "targets": ips, "hosts": evid_hosts, "ports": _ports_summary(o), "duration": duration, "zombie": zombie_ip,
        "scope_ok": not violations, "time": _now_iso(), "opts": _opts_summary(o), "ipv6": bool(o["ipv6"]),
    }
    _finish_outputs(state, o, scan, evidence)
    ev_list = state.setdefault("evidence", [])
    ev_list.append(evidence)
    del ev_list[:-150]
    record_discovery(state, scan)
    return scan


def _ports_summary(o: dict) -> dict:
    out = {}
    for proto in ("tcp", "udp"):
        ps = _probe_ports(o, proto)
        out[proto] = {"count": len(ps), "ranges": nm.compress_ranges(ps)}
    return out


def covers(evidence: dict, proto: str, port_no: int) -> bool:
    return any(lo <= port_no <= hi for lo, hi in (evidence.get("ports", {}).get(proto, {}).get("ranges") or []))


def _fill_ports(entry: dict, ev: dict, res: dict, h: dict | None, o: dict, scripts: list[str], src: str) -> None:
    listed_all: list[dict] = []
    tally_by_proto: dict[str, Counter] = {}
    for proto, r in res.items():
        tally: Counter = Counter()
        per_state: Counter = Counter()
        rows: list[dict] = []
        for pn, (st, rs) in r["obs"].items():
            per_state[st] += 1
        per_state[r["default"][0]] += r["default_count"]
        collapse = {s for s, n in per_state.items() if s != "open" and n > 25}
        if o["open_only"]:
            collapse |= {s for s in per_state if s != "open"}
        known_p = {p["port"]: p for p in (h or {}).get("ports", []) if p.get("proto", "tcp") == proto}
        for pn, (st, rs) in sorted(r["obs"].items()):
            p = known_p.get(pn)
            row = {"port": pn, "proto": proto, "state": st, "reason": rs, "service": nm.guess_service(pn, proto),
                   "version": "", "product": "", "tunnel": ""}
            ev["ports"][f"{proto}/{pn}"] = {"state": st, "reason": rs, "service": row["service"], "version": "", "product": "",
                                            "tunnel": "", "versioned": False}
            if o["version"] and p and st == "open" and p["state"] == "open":
                v = _versioned(p, o, True)
                row.update(service=v["service"], product=v["product"], version=v["version"], tunnel=v["tunnel"])
                ev["ports"][f"{proto}/{pn}"].update(service=v["service"], version=v["version"], product=v["product"],
                                                    tunnel=v["tunnel"], versioned=True, unrecognised=v["unrecognised"])
                if v["tunnel"] == "ssl" and not v["unrecognised"]:
                    row["service"] = f"ssl/{v['service']}"
            if st in collapse:
                tally[(st, rs)] += 1
            else:
                rows.append(row)
        dst, drs = r["default"]
        if r["default_count"]:
            if dst in collapse:
                tally[(dst, drs)] += r["default_count"]
            else:
                # many un-collapsed default ports would be listed one by one; only possible for <=25 of them
                probed = sorted(_probe_ports(o, proto))
                listed = [x for x in probed if x not in r["obs"]]
                for x in listed:
                    rows.append({"port": x, "proto": proto, "state": dst, "reason": drs, "service": nm.guess_service(x, proto),
                                 "version": "", "product": "", "tunnel": ""})
        listed_all.extend(sorted(rows, key=lambda x: x["port"]))
        tally_by_proto[proto] = tally
        ev.setdefault("default", {})[proto] = {"state": dst, "reason": drs, "count": r["default_count"]}
    # NSE runs against what the scan found open, using the detected service only when -sV ran
    if scripts and h is not None and not entry.get("crashed"):
        for row in listed_all:
            if row["state"] != "open":
                continue
            p = next((x for x in h["ports"] if x["port"] == row["port"] and x.get("proto", "tcp") == row["proto"]), None)
            if not p:
                continue
            svc_seen = p["service"] if o["version"] else nm.guess_service(row["port"], row["proto"])
            ssl_known = (p.get("tunnel") == "ssl") if o["version"] else nm.guess_is_ssl(row["port"])
            for name in scripts:
                s = NSE[name]
                if s.get("proto", "tcp") not in (row["proto"], "any"):
                    continue
                if s["svc"] is not None and svc_seen not in s["svc"] and not (s.get("ssl") and ssl_known):
                    continue
                if s.get("ssl") and not ssl_known:
                    continue
                lines = s["fn"](h, p, {"version": o["version"], "args": o.get("script_args") or {}})
                if lines:
                    out = {"port": row["port"], "proto": row["proto"], "id": name, "output": lines}
                    entry["scripts"].append(out)
                    ev["scripts"].append(out)
                    row.setdefault("scripts", []).append({"id": name, "output": lines})
    entry["ports"] = listed_all
    entry["not_shown"] = {proto: {f"{s}|{r_}": n for (s, r_), n in t.items()} for proto, t in tally_by_proto.items() if t}
    entry["not_shown_text"] = {proto: _tally_lines(proto, t) for proto, t in tally_by_proto.items() if t}
    entry["scanned"] = {proto: r["count"] for proto, r in res.items()}


def _os_detect(entry: dict, ev: dict, h: dict, res: dict) -> None:
    tcp = res.get("tcp")
    states = [s for s, _ in (tcp["obs"].values() if tcp else [])] + ([tcp["default"][0]] * tcp["default_count"] if tcp and tcp["default_count"] else [])
    have_open = "open" in states
    have_closed = "closed" in states
    if have_open and have_closed:
        entry["os"] = h.get("os", "")
        entry["os_family"] = h.get("os_family", "")
        entry["os_accuracy"] = 96
        ev["os"] = {"os": h.get("os", ""), "family": h.get("os_family", ""), "accuracy": 96, "reliable": True}
        entry["device_type"] = h.get("device_type", "general purpose")
        return
    note = ("OSScan results may be unreliable because we could not find at least 1 open and 1 closed port"
            if tcp else "No TCP port scan ran, so OS detection had nothing to fingerprint")
    guesses = h.get("os_broad") or [f"{h.get('os_family', 'unknown').title()} (low confidence)"]
    entry["os_note"] = note
    entry["os_guesses"] = [f"{g} ({72 - 6 * i}%)" for i, g in enumerate(guesses[:3])]
    ev["os"] = {"os": "", "family": "", "accuracy": 0, "reliable": False}


def _trace(entry: dict, ev: dict, h: dict, inv: dict, o: dict) -> None:
    ip = entry["ip"]
    hops = []
    path = h.get("path")
    if path is None:
        path = [] if nm.is_local(ip, inv) else [{"addr": inv["gateway"], "name": "gw.lab.local"}]
    for i, hp in enumerate(path, 1):
        hops.append({"ttl": i, "address": "" if hp.get("silent") else hp["addr"], "hostname": hp.get("name", ""),
                     "rtt": "" if hp.get("silent") else f"{0.4 + 0.5 * i:.2f} ms", "silent": bool(hp.get("silent"))})
    hops.append({"ttl": len(path) + 1, "address": ip, "hostname": h.get("hostname", ""), "rtt": f"{0.4 + 0.5 * (len(path) + 1):.2f} ms",
                 "silent": False})
    entry["traceroute"] = hops
    ev["trace"] = hops


def record_discovery(state: dict, scan: dict) -> None:
    """Fold a scan into the cumulative knowledge base the UI shows (only hosts that really answered count as live)."""
    disc = state.setdefault("discovered", {"live_hosts": {}, "ports": {}, "versions": {}, "os": {}, "scans": []})
    for h in scan.get("hosts", []):
        ip = h["ip"]
        answered = h.get("responded") or any(p["state"] in ("open", "closed", "unfiltered") for p in h.get("ports", []))
        if h.get("state") != "up" or not answered or h.get("crashed"):
            continue
        disc["live_hosts"][ip] = {"hostname": h.get("hostname", ""), "via": scan.get("scan_type"), "mac": h.get("mac", "")}
        if h.get("os"):
            disc["os"][ip] = h["os"]
        hp = disc["ports"].setdefault(ip, {})
        hv = disc["versions"].setdefault(ip, {})
        for p in h.get("ports", []):
            key = str(p["port"]) if p["proto"] == "tcp" else f"{p['port']}/udp"
            hp[key] = {"state": p["state"], "service": p.get("service", ""), "reason": p.get("reason", "")}
            if p.get("version"):
                hv[key] = p["version"]
    disc["scans"] = ([{"command": scan.get("command"), "scan_type": scan.get("scan_type"), "hosts_up": scan.get("hosts_up"),
                       "time": _now_iso()}] + disc.get("scans", []))[:25]


def format_command(o: dict, specs: list[str], sudo: bool) -> str:
    extra = [s for s in specs if s not in o["raw"]]
    return " ".join((["sudo"] if sudo else []) + ["nmap"] + list(o["raw"]) + extra)


# ---------------------------------------------------------------------------
# Output (nmap normal format)
# ---------------------------------------------------------------------------

def _script_block(sc: dict) -> list[str]:
    lines = sc["output"]
    out = []
    for i, ln in enumerate(lines):
        txt = f"{sc['id']}: {ln}" if i == 0 else ln
        out.append(("|_" if i == len(lines) - 1 else "| ") + txt)
    return out


def render_output(scan: dict, o: dict, zombie_note: str = "") -> str:
    ts = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())
    lines = [f"Starting Nmap {nm.NMAP_VERSION} ( https://nmap.org ) at {ts}"]
    lines.extend(scan.get("packet_trace") or [])
    if zombie_note:
        lines.append(zombie_note)
    for w in scan.get("scope_warnings") or []:
        lines.append(w)
    if scan.get("warning"):
        lines.append("Warning: " + scan["warning"])
    reason = o.get("reason")
    for h in scan["hosts"]:
        head = f"{h['hostname']} ({h['ip']})" if h.get("hostname") else h["ip"]
        lines.append(f"Nmap scan report for {head}")
        if h.get("crashed") or h.get("warning"):
            lines.append("Warning: " + (h.get("warning") or "host stopped responding"))
        if h.get("timed_out"):
            lines.append("")
            continue
        if h.get("assumed"):
            lines.append("Host is up" + (", received user-set." if reason else "."))
        else:
            lines.append("Host is up" + (f", received {h['reason']}" if reason else "") + f" ({h['latency']} latency).")
        if h.get("crashed"):
            lines.append("")
            continue
        ports = h.get("ports") or []
        ns = h.get("not_shown_text") or {}
        scanned = h.get("scanned") or {}
        for proto, txt in ns.items():
            total_listed = sum(1 for p in ports if p["proto"] == proto)
            if total_listed == 0 and scanned.get(proto):
                lines.append(f"All {scanned[proto]} scanned {proto.upper()} ports on {h['ip']} are in ignored states.")
            lines.append(f"Not shown: {txt}")
        if ports:
            has_ver = any(p.get("version") for p in ports)
            rows = [("PORT", "STATE", "SERVICE") + (("REASON",) if reason else ()) + (("VERSION",) if has_ver else ())]
            for p in ports:
                rows.append((f"{p['port']}/{p['proto']}", p["state"], p["service"]) + ((p.get("reason", ""),) if reason else ())
                            + ((p.get("version", ""),) if has_ver else ()))
            widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
            lines.append(" ".join(c.ljust(w) for c, w in zip(rows[0], widths)).rstrip())
            for p, r in zip(ports, rows[1:]):
                lines.append(" ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip())
                for sc in (h.get("scripts") or []):
                    if sc["port"] == p["port"] and sc["proto"] == p["proto"]:
                        lines.extend(_script_block({"id": sc["id"], "output": sc["output"]}))
        if h.get("mac"):
            lines.append(f"MAC Address: {h['mac']} ({h.get('vendor') or 'Unknown'})")
        if h.get("os"):
            lines += [f"Device type: {h.get('device_type', 'general purpose')}", f"OS details: {h['os']}"]
        elif h.get("os_note"):
            lines += ["Warning: " + h["os_note"], "Aggressive OS guesses: " + ", ".join(h.get("os_guesses") or []),
                      "No exact OS matches for host (test conditions non-ideal)."]
        if h.get("traceroute"):
            tr = h["traceroute"]
            lines.append(f"Network Distance: {len(tr)} hop{'s' if len(tr) != 1 else ''}")
            lines += ["", "TRACEROUTE", "HOP RTT      ADDRESS"]
            for hp in tr:
                if hp.get("silent"):
                    lines.append(f"{hp['ttl']:<3} ...")
                else:
                    nm_ = f"{hp['hostname']} ({hp['address']})" if hp.get("hostname") else hp["address"]
                    lines.append(f"{hp['ttl']:<3} {hp['rtt']:<8} {nm_}")
        lines.append("")
    lines.append(scan["summary"])
    return "\n".join(lines)

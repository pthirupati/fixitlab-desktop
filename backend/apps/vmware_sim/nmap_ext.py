"""Nmap model extensions: more NSE scripts, script expressions, file output (-oN/-oG/-oX), a tiny shell (cat, ls, grep, wc,
ndiff), --packet-trace, IPv6 shadow hosts and the rate / evasion / IDS rules.

Everything here is derived from the same ground-truth hosts the base model uses (`nmap_model.host/port`, extra facts in
`port["data"]` and `host["smb"]`), never from the lab's answer key. Nothing is ever sent anywhere.
"""

from __future__ import annotations

import fnmatch
import re
import time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from . import nmap_model as nm
from . import nmap_tools

# ---------------------------------------------------------------------------
# NSE scripts (each reads facts the lab planted on the port / host; None means "nothing to report")
# ---------------------------------------------------------------------------


def _d(p):
    return p.get("data") or {}


def _s_http_methods(h, p, ctx):
    m = _d(p).get("http_methods")
    if not m:
        return None
    risky = [x for x in m if x in ("PUT", "DELETE", "TRACE", "CONNECT", "PATCH", "PROPFIND")]
    out = ["Supported Methods: " + " ".join(m)]
    if risky:
        out.append("Potentially risky methods: " + " ".join(risky))
    return out


def _s_http_enum(h, p, ctx):
    paths = _d(p).get("http_paths")
    if not paths:
        return None
    return ["  " + f"{path}: {why}" for path, why in paths]


def _s_http_robots(h, p, ctx):
    r = _d(p).get("robots")
    if not r:
        return None
    return [f"{len(r)} disallowed {'entry' if len(r) == 1 else 'entries'} ", "  ".join(r)]


def _s_http_headers(h, p, ctx):
    hd = _d(p).get("http_headers")
    return list(hd) if hd else None


def _s_ssl_enum_ciphers(h, p, ctx):
    t = _d(p).get("tls")
    if not t:
        return None
    out: list[str] = []
    worst = "A"
    for ver, spec in t.items():
        if ver == "SSLv2":
            continue
        out.append(f"{ver}: ")
        out.append("  ciphers: ")
        for name, grade in spec["ciphers"]:
            out.append(f"    {name} - {grade}")
            worst = max(worst, grade)
        out += ["  compressors: ", "    NULL", "  cipher preference: server"]
        if spec.get("warnings"):
            out.append("  warnings: ")
            out += [f"    {w}" for w in spec["warnings"]]
    out.append(f"least strength: {worst}")
    return out


def _s_sslv2(h, p, ctx):
    t = _d(p).get("tls") or {}
    if "SSLv2" in t:
        return ["SSLv2 supported", "ciphers: ", *[f"  {c}" for c in t["SSLv2"]["ciphers"]]]
    return None


def _s_ssh2_algos(h, p, ctx):
    a = _d(p).get("ssh_algos")
    if not a:
        return None
    out = []
    for key in ("kex_algorithms", "server_host_key_algorithms", "encryption_algorithms", "mac_algorithms"):
        if a.get(key):
            out.append(f"{key} ({len(a[key])})")
            out += [f"    {x}" for x in a[key]]
    return out


def _s_ssh_auth(h, p, ctx):
    m = _d(p).get("ssh_auth")
    return ["", "  Supported authentication methods: ", *[f"    {x}" for x in m]] if m else None


def _smb(h):
    return h.get("smb") or {}


def _s_smb_security_mode(h, p, ctx):
    s = _smb(h)
    if not s.get("signing"):
        return None
    sig = {"disabled": "disabled (dangerous, but default)", "enabled": "supported", "required": "required"}[s["signing"]]
    return ["  account_used: guest", "  authentication_level: user", "  challenge_response: supported", f"  message_signing: {sig}"]


def _s_smb2_security_mode(h, p, ctx):
    s = _smb(h)
    if not s.get("signing"):
        return None
    txt = {"disabled": "Message signing enabled but not required", "enabled": "Message signing enabled but not required",
           "required": "Message signing enabled and required"}[s["signing"]]
    return ["  3:1:1: ", f"    {txt}"]


def _s_smb_protocols(h, p, ctx):
    s = _smb(h)
    return ["  dialects: ", *[f"    {d}" for d in s["dialects"]]] if s.get("dialects") else None


def _s_smb_shares(h, p, ctx):
    shares = _smb(h).get("shares")
    if not shares:
        return None
    out = []
    for sh in shares:
        out.append(f"  \\\\{h['ip']}\\{sh['name']}: ")
        out.append(f"    Type: STYPE_DISKTREE")
        out.append(f"    Comment: {sh.get('comment', '')}")
        out.append(f"    Anonymous access: {'READ/WRITE' if sh.get('anon') == 'rw' else 'READ' if sh.get('anon') else '<none>'}")
    return out


def _s_dns_recursion(h, p, ctx):
    return ["Recursion appears to be enabled"] if _d(p).get("dns_recursion") else None


def _s_dns_zone_transfer(h, p, ctx):
    dom = (ctx.get("args") or {}).get("dns-zone-transfer.domain")
    if not dom:
        return None
    recs = (_d(p).get("axfr") or {}).get(dom.lower())
    if recs is None:
        return ["ERROR: AXFR failed"] if _d(p).get("axfr") is not None else None
    return [dom, *[f"  {r}" for r in recs]]


def _s_ftp_syst(h, p, ctx):
    s = _d(p).get("ftp_syst")
    return ["STAT: ", *[f"  {x}" for x in s]] if s else None


def _s_smtp_commands(h, p, ctx):
    c = _d(p).get("smtp_cmds")
    return [f"{h.get('hostname') or h['ip']}, " + ", ".join(c)] if c else None


def _s_smtp_open_relay(h, p, ctx):
    return ["  Server is an open relay (16/16 tests)"] if _d(p).get("smtp_relay") else None


def _s_mysql_info(h, p, ctx):
    m = _d(p).get("mysql")
    if not m:
        return None
    return ["  Protocol: 10", f"  Version: {m['version']}", "  Thread ID: 8", f"  Capabilities flags: {m.get('caps', 63487)}",
            "  Status: Autocommit", f"  Auth Plugin Name: {m.get('auth', 'mysql_native_password')}"]


def _s_mysql_empty(h, p, ctx):
    return ["  root account has empty password"] if _d(p).get("mysql_empty_root") else None


def _s_ms_sql_info(h, p, ctx):
    m = _d(p).get("mssql")
    return [f"  Windows server name: {m['name']}", f"    [{h['ip']}\\MSSQLSERVER]", f"      Instance name: MSSQLSERVER",
            f"      Version: {m['version']}", "      TCP port: 1433"] if m else None


def _s_redis_info(h, p, ctx):
    r = _d(p).get("redis")
    if not r:
        return None
    out = [f"  Version: {r['version']}", f"  Operating System: {r.get('os', 'Linux 5.15.0 x86_64')}", "  Architecture: 64 bits",
           "  Process ID: 1", "  Used CPU (sys): 0.31", "  Connected clients: 1"]
    if r.get("auth") is False:
        out.append("  Authentication: not required")
    return out


def _s_mongodb_info(h, p, ctx):
    m = _d(p).get("mongo")
    return ["  MongoDB Build info", f"    version = {m['version']}", "    bits = 64", "  Server status", "    authentication = disabled"] if m else None


def _s_nfs_showmount(h, p, ctx):
    ex = _d(p).get("nfs_exports")
    return [f"{path} {who}" for path, who in ex] if ex else None


def _s_rdp_enum(h, p, ctx):
    r = _d(p).get("rdp")
    if not r:
        return None
    out = ["  Security layer"]
    for layer in r["layers"]:
        out.append(f"    {layer}: SUCCESS")
    out.append(f"  RDP Encryption level: {r.get('encryption', 'Client Compatible')}")
    if not r.get("nla", True):
        out.append("  Network Level Authentication: NOT required")
    return out


def _s_vulners(h, p, ctx):
    if not ctx.get("version"):
        return None
    cves = _d(p).get("cves")
    if not cves or not p.get("product"):
        return None
    cpe = _d(p).get("cpe") or f"cpe:/a:{p['product'].lower().replace(' ', '_')}:{(p.get('version') or '').split()[0]}"
    return [f"  {cpe}: ", *[f"    \t{c}\t{score}\thttps://vulners.com/cve/{c}" for c, score in sorted(cves, key=lambda x: -x[1])]]


def _s_snmp_sysdescr(h, p, ctx):
    d = _d(p).get("snmp")
    return [f"  {d['descr']}", f"  System uptime: 14 days"] if d else None


NSE_EXT = {
    "http-methods": {"cats": ("default", "safe"), "svc": ("http", "https", "http-proxy", "http-alt", "https-alt"), "fn": _s_http_methods},
    "http-enum": {"cats": ("discovery", "intrusive", "vuln"), "svc": ("http", "https", "http-proxy", "http-alt", "https-alt"),
                  "fn": _s_http_enum, "intrusive": True},
    "http-robots.txt": {"cats": ("default", "discovery", "safe"), "svc": ("http", "https", "http-proxy", "http-alt", "https-alt"),
                        "fn": _s_http_robots},
    "http-headers": {"cats": ("discovery", "safe"), "svc": ("http", "https", "http-proxy", "http-alt", "https-alt"), "fn": _s_http_headers},
    "ssl-enum-ciphers": {"cats": ("discovery", "intrusive"), "svc": ("https", "https-alt", "imaps", "pop3s", "smtps", "ldaps", "http"),
                         "ssl": True, "fn": _s_ssl_enum_ciphers},
    "sslv2": {"cats": ("default", "safe"), "svc": ("https", "https-alt", "imaps", "pop3s", "smtps", "ldaps", "http"), "ssl": True,
              "fn": _s_sslv2},
    "ssh2-enum-algos": {"cats": ("safe", "discovery"), "svc": ("ssh",), "fn": _s_ssh2_algos},
    "ssh-auth-methods": {"cats": ("auth", "intrusive"), "svc": ("ssh",), "fn": _s_ssh_auth},
    "smb-security-mode": {"cats": ("default", "discovery", "safe"), "svc": ("microsoft-ds", "netbios-ssn"), "fn": _s_smb_security_mode},
    "smb2-security-mode": {"cats": ("default", "safe"), "svc": ("microsoft-ds",), "fn": _s_smb2_security_mode},
    "smb-protocols": {"cats": ("safe", "discovery"), "svc": ("microsoft-ds", "netbios-ssn"), "fn": _s_smb_protocols},
    "smb-enum-shares": {"cats": ("discovery", "intrusive"), "svc": ("microsoft-ds", "netbios-ssn"), "fn": _s_smb_shares, "intrusive": True},
    "dns-recursion": {"cats": ("default", "safe"), "svc": ("domain",), "proto": "any", "fn": _s_dns_recursion},
    "dns-zone-transfer": {"cats": ("intrusive", "discovery"), "svc": ("domain",), "fn": _s_dns_zone_transfer, "args": True},
    "ftp-syst": {"cats": ("default", "discovery", "safe"), "svc": ("ftp",), "fn": _s_ftp_syst},
    "smtp-commands": {"cats": ("default", "discovery", "safe"), "svc": ("smtp", "submission", "smtps"), "fn": _s_smtp_commands},
    "smtp-open-relay": {"cats": ("discovery", "intrusive", "external"), "svc": ("smtp", "submission"), "fn": _s_smtp_open_relay,
                        "intrusive": True},
    "mysql-info": {"cats": ("default", "discovery", "safe"), "svc": ("mysql",), "fn": _s_mysql_info},
    "mysql-empty-password": {"cats": ("auth", "intrusive"), "svc": ("mysql",), "fn": _s_mysql_empty, "intrusive": True},
    "ms-sql-info": {"cats": ("default", "discovery", "safe"), "svc": ("ms-sql-s",), "fn": _s_ms_sql_info},
    "redis-info": {"cats": ("discovery", "safe"), "svc": ("redis",), "fn": _s_redis_info},
    "mongodb-info": {"cats": ("default", "discovery", "safe"), "svc": ("mongod",), "fn": _s_mongodb_info},
    "nfs-showmount": {"cats": ("discovery", "safe"), "svc": ("nfs", "rpcbind"), "fn": _s_nfs_showmount},
    "rdp-enum-encryption": {"cats": ("discovery", "safe"), "svc": ("ms-wbt-server",), "fn": _s_rdp_enum},
    "vulners": {"cats": ("vuln", "external", "safe"), "svc": None, "fn": _s_vulners, "needs_version": True},
    "snmp-sysdescr": {"cats": ("default", "discovery", "safe"), "svc": ("snmp",), "proto": "udp", "fn": _s_snmp_sysdescr},
}

DESC_EXT = {
    "http-methods": "Lists the HTTP methods a server allows and flags the risky ones (PUT, DELETE, TRACE)",
    "http-enum": "Probes for well-known directories and applications. INTRUSIVE: many requests",
    "http-robots.txt": "Reads robots.txt disallowed paths", "http-headers": "Shows the HTTP response headers",
    "ssl-enum-ciphers": "Lists the TLS versions and cipher suites a server accepts, with a grade",
    "sslv2": "Reports whether SSLv2 is still accepted", "ssh2-enum-algos": "Lists the SSH key exchange, host key, cipher and MAC algorithms",
    "ssh-auth-methods": "Lists the SSH authentication methods the server offers",
    "smb-security-mode": "Reports SMB message signing and authentication level",
    "smb2-security-mode": "Reports SMB2/3 message signing", "smb-protocols": "Lists the SMB dialects the server speaks",
    "smb-enum-shares": "Lists SMB shares and anonymous access. INTRUSIVE",
    "dns-recursion": "Checks whether a DNS server answers recursive queries for anyone",
    "dns-zone-transfer": "Attempts an AXFR zone transfer (needs --script-args dns-zone-transfer.domain=<zone>)",
    "ftp-syst": "Runs SYST and STAT on an FTP server", "smtp-commands": "Lists the SMTP commands the server advertises",
    "smtp-open-relay": "Tests whether an SMTP server relays mail for anyone. INTRUSIVE",
    "mysql-info": "Reads the MySQL handshake: version and auth plugin",
    "mysql-empty-password": "Checks for a root account with an empty password. INTRUSIVE",
    "ms-sql-info": "Reads Microsoft SQL Server instance information", "redis-info": "Reads Redis server information (works without auth)",
    "mongodb-info": "Reads MongoDB build and server status", "nfs-showmount": "Shows NFS exports and who may mount them",
    "rdp-enum-encryption": "Shows RDP security layers, encryption level and whether NLA is required",
    "vulners": "Lists known CVEs for the versions -sV detected (needs -sV)", "snmp-sysdescr": "Reads sysDescr over SNMP",
}

UNMODELLED = {"dns-brute", "ssh-brute", "ftp-brute", "smb-enum-users", "http-vuln-cve2017-5638", "http-sql-injection",
              "http-slowloris", "nfs-ls", "smb-brute", "mysql-brute", "snmp-brute", "http-brute", "http-shellshock",
              "ssl-poodle", "ssl-ccs-injection", "ssl-dh-params", "rdp-ntlm-info", "ldap-rootdse", "ntp-info", "ntp-monlist",
              "http-git", "http-wordpress-enum", "smb-vuln-ms08-067", "dhcp-discover", "ssh-publickey-acceptance"}


# ---------------------------------------------------------------------------
# --script expressions:  "default and safe", "not intrusive", "(auth or vuln) and not http-*", wildcards
# ---------------------------------------------------------------------------

_TOK = re.compile(r"\s*(\(|\)|[^\s()]+)")


def select_scripts(expr: str, nse: dict, categories: set) -> list[str]:
    """Names of the modelled scripts a boolean --script expression selects (in catalogue order)."""
    toks = _TOK.findall(expr)
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else None

    def take():
        pos[0] += 1
        return toks[pos[0] - 1]

    def atom(name):
        ok = set()
        for n, s in nse.items():
            if name in categories:
                if name in s["cats"]:
                    ok.add(n)
            elif fnmatch.fnmatchcase(n, name):
                ok.add(n)
        return ok

    def p_or():
        a = p_and()
        while (peek() or "").lower() == "or":
            take()
            a = a | p_and()
        return a

    def p_and():
        a = p_not()
        while (peek() or "").lower() == "and":
            take()
            a = a & p_not()
        return a

    def p_not():
        if (peek() or "").lower() == "not":
            take()
            return set(nse) - p_not()
        return p_prim()

    def p_prim():
        t = peek()
        if t is None:
            raise nm.NmapError("NSE: failed to parse the --script expression (unexpected end)")
        take()
        if t == "(":
            a = p_or()
            if peek() != ")":
                raise nm.NmapError("NSE: failed to parse the --script expression (unbalanced parenthesis)")
            take()
            return a
        if t == ")" or t.lower() in ("and", "or"):
            raise nm.NmapError(f"NSE: failed to parse the --script expression near '{t}'")
        return atom(t)

    res = p_or()
    if pos[0] != len(toks):
        raise nm.NmapError(f"NSE: failed to parse the --script expression near '{toks[pos[0]]}'")
    return [n for n in nse if n in res]


# ---------------------------------------------------------------------------
# Rates, IDS and evasion
# ---------------------------------------------------------------------------

_BASE_PPS = {0: 0.003, 1: 0.07, 2: 2.5, 3: 400.0, 4: 833.0, 5: 1667.0}


def effective_pps(o: dict) -> float:
    """Probe rate the scan would sustain on a quiet LAN: the timing template's pace, then --min-rate / --max-rate."""
    pps = _BASE_PPS[o["timing"]]
    if o.get("scan_delay"):
        pps = min(pps, 1.0 / max(o["scan_delay"], 0.001))
    if o.get("min_rate"):
        pps = max(pps, float(o["min_rate"]))
    if o.get("max_rate"):
        pps = min(pps, float(o["max_rate"]))
    return pps


def ids_trip_reason(ids: dict, o: dict, n_ports: int) -> str | None:
    """Why the IDS in front of a host blocks this scan, or None. An IDS with no rule listed trips on -T4 and faster."""
    if not ids:
        return None
    ruled = any(k in ids for k in ("trip_rate", "trip_ports", "signature"))
    if "trip_timing" in ids or not ruled:
        if o["timing"] >= int(ids.get("trip_timing", 4)):
            return f"-T{o['timing']} probing"
    if "trip_rate" in ids and effective_pps(o) > float(ids["trip_rate"]):
        return f"a probe rate of {effective_pps(o):.0f} packets/s (limit {ids['trip_rate']})"
    if "trip_ports" in ids and n_ports > int(ids["trip_ports"]):
        return f"{n_ports} ports probed on one host (limit {ids['trip_ports']})"
    if ids.get("signature") and not (o.get("frag") or o.get("data_length")):
        return "the default nmap probe signature (fixed-size packets)"
    return None


def crash_reason(frag: dict, o: dict, scripts_intrusive: bool) -> str | None:
    if not frag:
        return None
    if frag.get("timing") and o["timing"] >= int(frag["timing"]):
        return f"scan timing -T{o['timing']} overwhelmed its network stack"
    if frag.get("rate") and effective_pps(o) > float(frag["rate"]):
        return f"a probe rate of {effective_pps(o):.0f} packets/s overwhelmed its network stack (limit {frag['rate']})"
    if frag.get("version") and o["version"]:
        return "service/version probes crashed a fragile listener"
    if frag.get("os") and o["os"]:
        return "OS-detection probes hung its network stack"
    if frag.get("intrusive_scripts") and scripts_intrusive:
        return "an intrusive NSE script crashed a vulnerable service"
    return None


# ---------------------------------------------------------------------------
# IPv6: a shadow inventory whose hosts are the targets' IPv6 stacks
# ---------------------------------------------------------------------------

def v6_inventory(inv: dict) -> dict:
    hosts = []
    for h in inv["hosts"]:
        if not h.get("ip6"):
            continue
        fw6 = h.get("fw6") or {"tcp": {"default": "allow"}, "udp": {"default": "allow"}, "icmp": "allow", "stateful": False}
        hosts.append({**h, "ip": h["ip6"], "ports": h.get("ports6", []), "fw": fw6, "live": bool(h.get("live")),
                      "firewalled": False, "icmp_blocked": False, "ids": h.get("ids6"), "fragile": None})
    return {**inv, "hosts": hosts, "subnet": inv.get("subnet6", "fd00:10:10::/64"), "networks": [inv.get("subnet6", "fd00:10:10::/64")],
            "scanner_ip": inv.get("scanner_ip6", "fd00:10:10::fa"), "gateway": inv.get("gateway6", "fd00:10:10::1")}


# ---------------------------------------------------------------------------
# --packet-trace
# ---------------------------------------------------------------------------

_FLAGLET = {"S": "S", "F": "F", "N": "", "X": "FPU", "A": "A", "W": "A", "T": "S"}


def packet_trace(ip: str, src: str, obs: dict, kind: str, o: dict, limit: int = 40) -> list[str]:
    """SENT/RCVD lines for the ports the scan observed, in nmap's --packet-trace format (times are modelled)."""
    out: list[str] = []
    t = 0.0
    sport = o.get("sport") or (40000 + nm.ip_key(ip) % 20000)
    flag = _FLAGLET.get(kind, "S")
    for n, (pn, (st, reason)) in enumerate(sorted(obs.items())):
        if n >= limit:
            out.append(f"... ({len(obs) - limit} more probes not shown)")
            break
        t += 0.0011
        out.append(f"SENT ({t:.4f}s) TCP {src}:{sport} > {ip}:{pn} {flag or 'NULL'} ttl=44 id={1000 + pn % 9000} iplen=44  seq={1_000_000 + pn} win=1024 <mss 1460>")
        if reason == "no-response":
            t += 0.0011
            out.append(f"SENT ({t:.4f}s) TCP {src}:{sport} > {ip}:{pn} {flag or 'NULL'} ttl=36 id={2000 + pn % 9000} iplen=44  seq={1_000_000 + pn} win=1024 <mss 1460>")
        elif reason == "admin-prohibited":
            out.append(f"RCVD ({t + 0.0004:.4f}s) ICMP [{ip} > {src} Host administratively prohibited (type=3/code=13)] IP [ttl=64 id=17 iplen=72]")
        elif reason == "syn-ack":
            out.append(f"RCVD ({t + 0.0004:.4f}s) TCP {ip}:{pn} > {src}:{sport} SA ttl=64 id=0 iplen=44  seq=3500000 win=64240 <mss 1460>")
        elif reason == "reset":
            out.append(f"RCVD ({t + 0.0004:.4f}s) TCP {ip}:{pn} > {src}:{sport} RA ttl=64 id=0 iplen=40  seq=0 win=0")
    return out


# ---------------------------------------------------------------------------
# Output files
# ---------------------------------------------------------------------------

def _stamp() -> str:
    return time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime())


def render_grepable(scan: dict) -> str:
    lines = [f"# Nmap {nm.NMAP_VERSION} scan initiated {_stamp()} as: {scan['command']}"]
    for h in scan["hosts"]:
        name = h.get("hostname") or ""
        lines.append(f"Host: {h['ip']} ({name})\tStatus: Up")
        ports = h.get("ports") or []
        if ports:
            parts = []
            for p in ports:
                svc = (p.get("service") or "").replace("ssl/", "")
                parts.append(f"{p['port']}/{p['state']}/{p['proto']}//{svc}//{p.get('version', '')}/")
            ign = ""
            ns = h.get("not_shown") or {}
            for proto, d in ns.items():
                for key, n in d.items():
                    ign = f"\tIgnored State: {key.split('|')[0]} ({n})"
            lines.append(f"Host: {h['ip']} ({name})\tPorts: {', '.join(parts)}{ign}")
    lines.append(f"# Nmap done at {_stamp()} -- {scan['addresses_scanned']} IP address{'es' if scan['addresses_scanned'] != 1 else ''} "
                 f"({scan['hosts_up']} host{'s' if scan['hosts_up'] != 1 else ''} up) scanned in {scan['duration']:.2f} seconds")
    return "\n".join(lines) + "\n"


def render_xml(scan: dict) -> str:
    out = ['<?xml version="1.0" encoding="UTF-8"?>', "<!DOCTYPE nmaprun>",
           f'<nmaprun scanner="nmap" args={quoteattr(scan["command"])} start="{int(time.time())}" version="{nm.NMAP_VERSION}">']
    for h in scan["hosts"]:
        out.append(f'<host><status state="up" reason={quoteattr(h.get("reason", "syn-ack"))}/>')
        out.append(f'<address addr="{h["ip"]}" addrtype="{"ipv6" if ":" in h["ip"] else "ipv4"}"/>')
        if h.get("mac"):
            out.append(f'<address addr="{h["mac"]}" addrtype="mac" vendor={quoteattr(h.get("vendor", ""))}/>')
        if h.get("hostname"):
            out.append(f'<hostnames><hostname name={quoteattr(h["hostname"])} type="PTR"/></hostnames>')
        if h.get("ports"):
            out.append("<ports>")
            for p in h["ports"]:
                svc = (p.get("service") or "").replace("ssl/", "")
                prod = f" product={quoteattr(p['product'])}" if p.get("product") else ""
                ver = f" version={quoteattr(p['version'])}" if p.get("version") else ""
                out.append(f'<port protocol="{p["proto"]}" portid="{p["port"]}"><state state="{p["state"]}" reason={quoteattr(p.get("reason", ""))}/>'
                           f'<service name={quoteattr(svc)}{prod}{ver}/>')
                for sc in h.get("scripts") or []:
                    if sc["port"] == p["port"] and sc["proto"] == p["proto"]:
                        out.append(f'<script id="{sc["id"]}" output={quoteattr(chr(10).join(sc["output"]))}/>')
                out.append("</port>")
            out.append("</ports>")
        if h.get("os"):
            out.append(f'<os><osmatch name={quoteattr(h["os"])} accuracy="{h.get("os_accuracy", 96)}"/></os>')
        out.append("</host>")
    out.append(f'<runstats><finished time="{int(time.time())}" elapsed="{scan["duration"]}"/>'
               f'<hosts up="{scan["hosts_up"]}" down="{scan["addresses_scanned"] - scan["hosts_up"]}" total="{scan["addresses_scanned"]}"/></runstats>')
    out.append("</nmaprun>")
    return "\n".join(out) + "\n"


def output_files(outputs: list[tuple[str, str]], scan: dict) -> dict[str, str]:
    """-> {filename: text} for each -oN/-oG/-oX/-oA request ('-' means stdout and writes no file)."""
    files: dict[str, str] = {}
    for fmt, target in outputs:
        if target == "-":
            continue
        if fmt == "N":
            files[target] = scan["output"] + "\n"
        elif fmt == "G":
            files[target] = render_grepable(scan)
        elif fmt == "X":
            files[target] = render_xml(scan)
        elif fmt == "A":
            files[target + ".nmap"] = scan["output"] + "\n"
            files[target + ".gnmap"] = render_grepable(scan)
            files[target + ".xml"] = render_xml(scan)
    return files


def stdout_text(outputs: list[tuple[str, str]], scan: dict) -> str | None:
    """Text for `-oG -` / `-oX -` (the format replaces the normal output on stdout), else None."""
    for fmt, target in outputs:
        if target == "-":
            if fmt == "G":
                return render_grepable(scan)
            if fmt == "X":
                return render_xml(scan)
    return None


# ---------------------------------------------------------------------------
# ndiff
# ---------------------------------------------------------------------------

def _xml_hosts(text: str) -> dict:
    root = ET.fromstring(text)
    out = {}
    for h in root.findall("host"):
        addr = next((a.get("addr") for a in h.findall("address") if a.get("addrtype") in ("ipv4", "ipv6")), "")
        name = h.find("hostnames/hostname")
        ports = {}
        for p in h.findall("ports/port"):
            st = p.find("state")
            sv = p.find("service")
            ports[f"{p.get('portid')}/{p.get('protocol')}"] = (st.get("state") if st is not None else "?",
                                                                (sv.get("name") if sv is not None else ""),
                                                                " ".join(x for x in ((sv.get("product") if sv is not None else ""),
                                                                                    (sv.get("version") if sv is not None else "")) if x))
        out[addr] = {"name": name.get("name") if name is not None else "", "ports": ports}
    return out


def ndiff(old_text: str, new_text: str) -> str:
    try:
        a, b = _xml_hosts(old_text), _xml_hosts(new_text)
    except ET.ParseError:
        return "ndiff: error parsing XML: the files must be nmap -oX output"
    out = [f"-Nmap {nm.NMAP_VERSION} scan (baseline)", f"+Nmap {nm.NMAP_VERSION} scan (current)", ""]
    for ip in sorted(set(a) | set(b), key=nm.ip_key):
        ha, hb = a.get(ip), b.get(ip)
        label = lambda h: f"{h['name']} ({ip})" if h and h["name"] else ip  # noqa: E731
        if ha and not hb:
            out.append(f"-Host {label(ha)} is up")
            continue
        if hb and not ha:
            out.append(f"+Host {label(hb)} is up")
            for k, (st, svc, ver) in sorted(hb["ports"].items(), key=lambda kv: int(kv[0].split("/")[0])):
                out.append(f"+{k:<9} {st:<8} {svc} {ver}".rstrip())
            continue
        lines = []
        for k in sorted(set(ha["ports"]) | set(hb["ports"]), key=lambda x: int(x.split("/")[0])):
            pa, pb = ha["ports"].get(k), hb["ports"].get(k)
            if pa == pb:
                continue
            if pa:
                lines.append(f"-{k:<9} {pa[0]:<8} {pa[1]} {pa[2]}".rstrip())
            if pb:
                lines.append(f"+{k:<9} {pb[0]:<8} {pb[1]} {pb[2]}".rstrip())
        if lines:
            out.append(f" {label(hb)}:")
            out += lines
    if len(out) == 3:
        out.append("(no differences)")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# A tiny shell: cat / ls / grep / wc / ndiff and pipes from them (or from an nmap run) into grep / wc -l / sort
# ---------------------------------------------------------------------------

SHELL_CMDS = ("cat", "ls", "grep", "wc", "ndiff", "head", "tail", "sort", "uniq")
NET_CMDS = nmap_tools.NAMES  # answered from the host model; only at the start of a line


def is_shell(raw: str) -> bool:
    toks = (raw or "").strip().split(None, 1)
    return bool(toks) and toks[0] in SHELL_CMDS + NET_CMDS


def has_pipe(raw: str) -> bool:
    return "|" in (raw or "") and not (raw or "").strip().startswith(SHELL_CMDS)


def split_pipe(raw: str) -> list[str]:
    parts, cur, q = [], "", ""
    for ch in raw:
        if q:
            cur += ch
            if ch == q:
                q = ""
        elif ch in "'\"":
            q = ch
            cur += ch
        elif ch == "|":
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    parts.append(cur.strip())
    return [p for p in parts if p]


def _filter(cmd: str, text: str, files: dict) -> str:
    import shlex
    try:
        t = shlex.split(cmd)
    except ValueError as exc:
        raise nm.NmapError(f"{cmd}: {exc}")
    name, args = t[0], t[1:]
    lines = text.splitlines() if text is not None else None
    if name == "grep":
        flags, pat, rest = "", None, []
        for a in args:
            if a.startswith("-") and pat is None and len(a) > 1:
                flags += a[1:]
            elif pat is None:
                pat = a
            else:
                rest.append(a)
        if pat is None:
            raise nm.NmapError("usage: grep [-ivcE] PATTERN [FILE]")
        if lines is None:
            if not rest:
                raise nm.NmapError("grep: no input")
            lines = []
            for fn in rest:
                if fn not in files:
                    raise nm.NmapError(f"grep: {fn}: No such file or directory")
                lines += files[fn].splitlines()
        try:
            rx = re.compile(pat, re.I if "i" in flags else 0)
        except re.error:
            rx = re.compile(re.escape(pat), re.I if "i" in flags else 0)
        hit = [ln for ln in lines if bool(rx.search(ln)) != ("v" in flags)]
        return str(len(hit)) if "c" in flags else "\n".join(hit)
    if lines is None:
        if not args or args[-1] not in files:
            raise nm.NmapError(f"{name}: no input")
        lines = files[args[-1]].splitlines()
    if name == "wc":
        return str(len(lines)) if "-l" in args else f"{len(lines)} {sum(len(x.split()) for x in lines)} {sum(len(x) + 1 for x in lines)}"
    if name == "sort":
        return "\n".join(sorted(lines))
    if name == "uniq":
        return "\n".join(dict.fromkeys(lines))
    if name in ("head", "tail"):
        n = 10
        for i, a in enumerate(args):
            if a == "-n" and i + 1 < len(args) and args[i + 1].isdigit():
                n = int(args[i + 1])
            elif re.fullmatch(r"-\d+", a):
                n = int(a[1:])
        return "\n".join(lines[:n] if name == "head" else lines[-n:])
    if name == "cat":
        return "\n".join(lines)
    raise nm.NmapError(f"{name}: unsupported in a pipe")


def run_shell(raw: str, files: dict, initial: str | None = None, state: dict | None = None) -> str:
    """Run one shell line made only of the supported commands. Raises NmapError with a shell-like message."""
    import shlex
    parts = split_pipe(raw)
    text: str | None = initial
    for i, part in enumerate(parts):
        t = shlex.split(part)
        name = t[0] if t else ""
        if name in NET_CMDS and i == 0 and initial is None and state is not None:
            text = nmap_tools.run(state, t)
        elif name == "ls":
            text = "\n".join(sorted(files)) if files else ""
        elif name == "ndiff":
            if len(t) != 3:
                raise nm.NmapError("usage: ndiff <old.xml> <new.xml>")
            for fn in t[1:]:
                if fn not in files:
                    raise nm.NmapError(f"ndiff: {fn}: No such file or directory")
            text = ndiff(files[t[1]], files[t[2]])
        elif name == "cat":
            if len(t) < 2:
                if i == 0:
                    raise nm.NmapError("cat: no file given")
            else:
                chunks = []
                for fn in t[1:]:
                    if fn not in files:
                        raise nm.NmapError(f"cat: {fn}: No such file or directory")
                    chunks.append(files[fn].rstrip("\n"))
                text = "\n".join(chunks)
        elif name in SHELL_CMDS:
            text = _filter(part, text, files)
        else:
            raise nm.NmapError(f"{name or part}: command not found. This console runs nmap, ping, traceroute, nc, curl, dig, host, cat, ls, grep, wc, head, tail, sort, uniq and ndiff only.")
    return text or ""


def escape_xml(s: str) -> str:
    return escape(s)

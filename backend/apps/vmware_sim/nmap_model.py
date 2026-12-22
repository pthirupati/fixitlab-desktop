"""Ground-truth builders, port catalogues, command parsing and target expansion for the Nmap lab simulator.

The simulator is a MODEL of nmap's behaviour over a simulated lab network (nothing here sends a packet anywhere): it
follows the semantics documented in the Nmap reference guide (https://nmap.org/book/man.html) for the options it
supports and REFUSES the ones it does not, so a learner never gets a plausible-looking answer from a flag the model
ignores. `nmap_scan.py` runs scans over this model; `nmap_engine.py` owns sessions and grading.
"""

from __future__ import annotations

import ipaddress
import re
import shlex

NMAP_VERSION = "7.95"
MAX_ADDRESSES = 4096


class NmapError(Exception):
    """A command line real nmap would reject, or one this simulator refuses to guess at."""


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------

def port(number: int, state: str, service: str, version: str = "", product: str = "", proto: str = "tcp", **extra) -> dict:
    """One listening (or closed) port on a ground-truth host.

    `service` is the service that REALLY runs there; what an un-versioned scan prints is the nmap-services name for the
    port NUMBER (see `guess_service`). extras: extra (version info in brackets), tunnel ("ssl"), intensity (the
    --version-intensity needed to recognise it; nmap's default is 7), replies (UDP: answers nmap's probe payload),
    data (facts that NSE scripts report), flaky (looks filtered at -T5).
    """
    p = {"port": int(number), "proto": proto, "state": state, "service": service, "product": product, "version": version}
    p.update(extra)
    return p


def host(ip: str, hostname: str, mac: str, vendor: str, os_name: str, os_family: str, ports: list[dict], *,
         live: bool = True, icmp_blocked: bool = False, firewalled: bool = False, **extra) -> dict:
    """A ground-truth host.

    extras (all optional): fw (see `fw_action`), smb, fragile, ids, path, os_broad, ipid, lossy, kind.
    The legacy flags icmp_blocked / firewalled are still understood (see `host_fw`).
    """
    h = {"ip": ip, "hostname": hostname, "mac": mac, "vendor": vendor, "os": os_name, "os_family": os_family,
         "live": live, "icmp_blocked": icmp_blocked, "firewalled": firewalled, "ports": ports}
    h.update(extra)
    return h


# ---------------------------------------------------------------------------
# Port catalogues (the model's approximation of nmap-services frequency data)
# ---------------------------------------------------------------------------

_TCP_RANK = [80, 23, 443, 21, 22, 25, 3389, 110, 445, 139, 143, 53, 135, 3306, 8080, 1723, 111, 995, 993, 5900, 1025,
             587, 8888, 199, 1720, 465, 548, 113, 81, 6001, 10000, 514, 5060, 179, 1026, 2000, 8443, 8000, 32768, 554,
             26, 1433, 49152, 2001, 515, 8008, 49154, 1027, 5666, 646, 5000, 5631, 631, 49153, 8081, 2049, 88, 79, 5800,
             106, 2121, 1110, 49155, 6000, 513, 990, 5357, 427, 49156, 543, 544, 5101, 144, 7, 389, 8009, 3128, 444,
             9999, 5009, 7070, 5190, 3000, 5432, 1900, 3986, 13, 1029, 9, 5051, 6646, 49157, 1028, 873, 1755, 2717,
             4899, 9100, 119, 37]
_UDP_RANK = [631, 161, 137, 123, 138, 1434, 445, 135, 67, 53, 139, 500, 68, 520, 1900, 4500, 514, 49152, 162, 69, 5353,
             111, 49154, 1701, 998, 996, 997, 999, 3283, 1812, 1813, 2049, 5060, 427, 1645, 1646, 2222, 4444, 9200]


def _top1000(rank: list[int]) -> frozenset:
    pool = set(range(1, 1024)) | set(rank) | {3306, 5432, 1433, 8080, 8443, 3389, 5900, 8888, 9100, 10000, 32768}
    keep = set(rank) | {p for p in pool if p < 900}
    for p in sorted(pool - keep):
        if len(keep) >= 1000:
            break
        keep.add(p)
    return frozenset(sorted(keep)[:1000]) if len(keep) > 1000 else frozenset(keep)


TOP_TCP = list(dict.fromkeys(_TCP_RANK))
TOP_UDP = list(dict.fromkeys(_UDP_RANK))
DEFAULT_TCP = _top1000(TOP_TCP)
DEFAULT_UDP = _top1000(TOP_UDP)

_SERVICE_BY_PORT = {
    ("tcp", 7): "echo", ("tcp", 21): "ftp", ("tcp", 22): "ssh", ("tcp", 23): "telnet", ("tcp", 25): "smtp",
    ("tcp", 53): "domain", ("tcp", 80): "http", ("tcp", 88): "kerberos-sec", ("tcp", 110): "pop3",
    ("tcp", 111): "rpcbind", ("tcp", 135): "msrpc", ("tcp", 139): "netbios-ssn", ("tcp", 143): "imap",
    ("tcp", 389): "ldap", ("tcp", 443): "https", ("tcp", 445): "microsoft-ds", ("tcp", 465): "smtps",
    ("tcp", 514): "shell", ("tcp", 587): "submission", ("tcp", 631): "ipp", ("tcp", 873): "rsync",
    ("tcp", 993): "imaps", ("tcp", 995): "pop3s", ("tcp", 1433): "ms-sql-s", ("tcp", 1521): "oracle",
    ("tcp", 1723): "pptp", ("tcp", 2049): "nfs", ("tcp", 3128): "squid-http", ("tcp", 3306): "mysql",
    ("tcp", 3389): "ms-wbt-server", ("tcp", 5000): "upnp", ("tcp", 5432): "postgresql", ("tcp", 5900): "vnc",
    ("tcp", 5985): "wsman", ("tcp", 6000): "X11", ("tcp", 6379): "redis", ("tcp", 8000): "http-alt",
    ("tcp", 8008): "http", ("tcp", 8080): "http-proxy", ("tcp", 8081): "blackice-icecap", ("tcp", 8443): "https-alt",
    ("tcp", 8888): "sun-answerbook", ("tcp", 9100): "jetdirect", ("tcp", 9200): "wap-wsp", ("tcp", 10000): "snet-sensor-mgmt",
    ("tcp", 27017): "mongod", ("udp", 53): "domain", ("udp", 67): "dhcps", ("udp", 68): "dhcpc", ("udp", 69): "tftp",
    ("udp", 111): "rpcbind", ("udp", 123): "ntp", ("udp", 137): "netbios-ns", ("udp", 138): "netbios-dgm",
    ("udp", 161): "snmp", ("udp", 162): "snmptrap", ("udp", 500): "isakmp", ("udp", 514): "syslog",
    ("udp", 520): "route", ("udp", 631): "ipp", ("udp", 1434): "ms-sql-m", ("udp", 1900): "upnp",
    ("udp", 5353): "zeroconf",
}


def guess_service(port_no: int, proto: str = "tcp") -> str:
    """What nmap prints WITHOUT -sV: the nmap-services name registered for the port number, not what is listening."""
    return _SERVICE_BY_PORT.get((proto, int(port_no)), "unknown")


_SSL_GUESS = {"https", "https-alt", "imaps", "pop3s", "smtps", "ldaps"}


def guess_is_ssl(port_no: int) -> bool:
    return guess_service(port_no) in _SSL_GUESS


# ---------------------------------------------------------------------------
# Firewall model
# ---------------------------------------------------------------------------

def host_fw(h: dict) -> dict:
    """Normalise a host's packet filter: {tcp:{default, '<port>': rule}, udp:{...}, icmp, stateful}.

    A rule is "allow" | "drop" (no reply -> filtered) | "reject" (ICMP admin-prohibited -> filtered) or
    {"allow_from": [ips], "else": "drop"|"reject"} (only those source addresses get through).
    """
    fw = h.get("fw")
    if fw is not None:
        return {"tcp": fw.get("tcp") or {"default": "allow"}, "udp": fw.get("udp") or {"default": "allow"},
                "icmp": fw.get("icmp", "allow"), "stateful": bool(fw.get("stateful", True))}
    tcp: dict = {"default": "allow"}
    if h.get("firewalled"):
        tcp = {"default": "drop", "22": "allow"}
    return {"tcp": tcp, "udp": {"default": "drop"} if h.get("firewalled") else {"default": "allow"},
            "icmp": "drop" if (h.get("icmp_blocked") or h.get("firewalled")) else "allow",
            "stateful": bool(h.get("firewalled"))}


def fw_action(h: dict, proto: str, port_no: int, src: str, sport: int | None = None) -> str:
    rules = host_fw(h)[proto]
    rule = rules.get(str(int(port_no)), rules.get("default", "allow"))
    if isinstance(rule, dict):
        if src in (rule.get("allow_from") or []):
            return "allow"
        if rule.get("allow_src_port") is not None and sport is not None and int(sport) == int(rule["allow_src_port"]):
            return "allow"
        return rule.get("else", "drop")
    return rule


# ---------------------------------------------------------------------------
# Command parsing
# ---------------------------------------------------------------------------

_TIMING_NAMES = {"paranoid": 0, "sneaky": 1, "polite": 2, "normal": 3, "aggressive": 4, "insane": 5}

# Real nmap options (or categories) that exist but are deliberately not modelled: they fail honestly.
_NOT_MODELLED = {
    "-oS": "script-kiddie output", "-iR": "random targets", "-sM": "Maimon scans",
    "-sO": "IP protocol scans", "-b": "FTP bounce scans", "-S": "spoofed source addresses (needs -e and a reply path)",
    "--spoof-mac": "MAC spoofing", "-e": "interface selection", "--resume": "resuming scans", "--stylesheet": "XML stylesheets",
    "--dns-servers": "DNS servers", "--system-dns": "DNS options", "--unprivileged": "privilege overrides",
    "--privileged": "privilege overrides", "-PM": "netmask pings", "-PO": "IP protocol pings", "-PY": "SCTP pings",
}
_ACCEPTED_NOOP = {"-v", "-vv", "-vvv", "-d", "-dd", "-n", "--open", "--reason", "-PR", "--send-ip", "-Pn", "-sC",
                  "--version-light", "--version-all", "--traceroute", "-F", "-A", "-O", "-sV", "-sn", "-sP", "-PE", "-PP"}


def tokenize(flags) -> list[str]:
    if isinstance(flags, (list, tuple)):
        return [str(t) for t in flags]
    try:
        return shlex.split(str(flags or ""))
    except ValueError as exc:
        raise NmapError(f"could not parse the command line: {exc}")


def _ports_of(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if part == "-":
            out.extend(range(1, 65536))
            continue
        m = re.fullmatch(r"(\d*)-(\d*)", part)
        if m:
            lo = int(m.group(1)) if m.group(1) else 1
            hi = int(m.group(2)) if m.group(2) else 65535
            if lo > hi or hi > 65535:
                raise NmapError(f"Your port specifications are illegal. Example of proper form: \"-100,200-1024,T:3000-4000,U:60000-\" (got '{part}')")
            out.extend(range(max(lo, 1), hi + 1))
            continue
        if part.isdigit():
            if int(part) > 65535:
                raise NmapError(f"Your port specifications are illegal. Example of proper form: \"-100,200-1024,T:3000-4000,U:60000-\" (got '{part}')")
            out.append(int(part))
            continue
        raise NmapError(f"unsupported port specification '{part}': this lab environment takes port numbers and ranges only, not service names")
    return out


def parse_port_spec(spec: str) -> dict:
    """-p spec -> {"tcp": set|None, "udp": set|None}; T:/U: prefixes pick the protocol, bare numbers mean both."""
    tcp: set[int] = set()
    udp: set[int] = set()
    both: set[int] = set()
    proto = None
    chunks: list[tuple] = []
    for part in str(spec).split(","):
        part = part.strip()
        m = re.match(r"^([TUSP]):(.*)$", part)
        if m:
            proto = {"T": "tcp", "U": "udp"}.get(m.group(1))
            if proto is None:
                raise NmapError("SCTP ports (S:) are not modelled by this lab environment")
            part = m.group(2)
        if part:
            chunks.append((proto, part))
    for pr, part in chunks:
        ps = _ports_of(part)
        (tcp if pr == "tcp" else udp if pr == "udp" else both).update(ps)
    return {"tcp": (tcp | both) if (tcp or both) else None, "udp": (udp | both) if (udp or both) else None,
            "explicit_proto": any(c[0] for c in chunks)}


_DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)?")
_ARG_OPTS = {"--min-rate": "min_rate", "--max-rate": "max_rate", "--max-retries": "max_retries", "--host-timeout": "host_timeout",
             "--scan-delay": "scan_delay", "--max-scan-delay": None, "--min-parallelism": None, "--max-parallelism": None,
             "--min-hostgroup": None, "--max-hostgroup": None, "--initial-rtt-timeout": None, "--max-rtt-timeout": None,
             "--min-rtt-timeout": None, "--max-os-tries": None, "--data-length": "data_length", "--mtu": "mtu",
             "--source-port": "sport", "-g": "sport", "--excludefile": "exclude_file", "-iL": "input_list",
             "--script-args": "script_args_raw", "--script-args-file": None, "--ttl": None}
_NOOP_FLAGS = {"-v", "-vv", "-vvv", "-d", "-dd", "--send-ip", "-R", "--osscan-guess", "--fuzzy", "--randomize-hosts", "-r",
               "--defeat-rst-ratelimit", "--defeat-icmp-ratelimit", "--system-dns", "--script-trace", "--version-trace"}


def parse_duration(txt: str, name: str) -> float:
    m = _DURATION.fullmatch(str(txt).strip())
    if not m:
        raise NmapError(f"{name} is not a valid time value (examples: 30s, 5m, 1h, 500ms)")
    n, unit = float(m.group(1)), m.group(2) or "s"
    return n * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]


def _parse_script_args(raw: str) -> dict:
    out: dict = {}
    for part in re.findall(r"[^,]+(?:=\{[^}]*\})?", raw or ""):
        k, _, v = part.partition("=")
        if k.strip():
            out[k.strip()] = v.strip().strip("'\"")
    return out


def parse_options(flags, sudo: bool) -> dict:
    """Parse the option tokens into a capabilities dict, or raise NmapError for anything unsupported."""
    toks = tokenize(flags)
    o = {"ping_only": False, "types": [], "version": False, "os": False, "scripts": [], "default_scripts": False,
         "aggressive": False, "pn": False, "probes": [], "ports": None, "fast": False, "top": None, "exclude": [],
         "timing": 3, "reason": False, "open_only": False, "traceroute": False, "intensity": 7, "idle": None,
         "no_dns": False, "targets": [], "sudo": bool(sudo), "raw": toks,
         "list_scan": False, "ipv6": False, "outputs": [], "input_list": None, "exclude_file": None, "script_args": {},
         "min_rate": None, "max_rate": None, "max_retries": None, "host_timeout": None, "scan_delay": None,
         "frag": False, "mtu": None, "decoys": [], "data_length": None, "sport": None, "packet_trace": False,
         "osscan_limit": False, "accepted_noop": []}
    i = 0

    def need(name: str) -> str:
        nonlocal i
        if i + 1 >= len(toks):
            raise NmapError(f"option {name} requires an argument")
        i += 1
        return toks[i]

    def int_arg(name: str, val: str, lo: int = 0, hi: int = 10 ** 9) -> int:
        if not re.fullmatch(r"\d+", str(val)) or not lo <= int(val) <= hi:
            raise NmapError(f"{name} must be a whole number between {lo} and {hi}")
        return int(val)

    while i < len(toks):
        t = toks[i]
        if not t.startswith("-"):
            o["targets"].append(t)
            i += 1
            continue
        if t in _NOT_MODELLED:
            raise NmapError(f"nmap option {t} ({_NOT_MODELLED[t]}) is not supported by this lab environment. "
                            "Real nmap accepts it; the lab will not guess at what it would have done.")
        base, eq, inline = t.partition("=") if t.startswith("--") else (t, "", "")
        if base in _ARG_OPTS or (t.startswith("-g") and len(t) > 2 and t[2:].isdigit()):
            if t.startswith("-g") and base not in _ARG_OPTS:
                base, val = "-g", t[2:]
            else:
                val = inline if eq else need(base)
            key = _ARG_OPTS.get(base)
            if key in ("min_rate", "max_rate"):
                o[key] = int_arg(base, val, 1, 10_000_000)
            elif key == "max_retries":
                o[key] = int_arg(base, val, 0, 100)
            elif key in ("host_timeout", "scan_delay"):
                o[key] = parse_duration(val, base)
            elif key == "data_length":
                o[key] = int_arg(base, val, 0, 1400)
            elif key == "mtu":
                n = int_arg(base, val, 8, 1500)
                if n % 8:
                    raise NmapError("Warning: fragment size must be a multiple of 8 (--mtu)")
                o["mtu"], o["frag"] = n, True
            elif key == "sport":
                o[key] = int_arg(base, val, 0, 65535)
            elif key == "script_args_raw":
                o["script_args"].update(_parse_script_args(val))
            elif key:
                o[key] = val
            i += 1
            continue
        if t in ("-oN", "-oX", "-oG", "-oA") or (len(t) > 3 and t[:3] in ("-oN", "-oX", "-oG", "-oA") and t[3:]):
            fmt, target = t[:3], (t[3:] or need(t))
            o["outputs"].append((fmt[2], target))
            i += 1
            continue
        if t == "-sL":
            o["list_scan"] = True
            o["ping_only"] = True
            i += 1
            continue
        if t == "-6":
            o["ipv6"] = True
        elif t == "-f":
            o["frag"] = True
        elif t == "--packet-trace":
            o["packet_trace"] = True
        elif t == "--osscan-limit":
            o["osscan_limit"] = True
        elif t == "-D" or (t.startswith("-D") and len(t) > 2):
            val = need("-D") if t == "-D" else t[2:]
            decoys = [d for d in val.split(",") if d]
            if not decoys or any(not (d == "ME" or d.startswith("RND") or re.fullmatch(r"[0-9a-fA-F.:]+", d)) for d in decoys):
                raise NmapError(f"-D takes a comma-separated list of decoy addresses, RND:<n> and ME (got '{val}')")
            o["decoys"] = decoys
        elif t in _NOOP_FLAGS:
            if t not in ("-v", "-vv", "-vvv", "-d", "-dd", "--send-ip"):
                o["accepted_noop"].append(t)
        elif t == "-p":
            _set_ports(o, need("-p"))
        elif t.startswith("-p") and len(t) > 2 and not t.startswith(("-pn", "-p-")) and not t.startswith(("-Pn",)):
            _set_ports(o, t[2:])
        elif t == "-p-":
            _set_ports(o, "-")
        elif t.startswith("--top-ports"):
            val = t.split("=", 1)[1] if "=" in t else need("--top-ports")
            if not val.isdigit() or int(val) < 1:
                raise NmapError("--top-ports requires a positive number")
            o["top"] = int(val)
        elif t.startswith("--exclude") and not t.startswith("--excludefile"):
            val = t.split("=", 1)[1] if "=" in t else need("--exclude")
            o["exclude"].extend(x for x in val.split(",") if x)
        elif t.startswith("--script") and not t.startswith("--script-args"):
            val = t.split("=", 1)[1] if "=" in t else need("--script")
            _add_scripts(o, val)
        elif t.startswith("--version-intensity"):
            val = t.split("=", 1)[1] if "=" in t else need("--version-intensity")
            if not val.isdigit() or not 0 <= int(val) <= 9:
                raise NmapError("--version-intensity must be between 0 and 9")
            o["intensity"] = int(val)
        elif t == "--version-light":
            o["intensity"] = 2
        elif t == "--version-all":
            o["intensity"] = 9
        elif t == "-sI" or (t.startswith("-sI") and len(t) > 3):
            val = need("-sI") if t == "-sI" else t[3:]
            o["idle"] = val
            o["types"].append("I")
        elif re.fullmatch(r"-s[STUAVCnPFNXW]+", t):
            for ch in t[2:]:
                if ch in "STUAFNXW":
                    o["types"].append(ch)
                elif ch == "V":
                    o["version"] = True
                elif ch == "C":
                    o["default_scripts"] = True
                elif ch in ("n", "P"):
                    o["ping_only"] = True
        elif t in ("-sn", "-sP"):
            o["ping_only"] = True
        elif t == "-Pn" or t == "-PN":
            o["pn"] = True
        elif t == "-PE":
            o["probes"].append(("PE", []))
        elif t == "-PP":
            o["probes"].append(("PP", []))
        elif t == "-PR":
            o["probes"].append(("PR", []))
        elif re.fullmatch(r"-P[SAU][\d,\-]*", t):
            plist = _ports_of(t[3:]) if t[3:] else {"PS": [80], "PA": [80], "PU": [40125]}[t[:3]]
            o["probes"].append((t[1:3], plist))
        elif t == "-O":
            o["os"] = True
        elif t == "-A":
            o["aggressive"] = True
        elif t == "-F":
            o["fast"] = True
        elif t == "-n":
            o["no_dns"] = True
        elif t == "--open":
            o["open_only"] = True
        elif t == "--reason":
            o["reason"] = True
        elif t == "--traceroute":
            o["traceroute"] = True
        elif re.fullmatch(r"-T[0-5]", t):
            o["timing"] = int(t[2])
        elif t == "-T":
            name = need("-T").lower()
            if name not in _TIMING_NAMES:
                raise NmapError(f"Unknown timing template '{name}'")
            o["timing"] = _TIMING_NAMES[name]
        elif re.fullmatch(r"-T[a-z]+", t) and t[2:].lower() in _TIMING_NAMES:
            o["timing"] = _TIMING_NAMES[t[2:].lower()]
        else:
            raise NmapError(f"nmap: unrecognized option '{t}' in this lab environment. "
                            "It is either not a real nmap option or not one the lab models.")
        i += 1
    if o["aggressive"]:
        o["version"], o["os"], o["default_scripts"], o["traceroute"] = True, True, True, True
    return o


def _set_ports(o: dict, spec: str) -> None:
    o["ports"] = parse_port_spec(spec)


def _add_scripts(o: dict, val: str) -> None:
    if "/" in val or val.endswith(".nse"):
        raise NmapError("--script file paths and .nse files are not supported by this lab environment: "
                        "name scripts, categories or boolean expressions of them")
    o["scripts"].extend(x for x in (s.strip() for s in _split_script_list(val)) if x)


def _split_script_list(val: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in val:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


# ---------------------------------------------------------------------------
# Targets
# ---------------------------------------------------------------------------

def _octet(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m:
            raise ValueError(spec)
        lo = int(m.group(1))
        hi = int(m.group(2)) if m.group(2) is not None else lo
        if not (0 <= lo <= hi <= 255):
            raise ValueError(spec)
        out.extend(range(lo, hi + 1))
    return out


def expand_spec(spec: str, inv: dict) -> list[str]:
    """One target spec -> addresses: IP, CIDR, per-octet ranges/lists (10.10.10.1-50, 10.10.10-11.1,5) or a lab hostname."""
    spec = spec.strip()
    if not spec:
        return []
    if ":" in spec:
        try:
            if "/" in spec:
                net6 = ipaddress.ip_network(spec, strict=False)
                if net6.version != 6 or net6.num_addresses > MAX_ADDRESSES:
                    raise ValueError(spec)
                return [str(a) for a in net6]
            return [str(ipaddress.IPv6Address(spec))]
        except ValueError:
            raise NmapError(f"Failed to resolve \"{spec}\".")
    if "/" in spec:
        try:
            net = ipaddress.ip_network(spec, strict=False)
        except ValueError:
            raise NmapError(f"Failed to resolve \"{spec}\".")
        if net.num_addresses > MAX_ADDRESSES:
            raise NmapError(f"{spec} is {net.num_addresses} addresses; the lab environment scans at most {MAX_ADDRESSES} at a time")
        return [str(a) for a in (net.hosts() if net.prefixlen < 31 else net)]
    parts = spec.split(".")
    if len(parts) == 4 and all(re.fullmatch(r"[\d,\-]+", p) for p in parts):
        try:
            octs = [_octet(p) for p in parts]
        except ValueError:
            raise NmapError(f"Failed to resolve \"{spec}\".")
        total = 1
        for o in octs:
            total *= len(o)
        if total > MAX_ADDRESSES:
            raise NmapError(f"{spec} is {total} addresses; the lab environment scans at most {MAX_ADDRESSES} at a time")
        return [f"{a}.{b}.{c}.{d}" for a in octs[0] for b in octs[1] for c in octs[2] for d in octs[3]]
    for h in inv.get("hosts", []):
        if h.get("hostname") and h["hostname"].lower() == spec.lower():
            return [h["ip"]]
    raise NmapError(f"Failed to resolve \"{spec}\". WARNING: No targets were specified, so 0 hosts scanned.")


def ip_key(ip: str) -> int:
    try:
        return int(ipaddress.ip_address(ip))
    except ValueError:
        return 0


def expand_targets(specs: list[str], excludes: list[str], inv: dict) -> list[str]:
    ips: set[str] = set()
    for s in specs:
        ips.update(expand_spec(s, inv))
    if len(ips) > MAX_ADDRESSES:
        raise NmapError(f"more than {MAX_ADDRESSES} addresses requested; narrow the target")
    for e in excludes:
        ips.difference_update(expand_spec(e, inv))
    return sorted(ips, key=ip_key)


def in_networks(ip: str, inv: dict) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a in ipaddress.ip_network(n, strict=False) for n in (inv.get("networks") or [inv["subnet"]]))


def is_local(ip: str, inv: dict) -> bool:
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(inv["subnet"], strict=False)
    except ValueError:
        return False


def find_host(inv: dict, ip: str) -> dict | None:
    for h in inv["hosts"]:
        if h["ip"] == ip:
            return h
    for h in inv["hosts"]:
        if h.get("ip6") and h["ip6"] == ip:
            return h
    return None


def compress_ranges(ports) -> list[list[int]]:
    out: list[list[int]] = []
    for p in sorted(ports):
        if out and p == out[-1][1] + 1:
            out[-1][1] = p
        else:
            out.append([p, p])
    return out

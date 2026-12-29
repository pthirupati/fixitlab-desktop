"""The small network utilities an operator reaches for next to nmap: ping, traceroute, nc, curl, dig and host.

They answer from the same host model the scans use (the same packet filter decides), and they are SIMULATED: nothing is
sent. They are for checking by hand; they are not scans, so they add no evidence that a finding or a task can rest on.
"""
from __future__ import annotations

from . import nmap_model as nm

NAMES = ("ping", "traceroute", "nc", "curl", "dig", "host")
USAGE = {
    "ping": "usage: ping [-c count] <host>", "traceroute": "usage: traceroute <host>",
    "nc": "usage: nc -z[v] [-u] <host> <port>[-<port>]", "curl": "usage: curl [-I] [-s] [-k] <http://host[:port]/>",
    "dig": "usage: dig [+short] <name> | dig [+short] -x <address>", "host": "usage: host <name or address>",
}
NOTE = "# simulated: answered from the lab model; this is not scan evidence"
MAX_PORTS = 100


def _err(text: str) -> nm.NmapError:
    return nm.NmapError(text)


def _by_name(inv: dict, name: str) -> dict | None:
    want = name.lower().rstrip(".")
    for h in inv["hosts"]:
        full = (h.get("hostname") or "").lower()
        if full and want in (full, full.split(".")[0]):
            return h
    return None


def _resolve(state: dict, tool: str, target: str) -> tuple[str, dict | None]:
    """(address, host or None) of a target that is on the lab network and inside the authorised scope."""
    inv = state["inventory"]
    h = nm.find_host(inv, target) or _by_name(inv, target)
    ip = h["ip"] if h else target
    if not h and not nm.in_networks(ip, inv):
        raise _err(f"{tool}: {target}: Name or service not known (only hosts of the lab network exist)")
    from . import nmap_scan  # imported here: nmap_scan itself imports nmap_ext, which imports this module

    allowed = nmap_scan.scope_allowed(state)
    if allowed is not None and ip not in allowed:
        raise _err(f"{tool}: {ip} is outside the authorised scope; nothing was sent.")
    return ip, h if h and h.get("live") else None


def _split(tool: str, args: list, flags: str, valued: str = "") -> tuple[set, dict, list]:
    seen, values, rest, i = set(), {}, [], 0
    while i < len(args):
        a = args[i]
        if len(a) > 1 and a[0] == "-":
            if a[1] in valued:
                v = a[2:] or (args[i + 1] if i + 1 < len(args) else "")
                i += 0 if a[2:] else 1
                values[a[1]] = v
            elif all(c in flags for c in a[1:]):
                seen |= set(a[1:])
            else:
                raise _err(f"{tool}: invalid option '{a}'. {USAGE[tool]}")
        else:
            rest.append(a)
        i += 1
    return seen, values, rest


def _ping(state: dict, args: list) -> str:
    _, values, rest = _split("ping", args, "n", "c")
    if len(rest) != 1 or not values.get("c", "3").isdigit():
        raise _err(USAGE["ping"])
    count = max(1, min(int(values.get("c", "3")), 10))
    ip, h = _resolve(state, "ping", rest[0])
    up = bool(h) and nm.host_fw(h)["icmp"] == "allow"
    lines = [f"PING {rest[0]} ({ip}) 56(84) bytes of data."]
    if up:
        lines += [f"64 bytes from {ip}: icmp_seq={i} ttl={128 if h.get('os_family') == 'windows' else 64} time=0.{80 + i} ms"
                  for i in range(1, count + 1)]
    got = count if up else 0
    lines += ["", f"--- {rest[0]} ping statistics ---",
              f"{count} packets transmitted, {got} received, {100 - 100 * got // count}% packet loss"]
    return "\n".join(lines)


def _traceroute(state: dict, args: list) -> str:
    _, _, rest = _split("traceroute", args, "n")
    if len(rest) != 1:
        raise _err(USAGE["traceroute"])
    inv = state["inventory"]
    ip, h = _resolve(state, "traceroute", rest[0])
    path = (h or {}).get("path")
    if path is None:
        path = [] if nm.is_local(ip, inv) else [{"addr": inv["gateway"]}]
    lines = [f"traceroute to {rest[0]} ({ip}), 30 hops max, 60 byte packets"]
    for i, hop in enumerate(path, 1):
        lines.append(f"{i:2}  * * *" if hop.get("silent") else f"{i:2}  {hop['addr']}  {0.4 + 0.5 * i:.2f} ms")
    last = len(path) + 1
    answers = bool(h) and nm.host_fw(h)["icmp"] == "allow"
    lines.append(f"{last:2}  {ip}  {0.4 + 0.5 * last:.2f} ms" if answers else f"{last:2}  * * *")
    return "\n".join(lines)


def _port(h: dict, number: int, proto: str) -> dict | None:
    return next((p for p in h["ports"] if p["port"] == number and p.get("proto", "tcp") == proto), None)


def _probe(state: dict, h: dict | None, number: int, proto: str) -> str:
    if not h:
        return "filtered"
    from . import nmap_scan

    src = state["inventory"]["scanner_ip"]
    if proto == "udp":
        return nmap_scan._state_udp(h, _port(h, number, "udp"), number, src, False)[0]
    return nmap_scan._state_tcp(h, _port(h, number, "tcp"), number, "T", src, 3)[0]


def _nc(state: dict, args: list) -> str:
    flags, values, rest = _split("nc", args, "zvun", "w")
    if len(rest) != 2 or "z" not in flags:
        raise _err(USAGE["nc"] + " (this console supports port checks with -z only)")
    lo, _, hi = rest[1].partition("-")
    if not lo.isdigit() or not (hi or lo).isdigit() or not 1 <= int(lo) <= int(hi or lo) <= 65535 or int(hi or lo) - int(lo) >= MAX_PORTS:
        raise _err(f"nc: port range not valid (at most {MAX_PORTS} ports)")
    ip, h = _resolve(state, "nc", rest[0])
    proto = "udp" if "u" in flags else "tcp"
    lines = []
    for n in range(int(lo), int(hi or lo) + 1):
        got = _probe(state, h, n, proto)
        if got.startswith("open"):
            lines.append(f"Connection to {ip} {n} port [{proto}/{nm.guess_service(n)}] succeeded!")
        else:
            why = "Connection refused" if got == "closed" else "Connection timed out"
            lines.append(f"nc: connect to {ip} port {n} ({proto}) failed: {why}")
    return "\n".join(lines)


def _curl(state: dict, args: list) -> str:
    flags, _, rest = _split("curl", args, "Isk")
    if len(rest) != 1:
        raise _err(USAGE["curl"])
    url = rest[0] if "://" in rest[0] else "http://" + rest[0]
    scheme, _, tail = url.partition("://")
    target, _, _path = tail.partition("/")
    name, _, port_text = target.partition(":")
    if scheme not in ("http", "https") or (port_text and not port_text.isdigit()):
        raise _err(USAGE["curl"])
    number = int(port_text or (443 if scheme == "https" else 80))
    ip, h = _resolve(state, "curl", name)
    got = _probe(state, h, number, "tcp")
    if got != "open":
        code, why = (7, "Connection refused") if got == "closed" else (28, "Connection timed out")
        raise _err(f"curl: ({code}) Failed to connect to {ip} port {number}: {why}")
    p = _port(h, number, "tcp")
    service = p.get("service") or ""
    if not service.startswith("http") and service != "ssl/http":
        banner = f"{p.get('product', '')} {p.get('version', '')}".strip()
        raise _err("curl: (1) Received HTTP/0.9 when not allowed" + (f" (the service answered as {banner})" if banner else ""))
    tls = p.get("tunnel") == "ssl" or service == "https"
    if scheme == "https" and not tls:
        raise _err("curl: (35) OpenSSL: wrong version number (the port does not speak TLS)")
    server = "/".join(x for x in (p.get("product"), p.get("version")) if x)
    status = "400 Bad Request" if tls and scheme == "http" else "200 OK"
    head = [f"HTTP/1.1 {status}"] + ([f"Server: {server}"] if server else []) + ["Content-Type: text/html"]
    if "I" in flags:
        return "\n".join(head)
    title = (p.get("data") or {}).get("http_title") or ""
    return f"<html><head><title>{title}</title></head><body>(page body not modelled)</body></html>"


def _lookup(state: dict, tool: str, args: list) -> str:
    short = "+short" in args
    reverse = "-x" in args
    rest = [a for a in args if a not in ("+short", "-x")]
    if len(rest) != 1:
        raise _err(USAGE[tool])
    inv, q = state["inventory"], rest[0]
    by_address = nm.find_host(inv, q)
    if tool == "host" and by_address:
        reverse = True
    if reverse:
        name = (by_address or {}).get("hostname") or ""
        ptr = ".".join(reversed(q.split("."))) + ".in-addr.arpa"
        if tool == "host":
            return f"{ptr} domain name pointer {name}." if name else f"Host {ptr}. not found: 3(NXDOMAIN)"
        return (f"{name}." if name else "") if short else f";; status: {'NOERROR' if name else 'NXDOMAIN'}\n{ptr}. 300 IN PTR {name}."
    h = _by_name(inv, q)
    if tool == "host":
        return f"{h['hostname']} has address {h['ip']}" if h else f"Host {q} not found: 3(NXDOMAIN)"
    if short:
        return h["ip"] if h else ""
    return f";; status: {'NOERROR' if h else 'NXDOMAIN'}" + (f"\n{h['hostname']}. 300 IN A {h['ip']}" if h else "")


def run(state: dict, argv: list) -> str:
    """The output of one utility, ending with the line that says it is simulated."""
    name, args = argv[0], argv[1:]
    if name in ("dig", "host"):
        text = _lookup(state, name, args)
        return text if "+short" in args else f"{text}\n{NOTE}"
    text = {"ping": _ping, "traceroute": _traceroute, "nc": _nc, "curl": _curl}[name](state, args)
    return f"{text}\n{NOTE}"

"""
In-memory Wireshark packet-capture simulator for training labs.

Models a realistic captured packet set so a learner can open an in-app
Wireshark-like UI: a packet list, a capture filter (BPF-like, decides what was
captured off the wire), a display filter (Wireshark display syntax, decides what
is shown of the capture), "Follow TCP Stream" reassembly, and packet
selection/marking. The engine tracks the applied filters and the resulting
filtered view in session state.

Mirrors the cache-backed pattern of the sibling engines (vmware_sim/engine.py,
k8s_engine.py, docker_engine.py, monitoring_engine.py): SESSION_TTL=7200,
_session_key, _load_session/_save_session via the Django cache as JSON,
_base_inventory, per-scenario presets, _ensure_session, get_state, apply_action,
drop_session — plus validate_wireshark_lab(session_id, slug)->(bool, message).

Public API:
    get_state(session_id, scenario_slug) ->
        {session_id, scenario_slug, inventory, summary, events}
    apply_action(session_id, action, payload) -> {ok, message, ...}
    drop_session(session_id)
    validate_wireshark_lab(session_id, scenario_slug) -> (bool, message)

No external Wireshark/tshark process; everything is mock state in the Django
cache (Redis in production) for multi-worker safety.
"""

from __future__ import annotations

import logging

import copy
import functools
import ipaddress
import re
import time
from typing import Any

from apps.labs.provisioner.simulation import sim_adapters, sim_store

logger = logging.getLogger(__name__)

from . import wireshark_dfilter as dfl
from . import wireshark_labs as wlabs
from .wireshark_v2_facades import apply_v2_action, ensure_v2, rebuild_analysis, v2_public

SEEN_CAP = 300
SESSION_TTL = 7200  # 2-hour TTL matching VMware/K8s/Docker/monitoring sessions


def _session_key(session_id: str) -> str:
    return f"wireshark_session:{session_id}"


def _load_session(session_id: str) -> dict | None:
    return sim_store.load(session_id, "wireshark")


def _save_session(session_id: str, entry: dict) -> None:
    sim_store.save(session_id, "wireshark", entry)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _event(message: str, severity: str = "info") -> dict:
    return {"time": _now_iso(), "message": message, "severity": severity}


# ---------------------------------------------------------------------------
# Packet model
# ---------------------------------------------------------------------------
#
# A packet is a flat dict so it serializes cleanly to/from the cache:
#   no, time, src, dst, protocol, src_port, dst_port, length, info,
#   tcp_flags (e.g. "SYN", "SYN, ACK", "PSH, ACK", "RST"), stream_id.
# HTTP/DNS/TLS packets ride on TCP/UDP and carry the same stream_id as their
# transport so "Follow TCP Stream" reassembles the application exchange.

# Well-known hosts used across scenarios.
_CLIENT = "10.0.0.15"
_WEB = "93.184.216.34"        # example.com web server
_API = "10.0.0.80"            # internal API host
_DNS = "10.0.0.1"             # local resolver
_BADHOST = "198.51.100.23"    # a host that resets connections


def _pkt(no, t, src, dst, proto, sport, dport, length, info, flags="", stream=None):
    return {
        "no": no,
        "time": round(t, 6),
        "src": src,
        "dst": dst,
        "protocol": proto,
        "src_port": sport,
        "dst_port": dport,
        "length": length,
        "info": info,
        "tcp_flags": flags,
        "stream_id": stream,
    }


def _full_packet_set() -> list[dict]:
    """The complete set of packets present *on the wire* before any capture
    filter is applied. The capture filter selects a subset of these; the display
    filter then narrows what is shown of the captured subset.

    Streams:
      0  HTTP GET to example.com (port 80) — the headline web conversation
      1  DNS A lookup for example.com (UDP 53)
      2  HTTPS/TLS handshake to the API host (port 443)
      3  SSH noise (port 22) — background traffic to filter out
      4  A broken TCP conversation: retransmissions then a RST (port 8080)
    """
    p: list[dict] = []
    n = 1

    # --- Stream 1: DNS lookup for example.com (UDP 53) ---
    p.append(_pkt(n, 0.000000, _CLIENT, _DNS, "DNS", 51514, 53, 74,
                  "Standard query 0x1a2b A example.com", stream=1)); n += 1
    p.append(_pkt(n, 0.012300, _DNS, _CLIENT, "DNS", 53, 51514, 90,
                  "Standard query response 0x1a2b A example.com A 93.184.216.34", stream=1)); n += 1

    # --- Stream 0: HTTP GET to example.com (TCP 80) ---
    p.append(_pkt(n, 0.050000, _CLIENT, _WEB, "TCP", 49170, 80, 74,
                  "49170 > 80 [SYN] Seq=0 Win=64240 Len=0 MSS=1460", "SYN", stream=0)); n += 1
    p.append(_pkt(n, 0.078000, _WEB, _CLIENT, "TCP", 80, 49170, 74,
                  "80 > 49170 [SYN, ACK] Seq=0 Ack=1 Win=65535 Len=0", "SYN, ACK", stream=0)); n += 1
    p.append(_pkt(n, 0.078500, _CLIENT, _WEB, "TCP", 49170, 80, 66,
                  "49170 > 80 [ACK] Seq=1 Ack=1 Win=64240 Len=0", "ACK", stream=0)); n += 1
    p.append(_pkt(n, 0.079000, _CLIENT, _WEB, "HTTP", 49170, 80, 187,
                  "GET /index.html HTTP/1.1 Host: example.com", "PSH, ACK", stream=0)); n += 1
    p.append(_pkt(n, 0.110000, _WEB, _CLIENT, "TCP", 80, 49170, 66,
                  "80 > 49170 [ACK] Seq=1 Ack=122 Win=65535 Len=0", "ACK", stream=0)); n += 1
    p.append(_pkt(n, 0.140000, _WEB, _CLIENT, "HTTP", 80, 49170, 512,
                  "HTTP/1.1 200 OK (text/html) Content-Length: 1256", "PSH, ACK", stream=0)); n += 1
    p.append(_pkt(n, 0.140500, _CLIENT, _WEB, "TCP", 49170, 80, 66,
                  "49170 > 80 [ACK] Seq=122 Ack=447 Win=63794 Len=0", "ACK", stream=0)); n += 1
    p.append(_pkt(n, 0.300000, _CLIENT, _WEB, "TCP", 49170, 80, 66,
                  "49170 > 80 [FIN, ACK] Seq=122 Ack=447 Win=63794 Len=0", "FIN, ACK", stream=0)); n += 1
    p.append(_pkt(n, 0.330000, _WEB, _CLIENT, "TCP", 80, 49170, 66,
                  "80 > 49170 [FIN, ACK] Seq=447 Ack=123 Win=65535 Len=0", "FIN, ACK", stream=0)); n += 1

    # --- Stream 2: TLS handshake to API host (TCP 443) ---
    p.append(_pkt(n, 0.400000, _CLIENT, _API, "TCP", 49180, 443, 74,
                  "49180 > 443 [SYN] Seq=0 Win=64240 Len=0", "SYN", stream=2)); n += 1
    p.append(_pkt(n, 0.420000, _API, _CLIENT, "TCP", 443, 49180, 74,
                  "443 > 49180 [SYN, ACK] Seq=0 Ack=1 Win=65535 Len=0", "SYN, ACK", stream=2)); n += 1
    p.append(_pkt(n, 0.420500, _CLIENT, _API, "TCP", 49180, 443, 66,
                  "49180 > 443 [ACK] Seq=1 Ack=1 Win=64240 Len=0", "ACK", stream=2)); n += 1
    p.append(_pkt(n, 0.421000, _CLIENT, _API, "TLS", 49180, 443, 583,
                  "Client Hello (SNI=api.internal.lab)", "PSH, ACK", stream=2)); n += 1
    p.append(_pkt(n, 0.450000, _API, _CLIENT, "TLS", 443, 49180, 1414,
                  "Server Hello, Certificate, Server Key Exchange", "PSH, ACK", stream=2)); n += 1
    p.append(_pkt(n, 0.470000, _CLIENT, _API, "TLS", 49180, 443, 140,
                  "Client Key Exchange, Change Cipher Spec, Finished", "PSH, ACK", stream=2)); n += 1
    p.append(_pkt(n, 0.490000, _API, _CLIENT, "TLS", 443, 49180, 300,
                  "Application Data", "PSH, ACK", stream=2)); n += 1

    # --- Stream 3: SSH background noise (TCP 22) ---
    p.append(_pkt(n, 0.500000, _CLIENT, _API, "TCP", 49200, 22, 74,
                  "49200 > 22 [SYN] Seq=0 Win=64240 Len=0", "SYN", stream=3)); n += 1
    p.append(_pkt(n, 0.520000, _API, _CLIENT, "TCP", 22, 49200, 74,
                  "22 > 49200 [SYN, ACK] Seq=0 Ack=1 Win=65535 Len=0", "SYN, ACK", stream=3)); n += 1
    p.append(_pkt(n, 0.520500, _CLIENT, _API, "SSH", 49200, 22, 120,
                  "Client: Protocol (SSH-2.0-OpenSSH_9.2)", "PSH, ACK", stream=3)); n += 1
    p.append(_pkt(n, 0.540000, _API, _CLIENT, "SSH", 22, 49200, 120,
                  "Server: Protocol (SSH-2.0-OpenSSH_9.2)", "PSH, ACK", stream=3)); n += 1

    # --- Stream 4: BROKEN TCP conversation — retransmissions then RST (TCP 8080) ---
    p.append(_pkt(n, 0.600000, _CLIENT, _BADHOST, "TCP", 49210, 8080, 74,
                  "49210 > 8080 [SYN] Seq=0 Win=64240 Len=0", "SYN", stream=4)); n += 1
    p.append(_pkt(n, 1.600000, _CLIENT, _BADHOST, "TCP", 49210, 8080, 74,
                  "[TCP Retransmission] 49210 > 8080 [SYN] Seq=0 Win=64240 Len=0", "SYN", stream=4)); n += 1
    p.append(_pkt(n, 3.600000, _CLIENT, _BADHOST, "TCP", 49210, 8080, 74,
                  "[TCP Retransmission] 49210 > 8080 [SYN] Seq=0 Win=64240 Len=0", "SYN", stream=4)); n += 1
    p.append(_pkt(n, 3.650000, _BADHOST, _CLIENT, "TCP", 8080, 49210, 66,
                  "[TCP RST] 8080 > 49210 [RST, ACK] Seq=1 Ack=1 Win=0 Len=0", "RST, ACK", stream=4)); n += 1

    return p


# ---------------------------------------------------------------------------
# Live traffic derived from the co-located nmap session
# ---------------------------------------------------------------------------
#
# The wireshark and nmap engines are keyed by the same LabSession id (see
# vmware_sim/views.py), so a learner who runs `nmap` in one pane and opens the
# capture in the other is looking at one machine's network. Scans the learner
# actually ran therefore have to show up on the wire — a capture that stays
# byte-identical while you port-scan a /24 is the tell that it is a fixture.
#
# Two invariants keep this from breaking existing labs, and both are load
# bearing:
#
#   1. ADDITIVE ONLY. The fixed five streams are always present, so every
#      preset that grades on them (stream 0 isolation, the RST in stream 4,
#      the HTTP-vs-DNS capture-filter lab) keeps grading exactly as before.
#      Scan packets get stream ids from _SCAN_STREAM_BASE up so they can never
#      alias a fixed stream id.
#   2. NO PORT COLLISION WITH GRADED TRAFFIC. The `isolate-conversation`
#      preset passes only when the view collapses to a single stream, and its
#      documented filter is `tcp.port==80`. A scan probe to port 80 would add a
#      second stream to that view and silently fail a lab the learner solved
#      correctly. Scan probes are therefore restricted to ports that no fixed
#      stream uses (_GRADED_PORTS), which keeps every documented filter's
#      result set unchanged.
#
# The nmap network (10.10.10.0/24) is disjoint from the fixed capture's hosts
# (10.0.0.x / 93.184.216.34 / 198.51.100.23), so host-based display filters
# stay unaffected for free.

_SCAN_STREAM_BASE = 100

# Ports owned by the fixed streams that presets grade on. Scan traffic must
# never appear on these or it joins a graded filter's result set (see 2 above).
_GRADED_PORTS = {80, 443, 22, 53, 8080}

# The scanner's source port range, so synthesized probes look like a real
# ephemeral-port sweep rather than a single repeated socket.
_SCAN_SRC_PORT_BASE = 43000


def _nmap_session_state(session_id: str) -> dict | None:
    """Read the co-located nmap session's ground truth + discoveries, if any.

    Imported lazily and defensively: the wireshark engine must keep working
    when the nmap engine is unavailable, when no nmap session exists for this
    lab, or when the cached payload is from an older shape. Any failure means
    "no live scan traffic", never an error in the capture UI.
    """
    try:
        from .nmap_engine import _load_session as _nmap_load
    except Exception:
        return None
    try:
        entry = _nmap_load(str(session_id))
    except Exception:
        return None
    if not entry or not isinstance(entry, dict):
        return None
    state = entry.get("state")
    return state if isinstance(state, dict) else None


def _scan_probe_ports(scan_hosts: list[dict]) -> list[int]:
    """Ports to synthesize probe traffic for, excluding the graded ones.

    Prefers the ports the scan actually reported on that host so the capture
    corroborates what the learner saw in the nmap output.
    """
    ports: list[int] = []
    for p in scan_hosts:
        try:
            pn = int(p.get("port"))
        except (TypeError, ValueError):
            continue
        if pn not in _GRADED_PORTS and pn not in ports:
            ports.append(pn)
    return ports


def _nmap_derived_packets(session_id: str, start_no: int, start_time: float) -> list[dict]:
    """Synthesize the packets a learner's nmap scans would have put on the wire.

    Returns [] when there is no nmap session or it has run no scans, which is
    what makes _full_packet_set the fallback rather than a dead literal.

    Modelled per discovered host: a SYN probe from the scanner's ephemeral port
    to each non-graded port, then the response nmap's own output implies —
    SYN/ACK for an open port, RST/ACK for a closed one, and nothing at all for a
    filtered port (the firewall drops it silently, which is precisely why it
    reads `filtered`). That last case is the teaching moment: the absence of a
    reply in the capture is the evidence.
    """
    state = _nmap_session_state(session_id)
    if not state:
        return []
    disc = state.get("discovered") or {}
    if not isinstance(disc, dict) or not disc.get("scans"):
        # No scan has been run yet — the wire holds only the ambient capture.
        return []

    inv = state.get("inventory") or {}
    scanner = inv.get("scanner_ip") or "10.10.10.250"
    live_hosts = disc.get("live_hosts") or {}
    disc_ports = disc.get("ports") or {}
    if not isinstance(live_hosts, dict):
        return []

    out: list[dict] = []
    n = start_no
    t = start_time
    stream = _SCAN_STREAM_BASE
    src_port = _SCAN_SRC_PORT_BASE

    for ip in sorted(live_hosts, key=lambda a: [int(x) for x in a.split(".")] if a.count(".") == 3 and all(x.isdigit() for x in a.split(".")) else [0, 0, 0, 0]):
        host_ports = disc_ports.get(ip) or {}
        if not isinstance(host_ports, dict):
            continue
        entries = []
        for pn, pd in host_ports.items():
            try:
                entries.append(({"port": int(pn)}, (pd or {}).get("state", ""), (pd or {}).get("service", "")))
            except (TypeError, ValueError):
                continue
        entries.sort(key=lambda e: e[0]["port"])
        probe_ports = _scan_probe_ports([e[0] for e in entries])
        by_port = {e[0]["port"]: (e[1], e[2]) for e in entries}

        for pnum in probe_ports:
            pstate, service = by_port.get(pnum, ("", ""))
            out.append(_pkt(n, t, scanner, ip, "TCP", src_port, pnum, 58,
                            f"{src_port} > {pnum} [SYN] Seq=0 Win=1024 Len=0 MSS=1460",
                            "SYN", stream=stream)); n += 1
            t += 0.000400
            if pstate == "open":
                out.append(_pkt(n, t, ip, scanner, "TCP", pnum, src_port, 58,
                                f"{pnum} > {src_port} [SYN, ACK] Seq=0 Ack=1 Win=64240 Len=0",
                                "SYN, ACK", stream=stream)); n += 1
                t += 0.000200
                # nmap tears the half-open connection down rather than
                # completing it — that RST is the signature of a -sS scan.
                out.append(_pkt(n, t, scanner, ip, "TCP", src_port, pnum, 54,
                                f"{src_port} > {pnum} [RST] Seq=1 Win=0 Len=0",
                                "RST", stream=stream)); n += 1
                t += 0.000300
            elif pstate == "closed":
                out.append(_pkt(n, t, ip, scanner, "TCP", pnum, src_port, 54,
                                f"{pnum} > {src_port} [RST, ACK] Seq=1 Ack=1 Win=0 Len=0",
                                "RST, ACK", stream=stream)); n += 1
                t += 0.000300
            # filtered/open|filtered: no response packet at all — the drop *is*
            # the observation.
            stream += 1
            src_port += 1
            t += 0.001000

    return out


def _lab_packets(state: dict) -> list[dict]:
    """The wire of a graded lab: its deterministic capture (read-only; never mutated here)."""
    from .wireshark_labs import capture_for
    return capture_for(state["lab_slug"]).pkts


def _wire_packets(session_id: str, state: dict) -> list[dict]:
    """The full set of packets on the wire for this session.

    The ambient fixture capture plus whatever the learner's own nmap scans put
    on the network. Recomputed per read so a scan run in the nmap pane shows up
    in the capture without the wireshark session needing to be recreated.
    """
    if state.get("graded"):
        return _lab_packets(state)
    base = state.get("all_packets") or []
    if not base:
        return []
    last_no = max((p.get("no") or 0) for p in base)
    last_time = max((p.get("time") or 0.0) for p in base)
    try:
        derived = _nmap_derived_packets(session_id, last_no + 1, last_time + 1.0)
    except Exception:
        # A malformed nmap session must never take the capture down.
        derived = []
    wire = base + derived if derived else base
    from . import company_segment

    try:
        return wire + company_segment.wire(session_id, max((p.get("no") or 0) for p in wire) + 1,
                                           max((p.get("time") or 0.0) for p in wire) + 1.0, _pkt)
    except Exception:  # noqa: BLE001 - the company view must never take the capture down
        logger.warning("no company traffic for %s", session_id, exc_info=True)
        return wire


def _stream_payload(stream_id: int) -> list[dict]:
    """Reassembled application-layer payload for Follow TCP Stream. Each turn is
    {direction: 'c2s'|'s2c', data: str}. Only application streams have content."""
    if stream_id == 0:
        return [
            {"direction": "c2s", "data": (
                "GET /index.html HTTP/1.1\r\n"
                "Host: example.com\r\n"
                "User-Agent: curl/8.4.0\r\n"
                "Accept: */*\r\n\r\n"
            )},
            {"direction": "s2c", "data": (
                "HTTP/1.1 200 OK\r\n"
                "Content-Type: text/html; charset=UTF-8\r\n"
                "Content-Length: 1256\r\n"
                "Server: ECS (nyb/1D2E)\r\n\r\n"
                "<!doctype html><html><head><title>Example Domain</title></head>"
                "<body><h1>Example Domain</h1></body></html>"
            )},
        ]
    if stream_id == 2:
        return [
            {"direction": "c2s", "data": "Client Hello  SNI=api.internal.lab  (encrypted thereafter)"},
            {"direction": "s2c", "data": "Server Hello, Certificate (CN=api.internal.lab), ..."},
            {"direction": "c2s", "data": "Application Data (encrypted)"},
        ]
    if stream_id == 4:
        return [
            {"direction": "c2s", "data": "SYN ... (no SYN/ACK) ... retransmit ... retransmit ... RST received"},
        ]
    return []


# ---------------------------------------------------------------------------
# Filter engines: capture filter (BPF) + display filter (Wireshark syntax)
# ---------------------------------------------------------------------------

def _normalize(expr: str) -> str:
    return re.sub(r"\s+", " ", (expr or "").strip()).strip()


def matches_display_filter(pkt: dict, expr: str, marked=()) -> bool:
    """Wireshark display filter (see wireshark_dfilter for the grammar). An invalid filter matches nothing."""
    try:
        return dfl.matches(pkt, _normalize(expr), marked)
    except dfl.FilterError:
        return False


# --- capture filter (BPF subset): real tokenizer, parentheses, and/or/not, validation ---------------------------------

_CF_TOK = re.compile(r"\s*(\(|\)|&&|\|\||!|[^\s()!&|]+)")
_CF_PRIMS = [
    re.compile(r"^(tcp|udp|icmp|ip|arp)$"),
    re.compile(r"^((src|dst) )?host \d+\.\d+\.\d+\.\d+$"),
    re.compile(r"^((src|dst) )?net \d+\.\d+\.\d+\.\d+/\d+$"),
    re.compile(r"^((tcp|udp) )?((src|dst) )?port \d+$"),
    re.compile(r"^((tcp|udp) )?((src|dst) )?portrange \d+-\d+$"),
]


def _cf_parse(expr: str):
    toks = _CF_TOK.findall(expr.strip())
    if "".join(toks).replace(" ", "") != re.sub(r"\s+", "", expr):
        raise ValueError("syntax error in filter expression")
    pos = [0]

    def peek():
        return toks[pos[0]].lower() if pos[0] < len(toks) else None

    def take():
        pos[0] += 1
        return toks[pos[0] - 1]

    def p_or():
        node = p_and()
        while peek() in ("or", "||"):
            take()
            node = ("or", node, p_and())
        return node

    def p_and():
        node = p_not()
        while peek() in ("and", "&&"):
            take()
            node = ("and", node, p_not())
        return node

    def p_not():
        if peek() in ("not", "!"):
            take()
            return ("not", p_not())
        if peek() == "(":
            take()
            node = p_or()
            if peek() != ")":
                raise ValueError("syntax error in filter expression: unbalanced parentheses")
            take()
            return node
        words = []
        while peek() is not None and peek() not in ("and", "or", "not", "&&", "||", "!", "(", ")"):
            words.append(take().lower())
        prim = " ".join(words)
        if not prim or not any(r.match(prim) for r in _CF_PRIMS):
            raise ValueError(f"syntax error in filter expression near '{prim or peek() or 'end'}'")
        return ("prim", prim)

    node = p_or()
    if pos[0] != len(toks):
        raise ValueError("syntax error in filter expression")
    return node


@functools.lru_cache(maxsize=256)
def _cf_ast(expr: str):
    return _cf_parse(expr)


def capture_filter_error(expr: str) -> str | None:
    expr = _normalize(expr)
    if not expr:
        return None
    try:
        _cf_ast(expr)
        return None
    except ValueError as exc:
        return str(exc)


def _transport(pkt: dict) -> str | None:
    if "l4" in pkt:
        return pkt["l4"]
    proto = str(pkt.get("protocol", "")).upper()
    if proto == "DNS":
        return "udp"
    if proto in ("TCP", "HTTP", "TLS", "SSH"):
        return "tcp"
    return proto.lower() or None


def _cf_prim(pkt: dict, prim: str) -> bool:
    t = _transport(pkt)
    is_arp = "arp" in (pkt.get("protos") or []) or str(pkt.get("protocol", "")).upper() == "ARP"
    if prim in ("tcp", "udp", "icmp"):
        return t == prim
    if prim == "ip":
        return t in ("tcp", "udp", "icmp") and not is_arp
    if prim == "arp":
        return is_arp
    m = re.match(r"^(?:(src|dst) )?host (\S+)$", prim)
    if m:
        d, a = m.groups()
        return (pkt["src"] == a) if d == "src" else (pkt["dst"] == a) if d == "dst" else a in (pkt["src"], pkt["dst"])
    m = re.match(r"^(?:(src|dst) )?net (\S+)$", prim)
    if m:
        d, n = m.groups()
        net = ipaddress.ip_network(n, strict=False)
        ins = lambda a: ipaddress.ip_address(a) in net  # noqa: E731
        return ins(pkt["src"]) if d == "src" else ins(pkt["dst"]) if d == "dst" else (ins(pkt["src"]) or ins(pkt["dst"]))
    m = re.match(r"^(?:(tcp|udp) )?(?:(src|dst) )?(port|portrange) (\S+)$", prim)
    if m:
        proto, d, kind, val = m.groups()
        if proto and t != proto:
            return False
        if t not in ("tcp", "udp"):
            return False
        lo, hi = (int(val), int(val)) if kind == "port" else map(int, val.split("-"))
        sp, dp = pkt.get("src_port"), pkt.get("dst_port")
        ok = lambda v: v is not None and lo <= v <= hi  # noqa: E731
        return ok(sp) if d == "src" else ok(dp) if d == "dst" else (ok(sp) or ok(dp))
    return False


def _cf_eval(node, pkt) -> bool:
    k = node[0]
    if k == "prim":
        return _cf_prim(pkt, node[1])
    if k == "not":
        return not _cf_eval(node[1], pkt)
    if k == "and":
        return _cf_eval(node[1], pkt) and _cf_eval(node[2], pkt)
    return _cf_eval(node[1], pkt) or _cf_eval(node[2], pkt)


def matches_capture_filter(pkt: dict, expr: str) -> bool:
    """BPF-style capture filter (tcp, udp, icmp, ip, arp, [src|dst] host A, net A/n, [tcp|udp] [src|dst] port N,
    portrange a-b, with and/or/not and parentheses). An empty filter captures everything. A filter this simulator cannot
    parse captures nothing, like a typo'd filter that the capture driver rejects."""
    expr = _normalize(expr)
    if not expr:
        return True
    try:
        return _cf_eval(_cf_ast(expr), pkt)
    except ValueError:
        return False




# ---------------------------------------------------------------------------
# Base inventory + scenario presets
# ---------------------------------------------------------------------------

def _base_inventory() -> dict:
    return {
        "interface": "eth0",
        "capture_active": True,
        # The full wire is fixed; the capture filter decides what gets captured.
        "all_packets": _full_packet_set(),
        "capture_filter": "",       # BPF — empty captures everything on the wire
        "display_filter": "",       # Wireshark display syntax — empty shows all
        "selected_packet": None,    # packet number currently selected
        "marked_packets": [],       # list of packet numbers the user marked
        "followed_stream": None,    # stream_id currently followed, or None
        "hosts": {
            _CLIENT: "client-workstation",
            _WEB: "example.com",
            _API: "api.internal.lab",
            _DNS: "resolver",
            _BADHOST: "stuck-service-8080",
        },
        # Filled by the preset: the question and the grading rules.
        "task": "",
        "validation": {},
    }


def _apply_preset(state: dict, slug: str) -> None:
    """Configure the scenario: set the broken/initial capture and the grading
    rules in state['validation']. validate_wireshark_lab reads these rules.

    Each scenario starts in a state where validation returns False; the learner
    must apply the documented filter / follow the right stream / mark the
    offending packet to make it pass."""
    s = (slug or "").lower()
    v = state["validation"]

    # 1) Capture and find the HTTP traffic.
    #    Initial: capture filter is empty so the HTTP packets ARE on the capture,
    #    but the learner must apply the `http` display filter to isolate them.
    if "find-http" in s or s == "wireshark-find-http-traffic":
        state["task"] = (
            "The capture contains a mix of DNS, HTTP, TLS and SSH traffic. "
            "Apply a display filter that shows ONLY the HTTP packets so you can "
            "confirm the web request to example.com was made."
        )
        v["require_display_filter_proto"] = "http"
        v["min_filtered_packets"] = 1
        return

    # 2) Isolate a single conversation with a display filter.
    #    The learner must narrow to the HTTP conversation on TCP port 80 (or the
    #    example.com host) so only that conversation remains.
    if "isolate-conversation" in s or "conversation" in s:
        state["task"] = (
            "Multiple conversations are mixed in the capture. Isolate the single "
            "conversation between the client and the web server on TCP port 80 "
            "using a display filter (e.g. tcp.port==80 or ip.addr==93.184.216.34)."
        )
        v["require_display_filter_isolates_stream"] = 0
        return

    # 3) Follow a TCP stream to read the request/response.
    if "follow-stream" in s or "follow-tcp" in s:
        state["task"] = (
            "Reconstruct the application-layer exchange for the HTTP request to "
            "example.com. Follow the correct TCP stream so you can read the raw "
            "GET request and the 200 OK response."
        )
        v["require_followed_stream"] = 0
        return

    # 4) Fix the wrong capture filter that captured nothing useful.
    #    Initial: a too-narrow capture filter (`udp port 53`) captured only DNS,
    #    so the HTTP traffic is missing from the capture entirely. The learner
    #    must correct the capture filter (e.g. `tcp port 80`, `tcp`, or empty/
    #    `host example.com`) and re-capture so HTTP packets appear.
    if "wrong-capture" in s or "fix-capture" in s or "capture-filter" in s:
        state["capture_filter"] = "udp port 53"   # broken: only DNS captured
        state["task"] = (
            "The on-call set a capture filter of 'udp port 53' and the capture "
            "has no web traffic at all — only DNS. Fix the capture filter so the "
            "HTTP traffic to the web server on TCP port 80 is actually captured, "
            "then confirm HTTP packets are present."
        )
        v["require_captured_proto"] = "http"
        v["min_captured_packets"] = 1
        v["forbid_initial_capture_filter"] = "udp port 53"
        return

    # 5) Diagnose TCP retransmissions / RST.
    #    The learner must surface the broken stream-4 conversation (retransmits
    #    then RST) with a display filter AND mark the RST packet as the culprit.
    if "retransmission" in s or "rst" in s or "tcp-reset" in s or "diagnose-tcp" in s:
        state["task"] = (
            "Users report the service on port 8080 is unreachable. The capture "
            "holds the failed connection. Use a display filter to surface the TCP "
            "retransmissions and the RST, then MARK the packet where the server "
            "reset the connection (the TCP RST)."
        )
        v["require_display_filter_shows_rst"] = True
        v["require_marked_rst"] = True
        return

    # Default catch-all: at minimum require some display filter to be applied.
    state["task"] = (
        "Investigate the capture: apply display filters, follow streams, and "
        "mark the packets of interest to characterise the traffic."
    )
    v["require_any_display_filter"] = True


# ---------------------------------------------------------------------------
# Capture / view derivation
# ---------------------------------------------------------------------------

def _captured_packets(state: dict, session_id: str | None = None) -> list[dict]:
    """Packets that the current capture filter selected off the wire.

    session_id is optional so callers that only hold a state dict keep the
    fixture-only behaviour; passing it folds in the learner's live nmap traffic.
    """
    cf = state.get("capture_filter", "")
    wire = _wire_packets(session_id, state) if session_id is not None else (
        _lab_packets(state) if state.get("graded") else state["all_packets"])
    return [p for p in wire if matches_capture_filter(p, cf)]


def _filtered_view(state: dict, session_id: str | None = None) -> list[dict]:
    """Captured packets that also pass the current display filter."""
    df = state.get("display_filter", "")
    marked = set(state.get("marked_packets") or ())
    return [p for p in _captured_packets(state, session_id) if matches_display_filter(p, df, marked)]


# ---------------------------------------------------------------------------
# Session lifecycle
# ---------------------------------------------------------------------------

@sim_store.locked
def _ensure_session(session_id: str, scenario_slug: str = "") -> dict:
    key = str(session_id)
    entry = _load_session(key)
    if entry is None:
        state = _base_inventory()
        if wlabs.LABS.has_lab(scenario_slug):
            wlabs.LABS.setup_lab(state, scenario_slug)
        else:
            _apply_preset(state, scenario_slug)
        entry = {"session_id": key, "scenario_slug": scenario_slug, "state": state,
                 "created_at": _now_iso(), "events": [_event("Capture started on eth0")]}
        _save_session(key, entry)
    return entry


_SLIM_KEYS = ("no", "time", "src", "dst", "protocol", "src_port", "dst_port", "length", "info", "tcp_flags", "stream_id")


def _slim(p: dict) -> dict:
    """What the packet list needs; the field map and detail stay server-side."""
    out = {k: p.get(k) for k in _SLIM_KEYS}
    f = p.get("fields") or {}
    for l4 in ("tcp", "udp"):
        if f.get(f"{l4}.stream") is not None:
            out["l4"], out["l4_stream"] = l4, f[f"{l4}.stream"]
    out["cap_len"] = p.get("cap_len") or p.get("length")
    return out


def _dissect(pkt: dict | None, start_epoch: int | None = None) -> list[dict]:
    """Packet-details tree rows [{depth, label}] built from the packet's own fields."""
    if not pkt:
        return []
    f = pkt.get("fields") or {}
    rows = []

    def add(depth, label, **kw):
        rows.append({"depth": depth, "label": label, **kw})

    arrival = ""
    if start_epoch is not None:
        arrival = time.strftime("%b %d, %Y %H:%M:%S", time.gmtime(start_epoch + int(pkt["time"]))) + f".{int((pkt['time'] % 1) * 1e6):06d} UTC"
    cap_len = pkt.get("cap_len") or pkt.get("length")
    add(0, f"Frame {pkt['no']}: {pkt['length']} bytes on wire ({pkt['length'] * 8} bits), {cap_len} bytes captured ({cap_len * 8} bits)")
    if arrival:
        add(1, f"Arrival Time: {arrival}")
    add(1, f"[Time since first frame in this capture: {pkt['time']:.6f} seconds]")
    if pkt.get("time_delta") is not None:
        add(1, f"[Time delta from previous captured frame: {pkt['time_delta']:.6f} seconds]")
    if cap_len < pkt["length"]:
        add(1, f"[Packet size limited during capture: {cap_len} of {pkt['length']} bytes kept]")
    if pkt.get("eth_src"):
        add(0, f"Ethernet II, Src: {pkt['eth_src']}, Dst: {pkt.get('eth_dst')}")
    protos = pkt.get("protos") or []
    if "arp" in protos:
        add(0, "Address Resolution Protocol (" + ("request" if f.get("arp.opcode") == 1 else "reply") + ")")
        for k, label in (("arp.opcode", "Opcode"), ("arp.src.hw_mac", "Sender MAC address"), ("arp.src.proto_ipv4", "Sender IP address"),
                         ("arp.dst.hw_mac", "Target MAC address"), ("arp.dst.proto_ipv4", "Target IP address")):
            if k in f:
                add(1, f"{label}: {f[k]}")
        if f.get("arp.duplicate-address-detected"):
            add(1, f"[Duplicate IP address detected for {f['arp.src.proto_ipv4']} ({f['arp.src.hw_mac']}) - also in use by frame {f.get('arp.duplicate-address-frame')}]", warn=True)
        return rows + [{"depth": d, "label": t} for d, t in (pkt.get("detail") or [])]
    if pkt.get("src") and "ip" in protos or (not protos and pkt.get("src")):
        ttl = f"TTL: {pkt['ttl']}, " if pkt.get("ttl") is not None else ""
        add(0, f"Internet Protocol Version 4, Src: {pkt['src']}, Dst: {pkt['dst']}")
        if ttl:
            add(1, ttl.rstrip(", "))
    if "tcp" in protos or (not protos and pkt.get("tcp_flags") is not None and pkt.get("src_port") is not None and pkt.get("protocol") != "DNS"):
        add(0, f"Transmission Control Protocol, Src Port: {pkt.get('src_port')}, Dst Port: {pkt.get('dst_port')}, Seq: {f.get('tcp.seq', '?')}, Len: {f.get('tcp.len', '?')}")
        if f.get("tcp.stream") is not None:
            add(1, f"[Stream index: {f['tcp.stream']}]")
        add(1, f"Flags: {pkt.get('tcp_flags') or '-'}")
        if "tcp.window_size_value" in f:
            add(1, f"Window: {f['tcp.window_size_value']}")
        notes = [(k, v) for k, v in f.items() if k.startswith("tcp.analysis.") and v is True]
        if notes:
            add(1, "[SEQ/ACK analysis]", warn=True)
            for k, _ in notes:
                add(2, f"[{k.split('.', 2)[2].replace('_', ' ')}]  ({k})", warn=True)
    elif "udp" in protos:
        add(0, f"User Datagram Protocol, Src Port: {pkt.get('src_port')}, Dst Port: {pkt.get('dst_port')}")
        if f.get("udp.stream") is not None:
            add(1, f"[Stream index: {f['udp.stream']}]")
    app = [p for p in protos if p in ("dns", "http", "tls", "dhcp", "ssh", "ntp")]
    if app:
        add(0, f"{pkt.get('protocol')} ({', '.join(app)})", highlight=True)
        for k, v in f.items():
            if k.split(".")[0] in app + ["x509af", "_ws"]:
                add(1, f"{k}: {', '.join(str(x) for x in v) if isinstance(v, list) else v}")
    elif pkt.get("info"):
        add(0, str(pkt["info"]))
    for d, t in pkt.get("detail") or []:
        add(d, t)
    return rows


def _conversations(pkts: list[dict], kind: str) -> list[dict]:
    """Statistics > Conversations. A is the first-seen sender; bytes are frame lengths, as Wireshark counts them."""
    rows: dict = {}
    for p in pkts:
        f = p.get("fields") or {}
        if not p.get("src") or "arp" in (p.get("protos") or []):
            continue
        if kind in ("tcp", "udp"):
            if f.get(f"{kind}.stream") is None:
                continue
            key = (kind, f[f"{kind}.stream"])
        else:
            key = tuple(sorted((p["src"], p["dst"])))
        r = rows.get(key)
        if r is None:
            r = rows[key] = {"a": p["src"], "a_port": p.get("src_port") if kind != "ipv4" else None,
                             "b": p["dst"], "b_port": p.get("dst_port") if kind != "ipv4" else None,
                             "packets": 0, "bytes": 0, "packets_ab": 0, "bytes_ab": 0, "packets_ba": 0, "bytes_ba": 0,
                             "rel_start": p["time"], "end": p["time"],
                             "stream": f.get(f"{kind}.stream") if kind != "ipv4" else None}
        r["packets"] += 1
        r["bytes"] += p["length"]
        r["end"] = p["time"]
        d = "ab" if p["src"] == r["a"] else "ba"
        r[f"packets_{d}"] += 1
        r[f"bytes_{d}"] += p["length"]
    out = []
    for r in rows.values():
        r["duration"] = round(r.pop("end") - r["rel_start"], 6)
        r["filter"] = (f"{kind}.stream == {r['stream']}" if r["stream"] is not None
                       else f"ip.addr == {r['a']} && ip.addr == {r['b']}")
        out.append(r)
    return sorted(out, key=lambda r: -r["bytes"])


def _io_series(pkts: list[dict], interval: float, metric: str) -> list[dict]:
    if not pkts:
        return []
    last = max(p["time"] for p in pkts)
    n = int(last // interval) + 1
    bins = [0] * n
    for p in pkts:
        bins[int(p["time"] // interval)] += 1 if metric == "packets" else p["length"]
    return [{"t": round(i * interval, 6), "v": v} for i, v in enumerate(bins)]


def _stream_label(captured: list[dict], stream_id) -> str | None:
    """'TCP stream 3': the per-protocol index Wireshark shows, not this engine's global stream id."""
    if stream_id is None:
        return None
    for p in captured:
        if p.get("stream_id") == stream_id:
            f = p.get("fields") or {}
            for l4 in ("tcp", "udp"):
                if f.get(f"{l4}.stream") is not None:
                    return f"{l4.upper()} stream {f[f'{l4}.stream']}"
    return f"stream {stream_id}"


def _stream_payload_for(state: dict, stream_id: int) -> list[dict]:
    if state.get("graded"):
        from .wireshark_labs import capture_for
        return capture_for(state["lab_slug"]).payloads.get(stream_id, [])
    return _stream_payload(stream_id)


@sim_store.locked
def get_state(session_id: str, scenario_slug: str = "") -> dict:
    entry = _ensure_session(session_id, scenario_slug)
    ensure_v2(entry["state"])
    state = copy.deepcopy(entry["state"])
    graded = bool(state.get("graded"))
    captured = _captured_packets(state, session_id)
    view = _filtered_view(state, session_id)
    rebuild_analysis(state, view)
    if not graded:
        # Persist analysis back onto the live session. Graded labs never write from a read: a poll must not race
        # an action that records a finding.
        entry["state"]["expert_info"] = state.get("expert_info")
        entry["state"]["endpoints"] = state.get("endpoints")
        entry["state"]["flow_graph"] = state.get("flow_graph")
        entry["state"]["analysis_at"] = state.get("analysis_at")
        _save_session(str(session_id), entry)
    followed = state.get("followed_stream")
    stream_packets = (
        [p for p in captured if p.get("stream_id") == followed] if followed is not None else []
    )
    sel = state.get("selected_packet")
    extra: dict = {}
    if graded:
        from .wireshark_captures import START_EPOCH
        slug = state["lab_slug"]
        selp = next((p for p in captured if p["no"] == sel), None)
        extra = {"lab": wlabs.lab_block(state, slug), "graded": True, "stats": state.get("stats_last"),
                 "selected_detail": _dissect(selp, START_EPOCH)}
    return {
        "session_id": str(session_id),
        "scenario_slug": entry.get("scenario_slug") or scenario_slug,
        "inventory": {
            "interface": state.get("interface", "eth0"),
            "capture_active": state.get("capture_active", True),
            "capture_filter": state.get("capture_filter", ""),
            "display_filter": state.get("display_filter", ""),
            "hosts": state.get("hosts", {}),
            "task": state.get("task", ""),
            "goal": state.get("goal"),
            # Captured packets (post-capture-filter) and the displayed view.
            "captured_packets": [] if graded else captured,
            "packets": [_slim(p) for p in view] if graded else view,   # the filtered view shown in the list
            "selected_packet": sel,
            "marked_packets": state.get("marked_packets", []),
            "followed_stream": followed,
            "followed_label": _stream_label(captured, followed),
            "stream_packets": [] if graded else stream_packets,
            "stream_payload": _stream_payload_for(state, followed) if followed is not None else [],
            "protocols": sorted({p["protocol"] for p in captured}),
        },
        "summary": {
            "wire_packets": len(_wire_packets(session_id, state)),
            "captured_packets": len(captured),
            "displayed_packets": len(view),
            "marked_packets": len(state.get("marked_packets", [])),
            "followed_stream": followed,
            "capture_filter": state.get("capture_filter", ""),
            "display_filter": state.get("display_filter", ""),
            "task": state.get("task", ""),
        },
        "events": entry.get("events", []),
        **extra,
        **v2_public(state),
    }


@sim_store.locked
def drop_session(session_id: str) -> None:
    sim_store.delete(session_id, "wireshark")


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

def _log_cap(lst: list, item, cap: int = 60) -> None:
    lst.append(item)
    del lst[:-cap]


def _graded_findings_action(state: dict, entry: dict, action: str, payload: dict, session_id: str) -> dict | None:
    """record_finding / clear_finding and the Statistics windows, available in graded labs."""
    slug = state.get("lab_slug", "")
    events = entry.setdefault("events", [])
    if action in ("record_finding", "clear_finding"):
        from .wireshark_labs import SPEC, capture_for, findings_schema
        schema = {f["id"]: f for f in findings_schema(slug, capture_for(slug))}
        fid = str(payload.get("id") or payload.get("slot") or "")
        if fid not in schema:
            return {"ok": False, "error": f"Unknown finding '{fid}'"}
        if action == "clear_finding":
            state.setdefault("findings", {}).pop(fid, None)
            _save_session(str(session_id), entry)
            return {"ok": True, "message": f"Cleared '{schema[fid]['label']}'"}
        raw = payload.get("value")
        ftype = schema[fid]["type"]
        if raw is None or str(raw).strip() == "":
            return {"ok": False, "error": "Enter a value"}
        val = str(raw).strip()
        if ftype == "int":
            if not re.fullmatch(r"-?\d+", val):
                return {"ok": False, "error": "This finding needs a whole number"}
            val = int(val)
        elif ftype == "ip":
            try:
                ipaddress.IPv4Address(val)
            except ValueError:
                return {"ok": False, "error": "This finding needs an IPv4 address"}
        elif ftype == "mac":
            if not re.fullmatch(r"[0-9a-fA-F]{2}([:\-][0-9a-fA-F]{2}){5}", val):
                return {"ok": False, "error": "This finding needs a MAC address (aa:bb:cc:dd:ee:ff)"}
            val = val.lower().replace("-", ":")
        elif ftype == "choice":
            if val not in {o["v"] for o in schema[fid].get("options", [])}:
                return {"ok": False, "error": "Pick one of the listed options"}
        state.setdefault("findings", {})[fid] = val
        events.append(_event(f"Recorded finding: {schema[fid]['label']}"))
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"Recorded: {schema[fid]['label']}"}

    if action == "stats_conversations":
        kind = str(payload.get("type") or "tcp").lower()
        if kind not in ("ipv4", "tcp", "udp"):
            return {"ok": False, "error": "Conversation type must be ipv4, tcp or udp"}
        limit = bool(payload.get("limit_to_display_filter"))
        pkts = _filtered_view(state, session_id) if limit else _captured_packets(state, session_id)
        rows = _conversations(pkts, kind)
        _log_cap(state.setdefault("stats_log", []), {"kind": "conversations", "type": kind, "limit": limit,
                                                    "cf": state.get("capture_filter", "")})
        state["stats_last"] = {"kind": "conversations", "type": kind, "limit": limit, "rows": rows}
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"{len(rows)} {kind.upper()} conversations", "rows": rows}

    if action == "stats_io_graph":
        try:
            interval = float(payload.get("interval") or 1)
        except (TypeError, ValueError):
            return {"ok": False, "error": "Interval must be a number of seconds"}
        if not (0.01 <= interval <= 600):
            return {"ok": False, "error": "Interval must be between 0.01 and 600 seconds"}
        metric = payload.get("metric") if payload.get("metric") in ("packets", "bytes") else "packets"
        expr = _normalize(payload.get("filter") or "")
        err = dfl.validate(expr)
        if err:
            return {"ok": False, "error": f"Invalid display filter: {err}"}
        marked = set(state.get("marked_packets") or ())
        pkts = [p for p in _captured_packets(state, session_id) if matches_display_filter(p, expr, marked)]
        series = _io_series(pkts, interval, metric)
        _log_cap(state.setdefault("stats_log", []), {"kind": "io_graph", "interval": interval, "metric": metric,
                                                    "filter": expr, "cf": state.get("capture_filter", "")})
        state["stats_last"] = {"kind": "io_graph", "interval": interval, "metric": metric, "filter": expr,
                               "series": series, "matched": len(pkts)}
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"I/O graph: {len(pkts)} packets in {len(series)} intervals", "series": series}
    return None


@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    entry = _load_session(str(session_id))
    if not entry:
        return {"ok": False, "error": "Wireshark session not found"}
    state = entry["state"]
    events = entry.setdefault("events", [])
    graded = bool(state.get("graded"))

    if action in ("stats_conversations", "stats_io_graph") or (graded and action in ("record_finding", "clear_finding")):
        return _graded_findings_action(state, entry, action, payload, session_id)

    if action == "set_capture_filter":
        expr = _normalize(payload.get("filter") or payload.get("expr") or "")
        err = capture_filter_error(expr)
        if err:
            return {"ok": False, "error": f"Invalid capture filter: {err}"}
        state["capture_filter"] = expr
        # Re-capturing resets the followed stream / selection of the old view.
        state["followed_stream"] = None
        state["selected_packet"] = None
        captured = _captured_packets(state, session_id)
        events.append(_event(f"Capture filter set to '{expr or '(none)'}' — {len(captured)} packets captured"))
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"Capture filter applied: {expr or '(none)'}",
                "captured_packets": len(captured)}

    if action == "set_display_filter":
        expr = _normalize(payload.get("filter") or payload.get("expr") or "")
        # Validate against the display-filter grammar so the UI can flag a bad filter (Wireshark turns the bar red).
        err = dfl.validate(expr)
        if expr and err:
            return {"ok": False, "error": f"Invalid display filter: {err}"}
        state["display_filter"] = expr
        view = _filtered_view(state, session_id)
        if graded and expr:
            _log_cap(state.setdefault("filter_log", []),
                     {"expr": expr, "cf": state.get("capture_filter", ""), "marked": list(state.get("marked_packets") or [])
                      if "frame.marked" in expr else []})
        events.append(_event(f"Display filter set to '{expr or '(none)'}' — {len(view)} packets shown"))
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"Display filter applied: {expr or '(none)'}",
                "displayed_packets": len(view)}

    if action == "follow_tcp_stream":
        stream_id = payload.get("stream_id")
        if stream_id is None and payload.get("index") is not None:
            # Follow by the per-protocol index Wireshark shows (tcp.stream / udp.stream), e.g. from Conversations.
            l4 = "udp" if str(payload.get("l4") or "tcp").lower() == "udp" else "tcp"
            try:
                want = int(payload["index"])
            except (TypeError, ValueError):
                return {"ok": False, "error": "Stream index must be a number"}
            hit = next((p for p in _captured_packets(state, session_id) if (p.get("fields") or {}).get(f"{l4}.stream") == want), None)
            stream_id = hit.get("stream_id") if hit else None
        if stream_id is None:
            # Allow following by selecting a packet's stream.
            pkt = _find_pkt(state, payload.get("packet_no"), session_id)
            stream_id = pkt.get("stream_id") if pkt else None
        if stream_id is None:
            return {"ok": False, "error": "No stream_id provided"}
        stream_id = int(stream_id)
        captured = _captured_packets(state, session_id)
        members = [p for p in captured if p.get("stream_id") == stream_id]
        if not members:
            return {"ok": False, "error": f"Stream {stream_id} is not in the capture"}
        state["followed_stream"] = stream_id
        # Following a stream applies the equivalent display filter, like Wireshark.
        l4, idx = "tcp", stream_id
        f0 = members[0].get("fields") or {}
        for cand in ("tcp", "udp"):
            if f0.get(f"{cand}.stream") is not None:
                l4, idx = cand, f0[f"{cand}.stream"]
                break
        state["display_filter"] = f"{l4}.stream=={idx}"
        if graded:
            _log_cap(state.setdefault("filter_log", []), {"expr": state["display_filter"], "cf": state.get("capture_filter", ""), "marked": []})
            _log_cap(state.setdefault("follow_log", []), [l4, idx])
        events.append(_event(f"Following {l4.upper()} stream {idx}"))
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"Following {l4.upper()} stream {idx}",
                "stream_payload": _stream_payload_for(state, stream_id)}

    if action == "select_packet":
        no = payload.get("packet_no")
        pkt = _find_pkt(state, no, session_id)
        if not pkt:
            return {"ok": False, "error": f"Packet {no} not found"}
        state["selected_packet"] = pkt["no"]
        if graded and pkt["no"] not in state.setdefault("selected_log", []):
            _log_cap(state["selected_log"], pkt["no"], SEEN_CAP)
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"Selected packet {pkt['no']}", "packet": _slim(pkt) if graded else pkt}

    if action == "mark_packet":
        no = payload.get("packet_no")
        pkt = _find_pkt(state, no, session_id)
        if not pkt:
            return {"ok": False, "error": f"Packet {no} not found"}
        marked = state.setdefault("marked_packets", [])
        if pkt["no"] in marked:
            marked.remove(pkt["no"])
            msg = f"Unmarked packet {pkt['no']}"
        else:
            marked.append(pkt["no"])
            msg = f"Marked packet {pkt['no']}"
        events.append(_event(msg))
        _save_session(str(session_id), entry)
        return {"ok": True, "message": msg, "marked_packets": marked}

    if action == "clear_filters":
        state["display_filter"] = ""
        state["followed_stream"] = None
        _save_session(str(session_id), entry)
        return {"ok": True, "message": "Display filter cleared"}

    ensure_v2(state)
    if action in ("refresh_analysis", "compute_expert", "compute_endpoints", "compute_flow_graph"):
        view = _filtered_view(state, session_id)
        from .wireshark_v2_facades import rebuild_analysis as _rebuild
        analysis = _rebuild(state, view)
        _save_session(str(session_id), entry)
        return {"ok": True, "message": "Analysis refreshed", **analysis}

    v2 = apply_v2_action(state, action, payload)
    if v2 is not None:
        if v2.get("ok"):
            _save_session(str(session_id), entry)
        return v2

    return {"ok": False, "error": f"Unknown action: {action}"}


def _find_pkt(state: dict, no: Any, session_id: str | None = None) -> dict | None:
    """Look a packet up by frame number across the whole wire, so scan-derived
    frames are selectable and markable just like the ambient ones."""
    if no is None:
        return None
    try:
        no = int(no)
    except (ValueError, TypeError):
        return None
    wire = _wire_packets(session_id, state) if session_id is not None else (
        _lab_packets(state) if state.get("graded") else state["all_packets"])
    for p in wire:
        if p["no"] == no:
            return p
    return None


def _display_filter_valid(expr: str) -> bool:
    """True when Wireshark would accept the display filter (see wireshark_dfilter)."""
    return dfl.validate(_normalize(expr)) is None


# ---------------------------------------------------------------------------
# Validation — mirrors validate_vmware_lab(session_id, slug) -> (bool, message)
# ---------------------------------------------------------------------------

@sim_store.locked
def validate_wireshark_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    """Grade the lab from the applied filters / followed stream / marked packets.
    Returns (passed, message). PASS only after the learner performs the correct
    actions; a fresh session always fails."""
    entry = _load_session(str(session_id)) or _ensure_session(session_id, scenario_slug)
    state = entry["state"]
    if state.get("graded"):
        res = wlabs.validate(state, state["lab_slug"])
        if res is not None:
            return res
    rules = state.get("validation") or {}
    df = state.get("display_filter", "")
    captured = _captured_packets(state, session_id)
    view = _filtered_view(state, session_id)

    # 1) Find HTTP traffic: a display filter that isolates HTTP, with results.
    if rules.get("require_display_filter_proto"):
        proto = rules["require_display_filter_proto"]
        if not df:
            return False, "Apply a display filter to isolate the traffic"
        # Every displayed packet must be of the target protocol, and there must
        # be at least the required count.
        target = [p for p in view if _proto_matches(p, proto)]
        if not target:
            return False, f"No {proto.upper()} packets are shown — check your display filter"
        if len(view) != len(target):
            return False, f"The display filter still shows non-{proto.upper()} packets — narrow it to '{proto}'"
        if len(view) < rules.get("min_filtered_packets", 1):
            return False, f"Expected at least {rules.get('min_filtered_packets', 1)} {proto.upper()} packet(s)"
        return True, f"Display filter isolates {len(view)} {proto.upper()} packet(s)"

    # 2) Isolate a single conversation (one stream remains in the view).
    if "require_display_filter_isolates_stream" in rules:
        want = rules["require_display_filter_isolates_stream"]
        if not df:
            return False, "Apply a display filter to isolate the conversation"
        streams = {p.get("stream_id") for p in view}
        if not view:
            return False, "The display filter shows no packets"
        if streams != {want}:
            return False, ("The view still mixes conversations — isolate only the "
                           "client↔web-server stream (tcp.port==80 or ip.addr==93.184.216.34)")
        return True, f"Conversation isolated: {len(view)} packets, single TCP stream"

    # 3) Follow the correct TCP stream.
    if "require_followed_stream" in rules:
        want = rules["require_followed_stream"]
        if state.get("followed_stream") != want:
            return False, "Follow the TCP stream of the HTTP request to example.com"
        return True, f"Followed TCP stream {want} — request/response reassembled"

    # 4) Fix the wrong capture filter so HTTP is actually captured.
    if rules.get("require_captured_proto"):
        proto = rules["require_captured_proto"]
        bad = rules.get("forbid_initial_capture_filter")
        if bad and _normalize(state.get("capture_filter", "")) == _normalize(bad):
            return False, f"The capture filter is still '{bad}' — it captures no {proto.upper()}"
        got = [p for p in captured if _proto_matches(p, proto)]
        if len(got) < rules.get("min_captured_packets", 1):
            return False, f"No {proto.upper()} packets captured — fix the capture filter to include TCP port 80"
        return True, f"Capture now contains {len(got)} {proto.upper()} packet(s)"

    # 5) Diagnose TCP retransmissions / RST: surface them AND mark the RST.
    if rules.get("require_display_filter_shows_rst") or rules.get("require_marked_rst"):
        if rules.get("require_display_filter_shows_rst"):
            if not df:
                return False, "Apply a display filter to surface the retransmissions / RST"
            has_rst = any("RST" in (p.get("tcp_flags") or "") for p in view)
            has_retx = any("retransmission" in (p.get("info") or "").lower() for p in view)
            if not (has_rst or has_retx):
                return False, ("The view does not show the RST or retransmissions — try "
                               "'tcp.flags.reset==1' or 'tcp.analysis.retransmission'")
        if rules.get("require_marked_rst"):
            marked = state.get("marked_packets", [])
            # Only the ambient capture's RST counts. An nmap -sS scan run in the
            # sibling pane sprays its own RSTs (it tears down every half-open
            # probe), and accepting one of those would pass the lab without the
            # learner ever finding the conversation that actually broke.
            rst_pkts = {p["no"] for p in (state.get("all_packets") or [])
                        if "RST" in (p.get("tcp_flags") or "")}
            if not (set(marked) & rst_pkts):
                return False, "Mark the TCP RST packet where the server reset the connection"
        return True, "Retransmissions surfaced and the RST packet is marked"

    # Default catch-all.
    if rules.get("require_any_display_filter"):
        if not df:
            return False, "Apply a display filter to characterise the traffic"
        return True, "Display filter applied"

    return False, "No validation rules defined for this scenario"


def _proto_matches(pkt: dict, proto: str) -> bool:
    proto = proto.lower()
    p = pkt["protocol"].lower()
    if proto == "http":
        return p == "http"
    if proto in ("tls", "ssl"):
        return p == "tls"
    if proto == "dns":
        return p == "dns"
    if proto == "ssh":
        return p == "ssh"
    if proto == "tcp":
        return p in ("tcp", "http", "tls", "ssh")
    if proto == "udp":
        return p in ("udp", "dns")
    return p == proto


# ---------------------------------------------------------------------------
# Per-task results for graded labs (the provisioner's "Check this task")
# ---------------------------------------------------------------------------

_ensure = _ensure_session


@sim_store.locked
def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    entry = _load_session(str(session_id)) or _ensure_session(session_id, scenario_slug)
    state = entry["state"]
    if not state.get("graded"):
        return None
    return wlabs.LABS.task_results(state, state["lab_slug"])


def validate_wireshark_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return False, "This lab has no per-task checks"
    for r in results:
        if r["id"] == task_id:
            return (True, f"Done: {r['text']}") if r["done"] else (False, r["detail"] or f"Not done yet: {r['text']}")
    return False, f"Unknown task '{task_id}'"


sim_store.register("wireshark", prefix="wireshark_session", ttl=SESSION_TTL, drop=drop_session,
                   resources=sim_adapters.wireshark)

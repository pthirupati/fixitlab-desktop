"""Wireshark display-filter language for the packet-analysis simulator.

A real tokenizer and recursive-descent parser (not substring matching), so a learner who types a filter that Wireshark
would reject gets the same kind of error, and one that Wireshark accepts is evaluated with Wireshark's semantics.

Syntax implemented (checked against wiki.wireshark.org/DisplayFilters and the field names in
www.wireshark.org/docs/dfref/<x>/<proto>.html):
  * comparison  == != > < >= <=  and the word forms eq ne gt lt ge le; contains; matches / ~ (regular expression,
    case-insensitive by default); `in {a b c}` with `lo..hi` ranges; bitwise test `tcp.flags & 0x02`
  * logic       && and, || or, ^^ xor, ! not, parentheses.  Precedence: ! then && then ^^ then ||
  * the right-hand side may be another field of the same type (frame.cap_len < frame.len)
  * IPv4 literals may carry a prefix length (ip.addr == 10.0.0.0/24)
  * a bare protocol name matches packets carrying that protocol; a bare boolean field matches when it is true; a bare
    label/other field matches when the field is present
  * `field != value` matches a packet that HAS the field and in which no occurrence equals the value (so
    `ip.addr != x` hides traffic to x, as in Wireshark 3.6 and later, and does not show frames lacking the field).
    `!(field == value)` also matches frames that lack the field.  (Not verified against a running Wireshark: the
    wiki page only says the meaning changed in 3.6.)
Field and protocol names are lower case and case-sensitive, as in Wireshark.  Only the fields in FIELDS exist in this
simulator; any other name is rejected ('... is neither a field nor a protocol name').

Packets are the flat dicts built by `wireshark_captures` (or the legacy fixed fixture); `resolve()` turns either shape
into protocol stack + field map.
"""

from __future__ import annotations

import functools
import ipaddress
import re

# type tags: uint, bool, label, str, ipv4, mac, time
FIELDS: dict[str, str] = {
    "frame.number": "uint", "frame.len": "uint", "frame.cap_len": "uint", "frame.time_relative": "time",
    "frame.time_delta": "time", "frame.marked": "bool",
    "eth.src": "mac", "eth.dst": "mac", "eth.addr": "mac",
    "ip.src": "ipv4", "ip.dst": "ipv4", "ip.addr": "ipv4", "ip.ttl": "uint", "ip.proto": "uint",
    "tcp.port": "uint", "tcp.srcport": "uint", "tcp.dstport": "uint", "tcp.stream": "uint", "tcp.len": "uint",
    "tcp.seq": "uint", "tcp.ack": "uint", "tcp.flags": "uint", "tcp.window_size_value": "uint",
    "tcp.flags.syn": "bool", "tcp.flags.ack": "bool", "tcp.flags.fin": "bool", "tcp.flags.reset": "bool",
    "tcp.flags.push": "bool",
    "tcp.analysis.flags": "label", "tcp.analysis.retransmission": "label", "tcp.analysis.fast_retransmission": "label",
    "tcp.analysis.duplicate_ack": "label", "tcp.analysis.duplicate_ack_num": "uint",
    "tcp.analysis.duplicate_ack_frame": "uint", "tcp.analysis.zero_window": "label",
    "tcp.analysis.window_update": "label", "tcp.analysis.lost_segment": "label",
    "udp.port": "uint", "udp.srcport": "uint", "udp.dstport": "uint", "udp.stream": "uint",
    "dns.id": "uint", "dns.flags.response": "bool", "dns.flags.rcode": "uint", "dns.qry.name": "str",
    "dns.qry.type": "uint", "dns.resp.name": "str", "dns.a": "ipv4", "dns.response_in": "uint",
    "dns.response_to": "uint", "dns.response_missing": "label",
    "http.request": "label", "http.response": "label", "http.request.method": "str", "http.request.uri": "str",
    "http.host": "str", "http.response.code": "uint", "http.server": "str", "http.time": "time",
    "http.authorization": "str", "http.request.full_uri": "str",
    "tls.record.version": "uint", "tls.handshake.type": "uint", "tls.handshake.version": "uint",
    "tls.handshake.ciphersuite": "uint", "tls.handshake.extensions_server_name": "str",
    "tls.handshake.extensions.supported_version": "uint", "tls.alert_message": "label",
    "tls.alert_message.level": "uint", "tls.alert_message.desc": "uint", "x509af.utcTime": "str",
    "arp.opcode": "uint", "arp.src.hw_mac": "mac", "arp.src.proto_ipv4": "ipv4", "arp.dst.hw_mac": "mac",
    "arp.dst.proto_ipv4": "ipv4", "arp.isgratuitous": "bool", "arp.duplicate-address-detected": "label",
    "arp.duplicate-address-frame": "uint",
    "dhcp.option.dhcp": "uint", "dhcp.hw.mac_addr": "mac", "dhcp.id": "uint",
    "dhcp.option.requested_ip_address": "ipv4", "dhcp.option.dhcp_server_id": "ipv4", "dhcp.ip.your": "ipv4",
    "_ws.malformed": "label",
}

PROTOS = {"frame", "eth", "ip", "tcp", "udp", "icmp", "arp", "dns", "http", "tls", "ssl", "ssh", "dhcp", "ntp", "x509af",
          "_ws.malformed"}

_WORD_OPS = {"eq": "==", "ne": "!=", "gt": ">", "lt": "<", "ge": ">=", "le": "<=", "contains": "contains",
             "matches": "matches", "in": "in"}
_LOGIC_WORDS = {"and": "&&", "or": "||", "xor": "^^", "not": "!"}
_TOKEN = re.compile(
    r'\s*(?:(?P<str>"(?:[^"\\]|\\.)*")|(?P<op>==|!=|>=|<=|&&|\|\||\^\^|[()!<>{}~&])|(?P<word>[^\s()!<>=&|{}~"^]+))')
_FLAG_BITS = {"FIN": 1, "SYN": 2, "RST": 4, "PSH": 8, "ACK": 16, "URG": 32}


class FilterError(ValueError):
    """Raised for a filter Wireshark would show with a red bar."""


def _tokenize(expr: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    expr = expr.rstrip()
    while pos < len(expr):
        m = _TOKEN.match(expr, pos)
        if not m or m.end() == pos:
            raise FilterError(f'Syntax error near "{expr[pos:pos + 12].strip()}".')
        pos = m.end()
        if m.group("str") is not None:
            out.append(("str", m.group("str")[1:-1].replace('\\"', '"').replace("\\\\", "\\")))
        elif m.group("op") is not None:
            out.append(("op", m.group("op")))
        else:
            w = m.group("word")
            low = w.lower() if w.lower() in _WORD_OPS or w.lower() in _LOGIC_WORDS else None
            out.append(("kw", low) if low else ("word", w))
    return out


# ---------------------------------------------------------------------------------------------------- literals

def _parse_uint(w: str) -> int:
    try:
        return int(w, 16) if w.lower().startswith("0x") else int(w, 10)
    except ValueError:
        raise FilterError(f'"{w}" is not a valid number.') from None


def _norm_mac(w: str) -> str:
    h = re.sub(r"[:\-.]", "", w).lower()
    if not re.fullmatch(r"[0-9a-f]{12}", h):
        raise FilterError(f'"{w}" is not a valid hardware address.')
    return ":".join(h[i:i + 2] for i in range(0, 12, 2))


def _parse_ipv4(w: str):
    try:
        if "/" in w:
            return ipaddress.IPv4Network(w, strict=False)
        return ipaddress.IPv4Address(w)
    except ValueError:
        raise FilterError(f'"{w}" is not a valid IPv4 address.') from None


def _literal(ftype: str, kind: str, w: str):
    if ftype == "str":
        if kind != "str":
            raise FilterError(f'String values must be quoted, e.g. "{w}".')
        return w
    if kind == "str":
        raise FilterError(f'"{w}" cannot be compared with this field.')
    if ftype in ("uint",):
        return _parse_uint(w)
    if ftype == "time":
        try:
            return float(w)
        except ValueError:
            raise FilterError(f'"{w}" is not a valid time value.') from None
    if ftype == "bool":
        if w.lower() in ("1", "true"):
            return True
        if w.lower() in ("0", "false"):
            return False
        raise FilterError(f'"{w}" is not a valid boolean (use 1 or 0).')
    if ftype == "ipv4":
        return _parse_ipv4(w)
    if ftype == "mac":
        return _norm_mac(w)
    raise FilterError("This field cannot be compared with a value; use it on its own to test that it is present.")


# ---------------------------------------------------------------------------------------------------- parser

class _Parser:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def take(self):
        tok = self.peek()
        self.i += 1
        return tok

    def _is(self, val):
        k, v = self.peek()
        return v == val and k in ("op", "kw") or (k == "kw" and _LOGIC_WORDS.get(v) == val)

    def parse(self):
        node = self.p_or()
        if self.i < len(self.t):
            raise FilterError(f'Syntax error near "{self.t[self.i][1]}".')
        return node

    def p_or(self):
        node = self.p_xor()
        while self._is("||"):
            self.take()
            node = ("or", node, self.p_xor())
        return node

    def p_xor(self):
        node = self.p_and()
        while self._is("^^") or (self.peek() == ("kw", "xor")):
            self.take()
            node = ("xor", node, self.p_and())
        return node

    def p_and(self):
        node = self.p_not()
        while self._is("&&"):
            self.take()
            node = ("and", node, self.p_not())
        return node

    def p_not(self):
        if self._is("!"):
            self.take()
            return ("not", self.p_not())
        return self.p_primary()

    def p_primary(self):
        k, v = self.peek()
        if k is None:
            raise FilterError("Unexpected end of filter expression.")
        if k == "op" and v == "(":
            self.take()
            node = self.p_or()
            if self.peek() != ("op", ")"):
                raise FilterError("Unmatched ( in filter expression.")
            self.take()
            return node
        if k not in ("word", "kw"):
            raise FilterError(f'Syntax error near "{v}".')
        self.take()
        name = v if k == "word" else v
        if name in FIELDS:
            ftype = FIELDS[name]
        elif name in PROTOS:
            ftype = "proto"
        else:
            raise FilterError(f'"{name}" is neither a field nor a protocol name.')
        nk, nv = self.peek()
        if ftype == "proto":
            if nk == "kw" and nv in _WORD_OPS:
                raise FilterError(f'"{name}" is a protocol and cannot be compared; use it on its own.')
            return ("proto", name)
        mask = None
        if (nk, nv) == ("op", "&"):
            self.take()
            wk, wv = self.take()
            if wk != "word":
                raise FilterError("Expected a number after &.")
            if ftype != "uint":
                raise FilterError(f'"{name}" cannot be used with a bit mask.')
            mask = _parse_uint(wv)
            nk, nv = self.peek()
        op = None
        if nk == "op" and nv in ("==", "!=", ">=", "<=", ">", "<", "~"):
            op = "matches" if nv == "~" else nv
        elif nk == "kw" and nv in _WORD_OPS:
            op = _WORD_OPS[nv]
        if op is None:
            if mask is not None:
                return ("mask", name, mask, None, None)
            return ("present", name, ftype)
        self.take()
        if ftype == "label":
            raise FilterError(f'"{name}" is a label; test it on its own (no comparison).')
        if op == "in":
            if self.take() != ("op", "{"):
                raise FilterError("Expected { after 'in'.")
            items = []
            while self.peek() != ("op", "}"):
                ik, iv = self.take()
                if ik is None:
                    raise FilterError("Unmatched { in filter expression.")
                if ik == "word" and ".." in iv and ftype in ("uint", "time"):
                    lo, hi = iv.split("..", 1)
                    items.append(("range", _literal(ftype, "word", lo), _literal(ftype, "word", hi)))
                else:
                    items.append(("eq", _literal(ftype, ik, iv)))
            self.take()
            return ("in", name, ftype, items, mask)
        lk, lv = self.take()
        if lk is None:
            raise FilterError("Unexpected end of filter expression.")
        if lk == "op" or (lk == "kw" and lv in _LOGIC_WORDS.values()):
            raise FilterError(f'Syntax error near "{lv}".')
        if op in ("contains", "matches"):
            if ftype != "str":
                raise FilterError(f'"{name}" is not a string field, so {op} does not apply.')
            if op == "matches":
                try:
                    re.compile(lv, re.IGNORECASE)
                except re.error as exc:
                    raise FilterError(f"Invalid regular expression: {exc}") from None
            return ("cmp", name, ftype, op, lv, mask)
        if lk == "word" and lv in FIELDS and FIELDS[lv] == ftype and op in ("==", "!=", ">", "<", ">=", "<="):
            lit = ("field", lv)          # field-to-field comparison, e.g. frame.cap_len < frame.len
        else:
            lit = _literal(ftype, lk, lv)
        if ftype in ("bool", "mac", "str") and op not in ("==", "!="):
            raise FilterError(f'"{name}" cannot be compared with {op}.')
        return ("cmp", name, ftype, op, lit, mask)


@functools.lru_cache(maxsize=512)
def compile_filter(expr: str):
    expr = (expr or "").strip()
    if not expr:
        return ("true",)
    return _Parser(_tokenize(expr)).parse()


def validate(expr: str) -> str | None:
    """None when the filter is valid, else the error text Wireshark would show."""
    try:
        compile_filter(expr)
        return None
    except FilterError as exc:
        return str(exc)


# ---------------------------------------------------------------------------------------------------- packets

_LEGACY_PROTOS = {
    "TCP": ["eth", "ip", "tcp"], "HTTP": ["eth", "ip", "tcp", "http"], "TLS": ["eth", "ip", "tcp", "tls"],
    "SSH": ["eth", "ip", "tcp", "ssh"], "DNS": ["eth", "ip", "udp", "dns"], "UDP": ["eth", "ip", "udp"],
    "ICMP": ["eth", "ip", "icmp"], "ARP": ["eth", "arp"],
}


def _flag_int(flags: str) -> int:
    return sum(bit for name, bit in _FLAG_BITS.items() if name in (flags or ""))


def resolve(pkt: dict, marked=()) -> tuple[set, dict]:
    """Protocol stack and field map (field -> list of values) of one packet."""
    legacy = "protos" not in pkt
    protos = set(pkt["protos"]) if not legacy else set(_LEGACY_PROTOS.get(str(pkt.get("protocol", "")).upper(), ["eth", "ip"]))
    protos.add("frame")
    if "tls" in protos:
        protos.add("ssl")
    f: dict[str, list] = {}

    def put(k, v):
        f[k] = v if isinstance(v, list) else [v]

    put("frame.number", int(pkt["no"]))
    put("frame.len", int(pkt.get("length") or 0))
    put("frame.cap_len", int(pkt.get("cap_len") or pkt.get("length") or 0))
    put("frame.time_relative", float(pkt.get("time") or 0.0))
    if pkt.get("time_delta") is not None:
        put("frame.time_delta", float(pkt["time_delta"]))
    put("frame.marked", int(pkt["no"]) in marked)
    if pkt.get("eth_src"):
        put("eth.src", pkt["eth_src"])
        put("eth.dst", pkt.get("eth_dst") or "ff:ff:ff:ff:ff:ff")
        put("eth.addr", [pkt["eth_src"], pkt.get("eth_dst") or "ff:ff:ff:ff:ff:ff"])
    if "ip" in protos and pkt.get("src"):
        put("ip.src", ipaddress.IPv4Address(pkt["src"]))
        put("ip.dst", ipaddress.IPv4Address(pkt["dst"]))
        put("ip.addr", [ipaddress.IPv4Address(pkt["src"]), ipaddress.IPv4Address(pkt["dst"])])
        if pkt.get("ttl") is not None:
            put("ip.ttl", int(pkt["ttl"]))
    sp, dp = pkt.get("src_port"), pkt.get("dst_port")
    for l4 in ("tcp", "udp"):
        if l4 in protos and sp is not None:
            put(f"{l4}.srcport", int(sp))
            put(f"{l4}.dstport", int(dp))
            put(f"{l4}.port", [int(sp), int(dp)])
    if "tcp" in protos:
        flags = pkt.get("tcp_flags") or ""
        put("tcp.flags", _flag_int(flags))
        for nm, key in (("syn", "SYN"), ("ack", "ACK"), ("fin", "FIN"), ("reset", "RST"), ("push", "PSH")):
            put(f"tcp.flags.{nm}", key in flags)
        if pkt.get("stream_id") is not None:
            put("tcp.stream", pkt["stream_id"])
    if "udp" in protos and pkt.get("stream_id") is not None:
        put("udp.stream", pkt["stream_id"])
    if legacy:
        info = pkt.get("info") or ""
        proto = str(pkt.get("protocol", "")).upper()
        if proto == "HTTP":
            if info.upper().startswith(("GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS", "PATCH")):
                put("http.request", True)
            elif "HTTP/1" in info:
                put("http.response", True)
        if "retransmission" in info.lower():
            put("tcp.analysis.retransmission", True)
            put("tcp.analysis.flags", True)
    for k, v in (pkt.get("fields") or {}).items():
        if k in ("ip.src", "ip.dst", "ip.addr", "arp.src.proto_ipv4", "arp.dst.proto_ipv4", "dns.a", "dhcp.ip.your",
                 "dhcp.option.requested_ip_address", "dhcp.option.dhcp_server_id"):
            vals = v if isinstance(v, list) else [v]
            f[k] = [ipaddress.IPv4Address(x) if isinstance(x, str) else x for x in vals]
        else:
            put(k, v)
    return protos, f


# ---------------------------------------------------------------------------------------------------- evaluation

def _cmp_one(ftype, op, v, lit) -> bool:
    if op == "contains":
        return lit in v
    if op == "matches":
        return re.search(lit, v, re.IGNORECASE) is not None
    if ftype == "ipv4":
        if isinstance(lit, ipaddress.IPv4Network):
            inside = v in lit
            return inside if op == "==" else (not inside if op == "!=" else False)
        a, b = int(v), int(lit)
    else:
        a, b = v, lit
    return {"==": a == b, "!=": a != b, ">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]


def _eval(node, protos: set, f: dict) -> bool:
    kind = node[0]
    if kind == "true":
        return True
    if kind == "and":
        return _eval(node[1], protos, f) and _eval(node[2], protos, f)
    if kind == "or":
        return _eval(node[1], protos, f) or _eval(node[2], protos, f)
    if kind == "xor":
        return _eval(node[1], protos, f) != _eval(node[2], protos, f)
    if kind == "not":
        return not _eval(node[1], protos, f)
    if kind == "proto":
        return node[1] in protos or (node[1] == "_ws.malformed" and "_ws.malformed" in f)
    if kind == "present":
        _, name, ftype = node
        vals = f.get(name)
        if not vals:
            return False
        return any(v is True for v in vals) if ftype == "bool" else True
    if kind == "mask":
        return any((v & node[2]) != 0 for v in f.get(node[1], []))
    if kind == "cmp":
        _, name, ftype, op, lit, mask = node
        vals = f.get(name, [])
        if isinstance(lit, tuple) and lit and lit[0] == "field":
            rhs = f.get(lit[1], [])
            if op == "!=":
                return bool(vals) and bool(rhs) and not any(_cmp_one(ftype, "==", v, r) for v in vals for r in rhs)
            return any(_cmp_one(ftype, op, v, r) for v in vals for r in rhs)
        if mask is not None:
            vals = [v & mask for v in vals]
        if op == "!=":
            # all values differ AND the field is present; use `!(field == x)` to also match frames without the field
            return bool(vals) and not any(_cmp_one(ftype, "==", v, lit) for v in vals)
        return any(_cmp_one(ftype, op, v, lit) for v in vals)
    if kind == "in":
        _, name, ftype, items, mask = node
        for v in f.get(name, []):
            if mask is not None:
                v = v & mask
            for it in items:
                if it[0] == "eq" and _cmp_one(ftype, "==", v, it[1]):
                    return True
                if it[0] == "range" and it[1] <= v <= it[2]:
                    return True
        return False
    raise FilterError("internal: unknown node")


def matches(pkt: dict, expr: str, marked=()) -> bool:
    """True when the packet passes the display filter. Raises FilterError on a bad filter."""
    ast = compile_filter(expr)
    if ast[0] == "true":
        return True
    protos, f = resolve(pkt, marked)
    return _eval(ast, protos, f)

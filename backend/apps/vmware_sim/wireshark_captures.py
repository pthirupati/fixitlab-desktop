"""Deterministic synthetic packet captures for the Wireshark labs.

Nothing here is a real pcap. A scenario function scripts a conversation (handshakes, HTTP exchanges, DNS lookups,
TLS records, ARP, DHCP) with fixed timestamps; `Cap.finish()` then numbers the frames, assigns tcp.stream / udp.stream
indexes, and runs a TCP sequence analyser that implements the rules Wireshark documents for its expert-info flags
(retransmission, fast retransmission, duplicate ACK, zero window, window update, "previous segment not captured"),
plus the DNS request/response matching, HTTP time-since-request, ARP duplicate-address detection and time-delta
fields. So an analysis flag is DERIVED from the packets, never hard-coded onto a frame, and the grader reads those same
derived fields.

The simulation simplifies in the open: one IPv4 LAN plus a gateway MAC for off-link hosts, relative sequence numbers
only, no checksums, no window scaling, no IP fragmentation, no real cryptography (TLS payloads are labelled, not
encrypted bytes) and the capture point is stated per lab.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field

# 2026-10-20 09:14:00 UTC. Fixed so a capture is byte-for-byte reproducible.
START_EPOCH = 1792487640
GW_MAC = "00:50:56:aa:00:01"
_ORDER = ("FIN", "SYN", "RST", "PSH", "ACK", "URG")


def _flags(s: str) -> str:
    have = {x.strip().upper() for x in (s or "").split(",") if x.strip()}
    return ", ".join(f for f in _ORDER if f in have)


def lan_mac(ip: str) -> str:
    a = ip.split(".")
    return f"00:50:56:{int(a[1]):02x}:{int(a[2]):02x}:{int(a[3]):02x}"


@dataclass
class Capture:
    slug: str
    pkts: list
    payloads: dict          # global stream id -> [{direction, data}]
    meta: dict              # author's ground truth that cannot be read off the frames (documented per lab)
    point: str              # where the capture was taken
    hosts: dict
    start_epoch: int = START_EPOCH

    def by_no(self, no: int):
        return self.pkts[no - 1] if 1 <= no <= len(self.pkts) else None


class Cap:
    def __init__(self) -> None:
        self.raw: list[dict] = []
        self.macs: dict[str, str] = {}
        self.hosts: dict[str, str] = {}
        self._payload: dict[tuple, list] = {}
        self.meta: dict = {}
        self.point = ""

    # -- address helpers ---------------------------------------------------------------------------------
    def mac(self, ip: str) -> str:
        if ip in self.macs:
            return self.macs[ip]
        try:
            addr = ipaddress.IPv4Address(ip)
        except ValueError:
            return GW_MAC
        if addr.is_private and ip.startswith("10.0."):
            return lan_mac(ip)
        return GW_MAC

    # -- raw frames --------------------------------------------------------------------------------------
    def add(self, t: float, kind: str, src: str, dst: str, sport=None, dport=None, **kw) -> dict:
        rec = {"t": float(t), "idx": len(self.raw), "kind": kind, "src": src, "dst": dst, "sport": sport, "dport": dport,
               "flags": "", "seq": 0, "ack": 0, "win": 0, "ln": 0, "proto": None, "protos": [], "info": None,
               "fields": {}, "detail": [], "eth_src": None, "eth_dst": None, "cap_len": None, "ttl": 64, "mss": False,
               "length": None, "sid_key": None}
        rec.update({k: v for k, v in kw.items() if v is not None})
        self.raw.append(rec)
        return rec

    def tcp(self, t, src, sport, dst, dport, flags, seq, ack, win, ln=0, **kw) -> dict:
        return self.add(t, "tcp", src, dst, sport, dport, flags=_flags(flags), seq=seq, ack=ack, win=win, ln=ln, **kw)

    def udp(self, t, src, sport, dst, dport, ln, **kw) -> dict:
        return self.add(t, "udp", src, dst, sport, dport, ln=ln, **kw)

    def conn(self, cip, cport, sip, sport, **kw) -> "Conn":
        return Conn(self, cip, cport, sip, sport, **kw)

    def add_payload(self, key: tuple, direction: str, data: str) -> None:
        self._payload.setdefault(key, []).append({"direction": direction, "data": data})

    # -- application helpers -----------------------------------------------------------------------------
    def dns_query(self, t, client, cport, server, name, qid, qtype=1) -> dict:
        tn = {1: "A", 28: "AAAA", 15: "MX"}.get(qtype, str(qtype))
        return self.udp(t, client, cport, server, 53, 30 + len(name), proto="DNS", protos=["dns"],
                        info=f"Standard query 0x{qid:04x} {tn} {name}",
                        fields={"dns.id": qid, "dns.flags.response": False, "dns.qry.name": name,
                                "dns.qry.type": qtype})

    def dns_response(self, t, server, client, cport, name, qid, rcode=0, answers=(), qtype=1) -> dict:
        tn = {1: "A", 28: "AAAA", 15: "MX"}.get(qtype, str(qtype))
        words = {0: "", 2: " Server failure", 3: " No such name", 5: " Refused"}[rcode]
        info = f"Standard query response 0x{qid:04x}{words} {tn} {name}" + "".join(f" A {a}" for a in answers)
        if rcode == 3:
            info += " SOA ns1.corp.example"
        fields = {"dns.id": qid, "dns.flags.response": True, "dns.flags.rcode": rcode, "dns.qry.name": name,
                  "dns.qry.type": qtype}
        if answers:
            fields["dns.a"] = list(answers)
            fields["dns.resp.name"] = name
        detail = [(1, f"Domain Name System (response), Reply code: {['No error', '', 'Server failure', 'No such name', '', 'Refused'][rcode]} ({rcode})")]
        return self.udp(t, server, 53, client, cport, 46 + len(name) + 16 * len(answers), proto="DNS", protos=["dns"],
                        info=info, fields=fields, detail=detail)

    def arp(self, t, op, sender_ip, sender_mac, target_ip, target_mac, eth_dst=None, gratuitous=False) -> dict:
        if op == 1:
            info = f"Who has {target_ip}? Tell {sender_ip}"
            eth_dst = eth_dst or "ff:ff:ff:ff:ff:ff"
        else:
            info = f"{sender_ip} is at {sender_mac}"
            eth_dst = eth_dst or target_mac
        if gratuitous:
            info = f"Gratuitous ARP for {sender_ip} ({'Request' if op == 1 else 'Reply'})"
        fields = {"arp.opcode": op, "arp.src.hw_mac": sender_mac, "arp.src.proto_ipv4": sender_ip,
                  "arp.dst.hw_mac": target_mac, "arp.dst.proto_ipv4": target_ip, "arp.isgratuitous": gratuitous}
        return self.add(t, "arp", sender_ip, target_ip, proto="ARP", protos=["eth", "arp"], info=info, fields=fields,
                        eth_src=sender_mac, eth_dst=eth_dst, length=42)

    def dhcp(self, t, mtype, client_mac, xid, src, dst, server_id=None, yiaddr=None, requested=None) -> dict:
        names = {1: "DHCP Discover", 2: "DHCP Offer", 3: "DHCP Request", 4: "DHCP Decline", 5: "DHCP ACK",
                 6: "DHCP NAK", 7: "DHCP Release"}
        from_client = mtype in (1, 3, 4, 7)
        sport, dport = (68, 67) if from_client else (67, 68)
        fields = {"dhcp.option.dhcp": mtype, "dhcp.id": xid, "dhcp.hw.mac_addr": client_mac}
        if server_id:
            fields["dhcp.option.dhcp_server_id"] = server_id
        if yiaddr:
            fields["dhcp.ip.your"] = yiaddr
        if requested:
            fields["dhcp.option.requested_ip_address"] = requested
        return self.udp(t, src, sport, dst, dport, 300, proto="DHCP", protos=["dhcp"],
                        info=f"{names[mtype]} - Transaction ID 0x{xid:08x}", fields=fields,
                        eth_src=client_mac if from_client else self.mac(src),
                        eth_dst="ff:ff:ff:ff:ff:ff" if dst.endswith(".255") else self.mac(dst),
                        ttl=64 if not from_client else 128)

    # -- finish ------------------------------------------------------------------------------------------
    def finish(self, slug: str) -> Capture:
        order = sorted(self.raw, key=lambda r: (r["t"], r["idx"]))
        pkts: list[dict] = []
        sid_by_key: dict = {}
        l4_index = {"tcp": 0, "udp": 0}
        l4_by_key: dict = {}
        payload_by_sid: dict = {}
        prev_t = 0.0
        for no, r in enumerate(order, 1):
            kind = r["kind"]
            key = None
            sid = None
            l4idx = None
            if kind in ("tcp", "udp"):
                ends = frozenset({(r["src"], r["sport"]), (r["dst"], r["dport"])})
                key = (kind, ends)
                if key not in sid_by_key:
                    sid_by_key[key] = len(sid_by_key)
                    l4_by_key[key] = l4_index[kind]
                    l4_index[kind] += 1
                sid, l4idx = sid_by_key[key], l4_by_key[key]
            r["_no"], r["_sid"], r["_l4"], r["_key"] = no, sid, l4idx, key
            proto = r["proto"] or ("TCP" if kind == "tcp" else "UDP")
            base = 14 + (20 if kind != "arp" else 0) + (20 if kind == "tcp" else 8 if kind == "udp" else 0)
            length = r["length"] or (base + int(r["ln"] or 0))
            pk = {
                "no": no, "time": round(r["t"], 6), "src": r["src"], "dst": r["dst"], "protocol": proto,
                "src_port": r["sport"], "dst_port": r["dport"], "length": length, "info": r["info"] or "",
                "tcp_flags": r["flags"] if kind == "tcp" else "", "stream_id": sid, "l4": kind if kind != "arp" else None,
                "protos": list(r["protos"]) if kind == "arp" else ["eth", "ip", kind] + list(r["protos"]),
                "eth_src": r["eth_src"] or self.mac(r["src"]),
                "eth_dst": r["eth_dst"] or self.mac(r["dst"]),
                "ttl": r["ttl"] if kind != "arp" else None,
                "time_delta": round(r["t"] - prev_t, 6) if no > 1 else 0.0,
                "cap_len": r["cap_len"] or length,
                "fields": dict(r["fields"]),
                "detail": [list(d) for d in r["detail"]],
            }
            prev_t = r["t"]
            if kind == "tcp":
                pk["fields"].update({"tcp.stream": l4idx, "tcp.len": int(r["ln"]), "tcp.seq": r["seq"],
                                     "tcp.ack": r["ack"], "tcp.window_size_value": r["win"]})
                if not r["info"]:
                    ack = f" Ack={r['ack']}" if "ACK" in r["flags"] else ""
                    mss = " MSS=1460 SACK_PERM" if r["mss"] else ""
                    pk["info"] = (f"{r['sport']} > {r['dport']} [{r['flags']}] Seq={r['seq']}{ack} Win={r['win']} "
                                  f"Len={r['ln']}{mss}")
            elif kind == "udp":
                pk["fields"]["udp.stream"] = l4idx
            r["_pk"] = pk
            pkts.append(pk)
        _tcp_analysis(order)
        _dns_match(order)
        _http_time(order)
        _arp_duplicates(order)
        for r in order:
            pk = r["_pk"]
            if r["_key"] and self._payload.get(r["_key"]) and r["_sid"] not in payload_by_sid:
                payload_by_sid[r["_sid"]] = self._payload[r["_key"]]
        return Capture(slug=slug, pkts=pkts, payloads=payload_by_sid, meta=dict(self.meta), point=self.point,
                       hosts=dict(self.hosts))


@dataclass
class Conn:
    cap: Cap
    cip: str
    cport: int
    sip: str
    sport: int
    cwin: int = 64240
    swin: int = 65535
    nxt: dict = field(default_factory=lambda: {"c": 0, "s": 0})
    win: dict = field(default_factory=dict)

    def __post_init__(self):
        self.win = {"c": self.cwin, "s": self.swin}
        self.key = ("tcp", frozenset({(self.cip, self.cport), (self.sip, self.sport)}))

    def _ep(self, side):
        return (self.cip, self.cport, self.sip, self.sport) if side == "c" else (self.sip, self.sport, self.cip, self.cport)

    def hs(self, t, rtt=0.02) -> None:
        """SYN, SYN/ACK, ACK."""
        a, ap, b, bp = self._ep("c")
        self.cap.tcp(t, a, ap, b, bp, "SYN", 0, 0, self.win["c"], 0, mss=True)
        self.cap.tcp(t + rtt, b, bp, a, ap, "SYN, ACK", 0, 1, self.win["s"], 0, mss=True)
        self.cap.tcp(t + rtt + 0.0005, a, ap, b, bp, "ACK", 1, 1, self.win["c"], 0)
        self.nxt = {"c": 1, "s": 1}

    def syn(self, t, seq=0) -> dict:
        a, ap, b, bp = self._ep("c")
        return self.cap.tcp(t, a, ap, b, bp, "SYN", seq, 0, self.win["c"], 0, mss=True)

    def data(self, t, side, n, *, seq=None, ack=None, win=None, flags="PSH, ACK", payload=None, **kw) -> int:
        a, ap, b, bp = self._ep(side)
        other = "s" if side == "c" else "c"
        use = self.nxt[side] if seq is None else seq
        self.cap.tcp(t, a, ap, b, bp, flags, use, self.nxt[other] if ack is None else ack,
                     self.win[side] if win is None else win, n, **kw)
        if seq is None:
            self.nxt[side] += n
        if payload is not None:
            self.cap.add_payload(self.key, "c2s" if side == "c" else "s2c", payload)
        return use

    def ack(self, t, side, *, ack=None, win=None, seq=None) -> None:
        a, ap, b, bp = self._ep(side)
        other = "s" if side == "c" else "c"
        if win is not None:
            self.win[side] = win
        self.cap.tcp(t, a, ap, b, bp, "ACK", self.nxt[side] if seq is None else seq,
                     self.nxt[other] if ack is None else ack, self.win[side], 0)

    def fin(self, t, side) -> None:
        a, ap, b, bp = self._ep(side)
        other = "s" if side == "c" else "c"
        self.cap.tcp(t, a, ap, b, bp, "FIN, ACK", self.nxt[side], self.nxt[other], self.win[side], 0)
        self.nxt[side] += 1

    def rst(self, t, side, with_ack=True) -> dict:
        a, ap, b, bp = self._ep(side)
        other = "s" if side == "c" else "c"
        return self.cap.tcp(t, a, ap, b, bp, "RST, ACK" if with_ack else "RST", self.nxt[side],
                            self.nxt[other] if with_ack else 0, 0, 0)

    # -- HTTP --------------------------------------------------------------------------------------------
    def http(self, t, method, uri, host, status, body="", rt=0.03, reason=None, server="nginx/1.24.0",
             req_headers="", resp_headers="", ctype="text/html", req_body="", ack_delay=0.0008) -> None:
        reasons = {200: "OK", 201: "Created", 302: "Found", 304: "Not Modified", 401: "Unauthorized", 403: "Forbidden",
                   404: "Not Found", 500: "Internal Server Error", 502: "Bad Gateway", 503: "Service Unavailable"}
        reason = reason or reasons.get(status, "OK")
        req = (f"{method} {uri} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: curl/8.4.0\r\nAccept: */*\r\n{req_headers}"
               + (f"Content-Length: {len(req_body)}\r\nContent-Type: application/x-www-form-urlencoded\r\n" if req_body else "")
               + "\r\n" + req_body)
        res = (f"HTTP/1.1 {status} {reason}\r\nServer: {server}\r\nContent-Type: {ctype}\r\n"
               f"Content-Length: {len(body)}\r\n{resp_headers}\r\n{body}")
        rq = {"http.request": True, "http.request.method": method, "http.request.uri": uri, "http.host": host,
              "http.request.full_uri": f"http://{host}{uri}"}
        if "Authorization:" in req_headers:
            rq["http.authorization"] = req_headers.split("Authorization:")[1].split("\r\n")[0].strip()
        self.data(t, "c", len(req), proto="HTTP", protos=["http"], info=f"{method} {uri} HTTP/1.1", fields=rq,
                  payload=req)
        self.ack(t + ack_delay, "s")
        rs = {"http.response": True, "http.response.code": status, "http.server": server}
        self.data(t + rt, "s", len(res), proto="HTTP", protos=["http"], info=f"HTTP/1.1 {status} {reason}  ({ctype})",
                  fields=rs, payload=res)
        self.ack(t + rt + ack_delay, "c")

    # -- TLS ---------------------------------------------------------------------------------------------
    def tls(self, t, side, n, info, *, version="TLSv1.2", fields=None, detail=None, **kw) -> int:
        f = {"tls.record.version": {"TLSv1": 0x0301, "TLSv1.1": 0x0302, "TLSv1.2": 0x0303, "TLSv1.3": 0x0303}[version]}
        f.update(fields or {})
        return self.data(t, side, n, proto=version, protos=["tls"], info=info, fields=f, detail=detail or [], **kw)


# ---------------------------------------------------------------------------------------------------- analysers

def _tcp_analysis(order: list[dict]) -> None:
    """Wireshark's TCP sequence analysis, simplified. Per stream and direction we track the next expected sequence
    number, the last ACK and window, and the running duplicate-ACK count."""
    st: dict = {}
    for r in order:
        if r["kind"] != "tcp":
            continue
        pk = r["_pk"]
        s = st.setdefault(r["_key"], {"dir": {}, "first": (r["src"], r["sport"])})
        d = 0 if (r["src"], r["sport"]) == s["first"] else 1
        me = s["dir"].setdefault(d, {"next": None, "ack": None, "win": None, "dup": 0, "dup_frame": None,
                                     "dup_t": None})
        pe = s["dir"].setdefault(1 - d, {"next": None, "ack": None, "win": None, "dup": 0, "dup_frame": None,
                                         "dup_t": None})
        flags, seq, ack, win, ln = r["flags"], r["seq"], r["ack"], r["win"], int(r["ln"])
        syn, fin, rst = "SYN" in flags, "FIN" in flags, "RST" in flags
        consume = ln + (1 if (syn or fin) else 0)
        f = pk["fields"]
        marks: list[str] = []

        def flag(name, text):
            f[f"tcp.analysis.{name}"] = True
            marks.append(text)

        if not rst:
            if consume > 0:
                if me["next"] is None:
                    me["next"] = seq
                if seq + consume <= me["next"]:
                    fast = pe["dup"] >= 3 and pe["dup_t"] is not None and r["t"] - pe["dup_t"] < 0.02
                    if fast:
                        flag("fast_retransmission", "[TCP Fast Retransmission]")
                    if fast:
                        f["tcp.analysis.retransmission"] = True
                    else:
                        flag("retransmission", "[TCP Retransmission]")
                elif seq > me["next"]:
                    flag("lost_segment", "[TCP Previous segment not captured]")
                    me["next"] = seq + consume
                else:
                    me["next"] = seq + consume
            elif "ACK" in flags and not syn:
                outstanding = pe["next"] is not None and ack < pe["next"]
                if (me["ack"] is not None and ack == me["ack"] and win == me["win"] and win != 0 and outstanding
                        and seq == (me["next"] if me["next"] is not None else seq)):
                    me["dup"] += 1
                    me["dup_t"] = r["t"]
                    f["tcp.analysis.duplicate_ack"] = True
                    f["tcp.analysis.duplicate_ack_num"] = me["dup"]
                    f["tcp.analysis.duplicate_ack_frame"] = me["dup_frame"]
                    marks.append(f"[TCP Dup ACK {me['dup_frame']}#{me['dup']}]")
                elif win == 0:
                    flag("zero_window", "[TCP ZeroWindow]")
                elif me["ack"] is not None and ack == me["ack"] and me["win"] is not None and win > me["win"]:
                    flag("window_update", "[TCP Window Update]")
            if "ACK" in flags:
                if me["ack"] != ack:
                    me["dup"] = 0
                    me["dup_frame"] = r["_no"]
                me["ack"] = ack
            if not syn or "ACK" in flags:
                me["win"] = win
            if consume > 0 and win == 0 and not syn:
                f["tcp.analysis.zero_window"] = True
                marks.append("[TCP ZeroWindow]")
        if marks:
            f["tcp.analysis.flags"] = True
            pk["info"] = " ".join(marks) + " " + pk["info"]


def _dns_match(order: list[dict]) -> None:
    pend: dict = {}
    queries: list = []
    for r in order:
        f = r["_pk"]["fields"]
        if "dns.id" not in f:
            continue
        if not f["dns.flags.response"]:
            key = (f["dns.id"], r["src"], r["sport"], r["dst"])
            pend.setdefault(key, []).append(r)
            queries.append((key, r))
        else:
            key = (f["dns.id"], r["dst"], r["dport"], r["src"])
            waiting = pend.get(key)
            if waiting:
                q = waiting.pop(0)
                q["_pk"]["fields"]["dns.response_in"] = r["_no"]
                f["dns.response_to"] = q["_no"]
    for key, q in queries:
        if "dns.response_in" not in q["_pk"]["fields"]:
            q["_pk"]["fields"]["dns.response_missing"] = True
            q["_pk"]["fields"]["_ws.expert.dns"] = "DNS response missing"


def _http_time(order: list[dict]) -> None:
    last_req: dict = {}
    for r in order:
        f = r["_pk"]["fields"]
        if r["kind"] != "tcp":
            continue
        if f.get("http.request"):
            last_req[r["_key"]] = r
        elif f.get("http.response") and r["_key"] in last_req:
            f["http.time"] = round(r["t"] - last_req.pop(r["_key"])["t"], 6)


def _arp_duplicates(order: list[dict]) -> None:
    seen: dict = {}
    for r in order:
        f = r["_pk"]["fields"]
        if "arp.opcode" not in f:
            continue
        ip, mac = f["arp.src.proto_ipv4"], f["arp.src.hw_mac"]
        if ip == "0.0.0.0":
            continue
        if ip in seen and seen[ip][0] != mac:
            f["arp.duplicate-address-detected"] = True
            f["arp.duplicate-address-frame"] = seen[ip][1]
            r["_pk"]["info"] += f" (duplicate use of {ip} detected!)"
        else:
            seen.setdefault(ip, (mac, r["_no"]))

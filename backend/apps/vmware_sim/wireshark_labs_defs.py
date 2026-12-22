"""The 14 graded packet-analysis labs. Truth is computed from each lab's capture (see wireshark_labs.py)."""

from __future__ import annotations

import functools
import re
import statistics

from . import wireshark_labs as wl
from .wireshark_labs import (_cap, _kept, captured_nos, covers, finding_ok, followed, frame_finding, fv, has,
                             io_isolates, isolates, need, nos, opts, reg, slot, slot_choice, stats_opened, stream_nos,
                             stream_of, names_of)

TRUTH: dict = {}


def tr(state: dict) -> dict:
    return _truth(state["lab_slug"])


@functools.lru_cache(maxsize=32)
def _truth(slug: str) -> dict:
    return TRUTH[slug](wl.capture_for(slug))


def _by(cap, no):
    return cap.pkts[no - 1]


def _ok(state, fid, key, label, **kw):
    return finding_ok(state, fid, tr(state)[key], label, **kw)


def _fr(state, fid, key, label):
    return frame_finding(state, fid, tr(state)[key], label)


def _flagged(cap):
    return nos(cap, lambda p: has(p, "tcp.analysis.flags"))


# =================================================================================================== 1 ws-tcp-retrans

def _t_retrans(cap):
    retx = nos(cap, lambda p: has(p, "tcp.analysis.retransmission"))
    fast = nos(cap, lambda p: has(p, "tcp.analysis.fast_retransmission"))
    dup = nos(cap, lambda p: has(p, "tcp.analysis.duplicate_ack"))
    fs = fv(_by(cap, min(fast)), "tcp.stream")
    first = min(n for n in retx if fv(_by(cap, n), "tcp.stream") == fs)
    dup_streams = {fv(_by(cap, n), "tcp.stream") for n in dup}
    rto = min(s for s in {fv(_by(cap, n), "tcp.stream") for n in retx} if s != fs and s not in dup_streams)
    return {"retx": retx, "fast": fast, "dup": dup, "flagged": _flagged(cap), "fast_stream": fs, "first_retx": first,
            "rto_stream": rto, "dup_host": _by(cap, min(dup))["src"], "loss": "loss_toward_receiver",
            "rto_cause": "tail_loss"}


TRUTH["ws-tcp-retrans"] = _t_retrans
reg("ws-tcp-retrans", title="TCP retransmissions and duplicate ACKs: where is the loss?",
    ticket=("Backups from file-srv 10.0.1.20 are crawling and the network team says 'the link is fine'. You have a SPAN "
            "capture taken at the file server (the sender). Find out what the TCP analysis flags say: which transfer "
            "needed a fast retransmit, which one only recovered after its retransmission timer fired, and what the "
            "duplicate ACKs imply about where the loss is."),
    findings=[
        slot("fast_stream", "tcp.stream index of the transfer that recovered by FAST retransmit", "int"),
        slot("first_retx_frame", "Frame number of the first retransmitted segment in that stream", "int"),
        slot("rto_stream", "tcp.stream index of the transfer that recovered only after the retransmission TIMER fired", "int"),
        slot("dupack_host", "Host that sent the duplicate ACKs", "ip"),
        slot_choice("loss_direction", "What the duplicate ACKs tell you", opts(
            ("loss_toward_receiver", "Data segments are being lost on the path towards the host that sends the duplicate ACKs"),
            ("loss_acks", "The ACKs from the receiver are being lost on the way back"),
            ("receiver_slow", "The receiving application is slow to read its socket"),
            ("sender_slow", "The sending application is slow to produce data"))),
        slot_choice("rto_cause", "Why the other stream needed timer-driven retransmissions", opts(
            ("tail_loss", "The lost segment was the last one, so nothing after it could trigger duplicate ACKs; the timer fired (RTO doubled)"),
            ("fast_retransmit", "Three duplicate ACKs triggered a fast retransmit"),
            ("zero_window", "The receiver advertised a zero window"),
            ("keepalive", "TCP keep-alive probes"))),
    ],
    tasks=[
        ("retx", "Show every TCP retransmission with a display filter, and only analysis-flagged frames",
         "Wireshark flags these with a field you can filter on directly. Try the expert-info field name for retransmissions; "
         "avoid a filter that also shows ordinary packets.",
         lambda s: covers(s, tr(s)["retx"], tr(s)["flagged"], "the TCP retransmissions")),
        ("dupack", "Show the duplicate ACKs the same way",
         "There is an analysis field for duplicate ACKs. tcp.analysis.flags shows every flagged frame at once.",
         lambda s: covers(s, tr(s)["dup"], tr(s)["flagged"], "the duplicate ACKs")),
        ("streams", "Record the fast-retransmit stream, its first retransmitted frame (open that frame), and the timer-driven stream",
         "tcp.stream is shown in the packet details. A fast retransmission follows three duplicate ACKs within a few milliseconds.",
         lambda s: need(_ok(s, "fast_stream", "fast_stream", "fast-retransmit stream"),
                        _fr(s, "first_retx_frame", "first_retx", "first retransmitted frame"),
                        _ok(s, "rto_stream", "rto_stream", "timer-driven stream"))),
        ("conclude", "Say who sent the duplicate ACKs and what they and the other stream's silence imply",
         "A duplicate ACK is the receiver repeating 'I still need the next byte'. Think about who is retransmitting and who is complaining.",
         lambda s: need(wl.LABS.labs["ws-tcp-retrans"]["tasks"][0][3](s), wl.LABS.labs["ws-tcp-retrans"]["tasks"][1][3](s),
                        wl.LABS.labs["ws-tcp-retrans"]["tasks"][2][3](s),
                        _ok(s, "dupack_host", "dup_host", "duplicate-ACK host", kind="text"),
                        _ok(s, "loss_direction", "loss", "loss direction", kind="text"),
                        _ok(s, "rto_cause", "rto_cause", "timer-driven cause", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["flagged"], "analysis-flagged frames")])


# =================================================================================================== 2 ws-tcp-zero-window

def _t_zw(cap):
    zw = nos(cap, lambda p: has(p, "tcp.analysis.zero_window"))
    wu = nos(cap, lambda p: has(p, "tcp.analysis.window_update"))
    first = min(zw)
    stream = fv(_by(cap, first), "tcp.stream")
    wu_after = min(n for n in wu if n > first and fv(_by(cap, n), "tcp.stream") == stream)
    stall = round(_by(cap, wu_after)["time"] - _by(cap, first)["time"])
    return {"zw": zw, "wu": wu, "flagged": _flagged(cap), "stream": stream, "first": first, "host": _by(cap, first)["src"],
            "stall": stall, "stream_nos": stream_nos(cap, stream), "cause": "receiver_not_reading"}


TRUTH["ws-tcp-zero-window"] = _t_zw
reg("ws-tcp-zero-window", title="Zero window: who is the bottleneck?",
    ticket=("A nightly backup from client-15 to a NAS keeps stalling for seconds at a time while the network graphs are clean. "
            "The capture was taken on the client. Use TCP analysis to find the stall, name the host that closed its window, "
            "measure how long the transfer was frozen, and say what that means."),
    findings=[
        slot("zw_stream", "tcp.stream index of the stalled transfer", "int"),
        slot("first_zw_frame", "Frame number of the first ZeroWindow frame (open it)", "int"),
        slot("stalled_host", "Host that advertised the zero window", "ip"),
        slot("stall_seconds", "Whole seconds between the first ZeroWindow frame and the window update (+/- 1 s)", "int"),
        slot_choice("zw_cause", "What a zero window from that host means", opts(
            ("receiver_not_reading", "That host's application is not draining its receive buffer, so the advertised window shrank to 0"),
            ("network_loss", "Packets are being dropped in the network"),
            ("sender_cwnd", "The sender's congestion window is full"),
            ("mtu", "A path-MTU black hole"))),
    ],
    tasks=[
        ("zwflags", "Show the ZeroWindow and window-update frames with a display filter (analysis fields only)",
         "tcp.analysis.zero_window and tcp.analysis.window_update are separate fields; combine them or use tcp.analysis.flags.",
         lambda s: covers(s, tr(s)["zw"] | tr(s)["wu"], tr(s)["flagged"], "the zero-window and window-update frames")),
        ("stream", "Isolate the stalled transfer's whole conversation",
         "Use the stream index shown in the packet details (tcp.stream == N), or both endpoints and ports.",
         lambda s: isolates(s, tr(s)["stream_nos"], "the stalled stream")),
        ("find", "Record the stalled stream, the first ZeroWindow frame (open it) and the host that closed its window",
         "In a ZeroWindow frame the SENDER of that frame is the one whose buffer is full.",
         lambda s: need(_ok(s, "zw_stream", "stream", "stalled stream"), _fr(s, "first_zw_frame", "first", "first ZeroWindow frame"),
                        _ok(s, "stalled_host", "host", "stalled host", kind="text"))),
        ("conclude", "Measure the stall and state the cause",
         "Subtract the frame times (frame.time_relative). A retransmission is not the issue here: nothing was lost.",
         lambda s: need(wl.LABS.labs["ws-tcp-zero-window"]["tasks"][0][3](s), wl.LABS.labs["ws-tcp-zero-window"]["tasks"][1][3](s),
                        wl.LABS.labs["ws-tcp-zero-window"]["tasks"][2][3](s),
                        _ok(s, "stall_seconds", "stall", "stall duration", tol=1),
                        _ok(s, "zw_cause", "cause", "cause", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["flagged"], "analysis-flagged frames")])


# ================================================================================ 3 wireshark-diagnose-tcp-retransmission

def _t_hs(cap):
    streams = {}
    for p in cap.pkts:
        if "tcp" in p["protos"]:
            streams.setdefault(fv(p, "tcp.stream"), []).append(p)
    noreply = rst_stream = None
    for sid, ps in streams.items():
        syns = [p for p in ps if "SYN" in p["tcp_flags"] and "ACK" not in p["tcp_flags"]]
        if not syns:
            continue
        initiator = syns[0]["src"]
        replies = [p for p in ps if p["src"] != initiator]
        if any("RST" in p["tcp_flags"] for p in replies):
            rst_stream = sid
        elif not replies and len(syns) > 1:
            noreply = sid
    rst = min(p["no"] for p in streams[rst_stream] if "RST" in p["tcp_flags"])
    retx = nos(cap, lambda p: has(p, "tcp.analysis.retransmission") and fv(p, "tcp.stream") == noreply)
    return {"noreply": noreply, "rst_stream": rst_stream, "rst": rst, "rst_host": _by(cap, rst)["src"],
            "syn_retx": len(retx), "retx": retx, "rst_set": {rst},
            "within": {p["no"] for sid in (noreply, rst_stream) for p in streams[sid]},
            "evidence_marks": {rst} | retx | {p["no"] for p in streams[noreply] if "SYN" in p["tcp_flags"]},
            "c_noreply": "filtered_or_down", "c_rst": "closed_port"}


TRUTH["wireshark-diagnose-tcp-retransmission"] = _t_hs
_HS_CAUSES = opts(
    ("filtered_or_down", "Packets are silently dropped: a firewall DROP rule, or the host or path is down"),
    ("closed_port", "The host is up and reachable but nothing is listening on that port (it refuses with a RST)"),
    ("app_reset", "The application accepted the connection and then reset it"),
    ("tls_mismatch", "A TLS version or cipher mismatch"))
_HS = "wireshark-diagnose-tcp-retransmission"
reg(_HS, title="Failed TCP handshakes: dropped or refused?",
    ticket=("Users report two services on app-01 (10.0.0.80) are unreachable: the one on port 8080 hangs and then times out, "
            "the one on port 9090 fails instantly. Both failures are in this capture. Surface them, MARK the frame where a "
            "connection was refused, and work out what each failure mode means for the service."),
    findings=[
        slot("noreply_stream", "tcp.stream index of the connection that never got any answer", "int"),
        slot("syn_retx", "How many times the client RETRANSMITTED the SYN in that stream", "int"),
        slot_choice("noreply_cause", "What 'SYN, retransmitted SYNs, never a reply' indicates", _HS_CAUSES),
        slot("rst_stream", "tcp.stream index of the connection that was refused", "int"),
        slot("rst_frame", "Frame number of the RST (open it)", "int"),
        slot("rst_host", "Host that sent the RST", "ip"),
        slot_choice("rst_cause", "What 'SYN answered at once by RST, ACK' indicates", _HS_CAUSES),
    ],
    tasks=[
        ("rst", "Show the connection reset with a display filter that excludes the healthy traffic",
         "TCP flags are filterable (tcp.flags.reset). Keep other streams out of the view.",
         lambda s: covers(s, tr(s)["rst_set"], tr(s)["within"], "the RST frame")),
        ("syn", "Show the retransmitted SYNs of the unanswered connection, nothing else",
         "tcp.analysis.retransmission is true for a retransmitted SYN; add the port or stream to keep it narrow.",
         lambda s: covers(s, tr(s)["retx"], tr(s)["within"], "the retransmitted SYNs")),
        ("mark", "Mark the RST frame (and only evidence frames)",
         "Click the flag beside a packet, or use Mark/Unmark. Marking unrelated frames does not count.",
         lambda s: (tr(s)["rst"] in (s.get("marked_packets") or []), "mark the frame carrying the RST") if
         set(s.get("marked_packets") or []) <= tr(s)["evidence_marks"] else (False, "you marked frames that are not evidence; unmark them")),
        ("conclude", "Record both streams, the RST frame and sender, the SYN retransmission count and what each failure mode means",
         "No reply at all points to the packet being dropped or the host being down. A RST is an answer: someone refused.",
         lambda s: need(wl.LABS.labs[_HS]["tasks"][0][3](s), wl.LABS.labs[_HS]["tasks"][1][3](s),
                        wl.LABS.labs[_HS]["tasks"][2][3](s),
                        _ok(s, "noreply_stream", "noreply", "unanswered stream"),
                        _ok(s, "syn_retx", "syn_retx", "SYN retransmission count"),
                        _ok(s, "noreply_cause", "c_noreply", "cause of the silence", kind="text"),
                        _ok(s, "rst_stream", "rst_stream", "refused stream"),
                        _fr(s, "rst_frame", "rst", "RST frame"),
                        _ok(s, "rst_host", "rst_host", "RST sender", kind="text"),
                        _ok(s, "rst_cause", "c_rst", "cause of the RST", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["within"], "frames of the failing connections")])


# =================================================================================================== 4 ws-dns-filter

def _t_dns(cap):
    resp_bad = [p for p in cap.pkts if has(p, "dns.flags.response") and fv(p, "dns.flags.response") and fv(p, "dns.flags.rcode")]
    typo = next(p for p in resp_bad if wl.is_private(p["src"]))
    pub = next(p for p in resp_bad if not wl.is_private(p["src"]))
    missing = [p for p in cap.pkts if has(p, "dns.response_missing")]
    dead = missing[0]["dst"]
    dead_name = fv(missing[0], "dns.qry.name")
    within_names = {fv(typo, "dns.qry.name"), fv(pub, "dns.qry.name"), dead_name}
    return {"bad": {p["no"] for p in resp_bad}, "typo_name": fv(typo, "dns.qry.name"), "typo_frame": typo["no"],
            "pub_name": fv(pub, "dns.qry.name"), "pub_ip": pub["src"], "missing": {p["no"] for p in missing},
            "dead": dead, "within": nos(cap, lambda p: fv(p, "dns.qry.name") in within_names),
            "dns": nos(cap, lambda p: "dns" in p["protos"])}


TRUTH["ws-dns-filter"] = _t_dns
_D = "ws-dns-filter"
reg(_D, title="DNS failures: NXDOMAIN, timeout or wrong resolver?",
    ticket=("Apps on client-15 are throwing name-resolution errors. The capture contains three different kinds of DNS failure "
            "mixed in with healthy lookups: a name that does not exist, a resolver that never answers, and an internal name "
            "that was sent to the wrong resolver. Tell them apart: the symptom ('NXDOMAIN') is not the diagnosis."),
    findings=[
        slot_choice("typo_name", "Name that is NXDOMAIN because it does not exist (asked of the INTERNAL resolver)", names_of("dns.qry.name")),
        slot("typo_frame", "Frame number of that NXDOMAIN response (open it)", "int"),
        slot_choice("pub_name", "Internal name that failed only because it was sent to a PUBLIC resolver", names_of("dns.qry.name")),
        slot("pub_resolver", "The public resolver that answered NXDOMAIN", "ip"),
        slot("dead_resolver", "The resolver that never answered (retried queries, no response)", "ip"),
    ],
    tasks=[
        ("rcode", "Show only the failed responses (reply code not 'No error')",
         "dns.flags.rcode holds the reply code; 0 is success, 3 is 'No such name' (NXDOMAIN).",
         lambda s: covers(s, tr(s)["bad"], tr(s)["bad"], "the failed DNS responses")),
        ("silent", "Show the queries that never got a response, without unrelated lookups",
         "Wireshark 4.4+ marks them (dns.response_missing); otherwise pick the resolver address or the query name.",
         lambda s: covers(s, tr(s)["missing"], tr(s)["within"], "the unanswered queries")),
        ("names", "Record the typo'd name (and open its NXDOMAIN response) and the name sent to the wrong resolver",
         "Compare the SOURCE of each NXDOMAIN: the resolver the client is meant to use, or someone else?",
         lambda s: need(_ok(s, "typo_name", "typo_name", "typo name", kind="text"), _fr(s, "typo_frame", "typo_frame", "NXDOMAIN frame"),
                        _ok(s, "pub_name", "pub_name", "name sent to the wrong resolver", kind="text"))),
        ("conclude", "Name the public resolver and the resolver that never answers",
         "An unanswered query is not an NXDOMAIN: look at the destination address of the retried queries.",
         lambda s: need(wl.LABS.labs[_D]["tasks"][0][3](s), wl.LABS.labs[_D]["tasks"][1][3](s), wl.LABS.labs[_D]["tasks"][2][3](s),
                        _ok(s, "pub_resolver", "pub_ip", "public resolver", kind="text"),
                        _ok(s, "dead_resolver", "dead", "silent resolver", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["dns"], "DNS frames")])


# =================================================================================================== 5 ws-tls-handshake

def _t_tls(cap):
    sni_stream = {}
    for p in cap.pkts:
        n = fv(p, "tls.handshake.extensions_server_name")
        if n and fv(p, "tls.handshake.type") == 1:
            sni_stream.setdefault(n, fv(p, "tcp.stream"))
    alerts = {p["no"] for p in cap.pkts if has(p, "tls.alert_message")}
    cause = {}
    for name, sid in sni_stream.items():
        for p in cap.pkts:
            if fv(p, "tcp.stream") == sid and has(p, "tls.alert_message"):
                code = fv(p, "tls.alert_message.desc")
                cause[name] = {70: "version_mismatch", 40: "cipher_mismatch", 45: "cert_expired"}.get(code, "other")
    cert_pkt = next(p for p in cap.pkts if isinstance(p["fields"].get("tls.handshake.type"), list)
                    and 11 in p["fields"]["tls.handshake.type"])
    until = (cert_pkt["fields"]["x509af.utcTime"] or ["", ""])[1]
    billing_alert = next(p for p in cap.pkts if has(p, "tls.alert_message") and fv(p, "tcp.stream") == sni_stream["billing.corp.example"])
    return {"alerts": alerts, "cert": {cert_pkt["no"]}, "cert_frame": cert_pkt["no"], "cause": cause,
            "billing_code": fv(billing_alert, "tls.alert_message.desc"), "notafter": until,
            "exp_stream": fv(cert_pkt, "tcp.stream"), "tls": nos(cap, lambda p: "tls" in p["protos"])}


TRUTH["ws-tls-handshake"] = _t_tls
_T = "ws-tls-handshake"
_TLS_CAUSES = opts(("version_mismatch", "Client and server share no TLS protocol version"),
                   ("cipher_mismatch", "Client and server share no cipher suite"),
                   ("cert_expired", "The server certificate is outside its validity period"),
                   ("cert_untrusted_ca", "The certificate chains to a CA the client does not trust"),
                   ("sni_mismatch", "The certificate does not match the requested server name"),
                   ("tcp_blocked", "A firewall blocks the connection before TLS starts"))


def _cause(host):
    return lambda s: finding_ok(s, f"cause_{host}", tr(s)["cause"][f"{host}.corp.example"], f"cause for {host}", kind="text")


reg(_T, title="TLS handshake failures: version, cipher or certificate?",
    ticket=("Three internal sites fail to connect over HTTPS, each for a different reason, and the browser errors all look alike. "
            "The capture was taken in front of the server VLAN. Use the TLS alert messages and handshake contents to decide, "
            "per site, what actually failed. (Note: in TLS 1.3 the certificate is encrypted; these failing handshakes use TLS 1.2 or older.)"),
    findings=[
        slot_choice("cause_billing", "billing.corp.example failed because", _TLS_CAUSES),
        slot("alert_code_billing", "tls.alert_message.desc value of the alert in the billing handshake", "int"),
        slot_choice("cause_reports", "reports.corp.example failed because", _TLS_CAUSES),
        slot_choice("cause_portal", "portal.corp.example failed because", _TLS_CAUSES),
        slot("expired_stream", "tcp.stream index of the handshake that carried an expired certificate", "int"),
        slot("expired_notafter", "The certificate's notAfter date (YYYY-MM-DD; open the Certificate frame)", "text"),
    ],
    tasks=[
        ("alerts", "Show the TLS alert messages and nothing else",
         "tls.alert_message is present only on alert records.",
         lambda s: covers(s, tr(s)["alerts"], tr(s)["alerts"], "the TLS alerts")),
        ("cert", "Show the frame that carries the server's Certificate handshake message",
         "Handshake messages have a type number: tls.handshake.type == 11 is Certificate (1 is ClientHello, 2 ServerHello).",
         lambda s: covers(s, tr(s)["cert"], tr(s)["cert"], "the Certificate frame")),
        ("read", "Record the alert code in the billing handshake, the expired handshake's stream, and its notAfter date (open the Certificate frame)",
         "Alert descriptions are numbers: 40 handshake_failure, 45 certificate_expired, 70 protocol_version. The validity dates are in the packet details.",
         lambda s: need(_ok(s, "alert_code_billing", "billing_code", "billing alert code"),
                        _ok(s, "expired_stream", "exp_stream", "expired-certificate stream"),
                        finding_ok(s, "expired_notafter", tr(s)["notafter"], "notAfter date", kind="date"),
                        (wl.seen(s, tr(s)["cert_frame"]), "open the Certificate frame and read its validity period"))),
        ("conclude", "Give the root cause for each of the three sites",
         "Compare what the ClientHello offers (version, cipher suites) with who sent the alert and when.",
         lambda s: need(wl.LABS.labs[_T]["tasks"][0][3](s), wl.LABS.labs[_T]["tasks"][1][3](s), wl.LABS.labs[_T]["tasks"][2][3](s),
                        _cause("billing")(s), _cause("reports")(s), _cause("portal")(s))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["tls"], "TLS frames")])


# =================================================================================================== 6 ws-http-filter

def _t_http(cap):
    resp5 = [p for p in cap.pkts if has(p, "http.response") and (fv(p, "http.response.code") or 0) >= 500]
    first = min(resp5, key=lambda p: p["no"])
    sid = fv(first, "tcp.stream")
    req = [p for p in cap.pkts if has(p, "http.request") and fv(p, "tcp.stream") == sid and p["no"] < first["no"]][-1]
    code = wl.counts(fv(p, "http.response.code") for p in resp5).most_common(1)[0][0]
    payload = " ".join(seg["data"] for seg in cap.payloads.get(first["stream_id"], []))
    backend = re.search(r'"upstream":"([a-z\-]+)', payload).group(1)
    return {"resp5": {p["no"] for p in resp5}, "first": first["no"], "stream": sid, "uri": fv(req, "http.request.uri"),
            "dominant": code, "backend": backend, "http": nos(cap, lambda p: "http" in p["protos"])}


TRUTH["ws-http-filter"] = _t_http
_H = "ws-http-filter"
reg(_H, title="Trace HTTP 5xx errors to a broken backend",
    ticket=("Customers report checkout errors on shop.example (10.0.3.10). The capture has a few minutes of cleartext HTTP "
            "with plenty of harmless 404s and one 401 in it. Find the server errors that matter, follow the first failing "
            "conversation to read what the server said, and name the endpoint and the backend that is broken."),
    findings=[
        slot_choice("error_uri", "Request URI that triggers the server errors", names_of("http.request.uri")),
        slot("first_5xx_frame", "Frame number of the FIRST 5xx response (open it)", "int"),
        slot("error_stream", "tcp.stream index of that first failing conversation", "int"),
        slot("dominant_5xx", "The 5xx status code that occurs most often", "int"),
        slot_choice("failing_backend", "Upstream service named in the error body (read it with Follow TCP Stream)", opts(
            ("payments-svc", "payments-svc"), ("inventory-svc", "inventory-svc"), ("auth-svc", "auth-svc"),
            ("search-svc", "search-svc"), ("db-primary", "db-primary"))),
    ],
    tasks=[
        ("five", "Show the 5xx responses only (not the 4xx noise)",
         "http.response.code is numeric, so >= 500 works.",
         lambda s: covers(s, tr(s)["resp5"], tr(s)["resp5"], "the 5xx responses")),
        ("follow", "Follow the TCP stream of the first 5xx response",
         "Use the 'follow' link on a packet of that stream, or Analyze > Follow TCP Stream.",
         lambda s: (followed(s, tr(s)["stream"]), "follow the TCP stream that carries the first 5xx response")),
        ("record", "Record the failing URI, the first 5xx frame (open it), its stream and the dominant 5xx code",
         "Count the codes: one status is repeated more than the others.",
         lambda s: need(_ok(s, "error_uri", "uri", "error URI", kind="text"), _fr(s, "first_5xx_frame", "first", "first 5xx frame"),
                        _ok(s, "error_stream", "stream", "error stream"), _ok(s, "dominant_5xx", "dominant", "dominant 5xx code"))),
        ("conclude", "Name the broken upstream from the response body",
         "Follow Stream shows the reassembled response, including the body that the packet list hides.",
         lambda s: need(wl.LABS.labs[_H]["tasks"][0][3](s), wl.LABS.labs[_H]["tasks"][1][3](s), wl.LABS.labs[_H]["tasks"][2][3](s),
                        _ok(s, "failing_backend", "backend", "failing backend", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["http"], "HTTP frames")])


# =================================================================================================== 7 cleartext login

def _t_login(cap):
    resp302 = next(p for p in cap.pkts if fv(p, "http.response.code") == 302)
    sid = fv(resp302, "tcp.stream")
    post = next(p for p in cap.pkts if fv(p, "http.request.method") == "POST" and fv(p, "tcp.stream") == sid)
    body = " ".join(s["data"] for s in cap.payloads[resp302["stream_id"]])
    user = re.search(r"username=([^&\s]+)", body).group(1)
    fails = sum(1 for p in cap.pkts if fv(p, "http.response.code") == 401)
    posts = nos(cap, lambda p: fv(p, "http.request.method") == "POST")
    return {"stream": sid, "user": user, "fails": fails, "server": post["dst"], "posts": posts,
            "reqs": nos(cap, lambda p: has(p, "http.request")), "exposure": "cleartext_credentials"}


TRUTH["wireshark-follow-tcp-stream"] = _t_login
_L = "wireshark-follow-tcp-stream"
reg(_L, title="Follow a TCP stream: can logins be read on the wire?",
    ticket=("Security asks whether anyone's HR-portal credentials can be read from the wire. The portal listens on 8081. "
            "Find the login requests, follow the one that actually logged a user in, and report who, from which stream, "
            "how many logins failed, and what the exposure is."),
    findings=[
        slot("login_stream", "tcp.stream index of the SUCCESSFUL login (the one answered with a redirect)", "int"),
        slot("login_user", "Username in that login request", "text"),
        slot("failed_logins", "Number of failed logins (HTTP 401) in the capture", "int"),
        slot("server_ip", "Address of the portal server", "ip"),
        slot_choice("exposure", "What this capture shows", opts(
            ("cleartext_credentials", "Usernames and passwords cross the network in clear text: any on-path observer can read them"),
            ("tls_weak", "The login is protected by TLS but with a weak cipher"),
            ("hashed_only", "Only password hashes are sent"),
            ("none", "No credentials are exposed"))),
    ],
    tasks=[
        ("posts", "Show only the POST requests",
         "http.request.method is a string field: compare with a quoted value.",
         lambda s: covers(s, tr(s)["posts"], tr(s)["reqs"], "the POST requests")),
        ("follow", "Follow the TCP stream of the successful login",
         "The success is the response that is not 401: look at the status code.",
         lambda s: (followed(s, tr(s)["stream"]), "follow the TCP stream of the successful login")),
        ("who", "Record the successful stream, the user it logged in, and how many logins failed",
         "Follow Stream shows the POST body. http.response.code == 401 counts the failures.",
         lambda s: need(_ok(s, "login_stream", "stream", "login stream"), _ok(s, "login_user", "user", "username", kind="text"),
                        _ok(s, "failed_logins", "fails", "failed login count"))),
        ("conclude", "Report the server and what the exposure is",
         "If you can read a password in Follow Stream, so can anyone on the path.",
         lambda s: need(wl.LABS.labs[_L]["tasks"][0][3](s), wl.LABS.labs[_L]["tasks"][1][3](s), wl.LABS.labs[_L]["tasks"][2][3](s),
                        _ok(s, "server_ip", "server", "server address", kind="text"),
                        _ok(s, "exposure", "exposure", "exposure", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["reqs"], "HTTP requests")])


# =================================================================================================== 8 exfiltration

def _t_exfil(cap):
    convs = {}
    for p in cap.pkts:
        if "tcp" not in p["protos"]:
            continue
        sid = fv(p, "tcp.stream")
        c = convs.setdefault(sid, {"pkts": [], "first": p})
        c["pkts"].append(p)
    best, best_bytes = None, 0
    for sid, c in convs.items():
        f = c["first"]
        if wl.is_private(f["src"]) and not wl.is_private(f["dst"]):
            out = sum(p["length"] for p in c["pkts"] if p["src"] == f["src"])
            if out > best_bytes:
                best, best_bytes = sid, out
    f = convs[best]["first"]
    has_hello = any(fv(p, "tls.handshake.type") == 1 for p in convs[best]["pkts"])
    return {"stream": best, "host": f["src"], "dest": f["dst"], "bytes": best_bytes,
            "stream_nos": {p["no"] for p in convs[best]["pkts"]},
            "anomaly": "tls_normal" if has_hello else "no_tls_handshake"}


TRUTH["wireshark-isolate-conversation"] = _t_exfil
_E = "wireshark-isolate-conversation"
reg(_E, title="Find the data-exfiltration conversation",
    ticket=("The firewall flagged a spike in outbound traffic from the office uplink but not who or where. Use "
            "Statistics > Conversations to find the conversation that moved the most data OUT of the network (the biggest "
            "conversation overall is an inbound download and is not the answer), isolate it, and report what it is."),
    findings=[
        slot("exfil_host", "Internal host sending the data out", "ip"),
        slot("exfil_dest", "External address receiving it", "ip"),
        slot("exfil_stream", "tcp.stream index of that conversation", "int"),
        slot("exfil_bytes", "Bytes sent OUT by the internal host in that conversation (frame lengths; within 1%)", "int"),
        slot_choice("proto_anomaly", "What is odd about the protocol on that port", opts(
            ("no_tls_handshake", "It uses port 443 but there is no TLS handshake: it is not HTTPS"),
            ("tls_normal", "It is an ordinary TLS session"),
            ("dns_tunnel", "It is DNS tunnelling"),
            ("icmp_tunnel", "It is ICMP tunnelling"))),
    ],
    tasks=[
        ("conv", "Open Statistics > Conversations (TCP or IPv4) to look for the top outbound talker",
         "Conversations lists bytes in each direction (A to B, B to A).",
         lambda s: (stats_opened(s, "conversations", ("tcp", "ipv4")), "open Statistics > Conversations")),
        ("isolate", "Apply a display filter that shows exactly that conversation",
         "Use the stream index or the endpoint pair (ip.addr and tcp.port); the table can build the filter for you.",
         lambda s: isolates(s, tr(s)["stream_nos"], "the exfiltration conversation")),
        ("record", "Record the internal host, the external address, the stream and the outbound byte count",
         "Bytes A to B counts what the first-seen sender transmitted.",
         lambda s: need(_ok(s, "exfil_host", "host", "internal host", kind="text"), _ok(s, "exfil_dest", "dest", "external address", kind="text"),
                        _ok(s, "exfil_stream", "stream", "stream"), finding_ok(s, "exfil_bytes", tr(s)["bytes"], "outbound bytes", tol=0.01, kind="pct"))),
        ("conclude", "Say what is odd about the traffic",
         "Filter the same stream for tls and see what the first packets after the handshake look like.",
         lambda s: need(wl.LABS.labs[_E]["tasks"][0][3](s), wl.LABS.labs[_E]["tasks"][1][3](s), wl.LABS.labs[_E]["tasks"][2][3](s),
                        _ok(s, "proto_anomaly", "anomaly", "protocol anomaly", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["stream_nos"], "the exfiltration conversation")])


# =================================================================================================== 9 beaconing

def _t_beacon(cap):
    groups = {}
    for p in cap.pkts:
        if "tcp" in p["protos"] and "SYN" in p["tcp_flags"] and "ACK" not in p["tcp_flags"] and not wl.is_private(p["dst"]):
            groups.setdefault((p["src"], p["dst"]), []).append(p["time"])
    best = None
    for (src, dst), ts in groups.items():
        if len(ts) >= 8:
            gaps = [b - a for a, b in zip(ts, ts[1:])]
            if statistics.pstdev(gaps) < 3:
                best = (src, dst, ts, gaps)
    src, dst, ts, gaps = best
    return {"host": src, "c2": dst, "interval": round(statistics.mean(gaps)), "count": len(ts),
            "conv": nos(cap, lambda p: {p["src"], p["dst"]} == {src, dst})}


TRUTH["ws-beacon-iograph"] = _t_beacon
_B = "ws-beacon-iograph"
reg(_B, title="Find the beacon in the noise",
    ticket=("Threat intel says one workstation is calling home on a timer. Ten minutes of the office uplink are in the capture, "
            "along with a monitoring scraper that is also periodic but benign. Use Statistics > I/O Graph with a display filter "
            "to make the rhythm visible, then identify the host, the destination, the interval and how many times it fired."),
    findings=[
        slot("beacon_host", "Internal host making the periodic connections", "ip"),
        slot("c2_ip", "External address it contacts", "ip"),
        slot("interval_sec", "Interval between connections in seconds (+/- 2)", "int"),
        slot("beacon_count", "Number of beacon connections in the capture (count the SYNs)", "int"),
    ],
    tasks=[
        ("graph", "Plot only the suspect traffic in an I/O Graph (display filter for the host and destination, interval 10 s or finer)",
         "Statistics > I/O Graph: give the graph a display filter such as an ip.addr pair, and choose a small interval.",
         lambda s: io_isolates(s, tr(s)["conv"], "the suspect conversations", 10)),
        ("filter", "Apply a display filter that shows only that host/destination traffic",
         "Both addresses in one filter (ip.addr == a && ip.addr == b).",
         lambda s: isolates(s, tr(s)["conv"], "the suspect traffic")),
        ("who", "Record the beaconing host and the external address",
         "Periodic and external: the internal scraper polls an internal address.",
         lambda s: need(_ok(s, "beacon_host", "host", "beaconing host", kind="text"), _ok(s, "c2_ip", "c2", "external address", kind="text"))),
        ("conclude", "Record the interval and how many times it fired",
         "Plot with a 1 s interval and read the spacing of the bars; count tcp.flags.syn == 1 && tcp.flags.ack == 0 in your filtered view.",
         lambda s: need(wl.LABS.labs[_B]["tasks"][0][3](s), wl.LABS.labs[_B]["tasks"][1][3](s), wl.LABS.labs[_B]["tasks"][2][3](s),
                        _ok(s, "interval_sec", "interval", "interval", tol=2), _ok(s, "beacon_count", "count", "beacon count"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["conv"], "the suspect traffic")])


# =================================================================================================== 10 ARP spoof

def _t_arp(cap):
    dup = [p for p in cap.pkts if has(p, "arp.duplicate-address-detected")]
    first = min(dup, key=lambda p: p["no"])
    mac = fv(first, "arp.src.hw_mac")
    orig = _by(cap, fv(first, "arp.duplicate-address-frame"))
    atk_ip = next(fv(p, "arp.src.proto_ipv4") for p in cap.pkts
                  if fv(p, "arp.src.hw_mac") == mac and fv(p, "arp.src.proto_ipv4") != fv(first, "arp.src.proto_ipv4"))
    return {"dup": {p["no"] for p in dup}, "arp": nos(cap, lambda p: "arp" in p["protos"]), "ip": fv(first, "arp.src.proto_ipv4"),
            "mac": mac, "first": first["no"], "real_mac": fv(orig, "arp.src.hw_mac"), "victim": fv(first, "arp.dst.proto_ipv4"),
            "attacker_ip": atk_ip,
            "mac_traffic": nos(cap, lambda p: mac in (p.get("eth_src"), p.get("eth_dst")))}


TRUTH["ws-arp-spoof"] = _t_arp
_A = "ws-arp-spoof"
reg(_A, title="Catch the ARP spoofer",
    ticket=("Client-15 intermittently reaches the internet slowly and the security team suspects a man-in-the-middle on VLAN 10. "
            "Wireshark can flag one IP claimed by two MACs. Find the conflict, prove which MAC is the intruder by looking at "
            "who the genuine owner was, and find the intruder's real IP and the victim."),
    findings=[
        slot("spoofed_ip", "IP address claimed by two different MACs", "ip"),
        slot("attacker_mac", "MAC address of the intruder", "mac"),
        slot("first_dup_frame", "Frame number where Wireshark first flags the duplicate (open it)", "int"),
        slot("real_mac", "MAC address that owned the spoofed IP before the attack", "mac"),
        slot("victim_ip", "Host the forged ARP replies were sent to", "ip"),
        slot("attacker_ip", "The intruder's own IP address (seen earlier in the capture)", "ip"),
    ],
    tasks=[
        ("dup", "Show the frames Wireshark flags as a duplicate IP address",
         "There is an ARP expert-info field for it (arp.duplicate-address-detected).",
         lambda s: covers(s, tr(s)["dup"], tr(s)["arp"], "the duplicate-address ARP frames")),
        ("mac", "Show all traffic to or from the intruder's MAC (eth.addr)",
         "eth.addr matches either direction. Include its ordinary ARP and IP frames, nothing else.",
         lambda s: isolates(s, tr(s)["mac_traffic"], "the intruder's traffic")),
        ("claim", "Record the spoofed IP, the intruder's MAC and the first flagged frame (open it)",
         "Read the sender hardware address of a flagged reply.",
         lambda s: need(_ok(s, "spoofed_ip", "ip", "spoofed IP", kind="text"), _ok(s, "attacker_mac", "mac", "intruder MAC", kind="text"),
                        _fr(s, "first_dup_frame", "first", "first duplicate frame"))),
        ("conclude", "Record the genuine owner's MAC, the victim and the intruder's real IP",
         "The first ARP reply for that IP shows the genuine MAC; the intruder asked for the gateway itself earlier.",
         lambda s: need(wl.LABS.labs[_A]["tasks"][0][3](s), wl.LABS.labs[_A]["tasks"][1][3](s), wl.LABS.labs[_A]["tasks"][2][3](s),
                        _ok(s, "real_mac", "real_mac", "genuine MAC", kind="text"), _ok(s, "victim_ip", "victim", "victim", kind="text"),
                        _ok(s, "attacker_ip", "attacker_ip", "intruder IP", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["arp"], "ARP frames")])


# =================================================================================================== 11 DHCP

MAC = {"A": "00:50:56:12:34:01", "B": "00:50:56:12:34:02", "D": "00:50:56:12:34:04"}


def _classify(cap, mac):
    ps = [p for p in cap.pkts if fv(p, "dhcp.hw.mac_addr") == mac]
    types = [fv(p, "dhcp.option.dhcp") for p in ps]
    offers = {fv(p, "dhcp.option.dhcp_server_id") for p in ps if fv(p, "dhcp.option.dhcp") == 2}
    if 6 in types:
        return "nak_wrong_subnet"
    if len(offers) > 1:
        return "rogue_server"
    if 2 not in types:
        return "no_server_reply"
    return "healthy_lease"


def _t_dhcp(cap):
    offers = {}
    for p in cap.pkts:
        if fv(p, "dhcp.option.dhcp") == 2:
            offers.setdefault(fv(p, "dhcp.hw.mac_addr"), []).append(fv(p, "dhcp.option.dhcp_server_id"))
    rogue = next(sid for mac, l in offers.items() if len(l) > 1 for sid in l if sid != "10.0.0.2")
    nak = min(p["no"] for p in cap.pkts if fv(p, "dhcp.option.dhcp") == 6)
    return {"cause_A": _classify(cap, MAC["A"]), "cause_B": _classify(cap, MAC["B"]), "cause_D": _classify(cap, MAC["D"]),
            "rogue": rogue, "nak": nak, "naks": nos(cap, lambda p: fv(p, "dhcp.option.dhcp") == 6),
            "dhcp": nos(cap, lambda p: "dhcp" in p["protos"]),
            "client_a": nos(cap, lambda p: fv(p, "dhcp.hw.mac_addr") == MAC["A"])}


TRUTH["ws-dhcp-failure"] = _t_dhcp
_P = "ws-dhcp-failure"
_DHCP_CAUSES = opts(("no_server_reply", "No DHCP server answered the Discovers (scope exhausted, relay/helper missing, or server down)"),
                    ("nak_wrong_subnet", "The server NAKed a lease request for an address that does not belong on this network"),
                    ("rogue_server", "A second, unauthorised DHCP server answered and the client accepted its lease"),
                    ("healthy_lease", "The exchange completed normally"))
reg(_P, title="Diagnose DHCP failures",
    ticket=("Four machines on VLAN 10 report DHCP problems: one never gets an address, one gets a rejection, and one ended up on "
            "a strange subnet. Reconstruct each client's exchange (identify clients by MAC, not by IP: they have none yet) and decide "
            "what went wrong for each, including whether an unauthorised server is answering."),
    findings=[
        slot_choice("cause_A", "Client 00:50:56:12:34:01", _DHCP_CAUSES),
        slot_choice("cause_B", "Client 00:50:56:12:34:02 (first attempt)", _DHCP_CAUSES),
        slot("nak_frame", "Frame number of the DHCP NAK (open it)", "int"),
        slot_choice("cause_D", "Client 00:50:56:12:34:04", _DHCP_CAUSES),
        slot("rogue_ip", "Address of the unauthorised DHCP server", "ip"),
    ],
    tasks=[
        ("clientA", "Show exactly client 00:50:56:12:34:01's DHCP traffic",
         "dhcp.hw.mac_addr is the client hardware address, present in requests and replies.",
         lambda s: isolates(s, tr(s)["client_a"], "that client's DHCP exchange")),
        ("nak", "Show the DHCP NAK",
         "DHCP message types: 1 Discover, 2 Offer, 3 Request, 5 ACK, 6 NAK (dhcp.option.dhcp).",
         lambda s: covers(s, tr(s)["naks"], tr(s)["dhcp"], "the DHCP NAK")),
        ("ab", "Record the cause for clients A and B and the NAK frame (open it)",
         "A client that keeps broadcasting Discover with no Offer is talking to nobody. A NAK is an answer: why was the request refused?",
         lambda s: need(_ok(s, "cause_A", "cause_A", "cause for A", kind="text"), _ok(s, "cause_B", "cause_B", "cause for B", kind="text"),
                        _fr(s, "nak_frame", "nak", "NAK frame"))),
        ("conclude", "Diagnose client D and name the unauthorised server",
         "Count the distinct DHCP Server Identifiers that sent Offers to D.",
         lambda s: need(wl.LABS.labs[_P]["tasks"][0][3](s), wl.LABS.labs[_P]["tasks"][1][3](s), wl.LABS.labs[_P]["tasks"][2][3](s),
                        _ok(s, "cause_D", "cause_D", "cause for D", kind="text"), _ok(s, "rogue_ip", "rogue", "rogue server", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["dhcp"], "DHCP frames")])


# =================================================================================================== 12 malformed

def _t_mal(cap):
    mal = [p for p in cap.pkts if has(p, "_ws.malformed")]
    trunc = [p for p in cap.pkts if p["cap_len"] < p["length"]]
    return {"mal": {p["no"] for p in mal}, "mal_frame": mal[0]["no"], "mal_src": mal[0]["src"],
            "trunc": {p["no"] for p in trunc}, "snaplen": max(p["cap_len"] for p in trunc), "trunc_count": len(trunc),
            "cause": "sender_bug", "all": {p["no"] for p in cap.pkts}}


TRUTH["ws-malformed-packet"] = _t_mal
_M = "ws-malformed-packet"
reg(_M, title="Locate malformed packets",
    ticket=("An IDS says 'malformed DNS' and the capture shows Wireshark complaining about frames. Not every oddity is the sender's "
            "fault: this capture was taken with a small snap length. Find the one frame that is genuinely malformed, find out how "
            "the capture itself distorts the others, and say whose bug it is."),
    findings=[
        slot("malformed_frame", "Frame number of the genuinely malformed packet (open it)", "int"),
        slot("malformed_src", "Host that sent it", "ip"),
        slot("snaplen", "The capture's snap length in bytes (largest captured length, frame.cap_len)", "int"),
        slot("truncated_count", "How many frames were cut short by the capture (frame.cap_len < frame.len)", "int"),
        slot_choice("malformed_cause", "Cause of the malformed packet", opts(
            ("sender_bug", "The sender produced a bad message: the frame is whole in the capture but its content is inconsistent"),
            ("snaplen", "The capture's snap length truncated it"),
            ("wrong_decode_as", "A Decode As rule forced the wrong dissector"),
            ("checksum_offload", "NIC checksum offload artefact"))),
    ],
    tasks=[
        ("mal", "Show only the malformed packet",
         "Wireshark marks dissector exceptions with a protocol-like field: _ws.malformed.",
         lambda s: covers(s, tr(s)["mal"], tr(s)["mal"], "the malformed frame")),
        ("trunc", "Show only the frames the capture truncated",
         "Compare the captured length with the length on the wire: frame.cap_len against frame.len.",
         lambda s: covers(s, tr(s)["trunc"], tr(s)["trunc"], "the truncated frames")),
        ("find", "Record the malformed frame (open it), its sender and the snap length",
         "The snap length is the largest frame.cap_len in the file.",
         lambda s: need(_fr(s, "malformed_frame", "mal_frame", "malformed frame"), _ok(s, "malformed_src", "mal_src", "sender", kind="text"),
                        _ok(s, "snaplen", "snaplen", "snap length"))),
        ("conclude", "Count the truncated frames and give the cause of the malformed one",
         "A frame whose captured length equals its wire length was not truncated by the capture.",
         lambda s: need(wl.LABS.labs[_M]["tasks"][0][3](s), wl.LABS.labs[_M]["tasks"][1][3](s), wl.LABS.labs[_M]["tasks"][2][3](s),
                        _ok(s, "truncated_count", "trunc_count", "truncated frame count"),
                        _ok(s, "malformed_cause", "cause", "cause", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, tr(s)["all"], "frames")])


# =================================================================================================== 13 HTTP latency

def _t_lat(cap):
    resp = [p for p in cap.pkts if fv(p, "http.time") is not None]
    slow = max(resp, key=lambda p: fv(p, "http.time"))
    sid = fv(slow, "tcp.stream")
    req = [p for p in cap.pkts if has(p, "http.request") and fv(p, "tcp.stream") == sid][-1]
    retx = next(p for p in cap.pkts if has(p, "tcp.analysis.retransmission"))
    retx_req = [p for p in cap.pkts if has(p, "http.request") and fv(p, "tcp.stream") == fv(retx, "tcp.stream")][-1]
    return {"slow_resp": {p["no"] for p in resp if fv(p, "http.time") > 1}, "stream_nos": stream_nos(cap, sid),
            "uri": fv(req, "http.request.uri"), "ms": round(fv(slow, "http.time") * 1000),
            "retx_uri": fv(retx_req, "http.request.uri"), "cause": "server_processing"}


TRUTH["wireshark-find-http-traffic"] = _t_lat
_W = "wireshark-find-http-traffic"
reg(_W, title="Find the slow HTTP request: server or network?",
    ticket=("Users say the intranet is slow. In this capture two requests took over a second, for different reasons: one because the "
            "network lost the request, one because a server was working. Use http.time to find the slow responses, work out which "
            "delay is the server's and which is the network's, and quantify the worst one."),
    findings=[
        slot_choice("slowest_uri", "Request URI with the longest wait for its response", names_of("http.request.uri")),
        slot("slow_ms", "That wait in milliseconds (http.time; within 60 ms)", "int"),
        slot_choice("slow_cause", "Why that request was slow", opts(
            ("server_processing", "The server took that long to produce the response: its TCP stack acknowledged the request at once"),
            ("network_loss", "The network lost a packet and TCP had to retransmit"),
            ("dns_delay", "Name resolution was slow"),
            ("handshake_delay", "The TCP handshake was delayed"))),
        slot_choice("retx_uri", "Request that was delayed by a retransmission instead", names_of("http.request.uri")),
    ],
    tasks=[
        ("slow", "Show only the HTTP responses that took longer than one second",
         "http.time is the time since the request, a numeric field.",
         lambda s: covers(s, tr(s)["slow_resp"], tr(s)["slow_resp"], "the slow responses")),
        ("stream", "Isolate the slowest request's conversation",
         "Use tcp.stream, or the server address and port.",
         lambda s: isolates(s, tr(s)["stream_nos"], "the slowest conversation")),
        ("measure", "Record the slowest URI and its wait in milliseconds",
         "Wait = http.time of the response.",
         lambda s: need(_ok(s, "slowest_uri", "uri", "slowest URI", kind="text"), _ok(s, "slow_ms", "ms", "wait", tol=60))),
        ("conclude", "Say why it was slow and which other request was delayed by the network",
         "Look at when the server ACKed the request, and for retransmission flags near the other slow request.",
         lambda s: need(wl.LABS.labs[_W]["tasks"][0][3](s), wl.LABS.labs[_W]["tasks"][1][3](s), wl.LABS.labs[_W]["tasks"][2][3](s),
                        _ok(s, "slow_cause", "cause", "cause", kind="text"), _ok(s, "retx_uri", "retx_uri", "retransmission-delayed URI", kind="text"))),
    ],
    constraints=[lambda s: _kept(s, nos(_cap(s), lambda p: "http" in p["protos"]), "HTTP frames")])


# =================================================================================================== 14 capture filter

def _t_cf(cap):
    api = nos(cap, lambda p: 8080 in (p.get("src_port"), p.get("dst_port")))
    ssh = nos(cap, lambda p: 22 in (p.get("src_port"), p.get("dst_port")))
    err = next(p for p in cap.pkts if (fv(p, "http.response.code") or 0) >= 500)
    sid = fv(err, "tcp.stream")
    req = [p for p in cap.pkts if has(p, "http.request") and fv(p, "tcp.stream") == sid][-1]
    return {"api": api, "ssh": ssh, "code": fv(err, "http.response.code"), "uri": fv(req, "http.request.uri"),
            "stream": sid, "stream_nos": stream_nos(cap, sid), "msg": "db_pool_exhausted"}


TRUTH["wireshark-fix-wrong-capture-filter"] = _t_cf
_C = "wireshark-fix-wrong-capture-filter"


def _cf_ok(s):
    cf = s.get("capture_filter", "").strip()
    if not cf:
        return False, "an empty capture filter records everything, including traffic you must not keep; write a filter for the API"
    miss = tr(s)["api"] - captured_nos(s)
    if miss:
        return False, f"the capture filter '{cf}' still drops {len(miss)} frames of the failing API conversation"
    return True, ""


reg(_C, title="Fix the wrong capture filter, then read the failing request",
    ticket=("The orders API on 10.0.0.80:8080 returns errors but the capture someone left running only has DNS: its capture filter "
            "is 'udp port 53'. Fix the CAPTURE filter so the API conversation is recorded (and keep your own SSH session to the jump "
            "host out of the file), then read the failing request to report what the API actually returned and why."),
    initial_capture_filter="udp port 53",
    findings=[
        slot("status_code", "HTTP status the API returned for the failing request", "int"),
        slot_choice("error_endpoint", "Endpoint that failed", names_of("http.request.uri")),
        slot("failing_stream", "tcp.stream index of the failing conversation", "int"),
        slot_choice("error_message", "Cause stated in the error body (read it with Follow TCP Stream)", opts(
            ("db_pool_exhausted", "The database connection pool is exhausted"),
            ("token_expired", "The authentication token expired"),
            ("upstream_timeout", "An upstream service timed out"),
            ("disk_full", "The disk is full"))),
    ],
    tasks=[
        ("capfix", "Set a capture filter that records the whole API conversation on port 8080",
         "BPF syntax, not display-filter syntax: for example 'tcp port 8080' or 'host 10.0.0.80'.",
         _cf_ok),
        ("isolate", "Apply a display filter that isolates the failing request's stream",
         "tcp.stream == N where N is the stream with the 5xx response.",
         lambda s: isolates(s, tr(s)["stream_nos"], "the failing conversation")),
        ("follow", "Follow that TCP stream and read the response",
         "Use the 'follow' link on one of its packets.",
         lambda s: (followed(s, tr(s)["stream"]), "follow the failing stream")),
        ("conclude", "Record what the API returned and why",
         "The response body names the cause.",
         lambda s: need(wl.LABS.labs[_C]["tasks"][0][3](s), wl.LABS.labs[_C]["tasks"][1][3](s), wl.LABS.labs[_C]["tasks"][2][3](s),
                        _ok(s, "status_code", "code", "status code"), _ok(s, "error_endpoint", "uri", "endpoint", kind="text"),
                        _ok(s, "failing_stream", "stream", "stream"), _ok(s, "error_message", "msg", "error cause", kind="text"))),
    ],
    constraints=[lambda s: (not (tr(s)["ssh"] & captured_nos(s)),
                            "your capture filter records your own SSH session (port 22); exclude it from the file")])

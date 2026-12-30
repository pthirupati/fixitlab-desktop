"""Graded packet-analysis labs composed from independent anomalies (see `practice_combo`).

Each fault adds its own conversation (own server address) to one shared capture on top of ordinary background traffic.
A task needs both pieces of evidence: a display filter the learner applied that isolates exactly those frames, and the
correct value recorded in the Findings panel. Every expected value is a property of the scripted traffic.
"""

from __future__ import annotations

from . import practice_combo as pc
from . import wireshark_dfilter as dfl
from . import wireshark_labs as wl
from .wireshark_captures import Cap, Capture
from .wireshark_scenarios import dns_ok, https_ok, ntp, ssh_session

RESOLVER = "10.0.0.53"
POOL: dict[str, pc.Fault] = {}
EMIT: dict[str, object] = {}
SLOT: dict[str, tuple] = {}       # key -> (finding id, label, type, value)
FILTER: dict[str, str] = {}

try:
    from .practice_ws_map import MAP
except ImportError:  # not generated yet
    MAP = {}


def capture(slug: str) -> Capture:
    cap = Cap()
    cap.point = "SPAN port of the core switch: every VLAN is mirrored to the analyser"
    cap.hosts = {RESOLVER: "resolver"}
    dns_ok(cap, 0.11, "10.0.0.90", 53900, "intranet.corp.example", "10.0.90.10", 0x1100)
    https_ok(cap, 0.6, "10.0.0.90", 50900, "10.0.90.10", "intranet.corp.example")
    for k in range(3):
        ntp(cap, 0.9 + 4 * k, "10.0.0.91")
    ssh_session(cap, 2.0, "10.0.0.92", 50920, "10.0.90.11", n=2)
    https_ok(cap, 7.5, "10.0.0.93", 50930, "10.0.90.12", "wiki.corp.example", n_app=2)
    for key in MAP[slug]:
        EMIT[key](cap)
    return cap.finish(slug)


def _values(pkt: dict, expr: str) -> bool:
    return dfl.matches(pkt, expr)


def target(cap: Capture, key: str) -> set:
    return {p["no"] for p in cap.pkts if dfl.matches(p, FILTER[key])}


def F(key, short, symptom, task, look, cause, diag, flt, label, ftype, value, why, topics, emit):
    EMIT[key], FILTER[key], SLOT[key] = emit, flt, (key, label, ftype, value)

    def pred(state, key=key, value=value, ftype=ftype, label=label):
        cap = wl.capture_for(state["lab_slug"])
        ok, why_ = wl.isolates(state, target(cap, key), "the frames that show this problem")
        if not ok:
            return ok, why_
        return wl.finding_ok(state, key, value, label, kind="int" if ftype == "int" else "str")

    fix = [("set_display_filter", {"filter": flt}), ("record_finding", {"id": key, "value": value})]
    POOL[key] = pc.Fault(key=key, short=short, symptom=symptom, task=task, look=look, cause=cause, diag=diag, fix=fix,
                         solution=f"Apply the display filter `{flt}` and record '{label}' = {value}.", why=why, seed=lambda s: None,
                         pred=pred, topics=topics)


def _srv(cap: Cap, n: int, name: str) -> str:
    ip = f"10.0.{n}.10"
    cap.hosts[ip] = name
    return ip


def _get(c, t, uri, host, status=200):
    c.http(t, "GET", uri, host, status, body="x" * 200, rt=0.03)


def _close(c, t):
    c.fin(t, "c")
    c.fin(t + 0.002, "s")
    c.ack(t + 0.0025, "c")


# -- TCP --------------------------------------------------------------------------------------------------------------------

def _e_retx(cap):
    s = _srv(cap, 1, "backup-srv")
    c = cap.conn("10.0.0.21", 50001, s, 8000)
    c.hs(1.0, 0.02)
    c.data(1.1, "c", 700)
    c.ack(1.12, "s")
    c.data(1.2, "s", 900)
    for t in (1.4, 1.8, 2.6):
        c.data(t, "s", 900, seq=1)
    c.ack(2.62, "c", ack=901)
    _close(c, 2.7)


F("tcp-rto", "a transfer that keeps retransmitting", "Downloads from backup-srv (10.0.1.10) stall for seconds.",
  "Isolate the retransmitted segments from 10.0.1.10 and record how many there are",
  "TCP analysis flags retransmissions. Narrow the view to 10.0.1.10.",
  "The same segment is sent again and again with a doubling delay: the retransmission timer is firing.",
  "tcp.analysis.retransmission", "tcp.analysis.retransmission && ip.addr == 10.0.1.10",
  "Number of retransmitted segments from 10.0.1.10", "int", 3,
  "Timer-driven retransmissions with doubling gaps mean segments or their ACKs are being lost with nothing later to reveal it.",
  ("retransmits", "tcp", "latency"), _e_retx)


def _e_dup(cap):
    s = _srv(cap, 2, "media-srv")
    c = cap.conn("10.0.0.22", 50002, s, 8000)
    c.hs(3.0, 0.02)
    first = c.data(3.1, "s", 1000)
    lost = c.data(3.101, "s", 1000)
    for i in range(4):
        c.data(3.102 + i * 0.001, "s", 1000)
    c.ack(3.13, "c", ack=first + 1000)
    for i in range(4):
        c.ack(3.131 + i * 0.001, "c", ack=lost)
    c.data(3.137, "s", 1000, seq=lost)
    c.ack(3.17, "c", ack=c.nxt["s"])
    _close(c, 3.3)


F("tcp-dupack", "a receiver sending duplicate acknowledgements", "Video served by media-srv (10.0.2.10) freezes now and then.",
  "Isolate the duplicate ACKs of that transfer and record which host sends them",
  "Look for duplicate ACKs in the conversation with 10.0.2.10 and read the source column.",
  "A segment from the server was lost, so the receiver keeps asking for it.",
  "tcp.analysis.duplicate_ack", "tcp.analysis.duplicate_ack && ip.addr == 10.0.2.10",
  "Address of the host that sends the duplicate ACKs", "ip", "10.0.0.22",
  "Duplicate ACKs come from the side that is missing data; three of them trigger a fast retransmit.",
  ("retransmits", "tcp", "filters"), _e_dup)


def _e_zero(cap):
    s = _srv(cap, 3, "nas-03")
    c = cap.conn("10.0.0.23", 50003, s, 9000)
    c.hs(4.0, 0.01)
    c.data(4.05, "c", 1400)
    c.data(4.051, "c", 1400)
    c.ack(4.06, "s", win=0)
    c.ack(4.5, "s", win=0)
    c.ack(7.2, "s", win=65535)
    c.data(7.21, "c", 1400)
    c.ack(7.23, "s")
    _close(c, 7.4)


F("tcp-zerowin", "a receiver that advertises a zero window", "Uploads to nas-03 (10.0.3.10) pause for seconds with no packet loss.",
  "Isolate the zero-window frames of that upload and record which host is not reading its data",
  "A sender must stop when the receive window is zero. Expert analysis flags it.",
  "The application on the receiving side stopped reading, so its buffer filled up.",
  "tcp.analysis.zero_window", "tcp.analysis.zero_window && ip.addr == 10.0.3.10",
  "Address of the host advertising the zero window", "ip", "10.0.3.10",
  "A zero window is flow control from the receiver, not a network fault.",
  ("latency", "tcp", "observability"), _e_zero)


def _e_refused(cap):
    s = _srv(cap, 4, "app-04")
    for k, t in enumerate((5.0, 6.0, 7.0)):
        c = cap.conn("10.0.0.24", 50040 + k, s, 8443)
        c.syn(t)
        c.cap.tcp(t + 0.002, s, 8443, "10.0.0.24", 50040 + k, "RST, ACK", 0, 1, 0, 0)


F("tcp-refused", "connections refused by a server", "A client of app-04 (10.0.4.10) reports 'connection refused'.",
  "Isolate the resets from 10.0.4.10 and record the TCP port that refuses connections",
  "A refused connection is a SYN answered by a reset. Filter on the reset flag.",
  "Nothing is listening on the port the client uses.",
  "tcp.flags.reset == 1", "tcp.flags.reset == 1 && ip.src == 10.0.4.10",
  "TCP port that refuses the connection", "int", 8443,
  "A RST in reply to a SYN proves the host is reachable but the service is not listening.",
  ("tcp", "troubleshoot", "build"), _e_refused)


def _e_syn(cap):
    s = _srv(cap, 5, "erp-db")
    c = cap.conn("10.0.0.25", 50005, s, 5432)
    for t in (2.2, 3.2, 5.2, 9.2):
        c.syn(t)


F("tcp-nosyn", "connection attempts that are never answered", "The reporting job cannot connect to its database and times out.",
  "Isolate the unanswered connection attempts and record the address of the server that never replies",
  "Look for repeated SYN packets with no SYN-ACK. Statistics > Conversations helps.",
  "The SYNs are silently dropped: a filter or a dead host, not a closed port.",
  "tcp.flags.syn == 1 && tcp.flags.ack == 0", "tcp.flags.syn == 1 && ip.dst == 10.0.5.10",
  "Address of the server that never answers", "ip", "10.0.5.10",
  "Silence (retransmitted SYNs) points at a drop, while a refusal would come back as a reset.",
  ("tcp", "troubleshoot", "backup"), _e_syn)


def _e_rstmid(cap):
    s = _srv(cap, 6, "export-srv")
    c = cap.conn("10.0.0.26", 50006, s, 8000)
    c.hs(8.0, 0.02)
    c.data(8.1, "c", 200)
    c.data(8.15, "s", 1400)
    c.data(8.152, "s", 1400)
    c.ack(8.18, "c")
    c.rst(8.9, "s")


F("tcp-rstmid", "a download cut off by a reset", "Exports from export-srv (10.0.6.10) end half-finished.",
  "Isolate the reset that kills the export and record which host sent it",
  "Follow the export conversation to its last frame.",
  "The server aborted an established connection with a reset in the middle of the transfer.",
  "tcp.flags.reset == 1", "tcp.flags.reset == 1 && ip.addr == 10.0.6.10",
  "Address of the host that sent the reset", "ip", "10.0.6.10",
  "A reset in an established stream is an abort by one end (or a device speaking for it), not packet loss.",
  ("export", "tcp", "capture"), _e_rstmid)

# -- DNS --------------------------------------------------------------------------------------------------------------------


def _e_nx(cap):
    for k, t in enumerate((1.3, 4.3, 8.3)):
        cap.dns_query(t, "10.0.0.27", 53700 + k, RESOLVER, "licence.crop.example", 0x2700 + k)
        cap.dns_response(t + 0.01, RESOLVER, "10.0.0.27", 53700 + k, "licence.crop.example", 0x2700 + k, 3)


F("dns-nxdomain", "lookups for a name that does not exist", "A licensing agent on 10.0.0.27 cannot find its server.",
  "Isolate the 'no such name' answers and record the name the client is asking for",
  "DNS response codes are filterable; 3 means the name does not exist.",
  "The client is configured with a misspelled host name.",
  "dns.flags.rcode == 3", 'dns.flags.rcode == 3 && dns.qry.name == "licence.crop.example"',
  "Name that does not resolve", "str", "licence.crop.example",
  "NXDOMAIN is an authoritative 'there is no such name', so check the spelling the client uses.",
  ("dns", "filters"), _e_nx)


def _e_dead(cap):
    dead = "10.0.8.53"
    cap.hosts[dead] = "old-resolver"
    for k, t in enumerate((1.7, 6.7, 11.7)):
        cap.dns_query(t, "10.0.0.28", 53800 + k, dead, "files.corp.example", 0x2800 + k)


F("dns-noreply", "DNS queries nobody answers", "Workstation 10.0.0.28 takes ages to open file shares by name.",
  "Isolate the queries that get no answer and record which DNS server they are sent to",
  "Wireshark marks queries without a response.",
  "The workstation still uses a resolver that has been decommissioned.",
  "dns.response_missing", "dns.response_missing && ip.dst == 10.0.8.53",
  "DNS server that never answers", "ip", "10.0.8.53",
  "Every lookup waits for the dead resolver to time out before the next one is tried.",
  ("dns", "latency", "observability"), _e_dead)


def _e_servfail(cap):
    for k, t in enumerate((2.4, 9.4)):
        cap.dns_query(t, "10.0.0.29", 53850 + k, RESOLVER, "vpn.partner.example", 0x2900 + k)
        cap.dns_response(t + 2.0, RESOLVER, "10.0.0.29", 53850 + k, "vpn.partner.example", 0x2900 + k, 2)


F("dns-servfail", "a name the resolver fails on", "The partner VPN client on 10.0.0.29 reports a name resolution failure.",
  "Isolate the failed answers and record the name the resolver cannot resolve",
  "Response code 2 is 'server failure'.",
  "The resolver itself fails to resolve the partner's zone, after a long delay.",
  "dns.flags.rcode == 2", "dns.flags.rcode == 2",
  "Name that gets a server failure", "str", "vpn.partner.example",
  "SERVFAIL means the resolver could not get an answer, which is different from the name not existing.",
  ("dns", "troubleshoot", "production"), _e_servfail)


def _e_tunnel(cap):
    for k in range(8):
        name = f"{'9f3a7c1e5b2d8046' if k % 2 else 'c4d2e8a1f07b3395'}{k}.t.badcdn.example"
        cap.dns_query(3.3 + k * 0.6, "10.0.0.30", 53600 + k, RESOLVER, name, 0x3000 + k)
        cap.dns_response(3.31 + k * 0.6, RESOLVER, "10.0.0.30", 53600 + k, name, 0x3000 + k, 0, ["203.0.113.66"])


F("dns-tunnel", "data leaving inside DNS queries", "Security flags unusual DNS volume from 10.0.0.30.",
  "Isolate the suspicious lookups and record the registered domain that receives them",
  "Compare the query names from 10.0.0.30: long random-looking labels under one domain.",
  "The host encodes data in subdomain labels of one domain: DNS tunnelling.",
  "dns && ip.addr == 10.0.0.30", 'dns.qry.name contains "badcdn.example"',
  "Domain that receives the encoded queries", "str", "badcdn.example",
  "DNS is often allowed out unfiltered, so it is abused to carry data.",
  ("dns", "security", "export"), _e_tunnel)

# -- HTTP and TLS -------------------------------------------------------------------------------------------------------------


def _e_5xx(cap):
    s = _srv(cap, 9, "shop-api")
    c = cap.conn("10.0.0.31", 50009, s, 80)
    c.hs(2.6, 0.002)
    _get(c, 2.7, "/api/catalog", "api.shop.example")
    for t in (3.7, 6.7, 9.7):
        _get(c, t, "/api/pay", "api.shop.example", 503)
    _close(c, 10.5)


F("http-5xx", "an endpoint returning server errors", "Customers cannot pay; the shop API is 10.0.9.10.",
  "Isolate the server errors from 10.0.9.10 and record the failing request path",
  "Filter on the HTTP status code range.",
  "One endpoint answers 503 while the rest of the site works.",
  "http.response.code >= 500", "http.response.code >= 500 && ip.addr == 10.0.9.10",
  "Request path that fails", "str", "/api/pay",
  "A 5xx status is the server's own failure; the request before it in the stream names the endpoint.",
  ("http", "production", "troubleshoot"), _e_5xx)


def _e_brute(cap):
    s = _srv(cap, 10, "admin-ui")
    c = cap.conn("10.0.0.66", 50010, s, 80)
    c.hs(5.3, 0.002)
    for k in range(9):
        _get(c, 5.4 + k * 0.2, "/admin", "admin.corp.example", 401)
    _close(c, 7.6)


F("http-brute", "someone guessing passwords against a web page", "The admin page on 10.0.10.10 logs many failed logins.",
  "Isolate the rejected requests and record the address that is guessing",
  "Status 401 marks each rejected attempt.",
  "One client hammers the admin page with rejected logins.",
  "http.response.code == 401", "http.response.code == 401 && ip.addr == 10.0.10.10",
  "Address guessing passwords", "ip", "10.0.0.66",
  "A burst of 401 responses to one client is the signature of password guessing.",
  ("http", "security", "filters"), _e_brute)


def _e_slow(cap):
    s = _srv(cap, 11, "report-web")
    c = cap.conn("10.0.0.32", 50011, s, 80)
    c.hs(1.9, 0.002)
    _get(c, 2.0, "/home", "reports.corp.example")
    c.http(3.0, "GET", "/reports/yearly", "reports.corp.example", 200, body="y" * 500, rt=4.2)
    _get(c, 8.0, "/help", "reports.corp.example")
    _close(c, 8.5)


F("http-slow", "one page that takes seconds to answer", "Users of 10.0.11.10 say 'the site is slow'.",
  "Isolate the slow response and record the request path that is slow",
  "Wireshark measures the time from each request to its response (http.time).",
  "Only one request is slow; the network and the other pages are fine.",
  "http.time > 1", "http.time > 1 && ip.addr == 10.0.11.10",
  "Request path with the slow response", "str", "/reports/yearly",
  "http.time separates a slow application from a slow network.",
  ("latency", "http", "observability"), _e_slow)


def _e_clear(cap):
    s = _srv(cap, 12, "timesheet")
    c = cap.conn("10.0.0.33", 50012, s, 80)
    c.hs(6.2, 0.002)
    c.http(6.3, "POST", "/login", "time.corp.example", 302, req_body="username=r.sato&password=Lab-Only-Example1", rt=0.05,
           reason="Found", body="")
    _close(c, 6.8)


F("http-cleartext", "a password sent without encryption", "Audit asks whether the timesheet system on 10.0.12.10 protects logins.",
  "Isolate the login request and record the user name that travelled in clear text",
  "Find the POST to 10.0.12.10 and follow its stream.",
  "The login form is submitted over plain HTTP.",
  'http.request.method == "POST"', 'http.request.method == "POST" && ip.addr == 10.0.12.10',
  "User name visible in the capture", "str", "r.sato",
  "Anyone on the path can read credentials sent over HTTP.",
  ("http", "security", "export", "follow"), _e_clear)


def _alert(cap, n, host, port, t, version, code):
    s = _srv(cap, n, host.split(".")[0])
    c = cap.conn(f"10.0.0.{20 + n}", port, s, 443)
    c.hs(t, 0.01)
    c.tls(t + 0.02, "c", 517, f"Client Hello (SNI={host})", version=version,
          fields={"tls.handshake.type": 1, "tls.handshake.extensions_server_name": host})
    c.tls(t + 0.04, "s", 7, "Alert (Level: Fatal)", version=version,
          fields={"tls.alert_message": True, "tls.alert_message.level": 2, "tls.alert_message.desc": code})
    c.rst(t + 0.05, "s")


F("tls-version", "a handshake rejected for an old TLS version", "An old integration to billing on 10.0.13.10 fails at connect time.",
  "Isolate the TLS alert from 10.0.13.10 and record its alert number",
  "A failed handshake ends in a TLS alert; its description number says why.",
  "The client offers TLS 1.0 and the server answers with alert 70 (protocol_version).",
  "tls.alert_message", "tls.alert_message && ip.addr == 10.0.13.10", "Alert description number", "int", 70,
  "Alert 70 means no protocol version in common: the client has to be upgraded, not the server weakened.",
  ("tls", "troubleshoot"), lambda cap: _alert(cap, 13, "billing.corp.example", 50013, 4.4, "TLSv1", 70))

F("tls-trust", "a client that does not trust a certificate", "A script calling the CRM on 10.0.14.10 aborts during the handshake.",
  "Isolate the TLS alert of that connection and record its alert number",
  "Look for the fatal alert right after the handshake starts.",
  "The handshake ends with alert 48: the certificate chain leads to an unknown authority.",
  "tls.alert_message", "tls.alert_message && ip.addr == 10.0.14.10", "Alert description number", "int", 48,
  "Alert 48 (unknown_ca) points at a missing intermediate or an untrusted issuer.",
  ("tls", "security", "production"), lambda cap: _alert(cap, 14, "crm.corp.example", 50014, 8.7, "TLSv1.2", 48))

# -- LAN ------------------------------------------------------------------------------------------------------------------------


def _e_arp(cap):
    gw, real, bad = "10.0.15.1", "00:50:56:00:15:01", "00:0c:29:de:ad:15"
    cap.arp(1.5, 2, gw, real, "10.0.0.35", "00:50:56:00:00:23")
    for t in (2.9, 4.9, 6.9, 8.9):
        cap.arp(t, 2, gw, bad, "10.0.0.35", "00:50:56:00:00:23")


F("arp-spoof", "a second machine claiming the gateway address", "Traffic from the 10.0.15.0/24 segment is being intercepted.",
  "Isolate the conflicting ARP replies and record the hardware address of the impostor",
  "Wireshark detects two MAC addresses claiming one IP.",
  "A host answers ARP for 10.0.15.1 with its own MAC.",
  "arp.duplicate-address-detected", "arp.duplicate-address-detected && arp.src.proto_ipv4 == 10.0.15.1",
  "MAC address of the impostor", "mac", "00:0c:29:de:ad:15",
  "ARP has no authentication, so the last reply wins and traffic is redirected.",
  ("security", "dhcp", "capture"), _e_arp)


def _e_dhcp(cap):
    mac = "00:50:56:00:16:36"
    good, rogue = "10.0.16.1", "10.0.16.200"
    cap.hosts[rogue] = "unknown-box"
    cap.dhcp(3.6, 1, mac, 0x1616, "0.0.0.0", "255.255.255.255")
    cap.dhcp(3.601, 2, mac, 0x1616, rogue, "255.255.255.255", server_id=rogue, yiaddr="10.0.16.240")
    cap.dhcp(3.61, 2, mac, 0x1616, good, "255.255.255.255", server_id=good, yiaddr="10.0.16.50")
    cap.dhcp(3.62, 3, mac, 0x1616, "0.0.0.0", "255.255.255.255", server_id=rogue, requested="10.0.16.240")
    cap.dhcp(3.63, 5, mac, 0x1616, rogue, "255.255.255.255", server_id=rogue, yiaddr="10.0.16.240")


F("dhcp-rogue", "a second DHCP server on the LAN", "Some PCs on 10.0.16.0/24 get addresses and gateways nobody planned.",
  "Isolate the offer of the unauthorised DHCP server and record its address",
  "Two offers answer one discover. The documented server is 10.0.16.1.",
  "10.0.16.200 offers leases and, answering first, wins.",
  "dhcp.option.dhcp == 2", "dhcp.option.dhcp == 2 && ip.src == 10.0.16.200",
  "Address of the rogue DHCP server", "ip", "10.0.16.200",
  "Clients take the first offer, so a rogue server takes over the network settings.",
  ("dhcp", "security"), _e_dhcp)


def _e_scan(cap):
    s = _srv(cap, 17, "hr-db")
    for k, port in enumerate((21, 23, 25, 80, 135, 445, 1433, 3306, 3389, 5900)):
        cap.tcp(9.0 + k * 0.01, "10.0.0.99", 61000, s, port, "SYN", 0, 0, 1024, 0)
        cap.tcp(9.001 + k * 0.01, s, port, "10.0.0.99", 61000, "RST, ACK", 0, 1, 0, 0)


F("port-scan", "a port scan against a database server", "The IDS raised an alert about hr-db (10.0.17.10).",
  "Isolate the probes against 10.0.17.10 and record the scanning host",
  "Many SYNs from one source to many ports in a fraction of a second.",
  "One host walks the common ports of hr-db.",
  "tcp.flags.syn == 1 && ip.dst == 10.0.17.10", "tcp.flags.syn == 1 && ip.dst == 10.0.17.10",
  "Address of the scanning host", "ip", "10.0.0.99",
  "One source, many destination ports, no data: reconnaissance.",
  ("security", "filters", "capture"), _e_scan)


def _e_exfil(cap):
    dst = "198.51.100.77"
    c = cap.conn("10.0.0.38", 50018, dst, 443)
    c.hs(5.6, 0.04)
    for i in range(14):
        c.data(5.7 + i * 0.01, "c", 1448)
        if i % 2:
            c.ack(5.705 + i * 0.01, "s")
    _close(c, 6.2)


F("exfil", "a large upload to an unknown internet host", "Egress volume jumped and nobody knows which server received it.",
  "Find the external host receiving the bulk upload, isolate that conversation and record its address",
  "Statistics > Conversations sorted by bytes shows the outlier.",
  "An internal host pushes a large volume of data to an external address.",
  "tcp.len > 1000", "ip.addr == 198.51.100.77",
  "External address receiving the data", "ip", "198.51.100.77",
  "Conversation statistics find volume anomalies that are invisible packet by packet.",
  ("export", "security", "observability"), _e_exfil)


def _e_beacon(cap):
    dst = "203.0.113.19"
    for k in range(6):
        c = cap.conn("10.0.0.39", 50190 + k, dst, 8080)
        c.hs(0.4 + 5 * k, 0.03)
        c.data(0.45 + 5 * k, "c", 120)
        _close(c, 0.55 + 5 * k)


F("beacon", "a host calling home on a timer", "Endpoint protection suspects malware on 10.0.0.39.",
  "Isolate the repeating connections and record the interval between them in seconds",
  "Plot the conversations of 10.0.0.39 over time in the I/O graph.",
  "The host opens the same short connection to 203.0.113.19 at a fixed interval.",
  "ip.src == 10.0.0.39", "ip.addr == 203.0.113.19", "Seconds between two connections", "int", 5,
  "Machine-regular timing separates a beacon from human traffic.",
  ("latency", "security", "automation"), _e_beacon)


# lab series (the word in the slug) -> the faults that teach it; a lab of the series gets two of them
TOPICS = {
    "dhcp": ("arp-spoof", "dhcp-rogue"),
    "export": ("tcp-rstmid", "dns-tunnel", "http-cleartext", "exfil"),
    "latency": ("tcp-rto", "tcp-zerowin", "dns-noreply", "http-slow", "beacon"),
    "dns": ("dns-nxdomain", "dns-noreply", "dns-servfail", "dns-tunnel"),
    "tcp": ("tcp-rto", "tcp-dupack", "tcp-zerowin", "tcp-refused", "tcp-nosyn", "tcp-rstmid"),
    "http": ("http-5xx", "http-brute", "http-slow", "http-cleartext"),
    "tls": ("tls-version", "tls-trust"),
    "retransmits": ("tcp-rto", "tcp-dupack"),
}

for _slug, _keys in MAP.items():
    _mods = [POOL[k] for k in _keys]
    wl.reg(_slug, title=pc.title_for(_mods),
           ticket=pc.ticket_for(_mods).replace("Fix all of them without breaking or loosening anything that works today.",
                                               "For each one, narrow the capture to the evidence with a display filter and record "
                                               "the finding."),
           findings=[wl.slot(*SLOT[k][:3]) for k in _keys], tasks=[(m.key, m.task, m.look, m.pred) for m in _mods])

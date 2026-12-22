"""Synthetic capture scripts, part 1 (TCP, DNS, TLS, HTTP). See wireshark_captures for what is and is not modelled.

Every function returns a `Capture`. Frames are scripted with fixed times; no randomness anywhere, so a capture is the
same on every run and on every worker."""

from __future__ import annotations

from .wireshark_captures import Cap, Capture

CLIENT = "10.0.0.15"
RESOLVER = "10.0.0.53"


# ---------------------------------------------------------------------------------------------------- shared noise

def dns_ok(cap: Cap, t, client, cport, name, ip, qid, server=RESOLVER, rtt=0.012) -> None:
    cap.dns_query(t, client, cport, server, name, qid)
    cap.dns_response(t + rtt, server, client, cport, name, qid, 0, [ip])


def https_ok(cap: Cap, t, cip, cport, sip, sni, n_app=3, seg=1200) -> None:
    c = cap.conn(cip, cport, sip, 443)
    c.hs(t, 0.02)
    c.tls(t + 0.03, "c", 517, f"Client Hello (SNI={sni})", version="TLSv1.3",
          fields={"tls.handshake.type": 1, "tls.handshake.version": 0x0303,
                  "tls.handshake.extensions_server_name": sni,
                  "tls.handshake.extensions.supported_version": [0x0304, 0x0303],
                  "tls.handshake.ciphersuite": [0x1301, 0x1302, 0xC02F]})
    c.tls(t + 0.055, "s", 1400, "Server Hello, Change Cipher Spec, Application Data", version="TLSv1.3",
          fields={"tls.handshake.type": 2, "tls.handshake.version": 0x0303, "tls.handshake.ciphersuite": 0x1301})
    c.tls(t + 0.06, "c", 80, "Change Cipher Spec, Application Data", version="TLSv1.3")
    for i in range(n_app):
        c.tls(t + 0.1 + i * 0.05, "c", 180, "Application Data", version="TLSv1.3")
        c.tls(t + 0.13 + i * 0.05, "s", seg, "Application Data", version="TLSv1.3")
    c.fin(t + 0.1 + n_app * 0.05 + 0.1, "c")
    c.fin(t + 0.1 + n_app * 0.05 + 0.12, "s")
    c.ack(t + 0.1 + n_app * 0.05 + 0.1205, "c")


def ntp(cap: Cap, t, client, server="10.0.0.1") -> None:
    cap.udp(t, client, 123, server, 123, 48, proto="NTP", protos=["ntp"], info="NTP Version 4, client")
    cap.udp(t + 0.004, server, 123, client, 123, 48, proto="NTP", protos=["ntp"], info="NTP Version 4, server")


def ssh_session(cap: Cap, t, cip, cport, sip, n=3) -> None:
    c = cap.conn(cip, cport, sip, 22)
    c.hs(t, 0.003)
    c.data(t + 0.01, "c", 41, proto="SSHv2", protos=["ssh"], info="Client: Protocol (SSH-2.0-OpenSSH_9.2)")
    c.data(t + 0.012, "s", 41, proto="SSHv2", protos=["ssh"], info="Server: Protocol (SSH-2.0-OpenSSH_9.2)")
    for i in range(n):
        c.data(t + 0.5 + i * 0.7, "c", 52, proto="SSHv2", protos=["ssh"], info="Client: Encrypted packet (len=52)")
        c.data(t + 0.502 + i * 0.7, "s", 68, proto="SSHv2", protos=["ssh"], info="Server: Encrypted packet (len=68)")


# ---------------------------------------------------------------------------------------------------- 1 retransmissions

def tcp_retrans() -> Capture:
    """Capture point: SPAN of file-srv 10.0.1.20 (the sender), so frames the server sent are seen even when the
    network drops them afterwards. Stream with fast retransmit (loss mid-transfer), stream with RTO retransmits (tail
    loss, no later segments to trigger duplicate ACKs), a healthy transfer and background noise."""
    cap = Cap()
    cap.point = "SPAN port of file-srv 10.0.1.20 (sender side)"
    cap.hosts = {"10.0.1.20": "file-srv", CLIENT: "client-15", "10.0.0.31": "client-31", "10.0.0.77": "client-77"}
    srv, mss = "10.0.1.20", 1448
    dns_ok(cap, 0.2, CLIENT, 53011, "file-srv.corp.example", srv, 0x3a01)
    # stream A: 14-segment download, segment 5 is lost after the capture point
    a = cap.conn(CLIENT, 50312, srv, 8000)
    a.hs(1.0, 0.03)
    a.data(1.1, "c", 160, proto="HTTP", protos=["http"], info="GET /backup/db-dump.tar HTTP/1.1",
           fields={"http.request": True, "http.request.method": "GET", "http.request.uri": "/backup/db-dump.tar",
                   "http.host": "file-srv.corp.example"})
    a.ack(1.1004, "s")
    lost_seq = None
    for i in range(10):
        t = 1.14 + i * 0.0006
        if i == 0:
            seq = a.data(t, "s", mss, proto="HTTP", protos=["http"], info="HTTP/1.1 200 OK  (application/x-tar)",
                         fields={"http.response": True, "http.response.code": 200})
        else:
            seq = a.data(t, "s", mss)
        if i == 4:
            lost_seq = seq
    # cumulative ACKs for segments 0-3, then duplicate ACKs for 5..9 (all ack the start of lost segment 4)
    for i in range(4):
        t = 1.14 + i * 0.0006 + 0.031
        a.ack(t, "c", ack=1 + mss * (i + 1))
    for i in range(5, 10):
        t = 1.14 + i * 0.0006 + 0.031
        a.ack(t, "c", ack=lost_seq)
    # the third duplicate ACK (segment 7) triggers the retransmission of segment 4
    t_retx = 1.14 + 7 * 0.0006 + 0.031 + 0.0003
    a.data(t_retx, "s", mss, seq=lost_seq)
    a.ack(t_retx + 0.031, "c", ack=1 + mss * 10)
    for i in range(10, 14):
        a.data(t_retx + 0.04 + (i - 10) * 0.0006, "s", mss)
    a.ack(t_retx + 0.075, "c", ack=1 + mss * 14)
    a.fin(t_retx + 0.2, "s")
    a.fin(t_retx + 0.23, "c")
    a.ack(t_retx + 0.2305, "s")
    # stream B: tail loss, two timer-driven retransmissions, no duplicate ACKs
    b = cap.conn("10.0.0.31", 50400, srv, 8000)
    b.hs(3.0, 0.03)
    b.data(3.1, "c", 190, proto="HTTP", protos=["http"], info="GET /reports/q3.csv HTTP/1.1",
           fields={"http.request": True, "http.request.method": "GET", "http.request.uri": "/reports/q3.csv",
                   "http.host": "file-srv.corp.example"})
    b.ack(3.1004, "s")
    b.data(3.14, "s", 900, proto="HTTP", protos=["http"], info="HTTP/1.1 200 OK  (text/csv)",
           fields={"http.response": True, "http.response.code": 200})
    seq_b = 1  # the response segment starts at server seq 1; it never gets acknowledged
    b.data(3.34, "s", 900, seq=seq_b)       # RTO 200 ms
    b.data(3.74, "s", 900, seq=seq_b)       # RTO doubled to 400 ms
    b.ack(3.77, "c", ack=901)
    b.fin(3.9, "s")
    b.fin(3.93, "c")
    b.ack(3.9305, "s")
    # stream C: healthy
    c = cap.conn("10.0.0.77", 50500, srv, 8000)
    c.hs(5.0, 0.02)
    c.http(5.1, "GET", "/tools/agent.zip", "file-srv.corp.example", 200, body="x" * 600, rt=0.03, server="Python/3.11")
    c.fin(5.4, "c")
    c.fin(5.42, "s")
    c.ack(5.4205, "c")
    for k in range(3):
        ntp(cap, 0.5 + 2.5 * k, "10.0.0.77")
    ssh_session(cap, 6.0, "10.0.0.9", 51200, srv)
    https_ok(cap, 6.5, "10.0.0.31", 50601, "10.0.9.40", "wiki.corp.example")
    return cap.finish("ws-tcp-retrans")


# ---------------------------------------------------------------------------------------------------- 2 zero window

def tcp_zero_window() -> Capture:
    """Capture point: client 10.0.0.15 uploading a backup to nas-01 10.0.1.30:9000; the NAS shrinks its receive
    window to zero (its application stops reading), later reopens it."""
    cap = Cap()
    cap.point = "client-15 NIC (sender side)"
    cap.hosts = {"10.0.1.30": "nas-01", CLIENT: "client-15", "10.0.1.31": "nas-02"}
    nas = "10.0.1.30"
    dns_ok(cap, 0.2, CLIENT, 53100, "nas-01.corp.example", nas, 0x4001)
    z = cap.conn(CLIENT, 50700, nas, 9000, swin=65535)
    z.hs(1.0, 0.004)
    wins = [65535, 65535, 49152, 49152, 30720, 30720, 12288, 4096, 0]
    t = 1.1
    for i, w in enumerate(wins):
        z.data(t, "c", 1448)
        z.ack(t + 0.005, "s", win=w)
        t += 0.35
    zw_t = t - 0.35 + 0.005               # the ZeroWindow frame
    # the client has nothing it may send; the NAS reopens its window 5.5 s later
    z.ack(zw_t + 5.5, "s", win=65535)
    t2 = zw_t + 5.6
    for i in range(4):
        z.data(t2 + i * 0.2, "c", 1448)
        z.ack(t2 + i * 0.2 + 0.005, "s", win=65535)
    z.fin(t2 + 1.2, "c")
    z.fin(t2 + 1.205, "s")
    z.ack(t2 + 1.2055, "c")
    # decoy: a second upload to nas-02 that shows one ordinary retransmission
    d = cap.conn(CLIENT, 50710, "10.0.1.31", 9000)
    d.hs(2.0, 0.004)
    for i in range(3):
        d.data(2.1 + i * 0.1, "c", 1448)
        d.ack(2.105 + i * 0.1, "s", ack=1 + 1448 * (i + 1))
    d.data(2.5, "c", 1448, seq=1 + 1448)    # timer retransmission of segment 2
    d.ack(2.505, "s", ack=1 + 1448 * 3)
    d.fin(2.7, "c")
    d.fin(2.705, "s")
    d.ack(2.7055, "c")
    for k in range(2):
        ntp(cap, 0.6 + 4 * k, CLIENT)
    https_ok(cap, 3.0, "10.0.0.31", 50801, "10.0.9.40", "wiki.corp.example")
    ssh_session(cap, 4.0, "10.0.0.9", 51200, "10.0.1.31")
    return cap.finish("ws-tcp-zero-window")


# ---------------------------------------------------------------------------------------------------- 3 handshake fail

def tcp_handshake_fail() -> Capture:
    cap = Cap()
    cap.point = "client-15 NIC"
    cap.hosts = {"10.0.0.80": "app-01", CLIENT: "client-15"}
    app = "10.0.0.80"
    dns_ok(cap, 0.1, CLIENT, 53200, "app-01.corp.example", app, 0x5001)
    # 8080: nothing ever answers; SYN retransmitted with exponential back-off
    a = cap.conn(CLIENT, 49210, app, 8080)
    a.syn(0.6)
    a.syn(1.6)
    a.syn(3.6)
    a.syn(7.6)
    # 9090: the host answers immediately with a RST, ACK: nothing is listening
    cap.tcp(5.0, CLIENT, 49222, app, 9090, "SYN", 0, 0, 64240, 0, mss=True)
    cap.tcp(5.0006, app, 9090, CLIENT, 49222, "RST, ACK", 0, 1, 0, 0)
    https_ok(cap, 2.0, CLIENT, 49230, app, "app-01.corp.example")
    ntp(cap, 4.0, CLIENT)
    ssh_session(cap, 8.5, "10.0.0.9", 51300, app, n=2)
    return cap.finish("wireshark-diagnose-tcp-retransmission")


# ---------------------------------------------------------------------------------------------------- 4 DNS failures

def dns_failures() -> Capture:
    cap = Cap()
    cap.point = "client-15 NIC"
    cap.hosts = {CLIENT: "client-15", RESOLVER: "dns-int-1", "10.0.0.54": "dns-int-2 (secondary)", "8.8.8.8": "public-resolver"}
    dns_ok(cap, 1.0, CLIENT, 53301, "example.com", "93.184.216.34", 0x7001)
    dns_ok(cap, 2.0, CLIENT, 53302, "intranet-wiki.corp.example", "10.0.5.10", 0x7002)
    # typo: internal resolver is authoritative, says the name does not exist
    cap.dns_query(3.0, CLIENT, 53303, RESOLVER, "payrol.corp.example", 0x7003)
    cap.dns_response(3.014, RESOLVER, CLIENT, 53303, "payrol.corp.example", 0x7003, 3)
    # internal name sent to the public resolver (split-DNS broken): public resolver also says NXDOMAIN
    cap.dns_query(4.0, CLIENT, 53304, "8.8.8.8", "jira.corp.example", 0x7004)
    cap.dns_response(4.031, "8.8.8.8", CLIENT, 53304, "jira.corp.example", 0x7004, 3)
    # secondary resolver never answers
    for k, dt in enumerate((0.0, 1.0, 3.0)):
        cap.dns_query(5.0 + dt, CLIENT, 53305, "10.0.0.54", "files.corp.example", 0x7005)
    dns_ok(cap, 9.0, CLIENT, 53306, "cdn.example.net", "151.101.1.69", 0x7006)
    dns_ok(cap, 9.5, "10.0.0.31", 53307, "mail.corp.example", "10.0.5.25", 0x7007)
    https_ok(cap, 2.5, CLIENT, 49400, "10.0.5.10", "intranet-wiki.corp.example")
    ntp(cap, 6.0, CLIENT)
    ssh_session(cap, 7.0, "10.0.0.9", 51400, "10.0.0.20", n=2)
    return cap.finish("ws-dns-filter")


# ---------------------------------------------------------------------------------------------------- 5 TLS failures

CERT_OK = ("25-09-30 00:00:00 (UTC)", "26-09-30 23:59:59 (UTC)")


def tls_failures() -> Capture:
    cap = Cap()
    cap.point = "SPAN port in front of the 10.0.2.0/24 server VLAN"
    cap.hosts = {"10.0.2.10": "billing", "10.0.2.11": "reports", "10.0.2.12": "portal", "10.0.2.13": "intranet"}
    alert_names = {40: "Handshake Failure", 45: "Certificate Expired", 70: "Protocol Version"}

    def alert(c, t, side, code):
        c.tls(t, side, 31, f"Alert (Level: Fatal, Description: {alert_names[code]})", version="TLSv1.2",
              fields={"tls.alert_message": True, "tls.alert_message.level": 2, "tls.alert_message.desc": code})

    # billing: very old client offering TLS 1.0 only; server needs 1.2+
    c = cap.conn("10.0.0.41", 50101, "10.0.2.10", 443)
    c.hs(1.0, 0.002)
    c.tls(1.01, "c", 119, "Client Hello (SNI=billing.corp.example)", version="TLSv1",
          fields={"tls.handshake.type": 1, "tls.handshake.version": 0x0301,
                  "tls.handshake.extensions_server_name": "billing.corp.example",
                  "tls.handshake.ciphersuite": [0x002F, 0x0035]},
          detail=[(2, "Version: TLS 1.0 (0x0301)"), (2, "Cipher Suites (2 suites): TLS_RSA_WITH_AES_128_CBC_SHA, TLS_RSA_WITH_AES_256_CBC_SHA"),
                  (2, "Extension: supported_versions: absent (client speaks TLS 1.0 only)")])
    alert(c, 1.012, "s", 70)
    c.rst(1.013, "c", with_ack=False)
    # reports: modern version, but the only offered ciphers are ones the server removed
    d = cap.conn("10.0.0.42", 50102, "10.0.2.11", 443)
    d.hs(2.0, 0.002)
    d.tls(2.01, "c", 131, "Client Hello (SNI=reports.corp.example)", version="TLSv1.2",
          fields={"tls.handshake.type": 1, "tls.handshake.version": 0x0303,
                  "tls.handshake.extensions_server_name": "reports.corp.example",
                  "tls.handshake.ciphersuite": [0x000A, 0x0005]},
          detail=[(2, "Version: TLS 1.2 (0x0303)"), (2, "Cipher Suites (2 suites): TLS_RSA_WITH_3DES_EDE_CBC_SHA, TLS_RSA_WITH_RC4_128_SHA")])
    alert(d, 2.012, "s", 40)
    d.fin(2.02, "s")
    d.fin(2.021, "c")
    d.ack(2.0215, "s")
    # portal: negotiation is fine, certificate is past its notAfter date
    e = cap.conn("10.0.0.43", 50103, "10.0.2.12", 443)
    e.hs(3.0, 0.002)
    e.tls(3.01, "c", 214, "Client Hello (SNI=portal.corp.example)", version="TLSv1.2",
          fields={"tls.handshake.type": 1, "tls.handshake.version": 0x0303,
                  "tls.handshake.extensions_server_name": "portal.corp.example",
                  "tls.handshake.ciphersuite": [0xC02F, 0xC030, 0x009E]})
    e.tls(3.015, "s", 1394, "Server Hello, Certificate, Server Hello Done", version="TLSv1.2",
          fields={"tls.handshake.type": [2, 11, 14], "tls.handshake.version": 0x0303, "tls.handshake.ciphersuite": 0xC02F,
                  "x509af.utcTime": list(CERT_OK)},
          detail=[(2, "Handshake Protocol: Certificate"), (3, "subject: commonName=portal.corp.example"),
                  (3, "issuer: commonName=Corp Issuing CA 2"),
                  (3, "validity: notBefore 25-09-30 00:00:00 (UTC); notAfter 26-09-30 23:59:59 (UTC)"),
                  (2, "Cipher Suite: TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256 (0xc02f)")])
    alert(e, 3.017, "c", 45)
    e.fin(3.02, "c")
    e.fin(3.021, "s")
    e.ack(3.0215, "c")
    # healthy TLS 1.3
    https_ok(cap, 4.0, "10.0.0.44", 50104, "10.0.2.13", "intranet.corp.example")
    https_ok(cap, 4.6, "10.0.0.45", 50105, "10.0.2.13", "intranet.corp.example", n_app=2)
    dns_ok(cap, 0.5, "10.0.0.43", 53401, "portal.corp.example", "10.0.2.12", 0x8001)
    ntp(cap, 5.5, "10.0.0.44")
    return cap.finish("ws-tls-handshake")


# ---------------------------------------------------------------------------------------------------- 6 HTTP errors

def http_errors() -> Capture:
    cap = Cap()
    cap.point = "SPAN port in front of shop.example (10.0.3.10), cleartext internal HTTP"
    cap.hosts = {"10.0.3.10": "shop-web"}
    srv, host = "10.0.3.10", "shop.example"
    err_body = '{"error":"%s","upstream":"payments-svc:8443","reason":"%s"}'

    def conn(ip, port, t):
        c = cap.conn(ip, port, srv, 80)
        c.hs(t, 0.002)
        return c

    c1 = conn(CLIENT, 50601, 1.0)
    c1.http(1.1, "GET", "/", host, 200, body="<html>shop</html>" * 12, rt=0.03)
    c1.http(1.5, "GET", "/static/app.js", host, 200, body="//js" * 80, rt=0.02, ctype="application/javascript")
    c1.http(2.0, "GET", "/static/old-logo.png", host, 404, body="<h1>Not Found</h1>", rt=0.01)
    c1.http(3.0, "GET", "/api/cart", host, 200, body='{"items":2}', rt=0.04, ctype="application/json")
    c1.http(4.0, "GET", "/favicon.ico", host, 404, body="<h1>Not Found</h1>", rt=0.01)
    c1.fin(5.0, "c")
    c1.fin(5.002, "s")
    c1.ack(5.0025, "c")
    c2 = conn("10.0.0.16", 50611, 6.0)
    c2.http(6.1, "GET", "/", host, 200, body="<html>shop</html>" * 12, rt=0.03)
    c2.http(6.6, "GET", "/admin", host, 401, body="Unauthorized", rt=0.01, resp_headers="WWW-Authenticate: Basic realm=ops\r\n")
    c2.http(7.0, "GET", "/static/app.css", host, 304, body="", rt=0.01, ctype="text/css")
    c2.fin(8.0, "c")
    c2.fin(8.002, "s")
    c2.ack(8.0025, "c")
    # checkout starts failing at t=12: first a 502, then 503s from the same dead upstream
    c3 = conn(CLIENT, 50602, 12.0)
    c3.http(12.1, "POST", "/api/checkout", host, 502, rt=1.2, reason="Bad Gateway", req_body="cart=8812&pay=card",
            body=err_body % ("upstream connect error", "connection refused"), ctype="application/json")
    c3.fin(13.6, "c")
    c3.fin(13.602, "s")
    c3.ack(13.6025, "c")
    for k, (ip, port) in enumerate((("10.0.0.17", 50621), ("10.0.0.18", 50631), ("10.0.0.19", 50641))):
        cc = conn(ip, port, 14.0 + k * 1.5)
        cc.http(14.1 + k * 1.5, "POST", "/api/checkout", host, 503, rt=0.05, req_body="cart=%d&pay=card" % (9100 + k),
                body=err_body % ("no healthy upstream", "all endpoints marked down"), ctype="application/json")
        cc.fin(14.6 + k * 1.5, "c")
        cc.fin(14.602 + k * 1.5, "s")
        cc.ack(14.6025 + k * 1.5, "c")
    c4 = conn("10.0.0.20", 50651, 18.5)
    c4.http(18.6, "GET", "/api/cart", host, 200, body='{"items":0}', rt=0.04, ctype="application/json")
    c4.http(19.1, "GET", "/static/app.js", host, 200, body="//js" * 80, rt=0.02, ctype="application/javascript")
    c4.fin(19.9, "c")
    c4.fin(19.902, "s")
    c4.ack(19.9025, "c")
    dns_ok(cap, 0.3, CLIENT, 53501, host, srv, 0x9001)
    ntp(cap, 10.0, CLIENT)
    ssh_session(cap, 9.0, "10.0.0.9", 51500, srv, n=2)
    return cap.finish("ws-http-filter")


# ---------------------------------------------------------------------------------------------------- 7 cleartext login

def cleartext_login() -> Capture:
    cap = Cap()
    cap.point = "SPAN port in front of hr-portal 10.0.4.20 (HTTP on 8081, no TLS)"
    cap.hosts = {"10.0.4.20": "hr-portal"}
    srv, host = "10.0.4.20", "hr.corp.example:8081"
    form = "username=%s&password=%s"

    def sess(ip, port, t, user, pw, ok):
        c = cap.conn(ip, port, srv, 8081)
        c.hs(t, 0.003)
        c.http(t + 0.1, "GET", "/login", host, 200, body="<form action=/login method=post>...</form>", rt=0.02)
        if ok:
            c.http(t + 1.0, "POST", "/login", host, 302, req_body=form % (user, pw), rt=0.08, reason="Found",
                   resp_headers="Location: /dashboard\r\nSet-Cookie: session=7f3a9c1e22b8; Path=/\r\n", body="")
            c.http(t + 1.6, "GET", "/dashboard", host, 200, req_headers="Cookie: session=7f3a9c1e22b8\r\n",
                   body="<h1>Welcome %s</h1>" % user, rt=0.05)
        else:
            c.http(t + 1.0, "POST", "/login", host, 401, req_body=form % (user, pw), rt=0.07,
                   body="<p>Invalid username or password</p>")
        c.fin(t + 2.2, "c")
        c.fin(t + 2.202, "s")
        c.ack(t + 2.2025, "c")

    # SIMULATED-CREDENTIAL: made-up lab logins inside a synthetic capture; they protect nothing.
    sess(CLIENT, 50901, 1.0, "jdoe", "Passw0rd-wrong1", False)
    sess("10.0.0.31", 50911, 5.0, "a.khan", "Spring-Tulip-2026", True)
    sess("10.0.0.32", 50921, 9.0, "mlee", "Summer2026-typo", False)
    c = cap.conn("10.0.0.33", 50931, srv, 8081)
    c.hs(12.0, 0.003)
    c.http(12.1, "GET", "/health", host, 200, body="ok", rt=0.01, ctype="text/plain")
    dns_ok(cap, 0.5, CLIENT, 53601, "hr.corp.example", srv, 0xA001)
    https_ok(cap, 3.0, "10.0.0.34", 50941, "10.0.9.40", "wiki.corp.example")
    ntp(cap, 7.0, CLIENT)
    return cap.finish("wireshark-follow-tcp-stream")

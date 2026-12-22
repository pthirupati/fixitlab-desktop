"""Synthetic capture scripts, part 2 (statistics, L2/DHCP, malformed frames, latency, capture filters)."""

from __future__ import annotations

from .wireshark_captures import GW_MAC, Cap, Capture
from .wireshark_scenarios import CLIENT, RESOLVER, dns_ok, https_ok, ntp, ssh_session

EXFIL_HOST, EXFIL_DEST = "10.0.0.42", "203.0.113.77"
C2_HOST, C2_IP = "10.0.0.77", "198.51.100.200"
ATTACKER_MAC = "de:ad:be:ef:00:66"


# ---------------------------------------------------------------------------------------------------- 8 exfiltration

def exfil() -> Capture:
    """Capture point: the office uplink. One internal host pushes ~70 KB out over port 443 without any TLS handshake;
    a larger inbound download on the same link is the decoy for 'top talker by total bytes'. Byte counts are scaled
    down from a real exfiltration so the capture stays small."""
    cap = Cap()
    cap.point = "office uplink SPAN"
    cap.hosts = {EXFIL_HOST: "ws-0042", EXFIL_DEST: "unknown-203.0.113.77", CLIENT: "client-15", "192.0.2.50": "cdn-node"}
    # the exfil: raw data straight after the handshake on 443, client -> server, a segment every ~1.2 s
    x = cap.conn(EXFIL_HOST, 51822, EXFIL_DEST, 443)
    x.hs(20.0, 0.04)
    for i in range(48):
        t = 20.3 + i * 1.2
        x.data(t, "c", 1448)
        if i % 2 == 1:
            x.ack(t + 0.045, "s")
    x.fin(78.5, "c")
    x.fin(78.55, "s")
    x.ack(78.551, "c")
    # decoy: a legitimate 100 KB download over real TLS 1.3 (inbound, bigger in total)
    d = cap.conn(CLIENT, 50700, "192.0.2.50", 443)
    d.hs(10.0, 0.02)
    d.tls(10.03, "c", 517, "Client Hello (SNI=downloads.vendor.example)", version="TLSv1.3",
          fields={"tls.handshake.type": 1, "tls.handshake.version": 0x0303,
                  "tls.handshake.extensions_server_name": "downloads.vendor.example",
                  "tls.handshake.extensions.supported_version": [0x0304], "tls.handshake.ciphersuite": [0x1301]})
    d.tls(10.055, "s", 1400, "Server Hello, Change Cipher Spec, Application Data", version="TLSv1.3",
          fields={"tls.handshake.type": 2, "tls.handshake.version": 0x0303})
    for i in range(70):
        d.tls(10.2 + i * 0.4, "s", 1448, "Application Data", version="TLSv1.3")
        if i % 2 == 1:
            d.ack(10.2 + i * 0.4 + 0.02, "c")
    d.fin(40.0, "s")
    d.fin(40.02, "c")
    d.ack(40.021, "s")
    # decoy: another host uploads a small file over proper TLS
    https_ok(cap, 30.0, "10.0.0.77", 50811, "198.18.0.9", "files.cloud-store.example", n_app=4, seg=300)
    for k, ip in enumerate(("10.0.0.31", "10.0.0.32", "10.0.0.33", "10.0.0.34")):
        https_ok(cap, 3.0 + k * 7.0, ip, 50900 + k, "10.0.9.40", "wiki.corp.example")
        dns_ok(cap, 2.9 + k * 7.0, ip, 53900 + k, "wiki.corp.example", "10.0.9.40", 0xB000 + k)
    for k in range(3):
        ntp(cap, 5.0 + 20 * k, "10.0.0.31")
    ssh_session(cap, 45.0, "10.0.0.9", 51600, "10.0.0.20", n=2)
    return cap.finish("wireshark-isolate-conversation")


# ---------------------------------------------------------------------------------------------------- 9 beaconing

def beacon() -> Capture:
    """Capture point: office uplink for 10 minutes. 10.0.0.77 opens a short TLS-looking connection to
    198.51.100.200 every 30 s (+/- 1 s jitter); a Prometheus scraper polls every 15 s inside the LAN (periodic but
    benign)."""
    cap = Cap()
    cap.point = "office uplink SPAN, 10 minutes"
    cap.hosts = {C2_HOST: "ws-0077", C2_IP: "unknown-198.51.100.200", "10.0.0.9": "prom-scraper", "10.0.0.200": "node-exporter"}
    jitter = [0.0, 0.4, -0.3, 0.8, -0.6, 0.2, 0.9, -0.8, 0.1, -0.2, 0.6, -0.4, 0.3, -0.9, 0.7, 0.0, -0.1, 0.5, -0.7, 0.2]
    for k in range(20):
        t = 5.0 + 30.0 * k + jitter[k]
        c = cap.conn(C2_HOST, 52000 + k, C2_IP, 443)
        c.hs(t, 0.045)
        c.tls(t + 0.1, "c", 214, "Application Data", version="TLSv1.2")
        c.tls(t + 0.15, "s", 140, "Application Data", version="TLSv1.2")
        c.fin(t + 0.2, "c")
        c.fin(t + 0.245, "s")
        c.ack(t + 0.246, "c")
    s = cap.conn("10.0.0.9", 53100, "10.0.0.200", 9100)
    s.hs(1.0, 0.001)
    for k in range(40):
        t = 2.0 + 15.0 * k
        s.data(t, "c", 120, proto="HTTP", protos=["http"], info="GET /metrics HTTP/1.1",
               fields={"http.request": True, "http.request.method": "GET", "http.request.uri": "/metrics",
                       "http.host": "10.0.0.200:9100"})
        s.data(t + 0.02, "s", 900, proto="HTTP", protos=["http"], info="HTTP/1.1 200 OK  (text/plain)",
               fields={"http.response": True, "http.response.code": 200})
    for k in range(6):
        ip = f"10.0.0.{31 + k}"
        https_ok(cap, 20.0 + k * 90.0, ip, 50950 + k, "10.0.9.40", "wiki.corp.example")
        dns_ok(cap, 19.9 + k * 90.0, ip, 53950 + k, "wiki.corp.example", "10.0.9.40", 0xC000 + k)
    for k in range(10):
        ntp(cap, 10.0 + 60 * k, "10.0.0.31")
    return cap.finish("ws-beacon-iograph")


# ---------------------------------------------------------------------------------------------------- 10 ARP spoof

def arp_spoof() -> Capture:
    cap = Cap()
    cap.point = "SPAN of the access switch carrying VLAN 10 (10.0.0.0/24)"
    gw, victim, atk = "10.0.0.1", CLIENT, "10.0.0.66"
    cap.macs.update({gw: GW_MAC, atk: ATTACKER_MAC})
    cap.hosts = {gw: "gateway", victim: "client-15", atk: "ws-0066", "10.0.0.90": "printer-2"}
    vm = cap.mac(victim)
    # normal life: the victim and a few hosts resolve the gateway, the real gateway answers
    cap.arp(0.10, 1, victim, vm, gw, "00:00:00:00:00:00")
    cap.arp(0.1004, 2, gw, GW_MAC, victim, vm)
    cap.arp(1.0, 1, "10.0.0.31", cap.mac("10.0.0.31"), gw, "00:00:00:00:00:00")
    cap.arp(1.0004, 2, gw, GW_MAC, "10.0.0.31", cap.mac("10.0.0.31"))
    cap.arp(3.0, 1, atk, ATTACKER_MAC, gw, "00:00:00:00:00:00")        # the attacker is a normal LAN host at first
    cap.arp(3.0004, 2, gw, GW_MAC, atk, ATTACKER_MAC)
    cap.arp(5.0, 2, "10.0.0.90", cap.mac("10.0.0.90"), "10.0.0.90", "ff:ff:ff:ff:ff:ff", gratuitous=True)  # printer announce, no conflict
    # victim web browsing before the attack: frames go to the gateway MAC
    v1 = cap.conn(victim, 50900, "93.184.216.34", 443)
    v1.hs(8.0, 0.03)
    v1.tls(8.04, "c", 517, "Client Hello (SNI=example.com)", version="TLSv1.3",
           fields={"tls.handshake.type": 1, "tls.handshake.version": 0x0303,
                   "tls.handshake.extensions_server_name": "example.com"})
    v1.tls(8.07, "s", 1400, "Server Hello, Application Data", version="TLSv1.3")
    # t=20: unsolicited ARP replies to the victim: "the gateway's IP is at the attacker's MAC"
    for k in range(5):
        cap.arp(20.0 + 2.0 * k, 2, gw, ATTACKER_MAC, victim, vm)
    # after poisoning, the victim's off-link frames are addressed to the attacker's MAC
    cap.tcp(21.0, victim, 50901, "93.184.216.34", 443, "SYN", 0, 0, 64240, 0, mss=True, eth_dst=ATTACKER_MAC)
    cap.tcp(21.04, "93.184.216.34", 443, victim, 50901, "SYN, ACK", 0, 1, 65535, 0, mss=True, eth_dst=vm)
    cap.tcp(21.0405, victim, 50901, "93.184.216.34", 443, "ACK", 1, 1, 64240, 0, eth_dst=ATTACKER_MAC)
    cap.tcp(21.05, victim, 50901, "93.184.216.34", 443, "PSH, ACK", 1, 1, 64240, 517, eth_dst=ATTACKER_MAC,
            proto="TLSv1.3", protos=["tls"], info="Client Hello (SNI=example.com)",
            fields={"tls.record.version": 0x0303, "tls.handshake.type": 1, "tls.handshake.version": 0x0303,
                    "tls.handshake.extensions_server_name": "example.com"})
    cap.tcp(21.09, "93.184.216.34", 443, victim, 50901, "PSH, ACK", 1, 518, 65535, 1400, eth_dst=vm,
            proto="TLSv1.3", protos=["tls"], info="Server Hello, Application Data", fields={"tls.record.version": 0x0303})
    cap.tcp(25.0, victim, 50901, "93.184.216.34", 443, "PSH, ACK", 518, 1401, 64240, 180, eth_dst=ATTACKER_MAC,
            proto="TLSv1.3", protos=["tls"], info="Application Data", fields={"tls.record.version": 0x0303})
    cap.tcp(25.04, "93.184.216.34", 443, victim, 50901, "PSH, ACK", 1401, 698, 65535, 600, eth_dst=vm,
            proto="TLSv1.3", protos=["tls"], info="Application Data", fields={"tls.record.version": 0x0303})
    for k in range(3):
        https_ok(cap, 12.0 + k * 6, f"10.0.0.{31 + k}", 50950 + k, "10.0.9.40", "wiki.corp.example")
    dns_ok(cap, 11.9, "10.0.0.31", 53960, "wiki.corp.example", "10.0.9.40", 0xD001)
    ntp(cap, 15.0, "10.0.0.31")
    ssh_session(cap, 30.0, "10.0.0.9", 51700, "10.0.0.20", n=2)
    cap.meta = {"attacker_ip": atk}
    return cap.finish("ws-arp-spoof")


# ---------------------------------------------------------------------------------------------------- 11 DHCP

ROGUE = "10.0.0.250"
DHCP_SRV = "10.0.0.2"


def dhcp_failures() -> Capture:
    cap = Cap()
    cap.point = "SPAN of VLAN 10 (DHCP server 10.0.0.2 is on this VLAN)"
    cap.hosts = {DHCP_SRV: "dhcp-01", ROGUE: "unknown-10.0.0.250"}
    cap.macs.update({DHCP_SRV: "00:50:56:00:00:02", ROGUE: "00:0c:29:99:99:99"})
    bc = "255.255.255.255"
    ma, mb, mc, md = (f"00:50:56:12:34:0{i}" for i in (1, 2, 3, 4))
    # A: four Discovers with back-off, no Offer ever
    for k, t in enumerate((1.0, 3.0, 7.0, 15.0)):
        cap.dhcp(t, 1, ma, 0x1A2B3C01, "0.0.0.0", bc)
    # B: INIT-REBOOT for an address from another VLAN -> NAK, then a clean DORA
    cap.dhcp(2.0, 3, mb, 0x1A2B3C02, "0.0.0.0", bc, requested="10.0.7.55")
    cap.dhcp(2.012, 6, mb, 0x1A2B3C02, DHCP_SRV, bc, server_id=DHCP_SRV)
    cap.dhcp(2.6, 1, mb, 0x1A2B3C12, "0.0.0.0", bc)
    cap.dhcp(2.612, 2, mb, 0x1A2B3C12, DHCP_SRV, bc, server_id=DHCP_SRV, yiaddr="10.0.0.101")
    cap.dhcp(2.62, 3, mb, 0x1A2B3C12, "0.0.0.0", bc, server_id=DHCP_SRV, requested="10.0.0.101")
    cap.dhcp(2.63, 5, mb, 0x1A2B3C12, DHCP_SRV, bc, server_id=DHCP_SRV, yiaddr="10.0.0.101")
    # C: healthy
    cap.dhcp(4.0, 1, mc, 0x1A2B3C03, "0.0.0.0", bc)
    cap.dhcp(4.011, 2, mc, 0x1A2B3C03, DHCP_SRV, bc, server_id=DHCP_SRV, yiaddr="10.0.0.103")
    cap.dhcp(4.02, 3, mc, 0x1A2B3C03, "0.0.0.0", bc, server_id=DHCP_SRV, requested="10.0.0.103")
    cap.dhcp(4.03, 5, mc, 0x1A2B3C03, DHCP_SRV, bc, server_id=DHCP_SRV, yiaddr="10.0.0.103")
    # D: two servers answer; the client takes the first Offer, which is the rogue's
    cap.dhcp(9.0, 1, md, 0x1A2B3C04, "0.0.0.0", bc)
    cap.dhcp(9.004, 2, md, 0x1A2B3C04, ROGUE, bc, server_id=ROGUE, yiaddr="192.168.50.20")
    cap.dhcp(9.011, 2, md, 0x1A2B3C04, DHCP_SRV, bc, server_id=DHCP_SRV, yiaddr="10.0.0.104")
    cap.dhcp(9.02, 3, md, 0x1A2B3C04, "0.0.0.0", bc, server_id=ROGUE, requested="192.168.50.20")
    cap.dhcp(9.03, 5, md, 0x1A2B3C04, ROGUE, bc, server_id=ROGUE, yiaddr="192.168.50.20")
    for k in range(3):
        https_ok(cap, 11.0 + k * 3, f"10.0.0.{31 + k}", 50970 + k, "10.0.9.40", "wiki.corp.example")
    dns_ok(cap, 10.9, "10.0.0.31", 53970, "wiki.corp.example", "10.0.9.40", 0xE001)
    ntp(cap, 13.0, "10.0.0.31")
    return cap.finish("ws-dhcp-failure")


# ---------------------------------------------------------------------------------------------------- 12 malformed

def malformed() -> Capture:
    """Capture taken with a snap length of 96 bytes, so every frame longer than 96 bytes is truncated in the file
    (frame.cap_len < frame.len). Exactly one frame is genuinely malformed on the wire: a DNS response from a buggy
    resolver whose record length overruns the message. It is short, so snaplen did not touch it."""
    cap = Cap()
    cap.point = "tcpdump -s 96 on client-15 (snap length 96)"
    cap.hosts = {RESOLVER: "dns-int-1", "10.0.0.54": "dns-int-2 (buggy build)", CLIENT: "client-15"}
    dns_ok(cap, 1.0, CLIENT, 53401, "intranet-wiki.corp.example", "10.0.5.10", 0xF001)
    cap.dns_query(2.0, CLIENT, 53402, "10.0.0.54", "jira.corp.example", 0xF002)
    bad = cap.dns_response(2.02, "10.0.0.54", CLIENT, 53402, "jira.corp.example", 0xF002, 0, ["10.0.5.20"])
    bad["fields"] = {"dns.id": 0xF002, "dns.flags.response": True, "dns.flags.rcode": 0,
                     "dns.qry.name": "jira.corp.example", "dns.qry.type": 1, "_ws.malformed": True}
    bad["info"] = "Malformed Packet: DNS"
    bad["detail"] = [(1, "[Malformed Packet: DNS]"), (2, "[Expert Info (Error/Malformed): Malformed Packet (Exception occurred)]"),
                     (2, "resource record data length 0x2000 exceeds the remaining 4 bytes of the message")]
    bad["length"] = 62
    dns_ok(cap, 3.0, CLIENT, 53403, "mail.corp.example", "10.0.5.25", 0xF003)
    c = cap.conn(CLIENT, 49500, "10.0.2.10", 443)
    c.hs(4.0, 0.02)
    c.tls(4.03, "c", 517, "Client Hello (SNI=billing.corp.example)", version="TLSv1.3",
          fields={"tls.handshake.type": 1, "tls.handshake.version": 0x0303,
                  "tls.handshake.extensions_server_name": "billing.corp.example"})
    c.tls(4.06, "s", 1448, "Server Hello, Change Cipher Spec, Application Data", version="TLSv1.3",
          fields={"tls.handshake.type": 2, "tls.handshake.version": 0x0303})
    for i in range(4):
        c.tls(4.2 + i * 0.1, "s", 1448, "Application Data", version="TLSv1.3")
        c.ack(4.22 + i * 0.1, "c")
    h = cap.conn(CLIENT, 49510, "10.0.3.10", 80)
    h.hs(6.0, 0.02)
    h.http(6.1, "GET", "/", "shop.example", 200, body="<html>shop</html>" * 40, rt=0.03)
    h.http(6.6, "GET", "/api/cart", "shop.example", 200, body='{"items":2}' * 30, rt=0.03, ctype="application/json")
    ntp(cap, 7.5, CLIENT)
    for r in cap.raw:
        est = r["length"] or (14 + 20 + (20 if r["kind"] == "tcp" else 8) + int(r["ln"] or 0))
        if est > 96:
            r["cap_len"] = 96
    return cap.finish("ws-malformed-packet")


# ---------------------------------------------------------------------------------------------------- 13 HTTP latency

def http_latency() -> Capture:
    cap = Cap()
    cap.point = "client-15 NIC"
    cap.hosts = {"10.0.3.10": "shop-web", "10.0.3.20": "reports-web", "10.0.3.30": "static-web", CLIENT: "client-15"}
    shop = cap.conn(CLIENT, 50801, "10.0.3.10", 80)
    shop.hs(1.0, 0.02)
    shop.http(1.1, "GET", "/", "shop.example", 200, body="<html>shop</html>" * 20, rt=0.05)
    # /search: the request itself is lost; the client's timer retransmits it a second later, then the server answers fast
    req = "GET /search?q=pump HTTP/1.1\r\nHost: shop.example\r\nUser-Agent: curl/8.4.0\r\nAccept: */*\r\n\r\n"
    seq = shop.data(3.0, "c", len(req), proto="HTTP", protos=["http"], info="GET /search?q=pump HTTP/1.1",
                    fields={"http.request": True, "http.request.method": "GET", "http.request.uri": "/search?q=pump",
                            "http.host": "shop.example"}, payload=req)
    shop.data(4.0, "c", len(req), seq=seq)                     # timer retransmission, same sequence number
    shop.ack(4.021, "s", ack=seq + len(req))
    body = "<html>results</html>" * 10
    res = f"HTTP/1.1 200 OK\r\nServer: nginx/1.24.0\r\nContent-Type: text/html\r\nContent-Length: {len(body)}\r\n\r\n{body}"
    shop.data(4.07, "s", len(res), proto="HTTP", protos=["http"], info="HTTP/1.1 200 OK  (text/html)",
              fields={"http.response": True, "http.response.code": 200, "http.server": "nginx/1.24.0"}, payload=res)
    shop.ack(4.0708, "c")
    # a different server where the request is acknowledged at once but the answer takes 4.8 s (server-side work)
    rep = cap.conn(CLIENT, 50811, "10.0.3.20", 80)
    rep.hs(5.5, 0.02)
    rep.http(6.0, "GET", "/report/export?range=q3", "reports.example", 200, body="id,total\n" * 60, rt=4.8,
             ctype="text/csv", ack_delay=0.001, server="gunicorn/21.2")
    st = cap.conn(CLIENT, 50821, "10.0.3.30", 80)
    st.hs(11.5, 0.02)
    st.http(11.6, "GET", "/static/app.css", "static.example", 200, body="a{}" * 50, rt=0.03, ctype="text/css")
    st.http(12.0, "GET", "/static/app.js", "static.example", 200, body="//js" * 80, rt=0.04, ctype="application/javascript")
    dns_ok(cap, 0.3, CLIENT, 53701, "shop.example", "10.0.3.10", 0xA101)
    dns_ok(cap, 5.4, CLIENT, 53702, "reports.example", "10.0.3.20", 0xA102)
    ntp(cap, 9.0, CLIENT)
    ssh_session(cap, 13.0, "10.0.0.9", 51800, "10.0.3.10", n=2)
    return cap.finish("wireshark-find-http-traffic")


# ---------------------------------------------------------------------------------------------------- 14 capture filter

def capture_filter() -> Capture:
    """The wire. A capture filter decides what is recorded; the starting filter ('udp port 53') records only DNS."""
    cap = Cap()
    cap.point = "client-15 NIC (the admin is also logged in over SSH from this host)"
    cap.hosts = {"10.0.0.80": "orders-api", "10.0.0.9": "jump-host", CLIENT: "client-15"}
    api = "10.0.0.80"
    dns_ok(cap, 0.2, CLIENT, 53801, "orders-api.corp.example", api, 0xB101)
    dns_ok(cap, 0.5, CLIENT, 53802, "example.com", "93.184.216.34", 0xB102)
    h = cap.conn(CLIENT, 49410, api, 8080)
    h.hs(1.0, 0.003)
    h.http(1.1, "GET", "/health", "orders-api.corp.example:8080", 200, body='{"status":"ok"}', rt=0.01,
           ctype="application/json", server="uvicorn")
    o = cap.conn(CLIENT, 49411, api, 8080)
    o.hs(2.0, 0.003)
    o.http(2.1, "POST", "/v1/orders", "orders-api.corp.example:8080", 500, rt=0.35, reason="Internal Server Error",
           req_body="sku=PUMP-22&qty=3", ctype="application/json", server="uvicorn",
           body='{"error":"database connection pool exhausted","request_id":"req-7f3a9c","retry":false}')
    o.fin(3.0, "c")
    o.fin(3.002, "s")
    o.ack(3.0025, "c")
    ssh_session(cap, 0.1, CLIENT, 49300, "10.0.0.9", n=6)
    https_ok(cap, 4.0, "10.0.0.31", 50601, "10.0.9.40", "wiki.corp.example")
    ntp(cap, 4.5, CLIENT)
    return cap.finish("wireshark-fix-wrong-capture-filter")

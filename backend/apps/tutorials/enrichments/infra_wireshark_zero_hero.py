"""Wireshark: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "wireshark-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-capture-filters-and-interfaces": Entry(
        explain="""Capture starts with two choices: which interface, and what to keep. Get either wrong and the evidence is not there.

#### How capture works

`dumpcap` (used by Wireshark and tshark) asks the kernel through libpcap, or Npcap on Windows, for copies of frames. A **capture filter** is compiled to BPF and run in the kernel, so unwanted packets are discarded before they are copied. That is why it saves CPU and disk, and why excluded packets cannot be recovered.

BPF syntax is its own language: `host 10.0.0.5`, `net 10.0.0.0/24`, `tcp port 443`, `portrange 8000-8100`, combined with `and`, `or`, `not`. On a tagged trunk the plain filter may not match; `vlan and host 10.0.0.5` accounts for the tag.

#### Choosing the interface

Use the one the route actually takes (`ip route get`). Linux's `any` pseudo-interface captures everything but with a different link header. Tunnels, bridges and container veth pairs show the same packet at different stages: inside the VPN interface it is clear, on the physical one it is encrypted. A switched network delivers only your own traffic plus broadcasts, so seeing others needs a mirror (SPAN) port or a tap. Promiscuous mode does not change that.

Snap length limits bytes kept per packet: `-s 128` keeps headers, which is often enough and avoids collecting payload. Offloads make locally captured packets look larger than the MTU or show bad checksums on outbound traffic.""",
        diagram="""wire -> NIC (offloads) -> kernel --[BPF capture filter]--> dumpcap --> file
                                  \\--> the application still receives everything
switch: your port only | SPAN/mirror port or tap: other hosts' traffic""",
        example="""An API client reports intermittent failures to `10.0.0.20:443`. On a busy server, capturing everything would be gigabytes and include your own SSH session. Filter to the peer and port, keep headers only, and rotate files so it can run until the failure happens.

Illustrative output (not captured from a live system):

```bash
$ ip route get 10.0.0.20
10.0.0.20 dev eth1 src 10.0.0.7 uid 1000
$ sudo tcpdump -i eth1 -s 128 -w api.pcap -C 100 -W 10 'host 10.0.0.20 and tcp port 443'
tcpdump: listening on eth1, link-type EN10MB (Ethernet), snapshot length 128 bytes
^C
48213 packets captured
48213 packets received by filter
0 packets dropped by kernel
```

The last line is the first thing to check: drops mean the file has holes and analysis may show losses that never happened on the wire. `-C 100 -W 10` keeps ten files of about 100 MB, overwriting the oldest, so disk use is bounded.""",
        commands="""tshark -D                                               # interfaces dumpcap can open
ip route get 10.0.0.20                                  # which interface the traffic uses
sudo tcpdump -ni eth0 -c 20 'tcp port 443'              # quick check that the filter matches
sudo tshark -i eth0 -f 'host 10.0.0.20 and not port 22' -w /tmp/api.pcapng
sudo tcpdump -i eth0 -B 4096 -s 0 -w /tmp/full.pcap     # larger kernel buffer for bursts
ethtool -k eth0 | egrep 'segmentation|receive-offload'  # offloads that distort sizes
sudo tcpdump -ni eth0 -e vlan                           # show VLAN tags""",
        failures=(
            ("Capture is empty although the application is failing", "Route to the peer and filter spelling", "Capture on the interface the route uses and test the filter broadly first"),
            ("packets dropped by kernel is above zero", "Traffic rate against buffer, filter and disk speed", "Tighten the filter, shorten the snap length or enlarge the buffer"),
            ("Only broadcasts and your own traffic visible", "Where the capturing machine is connected", "Configure a mirror port or tap, or capture on the endpoint"),
            ("Outgoing packets flagged with bad checksums", "Checksum offload on the capturing interface", "Treat them as offload artefacts and verify at the receiver"),
        ),
        real="""Capture on production is a controlled action: a ticket, a narrow filter, a time limit and a named owner for the file. Teams keep a tested command in the runbook, sometimes wrapped in an Ansible playbook that captures on several tiers at once with synchronised clocks, which is why NTP or PTP matters. In Kubernetes use `kubectl debug` with a tool image to capture in a pod's network namespace. In cloud networks, security groups cannot be captured at, so capture on the instance or use traffic mirroring. Files go to restricted storage and expire.""",
        quiz=(
            ("Where does a capture filter run?", "In the kernel, before packets are copied", ("In the GUI after loading", "On the remote server", "In the switch"), "That is why excluded packets are gone."),
            ("Which is valid capture filter syntax?", "host 10.0.0.5 and tcp port 443", ("ip.addr == 10.0.0.5 && tcp.port == 443", "host = 10.0.0.5, port = 443", "filter ip 10.0.0.5:443"), "The other common form is display filter syntax."),
            ("A laptop on a normal switch port in promiscuous mode sees what?", "Its own traffic plus broadcast and some multicast", ("All traffic on the switch", "Only encrypted traffic", "Nothing until ARP is disabled"), "The switch does not send it other unicast."),
        ),
    ),
    _P + "02-display-filters-and-coloring": Entry(
        explain="""Display filters query the decoded fields of packets already captured. Nothing is removed, so you can narrow and widen freely.

#### The language

Every field has a name: `ip.src`, `tcp.port`, `http.response.code`, `dns.qry.name`. A bare name tests presence (`tls`, `tcp.analysis.retransmission`). Operators are `==`, `!=`, `>`, `<`, `contains`, `matches` (regular expression), `in {80 443}`, joined with `&&`, `||`, `!` and parentheses.

#### Traps

Fields that occur twice, such as `ip.addr` (source and destination) or `tcp.port`, match if **any** occurrence matches. So `ip.addr != 10.0.0.5` has historically not meant "exclude that host" in older releases; `!(ip.addr == 10.0.0.5)` is unambiguous in every version. `tcp.stream eq 7` isolates one connection. Right-click a field and choose Apply as Filter to get the name without memorising it.

#### Colouring and layout

Colouring rules are display filters with colours, applied top down, first match wins. Defaults highlight problems such as TCP analysis flags and resets. Add rules for what you hunt, for example slow DNS or HTTP errors. Custom columns (response time, TCP stream, TLS server name) often reveal a pattern faster than filtering. Save these in a **configuration profile** per task, and share the profile so the team reads captures the same way.

A colour is a hint from a heuristic, not a verdict: analysis flags also appear when the capture itself missed packets.""",
        diagram="""all packets
  -> ip.addr == 10.0.0.20              (this server)
  -> && tcp.port == 443                (this service)
  -> && tcp.analysis.flags             (only anomalies)
  -> tcp.stream eq N                   (one conversation, read in order)""",
        example="""A 200,000 packet capture of a slow web application. Start from symptom filters instead of scrolling. `http.time > 2` lists 14 slow responses, all for `/report`. Select one, filter its `tcp.stream`, and the request is acknowledged at once while the response starts 4 seconds later with no retransmissions: the server was thinking, the network was not the problem.

Illustrative output (not captured from a live system):

```bash
$ tshark -r web.pcapng -Y 'http.time > 2' -T fields -e tcp.stream -e http.time
17	4.012331000
33	4.220874000
$ tshark -r web.pcapng -Y 'tcp.stream == 17 && http.request' -T fields -e http.request.uri
/report
$ tshark -r web.pcapng -Y 'tcp.stream == 17 && tcp.analysis.flags' | wc -l
0
```

The final zero is the evidence against blaming the network for that request. In the GUI, the same checks are a saved profile with a column for `http.time` and a filter button.""",
        commands="""tshark -r c.pcapng -Y '!(ip.addr == 10.0.0.5)'                  # everything except one host
tshark -r c.pcapng -Y 'tcp.flags.syn == 1 && tcp.flags.ack == 0'  # connection attempts
tshark -r c.pcapng -Y 'http.response.code >= 400'                # HTTP errors
tshark -r c.pcapng -Y 'dns.time > 0.5'                           # slow name lookups
tshark -r c.pcapng -Y 'tls.handshake.extensions_server_name contains "example"'
tshark -r c.pcapng -Y 'tcp.port in {80 443 8443}' -w web-only.pcapng   # save a filtered subset
tshark -G fields | grep -i 'tcp.analysis'                        # look up field names""",
        failures=(
            ("Filter bar is red", "Field name and operator", "Use a real field name, confirmed by right-clicking the field in packet details"),
            ("Excluding a host with != still shows it", "Whether the field has source and destination occurrences", "Negate the whole comparison with !(ip.addr == x)"),
            ("Filtering on a port hides the protocol you expect", "Whether the service runs on a non-standard port", "Use Decode As for that port"),
            ("Important packets look unremarkable among colours", "Order of colouring rules", "Move the specific rule above the general ones in your profile"),
        ),
        real="""Teams keep shared profiles in Git with filter buttons and colour rules for their protocols, so a junior engineer sees the same highlights as the expert. Filters that prove useful move into automation: tshark in a script summarises error codes or slow responses from a rolling capture and exports counts, while the full file stays for people. In incidents, paste the filter string into the ticket along with frame numbers, so another person can reproduce the finding exactly. Metrics from Prometheus or an APM tool usually supply the time window and the client to filter on.""",
        quiz=(
            ("What does the filter !(ip.addr == 10.0.0.5) show?", "Packets where neither address is that host", ("Packets where only the source differs", "Only packets from that host", "Nothing at all"), "It negates a match on either address."),
            ("Which isolates a single TCP conversation?", "tcp.stream eq 7", ("tcp.port == 7", "ip.ttl == 7", "frame.number == 7"), "Stream indexes number conversations."),
            ("Two colouring rules match a packet. Which colour applies?", "The first rule in the list", ("The last rule", "Both mixed", "The longest filter"), "Rules are evaluated top down."),
        ),
    ),
    _P + "03-tcp-udp-session-analysis": Entry(
        explain="""#### TCP has a lifecycle you can read

SYN, SYN/ACK, ACK opens a connection and negotiates options: MSS (largest segment), window scale and SACK. FIN in each direction closes politely; RST aborts. Sequence numbers count bytes and acknowledgements say what arrived, so loss and reordering are visible. The receive window says how much the receiver can still accept; **zero window** means the receiving application is not reading fast enough.

Connection failures have distinct shapes: SYN repeated with no answer (dropped or host down); SYN answered by RST (nothing listening, or rejected); handshake fine then RST after the first data (application or middlebox refused); long idle then RST (a firewall or balancer expired the session).

Window scaling is only negotiated in the handshake; a capture that starts mid-connection cannot interpret window sizes correctly.

#### UDP has none of this

No handshake, acknowledgements or retransmission at the transport layer. A "UDP session" is just an address and port pair, and reliability, if any, is the application's (DNS retries, QUIC's own acknowledgements). The only transport-level error signal is often ICMP port unreachable. To analyse UDP you match requests with replies and measure gaps.

QUIC, which carries HTTP/3 over UDP 443, is encrypted including most transport details, so TCP analysis tools do not apply to it.""",
        diagram="""client                         server
  | -- SYN (MSS, WScale, SACK) --> |
  | <-------- SYN, ACK ----------- |
  | -- ACK, request data --------> |
  | <------- ACK, response ------- |
  | -- FIN --> <-- ACK/FIN -- ACK  |      RST at any point = abort""",
        example="""An application logs "connection reset by peer" after quiet periods. The capture shows a successful request, then 62 minutes of silence, then the client sends data and receives an RST from the path. The server never saw that data in its own capture. Something in between forgot the idle connection: the firewall's TCP idle timeout is 60 minutes. Either enable TCP keepalives shorter than that or make the pool retire idle connections.

Illustrative output (not captured from a live system):

```bash
$ tshark -r idle.pcapng -Y 'tcp.stream == 4' -T fields -e frame.time_relative -e ip.src -e tcp.flags.str -e tcp.len
0.000000	10.0.0.7	··········S·	0
0.000812	10.0.0.20	·······A··S·	0
0.001020	10.0.0.7	·······A····	0
3721.442108	10.0.0.7	·······AP···	512
3721.443001	10.0.0.20	·········R··	0
$ sysctl net.ipv4.tcp_keepalive_time
net.ipv4.tcp_keepalive_time = 7200
```

The Linux default of 7200 seconds is longer than the firewall timeout, and applies only to sockets that enable keepalive.""",
        commands="""tshark -r c.pcapng -q -z conv,tcp                               # bytes and duration per connection
tshark -r c.pcapng -Y 'tcp.flags.reset == 1'                    # who aborted, and when
tshark -r c.pcapng -Y 'tcp.analysis.zero_window'                # receiver not keeping up
tshark -r c.pcapng -Y 'tcp.flags.syn == 1' -T fields -e ip.src -e tcp.options.mss_val -e tcp.options.wscale.shift
tshark -r c.pcapng -q -z conv,udp                               # UDP flows
tshark -r c.pcapng -Y 'icmp.type == 3 && icmp.code == 3'        # UDP port unreachable
ss -tin dst 10.0.0.20                                           # live TCP state, RTT and window on the host""",
        failures=(
            ("SYN retransmitted with no SYN/ACK", "Capture at the server to see whether the SYN arrives", "Open the path or start the service according to where the SYN stops"),
            ("Immediate RST in reply to SYN", "Listener and bind address on the server", "Start the service or bind it to the expected address"),
            ("Transfers stall with zero window messages", "Which side advertises it and that process's load", "Fix the slow reading application rather than the network"),
            ("Connection reset after long idle periods", "Idle timeouts of firewalls and load balancers", "Use keepalives or recycle pooled connections before the timeout"),
        ),
        real="""Idle timeouts are a classic cross-team fault: database connection pools, firewalls, NAT gateways and load balancers each have one, and the shortest wins silently. Record them in the platform documentation and set pool lifetimes below them in configuration deployed by Ansible or Helm. Application metrics count resets and connect errors; node_exporter exposes TCP retransmission counters for trend alerts. A two-sided capture, taken at client and server at once, is the fastest way to settle whether a middle device is involved.""",
        quiz=(
            ("A SYN is answered by RST. What does this usually mean?", "Nothing accepts on that port, or it was actively rejected", ("A firewall silently dropped it", "The connection opened", "The window is full"), "Silence would suggest a drop."),
            ("What does a zero window advertisement indicate?", "The receiver's buffer is full", ("The network is congested", "The sender closed", "DNS failed"), "The application is reading too slowly."),
            ("Why is there no retransmission analysis for plain UDP?", "UDP has no sequence numbers or acknowledgements", ("Wireshark cannot decode UDP", "UDP is always encrypted", "UDP never loses packets"), "Reliability belongs to the application."),
        ),
    ),
    _P + "04-dns-http-and-tls-inspection": Entry(
        explain="""One web request is three conversations, and each can fail on its own.

#### DNS

A query and response matched by transaction ID. Read the name, type, answer, rcode and `dns.time`.

#### HTTP

In clear text you can read method, host, path, status and timing (`http.time`). Most traffic is HTTPS, so for application detail you need decryption or server logs. HTTP/2 multiplexes streams on one connection and HTTP/3 runs over QUIC.

#### TLS

ClientHello lists supported versions and ciphers and carries the server name (SNI) in clear text. ServerHello picks. In TLS 1.2 the certificate is visible; in **TLS 1.3** it is encrypted, so you see the handshake start and then only encrypted records. Alerts name the failure when sent in clear: unknown CA, handshake failure, protocol version. A RST right after ClientHello often means a middlebox objected to the name or version.

#### Decryption you are entitled to do

Clients such as browsers and curl can write session secrets to the file named by `SSLKEYLOGFILE`; point Wireshark's TLS key log preference at it. It works for TLS 1.3 and needs no server private key. A server private key alone cannot decrypt sessions that used forward-secret key exchange, which includes all TLS 1.3. Key log files decrypt everything in those sessions, so handle them like passwords and delete them.""",
        diagram="""DNS:  query api.example.com --> answer 10.0.0.20          (dns.time)
TCP:  SYN / SYN-ACK / ACK                                  (network RTT)
TLS:  ClientHello(SNI) / ServerHello / certs / Finished    (handshake time)
HTTP: request ----------- response                         (server time)""",
        example="""A script fails with a TLS error against an internal API, though a browser works. The capture shows ClientHello, ServerHello, certificate, then the client sends an alert "unknown CA". The browser trusts the company root from the OS store; the script uses its own bundle. The server is fine; give the runtime the internal CA rather than disabling verification.

Illustrative output (not captured from a live system):

```bash
$ tshark -r tls.pcapng -Y 'tls.handshake.type == 1' -T fields -e ip.dst -e tls.handshake.extensions_server_name
10.0.0.20	api.example.com
$ tshark -r tls.pcapng -Y 'tls.alert_message' -T fields -e ip.src -e tls.alert_message.desc
10.0.0.7	48
$ SSLKEYLOGFILE=/tmp/keys.log curl -s https://api.example.com/health
$ tshark -r tls.pcapng -o tls.keylog_file:/tmp/keys.log -Y http
```

Alert 48 is `unknown_ca`, sent by the client, so the fix is on the client. Under TLS 1.3 alerts after the handshake keys are established are encrypted and need the key log to be read.""",
        commands="""tshark -r c.pcapng -Y 'dns.flags.response == 1' -T fields -e dns.qry.name -e dns.a -e dns.time
tshark -r c.pcapng -Y 'http.request' -T fields -e http.host -e http.request.method -e http.request.uri
tshark -r c.pcapng -Y 'tls.handshake.type == 1' -T fields -e tls.handshake.extensions_server_name
tshark -r c.pcapng -Y 'tls.alert_message'              # visible TLS failures
openssl s_client -connect api.example.com:443 -servername api.example.com </dev/null   # handshake by hand
curl -sv -o /dev/null -w 'dns=%{time_namelookup} tcp=%{time_connect} tls=%{time_appconnect} first=%{time_starttransfer}\\n' https://api.example.com/""",
        failures=(
            ("Alert unknown CA from the client", "Which trust store the client uses and the chain served", "Install the issuing CA in the client's trust store or serve the full chain"),
            ("Alert protocol version or handshake failure", "Versions and ciphers offered in ClientHello against server policy", "Upgrade the old client or adjust the server policy deliberately"),
            ("Wireshark shows only Application Data", "Whether a key log for those sessions is configured", "Record session secrets with SSLKEYLOGFILE on a test client"),
            ("Request succeeds by IP but not by name", "DNS answer and SNI in the ClientHello", "Fix the DNS record or the server name configuration"),
        ),
        real="""Timing from curl or blackbox exporter probes (DNS, connect, TLS, first byte) tells you which of the three conversations to capture. TLS terminates on load balancers, ingress controllers or a service mesh, so capture on the right side of the terminator: before it you see encryption, after it often clear text, which is itself a finding if it crosses an untrusted segment. Certificates are issued by cert-manager or an internal CA and trust stores are distributed by configuration management. Key log use in production needs approval, since it breaks the confidentiality users rely on.""",
        quiz=(
            ("Which part of a TLS 1.3 handshake can you still read without keys?", "The server name in the ClientHello", ("The server certificate", "The HTTP path", "The response body"), "SNI is sent before encryption, unless Encrypted Client Hello is used."),
            ("Why can a server private key not decrypt TLS 1.3 captures?", "Session keys come from an ephemeral exchange", ("The key is stored on the client", "TLS 1.3 uses no keys", "Wireshark removes them"), "This is forward secrecy."),
            ("What does a client alert of unknown CA mean?", "The client does not trust the certificate issuer", ("The server rejected the client password", "DNS returned no answer", "The port is closed"), "Fix trust or the chain."),
        ),
    ),
    _P + "05-voip-and-application-protocols": Entry(
        explain="""Voice over IP separates signalling from media. **SIP** (commonly port 5060, or 5061 with TLS) sets up, changes and ends calls. **RTP** carries the audio on separate UDP ports negotiated inside SIP messages using SDP. **RTCP** reports quality. So a call can ring and connect perfectly while audio fails.

#### A normal call

INVITE, 100 Trying, 180 Ringing, 200 OK, ACK, RTP both ways, BYE, 200 OK. Error classes: 4xx request problems (401 and 407 ask for authentication and are normal on the first attempt), 5xx server failures, 6xx global refusals.

#### One-way or no audio

The SDP tells the other side where to send media. A phone behind NAT that advertises its private address receives nothing. Firewalls that allow SIP but not the negotiated RTP range do the same. Check the `c=` address and `m=audio` port in SDP against where packets actually go.

#### Quality

Voice tolerates little delay, jitter or loss. ITU-T G.114 recommends one-way delay under 150 ms. G.711 with 20 ms packetisation sends 50 packets per second in each direction. RTP sequence numbers reveal loss, timestamps reveal jitter. Wireshark's Telephony menu lists calls, plays RTP streams and computes per-stream statistics.

The same method applies to other application protocols: find the control exchange, learn what it negotiates, then follow the data. Call audio is private communication; capture and playback need explicit authorisation.""",
        diagram="""phone A --SIP INVITE (SDP: send audio to A_ip:40000)--> PBX --> phone B
phone A <-----------------200 OK (SDP: B_ip:30000)-------------
phone A =================== RTP audio (UDP) =================== phone B
signalling OK + RTP blocked or wrong address = one-way / silent call""",
        example="""Remote workers hear callers but callers hear nothing. SIP shows a clean 200 OK. In the remote phone's INVITE, SDP advertises `c=IN IP4 192.168.1.20`, a home network address, so the PBX sends audio to an unreachable place, or cannot accept it. RTP streams confirm one direction only. Enable NAT handling on the PBX or session border controller so it uses the address the packets really come from.

Illustrative output (not captured from a live system):

```bash
$ tshark -r call.pcapng -Y 'sip' -T fields -e ip.src -e sip.Method -e sip.Status-Code
198.51.100.7	INVITE
10.0.0.30		100
10.0.0.30		200
198.51.100.7	ACK
$ tshark -r call.pcapng -Y 'sip.Method == "INVITE"' -T fields -e sdp.connection_info.address -e sdp.media.port
192.168.1.20	40000
$ tshark -r call.pcapng -q -z rtp,streams
```

The RTP statistics list each stream with packets, lost count and jitter; a missing reverse stream is the finding.""",
        commands="""tshark -r call.pcapng -Y 'sip.Status-Code >= 400'          # failed requests
tshark -r call.pcapng -Y 'sip.Method == "INVITE"' -T fields -e sip.from.user -e sip.to.user
tshark -r call.pcapng -q -z rtp,streams                     # loss and jitter per audio stream
tshark -r call.pcapng -q -z sip,stat                        # response code counts
tshark -r call.pcapng -d udp.port==40000,rtp -Y rtp         # decode RTP when signalling was not captured
sudo tcpdump -ni eth0 -w call.pcap 'port 5060 or udp portrange 10000-20000'   # match your PBX RTP range""",
        failures=(
            ("Call connects but audio is one way", "SDP connection address against actual packet sources", "Enable NAT traversal or correct the advertised media address"),
            ("Call connects with no audio at all", "Firewall rules for the negotiated RTP port range", "Allow the media range between the endpoints"),
            ("Choppy audio with rising jitter", "RTP stream statistics and link utilisation", "Prioritise voice with QoS and relieve the congested link"),
            ("Registration repeatedly rejected after the 401 challenge", "Credentials and realm in the second request", "Correct the phone's credentials or realm settings"),
        ),
        real="""Voice platforms (Asterisk, Teams direct routing, cloud contact centres through session border controllers) are monitored with call detail records and mean opinion scores; capture is for the specific call that went wrong. Networks mark voice as DSCP EF and every switch and router on the path must honour it, which configuration management can verify. Encrypted calls use SIP over TLS and SRTP, where you see metadata but not content. Recording and playback are regulated, so captures containing audio follow the same rules as call recordings.""",
        quiz=(
            ("Why can SIP succeed while audio fails?", "Media travels separately on ports negotiated in SDP", ("SIP carries the audio itself", "RTP uses the same TCP session", "BYE is sent first"), "Signalling and media have separate paths."),
            ("Which shows loss and jitter per audio stream?", "RTP stream analysis", ("DNS statistics", "The TCP conversation list", "ARP inspection"), "RTP sequence numbers and timestamps provide it."),
            ("A first REGISTER receives 401. What is normal next?", "The phone resends with authentication credentials", ("The call is abandoned forever", "The server restarts", "RTP begins"), "It is a challenge, not yet a failure."),
        ),
    ),
    _P + "06-latency-and-retransmission-analysis": Entry(
        explain=""""Slow" must be split into parts before it can be fixed: network round trip, loss recovery, server think time, and client or receiver limits.

#### Measuring each

The gap between SYN and SYN/ACK at the client approximates one network round trip. The gap between a request and the first byte of its response, minus that round trip, is server time. `tcp.time_delta` shows gaps within a stream; `tcp.analysis.ack_rtt` the delay to acknowledgement.

#### Loss

A sender retransmits after duplicate acknowledgements (**fast retransmit**, quick) or after a retransmission timeout (slow, with the delay doubling on repeats). Wireshark labels these under `tcp.analysis`. It infers them: if the capture dropped packets you get "previous segment not captured" or "ACKed unseen segment", which describe the capture, not necessarily the network.

Where you capture changes the picture. A sender-side capture shows the original and the resend; a receiver-side capture shows a gap and then late data. Capturing both ends proves where packets vanish.

#### Throughput limits

A single TCP flow cannot exceed window divided by round trip. A 64 KB window at 100 ms gives about 5 Mbit/s however fast the link, which is why window scaling matters. Loss also shrinks the congestion window, so even small loss rates hurt long-distance transfers badly.

A silent stall with large packets and working small ones suggests an MTU problem: ICMP "fragmentation needed" being blocked.""",
        diagram="""client                                   server
 SYN  ----------- network RTT --------->
      <---------------------------------- SYN/ACK
 GET  ----------------------------------> [ server think time ]
      <---------------------------------- data 1
      <--------x (lost) ----------------- data 2
 dup ACKs ------------------------------> fast retransmit data 2""",
        example="""A copy between sites runs at 40 Mbit/s on a 1 Gbit/s link. SYN to SYN/ACK is 80 ms. Window scaling is present and the window reaches megabytes, so the window is not the limit: 1 Gbit/s x 0.08 s needs about 10 MB in flight. The capture shows regular fast retransmissions, roughly 0.5 percent of segments. That loss keeps the congestion window small. The job is to find the lossy hop, not to buy bandwidth.

Illustrative output (not captured from a live system):

```bash
$ tshark -r wan.pcapng -Y 'tcp.analysis.retransmission' | wc -l
2140
$ tshark -r wan.pcapng -Y 'tcp.len > 0' | wc -l
431000
$ mtr -rwz -c 100 backup.example.com
```

2,140 of 431,000 is 0.50 percent. `mtr` output lists loss per hop; loss that appears at one hop and continues to the destination is meaningful, while loss at only an intermediate hop is usually that router limiting its own ICMP replies.""",
        commands="""tshark -r c.pcapng -q -z io,stat,1,"COUNT(tcp.analysis.retransmission)tcp.analysis.retransmission"   # when loss happened
tshark -r c.pcapng -Y 'tcp.analysis.fast_retransmission || tcp.analysis.duplicate_ack'
tshark -r c.pcapng -Y 'tcp.time_delta > 1' -T fields -e tcp.stream -e tcp.time_delta   # long gaps
tshark -r c.pcapng -Y 'tcp.analysis.ack_lost_segment'    # ACKed unseen: the capture missed data
ping -M do -s 1472 backup.example.com                    # path MTU 1500 test on Linux
mtr -rwz -c 100 backup.example.com                       # loss and latency per hop
ss -ti dst 10.20.0.9                                     # cwnd, rtt and retrans of a live flow""",
        failures=(
            ("Many retransmissions on one path only", "Captures at both ends and interface error counters", "Repair or replace the lossy link and remeasure"),
            ("TCP ACKed unseen segment in the analysis", "Capture drop counter and mirror port load", "Fix the capture method before blaming the network"),
            ("Low throughput with no loss on a long distance link", "Window size and scaling against bandwidth times delay", "Raise socket buffers or use parallel streams"),
            ("Handshake works but large transfers hang", "ICMP fragmentation needed messages and a do-not-fragment ping", "Allow the ICMP message or clamp the MSS on the tunnel"),
        ),
        real="""Latency disputes are settled with numbers: APM traces (server time), Prometheus metrics such as TCP retransmits from node_exporter and interface errors and discards from switches, then captures to confirm. Tunnels (VPN, VXLAN, GRE) reduce the usable MTU, so overlay networks in Kubernetes must set pod MTU accordingly. Cloud transfers across regions are tuned with parallelism rather than hope. Keep a baseline capture of a healthy transaction; comparing against it turns "feels slow" into "server time doubled since the release".""",
        quiz=(
            ("What limits one TCP flow besides link speed?", "Window size divided by round trip time", ("The number of DNS servers", "The frame check sequence", "The TTL value"), "Data in flight is bounded by the window."),
            ("Wireshark reports ACKed unseen segment. What does it suggest?", "The capture missed packets that did arrive", ("The server is lying", "The link is certainly lossy", "The connection is encrypted"), "The receiver acknowledged data the capture never recorded."),
            ("Which gap best estimates server think time?", "Request to first response byte, less the round trip", ("SYN to SYN/ACK", "FIN to RST", "DNS query to answer"), "The handshake gap is network time."),
        ),
    ),
    _P + "07-malware-and-anomaly-hunting": Entry(
        explain="""Packet analysis for security asks whether traffic matches what this host should do. Encryption hides content but not who, when, how often and how much.

#### Patterns worth hunting

- **Beaconing**: connections to one destination at regular intervals with similar sizes, typical of command and control check-ins.
- **DNS abuse**: very long or random-looking labels, many unique subdomains under one domain, bursts of NXDOMAIN (generated domain names), heavy TXT queries: possible tunnelling.
- **Scanning and lateral movement**: one internal host contacting many others on 445, 3389 or 22; many SYNs with no reply.
- **Exfiltration**: large outbound volume to an unfamiliar destination, at unusual hours.
- **Protocol mismatch**: non-TLS on 443, or TLS with unexpected server names or certificates.

#### Method

Know the baseline, summarise first (conversations, endpoints, DNS names, server names), then inspect outliers. None of these patterns proves compromise: update agents and monitoring also beacon, and CDNs use random-looking names. Correlate with process and authentication logs on the host.

#### Handling

Preserve the original file and its hash, work on copies, and do not contact suspicious addresses from your own network. Objects extracted from a capture may be live malware: handle them only in an isolated analysis system, and follow the incident process rather than cleaning up alone.""",
        diagram="""capture / flow logs
   -> summary: top talkers, DNS names, TLS SNI, ports
   -> outliers: periodic, long labels, fan-out, big uploads
   -> pivot to host: process, user, logs
   -> contain (isolate) -> preserve -> eradicate""",
        example="""A proxy alert names `ws-114`. In ten minutes of capture it looks quiet, but over an hour it connects to one address every 60 seconds, sending about the same number of bytes each time, with a server name that is a random string registered days earlier. The endpoint tool shows the process is not a known updater. Isolate the host from the network, keep it powered, hand the capture and its hash to the response team.

Illustrative output (not captured from a live system):

```bash
$ sha256sum ws114.pcapng > ws114.sha256
$ tshark -r ws114.pcapng -Y 'ip.dst == 203.0.113.44 && tcp.flags.syn == 1 && tcp.flags.ack == 0' -T fields -e frame.time_relative | head -4
2.114000000
62.201000000
122.190000000
182.305000000
$ tshark -r ws114.pcapng -Y dns -T fields -e dns.qry.name | awk 'length($0)>50' | wc -l
0
```

Gaps of 60 seconds with slight variation are machine timing, not a person. Then search DNS and proxy logs for other hosts contacting the same address: one infected laptop is often not the only one.""",
        commands="""tshark -r c.pcapng -q -z conv,ip                              # top talkers by bytes
tshark -r c.pcapng -q -z io,stat,60,ip.addr==203.0.113.44     # periodicity per minute
tshark -r c.pcapng -Y 'dns.flags.rcode == 3' -T fields -e dns.qry.name | sort | uniq -c | sort -rn | head
tshark -r c.pcapng -Y 'tls.handshake.type == 1' -T fields -e tls.handshake.extensions_server_name | sort | uniq -c | sort -rn
tshark -r c.pcapng -Y 'tcp.flags.syn == 1 && tcp.flags.ack == 0 && tcp.dstport == 445' -T fields -e ip.src -e ip.dst | sort -u
tshark -r c.pcapng --export-objects http,/srv/isolated/objects   # isolated analysis host only""",
        failures=(
            ("Periodic traffic flagged as malicious turns out to be monitoring", "Destination ownership and the process on the host", "Add it to a documented baseline with an owner"),
            ("Suspicious host was rebooted before evidence was gathered", "What logs and flow data still exist", "Isolate the network first and capture memory and disk before rebooting"),
            ("Capture shows nothing although logs show connections", "Capture point relative to VPN or proxy", "Capture on the host or on the far side of the proxy"),
            ("Exported file triggers antivirus on the analyst laptop", "Where objects were written", "Export only inside an isolated analysis environment"),
        ),
        real="""Full packet capture everywhere is rare; detection relies on flow records, DNS and proxy logs, IDS sensors such as Suricata, Zeek metadata and endpoint detection, all feeding a SIEM. Wireshark is used on the targeted extract a sensor kept around an alert. Containment uses the EDR or switch quarantine, identity teams reset credentials in AD or the IdP, and indicators are pushed to firewalls and DNS filtering. Evidence is hashed and access logged, because it may become part of a legal case or a breach notification.""",
        quiz=(
            ("What does beaconing look like?", "Regular connections to one destination with similar sizes", ("One very large download from a CDN", "A single failed DNS query", "A TCP zero window"), "Regularity suggests automation."),
            ("Traffic is TLS. What can you still analyse?", "Destinations, timing, volume and server names", ("Passwords inside the session", "The full request bodies", "Nothing at all"), "Metadata remains visible."),
            ("First step for a host that appears compromised?", "Isolate it and preserve evidence", ("Reinstall it immediately", "Connect to the suspicious address to test", "Delete the capture"), "Contain without destroying evidence."),
        ),
    ),
    _P + "08-capture-file-management": Entry(
        explain="""Captures grow fast: a saturated 1 Gbit/s link is about 450 GB an hour in one direction. Managing files is what makes long captures possible and analysis quick.

#### Formats and limits

**pcapng** is Wireshark's default: it can record several interfaces, comments and metadata. Classic **pcap** is understood by almost every tool. Wireshark loads a file into memory structures, so multi-gigabyte files are painful: cut them first.

#### Ring buffers

Capture into a fixed number of files, overwriting the oldest: `dumpcap -b filesize:100000 -b files:20` (filesize is in kB), or `tcpdump -C 100 -W 20`. Add `-b duration:` to rotate by time. Disk use is bounded, and after an incident you save the files covering it before they are overwritten, so a trigger or a quick reaction matters.

#### Command line tools

`capinfos` summarises a file (times, packet count). `editcap` cuts by time or count, truncates payload, removes duplicates from mirrored captures and converts formats. `mergecap` joins files in time order. `tshark -r in -Y filter -w out` extracts a subset, though filtered subsets can lose context such as handshakes.

#### Stewardship

Name files with host, interface and UTC time. Record a SHA-256 for evidence. Restrict access, encrypt at rest and in transfer, and delete on schedule. Truncate or anonymise before sharing outside the team, and remember that payloads, names and addresses can all identify people.""",
        diagram="""dumpcap ring:  f01 -> f02 -> ... -> f20 -> f01 (overwrite oldest)
incident! -> copy files covering the window -> hash
           -> editcap (time slice) -> mergecap (multi point)
           -> tshark filter -> analyse -> delete per retention""",
        example="""A fault happens about twice a day. Run a ring of twenty 100 MB files, 2 GB in total. At the observed 5 MB per second that holds under seven minutes, too short to react. Capturing headers only (`-s 128`) with a narrow filter drops the rate to about 200 KB per second, giving nearly three hours of history in the same space.

Illustrative output (not captured from a live system):

```bash
$ sudo dumpcap -i eth0 -s 128 -f 'host 10.0.0.20' -b filesize:100000 -b files:20 -w /var/captures/api.pcapng
$ capinfos -a -e -c api_00007_20261229141500.pcapng
Number of packets:   612 k
Earliest packet time:  2026-12-29 14:15:00
Latest packet time:    2026-12-29 14:23:41
$ editcap -A '2026-12-29 14:18:00' -B '2026-12-29 14:20:00' api_00007_20261229141500.pcapng window.pcapng
$ sha256sum window.pcapng
```

`editcap -A` keeps packets from a start time and `-B` before a stop time, interpreted in local time. Analyse the two minute file; keep the original untouched.""",
        commands="""capinfos capture.pcapng                                   # duration, size, rates
editcap -c 100000 big.pcapng part.pcapng                  # split every 100000 packets
editcap -i 60 big.pcapng minute.pcapng                    # split every 60 seconds
editcap -s 96 full.pcapng headers-only.pcapng             # truncate payload before sharing
editcap -d mirrored.pcapng dedup.pcapng                   # drop duplicate frames
mergecap -w both.pcapng client.pcapng server.pcapng       # merge in time order
editcap -F pcap in.pcapng out.pcap                        # convert for older tools""",
        failures=(
            ("Wireshark runs out of memory opening a file", "File size with capinfos", "Cut by time with editcap and open the slice"),
            ("Disk filled by a forgotten capture", "Running capture processes and file growth", "Use ring buffers with a file limit and a stop duration"),
            ("Evidence overwritten before anyone copied it", "Ring size against traffic rate and response time", "Enlarge the window or trigger an automatic copy on the alert"),
            ("Merged captures show responses before requests", "Clock offset between the capture hosts", "Synchronise clocks and shift one file with editcap -t"),
        ),
        real="""Organisations that need history run dedicated capture appliances or open tools such as Arkime that index packets for search, with retention set by policy and disk. Elsewhere a runbook playbook (Ansible) starts bounded captures on several hosts and collects the files to an encrypted bucket with lifecycle expiry. Access is by ticket and logged. NTP or PTP on every host is a prerequisite, monitored like any other service. Before sending a capture to a vendor, security reviews it, because it often contains tokens and customer data.""",
        quiz=(
            ("What does a ring buffer do when full?", "Overwrites the oldest file", ("Stops the capture", "Compresses all files", "Deletes the newest file"), "Disk use stays bounded."),
            ("How do you remove payload before sharing a capture?", "Truncate packets with editcap -s", ("Rename the file", "Apply a display filter only", "Convert to pcapng"), "Display filters do not change the file."),
            ("Why keep a hash of an evidence capture?", "To show the file has not changed", ("To make it smaller", "To decrypt TLS", "To sort packets"), "Integrity matters for evidence."),
        ),
    ),
    _P + "09-troubleshooting-production-incidents": Entry(
        explain="""In an incident a capture is one instrument, used to answer a specific question that metrics and logs cannot.

#### Frame the question first

Write what you expect to see and what would disprove it: "The app sends the query but the database never receives it." Pick capture points that can distinguish the possibilities, usually both ends of the suspect hop at the same time. Check scope (all users or one path, since when, what changed) before capturing.

#### Walk the layers in order

Name resolution, connection setup, TLS, request, response, teardown. Stop at the first step that is wrong. Absence is evidence: a SYN that leaves one side and never arrives at the other localises the fault between them.

#### Safety under pressure

Use bounded captures (`-c`, `-a duration:`, ring buffers), headers only where possible, and watch CPU and disk on a struggling host: capturing can make things worse. Do not change configuration on several tiers at once. Restarting the service may restore it and destroy the state you needed, so grab a short capture and connection table first if the business can afford a minute.

#### Communicate

State what was seen, where and when, with frame numbers: "SYNs from app reach the firewall inside interface; none appear outside." That is actionable. "Looks like the network" is not. Note limits: one capture point, offload effects, a sample window.""",
        diagram="""app host ---- A ---- firewall ---- B ---- db host
capture at A: SYN leaves          capture at B: does it arrive?
 yes/yes, no reply  -> database or its host firewall
 yes/no             -> the device between A and B
 no/--              -> application never tried (DNS? config?)""",
        example="""Checkout fails: "database connection timeout". DNS resolves. On the app host SYNs to 10.0.9.5:5432 repeat without reply. A simultaneous capture on the database host sees none of them. So the database is healthy and unreached; the path between drops the packets. The change log shows a security rule update 12 minutes before the first error. Roll that back, watch SYN/ACKs return, and record both captures.

Illustrative output (not captured from a live system):

```bash
$ sudo timeout 30 tcpdump -ni eth0 -c 50 -w app.pcap 'host 10.0.9.5 and tcp port 5432'
$ tshark -r app.pcap -Y 'tcp.flags.syn == 1' -T fields -e frame.time_relative -e tcp.flags.ack -e tcp.analysis.retransmission
0.000000	0
1.012000	0	1
3.028000	0	1
7.060000	0	1
```

The doubling gaps (1, 2, 4 seconds) are the operating system's SYN retry backoff. No line with the ACK flag set means no SYN/ACK returned. The exact rendering of boolean and flag fields differs between Wireshark versions.""",
        commands="""sudo tshark -i eth0 -a duration:60 -f 'host 10.0.9.5' -w /tmp/inc.pcapng   # bounded
tshark -r inc.pcapng -Y 'tcp.flags.syn == 1 || tcp.flags.reset == 1'       # setup and aborts
tshark -r inc.pcapng -q -z expert                                          # summary of anomalies
ss -tan state syn-sent                                                     # connections waiting now
ip route get 10.0.9.5                                                      # the path the host will use
sudo nft list ruleset | grep -n 5432                                       # host firewall rules
nc -vz 10.0.9.5 5432                                                       # quick reachability retest""",
        failures=(
            ("SYNs leave the client and never arrive at the server", "Captures on both sides of each device in turn", "Correct the rule or route on the device where they disappear"),
            ("Requests arrive and the server answers but the client sees nothing", "Return route and asymmetric paths through stateful firewalls", "Make the return path symmetric or fix the route"),
            ("Captures disagree about timing between hosts", "Clock synchronisation status", "Fix time sync and compare by sequence numbers meanwhile"),
            ("Service recovered after a restart with no cause found", "What state was captured before restarting", "Add a bounded capture and state collection step to the runbook"),
        ),
        real="""The incident commander wants findings tied to time and change history: Prometheus and logs give onset, deployment and Terraform records give what changed, the capture proves where. Runbooks should hold tested capture commands and who is allowed to run them, and break-glass access is logged. Kubernetes adds network policies, service NAT and the CNI as possible drop points; cloud adds security groups and network ACLs, where flow logs complement captures. After the incident, turn the finding into a monitor (a TCP probe on that path) so it is detected before users report it.""",
        quiz=(
            ("SYNs are seen leaving the client but not arriving at the server. Where is the fault?", "Between the two capture points", ("In the database query planner", "In the client's DNS", "In the server application"), "Two-point capture localises loss."),
            ("Why bound a capture on a struggling server?", "Capturing consumes CPU and disk and can worsen the incident", ("Unbounded captures are encrypted", "The kernel forbids long captures", "It improves DNS"), "Do no further harm."),
            ("What makes a capture finding actionable?", "What was seen, where, when and frame numbers", ("A statement that the network is slow", "The size of the file", "The version of the GUI"), "Others must be able to verify it."),
        ),
    ),
    _P + "10-enterprise-packet-capture-design": Entry(
        explain="""Designing capture for an organisation means deciding in advance where you can see, how long you keep it, and who may look.

#### Access methods

A **network tap** copies a physical link passively and does not drop under switch load. A **SPAN or mirror** session is configuration only, but the mirror port can be oversubscribed (two directions of a busy link do not fit one port of the same speed) and may drop or reorder. Remote mirroring carries copies across the network. Cloud platforms offer traffic mirroring or packet capture features per instance. Host captures see what that host sees, after or before offload.

#### Architecture

Taps or mirrors feed a packet broker that filters, de-duplicates, truncates and load-balances to sensors: an IDS, a metadata generator such as Zeek, and a rolling full-capture store. Keep metadata for a long time and full packets briefly, since packets cost far more.

#### Sizing

Storage per day = average bit rate / 8 x 86,400. At 2 Gbit/s average that is about 21.6 TB a day. Truncating payload or skipping bulk backup and already encrypted streams changes that by an order of magnitude.

#### Placement and governance

Capture at trust boundaries (internet edge, data centre to user zones) and in front of critical services, on both sides of TLS termination only where justified. Define lawful purpose, access roles, audit logging, retention and masking with legal and privacy teams. The capture platform holds everyone's traffic, so protect it as a tier one asset.""",
        diagram="""link ==TAP==> packet broker --> filter / dedupe / slice
switch -SPAN->        |                  |--> IDS (alerts)     --> SIEM
                      |                  |--> flow/metadata    --> long retention
                      '------------------'--> ring of packets  --> days only""",
        example="""A company wants three days of packets at its internet edge averaging 600 Mbit/s with peaks of 2 Gbit/s. Storage: 0.6 Gbit/s / 8 = 75 MB/s, about 6.5 TB a day, roughly 19.5 TB for three days, plus indexing overhead. Ingest and disks are sized for the 2 Gbit/s peak, not the average. A passive tap avoids mirror drops. Metadata is kept 90 days. Truncating TLS payload after the handshake could cut the volume several times; the security team decides whether losing payload is acceptable.

Illustrative output (not captured from a live system):

```bash
$ ip -s link show dev cap0
4: cap0: <BROADCAST,MULTICAST,PROMISC,UP,LOWER_UP> mtu 9000
    RX: bytes  packets  errors  dropped  missed  mcast
$ capinfos -i -e hour-14.pcapng
Data bit rate:       612 Mbps
Latest packet time:  2026-12-29 14:59:59
```

Monitor the dropped and missed counters on every capture interface: a sensor that silently loses packets gives false confidence.""",
        commands="""ip -s link show dev cap0                              # drops and missed on the capture NIC
sudo ethtool -K cap0 gro off lro off                  # keep original packet boundaries on a sensor
sudo ethtool -g cap0                                  # ring buffer sizes available
capinfos -i capture.pcapng                            # measured bit rate for sizing
sudo dumpcap -i cap0 -b duration:300 -b files:288 -w /data/edge.pcapng   # one day in five minute files
# Cisco IOS mirror session
monitor session 1 source interface Gi1/0/1 both
monitor session 1 destination interface Gi1/0/48""",
        failures=(
            ("Sensor shows retransmissions that hosts do not report", "Mirror and NIC drop counters", "Replace the oversubscribed mirror with a tap or reduce the mirrored sources"),
            ("Every packet appears twice", "Whether both ingress and egress of a path are mirrored", "De-duplicate at the broker or mirror one point"),
            ("Retention is far shorter than planned", "Actual bit rate against the sizing assumption", "Filter or truncate bulk traffic or add storage"),
            ("Traffic between two VMs on one host never appears", "Whether it ever crosses the physical network", "Mirror at the virtual switch or capture on the hosts"),
        ),
        real="""The design is owned jointly: network builds taps and mirrors in code (Ansible for switch sessions, Terraform for cloud traffic mirroring), security runs sensors and the SIEM, privacy and legal set purpose and retention, and access is granted through the IdP with multi-factor authentication and full audit. Sensor health (drops, disk, clock) is monitored in Prometheus like any production service. East-west traffic in virtualised and Kubernetes environments needs virtual switch mirroring or eBPF based tools. Review the design when link speeds or topology change, or blind spots appear quietly.""",
        quiz=(
            ("Why prefer a tap over a mirror port on a busy link?", "A tap copies the link without depending on switch capacity", ("A tap decrypts traffic", "A tap stores the packets itself", "A mirror cannot copy frames"), "Mirrors can drop under load."),
            ("Average rate is 800 Mbit/s. About how much storage per day?", "About 8.6 TB", ("About 1 TB", "About 69 TB", "About 800 GB"), "100 MB/s x 86,400 s."),
            ("Why keep metadata longer than full packets?", "It is far smaller and still supports investigation", ("Full packets cannot be stored at all", "Metadata contains passwords", "Packets expire by protocol"), "Cost and privacy both favour it."),
        ),
    ),
}

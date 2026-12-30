"""Wireshark lessons on captures written for them.  Every packet is simulated.

A task reads which packets the learner's own filters showed, which frame or stream was opened and what was recorded."""
from __future__ import annotations

from apps.vmware_sim.wireshark_captures import Cap

from ..lesson_consoles_depth import world
from .track_kit import engine_state, lesson, see, task

_C = "storage-wireshark"


def _capture(slug: str, addresses: tuple, script):
    cap = Cap()
    cap.macs.update({ip: "00:50:56:{:02x}:{:02x}:{:02x}".format(*(int(part) for part in ip.split(".")[1:])) for ip in addresses})
    script(cap)
    return cap.finish(slug)


def _install(key: str, capture):
    def build(state):
        payloads = {}
        for packet in capture.pkts:
            turns, stream = capture.payloads.get(packet["stream_id"]), packet["fields"].get("tcp.stream")
            if turns and stream is not None:
                payloads[str(stream)] = turns
        state["all_packets"] = [dict(packet, fields=dict(packet["fields"])) for packet in capture.pkts]
        state["payloads"] = payloads
    world(key)(build)
    return ((_C, key),)


def _frames(capture, test) -> list:
    return [p["no"] for p in capture.pkts if test(p, p["fields"])]


def _state(env):
    return engine_state(env, _C)


def _shown(frames: list, why: str):
    """One of the learner's display filters showed exactly these frames."""
    def check(env):
        return any(view["frames"] == frames for view in _state(env).get("views") or []), why
    return check


def _selected(frame: int, why: str):
    def check(env):
        return _state(env).get("selected_packet") == frame, why
    return check


def _followed(stream: int, why: str):
    def check(env):
        return stream in (_state(env).get("follows") or []), why
    return check


def _conversations_opened(env):
    return any(s.get("kind") == "conversations" for s in _state(env).get("stats_log") or []), "Open the conversations table first."


def _recorded(values: dict, *needs):
    """The findings are right and the evidence behind them was looked at on this capture."""
    def check(env):
        for need in needs:
            done, detail = need(env)
            if not done:
                return False, detail
        found = _state(env).get("findings") or {}
        wrong = [key for key, value in values.items() if str(found.get(key, "")).lower() != value.lower()]
        return not wrong, f"Record or correct: {', '.join(wrong)}."
    return check


_NOTE = " The capture is simulated, and `ws` is this lesson's stand-in for the Wireshark window, not a real command."


# =========================================================================== beginner
def _talkers(cap):
    me, files, printer, web, dns = "10.40.1.20", "10.40.1.5", "10.40.1.9", "10.40.1.30", "10.40.1.1"
    cap.dns_query(0.0, me, 53100, dns, "files.corp.example", 0x1a01)
    cap.dns_response(0.004, dns, me, 53100, "files.corp.example", 0x1a01, answers=(files,))
    share = cap.conn(me, 50210, files, 445)
    share.hs(0.01, rtt=0.002)
    share.data(0.02, "c", 180)
    for i in range(7):
        share.data(0.03 + i * 0.01, "s", 1400)
        share.ack(0.034 + i * 0.01, "c")
    job = cap.conn(me, 50211, printer, 9100)
    job.hs(0.2, rtt=0.003)
    job.data(0.21, "c", 600)
    job.ack(0.214, "s")
    page = cap.conn(me, 50212, web, 80)
    page.hs(0.4, rtt=0.002)
    page.http(0.41, "GET", "/news", "intranet.corp.example", 200, body="<h1>News</h1>")


_TALK = _capture("storage-talkers", ("10.40.1.20", "10.40.1.5", "10.40.1.9", "10.40.1.30", "10.40.1.1"), _talkers)
_TALK_SHARE = _frames(_TALK, lambda p, f: f.get("tcp.stream") == 0)

TALKERS = lesson(
    "wireshark-who-is-talking", "Wireshark", "beginner", "Who is using the network?",
    "Summarise a capture by conversation, find the biggest one and narrow the list to it.",
    "A conversation is all the traffic between two ends. Counting bytes per conversation shows who is busy.",
    "An itemised phone bill: the longest calls stand out without listening to any of them.",
    "When someone says the network is slow, the first question is who is filling it.",
    ["conversation | traffic between two address and port pairs", "tcp.stream | Wireshark's number for one TCP conversation",
     "bytes | how much data crossed", "port | hints at the kind of service"],
    "flowchart LR\n  pc[\"laptop 10.40.1.20\"] --> share[\"file server :445\"]\n  pc --> printer[\":9100\"]\n  pc --> web[\":80\"]",
    ["Conversations table | totals per pair | reading thousands of rows", "display filter | shows one pair | mixed traffic",
     "port number | suggests the application | anonymous numbers"],
    ["Table is huge | sort by bytes | start at the top", "Filter shows nothing | check the stream number | read it from the table",
     "Unknown address | resolve it in DNS or inventory | ask its owner"],
    "Say how much was sent, between which two machines and on which port; that is something a team can act on." + _NOTE,
    (see("list", "Look at the capture", "List every packet.", ["ws show"], how="Several different destinations appear."),
     see("totals", "Total the conversations", "Open the TCP conversations.", ["ws conversations tcp"], how="Compare the bytes column."),
     task("only", "Show the biggest one", "Display only the packets of the conversation with the most bytes.",
          _shown(_TALK_SHARE, "Filter to the busiest conversation only (its stream number or its server's address)."),
          ["ws filter tcp.stream == 0"], ["The table has a stream column.", "tcp.stream == N"]),
     task("name", "Record the server", "Record top_server: the address receiving the busiest conversation.",
          _recorded({"top_server": "10.40.1.5"}, _conversations_opened),
          ["ws finding top_server=10.40.1.5"], ["ws finding name=value"])),
    ("Which view answers 'who sends the most' fastest?",
     ["Packet details", "Statistics, Conversations", "The hex pane", "Expert info"], 1, "It adds the bytes up per pair."),
    consoles=_install("storage-ws-talkers", _TALK), minutes=15)


def _handshakes(cap):
    me, app = "10.40.2.15", "10.40.2.10"
    good = cap.conn(me, 51000, app, 443)
    good.hs(0.0, rtt=0.004)
    good.data(0.02, "c", 300)
    good.data(0.05, "s", 900)
    good.ack(0.052, "c")
    good.fin(0.1, "c")
    good.fin(0.11, "s")
    refused = cap.conn(me, 51001, app, 8080)
    refused.syn(0.5)
    refused.nxt = {"c": 1, "s": 0}
    refused.rst(0.504, "s")
    silent = cap.conn(me, 51002, app, 8443)
    silent.syn(1.0)
    silent.syn(2.0)
    silent.syn(4.0)


_HAND = _capture("storage-handshakes", ("10.40.2.15", "10.40.2.10"), _handshakes)
_HAND_SYN = _frames(_HAND, lambda p, f: "SYN" in p["tcp_flags"] and "ACK" not in p["tcp_flags"])
_HAND_RST = _frames(_HAND, lambda p, f: "RST" in p["tcp_flags"])

HANDSHAKE = lesson(
    "wireshark-connection-outcomes", "Wireshark", "beginner", "Connected, refused or ignored",
    "Read the TCP handshake and tell a working port from a refusing one and a silent one.",
    "A TCP connection starts with SYN, is answered with SYN-ACK and confirmed with ACK. A refusal is a reset; silence is nothing at all.",
    "Phoning someone: they pick up, the line says the number is not in service, or it just keeps ringing.",
    "Those three outcomes send you to three different teams.",
    ["SYN | request to connect", "SYN-ACK | yes, go ahead", "RST | refused or aborted", "retransmission | the same packet sent again"],
    "sequenceDiagram\n  participant C as client\n  participant S as server\n  C->>S: SYN :443\n  S->>C: SYN-ACK\n  C->>S: SYN :8080\n  S->>C: RST\n  C->>S: SYN :8443 (no answer)",
    ["flags | say what each segment does | guessing from sizes", "reset | the host is reachable | blaming the network",
     "repeated SYN | nothing came back | blaming the application"],
    ["Reset at once | is the service listening | start it or fix the port", "SYN repeated | firewall or routing | check the path",
     "Handshake fine but no data | the application | look above TCP"],
    "Quote the frame numbers in the ticket so the next person sees the same thing." + _NOTE,
    (see("list", "Read the attempts", "List the capture and follow the client's three attempts.", ["ws show"],
         how="Three destination ports."),
     task("syn", "Only the attempts", "Show only segments that start a connection (SYN without ACK).",
          _shown(_HAND_SYN, "Show SYN set and ACK not set."),
          ["ws filter 'tcp.flags.syn == 1 && tcp.flags.ack == 0'"], ["tcp.flags.syn and tcp.flags.ack are 0 or 1.", "Join with &&."]),
     task("rst", "Find the refusal", "Show only reset segments.", _shown(_HAND_RST, "Filter on the reset flag."),
          ["ws filter tcp.flags.reset == 1"], ["The flag is tcp.flags.reset."]),
     task("record", "Record the outcomes", "Record refused_port and silent_port.",
          _recorded({"refused_port": "8080", "silent_port": "8443"}, _shown(_HAND_SYN, "Look at the connection attempts first."),
                    _shown(_HAND_RST, "Look at the resets first.")),
          ["ws finding refused_port=8080 silent_port=8443"], ["Which attempt was reset, and which was only repeated?"])),
    ("The client sends SYN three times and hears nothing. What is most likely?",
     ["The port is open", "Something is dropping the packets on the way", "The server refused", "TLS failed"], 1,
     "A refusal would have come back as a reset."),
    consoles=_install("storage-ws-handshakes", _HAND), minutes=15)


# =========================================================================== intermediate
def _lossy(cap):
    me = "10.40.3.12"
    for index, (server, lost) in enumerate((("10.40.3.50", ()), ("10.40.3.60", (1, 3, 4)))):
        base = index * 2.0
        conn = cap.conn(me, 52000 + index, server, 80)
        conn.hs(base, rtt=0.005)
        conn.data(base + 0.01, "c", 160)
        at = base + 0.02
        for i in range(6):
            sent = conn.data(at, "s", 1400)
            if i in lost:
                at += 0.25
                conn.data(at, "s", 1400, seq=sent)
            conn.ack(at + 0.006, "c")
            at += 0.02


_LOSS = _capture("storage-loss", ("10.40.3.12", "10.40.3.50", "10.40.3.60"), _lossy)
_LOSS_FRAMES = _frames(_LOSS, lambda p, f: f.get("tcp.analysis.retransmission"))

RETRANSMIT = lesson(
    "wireshark-find-retransmissions", "Wireshark", "intermediate", "One download mirror is slow",
    "Use TCP analysis to find retransmitted data and show which server's path loses packets.",
    "When an acknowledgement does not arrive in time, TCP sends the data again. Wireshark marks those repeats.",
    "A courier redelivering parcels that were never signed for: the street with the repeats has the problem.",
    "Loss turns a fast link into a slow download, and a ping may not show it.",
    ["retransmission | data sent a second time", "tcp.analysis | Wireshark's notes on sequence numbers", "packet loss | data that never arrived",
     "conversation | one client and server pair"],
    "flowchart LR\n  pc --> m1[\"mirror .50: clean\"]\n  pc --> m2[\"mirror .60: data repeated\"]",
    ["sequence numbers | let TCP spot missing data | silent corruption", "analysis flags | point at the repeats | reading numbers by hand",
     "comparison | isolates one path | blaming the whole network"],
    ["Retransmissions to one server | that path or host | check its link and errors", "Retransmissions everywhere | the client's link | check there first",
     "Duplicate ACKs | a gap at the receiver | find where loss happens"],
    "Capture near both ends when you can: it shows on which side of a device the packet disappears." + _NOTE,
    (see("list", "Read the two downloads", "List the capture.", ["ws show"], how="Some rows carry a note in brackets."),
     task("retrans", "Only the repeats", "Show only retransmitted segments.", _shown(_LOSS_FRAMES, "Filter on the TCP analysis retransmission field."),
          ["ws filter tcp.analysis.retransmission"], ["The field starts with tcp.analysis."]),
     task("open", "Open the first repeat", "Select the first retransmitted frame and read its details.",
          _selected(_LOSS_FRAMES[0], "Select the first frame your filter showed."),
          [f"ws select {_LOSS_FRAMES[0]}"], ["ws select FRAME"]),
     task("which", "Name the server", "Record lossy_server.",
          _recorded({"lossy_server": "10.40.3.60"}, _shown(_LOSS_FRAMES, "Show the retransmissions first.")),
          ["ws finding lossy_server=10.40.3.60"], ["Which address sent the repeated data?"])),
    ("What makes TCP retransmit?",
     ["A DNS failure", "No acknowledgement arrived for data in time, or duplicate ACKs signalled a gap", "A closed window", "A new connection"], 1,
     "TCP resends what it cannot confirm."),
    consoles=_install("storage-ws-loss", _LOSS), minutes=20)


def _errors(cap):
    me, api = "10.40.4.15", "10.40.4.80"
    for index, (uri, status, body) in enumerate((
            ("/health", 200, "ok"),
            ("/orders", 500, "ConfigError: environment variable DB_HOST is not set"),
            ("/products", 200, "[]"))):
        conn = cap.conn(me, 53000 + index, api, 80)
        conn.hs(index * 0.5, rtt=0.003)
        conn.http(index * 0.5 + 0.01, "GET", uri, "api.corp.example", status, body=body, ctype="text/plain")


_ERR = _capture("storage-errors", ("10.40.4.15", "10.40.4.80"), _errors)
_ERR_FRAMES = _frames(_ERR, lambda p, f: f.get("http.response.code", 0) >= 500)

FOLLOW = lesson(
    "wireshark-follow-a-server-error", "Wireshark", "intermediate", "The API says 500: read what it said",
    "Filter to the failed response, follow its stream and read the server's own explanation.",
    "Follow TCP Stream puts the pieces of one conversation back together as text.",
    "Putting the torn pages of one letter back in order.",
    "A status code says that something failed; the body often says why.",
    ["status code | the server's verdict on a request", "stream | one TCP conversation", "body | the content of the response",
     "environment variable | a setting given to a program"],
    "flowchart LR\n  client -->|GET /orders| api\n  api -->|500 and a message| client",
    ["response filter | finds the failures | scrolling", "Follow Stream | the readable exchange | single fragments",
     "body | the cause in words | guessing"],
    ["500 | follow the stream and read the server log | fix the cause", "502 or 503 | a proxy or the backend | check the backend",
     "Body unreadable | it is encrypted or compressed | read the server log instead"],
    "Error bodies that reveal configuration names help you and also attackers; production APIs should log them, not return them." + _NOTE,
    (see("requests", "See what was asked", "Show the HTTP requests.", ["ws filter http.request"], how="Three paths."),
     task("failed", "Find the failure", "Show only responses with a server error.",
          _shown(_ERR_FRAMES, "Show responses with status 500 or higher."),
          ["ws filter 'http.response.code >= 500'"], ["Compare http.response.code with >=."]),
     task("follow", "Read the exchange", "Follow the TCP stream of that response.", _followed(1, "Follow the failing request's stream."),
          ["ws follow 1"], ["Streams are numbered from 0 in the order they started.", "ws conversations tcp lists them."]),
     task("record", "Record the cause", "Record failing_uri and missing_setting.",
          _recorded({"failing_uri": "/orders", "missing_setting": "DB_HOST"}, _followed(1, "Read the failing stream first.")),
          ["ws finding failing_uri=/orders missing_setting=DB_HOST"], ["The body names the setting."])),
    ("What does a 500 status mean?",
     ["The client asked badly", "The server failed while handling the request", "Not found", "Login required"], 1,
     "5xx codes are the server's side."),
    consoles=_install("storage-ws-errors", _ERR), minutes=20)


# =========================================================================== advanced
def _slow(cap):
    me, api = "10.40.5.15", "10.40.5.80"
    for index, (uri, took) in enumerate((("/status", 0.02), ("/report", 3.4), ("/users", 0.03))):
        conn = cap.conn(me, 54000 + index, api, 80)
        conn.hs(index * 5.0, rtt=0.002)
        conn.http(index * 5.0 + 0.01, "GET", uri, "app.corp.example", 200, body="{}", rt=took, ctype="application/json")


_SLOW = _capture("storage-slow", ("10.40.5.15", "10.40.5.80"), _slow)
_SLOW_HTTP = _frames(_SLOW, lambda p, f: f.get("http.time", 0) > 1)
_SLOW_SYN = _frames(_SLOW, lambda p, f: f.get("tcp.stream") == 1 and "SYN" in p["tcp_flags"])

SLOW = lesson(
    "wireshark-slow-server-or-network", "Wireshark", "advanced", "Slow server or slow network?",
    "Compare the handshake round trip with the time the server took to answer.",
    "The handshake is answered by the operating system almost at once, so its delay is the network. The extra wait for a reply is the application.",
    "The shop door opens immediately, but the order takes ten minutes: the road is fine, the kitchen is slow.",
    "Without this split, network and application teams blame each other.",
    ["round trip time | there and back once", "http.time | request to response", "server think time | http.time minus the round trip",
     "handshake | SYN and SYN-ACK"],
    "sequenceDiagram\n  participant C as client\n  participant S as server\n  C->>S: SYN\n  S->>C: SYN-ACK (2 ms)\n  C->>S: GET /report\n  Note right of S: seconds of work\n  S->>C: 200 OK",
    ["handshake timing | measures the path | no baseline", "http.time | finds slow requests | reading timestamps",
     "per-stream filter | keeps one request together | mixing requests"],
    ["Handshake slow too | the path | check routing and links", "Handshake fast, reply slow | the server or its database | profile the request",
     "Gaps inside the reply | loss or small window | look at TCP analysis"],
    "Give the application team the exact request and the server time; it is far more useful than 'the app is slow'." + _NOTE,
    (see("list", "Read the requests", "List the capture and look at the time column.", ["ws show"], how="One reply comes much later."),
     task("slow", "Find the slow reply", "Show only responses that took more than one second.",
          _shown(_SLOW_HTTP, "Use the response time field with a threshold of 1 second."),
          ["ws filter 'http.time > 1'"], ["http.time is in seconds."]),
     task("handshake", "Measure the path", "Show only the SYN and SYN-ACK of that request's stream.",
          _shown(_SLOW_SYN, "Show the two SYN segments of the slow request's TCP stream."),
          ["ws filter 'tcp.stream == 1 && tcp.flags.syn == 1'"], ["Combine tcp.stream with the SYN flag."]),
     task("verdict", "Give the verdict", "Record slow_uri and delay_in (server or network).",
          _recorded({"slow_uri": "/report", "delay_in": "server"}, _shown(_SLOW_HTTP, "Find the slow reply first."),
                    _shown(_SLOW_SYN, "Measure the handshake first.")),
          ["ws finding slow_uri=/report delay_in=server"], ["2 ms to connect, seconds to answer."])),
    ("The handshake takes 2 ms and the reply 3 s. Where is the time?",
     ["In the network", "In the server's processing", "In DNS", "In the client's ARP cache"], 1,
     "The path was just measured at 2 ms."),
    consoles=_install("storage-ws-slow", _SLOW), minutes=20)


def _window(cap):
    backup, me = "10.40.6.7", "10.40.6.20"
    conn = cap.conn(me, 55000, backup, 873)
    conn.hs(0.0, rtt=0.002)
    conn.data(0.01, "c", 90)
    conn.data(0.02, "s", 1400)
    conn.ack(0.022, "c", win=2800)
    conn.data(0.03, "s", 1400)
    conn.ack(0.032, "c", win=1400)
    conn.data(0.04, "s", 1400)
    conn.ack(0.042, "c", win=0)
    conn.ack(6.0, "c", win=64240)
    conn.data(6.01, "s", 1400)
    conn.ack(6.012, "c")


_WIN = _capture("storage-window", ("10.40.6.7", "10.40.6.20"), _window)
_WIN_ZERO = _frames(_WIN, lambda p, f: f.get("tcp.analysis.zero_window"))
_WIN_UPDATE = _frames(_WIN, lambda p, f: f.get("tcp.analysis.window_update"))

ZERO_WINDOW = lesson(
    "wireshark-receiver-window-closed", "Wireshark", "advanced", "A restore stalls for six seconds",
    "Find the zero window, see how long the transfer stood still and say which side stopped it.",
    "Each side advertises how much more it can accept. A window of zero means stop: my buffer is full.",
    "A full letterbox: the postman cannot deliver until someone empties it.",
    "It looks like a network stall but the receiver asked for it, usually because its disk or program cannot keep up.",
    ["receive window | free buffer space", "zero window | no more data please", "window update | space again", "receiver | the side taking the data"],
    "sequenceDiagram\n  participant B as backup server\n  participant H as host\n  B->>H: data\n  H->>B: ACK win=0\n  Note over B,H: transfer waits\n  H->>B: window update",
    ["window size | flow control | buffers overflow", "zero window note | marks the stall | reading every window", "timestamps | length of the stall | no measure"],
    ["ZeroWindow from the receiver | check its CPU and disk | fix the slow consumer", "No window updates | the program stopped reading | check the process",
     "Small but not zero | tuning | check buffer settings"],
    "Show the two timestamps: a measured stall ends the argument about the network." + _NOTE,
    (see("list", "Read the transfer", "List the capture and watch the time column.", ["ws show"], how="There is a long gap."),
     task("zero", "Find the closed window", "Show the zero window frames.", _shown(_WIN_ZERO, "Use the TCP analysis zero window field."),
          ["ws filter tcp.analysis.zero_window"], ["tcp.analysis.zero_window"]),
     task("update", "Find the reopening", "Show the frame where space became available again.",
          _shown(_WIN_UPDATE, "Use the TCP analysis window update field."),
          ["ws filter tcp.analysis.window_update"], ["It is also a tcp.analysis field."]),
     task("who", "Name the side that stalled", "Record stalled_side as the IP address that closed its window.",
          _recorded({"stalled_side": "10.40.6.20"}, _shown(_WIN_ZERO, "Find the zero window first."),
                    _shown(_WIN_UPDATE, "Find the reopening first.")),
          ["ws finding stalled_side=10.40.6.20"], ["Who sent the zero window?"])),
    ("A host advertises a zero window. What should you investigate?",
     ["The sender's firewall", "Why the receiving host or program is not reading", "DNS", "The switch VLAN"], 1,
     "The receiver controls its window."),
    consoles=_install("storage-ws-window", _WIN), minutes=20)


# =========================================================================== production
_CLIENT_MAC = "3c:52:82:1f:00:44"


def _dhcp(cap):
    good, rogue, everyone = "10.40.7.1", "10.40.7.66", "255.255.255.255"
    cap.dhcp(0.0, 1, _CLIENT_MAC, 0x5150, "0.0.0.0", everyone)
    cap.dhcp(0.004, 2, _CLIENT_MAC, 0x5150, rogue, everyone, server_id=rogue, yiaddr="10.40.7.201")
    cap.dhcp(0.012, 2, _CLIENT_MAC, 0x5150, good, everyone, server_id=good, yiaddr="10.40.7.101")
    cap.dhcp(0.02, 3, _CLIENT_MAC, 0x5150, "0.0.0.0", everyone, server_id=rogue, requested="10.40.7.201")
    cap.dhcp(0.03, 5, _CLIENT_MAC, 0x5150, rogue, everyone, server_id=rogue, yiaddr="10.40.7.201")


_DHCP = _capture("storage-dhcp", ("10.40.7.1", "10.40.7.66"), _dhcp)
_DHCP_OFFERS = _frames(_DHCP, lambda p, f: f.get("dhcp.option.dhcp") == 2)
_DHCP_ROGUE = _frames(_DHCP, lambda p, f: f.get("dhcp.option.dhcp") == 2 and p["src"] == "10.40.7.66")[0]

DHCP = lesson(
    "wireshark-rogue-dhcp-server", "Wireshark", "production", "A second DHCP server on the office network",
    "Show the offers, identify the unauthorised server and record the hardware address to trace.",
    "A new device asks the whole network for an address. Whoever offers first usually wins.",
    "A stranger in a hi-vis jacket directing cars before the real attendant arrives.",
    "A rogue server can hand out its own gateway and DNS, putting itself in the middle of everything.",
    ["DHCP Discover | who can give me an address?", "Offer | here is one", "server identifier | which server is offering",
     "DHCP snooping | switch feature that blocks unknown servers"],
    "flowchart LR\n  pc[\"new laptop\"] -->|Discover| lan\n  lan --> good[\"10.40.7.1 (approved)\"]\n  lan --> rogue[\"10.40.7.66 (unknown)\"]",
    ["offer filter | lists every server that answered | one server hides another", "hardware address | finds the switch port | only an IP to chase",
     "snooping | stops the rogue | it happens again"],
    ["Wrong gateway on some PCs | compare DHCP offers | remove the rogue", "Two offers per discover | a second server | trace its MAC",
     "Problem returns | no snooping | enable it on access switches"],
    "The approved server here is 10.40.7.1. Contain the port first, then renew the affected clients' leases." + _NOTE,
    (see("dhcp", "Read the exchange", "Show the DHCP traffic.", ["ws filter dhcp"], how="Count the offers."),
     task("offers", "Only the offers", "Show only DHCP Offer messages.", _shown(_DHCP_OFFERS, "DHCP message type 2 is Offer."),
          ["ws filter dhcp.option.dhcp == 2"], ["The field is dhcp.option.dhcp."]),
     task("open", "Open the unauthorised offer", "Select the offer that did not come from 10.40.7.1 and read its Ethernet source.",
          _selected(_DHCP_ROGUE, "Select the offer from the unknown server."),
          [f"ws select {_DHCP_ROGUE}"], ["ws select FRAME"]),
     task("record", "Record the culprit", "Record rogue_ip and rogue_mac.",
          _recorded({"rogue_ip": "10.40.7.66", "rogue_mac": "00:50:56:28:07:42"}, _shown(_DHCP_OFFERS, "List the offers first."),
                    _selected(_DHCP_ROGUE, "Open the unauthorised offer first.")),
          ["ws finding rogue_ip=10.40.7.66 rogue_mac=00:50:56:28:07:42"], ["The MAC is on the Ethernet II line."])),
    ("Which control stops a rogue DHCP server from answering clients?",
     ["DHCP snooping on the switch", "A longer lease", "Disabling ARP", "A second real server"], 0,
     "Snooping allows offers only from trusted ports."),
    consoles=_install("storage-ws-dhcp", _DHCP), minutes=20)


def _tls(cap):
    server = "10.40.8.40"
    modern = cap.conn("10.40.8.21", 56000, server, 443)
    modern.hs(0.0, rtt=0.003)
    modern.tls(0.01, "c", 320, "Client Hello (SNI=pay.corp.example)", fields={"tls.handshake.type": 1, "tls.handshake.version": 0x0303})
    modern.tls(0.02, "s", 1200, "Server Hello, Certificate", fields={"tls.handshake.type": 2, "tls.handshake.version": 0x0303})
    modern.tls(0.03, "c", 120, "Application Data")
    modern.ack(0.033, "s")
    old = cap.conn("10.40.8.22", 56001, server, 443)
    old.hs(1.0, rtt=0.003)
    old.tls(1.01, "c", 140, "Client Hello (SNI=pay.corp.example)", version="TLSv1",
            fields={"tls.handshake.type": 1, "tls.handshake.version": 0x0301})
    old.tls(1.02, "s", 7, "Alert (Level: Fatal, Description: Protocol Version)", version="TLSv1",
            fields={"tls.alert_message": True, "tls.alert_message.level": 2, "tls.alert_message.desc": 70})
    old.fin(1.03, "s")


_TLS = _capture("storage-tls", ("10.40.8.21", "10.40.8.22", "10.40.8.40"), _tls)
_TLS_ALERT = _frames(_TLS, lambda p, f: f.get("tls.alert_message"))
_TLS_HELLO = _frames(_TLS, lambda p, f: f.get("tls.handshake.type") == 1)
_TLS_BAD = _frames(_TLS, lambda p, f: f.get("tls.handshake.type") == 1 and p["src"] == "10.40.8.22")[0]

TLS_FAIL = lesson(
    "wireshark-tls-version-rejected", "Wireshark", "production", "One till cannot reach the payment service",
    "Find the TLS alert, compare the Client Hellos and prove the failing client offers an old protocol version.",
    "Before encryption starts, client and server agree on a version in the open. A server refuses with an alert.",
    "Two people trying to agree on a language before talking.",
    "After a server is hardened, old clients fail with vague errors; the capture names the reason.",
    ["Client Hello | the client's offer", "alert | why the handshake ended", "protocol version | TLS 1.0, 1.2, 1.3", "fatal | the connection is closed"],
    "sequenceDiagram\n  participant T as old till\n  participant S as server\n  T->>S: Client Hello (TLS 1.0)\n  S->>T: Alert: protocol version",
    ["alert filter | finds refusals | guessing at certificates", "Client Hello | shows what was offered | blaming the server",
     "comparison with a good client | proves the difference | opinion"],
    ["protocol_version alert | client too old | upgrade the client", "unknown_ca alert | client does not trust the issuer | install the chain",
     "No alert, just reset | a device in the path | capture both sides"],
    "Do not re-enable TLS 1.0 to fix one till; upgrade it, and list other clients still offering old versions." + _NOTE,
    (see("list", "Read both clients", "List the capture.", ["ws show"], how="One handshake completes, one does not."),
     task("alert", "Find the refusal", "Show only TLS alerts.", _shown(_TLS_ALERT, "Filter on the TLS alert message."),
          ["ws filter tls.alert_message"], ["tls.alert_message"]),
     task("hellos", "Compare the offers", "Show only the Client Hello messages.", _shown(_TLS_HELLO, "Client Hello is handshake type 1."),
          ["ws filter tls.handshake.type == 1"], ["tls.handshake.type"]),
     task("open", "Read the failing offer", "Select the Client Hello of the client that was refused.",
          _selected(_TLS_BAD, "Select the refused client's Client Hello."), [f"ws select {_TLS_BAD}"], ["ws select FRAME"]),
     task("record", "Record the proof", "Record failing_client and offered (the TLS version, for example TLSv1.2).",
          _recorded({"failing_client": "10.40.8.22", "offered": "TLSv1.0"}, _shown(_TLS_ALERT, "Find the alert first."),
                    _selected(_TLS_BAD, "Open the refused Client Hello first.")),
          ["ws finding failing_client=10.40.8.22 offered=TLSv1.0"], ["0x0301 (769) is TLS 1.0."])),
    ("Why compare with a client that works?",
     ["To copy its certificate", "The difference between the two offers points at the cause", "To slow the server", "It is required by TCP"], 1,
     "Same server, different result: compare what was sent."),
    consoles=_install("storage-ws-tls", _TLS), minutes=20)


LESSONS = (TALKERS, HANDSHAKE, RETRANSMIT, FOLLOW, SLOW, ZERO_WINDOW, DHCP, TLS_FAIL)
ANSWER_ONLY = (
    ("wireshark-who-is-talking", "name", ["ws finding top_server=10.40.1.5"]),
    ("wireshark-connection-outcomes", "record", ["ws finding refused_port=8080 silent_port=8443"]),
    ("wireshark-find-retransmissions", "which", ["ws finding lossy_server=10.40.3.60"]),
    ("wireshark-follow-a-server-error", "record", ["ws finding failing_uri=/orders missing_setting=DB_HOST"]),
    ("wireshark-slow-server-or-network", "verdict", ["ws finding slow_uri=/report delay_in=server"]),
    ("wireshark-receiver-window-closed", "who", ["ws finding stalled_side=10.40.6.20"]),
    ("wireshark-rogue-dhcp-server", "record", ["ws finding rogue_ip=10.40.7.66 rogue_mac=00:50:56:28:07:42"]),
    ("wireshark-tls-version-rejected", "record", ["ws finding failing_client=10.40.8.22 offered=TLSv1.0"]),
)

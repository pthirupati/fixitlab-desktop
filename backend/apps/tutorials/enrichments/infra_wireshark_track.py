"""Wireshark track: reading captures, DNS failures, ARP spoofing and cleartext logins."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-wireshark-first-capture": Entry(
        explain="""A capture is a timed list of frames as one network interface saw them. Everything you conclude is limited by where that interface was.

#### Reading one frame

Wireshark decodes a frame as nested layers: Ethernet (MAC addresses), IP (source, destination, TTL), TCP or UDP (ports, flags, sequence numbers), then the application protocol. The list pane summarises; the detail pane shows each field; the field name at the bottom of the window is what you type in a display filter.

#### Two filter languages

A **capture filter** (`-f`, BPF syntax such as `tcp port 80`) decides what is recorded, and what it excludes is gone. A **display filter** (`-Y`, such as `tcp.port == 80`) only hides packets. While learning, or when you do not yet know the cause, capture broadly and filter on screen.

#### Questions to ask in order

Who is talking (Statistics, Conversations)? Which protocols (Protocol Hierarchy)? Did connections open (SYN, then SYN/ACK)? Did the request leave and a response return? How long between them? Follow Stream reassembles one conversation so you read it as the application did.

Run the live capture with the least privilege: on Linux, grant capture rights to `dumpcap` through a group instead of running the whole graphical program as root, since protocol decoders process untrusted input. Treat the file as sensitive, because it can contain credentials and personal data.""",
        diagram="""client NIC ----> switch ----> server NIC
    |                              |
 capture here: client view     capture here: server view
frame: [Ethernet][IP][TCP][HTTP]
          MACs    IPs ports   request/response""",
        example="""A user says the intranet page "sometimes errors". A two minute capture on the client while reproducing it gives 3,000 frames. Filtering `http.response.code >= 500` leaves two, both 503. Following one stream shows the response came from the load balancer's address within 2 ms of the request, too fast for the application to have done any work: the balancer had no healthy backend. That sends the ticket to the right team with evidence.

Illustrative output (not captured from a live system):

```bash
$ tshark -r page.pcapng -Y 'http.response.code >= 500' -T fields -e frame.number -e ip.src -e http.response.code -e http.time
412	10.0.0.20	503	0.002114000
2290	10.0.0.20	503	0.001987000
$ capinfos -c -u page.pcapng
Number of packets:   3,012
Capture duration:    118.4 seconds
```

With HTTPS the response code is encrypted, and you would see only the handshake and packet timing unless you decrypt with keys you are entitled to use.""",
        commands="""tshark -D                                           # list capture interfaces
sudo tcpdump -ni eth0 -s 0 -w page.pcap host 10.0.0.20      # record full packets for one peer
tshark -r page.pcap -q -z io,phs                     # which protocols are present
tshark -r page.pcap -q -z conv,tcp                   # who talked to whom and how much
tshark -r page.pcap -Y 'tcp.flags.reset == 1'        # connections torn down abruptly
tshark -r page.pcap -q -z follow,tcp,ascii,0         # read the first TCP stream""",
        failures=(
            ("You don't have permission to capture on that device", "Group membership and dumpcap capabilities", "Add the user to the capture group rather than running the GUI as root"),
            ("Capture shows no traffic for the problem", "Chosen interface and whether traffic takes another path", "Capture on the interface the route actually uses"),
            ("Packets far larger than the MTU appear", "Offload settings on the capturing host", "Treat them as offload artefacts or capture elsewhere on the path"),
            ("Display filter turns red and does nothing", "Field name and operator syntax", "Use the display filter field name, not capture filter syntax"),
        ),
        real="""Packet capture is the arbiter when application, network and security teams each see something different. It is used sparingly and deliberately: a ticket records why, where and for how long, files go to restricted storage and are deleted on schedule. Day to day, metrics (Prometheus), logs and flow records say where to look; the capture answers what exactly was sent. In Kubernetes you capture inside the pod's network namespace with an ephemeral debug container, and in cloud networks with host captures or the provider's traffic mirroring. Developers are often given a sanitised extract, not the raw file.""",
        quiz=(
            ("What is lost when you use a capture filter?", "Packets that do not match are never recorded", ("Matching packets lose their payload", "Timestamps are removed", "Nothing, they are only hidden"), "A display filter is the reversible one."),
            ("An HTTP 503 arrives 2 ms after the request from the balancer address. What does the timing suggest?", "The balancer answered without reaching a working backend", ("The database query was slow", "The client DNS failed", "The capture dropped packets"), "No backend work fits in that time."),
            ("Why avoid running the whole analyzer as root?", "Decoders parse untrusted data", ("Root cannot open files", "Filters stop working", "Timestamps become wrong"), "Only the capture helper needs privilege."),
        ),
    ),
    "track-wireshark-dns-failures": Entry(
        explain=""""DNS is broken" covers different faults that look alike to users and completely different on the wire.

#### The reply code

A response carries an rcode. **NOERROR** (0) with answers is success; NOERROR with no answer records means the name exists but not that record type, for example no AAAA. **NXDOMAIN** (3) means the name does not exist, according to the server asked. **SERVFAIL** (2) means the server tried and could not: upstream unreachable or DNSSEC validation failure. **REFUSED** (5) means policy: this server will not answer you.

#### No reply at all

Queries with no response point at the server or the path: wrong address, firewall on UDP or TCP 53, process down. The client waits, then tries the next server, so users experience slowness rather than failure.

#### Traps

Search domains make one lookup become several, so NXDOMAIN entries for suffixed names can be normal. Negative answers are cached for a time taken from the zone's SOA, so a freshly created record can seem missing. Large answers are truncated (TC flag) and retried over TCP; a firewall allowing only UDP 53 breaks exactly those. Encrypted DNS (DoT on 853, DoH on 443) will not appear in a port 53 capture at all.

Group by server address first: which resolver gave which outcome is usually the whole diagnosis.""",
        diagram="""client --query--> internal resolver --> authoritative (internal zone)  NOERROR
client --query--> public resolver   (no internal zone)                NXDOMAIN
client --query--> dead resolver     (nothing comes back)              timeout -> retry""",
        example="""Laptops resolve internal names "half the time". The capture shows queries going to three resolvers. The internal one answers in milliseconds, a public one returns NXDOMAIN for `wiki.corp.example.com`, and a third never replies. NXDOMAIN is a valid answer, so the client accepts it and does not try elsewhere: listing a public resolver as a fallback for internal names is the bug. The DHCP scope is handing out all three.

Illustrative output (not captured from a live system):

```bash
$ tshark -r dns.pcap -Y 'dns.flags.response == 1 && dns.flags.rcode != 0' -T fields -e ip.src -e dns.qry.name -e dns.flags.rcode
203.0.113.53	wiki.corp.example.com	3
203.0.113.53	git.corp.example.com	3
$ tshark -r dns.pcap -Y 'dns.flags.response == 0 && !dns.response_in' -T fields -e ip.dst | sort | uniq -c
     14 10.0.0.99
```

The second filter lists queries that never got a matching response. Fix the DHCP option to hand out only internal resolvers, then capture again after lease renewal.""",
        commands="""tshark -r dns.pcap -Y 'dns.flags.rcode != 0' -T fields -e ip.src -e dns.qry.name -e dns.flags.rcode   # failures by server
tshark -r dns.pcap -Y 'dns.flags.response == 0 && !dns.response_in'   # queries never answered
tshark -r dns.pcap -Y 'dns.time > 0.5' -T fields -e ip.src -e dns.qry.name -e dns.time   # slow answers
dig @10.0.0.53 wiki.corp.example.com +noall +answer +comments   # ask one server directly
dig @10.0.0.53 example.com +tcp                                 # test TCP 53
resolvectl status                                               # configured resolvers on systemd-resolved hosts""",
        failures=(
            ("NXDOMAIN for an internal name", "Which server replied", "Point clients only at resolvers that serve the internal zone"),
            ("SERVFAIL for one domain", "Resolver logs and dig with +cd to disable DNSSEC validation", "Repair the zone's delegation or DNSSEC signatures"),
            ("Small lookups work and large ones time out", "TC flag followed by a blocked TCP connection", "Allow TCP port 53 between client and resolver"),
            ("New record still reported missing", "Negative caching time in the zone SOA", "Wait out the negative cache or flush the resolver cache"),
        ),
        real="""Resolvers are infrastructure for everything: Kubernetes CoreDNS forwards to them, Active Directory depends on SRV records, and certificate renewal fails when names do not resolve. Settings are distributed by DHCP and configuration management, so fix them there, not on one laptop. Zones are managed as code (Terraform for cloud DNS) with review. Monitoring queries each resolver separately with synthetic checks, because a list of three with one dead member looks healthy from a single test and slow to users. Query logs go to the SIEM, where bursts of NXDOMAIN can indicate malware.""",
        quiz=(
            ("A public resolver returns NXDOMAIN for an internal name. Why does the client stop there?", "NXDOMAIN is a valid answer, not a failure to retry", ("The client may only use one server", "UDP forbids retries", "The answer is cached forever"), "Fallback happens on no response or server failure."),
            ("What does SERVFAIL mean?", "The server could not complete the lookup", ("The name does not exist", "The client is not allowed", "The record type is absent"), "Upstream or validation problems cause it."),
            ("Why might DNS be missing from a port 53 capture?", "The client uses encrypted DNS", ("DNS uses ICMP", "Resolvers never reply on 53", "Captures exclude UDP"), "DoT and DoH use other ports."),
        ),
    ),
    "track-wireshark-arp-spoofing": Entry(
        explain="""ARP maps an IPv4 address to a MAC address on a local segment. A host broadcasts "who has 10.0.0.1?" and believes the reply. There is no authentication, and hosts also accept unsolicited updates, so a machine on the same segment can claim the gateway's address and receive traffic meant for it, then forward it on so nothing appears broken.

#### What it looks like

Two different MAC addresses claiming one IP, often with a stream of unsolicited replies repeating the claim to keep caches poisoned. Victims may see slightly higher latency, and TTLs or ICMP redirects may look odd.

Legitimate causes look similar: gateway redundancy (VRRP, HSRP) moving a virtual address, a cluster or keepalived failover, a replaced network card, or an accidental duplicate static address. So confirm which MAC **should** own the address from the router itself and the switch.

#### Response

Find the switch port from the MAC address table, shut it or quarantine it, preserve the capture, and consider credentials that crossed the network unencrypted during the window as exposed.

#### Prevention

Switches can inspect ARP (**Dynamic ARP Inspection**) against a table built by **DHCP snooping**, dropping forged replies. Port security limits MAC addresses per port, 802.1X controls who connects, and encrypted protocols make interception far less useful. ARP exists only within a broadcast domain, so smaller VLANs limit reach. IPv6 has the equivalent problem with neighbour discovery.""",
        diagram="""normal:   victim  ---------------------------> gateway 10.0.0.1 (aa:aa)
spoofed:  victim  --> attacker (de:ad) -----> gateway
                     "10.0.0.1 is at de:ad"  (unsolicited replies)
defence:  switch DHCP snooping table -> Dynamic ARP Inspection drops the lie""",
        example="""Wireshark flags "duplicate use of 10.0.0.1 detected". Before calling it an attack, check what owns the gateway address: the router's interface MAC is `00:11:22:33:44:01`. The second claimant is `de:ad:be:ef:00:66`, which is not a redundancy virtual MAC and sends replies nobody asked for, every second. The switch table places it on port Gi1/0/17. Shutting that port restores the victim's cache after it re-resolves.

Illustrative output (not captured from a live system):

```bash
$ tshark -r lan.pcap -Y 'arp.opcode == 2 && arp.src.proto_ipv4 == 10.0.0.1' -T fields -e arp.src.hw_mac | sort | uniq -c
     12 00:11:22:33:44:01
    240 de:ad:be:ef:00:66
$ ip neigh show 10.0.0.1
10.0.0.1 dev eth0 lladdr de:ad:be:ef:00:66 STALE
```

On a Cisco switch `show mac address-table address dead.beef.0066` gives the port. Record time, port and machine before reimaging anything, then enable DHCP snooping and ARP inspection on that VLAN in a tested change.""",
        commands="""tshark -r lan.pcap -Y 'arp.duplicate-address-detected'      # conflicts Wireshark noticed
tshark -r lan.pcap -Y 'arp.opcode == 2' -T fields -e arp.src.proto_ipv4 -e arp.src.hw_mac | sort | uniq -c   # who claims what
tshark -r lan.pcap -Y 'eth.addr == de:ad:be:ef:00:66'       # everything that adapter did
ip neigh                                                    # current cache on a Linux host
sudo ip neigh flush dev eth0                                # re-resolve after containment
# on the access switch (Cisco IOS)
show ip arp inspection
show ip dhcp snooping binding""",
        failures=(
            ("Duplicate IP address warning on a redundant gateway pair", "Whether the MAC is a VRRP or HSRP virtual address and failover logs", "Document it as expected failover and tune the alert"),
            ("Cache is poisoned again minutes after flushing", "Capture for continuing unsolicited replies", "Disable the offending switch port before clearing caches"),
            ("Legitimate hosts lose connectivity after enabling ARP inspection", "DHCP snooping bindings and statically addressed hosts", "Add ARP access list entries or trust settings for static hosts first"),
            ("Two servers configured with the same static address", "Inventory and address management records", "Assign a unique address and reserve it centrally"),
        ),
        real="""Detection usually comes from switch logs (ARP inspection drops), NAC or a network sensor sending to the SIEM, and the packet capture is the confirmation. The incident follows the security process: contain the port, preserve evidence, find the device owner, rotate anything sent in clear text, review how it connected. Network configuration is rolled out with Ansible so every access switch has the same snooping, inspection and port security settings, and drift is reported. Servers use static addresses that must be registered first, which is why address management and switch protections have to agree before enforcement is turned on.""",
        quiz=(
            ("Why does ARP spoofing work?", "Hosts accept ARP replies without authenticating them", ("ARP traffic is encrypted with a shared key", "Routers forward ARP across the internet", "DNS signs ARP entries"), "The protocol trusts whoever answers."),
            ("Which switch feature drops forged ARP replies?", "Dynamic ARP Inspection", ("Spanning tree", "Link aggregation", "Jumbo frames"), "It checks replies against trusted bindings."),
            ("Before declaring an attack on a duplicate address, what do you rule out?", "Gateway redundancy or a cluster failover moving the address", ("A slow DNS server", "A full disk on the client", "An expired certificate"), "Legitimate failover also moves addresses."),
        ),
    ),
    "track-wireshark-cleartext-logins": Entry(
        explain="""Protocols designed before encryption was routine send credentials readably: Telnet, FTP, HTTP (Basic authentication is only base64), POP3 and IMAP without TLS, LDAP simple bind without TLS, SNMP v1 and v2c community strings. Anyone who can see the packets can read them, whether through a compromised host, a mirrored port or an ARP spoofer.

#### Proving it responsibly

The goal is to show that the exposure exists and get it fixed, not to collect passwords. Use a test account where possible, capture only the relevant server and port, record the frame numbers and protocol, and redact the secret in the report. If a real password appears, treat it as compromised and have it changed. Store the capture restricted and delete it when the finding is closed.

#### Fixes by protocol

Telnet to SSH; FTP to SFTP or FTPS; HTTP to HTTPS with redirect and HSTS; mail protocols with TLS required; LDAP to LDAPS or StartTLS; SNMP v3 with authentication and privacy. Encrypting is not enough if clients can fall back: disable the old listener and block the port.

#### Finding what remains

Search flow records and firewall logs for ports 21, 23, 80, 110, 143, 389 and 161 to list who still uses them, then migrate client by client. Port 389 with StartTLS is encrypted, so check the content and not only the port before reporting.""",
        diagram="""client --FTP:  USER svc / PASS ********--> server   readable on every hop
client --SFTP (SSH) =====encrypted=====> server   only metadata visible
find users of old port -> migrate -> disable listener -> block at firewall""",
        example="""An audit suspects a nightly job uses FTP. A short capture on the file server filtered to port 21 shows `USER` and `PASS` commands from `app03` in plain text. The report quotes frame numbers and the user name, with the password redacted. Remediation: SFTP with an SSH key restricted to the upload directory, rotate the old password, stop the FTP daemon after confirming no other source connects for two weeks.

Illustrative output (not captured from a live system):

```bash
$ tshark -r audit.pcap -Y 'ftp.request.command == "USER" || ftp.request.command == "PASS"' -T fields -e frame.number -e ip.src -e ftp.request.command
18	10.0.4.13	USER
22	10.0.4.13	PASS
$ tshark -r audit.pcap -Y 'ftp.request' -T fields -e ip.src | sort -u
10.0.4.13
10.0.4.27
```

The second command matters: another client, `10.0.4.27`, also uses the server. Turning FTP off after migrating only `app03` would break it, so find its owner first. Note the field selection deliberately leaves out `ftp.request.arg`, which would print the password.""",
        commands="""sudo tcpdump -ni eth0 -s 0 -w audit.pcap 'tcp port 21 or tcp port 23'   # narrow, permitted capture
tshark -r audit.pcap -Y 'ftp.request' -T fields -e ip.src -e ftp.request.command   # commands without arguments
tshark -r audit.pcap -Y 'http.authorization' -T fields -e ip.src -e http.host      # HTTP credentials in use
tshark -r audit.pcap -Y 'ldap.bindRequest_element' -T fields -e ip.src             # LDAP binds in clear view
sudo ss -ltnp | grep -E ':(21|23|80) '                        # listeners still on the server
ss -tn state established '( sport = :21 )'                    # who is connected now""",
        failures=(
            ("Clients still use FTP after SFTP was offered", "Server connection logs by source", "Set a removal date, contact each owner and then disable FTP"),
            ("Capture file with passwords is found on a shared drive", "Who has access and how long it has been there", "Delete it, rotate exposed credentials and enforce restricted storage"),
            ("HTTPS added but logins still cross in clear text", "Whether HTTP is still served without redirect", "Redirect to HTTPS, add HSTS and stop accepting credentials over HTTP"),
            ("LDAP application breaks after simple binds are refused", "Directory server logs for unsigned or clear binds", "Move the application to LDAPS or StartTLS with the CA certificate installed"),
        ),
        real="""Security policy bans cleartext authentication, but legacy appliances and scripts survive until someone proves they exist. Findings feed a ticket per owner. Automation replaces the protocol: Ansible deploys SSH keys and SFTP, certificates come from the internal CA, AD domain controllers can be configured to require LDAP signing after an audit of which clients would break, and monitoring alerts if the old port reappears. Secrets move to a vault and are rotated after the migration. Firewalls then deny the old ports, so a forgotten script fails loudly instead of leaking quietly.""",
        quiz=(
            ("Is HTTP Basic authentication protected on a plain HTTP connection?", "No, it is only base64 encoded and trivially decoded", ("Yes, base64 is encryption", "Yes, if the password is long", "Only the user name is visible"), "Encoding is not encryption."),
            ("A real password appears in your audit capture. What follows?", "Treat it as compromised and have it changed", ("Keep it to demonstrate the issue", "Include it in the report", "Ignore it if the network is internal"), "It has been exposed."),
            ("Why check for other clients before disabling FTP?", "Removing it may break jobs nobody listed", ("FTP cannot be disabled while idle", "SFTP needs FTP running", "The capture requires it"), "Migrate every user of the port first."),
        ),
    ),
}

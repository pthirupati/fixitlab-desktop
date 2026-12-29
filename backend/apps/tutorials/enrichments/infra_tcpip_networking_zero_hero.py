"""TCP/IP networking: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "tcpip-networking-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-osi-and-tcp-ip-models": Entry(
        explain="""A network has to solve several unrelated problems at once: putting bits on a wire, reaching a neighbour, crossing many networks, keeping a stream reliable, and agreeing what the bytes mean. Layering gives each problem to one part, so Wi-Fi can replace copper without any change to HTTP.

The TCP/IP model has four layers that map onto the seven OSI names people use in conversation. **Link** (OSI 1 and 2) moves frames between neighbours using MAC addresses. **Internet** (OSI 3) moves IP packets across networks. **Transport** (OSI 4) is TCP or UDP and adds port numbers. **Application** (OSI 5 to 7) is HTTP, DNS, SSH and so on. TLS sits between TCP and the application.

On the way out each layer wraps the data with its own header: an HTTP request goes into a TCP segment, then an IP packet, then an Ethernet frame. Routers strip and rebuild the frame at every hop, keep the IP packet (decrementing its TTL), and normally never look higher. That is why the MAC addresses change at each hop while the IP addresses stay the same unless NAT rewrites them.

#### Why the model matters when something breaks

Each layer fails in its own recognisable way. No reply to ARP is a link problem. "Network is unreachable" is routing. "Connection refused" means the packet arrived and the host answered with a reset because nothing listens on that port. A timeout means something dropped the packet or the reply. A certificate error proves that everything below TLS already works. Work from the evidence you have to the lowest layer still unproven, and stop guessing about layers already shown to be good.""",
        diagram="""app data            GET /health
TCP segment       [TCP: sport 51514, dport 443][ data ]
IP packet       [IP: 10.0.1.15 -> 10.0.2.20, TTL 64][ segment ]
Ethernet frame [dst MAC = gateway, src MAC = host][ packet ][FCS]

host --frame A--> router1 --frame B--> router2 --frame C--> server
        same IP source and destination, new MAC addresses on every hop""",
        example="""A developer reports "the API is down" from web01. Instead of restarting anything, walk up the layers and let each result rule one out.

Name resolution answers `10.0.2.20`, so DNS works. `ip route get` shows the packet leaving through the gateway, so routing is present on this side. The TCP connect is then refused.

Illustrative output (not captured from a live system):

```bash
$ getent hosts api.example.com
10.0.2.20       api.example.com
$ ip route get 10.0.2.20
10.0.2.20 via 10.0.1.1 dev eth0 src 10.0.1.15 uid 1000
$ nc -vz 10.0.2.20 8443
nc: connect to 10.0.2.20 port 8443 (tcp) failed: Connection refused
```

A refusal is a reply. The network carried the SYN there and the reset back, so the firewall ticket you were about to raise would be wrong. On the server, `ss -ltnp` shows the service bound to `127.0.0.1:8443` only, because a configuration change altered its listen address. Change it to the server's address and test from web01 again, not from the server itself, which would have succeeded even while the fault existed.""",
        commands="""ip -br link                       # layer 1/2: state UP and LOWER_UP means carrier
ip neigh show                     # layer 2: FAILED or INCOMPLETE means ARP got no answer
ip route get 10.0.2.20            # layer 3: which gateway, interface and source address
ss -ltnp                          # layer 4: what listens, and on which address
curl -v https://api.example.com/health   # layers 5-7: DNS, TCP, TLS and HTTP in order
sudo tcpdump -eni eth0 host 10.0.2.20    # -e prints MAC addresses, so you see the next hop""",
        failures=(
            ("connect: Network is unreachable", "ip route get for the destination returns an error", "Add or restore the default route or the specific route on the sender"),
            ("Connection refused", "ss -ltnp on the server, looking at both port and listen address", "Start the service or bind it to the address clients actually use"),
            ("Connection timed out", "tcpdump on the server to see whether the SYN arrives at all", "Open the path in the firewall or security group that is dropping the packet"),
            ("ip neigh shows the gateway as FAILED", "Check the VLAN of the port and the subnet of the host against the gateway", "Put the host in the correct VLAN and subnet so ARP can reach the gateway"),
        ),
        real="""Incident tickets move faster when the first responder records the layer evidence: resolved address, route, result of the TCP connect, and a capture if the answer is ambiguous. That note tells the next team whether it belongs to DNS, network, firewall or application owners.

The same layers explain the neighbouring platforms. An AWS security group or an Azure NSG filters at layers 3 and 4; an Application Load Balancer or a Kubernetes Ingress works at layer 7 and can route on the URL. Prometheus blackbox exporter probes ICMP, TCP, HTTP and DNS separately, so its alerts already say which layer failed. Terraform creates the subnets and filter rules, so a change in the path should appear in a pull request before it appears as an outage.""",
        quiz=(
            ("As a packet crosses two routers without NAT, what changes at each hop?", "The source and destination MAC addresses", ("The source and destination IP addresses", "The TCP port numbers", "The application payload"), "Each link gets a new frame; the IP addresses stay end to end."),
            ("A TCP connect returns 'Connection refused'. What has been proven?", "The host was reached and nothing accepts connections on that port", ("A firewall silently dropped the SYN", "DNS returned the wrong record", "The network cable is unplugged"), "A refusal is an active reset from the far end or a rejecting filter."),
            ("Which layer adds port numbers?", "Transport", ("Link", "Internet", "Physical"), "TCP and UDP identify the application by port."),
        ),
    ),
    _P + "02-ip-addressing-and-subnetting": Entry(
        explain="""An IPv4 address is 32 bits written as four numbers. The prefix length says how many leading bits name the network; the rest name the host. In `10.20.4.60/28`, 28 bits are network and 4 are host, giving blocks of 16 addresses: this host is in `10.20.4.48/28`, whose first address is the network, whose last (`.63`) is the broadcast, leaving 14 usable.

A sender uses its own mask to answer one question: is the destination on my link? If yes, it sends ARP for the destination itself; if no, it sends the frame to the gateway. A wrong mask therefore produces odd partial failures: some addresses work and others do not.

#### Planning address space

- Private ranges are `10.0.0.0/8`, `172.16.0.0/12` and `192.168.0.0/16` (RFC 1918). `100.64.0.0/10` is reserved for carrier-grade NAT and `169.254.0.0/16` is link-local, which a Linux or Windows host may show when DHCP fails.
- Size subnets for growth, then allocate the largest first (variable length subnetting), on power-of-two boundaries.
- Keep each site and environment inside one summarisable block, so routes and firewall rules stay short.
- Never reuse a range in two places you may later connect. Overlap breaks VPNs and cloud peering, and NAT workarounds are painful to operate.

IPv6 addresses are 128 bits. LANs are normally /64, addresses can be self-assigned by SLAAC, there is no broadcast, and Neighbor Discovery replaces ARP. Planning there is about hierarchy, not about conserving hosts.""",
        diagram="""site block 10.20.0.0/21   (2048 addresses)
 |-- 10.20.0.0/23    staff Wi-Fi      510 usable
 |-- 10.20.2.0/24    wired users      254 usable
 |-- 10.20.3.0/25    voice            126 usable
 |-- 10.20.3.128/26  printers          62 usable
 |-- 10.20.3.192/28  management        14 usable
 `-- 10.20.3.208 ... 10.20.7.255       kept free for growth""",
        example="""A new office needs 300 Wi-Fi clients, 120 wired desks, 80 phones, 30 printers and 10 management addresses. Add headroom and pick the smallest block that fits each: 300 needs a /23 (510 usable) since a /24 stops at 254; 120 desks take a /24 because a /25 (126) would be full on day one; phones take a /25; printers a /26; management a /28. Allocating from largest to smallest keeps every block aligned.

Checking a host settles arguments about mask arithmetic. Python's standard library does it exactly.

Illustrative output (not captured from a live system):

```bash
$ python3 -c "import ipaddress as i; n=i.ip_interface('10.20.4.60/28').network; print(n, n.num_addresses-2, i.ip_address('10.20.4.200') in n)"
10.20.4.48/28 14 False
```

So a PC configured as `10.20.4.60/28` on a network that is really `/24` believes `10.20.4.200` is remote and sends it to the gateway. It reaches nearby addresses directly and behaves strangely with the rest. The fix is the prefix on that one PC, not a static route on the router.""",
        commands="""ip -br addr                       # address AND prefix length of every interface
ip route                          # the connected route shows the network the host thinks it is on
ip route get 10.20.4.200          # "via" means treated as remote; no "via" means on-link
arping -D -I eth0 10.20.4.60      # duplicate address detection: any reply means it is taken
ip -6 addr show dev eth0          # global and link-local (fe80::) IPv6 addresses""",
        machine="networking-gateway-and-mask",
        run=("on PC-C ip route", "on PC-A ip route", "on PC-B ip addr"),
        failures=(
            ("Some hosts on the LAN are reachable and others are not", "Compare the prefix length with a working neighbour", "Reconfigure the address with the same prefix length as the rest of the subnet"),
            ("Host has a 169.254.x.x address", "journalctl or the NetworkManager log for DHCP timeouts, then the switch port VLAN", "Restore the path to the DHCP server or add the relay on the gateway"),
            ("Intermittent connectivity and a changing MAC address for one IP", "Watch ip neigh on a neighbour, or run arping -D", "Remove the duplicate static address and reserve it in DHCP or IPAM"),
            ("VPN is up but one remote subnet is unreachable", "Compare both sites' prefixes for overlap", "Renumber the overlapping network or translate it at the tunnel edge"),
        ),
        real="""Companies keep addressing in an IPAM system (NetBox, Infoblox, phpIPAM or the cloud provider's IPAM) and treat it as the source of truth. Terraform reads or writes it when creating VPCs and subnets, Ansible renders interface and DHCP scope configuration from it, and firewall rules reference named blocks instead of loose addresses.

At scale the common troubles are overlap after an acquisition, subnets that fill up (Kubernetes nodes and pods consume addresses quickly, and AWS reserves five addresses in every subnet), and DHCP scopes that run out on guest Wi-Fi because leases outlive the visitors. Monitor scope utilisation and free addresses per subnet, and alert well before 100 percent. A request for a new range should go through review, because changing a prefix after servers are deployed is far more expensive than choosing it well.""",
        quiz=(
            ("How many usable host addresses does an IPv4 /27 provide on a normal LAN?", "30", ("32", "27", "62"), "32 addresses minus network and broadcast."),
            ("A host with 10.1.5.10/26 wants to reach 10.1.5.100. What does it do?", "Sends the packet to its default gateway", ("ARPs for 10.1.5.100 directly", "Broadcasts the packet to the subnet", "Drops it as an invalid address"), "The /26 block is .0 to .63, so .100 is remote."),
            ("Why is reusing 192.168.1.0/24 at a branch risky?", "It will collide when connected by VPN to another network using it", ("Routers cannot forward that range", "It supports only one host", "DHCP cannot serve private ranges"), "Overlapping ranges cannot be routed between without translation."),
        ),
    ),
    _P + "03-routing-and-switching": Entry(
        explain="""Switching moves frames inside one broadcast domain; routing moves packets between domains. A switch learns by watching **source** MAC addresses: it records which port each one arrived on. For a known destination it forwards out of one port; for broadcast, multicast or an unknown destination it floods to every port in the VLAN. Entries age out (300 seconds is a common default) and are relearned.

A host finds the MAC for a neighbouring IP with ARP, a broadcast asking "who has this address?". Because broadcasts are flooded, a larger VLAN carries more background noise, and a loop between switches multiplies frames until links saturate. Ethernet frames have no TTL, so spanning tree (STP, RSTP) blocks redundant ports to keep the topology loop free.

A router reads the destination IP and picks the **longest matching prefix** in its table. A /32 beats a /24, which beats the default `0.0.0.0/0`. Prefix length is compared first; administrative distance and metric only choose between routes to the same prefix. The router then decrements TTL, resolves the next hop's MAC and builds a new frame.

Routes are connected, static, or learned from a routing protocol. Static routes are predictable but do not notice a failure further away. OSPF and BGP do, at the cost of more moving parts. Redundant designs add ECMP (several equal routes, one flow per path by hashing) and a first-hop redundancy protocol such as VRRP so hosts keep one gateway address when a router dies.""",
        diagram="""VLAN 10  10.0.10.0/24                          VLAN 20  10.0.20.0/24
 h1 .11 --p1--+                                 +--p1-- h3 .21
              [ sw1 ] ===trunk=== [ router / L3 switch ] === [ sw2 ]
 h2 .12 --p2--+        .1 (gw VLAN 10)   .1 (gw VLAN 20)

 h1 -> h2 : switched by sw1 using the MAC table
 h1 -> h3 : frame to gateway MAC, routed, new frame on VLAN 20""",
        example="""A monitoring server in `10.0.20.0/24` can reach every host in VLAN 10 except one subnet of lab machines at `10.0.10.128/26`. On the router the table holds `10.0.10.0/24` as connected and also a forgotten static route for the /26 pointing at a decommissioned firewall. Longest prefix wins, so the stale /26 takes the traffic even though the connected /24 looks correct. Asking the kernel which route it would use shows this at once.

Illustrative output (not captured from a live system):

```bash
$ ip route show
default via 192.0.2.1 dev eth0
10.0.10.0/24 dev eth1 proto kernel scope link src 10.0.10.1
10.0.10.128/26 via 10.0.20.250 dev eth2
$ ip route get 10.0.10.140
10.0.10.140 via 10.0.20.250 dev eth2 src 10.0.20.1 uid 0
```

Delete the specific route, confirm `ip route get` now shows `dev eth1`, and remove it from the persistent configuration as well, or it returns at the next reboot. The lesson for review is that static routes need an owner and a comment, because nothing withdraws them when the thing behind them goes away.""",
        commands="""bridge fdb show br br0            # MAC addresses a Linux bridge has learned, and on which port
ip neigh show                     # IP to MAC: REACHABLE, STALE, FAILED
ip route show table main          # look for more specific routes than you expected
ip route get 10.0.10.140          # the decision the kernel would actually make
sysctl net.ipv4.ip_forward        # must be 1 for a Linux box to route
mtr -rwc 20 10.0.10.140           # per-hop loss and latency""",
        failures=(
            ("Traffic for part of a subnet takes the wrong path", "ip route get for an affected address", "Remove or correct the more specific route that overrides the intended one"),
            ("Linux router receives packets but never forwards them", "sysctl net.ipv4.ip_forward and the FORWARD filter policy", "Enable IP forwarding persistently and permit the traffic in the forward chain"),
            ("Whole VLAN slows to a crawl and switch LEDs flash together", "Look for MAC addresses flapping between ports and STP state", "Disconnect the looping link and enable spanning tree protection on edge ports"),
            ("Ping works one way only", "Trace from both ends and check the return route", "Add the missing return route on the far side or its gateway"),
        ),
        real="""Network teams describe the path twice, out and back, because most routing faults are a missing or asymmetric return route. Changes are made through a change window with the routing table captured before and after, and with a tool such as Ansible pushing interface and route configuration from version control.

SNMP or streaming telemetry feeds interface counters, errors and neighbour state into Prometheus or a network monitoring system, and syslog records MAC flapping and spanning tree changes. The same ideas appear elsewhere: a VPC route table is longest-prefix matching with a managed router, a Kubernetes CNI either routes pod CIDRs or encapsulates them in VXLAN, and a Linux bridge behind Docker is a learning switch with the MAC table you can inspect with the bridge command.""",
        quiz=(
            ("A router has routes for 10.0.0.0/8 and 10.0.10.0/24. Which carries a packet to 10.0.10.5?", "The /24 route", ("The /8 route", "Both, alternating", "Whichever was added last"), "Longest prefix match comes before any metric."),
            ("What does a switch do with a frame for an unknown unicast MAC?", "Floods it to all other ports in the VLAN", ("Drops it silently", "Sends it to the default gateway", "Returns it to the sender"), "It learns the location when the destination replies."),
            ("Why does a layer 2 loop cause such damage?", "Ethernet frames have no TTL, so copies circulate indefinitely", ("Routers stop decrementing TTL", "ARP tables become encrypted", "Switches reboot on duplicate frames"), "Spanning tree exists to prevent it."),
        ),
    ),
    _P + "04-dns-and-dhcp": Entry(
        explain="""DHCP gives a new host its identity on the network; DNS turns names into addresses. Both are invisible until they fail, and then almost everything appears broken.

#### DHCP

The exchange is Discover, Offer, Request, Acknowledge over UDP ports 67 (server) and 68 (client). The lease carries the address, mask, gateway, DNS servers, search domain and lifetime. Clients try to renew at half the lease time. Discover is a broadcast, so a server on another subnet is reached only through a **relay** (an "IP helper") on the gateway, which also tells the server which scope to use.

#### DNS

A client asks a **recursive resolver**. If the answer is not cached, the resolver walks from the root servers to the top-level domain to the **authoritative** server for the zone, then caches the result for its TTL. Common records: A and AAAA (addresses), CNAME (alias), MX, TXT, SRV, NS and PTR (reverse). Negative answers are cached too, for a time taken from the zone's SOA record, so a name queried before you created it can stay "missing" for a while.

For resilience hand out two resolvers, run two DHCP servers with failover or split scopes, and keep resolvers close to clients. Remember that Linux applications normally follow `/etc/nsswitch.conf`, so `/etc/hosts` can override DNS, while `dig` queries a DNS server directly and ignores that file.""",
        diagram="""client                 gateway/relay             DHCP server
  |--- DISCOVER (bcast) --->|------ unicast -------->|
  |<-- OFFER ---------------|<-----------------------|
  |--- REQUEST ------------>|----------------------->|
  |<-- ACK (ip, gw, dns) ---|<-----------------------|

client -> resolver -> root -> .com server -> ns1.example.com (authoritative)
                  \\-- answer cached for TTL seconds""",
        example="""A team moves `intranet.example.com` to a new server. Some users see the new site, others still see the old one for an hour. Nothing is broken: the record had a TTL of 3600 and resolvers that cached it keep the old answer until it expires. The plan next time is to lower the TTL to 60 at least one old-TTL period before the move, change the record, keep the old server running until the TTL has passed, then raise it again.

Comparing the authoritative answer with the resolver's cached one proves which it is.

Illustrative output (not captured from a live system):

```bash
$ dig +noall +answer intranet.example.com @ns1.example.com
intranet.example.com.   3600    IN      A       10.0.5.40
$ dig +noall +answer intranet.example.com @10.0.0.53
intranet.example.com.   2114    IN      A       10.0.5.20
```

The authoritative server already returns `.40`. The resolver still holds `.20` with 2114 seconds left. Flush that name on the resolver if you control it (for Unbound, `unbound-control flush intranet.example.com`); you cannot flush caches run by others, which is why the TTL must be lowered in advance.""",
        commands="""dig +short api.example.com              # what DNS answers right now
dig +trace api.example.com              # walk root to authoritative, finds broken delegation
getent hosts api.example.com            # what applications see, including /etc/hosts
resolvectl status                       # systemd-resolved: DNS server per interface
dig -x 10.0.5.40 +short                 # reverse (PTR) lookup
sudo tcpdump -ni eth0 port 67 or port 68   # watch the DHCP exchange""",
        failures=(
            ("Temporary failure in name resolution", "resolvectl status or /etc/resolv.conf, then dig the listed server", "Point the client at a reachable resolver, ideally through the DHCP option"),
            ("NXDOMAIN for a record you just created", "dig the authoritative server directly and compare", "Wait out or flush the cached negative answer on the resolver"),
            ("New clients get no address while existing ones work", "Lease pool usage and the server log for no free leases", "Enlarge the scope or shorten the lease time on transient networks"),
            ("Clients on a new VLAN get no offer at all", "Capture on the DHCP server for Discover packets from that subnet", "Configure a DHCP relay on the new VLAN gateway and add a matching scope"),
        ),
        real="""In most companies DNS and DHCP run on Active Directory domain controllers, BIND or Kea, or an appliance such as Infoblox, with Route 53, Azure DNS or Cloud DNS for public zones. Zone records are increasingly managed as code (Terraform, or ExternalDNS publishing names from Kubernetes Services and Ingresses), so a deleted resource does not leave a dangling record that someone else can claim.

Monitoring watches resolver latency, SERVFAIL rates and DHCP pool utilisation, and probes critical names from more than one site. DNS is a dependency of Kerberos logins, certificate issuance and service discovery, so a resolver outage looks like several unrelated incidents at once. Keep the resolvers redundant, keep their configuration identical, and test failover by stopping one during a maintenance window.""",
        quiz=(
            ("Why does a DHCP server on another subnet need a relay?", "The client's Discover is a broadcast that routers do not forward", ("DHCP uses TCP, which cannot cross routers", "The server cannot store remote MAC addresses", "Routers block UDP by default"), "The relay forwards it as unicast and identifies the subnet."),
            ("When should you lower a DNS TTL for a planned move?", "At least one old TTL before the change", ("Immediately after the change", "Only if users complain", "After deleting the old server"), "Caches must have picked up the short TTL first."),
            ("dig returns a new address but the application still uses another. What should you check?", "/etc/hosts and application-level caching", ("The DHCP lease time", "The switch MAC table", "The default gateway"), "dig bypasses the hosts file and in-process caches."),
        ),
    ),
    _P + "05-load-balancers-and-proxies": Entry(
        explain="""One server is a single point of failure and a capacity limit. A load balancer owns one address, spreads connections across several backends and stops sending to the ones that fail health checks.

A **layer 4** balancer chooses a backend per TCP or UDP flow and never reads the content. It is fast and protocol neutral. A **layer 7** balancer terminates the connection, reads HTTP, and can route by host or path, retry, add headers and terminate TLS. A **forward proxy** acts for clients going out; a **reverse proxy** acts for servers receiving requests.

#### Behaviour that causes surprises

- With a layer 7 proxy the backend sees the proxy's address. The real client is passed in `X-Forwarded-For`, or through the PROXY protocol at layer 4. Trust those only from your own proxy, because clients can send the header themselves.
- Health checks must test something meaningful. A TCP check passes while the application returns 500 to everyone. A check that depends on the database can remove every backend at once.
- **Draining** stops new connections while existing ones finish; use it before deployments.
- Session stickiness hides state on one server. Prefer storing sessions externally so any backend can serve any request.
- Timeouts stack. If the backend closes idle keep-alive connections sooner than the proxy expects, clients see sporadic 502s.

The balancer itself needs redundancy: a pair sharing a virtual IP with VRRP (keepalived), or a managed service spanning zones.""",
        diagram="""                    VIP 10.0.0.100 :443
clients ----> [ lb01 active ]  <-- VRRP -->  [ lb02 standby ]
                 |  TLS ends here, health check GET /healthz
        +--------+-----------+
     app01:8080   app02:8080   app03:8080 (DOWN: removed from rotation)
        `------------+------------'
              shared session store / database""",
        example="""After a release, one request in three returns 503. The pool has three members, so suspect one of them. The HAProxy statistics socket answers directly which servers are up.

Illustrative output (not captured from a live system):

```bash
$ echo "show servers state" | sudo socat stdio /run/haproxy/admin.sock | awk 'NR>2 {print $4, $6}'
app01 2
app02 2
app03 0
$ curl -s -o /dev/null -w "%{http_code}\\n" http://10.0.3.13:8080/healthz
503
```

In that output, operational state 2 is up and 0 is down. app03 is already out of rotation, so the 503s come from elsewhere if the other two are healthy. In this scenario the access log shows the errors occurred during the thirty seconds before app03 was marked down: the check ran every 10 seconds and needed three failures. Shorten the interval, add `option redispatch` with retries for safe requests, and change the deployment to drain each server before restarting it.

The same reasoning applies to any balancer: find the detection time, because users receive errors for that long.""",
        commands="""haproxy -c -f /etc/haproxy/haproxy.cfg            # validate before reload
sudo systemctl reload haproxy                     # reload without dropping the listener
echo "show stat" | sudo socat stdio /run/haproxy/admin.sock   # per-server status and errors
curl -sv -H "Host: app.example.com" http://10.0.3.11:8080/healthz   # test one backend directly
ip addr show dev eth0                             # which node currently holds the VIP
journalctl -u haproxy --since "10 min ago"        # server UP/DOWN transitions""",
        failures=(
            ("503 Service Unavailable from the balancer", "Statistics page or socket shows no server UP", "Repair the health check path or the backends so at least one passes"),
            ("Intermittent 502 Bad Gateway on idle connections", "Compare keep-alive timeouts of proxy and backend", "Set the backend keep-alive timeout longer than the proxy's idle timeout"),
            ("Application logs show only the proxy's IP", "Inspect request headers at the backend", "Forward X-Forwarded-For and configure the application to trust only the proxy"),
            ("Users are logged out at random", "Follow one session across backend access logs", "Move session state to a shared store or enable cookie-based stickiness"),
        ),
        real="""Teams use HAProxy or NGINX on virtual machines, F5 or similar appliances in the data centre, and ALB, NLB, Azure Load Balancer or Google Cloud Load Balancing in the cloud. In Kubernetes, a Service of type LoadBalancer provides layer 4 and an Ingress or Gateway controller provides layer 7.

CI/CD drives the balancer during rollouts: drain, deploy, check, re-enable, which is the basis of rolling, blue-green and canary releases. Prometheus collects backend status, request rate, error rate and latency percentiles at the balancer, which is often the best single view of user experience. Certificates live here, so their renewal (ACME or an internal PKI) and expiry alerts belong to the same team. Rule changes go through review, since one wrong path rule can take down every service behind a shared entry point.""",
        quiz=(
            ("What can a layer 7 balancer do that a layer 4 balancer cannot?", "Route requests according to the URL path", ("Forward TCP connections", "Remove a failed server", "Share a virtual IP"), "Reading HTTP is what enables path and host routing."),
            ("Why is a TCP-only health check weak for a web application?", "The port can accept connections while every request fails", ("TCP checks cannot run often enough", "TCP checks bypass the firewall", "It requires TLS certificates"), "Check an endpoint that exercises the application."),
            ("Why drain a server before restarting it?", "In-flight requests finish while new ones go elsewhere", ("It clears the DNS cache", "It renews the certificate", "It speeds up the reboot"), "Draining avoids cutting active work."),
        ),
    ),
    _P + "06-firewalls-and-acls": Entry(
        explain="""A packet filter decides what may pass, based on addresses, protocol, ports, interface and connection state. A **stateless** ACL judges each packet alone, so you must permit replies explicitly. A **stateful** firewall records each connection and lets the return traffic through. Next-generation firewalls add application identification and TLS inspection on top.

Rules are evaluated in order and the first match wins in most ACL implementations, with an implicit deny at the end of a Cisco ACL or an AWS network ACL. Order therefore matters: a broad deny above a narrow permit makes the permit dead.

On Linux the filter lives in netfilter, managed today through `nftables` (with `firewalld` or `ufw` as front ends). Chains hook into the path: `input` for traffic to the host, `forward` for traffic through it, `output` for traffic it creates. A common mistake is editing `input` rules to affect traffic that is being forwarded, for example to containers.

#### Production practice

Default deny, then permit what the service map requires, naming groups instead of loose addresses. Decide between **drop** (client waits for a timeout) and **reject** (client fails immediately): reject is kinder inside your network. Allow the ICMP needed for path MTU discovery. Keep a management path, apply changes with an automatic rollback, and remove rules whose owners and purpose nobody can name. Connection tracking has a finite table; a busy NAT or firewall can fill it and drop new flows while old ones continue.""",
        diagram="""internet ---> [ edge firewall ] ---> DMZ  web 443
                     |  new conns: allow 443 to web only
                     v
              [ internal firewall ] ---> app 8080   (from web only)
                                             |
                                             v
                                          db 5432    (from app only)
replies return automatically on a stateful firewall""",
        example="""Harden a PostgreSQL server: SSH only from the bastion `10.0.9.10`, database only from the application subnet `10.0.2.0/24`, everything else dropped. With nftables, write the rules as a file and load it atomically, so there is never a half-applied state.

```text
table inet filter {
  chain input {
    type filter hook input priority 0; policy drop;
    ct state established,related accept
    iif "lo" accept
    meta l4proto { icmp, ipv6-icmp } accept
    ip saddr 10.0.9.10 tcp dport 22 accept
    ip saddr 10.0.2.0/24 tcp dport 5432 accept
    counter
  }
}
```

Illustrative output (not captured from a live system):

```bash
$ sudo nft -c -f /etc/nftables.conf && echo syntax ok
syntax ok
$ sudo nft list chain inet filter input | grep counter
        counter packets 214 bytes 12840
```

The final `counter` shows how much is falling through to the default drop. Before closing the session, open a second SSH connection to prove new logins still work, because the established rule keeps your current one alive even when the rules are wrong.""",
        commands="""sudo nft list ruleset                     # the rules actually loaded, with counters
sudo firewall-cmd --list-all              # RHEL family: active zone, services and ports
sudo conntrack -C                         # current tracked connections
sysctl net.netfilter.nf_conntrack_max     # the ceiling for that number
sudo tcpdump -ni eth0 tcp port 5432       # SYN arriving with no SYN-ACK points at a local drop""",
        failures=(
            ("New permit rule has no effect", "Read the rules in order and watch the counters", "Move the permit above the rule that matches the traffic first"),
            ("nf_conntrack: table full, dropping packet", "dmesg, conntrack -C against nf_conntrack_max", "Raise the connection tracking limit and reduce idle timeouts or connection churn"),
            ("Rules vanish after a reboot", "Check which service loads the persisted file and whether it is enabled", "Save the ruleset to the persistent configuration and enable the firewall service"),
            ("Small requests work but large transfers hang", "Capture for retransmissions and test with ping -M do", "Permit ICMP fragmentation needed messages or clamp the TCP MSS"),
        ),
        real="""Firewall changes are usually the most controlled changes in a company: a request states source, destination, port, owner and reason; a reviewer checks it; automation (Ansible, Terraform, or a vendor manager such as Panorama or FortiManager) applies it; and logs prove the hit. Periodic reviews remove unused rules using hit counters.

Layers of filtering stack. A cloud security group, a subnet ACL, a host firewall and a Kubernetes NetworkPolicy can all sit on one path, and each must permit the flow. NetworkPolicy only takes effect if the CNI plugin enforces it. Flow logs and firewall logs go to the SIEM, where security looks for denied internal traffic that suggests misconfiguration or lateral movement. Alert on connection tracking usage before it is full, not after users report failures.""",
        quiz=(
            ("What does a stateful firewall do with replies to an allowed outbound connection?", "Permits them because it tracks the connection", ("Drops them unless a rule names the reply port", "Sends them to a proxy", "Encrypts them"), "Return traffic matches the established state."),
            ("A client hangs for a long time before failing on a blocked port. What is the filter doing?", "Dropping the packets silently", ("Rejecting with a TCP reset", "Redirecting to another port", "Allowing but not logging"), "A reject would fail immediately."),
            ("Why add new nftables rules by loading a whole file?", "The ruleset changes atomically", ("It bypasses connection tracking", "It disables counters", "It applies to remote hosts too"), "There is no window with partial rules."),
        ),
    ),
    _P + "07-wireless-fundamentals": Entry(
        explain="""Wi-Fi (IEEE 802.11) is Ethernet-like networking over a shared radio channel. Unlike a switch port, only one station on a channel can usefully transmit at a time, and everyone nearby on that channel shares the airtime, including neighbouring access points.

An access point broadcasts a network name (SSID). A client scans, authenticates, associates and then completes the key exchange before DHCP runs, so "connected to Wi-Fi with no address" means the radio part worked.

#### Bands, signal and rate

2.4 GHz travels further but has only three non-overlapping 20 MHz channels (1, 6, 11) in most regions. 5 GHz offers many more channels; 6 GHz (Wi-Fi 6E and 7) adds more still. Wider channels raise peak speed but leave fewer to reuse. Signal strength (RSSI) is in negative dBm: around -50 is strong, and below about -70 rates fall and voice suffers. What matters is the margin over noise (SNR). Weak or noisy links use slower modulation and retransmit, consuming airtime for everyone.

#### Security and roaming

WPA2 and WPA3 encrypt the air. A shared passphrase suits homes; enterprises use 802.1X with RADIUS so each user or device has its own credential or certificate that can be revoked. Guests belong on a separate VLAN with no route inside. The **client** decides when to roam; 802.11k, v and r help it choose and reconnect faster. Capacity planning is about clients per radio and channel reuse, not just coverage bars.""",
        diagram="""laptop ~~ radio ~~ AP (ch 36) --trunk--> switch --> router --> internet
   |                 |   VLAN 30 staff, VLAN 40 guest
   |                 |
   |  802.1X (EAP)   +--> RADIUS server --> directory / certificates
   `--> after keys: DHCP, DNS, then application traffic""",
        example="""Users in one meeting room complain that calls break up although the signal shows full bars. A scan from a laptop in the room shows the AP they are using and two others.

Illustrative output (not captured from a live system):

```bash
$ nmcli -f IN-USE,SSID,CHAN,SIGNAL,SECURITY dev wifi list
IN-USE  SSID     CHAN  SIGNAL  SECURITY
*       corp     6     84      WPA2 802.1X
        corp     6     71      WPA2 802.1X
        guest-x  6     66      WPA2
```

Three strong radios share channel 6 on 2.4 GHz. Signal is good; airtime is not. Changes, in order: steer clients to 5 GHz, set 2.4 GHz APs across 1, 6 and 11 with lower transmit power (or disable some 2.4 GHz radios), and use 20 or 40 MHz channels in 5 GHz so neighbours do not collide. Then measure retries and channel utilisation on the controller during a busy meeting. Adding another AP on the same channel would have made it worse.""",
        commands="""iw dev wlan0 link                          # connected AP, frequency, signal in dBm, bitrate
iw dev wlan0 station dump                  # tx retries and tx failed show a poor link
nmcli dev wifi list                        # channels in use around you
journalctl -u NetworkManager -u wpa_supplicant --since "15 min ago"   # association and 802.1X errors
rfkill list                                # radio disabled by hardware or software switch""",
        failures=(
            ("Full signal bars but choppy calls", "Controller channel utilisation and retry rate", "Replan channels and power so neighbouring access points stop sharing airtime"),
            ("802.1X users suddenly cannot connect, guests can", "RADIUS server logs and the expiry date of its certificate", "Renew the RADIUS certificate and make sure clients trust its issuing authority"),
            ("Client clings to a distant access point", "iw dev link while walking the floor", "Raise minimum data rates and enable roaming assistance on the controller"),
            ("Connected to Wi-Fi but no IP address", "DHCP capture on the SSID's VLAN", "Tag the SSID's VLAN on the access point's switch trunk and relay DHCP"),
        ),
        real="""Enterprise Wi-Fi is centrally managed by a controller or cloud dashboard (Cisco, Aruba, Juniper Mist and others). A site survey sets AP placement before cabling, access points draw power from PoE switches, and firmware is upgraded in waves so one bad release does not take out every floor.

Authentication ties into the rest of the company: RADIUS checks Active Directory or Microsoft Entra ID connected services, device certificates are pushed by MDM, and a disabled account or revoked certificate removes network access. Network access control can place a device in a VLAN by role. Monitoring tracks clients per AP, channel utilisation, authentication failure rate and DHCP success, because "the Wi-Fi is slow" is otherwise impossible to investigate after the fact.""",
        quiz=(
            ("Which 2.4 GHz channels are normally used to avoid overlap?", "1, 6 and 11", ("1, 2 and 3", "36, 40 and 44", "6 and 7 only"), "Their 20 MHz widths do not overlap."),
            ("What is the advantage of 802.1X over a shared passphrase?", "Each user or device has its own revocable credential", ("It removes the need for encryption", "It increases radio range", "It assigns public addresses"), "One leaver does not force everyone to change a key."),
            ("Who makes the decision to roam between access points?", "The client device", ("The DHCP server", "The default gateway", "The DNS resolver"), "Infrastructure can only advise or disconnect."),
        ),
    ),
    _P + "08-network-troubleshooting": Entry(
        explain="""Troubleshooting is a search. Each test should cut the space of possible causes, and changing things at random only adds new ones.

1. **State the symptom precisely.** Who, to what, on which port, since when, always or sometimes, and what works.
2. **Reproduce it** from the affected machine.
3. **Compare** with a working case: another client, another server, the same path yesterday.
4. **Divide the path.** Test the middle. If the gateway answers, stop checking cables.
5. **Change one thing**, verify, and keep a way back.

#### Reading the signals

An immediate "refused" is an active answer. A timeout is silence: a drop, a missing route back, or a dead host. "No route to host" can be an ARP failure on the local subnet or an ICMP message sent by a filter. Failure only for large transfers suggests an MTU problem. Failure only for new connections suggests a full table (connections, NAT ports, accept queue). Slowness with loss differs from slowness with high latency.

Packet capture settles arguments. Capture at both ends: a SYN that leaves A and never reaches B was lost in between; one that reaches B with no answer is B's problem; an answer that leaves B and never reaches A is a return path fault. Ping failing does not prove a host is down, since many filters block ICMP while permitting the service.""",
        diagram="""symptom: app01 cannot call api on 10.0.8.5:443
     app01 ---> gw ---> fw ---> core ---> api
      [1]       [2]            [3]        [4]
 [1] SYN leaves?  [2] gateway answers?  [3] SYN seen mid-path?
 [4] SYN arrives, SYN-ACK leaves? then follow the reply back to [1]""",
        example="""Uploads from a branch to a head office server hang, while the login page loads. Small packets work and large ones do not, which points at MTU on the VPN path. Test with the don't-fragment bit set and shrink the payload until it passes. The payload excludes 28 bytes of IP and ICMP headers, so 1472 corresponds to a 1500-byte packet.

Illustrative output (not captured from a live system):

```bash
$ ping -M do -c 2 -s 1472 -q 10.0.8.5
2 packets transmitted, 0 received, 100% packet loss, time 1031ms
$ ping -M do -c 2 -s 1372 -q 10.0.8.5
2 packets transmitted, 2 received, 0% packet loss, time 1002ms
```

The local interface MTU is 1500, so the 1500-byte probe left the host and was lost further on. Trying values in between shows 1372 is the largest payload that passes: a path MTU of 1400. Silence, not a "fragmentation needed" error, means something is filtering those ICMP messages. Clamp the TCP MSS on the VPN gateway and allow the ICMP type, then repeat the upload, not only the ping.""",
        commands="""ss -s                                   # socket summary: many SYN-SENT or TIME-WAIT stand out
ss -ti dst 10.0.8.5                     # per-connection rtt, retransmits, mss
ping -M do -s 1372 -c 3 10.0.8.5        # find the path MTU
mtr -rwzc 50 10.0.8.5                   # loss that persists to the last hop is real loss
sudo tcpdump -ni any host 10.0.8.5 -w /tmp/case.pcap   # save for Wireshark
ethtool -S eth0 | grep -iE "err|drop|crc"   # physical layer counters (names vary by driver)""",
        failures=(
            ("Large transfers stall while small requests succeed", "ping -M do with decreasing sizes", "Clamp TCP MSS at the tunnel and stop filtering ICMP fragmentation messages"),
            ("mtr shows loss at one middle hop only", "Check whether later hops and the destination also lose packets", "Ignore it as ICMP rate limiting unless the loss continues to the destination"),
            ("No route to host from a machine on the same subnet", "ip neigh for INCOMPLETE or FAILED", "Fix the VLAN, address or powered-off target so ARP can resolve"),
            ("Errors appear only when many clients connect", "ss -ltn queue sizes and kernel drop counters", "Increase the listen backlog or add server capacity after confirming the queue overflows"),
        ),
        real="""Mature teams make evidence part of the incident record: the exact command, its output and the time. They keep a baseline (normal latency between sites, usual connection counts) so abnormal is recognisable, and they check the change calendar first, because recent changes explain a large share of outages.

Monitoring narrows the search before anyone logs in. Blackbox probes from several sites show which paths fail, interface and flow telemetry show where drops or saturation begin, and central logs show firewall denies at the same timestamp. Network, system and application teams often own different hops, so a capture showing where the packet stopped is the fastest handover. After recovery, add the check that would have detected it, and fix the automation or template that let the mistake in.""",
        quiz=(
            ("mtr shows 40 percent loss at hop 3 and 0 percent at the destination. What is the most likely reading?", "Hop 3 rate limits its own ICMP replies", ("The link at hop 3 loses 40 percent of traffic", "The destination is down", "DNS is failing"), "Forwarded traffic would show the loss at later hops too."),
            ("A capture on the server shows the SYN arriving and a SYN-ACK leaving, but the client times out. Where next?", "The return path from server to client", ("The server's listening socket", "The client's DNS settings", "The server's disk"), "The reply left; follow where it goes."),
            ("Why compare with a working case early?", "Differences between them point to the cause", ("It avoids the need to reproduce", "It restarts the failed service", "It proves the network is healthy"), "A good comparison removes many hypotheses at once."),
        ),
    ),
    _P + "09-performance-and-qos": Entry(
        explain="""Four measurements describe a path: **bandwidth** (capacity), **latency** (delay), **jitter** (variation in delay) and **loss**. "Slow" may be any of them, and buying bandwidth fixes only the first.

A single TCP connection can have at most one window of unacknowledged data in flight, so its throughput is limited to window divided by round-trip time. The **bandwidth-delay product** says how much must be in flight to fill a path: 1 Gbit/s with 80 ms RTT needs about 10 MB. Window scaling and sufficient socket buffers allow it; a fixed small buffer in an application prevents it.

Loss hurts more on long paths, because congestion control reduces the sending rate and takes many round trips to recover. CUBIC is the usual Linux default; BBR models bandwidth and delay and tolerates random loss better, but should be tested before a fleet-wide change.

#### QoS

Quality of service does not create capacity. It decides who waits when a link is full. Packets are marked (DSCP, for example EF for voice), classified into queues, and scheduled: a small strict-priority queue for voice, guaranteed shares for important data, and fair queuing for the rest. Shaping delays traffic to a rate; policing drops the excess. Markings are only honoured where you configure it, and internet providers generally ignore them, so apply QoS at the point where your traffic meets the bottleneck.""",
        diagram="""max throughput per flow = window / RTT

  64 KB window, 80 ms RTT  ->  about 6.5 Mbit/s even on a 1 Gbit/s link

hosts -> [ classify + mark ] -> [ queues: EF priority | AF | default ] -> WAN
                                     scheduler acts only when the link is full""",
        example="""A nightly backup moves 500 GB from Frankfurt to Singapore over a 1 Gbit/s link and takes far longer than the 70 minutes the line rate suggests. The team measures before tuning: RTT is about 160 ms, and one stream achieves a small fraction of the link while several streams together fill much more.

Illustrative output (not captured from a live system):

```bash
$ iperf3 -c 10.50.0.10 -t 20
[  5]   0.00-20.00  sec   224 MBytes  94.0 Mbits/sec  312             sender
$ iperf3 -c 10.50.0.10 -t 20 -P 8
[SUM]   0.00-20.00  sec  1.45 GBytes   623 Mbits/sec  2210             sender
```

The retransmission column shows loss, so each stream repeatedly backs off; parallel streams recover independently. Options in order: find the source of loss with the carrier, run the backup with parallel streams, verify socket buffer limits can reach about 20 MB (1 Gbit/s x 160 ms), and only then test BBR on the sender. A shaper on the backup class keeps it from filling the link during business hours.""",
        commands="""iperf3 -s                                  # on the far end
iperf3 -c 10.50.0.10 -t 30 -P 4            # parallel streams; add -R to test the reverse direction
ss -ti dst 10.50.0.10                      # cwnd, rtt, retrans and congestion control per flow
sysctl net.ipv4.tcp_congestion_control net.ipv4.tcp_rmem net.ipv4.tcp_wmem
tc -s qdisc show dev eth0                  # drops and backlog in the local queue
mtr -rwc 100 10.50.0.10                    # latency, variation and loss along the path""",
        failures=(
            ("One stream is slow on a high latency link but many streams are fast", "Compare single and parallel iperf3 results and read retransmits", "Reduce path loss and allow large enough TCP buffers for the bandwidth-delay product"),
            ("Voice breaks up whenever a large copy runs", "Interface drops and queue counters on the WAN egress", "Shape to just under the link rate and give voice a small priority queue"),
            ("DSCP markings disappear partway along the path", "Capture on both sides of each device and compare the ToS byte", "Configure that device to trust or re-mark the class instead of clearing it"),
            ("Throughput is capped at about 100 Mbit/s on gigabit hosts", "ethtool eth0 for the negotiated speed", "Replace the faulty cable or port that forced a lower link speed"),
        ),
        real="""Performance work starts from a baseline recorded when things were healthy: RTT, loss and throughput per site pair, gathered by scheduled probes and SNMP or streaming telemetry. Capacity planning uses high percentiles of utilisation, because a five-minute average hides bursts that fill queues.

QoS is designed end to end with the application owners: which classes exist, who marks, and which device enforces. Network automation applies the same class map to every branch, since one inconsistent router breaks the chain. Cloud links behave differently: Direct Connect, ExpressRoute and VPN tunnels each have their own limits, so check the documented per-tunnel or per-flow ceiling before blaming the operating system. Storage replication, backup and database teams should be told what the WAN can really deliver when they set recovery objectives.""",
        quiz=(
            ("What limits one TCP connection on a long path with a small window?", "Window size divided by round-trip time", ("The DNS TTL", "The number of router hops alone", "The DSCP value"), "Only one window can be unacknowledged per round trip."),
            ("When does QoS change which packets get through first?", "When the outgoing link is congested", ("Whenever the link is idle", "Only during DNS lookups", "Only for encrypted traffic"), "With no queue there is nothing to reorder."),
            ("What is the difference between shaping and policing?", "Shaping queues excess traffic while policing drops it", ("Shaping encrypts and policing decrypts", "Shaping works only on ingress", "Policing adds bandwidth"), "Shaping adds delay; policing adds loss."),
        ),
    ),
    _P + "10-enterprise-wan-design": Entry(
        explain="""A WAN connects sites that you cannot cable yourself: branches, data centres and cloud regions. Design starts from requirements: which applications each site uses and where they live, how long a site may be down, how much bandwidth at peak, and what must be encrypted.

#### The building blocks

- **Carrier MPLS L3VPN**: a private routed service with SLAs and QoS classes; predictable and comparatively expensive. It is separated from other customers but not encrypted.
- **Internet with IPsec**: cheap and quick to install, variable in quality.
- **SD-WAN**: devices build encrypted overlays across any mix of links, measure loss and latency, and steer each application to the best path under central policy.
- **Cloud on-ramps**: private connections to providers, usually with a VPN as backup.

#### Topology and resilience

Hub-and-spoke is simple but hairpins cloud and branch-to-branch traffic through the hub. Full mesh is direct but grows with the square of the site count. Most designs are regional hubs with local internet breakout for trusted SaaS, which then needs security at the branch.

Two circuits are only redundant if they do not share a duct, a building entry, a provider backbone or a power feed. Use a dynamic routing protocol (usually BGP) so failure is detected and traffic moves, and BFD where faster detection is needed. Size the backup for the critical applications you intend to keep, and test failover on a schedule.""",
        diagram="""              HQ / DC1 ================ DC2
             /    \\   private links    /
     MPLS --+      +-- internet (IPsec overlay) --+
            |                                     |
        [branch A: MPLS + internet]     [branch B: 2 x internet, 2 ISPs]
                     \\------ local breakout ------> SaaS via secure web gateway""",
        example="""A company has a head office, a second data centre and 40 branches of 25 people on single MPLS circuits. Users complain that SaaS is slow, and one branch was down for a day after a cable cut.

Budget the bandwidth first: 25 people with voice, video meetings and SaaS might need 50 to 100 Mbit/s at peak; measure rather than assume. The design: SD-WAN appliances, a business internet circuit plus a second internet or 5G link from a different provider, local breakout for approved SaaS through a secure web gateway, and MPLS retired only after three pilot branches meet targets for a month.

Before cutover, record what normal looks like from a branch.

Illustrative output (not captured from a live system):

```bash
$ mtr -rwc 100 10.1.0.10
HOST: branch07-probe        Loss%   Snt   Last   Avg  Best  Wrst StDev
  1.|-- 10.70.0.1            0.0%   100    0.4   0.5   0.3   1.9   0.2
  2.|-- 10.255.7.1           0.0%   100   11.8  12.1  11.5  19.4   1.1
  3.|-- 10.1.0.10            0.0%   100   12.3  12.6  11.9  20.2   1.2
```

Those figures become the acceptance test for the new links, along with a pulled-cable test during a call.""",
        commands="""mtr -rwc 100 10.1.0.10            # baseline latency and loss from each site
traceroute -n saas.example.com    # does SaaS traffic break out locally or hairpin through HQ?
show ip bgp summary               # (router CLI) every expected WAN peer is Established
show ip route 10.70.0.0           # (router CLI) which circuit currently carries a branch prefix
show bfd neighbors                # (router CLI) fast failure detection sessions, where configured""",
        failures=(
            ("Both circuits of a site fail together", "Ask both carriers for their physical route and building entry", "Buy diverse paths and entries, or use cellular as the second medium"),
            ("Failover happens but applications still drop", "Measure backup link utilisation during the test", "Size the backup for critical traffic and apply QoS to drop the rest first"),
            ("Return traffic takes a different circuit and a firewall drops it", "Trace in both directions and read firewall session logs", "Align routing preference on both ends so flows stay symmetric"),
            ("A dead link keeps receiving traffic for a long time", "Time the failover and check which mechanism detects loss", "Use BFD or SD-WAN path probes instead of relying on long protocol timers"),
        ),
        real="""WAN design is a contract and operations exercise as much as a technical one: lead times of weeks for circuits, SLA terms, a single inventory of circuit IDs and carrier contacts, and a runbook for opening a carrier fault with evidence.

Templates from the SD-WAN controller or Ansible keep 40 branches identical, and changes roll out to a pilot group first. Monitoring tracks each underlay circuit as well as the overlay, so a site silently running on its backup is noticed before the second failure. The WAN connects to identity and security: branch breakout is safe only with a secure web gateway or SASE service authenticating users through the company IdP, and firewall and flow logs from every site feed the SIEM.""",
        quiz=(
            ("What makes two WAN circuits genuinely redundant?", "They share no physical path or provider dependency", ("They have the same bandwidth", "They use the same router port", "They are billed separately"), "Shared ducts or backbones fail together."),
            ("What is the main drawback of pure hub-and-spoke for SaaS users?", "Traffic detours through the hub, adding delay and load", ("Branches cannot use private addresses", "Routing protocols cannot run", "Encryption becomes impossible"), "Local breakout removes the hairpin."),
            ("Why is MPLS L3VPN not sufficient for confidentiality?", "It separates customers but does not encrypt traffic", ("It sends traffic over the public web unfiltered", "It cannot carry TCP", "It exposes private addresses to every customer"), "Add IPsec or MACsec where policy requires encryption."),
        ),
    ),
}

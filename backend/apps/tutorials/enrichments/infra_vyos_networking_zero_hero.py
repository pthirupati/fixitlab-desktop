"""VyOS networking: zero to hero (ten course modules). Scenario: a hosting company's data centre edge.

Syntax is that of the VyOS 1.4 (sagitta) train unless stated. Node names change between releases.
"""
from __future__ import annotations

from .entry import Entry

_P = "vyos-networking-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-installation-and-initial-config": Entry(
        explain="""VyOS ships as an ISO and as cloud or virtual machine images. Booting the ISO gives a **live** system: everything works, but nothing persists. `install image` copies it to disk, after which the configuration lives in `/config/config.boot`. The default account on a fresh ISO is `vyos` with password `vyos`, so changing it is the first task.

VyOS is image based. Each version is installed as a complete, separate image on the same disk. `add system image <url or file>` adds a new one and carries the configuration across, migrating syntax where needed; the old image remains bootable, which is your rollback. Do not expect ordinary Debian package changes with `apt` to survive an upgrade: the supported way to change the system is the configuration tree.

Release choice matters. Rolling releases are frequent nightly builds; long-term support releases are maintained for production and have their own access terms. Pin a version per environment.

A sound first configuration sets the hostname, management address and default route, name servers and NTP, SSH with key authentication (then password logins disabled), a firewall on the management path and remote syslog. On virtual machines, use the paravirtual NIC and disable source and destination checks or allow MAC changes where the hypervisor or cloud requires it for routing and VRRP.""",
        diagram="""ISO boot (live, RAM) --install image--> disk
                                          |-- image 1.4.0  (/config carried over)
                                          |-- image 1.4.1  <- default boot
                                          `-- previous image stays for rollback
first hours: hostname -> mgmt IP -> SSH keys -> NTP, DNS, syslog -> firewall""",
        example="""A new edge router VM `edge01` is installed from ISO. Configure management and key-only SSH from the console, keeping the console open until a key login has been proven.

```bash
$ configure
# set system host-name 'edge01'
# set interfaces ethernet eth0 address '10.0.9.11/24'
# set protocols static route 0.0.0.0/0 next-hop 10.0.9.1
# set system name-server '10.0.0.53'
# set service ntp server 10.0.0.123
# set service ssh port '22'
# set system login user ops authentication public-keys laptop type 'ssh-ed25519'
# set system login user ops authentication public-keys laptop key '<base64 key body>'
# commit
```

After `ssh ops@10.0.9.11` works with the key, set `service ssh disable-password-authentication`, delete or re-password the `vyos` account, then `commit` and `save`. In 1.3 NTP lived under `system ntp`.

Illustrative output (not captured from a live system):

```bash
$ show system image
The system currently has the following image(s) installed:

Name     Default boot    Running
-------  --------------  ---------
1.4.0    Yes             Yes
```""",
        commands="""install image                          # from the live ISO: install to disk
show version                           # release, build and platform
show system image                      # installed images and which boots by default
add system image https://mirror.example.com/vyos-new.iso   # upgrade alongside the current image
set system image default-boot          # operational mode: choose another image to boot
show interfaces                        # confirm NIC names match cabling before going further""",
        failures=(
            ("All configuration is gone after the first reboot", "show system image and whether the ISO is still attached as boot device", "Run install image and boot from the disk instead of the live ISO"),
            ("Interfaces are numbered differently from the cabling", "Compare MAC addresses in show interfaces with the hypervisor", "Set the hardware MAC binding so each ethN maps to the intended NIC"),
            ("Locked out after disabling password authentication", "Use the console and read the SSH log", "Verify a key login in a second session before disabling passwords"),
            ("New image boots but part of the configuration is missing", "Read the boot and config migration messages", "Boot the previous image and test the upgrade with a copy of the configuration first"),
        ),
        real="""A hosting company builds routers the same way every time: a pinned image, a base configuration generated from inventory, and a console path through the hypervisor or a serial server. Ansible applies the site-specific parts, and the commit archive stores each version off the box.

Upgrades go to the standby router of a redundant pair first, run for some days, then the roles are swapped. The router authenticates engineers through TACACS+ or RADIUS tied to the company directory, sends syslog to the central platform and is polled by SNMP or scraped by an exporter. Cloud deployments are created by Terraform from a marketplace or self-built image, with initial settings supplied by cloud-init.""",
        quiz=(
            ("What happens to changes made in a live ISO session after reboot?", "They are lost because nothing was installed to disk", ("They are saved to the ISO", "They move to the next router", "They persist in NVRAM"), "Install the image first."),
            ("Why is VyOS image upgrade easy to roll back?", "The previous image remains installed and bootable", ("Upgrades never change anything", "The ISO stores a diff", "apt can downgrade every package"), "Each version is a separate image."),
            ("What should be verified before disabling SSH password logins?", "That a key-based login already works", ("That NTP is disabled", "That OSPF is running", "That the router has two CPUs"), "Otherwise only the console remains."),
        ),
    ),
    _P + "02-interfaces-zones-and-firewall": Entry(
        explain="""An edge router's firewall protects two different things: **the router itself** and **what is behind it**. In VyOS 1.4 and later these are separate base chains: `firewall ipv4 input filter` for traffic to the router, `firewall ipv4 forward filter` for traffic through it, and `output filter` for traffic it generates. Named rule sets (`firewall ipv4 name X`) are reusable and are entered by a `jump` rule or by a zone pair. IPv6 has its own parallel tree, so an IPv4-only policy leaves IPv6 open.

Rules are processed by number, first match wins, then the chain's `default-action`. Leave gaps in numbering. **Groups** hold addresses, networks, ports and interfaces, so a rule reads as intent and membership changes without editing rules.

State matters: accept established and related, drop invalid, then permit new connections explicitly. A `global-options state-policy` can do this for every chain at once.

Interfaces carry descriptions, MTU and addresses; bonds (LACP) and VLAN `vif` subinterfaces build on them. For a router with many trust levels, zone policies are easier to audit than one forward chain. Protect the control plane: only management networks may reach SSH, only configured peers may reach BGP, and ICMP should be rate limited rather than blocked.""",
        diagram="""internet -- eth0 [ edge01 ] eth1.100 -- customer web servers
                     |       eth1.200 -- customer databases
                     |       eth2      -- management 10.0.9.0/24
  input filter  : who may talk TO edge01 (mgmt SSH, BGP peers)
  forward filter: what may pass THROUGH (web 80/443, nothing to databases)""",
        example="""Default-deny both chains on a new edge, using groups so that adding a web server does not change any rule.

```bash
$ configure
# set firewall group address-group WEB-SERVERS address '198.51.100.10'
# set firewall group network-group MGMT network '10.0.9.0/24'
# set firewall global-options state-policy established action 'accept'
# set firewall global-options state-policy related action 'accept'
# set firewall global-options state-policy invalid action 'drop'
# set firewall ipv4 input filter default-action 'drop'
# set firewall ipv4 input filter rule 10 action 'accept'
# set firewall ipv4 input filter rule 10 source group network-group 'MGMT'
# set firewall ipv4 input filter rule 10 destination port '22'
# set firewall ipv4 input filter rule 10 protocol 'tcp'
# set firewall ipv4 forward filter default-action 'drop'
# set firewall ipv4 forward filter rule 10 action 'accept'
# set firewall ipv4 forward filter rule 10 destination group address-group 'WEB-SERVERS'
# set firewall ipv4 forward filter rule 10 destination port '80,443'
# set firewall ipv4 forward filter rule 10 protocol 'tcp'
# commit-confirm 5
```

The drop default also affects outbound connections from the servers, which need their own rules, and BGP peers need an input rule before this goes on a live edge. Test, then `confirm`.

Illustrative output (not captured from a live system):

```bash
$ show firewall ipv4 input filter
Rule     Action    Protocol      Packets    Bytes
10       accept    tcp                42     2520
default  drop      all              1893   110214
```

Column layout varies between releases.""",
        commands="""show firewall                                  # every rule set with counters
show firewall ipv4 forward filter              # one chain
show firewall group                            # group membership
show log firewall                              # hits from rules that have logging enabled
set firewall ipv4 input filter default-log     # (config mode) record what the default drops
show conntrack table ipv4                      # current sessions""",
        failures=(
            ("BGP sessions drop when the input filter is tightened", "Watch the default-drop counter and session state", "Permit TCP 179 from the configured peers before the default drop"),
            ("Servers cannot fetch updates after default deny", "Log the forward default and read the denied flows", "Add explicit outbound rules for the destinations servers need"),
            ("IPv6 services remain reachable despite the policy", "Connect over IPv6 and list the ipv6 firewall tree", "Write the equivalent rules in the IPv6 firewall chains"),
            ("A rule shows zero packets", "Check earlier rules and the chain it sits in", "Move the rule to the chain and position that actually sees the traffic"),
        ),
        real="""For a hosting company each customer VLAN gets a generated rule set from the order system: the ports the customer bought and nothing else. Groups are populated by automation from inventory, so decommissioning a server removes its access.

Firewall logs go to the SIEM, rate limited, and counters are exported for graphing so a jump in drops is visible during an attack or a bad deployment. The router is not the only control: upstream DDoS scrubbing handles volumetric floods that would fill the uplink before any local rule runs, and host firewalls protect servers from neighbours in the same VLAN, whose traffic never reaches the router.""",
        quiz=(
            ("Which VyOS chain filters an SSH login to the router?", "input filter", ("forward filter", "output filter", "postrouting"), "The destination is the router itself."),
            ("Two servers in one VLAN attack each other. Why can't the router's forward rules stop it?", "Their traffic is switched and never reaches the router", ("The router encrypts it", "Forward rules apply only to UDP", "VLANs disable firewalls"), "Use host firewalls or private VLAN features."),
            ("What is the benefit of address groups in rules?", "Membership can change without editing the rules", ("Rules run without connection tracking", "IPv6 is covered automatically", "Default action becomes accept"), "Rules express intent; groups hold data."),
        ),
    ),
    _P + "03-static-and-dynamic-routing": Entry(
        explain="""VyOS uses FRRouting for dynamic protocols and the Linux kernel for forwarding. `show ip route` presents both: each entry has a source code, an administrative distance and a metric, and the selected one is marked.

Static routes on an edge router do more than point somewhere. A **blackhole** route for your own aggregate drops traffic for unused addresses instead of bouncing it between you and your provider, and gives BGP a stable prefix to announce. A route with a next hop that is only reachable through another route is resolved recursively, which can behave unexpectedly if the only resolving route is the default.

Sometimes one table is not enough. **Policy routing** selects a different table based on the source or other match, so traffic from a particular customer network leaves by a particular provider. **VRFs** give fully separate tables and interfaces, which keeps management traffic, or one tenant, apart from the production table.

Dynamic routing earns its complexity when paths can fail. Choose OSPF inside your own network and BGP at the borders, filter whatever crosses between them, and use BFD when the few seconds or minutes of default timers are too slow. Be careful with redistribution: `redistribute connected` without a route map publishes every interface subnet, including management.""",
        diagram="""                     main table: default -> ISP-A
edge01 --eth0--> ISP-A
       --eth3--> ISP-B   table 100: default -> ISP-B
          ^
          |  policy route on eth1: source 198.51.100.64/26 -> table 100
customer VLANs on eth1""",
        example="""One customer pays to leave via ISP-B while everyone else uses ISP-A. Give their source subnet its own table.

```bash
$ configure
# set protocols static route 0.0.0.0/0 next-hop 192.0.2.1
# set protocols static table 100 route 0.0.0.0/0 next-hop 192.0.2.5
# set policy route CUSTB rule 10 source address '198.51.100.64/26'
# set policy route CUSTB rule 10 set table '100'
# set policy route CUSTB interface 'eth1.300'
# set protocols static route 198.51.100.0/24 blackhole distance '254'
# commit
```

In some releases the policy is attached from the interface side instead of with `policy route ... interface`, so check yours. Think about traffic between customers: a default-only table 100 would send it out to ISP-B, so add rules excluding local destinations or add those routes to the table.

Illustrative output (not captured from a live system):

```bash
$ show ip route table 100
S>* 0.0.0.0/0 [1/0] via 192.0.2.5, eth3
$ traceroute 203.0.113.99 source-address 198.51.100.65
 1  192.0.2.5 (192.0.2.5)  0.712 ms
```

Also tell the customer that inbound traffic is decided by BGP announcements, not by this policy, so return traffic may still arrive through ISP-A.""",
        commands="""show ip route                              # selected routes marked >, kernel-installed marked *
show ip route static
show ip route table 100                    # the alternate table
show ip route 203.0.113.99                 # decision for one destination in the main table
show vrf                                   # configured VRFs and their interfaces
monitor traffic interface eth3             # confirm traffic really leaves the second provider""",
        failures=(
            ("Policy-routed customer loses access to other local subnets", "Trace from the source and read table 100", "Exclude local destinations from the policy or add their routes to that table"),
            ("Traffic loops between edge and provider for unused addresses", "Traceroute an unassigned address in your block", "Add a high-distance blackhole route for the whole aggregate"),
            ("Static route stays although the path beyond is dead", "Ping past the next hop while the route is installed", "Use a routing protocol or BFD to detect failure beyond the local link"),
            ("Management subnet shows up at a neighbour", "Read the routes advertised to that neighbour", "Filter redistribution with a route map listing only intended prefixes"),
        ),
        real="""Edge routing is documented per prefix: who announces it, who may use it and which path is preferred. Customer-specific policy routes are generated from the order system, because hand-added exceptions are forgotten and confuse later troubleshooting.

Monitoring records the number of routes per source and alerts on unexpected change, with traffic graphs per uplink to show whether policy is doing what was sold. Changes go to one router of the pair first. Servers and hypervisors behind the edge see only a gateway address, so the hosting team can move routing policy without touching them, while the billing team relies on per-uplink usage from flow export to charge correctly.""",
        quiz=(
            ("What is the purpose of a blackhole route for your own aggregate?", "Discard traffic for unused addresses and anchor the announcement", ("Block all customers", "Increase bandwidth", "Encrypt the prefix"), "More specific routes still carry real traffic."),
            ("How can one source subnet use a different default gateway?", "Policy routing to a separate table", ("A second hostname", "Raising the OSPF hello timer", "Source NAT alone"), "Normal routing looks only at destination."),
            ("Why filter redistribute connected?", "It would otherwise advertise every interface subnet", ("It disables static routes", "It only works with filters", "It resets BGP sessions hourly"), "Management and peering subnets should stay private."),
        ),
    ),
    _P + "04-ospf-and-bgp-fundamentals": Entry(
        explain="""A data centre edge usually runs both protocols, each for one job. **OSPF** carries the infrastructure: loopbacks and link subnets, so every router can reach every other and reconverge quickly. **BGP** carries the things that need policy: customer prefixes and internet routes, between your routers (iBGP) and with providers (eBGP).

The iBGP sessions are built between **loopback** addresses, which stay up as long as any path exists. That needs `update-source` set to the loopback and OSPF advertising it. A route learned from a provider keeps the provider's next-hop address inside your AS, so the edge router applies `nexthop-self` toward its iBGP peers.

The two protocols fail differently. OSPF neighbours need matching area, timers, MTU and subnet. BGP needs TCP reachability on port 179, the expected AS numbers and, for eBGP peers that are not directly connected, multihop settings. A BGP session can be Established while exchanging nothing useful because a filter removed everything.

Do not redistribute internet routes into OSPF; it is not built to carry them. Instead, originate a default into OSPF from the edge if internal devices need one. Give each router a fixed router ID equal to its loopback, and use documentation or private AS numbers only in labs and private networks.""",
        diagram="""   ISP-A (AS 64500)                              ISP-B (AS 64501)
        | eBGP                                        | eBGP
   [edge01 lo 10.255.0.1] ====== iBGP over lo ====== [edge02 lo 10.255.0.2]
        |        \\_________ OSPF area 0 ___________/       |
        `------------------- [core switches] --------------'""",
        example="""Bring up OSPF, then iBGP between the two edges of AS 65020. On edge01:

```bash
$ configure
# set interfaces loopback lo address '10.255.0.1/32'
# set protocols ospf parameters router-id '10.255.0.1'
# set protocols ospf area 0 network '10.255.0.1/32'
# set protocols ospf area 0 network '10.254.0.0/30'
# set protocols bgp system-as '65020'
# set protocols bgp neighbor 10.255.0.2 remote-as '65020'
# set protocols bgp neighbor 10.255.0.2 update-source '10.255.0.1'
# set protocols bgp neighbor 10.255.0.2 address-family ipv4-unicast nexthop-self
# commit
```

Verify in dependency order: OSPF neighbour Full, loopback of the peer in the routing table, then the BGP session.

Illustrative output (not captured from a live system):

```bash
$ show ip route 10.255.0.2
O>* 10.255.0.2/32 [110/2] via 10.254.0.2, eth2
$ show ip bgp summary
Neighbor        V    AS  MsgRcvd MsgSent   Up/Down State/PfxRcd
10.255.0.2      4 65020       31      33  00:12:05            2
```

Shut the direct link: the session should survive through the core path, which is the reason for using loopbacks.""",
        commands="""show ip ospf neighbor                        # Full to each adjacent router
show ip ospf route                           # what OSPF itself computed
show ip bgp summary                          # session state and prefixes received
show ip bgp                                  # table with next hops, local-pref and AS path
show ip bgp neighbors 10.255.0.2 advertised-routes
show log | match bgpd                        # session resets and their reason""",
        failures=(
            ("iBGP session never establishes between loopbacks", "Ping the peer loopback sourced from your own", "Advertise both loopbacks in OSPF and set update-source on each side"),
            ("Provider routes are on edge02 but marked unusable", "show ip bgp for the next-hop address", "Configure nexthop-self on the router that learns the route from outside"),
            ("Session resets with a message about the AS number", "Read the notification in the log", "Set remote-as to the number the peer actually uses"),
            ("Router CPU and OSPF database balloon", "Look for BGP redistribution into OSPF", "Remove redistribution of internet routes and originate only a default"),
        ),
        real="""The routing design fits on one page and both edges are generated from it: loopback plan, areas, sessions, filters. New engineers can predict every table from that page, which is the test of a good design.

Monitoring treats three things separately: OSPF adjacency, BGP session and received prefix count. Route-change and session logs go to the central log platform, so an outage can be tied to a flap or a provider change. FRRouting is the same engine used on many Linux platforms, and Kubernetes CNIs or MetalLB can peer with these routers to announce service addresses, which puts the application platform inside the routing design and means its sessions need filters too.""",
        quiz=(
            ("Why source iBGP sessions from loopbacks?", "The session survives the failure of any single physical link", ("Loopbacks are faster than Ethernet", "BGP cannot use interface addresses", "It removes the need for OSPF"), "The IGP finds another path to the loopback."),
            ("Which protocol should carry provider routes between your edges?", "iBGP", ("OSPF", "ARP", "DHCP relay"), "OSPF is for infrastructure reachability."),
            ("What does nexthop-self change?", "The advertised next hop becomes the advertising router", ("The AS path is removed", "Local preference is reset", "The router ID changes"), "Peers then need only reach your loopback."),
        ),
    ),
    _P + "05-nat-pat-and-load-balancing": Entry(
        explain="""On a hosting edge, most public-facing servers have private addresses and are reached through translation. **Destination NAT** maps a public address and port to a server. **Source NAT** decides which public address that server uses outbound; for mail or for partner allow lists this must be a specific address, not whatever masquerade picks. A **1:1 mapping** combines the two for one host.

Rules are evaluated by number. Since translation state is created for the first packet, changing a rule does not move existing connections until they end or their conntrack entries are cleared.

VyOS offers two different kinds of load balancing. **WAN load balancing** spreads outbound flows over several uplinks, with health tests per uplink and weights; each flow stays on one uplink, and source NAT must match the uplink chosen. The separate **reverse proxy** load balancing (HAProxy based) distributes inbound requests to backends. They solve opposite problems.

Health testing decides whether this is useful: testing only the next hop says the cable works, not that the provider reaches the internet, so test a stable target beyond it. Stateful features also interact with high availability: the standby needs connection state synchronised or translations break on failover.""",
        diagram="""client -> 203.0.113.20:443 --DNAT--> 10.20.0.11:443  (web01)
web01 -> internet          --SNAT--> 203.0.113.20     (same address out)

outbound balancing:  LAN eth2 --> weight 2 --> eth0 ISP-A  (health: ping 192.0.2.53)
                              \\-> weight 1 --> eth1 ISP-B  (health: ping 192.0.2.54)""",
        example="""Move a customer mail relay `10.20.0.25` behind public `203.0.113.25` in both directions.

```bash
$ configure
# set nat destination rule 25 inbound-interface name 'eth0'
# set nat destination rule 25 destination address '203.0.113.25'
# set nat destination rule 25 protocol 'tcp'
# set nat destination rule 25 destination port '25'
# set nat destination rule 25 translation address '10.20.0.25'
# set nat source rule 25 outbound-interface name 'eth0'
# set nat source rule 25 source address '10.20.0.25'
# set nat source rule 25 translation address '203.0.113.25'
# set nat source rule 1000 outbound-interface name 'eth0'
# set nat source rule 1000 source address '10.20.0.0/24'
# set nat source rule 1000 translation address 'masquerade'
# commit
```

Rule 25 sits below the general rule 1000 in number, so it is matched first. Had it been numbered 1100, the relay would leave with the router's address and its mail would be rejected for failing SPF and reverse DNS checks. The public address also has to be routed to this router or configured on eth0.

Illustrative output (not captured from a live system):

```bash
$ show nat source statistics
Rule    Packets    Bytes    Interface
25          118     7080    eth0
1000       5521   402210    eth0
```""",
        commands="""show nat source rules
show nat destination rules
show nat source statistics                 # which rule outbound traffic really uses
show conntrack table ipv4                  # active translations
reset conntrack                            # operational mode; drops tracked state, so use with care
show wan-load-balance                      # uplink health and state (1.4 syntax)""",
        failures=(
            ("Server's outbound traffic uses the wrong public address", "show nat source statistics for the matching rule", "Give the specific source NAT rule a lower number than the general one"),
            ("Changed NAT rule seems ignored by ongoing traffic", "Find the old mapping in the conntrack table", "Clear the affected connection state so new flows use the new rule"),
            ("Balancer keeps using an uplink that reaches nothing", "Read the health test target and status", "Test a target beyond the provider gateway instead of the next hop"),
            ("Packets for the public address never arrive", "Capture on the WAN interface for that address", "Route the address to the router or configure it on the WAN interface"),
        ),
        real="""Public addresses are a scarce inventory: each mapping records customer, server, ports and ticket, and automation removes it when the service is cancelled. Unused mappings pointing at reassigned private addresses expose the wrong customer's server, so reconciliation runs regularly.

Web traffic for many customers usually goes to a load balancer pair that terminates TLS and routes by host name, using one address for many sites; the router then only translates or routes to that pair. Flow logs or conntrack events may be needed to answer abuse reports about which inside host used a public address at a time. Monitoring graphs conntrack usage, because a flood or a chatty application can fill the table.""",
        quiz=(
            ("Which NAT rule wins when two match the same outbound packet?", "The one with the lower rule number", ("The one with the longer prefix", "The newest one", "Masquerade always wins"), "Order your exceptions first."),
            ("What does WAN load balancing keep on one uplink?", "Each individual flow", ("All traffic from the site", "Only DNS", "Inbound connections from one country"), "Balancing is per flow, not per packet."),
            ("Why might a new DNAT rule not affect a long-running connection?", "Its translation was fixed when the connection was first tracked", ("NAT rules apply only after reboot", "DNAT ignores TCP", "The connection is encrypted"), "New connections use the new rule."),
        ),
    ),
    _P + "06-ipsec-and-wireguard-vpn": Entry(
        explain="""A hosting company needs two kinds of VPN: tunnels to customers' offices, and remote access for its own engineers. IPsec usually serves the first because every firewall vendor speaks it. **WireGuard** often serves the second because it is small and simple.

WireGuard has no negotiation of algorithms and no connection state to manage. Each side has a key pair, and each **peer** is defined by its public key and its **allowed IPs**. That list does double duty, called cryptokey routing: outbound, it selects which peer a destination is encrypted to; inbound, a decrypted packet is accepted only if its source is in that peer's list. A wrong entry therefore silently drops traffic in one direction.

It runs over UDP on a port you choose. The server does not need to know a roaming client's address: it learns it from the last authenticated packet. Clients behind NAT set **persistent keepalive** so the mapping stays open. There are no user names or passwords, so identity, multi-factor authentication and offboarding must be handled around it: one key per device, recorded with its owner, removed when they leave.

Compare with IPsec: IKE negotiates proposals and can use certificates and extended authentication, and is often required by customer standards. Neither replaces a firewall; decide what tunnel users may reach.""",
        diagram="""engineer laptop 10.99.0.2 --UDP 51820--> [ edge01 wg0 10.99.0.1 ] --> mgmt 10.0.9.0/24
   allowed-ips on laptop: 10.99.0.1/32, 10.0.9.0/24
   allowed-ips on edge01 for this peer: 10.99.0.2/32

customer office == IKEv2 / ESP ==> [ edge01 vti ] --> that customer's VLAN only""",
        example="""Give engineer Priya access to the management network.

```bash
$ generate pki wireguard key-pair
$ configure
# set interfaces wireguard wg0 address '10.99.0.1/24'
# set interfaces wireguard wg0 port '51820'
# set interfaces wireguard wg0 private-key '<server private key>'
# set interfaces wireguard wg0 peer priya-laptop public-key '<laptop public key>'
# set interfaces wireguard wg0 peer priya-laptop allowed-ips '10.99.0.2/32'
# set firewall ipv4 input filter rule 40 action 'accept'
# set firewall ipv4 input filter rule 40 protocol 'udp'
# set firewall ipv4 input filter rule 40 destination port '51820'
# commit
```

The laptop generates its own private key, which never leaves it. Its configuration lists the router as endpoint, allowed IPs `10.99.0.1/32, 10.0.9.0/24` (a split tunnel, so other traffic stays local) and a keepalive of 25 seconds. Forward rules then limit `10.99.0.0/24` to the management hosts needed.

Illustrative output (not captured from a live system):

```bash
$ show interfaces wireguard wg0 summary
peer: <laptop public key>
  allowed ips: 10.99.0.2/32
  latest handshake: 41 seconds ago
  transfer: 18.22 KiB received, 92.10 KiB sent
```

A missing "latest handshake" means keys, endpoint or UDP reachability; a handshake without access points to routing, allowed IPs or the firewall.""",
        commands="""generate pki wireguard key-pair                # create keys (1.4)
show interfaces wireguard wg0 summary          # latest handshake and transfer per peer
monitor traffic interface eth0 filter 'udp port 51820'   # are packets arriving at all
show vpn ike sa                                # customer IPsec tunnels
show vpn ipsec sa
show log vpn ipsec""",
        failures=(
            ("No WireGuard handshake ever appears", "Capture UDP on the listening port while the client connects", "Open the UDP port and correct the endpoint and public keys"),
            ("Handshake succeeds but no traffic passes", "Compare allowed IPs on both sides with the real source addresses", "List each side's tunnel and destination prefixes in the peer's allowed IPs"),
            ("Tunnel dies after a few idle minutes behind home NAT", "Watch the latest handshake age", "Set persistent keepalive on the client behind NAT"),
            ("Departed engineer can still connect", "Review configured peers against the staff list", "Delete that peer's public key and rotate anything it could reach"),
        ),
        real="""Peer definitions are generated from a repository that maps each device key to a person in the company directory, and offboarding removes it in the same pipeline that disables the account. Where policy requires MFA per session, a VPN product or an identity-aware proxy is layered in front, because plain WireGuard authenticates only keys.

Customer IPsec tunnels are built from an agreed parameter sheet, landed in that customer's VRF or zone so one customer can never reach another, and monitored by SA state plus a probe. Handshake age and tunnel byte counters are exported to Prometheus or the monitoring system. Both types of tunnel need their ports allowed in the edge input filter and in upstream DDoS filtering.""",
        quiz=(
            ("What does allowed-ips do for packets received from a WireGuard peer?", "Accepts them only if the inner source address is listed", ("Encrypts them a second time", "Translates them to public addresses", "Adds them to DHCP"), "It acts as a per-peer source filter."),
            ("How does a WireGuard server find a roaming client?", "From the source of the client's last authenticated packet", ("From DNS records", "From a DHCP lease", "From ARP"), "The endpoint updates as the client moves."),
            ("Why is one key per device important?", "A lost or retired device can be removed without affecting others", ("Keys raise throughput", "WireGuard limits keys to one hour", "It avoids UDP"), "Shared keys cannot be revoked selectively."),
        ),
    ),
    _P + "07-qos-and-traffic-shaping": Entry(
        explain="""A hosting edge uses traffic control for two different purposes: **selling a rate** (a customer bought 100 Mbit/s) and **protecting classes** when an uplink is full (management and real-time traffic before backups).

Linux, and so VyOS, controls what leaves an interface. In VyOS 1.4 policies live under `qos policy` and are attached with `qos interface ethX egress`. A **shaper** (based on HTB) divides a total into classes. Each class has a guaranteed `bandwidth`, an optional `ceiling` up to which it may borrow when others are idle, a `priority` for the order of borrowing, and a queue type such as fq-codel for fairness within it. A class with a ceiling equal to its bandwidth is a hard cap; a higher ceiling allows bursting into unused capacity. A **limiter** instead drops excess inbound traffic.

Because shaping applies on egress, a customer's **download** is shaped on the interface facing the customer and their **upload** on the interface facing the provider. Classification matches addresses, ports or DSCP; after source NAT, packets leaving the WAN carry the public address, so match on something that survives translation, or shape before it.

Guarantees must add up to no more than the parent, and the parent should not exceed the real link. Shaping costs CPU, so test at the rates you sell.""",
        diagram="""uplink 1 Gbit/s egress policy UPLINK (HTB)
  |-- class 10  mgmt/BGP    50 Mbit  priority 0   may borrow to 1 Gbit
  |-- class 20  realtime   200 Mbit  priority 1
  |-- class 30  backups    100 Mbit  ceiling 300 Mbit
  `-- default   everyone   600 Mbit  fq-codel, borrows freely""",
        example="""Off-site backups from `10.30.0.0/24` saturate the 1 Gbit/s uplink at night and raise latency for customers. Cap them, but let them use spare capacity up to 300 Mbit/s.

```bash
$ configure
# set qos policy shaper UPLINK bandwidth '950mbit'
# set qos policy shaper UPLINK class 30 bandwidth '100mbit'
# set qos policy shaper UPLINK class 30 ceiling '300mbit'
# set qos policy shaper UPLINK class 30 match BK ip source address '10.30.0.0/24'
# set qos policy shaper UPLINK class 30 queue-type 'fq-codel'
# set qos policy shaper UPLINK default bandwidth '600mbit'
# set qos policy shaper UPLINK default ceiling '100%'
# set qos policy shaper UPLINK default queue-type 'fq-codel'
# set qos interface eth0 egress 'UPLINK'
# commit
```

The parent is set just below the line rate so the queue forms here. If these hosts are source translated on eth0, the source match will not see the original address: match the destination backup site instead.

Illustrative output (not captured from a live system):

```bash
$ tc -s class show dev eth0
class htb 1:1e parent 1:1 prio 0 rate 100Mbit ceil 300Mbit
 Sent 48211004416 bytes 33102145 pkt (dropped 1822, overlimits 90311)
```

Traffic counted in the backup class proves the match works.""",
        commands="""show qos                                   # policies and interfaces (output varies by release)
tc -s class show dev eth0                  # bytes, drops and overlimits per class
tc -s qdisc show dev eth0                  # queue types and backlog
monitor bandwidth interface eth0           # live rate
show hardware cpu                          # capacity context before shaping at high rates""",
        failures=(
            ("All traffic lands in the default class", "Compare class byte counters while generating test traffic", "Match on addresses or markings as they appear on that egress interface"),
            ("Customer download speed is not limited", "Check which interface the policy is attached to", "Shape download on the customer-facing egress rather than the provider side"),
            ("A class cannot use spare capacity", "Compare its bandwidth and ceiling values", "Raise the class ceiling above its guaranteed rate"),
            ("Throughput tops out well below the shaped rate", "Watch per-core CPU load during the test", "Add CPU or NIC queue capacity or move shaping closer to the customers"),
        ),
        real="""Sold rates come from the billing system: provisioning generates the customer's class, and cancellation removes it. The network team verifies with scheduled speed tests from a probe in a customer VLAN, since a misclassified customer either gets free bandwidth or opens a complaint.

Class counters and drops are graphed next to uplink utilisation and latency. When the default class drops constantly at peak, that is a capacity decision, not a QoS tweak. Upstream providers generally ignore your markings, so protection for inbound floods needs their help or a scrubbing service. Backup and storage teams should also rate limit their own jobs, which is cheaper than absorbing them at the edge.""",
        quiz=(
            ("What does a class ceiling control?", "The maximum rate it can reach by borrowing unused capacity", ("The guaranteed rate", "The number of hosts", "The inbound drop rate only"), "Bandwidth is the guarantee; ceiling is the cap."),
            ("Where do you shape a customer's download?", "Egress of the interface facing the customer", ("Egress of the provider interface", "On the BGP session", "In the DHCP server"), "Shaping acts on traffic being sent."),
            ("Why set the parent slightly below the uplink speed?", "So congestion and queuing happen on the router", ("So BGP stays Established", "So NAT can run", "So packets are encrypted"), "Otherwise the queue forms in equipment you do not control."),
        ),
    ),
    _P + "08-high-availability-and-vrrp": Entry(
        explain="""Hosts have one default gateway. **VRRP** lets two routers share it: a virtual address owned by whichever router is **master**. The master sends advertisements (every second by default); if the backup stops hearing them it takes over and announces the address with gratuitous ARP so switches and hosts update. The higher priority wins, and by default a returning higher-priority router preempts.

A router with several interfaces needs every VRRP group to move together, or traffic enters through one router and leaves through the other. A **sync group** makes the members fail over as a unit. Track or group the WAN side too, otherwise a router that lost its uplink remains master of the LAN.

Stateful firewalls and NAT add a second problem: the backup has no connection table. **conntrack-sync** replicates it over a dedicated link so established sessions survive failover. VPN sessions and BGP peerings are not moved by VRRP; BGP should run on both routers with its own sessions, and IPsec needs a design for re-establishment.

VRRP advertisements are multicast, so switches, hypervisors and clouds must permit them; many public clouds do not support VRRP and use API-based address moves instead. A **split brain** (both master) happens when the two cannot hear each other while both serve hosts.""",
        diagram="""                 VIP 198.51.100.1 (public)   sync-group EDGE
       [edge01 prio 200 MASTER] ==== eth3 conntrack-sync ==== [edge02 prio 100]
                 VIP 10.20.0.1 (servers' gateway)
                              |
                        server VLAN hosts""",
        example="""Make server gateway `10.20.0.1` redundant, moving together with the outside address. On edge01:

```bash
$ configure
# set high-availability vrrp group LAN interface 'eth1'
# set high-availability vrrp group LAN vrid '10'
# set high-availability vrrp group LAN address '10.20.0.1/24'
# set high-availability vrrp group LAN priority '200'
# set high-availability vrrp group WAN interface 'eth0'
# set high-availability vrrp group WAN vrid '20'
# set high-availability vrrp group WAN address '198.51.100.1/29'
# set high-availability vrrp group WAN priority '200'
# set high-availability vrrp sync-group EDGE member 'LAN'
# set high-availability vrrp sync-group EDGE member 'WAN'
# set service conntrack-sync interface eth3
# set service conntrack-sync failover-mechanism vrrp sync-group 'EDGE'
# commit
```

edge02 is identical with priority 100 and its own interface addresses. In 1.3 the virtual address node was `virtual-address`. SNAT must translate to the virtual public address, not masquerade to the interface address, or sessions break despite synced state.

Illustrative output (not captured from a live system):

```bash
$ show vrrp
Name    Interface      VRID  State      Priority
------  -----------  ------  -------  ----------
LAN     eth1             10  MASTER          200
WAN     eth0             20  MASTER          200
```

Test by rebooting edge01 during a long download and watching whether it continues.""",
        commands="""show vrrp                                   # state per group, both routers
show conntrack-sync statistics              # entries being replicated (release dependent)
monitor traffic interface eth1 filter 'vrrp'   # advertisements and who sends them
show log | match -i vrrp                    # transitions with timestamps
show interfaces                             # where the virtual address currently sits""",
        failures=(
            ("Both routers report MASTER", "Capture VRRP on each side to see whether advertisements arrive", "Permit VRRP multicast through the switches, hypervisor and input filter"),
            ("Gateway moves but return traffic takes the other router", "Compare state of all groups after failover", "Put the inside and outside groups in one sync group"),
            ("Existing sessions reset at every failover", "Check conntrack sync and the NAT translation address", "Synchronise connection state and translate to the virtual address"),
            ("Failover loops back and forth after a flapping router returns", "Read transition times in the log", "Disable preemption or add a preempt delay so recovery is controlled"),
        ),
        real="""Redundancy is only real if it is exercised: a scheduled monthly switchover during a quiet window, with a probe recording the interruption. Monitoring alerts on every state transition and especially on two masters or none, and on the backup being unhealthy, since that is silent.

Configuration drift is the usual cause of a failed failover: a firewall rule added on the master only. Generate both routers from one source and compare them automatically. The pair must also be independent below: separate hypervisor hosts with anti-affinity rules, separate power and separate switches. Upstream, the provider needs to deliver its link to both routers, usually through a pair of switches, and BGP on each router handles provider failure.""",
        quiz=(
            ("What does a VRRP sync group achieve?", "All member groups change state together", ("Connection tables are replicated", "BGP sessions move across", "Both routers forward the same address at once"), "State replication is conntrack-sync's job."),
            ("Why translate to the virtual address when using NAT with VRRP?", "The address survives failover so synced sessions remain valid", ("It increases port count", "VRRP forbids masquerade syntax", "It encrypts advertisements"), "An interface address belongs to one router."),
            ("What most often causes split brain?", "The routers cannot receive each other's advertisements", ("Equal hostnames", "A slow DNS server", "Too many static routes"), "Each assumes the other has failed."),
        ),
    ),
    _P + "09-isp-and-wan-design": Entry(
        explain="""A company with its own AS number and address space behaves like a small ISP, and the internet trusts what it announces. Design starts with three kinds of BGP neighbour. **Transit** providers carry you to everywhere and are paid. **Peers**, often met at an internet exchange, exchange their own and customers' routes. **Customers** buy transit from you. The export rule follows the money: customer routes go to everyone; routes learned from peers or transit go only to customers. Breaking it is a route leak.

#### Hygiene at the border

- Accept from each neighbour only what it should send: customer prefix lists, maximum-prefix limits, rejection of private and reserved space and of your own prefixes.
- **RPKI** origin validation: publish ROAs for your prefixes and reject routes whose origin is invalid.
- **BCP 38** source filtering: drop packets from customers whose source address is not theirs, so your network cannot be used for spoofed attacks.
- Protect the control plane with filters on who may reach TCP 179 and use session authentication.
- Communities tag where a route came from, so export policy matches tags instead of long prefix lists.

Capacity and resilience are planned per failure: if one transit fails, the remaining links must carry the peak.""",
        diagram="""   transit A            transit B              internet exchange (peers)
      \\                     |                      /
       \\___________[ border01 ]===iBGP===[ border02 ]_____/
                              |
                  customers (BGP or static), prefix-filtered, anti-spoofing
  export: customer routes -> all ; peer/transit routes -> customers only""",
        example="""A new BGP customer (AS 65111) owns `203.0.113.0/24`. Accept that prefix only, cap the count, tag it, and reject RPKI-invalid routes everywhere.

```bash
$ configure
# set policy prefix-list CUST111 rule 10 action 'permit'
# set policy prefix-list CUST111 rule 10 prefix '203.0.113.0/24'
# set protocols rpki cache 10.0.0.33 port '3323'
# set protocols rpki cache 10.0.0.33 preference '1'
# set policy route-map CUST111-IN rule 5 action 'deny'
# set policy route-map CUST111-IN rule 5 match rpki 'invalid'
# set policy route-map CUST111-IN rule 10 action 'permit'
# set policy route-map CUST111-IN rule 10 match ip address prefix-list 'CUST111'
# set policy route-map CUST111-IN rule 10 set community add '64510:100'
# set protocols bgp neighbor 192.0.2.10 remote-as '65111'
# set protocols bgp neighbor 192.0.2.10 address-family ipv4-unicast maximum-prefix '5'
# set protocols bgp neighbor 192.0.2.10 address-family ipv4-unicast route-map import 'CUST111-IN'
# commit
```

Community syntax differs slightly between releases. Export maps toward transit and peers permit only routes carrying your own or customer communities, so anything untagged cannot leak.

Illustrative output (not captured from a live system):

```bash
$ show ip bgp neighbors 192.0.2.10 routes
   Network          Next Hop            Metric LocPrf Weight Path
*> 203.0.113.0/24   192.0.2.10               0             0 65111 i
```""",
        commands="""show ip bgp summary                                  # sessions and prefix counts
show ip bgp neighbors 192.0.2.10 routes              # accepted from that neighbour
show ip bgp neighbors 192.0.2.1 advertised-routes    # exactly what you tell transit
show ip bgp community 64510:100                      # routes carrying the customer tag
show rpki cache-connection                           # validator session
show rpki prefix 203.0.113.0/24                      # ROA data (release dependent)""",
        failures=(
            ("Peer routes appear in the announcements to transit", "Read advertised routes to the transit neighbour", "Export only customer and own communities to transit and peers"),
            ("Customer session drops with a maximum prefix notification", "Count what the customer is sending", "Have the customer fix its export filter before clearing the limit"),
            ("Some networks cannot reach your prefix", "Check the RPKI validity of your announcement from outside", "Correct the ROA so it authorises your origin AS and prefix length"),
            ("Abuse reports of spoofed traffic from your network", "Capture at the customer port for foreign source addresses", "Apply source address filtering on every customer-facing interface"),
        ),
        real="""Border configuration is generated from a database of neighbours, with prefix lists built from routing registry data and reviewed before deployment. A route leak is a public incident, so changes are peer reviewed and verified against external route collectors immediately afterwards.

Operations monitor session state, prefix counts, traffic per neighbour from flow export (NetFlow, IPFIX or sFlow) and receive hijack alerts for their prefixes. The RPKI validator is infrastructure too: run two, and monitor freshness. Commercial and security teams are involved, because transit contracts, peering agreements and DDoS mitigation (scrubbing providers or remotely triggered blackholing communities) are part of the design and are needed before the attack, not during it.""",
        quiz=(
            ("Which routes should you advertise to a transit provider?", "Your own and your customers' routes", ("Everything in your table", "Only routes learned from peers", "Only the default route"), "Advertising peer or transit routes would offer free transit."),
            ("What does RPKI origin validation check?", "Whether the origin AS is authorised for the prefix", ("Whether the path is shortest", "Whether packets are encrypted", "Whether the link is congested"), "ROAs state which AS may originate which prefixes."),
            ("What does BCP 38 filtering prevent?", "Traffic with forged source addresses leaving your network", ("Route flapping", "Slow convergence", "Duplicate router IDs"), "It is filtering on source at the edge."),
        ),
    ),
    _P + "10-enterprise-troubleshooting": Entry(
        explain="""Faults on an edge pair are rarely one broken thing that stays broken. They are intermittent, affect some flows and not others, and often follow a change. The skill is to narrow by **what differs** between the flows that work and those that do not: size, direction, source, destination, time, or which router carried them.

Four patterns cover much of it.

**Asymmetric routing.** Out through edge01, back through edge02. Each firewall sees half a conversation and marks it invalid. Plain routers do not care; stateful ones do.

**State exhaustion.** The conntrack table fills, so new connections fail while existing ones continue.

**Partial reachability.** Some destinations fail because one provider or one BGP path is bad while the session stays up.

**Change residue.** A rule or route committed but never saved (gone after reboot), or applied on one router only (appears after failover).

Work from evidence with timestamps: the commit history, logs, counters that moved, and captures at the ingress and egress of the suspected router. Restore service first by the smallest reversible step, such as shifting VRRP mastership or lowering a BGP preference, then find the cause. Preserve the logs and state before rebooting, since a reboot destroys much of the evidence.""",
        diagram="""                     ISP-A              ISP-B
   client --> in via A  |                  |  <-- reply chooses B
                    [edge01]           [edge02]
                        |  SYN seen       |  SYN-ACK seen, no state -> "invalid"
                        +------ server VLAN ------+""",
        example="""After a planned reboot of edge01, about half of new customer connections fail. `show vrrp` shows edge02 master for the LAN but edge01 master for WAN: the two groups were never placed in a sync group, so preemption moved them differently. Replies leave through a router that never saw the request.

Illustrative output (not captured from a live system):

```bash
$ show vrrp
Name    Interface      VRID  State      Priority
------  -----------  ------  -------  ----------
LAN     eth1             10  BACKUP          200
WAN     eth0             20  MASTER          200
$ show system commit
0   2026-03-02 01:12:44 by ops via cli
    remove sync-group during VRRP test
```

The history explains it: someone removed the sync group while testing and saved it. Immediate action: restore the group with `commit-confirm`, verify both groups are master on the same router, then run a connection test from outside. Follow-up: add monitoring that alerts when the two groups' states differ, and a configuration check that compares the pair after every change.""",
        commands="""show system commit                              # what changed, when, by whom
show vrrp                                       # both routers: do all groups agree?
show conntrack statistics                       # table usage and drops (release dependent)
show log | match -i "conntrack|vrrp|bgp"        # events around the incident time
monitor traffic interface eth0 filter 'host 203.0.113.50 and tcp'    # is the reply arriving here
show firewall ipv4 forward filter               # invalid or default-drop counters rising
generate tech-support archive                   # snapshot state before rebooting""",
        failures=(
            ("Connections fail only when replies use the other router", "Capture the same flow on both edges", "Keep paths symmetric or synchronise connection state between the routers"),
            ("New sessions fail while established ones keep working", "Compare conntrack entries with the configured table size", "Raise the table size and remove the source of the connection flood"),
            ("Only destinations through one provider are unreachable", "Traceroute from both uplinks with the same source", "Lower preference on the faulty provider path and open a carrier ticket"),
            ("A fix made during the incident is lost at next reboot", "Compare running and saved configuration", "Save the verified change and record it in the source repository"),
        ),
        real="""Incident roles are agreed in advance: one person changes the routers, one communicates, one records the timeline. The runbook says how to drain a router (lower VRRP priority, prepend or lower preference in BGP) and how to verify the other has taken over.

Afterwards the review asks which monitor should have caught it and whether automation would have prevented it: a pipeline that renders both routers from the same data makes one-sided changes impossible. Correlating router syslog, provider status, server monitoring and the change calendar on one timeline usually finds the cause quickly. Customer support needs a plain statement of which services were affected and when, drawn from that same evidence.""",
        quiz=(
            ("Why does asymmetric routing break a stateful firewall pair?", "The router receiving the reply has no record of the connection", ("Replies use a different protocol", "BGP rejects return traffic", "ARP is disabled on replies"), "State lives on the router that saw the first packet unless synchronised."),
            ("What should you do before rebooting a misbehaving router?", "Capture logs and state", ("Delete the configuration", "Disable logging", "Change the router ID"), "Volatile evidence is lost on reboot."),
            ("Existing downloads continue but new connections fail. What do you suspect first?", "A full connection tracking table", ("A broken cable", "An expired DNS zone", "A wrong subnet mask on clients"), "Established entries already exist."),
        ),
    ),
}

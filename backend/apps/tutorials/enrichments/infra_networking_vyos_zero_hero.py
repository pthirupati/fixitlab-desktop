"""Networking and VyOS: zero to hero (ten course modules). Scenario: a clinic group with VyOS routers.

VyOS syntax is that of the 1.4 (sagitta) train and later unless stated; 1.3 differs, notably for firewall, NAT and QoS.
"""
from __future__ import annotations

from .entry import Entry

_P = "networking-vyos-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-osi-model-and-packet-flow": Entry(
        explain="""The layer model becomes concrete when you follow one packet through a router. VyOS is a Linux distribution with a single configuration system, so its forwarding path is the Linux kernel's path.

A frame arrives on an interface. The NIC checks it and the kernel accepts it if the destination MAC is the router's own. The IP packet is then handled in a fixed order. In **prerouting**, connection tracking identifies the flow and destination NAT rewrites the destination if a rule matches. The **routing decision** follows: is this packet for the router itself, or should it be forwarded, and out of which interface? Forwarded packets pass the **forward** filter; packets for the router pass the **input** filter. Finally **postrouting** applies source NAT, the egress queue applies QoS, ARP finds the next hop and a new frame leaves.

That order answers many practical questions. Because destination NAT happens before filtering, a forward firewall rule for a port forward must match the internal (translated) address. Because source NAT happens after filtering, outbound rules see the original private source. Because SSH to the router is input traffic, a forward rule cannot protect it.

At layer 2, a VyOS router only hears frames addressed to it, broadcasts and multicasts, unless an interface is part of a bridge. The TTL is decreased at every routed hop, which is what traceroute uses to list them.""",
        diagram="""eth1 (LAN) --frame--> [ prerouting: conntrack, DNAT ]
                                  |
                           routing decision
                     for me /            \\ for someone else
                [ input filter ]      [ forward filter ]
                      |                       |
               router services        [ postrouting: SNAT ]
                                              |
                                  QoS queue -> ARP -> eth0 (WAN)""",
        example="""At a clinic, reception PC `10.10.1.20` cannot open `https://records.example.com`. Capture on both sides of the VyOS router and compare: whatever changes or disappears between the two captures happened inside the router.

Illustrative output (not captured from a live system):

```bash
$ monitor traffic interface eth1 filter 'host 10.10.1.20 and tcp port 443'
IP 10.10.1.20.50512 > 198.51.100.80.443: Flags [S], seq 1001, length 0
$ monitor traffic interface eth0 filter 'host 198.51.100.80'
IP 10.10.1.20.50512 > 198.51.100.80.443: Flags [S], seq 1001, length 0
```

The packet was forwarded, but it left the WAN interface with its private source address. The provider cannot route a reply to `10.10.1.20`, so the client times out. The fault is in postrouting: no source NAT rule matches this new subnet. Adding a masquerade rule and repeating the capture shows the router's public address as the source and the reply returning. No firewall rule was involved, which two captures established in under a minute.""",
        commands="""show interfaces                                  # state and address of each interface
monitor traffic interface eth1 filter 'host 10.10.1.20'   # what arrives from the LAN
monitor traffic interface eth0 filter 'host 198.51.100.80'  # what leaves toward the WAN
show ip route 198.51.100.80                      # the routing decision for that destination
show arp                                         # next-hop MAC resolution
show conntrack table ipv4                        # flows the router is tracking, with translations""",
        failures=(
            ("Packets arrive on the LAN side but never leave the WAN side", "show ip route for the destination and the forward filter counters", "Add the missing route or permit the flow in the forward filter"),
            ("Packets leave the WAN with a private source address", "Capture on the egress interface", "Add a source NAT rule covering that inside subnet"),
            ("A port forward is configured yet connections are dropped", "Check which address the firewall rule matches", "Write the filter rule against the translated inside address, not the public one"),
            ("Router cannot be pinged although it forwards traffic", "Inspect the input filter rather than the forward filter", "Permit the required management traffic in the input filter"),
        ),
        real="""Knowing the order of operations is what lets a network team review a change on paper: which hook will a new rule run in, and what address will it see. Teams keep the router configuration in Git by archiving it on every commit, and review firewall and NAT changes together.

The same path appears across the company. Docker and Kubernetes use the same netfilter hooks on their hosts to publish ports and implement Services, so a NAT puzzle on a node is solved the same way. Cloud route tables and security groups are managed versions of the routing and filtering steps. SNMP or a node exporter collects interface counters, and remote syslog carries firewall drops to the SIEM, where a sudden rise from one inside host often reveals malware or a misconfigured device.""",
        quiz=(
            ("For a forwarded packet, what happens before the routing decision?", "Destination NAT", ("Source NAT", "Egress queuing", "Building the outgoing frame"), "The route must be chosen for the translated destination."),
            ("Which filter controls SSH connections to the router itself?", "The input filter", ("The forward filter", "Source NAT", "The egress shaper"), "Traffic addressed to the router is not forwarded."),
            ("Two captures show a packet entering eth1 but not leaving eth0. Where is the fault?", "Inside the router: routing or filtering", ("On the client's DNS settings", "On the remote web server", "In the provider's network"), "The captures bracket the router."),
        ),
    ),
    _P + "02-ip-addressing-and-subnetting": Entry(
        explain="""On a router, the addressing plan turns into interfaces. Each subnet needs a gateway address on the router, and that connected subnet appears in the routing table automatically.

A clinic usually separates reception, medical devices, guest Wi-Fi and management. One physical port can carry all of them as **802.1Q VLAN subinterfaces**, which VyOS calls `vif`: `eth1.10`, `eth1.20` and so on. The switch port facing the router must be a trunk carrying the same VLAN IDs. Separate subnets give a place to filter between groups; hosts in one subnet talk directly and the router never sees that traffic.

Sizing follows the device count with room to grow. A `/26` (62 usable) suits 30 medical devices; guest Wi-Fi needs far more addresses than staff because visitors come and go. Keep each clinic in one block, such as `10.10.0.0/20` for the first and `10.10.16.0/20` for the second, so a single summary route or VPN selector covers a whole site.

VyOS can serve DHCP for each subnet. The range should leave space for static assignments at the bottom, devices that must keep an address should use static mappings keyed by MAC, and lease time should match churn: hours for guests, days for staff. Remember that isolation is not automatic. Once the router has interfaces in several subnets it routes between them unless a firewall says otherwise.""",
        diagram="""switch trunk (VLANs 10,20,30,99)
        |
     eth1 [ vyos clinic01 ] eth0 --- ISP
        |-- eth1.10  10.10.1.1/24   reception
        |-- eth1.20  10.10.2.1/26   medical devices
        |-- eth1.30  10.10.4.1/22   guest Wi-Fi
        `-- eth1.99  10.10.0.1/28   management""",
        example="""Build the reception and device VLANs with DHCP. The device VLAN has 40 monitors today, so a /26 with 62 usable addresses is enough, with `.2` to `.19` kept for static equipment and `.20` to `.62` for leases. If growth passes 40 leases this scope fills, so the review note says to renumber to /25 before adding the next ward.

```bash
$ configure
# set interfaces ethernet eth1 vif 10 address '10.10.1.1/24'
# set interfaces ethernet eth1 vif 20 address '10.10.2.1/26'
# set service dhcp-server shared-network-name DEVICES subnet 10.10.2.0/26 range 0 start '10.10.2.20'
# set service dhcp-server shared-network-name DEVICES subnet 10.10.2.0/26 range 0 stop '10.10.2.62'
# set service dhcp-server shared-network-name DEVICES subnet 10.10.2.0/26 option default-router '10.10.2.1'
# set service dhcp-server shared-network-name DEVICES subnet 10.10.2.0/26 subnet-id '20'
# commit
```

The `option` level and `subnet-id` belong to VyOS 1.4 and later; older releases place `default-router` directly under the subnet.

Illustrative output (not captured from a live system):

```bash
$ show interfaces
Interface    IP Address      S/L  Description
eth1         -               u/u
eth1.10      10.10.1.1/24    u/u
eth1.20      10.10.2.1/26    u/u
```""",
        commands="""show interfaces                      # each vif should be u/u with the planned address
show ip route connected              # one connected route per subnet
show dhcp server leases              # who holds which address, and when it expires
show dhcp server statistics          # pool usage per scope
monitor traffic interface eth1 filter 'port 67 or port 68'   # DHCP requests arriving with VLAN tags""",
        failures=(
            ("Devices on one VLAN get no DHCP lease", "Capture on the parent interface for tagged requests from that VLAN", "Allow the VLAN on the switch trunk that faces the router"),
            ("Commit fails while defining a DHCP scope", "Compare the scope's subnet with the addresses configured on interfaces", "Make the DHCP subnet match the interface prefix exactly"),
            ("Guest devices can open the medical device web pages", "Try the connection and read the forward filter", "Add firewall rules that deny traffic from the guest VLAN to internal subnets"),
            ("Guest Wi-Fi stops issuing addresses at lunchtime", "show dhcp server statistics for the guest pool", "Enlarge the guest subnet or shorten its lease time"),
        ),
        real="""A multi-site organisation keeps one template: the same VLAN numbers mean the same thing at every clinic, and only the second or third octet changes. Ansible renders each router's configuration from a site record in NetBox or a YAML file, which prevents typos and overlapping ranges.

Addressing drives other systems. Network access control or RADIUS places devices into the right VLAN, the medical device vendor's firewall requirements name these subnets, monitoring discovers hosts by range, and the VPN to head office advertises the site block. Alert on DHCP pool usage above about 80 percent. When a clinic outgrows a subnet, renumbering medical equipment needs a scheduled window with the clinical engineering team, so generous initial sizing is cheaper than tight sizing.""",
        quiz=(
            ("What must the switch port facing eth1 be configured as?", "A trunk carrying the router's VLAN IDs", ("An access port in VLAN 10", "A port with spanning tree root priority", "A mirror port"), "Each vif expects tagged frames."),
            ("What appears in the routing table when you give eth1.20 the address 10.10.2.1/26?", "A connected route for 10.10.2.0/26", ("A default route through 10.10.2.1", "A static route for each host", "A blackhole route"), "Connected subnets are installed automatically."),
            ("Does creating separate VLANs on a router isolate them?", "No, the router routes between them until a firewall blocks it", ("Yes, VLANs can never communicate", "Yes, unless DHCP is enabled", "No, VLAN tags are ignored by routers"), "Separation at layer 2 is not a policy at layer 3."),
        ),
    ),
    _P + "03-routing-static-routes-and-ospf-basics": Entry(
        explain="""A router knows its connected subnets. Everything else must be told to it, either by you (static routes) or by another router (a routing protocol).

A **static route** names a destination prefix and a next hop. It is predictable and cheap, but it remains installed as long as the outgoing interface can reach the next hop's subnet, even if something beyond is dead. A **floating static** is a second route to the same prefix with a higher administrative distance, used only when the first disappears, which is useful for a backup link.

**OSPF** is a link-state protocol. Neighbours discover each other with hello packets, form an adjacency when area, timers, subnet, MTU and authentication agree, and flood link-state advertisements. Every router in an area then holds the same map and runs a shortest-path calculation with interface cost as the weight. When a link fails, the change is flooded and everyone recalculates, typically within seconds (faster with BFD or shorter timers).

Small organisations put everything in area 0. Set the router ID explicitly so it does not change when addresses change, and make LAN interfaces **passive**: their subnets are still advertised, but no hellos are sent toward user machines, so nobody can inject routes from a desk port. When the same prefix is offered by several sources, the longest prefix is chosen first and then the lowest distance: static is 1 and OSPF 110 by default.""",
        diagram="""clinic01 (10.10.0.0/20)                    hq (10.0.0.0/20)
   [R1] eth2 172.16.0.1 ---- fibre ---- 172.16.0.2 eth2 [R2]   OSPF area 0
   [R1] eth0 ---- internet VPN (backup) ---- eth0 [R2]
                floating static, distance 200, used only if OSPF routes go""",
        example="""Clinic 1 has a new dedicated fibre link to head office and keeps the old VPN as backup. OSPF runs over the fibre; a floating static points at the VPN tunnel interface.

```bash
$ configure
# set protocols ospf parameters router-id '10.255.0.1'
# set protocols ospf area 0 network '172.16.0.0/30'
# set protocols ospf area 0 network '10.10.1.0/24'
# set protocols ospf interface eth1.10 passive
# set protocols static route 10.0.0.0/20 next-hop 172.31.255.2 distance '200'
# commit
```

Distance 200 is above OSPF's 110, so while the adjacency is up the OSPF route wins.

Illustrative output (not captured from a live system):

```bash
$ show ip ospf neighbor
Neighbor ID     Pri State      Dead Time  Address       Interface
10.255.0.2        1 Full/DR    35.210s    172.16.0.2    eth2:172.16.0.1
$ show ip route 10.0.0.0/20
Routing entry for 10.0.0.0/20
  Known via "ospf", distance 110, metric 20, best
```

Then test the backup for real: disable the fibre interface, confirm the route changes to static through the tunnel, run an application, and re-enable it. A backup route that has never carried traffic is an assumption.""",
        commands="""show ip route                      # S static, O OSPF, C connected; > marks the selected route
show ip ospf neighbor              # state should reach Full
show ip ospf interface             # area, timers, cost and passive status per interface
show ip route 10.0.0.0/20          # which source won for one prefix
show log | match ospf              # adjacency changes with timestamps""",
        failures=(
            ("No OSPF neighbour appears", "show ip ospf interface on both routers", "Make area, hello and dead timers and the subnet match on both ends"),
            ("Neighbours stick in ExStart or Exchange", "Compare interface MTU on both ends", "Set the same MTU on both sides of the link"),
            ("Neighbour is Full but a LAN is unreachable from HQ", "show ip route on the far router for that prefix", "Include the LAN subnet in the OSPF area or redistribute it deliberately"),
            ("Traffic still uses the VPN after the fibre recovers", "show ip route for the prefix and compare distances", "Give the backup static a higher distance than the OSPF route"),
        ),
        real="""Organisations choose static routes for single-homed stubs and OSPF once there are two paths or enough sites that manual routes become error-prone. Every static route gets a description of why it exists and who owns it.

Routing is monitored by state, not only by ping: alert when an OSPF neighbour leaves Full or when a site is running over its backup, otherwise the first failure goes unnoticed until the second. Configuration comes from the same Ansible role on every router, and a lab copy (VyOS runs well as a virtual machine) is used to rehearse changes. Cloud connections usually exchange routes with BGP instead, so the edge router redistributes a summarised set between the two protocols with a route map, never everything.""",
        quiz=(
            ("What makes a floating static route a backup?", "Its administrative distance is higher than the primary route's", ("Its prefix is shorter than the primary's", "It has no next hop", "It is only installed at boot"), "It is chosen only when the preferred route is gone."),
            ("What does setting an OSPF interface to passive do?", "Stops hellos on it while still advertising its subnet", ("Removes the subnet from OSPF", "Makes it the designated router", "Encrypts OSPF packets"), "User-facing ports need no neighbours."),
            ("Which mismatch commonly leaves neighbours stuck in ExStart?", "Interface MTU", ("Hostname", "Software vendor", "DNS server"), "Database description exchange fails when MTUs differ."),
        ),
    ),
    _P + "04-nat-pat-and-firewall-zones": Entry(
        explain="""NAT rewrites addresses; a firewall decides whether traffic is allowed. They are separate jobs that meet on the same router.

**Source NAT** changes the sender's address on the way out. With `masquerade` the router uses its outgoing interface address and distinguishes many inside hosts by source port, which is PAT. **Destination NAT** changes the target of inbound traffic, publishing an inside server. A client on the LAN that uses the public name of an inside server needs **hairpin NAT**, or split DNS that returns the inside address.

#### Zones

A zone-based firewall groups interfaces by trust: `WAN`, `STAFF`, `DEVICES`, `GUEST`, and `LOCAL` for the router itself. You then write one rule set per direction between zones, such as STAFF to DEVICES. Traffic between zones with no policy is dropped, and traffic within one zone is allowed by default. This reads like the security policy and avoids a single long rule list where one misplaced line opens everything.

Stateful rules accept `established` and `related` packets so replies return, then permit new connections selectively. In VyOS 1.4 and later, rule sets live under `firewall ipv4 name ...` and zones under `firewall zone ...`. The `LOCAL` zone catches people out: once zones exist, the router's own DHCP, DNS forwarding and SSH need explicit policies from the zones that use them.""",
        diagram="""          [ WAN ]
             |  eth0   SNAT masquerade outbound
          [ vyos ]--- LOCAL (the router itself)
        /     |      \\
  STAFF    DEVICES    GUEST
 eth1.10   eth1.20    eth1.30
 STAFF->WAN, STAFF->DEVICES 443 ; GUEST->WAN only ; DEVICES->WAN updates only""",
        example="""Publish a booking server `10.10.1.50` on port 443 and masquerade everything else.

```bash
$ configure
# set nat source rule 100 outbound-interface name 'eth0'
# set nat source rule 100 source address '10.10.0.0/20'
# set nat source rule 100 translation address 'masquerade'
# set nat destination rule 10 inbound-interface name 'eth0'
# set nat destination rule 10 protocol 'tcp'
# set nat destination rule 10 destination port '443'
# set nat destination rule 10 translation address '10.10.1.50'
# commit
```

The WAN to STAFF rule set must then permit destination `10.10.1.50` port 443, the translated address, because destination NAT already happened. The design review should object to publishing a server inside the staff subnet at all: a compromise there lands next to reception PCs. Moving it to its own DMZ zone costs one VLAN and two rule sets.

Illustrative output (not captured from a live system):

```bash
$ show conntrack table ipv4 | match 10.10.1.50
198.51.100.7:50122  203.0.113.10:443  tcp  ESTABLISHED
```

Conntrack listings vary between releases; confirm there that the public connection maps to the inside host.""",
        commands="""show nat source rules                # match criteria and translation of each rule
show nat source statistics           # packet counters: zero means the rule never matches
show nat destination statistics
show firewall                        # rule sets, default actions and hit counters
show conntrack table ipv4            # live translated flows
show log firewall                    # drops, when logging is enabled on the rule set""",
        failures=(
            ("Inside hosts cannot reach the internet", "show nat source statistics for a hit count", "Match the source NAT rule to the real outbound interface and inside subnet"),
            ("Outsiders cannot reach the published service", "show nat destination statistics, then the firewall drop counters", "Permit the translated inside address and port from the WAN zone"),
            ("Clients get no DHCP or DNS after zones were enabled", "Look for a policy from that zone to the local zone", "Add a zone policy permitting DHCP and DNS to the router"),
            ("LAN users cannot open the public name of an inside server", "Compare the DNS answer with the NAT rules", "Add hairpin NAT or serve the inside address through split DNS"),
        ),
        real="""Published services are inventoried with an owner, because forgotten port forwards are a common way in. Security reviews the zone matrix, not individual rules: who may start a connection to whom, and why.

VyOS configuration is archived on each commit, and changes are applied with commit-confirm so a mistaken LOCAL policy does not lock out the remote engineer. Larger sites put a reverse proxy or web application firewall in the DMZ in front of published applications, with certificates from the corporate PKI or ACME. Firewall logs go by syslog to the SIEM. In the cloud the equivalents are NAT gateways for outbound, load balancers for inbound and security groups for zones, all declared in Terraform.""",
        quiz=(
            ("What lets many inside hosts share one public address?", "Translating source ports as well as addresses", ("Assigning each host a public MAC", "Using a separate route per host", "Running DHCP on the WAN"), "Port numbers keep the flows apart."),
            ("With zones enabled, which zone covers traffic addressed to the router?", "The local zone", ("The WAN zone", "The forward zone", "No zone applies"), "Router services need policies too."),
            ("Which destination should the WAN firewall rule match for a port forward?", "The inside address after translation", ("The router's public address", "The client's address", "The provider's gateway"), "DNAT runs before the forward filter."),
        ),
    ),
    _P + "05-vyos-cli-and-configuration-management": Entry(
        explain="""VyOS keeps one configuration tree. There are two modes. **Operational mode** (`$` prompt) inspects and runs things: `show`, `ping`, `monitor`. **Configuration mode** (`#` prompt, entered with `configure`) edits the tree with `set` and `delete`.

Edits go into a candidate configuration and change nothing until **commit**, which validates them and applies only what differs. If validation fails, nothing from that commit should be assumed applied: read the message, then check with `compare`. A committed change is live but not permanent until **save** writes it to `/config/config.boot`. Forgetting `save` is the classic reason a fix disappears at reboot.

This model gives safety tools. `compare` shows the pending difference. `discard` abandons it. `commit-confirm` applies the change and, unless you type `confirm` within the given minutes, reverts it (by rebooting, the default behaviour on 1.4), which rescues you when a firewall or interface change cuts your own session. `rollback` returns to an earlier committed revision, and `show system commit` lists who changed what and when. Add a comment to each commit so that list is readable.

Because the whole router is one text tree, it can be diffed, archived automatically after every commit, rendered from templates and restored onto replacement hardware. Image upgrades install alongside the old image, so you can boot the previous one if the new one misbehaves.""",
        diagram="""set / delete            commit                     save
candidate config ---------> running config ----------> /config/config.boot
      |  compare               |  (live now)            (survives reboot)
      |  discard               |--> revision history --> rollback N
                               `--> commit-archive --> sftp / git server""",
        example="""You must change the management ACL on a clinic router two hundred kilometres away. A mistake would cut off SSH, so protect the change with a timer and record why it was made.

```bash
$ configure
# set firewall ipv4 name MGMT-IN rule 10 source address '10.0.9.0/24'
# compare
# commit-confirm 5 comment "CHG1042 new jump host subnet"
```

Open a second SSH session from the new subnet. Only if it logs in do you run `confirm` in the first, then `save`. If you are locked out, wait: the router reverts on its own.

Illustrative output (not captured from a live system):

```bash
# compare
[firewall ipv4 name MGMT-IN rule 10 source]
- address "10.0.8.0/24"
+ address "10.0.9.0/24"
```

The exact layout of `compare` differs between releases. Note that the revert after a timeout restarts the router on a default 1.4 setup, so even the safety net causes a short outage: schedule risky changes out of clinic hours.""",
        commands="""show configuration commands          # the whole config as set commands, good for review and diff
show system commit                   # revision history with user, time and comment
set system config-management commit-revisions 100    # (config mode) keep more revisions
set system config-management commit-archive location 'sftp://backup@10.0.9.20/vyos'   # archive each commit
show system image                    # installed images and the default boot image
add system image /tmp/vyos.iso       # install a new image alongside the current one""",
        failures=(
            ("Change disappears after a reboot", "Compare the running configuration with config.boot", "Run save after every commit that should persist"),
            ("Session freezes right after committing a firewall change", "Wait for the confirm timer, then read the commit history", "Use commit-confirm for any change that can affect management access"),
            ("Commit fails with a validation error", "Read the path named in the error and run compare", "Correct or delete the invalid node and commit again"),
            ("Upgrade causes a service to stop working", "Check the release notes and the migrated configuration", "Boot the previous image and test the upgrade in a lab before retrying"),
        ),
        real="""Treat router configuration like code. The commit archive feeds a Git repository, a scheduled job alerts when a router's configuration differs from the intended template, and Ansible (the vyos.vyos collection) applies reviewed changes with a commit comment that carries the ticket number.

Access is by named accounts with SSH keys, or TACACS+ or RADIUS backed by the company directory, so the history shows a person and not a shared login. Keep serial or out-of-band console access for the day remote recovery fails. A replacement router is built by installing the same image version and loading the archived configuration, then adjusting MAC-bound interface settings, which is worth rehearsing before it is needed.""",
        quiz=(
            ("After commit, what is still needed to keep a change across reboots?", "save", ("confirm", "compare", "discard"), "commit changes the running system; save writes the boot configuration."),
            ("What does commit-confirm protect against?", "A change that cuts off your own access", ("A full disk on the archive server", "An expired certificate", "A slow commit"), "Without confirmation the router reverts."),
            ("Where can you see who made earlier changes?", "show system commit", ("show interfaces", "show ip route", "show arp"), "It lists revisions with users and comments."),
        ),
    ),
    _P + "06-vpn-site-to-site-with-ipsec": Entry(
        explain="""A site-to-site VPN joins two private networks across the internet with encryption and authentication. IPsec does it in two negotiations.

**IKE** (use IKEv2) runs over UDP 500, moving to 4500 when NAT is detected. The peers authenticate each other with a pre-shared key or certificates, agree algorithms and derive keys with Diffie-Hellman. That produces the IKE security association. Inside it they negotiate **child SAs** for ESP, which encrypt the user traffic. ESP is IP protocol 50, or is carried in UDP 4500 through NAT. SAs have lifetimes and are rekeyed; with perfect forward secrecy each rekey uses a fresh Diffie-Hellman exchange.

Both ends must share at least one common proposal (encryption, integrity, DH group), matching identities and matching secrets. **Policy-based** VPNs select traffic by source and destination prefix pairs, which must mirror each other. **Route-based** VPNs use a virtual tunnel interface (VTI): you route into `vti0` like any link, which allows OSPF or BGP and simple failover.

Two details cause most trouble after the tunnel is up. Traffic to the remote site must be **excluded from source NAT**, or it leaves with the wrong address. And encapsulation reduces the usable MTU, so set a lower MTU or clamp TCP MSS on the tunnel. Use certificates when there are many sites, and never reuse one pre-shared key everywhere.""",
        diagram="""10.10.0.0/20 LAN                                        LAN 10.0.0.0/20
   |                                                          |
[clinic01] vti0 172.31.255.1 ===== IKEv2 + ESP ===== 172.31.255.2 vti0 [hq]
  203.0.113.10                     (internet)                  198.51.100.20
          UDP 500/4500 and ESP must pass both sides""",
        example="""A route-based tunnel from clinic 1. Head office mirrors it with the addresses and identities swapped.

```bash
$ configure
# set vpn ipsec interface 'eth0'
# set vpn ipsec ike-group IKE key-exchange 'ikev2'
# set vpn ipsec ike-group IKE proposal 1 encryption 'aes256gcm128'
# set vpn ipsec ike-group IKE proposal 1 hash 'sha256'
# set vpn ipsec ike-group IKE proposal 1 dh-group '19'
# set vpn ipsec esp-group ESP proposal 1 encryption 'aes256gcm128'
# set vpn ipsec authentication psk HQ id '203.0.113.10'
# set vpn ipsec authentication psk HQ id '198.51.100.20'
# set vpn ipsec authentication psk HQ secret 'use-a-long-random-value'
# set interfaces vti vti0 address '172.31.255.1/30'
# set vpn ipsec site-to-site peer HQ authentication mode 'pre-shared-secret'
# set vpn ipsec site-to-site peer HQ remote-address '198.51.100.20'
# set vpn ipsec site-to-site peer HQ local-address '203.0.113.10'
# set vpn ipsec site-to-site peer HQ ike-group 'IKE'
# set vpn ipsec site-to-site peer HQ vti bind 'vti0'
# set vpn ipsec site-to-site peer HQ vti esp-group 'ESP'
# set vpn ipsec site-to-site peer HQ connection-type 'initiate'
# set protocols static route 10.0.0.0/20 interface vti0
```

Identity and ESP-group node names moved between releases, so check the documentation for your version.

Illustrative output (not captured from a live system):

```bash
$ show vpn ike sa
Peer ID / IP        State    IKEVer
198.51.100.20       up       IKEv2
```""",
        commands="""show vpn ike sa                       # IKE must be up first
show vpn ipsec sa                     # child SAs; bytes counters should grow in BOTH directions
show log vpn ipsec                    # NO_PROPOSAL_CHOSEN, AUTHENTICATION_FAILED, TS_UNACCEPTABLE
restart vpn                           # renegotiate after a change
monitor traffic interface eth0 filter 'udp port 500 or udp port 4500 or esp'
show ip route 10.0.0.0/20             # the remote prefix should point at vti0""",
        failures=(
            ("NO_PROPOSAL_CHOSEN in the IPsec log", "Compare IKE and ESP proposals on both peers", "Configure at least one identical encryption, integrity and DH combination"),
            ("AUTHENTICATION_FAILED", "Check identities and the secret on each side", "Make the local and remote IDs and the pre-shared key agree"),
            ("Tunnel is up but bytes increase in one direction only", "Check routes and NAT rules on the silent side", "Exclude the remote prefix from source NAT and add the return route"),
            ("Small pings work but file copies stall", "ping -M do with decreasing sizes across the tunnel", "Lower the VTI MTU or clamp the TCP MSS"),
        ),
        real="""Tunnels are monitored from both ends: SA state, byte counters and a probe to a host on the far LAN, because IKE can be up while routing is broken. Keys or certificates have a rotation date in the change calendar, and certificate expiry is alerted well ahead.

The configuration for each site is generated from one template so that proposals never drift. The far end is often not VyOS: a cloud VPN gateway, a firewall from another vendor, or a partner. Exchange a written parameter sheet (IKE version, proposals, lifetimes, prefixes, NAT exemptions) before the call. AWS site-to-site VPN provides two tunnels per connection; configure both and use BGP so maintenance on one is invisible.""",
        quiz=(
            ("Which negotiation must succeed before ESP child SAs can exist?", "IKE", ("DHCP", "OSPF", "ARP"), "The child SAs are negotiated inside the IKE SA."),
            ("Why exclude VPN traffic from source NAT?", "Otherwise packets arrive with an address the far side does not expect", ("NAT would double the encryption", "ESP cannot carry private addresses", "The router would stop routing"), "The remote selectors and return routes expect real inside addresses."),
            ("What is the advantage of a VTI-based tunnel?", "Ordinary routing, including dynamic protocols, can use it", ("It needs no authentication", "It removes the MTU overhead", "It works without IKE"), "The tunnel behaves like an interface."),
        ),
    ),
    _P + "07-bgp-fundamentals-for-multi-homing": Entry(
        explain="""BGP exchanges reachability between autonomous systems (AS). It is how the internet chooses paths, and how you use two providers at once.

Peers talk over TCP 179. Each advertised prefix carries attributes, and the router picks one best path using them in order. The ones you tune most: **local preference** (higher wins, controls which exit your traffic takes), **AS path length** (shorter wins; prepending your own AS makes a path look worse to others), and **MED** (a hint to a single neighbouring AS). Outbound traffic is under your control; inbound traffic you can only influence, because other networks apply their own policies first.

True multi-homing needs your own AS number and provider-independent address space (or provider space both carriers agree to announce). The smallest IPv4 prefix generally accepted on the internet is a /24. Without those, use NAT with two uplinks and failover instead.

#### Filtering is mandatory

Announce only your own prefixes. If you pass routes from one provider to the other you become a transit path between them, which can attract traffic your links cannot carry. Accept only what you need: a default route, or full tables if the router has the memory. Set a maximum-prefix limit, filter private and reserved ranges, and validate origins with RPKI where possible.""",
        diagram="""                 AS 64500 (ISP-A)        AS 64501 (ISP-B)
                        |  primary               |  backup
   local-pref 200 in    |                        |  local-pref 100 in
   announce plain   [        hq vyos, AS 65010       ]  announce prepended
                                  |
                       198.51.100.0/24 (our prefix)""",
        example="""Head office takes a default route from two providers, prefers ISP-A both ways, and announces only its own /24.

```bash
$ configure
# set protocols bgp system-as '65010'
# set protocols bgp address-family ipv4-unicast network 198.51.100.0/24
# set policy prefix-list OURS rule 10 action 'permit'
# set policy prefix-list OURS rule 10 prefix '198.51.100.0/24'
# set policy route-map TO-ISPB rule 10 action 'permit'
# set policy route-map TO-ISPB rule 10 match ip address prefix-list 'OURS'
# set policy route-map TO-ISPB rule 10 set as-path prepend '65010 65010'
# set protocols bgp neighbor 192.0.2.5 remote-as '64501'
# set protocols bgp neighbor 192.0.2.5 address-family ipv4-unicast route-map export 'TO-ISPB'
```

A route map ends with an implicit deny, so nothing except `OURS` leaks to ISP-B. The ISP-A export map is the same without the prepend, and import maps set local preference 200 and 100. A blackhole static for the /24 makes the `network` statement have a matching route.

Illustrative output (not captured from a live system):

```bash
$ show ip bgp summary
Neighbor        V    AS  MsgRcvd MsgSent   Up/Down State/PfxRcd
192.0.2.1       4 64500      812     809  06:41:02            1
192.0.2.5       4 64501      803     806  06:39:47            1
```""",
        commands="""show ip bgp summary                                    # a number under State/PfxRcd means Established
show ip bgp                                            # all paths; > marks the best one
show ip bgp neighbors 192.0.2.1 advertised-routes      # must contain only your prefixes
show ip bgp neighbors 192.0.2.1 routes                 # what you accepted
show ip route bgp                                      # what reached the forwarding table""",
        failures=(
            ("Session stays in Active or Connect", "Ping the neighbour and check TCP 179 in the input filter", "Restore reachability and permit BGP from the peer address"),
            ("Your prefix is not advertised", "show ip route for the exact prefix", "Provide an exact matching route such as a blackhole static so the network statement applies"),
            ("The other provider's routes are being announced onward", "Check advertised routes to each neighbour", "Apply an export route map that permits only your own prefixes"),
            ("Inbound traffic ignores your preferred provider", "Look at the path from external looking glasses", "Prepend on the less preferred link or use the provider's traffic communities"),
        ),
        real="""BGP changes are high-consequence, so they are peer reviewed, applied with commit-confirm and verified from outside the network with looking glasses or route collectors. Providers are asked in advance to accept the prefix, and an RPKI ROA and routing registry object are created for it, or some networks will reject the announcement.

Monitoring covers session state, prefixes received and advertised, and traffic per uplink, plus an external alert if your prefix is seen from an unexpected origin. The same protocol connects the company to cloud providers over Direct Connect or ExpressRoute, and Kubernetes clusters use it too (MetalLB or Calico announcing service addresses to the top-of-rack router), so the filtering habits learned here apply there.""",
        quiz=(
            ("Which attribute do you raise to prefer one provider for outbound traffic?", "Local preference", ("MED on your announcements", "Your router ID", "The keepalive timer"), "Higher local preference wins inside your AS."),
            ("What does AS path prepending try to influence?", "Which path other networks use to reach you", ("Which path you use to leave", "The encryption of the session", "The size of your prefix"), "A longer path looks less attractive, though others may override it."),
            ("Why filter your BGP exports strictly?", "To avoid becoming a transit path or leaking routes", ("To speed up TCP handshakes", "To reduce DNS queries", "To enable NAT"), "Leaks can affect many networks, not only yours."),
        ),
    ),
    _P + "08-qos-shaping-and-bufferbloat": Entry(
        explain="""**Bufferbloat** is latency caused by oversized queues. When a link is full, packets wait in a large buffer in the modem or provider equipment, and everything behind them (voice, DNS, keystrokes) waits too. A link that shows 15 ms idle and several hundred milliseconds while uploading has this problem; more bandwidth only delays when it appears.

The queue must be somewhere you control. A **shaper** on the router limits sending to slightly below the real link rate, so the backlog forms in the router, where a modern queue algorithm can manage it, and not in the modem. **fq_codel** keeps a separate queue per flow and drops or marks packets when their waiting time stays above a small target. A sparse flow such as a call is served quickly while a bulk upload slows down to its share. **CAKE** combines shaping and fairness in one scheduler on releases that offer it.

Shaping works on **egress**: the router controls what it sends. Downloads are queued at the provider's side before reaching you; shaping the inbound direction (via an intermediate device) helps by making senders slow down, at some cost in throughput.

Set the shaper from a measured rate, not the advertised one, typically a little below it, then adjust until latency under load stays low. Re-measure when the circuit changes.""",
        diagram="""without shaping:  LAN --1G--> [router] --1G--> [modem: huge buffer] --20M--> ISP
                                                   latency grows here

with shaping:     LAN --1G--> [router: shape 18M + fq_codel] --> [modem: empty] --> ISP
                                queue is short, fair and under your control""",
        example="""A clinic has 100 down and 20 up. Each evening the imaging upload runs and phone calls become unusable. Measure latency while idle, then during an upload.

Illustrative output (not captured from a live system):

```bash
$ ping 198.51.100.20 count 20 | tail -1
rtt min/avg/max/mdev = 14.2/15.1/17.9/0.8 ms
$ ping 198.51.100.20 count 20 | tail -1
rtt min/avg/max/mdev = 38.6/412.7/655.3/171.2 ms
```

The second run was taken during the upload. Now shape the WAN egress to 18 Mbit/s with fair queuing:

```bash
$ configure
# set qos policy shaper WAN-UP bandwidth '18mbit'
# set qos policy shaper WAN-UP default bandwidth '100%'
# set qos policy shaper WAN-UP default queue-type 'fq-codel'
# set qos interface eth0 egress 'WAN-UP'
# commit
```

Repeat the loaded ping. The target is latency within a few tens of milliseconds of idle. If it is still high, the real uplink is slower than 18, so lower the figure; if it is low with room to spare, raise it gently. The cost is about ten percent of upload capacity in exchange for working calls. VyOS 1.3 used `traffic-policy` instead of `qos`.""",
        commands="""ping 198.51.100.20 count 50      # run once idle and once during a large upload, compare
show qos                          # (1.4+) policy applied per interface; output varies by release
tc -s qdisc show dev eth0         # drops, backlog and the queue types actually installed
show interfaces ethernet eth0     # errors and drops on the physical port
monitor bandwidth interface eth0  # live rate, to confirm the shaper holds""",
        failures=(
            ("Latency still spikes after adding a shaper", "Measure the real upload rate without the shaper", "Set the shaped rate below the measured bottleneck rate"),
            ("Upload is far slower than expected after shaping", "Check the units and value in the policy", "Correct the bandwidth value, noting that mbit and mbps are different units"),
            ("Downloads still cause lag although uploads are fixed", "Load only the download direction while pinging", "Add inbound shaping or a provider-side policy for the downstream queue"),
            ("The policy exists but has no effect", "Check which interface and direction it is attached to", "Attach the policy to the egress of the interface facing the bottleneck"),
        ),
        real="""Clinics and branch offices feel bufferbloat most because uplinks are small and backups, image uploads and cloud sync share them with voice and video. Teams measure latency under load during installation, record the chosen shaper values per site, and keep them in the site template.

Monitoring should graph latency to a fixed target alongside interface utilisation: rising latency at full utilisation is the signature. Schedule bulk jobs outside opening hours as well, since QoS shares pain but does not remove it. Coordinate with application teams (backup, imaging, endpoint management) about their own rate limits, and re-test after any circuit upgrade, because a stale shaper quietly caps a faster line.""",
        quiz=(
            ("Why shape slightly below the link rate?", "So the queue forms in the router where it can be managed", ("So the provider charges less", "So packets are encrypted", "So the modem can buffer more"), "A queue you do not control cannot be kept short."),
            ("What does fq_codel do for a voice call during a bulk upload?", "Serves its own sparse flow quickly instead of behind the bulk data", ("Drops the bulk upload entirely", "Increases the link speed", "Duplicates voice packets"), "Per-flow queues isolate flows from each other."),
            ("Which direction can a router shape most directly?", "Traffic it sends", ("Traffic already queued at the provider", "Traffic on other sites", "Traffic between two LAN hosts on a switch"), "Inbound packets have already crossed the bottleneck."),
        ),
    ),
    _P + "09-network-troubleshooting-toolkit": Entry(
        explain="""Each tool answers a different question, and using the wrong one gives false comfort.

| Question | Tool on VyOS |
|---|---|
| Is the interface up and clean? | `show interfaces`, `show interfaces ethernet eth0` |
| Who is the next hop's MAC? | `show arp` |
| Which route would be used? | `show ip route <address>` |
| Does the path work, and where does it stop? | `ping`, `traceroute`, `mtr` |
| What is actually on the wire? | `monitor traffic interface` |
| Is the router tracking or translating it? | `show conntrack table ipv4`, NAT statistics |
| Is a rule dropping it? | `show firewall`, `show log firewall` |
| What did the services say? | `show log`, `show log vpn ipsec` |

Ping tests ICMP only. A filter may block ICMP while the service works, or permit ICMP while TCP is blocked, so finish with a test of the real protocol. When you ping from the router itself the packet uses the router's address on the outgoing interface and passes the output and input hooks, not forward: success from the router does not prove a LAN host can get through. Use the source-address option to test from the LAN address, and then from a real host.

Captures on the router show traffic after it arrives and before it leaves, which pins a fault to inside or outside the device. Filter narrowly: a busy capture hides the packet you want and costs CPU.""",
        diagram="""question ladder (stop where the answer is "no")

 link up? --> ARP for next hop? --> route present? --> packet seen in?
   |               |                     |                  |
 cable/VLAN     subnet/VLAN         static/OSPF       upstream of router
                                                          |
                                packet seen out? --> reply comes back?
                                   |                      |
                              firewall / NAT        far side / return route""",
        example="""The label printer `10.10.1.80` at clinic 2 stopped receiving jobs from a head office server. Ping from the router succeeds, so someone has already concluded that the network is fine. Test what the application uses, TCP 9100, and capture on the printer's side of the router while the server retries.

Illustrative output (not captured from a live system):

```bash
$ ping 10.10.1.80 count 2
64 bytes from 10.10.1.80: icmp_seq=1 ttl=64 time=0.42 ms
$ monitor traffic interface eth1.10 filter 'host 10.10.1.80 and tcp port 9100'
IP 10.0.4.12.49822 > 10.10.1.80.9100: Flags [S], length 0
IP 10.10.1.80.9100 > 10.0.4.12.49822: Flags [S.], length 0
IP 10.0.4.12.49822 > 10.10.1.80.9100: Flags [S], length 0
```

The SYN reaches the printer and the printer answers, but the server keeps retrying, so the SYN-ACK is lost on the way back. A capture on the router's WAN or tunnel interface shows whether it leaves. Here it left by the internet interface, because a recent static route change no longer covered `10.0.4.0/24` on the tunnel. Correct the route, then print a test label.""",
        commands="""show interfaces                               # u/u, addresses
show ip route 10.0.4.12                       # the RETURN route matters as much as the forward one
ping 10.0.4.12 source-address 10.10.1.1       # source from the LAN side
mtr 10.0.4.12                                 # live per-hop view
monitor traffic interface vti0 filter 'host 10.0.4.12'
show firewall                                 # which rule's counter rises while you test
force commit-archive                          # snapshot config before changing it (release dependent)""",
        failures=(
            ("Ping works but the application cannot connect", "Test the actual TCP port and capture it", "Permit the service port in the path or repair the service rather than trusting ping"),
            ("The router reaches the server but LAN hosts cannot", "Ping with the LAN address as source and read NAT and forward rules", "Fix the forward rule or NAT exemption that applies to host traffic"),
            ("Capture shows requests leaving and no replies", "Check the far side's route back to this subnet", "Restore the return route on the remote router"),
            ("Interface errors climb and throughput drops", "show interfaces ethernet for error and drop counters", "Replace the cable or transceiver and check speed and duplex negotiation"),
        ),
        real="""A shared runbook lists these checks in order with expected good output for each site, so a second-line engineer can gather evidence before escalating. Remote syslog keeps the logs when the router reboots, and SNMP or streaming metrics preserve history that a live command cannot show, such as when errors started.

Always collect the time, source, destination and port: the firewall team searches logs by them, the application team correlates them with their errors, and the provider asks for them with a traceroute. Capture files can contain patient or customer data, so store them as sensitive information, delete them after the case, and avoid capturing payload when headers answer the question.""",
        quiz=(
            ("Why can a successful ping from the router mislead you?", "It does not take the same forwarding, filtering and NAT path as a LAN host", ("Ping always uses TCP", "Routers answer their own pings from cache", "ICMP ignores routing tables"), "Router-originated traffic is not forwarded traffic."),
            ("A capture shows SYN in and SYN-ACK back from the server, yet the client retries. Where is the fault?", "On the return path", ("In the server's listener", "In the client's DNS", "In the DHCP scope"), "The server answered; the answer did not arrive."),
            ("Which command shows the actual bytes on an interface?", "monitor traffic interface", ("show ip route", "show system commit", "show arp"), "It runs a packet capture."),
        ),
    ),
    _P + "10-enterprise-wan-design-patterns": Entry(
        explain="""With many sites, the design question changes from "how do I connect two routers" to "which pattern stays manageable at fifty".

**Hub and spoke.** Every branch tunnels to head office. Configuration is simple and security is central, but branch-to-branch traffic makes two trips and the hub is a single point of failure.

**Dual hub.** Each branch has tunnels to two hubs and runs a routing protocol over both, so losing a hub only changes routes. This is the usual baseline for resilience.

**Full mesh.** Lowest latency between sites, but the number of links is n(n-1)/2: 10 sites need 45, 50 sites need 1225. Only practical when built dynamically.

**Dynamic spoke-to-spoke (DMVPN).** Spokes register with hubs using NHRP over multipoint GRE, protected by IPsec, and build direct tunnels on demand. VyOS supports it; it saves configuration but is harder to troubleshoot.

Whatever the shape, run a routing protocol over route-based tunnels (BGP scales and filters well; OSPF is fine in small estates), give each site one summarisable block, decide deliberately whether internet traffic breaks out locally or is backhauled, and make failover behaviour testable. A pattern is good when adding a site means adding data to a template, not designing again.""",
        diagram="""              hub1 (DC1) ------------- hub2 (DC2)
             / |   \\                  /   |   \\
            /  |    \\________________/    |    \\
       clinic01   clinic02  ...  each spoke: tunnel to hub1 (preferred)
                                             and tunnel to hub2 (standby)
  routes: BGP over VTI, local-pref makes hub1 primary""",
        example="""A clinic group grows from 3 to 24 sites. Full mesh would need 276 tunnels; dual hub needs 48, two per clinic. Telephony is hosted at DC1 and clinics rarely talk to each other, so dual hub wins.

Allocate `10.10.0.0/20`, `10.10.16.0/20` and so on, one per clinic. Each spoke advertises its /20 to both hubs and accepts a default or a few summaries. Prefer hub1 with higher local preference at the spoke, and make the hubs prefer the matching direction so flows stay symmetric through stateful firewalls.

Acceptance for each new site includes pulling hub1 while measuring.

Illustrative output (not captured from a live system):

```bash
$ show ip bgp summary
Neighbor        V    AS  MsgRcvd MsgSent   Up/Down State/PfxRcd
172.31.1.1      4 65001     9210    9184  3d02h11m            4
172.31.2.1      4 65002     9201    9179  3d02h10m            4
```

Then set the BGP timers or BFD so that detection meets the target. With default timers, detection of a silent failure can take minutes; a stated requirement of 30 seconds cannot be met without changing them.""",
        commands="""show ip bgp summary                 # both hub sessions Established
show ip bgp 10.0.0.0/20             # which hub is best and why
show vpn ipsec sa                   # tunnels to both hubs passing bytes
show ip route bgp                   # only the expected summaries installed
traceroute 10.0.0.10                # confirms the preferred hub carries traffic""",
        failures=(
            ("Branch is unreachable when the primary hub fails", "Check the standby session and its received routes before the test", "Keep the standby tunnel and routing session established at all times"),
            ("Connections break only when traffic returns via the other hub", "Compare forward and return paths and firewall session logs", "Set matching preference on hubs and spokes so routing stays symmetric"),
            ("Failover takes several minutes", "Read the BGP hold time or OSPF dead interval in use", "Shorten the timers or add BFD on the tunnels"),
            ("A new branch causes routes for another site to disappear", "Look for duplicate prefixes in the hub routing table", "Assign unique site blocks from a central address register"),
        ),
        real="""The design lives in a short document plus a template: site number in, router configuration, tunnel keys, address block and monitoring entries out. Ansible or a CI pipeline renders and applies it, and a lab of virtual VyOS routers tests template changes before any clinic sees them.

Hubs sit next to the services branches use, including identity, so that domain logins and DNS survive a link change. Monitoring alerts on each tunnel separately, on running without redundancy, and on hub capacity, since one hub must carry everything during a failure. Commercial SD-WAN is the alternative when application-aware path selection and central management are worth licence cost; the addressing and symmetry rules stay the same.""",
        quiz=(
            ("How many point-to-point links does a full mesh of 20 sites need?", "190", ("20", "38", "400"), "n(n-1)/2 gives 190."),
            ("What is the main reason for two hubs?", "Branches keep working when one hub or its link fails", ("It halves the address space needed", "It removes the need for routing", "It makes encryption optional"), "Redundancy depends on routes moving automatically."),
            ("Why keep forward and return paths on the same hub?", "Stateful firewalls drop flows they have not seen start", ("BGP forbids asymmetric paths", "IPsec cannot decrypt otherwise", "DNS requires it"), "Asymmetry splits a session across two state tables."),
        ),
    ),
}

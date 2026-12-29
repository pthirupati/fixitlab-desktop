"""Cisco networking: zero to hero (ten course modules). IOS and IOS XE syntax."""
from __future__ import annotations

from .entry import Entry

_P = "cisco-networking-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-ios-cli-and-device-roles": Entry(
        explain="""Cisco switches forward frames within VLANs, routers forward packets between networks, and multilayer switches do both in hardware. Firewalls and wireless controllers have their own roles. Knowing the role tells you which tables matter: MAC and spanning tree on a switch, routing and NAT on a router.

IOS and IOS XE are operated through modes. **User EXEC** (`>`) shows limited information. `enable` gives **privileged EXEC** (`#`) for all show and debug commands. `configure terminal` enters **global configuration**, and commands such as `interface` or `router ospf` enter sub-modes. `end` or Ctrl-Z returns to privileged EXEC.

Configuration takes effect **immediately** as each line is typed; there is no commit. The **running-config** lives in memory and the **startup-config** in NVRAM, so `copy running-config startup-config` is what makes a change survive a reload. That has a safety use: before a risky remote change, `reload in 10` schedules a restart into the saved configuration, and `reload cancel` stops it once the change works. IOS XE also offers configuration archive and `configure terminal revert timer` once archiving is set up.

Management is separate from forwarding. Give each device a management address, use SSH rather than Telnet, authenticate named users through TACACS+ or RADIUS with a local fallback, send logs to a syslog server and synchronise time with NTP, or the logs cannot be correlated.""",
        diagram="""Router>            enable
Router#            configure terminal                 show ... / copy run start
Router(config)#    interface GigabitEthernet0/1
Router(config-if)# ip address ... / no shutdown       <- live immediately
Router(config-if)# end

running-config (RAM) --copy--> startup-config (NVRAM) --reload--> running-config""",
        example="""A new branch router is reachable on its console only. Give it a name, a management address and SSH access.

```text
configure terminal
 hostname br07-rtr01
 ip domain name example.com
 crypto key generate rsa modulus 2048
 username netops privilege 15 algorithm-type scrypt secret <set-a-secret>
 interface GigabitEthernet0/0/0
  ip address 10.7.0.1 255.255.255.0
  no shutdown
 line vty 0 4
  transport input ssh
  login local
 end
```

Router interfaces are commonly shut down by default, which is why `no shutdown` is there. Verify before saving.

Illustrative output (not captured from a live system):

```bash
$ show ip interface brief
Interface              IP-Address      OK? Method Status                Protocol
GigabitEthernet0/0/0   10.7.0.1        YES manual up                    up
GigabitEthernet0/0/1   unassigned      YES unset  administratively down down
$ show ip ssh
SSH Enabled - version 2.0
```

`up/up` means physical link and line protocol are both good. Then open an SSH session from the jump host, and only after it succeeds run `copy running-config startup-config`.""",
        commands="""show version                                  # platform, software release, uptime, last reload reason
show ip interface brief                       # status and protocol per interface
show running-config | section line vty        # read just one part of the configuration
show interfaces GigabitEthernet0/0/0          # errors, CRCs, duplex and load
show logging                                  # recent events with timestamps
show archive config differences nvram:startup-config system:running-config   # unsaved changes""",
        failures=(
            ("Interface shows administratively down", "show running-config for the interface", "Enter no shutdown on the interface"),
            ("Configuration is lost after a reload", "Compare running-config with startup-config", "Save with copy running-config startup-config after verification"),
            ("% Invalid input detected at '^' marker", "The caret points at the first word the parser rejected; use ? there", "Run the command in the correct mode or use the syntax this release supports"),
            ("SSH connection refused to a new device", "show ip ssh and the vty transport settings", "Generate an RSA key and allow SSH input on the vty lines"),
        ),
        real="""Enterprises keep every device's configuration in a backup system (Oxidized, RANCID, or a vendor manager) that pulls it on a schedule and on change, so differences and authors are visible. Access goes through a jump host, with TACACS+ (often Cisco ISE) checking directory accounts and recording each command for audit.

Changes follow a ticket with a pre-check, the exact commands, a verification step and a rollback, then a post-check comparing interface and neighbour state. Syslog and SNMP or model-driven telemetry feed monitoring, and NTP keeps timestamps aligned with server and firewall logs. Ansible (the cisco.ios collection) or Python with Netmiko handle repetitive work once hostnames, inventory and credentials are consistent.""",
        quiz=(
            ("When does a typed IOS configuration line take effect?", "Immediately", ("After commit", "After copy run start", "After a reload"), "Saving only affects what survives a reload."),
            ("What does reload in 10 provide before a risky remote change?", "An automatic return to the saved configuration if you lose access", ("A backup sent to TFTP", "A ten minute command log", "A second configuration slot that is live"), "Cancel it once the change is verified."),
            ("Which prompt indicates global configuration mode?", "Router(config)#", ("Router>", "Router#", "Router(config-if)#"), "Interface mode adds -if."),
        ),
    ),
    _P + "02-switching-and-vlans": Entry(
        explain="""A switch learns source MAC addresses per VLAN and forwards on them. A **VLAN** is its own broadcast domain, so staff, phones and cameras sharing one switch stay separate until a router connects them.

An **access port** belongs to one data VLAN (plus optionally a voice VLAN) and sends frames untagged. A **trunk** carries many VLANs between switches, tagging each frame with 802.1Q; the **native VLAN** alone travels untagged and must match at both ends. A VLAN must exist on every switch along the path and be allowed on every trunk.

**Spanning tree** prevents loops by electing a root bridge and blocking redundant paths. Catalyst switches run per-VLAN spanning tree; the default priority is 32768 and the lowest priority plus MAC wins, so without configuration an old switch can become root. Set the root and secondary root on the distribution switches. On host ports, **PortFast** skips the listening and learning delay, and **BPDU guard** disables the port if a switch is plugged in. **EtherChannel** (LACP) bundles links so spanning tree sees one.

Hardening access ports matters: set them explicitly to access mode, disable unused ports and put them in a parking VLAN, limit MAC addresses with port security, and enable DHCP snooping so a rogue DHCP server cannot hand out addresses.""",
        diagram="""           [dist1: STP root] ====== Po1 (LACP) ====== [dist2: secondary]
                  \\  trunk 10,20,30                      /  trunk
                   \\                                    /  (blocked by STP
                    [             access sw1             ]   for one path)
                     |Gi1/0/1        |Gi1/0/2       |Gi1/0/48
                   PC VLAN 10    phone 20 + PC 10   camera VLAN 30""",
        example="""A new camera VLAN 30 works on the switch where it was created but cameras on a second switch get no address. The access port is right; the uplink is the suspect.

Illustrative output (not captured from a live system):

```bash
$ show vlan brief | include 30
30   CAMERAS                          active    Gi1/0/12
$ show interfaces trunk
Port        Mode             Encapsulation  Status        Native vlan
Gi1/0/48    on               802.1q         trunking      99

Port        Vlans allowed on trunk
Gi1/0/48    10,20
```

VLAN 30 is not allowed on the uplink. Add it with the `add` keyword:

```text
interface GigabitEthernet1/0/48
 switchport trunk allowed vlan add 30
```

Typing `switchport trunk allowed vlan 30` without `add` would replace the list and cut off VLANs 10 and 20 at once, one of the most common self-inflicted outages. Check the far end of the trunk too, then confirm with a camera that obtains a lease.""",
        commands="""show vlan brief                                  # does the VLAN exist, and which access ports are in it
show interfaces trunk                            # allowed, active and forwarding VLANs per trunk
show mac address-table vlan 30                   # are frames from the device being learned
show spanning-tree vlan 30                       # root bridge and port roles
show etherchannel summary                        # P means bundled
show interfaces status err-disabled              # ports shut by protection features, and why""",
        machine="networking-vlan-trunks",
        run=("on ACC1 show interfaces trunk", "on DIST show vlan brief"),
        failures=(
            ("One VLAN fails between switches while others work", "show interfaces trunk at both ends", "Add the VLAN to the allowed list with the add keyword"),
            ("%CDP-4-NATIVE_VLAN_MISMATCH messages", "show interfaces trunk on each neighbour", "Configure the same native VLAN on both ends of the link"),
            ("Port goes err-disabled when a device is plugged in", "show interfaces status err-disabled for the reason", "Remove the unauthorised switch or violating device, then shut and no shut the port"),
            ("PC takes a long time to get an address after plugging in", "show spanning-tree interface for the port", "Enable PortFast on ports that connect only to end hosts"),
        ),
        real="""Access switches are configured from a handful of port profiles (user, phone, access point, camera, uplink), applied by templates or Ansible so that hundreds of ports stay consistent. 802.1X with a RADIUS server such as ISE can assign the VLAN from the identity of the user or device instead of the wall socket.

Monitoring watches err-disabled ports, spanning tree topology changes, MAC flapping in syslog and PoE budget for phones and access points. A topology change storm is often a single flapping edge port without PortFast. Because virtualisation hosts and Kubernetes nodes use trunks and LACP too, the server team and network team should agree VLAN IDs, native VLAN and hashing before a host is cabled.""",
        quiz=(
            ("What happens if you omit add in switchport trunk allowed vlan?", "The allowed list is replaced by the VLANs you typed", ("The VLAN is appended anyway", "IOS asks for confirmation", "The trunk becomes an access port"), "This removes every other VLAN from the trunk."),
            ("Why set the spanning tree root deliberately?", "Otherwise an arbitrary, possibly poor, switch may win the election", ("Root switches need no VLANs", "It disables blocking everywhere", "It is required for DHCP"), "The lowest bridge ID wins by default."),
            ("What does BPDU guard do on an edge port?", "Disables the port if a bridge protocol frame is received", ("Forwards BPDUs faster", "Encrypts the port", "Raises the port priority"), "It stops unexpected switches joining the topology."),
        ),
    ),
    _P + "03-routing-protocols-overview": Entry(
        explain="""A router keeps a routing table (RIB) built from connected networks, static routes and routing protocols, and programs the chosen routes into the forwarding table (FIB, maintained by CEF) that moves packets.

Selection happens in two separate stages, which is worth getting straight. First, for each exact prefix, if several sources offer it, the lowest **administrative distance** wins: connected 0, static 1, eBGP 20, EIGRP 90 (internal), OSPF 110, IS-IS 115, RIP 120, iBGP 200. Within one protocol the lowest metric wins. Second, when a packet arrives, the **longest matching prefix** in the table wins regardless of distance.

#### Protocol families

**Distance vector** (RIP) passes distances between neighbours and converges slowly. **Advanced distance vector** (EIGRP) keeps a topology table with precomputed backups. **Link state** (OSPF, IS-IS) floods the topology so each router computes paths itself. **Path vector** (BGP) exchanges paths between autonomous systems and is driven by policy more than speed.

Use an interior protocol for reachability inside your network and BGP between organisations or where policy control matters. Redistributing between protocols needs filters and tags: without them a route can loop back into its origin with a better-looking distance.""",
        diagram="""sources                      RIB (best per prefix)          FIB (CEF)
connected (AD 0)   \\
static    (AD 1)    \\
eBGP      (AD 20)    >----  lowest AD per prefix  ----->  longest prefix match
EIGRP     (AD 90)   /                                     per packet, in hardware
OSPF      (AD 110) /""",
        example="""A router learns `10.20.0.0/16` from EIGRP and `10.20.30.0/24` from OSPF, and also has a static `0.0.0.0/0`. A packet to `10.20.30.5` follows the OSPF /24 even though EIGRP has the better distance, because distance never compares different prefix lengths. A packet to `10.20.99.5` follows EIGRP, and one to `8.8.8.8` follows the default.

Illustrative output (not captured from a live system):

```bash
$ show ip route 10.20.30.5
Routing entry for 10.20.30.0/24
  Known via "ospf 1", distance 110, metric 20, type intra area
  Last update from 10.1.1.2 on GigabitEthernet0/0/1, 00:14:22 ago
$ show ip cef 10.20.30.5
10.20.30.0/24
  nexthop 10.1.1.2 GigabitEthernet0/0/1
```

If the team expected the EIGRP path, lowering OSPF's distance would not be the honest fix. Find who is originating the more specific /24 and decide whether it should exist. `show ip cef` confirms what hardware will actually do, which is the answer to trust when the table and the behaviour seem to disagree.""",
        commands="""show ip route                      # codes: C connected, S static, D EIGRP, O OSPF, B BGP
show ip route 10.20.30.5           # the winning entry, its source, distance and metric
show ip cef 10.20.30.5             # forwarding decision actually programmed
show ip protocols                  # which protocols run, their networks and distances
traceroute 10.20.30.5              # path taken hop by hop""",
        failures=(
            ("A more specific route sends traffic the wrong way", "show ip route for the destination address", "Remove or filter the unintended specific prefix at its source"),
            ("A static default hides the dynamically learned default", "show ip route 0.0.0.0 and read the source and distance", "Raise the static route's distance so it acts only as a backup"),
            ("Route flaps between two protocols after redistribution", "Watch the route age and source repeatedly", "Tag redistributed routes and block tagged routes from re-entering"),
            ("Protocol is configured but the expected route never appears", "show ip protocols and the neighbour table", "Enable the protocol on the correct interfaces and restore the adjacency"),
        ),
        real="""Most enterprises end up with OSPF or EIGRP inside the campus and BGP toward providers, data centre fabrics and clouds. The design document states which protocol owns which part, where redistribution happens (as few places as possible) and which prefixes are summarised.

Operations teams alert on neighbour state and on unexpected changes in route count, since a filter mistake can add or remove hundreds of prefixes while every interface stays up. Before a change they capture the table and compare afterwards. Cloud networking mirrors these rules: a VPC or virtual network route table also prefers the most specific prefix, and BGP over a private circuit delivers cloud prefixes into the enterprise table, where summaries and filters keep them controlled.""",
        quiz=(
            ("OSPF offers 10.1.1.0/24 and EIGRP offers 10.1.0.0/16. Which carries traffic to 10.1.1.9?", "The OSPF /24", ("The EIGRP /16", "Both equally", "Neither until distances match"), "Longest prefix match applies first at forwarding time."),
            ("Both a static and OSPF offer the same prefix with default distances. Which is installed?", "The static route", ("The OSPF route", "Both", "The newest one"), "Distance 1 beats 110."),
            ("Why is filtering important when redistributing?", "Routes can feed back into their origin and loop", ("It encrypts the updates", "It is needed for ARP", "It raises link speed"), "Tags and route maps prevent feedback."),
        ),
    ),
    _P + "04-ospf-and-eigrp": Entry(
        explain="""**OSPF** is an open link-state protocol. Routers form adjacencies, flood link-state advertisements, and each computes shortest paths from an identical database per area. Cost derives from interface bandwidth against a reference of 100 Mbit/s by default, so everything from 100 Mbit/s upward costs 1 unless you raise `auto-cost reference-bandwidth` consistently on all routers. Areas limit flooding; every non-backbone area connects to area 0, and summarisation happens at area border routers. On Ethernet segments a designated router reduces the number of full adjacencies, so two ordinary routers there stay in 2WAY, which is normal.

**EIGRP** is Cisco-originated (published as informational RFC 7868). It uses the DUAL algorithm with a metric based by default on the lowest bandwidth and total delay. For each destination it keeps a **successor** (best path) and, if a neighbour's reported distance is lower than the current feasible distance, a **feasible successor** that can take over at once without querying. Without one, the route goes active and queries neighbours; summaries and stub routing limit how far queries travel.

Neighbour requirements differ. OSPF needs matching area, hello and dead timers, subnet, authentication and area type, plus compatible MTU. EIGRP needs the same AS number, K values, subnet and authentication; hello timers need not match. Default distances are OSPF 110 and EIGRP internal 90.""",
        diagram="""OSPF                                 EIGRP (destination X behind R4)
   area 1        area 0                  R1 --- R2 --- R4     successor via R2
 [R5]--[ABR1]==[core]==[ABR2]--[R6]       \\---- R3 ----/      feasible successor
        summarise here                                        via R3 if loop-free""",
        example="""Two links join core and a building router: 10 Gbit/s and 1 Gbit/s. With the default reference bandwidth both cost 1, so OSPF load-shares equally and overloads the slower link. Set a larger reference on every router in the domain:

```text
router ospf 1
 router-id 10.255.0.1
 auto-cost reference-bandwidth 100000
 passive-interface default
 no passive-interface TenGigabitEthernet1/0/1
 network 10.1.0.0 0.0.255.255 area 0
```

Now 10 Gbit/s costs 10 and 1 Gbit/s costs 100. `passive-interface default` means forgetting the `no passive-interface` line for a real uplink removes that adjacency, so check neighbours immediately.

Illustrative output (not captured from a live system):

```bash
$ show ip ospf neighbor
Neighbor ID     Pri   State           Dead Time   Address         Interface
10.255.0.2        1   FULL/DR         00:00:37    10.1.12.2       TenGigabitEthernet1/0/1
$ show ip ospf interface brief
Interface    PID   Area            IP Address/Mask    Cost  State Nbrs F/C
Te1/0/1      1     0               10.1.12.1/30       10    BDR   1/1
```""",
        commands="""show ip ospf neighbor                    # FULL with routers you exchange routes with
show ip ospf interface brief             # area, cost and neighbour counts
show ip ospf database                    # LSAs held for each area
show ip eigrp neighbors                  # uptime and queue count; a stuck Q count signals trouble
show ip eigrp topology                   # P passive is healthy; lists successors and feasible successors
debug ip ospf adj                        # short, careful use only: shows why adjacency fails""",
        machine="networking-ospf-adjacency",
        run=("on R2 show ip ospf neighbor", "on R2 show ip ospf interface"),
        failures=(
            ("OSPF neighbours never appear", "show ip ospf interface on both sides for timers and area", "Match the area and the hello and dead intervals"),
            ("EIGRP neighbors do not form", "Compare the AS number and subnet on both routers", "Run the same EIGRP autonomous system number on a shared subnet"),
            ("%DUAL-5-NBRCHANGE with stuck in active", "Find the slow or unreachable neighbour that has not replied", "Limit query scope with summarisation or stub routing and fix that link"),
            ("Fast and slow links get equal OSPF cost", "show ip ospf interface brief", "Raise the reference bandwidth consistently on every OSPF router"),
        ),
        real="""Choose one interior protocol and standardise it: router IDs from loopbacks, passive by default, authentication on links, an agreed reference bandwidth and documented summaries. New sites then differ only in addresses.

Monitoring tracks neighbour changes and route counts; repeated adjacency flaps usually point at a physical problem, so correlate with interface errors before touching protocol settings. BFD gives sub-second detection where voice or storage needs it. Automation validates after each change that the neighbour list matches the intended topology. Where OSPF meets BGP at the data centre or WAN edge, redistribution is filtered and tagged, and Linux hosts running FRRouting (as VyOS does) can interoperate with OSPF, though not reliably with every EIGRP feature.""",
        quiz=(
            ("Why can two OSPF routers on an Ethernet segment stay in 2WAY?", "Neither is the designated or backup designated router", ("Their areas differ", "OSPF is disabled", "Their router IDs are equal"), "DROTHER routers form full adjacencies only with DR and BDR."),
            ("What lets EIGRP switch paths without querying neighbours?", "A feasible successor in the topology table", ("A longer hello timer", "A second AS number", "A static default"), "It is a precomputed loop-free backup."),
            ("Which must match for OSPF adjacency but not for EIGRP?", "Hello interval", ("Subnet", "Authentication key", "IP reachability on the link"), "EIGRP tolerates different hello timers."),
        ),
    ),
    _P + "05-bgp-for-enterprise-wan": Entry(
        explain="""In an enterprise WAN, BGP is chosen for its control rather than its speed: you decide what each neighbour may send and receive, and which path wins.

**eBGP** runs between different autonomous systems, such as your site and the carrier's MPLS network. **iBGP** runs inside one AS, for example between two edge routers. Two iBGP rules surprise people: a route learned from an iBGP peer is not passed to another iBGP peer (so peers must be fully meshed or use route reflectors), and the next hop is not changed, so the other router needs `next-hop-self` or a route to the external next hop.

Best-path selection on Cisco starts with weight (local to one router), then local preference, locally originated routes, shortest AS path, origin, lowest MED, eBGP over iBGP, and lowest IGP metric to the next hop.

The `network` statement advertises a prefix only if exactly that prefix, with that mask, is in the routing table. Policy is applied with route maps and prefix lists, per neighbour and direction. After changing policy, `clear ip bgp <neighbor> soft` re-evaluates without tearing the session down. Protect sessions with maximum-prefix limits and authentication, and summarise at the site so the WAN carries one route per location.""",
        diagram="""                carrier A (AS 64500)        carrier B (AS 64501)
                      | eBGP                       | eBGP
                  [ edge1 AS 65010 ] == iBGP == [ edge2 AS 65010 ]
                     local-pref 200                local-pref 100
                             \\        OSPF        /
                               campus 10.40.0.0/16""",
        example="""A campus must use carrier A normally and fail to carrier B, and must never carry traffic between the carriers.

```text
ip prefix-list CAMPUS seq 10 permit 10.40.0.0/16
route-map OUT permit 10
 match ip address prefix-list CAMPUS
route-map A-IN permit 10
 set local-preference 200
ip route 10.40.0.0 255.255.0.0 Null0
router bgp 65010
 network 10.40.0.0 mask 255.255.0.0
 neighbor 192.0.2.1 remote-as 64500
 neighbor 192.0.2.1 route-map A-IN in
 neighbor 192.0.2.1 route-map OUT out
 neighbor 10.40.255.2 remote-as 65010
 neighbor 10.40.255.2 update-source Loopback0
 neighbor 10.40.255.2 next-hop-self
```

The `Null0` static satisfies the exact-match rule for the summary; real traffic follows the more specific OSPF routes.

Illustrative output (not captured from a live system):

```bash
$ show ip bgp summary
Neighbor        V    AS MsgRcvd MsgSent   TblVer  InQ OutQ Up/Down  State/PfxRcd
10.40.255.2     4 65010     410     408       57    0    0 05:58:10       12
192.0.2.1       4 64500     902     899       57    0    0 13:20:44       25
```""",
        commands="""show ip bgp summary                                  # a prefix count means Established; Idle/Active means not
show ip bgp 10.0.0.0/16                              # every path and why one is marked best
show ip bgp neighbors 192.0.2.1 advertised-routes    # verify only the campus summary leaves
show ip route bgp                                    # installed BGP routes
clear ip bgp 192.0.2.1 soft in                       # re-apply inbound policy without resetting""",
        failures=(
            ("Neighbor stays Idle or Active", "Ping the peer from the configured source and check ACLs for TCP 179", "Correct the peer address, AS number or reachability so TCP can open"),
            ("iBGP route is present but not used", "show ip bgp for the prefix and check next hop reachability", "Set next-hop-self on the edge router that learned it externally"),
            ("network statement advertises nothing", "show ip route for the exact prefix and mask", "Add a matching route, such as a Null0 static for the summary"),
            ("Policy change has no visible effect", "Compare advertised or received routes with the route map", "Perform a soft clear for that neighbour and direction"),
        ),
        real="""Carriers require an agreed AS number, peering addresses, a maximum prefix count and often specific communities to choose service classes. That sheet is written before the circuit goes live.

Edge router changes are peer reviewed, rehearsed in a lab (CML, or virtual routers) and applied in a window with a scheduled reload as protection on remote devices. Monitoring alerts on session state and on prefix count changes in either direction: a sudden drop often means an upstream filter change, a sudden rise means a leak. The firewall team needs to know which edge is active, since failover moves traffic to a different firewall path, and cloud private connections use the same BGP design with the provider as another neighbour.""",
        quiz=(
            ("Which attribute makes the whole AS prefer one exit?", "Local preference", ("Weight", "MED sent to the carrier", "Router ID"), "Weight affects only the router where it is set."),
            ("What is the iBGP forwarding rule that forces a full mesh or route reflectors?", "Routes from one iBGP peer are not advertised to another", ("iBGP cannot use loopbacks", "iBGP peers must be directly cabled", "iBGP ignores local preference"), "It prevents loops inside the AS."),
            ("A network statement for 10.40.0.0/16 does nothing while only /24 subnets exist. Why?", "No route with that exact prefix and mask is in the table", ("BGP cannot advertise private space", "The statement needs a wildcard mask", "OSPF blocks BGP"), "BGP network statements require an exact match."),
        ),
    ),
    _P + "06-acls-and-security-zones": Entry(
        explain="""An **access control list** is an ordered list of permit and deny statements. The router checks each packet from the top and stops at the first match; anything unmatched hits an implicit deny. **Standard** ACLs match source address only; **extended** ACLs match protocol, source, destination and ports. Named ACLs with sequence numbers can be edited line by line.

Addresses use **wildcard masks**, the inverse of subnet masks: `0.0.0.255` matches a /24. An ACL does nothing until applied to an interface in a direction (`in` or `out`), a vty line (`access-class`), or a feature such as NAT. Filtering as close to the source as possible with extended ACLs avoids carrying traffic that will be dropped.

A plain ACL is stateless: replies must be permitted separately (`established` only checks TCP flags). For stateful control, routers offer the **Zone-Based Policy Firewall**: interfaces join zones, a zone pair defines a direction, and a policy of class maps says what to `inspect` (track, and allow replies), `pass` or `drop`. Traffic between different zones is dropped unless a zone pair allows it, and traffic involving the router itself (the `self` zone) is permitted by default. Dedicated firewalls (Secure Firewall, ASA) do this at larger scale. Remote changes to ACLs deserve a scheduled reload, because the implicit deny can lock you out instantly.""",
        diagram="""[ GUEST Gi0/0/2 ] ---> | zone GUEST   | --zone-pair GUEST->WAN: inspect http,https,dns--> WAN
[ STAFF Gi0/0/1 ] ---> | zone INSIDE  | --zone-pair INSIDE->WAN: inspect tcp,udp,icmp----> WAN
                       GUEST -> INSIDE : no zone pair, so dropped""",
        example="""Staff subnet `10.8.1.0/24` may reach the finance server `10.8.9.10` on HTTPS; nobody else may reach that server; all other traffic is unaffected.

```text
ip access-list extended TO-FINANCE
 10 permit tcp 10.8.1.0 0.0.0.255 host 10.8.9.10 eq 443
 20 deny   ip any host 10.8.9.10 log
 30 permit ip any any
interface GigabitEthernet0/0/1
 ip access-group TO-FINANCE in
```

Line 30 matters: without it the implicit deny blocks all other traffic from the interface. Line 20 logs attempts for the security team.

Illustrative output (not captured from a live system):

```bash
$ show access-lists TO-FINANCE
Extended IP access list TO-FINANCE
    10 permit tcp 10.8.1.0 0.0.0.255 host 10.8.9.10 eq 443 (1284 matches)
    20 deny ip any host 10.8.9.10 log (17 matches)
    30 permit ip any any (90211 matches)
```

Counters are the proof. If line 10 stays at zero while users complain, the traffic is entering by another interface or arriving with a translated source.""",
        commands="""show access-lists                          # entries in order with match counters
show ip interface GigabitEthernet0/0/1 | include access list   # which ACL applies, in which direction
show zone security                         # zones and member interfaces
show zone-pair security                    # permitted directions and their policy
show policy-map type inspect zone-pair sessions   # live inspected sessions
reload in 10                               # safety net before editing a remote ACL; then reload cancel""",
        failures=(
            ("All traffic stops after applying an ACL", "show access-lists for a missing final permit", "Add the intended permit before the implicit deny blocks everything else"),
            ("A permit line never gets matches", "Read the lines above it for a broader match", "Resequence so the specific permit comes before the broad deny"),
            ("Wildcard mask matches the wrong hosts", "Compare the wildcard with the intended prefix", "Use the inverse of the subnet mask as the wildcard"),
            ("Traffic between two zones is dropped", "show zone-pair security for that direction", "Create a zone pair with an inspect policy for the required protocols"),
        ),
        real="""Rules come from requests naming source, destination, service, owner and expiry. They are stored as code or in a policy manager and pushed by automation, so the same ACL is identical on both redundant routers. Periodic reviews remove entries whose counters never move.

Network ACLs are one layer among several: the data centre firewall, host firewalls, cloud security groups and Kubernetes NetworkPolicies all filter the same flow, so troubleshooting means checking each in path order. Logged denies go by syslog to the SIEM, with rate limiting to protect the router CPU. Identity-based segmentation with ISE and security group tags reduces long address lists in larger campuses, though it needs consistent enforcement points.""",
        quiz=(
            ("What happens to a packet matching no ACL line?", "It is dropped by the implicit deny", ("It is permitted", "It is logged and forwarded", "It is sent to the next ACL"), "Every ACL ends with deny any."),
            ("Which wildcard matches 192.168.4.0/22?", "0.0.3.255", ("255.255.252.0", "0.0.0.255", "0.0.252.255"), "Invert the mask 255.255.252.0."),
            ("What does inspect add compared with a stateless ACL?", "Replies for tracked sessions are allowed automatically", ("Traffic is encrypted", "Addresses are translated", "Routes are advertised"), "Inspection keeps session state."),
        ),
    ),
    _P + "07-nat-and-load-balancing": Entry(
        explain="""Cisco NAT names four addresses, and using them correctly ends most confusion. **Inside local** is the host's real private address; **inside global** is how the internet sees it. **Outside** terms describe the remote host. You mark interfaces `ip nat inside` and `ip nat outside`, then choose the translation: **static** (one to one, used to publish a server), **dynamic pool**, or **overload** (PAT), where many hosts share an address and are told apart by ports. An ACL only selects which sources are translated; it is not a security filter.

#### Sharing load on routers

A router balances in ways that differ from a server load balancer. With **equal-cost multipath**, CEF hashes each source and destination pair onto one of the paths, so one large flow never exceeds one link. **EtherChannel** does the same across bundled links. **HSRP** (or VRRP) provides a virtual gateway with one active router; running different groups or VLANs active on different routers shares work between them. **IP SLA** with object tracking removes a static route when the path behind it stops answering, not only when the interface goes down.

With two internet providers, translation must follow the exit: use a route map per outside interface so each path translates to its own address. Existing sessions break at failover because the public address changes. Distributing requests across servers belongs on a dedicated load balancer.""",
        diagram="""PCs 192.168.10.0/24 --> [ R1 ] Gi0/2 (outside, 203.0.113.2) --> ISP-A   primary
                          |   \\ Gi0/1 (outside, 198.51.100.2) -> ISP-B   backup
                          |
  IP SLA ping via ISP-A --+--> track 1 fails --> primary default removed
  static NAT: 203.0.113.10 <-> 192.168.10.50 (web server)""",
        example="""A site needs staff internet access, one published server, and failover when ISP-A is up but not passing traffic.

```text
ip access-list standard STAFF
 permit 192.168.10.0 0.0.0.255
ip nat inside source list STAFF interface GigabitEthernet0/2 overload
ip nat inside source static tcp 192.168.10.50 443 203.0.113.10 443
ip sla 1
 icmp-echo 192.0.2.53 source-interface GigabitEthernet0/2
ip sla schedule 1 life forever start-time now
track 1 ip sla 1 reachability
ip route 192.0.2.53 255.255.255.255 203.0.113.1
ip route 0.0.0.0 0.0.0.0 203.0.113.1 track 1
ip route 0.0.0.0 0.0.0.0 198.51.100.1 200
```

The host route pins the probe to ISP-A; without it the probe would succeed through the backup and the primary would flap. The overload line covers ISP-A only; the backup needs its own route-map based NAT statement.

Illustrative output (not captured from a live system):

```bash
$ show ip nat translations
Pro Inside global         Inside local          Outside local      Outside global
tcp 203.0.113.2:4101      192.168.10.20:51514   192.0.2.80:443     192.0.2.80:443
$ show track 1
Track 1
  IP SLA 1 reachability
  Reachability is Up
```""",
        commands="""show ip nat translations                  # current mappings
show ip nat statistics                    # inside/outside interfaces, hits and misses
show ip sla statistics                    # probe result and success count
show track                                # tracked object state
show standby brief                        # HSRP active and standby per group
show ip cef exact-route 192.168.10.20 192.0.2.80   # which equal-cost path a pair hashes to""",
        machine="networking-nat-overload",
        run=("on R1 show ip interface brief", "on R1 show access-lists"),
        failures=(
            ("No translations are created", "show ip nat statistics for inside and outside interfaces", "Mark the correct interfaces as ip nat inside and ip nat outside"),
            ("Only one inside host can browse at a time", "Check the NAT statement for the overload keyword", "Add overload so hosts share the address using ports"),
            ("Backup ISP is selected but nothing works", "Read translations for the backup interface", "Add a route-map based NAT rule that translates to the backup address"),
            ("Interface is up but the provider is dead and no failover happens", "show ip route 0.0.0.0 during the fault", "Track an IP SLA probe and attach it to the primary default route"),
        ),
        real="""Published static translations are listed with an owner and reviewed with security, and most companies terminate published web traffic on a firewall or load balancer in a DMZ instead of translating straight to a LAN host. NAT logging may be required so that a public address and port can be traced to an inside host during an investigation.

Failover is tested on a schedule by blocking the probe target, not by pulling the cable only, and monitoring alerts when the track object changes so the company knows it is on the backup. Application owners should be told that sessions reset on an ISP change and that partners who allow-list your address need both addresses. Server-side load balancing (F5, HAProxy or cloud balancers) is managed separately with its own health checks and certificates.""",
        quiz=(
            ("What is the inside global address?", "The address by which an inside host is seen outside", ("The host's configured private address", "The provider's gateway", "The router's loopback"), "Inside local is the private one."),
            ("Why pin the IP SLA probe target with a host route through the primary?", "So the probe tests only the primary path", ("So NAT is disabled for it", "So the probe is encrypted", "So OSPF learns it"), "Otherwise it succeeds via the backup and flaps."),
            ("How does equal-cost multipath treat one large transfer?", "It stays on a single path chosen by hash", ("It is split packet by packet across all paths", "It is compressed", "It is duplicated on each link"), "CEF keeps a flow on one path to preserve order."),
        ),
    ),
    _P + "08-qos-and-voip": Entry(
        explain="""Voice is sensitive in a specific way: each packet is small, the stream is steady, and late is as bad as lost. Common engineering targets (from ITU-T G.114 and Cisco design guidance) are one-way delay under about 150 ms, jitter under about 30 ms and loss under about 1 percent. A G.711 call uses 64 kbit/s of audio and roughly 80 to 90 kbit/s on the wire with headers, so bandwidth is rarely the problem; waiting behind bulk traffic is.

Cisco configures QoS with the **Modular QoS CLI**: a `class-map` identifies traffic, a `policy-map` says what each class gets, and `service-policy` attaches it to an interface. Voice media is marked **DSCP EF (46)**, signalling typically CS3. Mark near the source, trust only devices you trust, and keep markings across the path.

On congested egress, **LLQ** gives voice a strict priority queue that is also policed, so it cannot starve everything else; other classes get `bandwidth` guarantees and the default class gets fair queuing. When the provider sells less than the physical port speed (100 Mbit/s on a gigabit handoff), a parent **shaper** at the contracted rate is essential, or the queue forms in the carrier and your policy never acts. Count calls: too many in the priority queue hurts all of them, which call admission control prevents.""",
        diagram="""phone (marks EF) -> access switch (voice VLAN, trust) -> router
                                                          |
                 policy WAN-SHAPE: shape 20 Mbit/s       |
                   child WAN-EDGE: VOICE priority (LLQ)  |--> carrier (20M contract,
                                   SIGNAL bandwidth      |    1G physical handoff)
                                   class-default fair    |""",
        example="""A site has a 20 Mbit/s contract and up to 15 G.711 calls. At about 90 kbit/s each that is 1.35 Mbit/s, so reserve a 2 Mbit/s priority queue.

```text
class-map match-any VOICE
 match dscp ef
class-map match-any SIGNAL
 match dscp cs3
policy-map WAN-EDGE
 class VOICE
  priority 2000
 class SIGNAL
  bandwidth percent 5
 class class-default
  fair-queue
policy-map WAN-SHAPE
 class class-default
  shape average 20000000
  service-policy WAN-EDGE
interface GigabitEthernet0/0/0
 service-policy output WAN-SHAPE
```

`priority` is in kbit/s, `shape average` in bit/s.

Illustrative output (not captured from a live system):

```bash
$ show policy-map interface GigabitEthernet0/0/0 | include Class-map|drops
    Class-map: class-default (match-any)
        Class-map: VOICE (match-any)
        (queue depth/total drops/no-buffer drops) 0/0/0
```

The exact layout varies by platform. What you want: VOICE counters rising during calls, and zero drops there while the default class absorbs congestion.""",
        commands="""show policy-map interface GigabitEthernet0/0/0   # packets matched and dropped per class
show class-map                                    # match criteria
show mls qos interface                            # older Catalyst trust state (platform dependent)
show interfaces switchport | include Voice        # voice VLAN on access ports
show ip sla statistics                            # if a udp-jitter probe measures delay, jitter and MOS""",
        failures=(
            ("Calls break up when the link is busy", "show policy-map interface for voice drops and matches", "Apply an output policy with priority for voice on the WAN interface"),
            ("VOICE class shows no matched packets", "Capture and read the DSCP value of call media", "Trust or re-mark the phone traffic so it arrives marked EF"),
            ("Policy is applied but the carrier still drops packets", "Compare the contracted rate with the interface speed", "Shape to the contracted rate with the queuing policy as its child"),
            ("Voice itself is dropped during a call peak", "Priority class policed drops and concurrent call count", "Size the priority queue for the call volume and enforce call admission control"),
        ),
        real="""Voice quality is owned jointly by the network, telephony and collaboration teams. The class model is written once (voice, video, signalling, critical data, default, scavenger) and applied everywhere by template; one switch that resets DSCP to zero undoes it.

Monitoring uses the call manager's quality records (jitter, loss, MOS) alongside IP SLA probes and per-class drop counters, so a complaint can be matched to a time and hop. Cloud voice and meeting services send traffic over the internet, where markings are not honoured; there the lever is shaping your own uplink, local breakout and enough headroom. Phones get power from PoE switches and their VLAN from LLDP-MED or CDP, so an access switch change can look like a telephony outage.""",
        quiz=(
            ("Which DSCP value is conventionally used for voice media?", "EF (46)", ("CS0 (0)", "CS3 (24)", "AF11 (10)"), "CS3 is commonly used for signalling."),
            ("Why is the LLQ priority class policed?", "So it cannot starve the other queues", ("So voice is encrypted", "So calls use less bandwidth each", "So phones register faster"), "Strict priority without a limit could take the whole link."),
            ("When is a parent shaper needed?", "When the contracted rate is below the physical port speed", ("When the link never congests", "When phones use G.711", "When OSPF runs on the link"), "Queuing acts only when the router itself is congested."),
        ),
    ),
    _P + "09-automation-with-netmiko": Entry(
        explain="""**Netmiko** is a Python library built on Paramiko that drives network device CLIs over SSH. It handles the awkward parts: prompts, paging, enable and configuration mode, and vendor differences selected by `device_type` such as `cisco_ios`, `cisco_xe` or `cisco_nxos`.

`send_command()` runs one command and waits for the prompt. `send_config_set()` enters configuration mode, sends a list of lines and exits. `save_config()` writes the running configuration. With `use_textfsm=True` and the ntc-templates package, many show commands return a list of dictionaries instead of text; if no template matches, you get the raw string, so check the type.

Production automation is mostly the parts around the connection. Keep inventory in a file or source of truth, never credentials in code. Handle `NetmikoTimeoutException` and `NetmikoAuthenticationException` per device so one failure does not stop the run. Limit concurrency (a thread pool is enough) so you do not overload TACACS+. Check the output of configuration commands for error markers, because IOS rejects a line and carries on. Make changes **idempotent** (read, compare, change only if needed), take a backup first, verify afterwards, and roll out to a few devices before the rest. For model-driven work, IOS XE also offers NETCONF and RESTCONF; CLI automation is still what works on older estates.""",
        diagram="""inventory.yaml + secrets (vault/env)
        |
   python job ---- SSH ----> sw01  1. pre-check (show)
        |                    sw02  2. backup running-config
        |                    ...   3. change only if needed
        v                          4. verify, save
   report: changed / unchanged / failed per device  --> ticket / CI log""",
        example="""Set a second NTP server on 60 switches. Read first, change only where missing, and save only after verification.

```python
import os
from netmiko import ConnectHandler

def ensure_ntp(host):
    device = {"device_type": "cisco_ios", "host": host,
              "username": os.environ["NET_USER"], "password": os.environ["NET_PASS"]}
    with ConnectHandler(**device) as conn:
        conn.enable()
        if "ntp server 10.0.0.124" in conn.send_command("show running-config | include ^ntp"):
            return "unchanged"
        out = conn.send_config_set(["ntp server 10.0.0.124"])
        if "% Invalid" in out:
            return "failed"
        conn.save_config()
        return "changed"
```

`conn.enable()` needs a `secret` in the device dictionary if the account does not land in privileged mode. Run it against two switches first.

Illustrative output (not captured from a live system):

```bash
$ python3 ntp_rollout.py --limit sw01,sw02
sw01: changed
sw02: unchanged
$ python3 ntp_rollout.py --limit sw01,sw02
sw01: unchanged
sw02: unchanged
```

The second run changing nothing is the test of idempotence.""",
        commands="""python3 -m venv netauto && . netauto/bin/activate
pip install netmiko ntc-templates            # textfsm comes as a dependency
python3 -c "import netmiko; print(netmiko.__version__)"
ssh netops@10.0.0.11 "show version"          # prove reachability and credentials before scripting
git diff backups/                            # review configuration backups for unexpected changes""",
        failures=(
            ("NetmikoTimeoutException", "Ssh by hand from the same host to the same address", "Restore network reachability or permit the automation host on the vty access class"),
            ("NetmikoAuthenticationException", "Test the account manually and check the AAA server log", "Supply the correct credentials from the secret store and unlock the account"),
            ("Script waits then fails on a long command", "Run it by hand and time the output", "Increase the read_timeout for that send_command call"),
            ("Change reported as done but the line is missing", "Read the returned output for % error markers", "Check configuration output for errors and verify with a show command"),
        ),
        real="""Network automation lives in Git with review, and runs from a CI runner or an automation server that alone holds device credentials, fetched from a vault. Each run produces a per-device report attached to the change ticket, and a dry-run mode shows intended differences for approval.

The inventory usually comes from NetBox or the monitoring system, so a new switch is included without editing scripts. Ansible with the cisco.ios collection or Nornir are the next steps when you need structured inventory and parallelism. AAA logs show the automation account's commands, which auditors will ask about. Scheduled compliance jobs compare live configuration with the intended template and raise a ticket on drift, which catches manual changes made during incidents and never reconciled.""",
        quiz=(
            ("What does device_type tell Netmiko?", "Which platform's prompts and modes to expect", ("Which SSH port to use only", "The device's IP address", "The configuration to push"), "It selects the driver class."),
            ("What makes a change script idempotent?", "It changes only devices that are not already in the desired state", ("It runs on all devices in parallel", "It reboots after each change", "It ignores errors"), "Running it again makes no further change."),
            ("Why check output from send_config_set?", "IOS can reject a line while the session continues", ("Netmiko encrypts errors", "Commands are only queued", "The output is the new password"), "Look for % messages and verify state."),
        ),
    ),
    _P + "10-enterprise-campus-design": Entry(
        explain="""A campus network is built in layers so that growth and failure stay contained. The **access** layer connects users and devices: VLANs, PoE, 802.1X, port protection. The **distribution** layer aggregates access switches, provides gateways, summarises routes and applies policy. The **core** is a fast, simple transit between distribution blocks, the data centre and the WAN. Small sites collapse core and distribution into one pair.

Redundancy is designed per layer. Traditionally each access switch has two uplinks to two distribution switches, with HSRP providing a virtual gateway and spanning tree blocking one path. Align them: the STP root and HSRP active for a VLAN should be the same switch. **StackWise Virtual** (the successor to VSS on many platforms) makes two switches act as one, so uplinks form a multichassis EtherChannel and nothing is blocked. **Routed access** pushes layer 3 to the access switch, removing spanning tree from uplinks, at the cost of VLANs no longer spanning switches.

Size **oversubscription** deliberately: 48 gigabit ports on two 10 Gbit/s uplinks is 2.4 to 1 if both forward. Very large campuses use fabrics (SD-Access, or EVPN with VXLAN) for consistent segmentation. Also plan power supplies, management network, software standard and how a switch is replaced.""",
        diagram="""                [core1]=========[core2]
                 |   \\           /   |            to DC and WAN
           [distA1]===[distA2]  [distB1]===[distB2]
             |   \\   /   |
             |    \\ /    |      each access switch dual-homed
          [acc1]   X   [acc2]   gateway: HSRP .1 ; STP root = HSRP active""",
        example="""A three-floor building: 600 users, 620 phones share the same wall ports, 60 access points. Count ports, not people: data through phones keeps one port per desk, so about 660 ports, or 14 switches of 48 with spares, two or three stacks per floor. PoE budget is checked per switch against phones plus access points.

Each floor's stack gets a port channel with one member to each distribution switch of a StackWise Virtual pair. VLANs per floor stay /24 and local, avoiding campus-wide layer 2.

Illustrative output (not captured from a live system):

```bash
$ show standby brief
Interface   Grp  Pri P State   Active          Standby         Virtual IP
Vl10        10   110 P Active  local           10.10.10.3      10.10.10.1
Vl20        20   100   Standby 10.10.20.3      local           10.10.20.1
```

This HSRP view belongs to the traditional two-switch design, where VLANs are split between the switches to share load. With StackWise Virtual the pair presents one gateway and HSRP is unnecessary, one reason it simplifies operations. Either way, the acceptance test powers off one distribution switch during a phone call.""",
        commands="""show standby brief                      # HSRP role per VLAN; should match the STP root
show spanning-tree root                 # root bridge per VLAN
show etherchannel summary               # all members bundled (P)
show power inline                       # PoE budget and consumption
show interfaces counters errors         # bad links show before users complain
show stackwise-virtual                  # pair status on platforms that support it""",
        failures=(
            ("Traffic crosses between distribution switches unnecessarily", "Compare STP root with HSRP active per VLAN", "Make the same switch root and HSRP active for each VLAN"),
            ("One uplink of a pair carries nothing", "show spanning-tree for blocked ports", "Use a multichassis EtherChannel or routed uplinks so both paths forward"),
            ("Phones or access points do not power up", "show power inline for remaining budget", "Redistribute powered devices or add power supply capacity"),
            ("A loop in one closet disrupts the whole building", "Find how far the affected VLAN extends", "Keep VLANs local to an access block and enable BPDU guard on edge ports"),
        ),
        real="""Designs are standardised into a small number of building blocks: a closet, a distribution pair, a core pair, each with a template, a bill of materials and a test plan. That lets a new building be ordered and deployed without redesign, using zero touch provisioning or Catalyst Center where licensed.

Software versions are standardised and upgraded in waves. Monitoring covers uplink utilisation, port errors, PoE, power supplies and fan failures, and redundancy state, because a failed redundant part is silent until the second failure. The campus depends on and serves other teams: DHCP and DNS placement, RADIUS for 802.1X, the data centre firewall for inter-segment policy, and building management, which needs its own isolated VLANs.""",
        quiz=(
            ("What is the role of the distribution layer?", "Aggregate access switches, provide gateways and apply policy", ("Connect user devices directly", "Host application servers", "Terminate internet DNS"), "The core above it stays simple and fast."),
            ("Why align the STP root with the HSRP active switch?", "So frames take the direct path to the gateway", ("So DHCP is faster", "So VLAN IDs can repeat", "So PoE is shared"), "Misalignment sends traffic across the inter-switch link."),
            ("What does routed access remove from the uplinks?", "Spanning tree dependency", ("The need for IP addresses", "Power over Ethernet", "Redundant cabling"), "Layer 3 uplinks all forward using routing."),
        ),
    ),
}

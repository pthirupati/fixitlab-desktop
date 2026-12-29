@@ 1 RouterOS basics and Winbox
== why
RouterOS runs MikroTik hardware and virtual routers. The same settings are reachable through WinBox, WebFig, SSH and serial console, arranged as a menu tree such as `/ip address`. WinBox can also connect by MAC address, which rescues a router whose IP configuration is wrong. Learning the tree once means the same knowledge applies whether you click through windows or type commands.

```mermaid
flowchart LR
  w["WinBox / SSH / WebFig"] --> m["menu tree: /ip /interface /routing"] --> r["running configuration"]
```
== concepts
- **Menu path** — Commands live in menus; `print`, `add`, `set` and `remove` act on the items there.
- **Safe Mode** — Toggled with Ctrl+X in the terminal; changes are undone if the session drops before you release it.
- **MAC-WinBox** — Layer 2 access from the same segment, without an IP address on either side.
- **Export** — `/export` prints the configuration as commands, showing what differs from defaults.
- **Default configuration** — The factory firewall, bridge and DHCP setup applied on many home and office models.
== example
A new router is identified, named and given a LAN address.

```bash
[admin@MikroTik] > /system resource print
   uptime: 4m12s
   version: 7.20 (stable)
   free-memory: 812.4MiB
   board-name: RB5009UG+S+
[admin@MikroTik] > /system identity set name=edge1
[admin@edge1] > /ip address add address=192.168.88.1/24 interface=bridge
[admin@edge1] > /ip address print
Columns: ADDRESS, NETWORK, INTERFACE
#  ADDRESS          NETWORK       INTERFACE
0  192.168.88.1/24  192.168.88.0  bridge
```

The resource output is trimmed; the prompt changes as soon as the identity is set.
== fail
**1. WinBox drops and cannot reconnect after an address or firewall change.**

The change cut your own management path. Connect by MAC address from the same segment and correct it, and next time enable Safe Mode first so a lost session reverts the change.

**2. The router does not appear in WinBox neighbors.**

The computer is on the WAN port, where the default configuration blocks MAC access, or on another segment. Plug into a LAN port and check `/tool mac-server` interface lists.

**3. Settings from an old script fail with `bad command name`.**

The script was written for another RouterOS major version or a package that is not installed. Check `/system package print`, compare with the v7 menu using Tab completion and rewrite the command.
== real
Engineers keep a text `/export` of every router in version control and compare it after changes. Default accounts are replaced and management is limited to trusted subnets.
== quiz
? Which access method works with no IP configured on the router?
+ WinBox by MAC address
- SSH to 0.0.0.0
- WebFig over the internet
= It runs at layer 2 on the local segment.
? What does Safe Mode do if your session disconnects?
+ Rolls back the changes made while it was on
- Saves them permanently
- Reboots into Netinstall
= Unreleased changes are undone.
? Which command shows the configuration as re-usable commands?
+ /export
- /system resource print
- /log print
= The output can be reviewed or applied to another router.

@@ 2 Interfaces and bridging
== why
A MikroTik bridge joins ports into one layer 2 network, like a switch. Addresses, DHCP servers and firewall interface matches then belong on the bridge, not on its member ports. With VLAN filtering the same bridge carries several isolated networks over trunk and access ports. Getting the port and VLAN membership right is the foundation every later addressing and filtering rule depends on.

```mermaid
flowchart LR
  e2["ether2 access vlan 10"] --> br["bridge1"]
  e3["ether3 access vlan 20"] --> br
  br -- "tagged 10,20" --> e5["ether5 trunk"]
```
== concepts
- **Bridge port** — An interface added under `/interface bridge port`; it stops acting as a separate routed port.
- **PVID** — The VLAN assigned to untagged frames entering a port.
- **Bridge VLAN table** — `/interface bridge vlan` lists which ports carry each VLAN tagged or untagged.
- **Hardware offload** — Supported switch chips forward in hardware, shown by the `H` flag on bridge ports.
- **VLAN interface** — An `/interface vlan` on the bridge that gives the router an address in that VLAN.
== example
Two access VLANs and one trunk are configured, with filtering enabled last.

```bash
/interface bridge add name=bridge1 vlan-filtering=no
/interface bridge port add bridge=bridge1 interface=ether2 pvid=10
/interface bridge port add bridge=bridge1 interface=ether3 pvid=20
/interface bridge port add bridge=bridge1 interface=ether5
/interface bridge vlan add bridge=bridge1 vlan-ids=10 tagged=bridge1,ether5 untagged=ether2
/interface bridge vlan add bridge=bridge1 vlan-ids=20 tagged=bridge1,ether5 untagged=ether3
/interface vlan add name=vlan10 interface=bridge1 vlan-id=10
/ip address add address=10.10.10.1/24 interface=vlan10
/interface bridge set bridge1 vlan-filtering=yes
```

The bridge itself is tagged in each VLAN so the router can reach it; `/interface bridge vlan print` confirms membership.
== fail
**1. Access to the router is lost the moment VLAN filtering is turned on.**

Your management port or the bridge itself is missing from the VLAN table. Reconnect through a port outside the bridge or by console, add `bridge1` as tagged for the management VLAN and set the port PVID before enabling.

**2. A DHCP server on `ether2` stops answering after the port joins a bridge.**

The server is bound to a slave interface. Move the DHCP server and IP address to the bridge or the relevant VLAN interface.

**3. The network floods and freezes after adding a second cable between switches.**

A layer 2 loop formed with spanning tree disabled. Set `protocol-mode=rstp` on the bridge, or build the two links as a bonding interface if both should carry traffic.
== real
Access routers and switches use one VLAN-aware bridge with a documented port map. Changes are made from a dedicated management port under Safe Mode.
== quiz
? Where should the LAN IP address go when ports are bridged?
+ On the bridge or its VLAN interface
- On every member port
- On the first member port only
= Member ports are no longer independent layer 3 interfaces.
? What does `pvid=20` on a port do?
+ Puts incoming untagged frames into VLAN 20
- Limits the port to 20 Mbps
- Tags all outgoing frames with 20
= PVID classifies untagged ingress traffic.
? Why must the bridge itself be tagged in a VLAN the router serves?
+ So the CPU receives that VLAN's frames
- To enable hardware offload
- To disable RSTP
= The bridge interface is the router's own port on the bridge.

@@ 3 Firewall and mangle
== why
The RouterOS firewall filters packets in the `input`, `forward` and `output` chains and translates addresses in NAT. Mangle marks packets and connections so that queues or routing tables can treat them differently. Rules are evaluated top to bottom, so order is as important as content. A wrong or misplaced rule can either expose the router or cut off the whole network, so read counters after every change.

```mermaid
flowchart LR
  p["packet"] --> q{"for the router?"}
  q -- yes --> i["input chain"]
  q -- no --> f["forward chain"]
```
== concepts
- **Connection tracking** — Lets rules match `established`, `related`, `invalid` and `new` connection states.
- **Interface list** — A named group such as `WAN` used instead of individual ports in rules.
- **Masquerade** — Source NAT to the outgoing interface address, for dynamic public addresses.
- **mark-connection and mark-packet** — Mangle actions that tag traffic for later matching.
- **FastTrack** — A shortcut for established connections that bypasses queues and mangle.
== example
A minimal input policy protects the router, NAT gives the LAN internet access and VoIP is marked.

```bash
/ip firewall filter add chain=input connection-state=established,related action=accept
/ip firewall filter add chain=input connection-state=invalid action=drop
/ip firewall filter add chain=input in-interface-list=LAN action=accept
/ip firewall filter add chain=input action=drop
/ip firewall nat add chain=srcnat out-interface-list=WAN action=masquerade
/ip firewall mangle add chain=forward protocol=udp dst-port=5060 action=mark-connection new-connection-mark=voip passthrough=yes
/ip firewall mangle add chain=forward connection-mark=voip action=mark-packet new-packet-mark=voip-pkt passthrough=no
/ip firewall filter print stats
```

The stats view shows packet and byte counters per rule; a rising count on the last drop confirms unwanted traffic is being refused.
== fail
**1. A new accept rule has a zero counter and traffic is still blocked.**

It was added below the drop rule. Move it above with `/ip firewall filter move` or add it using `place-before`.

**2. Mangle marks and queues have no effect on most traffic.**

A FastTrack rule sends established connections around them. Disable it or restrict it so connections that need marking are excluded.

**3. The router answers DNS queries from the internet.**

`allow-remote-requests=yes` is set and the input chain accepts from WAN. Drop input from the WAN list, as in the final rule above, and confirm from outside that port 53 is closed.
== real
Operators start from the default rules, group ports into interface lists and read counters before and after a change. Mangle is used sparingly because each rule costs CPU.
== quiz
? Which chain protects services on the router itself?
+ input
- forward
- srcnat
= Forward handles traffic passing through.
? Why can FastTrack break a queue on packet marks?
+ Fast-tracked packets skip mangle and most queues
- It changes VLAN tags
- It disables connection tracking everywhere
= The shortcut bypasses the facilities that mark and shape.
? What does masquerade change?
+ The source address of outgoing packets
- The destination port of incoming packets
- The MAC address of the client
= It rewrites sources to the WAN address.

@@ 4 Routing and OSPF
== why
A router forwards using the most specific matching route. Static routes suit a few fixed paths; OSPF learns routes from neighbours and reconverges when a link fails. RouterOS v7 configures OSPF with instances, areas and interface templates that select which interfaces take part. Understanding which route wins, and why, is the key to predicting what happens when a cable is pulled.

```mermaid
flowchart LR
  a["R1 lo 10.255.0.1"] -- "10.0.12.0/30 area 0" --- b["R2 lo 10.255.0.2"]
```
== concepts
- **Distance** — Preference between route sources; lower wins. Connected is 0, static 1 and OSPF 110 by default.
- **Instance and area** — The OSPF process with its router ID, and the group of routers sharing a topology database.
- **Interface template** — Matches interfaces or networks to an area and sets cost and type.
- **Neighbor state** — Adjacency progress; `Full` means databases are synchronised.
- **check-gateway** — Makes a static route inactive when its gateway stops answering ping or ARP.
== example
R1 joins area 0 on its link to R2 and advertises its loopback.

```bash
/routing ospf instance add name=default router-id=10.255.0.1
/routing ospf area add name=backbone area-id=0.0.0.0 instance=default
/routing ospf interface-template add area=backbone interfaces=ether1 type=ptp
/routing ospf interface-template add area=backbone interfaces=lo passive
/routing ospf neighbor print
 0  instance=default area=backbone address=10.0.12.2 router-id=10.255.0.2 state="Full"
/ip route print where ospf
DAo 10.255.0.2/32  10.0.12.2%ether1  110
```

Output is trimmed; a Full neighbour and a `DAo` route (dynamic, active, OSPF) show the adjacency works. The loopback address is assumed to be configured already.
== fail
**1. No neighbour ever appears.**

The interface template does not match the link, the two ends are in different areas or the input chain drops protocol `ospf`. Check `/routing ospf interface print` and permit OSPF between the routers.

**2. The neighbour sticks in `ExStart` or `Exchange`.**

The two ends have different MTU, so large database packets are lost. Compare interface MTU on both sides and make them equal.

**3. A backup static route never takes over.**

The primary route stays active because its gateway interface remains up. Add `check-gateway=ping` to the primary and give the backup a higher `distance`.
== real
Internal networks run OSPF for loopbacks and links with passive interfaces toward customers. Costs are set deliberately so failover paths are predictable.
== quiz
? Two routes to the same prefix have distance 1 and 110. Which is active?
+ Distance 1
- Distance 110
- Both equally
= The lower distance is preferred.
? What does a passive interface template do?
+ Advertises the network without forming neighbours on it
- Drops all traffic on the interface
- Makes the router a route reflector
= No hellos are exchanged there.
? Which state indicates a complete adjacency?
+ Full
- Init
- 2-Way
= Full means the link state databases are synchronised.

@@ 5 BGP for ISPs
== why
BGP exchanges routes between autonomous systems and is how an ISP announces its address space to upstream providers. It applies policy instead of simply choosing the shortest link, so mistakes can leak routes to the whole internet. Current RouterOS 7 releases define the AS in a BGP instance and peers as connections. Upstream providers usually filter too, but your router should never depend on them to catch your mistakes.

```mermaid
flowchart LR
  isp["AS 65531 your network"] -- eBGP --> up["AS 65532 upstream"]
```
== concepts
- **Instance** — Holds the local AS number and router ID; check your version, since older v7 releases set them on connections and templates.
- **local.role** — Mandatory on a connection, for example `ebgp`, `ibgp` or `ibgp-rr`.
- **output.network** — An address list of prefixes to advertise, each needing an active route of exactly that prefix.
- **Routing filter** — Rules deciding which prefixes are accepted from or sent to a peer.
- **Route reflector** — An iBGP router that passes routes between clients so a full mesh is unnecessary.
== example
A router announces its /24 to one upstream (documentation addresses shown).

```bash
/ip firewall address-list add list=bgp-networks address=198.51.100.0/24
/routing bgp instance add name=bgp1 as=65531 router-id=10.0.12.1
/routing bgp connection add name=toUp instance=bgp1 remote.address=10.0.12.2 remote.as=65532 local.role=ebgp output.network=bgp-networks output.network-blackhole=yes
/routing bgp session print
Flags: E - ESTABLISHED
 0  E name="toUp-1" instance=bgp1 remote.address=10.0.12.2 .as=65532
     output.network=bgp-networks ebgp hold-time=3m keepalive-time=1m
```

The `E` flag means the session is established; `output.network-blackhole` supplies the route needed for the announcement.
== fail
**1. The session never establishes and the log shows `Invalid remote AS`.**

The configured `remote.as` differs from what the peer sends. Confirm the AS numbers with the provider, and check that TCP port 179 is accepted in the input chain.

**2. The session is up but the upstream receives no prefix.**

No `output.network` list is set, or the list has a prefix with no matching active route. Add the exact prefix to the list and enable `output.network-blackhole`, then check `/routing bgp advertisements print`.

**3. Traffic from one provider starts transiting your router to another.**

With two upstreams and no output filter, routes learned from one are re-advertised to the other. Apply filters with `output.filter-chain` that permit only your own prefixes, and filter inbound too.
== real
ISPs filter every session in both directions, set prefix limits and test changes in a lab such as CHR virtual routers. They watch session uptime and accepted prefix counts.
== quiz
? Which port does BGP use?
+ TCP 179
- UDP 521
- TCP 8291
= 8291 is WinBox.
? Why must an advertised prefix exist in the routing table?
+ output.network advertises only prefixes with an exact active route
- BGP cannot read address lists
- OSPF requires it
= A blackhole route is the usual way to provide it.
? What prevents accidental transit between two providers?
+ Output filters limiting announcements to your own prefixes
- A shorter hold time
- Masquerade
= Policy must stop learned routes being passed on.

@@ 6 Wireless and CAPsMAN
== why
CAPsMAN lets one router configure many access points. Access points (CAPs) connect to the manager, which creates their interfaces from provisioning rules. Devices with `wifi-qcom` or `wifi-qcom-ac` packages use the `/interface wifi` menus; older hardware with the `wireless` package uses a separate, incompatible CAPsMAN. This keeps SSIDs and passwords consistent across a building and avoids logging in to each radio separately.

```mermaid
flowchart LR
  m["CAPsMAN router"] --> a["CAP lobby"]
  m --> b["CAP floor 2"]
```
== concepts
- **Configuration profile** — SSID, country and security settings defined once under `/interface wifi configuration`.
- **Provisioning rule** — Says which profile new radios receive, optionally matched by supported bands.
- **configuration.manager=capsman** — Set on a CAP radio to hand its control to the manager.
- **Datapath** — Defines which bridge client traffic joins.
- **Discovery** — CAPs find the manager at layer 2 or through `caps-man-addresses`.
== example
The manager publishes one SSID and a CAP is pointed at it.

```bash
# on the manager
/interface wifi configuration add name=cfg-office ssid=office country=Latvia security.authentication-types=wpa2-psk,wpa3-psk security.passphrase=ChangeMe-2026
/interface wifi provisioning add action=create-dynamic-enabled master-configuration=cfg-office
/interface wifi capsman set enabled=yes ca-certificate=auto
# on each CAP
/interface wifi datapath add name=capdp bridge=bridgeLocal
/interface wifi set [find default-name=wifi1] configuration.manager=capsman datapath=capdp
/interface wifi cap set enabled=yes caps-man-addresses=192.168.99.1 slaves-datapath=capdp
# back on the manager
/interface wifi capsman remote-cap print
```

The last command should list each connected CAP; use your own country code and passphrase.
== fail
**1. A CAP never shows in `remote-cap print`.**

It cannot reach the manager, or one side uses the old `wireless` package. Check `/system package print` on both, confirm IP reachability and set `caps-man-addresses` when they are on different subnets.

**2. The CAP connects but broadcasts no SSID.**

No provisioning rule matches its radios, for instance a band condition that excludes them. Relax or add the rule, then run `/interface wifi capsman remote-cap provision [find]`.

**3. Clients join but get no IP address.**

The CAP datapath is not attached to the bridge that reaches the DHCP server. Set the datapath `bridge` on the CAP and check VLAN tagging on its uplink.
== real
Offices and hotels define profiles per SSID centrally and name each CAP by location. A client's signal in `/interface wifi registration-table print` guides AP placement.
== quiz
? Where are SSID and passphrase defined with CAPsMAN?
+ In configuration or security profiles on the manager
- Separately on every client
- In the CAP's DNS settings
= Profiles are pushed to CAPs by provisioning.
? What decides which profile a new radio receives?
+ A provisioning rule
- The NAT table
- Spanning tree priority
= Rules match radios and assign configurations.
? Can the wifi CAPsMAN manage a radio using the old wireless package?
+ No, it needs the legacy CAPsMAN
- Yes, automatically
- Only over IPsec
= The two systems are separate.

@@ 7 VPN and tunneling
== why
Tunnels connect sites and remote users across untrusted networks. RouterOS v7 includes WireGuard, IPsec, L2TP and others. WireGuard needs only a key pair per peer, an allowed address list and a reachable UDP port, which makes it a practical first choice. Encryption protects the path only; firewall rules still decide what the remote side may reach once it is connected.

```mermaid
flowchart LR
  a["site A 192.168.10.0/24"] == "WireGuard 10.99.0.0/30" ==> b["site B 192.168.20.0/24"]
```
== concepts
- **Key pair** — Each side keeps its private key and gives the other its public key.
- **Allowed address** — The prefixes accepted from a peer, which also select the peer for outgoing packets.
- **Persistent keepalive** — Periodic packets that keep NAT mappings open behind a NAT device.
- **Route** — The allowed list does not add routes; add them under `/ip route`.
- **MTU** — Encapsulation reduces the usable packet size inside the tunnel.
== example
Site A builds its half of a site-to-site tunnel.

```bash
/interface wireguard add name=wg1 listen-port=13231
/interface wireguard print
 0  R name="wg1" mtu=1420 listen-port=13231 public-key="<site A public key>"
/interface wireguard peers add interface=wg1 public-key="<site B public key>" endpoint-address=203.0.113.20 endpoint-port=13231 allowed-address=10.99.0.2/32,192.168.20.0/24 persistent-keepalive=25s
/ip address add address=10.99.0.1/30 interface=wg1
/ip route add dst-address=192.168.20.0/24 gateway=wg1
/ip firewall filter add chain=input protocol=udp dst-port=13231 action=accept place-before=0
/interface wireguard peers print detail
```

Site B mirrors this with its own addresses; a recent `last-handshake` and rising `rx` and `tx` show the tunnel is alive.
== fail
**1. No handshake occurs.**

The UDP port is blocked, the endpoint is wrong or the public keys are swapped. Verify the accept rule sits above the input drop and that each peer holds the other side's public key.

**2. Handshake succeeds but the remote LAN is unreachable.**

The route is missing or the remote prefix is absent from `allowed-address`. Add both, and accept forwarding between the LAN and `wg1`.

**3. Ping works but large transfers stall.**

Packets exceed the path MTU inside the tunnel. Lower the WireGuard MTU or clamp TCP MSS with a mangle `change-mss` rule.
== real
Branch offices connect to a hub over WireGuard or IPsec, with OSPF or static routes on top. Keys are rotated when devices are replaced, and unused peers are removed.
== quiz
? Which value do you share with the remote peer?
+ Your public key
- Your private key
- The router password
= The private key never leaves the device.
? Does `allowed-address` create a route in RouterOS?
+ No, add the route yourself
- Yes, always
- Only for IPv6
= It filters and selects peers but does not fill the routing table.
? Why set persistent keepalive behind NAT?
+ To keep the NAT mapping open so the peer can reach you
- To encrypt the traffic twice
- To raise the MTU
= Idle mappings expire without periodic packets.

@@ 8 Scripts and automation
== why
RouterOS has a built-in scripting language and a scheduler, so routine tasks such as backups, notifications or failover reactions run on the router itself. Scripts are stored under `/system script` and can be run by hand, by the scheduler or by other tools. A script that works unattended needs clear logging, because nobody sees its errors on the screen.
== concepts
- **Variables** — `:local` is visible in the current scope; `:global` persists between scripts.
- **find** — `[/menu find where ...]` returns internal item ids to act on.
- **Scheduler** — Runs a script at a start time and interval, or at startup.
- **Policy** — Permissions such as `read`, `write` and `test` that limit what a script may do.
- **Error handling** — `:do { } on-error={ }` catches a failed command.
== example
A daily script writes a backup and an export named after the router.

```bash
/system script add name=nightly-backup policy=ftp,read,write,sensitive,test source={
  :local n [/system identity get name]
  /system backup save name="$n-nightly" password="ChangeMe-2026"
  /export file="$n-nightly"
  :log info "backup done for $n"
}
/system scheduler add name=nightly interval=1d start-time=01:00:00 on-event=nightly-backup policy=ftp,read,write,sensitive,test
/system script run nightly-backup
/file print where name~"nightly"
```

The file list should show a `.backup` and an `.rsc` file, and `/log print` the info line.
== fail
**1. The script runs by hand but fails from the scheduler with `not enough permissions`.**

The scheduler's policy does not cover what the script needs. Give the scheduler entry the same policies as the script.

**2. A variable is empty inside a `:do` block or a second script.**

It was declared `:local` in another scope. Pass the value in the same block, or declare it `:global` in both places.

**3. Backups exist but are gone after a router failure.**

They were left only on the router's storage. Send them off with `/tool fetch` upload or email, or pull them from a server, and test that the export applies to a spare device.
== real
Networks schedule configuration exports, certificate checks and address-list updates. Larger fleets drive routers from outside through SSH or the REST API so changes are tracked centrally.
== quiz
? Which declaration keeps a variable available to other scripts?
+ :global
- :local
- :put
= Global variables persist in the environment.
? What is the difference between a `.backup` and an `.rsc` export?
+ The backup is a binary restore image, the export is readable commands
- They are identical
- The export includes the operating system
= Exports can be reviewed and applied selectively.
? What runs a script every night?
+ A scheduler entry
- A bridge port
- A mangle rule
= The scheduler triggers on time and interval.

@@ 9 Monitoring and Netwatch
== why
Netwatch checks whether hosts respond and runs scripts when their state changes. Combined with logging, SNMP and interface statistics, it tells you that a link or server failed before users call. A good check targets something that proves the path works, not only the nearest gateway. Start with a few checks you will act on, since alerts nobody trusts are soon ignored.
== concepts
- **Netwatch host** — A target with a check type such as `simple`, `icmp`, `tcp-conn` or `http-get`.
- **up-script and down-script** — Commands run only when the state changes.
- **Logging action** — Sends chosen topics to memory, disk or a remote syslog server.
- **SNMP** — Read-only access for a monitoring system to graph counters.
- **Torch** — A live view of traffic on one interface by address and port.
== example
The router watches a public address and records changes, then traffic is inspected.

```bash
/tool netwatch add name=upstream host=1.1.1.1 type=icmp interval=10s down-script=":log error \"upstream DOWN\"" up-script=":log info \"upstream UP\""
/tool netwatch print
Columns: NAME, TYPE, HOST, STATUS
#  NAME      TYPE  HOST     STATUS
0  upstream  icmp  1.1.1.1  up
/snmp set enabled=yes
/snmp community set [find default=yes] name=netmon-ro addresses=10.0.0.5/32
/tool torch interface=ether1 src-address=0.0.0.0/0
```

`STATUS up` confirms replies; torch then shows which addresses are using the bandwidth right now.
== fail
**1. Netwatch reports up although the internet path is broken.**

It pings the ISP gateway or reaches the target through a backup link. Watch a host beyond the provider and pin its route through the link you are testing.

**2. The down script does nothing.**

The script lacks permission or contains a quoting error. Test the command in the terminal, check `/log print where topics~"netwatch|script"` and keep the action within allowed policies.

**3. The monitoring server cannot poll SNMP.**

SNMP is disabled, the community restricts another address or the input chain drops UDP 161. Set the right source in the community and add an accept rule above the drop.
== real
Operators ship logs to a central syslog, graph interfaces with SNMP and keep Netwatch for immediate local reactions such as switching a route. Community strings are restricted to the monitoring host.
== quiz
? When does a down-script run?
+ When the host changes from up to down
- On every probe
- Only at boot
= Scripts react to state transitions.
? Which tool shows live traffic flows on an interface?
+ Torch
- Netinstall
- Scheduler
= It breaks traffic down by address, protocol and port.
? Why limit the SNMP community by address?
+ So only the monitoring server can read the data
- To increase the polling rate
- To enable writes
= The community string alone is weak protection.

@@ 10 Enterprise WISP design
== why
A wireless ISP delivers service over radio links from towers to subscribers. The design has to separate management from customer traffic, keep fault domains small, shape each subscriber to the sold plan and authenticate them. Routing to each tower, rather than bridging the whole network, is what keeps it stable as it grows. It brings together routing, VLANs, queues and monitoring from the earlier modules into one service.

```mermaid
flowchart LR
  core["core + BGP"] --> t1["tower router A"] --> s1["subscriber CPEs"]
  core --> t2["tower router B"] --> s2["subscriber CPEs"]
```
== concepts
- **Routed access** — Each tower has its own subnets, limiting broadcast and loop damage to one site.
- **PPPoE** — Per-subscriber sessions with a username, address and rate limit.
- **Simple queue** — Shapes a target's upload and download with `max-limit`.
- **Management VRF or VLAN** — Keeps device administration unreachable from customers.
- **Oversubscription** — The ratio of sold bandwidth to backhaul capacity, which must be tracked.
== example
A tower router offers PPPoE with a 20 down, 5 up Mbps plan.

```bash
/ip pool add name=subs ranges=100.64.10.10-100.64.10.250
/ppp profile add name=plan20 local-address=100.64.10.1 remote-address=subs rate-limit=5M/20M
/interface pppoe-server server add service-name=isp interface=vlan100 default-profile=plan20 disabled=no
/ppp secret add name=cust1001 password=ChangeMe-2026 service=pppoe profile=plan20
/ppp active print
Columns: NAME, SERVICE, CALLER-ID, ADDRESS, UPTIME
0 cust1001  pppoe  48:A9:8A:11:22:33  100.64.10.250  3m10s
/queue simple print
```

`rate-limit` is read as upload/download from the router's view of the client, and a dynamic queue appears for the active session.
== fail
**1. A fault on one tower takes down others.**

All sites share one bridged layer 2 domain, so loops and broadcast storms travel everywhere. Route between towers, run OSPF over backhauls and keep bridging local.

**2. Subscribers get more than their plan allows.**

FastTrack or a missing profile limit lets traffic bypass the queue. Set `rate-limit` on the profile and exclude subscriber traffic from FastTrack.

**3. Evening speeds collapse although radios show good signal.**

The backhaul or sector is oversubscribed. Graph peak utilisation per link, upgrade or split the sector, and shape at the tower so one user cannot take all capacity.
== real
WISPs keep subscriber accounts in RADIUS, template tower router configurations and monitor every backhaul. Capacity is planned from peak-hour graphs rather than the sum of plan speeds.
== quiz
? Why route to each tower instead of bridging the whole network?
+ To contain broadcast and loop problems to one site
- To avoid using IP addresses
- To remove the need for monitoring
= Routing creates fault boundaries.
? In `rate-limit=5M/20M` what is the subscriber's download speed?
+ 20 Mbps
- 5 Mbps
- 25 Mbps
= The first value is the router's receive rate, the client's upload.
? What should be true of management addresses?
+ Customers cannot reach them
- They are public
- They share the subscriber pool
= Separation protects the infrastructure.

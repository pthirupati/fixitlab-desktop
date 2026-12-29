@@ 1 Installation and interfaces
== why
pfSense is a FreeBSD-based firewall and router managed from a web interface. It needs at least a WAN and a LAN interface, and assigning them correctly decides which side is trusted. A console menu remains available when the web interface is unreachable. Plan the addressing and note which physical port is which before you start, to avoid locking yourself out.

```mermaid
flowchart LR
  i["internet"] --> w["WAN"] --> f["pfSense"] --> l["LAN 192.168.1.0/24"]
```
== concepts
- **WAN and LAN** — WAN faces the upstream and blocks unsolicited inbound traffic; LAN is the trusted side with an allow rule by default.
- **Device names** — FreeBSD driver names such as `igb0`, `ix0` or `vtnet0` identify ports.
- **Console menu** — Options to assign interfaces, set addresses, open a shell and restore an earlier configuration.
- **Setup wizard** — The first web login walks through hostname, time zone, WAN type and the admin password.
- **OPT interfaces** — Additional ports you name for DMZ, guest or sync use.
== example
After installation the console menu shows the assignments, and option 8 opens a shell to confirm them.

```bash
 WAN (wan)       -> vtnet0     -> v4/DHCP4: 203.0.113.15/24
 LAN (lan)       -> vtnet1     -> v4: 192.168.1.1/24
Enter an option: 8
# ifconfig vtnet1 | grep -E 'status|inet '
	inet 192.168.1.1 netmask 0xffffff00 broadcast 192.168.1.255
	status: active
# netstat -rn4 | grep default
default            203.0.113.1        UGS      vtnet0
```

LAN has its address, the link is active and the default route leaves through WAN; then browse to `https://192.168.1.1`.
== fail
**1. The web interface does not load from the computer.**

WAN and LAN are swapped, or the computer is on the WAN port where access is blocked. Use console option 1 to reassign, matching ports by MAC address or by watching link status.

**2. WAN shows no address or `0.0.0.0`.**

The upstream uses PPPoE or a static address, or the modem has remembered the previous device's MAC. Set the correct type under Interfaces > WAN and power cycle the modem.

**3. LAN clients reach nothing because WAN and LAN use the same subnet.**

The upstream router also hands out 192.168.1.0/24, so routing is ambiguous. Change the LAN address with console option 2 to another private range.
== real
Administrators label physical ports to match interface names and record them. New firewalls get a changed admin password and management limited to trusted networks before they go live.
== quiz
? Which interface blocks unsolicited inbound connections by default?
+ WAN
- LAN
- Loopback
= Inbound rules on WAN must be added deliberately.
? How do you recover if interfaces were assigned the wrong way round?
+ Use the console menu to assign interfaces again
- Wait for the web interface to fix it
- Change the DNS server
= The console works without network access.
? What is `igb0`?
+ A network port named by its FreeBSD driver
- A VPN user
- A firewall state
= The name shows the driver and unit number.

@@ 2 Firewall rules and NAT
== why
pfSense filters traffic on the interface where it enters, evaluating rules top down with the first match winning. Anything unmatched is blocked. NAT is configured separately: outbound NAT hides internal addresses and port forwards publish internal services. Knowing where a packet is evaluated explains most cases where a rule appears to be ignored, or a published service stays unreachable.

```mermaid
flowchart LR
  c["client on WAN"] --> n["port forward 443"] --> r["WAN pass rule"] --> s["server 192.168.1.10"]
```
== concepts
- **Inbound evaluation** — Put a rule on the tab of the interface the connection arrives on.
- **Stateful filtering** — Replies to an allowed connection pass automatically through the state table.
- **Alias** — A named list of hosts, networks or ports used in rules.
- **Port forward** — Under Firewall > NAT, translates a WAN address and port to an internal host, with an associated pass rule.
- **Outbound NAT** — Automatic mode translates internal networks to the WAN address; Hybrid adds your own rules.
== example
A web server is published and the loaded rule set is checked from the shell.

```bash
# Firewall > NAT > Port Forward: WAN address, TCP 443 -> 192.168.1.10:443
# pfctl -sn | grep 443
rdr on vtnet0 inet proto tcp from any to 203.0.113.15 port = https -> 192.168.1.10
# pfctl -ss | grep 192.168.1.10
all tcp 192.168.1.10:443 (203.0.113.15:443) <- 198.51.100.7:52114       ESTABLISHED:ESTABLISHED
```

The `rdr` line proves the translation is loaded and the state entry shows an outside client connected through it.
== fail
**1. The port forward does not work from outside.**

The associated filter rule is missing, the server's gateway is not pfSense or an upstream device blocks the port. Check the WAN rules and states, and capture with Diagnostics > Packet Capture on WAN then LAN.

**2. It works from the internet but not from the LAN using the public name.**

The connection loops back to the WAN address without reflection. Add a DNS Resolver host override pointing the name to the internal address, or enable NAT reflection.

**3. A block rule is added but traffic keeps flowing.**

An earlier pass rule matches first, or an existing state is still open. Move the block above the pass rule and clear the matching states under Diagnostics > States.
== real
Teams use aliases so rules read as intent, describe every rule and enable logging on the ones they need to audit. Unused port forwards are removed.
== quiz
? Where do you write a rule restricting what LAN hosts may reach?
+ On the LAN tab
- On the WAN tab
- In the DHCP server
= Filtering happens where traffic enters the firewall.
? Which rule wins when two match?
+ The first one from the top
- The last one
- The most specific one regardless of order
= Interface rules are first match.
? Why can a new block rule appear to do nothing for a current download?
+ The existing state still allows it
- pfSense applies rules only at reboot
- Block rules need NAT
= Kill the state to cut the established connection.

@@ 3 VPN IPsec and OpenVPN
== why
pfSense can join sites and remote users over encrypted tunnels. IPsec is the common choice for site-to-site links, including to other vendors. OpenVPN is widely used for remote access, running over one UDP or TCP port with certificate and user authentication. The tunnel is only half the job: routes and firewall rules at both ends decide what can actually use it.
== concepts
- **Phase 1 and Phase 2** — IPsec first builds an IKE association between peers, then child associations describing which subnets are protected.
- **Certificate authority** — Created under System > Certificates to sign VPN server and user certificates.
- **Tunnel network** — A separate subnet OpenVPN assigns to connected clients.
- **VPN interface rules** — Traffic arriving through a tunnel needs pass rules on the IPsec or OpenVPN tab.
- **Status pages** — Status > IPsec and Status > OpenVPN show what is connected.
== example
A site-to-site IPsec tunnel is configured under VPN > IPsec with matching settings at both ends, then checked from the shell.

```bash
# Phase 1: IKEv2, remote gateway 198.51.100.20, AES-GCM, SHA256, DH 14, pre-shared key
# Phase 2: local LAN subnet 192.168.1.0/24, remote 192.168.20.0/24
# swanctl --list-sas
con1: #3, ESTABLISHED, IKEv2
  local  '203.0.113.15' @ 203.0.113.15[500]
  remote '198.51.100.20' @ 198.51.100.20[500]
  con1: #5, reqid 1, INSTALLED, TUNNEL, ESP:AES_GCM_16-256
    local  192.168.1.0/24
    remote 192.168.20.0/24
```

The output is trimmed; `ESTABLISHED` is Phase 1 and `INSTALLED` with both subnets is Phase 2.
== fail
**1. Phase 1 never establishes and the log shows `NO_PROPOSAL_CHOSEN`.**

The two ends offer different encryption, hash or DH groups. Read Status > System Logs > IPsec on the responder and make the proposals identical.

**2. Phase 1 is up but no Phase 2, with `TS_UNACCEPTABLE`.**

The local and remote networks do not mirror each other. Enter the same subnets reversed on the other side.

**3. OpenVPN users connect but cannot reach the LAN.**

The server does not push the LAN route, there is no rule on the OpenVPN tab or the LAN host replies elsewhere. Add the subnet to IPv4 Local Network(s), add a pass rule and check the host's gateway.
== real
Remote access uses per-user certificates, often with a directory or MFA behind it, and certificates are revoked when people leave. The client export package produces ready configuration files.
== quiz
? Which IPsec phase defines the protected subnets?
+ Phase 2
- Phase 1
- The DHCP phase
= Phase 1 authenticates the peers; Phase 2 carries the traffic selectors.
? Where are rules for decrypted OpenVPN traffic placed?
+ On the OpenVPN rules tab
- Only on the WAN tab
- Under Traffic Shaper
= The WAN rule only admits the tunnel itself.
? What should happen to a departing user's VPN certificate?
+ Revoke it in a revocation list used by the server
- Rename it
- Nothing, it expires eventually
= Revocation blocks it immediately.

@@ 4 Routing and VLANs
== why
pfSense routes between its interfaces and can create many of them on one physical port with 802.1Q VLAN tags. Each VLAN gets its own subnet, DHCP scope and rules, which separates guests, servers and staff. Static routes and gateways cover networks behind other routers. Plan subnets and switch tagging together, because a mistake on either side looks the same to a client.

```mermaid
flowchart LR
  p["pfSense vtnet1"] -- "trunk: 10, 30" --> sw["managed switch"] --> a["VLAN 10 staff"]
  sw --> g["VLAN 30 guest"]
```
== concepts
- **VLAN definition** — Created under Interfaces > Assignments > VLANs on a parent port, then assigned as an interface.
- **Tagged trunk** — The switch port to pfSense must carry each VLAN tagged.
- **No default rules** — A new interface blocks everything until you add pass rules.
- **Gateway** — A next hop defined under System > Routing before a static route can use it.
- **Gateway group** — Tiers several WANs for failover or load balancing.
== example
A guest VLAN with tag 30 is added on the LAN port and verified.

```bash
# Interfaces > Assignments > VLANs: parent vtnet1, tag 30; assign as GUEST, 192.168.30.1/24
# ifconfig vtnet1.30
vtnet1.30: flags=8843<UP,BROADCAST,RUNNING,SIMPLEX,MULTICAST> metric 0 mtu 1500
	inet 192.168.30.1 netmask 0xffffff00 broadcast 192.168.30.255
	vlan: 30 vlanproto: 802.1q vlanpcp: 0 parent interface: vtnet1
# GUEST rules: block to LAN subnets, block to This Firewall, then pass to any
```

The tag and parent confirm the interface; rule order keeps guests out of internal networks while allowing the internet. Add a DNS pass rule above the block if guests use the firewall for DNS.
== fail
**1. Devices in the new VLAN get no DHCP address.**

The switch does not tag VLAN 30 toward pfSense, or the DHCP server is not enabled for that interface. Capture on the VLAN interface; if no requests arrive, fix the switch trunk.

**2. The VLAN gets addresses but cannot reach anything.**

No pass rule exists on the new interface. Add one with the VLAN subnet as source, after any blocks.

**3. A static route to a branch network is ignored or replies never return.**

The router behind it lacks a return route, or the gateway was set on the LAN interface itself, which triggers NAT behaviour. Define the next hop under System > Routing, leave the LAN interface gateway as none and add the return path.
== real
Offices segment by trust level and write inter-VLAN rules explicitly. The switch port map and VLAN ids are documented beside the firewall configuration.
== quiz
? What do rules on a brand new OPT or VLAN interface allow?
+ Nothing until you add pass rules
- Everything
- Only DNS from the internet
= Unmatched traffic is blocked.
? What must the switch port facing pfSense do for VLANs 10 and 30?
+ Send them tagged
- Send them untagged together
- Block them
= Tags keep the networks distinct on one cable.
? Where is a next hop for a static route defined?
+ System > Routing
- Firewall > Aliases
- Status > Interfaces
= Routes reference a named gateway.

@@ 5 High availability CARP
== why
A single firewall is a single point of failure. Two pfSense nodes can share virtual IP addresses with CARP so the secondary takes over when the primary fails. State synchronisation keeps existing connections alive, and configuration synchronisation keeps rules identical. Both nodes need matching interface order, and the sync link should carry nothing else so its traffic stays protected from other hosts.

```mermaid
flowchart LR
  c["LAN clients"] --> v["CARP VIP"]
  v --> a["primary (MASTER)"]
  v -.-> b["secondary (BACKUP)"]
  a == "SYNC: pfsync + XMLRPC" ==> b
```
== concepts
- **CARP VIP** — A shared address under Firewall > Virtual IPs that clients use as their gateway.
- **VHID** — The group number identifying one virtual IP; it must not collide with others on the segment.
- **Advertising skew** — The node with the lower skew becomes master.
- **pfsync** — Replicates the state table over a dedicated sync interface.
- **XMLRPC sync** — Copies configuration from primary to secondary, set under System > High Avail. Sync.
== example
Each subnet needs three addresses: one per node and the shared VIP. After setup, status is read on both nodes.

```bash
# primary
# ifconfig vtnet1 | grep -E 'inet |carp:'
	inet 192.168.1.2 netmask 0xffffff00 broadcast 192.168.1.255
	inet 192.168.1.1 netmask 0xffffff00 broadcast 192.168.1.255 vhid 1
	carp: MASTER vhid 1 advbase 1 advskew 0
# secondary
# ifconfig vtnet1 | grep carp:
	carp: BACKUP vhid 1 advbase 1 advskew 100
```

One MASTER and one BACKUP is correct; Status > CARP (failover) shows the same and offers a maintenance mode for testing.
== fail
**1. Both nodes report MASTER.**

The backup cannot hear the advertisements: a switch or hypervisor filters multicast or MAC changes, or the VHID differs. Put both on the same segment, check VHIDs and, on virtual switches, allow promiscuous mode and forged transmits.

**2. Failover works but outbound connections break.**

Outbound NAT still uses each node's own WAN address. Use Hybrid or Manual outbound NAT and translate to the WAN CARP VIP.

**3. Configuration changes do not appear on the secondary.**

The XMLRPC settings have a wrong address or password, or the sync interface rules block it. Check the system log on the primary and allow the traffic on the SYNC interface.
== real
Changes are made only on the primary. Teams test failover in a window by entering persistent CARP maintenance mode and confirming sessions survive, and they upgrade the secondary first.
== quiz
? What do LAN clients use as their gateway in a CARP pair?
+ The CARP virtual IP
- The primary's own address
- The sync address
= The VIP moves between nodes.
? Which component preserves open connections during failover?
+ pfsync
- XMLRPC
- DHCP
= XMLRPC copies configuration, not states.
? How many addresses does a subnet need for a two-node cluster with one VIP?
+ Three
- One
- Two
= Each node has its own plus the shared one.

@@ 6 Traffic shaping
== why
When a link is full, traffic waits in line and interactive use suffers. Shaping decides who is served first or how much each may take. pfSense offers ALTQ queues, which prioritise by class, and limiters, which impose hard caps and can apply CoDel to reduce bufferbloat. It cannot create bandwidth, so measure the real link first and decide which traffic matters most.
== concepts
- **ALTQ queue** — A class with bandwidth and priority, set up most easily with the wizards under Firewall > Traffic Shaper.
- **Limiter** — A pipe with a maximum rate, created on the Limiters tab, usually one per direction.
- **Mask** — Gives each source or destination address its own share of a limiter.
- **In/Out pipe** — Advanced rule fields that send matching traffic into limiters.
- **Bufferbloat** — Latency caused by oversized queues filling under load.
== example
Guests are capped at 10 Mbit/s each way, per host.

```text
Firewall > Traffic Shaper > Limiters > New Limiter
  GuestUp    10 Mbit/s   Mask: Source address
  GuestDown  10 Mbit/s   Mask: Destination address
Firewall > Rules > GUEST > pass rule > Advanced > In / Out pipe
  In pipe: GuestUp     Out pipe: GuestDown
Diagnostics > Limiter Info
  lists each pipe with its bandwidth and a dynamic queue per active guest address
```

In and out are seen from the firewall, so traffic entering the GUEST interface is the guests' upload.
== fail
**1. The limit has no effect.**

Traffic matches an earlier rule without the pipes, or states opened before the change remain. Put the pipes on the rule that actually matches and reset the states.

**2. Download is capped at the upload figure and vice versa.**

The pipes are assigned the wrong way round, or a floating out rule reverses the sense. Swap them for interface rules and recheck Limiter Info during a test.

**3. Overall throughput drops after running the shaper wizard.**

The configured link speeds are below the real ones, or ALTQ overhead limits the hardware. Measure the actual rates and set slightly below them, or remove the shaper and use limiters.
== real
Sites cap guest networks, protect voice with priority queues and use CoDel limiters on congested uplinks. Results are judged by latency during a full-rate transfer, not by the speed test number alone.
== quiz
? Which feature enforces a hard maximum per host?
+ A limiter with a mask
- An alias
- A CARP VIP
= The mask creates a separate queue for each address.
? On a LAN rule, the In pipe applies to which client direction?
+ Upload
- Download
- Neither
= Packets coming into the interface travel from the client.
? Why set shaper bandwidth slightly below the real link speed?
+ So queuing happens on the firewall where it can be managed
- To save licence cost
- To disable NAT
= Otherwise the modem's buffer controls the order.

@@ 7 Monitoring and logs
== why
The firewall sees every flow between networks, so its logs and graphs are the first evidence in an outage or incident. pfSense keeps system and filter logs, draws historical graphs and shows live states. Logs stored only on the box are small and lost with it. Check them while things are healthy as well, so that you recognise what normal looks like when something breaks.
== concepts
- **Filter log** — Records matches of rules that have logging enabled, including the default block.
- **Status > Monitoring** — RRD graphs of throughput, CPU, memory, states and gateway quality.
- **Gateway monitoring** — `dpinger` pings a monitor address to measure loss and delay.
- **Remote logging** — Status > System Logs > Settings forwards entries to a syslog server.
- **Packet capture** — Diagnostics > Packet Capture records packets on a chosen interface.
== example
A blocked connection is followed live from the shell.

```bash
# tcpdump -n -e -ttt -i pflog0 port 3389
 00:00:00.000000 rule 4/0(match): block in on vtnet0: 198.51.100.7.51022 > 203.0.113.15.3389: Flags [S], length 0
# pfctl -si | grep -A2 'State Table'
State Table                          Total             Rate
  current entries                      412
  searches                          981223           54.1/s
```

The first line names the action, interface, source and destination of a refused RDP attempt; Status > System Logs > Firewall shows the same event in the web interface.
== fail
**1. An expected block does not appear in the logs.**

Logging is off for that rule, or default block logging was disabled. Enable Log on the rule and check that the display filter is not hiding entries.

**2. The gateway flaps between online and offline.**

The default monitor target, often the next hop, drops or rate-limits ping. Set a reliable Monitor IP on the gateway and review loss thresholds.

**3. New connections fail while existing ones work and the state count is at its limit.**

A flood or a chatty host filled the state table. Find the source in Diagnostics > States, block or limit it, and raise Firewall Maximum States if memory allows.
== real
Logs go to a central collector with alerts on VPN failures and admin logins. Only useful rules are logged, because logging all passed traffic buries the signal.
== quiz
? Which interface carries logged packet filter events?
+ pflog0
- lo0
- pfsync0
= tcpdump on pflog0 shows them live.
? Why forward logs to another server?
+ Local storage is limited and may be lost or altered
- It speeds up routing
- It is required for NAT
= A remote copy keeps history for investigations.
? What does gateway monitoring measure?
+ Loss and latency to a monitor address
- Disk wear
- The number of certificates
= The result decides whether the gateway is considered up.

@@ 8 Package ecosystem
== why
Packages add functions that the base firewall lacks, such as intrusion detection, DNS blocklists, certificate automation or monitoring agents. Each one also adds CPU, memory and disk use, more code on a security device and something to maintain through upgrades. Install only what answers a defined need, and remove anything nobody is reviewing or using any longer on the firewall.
== concepts
- **Package Manager** — System > Package Manager lists available and installed packages.
- **Suricata and Snort** — Intrusion detection engines that can also block in IPS modes.
- **pfBlockerNG** — Blocks addresses and domains from published feeds.
- **acme** — Issues and renews certificates from services such as Let's Encrypt.
- **Upgrade coupling** — Packages are built for a specific pfSense release and are managed with it.
== example
After installing from Available Packages, the shell confirms what is present and running.

```bash
# System > Package Manager > Available Packages > suricata > Install
# pkg info -x 'pfSense-pkg'
pfSense-pkg-suricata-7.0.8
# pgrep -lf suricata
48121 /usr/local/bin/suricata -i vtnet0 -D -c /usr/local/etc/suricata/suricata_52110_vtnet0/suricata.yaml
```

Versions and paths vary by release; a running process per configured interface shows the engine started. It starts only after you add an interface under Services > Suricata and download rules.
== fail
**1. Legitimate sites stop working after enabling a blocklist or IPS.**

A feed or rule matches wanted traffic. Find the block in the package's alerts, add a suppression or allow list entry and run new rule sets in alert-only mode first.

**2. The firewall becomes slow or runs out of memory.**

Inspection with large rule sets exceeds the hardware. Reduce categories and interfaces, check usage in Diagnostics > System Activity or move to bigger hardware.

**3. Package installation or update fails after a new pfSense release appeared.**

The system points at a newer repository than the installed version. Upgrade pfSense first, or select the current release branch under System > Update, before installing packages; do not force FreeBSD packages.
== real
Teams keep the package list short, record why each is installed and review alerts, since unread detection adds cost without protection. Upgrades are rehearsed with the same packages on a test unit.
== quiz
? Where are add-on packages installed from?
+ System > Package Manager
- Diagnostics > Backup & Restore
- Status > Gateways
= It offers packages built for the installed release.
? Why start a new IPS rule set in alert-only mode?
+ To find false positives before they block users
- To save bandwidth
- To avoid certificates
= Review first, then enforce.
? What is a risk of installing many packages?
+ More resource use and attack surface on the firewall
- Loss of the LAN interface name
- Automatic removal of rules
= Every package is extra software to run and patch.

@@ 9 Backup and restore
== why
The whole pfSense configuration lives in one XML file: interfaces, rules, users, certificates and most package settings. With a recent copy you can rebuild a dead firewall on new hardware quickly. Because it holds secrets, the file must be protected as carefully as the firewall. Take a fresh copy before every change so there is always a known good state to return to.
== concepts
- **config.xml** — The configuration file, at `/conf/config.xml`.
- **Diagnostics > Backup & Restore** — Downloads or uploads the whole configuration or one area of it.
- **Encryption option** — Protects the downloaded file with a password.
- **Configuration history** — Earlier revisions kept on the device, with differences viewable.
- **AutoConfigBackup** — Netgate's service that stores encrypted copies after changes, under Services.
== example
A backup is downloaded before a change and the on-box history is inspected.

```bash
# Diagnostics > Backup & Restore > Backup area: All, check Encrypt, Download configuration as XML
# ls /conf/backup | tail -2
config-1766998801.xml
config-1767002400.xml
# grep -m1 '<version>' /conf/config.xml
	<version>23.3</version>
```

Each history file is named with its Unix time, and the version line is the configuration format, which matters when restoring to older software.
== fail
**1. After restoring on new hardware, interfaces are missing or wrong.**

The device names differ, for example `igb0` in the file and `ix0` on the new box. Use the interface mismatch prompt to reassign them, or edit the names before restoring.

**2. A bad change locks out the web interface.**

A rule or interface change removed your access. Use console option 15 to restore a recent configuration, then reboot if the services do not reload.

**3. An encrypted backup cannot be restored.**

The password was not recorded with the backup process. Store it in a password manager, and test restoring a copy on a virtual machine so the problem is found before an outage.
== real
Administrators take a copy before every change and after every upgrade and keep them off the firewall with restricted access. A periodic restore into a lab VM proves the file is usable.
== quiz
? Which file holds the configuration?
+ /conf/config.xml
- /etc/passwd
- /var/log/filter.log
= Nearly all settings are stored there.
? Why encrypt downloaded backups?
+ They contain keys, certificates and password hashes
- To make the restore faster
- XML cannot be uploaded otherwise
= Anyone with the file learns how to attack or clone the firewall.
? Which console option helps after locking yourself out?
+ Restore recent configuration
- Ping host
- Reboot the switch
= It reverts to an earlier saved revision.

@@ 10 Enterprise edge design
== why
An enterprise edge combines redundancy, segmentation, secure remote access and visibility. Each choice should answer a failure: what happens if a firewall, ISP link, switch or person's mistake takes something out. A design that cannot be tested or rebuilt is not finished. Start from the services that must stay available and the zones that must never talk directly to each other.

```mermaid
flowchart LR
  a["ISP A"] --> sw["WAN switches"]
  b["ISP B"] --> sw
  sw --> f["pfSense HA pair"] --> core["core: users, servers, DMZ"]
```
== concepts
- **Multi-WAN tiers** — A gateway group prefers one link and fails over, or balances equal tiers.
- **DMZ** — A separate segment for published services with no free path to internal networks.
- **Management plane** — Web and SSH access allowed only from a management network or VPN.
- **Egress filtering** — Limiting what internal hosts may send out.
- **Change control** — Reviewed changes with a backup and rollback plan.
== example
A two-ISP failover group is built and used by the LAN rule.

```text
System > Routing > Gateway Groups > Add
  Name: WAN_FAILOVER   WANA: Tier 1   WANB: Tier 2   Trigger: Member down
System > Routing > Gateways > Default gateway IPv4: WAN_FAILOVER
Firewall > Rules > LAN > pass rule > Advanced > Gateway: WAN_FAILOVER
Status > Gateways
  WANA  Online   loss 0.0%
  WANB  Online   loss 0.0%
```

Unplugging ISP A in a maintenance window should show WANA offline and new connections leaving through WANB.
== fail
**1. After a failover, inter-VLAN traffic stops working.**

The policy-routing rule sends everything, including internal destinations, to the gateway group. Add a rule above it that passes internal networks with the default gateway.

**2. Inbound services are unreachable when the primary ISP fails.**

Port forwards and DNS point only at ISP A's address. Add forwards on WAN B and use DNS failover or a provider-independent design.

**3. A compromised DMZ server reaches internal hosts.**

The DMZ tab has a broad pass to any. Block internal networks first and allow only the specific ports the service needs.
== real
Edge designs are documented with addressing, rule intent and failure tests. Teams run those tests on a schedule and after upgrades, and review rules with the owners of each service.
== quiz
? What does Tier 2 mean in a gateway group?
+ Used when the Tier 1 gateway is unavailable
- Always used first
- Used only for IPv6
= Lower tier numbers have priority.
? Why add an internal pass rule above a policy-routing rule?
+ So local traffic follows the routing table and is not sent to the WAN
- To disable state tracking
- To enable CARP
= A rule with a gateway overrides normal routing.
? What should a DMZ server be allowed to reach inside?
+ Only the specific services it needs
- Everything
- The firewall's admin page
= Containment is the purpose of the segment.

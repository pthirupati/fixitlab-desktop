"""Lab text for the network / optical / provisioning data-centre labs (family `net`).

The task list shown to the learner always comes from apps/vmware_sim/datacenter_labs_net.py; this file only holds
the narrative around it. Run `backend/.venv/bin/python scripts/datacenter_lab_authoring.py <slug> ...` to write
scenarios/datacenter/<slug>/{scenario.yaml,check.sh}.
"""

NET_ENV = ("FixitLab's DCIM floor console: the MDF network room with core-sw-01, agg-sw-01, tor-sw-01 and ib-sw-01, a Switch CLI "
           "and traffic tools (ping, traceroute, iperf) sourced from the NOC, the optical plant (fibre entrance, meet-me "
           "room, cable room), the MAAS panel in the burn-in and staging rooms, and each server's storage tab. In these labs "
           "db-prod-01 is single-homed behind the ToR and gpu-node-01 behind the IB leaf.")

NET_LIMITS = ["A training model of switch ports, fibre trunks and network protocols, not packet-level networking: reachability "
              "is computed from link, VLAN, trunk and protocol state, ping/traceroute/iperf are sourced from the NOC and "
              "return modelled results, and it was never compared with a real fabric."]

SPECS = {
    "dc-net-tor-uplink-down": {
        "title": "db-prod-01 Unreachable: The R09 ToR Lost Its Uplink",
        "difficulty": "easy", "minutes": 15, "xp": 130, "priority": "High",
        "environment": NET_ENV,
        "summary": "Trace why db-prod-01 does not answer, bring the ToR uplink back from the switch CLI without touching other links, and prove the server is reachable.",
        "symptom": "db-prod-01 (10.20.2.10) no longer answers pings from the NOC and the database team is paging. The server is powered "
                   "and its own port looks fine. It reaches the network through the tor-sw-01 top-of-rack switch, and nobody has "
                   "touched the server.",
        "objectives": [
            "Run a traceroute to db-prod-01 and note the last hop that answers",
            "Read the interface table of the ToR switch and find the port that is down",
            "Bring that port up from the switch CLI",
            "Prove db-prod-01 answers from the NOC and that no other link was disturbed",
        ],
        "hints": [
            (0, "A traceroute shows how far a packet gets. The hop after the last one that answers is where to look."),
            (10, "The path to db-prod-01 crosses the core switch and then the ToR. Compare the hop that stops answering with the switch whose uplink carries it."),
            (25, "In the Switch CLI choose tor-sw-01 and run show interfaces. One port facing the core shows down while the server-facing port is up."),
            (40, "Enter the interface context with interface Ethernet1, then no shutdown. A bare shutdown or no shutdown acts on the interface you selected."),
            (60, "Run show interfaces again to confirm the uplink is up, then ping db-prod-01 from the traffic tools. Do not bounce other ports to test."),
        ],
        "solution": "Traceroute to 10.20.2.10 stops after core-sw-01; show interfaces on tor-sw-01 shows port 1 down; interface Ethernet1 then no shutdown; ping 10.20.2.10 answers.",
        "fail": "db-prod-01 is still unreachable from the NOC, the diagnosis was not recorded, or another link was changed.",
        "tags": ["fix", "hands-on", "datacenter", "network", "physical"],
        "learn": ["Using traceroute to localise a break in a switched path", "Reading a switch interface table for admin or link-down ports",
                  "Re-enabling an interface from the CLI without disturbing neighbours", "Proving a repair with an end-to-end reachability test"],
        "limits": NET_LIMITS + ["tor-sw-01 stands in for the rack ToR and db-prod-01 is single-homed behind it in this lab."],
    },
    "dc-net-fibre-trunk-cut": {
        "title": "gpu-node-01 Offline: The MPO Trunk to the IB Leaf Is Cut",
        "difficulty": "medium", "minutes": 20, "xp": 170, "priority": "High",
        "environment": NET_ENV,
        "summary": "Locate a fibre break with an OTDR, repair the MPO trunk, recover the dropped uplink and prove light and connectivity to gpu-node-01.",
        "symptom": "gpu-node-01 (10.30.3.8) vanished from the network right after cable-tray work in R10. The GPU server is healthy and the IB "
                   "leaf ib-sw-01 is powered, but its uplink to the aggregation layer rides the MDF-PP-1 to R10-IB MPO trunk and "
                   "the port shows down.",
        "objectives": [
            "Trace the path to gpu-node-01 and see where it stops",
            "Locate the break with an OTDR trace on the correct MPO trunk",
            "Repair the trunk and confirm the loss is back inside the budget",
            "Bounce the uplink that dropped on loss of light",
            "Prove the span is clean and gpu-node-01 answers, leaving other trunks alone",
        ],
        "hints": [
            (0, "The traceroute stops just before the IB leaf. A leaf that is powered but silent often lost its uplink, not its power."),
            (10, "The optical plant lists every MPO trunk with its endpoints. Pick the one that runs from the MDF patch panel to R10-IB."),
            (25, "Press OTDR trace on that trunk. A cut returns a reflective break and a distance from the MDF end; a good span returns a loss figure."),
            (40, "Repairing the splice restores the light, but a port that dropped on loss of light stays down until you re-enable it on the leaf: interface Ethernet2, then no shutdown."),
            (60, "Run the OTDR once more; it should read clean (under 1.5 dB). Then ping gpu-node-01. Do not cut or repair other trunks to compare."),
        ],
        "solution": "Traceroute to 10.30.3.8 stops before ib-sw-01; OTDR on TRK-MPO-03 shows the break; Repair / splice; on ib-sw-01 interface Ethernet2 then no shutdown; OTDR reads clean; ping 10.30.3.8 answers.",
        "fail": "gpu-node-01 is still unreachable, the trunk is not repaired, the uplink was not re-enabled, or another trunk or port was disturbed.",
        "tags": ["fix", "hands-on", "datacenter", "network", "optical", "physical"],
        "learn": ["Localising a fibre break with an OTDR trace", "How a fibre-backed uplink depends on trunk light and loss budget",
                  "Why a flapped port may need an explicit bounce after the physical repair", "Verifying an optical repair before declaring success"],
        "limits": NET_LIMITS + ["Only a cut trunk is modelled; dirty connectors and polarity errors are not, and OTDR distances derive from trunk length."],
    },
    "dc-net-vlan-isolation": {
        "title": "Two Servers Isolated by Wrong Access VLANs",
        "difficulty": "medium", "minutes": 20, "xp": 160, "priority": "High",
        "environment": NET_ENV,
        "summary": "Find two mis-assigned access ports on two different switches, correct their VLANs from the CLI and prove both servers answer.",
        "symptom": "After a change window web-prod-01 (10.10.1.12) and db-prod-01 (10.20.2.10) are both unreachable from the NOC, although "
                   "every link light is on and both servers are powered. The web subnet is VLAN 10 and the database subnet is VLAN 20.",
        "objectives": [
            "Compare each server port's VLAN with its subnet on core-sw-01 and tor-sw-01",
            "Correct web-prod-01's access port",
            "Correct db-prod-01's access port on the other switch",
            "Prove both servers answer without touching any other port",
        ],
        "hints": [
            (0, "Link up does not mean the server is on the right network. Look at the VLAN column, not the status column."),
            (10, "The web server is cabled to core-sw-01 and the database server to tor-sw-01. Each switch has its own CLI session."),
            (25, "Run show interfaces on both. One port carries a VLAN that is not on any subnet, the other carries the web VLAN."),
            (40, "Enter the interface with interface EthernetN and then run switchport access vlan <id>. Without selecting an interface the command is refused."),
            (60, "The Restore VLAN button only fills in ports that have no VLAN at all, so it will not help here. Fix the two ports by hand, then ping both servers."),
        ],
        "solution": "core-sw-01: interface Ethernet1, switchport access vlan 10; tor-sw-01: interface Ethernet2, switchport access vlan 20; ping both servers.",
        "fail": "One or both servers are still on the wrong VLAN, the diagnosis was not recorded, or an unrelated port was changed.",
        "tags": ["fix", "hands-on", "datacenter", "network", "vlan", "physical"],
        "learn": ["Reading access-port VLAN assignments across multiple switches", "Correcting an access VLAN from the switch CLI interface context",
                  "Why link-up is not the same as reachable", "Changing only the faulted ports during a repair"],
        "limits": NET_LIMITS + ["A port's VLAN must equal its subnet's VLAN; trunking, native VLANs and spanning tree are not modelled."],
    },
    "dc-net-bgp-transit-down": {
        "title": "DR Site Unreachable: BGP Transit Peering Is Down",
        "difficulty": "hard", "minutes": 25, "xp": 220, "priority": "Critical",
        "environment": NET_ENV,
        "summary": "Diagnose a transit BGP session that is down for more than one reason, repair every cause and prove the DR site answers.",
        "symptom": "Replication to the DR site (10.99.0.10) has stopped. The only path is the BGP session on agg-sw-01 towards the internet edge. "
                   "The aggregation switch itself is healthy and the rest of the data centre can still talk to it.",
        "objectives": [
            "Trace the path to the DR site and see where it stops",
            "Read the BGP summary and the interface table of agg-sw-01",
            "Bring the transit uplink back up from the CLI",
            "Re-establish the BGP session once its link is back",
            "Prove the DR site answers and leave unrelated links and protocols alone",
        ],
        "hints": [
            (0, "A BGP session needs a working link underneath it. Check the transport before blaming the protocol."),
            (10, "On agg-sw-01 run show ip bgp summary and show interfaces. Both outputs are recorded as your diagnosis."),
            (25, "The summary shows the peer Idle, and the interface table shows the transit port down: two separate problems."),
            (40, "Re-enable the uplink with interface Ethernet2 and no shutdown. Restoring the session before the link is up leaves the route unusable."),
            (60, "Use Restore BGP once the link is up, check the summary no longer shows Idle, then ping the DR site. Restoring protocols on other switches is not part of this fix."),
        ],
        "solution": "traceroute 10.99.0.10 stops at agg-sw-01; show ip bgp summary shows Idle and show interfaces shows port 2 down; interface Ethernet2, no shutdown; Restore BGP; ping 10.99.0.10 answers.",
        "fail": "The DR site is still unreachable, the link or BGP session is not restored, the diagnosis was not recorded, or an unrelated link or protocol was changed.",
        "tags": ["fix", "hands-on", "datacenter", "network", "bgp", "physical"],
        "learn": ["Separating a transport fault from a protocol fault under a BGP session", "Reading BGP neighbour state and interface state together",
                  "Restoring peering in the right order", "Proving external reachability end to end"],
        "limits": NET_LIMITS + ["Restore BGP is a one-step training-model control, so the lab also grades the underlying link and your recorded diagnosis; transit is modelled through agg-sw-01 only."],
    },
    "dc-net-pxe-bare-metal-provision": {
        "title": "New Bare-Metal Server Will Not PXE-Boot",
        "difficulty": "medium", "minutes": 20, "xp": 160, "priority": "Medium",
        "environment": NET_ENV,
        "summary": "Reproduce a PXE failure, restore the MAAS boot services, then commission and deploy a new bare-metal node without touching other machines.",
        "symptom": "edge-cache-01 (R06-U08) was racked as a new bare-metal node and must be provisioned with Ubuntu 22.04 through MAAS. "
                   "It is powered off and listed as New, and every PXE attempt ends without an address.",
        "objectives": [
            "Reproduce the PXE failure from the MAAS panel and read the error",
            "Restore the MAAS DHCP and TFTP boot services",
            "PXE-boot edge-cache-01 successfully",
            "Enlist and commission the node",
            "Deploy ubuntu/22.04 and end with the node powered on, leaving other machines untouched",
        ],
        "hints": [
            (0, "A PXE client needs an address and a boot file before anything else. See what the failing attempt says."),
            (10, "The MAAS panel in the burn-in and staging rooms shows the region's DHCP and TFTP state. One of them reads off."),
            (25, "Fix the boot services first, then try PXE again: a retry before the fix just fails the same way and proves nothing."),
            (40, "A node that has PXE-booted can be enlisted and commissioned. Commissioning moves it to Ready; deployment needs Ready."),
            (60, "Deploy edge-cache-01 with ubuntu/22.04. Do not release or redeploy the other machines in the table to compare."),
        ],
        "solution": "PXE on edge-cache-01 fails (DHCP down); Fix DHCP/TFTP; PXE again succeeds; Enlist then Commission; Deploy ubuntu/22.04.",
        "fail": "DHCP/TFTP is still down, the node has not PXE-booted, commissioned or deployed with ubuntu/22.04, or another machine was changed.",
        "tags": ["fix", "hands-on", "datacenter", "provisioning", "maas", "physical"],
        "learn": ["The DHCP then TFTP dependency of a PXE boot", "Reproducing a provisioning failure before fixing it",
                  "The MAAS lifecycle: new, commissioned, ready, deployed", "Provisioning one node without disturbing the rest of the pool"],
        "limits": ["A training model of MAAS and PXE, not a real boot: DHCP and TFTP are flags on the MAAS region, commissioning and deployment complete instantly, and it was never compared with a real MAAS."],
    },
    "dc-net-storage-path-down": {
        "title": "storage-01 Unreachable: Switch Port Down and LUN Unmapped",
        "difficulty": "hard", "minutes": 25, "xp": 210, "priority": "Critical",
        "environment": NET_ENV,
        "summary": "Repair both the network and the SAN half of a storage-path outage and prove the path carries traffic.",
        "symptom": "The backup and VM datastores on storage-01 (10.20.4.6) went offline. Its access port on core-sw-01 stopped forwarding and, "
                   "after a controller swap, the SAN LUN20 is no longer presented to the server.",
        "objectives": [
            "Trace the path to storage-01 and see where it stops",
            "Find storage-01's port in the core switch interface table",
            "Bring the port back up from the CLI",
            "Present LUN20 to storage-01 again from its storage tab",
            "Prove the path carries traffic with iperf, leaving NAS exports and other LUNs unchanged",
        ],
        "hints": [
            (0, "A storage outage has two layers: the network path to the array and what the array presents. Check the path first."),
            (10, "Storage-01 hangs off one numbered port of core-sw-01. show interfaces lists every port with its status."),
            (25, "Re-enable the port with interface EthernetN and no shutdown, then check that the traceroute now reaches the server."),
            (40, "Reachability does not restore the data path: open storage-01's storage tab and look at the SAN LUN list for one that is not mapped."),
            (60, "Map only LUN20. Then run iperf from web-prod-01 to storage-01 in the traffic tools; changing the NAS exports or the storage mode is not part of the fix."),
        ],
        "solution": "traceroute 10.20.4.6 stops at core-sw-01; show interfaces shows port 5 down; interface Ethernet5, no shutdown; Map LUN20 on storage-01; iperf web-prod-01 to storage-01 reads a good throughput.",
        "fail": "storage-01 is still unreachable, LUN20 is unmapped, the diagnosis was not recorded, or other storage configuration was changed.",
        "tags": ["fix", "hands-on", "datacenter", "network", "storage", "physical"],
        "learn": ["Separating the network path from the storage presentation layer", "Reading a switch interface table to find a downed storage port",
                  "Re-presenting a LUN after a controller replacement", "Proving a storage path with a throughput test"],
        "limits": NET_LIMITS + ["The SAN is a LUN-mapping flag and the NAS an export list; FC zoning, multipath and sessions are not modelled, and iperf throughput is a fixed modelled figure."],
    },
}

"""Networking track: depth beyond the two interactive lessons' own walkthroughs."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-networking-vlan-trunks": Entry(
        explain="""The lesson fixes three faults that produce similar complaints. Production adds more ways for a VLAN to die on a trunk, and it helps to treat delivery of one VLAN as a chain: it must **exist** on each switch, be **allowed** on each trunk, be **forwarding** in spanning tree, and be **tagged the same way** at both ends. `show interfaces trunk` answers these as successive lists, and the VLAN should survive from the first list to the last.

#### How the frame changes

An 802.1Q tag is four bytes inserted after the source MAC, holding a 12-bit VLAN ID (usable 1 to 4094). Because of it, links carrying tagged frames need to accept slightly larger frames. The native VLAN is sent without a tag, so a mismatch silently moves traffic from one VLAN into another, which is a security problem as well as an outage. Good practice sets an unused VLAN as native, or tags it, and keeps user and management traffic off VLAN 1.

#### How trunks form

Many Catalyst ports run Dynamic Trunking Protocol and will negotiate. Two ports in `dynamic auto` never form a trunk, and a port left negotiating lets a connected device try to become one. Set `switchport mode trunk` with `switchport nonegotiate` on links between switches, and `switchport mode access` on host ports. VTP can propagate or delete VLANs across a domain, so many sites run it in transparent or off mode and manage VLANs by automation.""",
        diagram="""one VLAN's journey, each gate can stop it

 exists on switch A -> allowed on A's trunk -> STP forwarding
                                                   |
                                                802.1Q tag
                                                   v
 exists on switch B <- allowed on B's trunk <- received on B
                                                   |
                                        SVI or router subinterface (same tag)""",
        example="""A second scenario, on a site running MST: a new switch `ACC3` is added with two uplinks and VLAN 40 (printers) fails only there. One uplink allows VLAN 40 at both ends and the VLAN exists, so the lesson's two checks pass on that link.

Illustrative output (not captured from a live system):

```bash
$ show interfaces trunk
Port        Vlans in spanning tree forwarding state and not pruned
Gi0/1       10,20,99
$ show spanning-tree vlan 40
Interface           Role Sts Cost      Prio.Nbr Type
------------------- ---- --- --------- -------- --------------------------------
Gi0/1               Altn BLK 4         128.1    P2p
```

VLAN 40 is blocked on the only uplink that carries it. MST computes one topology per instance, not per VLAN, so it blocks a whole link for every VLAN mapped to that instance. It kept the other uplink, whose allowed list omits 40, and that VLAN now has no path. (Per-VLAN spanning tree would not do this, because a link that does not carry a VLAN takes no part in that VLAN's tree.) Redundant trunks under MST must carry the same VLAN set. Either make both allowed lists identical or bundle the two links into one LACP port channel, configured once on the port channel interface.

Always finish with a ping from a host in the VLAN to its gateway, and check the MAC table on the far switch.""",
        commands="""show interfaces trunk                     # follow the VLAN through all the lists to "forwarding"
show interfaces GigabitEthernet0/1 switchport   # administrative and operational mode, native VLAN
show dtp interface GigabitEthernet0/1     # negotiation state
show spanning-tree vlan 40                # blocked or forwarding on each uplink
show mac address-table vlan 40            # where the host's MAC was learned
show vtp status                           # whether VLANs can be changed from elsewhere""",
        machine="networking-vlan-trunks",
        run=("on ACC1 show interfaces trunk",),
        failures=(
            ("Link stays an access port although both ends should trunk", "show interfaces switchport for the operational mode", "Set both ends to switchport mode trunk instead of relying on negotiation"),
            ("VLAN is allowed and exists but is not forwarding", "show spanning-tree for that VLAN on every uplink", "Make redundant trunks carry the same VLANs or bundle them into one port channel"),
            ("Many VLANs vanish after a switch was connected", "show vtp status and the revision number", "Restore the VLANs and set new switches to VTP transparent mode before connecting"),
            ("Hosts in one VLAN receive addresses from another", "Compare the native VLAN at both ends", "Use one unused VLAN as native on both sides of every trunk"),
        ),
        real="""VLAN changes are safest when a single source of truth lists each VLAN ID, name, subnet and owner, and automation applies the VLAN, the trunk allowance and the gateway together. A half-applied change is exactly the situation in this lesson.

Servers complicate trunks: a hypervisor or a Kubernetes node with VLAN interfaces needs a trunk that matches its configuration, usually over LACP, so agree the VLAN list with the server team. Monitoring should flag native VLAN mismatch messages, spanning tree topology changes and trunks whose allowed list differs from the intended one. Put the output of show interfaces trunk from both ends into the change record before and after.""",
        quiz=(
            ("A VLAN is allowed and created on both switches but blocked by spanning tree on the only trunk that carries it. What is the design error?", "Redundant links do not carry the same set of VLANs", ("The VLAN ID is above 100", "The hosts use DHCP", "The native VLAN is unused"), "Spanning tree may block the only link that includes the VLAN."),
            ("What happens between two ports both set to dynamic auto?", "They remain access ports", ("They form a trunk", "Both become err-disabled", "They create an EtherChannel"), "Neither side initiates negotiation."),
            ("Why is an unused VLAN a good native VLAN?", "Untagged frames cannot land in a user or management network", ("It makes tagging unnecessary", "It doubles trunk bandwidth", "It disables spanning tree"), "Stray untagged traffic goes nowhere useful."),
        ),
    ),
    "track-networking-ospf-adjacency": Entry(
        explain="""The lesson covers a hello timer and an area mismatch. The full adjacency process shows where every other fault appears, because the state a neighbour stops in tells you what to check.

**Down to Init**: a hello was received, but it does not yet list us. Stuck here suggests one-way communication, often an ACL or multicast filtering toward 224.0.0.5. **2-Way**: each sees itself in the other's hello. This is the normal resting state between two non-designated routers on a shared segment. **ExStart and Exchange**: the routers elect who leads and describe their databases; an **MTU mismatch** typically sticks here. **Loading**: requesting missing advertisements. **Full**: databases synchronised.

Hellos are checked before any of this: area ID, hello and dead intervals, subnet and mask on broadcast networks, authentication and the stub area flag must agree. Router IDs must be unique; duplicates cause flapping or missing routes.

Interface settings add quieter faults. A `passive-interface` sends no hellos. A **network type** mismatch (broadcast on one end, point-to-point on the other) can reach Full yet install no routes through that link. Point-to-point is a sensible type for router-to-router Ethernet: no DR election and faster setup. For faster failure detection than the dead interval (40 seconds by default on Ethernet), use BFD rather than very aggressive hello timers.""",
        diagram="""Down -> Init -> 2-Way -> ExStart -> Exchange -> Loading -> Full
         |        |         \\_______/                       |
     one-way   normal for    MTU mismatch             routes computed (SPF)
     hellos    DROthers      stalls here

 no neighbour at all: area, timers, subnet, authentication, passive, ACL""",
        example="""A second scenario: after replacing R2's provider handoff, the neighbour to R3 cycles and never reaches Full. Timers and areas match, which the lesson's checks would accept.

Illustrative output (not captured from a live system):

```bash
$ show ip ospf neighbor
Neighbor ID     Pri   State           Dead Time   Address         Interface
3.3.3.3           1   EXSTART/DR      00:00:36    172.16.23.2     GigabitEthernet0/1
$ show ip interface GigabitEthernet0/1 | include MTU
  MTU is 1400 bytes
```

R3 still has 1500. The database description packets advertise the MTU, and the side with the smaller value cannot accept the larger one, so the exchange restarts. Set the same IP MTU on both interfaces, matching what the new handoff really carries. `ip ospf mtu-ignore` would also let the adjacency form, but it hides a real path problem that later loses large data packets, so it is a last resort.

After the fix confirm Full, then check that the routes behind R3 appear on R1, two hops away, and ping with a full-size packet and the don't-fragment bit.""",
        commands="""show ip ospf neighbor                        # the state tells you which stage failed
show ip ospf interface GigabitEthernet0/1    # area, timers, network type, cost, passive, authentication
show ip interface GigabitEthernet0/1 | include MTU
show ip protocols                            # router ID, networks, passive interfaces
show ip ospf database                        # duplicate router IDs show as LSAs changing constantly
show logging | include OSPF                  # ADJCHG messages with reasons and times""",
        machine="networking-ospf-adjacency",
        run=("on R2 show ip ospf neighbor",),
        failures=(
            ("Neighbour stays in EXSTART or EXCHANGE", "Compare interface MTU on both routers", "Configure the same IP MTU on both ends of the link"),
            ("Neighbour is FULL but no routes use the link", "Compare OSPF network type on both interfaces", "Set the same network type, such as point-to-point, on both ends"),
            ("No hellos sent on an interface that should peer", "show ip protocols for passive interfaces", "Remove passive-interface for that router-to-router link"),
            ("%OSPF-4-DUP_RTRID or constantly changing routes", "Read the router ID on each router", "Give every router a unique router ID and restart the OSPF process in a window"),
        ),
        real="""Operations teams watch neighbour state changes through syslog or telemetry and keep a list of expected adjacencies, so a missing one is an alert and not something found when a second link fails. A flapping adjacency is usually physical: check interface errors, optics and provider handoffs before changing timers.

Standard templates prevent most mismatches: fixed router IDs from loopbacks, point-to-point on transit links, passive by default, authentication keys managed with a rotation plan. Link changes by carriers often alter MTU, so test full-size packets as part of acceptance. The same protocol may run on firewalls, data centre switches and Linux routers using FRRouting, so agree these values across teams instead of relying on each vendor's defaults.""",
        quiz=(
            ("A neighbour is stuck in EXSTART. What is the first thing to compare?", "Interface MTU", ("Hostnames", "Interface descriptions", "NTP servers"), "Database description exchange fails on MTU mismatch."),
            ("Why is ip ospf mtu-ignore a poor first fix?", "It hides a path problem that can still drop large packets", ("It disables the hello protocol", "It changes the area number", "It removes all routes"), "The adjacency forms but the MTU stays inconsistent."),
            ("Which state is normal between two DROTHER routers on a LAN?", "2-Way", ("Init", "ExStart", "Loading"), "They form full adjacencies only with the DR and BDR."),
        ),
    ),
}

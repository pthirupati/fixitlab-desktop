"""Networking: routers, switches and hosts with their own consoles."""
from __future__ import annotations

from .base import Lesson, quiz, run, task
from .util import engine_task, no_setup


def _on(device: str, command: str) -> str:
    return rf"on\s+{device}\s+{command}"


_SUBNET_FIX_A = ["on PC-A ip route del default", "on PC-A ip route add default via 10.20.4.1"]
_SUBNET_FIX_B = ["on PC-B ip addr del 10.20.4.60/28 dev eth0", "on PC-B ip addr add 10.20.4.60/24 dev eth0"]

SUBNET = Lesson(
    slug="networking-gateway-and-mask", tech="Networking", title="Two PCs cannot reach the file server", level="beginner", minutes=15,
    summary="Compare two broken PCs with a working one, then fix a wrong default gateway and a wrong subnet mask.",
    simple="A PC sends anything outside its own street to the gateway. The mask says how long the street is.",
    analogy="A wrong gateway is a wrong post office. A wrong mask is a wrong idea of which houses are next door.",
    why="Most 'the network is down' tickets for one machine are its own address settings. Comparing with a working peer finds them fast.",
    words=(("subnet mask", "which part of the address names the network"), ("default gateway", "the router used for other networks"),
           ("on-link", "reachable directly, without a router")),
    diagram="flowchart LR\n  a[\"PC-A\"] --- sw[\"switch\"]\n  b[\"PC-B\"] --- sw\n  c[\"PC-C works\"] --- sw\n  sw --- r[\"router 10.20.4.1\"]\n  r --- f[\"file server 10.30.0.10\"]",
    parts=(("address and mask", "place the PC on a network", "it cannot talk to anyone"),
           ("default route", "sends other traffic to the router", "only the local network works"),
           ("router", "joins the two networks", "nothing crosses between them")),
    failures=(("Local works, remote does not", "on PC-A ip route", "set the default route to the router"),
              ("Some local hosts fail", "on PC-B ip addr", "use the same prefix length as the rest of the network"),
              ("Tempted to add a static route to one server", "compare with PC-C", "fix the gateway or mask instead")),
    real_world="Compare the broken machine with a working one on the same network before changing anything on the router. "
               "In this lesson, type `on DEVICE COMMAND` to use a device's console.",
    setup=no_setup, consoles=(("netlab", "net-subnet-mask-gateway"),),
    steps=(
        run("compare", "Compare with the working PC", "Read the routes of a broken PC and of the working one.",
            ["on PC-C ip route", "on PC-A ip route", "on PC-B ip addr"],
            [_on("PC-C", "ip route"), _on("PC-A", "ip route"), _on("PC-B", "ip addr")],
            how="Look at the gateway address on PC-A and the number after the slash on PC-B."),
        task("gateway", "Fix PC-A's gateway", "Point PC-A's default route at the router.", engine_task("netlab", "pca"),
             _SUBNET_FIX_A, ["PC-C shows which gateway is right.", "Delete the old default route before adding the new one."]),
        task("mask", "Fix PC-B's mask", "Give PC-B the same prefix length as the sales network.", engine_task("netlab", "pcb"),
             _SUBNET_FIX_B, ["The sales network is 10.20.4.0/24.", "Remove the /28 address and add it again as /24."]),
        task("verify", "Close the ticket properly", "Both PCs must use the real mask and gateway and open the file share.",
             engine_task("netlab", "clean"), ["on PC-A ping -c 2 10.30.0.10", "on PC-B ping -c 2 10.30.0.10"],
             ["Ping from both PCs.", "If a check still fails, compare each PC with PC-C again."]),
        quiz("quiz", "Check your understanding", "A host is 10.20.4.60/28. Is 10.20.4.200 on its own network?",
             ["Yes", "No, a /28 holds only 16 addresses", "Only with DNS", "Only for ping"], 1,
             "10.20.4.60/28 covers .48 to .63, so .200 is treated as remote."),
    ),
)

_NAT_ROLES = ["on R1 configure terminal", "on R1 interface gi0/0", "on R1 ip nat inside", "on R1 interface gi0/2",
              "on R1 ip nat outside", "on R1 exit"]
_NAT_RULE = ["on R1 no access-list 1", "on R1 access-list 1 permit 192.168.10.0 0.0.0.255",
             "on R1 ip nat inside source list 1 interface gi0/2 overload", "on R1 end"]

NAT = Lesson(
    slug="networking-nat-overload", tech="Networking", title="Staff have no internet: fix NAT on the router", level="production",
    minutes=20,
    summary="Find swapped NAT roles, a wrong access list and a missing overload, without giving guests internet access.",
    simple="Private addresses cannot travel the internet, so the router swaps them for its one public address.",
    analogy="A company mailroom that puts the office address on every outgoing letter and remembers who sent it.",
    why="NAT mistakes cut off a whole site, and a careless fix can open access that policy forbids.",
    words=(("NAT", "rewriting addresses at the router"), ("PAT / overload", "many inside hosts share one public address"),
           ("access list", "chooses which addresses are translated"), ("inside / outside", "private side and public side")),
    diagram="flowchart LR\n  pc[\"staff PC\"] -->|inside| r1[\"R1 NAT\"]\n  g[\"guest PC, blocked\"] --> r1\n  r1 -->|outside 203.0.113.2| isp[\"ISP\"] --> i[\"8.8.8.8\"]",
    parts=(("inside and outside marks", "tell the router which direction to translate", "nothing is translated"),
           ("access list", "selects the staff network only", "staff stay offline or guests get out"),
           ("overload", "shares one address between hosts", "only one host works at a time")),
    failures=(("No translations appear", "on R1 show ip interface brief and the config", "set inside and outside on the right ports"),
              ("Translation matches nothing", "on R1 show access-lists", "permit the staff network with a wildcard mask"),
              ("Guests reach the internet", "check what the list permits", "narrow it to the staff network")),
    real_world="Save the configuration only after testing, and test the hosts that must stay blocked as well as the ones that must work.",
    setup=no_setup, consoles=(("netlab", "net-nat-pat-missing"),),
    steps=(
        run("look", "Read the router", "List the interfaces, the access list and the NAT counters.",
            ["on R1 show ip interface brief", "on R1 show access-lists", "on R1 show ip nat statistics"],
            [_on("R1", "show ip interface brief"), _on("R1", "show access-lists"), _on("R1", "show ip nat statistics")],
            how="Note which port faces the staff and which faces the provider."),
        task("roles", "Set inside and outside", "Mark the staff port inside and the provider port outside.",
             engine_task("netlab", "roles"), _NAT_ROLES, ["Inside is the private side.", "gi0/0 faces the staff, gi0/2 the provider."]),
        task("rule", "Translate the staff network", "Permit only the staff network and share the public address.",
             engine_task("netlab", "rule"), _NAT_RULE, ["The staff network is 192.168.10.0/24.", "The NAT statement needs overload."]),
        task("verify", "Test from the staff PC", "The staff PC must reach the internet through the router.",
             engine_task("netlab", "e2e"), ["on PC1 ping -c 2 8.8.8.8", "on R1 show ip nat translations"],
             ["Ping 8.8.8.8 from PC1.", "Then read the translation table on R1."]),
        quiz("quiz", "Check your understanding", "What does overload add to a NAT statement?",
             ["More bandwidth", "Many inside hosts can share one public address by using different ports", "Encryption", "A second route"], 1,
             "Port numbers keep the sessions of different hosts apart."),
    ),
)

LESSONS = (SUBNET, NAT)

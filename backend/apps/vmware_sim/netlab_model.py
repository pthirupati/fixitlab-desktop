"""Deterministic network model for the networking labs (`netlab`).

State is a plain JSON-serialisable dict (devices, interfaces, cables). `Net(state)` derives everything a learner can
observe from that state and nothing else:

  * layer 2: access/trunk ports, allowed-VLAN lists, native VLANs (a native mismatch merges two VLANs, as on real gear),
    err-disabled ports, spanning tree (root election, blocked ports, BPDU filter/guard) and forwarding loops (a loop
    that spanning tree does not break is a broadcast storm: every segment of that VLAN stops forwarding);
  * layer 3: connected / static (with administrative distance) / OSPF / eBGP routes, longest-prefix match, ARP resolved
    by who really owns the next hop on the segment;
  * packets: ping, traceroute and TCP are walked hop by hop through routing, ACLs (first match wins, implicit deny),
    PAT, stateful firewalls, interface and path MTU (with PMTUD working only if the ICMP error can travel back),
    duplex mismatch and link speed;
  * services: DHCP (broadcast or relayed through `ip helper-address`) and DNS (resolver order, search domains).

OSPF adjacency checks follow the real order (passive, subnet, area, hello/dead timers, authentication, MTU) and BGP
sessions need a TCP path, matching AS numbers both ways, the same MD5 password and a neighbour statement that matches
the update source. Nothing here shells out or touches a network.
"""

from __future__ import annotations

import hashlib
import heapq
import ipaddress
import re
from typing import Iterable

from .netlab_ext import ExtMixin

MAX_HOPS = 40
STEP_COST = {1000: 4, 100: 19, 10: 100, 10000: 2}


# ---------------------------------------------------------------------------
# addressing helpers
# ---------------------------------------------------------------------------

def _classful_len(prefix) -> int:
    first = int(prefix.network_address) >> 24
    return 8 if first < 128 else 16 if first < 192 else 24

def ip_ok(text: str) -> bool:
    try:
        ipaddress.IPv4Address(str(text))
        return True
    except ValueError:
        return False


def net_of(ip: str, plen: int) -> ipaddress.IPv4Network:
    return ipaddress.IPv4Network(f"{ip}/{plen}", strict=False)


def mask_to_plen(mask: str) -> int | None:
    try:
        return ipaddress.IPv4Network(f"0.0.0.0/{mask}").prefixlen
    except ValueError:
        return None


def wildcard_to_plen(wild: str) -> int | None:
    try:
        inv = ".".join(str(255 - int(o)) for o in str(wild).split("."))
        plen = ipaddress.IPv4Network(f"0.0.0.0/{inv}").prefixlen
        return plen
    except (ValueError, TypeError):
        return None


def plen_to_mask(plen: int) -> str:
    return str(ipaddress.IPv4Network(f"0.0.0.0/{plen}").netmask)


def plen_to_wild(plen: int) -> str:
    return str(ipaddress.IPv4Network(f"0.0.0.0/{plen}").hostmask)


def ip_in(ip: str, prefix: str) -> bool:
    try:
        return ipaddress.IPv4Address(ip) in ipaddress.IPv4Network(prefix, strict=False)
    except ValueError:
        return False


def mac_for(name: str, salt: str = "") -> str:
    h = hashlib.blake2b(f"{name}/{salt}".encode(), digest_size=3).digest()
    return "00:1a:2b:%02x:%02x:%02x" % tuple(h)


# ---------------------------------------------------------------------------
# interface names
# ---------------------------------------------------------------------------

_IF_FULL = {"Gi": "GigabitEthernet", "Fa": "FastEthernet", "Te": "TenGigabitEthernet", "Lo": "Loopback", "Vl": "Vlan",
            "Po": "Port-channel", "Eth": "Ethernet", "Tu": "Tunnel"}
_IF_ALIASES = [("tengigabitethernet", "Te"), ("tengigabit", "Te"), ("te", "Te"), ("gigabitethernet", "Gi"), ("gigabit", "Gi"),
               ("gig", "Gi"), ("gi", "Gi"), ("fastethernet", "Fa"), ("fast", "Fa"), ("fa", "Fa"), ("ethernet", "Eth"),
               ("eth", "Eth"), ("loopback", "Lo"), ("lo", "Lo"), ("vlan", "Vl"), ("vl", "Vl"), ("port-channel", "Po"),
               ("po", "Po"), ("tunnel", "Tu"), ("tu", "Tu")]


def canon_if(text: str) -> str | None:
    """'gi0/0', 'GigabitEthernet0/0.10', 'vlan 10', 'lo0' -> 'Gi0/0', 'Gi0/0.10', 'Vl10', 'Lo0'. None if not an interface name."""
    t = str(text).strip().lower().replace(" ", "")
    m = re.match(r"^([a-z\-]+)([0-9][0-9/]*(?:\.[0-9]+)?)$", t)
    if not m:
        return None
    word, num = m.groups()
    for alias, short in _IF_ALIASES:
        if word == alias:
            return f"{short}{num}"
    return None


def full_if(name: str) -> str:
    m = re.match(r"^([A-Za-z]+)(.*)$", name)
    if not m:
        return name
    return _IF_FULL.get(m.group(1), m.group(1)) + m.group(2)


def short_if(name: str) -> str:
    return name if name.startswith("eth") else name


# ---------------------------------------------------------------------------
# state builders (used by lab setups)
# ---------------------------------------------------------------------------

def new_state() -> dict:
    return {"devices": {}, "links": [], "cli": {}, "leases": {}, "notes": [], "seq": 0}


def new_iface(name: str, *, ip: str | None = None, plen: int = 24, up: bool = True, mode: str = "routed", vlan: int = 1,
              cap: int = 1000, **kw) -> dict:
    d = {"name": name, "ip": ip, "plen": plen, "admin_up": up, "mode": mode, "vlan": vlan, "native": 1, "allowed": "all",
         "mtu": 1500, "duplex": "auto", "speed": "auto", "cap": cap, "acl_in": None, "acl_out": None, "nat": None,
         "helper": [], "mss": None, "portfast": False, "bpduguard": False, "bpdufilter": False, "errdisabled": False,
         "desc": "", "encap": None, "encap_native": False, "ospf": {}, "dhcp": False, "stp_cost": None,
         "crc": 0, "collisions": 0, "channel": None, "chmode": None, "psec": None, "standby": None, "tunnel": None, "snoop_trust": False}
    d.update(kw)
    return d


def _base_device(name: str, kind: str, os_: str) -> dict:
    return {"name": name, "kind": kind, "os": os_, "hostname": name, "ifaces": {}, "order": [], "routes": [], "vlans": {"1": "default"},
            "acls": {}, "nat": {}, "ospf": None, "bgp": None, "stp": {"mode": "rapid-pvst", "prio": {}, "off": []},
            "stateful": False, "locked": False, "services": [], "resolv": {"nameservers": [], "search": []},
            "dns_records": {}, "dhcp_pools": [], "role": "", "mac": mac_for(name), "lease": None, "unsaved": False,
            "vtp": None, "snooping": None, "ip_routing": True, "mgmt": None, "ntp": None, "syslog": [], "prefix_lists": {}, "route_maps": {}}


def add_iface(dev: dict, name: str, **kw) -> dict:
    ifc = new_iface(name, **kw)
    dev["ifaces"][name] = ifc
    dev["order"].append(name)
    return ifc


def add_router(state: dict, name: str, ifaces: dict[str, tuple | None] | None = None, *, stateful: bool = False, locked: bool = False,
               role: str = "", cap: int = 1000, **kw) -> dict:
    dev = _base_device(name, "router", "ios")
    dev.update(stateful=stateful, locked=locked, role=role)
    for ifname, spec in (ifaces or {}).items():
        if spec:
            add_iface(dev, ifname, ip=spec[0], plen=spec[1], up=True, **{"cap": cap, **(spec[2] if len(spec) > 2 else {})})
        else:
            add_iface(dev, ifname, up=False, cap=cap)
    dev.update(kw)
    state["devices"][name] = dev
    return dev


def add_switch(state: dict, name: str, ports: Iterable[str], vlans: dict[int, str] | None = None, *, locked: bool = False,
               cap: int = 1000) -> dict:
    dev = _base_device(name, "switch", "ios")
    dev["locked"] = locked
    for p in ports:
        add_iface(dev, p, mode="access", vlan=1, cap=cap)
    for v, n in (vlans or {}).items():
        dev["vlans"][str(v)] = n
    state["devices"][name] = dev
    return dev


def add_host(state: dict, name: str, ip: str | None = None, plen: int = 24, gw: str | None = None, *, nameservers=None, search=None,
             kind: str = "host", services: list | None = None, locked: bool = False, dhcp: bool = False, mtu: int = 1500,
             role: str = "", iface: str = "eth0", **kw) -> dict:
    dev = _base_device(name, kind, "linux")
    dev["locked"] = locked
    dev["role"] = role
    add_iface(dev, iface, ip=ip, plen=plen, up=True, mtu=mtu, dhcp=dhcp)
    if gw:
        dev["routes"].append({"prefix": "0.0.0.0/0", "via": gw, "dev": None, "ad": 0, "metric": 100})
    dev["resolv"] = {"nameservers": list(nameservers or []), "search": list(search or [])}
    dev["services"] = list(services or [])
    dev.update(kw)
    state["devices"][name] = dev
    return dev


def link(state: dict, a: str, ia: str, b: str, ib: str) -> None:
    state["links"].append({"a": [a, ia], "b": [b, ib]})


def static_route(dev: dict, prefix: str, via: str | None = None, dev_if: str | None = None, ad: int = 1, metric: int = 0) -> None:
    dev["routes"].append({"prefix": str(ipaddress.IPv4Network(prefix, strict=False)), "via": via, "dev": dev_if, "ad": ad, "metric": metric})


def acl_entry(action: str, proto: str = "ip", src: str = "any", dst: str = "any", dport: int | None = None, sport: int | None = None,
              icmp_type: str | None = None, seq: int | None = None, established: bool = False) -> dict:
    return {"seq": seq, "action": action, "proto": proto, "src": src, "dst": dst, "dport": dport, "sport": sport,
            "icmp_type": icmp_type, "established": established}


def set_acl(dev: dict, name: str, entries: list[dict]) -> None:
    out, seq = [], 10
    for e in entries:
        e = dict(e)
        if e.get("seq") is None:
            e["seq"] = seq
        seq = e["seq"] + 10
        out.append(e)
    dev["acls"][name] = out


# ---------------------------------------------------------------------------
# the derived network
# ---------------------------------------------------------------------------

class Net(ExtMixin):
    """Everything observable, derived from `state`. Build one per question; it caches its derivations."""

    def __init__(self, state: dict, tun: dict | None = None) -> None:
        self.s = state
        self._tun = tun
        self.devs: dict = state["devices"]
        self.peer: dict[tuple[str, str], tuple[str, str]] = {}
        self.link_idx: dict[tuple[str, str], int] = {}
        for i, lk in enumerate(state["links"]):
            a, b = tuple(lk["a"]), tuple(lk["b"])
            self.peer[a], self.peer[b] = b, a
            self.link_idx[a] = self.link_idx[b] = i
        self._stp: dict[int, dict] = {}
        self._l2 = None
        self._ospf = None
        self._bgp = None
        self._rib_cache: dict[tuple[str, bool], list] = {}
        self._no_bgp = False
        self._memo: dict = {}

    def _cached(self, key, fn):
        if key not in self._memo:
            self._memo[key] = fn()
        return self._memo[key]

    # -- interfaces ---------------------------------------------------------
    def ifc(self, dev: str, name: str) -> dict:
        return self.devs[dev]["ifaces"][name]

    def phys(self, dev: str, name: str) -> str:
        return name.split(".")[0] if "." in name else name

    def is_switch(self, dev: str) -> bool:
        return self.devs[dev]["kind"] == "switch"

    def is_router(self, dev: str) -> bool:
        return self.devs[dev]["kind"] == "router"

    def link_state(self, dev: str, name: str) -> dict:
        return self._cached(("ls", dev, self.phys(dev, name)), lambda: self._link_state(dev, name))

    def _link_state(self, dev: str, name: str) -> dict:
        """Physical link negotiation for the cable on this (physical) port: up, speed, duplex per side, mismatch."""
        p = self.phys(dev, name)
        peer = self.peer.get((dev, p))
        res = {"up": False, "speed": 0, "duplex": {}, "mismatch": False, "reason": "no cable"}
        if not peer:
            return res
        a, b = self.ifc(dev, p), self.ifc(*peer)
        if not a["admin_up"]:
            res["reason"] = "administratively down"
            return res
        if not b["admin_up"] or b.get("errdisabled") or a.get("errdisabled"):
            res["reason"] = "err-disabled" if a.get("errdisabled") else "peer down"
            return res
        sa, sb = a["speed"], b["speed"]
        cap = min(a["cap"], b["cap"])
        if sa != "auto" and sb != "auto" and sa != sb:
            res["reason"] = "speed mismatch"
            return res
        speed = int(sa) if sa != "auto" else (int(sb) if sb != "auto" else cap)
        speed = min(speed, cap)
        da, db = a["duplex"], b["duplex"]
        if da == "auto" and db == "auto":
            ea = eb = "full"
        elif da == "auto":
            ea, eb = ("half" if speed < 1000 else "full"), db
        elif db == "auto":
            ea, eb = da, ("half" if speed < 1000 else "full")
        else:
            ea, eb = da, db
        res.update(up=True, speed=speed, duplex={dev: ea, peer[0]: eb} if dev != peer[0] else {dev: ea}, reason="up")
        res["duplex_by_end"] = {f"{dev}:{p}": ea, f"{peer[0]}:{peer[1]}": eb}
        res["mismatch"] = ea != eb
        return res

    def l3_up(self, dev: str, name: str) -> bool:
        return self._cached(("l3", dev, name), lambda: self._l3_up(dev, name))

    def _l3_up(self, dev: str, name: str) -> bool:
        d = self.devs[dev]
        ifc = d["ifaces"].get(name)
        if not ifc or not ifc["admin_up"] or ifc.get("errdisabled"):
            return False
        if ifc.get("tunnel"):
            return (dev, name) in self.tunnels_up()
        if name.startswith("Lo"):
            return True
        if name.startswith("Vl") and d["kind"] == "switch":
            return name[2:] in d["vlans"]
        if "." in name and d["os"] == "ios":
            parent = self.phys(dev, name)
            return parent in d["ifaces"] and self.l3_up(dev, parent)
        if d["kind"] == "switch":
            return self.link_state(dev, name)["up"]
        return self.link_state(dev, name)["up"] or name.startswith("Lo")

    def owner_ips(self, dev: str) -> list[tuple[str, str]]:
        own = [(n, i["ip"]) for n, i in self.devs[dev]["ifaces"].items() if i["ip"] and self.l3_up(dev, n)]
        return own + self.hsrp_vips(dev)

    def owns(self, dev: str, ip: str) -> str | None:
        for n, a in self.owner_ips(dev):
            if a == ip:
                return n
        return None

    def find_owner(self, ip: str) -> tuple[str, str] | None:
        for dn in self.devs:
            n = self.owns(dn, ip)
            if n:
                return dn, n
        return None

    # -- layer 2: ports, VLANs, STP ------------------------------------------
    def allowed(self, port: dict) -> set[int] | None:
        a = port["allowed"]
        return None if a == "all" else set(int(x) for x in a)

    def carries(self, port: dict, v: int) -> bool:
        al = self.allowed(port)
        return al is None or v in al

    def vlan_exists(self, sw: str, v: int) -> bool:
        return str(v) in self.devs[sw]["vlans"]

    def stp_enabled(self, sw: str, v: int) -> bool:
        st = self.devs[sw]["stp"]
        return st.get("mode") != "off" and v not in st.get("off", [])

    def bridge_id(self, sw: str, v: int) -> tuple[int, str]:
        pr = self.devs[sw]["stp"]["prio"].get(str(v), self.devs[sw]["stp"].get("default_prio", 32768))
        return (int(pr) + v, self.devs[sw]["mac"])

    def _bpdu_flows(self, a: tuple[str, str], b: tuple[str, str]) -> bool:
        return not (self.ifc(*a)["bpdufilter"] or self.ifc(*b)["bpdufilter"])

    def stp_edges(self, v: int) -> list[tuple[tuple[str, str], tuple[str, str]]]:
        """Switch-to-switch cables (including a cable between two ports of the same switch) that carry VLAN v."""
        seen, out = set(), []
        for (d, p), (d2, p2) in self.peer.items():
            if (d, p) > (d2, p2):
                continue
            if not (self.is_switch(d) and self.is_switch(d2)):
                continue
            if self.link_state(d, p)["up"] is False:
                continue
            if self.is_bundle_extra(d, p):
                continue
            pa, pb = self.ifc(d, p), self.ifc(d2, p2)
            if not (self._port_carries(d, pa, v) and self._port_carries(d2, pb, v)):
                continue
            key = ((d, p), (d2, p2))
            if key not in seen:
                seen.add(key)
                out.append(key)
        return out

    def _port_carries(self, sw: str, port: dict, v: int) -> bool:
        if not self.vlan_exists(sw, v):
            return False
        if port["mode"] == "trunk":
            return self.carries(port, v)
        return port["vlan"] == v

    def stp(self, v: int) -> dict:
        """Spanning tree for VLAN v: {'root', 'roles': {(sw, port): 'root'|'designated'|'alternate'}, 'cost': {sw: n}}."""
        if v in self._stp:
            return self._stp[v]
        edges = self.stp_edges(v)
        roles: dict[tuple[str, str], str] = {}
        cost: dict[str, int] = {}
        root_of: dict[str, str] = {}
        sws = sorted({e[0][0] for e in edges} | {e[1][0] for e in edges} | {d for d in self.devs if self.is_switch(d) and self.vlan_exists(d, v)})
        enabled = [s for s in sws if self.stp_enabled(s, v)]
        adj: dict[str, list] = {s: [] for s in enabled}
        for a, b in edges:
            if a[0] == b[0]:
                continue
            if a[0] in adj and b[0] in adj and self._bpdu_flows(a, b):
                c = STEP_COST.get(self.link_state(*a)["speed"], 19)
                adj[a[0]].append((b[0], a, b, c))
                adj[b[0]].append((a[0], b, a, c))
        parent: dict[str, tuple] = {}
        seen: set[str] = set()
        for start in sorted(enabled, key=lambda s: self.bridge_id(s, v)):
            if start in seen:
                continue
            comp, stack = [], [start]
            seen.add(start)
            while stack:
                x = stack.pop()
                comp.append(x)
                for y, _, _, _ in adj[x]:
                    if y not in seen:
                        seen.add(y)
                        stack.append(y)
            root = min(comp, key=lambda s: self.bridge_id(s, v))
            dist = {root: 0}
            heap = [(0, self.bridge_id(root, v), root)]
            while heap:
                dcost, _, x = heapq.heappop(heap)
                if dcost > dist.get(x, 1 << 30):
                    continue
                for y, pa, pb, c in sorted(adj[x], key=lambda t: (self.bridge_id(t[0], v), t[2])):
                    nd = dcost + c
                    better = nd < dist.get(y, 1 << 30) or (nd == dist.get(y) and y in parent and
                                                           (self.bridge_id(x, v), pa[1]) < (self.bridge_id(parent[y][0], v), parent[y][1][1]))
                    if better:
                        dist[y] = nd
                        parent[y] = (x, pa, pb)
                        heapq.heappush(heap, (nd, self.bridge_id(y, v), y))
            for s in comp:
                root_of[s] = root
                cost[s] = dist.get(s, 0)
            tree = {(parent[s][1], parent[s][2]) for s in comp if s in parent}
            tree_ports = set()
            for pa, pb in tree:
                roles[pb] = "root"
                roles[pa] = "designated"
                tree_ports.update([pa, pb])
            for s in comp:
                for y, pa, pb, c in adj[s]:
                    if (pa, pb) in tree or (pb, pa) in tree:
                        continue
                    if pa in tree_ports and pb in tree_ports:
                        # redundant link: the side farther from the root blocks
                        pass
                    mine = (cost[s], self.bridge_id(s, v), pa[1])
                    theirs = (cost[y], self.bridge_id(y, v), pb[1])
                    if mine > theirs:
                        roles[pa] = "alternate"
                    elif theirs > mine:
                        roles[pb] = "alternate"
        # a cable between two ports of ONE bridge: it hears its own BPDU, the higher port id blocks
        for a, b in edges:
            if a[0] == b[0] and a[0] in adj and self._bpdu_flows(a, b):
                roles[max(a, b)] = "alternate"
                roles.setdefault(min(a, b), "designated")
        for a, b in edges:
            for p in (a, b):
                if p[0] in enabled and p not in roles and self._bpdu_flows(a, b):
                    roles[p] = "designated"
        self._stp[v] = {"root": root_of, "roles": roles, "cost": cost}
        return self._stp[v]

    def forwarding(self, sw: str, port: str, v: int) -> bool:
        p = self.ifc(sw, port)
        if p.get("errdisabled") or not p["admin_up"]:
            return False
        if not self.stp_enabled(sw, v):
            return True
        return self.stp(v)["roles"].get((sw, port)) != "alternate"

    def bpdu_guard_hits(self) -> list[tuple[str, str]]:
        """Ports with BPDU guard that would hear a BPDU (from a neighbouring bridge or from their own other port)."""
        hits = []
        for (d, p), (d2, p2) in self.peer.items():
            if not (self.is_switch(d) and self.is_switch(d2)):
                continue
            port = self.ifc(d, p)
            if not port["bpduguard"] or port["errdisabled"] or not port["admin_up"]:
                continue
            if not self.link_state(d, p)["up"] or not self._bpdu_flows((d, p), (d2, p2)):
                continue
            if self.ifc(d2, p2)["mode"] == "trunk" or self.ifc(d, p)["mode"] == "trunk" or True:
                if self.devs[d2]["stp"].get("mode") != "off":
                    hits.append((d, p))
        return hits

    # -- layer 2 segments -----------------------------------------------------
    def _l2_build(self) -> None:
        parent: dict = {}

        def find(x):
            parent.setdefault(x, x)
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        edges: list[tuple] = []
        for (d, p), (d2, p2) in list(self.peer.items()):
            if (d, p) > (d2, p2) or not (self.is_switch(d) and self.is_switch(d2)):
                continue
            if not self.link_state(d, p)["up"] or self.is_bundle_extra(d, p):
                continue
            a, b = self.ifc(d, p), self.ifc(d2, p2)
            joins: list[tuple[int, int]] = []
            if a["mode"] == "trunk" and b["mode"] == "trunk":
                vl = {int(x) for x in self.devs[d]["vlans"]} | {int(x) for x in self.devs[d2]["vlans"]}
                for v in vl:
                    if v not in (a["native"], b["native"]) and self.carries(a, v) and self.carries(b, v):
                        joins.append((v, v))
                if self.carries(a, a["native"]) and self.carries(b, b["native"]):
                    joins.append((a["native"], b["native"]))
            elif a["mode"] == "trunk" and b["mode"] != "trunk":
                if self.carries(a, a["native"]):
                    joins.append((a["native"], b["vlan"]))
            elif b["mode"] == "trunk" and a["mode"] != "trunk":
                if self.carries(b, b["native"]):
                    joins.append((a["vlan"], b["native"]))
            else:
                joins.append((a["vlan"], b["vlan"]))
            for va, vb in joins:
                if not (self.vlan_exists(d, va) and self.vlan_exists(d2, vb)):
                    continue
                if not (self.forwarding(d, p, va) and self.forwarding(d2, p2, vb)):
                    continue
                edges.append((("v", d, va), ("v", d2, vb)))
        counts: dict = {}
        for x, y in edges:
            find(x), find(y)
        for x, y in edges:
            parent[find(x)] = find(y)
        nodes_by_root: dict = {}
        for n in list(parent):
            nodes_by_root.setdefault(find(n), set()).add(n)
        edges_by_root: dict = {}
        for x, y in edges:
            edges_by_root[find(x)] = edges_by_root.get(find(x), 0) + 1
        storm = {r for r, e in edges_by_root.items() if e > len(nodes_by_root[r]) - 1}
        self._storm_nodes = {n for r in storm for n in nodes_by_root[r]}
        self._l2 = (find, storm, edges)

    def l2(self):
        if self._l2 is None:
            self._l2_build()
        return self._l2

    def attach(self, dev: str, name: str):
        return self._cached(("at", dev, name), lambda: self._attach(dev, name))

    def _attach(self, dev: str, name: str):
        """The layer-2 segment this interface's frames land in, or None (down, wrong VLAN, tagged onto an access port...)."""
        find, storm, _ = self.l2()
        d = self.devs[dev]
        ifc = d["ifaces"].get(name)
        if not ifc or not self.l3_up(dev, name):
            return None
        if d["kind"] == "switch" and name.startswith("Vl"):
            v = int(name[2:])
            return find(("v", dev, v))
        if name.startswith("Lo"):
            return ("lo", dev, name)
        if ifc.get("tunnel"):
            tp = self.tunnels_up().get((dev, name))
            return ("tun", tuple(sorted([(dev, name), tuple(tp[0])]))) if tp else None
        p = self.phys(dev, name)
        peer = self.peer.get((dev, p))
        if not peer:
            return None
        pd, pp = peer
        if not self.is_switch(pd):
            return ("p", self.link_idx[(dev, p)])
        port = self.ifc(pd, pp)
        tag = ifc["encap"] if "." in name else None
        if port["mode"] == "trunk":
            if tag is not None and not ifc["encap_native"]:
                if tag == port["native"] or not self.carries(port, tag):
                    return None
                v = tag
            else:
                v = port["native"]
                if not self.carries(port, v):
                    return None
        else:
            if tag is not None and not ifc["encap_native"]:
                return None
            v = port["vlan"]
        if not self.vlan_exists(pd, v) or not self.forwarding(pd, pp, v):
            return None
        return find(("v", pd, v))

    def in_storm(self, seg) -> bool:
        if seg is None or seg[0] != "v":
            return False
        return seg in self.l2()[1]

    def vlan_of_segment(self, seg) -> int | None:
        return seg[2] if seg and seg[0] == "v" else None

    def l2_loop_domains(self) -> list[dict]:
        """Forwarding loops spanning tree did not break: [{'vlan': 10, 'switches': ['ACC1', 'CORE']}] (one entry per VLAN)."""
        self.l2()
        by_vlan: dict[int, set] = {}
        for _, sw, v in self._storm_nodes:
            by_vlan.setdefault(v, set()).add(sw)
        return [{"vlan": v, "switches": sorted(sws)} for v, sws in sorted(by_vlan.items())]

    def neighbours_in_segment(self, seg):
        if seg is None:
            return []
        def build():
            out = []
            for dn, d in self.devs.items():
                for n, i in d["ifaces"].items():
                    if i["ip"] and self.l3_up(dn, n) and self.attach(dn, n) == seg:
                        out.append((dn, n, i["ip"]))
            for (dn, n), st in self.hsrp_state().items():
                if st["state"] == "Active" and self.attach(dn, n) == seg:
                    out.append((dn, n, st["vip"]))
            for dn, d in self.devs.items():  # a router answers ARP for its static-NAT inside-global addresses on the outside segment
                st_nat = (d.get("nat") or {}).get("static", [])
                if not st_nat:
                    continue
                for n, i in d["ifaces"].items():
                    if i.get("nat") == "outside" and i["ip"] and self.l3_up(dn, n) and self.attach(dn, n) == seg:
                        for e in st_nat:
                            if ip_in(e["global"], f"{i['ip']}/{i['plen']}") and e["global"] != i["ip"]:
                                out.append((dn, n, e["global"]))
            return out
        return list(self._cached(("nb", seg), build))

    def duplicate_ips(self) -> dict[str, list[str]]:
        seen: dict[str, list[str]] = {}
        for dn, d in self.devs.items():
            for n, i in d["ifaces"].items():
                if i["ip"] and not n.startswith("Lo"):
                    seen.setdefault(i["ip"], []).append(f"{dn}:{n}")
        return {k: v for k, v in seen.items() if len(v) > 1}

    # -- routing --------------------------------------------------------------
    def _connected(self, dev: str) -> list[dict]:
        out = []
        for n, i in self.devs[dev]["ifaces"].items():
            if i["ip"] and self.l3_up(dev, n):
                out.append({"prefix": net_of(i["ip"], i["plen"]), "ad": 0, "metric": 0, "via": None, "oif": n, "src": "C"})
        return out

    def rib(self, dev: str, with_bgp: bool = True) -> list[dict]:
        key = (dev, with_bgp and not self._no_bgp)
        if key in self._rib_cache:
            return self._rib_cache[key]
        routes = list(self._connected(dev))
        conn = list(routes)
        for r in self.devs[dev]["routes"]:
            pfx = ipaddress.IPv4Network(r["prefix"], strict=False)
            if r.get("dev") and not r.get("via"):
                ifn = r["dev"]
                if ifn in self.devs[dev]["ifaces"] and self.l3_up(dev, ifn):
                    routes.append({"prefix": pfx, "ad": r.get("ad", 1), "metric": r.get("metric", 0), "via": None, "oif": ifn, "src": "S"})
                continue
            via = r.get("via")
            if not via:
                continue
            oif = None
            for c in conn:
                if ipaddress.IPv4Address(via) in c["prefix"]:
                    oif = c["oif"]
                    break
            if oif:
                routes.append({"prefix": pfx, "ad": r.get("ad", 1), "metric": r.get("metric", 0), "via": via, "oif": oif, "src": "S"})
        if self.devs[dev]["os"] == "linux":
            for r in routes:
                if r["src"] == "S":
                    r["ad"] = 1
        routes.extend(self.ospf_routes().get(dev, []))
        if with_bgp and not self._no_bgp:
            routes.extend(self.bgp_routes().get(dev, []))
        self._rib_cache[key] = routes
        return routes

    def lookup(self, dev: str, ip: str, with_bgp: bool = True) -> dict | None:
        a = ipaddress.IPv4Address(ip)
        best = None
        for r in self.rib(dev, with_bgp):
            if a in r["prefix"]:
                k = (-r["prefix"].prefixlen, r["ad"], r["metric"])
                if best is None or k < best[0]:
                    best = (k, r)
        return best[1] if best else None

    # -- OSPF -----------------------------------------------------------------
    def ospf_ifaces(self, dev: str) -> dict[str, dict]:
        """OSPF-enabled interfaces of a router: {ifname: {area, hello, dead, cost, auth, key, passive, mtu_ignore, ip, plen}}."""
        d = self.devs[dev]
        cfg = d.get("ospf")
        out: dict[str, dict] = {}
        if not cfg:
            return out
        for n, i in d["ifaces"].items():
            if not i["ip"] or not self.l3_up(dev, n):
                continue
            o = i["ospf"]
            area = o.get("area")
            if area is None:
                for nw in cfg["networks"]:
                    if ip_in(i["ip"], nw["prefix"]):
                        area = nw["area"]
                        break
            if area is None:
                continue
            hello = o.get("hello", 10)
            passive = (n in cfg["passive"]) or (cfg.get("passive_default") and n not in cfg.get("active", []))
            if "cost" in o:
                cost = o["cost"]
            elif n.startswith("Tu"):
                cost = max(1, int(cfg.get("ref_bw", 100)) * 1000 // 100)
            elif n.startswith("Lo"):
                cost = 1
            elif i.get("bw"):
                cost = max(1, int(cfg.get("ref_bw", 100)) * 1000 // int(i["bw"]))
            else:
                spd = self.link_state(dev, self.phys(dev, n))["speed"] or 1000
                cost = max(1, int(cfg.get("ref_bw", 100)) // spd)
            out[n] = {"area": str(area), "hello": hello, "dead": o.get("dead", 4 * hello), "cost": cost,
                      "priority": o.get("priority", 1), "network": o.get("network", "broadcast"),
                      "auth": o.get("auth") or cfg.get("area_auth", {}).get(str(area)) or "none", "key": o.get("key"),
                      "passive": bool(passive), "mtu_ignore": o.get("mtu_ignore", False), "ip": i["ip"], "plen": i["plen"]}
        return out

    def ospf_rid(self, dev: str) -> str:
        cfg = self.devs[dev].get("ospf") or {}
        if cfg.get("router_id"):
            return cfg["router_id"]
        los = [i["ip"] for n, i in self.devs[dev]["ifaces"].items() if n.startswith("Lo") and i["ip"] and i["admin_up"]]
        ips = los or [i["ip"] for n, i in self.devs[dev]["ifaces"].items() if i["ip"] and i["admin_up"] and not n.startswith("Tu")]
        return str(max((ipaddress.IPv4Address(x) for x in ips), default=ipaddress.IPv4Address("0.0.0.0")))

    def ospf_adjacencies(self) -> list[dict]:
        """Every neighbour pair that at least shares a segment, with the state OSPF would reach and why not FULL."""
        if self._ospf is not None:
            return self._ospf["adj"]
        adj = []
        per = {dn: self.ospf_ifaces(dn) for dn in self.devs if self.devs[dn].get("ospf")}
        segs: dict = {}
        for dn, ifs in per.items():
            for n in ifs:
                seg = self.attach(dn, n)
                if seg is not None and not self.in_storm(seg):
                    segs.setdefault(seg, []).append((dn, n))
        for seg, members in segs.items():
            for i in range(len(members)):
                for j in range(i + 1, len(members)):
                    (da, na), (db, nb) = members[i], members[j]
                    if da == db:
                        continue
                    a, b = per[da][na], per[db][nb]
                    ia, ib = self.ifc(da, na), self.ifc(db, nb)
                    rec = {"a": (da, na), "b": (db, nb), "state": "FULL", "reason": ""}
                    if net_of(a["ip"], a["plen"]) != net_of(b["ip"], b["plen"]):
                        rec.update(state="DOWN", reason="subnet mismatch")
                    elif a["passive"] or b["passive"]:
                        rec.update(state="DOWN", reason="passive interface")
                    elif a["area"] != b["area"]:
                        rec.update(state="DOWN", reason=f"area mismatch ({a['area']} vs {b['area']})")
                    elif (a["area"] in self.devs[da]["ospf"].get("stub_areas", [])) != (b["area"] in self.devs[db]["ospf"].get("stub_areas", [])):
                        rec.update(state="DOWN", reason=f"area {a['area']} is a stub on one side only (the E-bit in the hello options does not match)")
                    elif self.ospf_rid(da) == self.ospf_rid(db):
                        rec.update(state="DOWN", reason=f"duplicate router-id {self.ospf_rid(da)} on {da} and {db}")
                    elif a["hello"] != b["hello"]:
                        rec.update(state="DOWN", reason=f"hello interval mismatch ({a['hello']}s vs {b['hello']}s)")
                    elif a["dead"] != b["dead"]:
                        rec.update(state="DOWN", reason=f"dead interval mismatch ({a['dead']}s vs {b['dead']}s)")
                    elif a["auth"] != b["auth"]:
                        rec.update(state="DOWN", reason="authentication type mismatch")
                    elif a["auth"] != "none" and a["key"] != b["key"]:
                        rec.update(state="DOWN", reason="authentication key mismatch")
                    elif ia["mtu"] != ib["mtu"] and not (a["mtu_ignore"] or b["mtu_ignore"]):
                        rec.update(state="EXSTART", reason=f"MTU mismatch ({ia['mtu']} vs {ib['mtu']}): database exchange cannot complete")
                    rec["seg"] = seg
                    adj.append(rec)
        self._ospf_dr(adj, per)
        self._ospf = {"adj": adj}
        return adj

    def _ospf_dr(self, adj: list[dict], per: dict) -> None:
        """DR/BDR election per broadcast segment (non-preemptive: an elected DR stays until the process is cleared)."""
        prev = self.s.get("ospf_dr_last", {})
        by_seg: dict = {}
        for rec in adj:
            if rec["state"] == "FULL":
                by_seg.setdefault(repr(rec["seg"]), []).append(rec)
        self._dr_info = {}
        for key, recs in by_seg.items():
            members = sorted({m for r in recs for m in (r["a"], r["b"])})
            if all(per[d][n]["network"] == "point-to-point" for d, n in members):
                continue
            elig = [m for m in members if per[m[0]][m[1]]["priority"] > 0]
            rank = lambda m: (per[m[0]][m[1]]["priority"], ipaddress.IPv4Address(self.ospf_rid(m[0])))  # noqa: E731
            last = prev.get(key) or {}
            dr = None
            if last.get("dr") and any(m[0] == last["dr"] for m in members):
                dr = next(m for m in members if m[0] == last["dr"])  # a DR keeps the role even if its priority drops to 0
            elif elig:
                dr = max(elig, key=rank)
            rest = [m for m in elig if m != dr]
            bdr = None
            if last.get("bdr") and any(m[0] == last["bdr"] for m in rest):
                bdr = next(m for m in rest if m[0] == last["bdr"])
            elif rest:
                bdr = max(rest, key=rank)
            self._dr_info[key] = {"dr": dr[0] if dr else None, "bdr": bdr[0] if bdr else None, "members": members}
            for r in recs:
                ends = (r["a"], r["b"])
                if dr is None:
                    r.update(state="2WAY", reason="every router on this segment has OSPF priority 0, so no DR/BDR is elected and the neighbours stop at 2-WAY")
                elif dr not in ends and (bdr is None or bdr not in ends):
                    r.update(state="2WAY", reason="both neighbours are DROTHER on this segment (normal: they exchange routes through the DR/BDR)", drother=True)

    def ospf_routes(self) -> dict[str, list[dict]]:
        cached = getattr(self, "_ospf_routes", None)
        if cached is not None:
            return cached
        self._ospf_routes = {}
        adj = [r for r in self.ospf_adjacencies() if r["state"] == "FULL" or r.get("drother")]
        graph: dict[str, list] = {}
        for r in adj:
            (da, na), (db, nb) = r["a"], r["b"]
            ca = self.ospf_ifaces(da)[na]["cost"]
            cb = self.ospf_ifaces(db)[nb]["cost"]
            graph.setdefault(da, []).append((db, ca, na, self.ifc(db, nb)["ip"]))
            graph.setdefault(db, []).append((da, cb, nb, self.ifc(da, na)["ip"]))
        origin: dict[str, list] = {}
        for dn in self.devs:
            if not self.devs[dn].get("ospf"):
                continue
            for n, o in self.ospf_ifaces(dn).items():
                origin.setdefault(dn, []).append((net_of(o["ip"], o["plen"]), o["cost"]))
        ext: dict[str, list] = {}
        for dn, d in self.devs.items():
            cfg = d.get("ospf")
            if not cfg or dn not in graph:
                continue
            base = self.rib_no_ospf(dn)
            for red in cfg.get("redistribute", []):
                if red["proto"] == "static":
                    cands = [r for r in base if r["src"] == "S"]
                elif red["proto"] == "connected":
                    cands = [r for r in base if r["src"] == "C"]
                else:
                    continue
                for r in cands:
                    pl = r["prefix"].prefixlen
                    if pl == 0:
                        continue
                    if not red.get("subnets") and pl != _classful_len(r["prefix"]):
                        continue
                    if any(r["prefix"] == q for q, _ in origin.get(dn, [])):
                        continue
                    ext.setdefault(dn, []).append(r["prefix"])
            if cfg.get("default_originate"):
                if cfg["default_originate"] == "always" or any(r["prefix"].prefixlen == 0 and r["src"] in ("S", "B") for r in base):
                    ext.setdefault(dn, []).append(ipaddress.IPv4Network("0.0.0.0/0"))
        result: dict[str, list] = {}
        for src in graph:
            dist = {src: (0, None, None)}
            heap = [(0, src)]
            while heap:
                dcost, x = heapq.heappop(heap)
                if dcost > dist[x][0]:
                    continue
                for y, c, oif, nh in graph.get(x, []):
                    nd = dcost + c
                    if y not in dist or nd < dist[y][0]:
                        first = (oif, nh) if x == src else (dist[x][1], dist[x][2])
                        dist[y] = (nd, first[0], first[1])
                        heapq.heappush(heap, (nd, y))
            local = {n for n, _ in origin.get(src, [])}
            routes = {}
            for dst, (dc, oif, nh) in dist.items():
                if dst == src:
                    continue
                for pfx, cost in origin.get(dst, []):
                    if pfx in local:
                        continue
                    m = dc + cost
                    if pfx not in routes or m < routes[pfx]["metric"]:
                        routes[pfx] = {"prefix": pfx, "ad": 110, "metric": m, "via": nh, "oif": oif, "src": "O"}
            for dst, (dc, oif, nh) in dist.items():
                if dst == src:
                    continue
                for pfx in ext.get(dst, []):
                    if pfx in local or pfx in routes:
                        continue
                    routes[pfx] = {"prefix": pfx, "ad": 110, "metric": 20, "via": nh, "oif": oif, "src": "O", "e2": True, "asbr": dst, "fwd": dc}
            result[src] = list(routes.values())
        self._ospf_routes = result
        return result

    def rib_no_ospf(self, dev: str) -> list[dict]:
        """Connected + static routes of a device (what `redistribute static|connected` can pick up)."""
        d = self.devs[dev]
        routes = list(self._connected(dev))
        conn = list(routes)
        for r in d["routes"]:
            pfx = ipaddress.IPv4Network(r["prefix"], strict=False)
            if r.get("dev") and not r.get("via"):
                if r["dev"] in d["ifaces"] and self.l3_up(dev, r["dev"]):
                    routes.append({"prefix": pfx, "ad": r.get("ad", 1), "metric": 0, "via": None, "oif": r["dev"], "src": "S"})
                continue
            if r.get("via") and any(ipaddress.IPv4Address(r["via"]) in c["prefix"] for c in conn):
                routes.append({"prefix": pfx, "ad": r.get("ad", 1), "metric": 0, "via": r["via"], "oif": None, "src": "S"})
        return routes

    # -- BGP ------------------------------------------------------------------
    def bgp_sessions(self) -> list[dict]:
        if self._bgp is not None:
            return self._bgp["sessions"]
        self._no_bgp = True
        self._bgp = {"sessions": []}
        sessions = []
        try:
            for dn, d in self.devs.items():
                cfg = d.get("bgp")
                if not cfg:
                    continue
                for nb in cfg["neighbors"]:
                    sess = {"dev": dn, "neighbor": nb["ip"], "remote_as": nb["remote_as"], "state": "Idle", "reason": "", "peer": None,
                            "received": 0, "uptime": "", "log": {}, "last_error": ""}
                    if nb.get("shutdown"):
                        sess["reason"] = "administratively shut down"
                        sessions.append(sess)
                        continue
                    owner = self.find_owner(nb["ip"])
                    if not owner:
                        sess.update(state="Active", reason="no route to the neighbour address / neighbour unreachable")
                        sessions.append(sess)
                        continue
                    pdn = owner[0]
                    sess["peer"] = pdn
                    pcfg = self.devs[pdn].get("bgp")
                    src_ip = None
                    if nb.get("update_source"):
                        src_if = d["ifaces"].get(nb["update_source"])
                        src_ip = src_if["ip"] if src_if and self.l3_up(dn, nb["update_source"]) else None
                    tc = self.tcp(dn, nb["ip"], 179, src_ip=src_ip)
                    if not tc["ok"]:
                        sess.update(state="Active", reason=f"TCP to {nb['ip']}:179 fails ({tc['reason'] or tc['kind']})")
                        sessions.append(sess)
                        continue
                    tr = tc["fwd"]
                    my_src = src_ip or tr.get("src_ip")
                    hops = len([h for h in tr["hops"] if h["dev"] != dn])
                    if not pcfg:
                        sess.update(state="Active", reason=f"{pdn} does not run BGP")
                    else:
                        peer_nb = next((x for x in pcfg["neighbors"] if x["ip"] == my_src), None)
                        if peer_nb is None:
                            sess.update(state="Active", reason=f"{pdn} has no neighbor statement for {my_src} (the address this router connects from)")
                        elif peer_nb.get("shutdown"):
                            sess.update(state="Idle", reason=f"{pdn} has the neighbor administratively shut down")
                        elif (nb.get("password") or None) != (peer_nb.get("password") or None):
                            sess.update(state="Active", reason="TCP MD5 authentication failed (the shared password differs or is missing on one side)")
                            mine, theirs = bool(nb.get("password")), bool(peer_nb.get("password"))
                            if theirs and not mine:
                                sess["log"] = {pdn: f"%TCP-6-BADAUTH: No MD5 digest from {my_src}(40179) to {nb['ip']}(179) tableid - 0"}
                            elif mine and not theirs:
                                sess["log"] = {dn: f"%TCP-6-BADAUTH: No MD5 digest from {nb['ip']}(179) to {my_src}(40179) tableid - 0"}
                            else:
                                sess["log"] = {dn: f"%TCP-6-BADAUTH: Invalid MD5 digest from {nb['ip']}(179) to {my_src}(40179) tableid - 0",
                                               pdn: f"%TCP-6-BADAUTH: Invalid MD5 digest from {my_src}(40179) to {nb['ip']}(179) tableid - 0"}
                        elif nb["remote_as"] != pcfg["asn"]:
                            sess.update(state="Idle", reason=f"OPEN rejected: bad peer AS (configured remote-as {nb['remote_as']}, peer runs AS {pcfg['asn']})",
                                        last_error="BGP Notification received: OPEN Message Error/Bad Peer AS")
                            sess["log"] = {dn: f"%BGP-3-NOTIFICATION: received from neighbor {nb['ip']} active 2/2 (peer in wrong AS) 2 bytes {pcfg['asn']:04X}"}
                        elif peer_nb["remote_as"] != cfg["asn"]:
                            sess.update(state="Idle", reason=f"peer rejected our OPEN: AS {cfg['asn']} is not the remote-as it expects ({peer_nb['remote_as']})",
                                        last_error="BGP Notification sent: OPEN Message Error/Bad Peer AS")
                            sess["log"] = {dn: f"%BGP-3-NOTIFICATION: sent to neighbor {nb['ip']} active 2/2 (peer in wrong AS) 2 bytes {cfg['asn']:04X}"}
                        elif nb["remote_as"] != cfg["asn"] and hops > 1 and not (nb.get("multihop", 1) >= hops and (peer_nb.get("multihop", 1) >= hops)):
                            sess.update(state="Active", reason="eBGP neighbour is not directly connected: ebgp-multihop is required on both ends")
                        else:
                            sess.update(state="Established", reason="", my_src=my_src)
                    sessions.append(sess)
        finally:
            self._no_bgp = False
        self._bgp["sessions"] = sessions
        return sessions

    # -- BGP policy + path selection ----------------------------------------------------
    def prefix_list_ok(self, dev: str, name: str, pfx) -> bool:
        entries = self.devs[dev].get("prefix_lists", {}).get(name)
        if entries is None:
            return True
        for e in sorted(entries, key=lambda x: x["seq"]):
            net_ = ipaddress.IPv4Network(e["prefix"], strict=False)
            if not (pfx.version == 4 and pfx.subnet_of(net_) or pfx == net_):
                continue
            ge, le = e.get("ge"), e.get("le")
            if ge is None and le is None:
                hit = pfx.prefixlen == net_.prefixlen
            else:
                lo = ge if ge is not None else net_.prefixlen
                hi = le if le is not None else 32
                hit = lo <= pfx.prefixlen <= hi
            if hit:
                return e["action"] == "permit"
        return False

    def route_map_apply(self, dev: str, name: str | None, pfx, path: dict):
        """(permitted, path') after a route-map. A route-map that does not exist permits everything (as IOS does for BGP)."""
        if not name:
            return True, path
        rm = self.devs[dev].get("route_maps", {}).get(name)
        if rm is None:
            return True, path
        for e in sorted(rm, key=lambda x: x["seq"]):
            ok = True
            if e.get("match_pl") and not self.prefix_list_ok(dev, e["match_pl"], pfx):
                ok = False
            if ok and e.get("match_acl"):
                ok = self.acl_eval(dev, e["match_acl"], {"proto": "ip", "src": str(pfx.network_address), "dst": "0.0.0.0"})[0]
            if not ok:
                continue
            if e["action"] == "deny":
                return False, path
            q = dict(path)
            if e.get("set_lp") is not None:
                q["lp"] = int(e["set_lp"])
            if e.get("set_med") is not None:
                q["med"] = int(e["set_med"])
            if e.get("prepend"):
                q["as_path"] = [int(x) for x in e["prepend"]] + list(q["as_path"])
            if e.get("set_weight") is not None:
                q["weight"] = int(e["set_weight"])
            return True, q
        return False, path

    @staticmethod
    def _bgp_better(a: dict, b: dict) -> int:
        """-1 when path a is preferred over b (weight, local-pref, locally originated, AS-path length, MED (same neighbour AS), eBGP, neighbour IP)."""
        if a["weight"] != b["weight"]:
            return -1 if a["weight"] > b["weight"] else 1
        if a["lp"] != b["lp"]:
            return -1 if a["lp"] > b["lp"] else 1
        if len(a["as_path"]) != len(b["as_path"]):
            return -1 if len(a["as_path"]) < len(b["as_path"]) else 1
        if (a["as_path"][:1] == b["as_path"][:1]) and a["med"] != b["med"]:
            return -1 if a["med"] < b["med"] else 1
        if a["learned"] != b["learned"]:
            return -1 if a["learned"] == "ebgp" else 1
        ka, kb = ipaddress.IPv4Address(a["from"] or "0.0.0.0"), ipaddress.IPv4Address(b["from"] or "0.0.0.0")
        return -1 if ka < kb else 1 if ka > kb else 0

    def bgp_table(self) -> dict:
        """{dev: {prefix: {'paths': [...], 'best': path|None}}} after propagating every established session to a fixed point."""
        if getattr(self, "_bgp_tab", None) is not None:
            return self._bgp_tab
        import functools
        sessions = self.bgp_sessions()
        est = [x for x in sessions if x["state"] == "Established"]
        self._no_bgp = True
        tab: dict = {}
        try:
            for dn, d in self.devs.items():
                cfg = d.get("bgp")
                if not cfg:
                    continue
                origins = [ipaddress.IPv4Network(nw, strict=False) for nw in cfg["networks"] if any(r["prefix"] == ipaddress.IPv4Network(nw, strict=False) for r in self.rib(dn, False))]
                for kind in cfg.get("redistribute", []):
                    code = "C" if kind == "connected" else "S"
                    origins += [r["prefix"] for r in self.rib(dn, False) if r["src"] == code and r["prefix"].prefixlen > 0 and r["prefix"] not in origins]
                for pfx in origins:
                    tab.setdefault(dn, {}).setdefault(pfx, []).append({"prefix": pfx, "nh": "0.0.0.0", "as_path": [], "lp": 100, "med": 0, "learned": "local",
                                                                       "from": None, "peer": None, "weight": 32768, "valid": True})
        finally:
            self._no_bgp = False
        key = functools.cmp_to_key(self._bgp_better)

        def best_of(dn, pfx):
            ps = [p for p in tab.get(dn, {}).get(pfx, []) if p["valid"]]
            return sorted(ps, key=key)[0] if ps else None

        self._bgp_sent = {}
        for _ in range(12):
            snap = repr(sorted((d, str(k), [(p["from"], tuple(p["as_path"]), p["nh"], p["lp"], p["med"]) for p in v]) for d, t in tab.items() for k, v in t.items()))
            sent: dict = {}
            for s in est:
                dn, nbip, peer = s["dev"], s["neighbor"], s["peer"]
                mynb = next(x for x in self.devs[dn]["bgp"]["neighbors"] if x["ip"] == nbip)
                pcfg = self.devs[peer]["bgp"]
                pnb = next((x for x in pcfg["neighbors"] if x["ip"] == s.get("my_src")), None)
                if pnb is None:
                    continue
                ibgp = pcfg["asn"] == self.devs[dn]["bgp"]["asn"]
                for pfx in list(tab.get(peer, {})):
                    b = best_of(peer, pfx)
                    if b is None or b["from"] == s.get("my_src"):
                        continue
                    if b["learned"] == "ibgp" and ibgp:
                        continue
                    if not self.prefix_list_ok(peer, pnb["prefix_list_out"], pfx) if pnb.get("prefix_list_out") else False:
                        continue
                    base = dict(b)
                    if not ibgp and b["learned"] != "local":
                        base["med"] = 0  # a MED learned from one AS is not passed to another
                    ok, q = self.route_map_apply(peer, pnb.get("route_map_out"), pfx, base)
                    if not ok:
                        continue
                    q = dict(q)
                    if ibgp:
                        q["nh"] = nbip if (pnb.get("next_hop_self") or b["learned"] == "local") else q["nh"]
                        q["learned"] = "ibgp"
                    else:
                        q["as_path"] = [pcfg["asn"]] + list(q["as_path"])
                        q["nh"] = nbip
                        q["learned"] = "ebgp"
                        q["lp"] = 100
                    sent.setdefault((peer, dn), []).append((pfx, q))
                    if self.devs[dn]["bgp"]["asn"] in q["as_path"] and not ibgp:
                        continue
                    if mynb.get("prefix_list_in") and not self.prefix_list_ok(dn, mynb["prefix_list_in"], pfx):
                        continue
                    q2 = dict(q, **{"from": nbip, "peer": peer, "weight": int(mynb.get("weight", 0) or 0)})
                    if ibgp is False:
                        q2["lp"] = 100
                    ok, q2 = self.route_map_apply(dn, mynb.get("route_map_in"), pfx, q2)
                    if not ok:
                        continue
                    q2["valid"] = bool(self.lookup_no_bgp(dn, q2["nh"])) or self.owns(dn, q2["nh"]) is not None
                    lst = tab.setdefault(dn, {}).setdefault(pfx, [])
                    lst[:] = [x for x in lst if x["from"] != nbip]
                    lst.append(q2)
            # withdraw paths whose sender no longer advertises them
            for s in est:
                dn, nbip, peer = s["dev"], s["neighbor"], s["peer"]
                adv = {pfx for pfx, _ in sent.get((peer, dn), [])}
                for pfx, lst in list(tab.get(dn, {}).items()):
                    lst[:] = [x for x in lst if not (x["from"] == nbip and pfx not in adv)]
            now = repr(sorted((d, str(k), [(p["from"], tuple(p["as_path"]), p["nh"], p["lp"], p["med"]) for p in v]) for d, t in tab.items() for k, v in t.items()))
            self._bgp_sent = sent
            if now == snap:
                break
        out: dict = {}
        for dn, t in tab.items():
            for pfx, ps in t.items():
                ps.sort(key=key)
                valid = [p for p in ps if p["valid"]]
                out.setdefault(dn, {})[pfx] = {"paths": ps, "best": valid[0] if valid else None}
        self._bgp_tab = out
        for s in est:
            s["received"] = sum(1 for t in out.get(s["dev"], {}).values() for p in t["paths"] if p["from"] == s["neighbor"])
        return out

    def bgp_routes(self) -> dict[str, list[dict]]:
        cached = getattr(self, "_bgp_routes", None)
        if cached is not None:
            return cached
        self._bgp_routes = {}
        tab = self.bgp_table()
        out: dict[str, list] = {}
        for dn, t in tab.items():
            for pfx, v in t.items():
                b = v["best"]
                if not b or b["learned"] == "local":
                    continue
                nh = self.lookup_no_bgp(dn, b["nh"])
                if nh is None:
                    continue
                out.setdefault(dn, []).append({"prefix": pfx, "ad": 20 if b["learned"] == "ebgp" else 200, "metric": b["med"], "via": b["nh"], "oif": nh["oif"],
                                               "src": "B", "as_path": " ".join(str(x) for x in b["as_path"]), "lp": b["lp"], "learned": b["learned"]})
        self._bgp_routes = out
        return out

    def lookup_no_bgp(self, dev: str, ip: str) -> dict | None:
        saved = self._no_bgp
        self._no_bgp = True
        try:
            return self.lookup(dev, ip, with_bgp=False)
        finally:
            self._no_bgp = saved

    # -- ACL / NAT ------------------------------------------------------------
    @staticmethod
    def _addr_match(spec: str, ip: str) -> bool:
        return spec == "any" or (ip is not None and ip_in(ip, spec))

    def acl_eval(self, dev: str, acl_name: str | None, pkt: dict) -> tuple[bool, str]:
        """(permitted, why). First match wins; an ACL that exists ends in an implicit deny; a missing ACL permits."""
        if not acl_name:
            return True, ""
        entries = self.devs[dev]["acls"].get(acl_name)
        if entries is None:
            return True, ""
        for e in sorted(entries, key=lambda x: x["seq"]):
            proto = e["proto"]
            if proto != "ip" and proto != pkt["proto"]:
                continue
            if not (self._addr_match(e["src"], pkt["src"]) and self._addr_match(e["dst"], pkt["dst"])):
                continue
            if proto in ("tcp", "udp"):
                if not self._port_hit(e, "dport", pkt.get("dport")) or not self._port_hit(e, "sport", pkt.get("sport")):
                    continue
                if e.get("established") and pkt.get("syn"):
                    continue
            if proto == "icmp" and e["icmp_type"] and e["icmp_type"] != pkt.get("icmp_type"):
                continue
            ok = e["action"] == "permit"
            return ok, f"{'permit' if ok else 'deny'} entry {e['seq']} of {acl_name}"
        return False, f"implicit deny at the end of {acl_name}"

    @staticmethod
    def _port_hit(e: dict, key: str, port) -> bool:
        op = e.get(key + "_op")
        if op:
            if port is None:
                return False
            k = op[0]
            return (op[1] <= port <= op[2]) if k == "range" else port > op[1] if k == "gt" else port < op[1] if k == "lt" else port != op[1]
        v = e.get(key)
        return v is None or v == port

    def nat_translate(self, dev: str, in_if: str, out_if: str, pkt: dict) -> str | None:
        """Source address after PAT, or None when this hop does not translate."""
        d = self.devs[dev]
        nat = d.get("nat") or {}
        if self.ifc(dev, in_if)["nat"] != "inside" or self.ifc(dev, out_if)["nat"] != "outside":
            return None
        for rule in nat.get("pat", []):
            if rule["out_if"] != out_if:
                continue
            ok, _ = self.acl_eval(dev, rule["acl"], {**pkt, "dst": pkt["dst"]})
            if ok and d["acls"].get(rule["acl"]) is not None and rule.get("overload"):
                return self.ifc(dev, out_if)["ip"]
        return None

    # -- packet walk ----------------------------------------------------------
    def _pick_src(self, dev: str, oif: str) -> str | None:
        return self.ifc(dev, oif)["ip"]

    def _err_back(self, dev: str, to_ip: str, kind: str) -> bool:
        """Could the ICMP error generated at `dev` reach `to_ip`?"""
        if not to_ip or self.owns(dev, to_ip):
            return True
        res = self.trace(dev, to_ip, proto="icmp", icmp_type=kind, size=70, no_err=True)
        return bool(res["ok"])

    def trace(self, src: str, dst_ip: str, proto: str = "icmp", dport: int | None = None, size: int = 64, df: bool = False,
              src_ip: str | None = None, icmp_type: str = "echo", sess: dict | None = None, reply: bool = False, ttl: int = 64,
              no_err: bool = False, syn: bool = False, sport: int = 40000) -> dict:
        """Walk one packet from `src` to `dst_ip`. Returns ok, kind, reason, hops [{dev,in_if,in_ip,out_if}], src_ip (as seen at the end)."""
        sess = sess if sess is not None else {"fw": set(), "nat": []}
        res = {"ok": False, "kind": "", "reason": "", "at": src, "hops": [], "src_ip": src_ip, "err_delivered": None,
               "mtu": None, "degraded": [], "sess": sess, "refused": False, "dst_dev": None, "icmp_from": None}
        cur, ingress = src, None
        pkt_src = src_ip
        seen = 0
        while True:
            seen += 1
            d = self.devs[cur]
            if seen > MAX_HOPS:
                res.update(kind="loop", reason="routing loop (TTL would expire)", at=cur)
                return res
            if reply and ingress is not None:
                m = next((n for n in sess["nat"] if n["dev"] == cur and n["xlate"] == dst_ip), None)
                if m:
                    dst_ip = m["orig"]
            if ingress is not None and not reply:
                sd = self._static_dnat(cur, ingress, dst_ip, proto, dport)
                if sd:
                    sess.setdefault("dnat", []).append({"dev": cur, "global": dst_ip, "local": sd[0]})
                    dst_ip, dport = sd[0], (sd[1] if sd[1] is not None else dport)
            local = self.owns(cur, dst_ip)
            if local:
                if pkt_src is None:
                    pkt_src = dst_ip
                res.update(ok=True, at=cur, dst_dev=cur, src_ip=pkt_src)
                if proto == "tcp" and not reply and dport is not None:
                    if not self._listening(cur, dport):
                        res.update(refused=True)
                    else:
                        vty = ((self.devs[cur].get("mgmt") or {}).get("vty") or {}).get("acl_in") if dport in (22, 23) else None
                        if vty:
                            okv, whyv = self.acl_eval(cur, vty, {"proto": "tcp", "src": pkt_src, "dst": dst_ip, "dport": dport, "sport": sport,
                                                                   "icmp_type": None, "syn": syn})
                            if not okv:
                                res.update(refused=True, vty_denied=whyv)
                return res
            if ingress is not None and not self.is_router(cur) and self.devs[cur]["kind"] != "switch":
                if not self.owns(cur, dst_ip):
                    res.update(kind="noforward", reason=f"{cur} is a host, not a router: it does not forward", at=cur)
                    return res
            if ingress is not None and self.devs[cur]["kind"] in ("switch", "router") and not self.devs[cur].get("ip_routing", True) and not self.owns(cur, dst_ip):
                res.update(kind="noforward", reason=f"{cur} has `no ip routing`: it does not route packets between its interfaces/VLANs", at=cur)
                if not no_err and pkt_src:
                    res["err_delivered"] = False
                return res
            if ingress is not None:
                ttl -= 1
                if ttl <= 0:
                    res.update(kind="ttl", reason=f"TTL expired in transit at {cur}", at=cur)
                    if not no_err and pkt_src:
                        res["err_delivered"] = self._err_back(cur, pkt_src, "time-exceeded")
                    return res
            rt = self.lookup(cur, dst_ip)
            if rt is None:
                kind = "noroute"
                res.update(kind=kind, at=cur, reason=f"{cur} has no route to {dst_ip}")
                if not no_err and ingress is not None and pkt_src:
                    res["err_delivered"] = self._err_back(cur, pkt_src, "unreachable")
                    res["icmp_from"] = self._pick_src(cur, ingress)
                return res
            oif = rt["oif"]
            ifc = self.ifc(cur, oif)
            if pkt_src is None:
                pkt_src = ifc["ip"]
                res["src_ip"] = pkt_src
            pkt = {"proto": proto, "src": pkt_src, "dst": dst_ip, "dport": dport, "sport": sport, "icmp_type": icmp_type, "syn": syn}
            if ingress is not None:
                # stateful firewall: return traffic needs the session the forward pass created
                if d.get("stateful") and proto == "tcp":
                    if reply and cur not in sess["fw"]:
                        res.update(kind="stateful", at=cur, reason=f"{cur} drops the packet: no session for it (the return path is not the forward path)")
                        return res
                    if not reply:
                        sess["fw"].add(cur)
                # NAT happens after routing, before egress ACL
                if not reply:
                    new_src = self.nat_translate(cur, ingress, oif, pkt)
                    if new_src and new_src != pkt_src:
                        sess["nat"].append({"dev": cur, "orig": pkt_src, "xlate": new_src})
                        pkt_src = new_src
                        pkt["src"] = new_src
                        res["src_ip"] = new_src
            ok, why = self.acl_eval(cur, ifc["acl_out"], pkt)
            if not ok:
                res.update(kind="filtered", at=cur, reason=f"{cur} {oif} outbound ACL {ifc['acl_out']}: {why}")
                if not no_err and ingress is not None:
                    res["err_delivered"] = self._err_back(cur, res["src_ip"] if pkt_src is None else pkt_src, "unreachable")
                return res
            # MTU of the egress interface
            if size > ifc["mtu"] and df:
                res.update(kind="mtu", at=cur, mtu=ifc["mtu"], reason=f"{cur} {oif}: packet of {size} bytes exceeds MTU {ifc['mtu']} and DF is set")
                if not no_err:
                    res["err_delivered"] = self._err_back(cur, pkt_src, "unreachable")
                    res["icmp_from"] = ifc["ip"]
                return res
            nh = rt["via"] or dst_ip
            seg = self.attach(cur, oif)
            if seg is None:
                res.update(kind="linkdown", at=cur, reason=f"{cur} {oif} is down or its frames land nowhere (VLAN/trunk/err-disable)")
                return res
            if self.in_storm(seg):
                res.update(kind="storm", at=cur, reason=f"broadcast storm: VLAN {self.vlan_of_segment(seg)} on this segment is in a forwarding loop")
                return res
            nxt = None
            for dn, n, ipx in self.neighbours_in_segment(seg):
                if ipx == nh and not (dn == cur and n == oif):
                    nxt = (dn, n)
                    break
            if nxt is None:
                res.update(kind="arp", at=cur, reason=f"{cur} cannot ARP for {nh} on {oif}: nobody on that segment owns it")
                if not no_err and ingress is not None:
                    res["err_delivered"] = self._err_back(cur, pkt_src, "unreachable")
                    res["icmp_from"] = self._pick_src(cur, ingress)
                return res
            nd, ni = nxt
            nifc = self.ifc(nd, ni)
            # the receiving side drops a frame bigger than its own MTU without telling anyone
            if size > nifc["mtu"] and size <= ifc["mtu"]:
                res.update(kind="giant", at=nd, reason=f"{nd} {ni} silently discards {size}-byte packets: its MTU is {nifc['mtu']} (sender's is {ifc['mtu']})", mtu=nifc["mtu"])
                return res
            ls = self.link_state(cur, self.phys(cur, oif))
            if ls["up"] and ls["mismatch"]:
                res["degraded"].append(f"{cur}:{oif}<->{nd}:{ni} duplex mismatch")
                res.setdefault("bad_links", []).append((cur, self.phys(cur, oif), nd, self.phys(nd, ni)))
            if ls["up"] and ls["speed"] < 1000:
                res.setdefault("slow", []).append((f"{cur}:{oif}", ls["speed"]))
            res["hops"].append({"dev": nd, "in_if": ni, "in_ip": nifc["ip"], "out_if": oif, "from": cur, "speed": ls.get("speed", 0)})
            ok, why = self.acl_eval(nd, nifc["acl_in"], pkt | {"src": pkt_src})
            if not ok:
                res.update(kind="filtered", at=nd, reason=f"{nd} {ni} inbound ACL {nifc['acl_in']}: {why}")
                if not no_err:
                    res["err_delivered"] = self._err_back(nd, pkt_src, "unreachable")
                    res["icmp_from"] = nifc["ip"]
                return res
            cur, ingress = nd, ni

    def _static_dnat(self, dev: str, in_if: str, dst_ip: str, proto: str, dport: int | None):
        """Static NAT (inside source static): a packet arriving on an `ip nat outside` interface for an inside-global address."""
        d = self.devs[dev]
        if self.ifc(dev, in_if)["nat"] != "outside":
            return None
        for e in (d.get("nat") or {}).get("static", []):
            if e["global"] != dst_ip:
                continue
            if e.get("proto"):
                if e["proto"] != proto or e.get("gport") != dport:
                    continue
                return e["local"], e.get("lport")
            return e["local"], None
        return None

    def _listening(self, dev: str, port: int) -> bool:
        d = self.devs[dev]
        m = self.mgmt_listening(dev, int(port))
        if m is not None:
            return m
        if int(port) == 179 and d.get("bgp"):
            return True
        return any(str(x).isdigit() and int(x) == int(port) for x in d["services"]) or (int(port) == 53 and "dns" in d["services"])

    # -- user-level probes ----------------------------------------------------
    def ping(self, src: str, dst_ip: str, size: int = 56, df: bool = False, src_ip: str | None = None, icmp_size_extra: int = 28) -> dict:
        """One echo request + its reply. `size` is the ICMP payload (as `ping -s`), on-wire IP size = size + 28."""
        wire = size + icmp_size_extra
        sess = {"fw": set(), "nat": []}
        fwd = self.trace(src, dst_ip, "icmp", size=wire, df=df, src_ip=src_ip, icmp_type="echo", sess=sess)
        out = {"ok": False, "fwd": fwd, "rev": None, "kind": fwd["kind"], "reason": fwd["reason"], "wire": wire}
        if not fwd["ok"]:
            return out
        dst_dev = fwd["dst_dev"]
        back_dst = fwd["src_ip"]
        rev = self.trace(dst_dev, back_dst, "icmp", size=wire, df=False, src_ip=dst_ip, icmp_type="echo-reply", sess=sess, reply=True)
        out["rev"] = rev
        if not rev["ok"]:
            out.update(kind="noreply", reason=f"request delivered but the reply is lost: {rev['reason']}")
            return out
        out["ok"] = True
        out["hops"] = len(fwd["hops"]) + len(rev["hops"])
        out["degraded"] = fwd["degraded"] + rev["degraded"]
        return out

    def tcp(self, src: str, dst_ip: str, port: int, bulk: bool = False, src_ip: str | None = None) -> dict:
        """Three-way handshake, then (bulk) a full-size segment each way. PMTUD works only when the ICMP error gets home."""
        sess = {"fw": set(), "nat": []}
        res = {"ok": False, "stage": "", "kind": "", "reason": "", "fwd": None, "rev": None, "refused": False, "mss": None}
        syn = self.trace(src, dst_ip, "tcp", dport=port, sport=40000, size=60, df=True, src_ip=src_ip, sess=sess, syn=True)
        res["fwd"] = syn
        if not syn["ok"]:
            res.update(stage="syn", kind=syn["kind"], reason=syn["reason"])
            return res
        dst_dev, client_ip = syn["dst_dev"], syn["src_ip"]
        synack = self.trace(dst_dev, client_ip, "tcp", dport=40000, sport=port, size=60, df=True, src_ip=dst_ip, sess=sess, reply=True)
        res["rev"] = synack
        if not synack["ok"]:
            res.update(stage="synack", kind="noreply", reason=f"SYN delivered, SYN-ACK lost: {synack['reason']}")
            return res
        if syn.get("refused"):
            why = (f"connection refused by {dst_dev}: its vty access-class denies this source ({syn['vty_denied']})" if syn.get("vty_denied")
                   else f"connection refused by {dst_dev} (nothing listens on {port}/tcp)")
            res.update(stage="rst", kind="refused", reason=why, refused=True)
            return res
        res["ok"] = True
        res["stage"] = "established"
        if not bulk:
            return res
        smtu = min(i["mtu"] for i in self.devs[src]["ifaces"].values() if not i["name"].startswith("Lo"))
        dmtu = min(i["mtu"] for i in self.devs[dst_dev]["ifaces"].values() if not i["name"].startswith("Lo"))
        mss = min(smtu, dmtu) - 40
        for h in syn["hops"] + synack["hops"]:
            for dn, nm in ((h["dev"], h["in_if"]), (h.get("from", h["dev"]), h["out_if"])):
                v = self.devs[dn]["ifaces"].get(nm, {}).get("mss")
                if v:
                    mss = min(mss, v)
        res["mss"] = mss
        for direction in ("upload", "download"):
            size = mss + 40
            for _ in range(3):
                if direction == "upload":
                    seg = self.trace(src, dst_ip, "tcp", dport=port, sport=40000, size=size, df=True, src_ip=src_ip, sess=sess)
                else:
                    seg = self.trace(dst_dev, client_ip, "tcp", dport=40000, sport=port, size=size, df=True, src_ip=dst_ip, sess=sess, reply=True)
                if seg["ok"]:
                    res[direction] = size
                    break
                if seg["kind"] == "mtu" and seg["err_delivered"]:
                    size = min(size, seg["mtu"])
                    continue
                res.update(ok=False, stage=f"{direction}-data", kind="blackhole" if seg["kind"] == "mtu" else seg["kind"],
                           reason=(f"the {size}-byte data segment is dropped at {seg['at']} (MTU {seg['mtu']}) and the ICMP 'fragmentation needed' "
                                   f"never gets back, so the sender never shrinks it: the connection hangs after the handshake")
                           if seg["kind"] == "mtu" else seg["reason"])
                return res
            else:
                res.update(ok=False, stage=f"{direction}-data", kind="blackhole", reason="path MTU discovery did not converge")
                return res
        return res

    def path_bandwidth(self, tr: dict) -> int:
        speeds = [h.get("speed", 1000) for h in tr["hops"]] or [1000]
        return min(speeds)

    def throughput(self, src: str, dst_ip: str) -> dict:
        """Mbit/s an iperf3 stream would reach: link speed, collapsed by a duplex mismatch."""
        t = self.tcp(src, dst_ip, 5201)
        if not t["ok"]:
            return {"ok": False, "reason": t["reason"] or t["kind"], "mbps": 0.0}
        fwd = t["fwd"]
        bw = self.path_bandwidth(fwd)
        rate = bw * 0.94
        notes = list(fwd["degraded"]) + list(t["rev"]["degraded"])
        if notes:
            rate = max(1.0, bw * 0.03)
        return {"ok": True, "mbps": round(rate, 1), "link": bw, "degraded": notes}

    # -- DHCP / DNS -----------------------------------------------------------
    def _l2_distance(self, a: tuple[str, str], b: tuple[str, str]) -> int:
        """Switch hops between two devices' ports (0 when they hang off the same switch), for 'whose reply arrives first'."""
        pa, pb = self.peer.get((a[0], self.phys(*a))), self.peer.get((b[0], self.phys(*b)))
        if not pa or not pb or not (self.is_switch(pa[0]) and self.is_switch(pb[0])):
            return 0
        seen, queue = {pa[0]: 0}, [pa[0]]
        while queue:
            sw = queue.pop(0)
            if sw == pb[0]:
                return seen[sw]
            for p in self.devs[sw]["ifaces"]:
                nb = self.peer.get((sw, p))
                if nb and self.is_switch(nb[0]) and nb[0] not in seen and self.link_state(sw, p)["up"]:
                    seen[nb[0]] = seen[sw] + 1
                    queue.append(nb[0])
        return 99

    def dhcp_offer(self, client: str, ifname: str) -> dict:
        """What a DHCP DISCOVER from this interface gets: {ok, reason, lease:{ip,plen,gw,dns,search,server}}.
        Every server or relay that can answer is a candidate; DHCP snooping drops replies that enter on an untrusted port;
        the reply that reaches the client over the fewest switch hops wins (as the first OFFER does on real gear)."""
        seg = self.attach(client, ifname)
        if seg is None:
            return {"ok": False, "reason": "interface has no link (down, or its VLAN is not on the access/trunk port)"}
        if self.in_storm(seg):
            return {"ok": False, "reason": "broadcast storm on this VLAN"}
        cands: list[tuple] = []
        dropped: list[str] = []
        relay_fail = ""
        for dn, n, ip in list(self.neighbours_in_segment(seg)):
            if dn == client:
                continue
            for pool in self.devs[dn].get("dhcp_pools", []):
                if ip_in(ip, pool["network"]):
                    why = self.snoop_blocks(dn, n, client, ifname)
                    if why:
                        dropped.append(why)
                        continue
                    cands.append((self._l2_distance((dn, n), (client, ifname)), dn, "local", dn, pool, ip, None))
                    break
        for dn, n, ip in list(self.neighbours_in_segment(seg)):
            if dn == client or any(c[1] == dn for c in cands):
                continue
            for helper in self.ifc(dn, n)["helper"]:
                tr = self.trace(dn, helper, "udp", dport=67, src_ip=ip)
                if not tr["ok"]:
                    continue
                srv = tr["dst_dev"]
                found = False
                for pool in self.devs[srv].get("dhcp_pools", []):
                    if ip_in(ip, pool["network"]):
                        back = self.trace(srv, ip, "udp", dport=67, src_ip=helper, reply=True)
                        if back["ok"]:
                            why = self.snoop_blocks(dn, n, client, ifname)
                            if why:
                                dropped.append(why)
                            else:
                                cands.append((self._l2_distance((dn, n), (client, ifname)), dn, f"relay {dn} {n}", srv, pool, ip, None))
                            found = True
                            break
                if not found:
                    relay_fail = f"relay on {dn} forwarded the request but {srv} has no pool for {net_of(ip, 24)}"
                break
        if cands:
            cands.sort(key=lambda c: (c[0], c[1]))
            _, _, via, srv, pool, _, _ = cands[0]
            return {"ok": True, "lease": self._lease_from(srv, pool, client), "via": via if via != "local" else "local", "offers": len(cands)}
        if dropped:
            return {"ok": False, "reason": "No DHCPOFFERS received: " + dropped[0]}
        if relay_fail:
            return {"ok": False, "reason": relay_fail}
        return {"ok": False, "reason": "No DHCPOFFERS received: no DHCP server on this segment and no router relays DHCP (no ip helper-address on the gateway)"}

    def dhcp_free_addresses(self, srv: str, pool: dict, client: str | None = None) -> list[str]:
        """Addresses a pool could still hand out (excluded ranges, the gateway, interface addresses and live bindings are not available)."""
        used = {i["ip"] for dn, d in self.devs.items() if dn != client for i in d["ifaces"].values() if i["ip"]}
        taken = {v["ip"] for k, v in self.s["leases"].items() if k != client}
        net = ipaddress.IPv4Network(pool["network"], strict=False)
        excl: list[tuple] = []
        for a, b in list(pool.get("excluded", [])) + list(self.devs[srv].get("dhcp_excluded", [])):
            excl.append((ipaddress.IPv4Address(a), ipaddress.IPv4Address(b)))
        if pool.get("range"):
            lo, hi = ipaddress.IPv4Address(pool["range"][0]), ipaddress.IPv4Address(pool["range"][1])
            cands = (ipaddress.IPv4Address(x) for x in range(int(lo), int(hi) + 1))
        else:
            cands = net.hosts()
        out = []
        for a in cands:
            if str(a) in used or str(a) in taken or any(lo_ <= a <= hi_ for lo_, hi_ in excl):
                continue
            if pool.get("gw") and str(a) == pool["gw"]:
                continue
            out.append(str(a))
        return out

    def _lease_from(self, srv: str, pool: dict, client: str) -> dict:
        free = self.dhcp_free_addresses(srv, pool, client)
        pick = free[0] if free else None
        net = ipaddress.IPv4Network(pool["network"], strict=False)
        return {"ip": pick, "plen": net.prefixlen, "gw": pool.get("gw"), "dns": list(pool.get("dns", [])), "search": list(pool.get("search", [])),
                "server": self.owner_ips(srv)[0][1] if self.owner_ips(srv) else "", "server_dev": srv}

    def resolve(self, dev: str, name: str) -> dict:
        """Resolver behaviour: (ip) literal, or search-domain expansion, then each nameserver in order."""
        if ip_ok(name):
            return {"ok": True, "ip": name, "server": None, "tried": []}
        d = self.devs[dev]
        rc = d["resolv"]
        if name.endswith("."):
            cands = [name[:-1]]
        elif "." in name:
            cands = [name] + [f"{name}.{x}" for x in rc["search"]]
        else:
            cands = [f"{name}.{x}" for x in rc["search"]] + [name]
        tried, answered = [], False
        for ns in rc["nameservers"]:
            tr = self.trace(dev, ns, "udp", dport=53, sport=53001)
            if not tr["ok"]:
                tried.append((ns, f"no answer ({tr['reason']})"))
                continue
            srv = tr["dst_dev"]
            back = self.trace(srv, tr["src_ip"], "udp", dport=53001, src_ip=ns, sess=tr["sess"], reply=True)
            if not back["ok"]:
                tried.append((ns, f"query delivered, answer lost ({back['reason']})"))
                continue
            sd = self.devs[srv]
            if not any(str(x) in ("53", "dns") for x in sd["services"]):
                tried.append((ns, "connection refused (nothing listens on port 53)"))
                continue
            answered = True
            for c in cands:
                rec = sd["dns_records"].get(c.lower())
                if rec:
                    return {"ok": True, "ip": rec, "server": ns, "name": c, "tried": tried}
            tried.append((ns, "NXDOMAIN"))
            return {"ok": False, "ip": None, "server": ns, "reason": "NXDOMAIN", "tried": tried, "name": cands[0] if cands else name}
        return {"ok": False, "ip": None, "server": None, "reason": "timeout" if not answered else "NXDOMAIN", "tried": tried, "name": name}

    # -- analysis helpers shared by labs --------------------------------------
    def path_devices(self, tr: dict, src: str) -> list[str]:
        return [src] + [h["dev"] for h in tr["hops"]]

    def convergence(self) -> dict:
        return {"ospf": self.ospf_adjacencies(), "bgp": self.bgp_sessions(), "storm": self.l2_loop_domains()}


def converge(state: dict) -> list[str]:
    """Apply the effects that persist on devices: err-disable (BPDU guard, port security, EtherChannel misconfig), sticky MAC learning,
    VTP advertisements, and the HSRP/OSPF-DR election history. Returns log lines for the learner."""
    msgs: list[str] = []
    for _ in range(8):
        net = Net(state)
        changed = False
        for d, p in net.bpdu_guard_hits():
            net.ifc(d, p)["errdisabled"] = True
            changed = True
            msgs.append(f"%PM-4-ERR_DISABLE: bpduguard error detected on {full_if(p)}, putting {full_if(p)} in err-disable state ({d})")
        for dn, dv in net.devs.items():
            if dv["kind"] != "switch":
                continue
            for p, ifc in dv["ifaces"].items():
                ps = ifc.get("psec")
                if ps and ifc["mode"] == "access" and ps.get("sticky"):
                    for m in net.macs_behind(dn, p):
                        if m not in ps["macs"] and len(ps["macs"]) < int(ps.get("max", 1)):
                            ps["macs"].append(m)
                            changed = True
                if ps and ifc["mode"] == "access" and not ifc["errdisabled"] and ifc["admin_up"] and net.link_state(dn, p)["up"]:
                    st = net.psec_state(dn, p)
                    if st["violating"] and st["violation"] == "shutdown":
                        ifc["errdisabled"] = True
                        changed = True
                        msgs.append(f"%PORT_SECURITY-2-PSECURE_VIOLATION: Security violation occurred, caused by MAC address {fmt_mac(st['bad'][0])} on port {full_if(p)} ({dn}).")
                        msgs.append(f"%PM-4-ERR_DISABLE: psecure-violation error detected on {full_if(p)}, putting {full_if(p)} in err-disable state ({dn})")
                if ifc.get("channel") and not ifc["errdisabled"] and ifc["admin_up"] and ifc.get("chmode") == "on":
                    if net.channel_pair_state(dn, p)["state"] == "misconfig":
                        ifc["errdisabled"] = True
                        changed = True
                        msgs.append(f"%PM-4-ERR_DISABLE: channel-misconfig (STP) error detected on Po{ifc['channel']}, putting {full_if(p)} in err-disable state ({dn})")
        if net.vtp_sync():
            changed = True
            msgs.append("%SW_VLAN-6-VTP_DOMAIN: VTP advertisement received: the VLAN database was replaced by a higher configuration revision")
        if not changed:
            break
    net = Net(state)
    state["hsrp_last"] = {st["pid"]: st["active"] for st in net.hsrp_state().values()}
    net.ospf_adjacencies()
    state["ospf_dr_last"] = {k: {"dr": v["dr"], "bdr": v["bdr"]} for k, v in getattr(net, "_dr_info", {}).items()}
    return msgs


def fmt_mac(mac: str) -> str:
    h = mac.replace(":", "")
    return f"{h[0:4]}.{h[4:8]}.{h[8:12]}"

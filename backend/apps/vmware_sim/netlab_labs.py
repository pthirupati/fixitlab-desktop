"""Graded networking labs: the registry and the predicates every lab family shares.

A lab builds its own small network (`netlab_model` devices, cables, VLANs, routing, ACLs...) with the fault already in
the device configuration. It is graded only on what the model computes from that state: pings, TCP sessions, path
taken, OSPF/BGP session state, STP roles and the configuration itself. A workaround that makes a ping pass for the wrong
reason (permit any any, removing the ACL, a default route over the wrong link, a static route instead of an adjacency)
fails a constraint. There are no one-click fixes: every change is a command typed on a device console.
"""

from __future__ import annotations

import copy
import ipaddress

from . import graded_labs
from . import netlab_boot as boot
from . import netlab_model as nm
from .netlab_model import Net

LABS = graded_labs.LabSet("netlab", families=("netlab_labs_a", "netlab_labs_b", "netlab_labs_c", "netlab_labs_d", "netlab_labs_e", "netlab_labs_f", "netlab_labs_practice"))
GRADED_REFUSAL = graded_labs.GRADED_REFUSAL

NET_LIMITS = [
    "A deterministic model of a small network, not real devices: only the IOS and Linux commands listed by `?` / `help` exist and anything "
    "else says it is not modelled. Timing, queues, hardware limits and vendor quirks are not modelled; nothing was compared with real gear.",
]


# ---------------------------------------------------------------------------
# predicate helpers
# ---------------------------------------------------------------------------

def net(state: dict) -> Net:
    return Net(state)


def ping_ok(src: str, dst: str, label: str | None = None, **kw):
    def pred(state: dict):
        r = Net(state).ping(src, dst, **kw)
        return r["ok"], f"{label or src + ' -> ' + dst}: {r['reason'] or r['kind']}"
    return pred


def tcp_ok(src: str, dst: str, port: int, bulk: bool = False, label: str | None = None):
    def pred(state: dict):
        r = Net(state).tcp(src, dst, port, bulk=bulk)
        return r["ok"], f"{label or src + ' -> ' + dst + ':' + str(port)}: {r['reason'] or r['kind']}"
    return pred


def all_of(*preds, first_only: bool = True):
    def pred(state: dict):
        for p in preds:
            ok, why = p(state)
            if not ok:
                return False, why
        return True, ""
    return pred


def not_reachable(src: str, dst: str, label: str, port: int | None = None):
    """Isolation that must still hold: the probe must FAIL."""
    def pred(state: dict):
        n = Net(state)
        r = n.tcp(src, dst, port) if port else n.ping(src, dst)
        return (not r["ok"]), f"{label} became reachable: the policy that blocked it has been weakened"
    return pred


def dev(state: dict, name: str) -> dict:
    return state["devices"][name]


def ifc(state: dict, d: str, i: str) -> dict:
    return state["devices"][d]["ifaces"][i]


def default_via(state: dict, d: str) -> str | None:
    rt = Net(state).lookup(d, "0.0.0.0")
    return rt["via"] if rt and rt["prefix"].prefixlen == 0 else None


def has_route(state: dict, d: str, prefix: str, via: str, ad: int | None = None) -> bool:
    pfx = str(ipaddress.IPv4Network(prefix, strict=False))
    for r in state["devices"][d]["routes"]:
        if r["prefix"] == pfx and r["via"] == via and (ad is None or r.get("ad", 1) == ad):
            return True
    return False


def baseline_same(state: dict, d: str, *keys: str):
    """Collateral damage check: these parts of a device are exactly as the lab planted them."""
    base = state.get("baseline", {}).get(d)

    def sig(x):
        out = {}
        for k in keys:
            if k == "ifaces":
                out[k] = {n: {f: v for f, v in i.items() if f in ("ip", "plen", "admin_up", "mtu", "vlan", "mode", "allowed", "native")}
                          for n, i in x["ifaces"].items()}
            else:
                out[k] = x.get(k)
        return out
    return base is not None and sig(base) == sig(state["devices"][d])


def no_static_routes(state: dict, *devs: str) -> tuple[bool, str]:
    for d in devs:
        if state["devices"][d]["routes"]:
            return False, f"{d} has static routes configured: the routes must be learned from the routing protocol, not hard-coded"
    return True, ""


def _covers(a: str, b: str) -> bool:
    if a == "any":
        return True
    if b == "any":
        return False
    return ipaddress.IPv4Network(b, strict=False).subnet_of(ipaddress.IPv4Network(a, strict=False))


def shadowed(state: dict, d: str, acl: str) -> list[tuple[int, int]]:
    """(later_seq, earlier_seq): a later entry that an earlier entry of the OPPOSITE action fully covers, so it can never match."""
    entries = sorted(state["devices"][d]["acls"].get(acl, []), key=lambda e: e["seq"])
    out = []
    for j, e in enumerate(entries):
        for f in entries[:j]:
            if f["action"] == e["action"]:
                continue
            if f["proto"] != "ip" and f["proto"] != e["proto"]:
                continue
            if not (_covers(f["src"], e["src"]) and _covers(f["dst"], e["dst"])):
                continue
            if f["dport"] is not None and f["dport"] != e["dport"]:
                continue
            if f["sport"] is not None and f["sport"] != e["sport"]:
                continue
            if f["icmp_type"] and f["icmp_type"] != e["icmp_type"]:
                continue
            out.append((e["seq"], f["seq"]))
            break
    return out


def path_uses(tr: dict, src: str, *devs: str) -> bool:
    seen = [src] + [h["dev"] for h in tr["hops"]]
    return all(x in seen for x in devs)


def path_avoids(tr: dict, src: str, *devs: str) -> bool:
    seen = [src] + [h["dev"] for h in tr["hops"]]
    return not any(x in seen for x in devs)


def layout(state: dict, **pos: tuple[int, int]) -> None:
    state["layout"] = {k: list(v) for k, v in pos.items()}


def finish(state: dict, console: str) -> None:
    """Planted state is the learner's starting point: converge, snapshot the baseline, forget any setup-time log."""
    nm.converge(state)
    state["console"] = console
    state["cli"] = {}
    state["counters"] = state.get("counters", {})
    state["baseline"] = copy.deepcopy(state["devices"])
    state["log"] = {}
    boot.snapshot_all(state)


# ---------------------------------------------------------------------------
# predicates added with the curriculum extension
# ---------------------------------------------------------------------------

def whatif(mutate, pred, label: str = ""):
    """Evaluate `pred` on a COPY of the lab where `mutate(copy)` has happened (a link cut, a router rebooted...). The learner's real state is
    never touched; this is how a lab proves a fix survives a failure, not just works today."""
    def p(state: dict):
        s2 = copy.deepcopy(state)
        mutate(s2)
        nm.converge(s2)
        ok, why = pred(s2)
        return ok, (f"{label}: {why}" if label and not ok else why)
    return p


def shut(dev: str, *ifaces: str):
    def m(state: dict) -> None:
        for i in ifaces:
            state["devices"][dev]["ifaces"][i]["admin_up"] = False
    return m


def after_reload(pred, *devs: str, label: str = "after a reload"):
    """`pred` evaluated after these devices reboot from their STARTUP configuration (unsaved changes are gone)."""
    def p(state: dict):
        s2 = copy.deepcopy(state)
        for d in devs:
            boot.reload_device(s2, d)
        ok, why = pred(s2)
        return ok, (f"{label}: {why} (the fix is in the running-config only: copy running-config startup-config)" if not ok else "")
    return p


def ospf_full(a: str, b: str):
    def p(state: dict):
        n = Net(state)
        for r in n.ospf_adjacencies():
            if {r["a"][0], r["b"][0]} == {a, b} and r["state"] == "FULL":
                return True, ""
        rs = [r for r in n.ospf_adjacencies() if {r["a"][0], r["b"][0]} == {a, b}]
        return False, f"OSPF {a}<->{b}: " + (f"{rs[0]['state']} ({rs[0]['reason']})" if rs else "no neighbour seen on a shared segment")
    return p


def bgp_established(dev: str, neighbor: str):
    def p(state: dict):
        for s in Net(state).bgp_sessions():
            if s["dev"] == dev and s["neighbor"] == neighbor:
                return s["state"] == "Established", f"BGP {dev} -> {neighbor}: {s['state']} ({s['reason']})"
        return False, f"{dev} has no BGP neighbour {neighbor}"
    return p


def route_via(dev: str, prefix: str, nexthop: str | None = None, src: str | None = None):
    def p(state: dict):
        n = Net(state)
        pfx = ipaddress.IPv4Network(prefix, strict=False)
        for r in n.rib(dev):
            if r["prefix"] == pfx and (nexthop is None or r["via"] == nexthop) and (src is None or r["src"] == src):
                return True, ""
        return False, f"{dev} has no {'%s ' % src if src else ''}route to {prefix}" + (f" via {nexthop}" if nexthop else "")
    return p


def trace_via(src: str, dst: str, via_dev: str, label: str = "", avoid: str | None = None):
    """The packet src -> dst must succeed AND traverse via_dev (and not avoid)."""
    def p(state: dict):
        n = Net(state)
        r = n.ping(src, dst)
        if not r["ok"]:
            return False, f"{label or src + ' -> ' + dst}: {r['reason'] or r['kind']}"
        seen = [src] + [h["dev"] for h in r["fwd"]["hops"]]
        if via_dev not in seen:
            return False, f"{label or src + ' -> ' + dst} works but does not use {via_dev}: path {' > '.join(seen)}"
        if avoid and avoid in seen:
            return False, f"{label or src + ' -> ' + dst} still goes through {avoid}: path {' > '.join(seen)}"
        return True, ""
    return p


def cfg(state: dict, dev: str, *path):
    x = state["devices"][dev]
    for k in path:
        x = x.get(k) if isinstance(x, dict) else None
        if x is None:
            return None
    return x


def ospf_setup(dev: dict, networks: list[tuple[str, str]], **kw) -> None:
    """Plant an OSPF process (pid 1) with `network` statements [(prefix, area)] on a router."""
    cfgd = {"pid": 1, "router_id": None, "networks": [{"prefix": p, "area": a} for p, a in networks], "passive": [], "passive_default": False,
            "active": [], "area_auth": {}}
    cfgd.update(kw)
    dev["ospf"] = cfgd


def bgp_setup(dev: dict, asn: int, neighbors: list[dict], networks: list[str] | None = None) -> None:
    """Plant a BGP process: neighbors [{'ip', 'remote_as', ...optional route_map_in, prefix_list_in, next_hop_self, password, update_source...}]."""
    nbs = []
    for n in neighbors:
        d = {"ip": None, "remote_as": None, "password": None, "update_source": None, "multihop": 1, "shutdown": False}
        d.update(n)
        nbs.append(d)
    dev["bgp"] = {"asn": asn, "neighbors": nbs, "networks": list(networks or [])}

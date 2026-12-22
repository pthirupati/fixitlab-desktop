"""Network / optical / provisioning labs on the DCIM twin: switch ports and uplinks, VLANs, BGP transit, fibre trunks,
PXE/MAAS bare-metal provisioning and the storage-network path.

The base engine's ping, traceroute and iperf only look at the host string. In a graded lab this module installs
`datacenter_labs.NET_PROBE`, which answers from the live fabric state instead: a server is reachable from the NOC when
a chain of up links (a fibre-backed link also needs its trunk in budget) joins the NOC switch to a switch whose access
port for that server is up, carries the server's VLAN, and the server itself is powered with its data cables seated.

Every lab is graded on state, never on the legacy `broken` flag. What the learner looked at (CLI `show` output,
traceroutes, failed PXE attempts) is kept in `state["net_evidence"]`, so a task can demand real diagnosis even where a
one-click control such as "Restore BGP" exists. Each lab ends with a proof that is computed from the fabric.
"""

from __future__ import annotations

import re

from . import datacenter_labs as dl

NOC_SWITCH = "sw-agg-01"
CORE, AGG, TOR, IB = "sw-core-01", "sw-agg-01", "sw-tor-01", "sw-ib-01"

# A fibre-backed link is only usable while its MPO trunk is in the optical plant and inside the loss budget.
TRUNK_FOR = {frozenset((TOR, CORE)): "TRK-MPO-02", frozenset((IB, AGG)): "TRK-MPO-03"}
LINK_LOSS_BUDGET_DB = 3.0
CLEAN_SPAN_DB = 1.5

DATA_IP = {
    "srv-r01-u12": "10.10.1.12", "srv-r01-u14": "10.10.1.14", "srv-r02-u10": "10.20.2.10", "srv-r03-u08": "10.30.3.8",
    "srv-r04-u06": "10.20.4.6", "srv-r05-u10": "10.10.5.10", "srv-r06-u08": "10.10.6.8",
}
EXPECT_VLAN = {"srv-r01-u12": 10, "srv-r01-u14": 10, "srv-r02-u10": 20, "srv-r03-u08": 30, "srv-r04-u06": 20}
EXTERNAL = {"10.99.0.10": "dr-site", "dr-site": "dr-site"}
SWITCH_IP = {CORE: "10.0.0.11", AGG: "10.0.0.12", TOR: "10.0.0.15", IB: "10.0.0.14", "sw-edge-01": "10.0.0.13",
             "sw-spine-01": "10.0.0.16"}

WEB1, WEB2, DB1, GPU1, STOR1, EDGE1 = ("srv-r01-u12", "srv-r01-u14", "srv-r02-u10", "srv-r03-u08", "srv-r04-u06",
                                       "srv-r06-u08")

LIM_COMMON = ("A model of switch ports, trunks and protocols, not packet-level networking: reachability is computed from "
              "link, VLAN, trunk and protocol state; ping, traceroute and iperf are sourced from the NOC and give "
              "modelled results, and no real routing protocol runs.")


# ── state access ────────────────────────────────────────────────────────────

def _switch(state: dict, sw_id: str) -> dict:
    return next((s for s in (state.get("network") or {}).get("switches") or [] if s.get("id") == sw_id), {})


def _port(state: dict, sw_id: str, n: int) -> dict:
    return next((p for p in _switch(state, sw_id).get("ports") or [] if p.get("port") == n), {})


def _name(state: dict, sw_id: str) -> str:
    return _switch(state, sw_id).get("hostname") or sw_id


def _trunk(state: dict, trunk_id: str) -> dict:
    return next((t for t in (state.get("optical") or {}).get("trunks") or [] if t.get("id") == trunk_id), {})


def _srv(state: dict, sid: str) -> dict:
    return dl.server(state, sid)


def _host(state: dict, sid: str) -> str:
    return _srv(state, sid).get("hostname") or sid


# ── fabric model: link state, reachability, traceroute ─────────────────────

def _links_between(state: dict, a: str, b: str) -> list[dict]:
    return [p for p in _switch(state, a).get("ports") or [] if p.get("connected_to") == b] + \
           [p for p in _switch(state, b).get("ports") or [] if p.get("connected_to") == a]


def _link_state(state: dict, a: str, b: str) -> tuple[bool, str]:
    ports = _links_between(state, a, b)
    if not ports:
        return False, f"no cable between {_name(state, a)} and {_name(state, b)}"
    for sw_id, other in ((a, b), (b, a)):
        for p in _switch(state, sw_id).get("ports") or []:
            if p.get("connected_to") == other and p.get("status") != "up":
                return False, f"{_name(state, sw_id)} port {p['port']} (link to {_name(state, other)}) is down"
    trunk_id = TRUNK_FOR.get(frozenset((a, b)))
    if trunk_id:
        tr = _trunk(state, trunk_id)
        if tr.get("status") != "ok" or float(tr.get("loss_db") or 0) > LINK_LOSS_BUDGET_DB:
            return False, f"fibre trunk {trunk_id} between {_name(state, a)} and {_name(state, b)} has no usable light ({tr.get('status')})"
    return True, ""


def _adjacent(state: dict) -> dict[str, set[str]]:
    ids = {s["id"] for s in (state.get("network") or {}).get("switches") or []}
    adj: dict[str, set[str]] = {i: set() for i in ids}
    for sw in (state.get("network") or {}).get("switches") or []:
        for p in sw.get("ports") or []:
            peer = p.get("connected_to")
            if peer in ids:
                adj[sw["id"]].add(peer)
                adj[peer].add(sw["id"])
    return adj


def _chain(state: dict, dst: str) -> list[str]:
    """Shortest cabled chain of switches from the NOC switch to `dst`, ignoring link state ([] when not cabled)."""
    adj = _adjacent(state)
    prev = {NOC_SWITCH: None}
    queue = [NOC_SWITCH]
    while queue:
        cur = queue.pop(0)
        for nxt in sorted(adj.get(cur, ())):
            if nxt not in prev:
                prev[nxt] = cur
                queue.append(nxt)
    if dst not in prev:
        return []
    out, cur = [], dst
    while cur is not None:
        out.append(cur)
        cur = prev[cur]
    return out[::-1]


def _live(state: dict) -> set[str]:
    """Switches the NOC can reach over up links."""
    adj = _adjacent(state)
    seen = {NOC_SWITCH}
    queue = [NOC_SWITCH]
    while queue:
        cur = queue.pop(0)
        for nxt in adj.get(cur, ()):
            if nxt not in seen and _link_state(state, cur, nxt)[0]:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def _homes(state: dict, sid: str) -> list[tuple[str, dict]]:
    return [(sw["id"], p) for sw in (state.get("network") or {}).get("switches") or []
            for p in sw.get("ports") or [] if p.get("connected_to") == sid]


def _server_up(state: dict, sid: str) -> tuple[bool, str]:
    srv = _srv(state, sid)
    if not srv:
        return False, f"{sid} is not in the inventory"
    if srv.get("power_state") != "on":
        return False, f"{_host(state, sid)} is powered off"
    cables = [c for c in (srv.get("hardware") or {}).get("cables") or [] if str(c.get("port", "")).startswith("eth")]
    if any(c.get("status") != "seated" for c in cables):
        return False, f"a data cable on {_host(state, sid)} is not seated"
    return True, ""


def reach_server(state: dict, sid: str) -> tuple[bool, str]:
    """(reachable from the NOC, why not)."""
    up, why = _server_up(state, sid)
    if not up:
        return False, why
    homes = _homes(state, sid)
    if not homes:
        return False, f"{_host(state, sid)} is not cabled to any switch port"
    live = _live(state)
    first_why = ""
    for sw_id, p in homes:
        if sw_id not in live:
            first_why = first_why or f"{_name(state, sw_id)} is cut off from the NOC"
            continue
        if p.get("status") != "up":
            first_why = first_why or f"{_name(state, sw_id)} port {p['port']} to {_host(state, sid)} is down"
            continue
        want = EXPECT_VLAN.get(sid)
        if want is not None and p.get("vlan") != want:
            first_why = first_why or (f"{_name(state, sw_id)} port {p['port']} puts {_host(state, sid)} in VLAN "
                                      f"{p.get('vlan')}, but its subnet is on VLAN {want}")
            continue
        return True, ""
    return False, first_why or f"{_host(state, sid)} has no working path"


def _bgp_ok(state: dict) -> tuple[bool, str]:
    bgp = (_switch(state, AGG).get("protocols") or {}).get("bgp") or {}
    if str(bgp.get("status")).lower() != "up" or int(bgp.get("established") or 0) < 1:
        return False, f"{_name(state, AGG)} BGP session to the transit provider is {bgp.get('status')} ({bgp.get('established')} established)"
    return True, ""


def reach_external(state: dict) -> tuple[bool, str]:
    up = _port(state, AGG, 2)
    if up.get("status") != "up":
        return False, f"{_name(state, AGG)} port 2 (transit uplink to internet-edge) is down"
    return _bgp_ok(state)


def _resolve(state: dict, host: str) -> tuple[str, str] | None:
    """('server', id) | ('ext', name) | None for a hostname, id or IP the model knows."""
    h = (host or "").strip().lower()
    for s in state.get("servers") or []:
        if h in (s["id"].lower(), (s.get("hostname") or "").lower(), (s.get("data_ip") or "").lower(),
                 DATA_IP.get(s["id"], "").lower()):
            return "server", s["id"]
    if h in EXTERNAL:
        return "ext", EXTERNAL[h]
    return None


def _timeout_lines(host: str) -> list[str]:
    return [f"PING {host}", "Request timeout for icmp_seq 1", "Request timeout for icmp_seq 2",
            "--- ping statistics ---", "4 packets transmitted, 0 received, 100% packet loss"]


def _hop_lines(hops: list[dict]) -> list[str]:
    out = []
    for h in hops:
        if h.get("rtt_ms") is None:
            out.append(f"{h['hop']}  * * *  {h.get('note', 'request timed out')}")
        else:
            out.append(f"{h['hop']}  {h['host']} ({h['ip']})  {h['rtt_ms']} ms{h.get('note', '')}")
    return out


def _trace(state: dict, kind: str, target: str, host: str) -> dict:
    hops = [{"hop": 1, "host": "noc-gw", "ip": "10.0.0.1", "rtt_ms": 0.3}]

    def add(name: str, ip: str, rtt: float | None, note: str = "") -> None:
        hops.append({"hop": len(hops) + 1, "host": name, "ip": ip, "rtt_ms": rtt, "note": note})

    if kind == "ext":
        add(_name(state, AGG), SWITCH_IP[AGG], 0.8)
        link = _port(state, AGG, 2)
        if link.get("status") != "up":
            add("*", "*", None, "request timed out")
            ok = False
        else:
            add("internet-edge", "203.0.113.1", 4.2)
            bgp_ok = _bgp_ok(state)[0]
            if not bgp_ok:
                hops[-1]["note"] = "  !N (no route to 10.99.0.0/16)"
                ok = False
            else:
                add("dr-site", "10.99.0.10", 9.8)
                ok = True
    else:
        ok_srv, why = reach_server(state, target)
        homes = _homes(state, target)
        chain: list[str] = []
        for sw_id, _p in homes:
            cand = _chain(state, sw_id)
            if cand and (not chain or len(cand) < len(chain)):
                chain = cand
        stopped = False
        for i, sw_id in enumerate(chain):
            if i > 0 and not _link_state(state, chain[i - 1], sw_id)[0]:
                add("*", "*", None, "request timed out")
                stopped = True
                break
            add(_name(state, sw_id), SWITCH_IP.get(sw_id, _switch(state, sw_id).get("mgmt_ip", "10.0.0.9")), round(0.5 + i * 0.4, 1))
        if not chain:
            add("*", "*", None, "request timed out")
            stopped = True
        if not stopped:
            if ok_srv:
                add(_host(state, target), _srv(state, target).get("data_ip") or DATA_IP.get(target, "10.0.0.50"), round(1.4 + len(hops) * 0.3, 1))
            else:
                add("*", "*", None, "request timed out")
        ok = ok_srv
    lines = _hop_lines(hops)
    if not ok:
        lines.append(f"traceroute: {host} is unreachable beyond hop {max((h['hop'] for h in hops if h.get('rtt_ms') is not None), default=0)}")
    return {"hops": hops, "lines": lines, "ok": ok}


def probe(state: dict, kind: str, target: str, **kw):
    """Installed as datacenter_labs.NET_PROBE; only answers for hosts the fabric model knows."""
    if kind == "iperf":
        dst, src = _resolve(state, target), _resolve(state, kw.get("src") or "")
        if not dst or dst[0] != "server":
            return None
        ok = reach_server(state, dst[1])[0] and (not src or src[0] != "server" or reach_server(state, src[1])[0])
        return {"gbps": 9.41 if ok else 0.0, "retransmits": 2 if ok else 0, "ok": ok, "target": dst[1]}
    res = _resolve(state, target)
    if not res:
        return None
    if kind == "ping":
        ok = reach_server(state, res[1])[0] if res[0] == "server" else reach_external(state)[0]
        if ok:
            lines = [f"PING {target} (56 data bytes)",
                     *[f"64 bytes from {target}: icmp_seq={i + 1} ttl=62 time={0.9 + i * 0.1:.2f} ms" for i in range(4)],
                     f"--- {target} ping statistics ---", "4 packets transmitted, 4 received, 0% packet loss"]
        else:
            lines = _timeout_lines(target)
        return {"lines": lines, "ok": ok, "target": res[1]}
    if kind == "trace":
        t = _trace(state, res[0], res[1], target)
        return {**t, "target": res[1]}
    return None


dl.NET_PROBE = probe


# ── evidence: what the learner actually looked at ───────────────────────────

def _evidence(state: dict, kind: str, target: str | None = None) -> list[dict]:
    return [e for e in state.get("net_evidence") or [] if e.get("kind") == kind and (target is None or e.get("target") == target)]


def saw_cli(state: dict, sw_id: str, pattern: str, prefix: str = "show") -> bool:
    for e in _evidence(state, "cli", sw_id):
        if str(e.get("cmd") or "").strip().lower().startswith(prefix) and \
                re.search(pattern, "\n".join(e.get("out") or []), re.M | re.I):
            return True
    return False


def traced_unreached(state: dict, sid: str) -> bool:
    return any(not e.get("ok") for e in _evidence(state, "trace", sid))


def pinged_ok(state: dict, sid: str) -> bool:
    return any(e.get("ok") for e in _evidence(state, "ping", sid))


# ── baseline + collateral-damage check ──────────────────────────────────────

def _snapshot(state: dict) -> dict:
    net = state.get("network") or {}
    ports, protos = {}, {}
    for sw in net.get("switches") or []:
        for p in sw.get("ports") or []:
            ports[f"{sw['id']}|{p['port']}"] = [p.get("status"), p.get("vlan"), p.get("connected_to")]
        pr = sw.get("protocols") or {}
        protos[sw["id"]] = {"bgp": (pr.get("bgp") or {}).get("status"), "ospf": (pr.get("ospf") or {}).get("status"),
                            "stp": (pr.get("stp") or {}).get("status"), "evpn": (pr.get("evpn") or {}).get("status"),
                            "mpls": (pr.get("mpls") or {}).get("enabled"), "vxlan": (pr.get("vxlan") or {}).get("enabled")}
    trunks = {t["id"]: [t.get("status"), t.get("loss_db")] for t in (state.get("optical") or {}).get("trunks") or []}
    carriers = {c["id"]: c.get("status") for c in ((state.get("optical") or {}).get("fef") or {}).get("carriers") or []}
    maas = {m["id"]: [m.get("status"), m.get("os")] for m in (state.get("pxe_maas") or {}).get("machines") or []}
    storage = {}
    for s in state.get("servers") or []:
        st = s.get("storage_stack") or {}
        storage[s["id"]] = {"luns": {l["id"]: l.get("mapped") for l in (st.get("san") or {}).get("luns") or []},
                            "exports": [e.get("path") for e in (st.get("nas") or {}).get("exports") or []],
                            "mode": st.get("mode"),
                            "bays": {b["id"]: b.get("status") for b in st.get("local_bays") or []}}
    return {"ports": ports, "protos": protos, "trunks": trunks, "carriers": carriers, "maas": maas, "storage": storage,
            "on": [s["id"] for s in state.get("servers") or [] if s.get("power_state") == "on"]}


def _label_port(state: dict, key: str) -> str:
    sw_id, n = key.split("|")
    return f"{_name(state, sw_id)} port {n}"


def collateral(state: dict, *, ports=(), protocols=(), trunks=(), carriers=False, maas=(), storage=(), servers=()) -> tuple[bool, str]:
    """Nothing outside the faulted equipment may have changed. `ports` are 'sw-id|n' keys the lab is allowed to touch."""
    base = state.get("lab_baseline")
    if not base:
        return False, "lab baseline missing"
    now = _snapshot(state)
    for key, was in base["ports"].items():
        if key in ports:
            continue
        if now["ports"].get(key) != was:
            return False, (f"{_label_port(state, key)} was changed ({was[0]}/VLAN {was[1]} -> {now['ports'].get(key, ['gone'])[0]}/"
                           f"VLAN {(now['ports'].get(key) or [0, None])[1]}) — only the faulted ports may be touched")
    for sw_id, was in base["protos"].items():
        if sw_id in protocols:
            continue
        if now["protos"].get(sw_id) != was:
            return False, f"routing or overlay state on {_name(state, sw_id)} was changed — do not reset protocols you did not diagnose"
    for tid, was in base["trunks"].items():
        if tid not in trunks and now["trunks"].get(tid) != was:
            return False, f"fibre trunk {tid} was changed ({was[0]} -> {now['trunks'].get(tid, ['gone'])[0]}) — it was not part of the fault"
    if not carriers and now["carriers"] != base["carriers"]:
        return False, "a carrier circuit at the fibre entrance was changed — it was not part of the fault"
    for mid, was in base["maas"].items():
        if mid not in maas and now["maas"].get(mid) != was:
            return False, f"MAAS machine {mid} was changed ({was[0]} -> {now['maas'].get(mid, ['gone'])[0]}) — only the new server may be provisioned"
    for sid, was in base["storage"].items():
        if sid not in storage and now["storage"].get(sid) != was:
            return False, f"the storage configuration of {_host(state, sid)} was changed — it was not part of the fault"
    for sid in base["on"]:
        if sid not in servers and sid not in now["on"]:
            return False, f"{_host(state, sid)} was powered down — only the faulted equipment may be touched"
    return True, ""


# ── shared setup ────────────────────────────────────────────────────────────

def _clean_floor(state: dict) -> None:
    """The base twin ships with an unrelated PSU and GPU fault; these labs start from a healthy server floor."""
    for srv in state.get("servers") or []:
        for k in list(srv.get("components") or {}):
            srv["components"][k] = "healthy"
        for p in (srv.get("hardware") or {}).get("psus") or []:
            p["status"] = "healthy"
        srv["power_state"] = "on"
        if srv.get("bmc"):
            srv["bmc"]["power"] = "on"
        if srv["id"] in DATA_IP:
            srv["data_ip"] = DATA_IP[srv["id"]]


def _set_port(state: dict, sw_id: str, n: int, **kw) -> None:
    p = _port(state, sw_id, n)
    p.update(kw)
    if kw.get("status") == "down":
        p.update(blink=False, rx_pps=0, tx_pps=0, util_pct=0, latency_us=None)


def _common(state: dict) -> None:
    from .datacenter_facility_ops import build_optical
    from .datacenter_network_storage import enrich_network
    from .datacenter_plant_provision import build_pxe_maas
    _clean_floor(state)
    net = state.setdefault("network", {})
    enrich_network(net)
    # db-prod-01 is single-homed behind the ToR and gpu-node-01 behind the IB leaf in these labs.
    for n in (3, 4):
        _set_port(state, CORE, n, status="down", vlan=None, connected_to=None)
    state["optical"] = build_optical()
    state["pxe_maas"] = build_pxe_maas(state.get("servers") or [])
    state["net_evidence"], state["net_evidence_seq"] = [], 0


def _finish(state: dict) -> None:
    for sw in (state.get("network") or {}).get("switches") or []:
        sw.setdefault("protocols", {}).setdefault("vlan", {})["ids"] = sorted({p.get("vlan") for p in sw.get("ports") or [] if p.get("vlan")})
    try:
        from .datacenter_engine import _recompute_facility
        _recompute_facility(state)
    except Exception:  # the power model is decoration for these labs
        pass
    state["lab_baseline"] = _snapshot(state)


def _port_up(state: dict, sw_id: str, n: int, what: str) -> tuple[bool, str]:
    if _port(state, sw_id, n).get("status") != "up":
        return False, f"{_name(state, sw_id)} port {n} ({what}) is still down — bring it up from the switch CLI"
    return True, ""


def _all(*preds):
    def pred(state: dict) -> tuple[bool, str]:
        for p in preds:
            ok, why = p(state)
            if not ok:
                return False, why
        return True, ""
    return pred


def _reach_pred(sid: str, label: str):
    def pred(state: dict) -> tuple[bool, str]:
        ok, why = reach_server(state, sid)
        if not ok:
            return False, f"{label} is still unreachable from the NOC: {why}"
        if not pinged_ok(state, sid):
            return False, f"the fabric now reaches {label}, but you have not proved it: run a ping to {_host(state, sid)} from the NOC"
        return True, ""
    return pred


def _trace_pred(sid: str):
    def pred(state: dict) -> tuple[bool, str]:
        if not traced_unreached(state, sid):
            return False, f"run a traceroute to {_host(state, sid)} and see where the path stops"
        return True, ""
    return pred


# ── Lab 1: ToR uplink down ──────────────────────────────────────────────────

def _tor_setup(state: dict) -> None:
    _common(state)
    _set_port(state, TOR, 1, status="down")
    _finish(state)


def _tor_diag(state: dict) -> tuple[bool, str]:
    if not saw_cli(state, TOR, r"^1\s+down"):
        return False, "read the interface table on tor-sw-01 (show interfaces) and find the port that is down"
    return True, ""


def _tor_link(state: dict) -> tuple[bool, str]:
    return _port_up(state, TOR, 1, "uplink to core-sw-01")


def _tor_others(state: dict) -> tuple[bool, str]:
    return collateral(state, ports={f"{TOR}|1"})


dl.register(
    "dc-net-tor-uplink-down",
    title="db-prod-01 Unreachable: The R09 ToR Lost Its Uplink",
    ticket="db-prod-01 stopped answering from the NOC. It hangs off the tor-sw-01 top-of-rack switch. Find where the path "
           "breaks, restore it from the switch CLI without touching other links, and prove the server answers.",
    setup=_tor_setup,
    tasks=[
        ("trace", "Run a traceroute to db-prod-01 and see where the path stops",
         "Open the MDF network room, use the traceroute tool with db-prod-01 (10.20.2.10) and note the last hop that answers.",
         _trace_pred(DB1)),
        ("diagnose", "Read the interface table on tor-sw-01 and find the down port",
         "In the Switch CLI pick tor-sw-01 and run show interfaces; the uplink to core-sw-01 is the one marked down.", _tor_diag),
        ("uplink", "Bring the ToR uplink to core-sw-01 back up",
         "On tor-sw-01 enter interface Ethernet1 and no shutdown (or: no shutdown 1). Check show interfaces afterwards.", _tor_link),
        ("proof", "Prove db-prod-01 answers from the NOC",
         "Ping db-prod-01 (10.20.2.10) with the traffic tools; the reply comes from the live fabric state.",
         _all(_tor_link, _reach_pred(DB1, "db-prod-01"))),
    ],
    constraints=[_tor_others],
    limitations=[LIM_COMMON, "tor-sw-01 stands in for the R02 rack ToR; db-prod-01 is single-homed behind it in this lab."],
)


# ── Lab 2: fibre trunk cut ──────────────────────────────────────────────────

def _fibre_setup(state: dict) -> None:
    from .datacenter_facility_ops import optical_op
    _common(state)
    optical_op(state["optical"], "cut_fiber", trunk_id="TRK-MPO-03")
    _set_port(state, IB, 2, status="down")  # the uplink dropped on loss of light and stays down until it is bounced
    _finish(state)


def _fibre_locate(state: dict) -> tuple[bool, str]:
    if not (_trunk(state, "TRK-MPO-03").get("otdr") or {}).get("while_cut"):
        return False, "run an OTDR trace on the MPO trunk that feeds the IB leaf while it is still broken, and read the break distance"
    return True, ""


def _fibre_splice(state: dict) -> tuple[bool, str]:
    tr = _trunk(state, "TRK-MPO-03")
    if tr.get("status") != "ok" or float(tr.get("loss_db") or 99) > CLEAN_SPAN_DB:
        return False, f"trunk TRK-MPO-03 is still {tr.get('status')} ({tr.get('loss_db')} dB) — repair or splice it"
    return True, ""


def _fibre_relink(state: dict) -> tuple[bool, str]:
    return _port_up(state, IB, 2, "uplink to agg-sw-01")


def _fibre_verify(state: dict) -> tuple[bool, str]:
    ok, why = _all(_fibre_splice, _fibre_relink)(state)
    if not ok:
        return False, why
    otdr = _trunk(state, "TRK-MPO-03").get("otdr") or {}
    if not otdr.get("clean"):
        return False, "run a second OTDR trace on TRK-MPO-03 to show the repaired span is inside the loss budget"
    return _reach_pred(GPU1, "gpu-node-01")(state)


def _fibre_others(state: dict) -> tuple[bool, str]:
    return collateral(state, ports={f"{IB}|2"}, trunks={"TRK-MPO-03"})


dl.register(
    "dc-net-fibre-trunk-cut",
    title="gpu-node-01 Offline: The MPO Trunk to the IB Leaf Is Cut",
    ticket="gpu-node-01 dropped off the network after a contractor worked in the R10 tray. Its IB leaf reaches the core over "
           "the MDF-to-R10 MPO trunk. Locate the break, repair the span, bring the link back and prove light and connectivity.",
    setup=_fibre_setup,
    tasks=[
        ("trace", "Run a traceroute to gpu-node-01 and see where the path stops",
         "Open the MDF network room, traceroute to gpu-node-01 (10.30.3.8) and note which hop times out.", _trace_pred(GPU1)),
        ("locate", "Locate the break with an OTDR trace on the trunk to the IB leaf",
         "Open the optical plant (fibre entrance, meet-me room or cable room), find the MDF-PP-1 to R10-IB trunk and press OTDR trace.",
         _fibre_locate),
        ("splice", "Repair the cut trunk so the span is back in budget",
         "On the trunk TRK-MPO-03 press Repair / splice and check that the loss reads under 1.5 dB.", _fibre_splice),
        ("relink", "Bounce the IB leaf uplink that dropped on loss of light",
         "On ib-sw-01 run interface Ethernet2 then no shutdown; the port stays down after a flap until it is re-enabled.", _fibre_relink),
        ("verify", "Prove the span is clean and gpu-node-01 answers from the NOC",
         "Run OTDR trace again on TRK-MPO-03 (it should read clean), then ping gpu-node-01 (10.30.3.8).", _fibre_verify),
    ],
    constraints=[_fibre_others],
    limitations=[LIM_COMMON, "Only a cut trunk is modelled; dirty connectors and polarity errors are not, and OTDR distances are "
                             "derived from the trunk length rather than from a measured trace."],
)


# ── Lab 3: VLAN mis-assignment ──────────────────────────────────────────────

def _vlan_setup(state: dict) -> None:
    _common(state)
    _set_port(state, CORE, 1, vlan=99)   # web-prod-01 on a VLAN that does not exist
    _set_port(state, TOR, 2, vlan=10)    # db-prod-01 on the web VLAN
    _finish(state)


def _vlan_diag(state: dict) -> tuple[bool, str]:
    if not saw_cli(state, CORE, r"^1\s+up\s+\S+\s+99\b"):
        return False, "read the interface table on core-sw-01 (show interfaces): web-prod-01's port carries the wrong VLAN"
    if not saw_cli(state, TOR, r"^2\s+up\s+\S+\s+10\b"):
        return False, "read the interface table on tor-sw-01 (show interfaces): db-prod-01's port carries the wrong VLAN"
    return True, ""


def _vlan_web(state: dict) -> tuple[bool, str]:
    v = _port(state, CORE, 1).get("vlan")
    return (True, "") if v == 10 else (False, f"core-sw-01 port 1 (web-prod-01) is in VLAN {v}; the web subnet is VLAN 10")


def _vlan_db(state: dict) -> tuple[bool, str]:
    v = _port(state, TOR, 2).get("vlan")
    return (True, "") if v == 20 else (False, f"tor-sw-01 port 2 (db-prod-01) is in VLAN {v}; the database subnet is VLAN 20")


def _vlan_proof(state: dict) -> tuple[bool, str]:
    ok, why = _all(_vlan_web, _vlan_db)(state)
    if not ok:
        return False, why
    for sid, label in ((WEB1, "web-prod-01"), (DB1, "db-prod-01")):
        ok, why = _reach_pred(sid, label)(state)
        if not ok:
            return False, why
    return True, ""


def _vlan_others(state: dict) -> tuple[bool, str]:
    return collateral(state, ports={f"{CORE}|1", f"{TOR}|2"})


dl.register(
    "dc-net-vlan-isolation",
    title="Two Servers Isolated by Wrong Access VLANs",
    ticket="After a change window web-prod-01 and db-prod-01 both fell off the network although their links are up. "
           "Find the mis-assigned access ports, correct them on the right switches, and prove both answer.",
    setup=_vlan_setup,
    tasks=[
        ("diagnose", "Read the access-port VLANs on core-sw-01 and tor-sw-01",
         "In the Switch CLI run show interfaces on core-sw-01 and again on tor-sw-01 and compare each server port's VLAN "
         "with its subnet (web = 10, database = 20).", _vlan_diag),
        ("web", "Put web-prod-01's port back in VLAN 10",
         "On core-sw-01 run interface Ethernet1 then switchport access vlan 10.", _vlan_web),
        ("db", "Put db-prod-01's port back in VLAN 20",
         "On tor-sw-01 run interface Ethernet2 then switchport access vlan 20.", _vlan_db),
        ("proof", "Prove both servers answer from the NOC",
         "Ping web-prod-01 (10.10.1.12) and db-prod-01 (10.20.2.10) from the traffic tools.", _vlan_proof),
    ],
    constraints=[_vlan_others],
    limitations=[LIM_COMMON, "A port's VLAN must equal the server subnet's VLAN; trunking, native VLANs and spanning tree are not modelled."],
)


# ── Lab 4: BGP transit down ─────────────────────────────────────────────────

def _bgp_setup(state: dict) -> None:
    _common(state)
    _set_port(state, AGG, 2, status="down")
    bgp = _switch(state, AGG)["protocols"]["bgp"]
    bgp["status"] = "Idle"
    bgp["established"] = 0
    _finish(state)


def _bgp_diag(state: dict) -> tuple[bool, str]:
    if not saw_cli(state, AGG, r"idle", "show ip bgp"):
        return False, "run show ip bgp summary on agg-sw-01 and read the state of the transit peering"
    if not saw_cli(state, AGG, r"^2\s+down"):
        return False, "run show interfaces on agg-sw-01 and check the link the BGP session rides on"
    return True, ""


def _bgp_trace(state: dict) -> tuple[bool, str]:
    if not any(not e.get("ok") for e in _evidence(state, "trace", "dr-site")):
        return False, "run a traceroute to the DR site (10.99.0.10) and see where it stops"
    return True, ""


def _bgp_link(state: dict) -> tuple[bool, str]:
    return _port_up(state, AGG, 2, "transit uplink to internet-edge")


def _bgp_session(state: dict) -> tuple[bool, str]:
    return _bgp_ok(state)


def _bgp_proof(state: dict) -> tuple[bool, str]:
    ok, why = _all(_bgp_link, _bgp_session)(state)
    if not ok:
        return False, why
    if not any(e.get("ok") for e in _evidence(state, "ping", "dr-site")):
        return False, "transit looks healthy: prove it by pinging the DR site (10.99.0.10) from the NOC"
    return True, ""


def _bgp_others(state: dict) -> tuple[bool, str]:
    return collateral(state, ports={f"{AGG}|2"}, protocols={AGG})


dl.register(
    "dc-net-bgp-transit-down",
    title="DR Site Unreachable: BGP Transit Peering Is Down",
    ticket="Replication to the DR site (10.99.0.10) stopped. The only route is the BGP session on agg-sw-01 to the internet "
           "edge. Diagnose what is wrong with the peering, repair every cause, and prove the DR site answers.",
    setup=_bgp_setup,
    tasks=[
        ("trace", "Run a traceroute to the DR site and see where it stops",
         "Open the MDF network room and traceroute to 10.99.0.10; note the last hop that answers.", _bgp_trace),
        ("diagnose", "Read both the BGP summary and the interface table on agg-sw-01",
         "In the Switch CLI pick agg-sw-01 and run show ip bgp summary, then show interfaces.", _bgp_diag),
        ("link", "Bring the transit uplink (port 2 to internet-edge) back up",
         "On agg-sw-01 enter interface Ethernet2 and no shutdown.", _bgp_link),
        ("bgp", "Re-establish the BGP session to the transit provider",
         "Use Restore BGP in the protocol controls once the link is up, then confirm show ip bgp summary no longer shows Idle.",
         _all(_bgp_link, _bgp_session)),
        ("proof", "Prove the DR site answers from the NOC",
         "Ping 10.99.0.10 from the traffic tools.", _bgp_proof),
    ],
    constraints=[_bgp_others],
    limitations=[LIM_COMMON, "Restore BGP is a one-step training-model control: it stands in for clearing the session after the "
                             "cause is removed, so the lab also grades the underlying link and the diagnosis you recorded. "
                             "Transit to the DR prefix is modelled through agg-sw-01 only; no real BGP messages are exchanged."],
)


# ── Lab 5: PXE / MAAS provisioning ──────────────────────────────────────────

def _pxe_setup(state: dict) -> None:
    _common(state)
    srv = _srv(state, EDGE1)
    srv["power_state"] = "off"
    srv["bmc"]["power"] = "off"
    platform = state["pxe_maas"]
    for m in platform["machines"]:
        if m["id"] == EDGE1:
            m.update(status="new", os=None, commissioning_results=None, pxe_boot_ok=False)
    platform["region"].update(dhcp=False, status="degraded")
    platform.setdefault("events", []).insert(0, {"time": "", "message": "DHCP service stopped on the rack controllers"})
    _finish(state)


def _pxe_machine(state: dict) -> dict:
    return next((m for m in (state.get("pxe_maas") or {}).get("machines") or [] if m.get("id") == EDGE1), {})


def _pxe_reproduce(state: dict) -> tuple[bool, str]:
    if not any(not e.get("ok") for e in _evidence(state, "pxe", EDGE1)):
        return False, "PXE-boot edge-cache-01 from the MAAS panel and watch it fail before changing anything"
    return True, ""


def _pxe_dhcp(state: dict) -> tuple[bool, str]:
    region = (state.get("pxe_maas") or {}).get("region") or {}
    if not region.get("dhcp") or not region.get("tftp") or region.get("status") != "healthy":
        return False, "MAAS DHCP/TFTP is still down — restore the boot services so a PXE client can get an offer"
    return True, ""


def _pxe_booted(state: dict) -> tuple[bool, str]:
    ok, why = _pxe_dhcp(state)
    if not ok:
        return False, why
    if not _pxe_machine(state).get("pxe_boot_ok"):
        return False, "edge-cache-01 has not PXE-booted yet: retry the PXE boot now that DHCP answers"
    return True, ""


def _pxe_commissioned(state: dict) -> tuple[bool, str]:
    ok, why = _pxe_booted(state)
    if not ok:
        return False, why
    m = _pxe_machine(state)
    if m.get("commissioning_results") != "passed" or m.get("status") not in ("ready", "deployed"):
        return False, "edge-cache-01 is not commissioned: enlist it and run commissioning in MAAS"
    return True, ""


def _pxe_deployed(state: dict) -> tuple[bool, str]:
    ok, why = _pxe_commissioned(state)
    if not ok:
        return False, why
    m = _pxe_machine(state)
    if m.get("status") != "deployed" or m.get("os") != "ubuntu/22.04":
        return False, "edge-cache-01 is not deployed with ubuntu/22.04 yet"
    if _srv(state, EDGE1).get("power_state") != "on":
        return False, "edge-cache-01 is deployed but not powered on"
    return True, ""


def _pxe_others(state: dict) -> tuple[bool, str]:
    return collateral(state, maas={EDGE1}, servers={EDGE1})


dl.register(
    "dc-net-pxe-bare-metal-provision",
    title="New Bare-Metal Server Will Not PXE-Boot",
    ticket="edge-cache-01 was racked as a new bare-metal node and must get Ubuntu 22.04 from MAAS, but it never gets past PXE. "
           "Reproduce the failure, restore the boot services, then commission and deploy the node without touching the "
           "other machines.",
    setup=_pxe_setup,
    tasks=[
        ("reproduce", "Reproduce the failure: PXE-boot edge-cache-01 while DHCP is down",
         "Open the burn-in or staging room, find edge-cache-01 in the MAAS panel and press PXE; read the error.", _pxe_reproduce),
        ("dhcp", "Restore MAAS DHCP and TFTP",
         "In the MAAS panel press Fix DHCP/TFTP and check DHCP and TFTP read on and the region reads healthy.", _pxe_dhcp),
        ("pxe", "PXE-boot edge-cache-01 successfully",
         "Press PXE on edge-cache-01 again; MAAS answers and the boot stages complete.", _pxe_booted),
        ("commission", "Enlist and commission edge-cache-01",
         "Press Enlist, then Commission for edge-cache-01 and wait for status ready.", _pxe_commissioned),
        ("deploy", "Deploy ubuntu/22.04 to edge-cache-01",
         "Press Deploy for edge-cache-01 with ubuntu/22.04; it ends deployed and powered on.", _pxe_deployed),
    ],
    constraints=[_pxe_others],
    limitations=["A model of MAAS and PXE, not a real boot: DHCP/TFTP are two flags on the MAAS region, commissioning and "
                 "deployment complete instantly, and Fix DHCP/TFTP restores both services in one step."],
)


# ── Lab 6: storage-network path ─────────────────────────────────────────────

def _stor_setup(state: dict) -> None:
    from .datacenter_network_storage import build_storage_stack
    _common(state)
    srv = _srv(state, STOR1)
    srv["storage_stack"] = build_storage_stack(srv.get("role"))
    for lun in srv["storage_stack"]["san"]["luns"]:
        if lun["id"] == "LUN20":
            lun["mapped"] = False   # un-presented after a controller swap
    _set_port(state, CORE, 5, status="down")
    _finish(state)


def _stor_lun(state: dict) -> dict:
    return next((l for l in (_srv(state, STOR1).get("storage_stack") or {}).get("san", {}).get("luns") or [] if l.get("id") == "LUN20"), {})


def _stor_diag(state: dict) -> tuple[bool, str]:
    if not saw_cli(state, CORE, r"^5\s+down"):
        return False, "read the interface table on core-sw-01 (show interfaces) and find storage-01's port"
    return True, ""


def _stor_link(state: dict) -> tuple[bool, str]:
    return _port_up(state, CORE, 5, "storage-01")


def _stor_mapped(state: dict) -> tuple[bool, str]:
    if not _stor_lun(state).get("mapped"):
        return False, "LUN20 is not presented to storage-01 — map it from the server's storage stack"
    return True, ""


def _stor_proof(state: dict) -> tuple[bool, str]:
    ok, why = _all(_stor_link, _stor_mapped)(state)
    if not ok:
        return False, why
    ok, why = reach_server(state, STOR1)
    if not ok:
        return False, f"storage-01 is unreachable: {why}"
    if not any(e.get("ok") and e.get("src") == WEB1 for e in _evidence(state, "iperf", STOR1)):
        return False, "prove the storage path carries traffic: run iperf from web-prod-01 to storage-01 in the traffic tools"
    return True, ""


def _stor_others(state: dict) -> tuple[bool, str]:
    return collateral(state, ports={f"{CORE}|5"}, storage={STOR1})


def _stor_stack_intact(state: dict) -> tuple[bool, str]:
    st = _srv(state, STOR1).get("storage_stack") or {}
    base = (state.get("lab_baseline") or {}).get("storage", {}).get(STOR1) or {}
    if st.get("mode") != base.get("mode") or [e.get("path") for e in (st.get("nas") or {}).get("exports") or []] != base.get("exports"):
        return False, "storage-01's NAS exports or storage mode were changed — only the SAN mapping is part of the fault"
    luns = {l["id"]: l.get("mapped") for l in (st.get("san") or {}).get("luns") or []}
    if luns.get("LUN10") != (base.get("luns") or {}).get("LUN10"):
        return False, "LUN10 on storage-01 was changed — only LUN20 is part of the fault"
    return True, ""


dl.register(
    "dc-net-storage-path-down",
    title="storage-01 Unreachable: Switch Port Down and LUN Unmapped",
    ticket="The backup and VM datastores on storage-01 went offline. Its access port on core-sw-01 is not forwarding and, after "
           "a controller swap, LUN20 is no longer presented. Find both causes, repair them, and prove the storage path carries traffic.",
    setup=_stor_setup,
    tasks=[
        ("trace", "Run a traceroute to storage-01 and see where the path stops",
         "Open the MDF network room, traceroute to storage-01 (10.20.4.6) and note the last hop that answers.", _trace_pred(STOR1)),
        ("diagnose", "Read the interface table on core-sw-01 and find storage-01's port",
         "In the Switch CLI run show interfaces on core-sw-01; port 5 faces storage-01.", _stor_diag),
        ("link", "Bring storage-01's switch port back up",
         "On core-sw-01 enter interface Ethernet5 and no shutdown.", _stor_link),
        ("lun", "Present LUN20 to storage-01 again",
         "Select storage-01, open its storage tab and press Map next to LUN20.", _stor_mapped),
        ("proof", "Prove the storage path carries traffic",
         "Run iperf from web-prod-01 to storage-01 in the traffic tools: the result comes from the live fabric.", _stor_proof),
    ],
    constraints=[_stor_others, _stor_stack_intact],
    limitations=[LIM_COMMON, "The SAN is a LUN-mapping flag and the NAS an export list; FC zoning, multipath and "
                             "NFS/iSCSI sessions are not modelled, and iperf throughput is a fixed modelled figure."],
)

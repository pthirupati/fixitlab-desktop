"""Graded networking labs composed from independent faults (see `practice_combo`).

One shared core (router R1 and the server SRV1, 10.0.0.10) plus, per fault, its own segment: router interface Gi0/<n>,
subnet 10.<n>.0.0/24 and, where a second router is needed, the link 10.255.<n>.0/30.
"""

from __future__ import annotations

from . import netlab_model as nm
from . import netlab_tls as tls
from . import practice_combo as pc
from .netlab_labs import (LABS, NET_LIMITS, Net, all_of, baseline_same, bgp_established, bgp_setup, default_via, finish, no_static_routes,
                          ospf_full, ospf_setup, ping_ok, tcp_ok)
from .netlab_model import (acl_entry, add_host, add_iface, add_router, add_switch, link, set_acl, static_route)

SRV = "10.0.0.10"


def ios(dev: str, *lines: str) -> list:
    return [(dev, "configure terminal")] + [(dev, x) for x in lines] + [(dev, "end")]


def sh(dev: str, *lines: str) -> list:
    return [(dev, x) for x in lines]


def text(fix: list) -> str:
    out: list[list] = []
    for dev, line in fix:
        if not out or out[-1][0] != dev:
            out.append([dev, []])
        out[-1][1].append(line)
    return ". ".join(f"On {d}: {'; '.join(ls)}" for d, ls in out) + "."


def base(s: dict) -> None:
    add_router(s, "R1", {"Gi0/0": ("10.0.0.1", 24)}, role="Core router")
    add_host(s, "SRV1", SRV, 24, "10.0.0.1", kind="server", services=[22, 53, 80, 123, 443], role="Core server: web, DNS, NTP, DHCP",
             dns_records={"intranet.corp.local": SRV, "files.corp.local": SRV})
    link(s, "R1", "Gi0/0", "SRV1", "eth0")


def finish_net(s: dict, mods: list) -> None:
    pos = {"R1": [520, 80], "SRV1": [820, 80]}
    others = [d for d in s["devices"] if d not in pos]
    for i, d in enumerate(others):
        pos[d] = [110 + (i % 5) * 200, 220 + (i // 5) * 130]
    s["layout"] = pos
    finish(s, others[0] if others else "R1")


def base_keep(s: dict):
    n = Net(s)
    if n.duplicate_ips():
        return False, "two interfaces share an address"
    for dn, d in s.get("baseline", {}).items():
        for name, i in d["ifaces"].items():
            now = s["devices"][dn]["ifaces"].get(name)
            if now is None or (i["admin_up"] and not now["admin_up"]):
                return False, f"{dn} {name} was removed or shut down although it was working"
    if not baseline_same(s, "SRV1", "ifaces", "routes"):
        return False, "the core server SRV1 was re-addressed; none of the faults are on it"
    for name, acl in s["devices"]["R1"]["acls"].items():
        if any(e["action"] == "permit" and e["proto"] == "ip" and e["src"] == "any" and e["dst"] == "any" for e in acl) and \
                not any(e["action"] == "permit" and e["proto"] == "ip" and e["src"] == "any" and e["dst"] == "any"
                        for e in s["baseline"]["R1"]["acls"].get(name, [])):
            return False, f"access list {name} now permits everything: the filter was opened instead of corrected"
    return True, ""


def _lan(s: dict, n: int) -> str:
    gw = f"10.{n}.0.1"
    add_iface(s["devices"]["R1"], f"Gi0/{n}", ip=gw, plen=24)
    return gw


def _direct_pc(s: dict, n: int, name: str, ip_last: int = 50, plen: int = 24, gw: str | None = None, **kw) -> None:
    _lan(s, n)
    add_host(s, name, f"10.{n}.0.{ip_last}", plen, gw or f"10.{n}.0.1", **kw)
    link(s, "R1", f"Gi0/{n}", name, "eth0")


def _sw_pc(s: dict, n: int, sw: str, pc_name: str, vlan: int, *, port_vlan: int | None = None, up: bool = True, vlans: dict | None = None) -> None:
    """R1 Gi0/n -- switch (access VLAN) -- PC."""
    _lan(s, n)
    add_switch(s, sw, ["Gi0/1", "Gi0/2", "Gi0/3"], vlans if vlans is not None else {vlan: f"LAN{n}"})
    p = s["devices"][sw]["ifaces"]
    p["Gi0/1"].update(mode="access", vlan=vlan)
    p["Gi0/2"].update(mode="access", vlan=port_vlan or vlan, admin_up=up)
    add_host(s, pc_name, f"10.{n}.0.50", 24, f"10.{n}.0.1", role=f"User PC on {sw} port Gi0/2")
    link(s, "R1", f"Gi0/{n}", sw, "Gi0/1")
    link(s, pc_name, "eth0", sw, "Gi0/2")


def _branch(s: dict, n: int, name: str, pc_name: str, *, lan: bool = True) -> dict:
    """R1 Gi0/n (10.255.n.1) -- (10.255.n.2) branch router Gi0/0, branch LAN 10.n.0.0/24 on its Gi0/1."""
    add_iface(s["devices"]["R1"], f"Gi0/{n}", ip=f"10.255.{n}.1", plen=30)
    add_router(s, name, {"Gi0/0": (f"10.255.{n}.2", 30), "Gi0/1": (f"10.{n}.0.1", 24)}, role="Branch router")
    add_host(s, pc_name, f"10.{n}.0.50", 24, f"10.{n}.0.1", role=f"PC behind {name}")
    link(s, "R1", f"Gi0/{n}", name, "Gi0/0")
    link(s, name, "Gi0/1", pc_name, "eth0")
    return s["devices"][name]


def _ospf_branch(s: dict, n: int, name: str, pc_name: str) -> dict:
    br = _branch(s, n, name, pc_name)
    r1 = s["devices"]["R1"]
    if not r1.get("ospf"):
        ospf_setup(r1, [("10.0.0.0/24", 0)], router_id="1.1.1.1", passive=["Gi0/0"])
    r1["ospf"]["networks"].append({"prefix": f"10.255.{n}.0/30", "area": 0})
    ospf_setup(br, [(f"10.255.{n}.0/30", 0), (f"10.{n}.0.0/24", 0)], router_id=f"{n}.{n}.{n}.{n}", passive=["Gi0/1"])
    return br


def _ospf_pred(n: int, name: str, pc_name: str):
    def pred(state):
        ok, why = all_of(ospf_full("R1", name), ping_ok(pc_name, SRV, f"{pc_name} -> SRV1"))(state)
        if not ok:
            return ok, why
        return no_static_routes(state, name)
    return pred


def _bgp_peer(s: dict, n: int, name: str, *, r1_kw: dict | None = None, isp_kw: dict | None = None, advertise: str | None = None):
    """R1 (AS 65001) -- eBGP -- provider router (AS 64500+n) that originates 203.0.n.0/24."""
    add_iface(s["devices"]["R1"], f"Gi0/{n}", ip=f"198.51.{n}.1", plen=30)
    add_router(s, name, {"Gi0/0": (f"198.51.{n}.2", 30)}, locked=True, role=f"Provider router, AS {64500 + n} (not yours to change)")
    add_iface(s["devices"][name], "Lo0", ip=f"203.0.{n}.1", plen=24)
    link(s, "R1", f"Gi0/{n}", name, "Gi0/0")
    r1 = s["devices"]["R1"]
    if not r1.get("bgp"):
        bgp_setup(r1, 65001, [], ["10.0.0.0/24"])
    nb = {"ip": f"198.51.{n}.2", "remote_as": 64500 + n, "password": None, "update_source": None, "multihop": 1, "shutdown": False}
    nb.update(r1_kw or {})
    r1["bgp"]["neighbors"].append(nb)
    bgp_setup(s["devices"][name], 64500 + n, [dict({"ip": f"198.51.{n}.1", "remote_as": 65001}, **(isp_kw or {}))], [f"203.0.{n}.0/24"])


def _bgp_pred(n: int):
    return all_of(bgp_established("R1", f"198.51.{n}.2"), ping_ok("SRV1", f"203.0.{n}.1", f"SRV1 -> provider network 203.0.{n}.1"))


POOL: dict[str, pc.Fault] = {}


def F(key, short, symptom, task, look, cause, diag, fix, why, topics, seed, pred, keep=None, res=()):
    POOL[key] = pc.Fault(key=key, short=short, symptom=symptom, task=task, look=look, cause=cause, diag=diag, fix=fix, solution=text(fix),
                         why=why, seed=seed, pred=pred, keep=keep, topics=topics, res=tuple(res) or (key,))


# -- host addressing ------------------------------------------------------------------------------------------------------

def _host_ok(name: str, n: int):
    def pred(state):
        ok, why = ping_ok(name, SRV, f"{name} -> SRV1 {SRV}")(state)
        if not ok:
            return ok, why
        if state["devices"][name]["ifaces"]["eth0"]["plen"] != 24:
            return False, f"{name} does not use the /24 mask of its LAN"
        if default_via(state, name) != f"10.{n}.0.1":
            return False, f"{name} does not use the router 10.{n}.0.1 as its default gateway"
        return True, ""
    return pred


F("gateway", "PC with the wrong default gateway", "PC-GW (LAN 10.1.0.0/24) cannot reach the core server 10.0.0.10.",
  "PC-GW reaches SRV1 through the real router of its LAN",
  "On PC-GW compare `ip route` with the address the router holds on that LAN.",
  "PC-GW's default route points at an address nobody answers for; the router is 10.1.0.1.", "ip route",
  sh("PC-GW", "ip route del default", "ip route add default via 10.1.0.1"),
  "A host sends everything outside its own subnet to the default gateway; a gateway that does not answer ARP blackholes it.",
  ("routing", "troubleshoot", "static"),
  lambda s: _direct_pc(s, 1, "PC-GW", gw="10.1.0.254", role="Sales PC"), _host_ok("PC-GW", 1))

F("netmask", "PC with the wrong subnet mask", "PC-MASK (address 10.2.0.60) cannot reach anything off its own segment.",
  "PC-MASK reaches SRV1 with the /24 mask of its LAN",
  "On PC-MASK read `ip addr` and work out which addresses that prefix length puts on-link.",
  "PC-MASK is /28, so its gateway 10.2.0.1 is outside its subnet; the LAN is a /24.", "ip addr",
  sh("PC-MASK", "ip addr del 10.2.0.60/28 dev eth0", "ip addr add 10.2.0.60/24 dev eth0", "ip route add default via 10.2.0.1"),
  "The mask decides what a host treats as local; a mask that is too long puts the gateway out of reach.",
  ("routing", "troubleshoot", "arp"),
  lambda s: _direct_pc(s, 2, "PC-MASK", 60, 28, role="Warehouse PC"), _host_ok("PC-MASK", 2))


def _seed_resolv(s):
    _direct_pc(s, 3, "PC-DNS", nameservers=["10.0.0.99"], search=[], role="Finance PC")


def _resolv_pred(state):
    r = Net(state).resolve("PC-DNS", "intranet")
    if not r["ok"]:
        return False, f"PC-DNS cannot resolve the short name `intranet`: {r.get('reason')}"
    return True, ""


F("resolver", "PC that cannot resolve intranet names", "PC-DNS can ping 10.0.0.10 but `ping intranet` fails there.",
  "PC-DNS resolves the short name `intranet` through the company DNS server",
  "On PC-DNS read `cat /etc/resolv.conf` and try `dig intranet.corp.local @10.0.0.10`.",
  "The nameserver line points at a server that does not exist and there is no search domain; DNS runs on 10.0.0.10 for corp.local.",
  "cat /etc/resolv.conf",
  sh("PC-DNS", "echo 'nameserver 10.0.0.10' > /etc/resolv.conf", "echo 'search corp.local' >> /etc/resolv.conf"),
  "The resolver asks the configured nameservers in order and appends the search domain to short names.",
  ("dns", "resolution"), _seed_resolv, _resolv_pred)

# -- switching --------------------------------------------------------------------------------------------------------------


def _access_pred(sw, vlan, host, n):
    def pred(state):
        if state["devices"][sw]["ifaces"]["Gi0/2"]["vlan"] != vlan or state["devices"][sw]["ifaces"]["Gi0/2"]["mode"] != "access":
            return False, f"{sw} Gi0/2 is not an access port in VLAN {vlan}"
        return ping_ok(host, SRV, f"{host} -> SRV1")(state)
    return pred


F("access-vlan", "switch port in the wrong VLAN", "PC-VL on switch ACC-A lost the network after it was patched into port Gi0/2.",
  "PC-VL reaches SRV1 with its port in VLAN 30",
  "On ACC-A compare `show vlan brief` for the uplink port Gi0/1 and the PC port Gi0/2.",
  "Gi0/2 sits in VLAN 40 while the uplink to the router (and so the gateway) is in VLAN 30.", "show vlan brief",
  ios("ACC-A", "interface gi0/2", "switchport access vlan 30"),
  "An access port only reaches devices in its own VLAN; the gateway has to be in the same one.",
  ("vlan", "switching", "troubleshoot"),
  lambda s: _sw_pc(s, 4, "ACC-A", "PC-VL", 30, port_vlan=40, vlans={30: "STAFF", 40: "PRINT"}), _access_pred("ACC-A", 30, "PC-VL", 4))

F("port-shut", "switch port left shut down", "The new desk PC-SH on switch ACC-B has no link at all.",
  "PC-SH has a working link and reaches SRV1",
  "On ACC-B look at `show interfaces status` or `show ip interface brief`.",
  "Port Gi0/2 is administratively down.", "show ip interface brief",
  ios("ACC-B", "interface gi0/2", "no shutdown"),
  "`administratively down` means somebody configured the port off; only `no shutdown` brings it back.",
  ("switching", "interface", "troubleshoot"),
  lambda s: _sw_pc(s, 5, "ACC-B", "PC-SH", 50, up=False), _access_pred("ACC-B", 50, "PC-SH", 5))


def _two_switches(s, n, a, b, host, vlan, extra: dict | None = None):
    _lan(s, n)
    vl = {vlan: f"LAN{n}", **(extra or {})}
    add_switch(s, a, ["Gi0/1", "Gi0/2", "Gi0/3"], dict(vl))
    add_switch(s, b, ["Gi0/1", "Gi0/2", "Gi0/3"], dict(vl))
    s["devices"][a]["ifaces"]["Gi0/1"].update(mode="access", vlan=vlan)
    s["devices"][a]["ifaces"]["Gi0/2"].update(mode="trunk")
    s["devices"][b]["ifaces"]["Gi0/1"].update(mode="trunk")
    s["devices"][b]["ifaces"]["Gi0/2"].update(mode="access", vlan=vlan)
    add_host(s, host, f"10.{n}.0.50", 24, f"10.{n}.0.1", role=f"PC on {b}")
    link(s, "R1", f"Gi0/{n}", a, "Gi0/1")
    link(s, a, "Gi0/2", b, "Gi0/1")
    link(s, host, "eth0", b, "Gi0/2")


def _seed_allowed(s):
    _two_switches(s, 6, "DIST-T", "ACC-T", "PC-TR", 60, {10: "MGMT"})
    for d, p in (("DIST-T", "Gi0/2"), ("ACC-T", "Gi0/1")):
        s["devices"][d]["ifaces"][p]["allowed"] = [10] if d == "DIST-T" else [10, 60]


def _allowed_pred(state):
    n = Net(state)
    for d, p in (("DIST-T", "Gi0/2"), ("ACC-T", "Gi0/1")):
        port = state["devices"][d]["ifaces"][p]
        if port["mode"] != "trunk" or not (n.carries(port, 60) and n.carries(port, 10)):
            return False, f"{d} {p} does not carry both VLAN 10 and VLAN 60 as a trunk"
    return ping_ok("PC-TR", SRV, "PC-TR -> SRV1")(state)


F("trunk-allowed", "VLAN missing from a trunk's allowed list", "PC-TR behind switch ACC-T cannot reach its gateway although management on the same uplink works.",
  "The DIST-T to ACC-T trunk carries VLAN 60 as well as VLAN 10, and PC-TR reaches SRV1",
  "Run `show interfaces trunk` on both DIST-T and ACC-T and compare the allowed lists.",
  "DIST-T allows only VLAN 10 on Gi0/2; VLAN 60 has to be added without removing VLAN 10.", "show interfaces trunk",
  ios("DIST-T", "interface gi0/2", "switchport trunk allowed vlan add 60"),
  "A trunk silently drops any VLAN that is not on its allowed list at either end.",
  ("vlan", "switching", "trunk"), _seed_allowed, _allowed_pred)


def _seed_native(s):
    _two_switches(s, 7, "DIST-N", "ACC-N", "PC-NV", 70, {99: "NATIVE"})
    s["devices"]["DIST-N"]["ifaces"]["Gi0/2"]["native"] = 70
    s["devices"]["ACC-N"]["ifaces"]["Gi0/1"]["native"] = 99


def _native_pred(state):
    a = state["devices"]["DIST-N"]["ifaces"]["Gi0/2"]
    b = state["devices"]["ACC-N"]["ifaces"]["Gi0/1"]
    if a["native"] != 99 or b["native"] != 99:
        return False, f"the native VLAN must be 99 on both ends (DIST-N {a['native']}, ACC-N {b['native']})"
    return ping_ok("PC-NV", SRV, "PC-NV -> SRV1")(state)


F("trunk-native", "native VLAN mismatch on a trunk", "PC-NV behind ACC-N cannot reach the server and the switches report a native VLAN mismatch.",
  "Both ends of the DIST-N to ACC-N trunk use native VLAN 99 and PC-NV reaches SRV1",
  "`show interfaces trunk` on both switches prints the native VLAN of each end.",
  "DIST-N sends VLAN 70 untagged (native 70) while ACC-N treats untagged frames as VLAN 99.", "show interfaces trunk",
  ios("DIST-N", "interface gi0/2", "switchport trunk native vlan 99"),
  "Untagged frames are put into whatever each end calls native, so the two ends must agree.",
  ("vlan", "switching", "trunk", "bonding"), _seed_native, _native_pred)


def _seed_novlan(s):
    _two_switches(s, 8, "DIST-M", "ACC-M", "PC-MV", 80)
    del s["devices"]["DIST-M"]["vlans"]["80"]


def _novlan_pred(state):
    if "80" not in state["devices"]["DIST-M"]["vlans"]:
        return False, "VLAN 80 does not exist on DIST-M"
    return ping_ok("PC-MV", SRV, "PC-MV -> SRV1")(state)


F("vlan-missing", "VLAN that was never created on a distribution switch", "PC-MV behind ACC-M is isolated: its VLAN 80 stops at switch DIST-M.",
  "VLAN 80 exists along the whole path and PC-MV reaches SRV1",
  "Compare `show vlan brief` on DIST-M with ACC-M.",
  "DIST-M has ports assigned to VLAN 80 but no VLAN 80 in its database.", "show vlan brief",
  ios("DIST-M", "vlan 80", "name LAN8"),
  "A switch forwards a VLAN only if the VLAN exists in its own database.",
  ("vlan", "switching"), _seed_novlan, _novlan_pred)


def _seed_roas(s):
    add_iface(s["devices"]["R1"], "Gi0/9")
    add_iface(s["devices"]["R1"], "Gi0/9.90", ip="10.9.0.1", plen=24, encap=19)
    add_switch(s, "SW-SUB", ["Gi0/1", "Gi0/2"], {90: "VOICE", 19: "OLD"})
    s["devices"]["SW-SUB"]["ifaces"]["Gi0/1"].update(mode="trunk")
    s["devices"]["SW-SUB"]["ifaces"]["Gi0/2"].update(mode="access", vlan=90)
    add_host(s, "PC-SUB", "10.9.0.50", 24, "10.9.0.1", role="Phone-room PC in VLAN 90")
    link(s, "R1", "Gi0/9", "SW-SUB", "Gi0/1")
    link(s, "PC-SUB", "eth0", "SW-SUB", "Gi0/2")


def _roas_pred(state):
    if state["devices"]["R1"]["ifaces"]["Gi0/9.90"]["encap"] != 90:
        return False, "R1 Gi0/9.90 is not tagging VLAN 90"
    return ping_ok("PC-SUB", SRV, "PC-SUB -> SRV1")(state)


F("subif-tag", "router subinterface tagging the wrong VLAN", "PC-SUB in VLAN 90 cannot reach its gateway on R1 (router-on-a-stick).",
  "R1 subinterface Gi0/9.90 tags VLAN 90 and PC-SUB reaches SRV1",
  "On R1 read `show running-config` for interface Gi0/9.90.",
  "The subinterface is configured with `encapsulation dot1q 19`, so VLAN 90 frames are never accepted.", "show running-config",
  ios("R1", "interface gi0/9.90", "encapsulation dot1q 90"),
  "In router-on-a-stick the subinterface's dot1q number, not its name, selects the VLAN.",
  ("vlan", "routing", "trunk"), _seed_roas, _roas_pred)


def _seed_stp(s):
    _lan(s, 10)
    for sw in ("CORE-S", "EDGE-S"):
        add_switch(s, sw, ["Gi0/1", "Gi0/2", "Gi0/3"], {100: "PLANT"})
    for d, p in (("CORE-S", "Gi0/2"), ("EDGE-S", "Gi0/1")):
        s["devices"][d]["ifaces"][p].update(mode="trunk")
    s["devices"]["CORE-S"]["ifaces"]["Gi0/1"].update(mode="access", vlan=100)
    s["devices"]["EDGE-S"]["ifaces"]["Gi0/2"].update(mode="access", vlan=100)
    s["devices"]["EDGE-S"]["stp"]["prio"]["100"] = 4096
    add_host(s, "PC-STP", "10.10.0.50", 24, "10.10.0.1", role="PC on EDGE-S")
    link(s, "R1", "Gi0/10", "CORE-S", "Gi0/1")
    link(s, "CORE-S", "Gi0/2", "EDGE-S", "Gi0/1")
    link(s, "PC-STP", "eth0", "EDGE-S", "Gi0/2")


def _stp_pred(state):
    roots = Net(state).stp(100).get("root") or {}
    for sw in ("CORE-S", "EDGE-S"):
        if roots.get(sw) != "CORE-S":
            return False, f"the root bridge of VLAN 100 seen by {sw} is {roots.get(sw)}, not CORE-S"
    return True, ""


F("stp-root", "access switch acting as spanning-tree root", "Monitoring shows the access switch EDGE-S is the spanning-tree root for VLAN 100.",
  "CORE-S is the spanning-tree root bridge for VLAN 100",
  "`show spanning-tree vlan 100` on both switches shows who the root is and each bridge priority.",
  "EDGE-S was given priority 4096; CORE-S needs a better (lower) priority for VLAN 100.", "show spanning-tree vlan 100",
  ios("CORE-S", "spanning-tree vlan 100 priority 0"),
  "The lowest bridge ID wins the election, so the core should be configured to win on purpose.",
  ("switching", "vlan", "harden"), _seed_stp, _stp_pred,
  keep=lambda s: ping_ok("PC-STP", SRV, "PC-STP -> SRV1 (it worked before)")(s))


def _seed_chan(s):
    _lan(s, 11)
    for sw in ("AGG1", "AGG2"):
        add_switch(s, sw, ["Gi0/1", "Gi0/2", "Gi0/3"], {110: "DATA"})
        for p in ("Gi0/1", "Gi0/2"):
            s["devices"][sw]["ifaces"][p].update(mode="trunk", channel=1, chmode="passive")
    s["devices"]["AGG1"]["ifaces"]["Gi0/3"].update(mode="access", vlan=110)
    s["devices"]["AGG2"]["ifaces"]["Gi0/3"].update(mode="access", vlan=110)
    add_host(s, "PC-LAG", "10.11.0.50", 24, "10.11.0.1", role="PC on AGG2")
    link(s, "R1", "Gi0/11", "AGG1", "Gi0/3")
    link(s, "AGG1", "Gi0/1", "AGG2", "Gi0/1")
    link(s, "AGG1", "Gi0/2", "AGG2", "Gi0/2")
    link(s, "PC-LAG", "eth0", "AGG2", "Gi0/3")


def _chan_pred(state):
    n = Net(state)
    for sw in ("AGG1", "AGG2"):
        for p in ("Gi0/1", "Gi0/2"):
            if n.channel_pair_state(sw, p)["state"] != "bundled":
                return False, f"{sw} {p} is not bundled in the EtherChannel"
    return ping_ok("PC-LAG", SRV, "PC-LAG -> SRV1")(state)


F("etherchannel", "link bundle that never forms", "The two uplinks between AGG1 and AGG2 should be one LACP bundle but act as separate links.",
  "Both uplinks between AGG1 and AGG2 are bundled and PC-LAG reaches SRV1",
  "`show etherchannel summary` on AGG1 and AGG2 shows the port flags and protocol.",
  "Both sides use LACP `passive`, so neither one starts negotiating; one side must be `active`.", "show etherchannel summary",
  ios("AGG1", "interface range gi0/1 - 2", "channel-group 1 mode active"),
  "LACP needs at least one active end; passive against passive never bundles.",
  ("bonding", "switching", "bandwidth"), _seed_chan, _chan_pred)


def _seed_duplex(s):
    _sw_pc(s, 12, "ACC-D", "PC-DUP", 120)
    s["devices"]["ACC-D"]["ifaces"]["Gi0/1"].update(speed="100", duplex="full")


def _duplex_pred(state):
    ls = Net(state).link_state("ACC-D", "Gi0/1")
    if not ls["up"] or ls["mismatch"] or ls["speed"] < 1000:
        return False, f"the R1 to ACC-D uplink is {'mismatched' if ls.get('mismatch') else 'not at gigabit'} ({ls['speed']} Mb/s)"
    return True, ""


F("duplex", "duplex mismatch on an uplink", "Transfers over the R1 to ACC-D uplink crawl and the interface counts errors.",
  "The R1 to ACC-D uplink negotiates gigabit with matching duplex",
  "`show interfaces gi0/1` on ACC-D and `show interfaces gi0/12` on R1 show speed, duplex and error counters.",
  "ACC-D Gi0/1 is hard-set to 100 Mb/s full duplex while the router autonegotiates and falls back to half.", "show interfaces gi0/1",
  ios("ACC-D", "interface gi0/1", "no speed", "no duplex"),
  "A forced side does not take part in autonegotiation, so the other side guesses half duplex.",
  ("bonding", "interface", "bandwidth", "optimize"), _seed_duplex, _duplex_pred,
  keep=lambda s: ping_ok("PC-DUP", SRV, "PC-DUP -> SRV1 (it worked before)")(s))

# -- router interfaces and static routing -----------------------------------------------------------------------------------


def _seed_ifdown(s):
    _direct_pc(s, 13, "PC-ID", role="Lab PC")
    s["devices"]["R1"]["ifaces"]["Gi0/13"]["admin_up"] = False


F("router-if-down", "router LAN interface shut down", "Nothing on the 10.13.0.0/24 LAN (PC-ID) can reach the rest of the network.",
  "R1's interface for 10.13.0.0/24 is up and PC-ID reaches SRV1",
  "`show ip interface brief` on R1 lists every interface with its status.",
  "R1 Gi0/13 is administratively down.", "show ip interface brief",
  ios("R1", "interface gi0/13", "no shutdown"),
  "A shut router interface removes the connected route for the whole subnet.",
  ("interface", "routing", "troubleshoot"), _seed_ifdown, ping_ok("PC-ID", SRV, "PC-ID -> SRV1"))


def _seed_ifip(s):
    _direct_pc(s, 14, "PC-IP", role="Reception PC")
    s["devices"]["R1"]["ifaces"]["Gi0/14"]["ip"] = "10.14.0.2"


def _ifip_pred(state):
    if state["devices"]["R1"]["ifaces"]["Gi0/14"]["ip"] != "10.14.0.1":
        return False, "R1 Gi0/14 does not hold the documented gateway address 10.14.0.1"
    return _host_ok("PC-IP", 14)(state)


F("router-if-ip", "router interface with the wrong gateway address", "PC-IP is configured with the documented gateway 10.14.0.1 but gets no answer from it.",
  "R1 holds the documented gateway 10.14.0.1/24 and PC-IP reaches SRV1 without changes on the PC",
  "On R1 compare `show ip interface brief` with the gateway in the ticket.",
  "R1 Gi0/14 was addressed 10.14.0.2 instead of 10.14.0.1.", "show ip interface brief",
  ios("R1", "interface gi0/14", "ip address 10.14.0.1 255.255.255.0"),
  "Hosts ARP for their configured gateway; the router has to own exactly that address.",
  ("interface", "routing", "arp"), _seed_ifip, _ifip_pred)


def _seed_static(s):
    br = _branch(s, 15, "BR-ST", "PC-ST")
    static_route(br, "0.0.0.0/0", "10.255.15.1")
    static_route(s["devices"]["R1"], "10.15.0.0/24", "10.255.15.9")


def _static_pred(state):
    ok, why = ping_ok("PC-ST", SRV, "PC-ST -> SRV1")(state)
    if not ok:
        return ok, why
    if Net(state).lookup("R1", "10.15.0.50")["via"] != "10.255.15.2":
        return False, "R1's route to 10.15.0.0/24 does not use BR-ST (10.255.15.2)"
    return True, ""


F("static-nexthop", "static route with the wrong next hop", "The branch LAN 10.15.0.0/24 behind BR-ST is unreachable from head office.",
  "R1 routes 10.15.0.0/24 to BR-ST and PC-ST reaches SRV1",
  "Check `show ip route` on R1 and `show ip route static` against the addresses on the link to BR-ST.",
  "R1's static route names next hop 10.255.15.9, which is not BR-ST (10.255.15.2).", "show ip route",
  ios("R1", "no ip route 10.15.0.0 255.255.255.0 10.255.15.9", "ip route 10.15.0.0 255.255.255.0 10.255.15.2"),
  "A static route is only usable if its next hop is a neighbour that actually forwards the traffic.",
  ("routing", "static"), _seed_static, _static_pred)


def _seed_return(s):
    _branch(s, 16, "BR-RT", "PC-RT")
    static_route(s["devices"]["R1"], "10.16.0.0/24", "10.255.16.2")


F("return-route", "branch router with no route back", "PC-RT behind branch router BR-RT reaches its own router but nothing beyond it.",
  "PC-RT reaches SRV1 and the replies find their way back",
  "Trace from PC-RT, then read `show ip route` on BR-RT: what does it know beyond its two connected subnets?",
  "BR-RT has no default route or route to 10.0.0.0/24 towards R1 (10.255.16.1).", "show ip route",
  ios("BR-RT", "ip route 0.0.0.0 0.0.0.0 10.255.16.1"),
  "Routing has to work in both directions; every router on the path needs a route for the destination.",
  ("routing", "static", "integration"), _seed_return, ping_ok("PC-RT", SRV, "PC-RT -> SRV1"))

# -- OSPF --------------------------------------------------------------------------------------------------------------------


def _seed_area(s):
    br = _ospf_branch(s, 17, "BR-AR", "PC-AR")
    br["ospf"]["networks"][0]["area"] = 5


F("ospf-area", "OSPF area mismatch with a branch", "BR-AR never becomes an OSPF neighbour of R1 and its LAN is missing from R1.",
  "R1 and BR-AR are FULL OSPF neighbours and PC-AR reaches SRV1 over learned routes",
  "`show ip ospf neighbor` and `show ip ospf interface` on R1 and BR-AR show the area of each side.",
  "BR-AR puts the link 10.255.17.0/30 into area 5 while R1 uses area 0.", "show ip ospf interface",
  ios("BR-AR", "router ospf 1", "no network 10.255.17.0 0.0.0.3 area 5", "network 10.255.17.0 0.0.0.3 area 0"),
  "Two routers form an adjacency only if the shared link is in the same area on both.",
  ("routing", "ospf"), _seed_area, _ospf_pred(17, "BR-AR", "PC-AR"))


def _seed_passive(s):
    br = _ospf_branch(s, 18, "BR-PA", "PC-PA")
    br["ospf"]["passive"] = ["Gi0/1", "Gi0/0"]


F("ospf-passive", "OSPF passive interface on the uplink", "BR-PA sends no OSPF hellos to R1, so its LAN is unknown at head office.",
  "R1 and BR-PA are FULL OSPF neighbours and PC-PA reaches SRV1 over learned routes",
  "`show ip ospf neighbor` is empty for BR-PA; read `show ip protocols` there.",
  "The uplink Gi0/0 of BR-PA is listed as a passive interface; only the LAN port should be.", "show ip protocols",
  ios("BR-PA", "router ospf 1", "no passive-interface gi0/0"),
  "A passive interface is advertised but never forms neighbours.",
  ("routing", "ospf"), _seed_passive, _ospf_pred(18, "BR-PA", "PC-PA"))


def _seed_hello(s):
    br = _ospf_branch(s, 19, "BR-HE", "PC-HE")
    br["ifaces"]["Gi0/0"]["ospf"] = {"hello": 3}


F("ospf-timers", "OSPF hello timer mismatch", "The OSPF neighbourship between R1 and BR-HE never comes up.",
  "R1 and BR-HE are FULL OSPF neighbours and PC-HE reaches SRV1 over learned routes",
  "Compare the Hello and Dead values in `show ip ospf interface` on both ends.",
  "BR-HE Gi0/0 sends hellos every 3 seconds; R1 uses the default of 10.", "show ip ospf interface",
  ios("BR-HE", "interface gi0/0", "no ip ospf hello-interval"),
  "Hello and dead intervals are carried in the hello packet and must match exactly.",
  ("routing", "ospf", "automation"), _seed_hello, _ospf_pred(19, "BR-HE", "PC-HE"))


def _seed_netstmt(s):
    br = _ospf_branch(s, 20, "BR-NW", "PC-NW")
    br["ospf"]["networks"] = br["ospf"]["networks"][:1]


F("ospf-network", "branch LAN missing from OSPF", "BR-NW is an OSPF neighbour, yet head office has no route to its LAN 10.20.0.0/24.",
  "BR-NW advertises 10.20.0.0/24 into OSPF and PC-NW reaches SRV1",
  "`show ip route` on R1 lacks 10.20.0.0/24; read the `network` statements on BR-NW.",
  "BR-NW has a network statement for the uplink only.", "show ip route",
  ios("BR-NW", "router ospf 1", "network 10.20.0.0 0.0.0.255 area 0"),
  "OSPF advertises a subnet only if an interface in it is enabled by a network statement.",
  ("routing", "ospf"), _seed_netstmt, _ospf_pred(20, "BR-NW", "PC-NW"))


def _seed_md5(s):
    br = _ospf_branch(s, 21, "BR-AU", "PC-AU")
    s["devices"]["R1"]["ifaces"]["Gi0/21"]["ospf"] = {"auth": "md5", "key": "Br4nchK3y"}
    br["ifaces"]["Gi0/0"]["ospf"] = {"auth": "md5", "key": "Br4nchKey"}


def _md5_pred(state):
    for d, i in (("R1", "Gi0/21"), ("BR-AU", "Gi0/0")):
        if state["devices"][d]["ifaces"][i]["ospf"].get("auth") != "md5":
            return False, f"{d} {i} no longer authenticates OSPF with MD5"
    return _ospf_pred(21, "BR-AU", "PC-AU")(state)


F("ospf-md5", "OSPF authentication key mismatch", "R1 rejects the OSPF packets of BR-AU since the key rotation (the new key is R1's).",
  "R1 and BR-AU are FULL with MD5 authentication still enabled, and PC-AU reaches SRV1",
  "Compare `show running-config` for the OSPF lines on R1 Gi0/21 and BR-AU Gi0/0.",
  "BR-AU uses key `Br4nchKey`; R1 expects `Br4nchK3y`.", "show running-config",
  ios("BR-AU", "interface gi0/0", "ip ospf message-digest-key 1 md5 Br4nchK3y"),
  "With MD5 authentication every packet is signed; a different key makes the neighbour invisible.",
  ("routing", "ospf", "security", "harden"), _seed_md5, _md5_pred)


def _seed_mtu(s):
    br = _ospf_branch(s, 22, "BR-MT", "PC-MT")
    br["ifaces"]["Gi0/0"]["mtu"] = 1400


def _mtu_pred(state):
    if state["devices"]["BR-MT"]["ifaces"]["Gi0/0"]["mtu"] != 1500:
        return False, "BR-MT Gi0/0 does not use MTU 1500"
    return _ospf_pred(22, "BR-MT", "PC-MT")(state)


F("ospf-mtu", "MTU mismatch stuck in OSPF exchange", "The neighbour R1 to BR-MT hangs in EXSTART and routes are never exchanged.",
  "The R1 to BR-MT link uses MTU 1500 on both ends, the neighbourship is FULL and PC-MT reaches SRV1",
  "`show ip ospf neighbor` shows the state; `show interfaces gi0/0` on BR-MT shows the MTU.",
  "BR-MT Gi0/0 has MTU 1400 while R1 uses 1500.", "show interfaces gi0/0",
  ios("BR-MT", "interface gi0/0", "mtu 1500"),
  "Database description packets carry the MTU, and a mismatch stalls the adjacency in EXSTART.",
  ("mtu", "ospf"), _seed_mtu, _mtu_pred)

# -- BGP ----------------------------------------------------------------------------------------------------------------------


def _bgp_keep(n: int, **expect):
    def keep(state):
        nb = next((x for x in state["devices"]["R1"]["bgp"]["neighbors"] if x["ip"] == f"198.51.{n}.2"), None)
        if nb is None:
            return False, f"the BGP neighbour 198.51.{n}.2 was removed"
        for k, v in expect.items():
            if nb.get(k) != v:
                return False, f"BGP neighbour 198.51.{n}.2 lost its required {k}"
        return True, ""
    return keep


F("bgp-as", "BGP peer configured with the wrong AS number", "The BGP session from R1 to provider ISP-A (198.51.23.2) never establishes.",
  "The session to 198.51.23.2 is Established and SRV1 reaches 203.0.23.1",
  "`show ip bgp summary` on R1; compare the neighbour's remote AS with the ticket: ISP-A is AS 64523.",
  "R1 declares 198.51.23.2 as AS 64532; the provider is AS 64523.", "show ip bgp summary",
  ios("R1", "router bgp 65001", "neighbor 198.51.23.2 remote-as 64523"),
  "Each side checks the AS number in the peer's OPEN message against its own neighbour statement.",
  ("bgp", "routing"), lambda s: _bgp_peer(s, 23, "ISP-A", r1_kw={"remote_as": 64532}), _bgp_pred(23))

F("bgp-password", "BGP MD5 password mismatch", "BGP to provider ISP-B (198.51.24.2) stays down; the provider's password is `edge-b-pw`.",
  "The authenticated session to 198.51.24.2 is Established and SRV1 reaches 203.0.24.1",
  "`show ip bgp neighbors` on R1 gives the reason the session is not up.",
  "R1 sends a different MD5 password than the provider's `edge-b-pw`.", "show ip bgp neighbors",
  ios("R1", "router bgp 65001", "neighbor 198.51.24.2 password edge-b-pw"),
  "A wrong TCP MD5 signature makes the segments be discarded, so TCP never completes.",
  ("bgp", "security", "harden"),
  lambda s: _bgp_peer(s, 24, "ISP-B", r1_kw={"password": "edge-pw"}, isp_kw={"password": "edge-b-pw"}), _bgp_pred(24),
  keep=_bgp_keep(24, password="edge-b-pw"))

F("bgp-shutdown", "BGP neighbour left administratively down", "The session to provider ISP-C (198.51.25.2) was shut for maintenance and never restored.",
  "The session to 198.51.25.2 is Established and SRV1 reaches 203.0.25.1",
  "`show ip bgp summary` marks the neighbour `Idle (Admin)`.",
  "R1 still has `neighbor 198.51.25.2 shutdown`.", "show ip bgp summary",
  ios("R1", "router bgp 65001", "no neighbor 198.51.25.2 shutdown"),
  "`neighbor shutdown` keeps the configuration but stops the session.",
  ("bgp", "troubleshoot"), lambda s: _bgp_peer(s, 25, "ISP-C", r1_kw={"shutdown": True}), _bgp_pred(25))


def _seed_advert(s):
    _direct_pc(s, 34, "PC-AD", role="PC on the newly commissioned LAN")
    _bgp_peer(s, 26, "ISP-D")


def _advert_pred(state):
    n = Net(state)
    if not any(str(r["prefix"]) == "10.34.0.0/24" for r in n.rib("ISP-D")):
        return False, "ISP-D has no route to 10.34.0.0/24"
    return ping_ok("PC-AD", "203.0.26.1", "PC-AD -> 203.0.26.1")(state)


F("bgp-advertise", "new LAN not advertised to the provider", "The new LAN 10.34.0.0/24 (PC-AD) cannot use provider ISP-D although the session is up.",
  "ISP-D learns 10.34.0.0/24 from R1 and PC-AD reaches 203.0.26.1",
  "`show ip bgp` on R1 lists what is originated.",
  "R1's BGP process has no `network` statement for 10.34.0.0/24.", "show ip bgp",
  ios("R1", "router bgp 65001", "network 10.34.0.0 mask 255.255.255.0"),
  "BGP originates only the prefixes named by a network statement that exactly match the routing table.",
  ("bgp", "routing", "build"), _seed_advert, _advert_pred, keep=_bgp_keep(26))

# -- ACLs, NAT, DHCP, NTP ------------------------------------------------------------------------------------------------------


def _seed_acl_order(s):
    _direct_pc(s, 27, "PC-WEB", role="Guest kiosk")
    set_acl(s["devices"]["R1"], "KIOSK-IN", [acl_entry("deny", "ip", "10.27.0.0/24", "10.0.0.0/24"),
                                             acl_entry("permit", "tcp", "10.27.0.0/24", "10.0.0.10/32", 443)])
    s["devices"]["R1"]["ifaces"]["Gi0/27"]["acl_in"] = "KIOSK-IN"


def _still_closed(src: str, port: int, iface: str, acl: str):
    def keep(state):
        if state["devices"]["R1"]["ifaces"][iface]["acl_in"] != acl:
            return False, f"the filter {acl} was taken off {iface}"
        if Net(state).tcp(src, SRV, port)["ok"]:
            return False, f"{src} can now open tcp/{port} on SRV1: the filter was loosened too far"
        return True, ""
    return keep


F("acl-order", "firewall rules in the wrong order", "PC-WEB must reach the web portal https://10.0.0.10 but nothing else there; it reaches neither.",
  "PC-WEB can open tcp/443 on SRV1 while everything else stays blocked",
  "`show access-lists` on R1: read KIOSK-IN from the top, first match wins.",
  "The broad deny sits above the permit for https, so the permit is never reached.", "show access-lists",
  ios("R1", "ip access-list extended KIOSK-IN", "no 20", "5 permit tcp 10.27.0.0 0.0.0.255 host 10.0.0.10 eq 443"),
  "ACLs are evaluated top-down and stop at the first match, with an implicit deny at the end.",
  ("firewall", "security", "harden"), _seed_acl_order, tcp_ok("PC-WEB", SRV, 443),
  keep=_still_closed("PC-WEB", 22, "Gi0/27", "KIOSK-IN"))


def _seed_acl_dns(s):
    _direct_pc(s, 28, "PC-FW", nameservers=[SRV], search=["corp.local"], role="Contractor PC")
    set_acl(s["devices"]["R1"], "CONTRACT-IN", [acl_entry("permit", "tcp", "10.28.0.0/24", "10.0.0.10/32", 80),
                                                acl_entry("permit", "tcp", "10.28.0.0/24", "10.0.0.10/32", 443)])
    s["devices"]["R1"]["ifaces"]["Gi0/28"]["acl_in"] = "CONTRACT-IN"


def _acl_dns_pred(state):
    r = Net(state).resolve("PC-FW", "files")
    return (True, "") if r["ok"] else (False, f"PC-FW cannot resolve `files`: {r.get('reason')}")


F("acl-dns", "firewall that blocks DNS", "PC-FW opens http://10.0.0.10 but every host name lookup times out.",
  "PC-FW can resolve names at 10.0.0.10 and SSH from that LAN stays blocked",
  "Try `dig files.corp.local` on PC-FW, then `show access-lists` on R1.",
  "CONTRACT-IN permits tcp/80 and tcp/443 only; DNS queries use udp/53 and hit the implicit deny.", "dig files.corp.local",
  ios("R1", "ip access-list extended CONTRACT-IN", "30 permit udp 10.28.0.0 0.0.0.255 host 10.0.0.10 eq 53"),
  "Everything an ACL does not permit is denied, including the name lookups that come before a web request.",
  ("firewall", "dns", "security"), _seed_acl_dns, _acl_dns_pred, keep=_still_closed("PC-FW", 22, "Gi0/28", "CONTRACT-IN"))


def _seed_nat(s):
    _lan(s, 29)
    s["devices"]["R1"]["ifaces"]["Gi0/29"]["ip"] = "192.168.29.1"
    add_host(s, "PC-NAT", "192.168.29.50", 24, "192.168.29.1", role="PC on a private LAN")
    link(s, "R1", "Gi0/29", "PC-NAT", "eth0")
    add_iface(s["devices"]["R1"], "Gi1/29", ip="203.0.129.2", plen=30)
    add_router(s, "NET-GW", {"Gi0/0": ("203.0.129.1", 30)}, locked=True, role="Internet provider (no routes to private addresses)")
    add_iface(s["devices"]["NET-GW"], "Lo0", ip="203.0.130.10", plen=24)
    link(s, "R1", "Gi1/29", "NET-GW", "Gi0/0")
    static_route(s["devices"]["R1"], "203.0.130.0/24", "203.0.129.1")


def _nat_pred(state):
    ok, why = ping_ok("PC-NAT", "203.0.130.10", "PC-NAT -> 203.0.130.10")(state)
    if not ok:
        return ok, why
    if not (state["devices"]["R1"].get("nat") or {}).get("pat"):
        return False, "R1 has no overload NAT rule"
    return True, ""


F("nat", "private LAN with no NAT to the internet", "PC-NAT (192.168.29.0/24) cannot reach the internet host 203.0.130.10.",
  "R1 translates 192.168.29.0/24 with PAT and PC-NAT reaches 203.0.130.10",
  "`show ip nat translations` and `show ip nat statistics` on R1 show no inside or outside interface.",
  "R1 has no inside/outside marking and no overload rule; the provider cannot route private addresses.", "show ip nat statistics",
  ios("R1", "interface gi0/29", "ip nat inside", "interface gi1/29", "ip nat outside", "exit",
      "access-list 29 permit 192.168.29.0 0.0.0.255", "ip nat inside source list 29 interface gi1/29 overload"),
  "PAT rewrites the private source to the router's public address so replies can be routed back.",
  ("nat", "security", "build"), _seed_nat, _nat_pred, keep=lambda s: (not s["devices"]["NET-GW"]["routes"], "the provider router was changed"))


def _seed_relay(s):
    gw = _lan(s, 30)
    add_host(s, "PC-DH", None, 24, None, dhcp=True, role="DHCP client")
    link(s, "R1", "Gi0/30", "PC-DH", "eth0")
    s["devices"]["SRV1"]["dhcp_pools"].append({"name": "LAN30", "network": "10.30.0.0/24", "gw": gw, "dns": [SRV], "search": ["corp.local"]})


def _relay_pred(state):
    ip = state["devices"]["PC-DH"]["ifaces"]["eth0"]["ip"] or ""
    if not ip.startswith("10.30.0.") or "PC-DH" not in state["leases"]:
        return False, "PC-DH has no DHCP lease from the 10.30.0.0/24 pool"
    return ping_ok("PC-DH", SRV, "PC-DH -> SRV1")(state)


F("dhcp-relay", "DHCP requests not relayed to the server", "PC-DH on LAN 10.30.0.0/24 never gets an address; the DHCP server is 10.0.0.10.",
  "R1 relays DHCP for that LAN and PC-DH obtains a lease and reaches SRV1",
  "Run `dhclient -v eth0` on PC-DH and read what comes back.",
  "R1 Gi0/30 has no `ip helper-address`, and routers do not forward broadcasts.", "dhclient -v eth0",
  ios("R1", "interface gi0/30", "ip helper-address 10.0.0.10") + sh("PC-DH", "dhclient -v eth0"),
  "A DHCP discover is a broadcast; the gateway must relay it as unicast to the server.",
  ("dns", "dhcp", "build", "automation"), _seed_relay, _relay_pred)


def _seed_pool(s):
    _lan(s, 31)
    s["devices"]["R1"]["dhcp_pools"].append({"name": "LAN31", "network": "10.31.0.0/24", "gw": "10.31.0.254", "dns": [SRV], "search": []})
    add_host(s, "PC-PL", "10.31.0.2", 24, None, dhcp=True, role="DHCP client")
    s["devices"]["PC-PL"]["routes"].append({"prefix": "0.0.0.0/0", "via": "10.31.0.254", "dev": None, "ad": 0, "metric": 100, "dhcp": True})
    link(s, "R1", "Gi0/31", "PC-PL", "eth0")
    s["leases"]["PC-PL"] = {"ip": "10.31.0.2", "plen": 24, "gw": "10.31.0.254", "dns": [SRV], "search": [], "server": "10.31.0.1", "server_dev": "R1"}


def _pool_pred(state):
    if not any(p["network"] == "10.31.0.0/24" and p.get("gw") == "10.31.0.1" for p in state["devices"]["R1"]["dhcp_pools"]):
        return False, "the DHCP pool still hands out the wrong default router"
    if default_via(state, "PC-PL") != "10.31.0.1":
        return False, "PC-PL still has the old gateway: renew its lease"
    return ping_ok("PC-PL", SRV, "PC-PL -> SRV1")(state)


F("dhcp-gateway", "DHCP pool handing out a wrong gateway", "Every client of the 10.31.0.0/24 pool, like PC-PL, gets a gateway that does not exist.",
  "The pool on R1 offers 10.31.0.1 and PC-PL has renewed its lease and reaches SRV1",
  "`ip route` on PC-PL, then `show running-config` for the DHCP pool on R1.",
  "Pool LAN31 has `default-router 10.31.0.254`; R1 itself is 10.31.0.1. The client keeps the old lease until it renews.", "show ip dhcp pool",
  ios("R1", "ip dhcp pool LAN31", "default-router 10.31.0.1") + sh("PC-PL", "dhclient -v eth0"),
  "DHCP options only reach a client when it obtains or renews a lease.",
  ("dhcp", "dns", "backup", "production"), _seed_pool, _pool_pred)


def _seed_ntp(s):
    br = _branch(s, 32, "BR-TM", "PC-TM")
    static_route(br, "0.0.0.0/0", "10.255.32.1")
    static_route(s["devices"]["R1"], "10.32.0.0/24", "10.255.32.2")
    br["ntp"] = {"servers": ["10.0.0.99"], "source": None, "master": False}


def _ntp_pred(state):
    st = Net(state).ntp_status("BR-TM")
    return (True, "") if st["synced"] else (False, f"BR-TM is not synchronised: {st['reason']}")


F("ntp-server", "router pointed at a dead time server", "Log timestamps on branch router BR-TM drift; the company NTP server is 10.0.0.10.",
  "BR-TM is synchronised to the NTP server 10.0.0.10",
  "`show ntp associations` and `show ntp status` on BR-TM.",
  "BR-TM's only `ntp server` line names 10.0.0.99, which does not exist.", "show ntp status",
  ios("BR-TM", "no ntp server 10.0.0.99", "ntp server 10.0.0.10"),
  "NTP synchronises only with a configured server that answers on udp/123.",
  ("ntp", "automation", "observability", "backup"), _seed_ntp, _ntp_pred)


def _seed_ntp_acl(s):
    add_iface(s["devices"]["R1"], "Gi0/33", ip="10.255.33.1", plen=30)
    add_router(s, "EDGE-TM", {"Gi0/0": ("10.255.33.2", 30)}, role="Edge router that needs time sync")
    link(s, "R1", "Gi0/33", "EDGE-TM", "Gi0/0")
    static_route(s["devices"]["EDGE-TM"], "0.0.0.0/0", "10.255.33.1")
    s["devices"]["EDGE-TM"]["ntp"] = {"servers": [SRV], "source": None, "master": False}
    set_acl(s["devices"]["R1"], "EDGE-IN", [acl_entry("permit", "icmp"), acl_entry("permit", "tcp", "10.255.33.0/30", "10.0.0.10/32", 22)])
    s["devices"]["R1"]["ifaces"]["Gi0/33"]["acl_in"] = "EDGE-IN"


def _ntp_acl_pred(state):
    st = Net(state).ntp_status("EDGE-TM")
    return (True, "") if st["synced"] else (False, f"EDGE-TM is not synchronised: {st['reason']}")


F("ntp-filter", "filter that drops time synchronisation", "EDGE-TM never synchronises its clock with 10.0.0.10 although ping works.",
  "EDGE-TM is synchronised while the filter keeps blocking web access from it",
  "`show ntp status` on EDGE-TM, then `show access-lists` on R1.",
  "EDGE-IN permits ICMP and SSH only; NTP uses udp/123.", "show access-lists",
  ios("R1", "ip access-list extended EDGE-IN", "30 permit udp 10.255.33.0 0.0.0.3 host 10.0.0.10 eq 123"),
  "Ping succeeding says nothing about UDP services; each protocol and port has to be permitted.",
  ("ntp", "firewall", "observability"), _seed_ntp_acl, _ntp_acl_pred,
  keep=lambda s: ((s["devices"]["R1"]["ifaces"]["Gi0/33"]["acl_in"] == "EDGE-IN" and not Net(s).tcp("EDGE-TM", SRV, 80)["ok"]),
                  "the EDGE-IN filter was removed or loosened too far"))

def _seed_lag_member(s):
    _lan(s, 40)
    for sw, mode in (("AGG3", "active"), ("AGG4", "passive")):
        add_switch(s, sw, ["Gi0/1", "Gi0/2", "Gi0/3"], {140: "DATA"})
        for p in ("Gi0/1", "Gi0/2"):
            s["devices"][sw]["ifaces"][p].update(mode="trunk", channel=2, chmode=mode)
        s["devices"][sw]["ifaces"]["Gi0/3"].update(mode="access", vlan=140)
    s["devices"]["AGG4"]["ifaces"]["Gi0/2"].update(channel=None, chmode=None)
    add_host(s, "PC-LB", "10.40.0.50", 24, "10.40.0.1", role="PC on AGG4")
    link(s, "R1", "Gi0/40", "AGG3", "Gi0/3")
    link(s, "AGG3", "Gi0/1", "AGG4", "Gi0/1")
    link(s, "AGG3", "Gi0/2", "AGG4", "Gi0/2")
    link(s, "PC-LB", "eth0", "AGG4", "Gi0/3")


def _lag_member_pred(state):
    n = Net(state)
    for sw in ("AGG3", "AGG4"):
        for p in ("Gi0/1", "Gi0/2"):
            if n.channel_pair_state(sw, p)["state"] != "bundled":
                return False, f"{sw} {p} is not bundled, so no traffic is balanced onto it"
    return ping_ok("PC-LB", SRV, "PC-LB -> SRV1")(state)


F("lag-member", "uplink left out of the load-sharing bundle",
  "Traffic between AGG3 and AGG4 should be balanced over two uplinks, but the Port-channel carries it all on one.",
  "Both uplinks between AGG3 and AGG4 are members of the Port-channel and PC-LB reaches SRV1",
  "`show etherchannel summary` on AGG3 and AGG4 lists the member ports of the bundle.",
  "AGG4 Gi0/2 was never put into channel-group 2, so only one link carries the bundle's traffic.", "show etherchannel summary",
  ios("AGG4", "interface gi0/2", "channel-group 2 mode passive"),
  "A Port-channel balances traffic only over the links that are members of it on both ends.",
  ("load", "balancing", "bonding", "switching"), _seed_lag_member, _lag_member_pred)


# -- certificates -----------------------------------------------------------------------------------------------------------


def _seed_web(s, n: int, web: str, pc_name: str, host: str, certs: dict, configured: str):
    """PC and web server on one access switch; the PC finds the server by name through the company DNS."""
    _sw_pc(s, n, f"SW-{web}", pc_name, n * 10)
    s["devices"][f"SW-{web}"]["ifaces"]["Gi0/3"].update(mode="access", vlan=n * 10)
    add_host(s, web, f"10.{n}.0.80", 24, f"10.{n}.0.1", kind="server", services=[22, 443], role=f"Web server for {host}",
             tls={"conf": tls.site(host, configured, certs[configured]["key"]), "certs": certs, "active": configured})
    link(s, web, "eth0", f"SW-{web}", "Gi0/3")
    s["devices"][pc_name]["resolv"] = {"nameservers": [SRV], "search": ["corp.local"]}
    s["devices"]["SRV1"]["dns_records"][host] = f"10.{n}.0.80"


def _tls_pred(web: str, pc_name: str, host: str):
    def pred(state):
        n = Net(state)
        r = n.resolve(pc_name, host)
        if not r["ok"] or r["ip"] != f"{state['devices'][web]['ifaces']['eth0']['ip']}":
            return False, f"{pc_name} no longer resolves {host} to {web}"
        if not n.tcp(pc_name, r["ip"], 443)["ok"]:
            return False, f"{pc_name} cannot connect to {host} on 443"
        problem = tls.verify(state["devices"][web], host)
        return (not problem), f"https://{host} from {pc_name}: {problem}"
    return pred


def _tls_keep(web: str, host: str):
    def keep(state):
        conf = state["devices"][web]["tls"]["conf"]
        return ("listen 443 ssl;" in conf and f"server_name {host};" in conf,
                f"{web} no longer serves {host} over TLS as it did")
    return keep


F("tls-expired", "web server still serving an expired certificate", "Browsers refuse https://portal.corp.local: the certificate has expired.",
  "PC-PORTAL accepts the certificate of https://portal.corp.local served by WEB-PORTAL",
  "On PC-PORTAL run `curl https://portal.corp.local`; on WEB-PORTAL read /etc/nginx/conf.d/site.conf and list /etc/nginx/certs.",
  "The renewed certificate and key are on the server, but the site file still names the 2025 pair.",
  "openssl s_client -connect portal.corp.local:443",
  sh("WEB-PORTAL", "sed -i 's/portal-2025/portal-renewed/g' /etc/nginx/conf.d/site.conf", "nginx -t", "systemctl reload nginx"),
  "Renewing a certificate changes nothing until the server is told to use the new file and reloads.",
  ("tls", "certificates", "security"),
  lambda s: _seed_web(s, 41, "WEB-PORTAL", "PC-PORTAL", "portal.corp.local",
                      {"portal-2025.crt": tls.cert("portal.corp.local", "2025-11-30", "portal-2025.key"),
                       "portal-renewed.crt": tls.cert("portal.corp.local", "2031-11-30", "portal-renewed.key")}, "portal-2025.crt"),
  _tls_pred("WEB-PORTAL", "PC-PORTAL", "portal.corp.local"), keep=_tls_keep("WEB-PORTAL", "portal.corp.local"))

F("tls-name", "web server serving the certificate of another name", "https://reports.corp.local fails with a certificate name error.",
  "PC-REPORTS accepts the certificate of https://reports.corp.local served by WEB-REPORTS",
  "Compare the name `curl` complains about with `openssl x509 -in <file> -noout -subject` on WEB-REPORTS.",
  "The site uses the certificate issued for legacy.corp.local; the one for reports.corp.local is in the same directory.",
  "openssl s_client -connect reports.corp.local:443",
  sh("WEB-REPORTS", "sed -i 's/legacy/reports/g' /etc/nginx/conf.d/site.conf", "nginx -t", "systemctl reload nginx"),
  "A certificate is accepted only for the names it was issued to, and its key has to be the matching one.",
  ("tls", "certificates", "troubleshoot"),
  lambda s: _seed_web(s, 42, "WEB-REPORTS", "PC-REPORTS", "reports.corp.local",
                      {"legacy.crt": tls.cert("legacy.corp.local", "2031-06-30", "legacy.key"),
                       "reports.crt": tls.cert("reports.corp.local", "2031-06-30", "reports.key")}, "legacy.crt"),
  _tls_pred("WEB-REPORTS", "PC-REPORTS", "reports.corp.local"), keep=_tls_keep("WEB-REPORTS", "reports.corp.local"))

# -- packet capture ---------------------------------------------------------------------------------------------------------


def _captured_pred(host: str, n: int, ip_last: int, path: str):
    """SRV1 gets answers from the host, and a saved capture on the host shows the requests and the replies."""
    def pred(state):
        ip = f"10.{n}.0.{ip_last}"
        ok, why = ping_ok("SRV1", ip, f"SRV1 -> {host}")(state)
        if not ok:
            return ok, why
        packets = (state.get("captures") or {}).get(host, {}).get("files", {}).get(path) or []
        seen = {(p["type"], p["src"], p["dst"]) for p in packets}
        if (8, SRV, ip) not in seen or (0, ip, SRV) not in seen:
            return False, f"{path} on {host} does not yet show SRV1's echo requests and {host}'s replies"
        return True, ""
    return pred


def _capture_steps(host: str, ip: str, path: str) -> list:
    return sh(host, f"tcpdump -i eth0 -w {path} icmp &") + sh("SRV1", f"ping -c 3 {ip}") + sh(host, "kill %1")


F("cap-return", "server that receives pings and never answers",
  "SRV1's check of APP-CAP (10.43.0.20) gets no answer and the application team says nothing ever arrives. "
  "Prove from a capture on APP-CAP what does arrive.",
  "SRV1 gets replies from APP-CAP and /root/app-cap.pcap on APP-CAP shows the requests and replies",
  "Start `tcpdump -i eth0 -w /root/app-cap.pcap icmp &` on APP-CAP, ping it from SRV1, `kill %1`, then `tcpdump -r` the file.",
  "The requests arrive; APP-CAP's default route points at an address nobody holds, so the replies are never sent.",
  "tcpdump -r /root/app-cap.pcap",
  sh("APP-CAP", "ip route del default", "ip route add default via 10.43.0.1") + _capture_steps("APP-CAP", "10.43.0.20", "/root/app-cap.pcap"),
  "A capture at the destination separates a lost request from a lost reply.",
  ("packet", "capture", "troubleshoot"),
  lambda s: _direct_pc(s, 43, "APP-CAP", 20, gw="10.43.0.254", kind="server", services=[22], role="Application server"),
  _captured_pred("APP-CAP", 43, 20, "/root/app-cap.pcap"))


def _seed_cap_filter(s):
    _direct_pc(s, 44, "DB-CAP", 30, kind="server", services=[22, 23], role="Database server")
    set_acl(s["devices"]["R1"], "MON-OUT", [acl_entry("deny", "icmp", "10.0.0.10/32", "10.44.0.0/24"),
                                          acl_entry("deny", "tcp", "any", "10.44.0.30/32", 23), acl_entry("permit", "ip")])
    s["devices"]["R1"]["ifaces"]["Gi0/44"]["acl_out"] = "MON-OUT"


F("cap-filter", "monitoring pings that never reach the server",
  "SRV1's check of DB-CAP (10.44.0.30) fails although the server is up. Prove from a capture on DB-CAP whether the "
  "requests arrive.",
  "SRV1 gets replies from DB-CAP and /root/db-cap.pcap on DB-CAP shows the requests and replies, with telnet still blocked",
  "Capture on DB-CAP while SRV1 pings it. If the file stays empty, look at `show access-lists` on R1.",
  "Nothing arrives: the outbound list MON-OUT on R1 drops ICMP from SRV1 to that LAN.",
  "show access-lists",
  ios("R1", "ip access-list extended MON-OUT", "no 10") + _capture_steps("DB-CAP", "10.44.0.30", "/root/db-cap.pcap"),
  "An empty capture at the destination puts the fault on the path, not on the host.",
  ("packet", "capture", "firewall"), _seed_cap_filter, _captured_pred("DB-CAP", 44, 30, "/root/db-cap.pcap"),
  keep=lambda s: ((s["devices"]["R1"]["ifaces"]["Gi0/44"]["acl_out"] == "MON-OUT" and not Net(s).tcp("SRV1", "10.44.0.30", 23)["ok"]),
                  "the MON-OUT filter was removed or loosened too far"))


try:
    from .practice_net_map import MAP
except ImportError:  # not generated yet
    MAP = {}

# lab series (the word in the slug) -> the faults that teach it; a lab of the series gets two of them
TOPICS = {
    "bonding": ("etherchannel", "duplex", "trunk-native"),
    "load-balancing": ("etherchannel", "lag-member"),
    "tls": ("tls-expired", "tls-name"),
    "packet-capture": ("cap-return", "cap-filter"),
    "dns": ("resolver", "acl-dns", "dhcp-relay"),
    "firewall": ("acl-order", "acl-dns", "ntp-filter"),
    "nat": ("nat",),
    "mtu": ("ospf-mtu",),
    "vlan": ("access-vlan", "trunk-allowed", "trunk-native", "vlan-missing", "subif-tag"),
    "routing": ("gateway", "static-nexthop", "return-route", "ospf-area", "ospf-passive", "bgp-as"),
}

pc.register(LABS, POOL, MAP, base=base, finish=finish_net, base_keep=base_keep, limitations=NET_LIMITS)

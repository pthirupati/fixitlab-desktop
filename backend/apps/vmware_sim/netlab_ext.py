"""Layer-2/3 features added to the network model in the 2026-10 curriculum extension: EtherChannel, HSRP, port security,
DHCP snooping, VTP, GRE tunnels, device management (SSH/telnet/vty ACL), NTP and syslog.

`ExtMixin` is mixed into `netlab_model.Net`; it only reads `self.s` / `self.devs` and the helpers of `Net`. Every method
derives its answer from the device configuration (nothing is a flag the learner can clear), and old sessions that predate
these fields keep working because everything is read with `.get`.
"""

from __future__ import annotations

import ipaddress

LACP = ("active", "passive")
PAGP = ("desirable", "auto")


def _ip_in(ip: str, prefix: str) -> bool:
    try:
        return ipaddress.IPv4Address(ip) in ipaddress.IPv4Network(prefix, strict=False)
    except ValueError:
        return False


class ExtMixin:
    # -- EtherChannel ----------------------------------------------------------------
    def channel_pair_state(self, dev: str, port: str) -> dict:
        """State of the bundle negotiation for a member port: {'group', 'mode', 'peer', 'state': 'none'|'bundled'|'misconfig'|'individual', 'why'}."""
        key = ("chs", dev, port)
        if key in self._memo:
            return self._memo[key]
        ifc = self.devs[dev]["ifaces"].get(port) or {}
        res = {"group": ifc.get("channel"), "mode": ifc.get("chmode"), "peer": None, "state": "none", "why": ""}
        self._memo[key] = res
        if not ifc.get("channel"):
            return res
        peer = self.peer.get((dev, port))
        if not peer or not self.is_switch(peer[0]) or not self.is_switch(dev):
            res.update(state="individual", why="no switch neighbour on this port")
            return res
        pif = self.ifc(*peer)
        res["peer"] = peer
        pm = pif.get("chmode") if pif.get("channel") else None
        mm = ifc["chmode"]
        if pm is None:
            if mm == "on":
                res.update(state="misconfig", why="this side is 'on' (static) but the neighbour is not in a channel group")
            else:
                res.update(state="individual", why="the neighbour is not in a channel group: the port works as an ordinary link")
            return res
        if mm == "on" and pm == "on":
            res.update(state="bundled")
        elif mm == "on" or pm == "on":
            res.update(state="misconfig", why=f"static 'on' against '{pm if mm == 'on' else mm}': the two ends do not negotiate the same way")
        elif (mm in LACP) != (pm in LACP):
            res.update(state="misconfig", why=f"LACP ({mm}) against PAgP ({pm}): the protocols cannot negotiate with each other")
        elif mm in ("passive", "auto") and pm in ("passive", "auto"):
            res.update(state="individual", why=f"both ends are passive ({mm}/{pm}): neither starts the negotiation, so no bundle forms")
        else:
            a, b = (ifc.get("mode"), ifc.get("allowed"), ifc.get("native")), (pif.get("mode"), pif.get("allowed"), pif.get("native"))
            if a != b:
                res.update(state="misconfig", why="member ports differ in switchport mode / allowed VLANs / native VLAN from their peers")
            else:
                res.update(state="bundled")
        return res

    def is_bundle_extra(self, dev: str, port: str) -> bool:
        """A bundled port that is not the lowest-numbered member of its bundle: the bundle counts as ONE link for spanning tree/loop maths."""
        st = self.channel_pair_state(dev, port)
        if st["state"] != "bundled":
            return False
        mine = [p for p, i in self.devs[dev]["ifaces"].items()
                if i.get("channel") == st["group"] and self.peer.get((dev, p), ("",))[0] == st["peer"][0]
                and self.channel_pair_state(dev, p)["state"] == "bundled"]
        return sorted(mine, key=_port_key)[0] != port

    def channel_summary(self, dev: str) -> list[dict]:
        groups: dict[int, dict] = {}
        for p, i in self.devs[dev]["ifaces"].items():
            if not i.get("channel"):
                continue
            st = self.channel_pair_state(dev, p)
            g = groups.setdefault(i["channel"], {"group": i["channel"], "proto": "-", "ports": [], "formed": False})
            g["proto"] = "LACP" if i.get("chmode") in LACP else "PAgP" if i.get("chmode") in PAGP else "-"
            flag = "P" if st["state"] == "bundled" else "I" if st["state"] == "individual" else "s" if st["state"] == "misconfig" else "D"
            if i.get("errdisabled"):
                flag = "D"
            g["ports"].append((p, flag))
            g["formed"] = g["formed"] or st["state"] == "bundled"
        return [groups[k] for k in sorted(groups)]

    # -- HSRP -------------------------------------------------------------------------
    def hsrp_members(self) -> dict:
        """{(segment, group, version): [(dev, ifname)]} of every L3-up interface running HSRP."""
        def build():
            out: dict = {}
            for dn, d in self.devs.items():
                for n, i in d["ifaces"].items():
                    sb = i.get("standby")
                    if not sb or not sb.get("ip") or not self.l3_up(dn, n):
                        continue
                    seg = self.attach(dn, n)
                    if seg is None:
                        continue
                    out.setdefault((seg, sb.get("group", 0), sb.get("version", 1), sb["ip"]), []).append((dn, n))
            return out
        return self._cached(("hsrp-members",), build)

    def hsrp_eff_priority(self, dev: str, name: str) -> int:
        sb = self.devs[dev]["ifaces"][name]["standby"]
        pr = int(sb.get("priority", 100))
        for t in sb.get("track", []):
            tn = t["if"]
            if tn in self.devs[dev]["ifaces"] and not self.l3_up(dev, tn):
                pr -= int(t.get("dec", 10))
        return pr

    def hsrp_state(self) -> dict:
        """{(dev, ifname): {'state': 'Active'|'Standby'|'Listen'|'Init', 'active': dev, 'vip', 'group', 'priority'}} with election history."""
        def build():
            out: dict = {}
            prev = self.s.get("hsrp_last", {})
            for key, members in self.hsrp_members().items():
                seg, group, ver, vip = key
                cands = []
                for dn, n in members:
                    sb = self.devs[dn]["ifaces"][n]["standby"]
                    cands.append((self.hsrp_eff_priority(dn, n), self.devs[dn]["ifaces"][n]["ip"], dn, n, bool(sb.get("preempt"))))
                best = max(cands, key=lambda c: (c[0], ipaddress.IPv4Address(c[1])))
                pid = f"{group}/{vip}/{ver}/{sorted(m[0] for m in members)}"
                last = prev.get(pid)
                active = best
                if last:
                    keep = next((c for c in cands if c[2] == last), None)
                    if keep and keep is not best and not best[4]:
                        active = keep
                rest = [c for c in cands if c is not active]
                standby = max(rest, key=lambda c: (c[0], ipaddress.IPv4Address(c[1]))) if rest else None
                for c in cands:
                    st = "Active" if c is active else "Standby" if c is standby else "Listen"
                    out[(c[2], c[3])] = {"state": st, "active": active[2], "active_ip": active[1], "standby": standby[2] if standby else None,
                                         "standby_ip": standby[1] if standby else None,
                                         "vip": vip, "group": group, "priority": c[0], "preempt": c[4], "pid": pid, "members": len(cands)}
            return out
        return self._cached(("hsrp-state",), build)

    def hsrp_vips(self, dev: str) -> list[tuple[str, str]]:
        return [(n, st["vip"]) for (d, n), st in self.hsrp_state().items() if d == dev and st["state"] == "Active"]

    def hsrp_vip_conflicts(self) -> list[dict]:
        """Routers in the same (segment, group) that disagree on the virtual IP."""
        by: dict = {}
        for (seg, group, ver, vip), members in self.hsrp_members().items():
            by.setdefault((seg, group, ver), []).append((vip, members))
        return [{"group": g, "vips": sorted(v for v, _ in lst), "members": [m for _, ms in lst for m in ms]} for (_, g, _), lst in by.items() if len(lst) > 1]

    # -- port security ----------------------------------------------------------------
    def macs_behind(self, dev: str, port: str) -> list[str]:
        peer = self.peer.get((dev, port))
        if not peer:
            return []
        pd = self.devs[peer[0]]
        if pd["kind"] == "switch":
            return []
        return [pd["mac"]] + list(pd.get("extra_macs", []))

    def psec_state(self, dev: str, port: str) -> dict:
        """Port-security verdict: {'enabled','violation','secure': bool, 'macs': [...], 'bad': [...] }."""
        ifc = self.devs[dev]["ifaces"][port]
        ps = ifc.get("psec")
        res = {"enabled": bool(ps), "violation": (ps or {}).get("violation", "shutdown"), "violating": False, "bad": [], "macs": []}
        if not ps or ifc.get("mode") != "access":
            return res
        seen = self.macs_behind(dev, port)
        allowed = list(ps.get("macs", []))
        mx = int(ps.get("max", 1))
        res["macs"] = allowed
        bad = []
        if ps.get("sticky") or allowed:
            learned = list(allowed)
            for m in seen:
                if m in learned:
                    continue
                if ps.get("sticky") and len(learned) < mx:
                    learned.append(m)
                else:
                    bad.append(m)
        else:
            for k, m in enumerate(seen):
                if k >= mx:
                    bad.append(m)
        res["bad"] = bad
        res["violating"] = bool(bad)
        return res

    # -- DHCP snooping ----------------------------------------------------------------
    def snoop_blocks(self, src_dev: str, src_if: str, client: str, cif: str) -> str | None:
        """Why DHCP snooping would drop a server reply travelling from (src_dev, src_if) to the client (None = it passes)."""
        sp = self.peer.get((src_dev, self.phys(src_dev, src_if)))
        cp = self.peer.get((client, self.phys(client, cif)))
        if not sp or not cp or not self.is_switch(sp[0]) or not self.is_switch(cp[0]):
            return None
        seg = self.attach(client, cif)
        vlan = self.vlan_of_segment(seg)
        # BFS over switches from the server's switch to the client's switch, remembering the ingress port toward the server
        start, goal = sp[0], cp[0]
        prev: dict = {start: (None, sp[1])}
        queue = [start]
        while queue:
            sw = queue.pop(0)
            if sw == goal:
                break
            for p in self.devs[sw]["ifaces"]:
                nb = self.peer.get((sw, p))
                if not nb or not self.is_switch(nb[0]) or nb[0] in prev or not self.link_state(sw, p)["up"]:
                    continue
                if vlan is not None and not (self._port_carries(sw, self.ifc(sw, p), vlan) and self._port_carries(nb[0], self.ifc(*nb), vlan)):
                    continue
                prev[nb[0]] = (sw, nb[1])
                queue.append(nb[0])
        if goal not in prev:
            return None
        sw = goal
        while sw is not None:
            par, ingress = prev[sw]
            cfg = self.devs[sw].get("snooping")
            if cfg and cfg.get("enabled") and (vlan is None or vlan in cfg.get("vlans", [])):
                if not self.ifc(sw, ingress).get("snoop_trust"):
                    return f"DHCP snooping on {sw} drops the server reply: {sw} {ingress} is an untrusted port"
            sw = par
        return None

    # -- VTP --------------------------------------------------------------------------
    def vtp_sync(self) -> bool:
        """Apply one round of VTP advertisements to `self.devs` (mutates the VLAN databases). Returns True when something changed."""
        switches = [d for d, v in self.devs.items() if v["kind"] == "switch" and v.get("vtp") and v["vtp"].get("mode") != "off"]
        changed = False
        adj: dict[str, set] = {s: set() for s in switches}
        for (d, p), (d2, p2) in self.peer.items():
            if d in adj and d2 in adj and d != d2:
                a, b = self.ifc(d, p), self.ifc(d2, p2)
                if a["mode"] == "trunk" and b["mode"] == "trunk" and self.link_state(d, p)["up"]:
                    adj[d].add(d2)
        for src in switches:
            vs = self.devs[src]["vtp"]
            if vs["mode"] == "transparent":
                continue
            seen, stack = {src}, [src]
            while stack:
                x = stack.pop()
                for y in adj[x]:
                    if y in seen:
                        continue
                    vy = self.devs[y]["vtp"]
                    if vs.get("domain") is None:
                        continue
                    if vy.get("domain") is None and vy["mode"] != "transparent":
                        vy["domain"] = vs["domain"]  # a switch with no domain joins the first one it hears
                    if vy["domain"] != vs["domain"] or (vy.get("password") or None) != (vs.get("password") or None):
                        continue
                    seen.add(y)
                    if vy["mode"] == "transparent":
                        stack.append(y)  # transparent switches relay (version 2) but keep their own database
                        continue
                    if int(vs["rev"]) > int(vy["rev"]):
                        self.devs[y]["vlans"] = dict(self.devs[src]["vlans"])
                        vy["rev"] = int(vs["rev"])
                        changed = True
                    stack.append(y)
        return changed

    # -- MAC address table -------------------------------------------------------------
    def mac_table(self, sw: str) -> list[tuple[int, str, str]]:
        """[(vlan, mac, port)] a switch has learned: every attached device whose frames reach it, with the port they arrive on."""
        rows: list[tuple[int, str, str]] = []
        for dn, d in self.devs.items():
            if dn == sw:
                continue
            for n, i in d["ifaces"].items():
                if (d["kind"] == "switch" and not n.startswith("Vl")) or n.startswith(("Lo", "Tu")) or not i["admin_up"]:
                    continue
                if d["kind"] == "switch":
                    continue
                seg = self.attach(dn, n)
                if seg is None or seg[0] not in ("v", "p"):
                    continue
                peer = self.peer.get((dn, self.phys(dn, n)))
                if not peer or not self.is_switch(peer[0]):
                    continue
                vlan = self.vlan_of_segment(seg) or 0
                # path from the device's switch to `sw` over switch-to-switch links
                prev = {peer[0]: (None, None)}
                queue = [peer[0]]
                while queue:
                    x = queue.pop(0)
                    if x == sw:
                        break
                    for p in self.devs[x]["ifaces"]:
                        nb = self.peer.get((x, p))
                        if not nb or not self.is_switch(nb[0]) or nb[0] in prev or not self.link_state(x, p)["up"]:
                            continue
                        if vlan and not (self._port_carries(x, self.ifc(x, p), vlan) and self._port_carries(nb[0], self.ifc(*nb), vlan)):
                            continue
                        if vlan and not (self.forwarding(x, p, vlan) and self.forwarding(nb[0], nb[1], vlan)):
                            continue
                        prev[nb[0]] = (x, nb[1])
                        queue.append(nb[0])
                if sw not in prev:
                    continue
                port = peer[1] if peer[0] == sw else prev[sw][1]
                mac = d["mac"] if d["kind"] != "router" or n == d["order"][0] else d["mac"]
                row = (vlan, mac, port)
                if row not in rows:
                    rows.append(row)
        return sorted(rows, key=lambda r: (r[0], r[2]))

    # -- GRE tunnels ------------------------------------------------------------------
    def _tunnel_candidates(self) -> list[tuple[str, str]]:
        return [(dn, n) for dn, d in self.devs.items() for n, i in d["ifaces"].items() if i.get("tunnel") and i["admin_up"]]

    def tunnel_src_ip(self, dev: str, name: str) -> str | None:
        t = self.devs[dev]["ifaces"][name]["tunnel"]
        src = t.get("src")
        if not src:
            return None
        if src in self.devs[dev]["ifaces"]:
            i = self.devs[dev]["ifaces"][src]
            return i["ip"] if i["ip"] and self.l3_up(dev, src) and not i.get("tunnel") else None
        return src if any(i["ip"] == src for i in self.devs[dev]["ifaces"].values()) else None

    def tunnel_peer(self, dev: str, name: str):
        """The far-end tunnel interface that mirrors this one (source/destination swapped, same mode), or None."""
        t = self.devs[dev]["ifaces"][name]["tunnel"]
        dst, mysrc = t.get("dst"), self.tunnel_src_ip(dev, name)
        if not dst or not mysrc:
            return None
        for dn, d in self.devs.items():
            for n, i in d["ifaces"].items():
                u = i.get("tunnel")
                if not u or not i["admin_up"] or (dn, n) == (dev, name):
                    continue
                if u.get("dst") == mysrc and self.tunnel_src_ip(dn, n) == dst and u.get("mode", "gre") == t.get("mode", "gre") and u.get("key") == t.get("key"):
                    return dn, n
        return None

    def tunnels_up(self) -> dict:
        """{(dev, tunnel): (peer, reason)} for tunnels that carry traffic. Three-stage: underlay with all tunnels down; tentative with
        the candidates up; any tunnel whose destination is then routed through a tunnel is recursive and goes down."""
        if self._tun is not None:
            return self._tun
        from .netlab_model import Net  # local: avoids an import cycle
        self._tun = {}
        cands = self._tunnel_candidates()
        if not cands:
            return self._tun
        net0 = Net(self.s, tun={})
        stage1 = {}
        for dn, n in cands:
            peer = self.tunnel_peer(dn, n)
            if not peer:
                continue
            t = self.devs[dn]["ifaces"][n]["tunnel"]
            src = net0.tunnel_src_ip(dn, n)
            fwd = net0.trace(dn, t["dst"], proto="gre", src_ip=src, no_err=True, size=100)
            if not fwd["ok"]:
                continue
            back = net0.trace(peer[0], src, proto="gre", src_ip=t["dst"], no_err=True, size=100, reply=True)
            if back["ok"]:
                stage1[(dn, n)] = (peer, "up")
        net1 = Net(self.s, tun=stage1)
        final = {}
        for (dn, n), v in stage1.items():
            t = self.devs[dn]["ifaces"][n]["tunnel"]
            rt = net1.lookup(dn, t["dst"], with_bgp=True)
            if rt and rt["oif"].startswith("Tu"):
                continue
            final[(dn, n)] = v
        self._tun = final
        return final

    def tunnel_why_down(self, dev: str, name: str) -> str:
        ifc = self.devs[dev]["ifaces"][name]
        t = ifc.get("tunnel") or {}
        if not ifc["admin_up"]:
            return "administratively down"
        if not t.get("dst"):
            return "tunnel destination is not configured"
        src = self.tunnel_src_ip(dev, name)
        if not src:
            return "tunnel source is not configured or its interface is down"
        if (dev, name) in self.tunnels_up():
            return ""
        from .netlab_model import Net
        net0 = Net(self.s, tun={})
        peer = self.tunnel_peer(dev, name)
        fwd = net0.trace(dev, t["dst"], proto="gre", src_ip=src, no_err=True, size=100)
        if not fwd["ok"]:
            return f"underlay: {fwd['reason'] or fwd['kind']} (the destination {t['dst']} is not reachable from {src})"
        if not peer:
            return "the far end has no matching tunnel (source/destination/mode/key do not mirror this end)"
        back = net0.trace(peer[0], src, proto="gre", src_ip=t["dst"], no_err=True, size=100, reply=True)
        if not back["ok"]:
            return f"underlay: the far end cannot reach {src} ({back['reason'] or back['kind']})"
        return "recursive routing: the route to the tunnel destination points into the tunnel itself"

    # -- management plane -------------------------------------------------------------
    def mgmt_listening(self, dev: str, port: int) -> bool | None:
        """Does this IOS device accept this management TCP port? None when the device has no management model (use services)."""
        d = self.devs[dev]
        if d["os"] != "ios":
            return None
        m = d.get("mgmt")
        if m is None:
            return None
        vty = m.get("vty", {})
        transports = vty.get("transport", ["telnet", "ssh"])
        login_ok = (vty.get("login") == "local" and bool(m.get("users"))) or (vty.get("login") in (None, "line") and bool(vty.get("password"))) or vty.get("login") == "none"
        if port == 23:
            return "telnet" in transports and login_ok
        if port == 22:
            return "ssh" in transports and bool(m.get("rsa")) and bool(m.get("domain")) and login_ok
        return None

    # -- NTP / syslog ----------------------------------------------------------------
    def ntp_status(self, dev: str) -> dict:
        d = self.devs[dev]
        cfg = d.get("ntp") or {}
        res = {"synced": False, "server": None, "stratum": 16, "reason": "no ntp server configured", "tried": []}
        if cfg.get("master"):
            return {"synced": True, "server": "127.127.1.1", "stratum": 8, "reason": "", "tried": []}
        src_ip = None
        if cfg.get("source"):
            si = d["ifaces"].get(cfg["source"])
            src_ip = si["ip"] if si and self.l3_up(dev, cfg["source"]) else None
        for srv in cfg.get("servers", []):
            tr = self.trace(dev, srv, "udp", dport=123, sport=123, src_ip=src_ip)
            if not tr["ok"]:
                res["tried"].append((srv, tr["reason"] or tr["kind"]))
                res["reason"] = f"{srv} is unreachable: {tr['reason'] or tr['kind']}"
                continue
            owner = tr["dst_dev"]
            od = self.devs[owner]
            if not (any(str(x) in ("123", "ntp") for x in od["services"]) or (od.get("ntp") or {}).get("master")):
                res["tried"].append((srv, "nothing answers NTP"))
                res["reason"] = f"{srv} does not run an NTP server"
                continue
            back = self.trace(owner, tr["src_ip"], "udp", dport=123, sport=123, src_ip=srv, reply=True, sess=tr["sess"])
            if not back["ok"]:
                res["reason"] = f"{srv} replies are lost: {back['reason'] or back['kind']}"
                continue
            allow = od.get("ntp_allow")
            if allow and not any(_ip_in(tr["src_ip"], a) for a in allow):
                res["tried"].append((srv, "restrict"))
                res["reason"] = f"{srv} ignores requests from {tr['src_ip']} (its restrict list allows {', '.join(allow)})"
                continue
            return {"synced": True, "server": srv, "stratum": 3, "reason": "", "tried": res["tried"], "src_ip": tr["src_ip"]}
        return res

    def syslog_delivers(self, dev: str) -> dict:
        d = self.devs[dev]
        hosts = d.get("syslog") or []
        res = {"ok": False, "reason": "no logging host configured", "hosts": []}
        for h in hosts:
            tr = self.trace(dev, h["ip"], "udp", dport=514, src_ip=None)
            if not tr["ok"]:
                res["reason"] = f"{h['ip']} unreachable: {tr['reason'] or tr['kind']}"
                continue
            od = self.devs[tr["dst_dev"]]
            if not any(str(x) in ("514", "syslog") for x in od["services"]):
                res["reason"] = f"{h['ip']} has no syslog listener"
                continue
            res["hosts"].append(h["ip"])
            res["ok"] = True
            res["reason"] = ""
        return res


def _port_key(p: str):
    import re
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", p)]

"""IOS commands for the features added in the curriculum extension: EtherChannel, HSRP, port security, DHCP snooping, VTP, GRE,
SSH/telnet/vty hardening, NTP, syslog, OSPF stub/priority/redistribution, BGP policy (prefix-lists, route-maps, next-hop-self),
static NAT, and the show commands for all of them. Registered into the tables of `netlab_cisco` at import time."""

from __future__ import annotations

import ipaddress
import re

from . import netlab_boot as boot
from . import netlab_model as nm
from .netlab_cisco import (CFG, CFG_BGP, CFG_IF, CFG_LINE, CFG_OSPF, CFG_RMAP, EXEC, Ctx, _cur_ifs, _each, _need_switch, fmt_mac, if_state, parse_vlan_list, reg)

SECRET_MIN = 4


def _mac_in(text: str) -> str | None:
    h = re.sub(r"[.:\-]", "", text.lower())
    if not re.fullmatch(r"[0-9a-f]{12}", h):
        return None
    return ":".join(h[i:i + 2] for i in range(0, 12, 2))


def _mgmt(c: Ctx) -> dict:
    if c.d.get("mgmt") is None:
        c.d["mgmt"] = {"domain": None, "rsa": False, "users": [], "ssh_version": 1, "enable_secret": None, "enable_password": None, "pw_encrypt": False,
                       "vty": {"transport": ["telnet", "ssh"], "login": None, "password": None, "acl_in": None}}
    return c.d["mgmt"]


def _bad(c: Ctx, msg: str = "% Invalid input detected at '^' marker.") -> None:
    c.fail(msg)


@reg(CFG, "ip routing")
def _(c):
    c.d["ip_routing"] = True
    c.touch()


@reg(CFG, "no ip routing")
def _(c):
    c.d["ip_routing"] = False
    c.touch()


# =====================================================================================
# management plane
# =====================================================================================

@reg(CFG, "ip domain-name <x>")
def _(c):
    _mgmt(c)["domain"] = c.args["x"]
    c.touch()


@reg(CFG, "ip domain name <x>")
def _(c):
    _mgmt(c)["domain"] = c.args["x"]
    c.touch()


@reg(CFG, "no ip domain-name")
def _(c):
    _mgmt(c)["domain"] = None
    c.touch()


@reg(CFG, "crypto key generate rsa")
def _(c):
    _gen_keys(c)


@reg(CFG, "crypto key generate rsa <x...>")
def _(c):
    _gen_keys(c)


def _gen_keys(c: Ctx) -> None:
    m = _mgmt(c)
    if not m["domain"]:
        c.fail("% Please define a domain-name first.")
        return
    m["rsa"] = True
    host = f"{c.d['hostname']}.{m['domain']}"
    c.say(f"The name for the keys will be: {host}", "% The key modulus size is 1024 bits", "% Generating 1024 bit RSA keys, keys will be non-exportable...[OK]",
          "*%SSH-5-ENABLED: SSH 1.99 has been enabled")
    c.touch()


@reg(CFG, "crypto key zeroize rsa")
def _(c):
    _mgmt(c)["rsa"] = False
    c.touch()


@reg(CFG, "username <name> <x...>")
def _(c):
    toks = c.args["x"]
    kind = next((t for t in toks if t in ("secret", "password")), None)
    if kind is None or toks.index(kind) + 1 >= len(toks):
        _bad(c, "% Incomplete command.")
        return
    pw = " ".join(toks[toks.index(kind) + 1:])
    priv = 1
    if "privilege" in toks and toks.index("privilege") + 1 < len(toks) and toks[toks.index("privilege") + 1].isdigit():
        priv = int(toks[toks.index("privilege") + 1])
    m = _mgmt(c)
    m["users"] = [u for u in m["users"] if u["name"] != c.args["name"]]
    m["users"].append({"name": c.args["name"], "kind": kind, "pw": pw, "priv": priv})
    c.touch()


@reg(CFG, "no username <name>")
def _(c):
    m = _mgmt(c)
    m["users"] = [u for u in m["users"] if u["name"] != c.args["name"]]
    c.touch()


@reg(CFG, "enable secret <x...>")
def _(c):
    _mgmt(c)["enable_secret"] = " ".join(c.args["x"])
    c.touch()


@reg(CFG, "enable password <x...>")
def _(c):
    _mgmt(c)["enable_password"] = " ".join(c.args["x"])
    c.touch()


@reg(CFG, "no enable password")
def _(c):
    _mgmt(c)["enable_password"] = None
    c.touch()


@reg(CFG, "no enable secret")
def _(c):
    _mgmt(c)["enable_secret"] = None
    c.touch()


@reg(CFG, "service password-encryption")
def _(c):
    _mgmt(c)["pw_encrypt"] = True
    c.touch()


@reg(CFG, "no service password-encryption")
def _(c):
    _mgmt(c)["pw_encrypt"] = False
    c.touch()


@reg(CFG, "service <x...>")
def _(c):
    pass


@reg(CFG, "no service <x...>")
def _(c):
    pass


@reg(CFG, "ip ssh version <n>")
def _(c):
    if c.args["n"] not in ("1", "2"):
        _bad(c)
        return
    _mgmt(c)["ssh_version"] = int(c.args["n"])
    c.touch()


@reg(CFG, "line vty <a> <b>")
def _(c):
    _mgmt(c)
    c.cli.update(mode="line", line="vty")


@reg(CFG, "line <x...>")
def _(c):
    toks = c.args["x"]
    if toks[0].lower()[:3] in ("con", "aux"):
        c.cli.update(mode="line", line="con")
    else:
        _bad(c)


@reg(CFG_LINE, "transport input <x...>")
def _(c):
    if c.cli.get("line") != "vty":
        return
    want = [t.lower() for t in c.args["x"]]
    out = []
    for t in want:
        if t == "all":
            out += ["telnet", "ssh"]
        elif t == "none":
            pass
        elif t in ("ssh", "telnet"):
            out.append(t)
        else:
            _bad(c)
            return
    _mgmt(c)["vty"]["transport"] = sorted(set(out), key=["telnet", "ssh"].index)
    c.touch()


@reg(CFG_LINE, "transport output <x...>")
def _(c):
    pass


@reg(CFG_LINE, "login local")
def _(c):
    if c.cli.get("line") == "vty":
        _mgmt(c)["vty"]["login"] = "local"
        c.touch()


@reg(CFG_LINE, "login")
def _(c):
    if c.cli.get("line") == "vty":
        _mgmt(c)["vty"]["login"] = "line"
        c.touch()


@reg(CFG_LINE, "no login")
def _(c):
    if c.cli.get("line") == "vty":
        _mgmt(c)["vty"]["login"] = "none"
        c.touch()


@reg(CFG_LINE, "password <x...>")
def _(c):
    if c.cli.get("line") == "vty":
        _mgmt(c)["vty"]["password"] = " ".join(c.args["x"])
        c.touch()


@reg(CFG_LINE, "access-class <acl> in")
def _(c):
    if c.cli.get("line") == "vty":
        _mgmt(c)["vty"]["acl_in"] = c.args["acl"]
        c.touch()


@reg(CFG_LINE, "no access-class <acl> in")
def _(c):
    if c.cli.get("line") == "vty":
        _mgmt(c)["vty"]["acl_in"] = None
        c.touch()


@reg(CFG_LINE, "exec-timeout <x...>")
def _(c):
    pass


@reg(CFG_LINE, "logging synchronous")
def _(c):
    pass


@reg(CFG_LINE, "privilege level <n>")
def _(c):
    pass


@reg(EXEC, "show ip ssh")
def _(c):
    m = c.d.get("mgmt") or {}
    if m.get("rsa") and m.get("domain"):
        c.say(f"SSH Enabled - version {'2.0' if m.get('ssh_version') == 2 else '1.99'}", "Authentication timeout: 120 secs; Authentication retries: 3")
    else:
        c.say("SSH Disabled - version 1.99", "%Please create RSA keys (of at least 768 bits size) to enable SSH v2." if not m.get("rsa") else "%Please define a domain-name.")


# =====================================================================================
# NTP / syslog
# =====================================================================================

def _ntp(c: Ctx) -> dict:
    if c.d.get("ntp") is None:
        c.d["ntp"] = {"servers": [], "source": None, "master": False}
    return c.d["ntp"]


@reg(CFG, "ntp server <ip>")
def _(c):
    if not nm.ip_ok(c.args["ip"]):
        _bad(c, "% Unrecognized host or address, or the name cannot be resolved (no DNS in this lab)")
        return
    n = _ntp(c)
    if c.args["ip"] not in n["servers"]:
        n["servers"].append(c.args["ip"])
    c.touch()


@reg(CFG, "ntp server <ip> <x...>")
def _(c):
    if not nm.ip_ok(c.args["ip"]):
        _bad(c, "% Unrecognized host or address")
        return
    n = _ntp(c)
    if c.args["ip"] not in n["servers"]:
        n["servers"].append(c.args["ip"])
    c.touch()


@reg(CFG, "no ntp server <ip>")
def _(c):
    n = _ntp(c)
    n["servers"] = [x for x in n["servers"] if x != c.args["ip"]]
    c.touch()


@reg(CFG, "ntp source <if>")
def _(c):
    i = nm.canon_if(c.args["if"])
    if not i or i not in c.d["ifaces"]:
        c.fail("% Invalid interface")
        return
    _ntp(c)["source"] = i
    c.touch()


@reg(CFG, "no ntp source")
def _(c):
    _ntp(c)["source"] = None
    c.touch()


@reg(CFG, "ntp master")
def _(c):
    _ntp(c)["master"] = True
    c.touch()


@reg(CFG, "ntp master <n>")
def _(c):
    _ntp(c)["master"] = True
    c.touch()


@reg(CFG, "no ntp master")
def _(c):
    _ntp(c)["master"] = False
    c.touch()


@reg(CFG, "clock <x...>")
def _(c):
    pass


@reg(EXEC, "show ntp status")
def _(c):
    st = c.net.ntp_status(c.dev_name)
    if st["synced"]:
        c.say(f"Clock is synchronized, stratum {st['stratum']}, reference is {st['server']}", "nominal freq is 250.0000 Hz, actual freq is 249.9990 Hz, precision is 2**18",
              "reference time is E7A1B2C3.4D5E6F70 (10:42:17.302 UTC)", "clock offset is 0.4120 msec, root delay is 1.00 msec")
    else:
        c.say("Clock is unsynchronized, stratum 16, no reference clock", "nominal freq is 250.0000 Hz, actual freq is 250.0000 Hz, precision is 2**18",
              "reference time is 00000000.00000000 (00:00:00.000 UTC Mon Jan 1 1900)", f"% lab note: {st['reason']}")


@reg(EXEC, "show ntp associations")
def _(c):
    cfg = c.d.get("ntp") or {}
    st = c.net.ntp_status(c.dev_name)
    c.say("      address         ref clock       st   when   poll reach  delay  offset   disp")
    for s in cfg.get("servers", []):
        ok = st["synced"] and st["server"] == s
        c.say(f"{'*~' if ok else ' ~'}{s:<16}{'.INIT.' if not ok else '.GPS.':<16}{3 if ok else 16:<5}{'12' if ok else '-':<7}64    {'377' if ok else '0':<6}1.000   0.412  0.030")
    c.say(" * sys.peer, # selected, + candidate, - outlyer, x falseticker, ~ configured")


@reg(CFG, "logging host <ip>")
def _(c):
    _log_host(c, c.args["ip"])


@reg(CFG, "logging <x...>")
def _(c):
    t = c.args["x"]
    if nm.ip_ok(t[0]):
        _log_host(c, t[0])


@reg(CFG, "no logging <x...>")
def _(c):
    t = c.args["x"]
    ip = t[1] if t[0] == "host" and len(t) > 1 else t[0]
    c.d["syslog"] = [h for h in c.d.get("syslog", []) if h["ip"] != ip]
    c.touch()


def _log_host(c: Ctx, ip: str) -> None:
    if not nm.ip_ok(ip):
        _bad(c, "% Invalid host address")
        return
    lst = c.d.setdefault("syslog", [])
    if not any(h["ip"] == ip for h in lst):
        lst.append({"ip": ip})
    c.touch()


@reg(EXEC, "show logging history")
def _(c):
    c.say("Syslog History Table: 1 maximum table entry, 1 table entry")


# =====================================================================================
# EtherChannel
# =====================================================================================

@reg(CFG_IF, "channel-group <n> mode <m>")
def _(c):
    if _need_switch(c):
        return
    if not c.args["n"].isdigit() or not 1 <= int(c.args["n"]) <= 64:
        _bad(c)
        return
    if c.args["m"] not in ("on", "active", "passive", "desirable", "auto"):
        _bad(c)
        return
    _each(c, lambda i: i.update(channel=int(c.args["n"]), chmode=c.args["m"]))
    c.say(f"Creating a port-channel interface Port-channel {c.args['n']}")


@reg(CFG_IF, "no channel-group")
def _(c):
    _each(c, lambda i: i.update(channel=None, chmode=None))


@reg(CFG_IF, "no channel-group <x...>")
def _(c):
    _each(c, lambda i: i.update(channel=None, chmode=None))


def _show_etherchannel(c: Ctx) -> None:
    rows = c.net.channel_summary(c.dev_name)
    c.say("Flags:  D - down        P - bundled in port-channel", "        I - stand-alone s - suspended", "        S - Layer2      U - in use", "",
          f"Number of channel-groups in use: {len(rows)}", f"Number of aggregators:           {len(rows)}", "", "Group  Port-channel  Protocol    Ports",
          "------+-------------+-----------+-----------------------------------------------")
    for g in rows:
        flag = "SU" if g["formed"] else "SD"
        ports = " ".join(f"{nm.full_if(p).replace('GigabitEthernet', 'Gi').replace('FastEthernet', 'Fa')}({f})" for p, f in sorted(g["ports"]))
        c.say(f"{g['group']:<7}Po{g['group']}({flag}){'':<5}{g['proto']:<12}{ports}")


@reg(EXEC, "show etherchannel summary")
def _(c): _show_etherchannel(c)


@reg(EXEC, "show etherchannel")
def _(c): _show_etherchannel(c)


@reg(EXEC, "show etherchannel port-channel")
def _(c): _show_etherchannel(c)


# =====================================================================================
# HSRP
# =====================================================================================

def _sb(i: dict, g: int) -> dict:
    sb = i.get("standby")
    if not sb:
        sb = i["standby"] = {"group": g, "ip": None, "priority": 100, "preempt": False, "version": 1, "track": []}
    return sb


def _standby(c: Ctx, remove: bool) -> None:
    t = c.args["x"]
    if t and t[0] == "version":
        if remove:
            return
        if len(t) < 2:
            c.fail("% Incomplete command.")
            return
        if t[1] not in ("1", "2"):
            _bad(c)
            return
        _each(c, lambda i: _sb(i, 0).update(version=int(t[1])) if i.get("standby") else i.update(standby={"group": 0, "ip": None, "priority": 100, "preempt": False, "version": int(t[1]), "track": []}))
        return
    g = 0
    if t and t[0].isdigit():
        g = int(t[0])
        t = t[1:]
    if not t:
        if remove:
            _each(c, lambda i: i.update(standby=None) if i.get("standby") and i["standby"]["group"] == g else None)
        return
    key = t[0]
    if not remove and ((key in ("ip", "priority", "track", "name") and len(t) < 2) or (key == "ip" and not nm.ip_ok(t[1]))):
        c.fail("% Incomplete command." if len(t) < 2 else "% Invalid input detected at '^' marker.")
        return

    def apply(i):
        if remove:
            sb = i.get("standby")
            if not sb or sb["group"] != g:
                return
            if key == "ip":
                sb["ip"] = None
            elif key == "preempt":
                sb["preempt"] = False
            elif key == "priority":
                sb["priority"] = 100
            elif key == "track" and len(t) > 1:
                tn = nm.canon_if(t[1])
                sb["track"] = [x for x in sb["track"] if x["if"] != tn]
            return
        sb = _sb(i, g)
        sb["group"] = g
        if key == "ip" and len(t) > 1 and nm.ip_ok(t[1]):
            sb["ip"] = t[1]
        elif key == "priority" and len(t) > 1 and t[1].isdigit() and 0 <= int(t[1]) <= 255:
            sb["priority"] = int(t[1])
        elif key == "preempt":
            sb["preempt"] = True
        elif key == "track" and len(t) > 1:
            tn = nm.canon_if(t[1])
            dec = int(t[2]) if len(t) > 2 and t[2].isdigit() else 10
            sb["track"] = [x for x in sb["track"] if x["if"] != tn] + [{"if": tn, "dec": dec}]
        elif key in ("name", "authentication", "timers", "mac-address", "follow"):
            pass
        else:
            c.fail("% Invalid input detected at '^' marker.")
    _each(c, apply)


@reg(CFG_IF, "standby <x...>")
def _(c): _standby(c, False)


@reg(CFG_IF, "no standby <x...>")
def _(c): _standby(c, True)


def _show_standby(c: Ctx, brief: bool) -> None:
    net = c.net
    st = {k: v for k, v in net.hsrp_state().items() if k[0] == c.dev_name}
    rows = []
    for n in c.d["order"]:
        sb = c.d["ifaces"][n].get("standby")
        if not sb or not sb.get("ip"):
            continue
        s = st.get((c.dev_name, n))
        rows.append((n, sb, s))
    if brief:
        c.say("                     P indicates configured to preempt.", "                     |",
              f"{'Interface':<11}{'Grp':<5}{'Pri P':<7}{'State':<9}{'Active':<16}{'Standby':<16}Virtual IP")
        for n, sb, s in rows:
            act = s["active_ip"] if s else "unknown"
            stb = s["standby_ip"] if s and s["standby_ip"] else "unknown"
            short = nm.full_if(n).replace("GigabitEthernet", "Gi").replace("FastEthernet", "Fa")
            c.say(f"{short:<11}{sb['group']:<5}{(str(s['priority']) if s else str(sb['priority'])):<4}{'P' if sb['preempt'] else ' ':<3}{(s['state'] if s else 'Init'):<9}"
                  f"{'local' if s and s['state'] == 'Active' else act:<16}{'local' if s and s['state'] == 'Standby' else stb:<16}{sb['ip']}")
        return
    for n, sb, s in rows:
        c.say(f"{nm.full_if(n)} - Group {sb['group']}", f"  State is {s['state'] if s else 'Init'}", f"  Virtual IP address is {sb['ip']}",
              f"  Hello time 3 sec, hold time 10 sec", f"  Preemption {'enabled' if sb['preempt'] else 'disabled'}",
              f"  Active router is {('local' if s and s['state'] == 'Active' else (s['active'] if s else 'unknown'))}",
              f"  Standby router is {('local' if s and s['state'] == 'Standby' else (s['standby'] if s and s['standby'] else 'unknown'))}",
              f"  Priority {s['priority'] if s else sb['priority']} (configured {sb['priority']})")
        for t in sb.get("track", []):
            c.say(f"    Track interface {nm.full_if(t['if'])} state {'Up' if c.net.l3_up(c.dev_name, t['if']) else 'Down'} decrement {t['dec']}")
    for cf in net.hsrp_vip_conflicts():
        if any(m[0] == c.dev_name for m in cf["members"]):
            c.say(f"%HSRP-4-DIFFVIP1: Group {cf['group']} routers disagree on the virtual IP: {', '.join(cf['vips'])}")


@reg(EXEC, "show standby")
def _(c): _show_standby(c, False)


@reg(EXEC, "show standby brief")
def _(c): _show_standby(c, True)


# =====================================================================================
# port security
# =====================================================================================

def _psec_ports(c: Ctx):
    return _cur_ifs(c)


@reg(CFG_IF, "switchport port-security")
def _(c):
    if _need_switch(c):
        return
    for i in _cur_ifs(c):
        if i["mode"] != "access":
            c.fail(f"Command rejected: {nm.full_if(i['name'])} is a trunk port.")
            return
        if not i.get("psec"):
            i["psec"] = {"max": 1, "violation": "shutdown", "sticky": False, "macs": []}
    c.touch()


@reg(CFG_IF, "switchport port-security <x...>")
def _(c):
    if _need_switch(c):
        return
    t = [x.lower() for x in c.args["x"]]
    for i in _cur_ifs(c):
        if i["mode"] != "access":
            c.fail(f"Command rejected: {nm.full_if(i['name'])} is a trunk port.")
            return
        ps = i.get("psec")
        if ps is None:
            c.fail("% Port security must be enabled on the interface first: `switchport port-security`.")
            return
        if t[0] == "maximum" and len(t) > 1 and t[1].isdigit() and 1 <= int(t[1]) <= 4097:
            ps["max"] = int(t[1])
        elif t[0] == "violation" and len(t) > 1 and t[1] in ("shutdown", "restrict", "protect"):
            ps["violation"] = t[1]
        elif t[0] == "mac-address" and len(t) > 1 and t[1] == "sticky":
            if len(t) > 2:
                m = _mac_in(t[2])
                if not m:
                    _bad(c)
                    return
                if m not in ps["macs"]:
                    ps["macs"].append(m)
            ps["sticky"] = True
        elif t[0] == "mac-address" and len(t) > 1:
            m = _mac_in(t[1])
            if not m:
                _bad(c)
                return
            if m not in ps["macs"]:
                ps["macs"].append(m)
        elif t[0] == "aging":
            pass
        else:
            _bad(c)
            return
    c.touch()


@reg(CFG_IF, "no switchport port-security")
def _(c):
    _each(c, lambda i: i.update(psec=None))


@reg(CFG_IF, "no switchport port-security <x...>")
def _(c):
    t = [x.lower() for x in c.args["x"]]

    def f(i):
        ps = i.get("psec")
        if not ps:
            return
        if t[0] == "maximum":
            ps["max"] = 1
        elif t[0] == "violation":
            ps["violation"] = "shutdown"
        elif t[0] == "mac-address" and len(t) > 1 and t[1] == "sticky":
            if len(t) > 2:
                m = _mac_in(t[2])
                if m in ps["macs"]:
                    ps["macs"].remove(m)
            else:
                ps["sticky"] = False
                ps["macs"] = []
        elif t[0] == "mac-address" and len(t) > 1:
            m = _mac_in(t[1])
            if m in ps["macs"]:
                ps["macs"].remove(m)
    _each(c, f)


def _clear_psec(c: Ctx, ifname: str | None, sticky_only: bool) -> None:
    for n, i in c.d["ifaces"].items():
        if ifname and n != ifname:
            continue
        ps = i.get("psec")
        if ps:
            ps["macs"] = []


@reg(EXEC, "clear port-security sticky")
def _(c): _clear_psec(c, None, True)


@reg(EXEC, "clear port-security sticky interface <if>")
def _(c):
    n = nm.canon_if(c.args["if"])
    if not n or n not in c.d["ifaces"]:
        c.fail("% Invalid interface")
        return
    _clear_psec(c, n, True)


@reg(EXEC, "clear port-security all")
def _(c): _clear_psec(c, None, False)


@reg(EXEC, "clear port-security dynamic")
def _(c): _clear_psec(c, None, False)


@reg(EXEC, "clear port-security dynamic interface <if>")
def _(c):
    n = nm.canon_if(c.args["if"])
    if n in c.d["ifaces"]:
        _clear_psec(c, n, False)


@reg(EXEC, "clear port-security all interface <if>")
def _(c):
    n = nm.canon_if(c.args["if"])
    if n in c.d["ifaces"]:
        _clear_psec(c, n, False)


def _show_psec(c: Ctx, only: str | None = None) -> None:
    net = c.net
    rows = [(n, i) for n, i in c.d["ifaces"].items() if i.get("psec") and (only is None or n == only)]
    if only:
        if not rows:
            c.say(f"Port Security              : Disabled")
            return
        for n, i in rows:
            ps, st = i["psec"], net.psec_state(c.dev_name, n)
            c.say(f"Port Security              : Enabled", f"Port Status                : {'Secure-shutdown' if i['errdisabled'] else 'Secure-up'}",
                  f"Violation Mode             : {ps['violation'].capitalize()}", "Aging Time                 : 0 mins", "Aging Type                 : Absolute",
                  "SecureStatic Address Aging : Disabled", f"Maximum MAC Addresses      : {ps['max']}", f"Total MAC Addresses        : {len(ps['macs'])}",
                  f"Configured MAC Addresses   : {0 if ps['sticky'] else len(ps['macs'])}", f"Sticky MAC Addresses       : {len(ps['macs']) if ps['sticky'] else 0}",
                  f"Last Source Address:Vlan   : {fmt_mac(st['bad'][0]) + ':' + str(i['vlan']) if st['bad'] else '0000.0000.0000:0'}",
                  f"Security Violation Count   : {1 if i['errdisabled'] else 0}")
        return
    c.say("Secure Port  MaxSecureAddr  CurrentAddr  SecurityViolation  Security Action", "                (Count)       (Count)          (Count)",
          "--------------------------------------------------------------------")
    for n, i in rows:
        ps = i["psec"]
        c.say(f"{nm.full_if(n).replace('GigabitEthernet', 'Gi'):<13}{ps['max']:<15}{len(ps['macs']):<13}{1 if i['errdisabled'] else 0:<19}{ps['violation'].capitalize()}")
    c.say("----------------------------------------------------------------------")


@reg(EXEC, "show port-security")
def _(c): _show_psec(c)


@reg(EXEC, "show port-security interface <if>")
def _(c):
    n = nm.canon_if(c.args["if"])
    if not n or n not in c.d["ifaces"]:
        c.fail("% Invalid interface")
        return
    _show_psec(c, n)


@reg(EXEC, "show port-security address")
def _(c):
    c.say("               Secure Mac Address Table", "-------------------------------------------------------------------",
          "Vlan    Mac Address       Type                          Ports   Remaining Age", "----    -----------       ----                          -----   -------------")
    for n, i in c.d["ifaces"].items():
        ps = i.get("psec")
        if ps:
            for m in ps["macs"]:
                c.say(f"{i['vlan']:<8}{fmt_mac(m):<18}{'SecureSticky' if ps['sticky'] else 'SecureConfigured':<30}{nm.full_if(n).replace('GigabitEthernet', 'Gi'):<8}-")


# =====================================================================================
# DHCP snooping
# =====================================================================================

def _snoop(c: Ctx) -> dict:
    if c.d.get("snooping") is None:
        c.d["snooping"] = {"enabled": False, "vlans": []}
    return c.d["snooping"]


@reg(CFG, "ip dhcp snooping")
def _(c):
    if _need_switch(c):
        return
    _snoop(c)["enabled"] = True
    c.touch()


@reg(CFG, "no ip dhcp snooping")
def _(c):
    if _need_switch(c):
        return
    _snoop(c)["enabled"] = False
    c.touch()


@reg(CFG, "ip dhcp snooping vlan <list>")
def _(c):
    v = parse_vlan_list(c.args["list"])
    if v is None or _need_switch(c):
        _bad(c)
        return
    sn = _snoop(c)
    sn["vlans"] = sorted(set(sn["vlans"]) | set(v))
    c.touch()


@reg(CFG, "no ip dhcp snooping vlan <list>")
def _(c):
    v = parse_vlan_list(c.args["list"])
    if v is None or _need_switch(c):
        _bad(c)
        return
    sn = _snoop(c)
    sn["vlans"] = sorted(set(sn["vlans"]) - set(v))
    c.touch()


@reg(CFG, "ip dhcp snooping information option")
def _(c): pass


@reg(CFG, "no ip dhcp snooping information option")
def _(c): pass


@reg(CFG_IF, "ip dhcp snooping trust")
def _(c): _each(c, lambda i: i.update(snoop_trust=True))


@reg(CFG_IF, "no ip dhcp snooping trust")
def _(c): _each(c, lambda i: i.update(snoop_trust=False))


@reg(CFG_IF, "ip dhcp snooping limit rate <n>")
def _(c): pass


@reg(EXEC, "show ip dhcp snooping")
def _(c):
    sn = c.d.get("snooping") or {"enabled": False, "vlans": []}
    c.say(f"Switch DHCP snooping is {'enabled' if sn['enabled'] else 'disabled'}", "DHCP snooping is configured on following VLANs:",
          ",".join(str(v) for v in sn["vlans"]) or "none", "Insertion of option 82 is enabled", "Interface                  Trusted    Allow option    Rate limit (pps)",
          "-----------------------    -------    ------------    ----------------")
    for n in c.d["order"]:
        i = c.d["ifaces"][n]
        if i.get("snoop_trust"):
            c.say(f"{nm.full_if(n):<27}{'yes':<11}{'yes':<16}unlimited")


# =====================================================================================
# VTP
# =====================================================================================

def _vtp(c: Ctx) -> dict | None:
    if _need_switch(c):
        return None
    if c.d.get("vtp") is None:
        c.d["vtp"] = {"mode": "server", "domain": None, "rev": 0, "version": 1, "password": None}
    return c.d["vtp"]


@reg(CFG, "vtp mode <m>")
def _(c):
    v = _vtp(c)
    if v is None:
        return
    if c.args["m"] not in ("server", "client", "transparent", "off"):
        _bad(c)
        return
    v["mode"] = c.args["m"]
    c.say(f"Setting device to VTP {c.args['m'].upper()} mode.")
    c.touch()


@reg(CFG, "vtp domain <d>")
def _(c):
    v = _vtp(c)
    if v is None:
        return
    if v["domain"] != c.args["d"]:
        v["rev"] = 0
    v["domain"] = c.args["d"]
    c.say(f"Changing VTP domain name to {c.args['d']}")
    c.touch()


@reg(CFG, "vtp password <p>")
def _(c):
    v = _vtp(c)
    if v:
        v["password"] = c.args["p"]
        c.say("Setting device VLAN database password to " + c.args["p"])
        c.touch()


@reg(CFG, "no vtp password")
def _(c):
    v = _vtp(c)
    if v:
        v["password"] = None
        c.touch()


@reg(CFG, "vtp version <n>")
def _(c):
    v = _vtp(c)
    if v and c.args["n"] in ("1", "2", "3"):
        v["version"] = int(c.args["n"])
        c.touch()


@reg(EXEC, "show vtp status")
def _(c):
    v = c.d.get("vtp")
    if not v:
        c.say("VTP Version capable             : 1 to 3", "VTP version running             : 1", "VTP Domain Name                   : ", "VTP Operating Mode                : Server",
              "Configuration Revision            : 0")
        return
    c.say(f"VTP Version capable             : 1 to 3", f"VTP version running             : {v['version']}", f"VTP Domain Name                   : {v['domain'] or ''}",
          f"VTP Pruning Mode                  : Disabled", f"VTP Traps Generation              : Disabled",
          f"Device ID                         : {fmt_mac(c.d['mac'])}", f"Configuration last modified by 0.0.0.0 at 3-1-93 00:00:00",
          f"VTP Operating Mode                : {v['mode'].capitalize()}", f"Maximum VLANs supported locally   : 1005",
          f"Number of existing VLANs          : {len(c.d['vlans']) + 4}", f"Configuration Revision            : {v['rev']}")


# =====================================================================================
# GRE tunnels
# =====================================================================================

def _tun(c: Ctx):
    return [i for i in _cur_ifs(c) if i.get("tunnel")]


@reg(CFG_IF, "tunnel source <x>")
def _(c):
    t = _tun(c)
    if not t:
        c.fail("% Not a tunnel interface")
        return
    n = nm.canon_if(c.args["x"])
    for i in t:
        if n and n in c.d["ifaces"]:
            i["tunnel"]["src"] = n
        elif nm.ip_ok(c.args["x"]):
            i["tunnel"]["src"] = c.args["x"]
        else:
            c.fail("% Invalid tunnel source")
            return
    c.touch()


@reg(CFG_IF, "tunnel destination <ip>")
def _(c):
    t = _tun(c)
    if not t or not nm.ip_ok(c.args["ip"]):
        _bad(c)
        return
    for i in t:
        i["tunnel"]["dst"] = c.args["ip"]
    c.touch()


@reg(CFG_IF, "tunnel mode <x...>")
def _(c):
    t = _tun(c)
    if not t:
        _bad(c)
        return
    m = " ".join(c.args["x"])
    if m not in ("gre ip", "gre"):
        c.fail("% This lab models `tunnel mode gre ip` only (IPsec and other tunnel modes are not modelled).")
        return
    c.touch()


@reg(CFG_IF, "tunnel key <n>")
def _(c):
    for i in _tun(c):
        i["tunnel"]["key"] = c.args["n"]
    c.touch()


@reg(CFG_IF, "no tunnel key")
def _(c):
    for i in _tun(c):
        i["tunnel"]["key"] = None
    c.touch()


@reg(CFG_IF, "keepalive <x...>")
def _(c): pass


# =====================================================================================
# OSPF extras
# =====================================================================================

@reg(CFG_OSPF, "no passive-interface default")
def _(c):
    c.d["ospf"]["passive_default"] = False
    c.d["ospf"]["active"] = []
    c.touch()


@reg(CFG_OSPF, "area <a> stub")
def _(c):
    st = c.d["ospf"].setdefault("stub_areas", [])
    if c.args["a"] not in st:
        st.append(c.args["a"])
    c.touch()


@reg(CFG_OSPF, "no area <a> stub")
def _(c):
    c.d["ospf"]["stub_areas"] = [a for a in c.d["ospf"].get("stub_areas", []) if a != c.args["a"]]
    c.touch()


@reg(CFG_OSPF, "redistribute <x...>")
def _(c):
    t = c.args["x"]
    if t[0] not in ("static", "connected"):
        c.fail(f"% '{t[0]}' redistribution is not modelled (static and connected are).")
        return
    lst = c.d["ospf"].setdefault("redistribute", [])
    lst[:] = [r for r in lst if r["proto"] != t[0]]
    lst.append({"proto": t[0], "subnets": "subnets" in t})
    c.touch()


@reg(CFG_OSPF, "no redistribute <x...>")
def _(c):
    t = c.args["x"]
    c.d["ospf"]["redistribute"] = [r for r in c.d["ospf"].get("redistribute", []) if r["proto"] != t[0]]
    c.touch()


@reg(CFG_OSPF, "default-information originate")
def _(c):
    c.d["ospf"]["default_originate"] = True
    c.touch()


@reg(CFG_OSPF, "default-information originate always")
def _(c):
    c.d["ospf"]["default_originate"] = "always"
    c.touch()


@reg(CFG_OSPF, "no default-information originate")
def _(c):
    c.d["ospf"]["default_originate"] = False
    c.touch()


@reg(CFG_OSPF, "auto-cost reference-bandwidth <n>")
def _(c):
    if not c.args["n"].isdigit() or not 1 <= int(c.args["n"]) <= 4294967:
        _bad(c)
        return
    c.d["ospf"]["ref_bw"] = int(c.args["n"])
    c.say("% OSPF: Reference bandwidth is changed.", "        Please ensure reference bandwidth is consistent across all routers.")
    c.touch()


@reg(CFG_OSPF, "no auto-cost reference-bandwidth")
def _(c):
    c.d["ospf"].pop("ref_bw", None)
    c.touch()


@reg(CFG_IF, "ip ospf priority <n>")
def _(c):
    if not c.args["n"].isdigit() or int(c.args["n"]) > 255:
        _bad(c)
        return
    _each(c, lambda i: i["ospf"].update(priority=int(c.args["n"])))


@reg(CFG_IF, "no ip ospf priority")
def _(c):
    _each(c, lambda i: i["ospf"].pop("priority", None))


@reg(CFG_IF, "ip ospf network <x...>")
def _(c):
    t = " ".join(c.args["x"])
    if t not in ("point-to-point", "broadcast"):
        c.fail("% This lab models `ip ospf network point-to-point|broadcast`.")
        return
    _each(c, lambda i: i["ospf"].update(network=t))


@reg(CFG_IF, "no ip ospf network")
def _(c):
    _each(c, lambda i: i["ospf"].pop("network", None))


# =====================================================================================
# prefix-lists, route-maps, BGP policy
# =====================================================================================

def _plen_parse(txt: str):
    try:
        n = ipaddress.IPv4Network(txt, strict=False)
    except ValueError:
        return None
    return n


@reg(CFG, "ip prefix-list <name> <x...>")
def _(c):
    t = c.args["x"]
    seq = None
    if t[0] == "seq" and len(t) > 1 and t[1].isdigit():
        seq, t = int(t[1]), t[2:]
    if len(t) < 2 or t[0] not in ("permit", "deny"):
        _bad(c)
        return
    n = _plen_parse(t[1])
    if n is None:
        _bad(c, "% Invalid prefix format")
        return
    ge = le = None
    k = 2
    while k + 1 < len(t):
        if t[k] == "ge" and t[k + 1].isdigit():
            ge = int(t[k + 1])
        elif t[k] == "le" and t[k + 1].isdigit():
            le = int(t[k + 1])
        else:
            _bad(c)
            return
        k += 2
    if (ge is not None and ge < n.prefixlen) or (le is not None and ge is not None and le < ge) or (le is not None and le > 32):
        c.fail("% Invalid prefix range for " + t[1] + ", make sure: len < ge-value <= le-value")
        return
    lst = c.d.setdefault("prefix_lists", {}).setdefault(c.args["name"], [])
    if seq is None:
        seq = (max((e["seq"] for e in lst), default=0) // 5 + 1) * 5
    lst[:] = [e for e in lst if e["seq"] != seq]
    lst.append({"seq": seq, "action": t[0], "prefix": str(n), "ge": ge, "le": le})
    c.touch()


@reg(CFG, "no ip prefix-list <name>")
def _(c):
    c.d.setdefault("prefix_lists", {}).pop(c.args["name"], None)
    c.touch()


@reg(CFG, "no ip prefix-list <name> <x...>")
def _(c):
    t = c.args["x"]
    lst = c.d.setdefault("prefix_lists", {}).get(c.args["name"], [])
    if t[0] == "seq" and len(t) > 1 and t[1].isdigit():
        lst[:] = [e for e in lst if e["seq"] != int(t[1])]
    c.touch()


@reg(CFG, "route-map <name> <action>")
def _(c):
    _rmap(c, c.args["name"], c.args["action"], None)


@reg(CFG, "route-map <name> <action> <seq>")
def _(c):
    _rmap(c, c.args["name"], c.args["action"], c.args["seq"])


def _rmap(c: Ctx, name: str, action: str, seq: str | None) -> None:
    if action not in ("permit", "deny") or (seq is not None and not seq.isdigit()):
        _bad(c)
        return
    lst = c.d.setdefault("route_maps", {}).setdefault(name, [])
    s = int(seq) if seq else 10
    e = next((x for x in lst if x["seq"] == s), None)
    if e is None:
        e = {"seq": s, "action": action, "match_pl": None, "match_acl": None, "set_lp": None, "set_med": None, "prepend": [], "set_weight": None}
        lst.append(e)
    e["action"] = action
    c.cli.update(mode="route-map", rmap=name, rseq=s)
    c.touch()


@reg(CFG, "no route-map <name>")
def _(c):
    c.d.setdefault("route_maps", {}).pop(c.args["name"], None)
    c.touch()


def _rm_entry(c: Ctx) -> dict:
    return next(x for x in c.d["route_maps"][c.cli["rmap"]] if x["seq"] == c.cli["rseq"])


@reg(CFG_RMAP, "match ip address prefix-list <name>")
def _(c):
    _rm_entry(c)["match_pl"] = c.args["name"]
    c.touch()


@reg(CFG_RMAP, "match ip address <acl>")
def _(c):
    _rm_entry(c)["match_acl"] = c.args["acl"]
    c.touch()


@reg(CFG_RMAP, "set local-preference <n>")
def _(c):
    if not c.args["n"].isdigit():
        _bad(c)
        return
    _rm_entry(c)["set_lp"] = int(c.args["n"])
    c.touch()


@reg(CFG_RMAP, "set metric <n>")
def _(c):
    if not c.args["n"].isdigit():
        _bad(c)
        return
    _rm_entry(c)["set_med"] = int(c.args["n"])
    c.touch()


@reg(CFG_RMAP, "set weight <n>")
def _(c):
    if not c.args["n"].isdigit():
        _bad(c)
        return
    _rm_entry(c)["set_weight"] = int(c.args["n"])
    c.touch()


@reg(CFG_RMAP, "set as-path prepend <x...>")
def _(c):
    if not all(a.isdigit() for a in c.args["x"]):
        _bad(c)
        return
    _rm_entry(c)["prepend"] = list(c.args["x"])
    c.touch()


def _nbr(c: Ctx, ip: str):
    from .netlab_cisco import _nb
    return _nb(c, ip)


@reg(CFG_BGP, "neighbor <ip> next-hop-self")
def _(c):
    n = _nbr(c, c.args["ip"])
    if n:
        n["next_hop_self"] = True
        c.touch()


@reg(CFG_BGP, "no neighbor <ip> next-hop-self")
def _(c):
    n = _nbr(c, c.args["ip"])
    if n:
        n["next_hop_self"] = False
        c.touch()


@reg(CFG_BGP, "neighbor <ip> route-map <name> <dir>")
def _(c):
    n = _nbr(c, c.args["ip"])
    if n and c.args["dir"] in ("in", "out"):
        n["route_map_" + c.args["dir"]] = c.args["name"]
        c.touch()
    elif n:
        _bad(c)


@reg(CFG_BGP, "no neighbor <ip> route-map <name> <dir>")
def _(c):
    n = _nbr(c, c.args["ip"])
    if n and c.args["dir"] in ("in", "out"):
        n["route_map_" + c.args["dir"]] = None
        c.touch()


@reg(CFG_BGP, "neighbor <ip> prefix-list <name> <dir>")
def _(c):
    n = _nbr(c, c.args["ip"])
    if n and c.args["dir"] in ("in", "out"):
        n["prefix_list_" + c.args["dir"]] = c.args["name"]
        c.touch()
    elif n:
        _bad(c)


@reg(CFG_BGP, "no neighbor <ip> prefix-list <name> <dir>")
def _(c):
    n = _nbr(c, c.args["ip"])
    if n and c.args["dir"] in ("in", "out"):
        n["prefix_list_" + c.args["dir"]] = None
        c.touch()


@reg(CFG_BGP, "neighbor <ip> weight <n>")
def _(c):
    n = _nbr(c, c.args["ip"])
    if n and c.args["n"].isdigit():
        n["weight"] = int(c.args["n"])
        c.touch()


@reg(CFG_BGP, "neighbor <ip> soft-reconfiguration inbound")
def _(c): pass


@reg(CFG_BGP, "neighbor <ip> send-community <x...>")
def _(c): pass


@reg(CFG_BGP, "neighbor <ip> send-community")
def _(c): pass


@reg(EXEC, "show ip prefix-list")
def _(c):
    for name, es in c.d.get("prefix_lists", {}).items():
        c.say(f"ip prefix-list {name}: {len(es)} entries")
        for e in sorted(es, key=lambda x: x["seq"]):
            c.say(f"   seq {e['seq']} {e['action']} {e['prefix']}" + (f" ge {e['ge']}" if e["ge"] is not None else "") + (f" le {e['le']}" if e["le"] is not None else ""))


@reg(EXEC, "show route-map")
def _(c):
    for name, es in c.d.get("route_maps", {}).items():
        for e in sorted(es, key=lambda x: x["seq"]):
            c.say(f"route-map {name}, {e['action']}, sequence {e['seq']}", "  Match clauses:")
            if e["match_pl"]:
                c.say(f"    ip address prefix-lists: {e['match_pl']}")
            if e["match_acl"]:
                c.say(f"    ip address ({e['match_acl']})")
            c.say("  Set clauses:")
            if e["set_lp"] is not None:
                c.say(f"    local-preference {e['set_lp']}")
            if e["set_med"] is not None:
                c.say(f"    metric {e['set_med']}")
            if e["prepend"]:
                c.say(f"    as-path prepend {' '.join(str(x) for x in e['prepend'])}")
            if e["set_weight"] is not None:
                c.say(f"    weight {e['set_weight']}")


@reg(EXEC, "show ip bgp neighbors <ip> <what...>")
def _(c):
    net = c.net
    ip, what = c.args["ip"], " ".join(c.args["what"]).lower()
    s = next((x for x in net.bgp_sessions() if x["dev"] == c.dev_name and x["neighbor"] == ip), None)
    if s is None:
        c.say("% No such neighbor")
        return
    net.bgp_table()
    if what.startswith("advertised"):
        rows = getattr(net, "_bgp_sent", {}).get((c.dev_name, s["peer"]), [])
    elif what.startswith("received") or what == "routes":
        rows = [(pfx, p) for pfx, t in net.bgp_table().get(c.dev_name, {}).items() for p in t["paths"] if p["from"] == ip]
    else:
        c.fail("% only advertised-routes, received-routes and routes are modelled")
        return
    if s["state"] != "Established":
        c.say("% Neighbor is not established: no routes to show")
        return
    c.say("     Network          Next Hop            Metric LocPrf Weight Path")
    for pfx, p in sorted(rows, key=lambda r: int(r[0].network_address)):
        c.say(f" *>  {str(pfx):<17}{p['nh'] if p['nh'] != '0.0.0.0' else '0.0.0.0':<20}{p['med']:<7}{p['lp']:<7}{p['weight']:<7}{' '.join(str(x) for x in p['as_path'])} i".rstrip())
    c.say("", f"Total number of prefixes {len(rows)}")


@reg(EXEC, "show ip bgp <prefix>")
def _(c):
    net = c.net
    try:
        pfx = ipaddress.IPv4Network(c.args["prefix"], strict=False)
    except ValueError:
        _bad(c)
        return
    t = net.bgp_table().get(c.dev_name, {}).get(pfx)
    if not t:
        c.say("% Network not in table")
        return
    c.say(f"BGP routing table entry for {pfx}, version {len(t['paths'])}", f"Paths: ({len(t['paths'])} available, best #{1 if t['best'] else 0})")
    for k, p in enumerate(t["paths"], 1):
        c.say(f"  {' '.join(str(x) for x in p['as_path']) or 'Local'}", f"    {p['nh']} from {p['from'] or '0.0.0.0'} ({p['peer'] or c.dev_name})",
              f"      Origin IGP, metric {p['med']}, localpref {p['lp']}, valid, {p['learned'] if p['learned'] != 'ebgp' else 'external'}" + (", best" if p is t['best'] else "")
              + ("" if p['valid'] else " (inaccessible next hop)"))


# =====================================================================================
# static NAT
# =====================================================================================

@reg(CFG, "ip nat inside source static <x...>")
def _(c):
    t = c.args["x"]
    proto = None
    if t[0] in ("tcp", "udp"):
        proto, t = t[0], t[1:]
        if len(t) != 4 or not (nm.ip_ok(t[0]) and nm.ip_ok(t[2]) and t[1].isdigit() and t[3].isdigit()):
            _bad(c)
            return
        e = {"proto": proto, "local": t[0], "lport": int(t[1]), "global": t[2], "gport": int(t[3])}
    else:
        if len(t) != 2 or not (nm.ip_ok(t[0]) and nm.ip_ok(t[1])):
            _bad(c)
            return
        e = {"local": t[0], "global": t[1]}
    nat = c.d.setdefault("nat", {})
    st = nat.setdefault("static", [])
    st[:] = [x for x in st if not (x["local"] == e["local"] and x.get("proto") == e.get("proto") and x.get("lport") == e.get("lport"))]
    st.append(e)
    c.touch()


@reg(CFG, "no ip nat inside source static <x...>")
def _(c):
    t = c.args["x"]
    nat = c.d.setdefault("nat", {})
    if t[0] in ("tcp", "udp"):
        t = t[1:]
    nat["static"] = [x for x in nat.get("static", []) if x["local"] != t[0]]
    c.touch()


# =====================================================================================
# show: MAC table, ip interface, tunnel
# =====================================================================================

@reg(EXEC, "show mac address-table")
def _(c): _show_mac(c, None, None)


@reg(EXEC, "show mac address-table dynamic")
def _(c): _show_mac(c, None, None)


@reg(EXEC, "show mac address-table vlan <v>")
def _(c): _show_mac(c, c.args["v"], None)


@reg(EXEC, "show mac address-table interface <if>")
def _(c): _show_mac(c, None, c.args["if"])


@reg(EXEC, "show mac address-table address <mac>")
def _(c): _show_mac(c, None, None, mac=c.args["mac"])


@reg(EXEC, "show mac-address-table")
def _(c): _show_mac(c, None, None)


@reg(EXEC, "clear mac address-table dynamic")
def _(c): pass


def _show_mac(c: Ctx, vlan, ifname, mac=None) -> None:
    if c.d["kind"] != "switch":
        c.fail("% Invalid input detected at '^' marker.")
        return
    want_if = nm.canon_if(ifname) if ifname else None
    want_mac = _mac_in(mac) if mac else None
    c.say("          Mac Address Table", "-------------------------------------------", "", "Vlan    Mac Address       Type        Ports", "----    -----------       --------    -----")
    n = 0
    for v, m, port in c.net.mac_table(c.dev_name):
        if vlan and str(v) != str(vlan):
            continue
        if want_if and port != want_if:
            continue
        if want_mac and m != want_mac:
            continue
        c.say(f"{v:<8}{fmt_mac(m):<18}{'DYNAMIC':<12}{nm.full_if(port).replace('GigabitEthernet', 'Gi').replace('FastEthernet', 'Fa')}")
        n += 1
    c.say(f"Total Mac Addresses for this criterion: {n}")


@reg(EXEC, "show ip interface <if>")
def _(c):
    n = nm.canon_if(c.args["if"])
    if not n or n not in c.d["ifaces"]:
        c.fail("% Invalid interface name")
        return
    i = c.d["ifaces"][n]
    status, proto = if_state(c.net, c.dev_name, n)
    c.say(f"{nm.full_if(n)} is {status}, line protocol is {proto}")
    if i["ip"]:
        c.say(f"  Internet address is {i['ip']}/{i['plen']}")
    else:
        c.say("  Internet protocol processing disabled")
        return
    c.say(f"  MTU is {i['mtu']} bytes", f"  Helper address is {', '.join(i['helper']) if i['helper'] else 'not set'}",
          f"  Outgoing access list is {i['acl_out'] or 'not set'}", f"  Inbound  access list is {i['acl_in'] or 'not set'}",
          f"  Network address translation is {'enabled, interface is ' + i['nat'] if i['nat'] else 'disabled'}")
    sb = i.get("standby")
    if sb and sb.get("ip"):
        c.say(f"  Virtual (HSRP) address is {sb['ip']}")


# =====================================================================================
# DHCP server (IOS)
# =====================================================================================

from .netlab_cisco import CFG_DHCP  # noqa: E402


def _pool(c: Ctx) -> dict:
    return next(p for p in c.d["dhcp_pools"] if p.get("name") == c.cli["pool"])


@reg(CFG, "ip dhcp pool <name>")
def _(c):
    pools = c.d.setdefault("dhcp_pools", [])
    if not any(p.get("name") == c.args["name"] for p in pools):
        pools.append({"name": c.args["name"], "network": None, "range": None, "gw": None, "dns": [], "search": [], "excluded": [], "lease": 1})
    c.cli.update(mode="dhcp", pool=c.args["name"])
    c.touch()


@reg(CFG, "no ip dhcp pool <name>")
def _(c):
    c.d["dhcp_pools"] = [p for p in c.d.get("dhcp_pools", []) if p.get("name") != c.args["name"]]
    c.touch()


@reg(CFG_DHCP, "network <ip> <mask>")
def _(c):
    plen = nm.mask_to_plen(c.args["mask"])
    if not nm.ip_ok(c.args["ip"]) or plen is None:
        _bad(c)
        return
    _pool(c)["network"] = str(ipaddress.IPv4Network(f"{c.args['ip']}/{plen}", strict=False))
    c.touch()


@reg(CFG_DHCP, "default-router <ip>")
def _(c):
    if not nm.ip_ok(c.args["ip"]):
        _bad(c)
        return
    _pool(c)["gw"] = c.args["ip"]
    c.touch()


@reg(CFG_DHCP, "dns-server <x...>")
def _(c):
    if not all(nm.ip_ok(x) for x in c.args["x"]):
        _bad(c)
        return
    _pool(c)["dns"] = list(c.args["x"])
    c.touch()


@reg(CFG_DHCP, "domain-name <x>")
def _(c):
    _pool(c)["search"] = [c.args["x"]]
    c.touch()


@reg(CFG_DHCP, "lease <x...>")
def _(c):
    _pool(c)["lease"] = " ".join(c.args["x"])
    c.touch()


@reg(CFG_DHCP, "no default-router")
def _(c):
    _pool(c)["gw"] = None
    c.touch()


@reg(CFG, "ip dhcp excluded-address <a>")
def _(c): _excl(c, c.args["a"], c.args["a"], True)


@reg(CFG, "ip dhcp excluded-address <a> <b>")
def _(c): _excl(c, c.args["a"], c.args["b"], True)


@reg(CFG, "no ip dhcp excluded-address <a>")
def _(c): _excl(c, c.args["a"], c.args["a"], False)


@reg(CFG, "no ip dhcp excluded-address <a> <b>")
def _(c): _excl(c, c.args["a"], c.args["b"], False)


def _excl(c: Ctx, a: str, b: str, add: bool) -> None:
    if not (nm.ip_ok(a) and nm.ip_ok(b)) or ipaddress.IPv4Address(a) > ipaddress.IPv4Address(b):
        _bad(c)
        return
    lst = c.d.setdefault("dhcp_excluded", [])
    if add:
        if [a, b] not in lst:
            lst.append([a, b])
    else:
        c.d["dhcp_excluded"] = [x for x in lst if x != [a, b]]
    c.touch()


@reg(EXEC, "show ip dhcp pool")
def _(c):
    net = c.net
    for p in c.d.get("dhcp_pools", []):
        if not p.get("network"):
            continue
        n = ipaddress.IPv4Network(p["network"], strict=False)
        free = net.dhcp_free_addresses(c.dev_name, p)
        leased = sum(1 for v in c.state["leases"].values() if v.get("server_dev") == c.dev_name and v["ip"] in n)
        c.say(f"Pool {p.get('name') or 'POOL'} :", f" Utilization mark (high/low)    : 100 / 0", f" Total addresses                : {n.num_addresses - 2}",
              f" Leased addresses               : {leased}", f" Excluded addresses             : {n.num_addresses - 2 - leased - len(free)}", f" Pending event                  : none",
              f" Network {n.network_address} {n.netmask}", f"   Default router: {p.get('gw') or 'not set'}", f"   Free addresses: {len(free)}", "")


@reg(EXEC, "show ip dhcp binding")
def _(c):
    c.say("Bindings from all pools not associated with VRF:", f"{'IP address':<16}{'Client-ID/Hardware address':<30}{'Lease expiration':<24}Type", "")
    for cl, v in sorted(c.state["leases"].items()):
        if v.get("server_dev") == c.dev_name:
            mac = c.state["devices"].get(cl, {}).get("mac", "00:1a:2b:00:00:00")
            c.say(f"{v['ip']:<16}{fmt_mac(mac):<30}{'Oct 27 2026 11:00 PM':<24}Automatic")


@reg(EXEC, "clear ip dhcp binding <x>")
def _(c):
    t = c.args["x"]
    keep = {k: v for k, v in c.state["leases"].items() if not (v.get("server_dev") == c.dev_name and (t == "*" or v["ip"] == t))}
    c.state["leases"].clear()
    c.state["leases"].update(keep)


# =====================================================================================
# everyday commands an engineer types (added after fuzzing the console)
# =====================================================================================

@reg(EXEC, "show ip route <ip> <mask>")
def _(c):
    plen = nm.mask_to_plen(c.args["mask"])
    if not nm.ip_ok(c.args["ip"]) or plen is None:
        _bad(c)
        return
    pfx = ipaddress.IPv4Network(f"{c.args['ip']}/{plen}", strict=False)
    rows = [r for r in c.net.rib(c.dev_name) if r["prefix"] == pfx]
    if not rows:
        c.say("% Subnet not in table")
        return
    r = sorted(rows, key=lambda x: (x["ad"], x["metric"]))[0]
    names = {"C": "connected", "S": "static", "O": "ospf 1", "B": "bgp"}
    c.say(f"Routing entry for {pfx}", f"  Known via \"{names.get(r['src'], r['src'])}\", distance {r['ad']}, metric {r['metric']}" + (", type extern 2" if r.get("e2") else ""),
          "  Routing Descriptor Blocks:", f"  * {r['via'] or 'directly connected'}, via {nm.full_if(r['oif'])}", f"      Route metric is {r['metric']}, traffic share count is 1")


@reg(EXEC, "show vlan id <n>")
def _(c):
    if c.d["kind"] != "switch":
        _bad(c)
        return
    n = c.args["n"]
    if n not in c.d["vlans"]:
        c.say(f"VLAN id {n} not found in current VLAN database")
        return
    ports = [nm.full_if(p).replace("GigabitEthernet", "Gi").replace("FastEthernet", "Fa") for p, i in c.d["ifaces"].items() if i["mode"] == "access" and str(i["vlan"]) == n and not p.startswith("Vl")]
    c.say("VLAN Name                             Status    Ports", "---- -------------------------------- --------- -------------------------------",
          f"{n:<4} {c.d['vlans'][n]:<32} {'active':<9} {', '.join(ports)}")


@reg(EXEC, "show vlan summary")
def _(c):
    c.say(f"Number of existing VLANs           : {len(c.d['vlans']) + 4}", f"Number of existing VTP VLANs       : {len(c.d['vlans']) + 4}", "Number of existing extended VLANs  : 0")


def _stp_cmds(c: Ctx, kind: str, ifname: str | None = None) -> None:
    if c.d["kind"] != "switch":
        c.fail("% Spanning tree is not running on this device")
        return
    net = c.net
    vlans = sorted(int(v) for v in c.d["vlans"])
    if kind == "summary":
        mode = c.d["stp"].get("mode", "rapid-pvst")
        c.say(f"Switch is in {mode} mode", "Root bridge for: " + (", ".join(f"VLAN{v:04d}" for v in vlans if net.stp(v)["root"].get(c.dev_name) == c.dev_name) or "none"),
              "Extended system ID           is enabled", "Portfast Default             is disabled", "PortFast BPDU Guard Default  is disabled",
              "", f"{'Name':<21}{'Blocking':<10}{'Listening':<10}{'Learning':<9}{'Forwarding':<11}STP Active", "-" * 70)
        for v in vlans:
            if not net.stp_enabled(c.dev_name, v):
                continue
            st = net.stp(v)
            ports = [(p, st["roles"].get((c.dev_name, p), "designated")) for p in c.d["order"] if net.link_state(c.dev_name, p)["up"] and not p.startswith("Vl")]
            blk = sum(1 for _, r in ports if r == "alternate")
            c.say(f"{('VLAN%04d' % v):<21}{blk:<10}{0:<10}{0:<9}{len(ports) - blk:<11}{len(ports)}")
        return
    if kind == "root":
        c.say(f"{'':<17}{'Root':<10}{'Hello Max Fwd'}", f"{'Vlan':<17}{'Cost':<10}{'Time Age Dly  Root Port'}", "-" * 66)
        for v in vlans:
            if not net.stp_enabled(c.dev_name, v):
                continue
            st = net.stp(v)
            root = st["root"].get(c.dev_name, c.dev_name)
            rp = [p for (s, p), r in st["roles"].items() if s == c.dev_name and r == "root"]
            rb = net.bridge_id(root, v)
            c.say(f"{('VLAN%04d' % v):<17}{rb[0]:<6}{fmt_mac(rb[1])}  {st['cost'].get(c.dev_name, 0):<9}2   20  15  {nm.full_if(rp[0]) if rp else 'This bridge is the root'}")
        return
    n = nm.canon_if(ifname or "")
    if not n or n not in c.d["ifaces"]:
        c.fail("% Invalid interface")
        return
    c.say(f"{'Vlan':<17}{'Role':<5}{'Sts':<4}{'Cost':<10}Prio.Nbr Type", "-" * 66)
    for v in vlans:
        if not net.stp_enabled(c.dev_name, v) or not net._port_carries(c.dev_name, c.d["ifaces"][n], v):
            continue
        role = net.stp(v)["roles"].get((c.dev_name, n), "designated")
        c.say(f"{('VLAN%04d' % v):<17}{ {'root': 'Root', 'designated': 'Desg', 'alternate': 'Altn'}[role]:<5}{'BLK' if role == 'alternate' else 'FWD':<4}{19:<10}128.{c.d['order'].index(n) + 1:<4} P2p")


@reg(EXEC, "show spanning-tree summary")
def _(c): _stp_cmds(c, "summary")


@reg(EXEC, "show spanning-tree root")
def _(c): _stp_cmds(c, "root")


@reg(EXEC, "show spanning-tree interface <if>")
def _(c): _stp_cmds(c, "if", c.args["if"])


@reg(EXEC, "show ip ospf neighbor detail")
def _(c):
    net = c.net
    for a in net.ospf_adjacencies():
        for me, other in ((a["a"], a["b"]), (a["b"], a["a"])):
            if me[0] == c.dev_name and a["state"] in ("FULL", "EXSTART", "2WAY"):
                o = net.ospf_ifaces(other[0]).get(other[1], {})
                c.say(f" Neighbor {net.ospf_rid(other[0])}, interface address {net.ifc(*other)['ip']}", f"    In the area {o.get('area', '?')} via interface {nm.full_if(me[1])}",
                      f"    Neighbor priority is {o.get('priority', 1)}, State is {a['state']}, 6 state changes", f"    Options is 0x12 in Hello (E-bit, L-bit)",
                      f"    Dead timer due in 00:00:34", f"    Neighbor is up for {'00:03:07' if not boot.epoch(c.state, c.dev_name) else '00:00:40'}", "")


@reg(EXEC, "show history")
def _(c):
    for l in [x["cmd"] for x in c.state.get("scroll", {}).get(c.dev_name, [])][-20:]:
        c.say("  " + l)


@reg(EXEC, "show users")
def _(c):
    c.say("    Line       User       Host(s)              Idle       Location", "*  0 con 0     admin      idle                 00:00:00")


@reg(EXEC, "show flash:")
def _(c):
    c.say("-#- --length-- -----date/time------ path", "1     33591768 Mar 01 2023 00:00:00 +00:00 lab-universalk9-mz.SPA.152-4.M.bin", "2         1456 Mar 01 2023 00:00:00 +00:00 vlan.dat" if c.d["kind"] == "switch" else "2          812 Mar 01 2023 00:00:00 +00:00 pnp-tech-time", "",
          "27418624 bytes available (33591768 bytes used)")


@reg(EXEC, "show inventory")
def _(c):
    pid = "WS-C2960X-24PS-L" if c.d["kind"] == "switch" else "CISCO2911/K9"
    c.say(f'NAME: "Chassis", DESCR: "{"Cisco Catalyst 2960-X (lab model)" if c.d["kind"] == "switch" else "Cisco 2911 Integrated Services Router (lab model)"}"',
          f"PID: {pid:<18}, VID: V01  , SN: FOC{abs(hash(c.dev_name)) % 10 ** 8:08d}")


@reg(EXEC, "show controllers")
def _(c):
    c.fail("% 'show controllers' is not modelled by this lab: there is no hardware layer (use show interfaces and show interfaces status).")


@reg(EXEC, "show cdp")
def _(c):
    c.say("Global CDP information:", "\tSending CDP packets every 60 seconds", "\tSending a holdtime value of 180 seconds" if c.d.get("cdp") is not False else "% CDP is not enabled")


@reg(EXEC, "show cdp neighbors detail")
def _(c):
    net = c.net
    if c.d.get("cdp") is False:
        c.say("% CDP is not enabled")
        return
    for n in c.d["order"]:
        peer = net.peer.get((c.dev_name, n))
        if peer and net.link_state(c.dev_name, n)["up"] and net.devs[peer[0]]["os"] == "ios" and net.devs[peer[0]].get("cdp") is not False:
            ips = [i["ip"] for i in net.devs[peer[0]]["ifaces"].values() if i["ip"]]
            c.say("-------------------------", f"Device ID: {peer[0]}", "Entry address(es): ", f"  IP address: {ips[0] if ips else 'none'}", "Platform: cisco lab,  Capabilities: Router Switch IGMP",
                  f"Interface: {nm.full_if(n)},  Port ID (outgoing port): {nm.full_if(peer[1])}", "Holdtime : 150 sec", "")


@reg(EXEC, "show lldp neighbors")
def _(c):
    net = c.net
    if not c.d.get("lldp"):
        c.say("% LLDP is not enabled")
        return
    c.say("Capability codes:", "    (R) Router, (B) Bridge, (T) Telephone, (C) DOCSIS Cable Device", "", f"{'Device ID':<20}{'Local Intf':<14}{'Hold-time':<11}{'Capability':<12}Port ID")
    for n in c.d["order"]:
        peer = net.peer.get((c.dev_name, n))
        if peer and net.link_state(c.dev_name, n)["up"] and net.devs[peer[0]]["os"] == "ios" and net.devs[peer[0]].get("lldp"):
            c.say(f"{peer[0]:<20}{nm.full_if(n).replace('GigabitEthernet', 'Gi'):<14}{120:<11}{('B' if net.is_switch(peer[0]) else 'R'):<12}{nm.full_if(peer[1]).replace('GigabitEthernet', 'Gi')}")


@reg(CFG, "cdp run")
def _(c):
    c.d["cdp"] = True
    c.touch()


@reg(CFG, "no cdp run")
def _(c):
    c.d["cdp"] = False
    c.touch()


@reg(CFG, "lldp run")
def _(c):
    c.d["lldp"] = True
    c.touch()


@reg(CFG, "no lldp run")
def _(c):
    c.d["lldp"] = False
    c.touch()


@reg(CFG, "ip default-gateway <ip>")
def _(c):
    if not nm.ip_ok(c.args["ip"]):
        _bad(c)
        return
    c.d["default_gateway"] = c.args["ip"]
    c.touch()


@reg(CFG, "ip domain-lookup")
def _(c):
    c.d["domain_lookup"] = True
    c.touch()


@reg(CFG, "snmp-server <x...>")
def _(c):
    t = c.args["x"]
    sn = c.d.setdefault("snmp", {})
    if t[0] == "community" and len(t) >= 3:
        sn.setdefault("communities", {})[t[1]] = t[2].upper()
    elif t[0] in ("location", "contact") and len(t) > 1:
        sn[t[0]] = " ".join(t[1:])
    else:
        c.fail("% only snmp-server community <name> RO|RW, location and contact are accepted (SNMP polling itself is not modelled)")
        return
    c.touch()


@reg(EXEC, "ping ip <target>")
def _(c):
    from .netlab_cisco import do_ping
    c.args = {"target": c.args["target"], "opts": []}
    do_ping(c)


@reg(EXEC, "traceroute ip <target>")
def _(c):
    from .netlab_cisco import do_traceroute
    c.args = {"target": c.args["target"]}
    do_traceroute(c)


# -- harmless global/interface lines that real configs always carry: stored and shown in the running-config, no behaviour behind them
MISC_GLOBAL = {"ip classless": "ip classless", "ip http server": "ip http server", "ip http secure-server": "ip http secure-server",
               "ip cef": "ip cef", "ip source-route": "ip source-route", "ip finger": "ip finger", "ip forward-protocol nd": "ip forward-protocol nd"}
for _line in list(MISC_GLOBAL):
    def _mk(line):
        def on(c):
            lst = c.d.setdefault("misc", [])
            if line not in lst:
                lst.append(line)
            c.touch()

        def off(c):
            c.d["misc"] = [x for x in c.d.get("misc", []) if x != line]
            if line.startswith("ip ") and ("no " + line) not in c.d["misc"]:
                c.d["misc"].append("no " + line)
            c.touch()
        return on, off
    _on, _off = _mk(_line)
    reg(CFG, _line)(_on)
    reg(CFG, "no " + _line)(_off)


@reg(CFG_IF, "load-interval <n>")
def _(c): _each(c, lambda i: i.setdefault("misc", []).append(f"load-interval {c.args['n']}") if f"load-interval {c.args['n']}" not in i.get("misc", []) else None)


@reg(CFG_IF, "ip proxy-arp")
def _(c): _each(c, lambda i: i.update(misc=[x for x in i.get("misc", []) if x != "no ip proxy-arp"]))


@reg(CFG_IF, "no ip proxy-arp")
def _(c): _each(c, lambda i: i.update(misc=sorted(set(i.get("misc", [])) | {"no ip proxy-arp"})))


@reg(CFG_IF, "no ip redirects")
def _(c): _each(c, lambda i: i.update(misc=sorted(set(i.get("misc", [])) | {"no ip redirects"})))


@reg(CFG_IF, "ip redirects")
def _(c): _each(c, lambda i: i.update(misc=[x for x in i.get("misc", []) if x != "no ip redirects"]))


@reg(CFG_IF, "bandwidth <kbps>")
def _(c):
    if not c.args["kbps"].isdigit() or not 1 <= int(c.args["kbps"]) <= 10000000:
        _bad(c)
        return
    _each(c, lambda i: i.update(bw=int(c.args["kbps"])))


@reg(CFG_IF, "no bandwidth")
def _(c): _each(c, lambda i: i.pop("bw", None))


@reg(CFG_IF, "ip address dhcp")
def _(c): c.fail("% DHCP-client addresses on router interfaces are not modelled in this lab: use `ip address <addr> <mask>`.")


@reg(CFG_IF, "ip verify <x...>")
def _(c): c.fail("% unicast reverse-path forwarding is not modelled in this lab.")


@reg(CFG_OSPF, "log-adjacency-changes")
def _(c): pass


@reg(CFG_OSPF, "log-adjacency-changes detail")
def _(c): pass


@reg(CFG_OSPF, "maximum-paths <n>")
def _(c): pass


@reg(CFG_OSPF, "timers <x...>")
def _(c): pass


@reg(CFG_OSPF, "summary-address <x...>")
def _(c): c.fail("% summary-address (route summarisation at an ASBR) is not modelled in this lab.")


@reg(CFG_OSPF, "area <a> range <x...>")
def _(c): c.fail("% area range (summarisation at an ABR) is not modelled in this lab.")


@reg(CFG_OSPF, "area <a> stub no-summary")
def _(c): c.fail("% totally stubby areas are not modelled in this lab (area <n> stub is).")


@reg(CFG_BGP, "address-family ipv4")
def _(c): pass


@reg(CFG_BGP, "address-family ipv4 unicast")
def _(c): pass


@reg(CFG_BGP, "exit-address-family")
def _(c): pass


@reg(CFG_BGP, "neighbor <ip> activate")
def _(c):
    _nbr(c, c.args["ip"])


@reg(CFG_BGP, "maximum-paths <n>")
def _(c): pass


@reg(CFG_BGP, "aggregate-address <x...>")
def _(c): c.fail("% aggregate-address is not modelled in this lab.")


@reg(CFG_BGP, "redistribute connected")
def _(c):
    rd = c.d["bgp"].setdefault("redistribute", [])
    if "connected" not in rd:
        rd.append("connected")
    c.touch()


@reg(CFG_BGP, "redistribute static")
def _(c):
    rd = c.d["bgp"].setdefault("redistribute", [])
    if "static" not in rd:
        rd.append("static")
    c.touch()


@reg(CFG_BGP, "no redistribute <proto>")
def _(c):
    c.d["bgp"]["redistribute"] = [x for x in c.d["bgp"].get("redistribute", []) if x != c.args["proto"]]
    c.touch()


@reg(CFG_RMAP, "match as-path <x...>")
def _(c): c.fail("% AS-path access-lists are not modelled (match ip address prefix-list is).")


@reg(CFG_RMAP, "set community <x...>")
def _(c): c.fail("% BGP communities are not modelled in this lab.")


@reg(CFG_RMAP, "set ip next-hop <x...>")
def _(c): c.fail("% set ip next-hop (policy routing) is not modelled in this lab.")


@reg(EXEC, "show ip bgp neighbors")
def _(c):
    from .netlab_cisco import show_bgp_neighbor
    bg = c.d.get("bgp")
    if not bg:
        c.say("% BGP not active")
        return
    for nb in bg["neighbors"]:
        c.args = {"ip": nb["ip"]}
        show_bgp_neighbor(c)
        c.say("")


@reg(EXEC, "show snmp")
def _(c):
    sn = c.d.get("snmp") or {}
    if not sn.get("communities"):
        c.say("%SNMP agent not enabled")
        return
    c.say("Chassis: LAB0001", f"Location: {sn.get('location', '')}" if sn.get("location") else "", "0 SNMP packets input", "0 SNMP packets output", "(SNMP polling itself is not modelled by this lab)")

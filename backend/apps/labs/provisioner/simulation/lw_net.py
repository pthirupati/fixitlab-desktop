"""Firewalld, routing, NetworkManager, name resolution and HTTP clients for the Linux-lab world."""
from __future__ import annotations

import re
import shlex
from typing import Optional

from . import company_env
from .lw_core import CmdOut, UsageErr, ap, fail, lx, node, ok, parse_opts

# --------------------------------------------------------------------------- firewalld
SERVICES = {"ssh": [("tcp", 22)], "http": [("tcp", 80)], "https": [("tcp", 443)], "dhcpv6-client": [("udp", 546)], "cockpit": [("tcp", 9090)],
            "mysql": [("tcp", 3306)], "postgresql": [("tcp", 5432)], "dns": [("tcp", 53), ("udp", 53)], "smtp": [("tcp", 25)],
            "nfs": [("tcp", 2049)], "samba": [("udp", 137), ("tcp", 139)], "ntp": [("udp", 123)], "redis": [("tcp", 6379)],
            "mdns": [("udp", 5353)], "snmp": [("udp", 161)], "imap": [("tcp", 143)]}
ALL_ZONES = ["block", "dmz", "drop", "external", "home", "internal", "public", "trusted", "work"]


def fw(state) -> dict:
    d = lx(state).setdefault("fw", {})
    if "perm" not in d:
        base = {"services": ["ssh", "dhcpv6-client"], "ports": [], "rich": [], "sources": [], "masquerade": False, "target": "default"}
        d["running"] = True
        d["default_zone"] = "public"
        d["perm"] = {z: {**base, "services": list(base["services"]), "ports": [], "rich": [], "sources": []} for z in ALL_ZONES}
        d["perm"]["trusted"]["target"] = "ACCEPT"
        d["perm"]["drop"]["services"], d["perm"]["block"]["services"] = [], []
        d["perm"]["internal"]["services"] = ["ssh", "mdns", "dhcpv6-client", "samba-client"]
        d["run"] = {z: {**v, "services": list(v["services"]), "ports": list(v["ports"]), "rich": list(v["rich"]),
                        "sources": list(v["sources"])} for z, v in d["perm"].items()}
        d["ifaces_perm"] = {"eth0": "public"}
        d["ifaces_run"] = {"eth0": "public"}
    return d


def _norm_port(spec: str) -> Optional[str]:
    m = re.fullmatch(r"(\d{1,5})(?:-(\d{1,5}))?/(tcp|udp|sctp|dccp)", spec)
    if not m:
        return None
    lo, hi = int(m.group(1)), int(m.group(2) or m.group(1))
    if not (1 <= lo <= 65535 and 1 <= hi <= 65535 and lo <= hi):
        return None
    return f"{lo}{'-' + str(hi) if m.group(2) else ''}/{m.group(3)}"


def _fmt_zone(name: str, z: dict, ifaces: list[str], active: bool) -> str:
    lines = [f"{name}{' (active)' if active else ''}"]
    if name == fw_default_cache.get("zone"):
        lines[0] = f"{name} (active)" if active else name
    lines += [f"  target: {z.get('target', 'default')}", "  icmp-block-inversion: no", f"  interfaces: {' '.join(ifaces)}",
              f"  sources: {' '.join(z['sources'])}", f"  services: {' '.join(z['services'])}", f"  ports: {' '.join(z['ports'])}",
              "  protocols: ", f"  forward: {'yes' if z.get('forward') else 'no'}", f"  masquerade: {'yes' if z['masquerade'] else 'no'}",
              "  forward-ports: ", "  source-ports: ", "  icmp-blocks: ", "  rich rules: "]
    if z["rich"]:
        lines[-1] = "  rich rules: \n" + "\n".join(f"\t{r}" for r in z["rich"])
    return "\n".join(lines)


fw_default_cache: dict = {}


def disk_services(state) -> dict:
    """Services defined by /etc/firewalld/services/*.xml: {name: [(proto, port)]}; files that are not valid service XML are ignored."""
    import xml.etree.ElementTree as ET
    from .lw_core import children
    out = {}
    for n in children(state, "/etc/firewalld/services"):
        if not n.endswith(".xml"):
            continue
        try:
            root = ET.fromstring(state.read_file(f"/etc/firewalld/services/{n}") or "")
        except ET.ParseError:
            continue
        if root.tag != "service":
            continue
        ports = []
        for p in root.findall("port"):
            proto, port = p.get("protocol"), p.get("port")
            if proto in ("tcp", "udp", "sctp", "dccp") and port and re.fullmatch(r"\d+(-\d+)?", port):
                lo, _, hi = port.partition("-")
                for x in range(int(lo), int(hi or lo) + 1):
                    ports.append((proto, x))
        out[n[:-4]] = ports
    return out


def services_map(state, permanent: bool = False) -> dict:
    m = dict(SERVICES)
    m.update(disk_services(state) if permanent else fw(state).get("custom_loaded", {}))
    return m


def fw_state_allows(state, port: int, proto: str, src_ip: str) -> tuple[bool, str]:
    """Would the RUNTIME firewall accept this connection to the host (zone of eth0)?"""
    f = fw(state)
    if not f["running"]:
        return True, ""
    iface_zone = f["ifaces_run"].get("eth0", f["default_zone"])
    zones = [iface_zone] + [z for z, v in f["run"].items() if any(src_ip.startswith(s.split("/")[0].rsplit(".", 1)[0]) for s in v["sources"]) and z != iface_zone]
    for zn in zones:
        z = f["run"][zn]
        for rule in z["rich"]:
            m = re.search(r'source address="([^"]+)"', rule)
            if m and (src_ip == m.group(1).split("/")[0] or (("/" in m.group(1)) and src_ip.startswith(m.group(1).split("/")[0].rsplit(".", 1)[0] + "."))):
                if " reject" in rule or " drop" in rule:
                    return False, "rich rule"
        if z.get("target") == "ACCEPT":
            return True, ""
    z = f["run"][iface_zone]
    if f"{port}/{proto}" in z["ports"]:
        return True, ""
    for p in z["ports"]:
        m = re.fullmatch(r"(\d+)-(\d+)/(\w+)", p)
        if m and m.group(3) == proto and int(m.group(1)) <= port <= int(m.group(2)):
            return True, ""
    for sv in z["services"]:
        if (proto, port) in services_map(state).get(sv, []):
            return True, ""
    return False, "no rule"


def cmd_firewall_cmd(shell, args: list[str]) -> CmdOut:
    state = shell.state
    f = fw(state)
    fw_default_cache["zone"] = f["default_zone"]
    flags: dict[str, Optional[str]] = {}
    for a in args:
        if not a.startswith("--"):
            return fail(f"usage: see firewall-cmd man page\nfirewall-cmd: error: unrecognized arguments: {a}", 2)
        k, eq, v = a[2:].partition("=")
        flags[k] = v if eq else None
    known = {"state", "reload", "complete-reload", "runtime-to-permanent", "permanent", "zone", "get-default-zone", "set-default-zone",
             "get-active-zones", "get-zones", "get-services", "list-all", "list-all-zones", "list-services", "list-ports",
             "list-rich-rules", "list-sources", "list-interfaces", "add-service", "remove-service", "query-service", "add-port",
             "remove-port", "query-port", "add-rich-rule", "remove-rich-rule", "query-rich-rule", "add-source", "remove-source",
             "query-source", "add-interface", "change-interface", "remove-interface", "get-zone-of-interface", "query-interface",
             "add-masquerade", "remove-masquerade", "query-masquerade", "timeout", "version", "help", "get-log-denied",
             "panic-on", "panic-off", "query-panic", "info-zone", "list-icmp-blocks", "get-target", "set-target", "get-services"}
    for k in flags:
        if k not in known:
            return fail(f"usage: see firewall-cmd man page\nfirewall-cmd: error: unrecognized arguments: --{k}" + (f"={flags[k]}" if flags[k] is not None else ""), 2)
    if "version" in flags:
        return ok("1.2.5")
    if "state" in flags:
        return CmdOut("running" if f["running"] else "not running", 0 if f["running"] else 252)
    svc = state.services.get("firewalld")
    if not f["running"] or (svc is not None and svc.active != "active"):
        f["running"] = bool(svc is None or svc.active == "active")
        if not f["running"]:
            return fail("FirewallD is not running", 252)
    perm = "permanent" in flags
    zone = flags.get("zone")
    if zone is not None and zone not in ALL_ZONES:
        return fail(f"Error: INVALID_ZONE: {zone}", 111)
    store = f["perm"] if perm else f["run"]
    ifs = f["ifaces_perm"] if perm else f["ifaces_run"]
    dz = f["default_zone"]
    z_name = zone or dz
    if "reload" in flags or "complete-reload" in flags:
        f["custom_loaded"] = disk_services(state)
        f["run"] = {z: {**v, "services": list(v["services"]), "ports": list(v["ports"]), "rich": list(v["rich"]), "sources": list(v["sources"])}
                    for z, v in f["perm"].items()}
        f["ifaces_run"] = dict(f["ifaces_perm"])
        return ok("success")
    if "runtime-to-permanent" in flags:
        f["perm"] = {z: {**v, "services": list(v["services"]), "ports": list(v["ports"]), "rich": list(v["rich"]), "sources": list(v["sources"])}
                     for z, v in f["run"].items()}
        f["ifaces_perm"] = dict(f["ifaces_run"])
        return ok("success")
    if "get-default-zone" in flags:
        return ok(dz)
    if "set-default-zone" in flags:
        v = flags["set-default-zone"]
        if v not in ALL_ZONES:
            return fail(f"Error: INVALID_ZONE: {v}", 111)
        f["default_zone"] = v
        return ok("success")
    if "get-zones" in flags:
        return ok(" ".join(ALL_ZONES))
    if "get-services" in flags:
        return ok(" ".join(sorted(services_map(state, perm))))
    if "get-active-zones" in flags:
        lines = []
        by_zone: dict[str, list[str]] = {}
        for i, zn in f["ifaces_run"].items():
            by_zone.setdefault(zn, []).append(i)
        for zn in ALL_ZONES:
            srcs = f["run"][zn]["sources"]
            if zn in by_zone or srcs:
                lines.append(zn)
                if zn in by_zone:
                    lines.append(f"  interfaces: {' '.join(by_zone[zn])}")
                if srcs:
                    lines.append(f"  sources: {' '.join(srcs)}")
        return ok("\n".join(lines))
    if "get-zone-of-interface" in flags:
        z = ifs.get(flags["get-zone-of-interface"] or "")
        return ok(z) if z else fail("no zone", 1)
    if "query-interface" in flags:
        i = flags["query-interface"]
        return CmdOut("yes" if ifs.get(i) == z_name else "no", 0 if ifs.get(i) == z_name else 1)

    def zlist(zn: str) -> str:
        z = store[zn]
        ifc = [i for i, zz in ifs.items() if zz == zn]
        return _fmt_zone(zn, z, ifc, bool(ifc or z["sources"]) or zn == dz)

    if "list-all" in flags:
        return ok(zlist(z_name))
    if "list-all-zones" in flags:
        return ok("\n\n".join(zlist(zn) for zn in ALL_ZONES))
    if "list-services" in flags:
        return ok(" ".join(store[z_name]["services"]))
    if "list-ports" in flags:
        return ok(" ".join(store[z_name]["ports"]))
    if "list-rich-rules" in flags:
        return ok("\n".join(store[z_name]["rich"]))
    if "list-sources" in flags:
        return ok(" ".join(store[z_name]["sources"]))
    if "list-interfaces" in flags:
        return ok(" ".join(i for i, zz in ifs.items() if zz == z_name))
    z = store[z_name]
    for op, key in (("service", "services"), ("port", "ports"), ("rich-rule", "rich"), ("source", "sources")):
        for verb in ("add", "remove", "query"):
            fk = f"{verb}-{op}"
            if fk not in flags:
                continue
            val = flags[fk]
            if val is None or val == "":
                return fail(f"usage: see firewall-cmd man page\nfirewall-cmd: error: argument --{fk}: expected one argument", 2)
            if op == "service":
                if val not in services_map(state, perm):
                    return fail(f"Error: INVALID_SERVICE: '{val}' not among existing services", 101)
                item = val
            elif op == "port":
                item = _norm_port(val)
                if item is None:
                    return fail(f"Error: INVALID_PORT: {val}", 110 if False else 102)
            elif op == "rich-rule":
                if not re.match(r'^rule\s', val.strip()):
                    return fail(f"Error: INVALID_RULE: invalid rule: {val}", 126)
                if val.count('"') % 2:
                    return fail("Error: INVALID_RULE: invalid rule: unbalanced quotes", 126)
                item = re.sub(r"\s+", " ", val.strip())
            else:
                item = val
            have = item in z[key]
            if verb == "query":
                return CmdOut("yes" if have else "no", 0 if have else 1)
            if verb == "add":
                if have:
                    return ok(f"Warning: ALREADY_ENABLED: {item.replace('/', ':') if op == 'port' else item}\nsuccess")
                z[key].append(item)
                return ok("success")
            if not have:
                return fail(f"Warning: NOT_ENABLED: {item.replace('/', ':') if op == 'port' else item}\nsuccess" if False else
                            f"Error: NOT_ENABLED: {item.replace('/', ':') if op == 'port' else item}", 0 if False else 135)
            z[key].remove(item)
            return ok("success")
    if "add-interface" in flags or "change-interface" in flags or "remove-interface" in flags:
        k = "add-interface" if "add-interface" in flags else "change-interface" if "change-interface" in flags else "remove-interface"
        i = flags[k]
        if k == "remove-interface":
            ifs.pop(i, None)
            return ok("success")
        ifs[i] = z_name
        return ok("success")
    if "add-masquerade" in flags or "remove-masquerade" in flags or "query-masquerade" in flags:
        if "query-masquerade" in flags:
            return CmdOut("yes" if z["masquerade"] else "no", 0 if z["masquerade"] else 1)
        z["masquerade"] = "add-masquerade" in flags
        return ok("success")
    if "get-target" in flags:
        return ok(z.get("target", "default"))
    if flags.keys() <= {"permanent", "zone"}:
        return fail("usage: see firewall-cmd man page\nfirewall-cmd: error: no action specified" if False else "usage: see firewall-cmd man page\nfirewall-cmd: error: unrecognized arguments", 2)
    return fail("usage: see firewall-cmd man page\nfirewall-cmd: error: this option is not modelled by the lab terminal", 2)


# --------------------------------------------------------------------------- network state
def net(state) -> dict:
    d = lx(state).setdefault("net", {})
    d.setdefault("routes", [])
    d.setdefault("addrs", {})
    d.setdefault("nm", {})
    d.setdefault("hosts", {})
    d.setdefault("dns", {})
    return d


def _cidr_contains(cidr: str, ip: str) -> bool:
    import ipaddress
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False


def route_lookup(state, ip: str) -> Optional[dict]:
    import ipaddress
    best = None
    for r in net(state)["routes"]:
        dst = "0.0.0.0/0" if r["dst"] == "default" else r["dst"]
        if _cidr_contains(dst, ip):
            plen = ipaddress.ip_network(dst, strict=False).prefixlen
            key = (plen, -r.get("metric", 0))
            if best is None or key > best[0]:
                best = (key, r)
    return best[1] if best else None


def on_link(state, gw: str) -> bool:
    for dev, addrs in net(state)["addrs"].items():
        for a in addrs:
            if _cidr_contains(a, gw):
                return True
    return False


def _route_line(r: dict) -> str:
    if r["dst"] == "default":
        return f"default via {r['via']} dev {r['dev']} proto {r.get('proto', 'static')} metric {r.get('metric', 100)}"
    base = f"{r['dst']}"
    if r.get("via"):
        base += f" via {r['via']}"
    base += f" dev {r['dev']}"
    if r.get("proto"):
        base += f" proto {r['proto']}"
    if r.get("scope"):
        base += f" scope {r['scope']}"
    if r.get("src"):
        base += f" src {r['src']}"
    if r.get("metric") is not None and r.get("proto") != "kernel":
        base += f" metric {r['metric']}"
    return base


def cmd_ip(shell, args: list[str]):
    state = shell.state
    n = net(state)
    if not n["routes"] and not n["addrs"]:
        return None
    rest = [a for a in args if a not in ("-4", "-o", "-s", "-d", "-br", "-brief", "-c", "-color")]
    if not rest:
        return None
    obj = rest[0]
    if obj in ("r", "ro", "rou", "rout", "route"):
        verb = rest[1] if len(rest) > 1 else "show"
        tail = rest[2:]
        if verb in ("show", "list", "ls", "lst", "sh"):
            links = getattr(state, "network_ifs", None) or {}
            up = [r for r in n["routes"] if (links.get(r["dev"]) or {}).get("up", True)]  # a downed link carries no routes
            lines = [_route_line(r) for r in sorted(up, key=lambda r: (r["dst"] != "default", r["dst"]))]
            return ok("\n".join(lines))
        if verb in ("add", "replace", "del", "delete", "change"):
            if not tail:
                return fail("Error: either \"to\" is duplicate, or \"" + verb + "\" is a garbage.", 1)
            dst = tail[0]
            if dst == "to" and len(tail) > 1:
                dst = tail[1]
                tail = tail[1:]
            via = dev = None
            metric = None
            i = 1
            while i < len(tail):
                if tail[i] == "via" and i + 1 < len(tail):
                    via = tail[i + 1]
                    i += 2
                elif tail[i] == "dev" and i + 1 < len(tail):
                    dev = tail[i + 1]
                    i += 2
                elif tail[i] == "metric" and i + 1 < len(tail):
                    metric = int(tail[i + 1]) if tail[i + 1].isdigit() else 0
                    i += 2
                elif tail[i] in ("proto", "scope", "src", "table"):
                    i += 2
                else:
                    return fail(f"Error: either \"to\" is duplicate, or \"{tail[i]}\" is a garbage.", 1)
            if state.current_user != "root":
                return fail("RTNETLINK answers: Operation not permitted", 2)
            if dst != "default" and not re.fullmatch(r"\d+\.\d+\.\d+\.\d+(/\d+)?", dst):
                return fail(f"Error: inet prefix is expected rather than \"{dst}\".", 1)
            if dst != "default" and "/" not in dst:
                dst += "/32"
            if verb in ("del", "delete"):
                before = len(n["routes"])
                n["routes"] = [r for r in n["routes"] if not (r["dst"] == dst and (via is None or r.get("via") == via)
                                                                and (dev is None or r["dev"] == dev))]
                if len(n["routes"]) == before:
                    return fail("RTNETLINK answers: No such process", 2)
                return ok("")
            if via is None and dev is None:
                return fail("Error: Device for nexthop is not up." if False else "Error: either \"dev\" is required or the nexthop must be on-link.", 1) if False else fail("RTNETLINK answers: Network is unreachable", 2)
            if via and not on_link(state, via):
                return fail("Error: Nexthop has invalid gateway.", 2)
            if dev is None:
                for d, addrs in n["addrs"].items():
                    if via and any(_cidr_contains(a, via) for a in addrs):
                        dev = d
                        break
            if dev not in n["addrs"]:
                return fail(f"Cannot find device \"{dev}\"", 1)
            exists_r = next((r for r in n["routes"] if r["dst"] == dst and (dst != "default" or True)), None)
            if exists_r and verb == "add":
                return fail("RTNETLINK answers: File exists", 2)
            if exists_r and verb in ("replace", "change"):
                n["routes"].remove(exists_r)
            n["routes"].append({"dst": dst, "via": via, "dev": dev, "proto": "static" if dst == "default" else None, "metric": metric if metric is not None else None})
            return ok("")
        if verb == "get":
            if not tail:
                return fail("Error: either \"to\" is duplicate, or \"get\" is a garbage.", 1)
            target = tail[0]
            r = route_lookup(state, target)
            if r is None:
                return fail("RTNETLINK answers: Network is unreachable", 2)
            src = next((a.split("/")[0] for a in n["addrs"].get(r["dev"], [])), "")
            via = f" via {r['via']}" if r.get("via") else ""
            return ok(f"{target}{via} dev {r['dev']} src {src} uid 0\n    cache")
        return fail(f"Command \"{verb}\" is unknown, try \"ip route help\".", 1)
    if obj in ("a", "ad", "add", "addr", "address") and (len(rest) == 1 or rest[1] in ("show", "list", "ls", "sh")):
        return None
    return None


# --------------------------------------------------------------------------- NetworkManager
def nm_apply(state, name: str) -> list[str]:
    """Bring profile `name` up: addresses, default route and resolv.conf follow the profile."""
    n = net(state)
    p = n["nm"][name]
    dev = p.get("connection.interface-name") or name
    msgs = []
    if p.get("ipv4.method", "auto") == "manual" and p.get("ipv4.addresses"):
        n["addrs"][dev] = [a.strip() for a in p["ipv4.addresses"].split(",") if a.strip()]
    n["routes"] = [r for r in n["routes"] if not (r["dst"] == "default" and r["dev"] == dev) and not (r.get("proto") == "kernel" and r["dev"] == dev)]
    import ipaddress
    for a in n["addrs"].get(dev, []):
        net_ = str(ipaddress.ip_network(a, strict=False))
        n["routes"].append({"dst": net_, "via": None, "dev": dev, "proto": "kernel", "scope": "link", "src": a.split("/")[0], "metric": 100})
    gw = p.get("ipv4.gateway")
    if gw and p.get("ipv4.never-default") != "yes":
        if on_link(state, gw):
            n["routes"].append({"dst": "default", "via": gw, "dev": dev, "proto": "static", "metric": 100})
    for spec in (p.get("ipv4.routes") or "").split(","):
        parts = spec.split()
        if len(parts) >= 2 and re.fullmatch(r"\d+\.\d+\.\d+\.\d+/\d+", parts[0]) and on_link(state, parts[1]):
            n["routes"] = [r for r in n["routes"] if not (r["dst"] == parts[0] and r["dev"] == dev)]
            n["routes"].append({"dst": parts[0], "via": parts[1], "dev": dev, "proto": "static", "metric": 100})
    if dev in getattr(state, "network_ifs", {}):
        state.network_ifs[dev]["addrs"] = list(n["addrs"].get(dev, []))
    dns = [d for d in (p.get("ipv4.dns") or "").replace(",", " ").split() if d]
    if not dns and p.get("ipv4.ignore-auto-dns") != "yes":
        dns = list(n.get("dhcp_dns", []))
    if dns or p.get("ipv4.dns-search"):
        body = "# Generated by NetworkManager\n"
        if p.get("ipv4.dns-search"):
            body += f"search {p['ipv4.dns-search']}\n"
        body += "".join(f"nameserver {d}\n" for d in dns)
        state.write_file("/etc/resolv.conf", body)
    n["active"] = name
    return msgs


def cmd_nmcli(shell, args: list[str]):
    state = shell.state
    n = net(state)
    if not n["nm"]:
        return None
    rest = [a for a in args if not a.startswith("-")]
    flags = [a for a in args if a.startswith("-")]
    if not rest:
        return None
    obj = rest[0]
    if obj in ("c", "con", "conn", "connection"):
        verb = rest[1] if len(rest) > 1 else "show"
        if verb in ("show", "s", "list"):
            if len(rest) == 2:
                lines = ["NAME  UUID                                  TYPE      DEVICE"]
                for nm, p in n["nm"].items():
                    lines.append(f"{nm:<5} 5b1c9a7e-{abs(hash(nm)) % 9000 + 1000}-4c1d-9e5f-0a1b2c3d4e5f  ethernet  {p.get('connection.interface-name', nm) if n.get('active') == nm else '--'}")
                return ok("\n".join(lines))
            nm = rest[2]
            if nm not in n["nm"]:
                return fail(f"Error: {nm} - no such connection profile.", 10)
            p = n["nm"][nm]
            keys = ["connection.id", "connection.interface-name", "connection.autoconnect", "connection.zone", "ipv4.method", "ipv4.addresses",
                    "ipv4.gateway", "ipv4.routes", "ipv4.never-default", "ipv4.dns", "ipv4.ignore-auto-dns", "ipv4.dns-search"]
            vals = {"connection.id": nm, **p}
            field = None
            for i, a in enumerate(args):
                if a in ("-f", "--fields") and i + 1 < len(args):
                    field = args[i + 1]
            lines = []
            for k in keys:
                if field and not any(k.startswith(f.strip()) or k == f.strip() for f in field.split(",")):
                    continue
                v = vals.get(k, "")
                lines.append(f"{k + ':':<40}{v if v != '' else '--'}")
            return ok("\n".join(lines))
        if verb in ("mod", "modify", "edit"):
            if len(rest) < 3:
                return fail("Error: <setting>.<property> argument is missing.", 2)
            nm = rest[2]
            if nm not in n["nm"]:
                return fail(f"Error: unknown connection '{nm}'.\nError: cannot modify connection '{nm}'.", 10)
            kvs = rest[3:]
            if len(kvs) % 2:
                return fail("Error: value for '%s' is missing." % kvs[-1], 2)
            valid = {"ipv4.method", "ipv4.addresses", "ipv4.gateway", "ipv4.dns", "ipv4.ignore-auto-dns", "ipv4.dns-search",
                     "connection.autoconnect", "connection.interface-name", "+ipv4.dns", "-ipv4.dns", "+ipv4.addresses", "ipv6.method",
                     "ipv4.never-default", "ipv4.routes", "+ipv4.routes", "-ipv4.routes", "connection.zone"}
            for i in range(0, len(kvs), 2):
                k, v = kvs[i], kvs[i + 1]
                if k not in valid:
                    return fail(f"Error: invalid or not allowed setting '{k.split('.')[0]}': 'Property '{k}' is not modelled by the lab terminal'." if "." in k
                                else f"Error: invalid <setting>.<property> '{k}'.", 2)
                if k == "ipv4.method" and v not in ("auto", "manual", "disabled", "link-local", "shared"):
                    return fail(f"Error: failed to modify ipv4.method: invalid method '{v}'.", 2)
                if k in ("ipv4.gateway",) and v and not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", v):
                    return fail(f"Error: failed to modify ipv4.gateway: invalid gateway address '{v}'.", 2)
                if k.startswith("+"):
                    cur = n["nm"][nm].get(k[1:], "")
                    n["nm"][nm][k[1:]] = (cur + " " + v).strip() if k == "+ipv4.dns" else (cur + "," + v).strip(",")
                elif k.startswith("-"):
                    cur = n["nm"][nm].get(k[1:], "").split()
                    n["nm"][nm][k[1:]] = " ".join(x for x in cur if x != v)
                else:
                    n["nm"][nm][k] = v
            return ok("")
        if verb in ("up", "down", "reload"):
            if verb == "reload":
                return ok("")
            nm = rest[2] if len(rest) > 2 else ""
            if nm not in n["nm"]:
                return fail(f"Error: unknown connection '{nm}'.", 10)
            if verb == "down":
                return ok(f"Connection '{nm}' successfully deactivated (D-Bus active path: /org/freedesktop/NetworkManager/ActiveConnection/2)")
            nm_apply(state, nm)
            return ok(f"Connection successfully activated (D-Bus active path: /org/freedesktop/NetworkManager/ActiveConnection/3)")
        return fail(f"Error: argument '{verb}' not understood. Try passing --help instead.", 2)
    if obj in ("d", "dev", "device"):
        if len(rest) == 1 or rest[1] == "status":
            lines = ["DEVICE  TYPE      STATE      CONNECTION"]
            for d in n["addrs"]:
                if d == "lo":
                    lines.append("lo      loopback  unmanaged  --")
                else:
                    lines.append(f"{d:<7} ethernet  connected  {n.get('active', d)}")
            return ok("\n".join(lines))
        return None
    return None


# --------------------------------------------------------------------------- name resolution
def nameservers(state) -> list[str]:
    text = state.read_file("/etc/resolv.conf") or ""
    return [m.group(1) for m in re.finditer(r"^nameserver\s+(\S+)", text, re.M)]


def resolve(state, name: str) -> tuple[Optional[str], str]:
    """(ip, reason).  /etc/hosts first, then each nameserver in order (a dead or unreachable one is skipped after a timeout)."""
    if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", name):
        return name, ""
    hosts = state.read_file("/etc/hosts") or ""
    candidates = [name]
    if "." not in name:  # resolv.conf `search` list: short names are tried as name.<domain> first
        dom = []
        for ln in (state.read_file("/etc/resolv.conf") or "").splitlines():
            parts = ln.split("#")[0].split()
            if len(parts) >= 2 and parts[0] in ("search", "domain"):
                dom = parts[1:]
        candidates = [f"{name}.{d}" for d in dom] + [name]
    for cand in candidates:
        for ln in hosts.splitlines():
            parts = ln.split("#")[0].split()
            if len(parts) >= 2 and cand in parts[1:]:
                return parts[0], ""
    n = net(state)
    ns = nameservers(state)
    if not ns:
        return None, "no nameserver"
    for s in ns:
        srv = n["dns"].get(s)
        if srv is None or not srv.get("up", True):
            continue
        if route_lookup(state, s) is None:
            continue
        rec = srv.get("records", {})
        for cand in candidates:
            if cand in rec:
                return rec[cand], ""
            if cand + "." in rec:
                return rec[cand + "."], ""
        ip = company_env.dns_lookup(getattr(state, "session_id", None), name)  # the domain's zones
        return (ip, "") if ip else (None, "NXDOMAIN")
    return None, "timeout"


def cmd_getent_hosts(shell, args: list[str]):
    state = shell.state
    if not args or args[0] not in ("hosts", "ahosts", "ahostsv4"):
        return None
    if not net(state)["dns"] and not net(state)["routes"]:
        return None
    outs, code = [], 0
    for h in args[1:]:
        ip, why = resolve(state, h)
        if ip is None:
            code = 2
        else:
            outs.append(f"{ip:<15} {h}")
    return CmdOut("\n".join(outs), code)


def cmd_dig(shell, args: list[str]):
    state = shell.state
    if not net(state)["dns"]:
        return None
    short = "+short" in args
    name = next((a for a in args if not a.startswith(("+", "-", "@"))), None)
    if not name:
        return ok(";; ANSWER SECTION:")
    ip, why = resolve(state, name)
    if ip is None and why == "timeout":
        ns = nameservers(state)
        return CmdOut(";; communications error to %s#53: timed out\n;; communications error to %s#53: timed out\n;; no servers could be reached"
                      % (ns[0] if ns else "127.0.0.1", ns[0] if ns else "127.0.0.1") if not short else
                      ";; communications error to %s#53: timed out\n;; no servers could be reached" % (ns[0] if ns else "127.0.0.1"), 9)
    if ip is None:
        return ok("" if short else f";; ->>HEADER<<- opcode: QUERY, status: NXDOMAIN, id: 41233\n;; QUESTION SECTION:\n;{name}.\t\t\tIN\tA")
    if short:
        return ok(ip)
    return ok(f";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 41233\n;; QUESTION SECTION:\n;{name}.\t\t\tIN\tA\n\n"
              f";; ANSWER SECTION:\n{name}.\t\t300\tIN\tA\t{ip}\n\n;; SERVER: {(nameservers(state) or ['?'])[0]}#53({(nameservers(state) or ['?'])[0]})")


# dynamic HTTP endpoints live in code (not in the JSON-persisted world): a port maps to "@fn:<name>"
HTTP_HANDLERS: dict = {}


def cmd_curl(shell, args: list[str]):
    state = shell.state
    n = net(state)
    if not n["hosts"]:
        return None
    silent = show_err = head_only = False
    fmt = None
    out_file = None
    url = None
    insecure = False
    cacert = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-k", "--insecure"):
            insecure = True
        elif a == "--cacert" and i + 1 < len(args):
            cacert = args[i + 1]
            i += 1
        elif a in ("-sk", "-ks"):
            silent = insecure = True
        elif a in ("-s", "--silent"):
            silent = True
        elif a in ("-S", "--show-error"):
            show_err = True
        elif a in ("-sS", "-Ss"):
            silent = show_err = True
        elif a in ("-I", "--head"):
            head_only = True
        elif a in ("-o", "--output") and i + 1 < len(args):
            out_file = args[i + 1]
            i += 1
        elif a in ("-w", "--write-out") and i + 1 < len(args):
            fmt = args[i + 1]
            i += 1
        elif a in ("--max-time", "-m", "--connect-timeout", "-H", "-X", "--retry") and i + 1 < len(args):
            i += 1
        elif a.startswith("-"):
            pass
        else:
            url = a
        i += 1
    if not url:
        return fail("curl: try 'curl --help' or 'curl --manual' for more information", 2)
    m = re.match(r"(?:(https?)://)?([^/:]+)(?::(\d+))?(/.*)?$", url)
    if not m:
        return fail(f"curl: (3) URL using bad/illegal format or missing URL", 3)
    scheme, host, port_s, path = m.groups()
    scheme = scheme or "http"
    port = int(port_s) if port_s else (443 if scheme == "https" else 80)
    ip, why = resolve(state, host)
    err_prefix = "" if (silent and not show_err) else "curl: "
    if ip is None:
        msg = f"curl: (6) Could not resolve host: {host}"
        return CmdOut("" if silent and not show_err else msg, 6)
    r = route_lookup(state, ip)
    if r is None:
        return CmdOut("" if silent and not show_err else f"curl: (7) Failed to connect to {host} port {port}: Network is unreachable", 7)
    h = n["hosts"].get(ip)
    ports = {int(k): v for k, v in (h or {}).get("ports", {}).items()}
    if h is None or port not in ports:
        return CmdOut("" if silent and not show_err else f"curl: (7) Failed to connect to {host} port {port}: Connection refused", 7)
    tls = (h or {}).get("tls")
    if scheme == "https" and tls and not insecure:
        from . import lw_host
        problem = None
        trusted = lw_host.trusted_cas(state)
        if cacert:
            pem = state.read_file(cacert if cacert.startswith("/") else state.resolve_path(cacert))
            if pem is None:
                return CmdOut("" if silent and not show_err else f"curl: (77) error setting certificate file: {cacert}", 77)
            trusted = {lw_host.ca_cn(pem) or ""}
        if tls.get("issuer") not in trusted:
            problem = "SSL certificate problem: unable to get local issuer certificate"
        elif tls.get("expired"):
            problem = "SSL certificate problem: certificate has expired"
        elif tls.get("san") and host not in tls["san"]:
            problem = f"SSL: no alternative certificate subject name matches target host name '{host}'"
        if problem:
            if silent and not show_err:
                return CmdOut("", 60)
            tail = ("\nMore details here: https://curl.se/docs/sslcerts.html\n\ncurl failed to verify the legitimacy of the server and therefore could not\n"
                    "establish a secure connection to it. To learn more about this situation and\nhow to fix it, please visit the web page mentioned above.") if "issuer" in problem else ""
            return CmdOut(f"curl: (60) {problem}{tail}", 60)
    body = ports[port]
    code = 200
    if isinstance(body, str) and body.startswith("@fn:"):
        body = HTTP_HANDLERS[body[4:]]
    if callable(body):
        res = body(state, path or "/")
        if res is None:
            return CmdOut("" if silent and not show_err else f"curl: (7) Failed to connect to {host} port {port}: Connection refused", 7)
        code, body = res
    if fmt:
        txt = fmt.replace("%{http_code}", str(code)).replace("\\n", "\n")
        if out_file in ("/dev/null", None) and out_file:
            return ok(txt)
        return ok(txt)
    if head_only:
        return ok(f"HTTP/1.1 {code} {'OK' if code == 200 else 'Forbidden' if code == 403 else 'Error'}\nServer: nginx\nContent-Length: {len(body)}")
    if out_file and out_file != "/dev/null":
        state.write_file(out_file, body)
        return ok("")
    if out_file == "/dev/null":
        return ok("")
    return ok(body.rstrip("\n"))

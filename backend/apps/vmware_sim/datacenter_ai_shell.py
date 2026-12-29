"""Shells of the AI GPU hall: the workstation, Linux on the servers, the switch/router CLI, the storage and
backup CLIs, and the BMC (ipmitool). A small, deliberately limited command set over the hall model; the
session's ``host`` string carries where the learner is logged in (and the switch config mode)."""
from __future__ import annotations

import json
import re
import shlex

from apps.vmware_sim import datacenter_ai_hall as hw
from apps.vmware_sim import datacenter_host_os as host_os

_NET = ("switch", "router")
_LINUX = ("gpu", "compute")


def run_line(hall: dict, host: str, line: str) -> tuple[str, str]:
    """Run one command line; returns (output, host the session is on afterwards)."""
    host = host or "workstation"
    name, _, mode = host.partition("(")
    dev = hw.find_device(hall, name)
    if dev and not hw.os_reachable(hall, dev):
        return f"client_loop: send disconnect: Broken pipe\nConnection to {dev['os_ip']} closed.", "workstation"
    if dev and dev["kind"] in _LINUX:  # Linux hosts have users, files and their own shell grammar
        return host_os.run(hall, dev, mode, line, lambda argv: _server(hall, dev, argv))
    stages = line.split("|")
    try:
        argv = shlex.split(stages[0])
    except ValueError as exc:
        return f"bash: {exc}", host
    if argv and argv[0] == "sudo":
        argv = argv[1:]
    if not argv:
        return "", host
    if not dev:
        out, new_host = _workstation(hall, argv)
    elif dev["kind"] in _NET:
        out, new_host = _network(hall, dev, mode.rstrip(")"), argv)
    else:
        out, new_host = _appliance(hall, dev, argv)
    for stage in stages[1:]:
        out = _filter(out, stage.split())
    return out, new_host


def _filter(text: str, words: list[str]) -> str:
    rows = text.splitlines()
    if words[:1] in (["grep"], ["include"]):
        flags = "".join(w[1:] for w in words[1:] if w.startswith("-"))
        pattern = next((w.strip("'\"") for w in words[1:] if not w.startswith("-")), "")
        fold = (lambda s: s.lower()) if "i" in flags else (lambda s: s)
        hits = [r for r in rows if (fold(pattern) in fold(r)) != ("v" in flags)]
        return str(len(hits)) if "c" in flags else "\n".join(hits)
    if words == ["wc", "-l"]:
        return str(len(rows))
    if words[:1] in (["head"], ["tail"]):
        n = int(words[-1].lstrip("-")) if words[-1].lstrip("-").isdecimal() else 10
        return "\n".join(rows[:n] if words[0] == "head" else rows[-n:] if n else [])
    return f"bash: {' '.join(words[:1])}: filter not available in this trainer (grep, wc -l, head, tail)"


# ── addressing ───────────────────────────────────────────────────────────────

def _by_ip(hall: dict, ip: str) -> tuple[dict | None, str]:
    """(device, "os" | "bmc") owning an address; names are accepted for the OS address."""
    for d in hall["devices"]:
        added = [a.split("/")[0] for a in d.get("addresses", {}).get("eno1", [])]
        if ip and (ip in added or (ip in (d["os_ip"], d["hostname"], d["id"]) and "eno1" not in d.get("ip_removed", []))):
            return d, "os"
        if d["bmc_ip"] and ip in (d["bmc_ip"], f"{d['id']}-bmc"):
            return d, "bmc"
    return None, ""


def _ping(hall: dict, target: str, source: dict | None = None) -> str:
    dev, which = _by_ip(hall, target)
    ip = target if not dev else (dev["bmc_ip"] if which == "bmc" else dev["os_ip"] if target in (dev["hostname"], dev["id"]) else target)
    if target in ("8.8.8.8", "1.1.1.1"):
        ok = hw.wan_up(hall) and (source is None or hw.os_reachable(hall, source))
        ip = target
    elif target == hw.WORKSTATION_IP:
        ok = hw.mgmt_ok(hall)
    else:
        ok = bool(dev and (hw.bmc_up(hall, dev) and hw.mgmt_ok(hall) if which == "bmc" else hw.os_reachable(hall, dev)))
    body = "".join(f"\n64 bytes from {ip}: icmp_seq={i} ttl=64 time=0.{2 + i}1 ms" for i in (1, 2, 3)) if ok else ""
    return (f"PING {target} ({ip}) 56(84) bytes of data.{body}\n--- {target} ping statistics ---\n"
            f"3 packets transmitted, {3 if ok else 0} received, {0 if ok else 100}% packet loss")


def _mac(dev_id: str, port: str) -> str:
    """A stable, locally administered address per device port."""
    n = sum((i + 1) * ord(c) for i, c in enumerate(f"{dev_id}/{port}")) & 0xFFFF
    return f"02:42:0a:28:{n >> 8:02x}:{n & 0xff:02x}"


def _traceroute(hall: dict, target: str) -> str:
    dev, _ = _by_ip(hall, target)
    if target in ("8.8.8.8", "1.1.1.1"):
        ok = hw.wan_up(hall)
        gw = hw.find_device(hall, hw.active_router(hall))
        hops = [("leaf-eth-01", "10.40.2.12"), ("spine-01", "10.40.2.13"), (gw["id"], gw["os_ip"]),
                ("carrier", "203.0.113.1"), (target, target)]
        if not ok:
            hops = hops[:2]
    else:
        ok = bool(dev and hw.os_reachable(hall, dev))
        hops = [("leaf-eth-01", "10.40.2.12")] + ([(dev["id"], dev["os_ip"])] if ok and dev["id"] != "leaf-eth-01" else [])
    rows = [f"traceroute to {target}, 30 hops max, 60 byte packets"]
    rows += [f"{i:>2}  {name} ({ip})  0.{i + 1}12 ms  0.{i + 1}05 ms  0.{i + 1}21 ms" for i, (name, ip) in enumerate(hops, 1)]
    if not ok:
        rows += [f"{len(hops) + 1:>2}  * * *"]
    return "\n".join(rows)


# ── workstation ──────────────────────────────────────────────────────────────

def _workstation(hall: dict, argv: list[str]) -> tuple[str, str]:
    cmd, args, here = argv[0], argv[1:], "workstation"
    if cmd == "help":
        return ("Workstation commands:\n"
                "  hosts                       list devices and addresses\n"
                "  ping <ip|name>\n"
                "  ssh [user@]<ip|name>        servers, switches, router, storage, backup\n"
                "  sinfo                       scheduler view of the compute nodes\n"
                "  scontrol update nodename=<n> state=drain|resume | scontrol show node <n> | squeue\n"
                "  traceroute <ip>             path through leaf, spine and router\n"
                "  arp -a\n"
                "  curl -k -u admin:<pw> https://<bmc-ip>/redfish/v1[/Systems|/Chassis|/Managers[/<id>/VirtualMedia/CD]|/UpdateService ...]\n"
                "  tickets                     vendor cases\n"
                f"  ipmitool -I lanplus -H <bmc-ip> -U {hw.BMC_USER} -P '{hw.BMC_PASSWORD}' "
                "chassis status | chassis power on|off|cycle | chassis identify | sensor | sdr type fan | sel list |\n"
                "      sel elist | sel clear | fru print | mc info | lan print 1 | sol activate | chassis bootdev <dev> [options=persistent] | chassis bootparam get 5 | user list 1"), here
    if cmd == "hosts" or (cmd == "cat" and args == ["/etc/hosts"]):
        return "\n".join(f"{d['os_ip']:<12} {d['id']:<12} {'BMC ' + d['bmc_ip'] if d['bmc_ip'] else '':<16} {d['model']}"
                         for d in hall["devices"]), here
    if cmd == "ping" and args:
        return _ping(hall, args[-1]), here
    if cmd == "sinfo":
        rows = []
        for d in hall["devices"]:
            if d["kind"] in _LINUX:
                up = hw.os_up(hall, d) and d["services"].get("slurmd", True)
                state = ("drained" if d["drained"] else "idle") if up else "down*"
                rows.append(f"{'gpu' if d['kind'] == 'gpu' else 'cpu':<6} {d['id']:<10} {state}")
        return "\n".join(["PART   NODE       STATE", *rows]), here
    if cmd == "squeue":
        rows = ["JOBID PARTITION     NAME     USER ST       TIME  NODES NODELIST"]
        for n, d in enumerate(x for x in hall["devices"] if x["kind"] in _LINUX):
            if hw.os_up(hall, d) and not d["drained"] and d["services"].get("slurmd", True):
                part, name = ("gpu", "llm-train") if d["kind"] == "gpu" else ("cpu", "data-prep")
                rows.append(f"{4100 + n:>5} {part:<9} {name:>10} research  R {'2-04:11:0' + str(n % 10):>10}      1 {d['id']}")
        return "\n".join(rows), here
    if cmd == "scontrol" and args[:2] == ["show", "node"] and len(args) == 3:
        node = hw.find_device(hall, args[2])
        if not node or node["kind"] not in _LINUX:
            return f"Node {args[2]} not found", here
        up = hw.os_up(hall, node) and node["services"].get("slurmd", True)
        state = ("IDLE+DRAIN" if node["drained"] else "ALLOCATED") if up else "DOWN*"
        gres = f"gpu:{'h100' if node['gpu_vendor'] == 'nvidia' else 'mi300x'}:{hw.good(node, 'gpu')}" \
            if node["kind"] == "gpu" else "(null)"
        return (f"NodeName={node['id']} Arch=x86_64\n   CPUTot={64 * hw.good(node, 'cpu')} "
                f"RealMemory={65536 * hw.good(node, 'dimm')}\n   Gres={gres}\n   State={state}"
                + (f"\n   Reason={node.get('reason') or 'maintenance'}" if node["drained"] else "")), here
    if cmd == "arp":
        return "\n".join(f"{d['id']} ({d['os_ip']}) at {_mac(d['id'], 'eno1')} [ether] on mgmt0"
                         for d in hall["devices"] if hw.os_reachable(hall, d)) or "no entries", here
    if cmd == "traceroute" and args:
        return _traceroute(hall, args[-1]), here
    if cmd == "scontrol":
        opts = dict(a.split("=", 1) for a in args if "=" in a)
        node = hw.find_device(hall, opts.get("nodename") or opts.get("NodeName") or "")
        state = (opts.get("state") or opts.get("State") or "").lower()
        if args[:1] != ["update"] or not node or node["kind"] not in _LINUX or state not in ("drain", "resume"):
            return "Usage: scontrol update nodename=<node> state=drain|resume [reason=<text>]", here
        if state == "resume" and not hw.os_up(hall, node):
            return f"slurm_update error: node {node['id']} is not responding", here
        node["drained"] = state == "drain"
        node["reason"] = (opts.get("reason") or "").strip()[:60]
        hw.log(node, "info", f"Scheduler: node {'drained' if node['drained'] else 'resumed'}")
        return "", here
    if cmd == "tickets":
        hw.advance(hall)
        return "\n".join(f"{t['id']:<14} {t['device']:<10} {t['slot']:<8} {t['status']}" for t in hall["tickets"]) or "No cases", here
    if cmd == "ssh" and args:
        target = args[-1].split("@")[-1]
        dev, which = _by_ip(hall, target)
        login = args[-1].rpartition("@")[0] or "root"
        if not dev:
            return f"ssh: connect to host {target} port 22: Connection timed out", here
        if which == "bmc":
            return f"ssh: connect to host {target} port 22: Connection refused (use ipmitool for the BMC)", here
        if not hw.os_reachable(hall, dev):
            return f"ssh: connect to host {target} port 22: No route to host", here
        if not dev.get("services", {}).get("sshd", True):
            return f"ssh: connect to host {target} port 22: Connection refused", here
        banner = (f"{dev['model']}\n{dev['hostname']}> connected. Type help." if dev["kind"] not in _LINUX
                  else f"Welcome to Ubuntu 22.04 LTS ({dev['hostname']})")
        if dev["kind"] in _LINUX and login != "root":
            if not host_os.can_login(dev, login):
                return f"{login}@{target}: Permission denied (publickey,password).", here
            return banner, host_os.host_string(dev, {"user": login, "cwd": host_os.home_of(dev, login), "back": ""})
        return banner, dev["id"]
    if cmd == "ipmitool":
        opts, rest, i = {}, [], 0
        while i < len(args):
            if args[i] in ("-I", "-H", "-U", "-P") and i + 1 < len(args):
                opts[args[i]] = args[i + 1]
                i += 2
            else:
                rest.append(args[i])
                i += 1
        dev, which = _by_ip(hall, opts.get("-H", ""))
        if not dev or which != "bmc" or not (hw.bmc_up(hall, dev) and hw.mgmt_ok(hall)):
            return "Error: Unable to establish IPMI v2 / RMCP+ session", here
        if opts.get("-U") != hw.BMC_USER or opts.get("-P") != hw.BMC_PASSWORD:
            return "Error: Unable to establish IPMI v2 / RMCP+ session (bad user name or password)", here
        return _ipmi(hall, dev, rest), here
    if cmd == "curl":
        return _redfish(hall, args), here
    return f"bash: {cmd}: command not found (type help)", here


def _redfish(hall: dict, args: list[str]) -> str:
    """A small Redfish subset: service root, system (boot override, identify LED), thermal, power, manager, virtual media,
    reset and firmware update."""
    user = method = body = ""
    url = ""
    i = 0
    while i < len(args):
        if args[i] in ("-u", "-X", "-d", "-H") and i + 1 < len(args):
            user = args[i + 1] if args[i] == "-u" else user
            method = args[i + 1].upper() if args[i] == "-X" else method
            body = args[i + 1] if args[i] == "-d" else body
            i += 2
            continue
        if args[i].startswith("https://"):
            url = args[i]
        i += 1
    method = method or ("POST" if body else "GET")
    match = re.fullmatch(r"https://([^/]+)(/redfish/v1.*?)/?", url)
    if not match:
        return "curl: usage: curl -k -u admin:<password> https://<bmc-ip>/redfish/v1"
    dev, which = _by_ip(hall, match.group(1))
    if not dev or which != "bmc" or not (hw.bmc_up(hall, dev) and hw.mgmt_ok(hall)):
        return f"curl: (7) Failed to connect to {match.group(1)} port 443: No route to host"
    path = match.group(2)[len("/redfish/v1"):]
    name = dev.get("redfish_id") or {"Dell": "System.Embedded.1", "HPE": "1", "NVIDIA": "DGX", "AMD": "system"}[dev["vendor"]]
    if not path:
        return json.dumps({"RedfishVersion": "1.17.0", "Product": hw.BMC_NAMES[dev["vendor"]],
                           "Systems": {"@odata.id": "/redfish/v1/Systems"}, "Chassis": {"@odata.id": "/redfish/v1/Chassis"},
                           "Managers": {"@odata.id": "/redfish/v1/Managers"}}, indent=2)
    if user != f"{hw.BMC_USER}:{hw.BMC_PASSWORD}":
        return json.dumps({"error": {"code": "Base.1.12.InsufficientPrivilege", "message": "401 Unauthorized"}}, indent=2)
    if path in ("/Systems", "/Chassis", "/Managers"):
        return json.dumps({"Members": [{"@odata.id": f"/redfish/v1{path}/{name}"}], "Members@odata.count": 1}, indent=2)
    health = "OK" if not any(x["device"] == dev["id"] for x in hw.issues(hall)) else "Critical"
    media = re.fullmatch(rf"/(?:Managers|Systems)/{re.escape(name)}/VirtualMedia(/CD(/Actions/VirtualMedia\.(InsertMedia|EjectMedia))?)?", path, re.I)
    if media:
        return _virtual_media(hw, dev, path, method, body, media)
    if path == f"/Systems/{name}" and method == "PATCH":
        return _patch_system(hw, dev, body)
    if path == f"/Systems/{name}":
        return json.dumps({"Id": name, "Model": dev["model"], "Manufacturer": dev["vendor"],
                           "SerialNumber": f"SYS-{dev['id'].replace('-', '').upper()}", "PowerState": dev["power"].title(),
                           "Status": {"Health": health}, "Boot": _boot_object(dev), "LocationIndicatorActive": dev["identify"],
                           "Actions": {"#ComputerSystem.Reset": {"ResetType@Redfish.AllowableValues": list(_RESET_TYPES)}},
                           "ProcessorSummary": {"Count": hw.good(dev, "cpu")},
                           "MemorySummary": {"TotalSystemMemoryGiB": 64 * hw.good(dev, "dimm")}}, indent=2)
    if path == f"/Chassis/{name}/Thermal":
        rows = _sensor_rows(hall, dev)
        return json.dumps({"Temperatures": [{"Name": n, "Reading": v, "Status": st} for n, v, st, k in rows if k == "temperature"],
                           "Fans": [{"Name": n, "Reading": v, "Status": st} for n, v, st, k in rows if k == "fan"]}, indent=2)
    if path == f"/Chassis/{name}/Power":
        return json.dumps({"PowerSupplies": [{"Name": p["slot"], "PartNumber": p["pn"], "SerialNumber": p["serial"],
                                              "Status": "OK" if hw.psu_live(hall, dev, p) else "Critical"}
                                             for p in dev["parts"] if p["kind"] == "psu" and p["present"]]}, indent=2)
    if path == f"/Managers/{name}":
        return json.dumps({"Id": name, "ManagerType": "BMC", "Model": hw.BMC_NAMES[dev["vendor"]],
                           "VirtualMedia": {"@odata.id": f"/redfish/v1/Managers/{name}/VirtualMedia"},
                           "FirmwareVersion": _bmc_fw(dev)}, indent=2)
    if method == "POST" and path == f"/Systems/{name}/Actions/ComputerSystem.Reset":
        kind = re.search(r'"ResetType"\s*:\s*"(\w+)"', body)
        op = _RESET_TYPES.get(kind.group(1) if kind else "")
        if not op:
            return json.dumps({"error": {"message": f"ResetType must be one of {', '.join(_RESET_TYPES)}"}}, indent=2)
        result = hw.set_power(hall, dev, op)
        return "HTTP/1.1 204 No Content" if result["ok"] else json.dumps({"error": {"message": result["error"]}}, indent=2)
    if method == "POST" and path == "/UpdateService/Actions/UpdateService.SimpleUpdate":
        image = re.search(r'"ImageURI"\s*:\s*"[^"]*?(\d+\.\d+)[^"]*"', body)
        if not image:
            return json.dumps({"error": {"message": "ImageURI must name a versioned image"}}, indent=2)
        dev["bmc_fw"] = image.group(1)
        hw.log(dev, "info", f"BMC firmware updated to {image.group(1)}; management controller restarted")
        return json.dumps({"TaskState": "Completed", "Messages": [f"BMC now {image.group(1)}; the host was not rebooted"]}, indent=2)
    return json.dumps({"error": {"code": "Base.1.12.ResourceMissingAtURI", "message": "404 Not Found"}}, indent=2)


_RESET_TYPES = {"On": "on", "ForceOff": "off", "GracefulShutdown": "off", "GracefulRestart": "reset", "ForceRestart": "reset", "PowerCycle": "cycle"}
# Redfish boot targets and the ipmitool bootdev word for each.
_BOOT_TARGETS = {"None": "", "Pxe": "pxe", "Cd": "cdrom", "Hdd": "disk", "BiosSetup": "bios"}


def _redfish_error(message: str, code: str = "Base.1.12.PropertyValueNotInList") -> str:
    return json.dumps({"error": {"code": code, "message": message}}, indent=2)


def _boot_object(dev: dict) -> dict:
    target = dev.get("bootdev", "")
    return {"BootSourceOverrideEnabled": ("Continuous" if dev.get("boot_persistent") else "Once") if target else "Disabled",
            "BootSourceOverrideTarget": next((k for k, v in _BOOT_TARGETS.items() if v == target), "None"),
            "BootSourceOverrideTarget@Redfish.AllowableValues": list(_BOOT_TARGETS)}


def _patch_system(hw, dev: dict, body: str) -> str:
    try:
        data = json.loads(body)
        boot = data.get("Boot") or {}
        current = _boot_object(dev)
        target = boot.get("BootSourceOverrideTarget", current["BootSourceOverrideTarget"])
        enabled = boot.get("BootSourceOverrideEnabled", current["BootSourceOverrideEnabled"] if current["BootSourceOverrideTarget"] != "None" else "Once")
    except (ValueError, AttributeError):
        return _redfish_error("The request body is not valid JSON", "Base.1.12.MalformedJSON")
    if not boot and "LocationIndicatorActive" not in data:
        return _redfish_error("Only Boot and LocationIndicatorActive can be changed", "Base.1.12.PropertyNotWritable")
    if boot:
        if target not in _BOOT_TARGETS:
            return _redfish_error(f"BootSourceOverrideTarget must be one of {', '.join(_BOOT_TARGETS)}")
        if enabled not in ("Disabled", "Once", "Continuous"):
            return _redfish_error("BootSourceOverrideEnabled must be Disabled, Once or Continuous")
        if enabled == "Disabled" or target == "None":
            dev.pop("bootdev", None)
            dev["boot_persistent"] = False
        else:
            dev["bootdev"], dev["boot_persistent"] = _BOOT_TARGETS[target], enabled == "Continuous"
        hw.log(dev, "info", f"Boot override set through Redfish: {target} ({enabled})")
    if "LocationIndicatorActive" in data:
        dev["identify"] = bool(data["LocationIndicatorActive"])
    return "HTTP/1.1 204 No Content"


def _virtual_media(hw, dev: dict, path: str, method: str, body: str, match: "re.Match") -> str:
    if not match.group(1):
        return json.dumps({"Members": [{"@odata.id": f"/redfish/v1{path}/CD"}], "Members@odata.count": 1}, indent=2)
    if not match.group(3):
        return json.dumps({"Id": "CD", "MediaTypes": ["CD", "DVD"], "Image": dev.get("vmedia"), "Inserted": bool(dev.get("vmedia")),
                           "WriteProtected": True}, indent=2)
    if method != "POST":
        return _redfish_error("This action needs a POST request", "Base.1.12.ActionNotSupported")
    if match.group(3).lower() == "ejectmedia":
        if not dev.get("vmedia"):
            return _redfish_error("No virtual media is inserted", "Base.1.12.ResourceInUse")
        dev.pop("vmedia")
        return "HTTP/1.1 204 No Content"
    if dev.get("vmedia"):
        return _redfish_error("Virtual media is already inserted: eject it first", "Base.1.12.ResourceInUse")
    image = re.search(r'"Image"\s*:\s*"((?:https?|nfs|cifs)://[^"]+)"', body)
    if not image:
        return _redfish_error("Image must be an http, https, nfs or cifs URL", "Base.1.12.PropertyValueFormatError")
    dev["vmedia"] = image.group(1)
    hw.log(dev, "info", f"Virtual media inserted: {image.group(1)}")
    return "HTTP/1.1 204 No Content"


def _boot_line(dev: dict) -> str:
    source = dev.get("booted_from", "disk")
    if source != "cdrom":
        return f"Booting from {source}"
    if dev.get("vmedia"):
        return f"Booting from virtual media: {dev['vmedia']}"
    return "No bootable media in the virtual CD drive, booting from disk"


def _bmc_fw(dev: dict) -> str:
    return dev.get("bmc_fw") or {"Dell": "7.10", "HPE": "3.02", "NVIDIA": "24.01", "AMD": "2.14"}.get(dev["vendor"], "1.00")


def _sensor_rows(hall: dict, dev: dict) -> list[tuple[str, str, str, str]]:
    """(name, reading, status, sensor type) as the BMC reports them."""
    inlet = hw.inlet_c(hall)
    rows = [("Inlet Temp", f"{inlet} degrees C", "nc" if inlet >= 30 else "ok", "temperature")]
    on = dev["power"] == "on"
    for p in dev["parts"]:
        fine = p["present"] and p["health"] == "ok"
        if p["kind"] == "fan":
            rows.append((p["slot"], "9800 RPM" if fine and on else "0 RPM", "ok" if fine else "cr", "fan"))
        elif p["kind"] == "psu":
            rows.append((f"{p['slot']} Status", "present" if p["present"] else "absent",
                         "ok" if hw.psu_live(hall, dev, p) else "cr", "power supply"))
        elif p["kind"] == "gpu" and on:
            temp = hw.gpu_temp(hall, dev)
            rows.append((f"{p['slot']} Temp", f"{temp} degrees C" if fine else "na",
                         "cr" if not fine or temp >= 85 else "ok", "temperature"))
        elif p["kind"] in ("cpu", "dimm", "board") and not fine:
            rows.append((f"{p['slot']} Status", "fault" if p["present"] else "absent", "cr", "system"))
    return rows


def _bmc_lan(dev: dict, args: list[str]) -> str:
    if args[:2] == ["lan", "print"]:
        addr = dev["bmc_addr"]
        return ("Set in Progress         : Set Complete\n"
                f"IP Address Source       : {'Static Address' if addr != '0.0.0.0' else 'DHCP Address'}\n"
                f"IP Address              : {addr}\n"
                f"Subnet Mask             : {'255.255.255.0' if addr != '0.0.0.0' else '0.0.0.0'}\n"
                f"MAC Address             : {_mac(dev['id'], 'bmc')}\n"
                f"Default Gateway IP      : {'10.40.1.1' if addr != '0.0.0.0' else '0.0.0.0'}")
    if args[:4] == ["lan", "set", "1", "ipsrc"] and args[4:] == ["static"]:
        return ""
    if args[:4] == ["lan", "set", "1", "ipaddr"] and len(args) == 5:
        if not re.fullmatch(r"(\d{1,3}\.){3}\d{1,3}", args[4]):
            return f"Invalid IP address: {args[4]}"
        dev["bmc_addr"] = args[4]
        hw.log(dev, "info", f"BMC address set to {args[4]}")
        return f"Setting LAN IP Address to {args[4]}"
    if args[:4] in (["lan", "set", "1", "netmask"], ["lan", "set", "1", "defgw"]):
        return f"Setting LAN {args[3]} to {args[-1]}"
    return "Usage: lan print 1 | lan set 1 ipsrc static | lan set 1 ipaddr <ip>"


def _ipmi(hall: dict, dev: dict, args: list[str]) -> str:
    joined = " ".join(args)
    if joined in ("chassis status", "power status", "chassis power status"):
        return (f"System Power         : {dev['power']}\nPower Overload       : false\n"
                f"Cooling/Fan Fault    : {str(hw.failed_fans(dev) > 0).lower()}\n"
                f"Chassis Identify     : {'on' if dev['identify'] else 'off'}")
    if args[:2] == ["chassis", "identify"]:
        dev["identify"] = args[2:] not in (["0"], ["off"])
        return f"Chassis identify interval: {'indefinite (blue ID light on)' if dev['identify'] else 'off'}"
    if args[:2] == ["chassis", "power"] or args[:1] == ["power"]:
        result = hw.set_power(hall, dev, args[-1])
        return (f"Chassis Power Control: {args[-1].title()}" if result["ok"]
                else f"Set Chassis Power failed: {result['error']}")
    if joined in ("sensor", "sdr", "sensor list", "sdr list"):
        return "\n".join(f"{n:<14}| {v:<16}| {st}" for n, v, st, _ in _sensor_rows(hall, dev))
    if args[:2] == ["sdr", "type"] and len(args) > 2:
        wanted = " ".join(args[2:]).lower()
        rows = [f"{n:<16} | {i:02X}h | {st:<3} | {v}" for i, (n, v, st, kind) in enumerate(_sensor_rows(hall, dev), 1)
                if kind == wanted]
        return "\n".join(rows) or "Sensor Types: temperature, fan, power supply, system"
    if joined == "sel list":
        return "\n".join(f"{e['id']:>4x} | {e['severity']:<8} | {e['message']}" for e in dev["sel"]) or "SEL has no entries"
    if joined == "sel elist":
        return "\n".join(f"{e['id']:>4x} | 12/24/2026 | 09:{e['id'] % 60:02d}:00 | {e['message']} | "
                         f"{e['severity'].title()} | Asserted" for e in dev["sel"]) or "SEL has no entries"
    if joined == "sel clear":
        dev["sel"] = []
        return "Clearing SEL.  Please allow a few seconds to erase."
    if joined == "mc info":
        return (f"Device ID                 : 32\nDevice Revision           : 1\nFirmware Revision         : {_bmc_fw(dev)}\n"
                f"IPMI Version              : 2.0\nManufacturer Name         : {dev['vendor']}\n"
                f"Product Name              : {dev['model']}\nDevice Available          : yes")
    if args[:1] == ["lan"]:
        return _bmc_lan(dev, args)
    if args[:2] == ["chassis", "bootdev"] and len(args) in (3, 4) and args[2] in ("pxe", "disk", "cdrom", "bios"):
        persistent = len(args) == 4 and "persistent" in args[3].removeprefix("options=").split(",")
        if len(args) == 4 and not args[3].startswith("options="):
            return "Usage: chassis bootdev pxe|disk|cdrom|bios [options=persistent]"
        dev["bootdev"], dev["boot_persistent"] = args[2], persistent
        return f"Set Boot Device to {args[2]}"
    if joined == "chassis bootparam get 5":
        target = dev.get("bootdev", "")
        label = {"pxe": "Force PXE", "disk": "Force Boot from default Hard-Drive", "cdrom": "Force Boot from CD/DVD",
                 "bios": "Force Boot into BIOS Setup"}.get(target, "No override")
        return ("Boot parameter version: 1\nBoot parameter 5 is valid/unlocked\n Boot Flags :\n"
                f"   - Boot Flag {'Valid' if target else 'Invalid'}\n"
                f"   - Options apply to {'all future boots' if target and dev.get('boot_persistent') else 'only next boot'}\n"
                f"   - Boot Device Selector : {label}")
    if joined == "user list 1":
        return "ID  Name             Callin  Link Auth  IPMI Msg   Channel Priv Limit\n2   admin            true    true       true       ADMINISTRATOR"
    if joined == "sol activate":
        return _sol(hall, dev)
    if joined in ("fru", "fru print"):
        return "\n".join([f"Product Name      : {dev['model']}", f"Product Manufacturer : {dev['vendor']}"]
                         + [f"{p['slot']:<12} {p['label']:<36} {p['serial']}" for p in dev["parts"] if p["present"]])
    return ("Supported: chassis status, chassis power on|off|cycle|reset, chassis identify, sensor, sdr type <type>,\n"
            "sel list|elist|clear, fru print, mc info, lan print 1, lan set 1 ipsrc static, lan set 1 ipaddr <ip>,\n"
            "chassis bootdev pxe|disk|cdrom|bios [options=persistent], chassis bootparam get 5, user list 1, sol activate")


def _sol(hall: dict, dev: dict) -> str:
    """Serial-over-LAN: what the console shows, which works even when the network stack is down."""
    head = "[SOL Session operational.  Use ~? for help]"
    if dev["power"] != "on":
        return f"{head}\n(no output: the host is powered off)\n[terminated ipmitool]"
    problem = hw.boot_problem(dev)
    if problem:
        return (f"{head}\n{dev['vendor']} BIOS 2.1.6\nPOST: memory and processor initialisation...\n"
                f"POST ERROR: {problem}\nSystem halted.\n[terminated ipmitool]")
    return (f"{head}\n{dev['vendor']} BIOS 2.1.6\n{_boot_line(dev)}\n"
            f"Ubuntu 22.04 LTS {dev['hostname']} ttyS1\n{dev['hostname']} login:\n[terminated ipmitool]")


# ── Linux server ─────────────────────────────────────────────────────────────

def _bus(i: int) -> str:
    return f"{(0x18 + i * 0x20) % 0xff:02x}:00.0"


def _broken(dev: dict, pid: str) -> bool:
    part = hw.find_part(dev, pid)
    return bool(part and not (part["present"] and part["health"] == "ok"))


def _gpus(dev: dict) -> list[tuple[int, dict]]:
    out = []
    for i, p in enumerate(x for x in dev["parts"] if x["kind"] == "gpu"):
        if not p["present"]:
            continue
        if _broken(dev, "gpubase0") or (i >= 4 and _broken(dev, "pcisw0")):
            p = {**p, "health": "failed"}  # the card may be fine, but the host cannot reach it
        out.append((i, p))
    return out


def _fabric_down(dev: dict) -> list[str]:
    return [p["slot"] for p in dev["parts"] if p["kind"] == "nvswitch" and not (p["present"] and p["health"] == "ok")]


PACKAGES = {
    "nvidia": {"nvidia-driver-550": "550.90.07", "nvidia-fabricmanager-550": "550.90.07", "datacenter-gpu-manager": "3.3.6",
               "cuda-toolkit-12-4": "12.4.1"},
    "amd": {"amdgpu-dkms": "6.7.0", "rocm": "6.1.2", "amd-smi-lib": "24.5.1"},
    "": {"openssh-server": "8.9p1", "chrony": "4.2"},
}
EXTRA_PACKAGES = {"curl": "7.81.0", "git": "2.34.1", "htop": "3.0.5", "jq": "1.6", "nano": "6.2", "net-tools": "1.60",
                  "nginx": "1.18.0", "tmux": "3.2a", "tree": "2.0.2", "vim": "8.2.3995"}
PACKAGE_SERVICES = {"nginx": "nginx"}
DRIVER_PACKAGE = {"nvidia": "nvidia-driver-550", "amd": "amdgpu-dkms"}
MODULE = {"nvidia": "nvidia", "amd": "amdgpu"}


def _installed(dev: dict) -> dict[str, str]:
    base = {**PACKAGES[""], **PACKAGES.get(dev.get("gpu_vendor") or "", {})}
    base.update({k: EXTRA_PACKAGES[k] for k in dev.get("added_packages", [])})
    return {k: v for k, v in base.items() if k not in dev.get("removed_packages", [])}


def _driver_loaded(dev: dict) -> bool:
    vendor = dev.get("gpu_vendor")
    return not vendor or (DRIVER_PACKAGE[vendor] in _installed(dev) and not dev.get("module_unloaded"))


def _software(dev: dict, cmd: str, args: list[str]) -> str | None:
    """Packages and kernel modules; None when the command is something else."""
    vendor = dev.get("gpu_vendor")
    catalog = {**EXTRA_PACKAGES, **PACKAGES[""], **PACKAGES.get(vendor or "", {})}
    if cmd in ("apt", "apt-get") and args[:1]:
        names = [a for a in args[1:] if not a.startswith("-")]
        if args[0] == "list":
            return "\n".join(f"{k}/jammy,now {v} amd64 [installed]" for k, v in sorted(_installed(dev).items()))
        if args[0] in ("install", "remove", "purge") and names:
            unknown = next((n for n in names if n not in catalog), None)
            if unknown:
                return f"E: Unable to locate package {unknown}"
            removed = set(dev.get("removed_packages", []))
            removed = removed - set(names) if args[0] == "install" else removed | set(names)
            dev["removed_packages"] = sorted(removed)
            added = set(dev.get("added_packages", []))
            extras = set(names) & set(EXTRA_PACKAGES)
            dev["added_packages"] = sorted(added | extras if args[0] == "install" else added - extras)
            for package in extras & set(PACKAGE_SERVICES):
                if args[0] == "install":
                    dev["services"][PACKAGE_SERVICES[package]] = True
                else:
                    dev["services"].pop(PACKAGE_SERVICES[package], None)
            if vendor and DRIVER_PACKAGE[vendor] in names:
                dev["module_unloaded"] = args[0] != "install"
            hw.log(dev, "info", f"Package {args[0]}: {' '.join(names)}")
            return f"Reading package lists... Done\n{'Setting up' if args[0] == 'install' else 'Removing'} {', '.join(names)} ... done"
        if args[0] == "update":
            return "Hit:1 http://archive.ubuntu.com/ubuntu jammy InRelease\nReading package lists... Done"
        return "Usage: apt list --installed | apt-get update|install|remove <package>"
    if cmd == "dpkg" and args[:1] == ["-l"]:
        return "\n".join(f"ii  {k:<28} {v:<14} amd64" for k, v in sorted(_installed(dev).items()))
    if cmd == "modprobe" and args and vendor:
        unload = args[0] == "-r"
        if args[-1] != MODULE[vendor] or (not unload and DRIVER_PACKAGE[vendor] not in _installed(dev)):
            return f"modprobe: FATAL: Module {args[-1]} not found in directory /lib/modules/5.15.0-112-generic"
        dev["module_unloaded"] = unload
        return ""
    return None


def _gpu_fields(hall: dict, dev: dict, index: int, part: dict) -> dict:
    busy = not dev["drained"] and dev["services"].get("slurmd", True)
    total = 81559 if dev["gpu_vendor"] == "nvidia" else 196592
    return {
        "index": str(index), "name": part["label"], "uuid": f"GPU-{part['serial']}", "serial": part["serial"],
        "pci.bus_id": f"00000000:{_bus(index).upper()}", "temperature.gpu": str(hw.gpu_temp(hall, dev)),
        "power.draw": f"{(0.86 if busy else 0.1) * dev['power_limit']:.0f} W", "power.limit": f"{dev['power_limit']}.00 W",
        "memory.total": f"{total} MiB", "memory.used": f"{int(total * 0.82) if busy else 1} MiB",
        "utilization.gpu": f"{97 if busy else 0} %", "persistence_mode": "Enabled" if dev["persistence"] else "Disabled",
        "ecc.errors.uncorrected.volatile.total": "0", "driver_version": "550.90.07",
    }


def _smi(hall: dict, dev: dict, args: list[str]) -> str:
    gpus = _gpus(dev)
    bad = [f"Unable to determine the device handle for GPU0000:{_bus(i).upper()}: Unknown Error"
           for i, p in gpus if p["health"] != "ok"]
    fine = [(i, p) for i, p in gpus if p["health"] == "ok"]
    if "-L" in args:
        return "\n".join([f"GPU {n}: {p['label']} (UUID: GPU-{p['serial']})" for n, (_, p) in enumerate(fine)] + bad)
    if "-pm" in args:
        dev["persistence"] = args[-1] == "1"
        return f"{'Enabled' if dev['persistence'] else 'Disabled'} persistence mode for all GPUs."
    if "-pl" in args:
        if not args[-1].isdecimal() or not 200 <= int(args[-1]) <= dev["gpu_watts"]:
            return f"Provided power limit is not a valid power limit (200-{dev['gpu_watts']} W)."
        dev["power_limit"] = int(args[-1])
        return f"Power limit for all GPUs was set to {args[-1]}.00 W."
    rows = [_gpu_fields(hall, dev, i, p) for i, p in fine]
    query = next((a.split("=", 1)[1] for a in args if a.startswith("--query-gpu=")), None)
    if query is not None:
        fields = [f.strip() for f in query.split(",") if f.strip()]
        unknown = next((f for f in fields if rows and f not in rows[0]), None)
        if unknown or not fields:
            return f'Field "{unknown or ""}" is not a valid field to query.'
        fmt = next((a.split("=", 1)[1] for a in args if a.startswith("--format=")), "")
        if "csv" not in fmt:
            return '"--format=" switch is missing. Please see --help-query-gpu.'

        def value(row, field):
            return re.sub(r" (W|MiB|%)$", "", row[field]) if "nounits" in fmt else row[field]

        head = [] if "noheader" in fmt else [", ".join(fields)]
        return "\n".join(head + [", ".join(value(r, f) for f in fields) for r in rows] + bad)
    if "-q" in args:
        section = args[args.index("-d") + 1].upper() if "-d" in args and args.index("-d") + 1 < len(args) else ""
        blocks = {
            "TEMPERATURE": lambda r: (f"    Temperature\n        GPU Current Temp                  : {r['temperature.gpu']} C\n"
                                      "        GPU Slowdown Temp                 : 85 C\n"
                                      "        GPU Shutdown Temp                 : 90 C"),
            "POWER": lambda r: (f"    GPU Power Readings\n        Power Draw                        : {r['power.draw']}\n"
                                f"        Current Power Limit               : {r['power.limit']}\n"
                                f"        Max Power Limit                   : {dev['gpu_watts']}.00 W"),
            "ECC": lambda r: ("    ECC Errors\n        Volatile\n            SRAM Uncorrectable            : 0\n"
                              "            DRAM Uncorrectable            : 0"),
            "MEMORY": lambda r: (f"    FB Memory Usage\n        Total                             : {r['memory.total']}\n"
                                 f"        Used                              : {r['memory.used']}"),
        }
        chosen = [blocks[section]] if section in blocks else list(blocks.values())
        out = ["==============NVSMI LOG==============", f"Driver Version                            : 550.90.07",
               f"Attached GPUs                             : {len(rows)}"]
        for r in rows:
            out += [f"GPU {r['pci.bus_id']}"] + [b(r) for b in chosen]
        return "\n".join(out + bad)
    if args[:2] == ["topo", "-m"]:
        ids = [f"GPU{i}" for i, _ in fine]
        grid = ["        " + "".join(f"{g:<6}" for g in ids) + "CPU Affinity  NUMA Affinity"]
        for i, _ in fine:
            side = 0 if i < 4 else 1
            link = "PHB" if _fabric_down(dev) or not dev["services"].get("nvidia-fabricmanager", True) else "NV18"
            grid.append(f"GPU{i:<5}" + "".join(f"{' X' if j == i else link:<6}" for j, _ in fine)
                        + f"{'0-31' if not side else '32-63':<14}{side}")
        return "\n".join(grid + bad)
    if args[:2] == ["nvlink", "-s"]:
        out = []
        for i, p in fine:
            out.append(f"GPU {i}: {p['label']}")
            out += [f"\t Link {n}: 26.562 GB/s" for n in range(18)]
        return "\n".join(out + bad)
    temp = hw.gpu_temp(hall, dev)
    rule = "+-----------------------------------------+------------------------+----------------------+"
    out = [
        "+-----------------------------------------------------------------------------------------+",
        "| NVIDIA-SMI 550.90.07              Driver Version: 550.90.07      CUDA Version: 12.4     |",
        "|-----------------------------------------+------------------------+----------------------|",
        "| GPU  Name                 Persistence-M | Bus-Id          Disp.A | Volatile Uncorr. ECC |",
        "| Fan  Temp   Perf          Pwr:Usage/Cap |           Memory-Usage | GPU-Util  Compute M. |",
        "|=========================================+========================+======================|",
    ]
    for r, (_, p) in zip(rows, fine):
        mode = "On " if dev["persistence"] else "Off"
        out.append(f"| {r['index']:>3}  {p['label'][:26]:<26}   {mode}    | {r['pci.bus_id']} Off | {0:>20} |")
        out.append(f"| N/A  {temp:>3}C    P0          {r['power.draw'][:-2]:>4}W / {dev['power_limit']:>4}W |"
                   f" {r['memory.used'][:-4]:>6}MiB / {r['memory.total'][:-4]:>6}MiB |"
                   f" {r['utilization.gpu'][:-2]:>7}%      Default |")
        out.append(rule)
    note = ["WARNING: HW thermal slowdown active"] if temp >= 85 else []
    return "\n".join([*out, *note, *bad])


def _rocm(hall: dict, dev: dict, args: list[str]) -> str:
    rows = [(i, _gpu_fields(hall, dev, i, p)) for i, p in _gpus(dev) if p["health"] == "ok"]
    errors = [f"ERROR: GPU[{i}] : unable to query device" for i, p in _gpus(dev) if p["health"] != "ok"]
    title = "========================= ROCm System Management Interface ========================="
    end = "=============================== End of ROCm SMI Log ================================"
    if "--showtemp" in args:
        body = [f"GPU[{i}]\t\t: Temperature (Sensor edge) (C): {r['temperature.gpu']}.0" for i, r in rows]
    elif "--showpower" in args:
        body = [f"GPU[{i}]\t\t: Average Graphics Package Power (W): {r['power.draw'][:-2]}.0" for i, r in rows]
    elif "--showid" in args or "--showserial" in args:
        body = [f"GPU[{i}]\t\t: Serial Number: {r['serial']}" for i, r in rows]
    elif "--showmemuse" in args:
        body = [f"GPU[{i}]\t\t: GPU memory use (%): {82 if r['memory.used'] != '1 MiB' else 0}" for i, r in rows]
    else:
        body = ["GPU  Temp    AvgPwr  SCLK     MCLK     Fan  Perf  PwrCap  VRAM%  GPU%"]
        body += [f"{i:<4} {r['temperature.gpu'] + '.0c':<7} {r['power.draw'][:-2] + 'W':<7} 2100Mhz  1300Mhz  0%   auto  "
                 f"{str(dev['power_limit']) + '.0W':<7} {82 if r['memory.used'] != '1 MiB' else 0:>3}%   "
                 f"{r['utilization.gpu'][:-2]:>3}%" for i, r in rows]
    return "\n".join([title, *body, *errors, end])


def _ifaces(dev: dict) -> list[str]:
    return [p["slot"] for p in dev["parts"] if p["kind"] == "nic" and p["present"]]


def _server(hall: dict, dev: dict, argv: list[str]) -> tuple[str, str]:
    cmd, args, here = argv[0], argv[1:], dev["id"]
    is_gpu = dev["kind"] == "gpu"
    if cmd in ("exit", "logout"):
        return f"Connection to {dev['os_ip']} closed.", "workstation"
    if cmd in ("reboot", "poweroff") or (cmd == "shutdown" and args):
        if cmd == "poweroff" or (cmd == "shutdown" and "-h" in args):
            hw.set_power(hall, dev, "off")
        else:
            hw.log(dev, "info", "OS requested a reboot")
            dev["if_down"] = []
            dev["booted_at"] = hw.now()
        return f"Connection to {dev['os_ip']} closed by remote host.", "workstation"
    if cmd == "help":
        return ("hostname, hostnamectl set-hostname <name>, uptime, uname -a, lspci, lscpu, free -h, numactl -H,\n"
                "lsblk, df -h, nvme list, smartctl -a /dev/nvme0n1, lsmod, cat /etc/os-release, cat /proc/meminfo,\n"
                "dmidecode -t system|bios|baseboard|memory, dmesg, sensors, diagbundle (lab tooling),\n"
                "ipmitool sensor|sdr type fan|sel list|sel elist|fru print|mc info|lan print 1|chassis identify,\n"
                "nvidia-smi [-L|-q -d POWER|--query-gpu=index,temperature.gpu --format=csv|topo -m|nvlink -s],\n"
                "rocm-smi [--showtemp|--showpower|--showid], dcgmi diag -r 1, ibstat, ibstatus,\n"
                "ip link, ip -s link, ip link set <if> up|down, ip addr, ip addr add <cidr> dev <if>, ip route,\n"
                "ethtool <if>, ethtool -i <if>, ping,\n"
                "apt list --installed, apt-get install|remove <pkg>, dpkg -l, modprobe [-r] <module>,\n"
                "amd-smi list|static,\n"
                "systemctl status|start|stop|restart <service>, reboot, poweroff, exit"), here
    if cmd == "hostname":
        return dev["hostname"], here
    soft = _software(dev, cmd, args)
    if soft is not None:
        return soft, here
    out = _host_info(hall, dev, cmd, args)
    if out is not None:
        return out, here
    if cmd == "hostnamectl":
        if args[:1] == ["set-hostname"] and len(args) == 2 and args[1].replace("-", "").isalnum() and len(args[1]) <= 40:
            dev["hostname"] = args[1]
            return "", here
        return f"   Static hostname: {dev['hostname']}\n  Operating System: Ubuntu 22.04 LTS", here
    if cmd == "uptime":
        since = int(hw.now() - dev["booted_at"]) // 60 if dev.get("booted_at") else 0
        up = f"{since // 60}:{since % 60:02d}" if since >= 60 else f"{since} min"
        return f" up {up if dev.get('booted_at') else '12 days'},  load average: {0.5 * len(_gpus(dev)) if is_gpu else 1.2:.2f}", here
    if cmd in ("diagbundle", "sosreport") or (cmd == "nvidia-bug-report.sh" and dev.get("gpu_vendor") != "amd"):
        hw.collect_diag(dev)
        note = " (diagbundle is lab tooling, not a vendor command.)" if cmd == "diagbundle" else ""
        return f"Support bundle written to /var/tmp/{dev['id']}-bundle.tar.gz and attached to the service record.{note}", here
    if cmd == "amd-smi" and dev.get("gpu_vendor") == "amd":
        if not _driver_loaded(dev):
            return "amdsmi: amdgpu driver is not loaded", here
        if args[:1] == ["list"]:
            return "\n".join(f"GPU: {i}\n    BDF: 0000:{_bus(i)}\n    UUID: {p['serial']}" if p["health"] == "ok"
                             else f"GPU: {i}\n    ERROR: not responding" for i, p in _gpus(dev)), here
        if args[:1] == ["static"]:
            return "\n".join(f"GPU: {i}\n    ASIC: AMD Instinct MI300X\n    VRAM: 196592 MB" for i, _ in _gpus(dev)), here
        return "Usage: amd-smi list|static", here
    if cmd in ("nvidia-smi", "rocm-smi"):
        if not is_gpu or (cmd == "nvidia-smi") != (dev["gpu_vendor"] == "nvidia"):
            return f"bash: {cmd}: command not found", here
        if not _driver_loaded(dev):
            return ("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver. Make sure that the "
                    "latest NVIDIA driver is installed and running." if cmd == "nvidia-smi"
                    else "ERROR: amdgpu driver is not loaded"), here
        if cmd == "nvidia-smi":
            return _smi(hall, dev, args), here
        return _rocm(hall, dev, args), here
    if cmd == "dcgmi" and is_gpu and args[:1] == ["diag"]:
        if dev["gpu_vendor"] != "nvidia":
            return "bash: dcgmi: command not found", here
        if not dev["services"]["dcgm"]:
            return "Error: unable to connect to the DCGM host engine (is the dcgm service running?)", here
        rows = [f"GPU {i}: {'PASS' if p['health'] == 'ok' else 'FAIL - device not responding'}" for i, p in _gpus(dev)]
        rows += [f"GPU {i}: MISSING" for i in range(8) if i not in {n for n, _ in _gpus(dev)}]
        down = _fabric_down(dev)
        rows += [f"NVLink fabric: FAIL - {', '.join(down)} not responding" if down
                 else "NVLink fabric: PASS" if dev["services"]["nvidia-fabricmanager"] else "NVLink fabric: FAIL - fabric manager stopped"]
        return "\n".join(["Successfully ran diagnostic for group.", *sorted(rows)]), here
    if cmd == "lspci":
        rows = []
        if is_gpu:
            maker = ("3D controller: NVIDIA Corporation GH100 [H100]" if dev["gpu_vendor"] == "nvidia"
                     else "Processing accelerators: Advanced Micro Devices, Inc. [AMD/ATI] Aqua Vanjaram [MI300X]")
            rows = [f"{_bus(i)} {maker}{'' if p['health'] == 'ok' else ' (rev ff)'}" for i, p in _gpus(dev)]
        for n, name in enumerate(_ifaces(dev)):
            kind = "Infiniband controller: Mellanox MT2910 [ConnectX-7]" if name.startswith("ib") \
                else "Ethernet controller: 25GbE adapter"
            rows.append(f"{0xa0 + n:02x}:00.0 {kind}")
        rows += [f"{0xc0 + i:02x}:00.0 Non-Volatile memory controller: NVMe SSD"
                 for i, p in enumerate(x for x in dev["parts"] if x["kind"] == "drive") if p["present"]]
        return "\n".join(rows), here
    if cmd == "lscpu":
        return f"Architecture:  x86_64\nSocket(s):     {hw.good(dev, 'cpu')}\nModel name:    {dev['cpu_model']}", here
    if cmd == "free":
        total = 64 * hw.good(dev, "dimm")
        return f"               total        used        free\nMem:          {total}Gi        41Gi      {total - 41}Gi", here
    if cmd == "dmidecode":
        return "\n".join(f"Memory Device\n\tLocator: DIMM_{p['slot']}\n\tSize: "
                         f"{'64 GB' if p['present'] else 'No Module Installed'}\n\tSerial Number: "
                         f"{p['serial'] if p['present'] else 'NO DIMM'}" for p in dev["parts"] if p["kind"] == "dimm"), here
    drives = [(i, p) for i, p in enumerate(x for x in dev["parts"] if x["kind"] == "drive")
              if p["present"] and p["health"] == "ok"]
    if cmd == "lsblk":
        rows = [f"nvme{i}n1  259:{i}    0  3.5T  0 disk {'/' if i < 2 else f'/data{i - 2}'}" for i, _ in drives]
        return "\n".join(["NAME     MAJ:MIN RM  SIZE RO TYPE MOUNTPOINTS", *rows]), here
    if cmd == "df":
        rows = [f"/dev/nvme{i}n1     3.5T  1.1T  2.4T  32% {'/' if i < 2 else f'/data{i - 2}'}" for i, _ in drives]
        return "\n".join(["Filesystem       Size  Used Avail Use% Mounted on", *rows]), here
    if cmd == "ibstat":
        out = []
        for i, n in enumerate(x for x in _ifaces(dev) if x.startswith("ib")):
            up = hw.link_up(hall, dev, n)
            phys = "LinkUp" if up else "Disabled" if n in dev["if_down"] else "Polling"
            out.append(f"CA 'mlx5_{i}' ({n})\n\tPort 1:\n\t\tState: {'Active' if up else 'Down'}\n\t\t"
                       f"Physical state: {phys}\n\t\tRate: {400 if up else 10}")
        return "\n".join(out), here
    if cmd == "ip" and args[:2] == ["link", "set"] and len(args) >= 4:
        nic = args[3] if args[2] == "dev" else args[2]
        if nic not in _ifaces(dev):
            return f'Cannot find device "{nic}"', here
        if args[-1] == "down":
            dev["if_down"] = sorted({*dev["if_down"], nic})
            if nic == "eno1":
                return f"Connection to {dev['os_ip']} closed by remote host.", "workstation"
        elif args[-1] == "up":
            dev["if_down"] = [n for n in dev["if_down"] if n != nic]
        else:
            return "Usage: ip link set <interface> up|down", here
        return "", here
    extra = dev.setdefault("addresses", {})
    if cmd == "ip" and args[:2] in (["addr", "add"], ["addr", "del"], ["a", "add"], ["a", "del"]):
        match = len(args) == 5 and args[3] == "dev" and re.fullmatch(r"(\d{1,3}\.){3}\d{1,3}/\d{1,2}", args[2])
        if not match or args[4] not in _ifaces(dev):
            return "Usage: ip addr add|del <address>/<prefix> dev <interface>", here
        nic, address = args[4], args[2].split("/")[0]
        current = extra.get(nic, [])
        removed = set(dev.get("ip_removed", []))
        primary = nic == "eno1" and address == dev["os_ip"]
        if args[1] == "add":
            if primary:
                removed.discard(nic)
            elif any(address == d["os_ip"] or address == d["bmc_ip"] for d in hall["devices"]):
                return f"RTNETLINK answers: address {address} is already in use on the network", here
            else:
                extra[nic] = [*current, args[2]][-4:]
        elif primary:
            removed.add(nic)
        else:
            extra[nic] = [a for a in current if a != args[2]]
        dev["ip_removed"] = sorted(removed)
        if primary and args[1] == "del":
            return f"Connection to {dev['os_ip']} closed by remote host.", "workstation"
        return "", here
    if cmd == "ip" and args[:1] in (["route"], ["r"]):
        return f"default via 10.40.0.1 dev eno1\n10.40.0.0/24 dev eno1 proto kernel scope link src {dev['os_ip']}", here
    if cmd == "ip" and args[:1] and args[0] in ("link", "a", "addr", "address", "-br", "l"):
        rows = []
        show_addr = "link" not in args and args[0] != "l"
        for i, n in enumerate(_ifaces(dev)):
            state = "UP" if hw.link_up(hall, dev, n) else "DOWN"
            base = ([] if n in dev.get("ip_removed", []) else
                    [f"{dev['os_ip']}/24" if n == "eno1" else f"10.50.{i}.{dev['os_ip'].rsplit('.', 1)[1]}/24"])
            addr = " ".join(base + extra.get(n, [])) if show_addr else ""
            rows.append(f"{n:<8} {state:<6} {addr}".rstrip())
        return "\n".join(rows), here
    if cmd == "ethtool" and args:
        nic = args[-1]
        if nic not in _ifaces(dev):
            return "Cannot get device settings: No such device", here
        ib = nic.startswith("ib")
        if args[0] == "-i":
            return (f"driver: {'mlx5_core' if ib else 'bnxt_en'}\nversion: 24.04-0.6.6\n"
                    f"firmware-version: {'28.39.1002' if ib else '227.1.95.0'}\n"
                    f"bus-info: 0000:{0xa0 + _ifaces(dev).index(nic):02x}:00.0"), here
        up = hw.link_up(hall, dev, nic)
        speed = f"{400000 if ib else 25000}Mb/s" if up else "Unknown!"
        return (f"Settings for {nic}:\n\tSupported ports: [ FIBRE ]\n\tSpeed: {speed}\n"
                f"\tDuplex: {'Full' if up else 'Unknown! (255)'}\n\tAuto-negotiation: on\n"
                f"\tLink detected: {'yes' if up else 'no'}"), here
    if cmd == "systemctl" and len(args) >= 2:
        op, unit = args[0], args[1].removesuffix(".service")
        if unit not in dev["services"]:
            return f"Unit {unit}.service could not be found. (known: {', '.join(dev['services'])})", here
        if op in ("start", "restart", "stop"):
            if unit == "nvidia-fabricmanager" and op != "stop" and _fabric_down(dev):
                return "Job for nvidia-fabricmanager.service failed: NVSwitch initialisation error.", here
            dev["services"][unit] = op != "stop"
            return "", here
        if op in ("status", "is-active"):
            active = "active (running)" if dev["services"][unit] else "inactive (dead)"
            return f"{unit}.service\n     Active: {active}", here
        return "Usage: systemctl status|start|stop|restart <service>", here
    if cmd == "ping" and args:
        return _ping(hall, args[-1], dev), here
    if cmd == "sensors":
        rows = [f"Inlet:        +{hw.inlet_c(hall)}.0 C", f"CPU Package:  +{hw.inlet_c(hall) + 34}.0 C"]
        for i in (0, 1):
            if _broken(dev, f"heatsink{i}"):
                rows.append(f"CPU{i} Package:  +{hw.inlet_c(hall) + 68}.0 C  (THROTTLING: heatsink)")
        if is_gpu:
            rows += [f"GPU{i}:         +{hw.gpu_temp(hall, dev)}.0 C" for i, p in _gpus(dev) if p["health"] == "ok"]
        return "\n".join(rows), here
    if cmd == "ipmitool":
        return _ipmi(hall, dev, args), here
    if cmd in ("dmesg", "journalctl"):
        rows = ["[    0.000000] Linux version 5.15.0 (buildd)"]
        if is_gpu:
            rows += [f"[  812.{i:06d}] NVRM: Xid (PCI:0000:{_bus(i)}): 79, GPU has fallen off the bus."
                     if dev["gpu_vendor"] == "nvidia" else f"[  812.{i:06d}] amdgpu 0000:{_bus(i)}: GPU reset failed"
                     for i, p in _gpus(dev) if p["health"] != "ok"]
        rows += [f"[  905.000000] EDAC MC0: UE memory error on DIMM_{p['slot']}"
                 for p in dev["parts"] if p["kind"] == "dimm" and p["present"] and p["health"] != "ok"]
        rows += [f"[  908.000000] mce: [Hardware Error]: {p['slot']} disabled"
                 for p in dev["parts"] if p["kind"] == "cpu" and p["present"] and p["health"] != "ok"]
        rows += [f"[  913.000000] mlx5_core {n}: Link down" for n in _ifaces(dev) if not hw.link_up(hall, dev, n)]
        return "\n".join(rows), here
    return f"bash: {cmd}: command not found (type help)", here


def _host_info(hall: dict, dev: dict, cmd: str, args: list[str]) -> str | None:
    """Read-only Linux tools; None when the command is handled elsewhere."""
    drives = [(i, p) for i, p in enumerate(x for x in dev["parts"] if x["kind"] == "drive") if p["present"]]
    is_gpu = dev["kind"] == "gpu"
    size = "3.84" if is_gpu else "1.92"
    if cmd == "uname":
        full = f"Linux {dev['hostname']} 5.15.0-112-generic #122-Ubuntu SMP x86_64 x86_64 x86_64 GNU/Linux"
        return full if "-a" in args else "5.15.0-112-generic" if "-r" in args else "Linux"
    if cmd == "numactl" and args[:1] in (["-H"], ["--hardware"]):
        dimms = [p for p in dev["parts"] if p["kind"] == "dimm" and p["present"] and p["health"] == "ok"]
        half = len([p for p in dev["parts"] if p["kind"] == "dimm"]) // 2
        sizes = [0, 0]
        for n, p in enumerate(x for x in dev["parts"] if x["kind"] == "dimm"):
            if p in dimms:
                sizes[n // max(half, 1) % 2] += 65536
        return ("available: 2 nodes (0-1)\nnode 0 cpus: 0-31\n"
                f"node 0 size: {sizes[0]} MB\nnode 1 cpus: 32-63\nnode 1 size: {sizes[1]} MB\n"
                "node distances:\nnode   0   1\n  0:  10  21\n  1:  21  10")
    if cmd == "lsmod":
        mods = ["mlx5_core", "ib_uverbs", "nvme", "ipmi_si", "ipmi_devintf"]
        if is_gpu:
            mods = (["nvidia", "nvidia_uvm", "nvidia_peermem"] if dev["gpu_vendor"] == "nvidia" else ["amdgpu"]) + mods
        return "\n".join(["Module                  Size  Used by"]
                         + [f"{m:<22} {(i + 3) * 40960:>7}  {max(0, 2 - i)}" for i, m in enumerate(mods)])
    if cmd == "nvme" and args[:1] == ["list"]:
        rows = ["Node             SN                   Model                    Usage                 FW Rev"]
        rows += [f"/dev/nvme{i}n1     {p['serial'][:20]:<20} {dev['vendor']} NVMe {size}TB        "
                 f"1.10  TB / {size} TB     GDC5602Q" for i, p in drives if p["health"] == "ok"]
        return "\n".join(rows)
    if cmd == "smartctl":
        match = re.fullmatch(r"/dev/nvme(\d+)(n1)?", args[-1] if args else "")
        part = match and next((p for i, p in drives if i == int(match.group(1))), None)
        if not part:
            return f"Smartctl open device: {args[-1] if args else ''} failed: No such device"
        fine = part["health"] == "ok"
        return (f"=== START OF INFORMATION SECTION ===\nModel Number:    {dev['vendor']} NVMe {size}TB\n"
                f"Serial Number:   {part['serial']}\n=== START OF SMART DATA SECTION ===\n"
                f"SMART overall-health self-assessment test result: {'PASSED' if fine else 'FAILED!'}\n"
                f"Critical Warning:                   {'0x00' if fine else '0x04'}\nTemperature:                        "
                f"{hw.inlet_c(hall) + 12} Celsius\nPercentage Used:                    3%\n"
                f"Media and Data Integrity Errors:    {0 if fine else 214}")
    if cmd == "dmidecode" and args[:1] == ["-t"] and args[1:2] and args[1] in ("system", "bios", "baseboard", "1", "0", "2"):
        if args[1] in ("bios", "0"):
            return f"BIOS Information\n\tVendor: {dev['vendor']}\n\tVersion: 2.1.6\n\tRelease Date: 05/14/2026"
        if args[1] in ("system", "1"):
            return (f"System Information\n\tManufacturer: {dev['vendor']}\n\tProduct Name: {dev['model']}\n"
                    f"\tSerial Number: SYS-{dev['id'].replace('-', '').upper()}")
        board = hw.find_part(dev, "board0")
        return (f"Base Board Information\n\tManufacturer: {dev['vendor']}\n\tProduct Name: System board\n"
                f"\tSerial Number: {board['serial']}")
    if cmd == "ibstatus":
        out = []
        for i, n in enumerate(x for x in _ifaces(dev) if x.startswith("ib")):
            up = hw.link_up(hall, dev, n)
            out.append(f"Infiniband device 'mlx5_{i}' port 1 status:\n\tbase lid:\t 0x{i + 1 if up else 0xffff:x}\n"
                       f"\tstate:\t\t {'4: ACTIVE' if up else '1: DOWN'}\n"
                       f"\tphys state:\t {'5: LinkUp' if up else '2: Polling'}\n"
                       f"\trate:\t\t {'400 Gb/sec (4X NDR)' if up else '10 Gb/sec (4X SDR)'}\n\tlink_layer:\t InfiniBand")
        return "\n\n".join(out)
    if cmd == "ip" and args[:2] == ["-s", "link"]:
        names = [args[-1]] if args[-1] in _ifaces(dev) else _ifaces(dev)
        out = []
        for i, n in enumerate(names, 2):
            up = hw.link_up(hall, dev, n)
            out.append(f"{i}: {n}: <BROADCAST,MULTICAST{',UP,LOWER_UP' if up else ''}> mtu 9000 state "
                       f"{'UP' if up else 'DOWN'}\n    link/ether {_mac(dev['id'], n)}\n"
                       f"    RX: bytes  packets  errors dropped\n    {'918273645  812734   0      0' if up else '0          0        0      0'}\n"
                       f"    TX: bytes  packets  errors dropped\n    {'736451928  700121   0      0' if up else '0          0        0      0'}")
        return "\n".join(out)
    return None


# ── switch / router CLI ──────────────────────────────────────────────────────

def _network(hall: dict, dev: dict, mode: str, argv: list[str]) -> tuple[str, str]:
    words = [w.lower() for w in argv]
    line = " ".join(words)
    name = dev["id"]
    here = f"{name}({mode})" if mode else name
    router = dev["kind"] == "router"
    if words[0] in ("exit", "quit"):
        if mode.startswith("config-if") or mode == "config-router":
            return "", f"{name}(config)"
        if mode:
            return "", name
        return f"Connection to {dev['os_ip']} closed.", "workstation"
    if line == "end":
        return "", name
    if words[0] in ("help", "?"):
        return ("show version | inventory | interfaces status | interfaces transceiver | interfaces counters errors |\n"
                "     mac address-table | lldp neighbors | spanning-tree | ip interface brief | arp | clock |\n"
                "     processes cpu | running-config | environment | logging | vlan | tech-support"
                + (" | ip route" if router else "") + "\nconfigure terminal, interface swpN, shutdown, no shutdown,\n"
                "switchport access vlan <id>, description <text>"
                + (", ip route <prefix> <next-hop>, no ip route <prefix>,\n"
                   "show ip bgp summary | ip ospf neighbor | vrrp, router bgp 65001, [no] neighbor <ip> shutdown" if router else "")
                + "\nwrite memory, reload, ping <ip>, end, exit"), here
    if line in ("show version", "show ver"):
        return f"{dev['vendor']} {dev['model']}\nHostname: {dev['hostname']}\nSystem serial: SW-{name.upper()}", here
    if line in ("show interfaces status", "show int status", "show interface status"):
        rows = []
        for port, cfg in dev["ports"].items():
            status, peer, cable = hw.port_state(hall, dev, port)
            link = f"{peer['id']} {cable['port']}" if peer else ""
            rows.append(f"{port:<6} {status:<11} {cfg['vlan']:<5} {link or cfg['description']}")
        for c in dev["cables"]:
            if c["type"] != "power":
                rows.append(f"{c['port']:<6} {'connected' if hw.link_up(hall, dev, c['id']) else 'notconnect':<11} {'-':<5} {c['to']} {c['to_port']}".rstrip())
        return "\n".join(["Port   Status      Vlan  Connected to", *rows]), here
    if line == "show vlan":
        vlans: dict[int, list[str]] = {}
        for port, cfg in dev["ports"].items():
            vlans.setdefault(cfg["vlan"], []).append(port)
        return "\n".join(f"VLAN {v:<5} {', '.join(p)}" for v, p in sorted(vlans.items())), here
    if line in ("show running-config", "show run", "show startup-config"):
        ports = dev["startup"] if line.endswith("startup-config") else dev["ports"]
        out = [f"hostname {dev['hostname']}"]
        for port, cfg in ports.items():
            out += [f"interface {port}"] + ([f" description {cfg['description']}"] if cfg["description"] else [])
            out += [f" switchport access vlan {cfg['vlan']}"] + ([" shutdown"] if cfg["shutdown"] else [])
        out += [f"ip route {p} {h}" for p, h in dev["routes"].items()]
        return "\n".join(out), here
    out = _net_show(hall, dev, line)
    if out is not None:
        return out, here
    if router and line == "show ip bgp summary":
        state = "Idle (Admin)" if dev["bgp_down"] else "Active" if not hw.link_up(hall, dev, "wan0") else "812000"
        return ("BGP router identifier " + dev["os_ip"] + ", local AS number 65001\n"
                "Neighbor        V    AS     Up/Down   State/PfxRcd\n"
                f"{hw.CARRIER_PEER:<15} 4 64500  {'never' if dev['bgp_down'] else '12d03h':<9} {state}"), here
    if router and line == "show ip ospf neighbor":
        port = "uplink1" if name == "rtr-01" else "uplink2"
        up = hw.link_up(hall, hw.find_device(hall, "spine-01"), port)
        return ("Neighbor ID     Pri  State      Interface\n" + (f"10.40.2.13      1    FULL/DR    swp1" if up else "")).rstrip(), here
    if router and line in ("show vrrp", "show redundancy"):
        master = hw.active_router(hall)
        tracked = "up" if hw.router_tracked_up(hall, name) else "down"
        return (f"VRRP group 1  virtual IP 10.40.0.1\n  State: {'Master' if master == name else 'Backup'}\n"
                f"  Priority: {200 if name == 'rtr-01' else 100}\n  Tracked (spine link, wan0, BGP): {tracked}\n  Master router: {master}"), here
    if line == "show ip route" and router:
        return "\n".join(f"{p:<18} via {h}" for p, h in dev["routes"].items()) or "No routes", here
    if line in ("show environment", "show env"):
        return "\n".join(f"{p['slot']:<6} {'OK' if p['present'] and p['health'] == 'ok' else 'FAIL' if p['present'] else 'ABSENT'}"
                         for p in dev["parts"] if p["kind"] in ("psu", "fan")), here
    if line in ("show logging", "show log"):
        return "\n".join(e["message"] for e in dev["sel"]) or "Log buffer is empty", here
    if line in ("show tech-support", "show tech"):
        hw.collect_diag(dev)
        return "Tech-support archive generated and attached to the service record.", here
    if line.startswith("show interfaces swp") or line.startswith("show interface swp"):
        port = words[-1]
        if port not in dev["ports"]:
            return f"% Invalid interface {port}", here
        optic = hw.find_part(dev, f"sfp-{port}")
        transceiver = "none (copper)" if not optic else "absent" if not optic["present"] else \
            "OK" if optic["health"] == "ok" else "FAULT: no receive power"
        return (f"{port} is {hw.port_state(hall, dev, port)[0]}\n  Description: {dev['ports'][port]['description']}\n"
                f"  Access VLAN: {dev['ports'][port]['vlan']}\n  Transceiver: {transceiver}"), here
    if words[0] == "ping" and len(words) > 1:
        return _ping(hall, words[-1]), here
    if line in ("configure terminal", "conf t", "configure t"):
        return "Enter configuration commands, one per line. End with 'end'.", f"{name}(config)"
    if line in ("write memory", "wr", "wr mem", "copy running-config startup-config"):
        dev["startup"] = {n: dict(p) for n, p in dev["ports"].items()}
        return "Building configuration...\n[OK]", here
    if line == "reload":
        hw.set_power(hall, dev, "cycle")
        return "Reloading. Unsaved configuration is discarded.", "workstation"
    if mode:
        if words[0] == "interface" and len(words) == 2:
            if words[1] not in dev["ports"]:
                return f"% Invalid interface {words[1]}", here
            return "", f"{name}(config-if {words[1]})"
        if router and words[:2] == ["ip", "route"] and len(words) == 4:
            if not re.fullmatch(r"(\d{1,3}\.){3}\d{1,3}/\d{1,2}", words[2]):
                return "% Invalid prefix", here
            dev["routes"][words[2]] = argv[3]
            return "", here
        if router and words[:3] == ["no", "ip", "route"] and len(words) >= 4:
            return ("" if dev["routes"].pop(words[3], None) else "% No matching route"), here
        if router and words == ["router", "bgp", "65001"]:
            return "", f"{name}(config-router)"
        if router and mode == "config-router" and words[-3:] == ["neighbor", hw.CARRIER_PEER, "shutdown"] \
                and words[:-3] in ([], ["no"]):
            dev["bgp_down"] = words[0] != "no"
            hw.log(dev, "warning" if dev["bgp_down"] else "info",
                   f"BGP neighbor {hw.CARRIER_PEER} {'shut down' if dev['bgp_down'] else 'established'}")
            return "", here
        if mode.startswith("config-if"):
            port = mode.split()[-1]
            cfg = dev["ports"][port]
            if line in ("shutdown", "no shutdown"):
                cfg["shutdown"] = line == "shutdown"
                hw.log(dev, "info", f"Interface {port} {'administratively down' if cfg['shutdown'] else 'enabled'}")
                return "", here
            if words[:3] == ["switchport", "access", "vlan"] and len(words) == 4 and words[3].isdecimal() \
                    and 1 <= int(words[3]) <= 4094:
                cfg["vlan"] = int(words[3])
                return "", here
            if words[0] == "description" and len(argv) > 1:
                cfg["description"] = " ".join(argv[1:])[:60]
                return "", here
    return "% Invalid input detected (type help)", here


def _net_show(hall: dict, dev: dict, line: str) -> str | None:
    """The read-only inventory, neighbour and counter views of a switch or router."""
    name = dev["id"]
    neighbours = []  # (port, status, device, cable) for every switch port and own uplink with something on it
    for port in dev["ports"]:
        status, peer, cable = hw.port_state(hall, dev, port)
        if peer:
            neighbours.append((port, status, peer, cable["port"]))
    for c in dev["cables"]:
        if c["type"] != "power" and hw.find_device(hall, c["to"]):
            up = hw.link_up(hall, dev, c["id"])
            neighbours.append((c["port"], "connected" if up else "notconnect", hw.find_device(hall, c["to"]), c["to_port"]))
    if line == "show inventory":
        rows = [f'NAME: "Chassis", DESCR: "{dev["model"]}"\n  VID: {dev["vendor"]}  SN: SW-{name.upper()}']
        rows += [f'NAME: "{p["slot"]}", DESCR: "{p["label"]}"\n  VID: {dev["vendor"]}  SN: {p["serial"]}'
                 for p in dev["parts"] if p["present"]]
        return "\n".join(rows)
    if line in ("show interfaces transceiver", "show interface transceiver", "show int transceiver"):
        rows = ["Port    Temp(C)  Voltage(V)  Tx(dBm)  Rx(dBm)"]
        for p in (x for x in dev["parts"] if x["kind"] == "sfp" and x["present"]):
            port = p["slot"]
            status = hw.port_state(hall, dev, port)[0]
            rx = "-40.0" if p["health"] != "ok" else "-2.3" if status == "connected" else "-40.0"
            rows.append(f"{port:<7} {hw.inlet_c(hall) + 14:>5}.0  {3.29:>9}  {'-1.8':>7}  {rx:>7}")
        return "\n".join(rows) if len(rows) > 1 else "No optical transceivers installed"
    if line in ("show interfaces counters errors", "show interface counters errors", "show int counters errors"):
        rows = ["Port    FCS-Err  Symbol-Err  In-Discards  Link-Flaps"]
        for port in dev["ports"]:
            optic = hw.find_part(dev, f"sfp-{port}")
            broken = bool(optic and optic["present"] and optic["health"] != "ok")
            rows.append(f"{port:<7} {1423 if broken else 0:>7}  {877 if broken else 0:>10}  {0:>11}  {9 if broken else 0:>10}")
        return "\n".join(rows)
    if line in ("show mac address-table", "show mac-address-table"):
        rows = ["Vlan  Mac Address        Type     Ports"]
        rows += [f"{dev['ports'].get(port, {}).get('vlan', 1):>4}  {_mac(peer['id'], far)}  DYNAMIC  {port}"
                 for port, status, peer, far in neighbours if status == "connected"]
        return "\n".join(rows)
    if line in ("show lldp neighbors", "show lldp neighbor", "show cdp neighbors"):
        rows = ["Local Intf  Device ID      Port ID    Capability"]
        rows += [f"{port:<11} {peer['id']:<14} {far:<10} {'B,R' if peer['kind'] == 'router' else 'B' if peer['kind'] == 'switch' else 'S'}"
                 for port, status, peer, far in neighbours if status == "connected"]
        return "\n".join(rows)
    if line in ("show ip interface brief", "show ip int brief"):
        mgmt = "up" if hw.os_reachable(hall, dev) else "down"
        return f"Interface  IP-Address   Status  Protocol\nmgmt0      {dev['os_ip']:<12} {mgmt:<7} {mgmt}"
    if line == "show arp":
        return "\n".join(["Address        Hardware Addr      Interface"]
                         + [f"{peer['os_ip']:<14} {_mac(peer['id'], far)}  {port}"
                            for port, status, peer, far in neighbours if status == "connected"])
    if line in ("show spanning-tree", "show span"):
        rows = []
        for vlan in sorted({p["vlan"] for p in dev["ports"].values()}):
            members = [(port, status) for port, status, _, _ in neighbours
                       if dev["ports"].get(port, {}).get("vlan") == vlan and status == "connected"]
            if members:
                rows.append(f"VLAN{vlan:04d}  Spanning tree enabled protocol rstp")
                rows += [f"  {port:<7} {'Root' if name != 'spine-01' and port == 'uplink1' else 'Desg'} FWD  P2p"
                         for port, _ in members]
        return "\n".join(rows) or "No spanning tree instances"
    if line == "show clock":
        return "09:14:07.412 UTC Thu Dec 24 2026"
    if line in ("show processes cpu", "show proc cpu"):
        return "CPU utilization for five seconds: 7%/1%; one minute: 6%; five minutes: 6%"
    return None


# ── storage, backup and tape appliances ──────────────────────────────────────

def _appliance(hall: dict, dev: dict, argv: list[str]) -> tuple[str, str]:
    words = [w.lower() for w in argv]
    line = " ".join(words)
    here, kind = dev["id"], dev["kind"]
    if words[0] in ("exit", "quit", "logout"):
        return f"Connection to {dev['os_ip']} closed.", "workstation"
    if words[0] == "help":
        extra = {"storage": "show disks [detail] | pools | controllers | volumes | ports | hosts | capacity | performance |\n"
                            "     snapshots, volume create <name> <tb>, snapshot create <volume>",
                 "backup": "show disks | jobs | job <name> | history | capacity, job run <name>, job restore <name>",
                 "tape": "show drives | media | jobs | job <name> | history, job run <name>, job restore <name>,\n"
                         "     tape load <slot> <drive>, tape unload <drive>"}[kind]
        if kind != "storage":
            extra += ", job schedule <name> hourly|daily|weekly"
        return f"show system, show alerts, {extra}\nping <ip>, support-bundle, exit", here
    if line == "show system":
        return f"{dev['vendor']} {dev['model']}\nName: {dev['hostname']}  Management: {dev['os_ip']}", here
    if line == "show alerts":
        return "\n".join(e["message"] for e in dev["sel"] if e["severity"] != "info") or "No alerts", here
    if line in ("show disks", "show drives", "show controllers"):
        kinds = {"show disks": "drive", "show drives": "tapedrive", "show controllers": "controller"}[line]
        return "\n".join(f"{p['slot']:<14} {'ONLINE' if p['present'] and p['health'] == 'ok' else 'FAILED' if p['present'] else 'MISSING'}"
                         for p in dev["parts"] if p["kind"] == kinds) or "None", here
    if words[0] == "ping" and len(words) > 1:
        return _ping(hall, words[-1], dev), here
    if line == "support-bundle":
        hw.collect_diag(dev)
        return "Support bundle generated and attached to the service record.", here
    out = _appliance_show(hall, dev, words)
    if out is not None:
        return out, here
    if kind == "storage":
        missing = 24 - hw.good(dev, "drive")
        if line == "show pools":
            left = max(0, round(dev["rebuild_until"] - hw.now()))
            state = "FAILED" if missing > 2 else "DEGRADED" if missing else f"REBUILDING ({left}s left)" if left else "OPTIMAL"
            return f"pool0  RAID6 (22+2)  {state}", here
        if line == "show volumes":
            return "\n".join(f"{v['name']:<14} {v['size_tb']} TB" for v in dev["volumes"]) \
                + ("\nSnapshots: " + ", ".join(dev["snapshots"]) if dev["snapshots"] else ""), here
        if words[:2] == ["volume", "create"] and len(words) == 4 and words[2].replace("-", "").isalnum() and words[3].isdecimal():
            used = sum(v["size_tb"] for v in dev["volumes"])
            if any(v["name"] == words[2] for v in dev["volumes"]) or not 0 < int(words[3]) <= 168 - used:
                return f"Error: name in use or not enough capacity ({168 - used} TB free)", here
            dev["volumes"].append({"name": words[2], "size_tb": int(words[3])})
            return f"Volume {words[2]} created", here
        if words[:2] == ["snapshot", "create"] and len(words) == 3:
            if not any(v["name"] == words[2] for v in dev["volumes"]):
                return f"Error: no volume {words[2]}", here
            dev["snapshots"] = (dev["snapshots"] + [f"{words[2]}@{len(dev['snapshots']) + 1}"])[-12:]
            return f"Snapshot {dev['snapshots'][-1]} created", here
    else:
        if line == "show jobs":
            return "\n".join(f"{j['name']:<20} {j['source']:<20} last: {j['status']}  restores: {j['restores']}"
                             for j in dev["jobs"]), here
        if kind == "tape" and words[:1] == ["tape"]:
            return _tape(dev, words[1:]), here
        if words[:2] == ["job", "schedule"] and len(words) == 4:
            job = next((j for j in dev["jobs"] if j["name"] == words[2]), None)
            if not job or words[3] not in ("hourly", "daily", "weekly"):
                return "Usage: job schedule <name> hourly|daily|weekly", here
            job["schedule"] = words[3]
            return f"Job {job['name']} now runs {words[3]}", here
        if words[:1] == ["job"] and len(words) == 3 and words[1] in ("run", "restore"):
            job = next((j for j in dev["jobs"] if j["name"] == words[2]), None)
            if not job:
                return f"Error: no job {words[2]}", here
            if kind == "tape" and not hw.good(dev, "tapedrive"):
                return "Error: no tape drive available", here
            if kind == "tape" and not _loaded(dev):
                return "Error: no tape loaded: tape load <slot> <drive> (see show media)", here
            source = hw.find_device(hall, job["source"].split(":")[0])
            volume = job["source"].partition(":")[2]
            lost = bool(volume and not any(v["name"] == volume for v in source["volumes"]))
            if words[1] == "run" and lost:
                return f"Error: source volume {volume} does not exist, job not run (the last restore point is kept)", here
            if source and not hw.os_reachable(hall, source):
                job["status"] = "failed"
                _record(dev, job, words[1], "failed")
                return f"Error: source {source['id']} is unreachable, job failed", here
            if words[1] == "run":
                job["status"] = "success"
                _record(dev, job, "run", "success")
                return f"Job {job['name']} finished: success", here
            if job["status"] != "success":
                return "Error: no good restore point, run the job first", here
            job["restores"] += 1
            _record(dev, job, "restore", "success")
            if lost:
                source["volumes"].append({"name": volume, "size_tb": {"datasets": 40, "checkpoints": 20}.get(volume, 10)})
                hw.log(source, "info", f"Volume {volume} restored from {dev['id']}")
                return f"Volume {volume} restored to {source['id']} from {job['name']}: checksums verified", here
            return f"Restore test of {job['name']} completed and checksums verified", here
    return "Unknown command (type help)", here


def _loaded(dev: dict) -> dict:
    """Which cartridge sits in which drive, keeping only drives that still work."""
    tapes = dev.setdefault("tapes", {"0": 1})
    drives = [p for p in dev["parts"] if p["kind"] == "tapedrive"]
    return {n: slot for n, slot in tapes.items() if drives[int(n)]["present"] and drives[int(n)]["health"] == "ok"}


def _tape(dev: dict, words: list[str]) -> str:
    loaded = _loaded(dev)
    if words[:1] == ["load"] and len(words) == 3 and words[1].isdecimal() and words[2] in ("0", "1"):
        slot = int(words[1])
        if not 1 <= slot <= 8 or slot in dev["tapes"].values():
            return f"Error: slot {slot} is empty"
        drive = [p for p in dev["parts"] if p["kind"] == "tapedrive"][int(words[2])]
        if not (drive["present"] and drive["health"] == "ok") or words[2] in loaded:
            return f"Error: drive {words[2]} is not available"
        dev["tapes"][words[2]] = slot
        return f"Loading media from Storage Element {slot} into drive {words[2]}...done"
    if words[:1] == ["unload"] and len(words) == 2 and words[1] in loaded:
        slot = dev["tapes"].pop(words[1])
        return f"Unloading drive {words[1]} into Storage Element {slot}...done"
    return "Usage: tape load <slot 1-8> <drive 0|1> | tape unload <drive>"


def _record(dev: dict, job: dict, op: str, result: str) -> None:
    dev["history"] = [*dev.get("history", []), {"job": job["name"], "op": op, "result": result}][-20:]


def _appliance_show(hall: dict, dev: dict, words: list[str]) -> str | None:
    """Detail views of the storage, backup and tape appliances; None if not one of them."""
    line, kind = " ".join(words), dev["kind"]
    if kind == "storage":
        used = sum(v["size_tb"] for v in dev["volumes"])
        if line in ("show disks detail", "show drives detail"):
            rows = ["Slot      State    Size     Serial                  Wear"]
            rows += [f"{p['slot']:<9} {'ONLINE' if p['health'] == 'ok' else 'FAILED':<8} 7.68TB   {p['serial']:<23} 2%"
                     if p["present"] else f"{p['slot']:<9} MISSING" for p in dev["parts"] if p["kind"] == "drive"]
            return "\n".join(rows)
        if line == "show ports":
            return "\n".join(f"{c['port']:<7} 100GbE  {'UP' if hw.link_up(hall, dev, c['id']) else 'DOWN':<5} -> {c['to']} {c['to_port']}"
                             for c in dev["cables"] if c["type"] == "ethernet")
        if line == "show hosts":
            return "\n".join(["Host       Protocol   State"]
                             + [f"{d['id']:<10} NVMe/TCP   {'Connected' if hw.os_reachable(hall, d) else 'Disconnected'}"
                                for d in hall["devices"] if d["kind"] in _LINUX])
        if line == "show capacity":
            return (f"Usable: 168 TB\nProvisioned: {used} TB\nFree: {168 - used} TB\n"
                    f"Data reduction: 2.1:1\nSnapshots: {len(dev['snapshots'])}")
        if line in ("show performance", "show perf"):
            busy = sum(hw.os_reachable(hall, d) and not d["drained"] for d in hall["devices"] if d["kind"] == "gpu")
            return (f"Read IOPS: {busy * 41000}\nWrite IOPS: {busy * 9000}\n"
                    f"Read: {busy * 2.4:.1f} GB/s  Write: {busy * 0.6:.1f} GB/s\nLatency: 0.4 ms")
        if line == "show snapshots":
            return "\n".join(dev["snapshots"]) or "No snapshots"
        return None
    if words[:2] == ["show", "job"] and len(words) == 3:
        job = next((j for j in dev["jobs"] if j["name"] == words[2]), None)
        if not job:
            return f"Error: no job {words[2]}"
        schedule = job.get("schedule") or ("hourly" if "hourly" in job["name"] else "weekly" if "weekly" in job["name"] else "daily")
        return (f"Job:       {job['name']}\nSource:    {job['source']}\nSchedule:  {schedule}\n"
                f"Last run:  {job['status']}\nRestore tests passed: {job['restores']}")
    if line == "show history":
        return "\n".join(f"{h['job']:<20} {h['op']:<8} {h['result']}" for h in dev.get("history", [])) or "No history yet"
    if line == "show capacity" and kind == "backup":
        return f"Total: {16 * len([p for p in dev['parts'] if p['kind'] == 'drive'])} TB raw\nUsed: 62 TB\nDedup ratio: 11.4:1"
    if line == "show media" and kind == "tape":
        loaded = _loaded(dev)
        rows = [f"Storage Changer /dev/sg3: {len([p for p in dev['parts'] if p['kind'] == 'tapedrive'])} Drives, 24 Slots"]
        rows += [f"Data Transfer Element {i}:" + (f"Full (Storage Element {loaded[str(i)]} Loaded):VolumeTag=FL{loaded[str(i)]:04d}L9"
                                                  if str(i) in loaded else "Empty") for i in range(2)]
        rows += [f"      Storage Element {i}:{'Empty' if i in loaded.values() else f'Full :VolumeTag=FL{i:04d}L9'}" for i in range(1, 9)]
        return "\n".join(rows)
    return None

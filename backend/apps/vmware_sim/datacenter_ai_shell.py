"""Shells of the AI GPU hall: the workstation, Linux on the servers, the switch/router CLI, the storage and
backup CLIs, and the BMC (ipmitool). A small, deliberately limited command set over the hall model; the
session's ``host`` string carries where the learner is logged in (and the switch config mode)."""
from __future__ import annotations

import re
import shlex

from apps.vmware_sim import datacenter_ai_hall as hw

_NET = ("switch", "router")
_LINUX = ("gpu", "compute")


def run_line(hall: dict, host: str, line: str) -> tuple[str, str]:
    """Run one command line; returns (output, host the session is on afterwards)."""
    host = host or "workstation"
    name, _, mode = host.partition("(")
    dev = hw.find_device(hall, name)
    if dev and not hw.os_reachable(hall, dev):
        return f"client_loop: send disconnect: Broken pipe\nConnection to {dev['os_ip']} closed.", "workstation"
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
    elif dev["kind"] in _LINUX:
        out, new_host = _server(hall, dev, argv)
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
        if ip and ip in (d["os_ip"], d["hostname"], d["id"]):
            return d, "os"
        if d["bmc_ip"] and ip in (d["bmc_ip"], f"{d['id']}-bmc"):
            return d, "bmc"
    return None, ""


def _ping(hall: dict, target: str, source: dict | None = None) -> str:
    dev, which = _by_ip(hall, target)
    ip = target if not dev else (dev["bmc_ip"] if which == "bmc" else dev["os_ip"])
    if target in ("8.8.8.8", "1.1.1.1"):
        ok = hw.wan_up(hall) and (source is None or hw.os_reachable(hall, source))
    elif target == hw.WORKSTATION_IP:
        ok = hw.mgmt_ok(hall)
    else:
        ok = bool(dev and (hw.bmc_up(hall, dev) and hw.mgmt_ok(hall) if which == "bmc" else hw.os_reachable(hall, dev)))
    body = "".join(f"\n64 bytes from {ip}: icmp_seq={i} ttl=64 time=0.{2 + i}1 ms" for i in (1, 2, 3)) if ok else ""
    return (f"PING {target} ({ip}) 56(84) bytes of data.{body}\n--- {target} ping statistics ---\n"
            f"3 packets transmitted, {3 if ok else 0} received, {0 if ok else 100}% packet loss")


# ── workstation ──────────────────────────────────────────────────────────────

def _workstation(hall: dict, argv: list[str]) -> tuple[str, str]:
    cmd, args, here = argv[0], argv[1:], "workstation"
    if cmd == "help":
        return ("Workstation commands:\n"
                "  hosts                       list devices and addresses\n"
                "  ping <ip|name>\n"
                "  ssh [user@]<ip|name>        servers, switches, router, storage, backup\n"
                "  sinfo                       scheduler view of the compute nodes\n"
                "  scontrol update nodename=<n> state=drain|resume\n"
                "  tickets                     vendor cases\n"
                f"  ipmitool -I lanplus -H <bmc-ip> -U {hw.BMC_USER} -P '{hw.BMC_PASSWORD}' "
                "chassis status | chassis power on|off|cycle | sensor | sel list | sel clear | fru"), here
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
    if cmd == "scontrol":
        opts = dict(a.split("=", 1) for a in args if "=" in a)
        node = hw.find_device(hall, opts.get("nodename") or opts.get("NodeName") or "")
        state = (opts.get("state") or opts.get("State") or "").lower()
        if args[:1] != ["update"] or not node or node["kind"] not in _LINUX or state not in ("drain", "resume"):
            return "Usage: scontrol update nodename=<node> state=drain|resume [reason=<text>]", here
        if state == "resume" and not hw.os_up(hall, node):
            return f"slurm_update error: node {node['id']} is not responding", here
        node["drained"] = state == "drain"
        hw.log(node, "info", f"Scheduler: node {'drained' if node['drained'] else 'resumed'}")
        return "", here
    if cmd == "tickets":
        hw.advance(hall)
        return "\n".join(f"{t['id']:<14} {t['device']:<10} {t['slot']:<8} {t['status']}" for t in hall["tickets"]) or "No cases", here
    if cmd == "ssh" and args:
        target = args[-1].split("@")[-1]
        dev, which = _by_ip(hall, target)
        if not dev:
            return f"ssh: connect to host {target} port 22: Connection timed out", here
        if which == "bmc":
            return f"ssh: connect to host {target} port 22: Connection refused (use ipmitool for the BMC)", here
        if not hw.os_reachable(hall, dev):
            return f"ssh: connect to host {target} port 22: No route to host", here
        banner = (f"{dev['model']}\n{dev['hostname']}> connected. Type help." if dev["kind"] not in _LINUX
                  else f"Welcome to Ubuntu 22.04 LTS ({dev['hostname']})")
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
    return f"bash: {cmd}: command not found (type help)", here


def _ipmi(hall: dict, dev: dict, args: list[str]) -> str:
    joined = " ".join(args)
    if joined in ("chassis status", "power status", "chassis power status"):
        return (f"System Power         : {dev['power']}\nPower Overload       : false\n"
                f"Cooling/Fan Fault    : {str(hw.failed_fans(dev) > 0).lower()}")
    if args[:2] == ["chassis", "power"] or args[:1] == ["power"]:
        result = hw.set_power(hall, dev, args[-1])
        return (f"Chassis Power Control: {args[-1].title()}" if result["ok"]
                else f"Set Chassis Power failed: {result['error']}")
    if joined in ("sensor", "sdr", "sensor list", "sdr list"):
        inlet = hw.inlet_c(hall)
        rows = [("Inlet Temp", f"{inlet} degrees C", "nc" if inlet >= 30 else "ok")]
        on = dev["power"] == "on"
        for p in dev["parts"]:
            fine = p["present"] and p["health"] == "ok"
            if p["kind"] == "fan":
                rows.append((p["slot"], "9800 RPM" if fine and on else "0 RPM", "ok" if fine else "cr"))
            elif p["kind"] == "psu":
                rows.append((f"{p['slot']} Status", "present" if p["present"] else "absent",
                             "ok" if hw.psu_live(hall, dev, p) else "cr"))
            elif p["kind"] == "gpu" and on:
                temp = hw.gpu_temp(hall, dev)
                rows.append((f"{p['slot']} Temp", f"{temp} degrees C" if fine else "na",
                             "cr" if not fine or temp >= 85 else "ok"))
            elif p["kind"] in ("cpu", "dimm") and not fine:
                rows.append((f"{p['slot']} Status", "fault" if p["present"] else "absent", "cr"))
        return "\n".join(f"{n:<14}| {v:<16}| {s}" for n, v, s in rows)
    if joined == "sel list":
        return "\n".join(f"{e['id']:>4x} | {e['severity']:<8} | {e['message']}" for e in dev["sel"]) or "SEL has no entries"
    if joined == "sel clear":
        dev["sel"] = []
        return "Clearing SEL.  Please allow a few seconds to erase."
    if joined in ("fru", "fru print"):
        return "\n".join([f"Product Name      : {dev['model']}", f"Product Manufacturer : {dev['vendor']}"]
                         + [f"{p['slot']:<8} {p['label']:<36} {p['serial']}" for p in dev["parts"] if p["present"]])
    return "Supported: chassis status, chassis power on|off|cycle|reset, sensor, sel list, sel clear, fru"


# ── Linux server ─────────────────────────────────────────────────────────────

def _bus(i: int) -> str:
    return f"{(0x18 + i * 0x20) % 0xff:02x}:00.0"


def _gpus(dev: dict) -> list[tuple[int, dict]]:
    return [(i, p) for i, p in enumerate(x for x in dev["parts"] if x["kind"] == "gpu") if p["present"]]


def _smi(hall: dict, dev: dict, args: list[str]) -> str:
    gpus = _gpus(dev)
    bad = [f"Unable to determine the device handle for GPU0000:{_bus(i).upper()}: Unknown Error"
           for i, p in gpus if p["health"] != "ok"]
    fine = [(i, p) for i, p in gpus if p["health"] == "ok"]
    temp = hw.gpu_temp(hall, dev)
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
    rule = "+-----+----------------------------+---------+------+------------------+"
    head = [rule, "| GPU | Name                       | Bus-Id  | Temp | Power    Persist |", rule]
    rows = [f"| {n:>3} | {p['label'][:26]:<26} | {_bus(i)} | {temp:>3}C | {dev['power_limit']:>4}W     "
            f"{'On ' if dev['persistence'] else 'Off'}  |" for n, (i, p) in enumerate(fine)]
    note = ["WARNING: HW thermal slowdown active"] if temp >= 85 else []
    return "\n".join([*head, *rows, rule, *note, *bad])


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
        return f"Connection to {dev['os_ip']} closed by remote host.", "workstation"
    if cmd == "help":
        return ("hostname, hostnamectl set-hostname <name>, uptime, lspci, lscpu, free -h, lsblk, df -h,\n"
                "dmidecode -t memory, dmesg, sensors, ipmitool sensor|sel list, diagbundle,\n"
                "nvidia-smi / rocm-smi, dcgmi diag -r 1, ibstat, ip link, ip link set <if> up|down,\n"
                "ip addr, ip addr add <cidr> dev <if>, ip route, ethtool <if>, ping,\n"
                "systemctl status|start|stop|restart <service>, reboot, poweroff, exit  (| grep, wc -l, head, tail)"), here
    if cmd == "hostname":
        return dev["hostname"], here
    if cmd == "hostnamectl":
        if args[:1] == ["set-hostname"] and len(args) == 2 and args[1].replace("-", "").isalnum() and len(args[1]) <= 40:
            dev["hostname"] = args[1]
            return "", here
        return f"   Static hostname: {dev['hostname']}\n  Operating System: Ubuntu 22.04 LTS", here
    if cmd == "uptime":
        return f" up 12 days,  load average: {0.5 * len(_gpus(dev)) if is_gpu else 1.2:.2f}", here
    if cmd in ("diagbundle", "nvidia-bug-report.sh", "sosreport"):
        hw.collect_diag(dev)
        return f"Support bundle written to /var/tmp/{dev['id']}-bundle.tar.gz and attached to the service record.", here
    if cmd in ("nvidia-smi", "rocm-smi"):
        if not is_gpu or (cmd == "nvidia-smi") != (dev["gpu_vendor"] == "nvidia"):
            return f"bash: {cmd}: command not found", here
        if cmd == "nvidia-smi":
            return _smi(hall, dev, args), here
        temp = hw.gpu_temp(hall, dev)
        rows = [f"{i:<4} {temp}.0c   {dev['power_limit']}.0W   {p['label']}" for i, p in _gpus(dev) if p["health"] == "ok"]
        errors = [f"ERROR: GPU[{i}] : unable to query device" for i, p in _gpus(dev) if p["health"] != "ok"]
        return "\n".join(["GPU  Temp    Power    Card series", *rows, *errors]), here
    if cmd == "dcgmi" and is_gpu and args[:1] == ["diag"]:
        if dev["gpu_vendor"] != "nvidia":
            return "bash: dcgmi: command not found", here
        if not dev["services"]["dcgm"]:
            return "Error: unable to connect to the DCGM host engine (is the dcgm service running?)", here
        rows = [f"GPU {i}: {'PASS' if p['health'] == 'ok' else 'FAIL - device not responding'}" for i, p in _gpus(dev)]
        rows += [f"GPU {i}: MISSING" for i in range(8) if i not in {n for n, _ in _gpus(dev)}]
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
        current = extra.get(args[4], [])
        extra[args[4]] = [*current, args[2]][-4:] if args[1] == "add" else [a for a in current if a != args[2]]
        return "", here
    if cmd == "ip" and args[:1] in (["route"], ["r"]):
        return f"default via 10.40.0.1 dev eno1\n10.40.0.0/24 dev eno1 proto kernel scope link src {dev['os_ip']}", here
    if cmd == "ip" and args[:1] and args[0] in ("link", "a", "addr", "address", "-br", "l"):
        rows = []
        show_addr = "link" not in args and args[0] != "l"
        for i, n in enumerate(_ifaces(dev)):
            state = "UP" if hw.link_up(hall, dev, n) else "DOWN"
            base = [f"{dev['os_ip']}/24" if n == "eno1" else f"10.50.{i}.{dev['os_ip'].rsplit('.', 1)[1]}/24"]
            addr = " ".join(base + extra.get(n, [])) if show_addr else ""
            rows.append(f"{n:<8} {state:<6} {addr}".rstrip())
        return "\n".join(rows), here
    if cmd == "ethtool" and args:
        if args[-1] not in _ifaces(dev):
            return "Cannot get device settings: No such device", here
        return f"Settings for {args[-1]}:\n\tLink detected: {'yes' if hw.link_up(hall, dev, args[-1]) else 'no'}", here
    if cmd == "systemctl" and len(args) >= 2:
        op, unit = args[0], args[1].removesuffix(".service")
        if unit not in dev["services"]:
            return f"Unit {unit}.service could not be found. (known: {', '.join(dev['services'])})", here
        if op in ("start", "restart", "stop"):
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


# ── switch / router CLI ──────────────────────────────────────────────────────

def _network(hall: dict, dev: dict, mode: str, argv: list[str]) -> tuple[str, str]:
    words = [w.lower() for w in argv]
    line = " ".join(words)
    name = dev["id"]
    here = f"{name}({mode})" if mode else name
    router = dev["kind"] == "router"
    if words[0] in ("exit", "quit"):
        if mode.startswith("config-if"):
            return "", f"{name}(config)"
        if mode:
            return "", name
        return f"Connection to {dev['os_ip']} closed.", "workstation"
    if line == "end":
        return "", name
    if words[0] in ("help", "?"):
        return ("show version | interfaces status | running-config | environment | logging | vlan | tech-support"
                + (" | ip route" if router else "") + "\nconfigure terminal, interface swpN, shutdown, no shutdown,\n"
                "switchport access vlan <id>, description <text>"
                + (", ip route <prefix> <next-hop>, no ip route <prefix>" if router else "")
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


# ── storage, backup and tape appliances ──────────────────────────────────────

def _appliance(hall: dict, dev: dict, argv: list[str]) -> tuple[str, str]:
    words = [w.lower() for w in argv]
    line = " ".join(words)
    here, kind = dev["id"], dev["kind"]
    if words[0] in ("exit", "quit", "logout"):
        return f"Connection to {dev['os_ip']} closed.", "workstation"
    if words[0] == "help":
        extra = {"storage": "show disks | pools | controllers | volumes, volume create <name> <tb>, snapshot create <volume>",
                 "backup": "show disks | jobs, job run <name>, job restore <name>",
                 "tape": "show drives | jobs, job run <name>, job restore <name>"}[kind]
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
        if words[:1] == ["job"] and len(words) == 3 and words[1] in ("run", "restore"):
            job = next((j for j in dev["jobs"] if j["name"] == words[2]), None)
            if not job:
                return f"Error: no job {words[2]}", here
            if kind == "tape" and not hw.good(dev, "tapedrive"):
                return "Error: no tape drive available", here
            source = hw.find_device(hall, job["source"].split(":")[0])
            if source and not hw.os_reachable(hall, source):
                job["status"] = "failed"
                return f"Error: source {source['id']} is unreachable, job failed", here
            if words[1] == "run":
                job["status"] = "success"
                return f"Job {job['name']} finished: success", here
            if job["status"] != "success":
                return "Error: no good restore point, run the job first", here
            job["restores"] += 1
            return f"Restore test of {job['name']} completed and checksums verified", here
    return "Unknown command (type help)", here

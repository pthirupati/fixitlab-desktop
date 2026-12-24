"""AI GPU hall of the data-centre twin: GPU servers with replaceable parts, their power/network/InfiniBand
cabling, the room plant that feeds them, a BMC per server and a workstation shell (ping / ssh / ipmitool).

It lives under ``state["ai_hall_model"]`` of the normal datacenter session (clients get its view as ``ai_hall``) and never touches the rest of the floor, so
graded labs are unaffected. Everything is a training model: nothing here talks to real hardware or a real network.
"""
from __future__ import annotations

import shlex

WORKSTATION_IP = "10.40.0.5"
BMC_USER, BMC_PASSWORD = "admin", "admin@bmc"
MAX_LINE = 400
HOT_SWAP = ("drive", "psu", "fan")

_SPECS = (
    # id, vendor, model, rack, u, gpu vendor, gpu model, gpu watts, cpu model, PSUs needed (of 6), host number
    ("dgx-01", "NVIDIA", "DGX H100-class 8-GPU system", "A01", 30, "nvidia", "NVIDIA H100 80GB HBM3", 700,
     "Intel Xeon Platinum 8480C", 4, 11),
    ("xe-01", "Dell", "PowerEdge XE9680-class (HGX H100 8-GPU)", "A01", 14, "nvidia", "NVIDIA H100 80GB HBM3", 700,
     "Intel Xeon Platinum 8470", 3, 12),
    ("amd-01", "AMD", "Instinct MI300X 8-GPU server", "A02", 22, "amd", "AMD Instinct MI300X 192GB", 750,
     "AMD EPYC 9654", 3, 13),
)
_DIMM_SLOTS = [f"{c}{n}" for c in "ABCDEFGH" for n in (1, 2)]
_NICS = ("ib0", "ib1", "ib2", "ib3", "eno1")


def _part(sid: str, kind: str, index: int, slot: str, label: str) -> dict:
    serial = f"{kind[:2].upper()}{sid.replace('-', '').upper()}{index:02d}"
    return {"id": f"{kind}{index}" if kind not in ("dimm", "nic") else f"{kind}-{slot}", "kind": kind,
            "slot": slot, "label": label, "present": True, "health": "ok", "serial": serial}


def _new_server(spec: tuple) -> dict:
    sid, vendor, model, rack, u, gpu_vendor, gpu_model, gpu_w, cpu, need, host = spec
    parts = [_part(sid, "gpu", i, f"GPU{i}", gpu_model) for i in range(8)]
    parts += [_part(sid, "cpu", i, f"CPU{i}", cpu) for i in range(2)]
    parts += [_part(sid, "dimm", i, s, "64GB DDR5-4800 RDIMM") for i, s in enumerate(_DIMM_SLOTS)]
    parts += [_part(sid, "drive", i, f"Bay {i}", "3.84TB NVMe U.2") for i in range(8)]
    parts += [_part(sid, "nic", i, n, "ConnectX-7 400Gb/s InfiniBand" if n.startswith("ib")
                    else "25GbE management/data adapter") for i, n in enumerate(_NICS)]
    parts += [_part(sid, "psu", i, f"PSU{i}", "3300W PSU") for i in range(6)]
    parts += [_part(sid, "fan", i, f"FAN{i}", "80mm dual-rotor fan module") for i in range(10)]
    cables = [{"id": f"psu{i}", "type": "power", "port": f"PSU{i}", "to": f"PDU-{rack}-{'AB'[i % 2]}",
               "connected": True} for i in range(6)]
    cables += [{"id": n, "type": "infiniband", "port": n, "to": "IB leaf switch", "connected": True}
               for n in _NICS[:4]]
    cables += [{"id": "eno1", "type": "ethernet", "port": "eno1", "to": "management switch", "connected": True},
               {"id": "bmc", "type": "bmc", "port": "BMC", "to": "out-of-band switch", "connected": True}]
    return {"id": sid, "vendor": vendor, "model": model, "rack": rack, "u": u, "gpu_vendor": gpu_vendor,
            "gpu_model": gpu_model, "gpu_watts": gpu_w, "cpu_model": cpu, "psu_needed": need,
            "hostname": sid, "os_ip": f"10.40.0.{host}", "bmc_ip": f"10.40.1.{host}", "power": "on",
            "lid_open": False, "parts": parts, "cables": cables, "if_down": [], "power_limit": gpu_w,
            "persistence": False, "sel": [], "seq": 0}


def new_hall() -> dict:
    hall = {
        "servers": [_new_server(s) for s in _SPECS],
        "pdus": [{"id": f"PDU-{r}-{f}", "rack": r, "feed": f, "on": True} for r in ("A01", "A02") for f in "AB"],
        "ups": [{"id": f"UPS-{f}", "feed": f, "online": True} for f in "AB"],
        "cracs": [{"id": f"CRAC-{i}", "running": True} for i in (1, 2)],
        "replaced": 0,
    }
    # The shift starts with three faults to find and fix.
    dgx, xe, amd = hall["servers"]
    _find_part(dgx, "gpu3")["health"] = "failed"
    _log(dgx, "critical", "GPU3: fallen off the bus (Xid 79)")
    _find_part(xe, "psu2")["health"] = "failed"
    _log(xe, "warning", "PSU2: failure detected, redundancy degraded")
    _cable(amd, "ib1")["connected"] = False
    _log(amd, "warning", "ib1: InfiniBand link down")
    return hall


# ── derived state ────────────────────────────────────────────────────────────

def _find_server(hall: dict, sid: str) -> dict | None:
    return next((s for s in hall["servers"] if s["id"] == sid), None)


def _find_part(srv: dict, pid: str) -> dict | None:
    return next((p for p in srv["parts"] if p["id"] == pid), None)


def _cable(srv: dict, cid: str) -> dict | None:
    return next((c for c in srv["cables"] if c["id"] == cid), None)


def _present(srv: dict, kind: str) -> list[dict]:
    return [p for p in srv["parts"] if p["kind"] == kind and p["present"]]


def _log(srv: dict, severity: str, message: str) -> None:
    srv["seq"] += 1
    srv["sel"] = (srv["sel"] + [{"id": srv["seq"], "severity": severity, "message": message}])[-40:]


def _pdu_live(hall: dict, pdu_id: str) -> bool:
    pdu = next(p for p in hall["pdus"] if p["id"] == pdu_id)
    return pdu["on"] and next(u for u in hall["ups"] if u["feed"] == pdu["feed"])["online"]


def live_psus(hall: dict, srv: dict) -> int:
    n = 0
    for p in srv["parts"]:
        if p["kind"] != "psu" or not p["present"] or p["health"] != "ok":
            continue
        cord = _cable(srv, p["id"])
        n += bool(cord["connected"] and _pdu_live(hall, cord["to"]))
    return n


def inlet_c(hall: dict) -> int:
    return {2: 22, 1: 31, 0: 48}[sum(c["running"] for c in hall["cracs"])]


def _missing_fans(srv: dict) -> int:
    return 10 - sum(p["health"] == "ok" for p in _present(srv, "fan"))


def gpu_temp(hall: dict, srv: dict) -> int:
    load = round(38 * (0.4 + 0.6 * srv["power_limit"] / srv["gpu_watts"]))
    return inlet_c(hall) + load + 8 * _missing_fans(srv)


def boot_problem(srv: dict) -> str:
    """Why a powered server cannot reach its OS, or "" if it can."""
    cpu0 = _find_part(srv, "cpu0")
    if not (cpu0["present"] and cpu0["health"] == "ok"):
        return "no working CPU in socket 0"
    a1 = _find_part(srv, "dimm-A1")
    if not (a1["present"] and a1["health"] == "ok"):
        return "no working memory in slot A1"
    if not any(p["present"] and p["health"] == "ok" for p in srv["parts"] if p["id"] in ("drive0", "drive1")):
        return "no boot drive in bay 0 or 1"
    if _missing_fans(srv) >= 5:
        return "too few working fans"
    return ""


def standby(hall: dict, srv: dict) -> bool:
    return live_psus(hall, srv) >= 1


def os_up(hall: dict, srv: dict) -> bool:
    return srv["power"] == "on" and live_psus(hall, srv) >= srv["psu_needed"] and not boot_problem(srv)


def link_up(hall: dict, srv: dict, nic: str) -> bool:
    part = _find_part(srv, f"nic-{nic}")
    return bool(os_up(hall, srv) and part["present"] and part["health"] == "ok"
                and _cable(srv, nic)["connected"] and nic not in srv["if_down"])


def bmc_up(hall: dict, srv: dict) -> bool:
    return standby(hall, srv) and _cable(srv, "bmc")["connected"]


def _settle(hall: dict) -> None:
    """A server that no longer has enough live PSUs loses power and stays off until powered on again."""
    for srv in hall["servers"]:
        if srv["power"] == "on" and live_psus(hall, srv) < srv["psu_needed"]:
            srv["power"] = "off"
            _log(srv, "critical", f"Power lost: {live_psus(hall, srv)} of {srv['psu_needed']} required PSUs live")


def issues(hall: dict) -> list[dict]:
    """Everything that still needs a technician. An empty list means the hall is healthy."""
    out = []

    def add(server: str, text: str) -> None:
        out.append({"server": server, "text": text})

    for c in hall["cracs"]:
        if not c["running"]:
            add("", f"{c['id']} is stopped")
    for u in hall["ups"]:
        if not u["online"]:
            add("", f"{u['id']} is offline")
    for p in hall["pdus"]:
        if not p["on"]:
            add("", f"{p['id']} is switched off")
    for srv in hall["servers"]:
        sid = srv["id"]
        for p in srv["parts"]:
            if not p["present"]:
                add(sid, f"{p['slot']} is empty")
            elif p["health"] != "ok":
                add(sid, f"{p['slot']} has failed")
        for c in srv["cables"]:
            if not c["connected"]:
                add(sid, f"{c['port']} {c['type']} cable is unplugged")
        for nic in srv["if_down"]:
            add(sid, f"{nic} is administratively down")
        if srv["power"] != "on":
            add(sid, "server is powered off")
        elif boot_problem(srv):
            add(sid, f"POST failed: {boot_problem(srv)}")
    return out


def view(hall: dict) -> dict:
    servers = []
    for srv in hall["servers"]:
        up = os_up(hall, srv)
        status = ("up" if up else "no-power" if not standby(hall, srv)
                  else "off" if srv["power"] != "on" else "post-failed")
        watts = 90 if standby(hall, srv) else 0
        if srv["power"] == "on":
            watts = 1500 + srv["power_limit"] * sum(p["health"] == "ok" for p in _present(srv, "gpu"))
        servers.append({
            **{k: srv[k] for k in ("id", "vendor", "model", "rack", "u", "gpu_vendor", "hostname", "os_ip", "bmc_ip",
                                   "power", "lid_open", "parts", "cables", "sel", "psu_needed")},
            "status": status, "standby": standby(hall, srv), "bmc_reachable": bmc_up(hall, srv),
            "gpu_temp": gpu_temp(hall, srv) if up else None, "watts": watts,
            "throttling": up and gpu_temp(hall, srv) >= 85,
            "links": {n: link_up(hall, srv, n) for n in _NICS},
        })
    return {"servers": servers, "pdus": hall["pdus"], "ups": hall["ups"], "cracs": hall["cracs"],
            "inlet_c": inlet_c(hall), "issues": issues(hall), "replaced": hall["replaced"],
            "workstation_ip": WORKSTATION_IP, "bmc_user": BMC_USER, "bmc_password": BMC_PASSWORD}


# ── actions ──────────────────────────────────────────────────────────────────

def _err(message: str) -> dict:
    return {"ok": False, "error": message}


def _done(message: str, **extra) -> dict:
    return {"ok": True, "message": message, **extra}


def set_power(hall: dict, srv: dict, op: str) -> dict:
    if op not in ("on", "off", "cycle", "reset"):
        return _err(f"Unknown power operation: {op}")
    if not standby(hall, srv):
        return _err(f"{srv['id']} has no power at all: check PSU cords, PDUs and UPS")
    if op == "off":
        srv["power"] = "off"
    else:
        if live_psus(hall, srv) < srv["psu_needed"]:
            return _err(f"{srv['id']} needs {srv['psu_needed']} live PSUs to power on, has {live_psus(hall, srv)}")
        if srv["lid_open"]:
            return _err("Close the chassis lid before powering on (airflow interlock)")
        srv["power"] = "on"
        srv["if_down"] = []  # "ip link set ... down" does not survive a boot
    _log(srv, "info", f"Chassis power {op}")
    if op != "off" and boot_problem(srv):
        _log(srv, "critical", f"POST failed: {boot_problem(srv)}")
    return _done(f"{srv['id']}: power {op}")


def _part_action(hall: dict, srv: dict, pid: str, op: str) -> dict:
    part = _find_part(srv, pid)
    if not part:
        return _err(f"No part {pid} in {srv['id']}")
    if op not in ("remove", "install"):
        return _err(f"Unknown part operation: {op}")
    if op == "remove" and not part["present"]:
        return _err(f"{part['slot']} is already empty")
    if op == "install" and part["present"]:
        return _err(f"{part['slot']} is already populated: remove the old part first")
    if part["kind"] not in HOT_SWAP:
        if srv["power"] == "on":
            return _err(f"{part['slot']} is not hot-swappable: power {srv['id']} off first")
        if standby(hall, srv):
            return _err(f"{srv['id']} still has standby power: unplug all power cords first")
        if not srv["lid_open"]:
            return _err("Open the chassis lid first")
    if op == "remove":
        if part["kind"] == "psu" and _cable(srv, pid)["connected"]:
            return _err(f"Unplug the power cord from {part['slot']} first")
        if part["kind"] == "nic" and _cable(srv, part["slot"])["connected"]:
            return _err(f"Unplug the cable from {part['slot']} first")
        part["present"] = False
        _log(srv, "warning", f"{part['slot']} removed")
    else:
        hall["replaced"] += 1
        part.update(present=True, health="ok", serial=f"RMA{hall['replaced']:05d}")
        _log(srv, "info", f"{part['slot']} installed, serial {part['serial']}")
    _settle(hall)
    return _done(f"{srv['id']}: {part['slot']} {'removed' if op == 'remove' else 'installed'}")


def apply(hall: dict, action: str, payload: dict) -> dict:
    srv = _find_server(hall, str(payload.get("server") or ""))
    if action in ("aihall_power", "aihall_part", "aihall_cable", "aihall_lid") and not srv:
        return _err("Unknown server")
    if action == "aihall_power":
        return set_power(hall, srv, str(payload.get("op") or ""))
    if action == "aihall_part":
        return _part_action(hall, srv, str(payload.get("part") or ""), str(payload.get("op") or ""))
    if action == "aihall_cable":
        cable = _cable(srv, str(payload.get("cable") or ""))
        if not cable:
            return _err("Unknown cable")
        want = bool(payload.get("connected"))
        if want and cable["type"] == "power" and not _find_part(srv, cable["id"])["present"]:
            return _err(f"Install {cable['port']} before plugging its cord")
        if want and cable["type"] in ("infiniband", "ethernet") and not _find_part(srv, f"nic-{cable['id']}")["present"]:
            return _err(f"Install the {cable['port']} adapter before plugging its cable")
        cable["connected"] = want
        _log(srv, "info" if want else "warning", f"{cable['port']} cable {'connected' if want else 'unplugged'}")
        _settle(hall)
        return _done(f"{srv['id']}: {cable['port']} cable {'connected' if want else 'unplugged'}")
    if action == "aihall_lid":
        srv["lid_open"] = bool(payload.get("open"))
        return _done(f"{srv['id']}: chassis lid {'opened' if srv['lid_open'] else 'closed'}")
    if action == "aihall_plant":
        unit_id, on = str(payload.get("unit") or ""), bool(payload.get("on"))
        for group, key in (("pdus", "on"), ("ups", "online"), ("cracs", "running")):
            unit = next((u for u in hall[group] if u["id"] == unit_id), None)
            if unit:
                unit[key] = on
                if group == "cracs" and not on:
                    for s in hall["servers"]:
                        if s["power"] == "on":
                            _log(s, "warning", f"Inlet temperature {inlet_c(hall)}C after {unit_id} stopped")
                _settle(hall)
                return _done(f"{unit_id} {'on' if on else 'off'}")
        return _err("Unknown plant unit")
    if action == "aihall_exec":
        line = str(payload.get("line") or "")
        if len(line) > MAX_LINE:
            return _err("Command too long")
        out, host = run_line(hall, str(payload.get("host") or ""), line)
        _settle(hall)
        return _done("", output=out, host=host)
    return _err(f"Unknown action: {action}")


# ── workstation / server shell ───────────────────────────────────────────────

def _by_ip(hall: dict, ip: str) -> tuple[dict | None, str]:
    """(server, "os" | "bmc") owning an address; hostnames are accepted for the OS address."""
    for s in hall["servers"]:
        if ip in (s["os_ip"], s["hostname"], s["id"]):
            return s, "os"
        if ip in (s["bmc_ip"], f"{s['id']}-bmc"):
            return s, "bmc"
    return None, ""


def _reachable(hall: dict, srv: dict, which: str) -> bool:
    return bmc_up(hall, srv) if which == "bmc" else link_up(hall, srv, "eno1")


def run_line(hall: dict, host: str, line: str) -> tuple[str, str]:
    srv = _find_server(hall, host)
    if srv and not link_up(hall, srv, "eno1"):
        return f"client_loop: send disconnect: Broken pipe\nConnection to {srv['os_ip']} closed.", "workstation"
    stages = line.split("|")
    try:
        argv = shlex.split(stages[0])
    except ValueError as exc:
        return f"bash: {exc}", host or "workstation"
    if argv and argv[0] == "sudo":
        argv = argv[1:]
    if not argv:
        return "", host or "workstation"
    out, new_host = (_server_cmd(hall, srv, argv) if srv else _workstation_cmd(hall, argv))
    for stage in stages[1:]:
        out = _filter(out, stage.split())
    return out, new_host


def _filter(text: str, words: list[str]) -> str:
    rows = text.splitlines()
    if words[:1] == ["grep"]:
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


def _ping(hall: dict, target: str, source_up: bool = True) -> str:
    srv, which = _by_ip(hall, target)
    ip = target if target == WORKSTATION_IP or not srv else (srv["bmc_ip"] if which == "bmc" else srv["os_ip"])
    ok = source_up and (target == WORKSTATION_IP or bool(srv and _reachable(hall, srv, which)))
    head = f"PING {target} ({ip}) 56(84) bytes of data."
    body = "".join(f"\n64 bytes from {ip}: icmp_seq={i} ttl=64 time=0.{2 + i}1 ms" for i in (1, 2, 3)) if ok else ""
    return f"{head}{body}\n--- {target} ping statistics ---\n3 packets transmitted, {3 if ok else 0} received, " \
           f"{0 if ok else 100}% packet loss"


def _workstation_cmd(hall: dict, argv: list[str]) -> tuple[str, str]:
    cmd, args, here = argv[0], argv[1:], "workstation"
    if cmd == "help":
        return ("Workstation commands:\n  hosts                      list servers and their addresses\n"
                "  ping <ip|name>\n  ssh [user@]<ip|name>       log in to a server OS\n"
                f"  ipmitool -I lanplus -H <bmc-ip> -U {BMC_USER} -P '{BMC_PASSWORD}' "
                "chassis status | chassis power on|off|cycle | sensor | sel list | sel clear | fru"), here
    if cmd in ("hosts", "cat") and (cmd == "hosts" or args == ["/etc/hosts"]):
        return "\n".join(f"{s['os_ip']:<12} {s['id']:<8} # BMC {s['bmc_ip']}  {s['model']}"
                         for s in hall["servers"]), here
    if cmd == "ping" and args:
        return _ping(hall, args[-1]), here
    if cmd == "ssh" and args:
        target = args[-1].split("@")[-1]
        srv, which = _by_ip(hall, target)
        if not srv:
            return f"ssh: connect to host {target} port 22: Connection timed out", here
        if which == "bmc":
            return f"ssh: connect to host {target} port 22: Connection refused (use ipmitool for the BMC)", here
        if not link_up(hall, srv, "eno1"):
            return f"ssh: connect to host {target} port 22: No route to host", here
        return f"Welcome to Ubuntu 22.04 LTS ({srv['hostname']})", srv["id"]
    if cmd == "ipmitool":
        opts, rest, i = {}, [], 0
        while i < len(args):
            if args[i] in ("-I", "-H", "-U", "-P") and i + 1 < len(args):
                opts[args[i]] = args[i + 1]
                i += 2
            else:
                rest.append(args[i])
                i += 1
        srv, which = _by_ip(hall, opts.get("-H", ""))
        if not srv or which != "bmc" or not bmc_up(hall, srv):
            return "Error: Unable to establish IPMI v2 / RMCP+ session", here
        if opts.get("-U") != BMC_USER or opts.get("-P") != BMC_PASSWORD:
            return "Error: Unable to establish IPMI v2 / RMCP+ session (bad user name or password)", here
        return _ipmi(hall, srv, rest), here
    return f"bash: {cmd}: command not found (type help)", here


def _ipmi(hall: dict, srv: dict, args: list[str]) -> str:
    joined = " ".join(args)
    if joined in ("chassis status", "power status", "chassis power status"):
        return f"System Power         : {srv['power']}\nPower Overload       : false\n" \
               f"Cooling/Fan Fault    : {str(_missing_fans(srv) > 0).lower()}"
    if args[:2] == ["chassis", "power"] or args[:1] == ["power"]:
        result = set_power(hall, srv, args[-1])
        return f"Chassis Power Control: {args[-1].title()}" if result["ok"] else f"Set Chassis Power failed: {result['error']}"
    if joined in ("sensor", "sdr", "sensor list", "sdr list"):
        rows = [("Inlet Temp", f"{inlet_c(hall)} degrees C", "nc" if inlet_c(hall) >= 30 else "ok")]
        for p in srv["parts"]:
            if p["kind"] == "fan":
                good = p["present"] and p["health"] == "ok"
                rows.append((p["slot"], "9800 RPM" if good and srv["power"] == "on" else "0 RPM",
                             "ok" if good else "cr"))
            elif p["kind"] == "psu":
                cord = _cable(srv, p["id"])
                live = p["present"] and p["health"] == "ok" and cord["connected"] and _pdu_live(hall, cord["to"])
                rows.append((f"{p['slot']} Status", "present" if p["present"] else "absent", "ok" if live else "cr"))
            elif p["kind"] == "gpu" and p["present"] and p["health"] == "ok" and srv["power"] == "on":
                t = gpu_temp(hall, srv)
                rows.append((f"{p['slot']} Temp", f"{t} degrees C", "cr" if t >= 85 else "ok"))
        return "\n".join(f"{n:<14}| {v:<16}| {s}" for n, v, s in rows)
    if joined == "sel list":
        return "\n".join(f"{e['id']:>4x} | {e['severity']:<8} | {e['message']}" for e in srv["sel"]) or "SEL has no entries"
    if joined == "sel clear":
        srv["sel"] = []
        return "Clearing SEL.  Please allow a few seconds to erase."
    if joined in ("fru", "fru print"):
        return "\n".join([f"Product Name      : {srv['model']}", f"Product Manufacturer : {srv['vendor']}"]
                         + [f"{p['slot']:<8} {p['label']:<36} {p['serial']}" for p in srv["parts"] if p["present"]])
    return "Supported: chassis status, chassis power on|off|cycle|reset, sensor, sel list, sel clear, fru"


def _bus(i: int) -> str:
    return f"{(0x18 + i * 0x20) % 0xff:02x}:00.0"


def _visible_gpus(srv: dict) -> list[tuple[int, dict]]:
    return [(i, p) for i, p in enumerate(x for x in srv["parts"] if x["kind"] == "gpu") if p["present"]]


def _smi(hall: dict, srv: dict, args: list[str]) -> str:
    gpus = _visible_gpus(srv)
    bad = [f"Unable to determine the device handle for GPU0000:{_bus(i).upper()}: Unknown Error"
           for i, p in gpus if p["health"] != "ok"]
    good = [(i, p) for i, p in gpus if p["health"] == "ok"]
    temp = gpu_temp(hall, srv)
    if "-L" in args:
        return "\n".join([f"GPU {n}: {p['label']} (UUID: GPU-{p['serial']})" for n, (_, p) in enumerate(good)] + bad)
    if "-pm" in args:
        srv["persistence"] = args[-1] == "1"
        return f"{'Enabled' if srv['persistence'] else 'Disabled'} persistence mode for all GPUs."
    if "-pl" in args:
        if not args[-1].isdecimal() or not 200 <= int(args[-1]) <= srv["gpu_watts"]:
            return f"Provided power limit is not a valid power limit (200-{srv['gpu_watts']} W)."
        srv["power_limit"] = int(args[-1])
        return f"Power limit for all GPUs was set to {args[-1]}.00 W."
    head = "+-----+----------------------------+---------+------+------------------+\n" \
           "| GPU | Name                       | Bus-Id  | Temp | Power    Persist |\n" \
           "+-----+----------------------------+---------+------+------------------+"
    rows = [f"| {n:>3} | {p['label'][:26]:<26} | {_bus(i)} | {temp:>3}C | {srv['power_limit']:>4}W     "
            f"{'On ' if srv['persistence'] else 'Off'}  |" for n, (i, p) in enumerate(good)]
    note = ["WARNING: HW thermal slowdown active"] if temp >= 85 else []
    return "\n".join([head, *rows, head.splitlines()[0], *note, *bad])


def _server_cmd(hall: dict, srv: dict, argv: list[str]) -> tuple[str, str]:
    cmd, args, here = argv[0], argv[1:], srv["id"]
    if cmd in ("exit", "logout"):
        return f"Connection to {srv['os_ip']} closed.", "workstation"
    if cmd in ("reboot", "poweroff") or (cmd == "shutdown" and args):
        if cmd == "poweroff" or (cmd == "shutdown" and "-h" in args):
            set_power(hall, srv, "off")
        else:
            _log(srv, "info", "OS requested a reboot")
            srv["if_down"] = []
        return f"Connection to {srv['os_ip']} closed by remote host.", "workstation"
    if cmd == "help":
        return ("hostname, hostnamectl set-hostname <name>, uptime, lspci, lscpu, free -h, lsblk, dmidecode -t memory,\n"
                "nvidia-smi / rocm-smi, ibstat, ip link, ip link set <if> up|down, ip addr, ethtool <if>, ping,\n"
                "sensors, ipmitool sensor|sel list, dmesg, reboot, poweroff, exit  (| grep, wc -l, head, tail)"), here
    if cmd == "hostname":
        return srv["hostname"], here
    if cmd == "hostnamectl":
        if args[:1] == ["set-hostname"] and len(args) == 2 and args[1].replace("-", "").isalnum() and len(args[1]) <= 40:
            srv["hostname"] = args[1]
            return "", here
        return f"   Static hostname: {srv['hostname']}\n  Operating System: Ubuntu 22.04 LTS", here
    if cmd == "uptime":
        return f" up 12 days,  load average: {0.5 * len(_visible_gpus(srv)):.2f}", here
    if cmd in ("nvidia-smi", "rocm-smi"):
        if (cmd == "nvidia-smi") != (srv["gpu_vendor"] == "nvidia"):
            return f"bash: {cmd}: command not found", here
        if cmd == "nvidia-smi":
            return _smi(hall, srv, args), here
        temp = gpu_temp(hall, srv)
        rows = [f"{i:<4} {temp}.0c   {srv['power_limit']}.0W   {p['label']}" for i, p in _visible_gpus(srv)
                if p["health"] == "ok"]
        return "\n".join(["GPU  Temp    Power    Card series", *rows]
                         + [f"ERROR: GPU[{i}] : unable to query device" for i, p in _visible_gpus(srv) if p["health"] != "ok"]), here
    if cmd == "lspci":
        maker = "3D controller: NVIDIA Corporation GH100 [H100]" if srv["gpu_vendor"] == "nvidia" \
            else "Processing accelerators: Advanced Micro Devices, Inc. [AMD/ATI] Aqua Vanjaram [MI300X]"
        rows = [f"{_bus(i)} {maker}{'' if p['health'] == 'ok' else ' (rev ff)'}" for i, p in _visible_gpus(srv)]
        for n, p in enumerate(x for x in srv["parts"] if x["kind"] == "nic"):
            if p["present"]:
                kind = "Infiniband controller: Mellanox MT2910 [ConnectX-7]" if p["slot"].startswith("ib") \
                    else "Ethernet controller: 25GbE adapter"
                rows.append(f"{0xa0 + n:02x}:00.0 {kind}")
        rows += [f"{0xc0 + i:02x}:00.0 Non-Volatile memory controller: NVMe SSD"
                 for i, p in enumerate(x for x in srv["parts"] if x["kind"] == "drive") if p["present"]]
        return "\n".join(rows), here
    if cmd == "lscpu":
        n = len(_present(srv, "cpu"))
        return f"Architecture:  x86_64\nSocket(s):     {n}\nModel name:    {srv['cpu_model']}", here
    if cmd == "free":
        total = 64 * len(_present(srv, "dimm"))
        return f"               total        used        free\nMem:          {total}Gi        41Gi      {total - 41}Gi", here
    if cmd == "dmidecode":
        return "\n".join(f"Memory Device\n\tLocator: DIMM_{p['slot']}\n\tSize: "
                         f"{'64 GB' if p['present'] else 'No Module Installed'}\n\tSerial Number: "
                         f"{p['serial'] if p['present'] else 'NO DIMM'}" for p in srv["parts"] if p["kind"] == "dimm"), here
    if cmd == "lsblk":
        rows = [f"nvme{i}n1  259:{i}    0  3.5T  0 disk {'/' if i < 2 else f'/data{i - 2}'}"
                for i, p in enumerate(x for x in srv["parts"] if x["kind"] == "drive")
                if p["present"] and p["health"] == "ok"]
        return "\n".join(["NAME     MAJ:MIN RM  SIZE RO TYPE MOUNTPOINTS", *rows]), here
    if cmd == "ibstat":
        out = []
        for i, n in enumerate(_NICS[:4]):
            if _find_part(srv, f"nic-{n}")["present"]:
                up = link_up(hall, srv, n)
                out.append(f"CA 'mlx5_{i}' ({n})\n\tPort 1:\n\t\tState: {'Active' if up else 'Down'}\n\t\t"
                           f"Physical state: {'LinkUp' if up else 'Disabled' if n in srv['if_down'] else 'Polling'}\n\t\tRate: {400 if up else 10}")
        return "\n".join(out), here
    if cmd == "ip" and args[:2] == ["link", "set"] and len(args) >= 4:
        nic = args[3] if args[2] == "dev" else args[2]
        if nic not in _NICS or not _find_part(srv, f"nic-{nic}")["present"]:
            return f'Cannot find device "{nic}"', here
        if args[-1] == "down":
            srv["if_down"] = sorted({*srv["if_down"], nic})
            if nic == "eno1":
                return f"Connection to {srv['os_ip']} closed by remote host.", "workstation"
        elif args[-1] == "up":
            srv["if_down"] = [n for n in srv["if_down"] if n != nic]
        else:
            return "Usage: ip link set <interface> up|down", here
        return "", here
    if cmd == "ip" and args[:1] and args[0] in ("link", "a", "addr", "address", "-br", "l"):
        rows = []
        for i, n in enumerate(_NICS):
            if _find_part(srv, f"nic-{n}")["present"]:
                state = "UP" if link_up(hall, srv, n) else "DOWN"
                addr = f"{srv['os_ip']}/24" if n == "eno1" else f"10.50.{i}.{srv['os_ip'].rsplit('.', 1)[1]}/24"
                rows.append(f"{n:<8} {state:<6} {addr if 'a' in args[0] or 'addr' in args else ''}".rstrip())
        return "\n".join(rows), here
    if cmd == "ethtool" and args:
        if args[-1] not in _NICS or not _find_part(srv, f"nic-{args[-1]}")["present"]:
            return f"Cannot get device settings: No such device", here
        return f"Settings for {args[-1]}:\n\tLink detected: {'yes' if link_up(hall, srv, args[-1]) else 'no'}", here
    if cmd == "ping" and args:
        return _ping(hall, args[-1]), here
    if cmd == "sensors":
        return "\n".join([f"Inlet:        +{inlet_c(hall)}.0 C", f"CPU Package:  +{inlet_c(hall) + 34}.0 C"]
                         + [f"GPU{i}:         +{gpu_temp(hall, srv)}.0 C" for i, p in _visible_gpus(srv) if p["health"] == "ok"]), here
    if cmd == "ipmitool":
        return _ipmi(hall, srv, args), here
    if cmd == "dmesg":
        rows = ["[    0.000000] Linux version 5.15.0 (buildd)"]
        rows += [f"[  812.{i:06d}] NVRM: Xid (PCI:0000:{_bus(i)}): 79, GPU has fallen off the bus."
                 if srv["gpu_vendor"] == "nvidia" else f"[  812.{i:06d}] amdgpu 0000:{_bus(i)}: GPU reset failed"
                 for i, p in _visible_gpus(srv) if p["health"] != "ok"]
        rows += [f"[  913.000000] mlx5_core {n}: Link down" for n in _NICS[:4]
                 if _find_part(srv, f"nic-{n}")["present"] and not link_up(hall, srv, n)]
        return "\n".join(rows), here
    return f"bash: {cmd}: command not found (type help)", here

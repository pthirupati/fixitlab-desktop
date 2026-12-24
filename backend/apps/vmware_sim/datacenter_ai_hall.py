"""AI GPU hall of the data-centre twin: a two-floor building with GPU/compute servers, storage, backup,
switches and routers, their cabling, the room plant that feeds them, a parts store, vendor support cases
and the replacement process around them. The shells (workstation, server, switch, storage, BMC) are in
``datacenter_ai_shell``.

It lives under ``state["ai_hall_model"]`` of the normal datacenter session (clients get its view as
``ai_hall``) and never touches the rest of the floor, so graded labs are unaffected. Everything is a
training model: nothing here talks to real hardware or a real network.
"""
from __future__ import annotations

import time

VERSION = 2
WORKSTATION_IP = "10.40.0.5"
BMC_USER, BMC_PASSWORD = "admin", "admin@bmc"
MAX_LINE = 400
SHIP_SECONDS = 25
REBUILD_SECONDS = 20
HOT_SWAP = ("drive", "psu", "fan", "sfp", "tapedrive")

GPU_RACKS = ("A01", "A02", "A03")
COMPUTE_RACKS = ("B01", "B02", "B03")
NET_RACKS = ("N01", "N02")
RACK_IDS = GPU_RACKS + COMPUTE_RACKS + NET_RACKS

PORTALS = {
    "NVIDIA": "NVIDIA Enterprise Support",
    "Dell": "Dell ProSupport",
    "HPE": "HPE Support Center",
    "AMD": "AMD Instinct partner support",
}

_GPU = {
    "H100": ("nvidia", "NVIDIA H100 80GB HBM3", 700),
    "MI300X": ("amd", "AMD Instinct MI300X 192GB", 750),
}
# id, vendor, model, rack, u, height, gpu, cpu model, PSUs needed, host number
_GPU_SERVERS = (
    ("dgx-01", "NVIDIA", "DGX H100-class 8-GPU system", "A01", 30, 8, "H100", "Intel Xeon Platinum 8480C", 4, 11),
    ("xe-01", "Dell", "PowerEdge XE9680-class (HGX H100 8-GPU)", "A01", 14, 6, "H100", "Intel Xeon Platinum 8470", 3, 12),
    ("amd-01", "AMD", "Instinct MI300X 8-GPU server", "A02", 22, 8, "MI300X", "AMD EPYC 9654", 3, 13),
    ("hpe-01", "HPE", "Cray XD670-class (HGX H100 8-GPU)", "A02", 6, 5, "H100", "Intel Xeon Platinum 8462Y+", 3, 14),
    ("dgx-02", "NVIDIA", "DGX H100-class 8-GPU system", "A03", 30, 8, "H100", "Intel Xeon Platinum 8480C", 4, 15),
    ("xe-02", "Dell", "PowerEdge XE9680-class (MI300X 8-GPU)", "A03", 14, 6, "MI300X", "Intel Xeon Platinum 8470", 3, 16),
)
# id, vendor, model, rack, u, height, cpu model, host number
_COMPUTE = (
    ("r760-01", "Dell", "PowerEdge R760-class 2U server", "B01", 30, 2, "Intel Xeon Gold 6430", 21),
    ("r760-02", "Dell", "PowerEdge R760-class 2U server", "B01", 24, 2, "Intel Xeon Gold 6430", 22),
    ("dl385-01", "HPE", "ProLiant DL385-class 2U server", "B01", 18, 2, "AMD EPYC 9354", 23),
    ("epyc-01", "AMD", "EPYC 9004 reference 2U server", "B01", 12, 2, "AMD EPYC 9754", 24),
)


def now() -> float:
    return time.time()


def _part(dev_id: str, kind: str, pid: str, slot: str, label: str) -> dict:
    serial = f"{kind[:2].upper()}-{dev_id.replace('-', '').upper()}-{slot.replace(' ', '').upper()}"
    return {"id": pid, "kind": kind, "slot": slot, "label": label, "present": True, "health": "ok", "serial": serial}


def _parts(dev_id: str, kind: str, count: int, slot: str, label: str) -> list[dict]:
    return [_part(dev_id, kind, f"{kind}{i}", slot.format(i), label) for i in range(count)]


def _nics(dev_id: str, names: list[tuple[str, str]]) -> list[dict]:
    return [_part(dev_id, "nic", f"nic-{n}", n, label) for n, label in names]


def _device(dev_id, kind, vendor, model, rack, u, height, parts, psu_needed, **extra) -> dict:
    cords = [{"id": p["id"], "type": "power", "port": p["slot"], "to": f"PDU-{rack}-{'AB'[i % 2]}",
              "to_port": "", "connected": True}
             for i, p in enumerate(x for x in parts if x["kind"] == "psu")]
    return {"id": dev_id, "kind": kind, "vendor": vendor, "model": model, "rack": rack, "u": u, "height": height,
            "parts": parts, "cables": cords, "psu_needed": psu_needed, "power": "on", "lid_open": False,
            "hostname": dev_id, "os_ip": "", "bmc_ip": "", "sel": [], "seq": 0, "if_down": [],
            "drained": False, "diag": False, **extra}


def _wire(dev: dict, cid: str, ctype: str, peer: str, peer_port: str) -> None:
    dev["cables"].append({"id": cid, "type": ctype, "port": "BMC" if cid == "bmc" else cid,
                          "to": peer, "to_port": peer_port, "connected": True})


def _port(vlan: int, desc: str) -> dict:
    return {"shutdown": False, "vlan": vlan, "description": desc}


def _new_devices() -> list[dict]:
    devices = []
    for sid, vendor, model, rack, u, height, gpu, cpu, need, host in _GPU_SERVERS:
        gpu_vendor, gpu_model, watts = _GPU[gpu]
        parts = (_parts(sid, "gpu", 8, "GPU{}", gpu_model) + _parts(sid, "cpu", 2, "CPU{}", cpu)
                 + [_part(sid, "dimm", f"dimm-{c}{n}", f"{c}{n}", "64GB DDR5-4800 RDIMM")
                    for c in "ABCDEFGH" for n in (1, 2)]
                 + _parts(sid, "drive", 8, "Bay {}", "3.84TB NVMe U.2")
                 + _nics(sid, [(f"ib{i}", "ConnectX-7 400Gb/s InfiniBand") for i in range(4)]
                         + [("eno1", "25GbE management/data adapter")])
                 + _parts(sid, "psu", 6, "PSU{}", "3300W PSU") + _parts(sid, "fan", 10, "FAN{}", "80mm fan module"))
        devices.append(_device(sid, "gpu", vendor, model, rack, u, height, parts, need, gpu_vendor=gpu_vendor,
                               gpu_model=gpu_model, gpu_watts=watts, power_limit=watts, persistence=False,
                               cpu_model=cpu, os_ip=f"10.40.0.{host}", bmc_ip=f"10.40.1.{host}",
                               services={"nvidia-persistenced": True, "dcgm": True, "slurmd": True}))
    for sid, vendor, model, rack, u, height, cpu, host in _COMPUTE:
        parts = (_parts(sid, "cpu", 2, "CPU{}", cpu)
                 + [_part(sid, "dimm", f"dimm-{c}1", f"{c}1", "64GB DDR5-4800 RDIMM") for c in "ABCDEFGH"]
                 + _parts(sid, "drive", 8, "Bay {}", "1.92TB NVMe U.2")
                 + _nics(sid, [("eno1", "25GbE adapter port 1"), ("eno2", "25GbE adapter port 2")])
                 + _parts(sid, "psu", 2, "PSU{}", "1400W PSU") + _parts(sid, "fan", 6, "FAN{}", "60mm fan module"))
        devices.append(_device(sid, "compute", vendor, model, rack, u, height, parts, 1, cpu_model=cpu,
                               os_ip=f"10.40.0.{host}", bmc_ip=f"10.40.1.{host}",
                               services={"sshd": True, "slurmd": True}))
    for sid, vendor, model, rack, u, host in (
            ("nas-01", "Dell", "PowerStore-class all-flash array", "B02", 24, 31),
            ("nas-02", "HPE", "Alletra-class storage array", "B02", 10, 32)):
        parts = (_parts(sid, "controller", 2, "Controller {}", "Storage controller")
                 + _parts(sid, "drive", 24, "Slot {}", "7.68TB NVMe SSD")
                 + _nics(sid, [("data0", "100GbE front-end port"), ("data1", "100GbE front-end port")])
                 + _parts(sid, "psu", 2, "PSU{}", "1600W PSU") + _parts(sid, "fan", 4, "FAN{}", "Array fan module"))
        devices.append(_device(sid, "storage", vendor, model, rack, u, 4, parts, 1, os_ip=f"10.40.0.{host}",
                               volumes=[{"name": "datasets", "size_tb": 40}, {"name": "checkpoints", "size_tb": 20}],
                               snapshots=[], rebuild_until=0))
    parts = (_parts("bak-01", "drive", 12, "Slot {}", "16TB SAS HDD") + _parts("bak-01", "cpu", 1, "CPU{}", "Intel Xeon Silver 4416+")
             + _nics("bak-01", [("data0", "25GbE adapter")])
             + _parts("bak-01", "psu", 2, "PSU{}", "1100W PSU") + _parts("bak-01", "fan", 4, "FAN{}", "Appliance fan module"))
    devices.append(_device("bak-01", "backup", "Dell", "PowerProtect-class backup appliance", "B03", 20, 2, parts, 1,
                           os_ip="10.40.0.41", jobs=[{"name": "datasets-nightly", "source": "nas-01:datasets", "status": "success", "restores": 0},
                                                     {"name": "checkpoints-hourly", "source": "nas-01:checkpoints", "status": "success", "restores": 0}]))
    parts = (_parts("lib-01", "tapedrive", 2, "Drive {}", "LTO-9 tape drive")
             + _nics("lib-01", [("data0", "25GbE adapter")])
             + _parts("lib-01", "psu", 2, "PSU{}", "500W PSU") + _parts("lib-01", "fan", 2, "FAN{}", "Library fan"))
    devices.append(_device("lib-01", "tape", "HPE", "StoreEver-class LTO-9 tape library", "B03", 8, 4, parts, 1, os_ip="10.40.0.42",
                           jobs=[{"name": "weekly-offsite", "source": "bak-01", "status": "success", "restores": 0}]))

    def switch(sid, vendor, model, rack, u, host, ports, optics, kind="switch"):
        parts = (_parts(sid, "psu", 2, "PSU{}", "Switch PSU") + _parts(sid, "fan", 4, "FAN{}", "Switch fan tray")
                 + ([_part(sid, "sfp", f"sfp-swp{i}", f"swp{i}", "QSFP transceiver") for i in range(1, ports + 1)] if optics else []))
        dev = _device(sid, kind, vendor, model, rack, u, 1, parts, 1, os_ip=f"10.40.2.{host}",
                      ports={f"swp{i}": _port(1, "") for i in range(1, ports + 1)}, startup={}, routes={})
        devices.append(dev)
        return dev

    switch("leaf-ib-01", "NVIDIA", "Quantum-2 InfiniBand switch", "N01", 34, 11, 24, True)
    switch("leaf-eth-01", "NVIDIA", "Spectrum-4 Ethernet leaf switch", "N01", 30, 12, 24, True)
    switch("spine-01", "NVIDIA", "Spectrum-4 Ethernet spine switch", "N01", 26, 13, 4, True)
    switch("mgmt-sw-01", "Dell", "PowerSwitch-class 1GbE management switch", "N02", 34, 14, 32, False)
    router = switch("rtr-01", "HPE", "Edge router (MX-class)", "N02", 28, 1, 4, True, kind="router")
    router["routes"] = {"0.0.0.0/0": "203.0.113.1", "10.40.0.0/16": "swp1"}

    by_id = {d["id"]: d for d in devices}

    def connect(dev_id, cid, ctype, peer_id, vlan):
        peer = by_id[peer_id]
        free = next(n for n, p in peer["ports"].items() if not p["description"])
        peer["ports"][free] = _port(vlan, f"{dev_id} {cid}")
        _wire(by_id[dev_id], cid, ctype, peer_id, free)

    for d in devices:
        if d["kind"] == "gpu":
            for i in range(4):
                connect(d["id"], f"ib{i}", "infiniband", "leaf-ib-01", 1)
        for p in d["parts"]:
            if p["kind"] == "nic" and not p["slot"].startswith("ib"):
                connect(d["id"], p["slot"], "ethernet", "leaf-eth-01", 40)
        if d["bmc_ip"]:
            connect(d["id"], "bmc", "bmc", "mgmt-sw-01", 41)
        elif d["id"] != "mgmt-sw-01":
            connect(d["id"], "mgmt0", "bmc", "mgmt-sw-01", 41)
    connect("leaf-eth-01", "uplink1", "fiber", "spine-01", 40)
    connect("spine-01", "uplink1", "fiber", "rtr-01", 40)
    _wire(by_id["rtr-01"], "wan0", "fiber", "carrier", "")
    _wire(by_id["mgmt-sw-01"], "uplink1", "fiber", "leaf-eth-01", "swp24")
    by_id["leaf-eth-01"]["ports"]["swp24"] = _port(41, "mgmt-sw-01 uplink1")
    for d in devices:
        if "ports" in d:
            d["startup"] = {n: dict(p) for n, p in d["ports"].items()}
    return devices


def _stock() -> dict:
    """Spares on the parts-store shelves, keyed "vendor:kind". Boards and GPUs are only supplied on RMA."""
    shelf = {f"{v}:{k}": 1 for v in PORTALS for k in ("drive", "psu", "fan")}
    shelf.update({"NVIDIA:sfp": 2, "HPE:sfp": 1, "NVIDIA:fan": 2})
    return shelf


def new_hall() -> dict:
    hall = {
        "version": VERSION,
        "devices": _new_devices(),
        "pdus": [{"id": f"PDU-{r}-{f}", "rack": r, "feed": f, "on": True} for r in RACK_IDS for f in "AB"],
        "ups": [{"id": f"UPS-{f}", "feed": f, "online": True} for f in "AB"],
        "cracs": [{"id": f"CRAC-{i}", "running": True} for i in (1, 2)],
        "chillers": [{"id": f"CHILLER-{i}", "running": True} for i in (1, 2)],
        "utility": True,
        "generator_ok": True,
        "stock": _stock(),
        "returns": [],
        "tickets": [],
        "faults": [],
        "fault_index": 0,
        "replaced": 0,
        "score": 0,
        "badge": False,
        "esd": False,
        "seq": 0,
    }
    # The shift starts with faults to find and fix: an RMA, a hot swap from stock, a cable and a disk.
    for name in ("gpu-dgx", "psu-xe", "cable-amd", "disk-nas"):
        inject(hall, name)
    return hall


# ── lookups ──────────────────────────────────────────────────────────────────

def find_device(hall: dict, did: str) -> dict | None:
    return next((d for d in hall["devices"] if d["id"] == did), None)


def find_part(dev: dict, pid: str) -> dict | None:
    return next((p for p in dev["parts"] if p["id"] == pid), None)


def find_cable(dev: dict, cid: str) -> dict | None:
    return next((c for c in dev["cables"] if c["id"] == cid), None)


def present(dev: dict, kind: str) -> list[dict]:
    return [p for p in dev["parts"] if p["kind"] == kind and p["present"]]


def good(dev: dict, kind: str) -> int:
    return sum(p["health"] == "ok" for p in present(dev, kind))


def _count(dev: dict, kind: str) -> int:
    return sum(p["kind"] == kind for p in dev["parts"])


def log(dev: dict, severity: str, message: str) -> None:
    dev["seq"] += 1
    dev["sel"] = (dev["sel"] + [{"id": dev["seq"], "severity": severity, "message": message}])[-40:]


# ── derived state ────────────────────────────────────────────────────────────

def pdu_live(hall: dict, pdu_id: str) -> bool:
    pdu = next(p for p in hall["pdus"] if p["id"] == pdu_id)
    # With the utility feed lost the UPS keeps its output up (battery, then generator).
    return pdu["on"] and next(u for u in hall["ups"] if u["feed"] == pdu["feed"])["online"]


def psu_live(hall: dict, dev: dict, part: dict) -> bool:
    cord = find_cable(dev, part["id"])
    return bool(part["present"] and part["health"] == "ok" and cord["connected"] and pdu_live(hall, cord["to"]))


def live_psus(hall: dict, dev: dict) -> int:
    return sum(psu_live(hall, dev, p) for p in dev["parts"] if p["kind"] == "psu")


def inlet_c(hall: dict) -> int:
    air = sum(c["running"] for c in hall["cracs"])
    water = sum(c["running"] for c in hall["chillers"])
    base = {2: 22, 1: 31, 0: 48}[air]
    return max(base, {2: 22, 1: 27, 0: 44}[water])


def failed_fans(dev: dict) -> int:
    return _count(dev, "fan") - good(dev, "fan")


def gpu_temp(hall: dict, dev: dict) -> int:
    load = round(38 * (0.4 + 0.6 * dev["power_limit"] / dev["gpu_watts"]))
    return inlet_c(hall) + load + 8 * failed_fans(dev)


def boot_problem(dev: dict) -> str:
    """Why a powered device cannot reach its operating system, or "" if it can."""
    if dev["kind"] in ("gpu", "compute", "backup"):
        cpu0 = find_part(dev, "cpu0")
        if not (cpu0["present"] and cpu0["health"] == "ok"):
            return "no working CPU in socket 0"
    a1 = find_part(dev, "dimm-A1")
    if a1 and not (a1["present"] and a1["health"] == "ok"):
        return "no working memory in slot A1"
    if dev["kind"] in ("gpu", "compute") and not any(
            p["present"] and p["health"] == "ok" for p in dev["parts"] if p["id"] in ("drive0", "drive1")):
        return "no boot drive in bay 0 or 1"
    if dev["kind"] == "storage" and not good(dev, "controller"):
        return "no working storage controller"
    if failed_fans(dev) * 2 >= _count(dev, "fan") > 0:
        return "too few working fans"
    return ""


def standby(hall: dict, dev: dict) -> bool:
    return live_psus(hall, dev) >= 1


def os_up(hall: dict, dev: dict) -> bool:
    return dev["power"] == "on" and live_psus(hall, dev) >= dev["psu_needed"] and not boot_problem(dev)


def _port_up(hall: dict, sw: dict, port: str) -> bool:
    optic = find_part(sw, f"sfp-{port}")
    return bool(os_up(hall, sw) and not sw["ports"][port]["shutdown"]
                and (optic is None or (optic["present"] and optic["health"] == "ok")))


def link_up(hall: dict, dev: dict, cid: str) -> bool:
    """Link state of one data cable: both ends powered, present, healthy and enabled."""
    cable = find_cable(dev, cid)
    if not cable or not cable["connected"] or cid in dev["if_down"]:
        return False
    if cable["type"] == "bmc":
        if not standby(hall, dev):
            return False
    elif not os_up(hall, dev):
        return False
    nic = find_part(dev, f"nic-{cid}")
    if nic and not (nic["present"] and nic["health"] == "ok"):
        return False
    if cable["to"] == "carrier":
        return True
    peer = find_device(hall, cable["to"])
    return _port_up(hall, peer, cable["to_port"])


def port_state(hall: dict, sw: dict, port: str) -> tuple[str, dict | None, dict | None]:
    """(status, attached device, its cable) of a switch port."""
    for dev in hall["devices"]:
        for c in dev["cables"]:
            if c["to"] == sw["id"] and c["to_port"] == port:
                if sw["ports"][port]["shutdown"]:
                    return "disabled", dev, c
                return ("connected" if link_up(hall, dev, c["id"]) else "notconnect"), dev, c
    return ("disabled" if sw["ports"][port]["shutdown"] else "notconnect"), None, None


def bmc_up(hall: dict, dev: dict) -> bool:
    return bool(dev["bmc_ip"]) and link_up(hall, dev, "bmc")


def mgmt_ok(hall: dict) -> bool:
    return os_up(hall, find_device(hall, "mgmt-sw-01"))


def os_reachable(hall: dict, dev: dict) -> bool:
    """Whether the workstation can open a session on the device."""
    if not (mgmt_ok(hall) and os_up(hall, dev)):
        return False
    if dev["kind"] in ("switch", "router"):
        return dev["id"] == "mgmt-sw-01" or link_up(hall, dev, "mgmt0")
    nic = "eno1" if find_part(dev, "nic-eno1") else "data0"
    vlan = find_device(hall, "leaf-eth-01")["ports"].get((find_cable(dev, nic) or {}).get("to_port"), {}).get("vlan")
    return link_up(hall, dev, nic) and vlan == 40


def wan_up(hall: dict) -> bool:
    """The path leaf -> spine -> router -> carrier with a default route."""
    leaf, spine, rtr = (find_device(hall, i) for i in ("leaf-eth-01", "spine-01", "rtr-01"))
    return (link_up(hall, leaf, "uplink1") and link_up(hall, spine, "uplink1")
            and link_up(hall, rtr, "wan0") and "0.0.0.0/0" in rtr["routes"])


def _settle(hall: dict) -> None:
    """A device that no longer has enough live PSUs loses power and stays off until powered on again."""
    for dev in hall["devices"]:
        if dev["power"] == "on" and live_psus(hall, dev) < dev["psu_needed"]:
            dev["power"] = "off"
            log(dev, "critical", f"Power lost: {live_psus(hall, dev)} of {dev['psu_needed']} required PSUs live")


def issues(hall: dict) -> list[dict]:
    """Everything that still needs a technician. An empty list means the hall is healthy."""
    out = []

    def add(device: str, text: str, severity: str = "warning", part: str = "") -> None:
        out.append({"device": device, "text": text, "severity": severity, "part": part})

    for group, key, word in (("cracs", "running", "is stopped"), ("chillers", "running", "is stopped"),
                             ("ups", "online", "is offline")):
        for unit in hall[group]:
            if not unit[key]:
                add("", f"{unit['id']} {word}", "critical")
    if not hall["utility"]:
        add("", "Utility feed lost: running on UPS and generator", "critical")
    if not hall["generator_ok"]:
        add("", "Generator fault", "warning")
    for p in hall["pdus"]:
        if not p["on"]:
            add("", f"{p['id']} is switched off")
    for dev in hall["devices"]:
        did = dev["id"]
        for p in dev["parts"]:
            if not p["present"]:
                add(did, f"{p['slot']} is empty", "warning", p["id"])
            elif p["health"] != "ok":
                add(did, f"{p['slot']} has failed", "critical" if p["kind"] in ("gpu", "cpu", "controller") else "warning", p["id"])
        for c in dev["cables"]:
            if not c["connected"]:
                add(did, f"{c['port']} {c['type']} cable is unplugged")
        for nic in dev["if_down"]:
            add(did, f"{nic} is administratively down")
        for name, port in dev.get("ports", {}).items():
            startup = dev["startup"].get(name, port)
            if port["shutdown"]:
                add(did, f"port {name} is shut down ({port['description'] or 'unused'})")
            if port["vlan"] != startup["vlan"] and port["description"]:
                add(did, f"port {name} is in VLAN {port['vlan']}, expected {startup['vlan']}")
        if did == "rtr-01" and "0.0.0.0/0" not in dev["routes"]:
            add(did, "default route is missing", "critical")
        if dev["power"] != "on":
            add(did, "is powered off", "critical")
        elif boot_problem(dev):
            add(did, f"POST failed: {boot_problem(dev)}", "critical")
    if inlet_c(hall) >= 30:
        add("", f"High inlet temperature {inlet_c(hall)}C", "critical")
    return out


def device_status(hall: dict, dev: dict) -> str:
    if not standby(hall, dev):
        return "no-power"
    if dev["power"] != "on":
        return "off"
    return "up" if os_up(hall, dev) else "post-failed"


def _watts(hall: dict, dev: dict) -> int:
    if not standby(hall, dev):
        return 0
    if dev["power"] != "on":
        return 90 if dev["bmc_ip"] else 20
    if dev["kind"] == "gpu":
        return 1500 + dev["power_limit"] * good(dev, "gpu")
    return {"compute": 620, "storage": 900, "backup": 540, "tape": 210, "switch": 380, "router": 450}[dev["kind"]]


def view(hall: dict) -> dict:
    advance(hall)
    problems = issues(hall)
    devices = []
    for dev in hall["devices"]:
        status = device_status(hall, dev)
        mine = [i for i in problems if i["device"] == dev["id"]]
        health = ("off" if status == "no-power" else
                  "critical" if any(i["severity"] == "critical" for i in mine) else
                  "warning" if mine else "ok")
        entry = {k: dev[k] for k in ("id", "kind", "vendor", "model", "rack", "u", "height", "hostname", "os_ip",
                                     "bmc_ip", "power", "lid_open", "parts", "psu_needed", "drained", "diag")}
        entry["sel"] = dev["sel"][-8:]
        entry.update(
            status=status, health=health, standby=standby(hall, dev), watts=_watts(hall, dev),
            bmc_reachable=bmc_up(hall, dev), psu_live=[p["id"] for p in dev["parts"] if p["kind"] == "psu" and psu_live(hall, dev, p)],
            cables=[{**c, "link": c["connected"] if c["type"] == "power" else link_up(hall, dev, c["id"])} for c in dev["cables"]],
            gpu_vendor=dev.get("gpu_vendor"),
            gpu_temp=gpu_temp(hall, dev) if dev["kind"] == "gpu" and status == "up" else None,
            throttling=dev["kind"] == "gpu" and status == "up" and gpu_temp(hall, dev) >= 85,
        )
        devices.append(entry)
    return {
        "version": VERSION, "devices": devices, "pdus": hall["pdus"], "ups": hall["ups"], "cracs": hall["cracs"],
        "chillers": hall["chillers"], "utility": hall["utility"], "generator_ok": hall["generator_ok"],
        "generator_running": not hall["utility"] and hall["generator_ok"],
        "inlet_c": inlet_c(hall), "issues": problems, "replaced": hall["replaced"], "score": hall["score"],
        "badge": hall["badge"], "esd": hall["esd"], "wan_up": wan_up(hall),
        "stock": hall["stock"], "returns": hall["returns"], "tickets": [_ticket_view(hall, t) for t in hall["tickets"]],
        "portals": PORTALS, "workstation_ip": WORKSTATION_IP, "bmc_user": BMC_USER, "bmc_password": BMC_PASSWORD,
    }


# ── faults and time ──────────────────────────────────────────────────────────

def _break_part(hall, did, pid, message):
    dev = find_device(hall, did)
    part = find_part(dev, pid)
    if not (part["present"] and part["health"] == "ok"):
        return False
    part["health"] = "failed"
    dev["diag"] = False
    log(dev, "critical", message)
    return True


def _unplug(hall, did, cid, message):
    dev = find_device(hall, did)
    cable = find_cable(dev, cid)
    if not cable["connected"]:
        return False
    cable["connected"] = False
    log(dev, "warning", message)
    return True


def _shut_port(hall, did, port):
    dev = find_device(hall, did)
    if dev["ports"][port]["shutdown"]:
        return False
    dev["ports"][port]["shutdown"] = True
    log(dev, "warning", f"Interface {port} changed state to administratively down")
    return True


def _wrong_vlan(hall, did, port):
    dev = find_device(hall, did)
    if dev["ports"][port]["vlan"] == 1:
        return False
    dev["ports"][port]["vlan"] = 1
    log(dev, "warning", f"Interface {port} moved to VLAN 1")
    return True


def _trip(hall, group, uid):
    unit = next(u for u in hall[group] if u["id"] == uid)
    if not unit["running"]:
        return False
    unit["running"] = False
    return True


FAULTS = {
    "gpu-dgx": lambda h: _break_part(h, "dgx-01", "gpu3", "GPU3: fallen off the bus (Xid 79)"),
    "psu-xe": lambda h: _break_part(h, "xe-01", "psu2", "PSU2: failure detected, redundancy degraded"),
    "cable-amd": lambda h: _unplug(h, "amd-01", "ib1", "ib1: InfiniBand link down"),
    "disk-nas": lambda h: _break_part(h, "nas-01", "drive7", "Slot 7: drive failed, pool degraded"),
    "dimm-hpe": lambda h: _break_part(h, "hpe-01", "dimm-C2", "DIMM C2: uncorrectable ECC errors"),
    "gpu-amd": lambda h: _break_part(h, "amd-01", "gpu5", "GPU5: RAS uncorrectable error, reset failed"),
    "port-eth": lambda h: _shut_port(h, "leaf-eth-01", find_cable(find_device(h, "r760-01"), "eno1")["to_port"]),
    "fan-switch": lambda h: _break_part(h, "leaf-ib-01", "fan1", "FAN1: fan tray failure"),
    "crac-trip": lambda h: _trip(h, "cracs", "CRAC-2"),
    "optic-ib": lambda h: _break_part(h, "leaf-ib-01", f"sfp-{find_cable(find_device(h, 'dgx-02'), 'ib0')['to_port']}", "Transceiver fault: no receive power"),
    "vlan-storage": lambda h: _wrong_vlan(h, "leaf-eth-01", find_cable(find_device(h, "nas-02"), "data0")["to_port"]),
    "gpu-hpe": lambda h: _break_part(h, "hpe-01", "gpu1", "GPU1: fallen off the bus (Xid 79)"),
    "cpu-r760": lambda h: _break_part(h, "r760-02", "cpu1", "CPU1: machine check, socket disabled"),
}


def inject(hall: dict, name: str) -> bool:
    if not FAULTS[name](hall):
        return False
    hall["seq"] += 1
    _settle(hall)
    return True


def advance(hall: dict) -> None:
    """Time-driven changes: shipments arrive at the dock."""
    for t in hall["tickets"]:
        if t["status"] == "shipped" and now() >= t["eta"]:
            t["status"] = "at-dock"
            t["history"].append("Carrier delivered the replacement to the loading dock")


def _ticket_view(hall: dict, t: dict) -> dict:
    dev = find_device(hall, t["device"])
    part = find_part(dev, t["part"])
    done = {
        "diagnosed": True,
        "case": True,
        "received": t["status"] not in ("shipped", "at-dock"),
        "replaced": part["present"] and part["health"] == "ok" and part["serial"] != t["serial"],
        "verified": t["verified"],
        "returned": t["returned"],
        "closed": t["status"] == "closed",
    }
    return {**t, "eta_seconds": max(0, round(t["eta"] - now())) if t["status"] == "shipped" else 0, "steps": done}


# ── actions ──────────────────────────────────────────────────────────────────

def err(message: str) -> dict:
    return {"ok": False, "error": message}


def done(message: str, **extra) -> dict:
    return {"ok": True, "message": message, **extra}


def set_power(hall: dict, dev: dict, op: str) -> dict:
    if op not in ("on", "off", "cycle", "reset"):
        return err(f"Unknown power operation: {op}")
    if not standby(hall, dev):
        return err(f"{dev['id']} has no power at all: check PSU cords, PDUs and UPS")
    note = ""
    if op != "on" and dev["power"] == "on" and dev["kind"] in ("gpu", "compute") and not dev["drained"]:
        hall["score"] = max(0, hall["score"] - 20)
        log(dev, "warning", "Powered down without draining: running jobs were killed")
        note = " (node was not drained: running jobs were killed, -20 points)"
    if op == "off":
        dev["power"] = "off"
    else:
        if live_psus(hall, dev) < dev["psu_needed"]:
            return err(f"{dev['id']} needs {dev['psu_needed']} live PSUs to power on, has {live_psus(hall, dev)}")
        if dev["lid_open"]:
            return err("Close the chassis lid before powering on (airflow interlock)")
        dev["power"] = "on"
        dev["if_down"] = []  # "ip link set ... down" does not survive a boot
        if "ports" in dev:  # unsaved switch configuration is lost on reload
            dev["ports"] = {n: dict(p) for n, p in dev["startup"].items()}
    log(dev, "info", f"Chassis power {op}")
    if op != "off" and boot_problem(dev):
        log(dev, "critical", f"POST failed: {boot_problem(dev)}")
    return done(f"{dev['id']}: power {op}{note}")


def _part_action(hall: dict, dev: dict, pid: str, op: str) -> dict:
    part = find_part(dev, pid)
    if not part:
        return err(f"No part {pid} in {dev['id']}")
    if op not in ("remove", "install"):
        return err(f"Unknown part operation: {op}")
    if op == "remove" and not part["present"]:
        return err(f"{part['slot']} is already empty")
    if op == "install" and part["present"]:
        return err(f"{part['slot']} is already populated: remove the old part first")
    if part["kind"] not in HOT_SWAP:
        if dev["power"] == "on":
            return err(f"{part['slot']} is not hot-swappable: power {dev['id']} off first")
        if standby(hall, dev):
            return err(f"{dev['id']} still has standby power: unplug all power cords first")
        if not dev["lid_open"]:
            return err("Open the chassis lid first")
        if not hall["esd"]:
            return err("Put on the ESD wrist strap before touching boards")
    shelf = f"{dev['vendor']}:{part['kind']}"
    if op == "remove":
        if part["kind"] == "psu" and find_cable(dev, pid)["connected"]:
            return err(f"Unplug the power cord from {part['slot']} first")
        cid = part["slot"]
        if part["kind"] in ("nic", "sfp") and _attached(hall, dev, cid):
            return err(f"Unplug the cable from {part['slot']} first")
        part["present"] = False
        if part["health"] == "ok":
            hall["stock"][shelf] = hall["stock"].get(shelf, 0) + 1
        else:
            hall["returns"].append({"serial": part["serial"], "kind": part["kind"], "vendor": dev["vendor"],
                                    "device": dev["id"], "part": pid})
        log(dev, "warning", f"{part['slot']} removed")
    else:
        if hall["stock"].get(shelf, 0) < 1:
            return err(f"No {dev['vendor']} spare for {part['slot']} in the parts store: "
                       f"raise a case with {PORTALS[dev['vendor']]} and receive it at the dock")
        hall["stock"][shelf] -= 1
        hall["replaced"] += 1
        part.update(present=True, health="ok", serial=f"SP{hall['replaced']:05d}-{part['kind'].upper()}")
        log(dev, "info", f"{part['slot']} installed, serial {part['serial']}")
        if part["kind"] == "drive" and dev["kind"] == "storage":
            dev["rebuild_until"] = now() + REBUILD_SECONDS
    _settle(hall)
    return done(f"{dev['id']}: {part['slot']} {'removed' if op == 'remove' else 'installed'}")


def _attached(hall: dict, dev: dict, port: str) -> bool:
    """Is a cable plugged into this adapter or transceiver?"""
    own = find_cable(dev, port)
    if own and own["connected"]:
        return True
    return any(c["connected"] and c["to"] == dev["id"] and c["to_port"] == port
               for d in hall["devices"] for c in d["cables"])


def collect_diag(dev: dict) -> None:
    dev["diag"] = True
    log(dev, "info", "Support bundle collected")


def _ticket_action(hall: dict, payload: dict) -> dict:
    op = str(payload.get("op") or "")
    advance(hall)
    if op == "open":
        dev = find_device(hall, str(payload.get("device") or ""))
        part = dev and find_part(dev, str(payload.get("part") or ""))
        vendor = str(payload.get("vendor") or "")
        if not part:
            return err("Choose the device and the faulty part")
        if vendor not in PORTALS:
            return err("Choose a vendor")
        if vendor != dev["vendor"]:
            return err(f"{PORTALS[vendor]} rejects the case: {dev['id']} is a {dev['vendor']} product "
                       f"(serial not in their entitlement database)")
        if not part["present"] or part["health"] == "ok":
            return err(f"{PORTALS[vendor]} triage: no fault found on {part['slot']}. Diagnose before raising a case")
        if not dev["diag"]:
            return err(f"{PORTALS[vendor]} needs a support bundle: collect it first "
                       f"(panel button, or `diagbundle` on {dev['id']})")
        if any(t["device"] == dev["id"] and t["part"] == part["id"] and t["status"] != "closed" for t in hall["tickets"]):
            return err("There is already an open case for that part")
        tid = f"{vendor.upper()}-{len(hall['tickets']) + 41200}"
        hall["tickets"].append({
            "id": tid, "vendor": vendor, "device": dev["id"], "part": part["id"], "slot": part["slot"],
            "kind": part["kind"], "serial": part["serial"], "status": "shipped", "eta": now() + SHIP_SECONDS,
            "verified": False, "returned": False,
            "history": ["Case opened with support bundle attached",
                        "Fault confirmed by vendor triage, RMA approved",
                        "Replacement shipped (next-business-day, compressed to seconds in this trainer)"],
        })
        return done(f"Case {tid} opened: replacement {part['slot']} is on its way")
    ticket = next((t for t in hall["tickets"] if t["id"] == payload.get("ticket")), None)
    if not ticket:
        return err("Unknown case")
    dev = find_device(hall, ticket["device"])
    part = find_part(dev, ticket["part"])
    if ticket["status"] == "closed":
        return err("That case is already closed")
    if op == "receive":
        if ticket["status"] == "shipped":
            return err(f"The shipment has not arrived yet ({round(ticket['eta'] - now())} s)")
        if ticket["status"] != "at-dock":
            return err("Already received")
        shelf = f"{ticket['vendor']}:{ticket['kind']}"
        hall["stock"][shelf] = hall["stock"].get(shelf, 0) + 1
        ticket["status"] = "received"
        ticket["history"].append("Received at the dock, serial checked, shelved in the parts store")
        return done(f"{ticket['slot']} replacement received into stock")
    if op == "verify":
        if not (part["present"] and part["health"] == "ok" and part["serial"] != ticket["serial"]):
            return err(f"Verification failed: {ticket['slot']} has not been replaced")
        bad = [i["text"] for i in issues(hall) if i["device"] == dev["id"]]
        if bad or not os_up(hall, dev):
            return err(f"Verification failed: {dev['id']} {'; '.join(bad) or 'is not up'}")
        ticket["verified"] = True
        ticket["history"].append("Post-replacement verification passed")
        return done(f"{dev['id']} verified healthy")
    if op == "return":
        item = next((r for r in hall["returns"] if r["serial"] == ticket["serial"]), None)
        if not item:
            return err("The defective part is not on the returns shelf: remove it from the server first")
        hall["returns"].remove(item)
        ticket["returned"] = True
        ticket["history"].append(f"Defective part {ticket['serial']} shipped back to the vendor")
        return done("Defective part sent back with the prepaid label")
    if op == "close":
        if not ticket["verified"]:
            return err("Verify the repair before closing the case")
        if not ticket["returned"]:
            return err("Return the defective part before closing the case")
        ticket["status"] = "closed"
        ticket["history"].append("Case closed")
        hall["score"] += 100
        return done(f"Case {ticket['id']} closed (+100 points)", reward="ticket")
    return err(f"Unknown case operation: {op}")


def _plant_action(hall: dict, unit_id: str, on: bool) -> dict:
    if unit_id == "UTILITY":
        hall["utility"] = on
    elif unit_id == "GENERATOR":
        hall["generator_ok"] = on
    else:
        for group, key in (("pdus", "on"), ("ups", "online"), ("cracs", "running"), ("chillers", "running")):
            unit = next((u for u in hall[group] if u["id"] == unit_id), None)
            if unit:
                unit[key] = on
                if group in ("cracs", "chillers") and not on:
                    for d in hall["devices"]:
                        if d["kind"] == "gpu" and d["power"] == "on":
                            log(d, "warning", f"Inlet temperature {inlet_c(hall)}C after {unit_id} stopped")
                break
        else:
            return err("Unknown plant unit")
    _settle(hall)
    return done(f"{unit_id} {'on' if on else 'off'}")


def _apply(hall: dict, action: str, payload: dict) -> dict:
    dev = find_device(hall, str(payload.get("server") or payload.get("device") or ""))
    if action in ("aihall_power", "aihall_part", "aihall_cable", "aihall_lid", "aihall_diag") and not dev:
        return err("Unknown device")
    if action == "aihall_power":
        return set_power(hall, dev, str(payload.get("op") or ""))
    if action == "aihall_part":
        return _part_action(hall, dev, str(payload.get("part") or ""), str(payload.get("op") or ""))
    if action == "aihall_cable":
        cable = find_cable(dev, str(payload.get("cable") or ""))
        if not cable:
            return err("Unknown cable")
        want = bool(payload.get("connected"))
        if want:
            adapter = find_part(dev, cable["id"] if cable["type"] == "power" else f"nic-{cable['id']}")
            if adapter and not adapter["present"]:
                return err(f"Install {cable['port']} before plugging its cable")
            peer = find_device(hall, cable["to"])
            optic = peer and find_part(peer, f"sfp-{cable['to_port']}")
            if optic and not optic["present"]:
                return err(f"Install a transceiver in {peer['id']} {cable['to_port']} first")
        cable["connected"] = want
        log(dev, "info" if want else "warning", f"{cable['port']} cable {'connected' if want else 'unplugged'}")
        _settle(hall)
        return done(f"{dev['id']}: {cable['port']} cable {'connected' if want else 'unplugged'}")
    if action == "aihall_lid":
        dev["lid_open"] = bool(payload.get("open"))
        return done(f"{dev['id']}: chassis lid {'opened' if dev['lid_open'] else 'closed'}")
    if action == "aihall_diag":
        if not (os_up(hall, dev) or bmc_up(hall, dev)):
            return err(f"Cannot reach {dev['id']} to collect logs: restore power or its management link")
        collect_diag(dev)
        return done(f"Support bundle for {dev['id']} collected")
    if action == "aihall_badge":
        hall["badge"] = True
        return done("Visitor badge issued: technician, data hall access")
    if action == "aihall_esd":
        hall["esd"] = bool(payload.get("on"))
        return done("ESD wrist strap on and grounded" if hall["esd"] else "ESD strap removed")
    if action == "aihall_plant":
        return _plant_action(hall, str(payload.get("unit") or ""), bool(payload.get("on")))
    if action == "aihall_ticket":
        return _ticket_action(hall, payload)
    if action == "aihall_fault":
        names = list(FAULTS)
        for _ in names:
            name = names[hall["fault_index"] % len(names)]
            hall["fault_index"] += 1
            if inject(hall, name):
                return done("A new fault has been raised: check the alarms")
        return err("Everything that can break is already broken: fix something first")
    if action == "aihall_tick":
        return done("")
    if action == "aihall_exec":
        from apps.vmware_sim import datacenter_ai_shell as shell

        line = str(payload.get("line") or "")
        if len(line) > MAX_LINE:
            return err("Command too long")
        out, host = shell.run_line(hall, str(payload.get("host") or ""), line)
        _settle(hall)
        return done("", output=out, host=host)
    return err(f"Unknown action: {action}")


def apply(hall: dict, action: str, payload: dict) -> dict:
    if action == "aihall_reset":
        hall.clear()
        hall.update(new_hall())
        return done("Hall reset to the start of the shift")
    advance(hall)
    before = {(i["device"], i["text"]) for i in issues(hall)}
    result = _apply(hall, action, payload)
    if result.get("ok"):
        hall.setdefault("fixed", [])
        after = {(i["device"], i["text"]) for i in issues(hall)}
        # One reward per fault: re-breaking and re-fixing the same thing earns nothing more.
        earned = [f"{hall['seq']}|{d}|{t}" for d, t in before - after]
        earned = [k for k in earned if k not in hall["fixed"]]
        if earned:
            hall["fixed"] = (hall["fixed"] + earned)[-300:]
            hall["score"] += 10 * len(earned)
            result.setdefault("reward", "fix")
    return result


def ensure(state: dict) -> dict:
    """The session's hall, creating it (or replacing one saved by an older layout)."""
    hall = state.get("ai_hall_model")
    if not hall or hall.get("version") != VERSION:
        hall = state["ai_hall_model"] = new_hall()
    return hall

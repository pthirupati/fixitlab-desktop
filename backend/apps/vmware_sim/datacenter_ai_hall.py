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
import zlib

from apps.vmware_sim import datacenter_ai_colo as colo

VERSION = 4
WORKSTATION_IP = "10.40.0.5"
BMC_USER, BMC_PASSWORD = "admin", "admin@bmc"
MAX_LINE = 400
SHIP_SECONDS = 25
REBUILD_SECONDS = 20
TRIAGE_SECONDS = 8        # the vendor reads the bundle before approving the RMA (part of SHIP_SECONDS)
GEN_START_SECONDS = 8     # utility lost -> generator carrying the load
UPS_SECONDS = 90          # battery runtime at full load
THERMAL_SECONDS = 20      # how long a machine tolerates critical heat before it shuts itself down
GPU_SHUTDOWN_C, CPU_SHUTDOWN_C = 90, 45
ORDER_SECONDS = 20
STOCK_MAX = 3
CONSUMABLES = ("drive", "psu", "fan", "sfp", "cma")
ORDER_PRICE = {"drive": 180, "psu": 160, "fan": 60, "sfp": 90, "cma": 70, "cable": 25}
CABLE_TYPES = ("ethernet", "infiniband", "fiber", "bmc")
HOT_SWAP = ("drive", "psu", "fan", "sfp", "tapedrive", "cma")
RAILED = ("gpu", "compute", "storage", "backup", "tape")

GPU_RACKS = ("A01", "A02", "A03")
COMPUTE_RACKS = ("B01", "B02", "B03")
NET_RACKS = ("N01", "N02")
RACK_IDS = GPU_RACKS + COMPUTE_RACKS + NET_RACKS
ROUTERS = ("rtr-01", "rtr-02")
CARRIER_PEER = "203.0.113.1"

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


def part_number(vendor: str, kind: str, label: str) -> str:
    """A stable model part number: two parts are interchangeable only when these match."""
    return f"{vendor[:3].upper()}-{zlib.crc32(f'{vendor}:{kind}:{label}'.encode()) % 100000:05d}"


def spare_key(vendor: str, kind: str, label: str) -> str:
    return f"{vendor}:{kind}:{label}"


def _part(dev_id: str, kind: str, pid: str, slot: str, label: str) -> dict:
    serial = f"{kind[:2].upper()}-{dev_id.replace('-', '').upper()}-{slot.replace(' ', '').upper()}"
    return {"id": pid, "kind": kind, "slot": slot, "label": label, "present": True, "health": "ok", "serial": serial}


def _parts(dev_id: str, kind: str, count: int, slot: str, label: str) -> list[dict]:
    return [_part(dev_id, kind, f"{kind}{i}", slot.format(i), label) for i in range(count)]


def _nics(dev_id: str, names: list[tuple[str, str]]) -> list[dict]:
    return [_part(dev_id, "nic", f"nic-{n}", n, label) for n, label in names]


def _chassis_parts(dev_id: str, kind: str, model: str, height: int) -> list[dict]:
    """Mechanical parts and the system board (switches are fixed-ear units, serviced as a whole)."""
    if kind not in RAILED:
        return []
    out = [_part(dev_id, "rail", "rail0", "Left rail", f"Sliding rack rail, left ({height}U)"),
           _part(dev_id, "rail", "rail1", "Right rail", f"Sliding rack rail, right ({height}U)")]
    if kind != "tape":
        out.append(_part(dev_id, "cma", "cma0", "Cable arm", f"Cable management arm ({height}U)"))
    if kind in ("gpu", "compute", "backup"):
        out.append(_part(dev_id, "board", "board0", "System board", f"System board for {model}"))
    if kind in ("gpu", "compute"):
        out += [_part(dev_id, "heatsink", f"heatsink{i}", f"HS{i}", "CPU heatsink") for i in range(2)]
    return out


def _gpu_server_parts(dev_id: str, vendor: str, model: str, gpu_vendor: str) -> list[dict]:
    """The assemblies only a GPU system has. Instinct boards link the GPUs directly, so no NVSwitch."""
    out = [_part(dev_id, "gpubase", "gpubase0", "GPU baseboard", f"GPU baseboard for {model}")]
    if gpu_vendor == "nvidia":
        out += _parts(dev_id, "nvswitch", 4, "NVSW{}", "NVSwitch ASIC with heatsink")
    out += [_part(dev_id, "pcisw", "pcisw0", "PCIe switch", "PCIe Gen5 switch board"),
            _part(dev_id, "bmcmod", "bmcmod0", "BMC module", f"{BMC_NAMES[vendor]} management module"),
            _part(dev_id, "dpu", "dpu0", "DPU", "400G data processing unit")]
    return out


BMC_NAMES = {"NVIDIA": "DGX BMC", "Dell": "iDRAC", "HPE": "iLO", "AMD": "OpenBMC"}


def _device(dev_id, kind, vendor, model, rack, u, height, parts, psu_needed, **extra) -> dict:
    parts = parts + _chassis_parts(dev_id, kind, model, height)
    for p in parts:
        p["pn"] = part_number(vendor, p["kind"], p["label"])
    cords = [{"id": p["id"], "type": "power", "port": p["slot"], "to": f"PDU-{rack}-{'AB'[i % 2]}",
              "to_port": "", "connected": True}
             for i, p in enumerate(x for x in parts if x["kind"] == "psu")]
    return {"id": dev_id, "kind": kind, "vendor": vendor, "model": model, "rack": rack, "u": u, "height": height,
            "parts": parts, "cables": cords, "psu_needed": psu_needed, "power": "on", "lid_open": False,
            "hostname": dev_id, "os_ip": "", "bmc_ip": "", "sel": [], "seq": 0, "if_down": [],
            "drained": False, "diag": False, "racked": True, "identify": False,
            "bmc_addr": extra.get("bmc_ip", ""), **extra}


def _wire(dev: dict, cid: str, ctype: str, peer: str, peer_port: str) -> None:
    dev["cables"].append({"id": cid, "type": ctype, "port": "BMC" if cid == "bmc" else cid,
                          "to": peer, "to_port": peer_port, "connected": True, "bad": False,
                          "home": [peer, peer_port]})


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
                 + _parts(sid, "psu", 6, "PSU{}", "3300W PSU") + _parts(sid, "fan", 10, "FAN{}", "80mm fan module")
                 + _gpu_server_parts(sid, vendor, model, gpu_vendor))
        services = ({"sshd": True, "nvidia-persistenced": True, "nvidia-fabricmanager": True, "dcgm": True,
                     "slurmd": True} if gpu_vendor == "nvidia"
                    else {"sshd": True, "amd-metrics-exporter": True, "slurmd": True})
        devices.append(_device(sid, "gpu", vendor, model, rack, u, height, parts, need, gpu_vendor=gpu_vendor,
                               gpu_model=gpu_model, gpu_watts=watts, power_limit=watts, persistence=False,
                               cpu_model=cpu, os_ip=f"10.40.0.{host}", bmc_ip=f"10.40.1.{host}",
                               services=services))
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
    for rid, u, host in (("rtr-01", 28, 1), ("rtr-02", 24, 2)):
        router = switch(rid, "HPE", "Edge router (MX-class)", "N02", u, host, 4, True, kind="router")
        router["routes"] = {"0.0.0.0/0": CARRIER_PEER, "10.40.0.0/16": "swp1"}
        router["bgp_down"] = False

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
    connect("spine-01", "uplink2", "fiber", "rtr-02", 40)
    _wire(by_id["rtr-01"], "wan0", "fiber", "carrier", "")
    _wire(by_id["rtr-02"], "wan0", "fiber", "carrier", "")
    _wire(by_id["mgmt-sw-01"], "uplink1", "fiber", "leaf-eth-01", "swp24")
    by_id["leaf-eth-01"]["ports"]["swp24"] = _port(41, "mgmt-sw-01 uplink1")
    for d in devices:
        if "ports" in d:
            d["startup"] = {n: dict(p) for n, p in d["ports"].items()}
    return devices


def _stock(devices: list[dict]) -> dict:
    """Spares on the parts-store shelves, keyed "vendor:kind:model". One of each consumable the floor uses;
    GPUs, boards and rails are only supplied on RMA."""
    shelf: dict[str, int] = {}
    for dev in devices:
        for p in dev["parts"]:
            if p["kind"] in CONSUMABLES:
                shelf[spare_key(dev["vendor"], p["kind"], p["label"])] = 2 if p["kind"] == "sfp" and dev["vendor"] == "NVIDIA" else 1
    shelf.update({f"any:cable:{t}": 2 for t in CABLE_TYPES})
    return shelf


OPENING_FAULTS = ("gpu-dgx", "psu-xe", "cable-amd", "disk-nas")


def new_hall(faults: tuple | list = OPENING_FAULTS) -> dict:
    devices = _new_devices()
    hall = {
        "version": VERSION,
        "devices": devices,
        "pdus": [{"id": f"PDU-{r}-{f}", "rack": r, "feed": f, "on": True} for r in RACK_IDS for f in "AB"],
        "ups": [{"id": f"UPS-{f}", "feed": f, "online": True} for f in "AB"],
        "cracs": [{"id": f"CRAC-{i}", "running": True} for i in (1, 2)],
        "chillers": [{"id": f"CHILLER-{i}", "running": True} for i in (1, 2)],
        "utility": True,
        "generator_ok": True,
        "stock": _stock(devices),
        "orders": [],
        "outage_at": None,
        "battery_s": float(UPS_SECONDS),
        "power_at": now(),
        "cmdb": [],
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
    colo.ensure(hall)
    # The shift starts with faults to find and fix: an RMA, a hot swap from stock, a cable and a disk.
    for name in faults:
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

def generator_carrying(hall: dict) -> bool:
    """The generator needs GEN_START_SECONDS after the utility drops before it takes the load."""
    return (not hall["utility"] and hall["generator_ok"] and hall["outage_at"] is not None
            and now() - hall["outage_at"] >= GEN_START_SECONDS)


def power_source(hall: dict) -> str:
    if hall["utility"]:
        return "utility"
    if generator_carrying(hall):
        return "generator"
    return "battery" if hall["battery_s"] > 0 else "dead"


def pdu_live(hall: dict, pdu_id: str) -> bool:
    pdu = next(p for p in hall["pdus"] if p["id"] == pdu_id)
    # UPS output is up while something feeds it or its batteries still hold charge.
    return pdu["on"] and power_source(hall) != "dead" and next(u for u in hall["ups"] if u["feed"] == pdu["feed"])["online"]


def psu_live(hall: dict, dev: dict, part: dict) -> bool:
    cord = find_cable(dev, part["id"])
    return bool(part["present"] and part["health"] == "ok" and cord["connected"] and pdu_live(hall, cord["to"]))


def live_psus(hall: dict, dev: dict) -> int:
    return sum(psu_live(hall, dev, p) for p in dev["parts"] if p["kind"] == "psu")


def inlet_c(hall: dict) -> int:
    air = sum(c["running"] for c in hall["cracs"])
    water = sum(c["running"] for c in hall["chillers"])
    base = {2: 22, 1: 31, 0: 48}[air]
    # CRACs and chillers are not on the UPS: without utility or generator the room heats up a degree a second.
    ramp = 0
    if not hall["utility"] and not generator_carrying(hall) and hall["outage_at"] is not None:
        ramp = min(26, max(0, int(now() - hall["outage_at"]) - GEN_START_SECONDS))
    return max(base, {2: 22, 1: 27, 0: 44}[water], 22 + ramp)


def failed_fans(dev: dict) -> int:
    return _count(dev, "fan") - good(dev, "fan")


def gpu_temp(hall: dict, dev: dict) -> int:
    load = round(38 * (0.4 + 0.6 * dev["power_limit"] / dev["gpu_watts"]))
    return inlet_c(hall) + load + 8 * failed_fans(dev)


def boot_problem(dev: dict) -> str:
    """Why a powered device cannot reach its operating system, or "" if it can."""
    board = find_part(dev, "board0")
    if board and not (board["present"] and board["health"] == "ok"):
        return "no working system board"
    if dev["kind"] in ("gpu", "compute", "backup"):
        cpu0 = find_part(dev, "cpu0")
        if not (cpu0["present"] and cpu0["health"] == "ok"):
            return "no working CPU in socket 0"
    for i in (0, 1):
        sink, cpu = find_part(dev, f"heatsink{i}"), find_part(dev, f"cpu{i}")
        if sink and cpu and cpu["present"] and not sink["present"]:
            return f"no heatsink on CPU{i}"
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
    if not cable or not cable["connected"] or cable["bad"] or cid in dev["if_down"]:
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
    module = find_part(dev, "bmcmod0")
    if module and not (module["present"] and module["health"] == "ok"):
        return False
    return bool(dev["bmc_ip"]) and dev["bmc_addr"] == dev["bmc_ip"] and link_up(hall, dev, "bmc")


def mgmt_ok(hall: dict) -> bool:
    return os_up(hall, find_device(hall, "mgmt-sw-01"))


def os_reachable(hall: dict, dev: dict) -> bool:
    """Whether the workstation can open a session on the device."""
    if not (mgmt_ok(hall) and os_up(hall, dev)):
        return False
    if dev["kind"] in ("switch", "router"):
        return dev["id"] == "mgmt-sw-01" or link_up(hall, dev, "mgmt0")
    nic = "eno1" if find_part(dev, "nic-eno1") else "data0"
    cable = find_cable(dev, nic) or {}
    peer = find_device(hall, cable.get("to", ""))
    vlan = (peer or {}).get("ports", {}).get(cable.get("to_port"), {}).get("vlan")
    return link_up(hall, dev, nic) and vlan == 40


def router_tracked_up(hall: dict, rid: str) -> bool:
    """What VRRP tracks: the router, its link from the spine, its carrier link and the BGP session."""
    spine, rtr = find_device(hall, "spine-01"), find_device(hall, rid)
    uplink = "uplink1" if rid == "rtr-01" else "uplink2"
    return link_up(hall, spine, uplink) and link_up(hall, rtr, "wan0") and not rtr["bgp_down"]


def active_router(hall: dict) -> str:
    """rtr-01 holds the gateway unless it fails its tracked checks and rtr-02 passes them."""
    if not router_tracked_up(hall, "rtr-01") and router_tracked_up(hall, "rtr-02"):
        return "rtr-02"
    return "rtr-01"


def wan_up(hall: dict) -> bool:
    """The path leaf -> spine -> active router -> carrier with a default route."""
    rid = active_router(hall)
    leaf = find_device(hall, "leaf-eth-01")
    return (link_up(hall, leaf, "uplink1") and router_tracked_up(hall, rid)
            and "0.0.0.0/0" in find_device(hall, rid)["routes"])


def _settle(hall: dict) -> None:
    """A device that no longer has enough live PSUs loses power and stays off until powered on again.
    One that stays critically hot shuts itself down."""
    for dev in hall["devices"]:
        if dev["power"] == "on" and live_psus(hall, dev) < dev["psu_needed"]:
            dev["power"] = "off"
            log(dev, "critical", f"Power lost: {live_psus(hall, dev)} of {dev['psu_needed']} required PSUs live")
        hot = dev["power"] == "on" and (
            gpu_temp(hall, dev) >= GPU_SHUTDOWN_C if dev["kind"] == "gpu"
            else dev["kind"] == "compute" and inlet_c(hall) >= CPU_SHUTDOWN_C)
        if not hot:
            dev["hot_since"] = None
        elif dev.get("hot_since") is None:
            dev["hot_since"] = now()
        elif now() - dev["hot_since"] >= THERMAL_SECONDS:
            dev["power"], dev["hot_since"] = "off", None
            log(dev, "critical", "Thermal shutdown: critical temperature, chassis powered itself off")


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
        if power_source(hall) == "battery":
            add("", "UPS on battery: cooling is stopped until the generator takes the load", "critical")
        elif power_source(hall) == "dead":
            add("", "UPS batteries exhausted: the hall has no power", "critical")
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
                add(did, f"{p['slot']} has failed", "critical" if p["kind"] in ("gpu", "cpu", "controller", "board", "gpubase") else "warning", p["id"])
        for c in dev["cables"]:
            if not c["connected"]:
                add(did, f"{c['port']} {c['type']} cable is unplugged")
            elif c.get("bad"):
                add(did, f"{c['port']} {c['type']} cable is faulty (no link with both ends seated)")
            elif c["type"] != "power" and [c["to"], c["to_port"]] != c["home"]:
                want = find_device(hall, c["home"][0])
                got = find_device(hall, c["to"])
                wanted = want and want["startup"].get(c["home"][1], {}).get("vlan")
                if got and got["ports"].get(c["to_port"], {}).get("vlan") != wanted:
                    add(did, f"{c['port']} is patched into {c['to']} {c['to_port']}, which is not in VLAN {wanted}")
        for nic in dev["if_down"]:
            add(did, f"{nic} is administratively down")
        for name, port in dev.get("ports", {}).items():
            startup = dev["startup"].get(name, port)
            if port["shutdown"]:
                add(did, f"port {name} is shut down ({port['description'] or 'unused'})")
            if port["vlan"] != startup["vlan"] and port["description"]:
                add(did, f"port {name} is in VLAN {port['vlan']}, expected {startup['vlan']}")
        if did in ROUTERS:
            if "0.0.0.0/0" not in dev["routes"]:
                add(did, "default route is missing", "critical")
            if dev["bgp_down"]:
                add(did, f"BGP session to {CARRIER_PEER} is administratively down")
        if did == "nas-01":
            for name in ("datasets", "checkpoints"):
                if not any(v["name"] == name for v in dev["volumes"]):
                    add(did, f"volume {name} is missing: restore it from the backup", "critical")
        if not dev["racked"]:
            add(did, "is out of the rack")
        if dev["bmc_ip"] and dev["bmc_addr"] != dev["bmc_ip"]:
            add(did, "BMC network is not configured")
        if dev["power"] != "on":
            add(did, "is powered off", "critical")
        elif boot_problem(dev):
            add(did, f"POST failed: {boot_problem(dev)}", "critical")
    if inlet_c(hall) >= 30:
        add("", "High inlet temperature (see the Plant tab)", "critical")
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
    colo.advance(hall)
    problems = issues(hall)
    devices = []
    for dev in hall["devices"]:
        status = device_status(hall, dev)
        mine = [i for i in problems if i["device"] == dev["id"]]
        health = ("off" if status == "no-power" else
                  "critical" if any(i["severity"] == "critical" for i in mine) else
                  "warning" if mine else "ok")
        entry = {k: dev[k] for k in ("id", "kind", "vendor", "model", "rack", "u", "height", "hostname", "os_ip",
                                     "bmc_ip", "power", "lid_open", "parts", "psu_needed", "drained", "diag",
                                     "racked", "identify")}
        entry.update(loto=dev.get("loto", False), change=dev.get("change", ""),
                     bmc_name=BMC_NAMES.get(dev["vendor"], "BMC"), services=dev.get("services"),
                     ports=list(dev.get("ports", {})))
        entry["sel"] = dev["sel"][-8:]
        entry.update(
            status=status, health=health, standby=standby(hall, dev), watts=_watts(hall, dev),
            bmc_reachable=bmc_up(hall, dev), psu_live=[p["id"] for p in dev["parts"] if p["kind"] == "psu" and psu_live(hall, dev, p)],
            cables=[{**c, "link": c["connected"] if c["type"] == "power" else link_up(hall, dev, c["id"])} for c in dev["cables"]],
            bmc_configured=not dev["bmc_ip"] or dev["bmc_addr"] == dev["bmc_ip"],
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
        "power_source": power_source(hall), "battery_s": int(hall["battery_s"]),
        "cooling_powered": hall["utility"] or generator_carrying(hall),
        "active_router": active_router(hall), "cmdb": hall["cmdb"][-30:],
        "orders": [{**o, "eta_seconds": max(0, round(o["eta"] - now()))} for o in hall["orders"]],
        "order_price": ORDER_PRICE, "ticking": needs_tick(hall), "colo": colo.view(hall),
        "part_numbers": {spare_key(d["vendor"], p["kind"], p["label"]): p["pn"]
                         for d in hall["devices"] for p in d["parts"] if p["kind"] in CONSUMABLES},
    }


def needs_tick(hall: dict) -> bool:
    """Something is on a timer, so the client should ask again soon."""
    return bool(not hall["utility"] or any(o for o in hall["orders"])
                or any(t["status"] in ("triage", "shipped") for t in hall["tickets"])
                or any(d.get("hot_since") is not None for d in hall["devices"]))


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
    "board-r760": lambda h: _break_part(h, "r760-01", "board0", "System board: voltage regulator fault, POST halted"),
    "rail-xe": lambda h: _break_part(h, "xe-02", "rail0", "Left rail: latch broken, chassis no longer locks"),
    "cma-hpe": lambda h: _break_part(h, "hpe-01", "cma0", "Cable management arm: hinge cracked, rear cables unsupported"),
    "nvswitch-dgx": lambda h: _break_part(h, "dgx-02", "nvswitch1", "NVSwitch 1: SXid 12028, NVLink fabric degraded"),
    "bmcmod-hpe": lambda h: _break_part(h, "hpe-01", "bmcmod0", "iLO management module: watchdog failure"),
    "heatsink-r760": lambda h: _break_part(h, "r760-02", "heatsink0", "CPU0 thermal trip: heatsink fins blocked and base warped"),
    "cable-bad": lambda h: _bad_cable(h, "dgx-02", "ib2"),
    "vol-lost": lambda h: _lose_volume(h, "datasets"),
    "wan-rtr01": lambda h: _unplug(h, "rtr-01", "wan0", "wan0: carrier circuit down, VRRP failed over to rtr-02"),
}


def _bad_cable(hall, did, cid):
    dev = find_device(hall, did)
    cable = find_cable(dev, cid)
    if cable["bad"] or not cable["connected"]:
        return False
    cable["bad"] = True
    log(dev, "warning", f"{cable['port']}: link down, symbol errors before the drop")
    return True


def _lose_volume(hall, name):
    nas = find_device(hall, "nas-01")
    if not any(v["name"] == name for v in nas["volumes"]):
        return False
    nas["volumes"] = [v for v in nas["volumes"] if v["name"] != name]
    log(nas, "critical", f"Volume {name} deleted by an automation account")
    return True


def inject(hall: dict, name: str) -> bool:
    if not FAULTS[name](hall):
        return False
    hall["seq"] += 1
    _settle(hall)
    return True


def _advance_power(hall: dict) -> None:
    """Drain or recharge the UPS batteries for the time since the last request."""
    moment = now()
    last, hall["power_at"] = hall["power_at"], moment
    if hall["utility"]:
        hall["battery_s"] = min(float(UPS_SECONDS), hall["battery_s"] + max(0.0, moment - last) / 2)
        return
    start = hall["outage_at"] + GEN_START_SECONDS if hall["generator_ok"] else float("inf")
    hall["battery_s"] = max(0.0, hall["battery_s"] - max(0.0, min(moment, start) - last))
    if moment > start:
        hall["battery_s"] = min(float(UPS_SECONDS), hall["battery_s"] + (moment - max(last, start)) / 2)


def advance(hall: dict) -> None:
    """Time-driven changes: batteries, heat, vendor approvals, shipments and parts orders."""
    _advance_power(hall)
    _settle(hall)
    for order in [o for o in hall["orders"] if now() >= o["eta"]]:
        hall["orders"].remove(order)
        hall["stock"][order["key"]] = hall["stock"].get(order["key"], 0) + 1
    for t in hall["tickets"]:
        if t["status"] == "triage" and now() >= t["approve_at"]:
            t["status"] = "shipped"
            t["history"] += [f"{PORTALS[t['vendor']]}: {VENDOR_REPLY[t['vendor']]} RMA approved",
                             "Replacement shipped (next-business-day, compressed to seconds in this trainer)"]
        if t["status"] == "shipped" and now() >= t["eta"]:
            t["status"] = "at-dock"
            t["history"].append("Carrier delivered the replacement to the loading dock")


VENDOR_REPLY = {
    "NVIDIA": "bug report log reviewed, fault matches the Xid and serial.",
    "Dell": "support collection reviewed, service tag entitled.",
    "HPE": "AHS log reviewed, warranty verified.",
    "AMD": "platform logs reviewed, RAS records confirm the failure.",
}


def _ticket_view(hall: dict, t: dict) -> dict:
    dev = find_device(hall, t["device"])
    part = find_part(dev, t["part"])
    done = {
        "diagnosed": True,
        "case": True,
        "received": t["status"] not in ("triage", "shipped", "at-dock"),
        "replaced": part["present"] and part["health"] == "ok" and part["serial"] != t["serial"],
        "verified": t["verified"],
        "returned": t["returned"],
        "closed": t["status"] == "closed",
    }
    dev_change = dev.get("change", "")
    waiting = t["status"] in ("triage", "shipped")
    return {**t, "eta_seconds": max(0, round(t["eta"] - now())) if waiting else 0, "steps": done, "change": dev_change}


# ── actions ──────────────────────────────────────────────────────────────────

def err(message: str) -> dict:
    return {"ok": False, "error": message}


def done(message: str, **extra) -> dict:
    return {"ok": True, "message": message, **extra}


def _take_boot_override(dev: dict) -> None:
    """A boot override applies to the next boot only, unless it was set as persistent (Redfish Once / Continuous)."""
    target = dev.get("bootdev")
    dev["booted_from"] = target or "disk"
    if target and not dev.get("boot_persistent"):
        dev.pop("bootdev")


# BIOS attributes the hall models, with the values each accepts. The names are the lab's own: real ones differ by vendor.
BIOS_ATTRIBUTES = {"BootMode": ("Uefi", "Bios"), "Sriov": ("Enabled", "Disabled"), "SmtMode": ("Enabled", "Disabled"),
                   "PowerProfile": ("Performance", "Balanced")}


def bios_of(dev: dict) -> dict:
    """The BIOS settings in force since the last boot."""
    return {**{name: values[0] for name, values in BIOS_ATTRIBUTES.items()}, **dev.get("bios", {})}


def secure_boot_on(dev: dict) -> bool:
    """Whether the running boot was a Secure Boot (it needs UEFI boot mode)."""
    return dev.get("secure_boot", True) and bios_of(dev)["BootMode"] == "Uefi"


def apply_pending_settings(dev: dict) -> None:
    """A boot applies what was staged through Redfish: BIOS settings and the Secure Boot switch."""
    if dev.get("bios_pending"):
        dev["bios"] = {**bios_of(dev), **dev.pop("bios_pending")}
    if "secure_boot_next" in dev:
        dev["secure_boot"] = dev.pop("secure_boot_next")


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
    was_on = dev["power"] == "on"
    if op == "off":
        dev["power"] = "off"
    else:
        if live_psus(hall, dev) < dev["psu_needed"]:
            return err(f"{dev['id']} needs {dev['psu_needed']} live PSUs to power on, has {live_psus(hall, dev)}")
        if dev.get("loto"):
            return err(f"{dev['id']} is locked out: remove the lockout tag before restoring power")
        if dev["lid_open"]:
            return err("Close the chassis lid before powering on (airflow interlock)")
        dev["power"] = "on"
        dev["if_down"] = []  # "ip link set ... down" does not survive a boot
        dev["addresses"], dev["ip_removed"] = {}, []  # nor do addresses added by hand
        dev["services"] = {n: True for n in dev.get("services", {})}  # enabled units come back
        if "ports" in dev:  # unsaved switch configuration is lost on reload
            dev["ports"] = {n: dict(p) for n, p in dev["startup"].items()}
        if op != "on" or not was_on:
            dev["booted_at"] = now()
            _take_boot_override(dev)
            apply_pending_settings(dev)
    log(dev, "info", f"Chassis power {op}")
    if op != "off" and boot_problem(dev):
        log(dev, "critical", f"POST failed: {boot_problem(dev)}")
    return done(f"{dev['id']}: power {op}{note}")


def _part_action(hall: dict, dev: dict, pid: str, op: str, spare: str = "") -> dict:
    part = find_part(dev, pid)
    if not part:
        return err(f"No part {pid} in {dev['id']}")
    if op not in ("remove", "install"):
        return err(f"Unknown part operation: {op}")
    if op == "remove" and not part["present"]:
        return err(f"{part['slot']} is already empty")
    if op == "install" and part["present"]:
        return err(f"{part['slot']} is already populated: remove the old part first")
    if part["kind"] == "rail":
        if dev["racked"]:
            return err(f"Take {dev['id']} out of the rack before changing its {part['slot'].lower()}")
    elif part["kind"] not in HOT_SWAP:
        if dev["power"] == "on":
            return err(f"{part['slot']} is not hot-swappable: power {dev['id']} off first")
        if standby(hall, dev):
            return err(f"{dev['id']} still has standby power: unplug all power cords first")
        if not dev["lid_open"]:
            return err("Open the chassis lid first")
        if not hall["esd"]:
            return err("Put on the ESD wrist strap before touching boards")
    if part["kind"] == "cpu":
        sink = find_part(dev, f"heatsink{pid[-1]}")
        if sink and sink["present"]:
            return err(f"Lift off {sink['slot']} (the CPU{pid[-1]} heatsink) first")
    if part["kind"] == "heatsink" and op == "install" and not find_part(dev, f"cpu{pid[-1]}")["present"]:
        return err(f"Fit CPU{pid[-1]} before its heatsink")
    shelf = spare_key(dev["vendor"], part["kind"], part["label"])
    if op == "remove":
        if part["kind"] == "psu" and find_cable(dev, pid)["connected"]:
            return err(f"Unplug the power cord from {part['slot']} first")
        cid = part["slot"]
        if part["kind"] in ("nic", "sfp") and _attached(hall, dev, cid):
            return err(f"Unplug the cable from {part['slot']} first")
        # The PSU lab's ticket is a pre-approved standard change, so its steps do not include a record.
        if dev.get("change") != "open" and hall.get("lab_faults") != ["psu-xe"]:
            return err(f"No open change record for {dev['id']}: open one before pulling a part")
        part["present"] = False
        if part["health"] == "ok":
            hall["stock"][shelf] = hall["stock"].get(shelf, 0) + 1
        else:
            hall["returns"].append({"serial": part["serial"], "kind": part["kind"], "vendor": dev["vendor"],
                                    "device": dev["id"], "part": pid, "label": part["label"]})
        log(dev, "warning", f"{part['slot']} removed")
    else:
        if spare and spare != shelf:
            vendor, kind, label = (spare.split(":", 2) + ["", ""])[:3]
            return err(f"Wrong part: {vendor} {label} ({part_number(vendor, kind, label)}) does not fit {dev['id']} "
                       f"{part['slot']}, which takes {dev['vendor']} {part['label']} ({part['pn']})")
        if hall["stock"].get(shelf, 0) < 1:
            others = [k.split(":", 2)[2] for k, n in hall["stock"].items()
                      if n > 0 and k.startswith(f"{dev['vendor']}:{part['kind']}:")]
            hint = f" The {', '.join(others)} on the shelf does not fit." if others else ""
            return err(f"No {dev['vendor']} spare for {part['slot']} ({part['label']}, {part['pn']}) in the parts store.{hint} "
                       f"Order it, or raise a case with {PORTALS[dev['vendor']]} and receive it at the dock")
        hall["stock"][shelf] -= 1
        hall["replaced"] += 1
        part.update(present=True, health="ok", serial=f"SP{hall['replaced']:05d}-{part['kind'].upper()}")
        log(dev, "info", f"{part['slot']} installed, serial {part['serial']}")
        hall["cmdb"] = (hall["cmdb"] + [{"device": dev["id"], "slot": part["slot"], "serial": part["serial"],
                                         "recorded": False}])[-60:]
        if part["kind"] == "board" and dev["bmc_ip"]:
            dev["bmc_addr"] = "0.0.0.0"  # a replacement board ships with an unconfigured BMC
            log(dev, "warning", "New system board: CPUs and DIMMs carried over, BMC network needs configuring")
        if part["kind"] == "drive" and dev["kind"] == "storage":
            dev["rebuild_until"] = now() + REBUILD_SECONDS
    _settle(hall)
    note = ""
    if part["kind"] == "board" and op == "install" and dev["bmc_ip"]:
        note = f" (CPUs and DIMMs moved across; set the BMC address {dev['bmc_ip']} once the OS is up)"
    return done(f"{dev['id']}: {part['slot']} {'removed' if op == 'remove' else 'installed'}{note}")


def _attached(hall: dict, dev: dict, port: str) -> bool:
    """Is a cable plugged into this adapter or transceiver?"""
    own = find_cable(dev, port)
    if own and own["connected"]:
        return True
    return any(c["connected"] and c["to"] == dev["id"] and c["to_port"] == port
               for d in hall["devices"] for c in d["cables"])


def _cable_error(hall: dict, dev: dict, cable: dict) -> str:
    """Why this cable cannot be plugged in right now, or ""."""
    if cable["type"] == "power" and dev.get("loto"):
        return f"{dev['id']} is locked out: remove the lockout tag first"
    if not dev["racked"]:
        return f"Put {dev['id']} back in the rack before cabling it"
    adapter = find_part(dev, cable["id"] if cable["type"] == "power" else f"nic-{cable['id']}")
    if adapter and not adapter["present"]:
        return f"Install {cable['port']} before plugging its cable"
    peer = find_device(hall, cable["to"])
    optic = peer and find_part(peer, f"sfp-{cable['to_port']}")
    if optic and not optic["present"]:
        return f"Install a transceiver in {peer['id']} {cable['to_port']} first"
    return ""


def _cable_action(hall: dict, dev: dict, cid: str, want: bool) -> dict:
    if cid == "all":
        wanted = [c for c in dev["cables"] if c["connected"] != want]
        if want:
            problem = next((p for p in (_cable_error(hall, dev, c) for c in wanted) if p), "")
            if problem:
                return err(problem)
        for cable in wanted:
            cable["connected"] = want
        word = "reconnected" if want else "labelled and unplugged"
        log(dev, "info" if want else "warning", f"All rear cables {word}")
        _settle(hall)
        return done(f"{dev['id']}: {len(wanted)} rear cables {word}")
    cable = find_cable(dev, cid)
    if not cable:
        return err("Unknown cable")
    if want:
        problem = _cable_error(hall, dev, cable)
        if problem:
            return err(problem)
    cable["connected"] = want
    log(dev, "info" if want else "warning", f"{cable['port']} cable {'connected' if want else 'unplugged'}")
    _settle(hall)
    return done(f"{dev['id']}: {cable['port']} cable {'connected' if want else 'unplugged'}")


def _repatch(hall: dict, dev: dict, cid: str, to: str, to_port: str) -> dict:
    """Move one end of a data cable to another switch port."""
    cable, peer = find_cable(dev, cid), find_device(hall, to)
    if not cable or cable["type"] == "power":
        return err("Only data cables can be re-patched")
    if not dev["racked"]:
        return err(f"Put {dev['id']} back in the rack before cabling it")
    if not peer or "ports" not in peer or to_port not in peer["ports"]:
        return err(f"No port {to_port} on {to}")
    if peer["id"] == dev["id"]:
        return err("A cable cannot loop back into the same switch")
    if (cable["type"] == "infiniband") != (to == "leaf-ib-01"):
        return err(f"A {cable['type']} cable does not fit {to} {to_port}: the connector and protocol differ")
    for other in hall["devices"]:
        if any(c is not cable and c["to"] == to and c["to_port"] == to_port and c["connected"] for c in other["cables"]):
            return err(f"{to} {to_port} already has a cable in it")
    optic = find_part(peer, f"sfp-{to_port}")
    if optic and not optic["present"]:
        return err(f"Install a transceiver in {to} {to_port} first")
    cable.update(to=to, to_port=to_port, connected=True)
    log(dev, "info", f"{cable['port']} patched to {to} {to_port}")
    return done(f"{dev['id']}: {cable['port']} now runs to {to} {to_port}")


def _replace_cable(hall: dict, dev: dict, cid: str) -> dict:
    cable = find_cable(dev, cid)
    if not cable or cable["type"] == "power":
        return err("Only data cables are stocked here")
    key = f"any:cable:{cable['type']}"
    if hall["stock"].get(key, 0) < 1:
        return err(f"No spare {cable['type']} cable in the store: order one")
    if cable["connected"]:
        return err(f"Unplug {cable['port']} before pulling the old cable")
    hall["stock"][key] -= 1
    cable["bad"] = False
    log(dev, "info", f"{cable['port']}: new {cable['type']} cable run and labelled")
    return done(f"{dev['id']}: new {cable['type']} cable run for {cable['port']}: plug it in")


def _order_action(hall: dict, key: str, wallet) -> dict:
    kind = (key.split(":") + [""])[1]
    known = key.startswith("any:cable:") and key.rsplit(":", 1)[1] in CABLE_TYPES or any(
        kind in CONSUMABLES and spare_key(d["vendor"], p["kind"], p["label"]) == key
        for d in hall["devices"] for p in d["parts"])
    if not known:
        return err("That part is not orderable: GPUs, boards, CPUs, memory and rails come only on an RMA")
    pending = sum(o["key"] == key for o in hall["orders"])
    if hall["stock"].get(key, 0) + pending >= STOCK_MAX:
        return err(f"The shelf is full for that part (maximum {STOCK_MAX})")
    price = ORDER_PRICE[kind]
    if wallet["coins"] < price:
        return err(f"That costs {price} coins and you have {int(wallet['coins'])}")
    wallet["coins"] -= price
    hall["orders"].append({"key": key, "eta": now() + ORDER_SECONDS})
    return done(f"Ordered for {price} coins: arrives in {ORDER_SECONDS} s")


def _rack_action(hall: dict, dev: dict, racked: bool) -> dict:
    if dev["kind"] not in RAILED:
        return err(f"{dev['id']} is a fixed-mount unit: it has no sliding rails")
    if racked == dev["racked"]:
        return err(f"{dev['id']} is already {'in the rack' if racked else 'out of the rack'}")
    if racked:
        broken = [p["slot"].lower() for p in dev["parts"]
                  if p["kind"] == "rail" and not (p["present"] and p["health"] == "ok")]
        if broken:
            return err(f"Cannot rack {dev['id']}: fit a good {' and '.join(broken)} first")
    else:
        if dev["power"] == "on":
            return err(f"Power {dev['id']} off before taking it out of the rack")
        if any(c["connected"] for c in dev["cables"]):
            return err(f"Unplug every rear cable of {dev['id']} first (power and data)")
    dev["racked"] = racked
    lift = " with the server lift (two-person load)" if dev["height"] >= 4 else ""
    log(dev, "info", f"Chassis {'racked and latched' if racked else 'taken out of the rack'}{lift}")
    return done(f"{dev['id']} {'racked and latched' if racked else 'taken out of the rack'}{lift}")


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
        # A failed part that has already been pulled is on the returns shelf: the case is raised against it.
        pulled = next((r for r in hall["returns"] if r["device"] == dev["id"] and r["part"] == part["id"]), None)
        if part["present"] and part["health"] == "ok" or not part["present"] and not pulled:
            return err(f"{PORTALS[vendor]} triage: no fault found on {part['slot']}. Diagnose before raising a case")
        if not dev["diag"] and part["present"]:
            return err(f"{PORTALS[vendor]} needs a support bundle: collect it first "
                       f"(panel button, or `diagbundle` on {dev['id']})")
        if any(t["device"] == dev["id"] and t["part"] == part["id"] and t["status"] != "closed" for t in hall["tickets"]):
            return err("There is already an open case for that part")
        tid = f"{vendor.upper()}-{len(hall['tickets']) + 41200}"
        hall["tickets"].append({
            "id": tid, "vendor": vendor, "device": dev["id"], "part": part["id"], "slot": part["slot"],
            "kind": part["kind"], "label": part["label"], "serial": pulled["serial"] if pulled and not part["present"] else part["serial"],
            "status": "triage", "approve_at": now() + TRIAGE_SECONDS, "eta": now() + SHIP_SECONDS,
            "verified": False, "returned": False,
            "history": ["Case opened with the failed part in hand (serial checked)" if not part["present"]
                        else "Case opened with support bundle attached"],
        })
        return done(f"Case {tid} opened: {PORTALS[vendor]} is reviewing it")
    ticket = next((t for t in hall["tickets"] if t["id"] == payload.get("ticket")), None)
    if not ticket:
        return err("Unknown case")
    dev = find_device(hall, ticket["device"])
    part = find_part(dev, ticket["part"])
    if ticket["status"] == "closed":
        return err("That case is already closed")
    if op == "receive":
        if ticket["status"] in ("triage", "shipped"):
            return err(f"The shipment has not arrived yet ({round(ticket['eta'] - now())} s)")
        if ticket["status"] != "at-dock":
            return err("Already received")
        shelf = spare_key(ticket["vendor"], ticket["kind"], ticket["label"])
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
        colo.ensure(hall)["coins"] += 400
        return done(f"Case {ticket['id']} closed (+100 points, +400 coins)", reward="ticket")
    return err(f"Unknown case operation: {op}")


def _plant_action(hall: dict, unit_id: str, on: bool) -> dict:
    if unit_id == "UTILITY":
        if on != hall["utility"]:
            hall["outage_at"] = None if on else now()
        hall["utility"] = on
    elif unit_id == "GENERATOR":
        if on and not hall["generator_ok"] and not hall["utility"]:
            hall["outage_at"] = now()  # a repaired generator goes through its start sequence again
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
    if action in ("aihall_power", "aihall_part", "aihall_cable", "aihall_lid", "aihall_diag", "aihall_rack", "aihall_bmc",
                  "aihall_loto", "aihall_change", "aihall_cmdb") and not dev:
        return err("Unknown device")
    if action == "aihall_power":
        return set_power(hall, dev, str(payload.get("op") or ""))
    if action == "aihall_part":
        return _part_action(hall, dev, str(payload.get("part") or ""), str(payload.get("op") or ""),
                            str(payload.get("spare") or ""))
    if action == "aihall_cable":
        if payload.get("op") == "replace":
            return _replace_cable(hall, dev, str(payload.get("cable") or ""))
        if payload.get("to"):
            result = _repatch(hall, dev, str(payload.get("cable") or ""), str(payload["to"]), str(payload.get("to_port") or ""))
            _settle(hall)
            return result
        return _cable_action(hall, dev, str(payload.get("cable") or ""), bool(payload.get("connected")))
    if action == "aihall_rack":
        return _rack_action(hall, dev, bool(payload.get("racked")))
    if action == "aihall_bmc":
        # The crash-cart route: firmware setup on the machine itself, so no working network is needed.
        if not dev["bmc_ip"]:
            return err(f"{dev['id']} has no BMC")
        if not standby(hall, dev):
            return err(f"{dev['id']} has no power at all: its BMC cannot be configured")
        dev["bmc_addr"] = dev["bmc_ip"]
        log(dev, "info", f"BMC address set to {dev['bmc_ip']} from the crash cart")
        return done(f"{dev['id']}: BMC address set to {dev['bmc_ip']}")
    if action == "aihall_loto":
        on = bool(payload.get("on"))
        if on and (dev["power"] == "on" or any(c["connected"] and c["type"] == "power" for c in dev["cables"])):
            return err("Power down and unplug every cord before hanging the lockout tag")
        dev["loto"] = on
        log(dev, "info", f"Lockout tag {'applied' if on else 'removed'}")
        return done(f"{dev['id']}: lockout tag {'applied' if on else 'removed'}")
    if action == "aihall_change":
        op = str(payload.get("op") or "")
        if op == "open":
            if dev.get("change") == "open":
                return err("A change record is already open for this device")
            dev["change"] = "open"
        elif op == "close":
            if dev.get("change") != "open":
                return err("There is no open change record for this device")
            if dev["power"] != "on" or dev["drained"] or not os_up(hall, dev):
                return err("Power the machine up and return it to service before closing the change")
            if any(c["device"] == dev["id"] and not c["recorded"] for c in hall["cmdb"]):
                return err("Record the new serial numbers in the CMDB first")
            dev["change"] = "closed"
        else:
            return err("Change operation must be open or close")
        log(dev, "info", f"Change record {'opened' if op == 'open' else 'closed'}")
        return done(f"{dev['id']}: change record {'opened' if op == 'open' else 'closed'}")
    if action == "aihall_cmdb":
        pending = [c for c in hall["cmdb"] if c["device"] == dev["id"] and not c["recorded"]]
        if not pending:
            return err("The CMDB already matches what is fitted")
        for c in pending:
            c["recorded"] = True
        return done(f"CMDB updated: {', '.join(c['slot'] + ' ' + c['serial'] for c in pending)}")
    if action == "aihall_order":
        return _order_action(hall, str(payload.get("key") or ""), colo.ensure(hall))
    if action.startswith("aihall_build_"):
        return colo.apply(hall, action[len("aihall_build_"):], payload)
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
        if "lab_faults" in hall:
            return err("This lab is graded: extra faults are switched off")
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
        editor = hall.pop("editor", None)
        return done("", output=out, host=host, **({"editor": editor} if editor else {}))
    if action == "aihall_write":
        from apps.vmware_sim import datacenter_host_os as host_os

        name, _, mode = str(payload.get("host") or "").partition("(")
        target = find_device(hall, name)
        if not target or target["kind"] not in ("gpu", "compute"):
            return err("There is no editor on that device")
        if not os_reachable(hall, target):
            return err(f"The session to {name} was lost: the file was not saved")
        content = str(payload.get("content") or "")
        if len(content) > host_os.MAX_FILE:
            return err("File is too large for this training host")
        problem = host_os.save(target, mode, str(payload.get("path") or ""), content)
        return err(problem) if problem else done(f"{name}: saved {payload.get('path')}")
    return err(f"Unknown action: {action}")


def apply(hall: dict, action: str, payload: dict) -> dict:
    if action == "aihall_reset":
        business = hall.get("colo")  # restarting the repair shift does not wipe the learner's own business
        faults = hall.get("lab_faults")
        hall.clear()
        if faults is None:
            hall.update(new_hall())
        else:  # a graded lab restarts from its own fault, business included
            hall.update(new_hall(faults))
            hall["lab_faults"], business = faults, None
        if business:
            hall["colo"] = business
        return done("Hall reset to the start of the shift")
    advance(hall)
    colo.advance(hall)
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
            colo.ensure(hall)["coins"] += 40 * len(earned)  # repair work is paid for
            result.setdefault("reward", "fix")
    return result


def ensure(state: dict) -> dict:
    """The session's hall, creating it (or replacing one saved by an older layout)."""
    hall = state.get("ai_hall_model")
    if not hall or hall.get("version") != VERSION:
        hall = state["ai_hall_model"] = new_hall()
    return hall

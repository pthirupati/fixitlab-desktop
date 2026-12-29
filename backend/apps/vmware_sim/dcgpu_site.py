"""A small deterministic model of an AI site: GPU servers (HGX, DGX, Dell, AMD Instinct), a GB300 NVL72-style rack, their
power, coolant, cabling, BMCs, jobs and CMDB. It backs the `dcgpu-*` platform and rack-scale labs (dcgpu_site_labs).

NOTHING HERE IS MEASURED. Part facts come from `gpu_fleet.catalog`, which says which are confirmed by vendor pages.
Temperatures, flows, power draw, firmware version strings, service procedures and BMC log wording are modelled, and the
order of a service procedure is a training simplification, not a vendor service manual.

Every change goes through `run`, which recomputes jobs and reconciles the CMDB, so the hardware view, the Linux view
(`site_shell`), the BMC log, metrics, alerts and the CMDB are all derived from one state.
"""
from __future__ import annotations

import re

from . import gpu_model as GM
from .gpu_fleet.amd import node as amd_node
from .gpu_fleet.catalog import AMD, NVIDIA, NVL72, PLATFORMS

HONESTY = ("No hardware exists behind this lab. Temperatures, power, coolant flow, firmware versions, BMC log text and service "
           "steps are computed from the lab state by a small model; do not use them to size, service or certify real equipment.")
LINKS = 18
HOT_C = 85.0
SUPPLY_C = 32.0      # modelled coolant supply temperature
INLET_C = 24.0       # modelled air inlet temperature
FLEET_FW = {"gpu": "1.4.2", "bmc": "3.2.0"}   # illustrative labels, not vendor release numbers
OLD_FW = {"gpu": "1.3.0", "bmc": "3.2.0"}
DRIVER = "575.57.08"

READONLY = ("site_status", "site_bmc_log", "site_metrics", "site_alerts", "site_cmdb", "site_shell", "site_scale")
MUTATING = ("site_drain", "site_undrain", "site_power", "site_loto", "site_slide", "site_coolant", "site_replace", "site_tag_rma",
            "site_flash", "site_validate", "site_leak_check", "site_imex", "site_requeue", "site_rack", "site_submit")


class Refused(Exception):
    pass


# ── building ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def serial(*parts) -> str:
    return GM.h("site", *parts)[:12].upper()


def new_site(slug: str) -> dict:
    return {"kind": "site", "slug": slug, "t": 1, "racks": {}, "assets": {}, "jobs": {}, "spares": {}, "rma": [], "cmdb": {},
            "changes": [], "evidence": []}


def add_rack(S: dict, rid: str, name: str, *, power_kw: float, cooling: str = "air", cooling_kw: float = 0.0, units: int = 42) -> None:
    S["racks"][rid] = {"id": rid, "name": name, "power_kw": power_kw, "cooling": cooling, "cooling_kw": cooling_kw or power_kw,
                       "units": units}


def _asset(S: dict, aid: str, kind: str, rack: str, u: int, **extra) -> dict:
    a = {"id": aid, "type": kind, "rack": rack, "u": u, "serial": serial(aid, "chassis"), "power": "on", "sched": "idle",
         "drain_reason": "", "drains": 0, "cycles": 0, "loto": False, "out": False, "gpus": [], "psus": [], "nics": [],
         "coolant": None, "fw": dict(FLEET_FW), "fw_pending": {}, "sel": [], "validated": 0, "last_hw_t": 0, "leak_checked": 0,
         "removed": [], **extra}
    S["assets"][aid] = a
    return a


def _gpus(aid: str, part: str, n: int, batch: str = "orig") -> list[dict]:
    return [{"idx": i, "part": part, "serial": serial(aid, batch, "gpu", i), "fault": None} for i in range(n)]


def add_server(S: dict, aid: str, platform: str, rack: str, u: int) -> dict:
    p = PLATFORMS[platform]
    fitted = p["psus"][0]
    a = _asset(S, aid, "server", rack, u, platform=platform, ip=f"10.50.1.{10 + len(S['assets'])}")
    a["gpus"] = _gpus(aid, p["gpu"], p["gpus"])
    a["psus"] = [{"id": i + 1, "ok": True, "serial": serial(aid, "psu", i)} for i in range(fitted)]
    a["nics"] = [{"id": f"ib{i}", "link": "ok", "cable": serial(aid, "cable", i)} for i in range(p["nics"])]
    if p["cooling"] == "liquid":
        a["coolant"] = {"connected": True, "seated": True, "leak": False}
    return a


def add_nvl72(S: dict, rid: str) -> None:
    add_rack(S, rid, "GB300 NVL72", power_kw=NVL72["max_kw"], cooling="liquid", cooling_kw=NVL72["max_kw"], units=48)
    ips = [f"10.60.0.{i + 1}" for i in range(NVL72["compute_trays"])]
    for i in range(NVL72["compute_trays"]):
        aid = f"ct{i + 1:02d}"
        a = _asset(S, aid, "compute_tray", rid, 10 + i, platform="gb300-tray", ip=ips[i])
        a["gpus"] = _gpus(aid, "gb300-288", NVL72["gpus_per_tray"])
        a["nics"] = [{"id": f"ib{k}", "link": "ok", "cable": serial(aid, "cable", k)} for k in range(4)]
        a["coolant"] = {"connected": True, "seated": True, "leak": False}
        a["imex"] = {"active": True, "nodes": list(ips)}
    for i in range(NVL72["switch_trays"]):
        _asset(S, f"sw{i + 1:02d}", "switch_tray", rid, 30 + i, failed=False, coolant={"connected": True, "seated": True, "leak": False})
    for i in range(NVL72["power_shelves"]):
        a = _asset(S, f"shelf{i + 1}", "power_shelf", rid, 1 + i)
        a["psus"] = [{"id": k + 1, "ok": True, "serial": serial(a["id"], "psu", k)} for k in range(NVL72["psus_per_shelf"])]
    _asset(S, f"cdu-{rid}", "cdu", rid, 0, pumps=[{"id": 1, "ok": True, "serial": serial(rid, "pump", 1)},
                                                   {"id": 2, "ok": True, "serial": serial(rid, "pump", 2)}])


def add_job(S: dict, jid: str, name: str, assets: list[str], *, nvlink: bool = False, prod: bool = True) -> dict:
    S["jobs"][jid] = {"id": jid, "name": name, "assets": list(assets), "nvlink": nvlink, "prod": prod, "state": "RUNNING",
                      "reason": "", "requeues": 0}
    return S["jobs"][jid]


def event(S: dict, a: dict, sev: str, msg: str) -> None:
    a["sel"] = (a["sel"] + [{"t": S["t"], "sev": sev, "msg": msg}])[-60:]


def finish_setup(S: dict) -> None:
    refresh(S)
    S["cmdb"] = inventory(S)
    S["changes"] = []


# ── derived state ───────────────────────────────────────────────────────────────────────────────────────────────────────
def gpu_spec(part: str) -> tuple[str, float, float]:
    """(vendor, board power W, idle W) of a GPU part."""
    if part in AMD:
        return "amd", float(AMD[part]["tbp_w"]), 90.0
    return "nvidia", float(NVIDIA[part]["pl_def"]), float(NVIDIA[part]["idle_w"])


def vendor_of(a: dict) -> str:
    return gpu_spec(a["gpus"][0]["part"])[0] if a["gpus"] else ""


def up(a: dict) -> bool:
    return a["power"] == "on" and not a["out"]


def cdu_of(S: dict, rid: str) -> dict | None:
    return S["assets"].get(f"cdu-{rid}")


def flow_factor(S: dict, a: dict) -> float:
    """1.0 is design coolant flow."""
    f = 1.0
    cdu = cdu_of(S, a["rack"])
    if cdu:
        f = sum(p["ok"] for p in cdu["pumps"]) / len(cdu["pumps"])
    c = a["coolant"]
    if c is not None:
        if not c["connected"]:
            return 0.0
        if not c["seated"]:
            f = min(f, 0.4)
    return f


def jobs_on(S: dict, aid: str, running: bool = True) -> list[dict]:
    return [j for j in S["jobs"].values() if aid in j["assets"] and (not running or j["state"] == "RUNNING")]


def gpu_power(S: dict, a: dict, g: dict) -> float:
    if not up(a) or g["fault"] == "lost":
        return 0.0
    _, tdp, idle = gpu_spec(g["part"])
    return round(tdp * 0.92 if jobs_on(S, a["id"]) else idle, 1)


def gpu_temp(S: dict, a: dict, g: dict) -> float:
    _, tdp, _ = gpu_spec(g["part"])
    load = gpu_power(S, a, g) / tdp
    if a["coolant"] is not None:
        return round(SUPPLY_C + 30 * load / max(flow_factor(S, a), 0.2), 1) if up(a) else SUPPLY_C
    return round(INLET_C + 40 * load, 1)


def failed_switches(S: dict, rid: str) -> int:
    return sum(1 for a in S["assets"].values() if a["rack"] == rid and a["type"] == "switch_tray" and (a["failed"] or not up(a)))


def active_links(S: dict, a: dict) -> int:
    if a["type"] == "compute_tray":
        return LINKS - NVL72["asics_per_switch_tray"] * failed_switches(S, a["rack"])
    return LINKS


def asset_kw(S: dict, a: dict) -> float:
    if a["type"] not in ("server", "compute_tray"):
        return 0.0
    if not up(a):
        return 0.0 if a["loto"] or a["out"] else 0.1
    base = 2.0 if a["type"] == "server" else 1.2
    return round(base + sum(gpu_power(S, a, g) for g in a["gpus"]) / 1000.0, 2)


def shelf_capacity_kw(S: dict, rid: str) -> float:
    return round(sum(NVL72["psu_kw"] * sum(p["ok"] for p in a["psus"]) for a in S["assets"].values()
                     if a["rack"] == rid and a["type"] == "power_shelf" and up(a)), 1)


def rack_view(S: dict, rid: str) -> dict:
    r = S["racks"][rid]
    mine = [a for a in S["assets"].values() if a["rack"] == rid]
    load = round(sum(asset_kw(S, a) for a in mine), 2)
    fitted = round(sum(PLATFORMS[a["platform"]]["max_kw"] for a in mine if a["type"] == "server"), 2)
    shelves = any(a["type"] == "power_shelf" for a in mine)
    limit = min(r["power_kw"], shelf_capacity_kw(S, rid)) if shelves else r["power_kw"]
    return {"id": rid, "name": r["name"], "load_kw": load, "power_kw": limit, "nameplate_kw": fitted, "cooling": r["cooling"],
            "cooling_kw": r["cooling_kw"], "over_power": load > limit or fitted > r["power_kw"],
            "over_cooling": load > r["cooling_kw"] or fitted > r["cooling_kw"]}


def rank(a: dict) -> int:
    return int(a["id"][2:]) if a["type"] == "compute_tray" else 0


def imex_ok(S: dict, a: dict) -> bool:
    """This tray's daemon runs and its node list names every tray of the rack at its current address."""
    if a["type"] != "compute_tray" or not up(a):
        return False
    want = [x["ip"] for x in S["assets"].values() if x["type"] == "compute_tray" and x["rack"] == a["rack"]]
    return a["imex"]["active"] and a["imex"]["nodes"] == want


def problems(S: dict, a: dict) -> list[tuple[str, str, str]]:
    """(severity, kind, text) for everything wrong with one asset."""
    out: list[tuple[str, str, str]] = []
    if a["out"]:
        return [("warning", "removed", f"{a['id']} is pulled out of the rack")]
    if a["power"] != "on":
        out.append(("warning", "power_off", f"{a['id']} is powered off"))
    for g in a["gpus"]:
        if g["fault"] == "lost":
            out.append(("critical", "gpu_lost", f"GPU{g['idx']} is not on the PCIe bus"))
        elif g["fault"] == "memory":
            out.append(("critical", "gpu_memory", f"GPU{g['idx']} memory error that a reset does not clear"))
        elif up(a) and gpu_temp(S, a, g) > HOT_C:
            out.append(("warning", "thermal", f"GPU{g['idx']} at {gpu_temp(S, a, g)} C"))
    for p in a["psus"]:
        if not p["ok"]:
            out.append(("warning", "psu", f"PSU{p['id']} failed: redundancy reduced"))
    for n in a["nics"]:
        if n["link"] != "ok":
            out.append(("critical" if jobs_on(S, a["id"], False) else "warning", "link", f"{n['id']} link down"))
    c = a["coolant"]
    if c is not None:
        if c["leak"]:
            out.append(("critical", "leak", "leak sensor wet"))
        if not c["connected"]:
            out.append(("warning", "coolant", "coolant quick disconnects open"))
        elif not c["seated"]:
            out.append(("critical", "coolant", "coolant flow low at this unit"))
    if a["type"] == "switch_tray" and a["failed"]:
        out.append(("critical", "switch", "NVLink switch tray failed"))
    if a["type"] == "cdu":
        out += [("critical", "pump", f"coolant pump {p['id']} failed") for p in a["pumps"] if not p["ok"]]
    if a["type"] == "compute_tray" and up(a) and not imex_ok(S, a):
        out.append(("critical", "imex", "nvidia-imex is not forming the rack domain on this tray"))
    for comp, want in FLEET_FW.items():
        if a["fw"][comp] != want:
            out.append(("warning", "firmware", f"{comp} firmware {a['fw'][comp]} is behind the baseline {want}"))
    return out


def blocked(S: dict, j: dict) -> str:
    """Why a job cannot run on its assets, or ''."""
    for aid in j["assets"]:
        a = S["assets"][aid]
        if not up(a):
            return f"{aid} is not powered on"
        for _, kind, text in problems(S, a):
            if kind in ("gpu_lost", "gpu_memory", "leak"):
                return f"{aid}: {text}"
            if kind == "link" and len(j["assets"]) > 1:
                return f"{aid}: network error in the collective, {text}"
        if a["type"] == "compute_tray" and len(j["assets"]) > 1 and not imex_ok(S, a):
            return f"{aid}: cross-node NVLink memory unavailable (IMEX domain incomplete)"
    return ""


def refresh(S: dict) -> None:
    for j in S["jobs"].values():
        why = blocked(S, j)
        if j["state"] == "RUNNING" and why:
            j["state"], j["reason"] = "FAILED", why
        elif j["state"] == "PENDING" and not why and all(S["assets"][x]["sched"] != "drain" for x in j["assets"]):
            j["state"], j["reason"] = "RUNNING", ""


def throughput(S: dict, jid: str) -> float:
    """Share of nominal speed: a synchronous job runs at its slowest GPU and narrowest link."""
    j = S["jobs"][jid]
    if j["state"] != "RUNNING":
        return 0.0
    f = 1.0
    for aid in j["assets"]:
        a = S["assets"][aid]
        f = min(f, active_links(S, a) / LINKS if j["nvlink"] else 1.0)
        for g in a["gpus"]:
            t = gpu_temp(S, a, g)
            if t > HOT_C:
                f = min(f, max(0.5, 1 - 0.03 * (t - HOT_C)))
    return round(f, 3)


def alerts(S: dict) -> list[dict]:
    out = [{"severity": sev, "asset": a["id"], "kind": kind, "text": text}
           for a in S["assets"].values() for sev, kind, text in problems(S, a) if kind != "removed"]
    for rid in S["racks"]:
        v = rack_view(S, rid)
        if v["over_power"]:
            out.append({"severity": "critical", "asset": rid, "kind": "rack_power",
                        "text": f"rack power budget exceeded (load {v['load_kw']} kW, nameplate {v['nameplate_kw']} kW, limit {v['power_kw']} kW)"})
        if v["over_cooling"]:
            out.append({"severity": "critical", "asset": rid, "kind": "rack_cooling", "text": f"rack cooling budget exceeded ({v['cooling_kw']} kW)"})
    out += [{"severity": "critical", "asset": j["id"], "kind": "job", "text": f"{j['name']} failed: {j['reason']}"}
            for j in S["jobs"].values() if j["state"] == "FAILED"]
    return out


# ── CMDB ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def inventory(S: dict) -> dict:
    """What is physically where, by serial number."""
    out: dict[str, dict] = {}

    def put(sn, kind, a, slot, status, fw=""):
        out[sn] = {"serial": sn, "kind": kind, "asset": a["id"], "slot": slot, "location": f"{a['rack']}/U{a['u']}",
                   "status": status, "firmware": fw}

    for a in S["assets"].values():
        status = ("removed" if a["out"] else "maintenance" if a["sched"] == "drain" else "powered_off" if a["power"] != "on"
                  else "in_service")
        put(a["serial"], a["type"], a, "chassis", status, a["fw"]["bmc"])
        for g in a["gpus"]:
            put(g["serial"], "gpu", a, f"GPU{g['idx']}", "faulty" if g["fault"] else status, a["fw"]["gpu"])
        for p in a["psus"]:
            put(p["serial"], "psu", a, f"PSU{p['id']}", status if p["ok"] else "faulty")
        for n in a["nics"]:
            put(n["cable"], "cable", a, n["id"], "faulty" if n["link"] == "bad" else status)
        for p in a.get("pumps", []):
            put(p["serial"], "pump", a, f"pump{p['id']}", status if p["ok"] else "faulty")
    for r in S["rma"]:
        out[r["serial"]] = {"serial": r["serial"], "kind": r["kind"], "asset": r["from"], "slot": r["slot"], "location": "RMA cage",
                            "status": "rma", "firmware": ""}
    return out


def cmdb_sync(S: dict, action: str) -> None:
    now = inventory(S)
    for sn in S["cmdb"]:
        if sn not in now:  # pulled and not yet tagged for return
            now[sn] = {**S["cmdb"][sn], "status": "removed", "location": "bench"}
    for sn, rec in now.items():
        old = S["cmdb"].get(sn)
        fields = [k for k in ("asset", "location", "status", "firmware") if old is None or old[k] != rec[k]]
        for k in fields if old else ["record"]:
            S["changes"].append({"t": S["t"], "action": action, "serial": sn, "kind": rec["kind"], "asset": rec["asset"],
                                 "field": k, "from": old[k] if old else "", "to": rec[k] if old else rec["status"]})
    del S["changes"][:-600]
    S["cmdb"] = now


# ── Linux, BMC and monitoring views ─────────────────────────────────────────────────────────────────────────────────────
def linux_node(S: dict, a: dict) -> dict:
    """The server as the shared GPU command model sees it, rebuilt from the site state on every call."""
    from . import gpu_world  # noqa: F401  (registers the node commands)
    part, vendor = a["gpus"][0]["part"], vendor_of(a)
    if vendor == "amd":
        N = GM.new_node(S["slug"], gpus=0, hostname=a["id"])
        N["fleet"] = amd_node.new_node(part)
        N["drv"].update(kmod=None, lib="", modules=["amdgpu"])
        for card, g in zip(N["fleet"]["gpus"], a["gpus"]):
            card["present"] = g["fault"] != "lost"
        return N
    N = GM.new_node(S["slug"], sku=part, gpus=len(a["gpus"]), hostname=a["id"], driver=DRIVER)
    N["nvswitch"] = bool(NVIDIA[part]["nvswitch"])
    if N["nvswitch"]:
        GM.svc_add(N, "nvidia-fabricmanager", active=True, desc="NVIDIA fabric manager service")
    busy = jobs_on(S, a["id"])
    for n, g in zip(N["gpus"], a["gpus"]):
        n["off_bus"] = g["fault"] == "lost"
        n["links_up"] = active_links(S, a)
        if active_links(S, a) < LINKS:
            n["links_down"] = list(range(active_links(S, a), LINKS))
        if g["fault"] == "memory":
            n["remap"] = {"cor": 0, "unc": 8, "pending": False, "failed": True}
            n["ecc_c"]["vol_dbe"] = 2
        if busy and not n["off_bus"]:
            GM.add_proc(N, "mlops", busy[0]["name"], busy[0]["name"], g["idx"], int(NVIDIA[part]["mem"] * 0.8), 97)
        draw = GM.view(N, n)["draw"]
        n["k"] = (gpu_temp(S, a, g) - 33) / draw if draw else n["k"]
        if g["fault"] == "lost":
            N["kernlog"].append(f"[  912.114020] NVRM: Xid (PCI:{n['bus'][4:12].lower()}): 79, GPU has fallen off the bus.")
        elif g["fault"] == "memory":
            N["kernlog"].append(f"[  913.004511] NVRM: Xid (PCI:{n['bus'][4:12].lower()}): 64, row remapping failure")
    return N


_READ_ONLY_COMMANDS = {
    "nvidia": (r"nvidia-smi( -L| -q( -i \d+)?( -d [A-Za-z_,]+)?| -i \d+| topo -m| nvlink (--status|-s)( -i \d+)?"
               r"| --query-(gpu|remapped-rows)=[\w.,]+( -i \d+)? --format=[\w,]+)?", r"lspci", r"dmesg"),
    "amd": (r"amd-smi( list| static( -[\w-]+)*| xgmi( -l)?| topology| partition| bad-pages| version| metric -l)?",
            r"rocm-smi( --show\w+)?", r"rocminfo", r"lspci", r"dmesg"),
}


def _ib_stat(a: dict) -> str:
    out = []
    for n in a["nics"]:
        ok = n["link"] == "ok"
        out += [f"CA 'mlx5_{n['id'][2:]}'", "\tPort 1:", f"\t\tState: {'Active' if ok else 'Down'}",
                f"\t\tPhysical state: {'LinkUp' if ok else 'Disabled' if n['link'] == 'unseated' else 'Polling'}",
                f"\t\tRate: {400 if ok else 10}", "\t\tLink layer: InfiniBand"]
    return "\n".join(out)


def _imex_status(S: dict, a: dict) -> str:
    if not a["imex"]["active"]:
        return "nvidia-imex-ctl: cannot reach the local nvidia-imex daemon (is the service running?)"
    trays = [x for x in S["assets"].values() if x["type"] == "compute_tray" and x["rack"] == a["rack"]]
    rows = ["IMEX domain status (lab layout)", "Node  Address      State"]
    for i, t in enumerate(trays):
        listed = t["ip"] in a["imex"]["nodes"]
        state = "C (connected)" if listed and up(t) and t["imex"]["active"] and t["ip"] in t["imex"]["nodes"] else "not connected"
        rows.append(f"{i:<6}{t['ip']:<13}{state}")
    stale = [ip for ip in a["imex"]["nodes"] if ip not in [t["ip"] for t in trays]]
    rows += [f"-     {ip:<13}unreachable (no such tray)" for ip in stale]
    rows.append(f"Domain: {'UP' if all(imex_ok(S, t) for t in trays) else 'DEGRADED'}")
    return "\n".join(rows)


def _idrac(S: dict, a: dict, line: str) -> str:
    if line == "racadm getsel":
        if not a["sel"]:
            return "No records in the System Event Log."
        return "\n".join(f"Record:      {i}\nSeverity:    {e['sev']}\nDescription: {e['msg']}\n-------------" for i, e in enumerate(a["sel"], 1))
    good = sum(p["ok"] for p in a["psus"])
    full = good == len(a["psus"])
    return "\n".join(["Sensor Type : POWER"] + [f"PS{p['id']} Status    {'Present' if p['ok'] else 'Failed'}    {'Ok' if p['ok'] else 'Critical'}" for p in a["psus"]]
                     + [f"PS Redundancy  {'Fully Redundant' if full else 'Redundancy Lost'}"])


def shell(S: dict, a: dict, line: str) -> str:
    line = " ".join(line.split())
    if a["type"] not in ("server", "compute_tray"):
        raise Refused(f"{a['id']} has no Linux shell: use its BMC log")
    if line.startswith("racadm "):  # the BMC answers even when the host is off
        if not PLATFORMS[a["platform"]]["bmc"].startswith("iDRAC"):
            raise Refused(f"racadm is Dell iDRAC tooling; {a['id']} has a {PLATFORMS[a['platform']]['bmc']} (use its BMC log)")
        if line not in ("racadm getsel", "racadm getsensorinfo"):
            raise Refused("only racadm getsel and racadm getsensorinfo are modelled here")
        return _idrac(S, a, line)
    if not up(a):
        return f"ssh: connect to host {a['ip']} port 22: No route to host"
    vendor = vendor_of(a)
    if line == "ibstat":
        return _ib_stat(a)
    if a["type"] == "compute_tray" and line == "nvidia-imex-ctl -N":
        return _imex_status(S, a)
    if a["type"] == "compute_tray" and line == "cat /etc/nvidia-imex/nodes_config.cfg":
        return "\n".join(a["imex"]["nodes"])
    if a["type"] == "compute_tray" and line == "systemctl status nvidia-imex":
        return f"nvidia-imex.service\n     Active: {'active (running)' if a['imex']['active'] else 'inactive (dead)'}"
    first, *pipes = [x.strip() for x in line.split("|")]
    if re.search(r"[;&<>`$]", line) or any(p.split(" ")[0] not in ("grep", "wc", "head", "tail") for p in pipes) \
            or not any(re.fullmatch(p, first) for p in _READ_ONLY_COMMANDS[vendor]):
        other = ("nvidia-smi", "amd-smi", "rocm-smi", "rocminfo")
        if first.split(" ")[0] in other and first.split(" ")[0].startswith("nvidia") != (vendor == "nvidia"):
            return f"bash: {first.split(' ')[0]}: command not found"
        raise Refused(f"not available in this read-only server view: {line}")
    from . import gpu_shell as sh
    return sh.run_line(linux_node(S, a), line, record=False)["out"]


def metrics(S: dict, a: dict) -> str:
    if a["type"] not in ("server", "compute_tray"):
        return "\n".join(f"{x['kind']}{{asset=\"{a['id']}\"}} 1" for x in alerts(S) if x["asset"] == a["id"]) or f"healthy{{asset=\"{a['id']}\"}} 1"
    if not up(a):
        return f"up{{instance=\"{a['id']}\"}} 0"
    amd = vendor_of(a) == "amd"
    names = (("gpu_edge_temperature", "gpu_average_package_power", "gpu_gfx_activity") if amd else
             ("DCGM_FI_DEV_GPU_TEMP", "DCGM_FI_DEV_POWER_USAGE", "DCGM_FI_DEV_GPU_UTIL"))
    out = [f"up{{instance=\"{a['id']}\"}} 1"]
    for g in a["gpus"]:
        if g["fault"] == "lost":
            continue
        values = (gpu_temp(S, a, g), gpu_power(S, a, g), 97 if jobs_on(S, a["id"]) else 0)
        out += [f"{name}{{gpu=\"{g['idx']}\",Hostname=\"{a['id']}\"}} {v}" for name, v in zip(names, values)]
    return "\n".join(out)


def bmc_log(a: dict) -> str:
    return "\n".join(f"{i:>3} | {e['sev']:<8} | {e['msg']}" for i, e in enumerate(a["sel"], 1)) or "BMC event log is empty"


# ── actions ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _asset_arg(S: dict, p: dict) -> dict:
    a = S["assets"].get(str(p.get("asset") or ""))
    if a is None:
        raise Refused("unknown asset")
    return a


def _need_idle(S: dict, a: dict) -> None:
    busy = jobs_on(S, a["id"])
    if busy:
        raise Refused(f"{a['id']} is running {', '.join(j['id'] for j in busy)}: drain it first")


def _need_service_state(a: dict) -> None:
    if a["power"] != "off" or not a["loto"]:
        raise Refused(f"{a['id']} must be powered off with the lockout tag applied")


def _changed(S: dict, a: dict) -> None:
    a["last_hw_t"], a["validated"] = S["t"], 0


def _take_spare(S: dict, kind: str) -> dict:
    pool = S["spares"].get(kind) or []
    if not pool:
        raise Refused(f"no spare {kind} in stock")
    return pool.pop(0)


def _power(S, a, p):
    op = str(p.get("op") or "")
    if a["type"] not in ("server", "compute_tray"):
        raise Refused("only servers and compute trays have a power action here")
    if op not in ("off", "on", "cycle"):
        raise Refused("op must be off, on or cycle")
    if op in ("off", "cycle") and a["sched"] != "drain":
        raise Refused(f"drain {a['id']} before powering it {op}")
    if op == "on":
        if a["power"] == "on":
            raise Refused(f"{a['id']} is already on")
        if a["loto"] or a["out"]:
            raise Refused("remove the lockout tag and seat the unit first")
        if a["coolant"] is not None and not a["coolant"]["connected"]:
            raise Refused("connect the coolant before powering on a liquid-cooled unit")
        if a["coolant"] is not None and a["coolant"]["leak"]:
            raise Refused("the leak sensor is wet: do not power this unit")
    if op == "cycle" and a["power"] != "on":
        raise Refused(f"{a['id']} is off: power it on")
    a["power"] = "off" if op == "off" else "on"
    if op != "off":
        a["cycles"] += 1
        a["fw"].update(a["fw_pending"])
        a["fw_pending"] = {}
        for g in a["gpus"]:
            if g["fault"] == "lost" and g.get("cause") == "transient":
                g["fault"] = None
        if a["type"] == "compute_tray":
            a["imex"]["active"] = bool(a["imex"]["nodes"])
        _changed(S, a)
    event(S, a, "info", f"chassis power {op}")
    return f"{a['id']}: power {op}"


def _replace(S, a, p):
    part = str(p.get("part") or "")
    slot = str(p.get("slot") or "")
    if part == "psu":
        u = next((x for x in a["psus"] if str(x["id"]) == slot), None)
        if u is None:
            raise Refused("no such PSU slot")
        if u["ok"]:
            raise Refused(f"PSU{slot} is healthy: pulling it would only reduce redundancy")
        spare = _take_spare(S, "psu")
        a["removed"].append({"kind": "psu", "serial": u["serial"], "slot": f"PSU{slot}", "from": a["id"]})
        u.update(ok=True, serial=spare["serial"])
        event(S, a, "info", f"PSU{slot} replaced (hot swap), power supply redundancy restored")
        return f"PSU{slot} of {a['id']} replaced"
    if part == "cable":
        n = next((x for x in a["nics"] if x["id"] == slot), None)
        if n is None:
            raise Refused("no such port")
        spare = _take_spare(S, "cable")
        a["removed"].append({"kind": "cable", "serial": n["cable"], "slot": slot, "from": a["id"]})
        n.update(link="ok", cable=spare["serial"])
        _changed(S, a)
        event(S, a, "info", f"{slot} cable replaced, link up")
        return f"new cable run to {a['id']} {slot}"
    if part == "pump":
        u = next((x for x in a.get("pumps", []) if str(x["id"]) == slot), None)
        if u is None or u["ok"]:
            raise Refused("pick the failed pump of the CDU")
        spare = _take_spare(S, "pump")
        a["removed"].append({"kind": "pump", "serial": u["serial"], "slot": f"pump{slot}", "from": a["id"]})
        u.update(ok=True, serial=spare["serial"])
        event(S, a, "info", f"pump {slot} replaced, coolant flow restored")
        return f"pump {slot} replaced"
    if part == "switch_tray":
        if a["type"] != "switch_tray" or not a["failed"]:
            raise Refused("pick the failed NVLink switch tray")
        busy = [j["id"] for j in S["jobs"].values() if j["state"] == "RUNNING" and any(S["assets"][x]["rack"] == a["rack"] for x in j["assets"])]
        if busy:
            raise Refused(f"jobs {', '.join(busy)} use this NVLink domain: drain their trays first (lab policy)")
        spare = _take_spare(S, "switch_tray")
        a["removed"].append({"kind": "switch_tray", "serial": a["serial"], "slot": "chassis", "from": a["id"]})
        a.update(serial=spare["serial"], failed=False, fw=dict(spare["fw"]))
        _changed(S, a)
        event(S, a, "info", "NVLink switch tray replaced")
        return f"{a['id']} replaced"
    if part == "gpu_baseboard":
        if a["type"] != "server":
            raise Refused("GPU baseboards are replaced in servers; a rack compute tray is replaced whole")
        _need_service_state(a)
        spare = _take_spare(S, "gpu_baseboard")
        for g in a["gpus"]:
            a["removed"].append({"kind": "gpu", "serial": g["serial"], "slot": f"GPU{g['idx']}", "from": a["id"]})
        a["gpus"] = _gpus(a["id"], a["gpus"][0]["part"], len(a["gpus"]), spare["serial"])
        a["fw"]["gpu"] = spare["fw"]["gpu"]
        _changed(S, a)
        event(S, a, "info", "GPU baseboard replaced")
        return f"GPU baseboard of {a['id']} replaced"
    if part == "tray":
        if a["type"] != "compute_tray":
            raise Refused("pick a compute tray")
        _need_service_state(a)
        if not a["out"]:
            raise Refused("pull the tray out of the rack first")
        spare = _take_spare(S, "compute_tray")
        a["removed"].append({"kind": "compute_tray", "serial": a["serial"], "slot": "chassis", "from": a["id"]})
        for g in a["gpus"]:
            a["removed"].append({"kind": "gpu", "serial": g["serial"], "slot": f"GPU{g['idx']}", "from": a["id"]})
        a.update(serial=spare["serial"], fw=dict(spare["fw"]), fw_pending={})
        a["gpus"] = _gpus(a["id"], "gb300-288", len(a["gpus"]), spare["serial"])
        a["coolant"] = {"connected": False, "seated": True, "leak": False}
        a["imex"] = {"active": False, "nodes": []}  # a new tray has no domain list yet
        _changed(S, a)
        event(S, a, "info", "compute tray replaced")
        return f"new tray fitted in {a['id']}"
    raise Refused("part must be psu, cable, pump, switch_tray, gpu_baseboard or tray")


def _drain(S, a, p):
    reason = str(p.get("reason") or "").strip()
    if a["type"] not in ("server", "compute_tray"):
        raise Refused("only servers and compute trays are drained")
    if not reason:
        raise Refused("a drain needs a reason")
    a["sched"], a["drain_reason"] = "drain", reason[:120]
    a["drains"] += 1
    for j in jobs_on(S, a["id"]):
        j["state"], j["reason"] = "FAILED", f"stopped by the drain of {a['id']}"
    event(S, a, "info", f"drained: {reason[:80]}")
    return f"{a['id']} drained"


def _undrain(S, a, p):
    if a["sched"] != "drain":
        raise Refused(f"{a['id']} is not drained")
    if not up(a):
        raise Refused("power the unit on first")
    if a["validated"] <= 0 or a["validated"] < a["last_hw_t"]:
        raise Refused("run validation (passing) after the last hardware change first")
    a["sched"], a["drain_reason"] = "idle", ""
    return f"{a['id']} returned to service"


def _validate(S, a, p):
    if a["type"] not in ("server", "compute_tray"):
        raise Refused("validation runs on servers and compute trays")
    if not up(a):
        raise Refused("the unit is not powered on")
    _need_idle(S, a)
    fails = [text for _, kind, text in problems(S, a) if kind not in ("psu",)]
    if a["type"] == "compute_tray" and active_links(S, a) < LINKS:
        fails.append(f"only {active_links(S, a)} of {LINKS} NVLink links are active")
    tool = "rvs" if vendor_of(a) == "amd" else "dcgmi diag -r 3"
    if fails:
        event(S, a, "warning", f"{tool} failed: {fails[0]}")
        return f"{tool} FAILED\n" + "\n".join(f"- {x}" for x in fails)
    a["validated"] = S["t"]
    event(S, a, "info", f"{tool} passed")
    return f"{tool} passed (modelled result)"


def _imex(S, a, p):
    if a["type"] != "compute_tray" or not up(a):
        raise Refused("pick a powered compute tray")
    op = str(p.get("op") or "")
    if op == "stop":
        a["imex"]["active"] = False
    elif op == "start":
        if not a["imex"]["nodes"]:
            raise Refused("nvidia-imex needs /etc/nvidia-imex/nodes_config.cfg before it can start")
        a["imex"]["active"] = True
    elif op == "write_config":
        if a["imex"]["active"]:
            raise Refused("stop nvidia-imex before changing its node list")
        a["imex"]["nodes"] = [x["ip"] for x in S["assets"].values() if x["type"] == "compute_tray" and x["rack"] == a["rack"]]
    else:
        raise Refused("op must be stop, start or write_config")
    return f"{a['id']}: nvidia-imex {op}"


def _rack(S, a, p):
    rid = str(p.get("rack") or "")
    if rid not in S["racks"] or a["type"] != "server":
        raise Refused("pick a server and an existing rack")
    if a["power"] != "off":
        raise Refused("power the server off before moving it")
    try:
        u = int(p.get("u"))
    except (TypeError, ValueError):
        raise Refused("give the lowest rack unit, 1 to 42")
    height = PLATFORMS[a["platform"]]["u"]
    want = set(range(u, u + height))
    if u < 1 or u + height - 1 > S["racks"][rid]["units"]:
        raise Refused(f"{a['id']} is {height}U and does not fit at U{u}")
    for x in S["assets"].values():
        if x is not a and x["rack"] == rid and x["type"] == "server" and want & set(range(x["u"], x["u"] + PLATFORMS[x["platform"]]["u"])):
            raise Refused(f"U{u} overlaps {x['id']}")
    if PLATFORMS[a["platform"]]["cooling"] == "liquid" and S["racks"][rid]["cooling"] != "liquid":
        raise Refused("a liquid-cooled server needs a rack with a coolant loop")
    a["rack"], a["u"], a["out"] = rid, u, False
    return f"{a['id']} mounted in {rid} at U{u}"


def _submit(S, p):
    jid = str(p.get("job") or "")
    j = S["jobs"].get(jid)
    # An elastic job may also be restarted on other units after it stopped (from its checkpoint).
    if not j or not (j["state"] == "QUEUED" or (j.get("elastic") and j["state"] in ("FAILED", "PENDING"))):
        raise Refused("pick a queued job")
    ids = [x.strip() for x in str(p.get("assets") or "").split(",") if x.strip()]
    if not ids or len(set(ids)) != len(ids) or any(x not in S["assets"] or not S["assets"][x]["gpus"] for x in ids):
        raise Refused("assets must be a comma-separated list of distinct GPU servers or compute trays")
    got = sum(len(S["assets"][x]["gpus"]) for x in ids)
    if got != j["gpus"]:
        raise Refused(f"{jid} asks for {j['gpus']} GPUs; the chosen units have {got}")
    if j["nvlink"] and len(ids) > 1 and (any(S["assets"][x]["type"] != "compute_tray" for x in ids)
                                         or len({S["assets"][x]["rack"] for x in ids}) != 1):
        raise Refused("this job needs one NVLink domain: an HGX or DGX server is an 8-GPU domain, a larger one needs one NVL72 rack")
    for x in ids:
        if jobs_on(S, x):
            raise Refused(f"{x} is already allocated")
        if S["assets"][x]["sched"] == "drain" or not up(S["assets"][x]):
            raise Refused(f"{x} is not schedulable")
    probe = {**j, "assets": ids}
    why = blocked(S, probe)
    if why:
        raise Refused(why)
    if j["state"] != "QUEUED":
        j["requeues"] += 1
    j.update(assets=ids, state="RUNNING", reason="")
    return f"{jid} is running on {', '.join(ids)}"


def _requeue(S, p):
    j = S["jobs"].get(str(p.get("job") or ""))
    if not j or j["state"] != "FAILED":
        raise Refused("only a failed job is requeued")
    j["state"], j["requeues"] = "PENDING", j["requeues"] + 1
    return f"{j['id']} requeued from its last checkpoint"


def _simple(S, action, a, p):
    if action == "site_power":
        return _power(S, a, p)
    if action == "site_replace":
        return _replace(S, a, p)
    if action == "site_drain":
        return _drain(S, a, p)
    if action == "site_undrain":
        return _undrain(S, a, p)
    if action == "site_validate":
        return _validate(S, a, p)
    if action == "site_imex":
        return _imex(S, a, p)
    if action == "site_rack":
        return _rack(S, a, p)
    if action == "site_loto":
        on = str(p.get("op") or "") == "apply"
        if str(p.get("op") or "") not in ("apply", "remove"):
            raise Refused("op must be apply or remove")
        if on and a["power"] != "off":
            raise Refused("power the unit off before the lockout tag")
        a["loto"] = on
        return f"{a['id']}: lockout tag {'applied' if on else 'removed'}"
    if action == "site_coolant":
        op = str(p.get("op") or "")
        if a["coolant"] is None or op not in ("disconnect", "connect"):
            raise Refused("pick a liquid-cooled unit and disconnect or connect")
        if a["power"] != "off":
            raise Refused("power the unit off before touching its coolant connectors (lab policy)")
        a["coolant"].update(connected=op == "connect", seated=True)
        _changed(S, a)
        return f"{a['id']}: coolant {op}ed"
    if action == "site_leak_check":
        if a["coolant"] is None or not a["coolant"]["connected"]:
            raise Refused("connect the coolant first")
        if a["coolant"]["leak"]:
            return "leak check FAILED: sensor wet"
        a["leak_checked"] = S["t"]
        return "leak check passed (modelled)"
    if action == "site_slide":
        op = str(p.get("op") or "")
        if a["type"] != "compute_tray" or op not in ("pull", "insert"):
            raise Refused("pick a compute tray and pull or insert")
        _need_service_state(a)
        if op == "pull" and a["coolant"]["connected"]:
            raise Refused("disconnect the coolant before pulling the tray")
        a["out"] = op == "pull"
        return f"{a['id']} {'pulled' if op == 'pull' else 'seated'}"
    if action == "site_tag_rma":
        if not a["removed"]:
            raise Refused("nothing removed from this unit is waiting for a tag")
        S["rma"] += a["removed"]
        n, a["removed"] = len(a["removed"]), []
        return f"{n} removed part(s) tagged for return"
    if action == "site_flash":
        comp, ver = str(p.get("component") or ""), str(p.get("version") or "")
        if comp not in FLEET_FW or ver != FLEET_FW[comp]:
            raise Refused(f"only the baseline images are staged: {', '.join(f'{k} {v}' for k, v in FLEET_FW.items())}")
        _need_idle(S, a)
        a["fw_pending"][comp] = ver
        return f"{comp} {ver} staged on {a['id']}; a power cycle activates it"
    raise Refused(f"unknown action {action}")


def scale_report(S: dict) -> str:
    """Compare how far each job reaches: GPUs, units, racks, interconnect, and what losing one unit costs."""
    rows = ["Jobs by scale (modelled). Every job here is synchronous: one failed unit stops the whole job."]
    for j in S["jobs"].values():
        ids = j["assets"]
        gpus = j.get("gpus") or sum(len(S["assets"][x]["gpus"]) for x in ids)
        head = f"{j['id']} {j['name']} [{j['state']}]: {gpus} GPUs"
        if not ids:
            rows.append(f"{head}, not placed")
            continue
        racks = sorted({S["assets"][x]["rack"] for x in ids})
        if len(ids) == 1:
            net = "NVLink inside one server"
        elif j["nvlink"] and all(S["assets"][x]["type"] == "compute_tray" for x in ids) and len(racks) == 1:
            net = "one NVLink domain across the trays of one rack"
        else:
            net = "NVLink inside each server, InfiniBand between servers"
        each = len(S["assets"][ids[0]]["gpus"])
        rows.append(f"{head} on {len(ids)} unit(s) in {len(racks)} rack(s); {net}; losing one unit ({each} GPUs) stops all {gpus}")
    spare = [a["id"] for a in S["assets"].values() if a["type"] == "server" and up(a) and a["sched"] == "idle"
             and not jobs_on(S, a["id"]) and not any(g["fault"] for g in a["gpus"])]
    rows.append(f"Idle healthy servers (spare capacity): {', '.join(spare) or 'none'}")
    return "\n".join(rows)


def run(S: dict, action: str, p: dict) -> dict:
    """One operator action. Returns {"ok", "message"|"error", "output"?}."""
    try:
        if action in READONLY:
            out = ""
            if action == "site_status":
                out = "\n".join(f"{a['id']:<10}{a['power']:<5}{a['sched']:<7}{'; '.join(t for _, _, t in problems(S, a)) or 'ok'}"
                                for a in S["assets"].values())
            elif action == "site_scale":
                out = scale_report(S)
            elif action == "site_alerts":
                out = "\n".join(f"{x['severity']:<9}{x['asset']:<10}{x['text']}" for x in alerts(S)) or "no active alerts"
            elif action == "site_cmdb":
                aid = str(p.get("asset") or "")
                out = "\n".join(f"{r['serial']}  {r['kind']:<12}{r['asset']:<9}{r['slot']:<8}{r['status']:<12}{r['location']}"
                                for r in S["cmdb"].values() if not aid or r["asset"] == aid)
            else:
                a = _asset_arg(S, p)
                out = (bmc_log(a) if action == "site_bmc_log" else metrics(S, a) if action == "site_metrics"
                       else shell(S, a, str(p.get("command") or "")[:200]))
            S["t"] += 1
            S["evidence"] = (S["evidence"] + [{"t": S["t"], "action": action, "asset": str(p.get("asset") or ""),
                                               "command": " ".join(str(p.get("command") or "").split())}])[-200:]
            return {"ok": True, "message": action, "output": out}
        if action not in MUTATING:
            return {"ok": False, "error": f"unknown action {action}"}
        S["t"] += 1
        if action == "site_requeue":
            msg = _requeue(S, p)
        elif action == "site_submit":
            msg = _submit(S, p)
        else:
            msg = _simple(S, action, _asset_arg(S, p), p)
        if action == "site_replace":
            S["repair_t"] = S["t"]
        refresh(S)
        cmdb_sync(S, action)
        return {"ok": True, "message": msg.split("\n")[0], "output": msg if "\n" in msg else ""}
    except Refused as exc:
        return {"ok": False, "error": str(exc)}


# ── snapshot ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _param(name, label, options=None):
    return {"name": name, "label": label, **({"options": options} if options else {})}


def action_forms(S: dict) -> list[dict]:
    asset = _param("asset", "Unit", list(S["assets"]))
    jobs = _param("job", "Job", list(S["jobs"]))

    def form(name, label, *params):
        return {"name": name, "label": label, "params": list(params)}

    return [
        form("site_shell", "Server shell (read-only)", asset, _param("command", "Command")),
        form("site_bmc_log", "BMC event log", asset), form("site_metrics", "Metrics", asset), form("site_alerts", "Alerts"),
        form("site_status", "Status"), form("site_cmdb", "CMDB records", asset), form("site_scale", "Scale report (jobs)"),
        form("site_drain", "Drain", asset, _param("reason", "Reason")), form("site_undrain", "Return to service", asset),
        form("site_power", "Power", asset, _param("op", "Operation", ["off", "on", "cycle"])),
        form("site_loto", "Lockout tag", asset, _param("op", "Operation", ["apply", "remove"])),
        form("site_coolant", "Coolant connectors", asset, _param("op", "Operation", ["disconnect", "connect"])),
        form("site_slide", "Tray", asset, _param("op", "Operation", ["pull", "insert"])),
        form("site_replace", "Replace part", asset, _param("part", "Part", ["psu", "cable", "pump", "switch_tray", "gpu_baseboard", "tray"]),
             _param("slot", "Slot (PSU number, port, pump number)")),
        form("site_tag_rma", "Tag removed parts for RMA", asset),
        form("site_flash", "Stage firmware", asset, _param("component", "Component", list(FLEET_FW)), _param("version", "Version")),
        form("site_leak_check", "Leak check", asset), form("site_validate", "Run validation", asset),
        form("site_imex", "IMEX service", asset, _param("op", "Operation", ["stop", "write_config", "start"])),
        form("site_rack", "Mount server in rack", asset, _param("rack", "Rack", list(S["racks"])), _param("u", "Lowest U")),
        form("site_requeue", "Requeue job", jobs), form("site_submit", "Start job", jobs, _param("assets", "Units (comma separated)")),
    ]


def snapshot(S: dict) -> dict:
    assets = []
    for a in S["assets"].values():
        probs = problems(S, a)
        status = ("off" if not up(a) else "critical" if any(s == "critical" for s, _, _ in probs) else "warning" if probs else "ok")
        p = PLATFORMS.get(a.get("platform") or "")
        assets.append({"id": a["id"], "type": a["type"], "model": p["model"] if p else a["type"].replace("_", " "),
                       "bmc": p["bmc"] if p else "", "rack": a["rack"], "u": a["u"], "serial": a["serial"], "power": a["power"],
                       "sched": a["sched"], "status": status, "gpus": len(a["gpus"]),
                       "gpus_ok": sum(1 for g in a["gpus"] if not g["fault"]) if up(a) else 0,
                       "max_temp_c": max((gpu_temp(S, a, g) for g in a["gpus"]), default=None),
                       "kw": asset_kw(S, a), "problems": [t for _, _, t in probs]})
    jobs = [{"id": j["id"], "name": j["name"], "state": j["state"], "reason": j["reason"], "assets": j["assets"],
             "gpus": j.get("gpus") or sum(len(S["assets"][x]["gpus"]) for x in j["assets"]), "prod": j["prod"],
             "throughput": throughput(S, j["id"])} for j in S["jobs"].values()]
    return {"kind": "site", "modelled": True, "note": HONESTY, "racks": [rack_view(S, r) for r in S["racks"]], "assets": assets,
            "jobs": jobs, "alerts": alerts(S), "spares": {k: len(v) for k, v in S["spares"].items()},
            "cmdb_changes": S["changes"][-40:], "actions": action_forms(S)}

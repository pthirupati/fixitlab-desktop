"""A small deterministic model of a GPU hall: HGX/DGX-style 8-GPU nodes in racks, for the graded `dcgpu-*` labs.

NOTHING HERE IS MEASURED. There is no GPU, NVSwitch, BMC or PDU behind this module. Temperatures, power draw, throughput,
versions and DCGM results are computed by a few formulas over a plain JSON-able state dict, and identical inputs give identical
numbers. Firmware strings are illustrative labels, not NVIDIA release identifiers. The XID catalogue is reused from
`gpu_model` (single-node model); this module adds what that one does not have: several nodes, racks, NVSwitch fabric, jobs that
span nodes, a sled/baseboard replacement flow, firmware skew and per-rack power and cooling.

Contract for the datacenter twin (DC-A / DC-B consume these; all return JSON-able data and never mutate the state):

    build_hall(slug="") -> dict                         a healthy hall (2 racks gr01/gr02, 4 nodes dgx-01..04, 32 GPUs, 4 jobs)
    hall_snapshot(S) -> dict                            {"modelled": True, "racks": [...], "nodes": [...], "faults": [...],
                                                          "jobs": [...], "totals": {...}} - racks carry load_kw, pdu_pct,
                                                          cooling_pct, inlet_c; nodes carry power, sched, gpus_ok, max_temp_c,
                                                          nvlink_active, fw_skew; faults is one row per GPU/node/fan problem
                                                          (node, gpu, kind, xid, severity, action)
    job_impact_if_gpu_drops(S, node, idx) -> list[dict] jobs that would die if that GPU left the bus (what-if, no mutation)
    jobs_on_rack(S, rack_id) -> list[dict]              jobs with at least one GPU in the rack
    dcgpu_engine.twin_snapshot(session_id=None) -> dict the same snapshot for a lab session, or a healthy default hall

Policies are modelled, not vendor rules: nodes are allocated to jobs fixed at submit time (no spare capacity to reschedule onto);
a requeued job resumes from its last checkpoint once every node it was placed on is schedulable and healthy.
"""

from __future__ import annotations

import copy

from . import gpu_model as GM

MODELLED = True
HONESTY = ("No GPU hall exists behind this lab. Temperatures, power, throughput, firmware versions and DCGM results are computed "
           "from the lab state by a small deterministic model, never measured; do not use them to size, tune or certify real "
           "hardware. Firmware strings are illustrative labels.")

SKU = GM.SKUS["h100-80"]
GPUS_PER_NODE = 8
NVSWITCHES = 4
NVLINKS_PER_SWITCH = {0: 5, 1: 4, 2: 4, 3: 5}  # 18 NVLink4 links per H100, spread across the four NVSwitch chips
SLOW_C = 85.0   # modelled thermal-slowdown threshold
SHUT_C = 92.0   # modelled shutdown threshold
FAN_PENALTY_C = 15.0
FAN_ZONES = {1: (0, 1, 2, 3), 2: (0, 1, 2, 3), 3: (0, 1, 2, 3), 4: (4, 5, 6, 7), 5: (4, 5, 6, 7), 6: (4, 5, 6, 7)}
NODE_BASE_KW = 1.8
GPU_IDLE_W = 75.0
RUN_UTIL = 0.97
FATAL_FAULTS = ("fell_off_bus", "dbe_pending", "remap_failed")
REMAP_ROWS = 64  # modelled row-remap budget per GPU

FLEET = {"gpu_vbios": "96.00.9F.00.01", "nvswitch": "36.10.14.04", "hmc": "1.7.2", "bmc": "24.06.1",
         "driver": "550.90.07"}
OLD = {"gpu_vbios": "96.00.89.00.01", "hmc": "1.6.9"}
CATALOG = {"gpu_vbios": [OLD["gpu_vbios"], FLEET["gpu_vbios"]], "nvswitch": ["36.10.12.00", FLEET["nvswitch"]],
           "hmc": [OLD["hmc"], FLEET["hmc"]], "bmc": ["24.03.0", FLEET["bmc"]]}
FIRMWARE_COMPONENTS = ("gpu_vbios", "nvswitch", "hmc", "bmc")

XID_ACTION_TEXT = {"RESTART_APP": "restart the application", "IGNORE": "informational, no action", "RESET_GPU": "reset the GPU",
                   "RESTART_BM": "reboot the node", "WORKFLOW_XID_48": "drain, reset the GPU so the row remap applies",
                   "WORKFLOW_XID_45": "see workflow", "WORKFLOW_NVLINK_ERR": "check NVLink / fabric manager"}


# ── building the hall ──────────────────────────────────────────────────────────────────────────────────────────────────
def _gpu(node: str, idx: int, serial_seed: str, vbios: str) -> dict:
    return {"idx": idx, "serial": "165" + GM.h("sn", serial_seed, idx)[:10].upper(), "uuid": GM.uuid_for(f"{node}-{serial_seed}", idx),
            "vbios": vbios, "fault": None, "cause": None, "sbe": 0, "dbe": 0, "remapped_rows": 0, "remap_avail": REMAP_ROWS,
            "pl": int(SKU["pl_max"])}


def _node(nid: str, rack: str, u: int) -> dict:
    return {"id": nid, "host": f"{nid}.gpuhall.lab", "rack": rack, "u": u, "model": "HGX H100 8-GPU (DGX-style)",
            "power": "on", "loto": False, "sled": "in", "sched": "idle", "drain_reason": "", "boots": 1, "cycles": 0,
            "drains": 0, "resets": 0, "baseboard": {"serial": "BB" + GM.h("bb", nid)[:9].upper(), "replaced": False},
            "removed_baseboard": "", "gpus": [_gpu(nid, i, "orig", FLEET["gpu_vbios"]) for i in range(GPUS_PER_NODE)],
            "nvswitch": [{"id": i, "status": "up"} for i in range(NVSWITCHES)],
            "fans": {str(i): "ok" for i in range(1, 7)},
            "fw": {"gpu_vbios": FLEET["gpu_vbios"], "nvswitch": FLEET["nvswitch"], "hmc": FLEET["hmc"], "bmc": FLEET["bmc"]},
            "fw_pending": {}, "driver": FLEET["driver"],
            "fm": {"installed": FLEET["driver"], "enabled": True, "running": True},
            "diag": None, "needs_diag": False, "needs_level": 2, "last_hw_t": 0, "pl_boot": None, "xid_history": []}


def build_hall(slug: str = "") -> dict:
    S = {"slug": slug, "modelled": True, "t": 1, "fleet": dict(FLEET), "catalog": copy.deepcopy(CATALOG),
         "racks": {"gr01": {"id": "gr01", "name": "GPU Hall B / R01", "pdu_kw": 22.0, "cooling_kw": 20.0, "base_inlet_c": 26.0,
                            "overhead_kw": 0.8, "nodes": ["dgx-01", "dgx-02"]},
                   "gr02": {"id": "gr02", "name": "GPU Hall B / R02", "pdu_kw": 14.5, "cooling_kw": 13.5, "base_inlet_c": 26.0,
                            "overhead_kw": 0.8, "nodes": ["dgx-03", "dgx-04"]}},
         "nodes": {}, "jobs": {}, "spares": {"baseboards": [], "fans": 2}, "rma": [], "evidence": [], "events": []}
    for nid, rack, u in (("dgx-01", "gr01", 10), ("dgx-02", "gr01", 20), ("dgx-03", "gr02", 10), ("dgx-04", "gr02", 20)):
        S["nodes"][nid] = _node(nid, rack, u)
    for i in range(2):
        S["spares"]["baseboards"].append({"serial": "SP" + GM.h("spare", i)[:9].upper(), "gpu_vbios": OLD["gpu_vbios"],
                                          "hmc": OLD["hmc"], "nvswitch": FLEET["nvswitch"]})
    add_job(S, "j-4101", "llm-70b-pretrain", "ml-prod", True, {"dgx-01": list(range(8)), "dgx-02": list(range(8))}, 38)
    add_job(S, "j-4102", "recsys-ranker-train", "ml-prod", True, {"dgx-03": list(range(8))}, 12)
    add_job(S, "j-4103", "vision-eval-sweep", "research", False, {"dgx-04": [0, 1, 2, 3]}, 55)
    add_job(S, "j-4104", "lora-finetune", "ml-prod", True, {"dgx-04": [4, 5, 6, 7]}, 20)
    refresh(S)
    return S


def add_job(S: dict, jid: str, name: str, owner: str, prod: bool, alloc: dict, ckpt_age: int) -> dict:
    S["jobs"][jid] = {"id": jid, "name": name, "owner": owner, "prod": prod, "alloc": alloc, "ckpt_age_min": ckpt_age,
                      "state": "RUNNING", "fail_reason": "", "requeues": 0, "resumes": 0, "app_crash": "", "world_size": sum(len(v) for v in alloc.values())}
    return S["jobs"][jid]


def note_xid(S: dict, node: str, gpu: int, xid: int, text: str = "") -> None:
    name = GM.XID_CATALOG.get(xid, ("Unknown", "RESTART_APP"))[0]
    S["nodes"][node]["xid_history"].append({"t": S["t"], "xid": xid, "gpu": gpu, "name": name, "text": text})


# ── derived state ──────────────────────────────────────────────────────────────────────────────────────────────────────
def gpu_job(S: dict, node: str, idx: int) -> dict | None:
    for j in S["jobs"].values():
        if j["state"] == "RUNNING" and idx in j["alloc"].get(node, []):
            return j
    return None


def node_running_jobs(S: dict, node: str) -> list[dict]:
    return [j for j in S["jobs"].values() if j["state"] == "RUNNING" and node in j["alloc"]]


def nv_inactive_links(S: dict, nid: str, idx: int | None = None) -> int:
    n = S["nodes"][nid]
    if n["power"] != "on":
        return 18
    if not n["fm"]["running"]:
        return 18
    down = sum(NVLINKS_PER_SWITCH[s["id"]] for s in n["nvswitch"] if s["status"] != "up")
    g = n["gpus"][idx] if idx is not None else None
    if g is not None and g["fault"] == "fell_off_bus":
        return 18
    return down


def nvlink_all_active(S: dict, nid: str) -> bool:
    return all(nv_inactive_links(S, nid, g["idx"]) == 0 for g in S["nodes"][nid]["gpus"])


def gpu_draw_w(S: dict, nid: str, g: dict) -> float:
    n = S["nodes"][nid]
    if n["power"] != "on" or g["fault"] == "fell_off_bus":
        return 0.0
    if gpu_job(S, nid, g["idx"]):
        return round(min(g["pl"], SKU["pl_max"]) * RUN_UTIL, 1)
    return GPU_IDLE_W


def node_kw(S: dict, nid: str) -> float:
    n = S["nodes"][nid]
    if n["power"] != "on":
        return 0.0 if n["loto"] else 0.12
    return round(NODE_BASE_KW + sum(gpu_draw_w(S, nid, g) for g in n["gpus"]) / 1000.0, 3)


def rack_metrics(S: dict, rid: str) -> dict:
    r = S["racks"][rid]
    load = round(sum(node_kw(S, n) for n in r["nodes"]) + r["overhead_kw"], 3)
    over_c = max(0.0, load - r["cooling_kw"])
    inlet = round(r["base_inlet_c"] + 1.2 * over_c, 2)
    return {"id": rid, "name": r["name"], "load_kw": load, "pdu_kw": r["pdu_kw"], "pdu_pct": round(100 * load / r["pdu_kw"], 1),
            "cooling_kw": r["cooling_kw"], "cooling_pct": round(100 * load / r["cooling_kw"], 1), "inlet_c": inlet,
            "over_pdu": load > r["pdu_kw"], "over_cooling": load > r["cooling_kw"]}


def gpu_temp_c(S: dict, nid: str, idx: int) -> float:
    n = S["nodes"][nid]
    inlet = rack_metrics(S, n["rack"])["inlet_c"]
    if n["power"] != "on":
        return round(inlet, 1)
    g = n["gpus"][idx]
    pen = sum(FAN_PENALTY_C for f, st in n["fans"].items() if st != "ok" and idx in FAN_ZONES[int(f)])
    return round(inlet + 0.06 * gpu_draw_w(S, nid, g) + 6.0 + pen, 1)


def thermal_factor(temp: float) -> float:
    return 1.0 if temp <= SLOW_C else max(0.5, round(1 - 0.03 * (temp - SLOW_C), 3))


def throttled(S: dict, nid: str, idx: int) -> bool:
    return gpu_temp_c(S, nid, idx) > SLOW_C


def job_throughput(S: dict, jid: str) -> float:
    """Fraction of nominal speed (a synchronous job runs at its slowest GPU)."""
    j = S["jobs"][jid]
    if j["state"] != "RUNNING":
        return 0.0
    f = 1.0
    for nid, idxs in j["alloc"].items():
        n = S["nodes"][nid]
        for i in idxs:
            f = min(f, thermal_factor(gpu_temp_c(S, nid, i)), round((n["gpus"][i]["pl"] / SKU["pl_max"]) ** 0.5, 3))
    return round(f, 3)


def schedulable(S: dict, nid: str) -> bool:
    n = S["nodes"][nid]
    return n["power"] == "on" and n["sled"] == "in" and n["sched"] != "drain"


def fatal_reason(S: dict, nid: str, idxs: list[int]) -> str:
    n = S["nodes"][nid]
    if n["power"] != "on":
        return f"{nid} is powered off"
    if not n["fm"]["running"]:
        return f"CUDA error 802 on {nid}: fabric manager is not running (NVSwitch fabric uninitialised)"
    for i in idxs:
        f = n["gpus"][i]["fault"]
        if f == "fell_off_bus":
            return f"XID 79 on {nid} GPU{i}: GPU has fallen off the bus"
        if f == "dbe_pending":
            return f"XID 48 on {nid} GPU{i}: double-bit ECC error"
        if f == "remap_failed":
            return f"XID 64 on {nid} GPU{i}: row remapping failure"
    return ""


def refresh(S: dict) -> None:
    """Recompute job states from the hardware state (called after every change)."""
    for j in S["jobs"].values():
        why = ""
        for nid, idxs in j["alloc"].items():
            why = fatal_reason(S, nid, idxs)
            if why:
                break
        if j["state"] == "RUNNING":
            if why:
                j["state"], j["fail_reason"] = "FAILED", why
            elif j["app_crash"]:
                j["state"], j["fail_reason"] = "FAILED", j["app_crash"]
        elif j["state"] == "PENDING":
            if not why and all(schedulable(S, n) for n in j["alloc"]):
                j["state"], j["resumes"], j["fail_reason"] = "RUNNING", j["resumes"] + 1, ""


def fw_skew(S: dict, nid: str) -> list[str]:
    n = S["nodes"][nid]
    out = []
    for c in FIRMWARE_COMPONENTS:
        cur = n["fw"][c] if c != "gpu_vbios" else (n["gpus"][0]["vbios"] if len({g["vbios"] for g in n["gpus"]}) == 1 else "mixed")
        if cur != S["fleet"][c]:
            out.append(f"{c} {cur} != fleet {S['fleet'][c]}")
    for c, v in n["fw_pending"].items():
        out.append(f"{c} {v} staged, not active until the node is power-cycled")
    return out


def gpus_ok(S: dict, nid: str) -> int:
    n = S["nodes"][nid]
    return sum(1 for g in n["gpus"] if g["fault"] is None) if n["power"] == "on" else 0


def job_alloc_on_rack(S: dict, rid: str, j: dict) -> bool:
    return any(S["nodes"][n]["rack"] == rid for n in j["alloc"])


# ── DCGM-style health and diagnostics (derived) ────────────────────────────────────────────────────────────────────────
def dcgm_health(S: dict, nid: str) -> dict:
    """Per-subsystem watch results, like `dcgmi health -c`: PASS, WARN or FAIL with a reason."""
    n = S["nodes"][nid]
    sub = {k: ("PASS", "") for k in ("PCIE", "MEM", "INFOROM", "THERMAL", "POWER", "NVLINK", "DRIVER")}
    if n["power"] != "on":
        return {k: ("FAIL", "node is powered off") for k in sub}
    for g in n["gpus"]:
        i = g["idx"]
        if g["fault"] == "fell_off_bus":
            sub["PCIE"] = ("FAIL", f"GPU{i} is not on the PCIe bus (XID 79)")
        elif g["fault"] == "dbe_pending":
            sub["MEM"] = ("FAIL", f"GPU{i} double-bit ECC error with a row remap pending (XID 48)")
        elif g["fault"] == "remap_failed":
            sub["MEM"] = ("FAIL", f"GPU{i} row remapping failure (XID 64): replace the GPU baseboard")
        elif g["remap_avail"] < REMAP_ROWS and sub["MEM"][0] == "PASS":
            sub["MEM"] = ("PASS", f"GPU{i} has {g['remapped_rows']} remapped row(s), none pending")
        if gpu_temp_c(S, nid, i) > SLOW_C and sub["THERMAL"][0] != "FAIL":
            sub["THERMAL"] = ("WARN", f"GPU{i} {gpu_temp_c(S, nid, i)}C above the {SLOW_C:.0f}C slowdown threshold")
    bad = [f for f, st in n["fans"].items() if st != "ok"]
    if bad:
        sub["THERMAL"] = ("WARN", f"fan module(s) {', '.join(bad)} failed; " + sub["THERMAL"][1])
    if not n["fm"]["running"]:
        sub["NVLINK"] = ("FAIL", "fabric manager not running: NVLink fabric not initialised")
    elif nv_inactive_links(S, nid):
        sub["NVLINK"] = ("WARN", f"{nv_inactive_links(S, nid)} NVLink(s) per GPU inactive (NVSwitch down)")
    if n["fm"]["installed"] != n["driver"]:
        sub["DRIVER"] = ("WARN", f"fabric manager {n['fm']['installed']} does not match driver {n['driver']}")
    if rack_metrics(S, n["rack"])["over_cooling"]:
        sub["POWER"] = ("WARN", f"rack {n['rack']} load exceeds its cooling capacity")
    return sub


def diag_result(S: dict, nid: str, level: int) -> tuple[bool, list[str]]:
    """`dcgmi diag -r <level>`. Level 1 deployment, 2 adds memory/PCIe, 3 adds stress and thermal."""
    n = S["nodes"][nid]
    fails = []
    if n["power"] != "on":
        return False, ["node is powered off"]
    if not n["fm"]["running"]:
        fails.append("deployment: fabric manager not running")
    if n["fm"]["installed"] != n["driver"]:
        fails.append(f"deployment: fabric manager {n['fm']['installed']} != driver {n['driver']}")
    for g in n["gpus"]:
        if g["fault"] == "fell_off_bus":
            fails.append(f"deployment: GPU{g['idx']} not detected")
    if level >= 2:
        for g in n["gpus"]:
            if g["fault"] in ("dbe_pending", "remap_failed"):
                fails.append(f"memory: GPU{g['idx']} {g['fault'].replace('_', ' ')}")
        if nv_inactive_links(S, nid) and n["fm"]["running"]:
            fails.append("nvlink: inactive links")
    if level >= 3:
        for g in n["gpus"]:
            if gpu_temp_c(S, nid, g["idx"]) > SLOW_C:
                fails.append(f"thermal: GPU{g['idx']} above slowdown threshold under stress")
        if fw_skew(S, nid):
            fails.append("stress: firmware skew vs fleet baseline")
    return not fails, fails


# ── twin contract ──────────────────────────────────────────────────────────────────────────────────────────────────────
def job_impact_if_gpu_drops(S: dict, node: str, idx: int) -> list[dict]:
    """Jobs that would die if GPU `idx` of `node` fell off the bus. Synchronous training dies with any one of its GPUs."""
    out = []
    for j in S["jobs"].values():
        if j["state"] == "RUNNING" and idx in j["alloc"].get(node, []):
            out.append({"job": j["id"], "name": j["name"], "prod": j["prod"], "gpus": j["world_size"],
                        "lost_work_min": j["ckpt_age_min"], "nodes": sorted(j["alloc"])})
    return out


def jobs_on_rack(S: dict, rack_id: str) -> list[dict]:
    return [{"job": j["id"], "name": j["name"], "state": j["state"], "prod": j["prod"], "throughput": job_throughput(S, j["id"])}
            for j in S["jobs"].values() if job_alloc_on_rack(S, rack_id, j)]


def _faults(S: dict) -> list[dict]:
    rows = []
    for nid, n in S["nodes"].items():
        for g in n["gpus"]:
            xid = {"fell_off_bus": 79, "dbe_pending": 48, "remap_failed": 64}.get(g["fault"] or "")
            if xid:
                act = GM.XID_CATALOG[xid][1]
                rows.append({"node": nid, "gpu": g["idx"], "kind": g["fault"], "xid": xid, "severity": "critical",
                             "action": XID_ACTION_TEXT.get(act, act),
                             "jobs": [x["job"] for x in job_impact_if_gpu_drops(S, nid, g["idx"])]})
            elif gpu_temp_c(S, nid, g["idx"]) > SLOW_C:
                rows.append({"node": nid, "gpu": g["idx"], "kind": "thermal_slowdown", "xid": None, "severity": "warning",
                             "action": "check fans and rack inlet", "jobs": []})
        for f, st in n["fans"].items():
            if st != "ok":
                rows.append({"node": nid, "gpu": None, "kind": f"fan{f}_failed", "xid": None, "severity": "warning",
                             "action": "replace the fan module", "jobs": []})
        if n["power"] == "on" and not n["fm"]["running"]:
            rows.append({"node": nid, "gpu": None, "kind": "fabric_manager_down", "xid": None, "severity": "critical",
                         "action": "match fabric manager to the driver and start it", "jobs": []})
        if fw_skew(S, nid):
            rows.append({"node": nid, "gpu": None, "kind": "firmware_skew", "xid": None, "severity": "warning",
                         "action": "flash to the fleet baseline", "jobs": []})
    for j in S["jobs"].values():
        if j["state"] == "FAILED" and j["app_crash"]:
            node = next(iter(j["alloc"]))
            rows.append({"node": node, "gpu": j["alloc"][node][0], "kind": "application_fault", "xid": 31, "severity": "warning",
                         "action": XID_ACTION_TEXT["RESTART_APP"], "jobs": [j["id"]]})
    return rows


def hall_snapshot(S: dict) -> dict:
    racks = [rack_metrics(S, r) for r in S["racks"]]
    nodes = []
    for nid, n in S["nodes"].items():
        temps = [gpu_temp_c(S, nid, g["idx"]) for g in n["gpus"]]
        nodes.append({"id": nid, "rack": n["rack"], "u": n["u"], "power": n["power"], "sched": n["sched"], "sled": n["sled"],
                      "gpus_ok": gpus_ok(S, nid), "gpus": GPUS_PER_NODE, "max_temp_c": max(temps), "kw": node_kw(S, nid),
                      "nvlink_active": nvlink_all_active(S, nid), "fw_skew": fw_skew(S, nid),
                      "baseboard": n["baseboard"]["serial"], "driver": n["driver"], "fabric_manager": dict(n["fm"])})
    jobs = [{"id": j["id"], "name": j["name"], "state": j["state"], "prod": j["prod"], "gpus": j["world_size"],
             "nodes": sorted(j["alloc"]), "throughput": job_throughput(S, j["id"]), "fail_reason": j["fail_reason"]}
            for j in S["jobs"].values()]
    faults = _faults(S)
    return {"modelled": True, "note": HONESTY, "racks": racks, "nodes": nodes, "faults": faults, "jobs": jobs,
            "totals": {"gpus": sum(n["gpus"] for n in nodes), "gpus_ok": sum(n["gpus_ok"] for n in nodes),
                       "jobs_running": sum(1 for j in jobs if j["state"] == "RUNNING"),
                       "jobs_failed": sum(1 for j in jobs if j["state"] == "FAILED"),
                       "load_kw": round(sum(r["load_kw"] for r in racks), 2), "faults": len(faults)}}

"""Operator actions on the modelled GPU hall (see dcgpu_model). Each one does what the real procedure does, in the same order, and
refuses what the real procedure refuses (a reset on a busy GPU, a flash on a node with running jobs, a sled pull with the PSUs live).
There is no one-click "fix" or fault-injection action: `clear_fault` / `inject_fault` are refused in graded labs.

`run(S, action, payload) -> {"ok": bool, "message"|"error": str, "output": str (read-only commands)}`; every mutating call advances
the lab clock `S["t"]` and recomputes job states. Nothing here talks to hardware.
"""

from __future__ import annotations

from . import dcgpu_model as M
from . import gpu_model as GM
from .graded_labs import GRADED_REFUSAL

SHORTCUTS = ("clear_fault", "inject_fault", "set_health", "heal_gpu", "fix_all")
MUTATING = ("drain_node", "undrain_node", "requeue_job", "gpu_reset", "power_cycle_node", "power_off_node", "power_on_node",
            "loto", "release_loto", "pull_sled", "insert_sled", "replace_baseboard", "tag_rma", "flash_firmware", "fabric_manager",
            "replace_fan", "set_power_limit", "persist_power_limit")
READONLY = ("dcgm_health", "dcgm_diag", "xid_log", "nvlink_status", "fw_inventory", "job_impact", "rack_power", "topology", "status")


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _ok(msg: str, output: str = "") -> dict:
    return {"ok": True, "message": msg, "output": output}


def _evidence(S: dict, kind: str, target: str) -> None:
    S["evidence"].append({"t": S["t"], "kind": kind, "target": target})


def _node(S: dict, p: dict) -> dict | None:
    return S["nodes"].get(str(p.get("node") or ""))


def _busy(S: dict, nid: str) -> list[dict]:
    return M.node_running_jobs(S, nid)


def _boot(S: dict, nid: str) -> None:
    """Power-on self test and boot: applies what is staged and what is pending, as a real cold boot does."""
    n = S["nodes"][nid]
    n["power"], n["boots"] = "on", n["boots"] + 1
    for c, v in n["fw_pending"].items():
        if c == "gpu_vbios":
            for g in n["gpus"]:
                g["vbios"] = v
        n["fw"][c] = v
    n["fw_pending"] = {}
    for g in n["gpus"]:
        if g["fault"] == "fell_off_bus" and g["cause"] == "transient":
            g["fault"], g["cause"] = None, None
        elif g["fault"] == "dbe_pending":
            _apply_remap(S, nid, g)
        if n["pl_boot"] is not None and n["pl_boot"].get(str(g["idx"])):
            g["pl"] = int(n["pl_boot"][str(g["idx"])])
        else:
            g["pl"] = int(M.SKU["pl_max"])
    n["fm"]["running"] = bool(n["fm"]["enabled"] and n["fm"]["installed"] == n["driver"])
    n["needs_diag"], n["last_hw_t"] = True, S["t"]


def _apply_remap(S: dict, nid: str, g: dict) -> None:
    g["fault"], g["cause"] = None, None
    g["remapped_rows"] += 1
    g["remap_avail"] -= 1
    M.note_xid(S, nid, g["idx"], 63, "row remap applied after reset")


def _fmt_health(S: dict, nid: str) -> str:
    h = M.dcgm_health(S, nid)
    return "\n".join(f"{k:8s} {v[0]:5s} {v[1]}".rstrip() for k, v in h.items())


def _read(S: dict, action: str, p: dict) -> dict:
    nid = str(p.get("node") or "")
    if action == "status":
        return _ok("hall status", _hall_text(S))
    if action == "rack_power":
        rid = str(p.get("rack") or "")
        racks = [rid] if rid in S["racks"] else list(S["racks"])
        _evidence(S, "rack_power", ",".join(racks))
        lines = []
        for r in racks:
            m = M.rack_metrics(S, r)
            lines.append(f"{r}: load {m['load_kw']} kW | PDU {m['pdu_kw']} kW ({m['pdu_pct']}%) | cooling {m['cooling_kw']} kW "
                         f"({m['cooling_pct']}%) | inlet {m['inlet_c']} C" + (" | OVER COOLING" if m["over_cooling"] else "")
                         + (" | OVER PDU" if m["over_pdu"] else ""))
        return _ok("rack power", "\n".join(lines))
    if action == "job_impact":
        jobs = list(S["jobs"].values())
        return _ok("job impact", "\n".join(
            f"{j['id']} {j['name']:22s} {j['state']:8s} prod={j['prod']} gpus={j['world_size']} nodes={','.join(sorted(j['alloc']))} "
            f"throughput={M.job_throughput(S, j['id'])} ckpt_age={j['ckpt_age_min']}m {j['fail_reason']}".rstrip() for j in jobs))
    if nid not in S["nodes"]:
        return _err(f"unknown node {nid!r}; nodes: {', '.join(S['nodes'])}")
    n = S["nodes"][nid]
    if action == "topology":
        rows = [f"{nid}: 8x H100 SXM, 4 NVSwitch, 18 NVLink4 per GPU ({', '.join(f'NVSw{k}:{v}' for k, v in M.NVLINKS_PER_SWITCH.items())})"]
        rows += [f"NVSwitch {s['id']}: {s['status']}" for s in n["nvswitch"]]
        return _ok("topology", "\n".join(rows))
    if action == "xid_log":
        _evidence(S, "xid_log", nid)
        rows = []
        for e in n["xid_history"]:
            act = GM.XID_CATALOG.get(e["xid"], ("", "RESTART_APP"))[1]
            rows.append(f"t={e['t']} GPU{e['gpu']} XID {e['xid']} ({e['name']}) -> {M.XID_ACTION_TEXT.get(act, act)} {e['text']}".rstrip())
        for j in S["jobs"].values():
            if j["state"] == "FAILED" and j["app_crash"] and nid in j["alloc"]:
                rows.append(f"GPU{j['alloc'][nid][0]} XID 31 (GPU memory page fault) -> restart the application; job {j['id']} crashed: {j['app_crash']}")
        return _ok("xid log", "\n".join(rows) or "no XID events")
    if action == "nvlink_status":
        _evidence(S, "nvlink_status", nid)
        rows = [f"{nid} fabric manager: {'running' if n['fm']['running'] else 'NOT RUNNING'} (installed {n['fm']['installed']}, driver {n['driver']})"]
        for g in n["gpus"]:
            down = M.nv_inactive_links(S, nid, g["idx"])
            rows.append(f"GPU{g['idx']}: {18 - down}/18 links active")
        return _ok("nvlink status", "\n".join(rows))
    if action == "fw_inventory":
        _evidence(S, "fw_inventory", nid)
        rows = [f"baseboard {n['baseboard']['serial']}", f"BMC {n['fw']['bmc']}  HMC {n['fw']['hmc']}  NVSwitch {n['fw']['nvswitch']}",
                f"GPU VBIOS {', '.join(sorted({g['vbios'] for g in n['gpus']}))}  (fleet baseline {S['fleet']['gpu_vbios']})"]
        rows += [f"pending: {c} {v} (activates on power cycle)" for c, v in n["fw_pending"].items()]
        rows += [f"skew: {s}" for s in M.fw_skew(S, nid)]
        return _ok("firmware inventory", "\n".join(rows))
    if action == "dcgm_health":
        _evidence(S, "dcgm_health", nid)
        n["health_t"] = S["t"]
        return _ok("dcgm health", _fmt_health(S, nid))
    if action == "dcgm_diag":
        level = int(p.get("level") or 1)
        if level not in (1, 2, 3):
            return _err("diag level must be 1, 2 or 3")
        if level >= 2 and _busy(S, nid):
            return _err(f"dcgmi diag -r {level} needs exclusive use of the GPUs; {nid} has running jobs "
                        f"({', '.join(j['id'] for j in _busy(S, nid))}). Drain the node first")
        S["t"] += 1
        ok, fails = M.diag_result(S, nid, level)
        n["diag"] = {"level": level, "passed": ok, "t": S["t"], "detail": fails}
        _evidence(S, "dcgm_diag", nid)
        return _ok(f"diag level {level}: {'PASS' if ok else 'FAIL'}", "\n".join(fails) or "all tests passed")
    return _err(f"unknown read action {action}")


def _hall_text(S: dict) -> str:
    snap = M.hall_snapshot(S)
    rows = [f"{r['id']}: {r['load_kw']} kW, cooling {r['cooling_pct']}%, PDU {r['pdu_pct']}%, inlet {r['inlet_c']} C" for r in snap["racks"]]
    rows += [f"{n['id']}: power {n['power']}, sched {n['sched']}, GPUs {n['gpus_ok']}/8, max {n['max_temp_c']} C, NVLink "
             f"{'ok' if n['nvlink_active'] else 'DEGRADED'}" for n in snap["nodes"]]
    rows += [f"{j['id']} {j['name']}: {j['state']} {j['fail_reason']}".rstrip() for j in snap["jobs"]]
    return "\n".join(rows)


def rts_blockers(S: dict, nid: str) -> list[str]:
    """Return-to-service gate: why a drained node may not take work yet."""
    n = S["nodes"][nid]
    out = []
    if n["power"] != "on":
        out.append("node is powered off")
    if n["sled"] != "in":
        out.append("sled is not installed")
    for g in n["gpus"]:
        if g["fault"]:
            out.append(f"GPU{g['idx']} fault {g['fault']}")
    if n["power"] == "on" and not n["fm"]["running"]:
        out.append("fabric manager is not running")
    out += [f"firmware: {s}" for s in M.fw_skew(S, nid)]
    out += [f"fan module {f} failed" for f, st in n["fans"].items() if st != "ok"]
    d = n["diag"]
    if n["needs_diag"] and not (d and d["passed"] and d["level"] >= n["needs_level"] and d["t"] >= n["last_hw_t"]):
        out.append(f"run dcgmi diag at level {n['needs_level']} or higher and pass it after the last hardware change")
    return out


def run(S: dict, action: str, p: dict | None = None) -> dict:
    p = p or {}
    if action in SHORTCUTS:
        return _err(GRADED_REFUSAL)
    if action in READONLY:
        return _read(S, action, p)
    if action not in MUTATING:
        return _err(f"unknown action {action!r}")
    S["t"] += 1
    try:
        res = _mutate(S, action, p)
    finally:
        M.refresh(S)
    return res


def _mutate(S: dict, action: str, p: dict) -> dict:  # noqa: C901 - one flat dispatcher keeps each rule next to its refusal
    if action == "requeue_job":
        j = S["jobs"].get(str(p.get("job") or ""))
        if not j:
            return _err("unknown job")
        if j["state"] == "PENDING":
            return _err(f"{j['id']} is already pending")
        was = j["state"]
        j["state"], j["fail_reason"], j["app_crash"] = "PENDING", "", ""
        j["requeues"] += 1
        return _ok(f"{j['id']} requeued ({'from the failure' if was == 'FAILED' else 'preempted while running'}); resumes from the last "
                   f"checkpoint, {j['ckpt_age_min']} min of work is replayed once every node it was placed on is schedulable and healthy")
    n = _node(S, p)
    if n is None:
        return _err(f"unknown node {p.get('node')!r}; nodes: {', '.join(S['nodes'])}")
    nid = n["id"]
    if action == "drain_node":
        reason = str(p.get("reason") or "").strip()
        if len(reason) < 3:
            return _err("Slurm requires a reason to drain a node (scontrol update nodename=... state=drain reason=...)")
        if n["sched"] != "drain":
            n["drains"] += 1
        n["sched"], n["drain_reason"] = "drain", reason[:120]
        running = _busy(S, nid)
        return _ok(f"{nid} draining" + (f"; running jobs keep running until they end or are requeued: {', '.join(j['id'] for j in running)}" if running else ""))
    if action == "undrain_node":
        blockers = rts_blockers(S, nid)
        if blockers:
            return _err(f"{nid} is not ready for service: " + "; ".join(blockers))
        n["sched"], n["drain_reason"] = "idle", ""
        return _ok(f"{nid} returned to service")
    if action == "gpu_reset":
        if n["power"] != "on":
            return _err("node is powered off")
        if n["sched"] != "drain":
            return _err("modelled policy: drain the node before resetting GPUs on an NVSwitch (HGX) system")
        if _busy(S, nid):
            return _err("nvidia-smi -r needs every GPU on the node idle; running jobs: " + ", ".join(j["id"] for j in _busy(S, nid)))
        gi = int(p.get("gpu", -1))
        if not 0 <= gi < 8:
            return _err("gpu must be 0..7")
        g = n["gpus"][gi]
        if g["fault"] == "fell_off_bus":
            return _err(f"GPU{gi} is not on the PCIe bus; a reset cannot reach it. Power-cycle the node (or reseat hardware)")
        n["resets"] += 1
        n["needs_diag"], n["last_hw_t"] = True, S["t"]
        if g["fault"] == "dbe_pending":
            _apply_remap(S, nid, g)
            return _ok(f"GPU{gi} reset: the pending row remap was applied (XID 63), uncorrectable error cleared")
        if g["fault"] == "remap_failed":
            return _err(f"GPU{gi} reset did not clear the row-remap failure (XID 64): no spare rows left, replace the baseboard")
        return _ok(f"GPU{gi} reset")
    if action in ("power_cycle_node", "power_off_node", "power_on_node"):
        if action != "power_on_node" and _busy(S, nid):
            return _err(f"{nid} has running jobs ({', '.join(j['id'] for j in _busy(S, nid))}); they would be killed. Drain and requeue first")
        if action != "power_on_node" and n["sched"] != "drain":
            return _err("modelled policy: drain the node before power-cycling it")
        if action == "power_off_node":
            n["power"] = "off"
            return _ok(f"{nid} powered off")
        if n["loto"] or n["sled"] != "in":
            return _err("cannot power on: lockout/tagout is still applied or the sled is out")
        if action == "power_on_node" and n["power"] == "on":
            return _err("node is already on")
        _boot(S, nid)
        if action == "power_cycle_node":
            n["cycles"] += 1
        return _ok(f"{nid} booted; fabric manager {'running' if n['fm']['running'] else 'NOT running'}; applied any staged firmware")
    if action == "loto":
        if n["power"] != "off":
            return _err("power the node off before isolating its feeds")
        n["loto"] = True
        return _ok(f"{nid} PSU feeds isolated and tagged")
    if action == "release_loto":
        if n["sled"] != "in":
            return _err("reinstall the sled before releasing lockout/tagout")
        n["loto"] = False
        return _ok(f"{nid} lockout/tagout released")
    if action == "pull_sled":
        if not n["loto"]:
            return _err("never pull a sled with live PSU feeds: power off and apply lockout/tagout first")
        n["sled"] = "out"
        return _ok(f"{nid} GPU sled pulled")
    if action == "insert_sled":
        if n["sled"] != "out":
            return _err("sled is already installed")
        n["sled"] = "in"
        return _ok(f"{nid} GPU sled seated")
    if action == "replace_baseboard":
        if n["sled"] != "out":
            return _err("pull the sled first")
        if not S["spares"]["baseboards"]:
            return _err("no spare GPU baseboard in stock")
        sp = S["spares"]["baseboards"].pop(0)
        n["removed_baseboard"] = n["baseboard"]["serial"]
        n["baseboard"] = {"serial": sp["serial"], "replaced": True}
        n["gpus"] = [M._gpu(nid, i, sp["serial"], sp["gpu_vbios"]) for i in range(8)]
        n["fw"]["hmc"], n["fw"]["nvswitch"] = sp["hmc"], sp["nvswitch"]
        n["fw_pending"] = {}
        n["needs_diag"], n["needs_level"], n["last_hw_t"] = True, 3, S["t"]
        return _ok(f"baseboard {n['removed_baseboard']} replaced with {sp['serial']} (VBIOS {sp['gpu_vbios']}, HMC {sp['hmc']}); tag the old board for RMA")
    if action == "tag_rma":
        if not n["removed_baseboard"]:
            return _err("no removed baseboard on this node to tag")
        if any(r["serial"] == n["removed_baseboard"] for r in S["rma"]):
            return _err("already tagged")
        S["rma"].append({"serial": n["removed_baseboard"], "node": nid, "t": S["t"]})
        return _ok(f"baseboard {n['removed_baseboard']} tagged for RMA")
    if action == "flash_firmware":
        comp, ver = str(p.get("component") or ""), str(p.get("version") or "")
        if comp not in M.FIRMWARE_COMPONENTS:
            return _err("component must be one of " + ", ".join(M.FIRMWARE_COMPONENTS))
        if ver not in S["catalog"][comp]:
            return _err(f"image {ver!r} is not staged for {comp}; staged: {', '.join(S['catalog'][comp])}")
        if n["power"] != "on":
            return _err("node must be powered on to flash through the BMC")
        if comp == "bmc":
            n["fw"]["bmc"] = ver
            return _ok(f"BMC flashed to {ver} and reset")
        if _busy(S, nid):
            return _err(f"flashing {comp} needs the GPUs idle; running jobs: {', '.join(j['id'] for j in _busy(S, nid))}")
        n["fw_pending"][comp] = ver
        n["needs_diag"], n["last_hw_t"] = True, S["t"]
        return _ok(f"{comp} {ver} staged; it activates on the next power cycle")
    if action == "fabric_manager":
        op, fm = str(p.get("op") or ""), n["fm"]
        if op == "install_matching":
            if _busy(S, nid):
                return _err("stop jobs before replacing the fabric manager package")
            fm["installed"], fm["running"] = n["driver"], False
            return _ok(f"fabric manager {n['driver']} installed (matches the driver); start it")
        if op in ("start", "restart"):
            if fm["installed"] != n["driver"]:
                return _err(f"nv-fabricmanager {fm['installed']} does not match driver {n['driver']}: it refuses to start")
            fm["running"], fm["enabled"] = True, True
            return _ok("nv-fabricmanager started and enabled")
        if op == "stop":
            if _busy(S, nid):
                return _err("jobs are using the fabric")
            fm["running"] = False
            return _ok("nv-fabricmanager stopped")
        return _err("op must be install_matching, start, restart or stop")
    if action == "replace_fan":
        f = str(p.get("fan") or "")
        if f not in n["fans"]:
            return _err("fan must be 1..6")
        if n["fans"][f] == "ok":
            return _err(f"fan module {f} is healthy")
        if S["spares"]["fans"] < 1:
            return _err("no spare fan module")
        S["spares"]["fans"] -= 1
        n["fans"][f] = "ok"
        n["fan_fixed_t"] = S["t"]
        return _ok(f"fan module {f} hot-swapped (modelled as hot-swappable)")
    if action in ("set_power_limit", "persist_power_limit"):
        if action == "persist_power_limit":
            n["pl_boot"] = {str(g["idx"]): g["pl"] for g in n["gpus"]}
            return _ok("current power limits written to the boot policy (applied at every boot)")
        watts = int(p.get("watts") or 0)
        if not M.SKU["pl_min"] <= watts <= M.SKU["pl_max"]:
            return _err(f"power limit must be {M.SKU['pl_min']}..{M.SKU['pl_max']} W")
        sel = p.get("gpu", "all")
        gs = n["gpus"] if sel in ("all", None) else [n["gpus"][int(sel)]]
        for g in gs:
            if g["fault"] == "fell_off_bus":
                return _err(f"GPU{g['idx']} is not on the bus")
            g["pl"] = watts
        return _ok(f"power limit {watts} W set on {len(gs)} GPU(s) (volatile until persisted)")
    return _err(f"unhandled action {action}")

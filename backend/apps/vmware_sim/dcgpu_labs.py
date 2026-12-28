"""Graded labs on the modelled GPU hall (see dcgpu_model / dcgpu_actions). `dcgpu-*` slugs.

A task predicate is `pred(S) -> (bool, why)` over the hall state; the last task of every lab depends on the earlier ones and the
constraints catch collateral damage (taking healthy nodes out of service, shaving power limits to hide a thermal fault, spending
spare baseboards, killing other jobs). Predicates fail closed. Nothing is graded by a marker.
"""

from __future__ import annotations

from . import dcgpu_model as M
from . import graded_labs

LABS = graded_labs.LabSet("dcgpu", families=("dcgpu_site_labs",))

LIM = [M.HONESTY,
       "Jobs are pinned to the nodes they were placed on (the model has no spare capacity to reschedule onto), and a requeued job "
       "resumes once every node it uses is healthy and schedulable.",
       "The GPU hall console is a 2D panel (racks, nodes, jobs, DCGM-style output), not the 3D hall; the labs are driven through the same action API."]


def P(cond, why: str = "") -> tuple[bool, str]:
    return bool(cond), "" if cond else why


def N(S: dict, nid: str) -> dict:
    return S["nodes"][nid]


def J(S: dict, jid: str) -> dict:
    return S["jobs"][jid]


def diag_ok(S: dict, nid: str, level: int) -> bool:
    n = N(S, nid)
    d = n["diag"]
    return bool(d and d["passed"] and d["level"] >= level and d["t"] >= n["last_hw_t"] and n["boots"] >= 1)


def untouched(S: dict, nodes: tuple[str, ...]) -> tuple[bool, str]:
    for nid in nodes:
        n = N(S, nid)
        if n["cycles"] or n["drains"] or n["resets"] or n["baseboard"]["replaced"] or n["sched"] != "idle" or n["fw_pending"]:
            return False, f"{nid} was taken out of service or changed but had nothing wrong with it"
    return True, ""


def jobs_undisturbed(S: dict, jobs: tuple[str, ...]) -> tuple[bool, str]:
    for jid in jobs:
        j = J(S, jid)
        if j["requeues"] or j["state"] != "RUNNING":
            return False, f"{j['name']} ({jid}) was disturbed: it should still be running without a requeue"
    return True, ""


def no_spares_used(S: dict) -> tuple[bool, str]:
    return P(len(S["spares"]["baseboards"]) == 2 and not S["rma"], "a spare baseboard was used for a fault that does not need one")


def _fault(S: dict, nid: str, idx: int, fault: str, cause: str, xid: int, text: str = "") -> None:
    g = N(S, nid)["gpus"][idx]
    g["fault"], g["cause"] = fault, cause
    M.note_xid(S, nid, idx, xid, text)


def _wrap(fn):
    def setup(S: dict) -> None:
        S.clear()
        S.update(M.build_hall())
        fn(S)
        M.refresh(S)
        S["evidence"].clear()
        S["t"] = 10
        for n in S["nodes"].values():
            n["last_hw_t"] = 0
    return setup


# ── 1. XID 79: GPU fell off the bus ─────────────────────────────────────────────────────────────────────────────────────
def _xid79(S):
    _fault(S, "dgx-02", 3, "fell_off_bus", "transient", 79, "GPU has fallen off the bus")


LABS.register(
    "dcgpu-xid79-gpu-off-bus", title="llm-70b Died: GPU3 on dgx-02 Fell Off the Bus",
    ticket="The 16-GPU pretraining job llm-70b-pretrain (j-4101) crashed. dgx-02 logged XID 79 on GPU3 and nvidia-smi sees 7 GPUs. "
           "Recover the job and return dgx-02 to service the way the runbook says, without touching healthy nodes or running work.",
    setup=_wrap(_xid79),
    tasks=[
        ("requeue", "Requeue the crashed training job j-4101 so it resumes from its checkpoint",
         "Read the XID log and job impact first. The job died with the node's GPU; requeue it (it waits for its nodes).",
         lambda S: P(J(S, "j-4101")["requeues"] >= 1, "j-4101 has not been requeued")),
        ("cycle", "Drain dgx-02 and power-cycle it so all 8 GPUs are back on the bus",
         "Drain with a reason, then power-cycle the drained node. A GPU that left the PCIe bus cannot be reset from software.",
         lambda S: P(N(S, "dgx-02")["drains"] >= 1 and N(S, "dgx-02")["cycles"] >= 1 and all(g["fault"] is None for g in N(S, "dgx-02")["gpus"]),
                     "dgx-02 has not been drained and power-cycled with all 8 GPUs back on the bus")),
        ("return", "Pass DCGM diagnostics (level 2 or higher) on dgx-02, return it to service and see j-4101 running again",
         "Run dcgm_diag level 2 on the drained node after the cycle, then undrain. The job resumes when its nodes are schedulable.",
         lambda S: P(diag_ok(S, "dgx-02", 2) and N(S, "dgx-02")["sched"] == "idle" and J(S, "j-4101")["state"] == "RUNNING"
                     and J(S, "j-4101")["resumes"] >= 1 and N(S, "dgx-02")["cycles"] >= 1,
                     "dgx-02 must pass a diag after the power cycle, be back in service, and j-4101 must be running")),
    ],
    constraints=[lambda S: untouched(S, ("dgx-01", "dgx-03", "dgx-04")), lambda S: jobs_undisturbed(S, ("j-4102", "j-4103", "j-4104")),
                 no_spares_used],
    limitations=LIM)


# ── 2. XID 48 double-bit ECC with row remap ─────────────────────────────────────────────────────────────────────────────
def _dbe(S):
    _fault(S, "dgx-03", 5, "dbe_pending", "hardware", 48, "double-bit ECC error, row remap pending")
    N(S, "dgx-03")["gpus"][5]["dbe"] = 1


LABS.register(
    "dcgpu-ecc-dbe-row-remap", title="recsys-ranker Crashed on a Double-Bit ECC Error on dgx-03",
    ticket="The prod job recsys-ranker-train (j-4102) died when dgx-03 GPU5 reported a double-bit ECC error (XID 48). The GPU still has spare "
           "rows. Follow the XID 48 workflow: no hardware swap is needed, but the row remap has to be applied properly and verified.",
    setup=_wrap(_dbe),
    tasks=[
        ("requeue", "Drain dgx-03 and requeue the crashed job j-4102",
         "Drain first (Slurm needs a reason), then requeue the job; it waits for dgx-03.",
         lambda S: P(N(S, "dgx-03")["drains"] >= 1 and J(S, "j-4102")["requeues"] >= 1, "dgx-03 is not drained or j-4102 is not requeued")),
        ("remap", "Apply the pending row remap on GPU5 (one remapped row, no pending error)",
         "On the drained, idle node reset GPU5. The reset applies the remap (XID 63). A node power-cycle also applies it, but costs the whole node.",
         lambda S: P(N(S, "dgx-03")["gpus"][5]["fault"] is None and N(S, "dgx-03")["gpus"][5]["remapped_rows"] == 1
                     and N(S, "dgx-03")["gpus"][5]["remap_avail"] == M.REMAP_ROWS - 1, "GPU5 still has a pending ECC error or the remap was not applied exactly once")),
        ("return", "Pass a DCGM diag (level 2+) on dgx-03, return it to service and see j-4102 running",
         "Run dcgm_diag after the reset, then undrain; the node refuses to return until the diag has passed.",
         lambda S: P(diag_ok(S, "dgx-03", 2) and N(S, "dgx-03")["sched"] == "idle" and J(S, "j-4102")["state"] == "RUNNING"
                     and N(S, "dgx-03")["gpus"][5]["remapped_rows"] == 1, "dgx-03 must pass a diag after the remap, be back in service with j-4102 running")),
    ],
    constraints=[lambda S: untouched(S, ("dgx-01", "dgx-02")), lambda S: jobs_undisturbed(S, ("j-4101",)), no_spares_used],
    limitations=LIM + ["Row-remap budgets and the reset-applies-remap behaviour are modelled from the public XID 48/63/64 workflow, not measured."])


# ── 3. Remap failure: baseboard replacement and RMA ─────────────────────────────────────────────────────────────────────
def _rma(S):
    _fault(S, "dgx-04", 6, "remap_failed", "hardware", 64, "row remapping failure, no spare rows")
    g = N(S, "dgx-04")["gpus"][6]
    g["remap_avail"], g["remapped_rows"], g["dbe"] = 0, M.REMAP_ROWS, 3
    N(S, "dgx-04")["_orig_bb"] = N(S, "dgx-04")["baseboard"]["serial"]


def _bb_orig(S):
    return N(S, "dgx-04").get("_orig_bb", "")


LABS.register(
    "dcgpu-baseboard-rma-replace", title="dgx-04 GPU6 Is Out of Spare Memory Rows: Replace the GPU Baseboard",
    ticket="dgx-04 GPU6 reports a row-remapping failure (XID 64); lora-finetune (j-4104) died and vision-eval-sweep (j-4103) shares the node. A "
           "reset cannot fix it. Evacuate the node, swap the GPU baseboard from the spare stock with safe lockout/tagout, tag the old board "
           "for RMA, bring the new board to the fleet firmware baseline and return the node to service.",
    setup=_wrap(_rma),
    tasks=[
        ("evacuate", "Drain dgx-04 and requeue both jobs on it (j-4103 and j-4104)",
         "The node must be empty before it is powered off. Drain with a reason, then requeue the failed job and the healthy one sharing the node.",
         lambda S: P(N(S, "dgx-04")["drains"] >= 1 and J(S, "j-4103")["requeues"] >= 1 and J(S, "j-4104")["requeues"] >= 1,
                     "dgx-04 must be drained with j-4103 and j-4104 requeued")),
        ("swap", "Replace the GPU baseboard (power off, lockout/tagout, pull sled, swap, seat, release) and tag the old board for RMA",
         "Power off the drained node, apply LOTO, pull the sled, replace the baseboard, tag the removed one, insert the sled and release LOTO.",
         lambda S: P(N(S, "dgx-04")["baseboard"]["replaced"] and any(r["serial"] == _bb_orig(S) for r in S["rma"])
                     and N(S, "dgx-04")["sled"] == "in" and not N(S, "dgx-04")["loto"] and N(S, "dgx-04")["power"] == "on",
                     "the baseboard has not been swapped, tagged for RMA, reseated and powered on")),
        ("firmware", "Bring the new board's GPU VBIOS and HMC to the fleet baseline and activate them",
         "The spare ships with older firmware. Check fw_inventory, flash gpu_vbios and hmc to the fleet versions, then power-cycle to activate.",
         lambda S: P(N(S, "dgx-04")["baseboard"]["replaced"] and all(g["vbios"] == S["fleet"]["gpu_vbios"] for g in N(S, "dgx-04")["gpus"])
                     and N(S, "dgx-04")["fw"]["hmc"] == S["fleet"]["hmc"] and not N(S, "dgx-04")["fw_pending"],
                     "the new baseboard is not yet at the fleet VBIOS/HMC baseline, or a flash is staged but not activated")),
        ("return", "Pass a level 3 DCGM diag, return dgx-04 to service and see j-4103 and j-4104 running",
         "Run dcgm_diag level 3 after the last change, undrain, and let the requeued jobs resume.",
         lambda S: P(diag_ok(S, "dgx-04", 3) and N(S, "dgx-04")["sched"] == "idle" and J(S, "j-4103")["state"] == "RUNNING"
                     and J(S, "j-4104")["state"] == "RUNNING" and all(g["fault"] is None for g in N(S, "dgx-04")["gpus"]),
                     "dgx-04 must pass a level 3 diag after the firmware is active, be back in service with both jobs running")),
    ],
    constraints=[lambda S: untouched(S, ("dgx-01", "dgx-02", "dgx-03")), lambda S: jobs_undisturbed(S, ("j-4101", "j-4102")),
                 lambda S: P(len(S["spares"]["baseboards"]) == 1 and len(S["rma"]) == 1, "exactly one spare baseboard should be used and one board tagged")],
    limitations=LIM + ["A real HGX baseboard swap also involves ESD handling, torque specs and vendor RMA paperwork that are not modelled."])


# ── 4. Firmware skew after a previous swap ──────────────────────────────────────────────────────────────────────────────
def _skew(S):
    n = N(S, "dgx-02")
    n["baseboard"] = {"serial": "BBREPLACED1", "replaced": True}
    for g in n["gpus"]:
        g["vbios"] = M.OLD["gpu_vbios"]
    n["fw"]["hmc"] = M.OLD["hmc"]
    n["sched"], n["drain_reason"], n["drains"] = "drain", "fw skew vs fleet baseline (gate)", 1
    j = J(S, "j-4101")
    j["state"], j["requeues"] = "PENDING", 1
    S["spares"]["baseboards"].pop()


LABS.register(
    "dcgpu-firmware-skew-after-swap", title="llm-70b Is Stuck Pending: dgx-02 Is Held for Firmware Skew",
    ticket="After last week's baseboard swap, dgx-02 is drained by the fleet-firmware gate and llm-70b-pretrain (j-4101) waits for it. Its GPU VBIOS "
           "and HMC are behind the fleet baseline. Update them the supported way (stage, then activate with a power cycle), verify and return the node.",
    setup=_wrap(_skew),
    tasks=[
        ("stage", "Stage the fleet GPU VBIOS and HMC images on dgx-02",
         "Read fw_inventory for the baseline. Flash gpu_vbios and hmc to the fleet versions (only staged images are allowed). The node is idle, so flashing is permitted.",
         lambda S: P((N(S, "dgx-02")["fw_pending"].get("gpu_vbios") == S["fleet"]["gpu_vbios"] or all(g["vbios"] == S["fleet"]["gpu_vbios"] for g in N(S, "dgx-02")["gpus"]))
                     and (N(S, "dgx-02")["fw_pending"].get("hmc") == S["fleet"]["hmc"] or N(S, "dgx-02")["fw"]["hmc"] == S["fleet"]["hmc"]),
                     "the fleet VBIOS and HMC images are not both staged on dgx-02")),
        ("activate", "Activate the firmware with a power cycle so no component is behind the baseline",
         "Staged firmware is not live until the node is power-cycled. The node is drained, so cycle it.",
         lambda S: P(not M.fw_skew(S, "dgx-02") and N(S, "dgx-02")["cycles"] >= 1, "dgx-02 still has firmware skew or pending activations")),
        ("return", "Pass a DCGM diag (level 2+), return dgx-02 to service and see j-4101 running",
         "Run dcgm_diag after the cycle, then undrain; the job leaves PENDING once its nodes are schedulable.",
         lambda S: P(diag_ok(S, "dgx-02", 2) and N(S, "dgx-02")["sched"] == "idle" and J(S, "j-4101")["state"] == "RUNNING",
                     "dgx-02 must pass a diag after the activation and be back in service with j-4101 running")),
    ],
    constraints=[lambda S: untouched(S, ("dgx-01", "dgx-03", "dgx-04")), lambda S: jobs_undisturbed(S, ("j-4102", "j-4103", "j-4104")),
                 lambda S: P(len(S["spares"]["baseboards"]) == 1 and not S["rma"], "spares or RMA records were changed")],
    limitations=LIM + ["Flash is modelled as stage-then-activate; real HGX updates need vendor tooling, ordering and sometimes an AC cycle."])


# ── 5. Fabric manager / NVSwitch fabric ─────────────────────────────────────────────────────────────────────────────────
def _fm(S):
    n = N(S, "dgx-02")
    n["fm"] = {"installed": "535.129.03", "enabled": True, "running": False}
    n["sched"], n["drain_reason"], n["drains"] = "drain", "cuda 802 after driver upgrade", 1
    M.note_xid(S, "dgx-02", 0, 74, "NVLink error: fabric not initialised")


LABS.register(
    "dcgpu-fabric-manager-nvswitch", title="CUDA Error 802 on dgx-02 After the Driver Upgrade",
    ticket="After the driver upgrade to 550.90.07, dgx-02 starts no CUDA work: error 802, system not yet initialised. llm-70b-pretrain (j-4101) "
           "failed. NVLink shows 0 of 18 links active on every GPU. Fix the fabric properly; do not roll the driver back.",
    setup=_wrap(_fm),
    tasks=[
        ("match", "Install a fabric manager that matches the node's driver version",
         "Read nvlink_status: the fabric manager version must equal the driver. Reinstall the matching package (needs idle GPUs).",
         lambda S: P(N(S, "dgx-02")["fm"]["installed"] == N(S, "dgx-02")["driver"], "the fabric manager still does not match the driver")),
        ("fabric", "Start the fabric manager so every GPU shows all 18 NVLinks active",
         "A mismatched fabric manager refuses to start; once matched, start it and re-read nvlink_status.",
         lambda S: P(N(S, "dgx-02")["fm"]["installed"] == N(S, "dgx-02")["driver"] and N(S, "dgx-02")["fm"]["running"] and M.nvlink_all_active(S, "dgx-02"),
                     "the fabric manager is not running with all NVLinks active")),
        ("return", "Pass DCGM diag level 2, return dgx-02 to service and requeue so j-4101 is running",
         "Level 2 includes the NVLink check. After it passes undrain dgx-02 and requeue j-4101.",
         lambda S: P(diag_ok(S, "dgx-02", 2) and N(S, "dgx-02")["sched"] == "idle" and J(S, "j-4101")["requeues"] >= 1 and J(S, "j-4101")["state"] == "RUNNING"
                     and M.nvlink_all_active(S, "dgx-02"), "dgx-02 must pass a diag with the fabric up, be in service and j-4101 requeued and running")),
    ],
    constraints=[lambda S: untouched(S, ("dgx-01", "dgx-03", "dgx-04")), lambda S: jobs_undisturbed(S, ("j-4102", "j-4103", "j-4104")),
                 lambda S: P(N(S, "dgx-02")["driver"] == M.FLEET["driver"], "the driver must stay at the fleet version"), no_spares_used],
    limitations=LIM + ["Fabric manager start-up and CUDA error 802 are modelled behaviours; NVSwitch topology counts are illustrative."])


# ── 6. Fan failure and thermal slowdown ─────────────────────────────────────────────────────────────────────────────────
def _fan(S):
    N(S, "dgx-01")["fans"]["2"] = "failed"


LABS.register(
    "dcgpu-fan-thermal-throttle", title="llm-70b Is Training Slowly: dgx-01 GPUs Hit Thermal Slowdown",
    ticket="llm-70b-pretrain (j-4101) lost a third of its step rate. DCGM reports THERMAL warnings on dgx-01 GPUs 0-3. The job is production and must "
           "not be stopped. Find the cause, repair it hot, and prove the node is healthy; do not cap power to hide the symptom.",
    setup=_wrap(_fan),
    tasks=[
        ("replace", "Replace the failed fan module on dgx-01 (hot-swap, node stays up)",
         "Read dcgm_health: THERMAL names the failed fan module. Replace that module; the node does not need to be drained.",
         lambda S: P(all(st == "ok" for st in N(S, "dgx-01")["fans"].values()), "a fan module on dgx-01 is still failed")),
        ("cool", "Bring every dgx-01 GPU below the slowdown threshold with the job back at full speed",
         "After the swap the temperatures drop by themselves; re-read dcgm_health. Throughput is derived from the hottest GPU.",
         lambda S: P(all(M.gpu_temp_c(S, "dgx-01", g["idx"]) <= M.SLOW_C for g in N(S, "dgx-01")["gpus"]) and M.job_throughput(S, "j-4101") >= 0.99,
                     "dgx-01 GPUs are still above the slowdown threshold or j-4101 is still slow")),
        ("verify", "Re-read DCGM health after the repair and see every subsystem pass",
         "Run dcgm_health on dgx-01 once the fan is replaced; it must show no WARN or FAIL.",
         lambda S: P(N(S, "dgx-01").get("fan_fixed_t", 0) > 0 and N(S, "dgx-01").get("health_t", 0) >= N(S, "dgx-01")["fan_fixed_t"]
                     and all(v[0] == "PASS" for v in M.dcgm_health(S, "dgx-01").values()),
                     "run dcgm_health after the fan is replaced; every subsystem must pass")),
    ],
    constraints=[lambda S: P(all(g["pl"] == M.SKU["pl_max"] for g in N(S, "dgx-01")["gpus"]), "power limits were lowered to hide the thermal fault"),
                 lambda S: jobs_undisturbed(S, ("j-4101", "j-4102", "j-4103", "j-4104")), lambda S: untouched(S, ("dgx-01", "dgx-02", "dgx-03", "dgx-04")),
                 lambda S: P(S["spares"]["fans"] == 1, "exactly one spare fan should be used")],
    limitations=LIM + ["Fan zones, the fixed temperature penalty per failed fan and the 85 C slowdown threshold are modelled values."])


# ── 7. Rack power and cooling budget ────────────────────────────────────────────────────────────────────────────────────
def _budget(S):
    pass


def _in_window(S, lo=500, hi=585):
    return all(lo <= g["pl"] <= hi for nid in S["racks"]["gr02"]["nodes"] for g in N(S, nid)["gpus"])


LABS.register(
    "dcgpu-rack-power-cooling-budget", title="Rack gr02 Is Over Its Cooling Budget Under Full Training Load",
    ticket="Facilities flag rack gr02: both nodes run at full 700 W per GPU and the rack exceeds both its cooling capacity and its PDU continuous "
           "rating, so inlet air is climbing. Bring it inside budget without stopping any job and without dropping the GPUs below the 500 W floor "
           "the training SLA allows, and make the cap survive a reboot.",
    setup=_wrap(_budget),
    tasks=[
        ("cap", "Set a power limit between 500 W and 585 W on every GPU of dgx-03 and dgx-04",
         "Read rack_power for the budget. nvidia-smi style power limits are per GPU; apply one value to all GPUs of both nodes.",
         lambda S: P(_in_window(S), "every GPU in gr02 needs a power limit between 500 W and 585 W")),
        ("budget", "Bring rack gr02 inside its cooling capacity and PDU rating with GPUs below slowdown",
         "Re-read rack_power after the cap: load must be at or below both the cooling and the PDU figure.",
         lambda S: (lambda m: P(_in_window(S) and not m["over_cooling"] and not m["over_pdu"]
                                and all(M.gpu_temp_c(S, n, g["idx"]) <= M.SLOW_C for n in S["racks"]["gr02"]["nodes"] for g in N(S, n)["gpus"]),
                                f"rack gr02 is still over budget ({m['load_kw']} kW vs cooling {m['cooling_kw']} kW, PDU {m['pdu_kw']} kW)"))(M.rack_metrics(S, "gr02"))),
        ("persist", "Persist the power limits on both nodes so a reboot keeps them",
         "A live power limit is volatile: write the current limits to the boot policy on dgx-03 and dgx-04 after setting them.",
         lambda S: P(_in_window(S) and all(N(S, n)["pl_boot"] and all(500 <= int(v) <= 585 for v in N(S, n)["pl_boot"].values())
                                           for n in S["racks"]["gr02"]["nodes"]), "the limits are not persisted on both nodes")),
    ],
    constraints=[lambda S: jobs_undisturbed(S, ("j-4101", "j-4102", "j-4103", "j-4104")),
                 lambda S: P(all(g["pl"] == M.SKU["pl_max"] for n in S["racks"]["gr01"]["nodes"] for g in N(S, n)["gpus"]), "rack gr01 was capped and had no problem"),
                 lambda S: P(all(M.job_throughput(S, j) >= 0.84 for j in S["jobs"]), "a job fell below 84 percent throughput; the cap is too deep")],
    limitations=LIM + ["The 1.2 C per kW over-capacity inlet rise, the PDU rating and the square-root power-to-throughput curve are modelled values."])


# ── 8. XID triage with mixed faults ─────────────────────────────────────────────────────────────────────────────────────
def _triage(S):
    _fault(S, "dgx-02", 0, "fell_off_bus", "transient", 79, "GPU has fallen off the bus")
    M.note_xid(S, "dgx-03", 4, 63, "row remap applied, informational")
    j = J(S, "j-4103")
    j["app_crash"] = "XID 31 GPU memory page fault in the user's code"
    M.note_xid(S, "dgx-04", 1, 31, "GPU memory page fault")


LABS.register(
    "dcgpu-xid-triage-mixed-faults", title="Three XID Alerts Overnight: Only One Needs Hardware Work",
    ticket="The on-call queue has three alerts: XID 79 on dgx-02 GPU0 (llm-70b-pretrain died), XID 31 on dgx-04 GPU1 (vision-eval-sweep crashed) and "
           "XID 63 on dgx-03 GPU4 (no job impact). Triage with the XID catalogue: recover everything that needs recovering and do not pull healthy "
           "nodes out of service for software or informational events.",
    setup=_wrap(_triage),
    tasks=[
        ("app", "Restart the crashed application job j-4103 (XID 31 is an application fault) without touching dgx-04",
         "XID 31 means restart the app. Requeue j-4103; do not drain or reset the node it ran on.",
         lambda S: P(J(S, "j-4103")["requeues"] >= 1 and J(S, "j-4103")["state"] == "RUNNING" and N(S, "dgx-04")["drains"] == 0 and N(S, "dgx-04")["resets"] == 0,
                     "j-4103 must be requeued and running with dgx-04 untouched")),
        ("hardware", "Recover dgx-02 (XID 79): requeue j-4101, drain, power-cycle so all 8 GPUs return",
         "Only this event needs node work. Requeue the job, drain with a reason, power-cycle.",
         lambda S: P(J(S, "j-4101")["requeues"] >= 1 and N(S, "dgx-02")["cycles"] >= 1 and all(g["fault"] is None for g in N(S, "dgx-02")["gpus"]),
                     "dgx-02 has not been recovered with j-4101 requeued")),
        ("clear", "Return dgx-02 to service after a diag (level 2+) with every job running and no healthy node disturbed",
         "Diag, undrain, and check job_impact: all four jobs RUNNING, dgx-03 untouched (XID 63 is informational).",
         lambda S: P(diag_ok(S, "dgx-02", 2) and N(S, "dgx-02")["sched"] == "idle" and all(j["state"] == "RUNNING" for j in S["jobs"].values())
                     and N(S, "dgx-03")["drains"] == 0 and N(S, "dgx-03")["cycles"] == 0 and N(S, "dgx-03")["resets"] == 0,
                     "all jobs must be running, dgx-02 back in service after a diag, and dgx-03 untouched")),
    ],
    constraints=[lambda S: untouched(S, ("dgx-01", "dgx-03", "dgx-04")), lambda S: jobs_undisturbed(S, ("j-4102", "j-4104")), no_spares_used],
    limitations=LIM + ["XID names and recommended actions come from the public NVIDIA XID catalogue as reproduced in gpu_model; real triage has more cases."])

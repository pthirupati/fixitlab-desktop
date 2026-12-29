"""Graded platform and rack-scale labs on the modelled AI site (dcgpu_site). Registered into the `dcgpu` lab set.

Same rules as dcgpu_labs: a predicate reads the site state, fails closed, and constraints catch collateral damage. Nothing is
graded by a marker. "Looked at X" tasks read the evidence list, which records the read-only commands the learner actually ran.
"""
from __future__ import annotations

import re

from . import dcgpu_site as D
from .dcgpu_labs import LABS

LIM = [D.HONESTY,
       "Service steps (drain, lockout, coolant connectors, spare handling, validation) are a simplified training procedure, not a "
       "vendor service manual. Follow the vendor's documentation and site safety rules on real equipment.",
       "The console is a 2D panel with typed actions; the server shell accepts read-only commands only and changes are made with the site actions."]


def P(cond, why: str = "") -> tuple[bool, str]:
    return bool(cond), "" if cond else why


def A(S: dict, aid: str) -> dict:
    return S["assets"][aid]


def compute_trays(S):
    return [a["id"] for a in S["assets"].values() if a["type"] == "compute_tray"]


def looked(S: dict, asset: str, action: str, pattern: str = "") -> bool:
    return any(e["action"] == action and e["asset"] == asset and re.search(pattern, e["command"]) for e in S["evidence"])


def tagged(S: dict, serial: str) -> bool:
    return any(r["serial"] == serial for r in S["rma"])


def running(S: dict, *jobs: str) -> bool:
    return all(S["jobs"][j]["state"] == "RUNNING" for j in jobs)


def returned(S: dict, aid: str) -> bool:
    a = A(S, aid)
    return a["drains"] >= 1 and a["sched"] == "idle" and D.up(a) and a["validated"] > 0 and not a["loto"]


def untouched(S: dict, *assets: str) -> tuple[bool, str]:
    for aid in assets:
        a = A(S, aid)
        if a["drains"] or a["cycles"] or a["loto"] or a["out"] or a["sched"] != "idle" or a["power"] != "on":
            return False, f"{aid} had nothing wrong with it but was taken out of service"
    return True, ""


def spares_used(S: dict, kind: str, total: int, used: int) -> tuple[bool, str]:
    return P(len(S["spares"][kind]) == total - used, f"the number of spare {kind} parts used is wrong: this repair needs {used}")


def _spares(S: dict, kind: str, n: int = 2, **fw) -> None:
    S["spares"][kind] = [{"serial": D.serial(S["slug"], "spare", kind, i), "fw": {**D.FLEET_FW, **fw}} for i in range(n)]


def _lab(slug, build, **kw):
    def setup(S: dict) -> None:
        S.clear()
        S.update(D.new_site(slug))
        build(S)
        D.finish_setup(S)
    LABS.register(slug, setup=setup, **{"limitations": LIM, **kw})


# ── 1. Dell XE9680: one PSU failed, hot swap ────────────────────────────────────────────────────────────────────────────
def _psu(S):
    D.add_rack(S, "a1", "Rack A1", power_kw=22.0)
    a = D.add_server(S, "xe9680-01", "xe9680-h200", "a1", 10)
    u = a["psus"][2]
    u["ok"] = False
    S["orig"] = u["serial"]
    D.event(S, a, "Critical", "The power supply PSU3 has failed. Power supply redundancy is lost.")
    D.add_job(S, "j-501", "llm-8b-finetune", ["xe9680-01"])
    _spares(S, "psu")


_lab("dcgpu-xe9680-psu-redundancy", _psu, title="iDRAC Alert: xe9680-01 Lost Power Supply Redundancy",
     ticket="The iDRAC of the Dell PowerEdge XE9680 xe9680-01 raised a power supply alert while the production job llm-8b-finetune (j-501) "
            "is running on it. Find the failed unit, replace it without interrupting the job and send the failed part back.",
     tasks=[
         ("identify", "Read the iDRAC sensor data or System Event Log and identify the failed power supply",
          "Run the server shell action with `racadm getsensorinfo` or `racadm getsel` against xe9680-01.",
          lambda S: P(looked(S, "xe9680-01", "site_shell", r"^racadm get(sel|sensorinfo)$"), "the iDRAC has not been queried")),
         ("replace", "Hot-swap the failed power supply while the server keeps running",
          "Use the replace part action with part psu and the failed slot number. PSUs are redundant, so no drain or power-off is needed.",
          lambda S: P(all(p["ok"] for p in A(S, "xe9680-01")["psus"]) and A(S, "xe9680-01")["power"] == "on" and running(S, "j-501"),
                      "a power supply is still failed, or the server or job was stopped")),
         ("rma", "Tag the removed power supply for return so the CMDB records it",
          "Tag the removed parts of xe9680-01 for RMA, then check the CMDB records.",
          lambda S: P(tagged(S, S["orig"]), "the failed PSU is not tagged for RMA")),
     ],
     constraints=[lambda S: untouched(S, "xe9680-01"), lambda S: spares_used(S, "psu", 2, 1),
                  lambda S: P(S["jobs"]["j-501"]["requeues"] == 0 and running(S, "j-501"), "j-501 was interrupted")])


# ── 2. DGX H200: GPU memory failure, baseboard replacement ──────────────────────────────────────────────────────────────
def _bb(S):
    D.add_rack(S, "a1", "Rack A1", power_kw=22.0)
    a = D.add_server(S, "dgx-h200-01", "dgx-h200", "a1", 1)
    D.add_server(S, "dgx-h200-02", "dgx-h200", "a1", 9)
    a["gpus"][5]["fault"] = "memory"
    S["orig"] = a["gpus"][5]["serial"]
    D.event(S, a, "Critical", "GPU5: Xid 64, row remapping failure")
    D.add_job(S, "j-601", "protein-fold-train", ["dgx-h200-01"])
    D.add_job(S, "j-602", "embedding-batch", ["dgx-h200-02"])
    _spares(S, "gpu_baseboard", gpu=D.OLD_FW["gpu"])


_lab("dcgpu-dgx-h200-baseboard-rma", _bb, title="DGX H200: GPU5 Row Remap Failed, Replace the GPU Baseboard",
     ticket="protein-fold-train (j-601) died on dgx-h200-01 with a row-remapping failure on GPU5. A reset cannot repair it. Confirm the "
            "fault from the node, take the node out of service safely, replace the GPU baseboard, bring its firmware to the baseline "
            "(GPU 1.4.2), validate, return the node and get the job running. dgx-h200-02 is healthy and must not be touched.",
     tasks=[
         ("confirm", "Confirm the failed row remap from the node's Linux view",
          "In the server shell run nvidia-smi --query-remapped-rows=gpu_bus_id,remapped_rows.failure --format=csv (or nvidia-smi -q) on dgx-h200-01.",
          lambda S: P(looked(S, "dgx-h200-01", "site_shell", r"^nvidia-smi (-q|--query-remapped-rows=)"), "the GPU state has not been read on the node")),
         ("swap", "Drain, power off, apply lockout and replace the GPU baseboard, then tag the old board",
          "Order: drain, power off, lockout apply, replace part gpu_baseboard, lockout remove, power on. Then tag the removed parts for RMA.",
          lambda S: P(tagged(S, S["orig"]) and D.up(A(S, "dgx-h200-01")) and not A(S, "dgx-h200-01")["loto"]
                      and not A(S, "dgx-h200-01")["gpus"][5]["fault"], "the baseboard is not swapped, powered on and the old parts tagged")),
         ("firmware", "Bring the replacement board's GPU firmware to the baseline and activate it",
          "The spare ships with older firmware. Stage component gpu version 1.4.2, then power cycle the drained node to activate it.",
          lambda S: P(tagged(S, S["orig"]) and A(S, "dgx-h200-01")["fw"]["gpu"] == D.FLEET_FW["gpu"], "GPU firmware is not at the baseline")),
         ("return", "Pass validation, return the node to service and get j-601 running",
          "Run validation after the last hardware change, return the node to service, then requeue j-601.",
          lambda S: P(returned(S, "dgx-h200-01") and running(S, "j-601"), "dgx-h200-01 is not validated and in service with j-601 running")),
     ],
     constraints=[lambda S: untouched(S, "dgx-h200-02"), lambda S: spares_used(S, "gpu_baseboard", 2, 1),
                  lambda S: P(S["jobs"]["j-602"]["requeues"] == 0 and running(S, "j-602"), "j-602 was disturbed")])


# ── 3. HGX B300: a bad InfiniBand cable ─────────────────────────────────────────────────────────────────────────────────
def _ib(S):
    D.add_rack(S, "a1", "Rack A1", power_kw=17.0)
    D.add_rack(S, "a2", "Rack A2", power_kw=17.0)
    D.add_server(S, "b300-01", "xe9780-b300", "a1", 10)
    a = D.add_server(S, "b300-02", "xe9780-b300", "a2", 10)
    a["nics"][3]["link"] = "bad"
    S["orig"] = a["nics"][3]["cable"]
    D.event(S, a, "Warning", "InfiniBand port ib3: link down, symbol errors before loss")
    D.add_job(S, "j-701", "moe-train-16gpu", ["b300-01", "b300-02"])
    _spares(S, "cable")


_lab("dcgpu-hgx-b300-ib-cable", _ib, title="Two-Node B300 Training Fails: One InfiniBand Rail Is Down",
     ticket="moe-train-16gpu (j-701) spans b300-01 and b300-02 and aborts with a network error in the collective. Each node has one "
            "InfiniBand port per GPU. Find the bad link, replace the cable without powering anything off and get the job running.",
     tasks=[
         ("locate", "Find which port is down on which node",
          "Run ibstat in the server shell of both nodes and compare State and Physical state per mlx5 device.",
          lambda S: P(looked(S, "b300-02", "site_shell", r"^ibstat$"), "the ports of the failing node have not been checked")),
         ("replace", "Replace the cable of the failed port and tag the old one",
          "Use replace part cable with the port name as the slot (for example ib3), then tag the removed part for RMA.",
          lambda S: P(all(n["link"] == "ok" for n in A(S, "b300-02")["nics"]) and tagged(S, S["orig"]), "the link is still down or the old cable is not tagged")),
         ("resume", "Requeue j-701 and see it running across both nodes",
          "Requeue the failed job once every link is up.",
          lambda S: P(tagged(S, S["orig"]) and running(S, "j-701"), "j-701 is not running")),
     ],
     constraints=[lambda S: untouched(S, "b300-01", "b300-02"), lambda S: spares_used(S, "cable", 2, 1)])


# ── 4. AMD MI300X: a GPU lost from the bus ──────────────────────────────────────────────────────────────────────────────
def _amd(S):
    D.add_rack(S, "a1", "Rack A1", power_kw=22.0)
    a = D.add_server(S, "mi300-01", "xe9680-mi300x", "a1", 10)
    a["gpus"][6].update(fault="lost", cause="transient")
    D.add_server(S, "mi300-02", "xe9680-mi300x", "a1", 20)
    D.event(S, a, "Critical", "PCIe device lost: accelerator slot 6")
    D.add_job(S, "j-801", "rocm-llm-train", ["mi300-01"])
    D.add_job(S, "j-802", "rocm-inference", ["mi300-02"])


_lab("dcgpu-mi300x-gpu-lost", _amd, title="Instinct MI300X Node Shows Seven GPUs",
     ticket="rocm-llm-train (j-801) crashed on mi300-01 and only seven of its eight MI300X accelerators are listed. Diagnose it with the "
            "AMD tools, recover the node without replacing hardware unless the fault returns, validate it and get the job running.",
     tasks=[
         ("diagnose", "Confirm the missing accelerator with the AMD tools or the kernel log",
          "Run amd-smi list, rocm-smi or dmesg in the server shell of mi300-01. There is no nvidia-smi on this host.",
          lambda S: P(looked(S, "mi300-01", "site_shell", r"^(amd-smi( list)?|rocm-smi|dmesg)( *\|.*)?$"), "the node has not been inspected")),
         ("recover", "Drain the node and power cycle it so all eight accelerators return",
          "Drain with a reason, then power cycle. A device that left the PCIe bus cannot be reset in place.",
          lambda S: P(A(S, "mi300-01")["drains"] >= 1 and A(S, "mi300-01")["cycles"] >= 1 and not any(g["fault"] for g in A(S, "mi300-01")["gpus"]),
                      "the node has not been drained and power cycled with eight accelerators back")),
         ("return", "Validate, return the node to service and get j-801 running",
          "Run validation (rvs on this platform), return the node, then requeue the job.",
          lambda S: P(returned(S, "mi300-01") and running(S, "j-801"), "mi300-01 is not validated and in service with j-801 running")),
     ],
     constraints=[lambda S: untouched(S, "mi300-02"), lambda S: P(not S["rma"], "no part needed to be replaced")])


# ── 5. MI355X liquid cooling: a quick disconnect not seated ─────────────────────────────────────────────────────────────
def _flow(S):
    D.add_rack(S, "a1", "Rack A1 (coolant loop)", power_kw=30.0, cooling="liquid")
    a = D.add_server(S, "mi355-01", "mi355x-server", "a1", 10)
    a["coolant"]["seated"] = False
    D.event(S, a, "Warning", "Coolant flow below threshold; accelerator temperatures high")
    D.add_job(S, "j-901", "video-diffusion-train", ["mi355-01"])


_lab("dcgpu-mi355x-coolant-flow", _flow, title="Liquid-Cooled MI355X Node Is Throttling",
     ticket="video-diffusion-train (j-901) on the liquid-cooled MI355X server mi355-01 has slowed down and the BMC reports low coolant "
            "flow. No other equipment on the loop is affected. Make the node safe, reseat its coolant connection, check for leaks and "
            "return it to full speed.",
     tasks=[
         ("observe", "Read the node's temperatures",
          "Use the metrics action on mi355-01. The modelled amd-smi and rocm-smi here do not report temperatures.",
          lambda S: P(looked(S, "mi355-01", "site_metrics"), "the temperatures have not been read")),
         ("reseat", "Drain, power off, then disconnect and reconnect the coolant connectors and pass a leak check",
          "Order: drain, power off, coolant disconnect, coolant connect, leak check. Do not touch connectors on a powered unit.",
          lambda S: P(A(S, "mi355-01")["coolant"]["seated"] and A(S, "mi355-01")["coolant"]["connected"] and A(S, "mi355-01")["leak_checked"] > 0,
                      "the coolant connection is not reseated and leak checked")),
         ("return", "Power on, validate, return to service and get j-901 running at full speed",
          "Power on, run validation, return the node to service and requeue j-901.",
          lambda S: P(returned(S, "mi355-01") and A(S, "mi355-01")["leak_checked"] > 0 and running(S, "j-901")
                      and D.throughput(S, "j-901") >= 1.0, "mi355-01 is not back in service with j-901 at full speed")),
     ],
     constraints=[lambda S: P(not S["rma"], "no part needed to be replaced")])


# ── 6. GB300 NVL72: a failed NVLink switch tray ─────────────────────────────────────────────────────────────────────────
TRAYS6 = ("ct01", "ct02", "ct03", "ct04")


def _switch(S):
    D.add_nvl72(S, "nvl1")
    sw = A(S, "sw05")
    sw["failed"] = True
    S["orig"] = sw["serial"]
    D.event(S, sw, "Critical", "NVLink switch tray: ASIC not responding")
    D.add_job(S, "j-1001", "frontier-pretrain", list(TRAYS6), nvlink=True)
    _spares(S, "switch_tray")


_lab("dcgpu-gb300-switch-tray", _switch, title="GB300 NVL72: Every GPU Lost Two NVLink Links",
     ticket="frontier-pretrain (j-1001) on trays ct01 to ct04 of the GB300 NVL72 rack runs slower than normal and every GPU in the rack "
            "reports 16 of 18 NVLink links. Find the common component, stop the job cleanly, replace it and prove the trays are healthy.",
     tasks=[
         ("diagnose", "Confirm the missing links from a compute tray and find the failed switch tray",
          "Run nvidia-smi nvlink --status on a compute tray, then read the alerts or the BMC log of the switch trays.",
          lambda S: P(any(looked(S, t, "site_shell", r"^nvidia-smi nvlink (--status|-s)") for t in compute_trays(S)),
                      "NVLink status has not been read on a compute tray")),
         ("replace", "Drain the four trays of the job and replace the failed switch tray, tagging the old one",
          "Drain ct01 to ct04 (this stops the job), then replace part switch_tray on the failed tray and tag it for RMA.",
          lambda S: P(tagged(S, S["orig"]) and not A(S, "sw05")["failed"] and all(A(S, t)["drains"] >= 1 for t in TRAYS6),
                      "the switch tray is not replaced and tagged after draining the job's trays")),
         ("return", "Validate the four trays, return them and get j-1001 running at full speed",
          "Run validation on each of ct01 to ct04, return each to service, then requeue j-1001.",
          lambda S: P(all(returned(S, t) for t in TRAYS6) and running(S, "j-1001") and D.throughput(S, "j-1001") >= 1.0,
                      "the trays are not all validated and in service with j-1001 at full speed")),
     ],
     constraints=[lambda S: untouched(S, "ct05", "ct18"), lambda S: spares_used(S, "switch_tray", 2, 1)])


# ── 7. GB300: coolant leak in a compute tray, tray replacement ──────────────────────────────────────────────────────────
def _leak(S):
    D.add_nvl72(S, "nvl1")
    a = A(S, "ct07")
    a["coolant"]["leak"] = True
    S["orig"] = a["serial"]
    D.event(S, a, "Critical", "Leak sensor wet in compute tray")
    D.add_job(S, "j-1101", "reasoning-model-train", ["ct05", "ct06", "ct07", "ct08"], nvlink=True)
    _spares(S, "compute_tray", gpu=D.OLD_FW["gpu"])


_lab("dcgpu-gb300-tray-leak", _leak, title="GB300 Compute Tray ct07 Reports a Coolant Leak",
     ticket="The leak sensor of compute tray ct07 in the GB300 NVL72 rack is wet and reasoning-model-train (j-1101) on ct05 to ct08 has "
            "stopped. Replace the tray: make it safe, disconnect its coolant, swap it, leak check, bring firmware to the baseline "
            "(GPU 1.4.2), join the NVLink domain again, validate and resume the job. Other trays stay in service.",
     tasks=[
         ("assess", "Read the BMC event log of ct07",
          "Use the BMC event log action on ct07 before touching the hardware.",
          lambda S: P(looked(S, "ct07", "site_bmc_log"), "the BMC log of ct07 has not been read")),
         ("swap", "Drain, power off, lock out, disconnect coolant, pull, replace, seat, reconnect and leak check",
          "Order: drain, power off, lockout apply, coolant disconnect, pull, replace part tray, tag RMA, insert, coolant connect, leak check, lockout remove, power on.",
          lambda S: P(tagged(S, S["orig"]) and D.up(A(S, "ct07")) and A(S, "ct07")["leak_checked"] > 0 and not A(S, "ct07")["coolant"]["leak"],
                      "the tray is not replaced, leak checked and powered on")),
         ("domain", "Bring firmware to the baseline and add the new tray to the IMEX domain",
          "Stage gpu 1.4.2 and power cycle. A new tray has no IMEX node list: IMEX stop, write_config, start.",
          lambda S: P(tagged(S, S["orig"]) and D.imex_ok(S, A(S, "ct07")) and A(S, "ct07")["fw"]["gpu"] == D.FLEET_FW["gpu"],
                      "firmware is not at the baseline or nvidia-imex is not part of the domain")),
         ("return", "Validate ct07, return it to service and get j-1101 running",
          "Run validation, return ct07 to service, then requeue j-1101.",
          lambda S: P(returned(S, "ct07") and running(S, "j-1101"), "ct07 is not validated and in service with j-1101 running")),
     ],
     constraints=[lambda S: untouched(S, "ct05", "ct06", "ct08"), lambda S: spares_used(S, "compute_tray", 2, 1)])


# ── 8. GB300: a failed CDU pump ─────────────────────────────────────────────────────────────────────────────────────────
def _pump(S):
    D.add_nvl72(S, "nvl1")
    cdu = A(S, "cdu-nvl1")
    cdu["pumps"][1]["ok"] = False
    S["orig"] = cdu["pumps"][1]["serial"]
    D.event(S, cdu, "Critical", "Pump 2 stopped: coolant flow halved")
    D.add_job(S, "j-1201", "rack-scale-pretrain", [f"ct{i:02d}" for i in range(1, 19)], nvlink=True)
    _spares(S, "pump")


_lab("dcgpu-gb300-cdu-pump", _pump, title="Whole GB300 Rack Is Running Hot and Slow",
     ticket="rack-scale-pretrain (j-1201) uses all 18 compute trays of the GB300 NVL72 rack and every GPU temperature jumped at once. "
            "Find the shared cause and repair it while the job keeps running.",
     tasks=[
         ("diagnose", "Find the failed component from the alerts or the CDU event log",
          "A rack-wide rise points at shared cooling or power. Read the alerts and the BMC log of cdu-nvl1.",
          lambda S: P(looked(S, "cdu-nvl1", "site_bmc_log") or any(e["action"] == "site_alerts" for e in S["evidence"]),
                      "neither the alerts nor the CDU log have been read")),
         ("replace", "Replace the failed pump and tag it, without stopping the job",
          "Replace part pump with slot 2 on cdu-nvl1, then tag the removed part.",
          lambda S: P(all(p["ok"] for p in A(S, "cdu-nvl1")["pumps"]) and tagged(S, S["orig"]), "the pump is not replaced and tagged")),
         ("verify", "Confirm temperatures and job speed are back to normal",
          "Read the metrics of a compute tray after the repair.",
          lambda S: P(tagged(S, S["orig"]) and D.throughput(S, "j-1201") >= 1.0
                      and any(e["action"] == "site_metrics" and e["t"] > S["repair_t"] for e in S["evidence"] if "repair_t" in S),
                      "the metrics have not been checked since the repair")),
     ],
     constraints=[lambda S: untouched(S, "ct01", "ct18"), lambda S: spares_used(S, "pump", 2, 1),
                  lambda S: P(S["jobs"]["j-1201"]["requeues"] == 0 and running(S, "j-1201"), "j-1201 was interrupted")])


# ── 9. GB300: IMEX domain with a stale node list ────────────────────────────────────────────────────────────────────────
def _imex(S):
    D.add_nvl72(S, "nvl1")
    a = A(S, "ct03")
    a["imex"]["nodes"][9] = "10.60.0.210"  # the address a tray had before it was re-imaged
    D.event(S, a, "Warning", "nvidia-imex: cannot connect to a domain member")
    D.add_job(S, "j-1301", "nvl-inference-shard", ["ct01", "ct02", "ct03", "ct04"], nvlink=True)


_lab("dcgpu-gb300-imex-domain", _imex, title="Multi-Node NVLink Job Cannot Start: IMEX Domain Incomplete",
     ticket="nvl-inference-shard (j-1301) spans ct01 to ct04 of the GB300 NVL72 rack and fails because memory cannot be shared across "
            "trays. NVLink itself shows all links up. Fix the IMEX domain configuration the safe way and resume the job.",
     tasks=[
         ("diagnose", "Query the IMEX domain from the affected tray",
          "Run nvidia-imex-ctl -N on ct03 and compare it with cat /etc/nvidia-imex/nodes_config.cfg.",
          lambda S: P(looked(S, "ct03", "site_shell", r"^(nvidia-imex-ctl -N|cat /etc/nvidia-imex/nodes_config\.cfg)$"),
                      "the IMEX domain has not been queried on ct03")),
         ("repair", "Correct the node list with the service stopped, then start it",
          "IMEX action on ct03: stop, then write_config, then start. The node list must not change while the service runs.",
          lambda S: P(all(D.imex_ok(S, A(S, t)) for t in compute_trays(S)), "the IMEX domain is still incomplete")),
         ("resume", "Requeue j-1301 and see it running",
          "Requeue the failed job after the domain is complete.",
          lambda S: P(D.imex_ok(S, A(S, "ct03")) and running(S, "j-1301"), "j-1301 is not running")),
     ],
     constraints=[lambda S: untouched(S, "ct01", "ct02", "ct03", "ct04"), lambda S: P(not S["rma"], "no part needed to be replaced")])


# ── 10. capacity and placement ──────────────────────────────────────────────────────────────────────────────────────────
def _capacity(S):
    D.add_rack(S, "a1", "Rack A1", power_kw=22.0, cooling_kw=22.0)
    D.add_rack(S, "a2", "Rack A2", power_kw=22.0, cooling_kw=12.0)
    D.add_rack(S, "dock", "Staging dock (not powered for load)", power_kw=60.0)
    D.add_server(S, "hgx-01", "xe9680-h200", "a1", 2)
    for aid, u in (("new-01", 2), ("new-02", 12)):
        D.add_server(S, aid, "xe9680-h200", "dock", u)["power"] = "off"
    D.add_nvl72(S, "nvl1")
    D.add_job(S, "j-1401", "serving-pool", ["hgx-01"])
    for jid, name, gpus, nvlink in (("j-1402", "finetune-8gpu", 8, True), ("j-1403", "eval-sweep-16gpu", 16, False),
                                    ("j-1404", "moe-train-32gpu-one-nvlink-domain", 32, True)):
        S["jobs"][jid] = {"id": jid, "name": name, "assets": [], "nvlink": nvlink, "gpus": gpus, "prod": False, "state": "QUEUED",
                          "reason": "", "requeues": 0}


def _mounted(S, aid):
    a = A(S, aid)
    return a["rack"] in ("a1", "a2") and D.up(a)


def _budgets_ok(S):
    return not any(D.rack_view(S, r)["over_power"] or D.rack_view(S, r)["over_cooling"] for r in S["racks"])


_lab("dcgpu-capacity-placement", _capacity, title="Rack Two New GPU Servers and Place Three Jobs",
     ticket="Two PowerEdge XE9680 servers (new-01, new-02; up to 10.2 kW each) wait powered off in the staging dock. Mount and power "
            "them within the power and cooling budget of racks A1 and A2, then start the queued jobs on hardware that fits: an 8-GPU "
            "job, a 16-GPU job that tolerates a network between nodes, and a 32-GPU job that needs one NVLink domain.",
     tasks=[
         ("mount", "Mount both new servers in A1 or A2 without exceeding any rack budget, and power them on",
          "Compare each rack's power and cooling limits with the server nameplate. Use mount server in rack, then power on.",
          lambda S: P(_mounted(S, "new-01") and _mounted(S, "new-02") and _budgets_ok(S), "both servers must be powered in A1/A2 within every budget")),
         ("domain", "Start the 32-GPU job on hardware that provides one NVLink domain",
          "An HGX server is an 8-GPU NVLink domain; only the NVL72 rack spans more. Start j-1404 on eight compute trays of nvl1.",
          lambda S: P(running(S, "j-1404"), "j-1404 is not running")),
         ("place", "Start the 8-GPU and 16-GPU jobs",
          "Start job takes a comma separated list of units whose GPU count matches the request.",
          lambda S: P(running(S, "j-1402", "j-1403", "j-1404") and _mounted(S, "new-01") and _mounted(S, "new-02") and _budgets_ok(S),
                      "not every queued job is running on powered units within budget")),
     ],
     constraints=[lambda S: untouched(S, "hgx-01"), lambda S: P(running(S, "j-1401"), "the serving pool was interrupted")])


# ── 11. cluster scale: a 64-GPU job over eight servers and a hot spare ──────────────────────────────────────────────────
_POOL = [f"hgx-{i:02d}" for i in range(1, 9)]
_BAD, _SPARE = "hgx-06", "hgx-09"


def _cluster(S):
    for i in range(1, 11):
        rid = f"a{(i + 1) // 2}"
        if rid not in S["racks"]:
            D.add_rack(S, rid, f"Rack {rid.upper()}", power_kw=22.0)
        D.add_server(S, f"hgx-{i:02d}", "xe9680-h200", rid, 2 if i % 2 else 12)
    D.add_nvl72(S, "nvl1")
    D.add_job(S, "j-1501", "moe-pretrain-64gpu", list(_POOL)).update(gpus=64, elastic=True)
    D.add_job(S, "j-1502", "eval-8gpu", ["hgx-10"])
    D.add_job(S, "j-1503", "nvl-inference-32gpu", [f"ct{i:02d}" for i in range(1, 9)], nvlink=True)
    bad = A(S, _BAD)
    bad["gpus"][2]["fault"] = "memory"
    S["orig"] = bad["gpus"][2]["serial"]
    D.event(S, bad, "Critical", "Xid 64 on GPU2: row remapping failure, the GPU baseboard needs replacement")
    _spares(S, "gpu_baseboard")


def _failed_over(S):
    j = S["jobs"]["j-1501"]
    return P(A(S, _BAD)["drains"] >= 1 and j["state"] == "RUNNING" and _SPARE in j["assets"] and _BAD not in j["assets"],
             "j-1501 is not running on the seven healthy servers plus the spare, with the bad server drained")


_lab("dcgpu-cluster-64gpu-spare", _cluster, title="64-GPU Training Is Down: One Server of Eight Failed",
     ticket="moe-pretrain-64gpu (j-1501) spans eight HGX H200 servers over InfiniBand and stopped on a GPU fault in one of them. "
            "hgx-09 is the hot spare. First compare the jobs on the site: an 8-GPU single-server job, a 32-GPU job inside one NVLink "
            "domain and the 64-GPU job across servers. Then take the bad server out, restart j-1501 from its checkpoint on the seven "
            "healthy servers plus the spare, repair the server offline and return it to service as the new spare.",
     tasks=[
         ("compare", "Compare the reach of the jobs with the scale report",
          "Run the Scale report action: note how many GPUs one failed unit stops in each job.",
          lambda S: P(looked(S, "", "site_scale"), "the scale report has not been read")),
         ("failover", "Restart j-1501 on seven healthy servers plus the spare, with the bad server drained",
          "Drain the failed server, then Start job j-1501 with a list of eight servers that includes hgx-09.", _failed_over),
         ("repair", "Replace the GPU baseboard of the drained server and tag the old GPUs",
          "Power off, apply the lockout tag, replace part gpu_baseboard, remove the tag, power on, then tag the removed parts.",
          lambda S: P(tagged(S, S["orig"]) and not any(g["fault"] for g in A(S, _BAD)["gpus"]) and D.up(A(S, _BAD)),
                      "the failed baseboard has not been replaced and sent back")),
         ("spare", "Validate the repaired server and return it as the new spare",
          "Run validation, then return to service. j-1501 stays where it is.",
          lambda S: P(returned(S, _BAD) and running(S, "j-1501") and _BAD not in S["jobs"]["j-1501"]["assets"],
                      "the repaired server has not been validated and returned")),
     ],
     constraints=[lambda S: untouched(S, *[x for x in _POOL if x != _BAD], _SPARE, "hgx-10"),
                  lambda S: P(len(S["spares"]["gpu_baseboard"]) >= 1, "more than one spare GPU baseboard was used"),
                  lambda S: P(running(S, "j-1502", "j-1503") and S["jobs"]["j-1502"]["requeues"] == 0, "another job was interrupted")])


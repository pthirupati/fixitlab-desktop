"""A small deterministic model of one GPU server for the graded GPU and AI-infrastructure labs.

NOTHING HERE IS MEASURED. There is no GPU behind this module: temperatures, clocks, power draw, bandwidth, load times and
memory fit are computed from a handful of formulas over the session state, and the same inputs always give the same numbers.
Every lab says so in its `limitations`, and every number the CLI prints is a modelled number, not a measurement of real hardware.

The state is a plain JSON-able dict (it lives in the Django cache like every other engine session). Pure functions derive
what a command shows from it, so a fix is a change to the state and a grader reads the same state the commands read.
"""

from __future__ import annotations

import hashlib
import re

BASE_CLOCK = 1_793_000_000  # 2026-10-26, the lab clock starts here

# ── SKUs (list-price datasheet values; temperature thresholds are modelled, not datasheet) ───────────────────────────────
SKUS = {
    "a100-80": dict(name="NVIDIA A100-SXM4-80GB", mem=81920, pl_def=400, pl_min=100, pl_max=400, boost=1410, idle_w=62,
                    arch="Ampere", cc="8.0", slow_temp=85, shut_temp=92, hbm="HBM2e"),
    "h100-80": dict(name="NVIDIA H100 80GB HBM3", mem=81559, pl_def=700, pl_min=200, pl_max=700, boost=1980, idle_w=72,
                    arch="Hopper", cc="9.0", slow_temp=87, shut_temp=92, hbm="HBM3"),
    "a100-pcie-80": dict(name="NVIDIA A100 80GB PCIe", mem=81920, pl_def=300, pl_min=150, pl_max=300, boost=1410, idle_w=48,
                         arch="Ampere", cc="8.0", slow_temp=85, shut_temp=92, hbm="HBM2e"),
    "v100-pcie-32": dict(name="Tesla V100-PCIE-32GB", mem=32510, pl_def=250, pl_min=100, pl_max=250, boost=1380, idle_w=40,
                         arch="Volta", cc="7.0", slow_temp=87, shut_temp=92, hbm="HBM2"),
    "l40s": dict(name="NVIDIA L40S", mem=46068, pl_def=350, pl_min=200, pl_max=350, boost=2520, idle_w=36,
                 arch="Ada Lovelace", cc="8.9", slow_temp=88, shut_temp=95, hbm="GDDR6"),
}
BUS_IDS = ["00000000:07:00.0", "00000000:0F:00.0", "00000000:47:00.0", "00000000:4E:00.0",
           "00000000:87:00.0", "00000000:90:00.0", "00000000:B7:00.0", "00000000:BD:00.0"]
# MIG profiles of an A100-SXM4-80GB: id -> (name, compute slices, memory slices, max instances). IDs as printed by
# `nvidia-smi mig -lgip` (19 = 1g.10gb ... 0 = 7g.80gb); slices/instances from NVIDIA's MIG user guide.
MIG_PROFILES = {19: ("1g.10gb", 1, 1, 7), 20: ("1g.10gb+me", 1, 1, 1), 15: ("1g.20gb", 1, 2, 4), 14: ("2g.20gb", 2, 2, 3),
                9: ("3g.40gb", 3, 4, 2), 5: ("4g.40gb", 4, 4, 1), 0: ("7g.80gb", 7, 8, 1)}
# driver branch -> highest CUDA version the driver supports (what `nvidia-smi` prints as "CUDA Version")
DRIVER_CUDA = [(560, "12.6"), (555, "12.5"), (550, "12.4"), (545, "12.3"), (535, "12.2"), (530, "12.1"), (525, "12.0"),
               (520, "11.8"), (515, "11.7"), (510, "11.6"), (470, "11.4"), (450, "11.0")]

XID_CATALOG = {  # NVIDIA XID catalog (docs.nvidia.com/deploy/xid-errors): number -> (official name, immediate action)
    13: ("Graphics Engine Exception", "RESTART_APP"), 31: ("GPU memory page fault", "RESTART_APP"),
    43: ("GPU stopped processing", "IGNORE"), 45: ("Preemptive cleanup, due to previous errors", "WORKFLOW_XID_45"),
    48: ("Double Bit ECC Error", "WORKFLOW_XID_48"), 63: ("GPU memory remapping event", "IGNORE"),
    64: ("GPU memory remapping failure", "RESET_GPU"), 74: ("NVLINK Error", "WORKFLOW_NVLINK_ERR"),
    79: ("GPU has fallen off the bus", "RESTART_BM"), 94: ("Contained memory error", "RESTART_APP"),
    95: ("Uncontained memory error", "RESET_GPU"),
}


def h(*parts) -> str:
    return hashlib.blake2b("|".join(str(p) for p in parts).encode(), digest_size=16).hexdigest()


def uuid_for(seed: str, idx: int) -> str:
    x = h("gpu", seed, idx)
    return f"GPU-{x[:8]}-{x[8:12]}-{x[12:16]}-{x[16:20]}-{x[20:32]}"


def cuda_for_driver(ver: str | None) -> str:
    if not ver:
        return "N/A"
    major = int(ver.split(".")[0])
    for floor, cuda in DRIVER_CUDA:
        if major >= floor:
            return cuda
    return "10.2"


def ver_tuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v or "0"))


def sku_of(g: dict) -> dict:
    return SKUS[g["sku"]]


# ── building a node ─────────────────────────────────────────────────────────────────────────────────────────────────────
def new_gpu(seed: str, idx: int, sku: str) -> dict:
    s = SKUS[sku]
    return {"idx": idx, "sku": sku, "uuid": uuid_for(seed, idx), "bus": BUS_IDS[idx], "pm": True, "ecc": True,
            "ecc_c": {"vol_sbe": 0, "vol_dbe": 0, "agg_sbe": 0, "agg_dbe": 0},
            "retired": {"sbe": 0, "dbe": 0, "pending": False}, "mig_mode": "Disabled", "mig_pending": None, "gis": [],
            "pl": s["pl_def"], "k": 0.085, "pcie": {"gen_max": {"Volta": 3, "Ampere": 4}.get(s["arch"], 5), "w_max": 16, "w_cur": 16},
            "links_up": 12, "off_bus": False, "gtt": None, "locked_clocks": None, "cm": "Default"}


def new_node(seed: str, *, sku: str = "a100-80", gpus: int = 8, hostname: str = "gpu-node-07", driver: str = "535.129.03") -> dict:
    S = {
        "seed": seed, "clock": BASE_CLOCK, "uptime0": 41 * 86400, "boots": 0, "cwd": "/root", "env": {}, "host": {
            "name": hostname, "kernel": "5.15.0-97-generic", "os": "Ubuntu 22.04.4 LTS", "ip": "10.20.40.17"},
        "fs": {}, "dirs": ["/", "/etc", "/etc/systemd/system", "/etc/docker", "/etc/containerd", "/opt", "/srv", "/var/log",
                           "/root", "/tmp", "/usr/local/bin", "/models", "/etc/profile.d"],
        "drv": {"kmod": driver, "lib": driver, "modules": ["nvidia", "nvidia_uvm", "nvidia_modeset", "nvidia_drm"],
                "pkgs": {"nvidia-driver": driver, "nvidia-fabricmanager": driver, "nvidia-container-toolkit": "1.14.6",
                         "docker": "24.0.7", "datacenter-gpu-manager": "3.3.3"}, "avail": ["535.129.03", "550.54.15"]},
        "gpus": [new_gpu(seed, i, sku) for i in range(gpus)], "procs": [], "pid_next": 7000,
        "services": {}, "unit_loaded": {}, "journal": {}, "ports": {}, "kernlog": [],
        "docker": {"runtimes": {"runc": {}}, "default": "runc", "installed": True, "containers": [], "daemon_ok": True},
        "containerd": {"default": "runc", "nvidia": False},
        "k8s": {"nodes": {}, "pods": [], "ds": {}, "deploys": {}, "hpas": {}, "events": [], "applied": {}},
        "prom": {"targets": {}, "adapter": {}}, "nccl": {}, "serving": {}, "boot_state": {},
        "evidence": [], "history": [], "graded": False,
    }
    S["fs"]["/etc/hostname"] = {"c": hostname + "\n", "m": "0644", "o": "root:root"}
    S["fs"]["/etc/os-release"] = {"c": 'PRETTY_NAME="Ubuntu 22.04.4 LTS"\nNAME="Ubuntu"\nVERSION_ID="22.04"\n', "m": "0644", "o": "root:root"}
    return S


# ── evidence, services ──────────────────────────────────────────────────────────────────────────────────────────────────
def note(S: dict, kind: str, target: str = "") -> None:
    ev = S["evidence"]
    ev.append({"kind": kind, "target": str(target), "t": S["clock"]})
    del ev[:-400]


def seen(S: dict, kind: str, target: str | None = None, after: int | None = None) -> bool:
    return any(e["kind"] == kind and (target is None or e["target"] == str(target)) and (after is None or e["t"] >= after)
               for e in S["evidence"])


def advance(S: dict, secs: int) -> None:
    S["clock"] += int(secs)


def add_proc(S: dict, user: str, name: str, cmd: str, gpu: int | list, mem: int, util: int, *, container: str = "",
             age: int = 3600, state: str = "S", pid: int | None = None, prod: bool = False, sig_ok: bool = True) -> dict:
    S["pid_next"] += 17
    p = {"pid": pid or S["pid_next"], "user": user, "name": name, "cmd": cmd, "gpu": gpu if isinstance(gpu, list) else [gpu],
         "mem": mem, "util": util, "container": container, "started": S["clock"] - age, "state": state, "prod": prod}
    S["procs"].append(p)
    return p


def proc(S: dict, pid: int) -> dict | None:
    return next((p for p in S["procs"] if p["pid"] == pid), None)


def gpu_procs(S: dict, idx: int) -> list[dict]:
    return [p for p in S["procs"] if idx in p["gpu"]]


def put_file(S: dict, path: str, content: str, mode: str = "0644", owner: str = "root:root") -> None:
    S["fs"][path] = {"c": content.strip("\n") + "\n", "m": mode, "o": owner}
    d = path.rsplit("/", 1)[0] or "/"
    parts = d.split("/")
    for i in range(1, len(parts) + 1):
        p = "/".join(parts[:i]) or "/"
        if p not in S["dirs"]:
            S["dirs"].append(p)


def svc_add(S: dict, name: str, *, active: bool = False, enabled: bool = True, unit: str = "", desc: str = "") -> None:
    S["services"][name] = {"active": "active" if active else "inactive", "enabled": enabled, "desc": desc or name}
    if unit:
        put_file(S, f"/etc/systemd/system/{name}.service", unit)
        S["unit_loaded"][name] = S["fs"][f"/etc/systemd/system/{name}.service"]["c"]


def jlog(S: dict, name: str, line: str) -> None:
    j = S["journal"].setdefault(name, [])
    j.append(line)
    del j[:-80]


# ── per-GPU derived view (the only place numbers are invented) ──────────────────────────────────────────────────────────
def gpu_util(S: dict, g: dict) -> int:
    return min(100, sum(p["util"] for p in gpu_procs(S, g["idx"])))


def gpu_mem_used(S: dict, g: dict) -> int:
    return sum(p["mem"] for p in gpu_procs(S, g["idx"])) + (0 if not S["drv"]["kmod"] else 4)


def view(S: dict, g: dict) -> dict:
    """What the driver would report for this GPU, computed from state. MODELLED values, not measurements."""
    s = sku_of(g)
    util = gpu_util(S, g)
    demand = s["idle_w"] + (s["pl_def"] * 0.97 - s["idle_w"]) * util / 100
    pl = g["pl"]
    capped = demand > pl + 0.5
    draw = min(demand, pl)
    temp = round(33 + g["k"] * draw)
    slow = g["gtt"] or s["slow_temp"]
    thermal = temp >= slow
    clock = s["boost"] if util else 210
    if util and capped:
        clock = round(s["boost"] * (pl / demand) ** 0.5)
    if util and thermal:
        clock = round(clock * 0.78)
    if g["locked_clocks"]:
        clock = min(clock, g["locked_clocks"])
    reasons = []
    if capped:
        reasons.append("sw_power_cap")
    if thermal:
        reasons.append("sw_thermal_slowdown")
    if not util:
        reasons.append("gpu_idle")
    pc = g["pcie"]
    return {"util": util, "draw": round(draw, 2), "temp": temp, "clock": clock, "boost": s["boost"], "reasons": reasons,
            "mem_used": gpu_mem_used(S, g), "pstate": "P0" if util else "P8", "pcie_gen": pc["gen_max"] if util else 1,
            "perf": round(clock / s["boost"], 3) if util else None, "slow_temp": slow, "demand": round(demand, 1)}


def mig_free(g: dict) -> tuple[int, int]:
    c = m = 0
    for gi in g["gis"]:
        _, cs, ms, _ = MIG_PROFILES[gi["profile"]]
        c += cs
        m += ms
    return 7 - c, 8 - m


def total_gpus(S: dict) -> int:
    return len(S["gpus"])


def fs_read(S: dict, path: str) -> str | None:
    n = S["fs"].get(path)
    return None if n is None else n["c"]

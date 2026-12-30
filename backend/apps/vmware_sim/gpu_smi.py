"""`nvidia-smi` and its relatives over the GPU node model: the default table, -L, -q [-d], --query-gpu / --query-compute-apps /
--query-retired-pages with --format=csv, dmon / pmon, topo -m, nvlink, mig, and the setters (-pm -pl -mig -e -r -lgc -gtt).

Layouts follow NVIDIA's documented output (driver 535-style table, `-q` section names, CSV field names and unit suffixes).
All values come from `gpu_model.view` and the session state: they are modelled, never measured.
"""

from __future__ import annotations

import re
import time

from . import gpu_model as M
from .gpu_shell import R, cmd, fail, flags_and_args, ok

NO_DRIVER = ("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver. Make sure that the latest NVIDIA "
             "driver is installed and running.")
BUSY = ("is currently in use by another process.\n\n1 device is currently being used by one or more other processes (e.g., "
        "Fabric Manager, CUDA application, graphics application such as an X server, or a monitoring application such as "
        "another instance of nvidia-smi). Please first kill all processes using this device and all compute applications "
        "running in the system.")


def nvml_error(S: dict) -> R | None:
    d = S["drv"]
    if not d["kmod"]:
        return fail(NO_DRIVER, 9)
    if d["lib"] != d["kmod"]:
        short = ".".join(d["lib"].split(".")[:2])
        return fail(f"Failed to initialize NVML: Driver/library version mismatch\nNVML library version: {short}", 18)
    return None


def off_bus_error(S: dict) -> R | None:
    for g in S["gpus"]:
        if g["off_bus"]:
            return fail(f"Unable to determine the device handle for GPU{g['bus'][4:]}: Unknown Error", 255)
    return None


def pick(S: dict, spec: str | None) -> list[dict] | None:
    if spec is None:
        return list(S["gpus"])
    out = []
    for tok in spec.split(","):
        tok = tok.strip()
        g = next((g for g in S["gpus"] if tok == str(g["idx"]) or tok.lower() == g["uuid"].lower() or tok.lower() == g["bus"].lower()
                  or tok.lower() == g["bus"][4:].lower()), None)
        if g is None:
            return None
        out.append(g)
    return out


def holders(S: dict, g: dict) -> list[dict]:
    return [p for p in S["procs"] if g["idx"] in p["gpu"]]


def apps(S: dict, g: dict) -> list[dict]:
    return [p for p in holders(S, g) if p.get("cmp", True)]


CM_SHORT = {"Default": "Default", "Exclusive_Process": "E. Process", "Prohibited": "Prohibited"}
CM_NAMES = {"0": "Default", "default": "Default", "3": "Exclusive_Process", "exclusive_process": "Exclusive_Process",
            "2": "Prohibited", "prohibited": "Prohibited"}


def memtxt(v: int) -> str:
    return f"{v}MiB"


def mig_mode(g: dict, pending: bool = False) -> str:
    if not M.mig_table(g):
        return "N/A"
    return (g["mig_pending"] or g["mig_mode"]) if pending else g["mig_mode"]


def mem_clock(g: dict) -> int | str:
    return M.sku_of(g)["mem_clock"] or "N/A"


# ── default table ───────────────────────────────────────────────────────────────────────────────────────────────────────
def table(S: dict, gpus: list[dict]) -> str:
    d = S["drv"]
    L = [time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(S["clock"])) + "       "]
    W = 89
    L += ["+" + "-" * (W - 2) + "+",
          f"| NVIDIA-SMI {d['lib']:<22}Driver Version: {d['kmod']:<13}CUDA Version: {M.cuda_for_driver(d['kmod']):<6}".ljust(W - 1) + "|",
          "|-----------------------------------------+----------------------+----------------------+",
          "| GPU  Name                 Persistence-M | Bus-Id        Disp.A | Volatile Uncorr. ECC |",
          "| Fan  Temp   Perf          Pwr:Usage/Cap |         Memory-Usage | GPU-Util  Compute M. |",
          "|                                         |                      |               MIG M. |",
          "|=========================================+======================+======================|"]
    for g in gpus:
        v, s = M.view(S, g), M.sku_of(g)
        unc = g["ecc_c"]["vol_dbe"] if g["ecc"] else "N/A"
        c1 = f"{g['idx']:>4}  {s['name']:<28}{'On' if g['pm'] else 'Off':>3}  "
        c2 = f" {g['bus']} Off "
        c3 = f"{unc:>21} "
        L.append(f"|{c1:<41}|{c2:<22}|{c3:<22}|")
        mem = f"{v['mem_used']}MiB / {s['mem']}MiB"
        c1 = f" {'N/A':<5}{v['temp']:>3}C  {v['pstate']:>4}{round(v['draw']):>16}W / {g['pl']:>3}W "
        c2 = f"{mem:>21} "
        c3 = f"{str(v['util']) + '%':>9}{CM_SHORT.get(g.get('cm', 'Default'), 'Default'):>12} "
        L.append(f"|{c1:<41}|{c2:<22}|{c3:<22}|")
        L.append(f"|{'':41}|{'':22}|{mig_mode(g):>21} |")
        L.append("+-----------------------------------------+----------------------+----------------------+")
    L += ["", "+" + "-" * (W - 2) + "+", "| Processes:".ljust(W - 1) + "|",
          "|  GPU   GI   CI        PID   Type   Process name                            GPU Memory |",
          "|        ID   ID                                                             Usage      |",
          "|" + "=" * (W - 2) + "|"]
    rows = []
    for g in gpus:
        for p in apps(S, g):
            rows.append(f"|{g['idx']:>5}  N/A  N/A {p['pid']:>10}      {'G' if p.get('gfx') else 'C'}   {p['name'][:38]:<38}{memtxt(p['mem']):>12} |")
    if not rows:
        rows = ["|  No running processes found".ljust(W - 1) + "|"]
    L += rows + ["+" + "-" * (W - 2) + "+"]
    return "\n".join(L)


def list_gpus(S: dict, gpus: list[dict]) -> str:
    out = []
    for g in gpus:
        out.append(f"GPU {g['idx']}: {M.sku_of(g)['name']} (UUID: {g['uuid']})")
        if g["mig_mode"] == "Enabled":
            for gi in g["gis"]:
                for ci in gi["cis"]:
                    name = M.mig_table(g)[gi["profile"]][0]
                    out.append(f"  MIG {name:<10} Device {ci['dev']:>2}: (UUID: {ci['uuid']})")
    return "\n".join(out)


# ── -q ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def kv(k: str, v, ind: int = 8) -> str:
    return " " * ind + f"{k:<34}: {v}"


def active(b: bool) -> str:
    return "Active" if b else "Not Active"


def q_sections(S: dict, g: dict, secs: set[str]) -> list[str]:
    v, s = M.view(S, g), M.sku_of(g)
    o: list[str] = []
    allq = not secs

    def has(n):
        return allq or n in secs
    if allq:
        o += [kv("Product Name", s["name"], 4), kv("Product Brand", "NVIDIA", 4), kv("Persistence Mode", "Enabled" if g["pm"] else "Disabled", 4),
              "    MIG Mode", kv("Current", mig_mode(g)), kv("Pending", mig_mode(g, True)),
              kv("GPU UUID", g["uuid"], 4), kv("Minor Number", g["idx"], 4)]
        if g.get("serial"):
            o.append(kv("Serial Number", g["serial"], 4))
    if has("PERFORMANCE"):
        r = v["reasons"]
        o += ["    Performance State                     : " + v["pstate"], "    Clocks Event Reasons",
              kv("Idle", active("gpu_idle" in r)), kv("Applications Clocks Setting", "Not Active"),
              kv("SW Power Cap", active("sw_power_cap" in r)), kv("HW Slowdown", "Not Active"),
              kv("HW Thermal Slowdown", "Not Active"), kv("HW Power Brake Slowdown", "Not Active"),
              kv("Sync Boost", "Not Active"), kv("SW Thermal Slowdown", active("sw_thermal_slowdown" in r)),
              kv("Display Clock Setting", "Not Active")]
    if has("MEMORY"):
        o += ["    FB Memory Usage", kv("Total", f"{s['mem']} MiB"), kv("Reserved", "570 MiB"), kv("Used", f"{v['mem_used']} MiB"),
              kv("Free", f"{s['mem'] - 570 - v['mem_used']} MiB")]
    if has("PCIE"):
        pc = g["pcie"]
        o += ["    GPU Link Info", "        PCIe Generation", kv("Max", pc["gen_max"], 12), kv("Current", v["pcie_gen"], 12),
              "        Link Width", kv("Max", f"{pc['w_max']}x", 12), kv("Current", f"{pc['w_cur']}x", 12)]
    if has("ECC"):
        e = g["ecc_c"]
        o += ["    Ecc Mode", kv("Current", "Enabled" if g["ecc"] else "Disabled"), kv("Pending", "Enabled" if g["ecc"] else "Disabled"),
              "    ECC Errors", "        Volatile", kv("SRAM Correctable", e["vol_sbe"], 12), kv("SRAM Uncorrectable", e["vol_dbe"], 12),
              "        Aggregate", kv("SRAM Correctable", e["agg_sbe"], 12), kv("SRAM Uncorrectable", e["agg_dbe"], 12)]
    if has("PAGE_RETIREMENT"):
        rt = g["retired"]
        na = M.row_remapping(g)
        o += ["    Retired Pages", kv("Single Bit ECC", "N/A" if na else rt["sbe"]), kv("Double Bit ECC", "N/A" if na else rt["dbe"]),
              kv("Pending Page Blacklist", "N/A" if na else "Yes" if rt["pending"] else "No")]
    if has("ROW_REMAPPER") and M.row_remapping(g):
        rm = g.get("remap", {})
        o += ["    Remapped Rows", kv("Correctable Error", rm.get("cor", 0)), kv("Uncorrectable Error", rm.get("unc", 0)),
              kv("Pending", "Yes" if rm.get("pending") else "No"), kv("Remapping Failure Occurred", "Yes" if rm.get("failed") else "No")]
    elif has("ROW_REMAPPER"):
        o += ["    Remapped Rows                         : N/A"]
    if has("TEMPERATURE"):
        o += ["    Temperature", kv("GPU Current Temp", f"{v['temp']} C"), kv("GPU Shutdown Temp", f"{s['shut_temp']} C"),
              kv("GPU Slowdown Temp", f"{v['slow_temp']} C"), kv("GPU Max Operating Temp", f"{v['slow_temp'] - 2} C")]
    if has("POWER"):
        o += ["    GPU Power Readings", kv("Power Draw", f"{v['draw']:.2f} W"), kv("Current Power Limit", f"{g['pl']:.2f} W"),
              kv("Requested Power Limit", f"{g['pl']:.2f} W"), kv("Default Power Limit", f"{s['pl_def']:.2f} W"),
              kv("Min Power Limit", f"{s['pl_min']:.2f} W"), kv("Max Power Limit", f"{s['pl_max']:.2f} W")]
    if has("CLOCK"):
        o += ["    Clocks", kv("SM", f"{v['clock']} MHz"), kv("Memory", f"{mem_clock(g)} MHz" if M.sku_of(g)["mem_clock"] else "N/A"), "    Max Clocks", kv("SM", f"{s['boost']} MHz")]
        if g["locked_clocks"]:
            o += ["    Locked Clocks (nvidia-smi -lgc; modelled field)", kv("Graphics Max", f"{g['locked_clocks']} MHz")]
    if has("COMPUTE") or allq:
        o += [kv("Compute Mode", g.get("cm", "Default"), 4)]
    if has("UTILIZATION") or allq:
        o += ["    Utilization", kv("Gpu", f"{v['util']} %"), kv("Memory", f"{min(100, v['util'] // 2)} %")]
    if has("PIDS") or allq:
        o.append("    Processes" + (" : None" if not apps(S, g) else ""))
        for p in apps(S, g):
            o += [kv("Process ID", p["pid"], 8), kv("Type", "G" if p.get("gfx") else "C", 12), kv("Name", p["name"], 12), kv("Used GPU Memory", f"{p['mem']} MiB", 12)]
    return o


def q_text(S: dict, gpus: list[dict], secs: set[str]) -> str:
    o = ["", "==============NVSMI LOG==============", "", f"Timestamp                                 : {time.strftime('%a %b %d %H:%M:%S %Y', time.gmtime(S['clock']))}",
         f"Driver Version                            : {S['drv']['kmod']}", f"CUDA Version                              : {M.cuda_for_driver(S['drv']['kmod'])}",
         "", f"Attached GPUs                             : {len(S['gpus'])}"]
    for g in gpus:
        o += [f"GPU {g['bus']}"] + q_sections(S, g, secs) + [""]
    return "\n".join(o)


# ── --query-gpu ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _reason(name):
    return lambda S, g, v: "Active" if name in v["reasons"] else "Not Active"


FIELDS = {  # field -> (unit, fn(S,g,v) -> raw value)
    "index": ("", lambda S, g, v: g["idx"]), "name": ("", lambda S, g, v: M.sku_of(g)["name"]),
    "uuid": ("", lambda S, g, v: g["uuid"]), "serial": ("", lambda S, g, v: g.get("serial", "[N/A]")), "pci.bus_id": ("", lambda S, g, v: g["bus"]),
    "driver_version": ("", lambda S, g, v: S["drv"]["kmod"]), "count": ("", lambda S, g, v: len(S["gpus"])),
    "persistence_mode": ("", lambda S, g, v: "Enabled" if g["pm"] else "Disabled"), "pstate": ("", lambda S, g, v: v["pstate"]),
    "temperature.gpu": ("", lambda S, g, v: v["temp"]), "fan.speed": ("%", lambda S, g, v: "[N/A]"),
    "power.draw": ("W", lambda S, g, v: f"{v['draw']:.2f}"), "power.limit": ("W", lambda S, g, v: f"{g['pl']:.2f}"),
    "enforced.power.limit": ("W", lambda S, g, v: f"{g['pl']:.2f}"),
    "power.default_limit": ("W", lambda S, g, v: f"{M.sku_of(g)['pl_def']:.2f}"),
    "power.min_limit": ("W", lambda S, g, v: f"{M.sku_of(g)['pl_min']:.2f}"), "power.max_limit": ("W", lambda S, g, v: f"{M.sku_of(g)['pl_max']:.2f}"),
    "memory.total": ("MiB", lambda S, g, v: M.sku_of(g)["mem"]), "memory.used": ("MiB", lambda S, g, v: v["mem_used"]),
    "memory.free": ("MiB", lambda S, g, v: M.sku_of(g)["mem"] - 570 - v["mem_used"]),
    "utilization.gpu": ("%", lambda S, g, v: v["util"]), "utilization.memory": ("%", lambda S, g, v: min(100, v["util"] // 2)),
    "clocks.sm": ("MHz", lambda S, g, v: v["clock"]), "clocks.current.sm": ("MHz", lambda S, g, v: v["clock"]),
    "clocks.max.sm": ("MHz", lambda S, g, v: v["boost"]), "clocks.mem": ("MHz", lambda S, g, v: M.sku_of(g)["mem_clock"] or "[N/A]"),
    "clocks_throttle_reasons.active": ("", lambda S, g, v: "0x" + format(
        (1 if "gpu_idle" in v["reasons"] else 0) | (4 if "sw_power_cap" in v["reasons"] else 0) | (0x20 if "sw_thermal_slowdown" in v["reasons"] else 0), "016X")),
    "clocks_throttle_reasons.gpu_idle": ("", _reason("gpu_idle")), "clocks_throttle_reasons.sw_power_cap": ("", _reason("sw_power_cap")),
    "clocks_throttle_reasons.hw_slowdown": ("", lambda S, g, v: "Not Active"),
    "clocks_throttle_reasons.hw_thermal_slowdown": ("", lambda S, g, v: "Not Active"),
    "clocks_throttle_reasons.sw_thermal_slowdown": ("", _reason("sw_thermal_slowdown")),
    "ecc.mode.current": ("", lambda S, g, v: "Enabled" if g["ecc"] else "Disabled"),
    "ecc.mode.pending": ("", lambda S, g, v: "Enabled" if g["ecc"] else "Disabled"),
    "ecc.errors.corrected.volatile.total": ("", lambda S, g, v: g["ecc_c"]["vol_sbe"]),
    "ecc.errors.uncorrected.volatile.total": ("", lambda S, g, v: g["ecc_c"]["vol_dbe"]),
    "ecc.errors.corrected.aggregate.total": ("", lambda S, g, v: g["ecc_c"]["agg_sbe"]),
    "ecc.errors.uncorrected.aggregate.total": ("", lambda S, g, v: g["ecc_c"]["agg_dbe"]),
    "retired_pages.single_bit_ecc.count": ("", lambda S, g, v: "[N/A]" if M.row_remapping(g) else g["retired"]["sbe"]),
    "retired_pages.double_bit.count": ("", lambda S, g, v: "[N/A]" if M.row_remapping(g) else g["retired"]["dbe"]),
    "retired_pages.pending": ("", lambda S, g, v: "[N/A]" if M.row_remapping(g) else "Yes" if g["retired"]["pending"] else "No"),
    "mig.mode.current": ("", lambda S, g, v: mig_mode(g) if M.mig_table(g) else "[N/A]"),
    "mig.mode.pending": ("", lambda S, g, v: mig_mode(g, True) if M.mig_table(g) else "[N/A]"),
    "pcie.link.gen.current": ("", lambda S, g, v: v["pcie_gen"]), "pcie.link.gen.max": ("", lambda S, g, v: g["pcie"]["gen_max"]),
    "pcie.link.width.current": ("", lambda S, g, v: g["pcie"]["w_cur"]), "pcie.link.width.max": ("", lambda S, g, v: g["pcie"]["w_max"]),
    "compute_mode": ("", lambda S, g, v: g.get("cm", "Default")), "display_active": ("", lambda S, g, v: "Disabled"),
    "timestamp": ("", lambda S, g, v: time.strftime("%Y/%m/%d %H:%M:%S.000", time.gmtime(S["clock"]))),
}
ALIASES = {"clocks_event_reasons." + k.split(".", 1)[1]: k for k in FIELDS if k.startswith("clocks_throttle_reasons.")}
ALIASES["power.management"] = "power.limit"


def csv_out(S: dict, header: list[str], rows: list[list], opts: set[str]) -> str:
    out = [] if "noheader" in opts else [", ".join(header)]
    out += [", ".join(str(c) for c in r) for r in rows]
    return "\n".join(out)


def query_gpu(S: dict, gpus: list[dict], fields: str, fmt: str) -> R:
    names = [f.strip() for f in fields.split(",") if f.strip()]
    opts = set(fmt.split(",")[1:]) if fmt.startswith("csv") else set()
    if not fmt.startswith("csv"):
        return fail("Option \"--format=csv\" is required. Please run 'nvidia-smi --help-query-gpu' for more information.")
    for n in names:
        key = ALIASES.get(n, n)
        if key not in FIELDS:
            return fail(f"Field \"{n}\" is not a valid field to query.", 2)
    hdr, rows = [], []
    for n in names:
        unit = FIELDS[ALIASES.get(n, n)][0]
        hdr.append(f"{n} [{unit}]" if unit and "nounits" not in opts else n)
    for g in gpus:
        v, row = M.view(S, g), []
        for n in names:
            u, fn = FIELDS[ALIASES.get(n, n)]
            val = fn(S, g, v)
            row.append(f"{val} {u}" if u and "nounits" not in opts and not str(val).startswith("[") else val)
        rows.append(row)
    M.note(S, "smi-query", fields)
    return ok(csv_out(S, hdr, rows, opts))


def query_apps(S: dict, gpus: list[dict], fields: str, fmt: str) -> R:
    names = [f.strip() for f in fields.split(",") if f.strip()]
    opts = set(fmt.split(",")[1:])
    known = {"pid": ("", lambda p, g: p["pid"]), "process_name": ("", lambda p, g: p["name"]),
             "used_gpu_memory": ("MiB", lambda p, g: p["mem"]), "used_memory": ("MiB", lambda p, g: p["mem"]),
             "gpu_uuid": ("", lambda p, g: g["uuid"]), "gpu_bus_id": ("", lambda p, g: g["bus"]), "gpu_name": ("", lambda p, g: M.sku_of(g)["name"])}
    for n in names:
        if n not in known:
            return fail(f"Field \"{n}\" is not a valid field to query.", 2)
    hdr = [f"{n} [{known[n][0]}]" if known[n][0] and "nounits" not in opts else n for n in names]
    rows = []
    for g in gpus:
        for p in [q for q in apps(S, g) if not q.get("gfx")]:
            rows.append([(f"{known[n][1](p, g)} {known[n][0]}" if known[n][0] and "nounits" not in opts else known[n][1](p, g)) for n in names])
    M.note(S, "smi-compute-apps")
    return ok(csv_out(S, hdr, rows, opts))


REMAP_FIELDS = {
    "gpu_bus_id": lambda g, rm: g["bus"], "gpu_uuid": lambda g, rm: g["uuid"],
    "remapped_rows.correctable": lambda g, rm: rm.get("cor", 0), "remapped_rows.uncorrectable": lambda g, rm: rm.get("unc", 0),
    "remapped_rows.pending": lambda g, rm: "Yes" if rm.get("pending") else "No", "remapped_rows.failure": lambda g, rm: "Yes" if rm.get("failed") else "No",
}


def query_remapped(S: dict, gpus: list[dict], fields: str, fmt: str) -> R:
    names = [f.strip() for f in fields.split(",") if f.strip()]
    if not fmt.startswith("csv"):
        return fail("Option \"--format=csv\" is required.")
    for n in names:
        if n not in REMAP_FIELDS:
            return fail(f"Field \"{n}\" is not a valid field to query.", 2)
    rows = [[REMAP_FIELDS[n](g, g.get("remap", {})) if M.row_remapping(g) or n.startswith("gpu_") else "[N/A]" for n in names]
            for g in gpus]
    M.note(S, "smi-remapped-rows")
    return ok(csv_out(S, names, rows, set(fmt.split(",")[1:])))


def dmon(S: dict, gpus: list[dict], count: int) -> str:
    o = ["# gpu    pwr  gtemp  mtemp     sm    mem    enc    dec    jpg    ofa   mclk   pclk",
         "# Idx      W      C      C      %      %      %      %      %      %    MHz    MHz"]
    for _ in range(count):
        for g in gpus:
            v = M.view(S, g)
            o.append(f"{g['idx']:>5}{round(v['draw']):>7}{v['temp']:>7}{'-':>7}{v['util']:>7}{min(100, v['util'] // 2):>7}{0:>7}{0:>7}{0:>7}{0:>7}{mem_clock(g):>7}{v['clock']:>7}")
    return "\n".join(o)


def pmon(S: dict, gpus: list[dict], count: int) -> str:
    o = ["# gpu         pid   type     sm    mem    enc    dec    jpg    ofa    command",
         "# Idx           #    C/G      %      %      %      %      %      %    name"]
    for _ in range(count):
        for g in gpus:
            ps = apps(S, g)
            if not ps:
                o.append(f"{g['idx']:>5}{'-':>12}{'-':>7}{'-':>7}{'-':>7}{'-':>7}{'-':>7}{'-':>7}{'-':>7}{'-':>11}")
            for p in ps:
                o.append(f"{g['idx']:>5}{p['pid']:>12}{'C':>7}{p['util']:>7}{min(100, p['util'] // 2):>7}{'-':>7}{'-':>7}{'-':>7}{'-':>7}  {p['name'][:14]}")
    return "\n".join(o)


# ── topo / nvlink ───────────────────────────────────────────────────────────────────────────────────────────────────────
def fabric_ok(S: dict) -> bool:
    if not S.get("nvswitch"):
        return True
    fm = S["services"].get("nvidia-fabricmanager")
    return bool(fm and fm["active"] == "active")


def topo(S: dict) -> str:
    n = len(S["gpus"])
    hdr = "\t".join(f"GPU{i}" for i in range(n))
    o = [f"\t{hdr}\tCPU Affinity\tNUMA Affinity"]
    for i, gi in enumerate(S["gpus"]):
        row = []
        for j, gj in enumerate(S["gpus"]):
            if i == j:
                row.append(" X ")
            elif fabric_ok(S) and min(gi["links_up"], gj["links_up"]):
                row.append(f"NV{min(gi['links_up'], gj['links_up'])}")
            else:
                row.append("SYS" if (i < 4) != (j < 4) else "NODE")
        o.append(f"GPU{i}\t" + "\t".join(row) + f"\t{'0-63' if i < 4 else '64-127'}\t{0 if i < 4 else 1}")
    o += ["", "Legend:", "", "  X    = Self", "  SYS  = Connection traversing PCIe as well as the SMP interconnect between NUMA nodes (e.g., QPI/UPI)",
          "  NODE = Connection traversing PCIe as well as the interconnect between PCIe Host Bridges within a NUMA node",
          "  NV#  = Connection traversing a bonded set of # NVLinks"]
    return "\n".join(o)


def nvlink_status(S: dict, gpus: list[dict]) -> str:
    o = []
    live = fabric_ok(S)
    for g in gpus:
        o.append(f"GPU {g['idx']}: {M.sku_of(g)['name']} (UUID: {g['uuid']})")
        s = M.sku_of(g)
        down = g.get("links_down", [])
        for k in range(s["nvlinks"]):
            up = live and k not in down and k < g["links_up"] + len(down)
            o.append(f"\t Link {k}: {s['nvlink_gbs']} GB/s" if up else f"\t Link {k}: <inactive>")
    return "\n".join(o)


# ── MIG ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def profile_arg(tok: str, g: dict) -> int | None:
    tok = tok.strip()
    table_ = M.mig_table(g)
    if tok.isdigit() and int(tok) in table_:
        return int(tok)
    for pid, (name, *_r) in table_.items():
        if tok == name:
            return pid
    return None


def mig_cmd(S: dict, args: list[str]) -> R:
    ival = next((args[k + 1] for k, a in enumerate(args) if a == "-i" and k + 1 < len(args)), None)
    gpus = pick(S, ival) if ival is not None else list(S["gpus"])
    if gpus is None:
        return fail("Unable to find GPU: invalid GPU index")
    sub = next((a for a in args if a in ("-lgip", "-lgi", "-lci", "-cgi", "-cci", "-dgi", "-dci", "-lcip")), None)
    out: list[str] = []
    for g in gpus:
        profiles = M.mig_table(g)
        if not profiles:
            return fail(f"MIG is not supported on GPU {g['idx']} ({M.sku_of(g)['name']}).", 3)
        if sub == "-lgip":
            M.note(S, "mig-lgip")
            for pid in (19, 20, 15, 14, 9, 5, 0):
                n, cs, ms, mx = profiles[pid]
                out.append(f"GPU {g['idx']:>2} Profile ID {pid:>2} ({n}) Instances: {mx}  slices {cs}c.{ms}m")
            continue
        if g["mig_mode"] != "Enabled":
            if sub in ("-lgi", "-lci"):
                out.append("No MIG-enabled devices found.")
                continue
            return fail(f"Unable to create/destroy instances on GPU {g['idx']}: MIG mode is not enabled (nvidia-smi -i {g['idx']} -mig 1)")
        if sub == "-lgi":
            out += ["+-------------------------------------------------------+", "| GPU instances:                                        |",
                    "| GPU   Name             Profile  Instance   Placement  |", "|                          ID       ID       Start:Size |",
                    "|=======================================================|"]
            for gi in g["gis"]:
                n = profiles[gi["profile"]][0]
                out.append(f"| {g['idx']:>3}  MIG {n:<12}{gi['profile']:>6}{gi['gi']:>9}{gi['start']:>11}:{profiles[gi['profile']][2]:<2}     |")
            if not g["gis"]:
                out.append("No GPU instances found.")
        elif sub == "-lci":
            for gi in g["gis"]:
                for ci in gi["cis"]:
                    out.append(f"GPU {g['idx']} GI {gi['gi']} CI {ci['ci']} {profiles[gi['profile']][0]}")
        elif sub in ("-cgi", "-cci"):
            lst = ""
            for i, a in enumerate(args):
                if a in ("-cgi", "--create-gpu-instance") and i + 1 < len(args):
                    lst = args[i + 1]
            toks = [t for t in lst.split(",") if t]
            if not toks:
                return fail("Error: profile list required, e.g. nvidia-smi mig -cgi 19,19 -C")
            for t in toks:
                pid = profile_arg(t, g)
                if pid is None:
                    return fail(f"Invalid profile {t}. Run 'nvidia-smi mig -lgip' to list profiles.")
                n, cs, ms, mx = profiles[pid]
                fc, fm = M.mig_free(g)
                same = sum(1 for gi in g["gis"] if gi["profile"] == pid)
                if cs > fc or ms > fm or same >= mx:
                    return fail(f"Unable to create a GPU instance on GPU {g['idx']:>2} using profile {pid:>2}: Insufficient Resources")
                gid = max([gi["gi"] for gi in g["gis"]] + [0]) + 1
                start = sum(profiles[gi["profile"]][2] for gi in g["gis"])
                gi = {"gi": gid, "profile": pid, "start": start, "cis": []}
                g["gis"].append(gi)
                out.append(f"Successfully created GPU instance ID {gid:>2} on GPU {g['idx']:>2} using profile MIG {n} (ID {pid:>2})")
                if "-C" in args or sub == "-cci":
                    ci = {"ci": 0, "dev": sum(len(x["cis"]) for x in g["gis"]), "uuid": "MIG-" + M.h("mig", g["uuid"], gid)[:8] + "-" + M.h("mig", gid)[8:12] + "-" + M.h("mig", gid)[12:16] + "-" + M.h("mig", gid)[16:20] + "-" + M.h("mig", g["uuid"], gid)[20:32]}
                    gi["cis"].append(ci)
                    out.append(f"Successfully created compute instance ID  0 on GPU {g['idx']:>2} GPU instance ID {gid:>2} using profile MIG {n} (ID  2)")
            M.note(S, "mig-create", g["idx"])
        elif sub in ("-dgi", "-dci"):
            if sub == "-dgi" and any(gi["cis"] for gi in g["gis"]):
                return fail(f"Unable to destroy GPU instance: In use by another client (destroy compute instances first: nvidia-smi mig -dci)")
            if sub == "-dci":
                for gi in g["gis"]:
                    for ci in gi["cis"]:
                        out.append(f"Successfully destroyed compute instance ID {ci['ci']:>2} from GPU {g['idx']:>2} GPU instance ID {gi['gi']:>2}")
                    gi["cis"] = []
            else:
                for gi in g["gis"]:
                    out.append(f"Successfully destroyed GPU instance ID {gi['gi']:>2} from GPU {g['idx']:>2}")
                g["gis"] = []
            M.note(S, "mig-destroy", g["idx"])
        else:
            return fail("Usage: nvidia-smi mig [options]: -lgip -lgi -lci -cgi <profiles> [-C] -dci -dgi (-i <gpu>)")
    return ok("\n".join(out))


# ── setters ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def reset_gpu(S: dict, g: dict) -> None:
    g["pl"] = M.sku_of(g)["pl_def"]
    g["pm"] = False
    g["cm"], g["locked_clocks"] = "Default", None
    g["ecc_c"]["vol_sbe"] = g["ecc_c"]["vol_dbe"] = 0
    if g["retired"]["pending"]:
        g["retired"]["dbe"] += 1
        g["retired"]["pending"] = False
        g["ecc_c"]["vol_dbe"] = 0
        S["kernlog"].append(f"[{S['clock'] % 100000}.000000] NVRM: GPU at PCI:{g['bus'][4:].lower()}: GPU-{g['uuid'][4:]}: page retirement applied after reset")
    if g["mig_pending"]:
        g["mig_mode"], g["mig_pending"] = g["mig_pending"], None
        g["gis"] = [] if g["mig_mode"] == "Disabled" else g["gis"]
    for kind in ("cc", "ppcie"):  # a confidential-computing mode set without a reset takes effect now
        if g.get(f"{kind}_pending"):
            g[f"{kind}_mode"] = g.pop(f"{kind}_pending")


def setter(S: dict, args: list[str]) -> R | None:
    ival = next((args[k + 1] for k, a in enumerate(args) if a in ("-i", "--id") and k + 1 < len(args)), None)
    gpus = pick(S, ival) if ival is not None else list(S["gpus"])
    if gpus is None:
        return fail("Unable to find GPU: no GPU matches the -i argument (use an index, UUID or PCI bus id)", 6)
    out: list[str] = []
    it = iter(range(len(args)))
    for k in it:
        a = args[k]
        nxt = args[k + 1] if k + 1 < len(args) else ""
        if a in ("-pm", "--persistence-mode"):
            on = nxt == "1"
            for g in gpus:
                g["pm"] = on
                out.append(f"{'Enabled' if on else 'Disabled'} persistence mode for GPU {g['bus']}.")
            out.append("Warning: persistence mode is deprecated and will be removed in a future release. Please use nvidia-persistenced instead.")
            out.append("All done.")
            M.note(S, "smi-pm", nxt)
        elif a in ("-pl", "--power-limit"):
            try:
                w = float(nxt)
            except ValueError:
                return fail("Invalid power limit value.", 2)
            for g in gpus:
                s = M.sku_of(g)
                if not s["pl_min"] <= w <= s["pl_max"]:
                    out.append(f"Provided power limit {w:.2f} W is not a valid power limit which should be between {s['pl_min']} W and {s['pl_max']} W for GPU {g['bus']}")
                    out.append("Terminating early due to previous errors.")
                    return R("\n".join(out) + "\n", "", 4)
            for g in gpus:
                out.append(f"Power limit for GPU {g['bus']} was set to {w:.2f} W from {g['pl']:.2f} W.")
                g["pl"] = w
            out.append("All done.")
            M.note(S, "smi-pl", ",".join(str(g["idx"]) for g in gpus))
        elif a in ("-e", "--ecc-config"):
            for g in gpus:
                g["ecc"] = nxt == "1"
                out.append(f"{'Enabled' if g['ecc'] else 'Disabled'} ECC support for GPU {g['bus']}.\nWarning: persistence/ECC change takes effect after a GPU reset or reboot.")
        elif a in ("-mig", "--multi-instance-gpu"):
            want = "Enabled" if nxt == "1" else "Disabled"
            for g in gpus:
                if g["off_bus"]:
                    continue
                if not M.mig_table(g):
                    out.append(f"Unable to {'enable' if want == 'Enabled' else 'disable'} MIG Mode for GPU {g['bus']}: Not Supported")
                    continue
                if want == "Disabled" and g["gis"]:
                    return fail(f"Unable to disable MIG Mode for GPU {g['bus']}: In use by another client\nDestroy the compute and GPU instances first.\nTerminating early due to previous errors.", 19)
                busy = holders(S, g)
                if want == "Enabled" and any(p.get("cmp", True) for p in busy):
                    return fail(f"Unable to enable MIG Mode for GPU {g['bus']}: In use by another client\nTerminating early due to previous errors.", 19)
                if busy:
                    g["mig_pending"] = want
                    out.append(f"Warning: MIG mode is in pending {want.lower()[:-1] + 'e'} state for GPU {g['bus']}:In use by another client")
                    out.append(f"Reboot the system or try nvidia-smi --gpu-reset to make MIG mode effective on GPU {g['bus']}")
                else:
                    g["mig_mode"] = want
                    out.append(f"{want} MIG Mode for GPU {g['bus']}")
            out.append("All done.")
            M.note(S, "smi-mig-mode", nxt)
        elif a in ("-r", "--gpu-reset"):
            tgt = gpus
            blocked = [g for g in tgt if holders(S, g)]
            if blocked:
                g = blocked[0]
                return fail(f"GPU {g['bus']} {BUSY}", 255)
            for g in tgt:
                reset_gpu(S, g)
                out.append(f"GPU {g['bus']} was successfully reset.")
            out.append("All done.")
            M.note(S, "smi-reset", ",".join(str(g["idx"]) for g in tgt))
        elif a in ("-c", "--compute-mode"):
            mode = CM_NAMES.get(nxt.lower())
            if mode is None:
                return fail(f"Invalid compute mode '{nxt}'. Valid values are 0/DEFAULT, 2/PROHIBITED, 3/EXCLUSIVE_PROCESS.", 2)
            for g in gpus:
                g["cm"] = mode
                out.append(f"Set compute mode to {mode.upper()} for GPU {g['bus']}.")
            out.append("All done.")
            M.note(S, "smi-compute-mode", mode)
        elif a in ("-lgc", "--lock-gpu-clocks"):
            try:
                hi = int(nxt.split(",")[-1])
            except ValueError:
                return fail("Invalid clock value.", 2)
            for g in gpus:
                g["locked_clocks"] = hi
                out.append(f"GPU clocks set to \"(gpuClkMin {nxt.split(',')[0]}, gpuClkMax {hi})\" for GPU {g['bus']}")
            out.append("All done.")
        elif a in ("-rgc", "--reset-gpu-clocks"):
            for g in gpus:
                g["locked_clocks"] = None
                out.append(f"All done.")
        elif a in ("-gtt", "--gpu-target-temp"):
            for g in gpus:
                g["gtt"] = int(nxt)
                out.append(f"GPU Target Temperature Threshold for GPU {g['bus']} was set to {nxt} C")
            M.note(S, "smi-gtt", nxt)
    return ok("\n".join(out)) if out else None


@cmd("nvidia-smi")
def nvidia_smi(S, args, stdin, env):
    e = nvml_error(S)
    if e:
        return e
    if "-h" in args or "--help" in args:
        return ok("NVIDIA System Management Interface -- v" + S["drv"]["lib"] + "\nNVSMI provides monitoring information for Tesla and select Quadro devices.\nUsage: nvidia-smi [OPTION1 [ARG1]] [OPTION2 [ARG2]] ...")
    lost_any = [g for g in S["gpus"] if g["off_bus"]]
    if lost_any and not any(a in ("-i", "--id") or a.startswith("--id=") for a in args):
        M.note(S, "smi-lost")
        return fail(f"Unable to determine the device handle for GPU{lost_any[0]['bus'][4:]}: Unknown Error", 255)
    if args and args[0] == "dmon":
        fl, val, _ = flags_and_args(args[1:], "ic")
        gp = pick(S, val.get("i")) or list(S["gpus"])
        M.note(S, "smi-dmon")
        return ok(dmon(S, gp, int(val.get("c", 3))))
    if args and args[0] == "pmon":
        fl, val, _ = flags_and_args(args[1:], "ic")
        gp = pick(S, val.get("i")) or list(S["gpus"])
        M.note(S, "smi-pmon")
        return ok(pmon(S, gp, int(val.get("c", 1))))
    if args and args[0] == "topo":
        M.note(S, "smi-topo")
        return ok(topo(S))
    if args and args[0] == "nvlink":
        fl, val, _ = flags_and_args(args[1:], "i")
        gp = pick(S, val.get("i")) or list(S["gpus"])
        M.note(S, "smi-nvlink")
        return ok(nvlink_status(S, gp))
    if args and args[0] == "mig":
        return mig_cmd(S, args[1:])
    qg = next((a for a in args if a.startswith("--query-gpu=")), None)
    qa = next((a for a in args if a.startswith("--query-compute-apps=")), None)
    qr = next((a for a in args if a.startswith("--query-retired-pages=")), None)
    fmt = next((a.split("=", 1)[1] for a in args if a.startswith("--format=")), "")
    iv = None
    for i, a in enumerate(args):
        if a in ("-i", "--id") and i + 1 < len(args):
            iv = args[i + 1]
        elif a.startswith("--id="):
            iv = a.split("=", 1)[1]
    gpus = pick(S, iv)
    if gpus is None:
        return fail("Unable to determine the device handle for GPU: not found (use -L to list devices)", 6)
    lost = [g for g in gpus if g["off_bus"]]
    if lost:
        M.note(S, "smi-lost")
        return fail(f"Unable to determine the device handle for GPU{lost[0]['bus'][4:]}: Unknown Error", 255)
    qm = next((a for a in args if a.startswith("--query-remapped-rows=")), None)
    if qm:
        return query_remapped(S, gpus, qm.split("=", 1)[1], fmt)
    if qg:
        return query_gpu(S, gpus, qg.split("=", 1)[1], fmt)
    if qa:
        return query_apps(S, gpus, qa.split("=", 1)[1], fmt)
    if qr:
        rows = []
        for g in [g for g in gpus if not M.row_remapping(g)]:
            for k in range(g["retired"]["sbe"]):
                rows.append([g["uuid"], f"0x{(0x1a000 + 37 * k + g['idx']):08x}", "Single Bit ECC"])
            for k in range(g["retired"]["dbe"]):
                rows.append([g["uuid"], f"0x{(0x2c000 + 91 * k + g['idx']):08x}", "Double Bit ECC"])
        M.note(S, "smi-retired-pages")
        return ok(csv_out(S, ["gpu_uuid", "retired_pages.address", "retired_pages.cause"], rows, set(fmt.split(",")[1:])))
    changed = setter(S, args)
    if changed:
        return changed
    if "-L" in args or "--list-gpus" in args:
        M.note(S, "smi-L")
        return ok(list_gpus(S, gpus))
    if "-q" in args or "--query" in args:
        secs: set[str] = set()
        for i, a in enumerate(args):
            if a in ("-d", "--display") and i + 1 < len(args):
                secs = {s.strip().upper() for s in args[i + 1].split(",")}
        M.note(S, "smi-q", ",".join(sorted(secs)) or "ALL")
        return ok(q_text(S, gpus, secs))
    M.note(S, "smi")
    return ok(table(S, gpus))

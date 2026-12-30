"""amd-smi, rocm-smi and rocminfo over the AMD node record.

Subcommands and flags follow AMD's documentation (rocm.docs.amd.com/projects/amdsmi, the rocm-smi help). Only those listed
here are implemented, the column layout is this lab's own, and values with no modelled source read N/A. Changes
(`amd-smi set`, `amd-smi reset`, `rocm-smi --set...`) belong to the fault that needs them, so they are handled there.
"""
from __future__ import annotations

from .. import load_fleet
from ... import gpu_model as M
from ... import gpu_shell as sh
from . import node as N

NVIDIA_TOOLS = ("nvidia-smi", "dcgmi", "nvidia-ctk", "nvidia-bug-report.sh")


def _missing(name: str) -> sh.R:
    return sh.fail(f"bash: {name}: command not found", 127)


def guard_nvidia_tools() -> None:
    """An AMD host has no NVIDIA tools installed."""
    for name in NVIDIA_TOOLS:
        orig = sh.COMMANDS.get(name)
        if orig is None or getattr(orig, "_amd_guard", False):
            continue

        def run(S, args, stdin, env, _orig=orig, _name=name):
            return _missing(_name) if load_fleet(S) else _orig(S, args, stdin, env)

        run._amd_guard = True
        sh.COMMANDS[name] = run


def _usage(tool: str, args: list[str]) -> sh.R:
    return sh.fail(f"{tool}: unsupported arguments in this lab: {' '.join(args)}", 2)


def _no_driver(tool: str) -> sh.R:
    return sh.fail(f"{tool}: amdgpu driver is not loaded (amdgpu not found in modules)", 2)


def _metric(node, g, p, what):
    """Modelled values: idle figures plus the load of the processes on the card."""
    load = 1 if any(g["idx"] in pr["gpu"] for pr in node.get("_procs", [])) else 0
    if what in ("-t", "--temperature"):
        hot = g.get("hot")
        return ["TEMPERATURE:", f"    EDGE: {'N/A'}", f"    HOTSPOT: {g.get('temp', 104 if hot else 48 + 20 * load)} C", f"    MEM: {88 if hot else 42 + 14 * load} C"]
    if what in ("-p", "--power"):
        return ["POWER:", f"    SOCKET_POWER: {g.get('draw', min(g['power_cap'], 140 + 500 * load))} W", f"    POWER_CAP: {g['power_cap']} W"]
    if what in ("-e", "--ecc"):
        return ["ECC:", f"    TOTAL_CORRECTABLE_COUNT: {g.get('ce', 0)}", f"    TOTAL_UNCORRECTABLE_COUNT: {g.get('ue', 0)}"]
    return ["THROTTLE:", f"    PROCHOT_RESIDENCY_ACC: {'increasing' if g.get('hot') else 0}", f"    PPT_RESIDENCY_ACC: {'increasing' if g['power_cap'] < N.sku(node)['tbp_w'] else 0}"]


METRICS = ("-t", "--temperature", "-p", "--power", "-e", "--ecc", "-T", "--throttle")


def _selected(node: dict, rest: list[str]) -> tuple[list[dict], list[str]] | None:
    """Split a `-g <n|all>` selector from the other arguments."""
    rest = list(rest)
    cards = N.present(node)
    for flag in ("-g", "--gpu"):
        if flag in rest:
            i = rest.index(flag)
            if i + 1 >= len(rest):
                return None
            want = rest[i + 1]
            del rest[i:i + 2]
            if want != "all":
                cards = [g for g in cards if str(g["idx"]) == want or g["bdf"] == want]
                if not cards:
                    return None
    return cards, rest


def _change(S: dict, node: dict, sub: str, rest: list[str]) -> sh.R:
    """`amd-smi set` and `amd-smi reset` (amd-smi 6.4 flags)."""
    sel = _selected(node, rest)
    if sel is None:
        return _usage("amd-smi", [sub, *rest])
    cards, rest = sel
    if sub == "reset":
        if rest in (["-G"], ["--gpureset"]):
            busy = [g["idx"] for g in cards if any(g["idx"] in pr["gpu"] for pr in S["procs"])]
            if busy:
                return sh.fail(f"amd-smi: cannot reset GPU {busy[0]}: it is in use by a running process", 1)
            for g in cards:
                g["xgmi_down"] = False
                if g.get("pending"):
                    g["bad_pages"] = g.get("bad_pages", []) + [f"0x{0x1f4000 + 4096 * k:010x}" for k in range(g["pending"])]
                    g["pending"] = 0
                g["ue"] = 0
                S["kernlog"].append(f"[ 1204.000000] amdgpu {g['bdf']}: amdgpu: GPU reset succeeded (simulated)")
                M.note(S, "amd-reset", g["idx"])
            note = ("\nNOTE (lab): only the selected card is reset in this model. AMD's documentation says not to assume per-GPU containment "
                    "inside an XGMI hive: on real hardware drain every GPU workload before a reset.") if len(N.present(node)) > 1 else ""
            return sh.ok("\n".join(f"GPU: {g['idx']}\n    RESET: Successfully reset GPU" for g in cards) + note)
        if rest in (["-o"], ["--power-cap"]):
            for g in cards:
                g["power_cap"] = N.sku(node)["tbp_w"]
            M.note(S, "amd-reset", "power-cap")
            return sh.ok("Power cap reset to the default (simulated)")
        return _usage("amd-smi", [sub, *rest])
    # ROCm 7.2 names the power cap type before the watts (`--power-cap ppt0 550`); older releases take the watts only.
    if len(rest) == 3 and rest[0] in ("-o", "--power-cap") and rest[1].lower() == "ppt0":
        rest = [rest[0], rest[2]]
    if len(rest) != 2:
        return _usage("amd-smi", [sub, *rest])
    flag, value = rest[0], rest[1].upper()
    if flag in ("-l", "--perf-level") and value in ("AUTO", "LOW", "HIGH"):
        for g in cards:
            g["perf"] = value.lower()
    elif flag in ("-C", "--compute-partition") and value in N.sku(node)["compute_partitions"]:
        if S["procs"]:
            return sh.fail("amd-smi: cannot change the compute partition while processes are using the GPUs", 1)
        for g in cards:
            g["partition"] = value
    elif flag in ("-M", "--memory-partition") and value in N.sku(node)["memory_partitions"]:
        if S["procs"]:
            return sh.fail("amd-smi: cannot change the memory partition while processes are using the GPUs", 1)
        for g in cards:
            g["mem_partition"] = value
            g["mem_reload"] = True
    elif flag in ("-o", "--power-cap") and value.isdigit() and 0 < int(value) <= N.sku(node)["tbp_w"]:
        for g in cards:
            g["power_cap"] = int(value)
    else:
        return sh.fail(f"amd-smi: invalid value or flag: {flag} {rest[1]}", 1)
    M.note(S, "amd-set", f"{flag} {value}")
    return sh.ok("\n".join(f"GPU: {g['idx']}\n    Successfully set {flag} {value}" for g in cards))


def _blocks(node: dict, rows) -> str:
    out = []
    for n, (g, p) in enumerate(N.logical(node)):
        out.append(f"GPU: {n}")
        out += [f"    {line}" for line in rows(g, p)]
    return "\n".join(out)


def _list(node, g, p):
    return [f"BDF: {g['bdf']}", f"PARTITION_ID: {p}"]


def _asic(node, g, p):
    return ["ASIC:", f"    MARKET_NAME: {N.sku(node)['name']}", "    VENDOR_NAME: Advanced Micro Devices Inc. [AMD/ATI]",
            f"    TARGET_GRAPHICS_VERSION: {N.sku(node)['isa']}"]


def _driver(node, g, p):
    return ["DRIVER:", "    NAME: amdgpu", f"    VERSION: from the ROCm {node['driver_release']} release"]


def _limits(node, g, p):
    return ["LIMIT:", f"    MAX_POWER: {N.sku(node)['tbp_w']} W", f"    SOCKET_POWER_LIMIT: {g['power_cap']} W"]


def _vram(node, g, p):
    return ["VRAM:", f"    TYPE: {N.sku(node)['hbm']}", f"    SIZE: {N.sku(node)['mem_gb']} GB per card (all partitions)"]


def _partition(node, g, p):
    return [f"COMPUTE_PARTITION: {g['partition']}", f"MEMORY_PARTITION: {g['mem_partition']}", f"PARTITION_ID: {p}"]


STATIC = {"-a": _asic, "--asic": _asic, "-d": _driver, "--driver": _driver, "-l": _limits, "--limit": _limits,
          "-v": _vram, "--vram": _vram, "-p": _partition, "--partition": _partition}


@sh.cmd("amd-smi")
def c_amd_smi(S, args, stdin, env):
    node = load_fleet(S)
    if not node:
        return _missing("amd-smi")
    if not node["driver_loaded"]:
        return _no_driver("amd-smi")
    sub, rest = (args[0], args[1:]) if args else ("", [])
    text = None
    if sub == "" or (sub == "monitor" and not rest):
        text = "GPU  BDF           NAME                     PARTITION  POWER_CAP\n" + "\n".join(
            f"{n:<5}{g['bdf']:<14}{N.sku(node)['name']:<25}{g['partition']:<11}{g['power_cap']} W" for n, (g, _) in enumerate(N.logical(node)))
    elif sub == "list" and not rest:
        text = _blocks(node, lambda g, p: _list(node, g, p))
    elif sub == "static":
        if all(a in STATIC for a in rest):
            wanted = list(dict.fromkeys(STATIC[a] for a in rest)) or list(dict.fromkeys(STATIC.values()))
            text = _blocks(node, lambda g, p: [line for fn in wanted for line in fn(node, g, p)])
    elif sub == "metric" and rest in (["-l"], ["--perf-level"]):
        text = _blocks(node, lambda g, p: [f"PERF_LEVEL: AMDSMI_DEV_PERF_LEVEL_{g['perf'].upper()}"])
    elif sub == "metric" and rest and all(a in METRICS for a in rest):
        node["_procs"] = S["procs"]
        text = _blocks(node, lambda g, p: [line for a in rest for line in _metric(node, g, p, a)])
        node.pop("_procs")
    elif sub in ("set", "reset") and node.get("managed"):
        return _change(S, node, sub, rest)
    elif sub == "partition" and rest in ([], ["-c"], ["--current"]):
        text = _blocks(node, lambda g, p: _partition(node, g, p))
    elif sub == "xgmi" and rest in ([], ["-l"], ["--link-status"]):
        text = "XGMI LINK STATUS (modelled)\n" + "\n".join(
            f"GPU{g['idx']}  {g['bdf']}  " + ("one link DOWN" if g["xgmi_down"] else "all links UP") for g in N.present(node))
    elif sub == "topology" and not rest:
        cards = N.present(node)
        text = "LINK TYPE (modelled)\n      " + " ".join(f"GPU{g['idx']:<2}" for g in cards) + "\n" + "\n".join(
            f"GPU{a['idx']}  " + " ".join(f"{'SELF' if a is b else 'XGMI':<5}" for b in cards) for a in cards)
    elif sub == "firmware" and not rest:
        bundles = (node.get("fw") or {}).get("bundle", {})
        text = _blocks(node, lambda g, p: ["FW_LIST:", "    FW_ID: PLDM_BUNDLE", f"    FW_VERSION: {bundles[g['bdf']]}  (lab version string)"]
                       if g["bdf"] in bundles else ["FW_LIST: not modelled"])
    elif sub == "bad-pages" and not rest:  # all cards
        text = _blocks(node, lambda g, p: ([f"RETIRED: {a}" for a in g.get("bad_pages", [])] or ["RETIRED: No bad pages found."])
                       + ([f"PENDING: {g['pending']} page(s); reset the GPU to retire them"] if g.get("pending") else []))
    elif sub == "process" and not rest:
        text = _blocks(node, lambda g, p: [f"PROCESS_INFO: PID {pr['pid']} NAME {pr['name']} MEM {pr['mem']} MB"
                                           for pr in S["procs"] if g["idx"] in pr["gpu"]] or ["PROCESS_INFO: No running processes detected"])
    elif sub == "version" and not rest:
        text = f"AMDSMI Tool: version not modelled | ROCm release: {node['rocm_release']}"
    if text is None:
        return _usage("amd-smi", args)
    M.note(S, "amd-smi", sub or "summary")
    return sh.ok(text)


@sh.cmd("rocm-smi")
def c_rocm_smi(S, args, stdin, env):
    node = load_fleet(S)
    if not node:
        return sh.fail("ERROR: amdgpu not found in modules (this node has NVIDIA GPUs: use nvidia-smi)", 2)
    if not node["driver_loaded"]:
        return sh.fail("ERROR: amdgpu not found in modules", 2)
    cards = [(n, g) for n, (g, _) in enumerate(N.logical(node))]

    def per_card(fmt):
        return "\n".join(f"GPU[{n}]\t\t: {fmt(g)}" for n, g in cards)

    one = args[0] if len(args) == 1 else ""
    if not args:
        text = "GPU  Name    Perf    PwrCap  Partition\n" + "\n".join(
            f"{n:<5}{N.sku(node)['name'].split()[-1]:<8}{g['perf']:<8}{str(g['power_cap']) + 'W':<8}{g['partition']}" for n, g in cards)
    elif one == "--showperflevel":
        text = per_card(lambda g: f"Performance Level: {g['perf']}")
    elif one == "--showmaxpower":
        text = per_card(lambda g: f"Max Graphics Package Power (W): {g['power_cap']}")
    elif one == "--showcomputepartition":
        text = per_card(lambda g: f"Compute Partition: {g['partition']}")
    elif one == "--showmemorypartition":
        text = per_card(lambda g: f"Memory Partition: {g['mem_partition']}")
    elif one == "--showproductname":
        text = per_card(lambda g: f"Card series: {N.sku(node)['name']}")
    elif one == "--showdriverversion":
        text = f"Driver version: amdgpu from the ROCm {node['driver_release']} release"
    elif one in ("--showtemp", "-t"):
        text = per_card(lambda g: f"Temperature (Sensor junction) (C): {g.get('temp', 104 if g.get('hot') else 48)}")
    elif one in ("--showpower", "-P"):
        text = per_card(lambda g: f"Current Socket Graphics Package Power (W): {g.get('draw', min(g['power_cap'], 140))}")
    elif one in ("--showid", "--showserial"):
        text = per_card(lambda g: f"Serial Number: {g.get('serial', 'N/A')}")
    elif one == "--showmemuse":
        busy = {i for pr in S.get("procs", []) for i in pr["gpu"]}
        text = per_card(lambda g: f"GPU memory use (%): {82 if g['idx'] in busy else 0}")
    elif one == "--showtopo":
        text = "\n".join(f"GPU{g['idx']}: xGMI " + ("one link down" if g["xgmi_down"] else "up") for g in N.present(node))
    else:
        return _usage("rocm-smi", args)
    M.note(S, "rocm-smi", one or "summary")
    return sh.ok(text)


@sh.cmd("TransferBench")
def c_transferbench(S, args, stdin, env):
    """AMD's copy benchmark (github.com/ROCm/TransferBench), `p2p` and `a2a` presets only. Figures are modelled."""
    node = load_fleet(S)
    if not node or not node["rocm_in_path"]:
        return _missing("TransferBench")
    if not node["driver_loaded"] or not node["kfd_groups"]:
        return sh.fail("TransferBench: no ROCm device is visible (check the amdgpu driver and the render and video groups)", 1)
    if args not in (["p2p"], ["a2a"]):
        return sh.fail("TransferBench: this lab supports 'TransferBench p2p' and 'TransferBench a2a'", 1)
    cards = N.present(node)
    share = 1.0 if args == ["p2p"] else 0.9

    def cell(a, b):
        if a is b:
            return "N/A" if args == ["a2a"] else "1500.0"
        # a card whose xGMI link is down reaches its peers over PCIe through the host
        return f"{(22.0 if a['xgmi_down'] or b['xgmi_down'] else 47.0) * share:.1f}"

    head = ["TransferBench " + args[0] + " (SIMULATED OUTPUT: no GPU exists; GB/s is computed from the configuration, not measured)",
            "SRC\\DST  " + "".join(f"{'GPU ' + format(g['idx'], '02'):>8}" for g in cards)]
    M.note(S, "transferbench", args[0])
    return sh.ok("\n".join(head + [f"GPU {a['idx']:02}  " + "".join(f"{cell(a, b):>8}" for b in cards) for a in cards]))


@sh.cmd("rocminfo")
def c_rocminfo(S, args, stdin, env):
    node = load_fleet(S)
    if not node or not node["rocm_in_path"]:
        return _missing("rocminfo")
    if not node["driver_loaded"]:
        return sh.fail("ROCk module is NOT loaded, possibly no GPU devices", 1)
    if not node["kfd_groups"]:
        return sh.fail("Unable to open /dev/kfd read-write: Permission denied\n(run as service user vllm)", 1)
    out = ["ROCk module is loaded", "HSA Agents (GPU agents shown; CPU agents not modelled)"]
    for n, (g, _) in enumerate(N.logical(node)):
        out += [f"Agent {n + 1}", f"  Name:                    {N.sku(node)['isa']}", f"  Marketing Name:          {N.sku(node)['name']}",
                "  Device Type:             GPU"]
    if node["hsa_override"]:
        out.append(f"(lab note) HSA_OVERRIDE_GFX_VERSION={node['hsa_override']} is set: kernels are loaded for that ISA instead of "
                   f"{N.sku(node)['isa']} and abort with 'invalid code object'. A supported GPU needs no override.")
    M.note(S, "rocminfo")
    return sh.ok("\n".join(out))

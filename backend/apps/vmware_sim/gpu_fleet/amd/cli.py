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
        text = _blocks(node, lambda g, p: ["FW_LIST: not modelled"])
    elif sub == "bad-pages" and not rest:
        text = _blocks(node, lambda g, p: ["RETIRED: No bad pages found."])
    elif sub == "process" and not rest:
        text = _blocks(node, lambda g, p: ["PROCESS_INFO: No running processes detected"])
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
    elif one == "--showtopo":
        text = "\n".join(f"GPU{g['idx']}: xGMI " + ("one link down" if g["xgmi_down"] else "up") for g in N.present(node))
    else:
        return _usage("rocm-smi", args)
    M.note(S, "rocm-smi", one or "summary")
    return sh.ok(text)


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

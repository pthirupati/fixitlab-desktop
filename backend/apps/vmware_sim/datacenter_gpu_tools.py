"""The GPU tools on the AI hall's servers (nvidia-smi, dcgmi, amd-smi, rocm-smi), answered by the same providers as the
GPU consoles. The hall model stays the truth: a device record is built from it for each command, and only the two
settings the hall keeps (persistence mode and the power limit) are written back."""
from __future__ import annotations

from apps.vmware_sim import gpu_model as M
from apps.vmware_sim import gpu_shell as sh
from apps.vmware_sim.gpu_fleet.amd import cli as amd_cli
from apps.vmware_sim.gpu_fleet.amd import node as amd_node

NVIDIA_DRIVER = "550.90.07"
AMD_RELEASE = "6.1"
BUSY_SHARE, IDLE_SHARE = 0.86, 0.1
# nvidia-smi changes the hall has no state for: refusing them beats reporting a success that is then forgotten.
UNMODELLED = ("-e", "--ecc-config", "-mig", "--multi-instance-gpu", "-r", "--gpu-reset", "-c", "--compute-mode", "-lgc",
              "--lock-gpu-clocks", "-rgc", "--reset-gpu-clocks", "-gtt", "--gpu-target-temp")
ROCM_TITLE = "========================= ROCm System Management Interface ========================="
ROCM_END = "=============================== End of ROCm SMI Log ================================"


def _text(result: sh.R) -> str:
    return (result.out + result.err).rstrip("\n")


def _nvidia_record(dev: dict, cards: list, bus: list[str], temp: int, busy: bool, fabric_ok: bool, clock: int) -> dict:
    S = M.new_node(dev["id"], sku="h100-80", gpus=0, hostname=dev["hostname"], driver=NVIDIA_DRIVER)
    S["clock"], S["nvswitch"], S["nv_ext"] = clock, True, True
    fm = fabric_ok and dev["services"].get("nvidia-fabricmanager", True)
    S["services"]["nvidia-fabricmanager"] = {"active": "active" if fm else "failed"}
    S["services"]["nvidia-dcgm"] = {"active": "active" if dev["services"].get("dcgm") else "inactive"}
    for (i, part), address in zip(cards, bus):
        g = M.new_gpu(dev["id"], i, "h100-80")
        g.update(uuid=f"GPU-{part['serial']}", serial=part["serial"], bus=f"00000000:{address.upper()}",
                 pm=dev["persistence"], pl=dev["power_limit"], off_bus=part["health"] != "ok")
        S["gpus"].append(g)
        if busy and not g["off_bus"]:
            M.add_proc(S, "slurm", "python3", "python3 train.py", i, int(M.sku_of(g)["mem"] * 0.82), 97)
    for g in S["gpus"]:  # the plant decides the temperature; the node model derives it from the draw
        g["k"] = (temp - 33) / M.view(S, g)["draw"]
    return S


def nvidia(dev: dict, cmd: str, args: list[str], *, cards: list, bus: list[str], temp: int, busy: bool,
           fabric_down: list[str], clock: int) -> str:
    """``cards`` are the hall's (index, part) pairs of the fitted GPUs, ``bus`` their PCI addresses."""
    from apps.vmware_sim import gpu_world  # noqa: F401  registers every NVIDIA command and its wrappers in order

    S = _nvidia_record(dev, cards, bus, temp, busy, not fabric_down, clock)
    if cmd == "dcgmi":
        result = sh.COMMANDS["dcgmi"](S, args, "", {})
        out = _text(result)
        if args[:1] != ["diag"] or result.code != 0:
            return out
        rows = {i: f"GPU {i}: {'PASS' if p['health'] == 'ok' else 'FAIL - device not responding'}" for i, p in cards}
        lines = [rows.get(i, f"GPU {i}: MISSING") for i in range(8)]
        if fabric_down:
            lines.append(f"NVLink fabric: FAIL - {', '.join(fabric_down)} not responding")
        else:
            running = dev["services"].get("nvidia-fabricmanager", True)
            lines.append("NVLink fabric: PASS" if running else "NVLink fabric: FAIL - fabric manager stopped")
        return "\n".join([out, *lines])
    if args[:1] not in (["dmon"], ["pmon"]) and (args[:1] == ["mig"] or any(a in UNMODELLED for a in args)):
        return f"nvidia-smi: `{' '.join(args)}` is not modelled on the hall servers (queries, -pm and -pl are)"
    result = sh.COMMANDS["nvidia-smi"](S, args, "", {})
    out = _text(result)
    if result.code == 0:
        for flag, value in zip(args, args[1:]):
            if flag in ("-pm", "--persistence-mode"):
                dev["persistence"] = value == "1"
            elif flag in ("-pl", "--power-limit"):
                dev["power_limit"] = int(float(value))
        if not args and temp >= 85:
            out += "\nWARNING: HW thermal slowdown active"
    return out


def amd(dev: dict, cmd: str, args: list[str], *, cards: list, bus: list[str], temp: int, busy: bool) -> str:
    node = amd_node.new_node()
    node["driver_release"] = node["rocm_release"] = AMD_RELEASE
    fitted = {i: (part, address) for (i, part), address in zip(cards, bus)}
    for g in node["gpus"]:
        part, address = fitted.get(g["idx"], (None, None))
        g["present"] = bool(part and part["health"] == "ok")
        if part:
            g.update(bdf=f"0000:{address}", serial=part["serial"], temp=temp, power_cap=dev["power_limit"],
                     draw=round((BUSY_SHARE if busy else IDLE_SHARE) * dev["power_limit"]))
    healthy = [g["idx"] for g in node["gpus"] if g["present"]]
    procs = [{"pid": 7017, "name": "python3", "gpu": healthy, "mem": int(amd_node.sku(node)["mem_gb"] * 1024 * 0.82)}] if busy else []
    S = {"fleet": node, "evidence": [], "clock": 0, "procs": procs}
    out = _text((amd_cli.c_amd_smi if cmd == "amd-smi" else amd_cli.c_rocm_smi)(S, args, "", {}))
    failed = [i for i, (part, _) in fitted.items() if part["health"] != "ok"]
    if cmd == "amd-smi":
        return "\n".join([out, *(f"GPU: {i}\n    ERROR: not responding" for i in failed)])
    return "\n".join([ROCM_TITLE, out, *(f"ERROR: GPU[{i}] : unable to query device" for i in failed), ROCM_END])

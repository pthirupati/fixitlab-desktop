"""The hardware commands of a physical machine: what ``nvidia-smi``, ``amd-smi``, ``dmesg``, ``ipmitool`` and
``esxcli`` print for it.

One function answers for the datacenter's server console, ``ssh`` / ``kubectl debug node`` on the Kubernetes node that
runs on the machine, and the lab terminal, so the three never disagree. Everything is read from ``hw_faults``.
"""
from __future__ import annotations

import time
import zlib

from . import hw_faults, sim_store
from .sim_graph import short_name

COMMANDS = ("nvidia-smi", "dcgmi", "amd-smi", "rocm-smi", "lspci", "dmesg", "ipmitool", "esxcli", "reboot")
BUS_IDS = ("07", "0F", "47", "4E", "87", "90", "B7", "BD")
_MODEL = {"nvidia": ("NVIDIA H100 80GB HBM3", "H100-SXM5-80GB", 81559, 700),
          "amd": ("AMD Instinct MI300X", "MI300X", 196592, 750)}
_DRIVER = "550.54.15"  # the driver the cluster's GPU Operator installs


def is_gpu_host(host: str) -> bool:
    return host.startswith("gpu-")


def is_esxi(host: str) -> bool:
    return host.startswith("esxi-")


def gpus(env_id, host: str) -> list[dict]:
    """Every GPU slot of the machine as it reads now."""
    if not is_gpu_host(host):
        return []
    faults = {f["gpu"]: f for f in hw_faults.active(env_id, host) if "gpu" in f}
    busy = bool(hw_faults.in_service(env_id, host))
    out = []
    for i in range(hw_faults.GPUS_PER_NODE):
        fault = faults.get(i)
        lost = bool(fault and fault["off_bus"])
        temp = fault.get("temp_c", hw_faults.NORMAL_C + i) if fault else hw_faults.NORMAL_C + i
        out.append({"index": i, "bus": f"00000000:{BUS_IDS[i]}:00.0", "lost": lost, "temp": temp, "fault": fault,
                    "serial": f"132{zlib.crc32(f'{host}/{i}'.encode()) % 10**10:010d}",
                    "throttled": bool(fault and fault.get("throttled")),
                    "power": 90 if not busy else (260 if fault and fault.get("throttled") else 410 + i)})
    return out


def run(env_id, host: str, argv: list[str], *, floor_slug: str = "") -> tuple[str, int] | None:
    """(output, exit code) for a hardware command on the machine called ``host``, or None when it is not one."""
    words = [w for w in argv]
    if words[:1] == ["sudo"]:
        words = words[1:]
    pipe = []
    if "|" in words:
        cut = words.index("|")
        words, pipe = words[:cut], words[cut + 1:]
    if not words:
        return None
    host = hw_faults.host_of(host)
    handler = _HANDLERS.get(words[0])
    if handler is None:
        if words[0] == "journalctl" and "-k" in words:
            handler = _dmesg
        else:
            return None
    text, code = handler(env_id, host, words[1:], floor_slug)
    if pipe[:1] == ["grep"]:
        flags = [p for p in pipe[1:] if p.startswith("-")]
        needle = next((p for p in pipe[1:] if not p.startswith("-")), "")
        fold = any("i" in f for f in flags)
        keep = [line for line in text.splitlines()
                if (needle.lower() in line.lower() if fold else needle in line)]
        text, code = "\n".join(keep), 0 if keep else 1
    return text, code


def _missing(cmd: str) -> tuple[str, int]:
    return f"bash: {cmd}: command not found", 127


# ── NVIDIA ───────────────────────────────────────────────────────────────

def _no_nvidia(env_id, host):
    if not is_gpu_host(host) or hw_faults.vendor_of(env_id, host) != "nvidia":
        return _missing("nvidia-smi")
    return None


def _arg(args: list[str], *names: str) -> str | None:
    for i, a in enumerate(args):
        for name in names:
            if a == name:
                return args[i + 1] if i + 1 < len(args) else ""
            if a.startswith(name + "="):
                return a.split("=", 1)[1]
    return None


def _reset(env_id, host: str, index) -> tuple[str, int]:
    try:
        index = int(index)
    except (TypeError, ValueError):
        return "GPU reset needs a GPU index: -i <index>", 6
    if not 0 <= index < hw_faults.GPUS_PER_NODE:
        return f"No devices were found with index {index}", 6
    bus = f"00000000:{BUS_IDS[index]}:00.0"
    busy = hw_faults.in_service(env_id, host)
    if busy:
        return (f"Unable to reset GPU {bus} because it is being used by some other process (e.g. CUDA application). "
                f"{busy}."), 255
    fault = next((f for f in hw_faults.active(env_id, host) if f.get("gpu") == index), None)
    if fault and fault["off_bus"] and not fault["replaced"]:
        return f"Unable to determine the device handle for GPU{index}: {bus}: GPU is lost.", 15
    hw_faults.reset_done(env_id, host, index)
    note = ""
    if fault and hw_faults.KINDS[fault["kind"]]["replace"] and not fault["replaced"]:
        note = f"\nThe fault returns: the {fault['component']} has not been replaced."
    return f"GPU {bus} was successfully reset.{note}\nAll done.", 0


def _nvidia_smi(env_id, host, args, slug):
    refused = _no_nvidia(env_id, host)
    if refused:
        return refused
    cards = gpus(env_id, host)
    index = _arg(args, "-i", "--id")
    if "--gpu-reset" in args or "-r" in args:
        return _reset(env_id, host, index)
    if index not in (None, ""):
        cards = [c for c in cards if str(c["index"]) == index]
        if not cards:
            return "No devices were found", 6
    lost = [c for c in cards if c["lost"]]
    errors = "".join(f"Unable to determine the device handle for GPU{c['index']}: {c['bus']}: GPU is lost.  "
                     "Reboot the system to recover this GPU\n" for c in lost)
    seen = [c for c in cards if not c["lost"]]
    if "-L" in args or "--list-gpus" in args:
        return errors + "\n".join(f"GPU {c['index']}: {_MODEL['nvidia'][0]} (UUID: GPU-{c['serial']})" for c in seen), 0
    query = _arg(args, "--query-gpu")
    if query is not None:
        columns = {"index": lambda c: c["index"], "name": lambda c: _MODEL["nvidia"][0],
                   "temperature.gpu": lambda c: c["temp"], "power.draw": lambda c: f"{c['power']:.2f} W",
                   "serial": lambda c: c["serial"], "pci.bus_id": lambda c: c["bus"],
                   "clocks_throttle_reasons.hw_thermal_slowdown": lambda c: "Active" if c["throttled"] else "Not Active",
                   "ecc.errors.uncorrected.volatile.total":
                       lambda c: 1 if c["fault"] and c["fault"]["kind"] == "gpu_ecc" else 0}
        names = [n.strip() for n in query.split(",") if n.strip()]
        unknown = [n for n in names if n not in columns]
        if unknown:
            return f'Field "{unknown[0]}" is not a valid field to query.', 2
        rows = [", ".join(names)] + [", ".join(str(columns[n](c)) for n in names) for c in seen]
        return errors + "\n".join(rows), 0
    if "-q" in args:
        blocks = [f"GPU {c['bus']}\n    Product Name                          : {_MODEL['nvidia'][0]}\n"
                  f"    Serial Number                         : {c['serial']}\n"
                  f"    GPU Current Temp                      : {c['temp']} C\n"
                  f"    HW Thermal Slowdown                   : {'Active' if c['throttled'] else 'Not Active'}\n"
                  f"    Volatile Uncorrectable ECC            : {1 if c['fault'] and c['fault']['kind'] == 'gpu_ecc' else 0}"
                  for c in seen]
        return errors + "\n".join(blocks), 0
    head = [time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime()),
            "+-----------------------------------------------------------------------------------------+",
            f"| NVIDIA-SMI {_DRIVER}              Driver Version: {_DRIVER}      CUDA Version: 12.4     |",
            "|-----------------------------------------+------------------------+----------------------+",
            "| GPU  Name                 Temp          | Bus-Id                 | Pwr:Usage/Cap        |",
            "|=========================================+========================+======================|"]
    body = [f"| {c['index']:>3}  {_MODEL['nvidia'][1]:<20} {c['temp']:>3}C{'  SW' if c['throttled'] else '    '}    "
            f"| {c['bus']}       | {c['power']:>4}W / {_MODEL['nvidia'][3]}W        |" for c in seen]
    tail = ["+-----------------------------------------+------------------------+----------------------+"]
    if any(c["throttled"] for c in seen):
        tail.append("WARNING: HW thermal slowdown active")
    return errors + "\n".join(head + body + tail), 0


def _dcgmi(env_id, host, args, slug):
    if not is_gpu_host(host) or hw_faults.vendor_of(env_id, host) != "nvidia":
        return _missing("dcgmi")
    cards = gpus(env_id, host)
    if args[:1] == ["discovery"]:
        return "\n".join([f"{sum(not c['lost'] for c in cards)} GPUs found."]
                         + [f"| {c['index']}  | Name: {_MODEL['nvidia'][0]}  PCI Bus ID: {c['bus']} |"
                            for c in cards if not c["lost"]]), 0
    if args[:1] in (["health"], ["diag"]):
        bad = [c for c in cards if c["fault"]]
        lines = [f"GPU {c['index']}: " + (f"FAIL - {c['fault']['title']} ({c['fault']['stage']})" if c["fault"] else "PASS")
                 for c in cards]
        lines.append(f"Overall Health: {'Failure' if bad else 'Healthy'}")
        return "\n".join(lines), 226 if bad else 0
    return "dcgmi: use `dcgmi discovery -l`, `dcgmi health -c` or `dcgmi diag -r 1`", 1


# ── AMD ──────────────────────────────────────────────────────────────────

def _amd_smi(env_id, host, args, slug):
    if not is_gpu_host(host) or hw_faults.vendor_of(env_id, host) != "amd":
        return _missing("amd-smi")
    cards = gpus(env_id, host)
    index = _arg(args, "-g", "--gpu")
    if args[:1] == ["reset"]:
        return _reset(env_id, host, index)
    if index not in (None, ""):
        cards = [c for c in cards if str(c["index"]) == index]
    out = []
    for c in cards:
        if c["lost"]:
            out.append(f"GPU: {c['index']}\n    ERROR: not responding")
        elif args[:1] == ["list"]:
            out.append(f"GPU: {c['index']}\n    BDF: {c['bus'][4:].lower()}\n    UUID: {c['serial']}")
        else:
            out.append(f"GPU: {c['index']}\n    TEMPERATURE:\n        HOTSPOT: {c['temp']} °C\n    POWER:\n"
                       f"        SOCKET_POWER: {c['power']} W\n    THROTTLE_STATUS: "
                       f"{'THROTTLED' if c['throttled'] else 'UNTHROTTLED'}")
    return "\n".join(out), 0


def _rocm_smi(env_id, host, args, slug):
    if not is_gpu_host(host) or hw_faults.vendor_of(env_id, host) != "amd":
        return _missing("rocm-smi")
    cards = gpus(env_id, host)
    rows = [f"ERROR: GPU[{c['index']}] : unable to query device" if c["lost"]
            else f"{c['index']:<6}{c['temp']:.1f}°C    {c['power']:.1f}W" for c in cards]
    return "\n".join(["======================= ROCm System Management Interface =======================",
                      "GPU   Temp (junction)  AvgPwr", *rows,
                      "============================= End of ROCm SMI Log =============================="]), 0


# ── the machine ──────────────────────────────────────────────────────────

def _lspci(env_id, host, args, slug):
    lines = ["00:00.0 Host bridge: Intel Corporation Device 09a2",
             "31:00.0 Ethernet controller: Mellanox Technologies MT2892 Family [ConnectX-6 Dx]"]
    vendor = hw_faults.vendor_of(env_id, host)
    name = ("3D controller: NVIDIA Corporation GH100 [H100 SXM5 80GB]" if vendor == "nvidia"
            else "Processing accelerators: Advanced Micro Devices, Inc. [AMD/ATI] Aqua Vanjaram [Instinct MI300X]")
    lines += [f"{c['bus'][9:].lower()} {name} (rev {'ff' if c['lost'] else 'a1'})" for c in gpus(env_id, host)]
    return "\n".join(lines), 0


def kernel_lines(env_id, host: str) -> list[str]:
    lines = []
    driver = "NVRM" if hw_faults.vendor_of(env_id, host) == "nvidia" else "amdgpu"
    for n, f in enumerate(hw_faults.active(env_id, host)):
        stamp = f"[ {1042 + n}.{n:06d}]"
        bdf = f"0000:{BUS_IDS[f.get('gpu', 0)].lower()}:00"
        kind = f["kind"]
        if kind == "gpu_overheat" and not f["replaced"]:
            lines.append(f"{stamp} ipmi: Fan FAN4 failed, airflow lost on GPU {f['gpu']}")
            if f.get("throttled"):
                lines.append(f"{stamp} {driver}: GPU {f['gpu']}: temperature {f['temp_c']} C, clocks throttled (HW thermal slowdown)")
        if f.get("off_bus"):
            lines.append(f"{stamp} NVRM: Xid (PCI:{bdf}): 79, GPU has fallen off the bus." if driver == "NVRM"
                         else f"{stamp} amdgpu {bdf}.0: amdgpu: device lost from bus!")
        elif kind == "gpu_ecc":
            lines.append(f"{stamp} NVRM: Xid (PCI:{bdf}): 48, An uncorrectable double bit error (DBE)" if driver == "NVRM"
                         else f"{stamp} amdgpu {bdf}.0: amdgpu: uncorrectable ECC error detected")
        elif kind == "gpu_xid":
            lines.append(f"{stamp} NVRM: Xid (PCI:{bdf}): 63, Row remapping pending" if driver == "NVRM"
                         else f"{stamp} amdgpu {bdf}.0: amdgpu: ring gfx timeout, GPU reset required")
        elif kind == "dimm":
            lines.append(f"{stamp} EDAC MC0: 1 UE memory read error on DIMM_A1")
        elif kind == "disk":
            lines.append(f"{stamp} blk_update_request: I/O error, dev sda, sector 2048 op 0x0:(READ)")
        elif kind in ("nic", "link"):
            lines.append(f"{stamp} mlx5_core 0000:31:00.0 eno1: Link is Down")
        elif kind == "psu":
            lines.append(f"{stamp} ipmi: Power Supply PSU1 lost, redundancy degraded")
        elif kind == "fan":
            lines.append(f"{stamp} ipmi: Fan FAN4 failed")
    return lines


def _dmesg(env_id, host, args, slug):
    base = [f"[    0.000000] Linux version 5.15.0 ({host})"]
    if is_esxi(host):
        base = [f"VMkernel 7.0.3 boot ({host})"]
    return "\n".join(base + kernel_lines(env_id, host)), 0


def sel_lines(env_id, host: str) -> list[str]:
    return [f"{i:>4} | {time.strftime('%m/%d/%Y | %H:%M:%S', time.gmtime(f['raised_at']))} | "
            f"{hw_faults.KINDS[f['kind']]['sel']} | Asserted" for i, f in enumerate(hw_faults.active(env_id, host), 1)]


def _ipmitool(env_id, host, args, slug):
    faults = hw_faults.active(env_id, host)
    if args[:1] == ["sel"]:
        return "\n".join(sel_lines(env_id, host)) or "SEL has no entries", 0
    if args[:1] in (["sensor"], ["sdr"]):
        fan_bad = any(f["component"] == "fan" and not f["replaced"] for f in faults)
        psu_bad = any(f["component"] == "power" and not f["replaced"] for f in faults)
        rows = ["Inlet Temp       | 22 degrees C      | ok"]
        rows += [f"FAN{i}             | {'0 RPM             | nr' if fan_bad and i == 4 else '7200 RPM          | ok'}"
                 for i in range(1, 7)]
        rows += [f"PSU1 Status      | {'Failure detected  | cr' if psu_bad else 'Presence detected | ok'}",
                 "PSU2 Status      | Presence detected | ok"]
        rows += [f"GPU{c['index']} Temp         | {'no reading        | ns' if c['lost'] else str(c['temp']) + ' degrees C      | ' + ('cr' if c['temp'] >= hw_faults.THROTTLE_C else 'ok')}"
                 for c in gpus(env_id, host)]
        return "\n".join(rows), 0
    if args[:2] == ["chassis", "status"] or args[:3] == ["chassis", "power", "status"]:
        return "Chassis Power is on", 0
    if args[:3] in (["chassis", "power", "cycle"], ["chassis", "power", "reset"]):
        hw_faults.reset_done(env_id, host)
        return "Chassis Power Control: Cycle", 0
    return "ipmitool: use `sel list`, `sensor`, `chassis power status|cycle`", 1


def _reboot(env_id, host, args, slug):
    hw_faults.reset_done(env_id, host)
    return f"Connection to {host} closed by remote host. The machine is rebooting.", 0


# ── ESXi ─────────────────────────────────────────────────────────────────

def _vcenter(env_id, slug: str):
    from apps.vmware_sim import engine as vmware

    vmware.get_state(str(env_id), slug)
    return vmware, (sim_store.load(str(env_id), "vmware") or {}).get("state") or {}


# The esxcli namespaces answered from vCenter's record of the host.
ESXCLI = ("system version get", "system shutdown ", "system maintenanceMode ", "hardware platform get",
          "hardware memory get", "hardware ipmi sel list", "vm process list", "network nic list",
          "storage core device list")


def _esxcli(env_id, host, args, slug):
    if not is_esxi(host):
        return _missing("esxcli")
    vmware, state = _vcenter(env_id, slug)
    esxi = next((h for h in state.get("hosts") or [] if short_name(h.get("name")) == host), None)
    if esxi is None:
        return f"Error: {host} is not registered in vCenter", 1
    line = " ".join(args)
    mine = [v for v in state.get("vms") or [] if v.get("host_id") == esxi["id"]]
    faults = hw_faults.active(env_id, host)
    if line == "system version get":
        return f"   Product: VMware ESXi\n   Version: {esxi.get('version')}\n   Build: Releasebuild-{esxi.get('build')}", 0
    if line == "hardware platform get":
        return f"Platform Information\n   Vendor Name: Dell Inc.\n   Product Name: PowerEdge R760\n   Serial Number: {host.upper()}-SN", 0
    if line == "hardware memory get":
        bad = any(f["component"] == "dimm" and not f["replaced"] for f in faults)
        return f"   Physical Memory: {int(esxi.get('memory_gb') or 0) * 1024**3} Bytes\n" \
               f"   Health: {'Alert - uncorrectable errors on DIMM_A1' if bad else 'Normal'}", 0
    if line == "hardware ipmi sel list":
        return "\n".join(sel_lines(env_id, host)) or "No entries", 0
    if line.startswith("system shutdown "):
        verb = args[2] if len(args) > 2 else ""
        if verb not in ("reboot", "poweroff") or _arg(args, "--reason", "-r") is None:
            return "Error: usage: esxcli system shutdown reboot|poweroff --reason <text>", 1
        if not esxi.get("maintenance"):
            return "The host is not in maintenance mode: run esxcli system maintenanceMode set --enable true", 1
        if not vmware.host_power(env_id, host, verb == "reboot"):
            return f"Error: {host} is not responding", 1
        return f"The host is {'rebooting' if verb == 'reboot' else 'powering off'}.", 0
    if line == "system maintenanceMode get":
        return "Enabled" if esxi.get("maintenance") else "Disabled", 0
    if line.startswith("system maintenanceMode set"):
        value = (_arg(args, "--enable", "-e") or "").lower()
        if value not in ("true", "false"):
            return "Error: Missing required parameter -e|--enable true|false", 1
        result = vmware.apply_action(str(env_id), "enter_maintenance" if value == "true" else "exit_maintenance",
                                     {"host_id": esxi["id"]})
        return ("", 0) if result.get("ok") else (f"Error: {result.get('error')}", 1)
    if line == "vm process list":
        rows = [f"{v['name']}\n   World ID: {2099000 + n}\n   Display Name: {v['name']}"
                for n, v in enumerate(mine) if v.get("power") == "poweredOn"]
        return "\n".join(rows), 0
    if line == "network nic list":
        down = any(f["component"] == "nic" and not f["replaced"] for f in faults)
        return "\n".join(["Name    Driver   Link  Speed", f"vmnic0  ixgben   {'Down' if down else 'Up'}    "
                          f"{0 if down else 10000}", "vmnic1  ixgben   Up    10000"]), 0
    if line == "storage core device list":
        bad = any(f["component"] == "disk" and not f["replaced"] for f in faults)
        return f"naa.6000c29a\n   Display Name: Local Disk\n   Status: {'degraded' if bad else 'on'}", 0
    return ("esxcli: use `system version get`, `hardware platform|memory get`, `hardware ipmi sel list`, "
            "`system maintenanceMode get|set --enable true|false`, `vm process list`, `network nic list`, "
            "`storage core device list`"), 1


_HANDLERS = {"nvidia-smi": _nvidia_smi, "dcgmi": _dcgmi, "amd-smi": _amd_smi, "rocm-smi": _rocm_smi, "lspci": _lspci,
             "dmesg": _dmesg, "ipmitool": _ipmitool, "esxcli": _esxcli, "reboot": _reboot}

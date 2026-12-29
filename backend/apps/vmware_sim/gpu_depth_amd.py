"""AMD Instinct host tools the first labs did not have: firmware, HIP build targets, the Device Metrics Exporter, rocprofv3,
a two-node RCCL run, and a ROCm upgrade that was interrupted.

All output is SIMULATED. Names follow AMD's documentation: ``amd-smi firmware``; ``rocm_agent_enumerator``, ``hipcc
--offload-arch=`` and ``hipconfig``; package ``amdgpu-exporter`` with the services ``amd-metrics-exporter`` and ``gpuagent``,
``/etc/metrics/config.json`` and port 5000 (instinct.docs.amd.com/projects/device-metrics-exporter); ``rocprofv3
--sys-trace --stats -- <app>`` (rocm.docs.amd.com/projects/rocprofiler-sdk). Output layouts and firmware version strings
are this lab's own.

``bmc-fwupdate`` is this lab's stand-in for the server vendor's BMC (Redfish) firmware update and says so when run.
"""
from __future__ import annotations

import json
import re

from . import gpu_model as M
from . import gpu_net as net
from . import gpu_ops as ops
from . import gpu_shell as sh
from .gpu_fleet import load_fleet
from .gpu_fleet.amd import host as H
from .gpu_fleet.amd import node as N


def _missing(name: str) -> sh.R:
    return sh.fail(f"bash: {name}: command not found", 127)


def _amd(name: str):
    """A command that exists only on a managed AMD node (elsewhere the previous one, if any, still answers)."""
    def deco(fn):
        orig = sh.COMMANDS.get(name)

        def run(S, args, stdin, env, _orig=orig):
            node = H.managed(S)
            if node:
                return fn(S, node, args, stdin, env)
            return _orig(S, args, stdin, env) if _orig else _missing(name)

        sh.COMMANDS[name] = run
        return fn
    return deco


# ── firmware ────────────────────────────────────────────────────────────────────────────────────────────────────────────
@_amd("bmc-fwupdate")
def c_bmc_fwupdate(S, node, args, stdin, env):
    fw = node.get("fw")
    if not fw or args[:1] != ["--file"] or len(args) != 2:
        return sh.fail("usage: bmc-fwupdate --file <bundle.pldm>   (lab stand-in for the server vendor's BMC firmware update)", 2)
    bundle = fw["files"].get(sh.norm(S, args[1]))
    if not bundle:
        return sh.fail(f"bmc-fwupdate: cannot open {args[1]}", 1)
    if bundle["part"] != node["sku"]:
        return sh.fail(f"bmc-fwupdate: this bundle is for {bundle['part']}, the node holds {node['sku']}: refusing", 1)
    if S["procs"]:
        return sh.fail("bmc-fwupdate: GPU processes are running; stop them before updating GPU firmware", 1)
    fw["staged"] = bundle["version"]
    M.note(S, "bmc-fwupdate", bundle["version"])
    return sh.ok(f"bmc-fwupdate (lab stand-in for a Redfish update, not a vendor command; SIMULATED): bundle {bundle['version']} staged.\n"
                 "It activates after an AC power cycle (ipmitool chassis power cycle); a warm reboot is not enough.")


def _boot_fw(S: dict) -> None:
    node = H.managed(S)
    ev = S["evidence"]
    if node and node.get("fw", {}).get("staged") and ev and ev[-1]["kind"] == "bmc-power-cycle":
        new = node["fw"].pop("staged")
        node["fw"]["bundle"] = {bdf: new for bdf in node["fw"]["bundle"]}


ops.BOOT_HOOKS.append(_boot_fw)


# ── HIP ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _rocm_ready(node: dict, name: str) -> sh.R | None:
    return None if node["rocm_in_path"] else _missing(name)


@_amd("rocm_agent_enumerator")
def c_enumerator(S, node, args, stdin, env):
    why = _rocm_ready(node, "rocm_agent_enumerator")
    if why:
        return why
    M.note(S, "rocm-agents")
    return sh.ok("\n".join(["gfx000"] + ([N.sku(node)["isa"]] * len(N.logical(node)) if node["driver_loaded"] else [])))


@_amd("hipconfig")
def c_hipconfig(S, node, args, stdin, env):
    why = _rocm_ready(node, "hipconfig")
    if why:
        return why
    if args == ["--platform"]:
        return sh.ok("amd")
    if args in ([], ["--version"]):
        return sh.ok(f"HIP from the ROCm {node['rocm_release']} release (version number not modelled)")
    return sh.fail("hipconfig: this lab supports --version and --platform", 1)


@_amd("hipcc")
def c_hipcc(S, node, args, stdin, env):
    why = _rocm_ready(node, "hipcc")
    if why:
        return why
    arch = next((a.split("=", 1)[1] for a in args if a.startswith("--offload-arch=")), "")
    out = args[args.index("-o") + 1] if "-o" in args and args.index("-o") + 1 < len(args) else ""
    src = next((a for a in args if a.endswith((".hip", ".cpp"))), "")
    if not arch or not out or not src:
        return sh.fail("usage: hipcc --offload-arch=<gfx target> [-O2] <source> -o <binary>   (this lab needs all three)", 1)
    if sh.read_file(S, src) is None:
        return sh.fail(f"clang: error: no such file or directory: '{src}'", 1)
    if not re.fullmatch(r"gfx[0-9a-f]{3,4}", arch):
        return sh.fail(f"clang: error: invalid target ID '{arch}'", 1)
    full = sh.norm(S, out)
    M.put_file(S, full, f"(simulated HIP binary holding one code object: {arch})", "0755")
    S.setdefault("programs", {})[full] = {"kind": "hip", "arch": arch}
    M.note(S, "hipcc", arch)
    return sh.ok("")


@_amd("roc-obj-ls")
def c_objls(S, node, args, stdin, env):
    prog = S.get("programs", {}).get(sh.norm(S, args[-1])) if args else None
    if not prog or prog["kind"] != "hip":
        return sh.fail("roc-obj-ls: no HIP code objects found", 1)
    M.note(S, "roc-obj-ls")
    return sh.ok(f"1  hipv4-amdgcn-amd-amdhsa--{prog['arch']}  {args[-1]}")


def run_hip(S: dict, prog: dict, argv: list[str]) -> sh.R:
    node = H.managed(S)
    if not node or not node["driver_loaded"]:
        return sh.fail("hipErrorNoDevice: no ROCm-capable device is detected", 1)
    if prog["arch"] != (node["hsa_override"] or N.sku(node)["isa"]) or prog["arch"] != N.sku(node)["isa"]:
        M.note(S, "hip-run", "fail")
        return sh.fail("\"hipErrorNoBinaryForGpu: Unable to find code object for all current devices!\"\nAborted (core dumped)", 134)
    M.note(S, "hip-run", "ok")
    return sh.ok("saxpy: 1048576 elements verified on GPU 0 (SIMULATED run)")


net.PROGRAMS["hip"] = run_hip


# ── Device Metrics Exporter ─────────────────────────────────────────────────────────────────────────────────────────────
EXPORTER = "amd-metrics-exporter"
CONFIG = "/etc/metrics/config.json"
FIELDS = {
    "GPU_PACKAGE_POWER": lambda g, busy: min(g["power_cap"], 640 if busy else 140),
    "GPU_JUNCTION_TEMPERATURE": lambda g, busy: 104 if g.get("hot") else (68 if busy else 48),
    "GPU_GFX_ACTIVITY": lambda g, busy: 96 if busy else 0,
    "GPU_ECC_UNCORRECT_TOTAL": lambda g, busy: g.get("ue", 0),
    "GPU_ECC_CORRECT_TOTAL": lambda g, busy: g.get("ce", 0),
}


def exporter_config(S: dict) -> dict | None:
    try:
        cfg = json.loads(sh.read_file(S, CONFIG) or "")
    except ValueError:
        return None
    return cfg if isinstance(cfg, dict) else None


def _agent_start(S: dict, unit: str) -> tuple[bool, str]:
    node = H.managed(S)
    if not node or not node["driver_loaded"]:
        return False, "no driver"
    return True, ""


def _exporter_start(S: dict, unit: str) -> tuple[bool, str]:
    net.unlisten(S, EXPORTER)
    cfg = exporter_config(S)
    if cfg is None:
        M.jlog(S, EXPORTER, f"{ops.hms(S)} {EXPORTER}[3101]: cannot parse {CONFIG}: invalid JSON")
        return False, "config"
    if S["services"].get("gpuagent", {}).get("active") != "active":
        M.jlog(S, EXPORTER, f"{ops.hms(S)} {EXPORTER}[3101]: cannot connect to the GPU agent (start gpuagent.service)")
        return False, "agent"
    port = int(cfg.get("ServerPort", 5000))
    S["serving"]["amd_exporter"] = {"fields": list((cfg.get("GPUConfig") or {}).get("Fields") or [])}
    net.listen(S, port, EXPORTER)
    M.jlog(S, EXPORTER, f"{ops.hms(S)} {EXPORTER}[3101]: serving metrics on :{port}")
    return True, ""


def _exporter_http(S: dict, method: str, path: str, body: str) -> tuple[int, str]:
    node = H.managed(S)
    if path.split("?")[0] != "/metrics" or not node:
        return 404, "404 page not found"
    out = []
    for name in S["serving"].get("amd_exporter", {}).get("fields", []):
        fn = FIELDS.get(name)
        if not fn:
            continue
        metric = name.lower()
        out.append(f"# TYPE {metric} gauge")
        for g in N.present(node):
            busy = any(g["idx"] in p["gpu"] for p in S["procs"])
            out.append(f'{metric}{{gpu_id="{g["idx"]}",hostname="{S["host"]["name"]}"}} {fn(g, busy)}')
    return 200, "\n".join(out)


net.HTTP[EXPORTER] = _exporter_http
ops.SVC[EXPORTER] = {"start": _exporter_start, "stop": lambda S: net.unlisten(S, EXPORTER)}
ops.SVC["gpuagent"] = {"start": _agent_start}


# ── rocprofv3 and a training step to profile ────────────────────────────────────────────────────────────────────────────
def step_ms(S: dict, env: dict) -> tuple[float, bool]:
    node = H.managed(S)
    serial = env.get("AMD_SERIALIZE_KERNEL", "0") not in ("", "0")
    cap = min(g["power_cap"] for g in N.present(node)) / N.sku(node)["tbp_w"]
    return round(182.0 * (1.9 if serial else 1.0) / cap ** 0.5, 1), serial


def run_bench(S: dict, prog: dict, argv: list[str]) -> sh.R:
    node = H.managed(S)
    if not node or not node["driver_loaded"]:
        return sh.fail("train_step: no ROCm device", 1)
    ms, serial = step_ms(S, sh.env_of(S))
    S["bench_amd"] = {"ms": ms, "t": S["clock"]}
    M.note(S, "train-step", "ok" if ms <= 190 else "slow")
    return sh.ok(f"train_step (SIMULATED timing, computed from the node state): mean step time {ms} ms over 50 steps")


net.PROGRAMS["train_step"] = run_bench


@_amd("rocprofv3")
def c_rocprof(S, node, args, stdin, env):
    why = _rocm_ready(node, "rocprofv3")
    if why:
        return why
    if "--" not in args or "--stats" not in args or not {"--sys-trace", "--kernel-trace"} & set(args):
        return sh.fail("usage: rocprofv3 --sys-trace --stats -- <application>", 1)
    app = sh.norm(S, args[args.index("--") + 1]) if args.index("--") + 1 < len(args) else ""
    if S.get("programs", {}).get(app, {}).get("kind") != "train_step":
        return sh.fail("rocprofv3: in this lab profile /opt/bench/train_step", 1)
    ms, serial = step_ms(S, env)
    kernels = round(150.0 * ms / 182.0 / (1.9 if serial else 1.0), 1)
    wait = round(ms - kernels, 1)
    M.note(S, "rocprofv3")
    return sh.ok("rocprofv3 statistics per step (SIMULATED; nothing is traced)\n"
                 f"DOMAIN           NAME                     TIME(ms)\nKERNEL_DISPATCH  (all kernels)           {kernels:>8}\n"
                 f"HIP_API          hipStreamSynchronize    {wait:>8}\n"
                 f"Kernels in flight per queue: {'1 (each dispatch waits for the previous one to finish)' if serial else 'many (overlapped)'}\n"
                 f"Step time: {ms} ms")


# ── two-node RCCL ───────────────────────────────────────────────────────────────────────────────────────────────────────
RAILS = [f"mlx5_{i}" for i in range(4)]


def two_node(env: dict) -> dict:
    """SIMULATED bus bandwidth of an 2 x 8 GPU AllReduce, from the NCCL_* variables the job sees."""
    if env.get("NCCL_IB_DISABLE") == "1":
        ifname = env.get("NCCL_SOCKET_IFNAME", "")
        return {"net": "Socket", "rails": 0, "bus": 0.11 if ifname == "eth0" else 2.7}
    sel = env.get("NCCL_IB_HCA", "")
    rails = RAILS
    if sel:
        exclude = sel.startswith("^")
        spec = sel.lstrip("^")
        exact = spec.startswith("=")
        names = [x.strip().split(":")[0] for x in spec.lstrip("=").split(",") if x.strip()]
        rails = [h for h in RAILS if any(h == n if exact else h.startswith(n) for n in names) != exclude]
    return {"net": "IB" if rails else "Socket", "rails": len(rails), "bus": round(172.0 * len(rails) / 4, 2) if rails else 2.7}


@_amd("mpirun")
def c_mpirun(S, node, args, stdin, env):
    line = " ".join(args)
    hosts = sorted(set(re.findall(r"gpu-node-\d+", line)))
    if "all_reduce_perf" not in args or len(hosts) < 2 or "-np" not in args or "-g" not in args:
        return sh.fail("usage: mpirun -np 2 -host gpu-node-07,gpu-node-08 all_reduce_perf -b 8 -e 1G -f 2 -g 8", 1)
    if not node["driver_loaded"] or not node["kfd_groups"] or not node["rocm_in_path"]:
        return sh.fail("rccl-tests: hipGetDeviceCount failed: no ROCm device is visible", 1)
    e = dict(env)
    for i, a in enumerate(args):
        if a == "-x" and i + 1 < len(args) and "=" in args[i + 1]:
            k, _, v = args[i + 1].partition("=")
            e[k] = v
    r = two_node(e)
    S["rccl_multi"] = {**r, "t": S["clock"], "debug": e.get("NCCL_DEBUG") == "INFO", "p2p_off": e.get("NCCL_P2P_DISABLE") == "1"}
    M.note(S, "rccl-multi", r["bus"])
    host = S["host"]["name"]
    out = []
    if e.get("NCCL_DEBUG") == "INFO":
        out += [f"{host}:5120:5120 [0] NCCL INFO NET/{r['net']} : Using {r['rails']} InfiniBand/RoCE device(s)" if r["net"] == "IB" else
                f"{host}:5120:5120 [0] NCCL INFO NET/Socket : Using [0]{e.get('NCCL_SOCKET_IFNAME') or 'enp1s0f0'}",
                f"{host}:5120:5120 [0] NCCL INFO Using network {r['net']}"]
    out += ["# rccl-tests on 2 nodes, 16 GPUs (SIMULATED OUTPUT: computed from the configuration, not measured)",
            "#      size  algbw(GB/s)  busbw(GB/s)"]
    for size, scale in ((1048576, 0.07), (268435456, 0.95), (1073741824, 1.0)):
        bw = r["bus"] * scale
        out.append(f"{size:>11}{bw / 1.875:>13.2f}{bw:>13.2f}")
    return sh.ok("\n".join(out + [f"# Avg bus bandwidth    : {r['bus'] * 0.69:.2f}"]))


# ── exporter package and an interrupted upgrade ─────────────────────────────────────────────────────────────────────────
INTERRUPTED = "E: dpkg was interrupted, you must manually run 'dpkg --configure -a' to correct the problem."


def _wrap_apt(name: str) -> None:
    orig = sh.COMMANDS[name]

    def run(S, args, stdin, env, _orig=orig):
        node = H.managed(S)
        if not node:
            return _orig(S, args, stdin, env)
        words = [a for a in args if not a.startswith("-")]
        sub, names = (words[0], words[1:]) if words else ("", [])
        b = node.get("broken")
        changing = sub in ("install", "remove", "purge", "autoremove", "upgrade")
        if b and changing:
            if b["interrupted"]:
                return sh.fail(INTERRUPTED, 100)
            if "--fix-broken" in args or "-f" in args:
                if S["host"]["kernel"] not in node["headers"]:
                    return sh.fail(f"E: amdgpu-dkms cannot be configured: the headers of kernel {S['host']['kernel']} are missing", 100)
                rel = node["repo"]
                out = ["Reading package lists... Done", "Correcting dependencies... Done"]
                H._install_driver(S, node, rel, out)
                node["pkgs"]["rocm"], node["rocm_release"], node["rocm_in_path"] = rel, rel, True
                out.append(f"Setting up rocm ({H.RELEASES[rel]}) ...")
                node.pop("broken")
                M.note(S, "apt-fix-broken", rel)
                return sh.ok("\n".join(out))
            if not all(n.startswith("linux-headers-") for n in names):
                return sh.fail("The following packages have unmet dependencies:\n rocm : Depends: the release the amdgpu-install repository provides\n"
                               "E: Unmet dependencies. Try 'apt --fix-broken install' with no packages (or specify a solution).", 100)
        if sub == "install" and names == ["amdgpu-exporter"]:
            if not node["repo"]:
                return sh.fail("E: Unable to locate package amdgpu-exporter (no AMD repository is configured)", 100)
            node["exporter_installed"] = True
            M.note(S, "apt-install", "amdgpu-exporter")
            return sh.ok("Reading package lists... Done\nSetting up amdgpu-exporter ...")
        return _orig(S, args, stdin, env)

    sh.COMMANDS[name] = run


for _name in ("apt-get", "apt"):
    _wrap_apt(_name)


_previous_dpkg = sh.COMMANDS["dpkg"]  # the managed node's `dpkg -l`


@_amd("dpkg")
def c_dpkg(S, node, args, stdin, env):
    b = node.get("broken")
    if args == ["--audit"]:
        M.note(S, "dpkg-audit")
        return sh.ok("The following packages are only half configured:\n amdgpu-dkms\n rocm" if b else "")
    if args == ["--configure", "-a"]:
        if not b:
            return sh.ok("")
        b["interrupted"] = False
        M.note(S, "dpkg-configure")
        if S["host"]["kernel"] not in node["headers"]:
            return sh.fail(f"Setting up amdgpu-dkms ...\nError! Your kernel headers for kernel {S['host']['kernel']} cannot be found.\n"
                           "dpkg: error processing package amdgpu-dkms (--configure):\n installed amdgpu-dkms package post-installation script subprocess returned error exit status 1", 1)
        return sh.ok("Setting up amdgpu-dkms ...")
    return _previous_dpkg(S, args, stdin, env)


_ = load_fleet

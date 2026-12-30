"""NVIDIA driver-stack lifecycle and DCGM commands for the node model, beyond what the first labs needed.

* ``apt-get purge`` / ``autoremove`` of the driver stack, after which ``nvidia-smi`` is gone and nouveau binds at boot;
* ``dcgmi dmon`` / ``profile`` / ``health``, ``dcgmproftester12`` and ``nvidia-bug-report.sh``.

All output is simulated. Syntax follows NVIDIA's documentation (driver installation guide "Removing the driver"; DCGM
``dcgmi profile --list|--pause|--resume`` and ``dcgmproftester --no-dcgm-validation``). From memory, not checked: the
profiling field numbers 1001-1005 and the column layout of ``dcgmi dmon``; on real hardware run ``dcgmi profile --list``.
"""
from __future__ import annotations

import re

from . import gpu_ext  # noqa: F401  (its apt-get must be registered before this module wraps it)
from . import gpu_model as M
from . import gpu_net as net
from . import gpu_ops as ops
from . import gpu_shell as sh
from . import gpu_smi
from .gpu_fleet import load_fleet

PROF_FIELDS = {1001: ("GRACT", "graphics engine active"), 1002: ("SMACT", "SM active"), 1003: ("SMOCC", "SM occupancy"),
               1004: ("TENSO", "tensor pipe active"), 1005: ("DRAMA", "DRAM active")}
PURGE_KEYS = {"nvidia-driver": r"nvidia-driver|\*nvidia\*|libnvidia", "nvidia-fabricmanager": r"nvidia-fabricmanager|\*nvidia\*",
              "nvidia-container-toolkit": r"nvidia-container-toolkit|\*nvidia\*", "datacenter-gpu-manager": r"datacenter-gpu-manager"}


def _wrap(name: str, fn) -> None:
    """Put ``fn(orig, S, args, stdin, env)`` in front of a command; AMD nodes never reach it."""
    orig = sh.COMMANDS.get(name)

    def run(S, args, stdin, env):
        if load_fleet(S):
            return orig(S, args, stdin, env) if orig else sh.fail(f"bash: {name}: command not found", 127)
        return fn(orig, S, args, stdin, env)

    sh.COMMANDS[name] = run


# ── removing the stack ──────────────────────────────────────────────────────────────────────────────────────────────────
def purge(S: dict, names: list[str]) -> sh.R:
    out = ["Reading package lists... Done", "Building dependency tree... Done"]
    pkgs = S["drv"]["pkgs"]
    for name in names:
        keys = [k for k, rx in PURGE_KEYS.items() if re.match(rx, name.strip("'\""))]
        if not keys:
            return sh.fail(f"E: Unable to locate package {name}", 100)
        for key in keys:
            if key in S["drv"].get("holds", []) or name in S["drv"].get("holds", []):
                return sh.fail("E: Held packages were changed and -y was used without --allow-change-held-packages.", 100)
            if not pkgs.get(key):
                continue
            out.append(f"Removing {key} ({pkgs[key]}) ...\nPurging configuration files for {key} ({pkgs[key]}) ...")
            pkgs[key] = None
            if key == "nvidia-driver":
                S["drv"]["purged"] = True
    M.note(S, "apt-purge", " ".join(names))
    return sh.ok("\n".join(out))


def _apt(orig, S, args, stdin, env):
    words = [a for a in args if not a.startswith("-")]
    sub, names = (words[0], words[1:]) if words else ("", [])
    if sub == "autoremove" and not names:
        M.note(S, "apt-autoremove")
        return sh.ok("Reading package lists... Done\nRemoving unused dependencies of the removed driver packages ...")
    if sub in ("purge", "autoremove"):
        return purge(S, names)
    res = orig(S, args, stdin, env)
    if sub == "install" and res.code == 0 and any(n.startswith("nvidia-driver") for n in names):
        S["drv"]["purged"] = False
    return res


for _name in ("apt-get", "apt"):
    _wrap(_name, _apt)


def _smi(orig, S, args, stdin, env):
    if args[:1] == ["mig"] and "-lgi" in args and not S["drv"].get("purged"):
        M.note(S, "mig-lgi")
    if S["drv"].get("purged"):
        M.note(S, "smi-missing")
        return sh.fail("bash: nvidia-smi: command not found", 127)
    return orig(S, args, stdin, env)


_wrap("nvidia-smi", _smi)


def _purged_guard(S: dict) -> str | None:
    if S["drv"].get("purged"):
        return f"modprobe: FATAL: Module nvidia not found in directory /lib/modules/{S['host']['kernel']}"
    return None


ops.MODPROBE_GUARDS.append(_purged_guard)


def _boot(S: dict) -> None:
    for g in S["gpus"]:
        for kind in ("cc", "ppcie"):
            if g.get(f"{kind}_pending"):
                g[f"{kind}_mode"] = g.pop(f"{kind}_pending")
    if S["drv"].get("purged"):
        S["drv"]["modules"], S["drv"]["kmod"] = ["nouveau"], None
    if S.pop("pcie_retrain", None):
        for g in S["gpus"]:
            g["pcie"]["w_cur"] = g["pcie"]["w_max"]
        S["kernlog"].append("[    3.100000] pcieport: link retrained at full width after a cold boot")


ops.BOOT_HOOKS.append(_boot)


# ── DCGM ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _dcgm_down(S: dict) -> sh.R | None:
    if S["services"].get("nvidia-dcgm", {}).get("active") != "active":
        return sh.fail("Error: unable to establish a connection to the specified host: localhost\n"
                       "Error: Unable to connect to host engine. (start the nvidia-dcgm service)", 255)
    return None


def _opt(args: list[str], flag: str, default: str) -> str:
    return args[args.index(flag) + 1] if flag in args and args.index(flag) + 1 < len(args) else default


def dmon(S: dict, args: list[str]) -> sh.R:
    try:
        fields = [int(f) for f in _opt(args, "-e", "").split(",") if f]
        count = max(1, min(int(_opt(args, "-c", "3")), 10))
    except ValueError:
        return sh.fail("dcgmi dmon: -e takes comma-separated field ids and -c a number", 1)
    if not fields or any(f not in PROF_FIELDS for f in fields):
        return sh.fail("dcgmi dmon: this lab watches the profiling fields " + ", ".join(map(str, PROF_FIELDS)) + " (-e 1001,1002)", 1)
    paused = S.get("dcgm_prof_paused", False)
    load = S.get("proftester")
    rows = ["# Entity    " + "  ".join(f"{PROF_FIELDS[f][0]:>7}" for f in fields) + "   (simulated values)"]
    values = []
    for _ in range(count):
        for g in S["gpus"]:
            busy = M.gpu_util(S, g) / 100
            cells = []
            for f in fields:
                v = 0.92 if load and load["field"] == f else busy * 0.6
                cells.append(f"{'N/A':>7}" if paused else f"{v:>7.3f}")
            values.append(f"GPU {g['idx']:<6}  " + "  ".join(cells))
    M.note(S, "dcgmi-dmon", "paused" if paused else ("load" if load and load["field"] in fields else "idle"))
    return sh.ok("\n".join(rows + values))


def _dcgmi(orig, S, args, stdin, env):
    sub = args[0] if args else ""
    if sub == "dmon" and "-e" in args:
        return _dcgm_down(S) or dmon(S, args[1:])
    if sub == "profile" and any(a in args for a in ("--list", "--pause", "--resume")):
        down = _dcgm_down(S)
        if down:
            return down
        if "--list" in args:
            M.note(S, "dcgmi-profile-list")
            return sh.ok("Field ID  Field name (simulated list)\n" + "\n".join(f"{f:<10}{PROF_FIELDS[f][1]}" for f in PROF_FIELDS))
        S["dcgm_prof_paused"] = "--pause" in args
        M.note(S, "dcgmi-profile", "pause" if "--pause" in args else "resume")
        return sh.ok("Profiling " + ("paused" if "--pause" in args else "resumed") + " for the host engine.")
    if sub == "health" and (args[1:] == ["-c"] or args[1:2] == ["-s"]):
        down = _dcgm_down(S)
        if down:
            return down
        if args[1] == "-s":
            S["dcgm_watches"] = _opt(args, "-s", "a")
            M.note(S, "dcgmi-health-set", S["dcgm_watches"])
            return sh.ok("Health monitor systems set successfully.")
        if not S.get("dcgm_watches"):
            return sh.fail("Error: no health watches are set (dcgmi health -s a)", 1)
        bad = [g for g in S["gpus"] if g["off_bus"] or g["retired"]["pending"] or g["ecc_c"]["vol_dbe"]]
        M.note(S, "dcgmi-health-check", "fail" if bad else "pass")
        return sh.ok("Overall Health: " + ("Failure" if bad else "Healthy") + "".join(
            f"\nGPU {g['idx']}: " + ("lost" if g["off_bus"] else "uncorrectable memory error") for g in bad))
    res = orig(S, args, stdin, env)
    if sub == "diag" and S.get("nv_ext") and res.code == 0 and _opt(args, "-r", "1") != "1":
        return _extended_diag(S, res)
    return res


_wrap("dcgmi", _dcgmi)


def _extended_diag(S: dict, res: sh.R) -> sh.R:
    """Level 2 and above also look at the PCIe link and at power limits below the board default."""
    findings = []
    for g in S["gpus"]:
        if g["pcie"]["w_cur"] < g["pcie"]["w_max"]:
            findings.append(("PCIe", f"GPU{g['idx']}: link width x{g['pcie']['w_cur']} of x{g['pcie']['w_max']}"))
        if g["pl"] < M.sku_of(g)["pl_def"]:
            findings.append(("Targeted Power", f"GPU{g['idx']}: power limit {g['pl']} W below default"))
    ok_first = (S["serving"].get("diag_last") or {}).get("ok", True)
    S["serving"]["diag_last"] = {"t": S["clock"], "ok": ok_first and not findings, "kinds": sorted({k for k, _ in findings})}
    if not findings:
        return res
    M.note(S, "dcgmi-diag-fail", ",".join(sorted({k for k, _ in findings})))
    return sh.ok(res.out + "".join(f"| {k:<25} | {t:<46} |\n" for k, t in findings))


@sh.cmd("dcgmproftester12")
def c_proftester(S, args, stdin, env):
    if load_fleet(S) or not S["drv"]["pkgs"].get("datacenter-gpu-manager"):
        return sh.fail("bash: dcgmproftester12: command not found", 127)
    down = _dcgm_down(S)
    if down:
        return down
    try:
        field = int(_opt(args, "-t", "0"))
        secs = int(_opt(args, "-d", "30"))
    except ValueError:
        field, secs = 0, 0
    if field not in PROF_FIELDS or not 0 < secs <= 600 or "--no-dcgm-validation" not in args:
        return sh.fail("dcgmproftester12: this lab supports 'dcgmproftester12 --no-dcgm-validation -t <1001-1005> -d <seconds>'", 1)
    if S.get("dcgm_prof_paused"):
        return sh.fail("dcgmproftester12: the profiling module is paused; the host engine cannot collect these fields", 1)
    M.advance(S, secs)
    S["proftester"] = {"field": field, "t": S["clock"]}
    M.note(S, "proftester", field)
    return sh.ok(f"Generating load for field {field} ({PROF_FIELDS[field][1]}) on {len(S['gpus'])} GPUs for {secs}s (SIMULATED: no CUDA runs)\n"
                 f"Read it with: dcgmi dmon -e {field} -c 3")


@sh.cmd("nvidia-bug-report.sh")
def c_bug_report(S, args, stdin, env):
    if load_fleet(S) or S["drv"].get("purged"):
        return sh.fail("bash: nvidia-bug-report.sh: command not found", 127)
    path = next((a.split("=", 1)[1] for a in args if a.startswith("--output-file=")), "") or _opt(args, "--output-file", "nvidia-bug-report.log")
    full = sh.norm(S, path if path.endswith(".gz") else path + ".gz")
    M.put_file(S, full, "nvidia-bug-report (simulated)\n" + "\n".join(S["kernlog"][-20:]))
    M.note(S, "bug-report", full)
    return sh.ok(f"nvidia-bug-report.sh will now collect information about your system and create the file '{full}'.\n done. (simulated: the file holds only the lab's kernel log)")


_ = net  # imported first so its dcgmi exists before it is wrapped


# ── gpu-admin-tools: confidential computing and protected PCIe modes ─────────────────────────────────────────────────────
ADMIN_TOOL = "nvidia_gpu_tools.py"
ADMIN_USAGE = (f"usage: python3 {ADMIN_TOOL} (--devices gpus | --gpu=N | --gpu-bdf=BDF) "
               "[--query-cc-mode | --set-cc-mode=on|off|devtools] [--query-ppcie-mode | --set-ppcie-mode=on|off] "
               "[--reset-after-cc-mode-switch] [--reset-after-ppcie-mode-switch]")


def _admin_tool(S: dict, args: list[str]) -> sh.R:
    """NVIDIA's gpu-admin-tools (github.com/NVIDIA/gpu-admin-tools), the CC and PPCIe options only. The flag names are from
    memory of that repository, not checked against it; the output lines are this lab's own. CC exists from Hopper on, PPCIe needs an NVSwitch system."""
    opts: dict[str, str] = {}
    words = iter(args)
    for a in words:
        key, eq, value = a.partition("=")
        if not eq and key in ("--devices", "--gpu", "--gpu-bdf"):  # these take `--devices gpus` as well as `=`
            value = next(words, "")
        opts[key] = value
    if opts.get("--devices") == "gpus":
        cards = list(S["gpus"])
    elif "--gpu" in opts:
        cards = [g for g in S["gpus"] if str(g["idx"]) == opts["--gpu"]]
    else:
        bdf = opts.get("--gpu-bdf", "").lower()
        cards = [g for g in S["gpus"] if bdf and g["bus"].lower().endswith(bdf)]
    actions = [f"--{verb}-{kind}-mode" for verb in ("query", "set") for kind in ("cc", "ppcie")]
    known = {"--devices", "--gpu", "--gpu-bdf", "--reset-after-cc-mode-switch", "--reset-after-ppcie-mode-switch", *actions}
    if not cards or not any(a in opts for a in actions) or set(opts) - known:
        return sh.fail(ADMIN_USAGE, 2)
    out = []
    for kind, label, values in (("cc", "CC", ("on", "off", "devtools")), ("ppcie", "PPCIe", ("on", "off"))):
        want = opts.get(f"--set-{kind}-mode")
        if want is None and f"--query-{kind}-mode" not in opts:
            continue
        for g in cards:
            s, name = M.sku_of(g), f"GPU {g['bus']}"
            if g["off_bus"]:
                return sh.fail(f"ERROR {name}: the device does not respond on PCIe", 1)
            if s["arch"] not in ("Hopper", "Blackwell", "Blackwell Ultra"):
                return sh.fail(f"ERROR {name} ({s['name']}): {label} mode is not supported on this GPU", 1)
            if kind == "ppcie" and not S.get("nvswitch"):
                return sh.fail(f"ERROR {name}: PPCIe mode applies to multi-GPU NVSwitch systems only", 1)
            if want is None:
                pending = g.get(f"{kind}_pending")
                out.append(f"{name} {label} mode is {g.get(kind + '_mode', 'off')}" + (f" (pending: {pending}, reset needed)" if pending else ""))
                continue
            if want not in values:
                return sh.fail(f"ERROR invalid {label} mode '{want}' (choose from {', '.join(values)})", 2)
            other = "ppcie" if kind == "cc" else "cc"
            if want != "off" and (g.get(f"{other}_pending") or g.get(f"{other}_mode", "off")) != "off":
                return sh.fail(f"ERROR {name}: CC and PPCIe modes are exclusive; turn the other one off first", 1)
            if gpu_smi.holders(S, g):
                return sh.fail(f"ERROR {name}: a process is using the GPU; stop it before switching modes", 1)
            if f"--reset-after-{kind}-mode-switch" in opts:
                g[f"{kind}_mode"] = want
                g.pop(f"{kind}_pending", None)
                out.append(f"{name} {label} mode set to {want}; GPU reset done")
            else:
                g[f"{kind}_pending"] = want
                out.append(f"{name} {label} mode {want} staged; it takes effect after a GPU reset or reboot")
            M.note(S, f"gpu-admin-{kind}", want)
    return sh.ok("\n".join(out + ["(SIMULATED: no GPU exists)"]))


@sh.cmd(ADMIN_TOOL)
def c_admin_tool(S, args, stdin, env):
    return sh.fail(f"bash: {ADMIN_TOOL}: command not found", 127) if load_fleet(S) else _admin_tool(S, args)


def _python(orig, S, args, stdin, env):
    if args and args[0].rsplit("/", 1)[-1] == ADMIN_TOOL:
        return _admin_tool(S, args[1:])
    return orig(S, args, stdin, env)


for _name in ("python3", "python", "__script__"):
    _wrap(_name, _python)

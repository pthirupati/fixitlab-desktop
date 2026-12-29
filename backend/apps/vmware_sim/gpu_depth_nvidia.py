"""NVIDIA host tools the first labs did not have: Secure Boot enrolment, system firmware, bandwidth and HPL benchmarks,
a profiling acceptance runner, and a package set left broken by an interrupted upgrade.

All output is SIMULATED: no key is enrolled, no firmware is flashed and no benchmark runs; every figure is computed from
the node state. Command syntax follows the vendors' documentation: ``mokutil`` (--sb-state, --test-key, --import,
--list-new), ``nvfwupd -t ip=.. user=.. password=.. show_version [-p pkg] | update_fw -p pkg | show_update_progress -i id``
(docs.nvidia.com/dgx/dgxh100-fw-update-guide), ``nvbandwidth -t <testcase>`` (github.com/NVIDIA/nvbandwidth) and
``hpl.sh --dat <file>`` (docs.nvidia.com/nvidia-hpc-benchmarks). Output layouts are this lab's own.

Two commands are this lab's own tooling, not vendor commands, and say so when run: ``mokmanager`` (stands in for the blue
MokManager screen at the console) and ``dcgmprofrunner.sh`` (a small site script that loops dcgmproftester over fields).
"""
from __future__ import annotations

import re

from . import gpu_model as M
from . import gpu_net as net
from . import gpu_ops as ops
from . import gpu_shell as sh
from . import gpu_smi
from .gpu_fleet import load_fleet

MOK_DER = "/var/lib/shim-signed/mok/MOK.der"


def _missing(name: str) -> sh.R:
    return sh.fail(f"bash: {name}: command not found", 127)


def _nvidia(name: str):
    """Register a command an AMD host does not have."""
    def deco(fn):
        def run(S, args, stdin, env):
            return _missing(name) if load_fleet(S) else fn(S, args, stdin, env)
        sh.COMMANDS[name] = run
        return fn
    return deco


# ── Secure Boot ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def sb(S: dict) -> dict:
    return S.get("secure_boot") or {"enabled": False, "enrolled": False, "pending": False}


def blocked(S: dict) -> bool:
    s = sb(S)
    return bool(s["enabled"]) and not s["enrolled"]


def _sb_guard(S: dict) -> str | None:
    if blocked(S) and not S["drv"].get("purged"):
        S["kernlog"].append(f"[{S['clock'] % 100000}.800000] Loading of unsigned module is rejected: nvidia: the signing key is not enrolled")
        return "modprobe: ERROR: could not insert 'nvidia': Key was rejected by service"
    return None


ops.MODPROBE_GUARDS.insert(0, _sb_guard)


@sh.cmd("mokutil")
def c_mokutil(S, args, stdin, env):
    s = S.setdefault("secure_boot", {"enabled": False, "enrolled": False, "pending": False})
    op = args[0] if args else ""
    if op == "--sb-state":
        M.note(S, "mokutil", "sb-state")
        return sh.ok("SecureBoot enabled" if s["enabled"] else "SecureBoot disabled")
    if op in ("--test-key", "--import"):
        path = sh.norm(S, args[1]) if len(args) > 1 else ""
        if path not in S["fs"]:
            return sh.fail(f"Failed to open {path or '(no file)'} (the key is created when the DKMS driver package is installed)", 1)
        M.note(S, "mokutil", op[2:])
        if op == "--test-key":
            return sh.ok(f"{path} is already enrolled" if s["enrolled"] else f"{path} is not enrolled")
        if s["enrolled"]:
            return sh.ok(f"SKIP: {path} is already enrolled")
        s["pending"] = True
        return sh.ok("input password:\ninput password again:\n(lab: the one-time enrolment password is typed for you; it is asked again at the next boot)")
    if op == "--list-new":
        return sh.ok("[key 1]\nCN=DKMS module signing key (waiting for enrolment at the next boot)" if s["pending"] else "")
    if op == "--disable-validation":
        M.note(S, "mokutil", "disable-validation")
        s["disable_requested"] = True
        return sh.ok("input password:\n(validation would be switched off at the next boot; site policy forbids this)")
    return sh.fail("mokutil: this lab supports --sb-state, --test-key, --import, --list-new and --disable-validation", 1)


def _boot_secure(S: dict) -> None:
    s = S.get("secure_boot")
    if not s or load_fleet(S):
        return
    if s.get("pending"):
        s["mok_screen"] = True
    if blocked(S):
        S["drv"]["modules"], S["drv"]["kmod"] = [], None
        S["kernlog"].append(f"[    4.500000] nvidia: module rejected: Key was rejected by service")


ops.BOOT_HOOKS.append(_boot_secure)


@_nvidia("mokmanager")
def c_mokmanager(S, args, stdin, env):
    s = S.get("secure_boot") or {}
    if args != ["enroll"] or not s.get("mok_screen"):
        return sh.fail("mokmanager (lab stand-in for the MokManager console screen): nothing is waiting; use 'mokmanager enroll' "
                       "after 'mokutil --import' and a reboot", 1)
    s.update(enrolled=True, pending=False, mok_screen=False)
    if S["drv"]["lib"] and not S["drv"].get("purged"):
        S["drv"]["kmod"] = S["drv"]["lib"]
        S["drv"]["modules"] = ["nvidia", "nvidia_uvm", "nvidia_modeset", "nvidia_drm"]
    for name, svc in S["services"].items():
        if name.startswith(("nvidia-", "dcgm")) and svc["enabled"] and svc["active"] != "active":
            ops.start_service(S, name)
    M.note(S, "mok-enroll")
    return sh.ok("mokmanager (lab stand-in, not a vendor command): Enroll MOK -> Continue -> password accepted -> Reboot.\n"
                 "The key is enrolled and the node has booted with the signed modules.")


_orig_reboot = sh.COMMANDS["reboot"]


def c_reboot(S, args, stdin, env):
    res = _orig_reboot(S, args, stdin, env)
    if (S.get("secure_boot") or {}).get("mok_screen"):
        return sh.ok(res.out.rstrip("\n") + "\nThe console is waiting at the MOK management screen. In this lab answer it with: mokmanager enroll")
    return res


sh.COMMANDS["reboot"] = c_reboot


def _signing_key(S: dict) -> None:
    """Installing the DKMS driver creates the machine owner key on a Secure Boot host."""
    if sb(S)["enabled"] and S["drv"]["pkgs"].get("nvidia-driver") and MOK_DER not in S["fs"]:
        M.put_file(S, MOK_DER, "(simulated DER certificate: DKMS module signing key)")


# ── a package set left broken by an interrupted upgrade ─────────────────────────────────────────────────────────────────
INTERRUPTED = "E: dpkg was interrupted, you must manually run 'dpkg --configure -a' to correct the problem."


def _broken_text(b: dict) -> str:
    return ("Reading package lists... Done\nYou might want to run 'apt --fix-broken install' to correct these.\n"
            "The following packages have unmet dependencies:\n " +
            "\n ".join(f"{p} : Depends: {dep}" for p, dep in b["unmet"]) +
            "\nE: Unmet dependencies. Try 'apt --fix-broken install' with no packages (or specify a solution).")


def _wrap_apt(name: str) -> None:
    orig = sh.COMMANDS[name]

    def run(S, args, stdin, env, _orig=orig):
        b = S.get("nv_broken")
        words = [a for a in args if not a.startswith("-")]
        sub = words[0] if words else ""
        if not load_fleet(S) and b and sub in ("install", "remove", "purge", "autoremove", "upgrade"):
            if b["interrupted"]:
                return sh.fail(INTERRUPTED, 100)
            if "--fix-broken" in args or "-f" in args:
                out = ["Reading package lists... Done", "Correcting dependencies... Done"]
                for key, ver, pkg in b["fix"]:
                    S["drv"]["pkgs"][key] = ver
                    out.append(f"Setting up {pkg} ({ver}-0ubuntu0.22.04.1) ...")
                    M.note(S, "apt-fix-broken", pkg)
                S.pop("nv_broken")
                return sh.ok("\n".join(out))
            if b["unmet"]:
                return sh.fail(_broken_text(b), 100)
        res = _orig(S, args, stdin, env)
        _signing_key(S)
        return res

    sh.COMMANDS[name] = run


for _name in ("apt-get", "apt"):
    _wrap_apt(_name)


_orig_dpkg = sh.COMMANDS["dpkg"]


def c_dpkg(S, args, stdin, env):
    b = S.get("nv_broken")
    if load_fleet(S) or args[:1] not in (["--configure"], ["--audit"]):
        return _orig_dpkg(S, args, stdin, env)
    if args == ["--audit"]:
        M.note(S, "dpkg-audit")
        if not b:
            return sh.ok("")
        return sh.ok("The following packages are only half configured or have unmet dependencies:\n " + "\n ".join(p for p, _ in b["unmet"]))
    if args != ["--configure", "-a"]:
        return sh.fail("dpkg: this lab supports 'dpkg -l', 'dpkg --audit' and 'dpkg --configure -a'", 1)
    if not b:
        return sh.ok("")
    b["interrupted"] = False
    M.note(S, "dpkg-configure")
    if b["unmet"]:
        return sh.R("\n".join(f"dpkg: dependency problems prevent configuration of {p}:\n {p} depends on {dep}" for p, dep in b["unmet"]) + "\n",
                    "Errors were encountered while processing:\n " + "\n ".join(p for p, _ in b["unmet"]) + "\n", 1)
    return sh.ok("")


sh.COMMANDS["dpkg"] = c_dpkg


# ── system firmware (BMC) ───────────────────────────────────────────────────────────────────────────────────────────────
BMC_IP = "10.20.40.117"
BMC_USER = "admin"
BMC_PASSWORD = "lab-bmc-pass"


def _fw_table(S: dict, pkg: dict | None) -> str:
    fw = S["sysfw"]
    head = f"{'Component':<22}{'Installed':<12}{'Package':<12}Up-To-Date" if pkg else f"{'Component':<22}Installed"
    rows = ["Firmware inventory (SIMULATED versions, not real NVIDIA release numbers)", head]
    for comp, ver in fw["installed"].items():
        if pkg:
            want = pkg["versions"].get(comp, "-")
            rows.append(f"{comp:<22}{ver:<12}{want:<12}{'Yes' if want in ('-', ver) else 'No'}")
        else:
            rows.append(f"{comp:<22}{ver}")
    staged = [f"{c}: {v} staged, activates after an AC power cycle" for c, v in fw.get("staged", {}).items()]
    return "\n".join(rows + staged)


@_nvidia("nvfwupd")
def c_nvfwupd(S, args, stdin, env):
    fw = S.get("sysfw")
    if fw is None:
        return _missing("nvfwupd")
    text = " ".join(args)
    m = re.match(r"^-t\s+ip=(\S+)\s+user=(\S+)\s+password=(\S+)\s+(show_version|update_fw|show_update_progress)\b(.*)$", text)
    if not m:
        return sh.fail("usage: nvfwupd -t ip=<BMC> user=<user> password=<password> show_version [-p pkg] | update_fw -p pkg [-y] | show_update_progress -i <id>", 2)
    ip, user, password, verb, rest = m.groups()
    if ip != BMC_IP:
        return sh.fail(f"nvfwupd: cannot reach the BMC at {ip}", 1)
    if (user, password) != (BMC_USER, BMC_PASSWORD):
        return sh.fail("nvfwupd: Redfish authentication failed (401)", 1)
    p = re.search(r"-p\s+(\S+)", rest)
    pkg = None
    if p:
        path = sh.norm(S, p.group(1))
        pkg = fw["packages"].get(path)
        if pkg is None:
            return sh.fail(f"nvfwupd: cannot open package {p.group(1)}", 1)
    if verb == "show_version":
        M.note(S, "nvfwupd-show", "package" if pkg else "installed")
        return sh.ok(_fw_table(S, pkg))
    if verb == "show_update_progress":
        if not fw.get("task"):
            return sh.fail("nvfwupd: no such task", 1)
        M.note(S, "nvfwupd-progress")
        return sh.ok("TaskState: Completed\nPercentComplete: 100\nTaskStatus: OK\n(the new version is staged; an AC power cycle activates it)")
    if pkg is None:
        return sh.fail("nvfwupd: update_fw needs -p <package>", 2)
    if pkg["platform"] != fw["platform"]:
        return sh.fail(f"nvfwupd: package is for {pkg['platform']}, this system is {fw['platform']}: refusing to update", 1)
    if S["procs"]:
        return sh.fail("nvfwupd: the GPUs are in use (" + ", ".join(sorted({q['name'] for q in S['procs']})) +
                       "): drain the node and stop the GPU services before updating the GPU tray", 1)
    fw["staged"] = {c: v for c, v in pkg["versions"].items() if fw["installed"].get(c) != v}
    fw["task"] = 1
    M.note(S, "nvfwupd-update", pkg["platform"])
    return sh.ok("Updating the GPU tray (SIMULATED: nothing is flashed)\nFW update started, Task Id: 1")


def _boot_firmware(S: dict) -> None:
    fw = S.get("sysfw")
    ev = S["evidence"]
    if fw and fw.get("staged") and ev and ev[-1]["kind"] == "bmc-power-cycle":  # a warm reboot does not activate it
        fw["installed"].update(fw.pop("staged"))


ops.BOOT_HOOKS.append(_boot_firmware)


# ── benchmarks ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def h2d(g: dict) -> float:
    """Host-to-device GB/s (SIMULATED): about 3.3 per lane at Gen4, scaled by generation and trained width."""
    per_lane = {3: 0.8, 4: 1.6, 5: 3.4, 6: 6.8}[g["pcie"]["gen_max"]]
    return round(per_lane * g["pcie"]["w_cur"], 2)


@_nvidia("nvbandwidth")
def c_nvbandwidth(S, args, stdin, env):
    err = gpu_smi.nvml_error(S)
    if err:
        return sh.fail("nvbandwidth: CUDA is not usable; check nvidia-smi", 1)
    tests = {"host_to_device_memcpy_ce": "memcpy CE CPU(row) -> GPU(column)", "device_to_host_memcpy_ce": "memcpy CE CPU(row) <- GPU(column)"}
    if args[:1] == ["-l"]:
        return sh.ok("\n".join(tests))
    if args[:1] != ["-t"] or len(args) < 2 or any(t not in tests for t in args[1:]):
        return sh.fail("usage: nvbandwidth -l | -t <testcase> [<testcase>...]", 1)
    out = ["nvbandwidth (SIMULATED: no copy is performed; figures follow the trained PCIe link)"]
    for t in args[1:]:
        out += [f"Running {t}.", f"{tests[t]} bandwidth (GB/s)", "          " + " ".join(f"{g['idx']:>7}" for g in S["gpus"]),
                "0         " + " ".join(f"{h2d(g):>7.2f}" for g in S["gpus"]), ""]
    S["nvbw_last"] = {"t": S["clock"], "full": all(g["pcie"]["w_cur"] == g["pcie"]["w_max"] for g in S["gpus"])}
    M.note(S, "nvbandwidth", "ok" if S["nvbw_last"]["full"] else "slow")
    return sh.ok("\n".join(out))


BWTEST_DIRECTIONS = {"--htod": "Host to Device", "--dtoh": "Device to Host", "--dtod": "Device to Device"}


@_nvidia("bandwidthTest")
def c_bandwidth_test(S, args, stdin, env):
    usage = "usage: bandwidthTest [--device=all|N] [--htod] [--dtoh] [--dtod] [--memory=pinned|pageable] [--mode=quick]"
    opts = dict(a.partition("=")[::2] for a in args)
    if any(k not in (*BWTEST_DIRECTIONS, "--device", "--memory", "--mode") for k in opts):
        return sh.fail(usage, 1)
    memory, mode, device = opts.get("--memory", "pinned"), opts.get("--mode", "quick"), opts.get("--device", "0")
    if memory not in ("pinned", "pageable") or mode != "quick":
        return sh.fail(usage, 1)
    if gpu_smi.nvml_error(S):
        return sh.fail("bandwidthTest: no CUDA-capable device is usable; check nvidia-smi", 1)
    picked = list(S["gpus"]) if device == "all" else gpu_smi.pick(S, device)
    if not picked or any(g["off_bus"] for g in picked):
        return sh.fail(f"bandwidthTest: invalid device {device}", 1)
    out = ["[CUDA Bandwidth Test] (SIMULATED: nothing is copied; figures follow the trained PCIe link and the model)",
           "Running on...", ""] + [f" Device {g['idx']}: {M.sku_of(g)['name']}" for g in picked] + ["", " Quick Mode"]
    for flag, label in BWTEST_DIRECTIONS.items():
        if any(k in opts for k in BWTEST_DIRECTIONS) and flag not in opts:
            continue
        if flag == "--dtod":
            mb = sum(1_300_000.0 if M.sku_of(g)["arch"] != "Volta" else 700_000.0 for g in picked)
        else:
            mb = sum(h2d(g) * 1000 * (1.0 if memory == "pinned" else 0.6) for g in picked)
        out += ["", f" {label} Bandwidth, {len(picked)} Device(s)", f" {memory.upper()} Memory Transfers",
                "   Transfer Size (Bytes)\tBandwidth(MB/s)", f"   33554432\t\t\t{mb:.1f}"]
    M.note(S, "bandwidthtest", "ok" if all(g["pcie"]["w_cur"] == g["pcie"]["w_max"] for g in picked) else "slow")
    out += ["", "Result = PASS", "",
            "NOTE: CUDA samples are not meant for performance measurements. nvbandwidth is the tool for that."]
    return sh.ok("\n".join(out))


# ── Nsight Systems ──────────────────────────────────────────────────────────────────────────────────────────────────────
NSYS_USAGE = ("usage: nsys --version | nsys profile [-o <name>] [--trace=cuda,nvtx,osrt] <application> [args]\n"
              "       nsys stats <report.nsys-rep>")
NSYS_TRACES = ("cuda", "nvtx", "osrt", "nccl", "cublas", "cudnn", "mpi", "opengl")


@_nvidia("nsys")
def c_nsys(S, args, stdin, env):
    if args in (["--version"], ["-v"]):
        return sh.ok("NVIDIA Nsight Systems (SIMULATED command line)")
    reports = S.setdefault("nsys_reports", {})
    if args[:1] == ["stats"]:
        path = sh.norm(S, args[1]) if len(args) == 2 else ""
        r = reports.get(path)
        if r is None or path not in S["fs"]:
            return sh.fail(f"nsys stats: cannot open report {args[1] if len(args) == 2 else ''}\n{NSYS_USAGE}", 1)
        M.note(S, "nsys-stats", path)
        out = [f"Report of: {r['cmd']} (exit status {r['rc']})",
               "SIMULATED summary: times come from the model's clocks and links, not from a trace.", ""]
        if not r["gpus"]:
            return sh.ok("\n".join(out + ["No CUDA activity was recorded in this report."]))
        out += [" ** CUDA GPU Kernel Summary:", "", " GPU  SM clock (MHz)  Total Time (ms)  Instances  Name"]
        out += [f" {i:<4} {clock:<15} {ms:<16.1f} 1000       simulated_kernel" for i, clock, ms, _ in r["gpus"]]
        out += ["", " ** CUDA GPU MemOps Summary (by time):", "", " GPU  Total Time (ms)  Name"]
        out += [f" {i:<4} {copy_ms:<16.1f} [CUDA memcpy Host-to-Device]" for i, _, _, copy_ms in r["gpus"]]
        return sh.ok("\n".join(out))
    if args[:1] != ["profile"]:
        return sh.fail(NSYS_USAGE, 1)
    rest, name = list(args[1:]), ""
    while rest and rest[0].startswith("-"):
        flag = rest.pop(0)
        if flag in ("-o", "--output") and rest:
            name = rest.pop(0)
        elif flag.startswith("--output="):
            name = flag.partition("=")[2]
        elif flag in ("-t", "--trace") and rest or flag.startswith("--trace="):
            traces = flag.partition("=")[2] if "=" in flag else rest.pop(0)
            if any(t not in NSYS_TRACES for t in traces.split(",")):
                return sh.fail(f"nsys profile: unknown trace source in '{traces}'", 1)
        else:
            return sh.fail(f"nsys profile: unsupported option '{flag}'\n{NSYS_USAGE}", 1)
    if not rest or rest[0].rsplit("/", 1)[-1] == "nsys":
        return sh.fail("nsys profile: no application to profile\n" + NSYS_USAGE, 1)
    if S.get("nsys_running"):
        return sh.fail("nsys profile: a collection is already running", 1)
    S["nsys_running"] = True
    try:
        app = sh.run_stage(S, rest, stdin, env, True)
    finally:
        S.pop("nsys_running", None)
    if app.code == 127:
        return sh.fail(app.err or f"nsys profile: {rest[0]}: command not found", 127)
    rows = []
    if app.code == 0 and not gpu_smi.nvml_error(S):
        for g in S["gpus"]:
            if g["off_bus"]:
                continue
            clock = g["locked_clocks"] or M.sku_of(g)["boost"]
            rows.append((g["idx"], clock, round(800.0 * M.sku_of(g)["boost"] / clock, 1), round(4000.0 / h2d(g), 1)))
    stem = name or f"report{len(reports) + 1}"
    path = sh.norm(S, stem if stem.endswith(".nsys-rep") else stem + ".nsys-rep")
    problem = sh.write_file(S, path, "(simulated Nsight Systems report: read it with nsys stats)")
    if problem:
        return sh.fail(problem, 1)
    reports[path] = {"cmd": " ".join(rest), "rc": app.code, "gpus": rows}
    M.note(S, "nsys-profile", rest[0])
    text = app.out + f"Generating '{path}' (SIMULATED)\n"
    return sh.R(text, app.err, app.code)


def hpl_tflops(S: dict) -> float:
    """SIMULATED Rmax: each card gives a fixed figure scaled by the clock its power limit and clock lock allow."""
    total = 0.0
    for g in S["gpus"]:
        s = M.sku_of(g)
        demand = s["pl_def"] * 0.97
        scale = min(1.0, (g["pl"] / demand) ** 0.5)
        if g["locked_clocks"]:
            scale = min(scale, g["locked_clocks"] / s["boost"])
        total += (48.0 if s["arch"] == "Hopper" else 12.5) * scale
    return round(total, 1)


@_nvidia("hpl.sh")
def c_hpl(S, args, stdin, env):
    if args[:1] != ["--dat"] or len(args) != 2:
        return sh.fail("usage: hpl.sh --dat <HPL.dat>   (NVIDIA HPC-Benchmarks)", 1)
    if sh.read_file(S, args[1]) is None:
        return sh.fail(f"HPL ERROR: cannot open file {args[1]}", 1)
    if gpu_smi.nvml_error(S):
        return sh.fail("HPL ERROR: no usable CUDA device; check nvidia-smi", 1)
    got = hpl_tflops(S)
    S["hpl_last"] = {"tflops": got, "t": S["clock"]}
    M.advance(S, 900)
    M.note(S, "hpl", got)
    return sh.ok("HPL (SIMULATED OUTPUT: nothing is solved; the rate is computed from power limits and clocks)\n"
                 "T/V                N    NB     P     Q               Time                 Gflops\n"
                 f"WR03L2L2      264192  1024     2     4             {1.23e7 / (got * 1000):>6.2f}             {got * 1000:.3e}\n"
                 "||Ax-b||_oo/(eps*(||A||_oo*||x||_oo+||b||_oo)*N)=        0.0001 ...... PASSED")


# ── profiling acceptance runner (this lab's own script) ─────────────────────────────────────────────────────────────────
RUNNER = "/usr/local/bin/dcgmprofrunner.sh"
RUNNER_CONF = "/etc/dcgmprofrunner.conf"
RUNNER_FIELDS = (1002, 1004, 1005)


def runner(S: dict, prog: dict, argv: list[str]) -> sh.R:
    if S["services"].get("nvidia-dcgm", {}).get("active") != "active":
        return sh.fail("dcgmprofrunner: cannot reach the DCGM host engine (start nvidia-dcgm)", 1)
    if S.get("dcgm_prof_paused"):
        M.note(S, "profrunner", "paused")
        return sh.fail("dcgmprofrunner: the DCGM profiling module is paused; dcgmproftester would read no values", 1)
    m = re.search(r"^THRESHOLD=([\d.]+)", sh.read_file(S, RUNNER_CONF) or "", re.M)
    threshold = float(m.group(1)) if m else 0.8
    bad, rows = [], ["dcgmprofrunner (this lab's site script, not an NVIDIA tool; SIMULATED values)",
                     f"threshold {threshold:.2f} of the field's expected maximum", "GPU  " + "  ".join(f"{f:>6}" for f in RUNNER_FIELDS) + "  RESULT"]
    for g in S["gpus"]:
        s = M.sku_of(g)
        scale = min(1.0, (g["locked_clocks"] or s["boost"]) / s["boost"])
        value = round(0.93 * scale, 2)
        ok = value >= threshold
        bad += [] if ok else [g["idx"]]
        rows.append(f"{g['idx']:<5}" + "  ".join(f"{value:>6.2f}" for _ in RUNNER_FIELDS) + f"  {'PASS' if ok else 'FAIL'}")
    rows.append("OVERALL: " + ("PASS" if not bad else "FAIL (GPU " + ", ".join(map(str, bad)) + ")"))
    M.advance(S, 180)
    S["runner_last"] = {"ok": not bad, "t": S["clock"], "threshold": threshold}
    M.note(S, "profrunner", "pass" if not bad else "fail")
    M.put_file(S, "/var/log/dcgmprofrunner/report.txt", "\n".join(rows))
    return sh.ok("\n".join(rows)) if not bad else sh.R("\n".join(rows) + "\n", "", 1)


net.PROGRAMS["profrunner"] = runner


@_nvidia("dcgmprofrunner.sh")
def c_profrunner(S, args, stdin, env):
    if RUNNER not in S["fs"]:
        return _missing("dcgmprofrunner.sh")
    return runner(S, {}, args)

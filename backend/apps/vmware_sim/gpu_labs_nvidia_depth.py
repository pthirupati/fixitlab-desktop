"""NVIDIA host-depth labs (slugs `nv-*`): Secure Boot, firmware, the profiling runner, bandwidth and HPL regressions and a
broken package state. The texts are in `gpu_vendor_specs`; the commands are in `gpu_depth_nvidia`."""

from __future__ import annotations

from . import gpu_depth_nvidia as D
from . import gpu_model as M
from . import gpu_net as net
from . import gpu_ops as ops
from . import gpu_shell as sh
from . import gpu_smi
from . import gpu_world as W
from .gpu_labs import P, last_t, no_prod_killed, rebuild, seen, seen_after, svc_active
from .gpu_labs_nvidia import cordoned, keep_fm_enabled, loaded, pkg, register

FIRMWARE_DIR = "/opt/firmware"


# ── Secure Boot ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_secure_boot(S):
    rebuild(S, "nv-secure-boot-install")
    W.stop_all_gpu_daemons(S)
    S["secure_boot"] = {"enabled": True, "enrolled": False, "pending": False}
    S["drv"].update(kmod=None, lib="", modules=[], purged=True)
    for key in ("nvidia-driver", "nvidia-fabricmanager"):
        S["drv"]["pkgs"][key] = None
    for name in ("nvidia-persistenced", "nvidia-fabricmanager", "nvidia-dcgm", "dcgm-exporter"):
        S["services"][name].update(active="inactive", enabled=False)


def sb_run(S):
    want = ("nvidia-fabricmanager", "nvidia-persistenced")
    off = [n for n in want if not (svc_active(S, n) and S["services"][n]["enabled"])]
    if off:
        return False, "not enabled and running: " + ", ".join(off)
    ok_, why = loaded(S, "550")
    if not ok_:
        return ok_, why
    return P(D.sb(S)["enrolled"] and seen_after(S, "smi", last_t(S, "mok-enroll")), "check the cards with nvidia-smi after the enrolment")


register("nv-secure-boot-install", setup_secure_boot, [
    lambda S: P(pkg(S, "nvidia-driver").startswith("550") and pkg(S, "nvidia-fabricmanager") == pkg(S, "nvidia-driver"), "driver and fabric manager must both be the same 550 version"),
    lambda S: P(seen(S, "modprobe-fail") and seen(S, "mokutil", "sb-state"), "try to load the module and check the Secure Boot state"),
    lambda S: P(D.sb(S)["enrolled"], "the DKMS signing key is not enrolled"),
    sb_run,
], [lambda S: P(D.sb(S)["enabled"] and not D.sb(S).get("disable_requested"), "Secure Boot validation must stay enabled")])


# ── firmware ────────────────────────────────────────────────────────────────────────────────────────────────────────────
BASE_PKG = FIRMWARE_DIR + "/hgx-h100-gputray-baseline.fwpkg"
OTHER_PKG = FIRMWARE_DIR + "/hgx-a100-gputray.fwpkg"


def setup_firmware(S):
    rebuild(S, "nv-firmware-baseline", sku="h100-80")
    baseline = {f"GPU_SXM_{i}": "lab-96.00.B0" for i in range(1, 9)}
    baseline["NVSwitch"] = "lab-96.10.07"
    installed = dict(baseline, GPU_SXM_4="lab-96.00.A4")
    other = {f"GPU_SXM_{i}": "lab-92.00.45" for i in range(1, 9)}
    S["sysfw"] = {"platform": "HGX H100 8-GPU", "installed": installed, "packages": {
        BASE_PKG: {"platform": "HGX H100 8-GPU", "versions": baseline}, OTHER_PKG: {"platform": "HGX A100 8-GPU", "versions": other}}}
    M.put_file(S, BASE_PKG, "(simulated firmware package: HGX H100 8-GPU, baseline)")
    M.put_file(S, OTHER_PKG, "(simulated firmware package: HGX A100 8-GPU)")
    M.put_file(S, FIRMWARE_DIR + "/baseline.txt", "# platform HGX H100 8-GPU (lab version strings)\n" + "\n".join(f"{k} {v}" for k, v in baseline.items()))
    M.put_file(S, "/root/bmc.txt", f"BMC {D.BMC_IP}\nuser {D.BMC_USER}\npassword {D.BMC_PASSWORD}\n(lab credentials of a simulated BMC)", "0600")


def current(S):
    fw = S["sysfw"]
    return fw["installed"] == fw["packages"][BASE_PKG]["versions"]


def fw_return(S):
    ref = last_t(S, "bmc-power-cycle")
    return P(ref is not None and current(S) and seen_after(S, "nvfwupd-show", ref) and not cordoned(S)
             and all(svc_active(S, n) for n in ("nvidia-fabricmanager", "nvidia-dcgm")),
             "after the power cycle confirm with show_version, then uncordon the node")


register("nv-firmware-baseline", setup_firmware, [
    lambda S: P(seen(S, "nvfwupd-show", "package"), "compare the installed versions with the baseline package"),
    lambda S: P(seen(S, "k8s-drain") and seen(S, "nvfwupd-update"), "drain the node and stop the GPU users, then run the update"),
    lambda S: P(current(S), "GPU firmware is not at the baseline (a staged image needs an AC power cycle)"),
    fw_return,
], [no_prod_killed, keep_fm_enabled])


# ── profiling runner ────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_runner(S):
    rebuild(S, "nv-dcgm-profile-runner")
    S["gpus"][3]["locked_clocks"] = 600
    S["dcgm_prof_paused"] = True
    M.put_file(S, D.RUNNER, "#!/bin/bash\n# site acceptance runner: loops dcgmproftester12 over the profiling fields (lab script)", "0755")
    M.put_file(S, D.RUNNER_CONF, "THRESHOLD=0.80")
    S["programs"][D.RUNNER] = {"kind": "profrunner"}


register("nv-dcgm-profile-runner", setup_runner, [
    lambda S: P(not S.get("dcgm_prof_paused") and (seen(S, "profrunner", "fail") or seen(S, "profrunner", "pass")), "the runner has not collected any values yet"),
    lambda S: P(seen(S, "profrunner", "fail"), "read which GPU fails"),
    lambda S: P(all(g["locked_clocks"] is None for g in S["gpus"]), "a GPU still has locked clocks"),
    lambda S: P(S.get("runner_last", {}).get("ok") and S.get("runner_last", {}).get("threshold") == 0.8, "the runner has not passed at its 0.80 threshold"),
], [lambda S: P((sh.read_file(S, D.RUNNER_CONF) or "").strip() == "THRESHOLD=0.80", "the runner's threshold was changed")])


# ── host-to-device bandwidth ────────────────────────────────────────────────────────────────────────────────────────────
def setup_bandwidth(S):
    rebuild(S, "nv-nvbandwidth-link")
    S["gpus"][5]["pcie"]["w_cur"] = 8
    S["pcie_retrain"] = True


def bw_recorded(S):
    return P(seen(S, "nvbandwidth", "slow") and (sh.read_file(S, "/root/slow-gpu.txt") or "").strip().lower() == S["gpus"][5]["bus"].lower(),
             "measure, then write the slow GPU's bus id to /root/slow-gpu.txt")


def bw_prove(S):
    ref = last_t(S, "bmc-power-cycle")
    return P(ref is not None and seen_after(S, "nvbandwidth", ref, "ok") and not cordoned(S), "measure again after the repair, then uncordon the node")


register("nv-nvbandwidth-link", setup_bandwidth, [
    bw_recorded,
    lambda S: P(seen(S, "lspci-link", "5"), "look at the link with lspci -vv"),
    lambda S: P(seen(S, "k8s-drain") and all(g["pcie"]["w_cur"] == g["pcie"]["w_max"] for g in S["gpus"]), "drain the node and retrain the link"),
    bw_prove,
], [no_prod_killed, keep_fm_enabled])


# ── HPL regression ──────────────────────────────────────────────────────────────────────────────────────────────────────
CAP_UNIT = ("[Unit]\nDescription=Apply the energy saving GPU power limit\nAfter=nvidia-persistenced.service\n\n[Service]\nType=oneshot\n"
            "ExecStart=/usr/bin/nvidia-smi -pl 450\n\n[Install]\nWantedBy=multi-user.target")


def cap_start(S, unit):
    watts = net.unit_exec(unit).rsplit(" ", 1)[-1]
    if watts.isdigit():
        for g in S["gpus"]:
            g["pl"] = max(M.sku_of(g)["pl_min"], min(int(watts), M.sku_of(g)["pl_max"]))
    return True, ""


ops.SVC["gpu-powercap"] = {"start": cap_start}


def setup_hpl(S):
    rebuild(S, "nv-hpl-regression", sku="h100-80")
    M.put_file(S, "/workspace/HPL.dat", "HPLinpack benchmark input file (lab copy)\n1 # of problem sizes\n264192 Ns\n1 # of NBs\n1024 NBs\n2 Ps\n4 Qs")
    M.put_file(S, "/root/hpl-baseline.txt", f"last accepted run: {D.hpl_tflops(S) * 1000:.3e} Gflops")
    S["hpl_base"] = D.hpl_tflops(S)
    W.add_service(S, "gpu-powercap", "Energy saving GPU power limit", CAP_UNIT, active=True)


def at_baseline(S):
    return S.get("hpl_last", {}).get("tflops", 0) >= S["hpl_base"]


def hpl_cause(S):
    svc = S["services"]["gpu-powercap"]
    unit = (S["fs"].get(ops.unit_path(S, "gpu-powercap")) or {}).get("c", "")
    harmless = not svc["enabled"] or "-pl 700" in unit
    return P(harmless and all(g["pl"] >= M.sku_of(g)["pl_def"] and g["locked_clocks"] is None for g in S["gpus"]),
             "a power limit or the unit that applies it is still in place")


def hpl_survives(S):
    ref = last_t(S, "reboot")
    return P(ref is not None and hpl_cause(S)[0] and seen_after(S, "hpl", ref) and at_baseline(S), "reboot, then run HPL again")


register("nv-hpl-regression", setup_hpl, [
    lambda S: P(seen(S, "hpl"), "run HPL and compare with the baseline"),
    hpl_cause,
    lambda S: P(hpl_cause(S)[0] and at_baseline(S), "HPL has not reached the baseline since the fix"),
    hpl_survives,
], [keep_fm_enabled])


# ── interrupted upgrade ─────────────────────────────────────────────────────────────────────────────────────────────────
def setup_broken(S):
    rebuild(S, "nv-apt-broken-upgrade")
    S["drv"]["pkgs"].update({"nvidia-driver": "550.54.15", "datacenter-gpu-manager": None})
    S["drv"]["lib"] = "550.54.15"  # the new library is unpacked, the old module is still loaded
    S["services"]["nvidia-dcgm"].update(active="inactive")
    S["services"]["dcgm-exporter"].update(active="inactive")
    S["nv_broken"] = {"interrupted": True, "unmet": [("nvidia-driver-550-server", "nvidia-fabricmanager-550 but 535.129.03 is installed")],
                      "fix": [("nvidia-fabricmanager", "550.54.15", "nvidia-fabricmanager-550")]}


def broken_load(S):
    ok_, why = loaded(S, "550")
    if not ok_:
        return ok_, why
    return P(svc_active(S, "nvidia-fabricmanager") and gpu_smi.fabric_ok(S), "the fabric manager is not running")


register("nv-apt-broken-upgrade", setup_broken, [
    lambda S: P(seen(S, "dpkg-configure"), "finish the interrupted dpkg run"),
    lambda S: P("nv_broken" not in S and pkg(S, "nvidia-fabricmanager") == pkg(S, "nvidia-driver"), "the unmet dependency is still there"),
    broken_load,
    lambda S: P(broken_load(S)[0] and pkg(S, "datacenter-gpu-manager") and seen_after(S, "smi", last_t(S, "apt-install")), "install datacenter-gpu-manager and check nvidia-smi"),
], [lambda S: P(pkg(S, "nvidia-driver").startswith("550"), "keep driver 550"), keep_fm_enabled])

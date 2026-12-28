"""AMD Instinct labs (slugs `amd-*`): amdgpu/ROCm install, upgrade, rollback and removal, DKMS, partitioning, RAS, logs,
containers and acceptance testing. The texts are in `gpu_vendor_specs`; the host model is `gpu_fleet.amd.host`.
"""

from __future__ import annotations

from . import gpu_model as M
from . import gpu_net as net
from . import gpu_shell as sh
from . import gpu_world as W
from .gpu_fleet import load_fleet
from .gpu_fleet.amd import host as H
from .gpu_fleet.amd import node as N
from .gpu_labs import LABS, P, last_t, lim, no_prod_killed, rebuild, seen, seen_after
from .gpu_vendor_specs import SPECS

_ = W


def register(slug, setup, preds, constraints):
    spec = SPECS[slug]
    LABS.register(slug, title=spec["title"], ticket=spec["ticket"], setup=setup,
                  tasks=[(tid, text, hint, pred) for (tid, text, hint), pred in zip(spec["tasks"], preds, strict=True)],
                  constraints=constraints, limitations=lim(*spec["limitations"]))


def world(S, slug, **kw):
    rebuild(S, slug)
    return H.amd_world(S, **kw)


def node(S):
    return load_fleet(S)


def pkg(S, name):
    return node(S)["pkgs"][name]


def both(S, rel):
    return P(pkg(S, "amdgpu-dkms") == rel and pkg(S, "rocm") == rel, f"driver and ROCm must both be {rel}")


def running(S, rel):
    n = node(S)
    return P(n["driver_loaded"] and n["driver_release"] == rel, f"the loaded amdgpu driver is not the {rel} one")


def groups_ok(S):
    return P({"render", "video"} <= set(node(S)["users"]["vllm"]), "vllm is not in the render and video groups")


def with_installer(S, rel):
    n = node(S)
    n["pkgs"]["amdgpu-install"], n["repo"] = rel, rel


# ── install ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def in_verify(S):
    ref = last_t(S, "reboot")
    ok_, why = running(S, "6.4")
    if not ok_:
        return ok_, why
    return P(seen_after(S, "rocminfo", ref) and seen_after(S, "amd-smi", ref) and groups_ok(S)[0], "after the reboot run rocminfo and amd-smi list")


register("amd-driver-rocm-install", lambda S: world(S, "amd-driver-rocm-install", installed=None), [
    lambda S: P(pkg(S, "amdgpu-install") == "6.4", "install the ROCm 6.4 amdgpu-install package"),
    lambda S: both(S, "6.4"),
    groups_ok,
    in_verify,
], [lambda S: P(pkg(S, "amdgpu-install") in (None, "6.4"), "a different release was configured")])


# ── upgrade ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_upgrade(S):
    world(S, "amd-rocm-upgrade", installed="6.2")
    with_installer(S, "6.2")


def up_verify(S):
    ref = last_t(S, "reboot")
    ok_, why = running(S, "6.4")
    if not ok_:
        return ok_, why
    return P(seen_after(S, "amd-smi", ref, "static") and seen_after(S, "rocminfo", ref), "after the reboot check amd-smi static --driver and rocminfo")


register("amd-rocm-upgrade", setup_upgrade, [
    lambda S: P(pkg(S, "amdgpu-install") == "6.4", "the installer package is still the 6.2 one"),
    lambda S: both(S, "6.4"),
    lambda S: running(S, "6.4"),
    up_verify,
], [groups_ok])


# ── rollback ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_rollback(S):
    world(S, "amd-rocm-rollback", installed="6.4")
    with_installer(S, "6.4")


def rb_hold(S):
    ref = last_t(S, "reboot")
    held = {"amdgpu-dkms", "rocm"} <= set(S["drv"].get("holds", []))
    return P(held and running(S, "6.2")[0] and seen_after(S, "rocminfo", ref), "hold amdgpu-dkms and rocm, and check with rocminfo")


register("amd-rocm-rollback", setup_rollback, [
    lambda S: P(seen(S, "amdgpu-uninstall"), "uninstall the 6.4 stack with amdgpu-uninstall"),
    lambda S: both(S, "6.2"),
    lambda S: running(S, "6.2"),
    rb_hold,
], [groups_ok])


# ── removal ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_remove(S):
    world(S, "amd-rocm-remove", installed="6.4")
    with_installer(S, "6.4")


def gone(S):
    return P(not pkg(S, "rocm") and not pkg(S, "amdgpu-dkms"), "ROCm or amdgpu-dkms is still installed")


def rm_verify(S):
    ref = last_t(S, "reboot")
    return P(gone(S)[0] and not node(S)["driver_loaded"] and ref is not None and seen_after(S, "lsmod", ref) and seen_after(S, "dpkg-l", ref),
             "after the reboot check lsmod and dpkg -l")


register("amd-rocm-remove", setup_remove, [
    gone,
    lambda S: P(pkg(S, "amdgpu-install") is None, "the amdgpu-install package is still installed"),
    lambda S: P(seen(S, "reboot") and not node(S)["driver_loaded"], "reboot so the module is unloaded"),
    rm_verify,
], [lambda S: P(S["drv"]["pkgs"].get("docker"), "Docker was removed")])


# ── DKMS ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_dkms(S):
    n = world(S, "amd-dkms-kernel-update", installed="6.4")
    S["host"]["kernel"] = H.KERNEL_NEW
    n["driver_loaded"] = False
    S["drv"]["modules"] = []
    S["kernlog"].append(f"[    4.200000] amdgpu: no DKMS module built for kernel {H.KERNEL_NEW}")


register("amd-dkms-kernel-update", setup_dkms, [
    lambda S: P(seen(S, "dkms-status"), "compare dkms status with uname -r"),
    lambda S: P(H.KERNEL_NEW in node(S)["headers"], "the headers of the running kernel are not installed"),
    lambda S: running(S, "6.4"),
    lambda S: P(running(S, "6.4")[0] and seen_after(S, "amd-smi", last_t(S, "dkms-build"), "list"), "confirm with amd-smi list"),
], [lambda S: both(S, "6.4"), lambda S: P(S["host"]["kernel"] == H.KERNEL_NEW, "keep the new kernel")])


# ── partitioning ────────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_partition(S):
    world(S, "amd-partition-cpx-nps4", installed="6.4")
    M.add_proc(S, "batch", "python", "python reindex_embeddings.py", 2, 40000, 30, age=3 * 86400)


def modes(S, key, want):
    return P(all(g[key] == want for g in node(S)["gpus"]), f"not every GPU is {want}")


def nps(S):
    ok_, why = modes(S, "mem_partition", "NPS4")
    if not ok_:
        return ok_, why
    return P(not any(g.get("mem_reload") for g in node(S)["gpus"]) and node(S)["driver_loaded"], "reload amdgpu so NPS4 takes effect")


register("amd-partition-cpx-nps4", setup_partition, [
    lambda S: P(not S["procs"], "a process still uses a GPU"),
    lambda S: modes(S, "partition", "CPX"),
    nps,
    lambda S: P(modes(S, "partition", "CPX")[0] and nps(S)[0] and seen_after(S, "amd-smi", last_t(S, "modprobe"), "list"), "count the devices with amd-smi list"),
], [lambda S: P(len(N.present(node(S))) == 8, "a GPU is missing")])


# ── RAS ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_ras(S):
    n = world(S, "amd-ras-uncorrectable-ecc", installed="6.4")
    n["gpus"][4].update(ue=2, pending=2)
    S["kernlog"].append(f"[ 1101.220000] amdgpu {n['gpus'][4]['bdf']}: amdgpu: RAS: 2 uncorrectable hardware errors detected in umc block")
    M.add_proc(S, "vllm", "vllm", "python -m vllm.entrypoints.openai.api_server", 0, 150000, 70, age=4 * 86400, prod=True)
    M.add_proc(S, "batch", "python", "python eval_batch.py", 4, 60000, 90, age=86400)


def reset_targets(S):
    return {e["target"] for e in S["evidence"] if e["kind"] == "amd-reset"}


register("amd-ras-uncorrectable-ecc", setup_ras, [
    lambda S: P(seen(S, "amd-smi", "metric") or seen(S, "dmesg"), "find the card with amd-smi metric -e or dmesg"),
    lambda S: P(not any(4 in p["gpu"] for p in S["procs"]), "the batch job still holds GPU 4"),
    lambda S: P(node(S)["gpus"][4]["ue"] == 0 and len(node(S)["gpus"][4]["bad_pages"]) >= 2, "GPU 4 has not been reset"),
    lambda S: P(node(S)["gpus"][4]["ue"] == 0 and seen_after(S, "amd-smi", last_t(S, "amd-reset", "4"), "bad-pages"), "confirm with amd-smi bad-pages after the reset"),
], [no_prod_killed, lambda S: P(reset_targets(S) <= {"4"}, "another GPU was reset"),
    lambda S: P(any(p["name"] == "vllm" for p in S["procs"]), "the production server is gone")])


# ── log triage ──────────────────────────────────────────────────────────────────────────────────────────────────────────
TRIAGE = ((1, "XGMI", "RESET_GPU", "amdgpu: xGMI link error reported, link 3 down"),
          (4, "UMC_UE", "RESET_GPU", "amdgpu: RAS: uncorrectable hardware errors detected in umc block"),
          (5, "RING_TIMEOUT", "RESTART_APP", "[drm:amdgpu_job_timedout] *ERROR* ring comp_1.0.0 timeout"),
          (6, "THERMAL", "CHECK_COOLING", "amdgpu: GPU over temperature range detected, clocks throttled"))
RUNBOOK = """Triage file: /root/ras-triage.txt, one line per event:  <BDF> <EVENT> <ACTION>
Events and actions (this site's runbook, not an AMD code list):
  XGMI          (xGMI link error)                     RESET_GPU
  UMC_UE        (uncorrectable error in the umc block) RESET_GPU
  RING_TIMEOUT  (a job timed out on a ring)            RESTART_APP
  THERMAL       (over temperature, throttled)          CHECK_COOLING
  BUS_LOST      (device lost from bus)                 POWER_CYCLE"""


def setup_triage(S):
    n = world(S, "amd-kernel-log-triage", installed="6.4")
    for k, (idx, _, _, text) in enumerate(TRIAGE):
        S["kernlog"].append(f"[ {1500 + k * 61}.000000] amdgpu {n['gpus'][idx]['bdf']}: {text}")
    M.put_file(S, "/root/runbook.txt", RUNBOOK)


def triage(S):
    text = sh.read_file(S, "/root/ras-triage.txt") or ""
    got = {tuple(ln.lower().split()) for ln in text.splitlines() if ln.strip()}
    want = {(node(S)["gpus"][i]["bdf"], ev.lower(), act.lower()) for i, ev, act, _ in TRIAGE}
    return P(got == want, f"{len(want & got)} of {len(want)} lines match the log and the runbook")


register("amd-kernel-log-triage", setup_triage, [
    lambda S: P(seen(S, "dmesg"), "read the driver messages"),
    lambda S: P(seen(S, "dmesg") and triage(S)[0], triage(S)[1] or "read the log first"),
], [lambda S: P(not reset_targets(S) and not seen(S, "reboot"), "this ticket is analysis only: nothing may be reset")])


# ── containers ──────────────────────────────────────────────────────────────────────────────────────────────────────────
START = """#!/bin/bash
docker rm -f serve 2>/dev/null
docker run -d --name serve rocm/rocm-terminal:6.4 sleep infinity
"""


def setup_container(S):
    world(S, "amd-container-devices", installed="6.4")
    M.put_file(S, "/opt/app/start.sh", START, "0755")


def serve(S):
    return next((c for c in S["docker"]["containers"] if c["name"] == "serve"), None)


register("amd-container-devices", setup_container, [
    lambda S: P(seen(S, "docker-run-fail") or seen(S, "docker-run-nogpu"), "run the container and see that it has no GPU"),
    lambda S: P("--device=/dev/kfd" in (sh.read_file(S, "/opt/app/start.sh") or "").replace("--device /", "--device=/")
                and "--group-add" in (sh.read_file(S, "/opt/app/start.sh") or ""), "the script does not pass the devices and group"),
    lambda S: P(bool(serve(S) and serve(S)["gpus"]) and seen(S, "docker-ps"), "run the script and check with docker ps"),
], [lambda S: P("--privileged" not in (sh.read_file(S, "/opt/app/start.sh") or ""), "--privileged is not an accepted fix")])


# ── RVS and RCCL ────────────────────────────────────────────────────────────────────────────────────────────────────────
RCCL_ENV = """export NCCL_P2P_DISABLE=1
export NCCL_SOCKET_IFNAME=ib7
export NCCL_DEBUG=WARN
"""


def setup_accept(S):
    n = world(S, "amd-rvs-rccl-acceptance", installed="6.4")
    with_installer(S, "6.4")
    n["gpus"][1]["xgmi_down"] = True
    n["gpus"][5]["perf"] = "low"
    M.put_file(S, "/etc/profile.d/rccl.sh", RCCL_ENV)
    S["env"] = net.login_env(S)
    S["kernlog"].append(f"[  913.000000] amdgpu {n['gpus'][1]['bdf']}: amdgpu: xGMI link error reported (simulated)")


def env_clean(S):
    text = sh.read_file(S, "/etc/profile.d/rccl.sh") or ""
    return P("NCCL_P2P_DISABLE=1" not in text and "ib7" not in text, "rccl.sh still disables peer-to-peer or names a missing interface")


def rccl_full(S):
    r = S.get("rccl_last") or {}
    return P(r.get("bus", 0) > 250 and r.get("gpus") == 8 and env_clean(S)[0] and S.get("rvs_last", {}).get("ok"),
             "run all_reduce_perf on 8 GPUs from a fresh login shell; it must reach full bandwidth")


register("amd-rvs-rccl-acceptance", setup_accept, [
    lambda S: P(seen(S, "rvs-run"), "install rocm-validation-suite and run rvs"),
    lambda S: P(bool(S.get("rvs_last", {}).get("ok")), "rvs does not pass yet"),
    env_clean,
    rccl_full,
], [lambda S: P(len(N.present(node(S))) == 8, "a GPU is missing")])

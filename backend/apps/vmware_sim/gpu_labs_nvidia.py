"""NVIDIA lifecycle labs (slugs `nv-*`): driver upgrade, rollback and removal, DKMS, DCGM, MIG and Xid triage.

The texts are in `gpu_vendor_specs`; this module plants each fault in the node model and reads the result back.
"""

from __future__ import annotations

from . import gpu_model as M
from . import gpu_shell as sh
from . import gpu_smi
from . import gpu_stack as stack
from . import gpu_world as W
from .gpu_labs import LABS, P, last_t, lim, no_prod_killed, rebuild, seen, seen_after, svc_active, trainers
from .gpu_vendor_specs import SPECS

DAEMONS = ("nvidia-persistenced", "nvidia-dcgm", "dcgm-exporter")


def register(slug, setup, preds, constraints):
    spec = SPECS[slug]
    LABS.register(slug, title=spec["title"], ticket=spec["ticket"], setup=setup,
                  tasks=[(tid, text, hint, pred) for (tid, text, hint), pred in zip(spec["tasks"], preds, strict=True)],
                  constraints=constraints, limitations=lim(*spec["limitations"]))


def pkg(S, key):
    return S["drv"]["pkgs"].get(key) or ""


def on_branch(S, branch: str):
    return pkg(S, "nvidia-driver").startswith(branch)


def loaded(S, branch: str):
    d = S["drv"]
    return P(bool(d["kmod"]) and d["kmod"] == d["lib"] and d["kmod"].startswith(branch),
             f"the loaded kernel module is {d['kmod'] or 'none'} and the library is {d['lib']}")


def daemons_up(S, extra=()):
    down = [n for n in (*DAEMONS, *extra) if not svc_active(S, n)]
    return P(not down, "not running: " + ", ".join(down))


def keep_toolkit(S):
    return P(pkg(S, "nvidia-container-toolkit"), "the container toolkit was removed")


def keep_fm_enabled(S):
    return P(S["services"]["nvidia-fabricmanager"]["enabled"], "nvidia-fabricmanager was disabled; it must start at boot")


def cordoned(S):
    return bool(stack.node(S).get("unschedulable"))


# ── upgrade ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def up_return(S):
    ref = last_t(S, "apt-install")
    if not (svc_active(S, "nvidia-fabricmanager") and gpu_smi.fabric_ok(S)):
        return False, "the fabric manager is not running"
    ok_, why = daemons_up(S)
    if not ok_:
        return ok_, why
    if not (seen_after(S, "dcgmi-diag", ref) and S["serving"].get("diag_last", {}).get("ok")):
        return False, "run dcgmi diag after the upgrade; it must pass"
    return P(on_branch(S, "550") and not cordoned(S), "the node is still cordoned (or not on 550)")


register("nv-driver-upgrade", lambda S: rebuild(S, "nv-driver-upgrade"), [
    lambda S: P(seen(S, "k8s-drain"), "drain the node first"),
    lambda S: P(on_branch(S, "550") and pkg(S, "nvidia-fabricmanager") == pkg(S, "nvidia-driver"), "driver and fabric manager must both be the same 550 version"),
    lambda S: loaded(S, "550"),
    up_return,
], [no_prod_killed, keep_toolkit, keep_fm_enabled])


# ── rollback ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_rollback(S):
    rebuild(S, "nv-driver-rollback", driver="550.54.15")


def rb_hold(S):
    want = {"nvidia-driver-535-server", "nvidia-fabricmanager-535"}
    return P(on_branch(S, "535") and want <= set(S["drv"].get("holds", [])), "hold both 535 packages")


def rb_validate(S):
    ref = last_t(S, "apt-install")
    ok_, why = daemons_up(S, ("nvidia-fabricmanager",))
    if not ok_:
        return ok_, why
    ok_, why = loaded(S, "535")
    if not ok_:
        return ok_, why
    return P(seen_after(S, "smi", ref) and seen_after(S, "dcgmi-diag", ref) and S["serving"].get("diag_last", {}).get("ok"),
             "run nvidia-smi and a passing dcgmi diag after the rollback")


register("nv-driver-rollback", setup_rollback, [
    lambda S: P(on_branch(S, "535") and pkg(S, "nvidia-fabricmanager") == pkg(S, "nvidia-driver"), "driver and fabric manager must both be 535"),
    lambda S: loaded(S, "535"),
    rb_hold,
    rb_validate,
], [no_prod_killed, keep_toolkit, keep_fm_enabled])


# ── removal ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
GPU_SERVICES = (*DAEMONS, "nvidia-fabricmanager")


def setup_remove(S):
    rebuild(S, "nv-driver-remove")
    S["docker"]["containers"].append({"name": "registry", "id": M.h("cid", "registry")[:12], "image": "registry:2", "running": True,
                                      "restart": "always", "gpus": False})


def rm_services(S):
    bad = [n for n in GPU_SERVICES if S["services"][n]["enabled"] or svc_active(S, n)]
    return P(not bad, "still enabled or running: " + ", ".join(bad))


def rm_purge(S):
    left = [k for k in ("nvidia-driver", "nvidia-fabricmanager", "nvidia-container-toolkit", "datacenter-gpu-manager") if pkg(S, k)]
    return P(not left, "still installed: " + ", ".join(left))


def rm_docker(S):
    cfg, err = stack.docker_cfg(S)
    if err or cfg is None:
        return False, "daemon.json is not valid JSON any more"
    return P("nvidia" not in (cfg.get("runtimes") or {}) and "nvidia" not in S["docker"]["runtimes"] and svc_active(S, "docker"),
             "Docker still has the nvidia runtime, or was not restarted")


def rm_verify(S):
    ref = last_t(S, "reboot")
    gone = "nvidia" not in S["drv"]["modules"] and S["drv"].get("purged")
    return P(gone and ref is not None and (seen_after(S, "lsmod", ref) or seen_after(S, "smi-missing", ref)) and rm_purge(S)[0],
             "reboot after the purge, then check with lsmod")


register("nv-driver-remove", setup_remove, [rm_services, rm_purge, rm_docker, rm_verify], [
    lambda S: P(pkg(S, "docker"), "Docker was removed"),
    lambda S: P((stack.docker_cfg(S)[0] or {}).get("data-root") == "/data/docker", "daemon.json lost its data-root"),
    lambda S: P((stack.docker_cfg(S)[0] or {}).get("log-driver") == "json-file", "daemon.json lost its log settings"),
    lambda S: P(any(c["name"] == "registry" and c["running"] for c in S["docker"]["containers"]), "the registry container is not running"),
])


# ── DKMS ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
NEW_KERNEL = "5.15.0-105-generic"


def setup_dkms(S):
    rebuild(S, "nv-dkms-kernel-update")
    old = S["host"]["kernel"]
    W.stop_all_gpu_daemons(S)
    S["host"]["kernel"] = NEW_KERNEL
    S["drv"].update(dkms={S["drv"]["lib"]: [old]}, headers=[old], kmod=None, modules=[])
    for n in GPU_SERVICES:
        S["services"][n]["active"] = "failed"
    S["kernlog"].append(f"[    4.200000] nvidia: no module built for kernel {NEW_KERNEL}")


register("nv-dkms-kernel-update", setup_dkms, [
    lambda S: P(seen(S, "dkms-status"), "compare dkms status with uname -r"),
    lambda S: P(NEW_KERNEL in S["drv"].get("headers", []), "the headers of the running kernel are not installed"),
    lambda S: loaded(S, "535.129.03") if NEW_KERNEL in S["drv"].get("dkms", {}).get("535.129.03", []) else (False, "no module is built for the running kernel"),
    lambda S: P(daemons_up(S, ("nvidia-fabricmanager",))[0] and seen_after(S, "smi", last_t(S, "dkms-build")), "start the services and check the cards with nvidia-smi"),
], [keep_toolkit, keep_fm_enabled, lambda S: P(S["host"]["kernel"] == NEW_KERNEL and pkg(S, "nvidia-driver") == "535.129.03", "keep the new kernel and driver 535.129.03")])


# ── DCGM diagnostic ─────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_diag(S):
    rebuild(S, "nv-dcgm-diag-level3", sku="h100-80")
    S["nv_ext"] = True
    S["gpus"][2]["pcie"]["w_cur"] = 8
    S["gpus"][6]["pl"] = 450
    S["pcie_retrain"] = True


def dg_pass(S):
    ref = last_t(S, "bmc-power-cycle")
    ok_ = seen_after(S, "dcgmi-diag", ref) and S["serving"].get("diag_last", {}).get("ok")
    return P(ref is not None and ok_ and not cordoned(S), "pass dcgmi diag -r 3 after the repair, then uncordon the node")


register("nv-dcgm-diag-level3", setup_diag, [
    lambda S: P(seen(S, "dcgmi-diag-fail"), "run dcgmi diag -r 3 and read the findings"),
    lambda S: P(seen(S, "k8s-drain"), "drain the node first"),
    lambda S: P(all(g["pcie"]["w_cur"] == g["pcie"]["w_max"] and g["pl"] == M.sku_of(g)["pl_def"] for g in S["gpus"]), "a link is still narrow or a power limit is below default"),
    dg_pass,
], [no_prod_killed, keep_fm_enabled])


# ── DCGM profiling ──────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_prof(S):
    rebuild(S, "nv-dcgm-profiling-metrics")
    S["dcgm_prof_paused"] = True


def prof_verify(S):
    return P(not S.get("dcgm_prof_paused") and seen_after(S, "dcgmi-dmon", last_t(S, "proftester"), contains="load"),
             "read field 1004 with dcgmi dmon after generating the load")


register("nv-dcgm-profiling-metrics", setup_prof, [
    lambda S: P(seen(S, "dcgmi-dmon", contains="paused"), "watch the fields first: they are blank"),
    lambda S: P(not S.get("dcgm_prof_paused"), "profiling is still paused"),
    lambda S: P(S.get("proftester", {}).get("field") == 1004, "generate load for field 1004"),
    prof_verify,
], [lambda S: daemons_up(S), no_prod_killed])


# ── MIG on H200 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_mig(S):
    rebuild(S, "nv-mig-h200-reslice", sku="h200-141")
    g = S["gpus"][0]
    g["mig_mode"] = "Enabled"
    gpu_smi.mig_cmd(S, ["-i", "0", "-cgi", "9,9", "-C"])
    trainers(S, list(range(1, 8)), mem=90000)


def mig_new(S):
    gis = S["gpus"][0]["gis"]
    return P(len(gis) == 7 and all(x["profile"] == 19 and x["cis"] for x in gis), "GPU 0 needs seven 1g.18gb instances, each with a compute instance")


register("nv-mig-h200-reslice", setup_mig, [
    lambda S: P(seen(S, "mig-lgi"), "list the instances of GPU 0 first"),
    lambda S: P(seen(S, "mig-destroy", "0") and not any(x["profile"] == 9 for x in S["gpus"][0]["gis"]), "the 3g.71gb instances are still there"),
    mig_new,
    lambda S: P(mig_new(S)[0] and seen_after(S, "smi-L", last_t(S, "mig-create")), "list the devices with nvidia-smi -L"),
], [no_prod_killed,
    lambda S: P(all(g["mig_mode"] == "Disabled" and not g["gis"] for g in S["gpus"][1:]), "another GPU was repartitioned"),
    lambda S: P(sum(1 for p in S["procs"] if p.get("prod")) == 7, "the training job on GPUs 1-7 changed")])


# ── Xid triage ──────────────────────────────────────────────────────────────────────────────────────────────────────────
EVENTS = ((1, 43, "GPU stopped processing"), (3, 74, "NVLink: fatal error on link 2"),
          (5, 94, "Contained: DRAM uncorrectable ECC error"), (6, 48, "Double Bit ECC Error at address 0x2c41000"))
RUNBOOK = """Triage file: /root/xid-triage.txt, one line per event:  <pci domain:bus> <xid> <action>
Example: 0000:07 13 RESTART_APP
Actions (NVIDIA Xid catalog, immediate action):
  13 RESTART_APP
  43 IGNORE
  48 WORKFLOW_XID_48   (drain the GPU, reset it, check remapping)
  74 WORKFLOW_NVLINK_ERR
  94 RESTART_APP
Only Xid 48 needs a GPU reset tonight."""


def pci_of(g):
    return "0000:" + g["bus"].split(":")[1].lower()


def setup_xid(S):
    rebuild(S, "nv-xid-log-triage", nvswitch=False)  # no fabric manager holding every GPU, so one can be reset alone
    for idx, code, text in EVENTS:
        S["kernlog"].append(f"[{9000 + idx * 37}.000000] NVRM: Xid (PCI:{pci_of(S['gpus'][idx])}): {code}, {text}")
    S["gpus"][6]["retired"]["pending"] = True
    M.put_file(S, "/root/runbook.txt", RUNBOOK)
    trainers(S, [0])


def xid_triage(S):
    text = sh.read_file(S, "/root/xid-triage.txt") or ""
    got = {tuple(ln.lower().split()) for ln in text.splitlines() if ln.strip()}
    want = {(pci_of(S["gpus"][i]), str(c), M.XID_CATALOG[c][1].lower()) for i, c, _ in EVENTS}
    return P(got == want, f"{len(want & got)} of {len(want)} lines match the log and the runbook")


register("nv-xid-log-triage", setup_xid, [
    lambda S: P(seen(S, "bug-report"), "capture a bug report first"),
    xid_triage,
    lambda S: P(not S["gpus"][6]["retired"]["pending"], "GPU 6 still has a pending remap"),
    lambda S: P(daemons_up(S)[0] and not S["gpus"][6]["retired"]["pending"], "restart persistence and DCGM after the reset"),
], [no_prod_killed,
    lambda S: P(any(p.get("prod") for p in M.gpu_procs(S, 0)), "the training job on GPU 0 is gone")])

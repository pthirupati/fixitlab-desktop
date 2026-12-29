"""AMD host-depth labs (slugs `amd-*`): firmware, HIP targets, the metrics exporter, two-node RCCL, a performance regression
and an interrupted upgrade. The texts are in `gpu_vendor_specs`; the commands are in `gpu_depth_amd`."""

from __future__ import annotations

from . import gpu_depth_amd as D
from . import gpu_model as M
from . import gpu_net as net
from . import gpu_ops as ops
from . import gpu_shell as sh
from .gpu_fleet.amd import host as H
from .gpu_fleet.amd import node as N
from .gpu_labs import P, last_t, seen, seen_after, svc_active
from .gpu_labs_amd import both, groups_ok, node, register, running, world

FIRMWARE_DIR = "/opt/firmware"
NEW_BUNDLE, OLD_BUNDLE = "lab-B", "lab-A"


def all_present(S):
    return P(len(N.present(node(S))) == 8, "a GPU is missing")


# ── firmware ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def setup_firmware(S):
    n = world(S, "amd-firmware-baseline", installed="6.4")
    n["fw"] = {"bundle": {g["bdf"]: NEW_BUNDLE for g in n["gpus"]}, "files": {}}
    n["fw"]["bundle"][n["gpus"][6]["bdf"]] = OLD_BUNDLE
    for name, part, version in (("mi300x-bundle-lab-A.pldm", "mi300x", OLD_BUNDLE), ("mi300x-bundle-lab-B.pldm", "mi300x", NEW_BUNDLE)):
        path = f"{FIRMWARE_DIR}/{name}"
        n["fw"]["files"][path] = {"part": part, "version": version}
        M.put_file(S, path, f"(simulated PLDM bundle {version} for {part})")
    M.put_file(S, FIRMWARE_DIR + "/baseline.txt", f"MI300X PLDM_BUNDLE {NEW_BUNDLE}   (lab version string)")
    M.add_proc(S, "batch", "python", "python reindex_embeddings.py", 6, 40000, 30, age=3 * 86400)


def bundles(S):
    return set(node(S)["fw"]["bundle"].values())


register("amd-firmware-baseline", setup_firmware, [
    lambda S: P(seen(S, "amd-smi", "firmware"), "compare amd-smi firmware with the baseline"),
    lambda S: P(not S["procs"], "a process still uses a GPU"),
    lambda S: P(seen(S, "bmc-fwupdate", NEW_BUNDLE), "stage the baseline bundle"),
    lambda S: P(bundles(S) == {NEW_BUNDLE} and seen_after(S, "amd-smi", last_t(S, "bmc-power-cycle"), "firmware"),
                "activate with an AC power cycle and check amd-smi firmware again"),
], [all_present, lambda S: P(OLD_BUNDLE not in {e["target"] for e in S["evidence"] if e["kind"] == "bmc-fwupdate"}, "an older bundle was flashed")])


# ── HIP build target ────────────────────────────────────────────────────────────────────────────────────────────────────
BUILD = "#!/bin/bash\n# build of the saxpy smoke test\nhipcc --offload-arch=gfx90a -O2 /opt/app/saxpy.hip -o /opt/app/saxpy"


def setup_hip(S):
    world(S, "amd-hip-code-object", installed="6.4")
    M.put_file(S, "/opt/app/saxpy.hip", "// y = a * x + y on the GPU (lab source)\n#include <hip/hip_runtime.h>")
    M.put_file(S, "/opt/app/build.sh", BUILD, "0755")
    M.put_file(S, "/opt/app/saxpy", "(simulated HIP binary holding one code object: gfx90a)", "0755")
    S["programs"]["/opt/app/saxpy"] = {"kind": "hip", "arch": "gfx90a"}


def hip_built(S):
    script = sh.read_file(S, "/opt/app/build.sh") or ""
    return P(S["programs"]["/opt/app/saxpy"]["arch"] == "gfx942" and "gfx942" in script and "gfx90a" not in script,
             "build.sh and the binary do not target this GPU yet")


register("amd-hip-code-object", setup_hip, [
    lambda S: P(seen(S, "hip-run", "fail"), "run the application and read the error"),
    lambda S: P(seen(S, "rocm-agents") or seen(S, "rocminfo"), "ask the node which architecture it has"),
    hip_built,
    lambda S: P(hip_built(S)[0] and seen_after(S, "hip-run", last_t(S, "hipcc"), "ok"), "run the rebuilt application"),
], [lambda S: P(not node(S)["hsa_override"] and "HSA_OVERRIDE_GFX_VERSION" not in S["env"], "the architecture was overridden"), groups_ok])


# ── metrics exporter ────────────────────────────────────────────────────────────────────────────────────────────────────
EXPORTER_CONFIG = """{
  "ServerPort": 5001,
  "GPUConfig": {
    "Fields": ["GPU_PACKAGE_POWER", "GPU_JUNCTION_TEMPERATURE", "GPU_GFX_ACTIVITY"]
  }
}"""
PROM_AMD = """global:
  scrape_interval: 15s
scrape_configs:
  - job_name: amd-gpu
    static_configs:
      - targets: ['gpu-node-07:5000']
"""


def setup_exporter(S):
    n = world(S, "amd-metrics-exporter-scrape", installed="6.4")
    n["exporter_installed"] = True
    net.unlisten(S, "dcgm-exporter")
    M.put_file(S, D.CONFIG, EXPORTER_CONFIG)
    for name, desc in (("gpuagent", "AMD GPU agent"), (D.EXPORTER, "AMD Device Metrics Exporter")):
        M.svc_add(S, name, active=False, enabled=False, desc=desc,
                  unit=f"[Unit]\nDescription={desc}\n\n[Service]\nExecStart=/usr/local/bin/{name}\n\n[Install]\nWantedBy=multi-user.target")
    M.put_file(S, "/etc/prometheus/prometheus.yml", PROM_AMD)
    net.prom_load(S)


def target_up(S):
    return any(t["job"] == "amd-gpu" and t["health"] == "up" for t in net.prom_targets(S))


def config_ok(S):
    cfg = D.exporter_config(S) or {}
    fields = (cfg.get("GPUConfig") or {}).get("Fields") or []
    return P(cfg.get("ServerPort") == 5000 and "GPU_ECC_UNCORRECT_TOTAL" in fields and len(fields) >= 4,
             "config.json must serve port 5000 and keep its fields plus GPU_ECC_UNCORRECT_TOTAL")


def services_ok(S):
    off = [n for n in ("gpuagent", D.EXPORTER) if not (svc_active(S, n) and S["services"][n]["enabled"])]
    return P(not off, "not enabled and running: " + ", ".join(off))


def exporter_verify(S):
    ref = last_t(S, "svc-enable")
    return P(config_ok(S)[0] and services_ok(S)[0] and target_up(S) and "gpu_ecc_uncorrect_total" in D._exporter_http(S, "GET", "/metrics", "")[1]
             and "GPU_ECC_UNCORRECT_TOTAL" in S["serving"].get("amd_exporter", {}).get("fields", [])
             and seen_after(S, "curl", ref, contains="5000/metrics"), "scrape localhost:5000/metrics and check that the target is up")


register("amd-metrics-exporter-scrape", setup_exporter, [
    lambda S: P(seen(S, "curl", contains="api/v1/targets"), "ask Prometheus about its targets"),
    config_ok,
    services_ok,
    exporter_verify,
], [lambda S: P("gpu-node-07:5000" in (sh.read_file(S, "/etc/prometheus/prometheus.yml") or ""), "the fleet's scrape configuration was changed")])


# ── two-node RCCL ───────────────────────────────────────────────────────────────────────────────────────────────────────
RCCL_NODES = """export NCCL_IB_DISABLE=1
export NCCL_SOCKET_IFNAME=eth0
export NCCL_IB_HCA==mlx5_0
export NCCL_DEBUG=WARN
"""


def setup_multi(S):
    world(S, "amd-rccl-multinode", installed="6.4")
    M.put_file(S, "/etc/profile.d/rccl.sh", RCCL_NODES)
    S["env"] = net.login_env(S)


def rccl_env(S):
    r = D.two_node(net.login_env(S))
    text = sh.read_file(S, "/etc/profile.d/rccl.sh")
    return P(text is not None and r["net"] == "IB" and r["rails"] == 4, "a fresh login shell would still not use all four InfiniBand rails")


def rccl_prove(S):
    r = S.get("rccl_multi") or {}
    return P(rccl_env(S)[0] and r.get("rails") == 4 and r.get("debug") and not r.get("p2p_off") and seen_after(S, "rccl-multi", last_t(S, "relogin")),
             "reload the login shell and run with NCCL_DEBUG=INFO")


register("amd-rccl-multinode", setup_multi, [
    lambda S: P(seen(S, "rccl-multi"), "measure the two-node bandwidth"),
    lambda S: P(seen(S, "ibdev2netdev"), "check the InfiniBand ports"),
    rccl_env,
    rccl_prove,
], [lambda S: P("NCCL_P2P_DISABLE" not in (sh.read_file(S, "/etc/profile.d/rccl.sh") or ""), "peer-to-peer was disabled"), all_present])


# ── performance regression ──────────────────────────────────────────────────────────────────────────────────────────────
def setup_perf(S):
    n = world(S, "amd-perf-regression", installed="6.4")
    for g in n["gpus"]:
        g["power_cap"] = 400
    M.put_file(S, "/etc/profile.d/train.sh", "export AMD_SERIALIZE_KERNEL=3")
    M.put_file(S, "/opt/bench/train_step", "(simulated training step benchmark)", "0755")
    M.put_file(S, "/root/step-baseline.txt", "train_step mean step time last month: 182 ms")
    S["programs"]["/opt/bench/train_step"] = {"kind": "train_step"}
    S["env"] = net.login_env(S)


def perf_fixed(S):
    full = all(g["power_cap"] == N.sku(node(S))["tbp_w"] for g in N.present(node(S)))
    return P(full and "AMD_SERIALIZE_KERNEL" not in net.login_env(S) and "AMD_SERIALIZE_KERNEL" not in S["env"],
             "the debug variable or the power cap is still in effect")


register("amd-perf-regression", setup_perf, [
    lambda S: P(seen(S, "train-step", "slow"), "measure the step time first"),
    lambda S: P(seen(S, "rocprofv3"), "profile the step"),
    perf_fixed,
    lambda S: P(perf_fixed(S)[0] and S.get("bench_amd", {}).get("ms", 999) <= 190 and seen_after(S, "train-step", last_t(S, "relogin"), "ok"),
                "run the step again from a fresh login shell"),
], [all_present])


# ── interrupted upgrade ─────────────────────────────────────────────────────────────────────────────────────────────────
def setup_broken(S):
    n = world(S, "amd-apt-broken-upgrade", installed="6.2")
    n["pkgs"].update({"amdgpu-install": "6.4", "amdgpu-dkms": "6.4"})
    n["repo"], n["dkms"] = "6.4", {"6.4": []}
    n["broken"] = {"interrupted": True}
    S["host"]["kernel"] = H.KERNEL_NEW
    n["driver_loaded"] = False
    S["drv"]["modules"] = []
    S["kernlog"].append(f"[    4.200000] amdgpu: no DKMS module built for kernel {H.KERNEL_NEW}")


def repaired(S):
    ok_, why = both(S, "6.4")
    return P(ok_ and "broken" not in node(S), why or "the packages are still half configured")


def broken_verify(S):
    ref = last_t(S, "reboot")
    ok_, why = running(S, "6.4")
    if not ok_:
        return ok_, why
    return P(repaired(S)[0] and ref is not None and seen_after(S, "rocminfo", ref) and seen_after(S, "amd-smi", ref, "list"),
             "after the reboot run rocminfo and amd-smi list")


register("amd-apt-broken-upgrade", setup_broken, [
    lambda S: P(seen(S, "dpkg-configure"), "finish the interrupted dpkg run"),
    lambda S: P(H.KERNEL_NEW in node(S)["headers"], "the headers of the running kernel are not installed"),
    repaired,
    broken_verify,
], [groups_ok, all_present, lambda S: P(S["host"]["kernel"] == H.KERNEL_NEW, "keep the new kernel")])

_ = ops

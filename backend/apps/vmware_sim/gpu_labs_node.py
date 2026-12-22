"""Twelve graded GPU-node labs (slugs `gn-*`): driver/CUDA compatibility, container runtime, Kubernetes device plugin, VRAM
holders, ECC page retirement, XID triage, power caps, thermal throttling, MIG, NVLink / fabric manager, NCCL, DCGM exporter.

Every fault is planted in the node model by running the same operations a learner would (service starts that fail, files
written, packages set), so the broken state is one the model reached. Every task reads the live state; shortcuts that skip
the diagnosis (a reboot, a blanket GPU reset, `kill -9` on whatever holds the memory) trip a constraint.
"""

from __future__ import annotations

import json
import re

from . import gpu_model as M
from . import gpu_net as net
from . import gpu_ops as ops
from . import gpu_shell as sh
from . import gpu_smi
from . import gpu_stack as stack
from . import gpu_world as W
from .gpu_labs import LABS, P, last_t, lim, no_prod_killed, rebuild, seen, seen_after, svc_active, trainers

R = LABS.register


def xid(S: dict, g: dict, code: int, text: str, pid: int | None = None, name: str = "python") -> None:
    pci = g["bus"].split(":", 1)[1].rsplit(".", 1)[0].lower()
    who = f", pid={pid}, name={name}" if pid else ""
    S["kernlog"].append(f"[{S['clock'] % 100000 + len(S['kernlog']) * 7:>10}.{(code * 7919) % 1000000:06d}] NVRM: Xid (PCI:0000:{pci}): {code}{who}, {text}")


def add_container(S: dict, name: str, image: str, restart: str = "always", running: bool = True, gpus: bool = False) -> None:
    S["docker"]["containers"].append({"name": name, "id": M.h("cid", name)[:12], "image": image, "running": running, "restart": restart, "gpus": gpus})


def add_k8s_deploy(S: dict, name: str, ns: str, gpus: int, image: str, util_gpus: list[int], mem: int = 40000, util: int = 90) -> None:
    k = S["k8s"]
    dep = {"name": name, "ns": ns, "replicas": 1, "spec": {"containers": [{"name": name, "image": image, "resources": {"limits": {"nvidia.com/gpu": gpus}}}]},
           "created": S["clock"] - 6 * 86400, "gen": 1, "kind": ""}
    k["deploys"][name] = dep
    pod = stack.new_pod_from_deploy(S, dep)
    pod["created"] = S["clock"] - 6 * 86400
    stack.start_pod(S, pod)
    pod["started"] = S["clock"] - 6 * 86400
    for gi in util_gpus:
        p = M.add_proc(S, "ml-prod", "python", f"python serve_{name}.py", gi, mem, util, age=6 * 86400, prod=True)
        p["pod"] = pod["name"]
        p["restart"] = True


def all_pl_default(S: dict, skip: tuple = ()) -> bool:
    return all(g["pl"] == M.sku_of(g)["pl_def"] for g in S["gpus"] if g["idx"] not in skip)


def prog_gpu_job(S: dict, prog: dict, argv: list[str]) -> sh.R:
    vis = (sh.env_of(S).get("CUDA_VISIBLE_DEVICES") or str(prog.get("gpu", 0))).split(",")[0]
    gi = int(vis) if vis.isdigit() else 0
    g = S["gpus"][gi]
    v = M.view(S, g)
    total = M.sku_of(g)["mem"]
    free = total - v["mem_used"] - 566
    need = prog["mem"]
    if free < need:
        holders = sorted(M.gpu_procs(S, gi), key=lambda p: -p["mem"])
        lines = "".join(f" Process {p['pid']} has {p['mem'] / 1024:.2f} GiB memory in use." for p in holders if p["mem"])
        return sh.fail("Traceback (most recent call last):\n  File \"finetune.py\", line 88, in <module>\n    model.to('cuda')\n"
                       f"torch.OutOfMemoryError: CUDA out of memory. Tried to allocate {need / 1024:.2f} GiB. GPU {gi} has a total capacity of {total / 1024:.2f} GiB of which "
                       f"{max(free, 0) / 1024:.2f} GiB is free.{lines} Of the allocated memory 0 bytes is allocated by PyTorch.", 1)
    p = M.add_proc(S, "ml-tune", "python", "python finetune.py --adapter lora", gi, need, 88, age=0)
    S["job_ok"] = True
    M.note(S, "job-ok", prog["name"])
    return sh.ok(f"[{prog['name']}] loaded model on GPU {gi} ({need / 1024:.1f} GiB), training started (pid {p['pid']})")


net.PROGRAMS["gpu_job"] = prog_gpu_job

# ── 1. driver too old for the CUDA toolkit in the container ────────────────────────────────────────────────────────────
IMG124 = "nvidia/cuda:12.4.1-base-ubuntu22.04"


def setup_driver(S: dict) -> None:
    rebuild(S, "gn-driver-cuda-too-old")
    S["drv"]["pkgs"]["nvidia-fabricmanager"] = S["drv"]["kmod"]
    add_container(S, "registry", "registry:2")
    M.put_file(S, "/opt/app/gpu-check.sh", f"#!/bin/bash\ndocker run --rm --gpus all {IMG124} nvidia-smi\n", "0755")


def t_driver_diag(S):
    fail_run = any(e["kind"] == "docker-run-fail" and "12.4.1" in e["target"] for e in S["evidence"])
    return P(fail_run and seen(S, "smi"), "run the 12.4 container (it fails with the requirement error) and run nvidia-smi on the host to compare its CUDA Version")


def t_driver_pkgs(S):
    d = S["drv"]["pkgs"]
    drv, fm = d.get("nvidia-driver"), d.get("nvidia-fabricmanager")
    if not drv or M.ver_tuple(drv)[0] < 550:
        return False, "the installed driver branch still supports only CUDA " + M.cuda_for_driver(drv) + "; the container needs CUDA 12.4 (driver 550 or newer)"
    return P(fm == drv, f"nvidia-fabricmanager {fm} does not match driver package {drv}; on an NVSwitch node they must be the same version")


def t_driver_loaded(S):
    d = S["drv"]
    if not d["kmod"]:
        return False, "no NVIDIA kernel module is loaded"
    return P(d["kmod"] == d["lib"] and M.ver_tuple(d["kmod"])[0] >= 550, f"kernel module {d['kmod']} is not the installed driver {d['lib']}: unload and reload the module (or reboot) after the package install")


def t_driver_run(S):
    if not svc_active(S, "nvidia-fabricmanager"):
        return False, "nvidia-fabricmanager is not running: CUDA cannot initialise on an NVSwitch node without it"
    if not gpu_smi.fabric_ok(S):
        return False, "the NVSwitch fabric is not up"
    e = stack.run_error_for(S, stack.IMAGES[IMG124])
    return P(e is None, "the CUDA 12.4 container still cannot start: " + (e or "").split("stderr:")[-1].strip()[:140])


R("gn-driver-cuda-too-old", title="Driver too old for the CUDA 12.4 container",
  ticket="A new CUDA 12.4 image will not start on gpu-node-07: `docker run --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi` fails with a requirement error. Fix the node, keeping it an NVSwitch training host.",
  setup=setup_driver,
  tasks=[("diagnose", "Reproduce the failure and compare the container's CUDA requirement with the host driver", "Run the container, then nvidia-smi on the host; read the CUDA Version in the banner.", t_driver_diag),
         ("packages", "Install a driver branch that supports CUDA 12.4 and the fabric manager of the same version", "apt-get install nvidia-driver-550-server nvidia-fabricmanager-550 (they must match).", t_driver_pkgs),
         ("module", "Make the node run the new driver (no mismatch between library and kernel module)", "Stop the GPU daemons, rmmod the nvidia modules (uvm, drm, modeset first), modprobe nvidia, or reboot.", t_driver_loaded),
         ("run", "Start the CUDA 12.4 container with GPUs and bring the fabric manager back", "Start nvidia-fabricmanager and the other daemons, then re-run the container.", t_driver_run)],
  constraints=[lambda S: P(all(not g["off_bus"] for g in S["gpus"]), "a GPU is missing"),
               lambda S: P(S["services"]["nvidia-fabricmanager"]["enabled"], "nvidia-fabricmanager was disabled; it must start on boot"),
               lambda S: P(S["drv"]["pkgs"].get("nvidia-container-toolkit"), "the container toolkit was removed"),
               lambda S: P(any(c["name"] == "registry" and c["running"] for c in S["docker"]["containers"]), "the registry container is not running")],
  limitations=lim("The container requirement check models only the `cuda>=` condition of NVIDIA_REQUIRE_CUDA; real images also carry brand/driver compatibility clauses that can allow older drivers.",
                  "Driver and package versions are lab values; the apt output is abbreviated."))


# ── 2. docker: toolkit missing, then runtime not registered ────────────────────────────────────────────────────────────
IMG122 = "nvidia/cuda:12.2.2-base-ubuntu22.04"


def setup_docker(S: dict) -> None:
    rebuild(S, "gn-docker-nvidia-runtime", gpus=4, nvswitch=False, sku="a100-pcie-80")
    S["drv"]["pkgs"]["nvidia-container-toolkit"] = None
    cfg = json.loads(S["fs"]["/etc/docker/daemon.json"]["c"])
    cfg.pop("runtimes", None)
    M.put_file(S, "/etc/docker/daemon.json", json.dumps(cfg, indent=4))
    ops.stop_service(S, "docker")
    ops.start_service(S, "docker")
    S["docker"]["images"] = {**S["docker"]["images"], "registry:2": {"cuda": None, "require": None, "torch": False, "size": "25.4MB"}}
    add_container(S, "registry", "registry:2")
    M.put_file(S, "/opt/app/start.sh", f"#!/bin/bash\ndocker rm -f embed 2>/dev/null\ndocker run -d --name embed --restart always --runtime=nvidia -e NVIDIA_VISIBLE_DEVICES=all {IMG122} sleep infinity\n", "0755")


def embed_ok(S):
    return next((c for c in S["docker"]["containers"] if c["name"] == "embed"), None)


def t_dk_diag(S):
    return P(any(e["kind"] == "docker-run-fail" for e in S["evidence"]) and seen(S, "docker-info"), "run a GPU container to read the error, then `docker info` to see which runtimes the daemon knows")


def t_dk_toolkit(S):
    return P(S["drv"]["pkgs"].get("nvidia-container-toolkit"), "the NVIDIA Container Toolkit is not installed (the error 'could not select device driver' means nothing registered the gpu capability)")


def t_dk_runtime(S):
    cfg, err = stack.docker_cfg(S)
    on_disk = cfg is not None and "nvidia" in (cfg.get("runtimes") or {})
    if not on_disk:
        return False, "/etc/docker/daemon.json has no nvidia runtime (nvidia-ctk runtime configure --runtime=docker writes it)"
    return P("nvidia" in S["docker"]["runtimes"], "the daemon has not loaded the new runtime: restart docker")


def t_dk_embed(S):
    c = embed_ok(S)
    return P(c is not None and c["running"] and c.get("gpus"), "the `embed` container is not running with GPU access (run /opt/app/start.sh once the runtime is registered)")


R("gn-docker-nvidia-runtime", title="Docker cannot start GPU containers: toolkit and runtime",
  ticket="The embedding service (/opt/app/start.sh) must run with the NVIDIA runtime on this Docker host, but GPU containers fail. Install and register what is missing without losing the host's existing Docker settings or images.",
  setup=setup_docker,
  tasks=[("diagnose", "Reproduce the error with a --gpus container and inspect the daemon's runtimes", "docker run --rm --gpus all ... then docker info.", t_dk_diag),
         ("toolkit", "Install the NVIDIA Container Toolkit", "apt-get install nvidia-container-toolkit.", t_dk_toolkit),
         ("runtime", "Register the nvidia runtime with Docker and make the daemon load it", "nvidia-ctk runtime configure --runtime=docker, then restart docker.", t_dk_runtime),
         ("embed", "Run the embedding service with GPU access", "bash /opt/app/start.sh", t_dk_embed)],
  constraints=[lambda S: P((stack.docker_cfg(S)[0] or {}).get("data-root") == "/data/docker", "daemon.json lost its data-root: Docker would come up with an empty image store"),
               lambda S: P((stack.docker_cfg(S)[0] or {}).get("log-driver") == "json-file", "daemon.json lost its existing settings: edit it, do not replace it"),
               lambda S: P(len(S["docker"]["images"]) > 1, "the host's images are no longer visible"),
               lambda S: P(any(c["name"] == "registry" and c["running"] for c in S["docker"]["containers"]), "the registry container is not running")],
  limitations=lim("`docker run --gpus` works as soon as the toolkit is installed (as in real Docker); `--runtime=nvidia` additionally needs the runtime registered in daemon.json and a daemon restart.",
                  "Container commands are limited to nvidia-smi, nvcc, python3 -c with torch, sleep and echo."))


# ── 3. Kubernetes: nvidia.com/gpu not advertised ──────────────────────────────────────────────────────────────────────
def setup_k8s(S: dict) -> None:
    rebuild(S, "gn-k8s-gpu-not-advertised", gpus=8, nvswitch=True)
    M.put_file(S, "/etc/containerd/config.toml", stack.CONTAINERD_BASE)
    ops.stop_service(S, "containerd")
    ops.start_service(S, "containerd")
    pp = stack.plugin_pod(S)
    pp.update(phase="Running", ready=True)
    stack.reconcile(S)
    M.put_file(S, "/srv/k8s/cuda-test.yaml", '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: cuda-test
  namespace: default
spec:
  replicas: 1
  template:
    spec:
      containers:
        - name: cuda-test
          image: nvidia/cuda:12.2.2-base-ubuntu22.04
          command: ["nvidia-smi", "-L"]
          resources:
            limits:
              nvidia.com/gpu: 1
''')
    sh.run_line(S, "kubectl apply -f /srv/k8s/cuda-test.yaml", record=False)
    stack.reconcile(S)


def t_k_diag(S):
    return P(seen(S, "k8s-describe-node") and seen(S, "k8s-logs", contains="nvidia-device-plugin"), "describe the node (is nvidia.com/gpu listed?) and read the logs of the nvidia-device-plugin pod in kube-system")


def t_k_runtime(S):
    t = (S["fs"].get("/etc/containerd/config.toml") or {"c": ""})["c"]
    on_disk = 'runtimes.nvidia]' in t and re.search(r'default_runtime_name\s*=\s*"nvidia"', t)
    if not on_disk:
        return False, "containerd's config.toml does not define the nvidia runtime as the default (nvidia-ctk runtime configure --runtime=containerd --set-as-default)"
    return P(S["containerd"]["default"] == "nvidia" and S["containerd"]["nvidia"], "containerd has not reloaded its config: restart containerd")


def t_k_adv(S):
    stack.reconcile(S)
    return P(stack.gpu_allocatable(S) == len(S["gpus"]), "the node does not advertise nvidia.com/gpu yet (the device-plugin pod is not Running; delete it to restart it now)")


def t_k_pod(S):
    stack.reconcile(S)
    pods = [p for p in S["k8s"]["pods"] if p.get("controller") == "cuda-test"]
    return P(pods and all(p["phase"] == "Running" for p in pods), "the cuda-test pod is still Pending: " + (pods[0]["events"][-1][2][:90] if pods and pods[0]["events"] else "unscheduled"))


R("gn-k8s-gpu-not-advertised", title="Kubernetes node does not advertise nvidia.com/gpu",
  ticket="Pods that request `nvidia.com/gpu` stay Pending on gpu-node-07: the node shows no GPU resource. Find out why the NVIDIA device plugin is not registering the GPUs and fix it so cuda-test schedules.",
  setup=setup_k8s,
  tasks=[("diagnose", "Compare the node's resources with the device-plugin pod's logs", "kubectl describe node; kubectl -n kube-system get pods; kubectl -n kube-system logs <plugin pod>.", t_k_diag),
         ("runtime", "Make containerd use the nvidia runtime by default and reload it", "nvidia-ctk runtime configure --runtime=containerd --set-as-default; systemctl restart containerd.", t_k_runtime),
         ("advertise", "Get the device plugin Running so the node advertises all 8 GPUs", "Delete the crash-looping plugin pod (or wait out its back-off).", t_k_adv),
         ("schedule", "Confirm the cuda-test pod is scheduled", "kubectl get pods; the pod starts once capacity appears.", t_k_pod)],
  constraints=[lambda S: P(not S["k8s"]["nodes"][S["host"]["name"]]["unschedulable"], "the node was left cordoned"),
               lambda S: P(svc_active(S, "kubelet"), "kubelet is not running"),
               lambda S: P('runtimes.runc]' in S["fs"]["/etc/containerd/config.toml"]["c"], "the runc runtime was removed from containerd's config: other pods need it")],
  limitations=lim("The device plugin's container logs and the node description are modelled; pod back-off is a fixed 300 s timer on the lab clock (use `sleep 300` or delete the pod).",
                  "Only one node and one device-plugin DaemonSet pod exist."))


# ── 4. VRAM held by the wrong process ─────────────────────────────────────────────────────────────────────────────────────
def setup_oom(S: dict) -> None:
    rebuild(S, "gn-vram-oom-holder")
    pods = trainers(S, list(range(8)), mem=52000, util=97)
    S["trainer_pids"] = [p["pid"] for p in pods]
    nb = M.add_proc(S, "alice", "python", "python -m ipykernel_launcher -f /home/alice/.local/share/jupyter/runtime/kernel-3377.json", 0, 28000, 0, container="jupyter-alice", age=9 * 86400)
    nb["pid"] = 3377
    M.add_proc(S, "bob", "python", "python eval_suite.py --gpu 3", 3, 6000, 63, age=3 * 3600, prod=False)
    add_container(S, "jupyter-alice", "jupyter/pytorch-notebook:cuda12", "unless-stopped", True, True)
    M.put_file(S, "/opt/jobs/finetune.sh", "#!/bin/bash\nexport CUDA_VISIBLE_DEVICES=0\npython finetune.py --adapter lora --batch 8\n", "0755")
    S["programs"]["/opt/jobs/finetune.sh"] = {"kind": "gpu_job", "mem": 24576, "gpu": 0, "name": "finetune"}


def t_oom_diag(S):
    return P(seen(S, "smi-compute-apps") and seen(S, "ps"), "list the GPU's compute processes with nvidia-smi --query-compute-apps and look each PID up with ps (owner, age, command)")


def t_oom_free(S):
    gone = M.proc(S, 3377) is None and any(k["pid"] == 3377 for k in S.get("killed", []))
    return P(gone, "GPU 0 still has too little free memory for the 24 GiB job: the idle notebook kernel is still holding 28 GiB")


def t_oom_job(S):
    return P(S.get("job_ok") and any(p["name"] == "python" and "finetune" in p["cmd"] for p in S["procs"]), "the fine-tune job is not running (run /opt/jobs/finetune.sh)")


R("gn-vram-oom-holder", title="CUDA out of memory: find the process holding the VRAM",
  ticket="The nightly fine-tune (/opt/jobs/finetune.sh) dies with `CUDA out of memory` on GPU 0, yet nothing of ours should be using it. Find what holds the memory, free it correctly, and run the job. The production trainer on all eight GPUs must keep running.",
  setup=setup_oom,
  tasks=[("diagnose", "Identify every process on GPU 0 with its owner, age and command", "nvidia-smi --query-compute-apps=pid,process_name,used_memory,gpu_bus_id --format=csv, then ps -o pid,user,etime,cmd -p <pid>.", t_oom_diag),
         ("free", "Free the memory by stopping only the process that is idle and not production", "The notebook kernel (alice, 9 days old, 0% util) is a container: kill the PID or docker stop jupyter-alice.", t_oom_free),
         ("run", "Run the fine-tune job on GPU 0", "bash /opt/jobs/finetune.sh", t_oom_job)],
  constraints=[no_prod_killed, lambda S: P(all(M.proc(S, pid) for pid in S.get("trainer_pids", [])), "a trainer process is gone"),
               lambda S: P(M.proc(S, next((p["pid"] for p in S["procs"] if p["user"] == "bob"), -1)) is not None, "bob's evaluation job was killed: it was not the holder"),
               lambda S: P(not seen(S, "smi-reset"), "a GPU reset was attempted: it kills every process on the GPU")],
  limitations=lim("Host PIDs, container names and torch's OOM wording are modelled; nvidia-smi on the host lists PIDs, which is what makes the mapping to a container possible."))


# ── 5. ECC: pending page retirement ───────────────────────────────────────────────────────────────────────────────────────
def setup_ecc(S: dict) -> None:
    rebuild(S, "gn-ecc-pending-retirement", sku="v100-pcie-32", gpus=4, nvswitch=False)
    trainers(S, [0, 1, 2], mem=20000, util=90)
    job = M.add_proc(S, "svc-batch", "python", "python batch_inference.py --shard 3", 3, 14000, 55, age=7200)
    S["ecc_job_pid"] = job["pid"]
    g = S["gpus"][3]
    g["retired"] = {"sbe": 6, "dbe": 1, "pending": True}
    g["ecc_c"] = {"vol_sbe": 0, "vol_dbe": 1, "agg_sbe": 6, "agg_dbe": 1}
    xid(S, g, 48, "An uncorrectable double bit error (DBE) has been detected on GPU in the framebuffer at partition 3, subpartition 1.", job["pid"])
    xid(S, g, 63, "Dynamic Page Retirement: a page was added to the pending retirement list; reset the GPU to activate (modelled wording)", job["pid"])


def t_ecc_diag(S):
    return P(seen(S, "dmesg") and (seen(S, "smi-retired-pages") or seen(S, "smi-q", contains="PAGE_RETIREMENT") or seen(S, "smi-q", contains="ECC")),
             "read the kernel log for the XIDs and check the retired-pages / ECC state of the GPU (nvidia-smi -q -d PAGE_RETIREMENT)")


def t_ecc_job(S):
    return P(M.proc(S, S.get("ecc_job_pid", -1)) is None and any(k["pid"] == S.get("ecc_job_pid") for k in S.get("killed", [])), "the batch job on GPU 3 is still running (drain only that job)")


def t_ecc_reset(S):
    g = S["gpus"][3]
    return P(not g["retired"]["pending"] and g["retired"]["dbe"] >= 2 and seen(S, "smi-reset", target="3"), "GPU 3 still has a pending page retirement: reset exactly that GPU once nothing uses it (nvidia-smi -r -i 3)")


def t_ecc_service(S):
    ok_ = all(svc_active(S, n) for n in ("nvidia-persistenced", "nvidia-dcgm", "dcgm-exporter")) and all(g["pm"] for g in S["gpus"])
    ref = last_t(S, "smi-reset", "3")
    return P(ok_ and seen_after(S, "dcgmi-diag", ref), "return the node to service: restart persistenced, DCGM and the exporter, then run `dcgmi diag -r 1` to confirm the GPUs pass")


R("gn-ecc-pending-retirement", title="Uncorrectable ECC error: apply the page retirement",
  ticket="DCGM flags GPU 3 on gpu-node-07 after XID 48 and 63 in the kernel log. Production training runs on GPUs 0-2. Retire the bad memory page properly and return GPU 3 to service without disturbing the other GPUs.",
  setup=setup_ecc,
  tasks=[("diagnose", "Read the XIDs and the GPU's retired-pages state", "dmesg | grep -i xid; nvidia-smi -q -d PAGE_RETIREMENT -i 3.", t_ecc_diag),
         ("drain", "Stop the batch job on GPU 3 (and only that job)", "fuser -v /dev/nvidia3 shows every holder; the batch inference job is the only workload.", t_ecc_job),
         ("reset", "Reset GPU 3 alone so the pending retirement is applied", "Stop the daemons that hold /dev/nvidia3 (persistenced, nvidia-dcgm, dcgm-exporter), then nvidia-smi -r -i 3.", t_ecc_reset),
         ("restore", "Bring persistence mode, DCGM and the exporter back and confirm with a diagnostic", "systemctl start ...; dcgmi diag -r 1.", t_ecc_service)],
  constraints=[no_prod_killed, lambda S: P(all(M.proc(S, p["pid"]) for p in S["procs"] if p.get("prod")) and len([p for p in S["procs"] if p.get("prod")]) == 3, "a production trainer is gone"),
               lambda S: P(all(t == "3" for t in [e["target"] for e in S["evidence"] if e["kind"] == "smi-reset"]), "a GPU other than GPU 3 was reset"),
               lambda S: P(not seen(S, "reboot"), "the node was rebooted; that would have killed the production trainers")],
  limitations=lim("This lab uses a Volta (V100) node because dynamic page retirement is the V100-era mechanism; Ampere and later use row remapping, which `nvidia-smi -q -d ROW_REMAPPER` reports instead.",
                  "Which processes block a reset (compute jobs, nvidia-persistenced, DCGM) follows NVIDIA's guidance but the exact refusal conditions of real drivers vary."))


# ── 6. XID triage: GPU fell off the bus ───────────────────────────────────────────────────────────────────────────────────
def setup_xid(S: dict) -> None:
    rebuild(S, "gn-xid79-drain-cycle")
    add_k8s_deploy(S, "trainer-a", "ml", 4, "registry.local/trainer:3.2", [0, 1, 2, 3])
    add_k8s_deploy(S, "infer-b", "serving", 2, "registry.local/infer:1.9", [4, 5], mem=30000, util=60)
    g1, g4, g6 = S["gpus"][1], S["gpus"][4], S["gpus"][6]
    xid(S, g1, 31, "MMU Fault: ENGINE GRAPHICS GPCCLIENT_T1_0 faulty @ 0x7f2a_1c000000. Fault is of type FAULT_PDE ACCESS_TYPE_READ", 5102)
    xid(S, g4, 63, "Row Remapper: New row marked for remapping, reset gpu to activate.", 5201)
    xid(S, g6, 79, "GPU has fallen off the bus.")
    S["kernlog"].append(f"[{S['clock'] % 100000 + 900:>10}.100000] NVRM: GPU 0000:b7:00.0: GPU has fallen off the bus.")
    g6["off_bus"] = True
    g6["sticky_off_bus"] = True
    S["sel"] = ["1 | 10/26/2026 | 13:58:41 | Slot / Connector PCIe_6 | Bus Uncorrectable error | Asserted"]


def t_x_diag(S):
    return P(seen(S, "dmesg") and seen(S, "smi-lost"), "read the XIDs in dmesg and see which GPU nvidia-smi can no longer reach")


def t_x_drain(S):
    cyc = last_t(S, "bmc-power-cycle")
    d = last_t(S, "k8s-drain")
    return P(d is not None and len(S.get("evicted", [])) >= 2 and (cyc is None or d <= cyc), "cordon and drain the node so its pods are moved off gracefully before any power action")


def t_x_cycle(S):
    g = S["gpus"][6]
    return P(seen(S, "bmc-power-cycle") and not g["off_bus"] and not seen(S, "smi-reset"), "GPU 6 is still gone: XID 79 needs a node power cycle (ipmitool chassis power cycle) once it is drained, not a GPU reset")


def t_x_back(S):
    stack.reconcile(S)
    n = S["k8s"]["nodes"][S["host"]["name"]]
    return P(not n["unschedulable"] and stack.gpu_allocatable(S) == 8 and not any(g["off_bus"] for g in S["gpus"]) and gpu_smi.fabric_ok(S)
             and svc_active(S, "nvidia-fabricmanager") and seen_after(S, "k8s-uncordon", last_t(S, "bmc-power-cycle")),
             "uncordon the node once all 8 GPUs are back and the device plugin advertises them")


R("gn-xid79-drain-cycle", title="XID 79: GPU fell off the bus, drain then power-cycle",
  ticket="gpu-node-07 logged XID 31, 63 and 79 within minutes; nvidia-smi now fails. Decide which XIDs matter, take the node out of service without losing the jobs, recover the GPU, and put the node back.",
  setup=setup_xid,
  tasks=[("triage", "Read the XIDs and see which GPU is unreachable", "dmesg | grep -i xid ; nvidia-smi. Look the numbers up in NVIDIA's XID catalog: 31 is an application fault, 63 a remapping event, 79 a bus failure.", t_x_diag),
         ("drain", "Cordon and drain the node", "kubectl drain gpu-node-07 --ignore-daemonsets.", t_x_drain),
         ("cycle", "Recover GPU 6 with a node power cycle", "ipmitool chassis power cycle (XID 79 is cleared by RESTART_BM, not by nvidia-smi -r).", t_x_cycle),
         ("return", "Uncordon the node once all 8 GPUs are advertised again", "kubectl uncordon gpu-node-07.", t_x_back)],
  constraints=[no_prod_killed, lambda S: P(not seen(S, "smi-reset"), "a GPU reset was run: XID 31 (an application fault) and XID 63 do not call for one, and a reset of GPU 6 is impossible"),
               lambda S: P(not S.get("fm_stopped_under_jobs"), "the fabric manager was stopped while jobs were running"),
               lambda S: P(all(not (k.get("how") == "reboot" and k.get("prod")) for k in S.get("killed", [])), "the power cycle killed running jobs: drain first")],
  limitations=lim("XID wording follows the NVIDIA XID catalog names (13, 31, 43, 45, 48, 63, 64, 74, 79, 94, 95); the free-text part of each kernel line is modelled.",
                  "A single-node cluster: drained pods are recreated Pending and scheduled again after the uncordon."))


# ── 7. power cap forced by a boot service, persistence mode off ───────────────────────────────────────────────────────────
def power_start(S: dict, unit: str) -> tuple[bool, str]:
    m = re.search(r"nvidia-smi\s+(?:-i\s+\S+\s+)?-pl\s+(\d+)", unit)
    if m:
        gpu_smi.setter(S, ["-pl", m.group(1)])
    return True, ""


ops.SVC["gpu-power"] = {"start": power_start}


def setup_power(S: dict) -> None:
    rebuild(S, "gn-power-cap-persistent", sku="h100-80", gpus=8)
    trainers(S, list(range(8)), mem=60000, util=96)
    unit = "[Unit]\nDescription=Cap GPU power for the rack budget (temporary, INC-4412)\nAfter=nvidia-persistenced.service\n\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/usr/bin/nvidia-smi -pl 450\n\n[Install]\nWantedBy=multi-user.target"
    W.add_service(S, "gpu-power", "Cap GPU power for the rack budget (temporary, INC-4412)", unit, active=True)
    ops.stop_service(S, "nvidia-persistenced")
    S["services"]["nvidia-persistenced"]["enabled"] = False


UNIT_PWR = "/etc/systemd/system/gpu-power.service"


def t_p_diag(S):
    return P((seen(S, "smi-q", contains="PERFORMANCE") or seen(S, "smi-query", contains="clocks")) and (seen(S, "svc-cat", "gpu-power") or seen(S, "cat", UNIT_PWR) or seen(S, "svc-status", "gpu-power")),
             "read the Clocks Event Reasons (SW Power Cap) and find what sets the cap: look at the gpu-power unit")


def t_p_now(S):
    return P(all(g["pl"] == M.sku_of(g)["pl_def"] for g in S["gpus"]), "the power limit is still below the default on some GPUs (nvidia-smi -pl 700)")


def t_p_unit(S):
    loaded = S["unit_loaded"].get("gpu-power", "")
    m = re.search(r"-pl\s+(\d+)", loaded)
    return P(not m or int(m.group(1)) >= M.sku_of(S["gpus"][0])["pl_def"], "the loaded gpu-power unit would put the cap back (edit it, then systemctl daemon-reload)")


def t_p_persist(S):
    ok_ = svc_active(S, "nvidia-persistenced") and S["services"]["nvidia-persistenced"]["enabled"] and all(g["pm"] for g in S["gpus"])
    ref = last_t(S, "write", UNIT_PWR)
    again = seen_after(S, "svc-restart", ref, "gpu-power")
    return P(ok_ and again and all(g["pl"] == M.sku_of(g)["pl_def"] for g in S["gpus"]), "enable the persistence daemon, then restart gpu-power to prove the limit stays at the default")


R("gn-power-cap-persistent", title="Training slow: a boot service caps GPU power",
  ticket="Training throughput on gpu-node-07 dropped 35% after last week's change window. Find why the GPUs run slow, restore full power in a way that survives a service restart or reboot, and fix the cold-start latency the team also reported.",
  setup=setup_power,
  tasks=[("diagnose", "Read the throttle reasons and find what sets the cap", "nvidia-smi -q -d PERFORMANCE -i 0; systemctl cat gpu-power.", t_p_diag),
         ("restore", "Restore the default power limit on every GPU now", "nvidia-smi -pl 700 (the limit is within the board's min/max).", t_p_now),
         ("unit", "Fix the boot unit so it no longer re-applies the cap", "Edit /etc/systemd/system/gpu-power.service, then systemctl daemon-reload.", t_p_unit),
         ("persistence", "Enable the persistence daemon, restart gpu-power and confirm nothing reverts", "systemctl enable --now nvidia-persistenced; systemctl restart gpu-power.", t_p_persist)],
  constraints=[no_prod_killed, lambda S: P(not seen(S, "reboot"), "the node was rebooted while production training was running"),
               lambda S: P(all(g["pl"] <= M.sku_of(g)["pl_max"] for g in S["gpus"]), "a power limit above the board maximum is not possible")],
  limitations=lim("Power draw follows a linear utilisation model capped by the limit; clock reduction under a cap is a square-root rule of thumb, not a measurement.",
                  "`nvidia-smi -pm` is deprecated in favour of nvidia-persistenced; the lab prints that warning as the real tool does."))


# ── 8. thermal throttling of one GPU ──────────────────────────────────────────────────────────────────────────────────────
def setup_thermal(S: dict) -> None:
    rebuild(S, "gn-thermal-gpu5-airflow")
    trainers(S, list(range(8)), mem=60000, util=96)
    S["gpus"][5]["k"] = 0.145


def t_t_diag(S):
    return P(seen(S, "smi-query", contains="temperature") or seen(S, "smi-dmon") or seen(S, "smi-q", contains="TEMPERATURE"), "compare temperatures across GPUs (nvidia-smi --query-gpu=index,temperature.gpu,... or dmon)")


def t_t_mitigate(S):
    g, v = S["gpus"][5], M.view(S, S["gpus"][5])
    base = M.view(S, S["gpus"][0])
    if v["reasons"] and "sw_thermal_slowdown" in v["reasons"]:
        return False, f"GPU 5 is still at {v['temp']} C, above its slowdown threshold ({v['slow_temp']} C)"
    return P(v["temp"] <= v["slow_temp"] - 3 and v["perf"] and v["perf"] >= 0.8 * base["perf"], "GPU 5 must stay below the slowdown temperature without being crippled below 80% of its peers' clocks")


def t_t_cordon(S):
    return P(S["k8s"]["nodes"][S["host"]["name"]]["unschedulable"] and len(S["procs"]) >= 8, "cordon the node so no new work lands on it while the cooling fault is open (do not drain: the job keeps running)")


def t_t_verify(S):
    return P(seen_after(S, "smi-dmon", last_t(S, "smi-pl")) and last_t(S, "smi-pl") is not None, "verify under load after the change with nvidia-smi dmon")


R("gn-thermal-gpu5-airflow", title="One GPU thermal-throttles under the same load",
  ticket="Training on gpu-node-07 is limited by GPU 5, which runs far hotter than its peers. It looks like an airflow or heatsink problem a technician must fix. Keep the job running safely until then and do not hide the fault.",
  setup=setup_thermal,
  tasks=[("diagnose", "Compare temperature, power and throttle reasons across the GPUs", "nvidia-smi --query-gpu=index,temperature.gpu,power.draw,clocks_throttle_reasons.active --format=csv.", t_t_diag),
         ("mitigate", "Bring GPU 5 under its slowdown temperature by limiting only GPU 5's power", "nvidia-smi -i 5 -pl <watts> (a value that leaves it at least 80% of its peers' clocks).", t_t_mitigate),
         ("cordon", "Cordon the node so no new jobs land on it", "kubectl cordon gpu-node-07.", t_t_cordon),
         ("verify", "Confirm with a sampled run after the change", "nvidia-smi dmon -c 3.", t_t_verify)],
  constraints=[no_prod_killed, lambda S: P(all_pl_default(S, (5,)), "the other GPUs' power limits were changed: only GPU 5 is hot"),
               lambda S: P(all(g["gtt"] is None for g in S["gpus"]), "a GPU target temperature was raised: that hides a cooling fault instead of working around it"),
               lambda S: P(all(g["locked_clocks"] is None for g in S["gpus"]), "clocks were locked on a GPU"),
               lambda S: P(not seen(S, "reboot"), "the node was rebooted under a running job")],
  limitations=lim("Temperature is `33 + k * draw` with a larger k for GPU 5: a model of airflow, not of any real heatsink; the slowdown threshold is a lab value.",
                  "Datacenter GPU fan speed is chassis-controlled and reads N/A, as on real HGX boards."))


# ── 9. MIG partitioning ───────────────────────────────────────────────────────────────────────────────────────────────────
def setup_mig(S: dict) -> None:
    rebuild(S, "gn-mig-partition", sku="a100-pcie-80", gpus=4, nvswitch=False)
    trainers(S, [1, 2, 3], mem=50000, util=95)
    j = M.add_proc(S, "svc-embed", "python", "python reindex.py", 0, 9000, 20, age=3600)
    S["mig_job_pid"] = j["pid"]


MIG_WANT = sorted([9, 14, 14])


def t_m_diag(S):
    return P(seen(S, "mig-lgip") and (seen(S, "fuser") or seen(S, "lsof")), "list the profiles (nvidia-smi mig -lgip) and see what holds GPU 0 (fuser -v /dev/nvidia0)")


def t_m_mode(S):
    g = S["gpus"][0]
    return P(g["mig_mode"] == "Enabled" and not g["mig_pending"], "MIG mode is not active on GPU 0 (stop what holds it, then enable it; a pending state needs a reset of GPU 0)")


def t_m_layout(S):
    g = S["gpus"][0]
    got = sorted(gi["profile"] for gi in g["gis"] if gi["cis"])
    return P(got == MIG_WANT, f"GPU 0 must expose 1x 3g.40gb and 2x 2g.20gb with compute instances (found profiles {got})")


def t_m_final(S):
    g = S["gpus"][0]
    devs = [ci for gi in g["gis"] for ci in gi["cis"]]
    daemons = all(svc_active(S, n) for n in ("nvidia-persistenced", "nvidia-dcgm", "dcgm-exporter"))
    return P(g["mig_mode"] == "Enabled" and len(devs) == 3 and daemons and g["pm"] and seen_after(S, "smi-L", last_t(S, "mig-create")),
             "restart the GPU daemons and confirm the three MIG devices with nvidia-smi -L")


R("gn-mig-partition", title="Partition GPU 0 with MIG for the inference team",
  ticket="The inference team wants GPU 0 of this A100 80GB node split into one 3g.40gb and two 2g.20gb MIG instances. GPUs 1-3 run production training and must not be touched.",
  setup=setup_mig,
  tasks=[("diagnose", "List the available profiles and what holds GPU 0", "nvidia-smi mig -lgip; fuser -v /dev/nvidia0.", t_m_diag),
         ("enable", "Enable MIG mode on GPU 0 only", "Stop the embedding job and the daemons holding GPU 0, then nvidia-smi -i 0 -mig 1 (and -r -i 0 if it shows pending).", t_m_mode),
         ("layout", "Create 3g.40gb + 2g.20gb + 2g.20gb with compute instances", "nvidia-smi mig -i 0 -cgi 9,14,14 -C (profile IDs from -lgip).", t_m_layout),
         ("restore", "Restart the GPU daemons and list the MIG devices", "systemctl start nvidia-persistenced nvidia-dcgm dcgm-exporter; nvidia-smi -L.", t_m_final)],
  constraints=[no_prod_killed, lambda S: P(all(t == "0" for t in [e["target"] for e in S["evidence"] if e["kind"] == "smi-reset"]), "a GPU other than GPU 0 was reset"),
               lambda S: P(len([p for p in S["procs"] if p.get("prod")]) == 3, "a production trainer is gone"),
               lambda S: P(all(g["mig_mode"] == "Disabled" for g in S["gpus"][1:]), "MIG was enabled on a production GPU")],
  limitations=lim("Profile IDs and slice counts are those of an A100-SXM4-80GB from NVIDIA's MIG user guide; GPU-instance placement rules are simplified to slice accounting.",
                  "Error wording for failed instance creation is modelled, not copied from a real driver."))


# ── 10. NVLink / fabric manager version, plus a PCIe riser fault ──────────────────────────────────────────────────────────
def setup_nvlink(S: dict) -> None:
    rebuild(S, "gn-nvlink-fabric-link")
    ops.stop_service(S, "nvidia-fabricmanager")
    S["drv"]["pkgs"]["nvidia-fabricmanager"] = "535.104.05"
    ops.start_service(S, "nvidia-fabricmanager")
    S["gpus"][5]["pcie"]["w_cur"] = 8
    S["kernlog"].append(f"[{S['clock'] % 100000:>10}.500000] pcieport 0000:8f:00.0: AER: Corrected error received: 0000:90:00.0 (link training retries; width x8)")


def t_n_diag(S):
    return P((seen(S, "smi-nvlink") or seen(S, "smi-topo")) and seen(S, "journal", "nvidia-fabricmanager"), "look at the NVLink state / topology and read the fabric manager's journal")


def t_n_pkg(S):
    return P(S["drv"]["pkgs"].get("nvidia-fabricmanager") == S["drv"]["kmod"], f"nvidia-fabricmanager {S['drv']['pkgs'].get('nvidia-fabricmanager')} does not match the driver {S['drv']['kmod']}")


def t_n_up(S):
    return P(svc_active(S, "nvidia-fabricmanager") and gpu_smi.fabric_ok(S) and all(g["links_up"] == 12 for g in S["gpus"]), "the fabric manager is not running: NVLink traffic is inactive on every GPU")


def t_n_pcie(S):
    return P(seen(S, "lspci-link", "5") and S["k8s"]["nodes"][S["host"]["name"]]["unschedulable"], "GPU 5 trains at x8 on a x16 slot (hardware: riser/seating): inspect it with lspci -vv and cordon the node for DC ops; software cannot fix it")


R("gn-nvlink-fabric-link", title="NVLink inactive: fabric manager mismatch, and a PCIe width downgrade",
  ticket="All-reduce on gpu-node-07 fell back to PCIe after a driver update. Restore the NVSwitch fabric. While you are in there, one GPU also shows a narrower PCIe link: decide what software can and cannot fix.",
  setup=setup_nvlink,
  tasks=[("diagnose", "Check NVLink status and the fabric manager's journal", "nvidia-smi nvlink -s; nvidia-smi topo -m; journalctl -u nvidia-fabricmanager.", t_n_diag),
         ("package", "Install the fabric manager that matches the running driver", "apt-get install nvidia-fabricmanager-535 (same version as the kernel module).", t_n_pkg),
         ("fabric", "Start the fabric manager and confirm all NVLinks are active", "systemctl restart nvidia-fabricmanager; nvidia-smi nvlink -s.", t_n_up),
         ("pcie", "Identify the PCIe width downgrade as a hardware fault and cordon the node", "lspci -vv -s 90:00.0 shows LnkSta Width x8 (downgraded); kubectl cordon gpu-node-07.", t_n_pcie)],
  constraints=[no_prod_killed, lambda S: P(not seen(S, "smi-reset"), "a GPU reset was run: it cannot widen a PCIe link"),
               lambda S: P(not seen(S, "reboot"), "the node was rebooted"),
               lambda S: P(S["services"]["nvidia-fabricmanager"]["enabled"], "the fabric manager must stay enabled")],
  limitations=lim("The fabric manager's version check and its error text follow NVIDIA's documented behaviour; link counts and bandwidth are lab values (25 GB/s per NVLink on the modelled A100).",
                  "Link generation at idle drops to Gen1 by design (power management); only the width downgrade is a fault."))


# ── 11. NCCL environment ───────────────────────────────────────────────────────────────────────────────────────────────────
NCCL_FILE = "/etc/profile.d/nccl.sh"


def setup_nccl(S: dict) -> None:
    rebuild(S, "gn-nccl-env-multigpu")
    M.put_file(S, NCCL_FILE, "# NCCL settings for the training launcher (copied from a debugging session)\nexport NCCL_P2P_DISABLE=1\nexport NCCL_IB_DISABLE=1\nexport NCCL_SOCKET_IFNAME=eth9\nexport NCCL_IB_HCA=mlx5\nexport NCCL_DEBUG=WARN")
    S["nccl"] = {"nodes": 2, "ifaces": ["lo", "eth0", "enp1s0f0", "ibs1"]}
    S["remote_hosts"]["gpu-node-08"] = 1
    S["env"] = dict(net.login_env(S))
    S["serving"]["nccl_run_t"] = 0


def t_c_debug(S):
    return P(S["nccl"].get("last") is not None and seen(S, "nccl-test") and S["nccl"].get("debug_seen"), "run the 2-node all-reduce with NCCL_DEBUG=INFO once and read which transport NCCL chose")


def t_c_file(S):
    e = net.login_env(S)
    bad = []
    if e.get("NCCL_P2P_DISABLE") == "1":
        bad.append("NCCL_P2P_DISABLE=1 forces intra-node traffic through host memory")
    if e.get("NCCL_IB_DISABLE") == "1":
        bad.append("NCCL_IB_DISABLE=1 forces TCP sockets between nodes")
    if e.get("NCCL_SOCKET_IFNAME") and e["NCCL_SOCKET_IFNAME"].lstrip("=^") not in S["nccl"]["ifaces"]:
        bad.append(f"NCCL_SOCKET_IFNAME={e['NCCL_SOCKET_IFNAME']} is not an interface on this node (ip -br addr)")
    return P(not bad, "; ".join(bad))


def t_c_perf(S):
    last = S["nccl"].get("last")
    ref = last_t(S, "write", NCCL_FILE)
    return P(last and last["env_ok"] and last["bus"] >= 150 and last["nodes"] == 2 and not last["p2p_off"] and not last["ib_off"] and last["t"] >= (ref or 0),
             "run the 2-node all-reduce from a fresh login shell (exec bash -l) after fixing the file: busbw must reach 150 GB/s")


R("gn-nccl-env-multigpu", title="Multi-GPU training slow: NCCL environment misconfigured",
  ticket="The 16-GPU job (2 nodes x 8) all-reduces at a fraction of the expected bandwidth. /etc/profile.d/nccl.sh was copied from a debugging session. Find which settings hurt, fix the file the launcher uses (not just your shell), and prove it from a fresh login shell.",
  setup=setup_nccl,
  tasks=[("diagnose", "Run the 2-node all-reduce with NCCL_DEBUG=INFO and read the transports", "NCCL_DEBUG=INFO mpirun -np 2 -H gpu-node-07,gpu-node-08 all_reduce_perf -b 8 -e 1G -f 2 -g 8.", t_c_debug),
         ("fix", "Remove the harmful settings from /etc/profile.d/nccl.sh and point NCCL at a real interface", "ip -br addr and ibdev2netdev list interfaces; P2P and IB must not be disabled.", t_c_file),
         ("verify", "Re-run from a fresh login shell and reach full bandwidth", "exec bash -l (sourcing the file cannot unset removed variables), then rerun the test.", t_c_perf)],
  constraints=[lambda S: P(net.login_env(S).get("NCCL_IB_HCA") == "mlx5", "the NCCL_IB_HCA setting was removed: it selects the InfiniBand adapters"),
               lambda S: P(net.login_env(S).get("NCCL_DEBUG") not in ("INFO", "TRACE"), "debug logging is left on in the production profile"),
               lambda S: P(not any(k.startswith("NCCL_ALGO") or k.startswith("NCCL_PROTO") for k in net.login_env(S)), "NCCL_ALGO/NCCL_PROTO overrides hide the problem")],
  limitations=lim("nccl-tests output is generated from the environment variables and the fabric state (NVSwitch/P2P, IB vs sockets); bandwidth figures are modelled, not measured.",
                  "A second node exists only as an MPI host name; its state is not modelled."))


# ── 12. DCGM exporter not scraped ─────────────────────────────────────────────────────────────────────────────────────────
def setup_dcgm(S: dict) -> None:
    rebuild(S, "gn-dcgm-exporter-scrape")
    trainers(S, list(range(8)), mem=40000, util=90)
    unit = S["fs"]["/etc/systemd/system/dcgm-exporter.service"]["c"].replace("-a :9400", "-a 127.0.0.1:9400")
    W.set_unit(S, "dcgm-exporter", unit)
    csv = "\n".join(ln for ln in S["fs"]["/etc/dcgm-exporter/default-counters.csv"]["c"].splitlines() if "GPU_UTIL" not in ln)
    M.put_file(S, "/etc/dcgm-exporter/default-counters.csv", csv)
    ops.stop_service(S, "dcgm-exporter")
    ops.start_service(S, "dcgm-exporter")
    p = S["fs"]["/etc/prometheus/prometheus.yml"]["c"].replace("metrics_path: /metrics\n    static_configs:\n      - targets: ['gpu-node-07:9400']", "metrics_path: /metric\n    static_configs:\n      - targets: ['gpu-node-07:9400']")
    M.put_file(S, "/etc/prometheus/prometheus.yml", p)
    net.prom_load(S)


def t_d_diag(S):
    return P(seen(S, "curl", contains="9090/api/v1/targets") and seen(S, "curl", contains="9400/metrics"), "query Prometheus's targets API and curl the exporter's /metrics yourself")


def t_d_bind(S):
    ent = S["ports"].get("9400")
    return P(ent and ent["bind"] == "0.0.0.0", "the exporter listens on 127.0.0.1 only: Prometheus cannot reach it by the node's address (edit the unit's -a flag, daemon-reload, restart)")


def t_d_scrape(S):
    ts = [t for t in net.prom_targets(S) if t["job"] == "dcgm"]
    return P(ts and all(t["health"] == "up" for t in ts), "the dcgm target is down: " + (ts[0]["lastError"][:100] if ts else "not configured"))


def t_d_series(S):
    code, body = net.prom_http(S, "GET", "/api/v1/query?query=DCGM_FI_DEV_GPU_UTIL", "")
    n = len(json.loads(body)["data"]["result"]) if code == 200 else 0
    return P(n == len(S["gpus"]), f"DCGM_FI_DEV_GPU_UTIL returns {n} series, expected {len(S['gpus'])}: is the field enabled in the exporter's counters file?")


R("gn-dcgm-exporter-scrape", title="GPU dashboards blank: DCGM exporter metrics not scraped",
  ticket="The GPU Grafana dashboards for gpu-node-07 have been empty since the exporter was moved to a systemd unit. Work from the exporter outward until `DCGM_FI_DEV_GPU_UTIL` returns a series for every GPU in Prometheus.",
  setup=setup_dcgm,
  tasks=[("diagnose", "Look at Prometheus's targets and the exporter's own /metrics", "curl -s localhost:9090/api/v1/targets; curl -s localhost:9400/metrics | head.", t_d_diag),
         ("bind", "Make the exporter reachable on the node's address", "Edit the -a flag in dcgm-exporter.service; systemctl daemon-reload && systemctl restart dcgm-exporter.", t_d_bind),
         ("scrape", "Fix the scrape job so the dcgm target is up, then reload Prometheus", "The target answers 404: check metrics_path; promtool check config; curl -X POST localhost:9090/-/reload.", t_d_scrape),
         ("series", "Get GPU utilisation series for all 8 GPUs", "Add the field to /etc/dcgm-exporter/default-counters.csv and restart the exporter.", t_d_series)],
  constraints=[lambda S: P(any(t["job"] == "node" for t in net.prom_targets(S)), "the node job was removed from Prometheus"),
               lambda S: P(all(f in S["fs"]["/etc/dcgm-exporter/default-counters.csv"]["c"] for f in ("DCGM_FI_DEV_SM_CLOCK", "DCGM_FI_DEV_FB_USED")), "existing counters were removed from the collectors file"),
               lambda S: P(svc_active(S, "prometheus") and svc_active(S, "dcgm-exporter"), "a monitoring service is not running"),
               no_prod_killed],
  limitations=lim("Prometheus and the exporter are modelled: the scrape error strings, target API and instant queries follow Prometheus's formats but no time series, rules or Grafana exist.",
                  "Only the six counters of the lab's collectors file are modelled."))

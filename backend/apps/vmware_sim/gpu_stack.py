"""Container runtimes and Kubernetes on the GPU node model: `docker`, `nvidia-ctk`, containerd's config, and a small
Kubernetes object model (`kubectl`) in which the NVIDIA device plugin only advertises `nvidia.com/gpu` when the node's
container runtime can actually give a container the GPU.

Messages that quote real tools (docker's "could not select device driver", nvidia-container-cli's requirement error, the device
plugin's NVML failure) are the documented wording; object names, ages and pod hashes are generated from the state.
"""

from __future__ import annotations

import json
import re

from . import gpu_model as M
from . import gpu_ops as ops
from . import gpu_serving as serving
from . import gpu_smi
from . import gpu_shell as sh
from .gpu_shell import R, cmd, fail, flags_and_args, ok

IMAGES = {
    "nvcr.io/nvidia/pytorch:24.03-py3": {"cuda": "12.4", "require": "12.4", "torch": True, "size": "21.6GB"},
    "nvidia/cuda:12.4.1-base-ubuntu22.04": {"cuda": "12.4", "require": "12.4", "torch": False, "size": "246MB"},
    "nvidia/cuda:12.2.2-base-ubuntu22.04": {"cuda": "12.2", "require": "12.2", "torch": False, "size": "240MB"},
    "ubuntu:22.04": {"cuda": None, "require": None, "torch": False, "size": "77.8MB"},
}


# ── docker ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def docker_cfg(S: dict) -> tuple[dict | None, str | None]:
    n = S["fs"].get("/etc/docker/daemon.json")
    if n is None:
        return {}, None
    try:
        return json.loads(n["c"]), None
    except ValueError as exc:
        return None, f"unable to configure the Docker daemon with file /etc/docker/daemon.json: invalid character in {exc.msg}"


def docker_start(S: dict, unit: str) -> tuple[bool, str]:
    cfg, err = docker_cfg_loaded(S)
    d = S["docker"]
    if err:
        M.jlog(S, "docker", f"{ops.hms(S)} {S['host']['name']} dockerd[1432]: failed to start daemon: {err}")
        return False, err
    rts = {"runc": {}}
    rts.update(cfg.get("runtimes", {}))
    d["runtimes"], d["default"] = rts, cfg.get("default-runtime", "runc")
    root = cfg.get("data-root", "/var/lib/docker")
    if root != d.get("data_root", "/var/lib/docker"):
        d["images"], d["containers"], d["data_root"] = {"ubuntu:22.04": IMAGES["ubuntu:22.04"]}, [], root
        M.jlog(S, "docker", f"{ops.hms(S)} {S['host']['name']} dockerd[1432]: Docker root dir is now {root}: previous images and containers are not visible from here")
    live = bool(cfg.get("live-restore"))
    for c in d["containers"]:
        if live and c.get("running"):
            continue
        c["running"] = c.get("restart") in ("always", "unless-stopped")
    d["daemon_ok"] = True
    d["cdi"] = bool((cfg.get("features") or {}).get("cdi"))
    return True, ""


def docker_cfg_loaded(S: dict) -> tuple[dict | None, str | None]:
    return docker_cfg(S)


def docker_stop(S: dict) -> None:
    live = bool((docker_cfg(S)[0] or {}).get("live-restore"))
    if not live:
        for c in S["docker"]["containers"]:
            c["running"] = False
    S["docker"]["daemon_ok"] = False


def gpu_access(S: dict, flags: dict) -> tuple[bool, str | None]:
    """Would a container started with these options see the GPUs? Returns (access, error)."""
    d = S["docker"]
    rt = flags.get("runtime") or d["default"]
    if flags.get("gpus") is not None:
        if not S["drv"]["pkgs"].get("nvidia-container-toolkit"):
            return False, 'docker: Error response from daemon: could not select device driver "" with capabilities: [[gpu]].'
        return True, None
    if flags.get("runtime") and flags["runtime"] not in d["runtimes"]:
        return False, f"docker: Error response from daemon: unknown or invalid runtime name: {flags['runtime']}."
    if rt == "nvidia" and "nvidia" in d["runtimes"]:
        vis = flags.get("env", {}).get("NVIDIA_VISIBLE_DEVICES", "all")
        return vis not in ("void", "none", ""), None
    return False, None


def cdi_error(S: dict, dev: str) -> str | None:
    from . import gpu_ext
    d = S["docker"]
    if not d.get("cdi"):
        return f'docker: Error response from daemon: error gathering device information while adding custom device "{dev}": no such file or directory.'
    name = dev.split("=", 1)[1]
    if name not in gpu_ext.cdi_devices(S):
        return f"docker: Error response from daemon: CDI device injection failed: unresolvable CDI devices {dev}."
    if gpu_ext.cdi_spec_version(S) != S["drv"]["lib"]:
        return ("docker: Error response from daemon: failed to create task for container: failed to create shim task: OCI runtime create failed: runc create failed: "
                "unable to start container process: error during container init: error running hook #0: error running hook: exit status 1, stdout: , stderr: "
                f"nvidia-cdi-hook: stat /usr/lib/x86_64-linux-gnu/libnvidia-ml.so.{gpu_ext.cdi_spec_version(S)}: no such file or directory: unknown "
                f"(the CDI spec at /etc/cdi/nvidia.yaml was generated for driver {gpu_ext.cdi_spec_version(S)}, the node now runs {S['drv']['lib']}).")
    return None


def run_error_for(S: dict, image: dict) -> str | None:
    d = S["drv"]
    if not d["kmod"]:
        return "docker: Error response from daemon: failed to create task for container: OCI runtime create failed: nvidia-container-cli: initialization error: load library failed: libnvidia-ml.so.1: cannot open shared object file: no such file or directory: unknown."
    if d["lib"] != d["kmod"]:
        return "docker: Error response from daemon: failed to create task for container: OCI runtime create failed: nvidia-container-cli: initialization error: nvml error: driver/library version mismatch: unknown."
    req = image.get("require")
    cur = M.cuda_for_driver(d["kmod"])
    if req and M.ver_tuple(cur) < M.ver_tuple(req):
        return ("docker: Error response from daemon: failed to create task for container: failed to create shim task: OCI runtime create failed: "
                "runc create failed: unable to start container process: error during container init: error running hook #0: error running hook: "
                f"exit status 1, stdout: , stderr: Auto-detected mode as 'legacy'\nnvidia-container-cli: requirement error: unsatisfied condition: cuda>={req}, "
                "please update your driver to a newer version, or use an earlier cuda container: unknown.")
    return None


def cuda_runtime_ok(S: dict) -> tuple[bool, str]:
    if S.get("nvswitch") and not gpu_smi.fabric_ok(S):
        return False, "Error 802: system not yet initialized"
    return True, ""


def container_exec(S: dict, image: dict, argv: list[str], access: bool) -> R:
    if not argv:
        return R()
    prog = argv[0]
    if prog == "nvidia-smi":
        if not access:
            return fail('docker: Error response from daemon: failed to create task for container: OCI runtime create failed: runc create failed: unable to start container process: exec: "nvidia-smi": executable file not found in $PATH: unknown.', 127)
        return gpu_smi.nvidia_smi(S, argv[1:], "", {})
    if prog == "nvcc":
        if not image.get("cuda") or image["cuda"] and "base" in image.get("size", "") and False:
            return fail('exec: "nvcc": executable file not found in $PATH: unknown', 127)
        return ok(f"nvcc: NVIDIA (R) Cuda compiler driver\nCopyright (c) 2005-2024 NVIDIA Corporation\nCuda compilation tools, release {image['cuda']}, V{image['cuda']}.99")
    if prog in ("python", "python3") and "-c" in argv:
        code = argv[argv.index("-c") + 1]
        if "torch" in code and not image.get("torch"):
            return fail("Traceback (most recent call last):\n  File \"<string>\", line 1, in <module>\nModuleNotFoundError: No module named 'torch'", 1)
        if "cuda.is_available" in code or "device_count" in code:
            okk, why = cuda_runtime_ok(S)
            if access and okk:
                n = len(S["gpus"])
                return ok(str(n) if "device_count" in code else "True")
            warn = "/usr/local/lib/python3.10/dist-packages/torch/cuda/__init__.py:141: UserWarning: CUDA initialization: " + (
                f"Unexpected error from cudaGetDeviceCount(). Did you run some cuda functions before calling NumCudaDevices() that might have already set an error? {why}" if access else "Found no NVIDIA driver on your system.")
            return R("0\n" if "device_count" in code else "False\n", warn + "\n", 0)
    if prog in ("sleep", "true", "echo"):
        return R(" ".join(argv[1:]) + "\n" if prog == "echo" else "")
    return fail(f'docker: Error response from daemon: failed to create task for container: OCI runtime create failed: runc create failed: unable to start container process: exec: "{prog}": executable file not found in $PATH: unknown.', 127)


DOCKER_VALUE_FLAGS = {"--name", "-e", "--env", "--gpus", "--runtime", "-v", "--volume", "-p", "--publish", "--restart", "--network",
                      "--shm-size", "--ipc", "-u", "--user", "-w", "--workdir", "--entrypoint", "--cpus", "-m", "--memory", "--device"}


def docker_run(S: dict, args: list[str]) -> R:
    d = S["docker"]
    if not d["daemon_ok"]:
        return fail("Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?", 1)
    fl: dict = {"env": {}}
    flags: set = set()
    i = 0
    while i < len(args) and args[i].startswith("-"):
        a = args[i]
        key, eq, val = a.partition("=")
        if key in DOCKER_VALUE_FLAGS:
            if not eq:
                i += 1
                val = args[i] if i < len(args) else ""
            if key in ("-e", "--env"):
                k, _, v = val.partition("=")
                fl["env"][k] = v
            else:
                fl[key.lstrip("-")] = val
        else:
            flags.add(a)
        i += 1
    if i >= len(args):
        return fail('"docker run" requires at least 1 argument.\nSee \'docker run --help\'.\n\nUsage:  docker run [OPTIONS] IMAGE [COMMAND] [ARG...]', 125)
    ref, argv = args[i], args[i + 1:]
    img = d["images"].get(ref) or d["images"].get(ref + ":latest")
    if img is None:
        return fail(f"Unable to find image '{ref}' locally\ndocker: Error response from daemon: pull access denied for {ref.split(':')[0]}, repository does not exist or may require 'docker login': denied: requested access to the resource is denied.\nSee 'docker run --help'.", 125)
    gp = fl.get("gpus")
    fl["gpus"] = gp if "gpus" in fl else None
    if str(fl.get("device", "")).startswith("nvidia.com/gpu="):
        err = cdi_error(S, fl["device"])
        if err:
            return fail(err + "\nSee 'docker run --help'.", 125)
        fl["gpus"] = "cdi"
    access, err = gpu_access(S, fl)
    if err:
        return fail(err + "\nSee 'docker run --help'.", 125)
    if access:
        e = run_error_for(S, img)
        if e:
            return fail(e + "\nSee 'docker run --help'.", 125)
    elif img.get("require") and "NVIDIA_VISIBLE_DEVICES" in fl["env"] is False:
        pass
    M.note(S, "docker-run", ref)
    if "-d" in flags or "--detach" in flags:
        name = fl.get("name") or "quirky_" + M.h("c", ref, S["clock"])[:6]
        d["containers"].append({"name": name, "id": M.h("cid", name, S["clock"])[:12], "image": ref, "running": True, "restart": fl.get("restart", "no"), "gpus": access})
        return ok(M.h("cid", name, S["clock"]) + M.h("cid2", name)[:32])
    res = container_exec(S, img, argv, access)
    if "--rm" not in flags and not fl.get("name"):
        pass
    return res


def docker_cmd(S: dict, args: list[str]) -> R:
    if not S["docker"]["installed"]:
        return fail("bash: docker: command not found", 127)
    sub, rest = (args[0], args[1:]) if args else ("", [])
    d = S["docker"]
    if sub in ("", "--help", "help"):
        return ok("Usage:  docker [OPTIONS] COMMAND\nCommands in this lab: run ps images info logs stop start restart rm top exec inspect version")
    if sub == "version":
        return ok(f"Client: Docker Engine - Community\n Version:           {S['drv']['pkgs'].get('docker', '24.0.7')}\nServer: Docker Engine - Community\n Engine:\n  Version:          {S['drv']['pkgs'].get('docker', '24.0.7')}")
    if sub == "info":
        if not d["daemon_ok"]:
            return fail("Server:\nERROR: Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?", 1)
        rts = " ".join(sorted(["io.containerd.runc.v2"] + [r for r in d["runtimes"] if r != "runc"] + ["runc"]))
        M.note(S, "docker-info")
        running = sum(1 for c in d["containers"] if c["running"])
        return ok(f"Client:\n Version:    24.0.7\n\nServer:\n Containers: {len(d['containers'])}\n  Running: {running}\n  Stopped: {len(d['containers']) - running}\n Images: {len(d['images'])}\n Server Version: 24.0.7\n Storage Driver: overlay2\n Cgroup Version: 2\n Runtimes: {rts}\n Default Runtime: {d['default']}\n Docker Root Dir: {d.get('data_root', '/var/lib/docker')}\n Live Restore Enabled: {'true' if (docker_cfg(S)[0] or {}).get('live-restore') else 'false'}")
    if not d["daemon_ok"]:
        return fail("Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?", 1)
    if sub == "run":
        res = docker_run(S, rest)
        if res.code:
            M.note(S, "docker-run-fail", " ".join(rest)[:80])
        return res
    if sub == "images":
        rows = ["REPOSITORY                  TAG                  IMAGE ID       SIZE"]
        for ref, im in d["images"].items():
            repo, _, tag = ref.rpartition(":")
            rows.append(f"{repo:<27} {tag:<20} {M.h('img', ref)[:12]}   {im['size']}")
        return ok("\n".join(rows))
    if sub == "ps":
        allc = "-a" in rest
        rows = ["CONTAINER ID   IMAGE                          COMMAND   STATUS         NAMES"]
        for c in d["containers"]:
            if c["running"] or allc:
                rows.append(f"{c['id']:<14} {c['image'][:30]:<30} \"run\"     {'Up 3 days' if c['running'] else 'Exited (137) 1 hour ago':<14} {c['name']}")
        return ok("\n".join(rows))
    names = [a for a in rest if not a.startswith("-")]
    if sub in ("stop", "kill", "rm", "start", "restart"):
        for nme in names:
            c = next((c for c in d["containers"] if c["name"] == nme or c["id"].startswith(nme)), None)
            if c is None:
                return fail(f"Error response from daemon: No such container: {nme}" if sub != "rm" else f"Error response from daemon: No such container: {nme}", 1)
            if sub == "rm":
                if c["running"] and "-f" not in rest:
                    return fail(f"Error response from daemon: cannot remove container \"{nme}\": container is running: stop the container before removing or force remove", 1)
                d["containers"].remove(c)
                kill_container_procs(S, nme)
            elif sub in ("stop", "kill"):
                c["running"] = False
                kill_container_procs(S, nme, prod_flag=True)
                M.note(S, "docker-stop", nme)
            else:
                c["running"] = True
        return ok("\n".join(names))
    if sub == "top":
        if not names:
            return fail("\"docker top\" requires at least 1 argument.", 1)
        c = next((c for c in d["containers"] if c["name"] == names[0]), None)
        if c is None:
            return fail(f"Error response from daemon: No such container: {names[0]}", 1)
        rows = ["UID                 PID                 PPID                C                   STIME               TTY                 TIME                CMD"]
        for p in S["procs"]:
            if p.get("container") == names[0]:
                rows.append(f"{p['user']:<19} {p['pid']:<19} 4410                0                   Oct17               ?                   00:03:12            {p['cmd']}")
        M.note(S, "docker-top", names[0])
        return ok("\n".join(rows))
    if sub == "logs":
        c = next((c for c in d["containers"] if c["name"] == (names[0] if names else "")), None)
        if c is None:
            return fail(f"Error: No such container: {names[0] if names else ''}", 1)
        return ok("\n".join(S["journal"].get("ctr:" + c["name"], [])) or "")
    if sub == "exec":
        return fail("docker exec: use 'docker run --rm ...' for GPU checks in this lab", 1)
    if sub == "inspect":
        c = next((c for c in d["containers"] if c["name"] == (names[0] if names else "")), None)
        if c is None:
            return fail(f"Error: No such object: {names[0] if names else ''}", 1)
        return ok(json.dumps([{"Name": "/" + c["name"], "Id": c["id"], "State": {"Running": c["running"]}, "HostConfig": {"RestartPolicy": {"Name": c["restart"]}}}], indent=2))
    return fail(f"docker: '{sub}' is not available in this lab terminal (run ps images info logs stop start restart rm top inspect version)", 1)


def kill_container_procs(S: dict, name: str, prod_flag: bool = False) -> None:
    for p in [p for p in S["procs"] if p.get("container") == name]:
        ops.deliver(S, p, 15)


cmd("docker")(lambda S, args, stdin, env: docker_cmd(S, args))


# ── nvidia-ctk, containerd ──────────────────────────────────────────────────────────────────────────────────────────────
CONTAINERD_BASE = '''version = 2
[plugins]
  [plugins."io.containerd.grpc.v1.cri"]
    [plugins."io.containerd.grpc.v1.cri".containerd]
      default_runtime_name = "runc"
      [plugins."io.containerd.grpc.v1.cri".containerd.runtimes]
        [plugins."io.containerd.grpc.v1.cri".containerd.runtimes.runc]
          runtime_type = "io.containerd.runc.v2"
'''
NVIDIA_RT_BLOCK = '''        [plugins."io.containerd.grpc.v1.cri".containerd.runtimes.nvidia]
          privileged_without_host_devices = false
          runtime_engine = ""
          runtime_root = ""
          runtime_type = "io.containerd.runc.v2"
          [plugins."io.containerd.grpc.v1.cri".containerd.runtimes.nvidia.options]
            BinaryName = "/usr/bin/nvidia-container-runtime"
'''


def containerd_parse(S: dict) -> dict:
    t = (S["fs"].get("/etc/containerd/config.toml") or {"c": ""})["c"]
    m = re.search(r'^\s*default_runtime_name\s*=\s*"([^"]+)"', t, re.M)
    return {"default": m.group(1) if m else "runc", "nvidia": bool(re.search(r'runtimes\.nvidia\]', t))}


def containerd_start(S: dict, unit: str) -> tuple[bool, str]:
    S["containerd"] = containerd_parse(S)
    return True, ""


@cmd("nvidia-ctk")
def c_ctk(S, args, stdin, env):
    if not S["drv"]["pkgs"].get("nvidia-container-toolkit"):
        return fail("bash: nvidia-ctk: command not found", 127)
    if args[:1] == ["cdi"]:
        from . import gpu_ext
        if args[1:2] == ["generate"]:
            return gpu_ext.cdi_generate(S, args[2:])
        if args[1:2] == ["list"]:
            return gpu_ext.cdi_list(S)
        return fail("nvidia-ctk cdi: this lab supports 'cdi generate --output=/etc/cdi/nvidia.yaml' and 'cdi list'", 1)
    if args[:2] != ["runtime", "configure"]:
        return ok("NAME:\n   NVIDIA Container Toolkit CLI\nCOMMANDS:\n   runtime  A collection of commands for interacting with runtimes\n   (this lab supports: nvidia-ctk runtime configure --runtime=docker|containerd [--set-as-default])")
    fl: dict = {}
    for a in args[2:]:
        if a.startswith("--runtime="):
            fl["runtime"] = a.split("=", 1)[1]
        elif a == "--runtime":
            fl["runtime"] = args[args.index(a) + 1]
        elif a in ("--set-as-default", "--set-as-default=true"):
            fl["default"] = True
    rt = fl.get("runtime", "docker")
    if rt == "docker":
        cfg, err = docker_cfg(S)
        if cfg is None:
            return fail(f"time=\"2026-10-26T14:00:00Z\" level=error msg=\"unable to flush config: {err}\"", 1)
        had = "/etc/docker/daemon.json" in S["fs"]
        cfg.setdefault("runtimes", {})["nvidia"] = {"args": [], "path": "nvidia-container-runtime"}
        if fl.get("default"):
            cfg["default-runtime"] = "nvidia"
        M.put_file(S, "/etc/docker/daemon.json", json.dumps(cfg, indent=4))
        out = ("" if had else "INFO[0000] Config file does not exist; using empty config\n") + "INFO[0000] Wrote updated config to /etc/docker/daemon.json\nINFO[0000] It is recommended that docker daemon be restarted."
    elif rt in ("containerd", "crio"):
        t = (S["fs"].get("/etc/containerd/config.toml") or {"c": CONTAINERD_BASE})["c"]
        if "runtimes.nvidia]" not in t:
            t = t.replace('runtime_type = "io.containerd.runc.v2"\n', 'runtime_type = "io.containerd.runc.v2"\n' + NVIDIA_RT_BLOCK, 1)
        if fl.get("default"):
            t = re.sub(r'default_runtime_name\s*=\s*"[^"]*"', 'default_runtime_name = "nvidia"', t)
        M.put_file(S, "/etc/containerd/config.toml", t)
        out = "INFO[0000] Using config version 2\nINFO[0000] Wrote updated config to /etc/containerd/config.toml\nINFO[0000] It is recommended that containerd daemon be restarted."
    else:
        return fail(f"Error: unsupported runtime '{rt}' (docker, containerd, crio)", 1)
    M.note(S, "ctk-configure", rt)
    return ok(out)


ops.SVC["docker"] = {"start": docker_start, "stop": docker_stop}
ops.SVC["containerd"] = {"start": containerd_start}


# ── Kubernetes ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def age(S: dict, t: int) -> str:
    s = max(0, S["clock"] - t)
    return f"{s // 86400}d" if s >= 86400 * 2 else f"{s // 3600}h" if s >= 3600 else f"{s // 60}m" if s >= 60 else f"{s}s"


def node(S: dict) -> dict:
    return S["k8s"]["nodes"][S["host"]["name"]]


def plugin_pod(S: dict) -> dict | None:
    return next((p for p in S["k8s"]["pods"] if p["name"].startswith("nvidia-device-plugin-daemonset")), None)


PLUGIN_CFG = "/etc/nvidia-device-plugin/config.yaml"


def plugin_cfg(S: dict) -> dict:
    """The device plugin's config as it would read it when it (re)starts: time-slicing replicas and MIG strategy (or the error that crashes it)."""
    import yaml
    out = {"replicas": 1, "mig": "none", "err": None}
    txt = (S["fs"].get(PLUGIN_CFG) or {}).get("c")
    if txt is None:
        return out
    try:
        d = yaml.safe_load(txt) or {}
    except yaml.YAMLError as exc:
        out["err"] = f"error parsing config file: yaml: {str(exc).splitlines()[0]}"
        return out
    if not isinstance(d, dict) or d.get("version") != "v1":
        out["err"] = f"error parsing config file: unknown version: {d.get('version') if isinstance(d, dict) else d!r}"
        return out
    mig = str(((d.get("flags") or {}).get("migStrategy")) or "none")
    if mig not in ("none", "single", "mixed"):
        out["err"] = f"unable to validate flags: invalid --mig-strategy option: {mig}"
        return out
    out["mig"] = mig
    for r in ((d.get("sharing") or {}).get("timeSlicing") or {}).get("resources") or []:
        if r.get("name") == "nvidia.com/gpu":
            try:
                rep = int(r.get("replicas"))
            except (TypeError, ValueError):
                out["err"] = "unable to load config: invalid replicas: must be an integer"
                return out
            if rep < 1:
                out["err"] = "unable to load config: replicas must be >= 1"
                return out
            out["replicas"] = rep
    return out


def mig_gpus(S: dict) -> list[dict]:
    return [g for g in S["gpus"] if g["mig_mode"] == "Enabled"]


def apply_plugin_cfg(S: dict, pp: dict) -> None:
    """The plugin process reads its config once, at start."""
    cfg = plugin_cfg(S)
    if not cfg["err"] and cfg["mig"] == "single" and mig_gpus(S) and len(mig_gpus(S)) != len(S["gpus"]):
        cfg["err"] = "error starting plugins: unable to create plugin manager: invalid MIG configuration: strategy 'single' requires every GPU on the node to have MIG enabled (found a mix of MIG and non-MIG devices)"
    if cfg["err"]:
        pp.update(phase="CrashLoopBackOff", ready=False, reason="Error", retry_at=S["clock"] + 300)
        pp["logs"] = ["I1026 14:20:01 main.go:256] Starting FS watcher.", "I1026 14:20:01 main.go:335] Loading configuration.", f"E1026 14:20:01 main.go:123] {cfg['err']}"]
        pp["cfg"] = None
        return
    pp["cfg"] = {"replicas": cfg["replicas"], "mig": cfg["mig"]}
    extra = []
    if cfg["replicas"] > 1:
        extra.append(f"I1026 14:20:02 server.go:151] Time-slicing: nvidia.com/gpu replicated {cfg['replicas']} times")
    if cfg["mig"] != "none":
        extra.append(f"I1026 14:20:02 server.go:151] MIG strategy: {cfg['mig']}")
    pp["logs"] = [ln for ln in pp.get("logs", []) if "Time-slicing" not in ln and "MIG strategy" not in ln] + extra


def alloc_resources(S: dict, capacity: bool = False) -> dict:
    """What the node advertises: extended resources registered by the device plugin as it was configured at its last start.
    A GPU off the bus is unhealthy to the plugin: it stays in the node's capacity and leaves its allocatable."""
    pp = plugin_pod(S)
    if not (pp and pp["phase"] == "Running" and pp["ready"]):
        return {}
    cfg = pp.get("cfg") or {"replicas": 1, "mig": "none"}
    cards = [g for g in S["gpus"] if capacity or not g["off_bus"]]
    migs = [g for g in cards if g["mig_mode"] == "Enabled"]
    res: dict = {}
    if cfg["mig"] == "none" or not migs:
        res["nvidia.com/gpu"] = len(cards) * cfg["replicas"]
    elif cfg["mig"] == "single":
        res["nvidia.com/gpu"] = sum(len(g["gis"]) for g in migs)
    else:
        plain = len(cards) - len(migs)
        res["nvidia.com/gpu"] = plain * cfg["replicas"]
        for g in migs:
            for gi in g["gis"]:
                name = "nvidia.com/mig-" + M.mig_table(g)[gi["profile"]][0]
                res[name] = res.get(name, 0) + 1
    return res


def gpu_health(S: dict) -> str:
    """What is wrong with the node's GPUs, or "" (the node-problem-detector's GpuHealthy condition)."""
    lost = [f"GPU {g['idx']} off the bus" for g in S["gpus"] if g["off_bus"]]
    hot = [f"GPU {g['idx']} at {g['floor_temp']} C" for g in S["gpus"] if not g["off_bus"] and g.get("floor_temp", 0) >= 80]
    return "; ".join(lost + hot)


def gpu_allocatable(S: dict) -> int:
    return alloc_resources(S).get("nvidia.com/gpu", 0)


def pod_gpu_req(p: dict) -> int:
    return sum(int(c.get("gpu", 0)) for c in p["containers"])


def pod_req(p: dict) -> dict:
    out: dict = {}
    g = pod_gpu_req(p)
    if g:
        out["nvidia.com/gpu"] = g
    for c in p["containers"]:
        for k, v in (c.get("mig") or {}).items():
            out[k] = out.get(k, 0) + int(v)
    return out


def assign_devices(S: dict) -> None:
    """Which cards each running pod of the node holds, as the device plugin handed them out."""
    running = [p for p in (S.get("k8s") or {}).get("pods") or [] if p["phase"] == "Running" and pod_gpu_req(p)]
    taken = {i for p in running for i in p.get("devices") or []}
    free = [g["idx"] for g in S.get("gpus") or [] if g["idx"] not in taken and not g["off_bus"]]
    for p in running:
        if "devices" not in p:
            p["devices"], free = free[:pod_gpu_req(p)], free[pod_gpu_req(p):]


def follow_lost_cards(S: dict) -> None:
    """A pod holding a card that failed on the data center floor keeps running as far as Kubernetes is concerned: its
    container dies on its next GPU call and is restarted with back-off, until the card is replaced or the pod is."""
    dead = {g["idx"] for g in S.get("gpus") or [] if "floor_failed" in g}
    for p in S["k8s"]["pods"]:
        hit = bool(dead.intersection(p.get("devices") or [])) and p["phase"] == "Running"
        if hit and not p.get("gpu_lost"):
            p.update(gpu_lost=S["clock"], ready=False, ready_before=p.get("ready", True))
            p["events"] = [*p["events"], ("Warning", "BackOff", f"Back-off restarting failed container in pod {p['name']}")]
        elif not hit and p.get("gpu_lost"):
            p["restarts"] = restarts(S, p)
            p["ready"] = p.pop("ready_before", True)
            p.pop("gpu_lost")


def restarts(S: dict, p: dict) -> int:
    extra = 1 + min(20, (S["clock"] - p["gpu_lost"]) // 300) if p.get("gpu_lost") else 0
    return p.get("restarts", 0) + extra


def gpus_in_use(S: dict) -> int:
    return sum(pod_gpu_req(p) for p in S["k8s"]["pods"] if p["phase"] == "Running" and p.get("node"))


def in_use(S: dict) -> dict:
    out: dict = {}
    for p in S["k8s"]["pods"]:
        if p["phase"] == "Running" and p.get("node"):
            for k, v in pod_req(p).items():
                out[k] = out.get(k, 0) + v
    return out


# ── the company's AI workloads on this node ──────────────────────────────

# (deployment, image, what its log says while it holds its card). Each takes one GPU at a low priority.
COMPANY_NS = "company-ai"
COMPANY = (("support-assistant-batch", "registry.fixitlab.local/ai/support-assistant-batch:v1.4.0",
            "batch queue empty; holding the device, no CUDA context until the next batch"),
           ("doc-embedding-worker", "registry.fixitlab.local/ai/doc-embedding-worker:v0.9.2",
            "waiting for documents; holding the device, no CUDA context until the next batch"))


def _member(S: dict) -> bool:
    k = S.get("k8s") or {}
    return "pods" in k and S["host"]["name"] in k.get("nodes", {})


def _lab_cards(S: dict) -> set[int]:
    """Cards the node's own work holds or is about to: host processes, pods with devices, and the cards the next
    assignment gives to running pods whose devices are not recorded and whose processes do not show them yet."""
    # The node's daemons (DCGM, persistence, fabric manager) open every card without taking one for work.
    procs = [p for p in S.get("procs") or [] if not p.get("daemon")]
    held = {i for p in procs for i in p.get("gpu") or []}
    running = [p for p in S["k8s"]["pods"] if p["phase"] == "Running" and pod_gpu_req(p)]
    held |= {i for p in running for i in p.get("devices") or []}
    waiting = 0
    for pod in (p for p in running if "devices" not in p):
        shown = {i for p in procs if p.get("pod") == pod["name"] for i in p.get("gpu") or []}
        waiting += max(0, pod_gpu_req(pod) - len(shown))
    free = [g["idx"] for g in S.get("gpus") or [] if not g["off_bus"] and g["idx"] not in held]
    return held | set(free[:waiting])


def follow_company(S: dict) -> None:
    """Give each company workload a card the node's own work does not use, highest index first. The node's work comes
    first: a card it takes is given up, and the workload waits until one is free. A workload keeps a card that fails."""
    if not _member(S):
        return
    kept = S.setdefault("company_ai", {})
    mine = _lab_cards(S)
    n = node(S)
    closed = n["unschedulable"] or S.get("powered_off") or untolerated_taint(n.get("taints", []), [])
    cards = {g["idx"]: g for g in S.get("gpus") or []}
    for name, _image, _log in COMPANY:
        row = kept.setdefault(name, {"card": None, "gen": 1})
        if row["card"] in mine:
            row.update(card=None, lost=None)
        if row["card"] is None and not closed and gpu_allocatable(S):
            taken = mine | {r["card"] for r in kept.values()}
            row["card"] = next((i for i in sorted(cards, reverse=True) if i not in taken and not cards[i]["off_bus"]
                                and "floor_failed" not in cards[i] and cards[i].get("mig_mode") != "Enabled"), None)
        card = cards.get(row["card"])
        if card and (card["off_bus"] or "floor_failed" in card):
            row["lost"] = row.get("lost") or S["clock"]
        elif row.get("lost"):
            row["restarts"] = row.get("restarts", 0) + 1 + min(20, (S["clock"] - row.pop("lost")) // 300)


def company_pods(S: dict) -> list[dict]:
    """The company's pods on this node, in the shape of the node's own. They are kept apart from ``S["k8s"]["pods"]``,
    which is the lab's record and what it grades."""
    if not _member(S):
        return []
    follow_company(S)
    out = []
    for name, image, log in COMPANY:
        row = S["company_ai"][name]
        placed, lost = row["card"] is not None, row.get("lost")
        events = [("Normal", "Scheduled", f"Successfully assigned {COMPANY_NS}/{name} to {S['host']['name']}")] if placed else [
            ("Warning", "FailedScheduling", "0/1 nodes are available: no nvidia.com/gpu is free for a low-priority pod.")]
        if lost:
            events.append(("Warning", "BackOff", "Back-off restarting failed container"))
        out.append({"ns": COMPANY_NS, "company": name, "controller": "", "daemonset": "", "kind": "", "reason": "",
                    "name": f"{name}-{M.h('crs', name)[:9]}-{M.h('cp', name, row['gen'])[:5]}",
                    "phase": "Running" if placed else "Pending", "ready": placed and not lost,
                    "restarts": row.get("restarts", 0), "node": S["host"]["name"] if placed else "",
                    "created": S["clock"] - 86400 * 12, "started": S["clock"] - 86400 * 12, "tolerations": [],
                    "devices": [row["card"]] if placed else [], **({"gpu_lost": lost} if lost else {}),
                    "containers": [{"name": name, "image": image, "gpu": 1, "spec": {}}], "events": events,
                    "logs": [log] if placed else []})
    return out


def evict_company(S: dict, pod: dict) -> None:
    """A company pod is deleted or drained: its deployment makes another."""
    row = S["company_ai"][pod["company"]]
    row.update(card=None, lost=None, restarts=0, gen=row["gen"] + 1)


def untolerated_taint(taints: list[str], tolerations: list[dict]) -> str | None:
    for t in taints:
        body, _, effect = t.rpartition(":")
        key, _, val = body.partition("=")
        if effect not in ("NoSchedule", "NoExecute"):
            continue
        ok_ = False
        for tol in tolerations or []:
            if tol.get("effect") and tol["effect"] != effect:
                continue
            if tol.get("operator") == "Exists" and (not tol.get("key") or tol["key"] == key):
                ok_ = True
            elif tol.get("operator", "Equal") == "Equal" and tol.get("key") == key and str(tol.get("value", "")) == val:
                ok_ = True
        if not ok_:
            return f"{{{key}: {val}}}"
    return None


def reconcile(S: dict) -> None:
    k = S["k8s"]
    pp = plugin_pod(S)
    if pp is not None and k.get("ds_present", True):
        rt_ok = S["containerd"]["default"] == "nvidia" and S["containerd"]["nvidia"] and bool(S["drv"]["kmod"]) and S["drv"]["kmod"] == S["drv"]["lib"]
        if rt_ok:
            if pp["phase"] != "Running" and S["clock"] >= pp.get("retry_at", 0):
                pp.update(phase="Running", ready=True, started=S["clock"], reason="")
                pp["logs"] = ["I1026 14:20:01 main.go:256] Starting FS watcher.", "I1026 14:20:01 main.go:263] Starting OS watcher.",
                              "I1026 14:20:01 main.go:278] Starting Plugins.", "I1026 14:20:01 main.go:335] Loading configuration.",
                              f"I1026 14:20:02 server.go:165] Starting GRPC server for 'nvidia.com/gpu'", "I1026 14:20:02 server.go:172] Starting to serve on /var/lib/kubelet/device-plugins/nvidia-gpu.sock",
                              "I1026 14:20:02 server.go:179] Registered device plugin for 'nvidia.com/gpu' with Kubelet"]
                apply_plugin_cfg(S, pp)
        elif pp["phase"] == "Running":
            pp.update(phase="CrashLoopBackOff", ready=False, reason="Error", retry_at=S["clock"] + 300)
        if not rt_ok:
            pp["logs"] = ["I1026 14:20:01 main.go:256] Starting FS watcher.", "I1026 14:20:01 main.go:263] Starting OS watcher.",
                          "I1026 14:20:01 main.go:278] Retreiving plugins.",
                          "W1026 14:20:01 factory.go:31] Failed to initialize NVML: could not load NVML library.",
                          "I1026 14:20:01 factory.go:112] Incompatible strategy detected auto",
                          "I1026 14:20:01 factory.go:113] If this is a GPU node, did you configure the NVIDIA Container Toolkit?",
                          "I1026 14:20:01 factory.go:114] You can check the prerequisites at: https://github.com/NVIDIA/k8s-device-plugin#prerequisites",
                          "I1026 14:20:01 factory.go:115] You can learn how to set the runtime at: https://github.com/NVIDIA/k8s-device-plugin#quick-start",
                          "I1026 14:20:01 factory.go:116] If this is not a GPU node, you should set up a toolkit-free node selector",
                          "E1026 14:20:01 main.go:123] error starting plugins: error creating plugin manager: unable to create plugin manager: platform detection failed"]
            if pp["phase"] != "CrashLoopBackOff":
                pp.update(phase="CrashLoopBackOff", ready=False, reason="Error", retry_at=S["clock"] + 300)
            pp["restarts"] = pp.get("restarts", 0) + (1 if S["clock"] > pp.get("last_restart_inc", 0) + 300 else 0)
            if S["clock"] > pp.get("last_restart_inc", 0) + 300:
                pp["last_restart_inc"] = S["clock"]
    follow_lost_cards(S)
    n = node(S)
    alloc = alloc_resources(S)
    used = in_use(S)
    free = {name: cnt - used.get(name, 0) for name, cnt in alloc.items()}
    for p in k["pods"]:
        if p["phase"] == "Pending" and p.get("controller"):
            need = pod_req(p)
            taint = untolerated_taint(n.get("taints", []), p.get("tolerations") or [])
            short = [name for name, cnt in need.items() if cnt > free.get(name, 0)]
            if n["unschedulable"]:
                p["events"] = [("Warning", "FailedScheduling", f"0/1 nodes are available: 1 node(s) were unschedulable. preemption: 0/1 nodes are available: 1 Preemption is not helpful for scheduling.")]
            elif taint:
                p["events"] = [("Warning", "FailedScheduling", f"0/1 nodes are available: 1 node(s) had untolerated taint {taint}. preemption: 0/1 nodes are available: 1 Preemption is not helpful for scheduling.")]
            elif short:
                p["events"] = [("Warning", "FailedScheduling", "0/1 nodes are available: " + ", ".join(f"1 Insufficient {x}" for x in short) + ". preemption: 0/1 nodes are available: 1 No preemption victims found for incoming pod.")]
            else:
                start_pod(S, p)
                assign_devices(S)
                for name, cnt in need.items():
                    free[name] = free.get(name, 0) - cnt
    for h in k["hpas"].values():
        hpa_eval(S, h)
    follow_company(S)


def start_pod(S: dict, p: dict) -> None:
    p["node"] = S["host"]["name"]
    outcome = p.get("outcome_fn")
    p.pop("outcome_fn", None)
    p["phase"], p["ready"], p["started"], p["events"] = "Running", True, S["clock"], [("Normal", "Scheduled", f"Successfully assigned {p['ns']}/{p['name']} to {S['host']['name']}")]
    if p.get("kind") == "vllm":
        apply_vllm_outcome(S, p)


def deploy_pods(S: dict, name: str) -> list[dict]:
    return [p for p in S["k8s"]["pods"] if p.get("controller") == name]


def hpa_eval(S: dict, h: dict) -> None:
    dep = S["k8s"]["deploys"].get(h["target"])
    if dep is None:
        h["status"] = {"cond": ("AbleToScale", "False", "FailedGetScale", f"the HPA controller was unable to get the target's current scale: deployments.apps \"{h['target']}\" not found"), "replicas": 0, "value": None}
        return
    exposed = adapter_metric_names(S)
    m = h["metric"]
    if m not in exposed:
        h["status"] = {"cond": ("ScalingActive", "False", "FailedGetPodsMetric", f"the HPA was unable to compute the replica count: unable to get metric {m}: unable to fetch metrics from custom metrics API: the server could not find the metric {m} for pods"),
                       "replicas": dep["replicas"], "value": None}
        return
    load = S["serving"].get("load_util", 0)
    cur = dep["replicas"]
    value = load if cur else 0
    want = max(h["min"], min(h["max"], -(-cur * value // h["target_value"]) if value else h["min"]))
    h["status"] = {"cond": ("ScalingActive", "True", "ValidMetricFound", f"the HPA was able to successfully calculate a replica count from pods metric {m}"), "replicas": cur, "value": value, "desired": want}
    if want != cur and S["serving"].get("autoscale_apply"):
        set_replicas(S, dep, want)
        h["status"]["replicas"] = want


def set_replicas(S: dict, dep: dict, n: int) -> None:
    pods = deploy_pods(S, dep["name"])
    if n > len(pods):
        for i in range(n - len(pods)):
            new_pod_from_deploy(S, dep)
    else:
        for p in pods[n:]:
            S["k8s"]["pods"].remove(p)
    dep["replicas"] = n


def adapter_rules(S: dict) -> dict[str, str]:
    """exposed custom-metric name -> source series, from the adapter config loaded at its last (re)start."""
    import yaml
    try:
        cfg = yaml.safe_load(S["prom"].get("adapter_loaded") or "") or {}
    except yaml.YAMLError:
        return {}
    out = {}
    for rule in cfg.get("rules") or []:
        sq = str(rule.get("seriesQuery", ""))
        series = re.match(r"\s*([A-Za-z_:][\w:]*)", sq)
        series = series.group(1) if series else sq
        name = (rule.get("name") or {}).get("as") or series
        out[name] = series
    return out


def adapter_metric_names(S: dict) -> set[str]:
    return set(adapter_rules(S))


def new_pod_from_deploy(S: dict, dep: dict) -> dict:
    spec = dep["spec"]
    i = len(deploy_pods(S, dep["name"]))
    pname = f"{dep['name']}-{M.h('rs', dep['name'], dep.get('gen', 1))[:9]}-{M.h('p', dep['name'], i, S['clock'])[:5]}"
    c0 = spec["containers"][0]
    res = ((c0.get("resources") or {}).get("limits") or {})
    p = {"ns": dep["ns"], "name": pname, "phase": "Pending", "ready": False, "restarts": 0, "controller": dep["name"], "node": "", "created": S["clock"],
         "started": 0, "containers": [{"name": c0["name"], "image": c0.get("image", ""), "gpu": int(res.get("nvidia.com/gpu", 0)), "spec": c0,
                                       "mig": {k: int(v) for k, v in res.items() if str(k).startswith("nvidia.com/mig-")}}],
         "events": [], "logs": [], "kind": dep.get("kind", ""), "reason": "", "tolerations": list(spec.get("tolerations") or [])}
    S["k8s"]["pods"].append(p)
    return p


def apply_vllm_outcome(S: dict, p: dict) -> None:
    """Start the vLLM engine of a pod in the model and decide what the kubelet's probes do to it."""
    c = p["containers"][0]["spec"]
    args = [str(a) for a in (c.get("command") or [])[1:] + [str(a) for a in (c.get("args") or [])]]
    cmdline = [str(x) for x in (c.get("command") or [])] + [str(a) for a in (c.get("args") or [])]
    if cmdline and cmdline[0] == "vllm":
        cmdline = cmdline[1:]
    envd = {e["name"]: e.get("value", "") for e in (c.get("env") or []) if isinstance(e, dict)}
    cfg, err = serving.parse_vllm_args(cmdline)
    sec = (S["k8s"]["deploys"].get(p["controller"], {}).get("spec") or {}).get("securityContext") or {}
    cfg.user = str(sec.get("runAsUser", "root")) if sec.get("runAsUser") not in (None, 0) else "root"
    cfg.visible = list(range(int((c.get("resources") or {}).get("limits", {}).get("nvidia.com/gpu", 1))))
    cfg.hf_token = bool(envd.get("HF_TOKEN"))
    if cfg.user not in ("root",):
        cfg.user = "app" if cfg.user.isdigit() and int(cfg.user) != 0 else cfg.user
        S["serving"]["uid_names"] = {"1000": "app"}
    if err:
        res = {"ok": False, "logs": [err]}
    else:
        res = serving.evaluate_vllm(S, cfg)
    p["logs"] = res["logs"]
    if not res["ok"]:
        p.update(phase="CrashLoopBackOff", ready=False, reason="Error", restarts=p.get("restarts", 0) + 3)
        p["events"].append(("Warning", "BackOff", f"Back-off restarting failed container {c['name']} in pod {p['name']}"))
        return
    load_s = res["load_s"]
    p["load_s"] = load_s
    lp, rp, sp = c.get("livenessProbe"), c.get("readinessProbe"), c.get("startupProbe")
    path = lambda pr: ((pr or {}).get("httpGet") or {}).get("path", "")  # noqa: E731
    killed = None
    if sp:
        window = int(sp.get("initialDelaySeconds", 0)) + int(sp.get("periodSeconds", 10)) * int(sp.get("failureThreshold", 3))
        if window < load_s:
            killed = ("Startup", window)
    elif lp:
        window = int(lp.get("initialDelaySeconds", 0)) + int(lp.get("periodSeconds", 10)) * int(lp.get("failureThreshold", 3))
        if window < load_s:
            killed = ("Liveness", window)
    if killed:
        kind, window = killed
        p.update(phase="CrashLoopBackOff", ready=False, reason="Error", restarts=p.get("restarts", 0) + 4)
        p["events"] += [("Warning", "Unhealthy", f"{kind} probe failed: Get \"http://10.244.0.17:{cfg.port}{path(sp or lp) or '/health'}\": dial tcp 10.244.0.17:{cfg.port}: connect: connection refused"),
                        ("Normal", "Killing", f"Container {c['name']} failed {kind.lower()} probe, will be restarted")]
        p["logs"] = res["logs"][:3] + [f"(engine was still loading weights after {window}s; the kubelet restarted the container at that point; this load needs about {load_s}s)"]
        return
    if rp and path(rp) not in ("/health", "/v1/models", "/ping"):
        p.update(ready=False)
        p["events"].append(("Warning", "Unhealthy", f"Readiness probe failed: HTTP probe failed with statuscode: 404"))
        return
    p["events"].append(("Normal", "Started", f"Started container {c['name']}"))
    p["engine"] = {"kv_tokens": res["kv_tokens"], "mem": res["mem_per_gpu"]}


def build_k8s(S: dict) -> None:
    S["k8s"]["nodes"] = {S["host"]["name"]: {"labels": {"kubernetes.io/hostname": S["host"]["name"], "nvidia.com/gpu.present": "true"}, "unschedulable": False, "taints": [], "created": S["clock"] - 86400 * 40}}
    S["k8s"]["pods"] = [{"ns": "kube-system", "name": "nvidia-device-plugin-daemonset-" + M.h("dp", S["seed"])[:5], "phase": "Running", "ready": True, "restarts": 0,
                         "controller": "", "daemonset": "nvidia-device-plugin-daemonset", "node": S["host"]["name"], "created": S["clock"] - 86400 * 30, "started": S["clock"] - 86400 * 30,
                         "containers": [{"name": "nvidia-device-plugin-ctr", "image": "nvcr.io/nvidia/k8s-device-plugin:v0.14.5", "gpu": 0, "spec": {}}], "events": [], "logs": [], "reason": "", "kind": ""}]
    S["k8s"]["ds_present"] = True


def selector_ns(args: list[str]) -> tuple[str, bool, list[str]]:
    ns, allns, rest, i = "default", False, [], 0
    while i < len(args):
        a = args[i]
        if a in ("-n", "--namespace") and i + 1 < len(args):
            ns, i = args[i + 1], i + 1
        elif a.startswith("--namespace="):
            ns = a.split("=", 1)[1]
        elif a in ("-A", "--all-namespaces"):
            allns = True
        else:
            rest.append(a)
        i += 1
    return ns, allns, rest


def pod_status(p: dict) -> str:
    if p["phase"] == "Running" and not p["ready"] and p.get("reason") == "" and not p.get("gpu_lost"):
        return "Running"
    return "CrashLoopBackOff" if p["phase"] == "CrashLoopBackOff" or p.get("gpu_lost") else p["phase"]


def kubectl(S: dict, args: list[str]) -> R:
    reconcile(S)
    k = S["k8s"]
    ns, allns, rest = selector_ns(args)
    if not rest:
        return fail("kubectl controls the Kubernetes cluster manager.\nthis lab supports: get describe logs delete cordon uncordon drain rollout apply label annotate top")
    verb, rest = rest[0], rest[1:]
    out_fmt = next((rest[i + 1] for i, a in enumerate(rest) if a == "-o" and i + 1 < len(rest)), next((a.split("=", 1)[1] for a in rest if a.startswith("--output=")), ""))
    pos = [a for i, a in enumerate(rest) if not a.startswith("-") and not (i > 0 and rest[i - 1] in ("-o", "--tail", "-c", "-f", "--timeout"))]
    n = node(S)
    every = [*k["pods"], *company_pods(S)]
    if verb == "get":
        kind = pos[0].split("/")[0] if pos else ""
        kind = {"no": "nodes", "node": "nodes", "po": "pods", "pod": "pods", "ds": "daemonsets", "daemonset": "daemonsets", "deploy": "deployments", "deployment": "deployments", "hpa": "hpa", "horizontalpodautoscaler": "hpa", "horizontalpodautoscalers": "hpa"}.get(kind, kind)
        name = pos[1] if len(pos) > 1 else (pos[0].split("/")[1] if pos and "/" in pos[0] else "")
        if kind == "nodes":
            M.note(S, "k8s-get-nodes")
            if out_fmt.startswith("jsonpath") or out_fmt == "json" or out_fmt.startswith("custom"):
                return ok(node_json(S, out_fmt))
            st = "Ready,SchedulingDisabled" if n["unschedulable"] else "Ready"
            return ok("NAME           STATUS   ROLES           AGE   VERSION\n" + f"{S['host']['name']:<14} {st:<8} <none>          {age(S, n['created'])}   v1.29.4")
        if kind == "pods":
            pods = [p for p in every if (allns or p["ns"] == ns) and (not name or p["name"] == name)]
            if name and not pods:
                return fail(f"Error from server (NotFound): pods \"{name}\" not found", 1)
            rows = ["NAMESPACE   " if allns else ""]
            hdr = ("NAMESPACE        " if allns else "") + "NAME                                     READY   STATUS             RESTARTS   AGE"
            rows = [hdr]
            for p in pods:
                rows.append((f"{p['ns']:<16} " if allns else "") + f"{p['name']:<40} {'1/1' if p['ready'] else '0/1'}     {pod_status(p):<18} {restarts(S, p):<10} {age(S, p['created'])}")
            M.note(S, "k8s-get-pods")
            return ok("\n".join(rows))
        if kind == "daemonsets":
            pp = plugin_pod(S)
            rdy = 1 if pp and pp["ready"] else 0
            return ok("NAMESPACE     NAME                             DESIRED   CURRENT   READY   UP-TO-DATE   AVAILABLE   AGE\n" + f"kube-system   nvidia-device-plugin-daemonset   1         1         {rdy}       1            {rdy}           30d")
        if kind == "deployments":
            rows = ["NAME               READY   UP-TO-DATE   AVAILABLE   AGE"]
            for d in k["deploys"].values():
                if allns or d["ns"] == ns:
                    r = sum(1 for p in deploy_pods(S, d["name"]) if p["ready"])
                    rows.append(f"{d['name']:<18} {r}/{d['replicas']}     {d['replicas']}            {r}           {age(S, d['created'])}")
            return ok("\n".join(rows))
        if kind == "hpa":
            rows = ["NAME       REFERENCE             TARGETS        MINPODS   MAXPODS   REPLICAS   AGE"]
            for h in k["hpas"].values():
                st = h.get("status") or {}
                tgt = f"{st.get('value')}/{h['target_value']}" if st.get("value") is not None else f"<unknown>/{h['target_value']}"
                rows.append(f"{h['name']:<10} Deployment/{h['target']:<9} {tgt:<14} {h['min']:<9} {h['max']:<9} {st.get('replicas', 0):<10} {age(S, h['created'])}")
            M.note(S, "k8s-get-hpa")
            return ok("\n".join(rows))
        if kind == "events":
            rows = [f"{e[0]}   {e[1]}   {e[2]}" for p in every for e in p["events"]]
            if gpu_health(S):
                rows.insert(0, f"Warning   GpuHardwareFault   node/{S['host']['name']}: {gpu_health(S)}")
            return ok("\n".join(rows) or "No resources found in default namespace.")
        return fail(f"error: the server doesn't have a resource type \"{pos[0] if pos else ''}\"", 1)
    if verb == "describe":
        kind = (pos[0] if pos else "").split("/")[0]
        name = pos[1] if len(pos) > 1 else (pos[0].split("/")[1] if pos and "/" in pos[0] else "")
        if kind in ("node", "nodes", "no"):
            M.note(S, "k8s-describe-node")
            return ok(describe_node(S, name))
        if kind in ("pod", "pods", "po"):
            p = next((p for p in every if p["name"] == name or (name and p["name"].startswith(name))), None)
            if p is None:
                return fail(f"Error from server (NotFound): pods \"{name}\" not found", 1)
            M.note(S, "k8s-describe-pod", p["name"])
            return ok(describe_pod(S, p))
        if kind == "hpa":
            h = k["hpas"].get(name) or next(iter(k["hpas"].values()), None)
            if h is None:
                return fail(f"Error from server (NotFound): horizontalpodautoscalers.autoscaling \"{name}\" not found", 1)
            st = h.get("status") or {}
            c = st.get("cond", ("", "", "", ""))
            M.note(S, "k8s-describe-hpa")
            return ok(f"Name:                     {h['name']}\nNamespace:                {h['ns']}\nReference:                Deployment/{h['target']}\nMetrics:                  ( current / target )\n  \"{h['metric']}\" on pods:  {st.get('value') if st.get('value') is not None else '<unknown>'} / {h['target_value']}\nMin replicas:             {h['min']}\nMax replicas:             {h['max']}\nConditions:\n  Type            Status  Reason                 Message\n  ----            ------  ------                 -------\n  {c[0]:<15} {c[1]:<7} {c[2]:<22} {c[3]}\n")
        return fail("error: you must specify the type of resource to describe (node, pod, hpa)", 1)
    if verb == "logs":
        name = pos[0].split("/")[-1] if pos else ""
        p = next((p for p in every if p["name"] == name or (name and p["name"].startswith(name))), None)
        if p is None:
            return fail(f"Error from server (NotFound): pods \"{name}\" not found", 1)
        M.note(S, "k8s-logs", p["name"])
        return ok("\n".join(p["logs"]) or "")
    if verb == "delete":
        kind = (pos[0] if pos else "").split("/")[0]
        name = pos[1] if len(pos) > 1 else (pos[0].split("/")[1] if pos and "/" in pos[0] else "")
        if kind in ("pod", "pods", "po"):
            p = next((p for p in every if p["name"] == name and (allns or p["ns"] == ns)), None)
            if p is not None and p.get("company"):
                evict_company(S, p)
                reconcile(S)
                return ok(f"pod \"{p['name']}\" deleted")
            if p is None:
                return fail(f"Error from server (NotFound): pods \"{name}\" not found", 1)
            k["pods"].remove(p)
            if p.get("daemonset"):
                np_ = dict(p, name=p["name"][:-5] + M.h("dp2", S["clock"])[:5], phase="Running", ready=True, restarts=0, created=S["clock"], retry_at=0)
                k["pods"].append(np_)
                if np_["daemonset"] == "nvidia-device-plugin-daemonset":
                    rt_ok = S["containerd"]["default"] == "nvidia" and S["containerd"]["nvidia"] and bool(S["drv"]["kmod"]) and S["drv"]["kmod"] == S["drv"]["lib"]
                    if rt_ok:
                        apply_plugin_cfg(S, np_)
            elif p.get("controller") and p["controller"] in k["deploys"]:
                new_pod_from_deploy(S, k["deploys"][p["controller"]])
            M.note(S, "k8s-delete-pod", p["name"])
            reconcile(S)
            return ok(f"pod \"{p['name']}\" deleted")
        return fail("error: this lab supports 'kubectl delete pod <name> -n <ns>'", 1)
    if verb in ("cordon", "uncordon"):
        n["unschedulable"] = verb == "cordon"
        M.note(S, f"k8s-{verb}", pos[0] if pos else "")
        return ok(f"node/{pos[0] if pos else S['host']['name']} {'cordoned' if verb == 'cordon' else 'uncordoned'}")
    if verb == "drain":
        n["unschedulable"] = True
        out = [f"node/{S['host']['name']} cordoned"]
        for p in list(k["pods"]):
            if p.get("daemonset") or p["ns"] == "kube-system":
                continue
            if "--force" not in rest and not p.get("controller"):
                return fail(f"error: cannot delete Pods declare no controller (use --force to override): {p['ns']}/{p['name']}", 1)
            k["pods"].remove(p)
            out.append(f"evicting pod {p['ns']}/{p['name']}")
            out.append(f"pod/{p['name']} evicted")
            for pr in [q for q in S["procs"] if q.get("pod") == p["name"]]:
                S["procs"].remove(pr)
                S.setdefault("evicted", []).append({"pod": p["name"], "prod": bool(pr.get("prod"))})
            if p.get("controller") and p["controller"] in k["deploys"]:
                new_pod_from_deploy(S, k["deploys"][p["controller"]])
        for p in every:
            if p.get("company") and p["node"]:
                evict_company(S, p)
                out += [f"evicting pod {p['ns']}/{p['name']}", f"pod/{p['name']} evicted"]
        out.append(f"node/{S['host']['name']} drained")
        M.note(S, "k8s-drain")
        reconcile(S)
        return ok("\n".join(out))
    if verb == "rollout":
        if pos[:1] == ["restart"] and len(pos) > 1:
            tgt = pos[1]
            if tgt.startswith("ds") or "device-plugin" in tgt:
                pp = plugin_pod(S)
                if pp:
                    pp.update(retry_at=0, created=S["clock"], restarts=0, phase="Pending", ready=False)
                    pp["phase"] = "CrashLoopBackOff"
                reconcile(S)
                M.note(S, "k8s-rollout-restart", tgt)
                return ok(f"{tgt if '/' in tgt else 'daemonset.apps/' + tgt} restarted")
            if "prometheus-adapter" in tgt:
                S["prom"]["adapter_loaded"] = (S["fs"].get("/etc/prometheus-adapter/config.yaml") or {"c": ""})["c"]
                M.note(S, "k8s-rollout-restart", tgt)
                return ok(f"deployment.apps/prometheus-adapter restarted")
            name = tgt.split("/")[-1]
            dep = k["deploys"].get(name)
            if dep:
                for p in deploy_pods(S, name):
                    k["pods"].remove(p)
                dep["gen"] = dep.get("gen", 1) + 1
                for _ in range(dep["replicas"]):
                    new_pod_from_deploy(S, dep)
                reconcile(S)
                return ok(f"deployment.apps/{name} restarted")
        return fail("error: this lab supports 'kubectl rollout restart ds|deploy/<name>'", 1)
    if verb == "apply":
        path = next((rest[i + 1] for i, a in enumerate(rest) if a == "-f" and i + 1 < len(rest)), "")
        return apply_manifest(S, path)
    if verb in ("label", "annotate"):
        if len(pos) >= 3 and pos[0] in ("node", "nodes"):
            for kv in pos[2:]:
                kk, _, v = kv.partition("=")
                n["labels" if verb == "label" else "annotations"] = n.get("labels" if verb == "label" else "annotations", {})
                n["labels" if verb == "label" else "annotations"][kk] = v
            M.note(S, f"k8s-{verb}", pos[1])
            return ok(f"node/{pos[1]} {verb}ed")
        return fail("error: this lab supports 'kubectl label node <name> k=v'", 1)
    if verb == "taint":
        if len(pos) < 3 or pos[0] not in ("node", "nodes"):
            return fail("error: this lab supports 'kubectl taint nodes <name> key=value:Effect' (add a trailing - to remove)", 1)
        for spec in pos[2:]:
            if spec.endswith("-"):
                spec0 = spec[:-1]
                key = spec0.split("=")[0].split(":")[0]
                before = len(n["taints"])
                n["taints"] = [t for t in n["taints"] if t.split("=")[0].split(":")[0] != key or (":" in spec0 and not t.endswith(spec0.rsplit(":", 1)[1]))]
                if len(n["taints"]) == before:
                    return fail(f"error: taint \"{spec0}\" not found", 1)
                M.note(S, "k8s-untaint", key)
                reconcile(S)
                return ok(f"node/{pos[1]} untainted")
            if ":" not in spec or spec.rsplit(":", 1)[1] not in ("NoSchedule", "PreferNoSchedule", "NoExecute"):
                return fail("error: invalid taint effect, unsupported effect (must be NoSchedule, PreferNoSchedule or NoExecute)", 1)
            if spec in n["taints"]:
                return fail(f"error: node {pos[1]} already has {spec.split('=')[0]} taint(s) with same effect(s) and --overwrite is false", 1)
            n["taints"].append(spec)
            M.note(S, "k8s-taint", spec)
        return ok(f"node/{pos[1]} tainted")
    if verb == "patch":
        return k8s_patch(S, pos, rest)
    if verb == "top":
        return fail("error: Metrics API not available in this lab", 1)
    return fail(f"error: unknown command \"{verb}\" for \"kubectl\"", 1)


def node_json(S: dict, fmt: str) -> str:
    n = node(S)
    alloc = {"cpu": "126", "memory": "2051022Mi", "pods": "110"}
    capacity = {**alloc, **{k: str(v) for k, v in alloc_resources(S, capacity=True).items()}}
    alloc.update({k: str(v) for k, v in alloc_resources(S).items()})
    if fmt.startswith("jsonpath"):
        if "allocatable" in fmt or "capacity" in fmt:
            want = alloc if "allocatable" in fmt else capacity
            if "{.status.allocatable}" in fmt or "{.status.capacity}" in fmt:
                return json.dumps(want).replace('"', "'")
            key = next((k for k in want if k.replace(".", "\\.") in fmt or k in fmt), None)
            return str(want.get(key, "")) if key else str(want.get("nvidia.com/gpu", ""))
        if "taints" in fmt:
            return ",".join(n.get("taints", []))
        return ""
    status = {"allocatable": alloc, "capacity": capacity}
    if gpu_health(S):
        status["conditions"] = [{"type": "GpuHealthy", "status": "False", "reason": "HardwareFault", "message": gpu_health(S)}]
    return json.dumps({"metadata": {"name": S["host"]["name"], "labels": n["labels"]}, "spec": {"unschedulable": n["unschedulable"]}, "status": status}, indent=2)


def describe_node(S: dict, name: str) -> str:
    n = node(S)
    res = alloc_resources(S)
    head = "  cpu:                128\n  memory:             2113690Mi\n  pods:               110"
    cap = head + "".join(f"\n  {k + ':':<19} {v}" for k, v in alloc_resources(S, capacity=True).items())
    allocatable = head + "".join(f"\n  {k + ':':<19} {v}" for k, v in res.items())
    health = gpu_health(S)
    condition = f"\nConditions:\n  Type         Status  Reason         Message\n  GpuHealthy   False   HardwareFault  {health}" if health else ""
    theirs = [p for p in company_pods(S) if p["node"]]
    use = in_use(S)
    if theirs and "nvidia.com/gpu" in res:
        use["nvidia.com/gpu"] = use.get("nvidia.com/gpu", 0) + len(theirs)
    alloc_res = ("  Resource           Requests     Limits\n  --------           --------     ------\n  cpu                1200m (0%)   0 (0%)\n  memory             840Mi (0%)   0 (0%)"
                 + "".join(f"\n  {k:<18} {use.get(k, 0)}            {use.get(k, 0)}" for k in res))
    taints = ", ".join(n["taints"]) or "<none>"
    return (f"Name:               {S['host']['name']}\nRoles:              <none>\nLabels:             " + "\n                    ".join(f"{k}={v}" for k, v in n["labels"].items())
            + f"\nTaints:             {taints}\nUnschedulable:      {'true' if n['unschedulable'] else 'false'}{condition}\nCapacity:\n{cap}\nAllocatable:\n{allocatable}\nNon-terminated Pods:          ({sum(1 for p in [*S['k8s']['pods'], *theirs] if p['phase'] == 'Running')} in total)\nAllocated resources:\n{alloc_res}\n")


def describe_pod(S: dict, p: dict) -> str:
    c0 = p["containers"][0]
    spec = c0.get("spec") or {}
    lines = [f"Name:             {p['name']}", f"Namespace:        {p['ns']}", f"Node:             {p.get('node') or '<none>'}", f"Status:           {p['phase'] if p['phase'] != 'CrashLoopBackOff' else 'Running'}",
             "Containers:", f"  {c0['name']}:", f"    Image:          {c0['image']}",
             f"    State:          {'Running' if p['phase'] == 'Running' and not p.get('gpu_lost') else 'Waiting'}"
             + ("\n      Reason:       CrashLoopBackOff" if pod_status(p) == "CrashLoopBackOff" else "")
             + ("\n    Last State:     Terminated\n      Reason:       Error\n      Exit Code:    139" if p.get("gpu_lost") else ""),
             f"    Ready:          {str(p['ready']).title()}", f"    Restart Count:  {restarts(S, p)}"]
    if c0.get("gpu") or c0.get("mig"):
        req = dict(({"nvidia.com/gpu": c0["gpu"]} if c0.get("gpu") else {}), **(c0.get("mig") or {}))
        lines += ["    Limits:"] + [f"      {k}:  {v}" for k, v in req.items()] + ["    Requests:"] + [f"      {k}:  {v}" for k, v in req.items()]
    tol = p.get("tolerations") or []
    if tol:
        lines.append("Tolerations:  " + "; ".join(f"{t.get('key', '')}{'=' + str(t['value']) if t.get('value') else ''}:{t.get('effect', '')} op={t.get('operator', 'Equal')}" for t in tol))
    for key, label in (("livenessProbe", "Liveness"), ("readinessProbe", "Readiness"), ("startupProbe", "Startup")):
        pr = spec.get(key)
        if pr:
            hg = pr.get("httpGet", {})
            lines.append(f"    {label}:  http-get http://:{hg.get('port', 8000)}{hg.get('path', '/')} delay={pr.get('initialDelaySeconds', 0)}s timeout={pr.get('timeoutSeconds', 1)}s period={pr.get('periodSeconds', 10)}s #success=1 #failure={pr.get('failureThreshold', 3)}")
    lines += ["Events:", "  Type     Reason     Message", "  ----     ------     -------"]
    lines += [f"  {t:<8} {r:<10} {m}" for t, r, m in p["events"]]
    if not p["events"]:
        lines.append("  <none>")
    return "\n".join(lines) + "\n"


def _merge(dst, patch):
    if isinstance(dst, dict) and isinstance(patch, dict):
        for k, v in patch.items():
            if v is None:
                dst.pop(k, None)
            elif k == "containers" and isinstance(v, list) and isinstance(dst.get(k), list):
                for pc in v:
                    cur = next((c for c in dst[k] if c.get("name") == pc.get("name")), None)
                    if cur is None:
                        dst[k].append(pc)
                    else:
                        _merge(cur, pc)
            elif k in dst and isinstance(dst[k], dict) and isinstance(v, dict):
                _merge(dst[k], v)
            else:
                dst[k] = v
    return dst


def k8s_patch(S: dict, pos: list[str], rest: list[str]) -> R:
    k = S["k8s"]
    kind = (pos[0] if pos else "").split("/")[0]
    if kind not in ("deployment", "deployments", "deploy"):
        return fail("error: this lab supports 'kubectl patch deployment <name> -p <json merge patch>'", 1)
    name = pos[1] if len(pos) > 1 else ""
    dep = k["deploys"].get(name)
    if dep is None:
        return fail(f"Error from server (NotFound): deployments.apps \"{name}\" not found", 1)
    raw = next((rest[i + 1] for i, a in enumerate(rest) if a in ("-p", "--patch") and i + 1 < len(rest)), None)
    if raw is None:
        return fail("error: must specify --patch or --patch-file containing the patch to apply", 1)
    try:
        patch = json.loads(raw)
    except ValueError as exc:
        return fail(f"error: unable to parse \"{raw[:40]}\": {exc}", 1)
    tpl = ((patch.get("spec") or {}).get("template") or {}).get("spec")
    if "replicas" in (patch.get("spec") or {}):
        dep["replicas"] = int(patch["spec"]["replicas"])
    if isinstance(tpl, dict):
        _merge(dep["spec"], tpl)
        dep["gen"] = dep.get("gen", 1) + 1
    for p in deploy_pods(S, name):
        k["pods"].remove(p)
    for _ in range(dep["replicas"]):
        new_pod_from_deploy(S, dep)
    M.note(S, "k8s-patch", name)
    reconcile(S)
    return ok(f"deployment.apps/{name} patched")


def apply_manifest(S: dict, path: str) -> R:
    import yaml
    txt = sh.read_file(S, path)
    if txt is None:
        return fail(f"error: the path \"{path}\" does not exist", 1)
    try:
        docs = [d for d in yaml.safe_load_all(txt) if d]
    except yaml.YAMLError as exc:
        return fail(f"error: error parsing {path}: {str(exc).splitlines()[0]}", 1)
    out = []
    k = S["k8s"]
    for d in docs:
        kind, meta = d.get("kind"), d.get("metadata") or {}
        name, ns = meta.get("name", ""), meta.get("namespace", "default")
        if kind == "Deployment":
            tpl = ((d.get("spec") or {}).get("template") or {}).get("spec") or {}
            if not tpl.get("containers"):
                return fail("error: error validating data: ValidationError(Deployment.spec.template.spec): missing required field \"containers\"", 1)
            old = k["deploys"].get(name)
            dep = {"name": name, "ns": ns, "replicas": int((d.get("spec") or {}).get("replicas", 1)), "spec": tpl, "created": old["created"] if old else S["clock"],
                   "gen": (old.get("gen", 1) + 1) if old else 1, "kind": "vllm" if "vllm" in json.dumps(tpl) else ""}
            k["deploys"][name] = dep
            for p in deploy_pods(S, name):
                k["pods"].remove(p)
            for _ in range(dep["replicas"]):
                new_pod_from_deploy(S, dep)
            out.append(f"deployment.apps/{name} {'configured' if old else 'created'}")
            M.note(S, "k8s-apply", name)
        elif kind == "HorizontalPodAutoscaler":
            spec = d.get("spec") or {}
            mt = (spec.get("metrics") or [{}])[0]
            pods = mt.get("pods") or {}
            mname = (pods.get("metric") or {}).get("name", "")
            tgt = pods.get("target") or {}
            tv = int(str(tgt.get("averageValue", tgt.get("value", 1))).rstrip("m") or 1)
            if mt.get("type") not in ("Pods", "Object", "External", "Resource", None) or not mname and mt.get("type") == "Pods":
                return fail("error: HPA metric spec invalid", 1)
            k["hpas"][name] = {"name": name, "ns": ns, "target": (spec.get("scaleTargetRef") or {}).get("name", ""), "min": int(spec.get("minReplicas", 1)),
                               "max": int(spec.get("maxReplicas", 1)), "metric": mname, "target_value": tv, "created": S["clock"], "status": None}
            out.append(f"horizontalpodautoscaler.autoscaling/{name} configured")
            M.note(S, "k8s-apply", name)
        else:
            out.append(f"{(kind or 'object').lower()}/{name} configured")
    reconcile(S)
    return ok("\n".join(out))


cmd("kubectl")(lambda S, args, stdin, env: kubectl(S, args))

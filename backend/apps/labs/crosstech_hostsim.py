"""GPU driver, container runtime and image build commands for the Linux side of cross-technology labs.

Active only in sessions whose lab seeded `lx(state)["xgpu"]` / `["xdocker"]`; every other session keeps the handler it had.
The state lives in `lx(state)` and the virtual filesystem, so it survives the engine snapshot.
"""
from __future__ import annotations

import json
import posixpath
import re

from .provisioner.simulation import linux_world, lw_sys
from .provisioner.simulation.lw_core import CmdOut, lx, ok

GPU_MODULES = ("nvidia", "amdgpu", "nouveau")
DAEMON_JSON = "/etc/docker/daemon.json"


def seed_gpu(state, vendor: str, *, driver: str, runtime: str, loaded: tuple = (), count: int = 4, model: str = "") -> None:
    """`runtime` is the newest CUDA version the NVIDIA driver supports, or the ROCm release of the AMD kernel driver."""
    lx(state)["xgpu"] = {"vendor": vendor, "driver": driver, "runtime": runtime, "loaded": list(loaded), "count": count,
                         "model": model or ("NVIDIA H100 80GB HBM3" if vendor == "nvidia" else "AMD Instinct MI300X")}


def seed_docker(state, images: dict) -> None:
    """`images`: ref -> {"cuda": "12.4"} / {"rocm": "6.2"} / {} for images the registry can serve."""
    lx(state)["xdocker"] = {"catalog": images, "local": {}, "containers": {}, "pushed": []}


def gpu(state) -> dict:
    return lx(state).get("xgpu") or {}


def docker(state) -> dict:
    return lx(state).get("xdocker") or {}


def blacklisted(state, module: str) -> bool:
    for path, node in state.vfs.items():
        if path.startswith("/etc/modprobe.d/") and isinstance(node, dict):
            if re.search(rf"^\s*blacklist\s+{module}\s*$", state.read_file(path) or "", re.M):
                return True
    return False


def in_group(state, user: str, group: str) -> bool:
    u, g = state.users.get(user), state.groups.get(group)
    return bool(u and g and (u.uid in g[1:] or getattr(u, "gid", None) == g[0]))


def daemon_runtimes(state) -> list:
    """Runtimes dockerd loaded at its last (re)start."""
    try:
        cfg = json.loads(lx(state).get("dockerd_cfg") or "{}")
        return sorted(cfg.get("runtimes") or {})
    except ValueError:
        return []


def _docker_hook(state, shell):
    if "xdocker" not in lx(state):
        return None
    text = state.read_file(DAEMON_JSON) or "{}"
    try:
        json.loads(text)
    except ValueError as exc:
        return {"status": "1/FAILURE", "ident": "dockerd", "journal": [f"unable to configure the Docker daemon with file {DAEMON_JSON}: {exc}"]}
    lx(state)["dockerd_cfg"] = text
    return None


# --------------------------------------------------------------------------- kernel modules

def cmd_lsmod(shell, args):
    g = gpu(shell.state)
    if not g:
        return None
    rows = ["Module                  Size  Used by", "xfs                  2166784  1", "overlay               172032  0"]
    rows += [f"{m:<20} {9_437_184 if m != 'nouveau' else 2_359_296:>8}  0" for m in g["loaded"]]
    return ok("\n".join(rows))


def cmd_modprobe(shell, args):
    state = shell.state
    g = gpu(state)
    names = [a for a in args if not a.startswith("-")]
    if not g or not names or names[0] not in GPU_MODULES:
        return None
    name = names[0]
    if "-r" in args or "--remove" in args:
        if name in g["loaded"]:
            g["loaded"].remove(name)
        return ok("")
    wanted = {"nvidia": "nvidia", "amd": "amdgpu"}[g["vendor"]]
    if name in ("nvidia", "amdgpu") and name != wanted:
        return CmdOut(f"modprobe: ERROR: could not insert '{name}': No such device", 1)
    if name == "nvidia" and "nouveau" in g["loaded"]:
        return CmdOut("modprobe: ERROR: could not insert 'nvidia': No such device (the GPUs are claimed by nouveau)", 1)
    if name not in g["loaded"]:
        g["loaded"].append(name)
    return ok("")


def cmd_rmmod(shell, args):
    return cmd_modprobe(shell, ["-r", *args])


# --------------------------------------------------------------------------- GPU tools

def cmd_nvidia_smi(shell, args):
    g = gpu(shell.state)
    if g.get("vendor") != "nvidia":
        return None
    if "nvidia" not in g["loaded"]:
        return CmdOut("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver. Make sure that the latest "
                      "NVIDIA driver is installed and running.", 9)
    head = f"| NVIDIA-SMI {g['driver']:<10}     Driver Version: {g['driver']:<10}     CUDA Version: {g['runtime']:<6}|"
    rows = [f"| {i}  {g['model']:<28} | 00000000:{0x1a + i:02X}:00.0 Off |   0 MiB / 81559 MiB |  0% |" for i in range(g["count"])]
    return ok("\n".join(["+" + "-" * 78 + "+", head, "+" + "-" * 78 + "+", *rows, "+" + "-" * 78 + "+"]))


def _amd_refusal(state):
    g = gpu(state)
    if "amdgpu" not in g["loaded"]:
        return CmdOut("ERROR:root:Driver not initialized (amdgpu not found in modules)", 1)
    user = state.current_user
    if user != "root" and not in_group(state, user, "render"):
        return CmdOut(f"Unable to open /dev/kfd read-write: Permission denied\n{user} is not a member of the render group", 1)
    return None


def cmd_rocm_smi(shell, args):
    g = gpu(shell.state)
    if g.get("vendor") != "amd":
        return None
    refused = _amd_refusal(shell.state)
    if refused:
        return refused
    if "--showdriverversion" in args:
        return ok(f"Driver version: {g['driver']}")
    rows = [f"{i:<5}{g['model']:<22}{34 + i}.0c  140.0W   0%    0%" for i in range(g["count"])]
    return ok("\n".join(["===================== ROCm System Management Interface =====================",
                         "GPU  Name                  Temp    Power   VRAM%  GPU%", *rows]))


def cmd_rocminfo(shell, args):
    g = gpu(shell.state)
    if g.get("vendor") != "amd":
        return None
    refused = _amd_refusal(shell.state)
    if refused:
        return refused
    agents = "\n".join(f"*******\nAgent {i + 2}\n*******\n  Name:                    gfx942\n  Marketing Name:          {g['model']}"
                       for i in range(g["count"]))
    return ok(f"ROCk module is loaded\nRuntime Version: {g['runtime']}\n{agents}")


def cmd_nvidia_ctk(shell, args):
    state = shell.state
    if gpu(state).get("vendor") != "nvidia":
        return None
    if args[:2] != ["runtime", "configure"] or not any(a.startswith("--runtime") for a in args):
        return CmdOut("usage: nvidia-ctk runtime configure --runtime=docker (only this subcommand is modelled)", 1)
    try:
        cfg = json.loads(state.read_file(DAEMON_JSON) or "{}")
    except ValueError:
        return CmdOut(f"ERRO unable to load config for runtime docker: invalid JSON in {DAEMON_JSON}", 1)
    cfg.setdefault("runtimes", {})["nvidia"] = {"args": [], "path": "nvidia-container-runtime"}
    state.write_file(DAEMON_JSON, json.dumps(cfg, indent=4) + "\n")
    return ok(f"INFO Loading config from {DAEMON_JSON}\nINFO Wrote updated config to {DAEMON_JSON}\n"
              "INFO It is recommended that docker daemon be restarted.")


# --------------------------------------------------------------------------- containers and images

def _err(text: str, code: int = 125):
    return CmdOut(f"docker: {text}", code)


def _parse_run(args):
    opts = {"gpus": "", "devices": [], "groups": [], "name": "", "detach": False, "runtime": ""}
    valued = {"--gpus": "gpus", "--name": "name", "--runtime": "runtime", "--device": "devices", "--group-add": "groups",
              "-p": None, "-v": None, "-e": None, "--security-opt": None, "--shm-size": None, "--restart": None, "--ipc": None,
              "--publish": None, "--volume": None, "--env": None, "--network": None}
    i = 0
    while i < len(args):
        a = args[i]
        if not a.startswith("-"):
            return opts, a, args[i + 1:]
        flag, eq, val = a.partition("=")
        if flag in valued:
            if not eq:
                i += 1
                val = args[i] if i < len(args) else ""
            key = valued[flag]
            if key in ("devices", "groups"):
                opts[key].append(val.split(":")[0])
            elif key:
                opts[key] = val
        elif flag in ("-d", "--detach"):
            opts["detach"] = True
        elif flag not in ("--rm", "-it", "-i", "-t", "--privileged"):
            return opts, None, [f"unknown flag: {flag}"]
        i += 1
    return opts, None, []


def _docker_run(state, args):
    d = docker(state)
    opts, image, rest = _parse_run(args)
    if image is None:
        return _err(rest[0] if rest else '"docker run" requires at least 1 argument.')
    meta = d["local"].get(image) or d["catalog"].get(image)
    if meta is None:
        return _err(f"Error response from daemon: manifest for {image} not found: manifest unknown.")
    if opts["name"] and opts["name"] in d["containers"]:
        return _err(f'Error response from daemon: Conflict. The container name "/{opts["name"]}" is already in use. '
                    "You have to remove (or rename) that container to be able to reuse that name.")
    g = gpu(state)
    gpu_ok = False
    if opts["gpus"] or opts["runtime"] == "nvidia":
        if "nvidia" not in daemon_runtimes(state):
            return _err('Error response from daemon: could not select device driver "" with capabilities: [[gpu]].')
        if "nvidia" not in g.get("loaded", []):
            return _err("Error response from daemon: nvidia-container-cli: initialization error: nvml error: driver not loaded.")
        need = meta.get("cuda")
        if need and tuple(map(int, need.split("."))) > tuple(map(int, g["runtime"].split("."))):
            return _err(f"Error response from daemon: nvidia-container-cli: requirement error: unsatisfied condition: cuda>={need}, "
                        "please update your driver to a newer version, or use an earlier cuda container.")
        gpu_ok = True
    if "/dev/kfd" in opts["devices"]:
        if "amdgpu" not in g.get("loaded", []):
            return _err('Error response from daemon: error gathering device information while adding custom device "/dev/kfd": no such file or directory.')
        need = meta.get("rocm")
        gpu_ok = "/dev/dri" in opts["devices"] and bool(need) and need.split(".")[0] == g["runtime"].split(".")[0]
        if need and need.split(".")[0] != g["runtime"].split(".")[0]:
            return CmdOut(f"HSA_STATUS_ERROR_OUT_OF_RESOURCES: ROCm {need} user space cannot drive the ROCm {g['runtime']} kernel driver", 1)
    inner = rest[0] if rest else ""
    if inner == "nvidia-smi":
        return cmd_nvidia_smi_container(state, gpu_ok)
    if inner in ("rocminfo", "rocm-smi"):
        if not gpu_ok:
            return CmdOut("ROCk module is NOT loaded, possibly no GPU devices (pass --device /dev/kfd --device /dev/dri)", 1)
        return ok(f"ROCk module is loaded\nRuntime Version: {meta.get('rocm')}\n  Marketing Name:          {g.get('model')}")
    name = opts["name"] or f"c{len(d['containers']) + 1}"
    d["containers"][name] = {"image": image, "gpu": gpu_ok, "status": "running" if opts["detach"] else "exited"}
    return ok(format(abs(hash((name, image))), "064x")[-64:] if opts["detach"] else "")


def cmd_nvidia_smi_container(state, gpu_ok: bool):
    if not gpu_ok:
        return _err('exec: "nvidia-smi": executable file not found in $PATH: unknown.', 127)
    return ok(f"| NVIDIA-SMI {gpu(state)['driver']}   CUDA Version: {gpu(state)['runtime']} |")


def _docker_build(shell, args):
    state = shell.state
    d = docker(state)
    tag, ctx, i = "", ".", 0
    while i < len(args):
        if args[i] in ("-t", "--tag") and i + 1 < len(args):
            tag, i = args[i + 1], i + 2
            continue
        if not args[i].startswith("-"):
            ctx = args[i]
        i += 1
    root = state.resolve_path(ctx)
    text = state.read_file(posixpath.join(root, "Dockerfile"))
    if text is None:
        return CmdOut("ERROR: failed to solve: failed to read dockerfile: open Dockerfile: no such file or directory", 1)
    meta, copied = {}, []
    for raw in text.splitlines():
        words = raw.split()
        if not words or words[0].startswith("#"):
            continue
        op = words[0].upper()
        if op == "FROM":
            base = d["catalog"].get(words[1])
            if base is None:
                return CmdOut(f"ERROR: failed to solve: {words[1]}: not found", 1)
            meta = {**base, "from": words[1]}
        elif op == "COPY":
            for src in [w for w in words[1:-1] if not w.startswith("--")]:
                path = posixpath.normpath(posixpath.join(root, src))
                if src != "." and state.read_file(path) is None:
                    return CmdOut(f'ERROR: failed to solve: failed to compute cache key: "/{src}": not found', 1)
                copied.append(src)
        elif op == "EXPOSE":
            meta["expose"] = words[1].split("/")[0]
        elif op in ("CMD", "ENTRYPOINT"):
            meta["cmd"] = " ".join(words[1:])
    if not tag:
        return CmdOut("ERROR: give the image a name with -t", 1)
    meta["copied"] = copied
    meta["source"] = {s: state.read_file(posixpath.join(root, s)) for s in copied if s != "."}
    d["local"][tag] = meta
    return ok(f"[+] Building 4.1s (8/8) FINISHED\n => => naming to {tag}")


def cmd_docker(shell, args):
    state = shell.state
    d = docker(state)
    if not d:
        return None
    if not args:
        return CmdOut("Usage:  docker [OPTIONS] COMMAND", 1)
    svc = state.services.get("docker")
    if svc is not None and svc.active != "active":
        return CmdOut("Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?", 1)
    verb, rest = args[0], args[1:]
    if verb == "run":
        return _docker_run(state, rest)
    if verb == "build":
        return _docker_build(shell, rest)
    if verb == "push":
        ref = rest[-1] if rest else ""
        if ref not in d["local"]:
            return CmdOut(f"An image does not exist locally with the tag: {ref}", 1)
        if "." not in ref.split("/")[0]:
            return CmdOut("denied: requested access to the resource is denied (the tag has no registry host)", 1)
        if ref not in d["pushed"]:
            d["pushed"].append(ref)
        return ok(f"The push refers to repository [{ref.rsplit(':', 1)[0]}]\n{ref.rsplit(':', 1)[-1]}: digest: sha256:9b2c... size: 1573")
    if verb == "ps":
        rows = [f"{n:<20}{c['image']:<48}{c['status']}" for n, c in d["containers"].items() if c["status"] == "running" or "-a" in rest]
        return ok("\n".join([f"{'NAMES':<20}{'IMAGE':<48}STATUS", *rows]))
    if verb == "images":
        return ok("\n".join(["REPOSITORY:TAG", *d["local"]]))
    if verb == "rm":
        names = [a for a in rest if not a.startswith("-")]
        for n in names:
            c = d["containers"].get(n)
            if c is None:
                return CmdOut(f"Error response from daemon: No such container: {n}", 1)
            if c["status"] == "running" and "-f" not in rest:
                return CmdOut(f"Error response from daemon: You cannot remove a running container {n}. Stop it or use -f.", 1)
            del d["containers"][n]
        return ok("\n".join(names))
    if verb == "info":
        return ok("Server:\n Server Version: 27.1.1\n Runtimes: " + " ".join(["runc", *daemon_runtimes(state)]) + "\n Default Runtime: runc")
    return CmdOut(f"docker: '{verb}' is not modelled in this lab (run, build, push, ps, images, rm, info).", 1)


def _register(name, fn):
    old = linux_world.HANDLERS.get(name)

    def handler(shell, args):
        out = fn(shell, args)
        if out is None and old is not None:
            return old(shell, args)
        return out

    linux_world.HANDLERS[name] = handler


for _name, _fn in (("lsmod", cmd_lsmod), ("modprobe", cmd_modprobe), ("rmmod", cmd_rmmod), ("nvidia-smi", cmd_nvidia_smi),
                   ("rocm-smi", cmd_rocm_smi), ("rocminfo", cmd_rocminfo), ("nvidia-ctk", cmd_nvidia_ctk), ("docker", cmd_docker)):
    _register(_name, _fn)
lw_sys.START_HOOKS["docker"] = _docker_hook

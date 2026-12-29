"""Fault blocks for the composed cross-technology labs: one fault in one tool, with its checks, hints and documented fix.

A block is self-contained for its side. `setup` plants the fault in that tool's world, every task is a predicate over that
world (never a flag), `constraints` catch a fix that damages something else, and `fix` is the documented repair in the form
the test driver and tools/verify_labs.py replay: shell lines for the terminal and kubectl, (action, payload) pairs for a
console. Lab definitions that combine blocks are in crosstech_combos.py.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class Block:
    side: str                      # "linux", "k8s", "aws", "terraform", "monitoring", "cicd", "awx", "datacenter", "vmware", "baremetal"
    ticket: str                    # what is reported and the end state asked for
    look: str                      # where to look
    cause: str                     # what is wrong
    how: str                       # how to approach the repair
    solve: str                     # the exact fix
    verify: tuple                  # (how to check, expected output)
    tasks: list                    # (id, text, hint, pred)
    fix: list
    setup: Callable | None = None
    constraints: list = field(default_factory=list)
    hcl: str = ""                  # terraform only
    asset: str = ""                # datacenter only


def ok(cond, why: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, why)


# ═══ Linux terminal ═════════════════════════════════════════════════════════

def _lin():
    from .provisioner.simulation import linux_labs
    return linux_labs


def _net():
    from .provisioner.simulation import lw_net
    return lw_net


def _text(state, path: str) -> str:
    return state.read_file(path) or ""


def _file(state, path: str, content: str, mode: str = "644", owner: str = "root") -> None:
    parent = path.rsplit("/", 1)[0]
    if parent:
        _lin().mkdir(state, parent)
    _lin().mkfile(state, path, content, mode, owner)


def _service(state, name: str, *, active: bool = False, enabled: bool = False, extra: str = "", exec_path: str = "") -> None:
    path = exec_path or f"/usr/local/bin/{name}"
    _file(state, path, "#!/bin/sh\nexec sleep infinity\n", "755")
    _lin().add_unit(state, name, f"[Unit]\nDescription={name}\n\n[Service]\n{extra}ExecStart={path}\n\n[Install]\n"
                    "WantedBy=multi-user.target\n", enabled="enabled" if enabled else "disabled")
    if active:
        _lin().start_unit(state, name)


def _up(state, name: str) -> tuple[bool, str]:
    svc = state.services.get(name)
    if not svc or svc.active != "active":
        return False, f"{name} is not running"
    return ok(svc.enabled == "enabled", f"{name} runs but is not enabled, so it will not survive a reboot")


def _port(state, port: int) -> tuple[bool, str]:
    fw = _net().fw(state)
    for layer, label in (("run", "running"), ("perm", "permanent")):
        if f"{port}/tcp" not in fw[layer]["public"]["ports"]:
            return False, f"port {port}/tcp is not open in the {label} firewall configuration"
    return ok(fw["running"], "firewalld is not running")


def _directive(state, path: str, key: str, sep: str = "=") -> str:
    """The value of the last uncommented `key=value` line."""
    value = ""
    for line in _text(state, path).splitlines():
        line = line.strip()
        if line.startswith("#") or sep not in line:
            continue
        k, v = line.split(sep, 1)
        if k.strip() == key:
            value = v.strip().strip('"')
    return value


def l_agent(unit: str, port: int, what: str) -> Block:
    """A stopped exporter/agent behind a closed port."""
    def setup(state):
        _service(state, unit)
    return Block(
        "linux", f"{what} on this server ({unit}, port {port}) must be running, start at boot and be reachable through firewalld "
        "both now and after a reload.",
        f"`systemctl status {unit}` and `firewall-cmd --list-ports` on the server.",
        f"{unit} is stopped and disabled, and {port}/tcp is not open.",
        "Enable and start the unit, then open the port in both the runtime and the permanent configuration.",
        f"systemctl enable --now {unit}; firewall-cmd --permanent --add-port={port}/tcp; firewall-cmd --reload",
        (f"systemctl is-active {unit}; firewall-cmd --list-ports", f"`active`, and a list containing {port}/tcp"),
        [("run", f"{unit} is running and enabled", f"systemctl enable --now {unit}.", lambda s: _up(s, unit)),
         ("port", f"{port}/tcp is open now and after a reload", f"firewall-cmd --permanent --add-port={port}/tcp, then firewall-cmd --reload.", lambda s: _port(s, port))],
        [f"systemctl enable --now {unit}", f"firewall-cmd --permanent --add-port={port}/tcp", "firewall-cmd --reload"], setup)


def l_env(unit: str, key: str, bad: str, good: str, why: str) -> Block:
    """A service that fails because of one wrong value in its environment file."""
    path = f"/etc/sysconfig/{unit}"

    def setup(state):
        _file(state, path, f"# settings for {unit}\n{key}={bad}\nLOG_LEVEL=info\n")
        _service(state, unit, extra=f"EnvironmentFile={path}\n")
        state.services[unit].active, state.services[unit].sub_state = "failed", "failed"
    return Block(
        "linux", f"{unit} on this server is in a failed state. {why} It must use {key}={good}, run and be enabled.",
        f"`systemctl status {unit}` and {path}.",
        f"{key} is {bad}; it must be {good}.",
        "Correct the environment file, then start and enable the unit. Leave the other settings alone.",
        f"sed -i 's|^{key}=.*|{key}={good}|' {path}; systemctl enable --now {unit}",
        (f"grep {key} {path}; systemctl is-active {unit}", f"`{key}={good}` then `active`"),
        [("value", f"{key} is {good}", f"Edit {path}.", lambda s: ok(_directive(s, path, key) == good, f"{key} is not {good}")),
         ("run", f"{unit} is running and enabled", f"systemctl enable --now {unit}.",
          lambda s: ok(_up(s, unit)[0] and _directive(s, path, key) == good, _up(s, unit)[1] or f"{key} is still wrong"))],
        [f"sed -i 's|^{key}=.*|{key}={good}|' {path}", f"systemctl enable --now {unit}"], setup,
        [lambda s: ok(_directive(s, path, "LOG_LEVEL") == "info", f"other settings in {path} were changed")])


def l_cron(name: str, hour: int, minute: int) -> Block:
    script, cron = f"/usr/local/bin/{name}.sh", f"/etc/cron.d/{name}"
    line = f"{minute} {hour} * * * root {script}"

    def setup(state):
        _file(state, script, f"#!/bin/sh\nlogger {name} ran\n", "644")
        _file(state, cron, f"# disabled during the incident\n#{line}\n")

    def active(state):
        rows = [ln.split() for ln in _text(state, cron).splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
        hit = [r for r in rows if len(r) >= 7 and r[6] == script and r[5] == "root"]
        if not hit:
            return False, f"no active entry in {cron} runs {script} as root"
        return ok(hit[0][:5] == [str(minute), str(hour), "*", "*", "*"], f"the job must run daily at {hour:02d}:{minute:02d}")

    def executable(state):
        from .provisioner.simulation.lw_core import node
        n = node(state, script)
        return ok(n and int(str(n["mode"]), 8) & 0o100, f"{script} is not executable")
    return Block(
        "linux", f"The nightly job {name} has not run for a week. It must run daily at {hour:02d}:{minute:02d} as root again.",
        f"{cron} and `ls -l {script}`.",
        f"The line in {cron} is commented out and {script} has lost its execute bit.",
        "Uncomment the entry and make the script executable.",
        f"sed -i 's/^#{minute} {hour} /{minute} {hour} /' {cron}; chmod 755 {script}",
        (f"cat {cron}; ls -l {script}", f"an uncommented `{line}` and a mode starting -rwx"),
        [("exec", f"{script} is executable", f"chmod 755 {script}.", executable),
         ("cron", f"The job is scheduled at {hour:02d}:{minute:02d}", "Uncomment the line.", active)],
        [f"chmod 755 {script}", f"sed -i 's/^#{minute} {hour} /{minute} {hour} /' {cron}"], setup)


def l_hosts(name: str, good: str, bad: str, unit: str) -> Block:
    """A stale /etc/hosts entry pinning a name to a retired address."""
    def setup(state):
        base = _text(state, "/etc/hosts") or "127.0.0.1 localhost\n"
        _file(state, "/etc/hosts", base.rstrip("\n") + f"\n{bad} {name}\n")
        _service(state, unit)

    def entry(state):
        ips = [p[0] for p in (ln.split() for ln in _text(state, "/etc/hosts").splitlines()) if p and not p[0].startswith("#") and name in p[1:]]
        return ok(ips == [good], f"{name} resolves to {', '.join(ips) or 'nothing'}; it must resolve to {good} only")
    return Block(
        "linux", f"{unit} cannot reach {name}. The service moved to {good}; point this server at it, then start {unit} and enable it.",
        f"`getent hosts {name}` and /etc/hosts.",
        f"/etc/hosts still pins {name} to the retired address {bad}.",
        "Edit the hosts entry (do not add a second line for the same name), then start and enable the unit.",
        f"sed -i 's/^{bad} {name}$/{good} {name}/' /etc/hosts; systemctl enable --now {unit}",
        (f"getent hosts {name}", f"`{good}  {name}`"),
        [("resolve", f"{name} resolves to {good}", "Edit /etc/hosts.", entry),
         ("run", f"{unit} is running and enabled", f"systemctl enable --now {unit}.",
          lambda s: ok(_up(s, unit)[0] and entry(s)[0], _up(s, unit)[1] or "the name still resolves to the old address"))],
        [f"sed -i 's/^{bad} {name}$/{good} {name}/' /etc/hosts", f"systemctl enable --now {unit}"], setup,
        [lambda s: ok("localhost" in _text(s, "/etc/hosts"), "the localhost entry was removed")])


def l_route(gateway: str, dns: str, bad_gw: str, bad_dns: str) -> Block:
    def setup(state):
        n = _net().net(state)
        n["nm"] = {"eth0": {"connection.interface-name": "eth0", "ipv4.method": "manual", "ipv4.addresses": "10.20.0.15/24",
                            "ipv4.gateway": bad_gw, "ipv4.dns": bad_dns, "ipv4.ignore-auto-dns": "yes"}}
        n["active"] = "eth0"
        n["dns"] = {dns: {"up": True, "records": {}}}
        n["routes"] = [r for r in n["routes"] if r["dst"] != "default"] + [
            {"dst": "default", "via": bad_gw, "dev": "eth0", "proto": "static", "metric": 100}]
        _file(state, "/etc/resolv.conf", f"# Generated by NetworkManager\nnameserver {bad_dns}\n")

    def route(state):
        n = _net().net(state)
        live = [r.get("via") for r in n["routes"] if r["dst"] == "default"]
        return ok(live == [gateway] and n["nm"]["eth0"].get("ipv4.gateway") == gateway,
                  f"the default route and the saved profile must both use {gateway}")
    return Block(
        "linux", f"The server's eth0 profile was edited by hand: it needs gateway {gateway} and DNS {dns}, saved in the profile and active.",
        "`ip route`, `cat /etc/resolv.conf` and `nmcli con show eth0`.",
        f"The profile carries gateway {bad_gw} and DNS {bad_dns}.",
        "Change the profile with nmcli, then bring the connection up so the change is applied.",
        f"nmcli con mod eth0 ipv4.gateway {gateway} ipv4.dns {dns}; nmcli con up eth0",
        ("ip route show default; cat /etc/resolv.conf", f"`default via {gateway} dev eth0` and `nameserver {dns}`"),
        [("gateway", f"eth0 routes through {gateway}", f"nmcli con mod eth0 ipv4.gateway {gateway} ipv4.dns <server>, then nmcli con up eth0.", route),
         ("dns", f"The resolver is {dns}", "ipv4.dns on the profile.",
          lambda s: ok(_net().nameservers(s) == [dns], f"resolv.conf does not point at {dns} only"))],
        [f"nmcli con mod eth0 ipv4.gateway {gateway} ipv4.dns {dns}", "nmcli con up eth0"], setup,
        [lambda s: ok(_net().net(s)["nm"].get("eth0", {}).get("ipv4.addresses") == "10.20.0.15/24", "the server's address was changed")])


def l_inventory(group: str, new_ip: str, old_ip: str) -> Block:
    path = "/etc/ansible/hosts"

    def setup(state):
        _file(state, path, f"[web]\n10.20.0.21\n\n[{group}]\n{old_ip}\n")

    def members(state, name):
        out, cur = [], None
        for raw in _text(state, path).splitlines():
            line = raw.strip()
            if not line or line.startswith(("#", ";")):
                continue
            if line.startswith("["):
                cur = line.strip("[]")
            elif cur == name:
                words = line.split()
                out.append(next((w.split("=", 1)[1] for w in words if w.startswith("ansible_host=")), words[0]))
        return out
    return Block(
        "linux", f"On this control node the Ansible inventory /etc/ansible/hosts must list {new_ip} in [{group}] instead of the retired {old_ip}.",
        f"`cat {path}`.",
        f"[{group}] still contains only the retired address {old_ip}.",
        "Replace the address inside that group and leave the other group as it is.",
        f"sed -i 's/^{old_ip}$/{new_ip}/' {path}",
        (f"cat {path}", f"{new_ip} under [{group}], 10.20.0.21 still under [web]"),
        [("add", f"[{group}] contains {new_ip}", "Edit the inventory.",
          lambda s: ok(new_ip in members(s, group), f"{new_ip} is not in [{group}]")),
         ("retire", f"[{group}] no longer lists {old_ip}", "Remove the retired address.",
          lambda s: ok(new_ip in members(s, group) and old_ip not in members(s, group), f"[{group}] must hold the new node and not the old one"))],
        [f"sed -i 's/^{old_ip}$/{new_ip}/' {path}"], setup,
        [lambda s: ok(members(s, "web") == ["10.20.0.21"], "the [web] group was changed")])


# ── NVIDIA / AMD on the host ────────────────────────────────────────────────

def _hs():
    from . import crosstech_hostsim
    return crosstech_hostsim


def _images(vendor: str) -> dict:
    reg = "registry.fixitlab.local/ml"
    if vendor == "nvidia":
        return {f"{reg}/infer:cuda12.4": {"cuda": "12.4"}, f"{reg}/infer:cuda12.6": {"cuda": "12.6"}, f"{reg}/infer:cuda12.2": {"cuda": "12.2"}}
    return {f"{reg}/infer:rocm6.2": {"rocm": "6.2"}, f"{reg}/infer:rocm5.7": {"rocm": "5.7"}}


def _seed_gpu_host(state, vendor: str, *, loaded: bool = True) -> None:
    hs = _hs()
    if not hs.gpu(state):
        if vendor == "nvidia":
            hs.seed_gpu(state, "nvidia", driver="550.90.07", runtime="12.4", loaded=("nvidia",) if loaded else ())
        else:
            hs.seed_gpu(state, "amd", driver="6.8.5", runtime="6.2", loaded=("amdgpu",) if loaded else ())


def _seed_docker_host(state, vendor: str) -> None:
    hs = _hs()
    if not hs.docker(state):
        hs.seed_docker(state, _images(vendor))
        _service(state, "docker", active=True, enabled=True, exec_path="/usr/bin/dockerd")


def l_nvidia_driver(holder: str = "nouveau") -> Block:
    def setup(state):
        _seed_gpu_host(state, "nvidia")
        _hs().gpu(state)["loaded"] = [holder]

    def loaded(s):
        mods = _hs().gpu(s)["loaded"]
        return ok("nvidia" in mods and "nouveau" not in mods, "the nvidia module is not the one driving the GPUs")
    return Block(
        "linux", "`nvidia-smi` on this GPU server says it cannot communicate with the driver since the last kernel update. The NVIDIA "
        "driver must drive the GPUs now and after a reboot.",
        "`nvidia-smi`, `lsmod` and /etc/modprobe.d.",
        "The open-source nouveau module claimed the GPUs and nothing blacklists it.",
        "Unload nouveau, load nvidia, and blacklist nouveau so it does not come back at boot.",
        "modprobe -r nouveau; modprobe nvidia; echo 'blacklist nouveau' > /etc/modprobe.d/blacklist-nouveau.conf",
        ("nvidia-smi", "the GPU table with Driver Version 550.90.07 and CUDA Version 12.4"),
        [("loaded", "The nvidia driver is loaded", "modprobe -r nouveau; modprobe nvidia.", loaded),
         ("persist", "nouveau is blacklisted for the next boot", "A blacklist line in /etc/modprobe.d.",
          lambda s: ok(_hs().blacklisted(s, "nouveau") and not _hs().blacklisted(s, "nvidia") and loaded(s)[0],
                       "nouveau can still claim the GPUs at the next boot"))],
        ["modprobe -r nouveau", "modprobe nvidia", "echo 'blacklist nouveau' > /etc/modprobe.d/blacklist-nouveau.conf"], setup)


def l_nvidia_runtime(tag: str = "cuda12.4") -> Block:
    image = f"registry.fixitlab.local/ml/infer:{tag}"

    def setup(state):
        _seed_gpu_host(state, "nvidia")
        _seed_docker_host(state, "nvidia")
        _file(state, "/etc/docker/daemon.json", '{\n    "log-driver": "json-file"\n}\n')

    def runtime(s):
        return ok("nvidia" in _hs().daemon_runtimes(s), "dockerd has not loaded an nvidia runtime (configure it, then restart docker)")

    def running(s):
        c = _hs().docker(s)["containers"].get("infer") or {}
        return ok(c.get("status") == "running" and c.get("gpu") and c.get("image") == image,
                  f"there is no running container named infer with GPU access from {image}")

    def kept(s):
        try:
            return ok(json.loads(_text(s, "/etc/docker/daemon.json")).get("log-driver") == "json-file", "other dockerd settings were lost")
        except ValueError:
            return False, "daemon.json is not valid JSON"
    return Block(
        "linux", f"Docker cannot give containers a GPU. Make `docker run --gpus all` work and start the container `infer` in the "
        f"background from {image}.",
        "`docker info` (Runtimes) and /etc/docker/daemon.json.",
        "The NVIDIA container runtime was never configured for dockerd.",
        "Configure the runtime with nvidia-ctk, restart docker so it reads the file, then run the container.",
        f"nvidia-ctk runtime configure --runtime=docker; systemctl restart docker; docker run -d --name infer --gpus all {image}",
        ("docker info | grep Runtimes; docker ps", "`Runtimes: runc nvidia` and a running container `infer`"),
        [("runtime", "dockerd has the nvidia runtime", "nvidia-ctk runtime configure --runtime=docker, then systemctl restart docker.", runtime),
         ("run", "Container infer runs with the GPUs", "docker run -d --name infer --gpus all <image>.", running)],
        ["nvidia-ctk runtime configure --runtime=docker", "systemctl restart docker", f"docker run -d --name infer --gpus all {image}"],
        setup, [kept])


def l_nvidia_cuda() -> Block:
    script = "/opt/ml/run-infer.sh"
    good, bad = "registry.fixitlab.local/ml/infer:cuda12.4", "registry.fixitlab.local/ml/infer:cuda12.6"

    def setup(state):
        _seed_gpu_host(state, "nvidia")
        _seed_docker_host(state, "nvidia")
        cfg = '{"runtimes": {"nvidia": {"path": "nvidia-container-runtime", "args": []}}}\n'
        _file(state, "/etc/docker/daemon.json", cfg)
        from .provisioner.simulation.lw_core import lx
        lx(state)["dockerd_cfg"] = cfg
        _file(state, script, f"#!/bin/sh\ndocker run -d --name infer --gpus all {bad}\n", "755")

    def fixed(s):
        return ok(bad not in _text(s, script) and good in _text(s, script), f"{script} still starts an image the driver cannot run")

    def running(s):
        c = _hs().docker(s)["containers"].get("infer") or {}
        return ok(c.get("status") == "running" and c.get("gpu") and c.get("image") == good and fixed(s)[0],
                  "the container infer is not running from the CUDA 12.4 image with GPU access")
    return Block(
        "linux", f"The inference container started by {script} fails with a CUDA requirement error. The driver must not be changed "
        "today: run a matching image as the container `infer` and fix the script.",
        f"`nvidia-smi` (CUDA Version) and {script}.",
        "The script starts a CUDA 12.6 image on a driver that supports up to CUDA 12.4.",
        "Change the image tag in the script to the 12.4 build and start the container.",
        f"sed -i 's/cuda12.6/cuda12.4/' {script}; docker run -d --name infer --gpus all {good}",
        ("docker ps", f"`infer  {good}  running`"),
        [("script", f"{script} uses an image the driver supports", "Edit the tag.", fixed),
         ("run", "Container infer runs with the GPUs", "docker run -d --name infer --gpus all <image>.", running)],
        [f"sed -i 's/cuda12.6/cuda12.4/' {script}", f"docker run -d --name infer --gpus all {good}"], setup)


def l_amd_driver() -> Block:
    conf = "/etc/modprobe.d/gpu-blacklist.conf"

    def setup(state):
        _seed_gpu_host(state, "amd", loaded=False)
        _file(state, conf, "# added while debugging a kernel panic, never reverted\nblacklist amdgpu\n")

    def loaded(s):
        return ok("amdgpu" in _hs().gpu(s)["loaded"], "the amdgpu module is not loaded")
    return Block(
        "linux", "No GPU is visible on this MI300X server: `rocm-smi` reports that the driver is not initialized. It must work now "
        "and after a reboot.",
        "`rocm-smi`, `lsmod` and /etc/modprobe.d.",
        f"{conf} blacklists amdgpu, so the module is never loaded.",
        "Remove the blacklist line and load the module.",
        f"sed -i '/^blacklist amdgpu/d' {conf}; modprobe amdgpu",
        ("rocm-smi", "a table listing the AMD Instinct MI300X GPUs"),
        [("loaded", "The amdgpu driver is loaded", "modprobe amdgpu.", loaded),
         ("persist", "amdgpu is not blacklisted any more", "Edit /etc/modprobe.d.",
          lambda s: ok(not _hs().blacklisted(s, "amdgpu") and loaded(s)[0], "amdgpu will be blocked again at the next boot"))],
        [f"sed -i '/^blacklist amdgpu/d' {conf}", "modprobe amdgpu"], setup)


def l_amd_group(user: str) -> Block:
    def setup(state):
        _seed_gpu_host(state, "amd")
        _lin().add_group(state, "render")
        _lin().add_group(state, "video")
        _lin().add_group(state, "mlteam")
        _lin().add_user(state, user, groups=("mlteam",))

    def member(group):
        return lambda s: ok(_hs().in_group(s, user, group), f"{user} is not in the {group} group")
    return Block(
        "linux", f"ROCm jobs run by the account {user} fail with 'Permission denied' on /dev/kfd while root works. Give the account "
        "the access the ROCm documentation asks for, without running jobs as root.",
        f"`id {user}` and `ls -l /dev/kfd /dev/dri`.",
        f"{user} is in neither the render nor the video group.",
        "Add the two groups with usermod -aG, so the existing memberships are kept.",
        f"usermod -aG render,video {user}",
        (f"id {user}", "groups including render, video and mlteam"),
        [("render", f"{user} is in the render group", f"usermod -aG render,video {user}.", member("render")),
         ("video", f"{user} is in the video group", f"usermod -aG render,video {user}.", member("video"))],
        [f"usermod -aG render,video {user}"], setup,
        [lambda s: ok(_hs().in_group(s, user, "mlteam"), f"{user} lost its mlteam membership (use -aG, not -G)")])


def l_amd_container() -> Block:
    script = "/opt/ml/run-infer.sh"
    good, bad = "registry.fixitlab.local/ml/infer:rocm6.2", "registry.fixitlab.local/ml/infer:rocm5.7"
    run = f"docker run -d --name infer --device /dev/kfd --device /dev/dri --group-add video {good}"

    def setup(state):
        _seed_gpu_host(state, "amd")
        _seed_docker_host(state, "amd")
        _file(state, script, f"#!/bin/sh\ndocker run -d --name infer {bad}\n", "755")

    def fixed(s):
        text = _text(s, script)
        return ok(good in text and "--device /dev/kfd" in text and "--device /dev/dri" in text,
                  f"{script} must pass both GPU device nodes and use the ROCm 6.2 image")

    def running(s):
        c = _hs().docker(s)["containers"].get("infer") or {}
        return ok(c.get("status") == "running" and c.get("gpu") and c.get("image") == good, "infer is not running with the GPUs")
    return Block(
        "linux", f"The inference container from {script} sees no GPU. Fix the script and run the container `infer` in the background.",
        f"{script}, `ls /dev/kfd /dev/dri` and `rocm-smi --showdriverversion`.",
        "The script passes no GPU devices and uses a ROCm 5.7 image on a ROCm 6.2 kernel driver.",
        "AMD containers need --device /dev/kfd and --device /dev/dri, and a user space that matches the driver's major release.",
        f"write `{run}` into {script}, then run it",
        ("docker ps", f"`infer  {good}  running`"),
        [("script", "The start script passes the devices and a matching image", f"Edit {script}.", fixed),
         ("run", "Container infer runs with the GPUs", "Run the script's command.", running)],
        [f"printf '#!/bin/sh\\n{run}\\n' > {script}", run], setup)


def l_image_build(app: str, port: int, tag: str) -> Block:
    """A broken Dockerfile: the build fails, then the image must reach the registry."""
    root = f"/srv/{app}"
    ref = f"registry.fixitlab.local/shop/{app}:{tag}"

    def setup(state):
        hs = _hs()
        if not hs.docker(state):
            hs.seed_docker(state, {"python:3.12-slim": {}, "node:20-alpine": {}})
            _service(state, "docker", active=True, enabled=True, exec_path="/usr/bin/dockerd")
        _file(state, f"{root}/server.py", f"# listens on {port}\n")
        _file(state, f"{root}/requirements.txt", "flask==3.0.3\n")
        _file(state, f"{root}/Dockerfile", "FROM python:3.12-slim\nWORKDIR /app\nCOPY requirement.txt server.py ./\n"
              f"EXPOSE 80\nCMD [\"python\", \"server.py\"]\n")

    def built(s):
        meta = _hs().docker(s)["local"].get(ref)
        if not meta:
            return False, f"there is no local image {ref}"
        return ok(meta.get("expose") == str(port) and "server.py" in meta.get("copied", []) and "requirements.txt" in meta.get("copied", []),
                  f"the image must contain server.py and requirements.txt and EXPOSE {port}")
    return Block(
        "linux", f"The image build in {root} fails. Fix the Dockerfile (the application listens on {port}), build it as {ref} and "
        "push it.",
        f"`docker build -t {ref} {root}` and the Dockerfile next to it.",
        f"COPY names requirement.txt (the file is requirements.txt) and EXPOSE says 80 instead of {port}.",
        "Fix both lines, rebuild with the exact tag, then docker push.",
        f"sed -i 's/requirement.txt/requirements.txt/; s/^EXPOSE 80$/EXPOSE {port}/' {root}/Dockerfile; docker build -t {ref} {root}; docker push {ref}",
        (f"docker push {ref}", f"`{tag}: digest: sha256:...`"),
        [("build", f"{ref} is built correctly", f"docker build -t {ref} {root}.", built),
         ("push", f"{ref} is in the registry", f"docker push {ref}.",
          lambda s: ok(built(s)[0] and ref in _hs().docker(s)["pushed"], "the image was not pushed"))],
        [f"sed -i 's/requirement.txt/requirements.txt/; s/^EXPOSE 80$/EXPOSE {port}/' {root}/Dockerfile",
         f"docker build -t {ref} {root}", f"docker push {ref}"], setup)


# ═══ Kubernetes ═════════════════════════════════════════════════════════════

def _kl():
    from apps.vmware_sim import k8s_labs
    return k8s_labs


def _kw():
    from apps.vmware_sim import k8s_world
    return k8s_world


def _image(state, name: str, *, port: int = 8080, **kw) -> str:
    W = _kw()
    ref = f"registry.fixitlab.local/{name}"
    W.add_image(state, ref, W.imgdef(port, endpoints={"/": 200, "/healthz": 200}, **kw))
    return ref


def _app(state, ns: str, app: str, image: str, *, replicas: int = 2, port: int = 8080, extra: str = "", podspec: str = "",
         svc_selector: str = "", svc_target: int = 0, service: bool = True) -> None:
    W = _kw()
    W.ensure_namespace(state, ns)
    if _kl().toolbox_pod(state, ns) is None and _kl().obj(state, "Deployment", ns, "toolbox") is None:
        W.add_toolbox(state, ns)
    doc = f"""apiVersion: apps/v1
kind: Deployment
metadata: {{name: {app}, namespace: {ns}}}
spec:
  replicas: {replicas}
  selector: {{matchLabels: {{app: {app}}}}}
  template:
    metadata: {{labels: {{app: {app}}}}}
    spec:
{podspec}      containers:
        - name: {app}
          image: {image}
          ports: [{{containerPort: {port}}}]
{extra}"""
    if service:
        doc += f"""---
apiVersion: v1
kind: Service
metadata: {{name: {app}, namespace: {ns}}}
spec:
  selector: {{app: {svc_selector or app}}}
  ports: [{{port: 80, targetPort: {svc_target or port}}}]
"""
    W.apply_yaml(state, doc, ns)


def _healthy(ns, app, n=2):
    return lambda s: _kl().dep_healthy(s, ns, app, n)


def _reach(ns, app, state):
    return _kl().reach(state, ns, f"http://{app}/")


def k_image(ns: str, app: str, tag: str, bad: str) -> Block:
    good = f"registry.fixitlab.local/{ns}/{app}:{tag}"

    def setup(state):
        _image(state, f"{ns}/{app}:{tag}")
        _app(state, ns, app, f"registry.fixitlab.local/{ns}/{app}:{bad}")
    return Block(
        "k8s", f"In namespace {ns} the Deployment {app} never becomes ready. The released image tag is {tag}; keep 2 replicas.",
        f"`kubectl get pods -n {ns}` and `kubectl describe pod` on one of the pods.",
        f"The Deployment asks for tag {bad}, which does not exist in the registry (ImagePullBackOff).",
        "Set the container image to the released tag; do not delete and recreate the Deployment.",
        f"kubectl set image deployment/{app} {app}={good} -n {ns}",
        (f"kubectl get deploy {app} -n {ns}", "`READY 2/2`"),
        [("image", f"{app} runs {app}:{tag}", f"kubectl set image deployment/{app} {app}=<repository>:{tag} -n {ns}.",
          lambda s: ok(_kl().container(s, ns, app)["image"] == good, "the image is not the released tag")),
         ("ready", f"{app} has 2 ready replicas", "Watch the rollout.", _healthy(ns, app))],
        [f"kubectl set image deployment/{app} {app}={good} -n {ns}"], setup)


def k_selector(ns: str, app: str, typo: str) -> Block:
    def setup(state):
        _app(state, ns, app, _image(state, f"{ns}/{app}:1.0"), svc_selector=typo)

    def sel(s):
        return ok((_kl().obj(s, "Service", ns, app)["spec"].get("selector") or {}) == {"app": app}, "the Service selector does not match the pods")
    return Block(
        "k8s", f"Requests to the Service {app} in namespace {ns} fail although its pods are Running.",
        f"`kubectl get endpoints {app} -n {ns}` and compare the Service selector with the pod labels.",
        f"The Service selects app={typo} but the pods are labelled app={app}, so it has no endpoints.",
        "Correct the Service's selector; the Deployment labels are right.",
        f"kubectl patch service {app} -n {ns} -p '{{\"spec\":{{\"selector\":{{\"app\":\"{app}\"}}}}}}'",
        (f"kubectl get endpoints {app} -n {ns}", "two pod addresses on port 8080"),
        [("selector", f"The Service {app} selects its pods", f"kubectl patch service {app} -n {ns} -p '<corrected selector>'.", sel),
         ("reach", f"http://{app}/ answers 200 inside {ns}", "Test from the toolbox pod.", lambda s: _reach(ns, app, s))],
        [f"kubectl patch service {app} -n {ns} -p '{{\"spec\":{{\"selector\":{{\"app\":\"{app}\"}}}}}}'"], setup,
        [lambda s: _kl().unchanged(s, "Deployment", ns, app, f"deployment {app}")])


def k_targetport(ns: str, app: str, port: int, bad: int) -> Block:
    def setup(state):
        _app(state, ns, app, _image(state, f"{ns}/{app}:1.0", port=port), port=port, svc_target=bad)

    patch = f"kubectl patch service {app} -n {ns} --type=merge -p '{{\"spec\":{{\"ports\":[{{\"port\":80,\"targetPort\":{port}}}]}}}}'"
    return Block(
        "k8s", f"The Service {app} in namespace {ns} has endpoints, yet every request to it is refused.",
        f"`kubectl describe svc {app} -n {ns}` and the container port of the pods.",
        f"The Service forwards to port {bad}; the application listens on {port}.",
        "Change targetPort only; the port clients use stays 80.",
        patch, (f"kubectl get endpoints {app} -n {ns}", f"pod addresses ending in :{port}"),
        [("port", f"The Service targets port {port}", f"kubectl patch service {app} -n {ns} --type=merge -p '<ports with targetPort {port}>'.",
          lambda s: ok(_kl().obj(s, "Service", ns, app)["spec"]["ports"][0].get("targetPort") == port, "targetPort is still wrong")),
         ("reach", f"http://{app}/ answers 200 inside {ns}", "Test from the toolbox pod.", lambda s: _reach(ns, app, s))],
        [patch], setup, [lambda s: ok(_kl().obj(s, "Service", ns, app)["spec"]["ports"][0].get("port") == 80, "the Service port clients use was changed")])


def _strategic(ns, app, container_patch: dict, extra: dict | None = None) -> str:
    spec = {"containers": [{"name": app, **container_patch}], **(extra or {})} if container_patch else dict(extra or {})
    return f"kubectl patch deployment {app} -n {ns} -p '{json.dumps({'spec': {'template': {'spec': spec}}})}'"


def k_oom(ns: str, app: str, limit: str, working: int) -> Block:
    def setup(state):
        _app(state, ns, app, _image(state, f"{ns}/{app}:1.0", mem_mb=working),
             extra=f"          resources: {{requests: {{memory: 32Mi}}, limits: {{memory: {limit}}}}}\n")
    cmd = f"kubectl set resources deployment/{app} -n {ns} --limits=memory=512Mi --requests=memory=256Mi"

    def lim(s):
        from apps.vmware_sim import k8s_model as M
        value = (_kl().container(s, ns, app).get("resources") or {}).get("limits", {}).get("memory")
        if not value:
            return False, "the memory limit was removed; keep a limit"
        mib = M.parse_mem(value) / 1024 / 1024
        return ok(working <= mib <= 1024, f"the limit is {value}; the application needs about {working}Mi and the namespace allows 1Gi")
    return Block(
        "k8s", f"Pods of {app} in namespace {ns} restart over and over. The application needs about {working}Mi; keep a memory limit "
        "of at most 1Gi.",
        f"`kubectl describe pod` in {ns}: look at Last State.",
        f"The container is OOMKilled: its memory limit is {limit}, below the {working}Mi it uses.",
        "Raise the limit (and the request) on the Deployment; do not remove the limit.",
        cmd, (f"kubectl get pods -n {ns}", f"the {app} pods Running and READY 1/1 without new restarts"),
        [("limit", f"The memory limit fits the application ({working}Mi to 1Gi)", f"kubectl set resources deployment/{app} -n {ns} --limits=memory=<limit> --requests=memory=<request>.", lim),
         ("ready", f"{app} has 2 ready replicas", "Watch the rollout.", _healthy(ns, app))],
        [cmd], setup)


def k_probe(ns: str, app: str, bad: str) -> Block:
    def setup(state):
        _app(state, ns, app, _image(state, f"{ns}/{app}:1.0"),
             extra=f"          readinessProbe: {{httpGet: {{path: {bad}, port: 8080}}, periodSeconds: 5}}\n")
    cmd = _strategic(ns, app, {"readinessProbe": {"httpGet": {"path": "/healthz", "port": 8080}}})

    def probe(s):
        p = _kl().container(s, ns, app).get("readinessProbe") or {}
        return ok((p.get("httpGet") or {}).get("path") == "/healthz", "the readiness probe must request /healthz (keep a probe)")
    return Block(
        "k8s", f"The pods of {app} in namespace {ns} run but never become Ready. The application's health endpoint is /healthz.",
        f"`kubectl describe pod` in {ns}: read the probe events.",
        f"The readiness probe asks for {bad}, which the application answers with 404.",
        "Point the probe at the real health endpoint; removing the probe hides real failures.",
        cmd, (f"kubectl get pods -n {ns}", f"the {app} pods READY 1/1"),
        [("probe", "The readiness probe checks /healthz", f"kubectl patch deployment {app} -n {ns} -p '<readinessProbe patch>'.", probe),
         ("ready", f"{app} has 2 ready replicas", "Watch the rollout.", _healthy(ns, app))],
        [cmd], setup)


def k_config(ns: str, app: str, key: str, value: str) -> Block:
    """A placeholder in a ConfigMap and a deployment scaled to zero."""
    def setup(state):
        image = _image(state, f"{ns}/{app}:1.0")
        _kw().ensure_namespace(state, ns)
        _kw().apply_yaml(state, f"apiVersion: v1\nkind: ConfigMap\nmetadata: {{name: {app}-config, namespace: {ns}}}\n"
                         f"data: {{{key}: CHANGE-ME}}\n", ns)
        _app(state, ns, app, image, replicas=0, extra=f"          envFrom: [{{configMapRef: {{name: {app}-config}}}}]\n", service=False)
    patch = f"kubectl patch configmap {app}-config -n {ns} --type=merge -p '{{\"data\":{{\"{key}\":\"{value}\"}}}}'"
    scale = f"kubectl scale deployment {app} -n {ns} --replicas=2"

    def setting(s):
        return ok(((_kl().obj(s, "ConfigMap", ns, f"{app}-config") or {}).get("data") or {}).get(key) == value, f"{key} is not {value}")
    return Block(
        "k8s", f"In namespace {ns} the ConfigMap {app}-config still has a placeholder for {key} (it must be {value}) and the "
        f"Deployment {app} was scaled to 0. Run 2 healthy replicas.",
        f"`kubectl get cm {app}-config -n {ns} -o yaml` and `kubectl get deploy -n {ns}`.",
        f"{key} is CHANGE-ME and {app} has 0 replicas.",
        "Fill in the value first, then scale up so the new pods start with it.",
        f"{patch}; {scale}", (f"kubectl get deploy {app} -n {ns}", "`READY 2/2`"),
        [("config", f"{key} is {value}", f"kubectl patch configmap {app}-config -n {ns} --type=merge -p '{{\"data\":{{\"{key}\":\"{value}\"}}}}'.", setting),
         ("replicas", f"{app} runs 2 healthy replicas", f"kubectl scale deployment {app} -n {ns} --replicas=2.", _healthy(ns, app))],
        [patch, scale], setup)


def k_netpol(ns: str, app: str) -> Block:
    name = f"{app}-isolate"

    def setup(state):
        _app(state, ns, app, _image(state, f"{ns}/{app}:1.0"))
        _kw().apply_yaml(state, f"apiVersion: networking.k8s.io/v1\nkind: NetworkPolicy\nmetadata: {{name: {name}, namespace: {ns}}}\n"
                         f"spec:\n  podSelector: {{matchLabels: {{app: {app}}}}}\n  policyTypes: [Ingress]\n  ingress: []\n", ns)
    rules = {"spec": {"ingress": [{"from": [{"podSelector": {"matchLabels": {"app": "toolbox"}}}], "ports": [{"port": 8080}]}]}}
    cmd = f"kubectl patch networkpolicy {name} -n {ns} --type=merge -p '{json.dumps(rules)}'"

    def narrow(s):
        pol = _kl().obj(s, "NetworkPolicy", ns, name)
        if pol is None:
            return False, f"the NetworkPolicy {name} was deleted; keep the isolation and allow only the client"
        for rule in pol["spec"].get("ingress") or []:
            if not rule.get("from"):
                return False, "an ingress rule without `from` allows every pod in the cluster"
            if any(peer in ({}, {"podSelector": {}}, {"namespaceSelector": {}}) for peer in rule["from"]):
                return False, "the policy now allows everything; allow only the toolbox pods"
        return ok(pol["spec"].get("ingress"), "the policy still has no ingress rule")
    return Block(
        "k8s", f"Since a security change, the client pods (app=toolbox) in namespace {ns} cannot reach {app}. Isolation must stay: "
        "only that client may connect, on port 8080.",
        f"`kubectl get networkpolicy -n {ns} -o yaml`.",
        f"{name} selects the {app} pods and has an empty ingress list, which denies everything.",
        "Add one ingress rule for pods labelled app=toolbox on TCP 8080 instead of deleting the policy.",
        cmd, (f"kubectl describe networkpolicy {name} -n {ns}", "an ingress rule: From PodSelector app=toolbox, port 8080"),
        [("policy", "The policy allows only the client pods", f"kubectl patch networkpolicy {name} -n {ns} --type=merge -p '<one ingress rule>'.", narrow),
         ("reach", f"http://{app}/ answers 200 from the toolbox", "Test the path.",
          lambda s: ok(_reach(ns, app, s)[0] and narrow(s)[0], _reach(ns, app, s)[1] or "the policy is not right yet"))],
        [cmd], setup)


def k_secret(ns: str, app: str, secret: str) -> Block:
    def setup(state):
        image = _image(state, f"{ns}/{app}:1.0", env_required=["DB_PASSWORD"])
        _kw().ensure_namespace(state, ns)
        _kw().apply_yaml(state, f"apiVersion: v1\nkind: Secret\nmetadata: {{name: {secret}, namespace: {ns}}}\n"
                         "type: Opaque\nstringData: {password: lab-only-value}\n", ns)
        _app(state, ns, app, image, extra="          env:\n            - name: DB_PASSWORD\n"
             f"              valueFrom: {{secretKeyRef: {{name: {secret}, key: passwd}}}}\n")
    env = [{"name": "DB_PASSWORD", "valueFrom": {"secretKeyRef": {"name": secret, "key": "password"}}}]
    cmd = _strategic(ns, app, {"env": env})

    def ref(s):
        e = next((e for e in _kl().container(s, ns, app).get("env") or [] if e.get("name") == "DB_PASSWORD"), {})
        return ok(((e.get("valueFrom") or {}).get("secretKeyRef") or {}) == {"name": secret, "key": "password"},
                  f"DB_PASSWORD must come from the key `password` of the secret {secret} (no literal value)")
    return Block(
        "k8s", f"The pods of {app} in namespace {ns} are stuck in CreateContainerConfigError. The password lives in the Secret {secret}.",
        f"`kubectl describe pod` in {ns} and `kubectl describe secret {secret} -n {ns}`.",
        f"The Deployment reads the key `passwd`; the Secret {secret} only has `password`.",
        "Fix the secretKeyRef; never copy the password into the Deployment as a literal value.",
        cmd, (f"kubectl get pods -n {ns}", f"the {app} pods Running"),
        [("ref", "DB_PASSWORD is read from the right key", f"kubectl patch deployment {app} -n {ns} -p '<env patch>'.", ref),
         ("ready", f"{app} has 2 ready replicas", "Watch the rollout.", _healthy(ns, app))],
        [cmd], setup, [lambda s: ok(_kl().obj(s, "Secret", ns, secret) is not None, f"the secret {secret} was deleted")])


GPU_KEYS = {"nvidia": ("nvidia.com/gpu", "nvidia"), "amd": ("amd.com/gpu", "amd")}


def _gpu_node(state, vendor: str) -> str:
    W = _kw()
    res, label = GPU_KEYS[vendor]
    name = f"gpu-{vendor}-01"
    from apps.vmware_sim import k8s_model as M
    if M.get(state, "Node", "", name) is None:
        W.add_node(state, name, "16", "64Gi", labels={"accelerator": label}, taints=[{"key": res, "value": "present", "effect": "NoSchedule"}], idx=9)
    return name


def k_gpu_pod(ns: str, app: str, vendor: str) -> Block:
    res, label = GPU_KEYS[vendor]
    node = f"gpu-{vendor}-01"
    other = "amd" if vendor == "nvidia" else "nvidia"

    def setup(state):
        from apps.vmware_sim import k8s_model as M
        status = M.get(state, "Node", "", _gpu_node(state, vendor))["status"]
        status["capacity"][res] = status["allocatable"][res] = "8"  # the scheduler only places what a node advertises
        _app(state, ns, app, _image(state, f"{ns}/{app}:1.0"), replicas=1, podspec=f"      nodeSelector: {{accelerator: {other}}}\n")
    extra = {"nodeSelector": {"accelerator": label}, "tolerations": [{"key": res, "operator": "Exists", "effect": "NoSchedule"}]}
    cmd = _strategic(ns, app, {"resources": {"limits": {res: "1"}}}, extra)

    def placed(s):
        good, why = _kl().dep_healthy(s, ns, app, 1)
        if not good:
            return good, why
        pods = [p for p in _kl().pods_of(s, ns, app=app) if p["spec"].get("nodeName")]
        return ok(pods and all(p["spec"]["nodeName"] == node for p in pods), f"the pod is not running on {node}")

    def asks(s):
        limits = (_kl().container(s, ns, app).get("resources") or {}).get("limits") or {}
        return ok(str(limits.get(res)) == "1", f"the container does not request a GPU: set limits {res}: 1")
    return Block(
        "k8s", f"The GPU workload {app} in namespace {ns} stays Pending. It must run one replica on {node} and request one {res}.",
        f"`kubectl describe pod` in {ns}, `kubectl get node {node} --show-labels` and its taints.",
        f"The nodeSelector asks for accelerator={other}, the {node} taint {res}=present:NoSchedule is not tolerated and no GPU is requested.",
        "Fix the selector, add a toleration for the GPU taint and a resource limit; leave the node's taint in place.",
        cmd, (f"kubectl get pods -n {ns} -o wide", f"the {app} pod Running on {node}"),
        [("placed", f"{app} runs on {node}", "nodeSelector and toleration.", placed),
         ("limit", f"{app} requests one {res}", "resources.limits.", asks)],
        [cmd], setup,
        [lambda s: ok(any(t.get("key") == res for t in (_kl().obj(s, "Node", "", node)["spec"].get("taints") or [])),
                      "the GPU node's taint was removed; tolerate it instead")])


def k_gpu_plugin(vendor: str) -> Block:
    res, label = GPU_KEYS[vendor]
    node = f"gpu-{vendor}-01"
    name = f"{vendor}-device-plugin"
    repo = f"registry.fixitlab.local/gpu/{vendor}-device-plugin"
    tag = "v0.16.2" if vendor == "nvidia" else "1.25.2.8"

    def setup(state):
        W = _kw()
        _gpu_node(state, vendor)
        W.add_image(state, f"{repo}:{tag}", W.imgdef(0, entrypoint=["sleep", "infinity"]))
        W.apply_yaml(state, f"""apiVersion: apps/v1
kind: DaemonSet
metadata: {{name: {name}, namespace: kube-system}}
spec:
  selector: {{matchLabels: {{name: {name}}}}}
  template:
    metadata: {{labels: {{name: {name}}}}}
    spec:
      nodeSelector: {{accelerator: {label}}}
      containers:
        - name: plugin
          image: {repo}:latest-rc
""", "kube-system")
    cmd = f"kubectl set image daemonset/{name} plugin={repo}:{tag} -n kube-system"
    tol = f"kubectl patch daemonset {name} -n kube-system -p " + "'" + json.dumps(
        {"spec": {"template": {"spec": {"tolerations": [{"key": res, "operator": "Exists", "effect": "NoSchedule"}]}}}}) + "'"

    def pods(s):
        return [p for p in _kl().pods_of(s, "kube-system", name=name)]

    def running(s):
        from apps.vmware_sim import k8s_ctl as C
        rows = [p for p in pods(s) if not C.is_terminating(p)]
        return ok(rows and all(p["spec"].get("nodeName") == node and C.pod_ready(p) for p in rows), f"the device plugin is not Ready on {node}")

    def image(s):
        return ok(_kl().obj(s, "DaemonSet", "kube-system", name)["spec"]["template"]["spec"]["containers"][0]["image"] == f"{repo}:{tag}",
                  f"the plugin must run the released version {tag}")
    return Block(
        "k8s", f"The GPU node {node} advertises no GPUs: the {name} DaemonSet in kube-system is not running there. The released "
        f"version is {tag}.",
        f"`kubectl get ds {name} -n kube-system` and `kubectl describe pod` of the plugin.",
        f"The DaemonSet does not tolerate the GPU taint {res} and points at the unpublished tag latest-rc.",
        "Set the released image tag and add the toleration. If a pod of the old template stays in ImagePullBackOff, delete it so the "
        "DaemonSet creates a fresh one.",
        f"{cmd}; {tol}", (f"kubectl get ds {name} -n kube-system", "`DESIRED 1  READY 1`"),
        [("image", f"The plugin image is {tag}", f"kubectl set image daemonset/{name} plugin={repo}:{tag} -n kube-system.", image),
         ("running", f"The plugin is Ready on {node}", "Add the toleration.", running)],
        [cmd, tol], setup)


# ═══ AWS ════════════════════════════════════════════════════════════════════

def _al():
    from apps.vmware_sim import aws_labs
    return aws_labs


def _am():
    from apps.vmware_sim import aws_labs_model
    return aws_labs_model


def a_web_sg(tag: str, name: str, iid: str, ip: str) -> Block:
    sg, gid = f"{name}-sg", f"sg-0aa{tag:0>14}"

    def setup(state):
        L = _al()
        L.add_sg(state, gid, sg, f"{name} web tier", [L.rule("TCP", 22, "0.0.0.0/0", "SSH", f"sgr-ssh-{tag}"),
                                                     L.rule("TCP", 80, "0.0.0.0/0", "HTTP", f"sgr-http-{tag}")])
        L.add_instance(state, iid, name, sgs=[gid], ip=ip, public=f"54.211.{int(tag) % 250}.20")

    def https(s):
        r = _al().internet_to(s, iid, 443)
        return ok(r["ok"], "HTTPS (443) from the internet still does not reach the instance")

    def ssh(s):
        L, m = _al(), _am()
        world = m.connect(s, {"kind": "internet", "ip": L.WORLD_IP}, m.endpoint_of(s, iid), 22)
        office = m.connect(s, {"kind": "internet", "ip": "198.51.100.25"}, m.endpoint_of(s, iid), 22)
        return ok(office["ok"] and not world["ok"], "SSH must be reachable from 198.51.100.0/24 and from nowhere else on the internet")
    steps = [("add_sg_rule", {"group_name": sg, "protocol": "TCP", "from_port": 443, "to_port": 443, "source": "0.0.0.0/0"}),
             ("add_sg_rule", {"group_name": sg, "protocol": "TCP", "from_port": 22, "to_port": 22, "source": "198.51.100.0/24"}),
             ("remove_sg_rule", {"group_name": sg, "port": 22, "source": "0.0.0.0/0"})]
    return Block(
        "aws", f"In AWS, {name} must serve HTTPS to the internet, and SSH to it must be limited to the office range 198.51.100.0/24.",
        f"EC2 > Security Groups > {sg}, inbound rules.",
        "There is no rule for 443 and port 22 is open to 0.0.0.0/0.",
        "Add the HTTPS rule, add the office SSH rule, then delete the world-open SSH rule.",
        f"{sg}: add TCP 443 from 0.0.0.0/0, add TCP 22 from 198.51.100.0/24, delete TCP 22 from 0.0.0.0/0",
        (f"EC2 > Security Groups > {sg}", "inbound: 80 and 443 from 0.0.0.0/0, 22 from 198.51.100.0/24 only"),
        [("https", f"HTTPS from the internet reaches {name}", "Add an inbound rule.", https),
         ("ssh", "SSH is limited to the office range", "Replace the 0.0.0.0/0 rule.", ssh)],
        steps, setup, [lambda s: ok(_al().internet_to(s, iid, 80)["ok"], "plain HTTP stopped working")])


def a_bucket(name: str) -> Block:
    def setup(state):
        arn = f"arn:aws:s3:::{name}"
        _al().add_bucket(state, name, [("export/customers.csv", 52_000)], pab=False, policy={
            "Version": "2012-10-17", "Statement": [{"Sid": "PublicRead", "Effect": "Allow", "Principal": "*",
                                                    "Action": "s3:GetObject", "Resource": f"{arn}/*"}]})

    def policy(s):
        b = _am().bucket(s, name)
        return ok(b and not _am().policy_is_public(b.get("policy")), "the bucket policy still grants access to everyone")

    def block(s):
        pab = (_am().bucket(s, name) or {}).get("publicAccessBlock") or {}
        return ok(all(pab.get(k) for k in _am().PAB_KEYS), "not all four Block Public Access settings are on")
    steps = [("delete_bucket_policy", {"bucket": name}), ("put_public_access_block", {"bucket": name, **{
        k: True for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")}})]
    return Block(
        "aws", f"Security reports that the S3 bucket {name} (customer exports) is readable by anyone. Remove the public grant and "
        "turn on all four Block Public Access settings. The data must stay.",
        f"S3 > {name} > Permissions.",
        "A bucket policy allows s3:GetObject to Principal * and Block Public Access is off.",
        "Remove the public statement, then turn Block Public Access on so it cannot come back.",
        f"S3 > {name} > Permissions: delete the bucket policy; edit Block public access and tick all four",
        (f"S3 > {name} > Permissions", "`Bucket and objects not public`"),
        [("policy", "No policy statement is public", "Edit or delete the bucket policy.", policy),
         ("block", "Block Public Access is fully on", "Permissions tab.", block)],
        steps, setup, [lambda s: ok([o["key"] for o in (_am().bucket(s, name) or {}).get("objects") or []] == ["export/customers.csv"],
                                    "objects in the bucket were deleted or the bucket was removed")])


def a_role(role: str, bucket: str) -> Block:
    policy = f"{role}-s3"

    def setup(state):
        L = _al()
        L.add_bucket(state, bucket, [("seed/readme.txt", 10)])
        L.add_role(state, role, "ec2.amazonaws.com", inline={policy: {"Version": "2012-10-17", "Statement": [
            {"Effect": "Allow", "Action": ["s3:PutObject"], "Resource": f"arn:aws:s3:::{bucket}-staging/*"}]}})

    def put(s):
        d = _am().iam_decide(s, role, "s3:PutObject", f"arn:aws:s3:::{bucket}/daily.tar.gz")
        return ok(d.get("allowed"), f"{role} still cannot PutObject into {bucket}")

    def least(s):
        m = _am()
        for action, res in (("s3:DeleteBucket", f"arn:aws:s3:::{bucket}"), ("s3:PutObject", "arn:aws:s3:::some-other-bucket/x"),
                            ("iam:CreateUser", "arn:aws:iam::123456789012:user/x")):
            if m.iam_decide(s, role, action, res).get("allowed"):
                return False, f"the role can now also do {action} on {res}; grant only PutObject on {bucket}"
        return put(s)
    doc = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["s3:PutObject"], "Resource": f"arn:aws:s3:::{bucket}/*"}]}
    return Block(
        "aws", f"Uploads by the IAM role {role} into the bucket {bucket} fail with AccessDenied. Grant exactly s3:PutObject on that "
        "bucket's objects, nothing wider.",
        f"IAM > Roles > {role} > Permissions, and the policy simulator.",
        f"The inline policy {policy} names the {bucket}-staging bucket.",
        "Correct the Resource ARN in the inline policy; do not use wildcards.",
        f"IAM > Roles > {role}: edit {policy} so Resource is arn:aws:s3:::{bucket}/*",
        (f"IAM policy simulator: {role}, s3:PutObject on {bucket}/daily.tar.gz", "`allowed`"),
        [("put", f"{role} may PutObject into {bucket}", "Edit the inline policy.", put),
         ("least", "Nothing wider was granted", "No wildcards.", least)],
        [("put_role_policy", {"role": role, "name": policy, "document": json.dumps(doc)})], setup)


def a_rds(tag: str) -> Block:
    app_sg, db_sg = f"sg-0bb{tag:0>14}", f"sg-0cc{tag:0>14}"
    app_id, db = f"i-0dd{tag:0>14}", "orders-db"

    def setup(state):
        L = _al()
        L.add_sg(state, app_sg, "orders-app-sg", "Orders application", [L.rule("TCP", 443, "0.0.0.0/0", "HTTPS")])
        L.add_sg(state, db_sg, "orders-db-sg", "Orders database", [L.rule("TCP", 5432, "10.0.9.0/24", "old app subnet", f"sgr-old-{tag}")])
        L.add_instance(state, app_id, "orders-app-01", sgs=[app_sg], ip="172.31.9.41", public="54.210.77.41")
        state["genericResources"]["rds"]["databases"].append({
            "id": f"db-0ee{tag:0>14}", "region": L.REGION, "name": db, "created": L.NOW, "tags": {}, "engine": "PostgreSQL 15.4",
            "class": "db.t3.micro", "storage": 20, "multiAz": False, "status": "available",
            "endpoint": "orders-db.c9akciq32xze.us-east-1.rds.amazonaws.com:5432", "privateIp": "172.31.34.77", "subnetId": L.SUBNET_C,
            "dbSubnetGroup": "orders-private", "vpcSecurityGroups": [db_sg], "publiclyAccessible": False, "vpcId": L.VPC})

    def connect(s):
        m = _am()
        r = m.connect(s, m.endpoint_of(s, app_id), m.endpoint_of(s, db), 5432)
        return ok(r["ok"], "orders-app-01 still cannot reach orders-db on 5432")

    def narrow(s):
        ok_, why = _al().no_wide_rule(s, db_sg, 5432)
        if not ok_:
            return ok_, why
        rules = _al().sg_rules_exact(s, db_sg)
        return ok(not any(r[3] == "10.0.9.0/24" for r in rules) and connect(s)[0], "the stale 10.0.9.0/24 rule is still there, or the app cannot connect")
    return Block(
        "aws", "orders-app-01 times out talking to the RDS instance orders-db. Allow PostgreSQL from the application's security group "
        "only, and remove the rule left over from the old VPC (10.0.9.0/24). The database stays private.",
        "EC2 > Security Groups > orders-db-sg, and RDS > orders-db > Connectivity.",
        "orders-db-sg only allows the old application subnet 10.0.9.0/24.",
        "Add a rule whose source is the application security group, then delete the old CIDR rule.",
        f"orders-db-sg: add TCP 5432 from {app_sg} (orders-app-sg); delete TCP 5432 from 10.0.9.0/24",
        ("EC2 > Security Groups > orders-db-sg", f"one inbound rule: 5432 from {app_sg}"),
        [("connect", "orders-app-01 reaches orders-db on 5432", "Add the rule.", connect),
         ("narrow", "Only the application is allowed", "Delete the stale rule.", narrow)],
        [("add_sg_rule", {"group_name": "orders-db-sg", "protocol": "TCP", "from_port": 5432, "to_port": 5432, "source": app_sg}),
         ("remove_sg_rule", {"group_name": "orders-db-sg", "port": 5432, "source": "10.0.9.0/24"})], setup,
        [lambda s: ok(not _am().rds(s, db).get("publiclyAccessible"), "the database was made public")])


def a_alarm(name: str, metric: str, bad: float, good: float, tag: str) -> Block:
    iid = f"i-0ff{tag:0>14}"
    topic = "arn:aws:sns:us-east-1:123456789012:oncall"

    def setup(state):
        L = _al()
        L.add_sg(state, f"sg-0ab{tag:0>14}", f"{name}-host-sg", "worker", [])
        L.add_instance(state, iid, f"{name}-host", sgs=[f"sg-0ab{tag:0>14}"], ip="172.31.9.61")
        L.add_alarm(state, name=name, metric=metric, namespace="AWS/EC2", comparison="GreaterThanThreshold", thresholdValue=bad,
                    period=300, evaluationPeriods=2, dimensions={"InstanceId": iid}, alarmActions=[], statistic="Average")

    def al(s):
        return _am().find(s.get("cwAlarms"), "name", name) or {}

    def threshold(s):
        return ok(al(s).get("thresholdValue") == good and al(s).get("comparison") == "GreaterThanThreshold"
                  and al(s).get("metric") == metric, f"the alarm must fire when {metric} is greater than {good:g}")

    def action(s):
        return ok(al(s).get("alarmActions") == [topic], "the alarm does not notify the oncall SNS topic")
    return Block(
        "aws", f"The CloudWatch alarm {name} did not page during the last outage. It must fire above {good:g} {metric} and notify "
        f"{topic}.",
        f"CloudWatch > Alarms > {name}.",
        f"The threshold is {bad:g} and the alarm has no action.",
        "Edit the existing alarm: threshold and notification action.",
        f"CloudWatch > {name}: threshold {good:g}, action {topic}",
        (f"CloudWatch > Alarms > {name}", f"`{metric} > {good:g}` with one SNS action"),
        [("threshold", f"The alarm fires above {good:g}", "Edit the threshold.", threshold),
         ("action", "The alarm notifies the on-call topic", "Add the SNS action.", action)],
        [("put_metric_alarm", {"name": name, "thresholdValue": good, "alarmActions": [topic]})], setup)


# ═══ Terraform ══════════════════════════════════════════════════════════════

def _tf(fn):
    from apps.vmware_sim.terraform_graded import pred
    return pred(fn)


def _edit(old: str, new: str) -> tuple:
    return ("__edit__", {"old": old, "new": new})


def t_sg(res: str, name: str, app_port: int) -> Block:
    hcl = f'''
resource "aws_security_group" "{res}" {{
  name        = "{name}"
  description = "{name}"

  ingress {{
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }}

  ingress {{
    from_port   = 8080
    to_port     = 8080
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/8"]
  }}
}}
'''
    addr = f"aws_security_group.{res}"

    def rules(p):
        r = p.res(addr)
        return None if not r else (p.cloud("aws_security_group", r["id"]) or {}).get("ingress") or []

    def closed(p):
        rs = rules(p)
        return ok(rs is not None and not any("0.0.0.0/0" in (r.get("cidr_blocks") or []) for r in rs), f"{addr} is still open to 0.0.0.0/0")

    def opened(p):
        hit = [r for r in rules(p) or [] if int(r.get("from_port", -1)) == app_port and int(r.get("to_port", -1)) == app_port]
        return ok(hit and sorted(c for r in hit for c in r.get("cidr_blocks") or []) == ["10.0.0.0/8"],
                  f"{app_port}/tcp is not allowed from exactly 10.0.0.0/8 in the applied group")
    old = ('from_port   = 22\n    to_port     = 22\n    protocol    = "tcp"\n    cidr_blocks = ["0.0.0.0/0"]')
    new = (f'from_port   = {app_port}\n    to_port     = {app_port}\n    protocol    = "tcp"\n    cidr_blocks = ["10.0.0.0/8"]')
    return Block(
        "terraform", f"In the Terraform code, {addr} must no longer allow SSH from the internet and must allow {app_port}/tcp from "
        "10.0.0.0/8 only. Apply it.",
        "main.tf and `terraform plan`.",
        f"The group has a 0.0.0.0/0 SSH rule and nothing for {app_port}.",
        "Change that ingress block in code and apply; editing the group in a console would be drift.",
        f"replace the 22 / 0.0.0.0/0 ingress block with {app_port} / 10.0.0.0/8; terraform apply -auto-approve",
        ("terraform plan", "`No changes. Your infrastructure matches the configuration.`"),
        [("closed", "No rule is open to 0.0.0.0/0", "Edit and apply.", _tf(closed)),
         ("port", f"{app_port}/tcp is allowed from 10.0.0.0/8", "Edit and apply.", _tf(opened))],
        [_edit(old, new)], hcl=hcl)


def t_bucket(res: str, bucket: str) -> Block:
    addr = f"aws_s3_bucket.{res}"

    def exists(p):
        r = p.res(addr)
        if not r:
            return False, f"{addr} is not in the Terraform state"
        return ok((p.cloud("aws_s3_bucket", r["id"]) or {}).get("bucket") == bucket, f"the bucket is not named {bucket}")

    def tagged(p):
        r = p.res(addr)
        tags = ((p.cloud("aws_s3_bucket", r["id"]) or {}).get("tags") or {}) if r else {}
        return ok(tags.get("Owner") == "platform", "the bucket has no tag Owner = platform")
    block = f'\nresource "aws_s3_bucket" "{res}" {{\n  bucket = "{bucket}"\n\n  tags = {{\n    Owner = "platform"\n  }}\n}}\n'
    return Block(
        "terraform", f"The S3 bucket {bucket} is missing. Add it as {addr} with the tag Owner = platform and apply.",
        "main.tf and `terraform state list`.",
        f"Nothing in the configuration creates {bucket}.",
        "Add the resource with exactly that name and tag, then apply.",
        f"add resource {addr} (bucket {bucket}, tags Owner=platform); terraform apply -auto-approve",
        ("terraform state list", f"a list that includes {addr}"),
        [("bucket", f"{bucket} exists and is in state", "Add the resource, apply.", _tf(exists)),
         ("tag", "It is tagged Owner = platform", "tags block.", _tf(tagged))],
        [("__append__", {"text": block})], hcl="")


def t_log(res: str, name: str, days: int) -> Block:
    addr = f"aws_cloudwatch_log_group.{res}"
    hcl = f'\nresource "aws_cloudwatch_log_group" "{res}" {{\n  name              = "{name}"\n  retention_in_days = 1\n}}\n'

    def value(p):
        r = p.res(addr)
        return ok(r and int((p.cloud("aws_cloudwatch_log_group", r["id"]) or {}).get("retention_in_days") or 0) == days,
                  f"the applied retention of {name} is not {days} days")

    def same(p):
        r = p.res(addr)
        return ok(r and (p.cloud("aws_cloudwatch_log_group", r["id"]) or {}).get("name") == name and value(p)[0],
                  "the log group must be updated in place with its name unchanged")
    return Block(
        "terraform", f"Audit requires {days} days of logs: the log group {name} keeps only 1 day. Change it in Terraform.",
        "main.tf and `terraform plan`.",
        f"retention_in_days of {addr} is 1.",
        "Change the argument and apply; the plan should show an in-place update.",
        f"set retention_in_days = {days} on {addr}; terraform apply -auto-approve",
        ("terraform plan", "`No changes.` after the apply"),
        [("retention", f"Retention is {days} days", "Edit and apply.", _tf(value)),
         ("inplace", "The group was updated in place", "Keep the name.", _tf(same))],
        [_edit(f'name              = "{name}"\n  retention_in_days = 1', f'name              = "{name}"\n  retention_in_days = {days}')], hcl=hcl)


def t_queue(res: str, name: str) -> Block:
    addr = f"aws_sqs_queue.{res}"
    hcl = f'\nresource "aws_sqs_queue" "{res}" {{\n  name                       = "{name}"\n  visibility_timeout_seconds = 5\n}}\n'

    def value(p):
        r = p.res(addr)
        return ok(r and int((p.cloud("aws_sqs_queue", r["id"]) or {}).get("visibility_timeout_seconds") or 0) == 120,
                  f"the applied visibility timeout of {name} is not 120 seconds")

    def same(p):
        r = p.res(addr)
        return ok(r and (p.cloud("aws_sqs_queue", r["id"]) or {}).get("name") == name and value(p)[0], "the queue was replaced or renamed")
    return Block(
        "terraform", f"Messages on the SQS queue {name} are processed twice because consumers need up to 90 seconds. Set the "
        "visibility timeout to 120 seconds in Terraform.",
        "main.tf and `terraform plan`.",
        "visibility_timeout_seconds is 5, so the message reappears while it is still being processed.",
        "Change the argument and apply.",
        f"set visibility_timeout_seconds = 120 on {addr}; terraform apply -auto-approve",
        ("terraform plan", "`No changes.` after the apply"),
        [("timeout", "The visibility timeout is 120 seconds", "Edit and apply.", _tf(value)),
         ("inplace", "The queue was updated in place", "Keep the name.", _tf(same))],
        [_edit("visibility_timeout_seconds = 5", "visibility_timeout_seconds = 120")], hcl=hcl)


# ═══ Monitoring (Prometheus / Alertmanager) ═════════════════════════════════

def _ml():
    from apps.vmware_sim import monitoring_labs
    return monitoring_labs


def _save(path: str, text: str) -> tuple:
    return ("mon_file_save", {"path": path, "text": text})


PROM_RELOAD, AM_RELOAD = ("mon_prom_reload", {}), ("mon_am_reload", {})


@dataclass
class Mon:
    """What a monitoring block changes before the world is built: files, then the listeners the exporters answer on."""
    edit: Callable            # (files: dict, listeners: dict) -> None
    good: Callable            # files -> list of (path, fixed text)


def m_target(node: str, bad_port: int) -> Block:
    def edit(files, listeners):
        files[_ml().PROM_YML] = files[_ml().PROM_YML].replace(f"'{node}:9100'", f"'{node}:{bad_port}'")

    def up(s):
        ML = _ml()
        rows = [t for t in ML.targets(ML.D(s), "node") if t["instance"].startswith(node)]
        return ok(rows and rows[0]["health"] == "up", f"{node} is not scraped successfully")

    def all_three(s):
        ML = _ml()
        hosts = sorted(t.split(":")[0] for sc in ML.running_job(s, "node").get("static_configs") or [] for t in sc.get("targets") or [])
        return ok(hosts == ["node-1", "node-2", "node-3"] and up(s)[0], "all three node exporters must be scraped and healthy")
    block = Block(
        "monitoring", f"Prometheus shows {node} as DOWN although the machine is fine. Fix the scrape configuration and reload.",
        "Status > Targets and /etc/prometheus/prometheus.yml.",
        f"The node job scrapes {node} on port {bad_port}; node_exporter listens on 9100.",
        "Correct the port, save, reload Prometheus and wait for the next scrape.",
        f"change {node}:{bad_port} to {node}:9100 in prometheus.yml, reload",
        ('query up{job="node"}', "three series with value 1"),
        [("up", f"{node} is scraped successfully", "Fix the target and reload.", up),
         ("three", "All three node exporters are still scraped", "Do not delete targets.", all_three)],
        [])
    block.mon = Mon(edit, lambda files: [(_ml().PROM_YML, files[_ml().PROM_YML].replace(f"'{node}:{bad_port}'", f"'{node}:9100'"))])
    return block


def m_missing_job(job: str, host: str, port: int) -> Block:
    address = f"{host}:{port}"

    def edit(files, listeners):
        listeners[address] = {"kind": "app", "params": {"rps": 5.0, "err_ratio": 0.001}}

    def scraped(s):
        ML = _ml()
        rows = [t for t in ML.targets(ML.D(s), job) if t["instance"] == address]
        return ok(rows and rows[0]["health"] == "up", f"job {job} does not scrape {address} successfully")

    def others(s):
        ML = _ml()
        jobs = [j.get("job_name") for j in s["mon"]["running"]["prom"].get("scrape_configs") or []]
        return ok({"node", "api", job} <= set(jobs) and scraped(s)[0], "the existing jobs must stay and the new one must work")
    block = Block(
        "monitoring", f"The new service on {address} has no metrics at all. Add a scrape job named {job} for it and reload Prometheus.",
        "Status > Targets and the scrape_configs in prometheus.yml.",
        f"No scrape job lists {address}.",
        "Append a job under scrape_configs with a static target, save and reload.",
        f"add to scrape_configs: job_name {job}, static_configs targets ['{address}']; reload",
        (f'query up{{job="{job}"}}', "one series with value 1"),
        [("scrape", f"{address} is scraped by job {job}", "Add the job and reload.", scraped),
         ("kept", "The existing jobs still run", "Append, do not replace.", others)],
        [])
    block.mon = Mon(edit, lambda files: [(_ml().PROM_YML, files[_ml().PROM_YML].rstrip("\n")
                                         + f"\n\n  - job_name: {job}\n    static_configs:\n      - targets: ['{address}']\n")])
    return block


RULE = """\
groups:
  - name: availability
    rules:
      - alert: NodeDown
        expr: up{job="%s"} == 0
        for: %s
        labels:
          severity: critical
          team: infra
        annotations:
          summary: "{{ $labels.instance }} is down"
"""


def m_rule(job: str = "nodes", wait: str = "2m") -> Block:
    def edit(files, listeners):
        files[_ml().ALERTS_YML] = RULE % (job, wait)

    def rule(s):
        ML = _ml()
        r = ML.running_rule(s, "NodeDown")
        expr = str(r.get("expr") or "").replace(" ", "")
        return ok(expr == 'up{job="node"}==0', 'the running NodeDown rule must be up{job="node"} == 0')

    def fires(s):
        ML = _ml()

        def outage(w):
            w["listeners"].pop("node-1:9100", None)
        d = ML.what_if(s, outage)
        rows = [a for a in ML.alerts(d, "NodeDown") if a["labels"].get("instance") == "node-1:9100"]
        r = ML.running_rule(s, "NodeDown")
        hold = str(r.get("for") or r.get("for_") or "2m")
        return ok(rows and rule(s)[0], f"NodeDown would not fire for a dead node (for: {hold})")
    block = Block(
        "monitoring", "No NodeDown alert fires when a node dies. The rule must alert on the real node job; reload Prometheus after "
        "the change.",
        "/etc/prometheus/rules/alerts.yml and the job names on the Targets page.",
        f"The expression matches job=\"{job}\"; the scrape job is called node, so it returns nothing.",
        "Fix the label matcher and reload; test by querying the expression.",
        'set expr: up{job="node"} == 0 in alerts.yml, reload',
        ('query up{job="node"} == 0', "an empty result while all nodes are up, and the rule listed with that expression"),
        [("expr", "NodeDown selects the node job", "Edit alerts.yml and reload.", rule),
         ("fires", "NodeDown would fire if a node went down", "Check the matcher.", fires)],
        [])
    block.mon = Mon(edit, lambda files: [(_ml().ALERTS_YML, RULE % ("node", wait))])
    return block


def m_route(severity: str, receiver: str) -> Block:
    def edit(files, listeners):
        files[_ml().AM_YML] = files[_ml().AM_YML].replace(f"matchers: ['severity=\"{severity}\"']", f"matchers: ['severity=\"{severity}s\"']")

    def routed(s):
        got = _ml().route_for(s, {"alertname": "NodeDown", "severity": severity, "env": "prod"})
        return ok(got == [receiver], f"a {severity} alert is delivered to {', '.join(got) or 'nobody'}, not {receiver}")

    def default(s):
        got = _ml().route_for(s, {"alertname": "Noise", "severity": "info"})
        return ok(got == ["default-email"] and routed(s)[0], "other alerts must still go to default-email only")
    block = Block(
        "monitoring", f"Alerts with severity={severity} land in the default mailbox instead of {receiver}. Fix Alertmanager's routing "
        "and reload it.",
        "/etc/alertmanager/alertmanager.yml and the route tester.",
        f"The route matches severity=\"{severity}s\", so no alert ever matches it.",
        "Correct the matcher, reload Alertmanager, then test the route with the alert's labels.",
        f"set the matcher to severity=\"{severity}\" in alertmanager.yml, reload Alertmanager",
        (f"route test with severity={severity}", f"`{receiver}`"),
        [("route", f"{severity} alerts go to {receiver}", "Fix the matcher and reload.", routed),
         ("default", "Everything else still goes to the default receiver", "Do not change the root route.", default)],
        [])
    block.mon = Mon(edit, lambda files: [(_ml().AM_YML, files[_ml().AM_YML].replace(f"severity=\"{severity}s\"", f"severity=\"{severity}\""))])
    return block


def monitoring_world(blocks: list):
    """Build the monitoring world from its blocks and fill in each block's console fix (needs the generated file text)."""
    ML = _ml()
    files = {ML.PROM_YML: ML.PROM_OK, ML.ALERTS_YML: RULE % ("node", "2m"), ML.AM_YML: ML.AM_OK}
    listeners: dict = {}
    for b in blocks:
        b.mon.edit(files, listeners)

    def setup(state):
        names = {address.rsplit(":", 1)[0]: f"10.0.7.{i}" for i, address in enumerate(sorted(listeners), 10)}
        state["mon"] = ML.new_mon(files=dict(files), listeners=lambda ls: ls.update({k: dict(v) for k, v in listeners.items()}),
                                  world=lambda w: w["hosts"].update(names))

    current = dict(files)
    for b in blocks:
        steps, am = [], False
        for path, text in b.mon.good(current):
            current[path] = text
            steps.append(_save(path, text))
            am = am or path == ML.AM_YML
        b.fix = steps + [AM_RELOAD if am else PROM_RELOAD]
    return setup


# ═══ CI/CD ══════════════════════════════════════════════════════════════════

def _ci():
    from apps.vmware_sim import cicd_labs, cicd_labs_ci
    return cicd_labs, cicd_labs_ci


WF = ".github/workflows/deploy.yml"


def c_block(kind: str) -> Block:
    """A GitHub Actions pipeline with one planted fault: "tag", "secret", "branch" or "kube"."""
    def texts():
        _cl, C = _ci()
        good = C.DEPLOY_OK
        bad = {"tag": C.DEPLOY_BAD,
               "secret": good.replace("secrets.REGISTRY_TOKEN", "secrets.REGISTRY_PASSWORD"),
               "branch": good.replace("branches: [main]", "branches: [master]"),
               "kube": good.replace("secrets.KUBE_CONFIG", "secrets.KUBECONFIG_PROD")}[kind]
        return good, bad

    def setup(state):
        cl, C = _ci()
        good, bad = texts()
        state.clear()
        state.update(cl.new_world(C.app_files({WF: good})))
        cl.add_secret(state, "REGISTRY_TOKEN", "rt_0f3a91c2d47be85601aa9c3e")
        cl.add_token(state, cl.REGISTRY, "ci-bot", "rt_0f3a91c2d47be85601aa9c3e")
        cl.add_secret(state, "KUBE_CONFIG", C.KUBECONFIG)
        C.seed_app_cluster(state)
        cl.replay(state, [({"src/server.js": C.SERVER_JS + "// v1.4\n"}, "feat: order export"),
                          ({WF: bad}, "ci: tidy the deploy workflow"),
                          ({"src/server.js": C.SERVER_JS + "// v1.5\n"}, "fix: rounding in totals")])
        C.tasks_ui(state, ["actions", "code", "cluster", "registry"], "actions")

    def run_of(p):
        return p.latest(WF)

    def green(p):
        run = run_of(p)
        if not p.current(run):
            return False, "no pipeline run has used the current commit of main"
        return ok(p.run_ok(run), "the latest run of the pipeline is not successful")

    def deployed(p):
        run = run_of(p)
        if not (p.current(run) and p.run_ok(run)):
            return False, "the current commit of main has not been built and deployed by the pipeline"
        img = (p.obj("production", "Deployment", "app") or {}).get("spec", {}).get("template", {}).get("spec", {}).get("containers", [{}])[0].get("image", "")
        health = p.status("production", "Deployment", "app").get("health")
        return ok(img.rsplit(":", 1)[-1].startswith(p.head()) and health == "Healthy", "production does not run a healthy image of the current commit")
    from apps.vmware_sim.cicd_graded import pred
    info = {
        "tag": ("The deploy job rolls out a tag that the build job never pushes (branch-runnumber instead of the commit SHA).",
                "Make the deploy step use the same tag the build step pushes.", "in deploy.yml set app=${{ env.IMAGE }}:${{ github.sha }}"),
        "secret": ("The registry login reads secrets.REGISTRY_PASSWORD, which does not exist; the secret is REGISTRY_TOKEN.",
                   "Fix the secret name in the workflow; do not copy the token into the file.", "in deploy.yml use ${{ secrets.REGISTRY_TOKEN }}"),
        "branch": ("The workflow triggers on pushes to master; the repository's branch is main, so nothing runs any more.",
                   "Fix the trigger filter.", "in deploy.yml set on.push.branches: [main]"),
        "kube": ("The deploy job reads secrets.KUBECONFIG_PROD, which does not exist; the secret is KUBE_CONFIG.",
                 "Fix the secret name in the deploy job.", "in deploy.yml use ${{ secrets.KUBE_CONFIG }}"),
    }[kind]
    good = None

    def fix_text():
        return texts()[0]
    block = Block(
        "cicd", "Since a change to the pipeline, new commits on main no longer reach production. The pipeline must build, push and "
        "deploy the current commit of main.",
        "CI/CD console: the Actions runs and .github/workflows/deploy.yml.",
        info[0], info[1], info[2],
        ("the latest run in the Actions tab", "build and deploy green, and Deployment app running the image tagged with the commit SHA"),
        [("run", "The pipeline is green on the current commit", "Edit the workflow and commit to main.", pred(green)),
         ("live", "Production runs that commit", "Check the cluster tab.", pred(deployed))],
        [], setup)
    block.fix_factory = lambda: [("save_file", {"branch": "main", "path": WF, "content": fix_text(), "message": "ci: fix the deploy workflow"})]
    return block


# ═══ Ansible / AWX ══════════════════════════════════════════════════════════

def _ax():
    from apps.vmware_sim import awx_labs_ctl2 as c2
    from apps.vmware_sim import awx_labs_kit as kit
    from apps.vmware_sim import awx_world as w
    return c2, kit, w


def w_block(kind: str, version: str) -> Block:
    """An AWX release of app.conf to web01/web02. kind: "playvar", "limit", "disabled", "become"."""
    def texts():
        c2, _kit, _w = _ax()
        good = c2.DEPLOY_YML.replace('release_version: "2.5.0"', f'release_version: "{version}"')
        bad = good.replace('dest: /etc/webapp/app.conf', 'dest: /etc/webapp/app.conf.new') if kind == "playvar" else good
        return good, bad

    def setup(state):
        c2, kit, w = _ax()
        _good, bad = texts()
        jt = {"name": "Deploy release", "playbook": "deploy.yml", "become": kind != "become"}
        if kind == "limit":
            jt["limit"] = "web01"
        kit.world(state, files={"deploy.yml": bad, "templates/app.conf.j2": c2.APP_J2}, nodes=c2._web(), specs=c2._specs(),
                  groups=c2.GROUPS, jt=jt, goal={"title": f"Release {version}", "objective": f"web01 and web02 must run {version}."})
        if kind == "disabled":
            next(h for h in state["hosts"] if h["name"] == "web02")["enabled"] = False

    def released(s):
        _c2, _kit, w = _ax()
        missing = [n for n in ("web01", "web02") if f"version={version}" not in w.conf(s, n, "/etc/webapp/app.conf")]
        return ok(not missing, f"{', '.join(missing)} does not have version {version} in /etc/webapp/app.conf")

    def job(s):
        _c2, kit, _w = _ax()
        j, why = kit.latest_apply(s)
        return ok(j is not None and released(s)[0], why or "the web servers do not all run the release")

    def db_untouched(s):
        _c2, _kit, w = _ax()
        return ok(not w.conf(s, "db01", "/etc/webapp/app.conf"), "db01 was configured as a web server")
    good_text = lambda: texts()[0]  # noqa: E731
    launch = [("sync_project", {"project_id": 1}), ("launch_template", {"template_id": 1})]
    info = {
        "playvar": ("The playbook renders the template to app.conf.new, so the configuration the service reads never changes.",
                    "Fix the destination in deploy.yml, commit, sync the project and launch.", "set dest: /etc/webapp/app.conf, commit, sync, launch"),
        "limit": ("The job template carries the limit web01, so web02 is skipped on every run.",
                  "Clear the limit on the job template and launch again.", "clear Limit on 'Deploy release', launch"),
        "disabled": ("The host web02 is disabled in the inventory, so no play targets it.",
                     "Enable the host and launch again.", "Inventories > Production > Hosts: enable web02; launch"),
        "become": ("Privilege escalation is off on the job template, so writing /etc/webapp/app.conf is denied.",
                   "Enable privilege escalation on the template and launch again.", "enable Privilege Escalation on 'Deploy release', launch"),
    }[kind]
    block = Block(
        "awx", f"In AWX the job template 'Deploy release' must put version {version} into /etc/webapp/app.conf on web01 and web02.",
        "AWX: the job output, the job template, the inventory hosts and deploy.yml in the project.",
        info[0], info[1], info[2],
        ("launch Deploy release and read the recap", "ok/changed for web01 and web02, failed=0, unreachable=0"),
        [("released", f"web01 and web02 run version {version}", "Launch the template after the fix.", released),
         ("job", "The latest job is successful on the current project revision", "Sync then launch.", job)],
        [], setup, [db_untouched])

    def steps():
        _c2, _kit, _w = _ax()
        if kind == "playvar":
            return [("project_commit_file", {"project_id": 1, "path": "deploy.yml", "content": good_text()}), *launch]
        if kind == "limit":
            return [("template_save", {"template_id": 1, "limit": ""}), *launch]
        if kind == "disabled":
            return [("toggle_host", {"host_id": "h2"}), *launch]
        return [("template_save", {"template_id": 1, "become_enabled": True}), *launch]
    block.fix_factory = steps
    return block


# ═══ Datacenter / vSphere / MAAS ════════════════════════════════════════════

def d_part(kind: str, asset: str, host: str) -> Block:
    """A hardware fault on one server: "cable", "psu" or "fan"."""
    from apps.vmware_sim import datacenter_labs as dl

    def setup(state):
        srv = dl.server(state, asset)
        if kind == "cable":
            next(c for c in srv["hardware"]["cables"] if c["id"] == "NIC1-rear")["status"] = "unseated"
            srv["components"]["nic"] = "failed"
        elif kind == "psu":
            next(p for p in srv["hardware"]["psus"] if p["id"] == "PSU1")["status"] = "failed"
            srv["components"]["power"] = "failed"
        else:
            fan = srv["hardware"]["fans"][1]
            fan["status"], fan["rpm"] = "failed", 0
            srv["components"]["fan"] = "failed"

    def parts(s):
        hw = dl.server(s, asset)["hardware"]
        if kind == "cable":
            return ok(next(c for c in hw["cables"] if c["id"] == "NIC1-rear")["status"] == "seated", "the data cable is still unseated")
        rows = hw["psus"] if kind == "psu" else hw["fans"]
        return ok(all(r["status"] == "healthy" for r in rows), f"a {'power supply' if kind == 'psu' else 'fan'} is still failed")

    def health(s):
        comp = {"cable": "nic", "psu": "power", "fan": "fan"}[kind]
        srv = dl.server(s, asset)
        return ok(parts(s)[0] and srv["components"][comp] == "healthy" and srv["power_state"] == "on", "the server does not read healthy and powered on")
    info = {
        "cable": ("is unreachable on the network", "The data cable NIC1-rear is unseated.", "Rear view: plug NIC1-rear.",
                  [("plug_cable", {"asset_id": asset, "cable_id": "NIC1-rear"})]),
        "psu": ("reports lost power redundancy", "PSU1 has failed.", "Hot-swap PSU1 from the service view; the server stays on.",
                [("service_mode_action", {"asset_id": asset, "op": "hotswap_psu", "psu_id": "PSU1"})]),
        "fan": ("reports a fan fault and runs hot", "One of the chassis fans has stopped.", "Replace the failed fan.",
                [("replace_fan", {"asset_id": asset})]),
    }[kind]
    return Block(
        "datacenter", f"On the datacenter floor, the server {host} ({asset}) {info[0]}. Repair the hardware without touching other servers.",
        f"Datacenter floor: the health view and rear view of {asset}.", info[1],
        "Repair the failed part only.", info[2], (f"health view of {asset}", "all components healthy, power on"),
        [("part", "The failed part is repaired", "Service view.", parts),
         ("health", f"{asset} reads healthy and is on", "Health pill.", health)],
        info[3], setup, asset=asset)


def d_vlan(port: int, vlan: int) -> Block:
    from apps.vmware_sim import datacenter_labs_net as nl

    def setup(state):
        nl._set_port(state, nl.CORE, port, vlan=99)

    def v(s):
        return int(nl._port(s, nl.CORE, port).get("vlan") or 0)
    return Block(
        "datacenter", f"On core switch sw-core-01, Ethernet{port} was moved out of VLAN {vlan} during a change. Put it back.",
        "Switch CLI on sw-core-01: show interfaces.",
        f"Ethernet{port} is in VLAN 99.",
        "Change the access VLAN of that one port.",
        f"sw-core-01: interface Ethernet{port}; switchport access vlan {vlan}",
        ("show interfaces", f"Ethernet{port} in VLAN {vlan}"),
        [("vlan", f"Ethernet{port} is in VLAN {vlan}", f"switchport access vlan {vlan}.", lambda s: ok(v(s) == vlan, f"the port is in VLAN {v(s)}")),
         ("link", "The port carries the server VLAN and is up", "show interfaces.",
          lambda s: ok(v(s) == vlan and nl._port(s, nl.CORE, port).get("status") not in ("down", "admin_down", "disabled"),
                       "the port is not carrying traffic in the server VLAN"))],
        [("switch_cli", {"switch_id": "sw-core-01", "command": f"interface Ethernet{port}"}),
         ("switch_cli", {"switch_id": "sw-core-01", "command": f"switchport access vlan {vlan}"})], setup)


def b_deploy(hostname: str, ip: str) -> Block:
    from apps.vmware_sim import baremetal_physical as P
    from apps.vmware_sim.baremetal_labs import VAULT_MAAS

    def setup(state):
        P.init_world(state)
        P.make_machine(state, 1, hostname, power_pass=VAULT_MAAS, gpu=True)

    def m(s):
        return next(x for x in s["maas"]["machines"] if x["hostname"] == hostname)
    return Block(
        "baremetal", f"In MAAS, commission the new node {hostname} and deploy ubuntu/jammy on it (it will get {ip}).",
        "MAAS: the machine list and the machine's log.",
        "The node is only enlisted (New); MAAS cannot deploy it before commissioning.",
        "Commission, wait for Ready, then deploy the requested image.",
        f"MAAS: Commission {hostname}, then Deploy ubuntu/jammy",
        ("MAAS machine list", f"{hostname}: Deployed, Ubuntu 22.04"),
        [("commission", f"{hostname} is commissioned", "Commission.",
          lambda s: ok(m(s)["marks"].get("last_commission_ok") and m(s)["status"] in ("Ready", "Allocated", "Deploying", "Deployed"),
                       f"{hostname} has not been commissioned")),
         ("deploy", f"{hostname} is Deployed with ubuntu/jammy", "Deploy.",
          lambda s: ok(m(s)["status"] == "Deployed" and (m(s).get("deployed") or {}).get("image") == "ubuntu/jammy", f"{hostname} is {m(s)['status']}"))],
        [("maas_commission", {"machine_ids": [1]}), ("__wait__", {}), ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}),
         ("__wait__", {})], setup)


def v_vm(name: str, memory_gb: int, snapshot: str) -> Block:
    from apps.vmware_sim import vmware_labs as vl  # noqa: F401 - registry

    def vm(s):
        return next((x for x in s.get("vms", []) if x.get("name") == name), {})

    def setup(state):
        vm(state).update(power="poweredOff", memory_mb=2048)

    def on(s):
        return ok(vm(s).get("power") == "poweredOn" and vm(s).get("memory_mb", 0) >= memory_gb * 1024,
                  f"{name} is not running with {memory_gb} GB")
    return Block(
        "vmware", f"In vSphere the VM {name} was left powered off with only 2 GB. Take a snapshot named {snapshot}, give it "
        f"{memory_gb} GB and power it on.",
        f"vSphere: the summary and snapshot tab of {name}.",
        f"{name} is powered off and has 2 GB of memory.",
        "Snapshot first, edit settings while it is off, then power on.",
        f"vSphere: snapshot {snapshot}, edit {name} to {memory_gb} GB, power on",
        (f"vSphere summary of {name}", f"Powered On, {memory_gb} GB, snapshot {snapshot} listed"),
        [("snapshot", f"{name} has a snapshot named {snapshot}", "Take snapshot.",
          lambda s: ok(snapshot in [x.get("name") for x in vm(s).get("snapshots") or []], f"there is no snapshot {snapshot}")),
         ("on", f"{name} runs with {memory_gb} GB", "Edit settings, power on.", on)],
        [("take_snapshot", {"vm_name": name, "name": snapshot}), ("edit_vm", {"vm_name": name, "memory_mb": memory_gb * 1024}),
         ("power_on", {"vm_name": name})], setup)

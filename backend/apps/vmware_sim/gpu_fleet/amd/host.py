"""The host side of an AMD Instinct node: packages, amdgpu-install, DKMS, modules, groups, containers, RVS and rccl-tests.

Everything here applies only to a node built by `amd_world` (``node["managed"]``); the older ROCm topic faults keep their
own command handling. All output is simulated: no package is fetched, no module is built, no kernel runs.

Command syntax follows AMD's documentation: instinct.docs.amd.com (amdgpu package-manager install: ``amdgpu-dkms``,
``apt autoremove amdgpu-dkms``), rocm.docs.amd.com (``amdgpu-install --usecase=...``, ``amdgpu-uninstall``; amd-smi 6.4
``set`` / ``reset`` / ``metric`` flags). From memory, not checked: the ``amdgpu-install_6.4.60400-1_all.deb`` file name,
``--no-dkms``, the RVS configuration paths and the rccl-tests output columns.
"""
from __future__ import annotations

import re

from .. import load_fleet, save_fleet
from ... import gpu_ext  # noqa: F401  (the commands below wrap these modules' versions)
from ... import gpu_net  # noqa: F401
from ... import gpu_model as M
from ... import gpu_ops as ops
from ... import gpu_shell as sh
from ... import gpu_stack  # noqa: F401
from . import node as N

KERNEL_NEW = "5.15.0-105-generic"
RELEASES = {"6.2": "6.2.60200-1", "6.4": "6.4.60400-1"}
AMD_PKGS = ("amdgpu-install", "amdgpu-dkms", "rocm", "rocm-validation-suite")


def deb_name(rel: str) -> str:
    return f"amdgpu-install_{RELEASES[rel]}_all.deb"


def deb_url(rel: str) -> str:
    return f"https://repo.radeon.com/amdgpu-install/{rel}/ubuntu/jammy/{deb_name(rel)}"


def managed(S: dict) -> dict | None:
    node = load_fleet(S)
    return node if node and node.get("managed") else None


def amd_world(S: dict, *, installed: str | None = "6.2", part: str = "mi300x", user: str = "vllm") -> dict:
    """Turn the node into an 8-card Instinct host. ``installed`` is the ROCm release already on it (None: a fresh OS)."""
    node = N.new_node(part)
    node["managed"] = True
    node["pkgs"] = {"amdgpu-install": None, "amdgpu-dkms": installed, "rocm": installed, "rocm-validation-suite": None}
    node["repo"] = None
    kernel = S["host"]["kernel"]
    node["dkms"] = {installed: [kernel]} if installed else {}
    node["headers"] = [kernel]
    node["users"] = {user: [user] + (["render", "video"] if installed else [])}
    node["driver_loaded"] = bool(installed)
    node["driver_release"] = installed or ""
    node["rocm_release"] = installed or ""
    node["rocm_in_path"] = bool(installed)
    node["kfd_groups"] = bool(installed)
    for g in node["gpus"]:
        g.update(ue=0, ce=0, bad_pages=[], pending=0)
    save_fleet(S, node)
    S["gpus"], S["procs"], S["nvswitch"], S["kernlog"] = [], [], False, []
    S["drv"].update(kmod=None, lib="", modules=["amdgpu"] if installed else [], holds=[])
    S["drv"]["pkgs"] = {"docker": "24.0.7"}
    for name in [n for n in S["services"] if "nvidia" in n or "dcgm" in n]:
        del S["services"][name]
    S["docker"]["images"] = {"rocm/rocm-terminal:6.2": {"size": "4.1GB"}, "rocm/rocm-terminal:6.4": {"size": "4.4GB"}}
    S["docker"]["containers"] = []
    S["cwd"] = "/root"
    return node


def reload_driver(S: dict, node: dict) -> str | None:
    """What `modprobe amdgpu` does: load the DKMS module built for the running kernel. Returns the error text, or None."""
    kernel = S["host"]["kernel"]
    rel = node["pkgs"]["amdgpu-dkms"]
    if "amdgpu" in _blacklist(S):
        return "modprobe: ERROR: could not insert 'amdgpu': Operation not permitted (module is blacklisted in /etc/modprobe.d)"
    if not rel or kernel not in node["dkms"].get(rel, []):
        S["kernlog"].append(f"[  210.001000] modprobe: amdgpu: no DKMS module built for kernel {kernel}")
        return f"modprobe: FATAL: Module amdgpu not found in directory /lib/modules/{kernel}"
    node["driver_loaded"], node["driver_release"] = True, rel
    for g in node["gpus"]:
        g.pop("mem_reload", None)
    if "amdgpu" not in S["drv"]["modules"]:
        S["drv"]["modules"].append("amdgpu")
    S["kernlog"].append(f"[  211.000000] amdgpu: Virtual CRAT table created for GPU; amdgpu-dkms from the ROCm {rel} release loaded")
    return None


def _blacklist(S: dict) -> set[str]:
    out = set()
    for path, f in S["fs"].items():
        if path.startswith("/etc/modprobe.d/"):
            out |= set(re.findall(r"^blacklist\s+(\S+)", f["c"], re.M))
    return out


def _boot(S: dict) -> None:
    node = managed(S)
    if not node:
        return
    node["driver_loaded"] = False
    S["drv"]["modules"] = []
    S["drv"]["kmod"] = None
    if node["pkgs"]["amdgpu-dkms"]:
        reload_driver(S, node)
    for g in node["gpus"]:
        g["present"] = True


ops.BOOT_HOOKS.append(_boot)


def route(name: str):
    """Register ``fn(S, node, args, stdin, env)`` for managed AMD nodes; every other node keeps the previous command."""
    def deco(fn):
        orig = sh.COMMANDS.get(name)

        def run(S, args, stdin, env, _orig=orig, _fn=fn):
            node = managed(S)
            if node:
                return _fn(S, node, args, stdin, env)
            if _orig is None:
                return sh.fail(f"bash: {name}: command not found", 127)
            return _orig(S, args, stdin, env)

        sh.COMMANDS[name] = run
        return fn
    return deco


# ── packages ────────────────────────────────────────────────────────────────────────────────────────────────────────────
@route("wget")
def c_wget(S, node, args, stdin, env):
    url = next((a for a in args if a.startswith("http")), "")
    for rel in RELEASES:
        if url == deb_url(rel):
            path = sh.norm(S, deb_name(rel))
            M.put_file(S, path, f"simulated amdgpu-install package for ROCm {rel}")
            M.note(S, "wget", rel)
            return sh.ok(f"Saving to: '{deb_name(rel)}'\n'{deb_name(rel)}' saved (simulated download)")
    return sh.fail(f"wget: unable to resolve or fetch '{url}'. This lab only serves " + " and ".join(deb_url(r) for r in RELEASES), 4)


def _install_driver(S: dict, node: dict, rel: str, out: list[str]) -> None:
    node["pkgs"]["amdgpu-dkms"] = rel
    out.append(f"Setting up amdgpu-dkms ({RELEASES[rel]}) ...")
    kernel = S["host"]["kernel"]
    node["dkms"] = {rel: []}
    if kernel in node["headers"]:
        node["dkms"][rel] = [kernel]
        out.append(f"Building initial module for {kernel}\nDKMS: install completed.")
    else:
        out.append(f"Module build for kernel {kernel} was skipped since the kernel headers for this kernel do not seem to be installed.")


def _remove_driver(node: dict, out: list[str]) -> None:
    if node["pkgs"]["amdgpu-dkms"]:
        out.append(f"Removing amdgpu-dkms ({RELEASES[node['pkgs']['amdgpu-dkms']]}) ...")
    node["pkgs"]["amdgpu-dkms"] = None
    node["dkms"] = {}


def _remove_rocm(node: dict, out: list[str]) -> None:
    for key in ("rocm", "rocm-validation-suite"):
        if node["pkgs"][key]:
            out.append(f"Removing {key} ({RELEASES[node['pkgs'][key]]}) ...")
            node["pkgs"][key] = None
    node["rocm_in_path"], node["rocm_release"] = False, ""


def _held(S: dict, names: list[str]) -> str | None:
    held = [n for n in names if n in S["drv"].get("holds", [])]
    if held:
        return "E: Held packages were changed and -y was used without --allow-change-held-packages: " + " ".join(held)
    return None


def apt(S, node, args, stdin, env):
    words = [a for a in args if not a.startswith("-")]
    sub, names = (words[0], words[1:]) if words else ("", [])
    pkgs = node["pkgs"]
    head = ["Reading package lists... Done", "Building dependency tree... Done"]
    out = list(head)
    if sub == "update":
        rel = node["repo"]
        return sh.ok("Hit:1 http://archive.ubuntu.com/ubuntu jammy InRelease\n" +
                     (f"Get:2 https://repo.radeon.com/rocm/apt/{rel} jammy InRelease\n" if rel else "") + "Reading package lists... Done")
    if sub == "autoremove" and not names:
        return sh.ok("\n".join(head + ["0 upgraded, 0 newly installed, 0 to remove."]))
    if sub not in ("install", "remove", "purge", "autoremove"):
        return sh.fail("apt: this lab supports update, install, remove, purge and autoremove", 100)
    if sub != "install" and (why := _held(S, names)):
        return sh.fail(why, 100)
    for name in names:
        deb = re.fullmatch(r"(?:\./|/root/)amdgpu-install_(\d+\.\d+)\.\d+-1_all\.deb", name)
        if deb and sub == "install":
            rel = deb.group(1)
            if sh.read_file(S, name) is None:
                return sh.fail(f"E: Unsupported file {name} given on commandline (download it first)", 100)
            pkgs["amdgpu-install"], node["repo"] = rel, rel
            out.append(f"Setting up amdgpu-install ({RELEASES[rel]}) ...")
        elif re.fullmatch(r"linux-headers-\d+\.\d+\.\d+-\d+-generic", name):
            k = name.removeprefix("linux-headers-")
            if sub == "install" and k not in node["headers"]:
                node["headers"].append(k)
            out.append(("Setting up " if sub == "install" else "Removing ") + name + " ...")
        elif name == "amdgpu-install" and sub != "install":
            pkgs["amdgpu-install"], node["repo"] = None, None
            out.append("Removing amdgpu-install ...")
        elif name in ("amdgpu-dkms", "rocm", "rocm-validation-suite"):
            if sub == "install":
                rel = node["repo"]
                if not rel:
                    return sh.fail(f"E: Unable to locate package {name} (no AMD repository is configured: install amdgpu-install first)", 100)
                if pkgs[name] and pkgs[name] != rel and name in S["drv"].get("holds", []):
                    return sh.fail(_held(S, [name]), 100)
                if name == "amdgpu-dkms":
                    _install_driver(S, node, rel, out)
                else:
                    pkgs[name] = rel
                    if name == "rocm":
                        node["rocm_in_path"], node["rocm_release"] = True, rel
                    out.append(f"Setting up {name} ({RELEASES[rel]}) ...")
            elif name == "amdgpu-dkms":
                _remove_driver(node, out)
            elif name == "rocm":
                _remove_rocm(node, out)
            else:
                pkgs[name] = None
                out.append(f"Removing {name} ...")
        else:
            return sh.fail(f"E: Unable to locate package {name}", 100)
        M.note(S, f"apt-{sub}", name)
    return sh.ok("\n".join(out))


route("apt-get")(apt)
route("apt")(apt)


@route("amdgpu-install")
def c_amdgpu_install(S, node, args, stdin, env):
    rel = node["pkgs"]["amdgpu-install"]
    if not rel:
        return sh.fail("bash: amdgpu-install: command not found", 127)
    if "--list-usecase" in args:
        return sh.ok("dkms: kernel driver only\nrocm: ROCm user space (with the kernel driver unless --no-dkms)")
    if "--uninstall" in args:
        return _uninstall(S, node)
    usecase = next((a.split("=", 1)[1] for a in args if a.startswith("--usecase=")), "")
    cases = {c for c in usecase.split(",") if c}
    if not cases or cases - {"rocm", "dkms"}:
        return sh.fail("amdgpu-install: this lab supports --usecase=rocm, --usecase=dkms and --usecase=rocm,dkms (see --list-usecase)", 1)
    held = [n for n in ("amdgpu-dkms", "rocm") if n in S["drv"].get("holds", []) and node["pkgs"][n] != rel]
    if held:
        return sh.fail("amdgpu-install: these packages are held back: " + " ".join(held), 1)
    out = ["Reading package lists... Done"]
    if "--no-dkms" not in args:
        _install_driver(S, node, rel, out)
    if "rocm" in cases:
        node["pkgs"]["rocm"], node["rocm_in_path"], node["rocm_release"] = rel, True, rel
        out.append(f"Setting up rocm ({RELEASES[rel]}) ...")
    M.note(S, "amdgpu-install", ",".join(sorted(cases)))
    out.append("Done (simulated). A new kernel driver takes effect after a reboot.")
    return sh.ok("\n".join(out))


def _uninstall(S, node):
    held = [n for n in ("amdgpu-dkms", "rocm") if n in S["drv"].get("holds", [])]
    if held:
        return sh.fail("amdgpu-uninstall: held packages block the removal: " + " ".join(held), 1)
    out = ["Reading package lists... Done"]
    _remove_rocm(node, out)
    _remove_driver(node, out)
    M.note(S, "amdgpu-uninstall")
    return sh.ok("\n".join(out))


@route("amdgpu-uninstall")
def c_amdgpu_uninstall(S, node, args, stdin, env):
    if not node["pkgs"]["amdgpu-install"] and not node["pkgs"]["amdgpu-dkms"] and not node["pkgs"]["rocm"]:
        return sh.fail("bash: amdgpu-uninstall: command not found", 127)
    return _uninstall(S, node)


@route("dpkg")
def c_dpkg(S, node, args, stdin, env):
    if "-l" not in args:
        return sh.fail("dpkg: this lab supports 'dpkg -l'", 1)
    rows = ["||/ Name                      Version"]
    rows += [f"ii  {n:<25} {RELEASES[node['pkgs'][n]]}" for n in AMD_PKGS if node["pkgs"][n]]
    rows.append("ii  docker-ce                 24.0.7")
    M.note(S, "dpkg-l")
    return sh.ok("\n".join(rows))


@route("apt-cache")
def c_apt_cache(S, node, args, stdin, env):
    if args[:1] != ["policy"] or len(args) != 2 or args[1] not in AMD_PKGS:
        return sh.fail("apt-cache: this lab supports 'apt-cache policy " + "|".join(AMD_PKGS) + "'", 100)
    inst, repo = node["pkgs"][args[1]], node["repo"]
    return sh.ok(f"{args[1]}:\n  Installed: {RELEASES[inst] if inst else '(none)'}\n  Candidate: {RELEASES[repo] if repo else '(none)'}")


@route("apt-mark")
def c_apt_mark(S, node, args, stdin, env):
    words = [a for a in args if not a.startswith("-")]
    sub, names = (words[0], words[1:]) if words else ("", [])
    holds = S["drv"].setdefault("holds", [])
    if sub == "showhold":
        return sh.ok("\n".join(holds))
    if sub not in ("hold", "unhold") or not names or any(n not in AMD_PKGS for n in names):
        return sh.fail("apt-mark: this lab supports 'apt-mark hold|unhold|showhold " + "|".join(AMD_PKGS) + "'", 100)
    for n in names:
        if sub == "hold" and n not in holds:
            holds.append(n)
        if sub == "unhold" and n in holds:
            holds.remove(n)
    M.note(S, "apt-mark", sub)
    return sh.ok("\n".join(f"{n} set on hold." if sub == "hold" else f"Canceled hold on {n}." for n in names))


# ── modules, DKMS, groups ───────────────────────────────────────────────────────────────────────────────────────────────
@route("dkms")
def c_dkms(S, node, args, stdin, env):
    sub = args[0] if args else ""
    if sub == "status":
        M.note(S, "dkms-status")
        return sh.ok("\n".join(f"amdgpu/{RELEASES[r]}, {k}, x86_64: installed" for r, ks in node["dkms"].items() for k in ks))
    if sub != "autoinstall":
        return sh.fail("dkms: this lab supports 'dkms status' and 'dkms autoinstall' on this node", 1)
    rel, kernel = node["pkgs"]["amdgpu-dkms"], S["host"]["kernel"]
    if not rel:
        return sh.ok("")
    if kernel not in node["headers"]:
        return sh.fail(f"Error! Your kernel headers for kernel {kernel} cannot be found.\nPlease install the linux-headers-{kernel} package.", 1)
    if kernel not in node["dkms"].setdefault(rel, []):
        node["dkms"][rel].append(kernel)
    M.note(S, "dkms-build", kernel)
    return sh.ok(f"Building module for amdgpu/{RELEASES[rel]} on {kernel}\nDKMS: install completed.")


@route("modprobe")
def c_modprobe(S, node, args, stdin, env):
    names = [a for a in args if not a.startswith("-")]
    if names != ["amdgpu"]:
        return sh.fail("modprobe: this lab loads and unloads only amdgpu", 1)
    if "-r" in args:
        return c_rmmod(S, node, names, stdin, env)
    why = reload_driver(S, node) if not node["driver_loaded"] else None
    M.note(S, "modprobe", "amdgpu")
    return sh.fail(why, 1) if why else sh.ok("")


@route("rmmod")
def c_rmmod(S, node, args, stdin, env):
    if "amdgpu" not in args or not node["driver_loaded"]:
        return sh.fail(f"rmmod: ERROR: Module {args[-1] if args else ''} is not currently loaded", 1)
    if S["procs"]:
        return sh.fail("rmmod: ERROR: Module amdgpu is in use", 1)
    node["driver_loaded"] = False
    S["drv"]["modules"] = [m for m in S["drv"]["modules"] if m != "amdgpu"]
    M.note(S, "rmmod", "amdgpu")
    return sh.ok("")


@route("lsmod")
def c_lsmod(S, node, args, stdin, env):
    M.note(S, "lsmod")
    rows = ["Module                  Size  Used by"]
    if node["driver_loaded"]:
        rows += ["amdgpu               18874368  0", "amdxcp                  12288  1 amdgpu", "gpu_sched               61440  2 amdgpu,amdxcp"]
    return sh.ok("\n".join(rows))


@route("modinfo")
def c_modinfo(S, node, args, stdin, env):
    rel, kernel = node["pkgs"]["amdgpu-dkms"], S["host"]["kernel"]
    if args[-1:] != ["amdgpu"] or not rel or kernel not in node["dkms"].get(rel, []):
        return sh.fail(f"modinfo: ERROR: Module {args[-1] if args else ''} not found.")
    return sh.ok(f"filename:       /lib/modules/{kernel}/updates/dkms/amdgpu.ko\nversion:        from the ROCm {rel} release\nlicense:        GPL and additional rights")


@route("usermod")
def c_usermod(S, node, args, stdin, env):
    if len(args) != 3 or args[0] not in ("-aG", "-a") or args[2] not in node["users"]:
        return sh.fail("usermod: this lab supports 'usermod -aG render,video <user>'", 1)
    groups = node["users"][args[2]]
    for g in args[1].split(","):
        if g not in ("render", "video"):
            return sh.fail(f"usermod: group '{g}' is not one this lab manages", 6)
        if g not in groups:
            groups.append(g)
    node["kfd_groups"] = "render" in groups
    M.note(S, "usermod", args[2])
    return sh.ok("")


def _id(S, node, args, stdin, env):
    if not args:
        return sh.ok("uid=0(root) gid=0(root) groups=0(root)")
    who = args[-1]
    if who not in node["users"]:
        return sh.fail(f"id: '{who}': no such user", 1)
    M.note(S, "id", who)
    return sh.ok(f"uid=999({who}) gid=999({who}) groups=" + ",".join({"render": "109(render)", "video": "44(video)"}.get(g, f"999({g})")
                                                                 for g in node["users"][who]))


route("id")(_id)


# ── containers ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def run_container(S, node, args: list[str]) -> sh.R:
    devices, groups, rest, i = set(), set(), [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("--device"):
            v = a.split("=", 1)[1] if "=" in a else args[i + 1]
            i += 1 if "=" in a else 2
            devices.add(v.split(":")[0])
            continue
        if a.startswith("--group-add"):
            v = a.split("=", 1)[1] if "=" in a else args[i + 1]
            i += 1 if "=" in a else 2
            groups.add(v)
            continue
        if a == "--name":
            rest.append(("name", args[i + 1]))
            i += 2
            continue
        if a in ("--rm", "-d", "-it", "-i", "-t") or a.startswith(("--security-opt", "--ipc", "--shm-size")):
            i += 1
            continue
        break
    tail = args[i:]
    if not tail or tail[0] not in S["docker"]["images"]:
        return sh.fail("docker: Unable to find image (this lab has " + ", ".join(S["docker"]["images"]) + ")", 125)
    image, cmd = tail[0], tail[1:] or ["rocminfo"]
    name = dict(rest).get("name", "")
    ready = node["driver_loaded"] and {"/dev/kfd", "/dev/dri"} <= devices and bool(groups & {"video", "render"})
    if "-d" in args:
        S["docker"]["containers"] = [c for c in S["docker"]["containers"] if c["name"] != name]
        S["docker"]["containers"].append({"name": name or "rocm", "image": image, "running": True, "gpus": ready})
        M.note(S, "docker-run-gpu" if ready else "docker-run-nogpu", name)
        return sh.ok(M.h("amd-ctr", name, image)[:64])
    M.note(S, "docker-run-gpu" if ready else "docker-run-fail", image)
    if "/dev/kfd" not in devices:
        return sh.fail("ERROR: cannot open /dev/kfd: No such file or directory (the container has no compute device; pass --device=/dev/kfd)", 1)
    if "/dev/dri" not in devices:
        return sh.fail("ERROR: no render nodes: /dev/dri is not in the container (pass --device=/dev/dri)", 1)
    if not groups & {"video", "render"}:
        return sh.fail("ERROR: cannot open /dev/dri/renderD128: Permission denied (add --group-add video)", 1)
    if not node["driver_loaded"]:
        return sh.fail("ERROR: the host amdgpu driver is not loaded; a container cannot bring its own kernel driver", 1)
    if cmd[0] not in ("rocminfo", "rocm-smi", "amd-smi"):
        return sh.fail("docker: this lab runs rocminfo, rocm-smi or amd-smi inside the container", 126)
    held = node["rocm_in_path"], node["kfd_groups"]
    node["rocm_in_path"], node["kfd_groups"] = True, True  # the image carries its own user space
    res = sh.COMMANDS[cmd[0]](S, cmd[1:], "", {})
    node["rocm_in_path"], node["kfd_groups"] = held
    return res


@route("docker")
def c_docker(S, node, args, stdin, env):
    if args[:1] == ["run"]:
        return run_container(S, node, args[1:])
    if args[:1] == ["ps"]:
        M.note(S, "docker-ps")
        return sh.ok("\n".join(["CONTAINER ID   IMAGE   STATUS   NAMES"] + [
            f"{M.h('amd-ctr', c['name'], c['image'])[:12]}   {c['image']}   Up   {c['name']}" for c in S["docker"]["containers"] if c["running"]]))
    if args[:1] == ["rm"]:
        names = [a for a in args[1:] if not a.startswith("-")]
        S["docker"]["containers"] = [c for c in S["docker"]["containers"] if c["name"] not in names]
        return sh.ok("\n".join(names))
    if args[:1] == ["images"]:
        return sh.ok("\n".join(["REPOSITORY:TAG            SIZE"] + [f"{k}   {v['size']}" for k, v in S["docker"]["images"].items()]))
    return sh.fail("docker: on this node the lab supports run, ps, rm and images", 1)


# ── validation and collectives ──────────────────────────────────────────────────────────────────────────────────────────
@route("rvs")
def c_rvs(S, node, args, stdin, env):
    if not node["pkgs"]["rocm-validation-suite"]:
        return sh.fail("bash: rvs: command not found (apt-get install rocm-validation-suite)", 127)
    if not node["driver_loaded"]:
        return sh.fail("RVS: no AMD GPU found (is amdgpu loaded?)", 1)
    cards = N.present(node)
    if args == ["-g"]:
        M.note(S, "rvs-list")
        return sh.ok("Supported GPUs available:\n" + "\n".join(f"{g['bdf']} - GPU[ {g['idx']}] {N.sku(node)['name']}" for g in cards))
    if args[:1] == ["-r"] and len(args) == 2:
        bad = [g for g in cards if g["pending"] or g["xgmi_down"] or g["perf"] == "low"]
        lines = ["rvs run level " + args[1] + " (SIMULATED: nothing is executed on any GPU)"]
        lines += [f"[RESULT] gpu {g['idx']} {g['bdf']}: " + ("FAIL" if g in bad else "PASS") for g in cards]
        S["rvs_last"] = {"ok": not bad and len(cards) == 8, "t": S["clock"]}
        M.note(S, "rvs-run", "pass" if S["rvs_last"]["ok"] else "fail")
        return sh.ok("\n".join(lines)) if not bad else sh.R("\n".join(lines) + "\n", "", 1)
    return sh.fail("rvs: this lab supports 'rvs -g' and 'rvs -r <level>'", 1)


@route("all_reduce_perf")
def c_rccl_tests(S, node, args, stdin, env):
    if "-g" not in args:
        return sh.fail("all_reduce_perf: usage: all_reduce_perf -b 8 -e 1G -f 2 -g <ngpus>   (rccl-tests)", 1)
    if not node["driver_loaded"] or not node["kfd_groups"] or not node["rocm_in_path"]:
        return sh.fail("rccl-tests: hipGetDeviceCount failed: no ROCm device is visible (check the driver, groups and ROCm install)", 1)
    want = int(args[args.index("-g") + 1])
    vis = env.get("ROCR_VISIBLE_DEVICES") or env.get("HIP_VISIBLE_DEVICES")
    have = len([v for v in vis.split(",") if v.strip()]) if vis else len(N.logical(node))
    if want > have:
        return sh.fail(f"rccl-tests: requested {want} GPUs but only {have} are visible to this process", 1)
    ifname = env.get("NCCL_SOCKET_IFNAME", "")
    if ifname and ifname.lstrip("=^") not in ("eth0", "enp1s0f0"):
        return sh.fail(f"NCCL WARN Bootstrap : no socket interface found (NCCL_SOCKET_IFNAME={ifname})", 1)
    p2p_off = env.get("NCCL_P2P_DISABLE") == "1"
    down = any(g["xgmi_down"] for g in N.present(node))
    bus = 12.0 if p2p_off else (90.0 if down else 280.0)
    S["rccl_last"] = {"bus": bus, "gpus": want, "t": S["clock"]}
    M.note(S, "rccl-test", bus)
    head = ["# rccl-tests (SIMULATED OUTPUT: no GPU exists; bandwidth is computed from the configuration, not measured)",
            "#      size       count    type   redop     time(us)  algbw(GB/s)  busbw(GB/s)"]
    rows = []
    for size, scale in ((1048576, 0.08), (16777216, 0.6), (268435456, 0.95), (1073741824, 1.0)):
        bw = bus * scale
        alg = bw / (2 * (want - 1) / want) if want > 1 else bw
        rows.append(f"{size:>11}{size // 4:>12}   float     sum{size / (alg * 1e3):>12.1f}{alg:>13.2f}{bw:>13.2f}")
    return sh.ok("\n".join(head + rows + [f"# Avg bus bandwidth    : {bus * 0.74:.2f}"]))

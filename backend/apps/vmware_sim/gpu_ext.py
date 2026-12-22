"""Extra engine surface of the GPU node model for the second batch of labs: the pieces of a real GPU host that earlier labs did not need.

* kernel modules at boot: nouveau binding the GPUs until it is blacklisted *and the initramfs is rebuilt*, and the DKMS build that
  a kernel update leaves behind (`dkms status|autoinstall|install`, linux-headers packages, `update-initramfs -u`);
* package holds (`apt-mark hold|unhold|showhold`) and a CUDA toolkit layout (`update-alternatives`, `nvcc`, `ldconfig -p`,
  cuDNN, the PATH / LD_LIBRARY_PATH a login shell gets from /etc/profile.d);
* the CDI side of the NVIDIA Container Toolkit (`nvidia-ctk cdi generate|list`);
* a display manager that keeps a graphics process on one GPU (`gdm`).

Everything is computed from the node state, like the rest of the model; no real module is built or loaded.
"""

from __future__ import annotations

import re

from . import gpu_model as M
from . import gpu_net as net
from . import gpu_ops as ops
from . import gpu_shell as sh
from .gpu_shell import R, cmd, fail, flags_and_args, ok

# ── modprobe.d, initramfs, nouveau ──────────────────────────────────────────────────────────────────────────────────────


def modprobe_blacklist(S: dict) -> list[str]:
    out: set[str] = set()
    for path, node in S["fs"].items():
        if path.startswith("/etc/modprobe.d/") and path.endswith(".conf"):
            for ln in node["c"].splitlines():
                ln = ln.strip()
                m = re.match(r"^blacklist\s+(\S+)", ln)
                if m:
                    out.add(m.group(1).replace("-", "_"))
                m = re.match(r"^install\s+(\S+)\s+/bin/(?:true|false)\s*$", ln)
                if m:
                    out.add(m.group(1).replace("-", "_"))
    return sorted(out)


def initramfs_blacklist(S: dict) -> list[str]:
    return list(S.setdefault("boot_state", {}).get("initramfs_blacklist") or [])


@cmd("update-initramfs")
def c_update_initramfs(S, args, stdin, env):
    fl, val, pos = flags_and_args(args, "k")
    if not ({"u", "c"} & fl):
        return fail("update-initramfs: Error: please specify -c (create) or -u (update)", 1)
    k = val.get("k") or S["host"]["kernel"]
    S.setdefault("boot_state", {})["initramfs_blacklist"] = modprobe_blacklist(S)
    M.note(S, "initramfs")
    return ok(f"update-initramfs: Generating /boot/initrd.img-{k}")


def nouveau_guard(S: dict) -> str | None:
    if "nouveau" in S["drv"]["modules"]:
        S["kernlog"].append(f"[{S['clock'] % 100000}.600000] NVRM: The NVIDIA probe routine was not called for {len(S['gpus'])} device(s).")
        S["kernlog"].append(f"[{S['clock'] % 100000}.600100] NVRM: This can occur when another driver (nouveau) was loaded and obtained ownership of the NVIDIA device(s).")
        return "modprobe: ERROR: could not insert 'nvidia': No such device"
    return None


def dkms_missing(S: dict) -> bool:
    dk = S["drv"].get("dkms")
    return bool(dk) and S["host"]["kernel"] not in dk.get(S["drv"]["lib"], [])


def dkms_guard(S: dict) -> str | None:
    if dkms_missing(S):
        S["kernlog"].append(f"[{S['clock'] % 100000}.700000] modprobe: nvidia: module not found for kernel {S['host']['kernel']}")
        return f"modprobe: FATAL: Module nvidia not found in directory /lib/modules/{S['host']['kernel']}"
    return None


def boot_modules(S: dict) -> None:
    if S["drv"].get("nouveau_present") and "nouveau" not in initramfs_blacklist(S):
        S["drv"]["modules"] = ["nouveau"]
        S["drv"]["kmod"] = None
        S["kernlog"].append("[    4.118204] nouveau 0000:07:00.0: NVIDIA GA100 (170000a1)")
        S["kernlog"].append("[    4.431177] nouveau 0000:07:00.0: bios: version 92.00.36.00.01")
    elif dkms_missing(S):
        S["drv"]["modules"] = []
        S["drv"]["kmod"] = None
        S["kernlog"].append(f"[    4.2] nvidia: no module built for kernel {S['host']['kernel']}; the DKMS build was never run for it")


ops.MODPROBE_GUARDS += [nouveau_guard, dkms_guard]
ops.BOOT_HOOKS.append(boot_modules)


@cmd("dkms")
def c_dkms(S, args, stdin, env):
    d = S["drv"]
    dk = d.setdefault("dkms", {})
    sub = args[0] if args else ""
    fl, val, pos = flags_and_args(args[1:], "mvk")
    kernel = val.get("k") or S["host"]["kernel"]
    if sub == "status":
        M.note(S, "dkms-status")
        return ok("\n".join(f"nvidia/{ver}, {k}, x86_64: installed" for ver, ks in sorted(dk.items()) for k in ks) or "")
    if sub in ("autoinstall", "install", "build"):
        ver = val.get("v") or d["lib"]
        if sub != "autoinstall" and val.get("m", "nvidia") != "nvidia":
            return fail(f"Error! Could not find module source for {val.get('m')}/{ver}.", 1)
        if ver not in dk and ver != d["lib"]:
            return fail(f"Error! Could not find module source for nvidia/{ver}.", 1)
        if kernel not in d.get("headers", []):
            M.note(S, "dkms-fail", kernel)
            return fail(f"Error! Your kernel headers for kernel {kernel} cannot be found at /lib/modules/{kernel}/build or /lib/modules/{kernel}/source.\n"
                        f"Please install the linux-headers-{kernel} package or use the --kernelsourcedir option to tell DKMS where it's located.", 1)
        if kernel in dk.get(ver, []):
            return ok(f"Error! nvidia/{ver} already installed on kernel {kernel}", ) if sub == "install" else ok("")
        dk.setdefault(ver, []).append(kernel)
        M.note(S, "dkms-build", kernel)
        return ok(f"Sign command: /lib/modules/{kernel}/build/scripts/sign-file\nBuilding module:\ncleaning build area...\nmake -j128 KERNELRELEASE={kernel} -C /lib/modules/{kernel}/build M=/var/lib/dkms/nvidia/{ver}/build...\n"
                  f"Building for {kernel}\nnvidia.ko:\nRunning module version sanity check.\nInstalling to /lib/modules/{kernel}/updates/dkms/\ndepmod...\nDKMS: install completed.")
    return fail("dkms: this lab supports 'dkms status', 'dkms autoinstall' and 'dkms install -m nvidia -v <version> -k <kernel>'", 1)


# ── package holds and extra packages ────────────────────────────────────────────────────────────────────────────────────
EXTRA_PKGS = {"libcudnn9-cuda-12", "libcudnn8", "cuda-toolkit-12-4", "cuda-toolkit-11-8"}


def known_pkg(name: str) -> bool:
    return name in ops.PKGS or name in EXTRA_PKGS or re.fullmatch(r"linux-headers-\d+\.\d+\.\d+-\d+-generic", name) is not None


def _pkg_names(args: list[str]) -> tuple[str, list[str]]:
    pos = [a for a in args if not a.startswith("-")]
    return (pos[0] if pos else ""), pos[1:]


_orig_apt = ops.COMMANDS["apt-get"]


def c_apt_ext(S, args, stdin, env):
    sub, pk = _pkg_names(args)
    d = S["drv"]
    if sub in ("install", "remove"):
        held = [n for n in pk if n in d.get("holds", [])]
        if held and "--allow-change-held-packages" not in args:
            return fail("E: Held packages were changed and -y was used without --allow-change-held-packages.", 100) if "-y" in args or "--yes" in args else \
                fail(f"The following packages have been kept back:\n  {' '.join(held)}\nE: Held packages were changed and -y was used without --allow-change-held-packages.", 100)
        extras = [n for n in pk if n in EXTRA_PKGS or n.startswith("linux-headers-")]
        if extras:
            out = ["Reading package lists... Done", "Building dependency tree... Done"]
            for n in pk:
                if not known_pkg(n):
                    return fail(f"E: Unable to locate package {n}", 100)
            for n in pk:
                if n in ops.PKGS:
                    return _orig_apt(S, args, stdin, env)
                cu = S.setdefault("cuda", {"toolkits": [], "alt": None, "cudnn": None})
                if sub == "remove":
                    if n.startswith("cuda-toolkit-"):
                        v = n.replace("cuda-toolkit-", "").replace("-", ".")
                        if v in cu["toolkits"]:
                            cu["toolkits"].remove(v)
                        out.append(f"Removing {n} ...")
                    continue
                m = re.fullmatch(r"linux-headers-(\d+\.\d+\.\d+-\d+-generic)", n)
                if m:
                    d.setdefault("headers", [])
                    if m.group(1) not in d["headers"]:
                        d["headers"].append(m.group(1))
                    out.append(f"Setting up {n} ({m.group(1).split('-generic')[0]}.114) ...")
                elif n.startswith("cuda-toolkit-"):
                    v = n.replace("cuda-toolkit-", "").replace("-", ".")
                    if v not in cu["toolkits"]:
                        cu["toolkits"].append(v)
                    cu["alt"] = cu["alt"] or v
                    out.append(f"Setting up {n} ({v}.1-1) ...")
                elif n.startswith("libcudnn"):
                    cu["cudnn"] = "9" if n.startswith("libcudnn9") else "8"
                    out.append(f"Setting up {n} ({cu['cudnn']}.1.0.70-1) ...\nProcessing triggers for libc-bin ...")
                M.note(S, "apt-install", n)
            return ok("\n".join(out))
    return _orig_apt(S, args, stdin, env)


ops.COMMANDS["apt-get"] = ops.COMMANDS["apt"] = c_apt_ext


@cmd("apt-mark")
def c_apt_mark(S, args, stdin, env):
    sub, pk = _pkg_names(args)
    holds = S["drv"].setdefault("holds", [])
    if sub == "showhold":
        M.note(S, "apt-showhold")
        return ok("\n".join(holds))
    if sub in ("hold", "unhold"):
        if not pk:
            return fail("E: No packages found", 100)
        out = []
        for n in pk:
            if not known_pkg(n):
                return fail(f"E: Unable to locate package {n}", 100)
            if sub == "hold":
                if n not in holds:
                    holds.append(n)
                out.append(f"{n} set on hold.")
            else:
                if n in holds:
                    holds.remove(n)
                out.append(f"Canceled hold on {n}.")
        M.note(S, "apt-mark", sub)
        return ok("\n".join(out))
    return fail("apt-mark: this lab supports 'apt-mark hold|unhold|showhold <package>'", 100)


# ── CUDA toolkit layout ─────────────────────────────────────────────────────────────────────────────────────────────────
def cuda_state(S: dict) -> dict | None:
    return S.get("cuda")


def alt_version(S: dict) -> str | None:
    c = cuda_state(S)
    return c["alt"] if c and c["alt"] in c["toolkits"] else None


def path_toolkit(S: dict, token: str) -> str | None:
    """Version of the toolkit a PATH / LD_LIBRARY_PATH entry points at (None when it points at nothing installed)."""
    m = re.match(r"^/usr/local/cuda(?:-(\d+\.\d+))?/(bin|lib64)/?$", token)
    if not m:
        return None
    v = m.group(1) or alt_version(S)
    c = cuda_state(S)
    return v if c and v in c["toolkits"] else None


def nvcc_version(S: dict, env: dict) -> str | None:
    for tok in (env.get("PATH") or "").split(":"):
        if tok.rstrip("/").endswith("/bin") and tok.startswith("/usr/local/cuda"):
            v = path_toolkit(S, tok)
            if v:
                return v
    return None


def cudart_majors(S: dict, env: dict) -> set[int]:
    out = set()
    for tok in (env.get("LD_LIBRARY_PATH") or "").split(":"):
        v = path_toolkit(S, tok) if tok.rstrip("/").endswith("lib64") else None
        if v:
            out.add(int(v.split(".")[0]))
    return out


@cmd("nvcc")
def c_nvcc(S, args, stdin, env):
    v = nvcc_version(S, env)
    if v is None:
        return fail("bash: nvcc: command not found", 127)
    M.note(S, "nvcc", v)
    return ok(f"nvcc: NVIDIA (R) Cuda compiler driver\nCopyright (c) 2005-2024 NVIDIA Corporation\nBuilt on Thu_Mar_28_02:18:24_PDT_2024\nCuda compilation tools, release {v}, V{v}.131\nBuild cuda_{v}.r{v}/compiler.34097967_0")


@cmd("update-alternatives")
def c_update_alternatives(S, args, stdin, env):
    c = cuda_state(S)
    if not c or "cuda" not in args:
        return fail("update-alternatives: error: no alternatives for " + (args[-1] if args else "") , 2)
    if "--display" in args:
        M.note(S, "alt-display")
        rows = ["cuda - " + ("manual" if c.get("manual") else "auto") + " mode", f"  link currently points to /usr/local/cuda-{c['alt']}", "  link cuda is /usr/local/cuda"]
        for v in sorted(c["toolkits"]):
            rows.append(f"/usr/local/cuda-{v} - priority {int(v.replace('.', ''))}")
        return ok("\n".join(rows))
    if "--set" in args:
        i = args.index("--set")
        tgt = args[i + 2] if len(args) > i + 2 else ""
        m = re.fullmatch(r"/usr/local/cuda-(\d+\.\d+)/?", tgt)
        if not m or m.group(1) not in c["toolkits"]:
            return fail(f"update-alternatives: error: alternative {tgt} for cuda not registered; not setting", 2)
        c["alt"], c["manual"] = m.group(1), True
        M.note(S, "alt-set", m.group(1))
        return ok(f"update-alternatives: using /usr/local/cuda-{m.group(1)} to provide /usr/local/cuda (cuda) in manual mode")
    return fail("update-alternatives: this lab supports '--display cuda' and '--set cuda /usr/local/cuda-X.Y'", 2)


@cmd("ln")
def c_ln(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    c = cuda_state(S)
    if c and len(pos) == 2 and sh.norm(S, pos[1]).rstrip("/") == "/usr/local/cuda" and "s" in fl:
        m = re.fullmatch(r"/usr/local/cuda-(\d+\.\d+)/?", pos[0])
        if not m or m.group(1) not in c["toolkits"]:
            return fail(f"ln: failed to create symbolic link '/usr/local/cuda': target {pos[0]} is not an installed toolkit", 1)
        c["alt"], c["manual"] = m.group(1), True
        M.note(S, "alt-set", m.group(1))
        return R()
    return fail("ln: this lab supports only 'ln -sfn /usr/local/cuda-X.Y /usr/local/cuda'", 1)


@cmd("readlink")
def c_readlink(S, args, stdin, env):
    _, _, pos = flags_and_args(args)
    c = cuda_state(S)
    if c and pos and sh.norm(S, pos[-1]).rstrip("/") == "/usr/local/cuda" and c["alt"]:
        return ok(f"/usr/local/cuda-{c['alt']}" if "-f" in args else "/etc/alternatives/cuda")
    return R("", "", 1)


_orig_ls = sh.COMMANDS["ls"]


def c_ls_ext(S, args, stdin, env):
    c = cuda_state(S)
    pos = [a for a in args if not a.startswith("-")]
    if c and pos and any(sh.norm(S, p).rstrip("/") == "/usr/local/cuda" for p in pos) and any(a.startswith("-") and "l" in a and "d" in a for a in args):
        return ok(f"lrwxrwxrwx 1 root root 22 Oct 12 09:12 /usr/local/cuda -> /etc/alternatives/cuda")
    return _orig_ls(S, args, stdin, env)


sh.COMMANDS["ls"] = c_ls_ext


@cmd("ldconfig")
def c_ldconfig(S, args, stdin, env):
    c = cuda_state(S)
    if "-p" in args:
        rows = ["", "\tlibnvidia-ml.so.1 (libc6,x86-64) => /usr/lib/x86_64-linux-gnu/libnvidia-ml.so.1"]
        if c and c.get("cudnn"):
            n = c["cudnn"]
            rows += [f"\tlibcudnn.so.{n} (libc6,x86-64) => /usr/lib/x86_64-linux-gnu/libcudnn.so.{n}"]
        for v in sorted((c or {}).get("toolkits", [])):
            rows.append(f"\tlibcudart.so.{v.split('.')[0]} (libc6,x86-64) => /usr/local/cuda-{v}/targets/x86_64-linux/lib/libcudart.so.{v.split('.')[0]}")
        rows[0] = f"{len(rows) - 1} libs found in cache `/etc/ld.so.cache'"
        M.note(S, "ldconfig-p")
        return ok("\n".join(rows))
    return R()


def cuda_build(S: dict, prog: dict, argv: list[str]) -> R:
    """/opt/build/build_ext.sh: compile a Hopper (sm_90a) CUDA extension, run its test binary, import the framework that links cuDNN 9."""
    env = sh.env_of(S)
    v = nvcc_version(S, env)
    if v is None:
        return fail("build_ext.sh: nvcc: command not found (is /usr/local/cuda/bin on PATH and a toolkit selected?)", 127)
    if int(v.split(".")[0]) < 12:
        M.note(S, "cuda-build-fail", "nvcc")
        return fail(f"nvcc fatal   : Unsupported gpu architecture 'compute_90a'\nbuild_ext.sh: nvcc {v} cannot target the H100 (sm_90a needs CUDA 12.0 or newer)", 1)
    if 12 not in cudart_majors(S, env):
        M.note(S, "cuda-build-fail", "ldpath")
        return fail(f"build_ext.sh: compiled with nvcc {v}\n./ext_test: error while loading shared libraries: libcudart.so.12: cannot open shared object file: No such file or directory", 127)
    cu = cuda_state(S) or {}
    if cu.get("cudnn") != "9":
        M.note(S, "cuda-build-fail", "cudnn")
        return fail(f"build_ext.sh: compiled with nvcc {v}, ext_test ok\nImportError: libcudnn.so.9: cannot open shared object file: No such file or directory\n(the framework wheel is linked against cuDNN 9; ldconfig -p shows {cu.get('cudnn') and 'libcudnn.so.' + cu['cudnn'] or 'no cuDNN'})", 1)
    M.note(S, "cuda-build-ok", v)
    S["job_ok"] = True
    return ok(f"build_ext.sh: nvcc {v} built attn_ext (sm_90a); ext_test ran 1 kernel on GPU 0: OK; framework import with cuDNN 9: OK  (smoke test; modelled)")


# ── CDI ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
CDI_PATH = "/etc/cdi/nvidia.yaml"


def cdi_spec_version(S: dict) -> str | None:
    node = S["fs"].get(CDI_PATH)
    if node is None:
        return None
    m = re.search(r"libnvidia-ml\.so\.(\d+\.\d+\.\d+)", node["c"])
    return m.group(1) if m else ""


def cdi_devices(S: dict) -> list[str]:
    node = S["fs"].get(CDI_PATH)
    if node is None or "kind: nvidia.com/gpu" not in node["c"]:
        return []
    return re.findall(r"^- name: \"?([\w.-]+)\"?\s*$", node["c"], re.M)


def cdi_generate(S: dict, args: list[str]) -> R:
    d = S["drv"]
    if not d["pkgs"].get("nvidia-container-toolkit"):
        return fail("bash: nvidia-ctk: command not found", 127)
    if not d["kmod"] or d["kmod"] != d["lib"]:
        return fail("ERROR: failed to generate CDI spec: failed to create device library: failed to load NVML: libnvidia-ml.so.1: driver/library version mismatch", 1)
    out = next((a.split("=", 1)[1] for a in args if a.startswith("--output=")), next((args[i + 1] for i, a in enumerate(args) if a == "--output" and i + 1 < len(args)), ""))
    v = d["lib"]
    devs = "\n".join(f"- name: \"{g['idx']}\"\n  containerEdits:\n    deviceNodes:\n    - path: /dev/nvidia{g['idx']}" for g in S["gpus"])
    text = (f"---\ncdiVersion: 0.5.0\nkind: nvidia.com/gpu\ndevices:\n{devs}\n- name: all\n  containerEdits:\n    deviceNodes:\n    - path: /dev/nvidiactl\n"
            f"containerEdits:\n  env:\n  - NVIDIA_VISIBLE_DEVICES=void\n  hooks:\n  - hookName: createContainer\n    path: /usr/bin/nvidia-cdi-hook\n  mounts:\n"
            f"  - containerPath: /usr/lib/x86_64-linux-gnu/libnvidia-ml.so.{v}\n    hostPath: /usr/lib/x86_64-linux-gnu/libnvidia-ml.so.{v}\n    options: [ro, nosuid, nodev, bind]\n")
    if not out:
        return ok(text)
    if not out.startswith("/etc/cdi/") and not out.startswith("/var/run/cdi/"):
        return fail(f"ERROR: failed to save CDI spec: {out}: outside /etc/cdi or /var/run/cdi (use --output=/etc/cdi/nvidia.yaml)", 1)
    M.put_file(S, out, text)
    M.note(S, "cdi-generate", out)
    return ok(f"INFO[0000] Auto-detected mode as 'nvml'\nINFO[0000] Selecting {len(S['gpus'])} GPU devices\nINFO[0000] Generated CDI spec with version 0.5.0\nINFO[0000] Wrote CDI spec to {out}")


def cdi_list(S: dict) -> R:
    devs = cdi_devices(S)
    M.note(S, "cdi-list")
    if not devs:
        return ok("INFO[0000] Found 0 CDI devices")
    return ok(f"INFO[0000] Found {len(devs)} CDI devices\n" + "\n".join(f"nvidia.com/gpu={n}" for n in devs))


# ── display manager keeps a graphics process on GPU 6 ───────────────────────────────────────────────────────────────────
def gdm_start(S: dict, unit: str) -> tuple[bool, str]:
    if not any(p.get("gfx") for p in S["procs"]):
        p = M.add_proc(S, "gdm", "Xorg", "/usr/lib/xorg/Xorg vt1 -displayfd 3 -auth /run/user/129/gdm/Xauthority -background none", 6, 24, age=0)
        p["gfx"], p["daemon"], p["prod"] = True, "gdm", False
    return True, ""


def gdm_stop(S: dict) -> None:
    S["procs"] = [p for p in S["procs"] if not p.get("gfx")]


ops.SVC["gdm"] = {"start": gdm_start, "stop": gdm_stop}

GDM_UNIT = "[Unit]\nDescription=GNOME Display Manager\n\n[Service]\nExecStart=/usr/sbin/gdm3\nRestart=always\n\n[Install]\nWantedBy=graphical.target"


net.PROGRAMS["cuda_build"] = cuda_build

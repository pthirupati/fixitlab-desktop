"""System-level commands for the GPU node model: processes, kernel modules, packages, systemd (with the daemon-reload
semantics a real unit has), dmesg/journalctl, lspci, reboot. Services that matter to the labs register a start/stop handler
in `SVC`; a handler reads the unit text that was loaded at the last `daemon-reload`, exactly as systemd would.
"""

from __future__ import annotations

import json
import re
import time

from . import gpu_model as M
from .gpu_fleet.amd import node as amd_node
from . import gpu_shell as sh
from .gpu_shell import COMMANDS, R, cmd, fail, flags_and_args, ok

SVC: dict = {}          # service name -> {"start": fn(S, unit)->(ok, why), "stop": fn(S)}
BOOT_HOOKS: list = []   # fn(S): adjust the module state a reboot leaves behind (nouveau bound, DKMS module missing ...)
MODPROBE_GUARDS: list = []  # fn(S) -> error text | None: a reason `modprobe nvidia` cannot load the module
SIGNALS = {"TERM": 15, "KILL": 9, "INT": 2, "HUP": 1, "USR1": 10, "QUIT": 3, "STOP": 19, "CONT": 18}


def hms(S: dict, t: int | None = None) -> str:
    return time.strftime("%b %d %H:%M:%S", time.gmtime(S["clock"] if t is None else t))


# ── processes ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def fmt_etime(secs: int) -> str:
    d, r = divmod(max(0, secs), 86400)
    h, r = divmod(r, 3600)
    m, s = divmod(r, 60)
    return (f"{d}-{h:02d}:{m:02d}:{s:02d}" if d else f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}")


def all_procs(S: dict) -> list[dict]:
    base = [{"pid": 1, "user": "root", "name": "systemd", "cmd": "/sbin/init", "started": S["clock"] - sh.uptime_s(S), "state": "Ss", "gpu": [], "mem": 0, "util": 0},
            {"pid": 811, "user": "root", "name": "sshd", "cmd": "sshd: /usr/sbin/sshd -D", "started": S["clock"] - sh.uptime_s(S), "state": "Ss", "gpu": [], "mem": 0, "util": 0}]
    return base + S["procs"]


@cmd("ps")
def c_ps(S, args, stdin, env):
    fl, val, pos = flags_and_args(args, "op")
    M.note(S, "ps")
    procs = all_procs(S)
    if "p" in val:
        want = {int(x) for x in re.findall(r"\d+", val["p"])}
        procs = [p for p in procs if p["pid"] in want]
        if not procs:
            return R("    PID TTY          TIME CMD\n" if "o" not in val else "", "", 1)
    if "o" in val:
        cols = [c.strip().lower() for c in val["o"].split(",")]
        names = {"pid": "PID", "user": "USER", "etime": "ELAPSED", "cmd": "CMD", "comm": "COMMAND", "args": "COMMAND", "stat": "STAT", "%mem": "%MEM", "%cpu": "%CPU", "ppid": "PPID"}
        out = [" ".join(f"{names.get(c, c.upper()):>8}" if c not in ("cmd", "args", "comm") else names[c] for c in cols)]
        for p in procs:
            vals = {"pid": p["pid"], "user": p["user"], "etime": fmt_etime(S["clock"] - p["started"]), "cmd": p["cmd"], "args": p["cmd"],
                    "comm": p["name"], "stat": p["state"], "%mem": "0.4", "%cpu": f"{p['util'] * 0.3:.1f}", "ppid": 1}
            out.append(" ".join(f"{vals.get(c, '-')!s:>8}" if c not in ("cmd", "args", "comm") else str(vals[c]) for c in cols))
        return ok("\n".join(out))
    if {"a", "u", "x"} & fl or "e" in fl or "f" in fl:
        wide = "e" in fl and "f" in fl
        if wide:
            out = ["UID          PID    PPID  C STIME TTY          TIME CMD"]
            out += [f"{p['user']:<8}{p['pid']:>8}{1:>8}  0 {time.strftime('%H:%M', time.gmtime(p['started']))} ?        00:00:{p['util'] % 60:02d} {p['cmd']}" for p in procs]
        else:
            out = ["USER         PID %CPU %MEM    VSZ   RSS TTY      STAT START   TIME COMMAND"]
            out += [f"{p['user']:<8}{p['pid']:>8} {p['util'] * 0.3:>4.1f}  0.4 4521232 812344 ?        {p['state']:<4} {time.strftime('%b%d', time.gmtime(p['started']))}   0:{p['util'] % 60:02d} {p['cmd']}" for p in procs]
        return ok("\n".join(out))
    return ok("    PID TTY          TIME CMD\n   9001 pts/0    00:00:00 bash\n   9002 pts/0    00:00:00 ps")


@cmd("pgrep")
def c_pgrep(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    if not pos:
        return fail("pgrep: no matching criteria specified", 2)
    rx = re.compile(pos[0])
    hit = [p for p in all_procs(S) if rx.search(p["cmd"] if "f" in fl else p["name"])]
    return R("".join(f"{p['pid']} {p['cmd'] if 'a' in fl else ''}".rstrip() + "\n" for p in hit), "", 0 if hit else 1)


def deliver(S: dict, p: dict, sig: int) -> str | None:
    if sig in (0, 18):
        return None
    if p["state"].startswith("D") and sig != 9:
        return None
    if sig in (1, 10) and not p.get("dies_on_hup", False):
        return None
    if p.get("ignores_term") and sig == 15:
        return None
    if p.get("daemon"):
        S["services"].get(p["daemon"], {}).update(active="inactive")
        SVC.get(p["daemon"], {}).get("stop", lambda S: None)(S)
    S["procs"] = [q for q in S["procs"] if q["pid"] != p["pid"]]
    S.setdefault("killed", []).append({"pid": p["pid"], "name": p["name"], "prod": bool(p.get("prod")), "sig": sig, "user": p["user"],
                                       "container": p.get("container", "")})
    M.note(S, "kill", p["pid"])
    return None


@cmd("kill")
def c_kill(S, args, stdin, env):
    sig, pids = 15, []
    for a in args:
        if re.fullmatch(r"-\d+", a):
            sig = int(a[1:])
        elif re.fullmatch(r"-(?:SIG)?[A-Z0-9]+", a):
            sig = SIGNALS.get(a[1:].removeprefix("SIG"), 15)
        elif a == "-s":
            continue
        elif a.isdigit():
            pids.append(int(a))
        elif a in SIGNALS:
            sig = SIGNALS[a]
    if not pids:
        return fail("kill: usage: kill [-s sigspec | -n signum | -sigspec] pid | jobspec ... or kill -l [sigspec]", 2)
    err = []
    for pid in pids:
        p = M.proc(S, pid)
        if p is None:
            err.append(f"bash: kill: ({pid}) - No such process")
            continue
        deliver(S, p, sig)
    return R("", "\n".join(err) + ("\n" if err else ""), 1 if err else 0)


@cmd("pkill", "killall")
def c_pkill(S, args, stdin, env):
    fl, _, pos = flags_and_args([a for a in args if not re.fullmatch(r"-\d+|-[A-Z]+", a)])
    sig = next((int(a[1:]) if a[1:].isdigit() else SIGNALS.get(a[1:], 15) for a in args if re.fullmatch(r"-\d+|-[A-Z]+", a)), 15)
    if not pos:
        return fail("pkill: no matching criteria specified", 2)
    hit = [p for p in list(S["procs"]) if re.search(pos[0], p["cmd"] if "f" in fl else p["name"])]
    for p in hit:
        deliver(S, p, sig)
    return R("", "", 0 if hit else 1)


def dev_holders(S: dict, idx: int | None = None) -> list[dict]:
    return [p for p in S["procs"] if p["gpu"] and (idx is None or idx in p["gpu"])]


@cmd("fuser")
def c_fuser(S, args, stdin, env):
    _, _, pos = flags_and_args(args)
    out = []
    for t in pos:
        m = re.fullmatch(r"/dev/nvidia(\d+|ctl|-uvm)?", t)
        if not m:
            return fail(f"fuser: {t}: No such file or directory", 1)
        idx = int(m.group(1)) if m.group(1) and m.group(1).isdigit() else None
        out += [f"{t}:  " + " ".join(f"{p['pid']}" for p in dev_holders(S, idx))]
    if "-v" in args:
        rows = ["                     USER        PID ACCESS COMMAND"]
        for t in pos:
            m = re.fullmatch(r"/dev/nvidia(\d+|ctl|-uvm)?", t)
            idx = int(m.group(1)) if m and m.group(1) and m.group(1).isdigit() else None
            for i, p in enumerate(dev_holders(S, idx)):
                rows.append(f"{t if i == 0 else '':<21}{p['user']:<9}{p['pid']:>8} F.... {p['name']}")
        M.note(S, "fuser")
        return ok("\n".join(rows))
    return ok("\n".join(out))


@cmd("lsof")
def c_lsof(S, args, stdin, env):
    _, _, pos = flags_and_args(args)
    rows = ["COMMAND     PID USER   FD   TYPE DEVICE SIZE/OFF NODE NAME"]
    for t in pos:
        m = re.fullmatch(r"/dev/nvidia(\d+|ctl|-uvm)?", t)
        if not m:
            continue
        idx = int(m.group(1)) if m.group(1) and m.group(1).isdigit() else None
        rows += [f"{p['name'][:9]:<9}{p['pid']:>6} {p['user']:<6} 3u   CHR  195,{idx or 0}      0t0  446 {t}" for p in dev_holders(S, idx)]
    M.note(S, "lsof")
    return ok("\n".join(rows))


# ── kernel, logs, pci ───────────────────────────────────────────────────────────────────────────────────────────────────
@cmd("dmesg")
def c_dmesg(S, args, stdin, env):
    M.note(S, "dmesg")
    if S.get("fleet"):
        return ok("\n".join([f"[    0.000000] Linux version {S['host']['kernel']}", *amd_node.dmesg(S["fleet"]), *S["kernlog"]]))
    base = [f"[    0.000000] Linux version {S['host']['kernel']} (buildd@lcy02-amd64) (gcc (Ubuntu 11.4.0))",
            "[   11.402113] nvidia: loading out-of-tree module taints kernel.",
            f"[   11.640022] NVRM: loading NVIDIA UNIX x86_64 Kernel Module  {S['drv']['kmod'] or S['drv']['lib']}"]
    return ok("\n".join(base + S["kernlog"]))


@cmd("journalctl")
def c_journalctl(S, args, stdin, env):
    fl, val, pos = flags_and_args(args, "unp")
    if "k" in fl:
        return c_dmesg(S, [], "", env)
    unit = val.get("u", "").removesuffix(".service")
    if not unit:
        return fail("journalctl: pass -u <unit> (this lab shows per-unit journals)")
    if unit not in S["services"]:
        return ok("-- No entries --")
    n = int(val.get("n", 50))
    lines = S["journal"].get(unit, [])[-n:]
    M.note(S, "journal", unit)
    return ok("\n".join([f"-- Logs begin at {hms(S, S['clock'] - 40000)} --"] + lines) if lines else "-- No entries --")


@cmd("lspci")
def c_lspci(S, args, stdin, env):
    fl, val, pos = flags_and_args(args, "s")
    rows = []
    for g in S["gpus"]:
        rows.append((g["bus"].split(":", 1)[1], f"3D controller: NVIDIA Corporation {M.sku_of(g)['pci_name']} (rev {'ff' if g['off_bus'] else 'a1'})", g))
    if S.get("nvswitch") and S["gpus"] and M.sku_of(S["gpus"][0])["nvswitch"]:
        desc, count = M.sku_of(S["gpus"][0])["nvswitch"]
        rows += [(f"{0x20 + i:02x}:00.0", desc, None) for i in range(count)]
    if S.get("fleet"):
        rows += [(g["bdf"].split(":", 1)[1], f"Processing accelerators: {amd_node.sku(S['fleet'])['name']}", None) for g in amd_node.present(S["fleet"])]
    if "s" in val:
        rows = [r for r in rows if r[0].lower() == val["s"].lower() or r[0].lower().startswith(val["s"].lower())]
    out = []
    speed = {1: "2.5GT/s", 2: "5GT/s", 3: "8GT/s", 4: "16GT/s", 5: "32GT/s", 6: "64GT/s"}
    for addr, desc, g in rows:
        out.append(f"{addr} {desc}")
        if "v" in fl and g is not None:
            v = M.view(S, g)
            pc = g["pcie"]
            dg = " (downgraded)" if v["pcie_gen"] < pc["gen_max"] else ""
            dw = " (downgraded)" if pc["w_cur"] < pc["w_max"] else ""
            out += [f"\tLnkCap:\tPort #0, Speed {speed[pc['gen_max']]}, Width x{pc['w_max']}, ASPM not supported",
                    f"\tLnkSta:\tSpeed {speed[v['pcie_gen']]}{dg}, Width x{pc['w_cur']}{dw}"]
            M.note(S, "lspci-link", g["idx"])
    M.note(S, "lspci")
    text = "\n".join(out)
    return ok(text) if text else R("", "", 1)


@cmd("lsmod")
def c_lsmod(S, args, stdin, env):
    mods = S["drv"]["modules"]
    sizes = {"nvidia": 56717312, "nvidia_uvm": 1556480, "nvidia_modeset": 1253376, "nvidia_drm": 77824, "nouveau": 2306048}
    used = {"nvidia": 3 + len(M.gpu_procs(S, 0)), "nvidia_uvm": 0, "nvidia_modeset": 1, "nvidia_drm": 0, "nouveau": 0}
    M.note(S, "lsmod")
    return ok("\n".join(["Module                  Size  Used by"] + [f"{m:<22}{sizes.get(m, 4096):>8}  {used.get(m, 0)}" for m in mods]))


@cmd("lsblk")
def c_lsblk(S, args, stdin, env):
    fl, val, pos = flags_and_args(args, "o")
    if "o" in val or fl - {"d", "f", "p"}:
        return fail("lsblk: this lab supports 'lsblk [-d] [-f] [-p]'")
    dev = "/dev/" if "p" in fl else ""
    # (name, major:minor, size, type, mountpoint, filesystem)
    disks = [[("nvme0n1", "259:0", "894.3G", "disk", "", ""), ("nvme0n1p1", "259:1", "1G", "part", "/boot/efi", "vfat"),
              ("nvme0n1p2", "259:2", "893.3G", "part", "/", "ext4")],
             [("nvme1n1", "259:3", "3.5T", "disk", "/data", "xfs")]]
    rows = [row for disk in disks for row in (disk[:1] if "d" in fl else disk)]
    if pos:
        rows = [row for row in rows if pos[0].removeprefix("/dev/") == row[0]]
        if not rows:
            return fail(f"lsblk: {pos[0]}: not a block device", 32)
    if "f" in fl:
        out = [f"{'NAME':<12}{'FSTYPE':<8}MOUNTPOINTS"] + [f"{dev + n:<12}{fs:<8}{mount}".rstrip() for n, _, _, _, mount, fs in rows]
    else:
        out = [f"{'NAME':<12}{'MAJ:MIN':<8}{'RM':>3}{'SIZE':>8} RO TYPE MOUNTPOINTS"]
        out += [f"{dev + n:<12}{num:<8}{0:>3}{size:>8}  0 {kind:<4} {mount}".rstrip() for n, num, size, kind, mount, _ in rows]
    return ok("\n".join(out))


@cmd("maas")
def c_maas(S, args, stdin, env):
    host, gpus = S["host"], len(S["gpus"])
    machine = {"system_id": M.h("maas", host["name"])[:6], "hostname": host["name"], "status_name": "Deployed", "power_state": "on",
               "osystem": "ubuntu", "distro_series": "jammy", "architecture": "amd64/generic", "ip_addresses": [host["ip"]],
               "tag_names": ["gpu"], "gpu_count": len(amd_node.present(S["fleet"])) if S.get("fleet") else gpus}
    if args[:1] == ["list"]:
        return ok("admin http://10.20.40.2:5240/MAAS/api/2.0/ (modelled)")
    if args[:1] == ["login"]:
        return ok("You are now logged in to the modelled MAAS server.")
    if args[:3] == ["admin", "machines", "read"]:
        return ok(json.dumps([machine], indent=2))
    if args[:3] == ["admin", "machine", "read"] and len(args) == 4:
        return ok(json.dumps(machine, indent=2)) if args[3] == machine["system_id"] else fail("No Machine matches the given query.", 2)
    return fail("maas: in this GPU lab MAAS only reports this node: maas list | maas admin machines read | "
                "maas admin machine read <system_id>. Commissioning and deployment are practised in the bare-metal labs.", 2)


@cmd("modinfo")
def c_modinfo(S, args, stdin, env):
    if args and args[-1] == "nvidia":
        v = S["drv"]["lib"]
        return ok(f"filename:       /lib/modules/{S['host']['kernel']}/updates/dkms/nvidia.ko\nversion:        {v}\nlicense:        NVIDIA\nsrcversion:     {M.h('src', v)[:23].upper()}")
    return fail(f"modinfo: ERROR: Module {args[-1] if args else ''} not found.")


@cmd("rmmod")
def c_rmmod(S, args, stdin, env):
    mods = S["drv"]["modules"]
    for name in [a for a in args if not a.startswith("-")]:
        if name not in mods:
            return fail(f"rmmod: ERROR: Module {name} is not currently loaded")
        if name == "nouveau":
            mods.remove(name)
            S["kernlog"].append(f"[{S['clock'] % 100000}.500000] nouveau 0000:07:00.0: DRM: unloaded")
            M.note(S, "rmmod-nouveau")
            continue
        order = ["nvidia_drm", "nvidia_modeset", "nvidia_uvm", "nvidia"]
        deps = [m for m in order[:order.index(name)] if m in mods]
        if name == "nvidia" and deps:
            return fail(f"rmmod: ERROR: Module nvidia is in use by: {' '.join(deps)}")
        if name == "nvidia" and dev_holders(S):
            return fail("rmmod: ERROR: Module nvidia is in use")
        mods.remove(name)
        if name == "nvidia":
            S["drv"]["kmod"] = None
    return R()


@cmd("modprobe")
def c_modprobe(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    for name in pos:
        if "r" in fl:
            return c_rmmod(S, [name], stdin, env)
        if name == "nvidia":
            if "nvidia" not in S["drv"]["modules"]:
                for guard in MODPROBE_GUARDS:
                    why = guard(S)
                    if why:
                        M.note(S, "modprobe-fail", name)
                        return fail(why, 1)
                S["drv"]["kmod"] = S["drv"]["lib"]  # a module that is already loaded keeps running its old code
            for m in ("nvidia", "nvidia_uvm", "nvidia_modeset", "nvidia_drm"):
                if m not in S["drv"]["modules"]:
                    S["drv"]["modules"].append(m)
        else:
            return fail(f"modprobe: FATAL: Module {name} not found in directory /lib/modules/{S['host']['kernel']}")
    return R()


# ── packages ────────────────────────────────────────────────────────────────────────────────────────────────────────────
PKGS = {
    "nvidia-driver-550-server": ("nvidia-driver", "550.54.15"), "nvidia-driver-535-server": ("nvidia-driver", "535.129.03"),
    "nvidia-fabricmanager-550": ("nvidia-fabricmanager", "550.54.15"), "nvidia-fabricmanager-535": ("nvidia-fabricmanager", "535.129.03"),
    "nvidia-container-toolkit": ("nvidia-container-toolkit", "1.14.6"), "datacenter-gpu-manager": ("datacenter-gpu-manager", "3.3.3"),
}


@cmd("apt-get", "apt")
def c_apt(S, args, stdin, env):
    sub = next((a for a in args if not a.startswith("-")), "")
    pk = [a for a in args if not a.startswith("-")][1:]
    if sub == "update":
        return ok("Hit:1 http://archive.ubuntu.com/ubuntu jammy InRelease\nGet:2 https://developer.download.nvidia.com/compute/cuda/repos/ubuntu2204/x86_64  InRelease\nReading package lists... Done")
    if sub == "list":
        return c_dpkg(S, ["-l"], stdin, env)
    if sub not in ("install", "remove"):
        return fail("E: Invalid operation " + sub if sub else "apt: usage: apt-get update | install -y <pkg> | remove <pkg>", 100)
    out = ["Reading package lists... Done", "Building dependency tree... Done"]
    for name in pk:
        if name not in PKGS:
            return fail(f"E: Unable to locate package {name}", 100)
        key, ver = PKGS[name]
        if sub == "remove":
            S["drv"]["pkgs"][key] = None
            out.append(f"Removing {name} ({ver}) ...")
            continue
        S["drv"]["pkgs"][key] = ver
        out.append(f"Setting up {name} ({ver}-0ubuntu0.22.04.1) ...")
        if key == "nvidia-driver":
            S["drv"]["lib"] = ver
            out += ["update-initramfs: deferring update (trigger activated)", f"DKMS: install completed for nvidia/{ver}."]
        if key == "nvidia-container-toolkit":
            out.append("Setting up libnvidia-container-tools (1.14.6-1) ...")
        M.note(S, "apt-install", name)
    return ok("\n".join(out))


@cmd("dpkg")
def c_dpkg(S, args, stdin, env):
    if "-l" in args or args == ["-l"]:
        rows = ["Desired=Unknown/Install/Remove/Purge/Hold", "||/ Name                      Version          Architecture Description"]
        for k, v in sorted(S["drv"]["pkgs"].items()):
            if v:
                rows.append(f"ii  {k:<25} {v + '-0ubuntu1':<16} amd64        {k}")
        return ok("\n".join(rows))
    return fail("dpkg: this lab supports 'dpkg -l'")


@cmd("apt-cache")
def c_aptcache(S, args, stdin, env):
    if args[:1] == ["policy"] and len(args) > 1:
        n = args[1]
        if n in PKGS:
            inst = S["drv"]["pkgs"].get(PKGS[n][0])
            return ok(f"{n}:\n  Installed: {inst + '-0ubuntu1' if inst else '(none)'}\n  Candidate: {PKGS[n][1]}-0ubuntu0.22.04.1")
    return fail("E: No packages found" if args[:1] == ["policy"] else "apt-cache: this lab supports 'apt-cache policy <pkg>'", 100)


# ── systemd ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def unit_path(S: dict, name: str) -> str:
    return f"/etc/systemd/system/{name}.service"


def stale(S: dict, name: str) -> bool:
    n = S["fs"].get(unit_path(S, name))
    return bool(n) and n["c"] != S["unit_loaded"].get(name, n["c"])


def loaded_unit(S: dict, name: str) -> str:
    return S["unit_loaded"].get(name) or (S["fs"].get(unit_path(S, name)) or {}).get("c", "")


def unit_key(unit: str, key: str, default: str = "") -> str:
    m = re.search(rf"^{key}=(.*)$", unit, re.M)
    return m.group(1).strip() if m else default


def start_service(S: dict, name: str) -> tuple[bool, str]:
    svc = S["services"][name]
    h = SVC.get(name)
    unit = loaded_unit(S, name)
    S["clock"] += 2
    if h and h.get("start"):
        okk, why = h["start"](S, unit)
    else:
        okk, why = True, ""
    if okk:
        svc["active"], svc["since"] = "active", S["clock"]
        M.jlog(S, name, f"{hms(S)} {S['host']['name']} systemd[1]: Started {svc['desc']}.")
    else:
        svc["active"] = "failed"
        M.jlog(S, name, f"{hms(S)} {S['host']['name']} systemd[1]: {name}.service: Main process exited, code=exited, status=1/FAILURE")
        M.jlog(S, name, f"{hms(S)} {S['host']['name']} systemd[1]: {name}.service: Failed with result 'exit-code'.")
    return okk, why


def stop_service(S: dict, name: str) -> None:
    svc = S["services"][name]
    h = SVC.get(name)
    if svc["active"] == "active" and h and h.get("stop"):
        h["stop"](S)
    svc["active"] = "inactive"
    M.jlog(S, name, f"{hms(S)} {S['host']['name']} systemd[1]: Stopped {svc['desc']}.")


@cmd("systemctl")
def c_systemctl(S, args, stdin, env):
    fl, _, pos = flags_and_args(args)
    if not pos:
        return fail("systemctl: usage: systemctl start|stop|restart|enable|disable|status|is-active|daemon-reload <unit>")
    verb, units = pos[0], [u.removesuffix(".service") for u in pos[1:]]
    if verb == "daemon-reload":
        for n in S["services"]:
            if unit_path(S, n) in S["fs"]:
                S["unit_loaded"][n] = S["fs"][unit_path(S, n)]["c"]
        M.note(S, "daemon-reload")
        return R()
    if verb == "reboot":
        return c_reboot(S, [], stdin, env)
    if verb in ("poweroff", "halt"):
        return c_poweroff(S, [], stdin, env)
    if not units:
        return fail(f"systemctl: {verb}: unit name required")
    out, err, code = [], [], 0
    for name in units:
        if name not in S["services"]:
            if verb in ("is-active", "is-enabled", "is-failed"):
                out.append("inactive" if verb == "is-active" else "disabled" if verb == "is-enabled" else "inactive")
                code = 3
                continue
            err.append(f"Failed to {verb} {name}.service: Unit {name}.service not found.")
            code = 5
            continue
        svc = S["services"][name]
        warn = f"Warning: The unit file, source configuration file or drop-ins of {name}.service changed on disk. Run 'systemctl daemon-reload' to reload units."
        if verb in ("start", "restart", "reload"):
            if stale(S, name):
                err.append(warn)
            if verb == "restart" and svc["active"] != "inactive":
                stop_service(S, name)
            if verb == "reload" and svc["active"] != "active":
                err.append(f"Failed to reload {name}.service: Unit {name}.service is not active.")
                code = 1
                continue
            if verb == "reload":
                rl = SVC.get(name, {}).get("reload")
                if rl:
                    rl(S)
            else:
                okk, why = start_service(S, name)
                if not okk:
                    err.append(f"Job for {name}.service failed because the control process exited with error code.\nSee \"systemctl status {name}.service\" and \"journalctl -xeu {name}.service\" for details.")
                    code = 1
            M.note(S, f"svc-{verb}", name)
        elif verb == "stop":
            stop_service(S, name)
            M.note(S, "svc-stop", name)
        elif verb == "enable":
            svc["enabled"] = True
            out.append(f"Created symlink /etc/systemd/system/multi-user.target.wants/{name}.service → {unit_path(S, name)}.")
            if "--now" in fl and svc["active"] != "active":
                okk, why = start_service(S, name)
                if not okk:
                    err.append(f"Job for {name}.service failed because the control process exited with error code.")
                    code = 1
            M.note(S, "svc-enable", name)
        elif verb == "disable":
            svc["enabled"] = False
            out.append(f"Removed /etc/systemd/system/multi-user.target.wants/{name}.service.")
            if "--now" in fl:
                stop_service(S, name)
            M.note(S, "svc-disable", name)
        elif verb == "is-active":
            out.append(svc["active"])
            code = code or (0 if svc["active"] == "active" else 3)
        elif verb == "is-enabled":
            out.append("enabled" if svc["enabled"] else "disabled")
            code = code or (0 if svc["enabled"] else 1)
        elif verb == "is-failed":
            out.append("failed" if svc["active"] == "failed" else svc["active"])
            code = code or (0 if svc["active"] == "failed" else 1)
        elif verb == "cat":
            M.note(S, "svc-cat", name)
            out.append(f"# {unit_path(S, name)}\n" + (S["fs"].get(unit_path(S, name)) or {"c": ""})["c"].rstrip("\n"))
        elif verb == "status":
            if stale(S, name):
                err.append(warn)
            dot = "●" if svc["active"] == "active" else "×" if svc["active"] == "failed" else "○"
            state = {"active": "active (running)", "failed": "failed (Result: exit-code)", "inactive": "inactive (dead)"}[svc["active"]]
            pid = next((p["pid"] for p in S["procs"] if p.get("daemon") == name), 1200 + len(name))
            lines = [f"{dot} {name}.service - {svc['desc']}",
                     f"     Loaded: loaded ({unit_path(S, name)}; {'enabled' if svc['enabled'] else 'disabled'}; vendor preset: enabled)",
                     f"     Active: {state}" + (f" since {hms(S, svc.get('since', S['clock']))} UTC" if svc['active'] == 'active' else "")]
            if svc["active"] == "active":
                lines.append(f"   Main PID: {pid} ({name[:15]})")
            lines.append("")
            lines += S["journal"].get(name, [])[-8:]
            out.append("\n".join(lines))
            code = code or (0 if svc["active"] == "active" else 3)
            M.note(S, "svc-status", name)
        else:
            err.append(f"Unknown command verb {verb}.")
            code = 1
    return R(("\n".join(out) + "\n") if out else "", ("\n".join(err) + "\n") if err else "", code)


@cmd("service")
def c_service(S, args, stdin, env):
    if len(args) == 2:
        return c_systemctl(S, [args[1], args[0]], stdin, env)
    return fail("Usage: service <unit> start|stop|restart|status")


def daemon_start(S: dict, name: str, pname: str, cmdline: str, gpus: list[int] | None = None, cmp: bool = False) -> None:
    daemon_stop(S, name)
    p = M.add_proc(S, "root", pname, cmdline, list(range(len(S["gpus"]))) if gpus is None else gpus, 0, 0, age=0)
    p.update(daemon=name, cmp=cmp, prod=False)


def daemon_stop(S: dict, name: str) -> None:
    S["procs"] = [p for p in S["procs"] if p.get("daemon") != name]


# ── reboot ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def do_reboot(S: dict) -> None:
    from . import gpu_smi
    keep = [p for p in S["procs"] if p.get("daemon")]
    for p in list(S["procs"]):
        if not p.get("daemon"):
            S.setdefault("killed", []).append({"pid": p["pid"], "name": p["name"], "prod": bool(p.get("prod")), "sig": 15, "user": p["user"],
                                               "container": p.get("container", ""), "how": "reboot"})
    revive = [p for p in S["procs"] if not p.get("daemon") and p.get("restart")]
    S["procs"] = []
    S["boots"] += 1
    S["clock"] += 300
    S["uptime0"] = -(S["clock"] - M.BASE_CLOCK) + 90
    S["env"], S["cwd"] = {}, "/root"
    S["drv"]["kmod"] = S["drv"]["lib"]
    S["drv"]["modules"] = ["amdgpu"] if S.get("fleet") else ["nvidia", "nvidia_uvm", "nvidia_modeset", "nvidia_drm"]
    for hook in BOOT_HOOKS:
        hook(S)
    for g in S["gpus"]:
        gpu_smi.reset_gpu(S, g)
        g["off_bus"] = g["off_bus"] and g.get("sticky_off_bus", False)
    for n, svc in S["services"].items():
        if unit_path(S, n) in S["fs"]:
            S["unit_loaded"][n] = S["fs"][unit_path(S, n)]["c"]
        svc["active"] = "inactive"
    S["kernlog"].append(f"[    0.000000] Linux version {S['host']['kernel']} (rebooted)")
    order = ["docker", "containerd", "nvidia-fabricmanager", "nvidia-persistenced"]
    for n in order + [x for x in S["services"] if x not in order]:
        if n in S["services"] and S["services"][n]["enabled"]:
            start_service(S, n)
    for p in revive:
        S["pid_next"] += 17
        p2 = dict(p, pid=S["pid_next"], started=S["clock"])
        S["procs"].append(p2)
    S.setdefault("after_reboot", []).append(S["boots"])
    M.note(S, "reboot")


def do_power_off(S: dict) -> None:
    """The server is off: nothing runs on it until it is powered on again, which is a cold boot (``do_reboot``)."""
    S["powered_off"] = True
    for svc in S["services"].values():
        svc["active"] = "inactive"
    M.note(S, "poweroff")


def do_power_on(S: dict) -> None:
    S.pop("powered_off", None)
    for g in S["gpus"]:
        g["off_bus"] = False  # a cold boot enumerates every card again; a failed one stays gone (sticky_off_bus)
    do_reboot(S)


@cmd("reboot")
def c_reboot(S, args, stdin, env):
    do_reboot(S)
    return ok("Connection to gpu-node-07 closed by remote host.\n(the lab shell reconnected: the node rebooted)")


_OFF_TEXT = ("Connection to gpu-node-07 closed by remote host.\n"
             "The server is powering off. Power it on from its BMC (`ipmitool chassis power on`) or from the data center floor.")


@cmd("poweroff", "halt")
def c_poweroff(S, args, stdin, env):
    do_power_off(S)
    return ok(_OFF_TEXT)


@cmd("shutdown")
def c_shutdown(S, args, stdin, env):
    if "-c" in args:
        return ok("")
    if "-r" in args or "--reboot" in args:
        from .gpu_shell import COMMANDS
        return COMMANDS["reboot"](S, [], stdin, env)
    return c_poweroff(S, args, stdin, env)


@cmd("ipmitool")
def c_ipmitool(S, args, stdin, env):
    if args[:2] == ["chassis", "power"] and len(args) > 2:
        if args[2] in ("cycle", "reset"):
            if S.get("powered_off"):
                return fail(f"Set Chassis Power Control to {args[2].title()} failed: Command not supported in present state")
            M.note(S, "bmc-power-cycle")
            for g in S["gpus"]:
                g["off_bus"] = False
            do_reboot(S)
            return ok("Chassis Power Control: Cycle\n(the node powered off and back on; the lab shell reconnected)")
        if args[2] == "status":
            return ok(f"Chassis Power is {'off' if S.get('powered_off') else 'on'}")
        if args[2] in ("off", "soft"):
            M.note(S, "bmc-power-off")
            do_power_off(S)
            return ok(f"Chassis Power Control: {'Down/Off' if args[2] == 'off' else 'Soft'}")
        if args[2] == "on":
            if S.get("powered_off"):
                M.note(S, "bmc-power-on")
                do_power_on(S)
            return ok("Chassis Power Control: Up/On")
    if args[:1] == ["sel"]:
        rows = S.get("sel") or []
        return ok("\n".join(rows) if rows else "SEL has no entries")
    return fail("ipmitool: this lab supports 'chassis power status|on|off|soft|cycle|reset' and 'sel list'")

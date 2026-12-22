"""A small Linux guest model the vSphere console commands run against (physics labs only).

The browser terminal is a JavaScript shell that cannot be trusted with an outcome, so for a VM flagged
`guest_engine` the console sends each command line to `guest_exec` and this module decides what happened:
which files exist, which disks the guest can see, what is mounted, which kernel modules are loaded, whether
the next boot reaches multi-user or drops to emergency mode. Only the commands the guest labs need are
modelled; anything else is declined (`None`) and the browser shell answers it as before.

Modelled simplifications (stated in the labs' `limitations`; not compared with a real RHEL/Ubuntu guest):
- one partition table layout, one filesystem per device, no LVM on the new disk, no encryption;
- file edits are supported as `echo/printf ... > file`, `>> file`, `| tee [-a] file` and `sed -i` on /etc/fstab
  (the full-screen editors are not connected to this model);
- a boot attempt is judged only on /etc/fstab, /etc/modules-load.d and /etc/sysctl.d.
"""

from __future__ import annotations

import fnmatch
import re
import shlex
import zlib
from typing import Callable

UNSUPPORTED = None
ROOT_UUID = "8f3b2c1a-0e4d-4c6b-9a7f-1d2e3f4a5b6c"
BOOT_UUID = "1a2b3c4d-5e6f-7081-92a3-b4c5d6e7f809"
BASE_FSTAB = [
    f"UUID={ROOT_UUID} /     xfs  defaults 0 1",
    f"UUID={BOOT_UUID} /boot xfs  defaults 0 2",
    "/dev/mapper/rootvg-swap none swap defaults 0 0",
]
BASE_MODULES = ["xfs", "overlay", "vmw_balloon", "vmxnet3"]
KERNEL = "5.15.0-91-generic"
MODULE_DEPS = {"br_netfilter": ["bridge"], "nf_conntrack": [], "bridge": [], "overlay": [], "ip_vs": ["nf_conntrack"]}


# ── state ───────────────────────────────────────────────────────────────────

def new_guest(**over) -> dict:
    """A healthy single-disk guest; labs override pieces of it."""
    g = {
        "mode": "multi-user", "root_rw": True, "fstab": list(BASE_FSTAB), "boots": 0, "boots_since_persist": 0,
        "disks": [], "dirs": ["/", "/boot", "/etc", "/data"], "mounts": {"/": "/dev/mapper/rootvg-root", "/boot": "/dev/sda1"},
        "files": {}, "modules": list(BASE_MODULES), "available_modules": ["br_netfilter", "bridge", "nf_conntrack", "ip_vs", "overlay"],
        "sysctl": {"net.ipv4.ip_forward": "0"}, "units": {}, "journal": [], "hostname": "web-prod-01",
    }
    g.update(over)
    return g


def guest_of(vm: dict) -> dict | None:
    return vm.get("guest") if vm.get("guest_engine") else None


def disk(g: dict, dev: str) -> dict | None:
    dev = dev.replace("/dev/", "")
    for d in g["disks"]:
        if dev == d["dev"] or (dev.startswith(d["dev"]) and dev[len(d["dev"]):].isdigit() and d.get("partitioned")):
            return d
    return None


def _device_fs(g: dict) -> dict[str, dict]:
    """fs UUID -> {device, fs, disk} for every device that carries a filesystem."""
    out = {}
    for d in g["disks"]:
        if d.get("visible") and d.get("fs"):
            out[d["uuid"]] = {"device": f"/dev/{d['dev']}{'1' if d.get('partitioned') else ''}", "fs": d["fs"], "disk": d}
    return out


def _resolve(g: dict, spec: str) -> dict | None:
    """What a fstab device spec points at, or None when the device does not exist."""
    if spec.startswith("UUID="):
        return _device_fs(g).get(spec[5:])
    if spec.startswith("/dev/"):
        for info in _device_fs(g).values():
            if info["device"] == spec or (spec == f"/dev/{info['disk']['dev']}" and not info["disk"].get("partitioned")):
                return info
        if spec.startswith(("/dev/sda", "/dev/mapper")):
            return {"device": spec, "fs": "xfs", "disk": None}
    return None


def fstab_entries(g: dict) -> list[dict]:
    out = []
    for raw in g["fstab"]:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        out.append({"spec": parts[0], "mount": parts[1], "fs": parts[2], "opts": parts[3].split(","), "raw": raw})
    return out


def bad_fstab_entries(g: dict) -> list[dict]:
    """Entries that would stop a boot: the device is missing and the entry is not `nofail`."""
    bad = []
    for e in fstab_entries(g):
        if e["fs"] in ("swap",) or e["mount"] in ("/", "/boot"):
            continue
        if "nofail" in e["opts"] or "noauto" in e["opts"]:
            continue
        if _resolve(g, e["spec"]) is None:
            bad.append(e)
    return bad


def fstab_core_intact(g: dict) -> bool:
    mounts = {e["mount"] for e in fstab_entries(g)}
    return {"/", "/boot"} <= mounts


# ── boot ────────────────────────────────────────────────────────────────────

def _persisted_modules(g: dict) -> list[str]:
    mods = []
    for path, text in g["files"].items():
        if fnmatch.fnmatch(path, "/etc/modules-load.d/*.conf"):
            mods += [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    return mods


def _load_module(g: dict, name: str) -> bool:
    if name not in g["available_modules"] and name not in g["modules"]:
        return False
    for dep in MODULE_DEPS.get(name, []):
        if dep not in g["modules"]:
            g["modules"].append(dep)
    if name not in g["modules"]:
        g["modules"].append(name)
    return True


def sysctl_prereq(g: dict, key: str) -> str | None:
    """The reason a sysctl key does not exist right now, or None."""
    if key.startswith("net.bridge.") and "br_netfilter" not in g["modules"]:
        return f"sysctl: cannot stat /proc/sys/{key.replace('.', '/')}: No such file or directory"
    return None


def _apply_sysctl_files(g: dict) -> list[str]:
    errors = []
    names = sorted(p for p in g["files"] if fnmatch.fnmatch(p, "/etc/sysctl.d/*.conf") or p == "/etc/sysctl.conf")
    for path in names:
        for ln in g["files"][path].splitlines():
            ln = ln.strip()
            if not ln or ln.startswith(("#", ";")) or "=" not in ln:
                continue
            k, v = (x.strip() for x in ln.split("=", 1))
            err = sysctl_prereq(g, k)
            if err:
                errors.append(err)
            else:
                g["sysctl"][k] = v
    return errors


def on_boot(state: dict, vm: dict) -> None:
    """A (re)boot: runtime state is rebuilt from what is persisted, and /etc/fstab decides multi-user vs emergency."""
    g = guest_of(vm)
    if g is None:
        return
    g["boots"] += 1
    for d in g["disks"]:
        d["visible"] = True  # a hot-added disk is enumerated at boot
    g["modules"] = list(BASE_MODULES)
    for m in _persisted_modules(g):
        _load_module(g, m)
    g["sysctl"] = {"net.ipv4.ip_forward": "0"}
    _apply_sysctl_files(g)
    g["mounts"] = {"/": "/dev/mapper/rootvg-root", "/boot": "/dev/sda1"}
    bad = bad_fstab_entries(g)
    if bad:
        g["mode"], g["root_rw"] = "emergency", False
        g["journal"] = [f"systemd[1]: Dependency failed for {e['mount']}." for e in bad] + [
            f"systemd[1]: {e['mount'].strip('/') or 'root'}.mount: Job failed: device {e['spec']} not found" for e in bad]
        state_flag(vm, True)
        vm["tools"] = "notRunning"
        return
    g["mode"], g["root_rw"] = "multi-user", True
    for e in fstab_entries(g):
        info = _resolve(g, e["spec"])
        if info and e["mount"] not in g["mounts"] and e["fs"] != "swap":
            g["mounts"][e["mount"]] = info["device"]
            if info["disk"] is not None:
                info["disk"]["mounted_on"] = e["mount"]
    g["journal"] = []
    if _persisted_modules(g) and any(m in g["modules"] for m in _persisted_modules(g)):
        g["boots_since_persist"] += 1
    state_flag(vm, False)
    vm["tools"] = "ok"


def state_flag(vm: dict, failed: bool) -> None:
    if failed:
        vm["boot_failure"] = True
    else:
        vm.pop("boot_failure", None)


# ── command parsing ─────────────────────────────────────────────────────────

def _tokens(line: str) -> list[str] | None:
    try:
        lex = shlex.shlex(line, posix=True, punctuation_chars="|<>&;")
        lex.whitespace_split = True
        return list(lex)
    except ValueError:
        return None


def _grep(lines: list[str], args: list[str]) -> list[str]:
    ignore = "-i" in args
    invert = "-v" in args
    pats = [a for a in args if not a.startswith("-")]
    if not pats:
        return lines
    pat = pats[0]
    flags = re.I if ignore else 0
    try:
        rx = re.compile(pat, flags)
    except re.error:
        rx = re.compile(re.escape(pat), flags)
    return [ln for ln in lines if bool(rx.search(ln)) != invert]


def _result(lines: list[str], code: int = 0, **extra) -> dict:
    out = {"handled": True, "lines": lines, "exit": code}
    out.update(extra)
    return out


def _write(g: dict, path: str, text: str, append: bool) -> list[str] | None:
    """Write `text` to a modelled file. Returns error lines, [] on success, or None when the path is not modelled."""
    scan = re.fullmatch(r"/sys/class/scsi_host/host(\d+)/scan", path)
    if scan:
        if int(scan.group(1)) > 2:
            return [f"-bash: {path}: No such file or directory"]
        for d in g["disks"]:
            d["visible"] = True
        return []
    modelled = (path == "/etc/fstab" or path.startswith(("/etc/modules-load.d/", "/etc/sysctl.d/", "/etc/sysctl.conf")))
    if not modelled:
        return None
    if not g["root_rw"]:
        return [f"-bash: {path}: Read-only file system"]
    if path == "/etc/fstab":
        g["fstab"] = (g["fstab"] if append else []) + [ln for ln in text.splitlines()]
        return []
    g["files"][path] = (g["files"].get(path, "") + text) if append else text
    return []


def run(state: dict, vm: dict, line: str) -> dict | None:
    """Interpret one console line against the guest, or return None when it is not modelled."""
    res = _run(state, vm, line)
    g = guest_of(vm)
    if g is not None and g.get("synced_from_vmdks"):
        _mirror_flags(vm, g)
    return res


def _mirror_flags(vm: dict, g: dict) -> None:
    """Keep the browser-shell flags (guest_disk_*) in step with what the engine guest really did."""
    mine = [d for d in g["disks"] if d.get("vmdk")]
    if any(d.get("visible") for d in mine):
        vm["guest_disk_rescanned"], vm["guest_disk_visible"] = True, True
        vm.pop("guest_pending_disks", None)
    if any(d.get("visible") and d.get("fs") for d in mine):
        vm["guest_disk_formatted"] = True
    if any(d.get("mounted_on") for d in mine):
        vm["guest_disk_mounted"] = True
        vm.pop("guest_disk_hidden", None)


def _run(state: dict, vm: dict, line: str) -> dict | None:
    g = guest_of(vm)
    if g is None or not line.strip():
        return None
    toks = _tokens(line.strip())
    if not toks or any(t in ("&", ";", "<", "&&", "||") for t in toks):
        return None
    stages: list[list[str]] = [[]]
    for t in toks:
        if t == "|":
            stages.append([])
        else:
            stages[-1].append(t)
    if any(not s for s in stages):
        return None

    redirect = None
    last = stages[-1]
    for i, t in enumerate(last):
        if t in (">", ">>") and i == len(last) - 2:
            redirect = (t == ">>", last[-1])
            stages[-1] = last[:i]
            break
        if t in (">", ">>"):
            return None
    if any(t in (">", ">>") for s in stages for t in s):
        return None

    blocked = _io_guard(g, stages, redirect)
    if blocked is not None:
        return blocked

    stdin: list[str] | None = None
    result: dict | None = None
    for idx, stage in enumerate(stages):
        cmd, args = stage[0], stage[1:]
        if cmd == "grep":
            if stdin is None:
                return None
            stdin = _grep(stdin, args)
            result = _result(stdin, 0 if stdin else 1)
            continue
        if cmd in ("head", "tail") and stdin is not None:
            n = 10
            for j, a in enumerate(args):
                if a == "-n" and j + 1 < len(args) and args[j + 1].isdigit():
                    n = int(args[j + 1])
                elif re.fullmatch(r"-\d+", a):
                    n = int(a[1:])
            stdin = stdin[:n] if cmd == "head" else stdin[-n:]
            result = _result(stdin)
            continue
        if cmd == "tee" and stdin is not None:
            append = "-a" in args
            paths = [a for a in args if not a.startswith("-")]
            if not paths:
                return None
            err = _write(g, paths[0], "\n".join(stdin) + "\n", append)
            if err is None:
                return None
            result = _result(err or stdin, 1 if err else 0)
            stdin = err or stdin
            continue
        handler = COMMANDS.get(cmd)
        if handler is None:
            return None
        result = handler(state, vm, g, args, stdin)
        if result is None:
            return None
        stdin = list(result["lines"])
        if result.get("reboot") and idx != len(stages) - 1:
            return None

    if result is None:
        return None
    if redirect is not None:
        append, path = redirect
        text = "\n".join(result["lines"]) + ("\n" if result["lines"] else "")
        err = _write(g, path, text, append)
        if err is None:
            return None
        return _result(err, 1 if err else 0)
    return result


# ── storage health (disks backed by an array session) ───────────────────────

WRITE_CMDS = {"touch", "mkdir", "rm", "cp", "mv", "dd", "tee", "truncate", "chmod", "chown", "ln"}


def _io_disks(g: dict) -> dict[str, dict]:
    """mount point -> disk, for mounted disks whose datastore is unhealthy."""
    return {d["mounted_on"]: d for d in g["disks"] if d.get("mounted_on") and d.get("io") in ("error", "readonly")}


def _io_guard(g: dict, stages: list[list[str]], redirect) -> dict | None:
    """Fail a command that touches a path on an unhealthy disk the way a real guest would."""
    if g.get("root_io") == "error":
        for stage in stages:
            paths = [a for a in stage[1:] if a.startswith("/") and not a.startswith(("/proc", "/sys", "/dev"))]
            if stage[0] in WRITE_CMDS and paths:
                return _result([f"{stage[0]}: cannot create or modify '{paths[0]}': Input/output error"], 1)
        if redirect is not None and not redirect[1].startswith(("/proc", "/sys", "/dev")):
            return _result([f"-bash: {redirect[1]}: Input/output error"], 1)
    for stage in stages:
        for a in stage[1:]:
            d = disk(g, a) if a.startswith("/dev/sd") else None
            if d is not None and d.get("io") == "error" and stage[0].startswith(("mkfs", "mount", "fdisk", "parted", "sfdisk")):
                return _result([f"{stage[0]}: cannot open {a}: Input/output error"], 1)
    bad = _io_disks(g)
    if not bad:
        return None

    def owner(path: str) -> dict | None:
        for mnt, d in bad.items():
            if path == mnt or path.startswith(mnt.rstrip("/") + "/"):
                return d
        return None

    for stage in stages:
        cmd = stage[0]
        for a in stage[1:]:
            d = owner(a) if a.startswith("/") else None
            if d is None:
                continue
            if d["io"] == "error":
                return _result([f"{cmd}: cannot access '{a}': Input/output error"], 1)
            if cmd in WRITE_CMDS or (cmd == "sed" and "-i" in stage):
                return _result([f"{cmd}: cannot create or modify '{a}': Read-only file system"], 1)
    if redirect is not None:
        d = owner(redirect[1])
        if d is not None:
            return _result([f"-bash: {redirect[1]}: " + ("Input/output error" if d["io"] == "error" else "Read-only file system")], 1)
    return None


# ── commands ────────────────────────────────────────────────────────────────

def _echo(state, vm, g, args, stdin):
    opts = [a for a in args if a in ("-n", "-e")]
    return _result([" ".join(a for a in args if a not in opts)])


def _printf(state, vm, g, args, stdin):
    if not args:
        return None
    text = args[0].replace("\\n", "\n").replace("\\t", "\t")
    try:
        text = text % tuple(args[1:]) if "%" in text and len(args) > 1 else text
    except (TypeError, ValueError):
        pass
    return _result(text.split("\n") if not text.endswith("\n") else text[:-1].split("\n"))


def _cat(state, vm, g, args, stdin):
    paths = [a for a in args if not a.startswith("-")]
    if not paths:
        return None
    out, code = [], 0
    for p in paths:
        if p == "/etc/fstab":
            out += g["fstab"]
        elif p in g["files"]:
            out += g["files"][p].splitlines()
        elif p.startswith(("/etc/modules-load.d/", "/etc/sysctl.d/")):
            out.append(f"cat: {p}: No such file or directory")
            code = 1
        else:
            return None
    return _result(out, code)


def _ls(state, vm, g, args, stdin):
    paths = [a for a in args if not a.startswith("-")]
    if len(paths) == 1 and paths[0].rstrip("/") in g["mounts"] and paths[0].rstrip("/") not in ("", "/boot"):
        d = paths[0].rstrip("/") + "/"
        return _result(["lost+found"] + sorted(p[len(d):] for p in g["files"] if p.startswith(d) and "/" not in p[len(d):]))
    if len(paths) != 1 or paths[0].rstrip("/") not in ("/etc/modules-load.d", "/etc/sysctl.d"):
        return None
    d = paths[0].rstrip("/") + "/"
    return _result(sorted(p[len(d):] for p in g["files"] if p.startswith(d)))


def _blkid(state, vm, g, args, stdin):
    out = [f'/dev/sda1: UUID="{BOOT_UUID}" TYPE="xfs" PARTUUID="000a1b2c-01"',
           f'/dev/sda2: UUID="{ROOT_UUID}" TYPE="xfs" PARTUUID="000a1b2c-02"']
    for info in _device_fs(g).values():
        out.append(f'{info["device"]}: UUID="{info["disk"]["uuid"]}" TYPE="{info["fs"]}"')
    return _result(out)


def _lsblk(state, vm, g, args, stdin):
    out = ["NAME   MAJ:MIN RM  SIZE RO TYPE MOUNTPOINTS", "sda      8:0    0   80G  0 disk",
           "├─sda1   8:1    0    1G  0 part /boot", "└─sda2   8:2    0   79G  0 part", "  ├─rootvg-root 253:0 0 75G 0 lvm  /",
           "  └─rootvg-swap 253:1 0  4G 0 lvm  [SWAP]"]
    for i, d in enumerate(g["disks"]):
        if not d.get("visible"):
            continue
        out.append(f"{d['dev']}      8:{(i + 1) * 16}    0   {d['size_gb']}G  0 disk" + ("" if d.get("partitioned") else (f" {d['mounted_on']}" if d.get("mounted_on") else "")))
        if d.get("partitioned"):
            out.append(f"└─{d['dev']}1   8:{(i + 1) * 16 + 1}    0   {d['size_gb']}G  0 part" + (f" {d['mounted_on']}" if d.get("mounted_on") else ""))
    out.append("sr0     11:0    1 1024M  0 rom")
    return _result(out)


def _fdisk(state, vm, g, args, stdin):
    if "-l" not in args:
        return None
    out = ["Disk /dev/sda: 80 GiB, 85899345920 bytes, 167772160 sectors", "Device     Boot   Start      End  Sectors Size Type",
           "/dev/sda1  *       2048  2099199  2097152   1G Linux filesystem", "/dev/sda2       2099200 167772126 165672927  79G Linux filesystem"]
    for d in g["disks"]:
        if not d.get("visible"):
            continue
        out += ["", f"Disk /dev/{d['dev']}: {d['size_gb']} GiB, {d['size_gb'] * 1024 ** 3} bytes"]
        out.append(f"/dev/{d['dev']}1  2048  {d['size_gb'] * 2097152 - 1}  {d['size_gb']}G Linux filesystem" if d.get("partitioned")
                   else f"Disk /dev/{d['dev']} doesn't contain a valid partition table")
    return _result(out)


def _parted(state, vm, g, args, stdin):
    devs = [a for a in args if a.startswith("/dev/")]
    if not devs:
        return None
    d = disk(g, devs[0])
    if d is None or not d.get("visible"):
        return _result([f"Error: Could not stat device {devs[0]} - No such file or directory."], 1)
    words = [a for a in args if not a.startswith("-") and not a.startswith("/dev/")]
    if "print" in words:
        return _result([f"Model: VMware Virtual disk (scsi)", f"Disk /dev/{d['dev']}: {d['size_gb']}GB",
                        "Partition Table: gpt" if d.get("partitioned") else "Partition Table: unknown"])
    if "mklabel" in words or "mkpart" in words:
        if not g["root_rw"]:
            return _result(["Error: Read-only file system"], 1)
        if d.get("fs") and d.get("mounted_on"):
            return _result([f"Error: Partition /dev/{d['dev']}1 is being used. You must unmount it before you modify it."], 1)
        if "mkpart" in words:
            d["partitioned"] = True
            d["fs"] = d["fs"] if d.get("partitioned_before") else None
            d["partitioned_before"] = True
        return _result(["Information: You may need to update /etc/fstab."] if "mkpart" in words else [])
    return None


def _sfdisk(state, vm, g, args, stdin):
    devs = [a for a in args if a.startswith("/dev/")]
    if not devs or stdin is None:
        return None
    d = disk(g, devs[0])
    if d is None or not d.get("visible"):
        return _result([f"sfdisk: cannot open {devs[0]}: No such file or directory"], 1)
    d["partitioned"] = True
    d["partitioned_before"] = True
    return _result([f"Created a new partition 1 of type 'Linux filesystem' and of size {d['size_gb']} GiB.", "The partition table has been altered."])


def _mkfs(name):
    def run_mkfs(state, vm, g, args, stdin):
        fs = name.split(".", 1)[1] if "." in name else None
        pos = [a for a in args if not a.startswith("-")]
        if name == "mkfs":
            if "-t" in args and args.index("-t") + 1 < len(args):
                fs = args[args.index("-t") + 1]
                pos = [a for a in pos if a != fs]
            fs = fs or "ext2"
        if not pos or not pos[-1].startswith("/dev/"):
            return None
        dev = pos[-1]
        d = disk(g, dev)
        if d is None or not d.get("visible"):
            return _result([f"{name}: cannot open {dev}: No such file or directory" if fs != "xfs" else f"mkfs.xfs: cannot open {dev}: No such file or directory"], 1)
        if dev.replace("/dev/", "") == d["dev"] and d.get("partitioned"):
            pass  # formatting the whole disk of a partitioned device is allowed (it destroys the table)
        if d.get("mounted_on"):
            return _result([f"{name}: {dev} is mounted; will not make a filesystem here!"], 1)
        if d.get("fs") and not ({"-f", "-F", "-FF"} & set(args)):
            return _result([f"{dev} contains a {d['fs']} file system", "Use -f / -F to overwrite."], 1)
        if not g["root_rw"]:
            return _result([f"{name}: Read-only file system"], 1)
        d["fs"] = fs
        d["uuid"] = d.get("uuid") or f"d15c{zlib.crc32(d['dev'].encode()) & 0xFFFFFFF:07x}-0000-4000-8000-0000000000{len(d['dev']):02d}"
        return _result([f"Creating filesystem with {d['size_gb'] * 262144} 4k blocks", f"Filesystem UUID: {d['uuid']}", "Writing superblocks and filesystem accounting information: done"])
    return run_mkfs


def _mkdir(state, vm, g, args, stdin):
    paths = [a for a in args if not a.startswith("-")]
    if not paths:
        return None
    if not g["root_rw"]:
        return _result([f"mkdir: cannot create directory '{paths[0]}': Read-only file system"], 1)
    for p in paths:
        if p not in g["dirs"]:
            g["dirs"].append(p.rstrip("/") or "/")
    return _result([])


def _mount(state, vm, g, args, stdin):
    pos = [a for a in args if not a.startswith("-")]
    if "-o" in args:
        opt = args[args.index("-o") + 1] if args.index("-o") + 1 < len(args) else ""
        pos = [a for a in pos if a != opt]
        if "remount" in opt and pos == ["/"]:
            g["root_rw"] = "rw" in opt.split(",")
            return _result([])
    if not pos and "-a" not in args:
        return _result([f"{dev} on {mnt} type {'xfs' if mnt in ('/', '/boot') else 'ext4'} ({_mode(g, mnt)},relatime)" for mnt, dev in g["mounts"].items()])
    if "-a" in args:
        out = []
        for e in fstab_entries(g):
            if e["fs"] == "swap" or e["mount"] in g["mounts"]:
                continue
            info = _resolve(g, e["spec"])
            if info is None:
                if "nofail" in e["opts"]:
                    continue
                out.append(f"mount: {e['mount']}: can't find {e['spec']}.")
                continue
            if e["mount"] not in g["dirs"]:
                out.append(f"mount: {e['mount']}: mount point does not exist.")
                continue
            g["mounts"][e["mount"]] = info["device"]
            if info["disk"] is not None:
                info["disk"]["mounted_on"] = e["mount"]
        return _result(out, 1 if out else 0)
    if len(pos) == 2:
        dev, mnt = pos
        d = disk(g, dev)
        if not dev.startswith("/dev/") or d is None or not d.get("visible"):
            return _result([f"mount: {mnt}: special device {dev} does not exist."], 32)
        if not d.get("fs"):
            return _result([f"mount: {mnt}: wrong fs type, bad option, bad superblock on {dev}, missing codepage or helper program, or other error."], 32)
        if mnt not in g["dirs"]:
            return _result([f"mount: {mnt}: mount point does not exist."], 32)
        if d.get("mounted_on"):
            return _result([f"mount: {mnt}: {dev} already mounted on {d['mounted_on']}."], 32)
        if not g["root_rw"]:
            return _result([f"mount: {mnt}: cannot mount {dev} read-write on a read-only root."], 32)
        d["mounted_on"] = mnt
        g["mounts"][mnt] = f"/dev/{d['dev']}{'1' if d.get('partitioned') else ''}"
        return _result([])
    return None


def _umount(state, vm, g, args, stdin):
    pos = [a for a in args if not a.startswith("-")]
    if len(pos) != 1:
        return None
    mnt = pos[0]
    for d in g["disks"]:
        if d.get("mounted_on") == mnt:
            d["mounted_on"] = None
            g["mounts"].pop(mnt, None)
            return _result([])
    return _result([f"umount: {mnt}: not mounted."], 32)


def _touch(state, vm, g, args, stdin):
    paths = [a for a in args if not a.startswith("-")]
    if not paths or not all(p.startswith("/") for p in paths):
        return None
    out = []
    for path in paths:
        parent = path.rsplit("/", 1)[0] or "/"
        if parent in g["dirs"] or parent in g["mounts"]:
            g["files"][path] = g["files"].get(path, "")
        else:
            out.append(f"touch: cannot touch '{path}': No such file or directory")
    return _result(out, 1 if out else 0)


def _mode(g: dict, mnt: str) -> str:
    d = _io_disks(g).get(mnt)
    return "ro" if d is not None and d["io"] in ("readonly", "error") else "rw"


def _dmesg(state, vm, g, args, stdin):
    lines = [f"[    0.000000] Linux version {KERNEL}", "[    1.204118] VMware vmxnet3 virtual NIC driver"]
    for d in g["disks"]:
        if not d.get("visible"):
            continue
        lines.append(f"[   12.482113] sd 2:0:{ord(d['dev'][-1]) - ord('a')}:0: [{d['dev']}] {d['size_gb']} GiB virtual disk attached")
        if d.get("io") == "error":
            lines += [f"[ 8123.411902] sd 2:0:{ord(d['dev'][-1]) - ord('a')}:0: [{d['dev']}] tag#12 FAILED Result: hostbyte=DID_ERROR driverbyte=DRIVER_OK",
                      f"[ 8123.411977] blk_update_request: I/O error, dev {d['dev']}, sector 2048 op 0x1:(WRITE) flags 0x0 phys_seg 1 prio class 0",
                      f"[ 8123.412204] EXT4-fs error (device {d['dev']}): ext4_journal_check_start: Detected aborted journal"]
        elif d.get("io") == "readonly":
            lines.append(f"[ 8123.412204] EXT4-fs (device {d['dev']}): Remounting filesystem read-only")
    if g.get("root_io") == "error":
        lines.append("[ 9001.100000] blk_update_request: I/O error, dev sda, sector 4096 op 0x1:(WRITE)")
    return _result(lines)


def _df(state, vm, g, args, stdin):
    if not ({"-h", "-hT", "-H"} & set(args)) and args:
        return None
    out = ["Filesystem               Size  Used Avail Use% Mounted on", "/dev/mapper/rootvg-root   75G   21G   54G  28% /",
           "/dev/sda1                1014M  203M  812M  20% /boot"]
    for d in g["disks"]:
        if d.get("mounted_on"):
            if d.get("io") == "error":
                out.append(f"df: {d['mounted_on']}: Input/output error")
                continue
            out.append(f"/dev/{d['dev']}{'1' if d.get('partitioned') else ''}  {d['size_gb'] - 1}G   24K  {d['size_gb'] - 1}G   1% {d['mounted_on']}")
    return _result(out)


def _findmnt(state, vm, g, args, stdin):
    return _result(["TARGET SOURCE FSTYPE OPTIONS"] + [f"{m} {dev} {'xfs' if m in ('/', '/boot') else 'ext4'} {_mode(g, m)},relatime" for m, dev in g["mounts"].items()])


def _scan(state, vm, g, args, stdin):
    for d in g["disks"]:
        d["visible"] = True
    found = [d for d in g["disks"]]
    return _result([f"Scanning host {i} for  SCSI target IDs  0 1 2 3 4 5 6 7, all LUNs" for i in range(3)]
                   + [f"Found device: scsi 2:0:{n}:0 /dev/{d['dev']}" for n, d in enumerate(found, 1)])


def _modinfo(state, vm, g, args, stdin):
    pos = [a for a in args if not a.startswith("-")]
    if not pos:
        return None
    m = pos[0]
    if m not in g["available_modules"] and m not in g["modules"]:
        return _result([f"modinfo: ERROR: Module {m} not found."], 1)
    return _result([f"filename:       /lib/modules/{KERNEL}/kernel/net/bridge/{m}.ko", "license:        GPL",
                    f"description:    {m} kernel module", f"depends:        {','.join(MODULE_DEPS.get(m, []))}"])


def _modprobe(state, vm, g, args, stdin):
    pos = [a for a in args if not a.startswith("-")]
    if not pos or "-r" in args:
        return None
    if not _load_module(g, pos[0]):
        return _result([f"modprobe: FATAL: Module {pos[0]} not found in directory /lib/modules/{KERNEL}"], 1)
    return _result([])


def _lsmod(state, vm, g, args, stdin):
    return _result(["Module                  Size  Used by"] + [f"{m:<22} {zlib.crc32(m.encode()) % 900000 + 16384:>6}  0" for m in g["modules"]])


def _sysctl(state, vm, g, args, stdin):
    if "-p" in args or "--system" in args:
        errs = _apply_sysctl_files(g)
        applied = [f"* Applying {p} ..." for p in sorted(g["files"]) if p.startswith("/etc/sysctl.d/")]
        return _result(applied + errs, 1 if errs else 0)
    kv = [a for a in args if not a.startswith("-")]
    if not kv:
        return None
    out, code = [], 0
    for item in kv:
        key, _, val = item.partition("=")
        err = sysctl_prereq(g, key)
        if err:
            out.append(err)
            code = 1
            continue
        if "=" in item:
            if "-w" not in args and "=" in item and not any(a == "-w" for a in args):
                pass
            g["sysctl"][key] = val
            out.append(f"{key} = {val}")
        else:
            if key not in g["sysctl"] and not key.startswith("net.bridge."):
                return None
            out.append(f"{key} = {g['sysctl'].get(key, '0')}")
    return _result(out, code)


def _journalctl(state, vm, g, args, stdin):
    if not g["journal"] and g["mode"] != "emergency":
        return None
    head = ["-- Journal begins --"]
    return _result(head + (g["journal"] or ["No entries."]))


def _systemctl(state, vm, g, args, stdin):
    words = [a for a in args if not a.startswith("-")]
    if "--failed" in args or (words[:1] == ["list-units"] and "--failed" in args):
        failed = [(u, v) for u, v in g["units"].items() if v.get("state") == "failed"]
        if "kubelet" in g.get("unit_rules", []) and not (derived_unit(g, "kubelet") or {}).get("state", "").startswith("active"):
            failed.append(("kubelet.service", {"state": "failed"}))
        failed += [(f"{e['mount'].strip('/') or 'root'}.mount", {"state": "failed"}) for e in bad_fstab_entries(g)] if g["mode"] == "emergency" else []
        if not failed:
            return _result(["0 loaded units listed."])
        return _result(["UNIT LOAD ACTIVE SUB DESCRIPTION"] + [f"● {u} loaded failed failed" for u, _ in failed] + [f"{len(failed)} loaded units listed."])
    if words[:1] == ["status"] and len(words) > 1:
        unit = words[1]
        info = derived_unit(g, unit) or g["units"].get(unit)
        if info is None and unit.endswith(".mount") and g["mode"] == "emergency":
            mnt = "/" + unit[:-6]
            if any(e["mount"] == mnt for e in bad_fstab_entries(g)):
                info = {"state": "failed", "detail": [f"Job for {unit} failed: device not found"]}
        if info is None:
            return None
        return _result([f"● {unit} - {unit}", f"     Active: {info['state']}"] + info.get("detail", []))
    if words[:1] in (["daemon-reload"],):
        return _result([])
    if words[:1] in (["restart"], ["start"], ["stop"], ["reload"], ["enable"], ["disable"]) and len(words) > 1:
        unit = words[1].removesuffix(".service")
        derived = derived_unit(g, unit)
        if derived is None and unit not in g["units"] and f"{unit}.service" not in g["units"]:
            return None
        if derived is None:
            key = unit if unit in g["units"] else f"{unit}.service"
            if words[0] in ("restart", "start"):
                g["units"][key]["state"] = "active (running)"
            elif words[0] == "stop":
                g["units"][key]["state"] = "inactive (dead)"
        return _result([])
    if words[:1] in (["default"], ["reboot"], ["isolate"]):
        return _boot_attempt(state, vm, g, from_default=words[:1] == ["default"])
    return None


def derived_unit(g: dict, unit: str) -> dict | None:
    """Units whose health follows guest state (so `systemctl status` always tells the truth)."""
    if unit == "kubelet" and "kubelet" in g.get("unit_rules", []):
        ok = "br_netfilter" in g["modules"] and g["sysctl"].get("net.bridge.bridge-nf-call-iptables") == "1"
        if ok:
            return {"state": "active (running)", "detail": ["kubelet[812]: network plugin ready"]}
        return {"state": "activating (auto-restart)", "detail": [
            "kubelet[812]: F0101 failed to run Kubelet: /proc/sys/net/bridge/bridge-nf-call-iptables does not exist",
            "systemd[1]: kubelet.service: Main process exited, code=exited, status=255/EXCEPTION"]}
    return None


def _boot_attempt(state, vm, g, from_default: bool = False):
    """`exit`/`systemctl default`/`reboot`: the guest tries to boot again; the console replays the boot."""
    if g["mode"] == "emergency" and bad_fstab_entries(g) and from_default:
        return _result([f"Failed to start default.target: Dependency failed for {e['mount']}." for e in bad_fstab_entries(g)], 1)
    return _result([], 0, reboot=True)


def _reboot(state, vm, g, args, stdin):
    return _boot_attempt(state, vm, g)


def _exit(state, vm, g, args, stdin):
    if g["mode"] == "emergency":
        return _boot_attempt(state, vm, g, from_default=True)
    return None


def _shutdown(state, vm, g, args, stdin):
    if "-r" in args or "--reboot" in args:
        return _boot_attempt(state, vm, g)
    return None


def _sed(state, vm, g, args, stdin):
    """`sed -i <expr> /etc/fstab` with `/pat/d`, `/pat/s/^/#/`, `s/a/b/` and `/pat/s/a/b/`."""
    if "-i" not in args and not any(a.startswith("-i") for a in args):
        return None
    pos = [a for a in args if not a.startswith("-")]
    if len(pos) != 2 or pos[1] != "/etc/fstab":
        return None
    if not g["root_rw"]:
        return _result(["sed: couldn't open temporary file /etc/sedXXXXXX: Read-only file system"], 4)
    expr = pos[0]
    m = re.fullmatch(r"(?:/(?P<pat>[^/]+)/)?(?P<cmd>d|s(?P<d>[/|#,])(?P<a>.*?)(?P=d)(?P<b>.*?)(?P=d)(?P<f>g?))", expr)
    if not m:
        return None
    pat, cmd = m.group("pat"), m.group("cmd")
    out = []
    for ln in g["fstab"]:
        try:
            hit = re.search(pat, ln) if pat else True
        except re.error:
            return None
        if not hit:
            out.append(ln)
        elif cmd == "d":
            continue
        else:
            a, b = m.group("a"), m.group("b").replace("&", r"\g<0>")
            try:
                out.append(re.sub(a, b, ln, count=0 if m.group("f") else 1))
            except re.error:
                return None
    g["fstab"] = out
    return _result([])


COMMANDS: dict[str, Callable] = {
    "echo": _echo, "printf": _printf, "cat": _cat, "ls": _ls, "blkid": _blkid, "lsblk": _lsblk, "fdisk": _fdisk,
    "parted": _parted, "sfdisk": _sfdisk, "mkfs.ext4": _mkfs("mkfs.ext4"), "mkfs.xfs": _mkfs("mkfs.xfs"),
    "mkfs.ext3": _mkfs("mkfs.ext3"), "mkfs": _mkfs("mkfs"), "mkdir": _mkdir, "mount": _mount, "umount": _umount,
    "df": _df, "findmnt": _findmnt, "rescan-scsi-bus.sh": _scan, "modinfo": _modinfo, "modprobe": _modprobe,
    "lsmod": _lsmod, "sysctl": _sysctl, "journalctl": _journalctl, "systemctl": _systemctl, "reboot": _reboot,
    "exit": _exit, "shutdown": _shutdown, "sed": _sed, "dmesg": _dmesg, "touch": _touch,
}

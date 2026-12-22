"""More RHEL 9 command models for graded labs: tuned-adm, grubby and /proc/cmdline, rsyslog routing with `logger -p`, `hostname -f`,
vgcreate / lvcreate / lvremove with mkfs on a new volume, and unit sandboxing / ordering helpers used by START_HOOKS.

Same rules as the other lw_* modules: the world lives in `lx(state)` and the virtual filesystem; handlers return None when a lab did
not seed the state they need so every other lab keeps the older behaviour.
"""
from __future__ import annotations

import hashlib
import re
import time
from typing import Optional

from . import lw_boot, lw_pkg
from .lw_core import CmdOut, UsageErr, ap, children, exists, fail, lx, ok, parse_opts

GIB = 1024 ** 3
MIB = 1024 ** 2


# =========================================================================== tuned-adm
TUNED_PROFILES = [("accelerator-performance", "Throughput performance based tuning with disabled higher latency STOP states"),
                  ("balanced", "General non-specialized TuneD profile"), ("desktop", "Optimize for the desktop use-case"),
                  ("hpc-compute", "Optimize for HPC compute workloads"), ("latency-performance", "Optimize for deterministic performance at the cost of increased power consumption"),
                  ("network-latency", "Optimize for deterministic performance at the cost of increased power consumption, focused on low latency network performance"),
                  ("network-throughput", "Optimize for streaming network throughput, generally only necessary on older CPUs or 40G+ networks"),
                  ("powersave", "Optimize for low power consumption"), ("throughput-performance", "Broadly applicable tuning that provides excellent performance across a variety of common server workloads"),
                  ("virtual-guest", "Optimize for running inside a virtual guest"), ("virtual-host", "Optimize for running KVM guests")]


def tuned_active(state) -> str:
    txt = (state.read_file("/etc/tuned/active_profile") or "").strip()
    return txt or lx(state).get("tuned", {}).get("active", "")


def cmd_tuned_adm(shell, args):
    st = shell.state
    if "tuned" not in lx(st):
        return None
    words = [a for a in args if not a.startswith("-")]
    verb = words[0] if words else "active"
    svc = st.services.get("tuned")
    if svc is None or svc.active != "active":
        return fail("Cannot talk to TuneD daemon via DBus. Is TuneD daemon running?", 1)
    active = tuned_active(st)
    if verb == "active":
        return ok(f"Current active profile: {active}") if active else ok("No current active profile.")
    if verb == "list":
        lines = ["Available profiles:"] + [f"- {n:<29}- {d}" for n, d in TUNED_PROFILES]
        lines.append(f"Current active profile: {active}" if active else "No current active profile.")
        return ok("\n".join(lines))
    if verb == "recommend":
        return ok(lx(st)["tuned"].get("recommend", "virtual-guest"))
    if verb in ("profile", "profile_info"):
        if verb == "profile_info":
            n = words[1] if len(words) > 1 else active
            d = dict(TUNED_PROFILES).get(n)
            return ok(f"Profile name:\n{n}\n\nProfile summary:\n{d}") if d else fail(f"Profile '{n}' was not found.", 1)
        if st.current_user != "root":
            return fail("Cannot talk to TuneD daemon via DBus. Is TuneD daemon running?", 1)
        names = words[1:]
        if not names:
            return ok(f"Current active profile: {active}")
        bad = [n for n in names if n not in dict(TUNED_PROFILES)]
        if bad:
            return fail(f"Invalid profile(s): {', '.join(bad)}\nTrying to set profile(s) failed.\nProfile(s) not found: {bad[0]}" if False else f"Invalid profile: '{bad[0]}'", 1)
        st.write_file("/etc/tuned/active_profile", names[0] + "\n")
        lx(st)["tuned"]["active"] = names[0]
        return ok("")
    if verb == "off":
        st.write_file("/etc/tuned/active_profile", "\n")
        lx(st)["tuned"]["active"] = ""
        return ok("")
    if verb == "verify":
        return ok("Verification succeeded, current system settings match the preset profile.\nSee TuneD log file ('/var/log/tuned/tuned.log') for details.") if active else \
            fail("Cannot verify without an active profile.", 1)
    return fail(f"Unknown command: {verb}\nUsage: tuned-adm [-h|--help] [list|active|profile|recommend|verify|auto_profile|off] ...", 2)


# =========================================================================== grubby and /proc/cmdline
STOCK_ARGS = "ro crashkernel=1G-4G:192M,4G-64G:256M,64G-:512M resume=/dev/mapper/rhel-swap rd.lvm.lv=rhel/root rd.lvm.lv=rhel/swap rhgb quiet"
KERNELS = ["5.14.0-362.8.1.el9_3.x86_64", "5.14.0-284.30.1.el9_2.x86_64"]


def grub(state) -> dict:
    g = lx(state).setdefault("grub", {})
    if "kernels" not in g:
        g["kernels"] = [{"version": v, "args": STOCK_ARGS} for v in KERNELS]
        g["default"] = 0
        g["boot_cmdline"] = _cmdline(g, 0)
        g["boot_kernel"] = KERNELS[0]
    return g


def _cmdline(g: dict, idx: int) -> str:
    k = g["kernels"][idx]
    return f"BOOT_IMAGE=(hd0,msdos1)/vmlinuz-{k['version']} root=/dev/mapper/rhel-root {k['args']}"


def sync_proc_cmdline(state) -> None:
    g = grub(state)
    state.write_file("/proc/cmdline", g["boot_cmdline"] + "\n")


def grub_boot(state) -> None:
    """Reboot: the kernel and command line are whatever the default boot entry says now."""
    g = grub(state)
    g["default"] = min(g["default"], len(g["kernels"]) - 1)
    g["boot_cmdline"] = _cmdline(g, g["default"])
    g["boot_kernel"] = g["kernels"][g["default"]]["version"]
    state.kernel = g["boot_kernel"]
    sync_proc_cmdline(state)


def _entry_text(g: dict, idx: int) -> str:
    k = g["kernels"][idx]
    return (f"index={idx}\nkernel=\"/boot/vmlinuz-{k['version']}\"\nargs=\"{k['args']}\"\nroot=\"/dev/mapper/rhel-root\"\n"
            f"initrd=\"/boot/initramfs-{k['version']}.img\"\ntitle=\"Red Hat Enterprise Linux ({k['version']}) 9.3 (Plow)\"\nid=\"{hashlib.md5(k['version'].encode()).hexdigest()}-{k['version']}\"")


def _select(g: dict, spec: str) -> Optional[list[int]]:
    if spec == "ALL":
        return list(range(len(g["kernels"])))
    if spec == "DEFAULT":
        return [g["default"]]
    for i, k in enumerate(g["kernels"]):
        if spec in (f"/boot/vmlinuz-{k['version']}", f"/boot/vmlinuz-{k['version']}.img"):
            return [i]
    return None


def cmd_grubby(shell, args):
    st = shell.state
    if "grub" not in lx(st) and "grub_lab" not in lx(st):
        return None
    g = grub(st)
    opts = {}
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("--") and "=" in a:
            k, v = a[2:].split("=", 1)
            opts[k] = v
        elif a.startswith("--"):
            opts[a[2:]] = True
        i += 1
    if st.current_user != "root":
        return fail("grubby fatal error: unable to find a suitable template", 1)
    if "default-kernel" in opts:
        return ok(f"/boot/vmlinuz-{g['kernels'][g['default']]['version']}")
    if "default-index" in opts:
        return ok(str(g["default"]))
    if "default-title" in opts:
        return ok(f"Red Hat Enterprise Linux ({g['kernels'][g['default']]['version']}) 9.3 (Plow)")
    if "set-default" in opts:
        sel = _select(g, str(opts["set-default"]))
        if not sel:
            return fail(f"The param {opts['set-default']} is incorrect", 1)
        g["default"] = sel[0]
        return ok(f"The default is /boot/loader/entries/{hashlib.md5(g['kernels'][sel[0]]['version'].encode()).hexdigest()}-{g['kernels'][sel[0]]['version']}.conf with index {sel[0]} and kernel /boot/vmlinuz-{g['kernels'][sel[0]]['version']}")
    if "set-default-index" in opts:
        n = str(opts["set-default-index"])
        if not n.isdigit() or int(n) >= len(g["kernels"]):
            return fail(f"The param {n} is incorrect", 1)
        g["default"] = int(n)
        return ok("")
    if "info" in opts:
        sel = _select(g, str(opts["info"]))
        if sel is None:
            return fail(f"grubby: no such kernel: {opts['info']}" if False else f"The param {opts['info']} is incorrect", 1)
        return ok("\n".join(_entry_text(g, i) for i in sel))
    if "update-kernel" in opts:
        sel = _select(g, str(opts["update-kernel"]))
        if not sel:
            return fail(f"grubby: kernel not found: {opts['update-kernel']}" if False else "The param is incorrect", 1)
        add = str(opts.get("args", "")).split()
        rem = str(opts.get("remove-args", "")).split()
        for i in sel:
            cur = g["kernels"][i]["args"].split()
            for r in rem:
                key = r.split("=")[0]
                cur = [c for c in cur if (c != r if "=" in r else c.split("=")[0] != key)]
            for a in add:
                key = a.split("=")[0]
                if "=" in a:
                    cur = [c for c in cur if c.split("=")[0] != key]
                if a not in cur:
                    cur.append(a)
            g["kernels"][i]["args"] = " ".join(cur)
        return ok("")
    return fail("grubby version 8.40\nUsage: grubby [OPTION]...\n  --info=KERNEL | --default-kernel | --set-default=KERNEL | --update-kernel=KERNEL --args=ARGS --remove-args=ARGS", 1)


# =========================================================================== rsyslog routing and logger
FACILITIES = ["kern", "user", "mail", "daemon", "auth", "syslog", "lpr", "news", "uucp", "cron", "authpriv", "ftp", "ntp", "security", "console", "mark"] + [f"local{i}" for i in range(8)]
LEVELS = ["emerg", "alert", "crit", "err", "warning", "notice", "info", "debug"]
LEVEL_ALIAS = {"panic": "emerg", "error": "err", "warn": "warning"}
DEFAULT_RSYSLOG = (
    "global(workDirectory=\"/var/lib/rsyslog\")\nmodule(load=\"builtin:omfile\" Template=\"RSYSLOG_TraditionalFileFormat\")\n"
    "include(file=\"/etc/rsyslog.d/*.conf\" mode=\"optional\")\n\n"
    "*.info;mail.none;authpriv.none;cron.none                /var/log/messages\nauthpriv.*                                              /var/log/secure\n"
    "mail.*                                                  -/var/log/maillog\ncron.*                                                  /var/log/cron\n"
    "*.emerg                                                 :omusrmsg:*\nuucp,news.crit                                          /var/log/spooler\n"
    "local7.*                                                /var/log/boot.log\n")


def rsyslog_text(state) -> str:
    base = state.read_file("/etc/rsyslog.conf")
    if base is None:
        base = DEFAULT_RSYSLOG
    out = [base]
    if re.search(r"/etc/rsyslog\.d", base) or "IncludeConfig" in base:
        for n in sorted(children(state, "/etc/rsyslog.d")):
            if n.endswith(".conf"):
                out.append(state.read_file(f"/etc/rsyslog.d/{n}") or "")
    return "\n".join(out)


def _rules(text: str) -> list[tuple[list[tuple[list[str], str, bool, bool]], str]]:
    rules = []
    for raw in text.splitlines():
        ln = raw.split("#", 1)[0].strip()
        if not ln or ln.startswith(("$", "module(", "global(", "include(", "template(", "if ", "input(")):
            continue
        parts = ln.split(None, 1)
        if len(parts) != 2 or ("." not in parts[0] and parts[0] != "*"):
            continue
        sel, action = parts
        pieces = []
        for piece in sel.split(";"):
            if "." not in piece:
                continue
            facs, lvl = piece.rsplit(".", 1)
            neg_exact = lvl.startswith("!=")
            exact = lvl.startswith("=")
            neg = lvl.startswith("!") and not neg_exact
            lv = lvl.lstrip("=!")
            pieces.append((facs.split(","), LEVEL_ALIAS.get(lv, lv), exact, neg or neg_exact))
        rules.append((pieces, action))
    return rules


def _matches(pieces, fac: str, lvl: str) -> bool:
    """Selector semantics: pieces are applied left to right; `none` clears a facility, later pieces can re-add."""
    matched = False
    li = LEVELS.index(lvl)
    for facs, lv, exact, neg in pieces:
        if not ("*" in facs or fac in facs):
            continue
        if lv == "none":
            matched = False
        elif lv == "*":
            matched = True
        elif lv in LEVELS:
            hit = (li == LEVELS.index(lv)) if exact else (li <= LEVELS.index(lv))
            if neg:
                if hit:
                    matched = False
            elif hit:
                matched = True
    return matched


def rsyslog_hook(state, shell):
    lx(state)["rsyslog_loaded"] = rsyslog_text(state)
    return None


def route_log(state, fac: str, lvl: str, tag: str, msg: str, pid: int) -> list[str]:
    """Append the line to every file whose rule matches (using the config rsyslog loaded when it last started)."""
    svc = state.services.get("rsyslog")
    if svc is None or svc.active != "active":
        return []
    text = lx(state).get("rsyslog_loaded")
    if text is None:
        text = lx(state)["rsyslog_loaded"] = rsyslog_text(state)
    ts = time.strftime("%b %e %H:%M:%S", time.gmtime())
    line = f"{ts} {state.hostname} {tag}[{pid}]: {msg}\n"
    hit = []
    for pieces, action in _rules(text):
        if not _matches(pieces, fac, lvl):
            continue
        path = action.strip().lstrip("-")
        if not path.startswith("/"):
            continue
        cur = state.read_file(path) or ""
        state.write_file(path, cur + line)
        n = state.vfs[path]
        n.setdefault("owner", "root")
        n.setdefault("group", "root")
        n["mode"] = n.get("mode", "600") if path in state.vfs and n.get("mode") else "600"
        hit.append(path)
    return hit


def cmd_logger(shell, args):
    st = shell.state
    if "rsyslog_loaded" not in lx(st) and "rsyslog_lab" not in lx(st):
        return None
    try:
        o, ops = parse_opts("logger", args, "p:t:isn:u:", ["priority=", "tag=", "id", "stderr"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'logger --help' for more information.", "").strip(), 1)
    pri = o.get("p") or o.get("priority") or "user.notice"
    fac, _, lvl = pri.partition(".")
    lvl = LEVEL_ALIAS.get(lvl or "notice", lvl or "notice")
    if fac not in FACILITIES or lvl not in LEVELS:
        return fail(f"logger: unknown facility name: {fac}" if fac not in FACILITIES else f"logger: unknown level name: {lvl}", 1)
    tag = o.get("t") or o.get("tag") or st.current_user
    msg = " ".join(ops)
    if not msg:
        return ok("")
    st.pid_counter = getattr(st, "pid_counter", 900) + 3
    route_log(st, fac, lvl, tag, msg, st.pid_counter)
    try:
        from . import lw_sys
        lw_sys.jlog(st, tag, f"{tag}[{st.pid_counter}]", msg, LEVELS.index(lvl))
    except Exception:  # noqa: BLE001
        pass
    return ok("")


# =========================================================================== hostname
def _hosts_names(state) -> list[tuple[str, list[str]]]:
    rows = []
    for ln in (state.read_file("/etc/hosts") or "").splitlines():
        parts = ln.split("#", 1)[0].split()
        if len(parts) >= 2:
            rows.append((parts[0], parts[1:]))
    return rows


def fqdn(state) -> tuple[Optional[str], Optional[str]]:
    """(canonical name, ip) the way glibc resolves the host's own name: first matching /etc/hosts line, else the myhostname module."""
    hn = state.hostname
    for ip, names in _hosts_names(state):
        if hn in names or any(n.split(".")[0] == hn.split(".")[0] and n == hn for n in names):
            return names[0], ip
    short = hn.split(".")[0]
    for ip, names in _hosts_names(state):
        if short in names:
            return names[0], ip
    from . import lw_net
    addrs = lw_net.net(state).get("addrs", {}).get("eth0", [])
    return hn, (addrs[0].split("/")[0] if addrs else "127.0.0.1")


def cmd_hostname(shell, args):
    st = shell.state
    flags = [a for a in args if a.startswith("-")]
    ops = [a for a in args if not a.startswith("-")]
    if ops:
        if st.current_user != "root":
            return fail("hostname: you must be root to change the host name", 1)
        st.hostname = ops[0]
        st.env["HOSTNAME"] = ops[0]
        return ok("")
    canon, ip = fqdn(st)
    if "-f" in flags or "--fqdn" in flags or "--long" in flags:
        return ok(canon or st.hostname)
    if "-s" in flags or "--short" in flags:
        return ok(st.hostname.split(".")[0])
    if "-d" in flags or "--domain" in flags:
        c = canon or st.hostname
        return ok(c.split(".", 1)[1] if "." in c else "")
    if "-i" in flags or "--ip-address" in flags or "-I" in flags or "--all-ip-addresses" in flags:
        return ok(ip or "127.0.0.1")
    if flags and not any(f in flags for f in ("-v", "--verbose")):
        return fail(f"hostname: invalid option -- '{flags[0].lstrip('-')[:1]}'\nUsage: hostname [-b] {{hostname|-F file}}         set host name (from file)\n"
                    f"       hostname [-a|-A|-d|-f|-i|-I|-s|-y]         display formatted name\n       hostname                                   display host name", 1)
    return ok(st.hostname)


# =========================================================================== LVM: vgcreate / lvcreate / lvremove / mkfs on a new volume
def _size_bytes(spec: str) -> Optional[int]:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([bBsSkKmMgGtT]?)(?:i?[bB])?", spec)
    if not m:
        return None
    mult = {"": MIB, "b": 1, "s": 512, "k": 1024, "m": MIB, "g": GIB, "t": 1024 * GIB}[m.group(2).lower()]
    return int(float(m.group(1)) * mult)


def cmd_vgcreate(shell, args):
    st = shell.state
    l = lw_pkg.lvm(st)
    if not l["pvs"] and not l["disks"]:
        return None
    try:
        o, ops = parse_opts("vgcreate", args, "vfsyl:p:", ["verbose", "force", "yes", "physicalextentsize="])
    except UsageErr as e:
        return fail(e.msg, 3)
    if len(ops) < 2:
        return fail("  Please provide volume group name and physical volumes\n  Run `vgcreate --help' for more information.", 3)
    vg, devs = ops[0], ops[1:]
    if st.current_user != "root":
        return fail("  WARNING: Running as a non-root user. Functionality may be unavailable.\n  /run/lock/lvm/P_global:aux: open failed: Permission denied", 5)
    if not re.fullmatch(r"[A-Za-z0-9+_.][A-Za-z0-9+_.-]*", vg):
        return fail(f"  Volume group name \"{vg}\" has invalid characters.\n  Run `vgcreate --help' for more information.", 3)
    if vg in l["vgs"]:
        return fail(f"  A volume group called {vg} already exists.", 5)
    for d in devs:
        if d not in l["disks"] and d not in l["pvs"]:
            return fail(f"  Device {d} not found.", 5)
        if d in l["pvs"] and l["pvs"][d]["vg"]:
            return fail(f"  Physical volume '{d}' is already in volume group '{l['pvs'][d]['vg']}'\n  Unable to add physical volume '{d}' to volume group '{vg}'\n  Cannot process volume group {vg}", 5)
    out = []
    for d in devs:
        if d not in l["pvs"]:
            l["pvs"][d] = {"vg": "", "size": l["disks"][d]}
            out.append(f"  Physical volume \"{d}\" successfully created.")
        l["pvs"][d]["vg"] = vg
    l["vgs"][vg] = {}
    out.append(f"  Volume group \"{vg}\" successfully created")
    return ok("\n".join(out))


def cmd_lvcreate(shell, args):
    st = shell.state
    l = lw_pkg.lvm(st)
    if not l["vgs"]:
        return None
    try:
        o, ops = parse_opts("lvcreate", args, "L:l:n:yvWZ", ["size=", "extents=", "name=", "yes", "wipesignatures=", "zero="])
    except UsageErr as e:
        return fail(e.msg, 3)
    if st.current_user != "root":
        return fail("  WARNING: Running as a non-root user. Functionality may be unavailable.\n  /run/lock/lvm/P_global:aux: open failed: Permission denied", 5)
    vg = ops[0] if ops else None
    if not vg:
        return fail("  Please specify a logical volume to act on.\n  Run `lvcreate --help' for more information." if False else "  Please provide a volume group name\n  Run `lvcreate --help' for more information.", 3)
    vg = vg.replace("/dev/", "")
    if vg not in l["vgs"]:
        return fail(f"  Volume group \"{vg}\" not found\n  Cannot process volume group {vg}", 5)
    name = o.get("n") or o.get("name")
    size_s = o.get("L") or o.get("size")
    ext_s = o.get("l") or o.get("extents")
    if not size_s and not ext_s:
        return fail("  Please specify either size or extents but not both.", 3)
    if size_s and ext_s:
        return fail("  Please specify either size or extents but not both.", 3)
    total = lw_pkg.vg_size(l, vg)
    used = lw_pkg.vg_used(l, vg)
    free = total - used
    if size_s:
        sz = _size_bytes(size_s)
        if sz is None:
            return fail(f"  Invalid argument for --size: {size_s}\n  Error during parsing of command line.", 3)
    else:
        m = re.fullmatch(r"(\d+)%(FREE|VG|PVS)", ext_s, re.I)
        if m:
            base = free if m.group(2).upper() in ("FREE", "PVS") else total
            sz = base * int(m.group(1)) // 100
        elif ext_s.isdigit():
            sz = int(ext_s) * lw_pkg.EXTENT
        else:
            return fail(f"  Invalid argument for --extents: {ext_s}\n  Error during parsing of command line.", 3)
    sz = (sz + lw_pkg.EXTENT - 1) // lw_pkg.EXTENT * lw_pkg.EXTENT
    if sz <= 0:
        return fail("  Volume size may not be zero.", 5)
    if sz > free:
        return fail(f"  Volume group \"{vg}\" has insufficient free space ({free // lw_pkg.EXTENT} extents): {sz // lw_pkg.EXTENT} required.", 5)
    if not name:
        n = 0
        while f"{vg}/lvol{n}" in l["lvs"]:
            n += 1
        name = f"lvol{n}"
    if not re.fullmatch(r"[A-Za-z0-9+_.][A-Za-z0-9+_.-]*", name):
        return fail(f"  Logical volume name \"{name}\" has invalid characters.\n  Run `lvcreate --help' for more information.", 3)
    if f"{vg}/{name}" in l["lvs"]:
        return fail(f"  Logical Volume \"{name}\" already exists in volume group \"{vg}\"", 5)
    l["lvs"][f"{vg}/{name}"] = {"size": sz, "mount": "", "fstype": "", "new": True}
    return ok(f"  Logical volume \"{name}\" created.")


def cmd_lvremove(shell, args):
    st = shell.state
    l = lw_pkg.lvm(st)
    if not l["lvs"]:
        return None
    ops = [a for a in args if not a.startswith("-")]
    force = any(a in ("-f", "-y", "--force", "--yes") for a in args)
    if not ops:
        return fail("  Please enter a logical volume path.\n  Run `lvremove --help' for more information." if False else "  Please enter one or more logical volume paths\n  Run `lvremove --help' for more information.", 3)
    out = []
    for path in ops:
        key = lw_pkg._find_lv(l, path)  # noqa: SLF001
        if key is None:
            return fail(f"  Failed to find logical volume \"{path.replace('/dev/', '')}\"", 5)
        lv = l["lvs"][key]
        if lv.get("mount"):
            return fail(f"  Logical volume {key} contains a filesystem in use.", 5)
        if not force:
            return fail(f"Do you really want to remove active logical volume {key}? [y/n]: n\n  Logical volume {key} not removed.", 5)
        del l["lvs"][key]
        out.append(f"  Logical volume \"{key.split('/')[1]}\" successfully removed.")
    return ok("\n".join(out))


def cmd_mkfs_new_lv(shell, args, fstype: str = ""):
    """mkfs.xfs / mkfs.ext4 / mkswap on a freshly created logical volume (no filesystem yet); other devices fall through."""
    st = shell.state
    l = lw_pkg.lvm(st)
    ops = [a for a in args if not a.startswith("-")]
    if not ops:
        return None
    key = lw_pkg._find_lv(l, ops[-1])  # noqa: SLF001
    if key is None or l["lvs"][key].get("fstype", "x") != "":
        return None
    if not fstype:
        for i, a in enumerate(args):
            if a == "-t" and i + 1 < len(args):
                fstype = args[i + 1]
        fstype = fstype or "ext2"
    if st.current_user != "root":
        return fail(f"mkfs.{fstype}: cannot open {ops[-1]}: Permission denied", 1)
    lv = l["lvs"][key]
    lv["fstype"] = fstype
    lv["uuid"] = hashlib.md5((key + fstype + str(lv["size"])).encode()).hexdigest()
    dev = f"/dev/mapper/{key.split('/')[0].replace('-', '--')}-{key.split('/')[1].replace('-', '--')}"
    if fstype == "xfs":
        return ok(f"meta-data={dev:<24}isize=512    agcount=4, agsize={lv['size'] // 4096 // 4} blks\n         =                       sectsz=512   attr=2, projid32bit=1\n"
                  f"data     =                       bsize=4096   blocks={lv['size'] // 4096}, imaxpct=25\nnaming   =version 2              bsize=4096   ascii-ci=0, ftype=1\n"
                  "log      =internal log           bsize=4096   blocks=2560, version=2\nrealtime =none                   extsz=4096   blocks=0, rtextents=0")
    return ok(f"mke2fs 1.46.5 (30-Dec-2021)\nCreating filesystem with {lv['size'] // 4096} 4k blocks\nAllocating group tables: done\nWriting inode tables: done\nWriting superblocks and filesystem accounting information: done")


def cmd_mkswap_lv(shell, args):
    """mkswap on a new logical volume: becomes a swap signature holder for swapon (see lw_host)."""
    st = shell.state
    l = lw_pkg.lvm(st)
    ops = [a for a in args if not a.startswith("-")]
    if not ops:
        return None
    key = lw_pkg._find_lv(l, ops[-1])  # noqa: SLF001
    if key is None:
        return None
    lv = l["lvs"][key]
    if lv.get("fstype", "x") not in ("", "swap"):
        return None
    lv["fstype"] = "swap"
    uuid = hashlib.md5((key + "swap").encode()).hexdigest()
    lv["uuid"] = uuid
    uuid_s = f"{uuid[:8]}-{uuid[8:12]}-{uuid[12:16]}-{uuid[16:20]}-{uuid[20:32]}"
    return ok(f"Setting up swapspace version 1, size = {lv['size'] / GIB:.1f} GiB ({lv['size']} bytes)\nno label, UUID={uuid_s}")


# =========================================================================== START_HOOK helpers for sandboxing and ordering
def unit_prop(state, unit: str, key: str, default: str = "") -> str:
    from . import lw_sys
    return lw_sys.props_of(state, unit).get(key, default)


def readonly_failure(state, unit: str, paths: list[str], ident: str) -> Optional[dict]:
    """With ProtectSystem=strict (or full for /etc,/usr) and ProtectHome, the unit sees the filesystem read-only except ReadWritePaths=."""
    ps = unit_prop(state, unit, "ProtectSystem", "no")
    rw = unit_prop(state, unit, "ReadWritePaths", "").split()
    if ps not in ("strict", "full", "yes", "true"):
        return None
    for p in paths:
        if any(p == r or p.startswith(r.rstrip("/") + "/") for r in rw):
            continue
        if ps == "strict" or any(p.startswith(x) for x in ("/usr", "/boot", "/efi", "/etc")):
            return {"status": "1/FAILURE", "ident": ident, "journal": [f"{ident}: cannot write {p}/data.db: Read-only file system",
                                                                     f"{ident}: fatal: data directory is not writable, exiting"]}
    return None


def memory_limit_bytes(state, unit: str) -> Optional[int]:
    v = unit_prop(state, unit, "MemoryMax", "") or unit_prop(state, unit, "MemoryLimit", "")
    if not v or v == "infinity":
        return None
    return _size_bytes(v)


from . import lw_sys  # noqa: E402

lw_sys.START_HOOKS["rsyslog"] = rsyslog_hook

HANDLERS = {
    "tuned-adm": cmd_tuned_adm, "grubby": cmd_grubby, "logger": cmd_logger, "hostname": cmd_hostname, "vgcreate": cmd_vgcreate, "lvcreate": cmd_lvcreate,
    "lvremove": cmd_lvremove,
}
_ = (lw_boot, ap, exists, CmdOut)

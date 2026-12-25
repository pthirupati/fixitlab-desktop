"""Storage and hardware tools: multipath, mpathconf, iscsiadm, mdadm, smartctl, sensors, lldpctl, fwupdmgr, nvidia-ctk, pg_restore.

Labs whose subject is a SAN LUN or a RAID set get those disks added to the guest (see `seed`); everything the tools change is
reflected in the block devices, /proc/mdstat or configuration files of that same guest.
"""
from __future__ import annotations

import json
import re

from .lw_core import lx
from .tech_cli import CmdOut, Usage, flags, store

PORTAL = "10.0.0.50"
IQN = "iqn.2026-01.lab.fixitlab:storage.lun1"
WWID = "3600508b4000971fb0000900002a40000"


def _slug(shell) -> str:
    return (getattr(shell.state, "scenario_slug", "") or "").lower()


def _disk(shell, name: str, size: str = "50G"):
    from .rhel_os import SimBlockDevice
    shell.state.block_devices.setdefault(name, SimBlockDevice(name, size, "disk"))


def seed(shell) -> None:
    """Add the disks and daemons a SAN or RAID practice lab talks about. Never touches the graded Linux labs' world."""
    slug = _slug(shell)
    if lx(shell.state).get("active") or not re.search(r"multipath|iscsi|mdadm|raid-degraded|single-path", slug):
        return
    from .rhel_os import SimService
    done = store(shell, "seeded", {"done": False})
    if done["done"]:
        return
    done["done"] = True
    for unit in ("multipathd", "iscsid"):
        shell.state.services.setdefault(unit, SimService(unit, active="inactive", enabled="disabled", description=f"{unit} service"))
    if "multipath" in slug:
        _disk(shell, "/dev/sdb")
        _disk(shell, "/dev/sdc")
        _san(shell)["paths"] = ["sdb", "sdc"]
    if "single-path" in slug:
        _disk(shell, "/dev/sdb")
        _san(shell).update(paths=["sdb"], single=True, map=True)
        shell.state.services["multipathd"] = SimService("multipathd", active="active", enabled="enabled",
                                                        description="multipathd service")
    # "setup" labs install the package and write the file themselves.
    if re.search(r"multipath|single-path", slug) and "setup" not in slug and shell.state.read_file("/etc/multipath.conf") is None:
        shell.state.write_file("/etc/multipath.conf", "defaults {\n\tuser_friendly_names yes\n\tfind_multipaths yes\n}\n\nblacklist {\n}\n")
    if re.search(r"mdadm|raid", slug):
        for name in ("/dev/sdb", "/dev/sdc", "/dev/sdd"):
            _disk(shell, name)
        _raid(shell)["md0"] = {"level": 1, "devices": 2, "members": {"sdb": "active", "sdc": "faulty"}}
        _write_mdstat(shell)


def _service_up(shell, unit: str) -> bool:
    return getattr(shell.state.services.get(unit), "active", "") == "active"


# ── device-mapper multipath ──────────────────────────────────────────────────

def _san(shell) -> dict:
    return store(shell, "san", lambda: {"paths": [], "map": False, "nodes": {}, "sessions": []})


def _blacklisted(shell) -> bool:
    conf = shell.state.read_file("/etc/multipath.conf") or ""
    block = re.search(r"(?ms)^blacklist\s*\{(.*?)^\}", conf)
    return bool(block and re.search(r'wwid\s+"?(\.\*|\*|%s)' % WWID, block[1]))


def _map_text(shell) -> str:
    san = _san(shell)
    lines = [f"mpatha ({WWID}) dm-2 FIXITLAB,VIRTUAL-DISK", "size=50G features='1 queue_if_no_path' hwhandler='1 alua' wp=rw",
             "`-+- policy='service-time 0' prio=50 status=active"]
    for i, dev in enumerate(san["paths"]):
        mark = "`-" if i == len(san["paths"]) - 1 else "|-"
        lines.append(f"  {mark} {i + 2}:0:0:1 {dev} 8:{16 * (i + 1)}  active ready running")
    return "\n".join(lines)


def multipath(shell, argv):
    opts, pos = flags(argv[1:], (), ("-l", "-ll", "-f", "-F", "-r", "-v2", "-v3", "-a", "-w", "-t", "-h"), "multipath")
    if opts.get("-h"):
        return "multipath-tools v0.8.7\nUsage:\n  multipath [-v level] [-l|-ll|-f|-F|-r|-a|-w|-t] [device]"
    san = _san(shell)
    conf = shell.state.read_file("/etc/multipath.conf")
    if opts.get("-t"):
        return conf or "defaults {\n\tuser_friendly_names no\n\tfind_multipaths yes\n}"
    if conf is None:
        return CmdOut("multipath: /etc/multipath.conf does not exist, blacklisting all devices.\n"
                      "multipath: A default multipath.conf file can be created with: mpathconf --enable", 1)
    if opts.get("-F") or opts.get("-f"):
        if opts.get("-f") and pos != ["mpatha"]:
            raise Usage(f"multipath: {pos[0] if pos else '(none)'}: invalid map name")
        san["map"] = False
        shell.state.block_devices.pop("/dev/mapper/mpatha", None)
        return ""
    usable = len(san["paths"]) > (0 if san.get("single") else 1) and not _blacklisted(shell)
    if not usable:
        san["map"] = False
        shell.state.block_devices.pop("/dev/mapper/mpatha", None)
        return ""
    if opts.get("-l") or opts.get("-ll"):
        return _map_text(shell) if san["map"] else ""
    if not _service_up(shell, "multipathd"):
        return CmdOut("multipathd is not running; start it with `systemctl start multipathd` to create the maps", 1)
    created = not san["map"]
    san["map"] = True
    _disk(shell, "/dev/mapper/mpatha")
    shell.state.block_devices["/dev/mapper/mpatha"].dev_type = "mpath"
    return ("create: " + _map_text(shell)) if created else ""


def multipathd(shell, argv):
    args = argv[1:]
    if not args:
        return "multipathd is managed by systemd here: systemctl start multipathd"
    cmd = " ".join(args[1:] if args[0] == "-k" else args).removeprefix("-k").strip().strip("'\"")
    if not _service_up(shell, "multipathd"):
        return CmdOut("error receiving packet: Connection refused", 1)
    san = _san(shell)
    if cmd == "show paths":
        return "hcil    dev dev_t pri dm_st  chk_st  dev_st  next_check\n" + "\n".join(
            f"{i + 2}:0:0:1 {d}  8:{16 * (i + 1)}  50  active ready   running  XXX....... 3/10" for i, d in enumerate(san["paths"]))
    if cmd in ("show maps", "show multipaths"):
        return "name   sysfs uuid\n" + (f"mpatha dm-2  {WWID}" if san["map"] else "")
    if cmd in ("reconfigure", "reload"):
        return "ok"
    return CmdOut("fail: unknown command", 1)


def mpathconf(shell, argv):
    opts, _ = flags(argv[1:], ("--with_multipathd", "--find_multipaths", "--user_friendly_names"), ("--enable", "--disable"), "mpathconf")
    if not opts:
        return ("multipath is " + ("enabled" if shell.state.read_file("/etc/multipath.conf") else "not configured") +
                "\nmultipathd is " + ("running" if _service_up(shell, "multipathd") else "not running"))
    if opts.get("--disable"):
        shell.state.write_file("/etc/multipath.conf", "blacklist {\n\tdevnode \".*\"\n}\n")
        return ""
    if opts.get("--enable") and shell.state.read_file("/etc/multipath.conf") is None:
        shell.state.write_file("/etc/multipath.conf", "defaults {\n\tuser_friendly_names yes\n\tfind_multipaths yes\n}\n\nblacklist {\n}\n")
    if opts.get("--with_multipathd") == "y":
        svc = shell.state.services.get("multipathd")
        if svc:
            svc.active, svc.sub_state, svc.enabled = "active", "running", "enabled"
    return ""


# ── open-iscsi ───────────────────────────────────────────────────────────────

def iscsiadm(shell, argv):
    opts, _ = flags(argv[1:], ("-m", "--mode", "-t", "--type", "-p", "--portal", "-T", "--targetname", "-o", "--op", "-P", "--print"),
                    ("-l", "--login", "-u", "--logout", "--rescan", "-R"), "iscsiadm")
    mode = opts.get("-m") or opts.get("--mode")
    if mode not in ("discovery", "node", "session"):
        raise Usage("iscsiadm: you must specify a mode: -m discovery|node|session", 1)
    if "iscsid" in shell.state.services and not _service_up(shell, "iscsid"):
        raise Usage("iscsiadm: can not connect to iSCSI daemon (111)!\niscsiadm: Cannot perform discovery. Initiatorname required. (is iscsid running?)", 20)
    san = _san(shell)
    portal = opts.get("-p") or opts.get("--portal") or ""
    target = opts.get("-T") or opts.get("--targetname")
    host = portal.split(":")[0]
    if mode == "discovery":
        if (opts.get("-t") or opts.get("--type")) not in ("st", "sendtargets") or not portal:
            if not san["nodes"]:
                raise Usage("iscsiadm: No discovery records; use -t sendtargets -p <portal>", 21)
            return "\n".join(f"{p}:3260 via sendtargets" for p in san["nodes"])
        if host != PORTAL:
            raise Usage(f"iscsiadm: cannot make connection to {host}: No route to host\niscsiadm: connection login retries (reopen_max) 5 exceeded", 4)
        san["nodes"][host] = IQN
        return f"{host}:3260,1 {IQN}"
    if mode == "node":
        if not san["nodes"]:
            raise Usage("iscsiadm: No records found", 21)
        if target and target != IQN:
            raise Usage("iscsiadm: No records found", 21)
        host = host or next(iter(san["nodes"]))
        if opts.get("-l") or opts.get("--login"):
            if IQN in san["sessions"]:
                raise Usage("iscsiadm: default: 1 session requested, but 1 already present.", 15)
            san["sessions"].append(IQN)
            _disk(shell, "/dev/sde", "20G")
            return (f"Logging in to [iface: default, target: {IQN}, portal: {host},3260]\n"
                    f"Login to [iface: default, target: {IQN}, portal: {host},3260] successful.")
        if opts.get("-u") or opts.get("--logout"):
            if IQN not in san["sessions"]:
                raise Usage("iscsiadm: No matching sessions found", 21)
            san["sessions"].remove(IQN)
            shell.state.block_devices.pop("/dev/sde", None)
            return f"Logout of [sid: 1, target: {IQN}, portal: {host},3260] successful."
        return "\n".join(f"{p}:3260,1 {t}" for p, t in san["nodes"].items())
    if not san["sessions"]:
        raise Usage("iscsiadm: No active sessions.", 21)
    if opts.get("--rescan") or opts.get("-R"):
        return f"Rescanning session [sid: 1, target: {IQN}, portal: {PORTAL},3260]"
    line = f"tcp: [1] {PORTAL}:3260,1 {IQN} (non-flash)"
    if (opts.get("-P") or opts.get("--print")) == "3":
        line += "\n\t\t************************\n\t\tAttached SCSI devices:\n\t\t************************\n\t\tAttached scsi disk sde\t\tState: running"
    return line


# ── mdadm ────────────────────────────────────────────────────────────────────

def _raid(shell) -> dict:
    return store(shell, "raid", {})


def _write_mdstat(shell) -> None:
    arrays = _raid(shell)
    lines = ["Personalities : [raid0] [raid1] [raid6] [raid5] [raid4] [raid10]"]
    for name, a in arrays.items():
        members = " ".join(f"{d}[{i}]" + {"faulty": "(F)", "spare": "(S)"}.get(st, "") for i, (d, st) in enumerate(a["members"].items()))
        up = sum(st == "active" for st in a["members"].values())
        lines.append(f"{name} : active raid{a['level']} {members}")
        lines.append(f"      52395008 blocks super 1.2 [{a['devices']}/{up}] [{'U' * up}{'_' * (a['devices'] - up)}]")
    lines.append("unused devices: <none>")
    shell.state.write_file("/proc/mdstat", "\n".join(lines) + "\n")


def _dev(shell, path: str) -> str:
    if path not in shell.state.block_devices:
        raise Usage(f"mdadm: cannot open {path}: No such file or directory", 2)
    return path.rsplit("/", 1)[-1]


def _owner(arrays: dict, dev: str) -> str | None:
    return next((n for n, a in arrays.items() if dev in a["members"]), None)


def mdadm(shell, argv):
    args = argv[1:]
    if not args:
        return CmdOut("Usage: mdadm --help\n  for help", 2)
    modes = ("--create", "-C", "--assemble", "-A", "--manage", "--detail", "-D", "--examine", "-E", "--stop", "-S", "--zero-superblock",
             "--add", "-a", "--fail", "-f", "--set-faulty", "--remove", "-r", "--grow", "--monitor", "--version", "-V")
    values = ("--level", "-l", "--raid-devices", "-n", "--spare-devices", "-x")
    opts, pos = flags(args, values, modes + ("--scan", "-s", "--verbose", "-v", "--run", "-R", "--force"), "mdadm")
    arrays = _raid(shell)
    has = lambda *n: any(opts.get(x) for x in n)  # noqa: E731
    if has("--version", "-V"):
        return "mdadm - v4.2 - 2021-12-30"
    if has("--create", "-C"):
        if not pos:
            raise Usage("mdadm: no md device given", 2)
        name = pos[0].rsplit("/", 1)[-1]
        level = str(opts.get("--level") or opts.get("-l") or "").removeprefix("raid")
        try:
            count = int(opts.get("--raid-devices") or opts.get("-n") or 0)
        except ValueError:
            raise Usage("mdadm: invalid number of raid devices", 2) from None
        need = {"0": 2, "1": 2, "5": 3, "6": 4, "10": 4}
        if level not in need:
            raise Usage(f"mdadm: invalid raid level: {level or '(none)'}", 2)
        members = [_dev(shell, p) for p in pos[1:]]
        spares = int(opts.get("--spare-devices") or opts.get("-x") or 0)
        if count < need[level] or len(members) != count + spares:
            raise Usage(f"mdadm: You haven't given enough devices (real or missing) to create this array", 2)
        if name in arrays:
            raise Usage(f"mdadm: array /dev/{name} already exists", 2)
        for m in members:
            if _owner(arrays, m):
                raise Usage(f"mdadm: Cannot open /dev/{m}: Device or resource busy", 2)
        arrays[name] = {"level": int(level), "devices": count, "members": {m: ("active" if i < count else "spare") for i, m in enumerate(members)}}
        _disk(shell, f"/dev/{name}")
        _write_mdstat(shell)
        return f"mdadm: Defaulting to version 1.2 metadata\nmdadm: array /dev/{name} started."
    if has("--detail", "-D") and has("--scan", "-s") or (has("--examine", "-E") and has("--scan", "-s")):
        return "\n".join(f"ARRAY /dev/{n} metadata=1.2 name={shell.state.hostname}:{n[2:]}" for n in arrays)
    if has("--assemble", "-A"):
        return "mdadm: No arrays found in config file or automatically" if not arrays else "mdadm: /dev/md0 is already in use."
    if has("--zero-superblock"):
        dev = _dev(shell, pos[0]) if pos else ""
        if _owner(arrays, dev):
            raise Usage(f"mdadm: Couldn't open /dev/{dev} for write - not zeroing", 2)
        return ""
    if has("--stop", "-S"):
        names = list(arrays) if has("--scan", "-s") else [p.rsplit("/", 1)[-1] for p in pos]
        out = []
        for n in names:
            if n not in arrays:
                raise Usage(f"mdadm: error opening /dev/{n}: No such file or directory", 1)
            del arrays[n]
            shell.state.block_devices.pop(f"/dev/{n}", None)
            out.append(f"mdadm: stopped /dev/{n}")
        _write_mdstat(shell)
        return "\n".join(out)
    if not pos:
        raise Usage("mdadm: no md device given", 2)
    if has("--examine", "-E"):
        dev = _dev(shell, pos[0])
        owner = _owner(arrays, dev)
        if not owner:
            raise Usage(f"mdadm: No md superblock detected on /dev/{dev}.", 1)
        return f"/dev/{dev}:\n          Magic : a92b4efc\n        Version : 1.2\n     Raid Level : raid{arrays[owner]['level']}\n   Raid Devices : {arrays[owner]['devices']}"
    name = pos[0].rsplit("/", 1)[-1]
    a = arrays.get(name)
    if a is None:
        raise Usage(f"mdadm: cannot open /dev/{name}: No such file or directory", 1)
    if has("--detail", "-D"):
        up = sum(s == "active" for s in a["members"].values())
        rows = "\n".join(f"       {i}       8       {16 * (i + 1)}        {i}      {dict(active='active sync', faulty='faulty', spare='spare')[s]}   /dev/{d}"
                         for i, (d, s) in enumerate(a["members"].items()))
        return (f"/dev/{name}:\n        Version : 1.2\n     Raid Level : raid{a['level']}\n   Raid Devices : {a['devices']}\n"
                f"  Total Devices : {len(a['members'])}\n          State : {'clean' if up >= a['devices'] else 'clean, degraded'}\n"
                f" Active Devices : {up}\n Failed Devices : {sum(s == 'faulty' for s in a['members'].values())}\n\n"
                f"    Number   Major   Minor   RaidDevice State\n{rows}")
    out = []
    action = None
    for tok in args:
        if tok in ("--add", "-a", "--fail", "-f", "--set-faulty", "--remove", "-r"):
            action = tok
            continue
        if tok.startswith("-") or tok.rsplit("/", 1)[-1] == name or action is None:
            continue
        dev = _dev(shell, tok)
        if action in ("--add", "-a"):
            if _owner(arrays, dev):
                raise Usage(f"mdadm: Cannot open {tok}: Device or resource busy", 1)
            degraded = sum(s == "active" for s in a["members"].values()) < a["devices"]
            a["members"][dev] = "active" if degraded else "spare"
            out.append(f"mdadm: added {tok}")
        elif dev not in a["members"]:
            raise Usage(f"mdadm: hot {action.lstrip('-')} failed for {tok}: No such device or address", 1)
        elif action in ("--fail", "-f", "--set-faulty"):
            a["members"][dev] = "faulty"
            out.append(f"mdadm: set {tok} faulty in /dev/{name}")
            spare = next((d for d, s in a["members"].items() if s == "spare"), None)
            if spare:
                a["members"][spare] = "active"
        else:
            if a["members"][dev] == "active":
                raise Usage(f"mdadm: hot remove failed for {tok}: Device or resource busy", 1)
            del a["members"][dev]
            out.append(f"mdadm: hot removed {tok} from /dev/{name}")
    _write_mdstat(shell)
    return "\n".join(out)


# ── hardware ─────────────────────────────────────────────────────────────────

def smartctl(shell, argv):
    opts, pos = flags(argv[1:], ("-t", "--test", "-l", "--log", "-d", "--device"),
                      ("-H", "--health", "-a", "--all", "-x", "-i", "--info", "-A", "--attributes", "--scan", "-V", "--version"), "smartctl")
    disks = sorted(n for n, d in shell.state.block_devices.items() if d.dev_type == "disk" and re.match(r"/dev/(sd|nvme|vd)", n))
    if opts.get("-V") or opts.get("--version"):
        return "smartctl 7.2 2020-12-30 r5155 [x86_64-linux]"
    if opts.get("--scan"):
        return "\n".join(f"{d} -d scsi # {d}, SCSI device" for d in disks)
    head = "smartctl 7.2 2020-12-30 r5155 [x86_64-linux] (local build)\n\n"
    if not pos:
        raise Usage("ERROR: smartctl requires a device name as the final command-line argument.", 1)
    dev = pos[-1]
    if dev not in disks:
        raise Usage(head + f"Smartctl open device: {dev} failed: No such device", 2)
    failing = dev == disks[0] and bool(re.search(r"smart|lvm-migrate-disk|disk-predictive", _slug(shell)))
    tests = store(shell, "smart_tests", {})
    out = []
    if opts.get("-i") or opts.get("--info") or opts.get("-a") or opts.get("--all") or opts.get("-x"):
        out.append("=== START OF INFORMATION SECTION ===\nDevice Model:     FIXITLAB VIRTUAL DISK\n"
                   f"Serial Number:    FX{dev[-3:].upper()}0042\nUser Capacity:    {shell.state.block_devices[dev].size}\nSMART support is: Enabled")
    if opts.get("-H") or opts.get("--health") or opts.get("-a") or opts.get("--all") or opts.get("-x"):
        out.append("=== START OF READ SMART DATA SECTION ===\nSMART overall-health self-assessment test result: " +
                   ("FAILED!\nDrive failure expected in less than 24 hours. SAVE ALL DATA." if failing else "PASSED"))
    if opts.get("-A") or opts.get("--attributes") or opts.get("-a") or opts.get("--all") or opts.get("-x"):
        out.append("ID# ATTRIBUTE_NAME          VALUE WORST THRESH TYPE      RAW_VALUE\n"
                   f"  5 Reallocated_Sector_Ct   {'001 001 036    Pre-fail  2984' if failing else '100 100 036    Pre-fail  0'}\n"
                   "  9 Power_On_Hours          095   095   000    Old_age   21804\n"
                   f"197 Current_Pending_Sector  {'001 001 000    Old_age   312' if failing else '100 100 000    Old_age   0'}")
    test = opts.get("-t") or opts.get("--test")
    if test:
        if test not in ("short", "long", "conveyance", "offline"):
            raise Usage(f"=======> INVALID ARGUMENT TO -t: {test}", 1)
        tests[dev] = test
        out.append(f"Sending command: \"Execute SMART {test} self-test routine immediately in off-line mode\".\nTesting has begun.")
    log = opts.get("-l") or opts.get("--log")
    if log == "selftest":
        out.append("Num  Test_Description    Status                       Remaining\n" +
                   (f"# 1  {tests[dev].title() + ' offline':<19} {'Completed: read failure' if failing else 'Completed without error':<28} 00%" if dev in tests
                    else "No self-tests have been logged."))
    elif log == "error":
        out.append("ATA Error Count: " + ("7" if failing else "0") if failing else "No Errors Logged")
    elif log:
        raise Usage(f"=======> INVALID ARGUMENT TO -l: {log}", 1)
    if not out:
        return head.rstrip()
    return CmdOut(head + "\n\n".join(out), 8 if failing else 0)


def sensors(shell, argv):
    opts, _ = flags(argv[1:], (), ("-f", "--fahrenheit", "-A", "--no-adapter", "-u", "-v", "--version"), "sensors")
    if opts.get("-v") or opts.get("--version"):
        return "sensors version 3.6.0 with libsensors version 3.6.0"
    hot = "thermal" in _slug(shell)
    base = 91.0 if hot else 46.0
    temp = (lambda c: f"+{c * 9 / 5 + 32:.1f}°F") if opts.get("-f") or opts.get("--fahrenheit") else (lambda c: f"+{c:.1f}°C")
    adapter = "" if opts.get("-A") or opts.get("--no-adapter") else "Adapter: ISA adapter\n"
    cores = "".join(f"\nCore {i}:        {temp(base - 2 + i % 3):>8}  (high = {temp(84)}, crit = {temp(100)})" for i in range(4))
    return (f"coretemp-isa-0000\n{adapter}Package id 0:  {temp(base):>8}  (high = {temp(84)}, crit = {temp(100)}){cores}\n\n"
            f"nvme-pci-0100\n{'' if not adapter else 'Adapter: PCI adapter' + chr(10)}Composite:     {temp(52 if hot else 36):>8}")


def lldpctl(shell, argv):
    opts, pos = flags(argv[1:], ("-f",), ("-v",), "lldpctl")
    fmt = opts.get("-f", "plain")
    if fmt not in ("plain", "keyvalue", "json"):
        raise Usage(f"lldpctl: unknown format: {fmt}")
    ifaces = pos or ["eth0"]
    if any(i not in ("eth0", "eth1", "eno1") for i in ifaces):
        return "-------------------------------------------------------------------------------\nLLDP neighbors:\n-------------------------------------------------------------------------------"
    rows = [(i, "leaf-sw-01", f"Ethernet1/{n + 7}") for n, i in enumerate(ifaces)]
    if fmt == "json":
        return json.dumps({"lldp": {"interface": [{i: {"chassis": {s: {"id": {"type": "mac", "value": "52:54:00:aa:10:01"}}}, "port": {"id": {"type": "ifname", "value": p}}}} for i, s, p in rows]}}, indent=2)
    if fmt == "keyvalue":
        return "\n".join(f"lldp.{i}.chassis.name={s}\nlldp.{i}.port.ifname={p}" for i, s, p in rows)
    rule = "-" * 79
    return f"{rule}\nLLDP neighbors:\n{rule}\n" + "\n".join(
        f"Interface:    {i}, via: LLDP\n  Chassis:\n    ChassisID:    mac 52:54:00:aa:10:01\n    SysName:      {s}\n  Port:\n    PortID:       ifname {p}\n{rule}" for i, s, p in rows)


def fwupdmgr(shell, argv):
    opts, pos = flags(argv[1:], (), ("-y", "--assume-yes", "--force", "--version"), "fwupdmgr")
    fw = store(shell, "firmware", {"bios": "2.14.1", "history": False})
    if opts.get("--version"):
        return "client version:  1.8.16\ndaemon version:  1.8.16"
    sub = pos[0] if pos else ""
    newer = "2.19.0"
    if sub in ("get-devices", ""):
        return (f"{shell.state.hostname}\n├─System Firmware:\n│     Current version:    {fw['bios']}\n│     Vendor:             Dell Inc.\n"
                "│     Device Flags:       • Updatable\n└─UEFI dbx:\n      Current version:    371")
    if sub == "refresh":
        return "Updating lvfs\nSuccessfully downloaded new metadata: 1 local device supported"
    if sub == "get-updates":
        if fw["bios"] == newer:
            return CmdOut("Devices with no available firmware updates:\n • UEFI dbx\nNo updates available", 2)
        return f"{shell.state.hostname}\n└─System Firmware:\n      └─System Update:\n            New version:  {newer}\n            Urgency:      High"
    if sub == "update":
        if fw["bios"] == newer:
            return CmdOut("No updates available", 2)
        if not (opts.get("-y") or opts.get("--assume-yes")):
            raise Usage(f"Upgrade System Firmware from {fw['bios']} to {newer}? [y|N]: this terminal cannot answer the prompt; re-run with -y")
        fw["bios"], fw["history"] = newer, True
        return f"Updating System Firmware… [***************************************]\nSuccessfully installed firmware {newer}. A reboot is required to complete the update."
    if sub == "get-history":
        return f"System Firmware: {fw['bios']} (success)" if fw["history"] else CmdOut("No history", 2)
    raise Usage(f"Command not found: {sub}")


def nvidia_ctk(shell, argv):
    args = argv[1:]
    if args[:1] == ["--version"]:
        return "NVIDIA Container Toolkit CLI version 1.16.1"
    group, sub = (args + ["", ""])[:2]
    opts, _ = flags(args[2:], ("--runtime", "--config", "--output"), ("--set-as-default",), f"nvidia-ctk {group} {sub}")
    if (group, sub) == ("runtime", "configure"):
        runtime = opts.get("--runtime", "docker")
        if runtime == "docker":
            path = opts.get("--config", "/etc/docker/daemon.json")
            try:
                doc = json.loads(shell.state.read_file(path) or "{}")
            except ValueError:
                raise Usage(f"ERRO[0000] unable to load config for runtime docker: invalid character in {path}") from None
            doc.setdefault("runtimes", {})["nvidia"] = {"path": "nvidia-container-runtime", "args": []}
            if opts.get("--set-as-default"):
                doc["default-runtime"] = "nvidia"
            shell.state.write_file(path, json.dumps(doc, indent=4) + "\n")
        elif runtime in ("containerd", "crio"):
            path = opts.get("--config", "/etc/containerd/config.toml" if runtime == "containerd" else "/etc/crio/crio.conf.d/99-nvidia.toml")
            text = shell.state.read_file(path) or "version = 2\n"
            if "nvidia-container-runtime" not in text:
                text += ('\n[plugins."io.containerd.grpc.v1.cri".containerd.runtimes.nvidia]\n  runtime_type = "io.containerd.runc.v2"\n'
                         '  [plugins."io.containerd.grpc.v1.cri".containerd.runtimes.nvidia.options]\n    BinaryName = "/usr/bin/nvidia-container-runtime"\n')
            if opts.get("--set-as-default") and 'default_runtime_name = "nvidia"' not in text:
                text += '[plugins."io.containerd.grpc.v1.cri".containerd]\n  default_runtime_name = "nvidia"\n'
            shell.state.write_file(path, text)
        else:
            raise Usage(f"ERRO[0000] unrecognized runtime '{runtime}'")
        return (f"INFO[0000] Loading config from {path}\nINFO[0000] Wrote updated config to {path}\n"
                f"INFO[0000] It is recommended that {runtime} daemon be restarted.")
    if (group, sub) == ("cdi", "generate"):
        path = opts.get("--output")
        text = "cdiVersion: 0.5.0\nkind: nvidia.com/gpu\ndevices:\n- name: \"0\"\n- name: all\n"
        if not path:
            return text
        shell.state.write_file(path, text)
        return f"INFO[0000] Generated CDI spec with version 0.5.0"
    if (group, sub) == ("cdi", "list"):
        if not shell.state.read_file("/etc/cdi/nvidia.yaml"):
            return "INFO[0000] Found 0 CDI devices"
        return "INFO[0000] Found 2 CDI devices\nnvidia.com/gpu=0\nnvidia.com/gpu=all"
    raise Usage(f"No help topic for '{group} {sub}'".strip(), 3)


def pg_restore(shell, argv):
    if argv[1:2] in (["--version"], ["-V"]):
        return "pg_restore (PostgreSQL) 15.6"
    args = [("-d" + "=" + a[2:]) if a.startswith("-d") and len(a) > 2 and a[2] != "=" else a for a in argv[1:]]
    opts, pos = flags(args, ("-d", "--dbname", "-U", "--username", "-h", "--host", "-p", "--port", "-j", "--jobs", "-F", "--format", "-n", "-t"),
                      ("-l", "--list", "-C", "--create", "-c", "--clean", "--if-exists", "-v", "--verbose", "--no-owner", "-e"), "pg_restore")
    if not pos:
        raise Usage("pg_restore: error: one of -d/--dbname and -f/--file must be specified")
    text = shell.state.read_file(shell.state.resolve_path(pos[0]))
    if text is None:
        raise Usage(f'pg_restore: error: could not open input file "{pos[0]}": No such file or directory')
    if not text.startswith("PGDMP"):
        raise Usage("pg_restore: error: input file appears to be a text format dump. Please use psql."
                    if text.lstrip().startswith(("--", "SET ", "CREATE ")) else "pg_restore: error: input file does not appear to be a valid archive")
    tables = re.findall(r"TABLE (\S+)", text)
    if opts.get("-l") or opts.get("--list"):
        return ";\n; Archive created by pg_dump\n;\n" + "\n".join(f"{200 + i}; 1259 {16384 + i} TABLE public {t} postgres" for i, t in enumerate(tables))
    if not (opts.get("-d") or opts.get("--dbname")):
        raise Usage("pg_restore: error: one of -d/--dbname and -f/--file must be specified")
    if not _service_up(shell, "postgresql"):
        raise Usage('pg_restore: error: connection to server on socket "/var/run/postgresql/.s.PGSQL.5432" failed: No such file or directory')
    if opts.get("-v") or opts.get("--verbose"):
        return "pg_restore: connecting to database for restore\n" + "\n".join(f'pg_restore: creating TABLE "public.{t}"' for t in tables)
    return ""


COMMANDS = {
    "multipath": multipath, "multipathd": multipathd, "mpathconf": mpathconf, "iscsiadm": iscsiadm, "mdadm": mdadm, "smartctl": smartctl,
    "sensors": sensors, "lldpctl": lldpctl, "fwupdmgr": fwupdmgr, "nvidia-ctk": nvidia_ctk, "pg_restore": pg_restore,
}

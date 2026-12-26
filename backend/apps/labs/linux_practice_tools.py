"""Small command models for subsystems the training shell did not have (attributes, capabilities, RAID, quotas, at, ...).

Each handler acts only in a session whose lab seeded `lx(state)["px"]` for it and returns None otherwise, so no other
lab changes behaviour.  State is JSON-safe and lives in the lab's state.
"""
from __future__ import annotations

from apps.labs.provisioner.simulation import linux_world, lw_fs
from apps.labs.linux_practice_core import put
from apps.labs.provisioner.simulation.lw_core import ap, exists, fail, lx, ok
from apps.labs.provisioner.simulation.simulation_modules import _bond_proc_text


def px(state) -> dict:
    return lx(state).setdefault("px", {})


def _on(state, key):
    return lx(state).get("px", {}).get(key)


def _root(state):
    return state.current_user == "root"


def _need_root(cmd):
    return fail(f"{cmd}: Permission denied (run as root)", 1)


def command(*names, key):
    """Register a handler under `names`, active when px[key] exists."""
    def deco(fn):
        for name in names:
            prev = linux_world.HANDLERS.get(name)

            def run(shell, args, _prev=prev, _name=name):
                data = _on(shell.state, key)
                if data is None:
                    return _prev(shell, args) if _prev else None
                res = fn(shell, args, data, _name)
                return res if res is not None else (_prev(shell, args) if _prev else None)
            linux_world.HANDLERS[name] = run
        return fn
    return deco


# ---------------------------------------------------------------- immutable attribute
def _immutable(state) -> list:
    return _on(state, "immutable") or []


@command("chattr", key="immutable")
def _chattr(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return fail("chattr: Operation not permitted while setting flags", 1)
    flags = [a for a in args if a and a[0] in "+-="]
    paths = [ap(st, a) for a in args if a and a[0] not in "+-="]
    if not flags or not paths:
        return fail("Usage: chattr [-+=aAcCdDeijPsStTuF] [-v version] files...", 1)
    for p in paths:
        if not exists(st, p):
            return fail(f"chattr: No such file or directory while trying to stat {p}", 1)
        for f in flags:
            if "i" in f:
                if f[0] == "-" and p in data:
                    data.remove(p)
                elif f[0] in "+=" and p not in data:
                    data.append(p)
    return ok("")


@command("lsattr", key="immutable")
def _lsattr(shell, args, data, name):
    st = shell.state
    paths = [ap(st, a) for a in args if not a.startswith("-")]
    return ok("\n".join(f"{'----i---------e-------' if p in data else '--------------e-------'} {p}" for p in paths))


def _guard_writes(cmd):
    prev = linux_world.HANDLERS.get(cmd)

    def run(shell, args, _prev=prev, _cmd=cmd):
        imm = _immutable(shell.state)
        if imm and not (_cmd == "sed" and not any(a.startswith("-i") for a in args)):
            ops = [ap(shell.state, a) for a in args if not a.startswith("-")]
            if _cmd == "cp":
                ops = ops[-1:]
            for p in ops:
                if p in imm:
                    return fail(f"{_cmd}: cannot modify '{p}': Operation not permitted", 1)
        return _prev(shell, args) if _prev else None
    linux_world.HANDLERS[cmd] = run


for _c in ("rm", "mv", "chmod", "chown", "truncate", "cp", "sed", "tee"):
    _guard_writes(_c)

_orig_gate = lw_fs.write_gate


def _write_gate(state, path):
    if _immutable(state) and ap(state, path) in _immutable(state):
        return f"bash: {path}: Operation not permitted"
    return _orig_gate(state, path)


lw_fs.write_gate = _write_gate


# ---------------------------------------------------------------- file capabilities
@command("setcap", key="caps")
def _setcap(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return fail("unable to set CAP_SETFCAP effective capability: Operation not permitted", 1)
    if len(args) == 2 and args[0] == "-r":
        data.pop(ap(st, args[1]), None)
        return ok("")
    if len(args) != 2 or not exists(st, ap(st, args[1])):
        return fail("usage: setcap [-q] [-v] (-r|<caps>) <filename>", 1)
    if not args[0].startswith("cap_") or not any(c in args[0] for c in "+="):
        return fail("Invalid argument", 1)
    data[ap(st, args[1])] = args[0]
    return ok("")


@command("getcap", key="caps")
def _getcap(shell, args, data, name):
    st = shell.state
    return ok("\n".join(f"{ap(st, a)} {data[ap(st, a)].replace('+', '=')}" for a in args if ap(st, a) in data))


# ---------------------------------------------------------------- kernel modules
@command("modprobe", key="modules")
def _modprobe(shell, args, data, name):
    if not _root(shell.state):
        return fail("modprobe: ERROR: could not insert: Operation not permitted", 1)
    rm = "-r" in args
    mods = [a for a in args if not a.startswith("-")]
    if not mods or mods[0] not in data["known"]:
        return fail(f"modprobe: FATAL: Module {mods[0] if mods else ''} not found in directory /lib/modules", 1)
    if rm:
        data["loaded"] = [m for m in data["loaded"] if m != mods[0]]
    elif mods[0] not in data["loaded"]:
        data["loaded"].append(mods[0])
    return ok("")


@command("lsmod", key="modules")
def _lsmod(shell, args, data, name):
    return ok("Module                  Size  Used by\nxfs                  2166784  1\n" + "\n".join(f"{m:<22}{16384:>6}  0" for m in data["loaded"]))


# ---------------------------------------------------------------- software RAID
def _mdstat(state, d):
    up = "".join("U" if m else "_" for m in ([True] * len(d["members"]) + [False] * (d["want"] - len(d["members"]))))
    devs = " ".join(f"{m.rsplit('/', 1)[1]}[{i}]" for i, m in enumerate(d["members"]))
    state.write_file("/proc/mdstat", f"Personalities : [raid1]\nmd0 : active raid1 {devs}\n      10476544 blocks super 1.2 [{d['want']}/{len(d['members'])}] [{up}]\n\nunused devices: <none>\n")


@command("mdadm", key="raid")
def _mdadm(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return fail("mdadm: must be super-user to perform this action", 1)
    joined = " ".join(args)
    if "--detail" in args and "--scan" in args:
        return ok("ARRAY /dev/md0 metadata=1.2 UUID=5c2f1a90:77aa10bd:11d2c3e4:9f8e7d6c")
    if "--detail" in args:
        rows = "\n".join(f"  {i}  active sync  {m}" for i, m in enumerate(data["members"]))
        state = "clean" if len(data["members"]) >= data["want"] else "clean, degraded"
        return ok(f"/dev/md0:\n        Raid Level : raid1\n      Raid Devices : {data['want']}\n    Active Devices : {len(data['members'])}\n             State : {state}\n{rows}")
    ops = [a for a in args if a in ("--add", "-a", "--remove", "-r", "--fail", "-f")]
    devs = [a for a in args if a.startswith("/dev/sd")]
    if ops and devs:
        known = data["spare"] + data["failed"] + data["members"]
        if devs[0] not in known:
            return fail(f"mdadm: cannot open {devs[0]}: No such device", 1)
        op, dev = ops[0], devs[0]
        if op in ("--fail", "-f"):
            if dev not in data["members"]:
                return fail(f"mdadm: set device faulty failed for {dev}: No such device", 1)
            data["members"].remove(dev)
            data["failed"].append(dev)
            _mdstat(st, data)
            return ok(f"mdadm: set {dev} faulty in /dev/md0")
        if op in ("--remove", "-r"):
            if dev not in data["failed"]:
                return fail(f"mdadm: hot remove failed for {dev}: Device or resource busy", 1)
            data.setdefault("removed", []).append(dev)
            return ok(f"mdadm: hot removed {dev} from /dev/md0")
        if dev in data["failed"]:
            return fail(f"mdadm: Cannot add disk {dev}: it has I/O errors", 1)
        if dev in data["spare"]:
            data["spare"].remove(dev)
            data["members"].append(dev)
            _mdstat(st, data)
        return ok(f"mdadm: added {dev}")
    return fail(f"mdadm: unsupported in this lab terminal: {joined}", 1)


# ---------------------------------------------------------------- disk quotas
@command("quotacheck", "quotaon", "quotaoff", "setquota", "repquota", "quota", "edquota", key="quota")
def _quota(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return _need_root(name)
    ops = [a for a in args if not a.startswith("-")]
    if name == "edquota":
        return fail("edquota: no editor here; use setquota -u USER soft hard isoft ihard /mount", 1)
    fstab = [ln.split() for ln in (st.read_file("/etc/fstab") or "").splitlines() if not ln.startswith("#")]
    opts = next((t[3] for t in fstab if len(t) > 3 and t[1] == data["mount"]), "")
    enabled = "usrquota" in opts or "uquota" in opts
    if name in ("quotacheck", "quotaon"):
        if not enabled:
            return fail(f"{name}: Mountpoint (or device) {data['mount']} not found or has no quota enabled (usrquota in /etc/fstab).", 1)
        if name == "quotaon":
            data["on"] = True
        return ok("")
    if name == "quotaoff":
        data["on"] = False
        return ok("")
    if name == "setquota":
        u = [a for a in args if a != "-u"]
        if len(u) != 6 or u[0] not in st.users or not all(x.isdigit() for x in u[1:5]):
            return fail("setquota: usage: setquota -u <user> <bsoft> <bhard> <isoft> <ihard> <mountpoint>", 1)
        if not data["on"]:
            return fail(f"setquota: Quota not enabled on {u[5]}", 1)
        data["limits"][u[0]] = [int(u[1]), int(u[2])]
        return ok("")
    if not data["on"]:
        return fail("repquota: Quota is not turned on", 1)
    return ok("*** Report for user quotas on " + data["mount"] + "\n" + "\n".join(f"{k:<12} soft={v[0]} hard={v[1]}" for k, v in data["limits"].items()))


# ---------------------------------------------------------------- at
@command("at", "atq", "atrm", key="atjobs")
def _at(shell, args, data, name):
    st = shell.state
    svc = st.services.get("atd")
    if name == "atq":
        return ok("\n".join(f"{j['id']}\t{j['when']} a {j['user']}" for j in data["jobs"]))
    if name == "atrm":
        data["jobs"] = [j for j in data["jobs"] if str(j["id"]) not in args]
        return ok("")
    if "-f" not in args or len(args) < 3:
        return fail("usage: at -f FILE TIME   (e.g. at -f /usr/local/bin/job.sh 02:00)", 1)
    path = args[args.index("-f") + 1]
    when = " ".join(a for i, a in enumerate(args) if a != "-f" and (i == 0 or args[i - 1] != "-f"))
    if not exists(st, ap(st, path)):
        return fail(f"Cannot open input file {path}: No such file or directory", 1)
    if not svc or svc.active != "active":
        return fail("Can't open /var/run/atd.pid to signal atd. No atd running?", 1)
    data["n"] += 1
    data["jobs"].append({"id": data["n"], "file": ap(st, path), "when": when, "user": st.current_user})
    return ok(f"warning: commands will be executed using /bin/sh\njob {data['n']} at {when}")


# ---------------------------------------------------------------- shared library cache
@command("ldconfig", key="ld")
def _ldconfig(shell, args, data, name):
    st = shell.state
    if "-p" in args:
        return ok("\n".join(f"\t{n} (libc6,x86-64) => {d}/{n}" for n, d in data["cache"].items()))
    if not _root(st):
        return fail("ldconfig: Can't create temporary cache file /etc/ld.so.cache~: Permission denied", 1)
    dirs = ["/usr/lib64"]
    for p in sorted(x for x in st.vfs if x.startswith("/etc/ld.so.conf.d/") and x.endswith(".conf")):
        dirs += [ln.strip() for ln in (st.read_file(p) or "").splitlines() if ln.strip().startswith("/")]
    data["cache"] = {}
    for d in dirs:
        for p in st.vfs:
            if p.startswith(d + "/") and ".so" in p:
                data["cache"][p.rsplit("/", 1)[1]] = d
    return ok("")


# ---------------------------------------------------------------- crypto policy / fapolicyd / needs-restarting
@command("update-crypto-policies", key="crypto")
def _crypto(shell, args, data, name):
    st = shell.state
    if "--show" in args:
        return ok(data["policy"])
    if "--set" in args and len(args) > args.index("--set") + 1:
        if not _root(st):
            return _need_root(name)
        want = args[args.index("--set") + 1]
        if want.split(":")[0] not in ("DEFAULT", "LEGACY", "FUTURE", "FIPS"):
            return fail(f"Unknown policy `{want.split(':')[0]}`", 1)
        data["policy"] = want
        st.write_file("/etc/crypto-policies/config", want + "\n")
        return ok(f"Setting system policy to {want}\nNote: System-wide crypto policies are applied on application start-up.\nIt is recommended to restart the system for the change of policies\nto fully take place.")
    return fail("usage: update-crypto-policies --show | --set POLICY", 2)


@command("fapolicyd-cli", key="fapolicy")
def _fapolicy(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return _need_root(name)
    if "--list" in args:
        return ok("\n".join(data["trusted"]) or "(no entries in the trust file)")
    if "--update" in args:
        data["applied"] = list(data["trusted"])
        return ok("Fapolicyd was notified")
    if "--file" in args and len(args) >= 3:
        verb, path = args[args.index("--file") + 1], ap(st, args[-1])
        if not exists(st, path):
            return fail(f"Cannot open {path}", 1)
        if verb == "add" and path not in data["trusted"]:
            data["trusted"].append(path)
        elif verb == "delete":
            data["trusted"] = [p for p in data["trusted"] if p != path]
        return ok("")
    return fail("usage: fapolicyd-cli --file add|delete PATH | --update | --list", 1)


@command("needs-restarting", key="stale")
def _needs(shell, args, data, name):
    st = shell.state
    live = [u for u in data["units"] if st.services.get(u) and st.services[u].active == "active" and u not in data["restarted"]]
    if "-s" in args:
        return ok("\n".join(f"{u}.service" for u in live))
    return ok("\n".join(f"{1000 + i} : /usr/sbin/{u}" for i, u in enumerate(live)))


@command("systemctl", key="stale")
def _track_restart(shell, args, data, name):
    words = [a for a in args if not a.startswith("-")]
    if words and words[0] in ("restart", "try-restart", "reload-or-restart"):
        data["restarted"] += [w.removesuffix(".service") for w in words[1:]]
    return None


# ---------------------------------------------------------------- samba / nfs
@command("testparm", key="samba")
def _testparm(shell, args, data, name):
    return ok("Load smb config files from /etc/samba/smb.conf\nLoaded services file OK.\n\n" + (shell.state.read_file("/etc/samba/smb.conf") or ""))


@command("smbpasswd", key="samba")
def _smbpasswd(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return _need_root(name)
    ops = [a for a in args if not a.startswith("-")]
    if "-a" not in args or not ops or ops[0] not in st.users:
        return fail("usage: smbpasswd -a USER   (the Unix user must exist)", 1)
    if ops[0] not in data["users"]:
        data["users"].append(ops[0])
    return ok(f"Added user {ops[0]}.")


@command("exportfs", key="nfsd")
def _exportfs(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return _need_root(name)
    flat = "".join(a.lstrip("-") for a in args if a.startswith("-"))
    if "r" in flat or "a" in flat:
        data["exports"] = (st.read_file("/etc/exports") or "")
        return ok("")
    return ok("\n".join(ln.replace("(", "\t\t(", 1) for ln in data["exports"].splitlines() if ln.strip() and not ln.startswith("#")))


# ---------------------------------------------------------------- filesystem repair
@command("xfs_repair", "e2fsck", "fsck", "fsck.ext4", key="fsrepair")
def _repair(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return _need_root(name)
    devs = [a for a in args if a.startswith("/dev/")]
    if not devs or devs[0] != data["dev"]:
        return fail(f"{name}: {devs[0] if devs else '(no device)'}: No such file or directory", 1)
    if any(e.get("dev") == data["dev"] for e in lw_fs.fs_table(st).values()):
        return fail(f"{name}: {devs[0]} contains a mounted filesystem. Unmount it first.", 1)
    want = "xfs_repair" if data["fstype"] == "xfs" else ("e2fsck", "fsck", "fsck.ext4")
    if name != want and name not in want:
        return fail(f"{name}: {devs[0]} holds an {data['fstype']} filesystem; use the matching repair tool", 1)
    if "-n" in args:
        return ok("Phase 1 - find and verify superblock...\nbad metadata found, would repair (no modify mode)")
    data["clean"] = True
    return ok("Phase 1 - find and verify superblock...\nPhase 7 - verify and correct link counts...\ndone")


@command("mount", key="fsrepair")
def _mount_guard(shell, args, data, name):
    st = shell.state
    ops = [a for a in args if not a.startswith("-")]
    if not data["clean"] and (data["dev"] in ops or data["mount"] in ops or "-a" in args):
        return fail(f"mount: {data['mount']}: wrong fs type, bad option, bad superblock on {data['dev']}: structure needs cleaning.", 32)
    return None


# ---------------------------------------------------------------- bootloader / initramfs
@command("grub2-setpassword", key="grubpw")
def _grubpw(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return _need_root(name)
    stdin = (getattr(shell, "_stdin", None) or "").split()
    if len(stdin) < 2 or stdin[0] != stdin[1]:
        return fail("usage here: printf 'PASSWORD\\nPASSWORD\\n' | grub2-setpassword", 1)
    # SIMULATED-CREDENTIAL: a made-up hash in the simulated file system.
    st.write_file("/boot/grub2/user.cfg", "GRUB2_PASSWORD=grub.pbkdf2.sha512.10000.7A3F9C\n")
    st.vfs["/boot/grub2/user.cfg"].update({"mode": "600", "owner": "root"})
    return ok("Enter password: \nConfirm password: ")


@command("dracut", key="initramfs")
def _dracut(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return _need_root(name)
    if "-f" not in args and "--force" not in args:
        return fail("dracut: Will not override existing initramfs without --force", 1)
    conf = " ".join(st.read_file(p) or "" for p in st.vfs if p.startswith("/etc/dracut.conf.d/") and p.endswith(".conf"))
    data["drivers"] = [d for d in data["needed"] if d in conf]
    data["built"] = True
    st.write_file(data["image"], "initramfs " + ",".join(data["drivers"]))
    return ok("dracut: initramfs image generated")


@command("grub2-install", key="mbr")
def _grubinstall(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return _need_root(name)
    ops = [a for a in args if not a.startswith("-")]
    if not ops or ops[0] != data["disk"]:
        return fail(f"grub2-install: error: cannot install to {ops[0] if ops else '(none)'}; the boot disk is {data['disk']} (not a partition)", 1)
    data["mbr_ok"] = True
    return ok("Installing for i386-pc platform.\nInstallation finished. No error reported.")


@command("grub2-mkconfig", key="mbr")
def _mkconfig(shell, args, data, name):
    st = shell.state
    if "-o" not in args:
        return ok("### BEGIN /etc/grub.d/10_linux ###")
    data["cfg_ok"] = True
    st.write_file(args[args.index("-o") + 1], "# generated by grub2-mkconfig\nmenuentry 'Red Hat Enterprise Linux' { linux /vmlinuz }\n")
    return ok("Generating grub configuration file ... done")


# ---------------------------------------------------------------- symbolic links
def _resolve(links, p):
    for _ in range(10):
        if p not in links:
            return p
        t = links[p]
        p = t if t.startswith("/") else p.rsplit("/", 1)[0] + "/" + t
    return None


@command("ln", key="links")
def _ln(shell, args, data, name):
    st = shell.state
    flags = "".join(a.lstrip("-") for a in args if a.startswith("-"))
    ops = [a for a in args if not a.startswith("-")]
    if "s" not in flags or len(ops) != 2:
        return fail("ln: this lab terminal models `ln -s[fn] TARGET LINK`", 1)
    link = ap(st, ops[1])
    if (link in data or exists(st, link)) and "f" not in flags:
        return fail(f"ln: failed to create symbolic link '{ops[1]}': File exists", 1)
    data[link] = ops[0]
    st.write_file(link, "")
    st.vfs[link]["mode"] = "777"
    return ok("")


@command("readlink", "realpath", key="links")
def _readlink(shell, args, data, name):
    st = shell.state
    ops = [ap(st, a) for a in args if not a.startswith("-")]
    if not ops:
        return fail(f"{name}: missing operand", 1)
    if name == "realpath" or "-f" in args or "-e" in args:
        r = _resolve(data, ops[0])
        return ok(r) if r and exists(st, r) else fail("", 1)
    return ok(data[ops[0]]) if ops[0] in data else fail("", 1)


def _link_view(cmd):
    prev = linux_world.HANDLERS.get(cmd)

    def run(shell, args, _prev=prev, _cmd=cmd):
        links = _on(shell.state, "links")
        if links:
            st = shell.state
            ops = [a for a in args if not a.startswith("-")]
            hit = [a for a in ops if ap(st, a) in links]
            if _cmd == "cat" and hit:
                t = _resolve(links, ap(st, hit[0]))
                if not t or not exists(st, t):
                    return fail(f"cat: {hit[0]}: No such file or directory", 1)
                return ok((st.read_file(t) or "").rstrip("\n"))
            if _cmd == "ls" and hit and any("l" in a for a in args if a.startswith("-")):
                return ok("\n".join(f"lrwxrwxrwx. 1 root root {len(links[ap(st, a)])} Oct 26 14:02 {a} -> {links[ap(st, a)]}" for a in hit))
            if _cmd == "rm":
                for a in hit:
                    links.pop(ap(st, a), None)
        return _prev(shell, args) if _prev else None
    linux_world.HANDLERS[cmd] = run


for _c in ("cat", "ls", "rm"):
    _link_view(_c)


# ---------------------------------------------------------------- multipath
@command("mpathconf", "multipath", key="mpath")
def _mpath(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return _need_root(name)
    if name == "mpathconf":
        if "--enable" in args:
            st.write_file("/etc/multipath.conf", "defaults {\n    user_friendly_names yes\n    find_multipaths yes\n}\n")
            return ok("")
        return ok("multipath is " + ("enabled" if st.read_file("/etc/multipath.conf") else "disabled"))
    svc = st.services.get("multipathd")
    if not st.read_file("/etc/multipath.conf") or not svc or svc.active != "active":
        return fail("multipath: multipathd is not running or /etc/multipath.conf is missing", 1)
    return ok("mpatha (360000000000000000e00000000010001) dm-3 NETAPP,LUN\nsize=50G features='1 queue_if_no_path'\n|- 2:0:0:1 sdb 8:16 active ready running\n`- 3:0:0:1 sdc 8:32 active ready running")


# ---------------------------------------------------------------- support report
@command("sos", "sosreport", key="sos")
def _sos(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return fail("[plugin:sos] no valid plugins were enabled: must be run as root", 1)
    if name == "sos" and "report" not in args:
        return fail("usage: sos report [--batch] [--case-id ID]", 1)
    if "--batch" not in args:
        return fail("sos report: this terminal cannot answer the interactive prompt; add --batch", 1)
    case = ""
    for i, a in enumerate(args):
        if a.startswith("--case-id="):
            case = a.split("=", 1)[1]
        elif a == "--case-id" and i + 1 < len(args):
            case = args[i + 1]
    path = f"/var/tmp/sosreport-{st.hostname}-{case or 'nocase'}-2026.tar.xz"
    st.write_file(path, "sos archive")
    data["reports"].append({"case": case, "path": path})
    return ok(f"Your sos report has been generated and saved in:\n\t{path}")


# ---------------------------------------------------------------- usermod -u / -g and rsync --delete
@command("usermod", key="usermodids")
def _usermod_ids(shell, args, data, name):
    st = shell.state
    if len(args) != 3 or args[0] not in ("-u", "-g") or args[2] not in st.users:
        return None
    if not _root(st):
        return fail("usermod: Permission denied.", 1)
    user, val = st.users[args[2]], args[1]
    if args[0] == "-g":
        if val not in st.groups:
            return fail(f"usermod: group '{val}' does not exist", 6)
        user.gid = st.groups[val][0]
    else:
        if not val.isdigit():
            return fail(f"usermod: invalid user ID '{val}'", 3)
        new = int(val)
        if any(u.uid == new for u in st.users.values() if u is not user):
            return fail(f"usermod: UID '{new}' already exists", 4)
        for members in st.groups.values():
            members[1:] = [new if m == user.uid else m for m in members[1:]]
        user.uid = new
    st.sync_passwd_files()
    return ok("")


@command("rsync", key="rsyncdel")
def _rsync_delete(shell, args, data, name):
    """Remove the extra files first, then let the normal copy run."""
    st = shell.state
    ops = [a for a in args if not a.startswith("-")]
    if "--delete" not in args or len(ops) != 2 or any(a.startswith("-") and not a.startswith("--") and "n" in a for a in args) or "--dry-run" in args:
        return None
    src, dst = ap(st, ops[0]).rstrip("/"), ap(st, ops[1]).rstrip("/")
    if not exists(st, src) or not exists(st, dst):
        return None
    base = dst if ops[0].endswith("/") else dst + "/" + src.rsplit("/", 1)[-1]
    for p in sorted((p for p in st.vfs if p.startswith(base + "/")), key=len, reverse=True):
        if src + p[len(base):] not in st.vfs:
            st.vfs.pop(p, None)
            parent, leaf = p.rsplit("/", 1)
            entries = st.vfs.get(parent, {}).get("entries")
            if isinstance(entries, list) and leaf in entries:
                entries.remove(leaf)
    return None


# ---------------------------------------------------------------- dnf after a killed transaction
@command("dnf", "yum", key="dnfint")
def _dnf_interrupted(shell, args, data, name):
    st = shell.state
    if not _root(st):
        return None
    words = [a for a in args if not a.startswith("-")]
    if data["lock"] in st.vfs:
        return fail("Waiting for process with pid 41822 to finish.\nError: the metadata cache is locked by another process", 1)
    if words[:1] == ["remove"] and "--duplicates" in args:
        removed, data["dupes"] = data["dupes"], []
        return ok("\n".join(f"  Removing duplicate: {p}" for p in removed) + "\nComplete!")
    if data["dupes"] and words[:1] in (["install"], ["update"], ["upgrade"]):
        return fail(f"Error: Transaction test failed: {data['dupes'][0]} is installed twice (see `dnf remove --duplicates`)", 1)
    return None


# ---------------------------------------------------------------- package database repair
@command("rpm", "dnf", "yum", key="rpmdb")
def _rpmdb(shell, args, data, name):
    if name == "rpm" and "--rebuilddb" in args:
        if not _root(shell.state):
            return _need_root(name)
        if any(p.startswith("/var/lib/rpm/__db") for p in shell.state.vfs):
            return fail("error: cannot open Packages database in /var/lib/rpm: stale lock files /var/lib/rpm/__db.* are present", 1)
        data["ok"] = True
        return ok("")
    if not data["ok"]:
        return fail("error: rpmdb: BDB0113 Thread died in Berkeley DB library\nerror: db5 error(-30973): DB_RUNRECOVERY: Fatal error, run database recovery\nerror: cannot open Packages database in /var/lib/rpm", 1)
    return None


# ---------------------------------------------------------------- bonding through nmcli
@command("nmcli", key="bond")
def _nmcli_bond(shell, args, data, name):
    """`nmcli con add type bond` / `con modify` write the bond profile; `con up` makes the bond service re-read it."""
    st = shell.state
    words = [a for a in args if not a.startswith("-")]
    if len(words) < 3 or words[0] not in ("c", "con", "conn", "connection"):
        return None
    sub, rest = words[1], words[2:]
    if sub == "add":
        props = dict(zip(rest[::2], rest[1::2]))
        if props.get("type") in ("bond-slave", "ethernet") and props.get("master") == "bond0" and props.get("ifname") in data["ports"]:
            if not _root(st):
                return _need_root("nmcli")
            _bond_port(st, data, props["ifname"])
            return ok(f"Connection 'bond-slave-{props['ifname']}' successfully added.")
        if props.get("type") != "bond":
            return None
        conn = props.get("con-name") or props.get("ifname") or "bond0"
    elif sub in ("mod", "modify", "up"):
        conn = rest[0]
        props = dict(zip(rest[1::2], rest[2::2]))
    else:
        return None
    if conn != "bond0":
        return None
    if not _root(st):
        return _need_root("nmcli")
    if sub == "up":
        res = linux_world.HANDLERS["systemctl"](shell, ["restart", "bondprofile"])
        return res if res is not None and res.exit_code else ok("Connection successfully activated")
    opts = dict(o.split("=", 1) for o in props.get("bond.options", "").split(",") if "=" in o)
    path = data["profile"]
    old = dict(ln.split("=", 1) for ln in (st.read_file(path) or "").splitlines() if "=" in ln)
    mode_ = props.get("mode") or opts.get("mode") or ("balance-rr" if sub == "add" else old.get("mode", "balance-rr"))
    miimon = props.get("miimon") or opts.get("miimon") or ("100" if sub == "add" else old.get("miimon", "0"))
    put(st, path, f"[connection]\nid=bond0\ntype=bond\n[bond]\nmode={mode_}\nmiimon={miimon}\n", "600")
    if sub != "add":
        return ok("")
    st.network_ifs.setdefault("bond0", {"up": True, "addrs": []})
    _bond_proc(st, data)
    return ok("Connection 'bond0' successfully added.")


def bond_ports(st, data) -> list:
    """The interfaces that have a profile enslaving them to bond0."""
    return [i for i in data["ports"] if "master=bond0" in (st.read_file(_port_file(data, i)) or "").splitlines()]


def _port_file(data, ifname):
    return f"{data['profile'].rsplit('/', 1)[0]}/bond-slave-{ifname}.nmconnection"


def _bond_port(st, data, ifname):
    put(st, _port_file(data, ifname), f"[connection]\nid=bond-slave-{ifname}\ntype=ethernet\ninterface-name={ifname}\nmaster=bond0\nslave-type=bond\n", "600")
    if st.read_file("/proc/net/bonding/bond0"):
        _bond_proc(st, data)


def _bond_proc(st, data):
    conf = dict(ln.split("=", 1) for ln in (st.read_file(data["profile"]) or "").splitlines() if "=" in ln)
    ports = tuple(bond_ports(st, data))
    miimon = conf.get("miimon", "0")
    st._mkdir("/proc/net/bonding")
    text = _bond_proc_text(mode=conf.get("mode", "balance-rr"), miimon=int(miimon) if miimon.isdigit() else 0,
                           slaves=ports or ("none",), active=ports[0] if ports else "None")
    if not ports:
        text = "\n".join(ln for ln in text.split("Slave Interface:")[0].splitlines() if "Primary Slave" not in ln).rstrip() + "\n"
    st._write_file("/proc/net/bonding/bond0", text)

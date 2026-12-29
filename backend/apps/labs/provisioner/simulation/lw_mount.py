"""mount / umount / findmnt / blkid for graded Linux labs, on the same filesystem table that `df` reads.

Block devices a lab can mount: LVM logical volumes (lw_pkg.lvm), and plain devices a lab declares with `add_blockdev`
(`lx(state)["blk"]`).  A mounted filesystem is a row of `lw_fs.fs_table` (so df, du accounting and `mount_of` agree);
mounting over a directory HIDES the files that were in it (they come back at umount, still using space on the parent
filesystem), and a device keeps its own files while unmounted.  A mount made by hand is `runtime`: it is gone after a
reboot unless /etc/fstab lists it (see lw_boot).
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Optional

from . import lw_boot, lw_fs, lw_pkg
from .lw_core import CmdOut, UsageErr, ap, fail, is_dir, lx, ok, parse_opts

BASELINE = ("/", "/boot", "/dev/shm")


def blk(state) -> dict:
    return lx(state).setdefault("blk", {})


def add_blockdev(state, name: str, fstype: str, size_kb: int, uuid: Optional[str] = None, label: str = "", files: Optional[dict] = None) -> None:
    """Declare a plain block device.  `files` = {absolute path inside the filesystem (as seen when mounted): content}."""
    uuid = uuid or hashlib.md5(name.encode()).hexdigest()
    uuid = f"{uuid[:8]}-{uuid[8:12]}-{uuid[12:16]}-{uuid[16:20]}-{uuid[20:32]}" if "-" not in uuid else uuid
    blk(state)[name] = {"fstype": fstype, "size_kb": size_kb, "uuid": uuid, "label": label, "files": dict(files or {})}


def _lv_dev(key: str) -> str:
    vg, lv = key.split("/", 1)
    return f"/dev/mapper/{vg.replace('-', '--')}-{lv.replace('-', '--')}"


def devices(state) -> dict:
    out = {}
    for k, lv in lw_pkg.lvm(state)["lvs"].items():
        d = _lv_dev(k)
        uid = lv.get("uuid") or hashlib.md5(k.encode()).hexdigest()
        uid = f"{uid[:8]}-{uid[8:12]}-{uid[12:16]}-{uid[16:20]}-{uid[20:32]}" if "-" not in uid else uid
        out[d] = {"fstype": "" if lv.get("wiped") else lv.get("fstype", "xfs"), "size_kb": lv["size"] // 1024, "uuid": uid,
                  "label": lv.get("label", ""), "lv": k}
    for d, v in blk(state).items():
        out[d] = dict(v)
    for n, fst, uid in (("/dev/mapper/rhel-root", "xfs", "a2c1d3e4-0000-4000-8000-0123456789ab"), ("/dev/sda1", "xfs", "3f6a2b9c-0c11-47aa-8d52-9a1be7a4c001"),
                        ("/dev/mapper/rhel-swap", "swap", "b3d2e1f0-1111-4222-8333-444455556666")):
        out.setdefault(n, {"fstype": fst, "size_kb": 1_048_576, "uuid": uid, "label": ""})
    for st_dev in getattr(state, "block_devices", {}).values():
        if getattr(st_dev, "present", True) and st_dev.name not in out:
            out[st_dev.name] = {"fstype": st_dev.fstype, "size_kb": state.lvm._size_to_kb(st_dev.size), "uuid": st_dev.uuid,  # noqa: SLF001
                                "label": ""}
    return out


def canonical(name: str) -> str:
    m = re.fullmatch(r"/dev/([^/]+)/([^/]+)", name)
    if m and m.group(1) not in ("mapper", "disk", "block"):
        return f"/dev/mapper/{m.group(1).replace('-', '--')}-{m.group(2).replace('-', '--')}"
    return name


def resolve(state, spec: str) -> Optional[str]:
    devs = devices(state)
    if spec.startswith(("UUID=", "LABEL=", "PARTUUID=")):
        kind, _, val = spec.partition("=")
        val = val.strip('"')
        for n, d in devs.items():
            if (kind == "UUID" and d.get("uuid") == val) or (kind == "LABEL" and d.get("label") == val):
                return n
        return None
    for pre, kind in (("/dev/disk/by-uuid/", "UUID"), ("/dev/disk/by-label/", "LABEL")):
        if spec.startswith(pre):
            return resolve(state, f"{kind}={spec[len(pre):]}")
    c = canonical(spec)
    return c if c in devs else None


def mounted(state) -> dict:
    return {mp: e for mp, e in lw_fs.fs_table(state).items()}


def source_of(state, mp: str) -> str:
    e = lw_fs.fs_table(state).get(mp, {})
    return e.get("dev", "-")


def _fstab_hint(state) -> str:
    cur = hashlib.md5((state.read_file("/etc/fstab") or "").encode()).hexdigest()
    seen = lx(state).setdefault("mnt", {}).get("fstab_loaded")
    if seen is None:
        lx(state)["mnt"]["fstab_loaded"] = cur
        return ""
    if seen != cur:
        return "mount: (hint) your fstab has been modified, but systemd still uses the old version;\n       use 'systemctl daemon-reload' to reload."
    return ""


def fstab_reloaded(state) -> None:
    lx(state).setdefault("mnt", {})["fstab_loaded"] = hashlib.md5((state.read_file("/etc/fstab") or "").encode()).hexdigest()


def _node_dirs(state, mp: str) -> list:
    return [k for k in state.vfs if k != mp and k.startswith(mp.rstrip("/") + "/")]


def do_mount(state, devname: str, mp: str, opts: list, runtime: bool = True) -> Optional[str]:
    """Attach `devname` at `mp`; returns an error string or None."""
    devs = devices(state)
    d = devs[devname]
    if not d.get("fstype"):
        return f"mount: {mp}: wrong fs type, bad option, bad superblock on {devname},\n       missing codepage or helper program, or other error."
    t = lw_fs.fs_table(state)
    mx = lx(state).setdefault("mnt", {})
    shadow = mx.setdefault("shadow", {})
    under = lw_fs.mount_of(state, mp)
    keys = _node_dirs(state, mp)
    shadow[mp] = {"under": under, "nodes": {k: state.vfs.pop(k) for k in keys}}
    bulk = lw_fs.bulk(state)
    shadow[mp]["bulk"] = {k: bulk.pop(k) for k in list(bulk) if k == mp or k.startswith(mp.rstrip("/") + "/")}
    base_used = 0
    files = (blk(state).get(devname) or {}).get("files", {}) or mx.get("devfs", {}).get(devname, {})
    t[mp] = {"dev": devname, "fstype": d["fstype"], "size_kb": d["size_kb"] or 1_048_576, "base_used_kb": base_used, "inodes": 1_000_000,
             "base_inodes": 3, "runtime": runtime, "opts": ",".join(opts) or "rw"}
    if "lv" in d:
        lw_pkg.lvm(state)["lvs"][d["lv"]]["mount"] = mp
    for path, content in files.items():
        full = mp.rstrip("/") + "/" + path.lstrip("/")
        parent = full.rsplit("/", 1)[0]
        if parent and parent not in state.vfs and parent != "":
            state._mkdir(parent) if hasattr(state, "_mkdir") else None
            state.vfs[parent].update({"mode": "755", "owner": "root", "group": "root"})
        state.write_file(full, content)
        state.vfs[full].update({"mode": "644", "owner": "root", "group": "root", "mtime_days": 1})
    if mp not in state.vfs:
        state._mkdir(mp)
        state.vfs[mp].update({"mode": "755", "owner": "root", "group": "root"})
    state.mounts[mp] = {"device": devname, "fstype": d["fstype"], "size_kb": d["size_kb"]}
    return None


def do_umount(state, mp: str) -> Optional[str]:
    t = lw_fs.fs_table(state)
    mx = lx(state).setdefault("mnt", {})
    e = t.get(mp)
    dev = e["dev"]
    # keep the device's own files for the next mount
    files = {}
    prefix = mp.rstrip("/") + "/"
    for k in [k for k in state.vfs if k.startswith(prefix)]:
        n = state.vfs.pop(k)
        if n.get("type") == "file":
            files[k[len(prefix):]] = n.get("content") or ""
    bulk = lw_fs.bulk(state)
    for k in [k for k in bulk if k == mp or k.startswith(prefix)]:
        bulk.pop(k)
    if dev in blk(state):
        blk(state)[dev]["files"] = files
    else:
        mx.setdefault("devfs", {})[dev] = files
    t.pop(mp, None)
    state.mounts.pop(mp, None)
    sh = mx.get("shadow", {}).pop(mp, None)
    if sh:
        state.vfs.update(sh["nodes"])
        bulk.update(sh.get("bulk", {}))
    lv = next((v for v in lw_pkg.lvm(state)["lvs"].values() if v.get("mount") == mp), None)
    if lv:
        lv["mount"] = ""
    return None


def shadow_usage(state, mp: str) -> tuple[int, int]:
    """(kb, inodes) hidden under mounts whose parent filesystem is `mp` (still consuming its space)."""
    kb = ino = 0
    for sh in lx(state).get("mnt", {}).get("shadow", {}).values():
        if sh["under"] != mp:
            continue
        for n in sh["nodes"].values():
            ino += int(n.get("inodes", 1))
            if n.get("type") == "file":
                kb += max(4, math.ceil(lw_fs.file_bytes(n) / 4096) * 4)
        for groups in sh.get("bulk", {}).values():
            for g in groups:
                ino += g["count"]
                kb += g["count"] * max(4, math.ceil(g["bytes"] / 4096) * 4)
    return kb, ino


def _opts_list(o) -> list:
    out = []
    for v in o.get("_all_o", []):
        out.extend(str(v).split(","))
    return out


def _fstab_row(state, key: str):
    for e in lw_boot.fstab_entries(state):
        if e["mp"] == key or e["dev"] == key:
            return e
    return None


def _try_mount_entry(state, e: dict) -> Optional[str]:
    mp = e["mp"]
    if mp in lw_fs.fs_table(state):
        return None
    dev = resolve(state, e["dev"])
    if dev is None:
        if e["dev"].startswith(("UUID=", "LABEL=")):
            return f"mount: {mp}: can't find {e['dev']}."
        return f"mount: {mp}: special device {e['dev']} does not exist."
    if not is_dir(state, mp):
        return f"mount: {mp}: mount point does not exist."
    devs = devices(state)
    if e["fstype"] not in ("auto", devs[dev]["fstype"]):
        return f"mount: {mp}: wrong fs type, bad option, bad superblock on {dev},\n       missing codepage or helper program, or other error."
    return do_mount(state, dev, mp, [o for o in e["opts"] if o not in ("defaults",)], runtime=False)


def cmd_mount(shell, args: list[str]):
    state = shell.state
    if not lw_fs.fs_table(state):
        return None
    hint = _fstab_hint(state)
    pre = (hint + "\n") if hint else ""
    try:
        o, ops = parse_opts("mount", args, "arvnfwxlt:o:T:O:", ["all", "read-only", "verbose", "bind", "rbind", "move", "types=", "options=",
                                                                "source=", "target=", "fake", "show-labels", "no-mtab", "rw"])
    except UsageErr as e:
        return fail(e.msg, 1)
    if o.get("bind") or o.get("rbind") or o.get("move"):
        return fail("mount: --bind / --move are not modelled by this lab terminal", 1)
    allopts = []
    for k, v in o.items():
        pass
    opts = []
    # collect every -o value (parse_opts keeps the last in o["o"], all values in _all as (flag, value) pairs)
    for item in o.get("_all", []):
        if isinstance(item, tuple) and item[0] in ("o", "options"):
            opts.extend(str(item[1]).split(","))
    if not opts and (o.get("o") or o.get("options")):
        opts = str(o.get("o") or o.get("options")).split(",")
    _ = allopts
    if state.current_user != "root" and (ops or o.get("a") or o.get("all")):
        return fail("mount: only root can do that", 1)
    if not ops and not (o.get("a") or o.get("all")):
        t = lw_fs.fs_table(state)
        lines = ["sysfs on /sys type sysfs (rw,nosuid,nodev,noexec,relatime,seclabel)", "proc on /proc type proc (rw,nosuid,nodev,noexec,relatime)"]
        for mp in sorted(t, key=lambda m: (m != "/", m)):
            e = t[mp]
            if e.get("dev") == "tmpfs":
                lines.append(f"tmpfs on {mp} type tmpfs (rw,nosuid,nodev,seclabel)")
            else:
                lines.append(f"{e['dev']} on {mp} type {e['fstype']} ({e.get('opts', 'rw')},relatime,seclabel)")
        lines.append("tmpfs on /run type tmpfs (rw,nosuid,nodev,seclabel,size=1631176k,mode=755)")
        txt = "\n".join(lines)
        if "t" in o and o["t"]:
            txt = "\n".join(ln for ln in lines if f"type {o['t']} " in ln)
        return ok(txt)
    if o.get("a") or o.get("all"):
        errs = []
        for e in lw_boot.fstab_entries(state):
            if e["fstype"] in lw_boot.PSEUDO and e["fstype"] != "auto" or "noauto" in e["opts"]:
                continue
            msg = _try_mount_entry(state, e)
            if msg:
                errs.append(msg)
        fstab_reloaded_needed = bool(pre)
        _ = fstab_reloaded_needed
        text = pre + "\n".join(errs)
        return CmdOut(text.strip("\n"), 32 if errs else 0)
    if "remount" in opts and ops:
        mp = ap(state, ops[-1])
        t = lw_fs.fs_table(state)
        if mp not in t:
            return fail(f"mount: {mp}: mount point not mounted or bad option.", 32)
        rest = [x for x in opts if x != "remount"]
        cur = [x for x in t[mp].get("opts", "rw").split(",") if x not in ("ro", "rw")]
        if not rest:  # plain `mount -o remount MP` re-reads the options from /etc/fstab
            row = _fstab_row(state, mp)
            rest = [x for x in (row["opts"] if row else []) if x != "defaults"]
            cur = [x for x in cur if x in ("seclabel",)]
        mode = "ro" if "ro" in rest else "rw"
        merged = [x for x in cur + rest if x not in ("ro", "rw")]
        for flag, neg in (("exec", "noexec"), ("suid", "nosuid"), ("dev", "nodev"), ("atime", "noatime")):
            if flag in merged:
                merged = [x for x in merged if x not in (flag, neg)]
        t[mp]["opts"] = ",".join([mode] + list(dict.fromkeys(merged)))
        return ok(pre.strip("\n"))
    if len(ops) == 1:
        e = _fstab_row(state, ops[0] if ops[0].startswith("/dev") or ops[0].startswith(("UUID", "LABEL")) else ap(state, ops[0]))
        if e is None:
            return fail(f"mount: {ops[0]}: can't find in /etc/fstab.", 1)
        msg = _try_mount_entry(state, e)
        if msg:
            return CmdOut((pre + msg).strip("\n"), 32)
        return ok(pre.strip("\n"))
    src, mp = ops[0], ap(state, ops[1])
    t = lw_fs.fs_table(state)
    dev = resolve(state, src)
    if dev is None:
        return CmdOut((pre + f"mount: {mp}: special device {src} does not exist.").strip("\n"), 32)
    if not is_dir(state, mp):
        return CmdOut((pre + f"mount: {mp}: mount point does not exist.").strip("\n"), 32)
    if mp in t:
        return CmdOut((pre + f"mount: {mp}: {t[mp]['dev']} already mounted on {mp}.").strip("\n"), 32)
    if o.get("t") and devices(state)[dev]["fstype"] and o["t"] not in ("auto", devices(state)[dev]["fstype"]):
        return CmdOut((pre + f"mount: {mp}: wrong fs type, bad option, bad superblock on {dev},\n       missing codepage or helper program, or other error.").strip("\n"), 32)
    msg = do_mount(state, dev, mp, [x for x in opts if x != "defaults"] or ["rw"])
    return CmdOut((pre + (msg or "")).strip("\n"), 32 if msg else 0)


def _busy(state, mp: str) -> bool:
    prefix = mp.rstrip("/") + "/"
    if (state.cwd + "/").startswith(prefix):
        return True
    return any((h.get("path", "") + "/").startswith(prefix) for h in lx(state).get("open", []))


def cmd_umount(shell, args: list[str]):
    state = shell.state
    if not lw_fs.fs_table(state):
        return None
    ops = [a for a in args if not a.startswith("-")]
    flags = "".join(a.lstrip("-") for a in args if a.startswith("-"))
    if not ops:
        return fail("umount: no target specified", 1) if False else fail("Usage:\n umount [-hV]\n umount -a [options]\n umount [options] <source> | <directory>", 1)
    if state.current_user != "root":
        return fail(f"umount: {ops[0]}: must be superuser to unmount.", 1)
    errs = []
    for tgt in ops:
        t = lw_fs.fs_table(state)
        mp = ap(state, tgt) if tgt.startswith("/") and not tgt.startswith("/dev/") else tgt
        if mp not in t:
            dev = resolve(state, tgt)
            mp = next((m for m, e in t.items() if e.get("dev") == dev), None) if dev else None
        if mp is None:
            errs.append(f"umount: {tgt}: not mounted.")
            continue
        if mp in BASELINE:
            errs.append(f"umount: {mp}: target is busy.")
            continue
        if _busy(state, mp) and "l" not in flags and "f" not in flags:
            errs.append(f"umount: {mp}: target is busy.")
            continue
        do_umount(state, mp)
    return CmdOut("\n".join(errs), 32 if errs else 0)


def cmd_findmnt(shell, args: list[str]):
    state = shell.state
    t = lw_fs.fs_table(state)
    if not t:
        return None
    if "--verify" in args or "-x" in args:
        probs = 0
        lines = []
        names = devices(state)
        for e in lw_boot.fstab_entries(state):
            if e["fstype"] in lw_boot.PSEUDO or e["fstype"] == "swap":
                continue
            if resolve(state, e["dev"]) is None and "nofail" not in e["opts"]:
                probs += 1
                lines.append(f"{e['mp']}\n   [E] unreachable on boot required source: {e['dev']}")
            elif resolve(state, e["dev"]) is None:
                lines.append(f"{e['mp']}\n   [W] unreachable source: {e['dev']}")
            elif not is_dir(state, e["mp"]):
                lines.append(f"{e['mp']}\n   [W] target does not exist")
        _ = names
        lines.append(f"\n0 parse errors, {probs} errors, 0 warnings" if probs else "\nSuccess, no errors or warnings detected")
        return CmdOut("\n".join(lines).strip("\n"), 1 if probs else 0)
    noheadings = "-n" in args
    cols = None
    pos = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-o", "--output") and i + 1 < len(args):
            cols = args[i + 1].split(",")
            i += 2
            continue
        if a.startswith("--output="):
            cols = a.split("=", 1)[1].split(",")
        elif not a.startswith("-"):
            pos.append(a)
        i += 1
    cols = [c.upper() for c in cols] if cols else ["TARGET", "SOURCE", "FSTYPE", "OPTIONS"]
    rows = []
    for mp in sorted(t, key=lambda m: (m != "/", m)):
        e = t[mp]
        rows.append({"TARGET": mp, "SOURCE": e["dev"], "FSTYPE": e["fstype"], "OPTIONS": f"{e.get('opts', 'rw')},relatime,seclabel",
                     "SIZE": f"{e['size_kb'] // 1024}M", "UUID": (devices(state).get(e["dev"]) or {}).get("uuid", "")})
    if pos:
        p = ap(state, pos[0]) if pos[0].startswith("/") and not pos[0].startswith("/dev/") else pos[0]
        sel = [r for r in rows if r["TARGET"] == p or r["SOURCE"] == p]
        if not sel and p.startswith("/") and not p.startswith("/dev/"):
            return CmdOut("", 1)
        if not sel:
            return CmdOut("", 1)
        rows = sel
    table = ([] if noheadings else [cols]) + [[r.get(c, "") for c in cols] for r in rows]
    w = [max(len(row[i]) for row in table) for i in range(len(cols))]
    return ok("\n".join(" ".join(c.ljust(w[i]) for i, c in enumerate(row)).rstrip() for row in table))


def cmd_blkid(shell, args: list[str]):
    state = shell.state
    devs = devices(state)
    if not devs or not (lw_pkg.lvm(state)["lvs"] or blk(state)):
        return None
    want = [canonical(a) for a in args if a.startswith("/dev/")]
    lines = []
    for n in sorted(devs):
        d = devs[n]
        if want and n not in want:
            continue
        if not d.get("fstype"):
            continue
        lab = f' LABEL="{d["label"]}"' if d.get("label") else ""
        lines.append(f'{n}:{lab} UUID="{d["uuid"]}" TYPE="{d["fstype"]}"')
    return CmdOut("\n".join(lines), 0 if lines else 2)


def cmd_mkfs(shell, args: list[str], fstype: str = ""):
    state = shell.state
    ops = [a for a in args if not a.startswith("-")]
    if not ops or ops[-1] not in blk(state):
        return None
    force = any(a in ("-f", "-F", "--force") for a in args)
    if not fstype:
        for i, a in enumerate(args):
            if a == "-t" and i + 1 < len(args):
                fstype = args[i + 1]
        fstype = fstype or "ext2"
    dev = ops[-1]
    d = blk(state)[dev]
    if state.current_user != "root":
        return fail(f"mkfs.{fstype}: cannot open {dev}: Permission denied", 1)
    if any(e.get("dev") == dev for e in lw_fs.fs_table(state).values()):
        return fail(f"mkfs.{fstype}: {dev} contains a mounted filesystem", 1) if fstype == "xfs" else fail(f"/dev/{dev.rsplit('/', 1)[-1]} is mounted; will not make a filesystem here!", 1)
    if d.get("fstype") and not force:
        return fail(f"mkfs.{fstype}: {dev} appears to contain an existing filesystem ({d['fstype']}).\nmkfs.{fstype}: Use the -f option to force overwrite.", 1)
    d["fstype"] = fstype
    d["files"] = {}
    d["uuid"] = hashlib.md5((dev + fstype + str(len(d["uuid"]))).encode()).hexdigest()
    d["uuid"] = f"{d['uuid'][:8]}-{d['uuid'][8:12]}-{d['uuid'][12:16]}-{d['uuid'][16:20]}-{d['uuid'][20:32]}"
    return ok(f"meta-data={dev} isize=512    agcount=4\nbuilding a new filesystem")


HANDLERS = {"mount": cmd_mount, "umount": cmd_umount, "findmnt": cmd_findmnt, "blkid": cmd_blkid}

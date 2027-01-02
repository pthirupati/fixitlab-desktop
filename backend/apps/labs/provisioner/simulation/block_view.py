"""One view of the guest's block devices for `lsblk` and `fdisk -l`.

A lab can declare a disk in three places: `state.block_devices` (boot disk, hot-added disks), the LVM model of the
Linux world (`lw_pkg.lvm`) and its plain devices (`lw_mount.blk`, what `mkfs` / `mount` act on). Every command that
lists disks has to read all three, otherwise a ticket names a device the learner cannot see.
"""
from __future__ import annotations

import re

from .lw_core import CmdOut

GIB = 1024 ** 3
MIB = 1024 ** 2

_PART = (re.compile(r"^(/dev/(?:sd|vd|xvd)[a-z]+)(\d+)$"), re.compile(r"^(/dev/nvme\d+n\d+)p(\d+)$"))
_DISK = re.compile(r"^/dev/(?:(?:sd|vd|xvd)[a-z]+|nvme\d+n\d+)$")


def _bytes(size: str) -> int:
    m = re.fullmatch(r"\s*<?([\d.]+)\s*([KMGT]?)i?B?\s*", str(size or ""), re.I)
    if not m:
        return 0
    return int(float(m.group(1)) * {"": 1, "K": 1024, "M": MIB, "G": GIB, "T": 1024 ** 4}[m.group(2).upper()])


def _human(b: int) -> str:
    if b >= GIB:
        return f"{b / GIB:.0f}G" if b % GIB == 0 else f"{b / GIB:.1f}G"
    return f"{b / MIB:.0f}M" if b else "0B"


def size_gb(size: str) -> int:
    """Whole GiB (at least 1) of a size such as '50G' or '1.5G'."""
    return max(1, round(_bytes(size) / GIB))


def split_partition(name: str) -> tuple[str, int]:
    """('/dev/sdi', 1) for '/dev/sdi1'; (name, 0) for a whole disk."""
    for rx in _PART:
        m = rx.match(name)
        if m:
            return m.group(1), int(m.group(2))
    return name, 0


def _node(name, kind, size, parent="", fstype="", uuid="", label="", mp=""):
    return {"name": name, "type": kind, "size": size, "parent": parent, "fstype": fstype, "uuid": uuid,
            "label": label, "mp": mp}


def nodes(state) -> dict:
    """{device path: node} for every block device the guest can currently see."""
    world = state.__dict__.get("lx") or {}
    lvm = world.get("lvm") or {}
    mounts = {e.get("dev"): mp for mp, e in (world.get("fs") or {}).items()}
    out: dict = {}

    lvm_disks = lvm.get("disks") or {}
    for dev, size in sorted(lvm_disks.items()):
        pv = (lvm.get("pvs") or {}).get(dev)
        out[dev] = _node(dev, "disk", _human(size), fstype="LVM2_member" if pv else "", mp=mounts.get(dev, ""))
        groups = {p["vg"] for k, p in (lvm.get("pvs") or {}).items()
                  if p.get("vg") and (k == dev or (k.startswith(dev) and k[len(dev):].isdigit()))}
        for vg in sorted(groups):
            for key, lv in sorted((lvm.get("lvs") or {}).items()):
                if key.split("/")[0] != vg:
                    continue
                name = f"/dev/mapper/{key.replace('/', '-')}"
                out[name] = _node(name, "lvm", f"{lv['size'] / GIB:.0f}G", dev,
                                  "" if lv.get("wiped") else lv.get("fstype", "xfs"), lv.get("uuid", ""),
                                  lv.get("label", ""), lv.get("mount", ""))

    for dev in sorted(state.block_devices.values(), key=lambda d: d.name):
        if not dev.present or dev.name in out:
            continue
        # Once a lab models LVM, its disk list replaces the generic boot-disk layout.
        if lvm_disks and (dev.name.startswith(("/dev/sda", "/dev/mapper/")) or dev.parent.startswith("/dev/sda")):
            continue
        parent = dev.parent
        if dev.dev_type == "lvm" and parent not in state.block_devices:
            parent = "/dev/sda2"
        out[dev.name] = _node(dev.name, dev.dev_type, dev.size, parent, dev.fstype, dev.uuid,
                              mp=mounts.get(dev.name) or dev.mountpoint)

    for name, meta in sorted((world.get("blk") or {}).items()):
        if name in out:
            if meta.get("fstype"):  # mkfs on a hot-added disk is recorded here
                out[name].update(fstype=meta["fstype"], uuid=meta.get("uuid", ""))
            continue
        parent, number = split_partition(name)
        if not number and not _DISK.match(name):
            continue  # an LV path or other alias, listed by its own model
        out[name] = _node(name, "part" if number else "disk", _human(meta.get("size_kb", 0) * 1024),
                          parent if number else "", meta.get("fstype", ""), meta.get("uuid", ""),
                          meta.get("label", ""), mounts.get(name, ""))

    # A partition always has its whole disk.
    for node in list(out.values()):
        parent = node["parent"]
        if node["type"] == "part" and parent and parent not in out:
            total = sum(_bytes(n["size"]) for n in out.values() if n["parent"] == parent)
            out[parent] = _node(parent, "disk", _human(total))
    return out


def _walk(table: dict, name: str, prefix: str = "", indent: str = "") -> list:
    """Depth-first (name, tree prefix) rows for `name` and everything on it."""
    rows = [(name, prefix)]
    kids = sorted(n for n, v in table.items() if v["parent"] == name)
    for i, kid in enumerate(kids):
        last = i == len(kids) - 1
        rows.extend(_walk(table, kid, indent + ("└─" if last else "├─"), indent + ("  " if last else "│ ")))
    return rows


_FSVER = {"ext2": "1.0", "ext3": "1.0", "ext4": "1.0", "swap": "1", "vfat": "FAT32", "LVM2_member": "LVM2 001"}


def lsblk(state, args: list, usage=None) -> CmdOut:
    flags, columns, targets = set(), None, []
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            flags.add({"--fs": "f", "--nodeps": "d", "--noheadings": "n", "--list": "l", "--paths": "p"}.get(a, ""))
            if a == "--output" and i + 1 < len(args):
                columns = args[i + 1]
                i += 1
        elif a.startswith("-") and len(a) > 1:
            letters, has_o, attached = a[1:].partition("o")
            flags.update(letters)
            if has_o:
                if attached:
                    columns = attached
                elif i + 1 < len(args):
                    columns = args[i + 1]
                    i += 1
        else:
            targets.append(a)
        i += 1

    table = nodes(state)
    default = ["NAME", "MAJ:MIN", "RM", "SIZE", "RO", "TYPE", "MOUNTPOINTS"]
    if columns:
        names = [c.strip().upper() for c in columns.lstrip("+").split(",") if c.strip()]
        if columns.startswith("+"):
            names = [*default, *names]
    elif "f" in flags:
        names = ["NAME", "FSTYPE", "FSVER", "LABEL", "UUID", "FSAVAIL", "FSUSE%", "MOUNTPOINTS"]
    else:
        names = default

    if targets:
        missing = [t for t in targets if t not in table]
        if missing:
            return CmdOut(f"lsblk: {missing[0]}: not a block device", 32)
        roots = targets
    else:
        roots = sorted(n for n, v in table.items() if not v["parent"] or v["parent"] not in table)

    rows = [(n, "") for n in roots] if "d" in flags else [row for root in roots for row in _walk(table, root)]
    disks = sorted(n for n, v in table.items() if v["type"] == "disk")
    volumes = sorted(n for n, v in table.items() if v["type"] == "lvm")

    def majmin(name):
        node = table[name]
        if node["type"] == "lvm":
            return f"253:{volumes.index(name)}"
        base, number = split_partition(name)
        base = base if base in disks else node["parent"]
        index = disks.index(base) if base in disks else 0
        return f"8:{index * 16 + number}"

    def cell(name, column, prefix):
        node = table[name]
        if column == "NAME":
            shown = name if "p" in flags else name.rsplit("/", 1)[-1]
            return shown if "l" in flags else prefix + shown
        used = (usage or {}).get(node["mp"]) if node["fstype"] else None
        return {
            "FSVER": _FSVER.get(node["fstype"], ""),
            "FSAVAIL": _human(used[0] * 1024) if used else "", "FSUSE%": used[1] if used else "",
            "MAJ:MIN": majmin(name), "RM": "0", "RO": "0", "SIZE": node["size"], "TYPE": node["type"],
            "FSTYPE": node["fstype"], "UUID": node["uuid"] if node["fstype"] else "", "LABEL": node["label"],
            "MOUNTPOINT": node["mp"], "MOUNTPOINTS": node["mp"], "PATH": name,
        }.get(column, "")

    grid = [[cell(n, c, p) for c in names] for n, p in rows]
    if "n" not in flags:
        grid.insert(0, list(names))
    if not grid:
        return CmdOut("", 0)
    widths = [max(len(r[i]) for r in grid) for i in range(len(names))]
    lines = [" ".join(v.rjust(widths[i]) if names[i] in ("SIZE", "FSAVAIL", "FSUSE%") else v.ljust(widths[i]) for i, v in enumerate(r)).rstrip()
             for r in grid]
    return CmdOut("\n".join(lines), 0)


def plain_disks(state) -> list:
    """Disks that exist only as the Linux world's plain devices, each with its partitions: [(disk, [nodes])]."""
    blk = (state.__dict__.get("lx") or {}).get("blk") or {}
    table = nodes(state)
    parents = sorted({split_partition(n)[0] for n in blk if _DISK.match(split_partition(n)[0])})
    return [(table[p], [table[n] for n in sorted(table) if table[n]["parent"] == p])
            for p in parents if p in table and p not in state.block_devices]

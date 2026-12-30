"""QEMU/KVM host model for the graded `virt-*` labs: virsh, qemu-img, cloud-localds, Linux bridges and kvm modules.

The world is the Linux-lab host (lw_*.py) plus `lx(state)["kvm"]`.  Disk images and seed ISOs are ordinary files in the
virtual filesystem whose content is a short token naming a metadata record, so cp/mv/rm/chmod behave as on any file and
overwriting an image destroys it.  Whether a guest runs, boots, gets an address or applies cloud-init is derived from the
domain XML it was STARTED with and the state of the host at that moment; editing a definition changes nothing until the
guest is powered off and started again.  Every handler returns None outside a KVM lab, so other labs are unaffected.
"""
from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET
from typing import Optional

import yaml

from . import linux_world, lw_fs, lw_sec, lw_sys
from .lw_core import CmdOut, fail, lx, node, ok

lw_sec.FCONTEXT_TYPES.add("virt_image_t")

GIB = 1024 ** 3
IMG_MAGIC = "QEMU-IMAGE "
ISO_MAGIC = "ISO9660-SEED "


def kv(state) -> Optional[dict]:
    d = state.__dict__.get("lx")
    return d.get("kvm") if d and d.get("active") else None


def world(state) -> dict:
    return lx(state).setdefault("kvm", {
        "domains": {}, "nets": {}, "pools": {}, "images": {}, "seeds": {}, "seq": 0, "next_id": 1,
        "modules": ["kvm", "kvm_intel"], "links": {}, "conns": {}, "host_mem_mb": 32768, "host_cpus": 16,
    })


def _next(k: dict) -> int:
    k["seq"] += 1
    return k["seq"]


# --------------------------------------------------------------------------- images and seeds
def put_image(state, path: str, meta: dict, mode: str = "600") -> None:
    k = world(state)
    iid = str(_next(k))
    k["images"][iid] = meta
    existing = node(state, path)
    state.write_file(path, IMG_MAGIC + iid + "\n")
    n = node(state, path)
    if existing is None:
        n.update({"mode": mode, "owner": "root", "group": "root", "mtime_days": 0})
        n["selinux_type"] = lw_sec.policy_type(state, state.resolve_path(path))
    n["reported_bytes"] = max(196_616, int(meta.get("alloc", 0)))


def new_meta(fmt: str, size_gb: float, *, os: Optional[str] = None, backing: str = "", backing_fmt: str = "",
             cloudinit: bool = False, virtio: bool = True, alloc_gb: Optional[float] = None, data: str = "") -> dict:
    return {"fmt": fmt, "vsize": int(size_gb * GIB), "alloc": int((alloc_gb if alloc_gb is not None else (size_gb * 0.2 if os else 0)) * GIB),
            "os": os, "backing": backing, "backing_fmt": backing_fmt, "cloudinit": cloudinit, "virtio": virtio,
            "corrupt": "", "broken": "", "data": data, "ci_applied": None, "rootfs_gb": size_gb if os else 0}


def image_of(state, path: str) -> Optional[dict]:
    n = node(state, path)
    if not n or n.get("type") != "file":
        return None
    content = n.get("content") or ""
    if content.startswith(IMG_MAGIC):
        return world(state)["images"].get(content[len(IMG_MAGIC):].strip())
    return None


def backing_path(state, path: str, meta: dict) -> str:
    b = meta.get("backing") or ""
    if not b or b.startswith("/"):
        return b
    base = state.resolve_path(path).rsplit("/", 1)[0]
    return base + "/" + b


def chain(state, path: str) -> tuple:
    """([(path, meta)], missing backing path or '')."""
    out, seen = [], set()
    cur = state.resolve_path(path)
    while cur and cur not in seen:
        seen.add(cur)
        m = image_of(state, cur)
        if m is None:
            return out, cur
        out.append((cur, m))
        cur = backing_path(state, cur, m)
    return out, ""


def put_seed(state, path: str, user: str, meta: str) -> None:
    k = world(state)
    sid = str(_next(k))
    k["seeds"][sid] = {"user": user, "meta": meta}
    state.write_file(path, ISO_MAGIC + sid + "\n")
    node(state, path)["reported_bytes"] = 374_784


def seed_of(state, path: str) -> Optional[dict]:
    n = node(state, path)
    content = (n or {}).get("content") or ""
    if content.startswith(ISO_MAGIC):
        return world(state)["seeds"].get(content[len(ISO_MAGIC):].strip())
    return None


# --------------------------------------------------------------------------- domain / network XML
def domain_xml(name: str, *, mem_mb: int = 4096, vcpus: int = 2, disks: list = (), nics: list = (("network", "default"),),
               cdrom: str = "", mac: str = "") -> str:
    """disks: [(path, target, bus, driver_type)]; nics: [(type, source)]."""
    lines = ["<domain type='kvm'>", f"  <name>{name}</name>", f"  <memory unit='MiB'>{mem_mb}</memory>",
             f"  <currentMemory unit='MiB'>{mem_mb}</currentMemory>", f"  <vcpu>{vcpus}</vcpu>",
             "  <os>", "    <type arch='x86_64' machine='q35'>hvm</type>", "    <boot dev='hd'/>", "  </os>", "  <devices>",
             "    <emulator>/usr/libexec/qemu-kvm</emulator>"]
    for path, target, bus, fmt in disks:
        lines += ["    <disk type='file' device='disk'>", f"      <driver name='qemu' type='{fmt}'/>", f"      <source file='{path}'/>",
                  f"      <target dev='{target}' bus='{bus}'/>", "    </disk>"]
    if cdrom:
        lines += ["    <disk type='file' device='cdrom'>", "      <driver name='qemu' type='raw'/>", f"      <source file='{cdrom}'/>",
                  "      <target dev='sda' bus='sata'/>", "      <readonly/>", "    </disk>"]
    for i, (ntype, src) in enumerate(nics):
        attr = "network" if ntype == "network" else "bridge"
        m = mac or f"52:54:00:{sum(map(ord, name)) % 256:02x}:{len(name):02x}:{i + 1:02x}"
        lines += [f"    <interface type='{ntype}'>", f"      <mac address='{m}'/>", f"      <source {attr}='{src}'/>",
                  "      <model type='virtio'/>", "    </interface>"]
    lines += ["    <serial type='pty'/>", "    <console type='pty'/>", "  </devices>", "</domain>", ""]
    return "\n".join(lines)


class DefineError(Exception):
    pass


def _mem_mb(el) -> int:
    unit = (el.get("unit") or "KiB")
    try:
        v = int((el.text or "").strip())
    except ValueError as exc:
        raise DefineError(f"XML error: Invalid value for memory: '{el.text}'") from exc
    mult = {"b": 1 / (1024 * 1024), "bytes": 1 / (1024 * 1024), "KiB": 1 / 1024, "k": 1 / 1024, "MiB": 1, "M": 1, "GiB": 1024, "G": 1024}
    if unit not in mult:
        raise DefineError(f"XML error: unknown unit '{unit}'")
    return int(v * mult[unit])


def parse_domain(text: str) -> dict:
    try:
        root = ET.fromstring(text.strip())
    except ET.ParseError as exc:
        line, col = exc.position
        raise DefineError(f"XML error: (domain_definition):{line}: {str(exc).split(':')[0]} (column {col})") from exc
    if root.tag != "domain":
        raise DefineError(f"XML error: unexpected root element <{root.tag}>, expecting <domain>")
    name = (root.findtext("name") or "").strip()
    if not name:
        raise DefineError("XML error: missing name element")
    mem = root.find("memory")
    if mem is None:
        raise DefineError("XML error: missing memory element")
    if root.find("os/type") is None:
        raise DefineError("XML error: an os <type> must be specified")
    cur = root.find("currentMemory")
    disks, nics, targets = [], [], set()
    for d in root.findall("devices/disk"):
        tgt = d.find("target")
        if tgt is None or not tgt.get("dev"):
            raise DefineError("XML error: missing target device for disk")
        dev, bus = tgt.get("dev"), tgt.get("bus") or ("virtio" if tgt.get("dev", "").startswith("vd") else "sata")
        if dev in targets:
            raise DefineError(f"XML error: target {dev} duplicated for disk sources")
        targets.add(dev)
        if bus not in ("virtio", "sata", "scsi", "ide", "usb"):
            raise DefineError(f"unsupported configuration: unknown disk bus '{bus}'")
        if bus == "ide":
            raise DefineError("unsupported configuration: IDE controllers are unsupported for this QEMU binary or machine type")
        src = d.find("source")
        drv = d.find("driver")
        disks.append({"device": d.get("device") or "disk", "path": (src.get("file") if src is not None else "") or "",
                      "dev": dev, "bus": bus, "format": (drv.get("type") if drv is not None else "raw") or "raw",
                      "readonly": d.find("readonly") is not None})
    for i in root.findall("devices/interface"):
        src = i.find("source")
        ntype = i.get("type")
        if ntype not in ("network", "bridge") or src is None:
            raise DefineError("XML error: interface needs type network or bridge and a <source>")
        source = src.get("network") if ntype == "network" else src.get("bridge")
        if not source:
            raise DefineError(f"XML error: Missing source {ntype} attribute in interface")
        mac = i.find("mac")
        nics.append({"type": ntype, "source": source, "mac": mac.get("address") if mac is not None else "52:54:00:00:00:01"})
    try:
        vcpus = int((root.findtext("vcpu") or "1").strip())
    except ValueError as exc:
        raise DefineError("XML error: invalid maxvcpus") from exc
    mem_mb = _mem_mb(mem)
    return {"name": name, "type": root.get("type"), "mem_mb": mem_mb, "cur_mb": min(mem_mb, _mem_mb(cur)) if cur is not None else mem_mb,
            "vcpus": vcpus, "disks": disks, "nics": nics}


def _pretty(root) -> str:
    ET.indent(root, space="  ")
    return re.sub(r'([\w:.-]+)="([^"\'<>]*)"', r"\1='\2'", ET.tostring(root, encoding="unicode")).replace(" />", "/>") + "\n"


def define(state, text: str, *, autostart: Optional[bool] = None) -> str:
    k = world(state)
    info = parse_domain(text)
    name = info["name"]
    dom = k["domains"].get(name)
    if dom is None:
        dom = k["domains"][name] = {"xml": "", "state": "shut off", "id": None, "autostart": False, "live": "", "boot": None, "snapshots": {}}
    dom["xml"] = _pretty(ET.fromstring(text.strip()))
    if autostart is not None:
        dom["autostart"] = autostart
    state.write_file(f"/etc/libvirt/qemu/{name}.xml", dom["xml"])
    return name


# --------------------------------------------------------------------------- guest behaviour
def running(state, name: str) -> bool:
    d = world(state)["domains"].get(name)
    return bool(d and d["state"] == "running")


def _start_errors(state, info: dict) -> str:
    k = world(state)
    if info["type"] == "kvm" and not ({"kvm_intel", "kvm_amd"} & set(k["modules"])):
        return "error: invalid argument: could not find capabilities for domaintype=kvm"
    for d in info["disks"]:
        p = d["path"]
        if not p:
            if d["device"] == "cdrom":
                continue
            return f"error: unsupported configuration: disk '{d['dev']}' has no source file"
        if node(state, p) is None:
            return f"error: Cannot access storage file '{p}' (as uid:107, gid:107): No such file or directory"
        if not lw_fs.can_traverse(state, "qemu", state.resolve_path(p)):
            return f"error: Cannot access storage file '{p}' (as uid:107, gid:107): Permission denied"
        if d["device"] == "cdrom":
            continue
        m = image_of(state, p)
        actual = m["fmt"] if m else "raw"
        head = "error: internal error: process exited while connecting to monitor: qemu-kvm: "
        if d["format"] == "vmdk" and not d["readonly"]:
            return head + "Driver 'vmdk' can only be used for read-only devices"
        if d["format"] == "qcow2" and actual != "qcow2":
            return head + "Image is not in qcow2 format"
        if d["format"] == "qcow2" and m:
            links, missing = chain(state, p)
            if missing:
                return head + f"Could not open backing file: Could not open '{missing}': No such file or directory"
            for _bp, bm in links:
                if bm["corrupt"] == "errors":
                    return head + "qcow2: Image is corrupt; cannot be opened read/write"
    for n in info["nics"]:
        if n["type"] == "network":
            net = k["nets"].get(n["source"])
            if net is None:
                return f"error: Network not found: no network with matching name '{n['source']}'"
            if not net["active"]:
                return f"error: Requested operation is not valid: network '{n['source']}' is not active"
        elif not (k["links"].get(n["source"], {}).get("kind") == "bridge"):
            return f"error: Cannot get interface MTU on '{n['source']}': No such device"
    used = sum(parse_domain(d["live"])["cur_mb"] for d in k["domains"].values() if d["state"] in ("running", "paused"))
    if used + info["cur_mb"] > k["host_mem_mb"] - 2048:
        return ("error: internal error: process exited while connecting to monitor: qemu-kvm: cannot set up guest memory "
                "'pc.ram': Cannot allocate memory")
    return ""


def _cloud_init(state, info: dict, meta: dict) -> list:
    """Apply the NoCloud seed on the attached cdrom to the root image, the way cloud-init does on boot."""
    if not meta.get("cloudinit"):
        return []
    seed = None
    for d in info["disks"]:
        if d["device"] == "cdrom" and d["path"]:
            seed = seed_of(state, d["path"])
    if seed is None:
        return ["cloud-init[612]: DataSourceNone: no datasource found; used fallback datasource"]
    try:
        md = yaml.safe_load(seed["meta"]) or {}
    except yaml.YAMLError:
        return ["cloud-init[612]: WARNING: Failed loading yaml blob from meta-data"]
    iid = str(md.get("instance-id", "")) if isinstance(md, dict) else ""
    if not iid:
        return ["cloud-init[612]: DataSourceNoCloud: meta-data has no instance-id; seed ignored"]
    prev = meta.get("ci_applied")
    if prev and prev.get("instance_id") == iid:
        return [f"cloud-init[612]: instance {iid} already initialised; per-instance modules skipped"]
    first = (seed["user"].splitlines() or [""])[0].strip()
    result = {"instance_id": iid, "hostname": str(md.get("local-hostname", "")), "users": {}, "packages": [], "error": ""}
    log = []
    if first != "#cloud-config":
        result["error"] = "header"
        log.append("cloud-init[612]: __init__.py[WARNING]: Unhandled non-multipart (text/x-not-multipart) userdata: 'b'...''")
    else:
        try:
            ud = yaml.safe_load(seed["user"]) or {}
            if not isinstance(ud, dict):
                raise yaml.YAMLError("not a mapping")
        except yaml.YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
            result["error"] = "yaml"
            log.append(f"cloud-init[612]: cloud_config.py[WARNING]: Failed loading yaml blob. {getattr(exc, 'problem', exc)}{where}")
            ud = {}
        if ud.get("hostname"):
            result["hostname"] = str(ud["hostname"])
        for u in ud.get("users") or []:
            if isinstance(u, dict) and u.get("name"):
                sudo = u.get("sudo")
                result["users"][str(u["name"])] = {"keys": [str(x) for x in (u.get("ssh_authorized_keys") or [])],
                                                   "sudo": " ".join(sudo) if isinstance(sudo, list) else str(sudo or "")}
        result["packages"] = [str(p) for p in (ud.get("packages") or [])]
    meta["ci_applied"] = result
    if not result["error"]:
        log.append(f"cloud-init[612]: applied NoCloud data for instance {iid}: users {sorted(result['users']) or 'none'}")
    return log


def _boot(state, info: dict) -> dict:
    disks = [d for d in info["disks"] if d["device"] == "disk"]
    rec = {"ok": False, "log": ["SeaBIOS (version 1.16.3)", "Booting from Hard Disk..."], "root": "", "hostname": ""}
    root = None
    for d in disks:
        m = image_of(state, d["path"])
        if m is None:
            continue
        actual_ok = d["format"] == m["fmt"]
        links, _missing = chain(state, d["path"])
        if actual_ok and any(x[1]["os"] for x in links):
            root = (d, links)
        break
    if root is None:
        rec["log"] += ["Boot failed: not a bootable disk", "", "No bootable device."]
        return rec
    d, links = root
    top = links[0][1]
    if d["bus"] == "virtio" and not all(x[1]["virtio"] for x in links):
        rec["log"] += ["dracut-initqueue[402]: Warning: /dev/mapper/rhel-root does not exist",
                       "Entering emergency mode. The initramfs has no virtio_blk driver for this disk bus."]
        return rec
    broken = next((x[1]["broken"] for x in links if x[1]["broken"]), "")
    if broken:
        rec["log"] += [f"Kernel panic - not syncing: {broken}"]
        return rec
    top["cloudinit"] = top["cloudinit"] or any(x[1]["cloudinit"] for x in links)
    rec["log"] += _cloud_init(state, info, top)
    if top["cloudinit"]:
        top["rootfs_gb"] = top["vsize"] / GIB  # cloud-init growpart grows the root filesystem to the disk size
    applied = top.get("ci_applied") or {}
    rec.update({"ok": True, "root": d["path"], "hostname": applied.get("hostname") or info["name"]})
    size = top.get("rootfs_gb") or top["vsize"] / GIB
    rec["log"] += [f"XFS (vda1): Ending clean mount; root filesystem {size:.0f}G", "", f"{rec['hostname']} login:"]
    return rec


def start(state, name: str) -> str:
    """Start a defined domain; returns '' or the virsh error text."""
    k = world(state)
    dom = k["domains"].get(name)
    if dom is None:
        return f"error: failed to get domain '{name}'"
    if dom["state"] != "shut off":
        return "error: Requested operation is not valid: domain is already running"
    info = parse_domain(dom["xml"])
    err = _start_errors(state, info)
    if err:
        return err
    dom.update({"state": "running", "live": dom["xml"], "id": k["next_id"]})
    k["next_id"] += 1
    dom["boot"] = _boot(state, info)
    return ""


def stop(state, name: str) -> None:
    world(state)["domains"][name].update({"state": "shut off", "id": None, "live": "", "boot": None})


def booted(state, name: str) -> tuple:
    d = world(state)["domains"].get(name)
    if d is None:
        return False, f"domain {name} is not defined"
    if d["state"] != "running":
        return False, f"domain {name} is {d['state']}"
    if not d["boot"]["ok"]:
        why = [x for x in d["boot"]["log"] if x][-1]
        return False, f"{name} is running but its guest did not boot: {why}"
    return True, ""


def guest_ip(state, name: str) -> tuple:
    """(address, interface record) of the running guest's first NIC, from the live definition and the host right now."""
    d = world(state)["domains"].get(name)
    if not d or d["state"] != "running" or not d["boot"]["ok"]:
        return "", None
    k = world(state)
    info = parse_domain(d["live"])
    last = 10 + sum(map(ord, name)) % 200
    for n in info["nics"]:
        if n["type"] == "network":
            net = k["nets"].get(n["source"])
            if net and net["active"] and "<dhcp>" in net["xml"]:
                m = re.search(r"<ip address='(\d+\.\d+\.\d+)\.\d+'", net["xml"])
                return (f"{m.group(1)}.{last}" if m else ""), n
        else:
            br = k["links"].get(n["source"])
            if br and br["up"] and any(x.get("master") == n["source"] and x["up"] and x.get("lan") for x in k["links"].values()):
                return f"10.30.0.{last}", n
    return "", None


def definition(state, name: str) -> Optional[dict]:
    d = world(state)["domains"].get(name)
    return parse_domain(d["xml"]) if d else None


def live(state, name: str) -> Optional[dict]:
    d = world(state)["domains"].get(name)
    return parse_domain(d["live"]) if d and d["live"] else None


def in_use(state, path: str) -> str:
    """Name of a running domain that holds `path` open (directly or as a backing file)."""
    p = state.resolve_path(path)
    for name, d in world(state)["domains"].items():
        if d["state"] == "shut off":
            continue
        for disk in parse_domain(d["live"])["disks"]:
            if disk["path"] and p in [x[0] for x in chain(state, disk["path"])[0]] + [disk["path"]]:
                return name
    return ""


# --------------------------------------------------------------------------- virsh
def _opts(args: list, valued: tuple = ()) -> tuple:
    opts, ops, i = {}, [], 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            key, eq, val = a[2:].partition("=")
            if eq:
                opts[key] = val
            elif key in valued and i + 1 < len(args):
                opts[key] = args[i + 1]
                i += 1
            else:
                opts[key] = True
        elif a.startswith("-") and len(a) > 1 and not a[1:].isdigit():
            if a[1:] in valued and i + 1 < len(args):
                opts[a[1:]] = args[i + 1]
                i += 1
            else:
                opts[a[1:]] = True
        else:
            ops.append(a)
        i += 1
    return opts, ops


def _table(head: list, rows: list) -> CmdOut:
    widths = [max(len(str(r[i])) for r in [head] + rows) for i in range(len(head))]
    fmt = lambda r: " " + "   ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)).rstrip()  # noqa: E731
    return ok("\n".join([fmt(head), "-" * (sum(widths) + 3 * len(head))] + [fmt(r) for r in rows]))


def _size_bytes(text: str, default_unit: str = "K") -> Optional[int]:
    m = re.fullmatch(r"\+?(\d+(?:\.\d+)?)\s*([bBkKMGT]?)(?:i?B)?", text.strip())
    if not m:
        return None
    unit = (m.group(2) or default_unit).upper()
    return int(float(m.group(1)) * {"B": 1, "K": 1024, "M": 1024 ** 2, "G": GIB, "T": 1024 ** 4}[unit])


VIRSH_HELP = ("virsh commands modelled here: list start shutdown destroy reboot reset suspend resume autostart define undefine dumpxml "
              "dominfo domstate domblklist domblkinfo domiflist domifaddr console setmem setmaxmem setvcpus attach-disk detach-disk "
              "snapshot-create-as snapshot-list snapshot-revert snapshot-delete net-* pool-* vol-list vol-create-as nodeinfo")


def _xml_edit(dom: dict, fn) -> None:
    root = ET.fromstring(dom["xml"])
    fn(root)
    dom["xml"] = _pretty(root)


def cmd_virsh(shell, args: list) -> Optional[CmdOut]:
    state = shell.state
    k = kv(state)
    if k is None:
        return None
    while args and args[0] in ("-c", "--connect"):
        args = args[2:]
    if not args or args[0] in ("help", "--help"):
        return ok(VIRSH_HELP)
    svc = state.services.get("libvirtd")
    if svc is None or svc.active != "active":
        return fail("error: failed to connect to the hypervisor\nerror: Failed to connect socket to '/var/run/libvirt/libvirt-sock': "
                    "No such file or directory")
    if state.current_user != "root":
        return fail("error: authentication unavailable: no polkit agent available")
    sub = args[0]
    valued = ("source", "type", "mode", "subdriver", "targetbus", "target", "name", "snapshotname", "description", "format", "capacity")
    o, ops = _opts(args[1:], valued)
    if sub.startswith("net-"):
        return _virsh_net(state, k, sub, o, ops)
    if sub.startswith(("pool-", "vol-")):
        return _virsh_pool(state, k, sub, o, ops)
    if sub == "list":
        rows = [[d["id"] if d["id"] else "-", n, d["state"]] for n, d in sorted(k["domains"].items(), key=lambda x: (x[1]["id"] is None, x[0]))
                if o.get("all") or d["state"] != "shut off" or (o.get("inactive"))]
        return _table(["Id", "Name", "State"], rows)
    if sub == "nodeinfo":
        return ok(f"CPU model:           x86_64\nCPU(s):              {k['host_cpus']}\nMemory size:         {k['host_mem_mb'] * 1024} KiB")
    if sub == "version":
        return ok("Compiled against library: libvirt 10.0.0\nRunning hypervisor: QEMU 8.2.0")
    if sub == "edit":
        if len(args) < 2:
            return fail("error: command 'edit' requires <domain> option")
        from .editor_mode import virsh_edit
        out = virsh_edit(shell, args[1])
        return CmdOut(out, state.last_exit_code)
    if sub == "define":
        if not ops:
            return fail("error: command 'define' requires <file> option")
        text = state.read_file(ops[0])
        if text is None:
            return fail(f"error: Failed to open file '{ops[0]}': No such file or directory")
        try:
            name = define(state, text)
        except DefineError as exc:
            return fail(f"error: Failed to define domain from {ops[0]}\nerror: {exc}")
        return ok(f"Domain '{name}' defined from {ops[0]}\n")
    if not ops:
        return fail(f"error: command '{sub}' requires <domain> option")
    name = ops[0]
    dom = k["domains"].get(name)
    if dom is None:
        dom = next((d for d in k["domains"].values() if d["id"] is not None and str(d["id"]) == name), None)
        name = next((n for n, d in k["domains"].items() if d is dom), name)
    if dom is None:
        return fail(f"error: failed to get domain '{name}'")
    on = dom["state"] != "shut off"
    if sub == "start":
        err = start(state, name)
        return fail(f"error: Failed to start domain '{name}'\n{err}") if err else ok(f"Domain '{name}' started\n")
    if sub in ("destroy", "shutdown", "reboot", "reset", "suspend", "resume"):
        if not on:
            return fail(f"error: Failed to {sub} domain '{name}'\nerror: Requested operation is not valid: domain is not running")
        if sub == "destroy":
            stop(state, name)
            return ok(f"Domain '{name}' destroyed\n")
        if sub == "shutdown":
            if dom["boot"]["ok"]:
                stop(state, name)
            return ok(f"Domain '{name}' is being shutdown\n")
        if sub in ("reboot", "reset"):
            dom["boot"] = _boot(state, parse_domain(dom["live"]))
            return ok(f"Domain '{name}' is being rebooted\n" if sub == "reboot" else f"Domain '{name}' was reset\n")
        dom["state"] = "paused" if sub == "suspend" else "running"
        return ok(f"Domain '{name}' {'suspended' if sub == 'suspend' else 'resumed'}\n")
    if sub == "autostart":
        dom["autostart"] = not o.get("disable")
        return ok(f"Domain '{name}' {'unmarked' if o.get('disable') else 'marked'} as autostarted\n")
    if sub == "undefine":
        if on:
            return fail("error: Refusing to undefine while domain is running")
        k["domains"].pop(name)
        state.vfs.pop(f"/etc/libvirt/qemu/{name}.xml", None)
        return ok(f"Domain '{name}' has been undefined\n")
    if sub == "dumpxml":
        return ok((dom["live"] if on and not o.get("inactive") else dom["xml"]).rstrip("\n"))
    info = parse_domain(dom["live"] if on else dom["xml"])
    if sub == "dominfo":
        return ok(f"Id:             {dom['id'] or '-'}\nName:           {name}\nState:          {dom['state']}\nCPU(s):         {info['vcpus']}\n"
                  f"Max memory:     {info['mem_mb'] * 1024} KiB\nUsed memory:    {info['cur_mb'] * 1024} KiB\nPersistent:     yes\n"
                  f"Autostart:      {'enable' if dom['autostart'] else 'disable'}")
    if sub == "domstate":
        return ok(dom["state"])
    if sub == "domblklist":
        return _table(["Target", "Source"], [[d["dev"], d["path"] or "-"] for d in info["disks"]])
    if sub == "domblkinfo":
        dev = ops[1] if len(ops) > 1 else o.get("device", "")
        disk = next((d for d in info["disks"] if d["dev"] == dev), None)
        m = image_of(state, disk["path"]) if disk else None
        if m is None:
            return fail(f"error: invalid argument: invalid disk or path '{dev}'")
        return ok(f"Capacity:       {m['vsize']}\nAllocation:     {m['alloc']}\nPhysical:       {m['alloc']}")
    if sub == "domiflist":
        return _table(["Interface", "Type", "Source", "Model", "MAC"],
                      [[f"vnet{i}" if on else "-", n["type"], n["source"], "virtio", n["mac"]] for i, n in enumerate(info["nics"])])
    if sub == "domifaddr":
        if not on:
            return fail("error: Failed to query for interfaces addresses\nerror: Requested operation is not valid: domain is not running")
        ip, nic = guest_ip(state, name)
        rows = []
        if ip and (nic["type"] == "network" or o.get("source") == "arp"):
            rows = [["vnet0", nic["mac"], "ipv4", ip + "/24"]]
        return _table(["Name", "MAC address", "Protocol", "Address"], rows)
    if sub == "console":
        if not on:
            return fail("error: The domain is not running")
        return ok(f"Connected to domain '{name}'\nEscape character is ^] (Ctrl + ])\n\n" + "\n".join(dom["boot"]["log"]) +
                  "\n\n(console closed)")
    if sub in ("setmem", "setmaxmem", "setvcpus"):
        if len(ops) < 2:
            return fail(f"error: command '{sub}' requires a value")
        if sub == "setvcpus":
            if not ops[1].isdigit():
                return fail(f"error: invalid number '{ops[1]}'")
            value = int(ops[1])
        else:
            b = _size_bytes(ops[1], "K")
            if b is None:
                return fail(f"error: Scaled numeric value '{ops[1]}' for <size> option is malformed or out of range")
            value = b // (1024 * 1024)
        if not o.get("config"):
            return fail("error: this model changes the persistent definition only: add --config and power-cycle the guest")
        if sub == "setmem" and value > parse_domain(dom["xml"])["mem_mb"]:
            return fail("error: invalid argument: cannot set memory higher than max memory")

        def change(root):
            def put(tag, val, unit=True):
                el = root.find(tag)
                if el is None:
                    el = ET.SubElement(root, tag)
                el.text = str(val)
                if unit:
                    el.set("unit", "MiB")
            if sub == "setvcpus":
                put("vcpu", value, False)
            elif sub == "setmaxmem":
                put("memory", value)
                cur = root.find("currentMemory")
                if cur is not None and _mem_mb(cur) > value:
                    put("currentMemory", value)
            else:
                put("currentMemory", value)

        _xml_edit(dom, change)
        state.write_file(f"/etc/libvirt/qemu/{name}.xml", dom["xml"])
        return ok("")
    if sub in ("attach-disk", "detach-disk"):
        return _virsh_disk(state, dom, name, sub, o, ops, on)
    if sub.startswith("snapshot-"):
        return _virsh_snapshot(state, k, dom, name, sub, o, ops)
    return fail(f"error: unknown command: '{sub}'")


def _virsh_disk(state, dom, name, sub, o, ops, on) -> CmdOut:
    live_too = on and (o.get("live") or o.get("persistent"))
    config = o.get("config") or o.get("persistent") or not on
    if on and not (live_too or config):
        live_too = True
    if sub == "attach-disk":
        source = ops[1] if len(ops) > 1 else o.get("source")
        target = ops[2] if len(ops) > 2 else o.get("target")
        if not source or not target:
            return fail("error: command 'attach-disk' requires <source> and <target>")
        if node(state, source) is None:
            return fail(f"error: Failed to attach disk\nerror: Cannot access storage file '{source}': No such file or directory")
        fmt = o.get("subdriver", "raw")
        bus = o.get("targetbus") or ("virtio" if target.startswith("vd") else "sata")
        kind = o.get("type") if o.get("type") in ("disk", "cdrom") else "disk"
        if on and kind == "cdrom" and not (o.get("config") and not o.get("live")):
            return fail("error: Failed to attach disk\nerror: Operation not supported: a sata cdrom cannot be hotplugged; use --config")

        def add(root):
            devs = root.find("devices")
            if any(t.get("dev") == target for t in root.findall("devices/disk/target")):
                raise DefineError(f"operation failed: target {target} already exists")
            d = ET.SubElement(devs, "disk", {"type": "file", "device": kind})
            ET.SubElement(d, "driver", {"name": "qemu", "type": fmt})
            ET.SubElement(d, "source", {"file": state.resolve_path(source)})
            ET.SubElement(d, "target", {"dev": target, "bus": bus})
    else:
        target = ops[1] if len(ops) > 1 else o.get("target")
        if not target:
            return fail("error: command 'detach-disk' requires <target>")

        def add(root):
            devs = root.find("devices")
            hit = [d for d in devs.findall("disk") if d.find("target").get("dev") == target]
            if not hit:
                raise DefineError(f"No disk found whose source path or target is {target}")
            devs.remove(hit[0])
    try:
        for key, want in (("xml", config), ("live", live_too)):
            if not want:
                continue
            holder = {"xml": dom[key]}
            _xml_edit(holder, add)
            parse_domain(holder["xml"])
            dom[key] = holder["xml"]
    except DefineError as exc:
        return fail(f"error: Failed to {sub.split('-')[0]} disk\nerror: {exc}")
    state.write_file(f"/etc/libvirt/qemu/{name}.xml", dom["xml"])
    return ok(f"Disk {'attached' if sub == 'attach-disk' else 'detached'} successfully\n")


def _virsh_snapshot(state, k, dom, name, sub, o, ops) -> CmdOut:
    disks = [d for d in parse_domain(dom["xml"])["disks"] if d["device"] == "disk" and d["path"]]
    snaps = dom["snapshots"]
    want = ops[1] if len(ops) > 1 else o.get("snapshotname") or o.get("name")
    if sub == "snapshot-list":
        return _table(["Name", "Creation Time", "State"], [[n, s["when"], s["state"]] for n, s in sorted(snaps.items(), key=lambda x: x[1]["seq"])])
    if sub == "snapshot-create-as":
        if any((image_of(state, d["path"]) or {}).get("fmt") != "qcow2" for d in disks):
            return fail("error: unsupported configuration: internal snapshot for disk unsupported for storage type raw")
        want = want or f"snap{_next(k)}"
        if want in snaps:
            return fail(f"error: operation failed: domain snapshot {want} already exists")
        seq = _next(k)
        snaps[want] = {"seq": seq, "when": f"2026-12-25 09:{seq % 60:02d}:00 +0000", "state": "running" if dom["state"] == "running" else "shutoff",
                       "images": {d["path"]: copy.deepcopy(image_of(state, d["path"])) for d in disks}}
        return ok(f"Domain snapshot {want} created\n")
    if not want or want not in snaps:
        return fail(f"error: Domain snapshot not found: no domain snapshot with matching name '{want}'")
    if sub == "snapshot-delete":
        snaps.pop(want)
        return ok(f"Domain snapshot {want} deleted\n")
    if sub == "snapshot-revert":
        stop(state, name)
        for path, meta in snaps[want]["images"].items():
            put_image(state, path, copy.deepcopy(meta))
        if snaps[want]["state"] == "running" or o.get("running"):
            err = start(state, name)
            if err:
                return fail(f"error: {err}")
        return ok("")
    return fail(f"error: unknown command: '{sub}'")


def _virsh_net(state, k, sub, o, ops) -> CmdOut:
    nets = k["nets"]
    if sub == "net-list":
        return _table(["Name", "State", "Autostart", "Persistent"],
                      [[n, "active" if v["active"] else "inactive", "yes" if v["autostart"] else "no", "yes"]
                       for n, v in sorted(nets.items()) if o.get("all") or v["active"]])
    if sub == "net-define":
        text = state.read_file(ops[0]) if ops else None
        if text is None:
            return fail("error: Failed to open network XML file")
        try:
            root = ET.fromstring(text.strip())
        except ET.ParseError:
            return fail("error: XML error: (network_definition): not well-formed")
        nm = (root.findtext("name") or "").strip()
        if root.tag != "network" or not nm:
            return fail("error: XML error: network needs <network> with a <name>")
        cur = nets.get(nm, {"active": False, "autostart": False})
        nets[nm] = {"xml": _pretty(root), "active": cur["active"], "autostart": cur["autostart"]}
        return ok(f"Network {nm} defined from {ops[0]}\n")
    if not ops or ops[0] not in nets:
        return fail(f"error: failed to get network '{ops[0] if ops else ''}'\nerror: Network not found")
    nm, net = ops[0], nets[ops[0]]
    if sub == "net-start":
        if net["active"]:
            return fail(f"error: Failed to start network {nm}\nerror: Requested operation is not valid: network is already active")
        m = re.search(r"<forward mode='bridge'", net["xml"])
        br = re.search(r"<bridge name='([^']+)'", net["xml"])
        if m and br and k["links"].get(br.group(1), {}).get("kind") != "bridge":
            return fail(f"error: Failed to start network {nm}\nerror: Cannot get interface MTU on '{br.group(1)}': No such device")
        net["active"] = True
        return ok(f"Network {nm} started\n")
    if sub == "net-destroy":
        net["active"] = False
        return ok(f"Network {nm} destroyed\n")
    if sub == "net-autostart":
        net["autostart"] = not o.get("disable")
        return ok(f"Network {nm} {'unmarked' if o.get('disable') else 'marked'} as autostarted\n")
    if sub == "net-undefine":
        nets.pop(nm)
        return ok(f"Network {nm} has been undefined\n")
    if sub == "net-dumpxml":
        return ok(net["xml"].rstrip("\n"))
    if sub == "net-info":
        br = re.search(r"<bridge name='([^']+)'", net["xml"])
        return ok(f"Name:           {nm}\nActive:         {'yes' if net['active'] else 'no'}\nPersistent:     yes\n"
                  f"Autostart:      {'yes' if net['autostart'] else 'no'}\nBridge:         {br.group(1) if br else '-'}")
    if sub == "net-dhcp-leases":
        rows = []
        for dn in sorted(k["domains"]):
            ip, nic = guest_ip(state, dn)
            if ip and nic["type"] == "network" and nic["source"] == nm:
                rows.append([nic["mac"], "ipv4", ip + "/24", dn])
        return _table(["MAC address", "Protocol", "IP address", "Hostname"], rows)
    return fail(f"error: unknown command: '{sub}'")


def volumes(state, pool: dict) -> list:
    prefix = pool["path"].rstrip("/") + "/"
    return sorted(p for p, n in state.vfs.items() if p.startswith(prefix) and "/" not in p[len(prefix):] and n.get("type") == "file")


def _virsh_pool(state, k, sub, o, ops) -> CmdOut:
    pools = k["pools"]
    if sub == "pool-list":
        return _table(["Name", "State", "Autostart"], [[n, "active" if v["active"] else "inactive", "yes" if v["autostart"] else "no"]
                                                       for n, v in sorted(pools.items()) if o.get("all") or v["active"]])
    if sub == "pool-define-as":
        nm = ops[0] if ops else o.get("name")
        kind = ops[1] if len(ops) > 1 else o.get("type")
        target = o.get("target") or (ops[-1] if len(ops) > 2 else None)
        if not nm or kind != "dir" or not target:
            return fail("error: usage: pool-define-as <name> dir --target <directory>")
        if nm in pools:
            return fail(f"error: operation failed: pool '{nm}' already exists")
        if any(v["path"] == target.rstrip("/") for v in pools.values()):
            return fail(f"error: operation failed: Storage source conflict with pool at '{target}'")
        pools[nm] = {"path": target.rstrip("/"), "active": False, "autostart": False}
        return ok(f"Pool {nm} defined\n")
    nm = ops[0] if ops else o.get("pool")
    if nm not in pools:
        return fail(f"error: failed to get pool '{nm or ''}'\nerror: Storage pool not found")
    pool = pools[nm]
    if sub == "pool-build":
        cur = ""
        for part in [p for p in pool["path"].split("/") if p]:
            cur += "/" + part
            if cur not in state.vfs:
                state._mkdir(cur)
                state.vfs[cur].update({"mode": "711", "owner": "root", "group": "root", "selinux_type": lw_sec.policy_type(state, cur)})
        return ok(f"Pool {nm} built\n")
    if sub == "pool-start":
        if pool["active"]:
            return fail(f"error: Failed to start pool {nm}\nerror: Requested operation is not valid: storage pool '{nm}' is already active")
        n = state.vfs.get(pool["path"])
        if n is None and not volumes(state, pool):
            return fail(f"error: Failed to start pool {nm}\nerror: cannot open directory '{pool['path']}': No such file or directory")
        pool["active"] = True
        return ok(f"Pool {nm} started\n")
    if sub == "pool-destroy":
        pool["active"] = False
        return ok(f"Pool {nm} destroyed\n")
    if sub == "pool-autostart":
        pool["autostart"] = not o.get("disable")
        return ok(f"Pool {nm} {'unmarked' if o.get('disable') else 'marked'} as autostarted\n")
    if sub == "pool-undefine":
        if pool["active"]:
            return fail(f"error: Failed to undefine pool {nm}\nerror: Requested operation is not valid: storage pool is still active")
        pools.pop(nm)
        return ok(f"Pool {nm} has been undefined\n")
    if sub == "pool-dumpxml":
        return ok(f"<pool type='dir'>\n  <name>{nm}</name>\n  <target>\n    <path>{pool['path']}</path>\n  </target>\n</pool>")
    if not pool["active"]:
        return fail(f"error: Requested operation is not valid: storage pool '{nm}' is not active")
    if sub == "pool-refresh":
        return ok(f"Pool {nm} refreshed\n")
    if sub == "vol-list":
        return _table(["Name", "Path"], [[p.rsplit("/", 1)[1], p] for p in volumes(state, pool)])
    if sub == "vol-create-as":
        if len(ops) < 3:
            return fail("error: usage: vol-create-as <pool> <name> <capacity> [--format qcow2]")
        size = _size_bytes(ops[2], "B")
        if size is None:
            return fail(f"error: invalid capacity '{ops[2]}'")
        path = pool["path"] + "/" + ops[1]
        if node(state, path) is not None:
            return fail(f"error: storage volume '{ops[1]}' exists already")
        put_image(state, path, new_meta(o.get("format", "raw"), size / GIB))
        return ok(f"Vol {ops[1]} created\n")
    return fail(f"error: unknown command: '{sub}'")


# --------------------------------------------------------------------------- qemu-img and cloud-localds
def _locked(state, path: str, shared: bool = False) -> Optional[CmdOut]:
    holder = in_use(state, path)
    if not holder:
        return None
    word = 'shared "write"' if shared else '"write"'
    return fail(f"qemu-img: Could not open '{path}': Failed to get {word} lock\nIs another process using the image [{path}]?")


def _human(n: int) -> str:
    for unit, div in (("GiB", GIB), ("MiB", 1024 ** 2), ("KiB", 1024)):
        if n >= div:
            v = n / div
            return f"{v:.0f} {unit}" if v == int(v) else f"{v:.2f} {unit}"
    return f"{n} B"


def _info(state, path: str, meta: Optional[dict]) -> str:
    n = node(state, path)
    if meta is None:
        size = int(n.get("reported_bytes") or len(n.get("content") or ""))
        return f"image: {path}\nfile format: raw\nvirtual size: {_human(size)} ({size} bytes)\ndisk size: {_human(size)}"
    out = [f"image: {path}", f"file format: {meta['fmt']}", f"virtual size: {_human(meta['vsize'])} ({meta['vsize']} bytes)",
           f"disk size: {_human(max(196_616, meta['alloc']))}"]
    if meta["fmt"] == "qcow2":
        out.append("cluster_size: 65536")
    if meta.get("backing"):
        full = backing_path(state, path, meta)
        out.append(f"backing file: {meta['backing']}" + (f" (actual path: {full})" if full != meta["backing"] else ""))
        out.append(f"backing file format: {meta['backing_fmt'] or 'unspecified'}")
    return "\n".join(out)


def cmd_qemu_img(shell, args: list) -> Optional[CmdOut]:
    state = shell.state
    if kv(state) is None:
        return None
    if not args:
        return fail("qemu-img: Not enough arguments")
    sub = args[0]
    o, ops = _opts(args[1:], ("f", "F", "O", "b", "r", "c", "a", "d"))

    def missing(p):
        return fail(f"qemu-img: Could not open '{p}': Could not open '{p}': No such file or directory")

    def writable(p):
        if state.current_user != "root" and not lw_fs.can(state, state.current_user, state.resolve_path(p), "w"):
            return fail(f"qemu-img: Could not open '{p}': Permission denied")
        return None

    if sub == "info":
        if not ops:
            return fail("qemu-img: Expecting one image file name")
        p = ops[0]
        if node(state, p) is None:
            return missing(p)
        if not (o.get("U") or o.get("force-share")):
            err = _locked(state, p, shared=True)
            if err:
                return err
        if o.get("backing-chain"):
            links, gone = chain(state, p)
            text = "\n\n".join(_info(state, x, m) for x, m in links)
            if gone:
                return fail(text + f"\nqemu-img: Could not open '{gone}': Could not open '{gone}': No such file or directory")
            return ok(text)
        return ok(_info(state, p, image_of(state, p)))
    if sub == "create":
        if not ops:
            return fail("qemu-img: Expecting image file name")
        path, fmt, back, bfmt = ops[0], o.get("f", "raw"), o.get("b", ""), o.get("F", "")
        if fmt not in ("raw", "qcow2", "vmdk"):
            return fail(f"qemu-img: Unknown file format '{fmt}'")
        size = _size_bytes(ops[1], "B") if len(ops) > 1 else None
        if len(ops) > 1 and size is None:
            return fail(f"qemu-img: Invalid image size specified: '{ops[1]}'")
        if back:
            if fmt != "qcow2":
                return fail(f"qemu-img: {path}: Backing file is not supported for file format '{fmt}'")
            full = back if back.startswith("/") else state.resolve_path(path).rsplit("/", 1)[0] + "/" + back
            base = image_of(state, full)
            if base is None:
                return fail(f"qemu-img: {path}: Could not open '{full}': No such file or directory")
            if not bfmt:
                return fail(f"qemu-img: {path}: Backing file specified without backing format (-F)")
            if bfmt != base["fmt"]:
                return fail(f"qemu-img: {path}: Could not open backing file: Image is not in {bfmt} format")
            size = size or base["vsize"]
        if not size:
            return fail("qemu-img: Image creation needs a size parameter")
        if node(state, path) is not None and in_use(state, path):
            return _locked(state, path)
        put_image(state, path, new_meta(fmt, size / GIB, backing=back, backing_fmt=bfmt))
        extra = f" backing_file={back} backing_fmt={bfmt}" if back else ""
        return ok(f"Formatting '{path}', fmt={fmt} size={size}{extra}")
    if sub == "convert":
        if len(ops) != 2:
            return fail("qemu-img: Must specify input and output image")
        src, dst = ops
        if node(state, src) is None:
            return missing(src)
        err = _locked(state, src, shared=True)
        if err:
            return err
        m = image_of(state, src)
        actual = m["fmt"] if m else "raw"
        if o.get("f") and o["f"] != actual:
            return fail(f"qemu-img: Could not open '{src}': Image is not in {o['f']} format")
        if m is None:
            return fail(f"qemu-img: Could not open '{src}': not a disk image")
        out_fmt = o.get("O", "raw")
        if out_fmt not in ("raw", "qcow2", "vmdk"):
            return fail(f"qemu-img: Unknown file format '{out_fmt}'")
        links, gone = chain(state, src)
        if gone:
            return fail(f"qemu-img: Could not open '{src}': Could not open backing file '{gone}'")
        flat = copy.deepcopy(m)
        flat.update({"fmt": out_fmt, "backing": "", "backing_fmt": "",
                     "os": next((x[1]["os"] for x in links if x[1]["os"]), None),
                     "cloudinit": any(x[1]["cloudinit"] for x in links), "virtio": all(x[1]["virtio"] for x in links)})
        put_image(state, dst, flat)
        return ok("    (100.00/100%)" if o.get("p") else "")
    if sub in ("resize", "rebase", "check", "snapshot"):
        if not ops:
            return fail("qemu-img: Expecting one image file name")
        p = ops[0]
        if node(state, p) is None:
            return missing(p)
        m = image_of(state, p)
        if m is None:
            return fail(f"qemu-img: Could not open '{p}': not a disk image")
        mutating = sub in ("resize", "rebase") or (sub == "check" and o.get("r")) or (sub == "snapshot" and not o.get("l"))
        if mutating:
            err = writable(p) or _locked(state, p)
            if err:
                return err
        if sub == "resize":
            if len(ops) < 2:
                return fail("qemu-img: Expecting a new size")
            spec = ops[1]
            value = _size_bytes(spec, "B")
            if value is None:
                return fail(f"qemu-img: Invalid image size '{spec}'")
            new = m["vsize"] + value if spec.startswith("+") else value
            if new < m["vsize"] and not o.get("shrink"):
                return fail("qemu-img: Use the --shrink option to perform a shrink operation.\n"
                            "qemu-img: warning: Shrinking an image will delete all data beyond the shrunken image's end.")
            fresh = copy.deepcopy(m)
            fresh["vsize"] = new
            if new < m["vsize"]:
                fresh["broken"] = "VFS: Unable to mount root fs (filesystem truncated)"
            put_image(state, p, fresh)
            return ok("Image resized.")
        if sub == "rebase":
            back = o.get("b")
            if back is None:
                return fail("qemu-img: rebase requires -b")
            full = back if back.startswith("/") else state.resolve_path(p).rsplit("/", 1)[0] + "/" + back
            base = image_of(state, full)
            if base is None:
                return fail(f"qemu-img: Could not open new backing file: Could not open '{full}': No such file or directory")
            if not o.get("F"):
                return fail("qemu-img: Could not change the backing file: backing format (-F) is required")
            if o["F"] != base["fmt"]:
                return fail(f"qemu-img: Could not open new backing file: Image is not in {o['F']} format")
            old = image_of(state, backing_path(state, p, m))
            if old is None and not o.get("u"):
                return fail(f"qemu-img: Could not open old backing file '{backing_path(state, p, m)}': No such file or directory")
            if o.get("u") and base.get("data") != (old or {}).get("data", m.get("base_data", base.get("data"))):
                fresh = copy.deepcopy(m)
                fresh.update({"backing": back, "backing_fmt": o["F"], "broken": "EXT4-fs: group descriptors corrupted (wrong backing file)"})
            else:
                fresh = copy.deepcopy(m)
                fresh.update({"backing": back, "backing_fmt": o["F"]})
            put_image(state, p, fresh)
            return ok("")
        if sub == "check":
            if m["fmt"] != "qcow2":
                return fail("qemu-img: This image format does not support checks", 63)
            fix = o.get("r")
            if not m["corrupt"]:
                return ok("No errors were found on the image.")
            kind = m["corrupt"]
            report = ("Leaked cluster 1184 refcount=1 reference=0\n" if kind == "leaks"
                      else "ERROR cluster 5 refcount=0 reference=1\nERROR OFLAG_COPIED data cluster: l2_entry=8000000000050000 refcount=0\n")
            if fix == "all" or (fix == "leaks" and kind == "leaks"):
                fresh = copy.deepcopy(m)
                fresh["corrupt"] = ""
                put_image(state, p, fresh)
                return ok(report + "Repairing...\nThe following inconsistencies were found and repaired:\n\nNo errors were found on the image.")
            count = "1 leaked clusters were found on the image." if kind == "leaks" else "2 errors were found on the image."
            return fail(report + "\n" + count, 3 if kind == "leaks" else 2)
        if o.get("l"):
            return ok("Snapshot list:\n(none)")
        return fail("qemu-img: use virsh snapshot-* for snapshots of libvirt guests")
    return fail(f"qemu-img: Command not found: {sub}")


def cmd_cloud_localds(shell, args: list) -> Optional[CmdOut]:
    state = shell.state
    if kv(state) is None:
        return None
    o, ops = _opts(args, ("N", "network-config"))
    if len(ops) < 2:
        return fail("Usage: cloud-localds [ options ] output user-data [meta-data]")
    out, user_file = ops[0], ops[1]
    user = state.read_file(user_file)
    if user is None:
        return fail(f"cloud-localds: {user_file}: No such file or directory")
    if len(ops) > 2:
        meta = state.read_file(ops[2])
        if meta is None:
            return fail(f"cloud-localds: {ops[2]}: No such file or directory")
    else:
        meta = f"instance-id: iid-local{_next(world(state)):02d}\n"
    holder = in_use(state, out) if node(state, out) is not None else ""
    put_seed(state, out, user, meta)
    return ok("" if not holder else f"warning: {holder} is running with the previous copy of {out}; restart it to read the new one")


# --------------------------------------------------------------------------- kernel modules, bridges, NetworkManager
def cmd_lsmod(shell, args: list) -> Optional[CmdOut]:
    k = kv(shell.state)
    if k is None:
        return None
    sizes = {"kvm": 1146880, "kvm_intel": 385024, "kvm_amd": 180224}
    rows = [f"{m:<20}{sizes.get(m, 16384):>8}  {1 if m == 'kvm' and len(k['modules']) > 1 else 0}" for m in k["modules"]]
    return ok("\n".join(["Module                  Size  Used by"] + rows + ["xfs                  2203648  3"]))


def cmd_modprobe(shell, args: list) -> Optional[CmdOut]:
    state = shell.state
    k = kv(state)
    if k is None:
        return None
    ops = [a for a in args if not a.startswith("-")]
    if state.current_user != "root":
        return fail("modprobe: ERROR: could not insert module: Operation not permitted")
    if not ops:
        return fail("modprobe: missing module name")
    name = ops[0].replace("-", "_")
    if name not in ("kvm", "kvm_intel", "kvm_amd", "br_netfilter", "tun", "vhost_net"):
        return fail(f"modprobe: FATAL: Module {name} not found in directory /lib/modules/5.14.0-427.el9.x86_64")
    if name == "kvm_amd":
        return fail("modprobe: ERROR: could not insert 'kvm_amd': Operation not supported")
    if "-r" in args:
        if name in k["modules"]:
            k["modules"].remove(name)
        return ok("")
    for m in (["kvm"] if name == "kvm_intel" else []) + [name]:
        if m not in k["modules"]:
            k["modules"].append(m)
    return ok("")


def add_link(state, name: str, *, kind: str = "ethernet", up: bool = True, lan: bool = False, master: str = "") -> None:
    world(state)["links"][name] = {"kind": kind, "up": up, "lan": lan, "master": master}


def _link_lines(k: dict, only: str = "") -> str:
    out = []
    for i, (n, v) in enumerate(k["links"].items(), 2):
        if only and n != only:
            continue
        has_port = v["kind"] != "bridge" or any(x["master"] == n and x["up"] for x in k["links"].values())
        flags = "BROADCAST,MULTICAST" + (",UP,LOWER_UP" if v["up"] and has_port else (",UP" if v["up"] else ""))
        master = f" master {v['master']}" if v["master"] else ""
        st = "UP" if v["up"] and has_port else "DOWN"
        out.append(f"{i}: {n}: <{flags}> mtu 1500 qdisc noqueue{master} state {st} mode DEFAULT group default qlen 1000\n"
                   f"    link/ether 52:54:00:aa:00:{i:02x} brd ff:ff:ff:ff:ff:ff")
    return "\n".join(out)


def cmd_ip_link(shell, args: list) -> Optional[CmdOut]:
    state = shell.state
    k = kv(state)
    if k is None:
        return None
    rest = [a for a in args if a not in ("-d", "-details", "-4")]
    if not rest or rest[0] not in ("link", "l"):
        return None
    rest = rest[1:]
    if not rest or rest[0] in ("show", "list", "ls"):
        only = next((a for a in rest[1:] if a != "dev"), "")
        if only and only not in k["links"]:
            return fail(f'Device "{only}" does not exist.')
        return ok(_link_lines(k, only))
    if state.current_user != "root":
        return fail("RTNETLINK answers: Operation not permitted", 2)
    verb, words = rest[0], rest[1:]
    if verb == "add":
        words = [w for w in words if w not in ("name", "dev")]
        if len(words) < 3 or words[1] != "type" or words[2] != "bridge":
            return fail("Error: only `ip link add NAME type bridge` is modelled here.", 2)
        if words[0] in k["links"]:
            return fail("RTNETLINK answers: File exists", 2)
        add_link(state, words[0], kind="bridge", up=False)
        return ok("")
    words = [w for w in words if w != "dev"]
    if not words or words[0] not in k["links"]:
        return fail(f'Cannot find device "{words[0] if words else ""}"')
    dev = k["links"][words[0]]
    if verb in ("del", "delete"):
        k["links"].pop(words[0])
        for v in k["links"].values():
            if v["master"] == words[0]:
                v["master"] = ""
        return ok("")
    if verb == "set":
        i = 1
        while i < len(words):
            if words[i] in ("up", "down"):
                dev["up"] = words[i] == "up"
            elif words[i] == "master" and i + 1 < len(words):
                m = words[i + 1]
                if k["links"].get(m, {}).get("kind") != "bridge":
                    return fail("Error: argument \"" + m + "\" is wrong: Device does not exist")
                dev["master"] = m
                i += 1
            elif words[i] == "nomaster":
                dev["master"] = ""
            else:
                return fail(f'Error: either "dev" is duplicate, or "{words[i]}" is a garbage.')
            i += 1
        return ok("")
    return fail(f'Command "{verb}" is unknown, try "ip link help".', 2)


def cmd_bridge(shell, args: list) -> Optional[CmdOut]:
    k = kv(shell.state)
    if k is None:
        return None
    if args[:1] != ["link"]:
        return fail("bridge: only `bridge link` is modelled here")
    return ok("\n".join(f"{i}: {n}: <BROADCAST,MULTICAST{',UP' if v['up'] else ''}> mtu 1500 master {v['master']} state forwarding"
                        for i, (n, v) in enumerate(k["links"].items(), 2) if v["master"]))


def activate_connection(state, name: str) -> None:
    k = world(state)
    c = k["conns"][name]
    ifname = c["ifname"]
    if c["type"] == "bridge":
        k["links"].setdefault(ifname, {"kind": "bridge", "up": True, "lan": False, "master": ""})["up"] = True
    elif ifname in k["links"]:
        k["links"][ifname].update({"up": True, "master": c.get("master", "")})


def _persist_conn(state, name: str, c: dict) -> None:
    body = f"[connection]\nid={name}\ntype={c['type']}\ninterface-name={c['ifname']}\n" + (
        f"master={c['master']}\nslave-type=bridge\n" if c.get("master") else "")
    path = f"/etc/NetworkManager/system-connections/{name}.nmconnection"
    state.write_file(path, body)
    node(state, path).update({"mode": "600", "owner": "root", "group": "root"})


def cmd_nmcli(shell, args: list) -> Optional[CmdOut]:
    state = shell.state
    k = kv(state)
    if k is None:
        return None
    words = [a for a in args if a not in ("-t", "-f", "-p")]
    if not words or words[0] not in ("c", "con", "connection"):
        return None
    verb, rest = (words[1] if len(words) > 1 else "show"), words[2:]
    if verb in ("show", "s"):
        rows = [[n, c["type"], c["ifname"]] for n, c in k["conns"].items()]
        return _table(["NAME", "TYPE", "DEVICE"], [["eth0", "ethernet", "eth0"]] + rows)
    if state.current_user != "root":
        return fail("Error: Failed to add connection: Insufficient privileges.", 4)
    if verb == "add":
        kvs = dict(zip(rest[::2], rest[1::2]))
        ctype = kvs.get("type", "")
        ifname = kvs.get("ifname", "")
        master = kvs.get("master", "")
        if ctype == "bridge-slave":
            ctype = "ethernet"
            if not master:
                return fail("Error: 'master' is required.", 2)
        if ctype not in ("bridge", "ethernet") or not ifname:
            return fail("Error: need `type bridge|bridge-slave|ethernet` and `ifname`.", 2)
        if master and k["links"].get(master, {}).get("kind") != "bridge" and not any(c["ifname"] == master for c in k["conns"].values()):
            return fail(f"Error: master '{master}' does not exist.", 10)
        name = kvs.get("con-name", f"{kvs.get('type')}-{ifname}")
        k["conns"][name] = {"type": ctype, "ifname": ifname, "master": master}
        _persist_conn(state, name, k["conns"][name])
        activate_connection(state, name)
        return ok(f"Connection '{name}' (b1f{_next(k):04d}) successfully added.")
    if not rest or rest[0] not in k["conns"]:
        return None
    name = rest[0]
    if verb == "up":
        activate_connection(state, name)
        return ok("Connection successfully activated")
    if verb in ("delete", "del"):
        c = k["conns"].pop(name)
        state.vfs.pop(f"/etc/NetworkManager/system-connections/{name}.nmconnection", None)
        if c["type"] == "bridge":
            k["links"].pop(c["ifname"], None)
        elif c["ifname"] in k["links"]:
            k["links"][c["ifname"]]["master"] = ""
        return ok(f"Connection '{name}' successfully deleted.")
    if verb == "down":
        c = k["conns"][name]
        if c["ifname"] in k["links"]:
            k["links"][c["ifname"]]["up"] = False
        return ok("Connection successfully deactivated")
    return None


HANDLERS = {"virsh": cmd_virsh, "qemu-img": cmd_qemu_img, "cloud-localds": cmd_cloud_localds, "lsmod": cmd_lsmod,
            "modprobe": cmd_modprobe, "ip": cmd_ip_link, "bridge": cmd_bridge, "nmcli": cmd_nmcli}

for _name, _fn in HANDLERS.items():
    _old = linux_world.HANDLERS.get(_name)
    linux_world.HANDLERS[_name] = linux_world._chain(_fn, _old) if _old else _fn

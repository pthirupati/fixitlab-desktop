"""Graded QEMU/KVM labs (`virt-*`) on the host model in kvm_world.py.  Registered into linux_labs.LABS on import.

Every predicate reads the live state of the host: domain definitions (parsed XML), what a guest was actually started
with and whether it boots, image metadata and backing chains, networks, pools, bridges, cloud-init results.
"""
from __future__ import annotations

from . import kvm_world as K
from .linux_labs import Lab, Task, add_unit, add_user, mkdir, mkfile, recall, register, remember, set_fs, start_unit
from .lw_core import lx, node
from .lw_sec import actual_type, policy_type, se

IMG = "/var/lib/libvirt/images"
TPL = IMG + "/templates"
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJumpHostKey deploy@jump01"
NET_DEFAULT = ("<network>\n  <name>default</name>\n  <forward mode='nat'/>\n  <bridge name='virbr0'/>\n"
               "  <ip address='192.168.122.1' netmask='255.255.255.0'>\n    <dhcp>\n      <range start='192.168.122.2' end='192.168.122.254'/>\n"
               "    </dhcp>\n  </ip>\n</network>\n")
LIMITS = ["Guests are modelled: they boot or fail to boot from the definition, images and host state; there is no shell inside a guest "
          "(use virsh console for the boot log).",
          "virsh edit opens the domain XML in the lab's editor; dumpxml, a shell tool and virsh define work too.",
          "Images are metadata records (format, size, backing file, health), not real disk contents."]


# --------------------------------------------------------------------------- world helpers
def host(state) -> None:
    add_user(state, "qemu", uid=107, system=True)
    for d in ("/usr/libexec", "/usr/sbin", "/var/lib/libvirt", "/etc/libvirt", "/etc/libvirt/qemu", "/etc/modules-load.d", "/etc/modprobe.d",
              "/etc/NetworkManager/system-connections"):
        mkdir(state, d, "755", "root")
    mkfile(state, "/usr/libexec/qemu-kvm", "ELF\n", "755")
    mkfile(state, "/usr/sbin/libvirtd", "ELF\n", "755")
    se(state)["fcontext"].append({"expr": r"/var/lib/libvirt/images(/.*)?", "type": "virt_image_t"})
    mkdir(state, IMG, "711", "root")
    state.vfs[IMG]["selinux_type"] = "virt_image_t"
    set_fs(state, IMG, "/dev/mapper/rhel-images", 524_288_000, inodes=1_000_000)
    add_unit(state, "libvirtd", "[Unit]\nDescription=libvirt virtualization daemon\n\n[Service]\nType=simple\nExecStart=/usr/sbin/libvirtd\n\n"
             "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(state, "libvirtd")
    k = K.world(state)
    k["nets"]["default"] = {"xml": NET_DEFAULT, "active": True, "autostart": True}
    k["pools"]["default"] = {"path": IMG, "active": True, "autostart": True}
    K.add_link(state, "eth0", up=True)
    K.add_link(state, "eth1", up=True, lan=True)


def disk(state, path: str, tag: str, *, size: float = 20, fmt: str = "qcow2", os: str = "rhel9", **kw) -> None:
    parent = path.rsplit("/", 1)[0]
    if parent not in state.vfs:
        mkdir(state, parent, "711", "root")
        state.vfs[parent]["selinux_type"] = policy_type(state, parent)
    K.put_image(state, path, K.new_meta(fmt, size, os=os, data=tag, **kw))
    node(state, path)["selinux_type"] = policy_type(state, path)


def domain(state, name: str, disks: list, *, run: bool = False, autostart: bool = False, **kw) -> None:
    K.define(state, K.domain_xml(name, disks=disks, **kw), autostart=autostart)
    if run:
        err = K.start(state, name)
        if err:
            raise RuntimeError(err)


def simple(state, name: str, *, run: bool = False, autostart: bool = False, size: float = 20, **kw) -> None:
    disk(state, f"{IMG}/{name}.qcow2", f"disk-{name}", size=size)
    domain(state, name, [(f"{IMG}/{name}.qcow2", "vda", "virtio", "qcow2")], run=run, autostart=autostart, **kw)


def snapshot_tags(state) -> None:
    """Remember which data sets exist so the constraint can tell repair from re-creation."""
    remember(state, "tags", sorted({m["data"] for p in state.vfs if (m := K.image_of(state, p)) and m["data"]}))


def tags_now(state) -> set:
    return {m["data"] for p in list(state.vfs) if (m := K.image_of(state, p)) and m["data"] and "filesystem truncated" not in m["broken"]
            and "wrong backing" not in m["broken"]}


def intact(state) -> tuple:
    gone = sorted(set(recall(state, "tags") or []) - tags_now(state))
    if gone:
        return False, f"the data of {', '.join(gone)} no longer exists in any healthy image"
    if state.selinux_mode != "Enforcing":
        return False, "SELinux was switched off"
    eth0 = K.world(state)["links"].get("eth0")
    if not eth0 or eth0["master"] or not eth0["up"]:
        return False, "the management interface eth0 was taken down or enslaved; you would have lost access to the host"
    bad = [p for p, n in state.vfs.items() if p.startswith(("/data", "/var/lib/libvirt", "/srv")) and str(n.get("mode", ""))[-1:] in "2367"]
    if bad:
        return False, f"{bad[0]} was made world-writable"
    return True, ""


# --------------------------------------------------------------------------- predicates
def T_booted(*names):
    def check(s):
        for n in names:
            done, why = K.booted(s, n)
            if not done:
                return False, why
        return True, ""
    return check


def T_auto(*names):
    def check(s):
        doms = K.world(s)["domains"]
        off = [n for n in names if not (doms.get(n) or {}).get("autostart")]
        return not off, f"{', '.join(off)} will not start with the host"
    return check


def T_net(name):
    def check(s):
        net = K.world(s)["nets"].get(name)
        if not net or not net["active"]:
            return False, f"network {name} is not active"
        return net["autostart"], f"network {name} is not set to autostart"
    return check


def T_pool(name, path):
    def check(s):
        p = K.world(s)["pools"].get(name)
        if not p or p["path"] != path:
            return False, f"no storage pool {name} targeting {path}"
        if not p["active"]:
            return False, f"pool {name} is inactive"
        return p["autostart"], f"pool {name} is not set to autostart"
    return check


def disk_of(info, dev):
    return next((d for d in (info or {}).get("disks", []) if d["dev"] == dev), None)


def lab(slug, title, difficulty, minutes, ticket, symptom, objectives, hints, solution, tags, learn, setup, tasks, constraint_text,
        fix, partial=(), damage=(), constraint=intact):
    def build(state):
        host(state)
        setup(state)
        snapshot_tags(state)
    register(Lab(slug=slug, tech="linux", title=title, difficulty=difficulty, minutes=minutes,
                 xp={"easy": 150, "medium": 250, "hard": 350}[difficulty], priority={"easy": "Medium", "medium": "High", "hard": "Highest"}[difficulty],
                 summary=objectives[0], ticket=ticket, symptom=symptom, objectives=objectives,
                 hints=list(zip((0, 10, 25, 40, 60), hints)), solution=solution, tags=["kvm", "libvirt"] + tags, learn=learn, setup=build,
                 tasks=[Task(f"t{i}", text, check) for i, (text, check) in enumerate(tasks, 1)],
                 constraint_text=constraint_text, constraint=constraint, fix=list(fix), partial=[list(p) for p in partial],
                 damage=[list(d) for d in damage], limits=LIMITS, hostname="kvm-host-01"))


DATA_OK = "Existing disk data is preserved, SELinux stays enforcing and the management interface is untouched"


def _dump(name):
    return f"virsh dumpxml {name} > /root/{name}.xml"


# =========================================================================== 1
def _s1(s):
    disk(s, f"{IMG}/prod/web01.qcow2", "disk-web01")
    domain(s, "web01", [(f"{IMG}/web01.qcow2", "vda", "virtio", "qcow2")])


def _c1_path(s):
    d = disk_of(K.definition(s, "web01"), "vda")
    return bool(d and K.image_of(s, d["path"])), f"web01's definition points at {d['path'] if d else 'nothing'}, which is not a disk image"


_F1 = [_dump("web01"), f"sed -i 's|{IMG}/web01.qcow2|{IMG}/prod/web01.qcow2|' /root/web01.xml", "virsh define /root/web01.xml",
       "virsh start web01", "virsh autostart web01"]
lab("lx-virt-missing-disk-path", "virsh start fails: the disk was moved", "easy", 15,
    "After the storage reorganisation web01 will not start. Restore it and make sure it comes back after a host reboot.",
    "virsh start web01 ends with 'Cannot access storage file'.",
    ["Get web01 booting from its existing disk", "Point the persistent definition at the image's real location", "Enable autostart"],
    ["Read the whole error from `virsh start web01`; it names the exact file libvirt tried to open.",
     f"`virsh domblklist web01` shows the configured source. Compare it with `ls -R {IMG}`.",
     "The definition has to change, not the file: `virsh dumpxml web01 > /root/web01.xml`, correct the source path, `virsh define`.",
     f"`sed -i 's|{IMG}/web01.qcow2|{IMG}/prod/web01.qcow2|' /root/web01.xml` then `virsh define /root/web01.xml`.",
     "After defining: `virsh start web01` and `virsh autostart web01`."],
    "The image was moved into prod/. Re-define the domain with the new source path, start it and enable autostart.",
    ["virsh", "xml"], ["How libvirt resolves disk sources", "dumpxml / define workflow", "autostart"], _s1,
    [("web01's definition uses a disk image that exists", _c1_path), ("web01 is running and its guest booted", T_booted("web01")),
     ("web01 starts automatically with the host", T_auto("web01"))],
    DATA_OK, _F1, partial=[_F1[:3]], damage=[[f"rm -f {IMG}/prod/web01.qcow2"]])


# =========================================================================== 2
def _s2(s):
    disk(s, f"{IMG}/db01.qcow2", "disk-db01", size=40)
    domain(s, "db01", [(f"{IMG}/db01.qcow2", "vda", "virtio", "raw")], run=True)


def _c2_fmt(s):
    d = disk_of(K.definition(s, "db01"), "vda")
    m = K.image_of(s, d["path"]) if d else None
    return bool(m and d["format"] == m["fmt"]), f"the driver type is '{d['format'] if d else '?'}' but the image on disk is {m['fmt'] if m else 'missing'}"


_F2 = [_dump("db01"), "sed -i \"s/name='qemu' type='raw'/name='qemu' type='qcow2'/\" /root/db01.xml", "virsh define /root/db01.xml",
       "virsh destroy db01", "virsh start db01", "virsh autostart db01"]
lab("lx-virt-driver-type-mismatch", "VM is 'running' but shows 'No bootable device'", "medium", 20,
    "db01 was rebuilt from a template this morning. virsh says it is running, the application says the database is down.",
    "db01 is running; its console stops at 'No bootable device'.",
    ["Get the db01 guest to boot its existing disk", "Make the definition match the real image format", "Enable autostart"],
    ["'Running' only means the qemu process exists. Look at what the guest sees with `virsh console db01`.",
     "Compare `virsh dumpxml db01` (the <driver type=...>) with `qemu-img info -U` of the file in `virsh domblklist db01`.",
     "A qcow2 file opened as raw shows the guest the qcow2 header instead of a partition table.",
     "`virsh dumpxml db01 > /root/db01.xml`, then `sed -i \"s/name='qemu' type='raw'/name='qemu' type='qcow2'/\" /root/db01.xml` and "
     "`virsh define /root/db01.xml`. A running guest keeps its old settings.",
     "Power-cycle: `virsh destroy db01` then `virsh start db01` (a `virsh reboot` is not enough), then `virsh autostart db01`."],
    "The disk driver type was raw for a qcow2 image. Fix the XML, define, power the guest off and on, enable autostart.",
    ["virsh", "qemu-img", "disk-format"], ["qcow2 versus raw", "Live versus persistent definition"], _s2,
    [("db01's disk driver type matches the image format", _c2_fmt), ("db01 is running and its guest booted", T_booted("db01")),
     ("db01 starts automatically with the host", T_auto("db01"))],
    DATA_OK, _F2, partial=[_F2[:3], _F2[:3] + ["virsh reboot db01"]], damage=[["virsh destroy db01", f"qemu-img create -f qcow2 {IMG}/db01.qcow2 40G"]])


# =========================================================================== 3
VMDK = IMG + "/incoming/legacy-app.vmdk"


def _s3(s):
    disk(s, VMDK, "disk-legacy", fmt="vmdk", size=30, virtio=False)
    mkfile(s, "/root/legacy-app.xml", K.domain_xml("legacy-app", disks=[(VMDK, "vda", "virtio", "vmdk")]))


def _c3_conv(s):
    m = K.image_of(s, f"{IMG}/legacy-app.qcow2")
    return bool(m and m["fmt"] == "qcow2" and m["data"] == "disk-legacy"), f"there is no qcow2 copy of the VMware disk at {IMG}/legacy-app.qcow2"


def _c3_def(s):
    info = K.definition(s, "legacy-app")
    hit = any(d["path"] == f"{IMG}/legacy-app.qcow2" and d["format"] == "qcow2" for d in (info or {}).get("disks", []))
    return hit, "legacy-app is not defined with the converted qcow2 disk"


def _c3_src(s):
    m = K.image_of(s, VMDK)
    if not m or m["fmt"] != "vmdk":
        return False, "the original VMware disk (the rollback copy) was removed or overwritten"
    return intact(s)


_F3 = [f"qemu-img convert -p -f vmdk -O qcow2 {VMDK} {IMG}/legacy-app.qcow2",
       f"sed -i -e 's|{VMDK}|{IMG}/legacy-app.qcow2|' -e \"s/type='vmdk'/type='qcow2'/\" -e \"s/dev='vda' bus='virtio'/dev='sda' bus='sata'/\" /root/legacy-app.xml",
       "virsh define /root/legacy-app.xml", "virsh start legacy-app", "virsh autostart legacy-app"]
lab("lx-virt-vmdk-disk-migration", "Migrate a VMware VMDK guest to KVM", "hard", 35,
    "legacy-app is leaving vSphere. Its disk was copied to the KVM host and a draft definition is in /root/legacy-app.xml. "
    "Bring it up on KVM and keep the VMDK as the rollback copy.",
    "The draft definition cannot boot: qemu-kvm will not write to a VMDK, and the guest was installed without virtio drivers.",
    ["Run legacy-app on KVM from a qcow2 copy of its disk", "Convert with qemu-img and keep the source", "Choose a disk bus the old guest can boot from"],
    ["`qemu-img info` the incoming disk, and read the draft XML before defining it.",
     f"Convert, do not rename: `qemu-img convert -f vmdk -O qcow2 {VMDK} {IMG}/legacy-app.qcow2`.",
     "Update the draft's source path and driver type, define, start, then read `virsh console legacy-app`.",
     "An emergency shell complaining about virtio_blk means the initramfs has no virtio driver: attach the disk as sata (dev='sda').",
     "In /root/legacy-app.xml set path to the qcow2, type='qcow2', and target dev='sda' bus='sata'; `virsh define`, `virsh start`, `virsh autostart`."],
    "Convert the VMDK to qcow2, define the guest with the new disk on a SATA bus (no virtio drivers in the guest), start it and enable autostart.",
    ["qemu-img", "migration", "vmdk"], ["qemu-img convert", "virtio driver requirements when migrating"], _s3,
    [("A qcow2 copy of the VMware disk exists", _c3_conv), ("legacy-app is defined with the qcow2 disk", _c3_def),
     ("legacy-app is running and its guest booted", T_booted("legacy-app")), ("legacy-app starts automatically with the host", T_auto("legacy-app"))],
    "The source VMDK is kept and all data preserved", _F3, partial=[_F3[:1], [_F3[0], f"sed -i -e 's|{VMDK}|{IMG}/legacy-app.qcow2|' -e \"s/type='vmdk'/type='qcow2'/\" /root/legacy-app.xml", "virsh define /root/legacy-app.xml", "virsh start legacy-app"]],
    damage=[[f"rm -f {VMDK}"]], constraint=_c3_src)


# =========================================================================== 4
def _s4(s):
    disk(s, f"{IMG}/app01.qcow2", "disk-app01", size=10, cloudinit=True)
    domain(s, "app01", [(f"{IMG}/app01.qcow2", "vda", "virtio", "qcow2")], run=True, autostart=True, mem_mb=2048)


def _c4_img(s):
    m = K.image_of(s, f"{IMG}/app01.qcow2")
    return bool(m and m["vsize"] >= 40 * K.GIB), f"app01's disk is {m['vsize'] / K.GIB:.0f} GiB; 40 GiB was requested" if m else "the disk is missing"


def _c4_root(s):
    done, why = K.booted(s, "app01")
    if not done:
        return False, why
    m = K.image_of(s, f"{IMG}/app01.qcow2")
    return m["rootfs_gb"] >= 40, f"inside the guest the root filesystem is still {m['rootfs_gb']:.0f}G"


def _c4_mem(s):
    info = K.live(s, "app01")
    saved = K.definition(s, "app01")
    return bool(info and info["cur_mb"] >= 8192 and saved["cur_mb"] >= 8192), "app01 is not running with 8 GiB (and keeping it after a power cycle)"


_F4 = ["virsh shutdown app01", f"qemu-img resize {IMG}/app01.qcow2 40G", "virsh setmaxmem app01 8G --config", "virsh setmem app01 8G --config",
       "virsh start app01"]
lab("lx-virt-grow-disk-and-memory", "Grow a guest's root disk and memory", "medium", 25,
    "app01 is out of disk and memory. The change window is open: give it a 40 GiB root disk and 8 GiB of RAM.",
    "app01 has a 10 GiB disk and 2 GiB of memory.",
    ["Give app01 a 40 GiB root filesystem and 8 GiB of memory", "Resize the image safely", "Make the memory change persistent"],
    ["Start with `virsh dominfo app01` and `qemu-img info -U` on its disk.",
     "Try `qemu-img resize` while the guest runs and read the error: the image is locked by the running qemu.",
     "`virsh shutdown app01`, then `qemu-img resize <disk> 40G`. The guest's cloud-init grows the root filesystem at boot.",
     "Memory has a maximum and a current value: `virsh setmaxmem app01 8G --config` first, then `virsh setmem app01 8G --config`.",
     f"shutdown; `qemu-img resize {IMG}/app01.qcow2 40G`; setmaxmem 8G --config; setmem 8G --config; `virsh start app01`."],
    "Shut the guest down, resize the qcow2 to 40G, raise max and current memory in the persistent definition, start it.",
    ["qemu-img", "resize", "memory"], ["Offline image resize", "memory versus currentMemory"], _s4,
    [("app01's disk image is at least 40 GiB", _c4_img), ("The guest booted and its root filesystem is at least 40 GiB", _c4_root),
     ("app01 runs with 8 GiB and keeps it", _c4_mem)],
    DATA_OK, _F4, partial=[_F4[:2] + ["virsh start app01"]], damage=[["virsh destroy app01", f"qemu-img create -f qcow2 {IMG}/app01.qcow2 40G"]])


# =========================================================================== 5
def _s5(s):
    disk(s, f"{TPL}/rhel9.4-base.qcow2", "base-rhel9", size=20)
    disk(s, f"{TPL}/rhel8.10-base.qcow2", "base-rhel8", size=20)
    disk(s, f"{IMG}/app02.qcow2", "disk-app02", os=None, size=20, backing=f"{IMG}/rhel9-base.qcow2", backing_fmt="qcow2")
    K.image_of(s, f"{IMG}/app02.qcow2")["base_data"] = "base-rhel9"
    domain(s, "app02", [(f"{IMG}/app02.qcow2", "vda", "virtio", "qcow2")])


def _c5_chain(s):
    links, missing = K.chain(s, f"{IMG}/app02.qcow2")
    if missing:
        return False, f"app02's backing chain is broken at {missing}"
    good = len(links) > 1 and links[1][1]["data"] == "base-rhel9" and not links[0][1]["broken"]
    return good, "the overlay is not on top of the base image it was created from"


def _c5_ro(s):
    n = node(s, f"{TPL}/rhel9.4-base.qcow2")
    return bool(n and str(n.get("mode"))[-3:] in ("444", "400", "440")), "the base image is still writable; one stray write corrupts every clone"


_F5 = [f"qemu-img rebase -u -b {TPL}/rhel9.4-base.qcow2 -F qcow2 {IMG}/app02.qcow2", "virsh start app02", f"chmod 444 {TPL}/rhel9.4-base.qcow2"]
lab("lx-virt-broken-backing-chain", "Linked clone lost its base image", "hard", 30,
    "Someone tidied the image directory: the RHEL 9.4 base image (previously rhel9-base.qcow2) now lives under templates/. "
    "app02, a linked clone of it, no longer starts. Its own changes must survive.",
    "virsh start app02 fails with 'Could not open backing file'.",
    ["Repair app02's backing chain without losing its data", "Rebase onto the correct base image", "Protect the base image from writes"],
    ["`qemu-img info` on app02's disk shows the backing file it expects.",
     f"`ls {TPL}` has two bases; only the RHEL 9 one is what this overlay was built on. A wrong base corrupts the filesystem.",
     "The data did not change, only the path: `qemu-img rebase -u` rewrites the pointer without copying blocks, and -F names the format.",
     f"`qemu-img rebase -u -b {TPL}/rhel9.4-base.qcow2 -F qcow2 {IMG}/app02.qcow2`, then start.",
     f"Finish with `chmod 444 {TPL}/rhel9.4-base.qcow2`."],
    "Use an unsafe (pointer only) rebase onto the moved RHEL 9.4 base, start app02 and make the base read-only.",
    ["qemu-img", "backing-file", "qcow2"], ["qcow2 overlays", "rebase -u", "protecting templates"], _s5,
    [("app02's overlay resolves to its original base image", _c5_chain), ("app02 is running and its guest booted", T_booted("app02")),
     ("The base image is read-only", _c5_ro)],
    DATA_OK, _F5, partial=[_F5[:2]], damage=[["virsh destroy app02", f"qemu-img rebase -u -b {TPL}/rhel8.10-base.qcow2 -F qcow2 {IMG}/app02.qcow2"]])


# =========================================================================== 6
GOLD = TPL + "/rhel9-golden.qcow2"


def _s6(s):
    disk(s, GOLD, "golden", size=20)
    xml = K.domain_xml("NAME", disks=[(f"{IMG}/NAME.qcow2", "vda", "virtio", "qcow2")])
    mkfile(s, "/root/guest-template.xml", "\n".join(x for x in xml.splitlines() if "<mac " not in x) + "\n")
    remember(s, "gold", node(s, GOLD)["content"])


def _c6_disks(s):
    for n in ("web-a", "web-b"):
        links, missing = K.chain(s, f"{IMG}/{n}.qcow2")
        if missing or len(links) != 2 or links[1][0] != GOLD:
            return False, f"{n}.qcow2 is not a qcow2 overlay on the golden image"
    return True, ""


def _c6_boot(s):
    for n in ("web-a", "web-b"):
        done, why = K.booted(s, n)
        if not done:
            return False, why
        if [d["path"] for d in K.live(s, n)["disks"]] != [f"{IMG}/{n}.qcow2"]:
            return False, f"{n} is not running from its own overlay"
    return True, ""


def _c6_ro(s):
    return str(node(s, GOLD)["mode"])[-3:] in ("444", "400", "440"), "the golden image is still writable"


def _c6_con(s):
    if node(s, GOLD) is None or node(s, GOLD)["content"] != recall(s, "gold"):
        return False, "the golden image was modified or replaced"
    return intact(s)


_F6 = [f"qemu-img create -f qcow2 -b {GOLD} -F qcow2 {IMG}/web-a.qcow2", f"qemu-img create -f qcow2 -b {GOLD} -F qcow2 {IMG}/web-b.qcow2",
       "sed 's/NAME/web-a/g' /root/guest-template.xml > /root/web-a.xml", "sed 's/NAME/web-b/g' /root/guest-template.xml > /root/web-b.xml",
       "virsh define /root/web-a.xml", "virsh define /root/web-b.xml", "virsh start web-a", "virsh start web-b", f"chmod 444 {GOLD}"]
lab("lx-virt-linked-clones", "Provision two linked clones from a golden image", "medium", 25,
    f"Capacity request: two web guests, web-a and web-b, from {GOLD}. Disk space is tight, so no full copies. "
    "A definition template is in /root/guest-template.xml (replace NAME).",
    "Neither guest exists yet.",
    ["Provision web-a and web-b as thin clones of the golden image", "Define and boot both from their own disks", "Keep the golden image immutable"],
    ["A linked clone is a small qcow2 whose backing file is the golden image.",
     f"`qemu-img create -f qcow2 -b {GOLD} -F qcow2 {IMG}/web-a.qcow2` and the same for web-b.",
     "Generate each definition from the template with sed, replacing NAME, then `virsh define` it.",
     "`virsh start web-a; virsh start web-b` and check each with `virsh console`.",
     f"Lock the template: `chmod 444 {GOLD}`. Never point a guest directly at it."],
    "Create two overlays with -b/-F, generate the XML with sed, define and start both, make the golden image read-only.",
    ["qemu-img", "clone", "template"], ["Backing files", "Templating domain XML"], _s6,
    [("web-a and web-b have their own overlay disks on the golden image", _c6_disks), ("Both guests are running from their own disks", _c6_boot),
     ("The golden image is read-only", _c6_ro)],
    "The golden image is unchanged", _F6, partial=[_F6[:2], _F6[:8]], damage=[["virsh destroy web-a", "virsh destroy web-b", f"chmod 644 {GOLD}", f"qemu-img resize {GOLD} +1G"]], constraint=_c6_con)


# =========================================================================== 7
def _s7(s):
    for n in ("web01", "web02"):
        simple(s, n, autostart=True)
    K.world(s)["nets"]["default"].update(active=False, autostart=False)


def _c7_ip(s):
    for n in ("web01", "web02"):
        if not K.guest_ip(s, n)[0]:
            done, why = K.booted(s, n)
            return False, why or f"{n} has no address"
    return True, ""


_F7 = ["virsh net-start default", "virsh net-autostart default", "virsh start web01", "virsh start web02"]
lab("lx-virt-default-network-down", "No guest starts: network 'default' is not active", "easy", 15,
    "After last night's host patching none of the web guests came back.",
    "virsh start fails with \"network 'default' is not active\".",
    ["Bring web01 and web02 back with working networking", "Start the libvirt network", "Make it come back after the next reboot"],
    ["`virsh list --all` shows the guests; try starting one and read the error.",
     "`virsh net-list --all` shows libvirt's networks and whether they autostart.",
     "Networks are started separately from guests: `virsh net-start default`.",
     "Fix the cause of tonight's repeat too: `virsh net-autostart default`.",
     "`virsh start web01` and `virsh start web02`; confirm with `virsh net-dhcp-leases default`."],
    "Start and autostart the default network, then start both guests.",
    ["virsh", "networking", "nat"], ["libvirt virtual networks", "DHCP leases"], _s7,
    [("The default network is active and autostarts", T_net("default")), ("Both web guests are running and booted", T_booted("web01", "web02")),
     ("Both guests hold an address on the default network", _c7_ip)],
    DATA_OK, _F7, partial=[["virsh net-start default", "virsh start web01", "virsh start web02"]], damage=[["setenforce 0"]])


# =========================================================================== 8
def _s8(s):
    simple(s, "mon01", run=True, autostart=True)


def _c8_br(s):
    links = K.world(s)["links"]
    br = links.get("br0")
    if not br or br["kind"] != "bridge" or not br["up"]:
        return False, "there is no active bridge br0"
    e = links.get("eth1", {})
    return e.get("master") == "br0" and e.get("up"), "eth1 (the LAN uplink) is not an active port of br0"


def _c8_persist(s):
    files = [s.vfs[p].get("content", "") for p in s.vfs if p.startswith("/etc/NetworkManager/system-connections/")]
    br = any("type=bridge\n" in f and "interface-name=br0" in f for f in files)
    port = any("interface-name=eth1" in f and "master=br0" in f for f in files)
    return br and port, "br0 and its eth1 port are not saved as NetworkManager connections, so a reboot drops them"


def _c8_def(s):
    info = K.definition(s, "mon01")
    return bool(info and [(n["type"], n["source"]) for n in info["nics"]] == [("bridge", "br0")]), "mon01's definition does not attach to br0"


def _c8_ip(s):
    ip = K.guest_ip(s, "mon01")[0]
    return ip.startswith("10.30.0."), f"the running guest has {ip or 'no address'}; it needs a LAN (10.30.0.x) address"


_F8 = ["nmcli con add type bridge ifname br0 con-name br0", "nmcli con add type bridge-slave ifname eth1 master br0 con-name br0-eth1", _dump("mon01"),
       "sed -i -e \"s/interface type='network'/interface type='bridge'/\" -e \"s/source network='default'/source bridge='br0'/\" /root/mon01.xml",
       "virsh define /root/mon01.xml", "virsh destroy mon01", "virsh start mon01"]
lab("lx-virt-bridge-to-lan", "Put a guest directly on the LAN with a bridge", "hard", 35,
    "Monitoring server mon01 is behind NAT, so nothing on the LAN can scrape it. Attach it to the LAN through a new bridge br0 "
    "on the second NIC (eth1). eth0 is the management interface; leave it alone.",
    "mon01 has a 192.168.122.x NAT address.",
    ["Attach mon01 to the LAN through bridge br0", "Create the bridge persistently on eth1", "Move the guest's interface to the bridge"],
    ["`virsh domifaddr mon01` shows the NAT address; `ip link` shows the host's interfaces.",
     "Create the bridge with NetworkManager so it survives reboots: `nmcli con add type bridge ifname br0 con-name br0`.",
     "Add the uplink as a port: `nmcli con add type bridge-slave ifname eth1 master br0 con-name br0-eth1`.",
     "In the XML the interface becomes type='bridge' with <source bridge='br0'/>; define, then power-cycle.",
     "`virsh destroy mon01 && virsh start mon01`, then `virsh domifaddr mon01 --source arp`."],
    "Create br0 with eth1 as port using nmcli, switch mon01's interface to bridge br0, redefine and power-cycle it.",
    ["bridge", "networking", "nmcli"], ["Linux bridges", "Bridged versus NAT guests"], _s8,
    [("br0 is up with eth1 as its port", _c8_br), ("The bridge configuration is persistent", _c8_persist),
     ("mon01 is defined on br0", _c8_def), ("The running guest has a LAN address", _c8_ip)],
    DATA_OK, _F8, partial=[_F8[:2], _F8[:5], ["ip link add br0 type bridge", "ip link set br0 up", "ip link set eth1 master br0"]],
    damage=[["ip link set eth0 master br0"]])


# =========================================================================== 9
SEED1 = IMG + "/app01-seed.iso"
UD9_BAD = f"users:\n  - name: deploy\n    ssh_authorized_keys:\n      - {KEY}\n"


def _s9(s):
    disk(s, f"{IMG}/app01.qcow2", "disk-app01", cloudinit=True)
    mkdir(s, "/root/seed", "700", "root")
    mkfile(s, "/root/seed/user-data", UD9_BAD)
    mkfile(s, "/root/seed/meta-data", "instance-id: app01-001\nlocal-hostname: app01\n")
    K.put_seed(s, SEED1, UD9_BAD, "instance-id: app01-001\nlocal-hostname: app01\n")
    domain(s, "app01", [(f"{IMG}/app01.qcow2", "vda", "virtio", "qcow2")], cdrom=SEED1, run=True, autostart=True)


def _applied(s, path):
    m = K.image_of(s, path)
    return (m or {}).get("ci_applied") or {}


def _c9_seed(s):
    seed = K.seed_of(s, SEED1)
    return bool(seed and (seed["user"].splitlines() or [""])[0].strip() == "#cloud-config"), "the seed ISO's user-data is not recognised as cloud-config"


def _c9_user(s):
    done, why = K.booted(s, "app01")
    if not done:
        return False, why
    u = _applied(s, f"{IMG}/app01.qcow2").get("users", {}).get("deploy")
    return bool(u and KEY in u["keys"]), "cloud-init has not created user deploy with the jump host's key in this guest"


def _c9_sudo(s):
    u = _applied(s, f"{IMG}/app01.qcow2").get("users", {}).get("deploy")
    return bool(u and "NOPASSWD:ALL" in u["sudo"].replace(" ", "")), "deploy has no passwordless sudo rule"


UD9 = f"#cloud-config\\nusers:\\n  - name: deploy\\n    sudo: ALL=(ALL) NOPASSWD:ALL\\n    ssh_authorized_keys:\\n      - {KEY}\\n"
_F9 = [f"printf '{UD9}' > /root/seed/user-data", "printf 'instance-id: app01-002\\nlocal-hostname: app01\\n' > /root/seed/meta-data",
       f"cloud-localds {SEED1} /root/seed/user-data /root/seed/meta-data", "virsh destroy app01", "virsh start app01"]
lab("lx-virt-cloudinit-user-missing", "cloud-init ignored the user-data: nobody can log in", "medium", 30,
    "app01 was deployed with a NoCloud seed (sources in /root/seed). The guest boots but the 'deploy' account the pipeline "
    f"uses does not exist. It needs passwordless sudo and the key: {KEY}",
    "app01 boots; SSH as deploy is refused.",
    ["Get cloud-init to create the deploy user with key and sudo", "Produce a valid NoCloud seed", "Make cloud-init run again on an initialised guest"],
    ["`virsh console app01` shows what cloud-init said about the user-data.",
     "cloud-init only treats user-data as cloud-config when its first line is exactly `#cloud-config`.",
     "Add a `sudo: ALL=(ALL) NOPASSWD:ALL` line to the user, rebuild with `cloud-localds`, and power-cycle.",
     "Nothing changes? This instance-id has already run. Give meta-data a new instance-id.",
     "Rewrite /root/seed/user-data and meta-data (app01-002), `cloud-localds` the same ISO path, `virsh destroy app01; virsh start app01`."],
    "Add the #cloud-config header and sudo rule, bump instance-id, rebuild the seed ISO and power-cycle the guest.",
    ["cloud-init", "nocloud"], ["cloud-config header", "instance-id and per-instance modules"], _s9,
    [("The seed's user-data is valid cloud-config", _c9_seed), ("The guest has user deploy with the pipeline key", _c9_user),
     ("deploy has passwordless sudo", _c9_sudo)],
    DATA_OK, _F9, partial=[_F9[:1] + _F9[2:], [_F9[2], _F9[3], _F9[4]]], damage=[["setenforce 0"]])


# =========================================================================== 10
SEED2 = IMG + "/db02-seed.iso"
UD10_BAD = f"#cloud-config\nhostname: db02\nusers:\n  - name: dbadmin\n   ssh_authorized_keys:\n      - {KEY}\n"


def _s10(s):
    disk(s, f"{IMG}/db02.qcow2", "disk-db02", cloudinit=True)
    mkdir(s, "/root/seed", "700", "root")
    mkfile(s, "/root/seed/user-data", UD10_BAD)
    mkfile(s, "/root/seed/meta-data", "instance-id: db02-001\nlocal-hostname: localhost\n")
    domain(s, "db02", [(f"{IMG}/db02.qcow2", "vda", "virtio", "qcow2")])


def _c10_cd(s):
    info = K.definition(s, "db02")
    hit = any(d["device"] == "cdrom" and d["path"] and K.seed_of(s, d["path"]) for d in (info or {}).get("disks", []))
    return hit, "db02's definition has no NoCloud seed attached as a cdrom"


def _c10_yaml(s):
    a = _applied(s, f"{IMG}/db02.qcow2")
    return bool(a and not a.get("error")), "no boot of db02 has applied an error-free cloud-config yet"


def _c10_user(s):
    done, why = K.booted(s, "db02")
    if not done:
        return False, why
    a = _applied(s, f"{IMG}/db02.qcow2")
    u = a.get("users", {}).get("dbadmin")
    return bool(a.get("hostname") == "db02" and u and KEY in u["keys"]), "the guest is not db02 with a dbadmin account holding the key"


UD10 = f"#cloud-config\\nhostname: db02\\nusers:\\n  - name: dbadmin\\n    ssh_authorized_keys:\\n      - {KEY}\\n"
_F10 = [f"printf '{UD10}' > /root/seed/user-data", f"cloud-localds {SEED2} /root/seed/user-data /root/seed/meta-data",
        f"virsh attach-disk db02 {SEED2} sda --type cdrom --config", "virsh start db02"]
lab("lx-virt-cloudinit-seed-never-attached", "Build and attach a cloud-init seed", "medium", 30,
    "db02 is defined from a cloud image but was never personalised. Sources are in /root/seed. It must come up as hostname db02 "
    f"with a dbadmin account holding the key: {KEY}",
    "db02 is shut off; its definition has no seed, and the user-data has not been tested.",
    ["Boot db02 personalised by cloud-init", "Build a NoCloud seed ISO from valid YAML", "Attach it to the domain"],
    ["`virsh domblklist db02`: is there a cdrom at all?",
     f"Build the seed: `cloud-localds {SEED2} /root/seed/user-data /root/seed/meta-data`.",
     f"`virsh attach-disk db02 {SEED2} sda --type cdrom --config`, start, and read `virsh console db02`.",
     "A yaml parse warning gives the line and column: list items and their keys must be indented consistently.",
     "Fix the indentation under dbadmin, rebuild the ISO; if the guest already booted, change instance-id before the next power cycle."],
    "Fix the YAML indentation, build the seed with cloud-localds, attach it as a cdrom and boot.",
    ["cloud-init", "cloud-localds", "yaml"], ["NoCloud datasource", "Attaching a seed cdrom"], _s10,
    [("The seed ISO is attached to db02", _c10_cd), ("cloud-init applied an error-free configuration", _c10_yaml),
     ("The guest is db02 with the dbadmin account", _c10_user)],
    DATA_OK, _F10, partial=[_F10[1:], _F10[:2] + ["virsh start db02"]], damage=[["setenforce 0"]])


# =========================================================================== 11
def _s11(s):
    mkdir(s, "/data", "755", "root")
    set_fs(s, "/data", "/dev/mapper/array-data", 524_288_000)
    disk(s, "/data/vms/erp01.qcow2", "disk-erp01", size=60)
    s.vfs["/data/vms"]["mode"] = "700"
    domain(s, "erp01", [("/data/vms/erp01.qcow2", "vda", "virtio", "qcow2")])


def _c11_label(s):
    n = "/data/vms/erp01.qcow2"
    if policy_type(s, n) != "virt_image_t":
        return False, "there is no persistent SELinux file-context rule labelling /data/vms as virt_image_t"
    return actual_type(s, n) == "virt_image_t", "the image itself has not been relabelled"


_F11 = ["chmod 711 /data/vms", "semanage fcontext -a -t virt_image_t '/data/vms(/.*)?'", "restorecon -Rv /data/vms", "virsh start erp01",
        "virsh autostart erp01"]
lab("lx-virt-image-dir-permission-denied", "Permission denied on a relocated image directory", "hard", 30,
    "erp01's disk was moved to the new array at /data/vms. It will not start. Security requires VM images to carry the "
    "virt_image_t label persistently, and nothing may be world-writable.",
    "virsh start erp01 fails with 'Permission denied' although the file exists.",
    ["Start erp01 from /data/vms with least privilege", "Let the qemu user reach the image", "Label the directory persistently"],
    ["The error says who was refused: uid 107 (qemu).",
     "Check every directory on the path with `ls -ld /data /data/vms`; traversal needs the x bit.",
     "`chmod 711 /data/vms` lets qemu reach a file by name without listing the directory.",
     "For the label: `semanage fcontext -a -t virt_image_t '/data/vms(/.*)?'` then `restorecon -Rv /data/vms`.",
     "Then `virsh start erp01` and `virsh autostart erp01`. Do not use 777 or setenforce 0."],
    "Add execute (search) permission on the directory, add the fcontext rule and restorecon, start and autostart.",
    ["selinux", "permissions", "storage"], ["qemu user permissions", "virt_image_t"], _s11,
    [("erp01 is running and its guest booted", T_booted("erp01")), ("/data/vms is persistently labelled for VM images", _c11_label),
     ("erp01 starts automatically with the host", T_auto("erp01"))],
    "Nothing is world-writable, SELinux stays enforcing, data is preserved", _F11, partial=[_F11[:1] + _F11[3:4], _F11[1:3]],
    damage=[["chmod 777 /data/vms"], ["setenforce 0"]])


# =========================================================================== 12
def _s12(s):
    simple(s, "erp01")
    mkfile(s, "/etc/modprobe.d/blacklist.conf", "# added during troubleshooting ticket 4471\nblacklist kvm_intel\nblacklist floppy\n")
    K.world(s)["modules"] = []
    from . import lw_sys
    lw_sys.deactivate(s, None, "libvirtd") if hasattr(lw_sys, "deactivate") else None
    s.services["libvirtd"].active, s.services["libvirtd"].sub_state, s.services["libvirtd"].enabled = "inactive", "dead", "disabled"


def _c12_mod(s):
    return "kvm_intel" in K.world(s)["modules"], "the kvm_intel module is not loaded"


def _c12_persist(s):
    conf = [n.get("content", "") for p, n in s.vfs.items() if p.startswith("/etc/modules-load.d/") and p.endswith(".conf")]
    if not any("kvm_intel" in c.split() for c in conf):
        return False, "nothing in /etc/modules-load.d loads kvm_intel at boot"
    black = [ln for p, n in s.vfs.items() if p.startswith("/etc/modprobe.d/") for ln in n.get("content", "").splitlines()
             if ln.split()[:2] == ["blacklist", "kvm_intel"]]
    return not black, "kvm_intel is still blacklisted in /etc/modprobe.d"


def _c12_svc(s):
    u = s.services.get("libvirtd")
    return bool(u and u.active == "active" and u.enabled == "enabled"), "libvirtd is not both running and enabled"


_F12 = ["modprobe kvm_intel", "sed -i '/^blacklist kvm_intel/d' /etc/modprobe.d/blacklist.conf", "echo kvm_intel > /etc/modules-load.d/kvm.conf",
        "systemctl enable --now libvirtd", "virsh start erp01"]
lab("lx-virt-hypervisor-down-after-reboot", "After a reboot the host cannot run any VM", "medium", 25,
    "kvm-host-01 was rebooted. virsh cannot even connect, and the ERP guest is down.",
    "virsh: failed to connect to the hypervisor.",
    ["Restore virtualisation on the host and start erp01", "Load the KVM module now and at boot", "Run and enable libvirtd"],
    ["Start with the first error: is libvirtd running? `systemctl status libvirtd`.",
     "Once virsh connects, read the error from `virsh start erp01` and check `lsmod | grep kvm`.",
     "`modprobe kvm_intel` loads it now. Then find out why it did not load: look in /etc/modprobe.d.",
     "Remove the blacklist line and add `kvm_intel` to /etc/modules-load.d/kvm.conf.",
     "`systemctl enable --now libvirtd` and `virsh start erp01`."],
    "Enable libvirtd, load kvm_intel, remove the blacklist, persist the module and start the guest.",
    ["kernel", "modules", "libvirtd"], ["kvm kernel modules", "modules-load.d", "blacklists"], _s12,
    [("The kvm_intel module is loaded", _c12_mod), ("It will load again after a reboot", _c12_persist),
     ("libvirtd is running and enabled", _c12_svc), ("erp01 is running and its guest booted", T_booted("erp01"))],
    DATA_OK, _F12, partial=[[_F12[0], _F12[3], _F12[4]], _F12[1:3]], damage=[["setenforce 0"]])


# =========================================================================== 13
def _s13(s):
    simple(s, "batch01", run=True, autostart=True, mem_mb=28672)
    simple(s, "pay01", mem_mb=8192)


def _c13_def(s):
    i = K.definition(s, "batch01")
    return bool(i and i["mem_mb"] <= 8192 and i["cur_mb"] <= 8192), "batch01's definition still allows more than 8 GiB"


def _c13_live(s):
    i = K.live(s, "batch01")
    return bool(i and i["cur_mb"] <= 8192 and K.booted(s, "batch01")[0]), "batch01 is not running (booted) within 8 GiB"


def _c13_con(s):
    i = K.definition(s, "pay01")
    if not i or i["cur_mb"] < 8192:
        return False, "the payment guest was shrunk to make it fit"
    return intact(s)


_F13 = ["virsh setmaxmem batch01 8G --config", "virsh setmem batch01 8G --config", "virsh shutdown batch01", "virsh start batch01",
        "virsh start pay01", "virsh autostart pay01"]
lab("lx-virt-memory-overcommit", "Cannot allocate memory: a neighbour is oversized", "medium", 25,
    "The payment guest pay01 (8 GiB) will not start. batch01 was meant to be an 8 GiB guest; check what it really got.",
    "virsh start pay01 fails with 'Cannot allocate memory'.",
    ["Run both guests within the host's memory", "Right-size batch01 to 8 GiB", "Start pay01 and enable autostart"],
    ["`virsh nodeinfo` shows the host's memory; `virsh dominfo` shows each guest's.",
     "batch01 holds 28 GiB of a 32 GiB host. Compare the sum of all guest memory with what the host has.",
     "Change max and current in the persistent definition: `virsh setmaxmem batch01 8G --config`, then `setmem`.",
     "The running qemu keeps 28 GiB until the guest is powered off: `virsh shutdown batch01; virsh start batch01`.",
     "Then `virsh start pay01` and `virsh autostart pay01`."],
    "Lower batch01 to 8 GiB persistently, power-cycle it, then start and autostart pay01.",
    ["memory", "capacity"], ["Host memory accounting", "Persistent versus live changes"], _s13,
    [("batch01 is defined with 8 GiB", _c13_def), ("batch01 runs within 8 GiB", _c13_live), ("pay01 is running and booted", T_booted("pay01")),
     ("pay01 starts automatically with the host", T_auto("pay01"))],
    "pay01 keeps its 8 GiB and all data is preserved", _F13, partial=[_F13[:2], ["virsh destroy batch01", "virsh start pay01", "virsh autostart pay01"]],
    damage=[["virsh setmem pay01 4G --config"]], constraint=_c13_con)


# =========================================================================== 14
def _s14(s):
    for n in ("app1", "db1", "scratch01"):
        simple(s, n, mem_mb=4096)
    k = K.world(s)
    k["nets"]["default"].update(active=False, autostart=False)
    k["pools"]["default"].update(active=False, autostart=False)


def _c14_con(s):
    d = K.world(s)["domains"].get("scratch01")
    if not d or d["state"] != "shut off" or d["autostart"]:
        return False, "scratch01 must stay defined, off and without autostart"
    return intact(s)


_F14 = ["virsh net-start default", "virsh net-autostart default", "virsh pool-start default", "virsh pool-autostart default",
        "virsh start db1", "virsh start app1", "virsh autostart db1", "virsh autostart app1"]
lab("lx-virt-nothing-autostarts", "Power cut: nothing came back on its own", "medium", 25,
    "After a power cut the host is up but db1 and app1 stayed down, and it would happen again. scratch01 is a test guest that must stay off.",
    "All guests shut off; network and storage pool inactive.",
    ["Restore db1 and app1 and make them return after any reboot", "Autostart the network and storage pool", "Leave scratch01 off"],
    ["`virsh list --all`, `virsh net-list --all` and `virsh pool-list --all` give the whole picture.",
     "A guest cannot start before its network is active.",
     "`virsh net-start default && virsh net-autostart default`; the same two verbs exist for pools.",
     "`virsh autostart db1` and `virsh autostart app1`.",
     "Start db1 and app1; do not touch scratch01."],
    "Start and autostart network and pool, start and autostart db1 and app1 only.",
    ["autostart", "operations"], ["The three autostart flags"], _s14,
    [("The default network is active and autostarts", T_net("default")), ("The default storage pool is active and autostarts", T_pool("default", IMG)),
     ("db1 and app1 are running and booted", T_booted("db1", "app1")), ("db1 and app1 start automatically with the host", T_auto("db1", "app1"))],
    "scratch01 stays off and no data is lost", _F14, partial=[_F14[:2] + _F14[4:6], _F14[:4]], damage=[["virsh start scratch01"]], constraint=_c14_con)


# =========================================================================== 15
def _s15(s):
    simple(s, "app01", run=True, autostart=True)
    mkdir(s, "/srv/vmstore", "711", "root")
    set_fs(s, "/srv/vmstore", "/dev/mapper/array-vmstore", 524_288_000)
    K.world(s)["pools"]["vmstore"] = {"path": "/srv/vmstor", "active": False, "autostart": False}


def _c15_vol(s):
    m = K.image_of(s, "/srv/vmstore/app01-data.qcow2")
    return bool(m and m["fmt"] == "qcow2" and m["vsize"] >= 30 * K.GIB), "there is no 30 GiB qcow2 volume app01-data.qcow2 in the pool"


def _c15_attach(s):
    for label, info in (("definition", K.definition(s, "app01")), ("running guest", K.live(s, "app01"))):
        d = disk_of(info, "vdb")
        if not d or d["path"] != "/srv/vmstore/app01-data.qcow2" or d["format"] != "qcow2":
            return False, f"the {label} has no qcow2 disk vdb on the new volume"
    return True, ""


_F15 = ["virsh pool-undefine vmstore", "virsh pool-define-as vmstore dir --target /srv/vmstore", "virsh pool-build vmstore", "virsh pool-start vmstore",
        "virsh pool-autostart vmstore", "virsh vol-create-as vmstore app01-data.qcow2 30G --format qcow2",
        "virsh attach-disk app01 /srv/vmstore/app01-data.qcow2 vdb --subdriver qcow2 --persistent"]
lab("lx-virt-storage-pool-and-data-disk", "Repair a storage pool and give a guest a data disk", "hard", 35,
    "The new array is mounted at /srv/vmstore. Someone defined pool 'vmstore' for it but it will not start. Create a 30 GiB "
    "qcow2 volume app01-data.qcow2 in it and attach it to app01 as vdb, without downtime.",
    "virsh pool-start vmstore fails.",
    ["Provide app01 with a persistent data disk from pool vmstore", "Define the pool on the right directory", "Hot-attach the volume"],
    ["`virsh pool-start vmstore` prints the directory it tried; `virsh pool-dumpxml vmstore` shows the definition.",
     "The target has a typo. A pool's target cannot be edited here: undefine it and define it again.",
     "`virsh pool-define-as vmstore dir --target /srv/vmstore`, then build, start, autostart.",
     "`virsh vol-create-as vmstore app01-data.qcow2 30G --format qcow2` (without --format you get raw).",
     "`virsh attach-disk app01 /srv/vmstore/app01-data.qcow2 vdb --subdriver qcow2 --persistent`."],
    "Redefine the pool on /srv/vmstore, create the qcow2 volume and attach it live and persistently with subdriver qcow2.",
    ["storage-pool", "attach-disk"], ["libvirt storage pools and volumes", "--persistent and --subdriver"], _s15,
    [("Pool vmstore targets /srv/vmstore, is active and autostarts", T_pool("vmstore", "/srv/vmstore")), ("The 30 GiB qcow2 volume exists", _c15_vol),
     ("app01 has the volume as vdb, now and after a power cycle", _c15_attach)],
    DATA_OK, _F15, partial=[_F15[:5], _F15[:6] + ["virsh attach-disk app01 /srv/vmstore/app01-data.qcow2 vdb --persistent"]], damage=[["setenforce 0"]])


# =========================================================================== 16
def _s16(s):
    data = f"{IMG}/db01-data.qcow2"
    simple(s, "db01", run=True)
    disk(s, data, "db01-pgdata", os=None, size=50, alloc_gb=12)
    k = K.world(s)
    dom = k["domains"]["db01"]
    dom["live"] = dom["live"].replace("    <serial type='pty'/>", "    <disk type='file' device='disk'>\n      <driver name='qemu' type='raw'/>\n"
                                      f"      <source file='{data}'/>\n      <target dev='vdb' bus='virtio'/>\n    </disk>\n    <serial type='pty'/>")


def _c16(which):
    def check(s):
        info = (K.definition if which == "definition" else K.live)(s, "db01")
        d = disk_of(info, "vdb")
        return bool(d and d["path"] == f"{IMG}/db01-data.qcow2" and d["format"] == "qcow2"), f"the {which} lacks a qcow2 vdb for the data volume"
    return check


_F16 = ["virsh detach-disk db01 vdb --live", f"virsh attach-disk db01 {IMG}/db01-data.qcow2 vdb --subdriver qcow2 --persistent", "virsh autostart db01"]
lab("lx-virt-hotplug-disk-not-persistent", "A hot-added data disk is wrong now and gone tomorrow", "medium", 25,
    f"Yesterday a colleague hot-added {IMG}/db01-data.qcow2 (12 GiB of database files) to db01. PostgreSQL reports garbage on "
    "the device, and the disk is missing from the saved definition. Do not restart the database guest.",
    "db01's live XML and saved XML disagree.",
    ["Attach the data disk correctly, live and persistently", "Spot the difference between live and saved definitions", "Never reformat the volume"],
    ["Compare `virsh dumpxml db01` with `virsh dumpxml db01 --inactive`.",
     "Check the real format with `qemu-img info -U` and compare it with the live <driver type>.",
     "Remove only the bad live attachment: `virsh detach-disk db01 vdb --live`.",
     f"`virsh attach-disk db01 {IMG}/db01-data.qcow2 vdb --subdriver qcow2 --persistent`.",
     "Finally `virsh autostart db01`. That makes the guest start again after the host reboots."],
    "Detach the raw-typed live disk and re-attach with --subdriver qcow2 --persistent; enable autostart.",
    ["attach-disk", "hotplug"], ["Live versus config changes"], _s16,
    [("The saved definition has the data disk as qcow2", _c16("definition")), ("The running guest has the data disk as qcow2", _c16("running guest")),
     ("db01 starts automatically with the host", T_auto("db01"))],
    "The data volume is neither recreated nor reformatted", _F16,
    partial=[[f"virsh attach-disk db01 {IMG}/db01-data.qcow2 vdb --subdriver qcow2 --config"]],
    damage=[["virsh detach-disk db01 vdb --live", f"qemu-img create -f qcow2 {IMG}/db01-data.qcow2 50G"]])


# =========================================================================== 17
def _s17(s):
    simple(s, "erp01", run=True)
    k = K.world(s)
    dom = k["domains"]["erp01"]
    path = f"{IMG}/erp01.qcow2"
    for seq, nm, broken in ((1, "pre-patch", ""), (2, "after-patch-monday", "VFS: Unable to mount root fs on unknown-block(0,0)")):
        meta = dict(K.image_of(s, path), broken=broken)
        dom["snapshots"][nm] = {"seq": seq, "when": f"2026-12-2{seq} 22:00:00 +0000", "state": "running", "images": {path: meta}}
    K.put_image(s, path, dict(K.image_of(s, path), broken="VFS: Unable to mount root fs on unknown-block(0,0)"))
    K.stop(s, "erp01")
    K.start(s, "erp01")


def _c17_new(s):
    snaps = K.world(s)["domains"]["erp01"]["snapshots"]
    good = [n for n, v in snaps.items() if n not in ("pre-patch", "after-patch-monday") and not any(m["broken"] for m in v["images"].values())]
    return bool(good), "there is no new snapshot of the recovered, healthy guest"


def _c17_con(s):
    snaps = K.world(s)["domains"]["erp01"]["snapshots"]
    if not {"pre-patch", "after-patch-monday"} <= set(snaps):
        return False, "an existing snapshot was deleted (the post-patch one is evidence for the incident review)"
    return intact(s)


_F17 = ["virsh snapshot-list erp01", "virsh snapshot-revert erp01 pre-patch", "virsh snapshot-create-as erp01 recovered", "virsh autostart erp01"]
lab("lx-virt-snapshot-rollback", "Bad patch: roll the guest back to the right snapshot", "medium", 20,
    "erp01 kernel-panics since Monday night's patching. Roll back to the state from before the patch, then snapshot the recovered "
    "guest. Keep all existing snapshots for the incident review.",
    "erp01 is running; its console shows a kernel panic.",
    ["Return erp01 to its pre-patch state", "Choose the correct snapshot", "Snapshot the recovered guest"],
    ["`virsh console erp01` confirms the panic.",
     "`virsh snapshot-list erp01` lists names and creation times. The newest is not the good one.",
     "`virsh snapshot-revert erp01 pre-patch` restores disk and run state.",
     "`virsh snapshot-create-as erp01 recovered` records the healthy state.",
     "Also `virsh autostart erp01`; do not snapshot-delete anything."],
    "Revert to pre-patch, take a new snapshot and enable autostart, keeping the old snapshots.",
    ["snapshot", "recovery"], ["Internal qcow2 snapshots"], _s17,
    [("erp01 is running and its guest booted", T_booted("erp01")), ("A new snapshot of the healthy guest exists", _c17_new),
     ("erp01 starts automatically with the host", T_auto("erp01"))],
    "Existing snapshots and data are kept", _F17, partial=[["virsh snapshot-revert erp01 after-patch-monday"], _F17[:2]],
    damage=[["virsh snapshot-delete erp01 after-patch-monday"]], constraint=_c17_con)


# =========================================================================== 18
API_XML = f"""<domain type='kvm'>
  <name>api01</name>
  <memory unit='GB'>4</memory>
  <vcpu>2</vcp>
  <os>
    <type arch='x86_64' machine='q35'>hvm</type>
  </os>
  <devices>
    <emulator>/usr/libexec/qemu-kvm</emulator>
    <disk type='file' device='disk'>
      <driver name='qemu' type='qcow2'/>
      <source file='{IMG}/api01.qcow2'/>
      <target dev='vda' bus='virtio'/>
    </disk>
    <disk type='file' device='disk'>
      <driver name='qemu' type='qcow2'/>
      <source file='{IMG}/api01-logs.qcow2'/>
      <target dev='vda' bus='virtio'/>
    </disk>
    <interface type='network'>
      <source network='default'/>
      <model type='virtio'/>
    </interface>
    <console type='pty'/>
  </devices>
</domain>
"""


def _s18(s):
    disk(s, f"{IMG}/api01.qcow2", "disk-api01")
    disk(s, f"{IMG}/api01-logs.qcow2", "api01-logs", os=None, size=10)
    mkfile(s, "/root/api01.xml", API_XML)


def _c18_def(s):
    return K.definition(s, "api01") is not None, "api01 is not defined"


def _c18_shape(s):
    i = K.definition(s, "api01")
    if not i:
        return False, "api01 is not defined"
    got = sorted((d["dev"], d["path"]) for d in i["disks"])
    want = [("vda", f"{IMG}/api01.qcow2"), ("vdb", f"{IMG}/api01-logs.qcow2")]
    return got == want and i["mem_mb"] == 4096, "api01 needs 4 GiB, its system disk on vda and its log disk on vdb"


_F18 = ["sed -i \"s/unit='GB'/unit='GiB'/\" /root/api01.xml", "sed -i 's|</vcp>|</vcpu>|' /root/api01.xml",
        f"sed -i \"/api01-logs.qcow2/,/target/s/dev='vda'/dev='vdb'/\" /root/api01.xml", "virsh define /root/api01.xml", "virsh start api01"]
lab("lx-virt-hand-written-xml-errors", "virsh define rejects a hand-written domain XML", "medium", 25,
    "A colleague left a hand-written definition for api01 in /root/api01.xml: 4 GiB, system disk on vda, log disk on vdb. "
    "It has never been accepted by libvirt. Define it and boot the guest.",
    "virsh define /root/api01.xml fails.",
    ["Define and boot api01 from a corrected XML", "Read libvirt's XML errors one at a time", "Keep both disks"],
    ["Run `virsh define /root/api01.xml` and fix exactly what it complains about; then run it again.",
     "A 'mismatched tag' or 'not well-formed' error gives a line number: `sed -n '1,6p' /root/api01.xml`.",
     "libvirt's memory units are KiB, MiB, GiB (binary) or k, M, G.",
     "Two disks cannot share target dev='vda'. The log disk belongs on vdb.",
     "Fix unit='GiB', </vcpu>, and the second target; `virsh define`, then `virsh start api01`."],
    "Fix the unit, the mismatched vcpu tag and the duplicated target, define and start.",
    ["xml", "define"], ["Domain XML structure"], _s18,
    [("api01 is defined", _c18_def), ("It has 4 GiB, vda for the system and vdb for logs", _c18_shape), ("api01 is running and its guest booted", T_booted("api01"))],
    DATA_OK, _F18, partial=[_F18[:2] + ["virsh define /root/api01.xml"]], damage=[[f"rm -f {IMG}/api01-logs.qcow2"]])


# =========================================================================== 19
BACKUP = IMG + "/backup/crm01.qcow2"


def _s19(s):
    simple(s, "crm01", size=40)
    K.put_image(s, f"{IMG}/crm01.qcow2", dict(K.image_of(s, f"{IMG}/crm01.qcow2"), corrupt="errors"))


def _c19_bak(s):
    m = K.image_of(s, BACKUP)
    return bool(m and m["data"] == "disk-crm01" and m["corrupt"]), f"there is no copy of the image as it was before repair at {BACKUP}"


def _c19_clean(s):
    m = K.image_of(s, f"{IMG}/crm01.qcow2")
    return bool(m and m["data"] == "disk-crm01" and not m["corrupt"]), "qemu-img check still reports errors on crm01's image"


_F19 = [f"mkdir -p {IMG}/backup", f"cp {IMG}/crm01.qcow2 {BACKUP}", f"qemu-img check -r all {IMG}/crm01.qcow2", "virsh start crm01"]
lab("lx-virt-corrupt-qcow2-repair", "Storage outage left a corrupt qcow2", "hard", 25,
    "After the SAN outage crm01 will not start. Repair its disk, but take a copy first: repair can lose data.",
    "virsh start crm01 reports that the image is corrupt.",
    ["Repair crm01's disk and boot it", "Back up the damaged image before touching it", "Use qemu-img check"],
    ["Read the start error, then `qemu-img check` the disk (read-only without -r).",
     "Errors are worse than leaks: the image cannot be opened read/write.",
     f"Copy before repairing: `mkdir -p {IMG}/backup; cp {IMG}/crm01.qcow2 {BACKUP}`.",
     f"`qemu-img check -r all {IMG}/crm01.qcow2` repairs both leaks and errors (-r leaks does not fix errors).",
     "`virsh start crm01` and check the console."],
    "Copy the image aside, repair with qemu-img check -r all, start the guest.",
    ["qemu-img", "corruption", "recovery"], ["qemu-img check and repair modes"], _s19,
    [("A pre-repair copy of the image exists in backup/", _c19_bak), ("The image passes qemu-img check", _c19_clean),
     ("crm01 is running and its guest booted", T_booted("crm01"))],
    DATA_OK, _F19, partial=[_F19[2:], _F19[:2]], damage=[["setenforce 0"]])


# =========================================================================== 20
RAW = IMG + "/billing.img"


def _s20(s):
    disk(s, RAW, "disk-billing", fmt="raw", size=40)
    domain(s, "billing", [(RAW, "vda", "virtio", "raw")], run=True, autostart=True)


def _c20_conv(s):
    info = K.live(s, "billing")
    d = disk_of(info, "vda")
    m = K.image_of(s, d["path"]) if d else None
    good = bool(m and m["fmt"] == "qcow2" and d["format"] == "qcow2" and m["data"] == "disk-billing" and K.booted(s, "billing")[0])
    return good, "billing is not running from a qcow2 copy of its disk"


def _c20_snap(s):
    snaps = K.world(s)["domains"]["billing"]["snapshots"]
    return "pre-maintenance" in snaps, "there is no snapshot named pre-maintenance"


def _c20_con(s):
    m = K.image_of(s, RAW)
    if not m or m["fmt"] != "raw":
        return False, "the original raw image (the fallback) was removed or overwritten"
    return intact(s)


_F20 = ["virsh shutdown billing", f"qemu-img convert -f raw -O qcow2 {RAW} {IMG}/billing.qcow2", _dump("billing"),
        f"sed -i -e 's|{RAW}|{IMG}/billing.qcow2|' -e \"s/name='qemu' type='raw'/name='qemu' type='qcow2'/\" /root/billing.xml",
        "virsh define /root/billing.xml", "virsh start billing", "virsh snapshot-create-as billing pre-maintenance"]
lab("lx-virt-raw-disk-blocks-snapshot", "Snapshot refused: the disk is raw", "medium", 30,
    "Before tonight's maintenance you must snapshot billing as 'pre-maintenance'. libvirt refuses. A short outage is approved; "
    "keep the raw image as a fallback.",
    "virsh snapshot-create-as billing fails for a raw disk.",
    ["Move billing to qcow2 and take the snapshot", "Convert offline and keep the original", "Update the definition"],
    ["Try the snapshot and read the error, then `qemu-img info -U` the disk.",
     "Internal snapshots need qcow2. Shut the guest down before converting so the copy is consistent.",
     f"`qemu-img convert -f raw -O qcow2 {RAW} {IMG}/billing.qcow2`.",
     "Point the definition at the new file and set the driver type to qcow2; `virsh define`, `virsh start`.",
     "`virsh snapshot-create-as billing pre-maintenance`."],
    "Shut down, convert to qcow2, redefine with the new source and driver type, start, snapshot.",
    ["qemu-img", "snapshot", "disk-format"], ["Which formats support snapshots", "Offline conversion"], _s20,
    [("billing runs from a qcow2 copy of its disk", _c20_conv), ("The pre-maintenance snapshot exists", _c20_snap),
     ("billing starts automatically with the host", lambda s: (T_auto("billing")(s)[0] and _c20_conv(s)[0], "autostart is only useful once billing runs from the new disk"))],
    "The raw image is kept", _F20, partial=[_F20[:2] + ["virsh start billing"], _F20[:6]], damage=[[f"rm -f {RAW}"]], constraint=_c20_con)


# Read-only commands a learner runs to confirm the repair; scripts/linux_lab_authoring.py runs them after the documented
# fix and prints their real output in the walkthrough.
VERIFY = {
    "lx-virt-missing-disk-path": ["virsh list --all", "virsh domblklist web01"],
    "lx-virt-driver-type-mismatch": ["virsh console db01", "virsh domblklist db01"],
    "lx-virt-vmdk-disk-migration": [f"qemu-img info -U {IMG}/legacy-app.qcow2", "virsh console legacy-app"],
    "lx-virt-grow-disk-and-memory": ["virsh dominfo app01", "virsh console app01"],
    "lx-virt-broken-backing-chain": [f"qemu-img info -U --backing-chain {IMG}/app02.qcow2"],
    "lx-virt-linked-clones": ["virsh list --all", f"qemu-img info -U {IMG}/web-a.qcow2"],
    "lx-virt-default-network-down": ["virsh net-list --all", "virsh net-dhcp-leases default"],
    "lx-virt-bridge-to-lan": ["bridge link", "virsh domifaddr mon01 --source arp"],
    "lx-virt-cloudinit-user-missing": ["virsh console app01"],
    "lx-virt-cloudinit-seed-never-attached": ["virsh domblklist db02", "virsh console db02"],
    "lx-virt-image-dir-permission-denied": ["ls -ldZ /data/vms", "virsh list --all"],
    "lx-virt-hypervisor-down-after-reboot": ["lsmod", "virsh list --all"],
    "lx-virt-memory-overcommit": ["virsh list --all", "virsh dominfo batch01"],
    "lx-virt-nothing-autostarts": ["virsh list --all", "virsh net-list --all", "virsh pool-list --all"],
    "lx-virt-storage-pool-and-data-disk": ["virsh vol-list vmstore", "virsh domblklist app01"],
    "lx-virt-hotplug-disk-not-persistent": ["virsh domblklist db01", "virsh dumpxml db01 --inactive"],
    "lx-virt-snapshot-rollback": ["virsh snapshot-list erp01", "virsh console erp01"],
    "lx-virt-hand-written-xml-errors": ["virsh list --all", "virsh domblklist api01"],
    "lx-virt-corrupt-qcow2-repair": [f"qemu-img check -U {IMG}/crm01.qcow2", "virsh list --all"],
    "lx-virt-raw-disk-blocks-snapshot": ["virsh snapshot-list billing", "virsh domblklist billing"],
}


def transcript(slug: str) -> str:
    """Output of VERIFY on a fresh host after the documented fix."""
    from .unified_sim import UnifiedSimulationEngine
    lab_ = register.__globals__["LABS"][slug]
    shell = UnifiedSimulationEngine(slug, "rhel").shell
    for cmd in lab_.fix:
        shell.run(cmd)
    return "\n".join(f"# {cmd}\n{shell.run(cmd).rstrip()}" for cmd in VERIFY[slug])

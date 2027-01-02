"""Loaded kernel modules: modprobe/rmmod change the list, /etc/modules-load.d decides what is back after a reboot."""
from __future__ import annotations

from . import svc_runtime
from .lw_core import CmdOut

# name -> (size, users, description)
BASE = {"xfs": (2166784, 1, "SGI XFS with ACLs, security attributes, scrub, quota, no debug enabled"),
        "vmw_vsock_vmci_transport": (32768, 1, "VMware transport for Virtual Sockets"),
        "vmw_vmci": (90112, 2, "VMware Virtual Machine Communication Interface."),
        "ext4": (962560, 0, "Fourth Extended Filesystem"), "nf_conntrack": (188416, 1, "Connection tracking"),
        "overlay": (172032, 0, "Overlay filesystem")}
AVAILABLE = {"br_netfilter": (32768, "Linux ethernet netfilter firewall bridge"), "bridge": (405504, "802.1d Ethernet bridge"),
             "dm_multipath": (45056, "device-mapper multipath target"), "bonding": (237568, "Ethernet Channel Bonding Driver"),
             "8021q": (49152, "802.1Q VLAN Support"), "ip_vs": (237568, "IP Virtual Server"), "nbd": (65536, "Network Block Device"),
             "kvm": (1138688, "Kernel-based Virtual Machine"), "kvm_intel": (409600, "KVM support for Intel processors"),
             "vhost_net": (36864, "Host kernel accelerator for virtio net"), "tun": (61440, "Universal TUN/TAP device driver"),
             "vfio_pci": (16384, "VFIO PCI"), "sg": (40960, "SCSI generic (sg) driver"), "loop": (32768, "Loopback block device"),
             "usb_storage": (81920, "USB Mass Storage driver for Linux"), "cifs": (1839104, "VFS to access SMB3 servers"),
             "nfs": (577536, "The NFS filesystem"), "nfsd": (880640, "In-kernel NFS server"), "ipmi_si": (86016, "IPMI system interface"),
             "ipmi_devintf": (20480, "Linux device interface for IPMI"), "softdog": (16384, "Software Watchdog Device Driver"),
             "tcp_bbr": (20480, "TCP BBR (Bottleneck Bandwidth and RTT)"), "dummy": (16384, "Dummy network device")}


def _norm(name: str) -> str:
    return name.replace("-", "_").removesuffix(".ko")


def boot_list(state) -> list[str]:
    names = list(BASE)
    for path in ["/etc/modules", *sorted(p for p in state.vfs if p.startswith("/etc/modules-load.d/") and p.endswith(".conf"))]:
        for line in (state.read_file(path) or "").splitlines():
            name = _norm(line.strip())
            if name and not name.startswith(("#", ";")) and name in AVAILABLE and name not in names:
                names.append(name)
    return names


def loaded(state) -> list[str]:
    data = svc_runtime.rt(state)
    if "modules" not in data:
        data["modules"] = boot_list(state)
    return data["modules"]


def _info(name: str) -> tuple[int, int, str] | None:
    if name in BASE:
        return BASE[name]
    return (AVAILABLE[name][0], 0, AVAILABLE[name][1]) if name in AVAILABLE else None


def lsmod(state) -> CmdOut:
    rows = [f"{'Module':<24}{'Size':>7}  Used by"]
    for name in loaded(state):
        size, users, _d = _info(name) or (16384, 0, "")
        rows.append(f"{name:<23}{size:>8}  {users}")
    return CmdOut("\n".join(rows), 0)


def run(state, parts: list[str]) -> CmdOut:
    cmd = parts[0]
    flags = [a for a in parts[1:] if a.startswith("-")]
    names = [_norm(a) for a in parts[1:] if not a.startswith("-")]
    if not names:
        return CmdOut(f"{cmd}: ERROR: missing parameters. See -h.", 1)
    name = names[0]
    current = loaded(state)
    if cmd == "modinfo":
        info = _info(name)
        if not info:
            return CmdOut(f"modinfo: ERROR: Module {name} not found.", 1)
        return CmdOut(f"filename:       /lib/modules/{state.kernel}/kernel/{name}.ko.xz\ndescription:    {info[2]}\n"
                      f"license:        GPL\nname:           {name}\nvermagic:       {state.kernel} SMP preempt mod_unload modversions", 0)
    if state.current_user != "root":
        return CmdOut(f"{cmd}: ERROR: could not {'remove' if cmd == 'rmmod' or '-r' in flags else 'insert'} '{name}': "
                      "Operation not permitted", 1)
    if cmd == "rmmod" or "-r" in flags or "--remove" in flags:
        if name not in current:
            return CmdOut(f"rmmod: ERROR: Module {name} is not currently loaded", 1) if cmd == "rmmod" else CmdOut("", 0)
        if BASE.get(name, (0, 0, ""))[1]:
            return CmdOut(f"{cmd}: ERROR: Module {name} is in use", 1)
        current.remove(name)
        return CmdOut("", 0)
    if _info(name) is None:
        return CmdOut(f"modprobe: FATAL: Module {name} not found in directory /lib/modules/{state.kernel}", 1)
    if name not in current:
        current.append(name)
    return CmdOut("", 0)

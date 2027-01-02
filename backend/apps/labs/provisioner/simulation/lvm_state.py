"""Simulated LVM2 physical volumes, volume groups, logical volumes."""

from __future__ import annotations

from dataclasses import dataclass, field


# What the kernel and systemd mount on a RHEL 9 guest before any disk file system.
PSEUDO_MOUNTS = (
    "sysfs on /sys type sysfs (rw,nosuid,nodev,noexec,relatime,seclabel)",
    "proc on /proc type proc (rw,nosuid,nodev,noexec,relatime)",
    "devtmpfs on /dev type devtmpfs (rw,nosuid,seclabel,size=4096k,nr_inodes=203101,mode=755,inode64)",
    "securityfs on /sys/kernel/security type securityfs (rw,nosuid,nodev,noexec,relatime)",
    "tmpfs on /dev/shm type tmpfs (rw,nosuid,nodev,seclabel,inode64)",
    "devpts on /dev/pts type devpts (rw,nosuid,noexec,relatime,seclabel,gid=5,mode=620,ptmxmode=000)",
    "tmpfs on /run type tmpfs (rw,nosuid,nodev,seclabel,size=1631176k,nr_inodes=819200,mode=755,inode64)",
    "cgroup2 on /sys/fs/cgroup type cgroup2 (rw,nosuid,nodev,noexec,relatime,seclabel,nsdelegate,memory_recursiveprot)",
    "pstore on /sys/fs/pstore type pstore (rw,nosuid,nodev,noexec,relatime,seclabel)",
    "bpf on /sys/fs/bpf type bpf (rw,nosuid,nodev,noexec,relatime,mode=700)",
    "selinuxfs on /sys/fs/selinux type selinuxfs (rw,nosuid,noexec,relatime)",
    "configfs on /sys/kernel/config type configfs (rw,nosuid,nodev,noexec,relatime)",
    "debugfs on /sys/kernel/debug type debugfs (rw,nosuid,nodev,noexec,relatime,seclabel)",
    "mqueue on /dev/mqueue type mqueue (rw,nosuid,nodev,noexec,relatime,seclabel)",
    "hugetlbfs on /dev/hugepages type hugetlbfs (rw,relatime,seclabel,pagesize=2M)",
)


@dataclass
class SimPV:
    device: str
    vg: str = ""
    size: str = "50.00g"
    free: str = "50.00g"


@dataclass
class SimVG:
    name: str
    size: str = "50.00g"
    free: str = "10.00g"
    pvs: list[str] = field(default_factory=list)


@dataclass
class SimLV:
    name: str
    vg: str
    size: str = "40.00g"
    mount: str = ""
    lv_path: str = ""


class LVMState:
    def __init__(self) -> None:
        self.pvs: dict[str, SimPV] = {
            "/dev/sda2": SimPV("/dev/sda2", "rhel", "48.00g", "0"),
            "/dev/sdb": SimPV("/dev/sdb", "", "50.00g", "50.00g"),
        }
        self.vgs: dict[str, SimVG] = {
            "rhel": SimVG("rhel", "48.00g", "8.00g", ["/dev/sda2"]),
        }
        self.lvs: dict[str, SimLV] = {
            "rhel/root": SimLV("root", "rhel", "32.00g", "/", "/dev/mapper/rhel-root"),
            "rhel/swap": SimLV("swap", "rhel", "8.00g", "[SWAP]", "/dev/mapper/rhel-swap"),
        }
        # Override root filesystem Use% for disk-pressure scenarios (default healthy).
        self.root_used_pct: float = 17.0

    def set_root_used_pct(self, pct: float) -> None:
        self.root_used_pct = max(0.0, min(99.0, float(pct)))

    def provision_disk(self, device: str) -> None:
        """Attach a disk that was provisioned via Jira @storage team."""
        if device not in self.pvs:
            self.pvs[device] = SimPV(device, "", "50.00g", "50.00g")

    def pvcreate(self, device: str) -> tuple[bool, str]:
        if device not in self.pvs:
            self.pvs[device] = SimPV(device, "", "50.00g", "50.00g")
        elif self.pvs[device].vg:
            return False, f"  Can't initialize physical volume \"{device}\" of volume group \"{self.pvs[device].vg}\""
        return True, f"  Physical volume \"{device}\" successfully created."

    def vgextend(self, vg: str, pv: str) -> tuple[bool, str]:
        if vg not in self.vgs:
            return False, f"  Volume group \"{vg}\" not found"
        if pv not in self.pvs:
            return False, f"  Device {pv} not found"
        self.pvs[pv].vg = vg
        self.vgs[vg].pvs.append(pv)
        self.vgs[vg].free = "58.00g"
        self.vgs[vg].size = "98.00g"
        return True, f"  Volume group \"{vg}\" successfully extended"

    def lvcreate(self, name: str, vg: str, size: str) -> tuple[bool, str]:
        if vg not in self.vgs:
            return False, f"  Volume group \"{vg}\" not found"
        key = f"{vg}/{name}"
        if key in self.lvs:
            return False, f"  Logical Volume \"{name}\" already exists in volume group \"{vg}\"."
        size_norm = (size or "1g").lower().replace("g", ".00g") if "." not in (size or "") else size
        lv_path = f"/dev/mapper/{vg}-{name}"
        self.lvs[key] = SimLV(name, vg, size_norm, "", lv_path)
        # Reduce VG free space.
        free_kb = self._size_to_kb(self.vgs[vg].free)
        used_kb = self._size_to_kb(size_norm)
        new_free = max(0, free_kb - used_kb)
        self.vgs[vg].free = f"{new_free / (1024 * 1024):.2f}g"
        return True, f"  Logical volume \"{name}\" created."

    def lvextend(self, lv_path: str, size: str) -> tuple[bool, str]:
        key = lv_path.replace("/dev/mapper/", "").replace("/", "/")
        if key not in self.lvs and lv_path not in self.lvs:
            for k, lv in self.lvs.items():
                if lv.lv_path == lv_path or k.endswith(lv_path.split("/")[-1]):
                    key = k
                    break
        lv = self.lvs.get(key)
        if not lv:
            return False, f"  Logical volume {lv_path} not found"
        vg = self.vgs.get(lv.vg)
        free_kb = self._size_to_kb(vg.free) if vg else 0
        if size and "%" in size:
            # +100%FREE / 100%FREE consume the VG's free extents. With no free
            # space (no new PV added to the VG) the extend cannot grow — this is
            # the fail-closed gate for the cross-tech "extend after adding a disk"
            # scenarios: lvextend only succeeds once vgextend added the new PV.
            if free_kb <= 0:
                return False, (
                    f"  Insufficient free space: 0 extents free in volume group {lv.vg}. "
                    f"Add a physical volume (pvcreate + vgextend) first."
                )
            lv.size = f"{(self._size_to_kb(lv.size) + free_kb) // (1024 * 1024)}.00g"
            if vg:
                vg.free = "0"
        elif size and size.startswith("+"):
            add_kb = self._size_to_kb(size[1:])
            if free_kb < add_kb:
                return False, (
                    f"  Insufficient free space ({add_kb // (1024 * 1024)} extents required) "
                    f"in volume group {lv.vg}. Add a physical volume first."
                )
            lv.size = f"{(self._size_to_kb(lv.size) + add_kb) // (1024 * 1024)}.00g"
            if vg:
                vg.free = f"{max(0, free_kb - add_kb) / (1024 * 1024):.2f}g"
        elif size:
            lv.size = size.replace("+", "").replace("L", "g")
        return True, f"  Logical volume {lv.lv_path} successfully resized."

    def format_pvs(self, shown: set[str] | None = None) -> str:
        lines = ["  PV         VG   Fmt  Attr PSize   PFree"]
        for pv in self.pvs.values():
            if shown is not None and pv.device not in shown:
                continue
            lines.append(f"  {pv.device:<10} {pv.vg or '---':<4} lvm2 --- {pv.size:>6} {pv.free:>6}")
        return "\n".join(lines)

    def format_vgs(self) -> str:
        lines = ["  VG   #PV #LV #SN Attr   VSize  VFree"]
        for vg in self.vgs.values():
            lines.append(f"  {vg.name:<4} {len(vg.pvs):>2} {sum(1 for l in self.lvs.values() if l.vg == vg.name):>2}   0 wz--n- {vg.size:>5} {vg.free:>5}")
        return "\n".join(lines)

    def format_lvs(self) -> str:
        lines = ["  LV   VG   Attr       LSize  Pool Origin Data%  Meta%  Move Log Cpy%Sync Convert"]
        for key, lv in self.lvs.items():
            lines.append(f"  {lv.name:<4} {lv.vg:<4} -wi-ao---- {lv.size:>5}                                                     ")
        return "\n".join(lines)

    def format_df(self) -> str:
        lines = ["Filesystem                        1K-blocks    Used Available Use% Mounted on"]
        seen = set()
        pct = getattr(self, "root_used_pct", 17.0) or 17.0
        for lv in self.lvs.values():
            if not lv.mount or lv.mount == "[SWAP]":
                continue
            path = lv.lv_path or f"/dev/mapper/{lv.vg}-{lv.name}"
            size_k = self._size_to_kb(lv.size)
            use_pct = pct if lv.mount == "/" else 17.0
            used = int(size_k * (use_pct / 100.0))
            avail = max(0, size_k - used)
            lines.append(
                f"{path:<32} {size_k:>10} {used:>8} {avail:>10}  {int(use_pct)}% {lv.mount}"
            )
            seen.add(lv.mount)
        if "/" not in seen:
            size_k = 52428800
            used = int(size_k * (pct / 100.0))
            avail = max(0, size_k - used)
            lines.append(
                f"/dev/mapper/rhel-root              {size_k:>10} {used:>8} {avail:>10}  {int(pct)}% /"
            )
        if "/boot" not in seen:
            lines.append(f"{'/dev/sda1':<32} {1038336:>10} {251904:>8} {786432:>10}  25% /boot")
        lines.append("tmpfs                              4026532       0   4026532   0% /dev/shm")
        return "\n".join(lines)

    def format_mount(self) -> str:
        lines = list(PSEUDO_MOUNTS)
        for lv in self.lvs.values():
            if lv.mount and lv.mount != "[SWAP]":
                path = lv.lv_path or f"/dev/mapper/{lv.vg}-{lv.name}"
                lines.append(f"{path} on {lv.mount} type xfs (rw,relatime)")
        if len(lines) == len(PSEUDO_MOUNTS):
            lines.append("/dev/mapper/rhel-root on / type xfs (rw,relatime)")
        lines.append("/dev/sda2 on /boot type xfs (rw,relatime)")
        return "\n".join(lines)

    def format_fdisk(self) -> str:
        lines = [
            "Disk /dev/sda: 50 GiB",
            "Device     Boot   Start       End   Sectors Size Id Type",
            "/dev/sda1  *       2048   2099199   2097152   1G 83 Linux",
            "/dev/sda2       2099200 104857599 102758400  49G 8e Linux LVM",
        ]
        for dev, pv in self.pvs.items():
            if dev.startswith("/dev/sd") and dev not in ("/dev/sda1", "/dev/sda2"):
                lines.append(f"{dev:<10}        2048 104857566 104855519   50G 83 Linux")
        return "\n".join(lines)

    @staticmethod
    def _size_to_kb(size: str) -> int:
        s = (size or "").lower().replace(" ", "").rstrip("ib")
        if not s:
            return 41943040  # default 40g when truly unspecified
        if s.endswith("g"):
            return int(float(s[:-1]) * 1024 * 1024)
        if s.endswith("m"):
            return int(float(s[:-1]) * 1024)
        if s.endswith("t"):
            return int(float(s[:-1]) * 1024 * 1024 * 1024)
        if s.endswith("k"):
            return int(float(s[:-1]))
        # A bare number (e.g. "0", "58.00") is treated as gigabytes — this is how
        # VG/LV free/size values are stored throughout the sim.
        try:
            return int(float(s) * 1024 * 1024)
        except ValueError:
            return 41943040

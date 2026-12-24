"""Terminal labs whose written ``solution.commands_run`` only says "bash check.sh": the lines a learner types by
following the lab's own objectives and hints. A VMware step is done through the same engine the VMware console uses."""
from __future__ import annotations

FSTAB = "echo '{src} {mnt} {fs} {opts} 0 0' >> /etc/fstab"
RESCAN = 'echo "- - -" > /sys/class/scsi_host/host0/scan'


def _mount(dev: str, mnt: str = "/data", fs: str = "xfs") -> list[str]:
    return [f"mkdir -p {mnt}", f"mount {dev} {mnt}", FSTAB.format(src=dev, mnt=mnt, fs=fs, opts="defaults")]


def _fdisk(dev: str, *keys: str) -> list[str]:
    return [f"printf '{'\\n'.join(keys)}\\n' | fdisk {dev}"]


def _vmware(sid, action: str, vm_name: str = "web-prod-01", **payload) -> None:
    from apps.vmware_sim import engine
    state = engine.get_state(sid)["inventory"]
    vm = next(v for v in state["vms"] if v["name"] == vm_name)
    res = engine.apply_action(sid, action, {"vm_id": vm["id"], **payload})
    if not res.get("ok"):
        raise RuntimeError(f"VMware {action} failed: {res}")


def _add_disk(sid):
    _vmware(sid, "add_disk", size_gb=50, datastore_id="ds-01")


GROW = ["pvcreate /dev/sdc", "vgextend vgdata /dev/sdc", "lvextend -r -l +100%FREE /dev/vgdata/lvdata"]

LINES: dict[str, list[str]] = {
    "linux-fstab-mount-by-uuid-mkfs-mount": [
        "mkfs.xfs /dev/sdc", "blkid /dev/sdc", "mkdir -p /data",
        "echo \"UUID=$(blkid -s UUID -o value /dev/sdc) /data xfs defaults 0 0\" >> /etc/fstab", "mount -a", "findmnt /data"],
    "linux-parted-gpt-mkfs-mount": [
        "parted /dev/sdc --script mklabel gpt", "parted /dev/sdc --script mkpart primary xfs 0% 100%", "mkfs.xfs /dev/sdc1",
        *_mount("/dev/sdc1")],
    "linux-fdisk-partition-mkfs-mount": [
        "lsblk", "fdisk -l /dev/sdc", *_fdisk("/dev/sdc", "n", "p", "", "", "", "w"), "mkfs.xfs /dev/sdc1", *_mount("/dev/sdc1")],
    "linux-fdisk-corrupt-partition-table-disk-missing-rescan-recovery": [
        "fdisk -l /dev/sdc", *_fdisk("/dev/sdc", "n", "p", "", "", "", "w"), "mkfs.xfs -f /dev/sdc1",
        "sed -i '/\\/data/d' /etc/fstab", *_mount("/dev/sdc1"), "logger 'recovered partition table on /dev/sdc'"],
    "linux-fdisk-swap-partition-mkswap-swapon": [
        *_fdisk("/dev/sdc", "n", "p", "", "", "", "t", "82", "w"), "mkswap /dev/sdc1", "swapon /dev/sdc1", "swapon --show",
        FSTAB.format(src="/dev/sdc1", mnt="none", fs="swap", opts="sw")],
    "linux-swap-not-active": [
        "mkswap /dev/sdc", "swapon /dev/sdc", "swapon --show", FSTAB.format(src="/dev/sdc", mnt="none", fs="swap", opts="sw")],
    "linux-lvm-create-mount": [
        "pvcreate /dev/sdc", "vgcreate vgdata /dev/sdc", "lvcreate -L 10G -n lvdata vgdata", "mkfs.xfs /dev/vgdata/lvdata",
        *_mount("/dev/vgdata/lvdata")],
    "linux-fdisk-two-part-lvm-create-mount-and-fs": [
        *_fdisk("/dev/sdc", "n", "p", "1", "", "+20G", "n", "p", "2", "", "", "w"), "pvcreate /dev/sdc1", "vgcreate vgdata /dev/sdc1",
        "lvcreate -L 15G -n lvdata vgdata", "mkfs.xfs /dev/vgdata/lvdata", *_mount("/dev/vgdata/lvdata"),
        "mkfs.ext4 /dev/sdc2", *_mount("/dev/sdc2", "/mnt/data2", "ext4")],
    "linux-disk-missing-rescan-fs": [RESCAN, "lsblk", "mkfs.xfs /dev/sdc", *_mount("/dev/sdc")],
    "linux-sysctl-ip-forward": [
        "sysctl -w net.ipv4.ip_forward=1", "echo 'net.ipv4.ip_forward = 1' > /etc/sysctl.d/99-ipforward.conf",
        "cat /etc/sysctl.d/99-ipforward.conf"],
    "linux-default-gateway-missing": [
        "ip route", "ip route add default via 10.0.0.1 dev eth0", "echo 'GATEWAY=10.0.0.1' >> /etc/sysconfig/network", "ip route"],
    "linux-rhel-gpu-fallen-off-lab": ["nvidia-smi", "dmesg | grep -i xid", "modprobe -r nvidia", "modprobe nvidia", "nvidia-smi"],
    "redis-bind-wrong": [
        "systemctl status redis --no-pager", "journalctl -u redis -n 20 --no-pager",
        "sed -i 's/^bind .*/bind 127.0.0.1/' /etc/redis/redis.conf", "systemctl restart redis", "redis-cli ping"],
}

# Labs that start with a step in the VMware console.
VMWARE: dict[str, tuple] = {
    "linux-lvm-extend-vmware-disk-rescan": (_add_disk, [RESCAN, *GROW, "df -h /data"]),
    "linux-lvm-extend-vmware-disk-reboot": (_add_disk, [RESCAN, "reboot", "", "root", "redhat", *GROW, "df -h /data"]),
    "linux-datastore-full-add-disk-vmware": (_add_disk, [RESCAN, *GROW, "df -h /data"]),
    "linux-nic-add-vmware-rescan": (
        lambda sid: _vmware(sid, "add_nic"),
        ["echo 1 > /sys/bus/pci/rescan", "ip link show", "ip addr add 10.0.0.30/24 dev eth1", "ip link set eth1 up", "ip addr"]),
}


def _power_on(name):
    return lambda sid: _vmware(sid, "power_on", name)


VMWARE.update({
    "k8s-drain-node-poweroff-vmware": (_power_on("k8s-worker-2"), [
        "kubectl get nodes", "kubectl drain worker-1 --ignore-daemonsets", "kubectl get pods -o wide"]),
    "k8s-hpa-needs-new-node-vmware": (_power_on("k8s-worker-2"), ["kubectl get nodes", "kubectl get hpa", "kubectl get pods"]),
    "k8s-node-notready-vmware-reset": (lambda sid: _vmware(sid, "reboot", "k8s-worker-1"), ["kubectl get nodes", "kubectl get pods"]),
})

LINES.update({
    "broken-nginx": [
        "nginx -t", "sed -i 's/listn/listen/' /etc/nginx/sites-enabled/default", "nginx -t", "systemctl enable --now nginx",
        "curl -I http://localhost"],
    "academy-linux-001-learn-users-groups": ["getent passwd", "useradd appuser", "getent passwd appuser"],
    "sim-nvidia-driver-missing": ["nvidia-smi", "lsmod | grep nvidia", "dnf install -y nvidia-driver", "modprobe nvidia", "nvidia-smi"],
    "install-nvidia-driver-do": ["nvidia-smi", "lsmod | grep nvidia", "dnf install -y nvidia-driver", "modprobe nvidia", "nvidia-smi"],
})

# Graded only by a FIXED-OK line in a config file: there is no state to check, so these prove the path and not a repair.
MARKER_ONLY = [
    "create-flask-app-do", "sim-python-circular-import", "sim-python-django-migration", "sim-python-env-missing",
    "sim-python-flask-500", "sim-python-memory-leak", "sim-python-pip-missing", "sim-python-syntax-error", "sim-python-venv-broken",
]
LINES.update({slug: [f"echo FIXED-OK >> /opt/fixitlab/academy/{slug}.conf"] for slug in MARKER_ONLY})


def lines_for(slug: str):
    """The recipe for one lab: a list of lines, or a callable(sid) returning it after the console step."""
    if slug in LINES:
        return LINES[slug]
    step, lines = VMWARE[slug]

    def build(sid):
        step(sid)
        return lines

    return build

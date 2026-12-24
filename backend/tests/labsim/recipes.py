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

# The Python project labs are repaired for real and graded by running the project.
_FLASK_APP = ("cat > app.py <<'EOF'\nfrom flask import Flask\napp = Flask(__name__)\n\n@app.route('/')\ndef index():\n"
              "    return 'hello'\nEOF")
LINES.update({
    "sim-python-syntax-error": ["python3 main.py", "sed -i 's/def total(prices)$/def total(prices):/' main.py", "python3 main.py"],
    "sim-python-pip-missing": ["pip install -r requirements.txt", "python3 main.py"],
    "sim-python-env-missing": ["export APP_API_KEY=$(cat /etc/app/api.key)", "python3 main.py"],
    "sim-python-circular-import": [
        "sed -i 's/^from orders import TAX_RATE/TAX_RATE = 0.2/' billing.py", "sed -i 's/^TAX_RATE = 0.2$//' orders.py",
        "python3 main.py"],
    "sim-python-flask-500": [
        "sed -i 's/    user = USERS\\[user_id\\]/    user = USERS.get(user_id) or abort(404)/' app.py",
        """sed -i 's/email=user\\["contact"\\]\\["email"\\]/email=user.get("contact", {}).get("email")/' app.py""",
        "python3 app.py &", "curl -i http://localhost:5000/users/2"],
    "sim-python-memory-leak": ["sed -i 's/_history.append(payload)/pass/' app.py", "python3 app.py"],
    "sim-python-venv-broken": ["rm -rf .venv", "python3 -m venv .venv", ".venv/bin/pip install -r requirements.txt",
                               ".venv/bin/python main.py"],
    "sim-python-django-migration": ["python3 manage.py makemigrations", "python3 manage.py migrate", "python3 report.py"],
    "create-flask-app-do": ["pip install flask", _FLASK_APP, "flask --app app run &", "curl http://localhost:5000/"],
})
MARKER_ONLY: list[str] = []


def lines_for(slug: str):
    """The recipe for one lab: a list of lines, or a callable(sid) returning it after the console step."""
    if slug in LINES:
        return LINES[slug]
    step, lines = VMWARE[slug]

    def build(sid):
        step(sid)
        return lines

    return build

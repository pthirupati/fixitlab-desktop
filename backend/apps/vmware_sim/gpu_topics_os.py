"""PXE provisioning, LXD and KVM topic faults."""
from .gpu_topics_dsl import act, bios, conf, fault, svc, tool

D = "/etc/dnsmasq.d/pxe.conf"


def pxe(key, title, symptom, name, bad, good, sep="=", path=D, service="dnsmasq", fatal=False, log="", **kw):
    fault(key, "pxe", title, symptom, svc(service, path, name, bad, good, sep=sep, fatal=fatal, log=log or ""),
          look=f"journalctl -u {service}; cat {path}", verify=f"systemctl status {service}", **kw)


pxe("pxe-uefi-bootfile", "UEFI clients get the legacy boot file", "UEFI servers download pxelinux.0 and stop with 'exec format error'.", "dhcp-boot", "pxelinux.0", "bootx64.efi",
    log="DHCPACK to UEFI client (arch 7) with boot file from dhcp-boot")
pxe("pxe-dhcp-range", "PXE DHCP range on the wrong subnet", "New servers on 10.20.0.0/24 get 'PXE-E51: No DHCP offers'.", "dhcp-range", "10.99.0.100,10.99.0.200,12h", "10.20.0.100,10.20.0.200,12h",
    log="no address range available for DHCP request via eth1")
pxe("pxe-tftp-disabled", "TFTP service not enabled", "Clients get an address and then 'PXE-E32: TFTP open timeout'.", "enable-tftp", "", "eth1", log="DHCPACK sent, no TFTP listener on eth1")
pxe("pxe-tftp-root", "TFTP serves an empty directory", "Every boot file request ends in 'file not found'.", "tftp-root", "/srv/tftp-old", "/srv/tftp", log="TFTP file /srv/tftp-old/bootx64.efi not found")
pxe("pxe-interface", "PXE daemon listens on the wrong interface", "No DHCP request from the provisioning VLAN is ever answered; eth1 is the provisioning interface.", "interface", "eth0", "eth1",
    log="listening on eth0; no requests received")
pxe("pxe-router-option", "PXE clients get the wrong gateway", "The installer boots and then cannot reach the image mirror. The gateway is 10.20.0.1.", "dhcp-option", "3,10.20.0.254", "3,10.20.0.1",
    log="offered router from dhcp-option 3")
pxe("pxe-config-syntax", "PXE service fails to start", "dnsmasq is failed after last night's edit.", "port", "none", "0", fatal=True, log="bad option at line of /etc/dnsmasq.d/pxe.conf: port=none (use port=0 to disable DNS)")
pxe("pxe-kernel-args", "Installer cannot find its autoinstall data", "The kernel boots but the installer asks questions: the seed URL points at a decommissioned host.", "set seed", "http://10.20.0.9/seed/", "http://10.20.0.5/seed/",
    path="/srv/tftp/grub/grub.cfg", service="tftpd-hpa", log="served grub.cfg")
pxe("pxe-firewall-tftp", "Firewall drops TFTP from the provisioning VLAN", "Clients time out on the boot file although dnsmasq logs the request.", "tftp_from_provisioning", "drop", "accept", sep=" ",
    path="/etc/nftables.d/pxe.nft", service="nftables", log="rules loaded")
pxe("pxe-http-boot-url", "UEFI HTTP boot points at a dead URL", "HTTP boot clients report 'server response 404'.", "dhcp-boot", "http://10.20.0.5/oldboot/bootx64.efi", "http://10.20.0.5/boot/bootx64.efi",
    path="/etc/dnsmasq.d/httpboot.conf", log="HTTP boot URL offered")
pxe("pxe-relay-target", "DHCP relay forwards to the old provisioning server", "The rack behind the router gets no offers. The provisioning server is 10.20.0.5.", "SERVERS", '"10.20.0.4"', '"10.20.0.5"',
    path="/etc/default/isc-dhcp-relay", service="isc-dhcp-relay", log="forwarding BOOTREQUEST")

# ── LXD ─────────────────────────────────────────────────────────────────────
INST = "LXD instance"


def lxc(key, title, symptom, show, out, set_cmd, pattern, bad, good, value=None, topic="lxd", **kw):
    fault(key, topic, title, symptom, tool(show, out, set_cmd, pattern, bad, good, value=value), look=show, **kw)


def lxc_state(key, title, symptom, name, topic="lxd", **kw):
    fault(key, topic, title, symptom,
          act(f"lxc list {name}", "| " + name + " | {v} |", "STOPPED", "RUNNING", (f"lxc start {name}", rf"start {name}", "RUNNING", ["STOPPED"])),
          look="lxc list", extra=[("lxc", "list", f"(use `lxc list {name}` for the state column)")], **kw)


lxc_state("lxd-container-batch-job", "Stopped LXD inference container", "The inference container gpu-infer is STOPPED and the queue is growing.", "gpu-infer")
lxc_state("ai-infra-lxd-batch-inference-job", "Stopped batch inference container", "The nightly batch container batch-infer is STOPPED, so no batch ran.", "batch-infer")
lxc("lxd-autostart", "Container does not come back after a host reboot", "train-01 stays stopped after every host reboot.", "lxc config get train-01 boot.autostart", "{v}",
    "lxc config set train-01 boot.autostart true", r"config set train-01 boot\.autostart[ =](?P<v>\w+)", "false", "true")
lxc("lxd-gpu-passthrough", "Container sees no GPU", "nvidia-smi inside train-02 says 'command not found / no devices': the GPU device was never added.", "lxc config device show train-02", "devices: {v}",
    "lxc config device add train-02 gpu0 gpu", r"config device add train-02 gpu0 gpu", "{}", "gpu0: type gpu", value="gpu0: type gpu")
lxc("lxd-nvidia-runtime", "NVIDIA libraries missing in the container", "train-03 has the GPU device but CUDA cannot load: the NVIDIA runtime passthrough is off.", "lxc config get train-03 nvidia.runtime", "{v}",
    "lxc config set train-03 nvidia.runtime true", r"config set train-03 nvidia\.runtime[ =](?P<v>\w+)", "false", "true")
lxc("lxd-memory-limit", "Container OOM-kills its job", "prep-01 is killed at 2 GiB while the job needs 32 GiB.", "lxc config get prep-01 limits.memory", "{v}",
    "lxc config set prep-01 limits.memory 32GiB", r"config set prep-01 limits\.memory[ =](?P<v>\S+)", "2GiB", "32GiB")
lxc("lxd-cpu-limit", "Data loader starved of CPUs", "loader-01 is limited to 1 CPU; it was sized for 16.", "lxc config get loader-01 limits.cpu", "{v}",
    "lxc config set loader-01 limits.cpu 16", r"config set loader-01 limits\.cpu[ =](?P<v>\d+)", "1", "16")
lxc("lxd-root-size", "Container root disk too small", "build-01 fails with 'No space left on device' on its 10 GiB root disk; it needs 100 GiB.", "lxc config device get build-01 root size", "{v}",
    "lxc config device set build-01 root size 100GiB", r"config device set build-01 root size[ =](?P<v>\S+)", "10GiB", "100GiB")
lxc("lxd-profile-missing", "Instance lacks the GPU profile", "infer-02 was launched with only the default profile.", "lxc config get infer-02 profiles", "[{v}]",
    "lxc profile add infer-02 gpu", r"profile add infer-02 gpu", "default", "default, gpu", value="default, gpu")
lxc("lxd-network-nat", "Containers cannot reach the package mirror", "Containers on lxdbr0 get addresses but no outbound traffic.", "lxc network get lxdbr0 ipv4.nat", "{v}",
    "lxc network set lxdbr0 ipv4.nat true", r"network set lxdbr0 ipv4\.nat[ =](?P<v>\w+)", "false", "true")
lxc("lxd-snapshot-schedule", "No automatic snapshots", "nb-01 holds notebooks and has no snapshot schedule; policy is @daily.", "lxc config get nb-01 snapshots.schedule", "schedule: {v}",
    "lxc config set nb-01 snapshots.schedule @daily", r"config set nb-01 snapshots\.schedule[ =](?P<v>\S+)", "(unset)", "@daily")
lxc("lxd-nesting", "Docker cannot run inside the container", "dind-01 fails to start containers: nesting is not allowed.", "lxc config get dind-01 security.nesting", "{v}",
    "lxc config set dind-01 security.nesting true", r"config set dind-01 security\.nesting[ =](?P<v>\w+)", "false", "true")
lxc("lxd-privileged", "Tenant container runs privileged", "Audit: tenant-01 runs as a privileged container.", "lxc config get tenant-01 security.privileged", "{v}",
    "lxc config set tenant-01 security.privileged false", r"config set tenant-01 security\.privileged[ =](?P<v>\w+)", "true", "false")

# ── KVM ─────────────────────────────────────────────────────────────────────
fault("kvm-vm-training-start", "lxd", "Shut-off KVM training VM", "The training VM train-vm is shut off and must be running and start with the host.",
      act("virsh domstate train-vm", "{v}", "shut off", "running", ("virsh start train-vm", r"start train-vm", "running", ["shut off"])),
      act("virsh dominfo train-vm", "Autostart:      {v}", "disable", "enable", ("virsh autostart train-vm", r"autostart train-vm", "enable", ["disable"])),
      look="virsh list --all; virsh dominfo train-vm", extra=[("virsh", "list --all", "Id  Name      State (see `virsh domstate train-vm`)\n -   train-vm")])

"""The cross-technology labs (see `crosstech.py`). Every side plants its own part of one fault and grades its own state."""
from __future__ import annotations

from apps.vmware_sim import baremetal_physical as P
from apps.vmware_sim import datacenter_labs as dl
from apps.vmware_sim import datacenter_labs_hw as hw
from apps.vmware_sim import datacenter_labs_net as net_labs
from apps.vmware_sim import k8s_world as W
from apps.vmware_sim import terraform_labs as tl
from apps.vmware_sim import vmware_labs as vl
from apps.vmware_sim.baremetal_labs import LABS as BM
from apps.vmware_sim.baremetal_labs import VAULT_MAAS
from apps.vmware_sim.k8s_labs import LABS as K8S
from apps.vmware_sim.k8s_labs import dep_healthy, obj
from apps.vmware_sim.terraform_graded import pred as tf_pred
from apps.vmware_sim.terraform_labs_core import HEAD, INIT_APPLY

from . import crosstech
from .crosstech import Cross, Host
from .provisioner.simulation import lw_net
from .provisioner.simulation.lw_core import node

WEB1, WEB2, DB, GPU, APP = "srv-r01-u12", "srv-r01-u14", "srv-r02-u10", "srv-r03-u08", "srv-r05-u10"
_LIM = ["Each tool is a training model with its own state: the check reads both, but the tools do not push changes into "
        "one another the way real infrastructure would."]


def _ok(cond, bad: str):
    return (True, "") if cond else (False, bad)


# ── Linux helpers ───────────────────────────────────────────────────────────

def _linux():
    """The Linux lab helpers, imported when a host is built: this module loads at app start and stays light."""
    from .provisioner.simulation import linux_labs
    return linux_labs


def mkfile(*args, **kwargs):
    return _linux().mkfile(*args, **kwargs)


def mkdir(*args, **kwargs):
    return _linux().mkdir(*args, **kwargs)

def _service(state, name: str, *, exec_path: str | None = None, active: bool = False, enabled: bool = False, extra: str = ""):
    path = exec_path or f"/usr/local/bin/{name}"
    mkfile(state, path, "#!/bin/sh\nexec sleep infinity\n", "755")
    _linux().add_unit(state, name, f"[Unit]\nDescription={name}\n\n[Service]\n{extra}ExecStart={path}\n\n[Install]\n"
             "WantedBy=multi-user.target\n", enabled="enabled" if enabled else "disabled")
    if active:
        _linux().start_unit(state, name)


def _fail_unit(state, name: str) -> None:
    state.services[name].active, state.services[name].sub_state = "failed", "failed"


def _up(name: str):
    def pred(state):
        svc = state.services.get(name)
        if not svc or svc.active != "active":
            return False, f"{name} is not running"
        return _ok(svc.enabled == "enabled", f"{name} runs but is not enabled, so it will not survive a reboot")
    return pred


def _down(name: str):
    def pred(state):
        svc = state.services.get(name)
        if svc is None:
            return False, f"the {name} unit was removed; stop and disable it instead"
        return _ok(svc.active != "active" and svc.enabled != "enabled", f"{name} is still running or enabled")
    return pred


def _port_open(port: int, service: str = ""):
    def pred(state):
        fw = lw_net.fw(state)
        for layer, label in (("run", "running"), ("perm", "permanent")):
            zone = fw[layer]["public"]
            if f"{port}/tcp" not in zone["ports"] and not (service and service in zone["services"]):
                return False, f"port {port}/tcp is not open in the {label} firewall configuration"
        return _ok(fw["running"], "firewalld is not running")
    return pred


def _keeps_ssh(state):
    fw = lw_net.fw(state)
    return _ok(fw["running"] and "ssh" in fw["run"]["public"]["services"], "the firewall was stopped or SSH was closed")


def _text(state, path: str) -> str:
    return state.read_file(path) or ""


def _directive(state, path: str, key: str) -> str:
    """First uncommented `Key value` line, which is the one sshd applies."""
    for line in _text(state, path).splitlines():
        parts = line.split()
        if parts and parts[0].lower() == key.lower() and len(parts) > 1:
            return parts[1]
    return ""


# ── vSphere helpers ─────────────────────────────────────────────────────────

def _vm(state, name: str) -> dict:
    return next((v for v in state.get("vms", []) if v.get("name") == name), {})


def _vm_snapshot(state, names: list[str]) -> None:
    state["xt_before"] = {n: _vm_facts(state, n) for n in names}


def _vm_facts(state, name: str) -> list:
    v = _vm(state, name)
    return [v.get("power"), v.get("cpu"), v.get("memory_mb"), v.get("network_id")]


def _vms_unchanged(state):
    for name, before in (state.get("xt_before") or {}).items():
        if _vm_facts(state, name) != before:
            return False, f"{name} was changed; it is not part of this ticket"
    return True, ""


def _vside(slug, ticket, setup, tasks, constraints):
    vl.CROSS[slug] = {"ticket": ticket, "setup": setup, "tasks": tasks, "constraints": constraints}


# ── datacenter helpers ──────────────────────────────────────────────────────

def _dside(slug, title, ticket, setup, tasks, constraints):
    hidden, dl.LABS = dl.LABS, dl.CROSS
    try:
        dl.register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints, limitations=_LIM)
    finally:
        dl.LABS = hidden


def _others_on(*mine):
    return lambda state: dl.all_other_servers_up(state, set(mine))


# ── 1. resize a VM, then fix the service that was starved ───────────────────

S = "xt-rightsize-orders-api"
T = ("orders-api keeps dying with out-of-memory. The VM api-prod-01 has 2 vCPU / 4 GB; the approved size is 4 vCPU / 8 GB "
     "(vSphere: power it off, edit, power on). Inside the VM (the lab terminal), HEAP_MB in /etc/sysconfig/orders-api was set larger "
     "than the machine: set it between 4096 and 6144, then start orders-api and enable it.")


def _s1_vm(state):
    vm = _vm(state, "api-prod-01")
    vm.update(power="poweredOn", cpu=2, memory_mb=4096)
    _vm_snapshot(state, ["db-prod-01", "monitor-prod-01", "web-prod-01"])


_vside(S, T, _s1_vm, [
    ("size", "api-prod-01 has at least 4 vCPU and 8 GB", "Power off, Edit settings.",
     lambda s: _ok(_vm(s, "api-prod-01").get("cpu", 0) >= 4 and _vm(s, "api-prod-01").get("memory_mb", 0) >= 8192,
                   "api-prod-01 is still undersized")),
    ("on", "api-prod-01 is powered on again with the new size", "Power on.",
     lambda s: _ok(_vm(s, "api-prod-01").get("power") == "poweredOn" and _vm(s, "api-prod-01").get("memory_mb", 0) >= 8192,
                   "api-prod-01 is not running at the new size")),
], [_vms_unchanged])


def _s1_host(state):
    mkdir(state, "/etc/sysconfig", "755")
    mkfile(state, "/etc/sysconfig/orders-api", "HEAP_MB=12288\n", "644")
    _service(state, "orders-api", extra="EnvironmentFile=/etc/sysconfig/orders-api\n")
    _fail_unit(state, "orders-api")


def _heap(state):
    for line in _text(state, "/etc/sysconfig/orders-api").splitlines():
        if line.startswith("HEAP_MB="):
            value = line.split("=", 1)[1].strip().strip('"')
            return _ok(value.isdigit() and 4096 <= int(value) <= 6144, f"HEAP_MB is {value}; it must be between 4096 and 6144")
    return False, "HEAP_MB is no longer set"


crosstech.register(Cross(S, "Right-size the orders API VM and Bring the Service Back", T, ("vmware",), Host(
    "api-prod-01", _s1_host, [
        ("heap", "HEAP_MB fits the machine (4096-6144)", "Edit /etc/sysconfig/orders-api.", _heap),
        ("service", "orders-api is running and enabled", "systemctl enable --now orders-api.", _up("orders-api")),
    ], _keeps_ssh), _LIM))


# ── 2. snapshot discipline in vSphere, hardening in the guest ───────────────

S = "xt-db-snapshot-and-hardening"
T = ("Audit findings on db-prod-01. In vSphere: the snapshot pre-upgrade-2024-01 has been growing for months: delete it, "
     "then take a fresh snapshot named pre-hardening before the change. In the guest: set `PermitRootLogin no` in "
     "/etc/ssh/sshd_config and make /etc/orders/db.env readable by root only (mode 600).")
SSHD = "Port 22\nPermitRootLogin yes\nPasswordAuthentication yes\nX11Forwarding no\n"


def _s2_vm(state):
    _vm_snapshot(state, ["db-prod-01", "api-prod-01", "monitor-prod-01"])


def _snaps(state):
    return [x.get("name") for x in _vm(state, "db-prod-01").get("snapshots") or []]


_vside(S, T, _s2_vm, [
    ("stale", "The stale snapshot pre-upgrade-2024-01 is deleted", "Snapshot Manager on db-prod-01.",
     lambda s: _ok("pre-upgrade-2024-01" not in _snaps(s), "the old snapshot is still there")),
    ("fresh", "db-prod-01 has a snapshot named pre-hardening", "Take snapshot.",
     lambda s: _ok("pre-hardening" in _snaps(s), "there is no snapshot named pre-hardening")),
], [_vms_unchanged])


def _s2_host(state):
    mkfile(state, "/etc/ssh/sshd_config", SSHD, "600")
    mkdir(state, "/etc/orders", "755")
    # SIMULATED-CREDENTIAL: the lab guest's own file.
    mkfile(state, "/etc/orders/db.env", "DB_USER=orders\nDB_PASSWORD=lab-only-value\n", "644")


crosstech.register(Cross(S, "Audit Fix: Stale Snapshot in vSphere, Weak Settings in the Guest", T, ("vmware",), Host(
    "db-prod-01", _s2_host, [
        ("root", "Root login over SSH is disabled", "Edit sshd_config.",
         lambda s: _ok(_directive(s, "/etc/ssh/sshd_config", "PermitRootLogin") == "no", "PermitRootLogin is not `no`")),
        ("secret", "/etc/orders/db.env is mode 600", "chmod 600 /etc/orders/db.env.",
         lambda s: _ok(int(str(node(s, "/etc/orders/db.env")["mode"]), 8) == 0o600, "db.env is readable by others")),
    ], lambda s: _ok("DB_PASSWORD=lab-only-value" in _text(s, "/etc/orders/db.env")
                     and _directive(s, "/etc/ssh/sshd_config", "Port") == "22",
                     "the credentials file or the SSH port was changed")), _LIM))


# ── 3. a backup network in vSphere, a backup service in the guest ───────────

S = "xt-backup-network-rsync"
T = ("Backups of api-prod-01 move to their own network. In vSphere create the port group Backup-VLAN-150 (VLAN 150) and "
     "connect api-prod-01's network adapter to it. In the guest, open 873/tcp in firewalld (now and permanently) and run "
     "rsyncd, enabled at boot.")


def _s3_vm(state):
    _vm(state, "api-prod-01")["power"] = "poweredOn"
    _vm_snapshot(state, ["db-prod-01", "monitor-prod-01", "web-prod-01"])


def _pg(state):
    return next((n for n in state.get("networks", []) if n.get("name") == "Backup-VLAN-150"), {})


_vside(S, T, _s3_vm, [
    ("portgroup", "Port group Backup-VLAN-150 carries VLAN 150", "Networking: new port group.",
     lambda s: _ok(_pg(s) and int(_pg(s).get("vlan_id") or 0) == 150, "there is no port group Backup-VLAN-150 on VLAN 150")),
    ("nic", "api-prod-01 is connected to Backup-VLAN-150", "Edit the VM's network adapter.",
     lambda s: _ok(_pg(s) and _pg(s)["id"] in [n.get("network_id") for n in _vm(s, "api-prod-01").get("nics") or []],
                   "api-prod-01 is not on the backup network")),
], [_vms_unchanged])


def _s3_host(state):
    _service(state, "rsyncd")


crosstech.register(Cross(S, "Build a Backup Network and the rsync Endpoint Behind It", T, ("vmware",), Host(
    "api-prod-01", _s3_host, [
        ("port", "873/tcp is open now and after a reload", "firewall-cmd --permanent --add-port=873/tcp, then firewall-cmd --reload.", _port_open(873, "rsyncd")),
        ("service", "rsyncd is running and enabled", "systemctl enable --now rsyncd.", _up("rsyncd")),
    ], _keeps_ssh), _LIM))


# ── 4. evacuate an ESXi host, then repair its hardware ──────────────────────

S = "xt-esxi-evacuate-psu"
T = ("esxi-02 (hardware asset at R05-U10) lost a power supply. In vSphere move every virtual machine off esxi-02 without "
     "powering any of them off and put the host in maintenance mode. On the datacenter floor replace the failed PSU.")


def _s4_vm(state):
    state["xt_power"] = {v["name"]: v.get("power") for v in state.get("vms", [])}


def _empty(state):
    return _ok(not [v for v in state.get("vms", []) if v.get("host_id") == "host-02"], "virtual machines are still on esxi-02")


def _power_kept(state):
    for v in state.get("vms", []):
        if v["name"] in state["xt_power"] and v.get("power") != state["xt_power"][v["name"]]:
            return False, f"{v['name']} was powered on or off; migrate it live instead"
    return True, ""


_vside(S, T, _s4_vm, [
    ("evacuate", "No virtual machine is left on esxi-02", "vMotion each VM.", _empty),
    ("maintenance", "esxi-02 is in maintenance mode", "Enter maintenance mode.",
     lambda s: _ok(vl._host(s, "host-02").get("maintenance") and _empty(s)[0], "esxi-02 is not an empty host in maintenance")),
], [_power_kept, lambda s: _ok(not vl._host(s, "host-01").get("maintenance"), "esxi-01 must stay in service")])


def _s4_dc(state):
    srv = dl.server(state, APP)
    srv["hostname"] = "esxi-02"
    dl.server(state, WEB2)["hostname"] = "esxi-03"  # one machine per name: the second host sits in R05 here
    next(p for p in srv["hardware"]["psus"] if p["id"] == "PSU1")["status"] = "failed"
    srv["components"]["power"] = "failed"


_dside(S, "esxi-02 power supply", T, _s4_dc, [
    ("psu", "esxi-02 has two healthy power supplies", "Service view: replace PSU1.",
     lambda s: _ok(all(p["status"] == "healthy" for p in dl.server(s, APP)["hardware"]["psus"]), "a PSU of esxi-02 is still failed")),
    ("power", "esxi-02 is powered on", "BMC.", lambda s: _ok(dl.server(s, APP)["power_state"] == "on"
     and all(p["status"] == "healthy" for p in dl.server(s, APP)["hardware"]["psus"]), "repair the PSU; the server must be on")),
], [_others_on(APP)])
crosstech.register(Cross(S, "Evacuate an ESXi Host and Replace Its Failed Power Supply", T, ("vmware", "datacenter"),
                         limitations=_LIM))


# ── 5. replace a disk in the array, restore the database backup job ─────────

S = "xt-db-array-and-backup-job"
T = ("db-prod-01 (R02-U10) lost a disk in its DATA array and has had no nightly backup since. On the datacenter floor make "
     "an unconfigured drive a hot spare, rebuild VD1 until it is optimal. On the server, re-enable the job in "
     "/etc/cron.d/nightly-backup (01:30 daily, user root) and make /usr/local/bin/backup.sh executable.")

_dside(S, "db-prod-01 degraded array", T, hw._disk_setup, [
    ("spare", "VD1 has a replacement drive", "Storage: assign hot spare.", hw._disk_spare),
    ("rebuild", "VD1 is optimal again", "Rebuild and let it finish.", hw._disk_optimal),
], [_others_on(DB)])


def _s5_host(state):
    mkfile(state, "/usr/local/bin/backup.sh", "#!/bin/sh\ntar -czf /var/backups/orders.tgz /var/lib/orders\n", "644")
    mkfile(state, "/etc/cron.d/nightly-backup", "# disabled during the array incident\n#30 1 * * * root /usr/local/bin/backup.sh\n", "644")


def _cron(state):
    for line in _text(state, "/etc/cron.d/nightly-backup").splitlines():
        f = line.split()
        if len(f) >= 7 and not line.lstrip().startswith("#") and f[5] == "root" and f[6] == "/usr/local/bin/backup.sh":
            return _ok(f[:5] == ["30", "1", "*", "*", "*"], "the job is not scheduled at 01:30 daily")
    return False, "no active cron entry runs /usr/local/bin/backup.sh as root"


crosstech.register(Cross(S, "Rebuild the Database Array and Restore Its Nightly Backup", T, ("datacenter",), Host(
    "db-prod-01", _s5_host, [
        ("exec", "backup.sh is executable", "chmod 755 /usr/local/bin/backup.sh.",
         lambda s: _ok(int(str(node(s, "/usr/local/bin/backup.sh")["mode"]), 8) & 0o100, "backup.sh is not executable")),
        ("cron", "The nightly job is active at 01:30", "Uncomment the entry.", _cron),
    ], _keeps_ssh), _LIM))


# ── 6. reseat a data cable, then publish the web server ─────────────────────

S = "xt-web-cable-and-https"
T = ("web-prod-01, a web server virtual machine on host esxi-01 (R01-U12), is unreachable after cabling work and, even before that, never served HTTPS. On the datacenter "
     "floor reseat the data network cable of esxi-01. On web-prod-01 start nginx, enable it, and open 443/tcp (or the https service) in "
     "firewalld now and permanently.")


def _s6_dc(state):
    srv = dl.server(state, WEB1)
    next(c for c in srv["hardware"]["cables"] if c["id"] == "NIC1-rear")["status"] = "unseated"
    srv["components"]["nic"] = "failed"


def _cable(state):
    c = next(c for c in dl.server(state, WEB1)["hardware"]["cables"] if c["id"] == "NIC1-rear")
    return _ok(c["status"] == "seated", "the data cable NIC1-rear is still unseated")


_dside(S, "esxi-01 data cable", T, _s6_dc, [
    ("cable", "The data cable is seated", "Rear view: plug NIC1-rear.", _cable),
    ("link", "The network adapter reads healthy", "Check the health pill.",
     lambda s: _ok(dl.server(s, WEB1)["components"]["nic"] == "healthy" and _cable(s)[0], "the adapter still reports failed")),
], [_others_on(WEB1)])


def _s6_host(state):
    _service(state, "nginx", exec_path="/usr/sbin/nginx")


crosstech.register(Cross(S, "Reseat the Cable and Publish web-prod-01 Over HTTPS", T, ("datacenter",), Host(
    "web-prod-01", _s6_host, [
        ("service", "nginx is running and enabled", "systemctl enable --now nginx.", _up("nginx")),
        ("port", "HTTPS is allowed now and after a reload", "firewall-cmd --permanent --add-service=https, then firewall-cmd --reload.", _port_open(443, "https")),
    ], _keeps_ssh), _LIM))


# ── 7. a failed fan, and the workaround left on the host ────────────────────

S = "xt-gpu-fan-and-powercap"
T = ("gpu-node-01 (R03-U08) lost a fan last week; someone capped its GPUs with the gpu-powercap service and stopped the "
     "training job. Replace the failed fan on the datacenter floor. On the server stop and disable gpu-powercap (keep the "
     "unit), then start and enable training.")


def _s7_dc(state):
    srv = dl.server(state, GPU)
    fan = srv["hardware"]["fans"][2]
    fan["status"], fan["rpm"] = "failed", 0
    srv["components"]["fan"] = "failed"


def _fans(state):
    return _ok(all(f["status"] == "healthy" for f in dl.server(state, GPU)["hardware"]["fans"]), "a fan of gpu-node-01 is failed")


_dside(S, "gpu-node-01 fan", T, _s7_dc, [
    ("fan", "Every fan of gpu-node-01 is healthy", "Replace the failed fan.", _fans),
    ("health", "The fan health reads healthy and the node is on", "Health pill.",
     lambda s: _ok(_fans(s)[0] and dl.server(s, GPU)["components"]["fan"] == "healthy" and dl.server(s, GPU)["power_state"] == "on",
                   "gpu-node-01 is not healthy and powered on")),
], [_others_on(GPU)])


def _s7_host(state):
    _service(state, "gpu-powercap", active=True, enabled=True)
    _service(state, "training")


crosstech.register(Cross(S, "Replace the Fan, Then Remove the Power Cap Workaround", T, ("datacenter",), Host(
    "gpu-node-01", _s7_host, [
        ("cap", "gpu-powercap is stopped and disabled", "systemctl disable --now gpu-powercap.", _down("gpu-powercap")),
        ("job", "training is running and enabled", "systemctl enable --now training.", _up("training")),
    ], _keeps_ssh), _LIM))


# ── 8. switch port VLAN, then the host's gateway and resolver ───────────────

S = "xt-switch-vlan-and-gateway"
T = ("web-prod-01 has no connectivity. Two changes went wrong: on core switch sw-core-01 the port of its host esxi-01 (Ethernet1) was moved out "
     "of VLAN 10, and on the server the eth0 profile got a wrong gateway and DNS server. Put the port back in VLAN 10. On the "
     "server set gateway 10.20.0.1 and DNS 10.20.0.53 on the eth0 profile with nmcli and bring the profile up.")


def _s8_dc(state):
    net_labs._set_port(state, net_labs.CORE, 1, vlan=99)


def _vlan(state):
    return int(net_labs._port(state, net_labs.CORE, 1).get("vlan") or 0)


_dside(S, "esxi-01 switch port", T, _s8_dc, [
    ("vlan", "sw-core-01 port 1 is in VLAN 10", "Switch CLI: switchport access vlan 10.",
     lambda s: _ok(_vlan(s) == 10, f"the port is in VLAN {_vlan(s)}")),
    ("link", "The port is up", "show interfaces.",
     lambda s: _ok(_vlan(s) == 10 and net_labs._port(s, net_labs.CORE, 1).get("status") not in ("down", "admin_down", "disabled"),
                   "the port is not carrying VLAN 10 traffic")),
], [_others_on(WEB1)])


def _s8_host(state):
    n = lw_net.net(state)
    n["nm"] = {"eth0": {"connection.interface-name": "eth0", "ipv4.method": "manual", "ipv4.addresses": "10.20.0.15/24",
                        "ipv4.gateway": "10.20.0.254", "ipv4.dns": "10.20.9.9", "ipv4.ignore-auto-dns": "yes"}}
    n["active"] = "eth0"
    n["dns"] = {"10.20.0.53": {"up": True, "records": {}}}
    n["routes"] = [r for r in n["routes"] if r["dst"] != "default"] + [
        {"dst": "default", "via": "10.20.0.254", "dev": "eth0", "proto": "static", "metric": 100}]
    mkfile(state, "/etc/resolv.conf", "# Generated by NetworkManager\nnameserver 10.20.9.9\n", "644")


def _gateway(state):
    n = lw_net.net(state)
    live = [r.get("via") for r in n["routes"] if r["dst"] == "default"]
    return _ok(live == ["10.20.0.1"] and n["nm"]["eth0"].get("ipv4.gateway") == "10.20.0.1",
               "the default route and the saved profile must both use 10.20.0.1")


crosstech.register(Cross(S, "Fix the Switch Port VLAN and the Server's Gateway and DNS", T, ("datacenter",), Host(
    "web-prod-01", _s8_host, [
        ("gateway", "eth0 routes through 10.20.0.1", "nmcli con mod eth0 ipv4.gateway 10.20.0.1 ipv4.dns <server>, then nmcli con up eth0.", _gateway),
        ("dns", "The resolver is 10.20.0.53", "ipv4.dns on the profile.",
         lambda s: _ok(lw_net.nameservers(s) == ["10.20.0.53"], "resolv.conf does not point at 10.20.0.53 only")),
    ], lambda s: _ok(lw_net.net(s)["nm"].get("eth0", {}).get("ipv4.addresses") == "10.20.0.15/24",
                     "the server's address was changed")), _LIM))


# ── 9. deploy with MAAS, then put the node in Ansible's inventory ───────────

S = "xt-maas-deploy-ansible-inventory"
T = ("A new GPU node, gpu-node-07, joins the fleet. In MAAS commission it and deploy ubuntu/jammy (its address will be "
     "10.10.20.11). On the jump host edit /etc/ansible/hosts: the [gpu] group must list 10.10.20.11 and no longer the "
     "retired 10.10.20.55.")


def _s9_bm(state):
    P.init_world(state)
    P.make_machine(state, 1, "gpu-node-07", power_pass=VAULT_MAAS, gpu=True)


def _node7(state):
    return next(m for m in state["maas"]["machines"] if m["hostname"] == "gpu-node-07")


BM.register_cross(S, title="Deploy gpu-node-07", ticket=T, setup=_s9_bm, tasks=[
    ("commission", "gpu-node-07 is commissioned", "Commission.",
     lambda s: _ok(_node7(s)["marks"].get("last_commission_ok") and _node7(s)["status"] in ("Ready", "Allocated", "Deploying", "Deployed"),
                   "gpu-node-07 has not been commissioned")),
    ("deploy", "gpu-node-07 is Deployed with ubuntu/jammy", "Deploy.",
     lambda s: _ok(_node7(s)["status"] == "Deployed" and (_node7(s).get("deployed") or {}).get("image") == "ubuntu/jammy",
                   f"gpu-node-07 is {_node7(s)['status']}")),
], constraints=[], limitations=_LIM)


def _s9_host(state):
    mkdir(state, "/etc/ansible", "755")
    mkfile(state, "/etc/ansible/hosts", "[web]\n10.20.0.21\n\n[gpu]\n10.10.20.55\n", "644")


def _group(state, name: str) -> list[str]:
    out, current = [], None
    for raw in _text(state, "/etc/ansible/hosts").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("["):
            current = line.strip("[]")
        elif current == name:
            words = line.split()
            host = next((w.split("=", 1)[1] for w in words if w.startswith("ansible_host=")), words[0])
            out.append(host)
    return out


crosstech.register(Cross(S, "Deploy a Node in MAAS and Hand It to Ansible", T, ("baremetal",), Host(
    "jump-01", _s9_host, [
        ("add", "[gpu] contains 10.10.20.11", "Edit /etc/ansible/hosts.",
         lambda s: _ok("10.10.20.11" in _group(s, "gpu"), "10.10.20.11 is not in the [gpu] group")),
        ("retire", "[gpu] no longer lists 10.10.20.55", "Remove the retired node.",
         lambda s: _ok("10.10.20.11" in _group(s, "gpu") and "10.10.20.55" not in _group(s, "gpu"),
                       "the [gpu] group still needs the new node, without the retired one")),
    ], lambda s: _ok(_group(s, "web") == ["10.20.0.21"], "the [web] group was changed")), _LIM))


# ── 10. start a container, then point the reverse proxy at it ───────────────

S = "xt-lxd-backend-and-proxy"
T = ("The reverse proxy on edge-01 returns 502. Its backend is the LXD instance batch-job, which is stopped, and "
     "/etc/nginx/conf.d/api.conf still points at an old address. Start batch-job, put its current IPv4 address (port 8000) "
     "in the upstream, then start nginx and enable it.")


def _s10_bm(state):
    P.init_world(state)


def _batch(state):
    return next((c for c in state["lxd"]["containers"] if c["name"] == "batch-job"), {})


BM.register_cross(S, title="Start the backend container", ticket=T, setup=_s10_bm, tasks=[
    ("run", "batch-job is Running", "LXD: start it.", lambda s: _ok(_batch(s).get("status") == "Running", "batch-job is stopped")),
    ("address", "batch-job has its IPv4 address", "Read it on the instance page.",
     lambda s: _ok(_batch(s).get("ipv4") == "10.10.2.6", "batch-job has no address yet")),
], constraints=[lambda s: _ok(all(c.get("status") == "Running" for c in s["lxd"]["containers"]
                                  if c["name"] in ("infer-svc", "gpu-worker-1")), "another instance was stopped")],
    limitations=_LIM)


def _s10_host(state):
    mkdir(state, "/etc/nginx/conf.d", "755")
    mkfile(state, "/etc/nginx/conf.d/api.conf", "upstream api {\n    server 10.10.2.99:8000;\n}\n\nserver {\n    listen 80;\n"
           "    location / { proxy_pass http://api; }\n}\n", "644")
    _service(state, "nginx", exec_path="/usr/sbin/nginx")
    _fail_unit(state, "nginx")


def _upstream(state):
    lines = [ln.strip() for ln in _text(state, "/etc/nginx/conf.d/api.conf").splitlines() if ln.strip().startswith("server ") and ":" in ln]
    return _ok([ln.rstrip(";") for ln in lines] == ["server 10.10.2.6:8000"],
               "the upstream does not point at batch-job's address on port 8000")


crosstech.register(Cross(S, "Start the LXD Backend and Point nginx at It", T, ("baremetal",), Host(
    "edge-01", _s10_host, [
        ("upstream", "The upstream is batch-job's address, port 8000", "Edit api.conf.", _upstream),
        ("proxy", "nginx is running and enabled", "systemctl enable --now nginx.", _up("nginx")),
    ], _keeps_ssh), _LIM))


# ── 11. Terraform creates the bucket the cluster workload needs ─────────────

S = "xt-terraform-bucket-k8s-backup"
T = ("Backups of the shop are off. Terraform: add an aws_s3_bucket named acme-orders-backups-prod (resource "
     "aws_s3_bucket.backups) and apply. Kubernetes (namespace shop): the ConfigMap backup-config still has BUCKET set to "
     "CHANGE-ME and the Deployment backup-agent was scaled to 0. Set BUCKET to the new bucket and run 2 healthy replicas.")
TF_ASSETS = HEAD + '''
resource "aws_s3_bucket" "assets" {
  bucket = "acme-orders-assets-prod"
}
'''


def _s11_tf(state):
    tl.bootstrap(state, TF_ASSETS, steps=INIT_APPLY)


def _bucket(p):
    res = p.res("aws_s3_bucket.backups")
    if not res:
        return False, "aws_s3_bucket.backups is not in the Terraform state"
    live = p.cloud("aws_s3_bucket", res["id"]) or {}
    return _ok(live.get("bucket") == "acme-orders-backups-prod", "the bucket is not named acme-orders-backups-prod")


def _clean(p):
    ok, why = _bucket(p)
    if not ok:
        return ok, why
    plan = p.plan()
    return plan.clean, "" if plan.clean else plan.why()


tl.LABS.register_cross(S, title="Create the backup bucket", ticket=T, setup=_s11_tf, tasks=[
    ("bucket", "The backup bucket exists and is in state", "Add the resource, apply.", tf_pred(_bucket)),
    ("plan", "terraform plan shows no changes", "Apply everything you wrote.", tf_pred(_clean)),
], constraints=[tf_pred(lambda p: _ok(p.res("aws_s3_bucket.assets"), "the assets bucket was destroyed or removed from state"))],
    limitations=_LIM)


def _s11_k8s(state):
    state["lab_ns"] = "shop"
    image = "registry.fixitlab.local/backup-agent:1.4"
    W.add_image(state, image, W.imgdef())
    W.ensure_namespace(state, "shop")
    W.apply_yaml(state, f"""apiVersion: v1
kind: ConfigMap
metadata: {{name: backup-config, namespace: shop}}
data: {{BUCKET: CHANGE-ME}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {{name: backup-agent, namespace: shop}}
spec:
  replicas: 0
  selector: {{matchLabels: {{app: backup-agent}}}}
  template:
    metadata: {{labels: {{app: backup-agent}}}}
    spec:
      containers:
        - name: agent
          image: {image}
          envFrom: [{{configMapRef: {{name: backup-config}}}}]
""", "shop")


def _bucket_set(state):
    cm = obj(state, "ConfigMap", "shop", "backup-config") or {}
    return _ok((cm.get("data") or {}).get("BUCKET") == "acme-orders-backups-prod", "BUCKET does not name the new bucket")


K8S.register_cross(S, title="Point the backup agent at it", ticket=T, setup=_s11_k8s, tasks=[
    ("config", "backup-config names the bucket", "kubectl patch configmap backup-config -n shop --type=merge -p '{\"data\":{\"BUCKET\":\"acme-orders-backups-prod\"}}'.", _bucket_set),
    ("replicas", "backup-agent runs 2 healthy replicas", "kubectl scale deployment backup-agent -n shop --replicas=2.", lambda s: dep_healthy(s, "shop", "backup-agent", 2)),
], constraints=[], limitations=_LIM)
crosstech.register(Cross(S, "Create the Backup Bucket With Terraform and Reconnect the Cluster Agent", T, ("k8s", "terraform"),
                         limitations=_LIM))


# ── 12. security group in Terraform, firewall and service on the host ───────

S = "xt-api-port-terraform-and-host"
T = ("The API moves to port 8443 and SSH must no longer be open to the internet. Terraform: in security group "
     "aws_security_group.api remove the 0.0.0.0/0 SSH rule, allow 8443/tcp from 10.0.0.0/8 only, and apply. On the server "
     "open 8443/tcp in firewalld (now and permanently), and start and enable orders-api.")
TF_SG = HEAD + '''
resource "aws_security_group" "api" {
  name        = "orders-api"
  description = "Orders API"

  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    from_port   = 8080
    to_port     = 8080
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/8"]
  }
}
'''


def _s12_tf(state):
    tl.bootstrap(state, TF_SG, steps=INIT_APPLY)


def _rules(p):
    res = p.res("aws_security_group.api")
    if not res:
        return None
    return (p.cloud("aws_security_group", res["id"]) or {}).get("ingress") or []


def _no_public_ssh(p):
    rules = _rules(p)
    if rules is None:
        return False, "the api security group is gone"
    return _ok(not [r for r in rules if "0.0.0.0/0" in (r.get("cidr_blocks") or [])], "a rule is still open to 0.0.0.0/0")


def _allows_8443(p):
    rules = _rules(p) or []
    hit = [r for r in rules if int(r.get("from_port", -1)) == 8443 and int(r.get("to_port", -1)) == 8443]
    return _ok(hit and sorted(c for r in hit for c in r.get("cidr_blocks") or []) == ["10.0.0.0/8"],
               "8443/tcp is not allowed from exactly 10.0.0.0/8 in the applied group")


tl.LABS.register_cross(S, title="Update the security group", ticket=T, setup=_s12_tf, tasks=[
    ("ssh", "No rule is open to 0.0.0.0/0", "Edit main.tf and apply.", tf_pred(_no_public_ssh)),
    ("port", "8443/tcp is allowed from 10.0.0.0/8 only", "Edit main.tf and apply.", tf_pred(_allows_8443)),
], constraints=[tf_pred(lambda p: (lambda plan: (plan.clean, "" if plan.clean else plan.why()))(p.plan()))], limitations=_LIM)


def _s12_host(state):
    _service(state, "orders-api")


crosstech.register(Cross(S, "Move the API to 8443 in the Cloud and on the Host", T, ("terraform",), Host(
    "orders-api-01", _s12_host, [
        ("port", "8443/tcp is open now and after a reload", "firewall-cmd --permanent --add-port=8443/tcp, then firewall-cmd --reload.", _port_open(8443)),
        ("service", "orders-api is running and enabled", "systemctl enable --now orders-api.", _up("orders-api")),
    ], _keeps_ssh), _LIM))


# The composed labs (AWS, monitoring, CI/CD, GPU, automation and provisioning combinations) register themselves on import.
from . import crosstech_combos  # noqa: E402,F401
from . import crosstech_hw  # noqa: E402,F401  hardware incidents across the floor, Kubernetes and vSphere

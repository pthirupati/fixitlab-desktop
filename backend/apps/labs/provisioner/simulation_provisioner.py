"""Simulation provisioner — single unified engine for all simulation labs."""

from __future__ import annotations

import logging
import re
import uuid
from types import SimpleNamespace

from apps.labs.editor_core import EditorSession

from .simulation.rhel_os import SimUser
from .simulation.rhel_shell import RHELShell
from .simulation.shell import (
    SimulationStreamHolder,
    drop_sim_session,
    get_sim_session,
    get_sim_session_by_resource,
    register_sim_session,
)
from .simulation.sim_types import infer_sim_type, normalize_sim_type
from .simulation.simulation_modules import register_modules
from .simulation.unified_sim import UnifiedSimulationEngine
from .simulation.validation import (
    validate_simulation_state,
    resolve_simulation_validation_script,
    is_trivial_validation_script,
)

logger = logging.getLogger(__name__)


def _build_lab_hosts(scenario, resource_id: str, sim_type: str) -> list[dict]:
    slug = (getattr(scenario, "slug", "") or "").lower()
    if "ssh-stop" in slug or "sshd-down" in slug:
        return [
            {
                "name": "primary",
                "role": "Server (console)",
                "container_id": resource_id,
                "ip": "10.0.0.10",
                "ssh_user": "root",
            },
            {
                "name": "ssh_client",
                "role": "SSH Client",
                "container_id": resource_id,
                "ip": "10.0.0.5",
                "ssh_user": "labuser",
                "ssh_targets": [{"name": "primary", "ip": "10.0.0.10", "user": "root"}],
            },
        ]
    if "firewalld-dual" in slug or "mysql-dual" in slug:
        role = "Database server" if "mysql" in slug else "Web server"
        return [
            {
                "name": "primary",
                "role": role,
                "container_id": resource_id,
                "ip": "10.0.0.10",
                "ssh_user": "root",
            },
            {
                "name": "ssh_client",
                "role": "SSH Client",
                "container_id": resource_id,
                "ip": "10.0.0.5",
                "ssh_user": "labuser",
                "ssh_targets": [{"name": "primary", "ip": "10.0.0.10", "user": "root"}],
            },
        ]
    lab_hosts = []
    if sim_type == "ansible" or getattr(scenario, "requires_companion_hosts", False):
        if sim_type == "ansible":
            lab_hosts = [
                {"name": "primary", "role": "control", "container_id": resource_id, "ip": "10.0.0.10", "ssh_user": "ansible"},
                {"name": "web1", "role": "client", "container_id": f"{resource_id}-web1", "ip": "10.0.0.11", "ssh_user": "root"},
                {"name": "web2", "role": "client", "container_id": f"{resource_id}-web2", "ip": "10.0.0.12", "ssh_user": "root"},
            ]
        else:
            lab_hosts = [
                {"name": "primary", "role": "server-a", "container_id": resource_id, "ip": "10.0.0.10", "ssh_user": "root"},
                {"name": "companion", "role": "server-b", "container_id": f"{resource_id}-companion", "ip": "10.0.0.11", "ssh_user": "root"},
            ]
    if not lab_hosts:
        lab_hosts = [{
            "name": "primary",
            "role": "Primary",
            "container_id": resource_id,
            "ip": "10.0.0.10",
            "ssh_user": "root",
        }]
    return lab_hosts


def _attach_ssh_client_host(lab_hosts: list[dict], resource_id: str) -> list[dict]:
    """Append an SSH jump box so learners connect with ssh user@ip (realistic workflow)."""
    if any(h.get("name") == "ssh_client" for h in lab_hosts):
        return lab_hosts
    if not lab_hosts:
        return lab_hosts
    hosts = list(lab_hosts)
    hosts.append({
        "name": "ssh_client",
        "role": "SSH Client",
        "container_id": resource_id,
        "ip": "10.0.0.5",
        "ssh_user": "labuser",
        "ssh_targets": [
            {"name": h["name"], "ip": h.get("ip", ""), "user": h.get("ssh_user", "root")}
            for h in hosts if h.get("name") not in ("primary", "ssh_client") and h.get("ip")
        ],
    })
    return hosts


def _should_use_ssh_client_default(scenario, sim_type: str) -> bool:
    """True when the lab should open on the jump box instead of a root shell."""
    slug = (getattr(scenario, "slug", "") or "").lower()
    if sim_type in ("vmware", "windows", "coding", "prompt", "monitoring"):
        return False
    if any(k in slug for k in ("boot", "grub", "initramfs", "kernel-panic")):
        return False
    if "ssh-stop" in slug or "sshd-down" in slug:
        return False
    return True


def _wire_engine_hosts(engine, entry: dict) -> None:
    """Attach multi-host SSH map to primary shell."""
    hosts = entry.get("state", {}).get("hosts", {})
    host_ips = entry.get("state", {}).get("host_ips", {})
    engine.shell._host_ips = host_ips  # noqa: SLF001
    engine.shell._host_names = hosts  # noqa: SLF001
    engine.shell._engine = engine  # noqa: SLF001


def _apply_companion_host_state(shell, host_key: str, host_meta: dict, slug: str) -> None:
    ip = host_meta.get("ip")
    if ip:
        shell.state.set_host_ip(ip)
    low = slug.lower()
    if "ssh-stop" in low or "sshd-down" in low:
        if host_key == "primary" and "sshd" in shell.state.services:
            shell.state.services["sshd"].active = "inactive"
            shell.state.services["sshd"].sub_state = "dead"


def _apply_initial_host_state(engine, slug: str) -> None:
    low = (slug or "").lower()
    from apps.labs import crosstech
    if crosstech.apply_host(low, engine.shell):
        return
    if "ssh-stop" in low or "sshd-down" in low:
        svc = engine.shell.state.services.get("sshd")
        if svc:
            svc.active = "inactive"
            svc.sub_state = "dead"
    if "mysql-dual" in low or ("mysql" in low and "dual" in low):
        from .simulation.scenario_presets import _preset_mysql_down
        _preset_mysql_down(engine.shell.state)
    if "firewalld-dual" in low or ("firewalld" in low and "dual" in low):
        from .simulation.scenario_presets import _preset_firewalld_blocked
        _preset_firewalld_blocked(engine.shell.state)


def _annotate_lab_hosts_hosting(
    lab_hosts: list[dict], platform: str, *, sim_type: str = "", slug: str = "", tech_slug: str = ""
) -> list[dict]:
    """Stamp Hosted-as onto lab_hosts so the LabRunner UI can show it."""
    from .simulation.hosting_persona import hosted_as_line

    hosts = [dict(h) for h in (lab_hosts or [])]
    line = hosted_as_line(platform, sim_type=sim_type, slug=slug, tech_slug=tech_slug)
    for h in hosts:
        h["host_platform"] = platform
        h["hosted_as"] = line
    if not hosts:
        hosts = [{"name": "primary", "host_platform": platform, "hosted_as": line}]
    return hosts


def _declares_vmware(slug: str) -> bool:
    """Does the ticket itself involve vCenter (as opposed to the technology's default hosting)?"""
    from .simulation.hosting_persona import load_scenario_hosted_as, scenario_links_vmware
    from .simulation.vmware_bridge import cross_tech_config
    return bool(cross_tech_config(slug) or load_scenario_hosted_as(slug) or scenario_links_vmware(slug))


def _attach_guest_disks(session_id: str, guest: dict, state) -> None:
    """Give the mirrored VM one VMDK per disk the Lab Server has, and remember which is which."""
    from apps.vmware_sim.engine import _make_disk
    from .simulation.block_view import nodes, size_gb
    from .simulation.vmware_bridge import register_disk

    disks = {n["name"]: n["size"] for n in nodes(state).values() if n["type"] == "disk"}
    disks.update({d.name: d.size for d in state.hidden_block_devices.values() if d.dev_type == "disk"})
    if not disks:
        return
    units = [u for u in range(16) if u != 7]  # SCSI unit 7 belongs to the controller
    guest["disks"] = []
    for unit, dev in zip(units, sorted(disks, key=lambda d: (d != "/dev/sda", d))):
        disk_id = f"{guest['id']}-disk{unit}"
        guest["disks"].append(_make_disk(disk_id, size_gb(disks[dev]), guest["datastore_id"], 0, unit))
        register_disk(session_id, disk_id, dev)
    guest["disk_gb"] = sum(d["capacity_gb"] for d in guest["disks"])


def _seed_linux_guest_into_hosting_console(engine, session_id: str, slug: str, platform: str) -> None:
    """Mirror this Lab Server into the Hosted-as product console (VMware/AWS/…)."""
    st = engine.shell.state
    hostname = getattr(st, "hostname", None) or "lab-server"
    ip = "10.20.30.41"
    try:
        addrs = (st.network_ifs or {}).get("eth0", {}).get("addrs") or []
        if addrs:
            ip = str(addrs[0]).split("/")[0]
    except Exception:
        pass
    cpu = int(getattr(st, "cpu_count", 2) or 2)
    mem_mb = int(getattr(st, "mem_mb", 4096) or 4096)

    if platform == "vmware":
        try:
            from apps.vmware_sim.engine import _ensure_session, _save_session
            from .simulation.server_identity import seed_from_vmware_vm

            sid = str(session_id)
            # A lab hosted on VMware only by default must not inherit the vCenter faults that vSphere tickets
            # plant for similar slugs: build the plain inventory first, then name the scenario.
            if not _declares_vmware(slug):
                _ensure_session(sid, "")
            entry = _ensure_session(sid, slug)
            state = entry["state"]
            vms = state.setdefault("vms", [])
            guest = {
                "id": "vm-lab-primary",
                "name": hostname,
                "host_id": "host-01",
                "datastore_id": "ds-01",
                "network_id": "net-02",
                "resource_pool_id": "rp-prod",
                "power": "poweredOn",
                "cpu": cpu,
                "memory_mb": mem_mb,
                "disk_gb": 40,
                "guest_os": "Red Hat Enterprise Linux 9 (64-bit)",
                "guest_os_version": "RHEL 9.3",
                "ip": ip,
                "hostname": hostname,
                "tools": "ok",
                "tools_version": "12325",
                "hardware_version": "vmx-19",
                "annotation": f"Lab Server for {slug}",
                "snapshots": [],
                "cpu_pct": 12,
                "mem_pct": 40,
                "disk_io_mbps": 5,
                "net_mbps": 2,
                "lab_primary": True,
            }
            existing = next(
                (v for v in vms if v.get("lab_primary") or v.get("id") == "vm-lab-primary"),
                None,
            )
            if existing:
                guest.pop("disk_gb")  # its disks may since have been changed in vCenter
                existing.update(guest)
            else:
                _attach_guest_disks(sid, guest, st)
                vms.insert(0, guest)
            _save_session(sid, entry)
            seed_from_vmware_vm(sid, guest, role="primary")
        except Exception:
            logger.exception("VMware guest seed skipped for session %s", session_id)
        return

    if platform == "aws":
        try:
            from apps.vmware_sim.aws_engine import get_state, _ensure
            from .simulation.server_identity import seed_from_aws_instance

            sid = str(session_id)
            _ensure(sid, slug)
            inv = (get_state(sid, slug) or {}).get("state") or {}
            instances = inv.get("instances") or []
            if instances:
                inst = instances[0]
                inst["privateIp"] = ip
                inst["name"] = hostname
                inst["state"] = "running"
                seed_from_aws_instance(sid, inst, role="primary")
        except Exception:
            logger.exception("AWS guest seed skipped for session %s", session_id)
        return

    if platform == "azure":
        try:
            from apps.vmware_sim.azure_engine import get_state, _ensure

            sid = str(session_id)
            _ensure(sid, slug)
            inv = (get_state(sid, slug) or {}).get("state") or {}
            vms = inv.get("vms") or []
            if vms:
                vms[0]["name"] = hostname
                vms[0]["privateIp"] = ip
                vms[0]["powerState"] = "VM running"
        except Exception:
            logger.exception("Azure guest seed skipped for session %s", session_id)
        return

    if platform == "gcp":
        try:
            from apps.vmware_sim.gcp_engine import get_state, _ensure

            sid = str(session_id)
            _ensure(sid, slug)
            inv = (get_state(sid, slug) or {}).get("state") or {}
            instances = inv.get("instances") or inv.get("vms") or []
            if instances:
                instances[0]["name"] = hostname
                instances[0]["internal_ip"] = ip
                instances[0]["status"] = "RUNNING"
        except Exception:
            logger.exception("GCP guest seed skipped for session %s", session_id)


def _is_netapp_slug(slug: str) -> bool:
    """Storage-array and backup labs (NetApp, Dell EMC, Commvault — incl. the cross-technology na-vmware-*, dellemc-vmware-*
    and cv-vmware-* ones) are graded by their own engine, never as pure vCenter labs just because the slug contains "vmware"."""
    return (slug or "").lower().startswith(("na-", "ontap-", "dellemc-", "powermax-", "cv-", "academy-netapp-",
                                             "academy-dellemc-", "academy-commvault-"))


def _is_vmware_lab(slug: str, raw_type: str) -> bool:
    if _is_netapp_slug(slug):
        return False
    return raw_type == "vmware" or "vmware" in (slug or "").lower()


def _seed_state_from_vmware_vm(engine, session_id, slug: str) -> None:
    """Unified-server model: seed the backend RHEL shell so it IS the VMware VM
    the learner sees — same hostname, IP, CPU and RAM. That way the VM's console
    and the lab terminal are one server (hardware/reboots already bridge across).

    VMware-only and best-effort: any failure is logged and swallowed so it can
    never break provisioning of a lab. Pure-Linux labs never call this.
    """
    try:
        from apps.vmware_sim.engine import get_state, _ensure_session
        from apps.labs.provisioner.simulation.vmware_bridge import cross_tech_config

        sid = str(session_id)
        _ensure_session(sid, slug)
        inv = (get_state(sid, slug) or {}).get("inventory", {}) or {}
        vms = inv.get("vms") or []
        if not vms:
            return
        # Pick the VM this terminal represents: a cross-tech-pinned VM first, then
        # the graded target, then the first VM in the inventory.
        pin = (cross_tech_config(slug) or {}).get("vmware_vm")
        target = (inv.get("validation", {}) or {}).get("target_vm")
        vm = None
        for want in (pin, target):
            if want:
                vm = next((v for v in vms if v.get("name") == want), None)
                if vm:
                    break
        if vm is None:
            # Nothing names a VM for this lab: open the terminal on one that is running, not on whatever is listed first.
            vm = next((v for v in vms if v.get("power") != "poweredOff"), vms[0])

        state = engine.shell.state
        host = vm.get("hostname") or vm.get("name")
        if host:
            state.set_hostname(host)
        state.set_hardware(cpu=vm.get("cpu"), mem_mb=vm.get("memory_mb"))
        ip = vm.get("ip")
        if ip:
            state.set_host_ip(ip)
        try:
            from .simulation.server_identity import seed_from_vmware_vm
            seed_from_vmware_vm(sid, vm, role="primary")
        except Exception:
            logger.exception("ServerIdentity VMware seed skipped for session %s", session_id)
    except Exception:
        logger.exception("VMware VM seed skipped for session %s", session_id)


_EC2_TYPE_HW = {
    "t2.micro": (1, 1024),
    "t2.small": (1, 2048),
    "t3.micro": (2, 1024),
    "t3.small": (2, 2048),
    "t3.medium": (2, 4096),
    "t3.large": (2, 8192),
    "m5.large": (2, 8192),
    "m5.xlarge": (4, 16384),
}


def _seed_hostname_for_persona(engine, slug: str, raw_type: str) -> None:
    """Light-touch hostname seed for personas with no dedicated seed function.

    Best-effort: gives the AWX / monitoring lab terminal a hostname matching
    the console it is paired with (control-node / monitoring-node style)
    instead of the generic rhel-sim default, without changing CPU/RAM/IP.
    """
    low = (slug or "").lower()
    try:
        if "awx" in low or "tower" in low or raw_type == "ansible-awx":
            engine.shell.state.set_hostname("ansible-control")
        elif raw_type in ("monitoring", "grafana", "prometheus") or low.startswith(
            ("monitoring-", "grafana-", "prometheus-", "promql-", "alertmanager-", "loki-")
        ):
            engine.shell.state.set_hostname("monitoring-node")
    except Exception:
        logger.exception("Hostname seed skipped for slug %s", slug)


def _is_aws_lab(slug: str, raw_type: str) -> bool:
    low = (slug or "").lower()
    return (raw_type or "").lower() == "aws" or low.startswith(
        ("aws-", "ec2-", "s3-", "iam-", "academy-aws-")
    )


def _seed_state_from_aws_ec2(engine, session_id, slug: str) -> None:
    """Unified-server model (AWS): seed the lab terminal so it IS the primary EC2
    guest — hostname/IP/CPU/RAM match the instance the learner SSHs to from the
    AWS console. Best-effort; never breaks provisioning.
    """
    try:
        from apps.vmware_sim.aws_engine import get_state, _ensure

        sid = str(session_id)
        _ensure(sid, slug)
        state_inv = get_state(sid, slug) or {}
        # aws_engine.get_state wraps inventory under "state" (not top-level).
        inventory = state_inv.get("state") or state_inv
        instances = inventory.get("instances") or []
        if not instances:
            return
        # Prefer a running instance named in broken/goal hints, else first running, else first.
        want_names = set()
        broken = inventory.get("broken") or {}
        for key in ("require_stopped", "require_running"):
            if isinstance(broken.get(key), str):
                want_names.add(broken[key])
        tag = broken.get("require_tag") or {}
        if isinstance(tag, dict) and tag.get("name"):
            want_names.add(tag["name"])

        inst = None
        for name in want_names:
            inst = next((i for i in instances if i.get("name") == name), None)
            if inst:
                break
        if inst is None:
            inst = next((i for i in instances if i.get("state") == "running"), None) or instances[0]

        private_ip = inst.get("privateIp") or ""
        hostname = f"ip-{private_ip.replace('.', '-')}" if private_ip else (inst.get("name") or "ec2-sim")
        itype = (inst.get("type") or "t3.micro").lower()
        cpu, mem_mb = _EC2_TYPE_HW.get(itype, (2, 1024))

        shell_state = engine.shell.state
        shell_state.set_hostname(hostname)
        shell_state.set_hardware(cpu=cpu, mem_mb=mem_mb)
        if private_ip:
            shell_state.set_host_ip(private_ip)
        try:
            from .simulation.server_identity import seed_from_aws_instance
            seed_from_aws_instance(sid, inst, role="primary")
        except Exception:
            logger.exception("ServerIdentity AWS seed skipped for session %s", session_id)
    except Exception:
        logger.exception("AWS EC2 seed skipped for session %s", session_id)


def _is_azure_lab(slug: str, raw_type: str) -> bool:
    low = (slug or "").lower()
    return (raw_type or "").lower() == "azure" or low.startswith(("azure-", "academy-azure-", "az-"))


def _seed_state_from_azure_vm(engine, session_id, slug: str) -> None:
    """Unified-server model (Azure): seed the lab terminal so it IS the
    primary Azure VM — hostname/IP/vCPU/RAM match whatever the learner sees
    in the portal (and stay in sync on later resize via azure_bridge).
    """
    try:
        from apps.vmware_sim.azure_engine import get_state, _ensure, VM_SIZES

        sid = str(session_id)
        _ensure(sid, slug)
        state_inv = get_state(sid, slug) or {}
        state = state_inv.get("state") or state_inv
        vms = state.get("vms") or []
        if not vms:
            return
        vm = vms[0]
        size_info = VM_SIZES.get(vm.get("size") or "", {})
        cpu = size_info.get("vcpus") or 2
        mem_mb = int(size_info.get("ram_gb") or 4) * 1024
        private_ip = vm.get("private_ip") or ""

        shell_state = engine.shell.state
        shell_state.set_hostname(vm.get("name") or "vm-web01")
        shell_state.set_hardware(cpu=cpu, mem_mb=mem_mb)
        if private_ip:
            shell_state.set_host_ip(private_ip)
        try:
            from .simulation.server_identity import sync_azure_vm
            sync_azure_vm(sid, vm, vm_sizes=VM_SIZES)
        except Exception:
            logger.exception("ServerIdentity Azure seed skipped for session %s", session_id)
    except Exception:
        logger.exception("Azure VM seed skipped for session %s", session_id)


def _is_gcp_lab(slug: str, raw_type: str) -> bool:
    low = (slug or "").lower()
    return (raw_type or "").lower() == "gcp" or low.startswith(("gcp-", "academy-gcp-"))


def _seed_state_from_gcp_instance(engine, session_id, slug: str) -> None:
    """Unified-server model (GCP): seed the lab terminal so it IS the primary
    Compute Engine instance — hostname/IP/vCPU/RAM match whatever the learner
    sees in the console (and stay in sync on later machine-type change via
    gcp_bridge).
    """
    try:
        from apps.vmware_sim.gcp_engine import get_state, _ensure, MACHINE_TYPES

        sid = str(session_id)
        _ensure(sid, slug)
        state_inv = get_state(sid, slug) or {}
        state = state_inv.get("state") or state_inv
        instances = state.get("instances") or []
        if not instances:
            return
        inst = instances[0]
        size_info = MACHINE_TYPES.get(inst.get("machine_type") or "", {})
        cpu = size_info.get("vcpus") or 2
        mem_mb = int(size_info.get("ram_gb") or 4) * 1024
        internal_ip = inst.get("internal_ip") or ""

        shell_state = engine.shell.state
        shell_state.set_hostname(inst.get("name") or "web01")
        shell_state.set_hardware(cpu=cpu, mem_mb=mem_mb)
        if internal_ip:
            shell_state.set_host_ip(internal_ip)
        try:
            from .simulation.server_identity import sync_gcp_instance
            sync_gcp_instance(sid, inst, machine_types=MACHINE_TYPES)
        except Exception:
            logger.exception("ServerIdentity GCP seed skipped for session %s", session_id)
    except Exception:
        logger.exception("GCP instance seed skipped for session %s", session_id)


def _seed_gpu_identity_if_needed(engine, session_id, slug: str, sim_type: str) -> None:
    """Register a virtualized GPU node in ServerIdentity for GPU-track labs."""
    low = (slug or "").lower()
    if sim_type != "gpu" and "gpu" not in low and "nvidia" not in low:
        return
    try:
        from .simulation import server_identity as si
        healthy = bool(getattr(getattr(engine, "shell", None), "state", None) and engine.shell.state.gpu_healthy)
        hostname = getattr(engine.shell.state, "hostname", None) or "gpu-node-01"
        primary_ip = "10.20.40.10"
        for nic in getattr(engine.shell.state, "nics", []) or []:
            if getattr(nic, "ip", None) or (isinstance(nic, dict) and nic.get("ip")):
                primary_ip = getattr(nic, "ip", None) or nic.get("ip")
                break
        si.seed_gpu_node(
            str(session_id),
            hostname=hostname,
            primary_ip=primary_ip,
            healthy=healthy,
        )
        engine.lab_session_id = str(session_id)
    except Exception:
        logger.exception("GPU identity seed skipped for session %s", session_id)


def ensure_sim_session(lab_session) -> dict | None:
    """Re-register in-memory simulation state after worker restart."""
    session_id = str(lab_session.id)
    existing = get_sim_session(session_id)
    if existing:
        return existing

    scenario = lab_session.scenario
    resource_id = lab_session.container_id or lab_session.instance_id
    if not resource_id or not scenario:
        return None

    raw_type = getattr(scenario, "simulation_type", "generic") or "generic"
    tech_slug = ""
    try:
        tech = getattr(scenario, "technology", None)
        tech_slug = getattr(tech, "slug", "") or ""
    except Exception:
        tech_slug = ""
    from .simulation.sim_types import infer_sim_type
    sim_type = infer_sim_type(raw_type, slug=scenario.slug, technology=tech_slug)
    slug = scenario.slug
    snapshot = getattr(lab_session, "simulation_snapshot", None) or {}
    fresh = True
    # Prefer shared-cache blob (other worker) over empty/stale local, then DB JSONB.
    from .simulation.sim_persistence import cache_get_engine, restore_engine

    cached = cache_get_engine(session_id)
    if cached is not None:
        engine = cached
        fresh = False
    elif snapshot and snapshot.get("version") == 1:
        restored = restore_engine(snapshot)
        if restored:
            engine = restored
            fresh = False  # keep the persisted (already-seeded) state
        else:
            engine = UnifiedSimulationEngine(scenario_slug=slug, simulation_type=sim_type)
            _apply_initial_host_state(engine, slug)
    else:
        engine = UnifiedSimulationEngine(scenario_slug=slug, simulation_type=sim_type)
        _apply_initial_host_state(engine, slug)
    engine.lab_session_id = session_id
    if fresh and _is_vmware_lab(slug, raw_type):
        _seed_state_from_vmware_vm(engine, session_id, slug)
    elif fresh and _is_aws_lab(slug, raw_type):
        _seed_state_from_aws_ec2(engine, session_id, slug)
    elif fresh and _is_azure_lab(slug, raw_type):
        _seed_state_from_azure_vm(engine, session_id, slug)
    elif fresh and _is_gcp_lab(slug, raw_type):
        _seed_state_from_gcp_instance(engine, session_id, slug)
    if fresh:
        # Re-assert hosting persona after cloud seed (keeps Amazon Linux / DMI
        # even when EC2 seed rewrote hostname/IP/hardware).
        platform = "linux"
        try:
            from .simulation.hosting_persona import apply_hosting_persona, resolve_host_platform
            platform = resolve_host_platform(sim_type, slug, tech_slug=tech_slug)
            apply_hosting_persona(engine.shell.state, platform, slug=slug)
            engine.host_platform = platform
        except Exception:
            logger.exception("Hosting persona re-apply skipped for session %s", session_id)
        # Linux labs Hosted as VMware/AWS/… must appear in that console too.
        from apps.labs import crosstech
        # A cross-technology lab's consoles already hold the objects its ticket names; a mirrored guest would duplicate them.
        if platform in ("vmware", "aws", "azure", "gcp") and not crosstech.has_lab(slug) and not (
            _is_vmware_lab(slug, raw_type) or _is_aws_lab(slug, raw_type)
            or _is_azure_lab(slug, raw_type) or _is_gcp_lab(slug, raw_type)
        ):
            _seed_linux_guest_into_hosting_console(engine, session_id, slug, platform)
        _seed_gpu_identity_if_needed(engine, session_id, slug, sim_type)
        try:
            from .simulation.server_identity import seed_scenario_lab_servers
            decls = getattr(scenario, "lab_servers", None) or None
            seed_scenario_lab_servers(
                session_id,
                sim_type=sim_type,
                slug=slug,
                engine=engine,
                lab_servers=decls if isinstance(decls, list) and decls else None,
            )
        except Exception:
            logger.exception("LabServer seed skipped for session %s", session_id)
    else:
        platform = getattr(engine, "host_platform", None) or "linux"

    lab_hosts = lab_session.lab_hosts or _build_lab_hosts(scenario, resource_id, sim_type)
    if _should_use_ssh_client_default(scenario, sim_type):
        lab_hosts = _attach_ssh_client_host(lab_hosts, resource_id)
    elif len(lab_hosts) >= 2 and not any(h.get("name") == "ssh_client" for h in lab_hosts):
        lab_hosts = _attach_ssh_client_host(lab_hosts, resource_id)

    try:
        platform = getattr(engine, "host_platform", None) or platform
        lab_hosts = _annotate_lab_hosts_hosting(
            lab_hosts, platform, sim_type=sim_type, slug=slug, tech_slug=tech_slug
        )
    except Exception:
        pass

    if lab_hosts != (lab_session.lab_hosts or []):
        lab_session.lab_hosts = lab_hosts
        lab_session.save(update_fields=["lab_hosts"])

    register_sim_session(
        session_id,
        resource_id,
        sim_type,
        {
            "engine": engine,
            "scenario_slug": slug,
            "simulation_type": sim_type,
            "hosts": {h["name"]: h for h in lab_hosts},
            "host_ips": {h.get("ip", ""): h["name"] for h in lab_hosts if h.get("ip")},
            "validation_marker": f"/opt/fixitlab/sim-valid-{slug}",
        },
    )
    entry = get_sim_session(session_id)
    if entry:
        _wire_engine_hosts(engine, entry)
    logger.info("Rehydrated simulation session %s resource=%s", session_id, resource_id)
    return get_sim_session(session_id)


def evict_sim_stream(session_key: str, host_key: str = "primary", stream_key: str | None = None) -> None:
    """Remove one simulation stream (or all for host when stream_key omitted)."""
    entry = get_sim_session(session_key)
    if not entry:
        return
    streams = entry.get("streams") or {}
    if stream_key:
        holder = streams.pop(stream_key, None)
        if holder:
            try:
                holder.close()
            except Exception:
                pass
        return
    prefix = f"{session_key}:{host_key or 'primary'}"
    for key in list(streams.keys()):
        if key == prefix or key.startswith(f"{prefix}:"):
            holder = streams.pop(key)
            try:
                holder.close()
            except Exception:
                pass


def _is_gpu_node_lab(slug: str) -> bool:
    from apps.vmware_sim.gpu_labs import LABS
    return LABS.has_lab(slug or "")


class _GpuNodeLines:
    """Tab completion and `!!` history for the GPU node's prompt, which has no RHELShell behind it."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.state = SimpleNamespace(history=list(self._node().get("history", [])))

    def _node(self) -> dict:
        from apps.vmware_sim import gpu_engine
        entry = gpu_engine._load(self.session_id)
        return entry["state"] if entry else {}

    def complete_line(self, buf: str) -> tuple[list[str], str]:
        from apps.vmware_sim import gpu_shell
        cur = re.search(r"(\S*)$", buf).group(1)
        before = buf[: len(buf) - len(cur)].split()
        while before[:1] == ["sudo"]:
            before = before[1:]
        if (not before or before[-1] in ("|", ";", "&&", "||")) and "/" not in cur:
            return sorted(c for c in gpu_shell.COMMANDS if c.startswith(cur)), cur
        node = self._node()
        directory, slash, base = cur.rpartition("/")
        root = gpu_shell.norm(node, directory or ("/" if slash else "."))
        prefix = root.rstrip("/") + "/"
        found = set()
        for path in [*node.get("fs", {}), *node.get("dirs", [])]:
            if not path.startswith(prefix) or path == prefix:
                continue
            name, deeper, _ = path[len(prefix):].partition("/")
            if name.startswith(base) and (base.startswith(".") or not name.startswith(".")):
                folder = deeper or gpu_shell.is_dir(node, prefix + name)
                found.add(directory + slash + name + ("/" if folder else ""))
        return sorted(found), cur


def _gpu_node_stream(session_id: str, slug: str) -> SimulationStreamHolder:
    from apps.vmware_sim import gpu_engine

    hostname = gpu_engine.get_state(session_id, slug)["node"]["hostname"] or "gpu-node"

    opened = SimpleNamespace(editor=None)

    def handler(line: str) -> str:
        res = gpu_engine.apply_action(session_id, "cli", {"line": line})
        if res.get("editor"):
            def write(content, _force, path, shown=res["editor"]):
                saved = gpu_engine.apply_action(session_id, "editor_save", {"path": path or shown["path"], "content": content})
                return "" if saved.get("ok") else saved.get("error", "E212: Can't open file for writing")

            shown = {k: v for k, v in res["editor"].items() if k not in ("id", "path", "content")}
            opened.editor = EditorSession(res["editor"]["path"], res["editor"]["content"], writer=write, **shown)
        return res.get("output") if res.get("ok") else res.get("error", "")

    def prompt() -> str:
        entry = gpu_engine._load(session_id)
        cwd = entry["state"].get("cwd", "/root") if entry else "/root"
        return f"root@{hostname}:{'~' if cwd == '/root' else cwd}# "

    return SimulationStreamHolder(handler, prompt=prompt(), dynamic_prompt=prompt, banner=f"{hostname} - GPU node",
                                  get_editor_state=lambda: opened.editor,
                                  clear_editor=lambda: setattr(opened, "editor", None),
                                  completer=_GpuNodeLines(session_id))


class SimulationProvisioner:
    """Provisioner for lab_mode=simulation — one engine, scenario-driven behavior."""

    def provision(self, lab_session):
        scenario = lab_session.scenario
        raw_type = getattr(scenario, "simulation_type", "generic") or "generic"
        tech_slug = ""
        try:
            tech = getattr(scenario, "technology", None)
            tech_slug = getattr(tech, "slug", "") or ""
        except Exception:
            tech_slug = ""
        sim_type = infer_sim_type(raw_type, slug=scenario.slug, technology=tech_slug)
        slug = scenario.slug

        engine = UnifiedSimulationEngine(scenario_slug=slug, simulation_type=sim_type)
        engine.lab_session_id = str(lab_session.id)
        _apply_initial_host_state(engine, slug)
        resource_id = f"sim-{uuid.uuid4().hex[:12]}"

        lab_hosts = _build_lab_hosts(scenario, resource_id, sim_type)
        if _should_use_ssh_client_default(scenario, sim_type):
            lab_hosts = _attach_ssh_client_host(lab_hosts, resource_id)
        elif len(lab_hosts) >= 2:
            lab_hosts = _attach_ssh_client_host(lab_hosts, resource_id)

        if not _is_netapp_slug(slug) and ("vmware" in slug.lower() or raw_type == "vmware"):
            from apps.vmware_sim.engine import _ensure_session
            _ensure_session(str(lab_session.id), slug)
            _seed_state_from_vmware_vm(engine, lab_session.id, slug)
        elif _is_aws_lab(slug, raw_type):
            from apps.vmware_sim.aws_engine import _ensure as aws_ensure
            aws_ensure(str(lab_session.id), slug)
            _seed_state_from_aws_ec2(engine, lab_session.id, slug)
        elif _is_azure_lab(slug, raw_type):
            from apps.vmware_sim.azure_engine import _ensure as azure_ensure
            azure_ensure(str(lab_session.id), slug)
            _seed_state_from_azure_vm(engine, lab_session.id, slug)
        elif _is_gcp_lab(slug, raw_type):
            from apps.vmware_sim.gcp_engine import _ensure as gcp_ensure
            gcp_ensure(str(lab_session.id), slug)
            _seed_state_from_gcp_instance(engine, lab_session.id, slug)
        else:
            _seed_hostname_for_persona(engine, slug, raw_type)
            _seed_gpu_identity_if_needed(engine, lab_session.id, slug, sim_type)

        # Hosting persona + console mirror (Linux on VMware/AWS/Azure/GCP)
        platform = "linux"
        try:
            from .simulation.hosting_persona import apply_hosting_persona, resolve_host_platform
            platform = resolve_host_platform(sim_type, slug, tech_slug=tech_slug)
            apply_hosting_persona(engine.shell.state, platform, slug=slug)
            engine.host_platform = platform
        except Exception:
            logger.exception("Hosting persona skipped for session %s", lab_session.id)
        from apps.labs import crosstech
        if platform in ("vmware", "aws", "azure", "gcp") and not crosstech.has_lab(slug) and not (
            _is_vmware_lab(slug, raw_type) or _is_aws_lab(slug, raw_type)
            or _is_azure_lab(slug, raw_type) or _is_gcp_lab(slug, raw_type)
        ):
            _seed_linux_guest_into_hosting_console(engine, str(lab_session.id), slug, platform)

        try:
            lab_hosts = _annotate_lab_hosts_hosting(
                lab_hosts, platform, sim_type=sim_type, slug=slug, tech_slug=tech_slug
            )
        except Exception:
            pass
        lab_session.lab_hosts = lab_hosts
        lab_session.save(update_fields=["lab_hosts"])

        register_sim_session(
            str(lab_session.id),
            resource_id,
            sim_type,
            {
                "engine": engine,
                "scenario_slug": slug,
                "simulation_type": sim_type,
                "hosts": {h["name"]: h for h in lab_hosts},
                "host_ips": {h.get("ip", ""): h["name"] for h in lab_hosts if h.get("ip")},
                "validation_marker": f"/opt/fixitlab/sim-valid-{slug}",
                "host_platform": platform,
            },
        )
        entry = get_sim_session(str(lab_session.id))
        if entry:
            _wire_engine_hosts(engine, entry)

        # Scenario-scoped LabServer: terminal OS identity for this session only.
        try:
            from .simulation.server_identity import seed_scenario_lab_servers
            decls = getattr(scenario, "lab_servers", None) or None
            seed_scenario_lab_servers(
                str(lab_session.id),
                sim_type=sim_type,
                slug=slug,
                engine=engine,
                lab_servers=decls if isinstance(decls, list) and decls else None,
            )
        except Exception:
            logger.exception("LabServer seed skipped for session %s", lab_session.id)

        if slug.lower().startswith("ds-dashboard-") or raw_type == "data-dashboard":
            from apps.vmware_sim.datascience_engine import _ensure_session as _ensure_ds_session
            _ensure_ds_session(str(lab_session.id), slug)

        logger.info("Simulation lab %s persona=%s resource=%s", lab_session.id, sim_type, resource_id)
        return resource_id, f"sim-{slug}"

    def _setup_ssh_client_shell(self, engine, entry, hostname: str = "ssh-client") -> RHELShell:
        """Empty jump-box shell — NOT a clone of the Lab Server.

        Learners must ssh/telnet/ping to lab hosts by IP from here. Cloning the
        primary VFS made the jump box look like the Lab Server (same faults,
        same root shell tools), which defeated the SSH Client button.
        """
        cached = entry.get("state", {}).get("ssh_client_shell")
        if isinstance(cached, RHELShell):
            return cached
        from .simulation.rhel_os import RHELOSState

        client_state = RHELOSState(hostname=hostname, scenario_slug=entry["state"].get("scenario_slug", ""))
        client_state.users["labuser"] = SimUser(
            "labuser", 1002, 1002, "/home/labuser", "/bin/bash", "Lab SSH User",
        )
        if "root" not in client_state.users:
            client_state.users["root"] = SimUser("root", 0, 0, "/root", "/bin/bash", "root")
        client_state._mkdir("/home/labuser")
        client_state._mkdir("/home/labuser/.ssh")
        client_state._write_file(
            "/home/labuser/.ssh/id_rsa",
            # SIMULATED-CREDENTIAL: placeholder text, not key material
            "-----BEGIN OPENSSH PRIVATE KEY-----\n(lab-training-key)\n-----END OPENSSH PRIVATE KEY-----\n",
            mode="600",
        )
        client_state._write_file(
            "/home/labuser/.ssh/config",
            "Host *\n  StrictHostKeyChecking no\n  UserKnownHostsFile /dev/null\n",
            mode="600",
        )
        # Jump box only — minimal packages, no planted Lab Server faults.
        client_state._write_file(
            "/etc/motd",
            "FixitLab SSH Jump Box — use ssh/telnet/ping to reach lab servers by IP.\n",
        )
        client_state.set_prompt_user("labuser")
        client_state.set_host_ip("10.0.0.5")
        # Stamp session + platform so ping/ssh enforce inventory/power/cross-cloud
        # gates from the jump box the same way as the primary Lab Server shell.
        sid = str(entry.get("session_id") or "")
        if not sid:
            # register_sim_session keys the global map; recover from engine stamp.
            eng = entry.get("state", {}).get("engine")
            sid = str(getattr(getattr(getattr(eng, "shell", None), "state", None), "session_id", "") or "")
        client_state.session_id = sid
        slug = (entry["state"].get("scenario_slug") or "").lower()
        if "aws" in slug:
            client_state.host_platform = "aws"
        elif "azure" in slug:
            client_state.host_platform = "azure"
        elif "gcp" in slug:
            client_state.host_platform = "gcp"
        elif any(k in slug for k in ("maas", "ai-infra", "baremetal", "vyos", "lxd", "datacenter")):
            client_state.host_platform = "maas"
        else:
            client_state.host_platform = getattr(
                getattr(getattr(entry.get("state", {}).get("engine"), "shell", None), "state", None),
                "host_platform",
                "linux",
            ) or "linux"
        shell = RHELShell(
            state=client_state,
            scenario_slug=entry["state"].get("scenario_slug", ""),
            hostname=hostname,
        )
        shell._host_ips = entry["state"].get("host_ips", {})
        shell._host_names = entry["state"].get("hosts", {})
        shell._engine = entry["state"]["engine"]
        shell._scenario_slug = entry["state"].get("scenario_slug", "")
        register_modules(entry["state"]["engine"], shell)
        entry.setdefault("state", {})["ssh_client_shell"] = shell
        return shell

    def create_exec_stream(self, resource_id, session_key: str = "", host_key: str = "primary", tab: int = 1):
        from apps.labs.models import LabSession

        entry = get_sim_session(session_key)
        if not entry:
            try:
                lab_session = LabSession.objects.select_related("scenario").get(id=session_key)
            except LabSession.DoesNotExist:
                raise RuntimeError(f"Simulation session {session_key} not found")
            entry = ensure_sim_session(lab_session)
            if not entry:
                raise RuntimeError(f"Simulation session {session_key} not found")

        engine = entry["state"]["engine"]
        hk = host_key or "primary"
        stream_key = f"{session_key}:{hk}:{uuid.uuid4().hex[:8]}"
        first_stream = getattr(engine, "_stream_holder", None)

        if hk == "ssh_client":
            cached = entry.get("state", {}).get("ssh_client_shell")
            shell = cached if isinstance(cached, RHELShell) else self._setup_ssh_client_shell(engine, entry)
            holder = SimulationStreamHolder(
                shell.create_stream_handler(),
                prompt=shell.prompt,
                dynamic_prompt=lambda: shell.prompt,
                get_editor_state=lambda: shell.state.editor,
                clear_editor=lambda: setattr(shell.state, "editor", None),
                shell=shell,
                banner=(
                    "FixitLab SSH Jump Box\r\n"
                    " Empty shell — use ssh / telnet / ping to reach lab servers by IP.\r\n"
                    " Example: ssh -o StrictHostKeyChecking=no root@10.0.0.10"
                ),
            )
            entry.setdefault("streams", {})[stream_key] = holder
            holder._stream_key = stream_key
            if tab > 1:
                holder.open_tab()
            return holder.exec_id, holder

        if hk not in ("primary", "") and hk != "primary":
            hostname = hk
            # One shell per companion host, so a second tab (or a reconnect) sees the same machine.
            shells = entry["state"].setdefault("companion_shells", {})
            shell = shells.get(hk)
            if shell is None:
                host_meta = entry["state"].get("hosts", {}).get(hk, {})
                companion_state = engine.state.clone_for_host(hostname)
                shell = shells[hk] = RHELShell(
                    state=companion_state,
                    scenario_slug=entry["state"].get("scenario_slug", ""),
                    hostname=hostname,
                )
                shell._host_ips = entry["state"].get("host_ips", {})
                shell._host_names = entry["state"].get("hosts", {})
                shell._engine = engine
                _apply_companion_host_state(shell, hk, host_meta, entry["state"].get("scenario_slug", ""))
                register_modules(engine, shell)

            def get_ed():
                return shell.state.editor

            def clear_ed():
                shell.state.editor = None

            holder = SimulationStreamHolder(
                shell.create_stream_handler(),
                prompt=shell.prompt,
                dynamic_prompt=lambda: shell.prompt,
                get_editor_state=get_ed,
                clear_editor=clear_ed,
                shell=shell,
            )
        elif hk == "primary" and _is_gpu_node_lab(engine.scenario_slug):
            # The GPU console and the lab terminal are the same machine: without this the terminal shows a different
            # server, where nvidia-smi fails and nothing the learner types counts towards the lab.
            holder = _gpu_node_stream(session_key, engine.scenario_slug)
        else:
            _wire_engine_hosts(engine, entry)
            holder = engine.create_stream()

        entry.setdefault("streams", {})[stream_key] = holder
        holder._stream_key = stream_key
        if tab > 1:
            holder.open_tab()
            if first_stream is not None:
                engine._stream_holder = first_stream  # engine notices (boot countdown, teams) stay with the first tab
        return holder.exec_id, holder

    def execute_command(self, resource_id, command):
        # Only the grader script itself: a learner's healthcheck.sh or precheck.sh is an ordinary file.
        if re.search(r"(?<![\w.-])check\.sh\b", command or ""):
            return 127, "simulation: use validation_script"
        entry = get_sim_session_by_resource(resource_id)
        if not entry:
            from apps.labs.models import LabSession
            try:
                lab_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                entry = ensure_sim_session(lab_session)
            except LabSession.DoesNotExist:
                return 1, "simulation session not found"
        engine = entry.get("state", {}).get("engine") if entry else None
        if not engine:
            return 1, "simulation engine not ready"
        from .simulation.rhel_shell import RHELShell
        from .simulation.simulation_modules import register_modules
        shell = RHELShell(
            state=engine.shell.state,
            scenario_slug=entry["state"].get("scenario_slug", ""),
            hostname=engine.shell.state.hostname,
        )
        shell._engine = engine
        register_modules(engine, shell)
        cmd = (command or "").strip()
        if not cmd or cmd.startswith("#"):
            return 1, "no command to run"
        if cmd.lower() in ("reboot", "systemctl reboot", "init 6", "shutdown -r now") and hasattr(engine, "_reboot_from_shell"):
            return 0, engine._reboot_from_shell()  # a real reboot of the lab host (boot epoch, volatile state reset), as in the terminal
        out = shell.run(cmd) or ""
        code = getattr(shell.state, "last_exit_code", 0)
        return code, out

    def _task_context(self, resource_id, scenario_slug: str = ""):
        """(lab_session_id, slug, sim_type) for engines that publish per-task assertions, else None."""
        from apps.labs.models import LabSession
        try:
            lab_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
        except LabSession.DoesNotExist:
            return None
        scenario = lab_session.scenario
        slug = scenario_slug or (scenario.slug or "")
        sim_type = (getattr(scenario, "simulation_type", "") or "").lower()
        from apps.labs import crosstech
        if crosstech.has_lab(slug):
            return str(lab_session.id), slug, "cross"
        from .simulation.linux_labs import has_lab as _has_linux_lab
        if _has_linux_lab(slug):
            return str(lab_session.id), slug, "linux"
        from apps.vmware_sim.dcgpu_labs import LABS as _dcgpu_task_labs
        if _dcgpu_task_labs.has_lab(slug):
            return str(lab_session.id), slug, "dcgpu"
        from apps.vmware_sim.gpu_labs import LABS as _gpu_task_labs
        if _gpu_task_labs.has_lab(slug):
            return str(lab_session.id), slug, "gpu"
        if sim_type == "netapp" or slug.lower().startswith(("na-", "ontap-")):
            return str(lab_session.id), slug, "netapp"
        if sim_type == "dellemc" or slug.lower().startswith(("dellemc-", "powermax-")):
            return str(lab_session.id), slug, "dellemc"
        from apps.vmware_sim.cicd_labs import LABS as _cicd_task_labs
        if _cicd_task_labs.has_lab(slug):
            return str(lab_session.id), slug, "cicd"
        if _is_gcp_lab(slug, sim_type):
            from apps.vmware_sim.gcp_labs import LABS as _gcp_labs
            if _gcp_labs.has_lab(slug):
                return str(lab_session.id), slug, "gcp"
        from apps.vmware_sim.azure_labs import LABS as _AZ_LABS
        if _AZ_LABS.has_lab(slug):
            return str(lab_session.id), slug, "azure"
        from apps.vmware_sim.datacenter_labs import has_lab as _has_dc_lab
        if _has_dc_lab(slug):
            return str(lab_session.id), slug, "datacenter"
        from apps.vmware_sim.k8s_labs import LABS as _k8s_labs
        if _k8s_labs.has_lab(slug):
            return str(lab_session.id), slug, "k8s"
        from apps.vmware_sim.baremetal_labs import LABS as _BM_LABS
        if _BM_LABS.has_lab(slug):
            return str(lab_session.id), slug, "baremetal"
        from apps.vmware_sim.peoplesoft_labs import LABS as _ps_labs
        if _ps_labs.has_lab(slug):
            return str(lab_session.id), slug, "peoplesoft"
        from apps.vmware_sim.docker_labs import LABS as _docker_labs
        if _docker_labs.has_lab(slug):
            return str(lab_session.id), slug, "docker"
        from apps.vmware_sim.soc_labs import LABS as _soc_labs
        if _soc_labs.has_lab(slug):
            return str(lab_session.id), slug, "soc"
        from apps.vmware_sim.nmap_labs import LABS as _nmap_labs
        if _nmap_labs.has_lab(slug):
            return str(lab_session.id), slug, "nmap"
        from apps.vmware_sim.commvault_tasks import has_tasks as _has_cv_tasks
        if _has_cv_tasks(slug):
            return str(lab_session.id), slug, "commvault"
        from apps.vmware_sim.monitoring_labs import LABS as _mon_labs
        if _mon_labs.has_lab(slug):
            return str(lab_session.id), slug, "monitoring"
        from apps.vmware_sim.windows_labs import LABS as _WIN_LABS
        if _WIN_LABS.has_lab(slug):
            return str(lab_session.id), slug, "windows"
        from apps.vmware_sim.aws_labs import LABS as _AWS_LABS
        if _AWS_LABS.has_lab(slug):
            return str(lab_session.id), slug, "aws"
        from apps.vmware_sim.openstack_labs import LABS as _os_labs
        if _os_labs.has_lab(slug):
            return str(lab_session.id), slug, "openstack"
        from apps.vmware_sim.vmware_labs import has_lab as _has_vmware_lab
        if _has_vmware_lab(slug):
            return str(lab_session.id), slug, "vmware"
        from apps.vmware_sim.awx_labs import LABS as _awx_labs
        if _awx_labs.has_lab(slug):
            return str(lab_session.id), slug, "awx"
        from apps.vmware_sim.terraform_labs import LABS as _tf_labs
        if _tf_labs.has_lab(slug):
            return str(lab_session.id), slug, "terraform"
        from apps.vmware_sim.wireshark_labs import LABS as _ws_labs
        if _ws_labs.has_lab(slug):
            return str(lab_session.id), slug, "wireshark"
        from apps.vmware_sim.secops_labs import LABS as _secops_labs
        if _secops_labs.has_lab(slug):
            return str(lab_session.id), slug, "secops"
        from apps.vmware_sim.otel_labs import LABS as _otel_labs
        if _otel_labs.has_lab(slug):
            return str(lab_session.id), slug, "otel"
        from apps.vmware_sim.mesh_labs import LABS as _mesh_labs
        if _mesh_labs.has_lab(slug):
            return str(lab_session.id), slug, "mesh"
        from apps.vmware_sim.netlab_labs import LABS as _netlab_labs
        if _netlab_labs.has_lab(slug):
            return str(lab_session.id), slug, "netlab"
        return None

    def _linux_state(self, resource_id):
        """The simulated host's state for a graded Linux lab session (None when the session is gone)."""
        entry = get_sim_session_by_resource(resource_id)
        if not entry:
            from apps.labs.models import LabSession
            try:
                entry = ensure_sim_session(LabSession.objects.select_related("scenario").get(container_id=resource_id))
            except LabSession.DoesNotExist:
                entry = None
        engine = entry.get("state", {}).get("engine") if entry else None
        return engine.shell.state if engine else None

    def _linux_task_results(self, resource_id, slug):
        from .simulation.linux_labs import lab_task_results
        state = self._linux_state(resource_id)
        return lab_task_results(state, slug) if state is not None else None

    def _linux_validate_task(self, resource_id, slug, task_id):
        from .simulation.linux_labs import validate_linux_task
        state = self._linux_state(resource_id)
        return validate_linux_task(state, slug, task_id) if state is not None else None

    def task_results(self, resource_id, scenario_slug: str = ""):
        """Real per-objective results [{id,text,done,detail}] for labs that define them, else None."""
        ctx = self._task_context(resource_id, scenario_slug)
        if not ctx:
            return None
        sid, slug, kind = ctx
        if kind == "cross":
            from apps.labs import crosstech
            return crosstech.task_results(sid, slug, lambda: self._linux_state(resource_id))
        if kind == "linux":
            return self._linux_task_results(resource_id, slug)
        if kind == "dcgpu":
            from apps.vmware_sim.dcgpu_engine import lab_task_results as dcgpu_results
            return dcgpu_results(sid, slug)
        if kind == "gpu":
            from apps.vmware_sim.gpu_engine import lab_task_results as gpu_results
            return gpu_results(sid, slug)
        if kind == "netapp":
            from apps.vmware_sim.netapp_engine import _ensure as na_ensure, lab_task_results
            na_ensure(sid, slug)
            return lab_task_results(sid, slug)
        if kind == "dellemc":
            from apps.vmware_sim.dellemc_engine import _ensure as de_ensure, lab_task_results as de_results
            de_ensure(sid, slug)
            return de_results(sid, slug)
        if kind == "cicd":
            from apps.vmware_sim.cicd_engine import _ensure as ci_ensure, lab_task_results as ci_results
            ci_ensure(sid, slug)
            return ci_results(sid, slug)
        if kind == "gcp":
            from apps.vmware_sim.gcp_engine import _ensure as gcp_ensure, lab_task_results as gcp_results
            gcp_ensure(sid, slug)
            return gcp_results(sid, slug)
        if kind == "azure":
            from apps.vmware_sim.azure_engine import _ensure as az_ensure, lab_task_results as az_results
            az_ensure(sid, slug)
            return az_results(sid, slug)
        if kind == "datacenter":
            from apps.vmware_sim.datacenter_engine import _ensure as dc_ensure, lab_task_results as dc_results
            dc_ensure(sid, slug)
            return dc_results(sid, slug)
        if kind == "k8s":
            from apps.vmware_sim.k8s_engine import lab_task_results as k8s_results
            return k8s_results(sid, slug)
        if kind == "baremetal":
            from apps.vmware_sim.baremetal_engine import _ensure as bm_ensure, lab_task_results as bm_results
            bm_ensure(sid, slug)
            return bm_results(sid, slug)
        if kind == "peoplesoft":
            from apps.vmware_sim.peoplesoft_engine import _ensure_session as ps_ensure, lab_task_results as ps_results
            ps_ensure(sid, slug)
            return ps_results(sid, slug)
        if kind == "docker":
            from apps.vmware_sim.docker_engine import lab_task_results as docker_results
            return docker_results(sid, slug)
        if kind == "nmap":
            from apps.vmware_sim.nmap_engine import _ensure_session as nmap_ensure, lab_task_results as nmap_results
            nmap_ensure(sid, slug)
            return nmap_results(sid, slug)
        if kind == "soc":
            from apps.vmware_sim.soc_engine import _ensure as soc_ensure, lab_task_results as soc_results
            soc_ensure(sid, slug)
            return soc_results(sid, slug)
        if kind == "commvault":
            from apps.vmware_sim.commvault_engine import _ensure as cv_ensure, lab_task_results as cv_results
            cv_ensure(sid, slug)
            return cv_results(sid, slug)
        if kind == "monitoring":
            from apps.vmware_sim.monitoring_engine import _ensure_session as mon_ensure, lab_task_results as mon_results
            mon_ensure(sid, slug)
            return mon_results(sid, slug)
        if kind == "aws":
            from apps.vmware_sim.aws_engine import _ensure as aws_ensure, lab_task_results as aws_results
            aws_ensure(sid, slug)
            return aws_results(sid, slug)
        if kind == "openstack":
            from apps.vmware_sim.openstack_engine import _ensure as os_ensure, lab_task_results as os_results
            os_ensure(sid, slug)
            return os_results(sid, slug)
        if kind == "windows":
            from apps.vmware_sim.windows_engine import lab_task_results as win_results
            return win_results(sid, slug)
        if kind == "wireshark":
            from apps.vmware_sim.wireshark_engine import _ensure as ws_ensure, lab_task_results as ws_results
            ws_ensure(sid, slug)
            return ws_results(sid, slug)
        if kind == "otel":
            from apps.vmware_sim.otel_engine import _ensure as otel_ensure, lab_task_results as otel_results
            otel_ensure(sid, slug)
            return otel_results(sid, slug)
        if kind == "mesh":
            from apps.vmware_sim.mesh_engine import _ensure as mesh_ensure, lab_task_results as mesh_results
            mesh_ensure(sid, slug)
            return mesh_results(sid, slug)
        if kind == "vmware":
            from apps.vmware_sim.engine import vmware_lab_task_results
            return vmware_lab_task_results(sid, slug)
        if kind == "awx":
            from apps.vmware_sim.awx_engine import _ensure as awx_ensure, lab_task_results as awx_results
            awx_ensure(sid, slug)
            return awx_results(sid, slug)
        if kind == "terraform":
            from apps.vmware_sim.terraform_engine import _ensure as tf_ensure, lab_task_results as tf_results
            tf_ensure(sid, slug)
            return tf_results(sid, slug)
        if kind == "secops":
            from apps.vmware_sim.secops_engine import _ensure as sec_ensure, lab_task_results as sec_results
            sec_ensure(sid, slug)
            return sec_results(sid, slug)
        if kind == "netlab":
            from apps.vmware_sim.netlab_engine import _ensure as nl_ensure, lab_task_results as nl_results
            nl_ensure(sid, slug)
            return nl_results(sid, slug)
        return None

    def validate_task(self, resource_id, scenario_slug: str, task_id: str):
        """(passed, message) for ONE task of a lab, or None when the lab has no per-task checks."""
        ctx = self._task_context(resource_id, scenario_slug)
        if not ctx:
            return None
        sid, slug, kind = ctx
        if kind == "cross":
            from apps.labs import crosstech
            return crosstech.validate_task(sid, slug, task_id, lambda: self._linux_state(resource_id))
        if kind == "linux":
            return self._linux_validate_task(resource_id, slug, task_id)
        if kind == "dcgpu":
            from apps.vmware_sim.dcgpu_engine import validate_dcgpu_task
            return validate_dcgpu_task(sid, slug, task_id)
        if kind == "gpu":
            from apps.vmware_sim.gpu_engine import validate_gpu_task
            return validate_gpu_task(sid, slug, task_id)
        if kind == "netapp":
            from apps.vmware_sim.netapp_engine import _ensure as na_ensure, validate_netapp_task
            na_ensure(sid, slug)
            return validate_netapp_task(sid, slug, task_id)
        if kind == "dellemc":
            from apps.vmware_sim.dellemc_engine import _ensure as de_ensure, validate_dellemc_task
            de_ensure(sid, slug)
            return validate_dellemc_task(sid, slug, task_id)
        if kind == "cicd":
            from apps.vmware_sim.cicd_engine import _ensure as ci_ensure, validate_cicd_task
            ci_ensure(sid, slug)
            return validate_cicd_task(sid, slug, task_id)
        if kind == "gcp":
            from apps.vmware_sim.gcp_engine import _ensure as gcp_ensure, validate_gcp_task
            gcp_ensure(sid, slug)
            return validate_gcp_task(sid, slug, task_id)
        if kind == "azure":
            from apps.vmware_sim.azure_engine import _ensure as az_ensure, validate_azure_task
            az_ensure(sid, slug)
            return validate_azure_task(sid, slug, task_id)
        if kind == "datacenter":
            from apps.vmware_sim.datacenter_engine import _ensure as dc_ensure, validate_datacenter_task
            dc_ensure(sid, slug)
            return validate_datacenter_task(sid, slug, task_id)
        if kind == "k8s":
            from apps.vmware_sim.k8s_engine import validate_k8s_task
            return validate_k8s_task(sid, slug, task_id)
        if kind == "baremetal":
            from apps.vmware_sim.baremetal_engine import _ensure as bm_ensure, validate_baremetal_task
            bm_ensure(sid, slug)
            return validate_baremetal_task(sid, slug, task_id)
        if kind == "peoplesoft":
            from apps.vmware_sim.peoplesoft_engine import _ensure_session as ps_ensure, validate_peoplesoft_task
            ps_ensure(sid, slug)
            return validate_peoplesoft_task(sid, slug, task_id)
        if kind == "docker":
            from apps.vmware_sim.docker_engine import validate_docker_task
            return validate_docker_task(sid, slug, task_id)
        if kind == "nmap":
            from apps.vmware_sim.nmap_engine import _ensure_session as nmap_ensure, validate_nmap_task
            nmap_ensure(sid, slug)
            return validate_nmap_task(sid, slug, task_id)
        if kind == "soc":
            from apps.vmware_sim.soc_engine import _ensure as soc_ensure, validate_soc_task
            soc_ensure(sid, slug)
            return validate_soc_task(sid, slug, task_id)
        if kind == "commvault":
            from apps.vmware_sim.commvault_engine import _ensure as cv_ensure, validate_commvault_task
            cv_ensure(sid, slug)
            return validate_commvault_task(sid, slug, task_id)
        if kind == "monitoring":
            from apps.vmware_sim.monitoring_engine import _ensure_session as mon_ensure, validate_monitoring_task
            mon_ensure(sid, slug)
            return validate_monitoring_task(sid, slug, task_id)
        if kind == "aws":
            from apps.vmware_sim.aws_engine import _ensure as aws_ensure, validate_aws_task
            aws_ensure(sid, slug)
            return validate_aws_task(sid, slug, task_id)
        if kind == "openstack":
            from apps.vmware_sim.openstack_engine import _ensure as os_ensure, validate_openstack_task
            os_ensure(sid, slug)
            return validate_openstack_task(sid, slug, task_id)
        if kind == "windows":
            from apps.vmware_sim.windows_engine import validate_windows_task
            return validate_windows_task(sid, slug, task_id)
        if kind == "wireshark":
            from apps.vmware_sim.wireshark_engine import _ensure as ws_ensure, validate_wireshark_task
            ws_ensure(sid, slug)
            return validate_wireshark_task(sid, slug, task_id)
        if kind == "otel":
            from apps.vmware_sim.otel_engine import _ensure as otel_ensure, validate_otel_task
            otel_ensure(sid, slug)
            return validate_otel_task(sid, slug, task_id)
        if kind == "mesh":
            from apps.vmware_sim.mesh_engine import _ensure as mesh_ensure, validate_mesh_task
            mesh_ensure(sid, slug)
            return validate_mesh_task(sid, slug, task_id)
        if kind == "vmware":
            from apps.vmware_sim.engine import validate_vmware_task
            return validate_vmware_task(sid, slug, task_id)
        if kind == "awx":
            from apps.vmware_sim.awx_engine import _ensure as awx_ensure, validate_awx_task
            awx_ensure(sid, slug)
            return validate_awx_task(sid, slug, task_id)
        if kind == "terraform":
            from apps.vmware_sim.terraform_engine import _ensure as tf_ensure, validate_terraform_task
            tf_ensure(sid, slug)
            return validate_terraform_task(sid, slug, task_id)
        if kind == "secops":
            from apps.vmware_sim.secops_engine import _ensure as sec_ensure, validate_secops_task
            sec_ensure(sid, slug)
            return validate_secops_task(sid, slug, task_id)
        if kind == "netlab":
            from apps.vmware_sim.netlab_engine import _ensure as nl_ensure, validate_netlab_task
            nl_ensure(sid, slug)
            return validate_netlab_task(sid, slug, task_id)
        return None

    def run_validation(self, resource_id, validation_script, scenario_slug: str = ""):
        entry = get_sim_session_by_resource(resource_id)
        if not entry:
            from apps.labs.models import LabSession
            try:
                lab_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                entry = ensure_sim_session(lab_session)
            except LabSession.DoesNotExist:
                entry = None
        engine = entry.get("state", {}).get("engine") if entry else None
        slug = scenario_slug or (entry.get("state", {}).get("scenario_slug", "") if entry else "")
        sim_type = (entry.get("state", {}).get("simulation_type", "") if entry else "") or ""
        low_slug = (slug or "").lower()
        # Cross-technology labs: every side (console and, where present, the Linux host) must be solved.
        from apps.labs import crosstech
        if crosstech.has_lab(low_slug):
            from apps.labs.models import LabSession as _CrossLab
            try:
                _xl = _CrossLab.objects.get(container_id=resource_id)
            except _CrossLab.DoesNotExist:
                return False, "Lab session not found"
            return crosstech.validate(str(_xl.id), low_slug, lambda: self._linux_state(resource_id))
        # Graded GPU-node and AI-infrastructure labs (gn-*, inf-*): graded on the modelled GPU node. Registry slugs reach the grader
        # first because their slugs contain substrings ("gpu", "vllm", "triton", "k8s") that other branches below claim.
        from apps.vmware_sim.dcgpu_labs import LABS as _DCGPU_LABS
        if _DCGPU_LABS.has_lab(low_slug):
            from apps.labs.models import LabSession as _DcGpuLab
            from apps.vmware_sim.dcgpu_engine import validate_dcgpu_lab as _vdcgpu
            try:
                _dgl = _DcGpuLab.objects.get(container_id=resource_id)
                return _vdcgpu(str(_dgl.id), slug)
            except _DcGpuLab.DoesNotExist:
                return False, "GPU hall simulation session not found"
        from apps.vmware_sim.gpu_labs import LABS as _GPU_LABS
        if _GPU_LABS.has_lab(low_slug):
            from apps.labs.models import LabSession as _GpuLab
            from apps.vmware_sim.gpu_engine import validate_gpu_lab as _vgpu
            try:
                _gl = _GpuLab.objects.get(container_id=resource_id)
                return _vgpu(str(_gl.id), slug)
            except _GpuLab.DoesNotExist:
                return False, "GPU simulation session not found"
        # Graded OpenTelemetry (otel-*) and service-mesh (mesh-*) labs: slug substrings such as "mesh", "tls" or "retry" appear in other
        # technologies' branches below, so these registries are consulted first.
        from apps.vmware_sim.otel_labs import LABS as _OTEL_LABS
        from apps.vmware_sim.mesh_labs import LABS as _MESH_LABS
        for _reg, _kind in ((_OTEL_LABS, "otel"), (_MESH_LABS, "mesh")):
            if _reg.has_lab(low_slug):
                from apps.labs.models import LabSession as _CfgLab
                try:
                    _cl = _CfgLab.objects.get(container_id=resource_id)
                except _CfgLab.DoesNotExist:
                    return False, "Configuration lab session not found"
                if _kind == "otel":
                    from apps.vmware_sim.otel_engine import _ensure as _cfg_ensure, validate_otel_lab as _cfg_validate
                else:
                    from apps.vmware_sim.mesh_engine import _ensure as _cfg_ensure, validate_mesh_lab as _cfg_validate
                _cfg_ensure(str(_cl.id), slug)
                return _cfg_validate(str(_cl.id), slug)
        # Graded Linux labs (lx-*, sh-*): graded on the simulated host's state, or by running the learner's script.
        from .simulation.linux_labs import has_lab as _has_linux_lab, validate_linux_lab as _validate_linux_lab
        if _has_linux_lab(slug):
            _lx_state = self._linux_state(resource_id)
            if _lx_state is None:
                return False, "Linux lab session not found"
            return _validate_linux_lab(_lx_state, slug)
        # Graded CI/CD (DevOps) and GitOps labs live in the cicd_labs registry.
        from apps.vmware_sim.cicd_labs import LABS as _CICD_LABS
        if _CICD_LABS.has_lab(low_slug):
            from apps.labs.models import LabSession as _CicdLab
            from apps.vmware_sim.cicd_engine import validate_cicd_lab as _vcicd, _ensure as _cicd_ensure
            try:
                _cl = _CicdLab.objects.get(container_id=resource_id)
                _cicd_ensure(str(_cl.id), slug)
                return _vcicd(str(_cl.id), slug)
            except _CicdLab.DoesNotExist:
                return False, "CI/CD simulation session not found"
        # Graded security-workbench labs (sec-*, dso-*: vulnerable code, TLS/headers/IAM/secrets and CI-pipeline labs) are graded by
        # running the learner's files against hidden attack and legitimate-use cases; they must reach their grader before any
        # slug-substring branch below (several dso-* slugs contain words such as "provenance" or "cosign").
        from apps.vmware_sim.secops_labs import LABS as _SECOPS_LABS
        if _SECOPS_LABS.has_lab(low_slug):
            from apps.labs.models import LabSession as _SecLab
            from apps.vmware_sim.secops_engine import validate_secops_lab as _vsec, _ensure as _sec_ensure
            try:
                _sl = _SecLab.objects.get(container_id=resource_id)
                _sec_ensure(str(_sl.id), slug)
                return _vsec(str(_sl.id), slug)
            except _SecLab.DoesNotExist:
                return False, "Security workbench session not found"
        # Graded Windows Server labs (registry slugs such as dns-*, dhcp-*, gpo-*, smb-*, ntfs-*) must reach the Windows
        # grader before any slug-substring branch below can claim them.
        from apps.vmware_sim.windows_labs import LABS as _WIN_LABS
        if _WIN_LABS.has_lab(low_slug):
            from apps.labs.models import LabSession as _WinLab
            from apps.vmware_sim.windows_engine import validate_windows_lab as _vwl, _ensure_session as _win_ensure
            try:
                _wl = _WinLab.objects.get(container_id=resource_id)
                _win_ensure(str(_wl.id), slug)
                return _vwl(str(_wl.id), slug)
            except _WinLab.DoesNotExist:
                return False, "Windows Server simulation session not found"
        # Graded networking labs (net-*): graded on the computed reachability and configuration of the network model.
        from apps.vmware_sim.netlab_labs import LABS as _NETLAB_LABS
        if _NETLAB_LABS.has_lab(low_slug):
            from apps.labs.models import LabSession as _NlLab
            from apps.vmware_sim.netlab_engine import validate_netlab_lab as _vnl, _ensure_session as _nl_ensure
            try:
                _nl = _NlLab.objects.get(container_id=resource_id)
                _nl_ensure(str(_nl.id), slug)
                return _vnl(str(_nl.id), slug)
            except _NlLab.DoesNotExist:
                return False, "Network lab simulation session not found"
        # Graded Kubernetes labs (k8s_labs registry) are graded on the live object-model cluster and nothing else.
        from apps.vmware_sim.k8s_labs import LABS as _K8S_LABS
        if _K8S_LABS.has_lab(low_slug):
            from apps.labs.models import LabSession as _K8sLab
            from apps.vmware_sim.k8s_engine import validate_k8s_lab as _vk8s
            try:
                _kl = _K8sLab.objects.get(container_id=resource_id)
                return _vk8s(str(_kl.id), slug)
            except _K8sLab.DoesNotExist:
                return False, "Kubernetes lab session not found"
        # Cross-technology LINUX/K8s labs whose slug merely CONTAINS "vmware"
        # (e.g. linux-lvm-extend-vmware-disk-rescan) are NOT pure vCenter labs:
        # the VMware step is one leg, but the graded objective lives in the RHEL
        # terminal engine. Routing them to validate_vmware_lab auto-passed on the
        # fresh vCenter world (the generic "issue resolved" fall-through) — a
        # fail-open grader. Let them fall through to validate_simulation_state,
        # which carries the correct fail-closed cross-tech logic (disk revealed +
        # PV/VG/LV extended, NIC configured, guest reset + service healthy).
        try:
            from apps.labs.provisioner.simulation.vmware_bridge import (
                is_cross_tech_scenario as _is_cross_tech,
            )
        except Exception:  # pragma: no cover - defensive
            _is_cross_tech = lambda _s: False  # noqa: E731
        # A vSphere lab is identified by its scenario's simulation type or its registry entry, never only by the
        # word "vmware" in its slug (vm-*, esxi-*, datastore-*, vcenter-*, vsan-* labs have none).
        from apps.labs.models import LabSession as _VmLabSession
        from apps.vmware_sim.vmware_labs import has_lab as _has_vmware_lab
        _vm_sim_type = ""
        try:
            _vm_sim_type = (_VmLabSession.objects.select_related("scenario").get(container_id=resource_id)
                            .scenario.simulation_type or "").lower()
        except Exception:
            pass
        _is_vsphere = _has_vmware_lab(low_slug) or _vm_sim_type == "vmware" or "vmware" in low_slug
        if _is_vsphere and not _is_cross_tech(low_slug) and not _is_netapp_slug(low_slug):
            from apps.labs.models import LabSession
            from apps.vmware_sim.engine import validate_vmware_lab, _ensure_session
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                _ensure_session(str(lab_session.id), slug)
                return validate_vmware_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "VMware simulation session not found"
        if low_slug.startswith("nmap-") or sim_type == "nmap":
            from apps.labs.models import LabSession
            from apps.vmware_sim.nmap_engine import validate_nmap_lab, _ensure_session
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                _ensure_session(str(lab_session.id), slug)
                return validate_nmap_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Nmap simulation session not found"
        from apps.vmware_sim.wireshark_labs import LABS as _ws_registry
        if low_slug.startswith("wireshark-") or sim_type == "wireshark" or _ws_registry.has_lab(low_slug):
            from apps.labs.models import LabSession
            from apps.vmware_sim.wireshark_engine import validate_wireshark_lab, _ensure_session
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                _ensure_session(str(lab_session.id), slug)
                return validate_wireshark_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Wireshark simulation session not found"
        # ai-agent normalizes to "generic", so gate on the slug prefix OR the RAW
        # (pre-normalize) simulation_type. Read the raw type off the scenario when
        # the cached entry doesn't carry it (e.g. after a worker restart).
        _raw_agent_type = sim_type
        if not _raw_agent_type or _raw_agent_type == "generic":
            from apps.labs.models import LabSession
            try:
                _agent_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_agent_type = (getattr(_agent_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_agent_type = ""
        if low_slug.startswith("agent-") or _raw_agent_type == "ai-agent":
            from apps.labs.models import LabSession
            from apps.vmware_sim.aiml_engine import validate_aiml_lab, _ensure_session
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                _ensure_session(str(lab_session.id), slug)
                return validate_aiml_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Agent simulation session not found"
        # windows-server normalizes to "generic", so gate on the slug prefix
        # (win-gui-, reliable) OR the RAW (pre-normalize) simulation_type read off
        # the scenario when the cached entry doesn't carry it (e.g. worker restart).
        _raw_win_type = sim_type
        if not _raw_win_type or _raw_win_type == "generic":
            from apps.labs.models import LabSession
            try:
                _win_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_win_type = (getattr(_win_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_win_type = ""
        if (
            low_slug.startswith(("win-gui-", "windows-", "academy-windows-"))
            or _raw_win_type in ("windows", "windows-server")
        ):
            # audit P0-2: the whole Windows track carries simulation_type
            # "windows" (not "windows-server") and slugs like academy-windows-*;
            # gate on the raw type + those prefixes so "Check" routes to the
            # Windows grader instead of falling through to the Linux validator.
            from apps.labs.models import LabSession
            from apps.vmware_sim.windows_engine import validate_windows_lab, _ensure_session
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                _ensure_session(str(lab_session.id), slug)
                return validate_windows_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Windows Server simulation session not found"
        # peoplesoft normalizes to "generic"; gate on the slug prefix (ps-, reliable)
        # OR the RAW (pre-normalize) simulation_type read off the scenario.
        _raw_ps_type = sim_type
        if not _raw_ps_type or _raw_ps_type == "generic":
            from apps.labs.models import LabSession
            try:
                _ps_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_ps_type = (getattr(_ps_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_ps_type = ""
        if low_slug.startswith(("ps-", "psft-")) or _raw_ps_type == "peoplesoft":
            from apps.labs.models import LabSession
            from apps.vmware_sim.peoplesoft_engine import validate_peoplesoft_lab, _ensure_session
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                _ensure_session(str(lab_session.id), slug)
                return validate_peoplesoft_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "PeopleSoft simulation session not found"
        # Graded Docker labs (dock-*): graded on the container-runtime model. The older docker-* / academy-docker-*
        # scenarios are terminal labs and keep the terminal grader below.
        from apps.vmware_sim.docker_labs import LABS as _docker_labs
        # docker-secrets-in-env is graded on the same engine by its own state rule (mounted secret, no plaintext env).
        if _docker_labs.has_lab(low_slug) or low_slug == "docker-secrets-in-env":
            from apps.labs.models import LabSession
            from apps.vmware_sim.docker_engine import validate_docker_lab, _ensure_session as docker_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                docker_ensure(str(lab_session.id), slug)
                return validate_docker_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Docker simulation session not found"
        # data-dashboard normalizes to "generic", so gate on the slug prefix OR the
        # RAW (pre-normalize) simulation_type read off the scenario.
        if low_slug.startswith("ds-dashboard-"):
            from apps.labs.models import LabSession
            from apps.vmware_sim.datascience_engine import validate_datascience_lab, _ensure_session
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                _ensure_session(str(lab_session.id), slug)
                return validate_datascience_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Data dashboard simulation session not found"
        from apps.labs.models import LabSession
        try:
            _ds_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
            _raw_sim_type = (getattr(_ds_session.scenario, "simulation_type", "") or "")
        except LabSession.DoesNotExist:
            _ds_session = None
            _raw_sim_type = ""
        if _raw_sim_type == "data-dashboard" and _ds_session is not None:
            from apps.vmware_sim.datascience_engine import validate_datascience_lab, _ensure_session
            _ensure_session(str(_ds_session.id), slug)
            return validate_datascience_lab(str(_ds_session.id), slug)
        _raw_awx_type = sim_type
        if not _raw_awx_type or _raw_awx_type == "generic":
            from apps.labs.models import LabSession
            try:
                _awx_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_awx_type = (getattr(_awx_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_awx_type = ""
        from apps.vmware_sim.awx_labs import LABS as _awx_labs_reg
        from apps.vmware_sim import practice_composites as _composites
        _awx_by_name = ("awx" in low_slug or "tower" in low_slug) and low_slug not in _composites.table()
        if _awx_by_name or _raw_awx_type == "ansible-awx" or _awx_labs_reg.has_lab(low_slug):
            from apps.labs.models import LabSession
            from apps.vmware_sim.awx_engine import validate_awx_lab, _ensure as awx_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                awx_ensure(str(lab_session.id), slug)
                return validate_awx_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "AWX simulation session not found"
        # Commvault CommCell (backup/restore). Raw simulation_type "commvault"
        # may normalize to "generic"; gate on that OR a commvault-* slug.
        _raw_cv_type = sim_type
        if not _raw_cv_type or _raw_cv_type == "generic":
            from apps.labs.models import LabSession
            try:
                _cv_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_cv_type = (getattr(_cv_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_cv_type = ""
        if _raw_cv_type == "commvault" or low_slug.startswith(("commvault-", "cv-")):
            from apps.labs.models import LabSession
            from apps.vmware_sim.commvault_engine import validate_commvault_lab, _ensure as cv_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                cv_ensure(str(lab_session.id), slug)
                return validate_commvault_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Commvault simulation session not found"
        # NetApp ONTAP System Manager.
        _raw_na_type = sim_type
        if not _raw_na_type or _raw_na_type == "generic":
            from apps.labs.models import LabSession
            try:
                _na_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_na_type = (getattr(_na_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_na_type = ""
        if _raw_na_type == "netapp" or low_slug.startswith(("netapp-", "ontap-")):
            from apps.labs.models import LabSession
            from apps.vmware_sim.netapp_engine import validate_netapp_lab, _ensure as na_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                na_ensure(str(lab_session.id), slug)
                return validate_netapp_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "NetApp simulation session not found"
        # Dell EMC Unisphere / PowerMax.
        _raw_de_type = sim_type
        if not _raw_de_type or _raw_de_type == "generic":
            from apps.labs.models import LabSession
            try:
                _de_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_de_type = (getattr(_de_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_de_type = ""
        if _raw_de_type == "dellemc" or low_slug.startswith(("dellemc-", "powermax-")):
            from apps.labs.models import LabSession
            from apps.vmware_sim.dellemc_engine import validate_dellemc_lab, _ensure as de_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                de_ensure(str(lab_session.id), slug)
                return validate_dellemc_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Dell EMC simulation session not found"
        # Physical datacenter (DCIM) break/fix.
        _raw_dc_type = sim_type
        if not _raw_dc_type or _raw_dc_type == "generic":
            from apps.labs.models import LabSession
            try:
                _dc_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_dc_type = (getattr(_dc_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_dc_type = ""
        if _raw_dc_type == "datacenter" or low_slug.startswith(("datacenter-", "dc-")):
            from apps.labs.models import LabSession
            from apps.vmware_sim.datacenter_engine import validate_datacenter_lab, _ensure as dc_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                dc_ensure(str(lab_session.id), slug)
                return validate_datacenter_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Datacenter simulation session not found"
        # SOC / SIEM (cybersecurity) triage.
        _raw_soc_type = sim_type
        if not _raw_soc_type or _raw_soc_type == "generic":
            from apps.labs.models import LabSession
            try:
                _soc_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_soc_type = (getattr(_soc_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_soc_type = ""
        if _raw_soc_type == "soc" or low_slug.startswith("soc-"):
            from apps.labs.models import LabSession
            from apps.vmware_sim.soc_engine import validate_soc_lab, _ensure as soc_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                soc_ensure(str(lab_session.id), slug)
                return validate_soc_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "SOC simulation session not found"
        # Microsoft Azure Portal (VMs, NSGs, Managed Disks).
        _raw_az_type = sim_type
        if not _raw_az_type or _raw_az_type == "generic":
            from apps.labs.models import LabSession
            try:
                _az_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_az_type = (getattr(_az_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_az_type = ""
        if _raw_az_type == "azure" or low_slug.startswith(("azure-", "az-")):
            from apps.labs.models import LabSession
            from apps.vmware_sim.azure_engine import validate_azure_lab, _ensure as az_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                az_ensure(str(lab_session.id), slug)
                _az_ok, _az_msg = validate_azure_lab(str(lab_session.id), slug)
                # NO_VALIDATION_SCRIPT means the keyword-driven preset seeded no
                # console objective for this slug (117 of 147 academy-azure-*).
                # Fall through to the terminal sentinel sweep, which DOES plant a
                # per-slug broken file — same treatment academy-aws-* already gets.
                if not (not _az_ok and _az_msg == "NO_VALIDATION_SCRIPT"):
                    return _az_ok, _az_msg
            except LabSession.DoesNotExist:
                return False, "Azure simulation session not found"
        # Google Cloud Console (Compute Engine, VPC firewall, Persistent Disks).
        _raw_gcp_type = sim_type
        if not _raw_gcp_type or _raw_gcp_type == "generic":
            from apps.labs.models import LabSession
            try:
                _gcp_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_gcp_type = (getattr(_gcp_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_gcp_type = ""
        if _is_gcp_lab(slug, _raw_gcp_type):
            from apps.labs.models import LabSession
            from apps.vmware_sim.gcp_engine import validate_gcp_lab, _ensure as gcp_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                gcp_ensure(str(lab_session.id), slug)
                _gcp_ok, _gcp_msg = validate_gcp_lab(str(lab_session.id), slug)
                # Unseeded slug → terminal sentinel path, as for azure above.
                if not (not _gcp_ok and _gcp_msg == "NO_VALIDATION_SCRIPT"):
                    return _gcp_ok, _gcp_msg
            except LabSession.DoesNotExist:
                return False, "GCP simulation session not found"
        # OpenStack Horizon / CLI (Nova / Neutron / Cinder). Keyword overlays
        # seed broken markers for attach/power/launch labs; unmapped slugs
        # fall through to the terminal sentinel (audit §G6).
        _raw_os_type = sim_type
        if not _raw_os_type or _raw_os_type == "generic":
            from apps.labs.models import LabSession
            try:
                _os_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_os_type = (getattr(_os_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_os_type = ""
        if (
            _raw_os_type == "openstack"
            or low_slug.startswith(("openstack-", "academy-openstack-", "nova-", "cinder-", "neutron-"))
        ):
            from apps.labs.models import LabSession
            from apps.vmware_sim.openstack_engine import (
                validate_openstack_lab, _ensure as os_ensure,
            )
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                os_ensure(str(lab_session.id), slug)
                _os_ok, _os_msg = validate_openstack_lab(str(lab_session.id), slug)
                if not (not _os_ok and _os_msg == "NO_VALIDATION_SCRIPT"):
                    return _os_ok, _os_msg
            except LabSession.DoesNotExist:
                return False, "OpenStack simulation session not found"
        # Monitoring (Grafana / Prometheus observability). Legacy simulation_type
        # "monitoring"/"loki"/"alertmanager"/"promql" normalize to grafana/prometheus;
        # gate on the normalized persona, the RAW scenario type, or the slug. The
        # audit found this track was routed here but had NO validator, so "Check"
        # fell through to the generic path and could fail-open on a fresh world.
        _raw_mon_type = sim_type
        if not _raw_mon_type or _raw_mon_type == "generic":
            from apps.labs.models import LabSession
            try:
                _mon_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_mon_type = (getattr(_mon_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_mon_type = ""
        if (
            sim_type in ("grafana", "prometheus")
            or _raw_mon_type in ("monitoring", "grafana", "prometheus", "loki", "alertmanager", "promql")
            or low_slug.startswith(("monitoring-", "grafana-", "prometheus-", "promql-",
                                    "alertmanager-", "loki-"))
        ):
            from apps.labs.models import LabSession
            from apps.vmware_sim.monitoring_engine import (
                validate_monitoring_lab, _ensure_session as mon_ensure,
            )
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                mon_ensure(str(lab_session.id), slug)
                return validate_monitoring_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Monitoring simulation session not found"
        # CI/CD pipeline (DevOps) — `cicd_engine` intentionally NOT dispatched
        # here. It models a GUI-driven job DAG (image/needs/manual-gate/
        # failing-job faults) that only the CicdPipelineSim frontend can clear
        # via its own apply_action calls — and CicdPipelineSim is 100% local
        # React state today; it never calls the backend (see
        # docs/gap-analysis-infra.md G-06). A previous version of this dispatcher
        # intercepted every scenario whose simulation_type=="devops" OR whose
        # slug started with devops-/cicd-/pipeline-/gitlab-ci-/github-actions-
        # and routed it to validate_cicd_lab — but EVERY scenario in the devops
        # catalog (the entire simulation_type=="devops" set, ~30 hero-style
        # labs like cicd-pipeline-broken/gitlab-ci-runner-stuck, AND the
        # simulation_type=="generic" devops-*/academy-devops-* set, 150+ labs)
        # is actually terminal-only: it seeds a real git repo / gitlab-runner
        # config / Helm state via the separate in-memory DevOpsState object
        # (`glab ci`, `helm rollback`, `export KUBECONFIG`, ...) and is graded
        # by check.sh against real terminal state via validate_simulation_state
        # below (see CANONICAL_DEVOPS_CHECK). Intercepting them here meant
        # check.sh never ran and the lab could never pass no matter what the
        # learner did in the terminal — a fail-permanently regression, the
        # opposite failure mode from an auto-pass but just as broken. Until
        # CicdPipelineSim is wired to this engine AND a scenario explicitly
        # opts in (new dedicated simulation_type, not the already-overloaded
        # "devops" value), this branch stays disabled and every devops-track
        # scenario falls through to the terminal-based validator.
        _raw_tf_type = sim_type
        if not _raw_tf_type or _raw_tf_type == "generic":
            from apps.labs.models import LabSession
            try:
                _tf_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_tf_type = (getattr(_tf_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_tf_type = ""
        if _raw_tf_type == "terraform" or low_slug.startswith("terraform-"):
            from apps.labs.models import LabSession
            from apps.vmware_sim.terraform_engine import validate_terraform_lab, _ensure as tf_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                tf_ensure(str(lab_session.id), slug)
                return validate_terraform_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "IaC simulation session not found"
        _raw_bm_type = sim_type
        if not _raw_bm_type or _raw_bm_type == "generic":
            from apps.labs.models import LabSession
            try:
                _bm_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_bm_type = (getattr(_bm_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_bm_type = ""
        from apps.vmware_sim.baremetal_labs import LABS as _BM_LABS
        from apps.vmware_sim.baremetal_maas_goals import CONSOLE_SLUGS as _BM_CONSOLE
        if _raw_bm_type == "baremetal" and (_BM_LABS.has_lab(low_slug) or low_slug in _BM_CONSOLE
                                            or any(k in low_slug for k in ("maas", "lxd", "lxc", "kvm", "virsh", "ipmi"))):
            from apps.labs.models import LabSession
            from apps.vmware_sim.baremetal_engine import validate_baremetal_lab, _ensure as bm_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                bm_ensure(str(lab_session.id), slug)
                return validate_baremetal_lab(str(lab_session.id), slug)
            except LabSession.DoesNotExist:
                return False, "Bare metal simulation session not found"
        # AWS console simulator: sim_type "aws" OR aws-/ec2-/s3-/iam- slug.
        # Academy packs (academy-aws-*) used to be excluded wholesale because no
        # slug had a console objective. aws_engine._apply_academy_preset now
        # authors per-slug broken markers for 224 of the 420 packs, so those are
        # graded here against real console state. The remaining packs are
        # services this console models as read-only inventory
        # (aws_engine._ACADEMY_UNMAPPED_OK): they seed no marker, so
        # validate_aws_lab returns NO_VALIDATION_SCRIPT and we fall through to
        # the terminal sentinel sweep below — same treatment academy-azure-*
        # gets. Falling through (not returning) is what keeps an unmapped pack
        # solvable instead of stranded.
        _raw_aws_type = sim_type
        if not _raw_aws_type or _raw_aws_type == "generic":
            from apps.labs.models import LabSession
            try:
                _aws_session = LabSession.objects.select_related("scenario").get(container_id=resource_id)
                _raw_aws_type = (getattr(_aws_session.scenario, "simulation_type", "") or "")
            except LabSession.DoesNotExist:
                _raw_aws_type = ""
        if _raw_aws_type == "aws" or low_slug.startswith(("aws-", "ec2-", "s3-", "iam-", "academy-aws-")):
            from apps.labs.models import LabSession
            from apps.vmware_sim.aws_engine import validate_aws_lab, _ensure as aws_ensure
            try:
                lab_session = LabSession.objects.get(container_id=resource_id)
                aws_ensure(str(lab_session.id), slug)
                _aws_ok, _aws_msg = validate_aws_lab(str(lab_session.id), slug)
                # Unmapped academy packs return NO_VALIDATION_SCRIPT so we can
                # fall through to the terminal FIXED-OK sentinel. Returning that
                # message here would strand ~196 read-only-inventory packs
                # (audit measure-before-edit: the comment promised fallthrough;
                # an earlier edit returned unconditionally and broke it).
                if not (
                    (not _aws_ok)
                    and _aws_msg == "NO_VALIDATION_SCRIPT"
                    and low_slug.startswith("academy-aws-")
                ):
                    return _aws_ok, _aws_msg
            except LabSession.DoesNotExist:
                # No DB-backed session (ephemeral/preview provisioning). Academy
                # packs still have a terminal sentinel to grade against, so fall
                # through rather than stranding them on a dispatch-only error.
                if not low_slug.startswith("academy-aws-"):
                    return False, "AWS simulation session not found"
        script = resolve_simulation_validation_script(slug, validation_script or "")
        if engine and hasattr(engine, "state"):
            return validate_simulation_state(engine.state, script, engine=engine)
        if not script or is_trivial_validation_script(script):
            return False, "NO_VALIDATION_SCRIPT"
        return False, "Simulation session not found"

    def get_status(self, resource_id):
        if get_sim_session_by_resource(resource_id):
            return "running"
        from apps.labs.models import LabSession
        try:
            lab_session = LabSession.objects.get(container_id=resource_id, status="RUNNING")
            if ensure_sim_session(lab_session):
                return "running"
        except LabSession.DoesNotExist:
            pass
        return "stopped"

    def terminate(self, resource_id, session_id=None):
        if session_id:
            drop_sim_session(str(session_id))
        return True

    def terminate_lab(self, session):
        try:
            from apps.vmware_sim import terraform_engine as te

            te.clear_session(str(session.id))
        except Exception:  # noqa: BLE001
            pass
        try:
            from apps.vmware_sim import mesh_engine as _me, otel_engine as _oe

            _oe.drop_session(str(session.id))
            _me.drop_session(str(session.id))
        except Exception:  # noqa: BLE001
            pass
        try:
            from apps.labs.provisioner.simulation.vmware_bridge import clear as clear_vmware_bridge

            clear_vmware_bridge(str(session.id))
        except Exception:  # noqa: BLE001
            pass
        try:
            from apps.vmware_sim import aws_engine as ae

            ae.clear_session(str(session.id))
        except Exception:  # noqa: BLE001
            pass
        try:
            from apps.labs.provisioner.simulation.aws_bridge import clear as clear_aws_bridge

            clear_aws_bridge(str(session.id))
        except Exception:  # noqa: BLE001
            pass
        for engine_module in ("awx_engine", "commvault_engine", "netapp_engine", "dellemc_engine",
                               "datacenter_engine", "soc_engine", "azure_engine", "gcp_engine", "peoplesoft_engine",
                               "docker_engine", "monitoring_engine", "cicd_engine", "netlab_engine"):
            try:
                mod = __import__(f"apps.vmware_sim.{engine_module}", fromlist=["drop_session"])
                mod.drop_session(str(session.id))
            except Exception:  # noqa: BLE001
                pass
        try:
            from apps.labs.provisioner.simulation.azure_bridge import clear as clear_azure_bridge

            clear_azure_bridge(str(session.id))
        except Exception:  # noqa: BLE001
            pass
        try:
            from apps.labs.provisioner.simulation.gcp_bridge import clear as clear_gcp_bridge

            clear_gcp_bridge(str(session.id))
        except Exception:  # noqa: BLE001
            pass
        drop_sim_session(str(session.id))
        try:
            from .simulation import sim_store

            # A solved lab's consoles stay readable until the cache expires; a stopped one is removed outright.
            if session.status == "COMPLETED":
                sim_store.forget(session.id)
            else:
                sim_store.drop_environment(session.id)
        except Exception:  # noqa: BLE001
            logger.exception("Simulator state cleanup failed for session %s", session.id)

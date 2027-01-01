"""Resource lists for the engines on the durable store: what each one holds, in one shared vocabulary.

Every function takes an engine's stored entry and returns ``sim_store.resource`` rows. They only read. Common kinds:
server, subnet, firewall, disk, volume, lun, bucket, user, backup_client, backup_job. Common attrs: ``ip``,
``serial``, ``cidr``, ``size_gb``, ``role``, ``rules``.
"""
from __future__ import annotations

from .sim_store import resource


_UNITS = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3, "Ti": 1024**4, "K": 1000, "M": 1000**2, "G": 1000**3, "m": 0.001}


def quantity(value) -> float | None:
    """A Kubernetes quantity ("250m", "8Gi", "4") as a number, or None when it is not one."""
    text = str(value if value is not None else "").strip()
    for unit in ("Ki", "Mi", "Gi", "Ti", "K", "M", "G", "m"):
        if text.endswith(unit):
            text, factor = text[: -len(unit)], _UNITS[unit]
            break
    else:
        factor = 1
    try:
        return float(text) * factor
    except ValueError:
        return None


def percent(used, total) -> int | None:
    used, total = quantity(used), quantity(total)
    if used is None or not total:
        return None
    return min(100, max(0, round(100 * used / total)))


def usage(samples_cpu, samples_memory, source: str) -> dict:
    """The attrs that carry real utilisation figures of a resource, with where they come from."""
    cpu = [v for v in samples_cpu or [] if isinstance(v, (int, float))]
    memory = [v for v in samples_memory or [] if isinstance(v, (int, float))]
    if not cpu and not memory:
        return {}
    return {"cpu_samples": cpu[-24:], "memory_samples": memory[-24:], "usage_source": source}


def _state(entry) -> dict:
    return (entry or {}).get("state") or {}


def _rows(value) -> list[dict]:
    return [row for row in value or [] if isinstance(row, dict)]


class _Index:
    """Collects rows and remembers each one's id by the engine's own key, for ``depends_on``."""

    def __init__(self, engine: str):
        self.engine = engine
        self.out: list[dict] = []
        self.ids: dict[tuple[str, str], str] = {}
        self._seen: set[str] = set()

    def add(self, kind, name, status="up", *, key=None, depends_on=(), scope="", **attrs):
        if not name:
            return None
        row = resource(
            self.engine, kind, str(name), status, scope=scope,
            depends_on=[d for d in depends_on if d],
            attrs={k: v for k, v in attrs.items() if v not in (None, "")},
        )
        if row["id"] in self._seen:  # two engine objects with one name: keep both, told apart by the engine's key
            row["id"] = f"{row['id']}#{key or len(self.out)}"
        self._seen.add(row["id"])
        self.ids[(kind, str(key or name))] = row["id"]
        self.out.append(row)
        return row["id"]

    def ref(self, kind, key):
        return self.ids.get((kind, str(key)))


def _power(value: str, *, on=(), pending=()) -> str:
    low = str(value or "").lower()
    if low in on:
        return "up"
    return "pending" if low in pending else "down"


def _size(module: str, table: str, name, cpu: str, ram: str) -> dict:
    """{cpu, mem_mb} of a cloud instance size, from the engine's own catalogue."""
    from importlib import import_module

    row = getattr(import_module(f"apps.vmware_sim.{module}"), table).get(name) or {}
    return {"cpu": row[cpu], "mem_mb": int(row[ram] * 1024)} if cpu in row and ram in row else {}


def _unbridged_disks(entry, pairs: list, *machine) -> dict:
    """``disks`` for a machine the console's own disk bridge does not serve (it serves the lab's server only)."""
    from . import company_env

    return {} if company_env.lab_machine(entry.get("session_id"), *machine) else {"disks": pairs}


def _platform_extras(machine: dict, snapshots: list) -> dict:
    """Extra network adapters, the copies of the system disk and the restores from them, for the guest to follow."""
    return {"nics": [[n["name"], n["ip"]] for n in _rows(machine.get("extra_nics"))], "snapshots": snapshots,
            "reverts": machine.get("reverts"), "reverted_to": machine.get("reverted_to")}


def _protection(idx, data: str, name, protected: bool, how: str) -> None:
    """Whether a cloud data store has something to recover it from, as its own console has it now. Not a machine: it
    changes no health, it is what the company's backup view reads."""
    idx.add("protection", name, "up" if protected else "degraded", data=data, how=how)


def _disk_protection(idx, state: dict) -> None:
    taken = {s.get("source_disk") for s in _rows(state.get("snapshots"))}
    for disk in _rows(state.get("disks")):
        _protection(idx, "disk", disk.get("name"), disk.get("name") in taken, "snapshot")


def aws(entry) -> list[dict]:
    state, idx = _state(entry), _Index("aws")
    for sn in _rows(state.get("subnets")):
        idx.add("subnet", sn.get("id"), cidr=sn.get("cidr"), zone=sn.get("az"))
    for sg in _rows(state.get("securityGroups")):
        idx.add("firewall", sg.get("name") or sg.get("id"), key=sg.get("id"), rules=len(sg.get("inbound") or []))
    for vol in _rows(state.get("volumes")):
        idx.add("disk", vol.get("id"), size_gb=vol.get("size"), encrypted=vol.get("encrypted"))
    taken = {s.get("volumeId") for s in _rows(state.get("snapshots"))}
    for vol in _rows(state.get("volumes")):
        _protection(idx, "disk", vol.get("id"), vol.get("id") in taken, "EBS snapshot")
    for bucket in _rows(state.get("s3Buckets")):
        _protection(idx, "bucket", bucket.get("name"), bool(bucket.get("versioning")), "versioning")
    rds = (state.get("genericResources") or {}).get("rds") or {}
    for db in _rows(rds.get("databases")):
        # A snapshot made in this console belongs to its database by name; none is taken automatically here.
        held = any(str(db.get("name")) in str(s.get("name")) for s in _rows(rds.get("snapshots")))
        _protection(idx, "database", db.get("name"), held, "RDS snapshot")
    for inst in _rows(state.get("instances")):
        if inst.get("state") == "terminated":
            continue
        idx.add(
            "server", inst.get("name") or inst.get("id"), _power(inst.get("state"), on=("running",), pending=("pending", "rebooting")),
            key=inst.get("id"), ip=inst.get("privateIp"), public_ip=inst.get("publicIp"), size=inst.get("type"),
            **_unbridged_disks(entry, [[v["id"], v.get("size")] for v in _rows(state.get("volumes"))
                                      if v.get("attachedTo") == inst.get("id") and v.get("id") != inst.get("rootVolume")],
                               inst.get("id"), inst.get("name"), inst.get("privateIp")),
            uid=inst.get("id"), boots=inst.get("boots"),
            **_platform_extras(inst, [s.get("id") for s in _rows(state.get("snapshots"))
                                      if s.get("volumeId") and s.get("volumeId") == inst.get("rootVolume")]),
            **_size("aws_engine", "INSTANCE_TYPES", inst.get("type"), "vcpu", "memGiB"),
            depends_on=[idx.ref("subnet", inst.get("subnetId")), idx.ref("disk", inst.get("rootVolume"))]
            + [idx.ref("firewall", g) for g in inst.get("securityGroups") or []],
        )
    for bucket in _rows(state.get("s3Buckets")):
        idx.add("bucket", bucket.get("name"), public=bucket.get("publicAccess"))
    for user in _rows(state.get("iamUsers")):
        idx.add("user", user.get("name"), role=", ".join(user.get("policies") or user.get("groups") or []))
    return idx.out


def _data_disks(state: dict, machine: str, system=()) -> list[list]:
    return [[d["name"], d.get("size_gb")] for d in _rows(state.get("disks"))
            if d.get("attached_to") == machine and not d.get("boot") and d.get("name") not in system]


def azure(entry) -> list[dict]:
    state, idx = _state(entry), _Index("azure")
    for vnet in _rows(state.get("vnets")):
        for sn in _rows(vnet.get("subnets")):
            idx.add("subnet", sn.get("name"), scope=vnet.get("name") or "", key=f"{vnet.get('name')}/{sn.get('name')}",
                    cidr=sn.get("address_prefix"))
    for nsg in _rows(state.get("nsgs")):
        idx.add("firewall", nsg.get("name"), rules=len(nsg.get("rules") or []))
    for disk in _rows(state.get("disks")):
        idx.add("disk", disk.get("name"), size_gb=disk.get("size_gb"))
    for vm in _rows(state.get("vms")):
        idx.add(
            "server", vm.get("name"), _power(vm.get("power_state"), on=("running",), pending=("starting",)),
            ip=vm.get("private_ip"), public_ip=vm.get("public_ip"), size=vm.get("size"),
            uid=vm.get("id"), boots=vm.get("boots"),
            **_platform_extras(vm, [s.get("id") for s in _rows(state.get("snapshots"))
                                    if s.get("source_disk") and s.get("source_disk") == vm.get("os_disk")]), disks=_data_disks(state, vm.get("name"), system=(vm.get("os_disk"),)), **_size("azure_engine", "VM_SIZES", vm.get("size"), "vcpus", "ram_gb"),
            depends_on=[idx.ref("subnet", f"{vm.get('vnet')}/{vm.get('subnet')}"), idx.ref("firewall", vm.get("nsg")),
                        idx.ref("disk", vm.get("os_disk"))],
        )
    for sa in _rows(state.get("storage_accounts")):
        idx.add("bucket", sa.get("name"))
    for ra in _rows(state.get("role_assignments")):
        idx.add("user", ra.get("principal"), role=ra.get("role"), scope=ra.get("scope") or "")
    _disk_protection(idx, state)
    return idx.out


def gcp(entry) -> list[dict]:
    state, idx = _state(entry), _Index("gcp")
    for net in _rows(state.get("networks")):
        for sn in _rows(net.get("subnets")):
            idx.add("subnet", sn.get("name"), cidr=sn.get("range") or sn.get("cidr"))
    for fw in _rows(state.get("firewall_rules")):
        idx.add("firewall", fw.get("name"), action=fw.get("action"), ports=fw.get("protocols"))
    for disk in _rows(state.get("disks")):
        idx.add("disk", disk.get("name"), size_gb=disk.get("size_gb"))
    for inst in _rows(state.get("instances")):
        idx.add(
            "server", inst.get("name"), _power(inst.get("status"), on=("running",), pending=("provisioning", "staging")),
            ip=inst.get("internal_ip"), public_ip=inst.get("external_ip"), size=inst.get("machine_type"),
            uid=inst.get("id"), boots=inst.get("boots"), disks=_data_disks(state, inst.get("name")),
            **_platform_extras(inst, [s.get("name") for s in _rows(state.get("snapshots"))
                                      if s.get("source_disk") and s.get("source_disk") == inst.get("boot_disk")]),
            **_size("gcp_engine", "MACHINE_TYPES", inst.get("machine_type"), "vcpus", "ram_gb"),
            depends_on=[idx.ref("subnet", inst.get("subnet")), idx.ref("disk", inst.get("boot_disk"))],
        )
    for bucket in _rows(state.get("buckets")):
        idx.add("bucket", bucket.get("name"))
    for bind in _rows(state.get("iam_bindings")):
        idx.add("user", bind.get("member"), role=bind.get("role"), scope=bind.get("role") or "")
    _disk_protection(idx, state)
    for bucket in _rows(state.get("buckets")):
        _protection(idx, "bucket", bucket.get("name"), bool(bucket.get("versioning")), "versioning")
    for db in _rows(state.get("cloud_sql_instances")):
        _protection(idx, "database", db.get("name"), bool((db.get("backups") or {}).get("enabled")), "automated backups")
    return idx.out


def openstack(entry) -> list[dict]:
    state, idx = _state(entry), _Index("openstack")
    for net in _rows(state.get("networks")):
        for sn in _rows(net.get("subnets")):
            idx.add("subnet", sn.get("name"), cidr=sn.get("cidr"), key=net.get("name"))
    for sg in _rows(state.get("security_groups")):
        idx.add("firewall", sg.get("name"), rules=len(sg.get("rules") or []))
    for inst in _rows(state.get("instances")):
        idx.add("server", inst.get("name"), _power(inst.get("status"), on=("active",), pending=("build", "reboot", "hard_reboot")),
                ip=inst.get("private_ip"), **_unbridged_disks(entry, [[v.get("name"), v.get("size_gb")] for v in _rows(state.get("volumes"))
                                      if v.get("attached_to") == inst.get("id") and not v.get("bootable")],
                               inst.get("name"), inst.get("private_ip")),
                uid=inst.get("id"), boots=inst.get("boots"),
                **_platform_extras(inst, [i.get("id") for i in _rows(state.get("images"))
                                          if i.get("source_instance") == inst.get("id")]),
                suspended=inst.get("status") in ("SUSPENDED", "PAUSED") or None,
                **_size("openstack_engine", "FLAVORS", inst.get("flavor"), "vcpus", "ram_gb"), depends_on=[idx.ref("subnet", inst.get("network"))])
    for vol in _rows(state.get("volumes")):
        idx.add("volume", vol.get("name"), size_gb=vol.get("size_gb"), attached_to=vol.get("attached_to"))
        _protection(idx, "volume", vol.get("name"), False, "backup")
    return idx.out


DATACENTER_CRITICAL = ("power", "motherboard", "cpu")


def datacenter(entry) -> list[dict]:
    state, idx = _state(entry), _Index("datacenter")
    for srv in _rows(state.get("servers")):
        failed = sorted(k for k, v in (srv.get("components") or {}).items() if v == "failed")
        if srv.get("power_state") != "on" or set(failed) & set(DATACENTER_CRITICAL):
            status = "down"
        else:
            status = "degraded" if failed else "up"
        idx.add(
            "server", srv.get("hostname") or srv.get("id"), status, key=srv.get("id"), serial=srv.get("service_tag"),
            vendor=srv.get("vendor"), model=srv.get("model"), rack=srv.get("rack"), u_slot=srv.get("u_slot"),
            role=srv.get("role"), failed=", ".join(failed), uid=srv.get("id"), boots=srv.get("boots"),
            link=False if "nic" in failed else None,
        )
    return idx.out


def dcgpu(entry) -> list[dict]:
    """The GPU hall registers its own list; this is the same view for callers that only hold the entry."""
    from apps.vmware_sim.dcgpu_engine import _resources

    return _resources(entry)


def soc(entry) -> list[dict]:
    state, idx = _state(entry), _Index("soc")
    for asset in _rows(state.get("assets")):
        idx.add("server", asset.get("name"), "maintenance" if asset.get("quarantined") else "up",
                ip=asset.get("ip"), risk=asset.get("risk"))
    for alert in _rows(state.get("alerts")):
        if alert.get("status") == "closed":
            continue
        idx.add("finding", alert.get("id"), "degraded", title=alert.get("title"), severity=alert.get("severity"),
                host=alert.get("asset"), depends_on=[idx.ref("server", alert.get("asset"))])
    return idx.out


def baremetal(entry) -> list[dict]:
    state, idx = _state(entry), _Index("baremetal")
    for machine in _rows((state.get("maas") or {}).get("machines")):
        power = str(machine.get("power") or "").lower()
        idx.add("server", machine.get("hostname"), "up" if power == "on" else "down", key=machine.get("id"),
                ip=machine.get("ip"), lifecycle=machine.get("status"),
                uid=machine.get("id"), boots=machine.get("boots"))
    return idx.out


def monitoring(entry) -> list[dict]:
    state, idx = _state(entry), _Index("monitoring")
    for target in _rows((state.get("prometheus") or {}).get("targets")):
        labels = target.get("labels") or {}
        idx.add("target", target.get("instance") or labels.get("instance"),
                "down" if target.get("health") == "down" else "up", job=target.get("job") or labels.get("job"),
                host=labels.get("host"))
    return idx.out


def netlab(entry) -> list[dict]:
    state, idx = _state(entry), _Index("netlab")
    devices = state.get("devices") or (state.get("world") or {}).get("devices") or {}
    for name, dev in devices.items():
        if isinstance(dev, dict):
            idx.add("network_device", name, role=dev.get("kind"))
    return idx.out


# ── consoles whose rows describe applications, jobs and captures ─────────
# None of these kinds is a machine, so they reach the event feed and the resource index without adding to the company's
# inventory (the Windows console's host is the one machine among them).

def aiml(entry) -> list[dict]:
    idx, state = _Index("aiml"), _state(entry)
    if "graph" not in state:
        return idx.out
    flow = idx.add("workflow", "agent workflow")
    for node in _rows((state.get("graph") or {}).get("nodes")):
        idx.add("workflow_node", node.get("label") or node.get("id"), key=node.get("id"), role=node.get("type"),
                depends_on=[flow])
    return idx.out


def awx(entry) -> list[dict]:
    idx, state = _Index("awx"), _state(entry)
    for host in _rows(state.get("hosts")):
        status = "maintenance" if not host.get("enabled", True) else (
            "degraded" if host.get("status") == "failed" else "up")
        idx.add("automation_host", host.get("name"), status, key=host.get("id"))
    for kind, table in (("automation_project", "projects"), ("automation_job", "job_templates")):
        for row in _rows(state.get(table)):
            status = "degraded" if row.get("status") in ("failed", "error") else "up"
            idx.add(kind, row.get("name"), status, key=row.get("id"))
    return idx.out


def datascience(entry) -> list[dict]:
    idx, state = _Index("datascience"), _state(entry)
    data = idx.add("dataset", (state.get("dataset") or {}).get("name"))
    if state.get("dashboard") is not None:
        idx.add("dashboard", state.get("title") or "dashboard", depends_on=[data])
    return idx.out


def nmap(entry) -> list[dict]:
    """Only what a scan has found: the hosts a graded lab hides stay hidden."""
    idx = _Index("nmap")
    for ip, meta in ((_state(entry).get("discovered") or {}).get("live_hosts") or {}).items():
        idx.add("scan_target", (meta or {}).get("hostname") or ip, key=ip, ip=ip)
    return idx.out


def peoplesoft(entry) -> list[dict]:
    idx, world = _Index("peoplesoft"), _state(entry).get("world") or {}
    for server in _rows((world.get("process") or {}).get("servers")):
        idx.add("service", server.get("name"), "up" if server.get("status") == "up" else "down", role="scheduler")
    integration = world.get("integration") or {}
    for node in _rows(integration.get("nodes")):
        idx.add("integration_node", node.get("name"), "up" if node.get("status") == "active" else "down")
    for svc in _rows(integration.get("services")):
        idx.add("integration_service", svc.get("name"), "up" if svc.get("active") else "down")
    return idx.out


def secops(entry) -> list[dict]:
    idx = _Index("secops")
    for path in _state(entry).get("files") or {}:
        idx.add("repository_file", path)
    return idx.out


def terraform(entry) -> list[dict]:
    """What Terraform manages: the resources recorded in its state."""
    idx, tf = _Index("terraform"), _state(entry).get("terraform") or {}
    for address in (tf.get("state_file") or {}).get("resources") or {}:
        idx.add("terraform_resource", address)
    return idx.out


def vyos(entry) -> list[dict]:
    idx = _Index("vyos")
    if isinstance(entry, dict) and "vyos_running" in entry:  # this engine saves its state bare
        idx.add("router", "vyos-router", "up" if entry.get("vyos_running") else "down")
    return idx.out


def windows(entry) -> list[dict]:
    idx, world = _Index("windows"), _state(entry).get("world") or {}
    host = idx.add("server", world.get("computer_name"), os="windows")
    for svc in _rows(world.get("services")):
        if svc.get("status") == "running":
            status = "up"
        else:  # a manual service that is stopped is as designed
            status = "down" if svc.get("startup") == "automatic" else "maintenance"
        idx.add("service", svc.get("name"), status, depends_on=[host])
    return idx.out


def wireshark(entry) -> list[dict]:
    idx = _Index("wireshark")
    if _state(entry):
        idx.add("capture", "eth0 capture")
    return idx.out


def otel(entry) -> list[dict]:
    idx, state = _Index("otel"), _state(entry)
    if state.get("world") and state.get("applied"):
        from apps.vmware_sim.otel_labs import run_state

        idx.add("service", "otel-collector", "up" if run_state(state).status == "running" else "down")
    return idx.out

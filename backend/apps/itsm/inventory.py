"""The company inventory: one record per asset, read from what the consoles themselves seed.

Each source below calls an engine's own seed function and records the machines it holds, so a machine added to a
console appears here without another list to edit. Nothing is loaded from or saved to a lab. Where consoles give one
machine two names (``web01`` / ``web-prod-01``) it is one record with aliases; where they give it a second address
(a backup or PXE network) that address is kept under ``interfaces``. The datacenter view is the physical subset of
these same records, so the two cannot disagree.
"""

from __future__ import annotations

import copy
import hashlib
import re
from functools import lru_cache

from . import estate

# Other names a console uses for a company machine. Only the inventory merges them; terminals are not affected.
_ALIASES = {
    "web01": "web-prod-01", "web02": "web-prod-02", "db01": "db-prod-01", "app01": "app-prod-01",
    "node-1": "node1", "node-2": "node2", "node-3": "node3", "dc01": "dc-01", "ws-finance-07": "ws-fin-07",
    "fixitlab-cluster": "netapp-01",
}
_OWNERS = {
    "server": "Linux", "hypervisor": "Virtualization", "vm": "Linux", "gpu_server": "AI Platform", "storage": "Storage",
    "backup": "Backup", "tape": "Backup", "switch": "Network", "router": "Network", "firewall": "Security",
    "load_balancer": "Network", "database": "Database", "cloud_instance": "Platform", "k8s_cluster": "Platform",
    "k8s_node": "Platform", "datastore": "Virtualization", "workstation": "Security", "pdu": "Datacenter Operations",
    "ups": "Datacenter Operations", "cooling": "Datacenter Operations", "power": "Datacenter Operations",
    "function": "Application", "service": "Application",
}
CONSOLES = {
    "vmware": "/technologies/vmware", "datacenter": "/technologies/datacenter", "baremetal": "/technologies/baremetal",
    "aws": "/technologies/aws", "azure": "/technologies/azure", "gcp": "/technologies/gcp",
    "openstack": "/technologies/openstack", "netapp": "/technologies/netapp", "dellemc": "/technologies/dellemc",
    "commvault": "/technologies/commvault", "kubernetes": "/kubernetes", "monitoring": "/technologies/grafana",
    "soc": "/technologies/cybersecurity", "secrange": "/technologies/cybersecurity", "awx": "/technologies/ansible",
    "windows": "/technologies/windows", "netlab": "/technologies/networking", "nmap": "/technologies/nmap",
    "gpu": "/technologies/gpu",
}


class Registry:
    def __init__(self):
        self.records: dict[str, dict] = {}
        self.names: dict[str, str] = {}  # lower-case name or alias -> key

    def add(self, name, kind, source, *, scope="", **attrs) -> str:
        """Record an asset and return its id. ``scope`` keeps a console's own network (a cloud account, a practice
        subnet) apart from company machines of the same name. The first source to give a field keeps it."""
        name = str(name).strip()
        low = name.lower()
        if not scope and low.endswith((".fixitlab.local", ".corp.local")):
            low = low.split(".")[0]
        canonical = low if scope else _ALIASES.get(low, low)
        key = f"{scope}/{low}" if scope else self.names.get(canonical, canonical)
        record = self.records.get(key)
        if record is None:
            shown = canonical if canonical != low else name
            record = self.records[key] = {"name": shown, "kind": kind, "sources": [], "aliases": [], "interfaces": [],
                                          "scope": scope}
            if not scope:
                self.names[canonical] = key
        if source not in record["sources"]:
            record["sources"].append(source)
        if name.lower() != record["name"].lower() and name not in record["aliases"]:
            record["aliases"].append(name)
        ip = attrs.get("ip")
        if ip and record.get("ip") and record["ip"] != ip:
            attrs.pop("ip")
            if all(i["ip"] != ip for i in record["interfaces"]):
                record["interfaces"].append({"ip": ip, "source": source})
        for field, value in attrs.items():
            if value not in (None, "", [], {}) and record.get(field) in (None, "", [], {}):
                record[field] = value
        return key


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _stable(seed: str, length: int = 10) -> str:
    return hashlib.blake2b(f"cmdb|{seed}".encode(), digest_size=8).hexdigest()[:length].upper()


# ── sources ──────────────────────────────────────────────────────────────

def _catalogue(reg) -> None:
    from apps.labs.provisioner.simulation.company_machines import EXTRA_ADDRESSES

    from .company import CATALOGUE

    physical = {"storage", "hypervisor"}
    for ci in CATALOGUE:
        reg.add(ci["name"], ci["kind"], "catalogue", id=ci["id"], owner=ci["owner"], ip=ci["ip"],
                depends_on=list(ci["depends_on"]), site=ci["site"], note=ci["note"], environment="production",
                physical=ci["kind"] in physical and ci["id"] != "netapp-01")
    # Company machines terminals reach that the catalogue does not list.
    for name, address in EXTRA_ADDRESSES.items():
        reg.add(name, "gpu_server" if name.startswith("gpu") else "server", "catalogue", ip=address,
                environment="production")


def _datacenter(reg) -> None:
    from apps.vmware_sim.datacenter_compute_ai import build_hypervisor_platform
    from apps.vmware_sim.datacenter_engine import _base_state

    state = _base_state()
    for s in state["servers"]:
        inv = s.get("inventory") or {}
        kind = {"gpu_node": "gpu_server", "storage": "storage"}.get(s.get("role"), "server")
        reg.add(s["hostname"], kind, "datacenter", physical=True, site="dc1", vendor=s.get("vendor"),
                model=s.get("model"), serial=inv.get("serial") or s.get("service_tag"), asset_tag=inv.get("asset_tag"),
                role=str(s.get("role") or "server").replace("_", " "), environment="production", floor_id=s["id"],
                mgmt_ip=(s.get("bmc") or {}).get("ip"), bmc=(s.get("bmc") or {}).get("product"),
                location={"room": "Data Hall A", "row": "A", "rack": s["rack"], "u": s["u_slot"], "height": 2})
    for host in build_hypervisor_platform(state["servers"])["hosts"]:
        for vm in host["vms"]:
            reg.add(vm["name"], "vm", "datacenter", cores=vm.get("cpus"), memory_gb=vm.get("mem_gb"),
                    hosted_on=reg.names.get(host["hostname"]), role=f"{host['hypervisor']} guest",
                    environment="production")
    for sw in state["network"]["switches"]:
        reg.add(sw["hostname"], "switch", "datacenter", physical=True, site="dc1", model=sw["model"],
                vendor=sw.get("vendor") or sw["model"].split()[0], ip=sw.get("mgmt_ip"), mgmt_ip=sw.get("mgmt_ip"),
                environment="production", role="Data hall switch",
                location={"room": "MDF", "row": "A", "rack": sw["rack"], "u": sw["u_slot"], "height": 1})
    for pdu in state["power_chain"]["rack_pdus"]:
        room = "MDF" if pdu["rack"] in ("R09", "R10") else "Data Hall A"
        reg.add(pdu["id"], "pdu", "datacenter", physical=True, site="dc1", role=f"Rack PDU, feed {pdu['feed']}",
                location={"room": room, "row": "A", "rack": pdu["rack"], "u": None, "height": 0})
    chain = state["power_chain"]
    for unit in [*chain["ups"], chain["ats"], chain["generator"], *chain["floor_pdus"], *state["cooling"]]:
        kind = "cooling" if unit["id"].startswith("CRAC") else "ups" if unit["id"].startswith("ups") else "power"
        reg.add(unit["id"], kind, "datacenter", site="dc1", role="Facility plant", environment="production",
                location={"room": "Power and cooling plant", "row": "A", "rack": "PLANT", "u": None, "height": 0})


def _ai_hall(reg) -> None:
    from apps.vmware_sim.datacenter_ai_hall import _new_devices

    kinds = {"gpu": "gpu_server", "compute": "server", "storage": "storage", "backup": "backup", "tape": "tape",
             "switch": "switch", "router": "router"}
    for d in _new_devices():
        reg.add(d["id"], kinds.get(d["kind"], "server"), "datacenter", physical=True, site="dc1", vendor=d["vendor"],
                model=d["model"], ip=d.get("os_ip"), mgmt_ip=d.get("bmc_ip"), environment="production",
                role=f"AI hall {d['kind']}", gpu=d.get("gpu_model"),
                location={"room": "AI Hall", "row": d["rack"][0], "rack": d["rack"], "u": d["u"], "height": d["height"]})


def _gpu_hall(reg) -> None:
    from apps.vmware_sim.dcgpu_model import build_hall

    hall = build_hall()
    for node in hall["nodes"].values():
        reg.add(node["host"], "gpu_server", "datacenter", scope="gpuhall", physical=True, site="dc1",
                vendor="NVIDIA", model=node["model"], environment="training", role="GPU hall node",
                serial=node["baseboard"]["serial"], gpu="H100",
                location={"room": "GPU Hall B", "row": "A", "rack": node["rack"], "u": node["u"], "height": 8})


def _vmware(reg) -> None:
    from apps.vmware_sim.dellemc_platforms import seed as dell_seed
    from apps.vmware_sim.engine import _base_inventory
    from apps.vmware_sim.vsphere_v2_facades import ensure_v2

    state = _base_inventory()
    ensure_v2(state)
    tag = dell_seed()["idrac"]
    hosts = {}
    for h in state["hosts"]:
        hosts[h["id"]] = reg.add(h["name"], "hypervisor", "vmware", physical=True, ip=h["ip"], vendor=h["vendor"],
                                 model=h["model"], os=f"ESXi {h['version']}", cores=h["cpu_threads"],
                                 memory_gb=h["memory_gb"], role="ESXi host",
                                 serial=tag["service_tag"] if h["name"].split(".")[0] == tag["host"] else "")
    for vm in state["vms"]:
        reg.add(vm["name"], "vm", "vmware", ip=vm.get("ip"), os=vm.get("guest_os"), cores=vm.get("cpu"),
                memory_gb=(vm.get("memory_mb") or 0) // 1024, hosted_on=hosts.get(vm.get("host_id")),
                environment="production")
    for ds in state["datastores"]:
        reg.add(ds["name"], "datastore", "vmware", role=f"{ds['type']} datastore", size_gb=ds["capacity_gb"],
                depends_on=[hosts[h] for h in ds["hosts"] if ds["id"] == "ds-03"])


def _secrange(reg) -> None:
    from apps.vmware_sim.secrange_world import HOSTS

    for name, h in HOSTS.items():
        kind = "workstation" if name.startswith("ws-") else "vm"
        reg.add(name, kind, "secrange", ip=h["ip"], os=h["os"], role=h["role"], network_zone=h["zone"],
                services=[s["name"] for s in h["services"]], environment="production")


def _soc(reg) -> None:
    from apps.vmware_sim.soc_engine import _base_state

    for h in _base_state()["assets"]:
        reg.add(h["name"], "server", "soc", ip=h.get("ip"))


def _awx(reg) -> None:
    from apps.vmware_sim.awx_engine import _base_state

    for h in _base_state()["hosts"]:
        env = {"Staging": "staging", "Training": "training"}.get(h["inventory"], "production")
        reg.add(h["name"], "vm", "awx", environment=env)


def _commvault(reg) -> None:
    from apps.vmware_sim.commvault_engine import _base_state
    from apps.vmware_sim.commvault_v2_facades import ensure_v2

    state = _base_state()
    ensure_v2(state)
    for c in state.get("clients") or []:
        reg.add(c["name"], "vm", "commvault", ip=c.get("ip"), os=c.get("os"))
    for agent in state.get("media_agents") or []:
        reg.add(agent["name"], "backup", "commvault", physical=True, os=agent.get("os"), role="Backup media agent",
                environment="production", depends_on=["backup-01"])
    for lib in state.get("libraries") or []:
        reg.add(lib["name"], "backup", "commvault", role=f"{lib['type']} backup library", size_gb=lib.get("capacity_gb"),
                physical=lib["type"] == "Disk")


def _windows(reg) -> None:
    from apps.vmware_sim.windows_engine import _base_world
    from apps.vmware_sim.windows_v2_facades import ensure_v2

    world = _base_world()
    ensure_v2(world)
    reg.add(world["computer_name"], "vm", "windows", os=world.get("os"), role="Windows member server")
    for dc in world["domain"]["dcs"]:
        reg.add(dc, "vm", "windows", os=world.get("os"), role="Domain controller", owner="Security")
    for vm in world.get("hyperv_vms") or []:
        reg.add(vm["name"], "vm", "windows", scope="hyperv", role="Hyper-V guest")


def _baremetal(reg) -> None:
    from apps.vmware_sim import baremetal_engine as bm
    from apps.vmware_sim.baremetal_v2_facades import ensure_v2

    state = bm._base_state()
    ensure_v2(state)
    bm._ensure_maas_infra(state)
    bm._ensure_lxd_infra(state)
    maas = state["maas"]
    for m in maas["machines"]:
        gpu = m["hostname"].startswith("gpu")
        reg.add(m["hostname"], "gpu_server" if gpu else "server", "baremetal", physical=True, ip=m.get("ip"),
                mgmt_ip=m.get("bmc_address"), cores=m.get("cpu_count"), memory_gb=m.get("ram_gb"), os=m.get("os"),
                lifecycle={"Deployed": "in service", "Ready": "ready", "Failed": "commissioning"}.get(m["status"]))
    for kind, rows in (("server", maas.get("controllers") or []),
                       ("switch", maas.get("devices") or state.get("devices") or [])):
        for row in rows:
            reg.add(row.get("hostname") or row.get("name"), kind, "baremetal", physical=True,
                    ip=row.get("ip") or row.get("ip_address"), role="MAAS controller" if kind == "server" else "")
    for domain in maas.get("domains") or []:
        for rec in domain.get("records") or []:
            if rec.get("type") == "A":
                reg.add(rec["name"], "server", "baremetal", ip=rec.get("data"), physical=True)
    lxd = state.get("lxd") or {}
    for c in lxd.get("containers") or []:
        reg.add(c["name"], "vm", "baremetal", scope="lxd", ip=c.get("ipv4"), role="LXD instance")
    for vm in (state.get("kvm") or {}).get("vms") or []:
        reg.add(vm["name"], "vm", "baremetal", scope="kvm", ip=vm.get("ip"), role="KVM guest", cores=vm.get("vcpu"),
                memory_gb=vm.get("ram_gb"))
    for member in lxd.get("cluster") or []:
        reg.add(member["name"], "server", "baremetal", scope="lxd-cluster", physical=True,
                ip=re.sub(r"^https://|:\d+$", "", member.get("url") or ""), role=", ".join(member.get("roles") or []))


def _storage(reg) -> None:
    from apps.vmware_sim.dellemc_model import seed_state
    from apps.vmware_sim.dellemc_platforms import seed as platform_seed
    from apps.vmware_sim.netapp_engine import _base_state
    from apps.vmware_sim.netapp_v2_facades import ensure_v2

    netapp = _base_state()
    ensure_v2(netapp)
    for c in netapp["clusters"]:
        reg.add(c["name"], "storage", "netapp", vendor="NetApp")
    for n in netapp["nodes"]:
        reg.add(n["name"], "storage", "netapp", physical=True, vendor="NetApp", model=n["model"], os="ONTAP 9.14.1",
                role="Storage controller", environment="production", depends_on=[])
    for svm in netapp["svms"]:
        lif = next((i for i in netapp.get("network_interfaces") or [] if i.get("svm") == svm["name"]), {})
        reg.add(svm["name"], "service", "netapp", ip=lif.get("address"), role="Storage virtual machine",
                owner="Storage", depends_on=["netapp-01"])
    unisphere = seed_state()
    for a in unisphere["arrays"]:
        reg.add(f"powermax-{a['id'][-4:]}", "storage", "dellemc", physical=True, vendor="Dell", model=a["model"],
                serial=a["id"], environment="production", role="Block storage array")
    remote = next((r["remote_array"] for r in unisphere.get("srdf") or []), "")
    if remote:
        reg.add(f"powermax-{remote[-4:]}", "storage", "dellemc", physical=True, site="dr", vendor="Dell",
                model="PowerMax 2500", serial=remote, environment="dr", role="Replication target array")
    for h in unisphere.get("hosts") or []:
        reg.add(h["name"], "server", "dellemc")
    for h in (unisphere.get("remote") or {}).get("hosts") or []:
        reg.add(h["name"], "server", "dellemc", physical=True, site="dr", environment="dr")
    platforms = platform_seed()
    reg.add(platforms["dd"]["system"], "backup", "dellemc", physical=True, vendor="Dell", model="PowerProtect DD9400",
            environment="production", role="Deduplication appliance")
    reg.add(platforms["ps"]["cluster"], "storage", "dellemc", physical=True, vendor="Dell", model="PowerStore 3200T",
            environment="production", role="Block storage appliance")
    for h in platforms["ps"]["hosts"]:
        reg.add(h["name"], "server", "dellemc", physical=True, os=h["os"], environment="production")
    for n in platforms["vx"]["nodes"]:
        reg.add(n["name"], "hypervisor", "dellemc", physical=True, vendor="Dell", model="VxRail E660F",
                os=f"VxRail {n['version']}", environment="production", role="VxRail node", owner="Virtualization")


def _monitoring(reg) -> None:
    from apps.vmware_sim.monitoring_engine import _JOBS

    for job, instances in _JOBS.items():
        for instance in instances:
            host = instance.split(":")[0]
            if host != "localhost" and "//" not in instance:
                reg.add(host, "vm", "monitoring", role=f"Scrape target ({job})", owner="Monitoring")


def _kubernetes(reg) -> None:
    from apps.labs.provisioner.simulation.company_env import PLACEMENT
    from apps.vmware_sim.k8s_engine import _base_cluster

    for n in _base_cluster()["nodes"]:
        name = n["name"]
        host = PLACEMENT.get(name)
        reg.add(name, "k8s_node", "kubernetes", hosted_on=reg.names.get(host or ""), environment="production")


def _clouds(reg) -> None:
    from apps.vmware_sim import aws_engine, aws_v2_facades, azure_engine, azure_services, azure_v2_facades
    from apps.vmware_sim import gcp_engine, gcp_v2_facades, openstack_engine, openstack_v2_facades

    def seeded(engine, facades):
        state = engine._base_state()
        facades.ensure_v2(state)
        return state

    def add(provider, name, kind, **attrs):
        attrs.setdefault("environment", "demo")
        reg.add(name, kind, provider, scope=provider, provider=provider, site="cloud", **attrs)

    aws = seeded(aws_engine, aws_v2_facades)
    for i in aws["instances"]:
        add("aws", i["name"], "cloud_instance", ip=i.get("privateIp"), public_ip=i.get("publicIp"), os=i.get("os"),
            model=i.get("type"), region=i.get("region"), serial=i.get("id"),
            environment=(i.get("tags") or {}).get("Environment", "demo"))
    for lb in aws.get("loadBalancers") or []:
        add("aws", lb["name"], "load_balancer", role=f"{lb.get('type', '')} load balancer".strip())
    generic = aws.get("genericResources") or {}
    for service, key, kind in (("rds", "databases", "database"), ("eks", "clusters", "k8s_cluster"),
                               ("lambda", "functions", "function")):
        for row in (generic.get(service) or {}).get(key) or []:
            add("aws", row["name"], kind, serial=row.get("id"), role=f"{service.upper()} {kind.replace('_', ' ')}")

    azure = seeded(azure_engine, azure_v2_facades)
    for v in azure["vms"]:
        add("azure", v["name"], "cloud_instance", ip=v.get("private_ip"), public_ip=v.get("public_ip"), os=v.get("os"),
            model=v.get("size"), region=v.get("location"))
    azure_services.ensure(azure)
    for m in azure["svc"]["machines"]:  # on-premises servers Azure Arc manages
        add("azure", m["name"], "server", os=m.get("osName"), role="Azure Arc connected machine")
    for scale_set in azure.get("vmss") or []:
        for v in scale_set.get("instances") or []:
            add("azure", v["name"], "cloud_instance", ip=v.get("private_ip"), role=f"Member of {scale_set['name']}")
    for key, kind in (("load_balancers", "load_balancer"), ("cosmos_accounts", "database"), ("web_apps", "service"),
                      ("function_apps", "function"), ("container_apps", "service"), ("firewalls", "firewall"),
                      ("vpn_gateways", "router"), ("aks_clusters", "k8s_cluster"), ("sql_servers", "database")):
        for row in azure.get(key) or []:
            add("azure", row["name"], kind)

    gcp = seeded(gcp_engine, gcp_v2_facades)
    for i in gcp["instances"]:
        add("gcp", i["name"], "cloud_instance", ip=i.get("internal_ip"), public_ip=i.get("external_ip"), os=i.get("os"),
            model=i.get("machine_type"), region=i.get("zone"))
    for key, kind in (("cloud_sql_instances", "database"), ("spanner_instances", "database"),
                      ("gke_clusters", "k8s_cluster"), ("http_load_balancers", "load_balancer"),
                      ("cloud_run_services", "service"), ("cloud_functions", "function")):
        for row in gcp.get(key) or []:
            add("gcp", row["name"], kind)

    stack = seeded(openstack_engine, openstack_v2_facades)
    for i in stack.get("instances") or []:
        add("openstack", i["name"], "cloud_instance", ip=i.get("private_ip"), os=i.get("image"), model=i.get("flavor"))
    for key, kind in (("load_balancers", "load_balancer"), ("routers", "router"), ("databases", "database")):
        for row in stack.get(key) or []:
            add("openstack", row["name"], kind)
    for h in stack.get("hosts") or []:
        reg.add(h["name"], "server", "openstack", scope="openstack", physical=True, cores=h.get("vcpus"),
                memory_gb=h.get("ram_gb"), role="OpenStack compute host", environment="production")


def _practice_networks(reg) -> None:
    from apps.vmware_sim import netlab_engine, netlab_model
    from apps.vmware_sim.nmap_engine import _base_inventory

    lab = netlab_model.new_state()
    lab["scroll"] = {}
    netlab_engine._free_play(lab)
    for name, device in lab["devices"].items():
        kind = {"router": "router", "switch": "switch", "server": "vm"}.get(device["kind"], "workstation")
        reg.add(name, kind, "netlab", scope="netlab", environment="sandbox", os=device.get("os"),
                role=device.get("role") or "Practice network device")
    net = _base_inventory()
    for h in net["hosts"]:
        if h.get("hostname"):
            reg.add(h["hostname"], "router" if h["hostname"].startswith("gw.") else "vm", "nmap", scope="nmap",
                    environment="sandbox", ip=h["ip"], os=h.get("os"))
    reg.add(net["firewall"]["name"], "firewall", "nmap", scope="nmap", environment="sandbox", ip=net["firewall"]["ip"])


def _gpu_console(reg) -> None:
    from apps.vmware_sim.gpu_world import base_world

    node = base_world("")
    reg.add(node.get("hostname") or "gpu-node-07", "gpu_server", "gpu", physical=True, environment="training",
            role="GPU training node", vendor="NVIDIA", gpu="A100")


def _product_labs(reg) -> None:
    """The hosts and objects of the product labs. A host another source holds is that record; each lab's fault lands on
    one object of its own (``lab_subject_of``), which depends on the company hosts the lab names."""
    from apps.labs.tracks import product_company as pc

    from .company import CATALOGUE

    hosts = ("server", "vm", "hypervisor", "storage", "k8s_cluster", "k8s_node", "gpu_server", "backup")
    core = {ci["id"] for ci in CATALOGUE} | {ci["name"].split(".")[0] for ci in CATALOGUE}

    def held(name: str, tech: str) -> str:
        low = name.lower()
        key = reg.names.get(_ALIASES.get(low, low))
        return key or (f"{tech}/{low}" if f"{tech}/{low}" in reg.records else "")

    for slug, decl in sorted(pc.declarations().items()):
        tech = decl["tech"]
        owner = pc.OWNERS.get(tech, "Platform")
        named = set()
        for word in pc.words(decl):
            key = reg.names.get(_ALIASES.get(word, word)) or reg.names.get(word.split(".")[0])
            record = reg.records.get(key or "")
            if record and record["kind"] in hosts and (re.search(r"[-\d]", word) or word in core):
                named.add(key)
        own: list[tuple[str, str]] = []  # (key, object name)
        for kind, name, _obj in pc.objects(decl):
            host = pc.machine(tech, kind, name)
            if host:
                key = held(name, tech)
                if key:
                    named.add(key)
                    continue
                vendor = {"vendor": "Dell", "model": "PowerEdge R750"} if tech == "dellemc" else {}
                key = reg.add(name, host[0], "productlab", owner=owner, physical=host[1], environment="production",
                              site="dc1", role=f"{tech} {kind}", **vendor)
                own.append((key, name))
            elif kind in pc.ASSETS:
                if held(name, tech):
                    named.add(held(name, tech))
                    continue
                key = reg.add(f"{kind} {name}", pc.ASSETS[kind], "productlab", scope=tech, owner=owner,
                              environment="production", role=f"{tech} {kind}")
                own.append((key, name))
        if not own:
            # Only settings: the first one the solution names stands for what is affected.
            settings = [(k, n) for k, n, _o in pc.objects(decl) if not pc.machine(tech, k, n)] or [
                (k, n) for k, n, _o in pc.objects(decl)]
            kind, name = next((o for o in settings if any(o[1] in str(c) for c in decl["fix"])),
                              settings[0] if settings else ("configuration", slug.split("-", 1)[-1]))
            own.append((reg.add(f"{kind} {name}", "service", "productlab", scope=tech, owner=owner,
                                environment="production", role=f"{tech} {kind}"), name))
        subject = next((k for k, n in own if any(n in str(c) for c in decl["fix"])), own[0][0])
        record = reg.records[subject]
        record.setdefault("lab_subject_of", []).append(slug)
        wanted = named | {k for k, _n in own if k != subject}
        record["depends_on"] = list(dict.fromkeys([*(record.get("depends_on") or []), *sorted(wanted - {subject})]))
        for key in {k for k, _n in own} | named:
            reg.records[key].setdefault("labs", []).append(slug)


SOURCES = (_catalogue, _datacenter, _vmware, _secrange, _soc, _awx, _commvault, _windows, _baremetal, _storage,
           _monitoring, _kubernetes, _ai_hall, _gpu_hall, _clouds, _practice_networks, _gpu_console, _product_labs)


# What a machine is taken to be where no console states it.
_HARDWARE = {
    "server": ("Dell", "PowerEdge R660", "Ubuntu 22.04"), "hypervisor": ("Dell", "PowerEdge R760", "ESXi 7.0.3"),
    "gpu_server": ("NVIDIA", "DGX A100", "Ubuntu 22.04"), "storage": ("NetApp", "AFF A400", "ONTAP 9.14.1"),
    "backup": ("Commvault", "HyperScale X appliance", "RHEL 9"), "switch": ("Arista", "7050CX3-32S", "EOS 4.31"),
    "pdu": ("APC", "AP8959EU3", ""),
}
_ADDRESSED = ("server", "hypervisor", "vm", "k8s_node", "gpu_server", "storage", "backup", "workstation")


def _complete(item: dict, number: int) -> None:
    """The attributes every machine has, for one whose console leaves them out."""
    if item["physical"] and item["kind"] in _HARDWARE:
        vendor, model, system = _HARDWARE[item["kind"]]
        item["vendor"] = item["vendor"] or vendor
        item["model"] = item["model"] or model
        item["os"] = item["os"] or system
    if item["kind"] == "vm":
        item["vendor"] = item["vendor"] or "VMware"
        item["model"] = item["model"] or "Virtual machine"
    if item["kind"] in _ADDRESSED and not item["ip"] and item["network"] == "company":
        item["ip"] = f"10.90.{number // 250}.{number % 250 + 1}"


# ── the finished records ─────────────────────────────────────────────────

_EMPTY = {
    "owner": "", "ip": "", "mgmt_ip": "", "site": "dc1", "note": "", "role": "", "environment": "production",
    "vendor": "", "model": "", "os": "", "serial": "", "asset_tag": "", "lifecycle": "in service", "fqdn": "",
    "location": None, "hosted_on": "", "physical": False,
}


@lru_cache(maxsize=1)
def _built() -> tuple[list[dict], list[dict]]:
    """(records, address conflicts): addresses two consoles give to two different machines on one network."""
    reg = Registry()
    for source in SOURCES:
        source(reg)
    racks = estate.Racks()
    racks.fleet(reg)
    for record in list(reg.records.values()):
        if record.get("physical") and not record.get("location"):
            racks.place(reg, record)

    ids: dict[str, str] = {}
    taken: set[str] = set()
    names: set[str] = set()
    for key, record in reg.records.items():
        ident = record.get("id") or _slug(key)
        while ident in taken:
            ident += "-2"
        taken.add(ident)
        ids[key] = record["id"] = ident
    for record in reg.records.values():
        if record["name"].lower() in names:
            record["name"] = f"{record['name']} ({record['scope'] or record['sources'][0]})"
        names.add(record["name"].lower())

    used: dict[tuple[str, str], str] = {}
    conflicts = []
    oob = 0
    out = []
    for record in reg.records.values():
        item = {**_EMPTY, "depends_on": [], "services": [], "powered_by": [], **record}
        scope = item.pop("scope")
        item["network"] = scope or "company"
        _complete(item, len(out))
        for field in ("ip", "mgmt_ip"):
            address = item[field]
            if not address:
                continue
            owner = used.setdefault((item["network"], address), item["id"])
            if owner != item["id"]:
                conflicts.append({"ip": address, "network": item["network"], "kept": owner, "also": item["id"]})
                item["interfaces"] = [*item["interfaces"], {"ip": address, "source": item["sources"][0], "shared_with": owner}]
                item[field] = ""
        if item["physical"] and not item["mgmt_ip"] and item["kind"] != "pdu":
            oob += 1
            item["mgmt_ip"] = f"10.99.{oob // 250}.{oob % 250 + 1}"
        item["depends_on"] = [ids.get(d, d) for d in item["depends_on"]]
        item["powered_by"] = [ids.get(d, d) for d in item["powered_by"]]
        item["hosted_on"] = ids.get(item["hosted_on"], item["hosted_on"])
        item.pop("managed_via", None)
        item["owner"] = item["owner"] or _OWNERS.get(item["kind"], "Platform")
        item["role"] = item["role"] or item["kind"].replace("_", " ")
        if not scope and item["kind"] not in ("service", "datastore", "power", "cooling", "ups"):
            item["fqdn"] = item["name"] if "." in item["name"] else f"{item['name']}.fixitlab.local"
        if item["physical"]:
            item["serial"] = item["serial"] or f"FX{_stable(item['id'])}"
            item["asset_tag"] = item["asset_tag"] or f"FIX-{100000 + len(out)}"
        item["consoles"] = [{"name": s, "path": CONSOLES[s]} for s in item["sources"] if s in CONSOLES]
        out.append(item)

    by_id = {i["id"]: i for i in out}
    for item in out:
        host = by_id.get(item["hosted_on"])
        if host and item["hosted_on"] not in item["depends_on"] and item["kind"] in ("vm", "k8s_node"):
            item["depends_on"].append(item["hosted_on"])
    return out, conflicts


def lab_subject(slug: str) -> dict | None:
    """The configuration item a product lab's fault is on."""
    return next((copy.deepcopy(i) for i in _built()[0] if slug in i.get("lab_subject_of", ())), None)


def records() -> list[dict]:
    """A private copy of every record, safe for the caller to change."""
    return copy.deepcopy(_built()[0])


def conflicts() -> list[dict]:
    return copy.deepcopy(_built()[1])


def names_of(item: dict) -> set[str]:
    """Every name a console may use for this record, lower-cased."""
    own = [item["name"].split(" (")[0], *item.get("aliases", [])]
    return {n.lower() for n in own} | {n.lower().split(".")[0] for n in own if not n.replace(".", "").isdigit()}

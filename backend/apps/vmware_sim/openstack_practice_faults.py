"""Independent OpenStack faults for the composed labs (see `practice_kit`). Each owns its resources."""

from __future__ import annotations

from . import openstack_world as W
from .practice_kit import Fault, all_of, catalogue, check

FAULTS: list[Fault] = []
PROD = "fixitlab-prod"
OFFICE = "198.51.100.0/24"


# Each fault's fix as typed in the lab's cloud shell (tests/test_openstack_walkthrough_commands.py runs them).
CLI: dict[str, tuple] = {
    "server_start": ("openstack server start billing-01",),
    "server_resize": ("openstack server resize --flavor m1.large search-01",),
    "host_enable": ("openstack compute service set --enable compute-02 nova-compute",),
    "host_drain": ('openstack compute service set --disable --disable-reason "failing DIMM" compute-03 nova-compute',
                   "openstack server migrate --live-migration render-01"),
    "server_stray": ("openstack server delete loadtest-old",),
    "vol_attach": ("openstack server add volume mail-01 vol-mailspool",),
    "vol_extend": ("openstack volume set --size 60 vol-restore-target",),
    "vol_grow_used": ("openstack server remove volume ledger-01 vol-ledger", "openstack volume set --size 80 vol-ledger",
                      "openstack server add volume ledger-01 vol-ledger"),
    "vol_snapshot": ("openstack volume snapshot create --volume vol-crm snap-crm-preupgrade",),
    "vol_restore": ("openstack volume create --snapshot snap-wiki-nightly vol-wiki-restored",),
    "vol_orphan": ("openstack volume delete vol-old-migration",),
    "sg_open": ("openstack security group rule create --protocol tcp --dst-port 8443 --remote-ip 0.0.0.0/0 api-sg",),
    "sg_ssh": ("openstack security group rule list jump-sg",
               "openstack security group rule delete <ID of the 0.0.0.0/0 rule>",
               f"openstack security group rule create --protocol tcp --dst-port 22 --remote-ip {OFFICE} jump-sg"),
    "sg_attach": ("openstack server add security group metrics-01 metrics-sg",),
    "sg_detach": ("openstack server remove security group db-01 debug-open-sg",),
    "fip_attach": ("openstack server add floating ip shop-01 172.24.4.150",),
    "fip_move": ("openstack server remove floating ip portal-old 172.24.4.160",
                 "openstack server add floating ip portal-new 172.24.4.160"),
    "fip_release": ("openstack floating ip delete 172.24.4.170",),
    "router_iface": ("openstack router add subnet router1 reports-net-subnet",),
    "router_gateway": ("openstack router set --external-gateway public edge-router",),
    "router_up": ("openstack router set --enable partner-router",),
    "subnet_dhcp": ("openstack subnet set --dhcp lab-net-subnet",),
    "net_new": ("openstack network create batch-net",
                "openstack subnet create --network batch-net --subnet-range 10.30.0.0/24 batch-subnet"),
    "keypair_add": ("openstack keypair create deploy-key",),
    "keypair_revoke": ("openstack keypair delete old-ci-key",),
    "role_grant": (f"openstack role add --user alice --project {PROD} member",),
    "role_revoke": ("openstack role remove --user platform-svc --project platform admin",),
    "user_disable": ("openstack user set --disable bob",),
    "project_new": ("openstack project create research", "openstack user create --project research rosa",
                    "openstack role add --user rosa --project research member"),
    "quota_raise": ("openstack quota set --instances 8 analytics",),
    "image_private": ("openstack image set --private hardened-internal",),
    "image_share": ("openstack image set --shared golden-etl", "openstack image add project golden-etl analytics",
                    "openstack --os-project-name analytics image set --accept golden-etl"),
    "stack_fix": ("openstack stack update --existing --parameter flavor=m1.small status-page",),
    "stack_new": ("openstack stack create --parameter flavor=m1.tiny docs-site",),
    "flavor_create": ("openstack flavor create --vcpus 2 --ram 16384 --disk 40 r1.large",),
    "flavor_retire": ("openstack flavor delete legacy.huge",),
    "flavor_pinning": ("openstack flavor set --property hw:cpu_policy=dedicated c1.pinned",),
    "flavor_wrong_size": ("openstack flavor delete w1.web", "openstack flavor create --vcpus 2 --ram 4096 --disk 20 w1.web"),
    "fip_allocate": ("openstack floating ip create public",
                     "openstack server add floating ip partner-gw-01 <the address the previous command printed>"),
    "quota_cores": ("openstack quota set --cores 32 analytics",),
    "quota_volumes": ("openstack quota set --gigabytes 500 analytics",),
    "quota_fips": ("openstack quota set --floating-ips 2 analytics",),
    "stack_delete": ("openstack stack delete demo-site",),
}


def fault(key, topics, name, symptom, task, look, cause, control, target, fix, pred, keep=None):
    def wrap(setup):
        FAULTS.append(Fault(key, tuple(topics.split()), name, symptom, task, setup, pred, keep, look, cause, control, target, tuple(fix), CLI[key]))
        return setup
    return wrap


def get(s, coll, name, key="name"):
    return next((x for x in s.get(coll) or [] if x.get(key) == name), {})


def server(s, name, *, flavor="m1.small", host="compute-01", sgs=None, net="private", status="ACTIVE"):
    return W.add_instance(s, name, flavor, "ubuntu-22.04", net, project=PROD, host=host, sgs=sgs or ["default"], status=status)


def volume(s, name, size=20, on=None, device="/dev/vdb"):
    return W.add_volume(s, name, size, project=PROD, attach=get(s, "instances", on)["id"] if on else None, device=device)


def group(s, name, *rules):
    s["security_groups"].append({"id": W.uuid(), "name": name, "project": PROD,
                                 "rules": [W._rule("egress", "any", None, None, "0.0.0.0/0"),
                                           *[W._rule("ingress", "tcp", p, p, src) for p, src in rules]]})


def net(s, name, cidr, **sub):
    s["networks"].append(W.network(name, PROD, [W.subnet(f"{name}-subnet", cidr, **sub)]))


def router(s, name, external="public", admin=True, subnets=()):
    s["routers"].append({"id": W.uuid(), "name": name, "project": PROD, "status": "ACTIVE" if admin else "DOWN",
                         "external_network": external, "admin_state": admin, "ha": False, "distributed": False,
                         "interfaces": [{"subnet": n, "ip": ip} for n, ip in subnets], "routes": []})


def fip(s, address, on=None):
    inst = get(s, "instances", on) if on else {}
    s["floating_ips"].append({"id": W.uuid(), "address": address, "pool": "public", "status": "ACTIVE" if on else "DOWN",
                              "instance": inst.get("id"), "project": PROD})
    if on:
        inst["floating_ip"] = address


def has(coll, name, label):
    return lambda s: check(get(s, coll, name), f"{label} {name} was deleted")


def holder(s, address):
    ident = get(s, "floating_ips", address, "address").get("instance")
    return get(s, "instances", ident, "id").get("name") if ident else None


def open_from(s, sg_name, port):
    return sorted({r["remote"] for r in get(s, "security_groups", sg_name).get("rules", [])
                   if r["direction"] == "ingress" and r["protocol"] in ("tcp", "any")
                   and (r["protocol"] == "any" or r["port_min"] <= port <= r["port_max"])})


def role(s, user, project, name):
    return {"user": user, "project": project, "role": name} in s.get("role_assignments", [])


# ═══ Nova ════════════════════════════════════════════════════════════════════
@fault("server_start", "compute nova",
       "the billing server is shut off", "Invoices are not generated: billing-01 is SHUTOFF.",
       "Start billing-01.", "Compute > Instances (openstack server list).", "billing-01 is SHUTOFF.",
       "openstack server start", "billing-01 is ACTIVE.",
       [("start_instance", {"instance_id": "billing-01"})],
       lambda s: check(get(s, "instances", "billing-01").get("status") == "ACTIVE", "billing-01 is not ACTIVE"),
       has("instances", "billing-01", "server"))
def _(s):
    server(s, "billing-01", status="SHUTOFF")


@fault("server_resize", "compute nova flavor resize",
       "the search server is too small", "search-01 swaps constantly on an m1.small.",
       "Resize search-01 to flavor m1.large.", "Compute > Instances > search-01, flavor.", "search-01 runs on m1.small (2 GB).",
       "openstack server resize --flavor", "search-01 has flavor m1.large; do not rebuild it.",
       [("resize_instance", {"instance_id": "search-01", "flavor": "m1.large"})],
       lambda s: check(get(s, "instances", "search-01").get("flavor") == "m1.large", "search-01 is not an m1.large"),
       has("instances", "search-01", "server"))
def _(s):
    server(s, "search-01")


@fault("host_enable", "compute nova admin",
       "a compute host was left disabled", "Capacity is missing: nova-compute on compute-02 is still disabled after maintenance.",
       "Enable the nova-compute service on compute-02.", "Admin > Compute services (openstack compute service list).",
       "nova-compute on compute-02 is disabled.", "openstack compute service set --enable", "compute-02 service status enabled.",
       [("set_compute_service", {"host": "compute-02", "enable": True})],
       lambda s: check((W.find_host(s, "compute-02") or {}).get("status") == "enabled", "compute-02 is still disabled"))
def _(s):
    W.find_host(s, "compute-02").update(status="disabled", disabled_reason="maintenance (finished)")


@fault("host_drain", "compute nova migration admin",
       "a host due for repair still runs a server", "compute-03 has a failing DIMM and render-01 still runs on it.",
       "Disable nova-compute on compute-03 and live migrate render-01 to another host.", "Admin > Hypervisors, and render-01's host.",
       "compute-03 is still schedulable and hosts render-01.", "Disable the compute service, then openstack server migrate --live-migration",
       "compute-03 disabled; render-01 ACTIVE on another host.",
       [("set_compute_service", {"host": "compute-03", "disable": True, "reason": "failing DIMM"}), ("live_migrate", {"instance_id": "render-01"})],
       lambda s: all_of(((W.find_host(s, "compute-03") or {}).get("status") == "disabled", "compute-03 is still enabled"),
                        (get(s, "instances", "render-01").get("host") in ("compute-01", "compute-02"), "render-01 is still on compute-03"),
                        (get(s, "instances", "render-01").get("status") == "ACTIVE", "render-01 is not ACTIVE")),
       has("instances", "render-01", "server"))
def _(s):
    server(s, "render-01", host="compute-03")


@fault("server_stray", "compute quota",
       "a forgotten test server burns quota", "An old load-test server, loadtest-old, was never removed.",
       "Delete the server loadtest-old and keep loadtest-runner.", "Compute > Instances.", "loadtest-old is no longer used.",
       "openstack server delete", "loadtest-old gone, loadtest-runner kept.",
       [("delete_instance", {"instance_id": "loadtest-old"})],
       lambda s: check(not get(s, "instances", "loadtest-old"), "loadtest-old still exists"),
       has("instances", "loadtest-runner", "server"))
def _(s):
    server(s, "loadtest-old")
    server(s, "loadtest-runner")


# ═══ Cinder ══════════════════════════════════════════════════════════════════
@fault("vol_attach", "storage cinder volume",
       "the mail spool volume is detached", "mail-01 came back from a rebuild without its volume vol-mailspool.",
       "Attach vol-mailspool to mail-01.", "Volumes (openstack volume list).", "vol-mailspool is 'available', attached to nothing.",
       "openstack server add volume", "vol-mailspool in-use on mail-01.",
       [("attach_volume", {"volume": "vol-mailspool", "instance_id": "mail-01"})],
       lambda s: check(get(s, "volumes", "vol-mailspool").get("attached_to") == get(s, "instances", "mail-01").get("id", "?"),
                       "vol-mailspool is not attached to mail-01"),
       has("volumes", "vol-mailspool", "volume"))
def _(s):
    server(s, "mail-01")
    volume(s, "vol-mailspool")


@fault("vol_extend", "storage cinder volume",
       "a spare volume is too small for the restore", "Tonight's restore needs 60 GB and vol-restore-target has 20 GB.",
       "Extend vol-restore-target to 60 GB.", "Volumes > vol-restore-target.", "The volume is 20 GB and detached.",
       "openstack volume set --size", "Size 60 GB or more.",
       [("extend_volume", {"volume": "vol-restore-target", "size_gb": 60})],
       lambda s: check(int(get(s, "volumes", "vol-restore-target").get("size_gb") or 0) >= 60, "vol-restore-target is smaller than 60 GB"))
def _(s):
    volume(s, "vol-restore-target")


@fault("vol_grow_used", "storage cinder volume resize",
       "an attached database volume is full", "vol-ledger on ledger-01 is full and this cloud cannot extend in-use volumes.",
       "Grow vol-ledger to 80 GB and leave it attached to ledger-01.", "Volumes > vol-ledger.", "vol-ledger is 40 GB and in-use.",
       "Detach, extend, attach again.", "80 GB or more and attached to ledger-01.",
       [("detach_volume", {"volume": "vol-ledger"}), ("extend_volume", {"volume": "vol-ledger", "size_gb": 80}),
        ("attach_volume", {"volume": "vol-ledger", "instance_id": "ledger-01"})],
       lambda s: all_of((int(get(s, "volumes", "vol-ledger").get("size_gb") or 0) >= 80, "vol-ledger is smaller than 80 GB"),
                        (get(s, "volumes", "vol-ledger").get("attached_to") == get(s, "instances", "ledger-01").get("id", "?"),
                         "vol-ledger is not attached to ledger-01")),
       has("volumes", "vol-ledger", "volume"))
def _(s):
    server(s, "ledger-01")
    volume(s, "vol-ledger", 40, on="ledger-01")


@fault("vol_snapshot", "snapshot backup storage cinder",
       "the CRM volume has no snapshot", "An upgrade starts at 18:00 and vol-crm has no restore point.",
       "Create the snapshot snap-crm-preupgrade of vol-crm.", "Volume snapshots.", "No snapshot of vol-crm exists.",
       "openstack volume snapshot create", "Snapshot snap-crm-preupgrade of vol-crm.",
       [("create_volume_snapshot", {"volume": "vol-crm", "snapshot_name": "snap-crm-preupgrade"})],
       lambda s: check(get(s, "volume_snapshots", "snap-crm-preupgrade").get("volume") == "vol-crm", "snap-crm-preupgrade of vol-crm does not exist"),
       has("volumes", "vol-crm", "volume"))
def _(s):
    volume(s, "vol-crm")


@fault("vol_restore", "snapshot backup storage cinder volume",
       "a deleted volume must be restored", "The wiki volume was deleted; only snap-wiki-nightly remains.",
       "Create the volume vol-wiki-restored from snap-wiki-nightly.", "Volume snapshots > snap-wiki-nightly.",
       "The wiki data exists only as a snapshot.", "openstack volume create --snapshot",
       "vol-wiki-restored created from snap-wiki-nightly; keep the snapshot.",
       [("create_volume", {"name": "vol-wiki-restored", "snapshot": "snap-wiki-nightly"})],
       lambda s: check(get(s, "volumes", "vol-wiki-restored").get("source_snapshot") == get(s, "volume_snapshots", "snap-wiki-nightly").get("id", "?"),
                       "vol-wiki-restored has not been restored from the snapshot"),
       has("volume_snapshots", "snap-wiki-nightly", "snapshot"))
def _(s):
    s["volume_snapshots"].append({"id": W.uuid(), "name": "snap-wiki-nightly", "volume": "vol-wiki", "volume_id": "gone", "size_gb": 10,
                                  "status": "available", "created": "2026-09-30T01:00:00Z", "project": PROD, "seed": True})


@fault("vol_orphan", "storage cinder quota",
       "an orphaned volume occupies quota", "vol-old-migration was left behind and counts against the storage quota.",
       "Delete vol-old-migration and keep vol-archive.", "Volumes.", "vol-old-migration is not attached and not needed.",
       "openstack volume delete", "vol-old-migration gone, vol-archive kept.",
       [("delete_volume", {"volume": "vol-old-migration"})],
       lambda s: check(not get(s, "volumes", "vol-old-migration"), "vol-old-migration still exists"),
       has("volumes", "vol-archive", "volume"))
def _(s):
    volume(s, "vol-old-migration")
    volume(s, "vol-archive")


# ═══ security groups ═════════════════════════════════════════════════════════
@fault("sg_open", "security-group network neutron firewall",
       "the API port is not open", "Clients cannot reach api-01 on 8443.",
       "Allow TCP 8443 from anywhere in the security group api-sg.", "Network > Security groups > api-sg.",
       "api-sg has no ingress rule for 8443.", "openstack security group rule create --dst-port", "Ingress tcp 8443 from 0.0.0.0/0; no SSH opened.",
       [("add_security_group_rule", {"name": "api-sg", "protocol": "tcp", "port": 8443, "remote": "0.0.0.0/0"})],
       lambda s: check("0.0.0.0/0" in open_from(s, "api-sg", 8443), "8443 is still closed in api-sg"),
       lambda s: check(not open_from(s, "api-sg", 22), "api-sg now also opens SSH"))
def _(s):
    group(s, "api-sg", (80, "0.0.0.0/0"))
    server(s, "api-01", sgs=["api-sg"])


@fault("sg_ssh", "security-group network neutron security",
       "SSH is open to the internet", "Scan report: jump-01 accepts SSH from 0.0.0.0/0 through jump-sg.",
       "In jump-sg allow SSH from the office range only.", "Network > Security groups > jump-sg.", "jump-sg allows tcp/22 from 0.0.0.0/0.",
       "Delete the wide rule and create a narrow one.", f"tcp/22 only from {OFFICE}.",
       [("delete_security_group_rule", {"sg": "jump-sg", "port": 22}),
        ("add_security_group_rule", {"name": "jump-sg", "protocol": "tcp", "port": 22, "remote": OFFICE})],
       lambda s: check(open_from(s, "jump-sg", 22) == [OFFICE], "SSH in jump-sg is not limited to the office range"),
       has("instances", "jump-01", "server"))
def _(s):
    group(s, "jump-sg", (22, "0.0.0.0/0"))
    server(s, "jump-01", sgs=["jump-sg"])


@fault("sg_attach", "security-group network neutron",
       "a server lacks its security group", "metrics-01 is unreachable on 9090: it never got the group metrics-sg.",
       "Add the security group metrics-sg to metrics-01.", "Compute > Instances > metrics-01, security groups.",
       "metrics-01 only has the default group.", "openstack server add security group", "metrics-sg attached to metrics-01.",
       [("add_server_sg", {"instance_id": "metrics-01", "security_group": "metrics-sg"})],
       lambda s: check("metrics-sg" in (get(s, "instances", "metrics-01").get("security_groups") or []), "metrics-sg is not attached to metrics-01"),
       lambda s: check(open_from(s, "default", 9090) == [], "9090 was opened in the default group instead"))
def _(s):
    group(s, "metrics-sg", (9090, "10.0.0.0/8"))
    server(s, "metrics-01")


@fault("sg_detach", "security-group network neutron security",
       "a debugging group was left on a server", "db-01 still carries debug-open-sg, which opens every TCP port.",
       "Remove debug-open-sg from db-01 and keep db-sg.", "Compute > Instances > db-01, security groups.", "debug-open-sg is attached to db-01.",
       "openstack server remove security group", "db-01 has db-sg and not debug-open-sg.",
       [("remove_server_sg", {"instance_id": "db-01", "security_group": "debug-open-sg"})],
       lambda s: check("debug-open-sg" not in (get(s, "instances", "db-01").get("security_groups") or []), "debug-open-sg is still on db-01"),
       lambda s: check("db-sg" in (get(s, "instances", "db-01").get("security_groups") or []), "db-sg was removed from db-01"))
def _(s):
    group(s, "db-sg", (5432, "10.0.0.0/24"))
    group(s, "debug-open-sg", (1, "0.0.0.0/0"))
    get(s, "security_groups", "debug-open-sg")["rules"][-1].update(port_min=1, port_max=65535)
    server(s, "db-01", sgs=["db-sg", "debug-open-sg"])


# ═══ Neutron networks, routers, floating IPs ═════════════════════════════════
@fault("fip_attach", "floating-ip network neutron",
       "the shop server has no public address", "shop-01 cannot be reached from outside: its floating IP was never associated.",
       "Associate floating IP 172.24.4.150 with shop-01.", "Network > Floating IPs.", "172.24.4.150 is DOWN and unassigned.",
       "openstack server add floating ip", "172.24.4.150 on shop-01.",
       [("associate_floating_ip", {"address": "172.24.4.150", "instance_id": "shop-01"})],
       lambda s: check(holder(s, "172.24.4.150") == "shop-01", "172.24.4.150 is not on shop-01"))
def _(s):
    server(s, "shop-01")
    fip(s, "172.24.4.150")


@fault("fip_move", "floating-ip network neutron migration",
       "the public address still points at the old server", "DNS resolves to 172.24.4.160, which is still on portal-old.",
       "Move floating IP 172.24.4.160 from portal-old to portal-new.", "Network > Floating IPs.", "172.24.4.160 is associated with portal-old.",
       "Disassociate it, then associate it with the new server.", "172.24.4.160 on portal-new.",
       [("disassociate_floating_ip", {"address": "172.24.4.160"}), ("associate_floating_ip", {"address": "172.24.4.160", "instance_id": "portal-new"})],
       lambda s: check(holder(s, "172.24.4.160") == "portal-new", "172.24.4.160 is not on portal-new"),
       has("instances", "portal-old", "server"))
def _(s):
    server(s, "portal-old")
    server(s, "portal-new")
    fip(s, "172.24.4.160", on="portal-old")


@fault("fip_release", "floating-ip quota network",
       "an unused floating IP is still allocated", "172.24.4.170 has been idle for months and uses the floating IP quota.",
       "Release the floating IP 172.24.4.170.", "Network > Floating IPs.", "172.24.4.170 is allocated to nothing.",
       "openstack floating ip delete", "The address is released.",
       [("release_floating_ip", {"address": "172.24.4.170"})],
       lambda s: check(not get(s, "floating_ips", "172.24.4.170", "address"), "172.24.4.170 is still allocated"))
def _(s):
    fip(s, "172.24.4.170")


@fault("router_iface", "router network neutron",
       "a subnet is not routed", "Servers on reports-net cannot leave their subnet: router1 has no interface on it.",
       "Add reports-net-subnet as an interface of router1.", "Network > Routers > router1, interfaces.", "router1 has no port on reports-net-subnet.",
       "openstack router add subnet", "router1 has an interface on reports-net-subnet.",
       [("add_router_interface", {"router": "router1", "subnet": "reports-net-subnet"})],
       lambda s: check(any(i["subnet"] == "reports-net-subnet" for i in get(s, "routers", "router1").get("interfaces", [])),
                       "router1 has no interface on reports-net-subnet"))
def _(s):
    net(s, "reports-net", "10.21.0.0/24")


@fault("router_gateway", "router network neutron",
       "a router has no external gateway", "Nothing behind edge-router reaches the outside world.",
       "Set the external gateway of edge-router to the public network.", "Network > Routers > edge-router.", "edge-router has no external gateway.",
       "openstack router set --external-gateway", "Gateway network public.",
       [("set_router_gateway", {"router": "edge-router", "network": "public"})],
       lambda s: check(get(s, "routers", "edge-router").get("external_network") == "public", "edge-router has no public gateway"))
def _(s):
    router(s, "edge-router", external=None)


@fault("router_up", "router network neutron",
       "a router is administratively down", "The partner network is cut off: partner-router is down.",
       "Bring partner-router administratively up.", "Network > Routers.", "partner-router admin state is DOWN.",
       "openstack router set --enable", "partner-router admin state UP.",
       [("set_router", {"router": "partner-router", "enable": "true"})],
       lambda s: check(get(s, "routers", "partner-router").get("admin_state") is True, "partner-router is still down"))
def _(s):
    router(s, "partner-router", admin=False)


@fault("subnet_dhcp", "subnet network neutron",
       "new servers get no address configuration", "Servers on lab-net boot without network: DHCP is off on the subnet.",
       "Enable DHCP on lab-net-subnet.", "Network > Networks > lab-net > subnet.", "DHCP is disabled on lab-net-subnet.",
       "openstack subnet set --dhcp", "DHCP enabled.",
       [("set_subnet", {"subnet": "lab-net-subnet", "dhcp": "true"})],
       lambda s: check(W.find_subnet(s, "lab-net-subnet")[1] and W.find_subnet(s, "lab-net-subnet")[1].get("enable_dhcp"), "DHCP is still disabled"))
def _(s):
    net(s, "lab-net", "10.22.0.0/24", dhcp=False)


@fault("net_new", "network subnet neutron",
       "the batch team has no network", "The batch project kickoff needs its own network, which does not exist.",
       "Create network batch-net with a subnet batch-subnet 10.30.0.0/24.", "Network > Networks.", "batch-net does not exist.",
       "openstack network create, then openstack subnet create", "batch-net with batch-subnet 10.30.0.0/24.",
       [("create_network", {"name": "batch-net"}), ("create_subnet", {"network": "batch-net", "name": "batch-subnet", "cidr": "10.30.0.0/24"})],
       lambda s: check(any(x["name"] == "batch-subnet" and x["cidr"] == "10.30.0.0/24" for x in get(s, "networks", "batch-net").get("subnets", [])),
                       "batch-net with batch-subnet 10.30.0.0/24 does not exist"))
def _(s):
    pass


# ═══ Keystone, quotas, key pairs ═════════════════════════════════════════════
@fault("keypair_add", "keypair security nova",
       "the deploy key pair is missing", "Deployments fail: the key pair deploy-key does not exist.",
       "Register the key pair deploy-key.", "Compute > Key pairs.", "No key pair named deploy-key.",
       "openstack keypair create", "Key pair deploy-key.",
       [("create_keypair", {"name": "deploy-key"})],
       lambda s: check(get(s, "keypairs", "deploy-key"), "deploy-key does not exist"))
def _(s):
    pass


@fault("keypair_revoke", "keypair security",
       "a leaked key pair is still registered", "The private half of old-ci-key was found in a public repository.",
       "Delete the key pair old-ci-key and keep lab-key.", "Compute > Key pairs.", "old-ci-key is still registered.",
       "openstack keypair delete", "old-ci-key gone, lab-key kept.",
       [("delete_keypair", {"name": "old-ci-key"})],
       lambda s: check(not get(s, "keypairs", "old-ci-key"), "old-ci-key is still registered"),
       has("keypairs", "lab-key", "key pair"))
def _(s):
    s["keypairs"].append({"name": "old-ci-key", "fingerprint": "SHA256:9f31c0aa", "type": "ssh", "owner": "admin"})


@fault("role_grant", "identity keystone role project",
       "a teammate cannot see the project", "alice must help in fixitlab-prod today and has no role there.",
       "Grant alice the member role on fixitlab-prod.", "Identity > Projects > fixitlab-prod > members.", "alice has no role on fixitlab-prod.",
       "openstack role add --user --project", "member, not admin.",
       [("role_add", {"user": "alice", "project": PROD, "role": "member"})],
       lambda s: check(role(s, "alice", PROD, "member"), "alice is not a member of fixitlab-prod"),
       lambda s: check(not role(s, "alice", PROD, "admin"), "alice was made admin"))
def _(s):
    pass


@fault("role_revoke", "identity keystone role security",
       "a service account is over-privileged", "platform-svc holds the admin role on the platform project.",
       "Replace platform-svc's admin role on platform with member only.", "Identity > role assignments.", "platform-svc is admin on platform.",
       "openstack role remove", "No admin role; member stays.",
       [("role_remove", {"user": "platform-svc", "project": "platform", "role": "admin"})],
       lambda s: check(not role(s, "platform-svc", "platform", "admin"), "platform-svc is still admin"),
       lambda s: check(role(s, "platform-svc", "platform", "member"), "platform-svc lost its member role"))
def _(s):
    s["role_assignments"].append({"user": "platform-svc", "project": "platform", "role": "admin"})


@fault("user_disable", "identity keystone user security",
       "a departed user is still enabled", "bob left the company last week and can still log in.",
       "Disable the user bob (do not delete the account).", "Identity > Users.", "bob is enabled.",
       "openstack user set --disable", "bob disabled.",
       [("set_user", {"user": "bob", "disable": "true"})],
       lambda s: check(get(s, "users", "bob").get("enabled") is False, "bob is still enabled"),
       has("users", "bob", "user"))
def _(s):
    s["users"].append({"name": "bob", "default_project": "analytics", "enabled": True})


@fault("project_new", "identity keystone project user",
       "a new team has no project", "The research team starts Monday and has neither a project nor a user.",
       "Create project research and user rosa, and grant rosa the member role on research.", "Identity > Projects and Users.",
       "Neither research nor rosa exists.", "openstack project create, user create, role add", "rosa is member of research.",
       [("create_project", {"name": "research"}), ("create_user", {"name": "rosa", "project": "research"}),
        ("role_add", {"user": "rosa", "project": "research", "role": "member"})],
       lambda s: check(get(s, "projects", "research") and get(s, "users", "rosa") and role(s, "rosa", "research", "member"),
                       "rosa is not a member of a project called research"))
def _(s):
    pass


@fault("quota_raise", "quota identity project",
       "the analytics project hit its instance quota", "analytics cannot launch: its instance quota is 2 and finance approved 8.",
       "Set the instance quota of the analytics project to 8.", "Identity > Projects > analytics > quotas.", "The instances quota of analytics is 2.",
       "openstack quota set --instances", "analytics instances quota 8 (not the production project's).",
       [("set_quota", {"project": "analytics", "instances": 8})],
       lambda s: check(s["quotas"]["analytics"]["instances"] == 8, "the analytics instance quota is not 8"),
       lambda s: check(s["quotas"][PROD]["instances"] == 10, "the production quota was changed"))
def _(s):
    s["quotas"]["analytics"]["instances"] = 2


# ═══ Glance and Heat ═════════════════════════════════════════════════════════
def image(s, name, visibility):
    s["images"].append({"id": W.uuid(), "name": name, "status": "active", "size_gb": 8, "visibility": visibility, "owner": PROD,
                        "min_disk": 8, "min_ram": 1, "members": [], "disk_format": "qcow2"})


@fault("image_private", "image glance security",
       "an internal image is published to everyone", "The image hardened-internal is public to every tenant of the cloud.",
       "Set the visibility of hardened-internal to private.", "Compute > Images.", "Its visibility is public.",
       "openstack image set --private", "Visibility private.",
       [("set_image", {"image": "hardened-internal", "visibility": "private"})],
       lambda s: check(get(s, "images", "hardened-internal").get("visibility") == "private", "hardened-internal is not private"),
       has("images", "hardened-internal", "image"))
def _(s):
    image(s, "hardened-internal", "public")


@fault("image_share", "image glance project",
       "another project cannot use the golden image", "analytics needs golden-etl, which is private to fixitlab-prod.",
       "Share golden-etl with analytics and accept it from analytics.", "Compute > Images > golden-etl, members.",
       "The image is private and has no member.", "openstack image set --shared, image add project, image set --accept",
       "Visibility shared (not public); analytics membership accepted.",
       [("set_image", {"image": "golden-etl", "visibility": "shared"}), ("share_image", {"image": "golden-etl", "project": "analytics"}),
        ("set_image_member_status", {"image": "golden-etl", "status": "accepted", "as_project": "analytics"})],
       lambda s: check(get(s, "images", "golden-etl").get("visibility") == "shared"
                       and {"project": "analytics", "status": "accepted"} in get(s, "images", "golden-etl").get("members", []),
                       "analytics has not accepted a shared golden-etl"))
def _(s):
    image(s, "golden-etl", "private")


@fault("stack_fix", "heat stack orchestration",
       "a Heat stack failed on a bad flavor", "Stack status-page is CREATE_FAILED: its flavor parameter does not exist.",
       "Update stack status-page so that it completes with flavor m1.small.", "Orchestration > Stacks > status-page.",
       "The stack asks for flavor m1.smal.", "openstack stack update --parameter", "Stack status ending in _COMPLETE with flavor m1.small.",
       [("update_heat_stack", {"name": "status-page", "parameters": {"flavor": "m1.small"}})],
       lambda s: check(str(get(s, "heat_stacks", "status-page").get("status", "")).endswith("_COMPLETE")
                       and get(s, "heat_stacks", "status-page")["parameters"].get("flavor") == "m1.small", "status-page has not completed with m1.small"))
def _(s):
    s["heat_stacks"].append({"id": W.uuid(), "name": "status-page", "project": PROD, "status": "CREATE_FAILED",
                             "reason": "Resource CREATE failed: FlavorNotFound: resources.web_server: No Flavor found for 'm1.smal'",
                             "created": W.now_iso(-3600), "updated": W.now_iso(-3600),
                             "parameters": {"image": "ubuntu-22.04", "flavor": "m1.smal", "network": "private", "key_name": "lab-key"},
                             "resources": [{"name": "web_server", "type": "OS::Nova::Server", "status": "CREATE_FAILED"}], "server": ""})


@fault("stack_new", "heat stack orchestration",
       "a service was never deployed from its template", "The docs service should be a Heat stack named docs-site; none exists.",
       "Create the Heat stack docs-site with flavor m1.tiny.", "Orchestration > Stacks.", "There is no stack docs-site.",
       "openstack stack create --parameter", "docs-site is CREATE_COMPLETE with flavor m1.tiny.",
       [("create_heat_stack", {"name": "docs-site", "parameters": {"flavor": "m1.tiny"}})],
       lambda s: check(get(s, "heat_stacks", "docs-site").get("status") == "CREATE_COMPLETE"
                       and get(s, "heat_stacks", "docs-site")["parameters"].get("flavor") == "m1.tiny", "docs-site is not CREATE_COMPLETE on m1.tiny"))
def _(s):
    pass


# Faults below teach one named topic each; `TOPICS` says which lab series plants which.
def flavor(s, name):
    return next((f for f in s["flavors"] if f["name"] == name), {})


def shape(name, vcpus, ram, disk, label):
    def pred(s):
        f = flavor(s, name)
        return check((f.get("vcpus"), f.get("ram_gb"), f.get("disk_gb")) == (vcpus, ram, disk), label)
    return pred


@fault("flavor_create", "flavor compute",
       "the analytics flavor does not exist", "The data team's deploy asks for flavor r1.large, which nobody created.",
       "Create flavor r1.large with 2 vCPUs, 16 GB RAM and a 40 GB disk.", "Admin > Flavors (openstack flavor list).",
       "There is no flavor r1.large.", "openstack flavor create --vcpus 2 --ram 16384 --disk 40 r1.large", "r1.large: 2 vCPU, 16384 MB, 40 GB.",
       [("create_flavor", {"name": "r1.large", "vcpus": 2, "ram_gb": 16, "disk_gb": 40})],
       shape("r1.large", 2, 16, 40, "flavor r1.large with 2 vCPUs, 16 GB and 40 GB does not exist"),
       lambda s: check(flavor(s, "m1.large"), "flavor m1.large was deleted"))
def _(s):
    pass


@fault("flavor_retire", "flavor compute quota",
       "an oversized flavor is still offered", "Tenants keep launching the retired 64 GB flavor legacy.huge.",
       "Delete flavor legacy.huge and keep the m1 flavors.", "Admin > Flavors.", "legacy.huge is still published.",
       "openstack flavor delete", "legacy.huge gone.",
       [("delete_flavor", {"name": "legacy.huge"})],
       lambda s: check(not flavor(s, "legacy.huge"), "legacy.huge is still offered"),
       lambda s: check(all(flavor(s, n) for n in ("m1.tiny", "m1.small", "m1.medium", "m1.large")), "a standard flavor was deleted"))
def _(s):
    s["flavors"].append({"name": "legacy.huge", "vcpus": 16, "ram_gb": 64, "disk_gb": 320, "properties": {}})


@fault("flavor_pinning", "flavor compute",
       "a latency flavor does not pin CPUs", "The packet processor jitters: flavor c1.pinned shares host CPUs.",
       "Set hw:cpu_policy=dedicated on flavor c1.pinned.", "Admin > Flavors > c1.pinned, metadata (openstack flavor show c1.pinned).",
       "The flavor has no hw:cpu_policy extra spec.", "openstack flavor set --property hw:cpu_policy=dedicated c1.pinned",
       "c1.pinned has property hw:cpu_policy='dedicated'.",
       [("set_flavor", {"name": "c1.pinned", "property": "hw:cpu_policy=dedicated"})],
       lambda s: check((flavor(s, "c1.pinned").get("properties") or {}).get("hw:cpu_policy") == "dedicated", "c1.pinned does not pin CPUs"),
       lambda s: check(flavor(s, "c1.pinned"), "flavor c1.pinned was deleted"))
def _(s):
    s["flavors"].append({"name": "c1.pinned", "vcpus": 4, "ram_gb": 8, "disk_gb": 40, "properties": {}})


@fault("flavor_wrong_size", "flavor compute resize",
       "a flavor was published with the wrong size", "Flavor w1.web promises 4 GB but was created with 1 GB, so web servers run out of memory.",
       "Recreate flavor w1.web with 2 vCPUs, 4 GB RAM and a 20 GB disk.", "Admin > Flavors > w1.web.",
       "w1.web has 1 GB RAM; flavor sizes cannot be edited in place.", "openstack flavor delete, then openstack flavor create with the same name.",
       "w1.web: 2 vCPU, 4096 MB, 20 GB.",
       [("delete_flavor", {"name": "w1.web"}), ("create_flavor", {"name": "w1.web", "vcpus": 2, "ram_gb": 4, "disk_gb": 20})],
       shape("w1.web", 2, 4, 20, "w1.web is not 2 vCPUs, 4 GB and 20 GB"),
       lambda s: check(flavor(s, "m1.small"), "flavor m1.small was deleted"))
def _(s):
    s["flavors"].append({"name": "w1.web", "vcpus": 2, "ram_gb": 1, "disk_gb": 20, "properties": {}})


@fault("fip_allocate", "floating-ip network",
       "a new server has no floating IP at all", "partner-gw-01 must be reachable from outside and no address was ever allocated for it.",
       "Allocate a floating IP from the public network and associate it with partner-gw-01.", "Network > Floating IPs.",
       "partner-gw-01 has no floating IP.", "openstack floating ip create public, then openstack server add floating ip",
       "partner-gw-01 holds a floating IP.",
       [("allocate_floating_ip", {"pool": "public"}), ("__new_fip__", {"instance_id": "partner-gw-01"})],
       lambda s: check(get(s, "instances", "partner-gw-01").get("floating_ip"), "partner-gw-01 has no floating IP"),
       has("instances", "partner-gw-01", "server"))
def _(s):
    server(s, "partner-gw-01")


@fault("quota_cores", "quota project",
       "the analytics core quota blocks the batch run", "Launching the nightly batch fails: analytics may only use 4 cores.",
       "Raise the cores quota of project analytics to 32.", "Identity > Projects > analytics > quotas.", "The cores quota of analytics is 4.",
       "openstack quota set --cores 32 analytics", "analytics cores quota 32; production untouched.",
       [("set_quota", {"project": "analytics", "cores": 32})],
       lambda s: check(s["quotas"]["analytics"]["cores"] == 32, "the analytics core quota is not 32"),
       lambda s: check(s["quotas"][PROD]["cores"] == 40, "the production quota was changed"))
def _(s):
    s["quotas"]["analytics"]["cores"] = 4


@fault("quota_volumes", "quota project storage",
       "the analytics volume quota is too small", "analytics cannot create volumes: the storage quota is 20 GB.",
       "Set the volume storage quota (gigabytes) of project analytics to 500.", "openstack quota show analytics.",
       "gigabytes is 20 for analytics.", "openstack quota set --gigabytes 500 analytics", "analytics gigabytes quota 500.",
       [("set_quota", {"project": "analytics", "gigabytes": 500})],
       lambda s: check(s["quotas"]["analytics"]["gigabytes"] == 500, "the analytics storage quota is not 500 GB"),
       lambda s: check(s["quotas"][PROD]["gigabytes"] == 500, "the production quota was changed"))
def _(s):
    s["quotas"]["analytics"]["gigabytes"] = 20


@fault("quota_fips", "quota project network floating-ip",
       "one project can drain the public address pool", "The sandbox-like analytics project may hold 50 floating IPs from a small pool.",
       "Limit project analytics to 2 floating IPs.", "openstack quota show analytics.", "floatingips is 50 for analytics.",
       "openstack quota set --floating-ips 2 analytics", "analytics floatingips quota 2.",
       [("set_quota", {"project": "analytics", "floatingips": 2})],
       lambda s: check(s["quotas"]["analytics"]["floatingips"] == 2, "the analytics floating IP quota is not 2"),
       lambda s: check(s["quotas"][PROD] == s["_quota_prod"], "the production quota was changed"))
def _(s):
    s["quotas"]["analytics"]["floatingips"] = 50
    s["_quota_prod"] = dict(s["quotas"][PROD])


@fault("stack_delete", "heat stack orchestration",
       "a finished demo stack is still running", "The stack demo-site was for last week's demo and still holds a server.",
       "Delete the Heat stack demo-site, which removes its server too.", "Orchestration > Stacks.", "demo-site still exists.",
       "openstack stack delete demo-site", "No stack demo-site and no demo-site server.",
       [("delete_heat_stack", {"name": "demo-site"})],
       lambda s: check(not get(s, "heat_stacks", "demo-site") and not get(s, "instances", "demo-site-web_server"), "demo-site or its server still exists"))
def _(s):
    srv = server(s, "demo-site-web_server")
    s["heat_stacks"].append({"id": W.uuid(), "name": "demo-site", "project": PROD, "status": "CREATE_COMPLETE",
                             "reason": "Stack CREATE completed successfully", "created": W.now_iso(-600000), "updated": W.now_iso(-600000),
                             "parameters": {"image": "ubuntu-22.04", "flavor": "m1.small", "network": "private", "key_name": "lab-key"},
                             "resources": [{"name": "web_server", "type": "OS::Nova::Server", "status": "CREATE_COMPLETE"}],
                             "server": get(s, "instances", "demo-site-web_server").get("id")})


BY_KEY = catalogue(FAULTS)

# lab series (the word in the slug) -> the faults that teach it; a lab of the series gets two of them
TOPICS = {
    "flavors": ("flavor_create", "flavor_retire", "flavor_pinning", "flavor_wrong_size", "server_resize"),
    "floating-ips": ("fip_attach", "fip_move", "fip_release", "fip_allocate"),
    "quotas": ("quota_raise", "quota_cores", "quota_volumes", "quota_fips"),
    "nova": ("server_start", "server_resize", "host_enable", "host_drain", "server_stray"),
    "heat": ("stack_fix", "stack_new", "stack_delete"),
    "security-groups": ("sg_open", "sg_ssh", "sg_attach", "sg_detach"),
}

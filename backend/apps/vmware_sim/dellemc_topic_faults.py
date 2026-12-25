"""Dell EMC fault families for the combined-ticket labs, one group per slug topic (see ``infra_fault_kit``).

Every family adds its own hosts, storage groups, volumes, ports, SRDF groups or PowerStore/Data Domain objects, so
two of them can be open in one lab and none of them touches the seeded production views.
"""
from __future__ import annotations

from . import dellemc_model as m
from .infra_fault_kit import family


def fam(topic, name, variants, **kw):
    family("dellemc", topic, name, variants, **kw)


def V(*rows, keys):
    return [dict(zip(keys.split(), r)) for r in rows]


def find(items, **match) -> dict:
    return next((i for i in items if all(i.get(k) == v for k, v in match.items())), {})


def sg(s, name):
    return find(s["storage_groups"], name=name)


def vol(s, vid):
    return find(s["volumes"], id=vid)


def sg_vols(s, name):
    return m.sg_volumes(s, name)


def add_sg(s, name, *vids, size=20, alloc=2, slo="Optimized", **extra):
    s["storage_groups"].append({"name": name, "array": m.ARRAY_ID, "volumes": list(vids), "slo": slo, "compression": False,
                                "host_io_limit": None, "parent": None, **extra})
    for vid in vids:
        add_vol(s, vid, size=size, alloc=alloc, group=name)


def add_vol(s, vid, size=20, alloc=2, group=None):
    s["volumes"].append({"id": vid, "size_gb": size, "allocated_gb": alloc, "storage_group": group, "status": "Ready", "emulation": "FBA"})


def add_host(s, name, *wwns):
    s["hosts"].append({"name": name, "initiators": list(wwns), "host_type": "Linux"})


def add_ports(s, *ports, status="online"):
    for p in ports:
        s["ports"].append({"id": p, "director": p.split(":")[0], "status": status, "speed": "32Gb/s"})


def add_pg(s, name, *ports):
    s["port_groups"].append({"name": name, "ports": list(ports)})


def add_zone(s, wwn, port, name, active=True):
    s["zones"].append({"name": name, "initiator": wwn, "port": port, "active": active})


def add_mv(s, name, group, host, pg):
    s["masking_views"].append({"name": name, "storage_group": group, "host": host, "port_group": pg})


def wwn(tag, n=1):
    return f"10:00:00:00:c9:{tag}:00:{n:02d}"


def sees(s, host, vid):
    return any(x["volume"] == vid for x in m.host_view(s, host)["luns"])


def fabric(s, v, *, zones=("A", "B"), pg_ports=("A", "B"), active=True, mapped=True):
    """A host with its own two front-end ports, port group, storage group and masking view."""
    ports = {"A": f"FA-{v['dir']}:6", "B": f"FA-{v['dir']}:7"}
    add_ports(s, *ports.values())
    add_pg(s, f"PG_{v['host']}", *(ports[x] for x in pg_ports))
    add_host(s, v["host"], wwn(v["tag"]))
    add_sg(s, f"SG_{v['host']}", v["vid"])
    for x in zones:
        add_zone(s, wwn(v["tag"]), ports[x], f"z_{v['host']}_{x}", active=active)
    if mapped:
        add_mv(s, f"MV_{v['host']}", f"SG_{v['host']}", v["host"], f"PG_{v['host']}")


def port(v, side):
    return f"FA-{v['dir']}:{6 if side == 'A' else 7}"


def logged(s, v):
    return set(m.initiator_logins(s, wwn(v["tag"])))


_H = V(("app11", "3D", "a1", "7A01"), ("mail12", "4D", "a2", "7A02"), ("bi13", "5D", "a3", "7A03"), ("kdc14", "6D", "a4", "7A04"), keys="host dir tag vid")

# ═══ fc ══════════════════════════════════════════════════════════════════════

fam("fc", "zone-missing", _H,
    title="{host} cannot log in to the array: no fabric zone",
    ticket="{host} was cabled and registered, and MV_{host} exists, but the host sees no disks. Its HBA is not logged in anywhere.",
    goal="{host} is logged in on both fabrics and sees volume {vid} after a rescan.",
    fix="Fabric zoning: create zones for {host}'s WWPN to FA-{dir}:6 and FA-{dir}:7, then rescan {host}.",
    look="Check initiator logins of {host} and the zones.", approach="Zone the WWPN to both ports of PG_{host}, then rescan.",
    learn="An FC initiator needs an active zone to each target port before it can log in",
    setup=lambda s, v: fabric(s, v, zones=()),
    checks=[("login", "{host} is logged in to both ports of PG_{host}", "Zone {host} to both ports", lambda s, v: logged(s, v) == {port(v, "A"), port(v, "B")}, "{host} is not logged in to both ports"),
            ("scan", "{host} has discovered volume {vid}", "Rescan {host}", lambda s, v: v["vid"] in s["host_scans"].get(v["host"], []) and sees(s, v["host"], v["vid"]), "{host} has not discovered {vid}")],
    steps=lambda v: [("create_zone", {"initiator": wwn(v["tag"]), "port": port(v, "A")}), ("create_zone", {"initiator": wwn(v["tag"]), "port": port(v, "B")}),
                     ("rescan_host", {"host": v["host"]})])

fam("fc", "zone-inactive", V(("erp15", "7D", "b1", "7B01"), ("web16", "8D", "b2", "7B02"), ("log17", "9D", "b3", "7B03"), ("dns18", "10D", "b4", "7B04"), keys="host dir tag vid"),
    title="{host} lost all paths after a zoneset change",
    ticket="Since the fabric change {host} shows no disks. Its zones are defined but someone left them inactive.",
    goal="Both zones of {host} are active and it sees {vid}.",
    fix="Activate zones z_{host}_A and z_{host}_B, then rescan {host}.",
    look="List zones and their active flag.", approach="Re-activate the existing zones rather than creating new ones.",
    learn="A defined zone does nothing until it is in the active zoneset",
    setup=lambda s, v: fabric(s, v, active=False),
    checks=[("login", "{host} has two live paths", "Activate both zones", lambda s, v: len(logged(s, v)) == 2, "{host} does not have two logins"),
            ("scan", "{host} has discovered volume {vid}", "Rescan {host}", lambda s, v: v["vid"] in s["host_scans"].get(v["host"], []) and len(logged(s, v)) == 2, "{host} has not rescanned with both paths")],
    steps=lambda v: [("set_zone_active", {"name": f"z_{v['host']}_A", "active": True}), ("set_zone_active", {"name": f"z_{v['host']}_B", "active": True}),
                     ("rescan_host", {"host": v["host"]})])

fam("fc", "single-path", V(("hv19", "11D", "c1", "7C01"), ("hv20", "12D", "c2", "7C02"), ("hv21", "13D", "c3", "7C03"), ("hv22", "14D", "c4", "7C04"), keys="host dir tag vid"),
    title="{host} runs on a single FC path",
    ticket="Multipath on {host} reports one path. PG_{host} holds only FA-{dir}:6, so one director failure takes the disks away.",
    goal="PG_{host} has two ports and {host} is logged in to both.",
    fix="Add port FA-{dir}:7 to PG_{host}, then zone {host} to it.",
    look="Count the ports in PG_{host} and the zones of {host}.", approach="Redundancy needs the second port in the port group and a zone to it.",
    learn="Two paths need two target ports and two zones",
    setup=lambda s, v: fabric(s, v, zones=("A",), pg_ports=("A",)),
    checks=[("pg", "PG_{host} contains FA-{dir}:6 and FA-{dir}:7", "Add the second port", lambda s, v: set(find(s["port_groups"], name="PG_" + v["host"])["ports"]) == {port(v, "A"), port(v, "B")}, "PG_{host} does not have both ports"),
            ("paths", "{host} has two live paths", "Zone {host} to the second port", lambda s, v: m.host_view(s, v["host"])["paths"] >= 2, "{host} still has one path")],
    steps=lambda v: [("add_port", {"port_group": "PG_" + v["host"], "port": port(v, "B")}), ("create_zone", {"initiator": wwn(v["tag"]), "port": port(v, "B")})])

# ═══ host mapping ════════════════════════════════════════════════════════════

_HM = V(("new31", "15D", "d1", "7D01"), ("new32", "16D", "d2", "7D02"), ("new33", "17D", "d3", "7D03"), ("new34", "18D", "d4", "7D04"), keys="host dir tag vid")

fam("host-mapping", "masking-view", _HM,
    title="{host} is zoned and logged in but has no masking view",
    ticket="{host} logs in to the array yet sees nothing. SG_{host} holds its volume and PG_{host} its ports; no masking view joins them.",
    goal="A masking view presents SG_{host} to {host} through PG_{host}.",
    fix="Create masking view MV_{host} = SG_{host} + host {host} + PG_{host}, then rescan.",
    look="Search the masking views for {host}.", approach="Bind storage group, host and port group with a masking view.",
    learn="Masking view = storage group + host + port group",
    setup=lambda s, v: fabric(s, v, mapped=False),
    checks=[("mv", "SG_{host} is masked to {host} on PG_{host}", "Create the masking view",
             lambda s, v: bool(find(s["masking_views"], storage_group="SG_" + v["host"], host=v["host"], port_group="PG_" + v["host"])), "no masking view for {host}"),
            ("scan", "{host} has discovered volume {vid}", "Rescan {host}", lambda s, v: v["vid"] in s["host_scans"].get(v["host"], []), "{host} has not discovered {vid}")],
    steps=lambda v: [("create_masking_view", {"name": "MV_" + v["host"], "storage_group": "SG_" + v["host"], "host": v["host"], "port_group": "PG_" + v["host"]}),
                     ("rescan_host", {"host": v["host"]})])

fam("host-mapping", "register", V(("sap35", "19D", "e1", "7E01"), ("crm36", "20D", "e2", "7E02"), ("etl37", "21D", "e3", "7E03"), ("vdi38", "22D", "e4", "7E04"), keys="host dir tag vid"),
    title="{host} is racked but unknown to the array",
    ticket="{host} (WWPN " + "10:00:00:00:c9:{tag}:00:01) needs SG_{host} on PG_{host}. It is zoned already, but no host object exists.",
    goal="Host {host} is registered and sees {vid}.",
    fix="Hosts -> create {host} with WWPN 10:00:00:00:c9:{tag}:00:01; create MV_{host}; rescan.",
    look="Look for {host} under Hosts.", approach="Register the initiator as a host, then mask its storage group.",
    learn="The array only presents storage to registered initiators",
    setup=lambda s, v: (fabric(s, v, mapped=False), s["hosts"].remove(find(s["hosts"], name=v["host"]))),
    checks=[("host", "Host {host} owns its WWPN", "Register {host}", lambda s, v: find(s["hosts"], name=v["host"]).get("initiators") == [wwn(v["tag"])], "{host} is not registered with its WWPN"),
            ("sees", "{host} sees volume {vid}", "Create MV_{host}", lambda s, v: sees(s, v["host"], v["vid"]), "{host} does not see {vid}")],
    steps=lambda v: [("create_host", {"name": v["host"], "initiators": [wwn(v["tag"])]}),
                     ("create_masking_view", {"name": "MV_" + v["host"], "storage_group": "SG_" + v["host"], "host": v["host"], "port_group": "PG_" + v["host"]})])

fam("host-mapping", "stale", V(("old41", "23D", "f1", "7F01"), ("old42", "24D", "f2", "7F02"), ("old43", "25D", "f3", "7F03"), ("old44", "26D", "f4", "7F04"), keys="host dir tag vid"),
    title="The retired server {host} is still masked to live data",
    ticket="{host} was decommissioned but MV_{host} still presents SG_{host} to it. The storage group itself must be kept for archiving.",
    goal="{host} has no masking view; SG_{host} and volume {vid} are kept.",
    fix="Delete masking view MV_{host}.",
    look="List the masking views that include {host}.", approach="Remove only the view; keep storage group and volume.",
    learn="Deleting a masking view revokes access without touching data",
    setup=lambda s, v: fabric(s, v),
    checks=[("gone", "No masking view includes {host}", "Delete MV_{host}", lambda s, v: not find(s["masking_views"], host=v["host"]), "{host} is still in a masking view")],
    keep=[(lambda s, v: bool(sg(s, "SG_" + v["host"])) and bool(vol(s, v["vid"])), "SG_{host} and volume {vid} must be kept")],
    steps=lambda v: [("delete_masking_view", {"name": "MV_" + v["host"]})])

# ═══ volumes ═════════════════════════════════════════════════════════════════

_APPS = V(("SG_billing", "8A01", 40), ("SG_ledger", "8A02", 60), ("SG_search", "8A03", 80), ("SG_media", "8A04", 120), keys="sg vid size")

fam("volumes", "create", _APPS,
    title="{sg} has no volumes",
    ticket="The application team asked for two {size} GB thin volumes in {sg}. The storage group exists and is empty.",
    goal="{sg} holds two volumes of {size} GB.",
    fix="Volumes -> Create: 2 x {size} GB into {sg}.",
    look="Open {sg} and count its volumes.", approach="Create the volumes directly into the group.",
    learn="Thin volumes reserve subscription, not capacity",
    setup=lambda s, v: add_sg(s, v["sg"]),
    checks=[("vols", "{sg} holds two {size} GB volumes", "Create them", lambda s, v: [x["size_gb"] for x in sg_vols(s, v["sg"])] == [v["size"]] * 2, "{sg} does not hold two {size} GB volumes")],
    steps=lambda v: [("create_volume", {"size_gb": v["size"], "count": 2, "storage_group": v["sg"]})])

fam("volumes", "expand", V(("SG_pacs", "8B01", 50, 200), ("SG_cad", "8B02", 80, 250), ("SG_logs", "8B03", 40, 160), ("SG_git", "8B04", 60, 180), keys="sg vid size new"),
    title="Volume {vid} in {sg} is out of space",
    ticket="The filesystem on volume {vid} ({size} GB) is full. It must be {new} GB; data must stay in place.",
    goal="Volume {vid} is {new} GB.",
    fix="Volumes -> {vid} -> Expand to {new} GB.",
    look="Check the size and allocation of {vid}.", approach="Expand online; volumes cannot be shrunk or need recreating.",
    learn="PowerMax volumes expand online",
    setup=lambda s, v: add_sg(s, v["sg"], v["vid"], size=v["size"], alloc=v["size"] * 0.1),
    checks=[("size", "Volume {vid} is {new} GB", "Expand {vid}", lambda s, v: vol(s, v["vid"])["size_gb"] == v["new"], "{vid} is not {new} GB")],
    keep=[(lambda s, v: v["vid"] in sg(s, v["sg"])["volumes"], "{vid} must stay in {sg}")],
    steps=lambda v: [("expand_volume", {"volume_id": v["vid"], "size_gb": v["new"]})])

fam("volumes", "group", V(("SG_hr", "8C01"), ("SG_pay", "8C02"), ("SG_tax", "8C03"), ("SG_ops", "8C04"), keys="sg vid"),
    title="Volume {vid} was created outside {sg}",
    ticket="Volume {vid} was provisioned for {sg} but never added to it, so no host of the group sees it.",
    goal="Volume {vid} is a member of {sg}.",
    fix="Storage group {sg} -> Add volumes -> {vid}.",
    look="Find the storage group of {vid}.", approach="Add the existing volume to the group.",
    learn="A volume outside every storage group is invisible to hosts",
    setup=lambda s, v: (add_sg(s, v["sg"]), add_vol(s, v["vid"])),
    checks=[("in", "{vid} is in {sg}", "Add {vid}", lambda s, v: v["vid"] in sg(s, v["sg"])["volumes"], "{vid} is not in {sg}")],
    steps=lambda v: [("add_volumes_to_sg", {"storage_group": v["sg"], "volume_ids": [v["vid"]]})])

# ═══ storage pools ═══════════════════════════════════════════════════════════

_POOL = V(("SG_oltp_a", "9A01", "Diamond"), ("SG_oltp_b", "9A02", "Platinum"), ("SG_oltp_c", "9A03", "Gold"), ("SG_oltp_d", "9A04", "Diamond"), keys="sg vid slo")

fam("storage-pools", "slo", _POOL,
    title="{sg} runs at the wrong service level in SRP_1",
    ticket="{sg} carries a latency-sensitive workload but sits on Bronze in the storage pool. The agreed level is {slo}.",
    goal="{sg} has service level {slo}.",
    fix="Storage group {sg} -> Modify -> service level {slo}.",
    look="Read the service level of {sg}.", approach="Change the SLO; volumes stay where they are in the pool.",
    learn="Service levels decide how the pool treats a storage group",
    setup=lambda s, v: add_sg(s, v["sg"], v["vid"], slo="Bronze"),
    checks=[("slo", "{sg} is at {slo}", "Set {slo}", lambda s, v: sg(s, v["sg"])["slo"] == v["slo"], "{sg} is not {slo}")],
    steps=lambda v: [("modify_storage_group", {"name": v["sg"], "slo": v["slo"]})])

fam("storage-pools", "newgroup", V(("SG_mq", "9B01", "Gold"), ("SG_cache", "9B02", "Diamond"), ("SG_dev", "9B03", "Silver"), ("SG_qa", "9B04", "Bronze"), keys="sg vid slo"),
    title="Pool allocation request: {sg} on {slo}",
    ticket="A team needs a storage group {sg} in SRP_1 at {slo}, containing the spare volume {vid}.",
    goal="{sg} exists at {slo} and holds {vid}.",
    fix="Create storage group {sg} with service level {slo}, then add volume {vid}.",
    look="Find the unassigned volume {vid}.", approach="Create the group with the service level, then add the volume.",
    learn="Storage groups are how pool capacity is assigned to applications",
    setup=lambda s, v: add_vol(s, v["vid"]),
    checks=[("sg", "{sg} exists at {slo}", "Create {sg}", lambda s, v: sg(s, v["sg"]).get("slo") == v["slo"], "{sg} at {slo} does not exist"),
            ("vol", "{sg} holds volume {vid}", "Add {vid}", lambda s, v: v["vid"] in sg(s, v["sg"]).get("volumes", []), "{vid} is not in {sg}")],
    steps=lambda v: [("create_storage_group", {"name": v["sg"], "slo": v["slo"]}), ("add_volumes_to_sg", {"storage_group": v["sg"], "volume_ids": [v["vid"]]})])

fam("storage-pools", "limit", V(("SG_noisy_a", "9C01", 2000), ("SG_noisy_b", "9C02", 3000), ("SG_noisy_c", "9C03", 1500), ("SG_noisy_d", "9C04", 2500), keys="sg vid iops"),
    title="{sg} takes more than its share of the pool",
    ticket="The batch load of {sg} starves its neighbours in SRP_1. It is to be capped at {iops} IOPS.",
    goal="{sg} has a host I/O limit of {iops} IOPS.",
    fix="Storage group {sg} -> Host I/O limit {iops} IOPS.",
    look="Compare workload and limit of {sg} under Performance.", approach="Set the host I/O limit on the noisy group only.",
    learn="Host I/O limits cap a storage group's share of the array",
    setup=lambda s, v: (add_sg(s, v["sg"], v["vid"]), s["workloads"].update({v["sg"]: 12000})),
    checks=[("limit", "{sg} is limited to {iops} IOPS", "Set the limit", lambda s, v: sg(s, v["sg"])["host_io_limit"] == v["iops"], "{sg} is not limited to {iops}")],
    steps=lambda v: [("set_host_io_limit", {"storage_group": v["sg"], "iops": v["iops"]})])

# ═══ snapshots ═══════════════════════════════════════════════════════════════


def add_snap(s, name, group, gen=0, alloc=1):
    s["snapshots"].append({"name": name, "storage_group": group, "generation": gen, "created": m.now(), "created_h": 0,
                           "allocated_gb": alloc, "links": [], "restored": False, "expires_h": None})


def snaps(s, group, name=None):
    return [x for x in s["snapshots"] if x["storage_group"] == group and (name is None or x["name"] == name)]


fam("snapshots", "prechange", V(("SG_snap_a", "6A01", "pre_upgrade", 72), ("SG_snap_b", "6A02", "pre_patch", 48), ("SG_snap_c", "6A03", "pre_migrate", 96), ("SG_snap_d", "6A04", "pre_schema", 24), keys="sg vid snap ttl"),
    title="{sg} needs a SnapVX snapshot before the change",
    ticket="The change on {sg} starts tonight. Take a SnapVX snapshot {snap} that expires after {ttl} hours.",
    goal="{sg} has a snapshot {snap} with a {ttl}-hour lifetime.",
    fix="Data Protection -> SnapVX -> Create {snap} on {sg}, time to live {ttl} hours.",
    look="List the snapshots of {sg}.", approach="Create the snapshot with the lifetime, so it is cleaned up by itself.",
    learn="A TTL keeps pre-change snapshots from accumulating",
    setup=lambda s, v: add_sg(s, v["sg"], v["vid"]),
    checks=[("snap", "{sg} has snapshot {snap} expiring after {ttl} h", "Create {snap}",
             lambda s, v: any(x.get("expires_h") == s["clock_h"] + v["ttl"] for x in snaps(s, v["sg"], v["snap"])), "no {snap} with a {ttl} h lifetime on {sg}")],
    steps=lambda v: [("create_snapshot", {"storage_group": v["sg"], "name": v["snap"], "ttl_hours": v["ttl"]})])

fam("snapshots", "purge", V(("SG_purge_a", "6B01", "adhoc_old", "nightly"), ("SG_purge_b", "6B02", "poc_copy", "weekly"), ("SG_purge_c", "6B03", "tmp_before_fix", "hourly"), ("SG_purge_d", "6B04", "test_2024", "daily"), keys="sg vid old keep"),
    title="A forgotten snapshot {old} holds space on {sg}",
    ticket="{old} on {sg} has no expiry and its owner has released it. The {keep} snapshot must be kept.",
    goal="{old} is terminated and {keep} remains.",
    fix="SnapVX -> {sg} -> {old} generation 0 -> Terminate.",
    look="Compare the snapshots of {sg}.", approach="Terminate only the released snapshot.",
    learn="Snapshots without a TTL live until someone terminates them",
    setup=lambda s, v: (add_sg(s, v["sg"], v["vid"]), add_snap(s, v["old"], v["sg"], alloc=4), add_snap(s, v["keep"], v["sg"])),
    checks=[("gone", "Snapshot {old} is terminated", "Terminate {old}", lambda s, v: not snaps(s, v["sg"], v["old"]), "{old} still exists")],
    keep=[(lambda s, v: bool(snaps(s, v["sg"], v["keep"])), "{keep} must be kept")],
    steps=lambda v: [("terminate_snapshot", {"storage_group": v["sg"], "name": v["old"], "generation": 0})])

fam("snapshots", "linkcopy", V(("SG_src_a", "SG_tgt_a", "6C01", "6C11"), ("SG_src_b", "SG_tgt_b", "6C02", "6C12"), ("SG_src_c", "SG_tgt_c", "6C03", "6C13"), ("SG_src_d", "SG_tgt_d", "6C04", "6C14"), keys="sg tgt vid tvid"),
    title="Test team needs a writable copy of {sg}",
    ticket="Testers want the data of snapshot gold on {sg} presented through the prepared target group {tgt}.",
    goal="Snapshot gold of {sg} is linked to {tgt}.",
    fix="SnapVX -> {sg} -> gold -> Link to {tgt}.",
    look="Find the gold snapshot of {sg} and the volumes of {tgt}.", approach="Link the snapshot to the target group; never restore over production for a test.",
    learn="A linked target gives a writable copy without touching the source",
    setup=lambda s, v: (add_sg(s, v["sg"], v["vid"]), add_sg(s, v["tgt"], v["tvid"], alloc=0), add_snap(s, "gold", v["sg"])),
    checks=[("link", "gold of {sg} is linked to {tgt}", "Link gold", lambda s, v: any(l["target_sg"] == v["tgt"] for x in snaps(s, v["sg"], "gold") for l in x["links"]), "gold is not linked to {tgt}")],
    keep=[(lambda s, v: not any(x["restored"] for x in snaps(s, v["sg"])), "production {sg} must not be restored over")],
    steps=lambda v: [("link_snapshot", {"storage_group": v["sg"], "name": "gold", "generation": 0, "target_sg": v["tgt"]})])

# ═══ replication ═════════════════════════════════════════════════════════════


def add_rdf(s, v, *, mode="Asynchronous", state="Consistent", owed=0.0):
    add_sg(s, v["sg"], v["vid"])
    s["remote"]["volumes"].append({"id": v["rid"], "size_gb": 20, "write_enabled": state == "Split", "storage_group": None})
    s["srdf"].append({"name": v["rdf"], "rdfg": v["num"], "remote_array": m.REMOTE_ARRAY_ID, "mode": mode, "state": state,
                      "link": "online", "pairs": [{"local_volume": v["vid"], "remote_volume": v["rid"], "invalids_gb": owed}],
                      "storage_group": v["sg"]})


def rdf(s, v):
    return find(s["srdf"], name=v["rdf"])


def _rdf_variants(base):
    return V(*[(f"RDFG-{base + i}", base + i, f"SG_r{base + i}", f"5{base + i:03d}", f"5R{base + i:02d}") for i in range(4)], keys="rdf num sg vid rid")


GOOD = ("Consistent", "Synchronized")

fam("replication", "suspended", _rdf_variants(20),
    title="SRDF group {rdf} was left suspended",
    ticket="{rdf} protects {sg} and was suspended for maintenance that ended yesterday. Changes are piling up.",
    goal="{rdf} is consistent again with nothing owed.",
    fix="SRDF -> {rdf} -> Resume, then let the synchronization finish.",
    look="Read the state of {rdf}.", approach="Resume and give it time to drain the invalid tracks.",
    learn="A resumed pair is not protected until the invalid tracks are sent",
    setup=lambda s, v: add_rdf(s, v, state="Suspended", owed=40.0),
    checks=[("sync", "{rdf} is consistent", "Resume {rdf} and wait", lambda s, v: rdf(s, v)["state"] in GOOD, "{rdf} is not consistent"),
            ("owed", "No data is owed to the remote array", "Let the sync finish", lambda s, v: rdf(s, v)["pairs"][0]["invalids_gb"] == 0, "data is still owed to R2")],
    steps=lambda v: [("srdf_resume", {"name": v["rdf"]}), ("advance_time", {"hours": 2})])

fam("replication", "mode", _rdf_variants(30),
    title="{rdf} must replicate synchronously",
    ticket="{sg} moved to the zero-data-loss tier but {rdf} is still Asynchronous.",
    goal="{rdf} runs in Synchronous mode and is synchronized.",
    fix="SRDF -> {rdf} -> Set mode Synchronous.",
    look="Check the mode of {rdf}.", approach="Change the mode on the live pair.",
    learn="Synchronous mode trades latency for zero data loss",
    setup=lambda s, v: add_rdf(s, v),
    checks=[("mode", "{rdf} is Synchronous and Synchronized", "Set the mode", lambda s, v: rdf(s, v)["mode"] == "Synchronous" and rdf(s, v)["state"] == "Synchronized", "{rdf} is not synchronous")],
    steps=lambda v: [("srdf_set_mode", {"name": v["rdf"], "mode": "Synchronous"})])

fam("replication", "split", _rdf_variants(40),
    title="{rdf} was split for a report run and never re-established",
    ticket="{rdf} has been split for a week: the remote copy of {sg} is writable and stale.",
    goal="{rdf} is re-established and consistent, with R2 write protected.",
    fix="SRDF -> {rdf} -> Establish, then wait for the synchronization.",
    look="Read the state of {rdf}.", approach="Establish overwrites R2 from R1; that is what is wanted after a report run.",
    learn="A split pair needs establish, not resume",
    setup=lambda s, v: add_rdf(s, v, state="Split", owed=25.0),
    checks=[("sync", "{rdf} is consistent", "Establish and wait", lambda s, v: rdf(s, v)["state"] in GOOD, "{rdf} is not consistent"),
            ("r2", "The remote volume is write protected again", "Establish the pair", lambda s, v: not find(s["remote"]["volumes"], id=v["rid"])["write_enabled"], "R2 is still writable")],
    steps=lambda v: [("srdf_establish", {"name": v["rdf"]}), ("advance_time", {"hours": 2})])

# ═══ iscsi (PowerStore) ══════════════════════════════════════════════════════

IQN = "iqn.1994-05.com.redhat:"


def add_ps(s, v, *, host=True, initiator=True, mapped=False):
    if host:
        s["ps"]["hosts"].append({"name": v["host"], "os": "Linux", "initiators": [IQN + v["host"]] if initiator else []})
    s["ps"]["volumes"].append({"name": v["volume"], "size_gb": 100.0, "used_gb": 10.0, "mapped": [v["host"]] if mapped else [], "policy": None, "group": None})


def ps_host(s, v):
    return find(s["ps"]["hosts"], name=v["host"])


def ps_vol(s, v):
    return find(s["ps"]["volumes"], name=v["volume"])


fam("iscsi", "initiator", V(("lnx-a1", "vol_iscsi_a"), ("lnx-a2", "vol_iscsi_b"), ("lnx-a3", "vol_iscsi_c"), ("lnx-a4", "vol_iscsi_d"), keys="host volume"),
    title="{host} has no iSCSI initiator registered",
    ticket="{volume} is mapped to {host} on PowerStore but the server finds nothing: its host object has no IQN.",
    goal="{host} has initiator " + IQN + "{host} registered.",
    fix="PowerStore -> Hosts -> {host} -> Add initiator " + IQN + "{host}.",
    look="Open the host object of {host}.", approach="Register the server's IQN on the existing host.",
    learn="iSCSI access is granted to the IQN, not to the server name",
    setup=lambda s, v: add_ps(s, v, initiator=False, mapped=True),
    checks=[("iqn", "{host} has its IQN registered", "Add the initiator", lambda s, v: IQN + v["host"] in ps_host(s, v)["initiators"], "the IQN of {host} is not registered")],
    keep=[(lambda s, v: v["host"] in ps_vol(s, v)["mapped"], "{volume} must stay mapped to {host}")],
    steps=lambda v: [("ps_add_initiator", {"host": v["host"], "initiator": IQN + v["host"]})])

fam("iscsi", "newhost", V(("lnx-b1", "vol_iscsi_e"), ("lnx-b2", "vol_iscsi_f"), ("lnx-b3", "vol_iscsi_g"), ("lnx-b4", "vol_iscsi_h"), keys="host volume"),
    title="Attach {volume} to the new iSCSI host {host}",
    ticket="{host} (IQN " + IQN + "{host}) has an empty host object on PowerStore. It needs the volume {volume}.",
    goal="{host} has its IQN registered and {volume} is mapped to it.",
    fix="PowerStore -> Hosts -> {host} -> Add initiator; Volumes -> {volume} -> Map to {host}.",
    look="Check the host object {host} and the mappings of {volume}.", approach="Register the IQN, then map the volume.",
    learn="Access needs both the initiator and the mapping",
    setup=lambda s, v: add_ps(s, v, initiator=False),
    checks=[("host", "{host} has its IQN registered", "Add the initiator", lambda s, v: IQN + v["host"] in ps_host(s, v)["initiators"], "the IQN of {host} is not registered"),
            ("map", "{volume} is mapped to {host}", "Map the volume", lambda s, v: ps_vol(s, v)["mapped"] == [v["host"]], "{volume} is not mapped to {host} alone")],
    steps=lambda v: [("ps_add_initiator", {"host": v["host"], "initiator": IQN + v["host"]}), ("ps_map_volume", {"volume": v["volume"], "host": v["host"]})])

fam("iscsi", "wrongmap", V(("lnx-c1", "vol_iscsi_i", "lnx-c1-old"), ("lnx-c2", "vol_iscsi_j", "lnx-c2-old"), ("lnx-c3", "vol_iscsi_k", "lnx-c3-old"), ("lnx-c4", "vol_iscsi_l", "lnx-c4-old"), keys="host volume old"),
    title="{volume} is still mapped to the old server {old}",
    ticket="{host} replaced {old}, but {volume} is still mapped to the old iSCSI host.",
    goal="{volume} is mapped to {host} only.",
    fix="PowerStore -> {volume}: unmap {old}, map {host}.",
    look="Read the mappings of {volume}.", approach="Unmap the retired host, then map the replacement.",
    learn="Migrating a host means moving its mappings",
    setup=lambda s, v: (add_ps(s, v), s["ps"]["hosts"].append({"name": v["old"], "os": "Linux", "initiators": [IQN + v["old"]]}), ps_vol(s, v).update(mapped=[v["old"]])),
    checks=[("map", "{volume} is mapped to {host} only", "Remap {volume}", lambda s, v: ps_vol(s, v)["mapped"] == [v["host"]], "{volume} is not mapped to {host} alone")],
    steps=lambda v: [("ps_unmap_volume", {"volume": v["volume"], "host": v["old"]}), ("ps_map_volume", {"volume": v["volume"], "host": v["host"]})])

# ═══ thin provisioning ═══════════════════════════════════════════════════════

fam("thin-provisioning", "compression", V(("SG_thin_a", "4A01"), ("SG_thin_b", "4A02"), ("SG_thin_c", "4A03"), ("SG_thin_d", "4A04"), keys="sg vid"),
    title="Compression is off on the thin group {sg}",
    ticket="{sg} allocates far more than its peers. Data reduction was never enabled on it.",
    goal="Compression is enabled on {sg}.",
    fix="Storage group {sg} -> Modify -> Compression on.",
    look="Read the compression setting of {sg}.", approach="Enable compression; allocated capacity drops, host size does not change.",
    learn="Data reduction lowers allocation of thin volumes",
    setup=lambda s, v: add_sg(s, v["sg"], v["vid"], size=50, alloc=10),
    checks=[("comp", "{sg} has compression on", "Enable compression", lambda s, v: sg(s, v["sg"])["compression"], "compression is off on {sg}")],
    keep=[(lambda s, v: vol(s, v["vid"])["size_gb"] == 50, "the size of {vid} must not change")],
    steps=lambda v: [("modify_storage_group", {"name": v["sg"], "compression": True})])

fam("thin-provisioning", "reclaim", V(("SG_tp_e", "4B01"), ("SG_tp_f", "4B02"), ("SG_tp_g", "4B03"), ("SG_tp_h", "4B04"), keys="sg vid"),
    title="An unused thin volume {vid} still subscribes SRP_1",
    ticket="Volume {vid} of {sg} was handed back by its owner. It keeps subscribing and allocating pool capacity.",
    goal="Volume {vid} no longer exists.",
    fix="Remove {vid} from {sg}, then delete the volume.",
    look="Check which group holds {vid}.", approach="A volume must leave its storage group before it can be deleted.",
    learn="Deleting returns both subscription and allocation",
    setup=lambda s, v: add_sg(s, v["sg"], v["vid"], size=500, alloc=8),
    checks=[("gone", "Volume {vid} is deleted", "Delete {vid}", lambda s, v: not vol(s, v["vid"]), "{vid} still exists")],
    keep=[(lambda s, v: bool(sg(s, v["sg"])), "{sg} itself must be kept")],
    steps=lambda v: [("remove_volumes_from_sg", {"storage_group": v["sg"], "volume_ids": [v["vid"]]}), ("delete_volume", {"volume_id": v["vid"]})])

fam("thin-provisioning", "overflow", V(("SG_tp_i", "4C01", 40), ("SG_tp_j", "4C02", 60), ("SG_tp_k", "4C03", 50), ("SG_tp_l", "4C04", 70), keys="sg vid gb"),
    title="Writes to {sg} fail: the thin volume is fully allocated",
    ticket="The next {gb} GB load into {sg} fails. Volume {vid} is 20 GB with 19 GB already written; the host filesystem can grow.",
    goal="Volume {vid} has room for the load and the {gb} GB write succeeds.",
    fix="Expand {vid} to at least 100 GB, then run the write of {gb} GB on {sg}.",
    look="Compare size and allocated capacity of {vid}.", approach="Thin size is the ceiling the host can write to; expand it, then write.",
    learn="A thin volume cannot be written beyond its advertised size",
    setup=lambda s, v: add_sg(s, v["sg"], v["vid"], size=20, alloc=19),
    checks=[("write", "The {gb} GB write to {sg} succeeded", "Expand and write", lambda s, v: any(w["storage_group"] == v["sg"] and w["gb"] >= v["gb"] and w["ok"] for w in s.get("write_tests", [])),
             "no successful {gb} GB write to {sg}")],
    steps=lambda v: [("expand_volume", {"volume_id": v["vid"], "size_gb": 100}), ("simulate_write", {"storage_group": v["sg"], "gb": v["gb"]})])

# ═══ capacity (Data Domain / PowerStore) ═════════════════════════════════════


def mtree(s, v):
    return find(s["dd"]["mtrees"], name="/data/col1/" + v["mt"])


def add_mtree(s, v, logical=800.0, quota=None):
    s["dd"]["mtrees"].append({"name": "/data/col1/" + v["mt"], "quota_gb": quota, "logical_gb": logical, "physical_gb": logical / 10, "lock": None})


fam("capacity", "quota", V(("hr-backup", 2000), ("web-backup", 3000), ("db-backup", 5000), ("mail-backup", 4000), keys="mt quota"),
    title="MTree {mt} can grow without limit on the Data Domain",
    ticket="/data/col1/{mt} has no quota, and one team can fill the appliance. Its budget is {quota} GB.",
    goal="/data/col1/{mt} has a {quota} GB quota.",
    fix="Data Domain -> MTrees -> /data/col1/{mt} -> quota {quota} GB.",
    look="Check quota and logical size of the MTree.", approach="Set the quota to the budget.",
    learn="MTree quotas protect the shared filesystem",
    setup=lambda s, v: add_mtree(s, v),
    checks=[("quota", "/data/col1/{mt} is limited to {quota} GB", "Set the quota", lambda s, v: mtree(s, v)["quota_gb"] == v["quota"], "the quota is not {quota} GB")],
    steps=lambda v: [("dd_set_quota", {"mtree": "/data/col1/" + v["mt"], "quota_gb": v["quota"]})])

fam("capacity", "quotafull", V(("qa-dumps", 900, 2000), ("dev-dumps", 850, 1800), ("lab-dumps", 950, 2500), ("bi-dumps", 700, 1500), keys="mt used new"),
    title="Backups to {mt} fail with 'quota exceeded'",
    ticket="/data/col1/{mt} holds {used} GB and its quota is exactly that. Tonight's 300 GB backup fails; the appliance has space.",
    goal="The quota is {new} GB and a 300 GB backup is written.",
    fix="Raise the quota of /data/col1/{mt} to {new} GB, then run the 300 GB write.",
    look="Compare logical size and quota of the MTree.", approach="Raise the quota to the approved value, then prove the write.",
    learn="A full quota fails writes even on an empty appliance",
    setup=lambda s, v: add_mtree(s, v, logical=v["used"], quota=v["used"]),
    checks=[("quota", "The quota of {mt} is {new} GB", "Raise the quota", lambda s, v: mtree(s, v)["quota_gb"] == v["new"], "the quota is not {new} GB"),
            ("write", "The 300 GB backup to {mt} succeeded", "Write 300 GB", lambda s, v: any(w["mtree"].endswith(v["mt"]) and w["gb"] >= 300 for w in s["dd"].get("write_log", [])), "no 300 GB write has succeeded")],
    steps=lambda v: [("dd_set_quota", {"mtree": "/data/col1/" + v["mt"], "quota_gb": v["new"]}), ("dd_write", {"mtree": "/data/col1/" + v["mt"], "gb": 300})])

fam("capacity", "psfull", V(("vol_cap_a", 100, 250), ("vol_cap_b", 200, 400), ("vol_cap_c", 150, 300), ("vol_cap_d", 120, 360), keys="volume size new"),
    title="PowerStore volume {volume} is nearly out of capacity",
    ticket="{volume} is {size} GB and 96% used. It must be {new} GB.",
    goal="{volume} is {new} GB.",
    fix="PowerStore -> {volume} -> Resize to {new} GB.",
    look="Check used and size of {volume}.", approach="Expand the volume online.",
    learn="PowerStore volumes only grow",
    setup=lambda s, v: s["ps"]["volumes"].append({"name": v["volume"], "size_gb": float(v["size"]), "used_gb": v["size"] * 0.96, "mapped": [], "policy": None, "group": None}),
    checks=[("size", "{volume} is {new} GB", "Resize", lambda s, v: find(s["ps"]["volumes"], name=v["volume"])["size_gb"] == v["new"], "{volume} is not {new} GB")],
    steps=lambda v: [("ps_resize_volume", {"volume": v["volume"], "size_gb": v["new"]})])

# ═══ alerts ══════════════════════════════════════════════════════════════════

fam("alerts", "port", V(("27D",), ("28D",), ("29D",), ("30D",), keys="dir"),
    title="Alert: front-end port FA-{dir}:6 is offline",
    ticket="The array raises 'Front-end port FA-{dir}:6 is offline'. The SFP was replaced and the port can be enabled.",
    goal="Port FA-{dir}:6 is online and the alert clears.",
    fix="System -> Ports -> FA-{dir}:6 -> Set online.",
    look="Read the alert list, then the port status.", approach="Bring the port online after the hardware work.",
    learn="A replaced SFP does not enable a port that was taken offline",
    setup=lambda s, v: add_ports(s, f"FA-{v['dir']}:6", status="offline"),
    checks=[("online", "FA-{dir}:6 is online", "Set the port online", lambda s, v: m.port_online(s, f"FA-{v['dir']}:6"), "FA-{dir}:6 is offline")],
    steps=lambda v: [("set_port_status", {"port": f"FA-{v['dir']}:6", "status": "online"})])

fam("alerts", "srdfpartition", _rdf_variants(60),
    title="Alert: the SRDF link of {rdf} is offline",
    ticket="{rdf} raises 'SRDF link offline' and is Partitioned. The WAN circuit is repaired.",
    goal="The link of {rdf} is online and the group is consistent again.",
    fix="Set the RDF link of {rdf} online, Resume the group, and let it synchronize.",
    look="Read link and state of {rdf}.", approach="Restoring the link leaves the group suspended: resume it.",
    learn="Link recovery does not resume replication by itself",
    setup=lambda s, v: (add_rdf(s, v, state="Partitioned", owed=30.0), rdf(s, v).update(link="offline")),
    checks=[("link", "The link of {rdf} is online", "Restore the link", lambda s, v: rdf(s, v)["link"] == "online", "the link is offline"),
            ("sync", "{rdf} is consistent with nothing owed", "Resume and wait", lambda s, v: rdf(s, v)["state"] in GOOD and rdf(s, v)["pairs"][0]["invalids_gb"] == 0, "{rdf} is not consistent")],
    steps=lambda v: [("srdf_link", {"name": v["rdf"], "status": "online"}), ("srdf_resume", {"name": v["rdf"]}), ("advance_time", {"hours": 2})])

fam("alerts", "nopaths", V(("mon51", "31D", "g1", "3A01"), ("mon52", "32D", "g2", "3A02"), ("mon53", "33D", "g3", "3A03"), ("mon54", "34D", "g4", "3A04"), keys="host dir tag vid"),
    title="Alert: {host} is in a masking view but sees no LUNs",
    ticket="The array warns that {host} is masked and sees nothing: both of its front-end ports are offline.",
    goal="FA-{dir}:6 and FA-{dir}:7 are online and {host} sees {vid}.",
    fix="Set FA-{dir}:6 and FA-{dir}:7 online, then rescan {host}.",
    look="Read the alert, then follow {host} to its port group.", approach="Work down the chain: masking view, port group, port state.",
    learn="An alert names the symptom; the cause is further down the chain",
    setup=lambda s, v: (fabric(s, v), [find(s["ports"], id=port(v, x)).update(status="offline") for x in "AB"]),
    checks=[("ports", "Both ports of PG_{host} are online", "Enable the ports", lambda s, v: all(m.port_online(s, port(v, x)) for x in "AB"), "a port of PG_{host} is offline"),
            ("sees", "{host} has discovered {vid}", "Rescan {host}", lambda s, v: sees(s, v["host"], v["vid"]) and v["vid"] in s["host_scans"].get(v["host"], []), "{host} has not discovered {vid}")],
    steps=lambda v: [("set_port_status", {"port": port(v, "A"), "status": "online"}), ("set_port_status", {"port": port(v, "B"), "status": "online"}),
                     ("rescan_host", {"host": v["host"]})])

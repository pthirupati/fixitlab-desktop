"""ONTAP fault families for the combined-ticket labs, one group per slug topic (see ``infra_fault_kit``).

Each family works on its own objects (its own volumes, LUNs, SVMs, shares), so two of them can be open in one lab.
"""
from __future__ import annotations

from .infra_fault_kit import family
from .netapp_objects import evaluate_export, lun_initiators, volume_policy, world_open

# ── state helpers ───────────────────────────────────────────────────────────


def _row(state, table, **match) -> dict:
    return next((r for r in state.get(table, []) if all(r.get(k) == v for k, v in match.items())), {})


def vol(s, name):
    return _row(s, "volumes", name=name)


def svm(s, name):
    return _row(s, "svms", name=name)


def lun(s, path):
    return _row(s, "luns", path=path)


def ig(s, name):
    return _row(s, "igroups", name=name)


def aggr(s, name):
    return _row(s, "aggregates", name=name)


def add_aggr(s, name, size=2000, used=0, node="node-01"):
    if not aggr(s, name):
        s["aggregates"].append({"name": name, "size_gb": size, "used_gb": used, "state": "online", "svm": "svm-prod",
                                "raid": "raid_dp", "node": node})
    return aggr(s, name)


def add_vol(s, name, *, svm_name="svm-prod", size=100, used=40, aggregate="aggr_tenant", **extra):
    a = add_aggr(s, aggregate)
    a["used_gb"] += size if extra.get("guarantee", "volume") == "volume" else used
    s["volumes"].append({"name": name, "svm": svm_name, "aggregate": aggregate, "size_gb": size, "used_gb": used,
                         "state": "online", "type": "rw", "policy": "default", **extra})
    return vol(s, name)


def add_svm(s, name, protocols, state="running", lif="up", ip="10.0.30.10"):
    s["svms"].append({"name": name, "state": state, "protocols": list(protocols)})
    s["network_interfaces"].append({"name": f"{name}-data", "svm": name, "address": ip, "home_port": "e0a", "status": lif})


def add_policy(s, svm_name, name, rules):
    s["export_policies"].append({"svm": svm_name, "name": name, "rules": [
        {"index": i, "clientmatch": list(c), "ro": ro, "rw": rw, "superuser": "none", "protocol": "nfs"}
        for i, (c, rw, ro) in enumerate(rules, 1)]})


def add_lun(s, volume, path, size=40, igroups=(), os_type="linux"):
    s["luns"].append({"path": path, "size_gb": size, "svm": "svm-prod", "volume": volume, "mapped": bool(igroups),
                      "igroups": list(igroups), "os_type": os_type})


def add_ig(s, name, initiators, os_type="linux"):
    s["igroups"].append({"svm": "svm-prod", "name": name, "protocol": "iscsi", "os_type": os_type, "initiators": list(initiators)})


def seen_by(s, path) -> set:
    return lun_initiators(s, lun(s, path))


def allows(s, volume, ip, want="rw"):
    return evaluate_export(s, volume, ip, want)[0]


def scoped(s, volume):
    pol = volume_policy(s, volume) or {"rules": []}
    return not any(world_open(r["clientmatch"]) for r in pol["rules"])


def fam(topic, name, variants, **kw):
    family("netapp", topic, name, variants, **kw)


IQN = "iqn.1998-01.com.example:"


def V(*rows, keys):
    return [dict(zip(keys.split(), r)) for r in rows]


# ═══ svm ═════════════════════════════════════════════════════════════════════

_TENANTS = V(("svm-finance", "vol_fin_reports", "10.0.31.10"), ("svm-hr", "vol_hr_records", "10.0.32.10"),
             ("svm-eng", "vol_eng_builds", "10.0.33.10"), ("svm-legal", "vol_legal_docs", "10.0.34.10"), keys="svm vol ip")

fam("svm", "stopped", _TENANTS,
    title="Storage VM {svm} is stopped and {vol} is unreachable",
    ticket="Users of {vol} report every share and mount gone since the weekend maintenance. The volume and aggregate are online.",
    goal="{svm} serves its data again.",
    fix="Storage VMs -> {svm} -> Start. CLI: vserver start -vserver {svm}.",
    look="Open Storage VMs and compare the state of {svm} with the others.",
    approach="A stopped SVM serves no protocol although its volumes are online. Start {svm}.",
    learn="The SVM state gates every protocol on its volumes",
    setup=lambda s, v: (add_svm(s, v["svm"], ["nfs"], state="stopped", ip=v["ip"]), add_vol(s, v["vol"], svm_name=v["svm"])),
    checks=[("run", "Storage VM {svm} is running", "Start {svm}", lambda s, v: svm(s, v["svm"])["state"] == "running", "{svm} is not running")],
    keep=[(lambda s, v: vol(s, v["vol"])["state"] == "online", "{vol} must stay online and intact")],
    steps=lambda v: [("start_svm", {"name": v["svm"]})])

fam("svm", "protocol", V(("svm-media", "vol_media", "nfs", "cifs", "10.0.35.10"), ("svm-lab", "vol_lab", "iscsi", "nfs", "10.0.36.10"),
                         ("svm-web", "vol_webroot", "cifs", "nfs", "10.0.37.10"), ("svm-ci", "vol_artifacts", "nfs", "iscsi", "10.0.38.10"),
                         keys="svm vol proto had ip"),
    title="{svm} refuses {proto} clients",
    ticket="A new application cannot use {proto} against {svm}. The SVM is running and {vol} is online; only {had} clients work today.",
    goal="{svm} allows {proto} and keeps serving {had}.",
    fix="Storage VMs -> {svm} -> Protocols -> enable {proto}. CLI: vserver {proto} create -vserver {svm}.",
    look="Read the allowed protocols of {svm} under Storage VMs.",
    approach="The protocol has to be allowed on the SVM before any export, share or LUN matters. Add {proto} without removing {had}.",
    learn="Protocols are enabled per storage VM",
    setup=lambda s, v: (add_svm(s, v["svm"], [v["had"]], ip=v["ip"]), add_vol(s, v["vol"], svm_name=v["svm"])),
    checks=[("proto", "{svm} allows {proto}", "Enable {proto} on {svm}", lambda s, v: v["proto"] in svm(s, v["svm"])["protocols"], "{proto} is not allowed on {svm}")],
    keep=[(lambda s, v: v["had"] in svm(s, v["svm"])["protocols"], "{svm} must still allow {had}")],
    steps=lambda v: [("enable_protocol", {"svm": v["svm"], "protocol": v["proto"]})])

fam("svm", "lif", V(("svm-sales", "vol_sales", "10.0.41.10"), ("svm-ops", "vol_ops", "10.0.42.10"),
                    ("svm-qa", "vol_qa", "10.0.43.10"), ("svm-bi", "vol_bi", "10.0.44.10"), keys="svm vol ip"),
    title="The data LIF of {svm} is administratively down",
    ticket="Clients of {svm} time out connecting to {ip}. The SVM is running and {vol} is online.",
    goal="{svm}-data is administratively up so clients reach {ip}.",
    fix="Network -> Interfaces -> {svm}-data -> Enable. CLI: network interface modify -vserver {svm} -lif {svm}-data -status-admin up.",
    look="Check Network interfaces for {svm}.",
    approach="An SVM is only reachable through its data LIFs. Bring {svm}-data up.",
    learn="A LIF's administrative status decides whether its address answers",
    setup=lambda s, v: (add_svm(s, v["svm"], ["nfs"], lif="down", ip=v["ip"]), add_vol(s, v["vol"], svm_name=v["svm"])),
    checks=[("lif", "{svm}-data is administratively up", "Enable {svm}-data",
             lambda s, v: _row(s, "network_interfaces", name=v["svm"] + "-data")["status"] == "up", "{svm}-data is down")],
    steps=lambda v: [("set_lif_status", {"name": v["svm"] + "-data", "status": "up"})])

fam("svm", "cifsserver", V(("svm-design", "vol_design", "DESIGNFS", "projects", "10.0.45.10"), ("svm-mkt", "vol_mkt", "MKTFS", "campaigns", "10.0.46.10"),
                           ("svm-arch", "vol_arch", "ARCHFS", "drawings", "10.0.47.10"), ("svm-rnd", "vol_rnd", "RNDFS", "research", "10.0.48.10"),
                           keys="svm vol server share ip"),
    title="{svm} has no CIFS server, so the {share} share cannot be published",
    ticket="Windows users need \\\\{server}\\{share} on {svm}. The SVM was built for NFS only and has no CIFS server.",
    goal="{svm} has a CIFS server and publishes the share {share} on {vol}.",
    fix="Storage VMs -> {svm} -> add CIFS server {server}, then SMB shares -> Add {share} on {vol}. CLI: cifs server create; cifs share create.",
    look="Open SMB shares and the CIFS server list for {svm}.",
    approach="A share needs a CIFS server on the SVM first; then create {share} on {vol}.",
    learn="CIFS server, protocol and share are three separate objects",
    setup=lambda s, v: (add_svm(s, v["svm"], ["nfs"], ip=v["ip"]), add_vol(s, v["vol"], svm_name=v["svm"])),
    checks=[("server", "{svm} has a CIFS server", "Create a CIFS server on {svm}", lambda s, v: bool(_row(s, "cifs_servers", svm=v["svm"])), "{svm} has no CIFS server"),
            ("share", "The share {share} publishes {vol}", "Create share {share} on {vol}",
             lambda s, v: _row(s, "cifs_shares", svm=v["svm"], name=v["share"]).get("volume") == v["vol"], "share {share} does not publish {vol}")],
    steps=lambda v: [("create_cifs_server", {"svm": v["svm"], "name": v["server"]}),
                     ("create_cifs_share", {"svm": v["svm"], "name": v["share"], "volume": v["vol"]})])

# ═══ volumes ═════════════════════════════════════════════════════════════════

_VOLS = V(("vol_crm_data", 160), ("vol_erp_logs", 180), ("vol_mail_store", 220), ("vol_ci_cache", 140), keys="vol grow")

fam("volumes", "offline", _VOLS,
    title="Volume {vol} is offline",
    ticket="The application using {vol} stopped with I/O errors after a storage change window. The aggregate is healthy.",
    goal="{vol} is online with its data intact.",
    fix="Volumes -> {vol} -> Bring online. CLI: volume online -volume {vol}.",
    look="Filter Volumes by state.", approach="An offline volume serves nothing; bring {vol} back, do not recreate it.",
    learn="Taking a volume offline removes it from every protocol without deleting data",
    setup=lambda s, v: add_vol(s, v["vol"], state="offline"),
    checks=[("online", "{vol} is online", "Bring {vol} online", lambda s, v: vol(s, v["vol"])["state"] == "online", "{vol} is offline")],
    keep=[(lambda s, v: vol(s, v["vol"])["used_gb"] == 40, "the data on {vol} must be untouched")],
    steps=lambda v: [("online_volume", {"name": v["vol"]})])

fam("volumes", "full", _VOLS,
    title="{vol} is 96% full",
    ticket="{vol} holds 96 of 100 GB and the nightly load adds 30 GB. Its aggregate has plenty of free space; no data may be removed.",
    goal="{vol} is at least {grow} GB.",
    fix="Volumes -> {vol} -> Resize to {grow} GB. CLI: volume size -volume {vol} -new-size {grow}GB.",
    look="Check used and size of {vol}.", approach="Grow the volume from free aggregate space; {grow} GB covers the load.",
    learn="Capacity planning for a volume includes tonight's growth",
    setup=lambda s, v: add_vol(s, v["vol"], used=96),
    checks=[("grow", "{vol} is at least {grow} GB", "Resize {vol} to {grow} GB", lambda s, v: vol(s, v["vol"])["size_gb"] >= v["grow"], "{vol} is still too small")],
    keep=[(lambda s, v: vol(s, v["vol"])["used_gb"] == 96, "no data may be removed from {vol}")],
    steps=lambda v: [("resize_volume", {"name": v["vol"], "size_gb": v["grow"]})])

fam("volumes", "thick", V(("vol_vdi_scratch", 400), ("vol_test_images", 600), ("vol_render_tmp", 500), ("vol_sim_out", 450), keys="vol size"),
    title="{vol} reserves {size} GB it does not use",
    ticket="{vol} is thick provisioned: it reserves {size} GB of its aggregate for 20 GB of data, and other teams are refused space.",
    goal="{vol} is thin provisioned, keeping its size and data.",
    fix="Volumes -> {vol} -> Settings -> space guarantee none. CLI: volume modify -volume {vol} -space-guarantee none.",
    look="Compare the space guarantee and used size of {vol}.", approach="Set the guarantee to none; do not shrink or delete.",
    learn="A volume guarantee reserves space whether or not data exists",
    setup=lambda s, v: add_vol(s, v["vol"], size=v["size"], used=20, guarantee="volume"),
    checks=[("thin", "{vol} is thin provisioned", "Set {vol} to guarantee none", lambda s, v: vol(s, v["vol"])["guarantee"] == "none", "{vol} is still thick")],
    keep=[(lambda s, v: vol(s, v["vol"])["size_gb"] == v["size"] and vol(s, v["vol"])["used_gb"] == 20, "{vol} must keep its size and data")],
    steps=lambda v: [("modify_volume", {"name": v["vol"], "guarantee": "none"})])

fam("volumes", "autosize", V(("vol_queue", 300), ("vol_ingest", 250), ("vol_dumps", 350), ("vol_spool", 200), keys="vol max"),
    title="{vol} cannot grow by itself",
    ticket="{vol} fills up in bursts and someone resizes it by hand at night. It must grow on its own, up to {max} GB at most.",
    goal="Autosize (grow) is on for {vol} with a maximum of {max} GB.",
    fix="Volumes -> {vol} -> Autosize: mode grow, maximum {max} GB. CLI: volume autosize -volume {vol} -mode grow -maximum-size {max}GB.",
    look="Read the autosize settings of {vol}.", approach="Turn autosize to grow and cap it at {max} GB.",
    learn="Autosize needs both a mode and a sensible ceiling",
    setup=lambda s, v: add_vol(s, v["vol"], used=85),
    checks=[("auto", "Autosize grow is on for {vol}, capped at {max} GB", "Set autosize on {vol}",
             lambda s, v: vol(s, v["vol"])["autosize"]["mode"] == "grow" and float(vol(s, v["vol"])["autosize"]["max_gb"]) == v["max"],
             "autosize of {vol} is not grow with a {max} GB maximum")],
    steps=lambda v: [("modify_volume", {"name": v["vol"], "autosize_mode": "grow", "autosize_max_gb": v["max"]})])

# ═══ luns ════════════════════════════════════════════════════════════════════

_LUNS = V(("vol_sql_a", "sqla", "sql01"), ("vol_ora_a", "oraa", "ora01"), ("vol_kvm_a", "kvma", "kvm01"), ("vol_sap_a", "sapa", "sap01"), keys="vol name host")

fam("luns", "create", _LUNS,
    title="No LUN has been provisioned for {host}",
    ticket="{host} (initiator " + IQN + "{host}) needs a 50 GB LUN in {vol} for tonight's migration. Nothing exists yet.",
    goal="A 50 GB LUN /vol/{vol}/{name} is mapped to {host} only.",
    fix="LUNs -> Add /vol/{vol}/{name} 50 GB, then Map it to initiator " + IQN + "{host}.",
    look="Check LUNs and initiator groups; neither has anything for {host}.",
    approach="Create the LUN in {vol}, make an initiator group with the host's IQN and map them.",
    learn="A LUN is reachable only through an initiator group and a LUN map",
    setup=lambda s, v: add_vol(s, v["vol"], size=200, used=10),
    checks=[("lun", "/vol/{vol}/{name} exists with 50 GB", "Create the LUN", lambda s, v: lun(s, "/vol/{vol}/{name}".format(**v)).get("size_gb") == 50, "the 50 GB LUN does not exist"),
            ("map", "Only {host} can see the LUN", "Map the LUN to {host}'s IQN only",
             lambda s, v: seen_by(s, "/vol/{vol}/{name}".format(**v)) == {IQN + v["host"]}, "the LUN is not presented to {host} alone")],
    steps=lambda v: [("create_lun", {"volume": v["vol"], "path": "/vol/{vol}/{name}".format(**v), "size_gb": 50}),
                     ("mount_lun", {"path": "/vol/{vol}/{name}".format(**v), "initiator": IQN + v["host"]})])

_BOOT = V(("vol_boot_b", "esx11", "boot11"), ("vol_boot_c", "esx12", "boot12"), ("vol_boot_d", "esx13", "boot13"), ("vol_boot_e", "esx14", "boot14"), keys="vol host name")


def _path(v):
    return "/vol/{vol}/{name}".format(**v)


fam("luns", "wronggroup", _BOOT,
    title="The boot LUN of {host} is mapped to the wrong initiator group",
    ticket="{host} cannot find its boot LUN {name} in {vol}. Someone mapped it to the decommissioned group ig_old_{host}.",
    goal="LUN {name} is mapped to ig_{host} and no longer to ig_old_{host}.",
    fix="LUNs -> /vol/{vol}/{name}: unmap ig_old_{host}, map ig_{host}. CLI: lun mapping delete; lun mapping create -igroup ig_{host}.",
    look="Compare the LUN's map with the initiator groups of {host}.", approach="Remove the stale map and map the group that holds {host}'s current IQN.",
    learn="Stale LUN maps expose data to the wrong group",
    setup=lambda s, v: (add_vol(s, v["vol"]), add_ig(s, "ig_old_" + v["host"], [IQN + v["host"] + "-retired"]),
                        add_ig(s, "ig_" + v["host"], [IQN + v["host"]]), add_lun(s, v["vol"], _path(v), igroups=["ig_old_" + v["host"]])),
    checks=[("map", "{name} is mapped to ig_{host}", "Map ig_{host}", lambda s, v: "ig_" + v["host"] in lun(s, _path(v))["igroups"], "ig_{host} is not mapped"),
            ("old", "ig_old_{host} no longer sees {name}", "Unmap ig_old_{host}", lambda s, v: "ig_old_" + v["host"] not in lun(s, _path(v))["igroups"], "ig_old_{host} still sees the LUN")],
    steps=lambda v: [("unmap_lun", {"path": _path(v), "igroup": "ig_old_" + v["host"]}), ("map_lun", {"path": _path(v), "igroup": "ig_" + v["host"]})])

fam("luns", "offline", V(("vol_data_f", "lun_f", "db21"), ("vol_data_g", "lun_g", "db22"), ("vol_data_h", "lun_h", "db23"), ("vol_data_i", "lun_i", "db24"), keys="vol name host"),
    title="The LUN of {host} vanished: its volume {vol} is offline",
    ticket="{host} lost the disk behind LUN {name}. The LUN is still mapped, but the database will not start.",
    goal="The volume holding {name} is online and the map is unchanged.",
    fix="Volumes -> {vol} -> Bring online. CLI: volume online -volume {vol}.",
    look="Follow the LUN path to its containing volume.", approach="A LUN is unavailable while its volume is offline. Online {vol}.",
    learn="A LUN depends on the state of the volume that contains it",
    setup=lambda s, v: (add_vol(s, v["vol"], state="offline"), add_ig(s, "ig_" + v["host"], [IQN + v["host"]]),
                        add_lun(s, v["vol"], _path(v), igroups=["ig_" + v["host"]])),
    checks=[("online", "{vol} behind LUN {name} is online", "Bring {vol} online", lambda s, v: vol(s, v["vol"])["state"] == "online", "{vol} is offline")],
    keep=[(lambda s, v: seen_by(s, _path(v)) == {IQN + v["host"]}, "the LUN map of {name} must stay as it was")],
    steps=lambda v: [("online_volume", {"name": v["vol"]})])

fam("luns", "space", V(("vol_tight_j", "lun_j2", "app31"), ("vol_tight_k", "lun_k2", "app32"), ("vol_tight_l", "lun_l2", "app33"), ("vol_tight_m", "lun_m2", "app34"), keys="vol name host"),
    title="The second LUN for {host} is refused: {vol} is too small",
    ticket="{host} needs a second 60 GB LUN in {vol}. The volume is 100 GB and already holds an 80 GB LUN, so ONTAP refuses it.",
    goal="{vol} is large enough and LUN {name} (60 GB) is mapped to {host}.",
    fix="Volumes -> {vol} -> Resize to 160 GB; LUNs -> Add /vol/{vol}/{name} 60 GB; Map it to " + IQN + "{host}.",
    look="Add up the LUN sizes inside {vol}.", approach="Grow the volume first, then create and map the LUN.",
    learn="LUNs are space-reserved inside their volume",
    setup=lambda s, v: (add_vol(s, v["vol"], used=80), add_ig(s, "ig_" + v["host"], [IQN + v["host"]]),
                        add_lun(s, v["vol"], "/vol/{vol}/lun1".format(**v), size=80, igroups=["ig_" + v["host"]])),
    checks=[("lun", "LUN {name} of 60 GB exists in {vol}", "Create the second LUN", lambda s, v: lun(s, _path(v)).get("size_gb") == 60, "the 60 GB LUN does not exist"),
            ("map", "{host} sees LUN {name}", "Map it to {host}", lambda s, v: seen_by(s, _path(v)) == {IQN + v["host"]}, "the new LUN is not mapped to {host} alone")],
    keep=[(lambda s, v: lun(s, "/vol/{vol}/lun1".format(**v)).get("size_gb") == 80, "the existing LUN must stay")],
    steps=lambda v: [("resize_volume", {"name": v["vol"], "size_gb": 160}), ("create_lun", {"volume": v["vol"], "path": _path(v), "size_gb": 60}),
                     ("map_lun", {"path": _path(v), "igroup": "ig_" + v["host"]})])

# ═══ nfs ═════════════════════════════════════════════════════════════════════

_NFS = V(("vol_nfs_home", "pol_home", "10.0.51.21"), ("vol_nfs_tools", "pol_tools", "10.0.52.22"),
         ("vol_nfs_data", "pol_data", "10.0.53.23"), ("vol_nfs_logs", "pol_logs", "10.0.54.24"), keys="vol pol ip")

fam("nfs", "policy", _NFS,
    title="{vol} uses the wrong export policy",
    ticket="The client {ip} is denied on {vol}. The policy {pol} written for it exists, but the volume still points at pol_quarantine_{vol}.",
    goal="{vol} is exported with {pol} and {ip} can write.",
    fix="Volumes -> {vol} -> Export policy {pol}. CLI: volume modify -volume {vol} -policy {pol}.",
    look="Read which export policy {vol} is assigned.", approach="Assign the prepared policy; do not edit the quarantine policy.",
    learn="Rules only apply to the volumes that use their policy",
    setup=lambda s, v: (add_policy(s, "svm-prod", "pol_quarantine_" + v["vol"], []), add_policy(s, "svm-prod", v["pol"], [([v["ip"]], "sys", "sys")]),
                        add_vol(s, v["vol"], policy="pol_quarantine_" + v["vol"])),
    checks=[("policy", "{vol} uses {pol}", "Assign {pol} to {vol}", lambda s, v: vol(s, v["vol"])["policy"] == v["pol"], "{vol} does not use {pol}"),
            ("rw", "{ip} may write to {vol}", "Give {ip} read-write through {pol}", lambda s, v: allows(s, v["vol"], v["ip"]), "{ip} cannot write to {vol}")],
    keep=[(lambda s, v: not _row(s, "export_policies", name="pol_quarantine_" + v["vol"]).get("rules"), "the quarantine policy must stay empty")],
    steps=lambda v: [("assign_export_policy", {"volume": v["vol"], "policy": v["pol"]})])

fam("nfs", "readonly", _NFS,
    title="Writes from {ip} fail on {vol}: the export rule is read-only",
    ticket="{ip} mounts {vol} but every write returns 'Read-only file system'.",
    goal="{ip} has read-write access through {pol} without opening it to everyone.",
    fix="Export policies -> {pol} -> rule 1 -> rwrule sys. CLI: vserver export-policy rule modify -policyname {pol} -ruleindex 1 -rwrule sys.",
    look="Read rwrule and rorule of the rule that matches {ip}.", approach="Change only the access mode of that rule.",
    learn="rorule and rwrule are decided separately",
    setup=lambda s, v: (add_policy(s, "svm-prod", v["pol"], [([v["ip"]], "never", "sys")]), add_vol(s, v["vol"], policy=v["pol"])),
    checks=[("rw", "{ip} may write to {vol}", "Make the rule read-write", lambda s, v: allows(s, v["vol"], v["ip"]), "{ip} still cannot write")],
    keep=[(lambda s, v: scoped(s, v["vol"]) and vol(s, v["vol"])["policy"] == v["pol"], "keep the policy {pol} and its rules scoped")],
    steps=lambda v: [("modify_export_rule", {"policy": v["pol"], "index": 1, "rw": "sys"})])

fam("nfs", "world", _NFS,
    title="{vol} is exported to the whole world",
    ticket="A scan found {vol} mountable from any address (0.0.0.0/0 in {pol}). Only {ip} may use it.",
    goal="{pol} admits {ip} and no open network.",
    fix="Export policies -> {pol}: change the clientmatch of rule 1 to {ip}. CLI: vserver export-policy rule modify -clientmatch {ip}.",
    look="Open the rules of {pol} and read clientmatch.", approach="Replace the open match with the one client that needs it.",
    learn="0.0.0.0/0 in an export rule publishes the volume to every host",
    setup=lambda s, v: (add_policy(s, "svm-prod", v["pol"], [(["0.0.0.0/0"], "sys", "sys")]), add_vol(s, v["vol"], policy=v["pol"])),
    checks=[("scope", "No rule of {pol} is open to every address", "Remove the open clientmatch", lambda s, v: scoped(s, v["vol"]), "{vol} is still exported to everyone"),
            ("client", "{ip} may still write", "Keep {ip} allowed", lambda s, v: scoped(s, v["vol"]) and allows(s, v["vol"], v["ip"]), "{ip} is not allowed by a scoped rule")],
    steps=lambda v: [("modify_export_rule", {"policy": v["pol"], "index": 1, "clientmatch": [v["ip"]]})])

fam("nfs", "newclient", V(("vol_nfs_ml", "pol_ml", "10.0.55.0/24", "10.0.56.31"), ("vol_nfs_geo", "pol_geo", "10.0.57.0/24", "10.0.58.32"),
                          ("vol_nfs_cad", "pol_cad", "10.0.59.0/24", "10.0.60.33"), ("vol_nfs_bio", "pol_bio", "10.0.61.0/24", "10.0.62.34"), keys="vol pol old ip"),
    title="A new compute node at {ip} cannot mount {vol}",
    ticket="The new node {ip} gets 'access denied' on {vol}. {pol} only lists the old subnet {old}.",
    goal="{ip} can write to {vol} and the old subnet keeps its access.",
    fix="Export policies -> {pol} -> Add rule, clientmatch {ip}, ro/rw sys. CLI: vserver export-policy rule create -policyname {pol} -clientmatch {ip}.",
    look="Check which client networks {pol} matches.", approach="Add a rule for the new node; leave the existing one in place.",
    learn="Each new client network needs a matching rule",
    setup=lambda s, v: (add_policy(s, "svm-prod", v["pol"], [([v["old"]], "sys", "sys")]), add_vol(s, v["vol"], policy=v["pol"])),
    checks=[("new", "{ip} may write to {vol}", "Add a rule for {ip}", lambda s, v: allows(s, v["vol"], v["ip"]), "{ip} is still denied")],
    keep=[(lambda s, v: scoped(s, v["vol"]) and allows(s, v["vol"], v["old"].replace("0/24", "7")), "the subnet {old} must keep access and no rule may be open")],
    steps=lambda v: [("add_export_rule", {"policy": v["pol"], "clientmatch": [v["ip"]]})])

# ═══ smb ═════════════════════════════════════════════════════════════════════

_SMB = V(("fin_docs", "vol_smb_fin", "LAB\\finance-users", "LAB\\alice"), ("web_assets", "vol_smb_web", "LAB\\web-admins", "LAB\\bob"),
         ("audit_docs", "vol_smb_audit", "LAB\\finance-users", "LAB\\carol"), ("ops_runbooks", "vol_smb_ops", "LAB\\web-admins", "LAB\\carol"),
         keys="share vol group user")


def acl(s, share):
    return {e["principal"]: e["permission"] for e in _row(s, "cifs_shares", name=share).get("acl", [])}


def add_share(s, v, entries):
    add_vol(s, v["vol"])
    s["cifs_shares"].append({"svm": "svm-prod", "name": v["share"], "volume": v["vol"], "path": "/" + v["vol"],
                             "acl": [{"principal": p, "permission": q} for p, q in entries]})


fam("smb", "missing", _SMB,
    title="The share {share} was never created",
    ticket="The {group} team was promised \\\\svm-prod\\{share} on {vol} today. The volume exists, the share does not.",
    goal="{share} publishes {vol} with Change for {group} and nothing for Everyone.",
    fix="SMB shares -> Add {share} on {vol}; set ACL {group} Change and remove Everyone. CLI: cifs share create; cifs share access-control.",
    look="Look for {share} in the share list.", approach="New shares default to Everyone / Full Control: replace that with the group.",
    learn="A new CIFS share is open to Everyone until its ACL is changed",
    setup=lambda s, v: add_vol(s, v["vol"]),
    checks=[("share", "{share} publishes {vol}", "Create {share}", lambda s, v: _row(s, "cifs_shares", name=v["share"]).get("volume") == v["vol"], "{share} does not exist on {vol}"),
            ("acl", "{group} has Change and Everyone has nothing", "Fix the ACL",
             lambda s, v: acl(s, v["share"]).get(v["group"]) == "Change" and "Everyone" not in acl(s, v["share"]), "the ACL of {share} is not {group}: Change only")],
    steps=lambda v: [("create_cifs_share", {"name": v["share"], "volume": v["vol"]}),
                     ("set_share_acl", {"name": v["share"], "principal": v["group"], "permission": "Change"}),
                     ("set_share_acl", {"name": v["share"], "principal": "Everyone", "remove": True})])

fam("smb", "readonly", _SMB,
    title="{user} cannot save files to {share}",
    ticket="Members of {group}, such as {user}, open \\\\svm-prod\\{share} but saving fails with access denied.",
    goal="{group} has Change on {share} and an access test for {user} succeeds.",
    fix="SMB shares -> {share} -> ACL {group} = Change, then Test access as {user}.",
    look="Read the share ACL of {share}.", approach="Raise the group from Read to Change; do not grant Full Control or Everyone.",
    learn="Share permissions cap what NTFS permissions can give",
    setup=lambda s, v: add_share(s, v, [(v["group"], "Read")]),
    checks=[("acl", "{group} has Change on {share}", "Set Change", lambda s, v: acl(s, v["share"]).get(v["group"]) == "Change", "{group} does not have Change"),
            ("test", "An access test as {user} succeeds", "Test share access as {user}",
             lambda s, v: any(t["share"] == v["share"] and t["user"] == v["user"] and t["ok"] and t["permission"] == "Change" for t in s["share_tests"]),
             "no successful Change test for {user} yet")],
    keep=[(lambda s, v: "Everyone" not in acl(s, v["share"]), "do not add Everyone to {share}")],
    steps=lambda v: [("set_share_acl", {"name": v["share"], "principal": v["group"], "permission": "Change"}),
                     ("test_share_access", {"name": v["share"], "user": v["user"], "permission": "Change"})])

fam("smb", "overgrant", V(("payroll", "vol_smb_pay", "LAB\\finance-users", "LAB\\bob"), ("releases", "vol_smb_rel", "LAB\\web-admins", "LAB\\alice"),
                          ("contracts", "vol_smb_con", "LAB\\finance-users", "LAB\\bob"), ("certs", "vol_smb_cert", "LAB\\web-admins", "LAB\\alice"), keys="share vol group user"),
    title="{user} has Full Control of {share} and should have nothing",
    ticket="An access review found {user}, who is not in {group}, listed with Full Control on \\\\svm-prod\\{share}.",
    goal="{user} is gone from the ACL of {share}; {group} keeps Change.",
    fix="SMB shares -> {share} -> ACL: remove {user}. CLI: cifs share access-control delete -share {share} -user-or-group {user}.",
    look="Read every ACL entry of {share}.", approach="Remove only the stray account.",
    learn="Direct user entries outlive role changes; grant through groups",
    setup=lambda s, v: add_share(s, v, [(v["group"], "Change"), (v["user"], "Full Control")]),
    checks=[("gone", "{user} has no entry on {share}", "Remove {user}", lambda s, v: v["user"] not in acl(s, v["share"]), "{user} is still on the ACL")],
    keep=[(lambda s, v: acl(s, v["share"]).get(v["group"]) == "Change" and "Everyone" not in acl(s, v["share"]), "{group} must keep Change and Everyone must not be added")],
    steps=lambda v: [("set_share_acl", {"name": v["share"], "principal": v["user"], "remove": True})])

# ═══ snapshots ═══════════════════════════════════════════════════════════════

_SNAP = V(("vol_snap_app", "pre-upgrade-7.4"), ("vol_snap_cfg", "pre-migration-q4"), ("vol_snap_db", "pre-patch-0312"), ("vol_snap_git", "pre-rewrite-v2"), keys="vol snap")


def snaps(s, volume):
    return [x for x in s["snapshots"] if x["volume"] == volume]


fam("snapshots", "prechange", _SNAP,
    title="The change on {vol} needs a restore point called {snap}",
    ticket="A risky upgrade starts on {vol} in an hour. The change record requires a snapshot named {snap} before it.",
    goal="A snapshot named {snap} exists on {vol}.",
    fix="Volumes -> {vol} -> Snapshots -> Create '{snap}'. CLI: volume snapshot create -volume {vol} -snapshot {snap}.",
    look="List the snapshots of {vol}.", approach="Take the snapshot with exactly the name in the change record.",
    learn="A named pre-change snapshot is the fastest rollback",
    setup=lambda s, v: add_vol(s, v["vol"]),
    checks=[("snap", "{vol} has a snapshot named {snap}", "Create {snap}", lambda s, v: any(x["name"] == v["snap"] for x in snaps(s, v["vol"])), "{snap} does not exist on {vol}")],
    steps=lambda v: [("take_snapshot", {"volume": v["vol"], "name": v["snap"]})])

fam("snapshots", "reserve", V(("vol_res_a", 40, 5), ("vol_res_b", 35, 10), ("vol_res_c", 45, 8), ("vol_res_d", 50, 12), keys="vol bad good"),
    title="{vol} loses {bad}% of its space to the snapshot reserve",
    ticket="Users see {vol} far smaller than its size: {bad}% is set aside as snapshot reserve. The standard for this tier is {good}%.",
    goal="The snapshot reserve of {vol} is {good}%.",
    fix="Volumes -> {vol} -> Settings -> snapshot reserve {good}. CLI: volume modify -volume {vol} -percent-snapshot-space {good}.",
    look="Read the snapshot reserve of {vol}.", approach="Set the reserve to the tier standard; keep the snapshots.",
    learn="Snapshot reserve is taken from the usable size of a volume",
    setup=lambda s, v: (add_vol(s, v["vol"], snapshot_reserve_pct=v["bad"]),
                        s["snapshots"].append({"name": "daily.keep", "volume": v["vol"], "size_gb": 3, "created": "2026-12-01T00:00:00Z"})),
    checks=[("pct", "The snapshot reserve of {vol} is {good}%", "Set the reserve", lambda s, v: vol(s, v["vol"])["snapshot_reserve_pct"] == v["good"], "the reserve is not {good}%")],
    keep=[(lambda s, v: len(snaps(s, v["vol"])) >= 1, "the existing snapshots of {vol} must stay")],
    steps=lambda v: [("modify_volume", {"name": v["vol"], "snapshot_reserve_pct": v["good"]})])

fam("snapshots", "policy", V(("vol_pol_a", "pol_hourly_a", "hourly", 24), ("vol_pol_b", "pol_daily_b", "daily", 14),
                             ("vol_pol_c", "pol_hourly_c", "hourly", 12), ("vol_pol_d", "pol_weekly_d", "weekly", 8), keys="vol pol sched count"),
    title="{vol} has no scheduled snapshots",
    ticket="{vol} was created with snapshot policy 'none', so there is nothing to restore from. It needs {count} {sched} copies.",
    goal="{vol} uses a policy {pol} keeping {count} {sched} snapshots.",
    fix="Protection -> Snapshot policies -> create {pol} ({sched} x {count}); assign it to {vol}.",
    look="Read the snapshot policy assigned to {vol}.", approach="Create the policy with the required schedule and count, then apply it.",
    learn="A volume without a snapshot policy has no local recovery points",
    setup=lambda s, v: add_vol(s, v["vol"], snapshot_policy="none"),
    checks=[("policy", "{vol} uses {pol}", "Assign {pol}", lambda s, v: vol(s, v["vol"])["snapshot_policy"] == v["pol"], "{vol} does not use {pol}"),
            ("keep", "{pol} keeps {count} {sched} snapshots", "Create {pol}",
             lambda s, v: {"name": v["sched"], "count": v["count"]} in _row(s, "snapshot_policies", name=v["pol"]).get("schedules", []), "{pol} does not keep {count} {sched} copies")],
    steps=lambda v: [("create_snapshot_policy", {"name": v["pol"], "schedules": [{"name": v["sched"], "count": v["count"]}]}),
                     ("modify_volume", {"name": v["vol"], "snapshot_policy": v["pol"]})])

fam("snapshots", "stale", V(("vol_old_a", "manual.migration-2024", "daily.latest"), ("vol_old_b", "manual.poc-leftover", "weekly.latest"),
                            ("vol_old_c", "manual.before-audit", "daily.current"), ("vol_old_d", "manual.tmp-copy", "hourly.latest"), keys="vol old keep"),
    title="A forgotten manual snapshot is eating {vol}",
    ticket="{vol} is at 92% and most of it is held by the manual snapshot {old}, which the owner says can go. {keep} must stay.",
    goal="{old} is deleted and {keep} is kept.",
    fix="Volumes -> {vol} -> Snapshots -> delete {old}. CLI: volume snapshot delete -volume {vol} -snapshot {old}.",
    look="Compare snapshot sizes on {vol}.", approach="Delete only the snapshot the owner released.",
    learn="Manual snapshots are never rotated by a policy",
    setup=lambda s, v: (add_vol(s, v["vol"], used=92),
                        s["snapshots"].extend([{"name": v["old"], "volume": v["vol"], "size_gb": 50, "created": "2024-03-01T00:00:00Z"},
                                               {"name": v["keep"], "volume": v["vol"], "size_gb": 2, "created": "2026-12-20T00:00:00Z"}])),
    checks=[("old", "{old} is gone from {vol}", "Delete {old}", lambda s, v: not any(x["name"] == v["old"] for x in snaps(s, v["vol"])), "{old} still exists")],
    keep=[(lambda s, v: any(x["name"] == v["keep"] for x in snaps(s, v["vol"])), "{keep} must not be deleted")],
    steps=lambda v: [("delete_snapshot", {"volume": v["vol"], "name": v["old"]})])

# ═══ snapmirror ══════════════════════════════════════════════════════════════

_SM = V(("vol_dr_src_a", "vol_dr_dst_a", "sm_a"), ("vol_dr_src_b", "vol_dr_dst_b", "sm_b"), ("vol_dr_src_c", "vol_dr_dst_c", "sm_c"),
        ("vol_dr_src_d", "vol_dr_dst_d", "sm_d"), keys="src dst sm")


def mirror(s, v):
    return _row(s, "snapmirrors", destination="svm-dr:" + v["dst"])


def add_pair(s, v, state=None):
    add_vol(s, v["src"])
    add_vol(s, v["dst"], svm_name="svm-dr", used=0, aggregate="aggr_dr", type="dp")
    if state:
        s["snapmirrors"].append({"id": v["sm"], "source": "svm-prod:" + v["src"], "destination": "svm-dr:" + v["dst"], "state": state,
                                 "lag": "26:00:00" if state != "uninitialized" else "-", "policy": "MirrorAllSnapshots", "schedule": "hourly"})


fam("snapmirror", "create", _SM,
    title="{src} has no disaster-recovery copy",
    ticket="{src} went into production without replication. A DP volume {dst} is waiting on svm-dr.",
    goal="svm-prod:{src} mirrors to svm-dr:{dst} and the baseline is complete.",
    fix="Protection -> SnapMirror -> create svm-prod:{src} to svm-dr:{dst}, then Initialize. CLI: snapmirror create; snapmirror initialize.",
    look="List SnapMirror relationships; none targets {dst}.", approach="Create the relationship and then initialize it: creating alone copies nothing.",
    learn="A relationship protects nothing until the baseline transfer runs",
    setup=lambda s, v: add_pair(s, v),
    checks=[("rel", "A relationship targets svm-dr:{dst}", "Create the relationship", lambda s, v: mirror(s, v).get("source") == "svm-prod:" + v["src"], "no relationship from {src} to {dst}"),
            ("base", "The relationship is snapmirrored", "Initialize it", lambda s, v: mirror(s, v).get("state") == "snapmirrored", "the baseline has not been transferred")],
    steps=lambda v: [("create_snapmirror", {"source": "svm-prod:" + v["src"], "destination": "svm-dr:" + v["dst"]}),
                     ("snapmirror_initialize", lambda s, v=v: {"id": mirror(s, v)["id"]})])

fam("snapmirror", "resync", V(("vol_smr_src_a", "vol_smr_dst_a", "smr_a"), ("vol_smr_src_b", "vol_smr_dst_b", "smr_b"), ("vol_smr_src_c", "vol_smr_dst_c", "smr_c"), ("vol_smr_src_d", "vol_smr_dst_d", "smr_d"), keys="src dst sm"),
    title="Replication of {src} is broken off",
    ticket="After a DR test the relationship to {dst} was left broken-off: the copy is 26 hours old and no longer updated.",
    goal="The existing relationship to {dst} is snapmirrored again.",
    fix="Protection -> SnapMirror -> {dst} -> Resync. CLI: snapmirror resync -destination-path svm-dr:{dst}.",
    look="Read the state and lag of the relationship to {dst}.", approach="Resync the existing relationship; do not delete and rebuild it.",
    learn="Resync restores replication without a new baseline",
    setup=lambda s, v: add_pair(s, v, "broken-off"),
    checks=[("sync", "The relationship to {dst} is snapmirrored", "Resync", lambda s, v: mirror(s, v).get("state") == "snapmirrored", "the relationship is not snapmirrored")],
    keep=[(lambda s, v: mirror(s, v).get("id") == v["sm"], "keep the original relationship")],
    steps=lambda v: [("resync_mirror", {"id": v["sm"]})])

fam("snapmirror", "init", V(("vol_smi_src_a", "vol_smi_dst_a", "smi_a"), ("vol_smi_src_b", "vol_smi_dst_b", "smi_b"), ("vol_smi_src_c", "vol_smi_dst_c", "smi_c"), ("vol_smi_src_d", "vol_smi_dst_d", "smi_d"), keys="src dst sm"),
    title="The mirror of {src} was never initialized",
    ticket="A relationship to {dst} exists but shows 'uninitialized' for a week: there is no copy of {src} at all.",
    goal="The relationship to {dst} has completed its baseline.",
    fix="Protection -> SnapMirror -> {dst} -> Initialize. CLI: snapmirror initialize -destination-path svm-dr:{dst}.",
    look="Check the relationship state for {dst}.", approach="Initialize the existing relationship.",
    learn="An uninitialized relationship holds no data",
    setup=lambda s, v: add_pair(s, v, "uninitialized"),
    checks=[("init", "The relationship to {dst} is snapmirrored", "Initialize", lambda s, v: mirror(s, v).get("state") == "snapmirrored", "still not initialized")],
    keep=[(lambda s, v: mirror(s, v).get("id") == v["sm"], "keep the original relationship")],
    steps=lambda v: [("snapmirror_initialize", {"id": v["sm"]})])

# ═══ aggregates ══════════════════════════════════════════════════════════════

_AGG = V(("aggr_sas_a", "node-01", "a"), ("aggr_sas_b", "node-02", "b"), ("aggr_sas_c", "node-01", "c"), ("aggr_sas_d", "node-02", "d"), keys="aggr node tag")


def spares(s, v, n):
    for i in range(n):
        s["disks"].append({"name": f"9.{v['tag']}.{i}", "node": v["node"], "type": "SSD", "size_gb": 625, "container": "spare", "state": "present"})


def own_disks(s, v, n=6):
    add_aggr(s, v["aggr"], size=2500, used=0, node=v["node"])
    for i in range(n):
        s["disks"].append({"name": f"8.{v['tag']}.{i}", "node": v["node"], "type": "SSD", "size_gb": 625, "container": v["aggr"], "state": "present"})


fam("aggregates", "grow", _AGG,
    title="{aggr} is 95% full",
    ticket="{aggr} on {node} is out of space and new volumes are refused. Spare disks on {node} are available for it.",
    goal="{aggr} has more raw capacity.",
    fix="Tiers -> {aggr} -> Add disks (at least 2 spares). CLI: storage aggregate add-disks -aggregate {aggr} -diskcount 2.",
    look="Check the used percentage of {aggr} and the spare disks on {node}.", approach="Expand the aggregate with spare disks of the same node.",
    learn="An aggregate grows only with spares owned by its node",
    setup=lambda s, v: (own_disks(s, v), spares(s, v, 4), aggr(s, v["aggr"]).update(used_gb=2380)),
    checks=[("grow", "{aggr} is larger than 2500 GB", "Add disks to {aggr}", lambda s, v: aggr(s, v["aggr"])["size_gb"] > 2500, "{aggr} has not been expanded")],
    steps=lambda v: [("add_disks", {"aggregate": v["aggr"], "count": 2})])

fam("aggregates", "build", V(("aggr_flash_e", "node-01", "e"), ("aggr_flash_f", "node-02", "f"), ("aggr_flash_g", "node-01", "g"), ("aggr_flash_h", "node-02", "h"), keys="aggr node tag"),
    title="The new tier {aggr} has not been built",
    ticket="A project needs its own aggregate {aggr} on {node}, RAID-DP, from at least 6 of the newly installed spares.",
    goal="Aggregate {aggr} exists on {node} with RAID-DP.",
    fix="Tiers -> Add aggregate {aggr} on {node}, 6 disks, raid_dp. CLI: storage aggregate create -aggregate {aggr} -node {node} -diskcount 6.",
    look="Look at the spare disks of {node}.", approach="Create the aggregate with the requested node, RAID type and disk count.",
    learn="RAID-DP spends two disks on parity",
    setup=lambda s, v: spares(s, v, 8),
    checks=[("aggr", "{aggr} exists on {node}", "Create {aggr}", lambda s, v: aggr(s, v["aggr"]).get("node") == v["node"], "{aggr} does not exist on {node}"),
            ("raid", "{aggr} is RAID-DP with 6 or more disks", "Use raid_dp and 6 disks",
             lambda s, v: aggr(s, v["aggr"]).get("raid") == "raid_dp" and aggr(s, v["aggr"]).get("size_gb", 0) >= 2500, "{aggr} is not raid_dp with 6 disks")],
    steps=lambda v: [("create_aggregate", {"name": v["aggr"], "node": v["node"], "disks": 6, "raid_type": "raid_dp"})])

fam("aggregates", "rebalance", V(("aggr_hot_i", "aggr_cold_i", "vol_bal_i"), ("aggr_hot_j", "aggr_cold_j", "vol_bal_j"),
                                 ("aggr_hot_k", "aggr_cold_k", "vol_bal_k"), ("aggr_hot_l", "aggr_cold_l", "vol_bal_l"), keys="hot cold vol"),
    title="{hot} is nearly full while {cold} sits empty",
    ticket="{hot} is 96% used and {cold} is almost empty. Moving {vol} balances them without downtime.",
    goal="{vol} lives on {cold}.",
    fix="Volumes -> {vol} -> Move to {cold}. CLI: volume move start -volume {vol} -destination-aggregate {cold}.",
    look="Compare the two aggregates and find what lives on {hot}.", approach="Move the volume; do not delete or shrink it.",
    learn="Volume move rebalances aggregates non-disruptively",
    setup=lambda s, v: (add_aggr(s, v["hot"], size=1000, used=660), add_aggr(s, v["cold"], size=1000, used=0, node="node-02"),
                        add_vol(s, v["vol"], size=300, used=200, aggregate=v["hot"])),
    checks=[("move", "{vol} is on {cold}", "Move {vol}", lambda s, v: vol(s, v["vol"])["aggregate"] == v["cold"], "{vol} has not moved")],
    keep=[(lambda s, v: vol(s, v["vol"])["size_gb"] == 300 and vol(s, v["vol"])["used_gb"] == 200, "{vol} must keep its size and data")],
    steps=lambda v: [("move_volume", {"name": v["vol"], "aggregate": v["cold"]})])

# ═══ qos ═════════════════════════════════════════════════════════════════════

_QOS = V(("vol_qos_a", "pg_batch_a", 3000), ("vol_qos_b", "pg_report_b", 2000), ("vol_qos_c", "pg_dev_c", 1500), ("vol_qos_d", "pg_backup_d", 4000), keys="vol pg iops")


def qos(s, name):
    return _row(s, "qos_policies", name=name)


fam("qos", "ceiling", _QOS,
    title="{vol} has no IOPS ceiling",
    ticket="The workload on {vol} takes all it can get. The platform standard caps it at {iops} IOPS with a policy group {pg}.",
    goal="{vol} is assigned to {pg} with a maximum of {iops} IOPS.",
    fix="QoS -> create policy group {pg}, max {iops} IOPS; assign it to {vol}. CLI: qos policy-group create; volume modify -qos-policy-group.",
    look="Check the QoS policy group of {vol}.", approach="Create the policy group with the agreed limit and assign it.",
    learn="A QoS ceiling applies to the volumes assigned to the group",
    setup=lambda s, v: add_vol(s, v["vol"]),
    checks=[("pg", "{pg} caps at {iops} IOPS", "Create {pg}", lambda s, v: qos(s, v["pg"]).get("max_iops") == v["iops"], "{pg} with {iops} IOPS does not exist"),
            ("use", "{vol} uses {pg}", "Assign {pg}", lambda s, v: vol(s, v["vol"]).get("qos_policy") == v["pg"], "{vol} is not in {pg}")],
    steps=lambda v: [("create_qos_policy", {"name": v["pg"], "max_iops": v["iops"]}), ("assign_qos", {"volume": v["vol"], "policy": v["pg"]})])

fam("qos", "toolow", V(("vol_qos_e", "pg_oltp_e", 100, 8000), ("vol_qos_f", "pg_api_f", 200, 6000), ("vol_qos_g", "pg_search_g", 150, 7000), ("vol_qos_h", "pg_auth_h", 120, 5000), keys="vol pg low iops"),
    title="{vol} is strangled by a {low} IOPS limit",
    ticket="Latency on {vol} is terrible: its policy group {pg} was set to {low} IOPS by a typo. The agreed limit is {iops}.",
    goal="{pg} allows {iops} IOPS and stays on {vol}.",
    fix="QoS -> {pg} -> max IOPS {iops}. CLI: qos policy-group modify -policy-group {pg} -max-throughput {iops}iops.",
    look="Read the limit of the policy group on {vol}.", approach="Correct the limit; do not remove the policy.",
    learn="A wrong QoS ceiling looks like slow storage",
    setup=lambda s, v: (add_vol(s, v["vol"], qos_policy=v["pg"]), s["qos_policies"].append({"svm": "svm-prod", "name": v["pg"], "max_iops": v["low"]})),
    checks=[("limit", "{pg} allows {iops} IOPS", "Raise the limit", lambda s, v: qos(s, v["pg"]).get("max_iops") == v["iops"], "{pg} is not at {iops} IOPS")],
    keep=[(lambda s, v: vol(s, v["vol"]).get("qos_policy") == v["pg"], "{vol} must stay in {pg}")],
    steps=lambda v: [("modify_qos_policy", {"name": v["pg"], "max_iops": v["iops"]})])

fam("qos", "wrongpg", V(("vol_qos_i", "pg_gold_i", "pg_scratch_i"), ("vol_qos_j", "pg_gold_j", "pg_scratch_j"),
                        ("vol_qos_k", "pg_gold_k", "pg_scratch_k"), ("vol_qos_l", "pg_gold_l", "pg_scratch_l"), keys="vol good bad"),
    title="{vol} sits in the scratch QoS group",
    ticket="The production volume {vol} was assigned to {bad} (500 IOPS) instead of {good}.",
    goal="{vol} uses {good}.",
    fix="Volumes -> {vol} -> QoS policy group {good}. CLI: volume modify -volume {vol} -qos-policy-group {good}.",
    look="See which policy group {vol} uses.", approach="Reassign the volume; leave the scratch group's limit alone.",
    learn="Assignment, not the limit, was wrong",
    setup=lambda s, v: (add_vol(s, v["vol"], qos_policy=v["bad"]), s["qos_policies"].extend(
        [{"svm": "svm-prod", "name": v["good"], "max_iops": 9000}, {"svm": "svm-prod", "name": v["bad"], "max_iops": 500}])),
    checks=[("use", "{vol} uses {good}", "Assign {good}", lambda s, v: vol(s, v["vol"]).get("qos_policy") == v["good"], "{vol} is not in {good}")],
    keep=[(lambda s, v: qos(s, v["bad"]).get("max_iops") == 500, "do not change the limit of {bad}")],
    steps=lambda v: [("assign_qos", {"volume": v["vol"], "policy": v["good"]})])

# ═══ host mapping ════════════════════════════════════════════════════════════

_HM = V(("rac1", "rac2", "vol_hm_a"), ("pg1", "pg2", "vol_hm_b"), ("hv1", "hv2", "vol_hm_c"), ("win1", "win2", "vol_hm_d"), keys="h1 h2 vol")


def _cl(v):
    return "/vol/{vol}/shared".format(**v)


fam("host-mapping", "node", _HM,
    title="Cluster node {h2} cannot see the shared LUN",
    ticket="{h1} and {h2} form a cluster. Only {h1} sees /vol/{vol}/shared; {h2}'s initiator " + IQN + "{h2} is missing from ig_{h1}.",
    goal="Both nodes see the shared LUN through ig_{h1}.",
    fix="Initiator groups -> ig_{h1} -> add " + IQN + "{h2}. CLI: lun igroup add -igroup ig_{h1} -initiator " + IQN + "{h2}.",
    look="List the initiators of the group mapped to the LUN.", approach="Add the second node to the existing group.",
    learn="Cluster nodes belong to the same initiator group",
    setup=lambda s, v: (add_vol(s, v["vol"]), add_ig(s, "ig_" + v["h1"], [IQN + v["h1"]]), add_lun(s, v["vol"], _cl(v), igroups=["ig_" + v["h1"]])),
    checks=[("both", "{h1} and {h2} both see the LUN", "Add {h2}", lambda s, v: seen_by(s, _cl(v)) == {IQN + v["h1"], IQN + v["h2"]}, "exactly {h1} and {h2} should see the LUN")],
    steps=lambda v: [("add_initiator", {"igroup": "ig_" + v["h1"], "initiator": IQN + v["h2"]})])

fam("host-mapping", "retired", V(("new1", "old1", "vol_hm_e"), ("new2", "old2", "vol_hm_f"), ("new3", "old3", "vol_hm_g"), ("new4", "old4", "vol_hm_h"), keys="h1 h2 vol"),
    title="The retired host {h2} can still see production data",
    ticket="{h2} was decommissioned and reimaged as a test box, yet its IQN " + IQN + "{h2} is still in the group that maps /vol/{vol}/shared.",
    goal="Only {h1} sees the LUN.",
    fix="Initiator groups -> ig_{h1} -> remove " + IQN + "{h2}. CLI: lun igroup remove -igroup ig_{h1} -initiator " + IQN + "{h2}.",
    look="Read every initiator of the mapped group.", approach="Remove only the retired initiator.",
    learn="Decommissioning includes removing the host's initiators",
    setup=lambda s, v: (add_vol(s, v["vol"]), add_ig(s, "ig_" + v["h1"], [IQN + v["h1"], IQN + v["h2"]]), add_lun(s, v["vol"], _cl(v), igroups=["ig_" + v["h1"]])),
    checks=[("only", "Only {h1} sees the LUN", "Remove {h2}", lambda s, v: seen_by(s, _cl(v)) == {IQN + v["h1"]}, "the LUN is not presented to {h1} alone")],
    steps=lambda v: [("remove_initiator", {"igroup": "ig_" + v["h1"], "initiator": IQN + v["h2"]})])

fam("host-mapping", "newhost", V(("esx21", "vol_hm_i", "vmware"), ("win22", "vol_hm_j", "windows"), ("lnx23", "vol_hm_k", "linux"), ("esx24", "vol_hm_l", "vmware"), keys="h1 vol os"),
    title="{h1} is new and has no initiator group",
    ticket="The {os} host {h1} (initiator " + IQN + "{h1}) must use /vol/{vol}/shared. No initiator group exists for it.",
    goal="An initiator group ig_{h1} of OS type {os} maps the LUN to {h1}.",
    fix="Initiator groups -> add ig_{h1} (OS {os}) with " + IQN + "{h1}; LUNs -> map /vol/{vol}/shared to ig_{h1}.",
    look="Check the initiator groups for {h1}.", approach="Create the group with the right OS type, then map the LUN to it.",
    learn="The igroup OS type sets how the LUN is presented to the host",
    setup=lambda s, v: (add_vol(s, v["vol"]), add_lun(s, v["vol"], _cl(v), os_type=v["os"])),
    checks=[("group", "ig_{h1} is an OS {os} group with {h1}'s IQN", "Create ig_{h1}",
             lambda s, v: ig(s, "ig_" + v["h1"]).get("os_type") == v["os"] and IQN + v["h1"] in ig(s, "ig_" + v["h1"])["initiators"], "ig_{h1} ({os}) with the IQN does not exist"),
            ("map", "Only {h1} sees the LUN", "Map the LUN", lambda s, v: seen_by(s, _cl(v)) == {IQN + v["h1"]}, "the LUN is not mapped to {h1} alone")],
    steps=lambda v: [("create_igroup", {"name": "ig_" + v["h1"], "os_type": v["os"], "initiators": [IQN + v["h1"]]}),
                     ("map_lun", {"path": _cl(v), "igroup": "ig_" + v["h1"]})])

"""NetApp ONTAP lessons from the clustershell, each on a cluster written for that lesson."""
from __future__ import annotations

from ..lesson_consoles_depth import world
from .track_kit import after, lesson, named, see, task, where

_CONSOLE = "storage-netapp"


def _vol(name, size, used, svm="svm-prod", aggregate="aggr1", kind="rw", state="online", **more):
    return {"name": name, "svm": svm, "aggregate": aggregate, "size_gb": size, "used_gb": used, "state": state, "type": kind, **more}


def _cluster(state: dict, *volumes: dict, aggr1_used: int = 1200) -> None:
    """Replace the engine's sample data with this lesson's volumes."""
    from apps.vmware_sim.netapp_objects import ensure_objects
    from apps.vmware_sim.netapp_ops import ensure_ops
    from apps.vmware_sim.netapp_storage import ensure_storage

    for key in ("luns", "snapshots", "snapmirrors", "qtrees", "cifs_shares", "igroups", "mount_tests"):
        state[key] = []
    state["volumes"] = list(volumes)
    state["workloads"] = {}
    state["broken"] = {}
    state["goal"] = {}
    for aggr in state["aggregates"]:
        if aggr["name"] == "aggr1":
            aggr["used_gb"] = aggr1_used
    ensure_objects(state)
    ensure_storage(state)
    ensure_ops(state)


def _allow_app_clients(state: dict) -> None:
    pol = next(p for p in state["export_policies"] if p["svm"] == "svm-prod" and p["name"] == "default")
    pol["rules"] = [{"index": 1, "clientmatch": ["10.0.20.0/24"], "ro": "sys", "rw": "sys", "superuser": "none", "protocol": "nfs"}]


def _is(test, why):
    return where(_CONSOLE, test, why)


def _volume(state, name):
    return named(state["volumes"], name)


def _lif(state, name="svm-prod-data"):
    return named(state["network_interfaces"], name)


def _port(state, name="e0a", node="node-01"):
    return next(p for p in state["ports"] if p["node"] == node and p["name"] == name)


def _mounted(volume):
    return lambda s: any(t["volume"] == volume and t["ok"] for t in s.get("mount_tests") or [])


def _ontap(slug, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world, steps, question, minutes=20):
    return lesson(slug, "NetApp", level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world, steps, question,
                  minutes=minutes, consoles=((_CONSOLE, f"storage-{slug}"),))


# =========================================================================== beginner 1: health walkthrough
@world("storage-netapp-cluster-walkthrough")
def _walkthrough(state):
    _cluster(state, _vol("vol_reports", 200, 60, state="offline"), _vol("vol_builds", 300, 90), _vol("vol_home", 500, 210, aggregate="aggr2"))
    _lif(state)["status"] = "down"


WALK = _ontap(
    "netapp-cluster-walkthrough", "beginner", "Walk a cluster from nodes to client",
    "Read nodes, aggregates, volumes and network interfaces, repair what is down and prove it from a client.",
    "A cluster is built in layers: nodes own aggregates, aggregates hold volumes, and network interfaces (LIFs) carry clients to them.",
    "A library: the building, the shelves, the books and the front door. A locked door makes every book unavailable.",
    "A client only sees 'mount failed'. Walking the layers in order finds which one is broken.",
    ["node | one controller", "aggregate | a pool of disks", "volume | a container of files", "LIF | a logical network interface"],
    "flowchart TB\n  client[\"app01\"] --> lif[\"LIF\"] --> vol[\"volume\"] --> aggr[\"aggregate\"] --> node[\"node\"]",
    ["volume | holds data | offline means no access", "LIF | the address clients use | no route to the storage", "export policy | who may mount | access denied"],
    ["Mount hangs | network interface show | bring the LIF up", "Volume missing | volume show | bring it online",
     "Access denied | vserver export-policy rule show | add a rule for that client network"],
    "Note the state of each layer before you change anything; it is the first thing support will ask.",
    (see("nodes", "Start at the bottom", "Check the nodes and the disk pools.", ["cluster show", "storage aggregate show"],
         how="Both nodes should be healthy and both aggregates online."),
     see("up", "Then volumes and LIFs", "Look for anything not online or up.", ["volume show", "network interface show"],
         how="One volume is offline and one LIF is down."),
     task("online", "Bring the volume online", "Bring vol_reports back.",
          _is(lambda s: _volume(s, "vol_reports").get("state") == "online", "vol_reports is still offline."),
          ["volume online -vserver svm-prod -volume vol_reports"], ["volume online -volume NAME"]),
     task("lif", "Raise the interface", "Bring the LIF of svm-prod up.",
          _is(lambda s: _lif(s).get("status") == "up", "svm-prod-data is still down."),
          ["network interface modify -vserver svm-prod -lif svm-prod-data -status-admin up"], ["network interface modify -lif NAME -status-admin up"]),
     see("denied", "Try from the client", "Mount from app01 (10.0.20.15). It is still refused.", ["mount-test -host app01 -volume vol_reports"],
         how="The message names the export policy: no rule matches this address.", ok_codes=(1,)),
     task("rule", "Allow the client network", "Add a read-write rule for 10.0.20.0/24 to the default policy, then mount again.",
          _is(_mounted("vol_reports"), "app01 has not mounted vol_reports successfully yet."),
          ["vserver export-policy rule create -vserver svm-prod -policyname default -clientmatch 10.0.20.0/24 -rorule sys -rwrule sys",
           "mount-test -host app01 -volume vol_reports"],
          ["vserver export-policy rule create needs -policyname, -clientmatch, -rorule and -rwrule.", "Then run mount-test again."])),
    ("The volume and the LIF are fine but the client gets 'access denied'. What is next?",
     ["Reboot the node", "Check the export policy rules", "Delete the volume", "Add disks"], 1, "Export rules decide which clients may mount."))


# =========================================================================== beginner 2: LUN
_IQN = "iqn.2027-01.com.example:app02"
_LUN = "/vol/vol_apps/lun_app"


@world("storage-netapp-present-a-lun")
def _lun_world(state):
    _cluster(state, _vol("vol_apps", 300, 0))


LUN = _ontap(
    "netapp-present-a-lun", "beginner", "Present a block disk to a Linux host",
    "Create a LUN, name the host in an initiator group and map one to the other.",
    "A LUN is a disk that the storage serves over iSCSI or Fibre Channel. An initiator group lists the hosts allowed to see it.",
    "A parking space (LUN) and the list of number plates (initiator group) allowed into it.",
    "Databases and virtual machines often need block disks, not shared folders.",
    ["LUN | a block disk served by the array", "IQN | the unique name of an iSCSI host", "igroup | the list of host names", "mapping | joins a LUN to an igroup"],
    "flowchart LR\n  host[\"app02 IQN\"] --> ig[\"igroup ig_app02\"] --> map[\"mapping\"] --> lun[\"/vol/vol_apps/lun_app\"]",
    ["LUN | the disk | nothing to use", "igroup | who may see it | the host sees nothing", "mapping | the link | disk and host never meet"],
    ["Host sees no disk | lun mapping show | map the LUN", "Wrong host sees it | lun igroup show | correct the IQN",
     "LUN create refused | volume show | the volume has too little free space"],
    "Copy the IQN from the host (/etc/iscsi/initiatorname.iscsi); one wrong character and it is another host.",
    (see("look", "Check the volume", "vol_apps is empty and waiting.", ["volume show -volume vol_apps", "lun show"], how="There are no LUNs yet."),
     task("lun", "Create the LUN", f"Create a 50GB linux LUN at {_LUN}.",
          _is(lambda s: any(l["path"] == _LUN and l["size_gb"] == 50 for l in s["luns"]), "There is no 50GB LUN at that path."),
          [f"lun create -vserver svm-prod -path {_LUN} -size 50GB -ostype linux"], ["lun create -path /vol/VOLUME/NAME -size 50GB -ostype linux"]),
     task("igroup", "Name the host", f"Create initiator group ig_app02 with {_IQN}.",
          _is(lambda s: _IQN in named(s["igroups"], "ig_app02").get("initiators", []), "ig_app02 does not list the host yet."),
          [f"lun igroup create -vserver svm-prod -igroup ig_app02 -protocol iscsi -ostype linux -initiator {_IQN}"],
          ["lun igroup create -igroup NAME -protocol iscsi -ostype linux -initiator IQN"]),
     task("map", "Map them", "Map the LUN to ig_app02.",
          _is(lambda s: any(l["path"] == _LUN and "ig_app02" in l.get("igroups", []) for l in s["luns"]), "The LUN is not mapped to ig_app02."),
          [f"lun mapping create -vserver svm-prod -path {_LUN} -igroup ig_app02"], ["lun mapping create -path PATH -igroup NAME"]),
     see("verify", "Verify", "List the mappings.", ["lun mapping show"], how="The LUN appears with your initiator group.")),
    ("What decides which host can see a LUN?",
     ["The volume name", "The initiator group it is mapped to", "The aggregate", "The snapshot policy"], 1,
     "Only hosts listed in a mapped initiator group see it."))


# =========================================================================== intermediate 1: thin provisioning
@world("storage-netapp-thin-provisioning-and-autosize")
def _thin_world(state):
    _cluster(state, _vol("vol_archive", 300, 30), _vol("vol_logs", 100, 90), aggr1_used=850)
    for aggr in state["aggregates"]:
        if aggr["name"] == "aggr1":
            aggr["size_gb"] = 1000


THIN = _ontap(
    "netapp-thin-provisioning-and-autosize", "intermediate", "Make room with thin provisioning, then let a volume grow",
    "Release space reserved but unused, provision the new request and let a busy volume grow within a limit.",
    "A thick volume reserves its full size at once. A thin volume takes space only as data arrives.",
    "A thick volume is a reserved table that stays empty; a thin one is seating people as they come.",
    "An aggregate can look full while most of it holds nothing. Thin volumes fix that, and need watching in return.",
    ["space guarantee | volume (thick) or none (thin)", "overcommit | promising more than the pool holds", "autosize | grow a volume automatically",
     "maximum size | the ceiling autosize may not pass"],
    "flowchart LR\n  aggr[\"aggr1 1000GB\"] --> thin[\"vol_archive thin\"]\n  aggr --> logs[\"vol_logs autosize\"]\n  aggr --> new[\"vol_newapp\"]",
    ["guarantee | reserve or not | space sits idle", "autosize | grows before full | writes fail", "monitoring | watches the pool | every thin volume fails together"],
    ["Cannot provision | storage aggregate show -fields available | free reserved space or use another aggregate",
     "Writes fail on a thin volume | aggregate is full | add space", "Volume stops growing | maximum size reached | decide before raising it"],
    "When you overcommit, alert on the aggregate's used percentage, not only on each volume.",
    (see("space", "Read the pool", "See how much is free and how much is promised.",
         ["storage aggregate show -fields aggregate,size,used,available,provisioned"], how="aggr1 has 150GB available."),
     see("refused", "Try the request", "The project wants 300GB.",
         ["volume create -vserver svm-prod -volume vol_newapp -aggregate aggr1 -size 300GB"], how="Refused: a thick volume needs all 300GB now.",
         ok_codes=(1,)),
     task("thin", "Release the reservation", "vol_archive uses 30GB of 300GB. Make it thin.",
          _is(lambda s: _volume(s, "vol_archive").get("guarantee") == "none", "vol_archive is still thick."),
          ["volume modify -vserver svm-prod -volume vol_archive -space-guarantee none"], ["volume modify -volume NAME -space-guarantee none"]),
     task("new", "Provision the request", "Create vol_newapp, 300GB, on aggr1.",
          _is(lambda s: _volume(s, "vol_newapp").get("size_gb") == 300, "vol_newapp (300GB) does not exist."),
          ["volume create -vserver svm-prod -volume vol_newapp -aggregate aggr1 -size 300GB"], ["The same command as before."]),
     task("auto", "Let the log volume grow", "Turn on autosize for vol_logs with a 200GB maximum.",
          _is(lambda s: _volume(s, "vol_logs").get("autosize", {}).get("mode") == "grow"
              and _volume(s, "vol_logs")["autosize"].get("max_gb") == 200, "vol_logs does not autosize up to 200GB."),
          ["volume autosize -vserver svm-prod -volume vol_logs -mode grow -maximum-size 200GB"], ["volume autosize -volume NAME -mode grow -maximum-size 200GB"]),
     task("write", "Prove it grows", "Write 30GB to vol_logs with the simulator's write-test.",
          _is(lambda s: _volume(s, "vol_logs").get("used_gb", 0) >= 120 and _volume(s, "vol_logs").get("size_gb", 0) > 100,
              "The 30GB write has not succeeded yet."),
          ["write-test -volume vol_logs -gb 30"], ["write-test -volume NAME -gb N"])),
    ("What is the main risk of thin provisioning?",
     ["Slower reads", "The aggregate fills while volumes still show free space", "No snapshots", "No NFS"], 1,
     "The promises exceed the real space, so the pool must be watched."), minutes=25)


# =========================================================================== intermediate 2: snapshot policy and restore
@world("storage-netapp-snapshot-policy-and-restore")
def _policy_world(state):
    _cluster(state, _vol("vol_finance", 200, 80, snapshot_policy="none"))


def _snaps(state):
    return [x["name"] for x in state["snapshots"] if x["volume"] == "vol_finance"]


POLICY = _ontap(
    "netapp-snapshot-policy-and-restore", "intermediate", "Schedule snapshots and roll a volume back",
    "Write a snapshot policy, take a manual copy before a change and restore it, knowing what the restore removes.",
    "A policy takes snapshots on a timer and keeps a set number. A volume restore returns every file to one of them.",
    "Regular photos of a room, plus one deliberately taken before moving the furniture.",
    "Without a schedule there is nothing to go back to when somebody asks.",
    ["snapshot policy | schedules with how many to keep", "manual snapshot | taken on demand", "restore | roll the volume back", "newer copies | removed by a volume restore"],
    "flowchart LR\n  policy[\"finance: hourly 4, daily 2\"] --> vol[\"vol_finance\"]\n  manual[\"before_change\"] --> vol\n  vol --> restore",
    ["schedule | creates copies | no restore point", "count | limits space | copies pile up", "manual copy | marks a known good moment | you guess which hour"],
    ["No snapshots appear | volume snapshot policy show | assign the policy to the volume", "Restore lost later copies | that is how volume restore works | clone instead if you need both",
     "Snapshot space grows | the counts are high | lower them"],
    "Before a restore, say which newer snapshots and changes will be lost, and get agreement.",
    (see("look", "No protection yet", "vol_finance has no policy.", ["volume snapshot policy show", "volume snapshot show -volume vol_finance"],
         how="No snapshots are listed."),
     task("policy", "Create the policy", "Create policy finance: 4 hourly and 2 daily copies, and give it to vol_finance.",
          _is(lambda s: _volume(s, "vol_finance").get("snapshot_policy") == "finance"
              and {(x["name"], x["count"]) for x in named(s["snapshot_policies"], "finance").get("schedules", [])} == {("hourly", 4), ("daily", 2)},
              "vol_finance does not use a finance policy with hourly 4 and daily 2."),
          ["volume snapshot policy create -policy finance -schedule1 hourly -count1 4 -schedule2 daily -count2 2",
           "volume modify -vserver svm-prod -volume vol_finance -snapshot-policy finance"],
          ["volume snapshot policy create -policy NAME -schedule1 hourly -count1 4 -schedule2 daily -count2 2", "volume modify -snapshot-policy NAME"]),
     task("manual", "Mark a good moment", "Take snapshot before_change.",
          _is(lambda s: "before_change" in _snaps(s), "There is no before_change snapshot."),
          ["volume snapshot create -vserver svm-prod -volume vol_finance -snapshot before_change"], ["volume snapshot create -volume V -snapshot NAME"]),
     see("time", "Let time pass", "Advance the simulator three hours so the schedule runs.", ["advance-time -hours 3", "volume snapshot show -volume vol_finance"],
         how="Three hourly copies appear above your manual one."),
     task("restore", "Roll back", "The change went wrong. Restore vol_finance to before_change.",
          after(_is(lambda s: _snaps(s) == ["before_change"], "vol_finance has not been restored to before_change."),
                (r"volume\s+snapshot\s+restore", "volume snapshot restore")),
          ["volume snapshot restore -vserver svm-prod -volume vol_finance -snapshot before_change"], ["volume snapshot restore -volume V -snapshot NAME"])),
    ("What happens to snapshots newer than the one a volume is restored to?",
     ["They are kept", "They are removed", "They move to another volume", "They double"], 1, "The volume goes back in time, including its snapshot list."))


# =========================================================================== advanced 1: SnapMirror
_SM_SRC, _SM_DST = "svm-prod:vol_orders", "svm-dr:vol_orders_dr"


@world("storage-netapp-protect-with-snapmirror")
def _mirror_world(state):
    _cluster(state, _vol("vol_orders", 100, 40), _vol("vol_orders_dr", 100, 0, svm="svm-dr", aggregate="aggr2", kind="dp"))


def _mirror(state):
    return next((m for m in state["snapmirrors"] if m["destination"] == _SM_DST), {})


MIRROR = _ontap(
    "netapp-protect-with-snapmirror", "advanced", "Protect a volume with SnapMirror and rehearse failover",
    "Create and initialize a mirror, confirm that changes arrive, break it for a drill and resync it.",
    "SnapMirror copies a volume to another storage VM and keeps sending the changes on a schedule.",
    "A second ledger kept at another office, updated every hour.",
    "A replica nobody has ever promoted is only a hope of recovery.",
    ["source | the live volume", "destination | a DP (data protection) volume", "initialize | the first full copy", "break | make the copy writable"],
    "stateDiagram-v2\n  [*] --> uninitialized: create\n  uninitialized --> snapmirrored: initialize\n  snapmirrored --> broken_off: quiesce, break\n  broken_off --> snapmirrored: resync",
    ["relationship | pairs the volumes | no copy is made", "schedule | sends changes | the copy goes stale", "drill | proves it works | surprises during a disaster"],
    ["Stays uninitialized | snapmirror show | run initialize", "Lag keeps growing | check the schedule and peer | fix and update",
     "Cannot write on the copy | it is still a mirror | break it for the drill"],
    "Resync overwrites changes made on the destination since the break; say so before you run it.",
    (see("look", "Both volumes exist", "The destination is of type dp.", ["volume show", "snapmirror show"], how="No relationship yet."),
     task("create", "Create and initialize", f"Mirror {_SM_SRC} to {_SM_DST}.",
          _is(lambda s: _mirror(s).get("state") == "snapmirrored", "The mirror is not initialized."),
          [f"snapmirror create -source-path {_SM_SRC} -destination-path {_SM_DST}", f"snapmirror initialize -destination-path {_SM_DST}"],
          ["snapmirror create -source-path SVM:VOL -destination-path SVM:VOL", "Then snapmirror initialize -destination-path ..."]),
     task("changes", "Watch changes arrive", "Write 10GB to vol_orders and advance one hour.",
          _is(lambda s: _volume(s, "vol_orders").get("used_gb", 0) >= 50
              and _volume(s, "vol_orders_dr").get("used_gb") == _volume(s, "vol_orders").get("used_gb"),
              "The destination does not yet hold the new data."),
          ["write-test -volume vol_orders -gb 10", "advance-time -hours 1"], ["write-test, then advance-time -hours 1."]),
     task("drill", "Fail over", "Quiesce and break the mirror so the copy is writable.",
          _is(lambda s: _mirror(s).get("state") == "broken-off" and _volume(s, "vol_orders_dr").get("type") == "rw",
              "The destination is not writable yet."),
          [f"snapmirror quiesce -destination-path {_SM_DST}", f"snapmirror break -destination-path {_SM_DST}"], ["quiesce first, then break."]),
     task("back", "Resync", "End the drill: make it a mirror again.",
          after(_is(lambda s: _mirror(s).get("state") == "snapmirrored" and _volume(s, "vol_orders_dr").get("type") == "dp",
                    "The relationship has not been resynchronized."), (r"snapmirror\s+resync", "snapmirror resync")),
          [f"snapmirror resync -destination-path {_SM_DST}"], ["snapmirror resync -destination-path ..."])),
    ("Why break a mirror during a drill?",
     ["To delete it", "So the destination volume becomes writable", "To speed it up", "To remove snapshots"], 1,
     "A mirrored destination is read only until the relationship is broken."), minutes=25)


# =========================================================================== advanced 2: maintenance on a port
@world("storage-netapp-move-a-lif-for-maintenance")
def _lif_world(state):
    _cluster(state, _vol("vol_intranet", 100, 30))
    _allow_app_clients(state)


LIFMOVE = _ontap(
    "netapp-move-a-lif-for-maintenance", "advanced", "Replace a network cable without dropping clients",
    "Move the data interface to another port, take the old port down, prove clients still mount and move it back.",
    "A LIF is an address that can move between ports. Clients keep using the address while the port underneath changes.",
    "Keeping your phone number while changing the phone.",
    "Planned network work is safe only if you move traffic first and check before and after.",
    ["port | a physical network socket", "LIF | the address, which can migrate", "home port | where it normally lives", "revert | return it home"],
    "flowchart LR\n  client[\"app01\"] --> lif[\"svm-prod-data\"]\n  lif -. home .-> a[\"e0a\"]\n  lif --> b[\"e0b\"]",
    ["migrate | moves the address | the cable pull is an outage", "port state | admin up or down | you unplug a live port", "revert | restores the layout | the LIF stays off its home"],
    ["Mount fails after port down | network interface show | the LIF was not moved", "Migrate refused | network port show | the destination has no link",
     "LIF stays away | is_home false | revert it"],
    "Check redundancy before the window: if the other port is down too, there is nowhere to go.",
    (see("look", "Where is it now?", "Show the interfaces and ports.", ["network interface show", "network port show"], how="svm-prod-data uses node-01 e0a."),
     task("move", "Move the LIF", "Migrate svm-prod-data to port e0b on node-01.",
          _is(lambda s: _lif(s).get("current_port") == "e0b", "The LIF is not on e0b."),
          ["network interface migrate -vserver svm-prod -lif svm-prod-data -destination-node node-01 -destination-port e0b"],
          ["network interface migrate -lif L -destination-node N -destination-port P"]),
     task("down", "Take the old port down", "Set node-01 e0a down and mount from app01.",
          _is(lambda s: _port(s)["link"] == "down" and _mounted("vol_intranet")(s), "Take e0a down, then mount vol_intranet from app01."),
          ["network port modify -node node-01 -port e0a -up-admin false", "mount-test -host app01 -volume vol_intranet"],
          ["network port modify -node N -port P -up-admin false", "mount-test -host app01 -volume vol_intranet"]),
     task("home", "Put it back", "Bring e0a up and revert the LIF.",
          after(_is(lambda s: _port(s)["link"] == "up" and _lif(s).get("current_port") == "e0a", "The LIF is not back on a working e0a."),
                (r"network\s+interface\s+revert", "network interface revert")),
          ["network port modify -node node-01 -port e0a -up-admin true", "network interface revert -vserver svm-prod -lif svm-prod-data"],
          ["Port up first, then network interface revert -lif ..."])),
    ("What do you do before taking a port down?",
     ["Delete the LIF", "Move the LIFs that use it", "Stop the SVM", "Take a new aggregate"], 1, "Traffic has to have somewhere else to go."))


# =========================================================================== production 1: share access
@world("storage-netapp-lock-down-a-share")
def _share_world(state):
    _cluster(state, _vol("vol_payroll", 100, 20))


def _acl(state):
    share = named(state["cifs_shares"], "payroll")
    return {e["principal"]: e["permission"] for e in share.get("acl", [])} if share else None


SHARE = _ontap(
    "netapp-lock-down-a-share", "production", "Publish a payroll share that not everyone can open",
    "Create a Windows share, grant the payroll team and the auditors, and remove the default Everyone entry.",
    "A share is a name Windows users connect to. Its access list says who may read or change files.",
    "A meeting room with a guest list instead of an open door.",
    "A new share allows Everyone full control. Sensitive data must not stay that way for even a day.",
    ["share | a published path", "ACL | the access list", "Everyone | any authenticated user", "least privilege | only what the job needs"],
    "flowchart LR\n  team[\"LAB\\\\payroll: Change\"] --> share[\"payroll share\"] --> vol[\"vol_payroll\"]\n  audit[\"LAB\\\\auditors: Read\"] --> share",
    ["share | how users reach data | no access at all", "ACL entry | who and how much | wrong people read salaries", "Everyone | the default | open to all"],
    ["Too many can open it | access-control show | remove Everyone", "Team cannot write | permission is Read | give Change",
     "Name not found | domain missing | write DOMAIN\\group"],
    "Grant groups, not people, and have the data owner approve the list.",
    (see("look", "Existing shares", "List shares and volumes.", ["vserver cifs share show", "volume show -volume vol_payroll"], how="No payroll share yet."),
     task("share", "Create the share", "Create share payroll for /vol_payroll on svm-prod.",
          _is(lambda s: _acl(s) is not None, "There is no payroll share."),
          ["vserver cifs share create -vserver svm-prod -share-name payroll -path /vol_payroll"], ["vserver cifs share create -share-name NAME -path /VOLUME"]),
     see("default", "See the default", "Read the new access list.", ["vserver cifs share access-control show"], how="Everyone has Full Control."),
     task("grant", "Grant the two groups", "Give LAB\\payroll Change and LAB\\auditors Read.",
          _is(lambda s: (_acl(s) or {}).get("LAB\\payroll") == "Change" and (_acl(s) or {}).get("LAB\\auditors") == "Read",
              "The two groups do not have the required permissions."),
          ['vserver cifs share access-control create -vserver svm-prod -share payroll -user-or-group "LAB\\payroll" -permission Change',
           'vserver cifs share access-control create -vserver svm-prod -share payroll -user-or-group "LAB\\auditors" -permission Read'],
          ["Quote the group name so the backslash survives.", "-permission Change or Read"]),
     task("close", "Remove Everyone", "Delete the Everyone entry.",
          _is(lambda s: _acl(s) == {"LAB\\payroll": "Change", "LAB\\auditors": "Read"}, "The list should hold only the two groups."),
          ["vserver cifs share access-control delete -vserver svm-prod -share payroll -user-or-group Everyone"],
          ["vserver cifs share access-control delete -user-or-group Everyone"])),
    ("What access does a newly created ONTAP share give?",
     ["None", "Everyone, Full Control", "Administrators only", "Read for the creator"], 1, "So tighten it as part of creating it."))


# =========================================================================== production 2: ransomware
@world("storage-netapp-recover-from-ransomware")
def _ransom_world(state):
    _cluster(state, _vol("vol_projects", 300, 120, arp="enabled", data_state="encrypted"), _vol("vol_contracts", 100, 40))
    _allow_app_clients(state)
    state["snapshots"] = [
        {"name": "Anti_ransomware_backup.1", "volume": "vol_projects", "size_gb": 1.2, "created": "2026-12-30T02:14:00Z",
         "schedule": "arp", "pre_attack": True},
        {"name": "nightly.before", "volume": "vol_projects", "size_gb": 2.0, "created": "2026-12-29T00:10:00Z", "pre_attack": True},
    ]
    state["arp_alerts"] = [{"id": "arp1", "volume": "vol_projects", "time": "2026-12-30T02:14:00Z", "state": "suspected",
                            "snapshot": "Anti_ransomware_backup.1", "mode": "enabled", "detail": "High-entropy write burst detected"}]


RANSOM = _ontap(
    "netapp-recover-from-ransomware", "production", "Recover a volume after a ransomware alert",
    "Read the alert, restore the copy taken when the attack was noticed, record the verdict and protect the neighbour.",
    "ONTAP can watch for sudden encryption. When it sees it, it takes a snapshot and raises an alert.",
    "A smoke detector that also photographs the room the moment it goes off.",
    "The minutes after an alert decide whether you restore an hour of work or lose a month.",
    ["ARP | autonomous ransomware protection", "suspect | an alert nobody has judged yet", "restore | roll back to a snapshot", "clear-suspect | record the verdict"],
    "flowchart LR\n  attack[\"burst of encrypted writes\"] --> arp[\"ARP\"] --> snap[\"protective snapshot\"]\n  arp --> alert\n  snap --> restore",
    ["detection | notices the attack | found days later", "snapshot | the way back | only backups remain", "verdict | tunes and documents | alerts pile up"],
    ["Files unreadable | security anti-ransomware volume show | restore from a copy before the damage", "Restored data still bad | snapshot taken too late | pick an earlier one",
     "Attack repeats | the infected client still writes | cut its access first"],
    "Isolate the infected client before restoring, and keep the evidence for the security team.",
    (see("alert", "Read the evidence", "Check protection state and snapshots.",
         ["security anti-ransomware volume show", "volume snapshot show -volume vol_projects"], how="vol_projects is marked encrypted; an ARP snapshot exists."),
     task("restore", "Restore", "Restore vol_projects from the protective snapshot.",
          _is(lambda s: _volume(s, "vol_projects").get("data_state") == "clean", "vol_projects still holds encrypted data."),
          ["volume snapshot restore -vserver svm-prod -volume vol_projects -snapshot Anti_ransomware_backup.1"],
          ["volume snapshot restore -volume V -snapshot NAME"]),
     task("verdict", "Record the verdict", "This was a real attack. Clear the suspect state accordingly.",
          _is(lambda s: any(a["volume"] == "vol_projects" and a["state"] == "attack_confirmed" for a in s["arp_alerts"]),
              "The alert has not been marked as a real attack."),
          ["security anti-ransomware volume attack clear-suspect -volume vol_projects -is-false-positive false"],
          ["attack clear-suspect takes -is-false-positive true or false."]),
     task("protect", "Protect the neighbour", "Enable anti-ransomware on vol_contracts.",
          _is(lambda s: _volume(s, "vol_contracts").get("arp") == "enabled", "vol_contracts is not protected."),
          ["security anti-ransomware volume enable -volume vol_contracts"], ["security anti-ransomware volume enable -volume NAME"]),
     task("serve", "Prove users are back", "Mount vol_projects from app01.",
          _is(_mounted("vol_projects"), "app01 has not mounted vol_projects."), ["mount-test -host app01 -volume vol_projects"], ["Use mount-test."])),
    ("What comes before restoring after a ransomware alert?",
     ["Deleting snapshots", "Stopping the source of the writes", "Growing the volume", "Turning protection off"], 1,
     "Otherwise the restored data is encrypted again."), minutes=25)


LESSONS = (WALK, LUN, THIN, POLICY, MIRROR, LIFMOVE, SHARE, RANSOM)
ANSWER_ONLY = ()

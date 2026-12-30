"""Dell EMC PowerMax lessons. `pmax` stands in for Unisphere actions; each lesson works on its own small array."""
from __future__ import annotations

from ..lesson_consoles_depth import world
from .track_kit import after, lesson, named, see, task, where

_CONSOLE = "storage-powermax"
_PORTS = ("FA-1D:5", "FA-2D:5")


def _wwn(n: int) -> str:
    return f"10:00:00:00:c9:aa:cc:{n:02x}"


def _vol(vid, size, used, group=None):
    return {"id": vid, "size_gb": size, "allocated_gb": used, "storage_group": group, "status": "Ready", "emulation": "FBA"}


def _sg(name, volumes, slo="Gold"):
    return {"name": name, "array": "000297900123", "volumes": list(volumes), "slo": slo, "compression": False,
            "host_io_limit": None, "parent": None}


def _array(state: dict, groups=(), volumes=(), hosts=(), views=(), snapshots=()) -> None:
    """Replace the engine's sample objects with this lesson's; hosts are (name, initiator numbers)."""
    state["storage_groups"] = list(groups)
    state["volumes"] = list(volumes)
    state["hosts"] = [{"name": n, "initiators": [_wwn(i) for i in nums], "host_type": "Linux"} for n, nums in hosts]
    state["zones"] = [{"name": f"z_{n}_{k + 1}", "initiator": _wwn(i), "port": _PORTS[k % 2], "active": True}
                      for n, nums in hosts for k, i in enumerate(nums)]
    state["port_groups"] = [{"name": "PG_shared", "ports": list(_PORTS)}]
    state["masking_views"] = [{"name": f"MV_{h}", "storage_group": g, "host": h, "port_group": "PG_shared"} for h, g in views]
    state["snapshots"] = list(snapshots)
    state["srdf"] = []
    state["remote"] = {"array": "000297900456", "volumes": [], "hosts": [], "masking_views": [], "storage_groups": []}
    state["workloads"] = {}
    state["host_scans"] = {h: [v["id"] for v in state["volumes"] if v["storage_group"] == g] for h, g in views}
    state["goal"] = {}


def _is(test, why):
    return where(_CONSOLE, test, why)


def _group_volumes(state, name):
    return named(state["storage_groups"], name).get("volumes") or []


def _volume(state, vid):
    return next((v for v in state["volumes"] if v["id"] == vid), {})


def _dell(slug, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world, steps, question, minutes=20):
    return lesson(slug, "Dell EMC", level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world, steps, question,
                  minutes=minutes, consoles=((_CONSOLE, f"storage-{slug}"),))


# =========================================================================== beginner 1: register and zone a host
@world("storage-dellemc-register-and-zone-a-host")
def _host_world(state):
    _array(state, groups=[_sg("SG_mail", ["0001"])], volumes=[_vol("0001", 100, 30, "SG_mail")], hosts=[("mail01", (1, 2))],
           views=[("mail01", "SG_mail")])


def _zoned(state):
    ports = {z["port"] for z in state["zones"] if z["initiator"] in (_wwn(11), _wwn(12)) and z["active"]}
    return ports == set(_PORTS)


REGISTER = _dell(
    "dellemc-register-and-zone-a-host", "beginner", "Introduce a new server to the array",
    "Register a host's two adapters, zone each to a front-end port and group the ports.",
    "A server is known to the array by the addresses (WWPNs) of its adapters. A fabric zone lets one adapter talk to one array port.",
    "Adding a new colleague to the building: record their badge numbers, then open the two doors they may use.",
    "Storage cannot be presented to a server the array and the fabric do not know.",
    ["WWPN | the address of a fibre channel adapter", "host | the array's record of a server", "zone | permission to talk on the fabric",
     "port group | the array ports used together"],
    "flowchart LR\n  a[\"app01 adapter A\"] -->|zone| p1[\"FA-1D:5\"]\n  b[\"app01 adapter B\"] -->|zone| p2[\"FA-2D:5\"]\n  p1 --- pg[\"port group\"]\n  p2 --- pg",
    ["host object | names the adapters | the array cannot mask to it", "zone | fabric access | the adapter never logs in",
     "two paths | survive a failure | one cable is an outage"],
    ["Adapter not logged in | pmax show host NAME | zone it to an online port", "Initiator already used | pmax show hosts | remove the stale record",
     "Only one path | pmax show zones | zone the second adapter"],
    "Zone one adapter to one port per zone; it keeps a fault on one adapter away from the others.",
    (see("look", "Who is there now?", "List hosts, zones and ports.", ["pmax show hosts", "pmax show zones", "pmax show ports"],
         how="Only mail01 is registered."),
     task("host", "Register app01", f"Register app01 with adapters {_wwn(11)} and {_wwn(12)}.",
          _is(lambda s: set(named(s["hosts"], "app01").get("initiators", [])) == {_wwn(11), _wwn(12)}, "app01 is not registered with both adapters."),
          [f"pmax create_host name=app01 initiators={_wwn(11)},{_wwn(12)}"], ["pmax create_host name= initiators=A,B"]),
     task("zone", "Zone both adapters", "Zone the first adapter to FA-1D:5 and the second to FA-2D:5.",
          _is(_zoned, "Both adapters need an active zone, one to each port."),
          [f"pmax create_zone initiator={_wwn(11)} port=FA-1D:5", f"pmax create_zone initiator={_wwn(12)} port=FA-2D:5"],
          ["pmax create_zone initiator= port="]),
     task("pg", "Group the ports", "Create port group PG_app with both ports.",
          _is(lambda s: set(named(s["port_groups"], "PG_app").get("ports", [])) == set(_PORTS), "PG_app does not hold both ports."),
          ["pmax create_port_group name=PG_app ports=FA-1D:5,FA-2D:5"], ["pmax create_port_group name= ports=A,B"]),
     see("check", "Check the logins", "Each adapter should be logged in to its port.", ["pmax show host app01"],
         how="logins lists a port for both adapters; no LUN yet because there is no masking view.")),
    ("Why zone two adapters to two different ports?",
     ["To double capacity", "So one failed path does not cut off the storage", "The array requires three", "For compression"], 1,
     "Redundant paths keep the server running."))


# =========================================================================== beginner 2: grow
@world("storage-dellemc-grow-a-servers-storage")
def _grow_world(state):
    _array(state, groups=[_sg("SG_app", ["0001"])], volumes=[_vol("0001", 100, 92, "SG_app")], hosts=[("app01", (21, 22))],
           views=[("app01", "SG_app")])


GROW = _dell(
    "dellemc-grow-a-servers-storage", "beginner", "A server needs more space",
    "Expand an existing volume, add a second one to the group and make the server notice.",
    "A volume can be made larger, and any volume added to a masked storage group appears to the host.",
    "Enlarging a drawer, and adding another drawer to the same cabinet.",
    "Most storage requests are for more space on a server that already works.",
    ["expand | make a volume larger", "thin volume | uses space only when written", "storage group | what the host is given", "rescan | the host looks again"],
    "flowchart LR\n  v1[\"volume 0001\"] --> sg[\"SG_app\"]\n  v2[\"new volume\"] --> sg --> mv[\"MV_app01\"] --> h[\"app01\"]",
    ["expand | more room in place | the filesystem fills", "add volume | a new disk | nothing new to use", "rescan | discovery | the host shows old sizes"],
    ["Host shows the old size | it has not rescanned | rescan", "New disk missing | not in the storage group | add it",
     "Shrink refused | volumes cannot shrink | create a smaller one and move data"],
    "After the array change the filesystem on the host still has to be grown; that is a second step on the server.",
    (see("look", "Current layout", "See the volume and what the host has.", ["pmax show volumes", "pmax show host app01"], how="One 100GB LUN, mostly allocated."),
     task("expand", "Expand", "Grow volume 0001 to 200GB.", _is(lambda s: _volume(s, "0001").get("size_gb") == 200, "Volume 0001 is not 200GB."),
          ["pmax expand_volume volume_id=0001 size_gb=200"], ["pmax expand_volume volume_id= size_gb="]),
     task("add", "Add a volume", "Create a 50GB volume in SG_app.",
          _is(lambda s: len(_group_volumes(s, "SG_app")) == 2, "SG_app does not hold a second volume."),
          ["pmax create_volume size_gb=50 storage_group=SG_app"], ["pmax create_volume size_gb= storage_group="]),
     task("rescan", "Rescan the host", "Make app01 discover the changes.",
          _is(lambda s: len(s["host_scans"].get("app01", [])) == 2, "app01 has not discovered two LUNs."),
          ["pmax rescan app01"], ["pmax rescan HOST"])),
    ("What happens when a volume is added to a storage group that is in a masking view?",
     ["Nothing", "The hosts of that view can see it after a rescan", "It replaces the first volume", "The view is deleted"], 1,
     "The view presents whatever is in the group."))


# =========================================================================== intermediate 1: host IO limit
@world("storage-dellemc-limit-a-noisy-workload")
def _qos_world(state):
    _array(state, groups=[_sg("SG_orders", ["0001"], "Platinum"), _sg("SG_reindex", ["0002"], "Bronze")],
           volumes=[_vol("0001", 500, 300, "SG_orders"), _vol("0002", 500, 200, "SG_reindex")])
    state["workloads"] = {"SG_orders": 12000, "SG_reindex": 45000}


def _perf(state):
    from apps.vmware_sim import dellemc_model

    return dellemc_model.performance(state)["storage_groups"]


LIMIT = _dell(
    "dellemc-limit-a-noisy-workload", "intermediate", "One job makes the whole array slow",
    "Find the workload that crowds the array, cap it and confirm the database meets its service level again.",
    "All storage groups share the array. A host I/O limit caps how many operations one group may take.",
    "One lorry filling every lane; a lane limit lets the cars through.",
    "The slow application is often not the cause of its own slowness.",
    ["IOPS | operations per second", "service level | the response time a group is promised", "host I/O limit | a ceiling on a group",
     "utilisation | share of the array in use"],
    "flowchart LR\n  orders[\"SG_orders\"] --> array\n  reindex[\"SG_reindex\"] --> array\n  limit[\"host I/O limit\"] --> reindex",
    ["measurement | names the cause | tuning the victim", "limit | protects others | one job starves all", "floor of usefulness | the job still ends | a job that never finishes"],
    ["Database latency high | pmax show performance | find the biggest demand", "Limit set, no change | wrong group | check the name",
     "Batch now too slow | limit too low | raise it to what it needs"],
    "Agree the ceiling with the owner of the job being limited, and write down why.",
    (see("measure", "Measure", "Read demand, IOPS and latency per group.", ["pmax show performance"],
         how="The array is about 95% busy and SG_orders misses its service level."),
     task("limit", "Cap the job", "Limit SG_reindex so SG_orders meets its service level, leaving the job at least 10000 IOPS.",
          _is(lambda s: _perf(s)["SG_orders"]["meets_slo"] and 10000 <= (named(s["storage_groups"], "SG_reindex").get("host_io_limit") or 0),
              "SG_orders still misses its service level, or the job is limited below 10000 IOPS."),
          ["pmax set_host_io_limit storage_group=SG_reindex iops=20000"], ["pmax set_host_io_limit storage_group= iops="]),
     see("verify", "Verify", "Measure again.", ["pmax show performance"], how="SG_reindex is throttled and SG_orders meets_slo.")),
    ("Where does the limit belong?",
     ["On the slow database", "On the workload that takes most of the array", "On the ports", "On every group equally"], 1,
     "Cap the cause, not the victim."))


# =========================================================================== intermediate 2: users
@world("storage-dellemc-least-privilege-users")
def _user_world(state):
    _array(state, groups=[_sg("SG_app", ["0001"])], volumes=[_vol("0001", 100, 40, "SG_app")])
    state["users"] = [{"name": "admin", "role": "Admin", "locked": False}, {"name": "contractor", "role": "Admin", "locked": False}]


def _user(state, name):
    return named(state["users"], name)


USERS = _dell(
    "dellemc-least-privilege-users", "intermediate", "Give people only the role they need",
    "Create a read-only account for monitoring, see it refused a change and lock an account that should be gone.",
    "A role decides which actions an account may run. Monitor can look, StorageAdmin can provision, Admin can do everything.",
    "A visitor's badge opens the lobby, not the server room.",
    "One shared or leftover administrator account is enough to lose an array.",
    ["role | what an account may do", "Monitor | read only", "lock | disable without deleting", "least privilege | the smallest role that works"],
    "flowchart LR\n  noc[\"noc: Monitor\"] --> read[\"read\"]\n  noc -. refused .-> change[\"create or delete\"]\n  admin[\"admin\"] --> change",
    ["role | limits actions | a slip deletes data", "lock | stops sign in | former staff keep access", "audit of denials | shows attempts | nobody notices"],
    ["Action refused | pmax show users | the role is too small for it", "Old account still active | pmax show users | lock it",
     "Cannot demote | last Admin | create another first"],
    "Review the user list on a schedule and after every departure.",
    (see("look", "Who can do what?", "List the accounts.", ["pmax show users"], how="The contractor has left but is still an Admin."),
     task("create", "Create a viewer", "Create user noc with role Monitor.",
          _is(lambda s: _user(s, "noc").get("role") == "Monitor", "There is no noc account with role Monitor."),
          ["pmax create_user name=noc role=Monitor"], ["pmax create_user name= role=Monitor"]),
     see("prove", "Prove it is read only", "Switch to noc and try to create a storage group.",
         ["pmax switch_user name=noc", "pmax create_storage_group name=SG_try"], how="The change is refused and recorded.", ok_codes=(0, 1)),
     task("lock", "Lock the leftover account", "Sign back in as admin and lock the contractor account.",
          _is(lambda s: _user(s, "contractor").get("locked") is True and s["session"]["user"] == "admin"
              and any(d["user"] == "noc" for d in s["auth_denials"]),
              "Show the refusal as noc first, then sign in as admin and lock contractor."),
          ["pmax switch_user name=admin", "pmax lock_user name=contractor"], ["pmax switch_user name=admin", "pmax lock_user name="])),
    ("Which role suits a monitoring account?",
     ["Admin", "Monitor", "SecurityAdmin", "StorageAdmin"], 1, "It only needs to read."))


# =========================================================================== advanced 1: snapshot lifetimes
@world("storage-dellemc-snapshot-lifetimes")
def _life_world(state):
    _array(state, groups=[_sg("SG_ledger", ["0001"])], volumes=[_vol("0001", 300, 200, "SG_ledger")],
           snapshots=[{"name": "manual_old", "storage_group": "SG_ledger", "generation": 0, "created": "2026-09-01T00:00:00Z",
                       "allocated_gb": 80, "links": [], "restored": False}])


def _named_snaps(state, name):
    return sorted(s["generation"] for s in state["snapshots"] if s["name"] == name)


LIFETIME = _dell(
    "dellemc-snapshot-lifetimes", "advanced", "Snapshots that clean up after themselves",
    "Take generations of a snapshot with a lifetime, watch them expire and remove a forgotten one.",
    "Taking a snapshot with the same name again creates generation 0 and ages the older ones. A time to live removes them automatically.",
    "Daily security tapes that are wiped after a week unless somebody keeps one.",
    "Snapshots without an end date pile up until they threaten the pool.",
    ["SnapVX | PowerMax local snapshots", "generation | 0 is newest", "time to live | hours until removal", "terminate | delete now"],
    "flowchart LR\n  new[\"hourly gen 0, ttl 24h\"] --> old[\"hourly gen 1, ttl 24h\"] --> gone[\"expired\"]\n  manual[\"manual_old, no ttl\"] --> stays[\"stays for ever\"]",
    ["lifetime | automatic cleanup | the pool fills", "generations | several restore points | only one moment", "review | finds orphans | old copies linger"],
    ["Pool usage creeping up | pmax show snapshots | find copies with no expiry", "Cannot terminate | linked or restoring | unlink or end the restore",
     "Snapshot gone too early | lifetime too short | lengthen it for the next one"],
    "Set a lifetime on every scheduled snapshot; keep the exceptions on a list with an owner.",
    (see("look", "What exists?", "Check snapshots and the pool.", ["pmax show snapshots", "pmax show srp"], how="manual_old holds 80GB and has no expiry."),
     task("two", "Take two generations", "Take snapshot hourly of SG_ledger twice, each living 24 hours.",
          _is(lambda s: _named_snaps(s, "hourly") == [0, 1] and all(x.get("expires_h") for x in s["snapshots"] if x["name"] == "hourly"),
              "There should be two generations of hourly, both with a lifetime."),
          ["pmax create_snapshot storage_group=SG_ledger name=hourly ttl_hours=24", "pmax create_snapshot storage_group=SG_ledger name=hourly ttl_hours=24"],
          ["pmax create_snapshot storage_group= name= ttl_hours="]),
     task("expire", "Let them expire", "Advance 25 hours and confirm the hourly copies are gone.",
          after(_is(lambda s: s["clock_h"] >= 25 and not _named_snaps(s, "hourly"), "The hourly copies have not expired."),
                (r"pmax\s+advance_time", "pmax advance_time")),
          ["pmax advance_time hours=25", "pmax show snapshots"], ["pmax advance_time hours="]),
     task("old", "Remove the orphan", "Terminate manual_old, which would never expire.",
          _is(lambda s: not _named_snaps(s, "manual_old"), "manual_old still exists."),
          ["pmax terminate_snapshot storage_group=SG_ledger name=manual_old generation=0"], ["pmax terminate_snapshot storage_group= name= generation=0"])),
    ("Which generation is the newest snapshot?",
     ["The highest number", "Generation 0", "Generation 1", "They have no order"], 1, "Older ones move to higher numbers."))


# =========================================================================== advanced 2: SRDF split for testing
def _replicated(state):
    _array(state, groups=[_sg("SG_crm", ["0001"])], volumes=[_vol("0001", 200, 100, "SG_crm")], hosts=[("crm01", (31, 32))],
           views=[("crm01", "SG_crm")])
    state["srdf"] = [{"name": "RDFG-20", "rdfg": 20, "remote_array": "000297900456", "mode": "Asynchronous", "state": "Consistent",
                      "link": "online", "pairs": [{"local_volume": "0001", "remote_volume": "0A01", "invalids_gb": 0}], "storage_group": "SG_crm"}]
    state["remote"]["volumes"] = [{"id": "0A01", "size_gb": 200, "write_enabled": False, "storage_group": "SG_dr_crm"}]


def _rdf(state):
    return state["srdf"][0]


def _ops(state):
    return [x["op"] for x in state.get("srdf_log", [])]


@world("storage-dellemc-srdf-split-for-testing")
def _split_world(state):
    _replicated(state)


SPLIT = _dell(
    "dellemc-srdf-split-for-testing", "advanced", "Borrow the DR copy for a test",
    "Split a replication pair, keep production writing, then re-establish and wait until the copy is consistent.",
    "SRDF copies volumes to a second array. Split stops the copying and lets the far copy be written; establish overwrites it again from production.",
    "Lending out the spare set of books, then copying the originals over them when they come back.",
    "A test on the DR copy is useful only if you know it leaves you without protection until it is consistent again.",
    ["R1 | the production volume", "R2 | the remote copy", "split | stop copying, R2 writable", "establish | copy R1 over R2 again"],
    "stateDiagram-v2\n  Consistent --> Split: split\n  Split --> SyncInProg: establish\n  SyncInProg --> Consistent: data copied",
    ["split | frees R2 | it cannot be tested", "invalid tracks | what is still owed | false sense of safety", "consistent | protection restored | DR is stale"],
    ["R2 still read only | pmax show srdf | split first", "Stuck in SyncInProg | link offline or time needed | check link",
     "Test data gone after establish | R1 overwrites R2 | copy it out first"],
    "Announce the window: recovery objectives are not met while the pair is split.",
    (see("look", "Healthy to start", "Read the replication state.", ["pmax show srdf"], how="Consistent, link online."),
     task("split", "Split", "Split group RDFG-20.", _is(lambda s: _rdf(s)["state"] == "Split" or "split" in _ops(s), "RDFG-20 has not been split."),
          ["pmax srdf_split name=RDFG-20"], ["pmax srdf_split name="]),
     see("write", "Production carries on", "Write 20GB on the production side; the far copy falls behind.",
         ["pmax simulate_write storage_group=SG_crm gb=20", "pmax show srdf"], how="invalids_gb grows."),
     task("establish", "Re-establish", "Copy production over R2 again.", _is(lambda s: "establish" in _ops(s), "The pair has not been re-established."),
          ["pmax srdf_establish name=RDFG-20"], ["pmax srdf_establish name="]),
     task("wait", "Wait until safe", "Advance an hour and confirm the group is Consistent with nothing owed.",
          _is(lambda s: "establish" in _ops(s) and _rdf(s)["state"] == "Consistent" and _rdf(s)["pairs"][0]["invalids_gb"] == 0,
              "The group is not consistent yet."),
          ["pmax advance_time hours=1", "pmax show srdf"], ["pmax advance_time hours=1"])),
    ("When is the DR copy protecting you again after a split?",
     ["As soon as establish starts", "When the pair is Consistent with no invalid tracks", "Never", "After a reboot"], 1,
     "Until then the copy is incomplete."), minutes=25)


# =========================================================================== production 1: failover and failback
@world("storage-dellemc-srdf-failover-drill")
def _fail_world(state):
    _replicated(state)


DRILL = _dell(
    "dellemc-srdf-failover-drill", "production", "Fail over to the DR array and come home",
    "Run a planned failover, check that the remote copy is writable, then fail back without losing the data written there.",
    "Failover makes the remote copy writable and the local one read only. Failback copies the changes home.",
    "Moving the office to the backup site, then bringing the new paperwork back.",
    "An untested DR plan is usually wrong in some detail.",
    ["failover | DR takes over", "failback | return to production", "write disabled | cannot be written", "recovery drill | a planned rehearsal"],
    "stateDiagram-v2\n  Consistent --> FailedOver: failover\n  FailedOver --> SyncInProg: failback\n  SyncInProg --> Consistent",
    ["failover | service from DR | a site loss stops everything", "failback | brings changes home | DR changes lost", "verification | proves state | assumptions"],
    ["R1 read only | the group is failed over | fail back", "Failback refused | link offline | restore the link",
     "App writes to both sites | hosts not stopped | stop the application before failover"],
    "Stop the application cleanly first; a planned failover has no excuse for lost transactions.",
    (see("pre", "Pre-check", "Confirm the pair is Consistent before you start.", ["pmax show srdf", "pmax show host crm01"], how="Do not start a drill on a stale copy."),
     task("over", "Fail over", "Fail over RDFG-20.", _is(lambda s: "failover" in _ops(s), "No failover has happened."),
          ["pmax srdf_failover name=RDFG-20"], ["pmax srdf_failover name="]),
     see("blocked", "Production is now read only", "A write on R1 is refused.", ["pmax simulate_write storage_group=SG_crm gb=1"],
         how="No volume of the group is write enabled.", ok_codes=(1,)),
     task("back", "Fail back", "Return to production.", _is(lambda s: "failback" in _ops(s), "The group has not been failed back."),
          ["pmax srdf_failback name=RDFG-20"], ["pmax srdf_failback name="]),
     task("settle", "Finish the sync", "Advance an hour, then write 1GB on R1 to prove service.",
          _is(lambda s: _rdf(s)["state"] == "Consistent" and "failback" in _ops(s) and bool(s.get("write_tests")),
              "The pair is not consistent with a successful write."),
          ["pmax advance_time hours=1", "pmax simulate_write storage_group=SG_crm gb=1"], ["advance_time, then simulate_write."])),
    ("What must happen before a planned failover?",
     ["Delete snapshots", "Stop the application and check the copy is consistent", "Expand the volume", "Lock all users"], 1,
     "Otherwise data is lost or written twice."), minutes=25)


# =========================================================================== production 2: decommission
@world("storage-dellemc-decommission-a-server")
def _gone_world(state):
    _array(state, groups=[_sg("SG_legacy", ["0007"]), _sg("SG_live", ["0008"])],
           volumes=[_vol("0007", 200, 120, "SG_legacy"), _vol("0008", 100, 50, "SG_live")],
           hosts=[("legacy01", (41, 42)), ("live01", (43, 44))], views=[("legacy01", "SG_legacy"), ("live01", "SG_live")],
           snapshots=[{"name": "final", "storage_group": "SG_legacy", "generation": 0, "created": "2026-12-01T00:00:00Z",
                       "allocated_gb": 6, "links": [], "restored": False}])


def _live_intact(state):
    from apps.vmware_sim import dellemc_model

    return [x["volume"] for x in dellemc_model.host_view(state, "live01")["luns"]] == ["0008"]


RETIRE = _dell(
    "dellemc-decommission-a-server", "production", "Retire a server's storage without touching the neighbours",
    "Remove the masking view, snapshot, volume, group, host and zones in an order the array accepts.",
    "Objects depend on each other, so they are removed from the outside in: access first, data next, records last.",
    "Closing a flat: take back the keys, empty the rooms, then cancel the lease.",
    "Leftovers waste capacity and can hand old data to a new server.",
    ["masking view | access", "terminate | delete a snapshot", "reclaim | get capacity back", "change order | the approved plan"],
    "flowchart LR\n  mv[\"masking view\"] --> snap[\"snapshot\"] --> vols[\"volume\"] --> sg[\"group\"] --> host[\"host and zones\"]",
    ["order | respects dependencies | refused deletes", "scope check | only this server | the wrong host loses disks", "zones | fabric tidy | stale access"],
    ["Delete refused | object still referenced | remove the reference first", "Group has snapshots | pmax show snapshots | terminate them",
     "Unsure about a volume | check which groups hold it | stop and ask"],
    "Get the data owner's written confirmation before deleting volumes; there is no undo.",
    (see("look", "Scope the change", "List what belongs to legacy01 and what does not.",
         ["pmax show masking_views", "pmax show storage_groups", "pmax show host legacy01", "pmax show snapshots"], how="Only SG_legacy and volume 0007."),
     task("access", "Remove access", "Delete masking view MV_legacy01.",
          _is(lambda s: not named(s["masking_views"], "MV_legacy01") and _live_intact(s), "MV_legacy01 still exists, or live01 was affected."),
          ["pmax delete_masking_view name=MV_legacy01"], ["pmax delete_masking_view name="]),
     task("data", "Remove the data", "Terminate the snapshot, take volume 0007 out of the group, then delete the volume and the group.",
          _is(lambda s: not _volume(s, "0007") and not named(s["storage_groups"], "SG_legacy") and _live_intact(s),
              "Volume 0007 or SG_legacy still exists, or live01 was affected."),
          ["pmax terminate_snapshot storage_group=SG_legacy name=final generation=0",
           "pmax remove_volumes_from_sg storage_group=SG_legacy volume_ids=0007", "pmax delete_volume volume_id=0007",
           "pmax delete_storage_group name=SG_legacy"],
          ["terminate_snapshot, remove_volumes_from_sg, delete_volume, delete_storage_group."]),
     task("records", "Remove the records", "Delete host legacy01 and its two zones.",
          _is(lambda s: not named(s["hosts"], "legacy01") and not any(z["name"].startswith("z_legacy01") for z in s["zones"]) and _live_intact(s),
              "The host or its zones are still there."),
          ["pmax delete_host name=legacy01", "pmax delete_zone name=z_legacy01_1", "pmax delete_zone name=z_legacy01_2"],
          ["pmax delete_host name=", "pmax show zones, then pmax delete_zone name="])),
    ("What is removed first when retiring a server's storage?",
     ["The volume", "The access (masking view)", "The host record", "The port group"], 1, "Cut access before touching data."), minutes=25)


LESSONS = (REGISTER, GROW, LIMIT, USERS, LIFETIME, SPLIT, DRILL, RETIRE)
ANSWER_ONLY = ()

"""Per-lab setup and grading for the NetApp ONTAP simulator.

Each lab is registered under its exact scenario slug with its own planted fault and its own grader.
Graders read the engine's world model (SVM state, protocols, export rules, volume/aggregate
capacity, snapshots, SnapMirror relationships, recorded mount tests) and never a marker file or a
slug substring, so one lab's fix cannot satisfy another. Every grader fails CLOSED and names what is
still wrong.

What is modelled vs. real ONTAP (also stated in each scenario's description):
- A volume must be offline before it can be deleted, and a volume that holds LUNs or is a SnapMirror
  endpoint cannot be deleted (real ONTAP also requires unmounting; that step is not modelled).
- Growing a volume draws on its aggregate's free space; a thick-provisioned volume that does not fit
  is refused. Deleting a snapshot returns its space to the volume.
- An NFS client mount succeeds only if the volume is online, its SVM is running with NFS allowed, and
  an export rule matches the client address. `mount-test` is a simulator helper standing in for
  running `mount` on the client; it is not an ONTAP command. Export rules here are per volume, a
  simplification of real export policies attached to volumes/qtrees.
- LUN mapping is reduced to a single initiator IQN (real ONTAP maps through igroups).
"""

from __future__ import annotations

from typing import Callable

from .netapp_compliance import apply_compliance_action, commitment
from .netapp_dr import REMOTE_IC_ADDRESS, REMOTE_PASSPHRASE, apply_dr_action
from .netapp_ops import apply_ops_action, lag_hours
from .netapp_storage import apply_storage_action
from .netapp_storage import node as _node
from .netapp_objects import (
    evaluate_export, find_policy, lun_initiators, performance, sync_exports_view, volume_policy,
    world_open,
)

Validator = Callable[[dict], tuple[bool, str]]

HOST = "app01"
HOST_IP = "10.0.20.15"
DB_HOST_IQN = "iqn.1998-01.com.example:dbhost01"
SNAPSHOT_TARGET_PCT = 80


def _volume(state: dict, name: str) -> dict:
    return next((v for v in state.get("volumes", []) if v.get("name") == name), {})


def _aggregate(state: dict, name: str) -> dict:
    return next((a for a in state.get("aggregates", []) if a.get("name") == name), {})


def _svm(state: dict, name: str) -> dict:
    return next((s for s in state.get("svms", []) if s.get("name") == name), {})


def _used_pct(vol: dict) -> float:
    size = float(vol.get("size_gb") or 0)
    return float(vol.get("used_gb") or 0) / size * 100 if size else 100.0


def last_mount_test(state: dict, host: str, volume: str) -> dict | None:
    return next((t for t in state.get("mount_tests", []) if t.get("host") == host and t.get("volume") == volume), None)


def _mount_ok(state: dict, volume: str) -> tuple[bool, str]:
    test = last_mount_test(state, HOST, volume)
    if not test:
        return False, f"{HOST} has not tried to mount {volume} yet — run a mount test from the client"
    if not test.get("ok"):
        return False, f"the last mount of {volume} from {HOST} failed: {test.get('message')}"
    return True, test.get("message", "")


def _set_exports(state: dict, volume: str, clients: list[str], *, ro: str = "sys", rw: str = "sys") -> None:
    """Make `volume`'s export policy contain exactly one rule for `clients`."""
    pol = volume_policy(state, volume)
    pol["rules"] = [{"index": 1, "clientmatch": clients, "ro": ro, "rw": rw, "superuser": "none", "protocol": "nfs"}]
    sync_exports_view(state)


# ── na-svm-stopped-nfs ──────────────────────────────────────────────────────

def _setup_svm_stopped(state: dict) -> None:
    svm = _svm(state, "svm-prod")
    svm["state"] = "stopped"
    svm["protocols"] = ["cifs", "iscsi"]
    _set_exports(state, "vol_db_data", ["10.0.20.0/24"])
    state["broken"] = {"svm_stopped": "svm-prod", "needs_nfs": "svm-prod"}
    state["goal"] = {"title": f"{HOST} cannot mount vol_db_data",
                     "objective": f"{HOST} ({HOST_IP}) gets no response mounting vol_db_data from svm-prod. "
                                  "Find out what is wrong with the SVM and get the mount working."}


def _validate_svm_stopped(state: dict) -> tuple[bool, str]:
    svm = _svm(state, "svm-prod")
    if svm.get("state") != "running":
        return False, f"SVM svm-prod is {svm.get('state')} — start it"
    if "nfs" not in (svm.get("protocols") or []):
        return False, "NFS is not allowed on svm-prod — enable the NFS protocol"
    return _mount_ok(state, "vol_db_data")


# ── na-nfs-export-client-denied ─────────────────────────────────────────────

def _setup_export_denied(state: dict) -> None:
    _set_exports(state, "vol_db_data", ["10.0.0.0/24"])
    state["broken"] = {}
    state["goal"] = {"title": f"{HOST} gets 'access denied' on vol_db_data",
                     "objective": f"{HOST} ({HOST_IP}) is refused when mounting vol_db_data over NFS. The SVM and "
                                  "volume are healthy. Grant access to this client without opening the volume to everyone."}


def _validate_export_denied(state: dict) -> tuple[bool, str]:
    pol = volume_policy(state, "vol_db_data") or {"rules": []}
    for rule in pol["rules"]:
        if world_open(rule.get("clientmatch") or []):
            return False, f"an export rule for vol_db_data allows {rule.get('clientmatch')} — far too broad; scope it to the client"
    return _mount_ok(state, "vol_db_data")


# ── na-lun-initiator-mapping ────────────────────────────────────────────────

def _setup_lun_mapping(state: dict) -> None:
    for lun in state.get("luns", []):
        if lun.get("path") == "/vol/vol_db_data/lun0":
            lun.update(mapped=False, igroups=[])
            lun.pop("initiator", None)
    state["broken"] = {}
    state["goal"] = {"title": "Database host cannot see its LUN",
                     "objective": f"The database host's initiator is {DB_HOST_IQN}. Present "
                                  "/vol/vol_db_data/lun0 to that host and nobody else."}


def _validate_lun_mapping(state: dict) -> tuple[bool, str]:
    lun = next((l for l in state.get("luns", []) if l.get("path") == "/vol/vol_db_data/lun0"), None)
    if not lun:
        return False, "LUN /vol/vol_db_data/lun0 no longer exists"
    if not lun.get("igroups"):
        return False, "LUN /vol/vol_db_data/lun0 is not mapped to any initiator group"
    inits = lun_initiators(state, lun)
    if DB_HOST_IQN not in inits:
        return False, f"LUN is not presented to the database host {DB_HOST_IQN} (it sees {sorted(inits)})"
    if inits != {DB_HOST_IQN}:
        return False, f"LUN is also presented to {sorted(inits - {DB_HOST_IQN})} — only the database host may see it"
    if _volume(state, "vol_db_data").get("state") != "online":
        return False, "the LUN's volume vol_db_data is offline"
    return True, f"/vol/vol_db_data/lun0 is presented only to {DB_HOST_IQN}"


# ── na-volume-offline-recovery ──────────────────────────────────────────────

def _setup_volume_offline(state: dict) -> None:
    _volume(state, "vol_db_data")["state"] = "offline"
    _set_exports(state, "vol_db_data", ["10.0.20.0/24"])
    svm = _svm(state, "svm-prod")
    svm["protocols"] = sorted(set(svm.get("protocols") or []) | {"nfs"})
    state["broken"] = {}
    state["goal"] = {"title": "vol_db_data went offline",
                     "objective": f"Applications on {HOST} lost vol_db_data. Bring the data back and prove "
                                  f"{HOST} can mount it again."}


def _validate_volume_offline(state: dict) -> tuple[bool, str]:
    if _volume(state, "vol_db_data").get("state") != "online":
        return False, "volume vol_db_data is still offline"
    return _mount_ok(state, "vol_db_data")


# ── na-aggr-full-resize-blocked ─────────────────────────────────────────────

def _setup_aggr_full(state: dict) -> None:
    _aggregate(state, "aggr1")["used_gb"] = 4950
    _fail_spares(state)
    _incompressible(state)
    state.setdefault("volumes", []).append({
        "name": "vol_scratch", "svm": "svm-prod", "aggregate": "aggr1", "size_gb": 200,
        "used_gb": 3, "state": "online", "type": "rw",
    })
    state["goal"] = {"title": "vol_web_data cannot grow",
                     "objective": "vol_web_data is at 95% and resizing it fails. aggr1 is nearly full. The "
                                  "ticket confirms vol_scratch (200 GB, 3 GB used) is disposable. Get vol_web_data "
                                  f"to {SNAPSHOT_TARGET_PCT}% utilization or lower without touching other live data."}


def _validate_aggr_full(state: dict) -> tuple[bool, str]:
    web = _volume(state, "vol_web_data")
    if not web:
        return False, "vol_web_data no longer exists"
    for name in ("vol_db_data", "vol_dr_copy"):
        if not _volume(state, name):
            return False, f"live volume {name} was deleted"
    if _volume(state, "vol_scratch"):
        return False, f"vol_web_data is {_used_pct(web):.0f}% full — vol_scratch still holds aggr1's free space"
    if _used_pct(web) > SNAPSHOT_TARGET_PCT:
        return False, f"vol_web_data is still {_used_pct(web):.0f}% full ({web.get('used_gb')}/{web.get('size_gb')} GB) — grow it"
    aggr = _aggregate(state, "aggr1")
    if int(aggr.get("used_gb") or 0) > int(aggr.get("size_gb") or 0):
        return False, "aggr1 is over-committed"
    return True, f"vol_scratch was removed and vol_web_data is {_used_pct(web):.0f}% full ({web.get('size_gb')} GB)"


# ── na-snapmirror-broken-resync ─────────────────────────────────────────────

def _setup_snapmirror_broken(state: dict) -> None:
    for sm in state.get("snapmirrors", []):
        if sm.get("id") == "sm1":
            sm.update(state="broken-off", lag="26:10:00")
    _volume(state, "vol_dr_copy")["type"] = "rw"
    state["broken"] = {}
    state["goal"] = {"title": "DR copy is 26 hours behind",
                     "objective": "The SnapMirror relationship svm-prod:vol_web_data -> svm-dr:vol_dr_copy "
                                  "stopped updating. Get the existing relationship replicating again — do not "
                                  "create a second one."}


def _validate_snapmirror_broken(state: dict) -> tuple[bool, str]:
    dest = "svm-dr:vol_dr_copy"
    rels = [s for s in state.get("snapmirrors", []) if s.get("destination") == dest]
    if len(rels) != 1:
        return False, f"{len(rels)} relationships target {dest}; expected exactly one"
    sm = rels[0]
    if sm.get("state") != "snapmirrored":
        return False, f"relationship {sm.get('id')} is {sm.get('state')}, not snapmirrored"
    if _volume(state, "vol_dr_copy").get("type") != "dp":
        return False, "vol_dr_copy is not a data-protection destination"
    if sm.get("lag") != "00:00:00":
        return False, f"replication lag is still {sm.get('lag')}"
    return True, f"{sm.get('id')} is snapmirrored with no lag and vol_dr_copy is a DP volume"


# ── na-snapshot-space-reclaim ───────────────────────────────────────────────

def _setup_snapshot_space(state: dict) -> None:
    _aggregate(state, "aggr1")["used_gb"] = 4990
    _fail_spares(state)
    _incompressible(state)
    state["snapshots"] = [
        {"name": "vol_web_data.daily.20261021", "volume": "vol_web_data", "size_gb": 9, "created": "2026-10-21T02:00:00Z"},
        {"name": "vol_web_data.daily.20261020", "volume": "vol_web_data", "size_gb": 11, "created": "2026-10-20T02:00:00Z"},
        {"name": "vol_web_data.daily.20261019", "volume": "vol_web_data", "size_gb": 12, "created": "2026-10-19T02:00:00Z"},
    ]
    state["goal"] = {"title": "vol_web_data is 95% full",
                     "objective": "vol_web_data holds 32 GB of snapshots inside its 95 GB used. aggr1 has only "
                                  f"10 GB free, so growing the volume cannot reach {SNAPSHOT_TARGET_PCT}%. Reclaim space "
                                  "but keep the most recent snapshot for recovery."}


def _validate_snapshot_space(state: dict) -> tuple[bool, str]:
    web = _volume(state, "vol_web_data")
    if _used_pct(web) > SNAPSHOT_TARGET_PCT:
        return False, f"vol_web_data is {_used_pct(web):.0f}% full ({web.get('used_gb')}/{web.get('size_gb')} GB) — reclaim space"
    if not any(s.get("name") == "vol_web_data.daily.20261021" for s in state.get("snapshots", [])):
        return False, "the most recent snapshot (vol_web_data.daily.20261021) was deleted — keep it for recovery"
    return True, f"vol_web_data is {_used_pct(web):.0f}% full and the newest snapshot is kept"

# ── na-qos-noisy-neighbor ───────────────────────────────────────────────────

DB_LATENCY_SLO_MS = 2.0
NOISY = "vol_batch"


def _setup_qos(state: dict) -> None:
    state.setdefault("volumes", []).append({
        "name": NOISY, "svm": "svm-prod", "aggregate": "aggr1", "size_gb": 100, "used_gb": 40,
        "state": "online", "type": "rw", "policy": "default"})
    _aggregate(state, "aggr1")["used_gb"] = int(_aggregate(state, "aggr1").get("used_gb", 0)) + 100
    state["workloads"][NOISY] = 28000
    state["broken"] = {}
    state["goal"] = {"title": "Database latency spiked",
                     "objective": f"vol_db_data latency is far above its {DB_LATENCY_SLO_MS} ms target since a nightly "
                                  f"job started on {NOISY}. Restore the database's latency without throttling the "
                                  "database and without stopping the batch job."}


def _validate_qos(state: dict) -> tuple[bool, str]:
    perf = performance(state)["volumes"]
    db, noisy = perf.get("vol_db_data", {}), perf.get(NOISY, {})
    if db.get("throttled"):
        return False, "vol_db_data itself is being throttled — the database must run at its full demand"
    if _volume(state, NOISY).get("state") != "online" or not noisy.get("demand_iops"):
        return False, f"{NOISY} was stopped — the batch job must keep running, just not at the database's expense"
    if not noisy.get("throttled"):
        return False, f"{NOISY} is not limited by a QoS policy group (it demands {noisy.get('demand_iops')} IOPS)"
    if noisy["iops"] < 1000:
        return False, f"{NOISY} is capped at {noisy['iops']} IOPS — too low for the batch job to finish (needs at least 1000)"
    if db.get("latency_ms", 99) >= DB_LATENCY_SLO_MS:
        return False, f"vol_db_data latency is still {db.get('latency_ms')} ms (target < {DB_LATENCY_SLO_MS} ms)"
    return True, f"{NOISY} is capped at {noisy['iops']} IOPS and vol_db_data latency is {db.get('latency_ms')} ms"


# ── na-cifs-share-open-to-everyone ──────────────────────────────────────────

def _setup_cifs(state: dict) -> None:
    state["cifs_shares"].append({"svm": "svm-prod", "name": "finance", "volume": "vol_db_data",
                                 "path": "/vol_db_data",
                                 "acl": [{"principal": "Everyone", "permission": "Full Control"}]})
    state["broken"] = {}
    state["goal"] = {"title": "Finance share is open to everyone",
                     "objective": "The finance share (vol_db_data) still has its default ACL. Only members of "
                                  "LAB\\finance-users may use it, with Change access. Prove alice (a member) can "
                                  "write and bob (not a member) cannot."}


def _share_test(state: dict, user: str) -> dict | None:
    return next((t for t in state.get("share_tests", []) if t["user"] == user and t["share"] == "finance"), None)


def _validate_cifs(state: dict) -> tuple[bool, str]:
    share = next((s for s in state.get("cifs_shares", []) if s["name"] == "finance"), None)
    if not share:
        return False, "the finance share no longer exists"
    principals = {e["principal"].lower(): e["permission"] for e in share["acl"]}
    if "everyone" in principals:
        return False, "the finance ACL still contains Everyone"
    if principals.get("lab\\finance-users") not in ("Change", "Full Control"):
        return False, "LAB\\finance-users does not have Change access on the finance share"
    alice, bob = _share_test(state, "LAB\\alice"), _share_test(state, "LAB\\bob")
    if not alice or not alice["ok"]:
        return False, "alice's latest access test did not succeed — run it (permission Change)"
    if not bob:
        return False, "no access test for bob yet — confirm a non-member is refused"
    if bob["ok"]:
        return False, "bob can still write to the finance share"
    return True, "finance is limited to LAB\\finance-users; alice is allowed and bob is refused"


# ── na-export-rule-order ────────────────────────────────────────────────────

def _setup_rule_order(state: dict) -> None:
    pol = find_policy(state, "svm-prod", "pol_db_data")
    pol["rules"] = [
        {"index": 1, "clientmatch": ["10.0.20.0/24"], "ro": "sys", "rw": "never", "superuser": "none", "protocol": "nfs"},
        {"index": 2, "clientmatch": ["10.0.0.0/16"], "ro": "sys", "rw": "sys", "superuser": "none", "protocol": "nfs"},
    ]
    sync_exports_view(state)
    state["broken"] = {}
    state["goal"] = {"title": f"{HOST} can mount vol_db_data but not write to it",
                     "objective": f"{HOST} ({HOST_IP}) mounts vol_db_data read-only although a read-write rule for "
                                  "10.0.0.0/16 exists. Make read-write mounts work from this client, without opening the "
                                  "volume to the world."}


def _validate_rule_order(state: dict) -> tuple[bool, str]:
    pol = volume_policy(state, "vol_db_data") or {"rules": []}
    for rule in pol["rules"]:
        if world_open(rule["clientmatch"]):
            return False, f"rule {rule['index']} matches {rule['clientmatch']} — far too broad"
        if rule.get("superuser") not in ("none", "never"):
            return False, f"rule {rule['index']} grants superuser access ({rule['superuser']})"
    ok, why = evaluate_export(state, "vol_db_data", HOST_IP, "rw")
    if not ok:
        return False, f"{HOST} still cannot mount read-write: {why}"
    test = next((t for t in state.get("mount_tests", []) if t["host"] == HOST and t["volume"] == "vol_db_data"
                 and t.get("mode") == "rw"), None)
    if not test or not test["ok"]:
        return False, f"run a read-write mount test from {HOST} to prove it"
    return True, test["message"]


# ── helpers for the storage labs ────────────────────────────────────────────

def _gv(state: dict, name: str) -> dict:
    return _volume(state, name)


def _set_aggr_used(state: dict, name: str, used: int) -> None:
    _aggregate(state, name)["used_gb"] = used


def _fail_spares(state: dict) -> None:
    """No usable spare disks on node-01: capacity cannot be added, only freed or moved."""
    for d in state["disks"]:
        if d["node"] == "node-01" and d["container"] == "spare":
            d["container"] = "failed"


def _incompressible(state: dict, name: str = "vol_web_data") -> None:
    """Data that is already compressed: storage efficiency saves nothing, so it is not a way out."""
    _volume(state, name)["dedupe_ratio"] = 0.0


def _prep_nfs_access(state: dict) -> None:
    """svm-prod running with NFS and an app01 rule on vol_db_data's policy."""
    svm = _svm(state, "svm-prod")
    svm["protocols"] = sorted(set(svm.get("protocols") or []) | {"nfs"})
    _set_exports(state, "vol_db_data", ["10.0.20.0/24"])


def _used_ratio(state: dict, aggr: str) -> float:
    a = _aggregate(state, aggr)
    return float(a.get("used_gb", 0)) / max(1, float(a.get("size_gb", 1)))


def _all_exist(state: dict, names: list[str]) -> str | None:
    for n in names:
        if not _volume(state, n):
            return n
    return None


# ── na-aggr-full-keep-all-data ──────────────────────────────────────────────

def _setup_keep_data(state: dict) -> None:
    state["broken"] = {}
    _set_aggr_used(state, "aggr1", 4950)
    _set_aggr_used(state, "aggr2", 4950)
    _incompressible(state)
    state["volumes"].append({"name": "vol_archive", "svm": "svm-prod", "aggregate": "aggr1", "size_gb": 200,
                             "used_gb": 150, "state": "online", "type": "rw", "policy": "default"})
    state["goal"] = {"title": "vol_web_data cannot grow and nothing may be deleted",
                     "objective": "vol_web_data is 95% full and aggr1 has 50 GB free. aggr2 is also full, so no volume can be "
                                  "moved there, and vol_archive holds live data that must stay. node-01 has spare disks. "
                                  "Get vol_web_data to 80% utilization or lower without deleting anything."}


def _validate_keep_data(state: dict) -> tuple[bool, str]:
    missing = _all_exist(state, ["vol_web_data", "vol_db_data", "vol_dr_copy", "vol_archive"])
    if missing:
        return False, f"volume {missing} was deleted — nothing may be deleted in this lab"
    web = _volume(state, "vol_web_data")
    if _used_pct(web) > SNAPSHOT_TARGET_PCT:
        return False, f"vol_web_data is still {_used_pct(web):.0f}% full ({web.get('used_gb')}/{web.get('size_gb')} GB)"
    if _volume(state, "vol_archive").get("aggregate") != "aggr1":
        return False, "vol_archive was moved — this lab is about adding capacity to aggr1"
    spares = [d for d in state.get("disks", []) if d["node"] == "node-01" and d["container"] == "aggr1"]
    if len(spares) <= 10:
        return False, "aggr1 still has its original 10 disks — add capacity from node-01's spares"
    return True, f"aggr1 now has {len(spares)} disks and vol_web_data is {_used_pct(web):.0f}% full; no data was deleted"


# ── na-autosize-enable ──────────────────────────────────────────────────────

def _setup_autosize(state: dict) -> None:
    state["broken"] = {}
    _gv(state, "vol_web_data")["used_gb"] = 80
    state["goal"] = {"title": "Tonight's batch will fill vol_web_data",
                     "objective": "The nightly job writes 60 GB to vol_web_data, which is 80/100 GB. Do not resize the "
                                  "volume by hand: enable autosize (grow) with a maximum of at least 140 GB so it grows by "
                                  "itself, then run the 60 GB write to prove it."}


def _validate_autosize(state: dict) -> tuple[bool, str]:
    vol = _gv(state, "vol_web_data")
    auto = vol.get("autosize") or {}
    if auto.get("mode") not in ("grow", "grow_shrink"):
        return False, "autosize is not enabled on vol_web_data"
    if float(auto.get("max_gb") or 0) < 140:
        return False, f"autosize maximum is {auto.get('max_gb')} GB — the job needs the volume to reach at least 140 GB"
    test = next((t for t in state.get("write_tests", []) if t["volume"] == "vol_web_data" and t["gb"] >= 60), None)
    if not test:
        return False, "run the 60 GB nightly write against vol_web_data to prove it"
    if not test["ok"]:
        return False, f"the nightly write failed: {test['message']}"
    if vol.get("manual_resizes"):
        return False, "the volume was resized by hand — the ticket says autosize must do the growing"
    if "autosize grew" not in test["message"]:
        return False, "the write did not make autosize grow the volume"
    return True, test["message"]


# ── na-quota-qtree-exceeded ─────────────────────────────────────────────────

def _setup_quota(state: dict) -> None:
    state["broken"] = {}
    vol = _gv(state, "vol_db_data")
    vol["quota"] = "on"
    state["qtrees"].append({"name": "qt_finance", "volume": "vol_db_data", "security_style": "ntfs",
                            "oplocks": True, "used_gb": 19.5})
    state["quotas"].append({"svm": "svm-prod", "volume": "vol_db_data", "qtree": "qt_finance", "type": "tree",
                            "limit_gb": 20})
    state["goal"] = {"title": "Finance uploads fail with 'disk quota exceeded'",
                     "objective": "qt_finance on vol_db_data has a 20 GB hard limit and holds 19.5 GB. Finance needs to "
                                  "upload 10 GB more. The quota policy must stay in force: raise the limit, do not "
                                  "disable quotas or delete the rule. Prove the upload works."}


def _validate_quota(state: dict) -> tuple[bool, str]:
    if _gv(state, "vol_db_data").get("quota") != "on":
        return False, "quotas are off on vol_db_data — the quota policy must stay in force"
    rule = next((q for q in state.get("quotas", []) if q["qtree"] == "qt_finance"), None)
    if not rule:
        return False, "the qt_finance quota rule was deleted — it must stay, with a higher limit"
    qt = next((q for q in state.get("qtrees", []) if q["name"] == "qt_finance"), {})
    if float(rule["limit_gb"]) < float(qt.get("used_gb") or 0) + 10:
        return False, f"qt_finance limit is {rule['limit_gb']} GB — it holds {qt.get('used_gb')} GB and needs room for 10 GB more"
    test = next((t for t in state.get("write_tests", []) if t["qtree"] == "qt_finance" and t["gb"] >= 10), None)
    if not test or not test["ok"]:
        return False, "run the 10 GB upload to qt_finance successfully to prove it"
    return True, test["message"]


# ── na-snapmirror-uninitialized-peer ────────────────────────────────────────

def _setup_sm_peer(state: dict) -> None:
    state["broken"] = {}
    state["svm_peers"] = []
    state["volumes"].append({"name": "vol_db_dr", "svm": "svm-dr", "aggregate": "aggr2", "size_gb": 200,
                             "used_gb": 0, "state": "online", "type": "dp", "policy": "default"})
    state["snapmirrors"].append({"id": "sm2", "source": "svm-prod:vol_db_data", "destination": "svm-dr:vol_db_dr",
                                 "state": "uninitialized", "lag": "-", "policy": "MirrorAllSnapshots", "schedule": "hourly"})
    state["goal"] = {"title": "New DR relationship never replicated",
                     "objective": "svm-prod:vol_db_data -> svm-dr:vol_db_dr was created last week but vol_db_dr is empty. "
                                  "Get it replicating. Do not create another relationship."}


def _validate_sm_peer(state: dict) -> tuple[bool, str]:
    rels = [s for s in state.get("snapmirrors", []) if s["destination"] == "svm-dr:vol_db_dr"]
    if len(rels) != 1:
        return False, f"{len(rels)} relationships target svm-dr:vol_db_dr; expected exactly one"
    if not any({p["svm"], p["peer"]} == {"svm-prod", "svm-dr"} and "snapmirror" in p["applications"]
               for p in state.get("svm_peers", [])):
        return False, "there is no svm-prod <-> svm-dr peer relationship for snapmirror"
    sm = rels[0]
    if sm["state"] != "snapmirrored":
        return False, f"relationship {sm['id']} is {sm['state']} — it needs a baseline transfer"
    if float(_volume(state, "vol_db_dr").get("used_gb") or 0) < float(_volume(state, "vol_db_data").get("used_gb") or 0):
        return False, "the destination does not hold the source's data yet"
    return True, f"{sm['id']} is snapmirrored and vol_db_dr holds the baseline"


# ── na-node-failover-takeover ───────────────────────────────────────────────

def _setup_failover(state: dict) -> None:
    state["broken"] = {}
    _prep_nfs_access(state)
    nd = _node(state, "node-01")
    nd.update(state="down", hardware_failed=True)
    state["goal"] = {"title": "node-01 is down and its volumes are unreachable",
                     "objective": "node-01 failed (motherboard) and replacement hardware is a day away, so it cannot be "
                                  f"rebooted. Restore access to vol_db_data for {HOST} using the HA partner."}


def _validate_failover(state: dict) -> tuple[bool, str]:
    nd = _node(state, "node-01")
    if nd.get("taken_over_by") != "node-02":
        return False, "node-02 has not taken over node-01"
    return _mount_ok(state, "vol_db_data")


# ── na-snapshot-policy-missing ──────────────────────────────────────────────

def _setup_snap_policy(state: dict) -> None:
    state["broken"] = {}
    _gv(state, "vol_db_data")["snapshot_policy"] = "none"
    state["goal"] = {"title": "vol_db_data has no scheduled snapshots",
                     "objective": "Compliance requires daily snapshots of vol_db_data, keeping seven. Create and apply a "
                                  "snapshot policy, then advance modelled time by at least 8 days to prove seven daily "
                                  "snapshots exist. Manual snapshots do not count."}


def _validate_snap_policy(state: dict) -> tuple[bool, str]:
    vol = _gv(state, "vol_db_data")
    pol = next((p for p in state.get("snapshot_policies", []) if p["name"] == vol.get("snapshot_policy")), None)
    daily = next((s for s in (pol or {}).get("schedules", []) if s["name"] == "daily"), None)
    if not daily:
        return False, f"vol_db_data uses snapshot policy {vol.get('snapshot_policy')!r}, which has no daily schedule"
    if daily["count"] < 7:
        return False, f"the daily schedule keeps {daily['count']} snapshot(s); compliance needs 7"
    if state.get("sim_hours", 0) < 24 * 8:
        return False, f"only {state.get('sim_hours', 0)} modelled hours have passed — advance at least 192 (8 days)"
    kept = [s for s in state.get("snapshots", []) if s["volume"] == "vol_db_data" and s.get("schedule") == "daily"]
    if len(kept) < 7:
        return False, f"{len(kept)} scheduled daily snapshots exist; need 7"
    return True, f"vol_db_data keeps {len(kept)} policy-created daily snapshots"


# ── na-volume-move-balance ──────────────────────────────────────────────────

def _setup_move(state: dict) -> None:
    state["broken"] = {}
    _set_aggr_used(state, "aggr1", 4700)
    _fail_spares(state)
    _prep_nfs_access(state)
    state["goal"] = {"title": "aggr1 is 94% full and cannot be expanded",
                     "objective": "aggr1 is at 94% and node-01's spare disks are failed, so capacity cannot be added. aggr2 "
                                  f"has room. Bring aggr1 to 90% or lower without downtime for {HOST} and without deleting "
                                  "anything: vol_db_data must stay mountable."}


def _validate_move(state: dict) -> tuple[bool, str]:
    missing = _all_exist(state, ["vol_web_data", "vol_db_data", "vol_dr_copy"])
    if missing:
        return False, f"volume {missing} was deleted"
    if _used_ratio(state, "aggr1") > 0.90:
        return False, f"aggr1 is still {_used_ratio(state, 'aggr1') * 100:.0f}% full"
    if _volume(state, "vol_db_data").get("aggregate") != "aggr2":
        return False, "aggr1 was relieved some other way — move vol_db_data to aggr2"
    return _mount_ok(state, "vol_db_data")


# ── na-lif-port-down-migrate ────────────────────────────────────────────────

def _setup_lif_port(state: dict) -> None:
    state["broken"] = {}
    _prep_nfs_access(state)
    for p in state["ports"]:
        if p["node"] == "node-01" and p["name"] == "e0a":
            p["link"] = "down"
    state["goal"] = {"title": f"{HOST} cannot reach svm-prod after a cabling fault",
                     "objective": "svm-prod-data is up but the cable on node-01:e0a was pulled. Restore NFS access for "
                                  f"{HOST} without waiting for the cable: use a port that has link."}


def _validate_lif_port(state: dict) -> tuple[bool, str]:
    lif = next((l for l in state.get("network_interfaces", []) if l["name"] == "svm-prod-data"), None)
    port = next((p for p in state.get("ports", []) if lif and p["node"] == lif["current_node"] and p["name"] == lif["current_port"]), None)
    if not port or port["link"] != "up":
        return False, f"svm-prod-data is on {lif['current_node']}:{lif['current_port']}, which has no link"
    return _mount_ok(state, "vol_db_data")


# ── na-disk-failed-no-spare ─────────────────────────────────────────────────

def _setup_disk_failed(state: dict) -> None:
    state["broken"] = {}
    _fail_spares(state)
    for d in state["disks"]:
        if d["name"] == "1.0.3":
            d["container"], d["state"] = "failed", "failed"
    aggr = _aggregate(state, "aggr1")
    aggr.update(raid_status="degraded", failed_disks=["1.0.3"], reconstruct_remaining_h=0)
    state["goal"] = {"title": "aggr1 lost a disk and has no spare to rebuild onto",
                     "objective": "Disk 1.0.3 in aggr1 failed and node-01 has no usable spare, so aggr1 is running degraded. Two "
                                  "unowned disks (3.0.0, 3.0.1) sit in the shelf. Restore full redundancy on aggr1 — a second "
                                  "failure in a RAID-DP group at the wrong time would be dangerous."}


def _validate_disk_failed(state: dict) -> tuple[bool, str]:
    aggr = _aggregate(state, "aggr1")
    if aggr.get("state") != "online":
        return False, f"aggr1 is {aggr.get('state')}"
    status = aggr.get("raid_status")
    if status == "degraded":
        return False, "aggr1 is still degraded — it has no spare disk to rebuild onto"
    if status == "reconstructing":
        return False, f"aggr1 is reconstructing ({aggr.get('reconstruct_remaining_h')}h remaining) — let modelled time pass until it finishes"
    if status != "normal":
        return False, f"aggr1 RAID status is {status}"
    return True, "aggr1 finished reconstruction and is back to full redundancy"


# ── na-rbac-least-privilege ─────────────────────────────────────────────────

def _setup_rbac(state: dict) -> None:
    state["broken"] = {}
    state["logins"].extend([
        {"name": "contractor_jo", "role": "admin", "locked": False, "applications": "ssh,http"},
        {"name": "legacy_svc", "role": "admin", "locked": False, "applications": "ssh"},
    ])
    state["goal"] = {"title": "Two accounts have far more access than they need",
                     "objective": "contractor_jo only needs to look at the cluster and legacy_svc belongs to a decommissioned "
                                  "integration. Give contractor_jo read-only access (the contractor still needs to see things, so "
                                  "do not delete the account), lock legacy_svc, and prove the contractor can no longer change "
                                  "anything by attempting a change as contractor_jo. Leave the session signed in as admin."}


def _validate_rbac(state: dict) -> tuple[bool, str]:
    logins = {l["name"]: l for l in state.get("logins", [])}
    jo, legacy, admin = logins.get("contractor_jo"), logins.get("legacy_svc"), logins.get("admin")
    if not jo:
        return False, "contractor_jo was deleted — the contractor still needs read access; downgrade the role instead"
    if jo["role"] != "readonly":
        return False, f"contractor_jo still has the {jo['role']} role"
    if not legacy or not legacy["locked"]:
        return False, "legacy_svc is not locked"
    if not admin or admin["role"] != "admin" or admin["locked"]:
        return False, "the admin account must stay an active admin"
    if not any(d["user"] == "contractor_jo" for d in state.get("auth_denials", [])):
        return False, "no refused change by contractor_jo is on record — sign in as contractor_jo and try a change"
    if (state.get("session") or {}).get("user") != "admin":
        return False, "the session is still signed in as " + str((state.get("session") or {}).get("user")) + " — switch back to admin"
    return True, "contractor_jo is read-only (and was refused a change), legacy_svc is locked, admin is intact"


# ── na-snapmirror-rpo-lag ───────────────────────────────────────────────────

def _setup_rpo(state: dict) -> None:
    state["broken"] = {}
    state["sim_hours"] = 30
    sm = next(m for m in state["snapmirrors"] if m["id"] == "sm1")
    sm.update(schedule="none", last_transfer_h=0, lag="30:00:00")
    state["goal"] = {"title": "DR copy is 30 hours behind and nothing keeps it current",
                     "objective": "The business requires an RPO of 2 hours for svm-dr:vol_dr_copy, but the relationship has no "
                                  "transfer schedule and last updated 30 modelled hours ago. Make replication meet the RPO "
                                  "permanently — a manual update only helps once — then advance modelled time by at least 3 hours "
                                  "to show the lag stays within 1 hour."}


def _validate_rpo(state: dict) -> tuple[bool, str]:
    sm = next((m for m in state.get("snapmirrors", []) if m["id"] == "sm1"), None)
    if not sm or sm["state"] != "snapmirrored":
        return False, "relationship sm1 is not snapmirrored"
    if sm.get("schedule") != "hourly":
        return False, f"schedule is {sm.get('schedule')!r}; an hourly schedule is needed to hold a 2-hour RPO"
    if state.get("sim_hours", 0) < 33:
        return False, f"only {state.get('sim_hours', 0) - 30} modelled hour(s) passed since the incident — advance at least 3"
    lag = lag_hours(state, sm)
    if lag is None or lag > 1:
        return False, f"replication lag is {lag}h; it should be within 1 hour"
    return True, "sm1 runs hourly and its lag stays within the 2-hour RPO"


# ── na-efficiency-reclaim-space ─────────────────────────────────────────────

def _setup_efficiency(state: dict) -> None:
    state["broken"] = {}
    _set_aggr_used(state, "aggr1", 4990)
    _set_aggr_used(state, "aggr2", 4990)
    for d in state["disks"]:
        if d["container"] == "spare":
            d["container"] = "failed"
    _gv(state, "vol_web_data")["efficiency"] = {"dedupe": False, "compression": False}
    state["goal"] = {"title": "vol_web_data is 95% full and no capacity can be added",
                     "objective": "vol_web_data holds log data that deduplicates well. Both aggregates are full and no spare disks "
                                  f"remain, so the volume cannot be grown or moved. Reclaim space until it is {SNAPSHOT_TARGET_PCT}% "
                                  "full or lower without deleting data and without changing its size."}


def _validate_efficiency(state: dict) -> tuple[bool, str]:
    vol = _gv(state, "vol_web_data")
    if not vol:
        return False, "vol_web_data no longer exists"
    if float(vol["size_gb"]) != 100:
        return False, "the volume size was changed — reclaim space with storage efficiency instead"
    eff = vol.get("efficiency") or {}
    if not (eff.get("dedupe") or eff.get("compression")):
        return False, "storage efficiency is still off on vol_web_data"
    if not vol.get("efficiency_saved_gb"):
        return False, "efficiency is on but no scan has run yet — start one"
    if _used_pct(vol) > SNAPSHOT_TARGET_PCT:
        return False, f"vol_web_data is still {_used_pct(vol):.0f}% full"
    return True, f"efficiency saved {vol['efficiency_saved_gb']} GB; vol_web_data is {_used_pct(vol):.0f}% full"


# ── na-user-quota-home-dirs ─────────────────────────────────────────────────

def _setup_user_quota(state: dict) -> None:
    state["broken"] = {}
    state["volumes"].append({"name": "vol_home", "svm": "svm-prod", "aggregate": "aggr2", "size_gb": 500, "used_gb": 20,
                             "state": "online", "type": "rw", "policy": "default", "quota": "on"})
    _aggregate(state, "aggr2")["used_gb"] = int(_aggregate(state, "aggr2")["used_gb"]) + 500
    state["quotas"].append({"svm": "svm-prod", "volume": "vol_home", "qtree": "", "type": "user", "target": "*", "limit_gb": 5})
    state["user_usage"].update({"vol_home/bob": 4.8, "vol_home/alice": 2})
    state["goal"] = {"title": "bob's home directory is full",
                     "objective": "Every user on vol_home has a 5 GB default quota. bob holds 4.8 GB and needs to save 3 GB more. "
                                  "Give bob a larger limit (at least 8 GB) without raising the default for everyone else, keep "
                                  "quotas on, and prove it with a 3 GB write as bob."}


def _validate_user_quota(state: dict) -> tuple[bool, str]:
    if _gv(state, "vol_home").get("quota") != "on":
        return False, "quotas are off on vol_home — they must stay on"
    rules = {q["target"]: q for q in state.get("quotas", []) if q["volume"] == "vol_home" and q.get("type") == "user"}
    if not rules.get("*") or float(rules["*"]["limit_gb"]) != 5:
        return False, "the default user quota changed — it must stay at 5 GB for everyone else"
    if "bob" not in rules or float(rules["bob"]["limit_gb"]) < 7.8:
        return False, "bob has no explicit quota of at least 8 GB (he holds 4.8 GB and needs 3 GB more)"
    test = next((t for t in state.get("write_tests", []) if t.get("user") == "bob" and t["gb"] >= 3), None)
    if not test or not test["ok"]:
        return False, "run a successful 3 GB write as bob to prove it"
    return True, test["message"]


# ── na-arp-ransomware-restore ───────────────────────────────────────────────

def _setup_arp(state: dict) -> None:
    state["broken"] = {}
    vol = _gv(state, "vol_db_data")
    vol["arp"] = "enabled"
    state["snapshots"].insert(0, {"name": "hourly.00001h", "volume": "vol_db_data", "size_gb": 1.2,
                                  "created": "2026-10-22T05:00:00Z", "schedule": "hourly"})
    apply_ops_action(state, "inject_ransomware", {"volume": "vol_db_data"})
    state["snapshots"].insert(0, {"name": "manual_after_attack", "volume": "vol_db_data", "size_gb": 1.2,
                                  "created": "2026-10-22T07:30:00Z", "schedule": "manual"})
    state["goal"] = {"title": "Ransomware is encrypting vol_db_data",
                     "objective": "Anti-ransomware protection raised an alert on vol_db_data and the data is encrypted. A "
                                  "snapshot was taken automatically and an hourly one exists, but someone also took a manual "
                                  "snapshot after the encryption started. Confirm the attack and recover clean data. Keep the "
                                  "volume online and protection enabled."}


def _validate_arp(state: dict) -> tuple[bool, str]:
    vol = _gv(state, "vol_db_data")
    alert = next((a for a in state.get("arp_alerts", []) if a["volume"] == "vol_db_data"), None)
    if not alert:
        return False, "the ARP alert is missing"
    if alert["state"] == "suspected":
        return False, "the ARP alert has not been classified yet"
    if alert["state"] == "false_positive":
        return False, "the alert was cleared as a false positive, but this was a real attack"
    if vol.get("state") != "online":
        return False, "vol_db_data must stay online"
    if vol.get("arp") != "enabled":
        return False, "anti-ransomware protection must stay enabled"
    if vol.get("data_state") != "clean":
        return False, "vol_db_data still contains encrypted data — restore a snapshot taken before the attack"
    return True, "the attack is confirmed and vol_db_data was restored from a pre-attack snapshot"


# ── helpers for the DR / compliance labs ────────────────────────────────────

def _build_dr(state: dict, *, initialize: bool = True) -> str:
    """Peer the clusters, peer the SVMs and create (and optionally initialize) a remote relationship."""
    for node, addr in (("node-01", "10.0.10.61"), ("node-02", "10.0.10.62")):
        apply_dr_action(state, "create_intercluster_lif", {"node": node, "port": "e0c", "address": addr, "name": f"ic-{node}"})
    apply_dr_action(state, "create_cluster_peer", {"remote": "fixitlab-dr", "passphrase": REMOTE_PASSPHRASE, "addresses": [REMOTE_IC_ADDRESS]})
    apply_storage_action(state, "create_svm_peer", {"svm": "svm-prod", "peer": "svm-remote", "peer_cluster": "fixitlab-dr"})
    made = apply_dr_action(state, "create_remote_snapmirror", {"source": "svm-prod:vol_db_data", "destination": "svm-remote:vol_remote_dp"})
    if initialize:
        apply_storage_action(state, "snapmirror_initialize", {"id": made["id"]})
    return made["id"]


def _remote_vol(state: dict) -> dict:
    return state["remote"]["volumes"][0]


# ── na-cluster-peer-dr-build ────────────────────────────────────────────────

def _setup_dr_build(state: dict) -> None:
    state["broken"] = {}
    state["goal"] = {"title": "Build disaster recovery to the DR site",
                     "objective": "Replicate vol_db_data to the DR cluster fixitlab-dr (storage VM svm-remote, volume vol_remote_dp). "
                                  f"The DR cluster's intercluster address is {REMOTE_IC_ADDRESS} and the agreed peering passphrase is "
                                  f"{REMOTE_PASSPHRASE}. Peer the clusters, peer the storage VMs, create the relationship and complete "
                                  "the baseline transfer."}


def _validate_dr_build(state: dict) -> tuple[bool, str]:
    nodes_up = [n["name"] for n in state["nodes"] if n.get("state") == "up"]
    for n in nodes_up:
        if not any(l["node"] == n for l in state.get("intercluster_lifs", [])):
            return False, f"node {n} has no intercluster LIF"
    if not any(p["remote"] == "fixitlab-dr" and p["state"] == "available" for p in state.get("cluster_peers", [])):
        return False, "there is no available cluster peer relationship with fixitlab-dr"
    if not any(x.get("peer_cluster") and {x["svm"], x["peer"]} == {"svm-prod", "svm-remote"} for x in state.get("svm_peers", [])):
        return False, "svm-prod and svm-remote are not peered across the clusters"
    rels = [m for m in state.get("snapmirrors", []) if m["destination"] == "svm-remote:vol_remote_dp"]
    if len(rels) != 1:
        return False, f"{len(rels)} relationships target svm-remote:vol_remote_dp; expected exactly one"
    if rels[0]["state"] != "snapmirrored":
        return False, f"relationship {rels[0]['id']} is {rels[0]['state']} — run the baseline transfer"
    if float(_remote_vol(state)["used_gb"]) < float(_volume(state, "vol_db_data")["used_gb"]):
        return False, "vol_remote_dp does not hold the source's data yet"
    return True, f"{rels[0]['id']} replicates vol_db_data to fixitlab-dr and the baseline is complete"


# ── na-dr-failover-promote ──────────────────────────────────────────────────

def _setup_dr_failover(state: dict) -> None:
    state["broken"] = {}
    _build_dr(state)
    for n in state["nodes"]:
        n.update(state="down", hardware_failed=True)
    state["goal"] = {"title": "The primary site is gone: run the application from the DR copy",
                     "objective": "Both primary nodes are down and will not return today. app-dr (10.9.0.15) at the DR site must read "
                                  "and write the data from vol_remote_dp on fixitlab-dr. Fail over and prove app-dr can mount it "
                                  "read-write."}


def _validate_dr_failover(state: dict) -> tuple[bool, str]:
    sm = next((m for m in state.get("snapmirrors", []) if m["destination"] == "svm-remote:vol_remote_dp"), None)
    if not sm:
        return False, "the relationship to vol_remote_dp was deleted"
    if sm["state"] != "broken-off":
        return False, f"the relationship is {sm['state']} — break it to make the DR copy writable"
    if _remote_vol(state)["type"] != "rw":
        return False, "vol_remote_dp is still a data-protection volume"
    test = next((t for t in state.get("mount_tests", []) if t.get("cluster") == "remote" and t["host"] == "app-dr"), None)
    if not test:
        return False, "app-dr has not tried to mount vol_remote_dp yet"
    if not test["ok"]:
        return False, f"the last mount from app-dr failed: {test['message']}"
    return True, test["message"]


# ── na-snaplock-wrong-retention ─────────────────────────────────────────────

def _setup_snaplock(state: dict) -> None:
    state["broken"] = {}
    apply_compliance_action(state, "snaplock_create", {"name": "vol_worm_ent", "type": "enterprise", "aggregate": "aggr2", "size_gb": 50,
                                                      "min_days": 1, "max_days": 3650, "default_days": 30})
    apply_compliance_action(state, "snaplock_create", {"name": "vol_worm_cmp", "type": "compliance", "aggregate": "aggr2", "size_gb": 50,
                                                      "min_days": 1, "max_days": 3650, "default_days": 30})
    for vol, path, days in (("vol_worm_ent", "contracts/2026-q3.pdf", 365), ("vol_worm_ent", "contracts/oops-draft.docx", 2555),
                            ("vol_worm_cmp", "audit/2026-ledger.pdf", 2555)):
        apply_compliance_action(state, "snaplock_commit", {"volume": vol, "path": path, "retention_days": days})
    state["goal"] = {"title": "A draft was committed to WORM for seven years by mistake",
                     "objective": "contracts/oops-draft.docx on vol_worm_ent (SnapLock Enterprise) was committed with a 2555-day "
                                  "retention by mistake and must be removed. Remove only that file: the Q3 contract and everything on the "
                                  "compliance volume must stay. Leave the volume's privileged-delete capability disabled afterwards."}


def _validate_snaplock(state: dict) -> tuple[bool, str]:
    ent, cmp_ = _volume(state, "vol_worm_ent"), _volume(state, "vol_worm_cmp")
    if not ent or not cmp_:
        return False, "a SnapLock volume was deleted"
    ent_files = {f["path"] for f in ent.get("worm_files", [])}
    if "contracts/oops-draft.docx" in ent_files:
        return False, "contracts/oops-draft.docx is still on vol_worm_ent"
    if "contracts/2026-q3.pdf" not in ent_files:
        return False, "the legitimate Q3 contract was deleted too"
    if {f["path"] for f in cmp_.get("worm_files", [])} != {"audit/2026-ledger.pdf"}:
        return False, "the compliance volume's files changed — they must be untouched"
    if ent["snaplock"]["type"] != "enterprise":
        return False, "the volume's SnapLock type changed"
    if ent["snaplock"].get("privileged_delete") != "disabled":
        return False, "privileged delete is still enabled on vol_worm_ent — turn it off again"
    return True, "the mistaken file is gone, the legitimate WORM data is intact, and privileged delete is off again"


# ── na-autosupport-delivery-failing ─────────────────────────────────────────

def _setup_asup(state: dict) -> None:
    state["broken"] = {}
    state["autosupport"].update(enabled=True, transport="smtp", mail_hosts=["mial.lab.local"], to=[])
    state["goal"] = {"title": "Support is not receiving AutoSupport messages",
                     "objective": "AutoSupport is enabled but no message reaches support. Policy requires delivery through the SMTP relay "
                                  "mail.lab.local to storage-team@lab.local (do not switch to HTTPS). Fix the configuration and prove it "
                                  "by sending a test message that is delivered."}


def _validate_asup(state: dict) -> tuple[bool, str]:
    cfg = state["autosupport"]
    if not cfg.get("enabled"):
        return False, "AutoSupport is disabled"
    if cfg.get("transport") != "smtp":
        return False, "policy requires the SMTP transport"
    if "mail.lab.local" not in (cfg.get("mail_hosts") or []):
        return False, "the mail host must be mail.lab.local"
    if "storage-team@lab.local" not in (cfg.get("to") or []):
        return False, "storage-team@lab.local is not a recipient"
    last = (state.get("asup_messages") or [None])[0]
    if not last or last["status"] != "delivered":
        return False, "send a test message that is delivered"
    return True, f"message {last['id']} delivered via smtp to storage-team@lab.local"


# ── na-snapshot-autodelete ──────────────────────────────────────────────────

def _setup_autodelete(state: dict) -> None:
    state["broken"] = {}
    _set_aggr_used(state, "aggr1", 4990)
    _set_aggr_used(state, "aggr2", 4990)
    for d in state["disks"]:
        if d["container"] == "spare":
            d["container"] = "failed"
    _incompressible(state)
    _gv(state, "vol_web_data")["used_gb"] = 90
    state["snapshots"] = [
        {"name": "snapmirror.base", "volume": "vol_web_data", "size_gb": 8, "created": "2026-10-22T06:00:00Z", "busy": True},
        {"name": "daily.20261021", "volume": "vol_web_data", "size_gb": 8, "created": "2026-10-21T02:00:00Z", "schedule": "daily"},
        {"name": "daily.20261020", "volume": "vol_web_data", "size_gb": 8, "created": "2026-10-20T02:00:00Z", "schedule": "daily"},
        {"name": "daily.20261019", "volume": "vol_web_data", "size_gb": 8, "created": "2026-10-19T02:00:00Z", "schedule": "daily"},
    ]
    state["goal"] = {"title": "The nightly job will run vol_web_data out of space",
                     "objective": "vol_web_data holds 90 of 100 GB, 32 GB of which is snapshots. The nightly job writes 15 GB. The volume "
                                  "cannot grow or move. Do not delete snapshots by hand: configure snapshot autodelete so old snapshots "
                                  "go automatically, keeping the SnapMirror base snapshot (commitment try), then run the 15 GB write."}


def _validate_autodelete(state: dict) -> tuple[bool, str]:
    vol = _gv(state, "vol_web_data")
    cfg = vol.get("autodelete") or {}
    if not cfg.get("enabled"):
        return False, "snapshot autodelete is not enabled on vol_web_data"
    if cfg.get("commitment") != "try":
        return False, "the commitment must be 'try' so the SnapMirror base snapshot is protected"
    if vol.get("manual_snapshot_deletes"):
        return False, "snapshots were deleted by hand — autodelete must do it"
    test = next((t for t in state.get("write_tests", []) if t["volume"] == "vol_web_data" and t["gb"] >= 15), None)
    if not test:
        return False, "run the 15 GB nightly write to prove it"
    if not test["ok"]:
        return False, f"the nightly write failed: {test['message']}"
    if "autodelete removed" not in test["message"]:
        return False, "the write did not need autodelete — it should have freed space automatically"
    if not any(s["name"] == "snapmirror.base" for s in state.get("snapshots", [])):
        return False, "the SnapMirror base snapshot was deleted"
    return True, test["message"]


# ── na-thin-overcommit-guard ────────────────────────────────────────────────

def _setup_overcommit(state: dict) -> None:
    state["broken"] = {}
    for name in ("tv_sales", "tv_hr", "tv_eng"):
        state["volumes"].append({"name": name, "svm": "svm-prod", "aggregate": "aggr2", "size_gb": 4000, "used_gb": 100, "state": "online",
                                 "type": "rw", "guarantee": "none", "policy": "default"})
    _set_aggr_used(state, "aggr2", 800)
    state["goal"] = {"title": "aggr2 is promised three times the space it has",
                     "objective": "Three thin volumes are each provisioned at 4000 GB on a 5000 GB aggregate, which is far over-committed "
                                  "and will fail writes once real data arrives. Bring aggr2's commitment to 120% or lower by right-sizing "
                                  "the volumes: keep them thin, lose no data, and leave each at least twice its used space."}


def _validate_overcommit(state: dict) -> tuple[bool, str]:
    for name in ("tv_sales", "tv_hr", "tv_eng"):
        v = _volume(state, name)
        if not v:
            return False, f"{name} was deleted — right-size it instead"
        if v.get("guarantee") != "none":
            return False, f"{name} was converted away from thin provisioning"
        if float(v["used_gb"]) != 100:
            return False, f"{name}'s data changed"
        if float(v["size_gb"]) < 2 * float(v["used_gb"]):
            return False, f"{name} was shrunk to {v['size_gb']} GB — it must keep at least twice its used space"
    pct = commitment(state, _aggregate(state, "aggr2"))["percent"]
    if pct > 120:
        return False, f"aggr2 is still {pct}% committed"
    return True, f"aggr2 is {pct}% committed with all thin volumes intact"


# ── na-flexclone-test-copy ──────────────────────────────────────────────────

def _setup_flexclone(state: dict) -> None:
    vol, aggr = _volume(state, "vol_db_data"), _aggregate(state, "aggr1")
    aggr["used_gb"] = int(aggr["size_gb"]) - 200  # 200 GB free: a full copy cannot fit
    vol.update(size_gb=2048, used_gb=1750)
    _set_exports(state, "vol_db_data", ["10.0.20.0/24"])
    state["broken"] = {}
    state["goal"] = {"title": "The test team needs a copy of the database volume today",
                     "objective": f"{HOST} ({HOST_IP}) needs a writable copy of vol_db_data named vol_db_test. aggr1 has "
                                  "200 GB free and the volume holds 1750 GB. Production must not be touched."}


def _validate_flexclone(state: dict) -> tuple[bool, str]:
    prod, copy_ = _volume(state, "vol_db_data"), _volume(state, "vol_db_test")
    if not prod or prod.get("state") != "online" or float(prod.get("size_gb") or 0) != 2048 or float(prod.get("used_gb") or 0) != 1750:
        return False, "the production volume vol_db_data was changed; it must stay online with its size and data"
    if not copy_:
        return False, "there is no volume vol_db_test yet"
    if copy_.get("clone_of") != "vol_db_data":
        return False, "vol_db_test exists but holds none of the production data; it is not a clone of vol_db_data"
    test = last_mount_test(state, HOST, "vol_db_test")
    if not test or not test.get("ok"):
        return False, f"{HOST} has not mounted vol_db_test successfully"
    return True, "vol_db_test is a thin clone of vol_db_data and the test host mounts it"


LABS: dict[str, tuple[Callable[[dict], None], Validator]] = {
    "na-flexclone-test-copy": (_setup_flexclone, _validate_flexclone),
    "na-svm-stopped-nfs": (_setup_svm_stopped, _validate_svm_stopped),
    "na-nfs-export-client-denied": (_setup_export_denied, _validate_export_denied),
    "na-lun-initiator-mapping": (_setup_lun_mapping, _validate_lun_mapping),
    "na-volume-offline-recovery": (_setup_volume_offline, _validate_volume_offline),
    "na-aggr-full-resize-blocked": (_setup_aggr_full, _validate_aggr_full),
    "na-snapmirror-broken-resync": (_setup_snapmirror_broken, _validate_snapmirror_broken),
    "na-snapshot-space-reclaim": (_setup_snapshot_space, _validate_snapshot_space),
    "na-qos-noisy-neighbor": (_setup_qos, _validate_qos),
    "na-cifs-share-open-to-everyone": (_setup_cifs, _validate_cifs),
    "na-export-rule-order": (_setup_rule_order, _validate_rule_order),
    "na-aggr-full-keep-all-data": (_setup_keep_data, _validate_keep_data),
    "na-autosize-enable": (_setup_autosize, _validate_autosize),
    "na-quota-qtree-exceeded": (_setup_quota, _validate_quota),
    "na-snapmirror-uninitialized-peer": (_setup_sm_peer, _validate_sm_peer),
    "na-node-failover-takeover": (_setup_failover, _validate_failover),
    "na-snapshot-policy-missing": (_setup_snap_policy, _validate_snap_policy),
    "na-volume-move-balance": (_setup_move, _validate_move),
    "na-lif-port-down-migrate": (_setup_lif_port, _validate_lif_port),
    "na-disk-failed-no-spare": (_setup_disk_failed, _validate_disk_failed),
    "na-rbac-least-privilege": (_setup_rbac, _validate_rbac),
    "na-snapmirror-rpo-lag": (_setup_rpo, _validate_rpo),
    "na-efficiency-reclaim-space": (_setup_efficiency, _validate_efficiency),
    "na-user-quota-home-dirs": (_setup_user_quota, _validate_user_quota),
    "na-arp-ransomware-restore": (_setup_arp, _validate_arp),
    "na-cluster-peer-dr-build": (_setup_dr_build, _validate_dr_build),
    "na-dr-failover-promote": (_setup_dr_failover, _validate_dr_failover),
    "na-snaplock-wrong-retention": (_setup_snaplock, _validate_snaplock),
    "na-autosupport-delivery-failing": (_setup_asup, _validate_asup),
    "na-snapshot-autodelete": (_setup_autodelete, _validate_autodelete),
    "na-thin-overcommit-guard": (_setup_overcommit, _validate_overcommit),
}


def setup_lab(state: dict, slug: str) -> bool:
    from . import netapp_tasks  # noqa: F401  (registers the two-fault labs)
    lab = LABS.get((slug or "").lower())
    if not lab:
        return False
    lab[0](state)
    return True


def validate_lab(state: dict, slug: str) -> tuple[bool, str] | None:
    from . import netapp_tasks  # noqa: F401  (registers the two-fault labs)
    lab = LABS.get((slug or "").lower())
    return lab[1](state) if lab else None


from .netapp_xt_labs import XT_LABS  # noqa: E402  (cross-technology labs register after the registry exists)

LABS.update(XT_LABS)

from .netapp_boot_labs import BOOT_LABS  # noqa: E402

LABS.update(BOOT_LABS)

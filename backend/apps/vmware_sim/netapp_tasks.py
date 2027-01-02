"""Per-task assertions for the NetApp labs.

Each lab is an ORDERED list of tasks. A task is a title the learner reads plus a predicate over the live
simulator state. The same list drives three things:
  * the objective checklist the platform shows after "Check" (real per-objective results),
  * per-step verification in guided mode (`step.task` -> this predicate), and
  * the live task panel inside the console.

Predicates must be (a) false in the lab's starting state, (b) true after the lab's own fix, and (c) never true
only because of another lab's fix; tests/test_netapp_tasks.py enforces all three. Rules a learner must not
break (e.g. "delete nothing") are NOT tasks — they are fail-closed conditions in the lab grader, stated in the
scenario's RULES text.

A predicate returns (done, detail); `detail` says what is still missing without giving the command away.
"""

from __future__ import annotations

from typing import Callable

from .netapp_dr import REMOTE_NAME
from .netapp_labs import DB_HOST_IQN, HOST, HOST_IP, SNAPSHOT_TARGET_PCT, _aggregate, _gv, _node, _svm, _volume
from .netapp_objects import evaluate_export, lun_initiators, performance, volume_policy, world_open
from .netapp_ops import lag_hours

Task = tuple[str, str, Callable[[dict], tuple[bool, str]]]  # (id, title, predicate)


def _pct(v: dict) -> float:
    size = float(v.get("size_gb") or 0)
    return float(v.get("used_gb") or 0) / size * 100 if size else 100.0


def _mounted(state: dict, volume: str, *, remote: bool = False, mode: str | None = None) -> tuple[bool, str]:
    for t in state.get("mount_tests", []):
        if t["volume"] == volume and bool(t.get("cluster") == "remote") == remote and (mode is None or t.get("mode") == mode):
            return (True, t["message"]) if t["ok"] else (False, f"the latest mount of {volume} failed: {t['message']}")
    return False, f"no mount test of {volume} has been run yet"


def _tried(state: dict, volume: str, *, mode: str | None = None) -> tuple[bool, str]:
    ok = any(t["volume"] == volume and (mode is None or t.get("mode") == mode) for t in state.get("mount_tests", []))
    return ok, "" if ok else f"run a mount test of {volume} from the client and read the first blocker"


def _yes(cond: bool, missing: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, missing)


def _sm(state: dict, sid: str) -> dict:
    return next((m for m in state.get("snapmirrors", []) if m["id"] == sid), {})


def _login(state: dict, name: str) -> dict:
    return next((l for l in state.get("logins", []) if l["name"] == name), {})


# ── tasks per lab ────────────────────────────────────────────────────────────

TASKS: dict[str, list[Task]] = {
    "na-flexclone-test-copy": [
        ("clone", "Create vol_db_test from vol_db_data without copying the data: aggr1 cannot hold a second copy",
         lambda s: _yes(_volume(s, "vol_db_test").get("clone_of") == "vol_db_data", "vol_db_test is not a clone of vol_db_data")),
        ("proof", f"Prove it: {HOST} mounts vol_db_test", lambda s: _mounted(s, "vol_db_test")),
    ],
    "na-svm-stopped-nfs": [
        ("diagnose", f"Run a mount test of vol_db_data from {HOST} and read which blocker it reports first", lambda s: _tried(s, "vol_db_data")),
        ("start", "Start the storage VM svm-prod", lambda s: _yes(_svm(s, "svm-prod").get("state") == "running", "svm-prod is not running")),
        ("nfs", "Allow the NFS protocol on svm-prod", lambda s: _yes("nfs" in (_svm(s, "svm-prod").get("protocols") or []), "NFS is not allowed on svm-prod")),
        ("proof", f"Prove it: {HOST} mounts vol_db_data read-write", lambda s: _mounted(s, "vol_db_data")),
    ],
    "na-nfs-export-client-denied": [
        ("diagnose", f"Run a mount test of vol_db_data from {HOST} and read the denial", lambda s: _tried(s, "vol_db_data")),
        ("grant", f"Add an export rule that covers {HOST_IP} (the client or its subnet) without opening the volume to the world",
         lambda s: _yes(evaluate_export(s, "vol_db_data", HOST_IP, "rw")[0] and not any(world_open(r["clientmatch"]) for r in (volume_policy(s, "vol_db_data") or {"rules": []})["rules"]),
                        f"no scoped rule grants {HOST_IP} access to vol_db_data yet")),
        ("proof", f"Prove it: {HOST} mounts vol_db_data", lambda s: _mounted(s, "vol_db_data")),
    ],
    "na-lun-initiator-mapping": [
        ("igroup", f"Have an initiator group that contains the database host's initiator {DB_HOST_IQN}",
         lambda s: _yes(any(DB_HOST_IQN in g["initiators"] for g in s.get("igroups", [])), "no initiator group contains the database host's IQN")),
        ("map", "Map /vol/vol_db_data/lun0 to that initiator group",
         lambda s: _yes(any(l["path"] == "/vol/vol_db_data/lun0" and DB_HOST_IQN in lun_initiators(s, l) for l in s.get("luns", [])), "the LUN is not presented to the database host")),
        ("only", "Make sure the database host is the ONLY initiator that can see the LUN",
         lambda s: _yes(any(l["path"] == "/vol/vol_db_data/lun0" and lun_initiators(s, l) == {DB_HOST_IQN} for l in s.get("luns", [])), "other initiators can still see the LUN, or it is not mapped")),
    ],
    "na-volume-offline-recovery": [
        ("diagnose", f"Run a mount test of vol_db_data from {HOST} and read why it fails", lambda s: _tried(s, "vol_db_data")),
        ("online", "Bring vol_db_data online", lambda s: _yes(_volume(s, "vol_db_data").get("state") == "online", "vol_db_data is offline")),
        ("proof", f"Prove it: {HOST} mounts vol_db_data after the fix", lambda s: _mounted(s, "vol_db_data")),
    ],
    "na-aggr-full-resize-blocked": [
        ("offline", "Take the disposable volume vol_scratch offline (or remove it)",
         lambda s: _yes(not _volume(s, "vol_scratch") or _volume(s, "vol_scratch").get("state") != "online", "vol_scratch is still online")),
        ("delete", "Delete vol_scratch to return its space to aggr1", lambda s: _yes(not _volume(s, "vol_scratch"), "vol_scratch still exists")),
        ("grow", f"Grow vol_web_data until it is at most {SNAPSHOT_TARGET_PCT}% used",
         lambda s: _yes(bool(_volume(s, "vol_web_data")) and _pct(_volume(s, "vol_web_data")) <= SNAPSHOT_TARGET_PCT, "vol_web_data is still too full")),
    ],
    "na-snapmirror-broken-resync": [
        ("resync", "Resync the existing relationship sm1 (do not create a new one)", lambda s: _yes(_sm(s, "sm1").get("state") == "snapmirrored", "sm1 is not snapmirrored")),
        ("dp", "Make vol_dr_copy a data-protection destination again", lambda s: _yes(_volume(s, "vol_dr_copy").get("type") == "dp", "vol_dr_copy is not a DP volume")),
        ("single", "Confirm exactly one relationship targets vol_dr_copy and its lag is 00:00:00",
         lambda s: _yes(len([m for m in s.get("snapmirrors", []) if m["destination"] == "svm-dr:vol_dr_copy"]) == 1 and _sm(s, "sm1").get("lag") == "00:00:00", "there is more than one relationship, or the lag is not zero yet")),
    ],
    "na-snapshot-space-reclaim": [
        ("older", "Delete the oldest snapshot (aggr1 cannot grow, so reclaim space inside the volume)",
         lambda s: _yes(not any(x["name"] == "vol_web_data.daily.20261019" for x in s.get("snapshots", [])), "the oldest snapshot is still there")),
        ("target", f"Reach {SNAPSHOT_TARGET_PCT}% used or lower while keeping the newest snapshot (vol_web_data.daily.20261021)",
         lambda s: _yes(_pct(_volume(s, "vol_web_data")) <= SNAPSHOT_TARGET_PCT and any(x["name"] == "vol_web_data.daily.20261021" for x in s.get("snapshots", [])), "vol_web_data is still above the target")),
    ],
    "na-qos-noisy-neighbor": [
        ("policy", "Create a QoS policy group with a maximum-IOPS ceiling", lambda s: _yes(bool(s.get("qos_policies")), "no QoS policy group exists")),
        ("assign", "Assign the policy group to the noisy volume vol_batch so it is throttled",
         lambda s: _yes(bool(performance(s)["volumes"].get("vol_batch", {}).get("throttled")), "vol_batch is not throttled")),
        ("useful", "Keep the batch job useful: online and capped at no less than 1000 IOPS",
         lambda s: _yes(_volume(s, "vol_batch").get("state") == "online" and performance(s)["volumes"].get("vol_batch", {}).get("iops", 0) >= 1000 and bool(performance(s)["volumes"].get("vol_batch", {}).get("throttled")), "vol_batch is stopped, unthrottled or capped too low")),
        ("latency", "Bring vol_db_data latency under 2 ms without throttling the database",
         lambda s: _yes(performance(s)["volumes"].get("vol_db_data", {}).get("latency_ms", 99) < 2 and not performance(s)["volumes"].get("vol_db_data", {}).get("throttled"), "vol_db_data latency is still too high or the database is throttled")),
    ],
    "na-cifs-share-open-to-everyone": [
        ("everyone", "Remove Everyone from the finance share ACL",
         lambda s: _yes(not any(e["principal"].lower() == "everyone" for sh in s["cifs_shares"] if sh["name"] == "finance" for e in sh["acl"]), "Everyone is still in the ACL")),
        ("group", "Grant LAB\\finance-users Change access",
         lambda s: _yes(any(e["principal"].lower() == "lab\\finance-users" and e["permission"] in ("Change", "Full Control") for sh in s["cifs_shares"] if sh["name"] == "finance" for e in sh["acl"]), "LAB\\finance-users does not have Change access")),
        ("alice", "Run an access test as alice (a member) and see it allowed",
         lambda s: _yes(next((t for t in s["share_tests"] if t["user"] == "LAB\\alice" and t["share"] == "finance"), {}).get("ok", False), "alice's latest test is missing or refused")),
        ("bob", "Run an access test as bob (not a member) and see it refused",
         lambda s: _yes(next((t for t in s["share_tests"] if t["user"] == "LAB\\bob" and t["share"] == "finance"), {"ok": True}).get("ok") is False, "bob has no refused test on record yet")),
    ],
    "na-export-rule-order": [
        ("diagnose", f"Run a read-write mount test from {HOST} and read which rule denied it", lambda s: _tried(s, "vol_db_data", mode="rw")),
        ("fix", f"Change the policy so {HOST} is evaluated against a read-write rule, keeping every rule scoped",
         lambda s: _yes(evaluate_export(s, "vol_db_data", HOST_IP, "rw")[0] and not any(world_open(r["clientmatch"]) for r in (volume_policy(s, "vol_db_data") or {"rules": []})["rules"]), f"{HOST} still cannot get read-write access")),
        ("proof", f"Prove it: {HOST} mounts vol_db_data read-write", lambda s: _mounted(s, "vol_db_data", mode="rw")),
    ],
    "na-aggr-full-keep-all-data": [
        ("disks", "Add capacity to aggr1 from node-01's spare disks",
         lambda s: _yes(sum(1 for d in s["disks"] if d["container"] == "aggr1") > 10, "aggr1 still has its original 10 disks")),
        ("grow", f"Grow vol_web_data until it is at most {SNAPSHOT_TARGET_PCT}% used",
         lambda s: _yes(_pct(_volume(s, "vol_web_data")) <= SNAPSHOT_TARGET_PCT, "vol_web_data is still too full")),
    ],
    "na-autosize-enable": [
        ("enable", "Enable autosize (grow) on vol_web_data with a maximum of at least 140 GB",
         lambda s: _yes((_gv(s, "vol_web_data").get("autosize") or {}).get("mode") in ("grow", "grow_shrink") and float((_gv(s, "vol_web_data").get("autosize") or {}).get("max_gb") or 0) >= 140, "autosize is off or its maximum is too small")),
        ("write", "Run the 60 GB nightly write against vol_web_data",
         lambda s: _yes(any(t["volume"] == "vol_web_data" and t["gb"] >= 60 for t in s.get("write_tests", [])), "the nightly write has not been run")),
        ("auto", "See it succeed because autosize grew the volume — not because you resized it by hand",
         lambda s: _yes(any(t["volume"] == "vol_web_data" and t["gb"] >= 60 and t["ok"] and "autosize grew" in t["message"] for t in s.get("write_tests", [])) and not _gv(s, "vol_web_data").get("manual_resizes"), "the write has not succeeded through autosize")),
    ],
    "na-quota-qtree-exceeded": [
        ("raise", "Raise the qt_finance hard limit to at least its usage plus the 10 GB upload (keep quotas on and the rule in place)",
         lambda s: _yes(any(q["qtree"] == "qt_finance" and float(q["limit_gb"]) >= 29.5 for q in s.get("quotas", [])) and _gv(s, "vol_db_data").get("quota") == "on", "the qt_finance limit is still too low, or quotas were switched off")),
        ("upload", "Run the 10 GB upload to qt_finance", lambda s: _yes(any(t["qtree"] == "qt_finance" and t["gb"] >= 10 for t in s.get("write_tests", [])), "the upload has not been run")),
        ("ok", "See the upload succeed", lambda s: _yes(any(t["qtree"] == "qt_finance" and t["gb"] >= 10 and t["ok"] for t in s.get("write_tests", [])), "the upload has not succeeded yet")),
    ],
    "na-snapmirror-uninitialized-peer": [
        ("peer", "Peer svm-prod and svm-dr for SnapMirror",
         lambda s: _yes(any({p["svm"], p["peer"]} == {"svm-prod", "svm-dr"} and "snapmirror" in p["applications"] for p in s.get("svm_peers", [])), "there is no SnapMirror peer between svm-prod and svm-dr")),
        ("init", "Initialize the existing relationship sm2 (do not create another)", lambda s: _yes(_sm(s, "sm2").get("state") == "snapmirrored", "sm2 is not snapmirrored")),
        ("data", "Confirm vol_db_dr now holds the source's data",
         lambda s: _yes(float(_volume(s, "vol_db_dr").get("used_gb") or 0) >= float(_volume(s, "vol_db_data").get("used_gb") or 0), "the destination does not hold the baseline yet")),
    ],
    "na-node-failover-takeover": [
        ("takeover", "Take over node-01 with its HA partner node-02", lambda s: _yes(_node(s, "node-01").get("taken_over_by") == "node-02", "node-02 has not taken over node-01")),
        ("proof", f"Prove it: {HOST} mounts vol_db_data", lambda s: _mounted(s, "vol_db_data")),
    ],
    "na-snapshot-policy-missing": [
        ("policy", "Create a snapshot policy with a daily schedule that keeps at least 7 copies",
         lambda s: _yes(any(sc["name"] == "daily" and sc["count"] >= 7 for p in s.get("snapshot_policies", []) for sc in p["schedules"]), "no policy keeps 7 daily copies")),
        ("apply", "Apply that policy to vol_db_data",
         lambda s: _yes(any(p["name"] == _gv(s, "vol_db_data").get("snapshot_policy") and any(sc["name"] == "daily" and sc["count"] >= 7 for sc in p["schedules"]) for p in s.get("snapshot_policies", [])), "vol_db_data does not use a daily-7 policy")),
        ("time", "Advance lab time by at least 8 days (192 hours)", lambda s: _yes(s.get("sim_hours", 0) >= 192, "not enough lab time has passed")),
        ("seven", "See seven policy-created daily snapshots on vol_db_data",
         lambda s: _yes(len([x for x in s.get("snapshots", []) if x["volume"] == "vol_db_data" and x.get("schedule") == "daily"]) >= 7, "fewer than 7 scheduled daily snapshots exist")),
    ],
    "na-volume-move-balance": [
        ("move", "Move vol_db_data to aggr2", lambda s: _yes(_volume(s, "vol_db_data").get("aggregate") == "aggr2", "vol_db_data is still on aggr1")),
        ("aggr", "Bring aggr1 to 90% used or lower",
         lambda s: _yes(float(_aggregate(s, "aggr1")["used_gb"]) / float(_aggregate(s, "aggr1")["size_gb"]) <= 0.90, "aggr1 is still too full")),
        ("proof", f"Prove it: {HOST} still mounts vol_db_data", lambda s: _mounted(s, "vol_db_data")),
    ],
    "na-lif-port-down-migrate": [
        ("migrate", "Migrate svm-prod-data to a port that has link",
         lambda s: _yes(any(l["name"] == "svm-prod-data" and next((p["link"] for p in s["ports"] if p["node"] == l["current_node"] and p["name"] == l["current_port"]), "down") == "up" for l in s["network_interfaces"]), "the LIF is still on a port without link")),
        ("proof", f"Prove it: {HOST} mounts vol_db_data", lambda s: _mounted(s, "vol_db_data")),
    ],
    "na-disk-failed-no-spare": [
        ("assign", "Assign an unowned disk to node-01 so aggr1 has a spare to rebuild onto",
         lambda s: _yes(any(d["name"].startswith("3.0.") and d["node"] == "node-01" for d in s["disks"]), "no unowned disk has been assigned to node-01")),
        ("rebuild", "Get the reconstruction of aggr1 started", lambda s: _yes(_aggregate(s, "aggr1").get("raid_status") in ("reconstructing", "normal"), "aggr1 is still degraded with no rebuild running")),
        ("normal", "Let lab time pass until aggr1 is back to normal", lambda s: _yes(_aggregate(s, "aggr1").get("raid_status") == "normal", "aggr1 is still rebuilding")),
    ],
    "na-rbac-least-privilege": [
        ("jo", "Change contractor_jo to the readonly role (keep the account)", lambda s: _yes(_login(s, "contractor_jo").get("role") == "readonly", "contractor_jo is not read-only")),
        ("legacy", "Lock the stale account legacy_svc", lambda s: _yes(bool(_login(s, "legacy_svc").get("locked")), "legacy_svc is not locked")),
        ("proof", "Sign in as contractor_jo, attempt a change and see it refused",
         lambda s: _yes(any(d["user"] == "contractor_jo" for d in s.get("auth_denials", [])), "no refused change by contractor_jo is on record")),
        ("admin", "Leave the session signed in as admin", lambda s: _yes((s.get("session") or {}).get("user") == "admin", "the session is not signed in as admin")),
    ],
    "na-snapmirror-rpo-lag": [
        ("schedule", "Give sm1 an hourly transfer schedule", lambda s: _yes(_sm(s, "sm1").get("schedule") == "hourly", "sm1 has no hourly schedule")),
        ("time", "Advance lab time by at least 3 hours", lambda s: _yes(s.get("sim_hours", 0) >= 33, "not enough lab time has passed since the incident")),
        ("lag", "Confirm the lag stays within 1 hour", lambda s: _yes((lag_hours(s, _sm(s, "sm1")) is not None) and lag_hours(s, _sm(s, "sm1")) <= 1, "the replication lag is still too large")),
    ],
    "na-efficiency-reclaim-space": [
        ("on", "Turn storage efficiency on for vol_web_data", lambda s: _yes(bool((_gv(s, "vol_web_data").get("efficiency") or {}).get("dedupe") or (_gv(s, "vol_web_data").get("efficiency") or {}).get("compression")), "storage efficiency is off")),
        ("scan", "Run an efficiency scan on the existing data", lambda s: _yes(bool(_gv(s, "vol_web_data").get("efficiency_saved_gb")), "no efficiency scan has saved space yet")),
        ("target", f"Reach {SNAPSHOT_TARGET_PCT}% used or lower without changing the volume size",
         lambda s: _yes(_pct(_gv(s, "vol_web_data")) <= SNAPSHOT_TARGET_PCT and float(_gv(s, "vol_web_data")["size_gb"]) == 100, "vol_web_data is still too full, or its size changed")),
    ],
    "na-user-quota-home-dirs": [
        ("rule", "Give bob an explicit quota of at least 8 GB (leave the 5 GB default and keep quotas on)",
         lambda s: _yes(any(q.get("type") == "user" and q["target"] == "bob" and float(q["limit_gb"]) >= 7.8 for q in s["quotas"]) and any(q.get("type") == "user" and q["target"] == "*" and float(q["limit_gb"]) == 5 for q in s["quotas"]) and _gv(s, "vol_home").get("quota") == "on", "bob has no larger explicit quota, or the default changed, or quotas are off")),
        ("write", "Run a 3 GB write as bob and see it succeed", lambda s: _yes(any(t.get("user") == "bob" and t["gb"] >= 3 and t["ok"] for t in s.get("write_tests", [])), "bob's 3 GB write has not succeeded")),
    ],
    "na-arp-ransomware-restore": [
        ("confirm", "Classify the anti-ransomware alert as a confirmed attack",
         lambda s: _yes(any(a["volume"] == "vol_db_data" and a["state"] == "attack_confirmed" for a in s.get("arp_alerts", [])), "the alert is unclassified or marked as a false positive")),
        ("restore", "Restore vol_db_data from a snapshot taken before the attack so the data is clean",
         lambda s: _yes(_gv(s, "vol_db_data").get("data_state") == "clean", "vol_db_data still holds encrypted data")),
    ],
    "na-cluster-peer-dr-build": [
        ("lifs", "Create an intercluster LIF on every node", lambda s: _yes(all(any(l["node"] == n["name"] for l in s.get("intercluster_lifs", [])) for n in s["nodes"]), "a node has no intercluster LIF")),
        ("peer", f"Peer the clusters with {REMOTE_NAME}", lambda s: _yes(any(p["remote"] == REMOTE_NAME and p["state"] == "available" for p in s.get("cluster_peers", [])), "no available cluster peer exists")),
        ("svmpeer", "Peer svm-prod and svm-remote for SnapMirror across the clusters",
         lambda s: _yes(any(x.get("peer_cluster") and {x["svm"], x["peer"]} == {"svm-prod", "svm-remote"} for x in s.get("svm_peers", [])), "the storage VMs are not peered across clusters")),
        ("rel", "Create the relationship svm-prod:vol_db_data -> svm-remote:vol_remote_dp",
         lambda s: _yes(any(m["destination"] == "svm-remote:vol_remote_dp" for m in s.get("snapmirrors", [])), "the relationship does not exist")),
        ("baseline", "Complete the baseline transfer",
         lambda s: _yes(any(m["destination"] == "svm-remote:vol_remote_dp" and m["state"] == "snapmirrored" for m in s.get("snapmirrors", [])) and float(s["remote"]["volumes"][0]["used_gb"]) >= float(_volume(s, "vol_db_data")["used_gb"]), "the baseline has not completed")),
    ],
    "na-dr-failover-promote": [
        ("break", "Break the SnapMirror relationship to promote the DR copy",
         lambda s: _yes(any(m["destination"] == "svm-remote:vol_remote_dp" and m["state"] == "broken-off" for m in s.get("snapmirrors", [])), "the relationship is not broken")),
        ("rw", "Check vol_remote_dp is now read-write", lambda s: _yes(s["remote"]["volumes"][0]["type"] == "rw", "vol_remote_dp is still a data-protection volume")),
        ("proof", "Prove it: app-dr mounts vol_remote_dp read-write", lambda s: _mounted(s, "vol_remote_dp", remote=True)),
    ],
    "na-snaplock-wrong-retention": [
        ("remove", "Remove contracts/oops-draft.docx from vol_worm_ent",
         lambda s: _yes(bool(_volume(s, "vol_worm_ent")) and not any(f["path"] == "contracts/oops-draft.docx" for f in _volume(s, "vol_worm_ent").get("worm_files", [])), "the mistaken file is still on the volume")),
        ("clean", "Finish clean: privileged delete disabled again and the Q3 contract still in place",
         lambda s: _yes(bool(_volume(s, "vol_worm_ent")) and not any(f["path"] == "contracts/oops-draft.docx" for f in _volume(s, "vol_worm_ent").get("worm_files", []))
                        and _volume(s, "vol_worm_ent")["snaplock"].get("privileged_delete") == "disabled" and any(f["path"] == "contracts/2026-q3.pdf" for f in _volume(s, "vol_worm_ent").get("worm_files", [])),
                        "the file is still there, privileged delete is still on, or the Q3 contract is gone")),
    ],
    "na-autosupport-delivery-failing": [
        ("host", "Point AutoSupport at the SMTP relay mail.lab.local", lambda s: _yes("mail.lab.local" in (s["autosupport"].get("mail_hosts") or []), "the mail host is not mail.lab.local")),
        ("to", "Add storage-team@lab.local as a recipient", lambda s: _yes("storage-team@lab.local" in (s["autosupport"].get("to") or []), "the recipient is missing")),
        ("delivered", "Send a test message that is delivered over SMTP",
         lambda s: _yes(bool(s.get("asup_messages")) and s["asup_messages"][0]["status"] == "delivered" and s["autosupport"].get("transport") == "smtp", "the latest test message was not delivered over SMTP")),
    ],
    "na-snapshot-autodelete": [
        ("enable", "Enable snapshot autodelete on vol_web_data with commitment try",
         lambda s: _yes(bool((_gv(s, "vol_web_data").get("autodelete") or {}).get("enabled")) and (_gv(s, "vol_web_data").get("autodelete") or {}).get("commitment") == "try", "autodelete is off or its commitment is not try")),
        ("write", "Run the 15 GB nightly write", lambda s: _yes(any(t["volume"] == "vol_web_data" and t["gb"] >= 15 for t in s.get("write_tests", [])), "the nightly write has not been run")),
        ("auto", "See it succeed because autodelete freed space — with no snapshots deleted by hand",
         lambda s: _yes(any(t["volume"] == "vol_web_data" and t["gb"] >= 15 and t["ok"] and "autodelete removed" in t["message"] for t in s.get("write_tests", [])) and not _gv(s, "vol_web_data").get("manual_snapshot_deletes"), "the write has not succeeded through autodelete")),
    ],
    "na-thin-overcommit-guard": [
        ("shrink", "Shrink tv_sales, tv_hr and tv_eng below their provisioned 4000 GB",
         lambda s: _yes(all(_volume(s, n) and float(_volume(s, n)["size_gb"]) < 4000 for n in ("tv_sales", "tv_hr", "tv_eng")), "at least one thin volume is still 4000 GB")),
        ("commit", "Bring aggr2's commitment to 120% or lower",
         lambda s: _yes(sum(float(v["size_gb"]) for v in s["volumes"] if v["aggregate"] == "aggr2") / float(_aggregate(s, "aggr2")["size_gb"]) <= 1.2, "aggr2 is still over-committed")),
    ],
    "ontap-volume-offline": [
        ("grow", "Resize vol_web_data to a larger provisioned size", lambda s: _yes(float(_volume(s, "vol_web_data")["size_gb"]) > 100, "vol_web_data is still 100 GB")),
        ("write", "Write 20 GB to vol_web_data to prove it has room",
         lambda s: _yes(any(t["volume"] == "vol_web_data" and t["gb"] >= 20 and t["ok"] for t in s.get("write_tests", [])), "no successful 20 GB write to vol_web_data has been run")),
    ],
}


# Outcome statements: what is TRUE when the task is done. These are the learner-facing checklist items and the
# scenario objectives. The platform deliberately keeps fix instructions out of objectives
# (apps/question_bank/scenario_copy.public_objectives drops anything that starts with a fix verb), so these
# describe the state of the infrastructure, never a command. The imperative wording in TASKS is used only for
# the opt-in guided steps.
OUTCOMES: dict[str, dict[str, str]] = {
    "na-svm-stopped-nfs": {"diagnose": "The first blocker preventing app01 from mounting vol_db_data has been identified with a mount test",
                           "start": "Storage VM svm-prod is running", "nfs": "svm-prod allows the NFS protocol",
                           "proof": "app01 can mount vol_db_data read-write"},
    "na-nfs-export-client-denied": {"diagnose": "The reason app01 is denied has been read from a mount test",
                                    "grant": "app01 (10.0.20.15) is granted access by a scoped export rule, not a world-open one",
                                    "proof": "app01 can mount vol_db_data"},
    "na-lun-initiator-mapping": {"igroup": "An initiator group contains the database host's IQN iqn.1998-01.com.example:dbhost01",
                                 "map": "/vol/vol_db_data/lun0 is mapped to that initiator group",
                                 "only": "The database host is the only initiator that can see the LUN"},
    "na-volume-offline-recovery": {"diagnose": "The reason app01 cannot reach vol_db_data has been read from a mount test",
                                   "online": "vol_db_data is online", "proof": "app01 can mount vol_db_data again"},
    "na-aggr-full-resize-blocked": {"offline": "The disposable volume vol_scratch is offline or gone",
                                    "delete": "vol_scratch is gone and its space is back in aggr1", "grow": "vol_web_data is at most 80% used"},
    "na-snapmirror-broken-resync": {"resync": "Relationship sm1 is snapmirrored again (the existing one, not a new one)",
                                    "dp": "vol_dr_copy is a data-protection destination",
                                    "single": "Exactly one relationship targets vol_dr_copy and its lag is 00:00:00"},
    "na-snapshot-space-reclaim": {"older": "The oldest snapshot is gone: space was reclaimed inside the volume",
                                  "target": "vol_web_data is at most 80% used and its newest snapshot is intact"},
    "na-qos-noisy-neighbor": {"policy": "A QoS policy group with a maximum-IOPS ceiling exists", "assign": "vol_batch is throttled by that policy group",
                              "useful": "vol_batch is still online and capped at 1000 IOPS or more",
                              "latency": "vol_db_data latency is under 2 ms and the database is not throttled"},
    "na-cifs-share-open-to-everyone": {"everyone": "Everyone no longer appears in the finance share ACL",
                                       "group": "LAB\\finance-users has Change access on the share",
                                       "alice": "An access test as alice (a member) succeeds", "bob": "An access test as bob (not a member) is refused"},
    "na-export-rule-order": {"diagnose": "The rule that denies app01 read-write access has been identified with a read-write mount test",
                             "fix": "app01 is evaluated against a read-write rule and every rule is still scoped",
                             "proof": "app01 can mount vol_db_data read-write"},
    "na-aggr-full-keep-all-data": {"disks": "aggr1 has more than its original 10 disks", "grow": "vol_web_data is at most 80% used"},
    "na-autosize-enable": {"enable": "Autosize (grow) is on for vol_web_data with a maximum of at least 140 GB",
                           "write": "The 60 GB nightly write has been attempted",
                           "auto": "The write succeeded because autosize grew the volume, with no manual resize"},
    "na-quota-qtree-exceeded": {"raise": "The qt_finance quota is above its usage plus 10 GB, with quotas still on and the rule still in place",
                                "upload": "The 10 GB upload to qt_finance has been attempted", "ok": "The upload succeeded"},
    "na-snapmirror-uninitialized-peer": {"peer": "svm-prod and svm-dr are peered for SnapMirror",
                                         "init": "Relationship sm2 is snapmirrored (initialized, not recreated)",
                                         "data": "vol_db_dr holds the source's data"},
    "na-node-failover-takeover": {"takeover": "node-02 has taken over node-01", "proof": "app01 can mount vol_db_data"},
    "na-snapshot-policy-missing": {"policy": "A snapshot policy keeping at least 7 daily copies exists", "apply": "vol_db_data uses that policy",
                                   "time": "At least 8 days (192 hours) of lab time have passed",
                                   "seven": "Seven policy-created daily snapshots exist on vol_db_data"},
    "na-volume-move-balance": {"move": "vol_db_data lives on aggr2", "aggr": "aggr1 is at most 90% used", "proof": "app01 can still mount vol_db_data"},
    "na-lif-port-down-migrate": {"migrate": "svm-prod-data is on a port that has link", "proof": "app01 can mount vol_db_data"},
    "na-disk-failed-no-spare": {"assign": "An unowned disk is assigned to node-01 as a spare for aggr1",
                                "rebuild": "aggr1 is reconstructing or healthy, no longer degraded", "normal": "aggr1's RAID status is normal"},
    "na-rbac-least-privilege": {"jo": "contractor_jo has the readonly role (the account still exists)", "legacy": "legacy_svc is locked",
                                "proof": "A change attempted as contractor_jo was refused", "admin": "The session is signed in as admin"},
    "na-snapmirror-rpo-lag": {"schedule": "sm1 transfers on an hourly schedule",
                              "time": "At least 3 hours of lab time have passed since the incident", "lag": "sm1's lag is within 1 hour"},
    "na-efficiency-reclaim-space": {"on": "Storage efficiency is on for vol_web_data", "scan": "An efficiency scan has saved space",
                                    "target": "vol_web_data is at most 80% used and still 100 GB"},
    "na-user-quota-home-dirs": {"rule": "bob has an explicit quota of at least 8 GB while the 5 GB default and quotas stay in place",
                                "write": "A 3 GB write as bob succeeds"},
    "na-arp-ransomware-restore": {"confirm": "The anti-ransomware alert is classified as a confirmed attack",
                                  "restore": "vol_db_data holds clean data, restored from a snapshot taken before the attack"},
    "na-cluster-peer-dr-build": {"lifs": "Every node has an intercluster LIF", "peer": "fixitlab-dr is an available cluster peer",
                                 "svmpeer": "svm-prod and svm-remote are peered across the clusters",
                                 "rel": "A relationship from svm-prod:vol_db_data to svm-remote:vol_remote_dp exists",
                                 "baseline": "The baseline transfer is complete"},
    "na-dr-failover-promote": {"break": "The SnapMirror relationship is broken", "rw": "vol_remote_dp is read-write",
                               "proof": "app-dr can mount vol_remote_dp read-write"},
    "na-snaplock-wrong-retention": {"remove": "contracts/oops-draft.docx is gone from vol_worm_ent",
                                    "clean": "Privileged delete is off again and the Q3 contract is still in place"},
    "na-autosupport-delivery-failing": {"host": "AutoSupport uses the SMTP relay mail.lab.local", "to": "storage-team@lab.local is a recipient",
                                        "delivered": "A test message is delivered over SMTP"},
    "na-snapshot-autodelete": {"enable": "Snapshot autodelete is on for vol_web_data with commitment try",
                               "write": "The 15 GB nightly write has been attempted",
                               "auto": "The write succeeded because autodelete freed space, with no snapshots deleted by hand"},
    "na-thin-overcommit-guard": {"shrink": "tv_sales, tv_hr and tv_eng are each smaller than 4000 GB", "commit": "aggr2 is at most 120% committed"},
    "na-flexclone-test-copy": {"clone": "vol_db_test is a thin clone that shares the blocks of vol_db_data",
                               "proof": "app01 can mount vol_db_test"},
    "ontap-volume-offline": {"grow": "vol_web_data has been given a larger provisioned size",
                             "write": "A 20 GB write to vol_web_data succeeds"},
}


def task_results(state: dict, slug: str) -> list[dict] | None:
    """[{id, text, done, detail}] in objective order, or None for a lab without a task list."""
    tasks = TASKS.get((slug or "").lower())
    if tasks is None:
        return None
    out = []
    for tid, do, pred in tasks:
        title = OUTCOMES[(slug or "").lower()][tid]
        try:
            done, detail = pred(state)
        except Exception as exc:  # a malformed state must fail the task, never crash the check
            done, detail = False, f"could not evaluate this task ({exc.__class__.__name__})"
        out.append({"id": tid, "text": title, "do": do, "done": bool(done), "detail": "" if done else detail})
    return out


def task_titles(slug: str) -> list[str]:
    """Outcome statements in task order (the scenario's public objectives)."""
    key = (slug or "").lower()
    return [OUTCOMES[key][t[0]] for t in TASKS.get(key, [])]


from .netapp_xt_labs import XT_OUTCOMES, XT_TASKS  # noqa: E402

TASKS.update(XT_TASKS)
OUTCOMES.update(XT_OUTCOMES)

from .netapp_boot_labs import OUTCOMES as BOOT_OUTCOMES, TASKS as BOOT_TASKS  # noqa: E402

TASKS.update({k: [(t[0], t[1], t[2]) for t in v] for k, v in BOOT_TASKS.items()})
OUTCOMES.update(BOOT_OUTCOMES)

from . import practice_composites  # noqa: E402  (two-fault labs built from the entries above)

practice_composites.netapp()

"""Cross-technology Commvault labs: the CommCell protects VMs that live in the lab's VMware session.

Each lab plants its fault through the VMware engine's own state/actions (`setup_lab`) and is graded from the
derived view `fabric_cv.sync` keeps in the CommCell state (`vmware_vms`, which is read from the VMware session
each time). A fix on only one console cannot pass: the VMware fault must be repaired in VMware and the backup or
restore must then really complete in Commvault. Graders fail CLOSED and say what is still wrong.
"""

from __future__ import annotations

import time
from typing import Callable

from . import fabric_cv as fc

API = "api-prod-01.fixitlab.local"
DB = "db-prod-01.fixitlab.local"
WEB = "web-prod-01.fixitlab.local"
ALL_VMS = [WEB, API, DB, "monitor-prod-01.fixitlab.local"]


def _vmw():
    from . import engine as vmw
    return vmw


def _view(state: dict, client: str) -> dict:
    return next((v for v in state.get("vmware_vms", []) if v["client"] == client), {})


def _vm_backups(state: dict, client: str) -> list[dict]:
    from .commvault_labs import _jobs
    return [j for j in _jobs(state, "backup", client=client, status="completed") if j.get("recovery_point")]


def _vm_points(state: dict, client: str) -> list[dict]:
    return [p for p in state.get("recovery_points", []) if p.get("client") == client and p.get("vm_spec")]


def _need_view(state: dict) -> tuple[bool, str] | None:
    return None if state.get("vmware_vms") else (False, "the VMware side of this lab is not available yet — open the VMware console once")


# ── cv-vmware-backup-datastore-full ─────────────────────────────────────────

def _setup_datastore_full(state: dict, sid: str) -> None:
    vmw = _vmw()
    entry = vmw._load_session(sid)
    vm = next(v for v in entry["state"]["vms"] if v["id"] == "vm-api")
    ds = next(d for d in entry["state"]["datastores"] if d["id"] == vm["datastore_id"])
    ds["free_gb"] = 60
    vmw._save_session(sid, entry)
    state["vsa"]["content"] = list(ALL_VMS)
    state["goal"] = {"title": "api-prod-01 backup refused",
                     "objective": "Backups of api-prod-01 are refused although it is in the VM group. Find the cause "
                                  "in the VMware console, repair it, then complete a backup from Commvault."}
    state["broken"] = {"overdue_client": API}


def _validate_datastore_full(state: dict) -> tuple[bool, str]:
    blocked = _need_view(state)
    if blocked:
        return blocked
    v = _view(state, API)
    if v.get("datastore_free_gb", 0) < v.get("datastore_headroom_gb", 1):
        return False, (f"datastore {v.get('datastore')} still has only {v.get('datastore_free_gb', 0):.0f} GB free — "
                       f"below the {v.get('datastore_headroom_gb', 0):.0f} GB the snapshot delta needs")
    done = [j for j in _vm_backups(state, API)]
    if not done:
        return False, "no completed backup of api-prod-01 yet — run one now that the datastore has headroom"
    point = next((p for p in _vm_points(state, API) if p["id"] == done[0]["recovery_point"]), None)
    if not point:
        return False, "the completed job did not record a VM-level recovery point"
    return True, f"datastore {v['datastore']} has headroom and job {done[0]['id']} wrote VM recovery point {point['id']}"


# ── cv-vmware-backup-stale-snapshots ────────────────────────────────────────

def _setup_stale_snapshots(state: dict, sid: str) -> None:
    vmw = _vmw()
    for name in ("veeam-leftover", "pre-patch-test"):
        vmw.apply_action(sid, "take_snapshot", {"vm_id": "vm-db", "snapshot_name": name,
                                                "description": "left behind by an earlier job"})
    state["vsa"]["content"] = list(ALL_VMS)
    state["goal"] = {"title": "db-prod-01 backup refused",
                     "objective": "Backups of db-prod-01 are refused although the VM is in the VM group and its "
                                  "datastore is healthy. Find the cause in the VMware console, repair it, then "
                                  "complete a backup from Commvault."}
    state["broken"] = {"overdue_client": DB}


def _validate_stale_snapshots(state: dict) -> tuple[bool, str]:
    blocked = _need_view(state)
    if blocked:
        return blocked
    v = _view(state, DB)
    if v.get("snapshots", 99) > fc.SNAPSHOT_LIMIT:
        return False, f"db-prod-01 still carries {v.get('snapshots')} snapshots — the VSA tolerates at most {fc.SNAPSHOT_LIMIT}"
    done = _vm_backups(state, DB)
    if not done:
        return False, "no completed backup of db-prod-01 yet — run one now that the snapshot chain is short"
    return True, f"db-prod-01 carries {v['snapshots']} snapshot(s) and job {done[0]['id']} completed"


# ── cv-vmware-restore-deleted-vm ────────────────────────────────────────────

def _setup_deleted_vm(state: dict, sid: str) -> None:
    from . import commvault_engine as eng
    vmw = _vmw()
    entry = vmw._load_session(sid)
    spec = fc.vm_spec(entry["state"], DB)
    job = eng._make_job(state, kind="backup", subclient=f"default ({DB})", policy="Gold-Retention-30d")
    job.update(status="completed", progress=100)
    point = eng._record_recovery_point(state, job=job, client_name=DB, policy_name="Gold-Retention-30d")
    point["vm_spec"] = spec
    job["recovery_point"] = point["id"]
    state.setdefault("jobs", []).insert(0, job)
    state.setdefault("clients", []).append({
        "id": "vmware-vm-db", "name": DB, "os": spec["guest_os_version"], "ip": spec["ip"], "status": "online",
        "backup_health": "protected", "source": "VMware", "vm_id": spec["vm_id"], "vm_present": True})
    state["vsa"]["content"] = list(ALL_VMS)
    vmw.apply_action(sid, "power_off", {"vm_id": "vm-db"})
    vmw.apply_action(sid, "delete_vm", {"vm_id": "vm-db"})
    entry = vmw._load_session(sid)
    ds = next(d for d in entry["state"]["datastores"] if d["id"] == spec["datastore_id"])
    ds["free_gb"] = 300
    vmw._save_session(sid, entry)
    state["goal"] = {"title": "db-prod-01 was deleted",
                     "objective": "db-prod-01 was deleted from vCenter by mistake. Restore it from its Commvault "
                                  "backup into vCenter, then power it on."}
    state["broken"] = {"needs_restore": DB}


def _validate_deleted_vm(state: dict) -> tuple[bool, str]:
    blocked = _need_view(state)
    if blocked:
        return blocked
    v = _view(state, DB)
    if not v.get("present"):
        failed = next((j for j in state.get("jobs", []) if j.get("vm_restore") and j.get("verified") is False), None)
        hint = f" (restore job {failed['id']} failed: {failed.get('verify_message')})" if failed else ""
        return False, f"db-prod-01 does not exist in vCenter yet — restore it from Commvault{hint}"
    done = next((j for j in state.get("jobs", []) if j.get("vm_restore") and j.get("verified") is True
                 and j.get("status") == "completed"), None)
    if not done or (v.get("restored_by") or {}).get("job") != done["id"]:
        return False, "the db-prod-01 in vCenter was not produced by a verified Commvault VM restore"
    if v.get("power") != "poweredOn":
        return False, "db-prod-01 is restored but still powered off — power it on in the VMware console"
    return True, f"db-prod-01 was restored by job {done['id']} onto {v.get('datastore')} and is powered on"


# ── cv-vmware-restore-clean-point ───────────────────────────────────────────

def _seed_point(state: dict, sid: str, client: str, *, age_days: int) -> dict:
    """A completed VM backup of `client` taken `age_days` ago."""
    from . import commvault_engine as eng
    spec = fc.vm_spec(_vmw()._load_session(sid)["state"], client)
    job = eng._make_job(state, kind="backup", subclient=f"default ({client})", policy="Gold-Retention-30d")
    job.update(status="completed", progress=100)
    point = eng._record_recovery_point(state, job=job, client_name=client, policy_name="Gold-Retention-30d")
    point["created_ts"] -= age_days * eng._DAY
    point["created"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(point["created_ts"]))
    point["vm_spec"] = spec
    job["recovery_point"] = point["id"]
    state.setdefault("jobs", []).insert(0, job)
    return point


def _setup_clean_point(state: dict, sid: str) -> None:
    spec = fc.vm_spec(_vmw()._load_session(sid)["state"], DB)
    _seed_point(state, sid, DB, age_days=3)
    _seed_point(state, sid, DB, age_days=0)
    state.setdefault("clients", []).append({
        "id": "vmware-vm-db", "name": DB, "os": spec["guest_os_version"], "ip": spec["ip"], "status": "online",
        "backup_health": "protected", "source": "VMware", "vm_id": spec["vm_id"], "vm_present": True})
    state["vsa"]["content"] = list(ALL_VMS)
    state["goal"] = {"title": "db-prod-01 is encrypted",
                     "objective": "Ransomware encrypted db-prod-01 yesterday. Put a clean copy back under the same name, "
                                  "from a backup taken before the attack, and leave no infected copy running."}
    state["broken"] = {"needs_restore": DB}


def _validate_clean_point(state: dict) -> tuple[bool, str]:
    blocked = _need_view(state)
    if blocked:
        return blocked
    copies = [v for v in state.get("vmware_vms", []) if v["client"] == DB and v.get("present")]
    v = next((x for x in copies if x["name"] == "db-prod-01"), None)
    if not v:
        return False, "there is no VM named db-prod-01 in vCenter"
    job = next((j for j in state.get("jobs", []) if j.get("vm_restore") and j.get("verified") is True
                and j.get("id") == (v.get("restored_by") or {}).get("job")), None)
    if not job:
        return False, "the db-prod-01 in vCenter was not produced by a verified Commvault VM restore"
    clean = min(_vm_points(state, DB), key=lambda p: p["created_ts"])
    if job.get("recovery_point") != clean["id"]:
        return False, "db-prod-01 was restored from a backup taken after the attack started, so it is still infected"
    others = [x for x in copies if x["name"] != "db-prod-01" and x.get("power") == "poweredOn"]
    if others:
        return False, f"{others[0]['name']} is still running beside the restored VM"
    if v.get("power") != "poweredOn":
        return False, "db-prod-01 is restored but still powered off"
    return True, f"db-prod-01 runs from the clean recovery point {clean['id']}"


# ── cv-vmware-project-protect-drill ─────────────────────────────────────────

DRILL_VM = "db-prod-01-drill"


def _setup_protect_drill(state: dict, sid: str) -> None:
    vmw = _vmw()
    entry = vmw._load_session(sid)
    vm = next(v for v in entry["state"]["vms"] if v["id"] == "vm-api")
    next(d for d in entry["state"]["datastores"] if d["id"] == vm["datastore_id"])["free_gb"] = 60
    vmw._save_session(sid, entry)
    state["vsa"]["content"] = [WEB]
    state["goal"] = {"title": "Protect the cluster and prove a restore",
                     "objective": "All four VMs are backed up, and a copy of db-prod-01 restored as db-prod-01-drill boots "
                                  "while production stays untouched."}
    state["broken"] = {}


def _all_in_group(state: dict) -> tuple[bool, str]:
    missing = [c for c in ALL_VMS if c not in (state.get("vsa") or {}).get("content", [])]
    return (True, "") if not missing else (False, f"{missing[0]} is not in the VMware-Prod VM group")


def _all_backed_up(state: dict) -> tuple[bool, str]:
    missing = [c for c in ALL_VMS if not _vm_backups(state, c)]
    return (True, "") if not missing else (False, f"{missing[0]} has no completed VM backup")


def _drill(state: dict) -> dict:
    return next((v for v in state.get("vmware_vms", []) if v["name"] == DRILL_VM and v.get("present")), {})


def _drill_restored(state: dict) -> tuple[bool, str]:
    job = (_drill(state).get("restored_by") or {}).get("job")
    ok = any(j.get("id") == job and j.get("verified") is True for j in state.get("jobs", []))
    return (True, "") if job and ok else (False, f"no verified Commvault restore has created {DRILL_VM}")


def _validate_protect_drill(state: dict) -> tuple[bool, str]:
    blocked = _need_view(state)
    if blocked:
        return blocked
    for check in (_all_in_group, _all_backed_up, _drill_restored):
        ok, why = check(state)
        if not ok:
            return False, why
    if _drill(state).get("power") != "poweredOn":
        return False, f"{DRILL_VM} is restored but still powered off, so nothing proves it boots"
    prod = next((v for v in state.get("vmware_vms", []) if v["name"] == "db-prod-01"), {})
    if not prod.get("present") or prod.get("restored_by") or prod.get("power") != "poweredOn":
        return False, "production db-prod-01 must stay powered on and must not be overwritten by the drill"
    return True, "all four VMs are protected and the drill copy of db-prod-01 boots beside production"


LABS: dict[str, tuple[Callable[[dict, str], None], Callable[[dict], tuple[bool, str]]]] = {
    "cv-vmware-backup-datastore-full": (_setup_datastore_full, _validate_datastore_full),
    "cv-vmware-backup-stale-snapshots": (_setup_stale_snapshots, _validate_stale_snapshots),
    "cv-vmware-restore-deleted-vm": (_setup_deleted_vm, _validate_deleted_vm),
    "cv-vmware-restore-clean-point": (_setup_clean_point, _validate_clean_point),
    "cv-vmware-project-protect-drill": (_setup_protect_drill, _validate_protect_drill),
}


def setup_lab(slug: str, state: dict, sid: str) -> bool:
    lab = LABS.get((slug or "").lower())
    if not lab:
        return False
    lab[0](state, sid)
    return True


def validate_lab(state: dict, slug: str) -> tuple[bool, str] | None:
    lab = LABS.get((slug or "").lower())
    return lab[1](state) if lab else None

"""Cross-technology Commvault labs: the CommCell protects VMs that live in the lab's VMware session.

Each lab plants its fault through the VMware engine's own state/actions (`setup_lab`) and is graded from the
derived view `fabric_cv.sync` keeps in the CommCell state (`vmware_vms`, which is read from the VMware session
each time). A fix on only one console cannot pass: the VMware fault must be repaired in VMware and the backup or
restore must then really complete in Commvault. Graders fail CLOSED and say what is still wrong.
"""

from __future__ import annotations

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


LABS: dict[str, tuple[Callable[[dict, str], None], Callable[[dict], tuple[bool, str]]]] = {
    "cv-vmware-backup-datastore-full": (_setup_datastore_full, _validate_datastore_full),
    "cv-vmware-backup-stale-snapshots": (_setup_stale_snapshots, _validate_stale_snapshots),
    "cv-vmware-restore-deleted-vm": (_setup_deleted_vm, _validate_deleted_vm),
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

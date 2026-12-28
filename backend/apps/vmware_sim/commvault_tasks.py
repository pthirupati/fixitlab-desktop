"""Per-task checklist for the Commvault labs (the same objective list the NetApp, Dell and vSphere labs show).

Every task is a predicate over the CommCell state and fails closed. The LAST task of each lab is the lab's own
grader, so "every task done" and "Check passes" can never disagree; the earlier tasks are the milestones on the
way (bring the client online, enable the policy, make headroom, ...), each with its own hint.
"""

from __future__ import annotations

import time

from . import commvault_labs as cl
from . import commvault_vmware_labs as cvl
from . import fabric_cv as fc

Pred = "Callable[[dict], tuple[bool, str]]"


def _final(slug: str):
    return lambda s: (cl.LABS.get(slug) or cvl.LABS[slug])[1](s)


def _ok(cond: bool, ok_msg: str, bad: str) -> tuple[bool, str]:
    return (True, ok_msg) if cond else (False, bad)


def _has_backup(state: dict, client: str, **kw) -> tuple[bool, str]:
    done = [j for j in cl._jobs(state, "backup", client=client, status="completed")
            if j.get("recovery_point") and all(j.get(k) == v for k, v in kw.items())]
    return _ok(bool(done), "backup complete", f"no completed backup of {client} yet")


def _restored(state: dict, client: str, **kw) -> tuple[bool, str]:
    job = next((j for j in cl._jobs(state, "restore", client=client, status="completed")
                if j.get("verified") is True and all(j.get(k) == v for k, v in kw.items())), None)
    return _ok(bool(job), "restore verified", cl._restore_failure(state, client))


TASKS: dict[str, list[tuple[str, str, str, object]]] = {
    "cv-backup-client-offline": [
        ("online", "Bring db01 back online", "Client Computers → db01 → start its services (or Restart services).",
         lambda s: _ok(cl._client(s, "db01").get("status") == "online", "online", "db01 is still offline")),
        ("backup", "Complete a backup of db01", "Client Computers → db01 → Back up now, then wait for the job to finish.",
         _final("cv-backup-client-offline")),
    ],
    "cv-backup-policy-disabled": [
        ("enable", "Enable the Silver-Retention-7d storage policy", "Storage Policies → Silver-Retention-7d → Enable.",
         lambda s: _ok(bool(cl._policy(s, "Silver-Retention-7d").get("enabled")), "enabled", "the policy is still disabled")),
        ("backup", "Complete a backup of db01 on that policy", "Run a backup of db01 once the policy is enabled.",
         _final("cv-backup-policy-disabled")),
    ],
    "cv-backup-library-full": [
        ("headroom", "Free space on DiskLib-01 above its reserve",
         "Libraries → DiskLib-01: delete aged-out or unneeded data (or extend the library) until free space exceeds the reserve.",
         lambda s: (lambda lib: _ok(float(lib.get("capacity_gb") or 0) - float(lib.get("used_gb") or 0) >= float(lib.get("reserve_gb") or 0),
                                    "above reserve", "DiskLib-01 is below its reserve"))(cl._library(s, "DiskLib-01"))),
        ("backup", "Get the db01 backup to complete", "Resume or start the backup in Job Controller once there is headroom.",
         _final("cv-backup-library-full")),
    ],
    "cv-restore-corrupt-latest": [
        ("diagnose", "Find out which recovery point fails verification",
         "Restore the newest web01 point and read the verification result in Job Controller.",
         lambda s: _ok(any(j.get("verified") is False for j in cl._jobs(s, "restore", client="web01")) or cl._verified_restore(s, "web01") is not None,
                       "diagnosed", "no restore has been attempted yet")),
        ("restore", "Restore web01 from a point that verifies", "Restore again, choosing an older, clean recovery point.",
         _final("cv-restore-corrupt-latest")),
    ],
    "cv-restore-retention-expired": [
        ("retention", "Restore the 30-day retention on Gold-Retention-30d", "Storage Policies → Gold-Retention-30d → set retention to 30 days.",
         lambda s: _ok(int(cl._policy(s, "Gold-Retention-30d").get("retention_days") or 0) >= 30, "30 days", "retention is below 30 days")),
        ("restore", "Restore web01 from the aged recovery point", "Restore web01 and pick the point that is more than ten days old.",
         _final("cv-restore-retention-expired")),
    ],
    "cv-restore-secondary-copy": [
        ("auxcopy", "Run the Gold-to-Cloud aux copy", "Aux Copies → Gold-to-Cloud → Run.",
         lambda s: _ok(any(p.get("client") == "web01" and "CloudLib-S3" in (p.get("copies") or []) for p in s.get("recovery_points", [])),
                       "copied", "no web01 point exists on CloudLib-S3")),
        ("restore", "Restore web01 from the CloudLib-S3 copy", "Restore web01 and select the CloudLib-S3 copy.",
         _final("cv-restore-secondary-copy")),
    ],
    "cv-subclient-content-gap": [
        ("subclient", f"Create a subclient covering {cl._APP_ROOT} on app01", "Client Computers → app01 → Add subclient, content /opt/app/data.",
         lambda s: _ok(any(sub.get("client") == "app01" and any(str(c).rstrip("/") == cl._APP_ROOT for c in sub.get("content") or [])
                           for sub in s.get("subclients", [])), "defined", f"app01 has no subclient covering {cl._APP_ROOT}")),
        ("backup", "Back up app01", "Run the backup and wait for it to complete.",
         lambda s: _ok(any(p.get("client") == "app01" and any(e.get("path", "").startswith(cl._APP_ROOT + "/") for e in p.get("manifest") or [])
                           for p in s.get("recovery_points", [])), "backed up", f"no backup of app01 contains {cl._APP_ROOT}")),
        ("restore", "Prove the data restores", "Restore app01 from that recovery point and let it verify.",
         _final("cv-subclient-content-gap")),
    ],
    "cv-vmware-backup-datastore-full": [
        ("headroom", "Give the api-prod-01 datastore headroom (VMware console)",
         "VMware → Datastores: free space (delete stale files or unneeded VMs) until it exceeds the snapshot headroom.",
         lambda s: (lambda v: _ok(v.get("datastore_free_gb", 0) >= v.get("datastore_headroom_gb", 1), "headroom ok",
                                  f"datastore {v.get('datastore')} has {v.get('datastore_free_gb', 0):.0f} GB free, needs {v.get('datastore_headroom_gb', 0):.0f}"))(cvl._view(s, cvl.API))),
        ("backup", "Complete a VM backup of api-prod-01", "Commvault → Virtual Machines → api-prod-01 → Back up.",
         _final("cv-vmware-backup-datastore-full")),
    ],
    "cv-vmware-backup-stale-snapshots": [
        ("snapshots", f"Cut db-prod-01 to at most {fc.SNAPSHOT_LIMIT} snapshots (VMware console)",
         "VMware → db-prod-01 → Snapshot Manager: delete the leftover snapshots.",
         lambda s: (lambda v: _ok(v.get("snapshots", 99) <= fc.SNAPSHOT_LIMIT, "short chain", f"{v.get('snapshots')} snapshots remain"))(cvl._view(s, cvl.DB))),
        ("backup", "Complete a VM backup of db-prod-01", "Commvault → Virtual Machines → db-prod-01 → Back up.",
         _final("cv-vmware-backup-stale-snapshots")),
    ],
    "cv-vmware-restore-deleted-vm": [
        ("restore", "Restore db-prod-01 into vCenter from Commvault", "Commvault → Virtual Machines → Restore VM, choose the recovery point.",
         lambda s: _ok(bool(cvl._view(s, cvl.DB).get("present")), "VM exists", "db-prod-01 does not exist in vCenter yet")),
        ("poweron", "Power on the restored VM", "VMware console → db-prod-01 → Power on.", _final("cv-vmware-restore-deleted-vm")),
    ],
    "cv-vmware-restore-clean-point": [
        ("stop", "Take the infected db-prod-01 out of service (VMware console)", "VMware → db-prod-01 → Power off.",
         lambda s: (lambda v: _ok(bool(v.get("restored_by")) or v.get("power") == "poweredOff", "stopped",
                                  "the infected db-prod-01 is still running"))(cvl._view(s, cvl.DB))),
        ("restore", "Restore db-prod-01 from the backup taken before the attack",
         "Commvault → Virtual Machines → Restore VM: check each recovery point's date before choosing.",
         lambda s: (lambda v: _ok(bool(v.get("restored_by")) and any(
             j.get("id") == v["restored_by"].get("job") and j.get("recovery_point") == min(
                 cvl._vm_points(s, cvl.DB), key=lambda p: p["created_ts"])["id"] for j in s.get("jobs", [])),
             "clean restore", "db-prod-01 has not been restored from the pre-attack backup"))(cvl._view(s, cvl.DB))),
        ("boot", "Power on the clean db-prod-01", "VMware console → db-prod-01 → Power on.",
         _final("cv-vmware-restore-clean-point")),
    ],
    "cv-vmware-project-protect-drill": [
        ("group", "Put all four VMs in the VMware-Prod VM group", "Commvault → Virtual Machines → Add to VM group.",
         lambda s: (lambda r: _ok(r[0], "grouped", r[1]))(cvl._all_in_group(s))),
        ("backup", "Complete a VM backup of each of the four VMs", "Back up each VM; read the reason if one is refused.",
         lambda s: (lambda r: _ok(r[0], "backed up", r[1]))(cvl._all_backed_up(s))),
        ("drill", "Restore db-prod-01 as a new VM named db-prod-01-drill", "Restore VM with a new name; do not overwrite.",
         lambda s: (lambda r: _ok(r[0], "restored", r[1]))(cvl._drill_restored(s))),
        ("boot", "Power on db-prod-01-drill and leave production running", "VMware console → db-prod-01-drill → Power on.",
         _final("cv-vmware-project-protect-drill")),
    ],
    "cv-vm-backup-missing-client": [
        ("register", "Register the migrated VM as a Commvault client", "Client Computers → Add client, then complete the registration.",
         lambda s: _ok(not (s.get("broken") or {}).get("missing_client"), "registered", "the new client has not been registered yet")),
        ("backup", "Complete a backup job", "Run a backup and wait for it to finish in Job Controller.",
         lambda s: _ok(not s.get("broken") and any(j.get("kind") == "backup" and j.get("status") == "completed" for j in s.get("jobs", [])),
                       "backed up", "no completed backup job yet")),
    ],
}


def has_tasks(slug: str) -> bool:
    from . import commvault_labs_ops
    return (slug or "").lower() in TASKS or commvault_labs_ops.LABS.has_lab(slug)


def task_results(state: dict, slug: str) -> list[dict] | None:
    tasks = TASKS.get((slug or "").lower())
    if tasks is None:
        return None
    out = []
    for tid, text, do, pred in tasks:
        try:
            done, detail = pred(state)
        except Exception as exc:  # a malformed state fails the task, never the check
            done, detail = False, f"could not evaluate this task ({exc.__class__.__name__})"
        out.append({"id": tid, "text": text, "do": do, "done": bool(done), "detail": "" if done else detail})
    return out

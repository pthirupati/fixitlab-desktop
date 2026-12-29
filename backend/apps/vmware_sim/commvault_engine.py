"""In-memory Commvault CommCell console simulator for backup/restore training labs.

Server-authoritative, session-cached (Django cache / Redis) mirror of a CommCell
console: clients, storage policies, subclients, backup + restore jobs with a
wall-clock timeline (pending -> running -> completed), media agents, and disk
libraries. When a VMware simulator session exists for the same lab session id,
its powered-on VMs are pulled in as CommCell clients (cross-tech backup lab);
otherwise a static web/db/app client trio is seeded so the console is never
empty.
"""

from __future__ import annotations

import copy
import hashlib
import json
import time
from typing import Any

from apps.vmware_sim import cloud_protect
from apps.labs.provisioner.simulation import company_env, sim_store

from . import commvault_ops as ops
from .commvault_v2_facades import apply_v2_action, ensure_v2, seed_v2

SESSION_TTL = 7200

# Wall-clock thresholds (seconds since a job was kicked off) for the
# pending -> running -> completed/failed timeline.
_JOB_RUNNING_AT = 2.0
_JOB_FINISH_AT = 6.0

# A day in seconds — retention is expressed in days but recovery points carry a
# wall-clock timestamp, so aging a point past its policy's retention in a test
# (or a long-lived session) is a plain arithmetic comparison.
_DAY = 86400.0


def _load(session_id: str) -> dict | None:
    return sim_store.load(session_id, "commvault")


def _save(session_id: str, entry: dict) -> None:
    sim_store.save(session_id, "commvault", entry)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _now() -> float:
    return time.time()


def _event(state: dict, message: str, severity: str = "info") -> None:
    entry = {"time": _now_iso(), "message": message, "severity": severity}
    state.setdefault("events", []).insert(0, entry)
    state.setdefault("activity_log", []).insert(0, entry)
    state["activity_log"] = state["activity_log"][:200]


# ---------------------------------------------------------------------------
# Job lifecycle (mirrors awx_engine's wall-clock job model): a launched backup
# or restore job carries `started_ts` and its status is derived purely from
# elapsed time, so every poll independently computes the correct status.
# ---------------------------------------------------------------------------

def _make_job(state: dict, *, kind: str, subclient: str, policy: str,
              job_type: str = "Full", will_fail: bool = False) -> dict:
    jobs = state.setdefault("jobs", [])
    new_id = max((int(j.get("id", 0)) for j in jobs), default=1000) + 1
    return {
        "id": new_id,
        "kind": kind,  # "backup" | "restore"
        "subclient": subclient,
        "policy": policy,
        "type": job_type,
        "status": "pending",
        "started": _now_iso(),
        "started_ts": _now(),
        "sim_ts": ops.sim_now(state),
        "finish_status": "failed" if will_fail else "completed",
        "size_gb": round(1.5 + (new_id % 7) * 0.8, 1),
        "progress": 0,
    }


def _advance_job(job: dict) -> bool:
    status = job.get("status")
    if status in ("completed", "failed", "killed"):
        return False
    started = job.get("started_ts")
    if started is None:
        return False
    elapsed = max(0.0, _now() - float(started))
    finish = job.get("finish_status") or "completed"
    if elapsed >= _JOB_FINISH_AT:
        new_status, progress = finish, 100
    elif elapsed >= _JOB_RUNNING_AT:
        span = _JOB_FINISH_AT - _JOB_RUNNING_AT
        frac = (elapsed - _JOB_RUNNING_AT) / span if span else 1.0
        new_status, progress = "running", min(99, int(frac * 100))
    else:
        new_status, progress = "pending", 0
    changed = new_status != status
    job["status"] = new_status
    job["progress"] = progress
    return changed


def _library_for_policy(state: dict, policy_name: str) -> dict | None:
    policy = next((p for p in state.get("storage_policies", []) if p.get("name") == policy_name), None)
    lib_name = (policy or {}).get("library")
    return next((l for l in state.get("libraries", []) if l.get("name") == lib_name), None)


def _library_free_gb(library: dict) -> float:
    """Space a job may still consume: capacity minus used minus the reserve.

    Commvault keeps writing to a mount path until its reserve space is reached
    (documentation.commvault.com, "Configuring Thresholds for Managed Disk Space"),
    so the reserve — not raw free space — is the cutoff.
    """
    return (float(library.get("capacity_gb") or 0) - float(library.get("used_gb") or 0)
            - float(library.get("reserve_gb") or 0))


def _backup_blocker(state: dict, job: dict) -> str:
    """Why a backup job cannot make progress right now ('' = nothing blocks it)."""
    if job.get("kind") != "backup":
        return ""
    library = _library_for_policy(state, job.get("policy") or "")
    if library and _library_free_gb(library) < float(job.get("size_gb") or 0):
        return (f"Waiting for resources: no free space on library {library['name']} "
                f"({max(_library_free_gb(library), 0):.0f} GB usable above reserve)")
    return ops.blocker(state, job)


def _advance_jobs(state: dict) -> bool:
    changed = False
    for job in state.get("jobs", []):
        if job.get("status") in ("completed", "failed", "killed"):
            continue
        broken_now = ops.fail_reason(state, job)
        if broken_now and job.get("status") in ("pending", "running", "waiting"):
            job.update(status="failed", finish_status="failed", fail_reason=broken_now, progress=0)
            job.pop("pending_point", None)
            job.pop("wait_reason", None)
            changed = True
            _event(state, f"Job {job['id']} failed: {broken_now}", "error")
            continue
        reason = _backup_blocker(state, job)
        if reason:
            # A blocked job holds in `waiting` and its timeline restarts the moment
            # the blocker clears, rather than finishing on wall-clock time alone.
            if job.get("status") != "waiting" or job.get("wait_reason") != reason:
                changed = True
                _event(state, f"Job {job['id']} {reason}", "warning")
            job["status"], job["wait_reason"], job["progress"] = "waiting", reason, 0
            job["started_ts"] = _now()
            continue
        if job.get("status") == "waiting":
            job.pop("wait_reason", None)
            job["status"] = "pending"
            job["started_ts"] = _now()
            changed = True
            _event(state, f"Job {job['id']} resumed — resources available", "info")
        if _advance_job(job):
            changed = True
            # Provenance is settled at completion, not at launch: a backup only
            # yields a recovery point if it actually finished, and a restore is
            # only verified against the media once its job has run out.
            if job.get("status") == "completed":
                if job.get("kind") == "backup" and job.get("pending_point"):
                    _complete_backup_job(state, job)
                elif job.get("kind") == "restore":
                    _complete_restore_job(state, job)
            elif job.get("status") == "failed" and job.get("fail_reason"):
                job.pop("pending_point", None)
                _event(state, f"Job {job['id']} failed: {job['fail_reason']}", "error")
    ops.refresh(state)
    ops.sweep_alerts(state)
    return changed


# ---------------------------------------------------------------------------
# Backup/restore provenance
#
# A completed backup writes a *recovery point*: a manifest of the subclient's
# content (path -> sha256 of the bytes that were protected) plus the job that
# produced it, the policy that governs its retention, and which copies hold it.
# A restore SELECTS a recovery point, materialises its files through the
# Linux-terminal bridge, then VERIFIES the materialised bytes against the
# manifest. Everything a restore can legitimately fail on — no point, expired
# by retention, copy unavailable, corrupt/incomplete backup — is decided from
# this data rather than hardcoded, so `will_fail` is a computed outcome.
# ---------------------------------------------------------------------------

def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _synthetic_file_body(client: str, path: str, generation: int) -> str:
    """Deterministic stand-in for the bytes a real agent would have protected.

    Deterministic per (client, path, generation) so a restore of generation N
    reproduces exactly the content backup N recorded — that reproducibility is
    the whole point of the manifest check.
    """
    return f"{client}:{path}:gen{generation}\n"


def _subclient_content(state: dict, client_name: str) -> list[str]:
    sub = next((s for s in state.get("subclients", []) if s.get("client") == client_name), None)
    return list((sub or {}).get("content") or [])


def _manifest_for(state: dict, client_name: str, generation: int) -> list[dict]:
    """Expand a subclient's content roots into per-file manifest entries."""
    entries = []
    for root in _subclient_content(state, client_name) or [f"/data/{client_name}"]:
        for leaf in ("index.dat", "records.db"):
            path = f"{root.rstrip('/')}/{leaf}"
            body = _synthetic_file_body(client_name, path, generation)
            entries.append({"path": path, "sha256": _sha256(body), "size": len(body)})
    return entries


def _policy_for(state: dict, name: str) -> dict | None:
    return next((p for p in state.get("storage_policies", []) if p.get("name") == name), None)


def _record_recovery_point(state: dict, *, job: dict, client_name: str,
                           policy_name: str, corrupt: bool = False,
                           incomplete: bool = False) -> dict:
    """Register the recovery point a completed backup leaves behind."""
    points = state.setdefault("recovery_points", [])
    generation = len(points) + 1
    manifest = _manifest_for(state, client_name, generation)
    if incomplete and len(manifest) > 1:
        # An aborted backup protected only part of the content set; the manifest
        # still advertises the full set, which is exactly what makes the
        # shortfall detectable at restore time.
        stored = [e["path"] for e in manifest[:-1]]
    else:
        stored = [e["path"] for e in manifest]
    point = {
        "id": f"rp-{job['id']}",
        "job_id": job["id"],
        "client": client_name,
        "policy": policy_name,
        "type": job.get("type") or "Full",
        "generation": generation,
        "created": _now_iso(),
        "created_ts": _now(),
        "manifest": manifest,
        # Paths actually written to media. Divergence from the manifest is the
        # "incomplete backup" fault.
        "stored_paths": stored,
        # Media-side corruption: the bytes on media no longer hash to what the
        # manifest recorded, so restore verification must reject them.
        "corrupt": bool(corrupt),
        "copies": ["primary"],
    }
    points.insert(0, point)
    return point


def _retention_days(state: dict, point: dict) -> int:
    policy = _policy_for(state, point.get("policy") or "")
    return int((policy or {}).get("retention_days") or 30)


def _is_expired(state: dict, point: dict, copy_name: str = "primary") -> bool:
    """Aged past its policy's retention → pruned from what is restorable.

    A selective copy can carry its own, longer retention (extended retention): read from that copy it outlives the primary."""
    created = point.get("created_ts")
    if created is None:
        return False
    days = _retention_days(state, point)
    if copy_name != "primary":
        days = max(days, ops.copy_retention_days(state, copy_name) or 0) if copy_name in (point.get("copies") or []) else days
    return (_now() - float(created)) > days * _DAY


def _restorable_points(state: dict, client_name: str, *,
                       copy_name: str = "primary") -> list[dict]:
    """Recovery points for a client that retention and copy placement still allow.

    Newest first. Retention and aux-copy placement are enforced here, which is
    what makes those settings affect what is restorable instead of being inert
    seed fields.
    """
    out = []
    for point in state.get("recovery_points", []):
        if point.get("client") != client_name:
            continue
        if _is_expired(state, point, copy_name):
            continue
        if copy_name not in (point.get("copies") or ["primary"]):
            continue
        out.append(point)
    return sorted(out, key=lambda p: float(p.get("created_ts") or 0), reverse=True)


def _select_recovery_point(state: dict, client_name: str, *,
                           point_id: str = "", job_id: Any = None,
                           before_ts: float | None = None,
                           copy_name: str = "primary") -> tuple[dict | None, str]:
    """Point-in-time selection. Returns (point, error-if-none)."""
    candidates = _restorable_points(state, client_name, copy_name=copy_name)
    if point_id:
        point = next((p for p in candidates if p.get("id") == point_id), None)
        return (point, "" if point else
                f"Recovery point {point_id} is not available on copy '{copy_name}'")
    if job_id is not None:
        point = next((p for p in candidates if str(p.get("job_id")) == str(job_id)), None)
        return (point, "" if point else
                f"No restorable recovery point from job {job_id} on copy '{copy_name}'")
    if before_ts is not None:
        # Point-in-time: newest recovery point at or before the requested instant.
        point = next((p for p in candidates
                      if float(p.get("created_ts") or 0) <= float(before_ts)), None)
        return (point, "" if point else
                "No recovery point exists at or before the requested point in time")
    point = candidates[0] if candidates else None
    if point:
        return point, ""
    if any(p.get("client") == client_name for p in state.get("recovery_points", [])):
        return None, (f"No restorable backup for {client_name} on copy '{copy_name}' — "
                      "every recovery point is expired or not on this copy")
    return None, f"No backup of {client_name} exists to restore from"


def _verify_restore(state: dict, point: dict, materialised: dict[str, str]) -> tuple[bool, str]:
    """Compare what the restore actually laid down against the manifest.

    Fails CLOSED: a missing path, a hash mismatch, or an empty materialisation
    all reject. This is the check whose absence let a restore that never wrote
    anything report success.
    """
    manifest = point.get("manifest") or []
    if not manifest:
        return False, "Recovery point has no manifest — nothing to verify against"
    missing, mismatched = [], []
    for entry in manifest:
        path = entry.get("path")
        if path not in materialised:
            missing.append(path)
            continue
        if _sha256(materialised[path]) != entry.get("sha256"):
            mismatched.append(path)
    if missing:
        return False, (f"Restore verification failed: {len(missing)} file(s) missing from the "
                       f"restored set (first: {missing[0]})")
    if mismatched:
        return False, (f"Restore verification failed: checksum mismatch on {len(mismatched)} "
                       f"file(s) (first: {mismatched[0]})")
    return True, f"Verified {len(manifest)} file(s) against the recovery point manifest"


def _materialise(state: dict, point: dict) -> dict[str, str]:
    """Produce the bytes a restore of this point puts back on the guest.

    Only `stored_paths` come back — a manifest entry that was never written to
    media cannot be materialised — and corrupt media yields bytes that will not
    hash to the manifest value.
    """
    stored = set(point.get("stored_paths") or [])
    out: dict[str, str] = {}
    for entry in point.get("manifest") or []:
        path = entry.get("path")
        if path not in stored:
            continue
        body = _synthetic_file_body(point.get("client") or "", path, point.get("generation") or 1)
        if point.get("corrupt"):
            body = body + "\x00CORRUPT"
        out[path] = body
    return out


def _complete_backup_job(state: dict, job: dict) -> None:
    """A backup that reached `completed` leaves a recovery point behind."""
    spec = job.pop("pending_point", None) or {}
    point = _record_recovery_point(
        state, job=job,
        client_name=spec.get("client") or "",
        policy_name=spec.get("policy") or "",
        corrupt=bool(spec.get("corrupt")),
        incomplete=bool(spec.get("incomplete")),
    )
    job["recovery_point"] = point["id"]
    ops.on_backup_complete(state, job, point)
    if spec.get("vm_spec"):
        point["vm_spec"] = spec["vm_spec"]
    # Protection is a consequence of a backup that finished, not of one launching.
    client = _find_client(state, spec.get("client") or "")
    if client:
        client["backup_health"] = "protected"
    broken = state.get("broken") or {}
    if broken.get("overdue_client") == spec.get("client"):
        broken.pop("overdue_client", None)
    library = _library_for_policy(state, spec.get("policy") or "")
    if library:
        library["used_gb"] = round(float(library.get("used_gb") or 0) + float(job.get("size_gb") or 0), 1)
    _event(state, f"Backup job {job['id']} completed — recovery point {point['id']} "
                  f"({len(point['stored_paths'])} file(s)) written to {point['policy']}", "success")


def _complete_restore_job(state: dict, job: dict) -> None:
    """A restore that reached `completed` must still pass verification.

    Verification runs against what the bridge recorded the restore as having
    materialised on the guest. It can flip the job to `failed`, which is the
    behaviour whose absence made every restore an automatic pass.
    """
    if job.get("verified") is not None:
        return
    if job.get("vm_restore"):
        from . import fabric_cv
        fabric_cv.complete_vm_restore(state, job)
        return
    point_id = job.get("recovery_point")
    point = next((p for p in state.get("recovery_points", []) if p.get("id") == point_id), None)
    if not point:
        job["status"] = "failed"
        job["finish_status"] = "failed"
        job["verified"] = False
        job["verify_message"] = "Recovery point no longer available at verification time"
        _event(state, f"Restore job {job['id']} failed: {job['verify_message']}", "error")
        return

    materialised = job.get("materialised") or {}
    ok, message = _verify_restore(state, point, materialised)
    job["verified"] = ok
    job["verify_message"] = message
    job["verified_files"] = len(materialised)
    if not ok:
        job["status"] = "failed"
        job["finish_status"] = "failed"
        _event(state, f"Restore job {job['id']} failed verification: {message}", "error")
        return
    _event(state, f"Restore job {job['id']} verified against {point['id']}: {message}", "success")
    # Only a VERIFIED restore clears the objective. Popping this at launch is
    # what previously let an unverified restore satisfy the grader.
    broken = state.get("broken") or {}
    if broken.get("needs_restore") == point.get("client"):
        broken.pop("needs_restore", None)


def _redact_internal(state: dict) -> None:
    """Drop verification bookkeeping from the client-facing state copy.

    The restored file bodies and the pending-point spec are how the server
    decides an outcome; shipping them to the browser on every poll would both
    bloat the payload and hand the learner the answer. The verdict
    (`verified` / `verify_message`) stays — that is console-visible detail.
    """
    for job in state.get("jobs", []):
        job.pop("materialised", None)
        job.pop("pending_point", None)
    for point in state.get("recovery_points", []):
        point.pop("corrupt", None)


def _sync_vmware(entry: dict, session_id: str, scenario_slug: str = "") -> bool:
    """Reflect the lab's VMware inventory in the CommCell (clients, VM view, VSA group); True when it changed."""
    from . import fabric_cv
    state = entry["state"]
    state.setdefault("session_id", str(session_id))
    known = {c.get("name") for c in state.get("clients", [])}
    changed = fabric_cv.sync(state, str(session_id), entry.get("scenario_slug") or scenario_slug)
    found = [c for c in state.get("clients", []) if c.get("source") == "VMware" and c.get("name") not in known]
    if found:
        _event(state, f"Discovered {len(found)} VMware client(s) via VSA proxy", "info")
    return changed


def _base_state() -> dict:
    return {
        "session": {"logged_in": False, "user": ""},
        "summary": {"version": "Commvault Command Center 11.36", "commcell": "fixitlab-cc"},
        "clients": [
            {"id": "c1", "name": "web01", "os": "Linux", "ip": "10.0.0.11", "status": "online", "backup_health": "protected", "source": "Static"},
            {"id": "c2", "name": "db01", "os": "Linux", "ip": "10.0.0.12", "status": "online", "backup_health": "overdue", "source": "Static"},
            {"id": "c3", "name": "app01", "os": "Windows", "ip": "10.0.0.13", "status": "offline", "backup_health": "unprotected", "source": "Static"},
        ],
        "storage_policies": [
            {"id": "sp1", "name": "Gold-Retention-30d", "enabled": True, "retention_days": 30, "library": "DiskLib-01"},
            {"id": "sp2", "name": "Silver-Retention-7d", "enabled": False, "retention_days": 7, "library": "DiskLib-01"},
        ],
        "subclients": [
            {"id": "sc1", "name": "default", "client": "web01", "policy": "Gold-Retention-30d", "content": ["/var/www"]},
            {"id": "sc2", "name": "default", "client": "db01", "policy": "Gold-Retention-30d", "content": ["/var/lib/mysql"]},
        ],
        "jobs": [
            {"id": 1001, "kind": "backup", "subclient": "default (web01)", "policy": "Gold-Retention-30d",
             "type": "Full", "status": "completed", "started": _now_iso(), "started_ts": _now() - 100,
             "finish_status": "completed", "size_gb": 4.2, "progress": 100},
        ],
        "media_agents": [
            {"name": "MA-01", "status": "online", "os": "Linux", "streams": 10, "free_space_gb": 1200},
            {"name": "MA-02", "status": "online", "os": "Linux", "streams": 8, "free_space_gb": 800},
        ],
        "libraries": [
            {"name": "DiskLib-01", "type": "Disk", "capacity_gb": 2000, "used_gb": 640, "reserve_gb": 50, "media_agent": "MA-01"},
            {"name": "CloudLib-S3", "type": "Cloud", "capacity_gb": 10000, "used_gb": 2100, "reserve_gb": 100, "media_agent": "MA-02"},
        ],
        "schedules": [
            {"id": "sch1", "name": "Daily-Full-web01", "client": "web01", "policy": "Gold-Retention-30d",
             "type": "Full", "cron": "0 2 * * *", "enabled": True},
            {"id": "sch2", "name": "Incremental-db01", "client": "db01", "policy": "Gold-Retention-30d",
             "type": "Incremental", "cron": "0 */6 * * *", "enabled": False},
        ],
        "aux_copies": [
            {"id": "ac1", "name": "Gold-to-Cloud", "source_policy": "Gold-Retention-30d",
             "dest_library": "CloudLib-S3", "status": "idle"},
        ],
        # Populated by _seed_recovery_points once the subclient content exists.
        "recovery_points": [],
        "activity_log": [],
        "goal": {"title": "Commvault backup lab", "objective": "Run a backup job for the client with overdue protection."},
        "broken": {"overdue_client": "db01"},
        "events": [],
        "cvx": ops.seed(),
        **seed_v2(),
    }


def _seed_recovery_points(state: dict) -> None:
    """Give the pre-seeded completed backup (job 1001) a real recovery point.

    Without this the console would open showing a successful historical backup
    that nothing could actually be restored from.
    """
    seed_job = next((j for j in state.get("jobs", []) if int(j.get("id", 0)) == 1001), None)
    if not seed_job or state.get("recovery_points"):
        return
    point = _record_recovery_point(
        state, job=seed_job, client_name="web01",
        policy_name=seed_job.get("policy") or "Gold-Retention-30d",
    )
    # Backdate to match the job it came from, so point-in-time selection has a
    # genuinely older point to choose between.
    point["created_ts"] = float(seed_job.get("started_ts") or _now()) - 100.0


def _apply_preset(state: dict, slug: str) -> None:
    slug = (slug or "").lower()
    from . import commvault_labs_ops
    if commvault_labs_ops.LABS.has_lab(slug):
        commvault_labs_ops.LABS.setup_lab(state, slug)
        return
    from .commvault_labs import setup_lab
    if setup_lab(state, slug):
        return
    from . import fabric_cv
    if fabric_cv.linked(slug):
        return  # planted by fabric_cv.sync once the VMware side exists
    if "restore" in slug:
        state["goal"] = {"title": "Restore data", "objective": "Restore web01 from a recovery point and pass restore verification."}
        state["broken"] = {"needs_restore": "web01"}
        if "corrupt" in slug or "verify" in slug:
            # The newest recovery point cannot be verified; the learner must
            # notice the failure and restore from the older good point instead.
            for point in state.get("recovery_points", []):
                if point.get("client") == "web01":
                    point["corrupt"] = True
                    break
            good = _record_recovery_point(
                state, job={"id": 1000, "type": "Full"}, client_name="web01",
                policy_name="Gold-Retention-30d",
            )
            # Older than the corrupt point, so "restore latest" hits the bad one
            # first and the learner has to select the earlier point explicitly.
            for point in state.get("recovery_points", []):
                if point.get("corrupt"):
                    good["created_ts"] = float(point.get("created_ts") or _now()) - 3600.0
                    break
            state["goal"]["objective"] = (
                "The latest backup of web01 fails restore verification. "
                "Restore from a recovery point that verifies clean."
            )
    elif "policy" in slug:
        state["goal"] = {"title": "Enable storage policy", "objective": "Enable the disabled Silver-Retention-7d storage policy."}
        state["broken"] = {"policy_disabled": "Silver-Retention-7d"}
    elif "subclient" in slug:
        state["goal"] = {"title": "Create subclient", "objective": "Create a subclient for app01 and assign it to a storage policy."}
        state["broken"] = {"missing_subclient": "app01"}
    elif "client" in slug and ("add" in slug or "register" in slug or "discover" in slug):
        state["goal"] = {"title": "Register client", "objective": "Add a new client to the CommCell and verify it comes online."}
        state["broken"] = {"missing_client": True}
    elif "schedule" in slug:
        state["goal"] = {"title": "Enable schedule", "objective": "Enable the disabled Incremental-db01 schedule."}
        state["broken"] = {"schedule_disabled": "Incremental-db01"}
    elif "aux" in slug or "copy" in slug:
        state["goal"] = {"title": "Run aux copy", "objective": "Start the Gold-to-Cloud auxiliary copy job."}
        state["broken"] = {"needs_aux_copy": "Gold-to-Cloud"}
    elif "backup" in slug or "job" in slug or "overdue" in slug:
        state["goal"] = {"title": "Fix overdue backup", "objective": "Run a backup job for db01 to clear its overdue protection status."}
        state["broken"] = {"overdue_client": "db01"}


def _ensure(session_id: str, slug: str = "") -> dict:
    entry = _load(session_id)
    if entry is None:
        state = _base_state()
        _seed_recovery_points(state)
        _apply_preset(state, slug)
        state["session_id"] = str(session_id)
        entry = {"session_id": str(session_id), "scenario_slug": slug, "state": state}
        _save(session_id, entry)
    return entry


_ensure_session = _ensure


@sim_store.locked
def get_state(session_id: str, scenario_slug: str = "") -> dict:
    entry = _ensure(session_id, scenario_slug)
    keys_before = set(entry["state"].keys())
    ensure_v2(entry["state"])
    if set(entry["state"].keys()) != keys_before:
        _save(session_id, entry)
    advanced = _advance_jobs(entry["state"])
    advanced = cloud_protect.run_due(entry["state"], str(session_id), _now_iso()) or advanced
    if _sync_vmware(entry, session_id, scenario_slug) or advanced:
        _save(session_id, entry)
    lab = _lab_block(entry["state"], entry.get("scenario_slug") or scenario_slug)
    ops.refresh(entry["state"])
    state = copy.deepcopy(entry["state"])
    _redact_internal(state)
    cloud_protect.view(state)
    if state.get("cvx"):
        state["cvx"] = ops.view(entry["state"])
    if lab:
        state["lab"] = lab
    try:
        from apps.labs.provisioner.simulation.server_identity import sync_commvault_clients
        sync_commvault_clients(session_id, state.get("clients") or [])
    except Exception:
        pass
    return {
        "session_id": str(session_id),
        "scenario_slug": entry.get("scenario_slug") or scenario_slug,
        "state": state,
        "goal": state.get("goal", {}),
        "events": state.get("events", []),
    }


@sim_store.locked
def drop_session(session_id: str) -> None:
    sim_store.delete(session_id, "commvault")


def _find_client(state: dict, ident: str) -> dict | None:
    return next((c for c in state.get("clients", []) if c.get("name") == ident or c.get("id") == ident), None)


def _resources(entry: dict) -> list[dict]:
    """Protected clients for the shared resource index; a VMware client depends on its VM (see sim_store)."""
    state = entry.get("state") or {}
    vms = {v["client"]: v for v in state.get("vmware_vms", [])}
    out = []
    for c in state.get("clients", []):
        view = vms.get(c.get("name"))
        if c.get("status") == "offline" or c.get("vm_present") is False:
            status = "down"
        elif c.get("backup_health") != "protected":
            status = "degraded"
        else:
            status = "up"
        deps = [f"vmware:vm:{view['name']}"] if view and view.get("present") else []
        out.append(sim_store.resource("commvault", "backup_client", c["name"], status, depends_on=deps,
                                      attrs={"backup_health": c.get("backup_health"), "source": c.get("source")}))
    out += [sim_store.resource("commvault", "recovery_copy", f"{p['engine']}:{p['kind']}:{p['name']}", "up")
            for p in state.get("cloud_points", [])]
    return out


@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    entry = _load(session_id)
    if not entry:
        return {"ok": False, "error": "Commvault session not found"}
    state = entry["state"]
    _advance_jobs(state)
    _sync_vmware(entry, session_id)
    broken = state.get("broken") or {}

    if action == "login":
        state["session"] = {"logged_in": True, "user": payload.get("user") or "admin"}
        _event(state, "Signed in to Command Center", "info")
        _save(session_id, entry)
        return {"ok": True, "message": "Logged in"}

    if not state.get("session", {}).get("logged_in"):
        return {"ok": False, "error": "Sign in to the Command Center first"}

    if action in cloud_protect.ACTIONS:
        result = cloud_protect.apply(state, str(session_id), action, payload, _now_iso())
        if result.get("ok") and action != "cloud_list":
            _event(state, result["message"], "success")
            _save(session_id, entry)
        return result

    if action == "run_backup":
        client_name = payload.get("client") or broken.get("overdue_client") or "db01"
        client = _find_client(state, client_name)
        subclient = next((s for s in state.get("subclients", []) if s.get("client") == client_name), None)
        if client and client.get("source") == "Static" and not subclient:
            # A configured client with no subclient has no content to protect.
            msg = f"Client {client_name} has no subclient — create one to define what is backed up"
            _event(state, f"Backup for {client_name} rejected: {msg}", "error")
            _save(session_id, entry)
            return {"ok": False, "error": msg}
        policy_name = (subclient or {}).get("policy") or payload.get("policy") or "Gold-Retention-30d"
        policy = _policy_for(state, policy_name)
        if policy is not None and not policy.get("enabled", True):
            msg = f"Storage policy {policy_name} is disabled — a backup cannot be written to it"
            _event(state, f"Backup for {client_name} rejected: {msg}", "error")
            _save(session_id, entry)
            return {"ok": False, "error": msg}
        if client and client.get("source") == "VMware":
            from . import fabric_cv
            reason = fabric_cv.blocker(state, client)
            if reason:
                _event(state, f"Backup for {client_name} rejected: {reason}", "error")
                _save(session_id, entry)
                return {"ok": False, "error": reason}
        gone = company_env.outage(session_id, client_name) or company_env.outage(session_id, (client or {}).get("ip") or "")
        if gone and (client or {}).get("source") == "VMware" and not gone.get("removed"):
            gone = None  # a powered-off VM is still backed up through the hypervisor
        offline = bool(gone) or (bool(client) and client.get("status") == "offline")
        ops_kind, ops_why = ops.launch_check(state, client_name, policy_name)
        job = _make_job(state, kind="backup", subclient=f"default ({client_name})", policy=policy_name,
                         job_type=payload.get("type") or "Full", will_fail=offline or ops_kind == "fail")
        if ops_kind == "fail":
            job["fail_reason"] = ops_why
        elif gone:
            job["fail_reason"] = f"Failed to connect to client {client_name}: {gone['reason']}"
        elif offline:
            job["fail_reason"] = f"Failed to connect to client {client_name} — check that its services are running"
        else:
            # Carried until the job completes, then turned into a recovery point.
            # `corrupt`/`incomplete` let a scenario seed a backup that will not
            # survive restore verification.
            job["pending_point"] = {
                "client": client_name,
                "policy": policy_name,
                "corrupt": bool(payload.get("corrupt")),
                "incomplete": bool(payload.get("incomplete")),
            }
            if client and client.get("source") == "VMware":
                from . import fabric_cv
                from . import engine as vmw
                vm_entry = vmw._load_session(str(session_id))
                job["pending_point"]["vm_spec"] = fabric_cv.vm_spec((vm_entry or {}).get("state") or {}, client_name)
        state.setdefault("jobs", []).insert(0, job)
        _event(state, f"Backup job {job['id']} started for {client_name}", "info")
        _save(session_id, entry)
        return {"ok": True, "message": "Backup job started", "job_id": job["id"]}

    if action == "restart_client_services":
        name = payload.get("client") or ""
        client = _find_client(state, name)
        if not client:
            return {"ok": False, "error": f"Client '{name}' not found"}
        net = (state.get("cvx") or {}).get("net", {}).get(client["name"]) or {}
        if net.get("managed"):
            net["services"] = "running"
            ops.refresh(state)
            if client.get("status") != "online":
                msg = f"Services restarted on {client['name']}, but the client is still unreachable: {client.get('net_reason')}"
                _event(state, msg, "warning")
                _save(session_id, entry)
                return {"ok": False, "error": msg}
            _event(state, f"Services restarted on {client['name']} — client is online", "success")
            _save(session_id, entry)
            return {"ok": True, "message": f"Client {client['name']} is online"}
        if client.get("status") == "online":
            return {"ok": False, "error": f"Client {client['name']} is already online"}
        client["status"] = "online"
        _event(state, f"Services restarted on {client['name']} — client is online", "success")
        _save(session_id, entry)
        return {"ok": True, "message": f"Client {client['name']} is online"}

    if action == "expand_library":
        name = payload.get("name") or ""
        library = next((l for l in state.get("libraries", []) if l.get("name") == name), None)
        if not library:
            return {"ok": False, "error": f"Library '{name}' not found"}
        try:
            add_gb = int(payload.get("add_gb") or 0)
        except (TypeError, ValueError):
            return {"ok": False, "error": "add_gb must be a whole number of GB"}
        if add_gb <= 0:
            return {"ok": False, "error": "add_gb must be positive"}
        library["capacity_gb"] = int(library.get("capacity_gb") or 0) + add_gb
        _event(state, f"Mount path of {add_gb} GB added to library {name}", "success")
        _save(session_id, entry)
        return {"ok": True, "message": f"Library {name} expanded by {add_gb} GB"}

    if action == "run_restore":
        client_name = payload.get("client") or broken.get("needs_restore") or "web01"
        copy_name = payload.get("copy") or "primary"
        blocked = ops.activity_block(state, "restore", client_name)
        if not blocked and (state.get("cvx") or {}).get("index", {}).get(client_name, "ok") != "ok":
            blocked = (f"The browse index of {client_name} is not available: rebuild the index before restoring "
                       "(Command Center -> Client -> Index)")
        if blocked:
            _event(state, f"Restore for {client_name} rejected: {blocked}", "error")
            _save(session_id, entry)
            return {"ok": False, "error": blocked}
        before_ts = payload.get("before_ts")
        if before_ts is not None:
            try:
                before_ts = float(before_ts)
            except (TypeError, ValueError):
                return {"ok": False, "error": "before_ts must be a unix timestamp"}
        point, err = _select_recovery_point(
            state, client_name,
            point_id=payload.get("recovery_point") or "",
            job_id=payload.get("from_job_id"),
            before_ts=before_ts,
            copy_name=copy_name,
        )
        if not point:
            # Refusing to launch is itself a real outcome: there is nothing on
            # media to restore from, so no job may claim success.
            _event(state, f"Restore for {client_name} rejected: {err}", "error")
            _save(session_id, entry)
            return {"ok": False, "error": err}

        target = (payload.get("dest_client") or "").strip() or client_name
        unreachable = ops.client_unreachable(state, target)
        down = company_env.outage(session_id, target) or company_env.outage(session_id, (_find_client(state, target) or {}).get("ip") or "")
        if not unreachable and down and (_find_client(state, target) or {}).get("source") != "VMware":
            unreachable = down["reason"]
        if not unreachable and (_find_client(state, target) or {}).get("status") == "offline":
            unreachable = "the client is offline"
        if unreachable:
            msg = f"Cannot restore to {target}: {unreachable}"
            _event(state, f"Restore for {client_name} rejected: {msg}", "error")
            _save(session_id, entry)
            return {"ok": False, "error": msg}
        job = _make_job(state, kind="restore", subclient=f"default ({client_name})",
                         policy=point.get("policy") or payload.get("policy") or "Gold-Retention-30d",
                         job_type="Restore", will_fail=False)
        job["recovery_point"] = point["id"]
        job["point_in_time"] = point.get("created")
        job["copy"] = copy_name
        dest_client = (payload.get("dest_client") or "").strip()
        dest_path = (payload.get("dest_path") or "").strip()
        if dest_client and dest_client != client_name and not _find_client(state, dest_client):
            _event(state, f"Restore rejected: destination client {dest_client} not found", "error")
            _save(session_id, entry)
            return {"ok": False, "error": f"Destination client '{dest_client}' not found"}
        job["dest_client"] = dest_client or client_name
        job["dest_path"] = dest_path
        job["in_place"] = (job["dest_client"] == client_name and not dest_path) or bool(payload.get("overwrite"))
        if (state.get("cvx") or {}).get("restores") is not None:
            state["cvx"]["restores"].append({"job": job["id"], "client": client_name, "point": point["id"],
                                             "dest_client": job["dest_client"], "dest_path": dest_path,
                                             "in_place": job["in_place"]})
        materialised = _materialise(state, point)
        job["materialised"] = materialised
        state.setdefault("jobs", []).insert(0, job)
        _event(state, f"Restore job {job['id']} started for {client_name} from "
                      f"{point['id']} ({point.get('created')}, copy {copy_name})", "info")
        _save(session_id, entry)
        try:
            from apps.labs.provisioner.simulation import commvault_bridge
            commvault_bridge.record_restore_files(
                str(session_id), sorted(materialised), client=client_name,
                job_id=job["id"], contents=materialised,
            )
        except Exception:
            # A bridge that did not accept the write means the guest never got
            # the files; leave a breadcrumb rather than swallowing it silently.
            _event(state, f"Restore job {job['id']} could not stage files to the guest", "warning")
        return {"ok": True, "message": f"Restore job started from {point['id']}",
                "job_id": job["id"], "recovery_point": point["id"],
                "point_in_time": point.get("created")}

    if action == "vsa_add_vm":
        from . import fabric_cv
        result = fabric_cv.add_vm_to_group(state, payload)
        if result.get("ok"):
            _event(state, result["message"], "success")
            _save(session_id, entry)
        return result

    if action == "restore_vm":
        from . import fabric_cv

        def _vm_job(point: dict, plan: dict) -> dict:
            job = _make_job(state, kind="restore", subclient=f"default ({point.get('client')})",
                            policy=point.get("policy") or "Gold-Retention-30d", job_type="Restore", will_fail=False)
            job["recovery_point"] = point["id"]
            job["point_in_time"] = point.get("created")
            job["copy"] = payload.get("copy") or "primary"
            state.setdefault("jobs", []).insert(0, job)
            _event(state, f"VM restore job {job['id']} started: {point.get('client')} -> {plan['name']} "
                          f"on {plan['datastore']} from {point['id']}", "info")
            return job

        result = fabric_cv.restore_vm(state, str(session_id), payload, _vm_job)
        if not result.get("ok"):
            _event(state, f"VM restore rejected: {result['error']}", "error")
        _save(session_id, entry)
        return result

    if action == "create_subclient":
        client_name = payload.get("client") or broken.get("missing_subclient") or "app01"
        name = payload.get("name") or "default"
        policy = payload.get("policy") or "Gold-Retention-30d"
        content = payload.get("content") or ["/data"]
        sc_id = f"sc{len(state.get('subclients', [])) + 1}"
        state.setdefault("subclients", []).append(
            {"id": sc_id, "name": name, "client": client_name, "policy": policy, "content": content}
        )
        if broken.get("missing_subclient") == client_name:
            broken.pop("missing_subclient", None)
        _event(state, f"Subclient {name} created for {client_name}", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Subclient created", "subclient_id": sc_id}

    if action == "add_client":
        name = (payload.get("name") or "new-client").strip()
        cid = f"c{len(state.get('clients', [])) + 1}"
        state.setdefault("clients", []).append({
            "id": cid, "name": name, "os": payload.get("os") or "Linux",
            "ip": payload.get("ip") or "", "status": "online",
            "backup_health": "unprotected", "source": "Static",
        })
        broken.pop("missing_client", None)
        _event(state, f"Client {name} added to CommCell", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Client added", "client_id": cid}

    if action == "enable_policy":
        name = payload.get("name") or broken.get("policy_disabled") or ""
        policy = next((p for p in state.get("storage_policies", []) if p.get("name") == name or p.get("id") == name), None)
        if not policy:
            return {"ok": False, "error": f"Storage policy '{name}' not found"}
        policy["enabled"] = True
        if broken.get("policy_disabled") == policy["name"]:
            broken.pop("policy_disabled", None)
        _event(state, f"Storage policy {policy['name']} enabled", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Storage policy enabled"}

    if action == "set_retention":
        name = payload.get("name") or ""
        policy = next((p for p in state.get("storage_policies", []) if p.get("name") == name or p.get("id") == name), None)
        if not policy:
            return {"ok": False, "error": f"Storage policy '{name}' not found"}
        days = int(payload.get("retention_days") or policy.get("retention_days") or 30)
        policy["retention_days"] = days
        _event(state, f"Retention for {policy['name']} set to {days} days", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Retention updated"}

    if action == "kill_job":
        job_id = int(payload.get("job_id") or 0)
        job = next((j for j in state.get("jobs", []) if int(j.get("id", 0)) == job_id), None)
        if not job:
            return {"ok": False, "error": f"Job {job_id} not found"}
        if job.get("status") in ("completed", "failed", "killed"):
            return {"ok": False, "error": "Job already finished"}
        job["status"] = "killed"
        job["progress"] = job.get("progress") or 0
        _event(state, f"Job {job_id} killed by operator", "warning")
        _save(session_id, entry)
        return {"ok": True, "message": "Job killed"}

    if action == "enable_schedule":
        name = payload.get("name") or broken.get("schedule_disabled") or ""
        sch = next((s for s in state.get("schedules", []) if s.get("name") == name or s.get("id") == name), None)
        if not sch:
            return {"ok": False, "error": f"Schedule '{name}' not found"}
        sch["enabled"] = True
        if broken.get("schedule_disabled") == sch["name"]:
            broken.pop("schedule_disabled", None)
        _event(state, f"Schedule {sch['name']} enabled", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Schedule enabled"}

    if action == "create_schedule":
        name = (payload.get("name") or "New-Schedule").strip()
        sch_id = f"sch{len(state.get('schedules', [])) + 1}"
        state.setdefault("schedules", []).append({
            "id": sch_id, "name": name,
            "client": payload.get("client") or "web01",
            "policy": payload.get("policy") or "Gold-Retention-30d",
            "type": payload.get("type") or "Incremental",
            "cron": payload.get("cron") or "0 1 * * *",
            "enabled": True,
        })
        _event(state, f"Schedule {name} created", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Schedule created", "id": sch_id}

    if action == "run_aux_copy":
        name = payload.get("name") or broken.get("needs_aux_copy") or "Gold-to-Cloud"
        aux = next((a for a in state.get("aux_copies", []) if a.get("name") == name or a.get("id") == name), None)
        if not aux:
            return {"ok": False, "error": f"Aux copy '{name}' not found"}
        pre_kind, pre_why = ops.aux_check(state, aux)
        if pre_kind:
            fjob = _make_job(state, kind="aux_copy", subclient=aux["name"], policy=aux.get("source_policy") or "",
                             job_type="AuxCopy", will_fail=True)
            fjob["fail_reason"] = pre_why
            state.setdefault("jobs", []).insert(0, fjob)
            _event(state, f"Auxiliary copy {aux['name']} could not run: {pre_why}", "error")
            _save(session_id, entry)
            return {"ok": False, "error": pre_why, "job_id": fjob["id"]}
        aux["status"] = "running"
        job = _make_job(state, kind="aux_copy", subclient=aux["name"], policy=aux.get("source_policy") or "",
                         job_type="AuxCopy", will_fail=False)
        state.setdefault("jobs", []).insert(0, job)
        # An aux copy is what puts recovery points on the secondary copy, so it
        # is the reason a restore from that copy can succeed at all.
        copy_label = aux.get("dest_library") or aux["name"]
        copied = 0
        selected = {p["id"] for p in ops.selective_pick(state, aux)} if aux.get("select") in ("monthly_full", "weekly_full") else None
        if selected is not None:
            copy_label = aux["name"]
        for point in state.get("recovery_points", []):
            if point.get("policy") != aux.get("source_policy"):
                continue
            if selected is not None and point["id"] not in selected:
                continue
            copies = point.setdefault("copies", ["primary"])
            if copy_label not in copies:
                copies.append(copy_label)
                copied += 1
        aux["copied_points"] = copied
        _event(state, f"Aux copy {aux['name']} placed {copied} recovery point(s) on {copy_label}", "info")
        if broken.get("needs_aux_copy") == aux["name"]:
            broken.pop("needs_aux_copy", None)
        _event(state, f"Auxiliary copy {aux['name']} started (job {job['id']})", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Aux copy started", "job_id": job["id"]}

    if action == "add_media_agent":
        name = (payload.get("name") or "MA-new").strip()
        state.setdefault("media_agents", []).append({
            "name": name, "status": "online", "os": payload.get("os") or "Linux",
            "streams": int(payload.get("streams") or 8), "free_space_gb": int(payload.get("free_space_gb") or 500),
        })
        _event(state, f"Media agent {name} registered", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Media agent added"}

    if action == "create_library":
        name = (payload.get("name") or "DiskLib-new").strip()
        state.setdefault("libraries", []).append({
            "name": name, "type": payload.get("type") or "Disk",
            "capacity_gb": int(payload.get("capacity_gb") or 1000), "used_gb": 0,
            "media_agent": payload.get("media_agent") or "MA-01",
        })
        _event(state, f"Library {name} created", "success")
        _save(session_id, entry)
        return {"ok": True, "message": "Library created"}

    ops_res = ops.apply(state, action, payload)
    if ops_res is not None:
        _advance_jobs(state)
        _save(session_id, entry)
        return ops_res

    ensure_v2(state)
    v2 = apply_v2_action(state, action, payload)
    if v2 is not None:
        if v2.get("ok"):
            _event(state, v2.get("message") or action, "success")
            _save(session_id, entry)
        return v2

    return {"ok": False, "error": f"Unknown action: {action}"}


# Per-key grader feedback. The broken dict stores bare targets (a client name,
# a policy name) and sometimes just True, so the value cannot be echoed the way
# azure_engine echoes its human-readable reasons.
_BROKEN_REASONS: dict[str, str] = {
    "overdue_client": "client {target} is still overdue for a backup — run one to completion",
    "needs_restore": "a restore for {target} has not been run to completion yet",
    "policy_disabled": "storage policy {target} is still disabled — enable it",
    "missing_subclient": "the subclient for {target} has not been created yet",
    "missing_client": "the new client has not been registered yet",
    "schedule_disabled": "schedule {target} is still disabled — enable it",
    "needs_aux_copy": "aux copy {target} has not been run yet",
}


def _describe_broken(broken: dict) -> str:
    """Name every outstanding objective, not just the first.

    Presets currently seed a single key each, but joining rather than taking
    next(iter(...)) means a future multi-key preset cannot silently hide half
    the remaining work.
    """
    parts = []
    for kind, target in broken.items():
        template = _BROKEN_REASONS.get(kind)
        if template is None:
            # Unknown key: still fail CLOSED, and name the key so a missing
            # template surfaces as a reportable gap rather than a silent pass.
            parts.append(f"unresolved objective ({kind})")
        else:
            parts.append(template.format(target=target))
    return "; ".join(parts)


def _lab_block(state: dict, slug: str) -> dict | None:
    from . import commvault_labs_ops
    if commvault_labs_ops.LABS.has_lab(slug):
        return commvault_labs_ops.LABS.lab_block(state, slug)
    from .commvault_tasks import task_results
    tasks = task_results(state, slug)
    if tasks is None:
        return None
    return {"tasks": tasks, "done": sum(1 for t in tasks if t["done"]), "total": len(tasks)}


@sim_store.locked
def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    entry = _load(session_id)
    if not entry:
        return None
    from .commvault_tasks import task_results
    from . import commvault_labs_ops
    state = entry["state"]
    advanced = _advance_jobs(state)
    if _sync_vmware(entry, session_id, scenario_slug) or advanced:
        _save(session_id, entry)
    key = scenario_slug or entry.get("scenario_slug") or ""
    if commvault_labs_ops.LABS.has_lab(key):
        return commvault_labs_ops.LABS.task_results(state, key)
    return task_results(state, key)


def validate_commvault_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return False, "This lab has no per-task checks"
    task = next((t for t in results if t["id"] == task_id), None)
    if not task:
        return False, f"Unknown task {task_id}"
    return (True, "Task complete") if task["done"] else (False, task["detail"] or "Not done yet")


@sim_store.locked
def validate_commvault_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    entry = _load(session_id)
    if not entry:
        return False, "No Commvault session"
    state = entry["state"]
    advanced = _advance_jobs(state)
    if _sync_vmware(entry, session_id, scenario_slug) or advanced:
        _save(session_id, entry)
    broken = state.get("broken") or {}
    slug = (scenario_slug or entry.get("scenario_slug") or "").lower()

    from . import commvault_labs_ops
    if commvault_labs_ops.LABS.has_lab(slug):
        return commvault_labs_ops.LABS.validate(state, slug)

    from .commvault_vmware_labs import validate_lab as validate_vmware_lab
    verdict = validate_vmware_lab(state, slug)
    if verdict is not None:
        return verdict
    from .commvault_labs import validate_lab
    verdict = validate_lab(state, slug)
    if verdict is not None:
        return verdict

    if "restore" in slug:
        restores = [j for j in state.get("jobs", []) if j.get("kind") == "restore"]
        verified = next((j for j in restores
                         if j.get("status") == "completed" and j.get("verified") is True), None)
        if verified:
            return True, (f"Restore job {verified['id']} verified against "
                          f"{verified.get('recovery_point')}: {verified.get('verify_message')}")
        # Fail CLOSED, and say WHY: a restore that ran but did not verify is the
        # exact silent pass this grader used to accept.
        failed = next((j for j in restores if j.get("verified") is False), None)
        if failed:
            return False, (f"Restore job {failed['id']} did not verify: "
                           f"{failed.get('verify_message') or 'verification failed'}")
        if restores:
            return False, "Restore job has not finished verifying yet"
        return False, "Run a restore job to completion"
    if "policy" in slug:
        name = broken.get("policy_disabled")
        if name:
            policy = next((p for p in state.get("storage_policies", []) if p.get("name") == name), None)
            if not policy or not policy.get("enabled"):
                return False, f"Enable storage policy {name}"
        return True, "Storage policy enabled"
    if "subclient" in slug:
        if broken.get("missing_subclient"):
            return False, "Create the missing subclient"
        return True, "Subclient created"
    if "client" in slug and ("add" in slug or "register" in slug or "discover" in slug):
        if broken.get("missing_client"):
            return False, "Register a new client"
        return True, "Client registered"

    if broken:
        return False, f"Commvault lab not complete: {_describe_broken(broken)}"
    ok = any(j.get("kind") == "backup" and j.get("status") == "completed" for j in state.get("jobs", []))
    if not ok:
        return False, "Run a backup job to completion"
    return True, "Commvault lab objectives met"


sim_store.register("commvault", prefix="commvault_session", ttl=SESSION_TTL, resources=_resources, drop=drop_session)

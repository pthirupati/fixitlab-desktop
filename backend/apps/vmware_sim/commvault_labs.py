"""Per-lab setup and grading for the Commvault CommCell simulator.

Each lab is registered under its exact scenario slug with its own planted fault and its own
grader. Graders read the engine's world model (jobs, recovery points, library capacity, policy
retention) and never a marker file or a slug substring, so one lab's fix cannot satisfy another.
Every grader fails CLOSED and names what is still wrong.

What is modelled vs. real Commvault (also stated in each scenario's `limitations`):
- Backup of an unreachable client fails; a library at its reserve space makes jobs wait for
  resources (documentation.commvault.com: "Configuring Thresholds for Managed Disk Space").
- A storage policy "enabled" flag is a simulator simplification; real Commvault disables at the
  copy / activity-control level.
- Retention expiry is treated as immediate. Real Commvault removes aged data in the next
  data-aging pass, after which lengthening retention does NOT bring it back.
- Restore from a chosen copy fails if the data is not on that copy (copy precedence).
"""

from __future__ import annotations

from typing import Callable

_DAY = 86400.0

Validator = Callable[[dict], tuple[bool, str]]


def _jobs(state: dict, kind: str, *, client: str = "", status: str = "") -> list[dict]:
    out = []
    for job in state.get("jobs", []):
        if job.get("kind") != kind:
            continue
        if client and job.get("subclient") != f"default ({client})":
            continue
        if status and job.get("status") != status:
            continue
        out.append(job)
    return out


def _client(state: dict, name: str) -> dict:
    return next((c for c in state.get("clients", []) if c.get("name") == name), {})


def _policy(state: dict, name: str) -> dict:
    return next((p for p in state.get("storage_policies", []) if p.get("name") == name), {})


def _library(state: dict, name: str) -> dict:
    return next((l for l in state.get("libraries", []) if l.get("name") == name), {})


def _point(state: dict, point_id: str) -> dict:
    return next((p for p in state.get("recovery_points", []) if p.get("id") == point_id), {})


def _verified_restore(state: dict, client: str) -> dict | None:
    return next((j for j in _jobs(state, "restore", client=client, status="completed")
                 if j.get("verified") is True), None)


def _restore_failure(state: dict, client: str) -> str:
    restores = _jobs(state, "restore", client=client)
    failed = next((j for j in restores if j.get("verified") is False), None)
    if failed:
        return f"restore job {failed['id']} did not verify: {failed.get('verify_message')}"
    if restores:
        return "the restore job has not finished verifying yet"
    return "no restore has been run for " + client


# ── cv-backup-client-offline ────────────────────────────────────────────────

def _setup_client_offline(state: dict) -> None:
    db01 = _client(state, "db01")
    db01.update(status="offline", backup_health="overdue")
    state["broken"] = {"overdue_client": "db01"}
    state["goal"] = {"title": "db01 backup failing",
                     "objective": "db01's backups fail to connect. Bring db01 back online, "
                                  "then complete a backup so it is protected again."}


def _validate_client_offline(state: dict) -> tuple[bool, str]:
    if _client(state, "db01").get("status") != "online":
        return False, "db01 is still offline — its services must be running before a backup can reach it"
    done = [j for j in _jobs(state, "backup", client="db01", status="completed") if j.get("recovery_point")]
    if not done:
        failed = _jobs(state, "backup", client="db01", status="failed")
        hint = " (the earlier attempt failed because the client was unreachable)" if failed else ""
        return False, f"no completed backup of db01 yet{hint} — run one now that it is online"
    if _client(state, "db01").get("backup_health") != "protected":
        return False, "db01 is not reported as protected"
    return True, f"db01 is online and job {done[0]['id']} completed with recovery point {done[0]['recovery_point']}"


# ── cv-backup-policy-disabled ───────────────────────────────────────────────

def _setup_policy_disabled(state: dict) -> None:
    for sub in state.get("subclients", []):
        if sub.get("client") == "db01":
            sub["policy"] = "Silver-Retention-7d"
    _client(state, "db01")["backup_health"] = "overdue"
    state["broken"] = {"overdue_client": "db01", "policy_disabled": "Silver-Retention-7d"}
    state["goal"] = {"title": "db01 backups rejected",
                     "objective": "db01's subclient is bound to Silver-Retention-7d and backups are being "
                                  "refused. Restore service and complete a backup."}


def _validate_policy_disabled(state: dict) -> tuple[bool, str]:
    if not _policy(state, "Silver-Retention-7d").get("enabled"):
        return False, "storage policy Silver-Retention-7d is still disabled — backups cannot be written to it"
    done = [j for j in _jobs(state, "backup", client="db01", status="completed")
            if j.get("policy") == "Silver-Retention-7d" and j.get("recovery_point")]
    if not done:
        return False, "no completed backup of db01 on Silver-Retention-7d yet — run one now that the policy is enabled"
    return True, f"Silver-Retention-7d is enabled and job {done[0]['id']} wrote recovery point {done[0]['recovery_point']}"


# ── cv-backup-library-full ──────────────────────────────────────────────────

def _setup_library_full(state: dict) -> None:
    lib = _library(state, "DiskLib-01")
    lib.update(capacity_gb=2000, used_gb=1985, reserve_gb=50)
    _client(state, "db01")["backup_health"] = "overdue"
    state["broken"] = {"overdue_client": "db01"}
    state["goal"] = {"title": "db01 backup stuck waiting",
                     "objective": "db01's backup job never starts — it waits for resources. Find out why "
                                  "and get a backup to complete."}


def _validate_library_full(state: dict) -> tuple[bool, str]:
    lib = _library(state, "DiskLib-01")
    stuck = _jobs(state, "backup", client="db01", status="waiting")
    if stuck:
        return False, f"job {stuck[0]['id']} is still waiting: {stuck[0].get('wait_reason')}"
    done = [j for j in _jobs(state, "backup", client="db01", status="completed") if j.get("recovery_point")]
    if not done:
        return False, "no completed backup of db01 yet — start one (or let the waiting job resume)"
    free = float(lib.get("capacity_gb") or 0) - float(lib.get("used_gb") or 0)
    if free < float(lib.get("reserve_gb") or 0):
        return False, f"library DiskLib-01 is still below its {lib.get('reserve_gb')} GB reserve ({free:.0f} GB free)"
    return True, f"job {done[0]['id']} completed; DiskLib-01 has {free:.0f} GB free above its reserve"


# ── cv-restore-corrupt-latest ───────────────────────────────────────────────

def _setup_restore_corrupt(state: dict) -> None:
    from . import commvault_engine as eng
    newest = next((p for p in state.get("recovery_points", []) if p.get("client") == "web01"), None)
    if newest:
        newest["corrupt"] = True
    good = eng._record_recovery_point(state, job={"id": 1000, "type": "Full"}, client_name="web01",
                                      policy_name="Gold-Retention-30d")
    good["created_ts"] = float((newest or {}).get("created_ts") or eng._now()) - 3600.0
    good["created"] = eng.time.strftime("%Y-%m-%dT%H:%M:%SZ", eng.time.gmtime(good["created_ts"]))
    state["broken"] = {"needs_restore": "web01"}
    state["goal"] = {"title": "web01 restore fails verification",
                     "objective": "The newest web01 backup fails restore verification. Restore web01 from a "
                                  "recovery point that verifies clean."}


def _validate_restore_corrupt(state: dict) -> tuple[bool, str]:
    job = _verified_restore(state, "web01")
    if job:
        return True, f"restore job {job['id']} verified against {job.get('recovery_point')}: {job.get('verify_message')}"
    return False, _restore_failure(state, "web01")


# ── cv-restore-retention-expired ────────────────────────────────────────────

def _setup_retention_expired(state: dict) -> None:
    from . import commvault_engine as eng
    for point in state.get("recovery_points", []):
        if point.get("client") == "web01":
            point["created_ts"] = eng._now() - 12 * _DAY
            point["created"] = eng.time.strftime("%Y-%m-%dT%H:%M:%SZ", eng.time.gmtime(point["created_ts"]))
    _policy(state, "Gold-Retention-30d")["retention_days"] = 7
    state["broken"] = {"needs_restore": "web01"}
    state["goal"] = {"title": "web01 restore finds nothing",
                     "objective": "A restore of web01 is rejected although backups exist. The data policy "
                                  "requires 30-day retention. Fix the cause, then restore web01."}


def _validate_retention_expired(state: dict) -> tuple[bool, str]:
    days = int(_policy(state, "Gold-Retention-30d").get("retention_days") or 0)
    if days < 30:
        return False, f"Gold-Retention-30d retains {days} days — the data policy requires 30"
    job = _verified_restore(state, "web01")
    if not job:
        return False, _restore_failure(state, "web01")
    point = _point(state, job.get("recovery_point") or "")
    import time
    if float(point.get("created_ts") or time.time()) > time.time() - 10 * _DAY:
        return False, "the restore used a recent point — restore the aged recovery point the retention change recovered"
    return True, f"retention is {days} days and restore job {job['id']} verified the aged point {point.get('id')}"


# ── cv-restore-secondary-copy ───────────────────────────────────────────────

def _setup_secondary_copy(state: dict) -> None:
    state["broken"] = {"needs_aux_copy": "Gold-to-Cloud", "needs_restore": "web01"}
    state["goal"] = {"title": "DR copy missing",
                     "objective": "The DR runbook requires web01 to be restorable from the cloud copy "
                                  "(CloudLib-S3), but the aux copy has never run. Create the copy, then "
                                  "restore web01 from it."}


def _validate_secondary_copy(state: dict) -> tuple[bool, str]:
    on_cloud = [p for p in state.get("recovery_points", [])
                if p.get("client") == "web01" and "CloudLib-S3" in (p.get("copies") or [])]
    if not on_cloud:
        return False, "no web01 recovery point exists on CloudLib-S3 — run the Gold-to-Cloud aux copy first"
    job = next((j for j in _jobs(state, "restore", client="web01", status="completed")
                if j.get("verified") is True and j.get("copy") == "CloudLib-S3"), None)
    if job:
        return True, f"restore job {job['id']} verified from copy CloudLib-S3 (point {job.get('recovery_point')})"
    other = _verified_restore(state, "web01")
    if other:
        return False, f"restore job {other['id']} read the {other.get('copy') or 'primary'} copy — the runbook requires CloudLib-S3"
    return False, _restore_failure(state, "web01")


# ── cv-subclient-content-gap ────────────────────────────────────────────────

_APP_ROOT = "/opt/app/data"


def _setup_subclient_gap(state: dict) -> None:
    app01 = _client(state, "app01")
    app01.update(status="online", backup_health="unprotected", os="Linux")
    state["subclients"] = [s for s in state.get("subclients", []) if s.get("client") != "app01"]
    state["broken"] = {"missing_subclient": "app01"}
    state["goal"] = {"title": "app01 is not protected",
                     "objective": f"app01 keeps its data in {_APP_ROOT} but has no subclient. Define what is "
                                  "backed up, take a backup, and prove the data is restorable."}


def _validate_subclient_gap(state: dict) -> tuple[bool, str]:
    sub = next((s for s in state.get("subclients", []) if s.get("client") == "app01"), None)
    if not sub:
        return False, "app01 has no subclient — create one covering " + _APP_ROOT
    if not any(str(c).rstrip("/") == _APP_ROOT for c in sub.get("content") or []):
        return False, f"app01's subclient content {sub.get('content')} does not include {_APP_ROOT}"
    covering = [p for p in state.get("recovery_points", []) if p.get("client") == "app01"
                and any(e.get("path", "").startswith(_APP_ROOT + "/") for e in p.get("manifest") or [])]
    if not covering:
        return False, f"no completed backup of app01 contains {_APP_ROOT} yet — run one"
    job = _verified_restore(state, "app01")
    if not job:
        return False, "backup exists, but " + _restore_failure(state, "app01")
    return True, f"{_APP_ROOT} is protected and restore job {job['id']} verified it"


LABS: dict[str, tuple[Callable[[dict], None], Validator]] = {
    "cv-backup-client-offline": (_setup_client_offline, _validate_client_offline),
    "cv-backup-policy-disabled": (_setup_policy_disabled, _validate_policy_disabled),
    "cv-backup-library-full": (_setup_library_full, _validate_library_full),
    "cv-restore-corrupt-latest": (_setup_restore_corrupt, _validate_restore_corrupt),
    "cv-restore-retention-expired": (_setup_retention_expired, _validate_retention_expired),
    "cv-restore-secondary-copy": (_setup_secondary_copy, _validate_secondary_copy),
    "cv-subclient-content-gap": (_setup_subclient_gap, _validate_subclient_gap),
}


def setup_lab(state: dict, slug: str) -> bool:
    lab = LABS.get((slug or "").lower())
    if not lab:
        return False
    lab[0](state)
    return True


def validate_lab(state: dict, slug: str) -> tuple[bool, str] | None:
    lab = LABS.get((slug or "").lower())
    return lab[1](state) if lab else None

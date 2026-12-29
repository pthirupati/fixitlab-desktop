"""Thread-safe registry of long-running background jobs (model pull, installs, updates).

The UI polls `GET /api/desktop/jobs/<id>/` for a progress bar. One job per `kind`
may run at a time, so a double-click can never start two downloads.
"""
from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field

_lock = threading.Lock()
_jobs: dict[str, "Job"] = {}
_MAX_KEPT = 50


logger = logging.getLogger(__name__)

class Cancelled(Exception):
    pass


@dataclass
class Job:
    id: str
    kind: str
    state: str = "running"      # running | done | error | cancelled
    percent: float = 0.0
    message: str = ""
    error: str = ""
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    cancel_requested: bool = False
    tag: str = ""               # what is being fetched, when a kind can have more than one target

    def checkpoint(self) -> None:
        """Called between chunks of a download: stops the job here if the learner cancelled it."""
        if self.cancel_requested:
            raise Cancelled()

    def update(self, percent: float | None = None, message: str | None = None) -> None:
        with _lock:
            if percent is not None:
                self.percent = max(0.0, min(100.0, round(percent, 1)))
            if message is not None:
                self.message = message

    def finish(self, message: str = "") -> None:
        with _lock:
            self.state, self.percent, self.finished_at = "done", 100.0, time.time()
            if message:
                self.message = message

    def fail(self, error: str) -> None:
        with _lock:
            self.state, self.error, self.finished_at = "error", error[:300], time.time()

    def to_dict(self) -> dict:
        with _lock:
            return asdict(self)


def start(kind: str, target, *args, tag: str = "", **kwargs) -> Job:
    """Run `target(job, *args, **kwargs)` in a daemon thread. Returns the running
    job for `kind` if one already exists instead of starting a second."""
    with _lock:
        for j in _jobs.values():
            if j.kind == kind and j.state == "running":
                return j
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, tag=tag)
        _jobs[job.id] = job
        if len(_jobs) > _MAX_KEPT:
            for jid in sorted(_jobs, key=lambda k: _jobs[k].started_at)[: len(_jobs) - _MAX_KEPT]:
                if _jobs[jid].state != "running":
                    del _jobs[jid]

    def runner():
        try:
            target(job, *args, **kwargs)
            if job.state == "running":
                job.finish()
        except Cancelled:
            with _lock:
                job.state, job.message, job.finished_at = "cancelled", "Cancelled", time.time()
        except Exception as exc:  # a failed download must never crash the app
            logger.exception("Background job %s failed", kind)
            job.fail(str(exc) or exc.__class__.__name__)

    threading.Thread(target=runner, name=f"fxl-job-{kind}", daemon=True).start()
    return job


def get(job_id: str) -> Job | None:
    with _lock:
        return _jobs.get(job_id)


def cancel(job_id: str) -> Job | None:
    """Ask a running job to stop. It stops at its next checkpoint."""
    job = get(job_id)
    if job is not None:
        with _lock:
            if job.state == "running":
                job.cancel_requested, job.message = True, "Cancelling…"
    return job


def latest(kind: str) -> Job | None:
    with _lock:
        mine = [j for j in _jobs.values() if j.kind == kind]
    return max(mine, key=lambda j: j.started_at, default=None)


def reset() -> None:
    """Tests only."""
    with _lock:
        _jobs.clear()

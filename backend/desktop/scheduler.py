"""In-process replacement for `celery beat` + workers.

The server runs 4 Celery workers and a beat container. On a laptop, tasks run
eagerly (CELERY_TASK_ALWAYS_EAGER) and this thread fires the *same*
CELERY_BEAT_SCHEDULE entries on the *same* cadence, so every periodic job in
celery_app/beat_schedule.py keeps working unchanged.
"""
from __future__ import annotations

import importlib
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from celery.schedules import maybe_schedule

from desktop import auto_backup, housekeeping, version_report

logger = logging.getLogger(__name__)

TICK_SECONDS = 5.0
HOUSEKEEPING_SECONDS = 60.0

# Server-only jobs that are meaningless (or harmful) on one person's laptop.
SKIP_TASKS = frozenset({
    "celery_app.tasks.process_subscription_expiry",   # no subscriptions
    "celery_app.tasks.send_marketing_nurture_emails",  # no marketing mail
    "celery_app.tasks.process_inactive_accounts",      # single permanent local user
    "billing.fail_stuck_payment_transactions",         # no payments
    "monitoring.check_business_signals",               # server alerting
    "celery_app.tasks.beat_heartbeat",                 # container healthcheck only
    # Server host housekeeping. On someone's own computer these would delete their
    # unused Docker volumes, images and containers that have nothing to do with the app.
    "celery_app.tasks.cleanup_orphaned_containers",
    "celery_app.tasks.prune_docker_artifacts",
    "celery_app.tasks.recalculate_leaderboard",       # one learner, and nothing reads the snapshot
    "celery_app.tasks.cleanup_expired_otps",          # no one-time passwords are ever issued
    "celery_app.tasks.purge_expired_personal_data",   # server retention policy; report-only by default
})

# Daily and weekly jobs would only run if the app happened to be open at that UTC
# minute, so they also run once shortly after every start.
STARTUP_TASKS = (
    "celery_app.tasks.cleanup_expired_labs",
    "celery_app.tasks.cleanup_expired_tokens",
    "celery_app.tasks.cleanup_old_audit_logs",
    "celery_app.tasks.cleanup_old_notifications",
)
STARTUP_DELAY_SECONDS = 60.0


class DesktopScheduler:
    def __init__(self, schedule: dict | None = None):
        if schedule is None:
            from celery_app.beat_schedule import CELERY_BEAT_SCHEDULE as schedule
        self._entries = {}
        now = datetime.now(timezone.utc)
        for name, entry in schedule.items():
            task = entry["task"]
            if task in SKIP_TASKS:
                continue
            sched = maybe_schedule(entry["schedule"])
            # Start "just ran": interval jobs wait one period, cron jobs wait for
            # their slot. Nothing fires in a burst the moment the app opens.
            self._entries[name] = {"task": task, "schedule": sched, "last_run": now}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="fxl-task")

    @property
    def task_names(self) -> list[str]:
        return sorted(e["task"] for e in self._entries.values())

    def _run_task(self, task_name: str) -> None:
        from django.db import close_old_connections

        try:
            from celery import current_app

            # There is no worker process to import task modules for us.
            current_app.loader.import_default_modules()
            importlib.import_module("celery_app.tasks")
            current_app.tasks[task_name].apply()
        except Exception:  # a failing job must never take the app down
            logger.exception("Scheduled task %s failed", task_name)
        finally:
            close_old_connections()

    def tick(self, now: datetime | None = None) -> list[str]:
        """Fire everything that is due. Returns the task names fired (for tests)."""
        now = now or datetime.now(timezone.utc)
        fired = []
        for entry in self._entries.values():
            is_due, _ = entry["schedule"].is_due(entry["last_run"])
            if is_due:
                entry["last_run"] = now
                fired.append(entry["task"])
                self._pool.submit(self._run_task, entry["task"])
        return fired

    def run_startup_tasks(self) -> list[str]:
        due = [name for name in STARTUP_TASKS if name in self.task_names]
        for name in due:
            self._pool.submit(self._run_task, name)
        return due

    def _loop(self) -> None:
        if not self._stop.wait(STARTUP_DELAY_SECONDS):
            try:
                self.run_startup_tasks()
                self._pool.submit(version_report.maybe_send)
                self._pool.submit(auto_backup.run_if_due)
            except Exception:
                logger.exception("Startup tasks could not be queued")
        cleaned = time.monotonic()
        while not self._stop.wait(TICK_SECONDS):
            try:
                self.tick()
                if time.monotonic() - cleaned >= HOUSEKEEPING_SECONDS:
                    cleaned = time.monotonic()
                    self._pool.submit(housekeeping.run)
                    self._pool.submit(version_report.maybe_send)  # sends nothing unless opted in and due
                    self._pool.submit(auto_backup.run_if_due)  # weekly; cheap when not due
            except Exception:
                logger.exception("Scheduler tick failed")

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="fxl-scheduler", daemon=True)
        self._thread.start()
        logger.info("Desktop scheduler started with %d jobs", len(self._entries))

    def stop(self) -> None:
        self._stop.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

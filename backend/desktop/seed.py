"""First-run catalog bootstrap.

The installer ships `catalog.sqlite3.gz`: a database pre-seeded with every
technology, scenario, tutorial, project, certification, journey and interview
question (built by tools/build_catalog_db.py). First launch decompresses it,
so the user never waits ~3 minutes for seeders. If the shipped catalog is newer
than what is in the user's database (an app update), the seeders are re-run in
the background; user progress lives in other tables and is untouched.
"""
from __future__ import annotations

import gzip
import logging
import os
import shutil
import time
import sys
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import OperationalError

from . import config_store
from .jobs import Job

logger = logging.getLogger(__name__)

# Same order as the server's platform-start.sh (seed_admin_demo is demo data: skipped).
SEED_STEPS = ["seed_scenarios", "seed_projects", "seed_certifications",
              "seed_learning_journeys", "seed_tutorials", "seed_interview_data"]


def resource_dir() -> Path:
    """Folder holding bundled read-only assets (PyInstaller bundle or the repo)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(settings.BASE_DIR).parent


def bundled_catalog() -> Path | None:
    for cand in (os.environ.get("FIXITLAB_CATALOG_DB", ""), resource_dir() / "catalog.sqlite3.gz",
                 Path(settings.BASE_DIR) / "catalog.sqlite3.gz"):
        if cand and Path(cand).is_file():
            return Path(cand)
    return None


def bundled_catalog_version() -> str:
    p = bundled_catalog()
    vf = (p.parent / "catalog.version") if p else None
    return vf.read_text().strip() if vf and vf.is_file() else ""


def db_path() -> Path:
    return Path(settings.DATABASES["default"]["NAME"])


def install_bundled_catalog() -> bool:
    """Create the user's database from the shipped catalog, only if none exists yet."""
    dest = db_path()
    src = bundled_catalog()
    if dest.exists() and dest.stat().st_size > 0:
        return False
    if src is None:
        return False  # dev mode without a built catalog: seeders can be run manually
    tmp = dest.with_suffix(".installing")
    with gzip.open(src, "rb") as fin, open(tmp, "wb") as fout:
        shutil.copyfileobj(fin, fout)
    os.replace(tmp, dest)  # atomic: a crash mid-copy never leaves a half-database
    config_store.save({"catalog_version": bundled_catalog_version()})
    logger.info("Installed bundled catalog (%s)", src)
    return True


def catalog_needs_refresh() -> bool:
    shipped = bundled_catalog_version()
    return bool(shipped) and shipped != config_store.load()["catalog_version"]


def _run_seeder(step: str, attempts: int = 5, **kwargs) -> None:
    """Seeders are idempotent; if the user's work holds the database, wait and retry."""
    for attempt in range(1, attempts + 1):
        try:
            call_command(step, verbosity=0, **kwargs)
            return
        except OperationalError as exc:
            if "locked" not in str(exc) or attempt == attempts:
                raise
            logger.warning("%s: database busy, retrying (%d/%d)", step, attempt, attempts)
            time.sleep(attempt * 3)


def refresh_catalog(job: Job, scenarios_dir: str | None = None) -> None:
    """Re-run the seeders (idempotent upserts) with progress."""
    sdir = scenarios_dir or str(getattr(settings, "SCENARIOS_DIR", resource_dir() / "scenarios"))
    n = len(SEED_STEPS)
    for i, step in enumerate(SEED_STEPS):
        job.update(i * 100 / n, f"Updating content ({i + 1}/{n}): {step.replace('seed_', '').replace('_', ' ')}…")
        _run_seeder(step, **({"dir": sdir} if step == "seed_scenarios" else {}))
    # Installed content packs are newer than the bundled content: put them back on top.
    for pack_id, version in (config_store.load().get("packs") or {}).items():
        pack_dir = Path(settings.SCENARIO_PACKS_DIR) / pack_id / str(version)
        if pack_dir.is_dir():
            _run_seeder("seed_scenarios", dir=str(pack_dir))
    config_store.save({"catalog_version": bundled_catalog_version()})
    job.finish("Content is up to date")

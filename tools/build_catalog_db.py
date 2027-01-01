#!/usr/bin/env python3
"""Build the pre-seeded catalog database shipped inside the installer.

    backend/.venv/bin/python tools/build_catalog_db.py [--out build/catalog]

Creates build/catalog/catalog.sqlite3.gz and catalog.version. The version is a
content hash of the scenarios tree, so it changes exactly when content does.
Runs in a throwaway data directory: no user, session or progress data can leak in.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
STEPS = ["seed_scenarios", "seed_projects", "seed_certifications",
         "seed_learning_journeys", "seed_tutorials", "seed_interview_data"]
# Tables that must be empty in the shipped DB (per-user / per-session state).
SCRUB = ["django_session", "token_blacklist_outstandingtoken", "token_blacklist_blacklistedtoken",
         "audit_auditlog", "django_celery_results_taskresult"]


def content_hash(scenarios: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(scenarios.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(str(p.relative_to(scenarios)).encode())
            h.update(p.read_bytes())
    # Seeder code is content too: a changed tutorial generator must refresh users' DBs.
    # Seeders read data files and helper modules all over apps/, so hash all of it.
    for p in sorted((BACKEND / "apps").rglob("*")):
        if p.suffix in {".py", ".yaml", ".yml", ".json", ".md"} and not {"tests", "migrations", "__pycache__"} & set(p.parts):
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "build" / "catalog"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    py = sys.executable

    with tempfile.TemporaryDirectory(prefix="fxl-catalog-") as tmp:
        env = {**os.environ, "FIXITLAB_DATA_DIR": tmp, "DJANGO_SETTINGS_MODULE": "config.settings_desktop",
               "FIXITLAB_SCENARIOS_DIR": str(ROOT / "scenarios"),
               # the same content gives the same catalog: fixed clock and IDs in captured lesson output, fixed set order
               "FIXITLAB_REPEATABLE": "1", "PYTHONHASHSEED": "0", "TZ": "UTC"}
        def manage(*a):
            print(f">>> manage.py {' '.join(a)}", flush=True)
            subprocess.run([py, "manage.py", *a], cwd=BACKEND, env=env, check=True)
        manage("migrate", "--noinput", "-v", "0")
        manage("seed_scenarios", "--dir", str(ROOT / "scenarios"), "-v", "0")
        for step in STEPS[1:]:
            manage(step, "-v", "0")

        db = Path(tmp) / "fixitlab.sqlite3"
        con = sqlite3.connect(db)
        for t in SCRUB:
            try:
                con.execute(f"DELETE FROM {t}")
            except sqlite3.OperationalError:
                pass  # table absent in this build
        con.commit()
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("VACUUM")
        con.close()
        gz = out / "catalog.sqlite3.gz"
        with open(db, "rb") as fin, gzip.open(gz, "wb", compresslevel=9) as fout:
            shutil.copyfileobj(fin, fout)

    version = content_hash(ROOT / "scenarios")
    (out / "catalog.version").write_text(version)
    print(f"Wrote {gz} ({gz.stat().st_size / 1048576:.1f} MB), version {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

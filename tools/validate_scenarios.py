#!/usr/bin/env python3
"""Validate every scenarios/**/scenario.yaml and the bundled catalog database.

Usage:  backend/.venv/bin/python tools/validate_scenarios.py [--strict-folder] [--verbose]

Errors (exit code 1):
  parse, not-a-mapping, missing-<field>, bad-difficulty, empty-objectives, duplicate-slug,
  missing-check-script, catalog-empty-title, catalog-empty-description,
  catalog-slug-not-in-yaml, yaml-slug-not-in-catalog, catalog-unknown-technology
Warnings (do not fail; become errors with --strict-folder for the two folder rules):
  slug-folder-mismatch, technology-folder-mismatch, retired (is_active: false)
"""
from __future__ import annotations

import argparse
import collections
import gzip
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DIFFICULTIES = {"easy", "medium", "hard", "expert"}
REQUIRED = ("title", "slug", "technology", "difficulty", "description")


def check_yaml(root: Path, strict_folder: bool):
    errors, warnings = [], []  # (category, path, detail)
    slugs: dict[str, str] = {}
    scenario_slugs: dict[str, bool] = {}  # slug -> active
    files = sorted(root.glob("**/scenario.yaml"))
    for f in files:
        folder = f.parent
        rel = str(f.relative_to(root.parent))

        def err(cat, detail=""):
            errors.append((cat, rel, detail))

        try:
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            err("parse", str(e).splitlines()[0][:100])
            continue
        if not isinstance(d, dict):
            err("not-a-mapping")
            continue
        for k in REQUIRED:
            v = d.get(k)
            if v is None or (isinstance(v, str) and not v.strip()):
                err(f"missing-{k}")
        diff = d.get("difficulty")
        if diff is not None and str(diff) not in DIFFICULTIES:
            err("bad-difficulty", repr(diff))
        obj = d.get("objectives")
        if not isinstance(obj, list) or not [o for o in obj if str(o).strip()]:
            err("empty-objectives")

        slug = d.get("slug")
        if isinstance(slug, str) and slug:
            if slug in slugs:
                err("duplicate-slug", f"also {slugs[slug]}")
            slugs[slug] = rel
            scenario_slugs[slug] = d.get("is_active") is not False
            if slug != folder.name:
                (errors if strict_folder else warnings).append(("slug-folder-mismatch", rel, slug))
        tech = d.get("technology")
        if isinstance(tech, str) and folder.parent.name != tech and folder.parent != root:
            (errors if strict_folder else warnings).append(("technology-folder-mismatch", rel, tech))
        if d.get("is_active") is False:
            warnings.append(("retired", rel, str(d.get("retired_reason", ""))[:60]))

        # Referenced files: container/real-grader labs and labs with no task list are graded
        # by check.sh; pure simulation labs with tasks are graded in-engine.
        needs_check = d.get("lab_mode") in (None, "docker") or not d.get("tasks")
        if needs_check and d.get("is_active") is not False and not (folder / "check.sh").is_file():
            err("missing-check-script")
        if (d.get("lab_mode") == "docker" or d.get("infrastructure_type") == "docker") \
                and d.get("lab_mode") == "docker" and not (folder / "Dockerfile").is_file() \
                and d.get("is_active") is not False and not d.get("hosted_as"):
            warnings.append(("docker-lab-without-dockerfile", rel, ""))
    return errors, warnings, scenario_slugs, len(files)


def check_catalog(path: Path, yaml_slugs: dict):
    errors, info = [], {}
    if not path.is_file():
        return [("catalog-missing", str(path), "")], info
    tmp = Path(tempfile.mkdtemp(prefix="fxl-catalog-"))
    try:
        db_file = tmp / "catalog.sqlite3"
        with gzip.open(path, "rb") as src, open(db_file, "wb") as dst:
            shutil.copyfileobj(src, dst)
        db = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
        techs = {r[0] for r in db.execute("select slug from question_bank_technology")}
        rows = db.execute(
            "select s.slug, s.title, s.description, s.is_active, t.slug "
            "from question_bank_scenario s left join question_bank_technology t on t.id = s.technology_id"
        ).fetchall()
        info["scenarios"] = len(rows)
        info["active"] = sum(1 for r in rows if r[3])
        cat_slugs = set()
        for slug, title, desc, active, tech in rows:
            cat_slugs.add(slug)
            if not (title or "").strip():
                errors.append(("catalog-empty-title", slug, ""))
            if not (desc or "").strip():
                errors.append(("catalog-empty-description", slug, ""))
            if tech not in techs:
                errors.append(("catalog-unknown-technology", slug, str(tech)))
            if slug not in yaml_slugs:
                errors.append(("catalog-slug-not-in-yaml", slug, ""))
            elif bool(active) != yaml_slugs[slug]:
                errors.append(("catalog-active-flag-differs-from-yaml", slug, ""))
        for slug in sorted(set(yaml_slugs) - cat_slugs):
            errors.append(("yaml-slug-not-in-catalog", slug, ""))
        db.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return errors, info


def summarize(title, items, verbose):
    counts = collections.Counter(c for c, _, _ in items)
    print(f"\n{title}: {len(items)}")
    for cat, n in counts.most_common():
        print(f"  {n:6d}  {cat}")
        if verbose:
            for c, p, d in [i for i in items if i[0] == cat][:5]:
                print(f"           e.g. {p} {d}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenarios", default=str(ROOT / "scenarios"))
    ap.add_argument("--catalog", default=str(ROOT / "build" / "catalog" / "catalog.sqlite3.gz"))
    ap.add_argument("--strict-folder", action="store_true", help="slug/technology must equal folder names")
    ap.add_argument("--verbose", action="store_true", help="show up to 5 examples per category")
    a = ap.parse_args()

    errors, warnings, slugs, n = check_yaml(Path(a.scenarios), a.strict_folder)
    cat_errors, info = check_catalog(Path(a.catalog), slugs)
    errors += cat_errors
    print(f"scenario.yaml files: {n}   catalog: {info.get('scenarios', 'n/a')} rows, {info.get('active', 'n/a')} active")
    summarize("ERRORS", errors, a.verbose)
    summarize("WARNINGS", warnings, a.verbose)
    print("\nRESULT:", "FAIL" if errors else "OK")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

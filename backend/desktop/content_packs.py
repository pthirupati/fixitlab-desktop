"""Content packs after the download: check them, retire the ones a newer app has overtaken, and undo one.

A pack is lab content only (YAML and shell text). Graders and engines written in Python ship with the app,
so a pack can fix or add labs that use what the installed app already has, and nothing more.
"""
from __future__ import annotations

import gzip
import json
import shutil
import sqlite3
import tempfile
from pathlib import Path

import yaml
from django.conf import settings
from django.core.management import call_command

from . import catalog_merge, config_store, seed
from .jobs import Job

RECORD = ".pack.json"  # beside the unpacked content: which app release the pack was built for


class PackContentError(Exception):
    pass


def _load(path: Path):
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise PackContentError(f"{path.parent.name}/{path.name} cannot be read") from exc


def validate(root: Path) -> None:
    """Every lab in the pack can be applied. The seeder skips an unreadable file and carries on, which would
    leave half an update behind, so the whole pack is refused before anything changes."""
    for path in root.glob("*/technology.yaml"):
        if not isinstance(_load(path) or {}, dict):
            raise PackContentError(f"{path.parent.name}/technology.yaml is malformed")
    for path in root.glob("*/*/scenario.yaml"):
        data = _load(path)
        hints = data.get("hints") or [] if isinstance(data, dict) else None
        if not (isinstance(data, dict) and str(data.get("title") or "").strip() and isinstance(hints, list)
                and all(isinstance(h, dict) and "order" in h and "content" in h for h in hints)):
            raise PackContentError(f"{path.parent.name}/scenario.yaml is malformed")


def write_record(root: Path, for_app: str) -> None:
    (root / RECORD).write_text(json.dumps({"for_app": for_app}))


def superseded(for_app: str) -> bool:
    """A pack is the changes since one app release. A newer app already contains newer content."""
    from .updater import is_newer

    return bool(for_app) and is_newer(getattr(settings, "FIXITLAB_APP_VERSION", "0.0.0"), for_app)


def _pack_dir(pack_id: str, version: str) -> Path:
    return Path(settings.SCENARIO_PACKS_DIR) / pack_id / str(version)


def current_packs() -> list[Path]:
    """The installed packs to put back on top of the bundled content; overtaken ones are deleted."""
    keep, packs = [], dict(config_store.load().get("packs") or {})
    for pack_id, version in list(packs.items()):
        folder = _pack_dir(pack_id, version)
        try:
            for_app = str(json.loads((folder / RECORD).read_text()).get("for_app", ""))
        except (OSError, ValueError, AttributeError):
            for_app = ""
        if superseded(for_app):
            shutil.rmtree(folder.parent, ignore_errors=True)
            del packs[pack_id]
        elif folder.is_dir():
            keep.append(folder)
    if packs != (config_store.load().get("packs") or {}):
        config_store.save({"packs": packs})
    return keep


def _lab_slugs(root: Path) -> set[str]:
    return {str((_load(p) or {}).get("slug") or p.parent.name) for p in root.glob("*/*/scenario.yaml")}


def _built_in_slugs(shipped: Path | None) -> set[str]:
    if shipped is None:
        return _lab_slugs(Path(settings.SCENARIOS_DIR))
    with tempfile.TemporaryDirectory(prefix="fxl-slugs-") as tmp:
        plain = Path(tmp) / "catalog.sqlite3"
        with gzip.open(shipped, "rb") as fin, open(plain, "wb") as fout:
            shutil.copyfileobj(fin, fout)
        db = sqlite3.connect(plain)
        try:
            return {row[0] for row in db.execute(f"SELECT slug FROM {catalog_merge.SCENARIO}")}  # noqa: S608
        finally:
            db.close()


def remove(job: Job, pack_id: str) -> None:
    """Go back to the content that came with the app. Progress is kept: labs only the pack had are switched
    off, not deleted. If this stops part way the pack stays listed, so it can be run again."""
    from apps.question_bank.cache_utils import invalidate_technologies_cache
    from apps.question_bank.models import Scenario

    packs = dict(config_store.load().get("packs") or {})
    if pack_id not in packs:
        raise PackContentError("That pack is not installed")
    folder = _pack_dir(pack_id, packs[pack_id])
    job.update(5, "Restoring the built-in content…")
    shipped = seed.bundled_catalog()
    in_pack = _lab_slugs(folder) if folder.is_dir() else set()
    added = in_pack - _built_in_slugs(shipped)
    if shipped is not None:
        catalog_merge.merge(shipped, progress=lambda i, n: job.update(5 + 70 * i / n))
    else:
        call_command("seed_scenarios", dir=str(settings.SCENARIOS_DIR), verbosity=0)
    del packs[pack_id]
    for other_id, version in packs.items():  # what the other packs hold stays applied
        other = _pack_dir(other_id, version)
        if other.is_dir():
            added -= _lab_slugs(other)
            call_command("seed_scenarios", dir=str(other), verbosity=0)
    Scenario.objects.filter(slug__in=added).update(is_active=False, is_practice=False)
    config_store.save({"packs": packs})
    shutil.rmtree(folder.parent, ignore_errors=True)
    invalidate_technologies_cache()
    job.finish("The built-in content is back. Your progress is unchanged.")

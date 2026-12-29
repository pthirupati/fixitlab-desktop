"""What this app downloaded, what stays if it is removed, and removing it to free disk space.

The default scope is what interviews downloaded: local AI models pulled into Ollama (only those recorded as ours) and
the voice packs. The "all" scope (Settings) adds installed content packs and downloaded app installers. The Ollama
application, the bundled English recogniser, the content that shipped with the app and models the user already had are
never removed.
"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

from django.conf import settings

from apps.interviews.services.speech import store
from apps.interviews.services.speech.packs import PACKS

from . import config_store, jobs, ollama, updater

logger = logging.getLogger(__name__)

KEPT = [
    "The content that came with the app, your progress, notes and interview transcripts",
    "The Ollama application and any model you had before FixItLab downloaded one",
    "The built-in English speech recogniser",
]
_STAYS_LLM = "Ollama stays installed. Interviews use the built-in engine until the model is downloaded again."
_STAYS_SPEECH = "The built-in English recogniser stays. The voice is downloaded again the next time you need it."
_STAYS_PACK = ("Labs already added from this pack and your progress stay. The pack is offered again under Updates; until "
               "it is reinstalled, a content refresh will not reapply its changes.")
_STAYS_INSTALLER = "The installed app is not affected. An update downloads the installer again."


def _size(path: Path) -> int:
    try:
        if path.is_file():
            return path.stat().st_size
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    except OSError:
        return 0


def _installed_packs() -> dict[str, tuple[str, Path]]:
    root = Path(settings.SCENARIO_PACKS_DIR)
    out = {}
    for pack_id, version in (config_store.load().get("packs") or {}).items():
        # The config file is editable by hand: only ids that stay inside the packs folder are touched.
        if updater._ID_RE.match(str(pack_id)) and updater._VER_RE.match(str(version)):
            out[str(pack_id)] = (str(version), root / str(pack_id))
    return out


def _installers() -> dict[str, Path]:
    folder = Path(settings.DATA_DIR) / "downloads"
    if not folder.is_dir():
        return {}
    return {p.name: p for p in sorted(folder.iterdir())
            if p.is_file() and not p.is_symlink() and updater._INSTALLER_NAME.match(p.name)}


def items(scope: str = "interviews") -> list[dict]:
    out = [{"id": f"llm:{m['name']}", "label": f"Local AI model {m['name']}", "bytes": m["bytes"], "stays": _STAYS_LLM}
           for m in ollama.downloaded()]
    for pack, (label, _folder, _files) in PACKS.items():
        size = store.disk_bytes(pack)
        if size:
            out.append({"id": f"speech:{pack}", "label": label, "bytes": size, "stays": _STAYS_SPEECH})
    if scope == "all":
        for pack_id, (version, folder) in _installed_packs().items():
            out.append({"id": f"pack:{pack_id}", "label": f"Content pack {pack_id} {version}", "bytes": _size(folder),
                        "stays": _STAYS_PACK})
        for name, path in _installers().items():
            out.append({"id": f"installer:{name}", "label": f"Downloaded installer {name}", "bytes": _size(path),
                        "stays": _STAYS_INSTALLER})
    return out


def _release_voices() -> None:
    """Windows cannot delete a model file that is still loaded."""
    from apps.interviews.services.speech import asr_indic, tts

    tts.release_idle(0)
    asr_indic.release_idle(0)


def _busy(*kinds: str) -> bool:
    return any((job := jobs.latest(kind)) is not None and job.state == "running" for kind in kinds)


def _remove_pack(pack_id: str) -> None:
    packs = _installed_packs()
    if pack_id not in packs:
        raise ValueError("Unknown download")
    if _busy("pack-install", "catalog-refresh"):
        raise ValueError("Content is being installed or refreshed. Try again when it has finished.")
    folder = packs[pack_id][1]
    if folder.is_dir():
        shutil.rmtree(folder)
    remaining = dict(config_store.load()["packs"])
    remaining.pop(pack_id, None)
    config_store.save({"packs": remaining})


def _remove_installer(name: str) -> None:
    path = _installers().get(name)
    if path is None:
        raise ValueError("Unknown download")
    if _busy("app-download"):
        raise ValueError("An update is being downloaded. Try again when it has finished.")
    path.unlink()
    record = path.parent / "last.json"
    try:
        if json.loads(record.read_text()).get("file") == name:
            record.unlink()
    except (OSError, ValueError, AttributeError):
        pass  # no record, or an unreadable one: the installer checks refuse a missing file anyway


def remove(ids: list[str], scope: str = "interviews") -> dict:
    removed, failed = [], []
    if any(i.startswith("speech:") for i in ids):
        _release_voices()
    for item in ids:
        kind, _sep, name = item.partition(":")
        try:
            if kind == "llm":
                ollama.delete_model(name)
            elif kind == "speech" and name in PACKS:
                store.remove(name)
            elif kind == "pack":
                _remove_pack(name)
            elif kind == "installer":
                _remove_installer(name)
            else:
                raise ValueError("Unknown download")
            removed.append(item)
        except (ValueError, RuntimeError) as exc:
            failed.append({"id": item, "error": str(exc)})
        except OSError:
            logger.warning("could not remove %s", item, exc_info=True)
            failed.append({"id": item, "error": "It is in use or could not be deleted. Try again."})
    return {"removed": removed, "failed": failed, "items": items(scope)}

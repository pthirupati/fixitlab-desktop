"""What this app downloaded, what stays if it is removed, and removing it to free disk space.

The default scope is what interviews downloaded: local AI models pulled into Ollama (only those recorded as ours) and
the voice packs. The "all" scope (Settings) adds installed content packs, downloaded app installers, unfinished downloads
the local AI server this app installed and the Ollama application an earlier version installed. An Ollama the user installed, the bundled English recogniser,
the content that shipped with the app and models the user already had are never removed.
"""
from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

from django.conf import settings

from apps.interviews.services.speech import store
from apps.interviews.services.speech.packs import PACKS

from . import components, config_store, jobs, ollama, ollama_server, updater

logger = logging.getLogger(__name__)

KEPT = [
    "The content that came with the app, your progress, notes and interview transcripts",
    "An Ollama application you installed yourself, and any model you had before FixItLab downloaded one",
    "The built-in English speech recogniser",
]
_STAYS_LLM = "Ollama stays installed. Interviews use the built-in engine until the model is downloaded again."
_STAYS_SPEECH = "The built-in English recogniser stays. The voice is downloaded again the next time you need it."
_STAYS_PACK = ("Labs already added from this pack and your progress stay. The pack is offered again under Updates; until "
               "it is reinstalled, a content refresh will not reapply its changes.")
_STAYS_INSTALLER = "The installed app is not affected. An update downloads the installer again."
_STAYS_PARTIAL = "Nothing else changes. The next download of this file starts from the beginning."
_STAYS_SERVER = ("Downloaded models stay (remove them first to free their space: the server is needed for that). "
                 "Interviews use the built-in engine until local AI is set up again.")
_STAYS_COMPONENT = ("Nothing you installed yourself is affected. What needs it says so until it is downloaded again "
                    "(Settings, Optional components).")
_STAYS_TOOL = ("Downloaded models stay (remove them first to free their space: Ollama is needed for that). Interviews "
               "use the built-in engine until Ollama is installed again.")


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
    owned = updater.owned_installers()  # a file someone else put in the folder is not ours to delete
    return {p.name: p for p in sorted(folder.iterdir())
            if p.is_file() and not p.is_symlink() and p.name in owned}


def items(scope: str = "interviews") -> list[dict]:
    out = [{"id": f"llm:{m['name']}", "label": f"Local AI model {m['name']}", "bytes": m["bytes"], "stays": _STAYS_LLM}
           for m in ollama.downloaded()]
    for pack, (label, _folder, _files) in PACKS.items():
        size = store.disk_bytes(pack)
        if size:
            out.append({"id": f"speech:{pack}", "label": label, "bytes": size, "stays": _STAYS_SPEECH})
    if scope == "all":
        for pack_id, (version, folder) in _installed_packs().items():
            out.append({"id": f"pack:{pack_id}", "label": f"Content pack {pack_id} {version}",
                        "bytes": _size(folder / version), "stays": _STAYS_PACK})
        for name, path in _installers().items():
            out.append({"id": f"installer:{name}", "label": f"Downloaded installer {name}", "bytes": _size(path),
                        "stays": _STAYS_INSTALLER})
        for name, path in updater.partial_downloads().items():
            out.append({"id": f"partial:{name}", "label": f"Unfinished download {name}", "bytes": _size(path),
                        "stays": _STAYS_PARTIAL})
        for component_id, component in components.COMPONENTS.items():
            if size := components.size_on_disk(component_id):
                out.append({"id": f"component:{component_id}", "label": f"{component.name} {component.version}",
                            "bytes": size, "stays": _STAYS_COMPONENT})
        if ollama_server.installed():
            out.append({"id": "tool:ollama-server", "label": "The local AI server FixItLab installed",
                        "bytes": ollama_server.size_on_disk(), "stays": _STAYS_SERVER})
        if ollama.installed_by_us():
            out.append({"id": "tool:ollama", "label": "The Ollama application an earlier FixItLab installed",
                        "bytes": _size(ollama.installed_by_us()), "stays": _STAYS_TOOL})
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
    version, folder = packs[pack_id]
    if (folder / version).is_dir():
        shutil.rmtree(folder / version)  # what the app unpacked, nothing beside it
    try:
        folder.rmdir()
    except OSError:
        pass  # something else is in it, or it is already gone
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


def _remove_partial(name: str) -> None:
    path = updater.partial_downloads().get(name)
    if path is None:
        raise ValueError("Unknown download")
    if _busy("app-download", "pack-install", "ai-setup", *(f"component-{c}" for c in components.COMPONENTS)):
        raise ValueError("A download is running. Try again when it has finished.")
    path.unlink()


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
            elif kind == "partial":
                _remove_partial(name)
            elif kind == "component":
                components.remove(name)
            elif kind == "tool" and name == "ollama":
                ollama.uninstall()
            elif kind == "tool" and name == "ollama-server":
                ollama.uninstall_server()
            else:
                raise ValueError("Unknown download")
            removed.append(item)
        except (ValueError, RuntimeError) as exc:
            failed.append({"id": item, "error": str(exc)})
        except OSError:
            logger.warning("could not remove %s", item, exc_info=True)
            failed.append({"id": item, "error": "It is in use or could not be deleted. Try again."})
    return {"removed": removed, "failed": failed, "items": items(scope)}

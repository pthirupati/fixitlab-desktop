"""What this app downloaded for interviews, and removing it to free disk space.

Two kinds: local AI models pulled into Ollama (only those recorded as ours) and the voice packs, which live
in the app's own data folder. The Ollama application and the bundled English recogniser are never removed.
"""
from __future__ import annotations

import logging

from apps.interviews.services.speech import store
from apps.interviews.services.speech.packs import PACKS

from . import ollama

logger = logging.getLogger(__name__)


def items() -> list[dict]:
    out = [{"id": f"llm:{m['name']}", "label": f"Local AI model {m['name']}", "bytes": m["bytes"]}
           for m in ollama.downloaded()]
    for pack, (label, _folder, _files) in PACKS.items():
        size = store.disk_bytes(pack)
        if size:
            out.append({"id": f"speech:{pack}", "label": label, "bytes": size})
    return out


def _release_voices() -> None:
    """Windows cannot delete a model file that is still loaded."""
    from apps.interviews.services.speech import asr_indic, tts

    tts.release_idle(0)
    asr_indic.release_idle(0)


def remove(ids: list[str]) -> dict:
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
            else:
                raise ValueError("Unknown download")
            removed.append(item)
        except (ValueError, RuntimeError) as exc:
            failed.append({"id": item, "error": str(exc)})
        except OSError:
            logger.warning("could not remove %s", item, exc_info=True)
            failed.append({"id": item, "error": "It is in use or could not be deleted. Try again."})
    return {"removed": removed, "failed": failed, "items": items()}

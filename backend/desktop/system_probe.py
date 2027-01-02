"""Hardware and tooling probe used by the first-run wizard.

Everything here is best-effort and must never raise: a failed probe degrades to
"unknown / not available" so the wizard can still pick a safe configuration.
"""
from __future__ import annotations

import json
import logging
import platform
import shutil
import subprocess
import urllib.request

from django.conf import settings

logger = logging.getLogger(__name__)

GB = 1024 ** 3

# (min RAM GB, Ollama model). First match wins; below the last tier no model fits.
# Measured with tools/measure_local_ai.py: gemma3:4b holds 3 to 4 GB while answering, qwen2.5:1.5b 1 to 2 GB.
LLM_TIERS = [
    (12.0, "gemma3:4b"),
    (4.0, "qwen2.5:1.5b"),
]
# Under this the built-in engine is the default and local AI is the learner's choice.
# 7.5: an 8 GB machine reports a little less than 8 once firmware has taken its share.
LOCAL_AI_DEFAULT_GB = 7.5
# Rough minimums for each mode, shown to the user.


def _ram_gb() -> float | None:
    try:
        import psutil

        return round(psutil.virtual_memory().total / GB, 1)
    except Exception:
        return None


def _disk_free_gb() -> float | None:
    try:
        return round(shutil.disk_usage(str(settings.DATA_DIR)).free / GB, 1)
    except Exception:
        return None


def _docker() -> dict:
    """Is a Docker engine reachable? (`docker` CLI present AND daemon answers)."""
    info = {"installed": bool(shutil.which("docker")), "running": False}
    if not info["installed"]:
        return info
    try:
        out = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True, text=True, timeout=6,
        )
        info["running"] = out.returncode == 0 and bool(out.stdout.strip())
        if info["running"]:
            info["version"] = out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return info


def _ollama() -> dict:
    url = getattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    from .ollama import find_binary  # here: ollama imports this module

    info = {"installed": bool(find_binary()), "running": False, "models": []}
    try:
        with urllib.request.urlopen(f"{url}/api/tags", timeout=1.5) as resp:  # noqa: S310 (loopback)
            data = json.loads(resp.read().decode())
        info["running"] = True
        info["installed"] = True
        info["models"] = [m.get("name", "") for m in data.get("models", [])]
    except Exception:
        pass
    return info


def recommend(ram_gb: float | None) -> dict:
    """Pure function: hardware -> recommended configuration."""
    # Every lab runs in the simulator: none ships a container image (apps/labs/infra.py).
    lab_runtime, lab_reason = "simulation", "Labs use the built-in simulator, with nothing else to install."

    model = ""
    if ram_gb is not None:
        for min_gb, name in LLM_TIERS:
            if ram_gb >= min_gb:
                model = name
                break
    by_default = bool(model) and ram_gb >= LOCAL_AI_DEFAULT_GB
    if model:
        llm_reason = f"{model} fits in {ram_gb} GB RAM."
        if model.startswith("gemma"):
            llm_reason += " Gemma is provided under Google's Gemma Terms of Use; downloading it means you accept them."
        else:
            llm_reason += " This smaller model is only suitable for English interviews."
        if not by_default:
            llm_reason += (" With under 8 GB, interviews use the built-in engine unless you switch local AI on: "
                           "the model would take memory the labs and your browser need.")
    else:
        llm_reason = "Under 4 GB RAM: interviews use the built-in offline engine (no AI model)."
    return {
        "lab_runtime": lab_runtime,
        "lab_runtime_reason": lab_reason,
        "ollama_model": model,
        "ollama_reason": llm_reason,
        "local_ai_by_default": by_default,
    }


def recommended_model() -> str:
    return recommend(_ram_gb())["ollama_model"]


def probe() -> dict:
    ram = _ram_gb()
    docker = _docker()
    ollama = _ollama()
    from .ollama import plan  # here: ollama imports this module

    return {
        "os": platform.system(),
        "os_version": platform.release(),
        "arch": platform.machine(),
        "cpu_count": __import__("os").cpu_count(),
        "ram_gb": ram,
        "disk_free_gb": _disk_free_gb(),
        "docker": docker,
        "ollama": ollama,
        "recommended": recommend(ram),
        "ai_plan": plan(),
    }

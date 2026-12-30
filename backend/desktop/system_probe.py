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

# (min RAM GB, Ollama model). First match wins; below the last tier no LLM is
# suggested and interviews use the built-in offline engine.
# 7.5: an 8 GB machine reports a little less than 8 once firmware has taken its share.
LLM_TIERS = [
    (7.5, "gemma3:4b"),
    (4.0, "qwen2.5:1.5b"),
]
# Rough minimums for each mode, shown to the user.
DOCKER_MIN_RAM_GB = 8.0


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


def recommend(ram_gb: float | None, docker_running: bool) -> dict:
    """Pure function: hardware -> recommended configuration."""
    if docker_running and ram_gb is not None and ram_gb >= DOCKER_MIN_RAM_GB:
        lab_runtime, lab_reason = "docker", "Docker is running and this machine has enough memory."
    elif docker_running:
        lab_runtime, lab_reason = "simulation", "Docker works, but under 8 GB RAM the built-in lab simulator is lighter."
    else:
        lab_runtime, lab_reason = "simulation", "Docker is not running, so labs use the built-in simulator."

    model = ""
    if ram_gb is not None:
        for min_gb, name in LLM_TIERS:
            if ram_gb >= min_gb:
                model = name
                break
    if model:
        llm_reason = f"{model} fits in {ram_gb} GB RAM."
        if model.startswith("gemma"):
            llm_reason += " Gemma is provided under Google's Gemma Terms of Use; downloading it means you accept them."
        else:
            llm_reason += " This smaller model is only suitable for English interviews."
    else:
        llm_reason = "Under 4 GB RAM: interviews use the built-in offline engine (no AI model)."
    return {
        "lab_runtime": lab_runtime,
        "lab_runtime_reason": lab_reason,
        "ollama_model": model,
        "ollama_reason": llm_reason,
    }


def recommended_model() -> str:
    return recommend(_ram_gb(), False)["ollama_model"]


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
        "recommended": recommend(ram, docker["running"]),
        "ai_plan": plan(),
    }

"""Hardware and tooling probe used by the first-run wizard.

Everything here is best-effort and must never raise: a failed probe degrades to
"unknown / not available" so the wizard can still pick a safe configuration.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import urllib.request
from functools import lru_cache
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

GB = 1024 ** 3

# (min RAM GB, needs a usable graphics processor, Ollama model). First match wins; below the last tier no model fits.
# Measured with tools/measure_local_ai.py: gemma3:4b holds 3 to 4 GB while answering, qwen2.5:1.5b 1 to 2 GB.
# Without a graphics processor gemma3:4b took 18 to 31 s an answer even with 16 GB, over the 5 s a spoken turn
# waits, so it is the default only where one can run it. The learner can still choose it.
LLM_TIERS = [
    (12.0, True, "gemma3:4b"),
    (4.0, False, "qwen2.5:1.5b"),
]
# Graphics memory a card needs to hold gemma3:4b (a "6 GB" card reports a little under 6144 MiB).
GPU_MIN_VRAM_MB = 5500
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


def _nvidia_usable() -> bool:
    """An NVIDIA card with enough memory, by asking its own driver tool."""
    tool = shutil.which("nvidia-smi")
    if not tool:
        return False
    try:
        out = subprocess.run([tool, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=6)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0 and any(
        line.strip().isdigit() and int(line) >= GPU_MIN_VRAM_MB for line in out.stdout.splitlines())


def _amd_usable() -> bool:
    """An AMD card an Ollama can use. The server this app installs has no AMD libraries, so only an Ollama the
    learner installed themselves counts."""
    from .ollama import user_binary  # here: ollama imports this module

    if not user_binary():
        return False
    if sys.platform == "win32":  # AMD's compute runtime, installed by its graphics driver
        return Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "amdhip64.dll").is_file()
    for card in Path("/sys/class/drm").glob("card*/device"):
        try:  # memory of its own rules out the graphics built into a processor
            if (card / "vendor").read_text().strip() == "0x1002" \
                    and int((card / "mem_info_vram_total").read_text()) >= GPU_MIN_VRAM_MB * 1024 * 1024:
                return True
        except (OSError, ValueError):
            continue
    return False


@lru_cache(maxsize=1)
def _gpu() -> str:
    """The graphics processor local AI can use: "apple", "nvidia", "amd", or "" for none. Asked once a run."""
    from .ollama_server import arch  # here: ollama_server's package imports this module

    try:
        if sys.platform == "darwin":
            return "apple" if arch() == "arm64" else ""  # Ollama runs on the processor on Intel Macs
        if _nvidia_usable():
            return "nvidia"
        return "amd" if _amd_usable() else ""
    except Exception:
        return ""


def recommend(ram_gb: float | None, gpu: str = "") -> dict:
    """Pure function: hardware -> recommended configuration."""
    # Every lab runs in the simulator: none ships a container image (apps/labs/infra.py).
    lab_runtime, lab_reason = "simulation", "Labs use the built-in simulator, with nothing else to install."

    model = ""
    if ram_gb is not None:
        for min_gb, needs_gpu, name in LLM_TIERS:
            if ram_gb >= min_gb and (gpu or not needs_gpu):
                model = name
                break
    by_default = bool(model) and ram_gb >= LOCAL_AI_DEFAULT_GB
    if model:
        llm_reason = f"{model} fits in {ram_gb} GB RAM."
        if model.startswith("gemma"):
            llm_reason += " Gemma is provided under Google's Gemma Terms of Use; downloading it means you accept them."
        else:
            llm_reason += " This smaller model is only suitable for English interviews."
            if not gpu and ram_gb >= LLM_TIERS[0][0]:
                llm_reason += (" Gemma 3 is not the default because no usable graphics processor was found: without "
                               "one it took 18 to 31 s an answer, over the 5 s a spoken turn waits. You can still "
                               "choose it in Settings.")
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


def gpu() -> str:
    return _gpu()


def recommended_model() -> str:
    return recommend(_ram_gb(), _gpu())["ollama_model"]


def probe() -> dict:
    ram = _ram_gb()
    gpu = _gpu()
    docker = _docker()
    ollama = _ollama()
    from .ollama import plan  # here: ollama imports this module

    return {
        "os": platform.system(),
        "os_version": platform.release(),
        "arch": platform.machine(),
        "cpu_count": os.cpu_count(),
        "gpu": gpu,
        "ram_gb": ram,
        "disk_free_gb": _disk_free_gb(),
        "docker": docker,
        "ollama": ollama,
        "recommended": recommend(ram, gpu),
        "ai_plan": plan(),
    }

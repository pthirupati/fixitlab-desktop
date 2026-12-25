"""Local Ollama management: detect, install (user-level), start, pull models, wire interviews.

Everything is best-effort and loopback-only. Ollama is optional: when it is
absent or fails, interviews and hints keep using the built-in offline engine
(the interview LLM layer already falls back to the rule engine on any error).
"""
from __future__ import annotations

import json
import logging
import os
import re
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from django.conf import settings

from . import config_store, system_probe
from .jobs import Job

logger = logging.getLogger(__name__)

INSTALL_URLS = {
    "darwin": "https://ollama.com/download/Ollama-darwin.zip",
    "win32": "https://ollama.com/download/OllamaSetup.exe",
}
# Hosts a download (and each redirect hop) may touch. HTTPS only.
_ALLOWED_HOST_SUFFIXES = ("ollama.com", "github.com", "githubusercontent.com")
_started_proc: subprocess.Popen | None = None  # only an Ollama WE launched is ours to stop


def base_url() -> str:
    return getattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")


# --------------------------------------------------------------------------- #
# Detect
# --------------------------------------------------------------------------- #
def find_binary() -> str | None:
    """Path of the `ollama` executable: PATH first, then the user-level app install."""
    found = shutil.which("ollama")
    if found:
        return found
    candidates = [
        Path.home() / "Applications" / "Ollama.app" / "Contents" / "Resources" / "ollama",
        Path("/Applications/Ollama.app/Contents/Resources/ollama"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
    ]
    return next((str(p) for p in candidates if p.is_file()), None)


def _get_json(path: str, timeout: float = 2.0):
    with urllib.request.urlopen(base_url() + path, timeout=timeout) as resp:  # noqa: S310 loopback
        return json.loads(resp.read().decode())


def running() -> bool:
    try:
        _get_json("/api/version", timeout=1.5)
        return True
    except Exception:
        return False


def installed_models() -> list[str]:
    try:
        return [m.get("name", "") for m in _get_json("/api/tags").get("models", [])]
    except Exception:
        return []


def has_model(name: str) -> bool:
    if not name:
        return False
    names = installed_models()
    return name in names or f"{name}:latest" in names


def status() -> dict:
    binary = find_binary()
    is_running = running()
    cfg = config_store.load()
    model = cfg["ollama_model"]
    return {
        "installed": bool(binary) or is_running,
        "running": is_running,
        "binary": binary,
        "models": installed_models() if is_running else [],
        "selected_model": model,
        "recommended_model": system_probe.recommended_model(),
        "selected_model_ready": bool(model) and is_running and has_model(model),
        "can_auto_install": sys.platform in INSTALL_URLS,
        "platform": sys.platform,
        "download_page": "https://ollama.com/download",
    }


# --------------------------------------------------------------------------- #
# Start / stop
# --------------------------------------------------------------------------- #
def start_server(wait: float = 20.0) -> bool:
    """Launch `ollama serve` (no admin needed) and wait until it answers."""
    global _started_proc
    if running():
        return True
    binary = find_binary()
    if not binary:
        return False
    kwargs: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    env = {**os.environ, "OLLAMA_HOST": urllib.parse.urlparse(base_url()).netloc}
    try:
        _started_proc = subprocess.Popen([binary, "serve"], env=env, **kwargs)  # noqa: S603
    except OSError as exc:
        logger.warning("Could not start ollama: %s", exc)
        return False
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if running():
            return True
        if _started_proc.poll() is not None:
            return False
        time.sleep(0.4)
    return False


def stop_server_we_started() -> None:
    """Called on app exit. Never touches an Ollama the user was already running."""
    global _started_proc
    if _started_proc and _started_proc.poll() is None:
        _started_proc.terminate()
    _started_proc = None


# --------------------------------------------------------------------------- #
# Pull a model (streams /api/pull)
# --------------------------------------------------------------------------- #
def pull_model(job: Job, model: str) -> None:
    if not model or len(model) > 100 or any(c in model for c in " \t\r\n/\\;&|`$"):
        raise ValueError("Invalid model name")
    if not running() and not start_server():
        raise RuntimeError("Ollama is not running and could not be started")
    req = urllib.request.Request(
        base_url() + "/api/pull",
        data=json.dumps({"name": model, "stream": True}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    job.update(0, f"Starting download of {model}…")
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 loopback
        for raw in resp:
            line = raw.decode().strip()
            if not line:
                continue
            ev = json.loads(line)
            if ev.get("error"):
                raise RuntimeError(str(ev["error"]))
            total, done = ev.get("total"), ev.get("completed")
            status_text = ev.get("status", "")
            if total and done is not None:
                job.update(done * 100 / total, f"{status_text} ({done // (1024 * 1024)} / {total // (1024 * 1024)} MB)")
            elif status_text:
                job.update(message=status_text)
            if status_text == "success":
                break
    if not has_model(model):
        raise RuntimeError("Download finished but the model is not available")
    job.finish(f"{model} is ready")
    config_store.save({"ollama_model": model})
    apply_interview_llm()


# --------------------------------------------------------------------------- #
# Install Ollama (user-level; no admin, no sudo)
# --------------------------------------------------------------------------- #
def _check_url(url: str) -> None:
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme != "https" and not os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS"):
        raise ValueError("Downloads must use HTTPS")
    if os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS") and host in ("127.0.0.1", "localhost"):
        return
    if not any(host == s or host.endswith("." + s) for s in _ALLOWED_HOST_SUFFIXES):
        raise ValueError(f"Download host not allowed: {host}")


def _ps_quote(value) -> str:
    """Inside a single-quoted PowerShell string only ' is special (think C:\\Users\\O'Brien)."""
    return re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", str(value))


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url: str, dest: Path, job: Job, label: str) -> None:
    _check_url(url)
    opener = urllib.request.build_opener(_SafeRedirect)
    with opener.open(url, timeout=60) as resp, open(dest, "wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            out.write(chunk)
            got += len(chunk)
            if total:
                job.update(got * 100 / total * 0.9, f"{label} {got // (1024 * 1024)} / {total // (1024 * 1024)} MB")


def install_ollama(job: Job, url: str | None = None) -> None:
    plat = sys.platform
    url = url or INSTALL_URLS.get(plat)
    if not url:
        raise RuntimeError("Automatic install is not available on this OS. Install Ollama from https://ollama.com/download")
    if find_binary() or running():
        job.finish("Ollama is already installed")
        return
    with tempfile.TemporaryDirectory(prefix="fxl-ollama-") as tmp:
        tmpdir = Path(tmp)
        if plat == "darwin":
            archive = tmpdir / "Ollama.zip"
            download(url, archive, job, "Downloading Ollama")
            job.update(92, "Installing…")
            target = Path.home() / "Applications"
            target.mkdir(exist_ok=True)
            extract_dir = tmpdir / "x"
            with zipfile.ZipFile(archive) as zf:
                for member in zf.namelist():  # zip-slip guard
                    if Path(member).is_absolute() or ".." in Path(member).parts:
                        raise RuntimeError("Unsafe archive")
            # ditto, not zipfile: an app bundle needs its execute bits and symlinks, or it will not run.
            subprocess.run(["/usr/bin/ditto", "-x", "-k", str(archive), str(extract_dir)],
                           check=True, capture_output=True, timeout=600)  # noqa: S603
            app = next(extract_dir.glob("*.app"), None)
            if app is None:
                raise RuntimeError("Archive did not contain the Ollama app")
            # Integrity + signature check before anything is moved into place or run.
            # "anchor apple generic": signed with a certificate Apple issued, not merely self-signed.
            check = subprocess.run(["codesign", "--verify", "--deep", "--strict", "-R=anchor apple generic", str(app)],
                                   capture_output=True, text=True, timeout=120)  # noqa: S603,S607
            if check.returncode != 0 and not os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS"):
                raise RuntimeError("Ollama app signature check failed; not installing")
            dest = target / "Ollama.app"
            if dest.exists():
                shutil.rmtree(dest)
            shutil.move(str(app), str(dest))
        elif plat == "win32":
            exe = tmpdir / "OllamaSetup.exe"
            download(url, exe, job, "Downloading Ollama")
            job.update(92, "Installing…")
            sig = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"(Get-AuthenticodeSignature -LiteralPath '{_ps_quote(exe)}').Status"],
                capture_output=True, text=True, timeout=120)  # noqa: S603,S607
            if sig.stdout.strip() != "Valid" and not os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS"):
                raise RuntimeError("Installer signature is not valid; not running it")
            subprocess.run([str(exe), "/SILENT", "/NORESTART"], check=True, timeout=900)  # per-user, no admin
        else:
            raise RuntimeError("Automatic install is not available on this OS")
    if not find_binary():
        raise RuntimeError("Install finished but Ollama was not found")
    job.finish("Ollama installed")


# --------------------------------------------------------------------------- #
# Wire the interview engine to the chosen model
# --------------------------------------------------------------------------- #
_ENV_KEYS = ("INTERVIEW_LLM_PROVIDER", "INTERVIEW_LLM_BASE_URL", "INTERVIEW_LLM_MODEL",
             "INTERVIEW_LLM_TIMEOUT", "INTERVIEW_LLM_MAX_CONCURRENCY")


def apply_interview_llm() -> dict:
    """Point the existing guarded interview LLM layer at the local model (or turn it off).

    `LLMConfig.from_env()` is read on every call, so this takes effect immediately.
    The layer only rewords rule-decided questions and falls back to the rule engine
    on any timeout, error or guard violation, so a slow or absent model never breaks
    an interview.
    """
    cfg = config_store.load()
    model = cfg["ollama_model"]
    enabled = cfg["interview_llm"] != "builtin" and bool(model)
    if enabled:
        os.environ["INTERVIEW_LLM_PROVIDER"] = "ollama"
        os.environ["INTERVIEW_LLM_BASE_URL"] = base_url() + "/v1"
        os.environ["INTERVIEW_LLM_MODEL"] = model
        # A spoken turn cannot wait longer: past this the prepared lines are used. The model is warmed up during the greeting.
        os.environ["INTERVIEW_LLM_TIMEOUT"] = "5"
        os.environ["INTERVIEW_LLM_MAX_CONCURRENCY"] = "1"  # one local model, one user
    else:
        for key in _ENV_KEYS:
            os.environ.pop(key, None)
    try:
        from apps.interviews.services.v2 import llm as llm_pkg

        llm_pkg.reset_state()  # clear circuit breakers left over from a previous model/outage
    except Exception:
        logger.debug("interview llm reset skipped", exc_info=True)
    return {"enabled": enabled, "model": model if enabled else ""}

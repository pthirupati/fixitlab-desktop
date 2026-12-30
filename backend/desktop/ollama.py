"""Local Ollama management: detect, install (user-level), start, pull models, wire interviews.

Everything is best-effort and loopback-only. Ollama is optional: when it is
absent or fails, interviews and hints keep using the built-in offline engine
(the interview LLM layer already falls back to the rule engine on any error).
"""
from __future__ import annotations

import hashlib
import http.client
import json
import logging
import os
import re
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from django.conf import settings

from . import config_store, resume, system_probe
from .jobs import Job
from .self_update import _clean_env

logger = logging.getLogger(__name__)

INSTALL_URLS = {
    "darwin": "https://ollama.com/download/Ollama-darwin.zip",
    "win32": "https://ollama.com/download/OllamaSetup.exe",
}
# Hosts a download (and each redirect hop) may touch. HTTPS only.
_ALLOWED_HOST_SUFFIXES = ("ollama.com", "github.com", "githubusercontent.com")
MAX_INSTALLER_BYTES = 2 * 1024 * 1024 * 1024
# Who must have signed what we install: Ollama's Apple Developer team, and the Windows certificate's organisation.
MAC_TEAM_ID = "3MU9H2V9Y9"
WINDOWS_PUBLISHER = "Ollama Inc."
_MAC_REQUIREMENT = f'-R=anchor apple generic and certificate leaf[subject.OU] = "{MAC_TEAM_ID}"'
_started_proc: subprocess.Popen | None = None  # only an Ollama WE launched is ours to stop
_start_lock = threading.Lock()
# The models the app offers, and other tags Ollama uses for the same weights and size.
SUPPORTED_MODELS = ("gemma3:4b", "qwen2.5:1.5b")
_SAME_MODEL = {
    "gemma3:4b": ("gemma3:latest", "gemma3:4b-it-q4_K_M", "gemma3:4b-it-qat"),
    "qwen2.5:1.5b": ("qwen2.5:1.5b-instruct", "qwen2.5:1.5b-instruct-q4_K_M"),
}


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
    # A desktop app's PATH usually lacks the package managers' folders (Homebrew, /usr/local).
    candidates = [] if sys.platform == "win32" else [
        Path("/opt/homebrew/bin/ollama"), Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama"),
    ]
    candidates += [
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


def models_dir() -> Path:
    return Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")


def local_manifests() -> dict[str, Path]:
    """``{model name: manifest file}`` read from disk, for when the Ollama server is not running."""
    root = models_dir() / "manifests"
    found: dict[str, Path] = {}
    try:
        for path in root.glob("*/*/*/*"):
            if not path.is_file() or path.name.startswith("."):
                continue
            host, namespace, name, tag = path.relative_to(root).parts
            prefix = "" if namespace == "library" else f"{namespace}/"
            if host != "registry.ollama.ai":
                prefix = f"{host}/{namespace}/"
            found[f"{prefix}{name}:{tag}"] = path
    except OSError:
        logger.debug("could not read the Ollama model folder", exc_info=True)
    return found


def resolve_model(wanted: str, names) -> str:
    """The installed name that serves as ``wanted`` ("" when there is none)."""
    if not wanted:
        return ""
    for candidate in (wanted, f"{wanted}:latest", *_SAME_MODEL.get(wanted, ())):
        if candidate in names:
            return candidate
    return ""


def has_model(name: str) -> bool:
    return bool(resolve_model(name, installed_models()))


def status() -> dict:
    binary = find_binary()
    is_running = running()
    cfg = config_store.load()
    model = cfg["ollama_model"]
    if is_running:
        models = installed_models()
    else:
        models = sorted(local_manifests()) if binary else []
    recommended = system_probe.recommended_model()
    # What can be switched on without downloading anything: the chosen model first.
    available = []
    for wanted in (model, recommended, *SUPPORTED_MODELS):
        name = resolve_model(wanted, models)
        if name and name not in available:
            available.append(name)
    return {
        "installed": bool(binary) or is_running,
        "running": is_running,
        "binary": binary,
        "models": models,
        "available_models": available,
        # For each supported model already here, the name Ollama knows it by.
        "installed_as": {w: n for w in SUPPORTED_MODELS if (n := resolve_model(w, models))},
        "selected_model": model,
        "recommended_model": recommended,
        "selected_model_ready": is_running and bool(resolve_model(model, models)),
        "can_auto_install": sys.platform in INSTALL_URLS,
        "platform": sys.platform,
        "download_page": "https://ollama.com/download",
    }


# --------------------------------------------------------------------------- #
# Start / stop
# --------------------------------------------------------------------------- #
def start_if_wanted() -> bool:
    """At app start: run an installed Ollama when the learner had switched the local model on."""
    cfg = config_store.load()
    if cfg["interview_llm"] == "builtin" or not cfg["ollama_model"] or not find_binary():
        return False
    return start_server()


def start_server(wait: float = 20.0) -> bool:
    """Launch `ollama serve` (no admin needed) and wait until it answers."""
    with _start_lock:  # app start and the lobby may both ask
        return _start_server(wait)


def _start_server(wait: float) -> bool:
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
    env = {**_clean_env(), "OLLAMA_HOST": urllib.parse.urlparse(base_url()).netloc}
    # On start Ollama deletes unfinished model files over an hour old, so a model download would begin again
    # from zero. Keep them: the next pull continues from them. A value the learner set themselves wins.
    env.setdefault("OLLAMA_NOPRUNE", "1")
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
    before = _tags()  # None when it cannot be read: then ownership is never claimed
    job.update(0, f"Starting download of {model}…")
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 loopback
        for raw in resp:
            job.checkpoint()  # closing the connection stops Ollama's download; a later pull resumes it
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
    _remember_download(model, before)
    job.finish(f"{model} is ready")
    config_store.save({"ollama_model": model})
    apply_interview_llm()


# --------------------------------------------------------------------------- #
# Ownership and removal: only models this app downloaded may ever be deleted
# --------------------------------------------------------------------------- #
def _tags() -> dict[str, dict] | None:
    try:
        return {m.get("name", ""): m for m in _get_json("/api/tags", timeout=5).get("models", [])}
    except Exception:
        return None


def _exact(name: str, names) -> str:
    """``name`` as Ollama lists it. Not the equivalents: a different tag is a different download."""
    return next((n for n in (name, f"{name}:latest") if n in names), "")


def _remember_download(model: str, before: dict | None) -> None:
    if before is None:
        return
    owned = dict(config_store.load()["downloaded_models"])
    if _exact(model, before) and model not in owned:
        return  # the learner already had it: it stays theirs
    after = _tags() or {}
    owned[model] = str(after.get(_exact(model, after), {}).get("digest") or "")
    config_store.save({"downloaded_models": owned})


def _manifest_size(path: Path) -> int:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return sum(int(part.get("size") or 0) for part in [data.get("config") or {}, *data.get("layers", [])])
    except (OSError, ValueError, TypeError, AttributeError):
        return 0


def downloaded() -> list[dict]:
    """``[{"name", "bytes"}]`` for the models this app downloaded that are still on disk."""
    owned = config_store.load()["downloaded_models"]
    if not owned:
        return []
    tags = _tags() if running() else None
    manifests = local_manifests() if tags is None else {}
    out = []
    for name, digest in owned.items():
        listed = tags if tags is not None else manifests
        found = _exact(name, listed)
        if not found:
            continue
        if tags is not None:
            if digest and tags[found].get("digest") not in (None, digest):
                continue  # replaced since we downloaded it
            size = int(tags[found].get("size") or 0)
        else:
            size = _manifest_size(manifests[found])
        out.append({"name": name, "bytes": size})
    return out


def delete_model(name: str) -> None:
    """Remove one model this app downloaded. Raises ValueError for any other."""
    owned = dict(config_store.load()["downloaded_models"])
    if name not in owned:
        raise ValueError("Only models that FixItLab downloaded can be removed")
    if not running() and not start_server():
        raise RuntimeError("Ollama is not running and could not be started")
    tags = _tags()
    if tags is None:
        raise RuntimeError("Ollama did not list its models; nothing was removed")
    found = _exact(name, tags)
    digest = owned[name]
    replaced = bool(found and digest and tags[found].get("digest") not in (None, digest))
    if found and not replaced:
        req = urllib.request.Request(
            base_url() + "/api/delete",
            data=json.dumps({"model": found, "name": found}).encode(),
            headers={"Content-Type": "application/json"},
            method="DELETE",
        )
        with urllib.request.urlopen(req, timeout=60):  # noqa: S310 loopback
            pass
    del owned[name]
    updates: dict = {"downloaded_models": owned}
    if not replaced and config_store.load()["ollama_model"] in (name, found):
        updates.update(ollama_model="", interview_llm="auto")
    config_store.save(updates)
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
    """Download to ``dest``. What has arrived is kept if the connection drops, the app closes or the learner
    cancels, and the next attempt continues from there. The caller checks the signature of the whole file."""
    from . import updater  # updater imports this package's other modules

    _check_url(url)
    opener = urllib.request.build_opener(_SafeRedirect)
    part = updater.downloads_dir() / f"Ollama.{hashlib.sha256(url.encode()).hexdigest()[:12]}.part"
    # The address always serves the newest release: a week-old start would be spliced onto a different file.
    if part.is_file() and time.time() - part.stat().st_mtime > 7 * 86400:
        part.unlink()

    def progress(got: int, total: int) -> None:
        job.checkpoint()
        if total:
            job.update(got * 100 / total * 0.9, f"{label} {got // (1024 * 1024)} / {total // (1024 * 1024)} MB")

    job.checkpoint()
    try:
        resume.fetch(lambda req, timeout: opener.open(req, timeout=timeout), url, part, MAX_INSTALLER_BYTES, progress)
    except resume.TooLarge as exc:
        part.unlink(missing_ok=True)
        raise RuntimeError("The download is larger than expected; not installing") from exc
    except (resume.Interrupted, http.client.HTTPException) as exc:
        raise RuntimeError("The download was interrupted. Check your connection and retry to continue it.") from exc
    shutil.move(str(part), str(dest))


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
                           check=True, capture_output=True, timeout=600, env=_clean_env())  # noqa: S603
            app = next(extract_dir.glob("*.app"), None)
            if app is None:
                raise RuntimeError("Archive did not contain the Ollama app")
            # Integrity + signature check before anything is moved into place or run.
            # Signed with a certificate Apple issued to Ollama's own team, not by just any developer.
            check = subprocess.run(["codesign", "--verify", "--deep", "--strict", _MAC_REQUIREMENT, str(app)],
                                   capture_output=True, text=True, timeout=120, env=_clean_env())  # noqa: S603,S607
            if check.returncode != 0 and not os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS"):
                raise RuntimeError("Ollama app signature check failed; not installing")
            dest = target / "Ollama.app"
            if dest.exists():
                if installed_by_us() != dest:  # a broken or half-copied app the learner put there stays theirs
                    raise RuntimeError(f"{dest} already exists and does not work. Move it away, then install again.")
                shutil.rmtree(dest)
            job.checkpoint()
            shutil.move(str(app), str(dest))
            _remember_install(dest)
        elif plat == "win32":
            exe = tmpdir / "OllamaSetup.exe"
            download(url, exe, job, "Downloading Ollama")
            job.update(92, "Installing…")
            sig = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"$s = Get-AuthenticodeSignature -LiteralPath '{_ps_quote(exe)}'; $s.Status; $s.SignerCertificate.Subject"],
                capture_output=True, text=True, timeout=120, env=_clean_env())  # noqa: S603,S607
            if not _signed_by_ollama(sig.stdout) and not os.environ.get("FIXITLAB_ALLOW_INSECURE_TEST_URLS"):
                raise RuntimeError("The installer is not signed by Ollama; not running it")
            job.checkpoint()
            subprocess.run([str(exe), "/SILENT", "/NORESTART"], check=True, timeout=900, env=_clean_env())  # per-user
            _remember_install(_windows_dir())
        else:
            raise RuntimeError("Automatic install is not available on this OS")
    if not find_binary():
        raise RuntimeError("Install finished but Ollama was not found")
    job.finish("Ollama installed")


def _signed_by_ollama(output: str) -> bool:
    """``output``: the signature status, then the signing certificate's subject."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if len(lines) < 2 or lines[0] != "Valid":
        return False
    subject = lines[1]
    return any(f"O={name}" in subject for name in (WINDOWS_PUBLISHER, f'"{WINDOWS_PUBLISHER}"'))


def _windows_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama"


def _remember_install(folder: Path) -> None:
    try:
        inode = folder.stat().st_ino
    except OSError:
        return  # not where expected: ownership is not claimed
    config_store.save({"installed_tools": {"ollama": f"{inode}|{folder}"}})


def installed_by_us() -> Path | None:
    """The Ollama application folder this app installed, while it is still that same folder."""
    inode, _sep, text = config_store.load()["installed_tools"].get("ollama", "").partition("|")
    if not text:
        return None
    folder = Path(text)
    expected = _windows_dir() if sys.platform == "win32" else Path.home() / "Applications" / "Ollama.app"
    try:
        same = folder == expected and not folder.is_symlink() and str(folder.stat().st_ino) == inode
    except OSError:
        return None
    return folder if same else None


def uninstall() -> None:
    """Remove the Ollama application, only if this app installed it."""
    folder = installed_by_us()
    if folder is None:
        raise ValueError("Only an Ollama that FixItLab installed can be removed")
    stop_server_we_started()
    for _ in range(25):  # give our own server a moment to leave
        if not running():
            break
        time.sleep(0.2)
    if running():
        raise ValueError("Ollama is still running. Quit it, then remove it.")
    if sys.platform == "win32":
        uninstaller = folder / "unins000.exe"
        if not uninstaller.is_file():
            raise ValueError("Ollama's uninstaller was not found. Remove it from Windows Settings, Apps.")
        subprocess.run([str(uninstaller), "/SILENT", "/NORESTART"], check=True, timeout=900, env=_clean_env())  # noqa: S603
    else:
        shutil.rmtree(folder)
    config_store.save({"installed_tools": {}, "interview_llm": "auto", "ollama_model": ""})
    apply_interview_llm()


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

"""Local Ollama management: detect, set up, start, pull models, wire interviews.

No account, key, payment or window is involved. An Ollama the person installed or is running is used as it is.
Otherwise the app installs Ollama's standalone server into its own data folder (ollama_server.py) and runs it
only as ``ollama serve`` on loopback with the cloud features off.

Everything is best-effort. Ollama is optional: when it is absent or fails, interviews and hints keep using the
built-in offline engine (the interview LLM layer already falls back to the rule engine on any error).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from django.conf import settings

from . import config_store, jobs, ollama_server, system_probe
from .jobs import Job
from .self_update import _clean_env

logger = logging.getLogger(__name__)

_started_proc: subprocess.Popen | None = None  # only an Ollama WE launched is ours to stop
_start_lock = threading.Lock()
# The models the app offers, and other tags Ollama uses for the same weights and size.
SUPPORTED_MODELS = ("gemma3:4b", "qwen2.5:1.5b")
_SAME_MODEL = {
    "gemma3:4b": ("gemma3:latest", "gemma3:4b-it-q4_K_M", "gemma3:4b-it-qat"),
    "qwen2.5:1.5b": ("qwen2.5:1.5b-instruct", "qwen2.5:1.5b-instruct-q4_K_M"),
}
# Bytes each download takes (registry.ollama.ai manifests).
MODEL_BYTES = {"gemma3:4b": 3_350_000_000, "qwen2.5:1.5b": 987_000_000}
_DISK_MARGIN = 1_000_000_000  # left free for the learner and the database
# Waits between automatic attempts while setup cannot finish (no network, disk full).
_RETRY_SECONDS = (30, 120, 600, 1800)
_retry_wake = threading.Event()
# A download under way is let go of before the server is stopped, so that the server can note how far it got.
_closing = threading.Event()
_pull_idle = threading.Event()
_pull_idle.set()
# The system checks every file of a program the first time it runs, which can take a while.
FIRST_START_SECONDS = 180.0
_setup_lock = threading.Lock()
_setup_thread: threading.Thread | None = None


def base_url() -> str:
    return getattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")


# --------------------------------------------------------------------------- #
# Detect
# --------------------------------------------------------------------------- #
def _known_paths() -> list[Path]:
    # A desktop app's PATH usually lacks the package managers' folders (Homebrew, /usr/local).
    candidates = [] if sys.platform == "win32" else [
        Path("/opt/homebrew/bin/ollama"), Path("/usr/local/bin/ollama"), Path("/usr/bin/ollama"),
    ]
    return candidates + [
        Path.home() / "Applications" / "Ollama.app" / "Contents" / "Resources" / "ollama",
        Path("/Applications/Ollama.app/Contents/Resources/ollama"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
    ]


def _inside(path: str, folder: Path | None) -> bool:
    if folder is None:
        return False
    real = os.path.normcase(os.path.realpath(path))
    return real.startswith(os.path.normcase(os.path.realpath(folder)) + os.sep)


def _found() -> list[str]:
    """Every installed Ollama outside the data folder, in order of preference."""
    on_path = shutil.which("ollama")
    return ([on_path] if on_path else []) + [str(p) for p in _known_paths() if p.is_file()]


def user_binary() -> str | None:
    """An Ollama the person installed themselves."""
    legacy = installed_by_us()
    return next((p for p in _found() if not _inside(p, legacy)), None)


def find_binary() -> str | None:
    """The `ollama` to run: the person's own, then the server this app installed, then the full application an
    earlier version of this app installed (run only as a server, which opens no window)."""
    own = user_binary() or ollama_server.binary()
    if own:
        return own
    legacy = installed_by_us()
    return next((p for p in _found() if _inside(p, legacy)), None)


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
        "gpu": system_probe.gpu(),
        "selected_model_ready": is_running and bool(resolve_model(model, models)),
        "can_auto_install": not ollama_server.unsupported(),
        "platform": sys.platform,
        "download_page": "https://ollama.com/download",
        # The full Ollama application an earlier version installed, which asks people to sign in.
        "old_app": installed_by_us() is not None,
        "setup": setup_status(),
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


def _server_env(binary: str) -> dict:
    env = {**_clean_env(), "OLLAMA_HOST": urllib.parse.urlparse(base_url()).netloc}
    # On start Ollama deletes unfinished model files over an hour old, so a model download would begin again
    # from zero. Keep them: the next pull continues from them. A value the learner set themselves wins.
    env.setdefault("OLLAMA_NOPRUNE", "1")
    if binary != user_binary():
        # A server this app installed: no cloud models, web search or sign-in, whatever else is set.
        # One the person installed keeps their own settings.
        env["OLLAMA_NO_CLOUD"] = "1"
    return env


def server_log() -> Path:
    return Path(settings.DATA_DIR) / "logs" / "ai-server.log"


def _log_file():
    """Where the server says why it did not start; the latest run only."""
    try:
        server_log().parent.mkdir(parents=True, exist_ok=True)
        return open(server_log(), "wb")
    except OSError:
        return None


def _repair_unfinished_models() -> None:
    """A server that was killed while noting its progress leaves an empty or half-written record, and Ollama then
    fails every later download of that model with "EOF". Rewrite such a record as "nothing of this part yet", which
    keeps the rest of what arrived. Ollama splits a file into equal parts of total/16, 100 MB to 1 GB."""
    blobs = models_dir() / "blobs"
    broken: set[Path] = set()
    for record in blobs.glob("sha256-*-partial-*"):
        try:
            json.loads(record.read_text(encoding="utf-8"))["Offset"]
        except (OSError, ValueError, KeyError, TypeError):
            broken.add(record.with_name(record.name.rsplit("-", 1)[0]))
    for data in broken:
        total = data.stat().st_size if data.is_file() else 0
        if not total:  # nothing arrived: let it be planned again
            for record in blobs.glob(f"{data.name}-*"):
                record.unlink(missing_ok=True)
            continue
        size = min(max(total // 16, 100_000_000), 1_000_000_000)
        for n in range((total + size - 1) // size):
            record = data.with_name(f"{data.name}-{n}")
            try:
                json.loads(record.read_text(encoding="utf-8"))["Offset"]
            except (OSError, ValueError, KeyError, TypeError):
                record.write_text(json.dumps(
                    {"N": n, "Offset": n * size, "Size": min(size, total - n * size), "Completed": 0}))


def _start_server(wait: float) -> bool:
    global _started_proc
    if running():
        return True
    binary = find_binary()
    if not binary:
        return False
    kwargs: dict = {"stdin": subprocess.DEVNULL}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    if binary != user_binary():
        try:
            _repair_unfinished_models()
        except OSError:
            logger.warning("Could not check unfinished model downloads", exc_info=True)
    log = _log_file()
    try:
        _started_proc = subprocess.Popen([binary, "serve"], env=_server_env(binary),  # noqa: S603
                                         stdout=log or subprocess.DEVNULL, stderr=log or subprocess.DEVNULL, **kwargs)
    except OSError as exc:
        logger.warning("Could not start ollama: %s", exc)
        return False
    finally:
        if log:
            log.close()  # the server has its own handle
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
        if not _pull_idle.is_set():
            _closing.set()  # the pull closes its connection; the server then saves where each part got to
            _pull_idle.wait(3)
            time.sleep(1.5)
            _closing.clear()
        if sys.platform == "win32":  # terminate() would leave the model runner it started behind
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(_started_proc.pid)], check=False,  # noqa: S603,S607
                           capture_output=True, timeout=20, creationflags=0x08000000)
        else:
            _started_proc.terminate()
    _started_proc = None


# --------------------------------------------------------------------------- #
# Pull a model (streams /api/pull)
# --------------------------------------------------------------------------- #
def valid_model_name(model: str) -> bool:
    """A plain local model: no registry path, no shell characters, and no cloud model (those need an account)."""
    return bool(model) and len(model) <= 100 and not any(c in model for c in " \t\r\n/\\;&|`$") \
        and not model.endswith(("-cloud", ":cloud"))


def pull_model(job: Job, model: str) -> None:
    if not valid_model_name(model):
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
    _pull_idle.clear()
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 loopback
            for raw in resp:
                if _closing.is_set():
                    raise RuntimeError("The download stopped because the app is closing; it carries on next time")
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
    finally:
        _pull_idle.set()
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
# Automatic setup: the server and one model, continued after a restart until done or skipped
# --------------------------------------------------------------------------- #
def _available() -> list[str]:
    return installed_models() if running() else sorted(local_manifests())


def _free(folder: Path) -> tuple[int, int]:
    """``(device, free bytes)`` of the disk that holds, or will hold, ``folder``."""
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return folder.stat().st_dev, shutil.disk_usage(folder).free


def _fits(server_bytes: int, server_disk: int, model_bytes: int) -> bool:
    try:
        need: dict[int, int] = {}
        free: dict[int, int] = {}
        for folder, wanted in ((Path(settings.DATA_DIR), server_disk), (models_dir(), model_bytes)):
            if wanted:
                device, space = _free(folder)
                need[device] = need.get(device, _DISK_MARGIN) + wanted
                free[device] = space
    except OSError:
        return True  # cannot tell: the download itself reports a full disk
    return all(free[d] >= n for d, n in need.items())


def plan(wanted: str = "") -> dict:
    """What setting up local AI would download here: the server (unless there is one) and a model. A smaller
    model is chosen when the disk is short; ``possible`` is False, with the reason, when nothing fits."""
    recommended = system_probe.recommended_model()
    result = {"possible": False, "model": "", "server_bytes": 0, "model_bytes": 0, "total_bytes": 0, "reason": ""}
    if not recommended:
        result["reason"] = "This computer has under 4 GB of memory, so interviews use the built-in engine (no AI model)."
        return result
    # A server of ours that is older than the pinned one counts as missing: it is replaced.
    have_server = bool(user_binary()) or ollama_server.current() or (running() and not ollama_server.installed())
    why_not = "" if have_server else ollama_server.unsupported()
    if why_not:
        result["reason"] = f"{why_not}, so interviews use the built-in engine."
        return result
    server_bytes = 0 if have_server else ollama_server.remaining_bytes()
    server_disk = 0 if have_server else server_bytes + ollama_server.disk_needed()
    wanted = wanted or config_store.load()["ollama_model"] or recommended
    choices = [wanted, *(m for m in SUPPORTED_MODELS[SUPPORTED_MODELS.index(wanted) + 1:])] \
        if wanted in SUPPORTED_MODELS else [wanted]
    models = _available()
    for model in choices:
        model_bytes = 0 if resolve_model(model, models) else MODEL_BYTES.get(model, 0)
        if _fits(server_bytes, server_disk, model_bytes):
            result.update(possible=True, model=model, server_bytes=server_bytes, model_bytes=model_bytes,
                          total_bytes=server_bytes + model_bytes)
            if model != wanted:
                result["reason"] = f"Disk space is short, so the smaller model {model} is used."
            return result
    smallest = MODEL_BYTES[SUPPORTED_MODELS[-1]]
    needed = (server_disk + smallest + _DISK_MARGIN) / 1e9
    result["reason"] = (f"Not enough free disk space for local AI: about {needed:.0f} GB is needed. Free some "
                        "space; until then interviews use the built-in engine.")
    return result


def setup_job(job: Job) -> None:
    """Server, then model, then switch interviews over. Safe to run again at any point."""
    try:
        _setup(job)
    except jobs.Cancelled:
        config_store.save({"ai_setup": ""})  # cancelling is skipping: do not start it again by itself
        raise


def _setup(job: Job) -> None:
    chosen = plan()
    if not chosen["possible"]:
        raise RuntimeError(chosen["reason"])
    model = chosen["model"]
    total = chosen["total_bytes"] or 1
    if not user_binary() and not ollama_server.current() and (not running() or ollama_server.installed()):
        already = ollama_server.build().size - chosen["server_bytes"]  # here from an earlier attempt

        def progress(done: int, size: int) -> None:
            job.update((done - already) * 100 / total,
                       f"Downloading the AI server {done // (1024 * 1024)} / {size // (1024 * 1024)} MB")

        job.update(0, "Downloading the AI server…")
        ollama_server.install(job, progress)
        stop_server_we_started()  # an older server of ours, if it was running
    if not running() and not start_server(FIRST_START_SECONDS):
        raise RuntimeError("The AI server did not start. Restart FixItLab to try again.")
    job.checkpoint()
    name = resolve_model(model, installed_models())
    if name:
        config_store.save({"ollama_model": name})
    else:
        # The pull reports its own 0-100: show it as the last part of the whole.
        before = chosen["server_bytes"] * 100 / total
        pull_model(_Part(job, before, 100 - before), model)
    config_store.save({"ai_setup": "", "interview_llm": "ollama"})
    apply_interview_llm()
    job.finish(f"Local AI is ready: {config_store.load()['ollama_model']}")


class _Part:
    """One step of a job: its 0-100 covers ``span`` of the whole, from ``base``."""

    def __init__(self, job: Job, base: float, span: float):
        self.job, self.base, self.span = job, base, span

    def checkpoint(self) -> None:
        self.job.checkpoint()

    def update(self, percent: float | None = None, message: str | None = None) -> None:
        self.job.update(None if percent is None else self.base + percent * self.span / 100, message)

    def finish(self, message: str = "") -> None:
        self.update(100, message)


def request_setup(model: str = "") -> Job:
    """The person asked for local AI (wizard or Settings). Remembered until it is done."""
    if model and model not in SUPPORTED_MODELS:
        raise ValueError("Unknown model")
    updates = {"ai_setup": "pending", "interview_llm": "ollama"}
    if model:
        updates["ollama_model"] = model
    elif not config_store.load()["ollama_model"]:
        updates["ollama_model"] = system_probe.recommended_model()
    config_store.save(updates)
    apply_interview_llm()
    job = jobs.start("ai-setup", setup_job)
    _keep_trying()
    return job


def _wanted() -> bool:
    cfg = config_store.load()
    if cfg["interview_llm"] == "builtin":
        return False
    if cfg["ai_setup"] == "pending":
        return True
    # The app's own server is older than the one this version pins: bring it up to date.
    return bool(cfg["ollama_model"] and ollama_server.installed() and not ollama_server.current()
                and not user_binary())


def _keep_trying() -> None:
    """One background thread that restarts setup after a failure until it succeeds or is skipped."""
    global _setup_thread
    with _setup_lock:
        _retry_wake.set()
        if _setup_thread is None or not _setup_thread.is_alive():
            _setup_thread = threading.Thread(target=_retry_loop, daemon=True, name="ai-setup-retry")
            _setup_thread.start()


def _retry_loop() -> None:
    attempt = 0
    while _wanted():
        job = jobs.start("ai-setup", setup_job)  # joins the one already running
        while job.state == "running":
            time.sleep(1)
        if job.state != "error":
            return
        _retry_wake.clear()
        if _retry_wake.wait(_RETRY_SECONDS[min(attempt, len(_RETRY_SECONDS) - 1)]):
            attempt = 0  # asked for again
        else:
            attempt += 1


def resume_setup() -> bool:
    """At app start: carry on with a setup that was not finished, without being asked."""
    if not _wanted():
        return False
    _keep_trying()
    return True


def setup_status() -> dict:
    job = jobs.latest("ai-setup")
    return {"pending": config_store.load()["ai_setup"] == "pending", "job": job.to_dict() if job else None,
            "plan": plan(), "model_bytes": MODEL_BYTES}


# --------------------------------------------------------------------------- #
# What an earlier version installed, and the server in the data folder
# --------------------------------------------------------------------------- #
def _windows_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama"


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


def uninstall_server() -> None:
    """Remove the server this app put in its data folder."""
    job = jobs.latest("ai-setup")
    if job is not None and job.state == "running":
        raise ValueError("Local AI is being set up. Cancel that first.")
    if not ollama_server.installed():
        raise ValueError("There is no AI server of FixItLab's to remove")
    stop_server_we_started()
    ollama_server.remove()
    _forget_if_gone()


def _forget_if_gone() -> None:
    if not find_binary() and not running():
        config_store.save({"interview_llm": "auto", "ai_setup": ""})
    apply_interview_llm()


def uninstall() -> None:
    """Remove the Ollama application, only if an earlier version of this app installed it."""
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
    config_store.save({"installed_tools": {}})
    _forget_if_gone()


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

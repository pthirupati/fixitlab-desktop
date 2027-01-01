"""
FixItLab Desktop settings.

Runs the whole platform on one laptop with zero external services:

    Postgres   -> SQLite (WAL)
    Redis      -> in-process LocMem cache
    Channels   -> in-memory channel layer
    RabbitMQ   -> Celery eager mode (tasks run inline) + in-process scheduler
    nginx      -> the desktop shell talks to 127.0.0.1 directly
    Vault      -> not used (a per-install secret key is generated on first run)

The server settings (config/settings.py) are imported unchanged and only the
infrastructure bindings are overridden, so every app, model, view and lab keeps
behaving exactly as before.

Select with:  DJANGO_SETTINGS_MODULE=config.settings_desktop
"""
import atexit
import os
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

from desktop.certs import ensure_ca_bundle

ensure_ca_bundle()


# --------------------------------------------------
# Per-user data directory (db, media, secrets, scenario packs, logs)
# --------------------------------------------------
def _under_test() -> bool:
    """`manage.py test`, unittest or pytest from a checkout (never the packaged app)."""
    if getattr(sys, "frozen", False):
        return False
    return sys.argv[1:2] == ["test"] or sys.argv[0].endswith("-m unittest") or "pytest" in sys.modules


def _default_data_dir() -> Path:
    if os.environ.get("FIXITLAB_DATA_DIR"):
        return Path(os.environ["FIXITLAB_DATA_DIR"]).expanduser()
    if _under_test():
        # A test run must never touch the learner's real folder: tests write logs, fill
        # and clear the lab cache and save wizard settings. Exported so that programs a
        # test starts stay out of it too.
        scratch = tempfile.mkdtemp(prefix="fixitlab-test-data-")
        atexit.register(shutil.rmtree, scratch, True)
        os.environ["FIXITLAB_DATA_DIR"] = scratch
        return Path(scratch)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "FixItLab"


DATA_DIR = _default_data_dir()
for _sub in ("", "media", "logs", "scenario_packs", "cache"):
    (DATA_DIR / _sub).mkdir(parents=True, exist_ok=True)
try:
    DATA_DIR.chmod(0o700)  # progress, logs and the secret key are nobody else's business
except OSError:
    pass  # Windows, or a folder on a filesystem without permissions


def _load_or_create_secret() -> str:
    """Stable secret key generated once per install and kept in the data dir."""
    f = DATA_DIR / "secret.key"
    if f.exists():
        key = f.read_text().strip()
        if key:  # a crash during first run can leave it empty: make a new one
            return key
    key = secrets.token_urlsafe(64)
    # Private from the moment it is created, not only after a later chmod.
    with os.fdopen(os.open(f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
        fh.write(key)
    return key


# --------------------------------------------------
# Env defaults MUST be set before the base settings are imported, because the
# base module reads required variables (SECRET_KEY, POSTGRES_*, CELERY_*).
# setdefault: an explicit environment value always wins.
# --------------------------------------------------
_PORT = os.environ.get("FIXITLAB_PORT", "8765")
_INSTALL_KEY = _load_or_create_secret()
_defaults = {
    "DJANGO_SECRET_KEY": _INSTALL_KEY,
    # One local user: HS256 with the per-install secret replaces the RSA key pair.
    "JWT_ALGORITHM": "HS256",
    "JWT_HS256_SECRET": _INSTALL_KEY,
    "DJANGO_DEBUG": "False",
    "DJANGO_ALLOWED_HOSTS": "127.0.0.1,localhost",
    # Required by base settings; unused in desktop mode.
    "POSTGRES_DB": "unused",
    "POSTGRES_USER": "unused",
    "POSTGRES_PASSWORD": "unused",
    "POSTGRES_HOST": "localhost",
    "POSTGRES_PORT": "5432",
    "REDIS_HOST": "localhost",
    "REDIS_PORT": "6379",
    "CELERY_BROKER_URL": "memory://",
    "CELERY_RESULT_BACKEND": "cache+memory://",
    "EMAIL_HOST": "localhost",
    "EMAIL_HOST_USER": "",
    "EMAIL_HOST_PASSWORD": "",
    "FRONTEND_URL": f"http://127.0.0.1:{_PORT}",
    "CORS_ALLOWED_ORIGINS": f"http://127.0.0.1:{_PORT},http://localhost:{_PORT}",
    "CSRF_TRUSTED_ORIGINS": f"http://127.0.0.1:{_PORT},http://localhost:{_PORT}",
}
# A packaged app inherits whatever the user's shell exports (another project's
# DJANGO_DEBUG=true, VAULT_ENABLED, ...). None of it may change this app's posture.
# The same goes for another project's service credentials: with SENTRY_DSN or
# SENDGRID_API_KEY in the shell, this app would report errors or send mail to it.
_SERVER_ENV_PREFIXES = (
    "DJANGO_", "JWT_", "VAULT_", "SENTRY_", "ALERT_", "EMAIL_", "SENDGRID_", "GMAIL_", "STRIPE_", "RAZORPAY_",
    "GITHUB_CLIENT_", "GOOGLE_CLIENT_", "AWS_", "DO_", "CORS_", "CSRF_", "FRONTEND_URL", "SITE_URL",
    "SANDBOX_", "FIXITLAB_ALLOW_INSECURE_TEST_URLS", "FIXITLAB_TEST_PUBLIC_KEY", "FIXITLAB_SKIP_CONFIG_CHECK",
)


def _drop_server_env(environ) -> None:
    for name in [n for n in environ if n.startswith(_SERVER_ENV_PREFIXES) and n != "DJANGO_SETTINGS_MODULE"]:
        environ.pop(name, None)


if getattr(sys, "frozen", False):
    _drop_server_env(os.environ)
for _k, _v in _defaults.items():
    os.environ.setdefault(_k, _v)

# One learner, not a server's worth of them: fewer lab engines stay in memory. An idle one is restored from its
# snapshot when it is used again.
os.environ.setdefault("SIM_MAX_SESSIONS_PER_PROCESS", "8")
os.environ.setdefault("SIM_ENGINE_SOFT_IDLE_SECONDS", "900")
os.environ.setdefault("PLAYGROUND_MAX_SESSIONS", "12")

from .settings import *  # noqa: E402,F401,F403
from .settings import INSTALLED_APPS, MIDDLEWARE, REST_FRAMEWORK  # noqa: E402

DESKTOP_MODE = True
# Fixed, never from the environment: a rebound DNS name must not be accepted.
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
FIXITLAB_APP_VERSION = os.environ.get("FIXITLAB_APP_VERSION", "1.0.0")

# Desktop-only app (local session, system probe, wizard settings, scheduler) and
# its URLconf (= the full server routes + /api/desktop/).
INSTALLED_APPS = [*INSTALLED_APPS, "desktop"]
ROOT_URLCONF = "config.urls_desktop"
DEBUG = os.environ.get("DJANGO_DEBUG", "False").lower() in ("1", "true", "yes")

def _machine_time_zone() -> str:
    """The computer's zone, so that a "day" (streaks, activity calendar) is the learner's day."""
    try:
        from zoneinfo import ZoneInfo

        import tzlocal  # installed with celery

        name = tzlocal.get_localzone_name()
        ZoneInfo(name)
        return name
    except Exception:  # an unreadable or unknown zone must not stop the app
        return "UTC"


# Read before Django points this process at TIME_ZONE (UTC, unchanged for stored times).
LEARNER_TIME_ZONE = _machine_time_zone()

# --------------------------------------------------
# Database: SQLite file, WAL for concurrent reads while a lab writes.
# --------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": str(DATA_DIR / "fixitlab.sqlite3"),
        "OPTIONS": {
            "timeout": 30,
            # Take the write lock up front, so a busy database waits instead of failing.
            "transaction_mode": "IMMEDIATE",
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;",
        },
        "CONN_MAX_AGE": 0,
    }
}

# --------------------------------------------------
# Cache + channels: in-process (single-process desktop server)
# --------------------------------------------------
# Simulator consoles keep their state in the cache; on disk so it survives a restart.
CACHES = {"default": {
    "BACKEND": "desktop.file_cache.LockedFileCache",
    "LOCATION": str(DATA_DIR / "cache" / "django"),
    "VERSION": 1,
    "KEY_PREFIX": FIXITLAB_APP_VERSION,  # never unpickle another version's objects
    # Entries are lab and console state: room for a heavy user, and if it ever fills, drop a tenth rather than the default third.
    "OPTIONS": {"MAX_ENTRIES": 20000, "CULL_FREQUENCY": 10},
}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
# One engine process, so there is never another worker's newer copy of a lab to adopt. Adopting one
# would detach the open terminal from the engine the grader reads.
os.environ["SIM_ENGINE_CACHE_AUTHORITY"] = "0"

# --------------------------------------------------
# Celery: run tasks inline; periodic jobs are driven by desktop_scheduler.
# --------------------------------------------------
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = False  # a failing background task must not 500 a request
CELERY_TASK_ACKS_LATE = False
CELERY_TASK_REJECT_ON_WORKER_LOST = False

# --------------------------------------------------
# Files
# --------------------------------------------------
MEDIA_ROOT = DATA_DIR / "media"
STATIC_ROOT = DATA_DIR / "cache" / "staticfiles"
SERVE_MEDIA = True
# Practice labs have no time limit here: nothing is being billed, and closing the app must not lose work.
FIXITLAB_UNTIMED_PRACTICE = True
SCENARIO_PACKS_DIR = DATA_DIR / "scenario_packs"
# Bundled scenario source (read by seed_scenarios and the admin sync helpers).
SCENARIOS_DIR = os.environ.get("FIXITLAB_SCENARIOS_DIR") or str(
    (Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) else BASE_DIR.parent) / "scenarios"
)

# Built web app served by the backend itself (no nginx). Packaged builds put it next to the exe.
FRONTEND_DIST_DIR = os.environ.get("FIXITLAB_FRONTEND_DIR") or str(
    (Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "frozen", False) else BASE_DIR.parent / "frontend") / "dist-desktop"
)

# Signed update manifest (hosted on Vercel / GitHub Pages). Empty disables update checks.
UPDATE_MANIFEST_URL = os.environ.get("FIXITLAB_UPDATE_URL", "https://fixitlab-desktop.vercel.app/manifest.json")
# Opt-in only: nothing is sent unless the user says yes (desktop/version_report.py).
VERSION_REPORT_URL = os.environ.get("FIXITLAB_VERSION_REPORT_URL", "https://fixitlab-desktop.vercel.app/api/version-report")

# --------------------------------------------------
# Network posture: loopback only, plain HTTP (never exposed beyond the machine)
# --------------------------------------------------
SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
USE_X_FORWARDED_HOST = False
ADMIN_REQUIRE_MFA = False  # single local user, no remote admin surface

# Links the backend writes (Jira tickets) must open in this app, not a server.
SITE_URL = f"http://127.0.0.1:{_PORT}"

# Single local user: IP allow-listing / audit middleware add nothing on loopback.
MIDDLEWARE = [m for m in MIDDLEWARE if "AdminIPRestrictionMiddleware" not in m]
# First in line: refuse other websites and other programs before anything else runs.
MIDDLEWARE = ["desktop.guard.LocalGuardMiddleware", *MIDDLEWARE]
# Set only by a developer running the Vite dev server against a source checkout.
DESKTOP_DEV_ORIGINS = () if getattr(sys, "frozen", False) else tuple(
    o for o in [os.environ.get("FIXITLAB_DEV_ORIGIN", "")] if o)

# No throttling: one user on their own machine must never be rate-limited by the local server (labs poll aggressively),
# and every throttled request would rewrite a history file in the cache. A rate of None lets a request through without
# recording it; the scopes stay listed so view-level throttle_classes still resolve.
REST_FRAMEWORK = {**REST_FRAMEWORK}
REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"] = []
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {
    scope: None for scope in [*REST_FRAMEWORK.get("DEFAULT_THROTTLE_RATES", {}), "interview_stt", "interview_tts"]
}
# No blanket throttle: it rewrote a request history in the file cache on every request, under one lock, for one person
# on their own computer. Views that name a throttle of their own keep it.
REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"] = []
# A body that is not a JSON object is a 400 on every endpoint, not a 500.

# --------------------------------------------------
# Email: no SMTP on a laptop. Anything that "sends" is written to the log.
# --------------------------------------------------
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

# --------------------------------------------------
# Logging: plain text file in the data dir
# --------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"},
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(DATA_DIR / "logs" / "fixitlab.log"),
            "maxBytes": 5 * 1024 * 1024,
            "backupCount": 3,
            "formatter": "plain",
        },
    },
    "root": {"handlers": ["console", "file"], "level": "INFO"},
}

# --------------------------------------------------
# Desktop feature flags consumed by the runtime/wizard code (added in later phases)
# --------------------------------------------------
LAB_RUNTIME = os.environ.get("FIXITLAB_LAB_RUNTIME", "auto")  # auto | docker | simulation
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "")  # empty = chosen by the setup wizard

# Learners run their own code on their own computer: there is no Docker sandbox
# to demand, and demanding one made every coding lab impossible to pass. Code
# still runs in a separate process with a scrubbed environment and time limits.
SANDBOX_DOCKER = False
# macOS and Linux: keep that code off the network and out of the user's files (common/learner_sandbox.py);
# elsewhere (and on Windows) it runs as WebAssembly (common/wasm_sandbox.py); where neither is possible it is not
# run. SQL is confined by common/sql_guard.py everywhere.
LEARNER_CODE_SANDBOX = True
LEARNER_CODE_WASM = True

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
import os
import secrets
import sys
from pathlib import Path

from desktop.certs import ensure_ca_bundle

ensure_ca_bundle()


# --------------------------------------------------
# Per-user data directory (db, media, secrets, scenario packs, logs)
# --------------------------------------------------
def _default_data_dir() -> Path:
    if os.environ.get("FIXITLAB_DATA_DIR"):
        return Path(os.environ["FIXITLAB_DATA_DIR"]).expanduser()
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


def _load_or_create_secret() -> str:
    """Stable secret key generated once per install and kept in the data dir."""
    f = DATA_DIR / "secret.key"
    if f.exists():
        return f.read_text().strip()
    key = secrets.token_urlsafe(64)
    f.write_text(key)
    try:
        f.chmod(0o600)
    except OSError:
        pass  # Windows
    return key


# --------------------------------------------------
# Env defaults MUST be set before the base settings are imported, because the
# base module reads required variables (SECRET_KEY, POSTGRES_*, CELERY_*).
# setdefault: an explicit environment value always wins.
# --------------------------------------------------
_PORT = os.environ.get("FIXITLAB_PORT", "8765")
_SECRET = _load_or_create_secret()
_defaults = {
    "DJANGO_SECRET_KEY": _SECRET,
    # One local user: HS256 with the per-install secret replaces the RSA key pair.
    "JWT_ALGORITHM": "HS256",
    "JWT_HS256_SECRET": _SECRET,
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
    "CORS_ALLOWED_ORIGINS": f"http://127.0.0.1:{_PORT},http://localhost:{_PORT},http://localhost:5173",
    "CSRF_TRUSTED_ORIGINS": f"http://127.0.0.1:{_PORT},http://localhost:{_PORT},http://localhost:5173",
}
for _k, _v in _defaults.items():
    os.environ.setdefault(_k, _v)

from .settings import *  # noqa: E402,F401,F403
from .settings import INSTALLED_APPS, MIDDLEWARE, REST_FRAMEWORK  # noqa: E402

DESKTOP_MODE = True
FIXITLAB_APP_VERSION = os.environ.get("FIXITLAB_APP_VERSION", "0.1.3")

# Desktop-only app (local session, system probe, wizard settings, scheduler) and
# its URLconf (= the full server routes + /api/desktop/).
INSTALLED_APPS = [*INSTALLED_APPS, "desktop"]
ROOT_URLCONF = "config.urls_desktop"
DEBUG = os.environ.get("DJANGO_DEBUG", "False").lower() in ("1", "true", "yes")

# --------------------------------------------------
# Database: SQLite file, WAL for concurrent reads while a lab writes.
# --------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": str(DATA_DIR / "fixitlab.sqlite3"),
        "OPTIONS": {
            "timeout": 30,
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL; PRAGMA foreign_keys=ON;",
        },
        "CONN_MAX_AGE": 0,
    }
}

# --------------------------------------------------
# Cache + channels: in-process (single-process desktop server)
# --------------------------------------------------
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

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

# --------------------------------------------------
# Network posture: loopback only, plain HTTP (never exposed beyond the machine)
# --------------------------------------------------
SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
USE_X_FORWARDED_HOST = False
ADMIN_REQUIRE_MFA = False  # single local user, no remote admin surface

# Single local user: IP allow-listing / audit middleware add nothing on loopback.
MIDDLEWARE = [m for m in MIDDLEWARE if "AdminIPRestrictionMiddleware" not in m]

# Looser throttles: one user on their own machine must never be rate-limited by
# the local server (labs poll aggressively). Scopes stay registered so
# view-level throttle_classes keep resolving their rates.
REST_FRAMEWORK = {**REST_FRAMEWORK}
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {
    scope: "100000/minute" for scope in REST_FRAMEWORK.get("DEFAULT_THROTTLE_RATES", {})
}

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

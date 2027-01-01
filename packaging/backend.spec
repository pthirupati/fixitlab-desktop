# PyInstaller spec for the FixItLab local backend.
#   cd <repo> && backend/.venv/bin/pyinstaller packaging/backend.spec --noconfirm \
#       --distpath build/backend-dist --workpath build/pyi-work
# Inputs expected to exist (see tools/build_all.sh):
#   frontend/dist-desktop/        npm run build:desktop
#   build/catalog/                tools/build_catalog_db.py   (catalog.sqlite3.gz + catalog.version)
import os
import pathlib
import sys
from PyInstaller.utils.hooks import collect_all, collect_submodules, collect_data_files, copy_metadata

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
BACKEND = os.path.join(ROOT, "backend")
CATALOG = os.environ.get("FIXITLAB_CATALOG_DIR", os.path.join(ROOT, "build", "catalog"))

datas, binaries, hiddenimports = [], [], []

def fs_modules(pkg):
    """Dotted names of every module under backend/<pkg>, found by walking the filesystem.
    (collect_submodules() would IMPORT each one, which needs Django configured.)"""
    base = os.path.join(BACKEND, pkg)
    names = [pkg]
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", ".venv", "tests", "node_modules")]
        rel = os.path.relpath(dirpath, BACKEND).replace(os.sep, ".")
        if "__init__.py" in filenames:
            names.append(rel)
        for f in filenames:
            if f.endswith(".py") and f != "__init__.py" and not f.startswith("test_"):
                names.append(rel + "." + f[:-3])
    return names


# Our own packages are imported dynamically (INSTALLED_APPS, urlconfs, migrations, management commands).
for pkg in ("apps", "config", "common", "celery_app", "desktop"):
    hiddenimports += fs_modules(pkg)
# Non-code files that live beside our modules (seed YAML, fixtures, templates...).
for sub in ("apps", "config", "common", "celery_app", "desktop"):
    for dirpath, dirnames, filenames in os.walk(os.path.join(BACKEND, sub)):
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", "tests")]
        for f in filenames:
            if not f.endswith((".py", ".pyc")):
                src = os.path.join(dirpath, f)
                datas.append((src, os.path.relpath(dirpath, BACKEND)))

# The SQL grading harness embeds these two files' source text (apps/labs/code_exec.py).
for rel in ("common/sql_guard.py", "apps/labs/sql_dialect.py"):
    datas.append((os.path.join(BACKEND, rel), os.path.dirname(rel)))

datas.append((os.path.join(BACKEND, "common", "ts_check.js"), "common"))
# pg8000 reads its own version from its package metadata when it is imported.
for name in ("pg8000", "scramp"):
    datas += copy_metadata(name)

# The WebAssembly sandbox for learner code (common/wasm_sandbox.py): its child program and guest bootstraps are read
# as files, and Windows and Linux ship the interpreters (macOS always has the system sandbox).
datas.append((os.path.join(BACKEND, "common", "wasm_runner.py"), "common"))
for name in ("boot.py", "boot.js", "web.js", "shell.sh"):
    datas.append((os.path.join(BACKEND, "common", "wasm_guest", name), os.path.join("common", "wasm_guest")))
BUNDLE_WASM = sys.platform != "darwin" or os.environ.get("FIXITLAB_BUNDLE_WASM") == "1"
if BUNDLE_WASM:
    d, b, h = collect_all("wasmtime")
    datas += d; binaries += b; hiddenimports += h
    datas += copy_metadata("wasmtime")
    if sys.platform == "linux":
        # collect_all only takes Linux libraries named lib*.so, and wasmtime's is _libwasmtime.so.
        import wasmtime
        root = pathlib.Path(wasmtime.__file__).parent
        libs = [(str(p), str(p.parent.relative_to(root.parent))) for p in root.glob("linux-*/_libwasmtime.so")]
        assert libs, "wasmtime's library is missing from the installed package"
        binaries += libs
    sys.path.insert(0, SPECPATH)
    from fetch_wasm import fetch as fetch_wasm  # noqa: E402

    WASM = os.path.join(ROOT, "build", "wasm")
    fetch_wasm(pathlib.Path(WASM))
    for built, how in (("shell.wasm", "python packaging/shell-vm/build.py (needs Docker)"),
                       ("python.wasm", "bash packaging/python-wasi/build.sh (needs Linux)")):
        if not os.path.exists(os.path.join(WASM, built)):
            raise SystemExit(f"build/wasm/{built} is missing: {how}")
    datas += [(WASM, "wasm")]

def wanted(name):
    """Twisted's own test suite is not part of the app."""
    return not (name.startswith("twisted.") and "test" in name.split("."))


def wanted_file(source):
    """The app is in English only: the other translations of Django and its add-ons are dead weight. So are tests."""
    parts = source.replace("\\", "/").split("/")
    if "locale" in parts:
        language = parts[parts.index("locale") + 1:][:1]
        # Python files (date formats) and the package markers stay.
        return source.endswith(".py") or language in (["en"], ["en_US"], ["__init__.py"], [])
    return not ("twisted" in parts and "test" in parts)


# Third-party packages with dynamic discovery / bundled data / templates.
for pkg in ("rest_framework", "rest_framework_simplejwt", "drf_spectacular", "django_filters", "corsheaders",
            "channels", "daphne", "django_celery_beat", "django_celery_results", "whitenoise", "celery",
            "kombu", "argon2", "twisted", "django"):
    d, b, h = collect_all(pkg, filter_submodules=wanted)
    datas += [entry for entry in d if wanted_file(entry[0])]; binaries += b; hiddenimports += h
hiddenimports += ["django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
                  "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles",
                  "django.contrib.sitemaps", "rest_framework.authtoken", "rest_framework_simplejwt.token_blacklist",
                  "django.core.cache.backends.locmem", "channels.layers", "kombu.transport.memory",
                  "celery.fixups.django", "celery.backends.cache", "sqlite3"]

datas += [
    (os.path.join(BACKEND, "templates"), "templates"),
    (os.path.join(ROOT, "frontend", "dist-desktop"), "dist-desktop"),
    (os.path.join(ROOT, "scenarios"), "scenarios"),
    (os.path.join(CATALOG, "catalog.sqlite3.gz"), "."),
    (os.path.join(CATALOG, "catalog.version"), "."),
]

# On-device speech recognition for mock interviews: engine, voice-activity model and the
# Whisper model (fetched and checksum-verified here, never committed).
sys.path.insert(0, SPECPATH)
from fetch_stt_model import fetch as fetch_stt_model  # noqa: E402

STT_MODEL = os.path.join(ROOT, "build", "stt-model")
fetch_stt_model(pathlib.Path(STT_MODEL))
datas += [(STT_MODEL, "stt-model")]
for pkg in ("faster_whisper", "ctranslate2", "onnxruntime", "tokenizers"):
    d, b, h = collect_all(pkg, filter_submodules=lambda name: not name.startswith(
        ("ctranslate2.converters", "onnxruntime.transformers", "onnxruntime.quantization", "onnxruntime.tools")))
    datas += d; binaries += b; hiddenimports += h
# The distribution metadata huggingface_hub and friends read at import time.
for dist in ("huggingface_hub", "tokenizers", "tqdm"):
    datas += copy_metadata(dist)

# Not needed at runtime on a laptop (optional, guarded imports) -> keeps the install small.
# Learners' programs may import any standard-library module.
hiddenimports += [m for m in sys.stdlib_module_names
                  if not m.startswith("_") and m not in ("antigravity", "this", "idlelib", "test", "tkinter", "turtle", "turtledemo")]
# "av" (PyAV) stays out on purpose: its wheels carry GPL codecs (x264, x265) and the app
# receives plain WAV (see apps/interviews/services/local_whisper.py).
excludes = ["spacy", "thinc", "sklearn", "scipy", "pandas", "matplotlib", "googleapiclient",
            "av", "hf_xet", "sympy", "torch", "transformers",
            "google", "psycopg2", "uvloop", "gunicorn", "tkinter", "IPython", "pytest", "setuptools._vendor",
            # The hosted service's cloud, secrets and error-reporting clients (boto3 alone is 20 MB). The app imports
            # them only where a server is configured (desktop/tests/test_app_shell_features.py starts it without them).
            "boto3", "botocore", "s3transfer", "paramiko", "hvac", "sentry_sdk",
            # Unused, and on Linux each pulls a GPL or LGPL system library into the installer (readline, gdbm,
            # keyutils through libtirpc).
            "readline", "_gdbm", "_dbm", "dbm.gnu", "dbm.ndbm", "nis",
            # Image and compression back ends nothing uses, and the Windows GUI toolkit with its 5 MB MFC library.
            "PIL._avif", "PIL.AvifImagePlugin", "zstandard._cffi", "zstandard.backend_cffi", "win32ui", "Pythonwin"]
if not BUNDLE_WASM:
    excludes.append("wasmtime")

a = Analysis([os.path.join(BACKEND, "desktop_entry.py")], pathex=[BACKEND], binaries=binaries, datas=datas,
             hiddenimports=hiddenimports, excludes=excludes, noarchive=False)
pyz = PYZ(a.pure)
# UTF-8 mode: Windows would otherwise read text files in the computer's code page and fail on lab content.
exe = EXE(pyz, a.scripts, [("X utf8=1", None, "OPTION")], exclude_binaries=True, name="fixitlab-backend", console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="fixitlab-backend", upx=False)

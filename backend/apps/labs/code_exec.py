"""Free, sandboxed code execution for grading coding-IDE scenarios.

Integrity philosophy (mirrors apps/labs/provisioner/simulation/validation.py):
    FAIL CLOSED. A coding scenario is solved ONLY when the user's real code,
    combined with the scenario's HIDDEN test cases, actually runs and every
    required assertion passes. We never trust a self-reported "pass" from the
    browser. Hidden tests live on the server and are executed here in a
    restricted subprocess — their source is never returned to the client.

No paid APIs / cloud services are used. Languages are graded with the
interpreters already present on the host:
    - Python      -> python3  (fully supported)
    - JavaScript  -> node      (supported when node is on PATH)
    - anything else -> "needs review" (never auto-passed)

Execution backends (selected per submission, fail-closed either way):

    1. Container (preferred, SECURITY_AUDIT C-01): when ``settings.SANDBOX_DOCKER``
       is on AND a Docker engine answers, the harness runs in a throwaway
       container with ``--network none``, a read-only rootfs, a non-root user,
       ``--cap-drop ALL``, ``--pids-limit``, and hard memory/CPU caps (see
       ``apps.labs.sandbox_runner``). This is the only backend that actually
       isolates network + host filesystem from user code.
    2. In-process subprocess (fallback / dev / CI): a fresh temp dir as cwd, a
       hard wall-clock timeout (process group killed on expiry), a scrubbed
       environment, and (on POSIX) RLIMIT_CPU / RLIMIT_AS / RLIMIT_FSIZE /
       RLIMIT_NPROC / RLIMIT_NOFILE / RLIMIT_CORE caps in a preexec hook. These
       bound *resource use* only — they do NOT provide network/FS isolation,
       which is why the container backend exists and is used in production.

The backend choice never affects the *verdict*: the harness and result parsing
are identical, so a pass in CI (in-process) is a pass in prod (container), and
a missing/failed engine falls back rather than auto-passing.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import signal
import functools
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings

from apps.labs import jsrealm
from common import learner_sandbox, sql_guard, wasm_sandbox

logger = logging.getLogger(__name__)

# Hard limits — deliberately conservative. Grading a single function should be
# fast and tiny; anything that needs more is treated as a failure, not a pass.
DEFAULT_TIMEOUT_SECONDS = 8
MAX_TIMEOUT_SECONDS = 20
# The WebAssembly Python has no OpenSSL, so PBKDF2 runs as Python code there (wasm_guest/boot.py): a few million rounds,
# which a password lab's checks add up to, take minutes. Doubled again by learner_sandbox.time_limit.
_WASM_PBKDF2_TIMEOUT_SECONDS = 118
MAX_OUTPUT_CHARS = 20_000
_CPU_SECONDS = 10          # RLIMIT_CPU (POSIX only)
_ADDRESS_SPACE_BYTES = 512 * 1024 * 1024   # 512 MB RLIMIT_AS
_FILE_SIZE_BYTES = 16 * 1024 * 1024        # 16 MB RLIMIT_FSIZE
_MAX_PROCESSES = 64        # RLIMIT_NPROC — stop fork bombs taking down the host
_MAX_OPEN_FILES = 256      # RLIMIT_NOFILE — bound fd exhaustion

# "sql" grades through the Python runtime: the harness drives stdlib sqlite3
# against a throwaway in-memory database, so it needs no new image, binary or
# dependency — which is what makes it safe to enable everywhere at once.
SUPPORTED_LANGUAGES = {"python", "javascript", "sql"}
# Languages we recognise but cannot safely auto-grade on the backend yet.
# These return needs_review instead of ever auto-passing (fail-closed).
NEEDS_REVIEW_LANGUAGES = {"bash", "shell", "sh", "java"}

# Languages whose harness IS a Python program, so they reuse the python image,
# argv and address-space limit even though the learner writes another language.
PYTHON_HOSTED_LANGUAGES = {"python", "sql"}

# Authoring ``language`` (what the IDE labels) → gradeable ``runtime``.
# Audit §Y2c: language and runtime must be separable so HTML labs can declare
# ``language: html`` while still grading through the JS PAGE_HTML harness.
AUTHORING_TO_RUNTIME = {
    "python": "python",
    "polars": "python",
    "sklearn": "python",
    "scikit-learn": "python",
    "javascript": "javascript",
    "js": "javascript",
    "node": "javascript",
    "nodejs": "javascript",
    "sql": "sql",
    "html": "javascript",
    "css": "javascript",
    "react": "javascript",
    "jsx": "javascript",
    "typescript": "javascript",
    "ts": "javascript",
    "bash": "bash",
    "shell": "bash",
    "sh": "bash",
    "java": "java",
}


# ``coding_spec.runtime`` values that run on the JavaScript engine with a framework around the learner's module
# (apps/labs/jsrealm): real React with JSX, or the in-memory Node APIs.
FRAMEWORK_RUNTIMES = jsrealm.FRAMEWORKS


def resolve_runtime(spec: dict | None, language_override: str | None = None) -> str:
    """Return the gradeable runtime for a coding_spec (audit §Y2c).

    Explicit ``coding_spec.runtime`` wins. Otherwise map the authoring
    ``language`` (or a request override) through AUTHORING_TO_RUNTIME.
    """
    spec = spec or {}
    explicit = str(spec.get("runtime") or "").strip().lower()
    if explicit:
        return explicit
    lang = str(language_override or spec.get("language") or "python").strip().lower()
    return AUTHORING_TO_RUNTIME.get(lang, lang)


# Puts a multi-file Python project behind `import`: the sources travel inside the one program the sandbox runs, so no
# file is written and the same composition works in the container, the subprocess and the WebAssembly back ends.
# Non-Python files are readable through the `projectfiles` module. Mirrored by frontend/src/utils/ide/projectBundle.js.
_PY_PROJECT_LOADER = '''import sys as _sys, types as _types
import importlib.abc as _abc, importlib.util as _util
def _install_project(sources, data):
    modules = {}
    for path, source in sources.items():
        parts = path[:-3].split("/")
        package = parts[-1] == "__init__"
        parts = parts[:-1] if package else parts
        for depth in range(1, len(parts)):
            modules.setdefault(".".join(parts[:depth]), ("", "", True))
        modules[".".join(parts)] = (path, source, package)
    tops = {name.split(".")[0] for name in modules}
    for name in [n for n in _sys.modules if n.split(".")[0] in tops]:
        del _sys.modules[name]

    class _ProjectFinder(_abc.MetaPathFinder, _abc.Loader):
        def find_spec(self, name, path=None, target=None):
            if name in modules:
                return _util.spec_from_loader(name, self, is_package=modules[name][2])
            return None

        def create_module(self, spec):
            return None

        def exec_module(self, module):
            path, source, _ = modules[module.__name__]
            exec(compile(source, path or module.__name__, "exec"), module.__dict__)

    _sys.meta_path[:] = [f for f in _sys.meta_path if type(f).__name__ != "_ProjectFinder"]
    _sys.meta_path.insert(0, _ProjectFinder())
    files = _types.ModuleType("projectfiles")
    files.FILES = dict(data)
    files.read = lambda path: files.FILES[path]
    files.paths = lambda prefix="": sorted(p for p in files.FILES if p.startswith(prefix))
    _sys.modules["projectfiles"] = files
'''


def _is_python_project(files: dict) -> bool:
    """A package folder (`name/__init__.py`) marks a project whose files import each other."""
    return any(str(path).endswith("/__init__.py") for path in files)


def _compose_python_project(files: dict, entrypoint: str) -> str:
    text = {str(p): c for p, c in files.items() if isinstance(c, str)}
    sources = {p: c for p, c in text.items() if p.endswith(".py") and p != entrypoint}
    data = {p: c for p, c in text.items() if not p.endswith(".py")}
    return f"{_PY_PROJECT_LOADER}_install_project({sources!r}, {data!r})\n\n{text.get(entrypoint, '')}"


MODULE_ENTRYPOINTS = ("App.jsx", "app.js")


def compose_user_code_from_files(files: dict, entrypoint: str = "") -> str:
    """Build gradeable source from a multi-file map.

    HTML/CSS projects inject ``PAGE_HTML`` / ``PAGE_CSS`` / ``PAGE_JS`` string
    constants so javascript tests can assert on markup without a browser DOM.
    """
    if not isinstance(files, dict) or not files:
        return ""
    # React and Node module labs are one module. Nothing is glued on: a draft of an earlier version of the lab
    # (solution.js) that is still saved with the session must not end up in the program.
    if entrypoint in MODULE_ENTRYPOINTS and isinstance(files.get(entrypoint), str):
        return files[entrypoint]
    if _is_python_project(files):
        return _compose_python_project(files, entrypoint)
    parts: list[str] = []
    html_parts: list[str] = []
    css_parts: list[str] = []
    browser_js: list[str] = []
    for path, content in files.items():
        if not isinstance(content, str):
            continue
        low = str(path).lower()
        base = low.rsplit("/", 1)[-1]
        if low.endswith((".html", ".htm")):
            # Markup assertions must see the page the browser renders, not text hidden in an
            # HTML comment (``<!-- <main></main> -->`` must not satisfy a "has <main>" test).
            html_parts.append(re.sub(r"<!--.*?-->", "", content, flags=re.S))
        elif low.endswith(".css"):
            # A rule inside a CSS comment styles nothing, so it must not satisfy a test either.
            css_parts.append(re.sub(r"/\*.*?(\*/|\Z)", "", content, flags=re.S))
        elif low.endswith((".js", ".mjs", ".cjs")) and base not in {
            "solution.js", "check.js", "test.js", "grader.js",
        }:
            browser_js.append(content)
    if html_parts or css_parts:
        parts.append(f"const PAGE_HTML = {json.dumps(''.join(html_parts))};")
        parts.append(f"const PAGE_CSS = {json.dumps(''.join(css_parts))};")
        parts.append(f"const PAGE_JS = {json.dumps(''.join(browser_js))};")
    for path, content in files.items():
        if path == entrypoint or not isinstance(content, str):
            continue
        low = str(path).lower()
        if low.endswith((".html", ".htm", ".css")):
            continue
        parts.append(content)
    if entrypoint and isinstance(files.get(entrypoint), str):
        elow = str(entrypoint).lower()
        if not elow.endswith((".html", ".htm", ".css")):
            parts.append(files[entrypoint])
    elif not parts and files:
        parts = [c for c in files.values() if isinstance(c, str)]
    return "\n\n".join(parts)


def _clip_error(text: str, limit: int = 2000) -> str:
    """At most ``limit`` characters, keeping the end: a traceback names its cause on the last line."""
    if len(text) <= limit:
        return text
    mark = "\n… [cut] …\n"
    head = limit // 4
    return text[:head] + mark + text[-(limit - head - len(mark)):]


@dataclass
class TestOutcome:
    name: str
    passed: bool
    message: str = ""
    hidden: bool = False


@dataclass
class GradeResult:
    """Outcome of grading a code submission against a set of tests."""
    ran: bool                       # did the code execute at all?
    all_passed: bool                # did every REQUIRED test pass?
    needs_review: bool = False      # language can't be auto-graded -> manual
    error: str = ""                 # compile / runtime / harness error
    error_code: str = ""            # machine-readable (e.g. sandbox_unavailable)
    stdout: str = ""
    outcomes: list[TestOutcome] = field(default_factory=list)

    def public_dict(self, reveal_hidden_names: bool = False) -> dict[str, Any]:
        """Serialise WITHOUT leaking hidden test internals.

        Hidden test *logic* never appears here (it was only ever a server-side
        string). Hidden test *names* stay masked unless the caller explicitly
        opts in (e.g. after the scenario is already solved).
        """
        tests = []
        for o in self.outcomes:
            if o.hidden and not reveal_hidden_names:
                tests.append({
                    "name": "Hidden test",
                    "passed": o.passed,
                    "hidden": True,
                    # message intentionally omitted — could leak expected values
                })
            else:
                tests.append({
                    "name": o.name,
                    "passed": o.passed,
                    "message": (o.message or "")[:500],
                    "hidden": o.hidden,
                })
        out = {
            "ran": self.ran,
            "all_passed": self.all_passed,
            "needs_review": self.needs_review,
            "error": _clip_error(self.error or ""),
            "stdout": (self.stdout or "")[:MAX_OUTPUT_CHARS],
            "tests": tests,
            "passed_count": sum(1 for o in self.outcomes if o.passed),
            "total_count": len(self.outcomes),
        }
        if self.error_code:
            out["error_code"] = self.error_code
        return out


def language_runtime_available(language: str) -> bool:
    lang = (language or "").lower()
    if lang in FRAMEWORK_RUNTIMES:
        lang = "javascript"
    if lang in PYTHON_HOSTED_LANGUAGES:
        # python: the running interpreter. sql: stdlib sqlite3, same interpreter.
        return True
    if lang == "javascript":
        if learner_sandbox.portable():
            return wasm_sandbox.available("javascript")  # QuickJS, no Node needed
        if _node_binary() is not None:
            return True
        # Production grades JS inside the Docker sandbox (node:20-alpine) even when
        # the app host has no node binary installed.
        try:
            from apps.labs import sandbox_runner
            return (
                sandbox_runner.docker_sandbox_enabled()
                and sandbox_runner.docker_runtime_available()
            )
        except Exception:
            return False
    return False


# ── low-level: run one program in a sandbox ────────────────────────────────

def _posix_preexec(limit_address_space: bool = True, limit_processes: bool = True, new_keyring: bool = False,
                   cpu_seconds: int = _CPU_SECONDS):
    """Drop the child into its own process group and apply resource limits.

    Running in a new session means a timeout can kill the WHOLE group (so a
    forked grandchild can't outlive the grade). Resource limits are best-effort:
    not every platform supports every limit, and we never want limit-setting to
    crash the grader, so each is guarded.

    `limit_address_space` is skipped for runtimes like Node/V8 that reserve a
    large *virtual* address space at startup — an RLIMIT_AS that is fine for
    CPython makes node abort immediately on Linux. Node memory is instead bounded
    by --max-old-space-size plus the CPU limit and wall-clock timeout.

    SECURITY NOTE: these rlimits bound *resource use* only. They do NOT provide
    network or filesystem isolation — user code still runs as this OS user and
    can read host files / open sockets. This in-process path is the FALLBACK for
    dev/CI; production isolates network + filesystem by running the grader in a
    dedicated network-less, read-only, non-root container (see
    apps.labs.sandbox_runner, enabled via settings.SANDBOX_DOCKER) per
    docs/SECURITY_AUDIT.md finding C-01.
    """
    try:
        os.setsid()
    except OSError:
        pass
    if new_keyring:
        learner_sandbox.new_session_keyring()
    # No core dumps (a crash could otherwise spill process memory to disk) and a
    # tight umask so any file the child writes isn't group/world readable.
    try:
        os.umask(0o077)
    except OSError:
        pass
    try:
        import resource
        limits = [
            (resource.RLIMIT_CPU, cpu_seconds, cpu_seconds),
            (resource.RLIMIT_FSIZE, _FILE_SIZE_BYTES, _FILE_SIZE_BYTES),
            # Anti fork-bomb: cap processes for the child. Best-effort — on a
            # shared uid the kernel counts existing processes too, so we never
            # let a failure here crash the grade (guarded below).
            (resource.RLIMIT_NPROC, _MAX_PROCESSES, _MAX_PROCESSES),
            (resource.RLIMIT_NOFILE, _MAX_OPEN_FILES, _MAX_OPEN_FILES),
            (resource.RLIMIT_CORE, 0, 0),
        ]
        if not limit_processes:
            # Shell-script harness (script_runner): RLIMIT_NPROC counts every process of this uid, so a 64 cap
            # makes the harness's own forks fail; the whole process group is killed on timeout instead and
            # production runs it in the container, where --pids-limit applies.
            limits = [lim for lim in limits if lim[0] != resource.RLIMIT_NPROC]
        if limit_address_space:
            limits.append((resource.RLIMIT_AS, _ADDRESS_SPACE_BYTES, _ADDRESS_SPACE_BYTES))
        for res, soft, hard in limits:
            try:
                resource.setrlimit(res, (soft, hard))
            except (ValueError, OSError):
                continue
    except ImportError:
        pass


def _node_binary() -> str | None:
    """A `node` on PATH, else the desktop shell's own binary acting as Node."""
    return shutil.which("node") or os.environ.get("FIXITLAB_NODE") or None


def _scrubbed_env() -> dict[str, str]:
    """A minimal environment with nothing inherited that could grant access."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": tempfile.gettempdir(),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        # No network proxies, no cloud creds, no DB urls.
        "NODE_OPTIONS": "--max-old-space-size=256",
    }
    if os.environ.get("FIXITLAB_NODE"):
        env["ELECTRON_RUN_AS_NODE"] = "1"  # ignored by a real node
    if os.name == "nt":  # Windows processes cannot start without these
        # PROCESSOR_ARCHITECTURE is what platform.machine() falls back to when its WMI query fails, as it can under
        # load; without it wasmtime refused to load ("unsupported architecture for wasmtime: ").
        env.update({k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP", "PROCESSOR_ARCHITECTURE") if k in os.environ})
    return env


def _run_program(
    argv: list[str],
    cwd: str,
    timeout: int,
    stdin_data: str = "",
    limit_address_space: bool = True,
    limit_processes: bool = True,
    sql_harness: bool = False,
) -> tuple[int | None, str, str, bool]:
    """Run argv in cwd. Returns (returncode, stdout, stderr, timed_out).

    ``sql_harness`` marks a child that runs only our own SQL harness: the learner's part is SQL text, confined inside
    SQLite by common/sql_guard.py, so it may start where there is no OS sandbox. Never set it for learner programs.
    """
    # The SQL harness stays on the native interpreter wherever the system sandbox does not take it.
    bare = sql_harness and (bool(learner_sandbox.refusal()) or learner_sandbox.portable())
    # wasmtime reserves a lot of address space and runs threads; the guest has its own memory cap (wasm_sandbox).
    portable = not bare and learner_sandbox.portable()
    cpu_seconds = _CPU_SECONDS
    if portable:
        timeout = learner_sandbox.time_limit(timeout)
        cpu_seconds = max(_CPU_SECONDS, timeout + 5)
        limit_address_space = limit_processes = False
    # No process cap out here in two cases, because it counts every process and thread of the user: under bubblewrap
    # it goes inside the sandbox (bwrap itself could not start), and a bare SQL child could not start its watchdog
    # thread. Learner SQL cannot start processes.
    boxed = (sys.platform == "linux" and bool(getattr(settings, "LEARNER_CODE_SANDBOX", False)) and not bare
             and not portable)
    # Linux counts threads against that cap too: without a sandbox, node (the runtime that also skips the address-space
    # limit) could not start its own threads for a user who already has that many.
    threaded = sys.platform == "linux" and not limit_address_space
    preexec = (
        functools.partial(_posix_preexec, limit_address_space=limit_address_space,
                          limit_processes=limit_processes and not boxed and not bare and not threaded, new_keyring=boxed,
                          cpu_seconds=cpu_seconds)
        if os.name == "posix" else None
    )
    try:
        proc = subprocess.Popen(
            argv if bare else learner_sandbox.wrap(argv, cwd, max_processes=_MAX_PROCESSES if limit_processes else 0,
                                                   seconds=timeout),
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_scrubbed_env(),
            text=True,
            preexec_fn=preexec,
            start_new_session=(os.name == "posix"),
            encoding="utf-8",
            errors="replace",  # learner code may print arbitrary bytes
        )
    except learner_sandbox.SandboxUnavailable as exc:
        return None, "", str(exc), False
    except (OSError, ValueError) as exc:
        return None, "", f"failed to start runtime: {exc}", False

    try:
        stdout, stderr, timed_out = _communicate_bounded(proc, stdin_data, timeout)
    except Exception as exc:  # pragma: no cover - defensive
        _kill_process_tree(proc)
        return None, "", f"runtime error: {exc}", False

    finally:
        if sys.platform == "darwin":
            _kill_session(proc.pid)  # Linux: bubblewrap's process namespace ends them

    return proc.returncode, stdout, stderr, timed_out


def _kill_session(leader: int) -> None:
    """Kill what a finished program left running, also jobs that moved to their own process group (`set -m`).

    The child is started as a session leader, so its descendants keep its pid as their session id.
    """
    try:
        listed = subprocess.run(["/bin/ps", "-A", "-o", "pid="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return
    for pid in map(int, listed.split()):
        try:
            if pid != os.getpid() and os.getsid(pid) == leader:
                os.kill(pid, signal.SIGKILL)
        except OSError:
            continue


# Kept per stream. The verdict is printed last, so the end matters as much as the start.
_KEEP_HEAD_CHARS = 1_000_000
_KEEP_TAIL_CHARS = 4_000_000


def _communicate_bounded(proc: "subprocess.Popen", stdin_data: str, timeout: int) -> tuple[str, str, bool]:
    """Like ``communicate`` but without buffering everything a runaway print loop writes.

    Returns (stdout, stderr, timed_out). Each stream keeps its first and last part only.
    """
    def drain(pipe, head: list, tail: deque) -> None:
        head_len = tail_len = 0
        try:
            while True:
                chunk = pipe.read(65536)
                if not chunk:
                    return
                if head_len < _KEEP_HEAD_CHARS:
                    head.append(chunk)
                    head_len += len(chunk)
                    continue
                tail.append(chunk)
                tail_len += len(chunk)
                while tail_len - len(tail[0]) >= _KEEP_TAIL_CHARS:
                    tail_len -= len(tail.popleft())
        except (OSError, ValueError):
            return  # pipe closed under us after a kill

    def feed() -> None:
        try:
            if stdin_data:
                proc.stdin.write(stdin_data)
            proc.stdin.close()
        except (OSError, ValueError):
            pass  # the program exited without reading its input

    kept = [([], deque()), ([], deque())]
    readers = [threading.Thread(target=drain, args=(pipe, *kept[i]), daemon=True)
               for i, pipe in enumerate((proc.stdout, proc.stderr))]
    for t in [*readers, threading.Thread(target=feed, daemon=True)]:
        t.start()
    deadline = time.monotonic() + timeout
    for t in readers:
        t.join(max(0.0, deadline - time.monotonic()))
    timed_out = any(t.is_alive() for t in readers)
    if not timed_out:
        try:
            proc.wait(max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            timed_out = True
    if timed_out:
        _kill_process_tree(proc)
        for t in readers:
            t.join(3)
        try:
            proc.wait(3)
        except subprocess.TimeoutExpired:  # pragma: no cover - unkillable
            pass
    out, err = ("".join(head) + "".join(tail) for head, tail in kept)
    return out, err, timed_out


def _kill_process_tree(proc: "subprocess.Popen") -> None:
    try:
        if os.name == "posix":
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except Exception:
            pass


# ── harness builders ────────────────────────────────────────────────────────
# We build a single self-contained program: the user's code + the test cases +
# a tiny runner that prints a machine-readable result line. This keeps grading
# to ONE sandboxed process per submission and avoids importing user modules in
# our own interpreter (which would be unsafe and could pollute state).

_PY_RESULT_PREFIX = "__FIXITLAB_RESULT__:"
_JS_RESULT_PREFIX = "__FIXITLAB_RESULT__:"


def _build_python_harness(
    user_code: str,
    tests: list[dict],
    *,
    inject_polars: bool = False,
    inject_sklearn: bool = False,
    result_prefix: str | None = None,
) -> str:
    """Compose a Python program that runs each test and emits a JSON verdict.

    Each test dict has {name, code, hidden}. `code` runs inside a function with
    the user's globals in scope; raising (e.g. via assert) marks it failed.
    """
    payload = json.dumps(
        [{"name": t.get("name", f"test_{i}"),
          "code": t.get("code", ""),
          "hidden": bool(t.get("hidden"))}
         for i, t in enumerate(tests)]
    )
    shim_inject = ""
    if inject_polars:
        from apps.labs.polars_shim import POLARS_SHIM_SOURCE
        shim_inject += (
            "exec(" + repr(POLARS_SHIM_SOURCE) + ", _g)\n"
            "_g['pl'] = _g.get('pl')\n"
        )
    if inject_sklearn:
        from apps.labs.sklearn_shim import SKLEARN_SHIM_SOURCE
        shim_inject += (
            "exec(" + repr(SKLEARN_SHIM_SOURCE) + ", _g)\n"
            "_g['sklearn'] = _g.get('sklearn')\n"
            "_g['imblearn'] = _g.get('imblearn')\n"
            "_g['train_test_split'] = _g.get('train_test_split')\n"
            "_g['LogisticRegression'] = _g.get('LogisticRegression')\n"
            "_g['accuracy_score'] = _g.get('accuracy_score')\n"
            "_g['SMOTE'] = _g.get('SMOTE')\n"
        )
    # The user's code and the tests are embedded as data and exec'd inside the
    # sandboxed child only — never in our process.
    return (
        "import json, sys, io, traceback\n"
        "_USER_SRC = " + repr(user_code) + "\n"
        "_TESTS = json.loads(" + repr(payload) + ")\n"
        "_g = {'__name__': '__fixitlab__'}\n"
        + shim_inject
        + "_results = []\n"
        "_compile_error = None\n"
        "try:\n"
        "    exec(compile(_USER_SRC, '<solution>', 'exec'), _g)\n"
        "except Exception:\n"
        "    _compile_error = traceback.format_exc(limit=3)\n"
        "for _t in _TESTS:\n"
        "    if _compile_error is not None:\n"
        "        _results.append({'name': _t['name'], 'passed': False, 'hidden': _t['hidden'], 'message': 'solution failed to load'})\n"
        "        continue\n"
        "    _local = dict(_g)\n"
        "    try:\n"
        "        exec(compile(_t['code'], '<test:'+_t['name']+'>', 'exec'), _local)\n"
        "        _results.append({'name': _t['name'], 'passed': True, 'hidden': _t['hidden'], 'message': ''})\n"
        "    except AssertionError as _e:\n"
        "        _results.append({'name': _t['name'], 'passed': False, 'hidden': _t['hidden'], 'message': (str(_e) or 'assertion failed')})\n"
        "    except Exception:\n"
        "        _results.append({'name': _t['name'], 'passed': False, 'hidden': _t['hidden'], 'message': traceback.format_exc(limit=2).splitlines()[-1] if traceback.format_exc(limit=2).strip() else 'error'})\n"
        "sys.stdout.write('\\n" + (result_prefix or _PY_RESULT_PREFIX) + "' + json.dumps({'compile_error': _compile_error, 'results': _results}))\n"
    )


_SQL_HARNESS_TEMPLATE = '''\
import json, sys, sqlite3, traceback
_guard = {{}}
exec(compile({guard_src}, "sql_guard", "exec"), _guard)
_guard["confine_process"]()
_USER_SRC = {user_src}
_TESTS = json.loads({payload})
_DIALECT = {dialect!r}
_FIXTURE_SRC = {fixture_src}
_FILES = json.loads({files_json})
_FILES0 = json.loads({files0_json})
_results = []
_compile_error = None


def _fresh():
    """A database with the learner's script applied, isolated per test.

    Rebuilt for every test so a test that INSERTs or DROPs cannot change the
    result of the next one — the SQL equivalent of the python harness copying
    globals per test. In-memory, so this costs microseconds. For a lab that declares
    dialect mysql / postgresql the script runs statement by statement through the dialect
    layer (apps/labs/sql_dialect.py) and the engine handle is returned with the connection.
    """
    if _DIALECT in ("mysql", "postgresql"):
        con = sqlite3.connect(":memory:", isolation_level=None)
        eng = Engine(con, _DIALECT, _FILES, _FILES0)
        for _st in split_statements(_FIXTURE_SRC, _DIALECT):
            eng.execute(_st)
        eng.lock()
        for _st in split_statements(_USER_SRC, _DIALECT):
            eng.execute(_st)
        eng.refresh_catalog()
        return con, eng
    con = sqlite3.connect(":memory:")
    con.executescript(_USER_SRC)
    return con, None


try:
    _probe = _fresh()[0]
    _probe.close()
except Exception as _e:
    # A syntax error in the learner's SQL is one compile_error, not N identical
    # test failures. Report sqlite's own message ("near \\"TABL\\": syntax error")
    # rather than a Python traceback — the traceback's frames are all harness
    # internals, which tell a SQL learner nothing and leak our file layout.
    _compile_error = _e.message if (_DIALECT and type(_e).__name__ == "SqlError") else "{{}}: {{}}".format(type(_e).__name__, _e)

for _t in _TESTS:
    if _compile_error is not None:
        _results.append({{"name": _t["name"], "passed": False,
                          "hidden": _t["hidden"], "message": "solution failed to load"}})
        continue
    _con = None
    try:
        _con, _eng = _fresh()

        def rows(sql, params=()):
            """All result rows as a list of tuples."""
            return _con.execute(sql, params).fetchall()

        def scalar(sql, params=()):
            """First column of the first row, or None when there are no rows."""
            r = _con.execute(sql, params).fetchone()
            return r[0] if r else None

        def tables():
            return [r[0] for r in _con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name")]

        def columns(table):
            return [r[1] for r in _con.execute("PRAGMA table_info(" + str(table) + ")")]

        def indexes(table):
            return [r[1] for r in _con.execute("PRAGMA index_list(" + str(table) + ")")]

        def explain(sql):
            """Query plan text — lets a lab assert an index is actually used."""
            return " ".join(str(r[-1]) for r in
                            _con.execute("EXPLAIN QUERY PLAN " + sql))

        def sql(stmt):
            """Run one statement through the lab's dialect (SHOW ..., KILL ..., SET GLOBAL ..., SELECT ...) and return its rows."""
            _out = []
            for _s in split_statements(stmt, _DIALECT):
                _r = _eng.execute(_s)
                _out = _r.get("rows", [])
            return _out

        def sql_err(stmt):
            """The engine-style error message a statement produces, or None when it succeeds."""
            try:
                for _s in split_statements(stmt, _DIALECT):
                    _eng.execute(_s)
            except Exception as _x:
                return getattr(_x, "message", str(_x))
            return None

        def fresh_fixture():
            """A pristine copy of the lab's read-only fixture (what the data looked like BEFORE the learner's script): (connection, engine)."""
            _c = sqlite3.connect(":memory:", isolation_level=None)
            _e = Engine(_c, _DIALECT, _FILES, _FILES0)
            for _s in split_statements(_FIXTURE_SRC, _DIALECT):
                _e.execute(_s)
            return _c, _e

        _local = {{
            "rows": rows, "scalar": scalar, "tables": tables, "columns": columns,
            "indexes": indexes, "explain": explain, "db": _con, "sqlite3": sqlite3,
            "sql": sql, "sql_err": sql_err, "engine": _eng, "FILES": _FILES, "fresh_fixture": fresh_fixture,
        }}
        exec(compile(_t["code"], "<test:" + _t["name"] + ">", "exec"), _local)
        _results.append({{"name": _t["name"], "passed": True,
                          "hidden": _t["hidden"], "message": ""}})
    except AssertionError as _e:
        _results.append({{"name": _t["name"], "passed": False, "hidden": _t["hidden"],
                          "message": (str(_e) or "assertion failed")}})
    except Exception:
        _tb = traceback.format_exc(limit=2)
        _results.append({{"name": _t["name"], "passed": False, "hidden": _t["hidden"],
                          "message": _tb.splitlines()[-1] if _tb.strip() else "error"}})
    finally:
        if _con is not None:
            _con.close()

sys.stdout.write("\\n{prefix}" + json.dumps(
    {{"compile_error": _compile_error, "results": _results}}))
'''


def _dialect_source() -> str:
    """Source text of apps/labs/sql_dialect.py (stdlib only), embedded verbatim into dialect labs' harnesses."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sql_dialect.py")
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _guard_source() -> str:
    """Source text of common/sql_guard.py, run by every SQL harness before the learner's SQL."""
    with open(sql_guard.__file__.removesuffix("c"), encoding="utf-8") as fh:
        return fh.read()


def _norm_dialect(dialect: str | None) -> str:
    d = str(dialect or "").strip().lower()
    return {"postgres": "postgresql", "pg": "postgresql", "mariadb": "mysql"}.get(d, d) if d in ("mysql", "postgresql", "postgres", "pg", "mariadb") else ""


def _build_sql_harness(user_code: str, tests: list[dict], result_prefix: str | None = None, dialect: str | None = None,
                       fixture: str = "", files: dict | None = None, files0: dict | None = None) -> str:
    """Compose a Python program that grades SQL against stdlib sqlite3.

    The learner's submission is a SQL *script* (DDL + DML), applied with
    ``executescript``. Each test is a Python snippet with query helpers in scope —
    ``rows`` / ``scalar`` / ``tables`` / ``columns`` / ``indexes`` / ``explain`` —
    so a test can assert on real query results rather than on the text of the SQL:

        assert scalar("SELECT COUNT(*) FROM orders") == 3
        assert "idx_orders_customer" in indexes("orders")
        assert "USING INDEX" in explain("SELECT * FROM orders WHERE customer_id = 1")

    Emits the same JSON verdict as the python/js harnesses, so the result parsing,
    fail-closed rules and hidden-test handling downstream are unchanged.
    """
    payload = json.dumps(
        [{"name": t.get("name", f"test_{i}"),
          "code": t.get("code", ""),
          "hidden": bool(t.get("hidden"))}
         for i, t in enumerate(tests)]
    )
    dia = _norm_dialect(dialect)
    body = _SQL_HARNESS_TEMPLATE.format(
        user_src=repr(user_code), payload=repr(payload), prefix=(result_prefix or _PY_RESULT_PREFIX), dialect=dia,
        guard_src=repr(_guard_source()), fixture_src=repr(fixture or ""), files_json=repr(json.dumps(files or {})), files0_json=repr(json.dumps(files0 if files0 is not None else (files or {}))),
    )
    return (_dialect_source() + "\n\n" + body) if dia else body


_SQL_RUN_TEMPLATE = '''\
import json, sys, sqlite3
_guard = {{}}
exec(compile({guard_src}, "sql_guard", "exec"), _guard)
_guard["confine_process"]()
_SRC = {user_src}
_SETUP = {setup_src}
_SILENT = {silent_src}
_DIALECT = {dialect!r}
_FILES = json.loads({files_json})
_FILES0 = json.loads({files0_json})
_WANT_SCHEMA = {want_schema!r}
_MAX_ROWS = 60
_out = []
_con = sqlite3.connect(":memory:", isolation_level=None)   # autocommit, like executescript in grading (VACUUM must work)
_eng = None


def _emit(obj):
    sys.stdout.write("\\n{prefix}" + json.dumps(obj, default=repr))


def _msg(e):
    return getattr(e, "message", None) or "{{}}: {{}}".format(type(e).__name__, e)


def _split(src):
    if _DIALECT:
        return [(s, s.vertical) for s in split_statements(src, _DIALECT)]
    _buf, _stmts = "", []
    for _ch in src:
        _buf += _ch
        # split after each ';' that really ends a statement (a trigger body's inner ';' does not)
        if _ch == ";" and sqlite3.complete_statement(_buf):
            _stmts.append((_buf.strip(), False))
            _buf = ""
    if _buf.strip():
        _stmts.append((_buf.strip(), False))
    return _stmts


def _text(x):
    return x.text if hasattr(x, "text") else x


def _run_quiet(src):
    for _s, _v in _split(src):
        if not _text(_s).strip().rstrip(";").strip():
            continue
        if _eng is not None:
            _eng.execute(_s)
        else:
            _con.execute(_s)


def _schema():
    _tabs = []
    for _name, _typ in _con.execute("SELECT name, type FROM main.sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY type DESC, name").fetchall():
        _cols = [{{"name": c[1], "type": c[2] or "", "pk": bool(c[5]), "notnull": bool(c[3])}} for c in _con.execute('PRAGMA main.table_info("%s")' % _name)]
        if _DIALECT == "mysql":
            for _c in _cols:
                _ct = _con.execute("SELECT type FROM __lab.col_types WHERE tbl=? AND col=?", (_name, _c["name"])).fetchone()
                if _ct:
                    _c["type"] = _ct[0]
        _idx = []
        if _typ == "table":
            for _i in _con.execute('PRAGMA main.index_list("%s")' % _name).fetchall():
                _idx.append({{"name": _i[1], "unique": bool(_i[2]), "columns": [c[2] for c in _con.execute('PRAGMA main.index_info("%s")' % _i[1])]}})
        try:
            _n = _con.execute('SELECT COUNT(*) FROM main."%s"' % _name).fetchone()[0] if _typ == "table" else None
        except Exception:
            _n = None
        _tabs.append({{"name": _name, "kind": _typ, "columns": _cols, "indexes": _idx, "rows": _n}})
    return _tabs


try:
    if _DIALECT:
        _eng = Engine(_con, _DIALECT, _FILES, _FILES0)
    _n = 0
    if _SETUP.strip():
        # read-only fixture (schema and data of the lab): applied silently, only a failure is reported
        try:
            _run_quiet(_SETUP)
        except Exception as _e:
            _emit({{"statements": [{{"n": 0, "sql": "(lab fixture)", "error": _msg(_e)}}]}})
            sys.exit(0)
    if _eng is not None:
        _eng.lock()
    if _SILENT.strip():
        try:
            _run_quiet(_SILENT)
        except Exception as _e:
            _emit({{"statements": [{{"n": 0, "sql": "(your solution.sql)", "error": _msg(_e)}}]}})
            sys.exit(0)
    for _s, _vert in _split(_SRC):
        _stext = _text(_s)
        if not _stext.strip().rstrip(";").strip():
            continue
        _n += 1
        _lines = [_l for _l in _stext.strip().splitlines() if _l.strip() and not _l.strip().startswith("--")]
        _head = (_lines[0] if _lines else _stext.strip().splitlines()[0]).strip()[:120]
        try:
            if _eng is not None:
                _st = _eng.execute(_s)
                if _vert:
                    _st["vertical"] = True
                _ent = {{"n": _n, "sql": _head}}
                if "columns" in _st:
                    _rows = _st["rows"]
                    _ent.update({{"columns": _st["columns"], "rows": _rows[:_MAX_ROWS], "truncated": len(_rows) > _MAX_ROWS}})
                else:
                    _ent["changes"] = _st.get("changes", 0)
                for _k in ("tag", "message", "notices", "vertical", "note", "title"):
                    if _st.get(_k) is not None:
                        _ent[_k] = _st[_k]
                _out.append(_ent)
            else:
                _cur = _con.execute(_s)
                if _cur.description:
                    _rows = _cur.fetchmany(_MAX_ROWS + 1)
                    _out.append({{"n": _n, "sql": _head, "columns": [d[0] for d in _cur.description],
                                  "rows": [list(r) for r in _rows[:_MAX_ROWS]],
                                  "truncated": len(_rows) > _MAX_ROWS}})
                else:
                    _out.append({{"n": _n, "sql": _head, "changes": _con.total_changes}})
        except Exception as _e:
            _out.append({{"n": _n, "sql": _head, "error": _msg(_e)}})
            break
    try:
        _con.commit()
    except Exception:
        pass
    _res = {{"statements": _out, "dialect": _DIALECT or "sqlite"}}
    if _WANT_SCHEMA:
        if _eng is not None:
            try:
                _eng.refresh_catalog()
            except Exception:
                pass
        _res["schema"] = _schema()
    _emit(_res)
except SystemExit:
    raise
except Exception as _e:
    _emit({{"statements": [{{"n": 0, "sql": "(lab)", "error": _msg(_e)}}]}})
'''


def run_sql_script(user_code: str, timeout: int = 8, setup: str = "", *, dialect: str | None = None,
                   silent_prefix: str = "", want_schema: bool = False, files: dict | None = None, files0: dict | None = None) -> dict:
    """Run a learner's SQL script once on a throwaway in-memory SQLite and return what each
    statement produced (rows for queries, an error for the first failing statement).

    This is the lab's Run button: it shows real engine output (including EXPLAIN QUERY PLAN) and
    never grades. It uses the same sandbox/backend selection as grading and fails closed in the
    same way. `setup` is the lab's read-only fixture; it is applied first and its statements are not
    echoed back. `silent_prefix` (the learner's own solution.sql) is applied after the fixture and also
    not echoed, which is how the SQL console explores the state the script would leave. With
    ``want_schema`` the result also carries a catalogue of the resulting tables, columns and indexes.
    """
    timeout = max(1, min(int(timeout or DEFAULT_TIMEOUT_SECONDS), MAX_TIMEOUT_SECONDS))
    if not (user_code or "").strip() and not want_schema:
        return {"ok": False, "error": "Nothing to run.", "statements": []}
    dia = _norm_dialect(dialect)
    harness = _SQL_RUN_TEMPLATE.format(user_src=repr(user_code or ""), setup_src=repr(setup or ""), silent_src=repr(silent_prefix or ""),
                                       dialect=dia, want_schema=bool(want_schema), prefix=_PY_RESULT_PREFIX, guard_src=repr(_guard_source()),
                                       files_json=repr(json.dumps(files or {})), files0_json=repr(json.dumps(files0 if files0 is not None else (files or {}))))
    if dia:
        harness = _dialect_source() + "\n\n" + harness
    workdir = tempfile.mkdtemp(prefix="fixitlab_sqlrun_")
    try:
        script = os.path.join(workdir, "_runner.py")
        with open(script, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(harness)
        try:
            rc, stdout, stderr, timed_out = _execute(
                "sql", harness, "_runner.py", [sys.executable, "-I", "-B", script], workdir, timeout,
                limit_address_space=True,
            )
        except InProcessExecutionForbidden:
            return {"ok": False, "error": "The SQL sandbox is offline. Try again in a few minutes.",
                    "statements": []}
        if timed_out:
            return {"ok": False, "error": f"Execution timed out after {timeout}s.", "statements": []}
        verdict = _parse_verdict(stdout)
        if verdict is None:
            return {"ok": False, "error": _clip_error((stderr or "").strip() or "The script produced no result.", 500),
                    "statements": []}
        stmts = verdict.get("statements", [])
        out = {"ok": not any("error" in s for s in stmts), "error": "", "statements": stmts,
               "dialect": verdict.get("dialect") or "sqlite"}
        if "schema" in verdict:
            out["schema"] = verdict["schema"]
        return out
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _build_js_harness(user_code: str, tests: list[dict], *, api_client: dict | None = None,
                      result_prefix: str | None = None) -> str:
    """Compose a Node program that runs each test and emits a JSON verdict.

    Each test runs in a fresh Function whose body is `user_code` immediately
    followed by the test snippet, so the test sees the user's declarations
    (functions, consts, classes) through normal lexical scope. assert() throws
    on failure. A standalone compile of the user code first surfaces syntax
    errors as a single compile_error rather than N identical test failures.

    When ``api_client`` is set (or truthy empty dict), inject mockFetch from the
    shared api_client_mock routes so graded fetch() never opens a socket.
    """
    payload = json.dumps(
        [{"name": t.get("name", f"test_{i}"),
          "code": t.get("code", ""),
          "hidden": bool(t.get("hidden"))}
         for i, t in enumerate(tests)]
    )
    user_src_json = json.dumps(user_code)
    prelude = ""
    if api_client is not None:
        from apps.labs.api_client_mock import build_mock_fetch_prelude, _DEFAULT_ROUTES
        routes = None
        if isinstance(api_client, dict) and api_client.get("routes"):
            routes = api_client["routes"]
        prelude = build_mock_fetch_prelude(routes if routes is not None else _DEFAULT_ROUTES)
    return (
        prelude
        + "const TESTS = " + payload + ";\n"
        "const USER_SRC = " + user_src_json + ";\n"
        "const assert = (c, m) => { if (!c) throw new Error(m || 'assertion failed'); };\n"
        "const results = [];\n"
        "let compileError = null;\n"
        "try { new Function('assert', USER_SRC); }\n"
        "catch (e) { compileError = String(e && e.stack ? e.stack : e); }\n"
        "for (const t of TESTS) {\n"
        "  if (compileError !== null) { results.push({name:t.name, passed:false, hidden:t.hidden, message:'solution failed to load'}); continue; }\n"
        "  try {\n"
        "    const fn = new Function('assert', USER_SRC + '\\n;(function(){\\n' + t.code + '\\n})();');\n"
        "    fn(assert);\n"
        "    results.push({name:t.name, passed:true, hidden:t.hidden, message:''});\n"
        "  } catch (e) { results.push({name:t.name, passed:false, hidden:t.hidden, message:String(e && e.message ? e.message : e)}); }\n"
        "}\n"
        "process.stdout.write('\\n" + (result_prefix or _JS_RESULT_PREFIX) + "' + JSON.stringify({compile_error: compileError, results}));\n"
    )


def _parse_verdict(stdout: str, prefix: str = _PY_RESULT_PREFIX) -> dict | None:
    idx = stdout.rfind(prefix)
    if idx == -1:
        return None
    try:
        return json.loads(stdout[idx + len(prefix):])
    except (ValueError, json.JSONDecodeError):
        return None


# ── sealed harness: hidden tests are not readable by learner code ───────────
# The harness (learner code + hidden tests + verdict writer) used to be one file in
# the learner's working directory, executed by the same interpreter that ran the
# learner's code. Learner code could therefore `open("_runner.py")`, read
# `sys.modules["__main__"]._TESTS` / `process.argv[1]`, and also print a forged
# verdict line and exit before the real one. Now:
#   * the file on disk is a tiny launcher that reads the real harness from a payload
#     file, DELETES the payload and itself, and only then runs the payload inside a
#     function scope (no module-level globals hold the tests);
#   * if the payload cannot be deleted the launcher refuses to run (fail closed);
#   * the verdict line carries a per-run random token that is never part of the
#     learner-visible source, and the verdict must name exactly the expected tests.
# Residual: code that deliberately walks interpreter frames or the GC while a test
# is executing can still see that test. Removing that needs the learner code and the
# tests in separate processes; this does not attempt it.
_PAYLOAD_NAME = "_payload.dat"

_PY_LAUNCHER = """\
import os, sys


def _boot():
    here = os.path.dirname(os.path.abspath(__file__))
    payload = os.path.join(here, "%(payload)s")
    me = os.path.abspath(__file__)
    try:
        with open(payload, encoding="utf-8") as fh:
            src = fh.read()
    finally:
        for f in (payload, me):
            try:
                os.unlink(f)
            except OSError:
                pass
    if os.path.exists(payload):
        sys.stderr.write("sandbox could not seal the harness\\n")
        os._exit(3)
    exec(compile(src, "<harness>", "exec"), {"__name__": "__main__"})


_boot()
"""

_JS_LAUNCHER = """\
(function () {
  const fs = require('fs'), path = require('path');
  const payload = path.join(__dirname, '%(payload)s');
  let src;
  try { src = fs.readFileSync(payload, 'utf8'); }
  finally {
    for (const f of [payload, __filename]) { try { fs.unlinkSync(f); } catch (e) {} }
  }
  if (fs.existsSync(payload)) { process.stderr.write('sandbox could not seal the harness\\n'); process.exit(3); }
  new Function('require', src)(require);
})();
"""


def _seal_harness(language: str, harness: str) -> tuple[str, dict[str, str]]:
    """Return (launcher_source, {payload_name: harness}) for a built harness."""
    launcher = _JS_LAUNCHER if language == "javascript" else _PY_LAUNCHER
    return launcher % {"payload": _PAYLOAD_NAME}, {_PAYLOAD_NAME: harness}


# ── execution backend dispatch ──────────────────────────────────────────────

class InProcessExecutionForbidden(RuntimeError):
    """Raised when in-process grading is refused (production fail-closed).

    SECURITY_AUDIT S-01: in production we must never execute untrusted user code
    in the backend process (the container bind-mounts the Docker socket; an
    in-process escape could reach the daemon → host root). When the container
    sandbox is enabled but unavailable, we refuse rather than fall back, and
    ``grade_submission`` turns this into a ``needs_review`` verdict.
    """


# ── fail-closed monitoring (AUDIT L2690) ────────────────────────────────────
# The fail-closed path below is *correct* but was silent: a Docker-socket outage
# on the labs engine turns every coding submission into needs_review, and the
# only signal was a logger.error nobody tails. We keep a process-local counter
# and fire an operational alert (common.alerting — a no-op unless the operator
# configured ALERT_WEBHOOK_URL/ALERT_EMAIL) so the outage is visible.
#
# The alert is rate-limited: a broken engine fails on EVERY submission, so an
# unthrottled alert would spam the webhook once per learner keystroke-to-submit.
# One alert per _ALERT_COOLDOWN_SECONDS per process is enough to page someone.
_ALERT_COOLDOWN_SECONDS = 900.0  # 15 min — long enough to not spam, short
                                 # enough that a fresh outage pages within a cycle
_failclosed_lock = threading.Lock()
_failclosed_state: dict[str, float] = {"count": 0.0, "last_alert_monotonic": 0.0}


def failclosed_grading_stats() -> dict:
    """Snapshot of how often grading has fail-closed in this process.

    ``count`` is monotonic per-process (workers restart; this is a signal, not a
    ledger). Exposed for ops/health surfaces and asserted by tests.
    """
    with _failclosed_lock:
        return {"count": int(_failclosed_state["count"])}


def reset_failclosed_grading_stats() -> None:
    """Test-only: clear the counter and the alert cooldown (module state)."""
    with _failclosed_lock:
        _failclosed_state["count"] = 0.0
        _failclosed_state["last_alert_monotonic"] = 0.0


def _record_failclosed_grading(sandbox_enabled: bool, container_reachable: bool) -> None:
    """Count a fail-closed grade and, at most once per cooldown, alert on it.

    Never raises — this runs on the grading path and a broken alert channel must
    not turn a needs_review into a 500.
    """
    now = time.monotonic()
    with _failclosed_lock:
        _failclosed_state["count"] += 1
        count = int(_failclosed_state["count"])
        last = _failclosed_state["last_alert_monotonic"]
        should_alert = (last == 0.0) or (now - last) >= _ALERT_COOLDOWN_SECONDS
        if should_alert:
            _failclosed_state["last_alert_monotonic"] = now

    if not should_alert:
        return

    try:
        from apps.labs import sandbox_runner
        health = sandbox_runner.sandbox_health()
    except Exception:  # pragma: no cover - defensive; health is best-effort
        health = {}

    try:
        from common.alerting import send_alert

        send_alert(
            "Coding-lab grading is FAILING CLOSED: the container sandbox is "
            f"unreachable, so submissions are being deferred to manual review "
            f"instead of graded. SANDBOX_DOCKER={sandbox_enabled}, "
            f"container_reachable={container_reachable}, "
            f"fail-closed grades this process={count}, "
            f"last probe error={health.get('last_error', 'n/a')!r}, "
            f"consecutive probe failures={health.get('consecutive_failures', 'n/a')}. "
            "Ops: check DOCKER_SOCKET reachability from the labs engine and that "
            "python:3.12-alpine / node:20-alpine are pullable.",
            level="critical",
            title="FixitLab: coding labs ungradeable (sandbox down)",
        )
    except Exception as exc:  # noqa: BLE001 — monitoring must never break grading
        logger.warning("code_exec: fail-closed alert could not be sent: %s", exc)


def _inprocess_grading_allowed() -> bool:
    """Whether running user code in THIS process is permitted.

    The signal is ``SANDBOX_DOCKER``: when the operator has turned the container
    sandbox ON (production default — see settings.SANDBOX_DOCKER, which defaults
    True when DEBUG is False), in-process grading is a host-isolation hole and is
    FORBIDDEN — grading must use the container or fail closed. When the sandbox is
    OFF (dev/CI, and Django's test runner which forces DEBUG=False), the
    in-process rlimit subprocess is the accepted backend so grading works without
    a Docker engine.

    We key on SANDBOX_DOCKER rather than DEBUG because Django's test runner sets
    ``settings.DEBUG = False`` for every test; keying on DEBUG would forbid
    in-process grading during the test suite (and the green pipeline) even though
    no container engine is present there. SANDBOX_DOCKER is the operator's
    explicit "I have a sandbox, use it" switch and stays False in dev/CI/tests.
    """
    from django.conf import settings
    return not bool(getattr(settings, "SANDBOX_DOCKER", False))


def _execute(
    language: str,
    harness_source: str,
    script_name: str,
    argv: list[str],
    workdir: str,
    timeout: int,
    *,
    limit_address_space: bool,
    limit_processes: bool = True,
    extra_files: dict[str, str] | None = None,
) -> tuple[int | None, str, str, bool]:
    """Run the harness via the best available backend.

    Returns (returncode, stdout, stderr, timed_out). Prefers the isolated
    Docker container (network-less, read-only, non-root — SECURITY_AUDIT C-01/
    S-01) when SANDBOX_DOCKER is on and the engine is reachable.

    SECURITY_AUDIT S-01 — FAIL CLOSED in production. If the container backend is
    unavailable we fall back to the in-process subprocess ONLY in dev/CI
    (DEBUG=True). In production we refuse: running untrusted user code in the
    backend process — which bind-mounts the Docker socket for trusted monitoring
    — could let a sandbox escape reach the daemon and root the host. Instead we
    raise ``InProcessExecutionForbidden`` and ``grade_submission`` returns a safe
    ``needs_review`` verdict (never a silent on-host execution, never an
    auto-pass).
    """
    try:
        from apps.labs import sandbox_runner
        use_container = sandbox_runner.docker_runtime_available()
        sandbox_enabled = sandbox_runner.docker_sandbox_enabled()
    except Exception:  # pragma: no cover - settings/SDK issue
        use_container = False
        sandbox_enabled = False

    if use_container:
        try:
            return sandbox_runner.run_in_container(
                language, script_name, harness_source, timeout,
                extra_files=extra_files,
            )
        except sandbox_runner.SandboxUnavailable as exc:
            logger.warning(
                "code_exec: container sandbox unavailable (%s).", exc,
            )
            try:
                sandbox_runner.invalidate_docker_probe_cache(str(exc))
            except Exception:
                pass
            use_container = False
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning(
                "code_exec: container sandbox raised %r.", exc,
            )
            use_container = False
            try:
                sandbox_runner.invalidate_docker_probe_cache(repr(exc))
            except Exception:
                pass

    # Container backend not used or it failed. Decide whether the in-process
    # fallback is permitted.
    if not _inprocess_grading_allowed():
        logger.error(
            "code_exec: refusing in-process grading in production "
            "(SANDBOX_DOCKER=%s, container reachable=%s). Failing closed.",
            sandbox_enabled, use_container,
        )
        # AUDIT L2690: emit a counter + (rate-limited) alert so this outage is
        # observable. Best-effort — never let monitoring change the verdict.
        _record_failclosed_grading(sandbox_enabled, False)
        raise InProcessExecutionForbidden(
            "container sandbox required in production; in-process grading refused"
        )

    # "sql" is only ever the generated SQL harness (grade_submission, run_sql_script); see _run_program.
    sql_harness = language == "sql"
    why = learner_sandbox.refusal()
    if why and not sql_harness:  # no usable OS sandbox: callers report this instead of a failed test
        raise InProcessExecutionForbidden(why)

    return _run_program(
        argv, workdir, timeout, limit_address_space=limit_address_space,
        limit_processes=limit_processes, sql_harness=sql_harness,
    )


# ── public entry point ──────────────────────────────────────────────────────

def grade_submission(
    language: str,
    user_code: str,
    tests: list[dict],
    *,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    api_client: dict | None = None,
    authoring_language: str | None = None,
    dialect: str | None = None,
    fixture: str = "",
    files: dict | None = None,
    files0: dict | None = None,
) -> GradeResult:
    """Run user_code against `tests` in a sandbox and return a GradeResult.

    `tests` is a list of {name, code, hidden}. A test passes if its snippet runs
    without raising. all_passed is True ONLY when every test ran and passed —
    an empty test list, a missing runtime, a compile error, or a timeout all
    fail closed (all_passed=False).

    ``api_client`` (optional) injects mockFetch into the JS harness from the
    shared in-process route table — never a real socket.

    ``authoring_language`` (optional) is the IDE label (e.g. ``polars``) when
    ``language`` is the resolved gradeable runtime (``python``).
    """
    lang = (language or "").lower()
    auth_lang = (authoring_language or "").lower()
    timeout = max(1, min(int(timeout or DEFAULT_TIMEOUT_SECONDS), MAX_TIMEOUT_SECONDS))

    if lang in NEEDS_REVIEW_LANGUAGES:
        return GradeResult(
            ran=False, all_passed=False, needs_review=True,
            error=f"{lang} submissions need manual review — not auto-graded.",
        )
    if lang == "javascript" and auth_lang in ("typescript", "ts"):
        from apps.labs import optional_runtimes

        # With the optional compiler the types are really checked; without it the code runs as JavaScript, as before.
        if optional_runtimes.typescript_installed():
            try:
                errors, emitted = optional_runtimes.check_typescript(user_code)
            except RuntimeError as exc:
                return GradeResult(ran=False, all_passed=False, error=str(exc))
            if errors:
                return GradeResult(ran=False, all_passed=False, error=errors[:2000])
            user_code = emitted
    framework = lang if lang in FRAMEWORK_RUNTIMES else ""
    if framework:
        lang = "javascript"
        # React takes a while to load under WebAssembly.
        timeout = max(timeout, 15)
    if lang not in SUPPORTED_LANGUAGES:
        return GradeResult(
            ran=False, all_passed=False, needs_review=True,
            error=f"Unsupported language '{language}' — needs review.",
        )
    if not language_runtime_available(lang):
        # Fail closed: if we can't run it, we never call it a pass.
        return GradeResult(
            ran=False, all_passed=False, needs_review=True,
            error=f"Runtime for '{lang}' is not available on the server — needs review.",
        )
    if not tests:
        # No tests means we cannot prove correctness. Never auto-pass.
        return GradeResult(
            ran=False, all_passed=False,
            error="No tests defined for this scenario — cannot validate.",
        )

    # Per-run verdict token: the learner's code never sees it, so it cannot print a
    # forged verdict line (see "sealed harness" above).
    result_prefix = f"__FIXITLAB_RESULT_{secrets.token_hex(16)}__:"
    workdir = tempfile.mkdtemp(prefix="fixitlab_grade_")
    try:
        if lang in PYTHON_HOSTED_LANGUAGES:
            harness = (
                _build_sql_harness(user_code, tests, result_prefix=result_prefix, dialect=dialect, fixture=fixture, files=files, files0=files0) if lang == "sql"
                else _build_python_harness(
                    user_code, tests, result_prefix=result_prefix,
                    inject_polars=(auth_lang == "polars" or lang == "polars"),
                    inject_sklearn=(
                        auth_lang in ("sklearn", "scikit-learn")
                        or lang in ("sklearn", "scikit-learn")
                    ),
                )
            )
            script_name = "_runner.py"
            seal_lang = "python"
            argv_head = [sys.executable, "-I", "-B"]
        else:  # javascript
            harness = (jsrealm.build_harness(framework, user_code, tests, result_prefix) if framework
                       else _build_js_harness(user_code, tests, api_client=api_client, result_prefix=result_prefix))
            script_name = "_runner.js"
            seal_lang = "javascript"
            # As an argument as well as NODE_OPTIONS: the packaged app's own binary ignores NODE_OPTIONS.
            argv_head = [_node_binary() or "node", "--max-old-space-size=256"]
        if seal_lang == "python" and "pbkdf2_hmac" in user_code and learner_sandbox.portable():
            timeout = _WASM_PBKDF2_TIMEOUT_SECONDS
        launcher, payload_files = _seal_harness(seal_lang, harness)
        script = os.path.join(workdir, script_name)
        with open(script, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(launcher)
        for pname, psrc in payload_files.items():
            with open(os.path.join(workdir, pname), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(psrc)
        argv = [*argv_head, script]
        harness = launcher  # what the container backend stages as the script

        # Pick the execution backend. Container isolation (network-less,
        # read-only, non-root) is preferred when enabled+reachable; otherwise we
        # fall back to the in-process subprocess. The verdict is identical either
        # way — only the isolation differs.
        #
        # Node/V8 reserves a huge virtual address space at startup, so RLIMIT_AS
        # (sized for CPython) would make it abort on Linux. Skip the AS limit for
        # node in the in-process path; --max-old-space-size + RLIMIT_CPU + the
        # timeout still bound it.
        try:
            rc, stdout, stderr, timed_out = _execute(
                lang, harness, script_name, argv, workdir, timeout,
                limit_address_space=(lang != "javascript"),
                extra_files=payload_files,
            )
        except InProcessExecutionForbidden as exc:
            # SECURITY_AUDIT S-01: production has no usable container sandbox and
            # in-process grading is forbidden. Fail closed: never auto-pass,
            # never run on the host — route to manual review.
            logger.error(
                "code_exec: grading deferred to review (fail-closed): %s — "
                "Ops: ensure SANDBOX_DOCKER can reach DOCKER_SOCKET and images "
                "python:3.12-alpine / node:20-alpine",
                exc,
            )
            return GradeResult(
                ran=False, all_passed=False, needs_review=True,
                error_code="sandbox_unavailable",
                error=learner_sandbox.refusal() or (
                    "Code grading sandbox is offline. Your submission was not "
                    "auto-graded and needs review. Retry in a few minutes."),
                # Ops detail stays in logs (DOCKER_SOCKET / alpine images) — never
                # leak infrastructure diagnostics into the learner UI.
            )

        if timed_out:
            return GradeResult(
                ran=True, all_passed=False,
                error=f"Execution timed out after {timeout}s (possible infinite loop).",
                stdout=stdout,
            )

        verdict = _parse_verdict(stdout, result_prefix)
        if verdict is not None and not verdict.get("compile_error"):
            got = [r.get("name") for r in verdict.get("results", []) if isinstance(r, dict)]
            want = [t.get("name", f"test_{i}") for i, t in enumerate(tests)]
            if got != want:
                logger.error("code_exec: verdict does not name the expected tests; refusing it")
                verdict = None
        if verdict is None:
            # The harness never printed a verdict — treat as a hard failure.
            err = (stderr or "").strip() or "Code did not produce a result."
            return GradeResult(ran=False, all_passed=False, error=err, stdout=stdout)

        if verdict.get("compile_error"):
            outcomes = [
                TestOutcome(t.get("name", f"test_{i}"), False,
                            "solution failed to load", bool(t.get("hidden")))
                for i, t in enumerate(tests)
            ]
            return GradeResult(
                ran=False, all_passed=False,
                error=str(verdict["compile_error"])[:2000],
                stdout=stdout, outcomes=outcomes,
            )

        outcomes = [
            TestOutcome(
                name=r.get("name", "test"),
                passed=bool(r.get("passed")),
                message=str(r.get("message", "")),
                hidden=bool(r.get("hidden")),
            )
            for r in verdict.get("results", [])
        ]
        # Strip the machine verdict line from the user-visible stdout.
        clean_stdout = stdout.split("\n" + result_prefix, 1)[0]
        all_passed = bool(outcomes) and all(o.passed for o in outcomes)
        return GradeResult(
            ran=True, all_passed=all_passed,
            stdout=clean_stdout, outcomes=outcomes,
        )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

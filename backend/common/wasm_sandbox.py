"""The portable sandbox: learner programs run as WebAssembly under wasmtime, where the OS offers no confinement.

Used on Windows, and on Linux or macOS when the system sandbox cannot be used. Python is CPython compiled to WASI and
JavaScript is QuickJS compiled to WASI; the files are downloaded at build time with pinned checksums
(packaging/fetch_wasm.py). ``command`` turns the argv that would have started a native interpreter into one that starts
common/wasm_runner.py; an argv it does not understand is refused.
"""
from __future__ import annotations

import functools
import json
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

PYTHON, JAVASCRIPT, SHELL = "python", "javascript", "shell"
_FILES = {PYTHON: ("python.wasm", "pylib"), JAVASCRIPT: ("qjs.wasm",), SHELL: ("shell.wasm",)}
# The shell's figure holds a whole emulated computer (128 MB of its own memory) and its disk image.
_MEMORY = {PYTHON: 512 * 1024 * 1024, JAVASCRIPT: 256 * 1024 * 1024, SHELL: 1024 * 1024 * 1024}
_HERE = Path(__file__).resolve().parent
_compile_lock = threading.Lock()


class Unsupported(RuntimeError):
    """This program cannot be run by the portable sandbox, so it is not run."""


def assets_dir() -> Path:
    given = os.environ.get("FIXITLAB_WASM_DIR")
    if given:
        return Path(given)
    bundle = getattr(sys, "_MEIPASS", "")
    return Path(bundle) / "wasm" if bundle else _HERE.parent.parent / "build" / "wasm"


def warm() -> None:
    """Compile every installed module ahead of the first lab (the shell machine takes a while)."""
    for kind in _FILES:
        if available(kind):
            try:
                _compiled(kind)
            except Exception as exc:  # noqa: BLE001 - the first run will report it
                logger.warning("could not prepare the %s sandbox: %s", kind, exc)


def installed(kind: str) -> bool:
    return all((assets_dir() / name).exists() for name in _FILES[kind])


@functools.lru_cache(maxsize=1)
def _engine_works() -> bool:
    try:
        from common import wasm_runner
        wasm_runner.engine()
        return True
    except Exception as exc:  # noqa: BLE001 - a missing or broken wasmtime means no portable sandbox
        logger.warning("WebAssembly sandbox cannot be used: %s", exc)
        return False


def available(kind: str = "") -> bool:
    kinds = [kind] if kind else list(_FILES)
    return any(installed(k) for k in kinds) and _engine_works()


def _compiled(kind: str) -> str:
    """The module compiled for this computer, kept in the app's data folder; "" to compile in the child each time.

    Compiling here keeps it outside the program's time limit.
    """
    data = os.environ.get("FIXITLAB_DATA_DIR", "")
    if not os.path.isabs(data):
        return ""
    import wasmtime
    from importlib import metadata

    source = assets_dir() / _FILES[kind][0]
    stat = source.stat()
    try:
        version = metadata.version("wasmtime")
    except metadata.PackageNotFoundError:
        version = str(Path(wasmtime.__file__).stat().st_mtime_ns)
    target = Path(data) / "wasm-cache" / f"{kind}-{version}-{stat.st_size}-{stat.st_mtime_ns}.cwasm"
    with _compile_lock:
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            job = json.dumps({"compile": str(source), "target": str(target)})
            subprocess.run([sys.executable, "-I", "-B", str(_HERE / "wasm_runner.py"), job], check=True,
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
            # Copies for an earlier app or wasmtime version are never loaded again, and the shell's is large.
            for old in target.parent.glob(f"{kind}-*.cwasm"):
                if old != target:
                    try:
                        old.unlink()
                    except OSError:
                        pass  # still open in a running program on Windows
    return str(target)


def _inside(path: str, work: str) -> str:
    """A script path as the guest sees it; refused when it is not in the working folder."""
    full = os.path.realpath(os.path.join(work, path))
    if not full.startswith(work + os.sep):
        raise Unsupported("only files in the working folder can be run")
    return os.path.relpath(full, work).replace(os.sep, "/")


def _kind(program: str) -> str:
    name = os.path.basename(program).lower().removesuffix(".exe")
    if program == sys.executable or name.startswith("python"):
        return PYTHON
    if name in ("bash", "sh"):
        return SHELL
    if name in ("node", "nodejs") or (program and program == os.environ.get("FIXITLAB_NODE")):
        return JAVASCRIPT
    raise Unsupported(f"{name} cannot be run on this computer")


def module_command(module: str, cwd: str, seconds: int) -> list[str]:
    """argv that runs an already compiled WASI program (a learner's Go binary) under the same limits."""
    if not _engine_works():
        raise Unsupported("the WebAssembly sandbox cannot be used on this computer")
    spec = {
        "module": module, "compiled": "", "argv": ["main"], "work": os.path.realpath(cwd), "readonly": [],
        "memory": _MEMORY[PYTHON], "seconds": seconds, "mode": "module", "script": "",
        "env": {"HOME": "/tmp", "LANG": "C.UTF-8", "TMPDIR": "/tmp"},
    }
    return [sys.executable, "-I", "-B", str(_HERE / "wasm_runner.py"), json.dumps(spec)]


def command(argv: list[str], cwd: str, seconds: int) -> list[str]:
    """argv that runs the same program inside WebAssembly."""
    kind = _kind(argv[0])
    if not available(kind):
        raise Unsupported(f"the {kind} sandbox files are missing from this installation")
    work = os.path.realpath(cwd)
    assets = assets_dir()
    rest = list(argv[1:])
    stdin_to = ""
    mode = "python-or-javascript"
    if kind == SHELL:
        # A real Linux in an emulator: it sees the working folder read-only and works on a copy in its own memory.
        if not rest:
            raise Unsupported("an interactive shell is not available")
        script = "" if rest[0] == "-c" else _inside(rest[0], work)
        guest = ["shell.wasm", "--no-stdin", "bash", "/boot/shell.sh", *([script] if script else [])]
        stdin_to, mode = rest[1] if rest[0] == "-c" else "", "shell"
        readonly = []
    elif kind == PYTHON:
        while rest and rest[0] in ("-I", "-B", "-u"):
            rest.pop(0)
        if not rest:
            raise Unsupported("an interactive interpreter is not available")
        if rest[0] != "-c":
            rest[0] = "/work/" + _inside(rest[0], work)
        guest = ["python", "-I", "-B", "-X", "utf8", "/boot/boot.py", *rest]
        readonly = [(str(assets / "pylib"), "/usr/local/lib")]
    else:
        while rest and rest[0].startswith("--"):
            rest.pop(0)
        if not rest:
            raise Unsupported("an interactive interpreter is not available")
        if rest[0] == "-e":
            tail = ["-e", rest[1]]
        else:
            script = _inside(rest[0], work)
            sealed = os.path.exists(os.path.join(work, "_payload.dat"))
            tail = ["sealed" if sealed else "file", script]
        guest = ["qjs", "--std", "/boot/boot.js", *tail]
        readonly = []
    spec = {
        "module": str(assets / _FILES[kind][0]), "compiled": _compiled(kind), "argv": guest, "work": work,
        "readonly": [*readonly, (str(_HERE / "wasm_guest"), "/boot")], "memory": _MEMORY[kind], "seconds": seconds,
        "mode": mode, "script": stdin_to,
        # The emulated computer has its own environment; it takes about 1 KB of extra settings at most.
        "env": {} if kind == SHELL else {"HOME": "/tmp", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TMPDIR": "/tmp"},
    }
    return [sys.executable, "-I", "-B", str(_HERE / "wasm_runner.py"), json.dumps(spec)]

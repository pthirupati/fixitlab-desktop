"""Go and TypeScript, run with the optional components the learner downloaded (desktop/components.py).

Neither is found on PATH and neither touches the learner's own Go or Node settings. Compiling and type checking are
done by the downloaded tools, which never run the program; the program itself then runs in the same sandbox as other
learner code.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from common import learner_sandbox, wasm_sandbox

_COMPILE_SECONDS = 240  # the first Go build compiles the standard library
_RUN_SECONDS = 10
_GO_CACHE_LIMIT = 500 * 1024 * 1024
_go_lock = threading.Lock()  # one compile at a time keeps memory and CPU low


class Missing(RuntimeError):
    """The component has not been downloaded."""


def _folder(component: str) -> Path:
    try:
        from desktop import components
    except ImportError:
        raise Missing("This runtime is part of the desktop app.") from None
    path = components.folder(component)
    if path is None:
        name = components.COMPONENTS[component].name
        raise Missing(f"The {name} is an optional download. Get it under Settings, Optional components.")
    return path


def typescript_installed() -> bool:
    try:
        _folder("typescript")
    except Missing:
        return False
    return True


def check_typescript(source: str) -> tuple[str, str]:
    """(compiler errors, emitted JavaScript). Raises Missing without the component."""
    from apps.labs import code_exec

    package = _folder("typescript") / "package"
    node = code_exec._node_binary()  # noqa: SLF001
    if not node:
        raise Missing("TypeScript needs a JavaScript engine, and none is available here.")
    work = tempfile.mkdtemp(prefix="fixitlab_ts_")
    try:
        source_file, result = os.path.join(work, "main.ts"), os.path.join(work, "result.json")
        Path(source_file).write_text(source, encoding="utf-8")
        script = str(Path(__file__).resolve().parents[2] / "common" / "ts_check.js")
        try:
            done = subprocess.run(
                [node, "--max-old-space-size=512", script, str(package), source_file, result],
                cwd=work, env=code_exec._scrubbed_env(), capture_output=True, timeout=90)  # noqa: S603, SLF001
            found = json.loads(Path(result).read_text(encoding="utf-8"))
        except (subprocess.TimeoutExpired, OSError, ValueError) as exc:
            raise RuntimeError("The TypeScript compiler did not finish.") from exc
        if done.returncode != 0:
            raise RuntimeError("The TypeScript compiler failed.")
        return "\n".join(found["diagnostics"]), found["js"]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _go_env(component: Path, wasm: bool) -> dict:
    """Only this app's Go: its own root, cache and "home", no network, no user configuration."""
    from apps.labs import code_exec

    cache = component.parent / "cache"
    home = cache / "home"
    home.mkdir(parents=True, exist_ok=True)
    env = code_exec._scrubbed_env()  # noqa: SLF001
    env.pop("NODE_OPTIONS", None)
    env.update({
        "GOROOT": str(component / "go"), "GOPATH": str(cache / "gopath"), "GOCACHE": str(cache / "gocache"),
        "GOENV": "off", "GOTOOLCHAIN": "local", "GOPROXY": "off", "GOFLAGS": "", "GOWORK": "off",
        "GO111MODULE": "off", "CGO_ENABLED": "0", "HOME": str(home), "USERPROFILE": str(home),
        "APPDATA": str(home), "LOCALAPPDATA": str(home), "XDG_CONFIG_HOME": str(home),
    })
    if wasm:
        env.update({"GOOS": "wasip1", "GOARCH": "wasm"})
    return env


def _trim_cache(cache: Path) -> None:
    try:
        if sum(p.stat().st_size for p in cache.rglob("*") if p.is_file()) > _GO_CACHE_LIMIT:
            shutil.rmtree(cache, ignore_errors=True)
    except OSError:
        pass


def run_go(source: str, stdin: str = "") -> tuple[int | None, str, str, bool]:
    """Compile and run one Go program. Returns (exit code, stdout, stderr, timed out)."""
    from apps.labs import code_exec

    component = _folder("go")
    wasm = learner_sandbox.portable()
    go = component / "go" / "bin" / ("go.exe" if sys.platform == "win32" else "go")
    work = tempfile.mkdtemp(prefix="fixitlab_go_")
    try:
        Path(work, "main.go").write_text(source, encoding="utf-8")
        program = os.path.join(work, "main.wasm" if wasm else "main.exe" if sys.platform == "win32" else "main")
        with _go_lock:
            _trim_cache(component.parent / "cache" / "gocache")
            rc, out, err, late = _bounded([str(go), "build", "-o", program, "main.go"], work,
                                          _go_env(component, wasm), _COMPILE_SECONDS)
        if late:
            return None, "", "Compiling took too long and was stopped.", True
        if rc != 0:
            return rc, "", (out + err).replace(work + os.sep, ""), False
        if wasm:
            if not wasm_sandbox.available():
                return None, "", learner_sandbox.refusal() or "No sandbox is available to run this.", False
            argv = wasm_sandbox.module_command(program, work, _RUN_SECONDS)
            return _bounded(argv, work, code_exec._scrubbed_env(), _RUN_SECONDS + 60, stdin)  # noqa: SLF001
        why = learner_sandbox.refusal()
        if why:
            return None, "", why, False
        return code_exec._run_program(  # noqa: SLF001
            [program], work, _RUN_SECONDS, stdin_data=stdin, limit_address_space=False, limit_processes=False)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _bounded(argv: list[str], cwd: str, env: dict, timeout: int, stdin: str = "") -> tuple[int | None, str, str, bool]:
    from apps.labs import code_exec

    try:
        proc = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,  # noqa: S603
                                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                start_new_session=(os.name == "posix"))
    except OSError as exc:
        return None, "", f"failed to start: {exc}", False
    out, err, late = code_exec._communicate_bounded(proc, stdin, timeout)  # noqa: SLF001
    return proc.returncode, out, err, late

"""Child process that runs one learner program inside WebAssembly (see common/wasm_sandbox.py).

Started as ``python -I -B wasm_runner.py <json spec>``. The guest gets: the interpreter's own library read-only, the one
throwaway working folder, a private temporary folder, its arguments and three streams. It has no sockets, cannot start
processes, and its linear memory is capped. Anything this program cannot set up is an error: nothing runs unconfined.
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time

IMPORT_ATTEMPTS = 4


def _import_wasmtime():
    """Import wasmtime, trying again when it fails.

    On Windows the import has failed now and then, with several programs starting at once; nothing of the learner's has
    run at that point. What a failed try left half imported is removed first, so the next one starts clean.
    """
    for attempt in range(1, IMPORT_ATTEMPTS + 1):
        try:
            return importlib.import_module("wasmtime")
        except Exception:  # noqa: BLE001 - not only ImportError: loading the library can raise OSError
            for name in [n for n in sys.modules if n == "wasmtime" or n.startswith("wasmtime.")]:
                sys.modules.pop(name, None)
            if attempt == IMPORT_ATTEMPTS:
                raise
            time.sleep(0.1 * 2 ** (attempt - 1))


try:
    wasmtime = _import_wasmtime()
except Exception as exc:  # noqa: BLE001
    if __name__ != "__main__":
        raise  # the app itself only asks whether the sandbox can be used
    # One short line: a long traceback is cut before the part that names the cause.
    sys.stderr.write(f"FixItLab could not start the sandbox: {type(exc).__name__}: {' '.join(str(exc).split())[:300]}\n")
    sys.exit(70)

# wasmtime refuses (and wasmtime-py then crashes on) a value above its 2 MiB fibre stack.
STACK_BYTES = 1536 * 1024
DISK_BYTES = 64 * 1024 * 1024
DISK_ENTRIES = 5000
EXIT_LIMIT = 152


def engine() -> "wasmtime.Engine":
    """The one configuration: compiled modules are only loadable by an engine set up the same way."""
    config = wasmtime.Config()
    config.epoch_interruption = True
    config.max_wasm_stack = STACK_BYTES
    config.wasm_threads = False
    return wasmtime.Engine(config)


def _stop(message: str, code: int = EXIT_LIMIT) -> None:
    os.write(2, f"\n{message}\n".encode())
    os._exit(code)


def _watch(folders: list[str], seconds: float, done: threading.Event, eng) -> None:
    """Wall-clock and disk limits: WASI has no quota of its own."""
    ticks = int(seconds * 10)
    while not done.wait(0.1):
        ticks -= 1
        if ticks <= 0:
            eng.increment_epoch()
            if not done.wait(2):
                _stop("FixItLab stopped the program: it ran past its time limit.")
        size = entries = 0
        for folder in folders:
            for root, dirs, files in os.walk(folder):
                entries += len(dirs) + len(files)
                for name in files:
                    try:
                        size += os.lstat(os.path.join(root, name)).st_size
                    except OSError:
                        pass
                if entries > DISK_ENTRIES:
                    break
        if size > DISK_BYTES or entries > DISK_ENTRIES:
            _stop("FixItLab stopped the program: it wrote too much to disk.")


def _relay_shell_output(path: str) -> int:
    """Pass on what the emulated computer printed; its last line is the exit status shell.sh reported."""
    with open(path, "rb") as fh:
        output = fh.read().replace(b"\r\n", b"\n")  # the console is a terminal and adds the carriage returns
    body, found, status = output.rpartition(b"\n@@FIXITLAB_EXIT ")
    sys.stdout.buffer.write(body if found else output)
    sys.stdout.flush()
    return int(status) if found and status.isdigit() else 70


def _run(spec: dict, tmp: str, out: str, result: list) -> None:
    eng = engine()
    store = wasmtime.Store(eng)
    store.set_limits(memory_size=spec["memory"], instances=1, memories=1)
    wasi = wasmtime.WasiConfig()
    wasi.argv = spec["argv"]
    wasi.env = [(k, v) for k, v in spec["env"].items()]
    if spec["mode"] != "shell":
        wasi.inherit_stdin()
    if spec["mode"] == "shell":
        wasi.stdout_file = out
    else:
        wasi.inherit_stdout()
    wasi.inherit_stderr()
    for host, guest in spec["readonly"]:
        wasi.preopen_dir(host, guest, False)
    if spec["mode"] == "shell":
        # The emulator's console cannot take a pipe, so input goes in as a file of the private folder.
        given = sys.stdin.buffer.read() if sys.stdin else b""
        for name, data in (("stdin", given), ("script", spec["script"].encode())):
            if data:
                with open(os.path.join(tmp, name), "wb") as fh:
                    fh.write(data)
        wasi.preopen_dir(tmp, "/in", False)
        wasi.preopen_dir(spec["work"], "/work", False)
    else:
        wasi.preopen_dir(spec["work"], "/work", True)
        wasi.preopen_dir(tmp, "/tmp", True)
    store.set_wasi(wasi)
    store.set_epoch_deadline(1)
    linker = wasmtime.Linker(eng)
    linker.define_wasi()
    # Trusted input: written by wasm_sandbox into the app's own data folder, which no guest can reach.
    module = (wasmtime.Module.deserialize_file(eng, spec["compiled"]) if spec.get("compiled")
              else wasmtime.Module.from_file(eng, spec["module"]))
    done = threading.Event()
    folders = [spec["work"], tmp, os.path.dirname(out)]
    threading.Thread(target=_watch, args=(folders, spec["seconds"], done, eng), daemon=True).start()
    try:
        instance = linker.instantiate(store, module)
        instance.exports(store)["_start"](store)
        result.append(0)
    except wasmtime.ExitTrap as exit_:
        result.append(exit_.code)
    except (wasmtime.Trap, wasmtime.WasmtimeError) as trap:
        reason = str(trap).strip().splitlines()
        os.write(2, f"\nThe program was stopped: {reason[-1] if reason else 'it crashed'}\n".encode())
        result.append(134)
    finally:
        done.set()


def _sweep() -> None:
    """Private folders of earlier runs that were killed at their time limit."""
    old = time.time() - 3600
    for entry in os.scandir(tempfile.gettempdir()):
        if entry.name.startswith(("fixitlab_wasmtmp_", "fixitlab_wasmout_")):
            try:
                if entry.stat().st_mtime < old:
                    shutil.rmtree(entry.path, ignore_errors=True)
            except OSError:
                pass


def _compile(source: str, target: str) -> int:
    """Compile a module for this computer. Done here, in a process of its own, because the compiler keeps several
    hundred megabytes that the app would otherwise hold for as long as it stays open."""
    compiled = wasmtime.Module.from_file(engine(), source).serialize()
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(target))
    with os.fdopen(handle, "wb") as fh:
        fh.write(compiled)
    os.replace(temporary, target)
    return 0


def main(argv: list[str]) -> int:
    spec = json.loads(argv[1])
    if "compile" in spec:
        return _compile(spec["compile"], spec["target"])
    _sweep()
    tmp = tempfile.mkdtemp(prefix="fixitlab_wasmtmp_")
    outdir = tempfile.mkdtemp(prefix="fixitlab_wasmout_")  # never shown to the guest
    out = os.path.join(outdir, "stdout")
    result: list = []
    try:
        threading.stack_size(16 * 1024 * 1024)  # the guest runs on this thread's own stack
        thread = threading.Thread(target=_run, args=(spec, tmp, out, result))
        thread.start()
        thread.join()
        if spec["mode"] == "shell" and result == [0]:
            result[0] = _relay_shell_output(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(outdir, ignore_errors=True)
    return result[0] if result else 70


if __name__ == "__main__":
    sys.exit(main(sys.argv))

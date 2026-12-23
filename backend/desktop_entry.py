"""PyInstaller entry point: `fixitlab-backend`."""
import multiprocessing
import os
import sys

# Daphne's WebSocket layer (autobahn) can JIT-compile a C UTF-8 validator with cffi; end users have no
# compiler. The pure-Python validator is used everywhere that accelerator is unavailable.
os.environ.setdefault("AUTOBAHN_USE_NVX", "0")



def run_as_interpreter(argv) -> bool:
    """Act as `python -I -B <script | -c code>`.

    Graders start learner code with `sys.executable`, which in the packaged app
    is this program, so it has to behave like a Python interpreter when asked to.
    """
    if argv[1:3] != ["-I", "-B"] or len(argv) < 4:
        return False
    import runpy

    # -I ignores PYTHONIOENCODING, and Windows would otherwise use a legacy code page.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    if argv[3] == "-c":
        sys.argv = ["-c", *argv[5:]]
        exec(compile(argv[4], "<string>", "exec"), {"__name__": "__main__"})
    else:
        sys.argv = argv[3:]
        runpy.run_path(argv[3], run_name="__main__")
    return True


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if run_as_interpreter(sys.argv):
        sys.exit(0)
    from desktop.run_server import main

    sys.exit(main())

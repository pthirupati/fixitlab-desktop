"""Runs inside the WebAssembly Python: behave like ``python -I -B <script | -c code> args``."""
import os
import runpy
import sys
import traceback

os.chdir("/work")

# WASI has no sockets, so asyncio's event loop cannot make its self-pipe. Only other threads use it, and there are none.
from asyncio import selector_events  # noqa: E402

selector_events.BaseSelectorEventLoop._make_self_pipe = lambda self: None
selector_events.BaseSelectorEventLoop._close_self_pipe = lambda self: None
selector_events.BaseSelectorEventLoop._write_to_self = lambda self: None

args = sys.argv[1:]
try:
    if args[0] == "-c":
        sys.argv = ["-c", *args[2:]]
        exec(compile(args[1], "<string>", "exec"), {"__name__": "__main__"})
    else:
        sys.argv = args
        runpy.run_path(args[0], run_name="__main__")
except SystemExit:
    raise
except BaseException:
    kind, value, trace = sys.exc_info()
    while trace and trace.tb_frame.f_code.co_filename.startswith(("/boot/", "<frozen runpy>")):
        trace = trace.tb_next  # this file's own frames are not the learner's
    traceback.print_exception(kind, value, trace)
    sys.exit(1)

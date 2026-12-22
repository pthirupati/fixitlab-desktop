"""PyInstaller entry point: `fixitlab-backend`."""
import multiprocessing
import os
import sys

# Daphne's WebSocket layer (autobahn) can JIT-compile a C UTF-8 validator with cffi; end users have no
# compiler. The pure-Python validator is used everywhere that accelerator is unavailable.
os.environ.setdefault("AUTOBAHN_USE_NVX", "0")

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from desktop.run_server import main

    sys.exit(main())

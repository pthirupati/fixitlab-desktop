"""Single entry point that starts FixItLab locally.

    python -m desktop.run_server            # dev
    fixitlab-backend (PyInstaller build)    # shipped inside the app

Steps: settings -> database (shipped catalog on first run) -> migrate -> local user
-> scheduler -> optional Ollama wiring -> ASGI server on loopback.
The Electron shell spawns this and waits for /api/desktop/status/.
"""
from __future__ import annotations

import atexit
import logging
import os
import socket
import sys
import threading

logger = logging.getLogger(__name__)
DEFAULT_PORT = 8765


def pick_port(preferred: int = DEFAULT_PORT) -> int:
    """The preferred port if free, otherwise any free loopback port."""
    for candidate in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            # A just-closed app leaves the port in TIME_WAIT; reusing it keeps the
            # same web origin, so saved drafts and preferences are still there.
            if os.name != "nt":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", candidate))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("No free local port available")


def main(argv: list[str] | None = None) -> int:
    if getattr(sys, "frozen", False):
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_desktop"  # not another project's
    else:
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_desktop")
    os.environ.setdefault("AUTOBAHN_USE_NVX", "0")  # no C compiler on end-user machines
    # Resolve the port BEFORE settings load: CORS/CSRF origins are derived from it.
    port = pick_port(int(os.environ.get("FIXITLAB_PORT", DEFAULT_PORT)))
    os.environ["FIXITLAB_PORT"] = str(port)

    import django

    django.setup()
    from django.conf import settings
    from django.core.management import call_command

    from desktop import jobs, lifecycle, ollama, seed

    # 1. First run: unpack the pre-seeded catalog instead of running seeders for minutes.
    seed.install_bundled_catalog()
    lifecycle.backup_before_upgrade()
    # 2. Schema (no-op on a fresh catalog; applies deltas after an app update).
    call_command("migrate", interactive=False, verbosity=0)

    from desktop.local_user import ensure_local_user

    ensure_local_user()

    # 3. Interviews use the local model if the wizard chose one (falls back to rules otherwise).
    ollama.apply_interview_llm()
    atexit.register(ollama.stop_server_we_started)
    lifecycle.watch_parent()

    from desktop.scheduler import DesktopScheduler

    DesktopScheduler().start()

    # 4. A shipped catalog newer than the user's DB (after an app update): refresh in the background.
    if seed.catalog_needs_refresh():
        jobs.start("catalog-refresh", seed.refresh_catalog)

    # 5. Without a system sandbox, learner code runs as WebAssembly: compile it now, not during the first lab.
    from common import learner_sandbox, wasm_sandbox

    if learner_sandbox.portable():
        threading.Thread(target=wasm_sandbox.warm, daemon=True).start()

    # The shell reads this line to learn the port.
    print(f"FIXITLAB_READY port={port}", flush=True)
    logger.info("FixItLab listening on 127.0.0.1:%s (data: %s)", port, settings.DATA_DIR)

    from daphne.cli import CommandLineInterface

    # Loopback only: the server is never reachable from the network.
    CommandLineInterface().run(["-b", "127.0.0.1", "-p", str(port), "config.asgi:application"])
    return 0


if __name__ == "__main__":
    sys.exit(main())

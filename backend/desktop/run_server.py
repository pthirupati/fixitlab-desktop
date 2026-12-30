"""Single entry point that starts FixItLab locally.

    python -m desktop.run_server            # dev
    fixitlab-backend (PyInstaller build)    # shipped inside the app

Steps: settings -> database (shipped catalog on first run) -> migrate -> local user
-> scheduler -> optional Ollama wiring -> ASGI server on loopback.
The Electron shell spawns this and waits for /api/desktop/status/.
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import socket
import sys
import threading

logger = logging.getLogger(__name__)
DEFAULT_PORT = 8765
RECOVERY_EXIT = 3


def hold_port(preferred: int = DEFAULT_PORT) -> socket.socket:
    """A socket already listening on the preferred loopback port if free, otherwise on any free one.

    It is kept open and handed to the web server, never closed and bound again: the app sends its launch
    token to this port, so no other program may be able to take it in between."""
    for candidate in (preferred, 0):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        # A just-closed app leaves the port in TIME_WAIT; reusing it keeps the
        # same web origin, so saved drafts and preferences are still there.
        if os.name == "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", candidate))
            s.listen(128)
        except OSError:
            s.close()
            continue
        s.setblocking(False)
        return s
    raise RuntimeError("No free local port available")


def serve(listener: socket.socket) -> None:
    """Run the ASGI server on the socket already held (Daphne would otherwise bind its own)."""
    from daphne import server as daphne_server
    from daphne.cli import CommandLineInterface
    from twisted.internet import defer, reactor  # after daphne, which installs the asyncio reactor

    class Held:
        def listen(self, factory):
            return defer.execute(reactor.adoptStreamPort, listener.fileno(), socket.AF_INET, factory)

    daphne_server.serverFromString = lambda _reactor, _description: Held()
    port = listener.getsockname()[1]
    CommandLineInterface().run(["-b", "127.0.0.1", "-p", str(port), "config.asgi:application"])


def exit_soon(delay: float = 0.3) -> None:
    """Stop the web server in a moment, which ends the program in the ordinary way."""
    from twisted.internet import reactor

    def stop():
        if reactor.running:
            reactor.stop()

    timer = threading.Timer(delay, reactor.callFromThread, [stop])
    timer.daemon = True
    timer.start()


def limit_native_memory_and_threads() -> None:
    """Keep the maths libraries and the C allocator sized for one learner. Must run before they are first used."""
    # numpy would start a thread, with its own buffer, on every core; idle OpenMP threads would spin.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("OMP_WAIT_POLICY", "PASSIVE")
    if sys.platform == "linux":
        try:
            import ctypes

            # glibc gives busy threads their own heap (up to 8 per core) and rarely hands the memory back.
            ctypes.CDLL(None).mallopt(-8, 2)  # M_ARENA_MAX
        except (OSError, AttributeError):
            pass  # another C library


def migrate_if_needed() -> bool:
    """Run migrations only when some are pending: `migrate` with nothing to do still builds every model twice over
    and re-checks every permission, on each start."""
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    if not executor.migration_plan(executor.loader.graph.leaf_nodes()):
        return False
    call_command("migrate", interactive=False, verbosity=0)
    return True


def prepare_database() -> bool:
    """Get the database ready. On failure, tell the app what it can offer instead of just dying."""
    from desktop import lifecycle, recovery, seed

    choice = os.environ.pop("FIXITLAB_RECOVER", "")
    try:
        recovery.apply_pending()
        recovery.apply_choice(choice)
        recovery.check_database(choice)
        # 1. First run: unpack the pre-seeded catalog instead of running seeders for minutes.
        fresh = seed.install_bundled_catalog()
        lifecycle.refuse_newer_database()  # before anything writes to it
        lifecycle.backup_before_upgrade(fresh=fresh)
        # 2. Schema (no-op on a fresh catalog; applies deltas after an app update).
        migrate_if_needed()

        from desktop.local_user import ensure_local_user

        ensure_local_user()
    except (Exception, SystemExit) as exc:
        logger.exception("Could not open the database")
        print("FIXITLAB_RECOVERY " + json.dumps(recovery.describe_failure(exc)), flush=True)
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    limit_native_memory_and_threads()
    if getattr(sys, "frozen", False):
        os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings_desktop"  # not another project's
    else:
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_desktop")
    os.environ.setdefault("AUTOBAHN_USE_NVX", "0")  # no C compiler on end-user machines
    # Resolve the port BEFORE settings load: CORS/CSRF origins are derived from it.
    listener = hold_port(int(os.environ.get("FIXITLAB_PORT", DEFAULT_PORT)))
    port = listener.getsockname()[1]
    os.environ["FIXITLAB_PORT"] = str(port)

    # "Erase my data" is carried out here, before anything has a file open.
    from config.settings_desktop import DATA_DIR
    from desktop import erase

    erase.apply_pending(DATA_DIR)

    import django

    django.setup()
    from django.conf import settings

    from desktop import jobs, lifecycle, ollama, seed

    if not prepare_database():
        return RECOVERY_EXIT

    # 3. Interviews use the local model if the wizard chose one (falls back to rules otherwise).
    ollama.apply_interview_llm()
    atexit.register(ollama.stop_server_we_started)
    # An installed model is of no use while its server is stopped. A setup that was asked for and not
    # finished carries on from where it stopped; otherwise nothing is downloaded here.
    threading.Thread(target=lambda: (ollama.start_if_wanted(), ollama.resume_setup()),
                     daemon=True, name="ollama-start").start()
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

    serve(listener)  # loopback only: the server is never reachable from the network
    return 0


if __name__ == "__main__":
    sys.exit(main())

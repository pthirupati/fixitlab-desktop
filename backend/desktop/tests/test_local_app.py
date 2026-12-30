"""Behaviour that differs from the hosted server because one person runs it locally."""
import importlib
import socket
from unittest import mock

from django.db import OperationalError
from django.test import SimpleTestCase, override_settings

from common import throttles
from desktop import run_server, scheduler, seed


class LocalAppTests(SimpleTestCase):
    def test_hard_coded_throttles_do_not_limit_the_owner(self):
        try:
            with override_settings(DESKTOP_MODE=True):
                self.assertEqual(importlib.reload(throttles).LabStartThrottle.rate, "100000/minute")
        finally:
            importlib.reload(throttles)

    def test_console_state_survives_a_restart(self):
        desktop = importlib.import_module("config.settings_desktop")
        self.assertEqual(desktop.CACHES["default"]["BACKEND"], "desktop.file_cache.LockedFileCache")
        self.assertEqual(desktop.DATABASES["default"]["OPTIONS"]["transaction_mode"], "IMMEDIATE")

    def test_quick_relaunch_keeps_the_same_port(self):
        with socket.socket() as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(("127.0.0.1", 0))
            server.listen()
            port = server.getsockname()[1]
            client = socket.create_connection(("127.0.0.1", port))
            conn, _ = server.accept()
            conn.close()  # server side closes first, leaving TIME_WAIT
            client.close()
        with run_server.hold_port(port) as held:
            self.assertEqual(held.getsockname()[1], port)

    def test_the_port_is_held_from_the_moment_it_is_chosen(self):
        with run_server.hold_port(0) as held:
            port = held.getsockname()[1]
            with socket.socket() as other, self.assertRaises(OSError):
                other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                other.bind(("127.0.0.1", port))
                other.listen()
            with run_server.hold_port(port) as second:
                self.assertNotEqual(second.getsockname()[1], port)
            socket.create_connection(("127.0.0.1", port), timeout=2).close()  # READY may be printed

    def test_a_busy_database_is_retried(self):
        calls = [OperationalError("database is locked"), None]
        with mock.patch.object(seed, "call_command", side_effect=calls) as run, mock.patch.object(seed.time, "sleep"):
            seed._run_seeder("seed_projects")
        self.assertEqual(run.call_count, 2)

    def test_the_scheduler_never_cleans_up_the_users_docker(self):
        tasks = scheduler.DesktopScheduler().task_names
        self.assertNotIn("celery_app.tasks.prune_docker_artifacts", tasks)
        self.assertNotIn("celery_app.tasks.cleanup_orphaned_containers", tasks)

    def test_cache_add_is_first_writer_wins_across_threads(self):
        import tempfile
        from concurrent.futures import ThreadPoolExecutor

        from desktop.file_cache import LockedFileCache

        with tempfile.TemporaryDirectory() as d, ThreadPoolExecutor(8) as pool:
            cache = LockedFileCache(d, {})
            wins = list(pool.map(lambda i: cache.add("k", i), range(40)))
        self.assertEqual(wins.count(True), 1)


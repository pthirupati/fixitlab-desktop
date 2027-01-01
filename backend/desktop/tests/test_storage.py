"""Settings > Disk space: sizes by kind, and clearing history without losing progress."""
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from apps.labs.models import CommandHistory, LabSession
from apps.question_bank.models import Scenario, Technology
from desktop import storage


class StorageTests(TestCase):
    def test_sizes_are_grouped_and_links_are_not_followed(self):
        with tempfile.TemporaryDirectory() as data, tempfile.TemporaryDirectory() as outside:
            Path(outside, "big").write_bytes(b"x" * 5000)
            for name, size in (("fixitlab.sqlite3", 100), ("fixitlab.sqlite3-wal", 20), ("logs/fixitlab.log", 7), ("stray", 3)):
                path = Path(data, name)
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b"x" * size)
            try:
                Path(data, "media").symlink_to(outside, target_is_directory=True)
            except OSError:
                pass  # Windows without the right to make links
            with override_settings(DATA_DIR=data):
                found = storage.breakdown()
            sizes = {p["id"]: p["bytes"] for p in found["parts"]}
            self.assertEqual(sizes, {"database": 120, "logs": 7, "other": 3})
            self.assertEqual(found["total"], 130)

    def test_clearing_history_keeps_running_labs_and_the_sessions(self):
        user = get_user_model().objects.create_user(username="st", email="st@example.com", password="Str0ng-Pass-1")
        tech = Technology.objects.create(name="Storage T", slug="storage-t")
        lab = Scenario.objects.create(title="L", slug="storage-l", technology=tech, difficulty="easy")
        sessions = {}
        for state in ("COMPLETED", "RUNNING"):
            sessions[state] = LabSession.objects.create(user=user, scenario=lab, status=state, simulation_snapshot={"a": 1})
            CommandHistory.objects.create(session=sessions[state], command="ls", output="out")
        counts = {h["id"]: h["count"] for h in storage.history()}
        self.assertEqual((counts["commands"], counts["lab-state"]), (1, 1))
        with override_settings(DATA_DIR=tempfile.gettempdir() + "/fixitlab-none"):
            storage.clear(["commands", "lab-state", "unknown"])
        self.assertEqual(list(CommandHistory.objects.values_list("session__status", flat=True)), ["RUNNING"])
        self.assertEqual(LabSession.objects.count(), 2)
        self.assertEqual(LabSession.objects.get(status="COMPLETED").simulation_snapshot, {})
        self.assertEqual(LabSession.objects.get(status="RUNNING").simulation_snapshot, {"a": 1})
        with self.assertRaises(ValueError):
            storage.clear(["unknown"])

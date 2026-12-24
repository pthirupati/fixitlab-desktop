"""The terminal and the grader must act on one engine: a Check before the fix must not fork the lab."""
import os
import time
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.labs.provisioner.simulation import sim_persistence
from apps.labs.provisioner.simulation.shell import get_sim_session, register_sim_session
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.question_bank.models import Scenario, Technology
from desktop.local_user import ensure_local_user


@override_settings(ROOT_URLCONF="config.urls_desktop", DESKTOP_MODE=True)
class TerminalAndGraderShareStateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = ensure_local_user()
        tech = Technology.objects.create(name="Linux", slug="linux")
        cls.scenario = Scenario.objects.create(
            title="Fix nginx", slug="broken-nginx", technology=tech, description="d",
            objectives=["o"], is_active=True, lab_mode="simulation", time_limit=900,
            validation_script="#!/bin/bash\nnginx -t\nsystemctl is-active nginx\n",
        )

    def test_fix_typed_after_a_failed_check_is_graded(self):
        client = APIClient()
        client.force_authenticate(self.user)
        started = client.post(f"/api/labs/{self.scenario.id}/start/", {}, format="json")
        self.assertIn(started.status_code, (200, 201), started.content)
        sid = str(started.json().get("session_id") or started.json()["id"])
        # What the terminal websocket holds for as long as it is connected.
        terminal = get_sim_session(sid)["state"]["engine"]

        before = client.post(f"/api/labs/{sid}/validate/", {}, format="json").json()
        self.assertFalse(before["passed"], before)

        for line in ("sed -i 's/listn/listen/' /etc/nginx/sites-enabled/default", "systemctl enable --now nginx"):
            terminal.shell.run(line)
        self.assertIs(get_sim_session(sid)["state"]["engine"], terminal)
        after = client.post(f"/api/labs/{sid}/validate/", {}, format="json").json()
        self.assertTrue(after["passed"], after)

    def test_a_slow_cache_write_does_not_swap_the_engine(self):
        """A resumed lab registers its engine; the disk cache write takes longer than a millisecond."""
        put = sim_persistence.cache_put_engine_snapshot

        def slow_put(*args, **kwargs):
            time.sleep(0.02)
            put(*args, **kwargs)

        # Also with the multi-worker refresh on, as on a server.
        for authority in ("0", "1"):
            with mock.patch.dict(os.environ, {"SIM_ENGINE_CACHE_AUTHORITY": authority}), \
                    mock.patch.object(sim_persistence, "cache_put_engine_snapshot", slow_put):
                engine = UnifiedSimulationEngine(scenario_slug="broken-nginx", simulation_type="generic")
                sid = f"resume-{authority}"
                register_sim_session(sid, resource_id="sim-x", sim_type="generic", state={"engine": engine})
                self.assertIs(get_sim_session(sid)["state"]["engine"], engine, authority)

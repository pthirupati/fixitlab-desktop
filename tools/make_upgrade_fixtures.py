"""Writes the saved state an OLDER release leaves in a learner's database, for tests/test_upgrade_recovery.py.

Run with the older release checked out, not with this tree (the files in backend/tests/data/upgrade/ are its output):

    git worktree add /tmp/old v1.3.0
    cp tools/make_upgrade_fixtures.py /tmp/old/backend/tests/_upgrade_fixtures.py
    cd /tmp/old/backend && UPGRADE_OUT=/tmp/v1.3.0.json.gz python manage.py test tests._upgrade_fixtures

Each entry is a change a learner made, so the newer code can be asked whether the change is still there.
"""
import gzip
import json
import os
import uuid

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from apps.labs.models import LabSession, SimDocument
from apps.labs.provisioner import get_provisioner
from apps.labs.provisioner.simulation.sim_persistence import persist_session_snapshot
from apps.question_bank.models import Scenario, Technology
from apps.vmware_sim import datacenter_engine, docker_engine, engine, gpu_engine, k8s_engine, k8s_workspace


class MakeFixtures(TestCase):
    def session(self, user, folder, slug, **extra):
        technology, _ = Technology.objects.get_or_create(slug=folder, defaults={"name": folder, "icon": "terminal"})
        scenario, _ = Scenario.objects.get_or_create(
            slug=slug, defaults={"title": slug, "technology": technology, "description": "x", "is_active": True, **extra})
        return LabSession.objects.create(user=user, scenario=scenario, status="RUNNING", provider="simulation",
                                         container_id=f"sim-{uuid.uuid4().hex[:12]}")

    def test_write(self):
        cache.clear()
        user = get_user_model().objects.create_user(username="old", email="old@example.com", password="pass-word-123")
        out = {"documents": [], "not_durable": []}

        def keep(env_id, engine_name, **facts):
            row = SimDocument.objects.filter(env_id=env_id, engine=engine_name).first()
            if row is None:  # this release kept the engine's state in its cache only; an upgrade did not carry it
                out["not_durable"].append(engine_name)
                return
            out["documents"].append({"engine": engine_name, "schema_version": row.schema_version, "data": row.data, **facts})

        assert k8s_workspace.run_line(user, "kubectl create namespace before-upgrade")["ok"]
        assert k8s_workspace.apply_action(user, "save_manifest", {"name": "notes/before.txt", "text": "kept\n"})["ok"]
        keep(k8s_workspace.env_id(user), "k8s_workspace")

        lab = self.session(user, "docker", "dock-bind-mount-shadows-code")
        name = docker_engine.get_state(str(lab.id), lab.scenario.slug)["daemon"]["containers"][0]["shortName"]
        assert docker_engine.apply_action(str(lab.id), "stop_container", {"container": name})["ok"]
        state = next(c for c in docker_engine.get_state(str(lab.id))["daemon"]["containers"] if c["shortName"] == name)
        keep(lab.id, "docker", slug=lab.scenario.slug, folder="docker", container=name, container_state=state["state"])

        lab = self.session(user, "vmware", "datastore-almost-full")
        engine.get_state(str(lab.id), lab.scenario.slug)
        assert engine.apply_action(str(lab.id), "power_off", {"vm_name": "api-prod-01"})["ok"]
        keep(lab.id, "vmware", slug=lab.scenario.slug, folder="vmware")

        lab = self.session(user, "kubernetes", "k8s-ai-serving-gpu-oom")
        k8s_engine.get_state(str(lab.id), lab.scenario.slug)
        assert k8s_engine.run_command(str(lab.id), "kubectl create namespace before-upgrade")["ok"]
        keep(lab.id, "kubernetes", slug=lab.scenario.slug, folder="kubernetes")

        lab = self.session(user, "gpu", "gn-driver-cuda-too-old")
        gpu_engine.get_state(str(lab.id), lab.scenario.slug)
        assert gpu_engine.apply_action(str(lab.id), "write_file", {"path": "/root/notes.txt", "content": "kept\n"})["ok"]
        keep(lab.id, "gpu", slug=lab.scenario.slug, folder="gpu")

        lab = self.session(user, "datacenter", "dc-failed-nic-reseat")
        datacenter_engine.get_state(str(lab.id), lab.scenario.slug)
        assert datacenter_engine.apply_action(str(lab.id), "bmc_power", {"asset_id": "srv-r02-u10", "mode": "off"})["ok"]
        keep(lab.id, "datacenter", slug=lab.scenario.slug, folder="datacenter")

        lab = self.session(user, "linux", "broken-nginx")
        provisioner = get_provisioner("simulation")
        resource_id, _ = provisioner.provision(lab)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        code, text = provisioner.execute_command(resource_id, "echo kept-across-the-upgrade > /root/before-upgrade.txt")
        assert code == 0, text
        persist_session_snapshot(str(lab.id))
        lab.refresh_from_db()
        assert lab.simulation_snapshot
        out["terminal"] = {"slug": "broken-nginx", "folder": "linux", "snapshot": lab.simulation_snapshot}

        with gzip.open(os.environ["UPGRADE_OUT"], "wt", encoding="utf-8") as handle:
            json.dump(out, handle, default=str)

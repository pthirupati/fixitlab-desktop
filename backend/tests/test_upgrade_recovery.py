"""An app upgrade: state saved by an earlier release must open in this one, with the learner's changes in it.

The files in tests/data/upgrade/ were written by those releases themselves (tools/make_upgrade_fixtures.py)."""
import gzip
import json
import uuid

from django.utils import timezone

from apps.labs.models import LabSession, SimDocument
from apps.labs.provisioner import get_provisioner
from apps.question_bank.models import Scenario, Technology
from apps.vmware_sim import k8s_workspace

from .journey_case import ROOT, JourneyCase

# Release -> the engines whose state it kept in its cache only, so nothing of theirs exists to carry over.
# 1.2.0 wrote GPU and data-centre labs to the cache alone, under a key prefixed with the app version.
RELEASES = {"v1.2.0": {"gpu", "datacenter"}, "v1.3.0": set()}
DATA = ROOT / "backend" / "tests" / "data" / "upgrade"


class UpgradeTests(JourneyCase):
    def session(self, saved: dict, **extra) -> LabSession:
        extra.setdefault("container_id", f"sim-{uuid.uuid4().hex[:12]}")
        technology, _ = Technology.objects.get_or_create(slug=saved["folder"],
                                                         defaults={"name": saved["folder"], "icon": "terminal"})
        scenario, _ = Scenario.objects.get_or_create(slug=saved["slug"], defaults={
            "title": saved["slug"], "technology": technology, "description": "x", "is_active": True})
        return LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING", provider="simulation", **extra)

    def restore(self, document: dict, env_id) -> None:
        SimDocument.objects.create(user=self.user, env_id=env_id, engine=document["engine"],
                                   schema_version=document["schema_version"], data=document["data"],
                                   updated_at=timezone.now())

    def test_state_saved_by_earlier_releases_opens_with_the_learners_changes(self):
        for release, cache_only in RELEASES.items():
            with gzip.open(DATA / f"{release}.json.gz", "rt", encoding="utf-8") as handle:
                saved = json.load(handle)
            documents = {d["engine"]: d for d in saved["documents"]}
            self.assertEqual(set(saved["not_durable"]), cache_only)
            with self.subTest(release=release, engine="k8s_workspace"):
                SimDocument.objects.all().delete()
                self.restore(documents["k8s_workspace"], k8s_workspace.env_id(self.user))
                self.assertIn("before-upgrade", self.sh("kubectl get namespaces"))
                self.assertEqual(self.workspace("read_manifest", name="notes/before.txt")["text"], "kept\n")
                self.assertIn("Running", self.sh("kubectl get pods -n kube-system"))
            labs = {}
            for name in [n for n in ("docker", "vmware", "kubernetes", "gpu", "datacenter") if n not in cache_only]:
                sid = str(self.session(documents[name]).id)
                self.restore(documents[name], sid)
                labs[name] = sid
            with self.subTest(release=release, engine="docker"):
                containers = self.get(self.console("docker", labs["docker"]))["daemon"]["containers"]
                found = next(c for c in containers if c["shortName"] == documents["docker"]["container"])
                self.assertEqual(found["state"], documents["docker"]["container_state"])
            with self.subTest(release=release, engine="vmware"):
                vms = self.get(self.console("", labs["vmware"]))["inventory"]["vms"]
                self.assertEqual(next(v for v in vms if v["name"] == "api-prod-01")["power"], "poweredOff")
            with self.subTest(release=release, engine="kubernetes"):
                self.assertIn("before-upgrade", self.terminal(labs["kubernetes"], "kubectl get namespaces"))
                self.check(labs["kubernetes"], passed=False)
            if "gpu" not in cache_only:
                with self.subTest(release=release, engine="gpu"):
                    self.assertEqual(self.get(self.console("gpu", labs["gpu"]))["files"]["/root/notes.txt"]["content"], "kept\n")
                    self.act("gpu", labs["gpu"], "cli", {"line": "nvidia-smi"})
            if "datacenter" not in cache_only:
                with self.subTest(release=release, engine="datacenter"):
                    self.get(self.console("datacenter", labs["datacenter"]))
                    targets = self.get(self.console("monitoring", labs["datacenter"]))["prometheus"]["targets"]
                    self.assertEqual({t["health"] for t in targets if (t.get("labels") or {}).get("host") == "db-prod-01"}, {"down"})
            with self.subTest(release=release, engine="terminal"):
                lab = self.session(saved["terminal"], container_id=f"sim-{release}",
                                   simulation_snapshot=saved["terminal"]["snapshot"])
                code, out = get_provisioner("simulation").execute_command(lab.container_id, "cat /root/before-upgrade.txt")
                self.assertEqual((code, out.strip()), (0, "kept-across-the-upgrade"))
            LabSession.objects.filter(user=self.user).update(status="TERMINATED")

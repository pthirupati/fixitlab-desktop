"""Cloud console state of a running lab survives a cache restart (it lives in sim_store)."""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.labs.models import LabSession, SimDocument
from apps.labs.provisioner.simulation import sim_store
from apps.question_bank.models import Scenario, Technology
from apps.vmware_sim import aws_engine, azure_engine, gcp_engine

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "cloud-store"}}


@override_settings(CACHES=LOCMEM)
class CloudStateStoreTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        user = get_user_model().objects.create_user(username="cloudstore", email="cloudstore@test.com", password="pass12345!")
        tech = Technology.objects.create(name="Cloud", slug="cloud-store-test", is_active=True)
        scenario = Scenario.objects.create(title="c", slug="cloud-store", technology=tech, is_active=True, validation_script="exit 0")
        self.sid = str(LabSession.objects.create(user=user, scenario=scenario, status="RUNNING", provider="simulation").id)

    def test_state_is_restored_after_the_cache_is_lost_and_removed_on_drop(self):
        for name, engine in (("aws", aws_engine), ("azure", azure_engine), ("gcp", gcp_engine)):
            with self.subTest(engine=name):
                entry = engine._ensure(self.sid)
                entry["state"]["marker"] = name
                engine._save(self.sid, entry)
                cache.clear()
                self.assertEqual(engine._load(self.sid)["state"]["marker"], name)
        sim_store.drop_environment(self.sid)
        self.assertFalse(SimDocument.objects.filter(env_id=self.sid).exists())
        self.assertIsNone(azure_engine._load(self.sid))

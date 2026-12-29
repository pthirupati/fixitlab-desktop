"""GPU, service mesh, OpenTelemetry and router labs keep the learner's work after the cache is gone."""
import uuid

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase

from apps.labs.provisioner.simulation import sim_store


class SessionDurabilityTests(TestCase):
    def test_saved_state_comes_back_after_the_cache_is_cleared(self):
        sim_store._load_engines()
        user = get_user_model().objects.create_user(username="durable", email="durable@example.com", password="x-Long-pass-1")
        for engine in ("gpu", "mesh", "otel", "vyos"):
            with self.subTest(engine):
                env = str(uuid.uuid4())
                sim_store.save(env, engine, {"state": {"marker": engine}}, user=user)
                cache.clear()
                self.assertEqual(sim_store.load(env, engine), {"state": {"marker": engine}})
                sim_store.delete(env, engine)
                cache.clear()
                self.assertIsNone(sim_store.load(env, engine))

"""Agent canvas backend: node positions persist, and lab-made numbers are not invented."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import aiml_engine as E
from apps.vmware_sim.aiml_v2_facades import apply_v2_action

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "aiml-canvas"}}


@override_settings(CACHES=LOCMEM)
class AgentCanvasTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.sid = str(uuid.uuid4())
        E.get_state(self.sid, "")

    def test_move_node_persists_and_refuses_bad_input(self):
        node = E.apply_action(self.sid, "add_node", {"type": "output"})["node"]
        self.assertTrue(E.apply_action(self.sid, "move_node", {"id": node["id"], "x": 321, "y": -5})["ok"])
        moved = next(n for n in E.get_state(self.sid)["graph"]["nodes"] if n["id"] == node["id"])
        self.assertEqual((moved["x"], moved["y"]), (321, 0))
        self.assertFalse(E.apply_action(self.sid, "move_node", {"id": node["id"], "x": "a", "y": 1})["ok"])
        self.assertFalse(E.apply_action(self.sid, "move_node", {"id": "nope", "x": 1, "y": 1})["ok"])

    def test_a_new_knowledge_base_reports_nothing_indexed(self):
        state = {}
        row = apply_v2_action(state, "create_knowledge_base", {"name": "kb", "documents": 12, "chunks": 180})["knowledge_base"]
        self.assertEqual((row["documents"], row["chunks"], row["status"]), (0, 0, "empty"))

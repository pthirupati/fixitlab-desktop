"""Change control on destructive console actions of the simulators."""

from unittest import mock

from django.test import SimpleTestCase

from apps.itsm import gate


class GateTests(SimpleTestCase):
    def test_which_actions_are_change_controlled(self):
        self.assertEqual(gate.change_word("azure", "delete_disk"), "delete")
        self.assertEqual(gate.change_word("aws", "terminate_instance"), "delete")
        self.assertEqual(gate.change_word("gcp", "stop_instance"), "poweroff")
        self.assertEqual(gate.change_word("vmware", "delete_vm"), "delete")
        self.assertIsNone(gate.change_word("vmware", "delete_snapshot"))
        self.assertIsNone(gate.change_word("azure", "create_disk"))

    def test_a_refused_action_never_reaches_the_engine(self):
        ran = []
        action = gate.gated("azure")(lambda sid, name, payload=None: ran.append(name) or {"ok": True})
        with mock.patch("apps.itsm.change.blocked", return_value="Change control: no."):
            self.assertEqual(action("s", "delete_disk", {}), {"ok": False, "error": "Change control: no."})
            self.assertEqual(action("s", "create_disk", {}), {"ok": True})
        self.assertEqual(ran, ["create_disk"])

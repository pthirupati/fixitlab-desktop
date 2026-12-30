"""Changes made through the OpenStack world reach the Linux guest of the lab machine."""
from unittest.mock import patch

from django.test import SimpleTestCase

from apps.vmware_sim import openstack_engine


class GuestMirrorTests(SimpleTestCase):
    def test_a_power_change_is_mirrored_to_the_lab_machine(self):
        with patch.object(openstack_engine.company_env, "lab_machine", return_value=True), \
                patch("apps.labs.provisioner.simulation.openstack_bridge.record_instance_power") as power:
            openstack_engine._bridge("sid", {"instances": [], "volumes": []}, {"op": "stop"}, {"name": "web-01"})
        power.assert_called_once_with("sid", "stop")

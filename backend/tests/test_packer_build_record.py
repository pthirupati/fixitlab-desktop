"""The Packer workspace must not record a build the lab shell saw fail."""
from types import SimpleNamespace
from unittest import mock

from django.test import TestCase

from apps.vmware_sim import baremetal_engine

_ENGINE = "apps.labs.provisioner.simulation.ops_state.get_simulation_engine_for_session"


class PackerBuildRecordTests(TestCase):
    def test_failed_build_is_not_recorded_as_success(self):
        baremetal_engine.get_state("packer-failed", "packer-image-factory")
        self.addCleanup(baremetal_engine.drop_session, "packer-failed")
        with mock.patch(_ENGINE, return_value=SimpleNamespace(_packer_cve_failed=True)):
            result = baremetal_engine.apply_action("packer-failed", "packer_factory_mark_build", {"success": True})
        self.assertIs(result["build_succeeded"], False)

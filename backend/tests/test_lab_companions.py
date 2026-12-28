"""The Open VMware button follows where the lab's objects really are."""
from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.labs.companions import has_vcenter


def scenario(slug, tech, sim_type="generic", vmware_link=False):
    return SimpleNamespace(slug=slug, technology=SimpleNamespace(slug=tech), simulation_type=sim_type,
                           vmware_link=vmware_link)


class CompanionVcenterTests(SimpleTestCase):
    def test_array_backed_labs_offer_vcenter_without_declaring_a_link(self):
        for slug, tech in (("na-lif-revert-after-reboot", "netapp"), ("ontap-volume-offline", "netapp"),
                           ("cv-vmware-backup-datastore-full", "commvault")):
            self.assertTrue(has_vcenter(scenario(slug, tech, tech)), slug)

    def test_lab_servers_hosted_on_vmware_offer_vcenter(self):
        self.assertTrue(has_vcenter(scenario("linux-disk-create-filesystem", "linux", "rhel")))

    def test_labs_with_nothing_in_vcenter_do_not(self):
        for slug, tech in (("aws-ebs-snapshot", "aws"), ("netapp-unlinked-x", "netapp"), ("js-arrays-x", "javascript")):
            self.assertFalse(has_vcenter(scenario(slug, tech, tech)), slug)

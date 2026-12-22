"""The "Hosted as:" banner must only claim a platform the scenario belongs to.

Regression: Linux/Docker/database/networking labs were hash-rotated across
aws/azure/gcp/vmware/baremetal, so a Docker lab announced "Google Compute Engine
VM". Only an explicit declaration (scenario.yaml ``hosted_as``), a cloud/VMware
technology, or a vmware_link may produce a cloud/hypervisor banner.
"""
from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.hosting_persona import hosted_as_line, resolve_host_platform
from apps.labs.provisioner.simulation.sim_types import lab_server_banner

CLOUD_WORDS = ("Google Compute Engine", "AWS EC2", "Azure Virtual Machine", "VMware Virtual Machine", "Bare Metal", "OpenStack")


class HostingTruthfulTests(SimpleTestCase):
    def test_plain_labs_never_claim_a_cloud_for_any_slug(self):
        # the old rotation depended on a slug hash: sweep many slugs per tech
        for tech, st in (("docker", "docker"), ("linux", "generic"), ("database", "generic"),
                         ("networking", "networking"), ("grafana", "generic"), ("security", "generic"),
                         ("kubernetes", "kubernetes"), ("terraform", "generic")):
            for i in range(60):
                slug = f"{tech}-lab-{i:03d}-some-fault"
                platform = resolve_host_platform(st, slug, tech_slug=tech)
                self.assertEqual(platform, "linux", f"{tech}/{slug} claimed {platform}")
                line = hosted_as_line(platform, sim_type=st, slug=slug, tech_slug=tech)
                for word in CLOUD_WORDS:
                    self.assertNotIn(word, line, f"{tech}/{slug}: {line}")

    def test_docker_and_kubernetes_describe_themselves(self):
        self.assertEqual(
            hosted_as_line("linux", sim_type="docker", slug="docker-bind-mount-wrong", tech_slug="docker"),
            "Hosted as: Docker container host (Linux lab server)",
        )
        self.assertEqual(
            hosted_as_line("linux", sim_type="kubernetes", slug="k8s-crashloop", tech_slug="kubernetes"),
            "Hosted as: Kubernetes node (Linux lab server)",
        )
        self.assertEqual(hosted_as_line("linux", tech_slug="linux"), "Hosted as: Linux Lab Server (scenario-scoped)")

    def test_docker_banner_text_and_terminal_banner(self):
        banner = lab_server_banner("docker", "docker-bind-mount-wrong")
        self.assertIn("Hosted as: Docker container host", banner)
        self.assertNotIn("Google", banner)

    def test_explicit_declarations_are_still_honoured(self):
        self.assertEqual(resolve_host_platform("generic", "x", tech_slug="docker", hosted_as="gcp"), "gcp")
        self.assertIn("Google Compute Engine", hosted_as_line("gcp"))
        self.assertEqual(resolve_host_platform("gcp", "gcp-attach-persistent-disk", tech_slug="gcp"), "gcp")
        self.assertEqual(resolve_host_platform("generic", "linux-nic-add-vmware-rescan", tech_slug="linux"), "vmware")
        self.assertEqual(resolve_host_platform("aws", "aws-ebs", tech_slug="aws"), "aws")

    def test_serializer_reports_truthful_line_for_a_docker_session(self):
        from types import SimpleNamespace
        from apps.labs.serializers import LabSessionSerializer

        sc = SimpleNamespace(simulation_type="docker", slug="docker-bind-mount-wrong",
                             technology=SimpleNamespace(slug="docker"))
        obj = SimpleNamespace(lab_hosts=[], scenario=sc)
        s = LabSessionSerializer()
        self.assertEqual(s.get_host_platform(obj), "linux")
        self.assertEqual(s.get_hosted_as(obj), "Hosted as: Docker container host (Linux lab server)")

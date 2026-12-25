"""Technology CLIs in lab terminals, honest failures for invented names, the VM a lab opens on, and MAAS lifecycle grading."""
import uuid
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine


class _Shell(SimpleTestCase):
    slug, sim_type = "practice-terminal", "generic"

    def setUp(self):
        self.sh = UnifiedSimulationEngine(self.slug, self.sim_type).shell
        self.sh.state.session_id = f"test-{uuid.uuid4()}"

    def run_(self, line, code=0):
        out = str(self.sh.run(line))
        self.assertEqual(self.sh.state.last_exit_code, code, f"{line}: {out}")
        return out


class SupplyChainTests(_Shell):
    def test_scan_findings_and_exit_codes(self):
        self.assertIn("CVE-2026-2001", self.run_("trivy image checkout:1.8"))
        self.run_("trivy image --severity CRITICAL --exit-code 1 checkout:1.8", 1)
        self.run_("trivy image --severity LOW --exit-code 1 checkout:1.8")
        self.assertIn("unable to find", self.run_("trivy image nothing:1", 1))
        self.assertIn("unknown flag", self.run_("trivy image --frob checkout:1.8", 1))

    def test_signature_verifies_only_with_the_key_that_signed(self):
        self.run_("cosign verify --key /supplychain/cosign.pub billing:2.1")
        self.run_("cosign verify --key /supplychain/cosign.pub analytics:3.0", 1)
        self.run_("cosign generate-key-pair")
        self.run_("cosign verify --key cosign.pub analytics:3.0", 1)
        self.run_("cosign sign --key cosign.key analytics:3.0")
        self.run_("cosign verify --key cosign.pub analytics:3.0")

    def test_sbom_round_trip(self):
        self.run_("syft checkout:1.8 -o cyclonedx-json=/tmp/sbom.json")
        self.assertIn("lodash", self.run_("grype sbom:/tmp/sbom.json"))
        self.run_("grype sbom:/tmp/sbom.json --fail-on high", 2)


class HostAndPlatformTests(_Shell):
    def test_mesh_tools_follow_the_cluster(self):
        self.assertIn("not present", self.run_("istioctl version"))
        self.run_("istioctl install -y")
        self.run_("kubectl label namespace default istio-injection=enabled")
        self.assertIn("istio-injection=enabled", self.run_("kubectl get ns --show-labels"))
        self.assertIn("IST0103", self.run_("istioctl analyze"))
        self.run_("linkerd check", 1)

    def test_powermax_cli_changes_the_array(self):
        self.run_("symrdf -sg SG_db_prod split")
        self.assertIn("Split", self.run_("symrdf -sg SG_db_prod query"))

    def test_commvault_needs_a_login(self):
        self.run_("qlist client", 2)
        self.run_("qlogin -u admin")
        self.assertIn("web01", self.run_("qlist client"))

    def test_invented_names_and_subcommands_fail(self):
        for line in ("docker run no-such-image-xyz", "docker frob", "pip3 install no-such-package-xyz", "yum install -y no-such-rpm-xyz",
                     "openssl frob", "virsh frob", "argocd frob", "kubectl frob", "az frob", "gcloud frob"):
            out = str(self.sh.run(line))
            self.assertNotEqual(self.sh.state.last_exit_code, 0, f"{line}: {out}")
            self.assertNotIn("OK (lab)", out)

    def test_real_names_still_install(self):
        self.run_("pip3 install flask==3.0.3")
        self.assertIn("flask", self.run_("pip3 list"))
        self.run_("yum install -y httpd")
        self.run_("docker pull nginx:1.25")


class SanLabTests(_Shell):
    slug = "multipath-setup"

    def test_map_appears_once_configured(self):
        self.run_("multipath -ll", 1)
        self.run_("mpathconf --enable --with_multipathd y")
        self.run_("multipath")
        self.assertIn("mpatha", self.run_("multipath -ll"))


class RaidLabTests(_Shell):
    slug = "mdadm-degraded-array"

    def test_replace_failed_member(self):
        self.assertIn("[U_]", self.run_("cat /proc/mdstat"))
        self.run_("mdadm /dev/md0 --remove /dev/sdc")
        self.run_("mdadm /dev/md0 --add /dev/sdd")
        self.assertIn("[UU]", self.run_("cat /proc/mdstat"))


class VmPickTests(SimpleTestCase):
    def test_terminal_opens_on_a_powered_on_vm(self):
        from apps.labs.provisioner import simulation_provisioner as sp

        vms = [{"name": "web-prod-01", "power": "poweredOff"}, {"name": "app-01", "power": "poweredOn"}]
        engine = SimpleNamespace(shell=SimpleNamespace(state=mock.Mock()))
        with mock.patch("apps.vmware_sim.engine.get_state", return_value={"inventory": {"vms": vms}}), \
                mock.patch("apps.vmware_sim.engine._ensure_session"):
            sp._seed_state_from_vmware_vm(engine, "s1", "cv-unpinned-lab")
        engine.shell.state.set_hostname.assert_called_once_with("app-01")


class MaasLabTests(SimpleTestCase):
    def check(self, slug, actions):
        from apps.vmware_sim import baremetal_engine as bm

        sid = f"test-{uuid.uuid4()}"
        bm._ensure(sid, slug)
        self.assertFalse(bm.validate_baremetal_lab(sid, slug)[0])
        clock = [1_000_000.0]
        with mock.patch.object(bm, "_now", lambda: clock[0]):
            for name, payload in actions:
                bm.apply_action(sid, "login", {})
                self.assertTrue(bm.apply_action(sid, name, payload).get("ok"), name)
                clock[0] += 600
                bm.get_state(sid, slug)
                yield bm.validate_baremetal_lab(sid, slug)[0]

    def test_commission_alone_does_not_pass_a_deploy_lab(self):
        steps = self.check("ai-infra-maas-commission-mi300x", [
            ("maas_upload_boot_resource", {"name": "custom/mi300x-jammy", "architecture": "amd64/generic"}),
            ("maas_commission", {"machine_id": 1}),
            ("maas_deploy", {"machine_id": 1, "boot_resource": "custom/mi300x-jammy"})])
        self.assertEqual(list(steps), [False, False, True])

    def test_first_commission_lab_passes_at_ready(self):
        steps = self.check("academy-ai-infra-001-learn-maas", [
            ("bm_set_power_params", {"machine_id": 6, "power_type": "ipmi", "power_address": "10.20.0.106"}),
            ("maas_commission", {"machine_id": 6})])
        self.assertEqual(list(steps), [False, True])

    def test_deploy_lab_starts_from_a_ready_node(self):
        steps = self.check("academy-ai-infra-011-learn-maas-2", [
            ("maas_unlock", {"machine_id": 1}), ("maas_set_zone", {"machine_id": 1, "zone": "ai-row-a"}),
            ("maas_deploy", {"machine_id": 1, "boot_resource": "ubuntu/noble", "hwe_kernel": "ga-24.04"}),
            ("maas_lock", {"machine_id": 1})])
        self.assertEqual(list(steps), [False, False, False, True])

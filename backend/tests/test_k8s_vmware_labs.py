"""Kubernetes labs whose nodes are VMware VMs: graded on the object-model cluster, so the editor, the OS terminal, the
console and the grader share one state."""

import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs.provisioner.simulation import vmware_bridge as bridge
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.vmware_sim import k8s_engine as ke
from apps.vmware_sim import k8s_labs as kl

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-vmware-labs"}}
HPA, RESET, DRAIN = "k8s-hpa-needs-new-node-vmware", "k8s-node-notready-vmware-reset", "k8s-drain-node-poweroff-vmware"

# slug -> (the VMware step, then the kubectl commands)
FIX = {
    HPA: (lambda sid: bridge.record_k8s_node_online(sid, "worker-2"), []),
    RESET: (lambda sid: bridge.record_k8s_node_reset(sid, "worker-1"), []),
    DRAIN: (lambda sid: bridge.record_k8s_node_online(sid, "worker-2"), ["kubectl drain worker-1 --ignore-daemonsets"]),
}


@override_settings(CACHES=LOCMEM)
class K8sVmwareLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.sid = str(uuid.uuid4())

    def test_each_lab_fails_untouched_and_passes_after_its_fix(self):
        for slug, (vmware, commands) in FIX.items():
            with self.subTest(slug=slug):
                sid = str(uuid.uuid4())
                view = ke.get_state(sid, slug)
                self.assertTrue(view["graded"])
                self.assertFalse(view["lab"]["tasks"][0]["done"])
                self.assertFalse(ke.validate_k8s_lab(sid, slug)[0])
                self.assertNotIn("vm_nodes", view["cluster"])
                vmware(sid)
                for line in commands:
                    res = ke.run_command(sid, line, slug)
                    self.assertEqual(res["exit_code"], 0, res["output"])
                passed, why = ke.validate_k8s_lab(sid, slug)
                self.assertTrue(passed, why)

    def test_the_labs_are_registered(self):
        for slug in FIX:
            self.assertTrue(kl.LABS.has_lab(slug), slug)

    def test_shrinking_the_request_does_not_pass_the_capacity_lab(self):
        ke.get_state(self.sid, HPA)
        ke.run_command(self.sid, "kubectl set resources deployment/web --requests=cpu=100m", HPA)
        self.assertFalse(ke.validate_k8s_lab(self.sid, HPA)[0])

    def test_console_shows_the_node_the_vmware_console_powered_on(self):
        names = lambda: [n["name"] for n in ke.get_state(self.sid, HPA)["cluster"]["nodes"]]
        self.assertNotIn("worker-2", names())
        bridge.record_k8s_node_online(self.sid, "worker-2")
        self.assertIn("worker-2", names())


@override_settings(CACHES=LOCMEM)
class SharedProjectFileTests(SimpleTestCase):
    """/home/lab is one folder for the editor and the lab's OS terminal."""

    def setUp(self):
        cache.clear()
        self.sid = str(uuid.uuid4())
        self.sim = UnifiedSimulationEngine(scenario_slug=HPA, simulation_type="kubernetes")
        self.sim.shell.state.session_id = self.sid
        ke.get_state(self.sid, HPA)

    def _editor(self, action, **payload):
        return ke.apply_action(self.sid, action, payload)

    def test_a_file_saved_in_the_editor_is_in_the_terminal(self):
        self.assertTrue(self._editor("save_manifest", name="note.yaml", text="kind: ConfigMap\n")["ok"])
        self.assertIn("kind: ConfigMap", self.sim.shell.run("cat /home/lab/note.yaml"))

    def test_a_file_written_in_the_terminal_is_in_the_editor(self):
        self.sim.shell.run("cd /home/lab")
        self.sim.shell.run("echo 'kind: Secret' > from-shell.yaml")
        self.assertIn("from-shell.yaml", ke.get_state(self.sid, HPA)["cluster"]["manifest_files"])
        self.assertIn("kind: Secret", self._editor("read_manifest", name="from-shell.yaml")["text"])

    def test_deletes_travel_both_ways(self):
        self._editor("save_manifest", name="a.yaml", text="a: 1\n")
        self._editor("save_manifest", name="b.yaml", text="b: 1\n")
        self.sim.shell.run("rm /home/lab/a.yaml")
        self.assertNotIn("a.yaml", ke.get_state(self.sid, HPA)["cluster"]["manifest_files"])
        self._editor("delete_file", name="b.yaml")
        self.assertIn("No such file", self.sim.shell.run("cat /home/lab/b.yaml"))

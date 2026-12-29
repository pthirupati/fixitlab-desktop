"""Behaviour closed after comparing the simulators with upstream projects (docs/SIMULATION-REFERENCES.md)."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.vmware_sim import aws_engine
from apps.vmware_sim import k8s_api as A
from apps.vmware_sim import k8s_ctl as C
from apps.vmware_sim import k8s_kubectl as K
from apps.vmware_sim import k8s_model as M
from apps.vmware_sim import k8s_world as W

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "sim-gaps"}}


def deployment(name, replicas=1, cpu="100m", extra="", ports=""):
    return f"""
apiVersion: apps/v1
kind: Deployment
metadata: {{name: {name}}}
spec:
  replicas: {replicas}
  selector: {{matchLabels: {{app: {name}}}}}
  template:
    metadata: {{labels: {{app: {name}}}}}
    spec:
      {extra or "restartPolicy: Always"}
      containers:
      - name: web
        image: nginx:1.27
        resources: {{requests: {{cpu: {cpu}}}}}
        {ports or "imagePullPolicy: IfNotPresent"}
"""


class K8sCase(SimpleTestCase):
    def setUp(self):
        self.state = W.new_world("sim-gaps")
        self.state.pop("_setup", None)

    def run_line(self, line):
        return K.run_line(self.state, line)

    def ok(self, line):
        out, code = self.run_line(line)
        self.assertEqual(code, 0, out)
        return out

    def apply(self, text):
        W.apply_yaml(self.state, text)
        C.reconcile(self.state)

    def pods(self, app):
        return [p for p in M.listing(self.state, "Pod", "default") if M.labels_of(p).get("app") == app]

    def nodes_of(self, app):
        return sorted(p["spec"].get("nodeName") or "" for p in self.pods(app))


class PriorityTests(K8sCase):
    def test_builtin_classes_are_listed_and_protected(self):
        out = self.ok("kubectl get priorityclass")
        self.assertIn("system-node-critical", out)
        self.assertIn("2000001000", out)
        out, code = self.run_line("kubectl delete pc system-node-critical")
        self.assertNotEqual(code, 0)
        self.assertIn("Forbidden", out)

    def test_unknown_priority_class_is_refused(self):
        with self.assertRaisesMessage(M.K8sError, "no PriorityClass with name nope was found"):
            A.apply(self.state, {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "p"}, "spec": {
                "priorityClassName": "nope", "containers": [{"name": "c", "image": "nginx:1.27"}]}}, "default")

    def test_higher_priority_preempts_lower(self):
        self.apply(deployment("batch", replicas=3, cpu="2500m"))
        self.apply(deployment("urgent", cpu="2500m"))
        self.assertEqual(self.nodes_of("urgent"), [""])
        self.ok("kubectl delete deployment urgent")
        self.ok("kubectl create priorityclass high --value=1000")
        self.apply(deployment("urgent", cpu="2500m", extra="priorityClassName: high"))
        self.assertNotEqual(self.nodes_of("urgent"), [""])
        self.assertEqual(self.nodes_of("batch").count(""), 1)
        self.assertIn("Preempted", self.ok("kubectl get events"))
        self.assertIn("high", self.ok(f"kubectl describe pod {M.name_of(self.pods('urgent')[0])}"))

    def test_preemption_policy_never_waits(self):
        self.apply(deployment("batch", replicas=3, cpu="2500m"))
        self.ok("kubectl create priorityclass polite --value=1000 --preemption-policy=Never")
        self.apply(deployment("urgent", cpu="2500m", extra="priorityClassName: polite"))
        self.assertEqual(self.nodes_of("urgent"), [""])
        self.assertNotIn("", self.nodes_of("batch"))

    def test_value_cannot_change(self):
        self.ok("kubectl create priorityclass high --value=1000")
        out, code = self.run_line("""kubectl patch priorityclass high -p '{"value": 5}'""")
        self.assertNotEqual(code, 0)
        self.assertIn("may not be changed", out)


class TaintAndGateTests(K8sCase):
    def test_noexecute_taint_evicts_and_replaces(self):
        self.apply(deployment("web", replicas=3))
        self.ok("kubectl taint nodes worker-1 maintenance=true:NoExecute")
        C.reconcile(self.state)
        self.assertNotIn("worker-1", self.nodes_of("web"))
        self.assertEqual(len(self.pods("web")), 3)

    def test_toleration_seconds_delays_the_eviction(self):
        tol = ("nodeName: worker-1\n      tolerations: [{key: maintenance, operator: Exists, effect: NoExecute, "
               "tolerationSeconds: 50}]")
        self.apply(f"apiVersion: v1\nkind: Pod\nmetadata: {{name: slow}}\nspec:\n      {tol}\n      containers: [{{name: c, image: 'nginx:1.27'}}]\n")
        self.ok("kubectl taint nodes worker-1 maintenance=true:NoExecute")
        self.assertIn("slow", self.ok("kubectl get pods"))
        for _ in range(4):
            self.run_line("kubectl get pods")
        self.assertIsNone(M.get(self.state, "Pod", "default", "slow"))

    def test_noschedule_taint_leaves_daemonset_pods_running(self):
        self.apply("""
apiVersion: apps/v1
kind: DaemonSet
metadata: {name: agent}
spec:
  selector: {matchLabels: {app: agent}}
  template:
    metadata: {labels: {app: agent}}
    spec:
      containers: [{name: c, image: "nginx:1.27"}]
""")
        before = self.nodes_of("agent")
        self.ok("kubectl taint nodes worker-1 dedicated=db:NoSchedule")
        C.reconcile(self.state)
        self.assertEqual(self.nodes_of("agent"), before)
        self.ok("kubectl taint nodes worker-1 dedicated=db:NoExecute")
        C.reconcile(self.state)
        self.assertNotIn("worker-1", self.nodes_of("agent"))

    def test_scheduling_gate_holds_the_pod(self):
        self.apply("apiVersion: v1\nkind: Pod\nmetadata: {name: gated}\nspec:\n  schedulingGates: [{name: example.com/quota}]\n"
                   "  containers: [{name: c, image: 'nginx:1.27'}]\n")
        self.assertIn("SchedulingGated", self.ok("kubectl get pod gated"))
        self.ok("""kubectl patch pod gated --type=json -p '[{"op": "remove", "path": "/spec/schedulingGates"}]'""")
        self.assertIn("Running", self.ok("kubectl get pod gated"))


class PlacementTests(K8sCase):
    def test_host_port_allows_one_pod_per_node(self):
        self.apply(deployment("edge", replicas=4, ports="ports: [{containerPort: 80, hostPort: 8080}]"))
        nodes = self.nodes_of("edge")
        self.assertEqual(nodes, ["", "worker-1", "worker-2", "worker-3"])
        self.assertIn("didn't have free ports", self.ok("kubectl get events"))

    def test_preferred_node_affinity_wins_over_spreading(self):
        self.ok("kubectl label node worker-3 disk=ssd")
        self.apply(deployment("db", replicas=2, extra=(
            "affinity: {nodeAffinity: {preferredDuringSchedulingIgnoredDuringExecution: "
            "[{weight: 100, preference: {matchExpressions: [{key: disk, operator: In, values: [ssd]}]}}]}}")))
        self.assertEqual(self.nodes_of("db"), ["worker-3", "worker-3"])

    def test_prefer_no_schedule_is_avoided(self):
        self.ok("kubectl taint nodes worker-1 noisy=true:PreferNoSchedule")
        self.apply(deployment("web", replicas=4))
        self.assertNotIn("worker-1", self.nodes_of("web"))

    def test_schedule_anyway_spreads(self):
        self.apply(deployment("web", replicas=3, extra=(
            "topologySpreadConstraints: [{maxSkew: 1, topologyKey: kubernetes.io/hostname, whenUnsatisfiable: ScheduleAnyway, "
            "labelSelector: {matchLabels: {app: web}}}]")))
        self.assertEqual(self.nodes_of("web"), ["worker-1", "worker-2", "worker-3"])


@override_settings(CACHES=LOCMEM)
class AwsRefusalTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        aws_engine.get_state(self.sid)

    def act(self, action, **payload):
        return aws_engine.apply_action(self.sid, action, payload)

    def test_termination_protection_is_enforced_outside_graded_labs(self):
        iid = aws_engine.get_state(self.sid)["state"]["instances"][0]["id"]
        self.assertTrue(self.act("set_termination_protection", instance_id=iid, value=True)["ok"])
        for res in (self.act("terminate_instance", instance_id=iid), self.act("instance_action", instance_ids=[iid], op="terminate")):
            self.assertFalse(res["ok"])
            self.assertIn("OperationNotPermitted", res["error"])
        self.act("set_termination_protection", instance_id=iid, value=False)
        self.assertTrue(self.act("terminate_instance", instance_id=iid)["ok"])

    def test_vpc_with_attached_gateway_cannot_be_deleted(self):
        vid = self.act("create_vpc", cidr="10.9.0.0/16")["vpc_id"]
        igw = self.act("create_internet_gateway")["igw_id"]
        self.assertTrue(self.act("attach_internet_gateway", igw_id=igw, vpc_id=vid)["ok"])
        res = self.act("delete_vpc", vpc_id=vid)
        self.assertFalse(res["ok"])
        self.assertIn("DependencyViolation", res["error"])
        self.assertTrue(self.act("detach_internet_gateway", igw_id=igw, vpc_id=vid)["ok"])
        self.assertTrue(self.act("delete_vpc", vpc_id=vid)["ok"])

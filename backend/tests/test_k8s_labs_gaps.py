"""Admission policies and webhooks, VPA, kubectl debug/cp, Helm charts of your own and a Node.js service."""
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_admission
from apps.vmware_sim import k8s_engine as ke
from apps.vmware_sim import k8s_labs_k8sgaps as gaps
from tests.k8s_lab_case import LOCMEM_CACHE, REG, LabChecks

POLICY, WEBHOOK, VPA, DEBUG, CHART, HOOKS, NODE = (
    "k8s-admission-policy", "k8s-admission-webhook-outage", "k8s-vpa-rightsizing", "k8s-debug-distroless",
    "k8s-helm-own-chart", "k8s-helm-chart-hooks", "k8s-node-checkout")

_VAP = """apiVersion: admissionregistration.k8s.io/v1
kind: ValidatingAdmissionPolicy
metadata: {name: prod-deployments}
spec:
  failurePolicy: Fail
  matchConstraints:
    resourceRules:
    - apiGroups: [apps]
      apiVersions: [v1]
      operations: [CREATE, UPDATE]
      resources: [deployments]
  validations:
  - expression: "object.spec.template.spec.containers.all(c, !c.image.endsWith(':latest'))"
    message: images must not use the latest tag
  - expression: "object.spec.replicas <= 5"
---
apiVersion: admissionregistration.k8s.io/v1
kind: ValidatingAdmissionPolicyBinding
metadata: {name: prod-deployments}
spec:
  policyName: prod-deployments
  validationActions: [Deny]
  matchResources:
    namespaceSelector:
      matchLabels: {env: prod}
"""

_HOOK_FIXED = gaps._HOOK_CONFIG + """  namespaceSelector:
    matchExpressions:
    - {key: kubernetes.io/metadata.name, operator: NotIn, values: [policy-system]}
"""

_VPA_YAML = """apiVersion: autoscaling.k8s.io/v1
kind: VerticalPodAutoscaler
metadata: {name: api, namespace: shop}
spec:
  targetRef: {apiVersion: apps/v1, kind: Deployment, name: api}
  updatePolicy: {updateMode: Auto}
  resourcePolicy:
    containerPolicies:
    - containerName: api
      maxAllowed: {memory: 1Gi}
"""

_VALUES = gaps.H.chart_scaffold("status-page")["values.yaml"].replace("replicaCount: 1", "replicaCount: 3")

FIX = {
    POLICY: [("write", "policy/vap.yaml", _VAP), "kubectl apply -f policy/vap.yaml"],
    WEBHOOK: ["kubectl -n shop describe replicaset", ("write", "platform/webhook-config.yaml", _HOOK_FIXED),
              "kubectl apply -f platform/webhook-config.yaml"],
    VPA: [("write", "vpa.yaml", _VPA_YAML), "kubectl apply -f vpa.yaml", "kubectl -n shop describe vpa api"],
    DEBUG: ["kubectl -n shop debug -it ledger-0 --image=busybox --target=ledger -c dbg -- netstat -tln",
            "kubectl -n shop patch service ledger -p '{\"spec\":{\"ports\":[{\"port\":80,\"targetPort\":9090}]}}'",
            "kubectl -n shop cp ledger-0:/proc/1/root/app/ledger.conf ./ledger.conf -c dbg"],
    CHART: ["helm create status-page", ("write", "status-page/values.yaml", _VALUES), "helm lint ./status-page",
            "helm install status ./status-page -n shop"],
    HOOKS: ["helm repo add fixitlab https://charts.fixitlab.local", "helm dependency update ./orders",
            ("write", "orders/values.yaml", gaps._ORDERS_VALUES.replace("orders-database", "orders-db-typo")),
            "kubectl -n shop get pods"],
    NODE: ["kubectl -n shop logs deploy/checkout", ("write", "checkout/server.js", gaps._NODE_SERVER),
           f"docker build -t {REG}/checkout:v2 checkout && docker push {REG}/checkout:v2",
           f"kubectl -n shop set image deployment/checkout checkout={REG}/checkout:v2"],
}
# The hook lab: a first install fails in the hook, its log is read, and the corrected values are installed.
FIX[HOOKS] = ["helm repo add fixitlab https://charts.fixitlab.local", "helm dependency update ./orders",
              ("write", "orders/values.yaml", gaps._ORDERS_VALUES.replace("orders-database", "orders-db")),
              "helm install orders ./orders -n shop", "kubectl -n shop logs job/orders-migrate"]


@override_settings(CACHES=LOCMEM_CACHE)
class K8sGapLabTests(LabChecks, SimpleTestCase):
    SLUGS = list(FIX)
    FIX = FIX

    def test_a_failing_hook_fails_the_release_and_nothing_else_is_applied(self):
        sid = self.start(HOOKS)
        self.run_cmds(sid, FIX[HOOKS][:2])
        res = ke.run_command(sid, "helm install orders ./orders -n shop")
        self.assertNotEqual(res["exit_code"], 0)
        self.assertIn("failed pre-install", res["output"])
        self.assertNotIn("orders-api", self.output(sid, "kubectl -n shop get deploy"))
        self.assertIn("failed", self.output(sid, "helm list -n shop"))
        self.assertIn("orders-database", self.output(sid, "kubectl -n shop logs job/orders-migrate"))

    def test_a_chart_without_its_dependency_is_refused(self):
        sid = self.start(HOOKS)
        res = ke.run_command(sid, "helm install orders ./orders -n shop")
        self.assertIn("missing in charts/ directory", res["output"])

    def test_the_webhook_cannot_be_switched_off_to_pass(self):
        sid = self.start(WEBHOOK)
        self.run_cmds(sid, ["kubectl -n shop describe replicaset",
                            "kubectl delete validatingwebhookconfiguration require-owner"])
        self.assert_fails(sid, WEBHOOK)

    def test_events_name_the_failing_webhook(self):
        sid = self.start(WEBHOOK)
        self.assertIn('failed calling webhook "require-owner.policy.example.com"',
                      self.output(sid, "kubectl -n shop describe replicaset"))

    def test_cp_needs_tar(self):
        sid = self.start(DEBUG)
        res = ke.run_command(sid, "kubectl -n shop cp ledger-0:/app/ledger.conf ./ledger.conf")
        self.assertNotEqual(res["exit_code"], 0)
        self.assertIn('"tar": executable file not found', res["output"])
        self.assertNotEqual(ke.run_command(sid, "kubectl -n shop exec ledger-0 -- sh")["exit_code"], 0)

    def test_debug_shows_processes_files_and_node_hosts(self):
        sid = self.start(DEBUG)
        self.run_cmds(sid, ["kubectl -n shop debug ledger-0 --image=busybox --target=ledger -c dbg"])
        self.assertIn("/ledger", self.output(sid, "kubectl -n shop exec ledger-0 -c dbg -- ps"))
        self.assertIn("currency = EUR", self.output(sid, "kubectl -n shop exec ledger-0 -c dbg -- cat /proc/1/root/app/ledger.conf"))
        self.assertIn("Ephemeral Containers", self.output(sid, "kubectl -n shop describe pod ledger-0"))
        self.assertIn("node-debugger-worker-1",
                      self.output(sid, "kubectl debug node/worker-1 -it --image=busybox -- chroot /host systemctl status kubelet"))

    def test_helm_templates_your_chart(self):
        sid = self.start(CHART)
        self.run_cmds(sid, ["helm create status-page"])
        out = self.output(sid, "helm template status ./status-page --set replicaCount=4")
        self.assertIn("replicas: 4", out)
        self.assertIn("app.kubernetes.io/name: status-page", out)
        self.assertIn('image: "docker.io/library/nginx:1.27"', out)


class CelTests(SimpleTestCase):
    def test_the_expressions_the_labs_use(self):
        obj = {"metadata": {"labels": {"owner": "a"}},
               "spec": {"replicas": 3, "template": {"spec": {"containers": [{"image": "nginx:1.27"}]}}}}
        for expression, want in (
                ("object.spec.replicas <= 5", True), ("object.spec.replicas > 5", False),
                ("has(object.metadata.labels.owner) && !has(object.metadata.labels.team)", True),
                ("'owner' in object.metadata.labels", True),
                ("object.spec.template.spec.containers.all(c, !c.image.endsWith(':latest'))", True),
                ("object.spec.template.spec.containers.exists(c, c.image.startsWith('nginx'))", True),
                ("size(object.spec.template.spec.containers) == 1 || false", True)):
            self.assertEqual(k8s_admission.cel(expression, obj), want, expression)
        for bad in ("object.spec.nothing == 1", "__import__('os')", "object.__class__", "object.spec.replicas ? 1 : 2"):
            with self.assertRaises(k8s_admission.CELError, msg=bad):
                k8s_admission.cel(bad, obj)

"""Graded Kubernetes labs: each lab is graded on the live object model, cannot be passed by a one-click shortcut or by
another lab's fix, and every control its fix uses exists in the console UI."""

import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_engine as ke
from apps.vmware_sim import k8s_labs as kl

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-labs"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

CMD, ENV, LIVE, READY, PULL, PEND, PVC, SVC, NETPOL, ING, RBAC, MOUNT, OOM, ROLL, DRAIN, NOTREADY = (
    "k8s-crashloop-bad-command", "k8s-crashloop-missing-env", "k8s-crashloop-bad-liveness", "k8s-readiness-probe-no-endpoints",
    "k8s-imagepull-wrong-tag", "k8s-pending-nodeselector", "k8s-pvc-missing-storageclass", "k8s-service-selector-typo",
    "k8s-netpol-block-egress", "k8s-ingress-pathtype-404", "k8s-rbac-sa-forbidden", "k8s-configmap-mount-error",
    "k8s-pod-oomkilled-limit", "k8s-rollout-stuck-maxunavailable", "k8s-node-drain-blocked", "k8s-node-notready-kubelet")
SLUGS = [CMD, ENV, LIVE, READY, PULL, PEND, PVC, SVC, NETPOL, ING, RBAC, MOUNT, OOM, ROLL, DRAIN, NOTREADY]


def jpatch(dep, ns, ops):
    import json
    return f"kubectl patch deployment {dep} -n {ns} --type=json -p='{json.dumps(ops)}'"


NETPOL_FIX = """kubectl apply -f - <<EOF
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: web-egress-default-deny, namespace: shop}
spec:
  podSelector: {matchLabels: {app: web}}
  policyTypes: [Egress]
  egress:
  - to: [{podSelector: {matchLabels: {app: cache}}}]
    ports: [{port: 6379, protocol: TCP}]
  - to: [{podSelector: {matchLabels: {app: api}}}]
    ports: [{port: 8080, protocol: TCP}]
  - to:
    - namespaceSelector: {matchLabels: {kubernetes.io/metadata.name: kube-system}}
      podSelector: {matchLabels: {k8s-app: kube-dns}}
    ports: [{port: 53, protocol: UDP}, {port: 53, protocol: TCP}]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: api-allow-frontend, namespace: shop}
spec:
  podSelector: {matchLabels: {app: api}}
  policyTypes: [Ingress]
  ingress:
  - from: [{podSelector: {matchLabels: {app: web}}}]
    ports: [{port: 8080, protocol: TCP}]
EOF"""

PVC_FIX = """kubectl apply -f - <<EOF
apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: ledger-data, namespace: shop}
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: fast-ssd
  resources: {requests: {storage: 20Gi}}
EOF"""

# The documented fix for each lab, as the commands a learner would type.
FIX = {
    CMD: ["kubectl describe pod -n shop -l app=api",
          jpatch("api", "shop", [{"op": "replace", "path": "/spec/template/spec/containers/0/command", "value": ["/app/server", "--port=8080"]}])],
    ENV: ["kubectl create secret generic orders-db -n shop --from-literal=password=lab-only-pass",
          "kubectl patch configmap orders-config -n shop --type=merge -p '{\"data\":{\"DB_HOST\":\"postgres.shop.svc.cluster.local\"}}'"],
    LIVE: [jpatch("catalog", "shop", [{"op": "replace", "path": "/spec/template/spec/containers/0/livenessProbe/httpGet/path", "value": "/healthz"},
                                      {"op": "add", "path": "/spec/template/spec/containers/0/startupProbe",
                                       "value": {"httpGet": {"path": "/healthz", "port": "http"}, "periodSeconds": 5, "failureThreshold": 10}}])],
    READY: [jpatch("payments", "shop", [{"op": "replace", "path": "/spec/template/spec/containers/0/readinessProbe/httpGet", "value": {"path": "/readyz", "port": "web"}}])],
    PULL: ["kubectl delete secret regcreds -n shop",
           "kubectl create secret docker-registry regcreds -n shop --docker-server=registry.fixitlab.local --docker-username=ci-puller --docker-password=reg-token-v2",
           "kubectl set image deployment/web web=registry.fixitlab.local/shop/web:2.3.0 -n shop"],
    PEND: ["kubectl label node worker-2 disktype=ssd",
           "kubectl set resources deployment report-gen -n shop --requests=cpu=400m,memory=512Mi"],
    PVC: ["kubectl delete pvc ledger-data -n shop", PVC_FIX],
    SVC: ["kubectl patch service inventory -n shop --type=merge -p '{\"spec\":{\"selector\":{\"app\":\"inventory\"},\"ports\":[{\"name\":\"http\",\"port\":80,\"targetPort\":\"http\"}]}}'"],
    NETPOL: [NETPOL_FIX],
    ING: ["kubectl patch ingress shop -n shop --type=json -p='[{\"op\":\"replace\",\"path\":\"/spec/rules/0/http/paths/0/pathType\",\"value\":\"Prefix\"}]'",
          "kubectl patch ingress shop-admin -n shop --type=json -p='[{\"op\":\"replace\",\"path\":\"/spec/ingressClassName\",\"value\":\"nginx\"},"
          "{\"op\":\"replace\",\"path\":\"/spec/rules/0/http/paths/0/backend/service/port\",\"value\":{\"name\":\"http\"}}]'"],
    RBAC: ["kubectl patch rolebinding reloader-binding -n shop --type=merge -p '{\"subjects\":[{\"kind\":\"ServiceAccount\",\"name\":\"reloader\",\"namespace\":\"shop\"}]}'",
           "kubectl patch role configmap-reader -n shop --type=merge -p '{\"rules\":[{\"apiGroups\":[\"\"],\"resources\":[\"configmaps\"],\"verbs\":[\"get\",\"list\",\"watch\"]}]}'"],
    MOUNT: ["kubectl patch configmap site-config -n shop --type=merge -p '{\"data\":{\"site.conf\":\"server_name shop.example.com;\"}}'",
            "kubectl create secret generic site-tls -n shop --from-literal=tls.crt=lab-cert --from-literal=tls.key=lab-key",
            jpatch("site", "shop", [{"op": "replace", "path": "/spec/template/spec/containers/0/volumeMounts/0/mountPath", "value": "/etc/site"}])],
    OOM: ["kubectl set resources deployment thumbnailer -n shop --requests=memory=256Mi --limits=memory=512Mi"],
    ROLL: ["kubectl describe deployment checkout -n shop", "kubectl rollout undo deployment/checkout -n shop"],
    DRAIN: ["kubectl scale deployment/cache -n shop --replicas=3", "kubectl drain worker-2 --ignore-daemonsets --delete-emptydir-data",
            "kubectl uncordon worker-2"],
    NOTREADY: ["ssh worker-3 systemctl start containerd", "ssh worker-3 systemctl restart kubelet"],
}
# A second, different way to repair some labs.
FIX_ALT = {
    ENV: ["kubectl create secret generic orders-db -n shop --from-literal=password=lab-only-pass",
          jpatch("orders", "shop", [{"op": "replace", "path": "/spec/template/spec/containers/0/env/0/valueFrom/configMapKeyRef/key", "value": "DB_HOSTNAME"}]),
          "kubectl patch configmap orders-config -n shop --type=merge -p '{\"data\":{\"DB_HOSTNAME\":\"postgres\"}}'"],
    PULL: ["kubectl delete secret regcreds -n shop",
           "kubectl create secret docker-registry regcreds -n shop --docker-server=registry.fixitlab.local --docker-username=ci-puller --docker-password=reg-token-v2",
           "kubectl rollout undo deployment/web -n shop"],
    ROLL: ["kubectl rollout status deployment/checkout -n shop || true",
           jpatch("checkout", "shop", [{"op": "replace", "path": "/spec/template/spec/containers/0/readinessProbe/httpGet/path", "value": "/readyz"},
                                       {"op": "replace", "path": "/spec/template/spec/containers/0/livenessProbe/httpGet/path", "value": "/livez"}])],
    PEND: ["kubectl label node worker-2 disktype=ssd --overwrite",
           "kubectl patch deployment report-gen -n shop --type=json -p='[{\"op\":\"replace\",\"path\":\"/spec/template/spec/containers/0/resources/requests\",\"value\":{\"cpu\":\"300m\",\"memory\":\"256Mi\"}}]'"],
}
# Collateral damage on top of a correct fix: the lab must then fail with a constraint message.
BREAK = {
    CMD: ["kubectl set image deployment/api api=registry.fixitlab.local/shop/api:2.2.9 -n shop"],
    ENV: [jpatch("orders", "shop", [{"op": "replace", "path": "/spec/template/spec/containers/0/env/1", "value": {"name": "DB_PASSWORD", "value": "plain-text"}}])],
    LIVE: [jpatch("catalog", "shop", [{"op": "remove", "path": "/spec/template/spec/containers/0/livenessProbe"},
                                      {"op": "remove", "path": "/spec/template/spec/containers/0/startupProbe"}])],
    READY: [jpatch("payments", "shop", [{"op": "remove", "path": "/spec/template/spec/containers/0/readinessProbe"}])],
    PULL: ["kubectl set image deployment/web web=docker.io/library/nginx:1.25 -n shop"],
    PEND: ["kubectl taint nodes worker-3 dedicated=batch:NoSchedule-"],
    PVC: ["kubectl delete pv ledger-archive"],
    SVC: ["kubectl label pod -n shop -l app=inventory debug=on"],
    NETPOL: ["kubectl delete networkpolicy db-allow-api -n shop"],
    ING: ["kubectl patch ingress shop -n shop --type=json -p='[{\"op\":\"replace\",\"path\":\"/spec/ingressClassName\",\"value\":\"nginx-internal\"}]'"],
    RBAC: ["kubectl create clusterrolebinding reloader-admin --clusterrole=cluster-admin --serviceaccount=shop:reloader"],
    MOUNT: [jpatch("site", "shop", [{"op": "replace", "path": "/spec/template/spec/volumes/1", "value": {"name": "tls", "emptyDir": {}}}])],
    OOM: ["kubectl patch resourcequota compute -n shop --type=merge -p '{\"spec\":{\"hard\":{\"limits.memory\":\"8Gi\"}}}'"],
    ROLL: ["kubectl patch deployment checkout -n shop --type=merge -p '{\"spec\":{\"strategy\":{\"type\":\"Recreate\",\"rollingUpdate\":null}}}'"],
    DRAIN: ["kubectl patch pdb cache-pdb -n shop --type=merge -p '{\"spec\":{\"minAvailable\":1}}'"],
    NOTREADY: ["kubectl cordon worker-1"],
}


@override_settings(CACHES=LOCMEM_CACHE)
class K8sLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ke.get_state(sid, slug)
        return sid

    def run_cmds(self, sid, cmds, expect_ok=True):
        for line in cmds:
            res = ke.run_command(sid, line)
            if expect_ok:
                self.assertEqual(res["exit_code"], 0, f"{line!r} failed: {res['output']}")

    def tasks(self, sid, slug):
        return ke.lab_task_results(sid, slug)

    def done(self, sid, slug):
        return [t["done"] for t in self.tasks(sid, slug)]

    def validate(self, sid, slug):
        return ke.validate_k8s_lab(sid, slug)

    # (a) untouched
    def test_untouched_fails_with_reason(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.validate(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                tasks = self.tasks(sid, slug)
                self.assertGreaterEqual(len(tasks), 3)
                self.assertFalse(tasks[-1]["done"], "the last task must not be vacuously true at the start")
                self.assertFalse(tasks[0]["done"], tasks[0])

    # (b) documented fix passes, with every task done
    def test_documented_fix_passes(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_cmds(sid, FIX[slug])
                ok, why = self.validate(sid, slug)
                self.assertTrue(ok, f"{slug}: {why} :: {[t for t in self.tasks(sid, slug) if not t['done']]}")
                self.assertTrue(all(self.done(sid, slug)))

    def test_alternative_fixes_pass(self):
        for slug, cmds in FIX_ALT.items():
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_cmds(sid, cmds)
                ok, why = self.validate(sid, slug)
                self.assertTrue(ok, f"{slug}: {why} :: {[t for t in self.tasks(sid, slug) if not t['done']]}")

    # (c) partial fixes do not pass; each task flips on its own step
    def test_partial_fixes_do_not_pass(self):
        for slug in SLUGS:
            steps = FIX[slug]
            if len(steps) < 2:
                continue
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_cmds(sid, steps[:-1])
                self.assertFalse(self.validate(sid, slug)[0])

    def test_tasks_flip_in_order(self):
        sid = self.start(ENV)
        self.assertEqual(self.done(sid, ENV), [False, False, False, False])
        self.run_cmds(sid, ["kubectl create secret generic orders-db -n shop --from-literal=password=lab-only-pass"])
        self.assertEqual(self.done(sid, ENV), [False, True, False, False])
        self.run_cmds(sid, [jpatch("orders", "shop", [{"op": "replace", "path": "/spec/template/spec/containers/0/env/0/valueFrom/configMapKeyRef/key", "value": "DB_HOSTNAME"}])])
        self.assertEqual(self.done(sid, ENV), [True, True, False, False])
        self.run_cmds(sid, ["kubectl patch configmap orders-config -n shop --type=merge -p '{\"data\":{\"DB_HOSTNAME\":\"postgres.shop\"}}'"])
        self.assertEqual(self.done(sid, ENV), [True, True, True, True])
        # the layered failure is visible: with the wrong host the app crashes and says why
        sid = self.start(ENV)
        self.run_cmds(sid, ["kubectl create secret generic orders-db -n shop --from-literal=password=x",
                            jpatch("orders", "shop", [{"op": "replace", "path": "/spec/template/spec/containers/0/env/0/valueFrom/configMapKeyRef/key", "value": "DB_HOSTNAME"}])])
        out = ke.run_command(sid, "kubectl logs deploy/orders -n shop")["output"]
        self.assertIn("no such host", out)

    def test_pull_lab_layers(self):
        sid = self.start(PULL)
        out = ke.run_command(sid, "kubectl describe pod -n shop -l app=web")["output"]
        self.assertIn("401 Unauthorized", out)
        self.run_cmds(sid, ["kubectl delete secret regcreds -n shop",
                            "kubectl create secret docker-registry regcreds -n shop --docker-server=registry.fixitlab.local --docker-username=ci-puller --docker-password=reg-token-v2"])
        self.assertEqual(self.done(sid, PULL)[:2], [True, False])
        out = ke.run_command(sid, "kubectl describe pod -n shop -l app=web")["output"]
        self.assertIn("not found", out)
        # the old password is rejected
        sid = self.start(PULL)
        self.run_cmds(sid, ["kubectl delete secret regcreds -n shop",
                            "kubectl create secret docker-registry regcreds -n shop --docker-server=registry.fixitlab.local --docker-username=ci-puller --docker-password=reg-token-v1"])
        self.assertFalse(self.done(sid, PULL)[0])

    # (d) refused shortcuts
    def test_one_click_shortcuts_refused_when_graded(self):
        for slug in (PVC, ROLL, DRAIN, NOTREADY):
            sid = self.start(slug)
            for action, payload in (("bind_pvc", {"name": "ledger-data", "namespace": "shop"}),
                                    ("patch_resource", {"kind": "deployment", "name": "checkout", "namespace": "shop", "patch": {"replicas": 4}}),
                                    ("apply_secret", {"name": "x", "keys": ["a"], "namespace": "shop"}),
                                    ("create_deployment", {"name": "fake", "namespace": "shop"}),
                                    ("apply_configmap", {"name": "x", "data": {"a": "b"}, "namespace": "shop"}),
                                    ("create_pvc", {"name": "x", "namespace": "shop"}), ("helm_install", {"name": "x"}),
                                    ("create_service", {"name": "x"}), ("apply_encryption_config", {"providers": ["aescbc"]})):
                res = ke.apply_action(sid, action, payload)
                self.assertFalse(res.get("ok"), f"{slug}: {action} must be refused in a graded lab")
                self.assertIn("graded", res.get("error", ""))
            self.assertFalse(self.validate(sid, slug)[0])

    def test_scale_to_zero_or_deleting_pods_is_not_a_fix(self):
        sid = self.start(CMD)
        ke.apply_action(sid, "scale_deployment", {"name": "api", "namespace": "shop", "replicas": 0})
        self.assertFalse(self.validate(sid, CMD)[0])
        ke.apply_action(sid, "scale_deployment", {"name": "api", "namespace": "shop", "replicas": 3})
        pods = [p["name"] for p in ke.get_state(sid, CMD)["cluster"]["pods"] if p["name"].startswith("api-")]
        for p in pods:
            ke.apply_action(sid, "delete_pod", {"name": p, "namespace": "shop"})
        ke.apply_action(sid, "restart_deployment", {"name": "api", "namespace": "shop"})
        self.assertFalse(self.validate(sid, CMD)[0])
        done = {t["id"]: t["done"] for t in self.tasks(sid, CMD)}
        self.assertFalse(done["command"])
        self.assertFalse(done["rollout"])

    # (e) collateral damage fails a constraint, with a reason
    def test_collateral_damage_fails_constraint(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_cmds(sid, FIX[slug])
                self.assertTrue(self.validate(sid, slug)[0])
                self.run_cmds(sid, BREAK[slug])
                ok, why = self.validate(sid, slug)
                self.assertFalse(ok, f"{slug}: collateral damage was not caught")
                self.assertTrue(why)

    # (f) no other lab's fix passes this lab
    def test_no_other_labs_fix_passes(self):
        for target in SLUGS:
            for donor in SLUGS:
                if donor == target:
                    continue
                with self.subTest(target=target, donor=donor):
                    sid = self.start(target)
                    self.run_cmds(sid, FIX[donor], expect_ok=False)
                    self.assertFalse(self.validate(sid, target)[0], f"{donor}'s fix must not pass {target}")

    # (g) kubectl is honest about what it cannot do
    def test_unsupported_commands_fail_honestly(self):
        sid = self.start(CMD)
        for line, needle in (("kubectl top pods", "Metrics API not available"), ("kubectl edit deployment api -n shop", "interactive editor"),
                             ("kubectl port-forward svc/api 8080:8080 -n shop", "tunnel"), ("kubectl debug node/worker-1", "not available"),
                             ("kubectl proxy", "not available"), ("kubectl get pods --bogus", "unknown flag"),
                             ("kubectl get widgets", "doesn't have a resource type"), ("kubectl frobnicate", "unknown command"),
                             ("kubectl run -it tmp --image=busybox", "interactive"), ("vi api.yaml", "Manifest editor")):
            res = ke.run_command(sid, line)
            self.assertNotEqual(res["exit_code"], 0, line)
            self.assertIn(needle, res["output"], line)

    def test_api_validation_matches_kubernetes(self):
        sid = self.start(PVC)
        out = ke.run_command(sid, "kubectl patch pvc ledger-data -n shop --type=merge -p '{\"spec\":{\"storageClassName\":\"fast-ssd\"}}'")["output"]
        self.assertIn("spec is immutable after creation", out)
        sid = self.start(ING)
        bad = "kubectl apply -f - <<EOF\napiVersion: networking.k8s.io/v1\nkind: Ingress\nmetadata: {name: x, namespace: shop}\nspec:\n  rules:\n  - host: a.example.com\n    http:\n      paths:\n      - {path: /, backend: {service: {name: web, port: {number: 80}}}}\nEOF"
        out = ke.run_command(sid, bad)["output"]
        self.assertIn("pathType must be specified", out)
        out = ke.run_command(sid, "kubectl apply -f - <<EOF\napiVersion: apps/v1\nkind: Deployment\nmetadata: {name: x, namespace: shop}\nspec:\n  replicas: 1\n"
                                  "  template:\n    metadata: {labels: {a: b}}\n    spec:\n      containers: [{name: c, image: nginx}]\nEOF")["output"]
        self.assertIn("spec.selector: Required value", out)
        out = ke.run_command(sid, "kubectl apply -f - <<EOF\nkind: [unterminated\nEOF")["output"]
        self.assertIn("error", out)

    def test_drain_refuses_without_flags_and_respects_pdb(self):
        sid = self.start(DRAIN)
        out = ke.run_command(sid, "kubectl drain worker-2")["output"]
        self.assertIn("cannot delete DaemonSet-managed Pods", out)
        self.assertIn("cannot delete Pods with local storage", out)
        out = ke.run_command(sid, "kubectl drain worker-2 --ignore-daemonsets --delete-emptydir-data")["output"]
        self.assertIn("disruption budget", out)
        self.assertFalse(self.validate(sid, DRAIN)[0])
        # evicting the cache by deleting its pods breaks the budget history and fails the lab
        sid = self.start(DRAIN)
        self.run_cmds(sid, ["kubectl scale deployment/cache -n shop --replicas=3", "kubectl drain worker-2 --ignore-daemonsets --delete-emptydir-data"])
        self.assertEqual(self.done(sid, DRAIN)[:2], [True, True])
        self.assertFalse(self.done(sid, DRAIN)[2])

    def test_notready_node_cannot_start_kubelet_before_runtime(self):
        sid = self.start(NOTREADY)
        res = ke.run_command(sid, "ssh worker-3 systemctl restart kubelet")
        self.assertNotEqual(res["exit_code"], 0)
        self.assertFalse(self.done(sid, NOTREADY)[1])
        out = ke.run_command(sid, "kubectl get pods -n shop")["output"]
        self.assertIn("Terminating", out)
        self.run_cmds(sid, FIX[NOTREADY])
        out = ke.run_command(sid, "kubectl get pods -A")["output"]
        self.assertNotIn("Terminating", out)

    def test_connectivity_is_computed_not_scripted(self):
        sid = self.start(NETPOL)
        out = ke.run_command(sid, "kubectl exec -n shop deploy/web -- nslookup api.shop")["output"]
        self.assertIn("timed out", out)
        self.run_cmds(sid, [NETPOL_FIX])
        out = ke.run_command(sid, "kubectl exec -n shop deploy/web -- curl -s http://api.shop:8080/healthz")["output"]
        self.assertEqual(out.strip(), "ok")
        out = ke.run_command(sid, "kubectl exec -n shop deploy/web -- curl -s -m 3 http://db.shop:5432/")
        self.assertNotEqual(out["exit_code"], 0)

    def test_rbac_can_i_follows_the_objects(self):
        sid = self.start(RBAC)
        sa = "--as=system:serviceaccount:shop:reloader -n shop"
        self.assertEqual(ke.run_command(sid, f"kubectl auth can-i list configmaps {sa}")["output"], "no")
        self.run_cmds(sid, FIX[RBAC])
        self.assertEqual(ke.run_command(sid, f"kubectl auth can-i list configmaps {sa}")["output"], "yes")
        self.assertEqual(ke.run_command(sid, f"kubectl auth can-i get secrets {sa}")["output"], "no")
        out = ke.run_command(sid, f"kubectl get secrets {sa}")["output"]
        self.assertIn("Forbidden", out)

    def test_pending_scheduler_message_names_the_reasons(self):
        sid = self.start(PEND)
        out = ke.run_command(sid, "kubectl describe pod -n shop -l app=report-gen")["output"]
        self.assertIn("didn't match Pod's node affinity/selector", out)
        self.assertIn("untolerated taint {dedicated: batch}", out)
        self.run_cmds(sid, [FIX[PEND][0]])
        out = ke.run_command(sid, "kubectl describe pod -n shop -l app=report-gen")["output"]
        self.assertIn("Insufficient cpu", out)

    # (h) every engine action a fix uses has a caller in the front end
    def test_fix_actions_have_frontend_callers(self):
        src = "\n".join(p.read_text(errors="ignore") for p in (FRONTEND / "components" / "k8s").glob("*.jsx")) + (FRONTEND / "api" / "k8s.js").read_text()
        for action in ("kubectl", "apply_manifest", "get_manifest", "save_manifest", "read_manifest", "scale_deployment", "delete_pod",
                       "restart_deployment", "cordon_node", "uncordon_node", "drain_node", "rollout_undo", "delete_resource"):
            self.assertIn(action, src, f"engine action {action} has no caller in the console")

    # (i) lab registry sanity
    def test_registry_has_every_slug_with_tasks_and_limitations(self):
        for slug in SLUGS:
            lab = kl.LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3)
            self.assertTrue(lab["constraints"])
            self.assertTrue(lab["limitations"])
            ids = [t[0] for t in lab["tasks"]]
            self.assertEqual(len(ids), len(set(ids)))

    def test_state_view_hides_the_object_store(self):
        sid = self.start(CMD)
        view = ke.get_state(sid, CMD)
        self.assertTrue(view["graded"])
        for hidden in ("objs", "registry", "k_events", "baseline", "files"):
            self.assertNotIn(hidden, view["cluster"])
        self.assertIn("lab", view)

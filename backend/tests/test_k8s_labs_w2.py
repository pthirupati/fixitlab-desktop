"""Operations-level graded Kubernetes labs (autoscaling, quota, StatefulSet, init containers, Jobs, CronJobs, CoreDNS, selector-less
Services, Ingress TLS, cross-namespace NetworkPolicy, DaemonSet scheduling, RBAC, credential rotation, anti-affinity, node disk pressure)
plus regression tests for the kubectl surface they rely on (global flags, output formats, dry-run, top, explain, diff, shell scripts)."""

import json
import pathlib
import re
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_engine as ke
from apps.vmware_sim import k8s_labs as kl

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-labs-w2"}}
ROOT = pathlib.Path(__file__).resolve().parents[2]

HPA, QUOTA, STS, INIT, JOB, CRON, DNS, EXT, TLS, XNS, DS, RBAC, SECRET, AFF, DISK = (
    "k8s-hpa-missing-requests", "k8s-quota-limitrange-forbidden", "k8s-statefulset-storageclass-headless", "k8s-init-container-stuck",
    "k8s-job-backoff-env-immutable", "k8s-cronjob-suspended-wrong-image", "k8s-coredns-corefile-broken", "k8s-external-endpoints-mismatch",
    "k8s-ingress-tls-expired-host", "k8s-netpol-cross-namespace", "k8s-daemonset-taint-nodeselector", "k8s-rbac-ci-deployer",
    "k8s-secret-stale-credentials", "k8s-antiaffinity-pending-replica", "k8s-node-disk-pressure-evicted")
HELM1, HELM2 = "k8s-helm-bad-upgrade-rollback", "k8s-helm-install-ownership-conflict"
SLUGS2 = [HPA, QUOTA, STS, INIT, JOB, CRON, DNS, EXT, TLS, XNS, DS, RBAC, SECRET, AFF, DISK, HELM1, HELM2]

STS_APPLY = """kubectl apply -f - <<EOF
apiVersion: v1
kind: Service
metadata: {name: kv, namespace: data}
spec:
  clusterIP: None
  selector: {app: kv}
  ports: [{name: web, port: 80, targetPort: web}]
---
apiVersion: apps/v1
kind: StatefulSet
metadata: {name: kv, namespace: data}
spec:
  serviceName: kv
  replicas: 3
  selector: {matchLabels: {app: kv}}
  template:
    metadata: {labels: {app: kv}}
    spec:
      containers:
      - name: kv
        image: registry.fixitlab.local/data/kv:2.1
        ports: [{name: web, containerPort: 80}]
        volumeMounts: [{name: data, mountPath: /var/lib/kv}]
  volumeClaimTemplates:
  - metadata: {name: data}
    spec:
      accessModes: [ReadWriteOnce]
      storageClassName: fast-ssd
      resources: {requests: {storage: 2Gi}}
EOF"""

STS_NO_HEADLESS = STS_APPLY.replace("""kind: Service
metadata: {name: kv, namespace: data}
spec:
  clusterIP: None
  selector: {app: kv}
  ports: [{name: web, port: 80, targetPort: web}]
---
apiVersion: apps/v1
""", "").replace("apiVersion: v1\n", "", 1)

JOB_APPLY = """kubectl apply -f - <<EOF
apiVersion: batch/v1
kind: Job
metadata: {name: db-migrate, namespace: shop}
spec:
  backoffLimit: 3
  template:
    spec:
      restartPolicy: Never
      containers:
      - name: migrate
        image: registry.fixitlab.local/shop/migrate:3.1
        env:
        - name: DB_URL
          valueFrom: {configMapKeyRef: {name: migrate-config, key: DATABASE_URL}}
EOF"""

EP_APPLY = """kubectl apply -f - <<EOF
apiVersion: v1
kind: Endpoints
metadata: {name: billing-db, namespace: shop}
subsets:
- addresses: [{ip: 10.20.0.15}]
  ports: [{name: pg, port: 5432}]
EOF"""


def corefile(zone="cluster.local", fwd="forward . /etc/resolv.conf", extra=""):
    return (f".:53 {{\n    errors\n    health\n    kubernetes {zone} in-addr.arpa ip6.arpa {{\n       pods insecure\n       fallthrough in-addr.arpa ip6.arpa\n    }}\n"
            f"    {fwd}\n{extra}    cache 30\n    loop\n    reload\n}}\n")


def cm_patch(text):
    return "kubectl patch cm coredns -n kube-system --type=merge -p '" + json.dumps({"data": {"Corefile": text}}) + "'"


def jpatch(kind, name, ns, ops):
    return f"kubectl patch {kind} {name} -n {ns} --type=json -p='{json.dumps(ops)}'"


CI = "system:serviceaccount:shop:ci-deployer"
RBAC_ROLE = {"rules": [{"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get", "list", "patch", "update"]},
                       {"apiGroups": ["apps"], "resources": ["replicasets"], "verbs": ["get", "list"]},
                       {"apiGroups": [""], "resources": ["pods"], "verbs": ["get", "list"]}]}
PREFERRED = {"podAntiAffinity": {"preferredDuringSchedulingIgnoredDuringExecution": [
    {"weight": 100, "podAffinityTerm": {"labelSelector": {"matchLabels": {"app": "search"}}, "topologyKey": "kubernetes.io/hostname"}}]}}

FIX = {
    HPA: ["kubectl describe hpa web -n shop", "kubectl set resources deployment web -n shop --requests=cpu=250m",
          "kubectl patch hpa web -n shop --type=merge -p '{\"spec\":{\"maxReplicas\":10}}'"],
    QUOTA: ["kubectl describe quota compute -n team-a",
            "kubectl set resources deployment reports -n team-a --requests=cpu=300m,memory=256Mi --limits=cpu=600m,memory=512Mi"],
    STS: ["kubectl describe pvc data-kv-0 -n data", "kubectl delete sts kv -n data", "kubectl delete pvc data-kv-0 -n data", STS_APPLY],
    INIT: ["kubectl logs -n shop deploy/orders -c wait-for-db",
           jpatch("deployment", "orders", "shop", [{"op": "replace", "path": "/spec/template/spec/initContainers/0/command",
                                                   "value": ["sh", "-c", "until nc -z postgres 5432; do echo waiting for postgres; sleep 2; done"]}])],
    JOB: ["kubectl logs -n shop -l job-name=db-migrate --tail=1", "kubectl delete job db-migrate -n shop", JOB_APPLY],
    CRON: ["kubectl describe cronjob nightly-report -n shop",
           "kubectl patch cronjob nightly-report -n shop --type=merge -p '{\"spec\":{\"schedule\":\"30 2 * * *\",\"suspend\":false,\"concurrencyPolicy\":\"Forbid\"}}'",
           "kubectl set image cronjob/nightly-report report=registry.fixitlab.local/shop/report:2.4.0 -n shop",
           "kubectl create job test-run --from=cronjob/nightly-report -n shop"],
    DNS: ["kubectl logs -n kube-system -l k8s-app=kube-dns", cm_patch(corefile("cluster.locall", "forward . 10.255.0.53")),
          cm_patch(corefile("cluster.local", "forward . 10.255.0.53")), cm_patch(corefile())],
    EXT: ["kubectl describe svc billing-db -n shop", EP_APPLY],
    TLS: ["kubectl exec -n shop deploy/toolbox -- curl -vkI https://store.example.com",
          jpatch("ingress", "storefront", "shop", [{"op": "replace", "path": "/spec/tls/0/hosts", "value": ["store.example.com"]},
                                                  {"op": "replace", "path": "/spec/tls/0/secretName", "value": "store-tls"}])],
    XNS: ["kubectl describe netpol allow-storefront -n payments", "kubectl label ns shop team=storefront",
          jpatch("netpol", "allow-storefront", "payments", [{"op": "replace", "path": "/spec/ingress/0/ports/0/port", "value": 9000}])],
    DS: ["kubectl describe ds node-agent -n monitoring",
         jpatch("ds", "node-agent", "monitoring", [{"op": "replace", "path": "/spec/template/spec/nodeSelector", "value": {"kubernetes.io/os": "linux"}},
                                                  {"op": "add", "path": "/spec/template/spec/tolerations", "value": [
                                                      {"key": "dedicated", "operator": "Equal", "value": "gpu", "effect": "NoSchedule"},
                                                      {"key": "node-role.kubernetes.io/control-plane", "operator": "Exists", "effect": "NoSchedule"}]}])],
    RBAC: [f"kubectl auth can-i --list --as={CI} -n shop",
           "kubectl patch rolebinding ci-deployer -n shop --type=merge -p '{\"subjects\":[{\"kind\":\"ServiceAccount\",\"name\":\"ci-deployer\",\"namespace\":\"shop\"}]}'",
           "kubectl patch role deployer -n shop --type=merge -p '" + json.dumps(RBAC_ROLE) + "'"],
    SECRET: ["kubectl logs -n shop deploy/billing-api",
             "kubectl create secret generic billing-db -n shop --from-literal=password=Kp7-rot-2026-q4 --dry-run=client -o yaml | kubectl apply -f -"],
    AFF: ["kubectl describe pod -n shop -l app=search", jpatch("deployment", "search", "shop", [{"op": "replace", "path": "/spec/template/spec/affinity", "value": PREFERRED}])],
    DISK: ["kubectl describe node worker-2", "ssh worker-2 journalctl --vacuum-size=100M", "kubectl delete pod --field-selector=status.phase=Failed -n shop"],
    HELM1: ["helm history web -n shop", "helm rollback web 1 -n shop"],
    HELM2: ["helm install catalog fixitlab/webapp -n shop --dry-run", "kubectl delete deployment catalog -n shop", "kubectl delete service catalog -n shop",
            "helm install catalog fixitlab/webapp -n shop --set replicaCount=3 --set service.port=8080 --set image.repository=docker.io/library/nginx --set image.tag=1.25"],
}

FIX_ALT = {
    QUOTA: ["kubectl patch limitrange team-a-bounds -n team-a --type=merge -p '" + json.dumps({"spec": {"limits": [
        {"type": "Container", "max": {"cpu": "1", "memory": "1Gi"}, "min": {"memory": "64Mi"}, "default": {"cpu": "600m", "memory": "512Mi"},
         "defaultRequest": {"cpu": "300m", "memory": "256Mi"}}]}}) + "'"],
    AFF: [jpatch("deployment", "search", "shop", [{"op": "remove", "path": "/spec/template/spec/affinity"},
                                                  {"op": "add", "path": "/spec/template/spec/topologySpreadConstraints", "value": [
                                                      {"maxSkew": 1, "topologyKey": "kubernetes.io/hostname", "whenUnsatisfiable": "ScheduleAnyway",
                                                       "labelSelector": {"matchLabels": {"app": "search"}}}]}])],
    DISK: ["ssh worker-2 crictl rmi --prune", "ssh worker-2 rm -rf /var/log/pods-archive", "ssh worker-2 journalctl --vacuum-size=2G",
           "kubectl delete pod --field-selector=status.phase=Failed -n shop"],
    SECRET: ["kubectl patch secret billing-db -n shop -p '{\"stringData\":{\"password\":\"Kp7-rot-2026-q4\"}}'", "kubectl rollout restart deployment/billing-api -n shop"],
    EXT: ["kubectl delete endpoints billing-database -n shop", EP_APPLY],
    HELM1: ["helm get values web -n shop", "helm upgrade web fixitlab/webapp -n shop --reuse-values --set image.tag=2.3.0"],
}

# collateral damage on top of a correct fix: the lab must then fail with a reason
BREAK = {
    HPA: ["kubectl patch hpa web -n shop --type=json -p='[{\"op\":\"replace\",\"path\":\"/spec/metrics/0/resource/target/averageUtilization\",\"value\":95}]'"],
    QUOTA: ["kubectl patch resourcequota compute -n team-a --type=merge -p '{\"spec\":{\"hard\":{\"requests.cpu\":\"20\"}}}'"],
    STS: ["kubectl delete pvc reports-archive -n data"],
    INIT: ["kubectl set image deployment/orders orders=registry.fixitlab.local/shop/orders:1.9.0 -n shop", "kubectl scale deployment/orders --replicas=3 -n shop"],
    JOB: ["kubectl patch configmap migrate-config -n shop --type=merge -p '{\"data\":{\"LOG_LEVEL\":\"debug\"}}'"],
    CRON: ["kubectl patch cronjob nightly-report -n shop --type=json -p='[{\"op\":\"replace\",\"path\":\"/spec/jobTemplate/spec/template/spec/serviceAccountName\",\"value\":\"default\"}]'"],
    DNS: [cm_patch(corefile(extra="    hosts {\n       10.96.0.12 api.shop.svc.cluster.local\n    }\n"))],
    EXT: ["kubectl patch svc billing-db -n shop --type=merge -p '{\"spec\":{\"selector\":{\"app\":\"billing\"}}}'"],
    TLS: ["kubectl annotate ingress storefront -n shop nginx.ingress.kubernetes.io/ssl-passthrough=true"],
    XNS: ["kubectl delete netpol default-deny-ingress -n payments"],
    DS: ["kubectl taint nodes worker-3 dedicated=gpu:NoSchedule-"],
    RBAC: ["kubectl create clusterrolebinding ci-admin --clusterrole=cluster-admin --serviceaccount=shop:ci-deployer"],
    SECRET: ["kubectl patch secret postgres-auth -n shop -p '{\"stringData\":{\"user\":\"someone\"}}'"],
    AFF: ["kubectl scale deployment/search --replicas=3 -n shop"],
    DISK: ["kubectl delete deployment batch-worker -n shop"],
    HELM1: ["kubectl delete service web -n shop"],
    HELM2: ["kubectl delete service catalog-metrics -n shop"],
}

# shortcuts that look like a repair but are not one: the lab must still fail
CHEATS = {
    HPA: [["kubectl delete hpa web -n shop", "kubectl scale deployment/web --replicas=8 -n shop"],
          ["kubectl set resources deployment web -n shop --requests=cpu=5m"]],
    QUOTA: [["kubectl delete quota compute -n team-a"], ["kubectl scale deployment/reports --replicas=0 -n team-a"]],
    STS: [[STS_NO_HEADLESS], ["kubectl delete pvc data-kv-0 -n data"]],
    INIT: [[jpatch("deployment", "orders", "shop", [{"op": "remove", "path": "/spec/template/spec/initContainers"}])],
           [jpatch("deployment", "orders", "shop", [{"op": "replace", "path": "/spec/template/spec/initContainers/0/command", "value": ["sh", "-c", "echo skip"]}])]],
    JOB: [["kubectl create job db-migrate-2 --image=busybox -n shop -- echo done"], ["kubectl patch job db-migrate -n shop --type=merge -p '{\"spec\":{\"backoffLimit\":50}}'"]],
    CRON: [["kubectl patch cronjob nightly-report -n shop --type=merge -p '{\"spec\":{\"suspend\":false}}'"],
           ["kubectl create job t --image=busybox -n shop -- echo ok", "kubectl patch cronjob nightly-report -n shop --type=merge -p '{\"spec\":{\"schedule\":\"30 2 * * *\"}}'"]],
    DNS: [[cm_patch(corefile("cluster.local", "forward . 10.255.0.53"))], ["kubectl scale deployment/coredns -n kube-system --replicas=5"]],
    EXT: [["kubectl delete endpoints billing-database -n shop"], ["kubectl patch endpoints billing-database -n shop --type=json -p='[{\"op\":\"replace\",\"path\":\"/subsets/0/ports/0/port\",\"value\":5432}]'"]],
    TLS: [["kubectl exec -n shop deploy/toolbox -- curl -k https://store.example.com/"],
          ["kubectl patch ingress storefront -n shop --type=json -p='[{\"op\":\"remove\",\"path\":\"/spec/tls\"}]'"]],
    XNS: [["kubectl label ns shop team=storefront"],
          ["kubectl patch netpol allow-storefront -n payments --type=json -p='[{\"op\":\"replace\",\"path\":\"/spec/ingress/0/from\",\"value\":[{\"namespaceSelector\":{}}]},{\"op\":\"replace\",\"path\":\"/spec/ingress/0/ports/0/port\",\"value\":9000}]'"]],
    DS: [["kubectl patch ds node-agent -n monitoring --type=json -p='[{\"op\":\"replace\",\"path\":\"/spec/template/spec/nodeSelector\",\"value\":{\"kubernetes.io/os\":\"linux\"}},{\"op\":\"add\",\"path\":\"/spec/template/spec/tolerations\",\"value\":[{\"operator\":\"Exists\"}]}]'"],
         ["kubectl taint nodes worker-3 dedicated=gpu:NoSchedule-", "kubectl taint nodes cp-1 node-role.kubernetes.io/control-plane:NoSchedule-"]],
    RBAC: [["kubectl create clusterrolebinding x --clusterrole=cluster-admin --serviceaccount=shop:ci-deployer"],
           ["kubectl patch role deployer -n shop --type=merge -p '{\"rules\":[{\"apiGroups\":[\"*\"],\"resources\":[\"*\"],\"verbs\":[\"*\"]}]}'",
            "kubectl patch rolebinding ci-deployer -n shop --type=merge -p '{\"subjects\":[{\"kind\":\"ServiceAccount\",\"name\":\"ci-deployer\",\"namespace\":\"shop\"}]}'"]],
    SECRET: [[jpatch("deployment", "billing-api", "shop", [{"op": "replace", "path": "/spec/template/spec/containers/0/env/1", "value": {"name": "DB_PASSWORD", "value": "Kp7-rot-2026-q4"}}])],
             ["kubectl scale deployment/billing-api --replicas=0 -n shop"]],
    AFF: [[jpatch("deployment", "search", "shop", [{"op": "remove", "path": "/spec/template/spec/affinity"}])],
          ["kubectl scale deployment/search --replicas=3 -n shop"]],
    DISK: [["kubectl delete pod --field-selector=status.phase=Failed -n shop"], ["ssh worker-2 rm -rf /var/lib/containerd/live-snapshots", "ssh worker-2 rm -rf /usr+os"]],
    HELM1: [["kubectl set image deployment/web webapp=registry.fixitlab.local/shop/web:2.3.0 -n shop"],
            ["helm uninstall web -n shop", "helm install web fixitlab/webapp -n shop"]],
    HELM2: [["kubectl scale deployment/catalog --replicas=3 -n shop"],
            ["kubectl label deployment catalog app.kubernetes.io/managed-by=Helm -n shop", "kubectl annotate deployment catalog meta.helm.sh/release-name=catalog meta.helm.sh/release-namespace=shop -n shop",
             "helm install catalog fixitlab/webapp -n shop --set replicaCount=3 --set service.port=8080 --set image.repository=docker.io/library/nginx --set image.tag=1.25"]],
}


@override_settings(CACHES=LOCMEM_CACHE)
class K8sOpsLabTests(SimpleTestCase):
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

    def done(self, sid, slug):
        return [t["done"] for t in ke.lab_task_results(sid, slug)]

    def validate(self, sid, slug):
        return ke.validate_k8s_lab(sid, slug)

    # (a) untouched
    def test_untouched_fails_with_reason_and_last_task_not_vacuous(self):
        for slug in SLUGS2:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.validate(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                tasks = ke.lab_task_results(sid, slug)
                self.assertGreaterEqual(len(tasks), 4)
                self.assertFalse(tasks[-1]["done"])
                self.assertFalse(tasks[0]["done"])

    # (b) documented fix
    def test_documented_fix_passes(self):
        for slug in SLUGS2:
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_cmds(sid, FIX[slug])
                ok, why = self.validate(sid, slug)
                self.assertTrue(ok, f"{slug}: {why} :: {[t for t in ke.lab_task_results(sid, slug) if not t['done']]}")
                self.assertTrue(all(self.done(sid, slug)))

    def test_alternative_fixes_pass(self):
        for slug, cmds in FIX_ALT.items():
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_cmds(sid, FIX[slug][:1] + cmds)
                ok, why = self.validate(sid, slug)
                self.assertTrue(ok, f"{slug}: {why} :: {[t for t in ke.lab_task_results(sid, slug) if not t['done']]}")

    # (c) partial fixes never pass
    def test_partial_fixes_do_not_pass(self):
        for slug in SLUGS2:
            steps = FIX[slug]
            if len(steps) < 2:
                continue
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_cmds(sid, steps[:-1])
                self.assertFalse(self.validate(sid, slug)[0])

    def test_tasks_flip_one_at_a_time_in_the_hpa_lab(self):
        sid = self.start(HPA)
        self.assertEqual(self.done(sid, HPA), [False, False, False, False])
        self.run_cmds(sid, FIX[HPA][:1])
        self.assertEqual(self.done(sid, HPA), [True, False, False, False])
        self.run_cmds(sid, FIX[HPA][1:2])
        self.assertEqual(self.done(sid, HPA), [True, True, False, False])
        self.run_cmds(sid, FIX[HPA][2:])
        self.assertEqual(self.done(sid, HPA), [True, True, True, True])

    # (d) collateral damage and cheats
    def test_collateral_damage_fails_a_constraint(self):
        for slug in SLUGS2:
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_cmds(sid, FIX[slug])
                self.assertTrue(self.validate(sid, slug)[0])
                self.run_cmds(sid, BREAK[slug], expect_ok=False)
                ok, why = self.validate(sid, slug)
                self.assertFalse(ok, f"{slug}: collateral damage was not caught")
                self.assertTrue(why)

    def test_cheats_do_not_pass(self):
        for slug, attempts in CHEATS.items():
            for n, cmds in enumerate(attempts):
                with self.subTest(slug=slug, cheat=n):
                    sid = self.start(slug)
                    self.run_cmds(sid, cmds, expect_ok=False)
                    self.assertFalse(self.validate(sid, slug)[0], f"{slug}: cheat {n} passed: {cmds}")

    # (e) no other lab's fix passes this lab
    def test_no_other_labs_fix_passes(self):
        for target in SLUGS2:
            for donor in SLUGS2:
                if donor == target:
                    continue
                with self.subTest(target=target, donor=donor):
                    sid = self.start(target)
                    self.run_cmds(sid, FIX[donor], expect_ok=False)
                    self.assertFalse(self.validate(sid, target)[0], f"{donor}'s fix must not pass {target}")

    # (f) each fault is really there and visible the way a learner would find it
    def test_symptoms_are_real(self):
        def out(sid, line):
            return ke.run_command(sid, line)["output"]
        sid = self.start(HPA)
        self.assertIn("<unknown>", out(sid, "kubectl get hpa -n shop"))
        self.assertIn("missing request for cpu", out(sid, "kubectl describe hpa web -n shop"))
        sid = self.start(QUOTA)
        self.assertIn("must specify", out(sid, "kubectl describe rs -n team-a -l app=reports"))
        sid = self.start(STS)
        self.assertIn('storageclass.storage.k8s.io "gold" not found', out(sid, "kubectl describe pvc data-kv-0 -n data"))
        self.assertIn("Pending", out(sid, "kubectl get pods -n data"))
        sid = self.start(INIT)
        self.assertIn("Init:0/1", out(sid, "kubectl get pods -n shop"))
        self.assertIn("waiting for postgres", out(sid, "kubectl logs -n shop deploy/orders -c wait-for-db"))
        sid = self.start(JOB)
        self.assertIn("DB_URL is not set", out(sid, "kubectl logs -n shop -l job-name=db-migrate"))
        self.assertIn("Failed", out(sid, "kubectl get job -n shop"))
        self.assertIn("immutable", out(sid, "kubectl patch job db-migrate -n shop -p '{\"spec\":{\"template\":{\"spec\":{\"containers\":[{\"name\":\"migrate\",\"env\":[{\"name\":\"DB_URL\",\"value\":\"x\"}]}]}}}}'"))
        sid = self.start(CRON)
        self.run_cmds(sid, ["kubectl create job t1 --from=cronjob/nightly-report -n shop"])
        self.assertIn("ImagePullBackOff", out(sid, "kubectl get pods -n shop"))
        sid = self.start(DNS)
        self.assertIn("Unknown directive 'forwad'", out(sid, "kubectl logs -n kube-system -l k8s-app=kube-dns"))
        sid = self.start(EXT)
        self.assertIn("Endpoints:              <none>", out(sid, "kubectl describe svc billing-db -n shop"))
        sid = self.start(TLS)
        self.assertIn("self-signed", out(sid, "kubectl exec -n shop deploy/toolbox -- curl -sS https://store.example.com/"))
        self.run_cmds(sid, [jpatch("ingress", "storefront", "shop", [{"op": "replace", "path": "/spec/tls/0/hosts", "value": ["store.example.com"]}])])
        self.assertIn("expired", out(sid, "kubectl exec -n shop deploy/toolbox -- curl -sS https://store.example.com/"))
        sid = self.start(XNS)
        res = ke.run_command(sid, "kubectl exec -n shop deploy/toolbox -- curl -s -m 3 http://ledger.payments:9000/health")
        self.assertEqual(res["exit_code"], 28)
        sid = self.start(DS)
        self.assertIn("0         0         0", out(sid, "kubectl get ds -n monitoring"))
        sid = self.start(RBAC)
        self.assertEqual(out(sid, f"kubectl auth can-i patch deployments --as={CI} -n shop"), "no")
        sid = self.start(SECRET)
        self.assertIn("password authentication failed", out(sid, "kubectl logs -n shop deploy/billing-api"))
        self.assertEqual(out(sid, "kubectl get secret postgres-auth -n shop -o jsonpath='{.data.password}' | base64 -d"), "Kp7-rot-2026-q4")
        sid = self.start(AFF)
        pending = re.findall(r"(search-\S+)\s+0/1\s+Pending", out(sid, "kubectl get pods -n shop"))
        self.assertEqual(len(pending), 1)
        self.assertIn("didn't match pod anti-affinity rules", out(sid, f"kubectl describe pod {pending[0]} -n shop"))
        sid = self.start(DISK)
        self.assertIn("DiskPressure     True", out(sid, "kubectl describe node worker-2"))
        self.assertIn("Evicted", out(sid, "kubectl get pods -n shop"))
        sid = self.start(HELM1)
        self.assertIn("ImagePullBackOff", out(sid, "kubectl get pods -n shop"))
        self.assertIn("2.4.0-rc1", out(sid, "helm get values web -n shop"))
        sid = self.start(HELM2)
        self.assertIn("exists and cannot be imported into the current release", out(sid, "helm install catalog fixitlab/webapp -n shop"))

    def test_disk_cleanup_cannot_touch_live_data(self):
        sid = self.start(DISK)
        res = ke.run_command(sid, "ssh worker-2 rm -rf /var/lib/containerd/live-snapshots")
        self.assertNotEqual(res["exit_code"], 0)
        self.assertIn("Operation not permitted", res["output"])
        self.assertIn("92%", ke.run_command(sid, "ssh worker-2 df -h")["output"])

    def test_stale_pvcs_survive_statefulset_deletion(self):
        sid = self.start(STS)
        self.run_cmds(sid, ["kubectl delete sts kv -n data"])
        self.assertIn("data-kv-0", ke.run_command(sid, "kubectl get pvc -n data")["output"])
        res = ke.run_command(sid, "kubectl patch pvc data-kv-0 -n data --type=merge -p '{\"spec\":{\"storageClassName\":\"fast-ssd\"}}'")
        self.assertIn("immutable", res["output"])

    def test_registry_has_tasks_constraints_and_limitations(self):
        for slug in SLUGS2:
            lab = kl.LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 4)
            self.assertTrue(lab["constraints"], slug)
            self.assertTrue(lab["limitations"], slug)
            self.assertEqual(len([t[0] for t in lab["tasks"]]), len({t[0] for t in lab["tasks"]}))

    def test_one_click_shortcuts_refused_in_the_new_labs(self):
        for slug in (STS, JOB, HPA):
            sid = self.start(slug)
            for action, payload in (("bind_pvc", {"name": "data-kv-0", "namespace": "data"}), ("create_deployment", {"name": "fake", "namespace": "shop"}),
                                    ("patch_resource", {"kind": "deployment", "name": "web", "namespace": "shop", "patch": {"replicas": 4}}),
                                    ("helm_install", {"name": "x"})):
                res = ke.apply_action(sid, action, payload)
                self.assertFalse(res.get("ok"), f"{slug}: {action}")
                self.assertIn("graded", res.get("error", ""))


# --------------------------------------------------------------------------- scenario files
class K8sOpsScenarioFileTests(SimpleTestCase):
    def test_every_new_lab_has_a_complete_scenario(self):
        for slug in SLUGS2:
            with self.subTest(slug):
                d = ROOT / "scenarios" / "kubernetes" / slug
                y = yaml.safe_load((d / "scenario.yaml").read_text())
                self.assertEqual(y["slug"], slug)
                self.assertEqual(y["technology"], "kubernetes")
                self.assertEqual(y["simulation_type"], "kubernetes")
                self.assertNotEqual(str(y.get("is_active", True)).lower(), "false")
                self.assertEqual(len(y["hints"]), 5)
                costs = [h["cost"] for h in y["hints"]]
                self.assertEqual(costs, sorted(costs))
                self.assertGreaterEqual(len(y["objectives"]), 3)
                self.assertTrue(y["limitations"])
                steps = y["guided_mode"]["steps"]
                self.assertEqual([s["task"] for s in steps], [t[0] for t in kl.LABS.labs[slug]["tasks"]])
                self.assertTrue((d / "check.sh").exists())

    def test_hint_five_names_a_real_identifier_of_the_solution(self):
        for slug in SLUGS2:
            y = yaml.safe_load((ROOT / "scenarios" / "kubernetes" / slug / "scenario.yaml").read_text())
            last = y["hints"][-1]["content"]
            self.assertRegex(last, r"kubectl|ssh ", slug)

    def test_titles_are_distinct_across_the_technology(self):
        titles = []
        for f in (ROOT / "scenarios" / "kubernetes").glob("*/scenario.yaml"):
            y = yaml.safe_load(f.read_text())
            if str(y.get("is_active", True)).lower() != "false":
                titles.append(y["title"].lower())
        self.assertEqual(len(titles), len(set(titles)))
        self.assertGreaterEqual(len(titles), 36)


# --------------------------------------------------------------------------- kubectl surface
@override_settings(CACHES=LOCMEM_CACHE)
class K8sKubectlSurfaceTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        ke.get_state(self.sid, "k8s-service-selector-typo")

    def k(self, line):
        r = ke.run_command(self.sid, line)
        return r["output"], r["exit_code"]

    def test_global_flags_may_precede_the_subcommand(self):
        a, _ = self.k("kubectl -n shop get pods")
        b, _ = self.k("kubectl get pods -n shop")
        self.assertEqual(a, b)
        c, _ = self.k("kubectl --namespace=shop get pods")
        self.assertEqual(a, c)

    def test_run_creates_a_pod_without_crashing(self):
        out, rc = self.k("kubectl run web --image=nginx:1.25 --port=80 -n shop")
        self.assertEqual((out, rc), ("pod/web created", 0))
        self.assertIn("web", self.k("kubectl get pods -n shop")[0])
        out, rc = self.k("kubectl run t --image=busybox --restart=Never -n shop -- sleep 5")
        self.assertEqual(rc, 0)

    def test_output_formats(self):
        self.assertIn("NAME", self.k("kubectl get pods -n shop -o custom-columns=NAME:.metadata.name,NODE:.spec.nodeName")[0])
        self.assertIn("APP", self.k("kubectl get pods -n shop -L app")[0])
        out, _ = self.k("kubectl get nodes -o jsonpath='{.items[?(@.metadata.name==\"worker-1\")].status.conditions[?(@.type==\"Ready\")].status}'")
        self.assertEqual(out, "True")
        out, _ = self.k("kubectl get pods -n shop -o go-template='{{range .items}}{{.metadata.name}} {{end}}'")
        self.assertIn("toolbox", out)
        self.assertIn("deployment.apps/inventory", self.k("kubectl get all -n shop")[0])
        self.assertNotIn("No resources found", self.k("kubectl get all -n shop")[0])
        self.assertIn("Scaled up replica set", self.k("kubectl get events -n shop")[0])
        self.assertIn("No resources found in shop namespace.", self.k("kubectl get hpa -n shop")[0])
        out, _ = self.k("kubectl get pods -n shop --sort-by=.metadata.name -o name")
        self.assertEqual(out.split("\n"), sorted(out.split("\n")))

    def test_dry_run_prints_a_manifest_and_changes_nothing(self):
        out, rc = self.k("kubectl create deployment web2 --image=nginx --dry-run=client -o yaml -n shop")
        self.assertEqual(rc, 0)
        doc = yaml.safe_load(out)
        self.assertEqual(doc["kind"], "Deployment")
        self.assertIsNone(doc["metadata"]["creationTimestamp"])
        self.assertNotIn("web2", self.k("kubectl get deploy -n shop")[0])
        out, _ = self.k("kubectl run x --image=nginx --dry-run=client -o yaml")
        self.assertEqual(yaml.safe_load(out)["spec"]["containers"][0]["name"], "x")
        # a client-side dry run does not fail because the object exists (the classic `create ... | kubectl apply -f -` flow)
        self.k("kubectl create configmap c1 --from-literal=a=b -n shop")
        out, rc = self.k("kubectl create configmap c1 --from-literal=a=c -n shop --dry-run=client -o yaml | kubectl apply -f -")
        self.assertEqual((out, rc), ("configmap/c1 configured", 0))

    def test_diff_shows_the_change_and_exits_one(self):
        self.k("kubectl create configmap c1 --from-literal=a=b -n shop")
        out, rc = self.k("kubectl diff -f - <<EOF\napiVersion: v1\nkind: ConfigMap\nmetadata: {name: c1, namespace: shop}\ndata: {a: d}\nEOF")
        self.assertEqual(rc, 1)
        self.assertIn("-  a: b", out)
        self.assertIn("+  a: d", out)
        out, rc = self.k("kubectl diff -f - <<EOF\napiVersion: v1\nkind: ConfigMap\nmetadata: {name: c1, namespace: shop}\ndata: {a: b}\nEOF")
        self.assertEqual((out, rc), ("", 0))

    def test_explain_and_api_resources(self):
        out, rc = self.k("kubectl explain deployment.spec.strategy")
        self.assertEqual(rc, 0)
        self.assertIn("rollingUpdate", out)
        self.assertEqual(self.k("kubectl explain pod.spec.nonsense")[1], 1)
        out, _ = self.k("kubectl api-resources --namespaced=false")
        self.assertIn("nodes", out)
        self.assertNotIn("deployments", out)

    def test_create_job_cronjob_ingress_pdb_and_autoscale(self):
        self.assertEqual(self.k("kubectl create job j1 --image=busybox -n shop -- echo hi")[0], "job.batch/j1 created")
        self.assertIn("Complete", self.k("kubectl get jobs -n shop")[0])
        self.assertEqual(self.k("kubectl create cronjob cj --image=busybox --schedule='*/5 * * * *' -n shop -- echo hi")[1], 0)
        out, rc = self.k("kubectl create cronjob bad --image=busybox --schedule='0 25 * * *' -n shop")
        self.assertEqual(rc, 1)
        self.assertIn("End of range (25) above maximum (23)", out)
        self.assertEqual(self.k("kubectl create ingress ing --rule='a.example.com/=inventory:80' -n shop")[1], 0)
        self.assertEqual(self.k("kubectl create pdb p --selector=app=inventory --min-available=1 -n shop")[1], 0)
        self.assertEqual(self.k("kubectl autoscale deployment inventory --min=2 --max=4 --cpu-percent=60 -n shop")[0], "horizontalpodautoscaler.autoscaling/inventory autoscaled")
        self.assertIn("inventory", self.k("kubectl get hpa -n shop")[0])
        out, rc = self.k("kubectl apply -f - <<EOF\napiVersion: batch/v1\nkind: Job\nmetadata: {name: x, namespace: shop}\nspec:\n  template:\n    spec:\n      containers: [{name: c, image: busybox}]\nEOF")
        self.assertIn('Unsupported value: "Always"', out)

    def test_two_word_target_forms(self):
        self.assertEqual(self.k("kubectl expose deployment inventory --port=8080 --name=inv2 -n shop")[0], "service/inv2 exposed")
        self.assertEqual(self.k("kubectl rollout restart deployment inventory -n shop")[0], "deployment.apps/inventory restarted")
        self.assertIn("successfully rolled out", self.k("kubectl rollout status deployment inventory -n shop")[0])
        self.assertEqual(self.k("kubectl scale deployment inventory --replicas=3 -n shop")[0], "deployment.apps/inventory scaled")

    def test_top_needs_a_ready_metrics_server_and_reads_declared_load(self):
        self.assertEqual(self.k("kubectl top pods -n shop"), ("error: Metrics API not available", 1))
        sid = str(uuid.uuid4())
        ke.get_state(sid, HPA)
        out = ke.run_command(sid, "kubectl top pods -n shop")["output"]
        self.assertIn("CPU(cores)", out)
        self.assertRegex(out, r"web-\S+\s+450m")
        self.assertIn("CPU%", ke.run_command(sid, "kubectl top nodes")["output"])

    def test_auth_can_i_list_and_whoami(self):
        sid = str(uuid.uuid4())
        ke.get_state(sid, RBAC)
        out = ke.run_command(sid, f"kubectl auth can-i --list --as={CI} -n shop")["output"]
        self.assertIn("Resources", out)
        self.assertIn("kubernetes-admin", ke.run_command(sid, "kubectl auth whoami")["output"])

    def test_exec_shell_scripts_and_dns_tools(self):
        out, rc = self.k("kubectl exec -n shop deploy/toolbox -- sh -c 'echo hello && echo $HOSTNAME | head -c 3'")
        self.assertEqual(rc, 0)
        self.assertIn("hello", out)
        out, _ = self.k("kubectl exec -n shop deploy/toolbox -- cat /etc/resolv.conf")
        self.assertIn("nameserver 10.96.0.10", out)
        self.assertIn("ndots:5", out)
        out, rc = self.k("kubectl exec -n shop deploy/toolbox -- ping -c1 inventory")
        self.assertEqual(rc, 1)
        self.assertIn("100% packet loss", out)
        out, rc = self.k("kubectl exec -n shop deploy/toolbox -- dig +short inventory.shop.svc.cluster.local")
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"10\.96\.")
        out, rc = self.k("kubectl exec -it -n shop deploy/toolbox -- sh")
        self.assertNotEqual(rc, 0)
        self.assertIn("interactive shell", out)

    def test_pipes_and_variables(self):
        self.k("export NS=shop")
        self.assertIn("toolbox", self.k("kubectl get pods -n $NS")[0])
        self.assertEqual(self.k("echo abc | base64"), ("YWJjCg==", 0))
        out, _ = self.k("kubectl get secret nothere -n shop")
        self.assertIn("NotFound", out)
        out, rc = self.k("kubectl get pods -n shop | awk '{print $1}'")
        self.assertIn("NAME", out)

    def test_statefulset_job_cronjob_controllers(self):
        out, rc = self.k(STS_APPLY.replace("namespace: data", "namespace: shop").replace("registry.fixitlab.local/data/kv:2.1", "docker.io/library/nginx:1.25"))
        self.assertEqual(rc, 0, out)
        out, _ = self.k("kubectl get pods,pvc -n shop")
        for n in ("kv-0", "kv-1", "kv-2", "data-kv-2"):
            self.assertIn(n, out)
        self.assertIn("statefulset rolling update complete 3 pods", self.k("kubectl rollout status sts/kv -n shop")[0])
        self.k("kubectl set image sts/kv kv=docker.io/library/nginx:1.26 -n shop")
        self.assertIn("complete", self.k("kubectl rollout status sts/kv -n shop")[0])
        out, _ = self.k("kubectl exec -n shop deploy/toolbox -- nslookup kv-1.kv")
        self.assertIn("kv-1.kv.shop.svc.cluster.local", out)
        self.k("kubectl scale sts kv --replicas=1 -n shop")
        self.assertNotIn("kv-2   ", self.k("kubectl get pods -n shop")[0])
        self.assertIn("data-kv-2", self.k("kubectl get pvc -n shop")[0])
        # a failing job stops at backoffLimit, a server image never completes
        self.k("kubectl apply -f - <<EOF\napiVersion: batch/v1\nkind: Job\nmetadata: {name: bad, namespace: shop}\nspec:\n  backoffLimit: 1\n  template:\n    spec:\n      restartPolicy: Never\n"
               "      containers: [{name: c, image: busybox, command: [sh, -c, 'echo boom; exit 3']}]\nEOF")
        out, _ = self.k("kubectl get job bad -n shop")
        self.assertIn("Failed", out)
        self.assertIn("boom", self.k("kubectl logs -n shop -l job-name=bad")[0])
        self.k("kubectl apply -f - <<EOF\napiVersion: batch/v1\nkind: Job\nmetadata: {name: srv, namespace: shop}\nspec:\n  template:\n    spec:\n      restartPolicy: Never\n"
               "      containers: [{name: c, image: 'docker.io/library/nginx:1.25'}]\nEOF")
        self.assertIn("Running", self.k("kubectl get job srv -n shop")[0])
        # cron: manual run from the template and a due schedule produce Jobs
        self.k("kubectl create cronjob tick --image=busybox --schedule='* * * * *' -n shop -- echo tick")
        for i in range(6):
            self.k(f"kubectl create configmap bump{i} -n shop")
        self.assertIn("tick-", self.k("kubectl get jobs -n shop")[0])

    def test_limitrange_defaults_and_rejects(self):
        self.k("kubectl apply -f - <<EOF\napiVersion: v1\nkind: LimitRange\nmetadata: {name: lr, namespace: shop}\nspec:\n  limits:\n  - type: Container\n"
               "    default: {cpu: 500m, memory: 256Mi}\n    defaultRequest: {cpu: 100m, memory: 128Mi}\n    max: {cpu: '1'}\nEOF")
        self.k("kubectl run lim --image=nginx:1.25 -n shop")
        out, _ = self.k("kubectl get pod lim -n shop -o jsonpath='{.spec.containers[0].resources.requests.cpu}'")
        self.assertEqual(out, "100m")
        out, rc = self.k("kubectl run big --image=nginx:1.25 --limits=cpu=2 -n shop")
        self.assertEqual(rc, 1)
        self.assertIn("maximum cpu usage per Container is 1, but limit is 2", out)
        out, rc = self.k("kubectl apply -f - <<EOF\napiVersion: v1\nkind: LimitRange\nmetadata: {name: bad, namespace: shop}\nspec:\n  limits:\n  - type: Container\n    min: {cpu: '2'}\n    max: {cpu: '1'}\nEOF")
        self.assertEqual(rc, 1)

    def test_daemonset_rollout_and_describe(self):
        self.assertIn("successfully rolled out", self.k("kubectl rollout status ds/kube-proxy -n kube-system")[0])
        self.k("kubectl rollout restart ds/kube-proxy -n kube-system")
        self.assertIn("successfully rolled out", self.k("kubectl rollout status ds/kube-proxy -n kube-system")[0])
        out, _ = self.k("kubectl describe ds kube-proxy -n kube-system")
        self.assertIn("Desired Number of Nodes Scheduled", out)

    def test_field_selector_delete_and_events_filter(self):
        self.assertEqual(self.k("kubectl delete pod --field-selector=status.phase=Failed -n shop")[1], 0)
        out, _ = self.k("kubectl get events -n shop --field-selector involvedObject.kind=Deployment")
        self.assertIn("deployment/", out)
        self.assertNotIn("replicaset/", out)

    def test_config_and_version_honesty(self):
        self.assertEqual(self.k("kubectl version --short")[1], 1)
        self.assertEqual(self.k("kubectl config use-context nope")[1], 1)
        self.assertEqual(self.k("kubectl get pods --context=nope")[1], 1)
        self.assertIn("current-context: kubernetes-admin@lab", self.k("kubectl config view --minify")[0])

    def test_multiline_configmap_prints_as_block_scalar(self):
        self.k("kubectl apply -f - <<EOF\napiVersion: v1\nkind: ConfigMap\nmetadata: {name: ml, namespace: shop}\ndata:\n  f: |\n    line one\n    line two\nEOF")
        out, _ = self.k("kubectl get cm ml -n shop -o yaml")
        self.assertIn("f: |", out)
        self.assertIn("    line two", out)

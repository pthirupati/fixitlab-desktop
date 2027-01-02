"""The kustomize and VolumeSnapshot labs, and the `kubectl -k` and snapshot behaviour they rest on."""

from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_kustomize
from apps.vmware_sim import k8s_model as M
from tests.k8s_lab_case import LOCMEM_CACHE, LabChecks

KUSTOMIZE_LAB = "k8s-kustomize-overlay-production"
SNAPSHOT_LAB = "k8s-volumesnapshot-restore"
OVERLAY = "storefront/overlays/production"

KUSTOMIZATION = """apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
- ../../base
namespace: shop-prod
replicas:
- name: storefront
  count: 3
images:
- name: nginx
  newTag: "1.27"
configMapGenerator:
- name: storefront-config
  behavior: merge
  literals:
  - LOG_LEVEL=warn
patches:
- path: resources.yaml
"""
RESOURCES = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: storefront
spec:
  template:
    spec:
      containers:
      - name: storefront
        resources:
          requests: {cpu: 50m, memory: 64Mi}
          limits: {memory: 128Mi}
"""


def snapshot(name):
    return f"""kubectl apply -f - <<EOF
apiVersion: snapshot.storage.k8s.io/v1
kind: VolumeSnapshot
metadata: {{name: {name}, namespace: ledger}}
spec: {{source: {{persistentVolumeClaimName: ledger-data}}}}
EOF"""


def claim(name, source, size="5Gi"):
    return f"""kubectl apply -f - <<EOF
apiVersion: v1
kind: PersistentVolumeClaim
metadata: {{name: {name}, namespace: ledger}}
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: fast-ssd
  resources: {{requests: {{storage: {size}}}}}
  dataSource: {{apiGroup: snapshot.storage.k8s.io, kind: VolumeSnapshot, name: {source}}}
EOF"""


def move(name):
    return ("kubectl patch deployment ledger-api -n ledger -p "
            f'\'{{"spec":{{"template":{{"spec":{{"volumes":[{{"name":"data","persistentVolumeClaim":{{"claimName":"{name}"}}}}]}}}}}}}}\'')


CAT = "kubectl exec -n ledger deploy/ledger-api -- cat /data/accounts.csv"
FIX = {
    KUSTOMIZE_LAB: [("write", f"{OVERLAY}/kustomization.yaml", KUSTOMIZATION), ("write", f"{OVERLAY}/resources.yaml", RESOURCES),
                    f"kubectl kustomize {OVERLAY}", f"kubectl apply -k {OVERLAY}", "kubectl get pods -n shop-prod"],
    SNAPSHOT_LAB: ["kubectl get volumesnapshot -n ledger", snapshot("before-restore"), claim("ledger-data-restored", "ledger-nightly"),
                   move("ledger-data-restored"), CAT],
}


@override_settings(CACHES=LOCMEM_CACHE)
class DeliveryLabTests(LabChecks, SimpleTestCase):
    SLUGS = [KUSTOMIZE_LAB, SNAPSHOT_LAB]
    FIX = FIX

    def test_kustomize_reports_the_overlay_faults_one_at_a_time(self):
        sid = self.start(KUSTOMIZE_LAB)
        self.assertIn("behavior must be merge or replace", self.output(sid, f"kubectl apply -k {OVERLAY}"))
        merged = KUSTOMIZATION.replace("- name: storefront\n  count", "- name: storefront-web\n  count")
        self.run_cmds(sid, [("write", f"{OVERLAY}/kustomization.yaml", merged)])
        self.assertIn("no resource matches strategic merge patch", self.output(sid, f"kubectl kustomize {OVERLAY}"))
        self.run_cmds(sid, [("write", f"{OVERLAY}/resources.yaml", RESOURCES)])
        self.assertIn("storefront-web does not match", self.output(sid, f"kubectl diff -k {OVERLAY}"))

    def test_apply_k_creates_the_hashed_config_and_delete_k_removes_it(self):
        sid = self.start(KUSTOMIZE_LAB)
        self.run_cmds(sid, FIX[KUSTOMIZE_LAB])
        rendered = self.output(sid, f"kubectl kustomize {OVERLAY}")
        self.assertRegex(rendered, r"name: storefront-config-[a-z0-9]{10}")
        self.assertIn("configmap/storefront-config-", self.output(sid, "kubectl get configmap -n shop-prod -o name"))
        self.assertIn("deleted", self.output(sid, f"kubectl delete -k {OVERLAY}"))
        self.assertNotIn("storefront", self.output(sid, "kubectl get deploy,svc,cm -n shop-prod -o name"))

    def test_changing_the_base_fails_the_lab(self):
        sid = self.start(KUSTOMIZE_LAB)
        self.run_cmds(sid, FIX[KUSTOMIZE_LAB])
        self.run_cmds(sid, [("write", "storefront/base/service.yaml", "apiVersion: v1\nkind: Service\nmetadata: {name: storefront}\n"
                                                                      "spec: {selector: {app: storefront}, ports: [{port: 80}]}\n")])
        self.assert_fails(sid, KUSTOMIZE_LAB)

    def test_the_newest_snapshot_holds_the_damage(self):
        sid = self.start(SNAPSHOT_LAB)
        self.run_cmds(sid, [snapshot("mine"), claim("ledger-data-restored", "ledger-hourly"), move("ledger-data-restored")])
        self.assertIn("A-1001,0.00", self.output(sid, CAT))
        self.assert_fails(sid, SNAPSHOT_LAB)

    def test_snapshot_listing_describe_and_restore_errors(self):
        sid = self.start(SNAPSHOT_LAB)
        listed = self.output(sid, "kubectl get volumesnapshot -n ledger")
        self.assertIn("READYTOUSE", listed)
        self.assertIn("ledger-nightly", listed)
        self.assertIn("ebs.csi.example.com", self.output(sid, "kubectl get volumesnapshotclass"))
        self.assertIn("ledger-nightly", self.output(sid, "kubectl get volumesnapshotcontent"))
        self.assertIn("Ready To Use", self.output(sid, "kubectl describe volumesnapshot ledger-nightly -n ledger"))
        self.run_cmds(sid, [claim("too-small", "ledger-nightly", "1Gi"), claim("no-source", "missing")])
        self.assertIn("is less than the size", self.output(sid, "kubectl describe pvc too-small -n ledger"))
        self.assertIn("not found", self.output(sid, "kubectl describe pvc no-source -n ledger"))

    def test_deleting_a_seeded_snapshot_removes_its_content_and_fails_the_lab(self):
        sid = self.start(SNAPSHOT_LAB)
        self.run_cmds(sid, FIX[SNAPSHOT_LAB])
        self.run_cmds(sid, ["kubectl delete volumesnapshot ledger-hourly -n ledger"])
        self.assertNotIn("ledger-hourly", self.output(sid, "kubectl get volumesnapshotcontent"))
        self.assert_fails(sid, SNAPSHOT_LAB)


class KustomizeBuildTests(SimpleTestCase):
    FILES = {
        "/w/base/kustomization.yaml": "resources: [app.yaml]\nsecretGenerator:\n- name: creds\n  literals: [user=app]\n",
        "/w/base/app.yaml": ("apiVersion: apps/v1\nkind: Deployment\nmetadata: {name: api}\nspec:\n  selector: {matchLabels: {app: api}}\n"
                             "  template:\n    metadata: {labels: {app: api}}\n    spec:\n      containers:\n      - name: api\n"
                             "        image: nginx:1.25\n        env:\n        - name: U\n          valueFrom: {secretKeyRef: {name: creds, key: user}}\n"),
        "/w/o/kustomization.yaml": ("resources: [../base]\nnamePrefix: eu-\ncommonLabels: {region: eu}\npatches:\n"
                                    "- target: {kind: Deployment, name: api}\n  patch: |-\n    - op: replace\n      path: /spec/template/spec/containers/0/image\n"
                                    "      value: nginx:1.26\n"),
    }

    def test_prefix_labels_json_patch_and_reference_rewriting(self):
        secret, deployment = k8s_kustomize.build(self.FILES, "/w/o")
        self.assertRegex(secret["metadata"]["name"], r"^eu-creds-[a-z0-9]{10}$")
        self.assertEqual(deployment["metadata"]["name"], "eu-api")
        self.assertEqual(deployment["spec"]["selector"]["matchLabels"], {"app": "api", "region": "eu"})
        container = deployment["spec"]["template"]["spec"]["containers"][0]
        self.assertEqual(container["image"], "nginx:1.26")
        self.assertEqual(container["env"][0]["valueFrom"]["secretKeyRef"]["name"], secret["metadata"]["name"])

    def test_what_is_not_modelled_is_refused(self):
        with self.assertRaisesMessage(M.K8sError, "not available"):
            k8s_kustomize.build({"/w/kustomization.yaml": "components: [x]\n"}, "/w")
        with self.assertRaisesMessage(M.K8sError, "unknown field"):
            k8s_kustomize.build({"/w/kustomization.yaml": "namePrefx: a\n"}, "/w")

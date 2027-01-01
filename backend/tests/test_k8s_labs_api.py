"""The CustomResourceDefinition lab: fails untouched, passes after its solution, fails when the shortcut is taken."""

from django.test import SimpleTestCase, override_settings

from tests.k8s_lab_case import LOCMEM_CACHE, LabChecks

CRD_LAB = "k8s-crd-schema-rejects-policy"
PATH = "/spec/versions/0/schema/openAPIV3Schema/properties/spec/properties"
PATCH = ("kubectl patch crd backuppolicies.ops.fixitlab.local --type=json -p '["
         f'{{"op":"replace","path":"{PATH}/retentionDays/maximum","value":90}},'
         f'{{"op":"add","path":"{PATH}/encryption","value":{{"type":"boolean"}}}},'
         '{"op":"add","path":"/spec/versions/0/additionalPrinterColumns","value":[{"name":"Retention","type":"integer","jsonPath":".spec.retentionDays"}]}]\'')
APPLY = """kubectl apply -f - <<EOF
apiVersion: ops.fixitlab.local/v1
kind: BackupPolicy
metadata: {name: orders-db, namespace: payments}
spec: {schedule: "0 2 * * *", target: orders-db, retentionDays: 35, encryption: true}
EOF"""
FIX = {CRD_LAB: ["kubectl describe crd backuppolicies.ops.fixitlab.local", PATCH, APPLY]}


@override_settings(CACHES=LOCMEM_CACHE)
class ApiExtensionLabTests(LabChecks, SimpleTestCase):
    SLUGS = [CRD_LAB]
    FIX = FIX

    def test_the_request_is_refused_until_the_definition_allows_it(self):
        sid = self.start(CRD_LAB)
        self.assertIn("unknown field", self.output(sid, APPLY))

    def test_deleting_the_definition_fails_the_lab(self):
        sid = self.start(CRD_LAB)
        self.output(sid, "kubectl delete crd backuppolicies.ops.fixitlab.local")
        self.assert_fails(sid, CRD_LAB)
        self.assertTrue(self.failed_tasks(sid, CRD_LAB))

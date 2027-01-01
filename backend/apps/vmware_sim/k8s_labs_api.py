"""Kubernetes API extension labs: a CustomResourceDefinition whose schema no longer fits what a team has to declare."""

from __future__ import annotations

from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_world as W
from .k8s_labs import audit_has, obj, ok, register

CRD = "backuppolicies.ops.fixitlab.local"
NS = "payments"

_DEFINITION = """
apiVersion: apiextensions.k8s.io/v1
kind: CustomResourceDefinition
metadata: {name: backuppolicies.ops.fixitlab.local}
spec:
  group: ops.fixitlab.local
  scope: Namespaced
  names: {plural: backuppolicies, singular: backuppolicy, kind: BackupPolicy, shortNames: [bp]}
  versions:
  - name: v1
    served: true
    storage: true
    schema:
      openAPIV3Schema:
        type: object
        required: [spec]
        properties:
          spec:
            type: object
            required: [schedule, target, retentionDays]
            properties:
              schedule: {type: string, pattern: '^[0-9*/,-]+( [0-9*/,-]+){4}$'}
              target: {type: string}
              retentionDays: {type: integer, minimum: 1, maximum: 14}
"""

_LEDGER = """
apiVersion: ops.fixitlab.local/v1
kind: BackupPolicy
metadata: {name: ledger-db, namespace: payments}
spec: {schedule: "30 1 * * *", target: ledger-db, retentionDays: 14}
"""


@M.scoped
def _setup(state: dict) -> None:
    W.ensure_namespace(state, NS)
    W.apply_yaml(state, _DEFINITION)
    W.apply_yaml(state, _LEDGER)
    C.reconcile(state)
    state["crd_uid"] = obj(state, "CustomResourceDefinition", "", CRD)["metadata"]["uid"]


def _version(state: dict) -> dict:
    crd = obj(state, "CustomResourceDefinition", "", CRD) or {}
    return next((v for v in (crd.get("spec") or {}).get("versions") or [] if v.get("name") == "v1" and v.get("served")), {})


def _spec_schema(state: dict) -> dict:
    root = (_version(state).get("schema") or {}).get("openAPIV3Schema") or {}
    return ((root.get("properties") or {}).get("spec")) or {}


@M.scoped
def _read(state):
    return ok(audit_has(state, ("describe", "get"), "CustomResourceDefinition"),
              "read the definition first: kubectl describe crd backuppolicies.ops.fixitlab.local")


@M.scoped
def _schema(state):
    fields = _spec_schema(state).get("properties") or {}
    high = (fields.get("retentionDays") or {}).get("maximum")
    if high is None or not 35 <= high <= 365:
        return False, f"retentionDays must accept 35 days and stay bounded at a year or less (maximum is {high})"
    return ok((fields.get("encryption") or {}).get("type") == "boolean", "spec.encryption is not declared as a boolean")


@M.scoped
def _columns(state):
    paths = [c.get("jsonPath") for c in _version(state).get("additionalPrinterColumns") or []]
    return ok(".spec.retentionDays" in paths, "kubectl get backuppolicies does not show the retention: no printer column reads .spec.retentionDays")


@M.scoped
def _policy(state):
    o = obj(state, "BackupPolicy", NS, "orders-db")
    if o is None:
        return False, "there is no BackupPolicy orders-db in payments"
    spec = o.get("spec") or {}
    want = {"schedule": "0 2 * * *", "target": "orders-db", "retentionDays": 35, "encryption": True}
    wrong = next((k for k, v in want.items() if spec.get(k) != v), None)
    return ok(wrong is None, f"orders-db: spec.{wrong} is {spec.get(wrong)!r}, the request asks for {want.get(wrong)!r}")


@M.scoped
def _kept(state):
    crd = obj(state, "CustomResourceDefinition", "", CRD)
    if crd is None or crd["metadata"]["uid"] != state.get("crd_uid"):
        return False, "the definition was deleted or recreated: that deletes every BackupPolicy in the cluster"
    ledger = obj(state, "BackupPolicy", NS, "ledger-db")
    if ledger is None or ledger.get("spec") != {"schedule": "30 1 * * *", "target": "ledger-db", "retentionDays": 14}:
        return False, "the ledger-db BackupPolicy was changed or lost: it was not part of the request"
    schema = _spec_schema(state)
    fields = schema.get("properties") or {}
    if "x-kubernetes-preserve-unknown-fields" in repr(_version(state)):
        return False, "the schema was opened to any field: declare what is needed instead"
    if set(schema.get("required") or []) != {"schedule", "target", "retentionDays"}:
        return False, "the required fields changed"
    if not (fields.get("schedule") or {}).get("pattern"):
        return False, "the schedule is no longer validated"
    return ok((fields.get("retentionDays") or {}).get("minimum") == 1, "retentionDays lost its lower bound")


register(
    "k8s-crd-schema-rejects-policy",
    title="The API Refuses the Orders Backup Policy",
    ticket="The payments team must keep backups of orders-db for 35 days, encrypted, at 02:00 every night, declared as a BackupPolicy named "
           "orders-db in namespace payments (apiVersion ops.fixitlab.local/v1, fields schedule, target, retentionDays, encryption). The API "
           "refuses it. Change the BackupPolicy definition so the request is valid, keep it strict, add the retention to the "
           "kubectl get columns, then create the policy. Other teams' policies must stay as they are.",
    setup=_setup,
    tasks=[
        ("diagnose", "Read what the definition allows", "kubectl describe crd backuppolicies.ops.fixitlab.local", _read),
        ("schema", "The schema accepts 35 days and a boolean spec.encryption, still bounded",
         "Raise spec.retentionDays maximum and add the encryption property under spec in version v1 (kubectl patch or kubectl edit crd).", _schema),
        ("columns", "kubectl get backuppolicies shows the retention", "Add an additionalPrinterColumns entry with jsonPath .spec.retentionDays.", _columns),
        ("policy", "BackupPolicy orders-db exists with the requested values", "kubectl apply -f - with the manifest, then kubectl get bp -n payments.", _policy),
    ],
    constraints=[_kept],
    limitations=["A custom resource is data the API server stores: no operator runs here, so no backup is taken."],
)

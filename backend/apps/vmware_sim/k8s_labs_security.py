"""Hardening labs: Pod Security Admission."""

from __future__ import annotations

from . import k8s_admission
from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_world as W
from .k8s_labs import audit_has, dep_healthy, obj, ok, register

LEDGER = """apiVersion: apps/v1
kind: Deployment
metadata: {name: ledger, namespace: payments, labels: {app: ledger}}
spec:
  replicas: 3
  selector: {matchLabels: {app: ledger}}
  template:
    metadata: {labels: {app: ledger}}
    spec:
      containers:
      - name: ledger
        image: docker.io/library/nginx:1.25
"""


def _setup_psa(state: dict) -> None:
    W.apply_yaml(state, "apiVersion: v1\nkind: Namespace\nmetadata: {name: payments}\n")
    W._namespace_defaults(state)
    W.apply_yaml(state, LEDGER)
    C.reconcile(state)
    obj(state, "Namespace", "", "payments")["metadata"].setdefault("labels", {})[k8s_admission.ENFORCE] = "restricted"
    W.apply_yaml(state, LEDGER.replace("spec:\n      containers:", "spec:\n      terminationGracePeriodSeconds: 20\n      containers:"))
    state["files"]["/home/lab/payments/ledger.yaml"] = LEDGER


def _read(state):
    return ok(audit_has(state, ("describe", "get", "list"), "ReplicaSet", "ledger-") or audit_has(state, ("list", "get"), "Event", ""),
              "find out why no new pod appears: describe the newest ReplicaSet or list the events in payments")


def _compliant(state):
    dep = obj(state, "Deployment", "payments", "ledger")
    if not dep:
        return False, "deployment ledger does not exist"
    bad = k8s_admission.violations("restricted", dep["spec"]["template"]["spec"])
    if bad:
        return False, "the pod template still violates the restricted standard: " + bad[0]
    return dep_healthy(state, "payments", "ledger", 3)


register(
    "k8s-psa-restricted-rollout",
    title="The Rollout That Pod Security Refuses",
    ticket="The security team now enforces the restricted Pod Security Standard on the payments namespace. The last change to the ledger "
           "deployment never rolled out, and any lost pod cannot be replaced. Make ledger compliant and get all 3 replicas updated and ready. "
           "The namespace must keep enforcing restricted. The manifest is payments/ledger.yaml.",
    setup=_setup_psa,
    tasks=[
        ("diagnose", "Find the refusal", "kubectl get events -n payments, or kubectl describe replicaset -n payments", _read),
        ("fix", "ledger meets restricted and is fully rolled out",
         "Set runAsNonRoot, runAsUser (not 0), seccompProfile RuntimeDefault, allowPrivilegeEscalation false and capabilities drop ALL.", _compliant),
    ],
    constraints=[lambda s: ok(((M.get(s, "Namespace", "", "payments") or {}).get("metadata") or {}).get("labels", {}).get(k8s_admission.ENFORCE) == "restricted",
                              "the namespace no longer enforces the restricted standard")],
    limitations=["Pod Security Admission models enforce mode only; whether the image can actually run as the chosen user is not simulated."],
)

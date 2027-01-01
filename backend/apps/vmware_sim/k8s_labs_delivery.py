"""Delivery and data-recovery labs: a kustomize overlay that cannot ship a release, and a volume restored from a CSI snapshot."""

from __future__ import annotations

from . import k8s_api as A
from . import k8s_ctl as C
from . import k8s_kustomize
from . import k8s_model as M
from . import k8s_world as W
from .k8s_labs import dep_healthy, obj, ok, register

# --------------------------------------------------------------------------- kustomize

PROD = "shop-prod"
ROOT = "/home/lab/storefront"
OVERLAY = f"{ROOT}/overlays/production"

_BASE = {
    "base/kustomization.yaml": """apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
- deployment.yaml
- service.yaml
configMapGenerator:
- name: storefront-config
  literals:
  - LOG_LEVEL=info
  - CURRENCY=EUR
""",
    "base/deployment.yaml": """apiVersion: apps/v1
kind: Deployment
metadata:
  name: storefront
  labels: {app: storefront}
spec:
  replicas: 1
  selector:
    matchLabels: {app: storefront}
  template:
    metadata:
      labels: {app: storefront}
    spec:
      containers:
      - name: storefront
        image: nginx:1.25
        ports:
        - containerPort: 80
        envFrom:
        - configMapRef: {name: storefront-config}
""",
    "base/service.yaml": """apiVersion: v1
kind: Service
metadata:
  name: storefront
spec:
  selector: {app: storefront}
  ports:
  - port: 80
    targetPort: 80
""",
}

_OVERLAY = {
    "overlays/production/kustomization.yaml": """apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
- ../../base
namespace: shop-prod
replicas:
- name: storefront-web
  count: 3
images:
- name: nginx
  newTag: "1.72"
configMapGenerator:
- name: storefront-config
  literals:
  - LOG_LEVEL=warn
patches:
- path: resources.yaml
""",
    "overlays/production/resources.yaml": """apiVersion: apps/v1
kind: Deployment
metadata:
  name: storefront-app
spec:
  template:
    spec:
      containers:
      - name: storefront
        resources:
          requests: {cpu: 50m, memory: 64Mi}
          limits: {memory: 128Mi}
""",
}


@M.scoped
def _kz_setup(state: dict) -> None:
    W.ensure_namespace(state, PROD)
    files = state.setdefault("files", {})
    for name, text in {**_BASE, **_OVERLAY}.items():
        files[f"{ROOT}/{name}"] = text
    state["kz_base"] = {f"{ROOT}/{name}": text for name, text in _BASE.items()}
    C.reconcile(state)


def _rendered(state: dict) -> tuple[list[dict], str]:
    try:
        return k8s_kustomize.build(state.get("files") or {}, OVERLAY), ""
    except M.K8sError as exc:
        return [], str(exc)


def _contains(live, wanted) -> bool:
    """Everything the rendered manifest declares is on the live object (which may also carry server defaults)."""
    if isinstance(wanted, dict):
        return isinstance(live, dict) and all(_contains(live.get(k), v) for k, v in wanted.items())
    if isinstance(wanted, list):
        return isinstance(live, list) and len(live) == len(wanted) and all(_contains(a, b) for a, b in zip(live, wanted))
    return live == wanted


@M.scoped
def _render(state):
    docs, error = _rendered(state)
    if error:
        return False, f"kubectl kustomize storefront/overlays/production fails: {error}"
    dep = next((d for d in docs if d.get("kind") == "Deployment" and M.name_of(d) == "storefront"), None)
    if dep is None or M.ns_of(dep) != PROD:
        return False, "the overlay does not render Deployment storefront in namespace shop-prod"
    spec = dep.get("spec") or {}
    ctr = (((spec.get("template") or {}).get("spec") or {}).get("containers") or [{}])[0]
    if spec.get("replicas") != 3:
        return False, f"the rendered deployment has {spec.get('replicas')} replicas, production runs 3"
    if ctr.get("image") != "nginx:1.27":
        return False, f"the rendered image is {ctr.get('image')}, the release is nginx:1.27"
    res = ctr.get("resources") or {}
    if (res.get("requests") or {}).get("memory") != "64Mi" or (res.get("limits") or {}).get("memory") != "128Mi":
        return False, "the rendered container does not carry the production memory request and limit (64Mi / 128Mi)"
    ref = next((e["configMapRef"]["name"] for e in ctr.get("envFrom") or [] if e.get("configMapRef")), "")
    cm = next((d for d in docs if d.get("kind") == "ConfigMap" and M.name_of(d) == ref), None)
    if cm is None or not ref.startswith("storefront-config-"):
        return False, "the container must read the generated storefront-config (with its content hash)"
    return ok(cm.get("data") == {"LOG_LEVEL": "warn", "CURRENCY": "EUR"},
              f"the generated ConfigMap holds {cm.get('data')}: production keeps CURRENCY=EUR and sets LOG_LEVEL=warn")


@M.scoped
def _applied(state):
    rendered, why = _render(state)
    if not rendered:
        return False, why
    for doc in _rendered(state)[0]:
        live = obj(state, doc["kind"], M.ns_of(doc), M.name_of(doc))
        if live is None or not _contains(live, doc):
            return False, f"{doc['kind']} {M.name_of(doc)} in shop-prod is not what the overlay renders: apply it with kubectl apply -k"
    return True, ""


@M.scoped
def _serving(state):
    applied, why = _applied(state)
    if not applied:
        return False, why
    return dep_healthy(state, PROD, "storefront", 3)


@M.scoped
def _base_kept(state):
    files = state.get("files") or {}
    changed = next((p for p, text in (state.get("kz_base") or {}).items() if files.get(p) != text), None)
    return ok(changed is None, f"{(changed or '')[len('/home/lab/'):]} was changed: the base is shared with other environments")


register(
    "k8s-kustomize-overlay-production",
    title="The Production Overlay Will Not Ship",
    ticket="Release the storefront to namespace shop-prod from its kustomize overlay storefront/overlays/production: image nginx:1.27, "
           "3 replicas, memory request 64Mi and limit 128Mi, LOG_LEVEL=warn (CURRENCY stays as in the base). kubectl apply -k fails. "
           "Fix the overlay and apply it. The base is shared with other environments: do not change it.",
    setup=_kz_setup,
    tasks=[
        ("render", "The production overlay renders what the release asks for",
         "Run kubectl kustomize storefront/overlays/production and fix the overlay, one error at a time.", _render),
        ("apply", "shop-prod holds exactly what the overlay renders", "kubectl apply -k storefront/overlays/production", _applied),
        ("serving", "All three storefront pods are ready", "kubectl get pods -n shop-prod and follow up on any pod that does not start.", _serving),
    ],
    constraints=[_base_kept],
    limitations=["Kustomize components, replacements, vars, Helm charts and remote bases are not available; the content hash on a generated "
                 "name is not the one upstream kustomize would compute."],
)

# --------------------------------------------------------------------------- VolumeSnapshot

NS = "ledger"
GOOD = {"accounts.csv": "account,balance\nA-1001,1250.00\nA-1002,87.50\nA-1003,9921.10\n", "schema.txt": "version=7\n"}
DAMAGED = {"accounts.csv": "account,balance\nA-1001,0.00\nA-1002,0.00\nA-1003,0.00\n", "schema.txt": "version=8 (migration incomplete)\n"}
SEEDED = ("ledger-nightly", "ledger-hourly")

_LEDGER = """
apiVersion: snapshot.storage.k8s.io/v1
kind: VolumeSnapshotClass
metadata:
  name: block-snapshots
  annotations: {snapshot.storage.kubernetes.io/is-default-class: "true"}
driver: ebs.csi.example.com
deletionPolicy: Delete
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: ledger-data, namespace: ledger}
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: fast-ssd
  resources: {requests: {storage: 5Gi}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: ledger-api, namespace: ledger}
spec:
  replicas: 1
  strategy: {type: Recreate}
  selector: {matchLabels: {app: ledger-api}}
  template:
    metadata: {labels: {app: ledger-api}}
    spec:
      containers:
      - name: ledger-api
        image: redis:7.2
        volumeMounts:
        - {name: data, mountPath: /data}
      volumes:
      - name: data
        persistentVolumeClaim: {claimName: ledger-data}
"""


def _snapshot(name: str) -> str:
    return (f"apiVersion: snapshot.storage.k8s.io/v1\nkind: VolumeSnapshot\nmetadata: {{name: {name}, namespace: {NS}}}\n"
            "spec: {source: {persistentVolumeClaimName: ledger-data}}\n")


def _volume_of(state: dict, claim: str) -> dict | None:
    pvc = obj(state, "PersistentVolumeClaim", NS, claim)
    name = ((pvc or {}).get("spec") or {}).get("volumeName")
    return obj(state, "PersistentVolume", "", name) if name else None


@M.scoped
def _vs_setup(state: dict) -> None:
    W.ensure_namespace(state, NS)
    W.apply_yaml(state, _LEDGER)
    C.reconcile(state)
    _volume_of(state, "ledger-data")["_files"] = dict(GOOD)
    W.apply_yaml(state, _snapshot("ledger-nightly"))
    C.reconcile(state)
    A.tick(state, 18000)
    _volume_of(state, "ledger-data")["_files"] = dict(DAMAGED)
    W.apply_yaml(state, _snapshot("ledger-hourly"))
    C.reconcile(state)
    state["vs_uids"] = {name: obj(state, "VolumeSnapshot", NS, name)["metadata"]["uid"] for name in SEEDED}
    state["vs_claim_uid"] = obj(state, "PersistentVolumeClaim", NS, "ledger-data")["metadata"]["uid"]


@M.scoped
def _preserved(state):
    for snap in M.listing(state, "VolumeSnapshot", NS):
        if M.name_of(snap) in SEEDED or not (snap.get("status") or {}).get("readyToUse"):
            continue
        content = obj(state, "VolumeSnapshotContent", "", snap["status"].get("boundVolumeSnapshotContentName", ""))
        if content is not None and content.get("_files") == DAMAGED:
            return True, ""
    return False, "take your own VolumeSnapshot of ledger-data as it is now, and let it become ready, before changing anything"


@M.scoped
def _restored(state):
    pv = _volume_of(state, "ledger-data-restored")
    if pv is None:
        return False, "there is no bound PersistentVolumeClaim ledger-data-restored in namespace ledger"
    return ok(pv.get("_files") == GOOD, "ledger-data-restored does not hold intact balances: look at what it was restored from")


@M.scoped
def _back(state):
    restored, why = _restored(state)
    if not restored:
        return False, why
    dep = obj(state, "Deployment", NS, "ledger-api")
    if dep is None:
        return False, "deployment ledger-api does not exist"
    spec = dep["spec"]["template"]["spec"]
    claims = {v["name"]: (v.get("persistentVolumeClaim") or {}).get("claimName") for v in spec.get("volumes") or []}
    mounted = [claims.get(m.get("name")) for m in spec["containers"][0].get("volumeMounts") or [] if m.get("mountPath", "").rstrip("/") == "/data"]
    if mounted != ["ledger-data-restored"]:
        return False, "ledger-api does not mount ledger-data-restored at /data"
    return dep_healthy(state, NS, "ledger-api", 1)


@M.scoped
def _nothing_lost(state):
    claim = obj(state, "PersistentVolumeClaim", NS, "ledger-data")
    if claim is None or claim["metadata"]["uid"] != state.get("vs_claim_uid") or claim["metadata"].get("deletionTimestamp"):
        return False, "the damaged claim ledger-data was deleted: the investigation still needs it"
    for name, uid in (state.get("vs_uids") or {}).items():
        snap = obj(state, "VolumeSnapshot", NS, name)
        if snap is None or snap["metadata"]["uid"] != uid:
            return False, f"the VolumeSnapshot {name} was deleted: backups are not yours to remove"
    return True, ""


register(
    "k8s-volumesnapshot-restore",
    title="The Ledger Balances Are All Zero",
    ticket="A schema migration zeroed the balances in namespace ledger (deployment ledger-api, claim ledger-data mounted at /data). "
           "Snapshot the volume as it is now for the investigation, restore the last good CSI snapshot into a new claim named "
           "ledger-data-restored (class fast-ssd) and move ledger-api onto it. Keep ledger-data and the existing snapshots.",
    setup=_vs_setup,
    tasks=[
        ("preserve", "A new, ready snapshot holds the volume as it is now",
         "kubectl apply a VolumeSnapshot whose source is ledger-data, then kubectl get volumesnapshot -n ledger.", _preserved),
        ("restore", "ledger-data-restored is bound and holds intact balances",
         "Create a PVC with a dataSource naming a VolumeSnapshot; read the files through a pod that mounts it before trusting it.", _restored),
        ("serve", "ledger-api serves from the restored claim",
         "Point the deployment's data volume at ledger-data-restored and check /data/accounts.csv with kubectl exec.", _back),
    ],
    constraints=[_nothing_lost],
    limitations=["A volume's contents are a few small files held by the training model; cloning a claim from another claim and "
                 "pre-provisioned VolumeSnapshotContent objects are not available."],
)

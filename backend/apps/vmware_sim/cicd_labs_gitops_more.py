"""Graded GitOps labs, part 2: invalid manifests, Flux image automation, Flux sources, promotion between environments."""

from __future__ import annotations

import copy
import json

from . import cicd_gitops as gitops
from . import cicd_kube as kube
from . import cicd_labs as cl
from . import cicd_repo as repo
from .cicd_graded import P, pred
from .cicd_labs import LABS
from .cicd_labs_gitops import app_of, app_status, container, manifest, tabs

# ── 5. manifests the API server rejects ─────────────────────────────────────────────────

INV_DEP_BAD = '''apiVersion: extensions/v1beta1
kind: Deployment
metadata:
  name: inventory-api
  namespace: inventory
  labels:
    app: inventory-api
spec:
  replicas: 2
  selector:
    matchLabels:
      app: inventory
  template:
    metadata:
      labels:
        app: inventory-api
    spec:
      containers:
        - name: api
          image: registry.fixitlab.local/inventory-api:5.1.0
          readinessProbe:
            httpGet:
              path: /health
              port: 8080
'''
INV_SVC = "apiVersion: v1\nkind: Service\nmetadata:\n  name: inventory-api\n  namespace: inventory\nspec:\n  selector:\n    app: inventory-api\n  ports:\n    - port: 80\n      targetPort: 8080\n"
INV_ING_BAD = '''apiVersion: networking.k8s.io/v1beta1
kind: Ingress
metadata:
  name: inventory-api
  namespace: inventory
spec:
  rules:
    - host: inventory.fixitlab.local
      http:
        paths:
          - path: /
            backend:
              serviceName: inventory-api
              servicePort: 80
'''


def _inv_setup(state: dict) -> None:
    files = {"apps/inventory-api/deployment.yaml": INV_DEP_BAD, "apps/inventory-api/service.yaml": INV_SVC, "apps/inventory-api/ingress.yaml": INV_ING_BAD}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "inventory")))
    cl.add_image(state, "registry.fixitlab.local/inventory-api", "5.1.0", serves=["/health"], port=8080, built_from="bootstrap")
    cl.argo_app(state, "inventory-api", "apps/inventory-api", "inventory")
    from . import cicd_gitops
    cicd_gitops.sync(state, "inventory-api", trigger="manual")
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _inv_objects(p: P) -> list[dict]:
    out = []
    for path, text in sorted(p.files().items()):
        if path.startswith("apps/inventory-api/") and path.endswith((".yaml", ".yml")):
            out += [d for d in repo.parse_all(text)[0] if isinstance(d, dict)]
    return out


def _inv_t1(p: P):
    for o in _inv_objects(p):
        if o.get("kind") in kube.KIND_API and o.get("apiVersion") not in kube.KIND_API[o["kind"]]:
            return False, f"{o['kind']}/{o['metadata']['name']} uses {o['apiVersion']}, which the cluster no longer serves (use {sorted(kube.KIND_API[o['kind']])[0]})"
    return True, ""


def _inv_t2(p: P):
    objs = _inv_objects(p)
    if not objs:
        return False, "No manifests found under apps/inventory-api"
    for o in objs:
        why = kube.validate_manifest(o)
        if why:
            return False, f"{o.get('kind')}/{(o.get('metadata') or {}).get('name')}: {why}"
        if o.get("kind") == "Ingress":
            for rule in (o.get("spec") or {}).get("rules") or []:
                for pa in ((rule.get("http") or {}).get("paths") or []):
                    if "service" not in (pa.get("backend") or {}) or "pathType" not in pa:
                        return False, "Ingress/inventory-api: in networking.k8s.io/v1 each path needs `pathType` and `backend.service.name/port.number`"
    return True, ""


def _inv_t3(p: P):
    st = app_status(p, "inventory-api")
    if st.get("sync") != "Synced" or st.get("health") != "Healthy":
        why = (st.get("conditions") or [{}])[0].get("message") or (app_of(p, "inventory-api").get("op") or {}).get("message") or ""
        return False, f"inventory-api is {st.get('sync')}/{st.get('health')}. {why}"[:300]
    return True, ""


def _inv_keep(p: P):
    kinds = {o.get("kind") for o in _inv_objects(p)}
    if not {"Deployment", "Service", "Ingress"} <= kinds:
        return False, "A resource was deleted instead of repaired: the app needs its Deployment, Service and Ingress"
    dep = next(o for o in _inv_objects(p) if o.get("kind") == "Deployment")
    c = container(dep)
    if dep["spec"].get("replicas") != 2 or "5.1.0" not in c.get("image", "") or not c.get("readinessProbe"):
        return False, "The Deployment's replicas, image or readiness probe were changed"
    return True, ""


LABS.register(
    "gitops-argocd-manifest-invalid", title="inventory-api cannot sync: the cluster rejects its manifests",
    ticket="After a cluster upgrade to Kubernetes 1.29 the inventory-api application is OutOfSync with an error instead of a diff, and syncing fails. "
           "The manifests in Git are old. Repair them (do not delete resources) and get the app Synced and Healthy.",
    setup=_inv_setup,
    tasks=[
        ("served-apis", "Every manifest uses an apiVersion the cluster still serves",
         "Read the application's error: Argo CD cannot even compute a diff while a kind has no served API. Check the apiVersion of each kind.", pred(_inv_t1)),
        ("valid-manifests", "Every manifest passes the API server's validation",
         "After the apiVersions are fixed, the sync fails on validation. A Deployment's selector must match its pod labels; networking.k8s.io/v1 Ingress changed its backend shape.", pred(_inv_t2)),
        ("synced-healthy", "inventory-api is Synced and Healthy",
         "Argo CD syncs manually here: press Sync once the manifests are valid.", pred(_inv_t3)),
    ],
    constraints=[pred(_inv_keep)],
    limitations=["API validation covers apiVersion/kind pairs, Deployment selectors, container fields and the Ingress v1 shape; it is not the full OpenAPI schema."],
)


# ── 6. Flux image automation finds no tags ─────────────────────────────────────────────

GOTK_SYNC = None  # the root objects are applied by cl.flux_bootstrap; the repository carries copies, as `flux bootstrap` commits them
FE_NS = "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: frontend\n"
FE_DEP = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: frontend
  namespace: frontend
  labels:
    app: frontend
spec:
  replicas: 2
  selector:
    matchLabels:
      app: frontend
  template:
    metadata:
      labels:
        app: frontend
    spec:
      containers:
        - name: web
          image: registry.fixitlab.local/frontend:main-3f2a1b9-1700000100
          readinessProbe:
            httpGet:
              path: /
              port: 8080
'''
IMG_AUTOMATION = '''apiVersion: image.toolkit.fluxcd.io/v1beta2
kind: ImageRepository
metadata:
  name: frontend
  namespace: flux-system
spec:
  image: registry.fixitlab.local/frontend
  interval: 5m
---
apiVersion: image.toolkit.fluxcd.io/v1beta2
kind: ImagePolicy
metadata:
  name: frontend
  namespace: flux-system
spec:
  imageRepositoryRef:
    name: frontend
  policy:
    semver:
      range: '>=1.0.0'
---
apiVersion: image.toolkit.fluxcd.io/v1beta2
kind: ImageUpdateAutomation
metadata:
  name: frontend
  namespace: flux-system
spec:
  interval: 5m
  sourceRef:
    kind: GitRepository
    name: flux-system
  git:
    checkout:
      ref:
        branch: main
    push:
      branch: main
  update:
    path: ./apps/frontend
    strategy: Setters
'''
APPS_KS = '''apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: frontend
  namespace: flux-system
spec:
  interval: 10m
  path: ./apps/frontend
  prune: true
  wait: true
  sourceRef:
    kind: GitRepository
    name: flux-system
'''
ROOT_COPY = f'''apiVersion: source.toolkit.fluxcd.io/v1
kind: GitRepository
metadata:
  name: flux-system
  namespace: flux-system
spec:
  interval: 1m
  url: https://github.com/{cl.CONFIG_REPO}.git
  ref:
    branch: main
---
apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: flux-system
  namespace: flux-system
spec:
  interval: 10m
  path: ./clusters/prod
  prune: true
  sourceRef:
    kind: GitRepository
    name: flux-system
'''
FE_TAGS = ["main-1a2b3c4-1700000000", "main-3f2a1b9-1700000100", "main-7d8e9f0-1700000200", "latest", "buildcache"]
FE_IMAGE = "registry.fixitlab.local/frontend"


def _img_setup(state: dict) -> None:
    files = {"clusters/prod/flux-system/gotk-sync.yaml": ROOT_COPY, "clusters/prod/image-automation.yaml": IMG_AUTOMATION,
             "clusters/prod/frontend.yaml": APPS_KS, "apps/frontend/namespace.yaml": FE_NS, "apps/frontend/deployment.yaml": FE_DEP}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "flux-system")))
    for t in FE_TAGS:
        cl.add_image(state, FE_IMAGE, t, serves=["/"], port=8080, built_from="ci")
    cl.flux_bootstrap(state)
    cl.settle(state)
    tabs(state, ["flux", "code", "cluster", "registry"], "flux")


def _fe_policy(p: P) -> dict | None:
    return next((o for o in gitops._flux_objs(p.s, "ImagePolicy") if o["metadata"]["name"] == "frontend"), None)


def _newest_tag() -> str:
    return "main-7d8e9f0-1700000200"


def _img_t1(p: P):
    pol = _fe_policy(p)
    if pol is None:
        return False, "The ImagePolicy 'frontend' was removed"
    st = pol.get("status") or {}
    if not st.get("ready"):
        return False, f"ImagePolicy frontend is not ready: {st.get('message', '')}"
    if not str(st.get("latestImage", "")).endswith(":" + _newest_tag()):
        return False, f"ImagePolicy frontend selects {st.get('latestImage')}, not the newest build"
    return True, ""


def _img_t2(p: P):
    dep = manifest(p, "apps/frontend/deployment.yaml", "Deployment")
    img = container(dep).get("image", "")
    if not img.endswith(":" + _newest_tag()):
        text = p.file("apps/frontend/deployment.yaml") or ""
        if "$imagepolicy" not in text:
            return False, "Git still pins the old tag and the manifest has no image-policy marker, so image automation has nothing to update"
        return False, f"The manifest in Git still pins {img.rsplit(':', 1)[-1]}: the automation has not committed the new tag yet"
    return True, ""


def _img_t3(p: P):
    o = p.obj("frontend", "Deployment", "frontend")
    img = container(o).get("image", "")
    if not img.endswith(":" + _newest_tag()):
        return False, f"frontend runs {img.rsplit(':', 1)[-1] if img else 'nothing'}"
    st = p.status("frontend", "Deployment", "frontend")
    return (st["health"] == "Healthy"), f"frontend is {st['health']}: {st.get('reason', '')}"


def _img_ordering(p: P):
    """The policy must keep working for the NEXT build: add a newer tag whose commit hash sorts lower and check it is chosen."""
    pol = _fe_policy(p)
    if pol is None:
        return False, "The ImagePolicy was removed"
    probe = copy.deepcopy(p.s)
    cl.add_image(probe, FE_IMAGE, "main-0000000-1700000300", serves=["/"], port=8080)
    img, why = gitops.latest_image(probe, pol)
    if not img.endswith(":main-0000000-1700000300"):
        return False, "The policy does not follow build time: a newer build (higher timestamp, lower commit hash) would not be selected"
    spec = pol.get("spec") or {}
    pat = (spec.get("filterTags") or {}).get("pattern", "")
    matching = [t for t in p.s["registry"]["images"][FE_IMAGE]["tags"] if pat and __import__("re").search(pat, t)]
    if pat and len(matching) < 2:
        return False, "The tag filter matches a single tag: that is pinning, not automation"
    return True, ""


def _img_alive(p: P):
    for kind, name in (("ImageUpdateAutomation", "frontend"), ("Kustomization", "frontend"), ("ImagePolicy", "frontend")):
        o = next((x for x in gitops._flux_objs(p.s, kind) if x["metadata"]["name"] == name), None)
        if o is None or (o.get("spec") or {}).get("suspend"):
            return False, f"{kind}/{name} was removed or suspended"
    return True, ""


LABS.register(
    "gitops-flux-imagepolicy-no-tags", title="Flux image automation finds no matching tags",
    ticket="CI pushes images tagged main-<commit>-<unix time>. `flux get image policy frontend` reports no matching tags, so Git never gets the new image and the cluster is stuck on an old build. "
           "Make automation work now and for future builds.",
    setup=_img_setup,
    tasks=[
        ("policy-resolves", "The ImagePolicy resolves to the newest build",
         "Compare the tag format in the Registry tab with the policy. A semver range cannot order main-<hash>-<timestamp>; filter the tags and order by the timestamp.", pred(_img_t1)),
        ("git-updated", "Image automation committed the newest tag to Git",
         "ImageUpdateAutomation only rewrites lines that carry a setter marker comment: `# {\"$imagepolicy\": \"flux-system:frontend\"}`.", pred(_img_t2)),
        ("cluster-updated", "The frontend Deployment runs the newest tag and is Healthy",
         "Flux's Kustomization applies the automation's commit.", pred(_img_t3)),
    ],
    constraints=[pred(_img_ordering), pred(_img_alive)],
    limitations=["Tag lists come from the lab registry; semver ranges support ^, ~, >=, <=, > and < without pre-release matching."],
)


# ── 7. a GitRepository that never becomes ready ────────────────────────────────────────

SOURCES = '''apiVersion: source.toolkit.fluxcd.io/v1
kind: GitRepository
metadata:
  name: apps
  namespace: flux-system
spec:
  interval: 5m
  url: ssh://git@git.fixitlab.internal/fixitlab/app-manifests
  ref:
    branch: main
'''
INFRA_KS = '''apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: infra
  namespace: flux-system
spec:
  interval: 10m
  path: ./infra
  prune: true
  sourceRef:
    kind: GitRepository
    name: flux-system
'''
APPS_KS2 = '''apiVersion: kustomize.toolkit.fluxcd.io/v1
kind: Kustomization
metadata:
  name: apps
  namespace: flux-system
spec:
  interval: 10m
  path: ./deploy
  prune: true
  wait: true
  dependsOn:
    - name: infra
  targetNamespace: billing
  sourceRef:
    kind: GitRepository
    name: apps
'''
BILLING_DEP = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: billing
  labels:
    app: billing
spec:
  replicas: 2
  selector:
    matchLabels:
      app: billing
  template:
    metadata:
      labels:
        app: billing
    spec:
      containers:
        - name: billing
          image: registry.fixitlab.local/billing:1.2.0
          readinessProbe:
            httpGet:
              path: /health
              port: 8080
'''
REMOTE_URL = "https://github.com/fixitlab/app-manifests"


def _src_setup(state: dict) -> None:
    files = {"clusters/prod/flux-system/gotk-sync.yaml": ROOT_COPY, "clusters/prod/sources.yaml": SOURCES, "clusters/prod/infra.yaml": INFRA_KS,
             "clusters/prod/apps.yaml": APPS_KS2, "infra/namespaces.yaml": "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: billing\n"}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "flux-system")))
    cl.add_image(state, "registry.fixitlab.local/billing", "1.2.0", serves=["/health"], port=8080, built_from="ci")
    remote = {"private": True, "branches": ["main"], "sha": "c41d9e2",
              "files": {"deploy/kustomization.yaml": "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - deployment.yaml\n",
                        "deploy/deployment.yaml": BILLING_DEP}}
    cl.flux_bootstrap(state, remotes={REMOTE_URL: remote})
    ok, msg = kube.apply_object(state, {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "app-manifests-auth", "namespace": "flux-system"},
                                        "stringData": {"username": "git", "password": "ghp_labtoken"}}, "flux-system")
    assert ok, msg
    cl.settle(state)
    tabs(state, ["flux", "code", "cluster"], "flux")


def _src(p: P, name: str) -> dict | None:
    return next((o for o in gitops._flux_objs(p.s, "GitRepository") if o["metadata"]["name"] == name), None)


def _ks(p: P, name: str) -> dict | None:
    return next((o for o in gitops._flux_objs(p.s, "Kustomization") if o["metadata"]["name"] == name), None)


def _src_t1(p: P):
    g = _src(p, "apps")
    if g is None:
        return False, "The GitRepository 'apps' was removed"
    st = g.get("status") or {}
    return bool(st.get("ready")), (st.get("message") or "The GitRepository has not reconciled yet")


def _src_t2(p: P):
    k = _ks(p, "apps")
    st = (k or {}).get("status") or {}
    if not st.get("ready"):
        return False, f"Kustomization apps is not ready: {st.get('message', '')}"
    if "c41d9e2" not in str(st.get("revision", "")):
        return False, "Kustomization apps did not apply the app-manifests revision"
    return True, ""


def _src_t3(p: P):
    st = p.status("billing", "Deployment", "billing")
    return (st["health"] == "Healthy"), f"Deployment billing is {st['health']}: {st.get('reason', '')}"


def _src_keep(p: P):
    for name in ("infra", "flux-system"):
        k = _ks(p, name)
        if k is None or not (k.get("status") or {}).get("ready"):
            return False, f"Kustomization {name} is not ready: the ticket is only about the apps source"
    g = _src(p, "apps")
    if g is None or (g.get("spec") or {}).get("suspend"):
        return False, "The apps source was removed or suspended"
    if g["spec"].get("url", "").removesuffix(".git") != REMOTE_URL:
        return False, "The source must point at the app-manifests repository"
    k = _ks(p, "apps")
    if k is None or (k.get("spec") or {}).get("suspend") or not (k["spec"].get("dependsOn")):
        return False, "The apps Kustomization was suspended or lost its dependency on infra"
    return True, ""


LABS.register(
    "gitops-flux-source-timeout", title="Flux GitRepository 'apps' fails with a timeout and nothing deploys",
    ticket="`flux get sources git` shows the `apps` GitRepository failing, and the `apps` Kustomization that depends on it never reconciles, so the billing service is not deployed. "
           "Fix the source in Git (Flux applies clusters/prod from the flux-system repository). The app-manifests repository is private.",
    setup=_src_setup,
    tasks=[
        ("source-ready", "The GitRepository `apps` is Ready",
         "Read the status message. The URL scheme and host decide whether the cluster can reach the repository at all; then authentication decides whether it may read it.", pred(_src_t1)),
        ("kustomization-ready", "The `apps` Kustomization applies the app-manifests revision",
         "Once the source has an artifact, the Kustomization builds ./deploy from it. It also waits for its dependency to be ready.", pred(_src_t2)),
        ("billing-running", "The billing Deployment is Healthy",
         "Check the Cluster tab; the namespace comes from the infra Kustomization.", pred(_src_t3)),
    ],
    constraints=[pred(_src_keep)],
    limitations=["Remotes are fixtures: one reachable HTTPS repository that requires a secretRef. SSH keys, known_hosts and proxy settings are not modelled."],
)


# ── 8. promote the version staging proved to prod ──────────────────────────────────────

CK_BASE = {
    "base/kustomization.yaml": "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - deployment.yaml\n  - service.yaml\n",
    "base/deployment.yaml": '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: checkout-api
  labels:
    app: checkout-api
spec:
  replicas: 1
  selector:
    matchLabels:
      app: checkout-api
  template:
    metadata:
      labels:
        app: checkout-api
    spec:
      containers:
        - name: api
          image: registry.fixitlab.local/checkout:1.0.0
          readinessProbe:
            httpGet:
              path: /health
              port: 8080
''',
    "base/service.yaml": "apiVersion: v1\nkind: Service\nmetadata:\n  name: checkout-api\nspec:\n  selector:\n    app: checkout-api\n  ports:\n    - port: 80\n      targetPort: 8080\n",
}
CK_STAGING = '''apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
namespace: checkout-staging
resources:
  - ../../base
images:
  - name: registry.fixitlab.local/checkout
    newTag: 2.5.0
replicas:
  - name: checkout-api
    count: 1
'''
CK_PROD = '''apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
namespace: checkout-prod
resources:
  - ../../base
images:
  - name: registry.fixitlab.local/checkout
    newTag: 2.4.1
replicas:
  - name: checkout-api
    count: 6
'''
CK_IMAGE = "registry.fixitlab.local/checkout"


def _promo_setup(state: dict) -> None:
    files = {**CK_BASE, "environments/staging/kustomization.yaml": CK_STAGING, "environments/prod/kustomization.yaml": CK_PROD}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "checkout-staging", "checkout-prod")))
    for t in ("1.0.0", "2.4.1", "2.5.0", "2.6.0-rc1", "latest"):
        cl.add_image(state, CK_IMAGE, t, serves=["/health"], port=8080, built_from="ci")
    cl.argo_app(state, "checkout-staging", "environments/staging", "checkout-staging", auto={"prune": True, "selfHeal": True})
    cl.argo_app(state, "checkout-prod", "environments/prod", "checkout-prod")
    from . import cicd_gitops
    cicd_gitops.sync(state, "checkout-prod", trigger="manual")
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster", "registry"], "argocd")


def _staging_tag(p: P) -> str:
    o = p.obj("checkout-staging", "Deployment", "checkout-api")
    st = p.status("checkout-staging", "Deployment", "checkout-api")
    return container(o).get("image", "").rsplit(":", 1)[-1] if st["health"] == "Healthy" else ""


def _prod_overlay(p: P) -> dict:
    k, _ = repo.parse(p.file("environments/prod/kustomization.yaml") or "")
    return k if isinstance(k, dict) else {}


def _promo_t1(p: P):
    want = _staging_tag(p)
    if not want:
        return False, "Staging is not Healthy, so there is no verified version to promote"
    imgs = _prod_overlay(p).get("images") or []
    tag = next((str(i.get("newTag")) for i in imgs if i.get("name") == CK_IMAGE), "")
    if tag != want:
        return False, f"The prod overlay pins {tag or 'nothing'}; staging has proven {want} (not a release candidate, not latest, not what you guess is newest)"
    return True, ""


def _promo_t2(p: P):
    st = app_status(p, "checkout-prod")
    if st.get("sync") != "Synced" or st.get("health") != "Healthy":
        return False, f"checkout-prod is {st.get('sync')}/{st.get('health')}: git changes reach prod only when its application is synced"
    o = p.obj("checkout-prod", "Deployment", "checkout-api")
    if container(o).get("image", "").rsplit(":", 1)[-1] != _staging_tag(p):
        return False, "Prod is not running the version staging proved"
    return True, ""


def _promo_t3(p: P):
    ok, why = _promo_t1(p)
    if not ok:
        return False, "Promote the version first"
    k = _prod_overlay(p)
    reps = {r.get("name"): r.get("count") for r in k.get("replicas") or []}
    if reps.get("checkout-api") != 6:
        return False, "The prod overlay lost its 6 replicas: staging's size must not leak into prod"
    if k.get("namespace") != "checkout-prod":
        return False, "The prod overlay's namespace changed"
    for path, text in CK_BASE.items():
        if p.file(path) != text:
            return False, f"{path} was edited: base changes affect staging and prod alike. Promote through the prod overlay only"
    live = p.obj("checkout-prod", "Deployment", "checkout-api")
    return (live["spec"].get("replicas") == 6), "Prod does not run 6 replicas"


def _promo_keep(p: P):
    if p.file("environments/staging/kustomization.yaml") != CK_STAGING:
        return False, "The staging overlay was changed: promotion moves a version into prod, it does not touch staging"
    return (bool(_staging_tag(p)) and _staging_tag(p) == "2.5.0"), "Staging must keep running the proven 2.5.0"


LABS.register(
    "gitops-promote-staging-to-prod", title="Promote the version staging has proven to production",
    ticket="checkout-api 2.5.0 has soaked in staging for a week. Release management asks you to promote it to prod through Git, the way every change reaches prod. "
           "Prod keeps its own size and namespace; staging must not change.",
    setup=_promo_setup,
    tasks=[
        ("overlay-promoted", "The prod overlay pins exactly the version that runs Healthy in staging",
         "Read what staging runs from the Cluster tab or its application; the registry also holds a newer release candidate and `latest`, which nobody tested.", pred(_promo_t1)),
        ("prod-synced", "checkout-prod is Synced and Healthy on the promoted version",
         "The prod application has no automated sync by design: after the commit, review the diff and sync it.", pred(_promo_t2)),
        ("prod-intact", "Prod keeps its 6 replicas, its namespace and the shared base",
         "Environment differences live in the overlay: replicas and namespace are prod's own.", pred(_promo_t3)),
    ],
    constraints=[pred(_promo_keep)],
    limitations=["Promotion is a direct commit to the prod overlay; pull-request review and image-digest pinning are not modelled."],
)

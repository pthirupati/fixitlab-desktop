"""Graded GitOps labs, wave 2 (part 2): ApplicationSets, external secrets, Flux (dependsOn, suspend, HelmRelease, SOPS, image automation), Kustomize patches and Helm sources in Argo CD."""

from __future__ import annotations

import base64
import json

from . import cicd_gitops
from . import cicd_kube as kube
from . import cicd_labs as cl
from . import cicd_repo as repo
from .cicd_graded import P, pred
from .cicd_labs import LABS
from .cicd_labs_gitops import app_of, app_status, container, manifest, tabs
from .cicd_labs_w2_gitops import REG, REPO_URL, SERVER, _project, auto_of, deployment, image, live_image, options_of, service


def flux_obj(p: P, kind: str, name: str, ns: str = "flux-system") -> dict | None:
    return p.obj(ns, kind, name)


def flux_status(p: P, kind: str, name: str, ns: str = "flux-system") -> dict:
    return (flux_obj(p, kind, name, ns) or {}).get("status") or {}


def flux_ready(p: P, kind: str, name: str, ns: str = "flux-system") -> tuple[bool, str]:
    o = flux_obj(p, kind, name, ns)
    if o is None:
        return False, f"{kind} {name} does not exist"
    st = o.get("status") or {}
    if (o.get("spec") or {}).get("suspend"):
        return False, f"{kind} {name} is suspended"
    return bool(st.get("ready")), st.get("message", "not reconciled yet")


# ── 11. ApplicationSet template parameters ─────────────────────────────────────────────────

APPSET = f'''apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: orders
  namespace: argocd
spec:
  generators:
    - list:
        elements:
          - env: dev
            namespace: orders-dev
            revision: main
          - env: staging
            namespace: orders-staging
            revision: main
          - env: prod
            namespace: orders-prod
  template:
    metadata:
      name: '{{{{cluster}}}}-orders'
    spec:
      project: default
      source:
        repoURL: {REPO_URL}
        targetRevision: '{{{{revision}}}}'
        path: 'apps/orders/overlays/{{{{env}}}}'
      destination:
        server: {SERVER}
        namespace: '{{{{namespace}}}}'
      syncPolicy:
        automated:
          prune: true
          selfHeal: true
        syncOptions:
          - CreateNamespace=true
'''
ROOT_APP = (f"apiVersion: argoproj.io/v1alpha1\nkind: Application\nmetadata:\n  name: platform\n  namespace: argocd\nspec:\n  project: default\n  source:\n    repoURL: {REPO_URL}\n"
            f"    targetRevision: main\n    path: platform/appsets\n  destination:\n    server: {SERVER}\n    namespace: argocd\n")


def _appset_files() -> dict[str, str]:
    files = {"platform/appsets/orders.yaml": APPSET, "apps/orders/base/deployment.yaml": deployment("orders", "ns", f"{REG}/orders:2.0.0"),
             "apps/orders/base/service.yaml": service("orders", "ns"),
             "apps/orders/base/kustomization.yaml": "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - deployment.yaml\n  - service.yaml\n"}
    for env in ("dev", "staging", "prod"):
        files[f"apps/orders/overlays/{env}/kustomization.yaml"] = (f"apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nnamespace: orders-{env}\nresources:\n  - ../../base\n"
                                                                 f"replicas:\n  - name: orders\n    count: {1 if env != 'prod' else 3}\n")
    return files


def _appset_setup(state: dict) -> None:
    state.clear()
    state.update(cl.gitops_world(_appset_files(), namespaces=("default", "kube-system", "argocd")))
    image(state, "orders", ("2.0.0",))
    cl.argo_app(state, "platform", "platform/appsets", "argocd", auto={"prune": True, "selfHeal": True})
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _appset_apps(p: P) -> list[str]:
    return sorted(n for n, a in p.s["argo"]["apps"].items() if (a.get("owner") or "").startswith("appset:"))


def _appset_t1(p: P):
    got = _appset_apps(p)
    if not got:
        st = ((p.obj("argocd", "ApplicationSet", "orders") or {}).get("status") or {}).get("message", "the ApplicationSet has not been applied yet")
        return False, f"The ApplicationSet generated no Applications: {st}"[:260]
    return True, ""


def _appset_t2(p: P):
    want = {"dev-orders", "staging-orders", "prod-orders"}
    got = set(_appset_apps(p))
    if got != want:
        msg = ((p.obj("argocd", "ApplicationSet", "orders") or {}).get("status") or {}).get("message", "")
        return False, f"Generated {sorted(got) or 'nothing'}; expected {sorted(want)}. {msg}"[:280]
    return True, ""


def _appset_t3(p: P):
    for n in ("dev-orders", "staging-orders", "prod-orders", "platform"):
        st = app_status(p, n) if n in p.s["argo"]["apps"] else {}
        if st.get("sync") != "Synced" or st.get("health") != "Healthy":
            return False, f"{n} is {st.get('sync', 'missing')} / {st.get('health', 'missing')}"
    return True, ""


def _appset_keep(p: P):
    aset = manifest(p, "platform/appsets/orders.yaml", "ApplicationSet")
    els = (((aset or {}).get("spec") or {}).get("generators") or [{}])[0].get("list", {}).get("elements") or []
    if sorted(e.get("env") for e in els) != ["dev", "prod", "staging"]:
        return False, "An environment was removed from the generator instead of fixing the template"
    if not auto_of(p, "platform"):
        return False, "The platform application's automated sync was turned off"
    return True, ""


LABS.register(
    "gitops-argocd-applicationset-template-params", title="The orders ApplicationSet creates no Applications, then everything but prod",
    ticket="The orders ApplicationSet should create dev-orders, staging-orders and prod-orders from a list generator. Nothing appears. Read the ApplicationSet's status, fix its template in Git "
           "(the platform application applies it), and fix what each environment needs.",
    setup=_appset_setup,
    tasks=[
        ("apps-generated", "The ApplicationSet generates Applications", "Open the ApplicationSet on the Argo CD tab: its status names the invalid application name. Template parameters must match the keys of the generator's elements.", pred(_appset_t1)),
        ("all-environments", "dev-orders, staging-orders and prod-orders all exist",
         "Once the name works, one environment may still be missing: a parameter the template uses must be provided by every element.", pred(_appset_t2)),
        ("all-synced", "All three generated applications and the platform app are Synced and Healthy", "Each generated application has its own sync policy from the template.", pred(_appset_t3)),
    ],
    constraints=[pred(_appset_keep)],
    limitations=["ApplicationSet generators modelled: list and git directories; templates use {{param}} (fasttemplate style). Unresolved parameters stay as literal text, as in Argo CD."],
)


# ── 12. ExternalSecret that cannot find its store or its key ──────────────────────────────

SECRET_STORE = ("apiVersion: external-secrets.io/v1beta1\nkind: SecretStore\nmetadata:\n  name: vault\n  namespace: orders\nspec:\n  provider:\n    vault:\n      server: https://vault.fixitlab.internal\n"
                "      path: secret\n")
EXTERNAL_SECRET = ("apiVersion: external-secrets.io/v1beta1\nkind: ExternalSecret\nmetadata:\n  name: orders-db\n  namespace: orders\nspec:\n  refreshInterval: 1h\n  secretStoreRef:\n"
                   "    name: vault-backend\n    kind: SecretStore\n  target:\n    name: orders-db\n  data:\n    - secretKey: username\n      remoteRef:\n        key: secret/orders/db-creds\n"
                   "        property: username\n    - secretKey: password\n      remoteRef:\n        key: secret/orders/db-creds\n        property: password\n")


def _eso_setup(state: dict) -> None:
    dep = deployment("orders", "orders", f"{REG}/orders:2.0.0", env_from="          envFrom:\n            - secretRef:\n                name: orders-db\n")
    files = {"apps/orders/deployment.yaml": dep, "apps/orders/service.yaml": service("orders", "orders"), "apps/orders/secretstore.yaml": SECRET_STORE,
             "apps/orders/externalsecret.yaml": EXTERNAL_SECRET}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "orders")))
    image(state, "orders", ("2.0.0",))
    state["external_store"] = {"vault": {"secret/orders/db": {"username": "orders", "password": "lab-db-pass-91"}}}
    cl.argo_app(state, "orders", "apps/orders", "orders", auto={"prune": True, "selfHeal": True})
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _eso_t1(p: P):
    es = p.obj("orders", "ExternalSecret", "orders-db")
    msg = ((es or {}).get("status") or {}).get("message", "")
    if es is None or "secretstore" in msg:
        return False, msg or "The ExternalSecret is not in the cluster"
    return True, ""


def _eso_t2(p: P):
    es = p.obj("orders", "ExternalSecret", "orders-db")
    st = (es or {}).get("status") or {}
    if not st.get("ready"):
        return False, st.get("message", "The ExternalSecret is not ready")
    sec = p.obj("orders", "Secret", "orders-db")
    if sec is None or set(sec.get("data") or {}) != {"username", "password"}:
        return False, "The Secret orders-db was not created with username and password"
    return True, ""


def _eso_t3(p: P):
    st = app_status(p, "orders")
    return st.get("sync") == "Synced" and st.get("health") == "Healthy", f"orders is {st.get('sync')} / {st.get('health')}"


def _eso_keep(p: P):
    es = manifest(p, "apps/orders/externalsecret.yaml", "ExternalSecret")
    keys = {d.get("secretKey") for d in ((es or {}).get("spec") or {}).get("data") or []}
    if keys != {"username", "password"}:
        return False, "The ExternalSecret must still provide username and password"
    if manifest(p, "apps/orders/secretstore.yaml", "SecretStore") is None:
        return False, "The SecretStore was removed"
    plain = [path for path, text in p.files().items() if "lab-db-pass-91" in text]
    if plain or any(o.get("kind") == "Secret" for o in repo.parse_all(p.file("apps/orders/externalsecret.yaml") or "")[0] if isinstance(o, dict)):
        return False, "The database password was committed to Git: the point of the ExternalSecret is that it never is"
    return True, ""


LABS.register(
    "gitops-externalsecret-store-and-key", title="orders cannot start: its ExternalSecret never becomes ready",
    ticket="The orders pods are stuck because the Secret orders-db does not exist. It should be created by the ExternalSecret from Vault. Read the ExternalSecret's status, fix its manifest in Git, "
           "and do not put the password in Git.",
    setup=_eso_setup,
    tasks=[
        ("store-found", "The ExternalSecret finds its SecretStore", "Read the status message: it names the store it looked for. The SecretStore manifest defines its own name.", pred(_eso_t1)),
        ("secret-synced", "The ExternalSecret is ready and the Secret has username and password", "After the store resolves, the provider may not know the key: compare `remoteRef.key` with the secrets Vault holds (the SecretStore's path).", pred(_eso_t2)),
        ("app-healthy", "orders is Synced and Healthy", "Pods start as soon as the Secret exists.", pred(_eso_t3)),
    ],
    constraints=[pred(_eso_keep)],
    limitations=["External Secrets Operator is modelled: stores are matched by name and namespace, remote keys and properties come from a table the lab owns; no Vault is contacted."],
)


# ── Flux scaffolding ───────────────────────────────────────────────────────────────────────

def ks_yaml(name: str, path: str, *, depends: list[str] | None = None, wait: bool = False, extra: str = "", suspend: bool = False) -> str:
    dep = "  dependsOn:\n" + "".join(f"    - name: {d}\n" for d in depends) if depends else ""
    return (f"apiVersion: kustomize.toolkit.fluxcd.io/v1\nkind: Kustomization\nmetadata:\n  name: {name}\n  namespace: flux-system\nspec:\n  interval: 10m\n  path: {path}\n  prune: true\n"
            f"{'  wait: true\n' if wait else ''}{'  suspend: true\n' if suspend else ''}{dep}  sourceRef:\n    kind: GitRepository\n    name: flux-system\n{extra}")


def flux_world(files: dict[str, str], namespaces=("default", "kube-system")) -> dict:
    state = cl.gitops_world(files, namespaces=namespaces)
    cl.flux_bootstrap(state)
    return state


# ── 13. dependsOn typo and the dependency's own broken path ──────────────────────────────────

def _fdep_files() -> dict[str, str]:
    return {
        "clusters/prod/infrastructure.yaml": ks_yaml("infra-controllers", "./infrastucture", wait=True),
        "clusters/prod/apps.yaml": ks_yaml("apps", "./apps", depends=["infra-controler"]),
        "infrastructure/namespace.yaml": "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: ingress\n",
        "infrastructure/ingress.yaml": deployment("ingress-controller", "ingress", f"{REG}/ingress:1.0.0"),
        "apps/orders.yaml": deployment("orders", "default", f"{REG}/orders:2.0.0") + "---\n" + service("orders", "default"),
    }


def _fdep_setup(state: dict) -> None:
    state.clear()
    state.update(flux_world(_fdep_files(), namespaces=("default", "kube-system", "flux-system", "ingress")))
    image(state, "ingress", ("1.0.0",))
    image(state, "orders", ("2.0.0",))
    cl.settle(state)
    tabs(state, ["flux", "code", "cluster"], "flux")


def _fdep_t1(p: P):
    ok, msg = flux_ready(p, "Kustomization", "infra-controllers")
    return ok, f"infra-controllers: {msg}"[:260]


def _fdep_t2(p: P):
    ok, msg = flux_ready(p, "Kustomization", "apps")
    return ok, f"apps: {msg}"[:260]


def _fdep_t3(p: P):
    for ns, n in (("ingress", "ingress-controller"), ("default", "orders")):
        st = p.status(ns, "Deployment", n)
        if st["health"] != "Healthy":
            return False, f"{n} is {st['health']}"
    return True, ""


def _fdep_keep(p: P):
    apps = manifest(p, "clusters/prod/apps.yaml", "Kustomization")
    if not ((apps or {}).get("spec") or {}).get("dependsOn"):
        return False, "dependsOn was removed from apps: it must keep waiting for the infrastructure"
    infra = manifest(p, "clusters/prod/infrastructure.yaml", "Kustomization")
    if not ((infra or {}).get("spec") or {}).get("wait"):
        return False, "`wait: true` was removed from infra-controllers: dependents rely on its health"
    return True, ""


LABS.register(
    "gitops-flux-dependson-typo-and-path", title="apps never reconciles: dependency not found, and the dependency itself fails",
    ticket="The apps Kustomization waits for infra-controllers and never starts; `flux get kustomizations` shows it blocked. Fix the chain in Git, in order: what apps waits on, and the dependency itself.",
    setup=_fdep_setup,
    tasks=[
        ("infra-ready", "infra-controllers is Ready", "Read its message on the Flux tab: `kustomize build` cannot find the path. Compare it with the folders in the repository.", pred(_fdep_t1)),
        ("apps-ready", "apps is Ready", "apps is blocked on a dependency 'not found': the name in `dependsOn` must be exactly the name of the Kustomization.", pred(_fdep_t2)),
        ("workloads", "ingress-controller and orders are Healthy", "Both Kustomizations apply their workloads once the chain is unblocked.", pred(_fdep_t3)),
    ],
    constraints=[pred(_fdep_keep)],
    limitations=["Flux controllers reconcile as soon as anything changes (intervals are compressed); dependencies block until Ready, exactly by name and namespace."],
)


# ── 14. Kustomization suspended in Git ─────────────────────────────────────────────────────

def _fsus_files(suspended: bool = True) -> dict[str, str]:
    return {
        "clusters/prod/apps.yaml": ks_yaml("apps", "./apps", wait=True, suspend=suspended),
        "apps/orders.yaml": deployment("orders", "orders", f"{REG}/orders:2.7.0") + "---\n" + service("orders", "orders"),
    }


def _fsus_setup(state: dict) -> None:
    state.clear()
    state.update(flux_world(_fsus_files(), namespaces=("default", "kube-system", "flux-system", "orders")))
    image(state, "orders", ("2.7.0", "2.8.0"))
    cl.settle(state)
    # while apps was suspended for an incident, two releases were merged
    repo.commit(state["repo"], "main", {"apps/orders.yaml": deployment("orders", "orders", f"{REG}/orders:2.8.0") + "---\n" + service("orders", "orders-v2")}, "release: orders 2.8.0 (with a v2 service)", "alice")
    cl.settle(state)
    tabs(state, ["flux", "code", "cluster"], "flux")


def _fsus_t1(p: P):
    ks = manifest(p, "clusters/prod/apps.yaml", "Kustomization")
    if ((ks or {}).get("spec") or {}).get("suspend"):
        return False, "Git still declares `suspend: true` for apps: `flux resume` on the cluster is put back by the root Kustomization, which applies Git"
    return True, ""


def _fsus_t2(p: P):
    ok, msg = flux_ready(p, "Kustomization", "apps")
    return ok, f"apps: {msg}"[:260]


def _fsus_t3(p: P):
    img = live_image(p, "orders", "orders")
    if not img.endswith(":2.8.0"):
        return False, f"orders runs {img or 'nothing'}, not 2.8.0"
    st = p.status("orders", "Deployment", "orders")
    return st["health"] == "Healthy", f"orders is {st['health']}"


def _fsus_keep(p: P):
    ks = manifest(p, "clusters/prod/apps.yaml", "Kustomization")
    if not ((ks or {}).get("spec") or {}).get("prune") or not ((ks or {}).get("spec") or {}).get("wait"):
        return False, "prune and wait were removed from the apps Kustomization"
    return True, ""


LABS.register(
    "gitops-flux-suspended-in-git", title="Releases are merged but production still runs 2.7.0: apps is suspended",
    ticket="During an incident someone suspended the apps Kustomization by committing `suspend: true`. The incident is over, two releases have merged since, and production still runs 2.7.0. "
           "Resume reconciliation the way that sticks, then deal with whatever the backlog contains.",
    setup=_fsus_setup,
    tasks=[
        ("not-suspended-in-git", "Git no longer declares apps as suspended", "`flux resume` changes the cluster object, but the root Kustomization re-applies Git every time: the source of truth is the file.", pred(_fsus_t1)),
        ("apps-ready", "apps is Ready", "Reconciling the backlog applies two releases at once. Read the message if it fails: one of them has a manifest problem.", pred(_fsus_t2)),
        ("release-live", "orders runs 2.8.0 and is Healthy", "The Deployment follows the newest commit once apps reconciles.", pred(_fsus_t3)),
    ],
    constraints=[pred(_fsus_keep)],
    limitations=["Resuming with `flux resume` is modelled as a cluster edit; the parent Kustomization reapplies Git's version of the object, so a suspend that Git declares comes back."],
)


# ── 15. HelmRelease: chart version, then required values ───────────────────────────────────

HR_REPO = ("apiVersion: source.toolkit.fluxcd.io/v1\nkind: HelmRepository\nmetadata:\n  name: fixitlab\n  namespace: flux-system\nspec:\n  interval: 1h\n"
           "  url: https://charts.fixitlab.local\n")
HR_RELEASE = ("apiVersion: helm.toolkit.fluxcd.io/v2\nkind: HelmRelease\nmetadata:\n  name: orders\n  namespace: flux-system\nspec:\n  interval: 10m\n  releaseName: orders\n"
              "  targetNamespace: orders\n  install:\n    createNamespace: true\n  chart:\n    spec:\n      chart: orders\n      version: '1.5.x'\n      sourceRef:\n        kind: HelmRepository\n"
              "        name: fixitlab\n  values:\n    replicaCount: 3\n    env: production\n    host: orders.fixitlab.local\n")


def _chart_versions() -> dict:
    from .cicd_labs_w2_helm import CHART_YAML, CONFIGMAP_TPL, DEPLOYMENT_TPL, SERVICE_TPL, VALUES
    out = {}
    for ver in ("1.0.0", "1.1.0", "1.2.0"):
        out[ver] = {"Chart.yaml": CHART_YAML.replace("0.3.0", ver), "values.yaml": VALUES, "templates/deployment.yaml": DEPLOYMENT_TPL, "templates/service.yaml": SERVICE_TPL,
                    "templates/configmap.yaml": CONFIGMAP_TPL}
    return out


def _fhr_setup(state: dict) -> None:
    files = {"clusters/prod/helmrepository.yaml": HR_REPO, "clusters/prod/helmrelease.yaml": HR_RELEASE}
    state.clear()
    state.update(flux_world(files, namespaces=("default", "kube-system", "flux-system")))
    state["flux"]["helm_repos"] = {"https://charts.fixitlab.local": {"charts": {"orders": _chart_versions()}}}
    image(state, "app", ("2.4.0",))
    cl.settle(state)
    tabs(state, ["flux", "helm", "code", "cluster"], "flux")


def _fhr_t1(p: P):
    msg = flux_status(p, "HelmRelease", "orders").get("message", "")
    if "HelmChart" in msg:
        return False, msg[:260]
    return True, ""


def _fhr_t2(p: P):
    ok, msg = flux_ready(p, "HelmRelease", "orders")
    return ok, msg[:260]


def _fhr_t3(p: P):
    dep = p.obj("orders", "Deployment", "orders")
    if dep is None:
        return False, "The chart's Deployment is not in the orders namespace"
    st = p.status("orders", "Deployment", "orders")
    cm = p.obj("orders", "ConfigMap", "orders-config")
    if int(dep["spec"].get("replicas", 0)) != 3 or (cm or {}).get("data", {}).get("APP_ENV") != "production":
        return False, "The release does not use the values of the HelmRelease (3 replicas, APP_ENV=production)"
    return st["health"] == "Healthy", f"orders is {st['health']}"


def _fhr_keep(p: P):
    hr = manifest(p, "clusters/prod/helmrelease.yaml", "HelmRelease")
    v = ((hr or {}).get("spec") or {}).get("values") or {}
    if v.get("replicaCount") != 3 or v.get("env") != "production":
        return False, "The HelmRelease's production values were changed"
    spec = (((hr or {}).get("spec") or {}).get("chart") or {}).get("spec") or {}
    if str(spec.get("version", "")).strip() in ("", "*", ">=0.0.0"):
        return False, "The chart version must stay pinned to a range: an unpinned chart upgrades by itself"
    return True, ""


LABS.register(
    "gitops-flux-helmrelease-chart-and-values", title="HelmRelease orders is not ready: no chart version found, then 'image.tag is required'",
    ticket="The orders HelmRelease never installs. Fix it in Git: first what it asks the Helm repository for, then what the chart needs from its values. Keep the chart pinned to a range.",
    setup=_fhr_setup,
    tasks=[
        ("chart-found", "Flux finds the chart in the Helm repository", "Read the HelmRelease message: it names the chart and the version range. The repository serves 1.0.0, 1.1.0 and 1.2.0.", pred(_fhr_t1)),
        ("release-installed", "The HelmRelease is Ready (the release installed)", "The chart refuses to render without a value. Read the message: it names the value. Add it under `spec.values`, then use the Reconcile button.", pred(_fhr_t2)),
        ("workload", "orders runs with the HelmRelease's values and is Healthy", "Check the Cluster tab and the Helm tab for the release revision.", pred(_fhr_t3)),
    ],
    constraints=[pred(_fhr_keep)],
    limitations=["Helm repositories are tables in the lab (chart name, versions, files). HelmRelease installs with the lab's Helm: failed installs wait for `flux reconcile` before they are retried."],
)


# ── 16. SOPS: decryption not configured, then the wrong key ────────────────────────────────

def _enc(value: str) -> str:
    return f"ENC[AES256_GCM,data:{base64.b64encode(value.encode()).decode()},iv:x,tag:y,type:str]"


KEY_ID = "9f3c27a5d1"
SOPS_SECRET = (f"apiVersion: v1\nkind: Secret\nmetadata:\n  name: orders-db\n  namespace: orders\nstringData:\n  username: {_enc('orders')}\n  password: {_enc('lab-sops-plain-77')}\n"
               f"sops:\n  age:\n    - recipient: age1{KEY_ID}\n      enc: |\n        -----BEGIN AGE ENCRYPTED FILE-----\n        lab\n        -----END AGE ENCRYPTED FILE-----\n  version: 3.9.0\n")


def _age_secret(name: str, key_id: str) -> dict:
    raw = base64.b64encode(f"AGE-SECRET-KEY-{key_id.upper()}".encode()).decode()
    return {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": name, "namespace": "flux-system"}, "data": {"age.agekey": raw}}


def _sops_setup(state: dict) -> None:
    dep = deployment("orders", "orders", f"{REG}/orders:2.0.0", env_from="          envFrom:\n            - secretRef:\n                name: orders-db\n")
    files = {"clusters/prod/apps.yaml": ks_yaml("apps", "./apps"), "apps/orders/secret.enc.yaml": SOPS_SECRET, "apps/orders/deployment.yaml": dep,
             "apps/orders/service.yaml": service("orders", "orders")}
    state.clear()
    state.update(flux_world(files, namespaces=("default", "kube-system", "flux-system", "orders")))
    image(state, "orders", ("2.0.0",))
    kube.apply_object(state, _age_secret("sops-age", "11aa22bb33"), "flux-system")
    kube.apply_object(state, _age_secret("sops-age-prod", KEY_ID), "flux-system")
    cl.settle(state)
    tabs(state, ["flux", "code", "cluster"], "flux")


def _sops_dec(p: P) -> dict:
    ks = manifest(p, "clusters/prod/apps.yaml", "Kustomization")
    return ((ks or {}).get("spec") or {}).get("decryption") or {}


def _sops_t1(p: P):
    d = _sops_dec(p)
    if d.get("provider") != "sops" or not (d.get("secretRef") or {}).get("name"):
        return False, "The apps Kustomization has no `spec.decryption` with provider sops and a secretRef: encrypted files are applied as they are"
    return True, ""


def _sops_t2(p: P):
    ok, msg = flux_ready(p, "Kustomization", "apps")
    if not ok:
        return False, msg[:300]
    sec = p.obj("orders", "Secret", "orders-db")
    if sec is None:
        return False, "The decrypted Secret orders-db was not created"
    return True, ""


def _sops_t3(p: P):
    st = p.status("orders", "Deployment", "orders")
    return st["health"] == "Healthy", f"orders is {st['health']}: {st.get('reason', '')}"


def _sops_keep(p: P):
    if "sops:" not in (p.file("apps/orders/secret.enc.yaml") or "") or "ENC[" not in (p.file("apps/orders/secret.enc.yaml") or ""):
        return False, "secret.enc.yaml is no longer SOPS-encrypted"
    if any("lab-sops-plain-77" in text for text in p.files().values()):
        return False, "The decrypted password was committed to Git"
    return True, ""


LABS.register(
    "gitops-flux-sops-decryption", title="orders cannot start: the SOPS-encrypted Secret is applied as it is, then cannot be decrypted",
    ticket="Secrets live in Git encrypted with SOPS and age. The apps Kustomization rejects secret.enc.yaml, and after the first fix it still cannot decrypt it. "
           "Configure decryption, pick the right key, and never commit the plain value.",
    setup=_sops_setup,
    tasks=[
        ("decryption-configured", "The apps Kustomization declares SOPS decryption with a key Secret", "kustomize-controller only decrypts when `spec.decryption.provider: sops` and `secretRef` are set. Read the apply error: it names the unknown field `sops`.", pred(_sops_t1)),
        ("decrypted", "apps is Ready and the Secret orders-db exists", "The error now names the file and says no age identity matches: compare the recipient inside the file with the key Secrets in flux-system (there are two).", pred(_sops_t2)),
        ("running", "orders is Healthy", "The pod starts once the Secret exists.", pred(_sops_t3)),
    ],
    constraints=[pred(_sops_keep)],
    limitations=["SOPS is modelled: files with a `sops:` block are decrypted when the Kustomization's decryption secret holds the age key whose recipient is listed in the file; the ciphertext carries its plaintext in a recoverable form."],
)


# ── 17. Kustomize overlay patches ──────────────────────────────────────────────────────────

BASE_KUST = "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - deployment.yaml\n  - service.yaml\n"
PROD_KUST = f'''apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
namespace: orders
resources:
  - ../../base
patches:
  - target:
      kind: Deployment
      name: orders-ap
    patch: |-
      - op: replace
        path: /spec/replicas
        value: 3
  - target:
      kind: Deployment
      name: orders-api
    patch: |-
      - op: replace
        path: /spec/template/spec/containers/0/resources/limits
        value:
          memory: 256Mi
images:
  - name: {REG}/orders-api
    newTag: 2.4.1
'''


def _kp_setup(state: dict) -> None:
    files = {"apps/orders/base/deployment.yaml": deployment("orders-api", "orders", f"{REG}/orders-api:2.4.0", replicas=1), "apps/orders/base/service.yaml": service("orders-api", "orders"),
             "apps/orders/base/kustomization.yaml": BASE_KUST, "apps/orders/overlays/prod/kustomization.yaml": PROD_KUST}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "orders")))
    image(state, "orders-api", ("2.4.0", "2.4.1"))
    cl.argo_app(state, "orders-prod", "apps/orders/overlays/prod", "orders", auto={"prune": True, "selfHeal": True})
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _kp_t1(p: P):
    objs, err = kube.build(p.files(), "apps/orders/overlays/prod")
    return (not err), err[:260]


def _kp_t2(p: P):
    st = app_status(p, "orders-prod")
    return st.get("sync") == "Synced", f"orders-prod is {st.get('sync')}: {((st.get('conditions') or [{}])[0]).get('message', '')[:200]}"


def _kp_t3(p: P):
    dep = p.obj("orders", "Deployment", "orders-api") or {}
    c = container(dep)
    if int(dep.get("spec", {}).get("replicas", 0)) != 3 or not c.get("image", "").endswith(":2.4.1") or (c.get("resources") or {}).get("limits", {}).get("memory") != "256Mi":
        return False, f"orders-api runs {dep.get('spec', {}).get('replicas')} replica(s) of {c.get('image')} with limits {(c.get('resources') or {}).get('limits')}"
    st = app_status(p, "orders-prod")
    return st.get("health") == "Healthy", f"orders-prod is {st.get('health')}"


def _kp_keep(p: P):
    base = manifest(p, "apps/orders/base/deployment.yaml", "Deployment")
    if not base or base["spec"].get("replicas") != 1 or not container(base).get("image", "").endswith(":2.4.0"):
        return False, "The base was edited instead of the prod overlay: the base is shared by every environment"
    return True, ""


LABS.register(
    "gitops-kustomize-overlay-patch-errors", title="The prod overlay cannot build: a patch matches nothing, then another cannot apply",
    ticket="orders-prod shows a ComparisonError from kustomize. The prod overlay should run 3 replicas of 2.4.1 with a 256Mi memory limit. Fix the overlay (not the shared base); "
           "the first error may hide a second one. The Code tab can render the overlay to see what kustomize says.",
    setup=_kp_setup,
    tasks=[
        ("build-succeeds", "`kustomize build` of the prod overlay succeeds", "Use Render in the Code tab on apps/orders/overlays/prod. The error names the target that matched nothing and, after that, a path that does not exist.", pred(_kp_t1)),
        ("app-synced", "orders-prod is Synced", "Auto-sync applies the overlay as soon as it builds.", pred(_kp_t2)),
        ("prod-config-live", "orders-api runs 3 replicas of 2.4.1 with a 256Mi memory limit and is Healthy", "A JSON patch `replace` needs the path to exist; `add` creates it.", pred(_kp_t3)),
    ],
    constraints=[pred(_kp_keep)],
    limitations=["kustomize is modelled: resources, namespace, images, replicas, namePrefix/Suffix, commonAnnotations, strategic-merge and JSON 6902 patches with targets; generators and replacements are not."],
)


# ── 18. Argo CD helm source: values file path and a mutable tag parameter ──────────────────

def _chart_files() -> dict[str, str]:
    from .cicd_labs_w2_helm import CHART_YAML, CONFIGMAP_TPL, DEPLOYMENT_TPL, SERVICE_TPL, VALUES
    return {"charts/orders/Chart.yaml": CHART_YAML, "charts/orders/values.yaml": VALUES.replace('tag: ""', 'tag: "2.4.0"'), "charts/orders/templates/deployment.yaml": DEPLOYMENT_TPL,
            "charts/orders/templates/service.yaml": SERVICE_TPL, "charts/orders/templates/configmap.yaml": CONFIGMAP_TPL,
            "charts/orders/values-staging.yaml": "replicaCount: 1\nenv: staging\nhost: staging.orders.fixitlab.local\n",
            "charts/orders/values-prod.yaml": "replicaCount: 3\nenv: production\nhost: orders.fixitlab.local\n"}


def _hv_setup(state: dict) -> None:
    state.clear()
    state.update(cl.gitops_world(_chart_files(), namespaces=("default", "kube-system", "orders")))
    image(state, "app", ("2.4.0", "2.4.1"))
    cl.argo_app(state, "orders-prod", "charts/orders", "orders", auto={"prune": True, "selfHeal": True})
    src = state["argo"]["apps"]["orders-prod"]["spec"]["source"]
    src["helm"] = {"releaseName": "orders", "valueFiles": ["values-prod.yml"], "parameters": [{"name": "image.tag", "value": "latest"}]}
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _hv_src(p: P) -> dict:
    return (app_of(p, "orders-prod")["spec"].get("source") or {}).get("helm") or {}


def _hv_t1(p: P):
    for vf in _hv_src(p).get("valueFiles") or []:
        if f"charts/orders/{vf}" not in p.files():
            return False, f"The values file {vf} does not exist in charts/orders (the chart has values-prod.yaml and values-staging.yaml)"
    if "values-prod.yaml" not in (_hv_src(p).get("valueFiles") or []):
        return False, "The prod application must use values-prod.yaml"
    return True, ""


def _hv_t2(p: P):
    st = app_status(p, "orders-prod")
    cond = (st.get("conditions") or [{}])[0]
    if cond.get("message"):
        return False, cond["message"][:240]
    return st.get("sync") == "Synced", f"orders-prod is {st.get('sync')}"


def _hv_t3(p: P):
    dep = p.obj("orders", "Deployment", "orders") or {}
    cm = p.obj("orders", "ConfigMap", "orders-config") or {}
    if int(dep.get("spec", {}).get("replicas", 0)) != 3 or cm.get("data", {}).get("APP_ENV") != "production":
        return False, "orders does not run with the production values (3 replicas, APP_ENV=production)"
    st = p.status("orders", "Deployment", "orders")
    if st["health"] != "Healthy":
        return False, f"orders is {st['health']}: {st.get('reason', '')}"
    if container(dep).get("image", "").endswith(":latest"):
        return False, "orders runs a mutable :latest tag"
    return True, ""


def _hv_keep(p: P):
    files = _chart_files()
    for k in ("charts/orders/values-prod.yaml", "charts/orders/values-staging.yaml", "charts/orders/templates/deployment.yaml"):
        if p.file(k) != files[k]:
            return False, f"{k} was changed: fix the application's helm source instead"
    return True, ""


LABS.register(
    "gitops-argocd-helm-source-values", title="orders-prod renders with the wrong values file, then runs :latest",
    ticket="The prod application of the orders chart cannot render: Argo CD reports a manifest generation error. Fix the Application's helm source, not the chart or the values files, "
           "and check what image it ends up running.",
    setup=_hv_setup,
    tasks=[
        ("values-file-exists", "The Application points at the production values file that exists", "The error names the values file it could not read. Compare it with the files next to the chart.", pred(_hv_t1)),
        ("renders-and-synced", "The chart renders and orders-prod is Synced", "Auto-sync applies the rendered manifests as soon as they render.", pred(_hv_t2)),
        ("prod-config", "orders runs with production values, a pinned tag, and is Healthy", "A `helm.parameters` entry overrides the values files: `image.tag=latest` points at a tag the registry does not have.", pred(_hv_t3)),
    ],
    constraints=[pred(_hv_keep)],
    limitations=["Argo CD helm sources render with the lab's Helm: valueFiles (relative to the chart), parameters and inline values are applied in that order."],
)


# ── 19. Flux image automation: marker names the wrong policy, then commits to the wrong branch ──

IMG_DEP = deployment("orders-api", "orders", f"{REG}/orders-api:2.7.0")
IMG_DEP_MARKED = IMG_DEP.replace(f"image: {REG}/orders-api:2.7.0", f'image: {REG}/orders-api:2.7.0 # {{"$imagepolicy": "flux-system:orders"}}')


def _fia_setup(state: dict) -> None:
    repo_yaml = ("apiVersion: image.toolkit.fluxcd.io/v1beta2\nkind: ImageRepository\nmetadata:\n  name: orders-api\n  namespace: flux-system\nspec:\n  image: " + f"{REG}/orders-api" + "\n  interval: 5m\n")
    policy = ("apiVersion: image.toolkit.fluxcd.io/v1beta2\nkind: ImagePolicy\nmetadata:\n  name: orders-api\n  namespace: flux-system\nspec:\n  imageRepositoryRef:\n    name: orders-api\n"
              "  policy:\n    semver:\n      range: '>=2.7.0 <3.0.0'\n")
    auto = ("apiVersion: image.toolkit.fluxcd.io/v1beta2\nkind: ImageUpdateAutomation\nmetadata:\n  name: orders\n  namespace: flux-system\nspec:\n  interval: 5m\n  sourceRef:\n    kind: GitRepository\n"
            "    name: flux-system\n  git:\n    checkout:\n      ref:\n        branch: main\n    commit:\n      author:\n        name: fluxcdbot\n        email: flux@fixitlab.local\n    push:\n      branch: flux-image-updates\n"
            "  update:\n    path: ./apps\n    strategy: Setters\n")
    files = {"clusters/prod/apps.yaml": ks_yaml("apps", "./apps"), "clusters/prod/image-repository.yaml": repo_yaml, "clusters/prod/image-policy.yaml": policy,
             "clusters/prod/image-automation.yaml": auto, "apps/orders-api.yaml": IMG_DEP_MARKED, "apps/orders-api-service.yaml": service("orders-api", "orders")}
    state.clear()
    state.update(flux_world(files, namespaces=("default", "kube-system", "flux-system", "orders")))
    image(state, "orders-api", ("2.7.0", "2.8.0", "2.9.0"))
    state["repo"]["branches"]["flux-image-updates"] = state["repo"]["branches"]["main"]
    cl.settle(state)
    tabs(state, ["flux", "code", "cluster"], "flux")


def _fia_t1(p: P):
    au = flux_status(p, "ImageUpdateAutomation", "orders")
    if not au.get("lastPush"):
        return False, au.get("message", "The automation has not committed anything")[:260]
    return True, ""


def _fia_t2(p: P):
    text = p.file("apps/orders-api.yaml") or ""
    if ":2.9.0" not in text:
        return False, "main (the branch the apps Kustomization follows) still has the old tag: the automation pushed its commit to another branch"
    return True, ""


def _fia_t3(p: P):
    if not live_image(p, "orders", "orders-api").endswith(":2.9.0"):
        return False, f"orders-api runs {live_image(p, 'orders', 'orders-api') or 'nothing'}, not the newest tag allowed by the policy (2.9.0)"
    st = p.status("orders", "Deployment", "orders-api")
    return st["health"] == "Healthy", f"orders-api is {st['health']}"


def _fia_keep(p: P):
    pol = manifest(p, "clusters/prod/image-policy.yaml", "ImagePolicy")
    if ((pol or {}).get("spec") or {}).get("policy", {}).get("semver", {}).get("range") != ">=2.7.0 <3.0.0":
        return False, "The image policy range was changed: it is what keeps 3.x out"
    return True, ""


LABS.register(
    "gitops-flux-image-automation-marker-and-branch", title="Flux image automation commits nothing, then commits where nothing deploys",
    ticket="New orders-api images (up to 2.9.0) are in the registry but production stays on 2.7.0. The ImageUpdateAutomation reports 'no update made'. Fix the automation chain in Git: "
           "the setter marker first, then where the commit lands.",
    setup=_fia_setup,
    tasks=[
        ("automation-commits", "The ImageUpdateAutomation commits an update", "Compare the policy name in the `$imagepolicy` marker comment of apps/orders-api.yaml with the ImagePolicy's name (namespace:name).", pred(_fia_t1)),
        ("commit-on-main", "The update lands on main, the branch the Kustomization follows", "Read the automation's message: it pushed to a branch. The apps Kustomization reads main.", pred(_fia_t2)),
        ("new-image-live", "orders-api runs 2.9.0 and is Healthy", "Once the manifest on main has the new tag the Kustomization applies it.", pred(_fia_t3)),
    ],
    constraints=[pred(_fia_keep)],
    limitations=["Image automation commits only the lines with a setter marker whose policy resolved; branches, tags and the semver range follow Flux, intervals are compressed."],
)

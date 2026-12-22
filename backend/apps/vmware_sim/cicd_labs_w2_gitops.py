"""Graded GitOps labs, wave 2 (part 1): Argo CD sync policy, waves, projects, rollback, health, RBAC."""

from __future__ import annotations

import json

from . import cicd_gitops
from . import cicd_kube as kube
from . import cicd_labs as cl
from . import cicd_repo as repo
from .cicd_graded import P, pred
from .cicd_labs import LABS
from .cicd_labs_gitops import app_of, app_status, container, manifest, tabs

REPO_URL = f"https://github.com/{cl.CONFIG_REPO}.git"
REG = "registry.fixitlab.local"


def deployment(name: str, ns: str, image: str, *, replicas: int = 2, port: int = 8080, probe: str | None = "/health", probe_port: int | None = None,
               extra: str = "", annotations: str = "", env_from: str = "") -> str:
    probe_block = f"          readinessProbe:\n            httpGet:\n              path: {probe}\n              port: {probe_port or port}\n" if probe else ""
    ann = f"  annotations:\n{annotations}" if annotations else ""
    return (f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {name}\n  namespace: {ns}\n  labels:\n    app: {name}\n{ann}"
            f"spec:\n  replicas: {replicas}\n  selector:\n    matchLabels:\n      app: {name}\n  template:\n    metadata:\n      labels:\n        app: {name}\n"
            f"    spec:\n      containers:\n        - name: app\n          image: {image}\n          ports:\n            - containerPort: {port}\n{env_from}{probe_block}{extra}")


def service(name: str, ns: str, port: int = 80, target: int = 8080) -> str:
    return f"apiVersion: v1\nkind: Service\nmetadata:\n  name: {name}\n  namespace: {ns}\nspec:\n  selector:\n    app: {name}\n  ports:\n    - port: {port}\n      targetPort: {target}\n"


def image(state: dict, name: str, tags: tuple[str, ...], **profile) -> None:
    for t in tags:
        cl.add_image(state, f"{REG}/{name}", t, serves=["/health", "/orders"], port=8080, built_from=f"release-{t}", **profile)


def auto_of(p: P, name: str) -> dict:
    return (app_of(p, name)["spec"].get("syncPolicy") or {}).get("automated") or {}


def options_of(p: P, name: str) -> list[str]:
    return list((app_of(p, name)["spec"].get("syncPolicy") or {}).get("syncOptions") or [])


def live_image(p: P, ns: str, name: str) -> str:
    return container(p.obj(ns, "Deployment", name)).get("image", "")


# ── 1. an HPA and Argo CD fight over the replica count ──────────────────────────────────────

HPA = ("apiVersion: autoscaling/v2\nkind: HorizontalPodAutoscaler\nmetadata:\n  name: orders-api\n  namespace: orders\nspec:\n  scaleTargetRef:\n    apiVersion: apps/v1\n"
       "    kind: Deployment\n    name: orders-api\n  minReplicas: 2\n  maxReplicas: 10\n")


def _hpa_setup(state: dict) -> None:
    files = {"apps/orders-api/deployment.yaml": deployment("orders-api", "orders", f"{REG}/orders-api:2.4.0", replicas=2),
             "apps/orders-api/service.yaml": service("orders-api", "orders"), "apps/orders-api/hpa.yaml": HPA}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "orders")))
    image(state, "orders-api", ("2.4.0", "2.4.1"))
    cl.argo_app(state, "orders-api", "apps/orders-api", "orders", auto={"prune": True, "selfHeal": True})
    state["hpa_demand"] = {"orders/orders-api": 6}
    cicd_gitops.sync(state, "orders-api", trigger="manual")
    state["clock"] += 1800
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _hpa_t1(p: P):
    for r in app_of(p, "orders-api")["spec"].get("ignoreDifferences") or []:
        if r.get("kind") in (None, "Deployment") and any(str(x).endswith("/spec/replicas") for x in r.get("jsonPointers") or []):
            return True, ""
    return False, "orders-api does not tell Argo CD to ignore the Deployment's /spec/replicas, so every HPA scale-out shows as drift and self-heal undoes it"


def _hpa_t2(p: P):
    st = app_status(p, "orders-api")
    live = (p.obj("orders", "Deployment", "orders-api") or {}).get("spec", {}).get("replicas")
    if st.get("sync") != "Synced":
        return False, "orders-api is OutOfSync: the HPA's replica count differs from Git"
    if live != 6:
        return False, f"The live Deployment has {live} replicas but the HPA wants 6"
    return True, ""


def _hpa_t3(p: P):
    dep = manifest(p, "apps/orders-api/deployment.yaml", "Deployment")
    if container(dep).get("image") != f"{REG}/orders-api:2.4.1":
        return False, "Git does not deploy orders-api 2.4.1 yet: bump the image in apps/orders-api/deployment.yaml"
    if live_image(p, "orders", "orders-api") != f"{REG}/orders-api:2.4.1":
        return False, "The cluster is not running 2.4.1 yet"
    live = (p.obj("orders", "Deployment", "orders-api") or {}).get("spec", {}).get("replicas")
    if live != 6:
        return False, f"The live Deployment has {live} replicas but the HPA wants 6"
    if "RespectIgnoreDifferences=true" not in options_of(p, "orders-api"):
        return False, "The sync option RespectIgnoreDifferences=true is not set: the next sync that changes anything else would overwrite the HPA's replicas"
    st = app_status(p, "orders-api")
    return st.get("health") == "Healthy" and st.get("sync") == "Synced", f"orders-api is {st.get('sync')} / {st.get('health')}"


def _hpa_keep(p: P):
    a = auto_of(p, "orders-api")
    if not a.get("selfHeal") or not a.get("prune"):
        return False, "Automated sync with prune and self-heal was turned off instead of fixing the fight"
    hpa = manifest(p, "apps/orders-api/hpa.yaml", "HorizontalPodAutoscaler")
    if not hpa or hpa["spec"].get("minReplicas") != 2:
        return False, "The HPA manifest was removed or changed"
    dep = manifest(p, "apps/orders-api/deployment.yaml", "Deployment")
    if not dep or dep["spec"].get("replicas") != 2:
        return False, "Git's replica count was edited to follow the HPA: it must stay the HPA's starting point"
    return True, ""


LABS.register(
    "gitops-argocd-ignore-hpa-replicas", title="Argo CD keeps undoing the autoscaler: orders-api flaps OutOfSync",
    ticket="orders-api sits at 6 replicas under load because of its HorizontalPodAutoscaler, but Argo CD shows it OutOfSync and its self-heal keeps putting the Deployment back to the "
           "2 replicas in Git. Teach Argo CD to leave the autoscaler's field alone, keep self-heal on for everything else, and ship image 2.4.1 without disturbing the pods.",
    setup=_hpa_setup,
    tasks=[
        ("ignore-replicas", "Argo CD ignores the Deployment's replica count",
         "Open the application's history: the self-heal syncs list `Deployment/orders-api`. An `ignoreDifferences` rule with a JSON pointer excludes a field from the comparison.", pred(_hpa_t1)),
        ("synced-at-hpa-count", "orders-api is Synced and keeps the 6 replicas the HPA chose", "After the rule is saved the diff on /spec/replicas disappears and nothing reverts the HPA.", pred(_hpa_t2)),
        ("deploy-without-reset", "2.4.1 is deployed from Git without resetting the HPA's replica count",
         "Ignoring a field only affects the comparison. When Argo CD applies the object for another reason it still writes Git's value unless the sync option RespectIgnoreDifferences=true is set.", pred(_hpa_t3)),
    ],
    constraints=[pred(_hpa_keep)],
    limitations=["The HPA is modelled as a controller that holds its target at a replica count set by the lab (6, within min/max); no metrics are involved."],
)


# ── 2. orphans left behind because prune is off ─────────────────────────────────────────────

ORD_CM = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: orders-config\n  namespace: orders\ndata:\n  LOG_LEVEL: info\n"
LEGACY_CM = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: orders-legacy\n  namespace: orders\ndata:\n  USE_V1: \"true\"\n"
FLAGS_CM = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: orders-feature-flags\n  namespace: orders\ndata:\n  checkout_v2: \"false\"\n"
CLEANUP = "# Cleanup after the v2 migration\n\nThe `orders-legacy` ConfigMap and the `orders-v1` Service are gone from Git. `orders-feature-flags` is dead as well: remove it too.\n"
SECRET = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "orders-db", "namespace": "orders"}, "data": {"url": "cG9zdGdyZXM6Ly9sYWI="}}


def _prune_setup(state: dict) -> None:
    files = {"apps/orders/deployment.yaml": deployment("orders", "orders", f"{REG}/orders:1.0.0", env_from="          envFrom:\n            - configMapRef:\n                name: orders-config\n"),
             "apps/orders/service.yaml": service("orders", "orders"), "apps/orders/service-v1.yaml": service("orders-v1", "orders"),
             "apps/orders/configmap.yaml": ORD_CM, "apps/orders/configmap-legacy.yaml": LEGACY_CM, "apps/orders/configmap-feature-flags.yaml": FLAGS_CM,
             "docs/cleanup.md": CLEANUP}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "orders")))
    image(state, "orders", ("1.0.0",))
    kube.apply_object(state, dict(SECRET), "orders")
    cl.argo_app(state, "orders", "apps/orders", "orders", auto={"selfHeal": True})
    cicd_gitops.sync(state, "orders", trigger="manual")
    r = state["repo"]
    repo.commit(r, "main", {"apps/orders/configmap-legacy.yaml": None, "apps/orders/service-v1.yaml": None}, "chore: remove the v1 service and its config after the migration", "alice")
    state["clock"] += 3600
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _prune_t1(p: P):
    for key in ("orders/ConfigMap/orders-legacy", "orders/Service/orders-v1"):
        if key in p.s["cluster"]["objects"]:
            return False, f"{key.split('/')[1]} {key.split('/')[2]} is still in the cluster although Git no longer has it"
    return True, ""


def _prune_t2(p: P):
    return bool(auto_of(p, "orders").get("prune")), "Automated sync does not prune: whatever is deleted from Git stays in the cluster"


def _prune_t3(p: P):
    if "apps/orders/configmap-feature-flags.yaml" in p.files():
        return False, "orders-feature-flags is still in Git: docs/cleanup.md says to remove it"
    if "orders/ConfigMap/orders-feature-flags" in p.s["cluster"]["objects"]:
        return False, "The ConfigMap is gone from Git but still in the cluster: it was not pruned"
    st = app_status(p, "orders")
    return st.get("sync") == "Synced" and st.get("health") == "Healthy", f"orders is {st.get('sync')} / {st.get('health')}"


def _prune_keep(p: P):
    if p.obj("orders", "Secret", "orders-db") is None:
        return False, "The orders-db Secret (created by hand, not in Git) was deleted: pruning must only remove what Argo CD itself deployed"
    if p.obj("orders", "ConfigMap", "orders-config") is None or p.obj("orders", "Service", "orders") is None:
        return False, "Something that Git still declares was removed"
    if "Prune=false" in " ".join(options_of(p, "orders")):
        return False, "Prune=false would disable what the lab asks for"
    return True, ""


LABS.register(
    "gitops-argocd-prune-orphans", title="Removed from Git, still running: orphans after a migration",
    ticket="The v1 Service and the legacy ConfigMap were deleted from Git during the migration, but both are still in the cluster and the application shows OutOfSync "
           "('requires pruning'). Clean up, make removals in Git take effect from now on, and use that to retire the dead feature-flags ConfigMap named in docs/cleanup.md.",
    setup=_prune_setup,
    tasks=[
        ("orphans-gone", "The legacy ConfigMap and the v1 Service are gone from the cluster",
         "Open the application: resources marked 'requires pruning' exist in the cluster but not in Git. A manual sync with Prune ticked removes them once.", pred(_prune_t1)),
        ("auto-prune", "Automated sync prunes what is deleted from Git", "Edit the Application: `spec.syncPolicy.automated.prune: true`.", pred(_prune_t2)),
        ("flags-retired", "orders-feature-flags is removed in Git and disappears from the cluster by itself, leaving the app Synced and Healthy",
         "Delete configmap-feature-flags.yaml from apps/orders on main and watch the application.", pred(_prune_t3)),
    ],
    constraints=[pred(_prune_keep)],
    limitations=["Argo CD only prunes objects it tracks (the ones it applied): hand-made objects such as the orders-db Secret are never candidates."],
)


# ── 3. sync waves deadlock: the Deployment needs the migration that waits behind it ─────────

BILLING_JOB = '''apiVersion: batch/v1
kind: Job
metadata:
  name: billing-migrate
  namespace: billing
  annotations:
    argocd.argoproj.io/sync-wave: "1"
    lab.fixitlab.dev/sets-schema: "8"
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: migrate
          image: registry.fixitlab.local/billing-migrate:5.0.0
'''


def _waves_setup(state: dict) -> None:
    dep = deployment("billing-api", "billing", f"{REG}/billing-api:5.0.0", annotations='    argocd.argoproj.io/sync-wave: "0"\n')
    files = {"apps/billing/deployment.yaml": dep, "apps/billing/service.yaml": service("billing-api", "billing"), "apps/billing/migrate-job.yaml": BILLING_JOB}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "billing")))
    cl.add_image(state, f"{REG}/billing-api", "5.0.0", serves=["/health", "/orders"], port=8080, built_from="release-5.0.0", min_schema=8, max_schema=8)
    cl.add_image(state, f"{REG}/billing-migrate", "5.0.0", serves=[], port=None, built_from="release-5.0.0")
    state["db"]["schema"] = 7
    cl.argo_app(state, "billing", "apps/billing", "billing", auto={"selfHeal": True})
    state["clock"] += 600
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _waves_wave(p: P, kind: str) -> int:
    for path in ("apps/billing/deployment.yaml", "apps/billing/migrate-job.yaml"):
        d = manifest(p, path, kind)
        if d:
            return int(((d.get("metadata") or {}).get("annotations") or {}).get("argocd.argoproj.io/sync-wave", 0))
    return 0


def _waves_t1(p: P):
    if manifest(p, "apps/billing/migrate-job.yaml", "Job") is None:
        return False, "The migration Job was removed"
    j, d = _waves_wave(p, "Job"), _waves_wave(p, "Deployment")
    if j >= d:
        return False, f"The migration Job is in sync wave {j}, the Deployment in wave {d}: waves apply in ascending order, and a wave must be Healthy before the next starts"
    return True, ""


def _waves_t2(p: P):
    st = app_status(p, "billing")
    return st.get("sync") == "Synced" and st.get("health") == "Healthy", f"billing is {st.get('sync')} / {st.get('health')}: {(app_of(p, 'billing').get('op') or {}).get('message', '')[:160]}"


def _waves_t3(p: P):
    if int(p.s["db"].get("schema", 0)) < 8:
        return False, "The database is still at schema 7: the migration has not run"
    errs = kube.service_errors(p.s, "billing", "billing-api")
    return not errs, "; ".join(errs)


def _waves_keep(p: P):
    dep = manifest(p, "apps/billing/deployment.yaml", "Deployment")
    if not dep or container(dep).get("image") != f"{REG}/billing-api:5.0.0":
        return False, "The Deployment was rolled back or changed: the release is 5.0.0 and needs its migration"
    if manifest(p, "apps/billing/migrate-job.yaml", "Job") is None:
        return False, "The migration Job was removed"
    return True, ""


LABS.register(
    "gitops-argocd-sync-waves-deadlock", title="billing never syncs: 'sync stalled in wave 0'",
    ticket="Release 5.0.0 of billing needs a database migration, which is a Job in the same application. The sync fails with 'sync stalled in wave 0' and billing-api never becomes healthy. "
           "Fix the ordering so the migration runs first.",
    setup=_waves_setup,
    tasks=[
        ("job-before-deployment", "The migration Job is in an earlier sync wave than the Deployment",
         "Argo CD applies waves in ascending order and waits for each wave to be Healthy. Read the sync error: the Deployment's wave cannot become Healthy without the Job that sits behind it.", pred(_waves_t1)),
        ("synced-healthy", "billing is Synced and Healthy", "Commit the new annotation: auto-sync runs the waves in the new order.", pred(_waves_t2)),
        ("schema-migrated", "The database is at schema 8 and billing-api serves without errors",
         "A Job that is Healthy after its wave is how Argo CD knows the migration ran.", pred(_waves_t3)),
    ],
    constraints=[pred(_waves_keep)],
    limitations=["Sync waves and health gates follow Argo CD: a wave must be Healthy before the next starts; the migration's effect on the database is declared by an annotation on the Job."],
)


# ── 4. AppProject does not allow the repository ────────────────────────────────────────────

def _project(name: str, repos: list[str], dests: list[dict], **extra) -> dict:
    spec = {"sourceRepos": repos, "destinations": dests}
    spec.update(extra)
    return {"apiVersion": "argoproj.io/v1alpha1", "kind": "AppProject", "metadata": {"name": name, "namespace": "argocd"}, "spec": spec}


SERVER = "https://kubernetes.default.svc"


def _projrepo_setup(state: dict) -> None:
    files = {"apps/payments-api/deployment.yaml": deployment("payments-api", "payments", f"{REG}/payments-api:1.3.0"), "apps/payments-api/service.yaml": service("payments-api", "payments")}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "payments", "argocd")))
    image(state, "payments-api", ("1.3.0",))
    kube.apply_object(state, _project("payments", ["https://github.com/fixitlab/legacy-config.git"], [{"server": SERVER, "namespace": "payments"}]), "argocd")
    cl.argo_app(state, "payments-api", "apps/payments-api", "payments")
    state["argo"]["apps"]["payments-api"]["spec"]["project"] = "payments"
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _projrepo_t1(p: P):
    proj = p.obj("argocd", "AppProject", "payments")
    repos = ((proj or {}).get("spec") or {}).get("sourceRepos") or []
    if any("*" in r for r in repos):
        return False, "A wildcard source repository lets the project deploy from anywhere: allow the one repository"
    if REPO_URL not in repos:
        return False, f"The payments project allows {', '.join(repos)}, not {REPO_URL}"
    return True, ""


def _projrepo_t2(p: P):
    st = app_status(p, "payments-api")
    cond = (st.get("conditions") or [{}])[0]
    if cond.get("type") == "InvalidSpecError":
        return False, cond.get("message", "InvalidSpecError")
    return True, ""


def _projrepo_t3(p: P):
    st = app_status(p, "payments-api")
    return st.get("sync") == "Synced" and st.get("health") == "Healthy", f"payments-api is {st.get('sync')} / {st.get('health')}: sync it from the application page"


def _projrepo_keep(p: P):
    proj = (p.obj("argocd", "AppProject", "payments") or {}).get("spec") or {}
    if proj.get("destinations") != [{"server": SERVER, "namespace": "payments"}]:
        return False, "The project's destinations were changed"
    if app_of(p, "payments-api")["spec"].get("project") != "payments":
        return False, "The application was moved to another project instead of fixing the project"
    return True, ""


LABS.register(
    "gitops-argocd-appproject-source-repos", title="payments-api shows InvalidSpecError: repository not permitted in project",
    ticket="After the config repositories were merged, the payments-api application shows 'application repo ... is not permitted in project payments' and cannot sync. "
           "Allow the right repository in the AppProject without opening the project to every repository.",
    setup=_projrepo_setup,
    tasks=[
        ("repo-allowed", "The payments project allows the gitops-config repository, and no wildcard", "Open the Projects tab: the project lists its allowed source repositories. Compare them with the application's repoURL.", pred(_projrepo_t1)),
        ("spec-valid", "payments-api no longer reports an InvalidSpecError", "After the project is saved the application can be compared again.", pred(_projrepo_t2)),
        ("synced", "payments-api is Synced and Healthy", "The application syncs manually: press Sync once it can compare.", pred(_projrepo_t3)),
    ],
    constraints=[pred(_projrepo_keep)],
    limitations=["AppProject restrictions modelled: source repositories, destinations, cluster and namespace resource white/black lists and sync windows."],
)


# ── 5. destination namespace and cluster-scoped resources ──────────────────────────────────

CHECKOUT_NS = "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: checkout-prod\n"


def _projdest_setup(state: dict) -> None:
    files = {"apps/checkout/namespace.yaml": CHECKOUT_NS, "apps/checkout/deployment.yaml": deployment("checkout", "checkout-prod", f"{REG}/checkout:2.0.0"),
             "apps/checkout/service.yaml": service("checkout", "checkout-prod")}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "checkout", "argocd")))
    image(state, "checkout", ("2.0.0",))
    kube.apply_object(state, _project("team-checkout", [REPO_URL], [{"server": SERVER, "namespace": "checkout"}]), "argocd")
    cl.argo_app(state, "checkout", "apps/checkout", "checkout-prod")
    state["argo"]["apps"]["checkout"]["spec"]["project"] = "team-checkout"
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _projdest_proj(p: P) -> dict:
    return (p.obj("argocd", "AppProject", "team-checkout") or {}).get("spec") or {}


def _projdest_t1(p: P):
    dests = _projdest_proj(p).get("destinations") or []
    if any(d.get("namespace") in ("*", None) or d.get("server") in ("*",) for d in dests):
        return False, "A wildcard destination lets the project deploy anywhere: allow the one namespace"
    if not any(d.get("namespace") == "checkout-prod" for d in dests):
        return False, "The project does not allow the application's destination namespace checkout-prod"
    return True, ""


def _projdest_t2(p: P):
    op = app_of(p, "checkout").get("op") or {}
    if op.get("phase") != "Succeeded":
        return False, op.get("message") or "The application has not been synced yet: press Sync once the destination is allowed"
    return True, ""


def _projdest_t3(p: P):
    st = app_status(p, "checkout")
    if "checkout-prod" not in p.s["cluster"]["namespaces"] or p.obj("checkout-prod", "Deployment", "checkout") is None:
        return False, "The checkout-prod namespace or its Deployment does not exist"
    return st.get("sync") == "Synced" and st.get("health") == "Healthy", f"checkout is {st.get('sync')} / {st.get('health')}"


def _projdest_keep(p: P):
    spec = _projdest_proj(p)
    wl = spec.get("clusterResourceWhitelist") or []
    if any(w.get("kind") in ("*", None) or w.get("group") == "*" for w in wl):
        return False, "Whitelisting every cluster-scoped kind is far more than creating one namespace needs"
    if REPO_URL not in (spec.get("sourceRepos") or []):
        return False, "The project's source repositories were changed"
    return True, ""


LABS.register(
    "gitops-argocd-appproject-destination-and-namespace", title="checkout cannot deploy: destination not permitted, then Namespace not permitted",
    ticket="The checkout team's application targets the checkout-prod namespace, but their AppProject only allows checkout. Fix what the project allows, narrowly. "
           "The first fix may reveal a second problem.",
    setup=_projdest_setup,
    tasks=[
        ("destination-allowed", "The project allows the checkout-prod namespace, and no wildcard", "Compare the application's destination with the project's destinations on the Projects tab.", pred(_projdest_t1)),
        ("sync-succeeds", "A sync of checkout succeeds",
         "A project may only create cluster-scoped resources it whitelists. The repository contains a Namespace: whitelist that kind alone, or drop the manifest and use the CreateNamespace sync option.", pred(_projdest_t2)),
        ("running", "checkout is Synced and Healthy in checkout-prod", "Check the Cluster tab for the namespace and the Deployment.", pred(_projdest_t3)),
    ],
    constraints=[pred(_projdest_keep)],
    limitations=["Destinations are matched by server and namespace patterns; resources outside the destination namespace are not checked."],
)


# ── 6. rollback is refused while auto-sync is on: the fix belongs in Git ────────────────────

def _rb_setup(state: dict) -> None:
    files = {"apps/shop/deployment.yaml": deployment("shop", "shop", f"{REG}/shop:3.1.0"), "apps/shop/service.yaml": service("shop", "shop")}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "shop")))
    image(state, "shop", ("3.1.0", "3.2.0"))
    cl.add_image(state, f"{REG}/shop", "3.3.0", serves=["/health", "/orders"], port=8080, built_from="release-3.3.0", crash="panic: payment provider client is nil (new in 3.3.0)")
    cl.argo_app(state, "shop", "apps/shop", "shop", auto={"prune": True, "selfHeal": True})
    cl.settle(state)
    for tag, msg in (("3.2.0", "release: shop 3.2.0"), ("3.3.0", "release: shop 3.3.0 (new payment provider client)")):
        repo.commit(state["repo"], "main", {"apps/shop/deployment.yaml": deployment("shop", "shop", f"{REG}/shop:{tag}")}, msg, "alice")
        state["clock"] += 900
        cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _rb_t1(p: P):
    dep = manifest(p, "apps/shop/deployment.yaml", "Deployment")
    if container(dep).get("image", "").endswith(":3.3.0"):
        return False, "Git (main) still deploys shop 3.3.0, the release that crash-loops"
    return True, ""


def _rb_t2(p: P):
    if not live_image(p, "shop", "shop").endswith(":3.2.0"):
        return False, f"shop is running {live_image(p, 'shop', 'shop') or 'nothing'}, not the last good release 3.2.0"
    st = app_status(p, "shop")
    return st.get("sync") == "Synced" and st.get("health") == "Healthy", f"shop is {st.get('sync')} / {st.get('health')}"


def _rb_t3(p: P):
    a = auto_of(p, "shop")
    if not a.get("selfHeal") or not a.get("prune"):
        return False, "Automated sync (prune and self-heal) was turned off: Git stopped being the source of truth"
    st = app_status(p, "shop")
    if st.get("health") != "Healthy":
        return False, f"Automation is on, but shop is {st.get('health')}: the fix has not reached the cluster yet"
    hist = app_of(p, "shop").get("history") or []
    if any(h.get("trigger") == "rollback" for h in hist[:3]):
        return False, "The application was rolled back by hand: it is no longer following Git"
    return True, ""


def _rb_keep(p: P):
    if "apps/shop/service.yaml" not in p.files() or p.obj("shop", "Service", "shop") is None:
        return False, "The Service was removed"
    return True, ""


LABS.register(
    "gitops-argocd-rollback-bad-release", title="shop 3.3.0 crash-loops and the Rollback button is refused",
    ticket="Release 3.3.0 crash-loops (the new payment client panics at start-up) and the previous pods are the only thing serving. The on-call engineer pressed Rollback in Argo CD and got "
           "'rollback cannot be initiated when auto-sync is enabled'. Get shop back on 3.2.0 the way a GitOps team does it and leave the automation on.",
    setup=_rb_setup,
    tasks=[
        ("bad-release-reverted", "Git no longer deploys shop 3.3.0", "The cluster follows Git. The Code tab can create a commit that undoes the release commit.", pred(_rb_t1)),
        ("good-release-live", "shop runs 3.2.0, Synced and Healthy", "With auto-sync on, the revert is applied by itself within moments.", pred(_rb_t2)),
        ("automation-kept", "Automated sync with prune and self-heal is still enabled",
         "Turning auto-sync off to use Rollback leaves the application pinned to an old revision and OutOfSync with Git: the change belongs in Git.", pred(_rb_t3)),
    ],
    constraints=[pred(_rb_keep)],
    limitations=["Argo CD's Rollback deploys the manifests of an earlier history entry and is refused while automated sync is enabled, as in the real product."],
)


# ── 7. Degraded in two layers: probe port, then a ConfigMap name ───────────────────────────

INV_CM = "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: inventory-config\n  namespace: inventory\ndata:\n  WAREHOUSE: eu-1\n"


def _inv_setup(state: dict) -> None:
    dep = deployment("inventory", "inventory", f"{REG}/inventory:1.1.0", probe_port=8081,
                     env_from="          envFrom:\n            - configMapRef:\n                name: inventory-settings\n")
    files = {"apps/inventory/deployment.yaml": dep, "apps/inventory/service.yaml": service("inventory", "inventory"), "apps/inventory/configmap.yaml": INV_CM}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "inventory")))
    image(state, "inventory", ("1.1.0",))
    cl.argo_app(state, "inventory", "apps/inventory", "inventory", auto={"selfHeal": True})
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _inv_t1(p: P):
    dep = manifest(p, "apps/inventory/deployment.yaml", "Deployment")
    names = {c.get("configMapRef", {}).get("name") for c in container(dep).get("envFrom") or []}
    cms = {d["metadata"]["name"] for d in repo.parse_all(p.file("apps/inventory/configmap.yaml") or "")[0] if isinstance(d, dict)}
    missing = sorted(n for n in names if n and n not in cms)
    if missing:
        return False, f"The Deployment reads ConfigMap {missing[0]}, which Git does not define (it defines {', '.join(sorted(cms))})"
    return True, ""


def _inv_t2(p: P):
    dep = manifest(p, "apps/inventory/deployment.yaml", "Deployment")
    probe = (container(dep).get("readinessProbe") or {}).get("httpGet") or {}
    ports = [x.get("containerPort") for x in container(dep).get("ports") or []]
    if probe.get("port") not in ports:
        return False, f"The readiness probe checks port {probe.get('port')}, but the container listens on {ports}"
    return True, ""


def _inv_t3(p: P):
    st = app_status(p, "inventory")
    return st.get("sync") == "Synced" and st.get("health") == "Healthy", f"inventory is {st.get('sync')} / {st.get('health')}: " + next((r.get("message", "") for r in st.get("resources", []) if r.get("message")), "")


def _inv_keep(p: P):
    dep = manifest(p, "apps/inventory/deployment.yaml", "Deployment")
    if not container(dep).get("readinessProbe"):
        return False, "The readiness probe was removed: fix its port instead"
    if not container(dep).get("envFrom"):
        return False, "The configuration reference was removed"
    return True, ""


LABS.register(
    "gitops-argocd-degraded-probe-and-configmap", title="inventory is Synced but Degraded, and fixing one cause shows another",
    ticket="Argo CD says inventory is Synced yet Degraded and the pods are never ready. Find out why from the resource's health message, fix it in Git, and check again: there is a second reason.",
    setup=_inv_setup,
    tasks=[
        ("config-exists", "Every ConfigMap the Deployment reads is defined in Git", "Expand the Deployment in the application: its health message says which ConfigMap the container could not start with. Compare names with configmap.yaml.", pred(_inv_t1)),
        ("probe-port", "The readiness probe checks a port the container listens on", "With the configuration found, the container starts and the probe fails: compare the probe's port with `containerPort`.", pred(_inv_t2)),
        ("healthy", "inventory is Synced and Healthy", "Health comes from the live Deployment: all pods ready.", pred(_inv_t3)),
    ],
    constraints=[pred(_inv_keep)],
    limitations=["Health is derived from the pod template: probe port and path against the image, and the Secrets and ConfigMaps the pod references."],
)


# ── 8. RBAC: the payments team may sync some of its apps but not the one it owns ────────────

PAY_APPS = ("payments-web", "payments-worker", "payments-ledger")
RBAC_CSV = ("p, role:payments-dev, applications, get, payments/*, allow\n"
            "p, role:payments-dev, applications, sync, payments/payments-api, allow\n"
            "p, role:payments-dev, applications, sync, payments/payments-ledger, deny\n"
            "g, fixitlab:payments-dev, role:payments-dev\n")


def _rbac_setup(state: dict) -> None:
    files = {}
    for n in PAY_APPS:
        files[f"apps/{n}/deployment.yaml"] = deployment(n, "payments", f"{REG}/{n}:1.0.0")
        files[f"apps/{n}/service.yaml"] = service(n, "payments")
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "payments", "argocd")))
    for n in PAY_APPS:
        image(state, n, ("1.0.0", "1.1.0"))
    kube.apply_object(state, _project("payments", [REPO_URL], [{"server": SERVER, "namespace": "payments"}]), "argocd")
    state["cluster"]["objects"]["argocd/ConfigMap/argocd-rbac-cm"] = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "argocd-rbac-cm", "namespace": "argocd"},
                                                                    "data": {"policy.default": "role:readonly", "policy.csv": RBAC_CSV}}
    for n in PAY_APPS:
        cl.argo_app(state, n, f"apps/{n}", "payments")
        state["argo"]["apps"][n]["spec"]["project"] = "payments"
        cicd_gitops.sync(state, n, trigger="manual")
    for n in PAY_APPS:
        repo.commit(state["repo"], "main", {f"apps/{n}/deployment.yaml": deployment(n, "payments", f"{REG}/{n}:1.1.0")}, f"release: {n} 1.1.0", "alice")
    state["argo"]["rbac"] = {"enabled": True, "user": {"sub": "lab-user", "groups": ["fixitlab:payments-dev"]}}
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _can(p: P, app: str, project: str = "payments") -> bool:
    a = app_of(p, app) if app in p.s["argo"]["apps"] else {"spec": {"project": project}}
    return not cicd_gitops.rbac_check(p.s, "sync", app, a)


def _rbac_t1(p: P):
    if not _can(p, "payments-web"):
        return False, "permission denied: the payments-dev role cannot sync payments/payments-web"
    return True, ""


def _rbac_t2(p: P):
    for n in ("payments-worker",):
        if not _can(p, n):
            return False, f"payments-dev cannot sync payments/{n} either"
    return True, ""


def _rbac_t3(p: P):
    for n in ("payments-web", "payments-worker"):
        if live_image(p, "payments", n) != f"{REG}/{n}:1.1.0":
            return False, f"{n} is not running 1.1.0 yet: sync it as the payments team"
    return True, ""


def _rbac_keep(p: P):
    ledger = {"spec": {"project": "payments"}}
    if not cicd_gitops.rbac_check(p.s, "sync", "payments-ledger", ledger):
        return False, "payments-dev can now sync payments-ledger: the explicit deny was removed or overridden"
    if not cicd_gitops.rbac_check(p.s, "sync", "guestbook", {"spec": {"project": "default"}}):
        return False, "payments-dev can sync applications of other projects: the grant is too wide"
    csv = str(((p.obj("argocd", "ConfigMap", "argocd-rbac-cm") or {}).get("data") or {}).get("policy.csv", ""))
    if "role:admin" in csv:
        return False, "The payments group was given the admin role"
    return True, ""


LABS.register(
    "gitops-argocd-rbac-sync-denied", title="The payments team gets 'permission denied' when syncing its own applications",
    ticket="Release 1.1.0 of payments-web and payments-worker is merged and the payments developers must sync them themselves, but Argo CD answers 'permission denied'. "
           "Fix the RBAC policy for their role: the whole payments project except the ledger, which must stay protected, and nothing outside the project.",
    setup=_rbac_setup,
    tasks=[
        ("web-allowed", "payments-dev may sync payments/payments-web", "The denial names the action, the project and the application. Compare it with the `p,` lines in the argocd-rbac-cm ConfigMap (Cluster tab).", pred(_rbac_t1)),
        ("worker-allowed", "payments-dev may sync payments/payments-worker too", "One line can grant a pattern such as `payments/*` and leave the explicit deny for the ledger in place.", pred(_rbac_t2)),
        ("released", "payments-web and payments-worker run 1.1.0", "Sync both applications from the Argo CD tab as the payments user.", pred(_rbac_t3)),
    ],
    constraints=[pred(_rbac_keep)],
    limitations=["RBAC follows Argo CD's Casbin policy format (p / g lines, allow and deny, glob objects, policy.default); SSO is not modelled: the lab user belongs to the group fixitlab:payments-dev."],
)


# ── 9. sync window freezes an urgent hotfix ───────────────────────────────────────────────

def _win_setup(state: dict) -> None:
    files = {"apps/payments-web/deployment.yaml": deployment("payments-web", "payments", f"{REG}/payments-web:1.9.1"), "apps/payments-web/service.yaml": service("payments-web", "payments")}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "payments", "argocd")))
    image(state, "payments-web", ("1.9.1", "1.9.2"))
    freeze = {"kind": "deny", "schedule": "0 22 * * *", "duration": "8h", "applications": ["*"], "manualSync": False}
    kube.apply_object(state, _project("payments-prod", [REPO_URL], [{"server": SERVER, "namespace": "payments"}], syncWindows=[freeze]), "argocd")
    cl.argo_app(state, "payments-web", "apps/payments-web", "payments", auto={"selfHeal": True})
    state["argo"]["apps"]["payments-web"]["spec"]["project"] = "payments-prod"
    cicd_gitops.sync(state, "payments-web", trigger="manual")
    state["clock"] += 5 * 3600 + 1100      # lab clock moves to about 23:05 UTC, inside the 22:00-06:00 freeze
    repo.commit(state["repo"], "main", {"apps/payments-web/deployment.yaml": deployment("payments-web", "payments", f"{REG}/payments-web:1.9.2")},
                "fix: payments-web 1.9.2 (rounding bug in refunds)", "alice")
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _win_windows(p: P) -> list[dict]:
    return (((p.obj("argocd", "AppProject", "payments-prod") or {}).get("spec") or {}).get("syncWindows")) or []


def _win_t1(p: P):
    ws = _win_windows(p)
    if len(ws) != 1 or ws[0].get("kind") != "deny" or ws[0].get("schedule") != "0 22 * * *" or ws[0].get("duration") != "8h":
        return False, "The freeze window itself was changed: it must keep denying automated syncs from 22:00 for 8 hours"
    if not ws[0].get("manualSync"):
        return False, "The window blocks manual syncs too: a deny window can allow manual syncs with manualSync: true while still blocking automation"
    return True, ""


def _win_t2(p: P):
    hist = app_of(p, "payments-web").get("history") or []
    if not any(h["trigger"] == "manual" and h["phase"] == "Succeeded" and h["revision"] == p.head() for h in hist):
        return False, "No successful manual sync of the hotfix commit is in the application's history"
    return True, ""


def _win_t3(p: P):
    if live_image(p, "payments", "payments-web") != f"{REG}/payments-web:1.9.2":
        return False, "payments-web is not running the hotfix 1.9.2"
    st = app_status(p, "payments-web")
    return st.get("sync") == "Synced" and st.get("health") == "Healthy", f"payments-web is {st.get('sync')} / {st.get('health')}"


def _win_keep(p: P):
    if not auto_of(p, "payments-web"):
        return False, "Automated sync was disabled on the application: the freeze should keep protecting night-time automation"
    return True, ""


LABS.register(
    "gitops-argocd-sync-window-freeze-hotfix", title="Refund bug hotfix is merged but Argo CD will not sync during the night freeze",
    ticket="It is 23:05 UTC. The 1.9.2 hotfix for refunds is merged and Argo CD shows OutOfSync but refuses to sync: 'blocked by sync window'. The nightly freeze must keep protecting "
           "automated rollouts, but operators need to be able to ship an emergency fix by hand. Change the window, not the schedule, and ship the hotfix.",
    setup=_win_setup,
    tasks=[
        ("manual-allowed", "The freeze still denies automated syncs but allows manual ones", "Open the payments-prod project: the sync window has a `manualSync` flag.", pred(_win_t1)),
        ("hotfix-synced", "The hotfix commit was synced manually", "With manual syncs allowed, press Sync on payments-web.", pred(_win_t2)),
        ("hotfix-live", "payments-web runs 1.9.2 and is Healthy", "Check the Cluster tab.", pred(_win_t3)),
    ],
    constraints=[pred(_win_keep)],
    limitations=["Sync windows use the cron schedule and duration of the AppProject against the lab clock (UTC); allow and deny windows, manualSync and application filters are modelled."],
)


# ── 10. app-of-apps: one child in the wrong namespace and one with a wrong path ─────────────

def _child(name: str, path: str, ns: str = "argocd") -> str:
    return (f"apiVersion: argoproj.io/v1alpha1\nkind: Application\nmetadata:\n  name: {name}\n  namespace: {ns}\n  finalizers:\n    - resources-finalizer.argocd.argoproj.io\n"
            f"spec:\n  project: default\n  source:\n    repoURL: {REPO_URL}\n    targetRevision: main\n    path: {path}\n  destination:\n    server: {SERVER}\n    namespace: {name}\n"
            f"  syncPolicy:\n    automated:\n      prune: true\n      selfHeal: true\n    syncOptions:\n      - CreateNamespace=true\n")


def _aoa_setup(state: dict) -> None:
    files = {"platform/apps/orders.yaml": _child("orders", "apps/orders"), "platform/apps/billing.yaml": _child("billing", "apps/billing", ns="default"),
             "platform/apps/search.yaml": _child("search", "apps/serch")}
    for n in ("orders", "billing", "search"):
        files[f"apps/{n}/deployment.yaml"] = deployment(n, n, f"{REG}/{n}:1.0.0")
        files[f"apps/{n}/service.yaml"] = service(n, n)
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "argocd")))
    for n in ("orders", "billing", "search"):
        image(state, n, ("1.0.0",))
    cl.argo_app(state, "platform", "platform/apps", "argocd", auto={"prune": True, "selfHeal": True})
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _aoa_t1(p: P):
    missing = [n for n in ("orders", "billing", "search") if n not in p.s["argo"]["apps"]]
    if missing:
        return False, f"{missing[0]} is not an Application of Argo CD: its manifest is in the wrong namespace (Argo CD only watches its own, argocd)"
    return True, ""


def _aoa_t2(p: P):
    st = app_status(p, "search") if "search" in p.s["argo"]["apps"] else {}
    cond = (st.get("conditions") or [{}])[0]
    if cond.get("type"):
        return False, cond.get("message", "ComparisonError")[:200]
    return bool(st), "search does not exist yet"


def _aoa_t3(p: P):
    for n in ("platform", "orders", "billing", "search"):
        st = app_status(p, n) if n in p.s["argo"]["apps"] else {}
        if st.get("sync") != "Synced" or st.get("health") != "Healthy":
            return False, f"{n} is {st.get('sync', 'missing')} / {st.get('health', 'missing')}"
    return True, ""


def _aoa_keep(p: P):
    for n, path in (("orders", "apps/orders"), ("billing", "apps/billing"), ("search", "apps/search")):
        app = p.s["argo"]["apps"].get(n)
        if app and (app["spec"].get("source") or {}).get("path") != path:
            return False, f"{n} no longer points at {path}"
        if app and "resources-finalizer.argocd.argoproj.io" not in (app.get("finalizers") or []):
            return False, f"{n} lost its resources finalizer: deleting it would orphan its workloads"
    if not auto_of(p, "platform"):
        return False, "The root application's automated sync was disabled"
    return True, ""


LABS.register(
    "gitops-argocd-app-of-apps-children", title="The platform root app is missing a child, and another child cannot find its path",
    ticket="The platform application (app of apps) should create orders, billing and search. Only two of them appear, and one of those shows a comparison error. "
           "Fix the child manifests in Git; do not create Applications by hand.",
    setup=_aoa_setup,
    tasks=[
        ("all-children-exist", "orders, billing and search are all Applications of Argo CD", "Open platform/apps/ in the Code tab: compare `metadata.namespace` of the three manifests.", pred(_aoa_t1)),
        ("search-compares", "search can compare its path", "A child that exists can still be broken: read its condition.", pred(_aoa_t2)),
        ("all-synced", "platform and its three children are Synced and Healthy", "The root application's health is the health of its children.", pred(_aoa_t3)),
    ],
    constraints=[pred(_aoa_keep)],
    limitations=["Application manifests created by a parent application become Applications of the controller only in the argocd namespace; deleting one with its resources finalizer deletes its workloads."],
)

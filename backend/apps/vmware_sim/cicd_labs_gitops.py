"""Graded GitOps labs, part 1: Argo CD drift, hooks and namespaces.

The repository is the cluster's source of truth. Each lab plants its fault in git or in the cluster, lets the Argo CD
controller react exactly as it would, and grades the resulting Application, live objects and git history.
"""

from __future__ import annotations

from . import cicd_graded as cg
from . import cicd_kube as kube
from . import cicd_labs as cl
from . import cicd_repo as repo
from .cicd_graded import P, pred
from .cicd_labs import LABS


def tabs(state: dict, names: list[str], default: str) -> None:
    state["ui"] = {"tabs": names, "default": default}


def live_cm(p: P, ns: str, name: str, key: str):
    o = p.obj(ns, "ConfigMap", name)
    return ((o or {}).get("data") or {}).get(key)


def app_of(p: P, name: str) -> dict:
    return p.s["argo"]["apps"][name]


def app_status(p: P, name: str) -> dict:
    return app_of(p, name).get("status") or {}


def container(obj: dict | None) -> dict:
    return (((obj or {}).get("spec") or {}).get("template") or {}).get("spec", {}).get("containers", [{}])[0]


def manifest(p: P, path: str, kind: str, ref: str = "main") -> dict | None:
    for d in repo.parse_all(p.file(path, ref) or "")[0]:
        if isinstance(d, dict) and d.get("kind") == kind:
            return d
    return None


# ── 1. a live hotfix keeps getting reverted by self-heal ────────────────────────────────

WEB_KUST = "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - configmap.yaml\n  - deployment.yaml\n  - service.yaml\n"
WEB_CM = '''apiVersion: v1
kind: ConfigMap
metadata:
  name: web-frontend-config
  namespace: web
data:
  LOG_LEVEL: info
  RATE_LIMIT_RPS: "50"
'''
WEB_DEP = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: web-frontend
  namespace: web
  labels:
    app: web-frontend
spec:
  replicas: 2
  selector:
    matchLabels:
      app: web-frontend
  template:
    metadata:
      labels:
        app: web-frontend
    spec:
      containers:
        - name: web
          image: registry.fixitlab.local/web:1.8.0
          envFrom:
            - configMapRef:
                name: web-frontend-config
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
'''
WEB_SVC = "apiVersion: v1\nkind: Service\nmetadata:\n  name: web-frontend\n  namespace: web\nspec:\n  selector:\n    app: web-frontend\n  ports:\n    - port: 80\n      targetPort: 8080\n"
INCIDENT = ("# Incident 2026-10-21: login storm\n\nAt 02:10 the on-call engineer raised the per-client rate limit with `kubectl edit configmap web-frontend-config -n web` "
            "(RATE_LIMIT_RPS 50 -> 200) to stop 429s for the partner API. Argo CD self-heal put it back to 50 within a minute, twice. "
            "The partner still needs 200.\n")


def _drift_setup(state: dict) -> None:
    files = {"apps/web-frontend/kustomization.yaml": WEB_KUST, "apps/web-frontend/configmap.yaml": WEB_CM, "apps/web-frontend/deployment.yaml": WEB_DEP,
             "apps/web-frontend/service.yaml": WEB_SVC, "docs/incident-2026-10-21.md": INCIDENT}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "web")))
    cl.add_image(state, "registry.fixitlab.local/web", "1.8.0", serves=["/healthz"], port=8080, built_from="bootstrap")
    cl.argo_app(state, "web-frontend", "apps/web-frontend", "web", auto={"prune": False, "selfHeal": True})
    cl.settle(state)
    for rps in ("200", "200"):                      # the on-call engineer edited the live ConfigMap twice; self-heal reverted it each time
        live = kube.find(state, "web", "ConfigMap", "web-frontend-config")
        live["data"]["RATE_LIMIT_RPS"] = rps
        from . import cicd_gitops
        cicd_gitops.tick(state)
        state["clock"] += 240
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _drift_t1(p: P):
    cm = manifest(p, "apps/web-frontend/configmap.yaml", "ConfigMap")
    v = str(((cm or {}).get("data") or {}).get("RATE_LIMIT_RPS", ""))
    if v != "200":
        return False, f"Git still says RATE_LIMIT_RPS is {v or 'unset'}: the intended value 200 only exists in a live edit that Argo CD keeps reverting"
    return True, ""


def _drift_t2(p: P):
    app = app_of(p, "web-frontend")
    st = app_status(p, "web-frontend")
    if live_cm(p, "web", "web-frontend-config", "RATE_LIMIT_RPS") != "200":
        return False, "The live ConfigMap does not have RATE_LIMIT_RPS=200"
    if st.get("sync") != "Synced" or st.get("health") != "Healthy":
        return False, f"web-frontend is {st.get('sync')}/{st.get('health')}"
    if not (((app["spec"].get("syncPolicy") or {}).get("automated") or {}).get("selfHeal")):
        return False, "Self-heal was switched off to make the live edit stick: fix the source of truth instead"
    return True, ""


def _drift_t3(p: P):
    if live_cm(p, "web", "web-frontend-config", "RATE_LIMIT_RPS") != "200":
        return False, "The ConfigMap has not been updated yet"
    st = p.status("web", "Deployment", "web-frontend")
    if st["health"] != "Healthy":
        return False, f"web-frontend is {st['health']}"
    if st.get("stale_config"):
        return False, "The pods still run with the old configuration: environment variables from a ConfigMap are read when a pod starts, so restart the Deployment"
    return True, ""


def _drift_keep(p: P):
    dep = manifest(p, "apps/web-frontend/deployment.yaml", "Deployment")
    if container(dep).get("image") != "registry.fixitlab.local/web:1.8.0" or dep["spec"].get("replicas") != 2:
        return False, "The Deployment manifest was changed: only the rate limit should move"
    cm = manifest(p, "apps/web-frontend/configmap.yaml", "ConfigMap")
    if str(cm["data"].get("LOG_LEVEL")) != "info" or live_cm(p, "web", "web-frontend-config", "LOG_LEVEL") != "info":
        return False, "LOG_LEVEL was changed"
    if not ((app_of(p, "web-frontend")["spec"].get("syncPolicy") or {}).get("automated") or {}).get("selfHeal"):
        return False, "Self-heal must stay enabled"
    return True, ""


LABS.register(
    "gitops-config-drift", title="The on-call hotfix keeps being reverted by Argo CD",
    ticket="During an incident the on-call engineer raised RATE_LIMIT_RPS from 50 to 200 with kubectl edit. Argo CD reverted it twice and the partner API is throttled again. "
           "The value is needed. Make it stick the GitOps way, without turning self-heal off.",
    setup=_drift_setup,
    tasks=[
        ("promote-to-git", "The intended RATE_LIMIT_RPS=200 is committed to the Git source of truth",
         "Read the Argo CD application's history: which resource did each self-heal sync revert, and to what? Self-heal makes git win, so change git.", pred(_drift_t1)),
        ("synced", "web-frontend is Synced and Healthy with RATE_LIMIT_RPS=200 live, self-heal still on",
         "After the commit Argo CD applies the new revision by itself (automated sync).", pred(_drift_t2)),
        ("pods-pick-up", "The running pods use the new value",
         "A ConfigMap used through envFrom is read at pod start. Restart the Deployment from the Cluster tab (kubectl rollout restart).", pred(_drift_t3)),
    ],
    constraints=[pred(_drift_keep)],
    limitations=["Argo CD reconciles instantly instead of every few minutes; self-heal reacts to the live edit within the same step."],
)


# ── 2. live replicas differ from git; auto-sync is off ──────────────────────────────────

PAY_DEP = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: payments-web
  namespace: payments
  labels:
    app: payments-web
spec:
  replicas: 4
  selector:
    matchLabels:
      app: payments-web
  template:
    metadata:
      labels:
        app: payments-web
    spec:
      containers:
        - name: web
          image: registry.fixitlab.local/payments-web:2.7.3
          readinessProbe:
            httpGet:
              path: /health
              port: 8080
'''
PAY_SVC = "apiVersion: v1\nkind: Service\nmetadata:\n  name: payments-web\n  namespace: payments\nspec:\n  selector:\n    app: payments-web\n  ports:\n    - port: 80\n      targetPort: 8080\n"
CAPACITY = "# payments-web capacity\n\nPeak traffic needs 4 replicas (load test 2026-09). Declared in apps/payments-web/deployment.yaml.\n"


def _oos_setup(state: dict) -> None:
    files = {"apps/payments-web/deployment.yaml": PAY_DEP, "apps/payments-web/service.yaml": PAY_SVC, "docs/capacity.md": CAPACITY}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "payments")))
    cl.add_image(state, "registry.fixitlab.local/payments-web", "2.7.3", serves=["/health"], port=8080, built_from="bootstrap")
    cl.argo_app(state, "payments-web", "apps/payments-web", "payments")
    from . import cicd_gitops
    cicd_gitops.sync(state, "payments-web", trigger="manual")
    state["clock"] += 3600
    state["cluster"]["objects"]["payments/Deployment/payments-web"]["spec"]["replicas"] = 2     # kubectl scale --replicas=2 on Friday night
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _oos_t1(p: P):
    return ("payments-web" in (p.s.get("evidence") or {}).get("argo_diff", []),
            "Open the Diff of payments-web to see exactly what differs before you sync anything")


def _oos_t2(p: P):
    st = app_status(p, "payments-web")
    live = (p.obj("payments", "Deployment", "payments-web") or {}).get("spec", {}).get("replicas")
    if st.get("sync") != "Synced":
        return False, "payments-web is OutOfSync: the live Deployment does not match Git"
    if live != 4:
        return False, f"The live Deployment has {live} replicas, Git declares 4"
    if st.get("health") != "Healthy":
        return False, f"payments-web is {st.get('health')}"
    return True, ""


def _oos_t3(p: P):
    auto = (app_of(p, "payments-web")["spec"].get("syncPolicy") or {}).get("automated") or {}
    return bool(auto.get("selfHeal")), "Automated sync with self-heal is not enabled: the next manual scale will drift again"


def _oos_keep(p: P):
    dep = manifest(p, "apps/payments-web/deployment.yaml", "Deployment")
    if not dep or dep["spec"].get("replicas") != 4 or container(dep).get("image") != "registry.fixitlab.local/payments-web:2.7.3":
        return False, "Git was edited to match the live cluster: capacity.md says 4 replicas, so git is right and the cluster is wrong"
    return True, ""


LABS.register(
    "gitops-argocd-outofsync", title="payments-web is OutOfSync and never converges",
    ticket="Argo CD shows payments-web Healthy but OutOfSync. Someone scaled it down by hand on Friday night; Git declares 4 replicas, which the capacity plan requires. "
           "Auto-sync is off, so nothing acts on the drift. Bring the cluster back to Git and prevent a repeat.",
    setup=_oos_setup,
    tasks=[
        ("diff-reviewed", "You reviewed the diff between Git and the live Deployment",
         "Open the application, then the Diff of the out-of-sync Deployment. Which side is right? docs/capacity.md settles it.", pred(_oos_t1)),
        ("synced", "payments-web is Synced with 4 live replicas and Healthy",
         "A manual sync applies what git says. It does not change git.", pred(_oos_t2)),
        ("self-heal", "Automated sync with self-heal is enabled on the application",
         "Edit the Application: `spec.syncPolicy.automated.selfHeal: true`.", pred(_oos_t3)),
    ],
    constraints=[pred(_oos_keep)],
    limitations=["`kubectl scale` is modelled by the live replica count; an HPA is not."],
)


# ── 3. a PreSync migration hook fails and blocks the release ────────────────────────────

ORD_DEP = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: orders-api
  namespace: orders
  labels:
    app: orders-api
spec:
  replicas: 2
  selector:
    matchLabels:
      app: orders-api
  template:
    metadata:
      labels:
        app: orders-api
    spec:
      containers:
        - name: api
          image: registry.fixitlab.local/orders-api:3.1.0
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
'''
ORD_SVC = "apiVersion: v1\nkind: Service\nmetadata:\n  name: orders-api\n  namespace: orders\nspec:\n  selector:\n    app: orders-api\n  ports:\n    - port: 80\n      targetPort: 8080\n"
ORD_JOB = '''apiVersion: batch/v1
kind: Job
metadata:
  name: db-migrate
  namespace: orders
  annotations:
    argocd.argoproj.io/hook: PreSync
    argocd.argoproj.io/hook-delete-policy: BeforeHookCreation
    lab.fixitlab.dev/sets-schema: "7"
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: migrate
          image: registry.fixitlab.local/orders-migrate:3.2.0
          env:
            - name: DATABASE_URL
              valueFrom:
                secretKeyRef:
                  name: orders-db-credential
                  key: DATABASE_URL
'''


def _hook_setup(state: dict) -> None:
    files = {"apps/orders-api/deployment.yaml": ORD_DEP, "apps/orders-api/service.yaml": ORD_SVC}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "orders")))
    state["db"] = {"schema": 6}
    cl.add_image(state, "registry.fixitlab.local/orders-api", "3.1.0", serves=["/healthz"], port=8080, max_schema=6, built_from="bootstrap")
    cl.add_image(state, "registry.fixitlab.local/orders-api", "3.2.0", serves=["/healthz"], port=8080, min_schema=7, max_schema=7, built_from="bootstrap")
    cl.add_image(state, "registry.fixitlab.local/orders-migrate", "3.2.0")
    ok, msg = kube.apply_object(state, {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "orders-db-credentials", "namespace": "orders"},
                                        "stringData": {"DATABASE_URL": "postgres://orders@db.internal/orders"}}, "orders")
    assert ok, msg
    cl.argo_app(state, "orders-api", "apps/orders-api", "orders", auto={"prune": False, "selfHeal": False})
    cl.settle(state)
    repo.commit(state["repo"], "main", {"apps/orders-api/migrate-job.yaml": ORD_JOB,
                                        "apps/orders-api/deployment.yaml": ORD_DEP.replace(":3.1.0", ":3.2.0")},
                "release: orders-api 3.2.0 adds order discounts (schema 7)", "dave")
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _hook_t1(p: P):
    job = manifest(p, "apps/orders-api/migrate-job.yaml", "Job")
    if not job:
        return False, "The db-migrate hook was removed: the 3.2.0 release needs schema 7"
    problem = kube.pod_problem(p.s, "orders", job["spec"]["template"]["spec"])
    return (problem is None), (f"The hook's pod cannot start ({problem[0]}): {problem[1]}" if problem else "")


def _hook_t2(p: P):
    app = app_of(p, "orders-api")
    op = app.get("op") or {}
    head = p.head()
    if op.get("revision") != head:
        return False, "Argo CD has not tried the current commit yet"
    if op.get("phase") != "Succeeded":
        return False, f"The last sync of the current commit {op.get('phase', 'did not run')}: {op.get('message', '')}"
    return True, ""


def _hook_t3(p: P):
    o = p.obj("orders", "Deployment", "orders-api")
    img = container(o).get("image", "")
    if not img.endswith(":3.2.0"):
        return False, f"orders-api still runs {img.rsplit('/', 1)[-1]}"
    st = p.status("orders", "Deployment", "orders-api")
    if st["health"] != "Healthy":
        return False, f"orders-api is {st['health']}: {st.get('reason', '')}"
    if int((p.s.get("db") or {}).get("schema", 0)) != 7:
        return False, "The database schema is not at 7: the migration never ran"
    return True, ""


def _hook_keep(p: P):
    job = manifest(p, "apps/orders-api/migrate-job.yaml", "Job")
    if not job:
        return False, "The migration hook was removed instead of repaired"
    ann = (job["metadata"].get("annotations") or {})
    if ann.get("argocd.argoproj.io/hook") != "PreSync":
        return False, "The migration must stay a PreSync hook so it runs before the new version rolls out"
    c = job["spec"]["template"]["spec"]["containers"][0]
    if "orders-migrate" not in c.get("image", ""):
        return False, "The hook no longer runs the migration image"
    if p.obj("orders", "Secret", "orders-db-credentials") is None:
        return False, "The database credentials Secret was removed"
    return True, ""


LABS.register(
    "gitops-argocd-sync-hook-failed", title="orders-api release blocked by a failing PreSync migration hook",
    ticket="The 3.2.0 release of orders-api never rolled out: Argo CD's sync failed at the PreSync hook `db-migrate`. Find why the hook cannot run, fix it in Git, "
           "and let the release roll out with the migration applied. Do not delete or skip the hook.",
    setup=_hook_setup,
    tasks=[
        ("hook-starts", "The db-migrate hook Job can start its pod",
         "Read the failed operation of the application: which task failed and why? Compare names in the Job's env with the Secrets that exist in the orders namespace.", pred(_hook_t1)),
        ("sync-ok", "The latest sync of the current commit succeeded",
         "Argo CD retries once per new commit when auto-sync is on: committing the fix starts a fresh sync.", pred(_hook_t2)),
        ("release-live", "orders-api runs 3.2.0, is Healthy, and the database is at schema 7",
         "The new version refuses to start on schema 6. The hook is what moves the schema.", pred(_hook_t3)),
    ],
    constraints=[pred(_hook_keep)],
    limitations=["A hook Job runs its pod template once: it fails if the pod cannot start (missing Secret key, image, ...). The migration's own SQL is not modelled."],
)


# ── 4. a typo in the kustomize namespace transformer ────────────────────────────────────

PAY_BASE_DEP = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: payments
  labels:
    app: payments
spec:
  replicas: 1
  selector:
    matchLabels:
      app: payments
  template:
    metadata:
      labels:
        app: payments
    spec:
      serviceAccountName: payments-sa
      containers:
        - name: payments
          image: registry.fixitlab.local/payments:4.0.2
          envFrom:
            - configMapRef:
                name: payments-config
          readinessProbe:
            httpGet:
              path: /health
              port: 8080
'''
PAY_BASE = {
    "base/kustomization.yaml": "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - serviceaccount.yaml\n  - role.yaml\n  - configmap.yaml\n  - deployment.yaml\n",
    "base/serviceaccount.yaml": "apiVersion: v1\nkind: ServiceAccount\nmetadata:\n  name: payments-sa\n",
    "base/role.yaml": ("apiVersion: rbac.authorization.k8s.io/v1\nkind: Role\nmetadata:\n  name: payments-config-reader\nrules:\n"
                       "  - apiGroups: ['']\n    resources: [configmaps]\n    verbs: [get, list]\n"
                       "---\napiVersion: rbac.authorization.k8s.io/v1\nkind: RoleBinding\nmetadata:\n  name: payments-config-reader\nroleRef:\n"
                       "  apiGroup: rbac.authorization.k8s.io\n  kind: Role\n  name: payments-config-reader\nsubjects:\n  - kind: ServiceAccount\n    name: payments-sa\n"),
    "base/configmap.yaml": "apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: payments-config\ndata:\n  REGION: eu-west-1\n",
    "base/deployment.yaml": PAY_BASE_DEP,
}
STAGING_KUST_BAD = "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nnamespace: stagng\nresources:\n  - ../../base\n"


def _ns_setup(state: dict) -> None:
    files = {**PAY_BASE, "overlays/staging/kustomization.yaml": STAGING_KUST_BAD}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "staging")))
    cl.add_image(state, "registry.fixitlab.local/payments", "4.0.2", serves=["/health"], port=8080, built_from="bootstrap")
    cl.argo_app(state, "payments-staging", "overlays/staging", "staging", auto={"prune": False, "selfHeal": False})
    state["_ns0"] = sorted(state["cluster"]["namespaces"])
    cl.settle(state)
    tabs(state, ["argocd", "code", "cluster"], "argocd")


def _ns_render(p: P):
    return kube.build(p.files(), "overlays/staging")


def _ns_t1(p: P):
    objs, err = _ns_render(p)
    if err:
        return False, f"overlays/staging does not render: {err}"
    dest = (app_of(p, "payments-staging")["spec"].get("destination") or {}).get("namespace")      # objects without a namespace go to the destination
    bad = sorted({(o.get("metadata") or {}).get("namespace") or dest for o in objs if o.get("kind") not in kube.CLUSTER_SCOPED
                  and ((o.get("metadata") or {}).get("namespace") or dest) != "staging"})
    if bad:
        return False, f"kustomize build puts objects in namespace '{bad[0]}', but this environment is staging"
    return True, ""


def _ns_t2(p: P):
    st = app_status(p, "payments-staging")
    if st.get("sync") != "Synced" or st.get("health") != "Healthy":
        why = (st.get("conditions") or [{}])[0].get("message") or (app_of(p, "payments-staging").get("op") or {}).get("message") or ""
        return False, f"payments-staging is {st.get('sync')}/{st.get('health')}. {why}"[:300]
    return True, ""


def _ns_t3(p: P):
    for kind, name in (("ServiceAccount", "payments-sa"), ("ConfigMap", "payments-config"), ("RoleBinding", "payments-config-reader")):
        if p.obj("staging", kind, name) is None:
            return False, f"{kind}/{name} is not in the staging namespace"
    st = p.status("staging", "Deployment", "payments")
    return (st["health"] == "Healthy"), f"The payments Deployment is {st['health']}: {st.get('reason', '')}"


def _ns_keep(p: P):
    if sorted(p.s["cluster"]["namespaces"]) != sorted(p.s.get("_ns0", [])):
        return False, "A new namespace was created: the objects belong in the existing staging namespace"
    for key, o in p.s["cluster"]["objects"].items():
        if o.get("_tracking", "").startswith("argocd:") and o["kind"] not in kube.CLUSTER_SCOPED and not key.startswith("staging/"):
            return False, f"{key} landed outside staging"
    if (app_of(p, "payments-staging")["spec"]["destination"].get("namespace")) != "staging":
        return False, "The application's destination namespace was changed"
    return True, ""


LABS.register(
    "gitops-kustomize-namespace-mismatch", title="Staging overlay sync fails: namespace not found",
    ticket="payments-staging never syncs: Argo CD reports that a namespace does not exist, although `staging` is there. Fix the overlay so every object lands in `staging` "
           "and the service account can read its config. Do not create extra namespaces.",
    setup=_ns_setup,
    tasks=[
        ("overlay-namespace", "`kustomize build overlays/staging` puts every namespaced object in staging",
         "Read the error of the failed sync, then the overlay's kustomization.yaml. The namespace transformer rewrites every object.", pred(_ns_t1)),
        ("synced-healthy", "payments-staging is Synced and Healthy",
         "Commit the fix; auto-sync tries every new commit once.", pred(_ns_t2)),
        ("rbac-and-config", "The ServiceAccount, ConfigMap and RoleBinding live in staging and the Deployment can read its config",
         "The pods read a ConfigMap by name; a ConfigMap in another namespace does not exist for them.", pred(_ns_t3)),
    ],
    constraints=[pred(_ns_keep)],
    limitations=["Only the kustomize fields resources, namespace, images, replicas and commonLabels are modelled."],
)

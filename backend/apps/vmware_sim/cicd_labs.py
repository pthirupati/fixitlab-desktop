"""Registry and world builder for the graded CI/CD (DevOps) and GitOps labs.

A lab is a repository, the settings around it (secrets, environments, branch protection), a modelled registry, cluster and
cloud account, and a history of commits whose pushes really ran the workflows. `bootstrap` replays that history through the
workflow runner, so the failing run the learner opens, the stale cache entry or the leaked token in a log are produced by the
simulation, not written by hand. Tasks are predicates over the resulting state (see `cicd_graded.P`).
"""

from __future__ import annotations

import copy
from typing import Callable

from . import cicd_actions as actions
from . import cicd_kube as kube
from . import cicd_repo as repo
from . import graded_labs

LABS = graded_labs.LabSet("cicd", families=("cicd_labs_ci", "cicd_labs_ci_more", "cicd_labs_ci_ops", "cicd_labs_gitops", "cicd_labs_gitops_more", "cicd_labs_w2_ci", "cicd_labs_w2_ci2",
                                                  "cicd_labs_w2_helm", "cicd_labs_w2_gitops", "cicd_labs_w2_gitops2",
                                                  "cicd_labs_fixitlab"))

LIMITATIONS = [
    "A training model, not real systems: the workflow runner understands a subset of GitHub Actions (checkout, setup-node, cache, docker login/build-push, AWS OIDC, kube context) and a handful of shell commands; anything else fails with an explicit message.",
    "The registry, Kubernetes cluster, AWS account and Argo CD / Flux controllers are in-session models. Controller intervals are compressed: they reconcile as soon as you change something. Error texts follow the real tools but are not verbatim.",
    "Nothing leaves the lab: no real repository, registry, cluster or cloud account is touched.",
]

REGISTRY = "registry.fixitlab.local"
APP_IMAGE = f"{REGISTRY}/app"


def new_world(files: dict[str, str], *, repo_name: str = "fixitlab/app", namespaces=("default", "kube-system", "production")) -> dict:
    """An empty but complete engine state around a repository."""
    return {
        "repo": repo.new_repo(repo_name, files, author="alice", message="chore: initial import"),
        "settings": {
            "secrets": [], "variables": [], "environments": {}, "workflow_permissions": "read",
            "branch_protection": {},
        },
        "runs": [], "run_seq": 100, "clock": 0, "caches": [], "suites": {},
        "registry": {"images": {
            "node": {"tags": {t: {"digest": f"sha256:node{t}", "serves": None} for t in ("18", "20", "22", "20-alpine")}},
            APP_IMAGE: {"tags": {}},
        }},
        "registry_auth": {"tokens": []},
        "cloud": {"roles": {}}, "cluster": kube.new_cluster(namespaces), "db": {}, "ingress": {},
        "prs": [], "argo": {"apps": {}, "projects": {}}, "flux": {}, "evidence": {},
    }


def add_secret(state: dict, name: str, value: str, scope: str = "repository") -> None:
    state["settings"]["secrets"] = [s for s in state["settings"]["secrets"] if not (s["name"] == name and s["scope"] == scope)]
    state["settings"]["secrets"].append({"name": name, "value": value, "scope": scope, "updated": actions.iso(state["clock"])})


def add_token(state: dict, host: str, user: str, value: str, name: str = "ci-push", active: bool = True) -> dict:
    toks = state["registry_auth"]["tokens"]
    tok = {"id": f"tok-{len(toks) + 1}", "host": host, "user": user, "name": name, "value": value, "active": active,
           "created": actions.iso(state["clock"])}
    toks.append(tok)
    return tok


def add_image(state: dict, name: str, tag: str, **profile) -> None:
    prof = {"digest": stable_digest(name, tag), "serves": None, "port": None}
    prof.update(profile)
    state["registry"]["images"].setdefault(name, {"tags": {}})["tags"][tag] = prof


def stable_digest(name: str, tag: str) -> str:
    import hashlib
    return "sha256:" + hashlib.sha256(f"{name}:{tag}".encode()).hexdigest()[:16]


def add_deployment(state: dict, ns: str, name: str, image: str, *, replicas: int = 2, probe: str | None = None, port: int = 8080,
                   env: list | None = None, labels: dict | None = None, container: str | None = None) -> dict:
    labels = labels or {"app": name}
    c: dict = {"name": container or name, "image": image, "ports": [{"containerPort": port}]}
    if probe:
        c["readinessProbe"] = {"httpGet": {"path": probe, "port": port}}
    if env:
        c["env"] = env
    obj = {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": ns, "labels": dict(labels)},
           "spec": {"replicas": replicas, "selector": {"matchLabels": dict(labels)},
                    "template": {"metadata": {"labels": dict(labels)}, "spec": {"containers": [c]}}}}
    ok, msg = kube.apply_object(state, obj, ns)
    if not ok:
        raise RuntimeError(f"bootstrap: {msg}")
    return kube.find(state, ns, "Deployment", name)


def add_service(state: dict, ns: str, name: str, selector: dict, port: int = 80, target: int = 8080, host: str | None = None) -> dict:
    """A ClusterIP Service; `host` publishes it on the lab's ingress (curl https://<host>/...)."""
    obj = {"apiVersion": "v1", "kind": "Service", "metadata": {"name": name, "namespace": ns, "labels": {"app": name}},
           "spec": {"selector": dict(selector), "ports": [{"port": port, "targetPort": target}]}}
    ok, msg = kube.apply_object(state, obj, ns)
    if not ok:
        raise RuntimeError(f"bootstrap: {msg}")
    if host:
        state["ingress"][host] = [ns, name]
    return kube.find(state, ns, "Service", name)


def replay(state: dict, steps: list[tuple[dict, str] | tuple[dict, str, str]], *, branch: str = "main", run: bool = True) -> None:
    """Apply commits in order; each push runs the workflows exactly as a learner's push would."""
    for step in steps:
        changes, message = step[0], step[1]
        author = step[2] if len(step) > 2 else "alice"
        sha = repo.commit(state["repo"], branch, changes, message, author)
        if run:
            actions.trigger(state, "push", branch, sha, actor=author)
    state["clock"] += 600


def finish(state: dict) -> None:
    """Freeze run numbering so numbers stay stable if history is trimmed, and drop the transient bootstrap clock skew."""
    state["clock"] += 120


# ── GitOps helpers ──────────────────────────────────────────────────────────────

CONFIG_REPO = "fixitlab/gitops-config"


def gitops_world(files: dict[str, str], namespaces=("default", "kube-system")) -> dict:
    from . import cicd_gitops  # noqa: F401
    w = new_world(files, repo_name=CONFIG_REPO, namespaces=namespaces)
    w["runs"] = []
    return w


def argo_app(state: dict, name: str, path: str, namespace: str, *, auto: dict | None = None, options: list | None = None,
             revision: str = "main", ignore: list | None = None) -> None:
    policy: dict = {}
    if auto is not None:
        policy["automated"] = auto
    if options:
        policy["syncOptions"] = list(options)
    spec: dict = {"project": "default",
                  "source": {"repoURL": f"https://github.com/{CONFIG_REPO}.git", "targetRevision": revision, "path": path},
                  "destination": {"server": "https://kubernetes.default.svc", "namespace": namespace}}
    if policy:
        spec["syncPolicy"] = policy
    if ignore:
        spec["ignoreDifferences"] = ignore
    state["argo"]["apps"][name] = {"name": name, "spec": spec, "history": [], "op": None}


def settle(state: dict) -> None:
    """Let the controllers converge (as they would right after the lab was set up) and move the clock."""
    from . import cicd_gitops
    cicd_gitops.tick(state)
    state["clock"] = int(state.get("clock", 0)) + 300


def flux_bootstrap(state: dict, remotes: dict | None = None) -> None:
    """`flux bootstrap`: the root GitRepository and Kustomization, applied by hand once; everything else comes from git."""
    from . import cicd_gitops
    state["flux"] = {"remotes": remotes or {}}
    state["cluster"]["namespaces"].setdefault("flux-system", {})
    root = repo.parse_all(f"""apiVersion: source.toolkit.fluxcd.io/v1
kind: GitRepository
metadata:
  name: flux-system
  namespace: flux-system
spec:
  interval: 1m
  url: https://github.com/{CONFIG_REPO}.git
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
""")[0]
    for o in root:
        ok, msg = kube.apply_object(state, o, "flux-system")
        assert ok, msg

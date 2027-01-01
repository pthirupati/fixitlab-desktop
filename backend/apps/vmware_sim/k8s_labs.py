"""Graded Kubernetes labs (slug prefix ``k8s-``) on the object-model cluster in ``k8s_world`` / ``k8s_ctl``.

Every task is a predicate over the live objects (a Deployment's pod template, a Service's endpoints, a NetworkPolicy's
effect on a real request, a Role's rules, a node's conditions), never a marker the engine sets. A lab passes only when
every task holds AND every constraint holds (collateral damage such as weakening a security control, deleting a
reserved node's taint or widening RBAC fails the lab). Predicates fail closed.

The cluster is a training model of Kubernetes v1.30 semantics, not a real cluster: there is no container runtime, so
what a container does comes from a small per-image contract (listen port, health paths, required environment,
required files, memory working set). Each lab lists what it simplifies in ``LIMITS``.
"""

from __future__ import annotations

from typing import Any

from . import graded_labs
from . import k8s_ctl as C
from . import k8s_describe as D
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W

LABS = graded_labs.LabSet("k8s", families=("k8s_labs_workloads", "k8s_labs_network", "k8s_labs_cluster", "k8s_labs_ops", "k8s_labs_ops2", "k8s_labs_helm",
                                        "k8s_labs_vmware", "k8s_labs_ai", "k8s_labs_ai2", "k8s_labs_k8sgaps", "k8s_labs_gpu2", "k8s_labs_kubeadm", "k8s_labs_hami", "k8s_labs_managed", "k8s_labs_multi", "k8s_labs_security", "k8s_labs_gateway", "k8s_labs_api", "k8s_labs_delivery", "practice_kubernetes"))

LIMITS = [
    "A training model of Kubernetes v1.30 semantics, not a real cluster: there is no container runtime, so what a container does when it "
    "starts is decided from a small contract per image (listening port, health paths, required environment and files, memory working set). "
    "Timings are instant, port-forward is not available (`kubectl top` and the HPA read a declared synthetic load and need metrics-server), and priority/preemption is not modelled.",
]


# --------------------------------------------------------------------------- predicate helpers

def ok(cond: Any, why: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, why)


def obj(state: dict, kind: str, ns: str, name: str) -> dict | None:
    return M.get(state, kind, ns, name)


def pods_of(state: dict, ns: str, **labels: str) -> list[dict]:
    return [p for p in M.listing(state, "Pod", ns) if all(M.labels_of(p).get(k) == v for k, v in labels.items())]


def dep_status(state: dict, ns: str, name: str) -> tuple[int, int, int]:
    d = obj(state, "Deployment", ns, name)
    if d is None:
        return 0, 0, 0
    st = d.get("status") or {}
    return int(d["spec"].get("replicas", 1)), int(st.get("readyReplicas", 0)), int(st.get("updatedReplicas", 0))


def dep_healthy(state: dict, ns: str, name: str, replicas: int | None = None) -> tuple[bool, str]:
    d = obj(state, "Deployment", ns, name)
    if d is None:
        return False, f"deployment {name} does not exist"
    want, ready, updated = dep_status(state, ns, name)
    if replicas is not None and want != replicas:
        return False, f"{name} must keep {replicas} replicas (it has {want})"
    if want == 0:
        return False, f"{name} has no replicas"
    pods = C.pods_of_deployment(state, d)
    active = [p for p in pods if not C.is_terminating(p)]
    bad = [p for p in active if not C.pod_ready(p)]
    if ready < want or bad or updated < want or len(active) != want:
        worst = D.pod_status(bad[0]) if bad else "not all replicas updated"
        return False, f"{name} has {ready}/{want} replicas ready (a pod is {worst})"
    return True, ""


def toolbox_pod(state: dict, ns: str, deploy: str = "toolbox") -> dict | None:
    d = obj(state, "Deployment", ns, deploy)
    if d is None:
        return None
    for p in sorted(C.pods_of_deployment(state, d), key=M.name_of):
        if C.pod_ready(p):
            return p
    return None


def reach(state: dict, ns: str, url: str, status: int = 200, contains: str | None = None, via: str = "toolbox",
          headers: dict | None = None) -> tuple[bool, str]:
    pod = toolbox_pod(state, ns, via)
    if pod is None:
        return False, f"the {via} pod in {ns} is not running, so {url} cannot be tested"
    res = N.http_request(state, pod, url, headers)
    if not res["ok"]:
        return False, f"{url} from {via}: {res['error']}"
    if res["status"] != status:
        return False, f"{url} answered HTTP {res['status']} instead of {status}"
    if contains and contains not in res["body"]:
        return False, f"{url} answered {status} but the body is not what the application should return"
    return True, ""


def audit_has(state: dict, verbs: tuple[str, ...], kind: str = "", name_prefix: str = "", ns: str = "") -> bool:
    for a in state.get("audit") or []:
        if a["verb"] in verbs and (not kind or a["kind"] == kind) and (not name_prefix or a["name"].startswith(name_prefix)) and (not ns or a["ns"] == ns):
            return True
    return False


def unchanged(state: dict, kind: str, ns: str, name: str, what: str) -> tuple[bool, str]:
    base = (state.get("baseline") or {}).get("specs", {}).get(kind, {}).get(M.key(kind, ns, name))
    o = obj(state, kind, ns, name)
    if o is None:
        return False, f"{what} was deleted: it was not part of the ticket"
    cur = o.get("spec", o.get("data", o.get("rules")))
    return ok(cur == base, f"{what} was changed: it was not part of the ticket")


def lab_tasks(*items: tuple[str, str, str, Any]) -> list[tuple[str, str, str, Any]]:
    return list(items)


def container(state: dict, ns: str, dep: str, idx: int = 0) -> dict:
    return obj(state, "Deployment", ns, dep)["spec"]["template"]["spec"]["containers"][idx]


def tpl_spec(state: dict, ns: str, dep: str) -> dict:
    return obj(state, "Deployment", ns, dep)["spec"]["template"]["spec"]


def shop_world(state: dict, ns: str = "shop", toolbox: bool = True) -> None:
    W.ensure_namespace(state, ns)
    if toolbox:
        W.add_toolbox(state, ns)


def register(slug: str, *, title: str, ticket: str, setup, tasks, constraints=None, limitations=None) -> None:
    LABS.register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints or [],
                  limitations=(limitations or []) + LIMITS)

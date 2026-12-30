"""What CI/CD and the service mesh deploy shows in the environment's Kubernetes console.

The CI/CD and mesh consoles model their own cluster objects. Once the learner has acted in one of them, its healthy
Deployments are listed in the Kubernetes console of the same environment (marked with where they come from), and follow
their health from then on. A workload a lab starts broken is not carried over, and a graded Kubernetes cluster is its
own exercise: it is never changed.
"""

from __future__ import annotations

import logging

from apps.labs.provisioner.simulation import sim_store

logger = logging.getLogger(__name__)

ACTED = "k8s_deploys"  # which of the consoles below the learner has changed something in
SOURCES = ("cicd", "mesh")

sim_store.register(ACTED, prefix=ACTED, ttl=4 * 3600)


def note_deploy(env_id, console: str) -> None:
    acted = dict(sim_store.load(str(env_id), ACTED) or {})
    if not acted.get(console):
        sim_store.save(str(env_id), ACTED, {**acted, console: True})


def _cicd_workloads(state: dict) -> list[dict]:
    from . import cicd_kube

    out = []
    for key, obj in ((state.get("cluster") or {}).get("objects") or {}).items():
        namespace, kind, name = key.split("/")
        if kind != "Deployment":
            continue
        status = cicd_kube.workload_status(state, obj)
        containers = (((obj.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or [{}]
        out.append({"name": name, "namespace": namespace, "replicas": int(status.get("desired") or 0),
                    "ready": int(status.get("ready") or 0), "healthy": status.get("health") == "Healthy",
                    "image": str(containers[0].get("image") or "")})
    return out


def _mesh_workloads(state: dict) -> list[dict]:
    out = []
    pods = (state.get("cluster") or {}).get("pods") or {}
    for key, deploy in ((state.get("world") or {}).get("deploys") or {}).items():
        namespace, name = key.split("/")
        replicas, ready = int(deploy.get("replicas", 1)), len(pods.get(key) or [])
        version = (deploy.get("labels") or {}).get("version") or "v1"
        out.append({"name": name, "namespace": namespace, "replicas": replicas, "ready": min(ready, replicas),
                    "healthy": ready >= replicas, "image": f"{name}:{version}"})
    return out


def resources(source: str, entry: dict) -> list[dict]:
    """The Deployments of a CI/CD or mesh console for the shared resource index (company view and event feed)."""
    read = _cicd_workloads if source == "cicd" else _mesh_workloads
    return [sim_store.resource(source, "workload", w["name"],
                               "up" if w["healthy"] else "degraded" if w["ready"] else "down", scope=w["namespace"],
                               attrs={"replicas": w["replicas"], "ready": w["ready"], "image": w["image"]})
            for w in read((entry or {}).get("state") or {})]


def reflect(env_id, state: dict) -> bool:
    """The other direction: a Deployment scaled or re-imaged in the Kubernetes console is changed in the console that
    deployed it, so the two do not disagree (and the next mirror does not undo it)."""
    changed = False
    for dep in state.get("deployments", []):
        source, mirrored = dep.get("source"), dep.get("mirrored")
        if source not in SOURCES or not mirrored or [dep["replicas"], dep["image"]] == mirrored:
            continue
        entry = sim_store.load(str(env_id), source)
        theirs = (entry or {}).get("state") or {}
        if source == "cicd":
            obj = ((theirs.get("cluster") or {}).get("objects") or {}).get(
                f"{dep['namespace']}/Deployment/{dep['name']}")
            if obj is None:
                continue
            obj["spec"]["replicas"] = dep["replicas"]
            containers = ((obj["spec"].get("template") or {}).get("spec") or {}).get("containers")
            if containers and dep["image"] != mirrored[1]:
                containers[0]["image"] = dep["image"]
        else:
            key = f"{dep['namespace']}/{dep['name']}"
            deploy = ((theirs.get("world") or {}).get("deploys") or {}).get(key)
            if deploy is None:
                continue
            from . import mesh_labs

            deploy["replicas"] = dep["replicas"]
            cluster = theirs["cluster"]
            cluster["pods"] = mesh_labs.build_pods(theirs["world"], cluster["ns_labels"], cluster["gen"], only=key,
                                                   old=cluster["pods"])
        sim_store.save(str(env_id), source, entry)
        dep["mirrored"] = [dep["replicas"], dep["image"]]
        changed = True
    return changed


@sim_store.locked
def mirror(env_id) -> bool:
    """Bring the Kubernetes console up to date with what was deployed. True when it changed."""
    sim_store._load_engines()  # noqa: SLF001
    acted = sim_store.load(str(env_id), ACTED) or {}
    if not acted:
        return False
    entry = sim_store.load(str(env_id), "kubernetes")
    state = (entry or {}).get("state")
    if not state or state.get("graded"):
        return False
    reflected = reflect(env_id, state)
    wanted = []
    for source, read in (("cicd", _cicd_workloads), ("mesh", _mesh_workloads)):
        if not acted.get(source):
            continue
        try:
            found = (sim_store.load(str(env_id), source) or {}).get("state") or {}
            wanted += [{**w, "source": source} for w in read(found)]
        except Exception:  # a console that cannot be read is left out
            logger.warning("could not read the %s deployments of %s", source, env_id, exc_info=True)
    changed = reflected
    for workload in wanted:
        changed = _apply(state, workload) or changed
    if changed:
        sim_store.save(str(env_id), "kubernetes", entry)
    return changed


def _apply(state: dict, workload: dict) -> bool:
    from . import k8s_engine

    name, namespace = workload["name"], workload["namespace"]
    replicas, ready, image = workload["replicas"], workload["ready"], workload["image"]
    deployments = state.setdefault("deployments", [])
    dep = next((d for d in deployments if d["name"] == name and d["namespace"] == namespace), None)
    if dep is None:
        if not workload["healthy"]:
            return False
        dep = k8s_engine._deployment(name, namespace, replicas, ready, ready, image)  # noqa: SLF001
        dep["source"] = workload["source"]
        deployments.append(dep)
    elif dep.get("source") != workload["source"]:
        return False  # the cluster's own workload of that name
    elif (dep["replicas"], dep["readyReplicas"], dep["image"]) == (replicas, ready, image):
        if dep.get("mirrored") == [replicas, image]:
            return False
    dep["mirrored"] = [replicas, image]  # what the source console holds; a later difference was made here
    dep.update(replicas=replicas, readyReplicas=ready, availableReplicas=ready, updatedReplicas=replicas, image=image)
    namespaces = state.setdefault("namespaces", [])
    if not any(n["name"] == namespace for n in namespaces):
        namespaces.append({"name": namespace, "status": "Active", "labels": {}})
    nodes = [n["name"] for n in state.get("nodes", []) if n.get("status") == "Ready" and not n.get("unschedulable")]
    pods = [p for p in state.get("pods", []) if not (p["namespace"] == namespace and p["labels"].get("app") == name)]
    for i in range(replicas):
        running = i < ready and bool(nodes)
        pods.append(k8s_engine._pod(  # noqa: SLF001
            f"{name}-{i}", namespace, {"app": name}, phase="Running" if running else "Pending",
            node=nodes[i % len(nodes)] if nodes else "", container_name=name, container_image=image,
            container_state="running" if running else "waiting", age_seconds=2))
    state["pods"] = pods
    return True

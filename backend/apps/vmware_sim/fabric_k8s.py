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
# On a Deployment another console put here: which one, what it held when last copied, and whether its release is down.
SOURCE_KEY, MIRRORED_KEY, DOWN_KEY = "fixitlab.io/deployed-by", "fixitlab.io/deployed-state", "fixitlab.io/release-down"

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
    from . import k8s_model as M

    changed = False
    for deployment in M.listing(state, "Deployment"):
        notes = deployment["metadata"].get("annotations") or {}
        source, mirrored = notes.get(SOURCE_KEY), notes.get(MIRRORED_KEY)
        if source not in SOURCES or not mirrored or _held(deployment) == mirrored:
            continue
        dep = {"name": M.name_of(deployment), "namespace": M.ns_of(deployment), "replicas": deployment["spec"].get("replicas", 1),
               "image": deployment["spec"]["template"]["spec"]["containers"][0]["image"]}
        entry = sim_store.load(str(env_id), source)
        theirs = (entry or {}).get("state") or {}
        if source == "cicd":
            obj = ((theirs.get("cluster") or {}).get("objects") or {}).get(
                f"{dep['namespace']}/Deployment/{dep['name']}")
            if obj is None:
                continue
            obj["spec"]["replicas"] = dep["replicas"]
            containers = ((obj["spec"].get("template") or {}).get("spec") or {}).get("containers")
            if containers and dep["image"] != mirrored.split(" ", 1)[1]:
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
        notes[MIRRORED_KEY] = _held(deployment)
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
    if not state or "objs" not in state or state.get("graded"):
        return False
    from . import k8s_ctl, k8s_world

    changed = reflect(env_id, state)
    for source, read in (("cicd", _cicd_workloads), ("mesh", _mesh_workloads)):
        if not acted.get(source):
            continue
        try:
            found = (sim_store.load(str(env_id), source) or {}).get("state") or {}
            for workload in read(found):
                changed = _apply(state, {**workload, "source": source}) or changed
        except Exception:  # a console that cannot be read is left out
            logger.warning("could not read the %s deployments of %s", source, env_id, exc_info=True)
    if changed:
        k8s_ctl.reconcile(state)
        k8s_world.project(state)
        sim_store.save(str(env_id), "kubernetes", entry)
    return changed


def _held(dep: dict) -> str:
    """The replicas and image of a Deployment, as recorded when it was last copied."""
    return f'{dep["spec"].get("replicas", 1)} {dep["spec"]["template"]["spec"]["containers"][0]["image"]}'


def _apply(state: dict, workload: dict) -> bool:
    from . import k8s_api, k8s_company, k8s_world
    from . import k8s_model as M

    name, namespace, image = workload["name"], workload["namespace"], workload["image"]
    replicas, ready = workload["replicas"], workload["ready"]
    dep = M.get(state, "Deployment", namespace, name)
    if dep is None and not workload["healthy"]:
        return False
    notes = (dep["metadata"].get("annotations") or {}) if dep else {}
    if dep is not None and notes.get(SOURCE_KEY) != workload["source"]:
        return False  # the cluster's own workload of that name
    down = bool(replicas) and not ready
    if dep is not None and notes.get(MIRRORED_KEY) == f"{replicas} {image}" and bool(notes.get(DOWN_KEY)) == down:
        return False  # the source console has not changed; a later difference was made here
    k8s_company.image_for(state, image, name=name)
    override = {"startup_error": {"code": 1, "log": [f"FATAL {name} did not become ready in its release"]}} if down else {}
    k8s_world.tag_override(state, image, **override)
    k8s_world.ensure_namespace(state, namespace)
    annotations = {SOURCE_KEY: workload["source"], MIRRORED_KEY: f"{replicas} {image}", **({DOWN_KEY: "true"} if down else {})}
    k8s_api.apply(state, {
        "apiVersion": "apps/v1", "kind": "Deployment",
        "metadata": {"name": name, "namespace": namespace, "labels": {"app": name}, "annotations": annotations},
        # A release going down or coming back changes the template, so Recreate replaces the running pods with it.
        "spec": {"replicas": replicas, "selector": {"matchLabels": {"app": name}}, "strategy": {"type": "Recreate"},
                 "template": {"metadata": {"labels": {"app": name}, **({"annotations": {DOWN_KEY: "true"}} if down else {})},
                              "spec": {"containers": [{"name": name, "image": image}]}}},
    }, namespace)
    return True

"""Which cluster the OS terminal of a lab without a Kubernetes world of its own talks to.

A lab has one cluster, the one its console and grader read:
- a service mesh or OpenTelemetry lab: its own engine's (`mesh_engine`, `otel_engine`);
- any other lab on the general-purpose terminal: the company cluster, which the Kubernetes console and the data center
  view read too, so a node fault raised on the floor shows in all three.

Node commands always go to the company cluster: the mesh and collector engines do not model nodes.
`CompanyMesh` is what `istioctl` and `linkerd` see of the company cluster.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

from apps.labs.provisioner.simulation import sim_store

from . import k8s_engine

_NODES = re.compile(r"^kubectl\s+(?:(?:get|describe|top)\s+(?:nodes?|no)(?![\w-])|(?:cordon|uncordon|drain)\s)")


def own_engine(slug: str) -> str:
    """"mesh", "otel" or "": the engine that holds this lab's cluster."""
    from . import mesh_engine, otel_engine

    if mesh_engine.LABS.has_lab(slug):
        return "mesh"
    if otel_engine.LABS.has_lab(slug):
        return "otel"
    return ""


def lab_command(sid: str, slug: str, line: str, read_file) -> tuple[bool, str] | None:
    """(ok, output) from the lab's own engine, or None when the company cluster answers. Manifests written in the
    terminal (`-f name`) are handed to the engine first."""
    kind = own_engine(slug)
    if not kind or _NODES.match(line):
        return None
    from . import cfglab, mesh_engine, otel_engine

    engine = mesh_engine if kind == "mesh" else otel_engine
    entry = engine._ensure(sid, slug)  # noqa: SLF001
    state = entry["state"]
    words = line.split()
    for flag, path in zip(words, words[1:]):
        name = path.rsplit("/", 1)[-1]
        if flag in ("-f", "--filename") and name in state["files"]:
            text = read_file(path)
            # The copy of the deployed collector configuration the terminal is given is not the learner's edit.
            if text is not None and not text.startswith("# Deployed configuration") and len(text) <= engine.MAX_FILE:
                state["files"][name] = text
            line = line.replace(path, name)
    ok, out = engine._cmd(entry if kind == "mesh" else state, line)  # noqa: SLF001
    entry.setdefault("cmdlog", []).append({"cmd": line, "ok": ok, "out": out})
    entry["cmdlog"] = entry["cmdlog"][-80:]
    cfglab.save_session(engine.PREFIX, sid, entry)
    return ok, out


# --------------------------------------------------------------------------- istioctl / linkerd on the company cluster

@sim_store.locked
def _change(session_id: str, slug: str, lines: list[str], images: list[tuple[str, int, str]]) -> None:
    from . import k8s_company, k8s_multi, k8s_world

    entry = k8s_engine._ensure_session(session_id, slug)  # noqa: SLF001
    state = entry["state"]
    for ref, port, name in images:
        k8s_company.image_for(state, ref, port, name)
    for line in lines:
        k8s_multi.run_line(state, line)
    k8s_world.project(state)
    k8s_engine._save_session(str(session_id), entry)  # noqa: SLF001


class CompanyMesh:
    """The read-only view of the cluster that the mesh command line tools use, plus installing Istio."""

    def __init__(self, sid: str, slug: str):
        self.sid, self.slug = sid, slug

    def _cluster(self) -> dict:
        return k8s_engine.get_state(self.sid, self.slug)["cluster"]

    @property
    def namespaces(self) -> list[str]:
        return [n["name"] for n in self._cluster()["namespaces"]]

    @property
    def ns_labels(self) -> dict:
        return {n["name"]: n.get("labels") or {} for n in self._cluster()["namespaces"]}

    @property
    def pods(self) -> list[SimpleNamespace]:
        return [SimpleNamespace(name=p["name"], namespace=p["namespace"], status=p["status"], ready=p["ready"], labels=p["labels"],
                                containers=[c["name"] for c in p["containers"]], ip=p.get("podIP"),
                                owner=p["name"].rsplit("-", 2)[0]) for p in self._cluster()["pods"]]

    @property
    def services(self) -> list[SimpleNamespace]:
        pods = self.pods
        out = []
        for s in self._cluster()["services"]:
            port = (s["ports"] or [{"port": 0, "targetPort": 0}])[0]
            selector = s.get("selector") or {}
            out.append(SimpleNamespace(
                name=s["name"], namespace=s["namespace"], port=port["port"], target_port=port["targetPort"], cluster_ip=s["clusterIP"],
                selector=selector, endpoints=[f"{p.ip}:{port['targetPort']}" for p in pods if selector and p.status == "Running"
                                              and p.namespace == s["namespace"] and selector.items() <= p.labels.items()]))
        return out

    def install_mesh(self, version: str) -> None:
        manifest = ('{"apiVersion":"apps/v1","kind":"Deployment","metadata":{"name":"istiod","namespace":"istio-system"},'
                    '"spec":{"replicas":1,"selector":{"matchLabels":{"app":"istiod"}},"template":{"metadata":{"labels":{"app":"istiod"}},'
                    '"spec":{"containers":[{"name":"discovery","image":"docker.io/istio/pilot:' + version + '"}]}}}}')
        _change(self.sid, self.slug, ["kubectl create namespace istio-system", f"kubectl apply -f - <<__MESH__\n{manifest}\n__MESH__"],
                [(f"docker.io/istio/pilot:{version}", 15012, "istiod"), (f"docker.io/istio/proxyv2:{version}", 15090, "istio-proxy")])

    def uninstall_mesh(self) -> None:
        _change(self.sid, self.slug, ["kubectl delete namespace istio-system"], [])

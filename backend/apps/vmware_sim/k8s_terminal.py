"""Which cluster the OS terminal of a lab without a Kubernetes world of its own talks to.

A lab has one cluster, the one its console and grader read:
- a service mesh, OpenTelemetry or GKE lab: its own engine's (`mesh_engine`, `otel_engine`, `gcp_engine`);
- any other lab: the company cluster, which the Kubernetes console and the data center view read too, so a node fault
  raised on the floor shows in all three. This holds on every lab terminal, whatever machine the lab's technology gives it;
  only a lab whose fault is planted in the terminal's own cluster (`keeps_own_cluster`) still uses that one.

Node commands of a mesh or collector lab go to the company cluster: those engines do not model nodes.
`CompanyMesh` is what `istioctl` and `linkerd` see of the company cluster, `MeshLab` what they see of a mesh lab's.
"""
from __future__ import annotations

import re
from types import SimpleNamespace

from apps.labs.provisioner.simulation import sim_store

from . import k8s_engine

_NODES = re.compile(r"^kubectl\s+(?:(?:get|describe|top)\s+(?:nodes?|no)(?![\w-])|(?:cordon|uncordon|drain)\s)")


def keeps_own_cluster(slug: str) -> bool:
    """Labs planted in the terminal's own cluster: nodes that are VMware machines, and a broken GPU device plugin."""
    from apps.labs.provisioner.simulation.vmware_bridge import is_k8s_cross_tech_scenario

    s = (slug or "").lower()
    return (is_k8s_cross_tech_scenario(s) or "gpu-operator" in s or "device-plugin" in s or "nvidia.com/gpu" in s
            or ("k8s" in s and "gpu" in s))


def follows_lab(engine) -> bool:
    """Whether this terminal's Kubernetes tools read the lab's cluster. A tutorial's machine has no lab session and keeps
    its own, and so does the terminal of a Kubernetes lab, which `simulation_modules` routes itself."""
    if not getattr(engine, "lab_session_id", None):
        return False
    sim_type = getattr(engine, "simulation_type", "")
    return sim_type == "generic" or (sim_type != "kubernetes" and not keeps_own_cluster(engine.scenario_slug))


def cluster_view(engine):
    """What `istioctl` and `linkerd` read on a lab terminal, or None for the terminal's own cluster."""
    if not follows_lab(engine):
        return None
    kind = MeshLab if own_engine(engine.scenario_slug) == "mesh" else CompanyMesh
    return kind(str(engine.lab_session_id), engine.scenario_slug)


def own_engine(slug: str) -> str:
    """"mesh", "otel", "gke" or "": the engine that holds this lab's cluster."""
    from . import mesh_engine, otel_engine
    from .gcp_labs import LABS as gcp_labs

    if "gke" in (slug or "") and gcp_labs.has_lab(slug):
        return "gke"
    if mesh_engine.LABS.has_lab(slug):
        return "mesh"
    if otel_engine.LABS.has_lab(slug):
        return "otel"
    return ""


def lab_command(sid: str, slug: str, line: str, read_file) -> tuple[bool, str] | None:
    """(ok, output) from the lab's own engine, or None when the company cluster answers. Manifests written in the
    terminal (`-f name`) are handed to the engine first."""
    kind = own_engine(slug)
    if kind == "gke":
        return _gke_command(sid, slug, line)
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


def _gke_command(sid: str, slug: str, line: str) -> tuple[bool, str]:
    """kubectl against the project's GKE cluster, the one the Cloud Console and the grader read."""
    from . import gcp_cli_ext, gcp_engine

    state = gcp_engine._ensure(sid, slug)["state"]  # noqa: SLF001
    if not state.get("session", {}).get("logged_in"):
        # The lab terminal comes with gcloud already authenticated, so it does not depend on the console's sign-in.
        gcp_engine.apply_action(sid, "login", {})
        state = gcp_engine._ensure(sid, slug)["state"]  # noqa: SLF001
    positionals, opts = gcp_engine._gc_parse(line.split()[1:])  # noqa: SLF001
    res = gcp_cli_ext.kubectl(state, sid, gcp_engine.apply_action, positionals, opts)
    return res["ok"], res["stdout"] or res["stderr"]


# --------------------------------------------------------------------------- istioctl / linkerd on a mesh lab

class MeshLab:
    """The read-only view of a mesh lab's cluster for the terminal's mesh command line tools. Its control plane is
    already installed, and only the lab's own engine changes it."""

    def __init__(self, sid: str, slug: str):
        self.sid, self.slug = sid, slug
        self.linkerd = "linkerd" in slug

    def _state(self) -> dict:
        from . import mesh_engine

        return mesh_engine._ensure(self.sid, self.slug)["state"]  # noqa: SLF001

    @property
    def _control_plane(self) -> tuple[str, tuple[str, ...]]:
        if self.linkerd:
            return "linkerd", ("linkerd-destination", "linkerd-identity", "linkerd-proxy-injector")
        return "istio-system", ("istiod",)

    @property
    def namespaces(self) -> list[str]:
        return list(dict.fromkeys([*self._state()["cluster"]["ns_labels"], self._control_plane[0]]))

    @property
    def ns_labels(self) -> dict:
        return self._state()["cluster"]["ns_labels"]

    @property
    def pods(self) -> list[SimpleNamespace]:
        from . import mesh_cli

        proxy = "linkerd-proxy" if self.linkerd else "istio-proxy"
        out = []
        for p in mesh_cli.all_pods(self._state()):
            containers = ["app", proxy] if p["sidecar"] else ["app"]
            out.append(SimpleNamespace(name=p["name"], namespace=p["ns"], status="Running", labels=p["labels"], owner=p["deploy"],
                                       containers=containers, ready=f"{len(containers)}/{len(containers)}", ip=mesh_cli.pod_ip(p["name"])))
        namespace, names = self._control_plane
        # The engine lists the workloads and gateways; the control plane itself is added here.
        missing = [n for n in names if not any(p.namespace == namespace and p.name.startswith(n) for p in out)]
        out += [SimpleNamespace(name=f"{n}-7f9c6d8b5-q2xvn", namespace=namespace, status="Running", labels={"app": n}, owner=n,
                                containers=[n], ready="1/1", ip=mesh_cli.pod_ip(n)) for n in missing]
        return out

    @property
    def services(self) -> list[SimpleNamespace]:
        from . import mesh_cli

        state, pods = self._state(), self.pods
        out = []
        for key, svc in state["world"]["services"].items():
            namespace, name = key.split("/")
            port = svc["ports"][0]["port"]
            selector = svc.get("selector") or {}
            out.append(SimpleNamespace(
                name=name, namespace=namespace, port=port, target_port=port, cluster_ip=mesh_cli.cluster_ip(key), selector=selector,
                endpoints=[f"{p.ip}:{port}" for p in pods if selector and p.namespace == namespace and selector.items() <= p.labels.items()]))
        return out

    def install_mesh(self, version: str) -> None:
        """The control plane of a mesh lab is already running."""

    def uninstall_mesh(self) -> None:
        from apps.labs.provisioner.simulation.tech_cli import Usage

        raise Usage("Error: this lab's control plane carries the traffic being graded and is not removed from this terminal")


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

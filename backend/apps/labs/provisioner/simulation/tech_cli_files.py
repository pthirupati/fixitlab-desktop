"""Files and cluster objects the technology labs talk about, so that their tools have something real to read."""
from __future__ import annotations

import re

from .tech_cli_platform import _sid

OTEL_CONFIG = "/etc/otelcol/config.yaml"
_OTEL_DEFAULT = """receivers:
  otlp:
    protocols:
      grpc:
        endpoint: 0.0.0.0:4317
      http:
        endpoint: 0.0.0.0:4318
processors:
  batch: {}
exporters:
  debug: {}
service:
  pipelines:
    traces:
      receivers: [otlp]
      processors: [batch]
      exporters: [debug]
"""
COSIGN_PUB = "-----BEGIN PUBLIC KEY-----\nrelease-team\n-----END PUBLIC KEY-----\n"


def _slug(shell) -> str:
    return (getattr(shell.state, "scenario_slug", "") or "").lower()


def seed(shell) -> None:
    """Plant a lab's configuration files once; never overwrites what the learner changed."""
    slug = _slug(shell)
    if re.match(r"(devsecops|dso)-|academy-devsecops", slug):
        path = shell.state.resolve_path("cosign.pub")
        if shell.state.read_file(path) is None:
            shell.state.write_file(path, COSIGN_PUB)
    if re.match(r"otel-|academy-opentelemetry", slug) and shell.state.read_file(OTEL_CONFIG) is None:
        shell.state.write_file(OTEL_CONFIG, _OTEL_DEFAULT)


def refresh_otel(shell) -> None:
    """A graded collector lab is edited in its console: show the configuration that is deployed there."""
    from apps.vmware_sim import otel_engine

    slug = _slug(shell)
    if slug.startswith("otel-") and otel_engine.LABS.has_lab(slug):
        text = otel_engine._ensure(_sid(shell), slug)["state"]["applied"]["collector.yaml"]  # noqa: SLF001
        shell.state.write_file(OTEL_CONFIG, "# Deployed configuration (edit and apply it in the console).\n" + text)


def mesh_command(shell, line: str):
    """(ok, output) from a graded mesh lab's own cluster, or None when this lab has no mesh console (or, in an academy
    mesh lab, for the subcommands only the terminal's own istioctl has, which then read that same cluster)."""
    from apps.vmware_sim import cfglab, mesh_engine

    slug = _slug(shell)
    academy = slug.startswith("academy-service-mesh")
    if not ((slug.startswith("mesh-") or academy) and mesh_engine.LABS.has_lab(slug)):
        return None
    entry = mesh_engine._ensure(_sid(shell), slug)  # noqa: SLF001
    result = mesh_engine._cmd(entry, line)  # noqa: SLF001
    if academy and not result[0] and result[1].startswith(("usage: istioctl analyze", "Error: usage: istioctl install")):
        return None
    cfglab.save_session(mesh_engine.PREFIX, _sid(shell), entry)
    return result


def seed_mesh(shell) -> None:
    """A mesh practice lab's cluster has the control plane it is about, with sidecars on the workloads."""
    slug = _slug(shell)
    if not slug.startswith("mesh-"):
        return
    from .k8s_cluster import K8sPod

    cluster = shell.k8s_cluster()
    linkerd = "linkerd" in slug
    namespace, proxy = ("linkerd", "linkerd-proxy") if linkerd else ("istio-system", "istio-proxy")
    if any(p.namespace == namespace for p in cluster.pods):
        return
    workloads = [p for p in cluster.pods if p.namespace == "default"]
    for pod in workloads:
        pod.containers = [*pod.containers, proxy]
        pod.ready = f"{len(pod.containers)}/{len(pod.containers)}"
    if namespace not in cluster.namespaces:
        cluster.namespaces.append(namespace)
    for name in (("linkerd-destination", "linkerd-identity", "linkerd-proxy-injector") if linkerd else ("istiod",)):
        cluster.pods.append(K8sPod(f"{name}-7f9c6d8b5-q2xvn", namespace=namespace, image=f"{name}:stable",
                                   labels={"app": name}, owner=name))

"""Where the product and topic labs sit in the company: their configuration items and the changes their work needs.

Derived from the lab declarations (``product_kit``, ``windows_product`` and ``devkit``), so a new lab joins the CMDB,
monitoring, the incident queue and change control without a list to edit.  No database here.
"""
from __future__ import annotations

import re

from . import devkit
from . import product_kit as kit

# (technology or "*", object kind) -> (CMDB kind, physical). The object's name is a host name.
MACHINES = {
    ("baremetal", "node"): ("server", True), ("commvault", "node"): ("backup", True), ("dellemc", "sds"): ("storage", True),
    ("openstack", "chassis"): ("server", True), ("openstack", "node"): ("server", True), ("netapp", "cluster"): ("storage", True),
    ("windows", "node"): ("vm", False), ("vmware", "host"): ("hypervisor", True),
    ("*", "host"): ("vm", False), ("*", "vm"): ("vm", False), ("*", "client"): ("vm", False), ("*", "head"): ("vm", False),
}
# Object kinds that are assets of their own; every other kind is a setting of the product.
ASSETS = {
    "cluster": "k8s_cluster", "instance": "database", "sqldb": "database", "database": "database", "datastore": "datastore",
    "filesystem": "service", "switch": "switch", "router": "router", "endpoint": "service", "function": "function", "app": "service",
    "containerapp": "service", "bucket": "service", "storage-account": "service", "vault": "service", "pipeline": "service",
    "repository": "service", "volume": "service", "share": "service", "lun": "service", "pool": "service", "array": "storage",
}
OWNERS = {"vmware": "Virtualization", "aws": "Platform", "azure": "Platform", "gcp": "Platform", "openstack": "Platform", "terraform": "Platform",
          "windows": "Platform", "commvault": "Backup", "netapp": "Storage", "dellemc": "Storage", "networking": "Network", "linux": "Linux",
          "rhel-linux": "Linux", "gpu": "AI Platform", "amd": "AI Platform", "ai-infra": "AI Platform", "ai-ml": "AI Platform",
          "baremetal": "Datacenter Operations", "mysql": "Database", "postgresql": "Database", "prometheus": "Monitoring",
          "grafana": "Monitoring", "opentelemetry": "Monitoring", "security": "Security", "soc": "Security", "nmap": "Security",
          "wireshark": "Network", "devsecops-supplychain": "Security", "peoplesoft": "Application", "java": "Application",
          "shell-script": "Linux", "ansible": "Platform", "devops": "Application", "docker": "Platform", "gitops": "Platform",
          "service-mesh": "Platform"}


def declarations() -> dict:
    """{slug: {tech, world, verbs, symptom, text, fix}} for every product lab (terminal and Windows) and topic lab."""
    from apps.labs.provisioner.simulation import linux_labs  # registers the tracks
    from apps.vmware_sim.windows_product import WLABS

    out = {slug: kit.SPECS[slug] for slug in kit.OWN & kit.SPECS.keys()}
    for slug in file_labs():  # labs graded on files: no product objects or subcommands
        lab = linux_labs.LABS[slug]
        out[slug] = {"tech": lab.tech, "world": {}, "verbs": [], "symptom": lab.symptom, "text": " ".join((lab.ticket, lab.symptom, lab.summary)),
                     "fix": list(lab.fix)}
    for slug, d in WLABS.items():
        out[slug] = {"tech": "windows", "world": d["world"], "verbs": d["verbs"], "symptom": d["symptom"],
                     "text": " ".join((d["ticket"], d["symptom"], d["goal"])), "fix": d["fix"]}
    return out


def file_labs() -> set[str]:
    """The labs graded on files alone: the topic labs, and the product labs without product objects."""
    return (kit.OWN - kit.SPECS.keys()) | devkit.SLUGS.keys()


def objects(decl: dict) -> list[tuple[str, str, dict]]:
    return [(kind, str(name), obj) for kind, objs in decl["world"].items() if isinstance(objs, dict) for name, obj in objs.items()]


def machine(tech: str, kind: str, name: str):
    """(CMDB kind, physical) when this object is a host, else None."""
    if not re.fullmatch(r"[a-z][a-z0-9-]*\d[a-z0-9-]*|[a-z]+(-[a-z0-9]+)+", name, re.I):
        return None
    return MACHINES.get((tech, kind)) or MACHINES.get(("*", kind))


def words(decl: dict) -> set[str]:
    """Every host-name-like token of the lab's text, objects and solution."""
    text = " ".join((decl["text"], repr(decl["world"]), " ".join(map(str, decl["fix"])))).lower()
    return {w.strip(".-") for w in re.findall(r"[a-z0-9][a-z0-9.-]*", text)}


# ---------------------------------------------------------------------------------------------- change classes
_READS = re.compile(r"\b(show|health|tcpdump|tar|prechecks|preupgrade|check|test|status|verify|simulate|describe|logs|dcdiag)\b")
# First match wins; standard classes (restart, capacity, rollback) are pre-approved and only logged.
_CLASSES = [(kind, re.compile(rx)) for kind, rx in (
    ("rollback", r"rollback|revert\b"), ("restart", r"\brestart\b"), ("capacity", r"\b(scale|expand|resize|extend)\b|--growfs"),
    ("reboot", r"reboot|\bdrain\b|maintenance|\bpower\b"), ("patch", r"upgrade|patch|firmware|remediate|set-release"),
    ("firewall", r"firewall|security-group|\bacls?\b"), ("access", r"\biam\b|\brole\b|permission|\buser\b|\baccess\b|secretkey|\bauth\b|identity"),
    ("storage", r"failover|takeover|giveback|switchover|switchback|snapmirror|trespass"),
    ("network", r"network|vlan|subnet|route\b|\bdns\b|vpn|vswitch|recordset|nmstate|ip route"),
)]


def change_class(verb: tuple) -> str | None:
    """The change-control class of one declared subcommand, or None when it only reads."""
    op, command = verb[0], verb[1].lower()
    if op in ("list", "show", "run"):
        return None
    if op == "del":
        return "delete"
    if op == "do" and _READS.search(command):
        return None
    return next((kind for kind, rx in _CLASSES if rx.search(command)), "config")

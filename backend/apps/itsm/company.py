"""The FixItLab company: one static inventory, with the user's running labs laid over it.

Read-only towards every lab engine. It only loads sessions that already exist and never creates or saves one,
and it never adds company hosts to a lab's server registry (that would change what `ssh` and `ping` find in a
graded lab). Names and addresses follow the ones the simulators already use.
"""

from __future__ import annotations

import time
import zlib

from apps.labs.models import LabSession

from . import constants as C
from .models import ItsmTicket

COMPANY = {
    "name": "FixItLab",
    "domain": "fixitlab.local",
    "sites": [{"id": "dc1", "name": "DC1 primary datacenter"}, {"id": "dr", "name": "DR site"}],
}


def _ci(ci_id, name, kind, owner, *, ip="", depends_on=(), site="dc1", note=""):
    return {
        "id": ci_id, "name": name, "kind": kind, "owner": owner, "ip": ip,
        "depends_on": list(depends_on), "site": site, "note": note,
    }


CATALOGUE = [
    _ci("netapp-01", "netapp-01", "storage", "Storage", note="NetApp array: NFS and SAN volumes for VMware"),
    _ci("ds-01", "datastore-ssd-01", "datastore", "Virtualization", depends_on=["netapp-01"]),
    _ci("ds-02", "datastore-nfs-01", "datastore", "Virtualization", depends_on=["netapp-01"]),
    _ci("esxi-01", "esxi-01.fixitlab.local", "hypervisor", "Virtualization", ip="192.168.10.11",
        depends_on=["ds-01", "ds-02"]),
    _ci("esxi-02", "esxi-02.fixitlab.local", "hypervisor", "Virtualization", ip="192.168.10.12",
        depends_on=["ds-01", "ds-02"]),
    _ci("web-prod-01", "web-prod-01", "vm", "Linux", ip="10.20.30.41", depends_on=["esxi-01", "ds-01"]),
    _ci("api-prod-01", "api-prod-01", "vm", "Linux", ip="10.20.30.42", depends_on=["esxi-01", "ds-01"]),
    _ci("db-prod-01", "db-prod-01", "vm", "Database", ip="10.20.30.43", depends_on=["esxi-02", "ds-02"]),
    _ci("monitor-prod-01", "monitor-prod-01", "vm", "Monitoring", ip="10.20.30.44", depends_on=["esxi-02", "ds-02"]),
    _ci("fixitlab-prod", "fixitlab-prod", "k8s_cluster", "Platform", note="API https://k8s.fixitlab.local:6443"),
    _ci("node1", "node1", "k8s_node", "Platform", depends_on=["fixitlab-prod"], note="control plane"),
    _ci("node2", "node2", "k8s_node", "Platform", depends_on=["fixitlab-prod"], note="worker"),
    _ci("node3", "node3", "k8s_node", "Platform", depends_on=["fixitlab-prod"], note="worker"),
    _ci("backup-01", "commvault", "backup", "Backup", depends_on=["esxi-01", "esxi-02"],
        note="Protects the production VMs"),
    _ci("svc-web", "Customer web shop", "service", "Application", depends_on=["web-prod-01", "svc-api"]),
    _ci("svc-api", "Orders API", "service", "Application", depends_on=["api-prod-01", "svc-db", "fixitlab-prod"]),
    _ci("svc-db", "Orders database", "service", "Database", depends_on=["db-prod-01"]),
    _ci("svc-mon", "Monitoring", "service", "Monitoring", depends_on=["monitor-prod-01"]),
]

SERVER_KINDS = ("hypervisor", "vm", "k8s_node")


def _vmware_status(session_id: str) -> dict:
    from apps.vmware_sim.engine import _load_session

    state = (_load_session(session_id) or {}).get("state") or {}
    return {
        vm.get("name"): ("up" if vm.get("power") == "poweredOn" else "down")
        for vm in state.get("vms", []) if vm.get("name")
    }


def _k8s_status(session_id: str) -> dict:
    from apps.vmware_sim.k8s_engine import _load_session

    state = (_load_session(session_id) or {}).get("state") or {}
    return {
        node.get("name"): ("up" if node.get("status") == "Ready" else "down")
        for node in state.get("nodes", []) if node.get("name")
    }


def _lab_overlay(user) -> tuple[list, dict]:
    """The user's running labs, and {ci name: (status, lab title)} for every company CI one of them holds."""
    from apps.labs.provisioner.simulation.server_identity import list_servers

    labs, seen = [], {}
    sessions = (
        LabSession.objects.filter(user=user, status__in=["PROVISIONING", "RUNNING"])
        .select_related("scenario").order_by("-started_at")[:5]
    )
    for session in sessions:
        sid = str(session.id)
        title = session.scenario.title
        # Newest first, so the first lab that reports a CI wins.
        for name, status in {**_vmware_status(sid), **_k8s_status(sid)}.items():
            seen.setdefault(name, (status, title))
        labs.append({
            "session_id": sid,
            "title": title,
            "slug": session.scenario.slug,
            "servers": [
                {"name": s.get("hostname") or "", "ip": s.get("primary_ip") or ""}
                for s in list_servers(sid)
            ],
        })
    return labs, seen


def _series(name: str, metric: str, points: int = 24) -> list[int]:
    """Sample utilisation for a simulated host: stable within a five-minute bucket, different per host."""
    now = int(time.time() // 300)
    base = 18 + zlib.crc32(f"{name}:{metric}".encode()) % 45
    return [base + zlib.crc32(f"{name}:{metric}:{t}".encode()) % 14 - 7 for t in range(now - points + 1, now + 1)]


def _open_tickets(user) -> list[dict]:
    tickets = (
        ItsmTicket.objects.filter(user=user, state__in=list(C.ACTIVE_STATES))
        .select_related("scenario").order_by("-updated_at")[:30]
    )
    return [
        {
            "number": t.number,
            "type": t.ticket_type,
            "state": t.state,
            "priority": t.priority,
            "summary": t.short_description,
            "scenario_slug": t.scenario.slug if t.scenario else "",
        }
        for t in tickets
    ]


def snapshot(user) -> dict:
    labs, seen = _lab_overlay(user)
    items = []
    for ci in CATALOGUE:
        live = seen.get(ci["name"])
        item = {**ci, "status": live[0] if live else "up", "lab": live[1] if live else ""}
        if ci["kind"] in SERVER_KINDS:
            up = item["status"] == "up"
            item["cpu"] = _series(ci["name"], "cpu") if up else []
            item["memory"] = _series(ci["name"], "memory") if up else []
        items.append(item)
    return {"company": COMPANY, "items": items, "labs": labs, "tickets": _open_tickets(user)}

"""The FixItLab company: its inventory (``inventory``), with the user's running labs laid over it.

``CATALOGUE`` is the core of that inventory: the services and the machines terminals know.

Read-only towards every lab engine. It only loads sessions that already exist and never creates or saves one,
and it never adds company hosts to a lab's server registry (that would change what `ssh` and `ping` find in a
graded lab). Names and addresses follow the ones the simulators already use.
"""

from __future__ import annotations

from django.core.cache import cache

from apps.labs.models import LabSession

from . import constants as C
from . import estate, inventory
from .models import ItsmTicket

COMPANY = {
    "name": "FixItLab",
    "domain": "fixitlab.local",
    "sites": estate.SITES,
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
    # A cluster depends on its members: it degrades when one is lost and is down when all are.
    _ci("fixitlab-prod", "fixitlab-prod", "k8s_cluster", "Platform", depends_on=["node1", "node2", "node3"],
        note="API https://k8s.fixitlab.local:6443"),
    _ci("node1", "node1", "k8s_node", "Platform", note="control plane"),
    _ci("node2", "node2", "k8s_node", "Platform", note="worker"),
    _ci("node3", "node3", "k8s_node", "Platform", note="worker"),
    _ci("backup-01", "commvault", "backup", "Backup", depends_on=["esxi-01", "esxi-02"],
        note="Protects the production VMs"),
    _ci("svc-web", "Customer web shop", "service", "Application", depends_on=["web-prod-01", "svc-api"]),
    _ci("svc-api", "Orders API", "service", "Application", depends_on=["api-prod-01", "svc-db", "fixitlab-prod"]),
    _ci("svc-db", "Orders database", "service", "Database", depends_on=["db-prod-01"]),
    _ci("svc-mon", "Monitoring", "service", "Monitoring", depends_on=["monitor-prod-01"]),
    _ci("svc-cicd", "CI/CD pipelines", "service", "Application", depends_on=["app-prod-01"]),
    _ci("svc-psft", "PeopleSoft HR and finance", "service", "Application", depends_on=["db-prod-01"]),
    _ci("svc-mesh", "Service mesh", "service", "Platform", depends_on=["app-prod-01"]),
    _ci("svc-ml", "ML and data platform", "service", "Application", depends_on=["app-prod-01"]),
    _ci("svc-netauto", "Network automation", "service", "Network", depends_on=["monitor-prod-01"]),
]

SERVER_KINDS = ("hypervisor", "vm", "k8s_node")

# A service stopping on a company machine is that business service going down; any other unit degrades the machine.
SERVICE_UNITS = {
    **{("db-prod-01", unit): "svc-db" for unit in ("postgresql", "mysqld", "mariadb")},
    **{("web-prod-01", unit): "svc-web" for unit in ("nginx", "httpd", "apache2")},
    **{("api-prod-01", unit): "svc-api" for unit in ("nginx", "app", "docker")},
    **{("monitor-prod-01", unit): "svc-mon" for unit in ("prometheus", "grafana-server")},
}


# Resource kinds that can be a company CI, matched by name.
OVERLAY_KINDS = ("hypervisor", "datastore", "vm", "k8s_node", "server")
METRICS_TTL = 6 * 3600
MAX_SAMPLES = 24
MAX_ACTIVITY = 12


def _live(rows: list[dict]) -> dict:
    """{short name: {status, ip, serial, usage, patches, backup...}} from a lab's resource index.

    One machine is one entry however an engine spells it ("esxi-01" and "esxi-01.fixitlab.local")."""
    from apps.labs.provisioner.simulation import company_machines, sim_graph

    out: dict[str, dict] = {}
    for row in rows:
        if row["kind"] not in OVERLAY_KINDS and row["kind"] != "backup_client":
            continue
        attrs = row["attrs"]
        item = out.setdefault(company_machines.canonical(row["name"]), {"status": "up", "engines": []})
        if row["engine"] not in item["engines"]:
            item["engines"].append(row["engine"])
        if row["kind"] == "backup_client":
            # A missed backup is a protection problem, not a fault of the machine: it is shown beside the status.
            item["backup"] = attrs.get("backup_health") or ""
            continue
        status = row["status"] if row["status"] in ("up", "degraded") else "down"
        item["status"] = sim_graph.worst([item["status"], status])
        if attrs.get("pending_patches") is not None:
            item.setdefault("pending_patches", attrs["pending_patches"])
        for key in ("ip", "serial", "cpu_samples", "memory_samples", "usage_source"):
            if attrs.get(key):
                item.setdefault(key, attrs[key])
    return out


def _findings(rows: list[dict], session_id: str, lab: str) -> list[dict]:
    """Open security findings of a lab, each tied to the host it is on."""
    return [
        {"id": f"{session_id}:{r['id']}", "host": r["attrs"].get("host", ""), "title": r["attrs"].get("title", r["name"]),
         "severity": r["attrs"].get("severity", ""), "lab": lab}
        for r in rows if r["kind"] == "finding"
    ]


def _protection(rows: list[dict], session_id: str, lab: str) -> list[dict]:
    """Cloud disks, buckets and databases of a lab, each protected or not: by the cloud's own means or by a
    Commvault recovery point."""
    copies = {r["name"] for r in rows if r["kind"] == "recovery_copy"}
    out = []
    for r in rows:
        if r["kind"] == "protection":
            data = r["attrs"].get("data", "")
            held = f"{r['engine']}:{data}:{r['name']}" in copies
            out.append({"id": f"{session_id}:{r['id']}", "name": r["name"], "kind": data, "engine": r["engine"],
                        "how": "Commvault" if held else r["attrs"].get("how", ""),
                        "protected": held or r["status"] == "up", "lab": lab})
    return out


def _activity(session_id: str, lab: str) -> list[dict]:
    """The latest things that changed in a lab, newest first, as its consoles recorded them."""
    from apps.labs.provisioner.simulation.server_identity import consume_events

    out = []
    for event in consume_events(session_id):
        if not event.get("type", "").startswith("resource."):
            continue
        data = event.get("payload") or {}
        out.append({
            "id": event["id"], "at": event.get("ts", ""), "change": event["type"].split(".", 1)[1],
            "engine": data.get("engine", ""), "kind": data.get("kind", ""), "name": data.get("name", ""),
            "status": data.get("status", ""), "previous": data.get("previous", ""), "lab": lab,
        })
        if len(out) >= MAX_ACTIVITY:
            break
    return out


DRILL = "Failure drill"


def _sessions(user):
    return (
        LabSession.objects.filter(user=user, status__in=["PROVISIONING", "RUNNING"])
        .select_related("scenario").order_by("-started_at")[:5]
    )


def faults(user) -> list[dict]:
    """Everything that went wrong and has not recovered: in the running labs and in the user's failure drills."""
    from apps.labs.provisioner.simulation import event_bus

    envs = [(str(s.id), s.scenario.title) for s in _sessions(user)]
    envs.append((event_bus.company_env_id(user), DRILL))
    return [{**fault, "lab": title, "session_id": env} for env, title in envs for fault in event_bus.active(env)]


def _lab_overlay(user) -> tuple[list, dict]:
    """The user's running labs, and {short ci name: live facts + lab title} for every company CI one of them holds."""
    from apps.labs.provisioner.simulation import company_machines, sim_store
    from apps.labs.provisioner.simulation.server_identity import list_servers

    labs, seen, machines = [], {}, {}
    for session in _sessions(user):
        sid = str(session.id)
        title = session.scenario.title
        rows = sim_store.resources(sid)
        # Newest first, so the first lab that reports a CI wins.
        for name, facts in _live(rows).items():
            seen.setdefault(name, {**facts, "lab": title})
        for machine in company_machines.machines(sid).values():
            if machine["platforms"]:
                known = machines.setdefault(machine["name"], {
                    "name": machine["name"], "ip": machine["ip"], "status": machine["status"],
                    "platforms": machine["platforms"], "lab": title,
                    "aliases": sorted(n for n in machine["names"] if n.split(".")[0] != machine["name"])})
        labs.append({
            "findings": _findings(rows, sid, title),
            "protection": _protection(rows, sid, title),
            "activity": _activity(sid, title),
            "session_id": sid,
            "title": title,
            "slug": session.scenario.slug,
            "servers": [
                {"name": s.get("hostname") or "", "ip": s.get("primary_ip") or ""}
                for s in list_servers(sid)
            ],
        })
    return labs, seen, machines


def _series(user, name: str, metric: str, samples: list) -> list:
    """Figures read from the simulator. An engine with its own history is shown as it is; one that only has a
    current value builds up a history of the values seen on each load. Nothing is invented."""
    if len(samples) != 1:
        return list(samples)
    key = f"company_metrics:{user.pk}:{name}:{metric}"
    history = (cache.get(key) or [])[-(MAX_SAMPLES - 1):] + [samples[0]]
    cache.set(key, history, METRICS_TTL)
    return history


def owner_of(hostname: str) -> str:
    """The company team that owns this machine, or "" when it is not one of the company's."""
    short = str(hostname or "").lower().split(".")[0]
    return next((ci["owner"] for ci in CATALOGUE if ci["name"].lower().split(".")[0] == short), "")


def _open_tickets(user) -> list[dict]:
    tickets = (
        ItsmTicket.objects.filter(user=user, state__in=list(C.ACTIVE_STATES))
        .select_related("scenario").order_by("-updated_at")[:30]
    )
    return [
        {
            "id": str(t.pk),
            "ci": (t.action_params or {}).get("ci", ""),
            "affected": [] if t.scenario else (t.action_params or {}).get("affected", []),
            "number": t.number,
            "type": t.ticket_type,
            "state": t.state,
            "priority": t.priority,
            "summary": t.short_description,
            "scenario_slug": t.scenario.slug if t.scenario else "",
        }
        for t in tickets
    ]


# Engines whose rows are views of hosts other consoles hold, not machines of their own.
_HOST_VIEWS = ("soc", "monitoring")


def _discovered(items: list[dict], seen: dict) -> list[dict]:
    """Machines a running lab holds that no console seeds (created in the lab, or set up by its scenario)."""
    known = {name for item in items for name in inventory.names_of(item)}
    out = []
    for name, facts in sorted(seen.items()):
        if name in known or set(facts["engines"]) <= set(_HOST_VIEWS):
            continue
        out.append({
            "id": f"found-{name}", "name": name, "kind": "server", "owner": "Platform", "ip": "", "mgmt_ip": "",
            "depends_on": [], "site": "lab", "note": "Made in a running lab.", "environment": "lab",
            "role": "lab machine", "lifecycle": "in service", "location": None, "physical": False,
            "network": "lab", "aliases": [], "interfaces": [], "services": [], "powered_by": [], "hosted_on": "",
            "sources": [e for e in facts["engines"] if e not in _HOST_VIEWS], "consoles": [],
        })
    return out


def _fault_target(fault: dict, by_id: dict, by_name: dict) -> str:
    """The configuration item a fault is on, or "" when it is on nothing the company records."""
    if fault.get("ci"):
        return fault["ci"] if fault["ci"] in by_id else ""
    if fault.get("unit"):
        service = SERVICE_UNITS.get((fault["name"], fault["unit"]))
        if service:
            return service
    return by_name.get(fault["name"], "")


def _apply_faults(items: list[dict], by_name: dict, active: list[dict]) -> None:
    from apps.labs.provisioner.simulation import sim_graph

    by_id = {i["id"]: i for i in items}
    for item in items:
        item["faults"] = []
    for fault in active:
        item = by_id.get(_fault_target(fault, by_id, by_name))
        if item is None:
            continue
        status = fault["status"]
        if fault.get("unit") and item["kind"] != "service":
            status = "degraded"  # one stopped unit does not take the whole machine down
        item["faults"].append({"status": status, "reason": fault["reason"], "source": fault["source"],
                               "lab": fault["lab"], "since": fault["at"]})
        item["status"] = sim_graph.worst([item["status"], status])
        item["lab"] = item["lab"] or fault["lab"]


def snapshot(user, *, series: bool = True) -> dict:
    """The company as it is now. ``series=False`` leaves the usage history alone (used when only health is needed)."""
    from apps.labs.provisioner.simulation import company_machines, sim_graph

    from . import assets, operations

    labs, seen, machines = _lab_overlay(user)
    records = inventory.records()
    records += _discovered(records, seen)
    # A running lab's facts go to one record per machine name: the first that carries it.
    facts_for: dict[str, dict] = {}
    by_name: dict[str, str] = {}
    for record in records:
        name = company_machines.canonical(record["name"])
        if name not in by_name:
            by_name[name] = record["id"]
            if name in seen:
                facts_for[record["id"]] = seen[name]
    items = []
    for record in records:
        live = facts_for.get(record["id"]) or {}
        item = {**record, "status": live.get("status", "up"), "lab": live.get("lab", ""),
                "seen_in": live.get("engines", []), "pending_patches": live.get("pending_patches"),
                "backup": live.get("backup", "")}
        item["serial"] = live.get("serial") or record.get("serial", "")
        item["ip"] = live.get("ip") or record["ip"]
        items.append(item)
    _apply_faults(items, by_name, faults(user))
    assets.apply(user, items)

    effective = sim_graph.propagate(items)
    by_id = {i["id"]: i for i in items}
    for item in items:
        members = [by_id[d] for d in item["depends_on"] if d in by_id] if item["kind"] == "k8s_cluster" else []
        if members and all(effective[m["id"]]["status"] == "down" or m["status"] == "down" for m in members):
            effective[item["id"]]["status"] = "down"
    for item in items:
        item.update(effective[item["id"]])
        if item["kind"] in SERVER_KINDS and series:
            live = facts_for.get(item["id"]) or {}
            running = item["status"] != "down"
            item["cpu"] = _series(user, item["name"], "cpu", live.get("cpu_samples") or []) if running else []
            item["memory"] = _series(user, item["name"], "memory", live.get("memory_samples") or []) if running else []
            item["usage_source"] = live.get("usage_source", "") if running else ""
    findings = [f for lab in labs for f in lab.pop("findings")]
    protection = [p for lab in labs for p in lab.pop("protection")]
    activity = sorted((e for lab in labs for e in lab.pop("activity")), key=lambda e: e["at"], reverse=True)
    tickets = _open_tickets(user)
    return {"company": COMPANY, "items": items, "labs": labs, "findings": findings, "protection": protection,
            "tickets": tickets,
            "alerts": operations.alerts(items, tickets),
            "activity": activity[:MAX_ACTIVITY],
            "machines": sorted(machines.values(), key=lambda m: m["name"]),
            "simulated": True}

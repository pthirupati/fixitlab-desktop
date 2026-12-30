"""What the Network team changes when a ticket asks for a port: the rules in front of the lab's server.

Only practice consoles that already exist in the environment are changed. A graded console's rules are part of its
exercise and stay as they are.
"""

from __future__ import annotations

import logging

from apps.labs.provisioner.simulation import company_env, sim_store

logger = logging.getLogger(__name__)

# port -> the name the distributed firewall knows the service by.
_NSX_SERVICES = {22: "SSH", 80: "HTTP", 443: "HTTPS", 3306: "MySQL"}


def open_port(session_id: str, port: int, proto: str = "tcp") -> list[str]:
    """Allow ``port`` to the lab's server. Returns the names of the firewalls that got a rule."""
    from apps.labs.provisioner.simulation.server_identity import get_primary

    primary = get_primary(str(session_id)) or {}
    ip = str(primary.get("primary_ip") or "")
    host = str(primary.get("hostname") or "")
    opened = []
    for engine, name, add in (("aws", "AWS security group", _aws), ("azure", "Azure network security group", _azure),
                              ("gcp", "Google Cloud firewall", _gcp), ("openstack", "OpenStack security group", _openstack),
                              ("vmware", "distributed firewall", _nsx)):
        try:
            sim_store._load_engines()  # noqa: SLF001
            with sim_store.lock(session_id):
                entry = sim_store.load(str(session_id), engine)
                state = (entry or {}).get("state")
                if state and not state.get("graded") and add(state, ip, host, port, proto):
                    sim_store.save(str(session_id), engine, entry)
                    opened.append(name)
        except Exception:  # one console that cannot be changed must not fail the ticket
            logger.warning("ITSM: could not open %s/%s in %s for %s", proto, port, engine, session_id, exc_info=True)
    return opened


def _aws(state: dict, ip: str, host: str, port: int, proto: str) -> bool:
    instance = next((i for i in state.get("instances") or [] if ip and i.get("privateIp") == ip), None)
    ids = (instance or {}).get("securityGroups") or []
    group = next((g for g in state.get("securityGroups") or [] if g.get("id") in ids), None)
    if group is None:
        return False
    group.setdefault("inbound", []).append({"protocol": proto.upper(), "from": port, "to": port, "source": "10.0.0.0/8"})
    return True


def _azure(state: dict, ip: str, host: str, port: int, proto: str) -> bool:
    vm = next((v for v in state.get("vms") or [] if ip and v.get("private_ip") == ip), None)
    nsg = next((n for n in state.get("nsgs") or [] if vm and n.get("name") == vm.get("nsg")), None)
    if nsg is None:
        return False
    rules = nsg.setdefault("rules", [])
    priority = max(100, min((int(r.get("priority") or 4096) for r in rules), default=200) - 1)
    rules.append({"name": f"itsm-allow-{proto}-{port}", "priority": priority, "direction": "Inbound", "access": "Allow",
                  "protocol": proto.capitalize(), "destination_port": str(port), "source": "10.0.0.0/8"})
    return True


def _gcp(state: dict, ip: str, host: str, port: int, proto: str) -> bool:
    vm = next((i for i in state.get("instances") or [] if ip and i.get("internal_ip") == ip), None)
    if vm is None:
        return False
    state.setdefault("firewall_rules", []).append({
        "name": f"itsm-allow-{proto}-{port}", "network": vm.get("network"), "direction": "INGRESS", "action": "ALLOW",
        "priority": 100, "protocols": f"{proto}:{port}", "source_ranges": ["10.0.0.0/8"], "target_tags": []})
    return True


def _openstack(state: dict, ip: str, host: str, port: int, proto: str) -> bool:
    vm = next((i for i in state.get("instances") or [] if ip and i.get("private_ip") == ip), None)
    names = (vm or {}).get("security_groups") or []
    group = next((g for g in state.get("security_groups") or [] if g.get("name") in names or g.get("id") in names), None)
    if group is None:
        return False
    group.setdefault("rules", []).append({"direction": "ingress", "protocol": proto, "port_min": port, "port_max": port,
                                          "remote_ip_prefix": "10.0.0.0/8"})
    return True


def _nsx(state: dict, ip: str, host: str, port: int, proto: str) -> bool:
    """Add an allow rule above the deny rules, where one of them stops this service to the server."""
    from apps.vmware_sim.company_net import blocking_rule
    from apps.labs.provisioner.simulation.company_machines import canonical

    service = _NSX_SERVICES.get(port)
    nsx = state.get("nsx") or {}
    name = canonical(host)
    if not service or not name or not blocking_rule(state, name, service):
        return False
    nsx.setdefault("firewall_rules", []).insert(0, {
        "id": f"itsm-allow-{port}", "name": f"itsm-allow-{service.lower()}", "enabled": True, "action": "ALLOW",
        "sources": ["any"], "destinations": [name], "services": [service]})
    return True

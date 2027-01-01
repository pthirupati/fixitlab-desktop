"""How the company's internal applications are reached: the machine each runs on, its name in DNS and the distributed
firewall in front of it. An application that cannot be reached refuses its actions and its probe fails in monitoring.

Only what was done in the environment counts: a machine that went down or off the network, a DNS record that points
somewhere else, a firewall rule that drops the traffic. The firewall's default rule is left out, as it belongs to the
exercise that set it.
"""
from __future__ import annotations

from apps.labs.provisioner.simulation import company_env, company_machines, sim_store

# application -> (machine it runs on, its own name, the service its users connect to)
APPS = {
    "peoplesoft": ("db-prod-01", "psft", "HTTPS"),
    "cicd": ("app-prod-01", "cicd", "HTTPS"),
    "secops": ("app-prod-01", "secops", "HTTPS"),
    "mesh": ("app-prod-01", "mesh", "HTTP"),
    "otel": ("monitor-prod-01", "otel", "HTTP"),
    "nmap": ("monitor-prod-01", "nmap", "SSH"),
    "wireshark": ("monitor-prod-01", "wireshark", "SSH"),
    "prompt": ("app-prod-01", "models", "HTTPS"),  # the model gateway the prompt exercises send to
    "aiml": ("app-prod-01", "ml", "HTTPS"),
    "datascience": ("app-prod-01", "notebooks", "HTTPS"),
    "netlab": ("monitor-prod-01", "netlab", "HTTPS"),  # the network automation server
    "vyos": ("monitor-prod-01", "vyos", "SSH"),  # the bastion the router is managed from
    "gpu": ("gpu-node-07", "gpu", "SSH"),  # the GPU console is that server's own
}
USED = "apps_used"
_DENY = ("DROP", "REJECT", "DENY")

sim_store.register(USED, prefix=USED, ttl=4 * 3600)


def firewall_block(env_id, host: str, service: str) -> str:
    """The distributed firewall rule that stops ``service`` to ``host``, or ""."""
    return blocking_rule(company_env._state(env_id, "vmware"), host, service)  # noqa: SLF001


def blocking_rule(state: dict, host: str, service: str) -> str:
    """``firewall_block`` for a vCenter state already in hand."""
    from .vmware_nsx_srm import _service_matches, _vm_matches

    nsx = state.get("nsx") or {}
    if not nsx.get("dfw_enabled", True):
        return ""
    for rule in nsx.get("firewall_rules") or []:
        if not rule.get("enabled", True) or rule.get("default"):
            continue
        sources = rule.get("sources") or [rule.get("source") or "any"]
        targets = rule.get("destinations") or [rule.get("dest") or "any"]
        services = rule.get("services") or [rule.get("service") or "ANY"]
        if not (any(str(s).lower() == "any" for s in sources)  # the users are outside the server segments
                and any(_vm_matches(nsx, state, host, str(t)) for t in targets)
                and _service_matches([str(s).upper() if str(s).upper() != "MYSQL" else "MySQL" for s in services],
                                     service)):
            continue
        if str(rule.get("action", "")).upper() in _DENY:
            return f"distributed firewall rule {rule.get('name')} drops {service} to {host}"
        return ""
    return ""


def reach(env_id, app: str) -> str:
    """Why ``app`` cannot be used here, or ""."""
    if app not in APPS or not env_id:
        return ""
    host, alias, service = APPS[app]
    down = company_env.outage(env_id, host)
    if down:
        return down["reason"]
    machine = company_machines.find(env_id, host) or {}
    for name in (host, alias):
        answer = company_env.dns_lookup(env_id, name)
        if answer and machine.get("ip") and answer != machine["ip"]:
            return f"DNS answers {answer} for {name}, but {host} is at {machine['ip']}"
    return firewall_block(env_id, host, service)


def note_use(env_id, app: str) -> None:
    used = sim_store.load(str(env_id), USED) or {}
    if app not in used:
        sim_store.save(str(env_id), USED, {**used, app: True})


def probes(env_id) -> list[dict]:
    """One probe per application this environment uses, as the monitoring server scrapes it."""
    sim_store._load_engines()  # noqa: SLF001
    used = sim_store.load(str(env_id), USED) or {}
    out = []
    for app, (host, alias, service) in APPS.items():
        if app not in used and (app == "prompt" or sim_store.load(str(env_id), app) is None):
            continue
        why = reach(env_id, app)
        instance = f"{alias}.fixitlab.local"
        out.append({"job": "blackbox", "instance": instance, "health": "down" if why else "up",
                    "labels": {"job": "blackbox", "instance": instance, "app": app, "server": host,
                               "module": service.lower()},
                    "lastError": why, "last_error": why, "discovered": "probe"})
    return out


def merge_probes(state: dict, env_id: str) -> None:
    targets = state.setdefault("prometheus", {}).setdefault("targets", [])
    targets[:] = [t for t in targets if t.get("discovered") != "probe"] + probes(env_id)

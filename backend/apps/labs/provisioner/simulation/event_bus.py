"""The one path a state change takes out of the place where it happened.

Three kinds of source feed it: a console (``sim_store`` reports the resources that changed on every save), the
terminal (power, and services of company machines, ``observe_terminal``) and an injected fault (``emit``). Each
environment keeps a ledger of what *went* wrong in it and has not recovered. A fault a lab was seeded with is never in
it, so one lab's starting state cannot raise alerts or block another. Subscribers (the ITSM correlator) are told
after every change.

Everything here is simulation: nothing reads or touches a real system.
"""
from __future__ import annotations

import logging
import time
import uuid
from contextvars import ContextVar

from . import sim_store

logger = logging.getLogger(__name__)

FAULTS = "bus_faults"
# Resource kinds that can stand for a company configuration item.
KINDS = ("server", "vm", "hypervisor", "k8s_node", "gpu_server", "datastore", "storage", "cluster", "database",
         "switch", "router", "firewall", "load_balancer", "service")
# Not recorded from their rows: views of other consoles' machines, and the hardware ledger, which reports itself.
_VIEWS = ("monitoring", "soc", "hwfault")
_BAD = ("down", "degraded")
# Sources whose "down" machine no platform engine records, so ``company_env.outages`` takes it from here.
_OWN_SOURCES = ("terminal", "injected")
# Services of company machines the terminal reports when they stop, by systemd unit.
WATCHED_UNITS = ("nginx", "httpd", "apache2", "postgresql", "mysqld", "mariadb", "docker", "containerd", "kubelet",
                 "prometheus", "grafana-server", "sshd", "app")

_subscribers: list = []
_dispatching: ContextVar[bool] = ContextVar("bus_dispatching", default=False)


def company_env_id(user) -> str:
    """The environment that holds what is done to the company itself (failure drills, asset records): one per user,
    apart from every lab, so nothing done there can change what a lab grades."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"fixitlab-company:{user.pk}"))


def subscribe(handler) -> None:
    if handler not in _subscribers:
        _subscribers.append(handler)


def dispatch(env_id) -> None:
    """Tell subscribers that something changed in ``env_id``. Never breaks the action that caused it."""
    if _dispatching.get():
        return
    token = _dispatching.set(True)
    try:
        for handler in list(_subscribers):
            try:
                handler(str(env_id))
            except Exception:  # noqa: BLE001 - a console action must not fail because of a subscriber
                logger.warning("event bus subscriber failed for %s", env_id, exc_info=True)
    finally:
        _dispatching.reset(token)


def _ledger(env_id) -> dict:
    sim_store._load_engines()
    return dict(sim_store.load_or_remember(str(env_id), FAULTS, {}))


def _key(name: str, unit: str, source: str) -> str:
    return f"{name}|{unit}|{source}"


def _canonical(name: str) -> str:
    from .company_machines import canonical

    return canonical(name)


def faults(env_id) -> list[dict]:
    return list(_ledger(env_id).values()) if env_id else []


def power_outages(env_id) -> list[dict]:
    """Machines the terminal or an injected fault took down, in the shape of ``company_env.outages``."""
    return [{"engine": f["source"], "name": f["name"], "ip": "", "removed": False, "at": f["at"]}
            for f in faults(env_id) if f["kind"] == "power" and f["status"] == "down" and f["source"] in _OWN_SOURCES]


def active(env_id) -> list[dict]:
    """Everything that went wrong in ``env_id`` and has not recovered: the bus's own ledger and the platform outages."""
    from . import company_env

    if not env_id:
        return []
    out = faults(env_id)
    listed = {(f["name"], f["source"]) for f in out}
    for entry in company_env.outages(env_id):
        name = _canonical(entry.get("name"))
        if (name, entry["engine"]) not in listed:
            what = "removed" if entry.get("removed") else "off the network" if entry.get("link") else "down"
            out.append({"name": name, "status": "down", "kind": "power", "unit": "", "source": entry["engine"],
                        "reason": f"{entry['engine']} reports {entry['name']} {what}", "at": entry.get("at") or 0,
                        "ci": ""})
    return out


def emit(env_id, name: str, status: str, *, source: str, reason: str = "", kind: str = "state", unit: str = "",
         ci: str = "", user=None) -> bool:
    """Report that ``name`` is now ``up``, ``degraded`` or ``down``. This is the call for a fault that changes no
    console resource (a hardware fault, a stopped service, a drill). Returns True when the ledger changed.

    ``kind="power"`` with ``down`` means the machine itself is gone: ssh, probes and scrape targets follow it."""
    if status not in (*_BAD, "up"):
        raise ValueError("A status is up, degraded or down.")
    name = _canonical(name)
    if not env_id or not name:
        return False
    with sim_store.lock(env_id):
        ledger = _ledger(env_id)
        key = _key(name, unit, source)
        if status == "up":
            if ledger.pop(key, None) is None:
                return False
        else:
            old = ledger.get(key)
            if old and old["status"] == status:
                return False
            ledger[key] = {"name": name, "status": status, "kind": kind, "unit": unit, "source": source, "ci": ci,
                           "reason": reason or f"{source} reports {name}{' ' + unit if unit else ''} {status}",
                           "at": old["at"] if old else time.time()}
        sim_store.save(str(env_id), FAULTS, ledger, user=user)
    from .server_identity import publish_event

    publish_event(str(env_id), "resource.status", {
        "engine": source, "kind": "service" if unit else "server", "name": f"{name} {unit}".strip(), "status": status,
        "previous": "" if status != "up" else "down"})
    dispatch(env_id)
    return True


def forget_source(env_id, source: str) -> None:
    ledger = _ledger(env_id)
    kept = {k: v for k, v in ledger.items() if v["source"] != source}
    if kept != ledger:
        sim_store.save(str(env_id), FAULTS, kept)


def note_changes(env_id: str, engine: str, old: dict[str, dict], new: dict[str, dict]) -> bool:
    """Called by ``sim_store`` on a save: record what went from healthy to unhealthy, drop what recovered."""
    from .company_env import POWER_ENGINES

    if engine in _VIEWS:
        return False
    ledger = _ledger(env_id)
    before = dict(ledger)
    for ident in set(old) | set(new):
        was, now = old.get(ident), new.get(ident)
        row = now or was
        if row["kind"] not in KINDS:
            continue
        name = _canonical(row["name"])
        key = _key(name, "", engine)
        was_status = was["status"] if was else ""
        now_status = now["status"] if now else "removed"
        booted = bool(was and now and engine in POWER_ENGINES and now_status != "down"
                      and (was_status == "down"
                           or (now["attrs"].get("boots") or 0) > (was["attrs"].get("boots") or 0)))
        if booted:  # a platform started it: whatever the guest said about its own power is over
            for other in [k for k, v in ledger.items() if v["name"] == name and v["kind"] == "power"]:
                ledger.pop(other)
        if now_status == "up":
            ledger.pop(key, None)
        elif was and (now_status in _BAD or now is None) and was_status != now_status and was_status != "down":
            status = "down" if now is None else now_status
            ledger[key] = {"name": name, "status": status, "kind": "state", "unit": "", "source": engine, "ci": "",
                           "reason": f"{engine} reports {row['name']} {'removed' if now is None else status}",
                           "at": ledger.get(key, {}).get("at") or time.time()}
    if ledger != before:
        sim_store.save(env_id, FAULTS, ledger)
        return True
    return False


# ── the terminal ─────────────────────────────────────────────────────────

def _company_host(hostname: str) -> str:
    """The company machine this terminal is on, or "" (a lab's scratch server reports nothing)."""
    from apps.itsm.company import CATALOGUE

    from .company_machines import EXTRA_ADDRESSES

    name = _canonical(hostname)
    known = {_canonical(ci["name"]) for ci in CATALOGUE if ci["kind"] in ("vm", "hypervisor", "k8s_node")}
    return name if name in known | set(EXTRA_ADDRESSES) else ""


def terminal_services(state) -> dict[str, bool]:
    """{unit: running} of the watched units this server has."""
    services = getattr(state, "services", None) or {}
    return {u: services[u].active == "active" for u in WATCHED_UNITS if u in services}


def observe_services(state, before: dict[str, bool]) -> None:
    """Report units that stopped or started while a typed line ran. Only changes are reported."""
    sid = getattr(state, "session_id", None)
    if not sid or getattr(state, "_host_powered_off", False):
        return
    after = terminal_services(state)
    changed = [u for u, up in after.items() if u in before and before[u] != up]
    host = _company_host(getattr(state, "hostname", "")) if changed else ""
    for unit in changed if host else []:
        emit(sid, host, "up" if after[unit] else "down", source="terminal", unit=unit, kind="service",
             reason=f"{unit} stopped on {host}")


def terminal_reboot(state) -> None:
    """A reboot typed in a terminal, for what runs on that machine and is kept outside the guest."""
    sid = getattr(state, "session_id", None)
    host = _company_host(getattr(state, "hostname", "")) if sid else ""
    if not host:
        return
    from apps.vmware_sim import docker_engine

    if host == docker_engine.company_gate_host():
        docker_engine.host_rebooted(sid)


def terminal_power(state, on: bool) -> None:
    sid = getattr(state, "session_id", None)
    host = _company_host(getattr(state, "hostname", "")) if sid else ""
    if host:
        emit(sid, host, "up" if on else "down", source="terminal", kind="power", reason=f"{host} was shut down")


sim_store.register(FAULTS, prefix="sim_bus")

"""The company's one record of its machines: what every console of an environment holds, merged by machine.

A machine is known by one name. Where a lab teaches another name for it (the backup server's ``web01`` is the server
the rest of the company calls ``web-prod-01``), the other name is an alias, so nothing a lab shows is renamed.
The record is what terminals resolve and reach, and what the company inventory lists. It is read from the engines'
saved states each time; nothing here is a second copy.
"""
from __future__ import annotations

from . import company_env, sim_store
from .sim_graph import short_name

# alias -> the company name of the same machine.
ALIASES = {"web01": "web-prod-01", "db01": "db-prod-01", "app01": "app-prod-01"}
# Company machines the catalogue of the ITSM inventory does not list.
EXTRA_ADDRESSES = {"app-prod-01": "10.20.30.45", "gpu-node-01": "10.20.40.10"}
# The names the company's internal applications are reached by -> the machine each runs on.
SERVICE_NAMES = {
    "psft": "db-prod-01", "cicd": "app-prod-01", "mesh": "app-prod-01", "secops": "app-prod-01",
    "otel": "monitor-prod-01", "nmap": "monitor-prod-01", "wireshark": "monitor-prod-01", "models": "app-prod-01",
}
_ROW_KINDS = ("server", "vm", "hypervisor")
# Engines whose "server" rows are not machines of their own (an asset list, scrape targets).
_VIEWS = ("soc", "monitoring", "hwfault")


def canonical(name: str) -> str:
    short = short_name(name)
    return ALIASES.get(short, short)


def _catalogue() -> list[dict]:
    from apps.itsm.company import CATALOGUE

    return [ci for ci in CATALOGUE if ci["kind"] in ("vm", "hypervisor", "k8s_node")]


def machines(env_id) -> dict[str, dict]:
    """{company name: {name, ip, names, platforms, status}} of the company's machines and those this environment's
    consoles hold. ``platforms`` is empty for a machine no open console has."""
    out = {}
    for ci in _catalogue():
        name = canonical(ci["name"])
        out[name] = {"name": name, "ip": ci["ip"], "names": {ci["name"].lower()}, "platforms": [], "status": "up"}
    for name, ip in EXTRA_ADDRESSES.items():
        out.setdefault(name, {"name": name, "ip": ip, "names": {name}, "platforms": [], "status": "up"})
    for alias, name in ALIASES.items():
        if name in out:
            out[name]["names"].add(alias)
    for row in sim_store.resources(env_id) if env_id else []:
        if row["kind"] not in _ROW_KINDS or row["engine"] in _VIEWS:
            continue
        name = canonical(row["name"])
        item = out.setdefault(name, {"name": name, "ip": "", "names": set(), "platforms": [], "status": "up"})
        item["names"].add(str(row["name"]).lower())
        if row["engine"] not in item["platforms"]:
            item["platforms"].append(row["engine"])
        item["ip"] = str((row["attrs"] or {}).get("ip") or "") or item["ip"]
        # Only a machine that went down here: one a console was seeded with as off is not carried into the others.
        if row["status"] == "down" and company_env.outage(env_id, row["name"]):
            item["status"] = "down"
    return out


def find(env_id, ref: str) -> dict | None:
    """The machine called ``ref`` (any of its names, or its address), or None."""
    ref = str(ref or "").strip().lower().rstrip(".")
    if not env_id or not ref:
        return None
    known = machines(env_id)
    hit = known.get(canonical(ref))
    return hit or next((m for m in known.values() if m["ip"] == ref), None)


def address(env_id, name: str) -> str | None:
    """The address of a machine or of an internal application's name, when the DNS zones have no record of it.
    A full name is only the company's own in its own domains."""
    name = str(name or "").strip().lower().rstrip(".")
    if "." in name and not name.endswith((".fixitlab.local", ".corp.local")):
        return None
    short = short_name(name)
    if short in SERVICE_NAMES:
        host = find(env_id, SERVICE_NAMES[short])
        return host["ip"] or None if host else None
    hit = find(env_id, short)
    return hit["ip"] or None if hit else None


def ssh_target(env_id, host: str) -> tuple[str, str, str]:
    """(company name, address, refusal) for ``ssh host`` to a machine only another console holds, or ("", "", "").
    Graded consoles are left out: what their labs can reach is part of the exercise."""
    named = company_env.dns_lookup(env_id, host)
    hit = find(env_id, host) or (find(env_id, named) if named else None)
    if not hit or not hit["platforms"] or not hit["ip"]:
        return "", "", ""
    if all(company_env.graded(env_id, engine) for engine in hit["platforms"]):
        return "", "", ""
    if hit["status"] == "down":
        return hit["name"], hit["ip"], f"ssh: connect to host {host} port 22: Connection refused"
    from apps.vmware_sim.company_net import firewall_block

    blocked = company_env.ssh_firewall(env_id, hit["ip"]) or firewall_block(env_id, hit["name"], "SSH")
    if blocked:
        return hit["name"], hit["ip"], f"ssh: connect to host {host} port 22: Connection timed out\n({blocked})"
    return hit["name"], hit["ip"], ""

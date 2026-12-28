"""The dependency graph over resource rows, and one identity for a machine that several engines know.

Both are computed when read; nothing here writes to an engine, so a graded lab's world is never changed by it.
"""
from __future__ import annotations

# Worst first. A status not listed counts as "up".
SEVERITY = {"down": 3, "degraded": 2, "maintenance": 1, "pending": 1, "up": 0}
# Kinds that are (or run on) one machine, so engines reporting the same name or address mean the same one.
MACHINE_KINDS = ("server", "vm", "hypervisor", "k8s_node", "backup_client")


def worst(statuses) -> str:
    return max(statuses, key=lambda s: SEVERITY.get(s, 0), default="up")


def propagate(rows: list[dict], key: str = "id") -> dict[str, dict]:
    """{id: {"status": effective, "impacted_by": [names]}}. A healthy item whose dependency is down or degraded,
    directly or further down, is degraded; ``impacted_by`` names the items where the trouble starts."""
    by_id = {r[key]: r for r in rows}
    memo: dict[str, set[str]] = {}

    def roots(ident: str, path: frozenset) -> set[str]:
        """Ids of the broken items at the bottom of ``ident``'s dependencies."""
        if ident in memo:
            return memo[ident]
        found: set[str] = set()
        cyclic = False
        for dep in by_id[ident].get("depends_on") or []:
            if dep not in by_id:
                continue
            if dep in path:
                cyclic = True
                continue
            below = roots(dep, path | {ident})
            if below:
                found |= below
            elif by_id[dep].get("status") in ("down", "degraded"):
                found.add(dep)
        if not cyclic:
            memo[ident] = found
        return found

    out = {}
    for ident, row in by_id.items():
        causes = roots(ident, frozenset())
        status = row.get("status") or "up"
        if causes and SEVERITY.get(status, 0) < SEVERITY["degraded"]:
            status = "degraded"
        out[ident] = {"status": status, "impacted_by": sorted(by_id[c].get("name") or c for c in causes)}
    return out


def short_name(name: str) -> str:
    """"ESXi-01.fixitlab.local" and "esxi-01" are one machine; an address is left whole."""
    name = str(name or "").strip().lower()
    return name if name.replace(".", "").isdigit() else name.split(".")[0]


def identities(rows: list[dict]) -> dict[str, dict]:
    """{short name: one record} for every machine in the index, merged across engines by name."""
    out: dict[str, dict] = {}
    for row in rows:
        if row.get("kind") not in MACHINE_KINDS:
            continue
        name = short_name(row.get("name"))
        attrs = row.get("attrs") or {}
        item = out.setdefault(name, {"name": name, "ips": [], "serial": "", "engines": [], "status": "up",
                                     "resources": []})
        if attrs.get("ip") and attrs["ip"] not in item["ips"]:
            item["ips"].append(attrs["ip"])
        item["serial"] = item["serial"] or str(attrs.get("serial") or "")
        if row.get("engine") not in item["engines"]:
            item["engines"].append(row.get("engine"))
        item["status"] = worst([item["status"], row.get("status") or "up"])
        item["resources"].append(row["id"])
    return out


def find(rows: list[dict], ref: str) -> dict | None:
    """The machine called ``ref`` (host name, FQDN or address), or None."""
    machines = identities(rows)
    hit = machines.get(short_name(ref))
    return hit or next((m for m in machines.values() if ref in m["ips"]), None)

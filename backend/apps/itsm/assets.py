"""Asset management: the lifecycle of the physical records the CMDB holds.

An asset is not a second list: it is a physical configuration item. What the learner changes (its lifecycle and why)
is kept with its history in the user's company environment and laid over the same record every view reads.
"""
from __future__ import annotations

from django.utils import timezone

from apps.labs.provisioner.simulation import event_bus, sim_store

RECORDS = "company_assets"
LIFECYCLES = ("in service", "spare", "repair", "retired")

sim_store.register(RECORDS, prefix=RECORDS)


def _records(user) -> dict:
    return dict(sim_store.load_or_remember(event_bus.company_env_id(user), RECORDS, {}))


def apply(user, items: list[dict]) -> None:
    records = _records(user)
    for item in items:
        record = records.get(item["id"])
        if record:
            item["lifecycle"] = record["lifecycle"]
            item["asset_history"] = record["history"]


def set_lifecycle(user, ci_id: str, lifecycle: str, note: str) -> None:
    from . import company

    if lifecycle not in LIFECYCLES:
        raise ValueError(f"A lifecycle is one of: {', '.join(LIFECYCLES)}.")
    if len(note.strip()) < 10:
        raise ValueError("Say why (10 characters or more): it goes on the asset's history.")
    items = company.snapshot(user, series=False)["items"]
    item = next((i for i in items if i["id"] == ci_id), None)
    if item is None or not item.get("physical"):
        raise ValueError("No such physical asset.")
    if item["lifecycle"] == lifecycle:
        raise ValueError(f"{item['name']} is already {lifecycle}.")
    if lifecycle in ("retired", "spare"):
        users = [i["name"] for i in items
                 if ci_id in i["depends_on"] and i.get("lifecycle") != "retired"]
        if users:
            raise ValueError(f"{item['name']} still carries {', '.join(users[:5])}"
                             f"{' and more' if len(users) > 5 else ''}: move them first.")
    from .change import require_company

    require_company(user, item, f"record the {lifecycle} lifecycle of")
    env = event_bus.company_env_id(user)
    with sim_store.lock(env):
        records = _records(user)
        history = (records.get(ci_id) or {}).get("history", [])
        history = [*history, {"at": timezone.now().isoformat(), "by": user.get_username(), "from": item["lifecycle"],
                              "to": lifecycle, "note": note.strip()[:500]}][-50:]
        records[ci_id] = {"lifecycle": lifecycle, "history": history}
        sim_store.save(env, RECORDS, records, user=user)


def register(items: list[dict]) -> list[dict]:
    """The asset register: every physical record."""
    keys = ("id", "name", "kind", "vendor", "model", "serial", "asset_tag", "lifecycle", "owner", "site", "status")
    return [{**{k: i.get(k, "") for k in keys}, "history": i.get("asset_history", [])}
            for i in items if i.get("physical")]

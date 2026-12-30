"""The GPU-to-GPU domain of one server (NVLink/NVSwitch, or the Infinity Fabric hive) and what losing a card does to it."""

from __future__ import annotations


def domain(total: int, lost: list[int], vendor: str = "nvidia") -> dict:
    """A domain with a lost card is degraded: a job that needs every card of the server cannot start until it is back."""
    name = "NVLink domain" if vendor == "nvidia" else "Infinity Fabric hive"
    members = [i for i in range(total) if i not in lost]
    return {"name": name, "total": total, "members": members, "lost": sorted(i for i in lost if i < total),
            "state": "degraded" if len(members) < total else "ok", "largest_job_gpus": len(members)}

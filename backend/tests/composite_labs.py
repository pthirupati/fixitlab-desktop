"""The former template clones are now combined-ticket labs (apps/vmware_sim/practice_composites.json): two or more
already-graded faults in one lab. Hand-written per-lab tables do not list them; tools/verify_labs.py proves each one
fails untouched and passes with its reference fix."""

from apps.vmware_sim import practice_composites


def composites(engine: str) -> set[str]:
    return {slug for slug, entry in practice_composites.table().items() if entry["engine"] == engine}


def all_composites() -> set[str]:
    return set(practice_composites.table())

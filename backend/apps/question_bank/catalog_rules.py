"""What the catalogue derives from a scenario.yaml when it is seeded (docs/catalog-rules.md).

Applied by ``seed_scenarios`` so that the app, the website and every generator agree without each generator carrying
its own copy of the rule.
"""
from __future__ import annotations

# The first objective of a series lab. Its other objectives are lines shared with the sister labs that draw on the same
# faults; this one names the lab's own set. The checklist ticks it when every other objective is ticked.
OWN_PREFIX = "Close this ticket in full: "


def is_series_lab(data: dict) -> bool:
    slug = str(data.get("slug") or "")
    return slug.startswith("academy-") or slug.startswith("ai-ml-lab-")


def objectives(data: dict) -> list:
    own = data.get("objectives") or []
    title = str(data.get("title") or "").strip().rstrip(".")
    if not (is_series_lab(data) and title and isinstance(own, list) and own):
        return own
    return [f"{OWN_PREFIX}{title}.", *own]

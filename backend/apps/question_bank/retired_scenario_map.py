"""Retired-scenario -> active-replacement map for learner-facing seed content.

When a scenario is retired (``is_active: false`` + ``retired_reason`` in its ``scenario.yaml``), seed content that names
it (learning-journey steps, project stages, certification objectives, tutorial "linked lab" defaults, the onboarding
call to action) would send learners to a lab they cannot start. This map says what to use instead.

Rule (deterministic, one entry per retired slug that learner-facing content named):

* The value is ``(replacement_slug_or_None, reason)``.
* A replacement is an ACTIVE scenario of the SAME technology whose graded task
  matches the topic of the retired slug (the replacement's title/objectives were
  read; it is never "the nearest lab to fill the slot").
* ``None`` means no honest replacement exists today: the reference is REMOVED
  from the journey / objective / prose (or the project stage becomes a manual,
  self-attested step) rather than pointed at an unrelated lab.
* Variants (``-2``, ``-3``) of one topic map to a distinct real lab only when one
  exists; otherwise they map to ``None`` because the base slug already covers it.

Inert lookup tables keyed by retired slug (``complete_tech_presets.py``,
``academy_service_presets.py``, ``academy_service_e2e_fixes.py``,
``flagship_presets.py``, ``scenario_presets.py``) are NOT repointed: nothing
learner-facing reads them for a retired slug.

``backend/tests/test_seed_references_active.py`` asserts every replacement here
is an active scenario of the retired scenario's technology.
"""
from __future__ import annotations

from collections.abc import Iterable

# Empty while every scenario is active. Add an entry here when retiring a lab that seed content names.
RETIRED_SCENARIO_MAP: dict[str, tuple[str | None, str]] = {}


def is_retired(slug: str) -> bool:
    """True when ``slug`` is a retired scenario this module knows a verdict for."""
    return slug in RETIRED_SCENARIO_MAP


def replacement_for(slug: str) -> str | None:
    """Return the slug to use in place of ``slug``.

    A slug that is not in the map is returned unchanged (it was never retired as
    far as this module knows); a mapped slug returns its active replacement or
    ``None`` when no honest replacement exists.
    """
    if slug in RETIRED_SCENARIO_MAP:
        return RETIRED_SCENARIO_MAP[slug][0]
    return slug


def repoint(slugs: Iterable[str]) -> list[str]:
    """Map a list of scenario slugs, dropping ``None`` verdicts and duplicates (order kept)."""
    out: list[str] = []
    for slug in slugs:
        new = replacement_for(slug)
        if new and new not in out:
            out.append(new)
    return out

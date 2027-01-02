"""Where a lab's scenario.yaml is read from at run time: an installed content pack first, then the bundled copy.

Seeding puts a pack's titles, steps and graders in the database; the few things read from the file itself
(lab servers, hosting platform, the written fix) must come from the same version of the lab.
"""
from __future__ import annotations

from pathlib import Path

from django.conf import settings


def pack_lab(slug: str) -> Path | None:
    """The scenario.yaml of this lab in the most recently installed content pack that has it."""
    base = getattr(settings, "SCENARIO_PACKS_DIR", None)
    if not base or not slug or not slug.replace("-", "").replace("_", "").isalnum():
        return None
    # <packs>/<pack id>/<version>/<technology>/<lab>/scenario.yaml; "fxl-" folders are downloads being unpacked.
    found = [p for p in Path(base).glob(f"*/*/*/{slug}/scenario.yaml") if not p.relative_to(base).parts[0].startswith("fxl-")]
    return max(found, key=lambda p: p.stat().st_mtime_ns, default=None)

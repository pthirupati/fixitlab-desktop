"""Every technology's lessons form one track: beginner, then intermediate, advanced and production."""
from __future__ import annotations

LEVELS = ("beginner", "intermediate", "advanced", "production")


def in_track_order(lessons) -> tuple:
    """Grouped by technology (in order of first appearance), by level inside each; otherwise the order given."""
    techs: dict[str, int] = {}
    for one in lessons:
        techs.setdefault(one.tech, len(techs))
    return tuple(sorted(lessons, key=lambda one: (techs[one.tech], LEVELS.index(one.level))))

"""What every track lab shares: the registry call with the fields that are the same for all of them."""
from __future__ import annotations

from apps.labs.provisioner.simulation import linux_labs as L

HINT_COSTS = (0, 10, 25, 40, 60)
XP = {"easy": 150, "medium": 220, "hard": 300}
MINUTES = {"easy": 15, "medium": 25, "hard": 35}


def lab(slug: str, tech: str, difficulty: str, title: str, *, summary: str, ticket: str, symptom: str, objectives: list,
        hints: list, solution: str, tags: list, learn: list, setup, tasks: list, constraint: tuple, fix: list, limits: list,
        partial: list, damage: list, hostname: str = "build-host-01", fix_fn=None):
    """`tasks` is [(text, check)], `constraint` is (text, check), `hints` is five strings from a nudge to nearly the answer."""
    return L.register(L.Lab(
        slug=slug, tech=tech, title=title, difficulty=difficulty, minutes=MINUTES[difficulty], xp=XP[difficulty],
        priority="High" if difficulty == "hard" else "Medium", summary=summary, ticket=ticket, symptom=symptom,
        objectives=objectives, hints=list(zip(HINT_COSTS, hints, strict=True)), solution=solution, tags=tags, learn=learn,
        setup=setup, tasks=[L.Task(f"t{i}", text, check) for i, (text, check) in enumerate(tasks, 1)],
        constraint_text=constraint[0], constraint=constraint[1], fix=fix, limits=limits, partial=partial, damage=damage,
        hostname=hostname, fix_fn=fix_fn))

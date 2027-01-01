"""Lab text for the Windows product labs, taken from their declarations in apps/vmware_sim/windows_product.py."""
from apps.labs.tracks.product_kit import full_hints
from apps.vmware_sim.windows_product import WLABS

XP = {"medium": (220, 25), "hard": (300, 35)}


def _spec(d: dict) -> dict:
    xp, minutes = XP[d["difficulty"]]
    changing = ", ".join(v[1] for v in d["verbs"] if v[0] in ("set", "add", "del", "do"))
    return {"title": d["title"], "difficulty": d["difficulty"], "minutes": minutes, "xp": xp,
            "priority": "High" if d["difficulty"] == "hard" else "Medium", "summary": d["goal"], "symptom": d["symptom"],
            "objectives": [t[0] for t in d["tasks"]],
            "hints": list(zip((0, 10, 25, 40, 60), [*full_hints(d["hints"], "reading the current state with the Get- cmdlets listed in the ticket"), f"The cmdlets that change something here: {changing}.", "Commands: " + "; ".join(d["fix"])])),
            "solution": "; ".join(d["fix"]), "fail": "A task is still false or a constraint was broken: " + d["keep"][0] + ".",
            "tags": ["windows", *d["title"].lower().split()[:2]], "learn": d["learn"]}


SPECS = {slug: _spec(d) for slug, d in WLABS.items()}

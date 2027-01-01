"""Guided projects for the technology tracks, built from the graded labs themselves: each project works through two or
three of a track's incidents, and the last ticket of each incident is checked by that incident's lab grader."""
from apps.labs.provisioner.simulation.linux_labs import LABS

TRACKS = ("platform-ops", "k8s-platform", "web-identity", "sec-engineering", "hpc-storage")
PROJECTS_PER_TRACK = 5


def _project(tech: str, number: int, labs: list) -> dict:
    tasks = []
    for lab in labs:
        steps = [("Investigate: " + lab.title, lab.ticket, "You can say what is wrong and what must stay as it is: " + lab.constraint_text,
                  lab.hints[0][1])]
        steps += [(t.text, f"{lab.title}. {lab.symptom}", t.text + ". " + lab.constraint_text + ".", lab.hints[min(i, 3)][1])
                  for i, t in enumerate(lab.tasks, 1)]
        for index, (title, description, accept, hint) in enumerate(steps):
            order = len(tasks) + 1
            tasks.append({"jira_key": f"{tech.upper()}-{number}-{order}", "title": title[:200], "description": description,
                          "acceptance_criteria": accept, "hint": hint, "order": order,
                          **({"depends_on": f"{tech.upper()}-{number}-{order - 1}"} if order > 1 else {}),
                          **({"validation_scenario": lab.slug} if index == len(steps) - 1 else {})})
    hardest = "advanced" if any(x.difficulty == "hard" for x in labs) else "intermediate"
    return {"technology_slug": tech, "slug": f"{tech}-on-call-{number}", "title": f"On call {number}: " + " and ".join(x.title for x in labs)[:180],
            "architecture_type": "custom", "difficulty": hardest, "estimated_hours": 2, "order": number,
            "description": "An on-call shift with linked incidents. " + " ".join(x.symptom for x in labs),
            "objectives": [t.text for x in labs for t in x.tasks][:6], "tasks": tasks}


def _build() -> list:
    out = []
    for tech in TRACKS:
        labs = [x for x in LABS.values() if x.tech == tech]
        size = len(labs)
        # neighbouring pairs, then pairs half a track apart: no two projects hold the same pair
        pairs = [(i, i + 1) for i in range(0, size - 1, 2)] + [(i, (i + size // 2) % size) for i in range(size)]
        for number, pair in enumerate(pairs[:PROJECTS_PER_TRACK], 1):
            out.append(_project(tech, number, [labs[i] for i in pair]))
    return out


TRACK_PROJECTS = _build()

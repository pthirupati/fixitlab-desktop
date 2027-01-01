# Rules the catalogue applies when it is seeded

`backend/apps/question_bank/catalog_rules.py` holds what is derived from each `scenario.yaml` on the way into the
catalogue. The YAML (and so every generator) keeps what its author wrote; the app and the website show the derived value.

## A series lab's own objective

The series labs (`academy-*`, `ai-ml-lab-*`) are composed from shared faults, so their objective lines recur in sister
labs. Each gets a first objective, "Close this ticket in full: <title>.", which names its own combination. It has no
grader of its own: it is ticked when every other objective is ticked.

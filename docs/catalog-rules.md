# Rules the catalogue applies when it is seeded

`backend/apps/question_bank/catalog_rules.py` holds what is derived from each `scenario.yaml` on the way into the
catalogue. The YAML (and so every generator) keeps what its author wrote; the app and the website show the derived value.

## A series lab's own objective

The series labs (`academy-*`, `ai-ml-lab-*`) are composed from shared faults, so their objective lines recur in sister
labs. Each gets a first objective, "Close this ticket in full: <title>.", which names its own combination. It has no
grader of its own: it is ticked when every other objective is ticked.

## Difficulty

A lab is rated by what it asks of the learner, not by its place in a series.

| Level | A series lab is rated this when |
|---|---|
| easy | it is a Learn lab with up to three separate problems (the introduction to its topic) |
| medium | it has two or three separate problems in one system, or it is a Learn lab with four or more |
| hard | it has four or more separate problems |

- One level higher (never above hard) when the fault has to be followed across two systems (cross-technology labs).
- A "separate problem" is one that has to be found and fixed on its own. Three checks of one fault are one problem.
- A series lab with a single exercise (most coding labs) keeps its author's rating: counting cannot tell how hard one
  exercise is. `expert` is always the author's.
- Hand-written labs outside a series keep their author's rating, judged against the same table: easy is one problem whose
  evidence points at the cause, medium needs the cause traced from a symptom, hard combines several causes or systems.

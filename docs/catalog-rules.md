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

## Tool surfaces of the workbench labs

Decision: the Ansible, DevOps, GitOps, DevSecOps, SOC and security labs graded on project files keep one workbench
(editor plus console). Their graders read those files, so moving them to the AWX or CI consoles would mean rewriting
their faults, and a second console over the same files would add screens without adding anything to learn. Labs written
for the AWX and CI consoles stay there. The workbench offers the reading tools of the trade on the same files: ls, cat,
grep, head, tail, wc, find, diff, `git status|diff|log|restore` and `yamllint` (syntax only), beside each lab's own
check command.

## What a guided step lets you observe

A step whose generator only repeated its title as "Done when" gets an observable outcome built from what the lab's own
files say about that fault: the command or page that shows it and the repaired state (cloud labs: "Target state" and
"Where to look"; network, VMware, Windows, PeopleSoft, Nmap and Wireshark labs: "What shows each one"; workbench labs:
the check command and the file; shell labs: the command's contract; Linux tickets: the fault's `look` command).
Steps these sources do not cover keep no "Done when" line rather than an invented one.

## Practice sets

The series labs of one technology and topic (`academy-aws-001-learn-ec2`, `-011-build-ec2-2`, ...) draw on the same
faults. They are stored as one numbered practice set, shown as "Practice set n of N"; the catalogue can list one lab per
set, or one whole set.

## Ticket titles

A title that strings several faults together ("A / B", "Topic: a, b and c") is replaced, when seeding, by one of the
symptoms its ticket reports, cut before the explanation of the cause, with "(+n more)". Among the reports the one fewest
earlier labs of the technology are named after is chosen. The ticket text still lists every report, the authored title
stays in `authored_title` (and in search), and slugs never change. Single-piece titles are left as written.

## The recommended core

The catalogue lists about 500 labs (`is_core`) until "More practice" is asked for; a search always covers every lab.
Technologies take turns, each offering its single-fault labs first, then one lab of each practice set, then other
combined tickets; no two recommended labs share a title. Nothing is removed (`apps/question_bank/catalog_curation.py`).

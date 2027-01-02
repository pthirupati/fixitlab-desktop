"""Ticket titles (apps/question_bank/catalog_curation.py)."""
from __future__ import annotations

from pathlib import Path

import yaml
from django.test import SimpleTestCase

from apps.question_bank import catalog_curation as curation

SYMPTOMS = ("CONTEXT: 3 problems were reported against this environment.\n\nSYMPTOM:\n"
            "1. The shop answers 502: the proxy points at a dead port.\n"
            "2. Nightly backups fail because the disk is full.\n"
            "3. `report` is slow (port 9001).\n\nOBJECTIVE: Repair them.")


def lab(slug, title="Web: proxy upstream wrong, backup disk full and report index missing", **extra):
    return {"slug": slug, "title": title, "technology": "web", "family": "web-practice", "description": SYMPTOMS, **extra}


class TicketTitleTest(SimpleTestCase):
    def test_a_glued_title_becomes_one_symptom_without_its_cause(self):
        self.assertEqual(curation.ticket_titles([lab("a")]), {"a": "The shop answers 502 (+2 more)"})

    def test_sister_labs_take_different_symptoms(self):
        titles = curation.ticket_titles([lab("a"), lab("b"), lab("c")])
        self.assertEqual(sorted(titles.values()), ["Nightly backups fail (+2 more)", "Report is slow (+2 more)",
                                                   "The shop answers 502 (+2 more)"])

    def test_composed_tickets_use_the_reported_symptom(self):
        body = ("TICKET A (Exclusive mode blocks a client): The second worker fails with 'devices are busy': compute mode "
                "is Exclusive_Process.\n\nTICKET B (Health watches disabled): dcgmi health reports nothing: the set is empty.\n\n"
                "ENVIRONMENT: lab.")
        titles = curation.ticket_titles([lab("a", "Exclusive mode blocks a client / Health watches disabled",
                                             family="practice_composite", description=body)])
        self.assertEqual(titles, {"a": "The second worker fails with 'devices are busy' (+1 more)"})

    def test_single_piece_titles_are_left_alone(self):
        for given in (lab("a", "Nginx Returns 502"), lab("a", family=""), lab("a", family="crosstech")):
            self.assertEqual(curation.ticket_titles([given]), {})

    def test_every_generated_title_is_one_line(self):
        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        labs = []
        for path in (Path(__file__).resolve().parents[2] / "scenarios").glob("*/*/scenario.yaml"):
            data = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
            labs.append({"slug": data.get("slug") or path.parent.name, "title": data["title"],
                         "technology": path.parts[-3], "family": data.get("graded_family", ""),
                         "description": data.get("description", "")})
        titles = curation.ticket_titles(labs)
        self.assertGreater(len(titles), 5000)
        bad = {s: t for s, t in titles.items() if len(t) > curation.TITLE_MAX + 12 or "\n" in t or "`" in t}
        self.assertEqual(bad, {})

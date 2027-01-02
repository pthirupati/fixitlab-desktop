"""Ticket titles and the recommended core (apps/question_bank/catalog_curation.py)."""
from __future__ import annotations

from pathlib import Path

import yaml
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from apps.question_bank import catalog_curation as curation
from apps.question_bank.models import Scenario, Technology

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


def row(slug, technology="web", title=None, practice_set="", number=0, difficulty="easy"):
    title = title or slug
    return {"slug": slug, "technology_slug": technology, "title": title, "authored_title": title, "difficulty": difficulty,
            "category": "Fix", "practice_set": practice_set, "set_number": number}


class CoreSetTest(SimpleTestCase):
    def test_one_lab_per_set_singles_first_and_technologies_take_turns(self):
        labs = [row("set-1", practice_set="web:x", number=1), row("set-2", practice_set="web:x", number=2),
                row("glued", title="Proxy down, disk full and index gone"), row("single", difficulty="medium"),
                row("db-1", "db"), row("db-2", "db")]
        self.assertEqual(curation.core_set(labs, 3), {"db-1", "db-2", "single"})
        self.assertEqual(curation.core_set(labs, 99), {"db-1", "db-2", "single", "set-1", "glued"})

    def test_labs_that_read_the_same_are_not_both_recommended(self):
        self.assertEqual(len(curation.core_set([row("a", title="Same"), row("b", title="Same")])), 1)


class CoreListTest(TestCase):
    def setUp(self):
        tech = Technology.objects.create(name="Core", slug="core-tech", icon="x")
        for slug, core, authored in (("in", True, "in"), ("out", False, "zebra fault, other and more")):
            Scenario.objects.create(technology=tech, slug=slug, title=slug, authored_title=authored, is_core=core,
                                    category="Fix", difficulty="easy", description="d")
        self.client = APIClient()

    def test_the_list_holds_the_core_until_more_is_asked_for(self):
        url = "/api/scenarios/?technology_slug=core-tech"
        shown = self.client.get(url + "&core=1").json()
        self.assertEqual(([r["slug"] for r in shown["results"]], shown["more_count"]), (["in"], 1))
        self.assertEqual(self.client.get(url).json()["count"], 2)

    def test_search_reaches_every_lab_by_its_authored_words(self):
        found = self.client.get("/api/scenarios/?search=zebra").json()["results"]
        self.assertEqual([r["slug"] for r in found], ["out"])

    def test_the_technology_list_does_the_same(self):
        url = "/api/technologies/core-tech/labs/"
        shown = self.client.get(url + "?core=1").json()
        self.assertEqual((shown["count"], shown["more_count"]), (1, 1))
        self.assertEqual(self.client.get(url + "?core=1&q=zebra").json()["count"], 1)

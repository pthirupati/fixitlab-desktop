"""The technology page's lab list is paged and filtered by the server; the page itself carries figures only."""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.progress.models import UserScenarioProgress
from apps.question_bank.models import Scenario, Technology


class TechnologyLabPages(TestCase):
    def setUp(self):
        cache.clear()
        self.tech = Technology.objects.create(name="Paged", slug="paged")
        make = lambda n, **kw: Scenario.objects.create(
            title=f"Lab {n:03}", slug=f"paged-{n}", technology=self.tech, difficulty=kw.pop("difficulty", "easy"),
            category=kw.pop("category", "Disk"), **kw)
        self.labs = [make(n) for n in range(60)]
        make(60, difficulty="hard", category="Network")
        make(61, is_practice=True, is_active=False)
        make(62, certification_only=True)
        self.client = APIClient()
        self.user = get_user_model().objects.create_user(username="pg", email="pg@example.com", password="Str0ng-Pass-1")

    def labs_page(self, **params):
        response = self.client.get("/api/technologies/paged/labs/", params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_pages_cover_every_lab_once_in_order(self):
        first, second = self.labs_page(), self.labs_page(page=2)
        self.assertEqual((first["count"], len(first["results"]), len(second["results"])), (62, 50, 12))
        slugs = [r["slug"] for r in first["results"] + second["results"]]
        self.assertEqual(len(set(slugs)), 62)
        self.assertEqual(slugs[-2:], ["paged-60", "paged-61"])   # hard after easy, practice last
        self.assertEqual(first["totals"], {"all": 62, "scored": 61, "practice": 1})
        self.assertEqual(first["categories"], ["Disk", "Network"])
        self.assertEqual(self.labs_page(page=99)["page"], 2)
        self.assertEqual(self.labs_page(page="x", page_size="100000")["page_size"], 100)

    def test_filters_apply_before_paging(self):
        self.assertEqual([r["slug"] for r in self.labs_page(difficulty="hard")["results"]], ["paged-60"])
        self.assertEqual(self.labs_page(category="network")["count"], 1)
        self.assertEqual(self.labs_page(scoring="practice")["count"], 1)
        self.assertEqual([r["slug"] for r in self.labs_page(q="lab 007")["results"]], ["paged-7"])

    def test_the_summary_replaces_the_lists(self):
        self.client.force_authenticate(self.user)
        UserScenarioProgress.objects.create(user=self.user, scenario=self.labs[0], completed=True, attempts=1, best_score=80)
        full = self.client.get("/api/technologies/paged/").json()
        body = self.client.get("/api/technologies/paged/", {"summary": "1"}).json()
        self.assertEqual(len(full["scenarios"]), 61)
        self.assertNotIn("scenarios", body)
        summary = body["summary"]
        self.assertEqual((summary["total"], summary["practice_total"], summary["completed"], summary["average"]), (61, 1, 1, 80))
        self.assertEqual({m["name"]: (m["total"], m["done"], m["level"]) for m in summary["modules"]},
                         {"Disk": (60, 1, "Beginner"), "Network": (1, 0, "Advanced")})
        self.assertEqual(summary["next_lab"]["slug"], "paged-1")
        self.assertTrue(self.labs_page(q="lab 000")["results"][0]["completed"])

"""Every lab a learner can start is reachable from its technology and from the scenario list."""
from django.core.cache import cache
from rest_framework.test import APITestCase

from apps.certifications.models import CertificationTrack, CertObjective, TrackScenario
from apps.question_bank.models import Scenario, Technology


class LabListingTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tech = Technology.objects.create(name="Listing Tech", slug="listing-tech")

        def lab(slug, **kw):
            return Scenario.objects.create(slug=slug, title=slug, technology=cls.tech, category="Fix",
                                           difficulty=kw.pop("difficulty", "easy"), description="d", **kw)

        cls.plain = lab("ls-plain")
        cls.cert_mapped = lab("ls-cert-mapped", difficulty="hard")
        cls.practice = lab("ls-practice", is_active=False, is_practice=True)
        lab("ls-off", is_active=False)
        lab("ls-cert-only", certification_only=True)
        track = CertificationTrack.objects.create(name="T", slug="t-track", code="T1", technology=cls.tech)
        objective = CertObjective.objects.create(track=track, code="o1", title="O")
        TrackScenario.objects.create(objective=objective, scenario=cls.cert_mapped)

    def setUp(self):
        cache.clear()

    def test_certification_mapped_labs_stay_under_their_technology(self):
        data = self.client.get("/api/technologies/listing-tech/").json()
        self.assertEqual({s["slug"] for s in data["scenarios"]}, {"ls-plain", "ls-cert-mapped"})
        self.assertEqual([s["slug"] for s in data["practice_scenarios"]], ["ls-practice"])
        row = next(t for t in self.client.get("/api/technologies/").json() if t["slug"] == "listing-tech")
        self.assertEqual((row["scenario_count"], row["practice_count"]), (2, 1))

    def test_scenario_list_totals_and_difficulty_counts(self):
        data = self.client.get("/api/scenarios/?technology_slug=listing-tech&scoring=all").json()
        self.assertEqual(data["count"], 3)
        self.assertEqual(data["difficulty_counts"], {"easy": 2, "hard": 1})
        hard = self.client.get("/api/scenarios/?technology_slug=listing-tech&scoring=all&difficulty=hard").json()
        self.assertEqual(hard["count"], 1)
        self.assertEqual(hard["difficulty_counts"], {"easy": 2, "hard": 1})
        self.assertEqual(hard["scoring_counts"], {"scored": 1, "practice": 0})

    def test_out_of_range_page_is_empty_not_the_whole_catalog(self):
        for page in ("99", "abc", "-1"):
            data = self.client.get(f"/api/scenarios/?technology_slug=listing-tech&scoring=all&page={page}").json()
            self.assertEqual(data["results"], [], page)
            self.assertEqual(data["count"], 3, page)

from django.test import TestCase, override_settings

from apps.question_bank.models import Scenario, Technology


@override_settings(ROOT_URLCONF="config.urls_desktop")
class PracticeLabSearchTests(TestCase):
    def test_search_finds_scored_and_practice_but_not_hidden_labs(self):
        tech = Technology.objects.create(slug="t", name="T")
        for slug, active, practice in [("zz-scored", True, False), ("zz-practice", False, True), ("zz-hidden", False, False)]:
            Scenario.objects.create(technology=tech, slug=slug, title=slug, description="d",
                                    is_active=active, is_practice=practice)
        r = self.client.get("/api/search/?q=zz-", HTTP_HOST="127.0.0.1")
        self.assertEqual([x["slug"] for x in r.json()["results"]], ["zz-scored", "zz-practice"])

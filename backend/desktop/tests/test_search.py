from django.test import TestCase
from rest_framework.test import APIClient

from apps.question_bank.models import Scenario, Technology


class SearchWordsTest(TestCase):
    def test_words_match_in_any_order_including_the_technology(self):
        tech = Technology.objects.create(name="Kafka", slug="kafka")
        Scenario.objects.create(title="Broker disk is full", slug="broker-disk-full", technology=tech)
        found = APIClient().get("/api/search/", {"q": "full kafka"}).json()["results"]
        self.assertEqual([r["slug"] for r in found], ["broker-disk-full"])

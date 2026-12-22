"""Security: legacy Stripe webhook replay protection and unpaid-session guard."""
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

LEGACY = "/api/billing/webhook/"


def _event(eid, payment_status="paid"):
    return {
        "id": eid,
        "type": "checkout.session.completed",
        "data": {"object": {
            "id": "cs_test_1", "payment_status": payment_status,
            "metadata": {"checkout_type": "technology", "fixitlab_user_id": "1",
                         "technology_id": "1", "amount_inr": "100"},
        }},
    }


@override_settings(STRIPE_WEBHOOK_SECRET="whsec_x", STRIPE_SECRET_KEY="sk_x")
class LegacyStripeWebhookTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        cache.clear()

    def _post(self, ev):
        with mock.patch("stripe.Webhook.construct_event", return_value=ev), \
                mock.patch("apps.billing.extended_views.fulfill_stripe_technology_checkout") as ful:
            r = self.client.post(LEGACY, data="{}", content_type="application/json",
                                 HTTP_STRIPE_SIGNATURE="t=1,v1=x")
        return r, ful

    def test_replay_after_cache_flush_is_not_refulfilled(self):
        r1, f1 = self._post(_event("evt_replay_1"))
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(f1.call_count, 1)
        cache.clear()  # Redis restart / eviction inside Stripe's 3-day retry window
        r2, f2 = self._post(_event("evt_replay_1"))
        self.assertEqual(f2.call_count, 0)
        self.assertEqual(r2.json().get("status"), "duplicate")

    def test_unpaid_session_does_not_fulfil(self):
        r, ful = self._post(_event("evt_unpaid_1", payment_status="unpaid"))
        self.assertEqual(ful.call_count, 0)

"""Webhook idempotency and out-of-order tolerance, with correctly SIGNED test payloads.

No gateway is contacted: payloads are built locally and signed with a test-only
secret using the same HMAC scheme the gateway uses, so the real signature check and
the real view/db path run.
"""
import hashlib
import hmac
import json
import time
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from apps.billing.models import (
    PaymentTransaction, Plan, ProcessedWebhookEvent, Subscription, TechnologySubscription,
)
from apps.question_bank.models import Technology

User = get_user_model()
SECRET = "whsec_test_only_not_a_real_secret"
STRIPE_SECRET = "whsec_stripe_test_only"
URL = "/api/billing/webhook/razorpay/"


def rzp(event, entity_key, entity, event_id, created_at=None):
    body = json.dumps({
        "event": event, "id": event_id, "created_at": created_at or int(time.time()),
        "payload": {entity_key: {"entity": entity}},
    }).encode()
    sig = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return body, {"HTTP_X_RAZORPAY_SIGNATURE": sig, "HTTP_X_RAZORPAY_EVENT_ID": event_id}


@override_settings(RAZORPAY_WEBHOOK_SECRET=SECRET, JWT_SESSION_ENFORCEMENT=False, SECURE_SSL_REDIRECT=False)
class RazorpayOrderingTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="p@example.com", email="p@example.com", password="Str0ng-Pass-9x!")
        self.tech = Technology.objects.create(name="Linux", slug="linux")
        self.sub = TechnologySubscription.objects.create(
            user=self.user, technology=self.tech, is_active=False, payment_verified=False, amount=Decimal("499"))
        self.tx = PaymentTransaction.objects.create(
            user=self.user, amount=Decimal("499.00"), payment_method="razorpay", status="pending",
            idempotency_key="k1", gateway_order_id="order_1", tech_subscription=self.sub)
        self.client = APIClient()

    def send(self, event, key, entity, eid, **kw):
        body, h = rzp(event, key, entity, eid, **kw)
        return self.client.post(URL, data=body, content_type="application/json", **h)

    def captured(self, eid, pay="pay_1", amount=49900, **kw):
        return self.send("payment.captured", "payment",
                         {"id": pay, "order_id": "order_1", "amount": amount}, eid, **kw)

    def refund(self, eid, rid="rfnd_1", amount=49900, pay="pay_1"):
        return self.send("refund.processed", "refund",
                         {"id": rid, "payment_id": pay, "amount": amount}, eid)

    def reload(self):
        self.tx.refresh_from_db(); self.sub.refresh_from_db()

    # ── signature / baseline ──
    def test_bad_signature_rejected_and_nothing_changes(self):
        body, h = rzp("payment.captured", "payment", {"id": "pay_1", "order_id": "order_1", "amount": 49900}, "evt_x")
        h["HTTP_X_RAZORPAY_SIGNATURE"] = "0" * 64
        r = self.client.post(URL, data=body, content_type="application/json", **h)
        self.assertEqual(r.status_code, 401)
        self.reload()
        self.assertEqual((self.tx.status, self.sub.is_active), ("pending", False))

    def test_capture_activates_and_audits(self):
        self.assertEqual(self.captured("evt_1").status_code, 200)
        self.reload()
        self.assertEqual((self.tx.status, self.sub.is_active, self.sub.payment_verified), ("success", True, True))
        from apps.audit.models import AuditLog
        self.assertTrue(AuditLog.objects.filter(user=self.user, action="entitlement_changed").exists())

    # ── idempotency ──
    def test_same_event_id_replayed_is_a_noop(self):
        self.captured("evt_1")
        self.reload(); first_exp = self.sub.expires_at
        cache.clear()  # even with the Redis fast path gone, the durable row gates it
        r = self.captured("evt_1")
        self.assertEqual(r.data["status"], "duplicate")
        self.reload()
        self.assertEqual(self.sub.expires_at, first_exp)
        self.assertEqual(ProcessedWebhookEvent.objects.filter(event_id="evt_1").count(), 1)

    def test_same_payment_new_event_id_does_not_reactivate(self):
        self.captured("evt_1")
        self.reload(); exp = self.sub.expires_at
        time.sleep(0.01)
        self.captured("evt_2")
        self.reload()
        self.assertEqual(self.sub.expires_at, exp)

    # ── out-of-order ──
    def test_failed_after_captured_does_not_downgrade(self):
        self.captured("evt_1")
        self.send("payment.failed", "payment", {"id": "pay_1", "order_id": "order_1", "error_description": "late"}, "evt_2")
        self.reload()
        self.assertEqual((self.tx.status, self.sub.is_active), ("success", True))

    def test_captured_after_refund_does_not_restore_access(self):
        self.captured("evt_1")
        self.refund("evt_2")
        self.reload()
        self.assertEqual((self.tx.status, self.sub.is_active), ("refunded", False))
        self.captured("evt_3")            # late/duplicate capture delivered after the refund
        self.reload()
        self.assertEqual((self.tx.status, self.sub.is_active), ("refunded", False))

    def test_refund_before_capture_is_retried_then_applied(self):
        r = self.refund("evt_r")                       # arrives first
        self.assertEqual(r.status_code, 500)
        self.assertFalse(ProcessedWebhookEvent.objects.filter(event_id="evt_r").exists())
        self.captured("evt_c")
        r = self.refund("evt_r")                       # gateway redelivers the SAME event
        self.assertEqual(r.status_code, 200, r.content)
        self.reload()
        self.assertEqual((self.tx.status, self.sub.is_active), ("refunded", False))

    # ── refunds ──
    def test_refund_counted_once_by_refund_id(self):
        self.captured("evt_1")
        self.refund("evt_2", rid="rfnd_A", amount=10000)
        self.refund("evt_3", rid="rfnd_A", amount=10000)    # same refund, different event id
        self.reload()
        self.assertEqual(self.tx.refunded_amount, Decimal("100.00"))
        self.assertEqual((self.tx.status, self.sub.is_active), ("success", True))   # partial keeps access

    def test_partial_refunds_accumulate_to_full(self):
        self.captured("evt_1")
        self.refund("evt_2", rid="rfnd_A", amount=20000)
        self.refund("evt_3", rid="rfnd_B", amount=29900)
        self.reload()
        self.assertEqual(self.tx.refunded_amount, Decimal("499.00"))
        self.assertEqual((self.tx.status, self.sub.is_active), ("refunded", False))
        from apps.audit.models import AuditLog
        self.assertEqual(AuditLog.objects.filter(action="refund_applied", user=self.user).count(), 2)

    def test_admin_refund_then_gateway_event_is_not_double_counted(self):
        self.captured("evt_1")
        self.reload()
        gw = self.tx.gateway_response
        gw["refunds"] = [{"id": "rfnd_admin", "amount": 49900, "status": "processed"}]
        self.tx.gateway_response = gw
        self.tx.refunded_amount = Decimal("499.00"); self.tx.status = "refunded"
        self.tx.save(update_fields=["gateway_response", "refunded_amount", "status"])
        r = self.refund("evt_2", rid="rfnd_admin")
        self.assertEqual(r.status_code, 200)
        self.reload()
        self.assertEqual(self.tx.refunded_amount, Decimal("499.00"))

    def test_malformed_refund_ignored(self):
        self.assertEqual(self.send("refund.processed", "refund", {"id": "", "payment_id": "x", "amount": 0}, "evt_m").status_code, 200)

    # ── failure handling / retry ──
    def test_fulfilment_error_returns_5xx_rolls_back_and_retry_succeeds(self):
        from apps.billing.payment_service import PaymentService
        real = PaymentService._activate_subscription
        calls = {"n": 0}

        def flaky(self_, tx):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("transient db error")
            return real(self_, tx)

        with mock.patch.object(PaymentService, "_activate_subscription", flaky):
            r1 = self.captured("evt_1")
            self.assertEqual(r1.status_code, 500)
            self.assertFalse(ProcessedWebhookEvent.objects.filter(event_id="evt_1").exists())
            self.reload()
            self.assertEqual((self.tx.status, self.sub.is_active), ("pending", False))
            r2 = self.captured("evt_1")      # gateway retry of the same event
            self.assertEqual(r2.status_code, 200)
        self.reload()
        self.assertEqual((self.tx.status, self.sub.is_active), ("success", True))

    def test_amount_mismatch_never_grants_access(self):
        self.captured("evt_1", amount=100)
        self.reload()
        self.assertEqual((self.tx.status, self.sub.is_active), ("failed", False))

    # ── replay window ──
    def test_retry_older_than_5_minutes_with_event_id_is_still_processed(self):
        r = self.captured("evt_1", created_at=int(time.time()) - 3600)
        self.assertEqual(r.status_code, 200)
        self.reload()
        self.assertTrue(self.sub.is_active)

    def test_event_older_than_24h_is_dropped(self):
        r = self.captured("evt_1", created_at=int(time.time()) - 90000)
        self.assertEqual(r.data["status"], "stale_event")
        self.reload()
        self.assertFalse(self.sub.is_active)

    def test_no_event_id_keeps_strict_five_minute_window(self):
        body = json.dumps({"event": "payment.captured", "created_at": int(time.time()) - 3600,
                           "payload": {"payment": {"entity": {"id": "pay_1", "order_id": "order_1", "amount": 49900}}}}).encode()
        sig = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
        r = self.client.post(URL, data=body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=sig)
        self.assertEqual(r.data["status"], "stale_event")

    # ── cross-session consistency ──
    def test_two_browser_sessions_see_capture_then_refund_consistently(self):
        def login():
            r = APIClient().post("/api/auth/login/", {"email": "p@example.com", "password": "Str0ng-Pass-9x!"}, format="json")
            c = APIClient(); c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}"); return c
        a, b = login(), login()
        slugs = lambda c: [t["technology_slug"] for t in c.get("/api/account/entitlements/").data["technologies"]]
        self.assertEqual((slugs(a), slugs(b)), ([], []))
        self.captured("evt_1")
        self.assertEqual((slugs(a), slugs(b)), (["linux"], ["linux"]))
        self.refund("evt_2")
        self.assertEqual((slugs(a), slugs(b)), ([], []))

    def test_expiry_is_time_based_and_consistent(self):
        self.captured("evt_1")
        TechnologySubscription.objects.filter(pk=self.sub.pk).update(expires_at=timezone.now() - timedelta(days=60))
        r = APIClient().post("/api/auth/login/", {"email": "p@example.com", "password": "Str0ng-Pass-9x!"}, format="json")
        c = APIClient(); c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(c.get("/api/account/entitlements/").data["technologies"], [])

    def test_cancel_keeps_access_until_expiry(self):
        self.captured("evt_1")
        TechnologySubscription.objects.filter(pk=self.sub.pk).update(cancelled_at=timezone.now())
        r = APIClient().post("/api/auth/login/", {"email": "p@example.com", "password": "Str0ng-Pass-9x!"}, format="json")
        c = APIClient(); c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        t = c.get("/api/account/entitlements/").data["technologies"]
        self.assertEqual((t[0]["technology_slug"], t[0]["cancelled"]), ("linux", True))


def stripe_event(event_type, obj, event_id, created):
    body = json.dumps({"id": event_id, "object": "event", "type": event_type, "created": created,
                       "data": {"object": obj}}).encode()
    ts = int(time.time())
    sig = hmac.new(STRIPE_SECRET.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return body, {"HTTP_STRIPE_SIGNATURE": f"t={ts},v1={sig}"}


@override_settings(STRIPE_WEBHOOK_SECRET=STRIPE_SECRET, STRIPE_SECRET_KEY="sk_test_unused", SECURE_SSL_REDIRECT=False)
class StripeSubscriptionOrderingTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="s@example.com", email="s@example.com", password="x")
        plan, _ = Plan.objects.get_or_create(code="pro", defaults={"name": "Pro"})
        self.sub = Subscription.objects.create(user=self.user, plan=plan, stripe_subscription_id="sub_1", is_active=True)

    def send(self, status, eid, created):
        body, h = stripe_event("customer.subscription.updated", {"id": "sub_1", "status": status}, eid, created)
        return APIClient().post("/api/billing/webhook/", data=body, content_type="application/json", **h)

    def test_older_update_cannot_overwrite_newer(self):
        now = int(time.time())
        self.assertEqual(self.send("unpaid", "evt_new", now).status_code, 200)       # newer arrives first
        self.sub.refresh_from_db(); self.assertFalse(self.sub.is_active)
        self.assertEqual(self.send("active", "evt_old", now - 600).status_code, 200)  # older arrives late
        self.sub.refresh_from_db()
        self.assertFalse(self.sub.is_active)

    def test_in_order_sequence_applies(self):
        now = int(time.time())
        self.send("unpaid", "e1", now - 100)
        self.send("active", "e2", now)
        self.sub.refresh_from_db()
        self.assertTrue(self.sub.is_active)

    def test_duplicate_event_ignored_and_bad_signature_rejected(self):
        now = int(time.time())
        self.send("unpaid", "e1", now)
        self.assertEqual(self.send("unpaid", "e1", now).data["status"], "duplicate")
        body, h = stripe_event("customer.subscription.updated", {"id": "sub_1", "status": "active"}, "e9", now)
        h["HTTP_STRIPE_SIGNATURE"] = "t=1,v1=" + "0" * 64
        self.assertEqual(APIClient().post("/api/billing/webhook/", data=body, content_type="application/json", **h).status_code, 400)
        self.sub.refresh_from_db(); self.assertFalse(self.sub.is_active)


class LedgerDeletionConstraintTests(APITestCase):
    def test_user_with_payment_history_cannot_be_hard_deleted(self):
        """Evidence for the anonymise policy: PaymentTransaction is PROTECT."""
        from django.db.models import ProtectedError
        u = User.objects.create_user(username="l@example.com", email="l@example.com", password="x")
        PaymentTransaction.objects.create(user=u, amount=1, payment_method="razorpay", idempotency_key="lk")
        with self.assertRaises(ProtectedError):
            u.delete()

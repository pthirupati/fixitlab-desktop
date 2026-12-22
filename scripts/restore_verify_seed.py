"""Seed a throwaway database with known, relationally-linked account data.

Run through ``manage.py shell`` by scripts/verify-restore.sh against a container the
script itself started. Uses the real models so every constraint is the real one.
"""
import uuid
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.account_data.models import BookmarkTombstone, UserNote, UserPreference
from apps.audit.models import AuditLog
from apps.billing.models import PaymentTransaction, ProcessedWebhookEvent, TechnologySubscription
from apps.labs.models import LabSession
from apps.progress.services import record_attempt
from apps.question_bank.models import Bookmark, Scenario, Technology

User = get_user_model()
tech = Technology.objects.create(name="Drill Linux", slug="drill-linux")
scenarios = [Scenario.objects.create(title=f"drill-{i}", slug=f"drill-{i}", technology=tech, is_active=True) for i in range(6)]

for u in range(5):
    user = User.objects.create_user(username=f"drill{u}@example.com", email=f"drill{u}@example.com", password="x" * 12)
    for i, sc in enumerate(scenarios[: 2 + u]):
        s = LabSession.objects.create(user=user, scenario=sc, status="RUNNING")
        s.mark_completed(score=100 + i)           # server-verified completion -> LabCompletionEvent
        record_attempt(user, sc, 100 + i, completed=True, time_seconds=30 + i)
    Bookmark.objects.create(user=user, scenario=scenarios[0])
    BookmarkTombstone.objects.create(user=user, scenario_slug="drill-5", removed_at=timezone.now())
    for n in range(3):
        UserNote.objects.create(user=user, title=f"n{n}", body="note body " * 20)
    UserPreference.objects.create(user=user, key="theme", value={"mode": "dark"})
    sub = TechnologySubscription.objects.create(user=user, technology=tech, amount=Decimal("499"),
                                                is_active=True, payment_verified=True)
    PaymentTransaction.objects.create(user=user, amount=Decimal("499.00"), payment_method="razorpay",
                                      status="success", idempotency_key=f"drill-{u}-{uuid.uuid4()}",
                                      gateway_order_id=f"order_drill_{u}", gateway_payment_id=f"pay_drill_{u}",
                                      tech_subscription=sub)
    ProcessedWebhookEvent.objects.create(event_id=f"evt_drill_{u}", provider="razorpay")
    AuditLog.objects.create(user=user, action="entitlement_changed", metadata={"drill": True})
print("SEED_OK")

"""Record a LabCompletionEvent when the server marks a LabSession solved."""
from __future__ import annotations

import logging

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.labs.models import LabSession

logger = logging.getLogger(__name__)


def record_completion(session: LabSession):
    """Idempotently record the completion of ``session`` (server-verified only)."""
    from .models import LabCompletionEvent

    if not (session.validation_passed and session.status == "COMPLETED"):
        return None
    event, _ = LabCompletionEvent.objects.get_or_create(
        session_id=session.id,
        defaults={
            "user_id": session.user_id,
            "scenario_slug": session.scenario.slug,
            "score": session.score or 0,
            "hints_used": session.hints_used or 0,
            "completed_at": session.ended_at or session.started_at,
        },
    )
    return event


@receiver(post_save, sender=LabSession, dispatch_uid="account_data_record_completion")
def _on_lab_session_saved(sender, instance, **kwargs):
    # Module-level receiver (strong ref via module); never let bookkeeping break a
    # completion - reconcile_completions() repairs any miss on the next read.
    try:
        with transaction.atomic():  # savepoint: a failure must not poison the caller's tx
            record_completion(instance)
    except Exception:  # noqa: BLE001
        logger.warning("completion event record failed for %s", instance.pk, exc_info=True)

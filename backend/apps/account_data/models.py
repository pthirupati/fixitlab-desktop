"""Server-side durable user data that used to live only in the browser.

See docs/account-sync-architecture.md for the data classes and conflict policies.
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class LabCompletionEvent(models.Model):
    """Append-only record that the SERVER verified a lab as solved.

    Written only by the LabSession post_save recorder (signals.py) or the
    reconcile/backfill helpers, never from a request body. One row per LabSession
    (unique ``session_id``). Rows are immutable: ``save()`` on an existing row and
    ``delete()`` raise, so a later reset/replay cannot rewrite history. (Bulk
    ``QuerySet.update/delete`` bypass this; user deletion cascades deliberately.)
    """

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="completion_events"
    )
    session_id = models.UUIDField(unique=True)
    scenario_slug = models.CharField(max_length=200)
    score = models.PositiveIntegerField(default=0)
    hints_used = models.PositiveIntegerField(default=0)
    completed_at = models.DateTimeField()
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["user", "id"], name="acctdata_comp_user_id_idx")]
        ordering = ["id"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("LabCompletionEvent is append-only")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("LabCompletionEvent is append-only")


class UserNote(models.Model):
    """A versioned note. Soft-deleted via ``deleted_at`` (tombstone)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="account_notes"
    )
    scenario_slug = models.CharField(max_length=200, blank=True, default="")
    title = models.CharField(max_length=200, blank=True, default="")
    body = models.TextField(blank=True, default="")
    version = models.PositiveIntegerField(default=1)
    last_mutation_id = models.CharField(max_length=64, blank=True, default="")
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["user", "scenario_slug"], name="acctdata_note_user_scen_idx")]
        ordering = ["-updated_at"]


class BookmarkTombstone(models.Model):
    """Remembers that a bookmark was removed, so a stale add cannot resurrect it."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bookmark_tombstones"
    )
    scenario_slug = models.CharField(max_length=200)
    removed_at = models.DateTimeField()

    class Meta:
        unique_together = ("user", "scenario_slug")


class UserPreference(models.Model):
    """Per-key preference, last-writer-wins with a server version."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="account_preferences"
    )
    key = models.CharField(max_length=64)
    value = models.JSONField(default=dict, blank=True)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("user", "key")

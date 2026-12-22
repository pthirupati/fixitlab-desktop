from django.conf import settings
from django.db import models
from apps.question_bank.models import Scenario

class Hint(models.Model):
    scenario = models.ForeignKey(
        Scenario,
        on_delete=models.CASCADE,
        related_name="hints"
    )

    order = models.PositiveIntegerField(
        help_text="Hint order (1, 2, 3...)"
    )

    content = models.TextField()
    penalty = models.PositiveIntegerField(
        default=0,
        help_text="Penalty points for using this hint"
    )

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("scenario", "order")
        ordering = ["order"]

    def __str__(self):
        return f"{self.scenario.slug} - Hint {self.order}"



class HintFeedback(models.Model):
    """One learner's thumbs up/down on one hint (overwritten on change)."""

    VALUE_UP = "up"
    VALUE_DOWN = "down"
    VALUE_CHOICES = [(VALUE_UP, "Helpful"), (VALUE_DOWN, "Not helpful")]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="hint_feedback"
    )
    hint = models.ForeignKey(Hint, on_delete=models.CASCADE, related_name="feedback")
    value = models.CharField(max_length=4, choices=VALUE_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "hint"], name="uniq_hint_feedback_user_hint"),
        ]

    def __str__(self):
        return f"{self.user_id} -> hint {self.hint_id}: {self.value}"

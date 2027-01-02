"""Certification-track models.

A *track* (e.g. RHCSA) is a weighted, ordered VIEW over scenarios that already
live in ``question_bank`` — it does not own scenario content. Objectives mirror
the vendor's published exam-domain breakdown; the ``TrackScenario`` join maps
existing scenarios into those objectives. Per-objective progress is computed
from ``apps.progress.UserScenarioProgress`` (the single source of truth for
"did this user complete scenario X"), so a track needs no progress table of its
own.

All scenario/article content referenced here is original FixitLab content; the
objective *names* are generic, published exam-domain concepts.
"""

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class CertificationTrack(models.Model):
    slug = models.SlugField(max_length=120, unique=True)          # "rhcsa"
    code = models.CharField(max_length=40, unique=True)           # "RHCSA"
    name = models.CharField(max_length=200)
    vendor = models.CharField(max_length=100, blank=True, default="")
    description = models.TextField(blank=True, default="")
    # The technology this track primarily draws scenarios from (for branding /
    # cross-linking). Membership is the TrackScenario join, not this FK.
    technology = models.ForeignKey(
        "question_bank.Technology",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cert_tracks",
    )
    exam_duration_minutes = models.PositiveIntegerField(default=180)
    passing_score = models.PositiveIntegerField(
        default=70, help_text="Percent (0-100) required to pass the timed mock exam"
    )
    validity_months = models.PositiveIntegerField(
        default=36, help_text="Months the issued certificate stays valid"
    )
    # Admin-managed commercial settings, mirroring question_bank.Technology so a
    # track can be priced / gated / put into maintenance from the admin panel.
    price = models.PositiveIntegerField(
        default=0,
        help_text="Standalone price (INR) — full cert prep + mock exam without buying the base technology separately",
    )
    addon_price = models.PositiveIntegerField(
        default=0,
        help_text="Addon price (INR) on top of the linked technology subscription (0 = use standalone price only)",
    )
    is_free = models.BooleanField(
        default=True, help_text="Available without a paid subscription"
    )
    coming_soon = models.BooleanField(default=False)
    maintenance_enabled = models.BooleanField(default=False)
    maintenance_message = models.TextField(blank=True, default="")
    maintenance_scheduled_start = models.DateTimeField(null=True, blank=True)
    maintenance_scheduled_end = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.code


class CertificationTrackSubscription(models.Model):
    """Paid access to a certification track's labs + timed mock exam."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cert_track_subscriptions",
    )
    track = models.ForeignKey(
        CertificationTrack,
        on_delete=models.CASCADE,
        related_name="subscriptions",
    )
    subscription_id = models.CharField(max_length=200, unique=True)
    is_active = models.BooleanField(default=True)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "track")
        indexes = [
            models.Index(fields=["user", "is_active"], name="cert_sub_user_active_idx"),
        ]

    def __str__(self):
        return self.subscription_id

    @classmethod
    def generate_subscription_id(cls, track_code, username, year=None):
        year = year or timezone.now().year
        safe_user = (username or "user")[:40].upper().replace(" ", "-")
        return f"CERT-{track_code.upper()}-{safe_user}-{year}-FIXITLAB"


class CertObjective(models.Model):
    """One published exam-objective area within a track."""

    track = models.ForeignKey(
        CertificationTrack, on_delete=models.CASCADE, related_name="objectives"
    )
    code = models.CharField(max_length=80)        # "rhcsa.storage.lvm"
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, default="")
    weight = models.PositiveIntegerField(
        default=1, help_text="Relative weight used for the overall track/exam score"
    )
    # Practice sets (question_bank.Scenario.practice_set) that work on this area. Further study only: they are not
    # part of the track's progress, its mock exam or its certificate.
    practice_sets = models.JSONField(default=list, blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["track", "order"]
        unique_together = ("track", "code")

    def __str__(self):
        return self.code


class TrackScenario(models.Model):
    """Maps an existing question_bank.Scenario into a track objective."""

    objective = models.ForeignKey(
        CertObjective, on_delete=models.CASCADE, related_name="track_scenarios"
    )
    scenario = models.ForeignKey(
        "question_bank.Scenario",
        on_delete=models.CASCADE,
        related_name="track_scenarios",
    )
    order = models.PositiveIntegerField(default=0)
    in_exam_pool = models.BooleanField(
        default=True, help_text="Eligible for the auto-generated timed mock exam"
    )

    class Meta:
        ordering = ["objective", "order"]
        unique_together = ("objective", "scenario")

    def __str__(self):
        return f"{self.objective.code} -> {self.scenario.slug}"


class ExamAttempt(models.Model):
    """A timed mock-exam session that scores many scenario completions at once."""

    STATUS_CHOICES = [
        ("in_progress", "In Progress"),
        ("submitted", "Submitted"),
        ("passed", "Passed"),
        ("failed", "Failed"),
        ("expired", "Expired"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cert_exam_attempts",
    )
    track = models.ForeignKey(
        CertificationTrack, on_delete=models.CASCADE, related_name="exam_attempts"
    )
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="in_progress")
    started_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    submitted_at = models.DateTimeField(null=True, blank=True)
    score = models.PositiveIntegerField(default=0, help_text="Final percent score (0-100)")
    # {"scenarios": [{"scenario_id", "slug", "title", "objective_code", "weight",
    #                 "passed": bool, "score": int}], "objective_breakdown": {...}}
    results = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["user", "track", "status"], name="cert_attempt_user_track_idx"),
        ]

    def __str__(self):
        return f"{self.user_id}:{self.track.code}:{self.status}"

    @property
    def is_expired(self):
        return timezone.now() > self.expires_at


class CertEarnedCertificate(models.Model):
    """Certificate issued for passing a track's mock exam.

    Mirrors interviews.InterviewCertificate (UUID PK + unique ``certificate_id``
    + public verify) rather than billing.UserCertificate's (user, technology)
    uniqueness, because a learner may earn a track cert across multiple attempts.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cert_certificates",
    )
    track = models.ForeignKey(
        CertificationTrack, on_delete=models.CASCADE, related_name="certificates"
    )
    attempt = models.ForeignKey(
        ExamAttempt,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="certificate",
    )
    certificate_id = models.CharField(max_length=120, unique=True)
    holder_name = models.CharField(max_length=200)
    score = models.PositiveIntegerField(default=0)
    issued_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()

    # ── Revocation ───────────────────────────────────────────────────────────
    # Expiry used to be the ONLY way a certificate could become invalid, so there
    # was no way to withdraw one that should not have been issued. That matters
    # concretely here: a number of certificates were earned against fail-open
    # graders (see docs/AUDIT_2026_08_TODO.md section G), and the only remedy was a
    # raw DB delete -- which would orphan the OneToOne OpenBadgeCredential while
    # any already-distributed, Ed25519-signed credential JSON stayed independently
    # verifiable forever.
    #
    # Revoking rather than deleting keeps the record so public verification can say
    # "revoked" instead of "not found". "Not found" is indistinguishable from a
    # typo and invites the holder to assume a bug.
    revoked = models.BooleanField(default=False, db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        ordering = ["-issued_at"]
        # One certificate per learner per track; a re-pass updates it in place.
        unique_together = ("user", "track")

    def __str__(self):
        return self.certificate_id

    @property
    def is_expired(self):
        return timezone.now() > self.expires_at

    @property
    def is_valid(self):
        """Single source of truth for validity. Revocation beats expiry."""
        return not self.revoked and not self.is_expired

    def revoke(self, reason: str = "") -> None:
        if self.revoked:
            return
        self.revoked = True
        self.revoked_at = timezone.now()
        self.revoked_reason = (reason or "")[:300]
        self.save(update_fields=["revoked", "revoked_at", "revoked_reason"])


class OpenBadgeCredential(models.Model):
    """A W3C Verifiable Credential / Open Badge 3.0 minted from an earned cert.

    Additive layer over ``CertEarnedCertificate``: when a learner passes a
    track's mock exam and a cert is issued, we mint a spec-shaped OB 3.0
    JSON-LD credential, Ed25519-sign it, and store the signed document plus the
    public key used, so the credential can be re-verified offline by the public
    verify endpoint (or any third-party wallet/verifier) with no server-side
    secret. The private key never touches this table.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Public, non-enumerable identifier used in the credential's `id` and the
    # verify URL. Distinct from the human-facing CertEarnedCertificate id.
    credential_uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    certificate = models.OneToOneField(
        CertEarnedCertificate,
        on_delete=models.CASCADE,
        related_name="open_badge",
    )
    # Denormalized so a credential can be looked up / verified even if the
    # underlying user or track row changes; recipient email is stored ONLY as a
    # salted hash (identityHash), never in the clear.
    recipient_hash = models.CharField(max_length=128, blank=True, default="")
    achievement_name = models.CharField(max_length=255)
    achievement_description = models.TextField(blank=True, default="")
    # The full, signed OB 3.0 credential document (JSON-LD). Source of truth for
    # verification — the proof inside it is checked against `public_key_b64`.
    credential = models.JSONField(default=dict, blank=True)
    # Base-64 raw 32-byte Ed25519 PUBLIC key that verifies the proof. Persisted
    # so verification is self-contained even if the signing key later rotates.
    public_key_b64 = models.CharField(max_length=128, blank=True, default="")
    # Detached-JWS proof value (also embedded inside `credential.proof`).
    proof_value = models.TextField(blank=True, default="")
    issued_on = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"OB3:{self.credential_uuid}"

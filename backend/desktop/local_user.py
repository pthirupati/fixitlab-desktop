"""The single local learner account (no sign-up, no password, no billing)."""
from __future__ import annotations

from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

LOCAL_USERNAME = "learner"
LOCAL_EMAIL = "learner@fixitlab.local"


def ensure_local_user():
    """Create (idempotently) the local user with full, unlimited access.

    Uses the existing `Profile.complimentary_access` mechanism, so every plan,
    daily-limit and per-technology subscription gate treats this user as having
    all content unlocked, with no change to any billing code.
    """
    from apps.accounts.models import Profile

    User = get_user_model()
    user, created = User.objects.get_or_create(
        username=LOCAL_USERNAME,
        defaults={
            "email": LOCAL_EMAIL,
            "first_name": "FixItLab",
            "last_name": "Learner",
            "is_active": True,
            "is_staff": False,       # not staff: no admin surface exists locally
            "is_superuser": False,
        },
    )
    if created:
        user.set_unusable_password()  # nobody can log in with a password
        user.save(update_fields=["password"])

    profile, _ = Profile.objects.get_or_create(user=user)
    now = timezone.now()
    profile.complimentary_access = True
    profile.interview_processing_consent = True  # transcripts stay on this machine
    profile.terms_accepted_at = profile.terms_accepted_at or now
    profile.terms_version = getattr(settings, "LEGAL_TERMS_VERSION", "")
    profile.privacy_version = getattr(settings, "LEGAL_PRIVACY_VERSION", "")
    profile.save()
    # The post_save signal cached its own (pre-update) Profile on `user.profile`;
    # point it at the saved one so the returned user reflects the unlocked state.
    user.profile = profile
    return user

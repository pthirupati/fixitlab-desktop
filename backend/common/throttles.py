"""
Custom DRF throttles for resource-intensive operations.
"""
from django.conf import settings
from rest_framework.throttling import UserRateThrottle, AnonRateThrottle, SimpleRateThrottle


class LoginRateThrottle(SimpleRateThrottle):
    """
    Brute-force protection for the login endpoint.

    Unlike a plain AnonRateThrottle (which counts *every* request keyed on IP
    alone), this throttle:

      * Keys on (client IP + target email), so it caps guesses against a single
        account from a single source — the actual brute-force vector — instead
        of collectively rate-limiting every user behind a shared egress IP
        (corporate NAT, VPN, or a CI/E2E container firing many logins).
      * Only counts *failed* attempts. A correct-credential login never consumes
        quota, so legitimate users (and reasonable concurrent logins) are never
        locked out no matter how often they sign in. The view calls
        ``record_failure`` only on an authentication failure.

    The ``login`` rate in DEFAULT_THROTTLE_RATES is therefore a ceiling on
    *wrong-password attempts per account per IP per minute*, not on total logins.
    """
    scope = 'login'

    def get_cache_key(self, request, view):
        ident = self.get_ident(request)
        # Email is the account being targeted; fall back to ident-only if absent.
        email = ""
        data = getattr(request, "data", None)
        if isinstance(data, dict):
            email = (data.get("email") or "").strip().lower()
        return self.cache_format % {
            "scope": self.scope,
            "ident": f"{ident}:{email}" if email else ident,
        }

    def allow_request(self, request, view):
        """
        Check the recorded *failure* history without recording this request.

        Successful logins go through here too but never add to the history, so
        they cannot exhaust the bucket. Recording happens explicitly via
        ``record_failure`` from the view on a failed authentication.
        """
        if self.rate is None:
            return True

        self.key = self.get_cache_key(request, view)
        if self.key is None:
            return True

        self.history = self.cache.get(self.key, [])
        self.now = self.timer()

        # Drop attempts that have aged out of the throttle window.
        while self.history and self.history[-1] <= self.now - self.duration:
            self.history.pop()

        # Block only once too many *failures* have accumulated.
        if len(self.history) >= self.num_requests:
            return self.throttle_failure()
        return True

    def record_failure(self, request, view=None):
        """Record one failed login attempt against (IP + email)."""
        if self.rate is None:
            return
        key = getattr(self, "key", None) or self.get_cache_key(request, view)
        if key is None:
            return
        now = getattr(self, "now", None) or self.timer()
        history = self.cache.get(key, [])
        history.insert(0, now)
        self.cache.set(key, history, self.duration)


class TokenRefreshThrottle(AnonRateThrottle):
    """Generous per-IP throttle for the token-refresh endpoint.

    Refresh is high-frequency (every access-token lifetime, ~15 min) and critical:
    a 429 here forces a logout. It is already gated by refresh-token validity
    (you can't refresh without a valid, non-blacklisted refresh token), so it
    needs only loose anti-abuse limiting, not the tight default anon/IP buckets
    that a NAT'd group of users could otherwise exhaust. Keyed by IP via
    AnonRateThrottle (a refresh request often has no usable access token, so the
    user is anonymous to DRF).
    """
    scope = 'token_refresh'


class OTPRateThrottle(AnonRateThrottle):
    scope = 'otp'


class PasswordResetRateThrottle(AnonRateThrottle):
    scope = 'password_reset'


class PaymentRateThrottle(UserRateThrottle):
    scope = 'payment'


class InterviewRateThrottle(UserRateThrottle):
    scope = 'interview'


class StrictAnonRateThrottle(AnonRateThrottle):
    """For endpoints that anonymous users shouldn't hammer."""
    scope = 'strict_anon'


class ContactRateThrottle(AnonRateThrottle):
    """Per-IP cap for the public contact form (audit Z2-6).

    `ContactView` is AllowAny and, per POST, writes a ContactMessage row AND queues
    an email to SUPPORT_EMAIL — calling `send_notification_email.delay` directly, so
    it bypasses both the preference check and the daily-quota gate in
    `queue_user_email`. Unthrottled, a loop is not merely spam: it burns the shared
    ~500/day Gmail allowance, including the reserve held back for OTP and password
    reset, and takes login out remotely. That is the Z6-3 auth outage reachable by
    anyone with curl.

    `strict_anon` (240/minute) is far too loose for something that sends mail — one
    IP could queue 14,400 emails an hour. This scope is deliberately tiny: nobody
    legitimately files six support requests in an hour, and a person who needs to
    can still reply to the first one.
    """
    scope = "contact"


class PlaygroundRateThrottle(AnonRateThrottle):
    """Per-IP throttle for the public, ephemeral Playgrounds.

    Every playground action (run a command, execute a SQL statement, run a code
    snippet) is a POST, and each one drives a simulated engine or a sandboxed
    interpreter. Keying on IP (via AnonRateThrottle) caps how fast an anonymous
    visitor can fire actions so the free sandboxes can't be abused, while still
    leaving plenty of headroom for genuine hands-on experimentation. Logged-in
    users key on IP too here (the playgrounds are deliberately a no-account,
    no-persistence experience).
    """
    scope = 'playground'


class LabStartThrottle(UserRateThrottle):
    """
    Limit new lab provisions per user. Staff are exempt; resumed sessions
    for the same scenario do not consume quota.
    """
    scope = "lab_start"
    rate = "60/hour"

    def allow_request(self, request, view):
        user = getattr(request, "user", None)
        if user and getattr(user, "is_authenticated", False):
            if getattr(user, "is_staff", False) or getattr(user, "is_superuser", False):
                return True
            scenario_id = getattr(view, "kwargs", {}).get("scenario_id")
            if scenario_id:
                from apps.labs.models import LabSession
                if LabSession.objects.filter(
                    user=user,
                    scenario_id=scenario_id,
                    status__in=["RUNNING", "PROVISIONING"],
                ).exists():
                    return True
        return super().allow_request(request, view)

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return super().get_cache_key(request, view)


# ── User-generated content ────────────────────────────────────────────────────
# The community app shipped with NO throttling on any write path. Every one of
# ThreadListView / ThreadDetailView / ReplyView / VoteView /
# ThreadAttachmentUploadView / ReplyReactionView / ThreadReportView was
# unbounded, so an authenticated script could post threads and replies and
# upload 5 MB images in a loop. Per-user (not per-IP) so a shared office network
# is not collectively limited by one abuser.
class _WriteOnlyUserThrottle(UserRateThrottle):
    """Throttle that ignores safe methods.

    This matters: ThreadListView and ThreadDetailView allow anonymous READS
    (IsAuthenticatedOrReadOnly), and DRF's UserRateThrottle falls back to
    per-IP keying when there is no authenticated user. Applying it naively would
    have capped PUBLIC FORUM BROWSING at the write rate — 60 GETs/hour/IP, which
    would break the community pages for logged-out visitors and every NAT'd
    office. Only POST/PUT/PATCH/DELETE consume quota; reads are governed by the
    existing anon/user defaults.
    """

    SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

    def allow_request(self, request, view):
        if request.method in self.SAFE_METHODS:
            return True
        return super().allow_request(request, view)


class UgcWriteThrottle(_WriteOnlyUserThrottle):
    """Threads, replies and edits."""
    scope = "ugc_write"


class UgcLightThrottle(_WriteOnlyUserThrottle):
    """Votes and reactions — cheap and high-frequency, so a looser ceiling."""
    scope = "ugc_light"


class UgcUploadThrottle(_WriteOnlyUserThrottle):
    """Attachment uploads. Tightest of the four: each one can be 5 MB."""
    scope = "ugc_upload"


class UgcReportThrottle(_WriteOnlyUserThrottle):
    """Abuse reports. Enough to report a thread-storm without enabling one."""
    scope = "ugc_report"


class RatingWriteThrottle(_WriteOnlyUserThrottle):
    """Per-user cap on submitting ratings and reviews (audit Z3-10).

    `RateView` had no throttle at all, so one authenticated account could 1-star
    every scenario on the platform in a loop. The completion gate added alongside
    this makes that expensive rather than free, but the gate is per-scenario and
    the platform rating is not gated at all — a rate limit is what bounds the
    remaining surface.

    Deliberately generous relative to the real behaviour it must not block: a user
    working through a track might finish and rate several labs in a sitting, and
    editing an existing rating goes through the same endpoint.
    """

    scope = "rating_write"


class ClientErrorThrottle(AnonRateThrottle):
    """Per-IP cap on the public client-error intake (audit Z6-6).

    The endpoint is AllowAny and writes a log line per POST, so unthrottled it is a
    way to flood the log pipeline — and on a Sentry plan with a quota, a way to burn
    someone else's error budget so real crashes are dropped.

    Generous rather than tight: one broken deploy legitimately produces a burst from
    many browsers at once, and throttling that away would silence exactly the signal
    the endpoint exists to capture. It bounds a single abusive source, not an
    incident.
    """

    scope = "client_error"


class MfaVerifyThrottle(AnonRateThrottle):
    """Per-IP cap on MFA code submission (audit Z2-3).

    A TOTP code is six digits. Unthrottled, that is a million-guess space against a
    30-second window with no lockout — brute-forceable in minutes from one host,
    which would reduce the second factor to decoration.

    Anonymous-keyed rather than user-keyed on purpose: the login-verify step runs
    before a session exists, so there is no user to key on, and keying on the
    challenge token would let an attacker mint a fresh token to reset their own
    quota.
    """

    scope = "mfa_verify"


class _FallbackRateUserThrottle(UserRateThrottle):
    """UserRateThrottle that works even when ``settings`` has no entry for its scope.

    ``config.test_settings`` (and any deployment that overrides DEFAULT_THROTTLE_RATES
    wholesale) would otherwise 500 every request to an endpoint whose scope was added
    later - DRF raises ImproperlyConfigured when the scope is missing.  A class-level
    ``DEFAULT_RATE`` is used instead, and a settings entry still wins when present."""

    DEFAULT_RATE = "600/hour"

    def get_rate(self):
        from django.core.exceptions import ImproperlyConfigured

        try:
            return super().get_rate()
        except ImproperlyConfigured:
            return self.DEFAULT_RATE


class InterviewSTTRateThrottle(_FallbackRateUserThrottle):
    """Server speech-to-text runs a Whisper model per request: one call per spoken answer
    (a 45-minute round is well under 100), so 180/hour is generous for a person and a hard
    wall for a script.  Own bucket: must not eat the `interview` answer budget."""

    scope = "interview_stt"
    DEFAULT_RATE = "180/hour"


class InterviewTTSRateThrottle(_FallbackRateUserThrottle):
    """Server text-to-speech: sentence-pipelined, so several calls per interviewer turn."""

    scope = "interview_tts"
    DEFAULT_RATE = "900/hour"


# One person on their own machine is never rate-limited, including by the
# throttles above that hard-code a rate (settings cannot override those).
if getattr(settings, "DESKTOP_MODE", False):
    for _cls in list(globals().values()):
        if isinstance(_cls, type) and issubclass(_cls, SimpleRateThrottle) and _cls.__module__ == __name__:
            _cls.rate = "100000/minute"

from django.conf import settings
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission


def require_staff_mfa(user) -> None:
    """Raise a 403 with a stable code unless a staff user has MFA enrolled.

    Hardening pass 2: sign-in still succeeds for an unenrolled staff account (so
    they can reach the setup panel under /api/auth/mfa/), but the privileged API
    answers `mfa_enrollment_required` until a TOTP device is confirmed. Controlled
    by ``ADMIN_REQUIRE_MFA`` (default on outside DEBUG).
    """
    if not getattr(settings, "ADMIN_REQUIRE_MFA", False):
        return
    device = getattr(user, "mfa_device", None)
    if device is not None and device.enabled:
        return
    raise PermissionDenied(
        detail={
            "error": "Multi-factor authentication must be set up for staff accounts.",
            "code": "mfa_enrollment_required",
        }
    )


class IsPlatformAdmin(BasePermission):
    """
    Allow only staff or superusers.
    """
    def has_permission(self, request, view):
        ok = bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_staff
        )
        if ok:
            require_staff_mfa(request.user)
        return ok


class IsSuperAdmin(BasePermission):
    """Only superusers can perform destructive/privilege operations."""
    def has_permission(self, request, view):
        ok = bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_superuser
        )
        if ok:
            require_staff_mfa(request.user)
        return ok


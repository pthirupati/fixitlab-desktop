"""
JWT and session validation middleware for security hardening.
- Validates JWT tokens and tracks sessions
- Detects and prevents duplicate logins
- Extracts request metadata for structured logging
"""

from django.utils.deprecation import MiddlewareMixin
from django.http import JsonResponse
from django.conf import settings
from rest_framework.exceptions import AuthenticationFailed
import jwt
import logging
import uuid
from functools import wraps

logger = logging.getLogger(__name__)

# Loopback origins are inherently trustworthy: a request whose REMOTE_ADDR is
# loopback came from this host (health checks, server-side / in-container E2E),
# not from a remote client, and its X-Forwarded-For cannot have been spoofed by
# an external party (nothing proxied it). Used by the admin fail-closed path.
_LOOPBACK_IPS = frozenset({"127.0.0.1", "::1", "localhost"})


def client_ip_from_request(request):
    """Return the real client IP, trusting only our own reverse proxy hop.

    SECURITY_AUDIT A-01: the left-most ``X-Forwarded-For`` entry is fully
    attacker-controlled (a client can send any ``X-Forwarded-For: 1.2.3.4`` and
    nginx APPENDS the real peer with ``$proxy_add_x_forwarded_for``, producing
    ``1.2.3.4, <real>``). Reading ``split(',')[0]`` therefore lets a client
    forge its IP, defeating the admin IP allowlist and the per-IP login
    brute-force throttle.

    We instead take the entry ``GATEWAY_PROXY_HOPS`` (default 1) positions from
    the RIGHT — i.e. the address our own nginx appended — which a client cannot
    forge. With a single trusted proxy this is the right-most XFF value; with N
    chained trusted proxies set ``GATEWAY_PROXY_HOPS=N``. If there is no XFF
    header (direct/in-container request) we fall back to ``REMOTE_ADDR``.
    """
    hops = int(getattr(settings, "GATEWAY_PROXY_HOPS", 1) or 1)
    if hops < 1:
        hops = 1
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "") or ""
    parts = [p.strip() for p in xff.split(",") if p.strip()]
    if len(parts) >= hops:
        # The hop our trusted proxy added: count `hops` from the right.
        return parts[-hops]
    # Fewer hops than expected (no proxy in front, or direct loopback call):
    # trust the transport-level peer instead of a partially-spoofable XFF.
    return request.META.get("REMOTE_ADDR", "") or ""


class JWTSessionValidationMiddleware(MiddlewareMixin):
    """
    Middleware to validate JWT session state.
    Checks if the JWT token's jti (JWT ID) is still active for the user.
    
    This prevents duplicate login by invalidating the previous token
    when a user logs in from another device.
    """
    
    def process_request(self, request):
        """Extract JWT and validate session before view execution."""
        
        # Attach request ID for tracking
        request.id = str(uuid.uuid4())
        
        # Extract JWT token from Authorization header
        auth_header = request.META.get('HTTP_AUTHORIZATION', '')
        if not auth_header.startswith('Bearer '):
            return None
        
        token = auth_header[7:]  # Remove 'Bearer ' prefix
        
        try:
            jwt_settings = getattr(settings, "SIMPLE_JWT", {})
            algorithm = jwt_settings.get("ALGORITHM", "HS256")
            verify_key = jwt_settings.get("VERIFYING_KEY") or jwt_settings.get("SIGNING_KEY")
            if verify_key:
                decoded = jwt.decode(
                    token,
                    verify_key,
                    algorithms=[algorithm],
                    options={"verify_exp": True},
                )
                user_id = decoded.get('user_id')
                jti = decoded.get('jti')
                
                if user_id and jti:
                    request.jwt_user_id = user_id
                    request.jwt_jti = jti
            else:
                logger.debug("JWT signing key not configured — skipping session pre-check")
                
        except Exception as e:
            # Token verification failed - let DRF handle authentication
            logger.debug(f"JWT decode error: {e}")
        
        return None


class RequestMetadataMiddleware(MiddlewareMixin):
    """
    Middleware to extract and store request metadata for structured logging.
    Adds IP address, user agent, method, path to request object.
    """
    
    def process_request(self, request):
        """Extract metadata at request start."""

        # Extract client IP from the trusted proxy hop (SECURITY_AUDIT A-01).
        # NOT the left-most X-Forwarded-For, which the client controls.
        request.client_ip = client_ip_from_request(request)

        # Extract user agent
        request.user_agent = request.META.get('HTTP_USER_AGENT', '')[:200]
        
        # Attach request start time for duration calculation
        import time
        request.start_time = time.time()
        
        return None


class SecurityHeadersMiddleware(MiddlewareMixin):
    """
    Add critical security headers to all responses.
    Prevents common attacks: XSS, clickjacking, MIME sniffing, etc.
    """
    
    def process_response(self, request, response):
        """Add security headers to response."""
        
        # Prevent MIME sniffing attacks
        response['X-Content-Type-Options'] = 'nosniff'
        
        # Prevent clickjacking
        response['X-Frame-Options'] = 'DENY'
        
        # Prevent XSS (browser-based)
        response['X-XSS-Protection'] = '1; mode=block'
        
        # Referrer policy: don't leak sensitive URLs
        response['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        
        # Feature policy: restrict dangerous APIs
        # Mock interviews in the desktop app need the camera and microphone.
        media = '(self)' if getattr(settings, 'DESKTOP_MODE', False) else '()'
        response['Permissions-Policy'] = (
            f'accelerometer=(), camera={media}, geolocation=(), '
            f'gyroscope=(), magnetometer=(), microphone={media}, '
            'payment=(), usb=()'
        )
        
        # Content Security Policy - strict
        if not settings.DEBUG:
            # The desktop app runs physics (WebAssembly) and Python (Pyodide)
            # inside the page, both of which need permission to compile.
            desktop = getattr(settings, 'DESKTOP_MODE', False)
            wasm = " 'unsafe-eval' 'wasm-unsafe-eval'" if desktop else ""
            worker = "worker-src 'self' blob:; " if desktop else ""
            fonts = " data: https://assets.ubuntu.com" if desktop else ""  # small fonts are inlined by the build
            # The desktop app ships its own fonts and scripts, so no CDN is allowed there.
            cdn = "" if desktop else " https://cdn.jsdelivr.net"
            font_css = "" if desktop else " https://fonts.googleapis.com"
            font_files = "" if desktop else " https://fonts.gstatic.com"
            locked = "object-src 'none'; base-uri 'self'; form-action 'self'; " if desktop else ""
            media_src = "media-src 'self' blob:; " if desktop else ""
            response['Content-Security-Policy'] = (
                "default-src 'self'; "
                # NOTE: jsdelivr here is NOT the SPA's old Pyodide/MediaPipe
                # dependency (those are now self-hosted). It is still required by
                # drf-spectacular, which renders the admin-only /api/docs/
                # Swagger UI from cdn.jsdelivr.net by default. Dropping it breaks
                # that page; removing it properly means adding the
                # drf-spectacular-sidecar package and SWAGGER_UI_DIST="SIDECAR".
                f"script-src 'self' 'unsafe-inline'{wasm}{cdn}; "
                f"style-src 'self' 'unsafe-inline'{font_css}; "
                # The desktop app loads nothing from other hosts, so a script that got
                # into a page has nowhere to send what it reads.
                f"img-src 'self' data: {'blob:' if desktop else 'https:'}; "
                f"font-src 'self'{font_files}{fonts}; "
                f"connect-src 'self' {'data: blob:' if desktop else 'https:'}; "
                f"{locked}"
                f"{worker}"
                # Interview speech that Web Audio cannot decode plays from a blob: URL.
                f"{media_src}"
                "frame-ancestors 'none'"
            )
        
        return response


def _ip_in_allowlist(client_ip, allowed):
    """True if client_ip exactly matches an entry OR falls inside a CIDR subnet.

    Entries may be plain IPs (203.0.113.4) or CIDR subnets (10.0.0.0/24,
    2001:db8::/32). Malformed entries and IPs are ignored safely (deny).
    """
    if not client_ip:
        return False
    import ipaddress
    try:
        ip = ipaddress.ip_address(client_ip)
    except ValueError:
        return client_ip in allowed
    for entry in allowed:
        entry = (entry or "").strip()
        if not entry:
            continue
        if entry == client_ip:
            return True
        if "/" in entry:
            try:
                if ip in ipaddress.ip_network(entry, strict=False):
                    return True
            except ValueError:
                continue
    return False


class AdminIPRestrictionMiddleware(MiddlewareMixin):
    """
    Restrict Django admin and admin API to configured IP addresses.

    When ADMIN_ALLOWED_IPS is empty:
      * dev (DEBUG) — all IPs allowed (development default).
      * prod with ADMIN_FAIL_CLOSED_WITHOUT_ALLOWLIST=False (the default) — ALLOW
        (admin stays gated by superuser auth); avoids an unrecoverable owner
        lockout. A startup warning is emitted in settings.
      * prod with ADMIN_FAIL_CLOSED_WITHOUT_ALLOWLIST=True (opt-in) — non-loopback
        admin paths are DENIED (fail closed, SECURITY_AUDIT I-01/I-04). Set the
        flag on once you have populated ADMIN_ALLOWED_IPS with your egress IP(s).
    """

    ADMIN_PREFIXES = ("/django-admin/", "/api/admin/")

    def process_request(self, request):
        allowed_ips = getattr(settings, "ADMIN_ALLOWED_IPS", None) or []
        path = request.path
        is_admin_path = any(path.startswith(prefix) for prefix in self.ADMIN_PREFIXES)

        if not is_admin_path:
            return None

        # Resolve the un-spoofable client IP (right-most trusted-proxy hop).
        # REMOTE_ADDR is the transport peer; for a loopback/in-container caller
        # there is no XFF so this is loopback — which we always trust.
        client_ip = getattr(request, "client_ip", None) or client_ip_from_request(request)
        remote_addr = request.META.get("REMOTE_ADDR", "") or ""
        is_loopback = client_ip in _LOOPBACK_IPS or remote_addr in _LOOPBACK_IPS

        if not allowed_ips:
            # No allowlist configured. An IP allowlist is defense-in-depth ON TOP
            # of authentication — every /api/admin/ endpoint already requires a
            # logged-in superuser and /django-admin/ requires staff login.
            #
            # DEFAULT POSTURE (ADMIN_FAIL_CLOSED_WITHOUT_ALLOWLIST=False): ALLOW.
            # With no allowlist there is nothing to restrict *to*, and failing
            # closed here would block every admin (including the owner) from every
            # admin page with no recovery path (you can't set the allowlist from an
            # admin UI you can't reach). That is an unrecoverable misconfiguration,
            # so by default we ALLOW (auth still gates the surface). This is what
            # prod uses (the env does not set the flag) so it stays unlocked.
            #
            # OPT-IN FAIL-CLOSED (ADMIN_FAIL_CLOSED_WITHOUT_ALLOWLIST=True, prod
            # only): once an operator has explicitly asked for network fail-closed
            # (SECURITY_AUDIT I-01/I-04), a non-loopback caller reaching an admin
            # path with an empty allowlist is DENIED (403). Loopback / in-container
            # callers (health checks, server-side E2E) are always allowed — their
            # origin is this host and cannot be spoofed by a remote client. To
            # actually restrict by network, populate ADMIN_ALLOWED_IPS.
            fail_closed_requested = not getattr(settings, "DEBUG", False) and getattr(
                settings, "ADMIN_FAIL_CLOSED_WITHOUT_ALLOWLIST", False
            )
            if fail_closed_requested and not is_loopback:
                logger.warning(
                    "Admin access denied (fail-closed opt-in: "
                    "ADMIN_FAIL_CLOSED_WITHOUT_ALLOWLIST=1, ADMIN_ALLOWED_IPS empty) "
                    "for IP %s on %s",
                    client_ip, path,
                )
                return JsonResponse(
                    {"detail": "Admin access is restricted. No allowlist is configured."},
                    status=403,
                )
            return None

        # An allowlist is configured: permit listed IPs/subnets plus loopback.
        if is_loopback or _ip_in_allowlist(client_ip, allowed_ips):
            return None

        logger.warning("Admin access denied for IP %s on %s", client_ip, path)
        return JsonResponse(
            {"detail": "Admin access is restricted to authorized IP addresses."},
            status=403,
        )


def require_session_valid(view_func):
    """
    Decorator to check if JWT session is still active.
    Use on views that require session validation.
    
    Usage:
        @require_session_valid
        def my_view(request):
            ...
    """
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        # Skip if user not authenticated
        if not request.user or not request.user.is_authenticated:
            return view_func(request, *args, **kwargs)
        
        # Check if JWT session is valid (runtime-aware enforcement toggle)
        from common.security import SessionTracker, session_enforcement_enabled
        if hasattr(request, 'jwt_jti') and session_enforcement_enabled():
            if not SessionTracker.is_session_valid(request.user.id, request.jwt_jti):
                logger.warning(
                    f"Invalid JWT session detected for user {request.user.id}: "
                    f"jti={request.jwt_jti[:16]}... - likely duplicate login"
                )
                return JsonResponse(
                    {
                        "detail": "Your session has been invalidated. "
                        "You've logged in from another device. Please log in again.",
                        "code": "SESSION_INVALIDATED",
                    },
                    status=401
                )
        
        return view_func(request, *args, **kwargs)
    
    return wrapper

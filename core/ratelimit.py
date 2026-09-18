from datetime import timedelta

from django.utils import timezone

from .models import AuditLog


class RateLimitExceeded(Exception):
    """Raised by check_and_record when the caller is currently over the
    limit for the given action. Callers catch this and render their own
    "too many attempts" response — this module never touches HTTP."""


def client_ip(request):
    """Best-effort client IP for rate-limiting/audit purposes. Trusts the
    first hop of `X-Forwarded-For` — safe on Railway (or any deployment
    behind a reverse proxy that sets this header itself, overwriting
    whatever a client sent), but this is NOT safe to trust for a
    self-hosted deployment with no such trusted proxy in front of it,
    since a client can set that header to anything it wants directly.
    Falls back to `REMOTE_ADDR` when absent, which is unspoofable but
    would be the proxy's own IP behind a reverse proxy that doesn't
    forward it — see PRODUCTION.md / the security report for this
    limitation."""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def check_and_record(request, action, *, limit, window_seconds, identifier=""):
    """Fixed-window, per-IP rate limit backed by `AuditLog` — the same
    "the database is the source of truth" design
    messaging/services.py::_check_rate_limit already uses for its own
    per-sender message limit, deliberately not Django's cache framework:
    this project has no shared cache configured (LocMemCache, the
    default, is per-process), so a cache-based counter would let each
    gunicorn worker in a real multi-worker deployment enforce its own
    separate, smaller-than-intended limit — a DB row is visible to every
    worker immediately.

    Every call — allowed or not — is a real `AuditLog` row (action,
    `target_type="ip"`, `target_id=<ip>`, `metadata={"identifier": ...}`)
    doubling as the login/registration/verification-resend audit trail
    Section 21 asks for; `identifier` is the attempted username/email,
    recorded for audit only, never used to bypass the per-IP limit.

    Raises RateLimitExceeded (and does NOT record this call) once
    `limit` prior attempts already exist within the trailing
    `window_seconds` for this exact `action` + IP; records and allows
    otherwise. A request racing another request right at the boundary
    can, in the worst case, be let through slightly over `limit` — an
    accepted tradeoff for a best-effort abuse throttle, not a hard
    security boundary, the same way messaging's own limit works."""
    ip = client_ip(request)
    window_start = timezone.now() - timedelta(seconds=window_seconds)
    recent_count = AuditLog.objects.filter(
        action=action,
        target_type="ip",
        target_id=ip,
        created_at__gte=window_start,
    ).count()
    if recent_count >= limit:
        raise RateLimitExceeded()
    AuditLog.objects.create(
        action=action,
        target_type="ip",
        target_id=ip,
        metadata={"identifier": identifier},
    )

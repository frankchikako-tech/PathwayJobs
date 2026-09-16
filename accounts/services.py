from core.models import AuditLog

from .models import User


class AlreadySuspendedError(Exception):
    pass


class NotSuspendedError(Exception):
    pass


def suspend_user(user: User, actor, reason: str) -> User:
    """Reuses Django's own `is_active` rather than a new field — both DRF's
    TokenAuthentication and Django's session ModelBackend already reject an
    inactive user on their very next request, project-wide, with no
    additional per-view code. Historical rows (applications, evidence,
    experience records, audit history, etc.) are untouched: this only ever
    flips one boolean plus writes an audit entry."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("A reason is required to suspend an account.")
    if not user.is_active:
        raise AlreadySuspendedError("This account is already suspended.")

    user.is_active = False
    user.save(update_fields=["is_active"])

    AuditLog.objects.create(
        actor=actor,
        action="user.suspended",
        target_type="User",
        target_id=str(user.pk),
        metadata={"reason": reason},
    )
    return user


def reactivate_user(user: User, actor) -> User:
    if user.is_active:
        raise NotSuspendedError("This account is not currently suspended.")

    user.is_active = True
    user.save(update_fields=["is_active"])

    AuditLog.objects.create(
        actor=actor,
        action="user.reactivated",
        target_type="User",
        target_id=str(user.pk),
        metadata={},
    )
    return user

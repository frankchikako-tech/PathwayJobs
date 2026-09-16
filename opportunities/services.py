from django.utils import timezone

from core.models import AuditLog
from notifications.services import notify_opportunity_disabled, notify_opportunity_restored

from .models import Opportunity

Status = Opportunity.Status

# Explicit allow-list, same pattern as employers/services.py — anything not
# listed is rejected, and every real transition is audited.
ALLOWED_TRANSITIONS = {
    Status.DRAFT: {Status.PUBLISHED, Status.ARCHIVED},
    Status.PUBLISHED: {Status.PAUSED, Status.CLOSED},
    Status.PAUSED: {Status.PUBLISHED, Status.CLOSED},
    Status.CLOSED: {Status.ARCHIVED},
}

# One action->target-status mapping shared by both the web views and the
# API views, so "publish"/"pause"/"reopen"/"close"/"archive" mean exactly
# the same thing in both places.
ACTION_TARGET_STATUS = {
    "publish": Status.PUBLISHED,
    "pause": Status.PAUSED,
    "reopen": Status.PUBLISHED,
    "close": Status.CLOSED,
    "archive": Status.ARCHIVED,
}


class InvalidTransitionError(Exception):
    pass


class NotPublishableError(Exception):
    def __init__(self, missing_fields):
        self.missing_fields = missing_fields
        super().__init__("Opportunity is missing required fields for publishing.")


class EmployerNotEligibleError(Exception):
    """Raised when publishing would require an employer that
    Employer.can_post_opportunities() rejects (not verified, or
    suspended) — that method existed since Phase 2.1 but was never
    actually enforced at this, its intended call site, until Phase 3.4."""

    pass


def transition_opportunity_status(opportunity: Opportunity, new_status: str, actor) -> Opportunity:
    current = opportunity.status
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if new_status not in allowed:
        raise InvalidTransitionError(f"Cannot move opportunity from '{current}' to '{new_status}'.")

    if new_status == Status.PUBLISHED:
        if not opportunity.employer.can_post_opportunities():
            raise EmployerNotEligibleError(
                "Your company must be verified (and not suspended) before publishing opportunities."
            )
        if current == Status.DRAFT:
            missing = opportunity.missing_fields_for_publish()
            if missing:
                raise NotPublishableError(missing)

    opportunity.status = new_status
    update_fields = ["status", "updated_at"]

    if new_status == Status.PUBLISHED and not opportunity.published_at:
        opportunity.published_at = timezone.now()
        update_fields.append("published_at")
    if new_status == Status.CLOSED:
        opportunity.closed_at = timezone.now()
        update_fields.append("closed_at")

    opportunity.save(update_fields=update_fields)

    AuditLog.objects.create(
        actor=actor,
        action=f"opportunity.{new_status}",
        target_type="Opportunity",
        target_id=str(opportunity.pk),
        metadata={"from": current, "to": new_status},
    )

    if new_status == Status.PUBLISHED:
        # Imported here, not at module level, to avoid a real import
        # cycle: saved_searches.services -> opportunities.queries is a
        # one-way dependency this module doesn't otherwise need, and
        # importing it at module load time would make every opportunity
        # transition pay for saved_searches's own import graph even
        # though only PUBLISHED ever uses it.
        from saved_searches.services import evaluate_opportunity_saved_searches

        evaluate_opportunity_saved_searches(opportunity)

    return opportunity


class AlreadyDisabledError(Exception):
    pass


class NotDisabledError(Exception):
    pass


def disable_opportunity(opportunity: Opportunity, actor, reason: str) -> Opportunity:
    """Staff-only moderation action, orthogonal to `status` above (see the
    field's docstring in models.py). Excludes the opportunity from public
    discovery immediately (queries.published_queryset filters on this
    field) while leaving `status` and every historical application/
    assessment/experience record untouched."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("A reason is required to disable an opportunity.")
    if opportunity.is_disabled_by_staff:
        raise AlreadyDisabledError("This opportunity is already disabled.")

    opportunity.is_disabled_by_staff = True
    opportunity.disabled_at = timezone.now()
    opportunity.disabled_by = actor
    opportunity.save(update_fields=["is_disabled_by_staff", "disabled_at", "disabled_by"])

    AuditLog.objects.create(
        actor=actor,
        action="opportunity.disabled",
        target_type="Opportunity",
        target_id=str(opportunity.pk),
        metadata={"reason": reason},
    )
    notify_opportunity_disabled(opportunity)
    return opportunity


def restore_opportunity(opportunity: Opportunity, actor) -> Opportunity:
    if not opportunity.is_disabled_by_staff:
        raise NotDisabledError("This opportunity is not currently disabled.")

    opportunity.is_disabled_by_staff = False
    opportunity.disabled_at = None
    opportunity.disabled_by = None
    opportunity.save(update_fields=["is_disabled_by_staff", "disabled_at", "disabled_by"])

    AuditLog.objects.create(
        actor=actor,
        action="opportunity.restored",
        target_type="Opportunity",
        target_id=str(opportunity.pk),
        metadata={},
    )
    notify_opportunity_restored(opportunity)
    return opportunity

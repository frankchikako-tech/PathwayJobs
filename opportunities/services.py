from django.utils import timezone

from core.models import AuditLog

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


def transition_opportunity_status(opportunity: Opportunity, new_status: str, actor) -> Opportunity:
    current = opportunity.status
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if new_status not in allowed:
        raise InvalidTransitionError(f"Cannot move opportunity from '{current}' to '{new_status}'.")

    if new_status == Status.PUBLISHED and current == Status.DRAFT:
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
    return opportunity

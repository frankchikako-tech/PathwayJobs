"""Report creation, the staff review state machine, and the (deliberately
thin) bridge to existing platform moderation actions. Views stay thin —
every authorization decision, transition rule, duplicate check, audit
entry, and notification lives here. See ARCHITECTURE.md's "Moderation
Reports & Trust/Safety" for the full design rationale.
"""

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.services import AlreadySuspendedError, suspend_user
from core.models import AuditLog
from notifications.services import (
    notify_moderation_report_dismissed,
    notify_moderation_report_resolved,
)
from opportunities.services import AlreadyDisabledError, disable_opportunity

from . import queries
from .models import ModerationReport

Status = ModerationReport.Status
TargetType = ModerationReport.TargetType

MAX_DESCRIPTION_LENGTH = 2000

# OPEN can only ever move to UNDER_REVIEW; RESOLVED/DISMISSED/ESCALATED
# are all reachable only from UNDER_REVIEW, and none of the three has any
# further transition out of it in this phase — "avoid arbitrary status
# jumps," per the brief's own explicit instruction, and see Section 27's
# "no appeals system" for why ESCALATED is a deliberate dead end here
# rather than something a later phase's appeals workflow reopens.
ALLOWED_TRANSITIONS = {
    Status.OPEN: {Status.UNDER_REVIEW},
    Status.UNDER_REVIEW: {Status.RESOLVED, Status.DISMISSED, Status.ESCALATED},
}


class ModerationError(Exception):
    pass


class SelfReportError(ModerationError):
    pass


class TargetNotAccessibleError(ModerationError):
    pass


class ReportValidationError(ModerationError):
    pass


class DuplicateReportError(ModerationError):
    pass


class InvalidTransitionError(ModerationError):
    pass


class AlreadyClaimedError(ModerationError):
    pass


def _clean_description(description):
    description = (description or "").strip()
    if len(description) > MAX_DESCRIPTION_LENGTH:
        raise ReportValidationError(
            f"Description must be {MAX_DESCRIPTION_LENGTH} characters or fewer."
        )
    return description


def _create_report(*, reporter, target_type, target_field, target_obj, reason, description):
    if reason not in ModerationReport.Reason.values:
        raise ReportValidationError(f"Unknown reason '{reason}'.")
    description = _clean_description(description)

    lookup = {target_field: target_obj}
    already_active = ModerationReport.objects.filter(
        reporter=reporter, reason=reason, status__in=ModerationReport.ACTIVE_STATUSES, **lookup
    ).exists()
    if already_active:
        raise DuplicateReportError(
            "You already have an active report for this reason against this target."
        )

    try:
        with transaction.atomic():
            report = ModerationReport.objects.create(
                reporter=reporter,
                target_type=target_type,
                reason=reason,
                description=description,
                **lookup,
            )
            AuditLog.objects.create(
                actor=reporter,
                action="moderation_report.created",
                target_type="ModerationReport",
                target_id=str(report.pk),
                metadata={"target_type": target_type, "reason": reason},
            )
    except IntegrityError:
        raise DuplicateReportError(
            "You already have an active report for this reason against this target."
        ) from None
    return report


def create_opportunity_report(reporter, opportunity, reason, description=""):
    """Reportable only via `published_queryset()` — a staff-disabled or
    draft opportunity was never resolvable in the first place by the
    view/service calling this (see `queries.visible_opportunity_or_none`),
    so there is nothing extra to check here beyond ownership."""
    if opportunity.employer.owner_id == reporter.id:
        raise SelfReportError("You cannot report your own opportunity.")
    return _create_report(
        reporter=reporter,
        target_type=TargetType.OPPORTUNITY,
        target_field="opportunity",
        target_obj=opportunity,
        reason=reason,
        description=description,
    )


def create_user_report(reporter, target_user, reason, description=""):
    if target_user.id == reporter.id:
        raise SelfReportError("You cannot report your own account.")
    is_student = target_user.role == target_user.Role.STUDENT and queries.student_visible_to(
        target_user, reporter
    )
    is_employer = (
        target_user.role == target_user.Role.EMPLOYER
        and queries.employer_user_visible_to(target_user, reporter)
    )
    if not (is_student or is_employer):
        raise TargetNotAccessibleError("This account cannot be reported.")
    return _create_report(
        reporter=reporter,
        target_type=TargetType.USER,
        target_field="reported_user",
        target_obj=target_user,
        reason=reason,
        description=description,
    )


def create_application_report(reporter, application, reason, description=""):
    if not queries.application_visible_to(application, reporter):
        raise TargetNotAccessibleError("This application cannot be reported.")
    return _create_report(
        reporter=reporter,
        target_type=TargetType.APPLICATION,
        target_field="application",
        target_obj=application,
        reason=reason,
        description=description,
    )


def create_experience_report(reporter, participation, reason, description=""):
    if not queries.experience_participation_visible_to(participation, reporter):
        raise TargetNotAccessibleError("This experience participation cannot be reported.")
    return _create_report(
        reporter=reporter,
        target_type=TargetType.EXPERIENCE_PARTICIPATION,
        target_field="experience_participation",
        target_obj=participation,
        reason=reason,
        description=description,
    )


def create_message_report(reporter, message, reason, description=""):
    if not queries.message_visible_to(message, reporter):
        raise TargetNotAccessibleError("This message cannot be reported.")
    return _create_report(
        reporter=reporter,
        target_type=TargetType.MESSAGE,
        target_field="message",
        target_obj=message,
        reason=reason,
        description=description,
    )


def create_conversation_report(reporter, conversation, reason, description=""):
    if not queries.conversation_visible_to(conversation, reporter):
        raise TargetNotAccessibleError("This conversation cannot be reported.")
    return _create_report(
        reporter=reporter,
        target_type=TargetType.CONVERSATION,
        target_field="conversation",
        target_obj=conversation,
        reason=reason,
        description=description,
    )


# --- Staff review workflow ---


def claim_report(report, staff):
    """Self-claim only — this codebase has no staff-hierarchy/assignment
    concept anywhere else (`operations` actions are always self-scoped),
    so "Assign" (Section 13) is deliberately not built as a
    staff-to-staff reassignment feature; see ARCHITECTURE.md. Locks the
    row so two staff members claiming the same report at once can't both
    succeed (Section 32)."""
    with transaction.atomic():
        report = ModerationReport.objects.select_for_update().get(pk=report.pk)
        if report.status in (Status.RESOLVED, Status.DISMISSED):
            raise InvalidTransitionError("Cannot claim a report that is already closed.")
        if report.assigned_to_id not in (None, staff.id):
            raise AlreadyClaimedError("This report is already claimed by another staff member.")
        report.assigned_to = staff
        report.assigned_at = timezone.now()
        report.save(update_fields=["assigned_to", "assigned_at", "updated_at"])
    AuditLog.objects.create(
        actor=staff,
        action="moderation_report.claimed",
        target_type="ModerationReport",
        target_id=str(report.pk),
        metadata={},
    )
    return report


def start_review(report, staff):
    """OPEN -> UNDER_REVIEW. Auto-claims to `staff` if nobody has claimed
    it yet — starting review is itself a clear statement of "I'm handling
    this," so requiring a separate claim click first would just be
    friction. Refuses to start review on a report someone *else* already
    claimed."""
    with transaction.atomic():
        report = ModerationReport.objects.select_for_update().get(pk=report.pk)
        if Status.UNDER_REVIEW not in ALLOWED_TRANSITIONS.get(report.status, set()):
            raise InvalidTransitionError(
                f"Cannot start review on a report that is '{report.status}'."
            )
        if report.assigned_to_id not in (None, staff.id):
            raise AlreadyClaimedError("This report is already claimed by another staff member.")
        report.status = Status.UNDER_REVIEW
        update_fields = ["status", "updated_at"]
        if report.assigned_to_id is None:
            report.assigned_to = staff
            report.assigned_at = timezone.now()
            update_fields += ["assigned_to", "assigned_at"]
        report.save(update_fields=update_fields)
    AuditLog.objects.create(
        actor=staff,
        action="moderation_report.under_review",
        target_type="ModerationReport",
        target_id=str(report.pk),
        metadata={},
    )
    return report


def _require_reason(reason, action_label):
    reason = (reason or "").strip()
    if not reason:
        raise ReportValidationError(f"A reason is required to {action_label} a report.")
    return reason


def _terminal_transition(report, staff, new_status, reason, action_label, audit_action, notify_fn):
    reason = _require_reason(reason, action_label)
    with transaction.atomic():
        report = ModerationReport.objects.select_for_update().get(pk=report.pk)
        if new_status not in ALLOWED_TRANSITIONS.get(report.status, set()):
            raise InvalidTransitionError(
                f"Cannot {action_label} a report that is '{report.status}'."
            )
        report.status = new_status
        report.resolution_reason = reason
        update_fields = ["status", "resolution_reason", "updated_at"]
        if new_status in (Status.RESOLVED, Status.DISMISSED):
            report.resolved_at = timezone.now()
            report.resolved_by = staff
            update_fields += ["resolved_at", "resolved_by"]
        report.save(update_fields=update_fields)
    AuditLog.objects.create(
        actor=staff,
        action=audit_action,
        target_type="ModerationReport",
        target_id=str(report.pk),
        metadata={},
    )
    if notify_fn is not None and report.reporter_id is not None:
        notify_fn(report)
    return report


def resolve_report(report, staff, resolution_reason):
    return _terminal_transition(
        report,
        staff,
        Status.RESOLVED,
        resolution_reason,
        "resolve",
        "moderation_report.resolved",
        notify_moderation_report_resolved,
    )


def dismiss_report(report, staff, resolution_reason):
    return _terminal_transition(
        report,
        staff,
        Status.DISMISSED,
        resolution_reason,
        "dismiss",
        "moderation_report.dismissed",
        notify_moderation_report_dismissed,
    )


def escalate_report(report, staff, resolution_reason):
    """No reporter notification for escalation, deliberately — Section
    18 only asks for one on resolve/dismiss, and "still being looked at"
    isn't an outcome the reporter needs telling about."""
    return _terminal_transition(
        report,
        staff,
        Status.ESCALATED,
        resolution_reason,
        "escalate",
        "moderation_report.escalated",
        None,
    )


def add_internal_note(report, staff, note):
    note = (note or "").strip()
    if not note:
        raise ReportValidationError("A note cannot be empty.")
    stamp = timezone.now().strftime("%Y-%m-%d %H:%M")
    entry = f"[{stamp}] {staff.username}: {note}"
    report.internal_notes = f"{report.internal_notes}\n{entry}".strip()
    report.save(update_fields=["internal_notes", "updated_at"])
    # The note's own text is never written to AuditLog — it's already
    # durably stored on the report itself (staff-only); the audit trail
    # only needs to record *that* a note was added and by whom, not
    # duplicate potentially sensitive content a second place.
    AuditLog.objects.create(
        actor=staff,
        action="moderation_report.note_added",
        target_type="ModerationReport",
        target_id=str(report.pk),
        metadata={},
    )
    return report


# --- Bridging to existing platform moderation actions (Section 14) ---
# Deliberately thin: both of these just call the exact same service
# functions `operations` already uses for its own suspend/disable
# actions, plus one extra AuditLog entry linking the action back to the
# report that prompted it. Application/experience/message/conversation
# reports do NOT get a bespoke "resolve the right account to act on"
# button — see ARCHITECTURE.md for why that's a deliberate scope
# boundary, not an oversight: staff use the report detail page's links to
# the existing, already-built `operations` queues instead.


def suspend_reported_user(report, staff, reason):
    if report.target_type != TargetType.USER:
        raise ModerationError("This report is not a user report.")
    target = report.reported_user
    if target.id == staff.id:
        raise ModerationError("You cannot suspend your own account.")
    if target.role == target.Role.ADMIN:
        raise ModerationError("Admin accounts cannot be suspended through this action.")
    try:
        suspend_user(target, actor=staff, reason=reason)
    except AlreadySuspendedError as exc:
        raise ModerationError(str(exc)) from exc
    AuditLog.objects.create(
        actor=staff,
        action="moderation_report.action_taken",
        target_type="ModerationReport",
        target_id=str(report.pk),
        metadata={"action": "suspend_user", "target_user_id": target.pk},
    )
    return report


def disable_reported_opportunity(report, staff, reason):
    if report.target_type != TargetType.OPPORTUNITY:
        raise ModerationError("This report is not an opportunity report.")
    target = report.opportunity
    try:
        disable_opportunity(target, actor=staff, reason=reason)
    except AlreadyDisabledError as exc:
        raise ModerationError(str(exc)) from exc
    AuditLog.objects.create(
        actor=staff,
        action="moderation_report.action_taken",
        target_type="ModerationReport",
        target_id=str(report.pk),
        metadata={"action": "disable_opportunity", "target_opportunity_id": target.pk},
    )
    return report


def log_private_content_access(report, staff):
    """Every staff access to a reported message/conversation's content is
    auditable (Section 15) — called once per detail-page view for
    message/conversation-target reports, not just when staff take
    action."""
    if report.target_type not in (TargetType.MESSAGE, TargetType.CONVERSATION):
        return
    AuditLog.objects.create(
        actor=staff,
        action="moderation_report.private_content_viewed",
        target_type=report.target_type.title().replace("_", ""),
        target_id=str(report.target.pk),
        metadata={"report_id": report.pk},
    )

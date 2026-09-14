from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.models import AuditLog

from .models import Application

Status = Application.Status

# Explicit allow-list, same pattern as employers/services.py and
# opportunities/services.py. Notably: withdrawal is only reachable from
# APPLIED/UNDER_REVIEW, and OFFER only ever moves to HIRED — there is no
# "decline an offer" or "withdraw after shortlisted" transition in this
# phase. That's a real product gap (see ARCHITECTURE.md), not an oversight:
# the brief this was built against defines exactly these transitions and no
# others, so nothing beyond them is implemented.
ALLOWED_TRANSITIONS = {
    Status.APPLIED: {Status.UNDER_REVIEW, Status.REJECTED, Status.WITHDRAWN},
    Status.UNDER_REVIEW: {Status.SHORTLISTED, Status.REJECTED, Status.WITHDRAWN},
    Status.SHORTLISTED: {Status.INTERVIEW, Status.REJECTED},
    Status.INTERVIEW: {Status.OFFER, Status.REJECTED},
    Status.OFFER: {Status.HIRED},
}

# Employer-initiated pipeline actions. "withdraw" is deliberately not here —
# it's a separate, student-only action (see StudentApplicationWithdrawView),
# even though it shares the same underlying transition_application_status.
EMPLOYER_ACTION_TARGET_STATUS = {
    "review": Status.UNDER_REVIEW,
    "shortlist": Status.SHORTLISTED,
    "interview": Status.INTERVIEW,
    "offer": Status.OFFER,
    "hire": Status.HIRED,
    "reject": Status.REJECTED,
}


class InvalidTransitionError(Exception):
    pass


class AlreadyAppliedError(Exception):
    pass


class NotEligibleToApplyError(Exception):
    def __init__(self, reasons):
        self.reasons = reasons
        super().__init__("Not eligible to apply.")


def eligibility_reasons(opportunity, student):
    """Reasons `student` cannot apply to `opportunity` right now. Empty
    list means eligible. Deliberately does NOT check `openings` — per
    product decision, the number of openings is not an application-slot
    limit (see ARCHITECTURE.md)."""
    reasons = []
    if opportunity.status != opportunity.Status.PUBLISHED:
        reasons.append("This opportunity is not open for applications.")
    elif opportunity.is_expired:
        reasons.append("The application deadline has passed.")
    if student.role != student.Role.STUDENT:
        reasons.append("Only student accounts can apply.")
    return reasons


def _copy_profile_resume(profile_resume_field_file):
    """Returns a new, independent ContentFile with the same bytes — never
    a live reference to the profile's file. A profile resume changing (or
    being deleted) later must not alter what a past application actually
    submitted; this is what Section 18/33's "application history
    integrity" requirement means in practice."""
    profile_resume_field_file.open("rb")
    try:
        content = profile_resume_field_file.read()
    finally:
        profile_resume_field_file.close()
    filename = profile_resume_field_file.name.rsplit("/", 1)[-1]
    return ContentFile(content, name=filename)


@transaction.atomic
def create_application(opportunity, student, cover_letter, resume=None):
    """The UniqueConstraint on (opportunity, student) is the real guard
    against duplicate/race-condition applications — this function does not
    pre-check "does one already exist" and trust that alone, per the
    explicit requirement that duplicate prevention be enforced at the
    database level, not just the application level.

    If no resume is uploaded with this application but the student has one
    on their profile (students app, Phase 2.5), it's copied in — see
    _copy_profile_resume. `getattr` avoids a hard import of the students
    app; this module doesn't need to know that app exists, only that a
    `student_profile` reverse accessor might."""
    reasons = eligibility_reasons(opportunity, student)
    if reasons:
        raise NotEligibleToApplyError(reasons)

    if resume is None:
        profile = getattr(student, "student_profile", None)
        if profile is not None and profile.resume:
            resume = _copy_profile_resume(profile.resume)

    try:
        application = Application.objects.create(
            opportunity=opportunity,
            student=student,
            cover_letter=cover_letter,
            resume=resume,
        )
    except IntegrityError as exc:
        raise AlreadyAppliedError("You have already applied to this opportunity.") from exc

    AuditLog.objects.create(
        actor=student,
        action="application.applied",
        target_type="Application",
        target_id=str(application.pk),
        metadata={"opportunity_id": opportunity.pk},
    )
    return application


def transition_application_status(application, new_status, actor):
    current = application.status
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if new_status not in allowed:
        raise InvalidTransitionError(f"Cannot move application from '{current}' to '{new_status}'.")

    application.status = new_status
    update_fields = ["status", "updated_at"]
    if new_status == Status.WITHDRAWN:
        application.withdrawn_at = timezone.now()
        update_fields.append("withdrawn_at")
    application.save(update_fields=update_fields)

    AuditLog.objects.create(
        actor=actor,
        action=f"application.{new_status}",
        target_type="Application",
        target_id=str(application.pk),
        metadata={"from": current, "to": new_status},
    )
    return application

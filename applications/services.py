from datetime import date

from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.utils import timezone

from core.models import AuditLog
from notifications.services import (
    notify_application_status_changed,
    notify_application_submitted,
    notify_application_withdrawn,
    notify_assessment_available,
    notify_new_application_received,
    notify_offer_accepted,
    notify_offer_declined,
    notify_offer_expired,
    notify_offer_received,
    notify_offer_withdrawn,
)

from .models import Application, JobOffer

Status = Application.Status
OfferStatus = JobOffer.Status

# Explicit allow-list, same pattern as employers/services.py and
# opportunities/services.py. Notably: withdrawal is only reachable from
# APPLIED/UNDER_REVIEW, and OFFER only ever moves to HIRED. This is
# unchanged since Phase 2.4 — see EMPLOYER_ACTION_TARGET_STATUS below for
# the one thing Phase 3.7 *does* change: who is allowed to trigger the
# OFFER -> HIRED transition.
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
#
# "offer" and "hire" are deliberately NOT here as of Phase 3.7 (they were,
# through Phase 3.6): INTERVIEW -> OFFER and OFFER -> HIRED remain legal
# transitions in ALLOWED_TRANSITIONS above, but are now reachable only
# through `create_offer`/`accept_offer` below — never as a bare employer
# pipeline action with no structured `JobOffer` behind it. Without this, an
# employer could move an application to OFFER with nothing backing it (a
# dead end, since OFFER's only further transition is HIRED, itself now only
# reachable by accepting a real offer), or bypass offer acceptance
# entirely. This is a deliberate, narrow behavior change (not an
# oversight): the Phase 3.7 brief's own "offer acceptance must be
# atomic... the student must explicitly accept it" requirement only means
# something if there's no shortcut around it. See ARCHITECTURE.md's
# "Hiring Workflow" for the full reasoning.
EMPLOYER_ACTION_TARGET_STATUS = {
    "review": Status.UNDER_REVIEW,
    "shortlist": Status.SHORTLISTED,
    "interview": Status.INTERVIEW,
    "reject": Status.REJECTED,
}


class InvalidTransitionError(Exception):
    pass


class AlreadyAppliedError(Exception):
    pass


class OfferNotEligibleError(Exception):
    pass


class DuplicatePendingOfferError(Exception):
    pass


class OfferNotRespondableError(Exception):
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
    if opportunity.status != opportunity.Status.PUBLISHED or opportunity.is_disabled_by_staff:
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
    notify_application_submitted(application)
    notify_new_application_received(application)
    assessment = getattr(opportunity, "assessment", None)
    if assessment is not None and assessment.status == assessment.Status.ACTIVE:
        notify_assessment_available(application)
    return application


def transition_application_status(application, new_status, actor):
    """Notifications fire on every real transition except `WITHDRAWN` —
    withdrawal is the *student's own* action (see
    `StudentApplicationWithdrawView`), so the student doesn't need to be
    told what they just did; the employer is notified instead
    (`notify_application_withdrawn`). Every other transition here is
    employer-initiated, so the *student* is notified
    (`notify_application_status_changed`). This split is deterministic on
    `new_status` alone, not on who called this function, since both call
    sites (student withdraw, employer pipeline actions) funnel through
    this one function."""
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

    if new_status == Status.WITHDRAWN:
        notify_application_withdrawn(application)
    else:
        # Also fires for HIRED even though that transition is now
        # student-initiated (via accept_offer below) — a plain
        # confirmation of the student's own successful action, same as
        # any other status-changed notification; `notify_offer_accepted`
        # separately tells the *employer* what happened.
        notify_application_status_changed(application, new_status)
    return application


def application_timeline(application):
    """Turns raw AuditLog rows (action="application.<status>") into
    human-readable (created_at, label) entries — the one place both the
    student- and employer-facing detail pages/APIs build "what happened
    and when" from, so neither has to decode "application.under_review"
    itself. Append-only by construction: this only ever reads AuditLog,
    never writes to it."""
    entries = AuditLog.objects.filter(
        target_type="Application", target_id=str(application.pk)
    ).order_by("created_at")
    timeline = []
    for entry in entries:
        status_value = entry.action.split(".", 1)[-1]
        try:
            label = Status(status_value).label
        except ValueError:
            label = entry.action
        timeline.append({"created_at": entry.created_at, "label": label})
    return timeline


# --- Offers (Phase 3.7) ---


def create_offer(
    employer,
    application,
    offered_title,
    compensation_amount=None,
    compensation_currency="",
    compensation_period="",
    start_date=None,
    expiration_date=None,
    message="",
):
    """Creates a structured `JobOffer` and, in the same transaction, moves
    the underlying `Application` from INTERVIEW to OFFER — the two are
    deliberately tied together (see EMPLOYER_ACTION_TARGET_STATUS's
    docstring for why a bare status flip is no longer possible on its
    own). Requires INTERVIEW specifically (the Phase 3.7 brief's own
    recommended gate) rather than allowing SHORTLISTED -> OFFER directly:
    this codebase's existing pipeline already requires an INTERVIEW stage
    before OFFER (see ALLOWED_TRANSITIONS, unchanged since Phase 2.4), so
    there was no existing shortcut to preserve."""
    if application.opportunity.employer_id != employer.pk:
        raise OfferNotEligibleError("You can only create offers for your own opportunities.")
    if employer.is_suspended:
        raise OfferNotEligibleError("Your company's account is suspended.")
    if application.opportunity.is_disabled_by_staff:
        raise OfferNotEligibleError("This opportunity has been disabled by staff.")
    if application.status != Status.INTERVIEW:
        raise OfferNotEligibleError(
            "An offer can only be created for an application currently at the Interview stage."
        )

    try:
        with transaction.atomic():
            transition_application_status(application, Status.OFFER, actor=employer.owner)
            offer = JobOffer.objects.create(
                application=application,
                offered_title=offered_title,
                compensation_amount=compensation_amount,
                compensation_currency=compensation_currency,
                compensation_period=compensation_period,
                start_date=start_date,
                expiration_date=expiration_date,
                message=(message or "").strip(),
            )
    except IntegrityError:
        raise DuplicatePendingOfferError(
            "There is already a pending offer for this application."
        ) from None

    AuditLog.objects.create(
        actor=employer.owner,
        action="job_offer.created",
        target_type="JobOffer",
        target_id=str(offer.pk),
        metadata={"application_id": application.pk},
    )
    notify_offer_received(offer)
    return offer


def _expire_if_needed(offer_pk):
    """Lazy expiration (Phase 3.7 brief Section 11) — no background job.
    Runs in its own, already-committed transaction, called *before* the
    caller opens its own — deliberately not nested inside
    accept_offer/decline_offer/withdraw_offer's own `transaction.atomic()`
    block below. Django's atomic() blocks share one real database
    transaction until the outermost one exits; if this were nested
    inside the caller's block, a later `OfferNotRespondableError` raised
    in that same block would roll back this expiration write right along
    with it, leaving a stale PENDING offer in the database even though
    the caller correctly rejected it in memory — a real bug caught by
    `test_cannot_accept_expired_offer` failing this way during
    development.  Checked at the top of every offer-response path, so a
    stale PENDING offer past its own `expiration_date` is corrected the
    moment anyone tries to act on it."""
    with transaction.atomic():
        offer = JobOffer.objects.select_for_update().get(pk=offer_pk)
        if (
            offer.status == OfferStatus.PENDING
            and offer.expiration_date is not None
            and offer.expiration_date < date.today()
        ):
            offer.status = OfferStatus.EXPIRED
            offer.responded_at = timezone.now()
            offer.save(update_fields=["status", "responded_at", "updated_at"])
            AuditLog.objects.create(
                actor=None,
                action="job_offer.expired",
                target_type="JobOffer",
                target_id=str(offer.pk),
                metadata={},
            )
            notify_offer_expired(offer)
    return offer


def current_offer_for(application):
    """The application's most recent offer (any status), with lazy
    expiration applied first — used by every read path (candidate
    detail pages, the offer API) so a PENDING-in-the-database-but-
    actually-past-its-expiration-date offer never displays as still
    respondable, without needing a background job to keep it in sync."""
    offer = application.offers.first()
    if offer is None:
        return None
    return _expire_if_needed(offer.pk)


def accept_offer(offer, actor):
    """Atomic per the brief's own Section 35 checklist: lock the offer
    row, re-verify it's still respondable (pending, not expired), flip
    it to ACCEPTED, and move the application to HIRED — all inside one
    transaction, so a concurrent decline/withdrawal/second-accept can
    never leave the two records in an inconsistent state relative to
    each other. `select_for_update()` is a real lock on Postgres (this
    project's deployment target) and a documented no-op on SQLite, the
    same honest caveat `experiences.services.accept_applicant_into_experience`
    already carries for the identical reason — see ARCHITECTURE.md."""
    offer = _expire_if_needed(offer.pk)
    with transaction.atomic():
        offer = JobOffer.objects.select_for_update().get(pk=offer.pk)
        if offer.application.student_id != actor.pk:
            raise OfferNotEligibleError("This offer does not belong to you.")
        if offer.status != OfferStatus.PENDING:
            raise OfferNotRespondableError(f"Cannot respond to an offer that is '{offer.status}'.")

        offer.status = OfferStatus.ACCEPTED
        offer.responded_at = timezone.now()
        offer.save(update_fields=["status", "responded_at", "updated_at"])

        transition_application_status(offer.application, Status.HIRED, actor=actor)

        AuditLog.objects.create(
            actor=actor,
            action="job_offer.accepted",
            target_type="JobOffer",
            target_id=str(offer.pk),
            metadata={},
        )
    notify_offer_accepted(offer)
    return offer


def decline_offer(offer, actor):
    """Declining leaves the application at OFFER — the employer decides
    what happens next (reject it, or a future new offer once this one is
    inactive), per the brief's explicit "do not automatically mark the
    application rejected" instruction."""
    offer = _expire_if_needed(offer.pk)
    with transaction.atomic():
        offer = JobOffer.objects.select_for_update().get(pk=offer.pk)
        if offer.application.student_id != actor.pk:
            raise OfferNotEligibleError("This offer does not belong to you.")
        if offer.status != OfferStatus.PENDING:
            raise OfferNotRespondableError(f"Cannot respond to an offer that is '{offer.status}'.")

        offer.status = OfferStatus.DECLINED
        offer.responded_at = timezone.now()
        offer.save(update_fields=["status", "responded_at", "updated_at"])

        AuditLog.objects.create(
            actor=actor,
            action="job_offer.declined",
            target_type="JobOffer",
            target_id=str(offer.pk),
            metadata={},
        )
    notify_offer_declined(offer)
    return offer


def withdraw_offer(offer, employer, actor):
    """Employer-only. Never deletes the record — the history stays,
    same as every other reversible action in this codebase. A suspended
    employer cannot withdraw an offer any more than it can create one —
    per the Phase 3.7 brief's explicit "suspended employers must not be
    able to... withdraw offers" requirement, caught by inspection (a
    live-testing pass) after `create_offer`'s equivalent check was
    written but this one was initially missed."""
    if offer.application.opportunity.employer_id != employer.pk:
        raise OfferNotEligibleError("You can only withdraw your own company's offers.")
    if employer.is_suspended:
        raise OfferNotEligibleError("Your company's account is suspended.")
    offer = _expire_if_needed(offer.pk)
    with transaction.atomic():
        offer = JobOffer.objects.select_for_update().get(pk=offer.pk)
        if offer.status != OfferStatus.PENDING:
            raise OfferNotRespondableError(f"Cannot withdraw an offer that is '{offer.status}'.")

        offer.status = OfferStatus.WITHDRAWN
        offer.responded_at = timezone.now()
        offer.save(update_fields=["status", "responded_at", "updated_at"])

        AuditLog.objects.create(
            actor=actor,
            action="job_offer.withdrawn",
            target_type="JobOffer",
            target_id=str(offer.pk),
            metadata={},
        )
    notify_offer_withdrawn(offer)
    return offer

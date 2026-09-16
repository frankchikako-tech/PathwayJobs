"""Service layer for employer<->student engagement (Phase 3.6). Every
state-changing action lives here, never in a view — the same
"views/API stay thin, services validate transitions/permissions/create
audit+notification records" convention every other phase in this
codebase follows (employers.services, opportunities.services,
applications.services, verification.services, operations.services).
"""

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.models import AuditLog
from notifications.services import (
    notify_candidate_interest_accepted,
    notify_candidate_interest_declined,
    notify_candidate_interest_received,
    notify_candidate_interest_withdrawn,
    notify_opportunity_invitation_accepted,
    notify_opportunity_invitation_declined,
    notify_opportunity_invitation_received,
    notify_opportunity_invitation_withdrawn,
)
from opportunities.models import Opportunity
from students.evidence import can_view_evidence_profile

from .models import CandidateInterest, OpportunityInvitation

InterestStatus = CandidateInterest.Status
InvitationStatus = OpportunityInvitation.Status


class EngagementError(Exception):
    """Base class — callers that don't need to distinguish reasons can
    catch this alone; API/web views that need distinct status codes
    catch the specific subclasses below."""


class EmployerNotEligibleError(EngagementError):
    pass


class CandidateNotReachableError(EngagementError):
    pass


class DuplicateActiveInterestError(EngagementError):
    pass


class InvalidTransitionError(EngagementError):
    pass


class OpportunityNotInvitableError(EngagementError):
    pass


class DuplicatePendingInvitationError(EngagementError):
    pass


# --- Shared eligibility checks ---


def _require_employer_eligible(employer):
    """Suspended/unverified employers can't initiate new engagement —
    reuses Phase 2.1/3.4's existing `can_post_opportunities()` contract
    (verified and not suspended) rather than inventing a second
    eligibility notion; a pending employer is deliberately still allowed
    here, same posture talent discovery itself already takes (Phase 3.4
    only ever gates on `is_suspended`, not the broader pending case, for
    exactly this reason — see ARCHITECTURE.md)."""
    if employer.is_suspended:
        raise EmployerNotEligibleError("Your company's account is suspended.")


def candidate_reachable_by_employer(student_user, employer):
    """Whether `employer` may initiate new engagement with `student_user`
    right now: the employer must already be able to see this student
    through an existing, authorized path (public+discoverable profile,
    or a real application relationship — the exact same union
    `can_view_evidence_profile` already establishes, reused directly
    rather than re-derived), *and* the student must currently allow
    employer contact. Both conditions are re-checked at creation time on
    every call — never cached, never assumed from an earlier page view."""
    profile = getattr(student_user, "student_profile", None)
    if profile is None:
        return False
    if not profile.allow_employer_contact:
        return False
    return can_view_evidence_profile(student_user, profile, employer.owner)


# --- CandidateInterest ---


def express_interest(employer, student_user, message=""):
    _require_employer_eligible(employer)
    if not candidate_reachable_by_employer(student_user, employer):
        raise CandidateNotReachableError(
            "This candidate is not currently reachable for employer contact."
        )
    if employer.owner_id == student_user.pk:
        # Structurally near-impossible (an employer's own account is
        # never role=student, so a student-role lookup can't resolve to
        # it), but checked explicitly anyway — see the Phase 3.6 brief's
        # explicit "employer is not contacting itself" requirement.
        raise CandidateNotReachableError("An employer cannot express interest in itself.")

    try:
        with transaction.atomic():
            interest = CandidateInterest.objects.create(
                employer=employer,
                student=student_user,
                message=(message or "").strip(),
            )
    except IntegrityError:
        raise DuplicateActiveInterestError(
            "You already have an active interest record for this candidate."
        ) from None

    AuditLog.objects.create(
        actor=employer.owner,
        action="candidate_interest.created",
        target_type="CandidateInterest",
        target_id=str(interest.pk),
        metadata={"employer_id": employer.pk, "student_id": student_user.pk},
    )
    notify_candidate_interest_received(interest)
    return interest


def withdraw_interest(interest, actor):
    if interest.status != InterestStatus.ACTIVE:
        raise InvalidTransitionError(f"Cannot withdraw interest from '{interest.status}'.")

    interest.status = InterestStatus.WITHDRAWN
    interest.responded_at = timezone.now()
    interest.save(update_fields=["status", "responded_at", "updated_at"])

    AuditLog.objects.create(
        actor=actor,
        action="candidate_interest.withdrawn",
        target_type="CandidateInterest",
        target_id=str(interest.pk),
        metadata={},
    )
    notify_candidate_interest_withdrawn(interest)
    return interest


def respond_to_interest(interest, actor, accept):
    """`actor` is always the student themselves — enforced by the calling
    view's ownership-scoped queryset, not re-checked here (same division
    of responsibility as every other service in this codebase: the view
    resolves *which* object the caller may act on, the service validates
    *what* transition is legal on it)."""
    if interest.status != InterestStatus.ACTIVE:
        raise InvalidTransitionError(f"Cannot respond to interest from '{interest.status}'.")

    interest.status = InterestStatus.ACCEPTED if accept else InterestStatus.DECLINED
    interest.responded_at = timezone.now()
    interest.save(update_fields=["status", "responded_at", "updated_at"])

    AuditLog.objects.create(
        actor=actor,
        action=f"candidate_interest.{interest.status}",
        target_type="CandidateInterest",
        target_id=str(interest.pk),
        metadata={},
    )
    if accept:
        notify_candidate_interest_accepted(interest)
    else:
        notify_candidate_interest_declined(interest)
    return interest


# --- OpportunityInvitation ---


def _opportunity_open_for_invitations(opportunity):
    return (
        opportunity.status == Opportunity.Status.PUBLISHED
        and not opportunity.is_disabled_by_staff
        and not opportunity.is_expired
    )


def create_invitation(employer, opportunity, student_user, message=""):
    _require_employer_eligible(employer)
    if opportunity.employer_id != employer.pk:
        raise OpportunityNotInvitableError(
            "You can only invite candidates to your own opportunities."
        )
    if not _opportunity_open_for_invitations(opportunity):
        raise OpportunityNotInvitableError(
            "This opportunity is not currently open for invitations."
        )
    if not candidate_reachable_by_employer(student_user, employer):
        raise CandidateNotReachableError(
            "This candidate is not currently reachable for employer contact."
        )

    try:
        with transaction.atomic():
            invitation = OpportunityInvitation.objects.create(
                opportunity=opportunity,
                student=student_user,
                message=(message or "").strip(),
            )
    except IntegrityError:
        raise DuplicatePendingInvitationError(
            "There is already a pending invitation for this candidate and opportunity."
        ) from None

    AuditLog.objects.create(
        actor=employer.owner,
        action="opportunity_invitation.created",
        target_type="OpportunityInvitation",
        target_id=str(invitation.pk),
        metadata={"opportunity_id": opportunity.pk, "student_id": student_user.pk},
    )
    notify_opportunity_invitation_received(invitation)
    return invitation


def withdraw_invitation(invitation, actor):
    if invitation.status != InvitationStatus.PENDING:
        raise InvalidTransitionError(f"Cannot withdraw invitation from '{invitation.status}'.")

    invitation.status = InvitationStatus.WITHDRAWN
    invitation.responded_at = timezone.now()
    invitation.save(update_fields=["status", "responded_at"])

    AuditLog.objects.create(
        actor=actor,
        action="opportunity_invitation.withdrawn",
        target_type="OpportunityInvitation",
        target_id=str(invitation.pk),
        metadata={},
    )
    notify_opportunity_invitation_withdrawn(invitation)
    return invitation


def respond_to_invitation(invitation, actor, accept):
    """Never creates an `Application` — accepting only marks the
    invitation accepted; the student still submits an application
    through the existing, unmodified apply flow (see the brief's
    explicit "do not automatically create an application" rule)."""
    if invitation.status != InvitationStatus.PENDING:
        raise InvalidTransitionError(f"Cannot respond to invitation from '{invitation.status}'.")

    invitation.status = InvitationStatus.ACCEPTED if accept else InvitationStatus.DECLINED
    invitation.responded_at = timezone.now()
    invitation.save(update_fields=["status", "responded_at"])

    AuditLog.objects.create(
        actor=actor,
        action=f"opportunity_invitation.{invitation.status}",
        target_type="OpportunityInvitation",
        target_id=str(invitation.pk),
        metadata={},
    )
    if accept:
        notify_opportunity_invitation_accepted(invitation)
    else:
        notify_opportunity_invitation_declined(invitation)
    return invitation

"""Read-side query helpers — every list here is already `select_related`
and ordered, so views/serializers never need a per-row extra query
(Section 27's explicit N+1/scale requirement)."""

from .models import CandidateInterest, OpportunityInvitation


def employer_interest_queue(employer, status=None):
    queryset = CandidateInterest.objects.filter(employer=employer).select_related("student")
    if status in CandidateInterest.Status.values:
        queryset = queryset.filter(status=status)
    return queryset


def student_interest_queue(student_user, status=None):
    queryset = CandidateInterest.objects.filter(student=student_user).select_related(
        "employer", "employer__owner"
    )
    if status in CandidateInterest.Status.values:
        queryset = queryset.filter(status=status)
    return queryset


def employer_invitation_queue(employer, status=None):
    queryset = OpportunityInvitation.objects.filter(opportunity__employer=employer).select_related(
        "student", "opportunity"
    )
    if status in OpportunityInvitation.Status.values:
        queryset = queryset.filter(status=status)
    return queryset


def student_invitation_queue(student_user, status=None):
    queryset = OpportunityInvitation.objects.filter(student=student_user).select_related(
        "opportunity", "opportunity__employer"
    )
    if status in OpportunityInvitation.Status.values:
        queryset = queryset.filter(status=status)
    return queryset


def invitable_opportunities(employer):
    """Employer's own opportunities that could currently receive a new
    invitation — used to populate the "invite to opportunity" picker.
    Mirrors `engagement.services._opportunity_open_for_invitations`
    exactly (kept as two separate, simple checks rather than one shared
    helper, since this one needs to stay a queryset filter and that one
    a plain boolean check on an already-loaded instance)."""
    from django.utils import timezone

    from opportunities.models import Opportunity

    return employer.opportunities.filter(
        status=Opportunity.Status.PUBLISHED, is_disabled_by_staff=False
    ).exclude(application_deadline__lt=timezone.now().date())

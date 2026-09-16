"""Employer <-> student engagement (Phase 3.6): the controlled layer
between talent discovery/matching (Phase 2.6/3.2/3.5) and formal
hiring (Phase 2.4's Application). Two new models, deliberately separate
from each other and from everything that already exists:

- `CandidateInterest` — "I want to actively engage this candidate,"
  independent of any specific opportunity. Not a replacement for
  `students.SavedCandidate` ("I want to remember this candidate") —
  both are kept, since they represent genuinely different actions.
- `OpportunityInvitation` — "I want this specific student to apply to
  this specific opportunity." Never auto-creates an `Application` —
  acceptance only unlocks the existing apply flow, it doesn't bypass it.

Neither model belongs inside `students` or `employers`: like
`applications.Application` (a student<->employer relationship, not
owned by either side), these are relationship records between the two,
which is why this is its own small app rather than bolted onto either.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

from employers.models import Employer
from opportunities.models import Opportunity


class CandidateInterest(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        WITHDRAWN = "withdrawn", "Withdrawn"

    employer = models.ForeignKey(
        Employer, on_delete=models.CASCADE, related_name="candidate_interests"
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="employer_interests"
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    # The employer's own context for the student — never PathwayJobs-
    # generated, never required. Displayed to the student, never treated
    # as evidence of anything (see engagement/services.py).
    message = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # An employer can have at most one ACTIVE interest per
            # student at a time — the real duplicate guard, not just an
            # application-level pre-check (same partial-unique-constraint
            # pattern verification.EvidenceVerification established in
            # Phase 3.1). A withdrawn/responded interest doesn't block a
            # brand new one later.
            models.UniqueConstraint(
                fields=["employer", "student"],
                condition=Q(status="active"),
                name="unique_active_candidate_interest",
            )
        ]
        indexes = [
            models.Index(fields=["student", "status"]),
            models.Index(fields=["employer", "status"]),
        ]

    def __str__(self):
        return f"{self.employer.name} interested in {self.student.username} ({self.status})"


class OpportunityInvitation(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        WITHDRAWN = "withdrawn", "Withdrawn"

    # No separate `employer` FK — exactly like `applications.Application`,
    # ownership is always reached through `opportunity.employer`, never
    # duplicated onto this row.
    opportunity = models.ForeignKey(
        Opportunity, on_delete=models.CASCADE, related_name="invitations"
    )
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="opportunity_invitations"
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    message = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # At most one PENDING invitation per (opportunity, student) —
            # a declined/withdrawn one doesn't block a future re-invite.
            models.UniqueConstraint(
                fields=["opportunity", "student"],
                condition=Q(status="pending"),
                name="unique_pending_opportunity_invitation",
            )
        ]
        indexes = [
            models.Index(fields=["student", "status"]),
            models.Index(fields=["opportunity", "status"]),
        ]

    def __str__(self):
        return f"{self.student.username} invited to {self.opportunity.title} ({self.status})"

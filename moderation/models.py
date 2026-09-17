"""Moderation reports (Phase 3.10) — "Report -> Review -> Resolve." A
report always references exactly one supported, explicitly-typed target
— never a generic foreign key, never a client-suppliable arbitrary
object reference. See `moderation/services.py` for the only place a
report is ever created or transitioned, and ARCHITECTURE.md's
"Moderation Reports & Trust/Safety" for the full design rationale,
including why each target FK uses `on_delete=PROTECT` (none of the six
supported target models is ever actually deleted anywhere in this
codebase today, so PROTECT costs nothing while guaranteeing a report
never silently loses its evidence).
"""

from django.conf import settings
from django.db import models

from applications.models import Application
from experiences.models import ExperienceParticipation
from messaging.models import Conversation, Message
from opportunities.models import Opportunity

# The six explicit target fields, in the order they appear on the model
# below — used to build the "exactly one target" CheckConstraint and the
# per-target-type partial duplicate-report UniqueConstraints
# programmatically, so neither can silently drift out of sync with the
# model's own field list.
TARGET_FIELDS = [
    "opportunity",
    "reported_user",
    "application",
    "experience_participation",
    "message",
    "conversation",
]

# Plain string literals, not `ModerationReport.Status.*` — a nested
# `class Meta:` body does not see names from its enclosing class body
# (only function bodies nest that way in Python), so the values used
# inside `Meta.constraints` below have to be module-level or literal.
# These must stay in sync with `ModerationReport.Status`/`ACTIVE_STATUSES`
# by value, not by reference — both are plain, stable TextChoices string
# values that don't change.
_ACTIVE_STATUS_VALUES = ["open", "under_review", "escalated"]


def _exactly_one_target_check():
    branches = []
    for chosen in TARGET_FIELDS:
        conditions = {f"{chosen}__isnull": False}
        conditions.update({f"{field}__isnull": True for field in TARGET_FIELDS if field != chosen})
        branches.append(models.Q(**conditions))
    check = branches[0]
    for branch in branches[1:]:
        check |= branch
    return check


class ModerationReport(models.Model):
    class TargetType(models.TextChoices):
        OPPORTUNITY = "opportunity", "Opportunity"
        USER = "user", "User"
        APPLICATION = "application", "Application"
        EXPERIENCE_PARTICIPATION = "experience_participation", "Experience Participation"
        MESSAGE = "message", "Message"
        CONVERSATION = "conversation", "Conversation"

    class Reason(models.TextChoices):
        SPAM_SCAM = "spam_scam", "Spam or scam"
        FRAUD_DECEPTION = "fraud_deception", "Fraud or deception"
        HARASSMENT_ABUSE = "harassment_abuse", "Harassment or abuse"
        INAPPROPRIATE_CONTENT = "inappropriate_content", "Inappropriate content"
        IMPERSONATION = "impersonation", "Impersonation"
        MISLEADING_OPPORTUNITY = "misleading_opportunity", "Misleading opportunity"
        PRIVACY_CONCERN = "privacy_concern", "Privacy concern"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        UNDER_REVIEW = "under_review", "Under Review"
        RESOLVED = "resolved", "Resolved"
        DISMISSED = "dismissed", "Dismissed"
        ESCALATED = "escalated", "Escalated"

    # Statuses a report can still be "active" under — i.e. not yet a
    # terminal outcome. Used both for the duplicate-report guard below
    # and for the staff queue's default "unresolved first" ordering.
    ACTIVE_STATUSES = [Status.OPEN, Status.UNDER_REVIEW, Status.ESCALATED]

    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="moderation_reports_filed",
    )

    target_type = models.CharField(max_length=30, choices=TargetType.choices)
    # Exactly one of these six is ever set — enforced by the
    # CheckConstraint below, not just application code. `target_type`
    # itself is redundant with "which of the six is populated," but kept
    # as a real column since every queue filter/index needs a cheap,
    # single-column way to ask "what kind of report is this" without
    # inspecting six nullable FKs.
    opportunity = models.ForeignKey(
        Opportunity,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="moderation_reports",
    )
    reported_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="moderation_reports_received",
    )
    application = models.ForeignKey(
        Application,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="moderation_reports",
    )
    experience_participation = models.ForeignKey(
        ExperienceParticipation,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="moderation_reports",
    )
    message = models.ForeignKey(
        Message, null=True, blank=True, on_delete=models.PROTECT, related_name="moderation_reports"
    )
    conversation = models.ForeignKey(
        Conversation,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="moderation_reports",
    )

    reason = models.CharField(max_length=30, choices=Reason.choices)
    # Reporter-provided, optional. Validated (max 2000 chars, rejected if
    # whitespace-only when supplied) in services.py, not a DB max_length
    # — the same "validate in the service layer, not the column"
    # convention `CandidateInterest.message`/`JobOffer.message` already
    # established.
    description = models.TextField(blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)

    # Staff handling — all staff-only, never serialized to the reporter
    # (see moderation/serializers.py).
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="moderation_reports_assigned",
    )
    assigned_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="moderation_reports_resolved",
    )
    # The staff-authored reason for whatever the report's outcome was —
    # required by the service layer on resolve/dismiss/escalate, always
    # staff-only.
    resolution_reason = models.TextField(blank=True)
    # A free-form, staff-only running note — appended to, never shown to
    # the reporter, never required.
    internal_notes = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                check=_exactly_one_target_check(), name="moderation_report_exactly_one_target"
            ),
            # One active (open/under_review/escalated) report per
            # reporter+target+reason — six small partial constraints, one
            # per target field, rather than one composite constraint
            # across all six nullable columns at once: a plain composite
            # UniqueConstraint would never actually collide here, since
            # standard SQL treats NULL as never equal to NULL, and five
            # of the six target columns are always NULL on every row.
            # Scoping each constraint to `<field>__isnull=False` means
            # each row's one populated target column is compared against
            # only other rows where that same column is populated too —
            # the same partial-constraint technique this codebase's
            # other "at most one active X" rows already rely on.
            *[
                models.UniqueConstraint(
                    fields=["reporter", field, "reason"],
                    condition=models.Q(**{f"{field}__isnull": False})
                    & models.Q(status__in=_ACTIVE_STATUS_VALUES),
                    name=f"unique_active_report_reporter_{field}_reason",
                )
                for field in TARGET_FIELDS
            ],
        ]
        indexes = [
            models.Index(fields=["status", "-created_at"]),
            models.Index(fields=["target_type", "-created_at"]),
            models.Index(fields=["assigned_to", "status"]),
            models.Index(fields=["reporter", "-created_at"]),
        ]

    def __str__(self):
        return f"ModerationReport({self.pk}) {self.target_type}:{self.reason} [{self.status}]"

    @property
    def target(self):
        """The one populated target object, whichever of the six it is —
        used everywhere a caller needs "the thing this report is about"
        without re-checking `target_type` first."""
        for field in TARGET_FIELDS:
            value = getattr(self, f"{field}_id")
            if value is not None:
                return getattr(self, field)
        return None

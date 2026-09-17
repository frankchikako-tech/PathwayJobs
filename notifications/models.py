from django.conf import settings
from django.db import models


class Notification(models.Model):
    """A durable, informational record that something happened — never an
    AI recommendation, a message/chat, or a full activity log (see
    ARCHITECTURE.md's "Notifications" for the boundary). Title/message/url
    are plain, immutable strings computed once at creation time from
    real domain objects — never re-derived from a live join at render
    time — so a notification stays fully readable even if its underlying
    application/attempt/participation/evaluation/verification is later
    changed or (for the one deletable source, `Certification`) removed.
    This is a deliberate design choice, not an oversight: see
    `notifications/services.py` for where every title/message is built.
    """

    class NotificationType(models.TextChoices):
        # Student-facing.
        APPLICATION_SUBMITTED = "application_submitted", "Application submitted"
        APPLICATION_STATUS_CHANGED = "application_status_changed", "Application status changed"
        ASSESSMENT_AVAILABLE = "assessment_available", "Assessment available"
        ASSESSMENT_RESULT_AVAILABLE = "assessment_result_available", "Assessment result available"
        EXPERIENCE_APPLICATION_ACCEPTED = (
            "experience_application_accepted",
            "Accepted into experience",
        )
        EXPERIENCE_TASK_REVIEWED = "experience_task_reviewed", "Task reviewed"
        EXPERIENCE_COMPLETED = "experience_completed", "Experience completed"
        EXPERIENCE_CANCELLED = "experience_cancelled", "Experience cancelled"
        EMPLOYER_EVALUATION_SUBMITTED = "employer_evaluation_submitted", "Evaluation submitted"
        EVIDENCE_INDEPENDENTLY_VERIFIED = (
            "evidence_independently_verified",
            "Evidence independently verified",
        )
        EVIDENCE_VERIFICATION_REVOKED = "evidence_verification_revoked", "Verification revoked"
        # Employer-facing.
        NEW_APPLICATION = "new_application", "New application"
        APPLICATION_WITHDRAWN = "application_withdrawn", "Application withdrawn"
        ASSESSMENT_COMPLETED = "assessment_completed", "Assessment completed"
        EXPERIENCE_TASK_SUBMITTED = "experience_task_submitted", "Task submitted"
        # Account & moderation (Phase 3.4) — sent to the affected employer
        # only, never exposing internal staff moderation notes; see
        # operations/services.py for where these are triggered.
        EMPLOYER_ACCOUNT_SUSPENDED = "employer_account_suspended", "Company account suspended"
        EMPLOYER_ACCOUNT_REACTIVATED = "employer_account_reactivated", "Company account reactivated"
        OPPORTUNITY_DISABLED = "opportunity_disabled", "Opportunity disabled by staff"
        OPPORTUNITY_RESTORED = "opportunity_restored", "Opportunity restored"
        # Engagement (Phase 3.6) — student-facing.
        CANDIDATE_INTEREST_RECEIVED = "candidate_interest_received", "Employer interest received"
        CANDIDATE_INTEREST_WITHDRAWN = "candidate_interest_withdrawn", "Employer interest withdrawn"
        OPPORTUNITY_INVITATION_RECEIVED = (
            "opportunity_invitation_received",
            "Opportunity invitation received",
        )
        OPPORTUNITY_INVITATION_WITHDRAWN = (
            "opportunity_invitation_withdrawn",
            "Opportunity invitation withdrawn",
        )
        # Engagement (Phase 3.6) — employer-facing.
        CANDIDATE_INTEREST_ACCEPTED = "candidate_interest_accepted", "Candidate accepted interest"
        CANDIDATE_INTEREST_DECLINED = "candidate_interest_declined", "Candidate declined interest"
        OPPORTUNITY_INVITATION_ACCEPTED = (
            "opportunity_invitation_accepted",
            "Candidate accepted invitation",
        )
        OPPORTUNITY_INVITATION_DECLINED = (
            "opportunity_invitation_declined",
            "Candidate declined invitation",
        )
        # Hiring workflow (Phase 3.7) — student-facing.
        OFFER_RECEIVED = "offer_received", "Offer received"
        OFFER_WITHDRAWN = "offer_withdrawn", "Offer withdrawn"
        OFFER_EXPIRED = "offer_expired", "Offer expired"
        # Hiring workflow (Phase 3.7) — employer-facing.
        OFFER_ACCEPTED = "offer_accepted", "Offer accepted"
        OFFER_DECLINED = "offer_declined", "Offer declined"
        # Talent Alerts & Saved Searches (Phase 3.8).
        TALENT_SEARCH_MATCH = "talent_search_match", "New candidate matches your saved search"
        OPPORTUNITY_SEARCH_MATCH = (
            "opportunity_search_match",
            "New opportunity matches your saved search",
        )
        # Secure Recruitment Communication (Phase 3.9) — shared between
        # both roles, same as every other "either side can trigger this"
        # type below the engagement/hiring ones.
        MESSAGE_RECEIVED = "message_received", "New message received"
        # Moderation Reports & Trust/Safety (Phase 3.10) — reporter-facing
        # only; see moderation/services.py for why staff are deliberately
        # not notified of new reports (no existing precedent for a
        # broadcast-to-role notification in this codebase — staff already
        # discover new work by checking their queue, the same as every
        # other Phase 3.4 moderation queue).
        MODERATION_REPORT_RESOLVED = "moderation_report_resolved", "Your report was resolved"
        MODERATION_REPORT_DISMISSED = "moderation_report_dismissed", "Your report was reviewed"

    # Notification "categories" — coarser than NotificationType, used only
    # by NotificationPreference (below) to keep the opt-out surface small
    # (four switches, not fifteen) per the Phase 3.3 brief's explicit
    # "do not create 30+ switches" instruction.
    class Category(models.TextChoices):
        APPLICATIONS = "applications", "Applications"
        ASSESSMENTS = "assessments", "Assessments"
        EXPERIENCES = "experiences", "Experiences"
        EVALUATIONS_EVIDENCE = "evaluations_evidence", "Evaluations & evidence"
        ACCOUNT = "account", "Account & moderation"
        ENGAGEMENT = "engagement", "Employer engagement"
        SAVED_SEARCHES = "saved_searches", "Saved search alerts"
        # Named "messaging", not "messages" — this codebase already has a
        # `django.contrib.messages` (flash messages); a second thing named
        # "messages" would collide in template context and casual reading.
        MESSAGING = "messaging", "Direct messages"
        MODERATION = "moderation", "Moderation reports"

    CATEGORY_FOR_TYPE = {
        NotificationType.APPLICATION_SUBMITTED: Category.APPLICATIONS,
        NotificationType.APPLICATION_STATUS_CHANGED: Category.APPLICATIONS,
        NotificationType.NEW_APPLICATION: Category.APPLICATIONS,
        NotificationType.APPLICATION_WITHDRAWN: Category.APPLICATIONS,
        NotificationType.ASSESSMENT_AVAILABLE: Category.ASSESSMENTS,
        NotificationType.ASSESSMENT_RESULT_AVAILABLE: Category.ASSESSMENTS,
        NotificationType.ASSESSMENT_COMPLETED: Category.ASSESSMENTS,
        NotificationType.EXPERIENCE_APPLICATION_ACCEPTED: Category.EXPERIENCES,
        NotificationType.EXPERIENCE_TASK_REVIEWED: Category.EXPERIENCES,
        NotificationType.EXPERIENCE_COMPLETED: Category.EXPERIENCES,
        NotificationType.EXPERIENCE_CANCELLED: Category.EXPERIENCES,
        NotificationType.EXPERIENCE_TASK_SUBMITTED: Category.EXPERIENCES,
        NotificationType.EMPLOYER_EVALUATION_SUBMITTED: Category.EVALUATIONS_EVIDENCE,
        NotificationType.EVIDENCE_INDEPENDENTLY_VERIFIED: Category.EVALUATIONS_EVIDENCE,
        NotificationType.EVIDENCE_VERIFICATION_REVOKED: Category.EVALUATIONS_EVIDENCE,
        NotificationType.EMPLOYER_ACCOUNT_SUSPENDED: Category.ACCOUNT,
        NotificationType.EMPLOYER_ACCOUNT_REACTIVATED: Category.ACCOUNT,
        NotificationType.OPPORTUNITY_DISABLED: Category.ACCOUNT,
        NotificationType.OPPORTUNITY_RESTORED: Category.ACCOUNT,
        NotificationType.CANDIDATE_INTEREST_RECEIVED: Category.ENGAGEMENT,
        NotificationType.CANDIDATE_INTEREST_WITHDRAWN: Category.ENGAGEMENT,
        NotificationType.OPPORTUNITY_INVITATION_RECEIVED: Category.ENGAGEMENT,
        NotificationType.OPPORTUNITY_INVITATION_WITHDRAWN: Category.ENGAGEMENT,
        NotificationType.CANDIDATE_INTEREST_ACCEPTED: Category.ENGAGEMENT,
        NotificationType.CANDIDATE_INTEREST_DECLINED: Category.ENGAGEMENT,
        NotificationType.OPPORTUNITY_INVITATION_ACCEPTED: Category.ENGAGEMENT,
        NotificationType.OPPORTUNITY_INVITATION_DECLINED: Category.ENGAGEMENT,
        # Offer events are part of the applications category — they're a
        # structured extension of the existing application pipeline
        # (Phase 2.4), not a new kind of activity, so no new category or
        # preference field was added for them.
        NotificationType.OFFER_RECEIVED: Category.APPLICATIONS,
        NotificationType.OFFER_WITHDRAWN: Category.APPLICATIONS,
        NotificationType.OFFER_EXPIRED: Category.APPLICATIONS,
        NotificationType.OFFER_ACCEPTED: Category.APPLICATIONS,
        NotificationType.OFFER_DECLINED: Category.APPLICATIONS,
        NotificationType.TALENT_SEARCH_MATCH: Category.SAVED_SEARCHES,
        NotificationType.OPPORTUNITY_SEARCH_MATCH: Category.SAVED_SEARCHES,
        NotificationType.MESSAGE_RECEIVED: Category.MESSAGING,
        NotificationType.MODERATION_REPORT_RESOLVED: Category.MODERATION,
        NotificationType.MODERATION_REPORT_DISMISSED: Category.MODERATION,
    }

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    notification_type = models.CharField(max_length=40, choices=NotificationType.choices)

    title = models.CharField(max_length=200)
    message = models.CharField(max_length=500)
    # Always a same-origin, server-generated relative path built with
    # `django.urls.reverse()` at creation time — never accepted from a
    # client, never client-controlled in any way, which is what makes an
    # open redirect structurally impossible here rather than merely
    # validated against.
    url = models.CharField(max_length=300, blank=True)

    # Informational context, the same pattern as core.AuditLog's
    # target_type/target_id — never a live FK, so a notification never
    # depends on the source row still existing to remain displayable.
    target_type = models.CharField(max_length=100, blank=True)
    target_id = models.CharField(max_length=64, blank=True)

    # Who/what caused this, for potential future audit/display use —
    # deliberately never serialized to the recipient this phase (see
    # notifications/serializers.py), a conservative stance on actor
    # privacy per the Phase 3.3 brief's Section 23.
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )

    # The idempotency key: "application:42:submitted",
    # "application:42:status:shortlisted", etc. — always set by
    # notifications/services.py, never blank in practice. Combined with
    # `recipient` below, this is what makes a retried business operation
    # produce at most one notification, not a client-visible field.
    event_key = models.CharField(max_length=200)

    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # `-id` as an explicit tiebreaker: `created_at` alone is not a
        # reliable sort key when several rows share the same timestamp
        # (a real possibility under `bulk_create`, and not impossible
        # under normal creation either) — without a deterministic
        # secondary key, "newest first" ordering could vary between
        # identical requests. `id` is monotonically increasing by
        # insertion order, so it's a safe, cheap tiebreaker.
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["recipient", "event_key"], name="unique_recipient_event"
            )
        ]
        indexes = [
            # The notification-list query: "this recipient's rows, newest
            # first" — every list/unread-count/mark-all-read query in this
            # app filters on `recipient` and orders/filters on
            # `created_at`/`read_at`, so this is the one composite index
            # that query shape actually needs.
            models.Index(fields=["recipient", "-created_at"], name="notif_recipient_created_idx"),
            # A partial index over only unread rows — exactly the
            # "index a frequently-queried subset" case Postgres documents
            # partial indexes for for (see ARCHITECTURE.md), matching the
            # unread-count and unread-filtered-list query shape precisely
            # rather than indexing every row for a query that only ever
            # touches the unread subset.
            models.Index(
                fields=["recipient", "-created_at"],
                name="notif_recipient_unread_idx",
                condition=models.Q(read_at__isnull=True),
            ),
        ]

    def __str__(self):
        return f"{self.notification_type} -> {self.recipient_id}"

    @property
    def is_read(self):
        return self.read_at is not None


class NotificationPreference(models.Model):
    """One row per user, auto-created on first access
    (`get_or_create_preference`, mirroring `StudentProfile`'s own
    get-or-create pattern) — four boolean switches, not thirty, per the
    brief's explicit "keep it simple" instruction. All default `True`:
    essential transactional notifications must not silently disappear by
    default (Phase 3.3 brief, Section 24) — a user has to actively opt
    out of a category, nothing is off by default."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_preference"
    )
    applications_enabled = models.BooleanField(default=True)
    assessments_enabled = models.BooleanField(default=True)
    experiences_enabled = models.BooleanField(default=True)
    evaluations_evidence_enabled = models.BooleanField(default=True)
    account_enabled = models.BooleanField(default=True)
    engagement_enabled = models.BooleanField(default=True)
    saved_searches_enabled = models.BooleanField(default=True)
    messaging_enabled = models.BooleanField(default=True)
    moderation_enabled = models.BooleanField(default=True)

    CATEGORY_FIELD = {
        Notification.Category.APPLICATIONS: "applications_enabled",
        Notification.Category.ASSESSMENTS: "assessments_enabled",
        Notification.Category.EXPERIENCES: "experiences_enabled",
        Notification.Category.EVALUATIONS_EVIDENCE: "evaluations_evidence_enabled",
        Notification.Category.ACCOUNT: "account_enabled",
        Notification.Category.ENGAGEMENT: "engagement_enabled",
        Notification.Category.SAVED_SEARCHES: "saved_searches_enabled",
        Notification.Category.MESSAGING: "messaging_enabled",
        Notification.Category.MODERATION: "moderation_enabled",
    }

    def allows(self, category):
        return getattr(self, self.CATEGORY_FIELD[category])

    def __str__(self):
        return f"Notification preferences for {self.user_id}"

"""Bounded, database-aggregate query helpers for the staff dashboard and
moderation queues. Every dashboard metric is a single COUNT/aggregate
query — never `len(queryset)`, never a Python loop over all rows — so the
dashboard stays fast regardless of how many users/opportunities/
applications/notifications exist (see the Phase 3.4 brief's explicit
"extremely important" platform-health-query-requirements section).
"""

from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone

from accounts.models import User
from applications.models import Application
from core.models import AuditLog
from employers.models import Employer
from experiences.models import ExperienceParticipation
from moderation.models import ModerationReport
from notifications.models import Notification
from opportunities.models import Opportunity
from verification.models import EvidenceVerification

RECENT_WINDOWS = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}


def _since(window_key):
    return timezone.now() - RECENT_WINDOWS[window_key]


def platform_health():
    """One small, fixed number of aggregate queries — bounded regardless
    of table size. Each `.aggregate()` call is a single SQL query with
    multiple filtered COUNTs, not one query per number."""
    now_24h, now_7d, now_30d = _since("24h"), _since("7d"), _since("30d")

    user_counts = User.objects.aggregate(
        total=Count("id"),
        students=Count("id", filter=Q(role=User.Role.STUDENT)),
        employers=Count("id", filter=Q(role=User.Role.EMPLOYER)),
        admins=Count("id", filter=Q(role=User.Role.ADMIN)),
        suspended=Count("id", filter=Q(is_active=False)),
        new_last_7d=Count("id", filter=Q(date_joined__gte=now_7d)),
    )

    employer_counts = Employer.objects.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(verification_status=Employer.VerificationStatus.PENDING)),
        verified=Count("id", filter=Q(verification_status=Employer.VerificationStatus.VERIFIED)),
        rejected=Count("id", filter=Q(verification_status=Employer.VerificationStatus.REJECTED)),
        suspended=Count("id", filter=Q(verification_status=Employer.VerificationStatus.SUSPENDED)),
    )

    opportunity_counts = Opportunity.objects.aggregate(
        total=Count("id"),
        published=Count("id", filter=Q(status=Opportunity.Status.PUBLISHED)),
        disabled_by_staff=Count("id", filter=Q(is_disabled_by_staff=True)),
        new_last_30d=Count("id", filter=Q(created_at__gte=now_30d)),
    )

    application_counts = Application.objects.aggregate(
        total=Count("id"),
        new_last_7d=Count("id", filter=Q(submitted_at__gte=now_7d)),
    )

    experience_counts = ExperienceParticipation.objects.aggregate(
        total=Count("id"),
        in_progress=Count("id", filter=Q(status=ExperienceParticipation.Status.IN_PROGRESS)),
        completed=Count("id", filter=Q(status=ExperienceParticipation.Status.COMPLETED)),
    )

    verification_counts = EvidenceVerification.objects.aggregate(
        total=Count("id"),
        active=Count("id", filter=Q(revoked_at__isnull=True)),
        revoked=Count("id", filter=Q(revoked_at__isnull=False)),
        new_last_30d=Count("id", filter=Q(verified_at__gte=now_30d)),
    )

    notification_counts = Notification.objects.aggregate(
        total=Count("id"),
        unread=Count("id", filter=Q(read_at__isnull=True)),
        new_last_24h=Count("id", filter=Q(created_at__gte=now_24h)),
    )

    return {
        "users": user_counts,
        "employers": employer_counts,
        "opportunities": opportunity_counts,
        "applications": application_counts,
        "experience_participations": experience_counts,
        "evidence_verifications": verification_counts,
        "notifications": notification_counts,
        "generated_at": timezone.now(),
    }


def needs_attention_counts():
    """A small, fixed set of "who needs staff attention right now"
    numbers — each its own bounded COUNT, meant for a dashboard summary
    row rather than the full platform_health() breakdown above."""
    return {
        "employers_pending_verification": Employer.objects.filter(
            verification_status=Employer.VerificationStatus.PENDING
        ).count(),
        "employers_suspended": Employer.objects.filter(
            verification_status=Employer.VerificationStatus.SUSPENDED
        ).count(),
        "opportunities_disabled": Opportunity.objects.filter(is_disabled_by_staff=True).count(),
        "users_suspended": User.objects.filter(is_active=False).count(),
        "moderation_reports_open": ModerationReport.objects.filter(
            status__in=ModerationReport.ACTIVE_STATUSES
        ).count(),
    }


def employer_queue(status=None, search=""):
    queryset = Employer.objects.select_related("owner").order_by("-created_at")
    if status in Employer.VerificationStatus.values:
        queryset = queryset.filter(verification_status=status)
    search = (search or "").strip()
    if search:
        queryset = queryset.filter(Q(name__icontains=search) | Q(owner__email__icontains=search))
    return queryset


def opportunity_queue(disabled=None, status=None, search=""):
    queryset = (
        Opportunity.objects.select_related("employer")
        .annotate(application_count=Count("applications", distinct=True))
        .order_by("-created_at")
    )
    if disabled is not None:
        queryset = queryset.filter(is_disabled_by_staff=disabled)
    if status in Opportunity.Status.values:
        queryset = queryset.filter(status=status)
    search = (search or "").strip()
    if search:
        queryset = queryset.filter(Q(title__icontains=search) | Q(employer__name__icontains=search))
    return queryset


def user_queue(role=None, active=None, search=""):
    queryset = User.objects.all().order_by("-date_joined")
    if role in User.Role.values:
        queryset = queryset.filter(role=role)
    if active is not None:
        queryset = queryset.filter(is_active=active)
    search = (search or "").strip()
    if search:
        queryset = queryset.filter(Q(username__icontains=search) | Q(email__icontains=search))
    return queryset


def audit_log_queue(action="", actor_id=None, target_type=""):
    queryset = AuditLog.objects.select_related("actor").order_by("-created_at")
    action = (action or "").strip()
    if action:
        queryset = queryset.filter(action=action)
    if actor_id:
        queryset = queryset.filter(actor_id=actor_id)
    target_type = (target_type or "").strip()
    if target_type:
        queryset = queryset.filter(target_type=target_type)
    return queryset


def recent_verifications(limit=20):
    """Read-only operational visibility into Phase 3.1's existing
    verification system — never a second copy of it. Bounded to a small,
    fixed limit; this is a dashboard glance, not a full queue."""
    return EvidenceVerification.objects.select_related("verified_by", "revoked_by").order_by(
        "-verified_at"
    )[:limit]

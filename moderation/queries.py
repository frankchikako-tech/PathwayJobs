"""Read-side query helpers — target-visibility rules (who may even see a
given potential report target, reused rather than reinvented from each
target's own established access rule) plus the staff queue/reporter
queries. See services.py for where these are actually enforced during
report creation."""

from django.db.models import Q

from applications.models import Application
from messaging.queries import conversation_queryset_for_user
from opportunities.queries import published_queryset
from students.evidence import can_view_evidence_profile

from .models import ModerationReport

_SELECT_RELATED = (
    "reporter",
    "assigned_to",
    "resolved_by",
    "opportunity",
    "opportunity__employer",
    "reported_user",
    "application",
    "application__student",
    "application__opportunity",
    "application__opportunity__employer",
    "experience_participation",
    "experience_participation__student",
    "experience_participation__opportunity",
    "experience_participation__opportunity__employer",
    "message",
    "message__sender",
    "message__conversation",
    "conversation",
    "conversation__student",
    "conversation__employer",
)


# --- Target visibility (can this reporter even see/reach this target) ---


def visible_opportunity_or_none(pk):
    """Only a published, non-staff-disabled opportunity is reportable —
    exactly `published_queryset()`, the same base every public discovery
    page already uses, so a staff-hidden opportunity is not exposed just
    because a report endpoint exists (Section 7)."""
    return published_queryset().filter(pk=pk).first()


def student_visible_to(target_user, viewer):
    """Reuses the exact three-path union (`owner`/`public`/
    `employer-via-application`) Phase 3.0 already established for the
    Evidence Profile, rather than inventing a fourth visibility rule."""
    profile = getattr(target_user, "student_profile", None)
    if profile is None:
        return False
    return can_view_evidence_profile(target_user, profile, viewer)


def employer_user_visible_to(target_user, viewer):
    """An employer owner account is reportable when the viewer has a real
    relationship with that employer — an application to one of their
    opportunities — or when the employer has at least one publicly
    discoverable opportunity, the same "actual platform relationship or
    legitimate visibility path" standard Section 7 asks for."""
    employer = getattr(target_user, "employer_profile", None)
    if employer is None:
        return False
    if Application.objects.filter(student=viewer, opportunity__employer=employer).exists():
        return True
    return published_queryset().filter(employer=employer).exists()


def application_visible_to(application, viewer):
    return (
        application.student_id == viewer.id
        or application.opportunity.employer.owner_id == viewer.id
    )


def experience_participation_visible_to(participation, viewer):
    return (
        participation.student_id == viewer.id
        or participation.opportunity.employer.owner_id == viewer.id
    )


def conversation_visible_to(conversation, viewer):
    return conversation_queryset_for_user(viewer).filter(pk=conversation.pk).exists()


def message_visible_to(message, viewer):
    return conversation_visible_to(message.conversation, viewer)


# --- Staff queue ---


def report_detail_queryset():
    """Unlike `report_queue()`, never filters by status — a report
    detail page must be reachable regardless of outcome (staff reviewing
    history), so this is a separate function rather than a magic
    "give me every status" flag on the queue query."""
    return ModerationReport.objects.select_related(*_SELECT_RELATED)


def report_queue(
    status=None, target_type=None, reason=None, assigned_to_id=None, reporter_id=None, search=""
):
    """Bounded, filterable staff queue. `search` matches only the
    reporter's username/email — never message/description free-text
    search, which would turn this into an unbounded content-search
    surface over private report descriptions (Section 11's "do not
    overbuild search" instruction, applied conservatively). No explicit
    `status` filter defaults to "unresolved first" (Section 10) — RESOLVED/
    DISMISSED reports are excluded unless a caller explicitly asks for
    them, including asking for `status=resolved` specifically."""
    queryset = ModerationReport.objects.select_related(*_SELECT_RELATED).order_by("-created_at")
    if status in ModerationReport.Status.values:
        queryset = queryset.filter(status=status)
    else:
        queryset = queryset.exclude(
            status__in=[ModerationReport.Status.RESOLVED, ModerationReport.Status.DISMISSED]
        )
    if target_type in ModerationReport.TargetType.values:
        queryset = queryset.filter(target_type=target_type)
    if reason in ModerationReport.Reason.values:
        queryset = queryset.filter(reason=reason)
    if assigned_to_id:
        queryset = queryset.filter(assigned_to_id=assigned_to_id)
    if reporter_id:
        queryset = queryset.filter(reporter_id=reporter_id)
    search = (search or "").strip()
    if search:
        queryset = queryset.filter(
            Q(reporter__username__icontains=search) | Q(reporter__email__icontains=search)
        )
    return queryset


def reports_for_reporter(user):
    return ModerationReport.objects.filter(reporter=user).select_related(*_SELECT_RELATED)


def bounded_message_context(message, before=2, after=2):
    """The reported message plus a small, fixed number of messages
    immediately before/after it in the *same* conversation — never the
    full history, and never a client-controllable window (Section 9).
    Ordered by primary key, not `created_at`, since insertion order is
    fully deterministic and immune to same-second timestamp ties that a
    strict `created_at` comparison could miss or double count."""
    conversation = message.conversation
    earlier = list(
        conversation.messages.filter(pk__lt=message.pk)
        .order_by("-pk")
        .select_related("sender")[:before]
    )
    later = list(
        conversation.messages.filter(pk__gt=message.pk)
        .order_by("pk")
        .select_related("sender")[:after]
    )
    return list(reversed(earlier)) + [message] + later


CONVERSATION_CONTEXT_WINDOW = 5


def bounded_conversation_context(conversation, limit=CONVERSATION_CONTEXT_WINDOW):
    """The mirror of `bounded_message_context` for a conversation-level
    report — only the most recent `limit` messages, never the full
    thread."""
    return list(
        reversed(list(conversation.messages.select_related("sender").order_by("-pk")[:limit]))
    )

"""Conversation creation, message sending, and lifecycle enforcement —
the one place authorization for "can this user talk to that user about
this application/experience" is decided, so it's never duplicated across
the API views, the web views, and a serializer. See queries.py for the
read-side ownership queryset every detail/message endpoint resolves
through, and ARCHITECTURE.md's "Secure Recruitment Communication" for
the full design rationale.
"""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from applications.models import Application
from core.models import AuditLog
from experiences.models import ExperienceParticipation
from notifications.services import notify_message_received

from .models import Conversation, Message

MAX_MESSAGE_LENGTH = 4000
# A modest, database-only throttle (Phase 3.9 brief, Section 29) — no
# Redis, no sophisticated anti-spam engine, just a bound on how many
# messages one sender can create in a short rolling window, backed
# directly by Message's own (sender, -created_at) index.
RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_MAX_MESSAGES = 20


class ConversationNotAllowedError(Exception):
    pass


class MessageNotAllowedError(Exception):
    pass


class MessageValidationError(Exception):
    pass


class RateLimitExceededError(Exception):
    pass


def _employer_of(user):
    return getattr(user, "employer_profile", None)


def _get_or_create_conversation(*, student, employer, context_type, actor, **context_kwargs):
    """`context_kwargs` is exactly one of `application=...` or
    `experience_participation=...`. The relevant OneToOneField's own
    unique index is the real duplicate guard (Section 7) — this still
    tries a plain `.get()` first (the common case, no exception-driven
    control flow on every open), and only falls back to catching
    `IntegrityError` for the genuine concurrent-double-click race, the
    same pattern `applications.services.create_application` already
    established for its own unique constraint."""
    try:
        return Conversation.objects.get(**context_kwargs)
    except Conversation.DoesNotExist:
        pass
    try:
        with transaction.atomic():
            conversation = Conversation.objects.create(
                student=student,
                employer=employer,
                context_type=context_type,
                **context_kwargs,
            )
            AuditLog.objects.create(
                actor=actor,
                action="conversation.created",
                target_type="Conversation",
                target_id=str(conversation.pk),
                metadata={"context_type": context_type},
            )
    except IntegrityError:
        conversation = Conversation.objects.get(**context_kwargs)
    return conversation


def get_or_create_application_conversation(user, application):
    """Allowed only for the applying student or the employer who owns
    the application's opportunity — re-checked here even though every
    call site also resolves `application` through an already-owned
    queryset first, the same defense-in-depth posture
    `applications.services.create_offer` already applies to its own
    inputs. An offer never gets its own conversation — see
    ARCHITECTURE.md for why the application conversation already covers
    it, since `JobOffer` is a child of `Application`, not a separate
    relationship."""
    employer = _employer_of(user)
    is_student = user.id == application.student_id
    is_employer = employer is not None and application.opportunity.employer_id == employer.pk
    if not (is_student or is_employer):
        raise ConversationNotAllowedError("You do not have access to this application.")
    return _get_or_create_conversation(
        student=application.student,
        employer=application.opportunity.employer,
        context_type=Conversation.ContextType.APPLICATION,
        actor=user,
        application=application,
    )


def get_or_create_experience_conversation(user, participation):
    """Deliberately separate from the application conversation for the
    same application (Section 33/35) — a student's day-to-day experience
    communication is scoped to that specific participation, never merged
    into the earlier application-stage conversation just because the
    same two users are involved."""
    employer = _employer_of(user)
    is_student = user.id == participation.student_id
    is_employer = employer is not None and participation.opportunity.employer_id == employer.pk
    if not (is_student or is_employer):
        raise ConversationNotAllowedError("You do not have access to this experience.")
    return _get_or_create_conversation(
        student=participation.student,
        employer=participation.opportunity.employer,
        context_type=Conversation.ContextType.EXPERIENCE,
        actor=user,
        experience_participation=participation,
    )


def can_send_new_messages(conversation):
    """Historical messages always remain readable regardless of this —
    it only governs whether a *new* message may be added (Section 15).
    A suspended employer or a staff-disabled opportunity blocks new
    messages on both sides (reusing Phase 3.4's existing moderation
    flags, never a second suspension mechanism); a genuinely-suspended
    (is_active=False) student cannot authenticate at all, so no separate
    student-suspension check is needed here — the same reasoning
    `applications/services.py` already relies on for its own actions.
    Beyond moderation, only the lifecycle end-states that mean "this
    relationship did not go anywhere" close new messages —
    REJECTED/WITHDRAWN applications, WITHDRAWN/CANCELLED experience
    participations. Every other state, including HIRED, OFFER, and
    COMPLETED, stays open, per the brief's own explicit "do not
    automatically destroy access to communication" instruction."""
    if conversation.employer.is_suspended:
        return False
    if conversation.context_type == Conversation.ContextType.APPLICATION:
        application = conversation.application
        if application.opportunity.is_disabled_by_staff:
            return False
        return application.status not in (Application.Status.REJECTED, Application.Status.WITHDRAWN)
    participation = conversation.experience_participation
    if participation.opportunity.is_disabled_by_staff:
        return False
    return participation.status not in (
        ExperienceParticipation.Status.WITHDRAWN,
        ExperienceParticipation.Status.CANCELLED,
    )


def _check_rate_limit(sender):
    window_start = timezone.now() - timedelta(seconds=RATE_LIMIT_WINDOW_SECONDS)
    recent_count = Message.objects.filter(sender=sender, created_at__gte=window_start).count()
    if recent_count >= RATE_LIMIT_MAX_MESSAGES:
        raise RateLimitExceededError(
            "You're sending messages too quickly. Please wait a moment and try again."
        )


def send_message(conversation, sender, body):
    """The one authoritative message-creation path (Section 25/56) —
    every notification for a new message is created from here, never
    separately by the API view, the web view, or a signal. Sending also
    marks the *sender's own* side of the conversation read as of this
    message's timestamp — you have obviously seen everything up to the
    message you just sent, which is what keeps unread-state a single
    `created_at > my_last_read_at` comparison everywhere else in this
    app (see Conversation's own docstring)."""
    is_student_sender = sender.id == conversation.student_id
    employer = _employer_of(sender)
    is_employer_sender = employer is not None and employer.pk == conversation.employer_id
    if not (is_student_sender or is_employer_sender):
        raise MessageNotAllowedError("You are not a participant in this conversation.")

    body = (body or "").strip()
    if not body:
        raise MessageValidationError("Message cannot be empty.")
    if len(body) > MAX_MESSAGE_LENGTH:
        raise MessageValidationError(f"Message is too long (max {MAX_MESSAGE_LENGTH} characters).")

    if not can_send_new_messages(conversation):
        raise MessageNotAllowedError("This conversation is no longer open for new messages.")

    _check_rate_limit(sender)

    with transaction.atomic():
        # Locks the conversation row for the rest of this transaction
        # *before* the message is created — not just before the cache
        # update — so two participants sending at the same instant are
        # fully serialized rather than merely non-corrupting. Real
        # concurrent-request testing against PostgreSQL (this project's
        # deployment target; see ARCHITECTURE.md's "select_for_update()
        # is a documented no-op on SQLite" caveat, the same one
        # `accept_applicant_into_experience`/`accept_offer` already
        # carry) found that locking only around the cache write — the
        # first version of this function — still let two senders each
        # read the pre-update `conversation` row, create their own
        # `Message` independently, and then race to overwrite the
        # denormalized `last_message_*` cache with whichever commit won,
        # regardless of which message was actually newer: the message
        # table itself stayed correct (no lost/duplicated rows), but the
        # conversation list's "last message" preview could end up
        # showing a stale, earlier message. Locking before creation
        # instead forces the second sender's whole critical section —
        # message creation, timestamp assignment, and the cache update —
        # to wait for the first's commit, so `created_at` values (and
        # therefore the cache) come out in true commit order every time.
        conversation = Conversation.objects.select_for_update().get(pk=conversation.pk)
        message = Message.objects.create(conversation=conversation, sender=sender, body=body)
        update_fields = [
            "last_message_at",
            "last_message_preview",
            "last_message_sender",
            "updated_at",
        ]
        conversation.last_message_at = message.created_at
        conversation.last_message_preview = body[:200]
        conversation.last_message_sender = sender
        if is_student_sender:
            conversation.student_last_read_at = message.created_at
            update_fields.append("student_last_read_at")
        else:
            conversation.employer_last_read_at = message.created_at
            update_fields.append("employer_last_read_at")
        conversation.save(update_fields=update_fields)

    notify_message_received(message)
    return message


def mark_conversation_read(conversation, user):
    """Explicit action — never inferred from a GET as a side effect on
    the API (see views.py's dedicated `.../read/` endpoint); the web
    conversation-detail page does call this on open, matching
    `notifications`'s own "opening a notification marks it read"
    precedent (`NotificationOpenView`).

    Clears any `unread_count` the caller's queryset may have annotated
    onto this instance before the read marker moved — without this, a
    caller that re-serializes the same `conversation` object afterward
    (see `ConversationMarkReadAPIView`) would show the stale,
    pre-mark-read count, since `queries.unread_count_for` otherwise
    trusts a present annotation over recomputing."""
    now = timezone.now()
    if user.id == conversation.student_id:
        conversation.student_last_read_at = now
        conversation.save(update_fields=["student_last_read_at"])
    else:
        employer = _employer_of(user)
        if employer is not None and employer.pk == conversation.employer_id:
            conversation.employer_last_read_at = now
            conversation.save(update_fields=["employer_last_read_at"])
    if hasattr(conversation, "unread_count"):
        conversation.unread_count = None
    return conversation

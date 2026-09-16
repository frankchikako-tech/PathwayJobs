"""Read-side query helpers — bounded, N+1-safe, and the one place both
the API and the web views resolve "this user's conversations" from, the
same split `notifications/queries.py` already established for its own
app."""

from django.db.models import Count, F, Q

from accounts.models import User

from .models import Conversation

_SELECT_RELATED = (
    "student",
    "employer",
    "application__opportunity",
    "experience_participation__opportunity",
)


def conversations_for_student(student):
    """Newest-activity-first, with a bounded per-row `unread_count`
    annotation — one query for however many conversations exist, never
    one query per row. When `student_last_read_at` is still null (the
    conversation has never been opened), every message counts as unread;
    otherwise only messages newer than the last read timestamp do — see
    Conversation's own docstring for why sending a message also counts as
    reading one, which is what keeps this a single, simple comparison."""
    return (
        Conversation.objects.filter(student=student)
        .select_related(*_SELECT_RELATED)
        .annotate(
            unread_count=Count(
                "messages",
                filter=(
                    Q(student_last_read_at__isnull=True)
                    | Q(messages__created_at__gt=F("student_last_read_at"))
                ),
            )
        )
        .order_by("-last_message_at", "-created_at")
    )


def conversations_for_employer(employer):
    return (
        Conversation.objects.filter(employer=employer)
        .select_related(*_SELECT_RELATED)
        .annotate(
            unread_count=Count(
                "messages",
                filter=(
                    Q(employer_last_read_at__isnull=True)
                    | Q(messages__created_at__gt=F("employer_last_read_at"))
                ),
            )
        )
        .order_by("-last_message_at", "-created_at")
    )


def conversations_for(user):
    """Resolves the right, `unread_count`-annotated queryset for
    whichever role `user` actually has — the one entry point every
    endpoint (list, detail, messages, read — API and web alike) resolves
    ownership through, so "which side of Conversation does this viewer
    sit on" is decided in exactly one place, and `unread_count` is always
    available on the object regardless of which endpoint fetched it. A
    user who is neither a student nor has an employer profile (e.g.
    staff) falls through to `conversations_for_student`, which simply
    matches no rows for them — this phase does not give staff a
    conversation-viewing path; see ARCHITECTURE.md's "Secure Recruitment
    Communication" for why that's a deliberate scope boundary, not an
    oversight."""
    employer = getattr(user, "employer_profile", None)
    if employer is not None:
        return conversations_for_employer(employer)
    return conversations_for_student(user)


# `conversation_queryset_for_user` is the same resolution, named for its
# use as a single-object ownership queryset
# (`get_object_or_404(conversation_queryset_for_user(user), pk=pk)`) —
# kept as a distinct, self-documenting name at each of those call sites
# rather than forcing every one of them to read as a list operation.
conversation_queryset_for_user = conversations_for


def messages_for_conversation(conversation):
    """Newest-first, matching `Message.Meta.ordering` — see
    `services.py`'s pagination note for why the API pages backwards from
    "most recent" while a web page re-reverses one fetched page into
    chronological order before rendering."""
    return conversation.messages.select_related("sender")


def unread_count_for(conversation, viewer):
    """The per-conversation unread count, correct regardless of whether
    `conversation` came from the annotated `conversations_for_*`
    queryset (list/detail/read endpoints — the annotation is reused, no
    extra query) or a bare `Conversation` instance handed back directly
    by `services.get_or_create_*_conversation` (the "open or create"
    endpoints, which never route through that queryset) — falls back to
    one direct, single-conversation query in the latter case. Used by
    `ConversationSerializer` so this can never silently go missing from
    a response the way a plain `IntegerField(read_only=True)` sourced
    from a sometimes-missing annotation would (a real gap caught during
    this phase's own live HTTP validation — see ARCHITECTURE.md)."""
    cached = getattr(conversation, "unread_count", None)
    if cached is not None:
        return cached
    if viewer.id == conversation.student_id:
        last_read = conversation.student_last_read_at
    else:
        last_read = conversation.employer_last_read_at
    queryset = conversation.messages.all()
    if last_read is not None:
        queryset = queryset.filter(created_at__gt=last_read)
    return queryset.count()


def unread_conversation_count_for_student(student):
    """The cheap nav/dashboard-badge form: "how many conversations have
    unread activity," not "how many messages total" — a single query
    against `Conversation` alone, no join to `Message` needed at all,
    since `last_message_at` is already denormalized onto the row."""
    return (
        Conversation.objects.filter(student=student, last_message_at__isnull=False)
        .filter(
            Q(student_last_read_at__isnull=True) | Q(last_message_at__gt=F("student_last_read_at"))
        )
        .count()
    )


def unread_conversation_count_for_employer(employer):
    return (
        Conversation.objects.filter(employer=employer, last_message_at__isnull=False)
        .filter(
            Q(employer_last_read_at__isnull=True)
            | Q(last_message_at__gt=F("employer_last_read_at"))
        )
        .count()
    )


def unread_conversation_count(user):
    if not user.is_authenticated:
        return 0
    employer = getattr(user, "employer_profile", None)
    if employer is not None:
        return unread_conversation_count_for_employer(employer)
    if user.role == User.Role.STUDENT:
        return unread_conversation_count_for_student(user)
    return 0

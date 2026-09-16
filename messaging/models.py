"""Contextual recruitment communication (Phase 3.9). A `Conversation` is
never opened between two arbitrary users — it always belongs to exactly
one legitimate PathwayJobs relationship (an `Application` or an
`ExperienceParticipation`), enforced at the database level below, not
just in the service layer that creates it. See
`messaging/services.py::get_or_create_application_conversation` /
`get_or_create_experience_conversation` for the only two ways a
`Conversation` row is ever created, and ARCHITECTURE.md's "Secure
Recruitment Communication" for the full design rationale — in particular
why an offer never gets its own third conversation type (it's already
scoped through the same `Application`), and why an invitation does not
automatically create one either.

App named `messaging`, deliberately not `messages` — this project already
uses `django.contrib.messages` (the one-off flash-message framework)
throughout every template and view; a second thing called "messages"
would collide in both the Python import namespace and in template
context (`{{ messages }}` already means something else everywhere).
"""

from django.conf import settings
from django.db import models

from applications.models import Application
from employers.models import Employer
from experiences.models import ExperienceParticipation


class Conversation(models.Model):
    class ContextType(models.TextChoices):
        APPLICATION = "application", "Application"
        EXPERIENCE = "experience", "Experience"

    # Stored directly, not only derivable through `application`/
    # `experience_participation` — the same intentional redundancy
    # `Application` (opportunity+student) and `ExperienceParticipation`
    # (opportunity+student) already use, so every ownership query here is
    # a plain `.filter(student=...)`/`.filter(employer=...)`, never a
    # join through the context row first.
    student = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversations"
    )
    employer = models.ForeignKey(Employer, on_delete=models.CASCADE, related_name="conversations")

    context_type = models.CharField(max_length=20, choices=ContextType.choices)
    # Exactly one of these two is ever set — enforced by the CheckConstraint
    # below, not just application code. Each is a OneToOneField specifically
    # so the database itself guarantees "at most one conversation per
    # application/participation" (Section 7's "use database uniqueness, not
    # only get_or_create()" requirement) — a nullable OneToOneField still
    # enforces uniqueness among its non-null values on both SQLite and
    # Postgres (NULL is never considered equal to NULL), the same pattern
    # already relied on throughout this codebase's partial-unique-constraint
    # rows.
    application = models.OneToOneField(
        Application, on_delete=models.CASCADE, null=True, blank=True, related_name="conversation"
    )
    experience_participation = models.OneToOneField(
        ExperienceParticipation,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="conversation",
    )

    # A deliberately minimal read-state mechanism (Phase 3.9 brief,
    # Section 22): one timestamp per participant, not a `MessageReadReceipt`
    # row per message. Bumped to "now" both on an explicit mark-read action
    # and whenever that same participant sends a message themselves — you
    # have obviously seen everything in a conversation up to the message you
    # just sent, so a reply is itself a read receipt. This is what makes
    # "how many messages are unread" always answerable as a single
    # `created_at > my_last_read_at` comparison, never a full message scan.
    student_last_read_at = models.DateTimeField(null=True, blank=True)
    employer_last_read_at = models.DateTimeField(null=True, blank=True)

    # Denormalized cache of the most recent message, updated in the same
    # transaction `services.send_message` creates one — so the conversation
    # list page (Section 21) never has to load every message in every
    # conversation just to show a preview/timestamp.
    last_message_at = models.DateTimeField(null=True, blank=True)
    last_message_preview = models.CharField(max_length=200, blank=True)
    last_message_sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-last_message_at", "-created_at"]
        constraints = [
            # The real "exactly one valid communication context" guard
            # (Section 5) — a row with both or neither context FK set can
            # never be inserted, regardless of what application code does.
            models.CheckConstraint(
                check=(
                    models.Q(application__isnull=False, experience_participation__isnull=True)
                    | models.Q(application__isnull=True, experience_participation__isnull=False)
                ),
                name="conversation_exactly_one_context",
            ),
        ]
        indexes = [
            # The two shapes the conversation-list page actually queries:
            # "this student's/employer's conversations, most recent first."
            models.Index(fields=["student", "-last_message_at"]),
            models.Index(fields=["employer", "-last_message_at"]),
        ]

    def __str__(self):
        return f"Conversation({self.context_type}) {self.student_id} <-> {self.employer_id}"


class Message(models.Model):
    """Immutable by design (Phase 3.9 brief, Section 9) — no `edited_at`,
    no soft-delete flag. A correction is a new message, not a rewrite of
    history; this keeps notifications/timelines/moderation all trivially
    consistent with what was actually sent, the same reasoning
    `notifications.Notification`'s own title/message fields already rely
    on for a different kind of record."""

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Newest-first — see queries.py/services.py for why the API pages
        # backwards from "most recent" while the web view re-reverses a
        # fetched page into chronological order for display (Section 20).
        # `-id` is a deliberate tiebreaker: two messages can share the same
        # `created_at` (whole-second SQLite resolution under load), and
        # ordering must still be fully deterministic.
        ordering = ["-created_at", "-id"]
        indexes = [
            # The message-list-for-one-conversation query.
            models.Index(fields=["conversation", "-created_at"]),
            # The rate-limit query (services.py) — "how many messages has
            # this sender created in the last N seconds" — the only other
            # query shape this table serves.
            models.Index(fields=["sender", "-created_at"]),
        ]

    def __str__(self):
        return f"Message({self.pk}) in Conversation({self.conversation_id})"

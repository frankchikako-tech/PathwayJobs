import pytest
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.services import (
    create_application,
    create_offer,
    transition_application_status,
)
from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from core.models import AuditLog
from employers.models import Employer
from experiences.services import (
    accept_applicant_into_experience,
    transition_participation_status,
)
from experiences.tests import apply as apply_to_experience
from experiences.tests import make_experience_opportunity
from notifications.models import Notification
from notifications.services import get_or_create_preference
from opportunities.tests import make_publishable_opportunity

from . import services
from .models import Conversation, Message

MESSAGE_RECEIVED = Notification.NotificationType.MESSAGE_RECEIVED


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _application(employer, student=None, title="Backend Role"):
    student = student or StudentFactory()
    opportunity = publish(make_publishable_opportunity(employer, title=title))
    return create_application(opportunity=opportunity, student=student, cover_letter="Hi")


def _experience_participation(employer, student=None):
    student = student or StudentFactory()
    opportunity = make_experience_opportunity(employer)
    application = apply_to_experience(opportunity, student)
    return accept_applicant_into_experience(application, actor=employer.owner)


# --- Models ---


@pytest.mark.django_db
class TestConversationModel:
    def test_application_conversation_is_valid(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = Conversation.objects.create(
            student=application.student,
            employer=employer,
            context_type=Conversation.ContextType.APPLICATION,
            application=application,
        )
        assert conversation.application_id == application.pk
        assert conversation.experience_participation_id is None

    def test_neither_context_set_rejected_at_database_level(self):
        employer = EmployerFactory()
        student = StudentFactory()
        with pytest.raises(IntegrityError):
            Conversation.objects.create(
                student=student,
                employer=employer,
                context_type=Conversation.ContextType.APPLICATION,
            )

    def test_both_contexts_set_rejected_at_database_level(self):
        employer = EmployerFactory()
        application = _application(employer)
        participation = _experience_participation(employer)
        with pytest.raises(IntegrityError):
            Conversation.objects.create(
                student=application.student,
                employer=employer,
                context_type=Conversation.ContextType.APPLICATION,
                application=application,
                experience_participation=participation,
            )

    def test_duplicate_application_conversation_rejected_at_database_level(self):
        """The real "one conversation per application" guard — proven by
        bypassing the service layer's own get-or-create entirely."""
        employer = EmployerFactory()
        application = _application(employer)
        Conversation.objects.create(
            student=application.student,
            employer=employer,
            context_type=Conversation.ContextType.APPLICATION,
            application=application,
        )
        with pytest.raises(IntegrityError):
            Conversation.objects.create(
                student=application.student,
                employer=employer,
                context_type=Conversation.ContextType.APPLICATION,
                application=application,
            )

    def test_str(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        assert str(application.student_id) in str(conversation)


@pytest.mark.django_db
class TestMessageModel:
    def test_ordering_is_newest_first(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        first = services.send_message(conversation, application.student, "First")
        second = services.send_message(conversation, employer.owner, "Second")
        assert list(conversation.messages.all()) == [second, first]

    def test_str(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        message = services.send_message(conversation, application.student, "Hi")
        assert str(message.pk) in str(message)


# --- Service layer: conversation creation ---


@pytest.mark.django_db
class TestGetOrCreateApplicationConversation:
    def test_student_can_open(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        assert conversation.context_type == Conversation.ContextType.APPLICATION
        assert conversation.student_id == application.student_id
        assert conversation.employer_id == employer.pk

    def test_employer_can_open(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(employer.owner, application)
        assert conversation.application_id == application.pk

    def test_unrelated_student_rejected(self):
        employer = EmployerFactory()
        application = _application(employer)
        other_student = StudentFactory()
        with pytest.raises(services.ConversationNotAllowedError):
            services.get_or_create_application_conversation(other_student, application)

    def test_unrelated_employer_rejected(self):
        employer = EmployerFactory()
        application = _application(employer)
        other_employer = EmployerFactory()
        with pytest.raises(services.ConversationNotAllowedError):
            services.get_or_create_application_conversation(other_employer.owner, application)

    def test_repeated_open_returns_same_conversation(self):
        employer = EmployerFactory()
        application = _application(employer)
        first = services.get_or_create_application_conversation(application.student, application)
        second = services.get_or_create_application_conversation(employer.owner, application)
        assert first.pk == second.pk
        assert Conversation.objects.filter(application=application).count() == 1

    def test_creation_writes_audit_log(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        assert AuditLog.objects.filter(
            target_type="Conversation",
            target_id=str(conversation.pk),
            action="conversation.created",
        ).exists()


@pytest.mark.django_db
class TestGetOrCreateExperienceConversation:
    def test_student_and_employer_can_open_same_conversation(self):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        first = services.get_or_create_experience_conversation(participation.student, participation)
        second = services.get_or_create_experience_conversation(employer.owner, participation)
        assert first.pk == second.pk
        assert first.context_type == Conversation.ContextType.EXPERIENCE

    def test_unrelated_user_rejected(self):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        other_student = StudentFactory()
        with pytest.raises(services.ConversationNotAllowedError):
            services.get_or_create_experience_conversation(other_student, participation)

    def test_experience_conversation_separate_from_application_conversation(self):
        """Section 33/35 — the same two users, on the same underlying
        application, still get two distinct conversation rows once an
        experience participation exists."""
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = make_experience_opportunity(employer)
        application = apply_to_experience(opportunity, student)
        application_conversation = services.get_or_create_application_conversation(
            student, application
        )
        participation = accept_applicant_into_experience(application, actor=employer.owner)
        experience_conversation = services.get_or_create_experience_conversation(
            student, participation
        )
        assert application_conversation.pk != experience_conversation.pk
        assert Conversation.objects.filter(student=student, employer=employer).count() == 2


# --- Service layer: sending messages ---


@pytest.mark.django_db
class TestSendMessage:
    def test_student_can_send(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        message = services.send_message(conversation, application.student, "Hello!")
        assert message.body == "Hello!"
        assert message.sender_id == application.student_id

    def test_employer_can_send(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        message = services.send_message(conversation, employer.owner, "Hi there")
        assert message.sender_id == employer.owner_id

    def test_non_participant_rejected(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        stranger = StudentFactory()
        with pytest.raises(services.MessageNotAllowedError):
            services.send_message(conversation, stranger, "Hi")

    def test_empty_message_rejected(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        with pytest.raises(services.MessageValidationError):
            services.send_message(conversation, application.student, "")

    def test_whitespace_only_message_rejected(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        with pytest.raises(services.MessageValidationError):
            services.send_message(conversation, application.student, "   \n\t  ")

    def test_message_is_stripped_not_silently_modified_otherwise(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        message = services.send_message(conversation, application.student, "  Hello there  ")
        assert message.body == "Hello there"

    def test_too_long_message_rejected(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        with pytest.raises(services.MessageValidationError):
            services.send_message(
                conversation, application.student, "x" * (services.MAX_MESSAGE_LENGTH + 1)
            )

    def test_max_length_message_accepted(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        message = services.send_message(
            conversation, application.student, "x" * services.MAX_MESSAGE_LENGTH
        )
        assert len(message.body) == services.MAX_MESSAGE_LENGTH

    def test_sending_updates_conversation_preview_and_last_message_at(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        message = services.send_message(conversation, application.student, "Hello!")
        conversation.refresh_from_db()
        assert conversation.last_message_preview == "Hello!"
        assert conversation.last_message_at == message.created_at
        assert conversation.last_message_sender_id == application.student_id

    def test_sending_marks_senders_own_side_read(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        message = services.send_message(conversation, application.student, "Hello!")
        conversation.refresh_from_db()
        assert conversation.student_last_read_at == message.created_at
        assert conversation.employer_last_read_at is None

    def test_suspended_employer_cannot_send(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        employer.verification_status = Employer.VerificationStatus.SUSPENDED
        employer.save(update_fields=["verification_status"])
        conversation.refresh_from_db()
        with pytest.raises(services.MessageNotAllowedError):
            services.send_message(conversation, employer.owner, "Hi")

    def test_suspended_employer_blocks_student_too(self):
        """Historical read access survives suspension (see
        test_historical_messages_remain_readable_after_rejection), but
        the block on *new* messages applies to both sides equally."""
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        employer.verification_status = Employer.VerificationStatus.SUSPENDED
        employer.save(update_fields=["verification_status"])
        conversation.refresh_from_db()
        with pytest.raises(services.MessageNotAllowedError):
            services.send_message(conversation, application.student, "Hi")

    def test_staff_disabled_opportunity_blocks_new_messages(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        application.opportunity.is_disabled_by_staff = True
        application.opportunity.save(update_fields=["is_disabled_by_staff"])
        with pytest.raises(services.MessageNotAllowedError):
            services.send_message(conversation, application.student, "Hi")

    def test_rejected_application_blocks_new_messages(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        transition_application_status(application, "rejected", actor=employer.owner)
        with pytest.raises(services.MessageNotAllowedError):
            services.send_message(conversation, application.student, "Hi")

    def test_withdrawn_application_blocks_new_messages(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        transition_application_status(application, "withdrawn", actor=application.student)
        with pytest.raises(services.MessageNotAllowedError):
            services.send_message(conversation, application.student, "Hi")

    def test_historical_messages_remain_readable_after_rejection(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Before rejection")
        transition_application_status(application, "rejected", actor=employer.owner)
        assert conversation.messages.filter(body="Before rejection").exists()

    def test_hired_application_stays_open_for_messages(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        transition_application_status(application, "under_review", actor=employer.owner)
        transition_application_status(application, "shortlisted", actor=employer.owner)
        transition_application_status(application, "interview", actor=employer.owner)
        offer = create_offer(employer, application, offered_title="Engineer")
        services.send_message(conversation, application.student, "Still available before hire")
        application.refresh_from_db()
        assert application.status == "offer"
        # Accepting the offer moves the application to HIRED — messaging
        # must remain available, per Section 15's explicit "do not
        # automatically close on hire" instruction.
        from applications.services import accept_offer

        accept_offer(offer, actor=application.student)
        application.refresh_from_db()
        assert application.status == "hired"
        message = services.send_message(conversation, employer.owner, "Congratulations!")
        assert message.body == "Congratulations!"

    def test_withdrawn_experience_participation_blocks_new_messages(self):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        conversation = services.get_or_create_experience_conversation(
            participation.student, participation
        )
        transition_participation_status(participation, "withdrawn", actor=participation.student)
        with pytest.raises(services.MessageNotAllowedError):
            services.send_message(conversation, participation.student, "Hi")

    def test_completed_experience_stays_open_for_messages(self):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        conversation = services.get_or_create_experience_conversation(
            participation.student, participation
        )
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)
        message = services.send_message(conversation, employer.owner, "Great work!")
        assert message.body == "Great work!"

    def test_rate_limit_blocks_excessive_messages(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        for i in range(services.RATE_LIMIT_MAX_MESSAGES):
            services.send_message(conversation, application.student, f"Message {i}")
        with pytest.raises(services.RateLimitExceededError):
            services.send_message(conversation, application.student, "One too many")

    def test_sending_creates_notification_for_recipient(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Hello!")
        assert Notification.objects.filter(
            recipient=employer.owner, notification_type=MESSAGE_RECEIVED
        ).exists()

    def test_notification_does_not_leak_message_body(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        secret = "This is confidential salary information: $999999"
        services.send_message(conversation, application.student, secret)
        note = Notification.objects.get(
            recipient=employer.owner, notification_type=MESSAGE_RECEIVED
        )
        assert secret not in note.title
        assert secret not in note.message

    def test_notification_context_label_correct(self):
        employer = EmployerFactory()
        application = _application(employer, title="Junior Python Developer")
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Hi")
        note = Notification.objects.get(
            recipient=employer.owner, notification_type=MESSAGE_RECEIVED
        )
        assert "Junior Python Developer" in note.message

    def test_notification_url_resolves_to_conversation_detail(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Hi")
        note = Notification.objects.get(
            recipient=employer.owner, notification_type=MESSAGE_RECEIVED
        )
        assert note.url == reverse("conversation-detail", args=[conversation.pk])

    def test_messaging_preference_disabled_suppresses_notification_not_message(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        preference = get_or_create_preference(employer.owner)
        preference.messaging_enabled = False
        preference.save(update_fields=["messaging_enabled"])
        message = services.send_message(conversation, application.student, "Hi")
        assert message.pk is not None
        assert not Notification.objects.filter(
            recipient=employer.owner, notification_type=MESSAGE_RECEIVED
        ).exists()


# --- Service layer: read state ---


@pytest.mark.django_db
class TestMarkConversationRead:
    def test_student_marks_own_side_read(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, employer.owner, "Hi")
        services.mark_conversation_read(conversation, application.student)
        conversation.refresh_from_db()
        assert conversation.student_last_read_at is not None

    def test_employer_marks_own_side_read(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Hi")
        services.mark_conversation_read(conversation, employer.owner)
        conversation.refresh_from_db()
        assert conversation.employer_last_read_at is not None

    def test_unrelated_user_marking_read_is_a_no_op(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        stranger = StudentFactory()
        services.mark_conversation_read(conversation, stranger)
        conversation.refresh_from_db()
        assert conversation.student_last_read_at is None
        assert conversation.employer_last_read_at is None


@pytest.mark.django_db
class TestUnreadCounts:
    def test_unread_count_reflects_unread_messages(self):
        from .queries import conversations_for_employer

        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "One")
        services.send_message(conversation, application.student, "Two")
        row = conversations_for_employer(employer).get(pk=conversation.pk)
        assert row.unread_count == 2

    def test_unread_count_zero_after_reading(self):
        from .queries import conversations_for_employer

        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "One")
        services.mark_conversation_read(conversation, employer.owner)
        row = conversations_for_employer(employer).get(pk=conversation.pk)
        assert row.unread_count == 0

    def test_unread_conversation_count_for_employer(self):
        from .queries import unread_conversation_count_for_employer

        employer = EmployerFactory()
        application_a = _application(employer)
        application_b = _application(employer)
        conv_a = services.get_or_create_application_conversation(
            application_a.student, application_a
        )
        services.get_or_create_application_conversation(application_b.student, application_b)
        services.send_message(conv_a, application_a.student, "Hi")
        assert unread_conversation_count_for_employer(employer) == 1

    def test_own_sent_message_never_counts_as_unread(self):
        from .queries import conversations_for_employer

        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, employer.owner, "Hi")
        row = conversations_for_employer(employer).get(pk=conversation.pk)
        assert row.unread_count == 0


# --- API: security matrix (Sections 31/32) ---


@pytest.mark.django_db
class TestConversationSecurityMatrix:
    def test_anonymous_cannot_list_conversations(self):
        client = APIClient()
        response = client.get(reverse("api-conversation-list"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_anonymous_cannot_access_conversation(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        client = APIClient()
        response = client.get(reverse("api-conversation-detail", args=[conversation.pk]))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_anonymous_cannot_send_message(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        client = APIClient()
        response = client.post(
            reverse("api-conversation-messages", args=[conversation.pk]), {"body": "Hi"}
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_student_cannot_access_another_students_conversation(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        other_student = StudentFactory()
        client = authed_client(other_student)
        response = client.get(reverse("api-conversation-detail", args=[conversation.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_employer_cannot_access_unrelated_conversation(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        other_employer = EmployerFactory()
        client = authed_client(other_employer.owner)
        response = client.get(reverse("api-conversation-detail", args=[conversation.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_critical_security_scenario_full_isolation(self):
        """Section 32's exact scenario: two employers, two students, real
        relationships, and every unauthorized cross-access attempt must
        fail."""
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        student_a = StudentFactory()
        student_b = StudentFactory()

        application_a = _application(employer_a, student=student_a)
        application_b = _application(employer_b, student=student_b)
        conversation_a = services.get_or_create_application_conversation(student_a, application_a)
        services.get_or_create_application_conversation(student_b, application_b)
        services.send_message(conversation_a, student_a, "Hi Employer A")

        client_employer_a = authed_client(employer_a.owner)
        client_employer_b = authed_client(employer_b.owner)
        client_student_a = authed_client(student_a)
        client_student_b = authed_client(student_b)

        # Employer A reading Employer B's conversation.
        response = client_employer_a.get(
            reverse(
                "api-conversation-detail",
                args=[services.get_or_create_application_conversation(student_b, application_b).pk],
            )
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

        # Employer B sending into Employer A's conversation with Student A.
        response = client_employer_b.post(
            reverse("api-conversation-messages", args=[conversation_a.pk]), {"body": "Hi"}
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

        # Student A reading Student B's conversation.
        conversation_b = Conversation.objects.get(application=application_b)
        response = client_student_a.get(
            reverse("api-conversation-detail", args=[conversation_b.pk])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

        # Student B sending through Student A's application conversation.
        response = client_student_b.post(
            reverse("api-conversation-messages", args=[conversation_a.pk]), {"body": "Hi"}
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_spoofed_conversation_open_for_unrelated_application_rejected(self):
        """A student cannot open a conversation for an application that
        isn't theirs by guessing its primary key — the pk is scoped
        through their own application queryset first, so it 404s before
        services.py is even reached."""
        employer = EmployerFactory()
        application = _application(employer)
        other_student = StudentFactory()
        client = authed_client(other_student)
        response = client.post(reverse("api-my-application-conversation", args=[application.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_employer_cannot_open_conversation_for_unowned_opportunity_application(self):
        employer = EmployerFactory()
        other_employer = EmployerFactory()
        application = _application(employer)
        client = authed_client(other_employer.owner)
        response = client.post(
            reverse(
                "api-employer-application-conversation",
                args=[application.opportunity_id, application.pk],
            )
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_sender_identity_always_comes_from_auth_never_request_body(self):
        """The message-create serializer has no `sender`/`student`/
        `employer` field at all — there is nothing in the request body
        capable of spoofing identity, verified by proving an attempted
        override has no effect."""
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        other_student = StudentFactory()
        client = authed_client(application.student)
        response = client.post(
            reverse("api-conversation-messages", args=[conversation.pk]),
            {"body": "Hi", "sender": other_student.pk, "sender_id": other_student.pk},
        )
        assert response.status_code == status.HTTP_201_CREATED
        message = Message.objects.get(pk=response.data["id"])
        assert message.sender_id == application.student.pk


# --- API: functional ---


@pytest.mark.django_db
class TestConversationAPI:
    def test_student_opens_application_conversation(self):
        employer = EmployerFactory()
        application = _application(employer)
        client = authed_client(application.student)
        response = client.post(reverse("api-my-application-conversation", args=[application.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["context_type"] == "application"
        # A real bug caught during this phase's own live HTTP
        # validation: the "open conversation" endpoints serialize a
        # `Conversation` straight from `services.get_or_create_*`, which
        # never carries the `unread_count` annotation the list/detail
        # endpoints add — `unread_count` must still be present here.
        assert response.data["unread_count"] == 0

    def test_unread_count_correct_immediately_after_mark_read(self):
        """The same bug's sibling: re-serializing the same in-memory
        `conversation` object right after `mark_conversation_read`
        mutates it must not show a stale, pre-mark-read count."""
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Hi")
        client = authed_client(employer.owner)
        list_response = client.get(reverse("api-conversation-list"))
        assert list_response.data["results"][0]["unread_count"] == 1
        read_response = client.post(reverse("api-conversation-read", args=[conversation.pk]))
        assert read_response.data["unread_count"] == 0

    def test_employer_opens_application_conversation(self):
        employer = EmployerFactory()
        application = _application(employer)
        client = authed_client(employer.owner)
        response = client.post(
            reverse(
                "api-employer-application-conversation",
                args=[application.opportunity_id, application.pk],
            )
        )
        assert response.status_code == status.HTTP_200_OK

    def test_student_opens_experience_conversation(self):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        client = authed_client(participation.student)
        response = client.post(reverse("api-my-experience-conversation", args=[participation.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["context_type"] == "experience"

    def test_employer_opens_experience_conversation(self):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        client = authed_client(employer.owner)
        response = client.post(
            reverse(
                "api-employer-experience-conversation",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_200_OK

    def test_opening_twice_returns_same_conversation_id(self):
        employer = EmployerFactory()
        application = _application(employer)
        client = authed_client(application.student)
        first = client.post(reverse("api-my-application-conversation", args=[application.pk]))
        second = client.post(reverse("api-my-application-conversation", args=[application.pk]))
        assert first.data["id"] == second.data["id"]

    def test_send_message_via_api(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        client = authed_client(application.student)
        response = client.post(
            reverse("api-conversation-messages", args=[conversation.pk]), {"body": "Hello!"}
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["body"] == "Hello!"
        assert response.data["is_mine"] is True

    def test_send_empty_message_via_api_rejected(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        client = authed_client(application.student)
        response = client.post(
            reverse("api-conversation-messages", args=[conversation.pk]), {"body": ""}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_send_too_long_message_via_api_rejected(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        client = authed_client(application.student)
        response = client.post(
            reverse("api-conversation-messages", args=[conversation.pk]),
            {"body": "x" * (services.MAX_MESSAGE_LENGTH + 1)},
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_message_list_is_paginated_newest_first(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        for i in range(5):
            services.send_message(conversation, application.student, f"Message {i}")
        client = authed_client(application.student)
        response = client.get(reverse("api-conversation-messages", args=[conversation.pk]))
        assert response.status_code == status.HTTP_200_OK
        bodies = [row["body"] for row in response.data["results"]]
        assert bodies[0] == "Message 4"
        assert bodies[-1] == "Message 0"

    def test_mark_read_via_api(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Hi")
        client = authed_client(employer.owner)
        response = client.post(reverse("api-conversation-read", args=[conversation.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["unread_count"] == 0

    def test_conversation_list_shows_own_conversations_only(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        application_a = _application(employer_a)
        application_b = _application(employer_b)
        services.get_or_create_application_conversation(application_a.student, application_a)
        services.get_or_create_application_conversation(application_b.student, application_b)
        client = authed_client(employer_a.owner)
        response = client.get(reverse("api-conversation-list"))
        assert response.data["count"] == 1

    def test_rate_limit_returns_429(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        client = authed_client(application.student)
        for i in range(services.RATE_LIMIT_MAX_MESSAGES):
            client.post(
                reverse("api-conversation-messages", args=[conversation.pk]),
                {"body": f"Message {i}"},
            )
        response = client.post(
            reverse("api-conversation-messages", args=[conversation.pk]), {"body": "One too many"}
        )
        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS

    def test_conversation_detail_does_not_leak_private_fields(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        client = authed_client(employer.owner)
        response = client.get(reverse("api-conversation-detail", args=[conversation.pk]))
        payload = str(response.data)
        assert application.student.email not in payload
        assert "password" not in payload.lower()


# --- Performance ---


@pytest.mark.django_db
class TestPerformance:
    def test_conversation_list_is_not_n_plus_1(self):
        employer = EmployerFactory()
        for i in range(15):
            application = _application(employer, title=f"Role {i}")
            conversation = services.get_or_create_application_conversation(
                application.student, application
            )
            services.send_message(conversation, application.student, "Hi")
        client = authed_client(employer.owner)
        with CaptureQueriesContext(connection) as ctx:
            response = client.get(reverse("api-conversation-list"))
        assert response.status_code == status.HTTP_200_OK
        assert len(ctx.captured_queries) < 10

    def test_message_list_is_bounded(self):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        # Created directly, bypassing services.send_message — this test is
        # about pagination boundedness, not the rate limit (already
        # covered by TestSendMessage.test_rate_limit_blocks_excessive_messages).
        for i in range(40):
            Message.objects.create(
                conversation=conversation, sender=application.student, body=f"Message {i}"
            )
        client = authed_client(employer.owner)
        response = client.get(reverse("api-conversation-messages", args=[conversation.pk]))
        assert len(response.data["results"]) <= 30

    def test_unread_conversation_count_is_bounded_queries(self):
        employer = EmployerFactory()
        for i in range(10):
            application = _application(employer, title=f"Role {i}")
            conversation = services.get_or_create_application_conversation(
                application.student, application
            )
            services.send_message(conversation, application.student, "Hi")
        from .queries import unread_conversation_count_for_employer

        with CaptureQueriesContext(connection) as ctx:
            unread_conversation_count_for_employer(employer)
        assert len(ctx.captured_queries) == 1

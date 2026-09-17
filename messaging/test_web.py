import pytest
from django.urls import reverse

from applications.services import create_application
from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from experiences.services import accept_applicant_into_experience
from experiences.tests import apply as apply_to_experience
from experiences.tests import make_experience_opportunity
from opportunities.tests import make_publishable_opportunity

from . import services
from .models import Conversation


def _application(employer, student=None, title="Backend Role"):
    student = student or StudentFactory()
    opportunity = publish(make_publishable_opportunity(employer, title=title))
    return create_application(opportunity=opportunity, student=student, cover_letter="Hi")


def _experience_participation(employer, student=None):
    student = student or StudentFactory()
    opportunity = make_experience_opportunity(employer)
    application = apply_to_experience(opportunity, student)
    return accept_applicant_into_experience(application, actor=employer.owner)


@pytest.mark.django_db
class TestConversationListWebAccess:
    def test_anonymous_redirected_to_login(self, client):
        response = client.get(reverse("conversation-list"))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_student_sees_own_conversations(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        services.get_or_create_application_conversation(application.student, application)
        client.force_login(application.student)
        response = client.get(reverse("conversation-list"))
        assert response.status_code == 200
        assert employer.name.encode() in response.content

    def test_employer_sees_own_conversations(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        services.get_or_create_application_conversation(application.student, application)
        client.force_login(employer.owner)
        response = client.get(reverse("conversation-list"))
        assert response.status_code == 200
        assert application.student.username.encode() in response.content

    def test_employer_does_not_see_another_employers_conversation(self, client):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        application_b = _application(employer_b)
        services.get_or_create_application_conversation(application_b.student, application_b)
        client.force_login(employer_a.owner)
        response = client.get(reverse("conversation-list"))
        assert application_b.student.username.encode() not in response.content

    def test_empty_state_shown(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("conversation-list"))
        assert b"any conversations yet" in response.content


@pytest.mark.django_db
class TestConversationDetailWeb:
    def test_anonymous_redirected_to_login(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        response = client.get(reverse("conversation-detail", args=[conversation.pk]))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_participant_can_view(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Hello there")
        client.force_login(employer.owner)
        response = client.get(reverse("conversation-detail", args=[conversation.pk]))
        assert response.status_code == 200
        assert b"Hello there" in response.content

    def test_non_participant_gets_404(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        stranger = StudentFactory()
        client.force_login(stranger)
        response = client.get(reverse("conversation-detail", args=[conversation.pk]))
        assert response.status_code == 404

    def test_opening_marks_conversation_read(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Hi")
        client.force_login(employer.owner)
        client.get(reverse("conversation-detail", args=[conversation.pk]))
        conversation.refresh_from_db()
        assert conversation.employer_last_read_at is not None

    def test_empty_conversation_shows_empty_state(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        client.force_login(employer.owner)
        response = client.get(reverse("conversation-detail", args=[conversation.pk]))
        assert b"No messages yet" in response.content


@pytest.mark.django_db
class TestSendMessageWeb:
    def test_participant_can_send(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        client.force_login(application.student)
        response = client.post(
            reverse("conversation-send", args=[conversation.pk]), {"body": "Hello!"}, follow=True
        )
        assert response.status_code == 200
        assert conversation.messages.filter(body="Hello!").exists()

    def test_empty_message_shows_error_not_500(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        client.force_login(application.student)
        response = client.post(
            reverse("conversation-send", args=[conversation.pk]), {"body": ""}, follow=True
        )
        assert response.status_code == 200
        assert not conversation.messages.exists()

    def test_non_participant_cannot_send(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        stranger = StudentFactory()
        client.force_login(stranger)
        response = client.post(reverse("conversation-send", args=[conversation.pk]), {"body": "Hi"})
        assert response.status_code == 404


@pytest.mark.django_db
class TestOpenApplicationConversationWeb:
    def test_student_message_button_opens_conversation(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        client.force_login(application.student)
        response = client.post(reverse("application-message", args=[application.pk]), follow=True)
        assert response.status_code == 200
        assert Conversation.objects.filter(application=application).exists()

    def test_employer_message_button_opens_conversation(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        client.force_login(employer.owner)
        response = client.post(
            reverse(
                "application-employer-message", args=[application.opportunity_id, application.pk]
            ),
            follow=True,
        )
        assert response.status_code == 200
        assert Conversation.objects.filter(application=application).exists()

    def test_unrelated_student_cannot_open(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        stranger = StudentFactory()
        client.force_login(stranger)
        response = client.post(reverse("application-message", args=[application.pk]))
        assert response.status_code == 404

    def test_message_button_appears_on_application_detail_page(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        client.force_login(application.student)
        response = client.get(reverse("application-detail", args=[application.pk]))
        assert response.status_code == 200
        assert b"Message Employer" in response.content

    def test_message_button_appears_on_employer_candidate_page(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        client.force_login(employer.owner)
        response = client.get(
            reverse(
                "application-candidate-detail", args=[application.opportunity_id, application.pk]
            )
        )
        assert response.status_code == 200
        assert b"Message Candidate" in response.content


@pytest.mark.django_db
class TestOpenExperienceConversationWeb:
    def test_student_message_button_opens_conversation(self, client):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        client.force_login(participation.student)
        response = client.post(reverse("experience-message", args=[participation.pk]), follow=True)
        assert response.status_code == 200
        assert Conversation.objects.filter(experience_participation=participation).exists()

    def test_employer_message_button_opens_conversation(self, client):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        client.force_login(employer.owner)
        response = client.post(
            reverse(
                "experience-employer-message",
                args=[participation.opportunity_id, participation.pk],
            ),
            follow=True,
        )
        assert response.status_code == 200
        assert Conversation.objects.filter(experience_participation=participation).exists()

    def test_message_button_appears_on_participation_detail_page(self, client):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        client.force_login(participation.student)
        response = client.get(reverse("my-experience-detail", args=[participation.pk]))
        assert response.status_code == 200
        assert b"Message Employer" in response.content


@pytest.mark.django_db
class TestDashboardIntegration:
    def test_employer_dashboard_shows_unread_message_count(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Hi")
        client.force_login(employer.owner)
        response = client.get(reverse("dashboard"))
        assert response.status_code == 200
        assert b"Unread messages" in response.content

    def test_student_dashboard_shows_unread_message_count(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, employer.owner, "Hi")
        client.force_login(application.student)
        response = client.get(reverse("student-dashboard"))
        assert response.status_code == 200
        assert b"Unread messages" in response.content


@pytest.mark.django_db
class TestNavigationBadge:
    def test_nav_shows_unread_count(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        conversation = services.get_or_create_application_conversation(
            application.student, application
        )
        services.send_message(conversation, application.student, "Hi")
        client.force_login(employer.owner)
        response = client.get(reverse("dashboard"))
        content = response.content.decode()
        assert "Messages" in content
        assert '<span class="nav-badge">1</span>' in content

    def test_nav_shows_no_count_when_zero_unread(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert b"nav-badge" not in response.content

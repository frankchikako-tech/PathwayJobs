import pytest
from django.urls import reverse

from applications.services import create_application
from applications.tests import publish
from core.factories import AdminFactory, EmployerFactory, StudentFactory
from experiences.services import accept_applicant_into_experience
from experiences.tests import apply as apply_to_experience
from experiences.tests import make_experience_opportunity
from messaging import services as messaging_services
from opportunities.tests import make_publishable_opportunity
from students.test_evidence import make_public_student

from . import services
from .models import ModerationReport

Reason = ModerationReport.Reason


def _application(employer, student=None, title="Backend Role"):
    student = student or StudentFactory()
    opportunity = publish(make_publishable_opportunity(employer, title=title))
    return create_application(opportunity=opportunity, student=student, cover_letter="Hi")


def _experience_participation(employer, student=None):
    student = student or StudentFactory()
    opportunity = make_experience_opportunity(employer)
    application = apply_to_experience(opportunity, student)
    return accept_applicant_into_experience(application, actor=employer.owner)


def _conversation_with_message(employer, student=None, body="Hello!"):
    application = _application(employer, student=student)
    conversation = messaging_services.get_or_create_application_conversation(
        application.student, application
    )
    message = messaging_services.send_message(conversation, application.student, body)
    return conversation, message


@pytest.mark.django_db
class TestReportOpportunityWeb:
    def test_anonymous_redirected_to_login(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        response = client.get(reverse("report-opportunity", args=[opportunity.pk]))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_student_can_submit_report(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client.force_login(StudentFactory())
        response = client.post(
            reverse("report-opportunity", args=[opportunity.pk]),
            {"reason": "spam_scam", "description": "Looks fake."},
            follow=True,
        )
        assert response.status_code == 200
        assert ModerationReport.objects.filter(opportunity=opportunity).exists()

    def test_self_report_shows_error_not_500(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client.force_login(employer.owner)
        response = client.post(
            reverse("report-opportunity", args=[opportunity.pk]),
            {"reason": "spam_scam"},
            follow=True,
        )
        assert response.status_code == 200
        assert not ModerationReport.objects.filter(opportunity=opportunity).exists()

    def test_report_link_appears_on_opportunity_detail_page(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client.force_login(StudentFactory())
        response = client.get(reverse("opportunity-detail", args=[opportunity.pk]))
        assert response.status_code == 200
        assert reverse("report-opportunity", args=[opportunity.pk]).encode() in response.content

    def test_disabled_opportunity_report_form_404s(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        opportunity.is_disabled_by_staff = True
        opportunity.save(update_fields=["is_disabled_by_staff"])
        client.force_login(StudentFactory())
        response = client.get(reverse("report-opportunity", args=[opportunity.pk]))
        assert response.status_code == 404


@pytest.mark.django_db
class TestReportUserWeb:
    def test_can_report_public_student(self, client):
        profile = make_public_student()
        client.force_login(StudentFactory())
        response = client.post(
            reverse("report-user", args=[profile.user.username]),
            {"reason": "harassment_abuse"},
            follow=True,
        )
        assert response.status_code == 200
        assert ModerationReport.objects.filter(reported_user=profile.user).exists()

    def test_report_link_appears_on_public_profile_for_other_viewers(self, client):
        profile = make_public_student()
        client.force_login(StudentFactory())
        response = client.get(reverse("student-public-profile", args=[profile.user.username]))
        assert response.status_code == 200
        assert reverse("report-user", args=[profile.user.username]).encode() in response.content

    def test_report_link_absent_for_owner(self, client):
        profile = make_public_student()
        client.force_login(profile.user)
        response = client.get(reverse("student-public-profile", args=[profile.user.username]))
        assert reverse("report-user", args=[profile.user.username]).encode() not in response.content


@pytest.mark.django_db
class TestReportApplicationWeb:
    def test_student_can_report_own_application(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        client.force_login(application.student)
        response = client.post(
            reverse("report-application", args=[application.pk]),
            {"reason": "other", "description": "Odd behavior."},
            follow=True,
        )
        assert response.status_code == 200
        assert ModerationReport.objects.filter(application=application).exists()

    def test_employer_can_report_application(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        client.force_login(employer.owner)
        response = client.post(
            reverse(
                "report-application-employer", args=[application.opportunity_id, application.pk]
            ),
            {"reason": "other"},
            follow=True,
        )
        assert response.status_code == 200
        assert ModerationReport.objects.filter(application=application).exists()

    def test_unrelated_student_gets_404(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        stranger = StudentFactory()
        client.force_login(stranger)
        response = client.get(reverse("report-application", args=[application.pk]))
        assert response.status_code == 404

    def test_report_link_appears_on_application_detail_page(self, client):
        employer = EmployerFactory()
        application = _application(employer)
        client.force_login(application.student)
        response = client.get(reverse("application-detail", args=[application.pk]))
        assert reverse("report-application", args=[application.pk]).encode() in response.content


@pytest.mark.django_db
class TestReportExperienceWeb:
    def test_student_can_report(self, client):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        client.force_login(participation.student)
        response = client.post(
            reverse("report-experience", args=[participation.pk]), {"reason": "other"}, follow=True
        )
        assert response.status_code == 200
        assert ModerationReport.objects.filter(experience_participation=participation).exists()

    def test_employer_can_report(self, client):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        client.force_login(employer.owner)
        response = client.post(
            reverse(
                "report-experience-employer", args=[participation.opportunity_id, participation.pk]
            ),
            {"reason": "other"},
            follow=True,
        )
        assert response.status_code == 200
        assert ModerationReport.objects.filter(experience_participation=participation).exists()


@pytest.mark.django_db
class TestReportMessageAndConversationWeb:
    def test_participant_can_report_message(self, client):
        employer = EmployerFactory()
        conversation, message = _conversation_with_message(employer)
        client.force_login(conversation.student)
        response = client.post(
            reverse("report-message", args=[message.pk]),
            {"reason": "harassment_abuse"},
            follow=True,
        )
        assert response.status_code == 200
        assert ModerationReport.objects.filter(message=message).exists()

    def test_unrelated_user_cannot_report_message(self, client):
        employer = EmployerFactory()
        _, message = _conversation_with_message(employer)
        stranger = StudentFactory()
        client.force_login(stranger)
        response = client.get(reverse("report-message", args=[message.pk]))
        assert response.status_code == 404

    def test_participant_can_report_conversation(self, client):
        employer = EmployerFactory()
        conversation, _ = _conversation_with_message(employer)
        client.force_login(employer.owner)
        response = client.post(
            reverse("report-conversation", args=[conversation.pk]),
            {"reason": "harassment_abuse"},
            follow=True,
        )
        assert response.status_code == 200
        assert ModerationReport.objects.filter(conversation=conversation).exists()

    def test_report_links_appear_in_conversation_detail(self, client):
        employer = EmployerFactory()
        conversation, message = _conversation_with_message(employer)
        client.force_login(conversation.student)
        response = client.get(reverse("conversation-detail", args=[conversation.pk]))
        assert reverse("report-conversation", args=[conversation.pk]).encode() in response.content
        assert reverse("report-message", args=[message.pk]).encode() in response.content


@pytest.mark.django_db
class TestMyReportsWeb:
    def test_anonymous_redirected_to_login(self, client):
        response = client.get(reverse("my-moderation-report-list"))
        assert response.status_code == 302

    def test_shows_own_reports_only(self, client):
        employer = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer, title="Role A"))
        opportunity_b = publish(make_publishable_opportunity(employer, title="Role B"))
        student_a = StudentFactory()
        student_b = StudentFactory()
        services.create_opportunity_report(student_a, opportunity_a, Reason.OTHER)
        services.create_opportunity_report(student_b, opportunity_b, Reason.OTHER)
        client.force_login(student_a)
        response = client.get(reverse("my-moderation-report-list"))
        assert response.status_code == 200
        assert b"Opportunity" in response.content

    def test_detail_never_shows_internal_notes(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = services.create_opportunity_report(reporter, opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.add_internal_note(report, staff, "Confidential staff note ZZZ")
        client.force_login(reporter)
        response = client.get(reverse("my-moderation-report-detail", args=[report.pk]))
        assert b"Confidential staff note ZZZ" not in response.content

    def test_cross_reporter_detail_404s(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student_a = StudentFactory()
        student_b = StudentFactory()
        report = services.create_opportunity_report(student_a, opportunity, Reason.OTHER)
        client.force_login(student_b)
        response = client.get(reverse("my-moderation-report-detail", args=[report.pk]))
        assert response.status_code == 404

    def test_empty_state(self, client):
        client.force_login(StudentFactory())
        response = client.get(reverse("my-moderation-report-list"))
        assert (
            b"haven&#x27;t submitted any reports" in response.content
            or b"submitted any reports" in response.content
        )


@pytest.mark.django_db
class TestStaffModerationWebAccess:
    def test_anonymous_redirected_to_login(self, client):
        response = client.get(reverse("staff-moderation"))
        assert response.status_code == 302

    def test_student_gets_403(self, client):
        client.force_login(StudentFactory())
        response = client.get(reverse("staff-moderation"))
        assert response.status_code == 403

    def test_employer_gets_403(self, client):
        client.force_login(EmployerFactory().owner)
        response = client.get(reverse("staff-moderation"))
        assert response.status_code == 403

    def test_staff_sees_queue(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client.force_login(AdminFactory())
        response = client.get(reverse("staff-moderation"))
        assert response.status_code == 200
        assert opportunity.title.encode() in response.content

    def test_default_queue_excludes_resolved(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Resolved Role XYZ"))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        services.resolve_report(report, staff, "Done.")
        client.force_login(staff)
        response = client.get(reverse("staff-moderation"))
        assert b"Resolved Role XYZ" not in response.content


@pytest.mark.django_db
class TestStaffModerationReportDetailWeb:
    def test_staff_can_view_detail(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client.force_login(AdminFactory())
        response = client.get(reverse("staff-moderation-report-detail", args=[report.pk]))
        assert response.status_code == 200
        assert opportunity.title.encode() in response.content

    def test_student_cannot_view_staff_detail_page(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client.force_login(StudentFactory())
        response = client.get(reverse("staff-moderation-report-detail", args=[report.pk]))
        assert response.status_code == 403

    def test_message_report_shows_bounded_context_and_is_audited(self, client):
        from core.models import AuditLog

        employer = EmployerFactory()
        conversation, message = _conversation_with_message(employer, body="A specific message body")
        report = services.create_message_report(
            conversation.student, message, Reason.HARASSMENT_ABUSE
        )
        staff = AdminFactory()
        client.force_login(staff)
        response = client.get(reverse("staff-moderation-report-detail", args=[report.pk]))
        assert response.status_code == 200
        assert b"A specific message body" in response.content
        assert AuditLog.objects.filter(
            actor=staff, action="moderation_report.private_content_viewed"
        ).exists()


@pytest.mark.django_db
class TestStaffActionWeb:
    def test_claim_action(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        client.force_login(staff)
        client.post(reverse("staff-moderation-report-action", args=[report.pk, "claim"]))
        report.refresh_from_db()
        assert report.assigned_to_id == staff.pk

    def test_full_workflow_via_web(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        client.force_login(staff)
        client.post(reverse("staff-moderation-report-action", args=[report.pk, "start-review"]))
        client.post(
            reverse("staff-moderation-report-action", args=[report.pk, "resolve"]),
            {"reason": "Investigated, no issue."},
        )
        report.refresh_from_db()
        assert report.status == "resolved"

    def test_invalid_transition_shows_error_not_500(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client.force_login(AdminFactory())
        response = client.post(
            reverse("staff-moderation-report-action", args=[report.pk, "resolve"]),
            {"reason": "Skipping review."},
            follow=True,
        )
        assert response.status_code == 200
        report.refresh_from_db()
        assert report.status == "open"

    def test_disable_opportunity_action_via_web(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(
            StudentFactory(), opportunity, Reason.MISLEADING_OPPORTUNITY
        )
        client.force_login(AdminFactory())
        client.post(
            reverse("staff-moderation-report-action", args=[report.pk, "disable_opportunity"]),
            {"reason": "Confirmed misleading."},
        )
        opportunity.refresh_from_db()
        assert opportunity.is_disabled_by_staff is True

    def test_non_staff_cannot_post_actions(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client.force_login(StudentFactory())
        response = client.post(reverse("staff-moderation-report-action", args=[report.pk, "claim"]))
        assert response.status_code == 403


@pytest.mark.django_db
class TestDashboardIntegration:
    def test_staff_dashboard_shows_open_reports_count(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client.force_login(AdminFactory())
        response = client.get(reverse("staff-dashboard"))
        assert response.status_code == 200
        assert b"Open moderation reports" in response.content

    def test_nav_shows_my_reports_for_student(self, client):
        client.force_login(StudentFactory())
        response = client.get(reverse("student-dashboard"))
        assert reverse("my-moderation-report-list").encode() in response.content

    def test_nav_shows_moderation_for_staff(self, client):
        client.force_login(AdminFactory())
        response = client.get(reverse("staff-dashboard"))
        assert reverse("staff-moderation").encode() in response.content

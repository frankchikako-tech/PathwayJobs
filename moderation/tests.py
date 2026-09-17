import pytest
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.services import create_application
from applications.tests import publish
from core.factories import AdminFactory, EmployerFactory, StudentFactory
from core.models import AuditLog
from experiences.services import accept_applicant_into_experience
from experiences.tests import apply as apply_to_experience
from experiences.tests import make_experience_opportunity
from messaging import services as messaging_services
from notifications.models import Notification
from opportunities.tests import make_publishable_opportunity
from students.test_evidence import make_private_student, make_public_student

from . import services
from .models import ModerationReport

Status = ModerationReport.Status
Reason = ModerationReport.Reason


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


def _conversation_with_message(employer, student=None, body="Hello!"):
    application = _application(employer, student=student)
    conversation = messaging_services.get_or_create_application_conversation(
        application.student, application
    )
    message = messaging_services.send_message(conversation, application.student, body)
    return conversation, message


# --- Models ---


@pytest.mark.django_db
class TestModerationReportModel:
    def test_valid_opportunity_report(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = ModerationReport.objects.create(
            reporter=reporter,
            target_type=ModerationReport.TargetType.OPPORTUNITY,
            opportunity=opportunity,
            reason=Reason.SPAM_SCAM,
        )
        assert report.target == opportunity
        assert report.status == Status.OPEN

    def test_neither_target_set_rejected(self):
        reporter = StudentFactory()
        with pytest.raises(IntegrityError):
            ModerationReport.objects.create(
                reporter=reporter, target_type=ModerationReport.TargetType.USER, reason=Reason.OTHER
            )

    def test_both_targets_set_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        with pytest.raises(IntegrityError):
            ModerationReport.objects.create(
                reporter=reporter,
                target_type=ModerationReport.TargetType.USER,
                opportunity=opportunity,
                reported_user=reporter,
                reason=Reason.OTHER,
            )

    def test_duplicate_active_report_rejected_at_database_level(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        ModerationReport.objects.create(
            reporter=reporter,
            target_type=ModerationReport.TargetType.OPPORTUNITY,
            opportunity=opportunity,
            reason=Reason.SPAM_SCAM,
        )
        with pytest.raises(IntegrityError):
            ModerationReport.objects.create(
                reporter=reporter,
                target_type=ModerationReport.TargetType.OPPORTUNITY,
                opportunity=opportunity,
                reason=Reason.SPAM_SCAM,
            )

    def test_different_reason_not_blocked_by_duplicate_constraint(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        ModerationReport.objects.create(
            reporter=reporter,
            target_type=ModerationReport.TargetType.OPPORTUNITY,
            opportunity=opportunity,
            reason=Reason.SPAM_SCAM,
        )
        # A different reason against the same target is not a duplicate.
        ModerationReport.objects.create(
            reporter=reporter,
            target_type=ModerationReport.TargetType.OPPORTUNITY,
            opportunity=opportunity,
            reason=Reason.FRAUD_DECEPTION,
        )

    def test_str(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = ModerationReport.objects.create(
            reporter=reporter,
            target_type=ModerationReport.TargetType.OPPORTUNITY,
            opportunity=opportunity,
            reason=Reason.SPAM_SCAM,
        )
        assert str(report.pk) in str(report)


# --- Services: report creation ---


@pytest.mark.django_db
class TestCreateOpportunityReport:
    def test_success(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = services.create_opportunity_report(reporter, opportunity, Reason.SPAM_SCAM)
        assert report.opportunity_id == opportunity.pk
        assert report.target_type == ModerationReport.TargetType.OPPORTUNITY

    def test_owning_employer_cannot_report_own_opportunity(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        with pytest.raises(services.SelfReportError):
            services.create_opportunity_report(employer.owner, opportunity, Reason.SPAM_SCAM)

    def test_duplicate_active_report_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        services.create_opportunity_report(reporter, opportunity, Reason.SPAM_SCAM)
        with pytest.raises(services.DuplicateReportError):
            services.create_opportunity_report(reporter, opportunity, Reason.SPAM_SCAM)

    def test_description_too_long_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        with pytest.raises(services.ReportValidationError):
            services.create_opportunity_report(
                reporter, opportunity, Reason.SPAM_SCAM, description="x" * 2001
            )

    def test_whitespace_only_description_treated_as_blank(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = services.create_opportunity_report(
            reporter, opportunity, Reason.SPAM_SCAM, description="   \n  "
        )
        assert report.description == ""

    def test_creation_writes_audit_log(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = services.create_opportunity_report(reporter, opportunity, Reason.SPAM_SCAM)
        assert AuditLog.objects.filter(
            target_type="ModerationReport",
            target_id=str(report.pk),
            action="moderation_report.created",
        ).exists()


@pytest.mark.django_db
class TestCreateUserReport:
    def test_cannot_report_self(self):
        student = StudentFactory()
        with pytest.raises(services.SelfReportError):
            services.create_user_report(student, student, Reason.HARASSMENT_ABUSE)

    def test_can_report_public_discoverable_student(self):
        profile = make_public_student()
        reporter = StudentFactory()
        report = services.create_user_report(reporter, profile.user, Reason.HARASSMENT_ABUSE)
        assert report.reported_user_id == profile.user.pk

    def test_cannot_report_private_unrelated_student(self):
        profile = make_private_student()
        reporter = StudentFactory()
        with pytest.raises(services.TargetNotAccessibleError):
            services.create_user_report(reporter, profile.user, Reason.HARASSMENT_ABUSE)

    def test_employer_reportable_by_applicant(self):
        employer = EmployerFactory()
        application = _application(employer)
        report = services.create_user_report(
            application.student, employer.owner, Reason.FRAUD_DECEPTION
        )
        assert report.reported_user_id == employer.owner_id

    def test_employer_reportable_by_anyone_via_public_opportunity(self):
        employer = EmployerFactory()
        publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = services.create_user_report(
            reporter, employer.owner, Reason.MISLEADING_OPPORTUNITY
        )
        assert report.reported_user_id == employer.owner_id

    def test_employer_not_reportable_without_any_relationship(self):
        employer = EmployerFactory()  # no opportunities, no applications
        reporter = StudentFactory()
        with pytest.raises(services.TargetNotAccessibleError):
            services.create_user_report(reporter, employer.owner, Reason.OTHER)


@pytest.mark.django_db
class TestCreateApplicationReport:
    def test_applicant_can_report(self):
        employer = EmployerFactory()
        application = _application(employer)
        report = services.create_application_report(
            application.student, application, Reason.INAPPROPRIATE_CONTENT
        )
        assert report.application_id == application.pk

    def test_owning_employer_can_report(self):
        employer = EmployerFactory()
        application = _application(employer)
        report = services.create_application_report(
            employer.owner, application, Reason.INAPPROPRIATE_CONTENT
        )
        assert report.application_id == application.pk

    def test_unrelated_student_cannot_report(self):
        employer = EmployerFactory()
        application = _application(employer)
        stranger = StudentFactory()
        with pytest.raises(services.TargetNotAccessibleError):
            services.create_application_report(stranger, application, Reason.OTHER)

    def test_unrelated_employer_cannot_report(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        application = _application(employer_a)
        with pytest.raises(services.TargetNotAccessibleError):
            services.create_application_report(employer_b.owner, application, Reason.OTHER)


@pytest.mark.django_db
class TestCreateExperienceReport:
    def test_participant_can_report(self):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        report = services.create_experience_report(
            participation.student, participation, Reason.HARASSMENT_ABUSE
        )
        assert report.experience_participation_id == participation.pk

    def test_owning_employer_can_report(self):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        report = services.create_experience_report(
            employer.owner, participation, Reason.HARASSMENT_ABUSE
        )
        assert report.experience_participation_id == participation.pk

    def test_unrelated_user_cannot_report(self):
        employer = EmployerFactory()
        participation = _experience_participation(employer)
        stranger = StudentFactory()
        with pytest.raises(services.TargetNotAccessibleError):
            services.create_experience_report(stranger, participation, Reason.OTHER)


@pytest.mark.django_db
class TestCreateMessageReport:
    def test_participant_can_report(self):
        employer = EmployerFactory()
        conversation, message = _conversation_with_message(employer)
        report = services.create_message_report(
            conversation.student, message, Reason.HARASSMENT_ABUSE
        )
        assert report.message_id == message.pk

    def test_other_participant_can_also_report(self):
        employer = EmployerFactory()
        conversation, message = _conversation_with_message(employer)
        report = services.create_message_report(employer.owner, message, Reason.HARASSMENT_ABUSE)
        assert report.message_id == message.pk

    def test_unrelated_student_cannot_report(self):
        employer = EmployerFactory()
        _, message = _conversation_with_message(employer)
        stranger = StudentFactory()
        with pytest.raises(services.TargetNotAccessibleError):
            services.create_message_report(stranger, message, Reason.OTHER)

    def test_unrelated_employer_cannot_report(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        _, message = _conversation_with_message(employer_a)
        with pytest.raises(services.TargetNotAccessibleError):
            services.create_message_report(employer_b.owner, message, Reason.OTHER)


@pytest.mark.django_db
class TestCreateConversationReport:
    def test_participant_can_report(self):
        employer = EmployerFactory()
        conversation, _ = _conversation_with_message(employer)
        report = services.create_conversation_report(
            conversation.student, conversation, Reason.HARASSMENT_ABUSE
        )
        assert report.conversation_id == conversation.pk

    def test_unrelated_user_cannot_report(self):
        employer = EmployerFactory()
        conversation, _ = _conversation_with_message(employer)
        stranger = StudentFactory()
        with pytest.raises(services.TargetNotAccessibleError):
            services.create_conversation_report(stranger, conversation, Reason.OTHER)


# --- Services: staff workflow ---


@pytest.mark.django_db
class TestClaimReport:
    def test_staff_can_claim_unclaimed_report(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        updated = services.claim_report(report, staff)
        assert updated.assigned_to_id == staff.pk
        assert updated.assigned_at is not None

    def test_second_staff_cannot_claim_already_claimed_report(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff_a = AdminFactory()
        staff_b = AdminFactory()
        services.claim_report(report, staff_a)
        with pytest.raises(services.AlreadyClaimedError):
            services.claim_report(report, staff_b)

    def test_same_staff_reclaiming_is_idempotent(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.claim_report(report, staff)
        services.claim_report(report, staff)  # no error

    def test_cannot_claim_closed_report(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        services.resolve_report(report, staff, "Handled.")
        with pytest.raises(services.InvalidTransitionError):
            services.claim_report(report, AdminFactory())

    def test_claim_writes_audit_log(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.claim_report(report, staff)
        assert AuditLog.objects.filter(
            target_type="ModerationReport",
            target_id=str(report.pk),
            action="moderation_report.claimed",
        ).exists()


@pytest.mark.django_db
class TestReviewWorkflow:
    def test_start_review_from_open(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        updated = services.start_review(report, staff)
        assert updated.status == Status.UNDER_REVIEW
        assert updated.assigned_to_id == staff.pk

    def test_start_review_twice_fails(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        with pytest.raises(services.InvalidTransitionError):
            services.start_review(report, staff)

    def test_start_review_blocked_for_report_claimed_by_someone_else(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff_a = AdminFactory()
        staff_b = AdminFactory()
        services.claim_report(report, staff_a)
        with pytest.raises(services.AlreadyClaimedError):
            services.start_review(report, staff_b)

    def test_resolve_requires_under_review(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        with pytest.raises(services.InvalidTransitionError):
            services.resolve_report(report, staff, "Handled.")

    def test_resolve_requires_reason(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        with pytest.raises(services.ReportValidationError):
            services.resolve_report(report, staff, "")

    def test_resolve_success(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        updated = services.resolve_report(report, staff, "No issue found.")
        assert updated.status == Status.RESOLVED
        assert updated.resolved_by_id == staff.pk
        assert updated.resolved_at is not None
        assert updated.resolution_reason == "No issue found."

    def test_dismiss_success(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        updated = services.dismiss_report(report, staff, "Not a violation.")
        assert updated.status == Status.DISMISSED

    def test_escalate_success_no_resolved_at(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        updated = services.escalate_report(report, staff, "Needs senior review.")
        assert updated.status == Status.ESCALATED
        assert updated.resolved_at is None

    def test_resolved_report_has_no_further_transition(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        services.resolve_report(report, staff, "Done.")
        with pytest.raises(services.InvalidTransitionError):
            services.dismiss_report(report, staff, "Changed my mind.")

    def test_escalated_report_has_no_further_transition(self):
        """Section 27 — escalation is a deliberate dead end this phase."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        services.escalate_report(report, staff, "Escalating.")
        with pytest.raises(services.InvalidTransitionError):
            services.resolve_report(report, staff, "Actually fine.")


@pytest.mark.django_db
class TestResolutionNotifications:
    def test_resolve_notifies_reporter(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = services.create_opportunity_report(reporter, opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        services.resolve_report(report, staff, "Handled internally, do not disclose details.")
        note = Notification.objects.get(
            recipient=reporter,
            notification_type=Notification.NotificationType.MODERATION_REPORT_RESOLVED,
        )
        assert "Handled internally" not in note.message
        assert "Handled internally" not in note.title

    def test_dismiss_notifies_reporter(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = services.create_opportunity_report(reporter, opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        services.dismiss_report(report, staff, "Not a violation.")
        assert Notification.objects.filter(
            recipient=reporter,
            notification_type=Notification.NotificationType.MODERATION_REPORT_DISMISSED,
        ).exists()

    def test_escalate_does_not_notify_reporter(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = services.create_opportunity_report(reporter, opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        services.escalate_report(report, staff, "Escalating.")
        assert not Notification.objects.filter(recipient=reporter).exists()

    def test_resolution_reason_never_in_notification(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = services.create_opportunity_report(reporter, opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        secret_reason = "Confidential staff-only detail XYZ123"
        services.resolve_report(report, staff, secret_reason)
        note = Notification.objects.get(recipient=reporter)
        assert secret_reason not in note.message
        assert secret_reason not in note.title


@pytest.mark.django_db
class TestInternalNotes:
    def test_add_note(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        updated = services.add_internal_note(report, staff, "Checked opportunity, looks fine.")
        assert "Checked opportunity" in updated.internal_notes

    def test_empty_note_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        with pytest.raises(services.ReportValidationError):
            services.add_internal_note(report, staff, "   ")

    def test_note_text_not_duplicated_into_audit_log(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        secret = "Extremely specific note text ABC999"
        services.add_internal_note(report, staff, secret)
        entry = AuditLog.objects.get(
            target_type="ModerationReport",
            target_id=str(report.pk),
            action="moderation_report.note_added",
        )
        assert secret not in str(entry.metadata)


@pytest.mark.django_db
class TestApplyModerationAction:
    def test_suspend_reported_user(self):
        target_profile = make_public_student()
        report = services.create_user_report(
            StudentFactory(), target_profile.user, Reason.HARASSMENT_ABUSE
        )
        staff = AdminFactory()
        services.suspend_reported_user(report, staff, "Confirmed harassment.")
        target_profile.user.refresh_from_db()
        assert target_profile.user.is_active is False

    def test_suspend_action_rejected_for_non_user_report(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        with pytest.raises(services.ModerationError):
            services.suspend_reported_user(report, staff, "reason")

    def test_disable_reported_opportunity(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(
            StudentFactory(), opportunity, Reason.MISLEADING_OPPORTUNITY
        )
        staff = AdminFactory()
        services.disable_reported_opportunity(report, staff, "Confirmed misleading.")
        opportunity.refresh_from_db()
        assert opportunity.is_disabled_by_staff is True

    def test_disable_action_rejected_for_non_opportunity_report(self):
        target_profile = make_public_student()
        report = services.create_user_report(StudentFactory(), target_profile.user, Reason.OTHER)
        staff = AdminFactory()
        with pytest.raises(services.ModerationError):
            services.disable_reported_opportunity(report, staff, "reason")

    def test_action_writes_audit_log(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.disable_reported_opportunity(report, staff, "reason")
        assert AuditLog.objects.filter(
            target_type="ModerationReport",
            target_id=str(report.pk),
            action="moderation_report.action_taken",
        ).exists()


@pytest.mark.django_db
class TestPrivateContentAccessAudit:
    def test_message_report_access_is_audited(self):
        employer = EmployerFactory()
        conversation, message = _conversation_with_message(employer)
        report = services.create_message_report(
            conversation.student, message, Reason.HARASSMENT_ABUSE
        )
        staff = AdminFactory()
        services.log_private_content_access(report, staff)
        assert AuditLog.objects.filter(
            actor=staff, action="moderation_report.private_content_viewed"
        ).exists()

    def test_opportunity_report_access_is_not_audited_as_private_content(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.log_private_content_access(report, staff)
        assert not AuditLog.objects.filter(
            action="moderation_report.private_content_viewed"
        ).exists()


@pytest.mark.django_db
class TestBoundedMessageContext:
    def test_context_bounded_to_small_window(self):
        from . import queries

        employer = EmployerFactory()
        application = _application(employer)
        conversation = messaging_services.get_or_create_application_conversation(
            application.student, application
        )
        for i in range(10):
            messaging_services.send_message(conversation, application.student, f"Message {i}")
        target_message = conversation.messages.order_by("pk")[5]
        context = queries.bounded_message_context(target_message, before=2, after=2)
        assert len(context) == 5
        assert context[2].pk == target_message.pk

    def test_conversation_context_bounded(self):
        from . import queries

        employer = EmployerFactory()
        application = _application(employer)
        conversation = messaging_services.get_or_create_application_conversation(
            application.student, application
        )
        for i in range(10):
            messaging_services.send_message(conversation, application.student, f"Message {i}")
        context = queries.bounded_conversation_context(conversation, limit=5)
        assert len(context) == 5


# --- API: report creation ---


@pytest.mark.django_db
class TestReportCreateAPI:
    def test_anonymous_cannot_create_report(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client = APIClient()
        response = client.post(
            reverse("api-moderation-report-create"),
            {"target_type": "opportunity", "target_id": opportunity.pk, "reason": "spam_scam"},
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_student_can_report_opportunity(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client = authed_client(StudentFactory())
        response = client.post(
            reverse("api-moderation-report-create"),
            {"target_type": "opportunity", "target_id": opportunity.pk, "reason": "spam_scam"},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["target_type"] == "opportunity"

    def test_cannot_report_staff_disabled_opportunity(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        opportunity.is_disabled_by_staff = True
        opportunity.save(update_fields=["is_disabled_by_staff"])
        client = authed_client(StudentFactory())
        response = client.post(
            reverse("api-moderation-report-create"),
            {"target_type": "opportunity", "target_id": opportunity.pk, "reason": "spam_scam"},
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_cannot_report_draft_opportunity(self):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer)  # never published
        client = authed_client(StudentFactory())
        response = client.post(
            reverse("api-moderation-report-create"),
            {"target_type": "opportunity", "target_id": opportunity.pk, "reason": "spam_scam"},
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_self_report_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-moderation-report-create"),
            {"target_type": "opportunity", "target_id": opportunity.pk, "reason": "spam_scam"},
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_cross_owner_application_report_404s(self):
        employer = EmployerFactory()
        application = _application(employer)
        stranger = StudentFactory()
        client = authed_client(stranger)
        response = client.post(
            reverse("api-moderation-report-create"),
            {"target_type": "application", "target_id": application.pk, "reason": "other"},
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_message_report_by_participant_succeeds(self):
        employer = EmployerFactory()
        conversation, message = _conversation_with_message(employer)
        client = authed_client(conversation.student)
        response = client.post(
            reverse("api-moderation-report-create"),
            {"target_type": "message", "target_id": message.pk, "reason": "harassment_abuse"},
        )
        assert response.status_code == status.HTTP_201_CREATED

    def test_unrelated_user_cannot_report_message(self):
        employer = EmployerFactory()
        _, message = _conversation_with_message(employer)
        stranger = StudentFactory()
        client = authed_client(stranger)
        response = client.post(
            reverse("api-moderation-report-create"),
            {"target_type": "message", "target_id": message.pk, "reason": "harassment_abuse"},
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_duplicate_report_via_api_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        client = authed_client(student)
        client.post(
            reverse("api-moderation-report-create"),
            {"target_type": "opportunity", "target_id": opportunity.pk, "reason": "spam_scam"},
        )
        response = client.post(
            reverse("api-moderation-report-create"),
            {"target_type": "opportunity", "target_id": opportunity.pk, "reason": "spam_scam"},
        )
        assert response.status_code == status.HTTP_409_CONFLICT

    def test_spoofed_reporter_field_has_no_effect(self):
        """There is no `reporter` field on the create serializer at all —
        the reporter is always `request.user`."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        other_student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-moderation-report-create"),
            {
                "target_type": "opportunity",
                "target_id": opportunity.pk,
                "reason": "spam_scam",
                "reporter": other_student.pk,
                "reporter_id": other_student.pk,
            },
        )
        assert response.status_code == status.HTTP_201_CREATED
        report = ModerationReport.objects.get(pk=response.data["id"])
        assert report.reporter_id == student.pk

    def test_invalid_reason_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client = authed_client(StudentFactory())
        response = client.post(
            reverse("api-moderation-report-create"),
            {
                "target_type": "opportunity",
                "target_id": opportunity.pk,
                "reason": "not_a_real_reason",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestMyReportsAPI:
    def test_anonymous_cannot_list(self):
        client = APIClient()
        response = client.get(reverse("api-my-moderation-report-list"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_reporter_sees_only_own_reports(self):
        employer = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer, title="A"))
        opportunity_b = publish(make_publishable_opportunity(employer, title="B"))
        student_a = StudentFactory()
        student_b = StudentFactory()
        services.create_opportunity_report(student_a, opportunity_a, Reason.OTHER)
        services.create_opportunity_report(student_b, opportunity_b, Reason.OTHER)
        client = authed_client(student_a)
        response = client.get(reverse("api-my-moderation-report-list"))
        assert response.data["count"] == 1

    def test_reporter_view_never_includes_staff_fields(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        reporter = StudentFactory()
        report = services.create_opportunity_report(reporter, opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.add_internal_note(report, staff, "Secret staff note")
        client = authed_client(reporter)
        response = client.get(reverse("api-my-moderation-report-detail", args=[report.pk]))
        payload = str(response.data)
        assert "internal_notes" not in response.data
        assert "Secret staff note" not in payload
        assert "assigned_to" not in response.data

    def test_cross_reporter_access_404s(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student_a = StudentFactory()
        student_b = StudentFactory()
        report = services.create_opportunity_report(student_a, opportunity, Reason.OTHER)
        client = authed_client(student_b)
        response = client.get(reverse("api-my-moderation-report-detail", args=[report.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND


# --- API: staff ---


@pytest.mark.django_db
class TestModerationQueueAPI:
    def test_anonymous_cannot_access_queue(self):
        client = APIClient()
        response = client.get(reverse("api-admin-moderation-report-list"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_student_cannot_access_queue(self):
        client = authed_client(StudentFactory())
        response = client.get(reverse("api-admin-moderation-report-list"))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_employer_cannot_access_queue(self):
        client = authed_client(EmployerFactory().owner)
        response = client.get(reverse("api-admin-moderation-report-list"))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_staff_can_list_reports(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client = authed_client(AdminFactory())
        response = client.get(reverse("api-admin-moderation-report-list"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 1

    def test_default_queue_excludes_resolved(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        services.resolve_report(report, staff, "Done.")
        client = authed_client(staff)
        response = client.get(reverse("api-admin-moderation-report-list"))
        assert response.data["count"] == 0

    def test_explicit_resolved_filter_shows_resolved(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        services.resolve_report(report, staff, "Done.")
        client = authed_client(staff)
        response = client.get(reverse("api-admin-moderation-report-list"), {"status": "resolved"})
        assert response.data["count"] == 1


@pytest.mark.django_db
class TestModerationReportDetailAPI:
    def test_staff_detail_includes_staff_fields(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.add_internal_note(report, staff, "Investigated, looks fine.")
        client = authed_client(staff)
        response = client.get(reverse("api-admin-moderation-report-detail", args=[report.pk]))
        assert "Investigated" in response.data["internal_notes"]

    def test_message_report_detail_includes_bounded_context(self):
        employer = EmployerFactory()
        conversation, message = _conversation_with_message(employer)
        report = services.create_message_report(
            conversation.student, message, Reason.HARASSMENT_ABUSE
        )
        client = authed_client(AdminFactory())
        response = client.get(reverse("api-admin-moderation-report-detail", args=[report.pk]))
        assert "message_context" in response.data
        assert len(response.data["message_context"]) == 1

    def test_message_report_access_is_audited(self):
        employer = EmployerFactory()
        conversation, message = _conversation_with_message(employer)
        report = services.create_message_report(
            conversation.student, message, Reason.HARASSMENT_ABUSE
        )
        staff = AdminFactory()
        client = authed_client(staff)
        client.get(reverse("api-admin-moderation-report-detail", args=[report.pk]))
        assert AuditLog.objects.filter(
            actor=staff, action="moderation_report.private_content_viewed"
        ).exists()

    def test_message_context_does_not_leak_unrelated_conversation(self):
        """Staff cannot browse an arbitrary conversation through the
        report-detail endpoint — only the reported message's own
        conversation is ever queried, with no client-controllable
        conversation/page parameter."""
        employer = EmployerFactory()
        conversation_a, message_a = _conversation_with_message(employer, body="In conversation A")
        conversation_b, message_b = _conversation_with_message(employer, body="In conversation B")
        report = services.create_message_report(
            conversation_a.student, message_a, Reason.HARASSMENT_ABUSE
        )
        client = authed_client(AdminFactory())
        response = client.get(reverse("api-admin-moderation-report-detail", args=[report.pk]))
        bodies = [row["body"] for row in response.data["message_context"]]
        assert "In conversation B" not in bodies


@pytest.mark.django_db
class TestStaffActionAPI:
    def test_claim_via_api(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        client = authed_client(staff)
        response = client.post(reverse("api-admin-moderation-report-claim", args=[report.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["assigned_to_username"] == staff.username

    def test_start_review_via_api(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-moderation-report-start-review", args=[report.pk])
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "under_review"

    def test_resolve_requires_reason_via_api(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        client = authed_client(staff)
        response = client.post(
            reverse("api-admin-moderation-report-resolve", args=[report.pk]), {"reason": ""}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_resolve_via_api(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        staff = AdminFactory()
        services.start_review(report, staff)
        client = authed_client(staff)
        response = client.post(
            reverse("api-admin-moderation-report-resolve", args=[report.pk]),
            {"reason": "Investigated and handled."},
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "resolved"

    def test_status_spoofing_via_api_is_ignored(self):
        """The resolve/dismiss/escalate endpoints only ever accept a
        `reason` field — there is no `status` field a client could set
        directly, and the service layer enforces the state machine
        regardless of what's posted."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-moderation-report-resolve", args=[report.pk]),
            {"reason": "Trying to skip review", "status": "resolved", "assigned_to": 999},
        )
        # Still fails: resolve is invalid from OPEN regardless of what
        # else was in the request body.
        assert response.status_code == status.HTTP_409_CONFLICT

    def test_non_staff_cannot_perform_actions(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client = authed_client(StudentFactory())
        response = client.post(reverse("api-admin-moderation-report-claim", args=[report.pk]))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_suspend_user_action_via_api(self):
        target_profile = make_public_student()
        report = services.create_user_report(
            StudentFactory(), target_profile.user, Reason.HARASSMENT_ABUSE
        )
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-moderation-report-action", args=[report.pk, "suspend_user"]),
            {"reason": "Confirmed."},
        )
        assert response.status_code == status.HTTP_200_OK
        target_profile.user.refresh_from_db()
        assert target_profile.user.is_active is False

    def test_disable_opportunity_action_via_api(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-moderation-report-action", args=[report.pk, "disable_opportunity"]),
            {"reason": "Confirmed."},
        )
        assert response.status_code == status.HTTP_200_OK
        opportunity.refresh_from_db()
        assert opportunity.is_disabled_by_staff is True

    def test_note_via_api(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        report = services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-moderation-report-note", args=[report.pk]),
            {"note": "Looking into it."},
        )
        assert response.status_code == status.HTTP_200_OK
        assert "Looking into it" in response.data["internal_notes"]


# --- Performance ---


@pytest.mark.django_db
class TestPerformance:
    def test_queue_list_is_not_n_plus_1(self):
        employer = EmployerFactory()
        for i in range(15):
            opportunity = publish(make_publishable_opportunity(employer, title=f"Role {i}"))
            services.create_opportunity_report(StudentFactory(), opportunity, Reason.OTHER)
        client = authed_client(AdminFactory())
        with CaptureQueriesContext(connection) as ctx:
            response = client.get(reverse("api-admin-moderation-report-list"))
        assert response.status_code == status.HTTP_200_OK
        assert len(ctx.captured_queries) < 10

    def test_my_reports_list_is_not_n_plus_1(self):
        employer = EmployerFactory()
        student = StudentFactory()
        for i in range(15):
            opportunity = publish(make_publishable_opportunity(employer, title=f"Role {i}"))
            services.create_opportunity_report(student, opportunity, Reason.OTHER)
        client = authed_client(student)
        with CaptureQueriesContext(connection) as ctx:
            response = client.get(reverse("api-my-moderation-report-list"))
        assert response.status_code == status.HTTP_200_OK
        assert len(ctx.captured_queries) < 10

    def test_report_detail_query_count_is_bounded(self):
        employer = EmployerFactory()
        conversation, message = _conversation_with_message(employer)
        report = services.create_message_report(
            conversation.student, message, Reason.HARASSMENT_ABUSE
        )
        client = authed_client(AdminFactory())
        with CaptureQueriesContext(connection) as ctx:
            response = client.get(reverse("api-admin-moderation-report-detail", args=[report.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert len(ctx.captured_queries) < 10

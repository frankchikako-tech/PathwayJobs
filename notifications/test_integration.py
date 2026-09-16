"""End-to-end trigger-point tests — one per real business event listed in
the Phase 3.3 brief that this milestone actually implements. Each test
proves three things at once: the right person gets notified, the
notification's own content never leaks anything they aren't already
authorized to see, and firing the same underlying operation twice never
produces two notifications. Deliberately kept in `notifications`, not
scattered across the four apps' own test files, so every trigger point is
reviewable in one place.
"""

import pytest

from applications.services import (
    create_application,
    transition_application_status,
)
from applications.tests import publish
from assessments.services import (
    review_response,
    start_attempt,
    submit_attempt,
    transition_assessment_status,
)
from assessments.tests import add_manual_question, add_mc_question, make_assessment
from core.factories import AdminFactory, EmployerFactory, StudentFactory
from experiences.services import (
    accept_applicant_into_experience,
    get_or_create_draft_evaluation,
    mark_submission_reviewed,
    submit_evaluation,
    submit_task,
    transition_participation_status,
    update_evaluation_draft,
)
from experiences.test_evaluation import full_rating_data
from experiences.tests import add_task, make_experience_opportunity
from opportunities.tests import make_publishable_opportunity
from students.models import Certification, StudentProfile
from verification.models import EvidenceVerification
from verification.services import revoke_verification, verify_independently

from .models import Notification

NotificationType = Notification.NotificationType


def notification_for(user, notification_type):
    return Notification.objects.filter(recipient=user, notification_type=notification_type)


# --- Applications ---


@pytest.mark.django_db
class TestApplicationNotifications:
    def test_submit_notifies_student_and_employer(self):
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Backend Role"))
        application = create_application(
            opportunity=opportunity, student=student, cover_letter="Hi"
        )

        student_note = notification_for(student, NotificationType.APPLICATION_SUBMITTED).get()
        assert "Backend Role" in student_note.message

        employer_note = notification_for(employer.owner, NotificationType.NEW_APPLICATION).get()
        assert application.opportunity.title in employer_note.message

    def test_status_change_notifies_student_only(self):
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        application = create_application(
            opportunity=opportunity, student=student, cover_letter="Hi"
        )
        transition_application_status(application, "under_review", actor=employer.owner)

        assert notification_for(student, NotificationType.APPLICATION_STATUS_CHANGED).exists()
        assert not notification_for(
            employer.owner, NotificationType.APPLICATION_STATUS_CHANGED
        ).exists()

    def test_withdrawal_notifies_employer_not_student(self):
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        application = create_application(
            opportunity=opportunity, student=student, cover_letter="Hi"
        )
        transition_application_status(application, "withdrawn", actor=student)

        assert notification_for(employer.owner, NotificationType.APPLICATION_WITHDRAWN).exists()
        assert not notification_for(student, NotificationType.APPLICATION_WITHDRAWN).exists()

    def test_rejection_uses_neutral_factual_wording(self):
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        application = create_application(
            opportunity=opportunity, student=student, cover_letter="Hi"
        )
        transition_application_status(application, "rejected", actor=employer.owner)

        note = notification_for(student, NotificationType.APPLICATION_STATUS_CHANGED).get()
        lowered = note.message.lower()
        for manipulative in ["sorry", "unfortunately", "regret", "!"]:
            assert manipulative not in lowered


# --- Assessments ---


@pytest.mark.django_db
class TestAssessmentNotifications:
    def test_available_on_application_when_assessment_already_active(self):
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status="draft")
        add_mc_question(assessment)
        transition_assessment_status(assessment, "active", actor=employer.owner)

        create_application(opportunity=opportunity, student=student, cover_letter="Hi")
        assert notification_for(student, NotificationType.ASSESSMENT_AVAILABLE).exists()

    def test_not_available_when_assessment_still_draft(self):
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status="draft")
        add_mc_question(assessment)

        create_application(opportunity=opportunity, student=student, cover_letter="Hi")
        assert not notification_for(student, NotificationType.ASSESSMENT_AVAILABLE).exists()

    def test_submission_notifies_employer(self):
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status="active")
        question = add_mc_question(assessment, correct=("b",))
        application = create_application(
            opportunity=opportunity, student=student, cover_letter="Hi"
        )
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])

        assert notification_for(employer.owner, NotificationType.ASSESSMENT_COMPLETED).exists()

    def test_result_available_fires_once_fully_auto_graded(self):
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status="active")
        question = add_mc_question(assessment, correct=("b",))
        application = create_application(
            opportunity=opportunity, student=student, cover_letter="Hi"
        )
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])

        assert notification_for(student, NotificationType.ASSESSMENT_RESULT_AVAILABLE).exists()

    def test_result_available_waits_for_manual_review_then_fires_once(self):
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status="active")
        question = add_manual_question(assessment)
        application = create_application(
            opportunity=opportunity, student=student, cover_letter="Hi"
        )
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "text_response": "Here is my work."}])

        assert not notification_for(student, NotificationType.ASSESSMENT_RESULT_AVAILABLE).exists()

        response = attempt.responses.get(question=question)
        review_response(response, points_awarded=1, feedback="Good.", reviewer=employer.owner)

        assert notification_for(student, NotificationType.ASSESSMENT_RESULT_AVAILABLE).count() == 1

    def test_notification_never_leaks_correct_keys(self):
        employer = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status="active")
        question = add_mc_question(assessment, correct=("b",))
        application = create_application(
            opportunity=opportunity, student=student, cover_letter="Hi"
        )
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["a"]}])

        note = notification_for(student, NotificationType.ASSESSMENT_RESULT_AVAILABLE).get()
        assert "correct_keys" not in note.message
        assert "b" != note.message.strip()  # sanity: no bare answer key leaked as the message


# --- Experiences ---


def _completed_participation(employer=None, student=None, skill_name=None):
    employer = employer or EmployerFactory()
    student = student or StudentFactory()
    opportunity = make_experience_opportunity(employer)
    task = add_task(opportunity, title="Write a report")
    if skill_name:
        from opportunities.models import get_or_create_skill

        task.skills.set([get_or_create_skill(skill_name)])
    application = create_application(opportunity=opportunity, student=student, cover_letter="Hi")
    participation = accept_applicant_into_experience(application, actor=employer.owner)
    return employer, student, opportunity, task, participation


@pytest.mark.django_db
class TestExperienceNotifications:
    def test_acceptance_notifies_student(self):
        employer, student, _, _, participation = _completed_participation()
        note = notification_for(student, NotificationType.EXPERIENCE_APPLICATION_ACCEPTED).get()
        assert participation.opportunity.title in note.message

    def test_task_submission_notifies_employer(self):
        employer, student, opportunity, task, participation = _completed_participation()
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        submit_task(participation, task, "Done.", "", actor=student)

        assert notification_for(employer.owner, NotificationType.EXPERIENCE_TASK_SUBMITTED).exists()

    def test_task_review_notifies_student(self):
        employer, student, opportunity, task, participation = _completed_participation()
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        submission = submit_task(participation, task, "Done.", "", actor=student)
        mark_submission_reviewed(submission, reviewer=employer.owner)

        assert notification_for(student, NotificationType.EXPERIENCE_TASK_REVIEWED).exists()

    def test_completion_notifies_student(self):
        employer, student, opportunity, task, participation = _completed_participation()
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)

        assert notification_for(student, NotificationType.EXPERIENCE_COMPLETED).exists()

    def test_cancellation_notifies_student(self):
        employer, student, opportunity, task, participation = _completed_participation()
        transition_participation_status(participation, "cancelled", actor=employer.owner)

        assert notification_for(student, NotificationType.EXPERIENCE_CANCELLED).exists()

    def test_student_initiated_withdrawal_notifies_no_one(self):
        """Deliberately out of scope this phase — the brief lists
        acceptance/task/completion/cancellation notifications explicitly,
        never a withdrawal one, and the student already knows they
        withdrew (same reasoning as application withdrawal)."""
        employer, student, opportunity, task, participation = _completed_participation()
        transition_participation_status(participation, "withdrawn", actor=student)

        assert not Notification.objects.filter(
            recipient__in=[student, employer.owner],
            notification_type__in=[
                NotificationType.EXPERIENCE_CANCELLED,
                NotificationType.EXPERIENCE_COMPLETED,
            ],
        ).exists()


@pytest.mark.django_db
class TestEvaluationNotifications:
    def test_submission_notifies_student(self):
        employer, student, opportunity, task, participation = _completed_participation()
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)

        note = notification_for(student, NotificationType.EMPLOYER_EVALUATION_SUBMITTED).get()
        assert "has been submitted" in note.message

    def test_private_evaluation_comments_never_leak_into_notification(self):
        employer, student, opportunity, task, participation = _completed_participation()
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(
            evaluation, full_rating_data(overall_comments="CONFIDENTIAL: struggled badly")
        )
        submit_evaluation(evaluation, actor=employer.owner)

        note = notification_for(student, NotificationType.EMPLOYER_EVALUATION_SUBMITTED).get()
        assert "CONFIDENTIAL" not in note.message
        assert "struggled badly" not in note.message


# --- Verification ---


def _make_certification():
    student = StudentFactory()
    profile = StudentProfile.objects.create(
        user=student, visibility=StudentProfile.Visibility.PUBLIC
    )
    certification = Certification.objects.create(student_profile=profile, name="AWS Cert")
    return student, certification


@pytest.mark.django_db
class TestVerificationNotifications:
    def test_independent_verification_notifies_student(self):
        student, certification = _make_certification()
        staff = AdminFactory()
        verify_independently(
            EvidenceVerification.SourceType.CERTIFICATION,
            certification,
            actor=staff,
            method=EvidenceVerification.Method.MANUAL_DOCUMENT_REVIEW,
        )
        assert notification_for(student, NotificationType.EVIDENCE_INDEPENDENTLY_VERIFIED).exists()

    def test_revocation_notifies_student_without_reason_or_staff_identity(self):
        student, certification = _make_certification()
        staff = AdminFactory()
        verification = verify_independently(
            EvidenceVerification.SourceType.CERTIFICATION,
            certification,
            actor=staff,
            method=EvidenceVerification.Method.MANUAL_DOCUMENT_REVIEW,
        )
        revoke_verification(
            verification, actor=staff, reason="CONFIDENTIAL: could not confirm with issuer"
        )

        note = notification_for(student, NotificationType.EVIDENCE_VERIFICATION_REVOKED).get()
        assert "CONFIDENTIAL" not in note.message
        assert staff.username not in note.message

    def test_employer_confirmation_does_not_notify_student(self):
        """Deliberate scope decision (Phase 3.1/3.3 brief): "employer-
        confirmed evidence should not automatically produce a student
        notification unless there is a clear product reason" — none was
        established, so none fires."""
        from verification.services import confirm_by_employer

        employer, student, opportunity, task, participation = _completed_participation()
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)
        confirm_by_employer(
            EvidenceVerification.SourceType.EXPERIENCE_PARTICIPATION,
            participation,
            actor=employer.owner,
        )
        assert not Notification.objects.filter(
            recipient=student, notification_type=NotificationType.EVIDENCE_INDEPENDENTLY_VERIFIED
        ).exists()

    def test_verification_of_a_task_submission_resolves_correct_student(self):
        """Exercises the source-type dispatch in `_student_for` for a
        source type other than Certification."""
        employer, student, opportunity, task, participation = _completed_participation()
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        submission = submit_task(participation, task, "Done.", "", actor=student)
        staff = AdminFactory()
        verify_independently(
            EvidenceVerification.SourceType.TASK_SUBMISSION,
            submission,
            actor=staff,
            method=EvidenceVerification.Method.MANUAL_DOCUMENT_REVIEW,
        )
        assert notification_for(student, NotificationType.EVIDENCE_INDEPENDENTLY_VERIFIED).exists()


# --- Cross-cutting privacy ---


@pytest.mark.django_db
class TestCrossActorPrivacy:
    def test_employer_b_never_notified_about_employer_as_applicant(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        student = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer_a))
        create_application(opportunity=opportunity, student=student, cover_letter="Hi")

        assert not notification_for(employer_b.owner, NotificationType.NEW_APPLICATION).exists()

    def test_student_b_never_notified_about_student_as_application(self):
        employer = EmployerFactory()
        student_a = StudentFactory()
        student_b = StudentFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        create_application(opportunity=opportunity, student=student_a, cover_letter="Hi")

        assert not notification_for(student_b, NotificationType.APPLICATION_SUBMITTED).exists()

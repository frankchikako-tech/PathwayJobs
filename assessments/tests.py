import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.services import create_application
from applications.tests import publish
from assessments.models import Assessment, AssessmentAttempt, AssessmentQuestion, AssessmentResponse
from assessments.services import (
    AlreadySubmittedError,
    InvalidAssessmentStateError,
    InvalidTransitionError,
    MissingRequiredAnswersError,
    NotActivatableError,
    NotEligibleForAssessmentError,
    QuestionsFrozenError,
    eligibility_reasons,
    ensure_questions_editable,
    review_response,
    start_attempt,
    submit_attempt,
    transition_assessment_status,
)
from core.factories import EmployerFactory, StudentFactory
from opportunities.tests import make_publishable_opportunity

Status = Assessment.Status
QType = AssessmentQuestion.QuestionType


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_assessment(opportunity, **overrides):
    defaults = dict(title="Python Fundamentals", instructions="Answer honestly.")
    defaults.update(overrides)
    return Assessment.objects.create(opportunity=opportunity, **defaults)


def add_mc_question(assessment, options=(("a", "3"), ("b", "4")), correct=("b",), **overrides):
    defaults = dict(
        text="What is 2+2?",
        question_type=QType.MULTIPLE_CHOICE,
        points=1,
        required=True,
        options=[{"key": k, "text": t} for k, t in options],
        correct_keys=list(correct),
    )
    defaults.update(overrides)
    defaults.setdefault("order", assessment.questions.count())
    return AssessmentQuestion.objects.create(assessment=assessment, **defaults)


def add_ms_question(
    assessment,
    options=(("a", "Red"), ("b", "Blue"), ("c", "Green")),
    correct=("a", "c"),
    **overrides,
):
    defaults = dict(
        text="Pick the primary colors shown.",
        question_type=QType.MULTIPLE_SELECT,
        points=2,
        required=True,
        options=[{"key": k, "text": t} for k, t in options],
        correct_keys=list(correct),
    )
    defaults.update(overrides)
    defaults.setdefault("order", assessment.questions.count())
    return AssessmentQuestion.objects.create(assessment=assessment, **defaults)


def add_manual_question(assessment, question_type=QType.SHORT_ANSWER, **overrides):
    defaults = dict(text="Describe your approach.", points=5, required=True)
    defaults.update(overrides)
    defaults.setdefault("order", assessment.questions.count())
    return AssessmentQuestion.objects.create(
        assessment=assessment, question_type=question_type, **defaults
    )


def apply(opportunity, student):
    return create_application(
        opportunity=opportunity, student=student, cover_letter="I'd love this."
    )


@pytest.mark.django_db
class TestAssessmentModel:
    def test_has_attempts_false_until_first_attempt(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        assert assessment.has_attempts is False

        student = StudentFactory()
        application = apply(opportunity, student)
        AssessmentAttempt.objects.create(
            assessment=assessment, application=application, student=student
        )
        assert assessment.has_attempts is True

    def test_missing_requirements_for_activation(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        assert "Add at least one question before activating." in (
            assessment.missing_requirements_for_activation()
        )
        add_mc_question(assessment)
        assert assessment.missing_requirements_for_activation() == []

    def test_total_points_sums_all_questions(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        add_mc_question(assessment, points=3)
        add_manual_question(assessment, points=5)
        assert assessment.total_points() == 8

    def test_one_assessment_per_opportunity(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        make_assessment(opportunity)
        with pytest.raises(IntegrityError):
            make_assessment(opportunity)


@pytest.mark.django_db
class TestAssessmentQuestionModel:
    def test_multiple_choice_requires_exactly_one_correct(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        question = AssessmentQuestion(
            assessment=assessment,
            question_type=QType.MULTIPLE_CHOICE,
            text="Q",
            options=[{"key": "a", "text": "1"}, {"key": "b", "text": "2"}],
            correct_keys=["a", "b"],
        )
        with pytest.raises(ValidationError):
            question.clean()

    def test_multiple_select_requires_at_least_one_correct(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        question = AssessmentQuestion(
            assessment=assessment,
            question_type=QType.MULTIPLE_SELECT,
            text="Q",
            options=[{"key": "a", "text": "1"}, {"key": "b", "text": "2"}],
            correct_keys=[],
        )
        with pytest.raises(ValidationError):
            question.clean()

    def test_requires_at_least_two_options(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        question = AssessmentQuestion(
            assessment=assessment,
            question_type=QType.MULTIPLE_CHOICE,
            text="Q",
            options=[{"key": "a", "text": "1"}],
            correct_keys=["a"],
        )
        with pytest.raises(ValidationError):
            question.clean()

    def test_short_answer_needs_no_options(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        question = AssessmentQuestion(
            assessment=assessment, question_type=QType.SHORT_ANSWER, text="Explain."
        )
        question.clean()  # should not raise


@pytest.mark.django_db
class TestAssessmentStatusTransitions:
    def test_cannot_activate_without_questions(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        with pytest.raises(NotActivatableError):
            transition_assessment_status(assessment, Status.ACTIVE, actor=employer.owner)

    def test_activate_then_deactivate_then_reactivate(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        add_mc_question(assessment)

        transition_assessment_status(assessment, Status.ACTIVE, actor=employer.owner)
        assessment.refresh_from_db()
        assert assessment.status == Status.ACTIVE

        transition_assessment_status(assessment, Status.INACTIVE, actor=employer.owner)
        assessment.refresh_from_db()
        assert assessment.status == Status.INACTIVE

        transition_assessment_status(assessment, Status.ACTIVE, actor=employer.owner)
        assessment.refresh_from_db()
        assert assessment.status == Status.ACTIVE

    def test_invalid_transition_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        add_mc_question(assessment)
        with pytest.raises(InvalidTransitionError):
            transition_assessment_status(assessment, Status.INACTIVE, actor=employer.owner)


@pytest.mark.django_db
class TestEnsureQuestionsEditable:
    def test_frozen_once_an_attempt_exists(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        start_attempt(assessment, application, student)

        with pytest.raises(QuestionsFrozenError):
            ensure_questions_editable(assessment)

    def test_editable_before_any_attempt(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        ensure_questions_editable(assessment)  # should not raise


@pytest.mark.django_db
class TestEligibilityAndStartAttempt:
    def test_eligible_student_can_start(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        assert eligibility_reasons(assessment, application, student) == []
        attempt = start_attempt(assessment, application, student)
        assert attempt.status == AssessmentAttempt.Status.IN_PROGRESS

    def test_inactive_assessment_not_eligible(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.DRAFT)
        student = StudentFactory()
        application = apply(opportunity, student)
        reasons = eligibility_reasons(assessment, application, student)
        assert reasons

    def test_wrong_students_application_not_eligible(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        student_a = StudentFactory()
        student_b = StudentFactory()
        application_a = apply(opportunity, student_a)
        with pytest.raises(NotEligibleForAssessmentError):
            start_attempt(assessment, application_a, student_b)

    def test_application_for_different_opportunity_not_eligible(self):
        employer = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer, title="A"))
        opportunity_b = publish(make_publishable_opportunity(employer, title="B"))
        assessment = make_assessment(opportunity_a, status=Status.ACTIVE)
        add_mc_question(assessment)
        student = StudentFactory()
        application_b = apply(opportunity_b, student)
        with pytest.raises(NotEligibleForAssessmentError):
            start_attempt(assessment, application_b, student)

    def test_withdrawn_application_not_eligible(self):
        from applications.services import transition_application_status

        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        transition_application_status(application, application.Status.WITHDRAWN, actor=student)
        with pytest.raises(NotEligibleForAssessmentError):
            start_attempt(assessment, application, student)

    def test_starting_twice_resumes_the_same_in_progress_attempt(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt1 = start_attempt(assessment, application, student)
        attempt2 = start_attempt(assessment, application, student)
        assert attempt1.pk == attempt2.pk

    def test_cannot_start_again_after_submission(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])
        with pytest.raises(AlreadySubmittedError):
            start_attempt(assessment, application, student)


@pytest.mark.django_db
class TestSubmitAttemptGrading:
    def test_multiple_choice_correct_scores_full_points(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE, passing_score=50)
        question = add_mc_question(assessment, points=4, correct=("b",))
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)

        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])
        attempt.refresh_from_db()
        assert attempt.status == AssessmentAttempt.Status.SUBMITTED
        assert attempt.score == 4
        assert attempt.max_score == 4
        assert attempt.percentage == 100
        assert attempt.passed is True
        assert attempt.graded_at is not None

    def test_multiple_choice_incorrect_scores_zero(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE, passing_score=50)
        question = add_mc_question(assessment, points=4, correct=("b",))
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)

        submit_attempt(attempt, [{"question": question, "selected_keys": ["a"]}])
        attempt.refresh_from_db()
        assert attempt.score == 0
        assert attempt.passed is False

    def test_multiple_select_requires_exact_set_match(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_ms_question(assessment, points=3, correct=("a", "c"))
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)

        # Missing one of the two correct keys -> zero, no partial credit.
        submit_attempt(attempt, [{"question": question, "selected_keys": ["a"]}])
        attempt.refresh_from_db()
        assert attempt.score == 0

    def test_multiple_select_exact_match_scores_full_points(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_ms_question(assessment, points=3, correct=("a", "c"))
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)

        submit_attempt(attempt, [{"question": question, "selected_keys": ["c", "a"]}])
        attempt.refresh_from_db()
        assert attempt.score == 3

    def test_manual_question_stays_pending_until_reviewed(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_manual_question(assessment, points=5)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)

        submit_attempt(
            attempt, [{"question": question, "text_response": "My approach was...", "link_url": ""}]
        )
        attempt.refresh_from_db()
        assert attempt.status == AssessmentAttempt.Status.SUBMITTED
        assert attempt.graded_at is None
        assert attempt.is_awaiting_review is True
        response = AssessmentResponse.objects.get(attempt=attempt, question=question)
        assert response.review_status == AssessmentResponse.ReviewStatus.PENDING
        assert response.points_awarded is None

    def test_mixed_auto_and_manual_only_finalizes_after_review(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE, passing_score=50)
        mc = add_mc_question(assessment, points=5, correct=("b",))
        manual = add_manual_question(assessment, points=5)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)

        submit_attempt(
            attempt,
            [
                {"question": mc, "selected_keys": ["b"]},
                {"question": manual, "text_response": "Answer", "link_url": ""},
            ],
        )
        attempt.refresh_from_db()
        assert attempt.graded_at is None  # manual response still pending

        response = AssessmentResponse.objects.get(attempt=attempt, question=manual)
        review_response(response, 5, "Great work.", reviewer=employer.owner)
        attempt.refresh_from_db()
        assert attempt.graded_at is not None
        assert attempt.score == 10
        assert attempt.max_score == 10
        assert attempt.passed is True

    def test_required_question_left_unanswered_blocks_submission(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment, required=True)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)

        with pytest.raises(MissingRequiredAnswersError):
            submit_attempt(attempt, [])

    def test_optional_question_may_be_left_unanswered(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment, required=False)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)

        submit_attempt(attempt, [])  # should not raise
        attempt.refresh_from_db()
        assert attempt.status == AssessmentAttempt.Status.SUBMITTED

    def test_cannot_resubmit_a_submitted_attempt(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])

        with pytest.raises(InvalidAssessmentStateError):
            submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])

    def test_score_is_never_taken_from_client_input(self):
        """The `answers` payload has no score/points_awarded field at all —
        this test proves grading is 100% server-derived by passing an
        obviously-wrong answer and confirming it scores zero regardless."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE, passing_score=1)
        question = add_mc_question(assessment, points=100, correct=("b",))
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)

        submit_attempt(attempt, [{"question": question, "selected_keys": ["a"]}])
        attempt.refresh_from_db()
        assert attempt.score == 0
        assert attempt.passed is False


@pytest.mark.django_db
class TestReviewResponse:
    def test_points_must_be_within_question_range(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_manual_question(assessment, points=5)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "text_response": "x", "link_url": ""}])
        response = AssessmentResponse.objects.get(attempt=attempt, question=question)

        with pytest.raises(InvalidAssessmentStateError):
            review_response(response, 6, "", reviewer=employer.owner)

    def test_cannot_review_an_auto_graded_response(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])
        response = AssessmentResponse.objects.get(attempt=attempt, question=question)

        with pytest.raises(InvalidAssessmentStateError):
            review_response(response, 1, "", reviewer=employer.owner)


# --- Employer API ---


@pytest.mark.django_db
class TestEmployerAssessmentAPI:
    def test_employer_can_create_assessment_for_own_opportunity(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client = authed_client(employer.owner)

        response = client.post(
            reverse("api-my-assessment-detail", args=[opportunity.pk]),
            {"title": "Python Fundamentals", "instructions": "Answer all."},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert Assessment.objects.filter(opportunity=opportunity).exists()

    def test_employer_cannot_create_assessment_for_another_employers_opportunity(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(owner_employer))
        client = authed_client(other_employer.owner)

        response = client.post(
            reverse("api-my-assessment-detail", args=[opportunity.pk]), {"title": "X"}
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert not Assessment.objects.filter(opportunity=opportunity).exists()

    def test_student_cannot_create_assessment(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client = authed_client(StudentFactory())

        response = client.post(
            reverse("api-my-assessment-detail", args=[opportunity.pk]), {"title": "X"}
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_unauthenticated_cannot_create_assessment(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        client = APIClient()

        response = client.post(
            reverse("api-my-assessment-detail", args=[opportunity.pk]), {"title": "X"}
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_activation_blocked_without_questions(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        make_assessment(opportunity)
        client = authed_client(employer.owner)

        response = client.post(
            reverse("api-my-assessment-action", args=[opportunity.pk, "activate"])
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_activation_succeeds_with_a_question(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        add_mc_question(assessment)
        client = authed_client(employer.owner)

        response = client.post(
            reverse("api-my-assessment-action", args=[opportunity.pk, "activate"])
        )
        assert response.status_code == status.HTTP_200_OK
        assessment.refresh_from_db()
        assert assessment.status == Status.ACTIVE


@pytest.mark.django_db
class TestEmployerQuestionAPI:
    def test_employer_can_add_question(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        client = authed_client(employer.owner)

        response = client.post(
            reverse("api-my-assessment-question-list", args=[opportunity.pk]),
            {
                "question_type": "multiple_choice",
                "text": "2+2?",
                "points": 2,
                "required": True,
                "options": [{"key": "a", "text": "3"}, {"key": "b", "text": "4"}],
                "correct_keys": ["b"],
            },
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert assessment.questions.count() == 1

    def test_employer_can_edit_own_question(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        question = add_mc_question(assessment)
        client = authed_client(employer.owner)

        response = client.patch(
            reverse("api-my-assessment-question-detail", args=[opportunity.pk, question.pk]),
            {"text": "Updated question text"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        question.refresh_from_db()
        assert question.text == "Updated question text"

    def test_employer_cannot_edit_another_employers_question(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(owner_employer))
        assessment = make_assessment(opportunity)
        question = add_mc_question(assessment)
        client = authed_client(other_employer.owner)

        response = client.patch(
            reverse("api-my-assessment-question-detail", args=[opportunity.pk, question.pk]),
            {"text": "Hijacked"},
            format="json",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        question.refresh_from_db()
        assert question.text != "Hijacked"

    def test_student_cannot_modify_questions(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        question = add_mc_question(assessment)
        client = authed_client(StudentFactory())

        response = client.patch(
            reverse("api-my-assessment-question-detail", args=[opportunity.pk, question.pk]),
            {"text": "Hijacked"},
            format="json",
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_question_ordering_move_up_and_down(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity)
        q1 = add_mc_question(assessment, text="Q1")
        q2 = add_mc_question(assessment, text="Q2")
        client = authed_client(employer.owner)

        response = client.post(
            reverse("api-my-assessment-question-move", args=[opportunity.pk, q2.pk]),
            {"direction": "up"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        q1.refresh_from_db()
        q2.refresh_from_db()
        assert q2.order < q1.order

    def test_questions_frozen_once_attempt_exists(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        start_attempt(assessment, application, student)

        client = authed_client(employer.owner)
        response = client.patch(
            reverse("api-my-assessment-question-detail", args=[opportunity.pk, question.pk]),
            {"text": "Changed after attempt"},
            format="json",
        )
        assert response.status_code == status.HTTP_409_CONFLICT
        question.refresh_from_db()
        assert question.text != "Changed after attempt"

    def test_invalid_multiple_choice_options_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        make_assessment(opportunity)
        client = authed_client(employer.owner)

        response = client.post(
            reverse("api-my-assessment-question-list", args=[opportunity.pk]),
            {
                "question_type": "multiple_choice",
                "text": "Bad question",
                "points": 1,
                "options": [{"key": "a", "text": "Only one option"}],
                "correct_keys": ["a"],
            },
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST


# --- Student API ---


@pytest.mark.django_db
class TestStudentAssessmentAPI:
    def test_authorized_student_can_access(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        student = StudentFactory()
        apply(opportunity, student)
        client = authed_client(student)

        response = client.get(reverse("api-opportunity-assessment", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["title"] == assessment.title

    def test_unauthorized_student_without_application_cannot_access(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        client = authed_client(StudentFactory())

        response = client.get(reverse("api-opportunity-assessment", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_correct_keys_never_appear_in_student_response(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        start_attempt(assessment, application, student)
        client = authed_client(student)

        response = client.get(reverse("api-opportunity-assessment", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_200_OK
        body = str(response.content)
        assert "correct_keys" not in body

    def test_student_cannot_access_another_students_attempt(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_mc_question(assessment)
        student_a = StudentFactory()
        student_b = StudentFactory()
        application_a = apply(opportunity, student_a)
        attempt_a = start_attempt(assessment, application_a, student_a)
        submit_attempt(attempt_a, [{"question": question, "selected_keys": ["b"]}])

        apply(opportunity, student_b)
        client_b = authed_client(student_b)
        response = client_b.get(reverse("api-opportunity-assessment", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["attempt"] is None  # student B has no attempt of their own

    def test_student_can_start_and_submit(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE, passing_score=50)
        question = add_mc_question(assessment, points=1, correct=("b",))
        student = StudentFactory()
        apply(opportunity, student)
        client = authed_client(student)

        start_response = client.post(
            reverse("api-opportunity-assessment-start", args=[opportunity.pk])
        )
        assert start_response.status_code == status.HTTP_200_OK

        submit_response = client.post(
            reverse("api-opportunity-assessment-submit", args=[opportunity.pk]),
            {"responses": [{"question": question.pk, "selected_keys": ["b"]}]},
            format="json",
        )
        assert submit_response.status_code == status.HTTP_200_OK
        assert submit_response.data["passed"] is True
        assert submit_response.data["score"] == 1

    def test_required_question_missing_returns_400(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment, required=True)
        student = StudentFactory()
        apply(opportunity, student)
        client = authed_client(student)
        client.post(reverse("api-opportunity-assessment-start", args=[opportunity.pk]))

        response = client.post(
            reverse("api-opportunity-assessment-submit", args=[opportunity.pk]),
            {"responses": []},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_cannot_start_without_an_application(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        add_mc_question(assessment)
        client = authed_client(StudentFactory())

        response = client.post(reverse("api-opportunity-assessment-start", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_client_supplied_score_field_is_ignored(self):
        """Posting extra score/passed/points_awarded fields in the submit
        payload has no effect — grading only ever reads `question` and
        `selected_keys`/`text_response`/`link_url` from each entry."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE, passing_score=50)
        question = add_mc_question(assessment, points=1, correct=("b",))
        student = StudentFactory()
        apply(opportunity, student)
        client = authed_client(student)
        client.post(reverse("api-opportunity-assessment-start", args=[opportunity.pk]))

        response = client.post(
            reverse("api-opportunity-assessment-submit", args=[opportunity.pk]),
            {
                "responses": [
                    {
                        "question": question.pk,
                        "selected_keys": ["a"],  # wrong answer
                        "score": 999,
                        "points_awarded": 999,
                        "passed": True,
                    }
                ]
            },
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["score"] == 0
        assert response.data["passed"] is False


# --- Employer results API ---


@pytest.mark.django_db
class TestEmployerAssessmentResultAPI:
    def test_employer_sees_own_candidates_result(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])

        client = authed_client(employer.owner)
        response = client.get(
            reverse("api-employer-application-assessment", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["score"] == 1

    def test_employer_cannot_see_another_employers_candidate_result(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(owner_employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_mc_question(assessment)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])

        client = authed_client(other_employer.owner)
        response = client.get(
            reverse("api-employer-application-assessment", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_review_endpoint_grades_manual_response(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_manual_question(assessment, points=10)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(
            attempt, [{"question": question, "text_response": "My answer", "link_url": ""}]
        )
        response_obj = AssessmentResponse.objects.get(attempt=attempt, question=question)

        client = authed_client(employer.owner)
        response = client.post(
            reverse(
                "api-employer-assessment-response-review",
                args=[opportunity.pk, application.pk, response_obj.pk],
            ),
            {"points_awarded": 7, "feedback": "Solid answer."},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        response_obj.refresh_from_db()
        assert response_obj.points_awarded == 7
        assert response_obj.review_status == AssessmentResponse.ReviewStatus.REVIEWED

    def test_employer_cannot_review_another_employers_response(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(owner_employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        question = add_manual_question(assessment, points=10)
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "text_response": "x", "link_url": ""}])
        response_obj = AssessmentResponse.objects.get(attempt=attempt, question=question)

        client = authed_client(other_employer.owner)
        response = client.post(
            reverse(
                "api-employer-assessment-response-review",
                args=[opportunity.pk, application.pk, response_obj.pk],
            ),
            {"points_awarded": 10, "feedback": ""},
            format="json",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND


# --- Integration: existing flows unaffected ---


@pytest.mark.django_db
class TestIntegrationWithExistingFlows:
    def test_opportunity_without_assessment_still_works(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        client = authed_client(student)

        response = client.post(
            reverse("api-opportunity-apply", args=[opportunity.pk]),
            {"cover_letter": "Hello!"},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert getattr(opportunity, "assessment", None) is None

    def test_employer_applicant_list_unaffected_by_assessments(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        apply(opportunity, student)
        client = authed_client(employer.owner)

        response = client.get(reverse("api-employer-applicant-list", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 1


@pytest.mark.django_db
class TestPerformance:
    def test_employer_result_view_has_bounded_query_count(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assessment = make_assessment(opportunity, status=Status.ACTIVE)
        questions = [add_mc_question(assessment, text=f"Q{i}") for i in range(8)]
        student = StudentFactory()
        application = apply(opportunity, student)
        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": q, "selected_keys": ["b"]} for q in questions])

        client = authed_client(employer.owner)
        with CaptureQueriesContext(connection) as ctx:
            response = client.get(
                reverse(
                    "api-employer-application-assessment", args=[opportunity.pk, application.pk]
                )
            )
        assert response.status_code == status.HTTP_200_OK
        assert len(ctx.captured_queries) < 15

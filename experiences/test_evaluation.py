import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from experiences.models import ExperienceEvaluation, ExperienceEvaluationSkill
from experiences.services import (
    EvaluationLockedError,
    EvaluationNotEligibleError,
    InvalidSkillForEvaluationError,
    get_or_create_draft_evaluation,
    set_skill_ratings,
    submit_evaluation,
    transition_participation_status,
    update_evaluation_draft,
)
from experiences.tests import accept, add_task, make_experience_opportunity
from opportunities.models import get_or_create_skill
from opportunities.tests import make_publishable_opportunity

Status = ExperienceEvaluation.Status


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_completed_participation(employer, **overrides):
    opportunity = make_experience_opportunity(employer, **overrides)
    student = StudentFactory()
    participation = accept(opportunity, student)
    transition_participation_status(participation, "in_progress", actor=employer.owner)
    transition_participation_status(participation, "completed", actor=employer.owner)
    return participation


def full_rating_data(**overrides):
    data = dict(
        quality_of_work=4,
        reliability=4,
        communication=5,
        problem_solving=3,
        ability_to_learn=4,
        deadline_management=5,
        professionalism=5,
        overall_performance=4,
        would_work_again="yes",
        would_consider_hiring="maybe",
    )
    data.update(overrides)
    return data


# --- Model / service tests ---


@pytest.mark.django_db
class TestEvaluationEligibility:
    def test_cannot_create_for_in_progress_participation(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, "in_progress", actor=employer.owner)

        with pytest.raises(EvaluationNotEligibleError):
            get_or_create_draft_evaluation(participation)

    def test_cannot_create_for_accepted_participation(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())

        with pytest.raises(EvaluationNotEligibleError):
            get_or_create_draft_evaluation(participation)

    def test_cannot_create_for_withdrawn_participation(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, "withdrawn", actor=participation.student)

        with pytest.raises(EvaluationNotEligibleError):
            get_or_create_draft_evaluation(participation)

    def test_can_create_for_completed_participation(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        assert evaluation.status == Status.DRAFT
        assert evaluation.participation_id == participation.pk


@pytest.mark.django_db
class TestEvaluationModel:
    def test_one_evaluation_per_participation_enforced_at_db_level(self):
        """The concurrency/duplicate-prevention proof: two rows for the
        same participation are impossible regardless of application-layer
        logic — same honest, direct-IntegrityError pattern already used
        for Application/SavedCandidate/AssessmentAttempt in prior phases."""
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        ExperienceEvaluation.objects.create(participation=participation)
        with pytest.raises(IntegrityError):
            ExperienceEvaluation.objects.create(participation=participation)

    def test_get_or_create_is_idempotent(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        first = get_or_create_draft_evaluation(participation)
        second = get_or_create_draft_evaluation(participation)
        assert first.pk == second.pk

    def test_student_employer_opportunity_properties_derive_correctly(self):
        """student/employer/opportunity are plain @property methods
        delegating to `participation` — not duplicated FK columns — so
        there is no `_id` shadow attribute the way a real FK would have."""
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        assert evaluation.student.pk == participation.student_id
        assert evaluation.employer.pk == employer.pk
        assert evaluation.opportunity.pk == participation.opportunity_id

    def test_rating_out_of_range_rejected(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        evaluation.quality_of_work = 6
        with pytest.raises(ValidationError):
            evaluation.full_clean()

    def test_rating_zero_rejected(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        evaluation.quality_of_work = 0
        with pytest.raises(ValidationError):
            evaluation.full_clean()

    def test_missing_fields_for_submission_lists_everything_required(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        missing = evaluation.missing_fields_for_submission()
        assert len(missing) == 10  # 8 ratings + 2 recommendation fields

    def test_missing_fields_empty_once_all_required_present(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        assert evaluation.missing_fields_for_submission() == []


@pytest.mark.django_db
class TestEvaluationLifecycleService:
    def test_submit_requires_all_fields(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        with pytest.raises(EvaluationNotEligibleError):
            submit_evaluation(evaluation, actor=employer.owner)

    def test_submit_succeeds_once_complete(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        evaluation.refresh_from_db()
        assert evaluation.status == Status.SUBMITTED
        assert evaluation.submitted_at is not None

    def test_cannot_submit_twice(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        with pytest.raises(EvaluationLockedError):
            submit_evaluation(evaluation, actor=employer.owner)

    def test_cannot_edit_after_submission(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        with pytest.raises(EvaluationLockedError):
            update_evaluation_draft(evaluation, {"quality_of_work": 1})

    def test_submitted_ratings_are_unchanged_after_failed_edit_attempt(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data(quality_of_work=4))
        submit_evaluation(evaluation, actor=employer.owner)
        try:
            update_evaluation_draft(evaluation, {"quality_of_work": 1})
        except EvaluationLockedError:
            pass
        evaluation.refresh_from_db()
        assert evaluation.quality_of_work == 4

    def test_partial_draft_update_does_not_require_all_fields(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, {"quality_of_work": 3})
        evaluation.refresh_from_db()
        assert evaluation.quality_of_work == 3
        assert evaluation.reliability is None


@pytest.mark.django_db
class TestSkillEvaluations:
    def test_only_opportunity_associated_skills_allowed(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        unrelated_skill = get_or_create_skill("Unrelated Skill")

        with pytest.raises(InvalidSkillForEvaluationError):
            set_skill_ratings(evaluation, [{"skill": unrelated_skill, "rating": 4, "comment": ""}])

    def test_tagged_skill_can_be_rated(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        python_skill = get_or_create_skill("Python")
        task.skills.set([python_skill])
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)
        evaluation = get_or_create_draft_evaluation(participation)

        set_skill_ratings(
            evaluation, [{"skill": python_skill, "rating": 5, "comment": "Excellent"}]
        )
        assert evaluation.skill_evaluations.count() == 1

    def test_duplicate_skill_in_one_call_rejected(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        python_skill = get_or_create_skill("Python")
        task.skills.set([python_skill])
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)
        evaluation = get_or_create_draft_evaluation(participation)

        with pytest.raises(InvalidSkillForEvaluationError):
            set_skill_ratings(
                evaluation,
                [
                    {"skill": python_skill, "rating": 5, "comment": ""},
                    {"skill": python_skill, "rating": 2, "comment": ""},
                ],
            )

    def test_unique_constraint_at_db_level(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        python_skill = get_or_create_skill("Python")
        task.skills.set([python_skill])
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)
        evaluation = get_or_create_draft_evaluation(participation)

        ExperienceEvaluationSkill.objects.create(
            evaluation=evaluation, skill=python_skill, rating=4
        )
        with pytest.raises(IntegrityError):
            ExperienceEvaluationSkill.objects.create(
                evaluation=evaluation, skill=python_skill, rating=2
            )

    def test_skill_ratings_locked_after_submission(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        python_skill = get_or_create_skill("Python")
        task.skills.set([python_skill])
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)

        with pytest.raises(EvaluationLockedError):
            set_skill_ratings(evaluation, [{"skill": python_skill, "rating": 1, "comment": ""}])


# --- Employer API ---


@pytest.mark.django_db
class TestEmployerEvaluationAPI:
    def test_get_before_creation_returns_404(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        client = authed_client(employer.owner)
        response = client.get(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_post_creates_draft(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        client = authed_client(employer.owner)
        response = client.post(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["status"] == "draft"

    def test_post_is_idempotent(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        client = authed_client(employer.owner)
        url = reverse(
            "api-experience-evaluation-detail",
            args=[participation.opportunity_id, participation.pk],
        )
        first = client.post(url).data
        second = client.post(url).data
        assert first["id"] == second["id"]

    def test_post_rejected_while_still_in_progress(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        client = authed_client(employer.owner)
        response = client.post(
            reverse(
                "api-experience-evaluation-detail",
                args=[opportunity.pk, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_wrong_employer_gets_404(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        participation = make_completed_participation(owner_employer)
        client = authed_client(other_employer.owner)
        response = client.post(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_cannot_create_evaluation(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        client = authed_client(participation.student)
        response = client.post(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_anonymous_blocked(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        client = APIClient()
        response = client.get(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_patch_updates_draft(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        client = authed_client(employer.owner)
        response = client.patch(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            ),
            {"quality_of_work": 5, "overall_comments": "Great work overall."},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        evaluation.refresh_from_db()
        assert evaluation.quality_of_work == 5
        assert evaluation.overall_comments == "Great work overall."

    def test_patch_rejects_out_of_range_rating(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        get_or_create_draft_evaluation(participation)
        client = authed_client(employer.owner)
        response = client.patch(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            ),
            {"quality_of_work": 6},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_patch_rejects_negative_rating(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        get_or_create_draft_evaluation(participation)
        client = authed_client(employer.owner)
        response = client.patch(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            ),
            {"quality_of_work": -1},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_patch_rejects_non_numeric_rating(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        get_or_create_draft_evaluation(participation)
        client = authed_client(employer.owner)
        response = client.patch(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            ),
            {"quality_of_work": "not-a-number"},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_patch_ignores_spoofed_status_and_identity_fields(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        other_participation = make_completed_participation(EmployerFactory())
        client = authed_client(employer.owner)

        response = client.patch(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            ),
            {
                "status": "submitted",
                "participation": other_participation.pk,
                "submitted_at": "2020-01-01T00:00:00Z",
                "quality_of_work": 3,
            },
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        evaluation.refresh_from_db()
        assert evaluation.status == "draft"
        assert evaluation.participation_id == participation.pk
        assert evaluation.submitted_at is None

    def test_patch_with_valid_skill_rating(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        python_skill = get_or_create_skill("Python")
        task.skills.set([python_skill])
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)
        get_or_create_draft_evaluation(participation)
        client = authed_client(employer.owner)

        response = client.patch(
            reverse("api-experience-evaluation-detail", args=[opportunity.pk, participation.pk]),
            {"skill_ratings": [{"skill": python_skill.pk, "rating": 5, "comment": "Great"}]},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["skill_evaluations"]) == 1

    def test_patch_rejects_unrelated_skill(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        get_or_create_draft_evaluation(participation)
        unrelated_skill = get_or_create_skill("Totally Unrelated")
        client = authed_client(employer.owner)

        response = client.patch(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            ),
            {"skill_ratings": [{"skill": unrelated_skill.pk, "rating": 3, "comment": ""}]},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_submit_endpoint(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        client = authed_client(employer.owner)

        response = client.post(
            reverse(
                "api-experience-evaluation-submit",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "submitted"

    def test_submit_incomplete_evaluation_rejected(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        get_or_create_draft_evaluation(participation)
        client = authed_client(employer.owner)

        response = client.post(
            reverse(
                "api-experience-evaluation-submit",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_patch_after_submission_rejected(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        client = authed_client(employer.owner)

        response = client.patch(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            ),
            {"quality_of_work": 1},
            format="json",
        )
        assert response.status_code == status.HTTP_409_CONFLICT
        evaluation.refresh_from_db()
        assert evaluation.quality_of_work == 4

    def test_submit_twice_rejected(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        client = authed_client(employer.owner)

        response = client.post(
            reverse(
                "api-experience-evaluation-submit",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_409_CONFLICT

    def test_no_delete_route_exists(self):
        """There is deliberately no DELETE endpoint at all, draft or
        submitted — see ARCHITECTURE.md's "Employer Evaluation"."""
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        get_or_create_draft_evaluation(participation)
        client = authed_client(employer.owner)

        response = client.delete(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED


# --- Student API ---


@pytest.mark.django_db
class TestStudentEvaluationAPI:
    def test_returns_404_before_submission(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        get_or_create_draft_evaluation(participation)  # still a draft
        client = authed_client(participation.student)

        response = client.get(reverse("api-my-experience-evaluation", args=[participation.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_draft_never_leaks_even_partially(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, {"quality_of_work": 5, "overall_comments": "secret"})
        client = authed_client(participation.student)

        response = client.get(reverse("api-my-experience-evaluation", args=[participation.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert b"secret" not in response.content

    def test_student_sees_own_submitted_evaluation(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        client = authed_client(participation.student)

        response = client.get(reverse("api-my-experience-evaluation", args=[participation.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["quality_of_work"] == 4
        assert response.data["would_work_again"] == "yes"

    def test_student_b_cannot_view_student_a_evaluation(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        student_b = StudentFactory()
        client = authed_client(student_b)

        response = client.get(reverse("api-my-experience-evaluation", args=[participation.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_cannot_patch_evaluation(self):
        """No PATCH route exists at all on the student-facing endpoint —
        GET only."""
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        client = authed_client(participation.student)

        response = client.patch(
            reverse("api-my-experience-evaluation", args=[participation.pk]),
            {"quality_of_work": 1},
            format="json",
        )
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_anonymous_blocked(self):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        client = APIClient()

        response = client.get(reverse("api-my-experience-evaluation", args=[participation.pk]))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


# --- Assessment evidence integration ---


@pytest.mark.django_db
class TestAssessmentEvidenceNotDuplicated:
    def test_evaluation_response_does_not_include_assessment_fields(self):
        """The evaluation API response is purely the employer's own
        evaluation — no assessment score is folded in or duplicated here;
        that evidence is fetched independently via the existing Phase 2.7
        assessment endpoints (see the web page, which composes both)."""
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        client = authed_client(employer.owner)

        response = client.get(
            reverse(
                "api-experience-evaluation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert "assessment" not in response.data
        assert "score" not in response.data


# --- Regression: Phase 2.8 flows unaffected ---


@pytest.mark.django_db
class TestExistingExperienceFlowsUnaffected:
    def test_participation_without_evaluation_still_works(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        assert ExperienceEvaluation.objects.filter(participation=participation).count() == 0

    def test_job_opportunity_still_works(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assert opportunity.opportunity_type == "job"

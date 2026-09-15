from datetime import date, timedelta

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.services import create_application, transition_application_status
from applications.tests import publish
from assessments.models import Assessment, AssessmentQuestion
from assessments.services import start_attempt, submit_attempt
from core.factories import EmployerFactory, StudentFactory
from experiences.models import ExperienceParticipation, ExperienceTask, TaskSubmission
from experiences.services import (
    CapacityExceededError,
    DuplicateParticipationError,
    EmptySubmissionError,
    InvalidParticipationStateError,
    InvalidTransitionError,
    NotEligibleForAcceptanceError,
    TasksFrozenError,
    accept_applicant_into_experience,
    ensure_tasks_editable,
    mark_submission_reviewed,
    save_task_draft,
    submit_task,
    transition_participation_status,
)
from opportunities.models import Opportunity
from opportunities.tests import make_publishable_opportunity

Status = ExperienceParticipation.Status


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_experience_opportunity(employer, published=True, **overrides):
    defaults = dict(
        opportunity_type=Opportunity.OpportunityType.EXPERIENCE,
        employment_type="",
        openings=2,
    )
    defaults.update(overrides)
    opportunity = make_publishable_opportunity(employer, **defaults)
    if published:
        publish(opportunity)
    return opportunity


def apply(opportunity, student):
    return create_application(
        opportunity=opportunity, student=student, cover_letter="I'd love this."
    )


def add_task(opportunity, **overrides):
    defaults = dict(title="Write a summary report", required=True)
    defaults.update(overrides)
    defaults.setdefault("order", opportunity.experience_tasks.count())
    return ExperienceTask.objects.create(opportunity=opportunity, **defaults)


def accept(opportunity, student, actor=None):
    application = apply(opportunity, student)
    return accept_applicant_into_experience(application, actor=actor or opportunity.employer.owner)


# --- Opportunity model: the EXPERIENCE type ---


@pytest.mark.django_db
class TestOpportunityExperienceType:
    def test_experience_type_rejects_employment_type(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(
            employer, employment_type=Opportunity.EmploymentType.FULL_TIME
        )
        with pytest.raises(ValidationError):
            opportunity.clean()

    def test_experience_type_does_not_require_employment_type_to_publish(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer, published=False)
        assert "Employment type is required." not in opportunity.missing_fields_for_publish()

    def test_experience_type_publishes_successfully(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer, published=False)
        publish(opportunity)
        opportunity.refresh_from_db()
        assert opportunity.status == Opportunity.Status.PUBLISHED

    def test_end_date_before_start_date_rejected(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(
            employer,
            published=False,
            start_date=date.today() + timedelta(days=10),
            end_date=date.today() + timedelta(days=1),
        )
        with pytest.raises(ValidationError):
            opportunity.clean()

    def test_experience_type_appears_in_public_discovery_filter(self, client):
        employer = EmployerFactory()
        make_experience_opportunity(employer, title="Marketing Experience")
        response = client.get(reverse("opportunity-browse"), {"type": "experience"})
        assert b"Marketing Experience" in response.content

    def test_job_type_still_requires_employment_type_unchanged(self):
        """Existing Phase 2.3 behavior for job/internship is untouched."""
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer, employment_type="")
        assert "Employment type is required." in opportunity.missing_fields_for_publish()


# --- Models ---


@pytest.mark.django_db
class TestExperienceParticipationModel:
    def test_progress_with_no_required_tasks_is_none(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        submitted, total, percent = participation.progress()
        assert (submitted, total, percent) == (0, 0, None)

    def test_progress_reflects_real_submissions(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task1 = add_task(opportunity, title="Task 1")
        add_task(opportunity, title="Task 2")
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)

        submit_task(participation, task1, "Done", "", actor=participation.student)
        submitted, total, percent = participation.progress()
        assert (submitted, total, percent) == (1, 2, 50)

    def test_progress_ignores_optional_tasks(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        add_task(opportunity, title="Required", required=True)
        add_task(opportunity, title="Optional", required=False)
        participation = accept(opportunity, StudentFactory())
        submitted, total, percent = participation.progress()
        assert total == 1

    def test_demonstrated_skills_aggregated_from_tasks(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task1 = add_task(opportunity, title="Task 1")
        task2 = add_task(opportunity, title="Task 2")
        from opportunities.models import get_or_create_skill

        python_skill = get_or_create_skill("Python")
        django_skill = get_or_create_skill("Django")
        task1.skills.set([python_skill])
        task2.skills.set([python_skill, django_skill])

        participation = accept(opportunity, StudentFactory())
        names = {s.name for s in participation.demonstrated_skills()}
        assert names == {"Python", "Django"}


@pytest.mark.django_db
class TestTaskSubmissionModel:
    def test_cannot_be_submitted_with_no_content(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        submission = TaskSubmission(participation=participation, task=task, is_submitted=True)
        with pytest.raises(ValidationError):
            submission.clean()


# --- Acceptance / capacity ---


@pytest.mark.django_db
class TestAcceptApplicantIntoExperience:
    def test_happy_path(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student = StudentFactory()
        application = apply(opportunity, student)

        participation = accept_applicant_into_experience(application, actor=employer.owner)
        assert participation.status == Status.ACCEPTED
        assert participation.opportunity_id == opportunity.pk
        assert participation.student_id == student.pk

    def test_rejects_non_experience_opportunity(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))  # job, not experience
        student = StudentFactory()
        application = apply(opportunity, student)
        with pytest.raises(NotEligibleForAcceptanceError):
            accept_applicant_into_experience(application, actor=employer.owner)

    def test_rejects_withdrawn_application(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student = StudentFactory()
        application = apply(opportunity, student)
        transition_application_status(application, application.Status.WITHDRAWN, actor=student)
        with pytest.raises(NotEligibleForAcceptanceError):
            accept_applicant_into_experience(application, actor=employer.owner)

    def test_rejects_already_accepted_application(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student = StudentFactory()
        application = apply(opportunity, student)
        accept_applicant_into_experience(application, actor=employer.owner)
        with pytest.raises((NotEligibleForAcceptanceError, DuplicateParticipationError)):
            accept_applicant_into_experience(application, actor=employer.owner)

    def test_capacity_enforced(self):
        """The concurrency regression test the Phase 2.8 brief asks for.
        Genuine simultaneous requests can't be exercised meaningfully by a
        synchronous test suite (same honest limitation already documented
        for Application's duplicate-prevention tests in Phase 2.4) — this
        verifies the capacity-check *logic* deterministically: with one
        place, a second acceptance is refused, not silently overbooked."""
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer, openings=1)
        student_a = StudentFactory()
        student_b = StudentFactory()
        application_a = apply(opportunity, student_a)
        application_b = apply(opportunity, student_b)

        accept_applicant_into_experience(application_a, actor=employer.owner)
        with pytest.raises(CapacityExceededError):
            accept_applicant_into_experience(application_b, actor=employer.owner)

        assert ExperienceParticipation.objects.filter(opportunity=opportunity).count() == 1

    def test_capacity_frees_up_after_withdrawal(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer, openings=1)
        student_a = StudentFactory()
        student_b = StudentFactory()
        application_a = apply(opportunity, student_a)
        application_b = apply(opportunity, student_b)

        participation_a = accept_applicant_into_experience(application_a, actor=employer.owner)
        transition_participation_status(participation_a, Status.WITHDRAWN, actor=student_a)

        participation_b = accept_applicant_into_experience(application_b, actor=employer.owner)
        assert participation_b.status == Status.ACCEPTED


# --- Participation transitions ---


@pytest.mark.django_db
class TestParticipationTransitions:
    def test_full_lifecycle(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())

        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        participation.refresh_from_db()
        assert participation.status == Status.IN_PROGRESS
        assert participation.started_at is not None

        transition_participation_status(participation, Status.COMPLETED, actor=employer.owner)
        participation.refresh_from_db()
        assert participation.status == Status.COMPLETED
        assert participation.completed_at is not None

    def test_cannot_complete_directly_from_accepted(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        with pytest.raises(InvalidTransitionError):
            transition_participation_status(participation, Status.COMPLETED, actor=employer.owner)

    def test_cannot_transition_out_of_a_terminal_status(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.CANCELLED, actor=employer.owner)
        with pytest.raises(InvalidTransitionError):
            transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)

    def test_student_can_withdraw(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, Status.WITHDRAWN, actor=student)
        participation.refresh_from_db()
        assert participation.status == Status.WITHDRAWN


# --- Task freezing ---


@pytest.mark.django_db
class TestEnsureTasksEditable:
    def test_editable_before_any_submission(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        add_task(opportunity)
        ensure_tasks_editable(opportunity)  # should not raise

    def test_frozen_after_a_real_submission(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        submit_task(participation, task, "My answer", "", actor=participation.student)

        with pytest.raises(TasksFrozenError):
            ensure_tasks_editable(opportunity)

    def test_not_frozen_by_acceptance_alone(self):
        """Accepting a participant (or even starting their participation)
        does not itself freeze tasks — only a real submission does, per
        the Phase 2.8 brief's explicit "once submissions exist" trigger."""
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        ensure_tasks_editable(opportunity)  # should not raise


# --- Task submission ---


@pytest.mark.django_db
class TestTaskSubmissionService:
    def test_cannot_submit_before_participation_starts(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        with pytest.raises(InvalidParticipationStateError):
            submit_task(participation, task, "text", "", actor=participation.student)

    def test_empty_submission_rejected(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        with pytest.raises(EmptySubmissionError):
            submit_task(participation, task, "", "", actor=participation.student)

    def test_draft_then_submit(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)

        draft = save_task_draft(participation, task, "in progress...", "")
        assert draft.is_submitted is False

        submission = submit_task(
            participation, task, "final answer", "", actor=participation.student
        )
        assert submission.is_submitted is True
        assert submission.pk == draft.pk  # same row, upserted

    def test_mark_reviewed(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        submission = submit_task(participation, task, "answer", "", actor=participation.student)

        mark_submission_reviewed(submission, reviewer=employer.owner)
        submission.refresh_from_db()
        assert submission.reviewed is True
        assert submission.reviewed_by == employer.owner


# --- Employer API ---


@pytest.mark.django_db
class TestEmployerExperienceAPI:
    def test_employer_can_add_task(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-experience-task-list", args=[opportunity.pk]),
            {"title": "Analyze a dataset", "required": True},
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert opportunity.experience_tasks.count() == 1

    def test_employer_cannot_add_task_to_another_employers_opportunity(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = make_experience_opportunity(owner_employer)
        client = authed_client(other_employer.owner)
        response = client.post(
            reverse("api-experience-task-list", args=[opportunity.pk]),
            {"title": "Hijack"},
            format="json",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_cannot_add_task(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        client = authed_client(StudentFactory())
        response = client.post(
            reverse("api-experience-task-list", args=[opportunity.pk]),
            {"title": "Hijack"},
            format="json",
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_task_frozen_after_submission_via_api(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        submit_task(participation, task, "answer", "", actor=participation.student)

        client = authed_client(employer.owner)
        response = client.patch(
            reverse("api-experience-task-detail", args=[opportunity.pk, task.pk]),
            {"title": "Changed"},
            format="json",
        )
        assert response.status_code == status.HTTP_409_CONFLICT

    def test_accept_applicant_via_api(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student = StudentFactory()
        application = apply(opportunity, student)
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-accept-experience-applicant", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert ExperienceParticipation.objects.filter(application=application).exists()

    def test_accept_applicant_capacity_exceeded_via_api(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer, openings=1)
        student_a = StudentFactory()
        student_b = StudentFactory()
        accept(opportunity, student_a)
        application_b = apply(opportunity, student_b)
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-accept-experience-applicant", args=[opportunity.pk, application_b.pk])
        )
        assert response.status_code == status.HTTP_409_CONFLICT

    def test_employer_cannot_accept_another_employers_applicant(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = make_experience_opportunity(owner_employer)
        student = StudentFactory()
        application = apply(opportunity, student)
        client = authed_client(other_employer.owner)
        response = client.post(
            reverse("api-accept-experience-applicant", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_employer_participant_list_scoped_to_own_opportunity(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity_a = make_experience_opportunity(owner_employer)
        opportunity_b = make_experience_opportunity(other_employer)
        accept(opportunity_a, StudentFactory())
        accept(opportunity_b, StudentFactory())

        client = authed_client(owner_employer.owner)
        response = client.get(reverse("api-experience-participant-list", args=[opportunity_a.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1

    def test_employer_cannot_view_another_employers_participation(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = make_experience_opportunity(owner_employer)
        participation = accept(opportunity, StudentFactory())

        client = authed_client(other_employer.owner)
        response = client.get(
            reverse("api-experience-participation-detail", args=[opportunity.pk, participation.pk])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_employer_can_start_and_complete_participation(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        client = authed_client(employer.owner)

        response = client.post(
            reverse(
                "api-experience-participation-action",
                args=[opportunity.pk, participation.pk, "start"],
            )
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "in_progress"

        response = client.post(
            reverse(
                "api-experience-participation-action",
                args=[opportunity.pk, participation.pk, "complete"],
            )
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "completed"

    def test_review_submission_via_api(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        submission = submit_task(participation, task, "answer", "", actor=participation.student)

        client = authed_client(employer.owner)
        response = client.post(
            reverse(
                "api-experience-submission-review",
                args=[opportunity.pk, participation.pk, submission.pk],
            )
        )
        assert response.status_code == status.HTTP_200_OK
        submission.refresh_from_db()
        assert submission.reviewed is True

    def test_employer_cannot_review_another_employers_submission(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = make_experience_opportunity(owner_employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(
            participation, Status.IN_PROGRESS, actor=owner_employer.owner
        )
        submission = submit_task(participation, task, "answer", "", actor=participation.student)

        client = authed_client(other_employer.owner)
        response = client.post(
            reverse(
                "api-experience-submission-review",
                args=[opportunity.pk, participation.pk, submission.pk],
            )
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND


# --- Student API ---


@pytest.mark.django_db
class TestStudentExperienceAPI:
    def test_student_sees_own_participations_only(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student_a = StudentFactory()
        student_b = StudentFactory()
        accept(opportunity, student_a)
        accept(opportunity, student_b)

        client = authed_client(student_a)
        response = client.get(reverse("api-my-experience-list"))
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1

    def test_student_cannot_view_another_students_participation(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation_a = accept(opportunity, StudentFactory())
        student_b = StudentFactory()

        client = authed_client(student_b)
        response = client.get(reverse("api-my-experience-detail", args=[participation_a.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_can_withdraw(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student = StudentFactory()
        participation = accept(opportunity, student)
        client = authed_client(student)
        response = client.post(reverse("api-my-experience-withdraw", args=[participation.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "withdrawn"

    def test_student_cannot_withdraw_another_students_participation(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation_a = accept(opportunity, StudentFactory())
        student_b = StudentFactory()
        client = authed_client(student_b)
        response = client.post(reverse("api-my-experience-withdraw", args=[participation_a.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_can_submit_own_task(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)

        client = authed_client(student)
        response = client.post(
            reverse("api-experience-task-submit", args=[participation.pk, task.pk]),
            {"text_response": "My completed work", "link_url": ""},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK

    def test_student_cannot_submit_to_another_students_participation(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation_a = accept(opportunity, StudentFactory())
        transition_participation_status(participation_a, Status.IN_PROGRESS, actor=employer.owner)
        student_b = StudentFactory()

        client = authed_client(student_b)
        response = client.post(
            reverse("api-experience-task-submit", args=[participation_a.pk, task.pk]),
            {"text_response": "Sneaky", "link_url": ""},
            format="json",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_cannot_submit_empty_task(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)

        client = authed_client(student)
        response = client.post(
            reverse("api-experience-task-submit", args=[participation.pk, task.pk]),
            {"text_response": "", "link_url": ""},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_student_draft_save_does_not_mark_submitted(self):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)

        client = authed_client(student)
        response = client.post(
            reverse("api-experience-task-draft", args=[participation.pk, task.pk]),
            {"text_response": "still working", "link_url": ""},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["is_submitted"] is False


# --- Assessment integration (Phase 2.7 reuse, zero new code) ---


@pytest.mark.django_db
class TestAssessmentIntegrationWithExperience:
    def test_experience_opportunity_can_have_an_assessment(self):
        """An experience opportunity is still an Opportunity, so the
        existing Phase 2.7 assessment system works against it completely
        unmodified — no experience-specific assessment code exists
        anywhere, by design."""
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        assessment = Assessment.objects.create(
            opportunity=opportunity, title="Marketing Basics", status=Assessment.Status.ACTIVE
        )
        question = AssessmentQuestion.objects.create(
            assessment=assessment,
            question_type=AssessmentQuestion.QuestionType.MULTIPLE_CHOICE,
            text="Pick the right answer",
            points=1,
            options=[{"key": "a", "text": "Right"}, {"key": "b", "text": "Wrong"}],
            correct_keys=["a"],
        )
        student = StudentFactory()
        application = apply(opportunity, student)

        attempt = start_attempt(assessment, application, student)
        submit_attempt(attempt, [{"question": question, "selected_keys": ["a"]}])
        attempt.refresh_from_db()
        assert attempt.score == 1

        # And accepting the same student into the experience still works
        # independently of the assessment result.
        participation = accept_applicant_into_experience(application, actor=employer.owner)
        assert participation.status == Status.ACCEPTED


# --- Integration: existing flows unaffected ---


@pytest.mark.django_db
class TestExistingFlowsUnaffected:
    def test_job_opportunity_apply_flow_still_works(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-opportunity-apply", args=[opportunity.pk]), {"cover_letter": "Hi"}
        )
        assert response.status_code == status.HTTP_201_CREATED

    def test_job_opportunity_has_no_experience_tasks(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        assert opportunity.experience_tasks.count() == 0

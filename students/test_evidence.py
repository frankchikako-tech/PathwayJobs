import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.services import create_application
from applications.tests import publish
from assessments.models import AssessmentAttempt
from assessments.services import start_attempt, submit_attempt
from assessments.tests import add_mc_question, make_assessment
from core.factories import EmployerFactory, StudentFactory
from experiences.models import ExperienceParticipation, TaskSubmission
from experiences.services import (
    get_or_create_draft_evaluation,
    submit_evaluation,
    submit_task,
    transition_participation_status,
    update_evaluation_draft,
)
from experiences.test_evaluation import full_rating_data
from experiences.tests import accept, add_task, make_experience_opportunity
from opportunities.tests import make_publishable_opportunity
from students.evidence import EvidenceSource, build_evidence_profile
from students.models import StudentProfile


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_public_student(**overrides):
    student = StudentFactory()
    defaults = dict(headline="Aspiring Developer", visibility=StudentProfile.Visibility.PUBLIC)
    defaults.update(overrides)
    return StudentProfile.objects.create(user=student, **defaults)


def make_private_student(**overrides):
    student = StudentFactory()
    defaults = dict(headline="Private Student", visibility=StudentProfile.Visibility.PRIVATE)
    defaults.update(overrides)
    return StudentProfile.objects.create(user=student, **defaults)


def add_completed_assessment(employer, student, points=1, correct=True):
    opportunity = publish(make_publishable_opportunity(employer))
    assessment = make_assessment(opportunity, status="active")
    question = add_mc_question(assessment, points=points, correct=("b",))
    application = create_application(opportunity=opportunity, student=student, cover_letter="Hi")
    attempt = start_attempt(assessment, application, student)
    selected = ["b"] if correct else ["a"]
    submit_attempt(attempt, [{"question": question, "selected_keys": selected}])
    return attempt


def add_in_progress_assessment(employer, student):
    opportunity = publish(make_publishable_opportunity(employer))
    assessment = make_assessment(opportunity, status="active")
    add_mc_question(assessment)
    application = create_application(opportunity=opportunity, student=student, cover_letter="Hi")
    return start_attempt(assessment, application, student)


def add_completed_experience(employer, student, task_title="Write a report", skill_name=None):
    opportunity = make_experience_opportunity(employer)
    task = add_task(opportunity, title=task_title)
    if skill_name:
        from opportunities.models import get_or_create_skill

        task.skills.set([get_or_create_skill(skill_name)])
    participation = accept(opportunity, student)
    transition_participation_status(participation, "in_progress", actor=employer.owner)
    submit_task(participation, task, "Completed work.", "", actor=student)
    transition_participation_status(participation, "completed", actor=employer.owner)
    return participation


def add_submitted_evaluation(employer, participation, **overrides):
    evaluation = get_or_create_draft_evaluation(participation)
    update_evaluation_draft(evaluation, full_rating_data(**overrides))
    submit_evaluation(evaluation, actor=employer.owner)
    return evaluation


# --- Evidence aggregation ---


@pytest.mark.django_db
class TestEvidenceAggregation:
    def test_empty_profile_has_empty_sections_and_zero_summary(self):
        profile = make_public_student()
        data = build_evidence_profile(profile.user, profile.user)
        assert data["assessments"] == []
        assert data["experiences"] == []
        assert data["work_samples"] == []
        assert data["evaluations"] == []
        assert data["summary"]["completed_experience_count"] == 0
        assert data["summary"]["submitted_task_count"] == 0
        assert data["summary"]["completed_assessment_count"] == 0
        assert data["summary"]["employer_evaluation_count"] == 0
        assert data["summary"]["evidence_skill_count"] == 0
        assert data["summary"]["total_experience_duration_weeks"] is None

    def test_only_self_declared_information(self):
        profile = make_public_student(headline="Just starting out")
        data = build_evidence_profile(profile.user, profile.user)
        assert data["profile"]["headline"] == "Just starting out"
        assert data["assessments"] == []
        assert data["experiences"] == []

    def test_completed_assessment_included(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        data = build_evidence_profile(profile.user, profile.user)
        assert len(data["assessments"]) == 1
        assert data["summary"]["completed_assessment_count"] == 1

    def test_incomplete_assessment_excluded(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_in_progress_assessment(employer, profile.user)
        data = build_evidence_profile(profile.user, profile.user)
        assert data["assessments"] == []
        assert data["summary"]["completed_assessment_count"] == 0

    def test_completed_experience_included(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_experience(employer, profile.user)
        data = build_evidence_profile(profile.user, profile.user)
        assert len(data["experiences"]) == 1
        assert data["summary"]["completed_experience_count"] == 1

    def test_cancelled_experience_excluded(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, profile.user)
        transition_participation_status(participation, "cancelled", actor=employer.owner)
        data = build_evidence_profile(profile.user, profile.user)
        assert data["experiences"] == []
        assert data["summary"]["completed_experience_count"] == 0

    def test_withdrawn_experience_excluded(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, profile.user)
        transition_participation_status(participation, "withdrawn", actor=profile.user)
        data = build_evidence_profile(profile.user, profile.user)
        assert data["experiences"] == []

    def test_in_progress_experience_excluded(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, profile.user)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        data = build_evidence_profile(profile.user, profile.user)
        assert data["experiences"] == []

    def test_completed_task_count_correct(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = make_experience_opportunity(employer)
        task1 = add_task(opportunity, title="Task 1")
        add_task(opportunity, title="Task 2")
        participation = accept(opportunity, profile.user)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        submit_task(participation, task1, "done", "", actor=profile.user)
        transition_participation_status(participation, "completed", actor=employer.owner)

        data = build_evidence_profile(profile.user, profile.user)
        card = data["experiences"][0]
        assert card["task_count"] == 2
        assert card["submitted_task_count"] == 1

    def test_submitted_work_sample_included(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_experience(employer, profile.user, task_title="Clean dataset")
        data = build_evidence_profile(profile.user, profile.user)
        assert len(data["work_samples"]) == 1
        assert data["work_samples"][0]["task_title"] == "Clean dataset"
        assert data["summary"]["submitted_task_count"] == 1

    def test_draft_task_submission_excluded_from_work_samples(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, profile.user)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        from experiences.services import save_task_draft

        save_task_draft(participation, task, "still working on it", "")
        # participation stays in_progress — never completed, and the
        # submission is still just a draft either way.
        data = build_evidence_profile(profile.user, profile.user)
        assert data["work_samples"] == []
        assert TaskSubmission.objects.filter(participation=participation).exists()

    def test_submitted_employer_evaluation_included(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        add_submitted_evaluation(employer, participation, overall_comments="Fantastic intern.")
        data = build_evidence_profile(profile.user, profile.user)
        assert len(data["evaluations"]) == 1
        assert data["evaluations"][0]["overall_comments"] == "Fantastic intern."
        assert data["summary"]["employer_evaluation_count"] == 1

    def test_draft_employer_evaluation_excluded(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        get_or_create_draft_evaluation(participation)  # never submitted
        data = build_evidence_profile(profile.user, profile.user)
        assert data["evaluations"] == []
        assert data["summary"]["employer_evaluation_count"] == 0

    def test_summary_counts_match_detail_lengths(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        participation = add_completed_experience(employer, profile.user)
        add_submitted_evaluation(employer, participation)

        data = build_evidence_profile(profile.user, profile.user)
        assert data["summary"]["completed_assessment_count"] == len(data["assessments"])
        assert data["summary"]["completed_experience_count"] == len(data["experiences"])
        assert data["summary"]["submitted_task_count"] == len(data["work_samples"])
        assert data["summary"]["employer_evaluation_count"] == len(data["evaluations"])

    def test_no_duplicate_evidence_across_repeated_calls(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_experience(employer, profile.user)
        data1 = build_evidence_profile(profile.user, profile.user)
        data2 = build_evidence_profile(profile.user, profile.user)
        assert len(data1["experiences"]) == len(data2["experiences"]) == 1

    def test_duration_weeks_excludes_experiences_without_a_recorded_duration(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_experience(employer, profile.user)  # duration_weeks not set
        data = build_evidence_profile(profile.user, profile.user)
        assert data["summary"]["total_experience_duration_weeks"] is None

    def test_no_hours_field_is_ever_computed(self):
        """Deliberate: weekly_hours_estimate is an estimate, not a
        recorded fact — see students/evidence.py's docstring."""
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_experience(employer, profile.user)
        data = build_evidence_profile(profile.user, profile.user)
        assert "total_experience_hours" not in data["summary"]
        assert "hours" not in str(data["summary"].keys()).lower().replace("_hours", "")


# --- Provenance ---


@pytest.mark.django_db
class TestEvidenceProvenance:
    def test_self_declared_labeled_correctly(self):
        profile = make_public_student()
        data = build_evidence_profile(profile.user, profile.user)
        assert data["profile"]["source"] == EvidenceSource.SELF_DECLARED

    def test_assessment_labeled_platform_recorded(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        data = build_evidence_profile(profile.user, profile.user)
        assert data["assessments"][0]["source"] == EvidenceSource.PLATFORM_RECORDED

    def test_experience_labeled_platform_recorded(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_experience(employer, profile.user)
        data = build_evidence_profile(profile.user, profile.user)
        assert data["experiences"][0]["source"] == EvidenceSource.PLATFORM_RECORDED

    def test_evaluation_labeled_employer_provided(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        add_submitted_evaluation(employer, participation)
        data = build_evidence_profile(profile.user, profile.user)
        assert data["evaluations"][0]["source"] == EvidenceSource.EMPLOYER_PROVIDED

    def test_nothing_is_ever_marked_verified(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        participation = add_completed_experience(employer, profile.user)
        add_submitted_evaluation(employer, participation)
        data = build_evidence_profile(profile.user, profile.user)
        for card in data["assessments"] + data["experiences"] + data["work_samples"]:
            assert card["verified"] is False
            assert "not independently verified" in card["verification_label"].lower()
        for card in data["evaluations"]:
            assert card["verified"] is False

    def test_source_references_correct(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        data = build_evidence_profile(profile.user, profile.user)
        assert data["assessments"][0]["employer_name"] == employer.name


# --- Privacy ---


@pytest.mark.django_db
class TestEvidencePrivacy:
    def test_owner_can_view_own_private_profile_evidence(self):
        profile = make_private_student()
        data = build_evidence_profile(profile.user, profile.user)
        assert data is not None
        assert data["is_owner"] is True

    def test_student_b_cannot_view_private_student_a(self):
        profile = make_private_student()
        student_b = StudentFactory()
        data = build_evidence_profile(profile.user, student_b)
        assert data is None

    def test_unauthorized_employer_cannot_view_private_student(self):
        profile = make_private_student()
        employer = EmployerFactory()
        data = build_evidence_profile(profile.user, employer.owner)
        assert data is None

    def test_anonymous_cannot_view_private_student(self):
        from django.contrib.auth.models import AnonymousUser

        profile = make_private_student()
        data = build_evidence_profile(profile.user, AnonymousUser())
        assert data is None

    def test_anonymous_sees_public_self_declared_but_no_relationship_evidence(self):
        from django.contrib.auth.models import AnonymousUser

        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        data = build_evidence_profile(profile.user, AnonymousUser())
        assert data is not None
        assert data["profile"]["headline"] == profile.headline
        assert data["assessments"] == []

    def test_unrelated_employer_sees_public_profile_but_no_relationship_evidence(self):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(owner_employer, profile.user)
        data = build_evidence_profile(profile.user, other_employer.owner)
        assert data is not None
        assert data["assessments"] == []

    def test_draft_evaluation_never_leaks_in_owner_view(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, {"overall_comments": "top secret draft notes"})
        data = build_evidence_profile(profile.user, profile.user)
        assert data["evaluations"] == []

    def test_private_submission_content_never_leaks(self):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, profile.user)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        from experiences.services import save_task_draft

        save_task_draft(participation, task, "private draft text", "")
        data = build_evidence_profile(profile.user, profile.user)
        all_text = str(data["work_samples"])
        assert "private draft text" not in all_text


# --- Employer access ---


@pytest.mark.django_db
class TestEmployerEvidenceAccess:
    def test_authorized_employer_sees_own_relationship_evidence(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        participation = add_completed_experience(employer, profile.user)
        add_submitted_evaluation(employer, participation)

        data = build_evidence_profile(profile.user, employer.owner)
        assert len(data["assessments"]) == 1
        assert len(data["experiences"]) == 1
        assert len(data["evaluations"]) == 1

    def test_employer_via_application_sees_private_students_profile(self):
        """Mirrors EmployerApplicationDetailView's existing rule: an
        employer who received an application sees the profile regardless
        of visibility."""
        employer = EmployerFactory()
        profile = make_private_student()
        opportunity = publish(make_publishable_opportunity(employer))
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        data = build_evidence_profile(profile.user, employer.owner)
        assert data is not None

    def test_employer_without_relationship_cannot_view_private_student(self):
        employer = EmployerFactory()
        profile = make_private_student()
        data = build_evidence_profile(profile.user, employer.owner)
        assert data is None

    def test_employer_b_does_not_see_employer_as_evidence(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer_a, profile.user)
        participation = add_completed_experience(employer_a, profile.user)
        add_submitted_evaluation(employer_a, participation)

        data = build_evidence_profile(profile.user, employer_b.owner)
        assert data["assessments"] == []
        assert data["experiences"] == []
        assert data["evaluations"] == []

    def test_employer_with_one_relationship_only_sees_that_relationships_evidence(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer_a, profile.user)
        add_completed_assessment(employer_b, profile.user)

        data = build_evidence_profile(profile.user, employer_a.owner)
        assert len(data["assessments"]) == 1
        assert data["assessments"][0]["employer_name"] == employer_a.name


# --- Historical integrity ---


@pytest.mark.django_db
class TestHistoricalIntegrity:
    def test_reading_evidence_does_not_modify_assessment_attempt(self):
        employer = EmployerFactory()
        profile = make_public_student()
        attempt = add_completed_assessment(employer, profile.user)
        before = (attempt.score, attempt.max_score, attempt.passed, attempt.status)

        build_evidence_profile(profile.user, profile.user)

        attempt.refresh_from_db()
        after = (attempt.score, attempt.max_score, attempt.passed, attempt.status)
        assert before == after

    def test_reading_evidence_does_not_modify_participation(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        before = participation.status

        build_evidence_profile(profile.user, profile.user)

        participation.refresh_from_db()
        assert participation.status == before == ExperienceParticipation.Status.COMPLETED

    def test_reading_evidence_does_not_modify_evaluation(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        evaluation = add_submitted_evaluation(employer, participation, overall_comments="Great.")
        before = evaluation.overall_comments

        build_evidence_profile(profile.user, profile.user)

        evaluation.refresh_from_db()
        assert evaluation.overall_comments == before
        assert evaluation.status == "submitted"


# --- API ---


@pytest.mark.django_db
class TestEvidenceAPI:
    def test_owner_can_fetch_own_evidence(self):
        profile = make_public_student()
        client = authed_client(profile.user)
        response = client.get(reverse("api-student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["is_owner"] is True

    def test_anonymous_can_fetch_public_students_evidence(self):
        profile = make_public_student()
        client = APIClient()
        response = client.get(reverse("api-student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["is_owner"] is False

    def test_anonymous_gets_404_for_private_student(self):
        profile = make_private_student()
        client = APIClient()
        response = client.get(reverse("api-student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_b_gets_404_for_private_student_a(self):
        profile = make_private_student()
        client = authed_client(StudentFactory())
        response = client.get(reverse("api-student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_invalid_username_returns_404(self):
        client = APIClient()
        response = client.get(reverse("api-student-evidence-profile", args=["no-such-user"]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_endpoint_is_read_only(self):
        profile = make_public_student()
        client = authed_client(profile.user)
        url = reverse("api-student-evidence-profile", args=[profile.user.username])
        assert client.post(url).status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert client.patch(url).status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert client.delete(url).status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_no_sensitive_data_leakage_in_response(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        participation = add_completed_experience(employer, profile.user)
        get_or_create_draft_evaluation(participation)  # a draft that must not leak

        client = APIClient()
        response = client.get(reverse("api-student-evidence-profile", args=[profile.user.username]))
        body = str(response.content)
        assert "correct_keys" not in body
        assert profile.user.email not in body

    def test_employer_scoped_response_excludes_other_employers_evidence(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer_a, profile.user)

        client = authed_client(employer_b.owner)
        response = client.get(reverse("api-student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["assessments"] == []


# --- Regression: existing endpoints unaffected ---


@pytest.mark.django_db
class TestExistingEndpointsUnaffected:
    def test_public_profile_endpoint_still_works(self):
        profile = make_public_student()
        client = APIClient()
        response = client.get(reverse("api-public-student-profile", args=[profile.user.username]))
        assert response.status_code == status.HTTP_200_OK

    def test_assessment_attempt_count_unaffected_by_evidence_module_import(self):
        assert AssessmentAttempt.objects.count() == 0

import pytest
from django.test import Client
from django.urls import reverse

from core.factories import EmployerFactory, StudentFactory
from experiences.models import ExperienceEvaluation
from experiences.services import (
    get_or_create_draft_evaluation,
    submit_evaluation,
    transition_participation_status,
    update_evaluation_draft,
)
from experiences.test_evaluation import full_rating_data, make_completed_participation
from experiences.tests import accept, add_task, make_experience_opportunity
from opportunities.models import get_or_create_skill


@pytest.mark.django_db
class TestEmployerEvaluationWeb:
    def test_evaluation_page_auto_creates_draft_and_shows_evidence(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity, title="Clean the dataset")
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        from experiences.services import submit_task

        submit_task(participation, task, "Cleaned it up.", "", actor=student)
        transition_participation_status(participation, "completed", actor=employer.owner)

        client.force_login(employer.owner)
        response = client.get(
            reverse("experience-evaluation", args=[opportunity.pk, participation.pk])
        )
        assert response.status_code == 200
        assert b"Clean the dataset" in response.content
        assert b"Cleaned it up." in response.content
        assert ExperienceEvaluation.objects.filter(participation=participation).exists()

    def test_evaluation_page_redirects_when_not_completed(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        client.force_login(employer.owner)

        response = client.get(
            reverse("experience-evaluation", args=[opportunity.pk, participation.pk]), follow=True
        )
        assert not ExperienceEvaluation.objects.filter(participation=participation).exists()
        messages = [str(m) for m in response.context["messages"]]
        assert any("completed" in m for m in messages)

    def test_employer_cannot_access_another_employers_evaluation(self, client):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        participation = make_completed_participation(owner_employer)
        client.force_login(other_employer.owner)

        response = client.get(
            reverse("experience-evaluation", args=[participation.opportunity_id, participation.pk])
        )
        assert response.status_code == 404

    def test_student_gets_403_on_employer_evaluation_page(self, client):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        client.force_login(participation.student)

        response = client.get(
            reverse("experience-evaluation", args=[participation.opportunity_id, participation.pk])
        )
        assert response.status_code == 403

    def test_employer_can_save_draft(self, client):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        client.force_login(employer.owner)
        client.get(
            reverse("experience-evaluation", args=[participation.opportunity_id, participation.pk])
        )

        response = client.post(
            reverse("experience-evaluation", args=[participation.opportunity_id, participation.pk]),
            {
                "quality_of_work": "4",
                "reliability": "",
                "communication": "",
                "problem_solving": "",
                "ability_to_learn": "",
                "deadline_management": "",
                "professionalism": "",
                "overall_performance": "",
                "strengths": "Great communicator.",
                "areas_for_improvement": "",
                "overall_comments": "",
                "would_work_again": "",
                "would_consider_hiring": "",
            },
        )
        assert response.status_code == 302
        evaluation = ExperienceEvaluation.objects.get(participation=participation)
        assert evaluation.quality_of_work == 4
        assert evaluation.strengths == "Great communicator."
        assert evaluation.status == "draft"

    def test_employer_can_submit_complete_evaluation(self, client):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        client.force_login(employer.owner)

        response = client.post(
            reverse(
                "experience-evaluation-submit",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == 302
        evaluation.refresh_from_db()
        assert evaluation.status == "submitted"

    def test_locked_evaluation_shown_read_only_after_submission(self, client):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(
            evaluation, full_rating_data(overall_comments="A fantastic intern.")
        )
        submit_evaluation(evaluation, actor=employer.owner)
        client.force_login(employer.owner)

        response = client.get(
            reverse("experience-evaluation", args=[participation.opportunity_id, participation.pk])
        )
        assert response.status_code == 200
        assert b"can no longer be changed" in response.content
        assert b"A fantastic intern." in response.content

    def test_post_after_submission_does_not_change_data(self, client):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        client.force_login(employer.owner)

        client.post(
            reverse("experience-evaluation", args=[participation.opportunity_id, participation.pk]),
            {"quality_of_work": "1"},
        )
        evaluation.refresh_from_db()
        assert evaluation.quality_of_work == 4

    def test_skill_rating_submitted_via_web_form(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        python_skill = get_or_create_skill("Python")
        task.skills.set([python_skill])
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, "in_progress", actor=employer.owner)
        transition_participation_status(participation, "completed", actor=employer.owner)
        client.force_login(employer.owner)
        client.get(reverse("experience-evaluation", args=[opportunity.pk, participation.pk]))

        response = client.post(
            reverse("experience-evaluation", args=[opportunity.pk, participation.pk]),
            {
                "quality_of_work": "",
                "reliability": "",
                "communication": "",
                "problem_solving": "",
                "ability_to_learn": "",
                "deadline_management": "",
                "professionalism": "",
                "overall_performance": "",
                "strengths": "",
                "areas_for_improvement": "",
                "overall_comments": "",
                "would_work_again": "",
                "would_consider_hiring": "",
                f"skill_{python_skill.pk}_rating": "5",
                f"skill_{python_skill.pk}_comment": "Excellent Python skills.",
            },
        )
        assert response.status_code == 302
        evaluation = ExperienceEvaluation.objects.get(participation=participation)
        assert evaluation.skill_evaluations.count() == 1


@pytest.mark.django_db
class TestStudentEvaluationWeb:
    def test_no_evaluation_empty_state(self, client):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        get_or_create_draft_evaluation(participation)  # draft, not submitted
        client.force_login(participation.student)

        response = client.get(reverse("my-experience-evaluation", args=[participation.pk]))
        assert response.status_code == 200
        assert b"isn't available yet" in response.content

    def test_submitted_evaluation_shown(self, client):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data(strengths="Excellent teamwork."))
        submit_evaluation(evaluation, actor=employer.owner)
        client.force_login(participation.student)

        response = client.get(reverse("my-experience-evaluation", args=[participation.pk]))
        assert response.status_code == 200
        assert b"Excellent teamwork." in response.content

    def test_student_b_cannot_view_student_a_evaluation_page(self, client):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        client.force_login(StudentFactory())

        response = client.get(reverse("my-experience-evaluation", args=[participation.pk]))
        assert response.status_code == 404

    def test_anonymous_redirected_to_login(self, client):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        response = client.get(reverse("my-experience-evaluation", args=[participation.pk]))
        assert response.status_code == 302
        assert reverse("login") in response.url

    def test_employer_evaluation_link_shown_on_participation_page_once_submitted(self, client):
        employer = EmployerFactory()
        participation = make_completed_participation(employer)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        client.force_login(participation.student)

        response = client.get(reverse("my-experience-detail", args=[participation.pk]))
        assert response.status_code == 200
        assert b"View My Evaluation" in response.content


@pytest.mark.django_db
class TestFullIsolationMatrix:
    """Automated equivalent of the mandatory live multi-actor test for
    Phase 2.9 evaluations."""

    def test_full_matrix(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        participation_a = make_completed_participation(employer_a, title="A's Experience")
        student_a = participation_a.student
        student_b = StudentFactory(username="evalStudentB")

        evaluation_a = get_or_create_draft_evaluation(participation_a)
        update_evaluation_draft(
            evaluation_a, full_rating_data(overall_comments="Did a great job overall.")
        )
        submit_evaluation(evaluation_a, actor=employer_a.owner)

        client_a = Client()
        client_a.force_login(employer_a.owner)
        client_b = Client()
        client_b.force_login(employer_b.owner)
        student_client_a = Client()
        student_client_a.force_login(student_a)
        student_client_b = Client()
        student_client_b.force_login(student_b)

        # Employer A can evaluate/view participation A.
        resp = client_a.get(
            reverse(
                "experience-evaluation",
                args=[participation_a.opportunity_id, participation_a.pk],
            )
        )
        assert resp.status_code == 200
        assert b"Did a great job overall." in resp.content

        # Employer B cannot access it at all.
        resp = client_b.get(
            reverse(
                "experience-evaluation",
                args=[participation_a.opportunity_id, participation_a.pk],
            )
        )
        assert resp.status_code == 404
        resp = client_b.get(
            reverse(
                "experience-participation-detail",
                args=[participation_a.opportunity_id, participation_a.pk],
            )
        )
        assert resp.status_code == 404

        # Student A can see their own submitted evaluation.
        resp = student_client_a.get(reverse("my-experience-evaluation", args=[participation_a.pk]))
        assert resp.status_code == 200
        assert b"Did a great job overall." in resp.content

        # Student B cannot see Student A's evaluation or participation.
        resp = student_client_b.get(reverse("my-experience-evaluation", args=[participation_a.pk]))
        assert resp.status_code == 404
        resp = student_client_b.get(reverse("my-experience-detail", args=[participation_a.pk]))
        assert resp.status_code == 404

        # Ownership spoofing: student A tries to submit/PATCH via the
        # employer-only endpoints directly — blocked by role, not hidden UI.
        resp = student_client_a.post(
            reverse(
                "experience-evaluation-submit",
                args=[participation_a.opportunity_id, participation_a.pk],
            )
        )
        assert resp.status_code == 403
        resp = student_client_a.post(
            reverse(
                "experience-evaluation",
                args=[participation_a.opportunity_id, participation_a.pk],
            ),
            {"quality_of_work": "1"},
        )
        assert resp.status_code == 403

        # Data unchanged after the spoofing attempt.
        evaluation_a.refresh_from_db()
        assert evaluation_a.quality_of_work == 4
        assert evaluation_a.status == "submitted"

        # Attempting to modify the already-submitted evaluation as the
        # legitimate employer is also rejected (immutability, not just
        # authorization).
        resp = client_a.post(
            reverse(
                "experience-evaluation",
                args=[participation_a.opportunity_id, participation_a.pk],
            ),
            {"quality_of_work": "1"},
            follow=True,
        )
        evaluation_a.refresh_from_db()
        assert evaluation_a.quality_of_work == 4

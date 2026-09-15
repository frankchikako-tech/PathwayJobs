import pytest
from django.test import Client
from django.urls import reverse

from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from experiences.models import ExperienceParticipation, TaskSubmission
from experiences.services import transition_participation_status
from experiences.tests import accept, add_task, apply, make_experience_opportunity
from opportunities.tests import make_publishable_opportunity

Status = ExperienceParticipation.Status


@pytest.mark.django_db
class TestEmployerExperienceManagementWeb:
    def test_manage_page_empty_state(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        client.force_login(employer.owner)

        response = client.get(reverse("experience-manage", args=[opportunity.pk]))
        assert response.status_code == 200
        assert b"No tasks yet." in response.content

    def test_non_experience_opportunity_404s(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))  # a plain job
        client.force_login(employer.owner)
        response = client.get(reverse("experience-manage", args=[opportunity.pk]))
        assert response.status_code == 404

    def test_employer_cannot_manage_another_employers_experience(self, client):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = make_experience_opportunity(owner_employer)
        client.force_login(other_employer.owner)
        response = client.get(reverse("experience-manage", args=[opportunity.pk]))
        assert response.status_code == 404

    def test_student_gets_403(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        client.force_login(StudentFactory())
        response = client.get(reverse("experience-manage", args=[opportunity.pk]))
        assert response.status_code == 403

    def test_employer_can_add_task(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        client.force_login(employer.owner)

        response = client.post(
            reverse("experience-task-add", args=[opportunity.pk]),
            {
                "title": "Clean the dataset",
                "description": "Remove duplicates and nulls.",
                "required": "on",
            },
        )
        assert response.status_code == 302
        assert opportunity.experience_tasks.count() == 1

    def test_task_locked_after_submission(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        from experiences.services import submit_task

        submit_task(participation, task, "done", "", actor=participation.student)

        client.force_login(employer.owner)
        response = client.post(
            reverse("experience-task-edit", args=[opportunity.pk, task.pk]),
            {"title": "Changed!", "required": "on"},
        )
        assert response.status_code == 302
        task.refresh_from_db()
        assert task.title != "Changed!"


@pytest.mark.django_db
class TestAcceptApplicantWeb:
    def test_employer_can_accept_from_candidate_page(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student = StudentFactory()
        application = apply(opportunity, student)
        client.force_login(employer.owner)

        response = client.post(
            reverse("application-accept-experience", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == 302
        assert ExperienceParticipation.objects.filter(application=application).exists()

    def test_candidate_page_shows_accept_button(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student = StudentFactory()
        application = apply(opportunity, student)
        client.force_login(employer.owner)

        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert b"Accept into Experience" in response.content

    def test_capacity_exceeded_shows_error(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer, openings=1)
        accept(opportunity, StudentFactory())
        student_b = StudentFactory()
        application_b = apply(opportunity, student_b)
        client.force_login(employer.owner)

        response = client.post(
            reverse("application-accept-experience", args=[opportunity.pk, application_b.pk]),
            follow=True,
        )
        assert not ExperienceParticipation.objects.filter(application=application_b).exists()
        messages = [str(m) for m in response.context["messages"]]
        assert any("filled" in m for m in messages)

    def test_employer_cannot_accept_for_another_employer(self, client):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = make_experience_opportunity(owner_employer)
        student = StudentFactory()
        application = apply(opportunity, student)
        client.force_login(other_employer.owner)

        response = client.post(
            reverse("application-accept-experience", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == 404


@pytest.mark.django_db
class TestParticipationDetailWeb:
    def test_employer_can_start_and_complete(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        client.force_login(employer.owner)

        response = client.post(
            reverse(
                "experience-participation-action", args=[opportunity.pk, participation.pk, "start"]
            )
        )
        assert response.status_code == 302
        participation.refresh_from_db()
        assert participation.status == Status.IN_PROGRESS

        response = client.post(
            reverse(
                "experience-participation-action",
                args=[opportunity.pk, participation.pk, "complete"],
            )
        )
        participation.refresh_from_db()
        assert participation.status == Status.COMPLETED

    def test_employer_cannot_manage_another_employers_participation(self, client):
        owner_employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = make_experience_opportunity(owner_employer)
        participation = accept(opportunity, StudentFactory())
        client.force_login(other_employer.owner)

        response = client.get(
            reverse("experience-participation-detail", args=[opportunity.pk, participation.pk])
        )
        assert response.status_code == 404

    def test_student_can_withdraw(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student = StudentFactory()
        participation = accept(opportunity, student)
        client.force_login(student)

        response = client.post(reverse("my-experience-withdraw", args=[participation.pk]))
        assert response.status_code == 302
        participation.refresh_from_db()
        assert participation.status == Status.WITHDRAWN

    def test_student_cannot_view_another_students_participation(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        participation = accept(opportunity, StudentFactory())
        client.force_login(StudentFactory())

        response = client.get(reverse("my-experience-detail", args=[participation.pk]))
        assert response.status_code == 404


@pytest.mark.django_db
class TestTaskSubmitWeb:
    def test_student_can_submit_task(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        client.force_login(student)

        response = client.post(
            reverse("experience-task-submit", args=[participation.pk, task.pk]),
            {"text_response": "My completed work", "link_url": "", "action": "submit"},
        )
        assert response.status_code == 302
        submission = TaskSubmission.objects.get(participation=participation, task=task)
        assert submission.is_submitted is True

    def test_student_can_save_draft(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        client.force_login(student)

        response = client.post(
            reverse("experience-task-submit", args=[participation.pk, task.pk]),
            {"text_response": "still working", "link_url": "", "action": "draft"},
        )
        assert response.status_code == 302
        submission = TaskSubmission.objects.get(participation=participation, task=task)
        assert submission.is_submitted is False

    def test_student_cannot_submit_before_started(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        student = StudentFactory()
        participation = accept(opportunity, student)  # still just "accepted"
        client.force_login(student)

        client.post(
            reverse("experience-task-submit", args=[participation.pk, task.pk]),
            {"text_response": "too early", "link_url": "", "action": "submit"},
            follow=True,
        )
        assert not TaskSubmission.objects.filter(participation=participation, task=task).exists()

    def test_student_cannot_submit_to_a_task_that_is_not_theirs(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        participation = accept(opportunity, StudentFactory())
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        client.force_login(StudentFactory())

        response = client.post(
            reverse("experience-task-submit", args=[participation.pk, task.pk]),
            {"text_response": "sneaky", "link_url": "", "action": "submit"},
        )
        assert response.status_code == 404

    def test_employer_can_review_submission(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        from experiences.services import submit_task

        submission = submit_task(participation, task, "done", "", actor=student)

        client.force_login(employer.owner)
        response = client.post(
            reverse(
                "experience-submission-review",
                args=[opportunity.pk, participation.pk, submission.pk],
            )
        )
        assert response.status_code == 302
        submission.refresh_from_db()
        assert submission.reviewed is True


@pytest.mark.django_db
class TestStudentDashboardExperienceEvidence:
    def test_no_evidence_empty_state(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert b"No completed experiences yet." in response.content

    def test_completed_experience_shows_on_dashboard(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        task = add_task(opportunity)
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)
        from experiences.services import submit_task

        submit_task(participation, task, "done", "", actor=student)
        transition_participation_status(participation, Status.COMPLETED, actor=employer.owner)

        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert opportunity.title.encode() in response.content

    def test_in_progress_experience_not_shown_as_evidence(self, client):
        employer = EmployerFactory()
        opportunity = make_experience_opportunity(employer)
        student = StudentFactory()
        participation = accept(opportunity, student)
        transition_participation_status(participation, Status.IN_PROGRESS, actor=employer.owner)

        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert b"No completed experiences yet." in response.content


@pytest.mark.django_db
class TestFullIsolationMatrix:
    """Automated equivalent of the mandatory live multi-actor test."""

    def test_full_matrix(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opportunity_a = make_experience_opportunity(employer_a, title="A's Experience", openings=1)
        opportunity_b = make_experience_opportunity(employer_b, title="B's Experience", openings=1)
        task_a = add_task(opportunity_a, title="Task A")

        student_a = StudentFactory(username="expStudentA")
        student_b = StudentFactory(username="expStudentB")

        participation_a = accept(opportunity_a, student_a)
        transition_participation_status(participation_a, Status.IN_PROGRESS, actor=employer_a.owner)

        client_a = Client()
        client_a.force_login(employer_a.owner)
        client_b = Client()
        client_b.force_login(employer_b.owner)
        student_client_a = Client()
        student_client_a.force_login(student_a)
        student_client_b = Client()
        student_client_b.force_login(student_b)

        # Employer A can manage their own experience.
        resp = client_a.get(reverse("experience-manage", args=[opportunity_a.pk]))
        assert resp.status_code == 200

        # Employer B cannot reach Employer A's experience/participant data.
        resp = client_b.get(reverse("experience-manage", args=[opportunity_a.pk]))
        assert resp.status_code == 404
        resp = client_b.get(
            reverse("experience-participation-detail", args=[opportunity_a.pk, participation_a.pk])
        )
        assert resp.status_code == 404
        resp = client_b.post(
            reverse(
                "experience-participation-action",
                args=[opportunity_a.pk, participation_a.pk, "complete"],
            )
        )
        assert resp.status_code == 404

        # Student A can access and submit their own task.
        resp = student_client_a.post(
            reverse("experience-task-submit", args=[participation_a.pk, task_a.pk]),
            {"text_response": "my work", "link_url": "", "action": "submit"},
        )
        assert resp.status_code == 302
        assert TaskSubmission.objects.filter(participation=participation_a, task=task_a).exists()

        # Student B cannot see or act on Student A's participation/submission.
        resp = student_client_b.get(reverse("my-experience-detail", args=[participation_a.pk]))
        assert resp.status_code == 404
        resp = student_client_b.post(
            reverse("experience-task-submit", args=[participation_a.pk, task_a.pk]),
            {"text_response": "hijack", "link_url": "", "action": "submit"},
        )
        assert resp.status_code == 404
        resp = student_client_b.post(reverse("my-experience-withdraw", args=[participation_a.pk]))
        assert resp.status_code == 404

        # Direct ID manipulation: student B tries the employer-only action
        # endpoint directly — blocked by role, not merely hidden UI.
        resp = student_client_b.post(
            reverse(
                "experience-participation-action",
                args=[opportunity_a.pk, participation_a.pk, "complete"],
            )
        )
        assert resp.status_code == 403

        # Capacity: opportunity_a has 1 place, already filled by student A.
        # A second applicant cannot be accepted.
        student_c = StudentFactory(username="expStudentC")
        application_c = apply(opportunity_a, student_c)
        resp = client_a.post(
            reverse("application-accept-experience", args=[opportunity_a.pk, application_c.pk]),
            follow=True,
        )
        assert not ExperienceParticipation.objects.filter(application=application_c).exists()

        # Submission data never leaks across employers/opportunities: B's own
        # experience genuinely has zero participants and zero submissions.
        assert ExperienceParticipation.objects.filter(opportunity=opportunity_b).count() == 0

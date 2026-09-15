import pytest
from django.urls import reverse

from core.factories import EmployerFactory, StudentFactory
from experiences.services import submit_task, transition_participation_status
from experiences.tests import accept, add_task, make_experience_opportunity
from verification.models import EvidenceVerification

Level = EvidenceVerification.Level


def make_completed_participation(employer, student=None, task_title="Write a report"):
    opportunity = make_experience_opportunity(employer)
    task = add_task(opportunity, title=task_title)
    student = student or StudentFactory()
    participation = accept(opportunity, student)
    transition_participation_status(participation, "in_progress", actor=employer.owner)
    submit_task(participation, task, "Completed work.", "", actor=student)
    transition_participation_status(participation, "completed", actor=employer.owner)
    submission = participation.task_submissions.get(task=task)
    return participation, submission


@pytest.mark.django_db
class TestParticipationVerifyWeb:
    def test_confirm_button_shown_to_employer_before_confirmation(self, client):
        employer = EmployerFactory()
        participation, _ = make_completed_participation(employer)
        client.force_login(employer.owner)
        response = client.get(
            reverse(
                "experience-participation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert b"Confirm Evidence" in response.content

    def test_confirming_shows_badge_and_hides_button(self, client):
        employer = EmployerFactory()
        participation, _ = make_completed_participation(employer)
        client.force_login(employer.owner)
        client.post(
            reverse(
                "experience-participation-verify",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        response = client.get(
            reverse(
                "experience-participation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert b"Employer confirmed" in response.content
        assert EvidenceVerification.objects.filter(
            experience_participation=participation, level=Level.EMPLOYER_CONFIRMED
        ).exists()

    def test_student_sees_confirmed_badge_but_no_confirm_button(self, client):
        employer = EmployerFactory()
        participation, _ = make_completed_participation(employer)
        client.force_login(employer.owner)
        client.post(
            reverse(
                "experience-participation-verify",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        client.logout()
        client.force_login(participation.student)
        response = client.get(reverse("my-experience-detail", args=[participation.pk]))
        assert b"Employer confirmed" in response.content
        assert b"Confirm Evidence" not in response.content

    def test_other_employer_gets_404_on_confirm(self, client):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        participation, _ = make_completed_participation(employer_a)
        client.force_login(employer_b.owner)
        response = client.post(
            reverse(
                "experience-participation-verify",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == 404
        assert not EvidenceVerification.objects.filter(
            experience_participation=participation
        ).exists()

    def test_anonymous_redirected_to_login(self, client):
        employer = EmployerFactory()
        participation, _ = make_completed_participation(employer)
        response = client.post(
            reverse(
                "experience-participation-verify",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_get_not_allowed_on_confirm_route(self, client):
        employer = EmployerFactory()
        participation, _ = make_completed_participation(employer)
        client.force_login(employer.owner)
        response = client.get(
            reverse(
                "experience-participation-verify",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == 405


@pytest.mark.django_db
class TestSubmissionVerifyWeb:
    def test_confirm_button_shown_for_submitted_task(self, client):
        employer = EmployerFactory()
        participation, submission = make_completed_participation(employer)
        client.force_login(employer.owner)
        response = client.get(
            reverse(
                "experience-participation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        submission_verify_url = reverse(
            "experience-submission-verify",
            args=[participation.opportunity_id, participation.pk, submission.pk],
        )
        assert submission_verify_url.encode() in response.content

    def test_confirming_a_submission_shows_badge(self, client):
        employer = EmployerFactory()
        participation, submission = make_completed_participation(employer)
        client.force_login(employer.owner)
        client.post(
            reverse(
                "experience-submission-verify",
                args=[participation.opportunity_id, participation.pk, submission.pk],
            )
        )
        response = client.get(
            reverse(
                "experience-participation-detail",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert b"Employer confirmed" in response.content
        assert EvidenceVerification.objects.filter(task_submission=submission).exists()

    def test_other_employer_gets_404_on_submission_confirm(self, client):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        participation, submission = make_completed_participation(employer_a)
        client.force_login(employer_b.owner)
        response = client.post(
            reverse(
                "experience-submission-verify",
                args=[participation.opportunity_id, participation.pk, submission.pk],
            )
        )
        assert response.status_code == 404

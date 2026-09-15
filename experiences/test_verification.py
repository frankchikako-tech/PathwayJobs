"""Employer-confirmation API tests (Phase 3.1) — the "Confirm evidence"
action nested under the employer's own opportunity, mirroring
experiences/test_evaluation.py's structure for the same-generation
Phase 2.9 feature.
"""

import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from core.factories import EmployerFactory, StudentFactory
from experiences.services import submit_task, transition_participation_status
from experiences.tests import accept, add_task, make_experience_opportunity
from verification.models import EvidenceVerification

Level = EvidenceVerification.Level
Status = EvidenceVerification.Status


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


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
class TestEmployerVerifyParticipationAPI:
    def test_employer_confirms_own_participation(self):
        employer = EmployerFactory()
        participation, _ = make_completed_participation(employer)
        client = authed_client(employer.owner)

        response = client.post(
            reverse(
                "api-experience-participation-verify",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["level"] == "employer_confirmed"
        assert EvidenceVerification.objects.filter(
            experience_participation=participation,
            level=Level.EMPLOYER_CONFIRMED,
            status=Status.ACTIVE,
        ).exists()

    def test_second_confirmation_is_idempotent(self):
        employer = EmployerFactory()
        participation, _ = make_completed_participation(employer)
        client = authed_client(employer.owner)
        url = reverse(
            "api-experience-participation-verify",
            args=[participation.opportunity_id, participation.pk],
        )
        client.post(url)
        client.post(url)
        assert (
            EvidenceVerification.objects.filter(experience_participation=participation).count() == 1
        )

    def test_other_employer_gets_404_not_403(self):
        """Ownership is entirely queryset-derived — an unrelated employer
        never learns this participation exists, matching every other
        cross-employer isolation test in this codebase."""
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        participation, _ = make_completed_participation(employer_a)
        client = authed_client(employer_b.owner)

        response = client.post(
            reverse(
                "api-experience-participation-verify",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert not EvidenceVerification.objects.filter(
            experience_participation=participation
        ).exists()

    def test_spoofed_opportunity_id_from_another_employer_fails(self):
        """A malicious employer tries to confirm participant evidence by
        pairing their *own* opportunity pk in the URL with a participation
        pk that actually belongs to a different opportunity/employer."""
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        participation, _ = make_completed_participation(employer_a)
        other_opportunity = make_experience_opportunity(employer_b)
        client = authed_client(employer_b.owner)

        response = client.post(
            reverse(
                "api-experience-participation-verify",
                args=[other_opportunity.pk, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_cannot_confirm(self):
        employer = EmployerFactory()
        participation, _ = make_completed_participation(employer)
        client = authed_client(participation.student)

        response = client.post(
            reverse(
                "api-experience-participation-verify",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_anonymous_cannot_confirm(self):
        employer = EmployerFactory()
        participation, _ = make_completed_participation(employer)
        response = APIClient().post(
            reverse(
                "api-experience-participation-verify",
                args=[participation.opportunity_id, participation.pk],
            )
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_verifier_is_always_the_requesting_employer_never_client_supplied(self):
        employer = EmployerFactory()
        other_employer = EmployerFactory()
        participation, _ = make_completed_participation(employer)
        client = authed_client(employer.owner)

        response = client.post(
            reverse(
                "api-experience-participation-verify",
                args=[participation.opportunity_id, participation.pk],
            ),
            {"verified_by": other_employer.owner.pk, "status": "revoked"},
        )
        assert response.status_code == status.HTTP_200_OK
        verification = EvidenceVerification.objects.get(experience_participation=participation)
        assert verification.verified_by == employer.owner
        assert verification.status == Status.ACTIVE


@pytest.mark.django_db
class TestEmployerVerifyTaskSubmissionAPI:
    def test_employer_confirms_own_submission(self):
        employer = EmployerFactory()
        participation, submission = make_completed_participation(employer)
        client = authed_client(employer.owner)

        response = client.post(
            reverse(
                "api-experience-submission-verify",
                args=[participation.opportunity_id, participation.pk, submission.pk],
            )
        )
        assert response.status_code == status.HTTP_200_OK
        assert EvidenceVerification.objects.filter(
            task_submission=submission, level=Level.EMPLOYER_CONFIRMED
        ).exists()

    def test_other_employer_gets_404(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        participation, submission = make_completed_participation(employer_a)
        client = authed_client(employer_b.owner)

        response = client.post(
            reverse(
                "api-experience-submission-verify",
                args=[participation.opportunity_id, participation.pk, submission.pk],
            )
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_submission_from_a_different_participation_is_rejected(self):
        """A submission id that's real but belongs to a *different*
        participation than the one named in the URL must not resolve."""
        employer = EmployerFactory()
        participation_a, submission_a = make_completed_participation(employer, task_title="Task A")
        participation_b, _ = make_completed_participation(employer, task_title="Task B")
        client = authed_client(employer.owner)

        response = client.post(
            reverse(
                "api-experience-submission-verify",
                args=[participation_b.opportunity_id, participation_b.pk, submission_a.pk],
            )
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_cannot_confirm_own_submission(self):
        employer = EmployerFactory()
        participation, submission = make_completed_participation(employer)
        client = authed_client(participation.student)

        response = client.post(
            reverse(
                "api-experience-submission-verify",
                args=[participation.opportunity_id, participation.pk, submission.pk],
            )
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

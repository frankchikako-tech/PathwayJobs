import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.services import create_application
from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from opportunities.models import get_or_create_skill
from opportunities.tests import make_publishable_opportunity
from students.test_evidence import add_completed_assessment, make_public_student


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_applicant(opportunity, **overrides):
    profile = make_public_student(**overrides)
    create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")
    return profile


@pytest.mark.django_db
class TestCandidateIntelligenceAPI:
    def test_employer_owner_can_fetch_intelligence(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        applicant = make_applicant(opportunity)
        add_completed_assessment(employer, applicant.user)

        client = authed_client(employer.owner)
        response = client.get(
            reverse("api-candidate-intelligence", args=[opportunity.pk, applicant.user.pk])
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["student_username"] == applicant.user.username
        assert len(response.data["requirements"]) == 1

    def test_different_employer_gets_404(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer_a, title="Role"))
        applicant = make_applicant(opportunity)

        client = authed_client(employer_b.owner)
        response = client.get(
            reverse("api-candidate-intelligence", args=[opportunity.pk, applicant.user.pk])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_unauthorized_candidate_gets_404(self):
        """A real student who exists but never applied to *this*
        opportunity — never confirm their existence via a different
        status code."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        unrelated_student = StudentFactory()

        client = authed_client(employer.owner)
        response = client.get(
            reverse("api-candidate-intelligence", args=[opportunity.pk, unrelated_student.pk])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_candidate_with_no_student_profile_gets_404(self):
        """Inherited from build_evidence_profile (Phase 3.0): a student
        with no `StudentProfile` row at all has no evidence profile to
        show, 404, regardless of any assessment/experience evidence that
        might otherwise exist for them — not a new Phase 3.2 rule."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        profileless_student = StudentFactory()
        create_application(opportunity=opportunity, student=profileless_student, cover_letter="Hi")

        client = authed_client(employer.owner)
        response = client.get(
            reverse("api-candidate-intelligence", args=[opportunity.pk, profileless_student.pk])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_wrong_opportunity_id_gets_404(self):
        employer = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer, title="Role A"))
        opportunity_b = publish(make_publishable_opportunity(employer, title="Role B"))
        applicant = make_applicant(opportunity_a)

        client = authed_client(employer.owner)
        response = client.get(
            reverse("api-candidate-intelligence", args=[opportunity_b.pk, applicant.user.pk])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_cannot_access_intelligence_endpoint(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)

        client = authed_client(applicant.user)
        response = client.get(
            reverse("api-candidate-intelligence", args=[opportunity.pk, applicant.user.pk])
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_anonymous_cannot_access_intelligence_endpoint(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)

        response = APIClient().get(
            reverse("api-candidate-intelligence", args=[opportunity.pk, applicant.user.pk])
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_no_score_or_ranking_fields_in_response(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        applicant = make_applicant(opportunity)

        client = authed_client(employer.owner)
        response = client.get(
            reverse("api-candidate-intelligence", args=[opportunity.pk, applicant.user.pk])
        )
        body = str(response.content).lower()
        for forbidden in ["score", '"rank', "match_percent", "fit_percent", "winner"]:
            assert forbidden not in body

    def test_private_evaluation_never_leaks_to_a_different_employer(self):
        from experiences.services import submit_task, transition_participation_status
        from experiences.tests import accept, add_task, make_experience_opportunity
        from students.test_evidence import add_submitted_evaluation

        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        profile = make_public_student()
        student = profile.user
        experience_opportunity = make_experience_opportunity(employer_a)
        task = add_task(experience_opportunity, title="Confidential task")
        task.skills.set([get_or_create_skill("Python")])
        participation = accept(experience_opportunity, student)
        transition_participation_status(participation, "in_progress", actor=employer_a.owner)
        submit_task(participation, task, "done", "", actor=student)
        transition_participation_status(participation, "completed", actor=employer_a.owner)
        add_submitted_evaluation(employer_a, participation, overall_comments="TOP SECRET FEEDBACK")

        job_opportunity = publish(make_publishable_opportunity(employer_b, title="Role"))
        job_opportunity.required_skills.set([get_or_create_skill("Python")])
        create_application(opportunity=job_opportunity, student=student, cover_letter="Hi")

        client = authed_client(employer_b.owner)
        response = client.get(
            reverse("api-candidate-intelligence", args=[job_opportunity.pk, student.pk])
        )
        assert response.status_code == status.HTTP_200_OK
        assert "TOP SECRET FEEDBACK" not in str(response.content)
        assert response.data["requirements"][0]["state"] == "none"


@pytest.mark.django_db
class TestCandidateComparisonAPI:
    def test_compare_multiple_candidates(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        applicants = [make_applicant(opportunity) for _ in range(3)]

        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [a.user.pk for a in applicants]},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["candidates"]) == 3

    def test_single_candidate_comparison_allowed(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)

        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [applicant.user.pk]},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["candidates"]) == 1

    def test_six_candidates_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicants = [make_applicant(opportunity) for _ in range(6)]

        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [a.user.pk for a in applicants]},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_five_candidates_allowed(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicants = [make_applicant(opportunity) for _ in range(5)]

        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [a.user.pk for a in applicants]},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["candidates"]) == 5

    def test_empty_list_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": []},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_malformed_ids_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": ["not-an-id"]},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_duplicate_ids_deduplicated_not_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [applicant.user.pk, applicant.user.pk]},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["candidates"]) == 1

    def test_one_unauthorized_candidate_rejects_whole_request(self):
        """Never a partial result — see the Phase 3.2 brief's Section 52
        on comparison privacy: silently dropping the ineligible candidate
        (rather than rejecting outright) would let a caller probe for
        which IDs are valid applicants."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)
        unrelated_student = StudentFactory()

        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [applicant.user.pk, unrelated_student.pk]},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert str(unrelated_student.pk) not in str(response.content)

    def test_candidate_from_another_employers_opportunity_rejected(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer_a, title="Role A"))
        opportunity_b = publish(make_publishable_opportunity(employer_b, title="Role B"))
        applicant_a = make_applicant(opportunity_a)
        applicant_b = make_applicant(opportunity_b)

        client = authed_client(employer_a.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity_a.pk]),
            {"student_ids": [applicant_a.user.pk, applicant_b.user.pk]},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_student_cannot_use_comparison_endpoint(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)
        client = authed_client(applicant.user)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [applicant.user.pk]},
            format="json",
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_different_employer_gets_404_on_opportunity(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer_a, title="Role"))
        applicant = make_applicant(opportunity)
        client = authed_client(employer_b.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [applicant.user.pk]},
            format="json",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_no_score_or_winner_in_comparison_response(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        applicants = [make_applicant(opportunity) for _ in range(2)]
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [a.user.pk for a in applicants]},
            format="json",
        )
        body = str(response.content).lower()
        for forbidden in ["score", "winner", "best_candidate", "recommended"]:
            assert forbidden not in body


@pytest.mark.django_db
class TestMyOpportunityMatchAPI:
    """Phase 3.5 — a student's own evidence-based match against one
    opportunity. There is no candidate ID anywhere in this endpoint's
    URL — the candidate is always `request.user` — so there is
    structurally no ID to spoof."""

    def test_student_can_view_own_match_for_published_opportunity(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        profile = make_public_student()
        client = authed_client(profile.user)

        response = client.get(reverse("api-my-opportunity-match", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["student_username"] == profile.user.username
        assert response.data["requirements"][0]["skill_name"] == "Python"
        assert "explanation" in response.data["requirements"][0]

    def test_anonymous_denied(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        client = APIClient()
        response = client.get(reverse("api-my-opportunity-match", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_employer_denied(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        client = authed_client(employer.owner)
        response = client.get(reverse("api-my-opportunity-match", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_draft_opportunity_not_visible_to_a_student_who_never_applied(self):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer, title="Draft Role")  # never published
        profile = make_public_student()
        client = authed_client(profile.user)
        response = client.get(reverse("api-my-opportunity-match", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_paused_opportunity_still_visible_to_a_student_who_already_applied(self):
        from opportunities.services import ACTION_TARGET_STATUS, transition_opportunity_status

        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        profile = make_public_student()
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")
        transition_opportunity_status(
            opportunity, ACTION_TARGET_STATUS["pause"], actor=employer.owner
        )

        client = authed_client(profile.user)
        response = client.get(reverse("api-my-opportunity-match", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_200_OK

    def test_staff_disabled_opportunity_not_visible_even_if_published(self):
        from core.factories import AdminFactory
        from opportunities.services import disable_opportunity

        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        disable_opportunity(opportunity, actor=AdminFactory(), reason="Reported content.")
        profile = make_public_student()
        client = authed_client(profile.user)

        response = client.get(reverse("api-my-opportunity-match", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_two_students_see_only_their_own_evidence(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        skill = get_or_create_skill("Python")
        opportunity.required_skills.set([skill])

        profile_a = make_public_student()
        from students.models import StudentSkill

        StudentSkill.objects.create(student_profile=profile_a, skill=skill)
        profile_b = make_public_student()

        response_a = authed_client(profile_a.user).get(
            reverse("api-my-opportunity-match", args=[opportunity.pk])
        )
        response_b = authed_client(profile_b.user).get(
            reverse("api-my-opportunity-match", args=[opportunity.pk])
        )
        assert response_a.data["requirements"][0]["state"] == "claimed"
        assert response_b.data["requirements"][0]["state"] == "none"

    def test_response_never_exposes_forbidden_language(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        profile = make_public_student()
        client = authed_client(profile.user)

        response = client.get(reverse("api-my-opportunity-match", args=[opportunity.pk]))
        body = str(response.content).lower()
        for forbidden in ["score", "winner", "best candidate", "recommended hire", "rank"]:
            assert forbidden not in body

import pytest
from django.urls import reverse

from applications.services import create_application
from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from opportunities.models import get_or_create_skill
from opportunities.tests import make_publishable_opportunity
from students.test_evidence import add_completed_assessment, make_public_student


def make_applicant(opportunity, **overrides):
    profile = make_public_student(**overrides)
    create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")
    return profile


@pytest.mark.django_db
class TestCandidateIntelligenceWeb:
    def test_employer_can_open_intelligence_page(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Backend Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        applicant = make_applicant(opportunity)
        add_completed_assessment(employer, applicant.user)

        client.force_login(employer.owner)
        response = client.get(
            reverse("candidate-intelligence", args=[opportunity.pk, applicant.user.pk])
        )
        assert response.status_code == 200
        assert b"Talent Intelligence" in response.content
        assert b"Python" in response.content

    def test_unauthorized_employer_denied(self, client):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer_a, title="Role"))
        applicant = make_applicant(opportunity)

        client.force_login(employer_b.owner)
        response = client.get(
            reverse("candidate-intelligence", args=[opportunity.pk, applicant.user.pk])
        )
        assert response.status_code == 404

    def test_candidate_cannot_access_own_intelligence_page(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)

        client.force_login(applicant.user)
        response = client.get(
            reverse("candidate-intelligence", args=[opportunity.pk, applicant.user.pk])
        )
        assert response.status_code == 403

    def test_anonymous_redirected_to_login(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)

        response = client.get(
            reverse("candidate-intelligence", args=[opportunity.pk, applicant.user.pk])
        )
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_direct_url_to_unrelated_candidate_is_protected(self, client):
        """Direct URL access, not a hidden button — a hand-crafted URL for
        a real student who never applied still 404s."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        unrelated_student = StudentFactory()

        client.force_login(employer.owner)
        response = client.get(
            reverse("candidate-intelligence", args=[opportunity.pk, unrelated_student.pk])
        )
        assert response.status_code == 404


@pytest.mark.django_db
class TestComparisonWeb:
    def test_comparison_select_page_lists_applicants(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)

        client.force_login(employer.owner)
        response = client.get(reverse("comparison-select", args=[opportunity.pk]))
        assert response.status_code == 200
        assert applicant.user.username.encode() in response.content

    def test_posting_selection_redirects_to_results(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)

        client.force_login(employer.owner)
        response = client.post(
            reverse("comparison-select", args=[opportunity.pk]),
            {"student_ids": [applicant.user.pk]},
        )
        assert response.status_code == 302
        assert response.url.startswith(reverse("candidate-comparison", args=[opportunity.pk]))

    def test_comparison_results_show_evidence_no_score(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        applicant_a = make_applicant(opportunity)
        applicant_b = make_applicant(opportunity)
        add_completed_assessment(employer, applicant_a.user)

        client.force_login(employer.owner)
        response = client.get(
            reverse("candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [applicant_a.user.pk, applicant_b.user.pk]},
        )
        assert response.status_code == 200
        assert applicant_a.user.username.encode() in response.content
        assert applicant_b.user.username.encode() in response.content
        # Note: the page's own reassurance copy ("no score, no winner, no
        # recommended hire") legitimately contains a couple of these words
        # as a negation — checked for phrases that would actually declare
        # a result, not any bare word the disclaimer itself uses.
        body = response.content.lower()
        for forbidden in [b"is the winner", b"best candidate", b"we recommend hiring", b"% match"]:
            assert forbidden not in body

    def test_too_many_candidates_redirects_with_error(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicants = [make_applicant(opportunity) for _ in range(6)]

        client.force_login(employer.owner)
        response = client.get(
            reverse("candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [a.user.pk for a in applicants]},
        )
        assert response.status_code == 302
        assert response.url == reverse("comparison-select", args=[opportunity.pk])

    def test_no_candidates_redirects_with_error(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))

        client.force_login(employer.owner)
        response = client.get(reverse("candidate-comparison", args=[opportunity.pk]))
        assert response.status_code == 302

    def test_unauthorized_candidate_in_comparison_redirects_with_error(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)
        unrelated_student = StudentFactory()

        client.force_login(employer.owner)
        response = client.get(
            reverse("candidate-comparison", args=[opportunity.pk]),
            {"student_ids": [applicant.user.pk, unrelated_student.pk]},
        )
        assert response.status_code == 302
        assert response.url == reverse("comparison-select", args=[opportunity.pk])

    def test_student_cannot_access_comparison_select(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        applicant = make_applicant(opportunity)

        client.force_login(applicant.user)
        response = client.get(reverse("comparison-select", args=[opportunity.pk]))
        assert response.status_code == 403

    def test_anonymous_cannot_access_comparison_select(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        response = client.get(reverse("comparison-select", args=[opportunity.pk]))
        assert response.status_code == 302
        assert "/login/" in response.url


@pytest.mark.django_db
class TestMyOpportunityMatchWeb:
    def test_student_sees_own_match_page(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Backend Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        profile = make_public_student()

        client.force_login(profile.user)
        response = client.get(reverse("my-opportunity-match", args=[opportunity.pk]))
        assert response.status_code == 200
        assert b"Python" in response.content
        assert b"No relevant evidence" in response.content

    def test_anonymous_redirected_to_login(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        response = client.get(reverse("my-opportunity-match", args=[opportunity.pk]))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_employer_gets_403(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        client.force_login(employer.owner)
        response = client.get(reverse("my-opportunity-match", args=[opportunity.pk]))
        assert response.status_code == 403

    def test_link_appears_on_opportunity_detail_for_student(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        profile = make_public_student()
        client.force_login(profile.user)

        response = client.get(reverse("opportunity-detail", args=[opportunity.pk]))
        assert response.status_code == 200
        assert reverse("my-opportunity-match", args=[opportunity.pk]).encode() in response.content

    def test_never_shows_forbidden_language(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        opportunity.required_skills.set([get_or_create_skill("Python")])
        profile = make_public_student()
        client.force_login(profile.user)

        response = client.get(reverse("my-opportunity-match", args=[opportunity.pk]))
        body = response.content.decode().lower()
        for forbidden in [
            "match score",
            "match percentage",
            "is the winner",
            "best candidate",
            "recommended hire",
            "you are likely",
            "top candidate",
        ]:
            assert forbidden not in body

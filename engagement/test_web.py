import pytest
from django.urls import reverse

from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from opportunities.tests import make_publishable_opportunity
from students.test_evidence import make_public_student

from . import services
from .models import CandidateInterest, OpportunityInvitation


def _open_opportunity(employer, **overrides):
    return publish(make_publishable_opportunity(employer, title="Backend Role", **overrides))


@pytest.mark.django_db
class TestEmployerEngagementWebAccess:
    def test_anonymous_redirected_to_login(self, client):
        for name in ["engagement-interests", "engagement-invitations"]:
            response = client.get(reverse(name))
            assert response.status_code == 302
            assert "/login/" in response.url

    def test_student_gets_403(self, client):
        client.force_login(StudentFactory())
        response = client.get(reverse("engagement-interests"))
        assert response.status_code == 403

    def test_employer_sees_interest_list(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        services.express_interest(employer, profile.user)
        client.force_login(employer.owner)
        response = client.get(reverse("engagement-interests"))
        assert response.status_code == 200
        assert profile.user.username.encode() in response.content


@pytest.mark.django_db
class TestExpressInterestWeb:
    def test_employer_expresses_interest_via_talent_card(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        client.force_login(employer.owner)
        response = client.post(
            reverse("engagement-express-interest", args=[profile.user.username]), follow=True
        )
        assert response.status_code == 200
        assert CandidateInterest.objects.filter(employer=employer, student=profile.user).exists()

    def test_contact_disabled_candidate_shows_no_button_on_talent_card(self, client):
        employer = EmployerFactory()
        make_public_student(
            allow_employer_contact=False, headline="Closed To Contact", is_discoverable=True
        )
        client.force_login(employer.owner)
        response = client.get(reverse("talent-discover"))
        assert response.status_code == 200
        assert b"Not accepting contact" in response.content

    def test_withdraw_via_web(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        client.force_login(employer.owner)
        response = client.post(
            reverse("engagement-interest-action", args=[interest.pk, "withdraw"]), follow=True
        )
        assert response.status_code == 200
        interest.refresh_from_db()
        assert interest.status == CandidateInterest.Status.WITHDRAWN

    def test_wrong_employer_gets_404_on_withdraw(self, client):
        employer = EmployerFactory()
        other_employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        client.force_login(other_employer.owner)
        response = client.post(
            reverse("engagement-interest-action", args=[interest.pk, "withdraw"])
        )
        assert response.status_code == 404


@pytest.mark.django_db
class TestInviteCandidateWeb:
    def test_employer_sees_invitable_opportunities(self, client):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        client.force_login(employer.owner)
        response = client.get(reverse("engagement-invite-candidate", args=[profile.user.username]))
        assert response.status_code == 200
        assert opportunity.title.encode() in response.content

    def test_employer_invites_candidate(self, client):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        client.force_login(employer.owner)
        response = client.post(
            reverse("engagement-invite-candidate", args=[profile.user.username]),
            {"opportunity_id": opportunity.pk, "message": "Please apply"},
            follow=True,
        )
        assert response.status_code == 200
        assert OpportunityInvitation.objects.filter(
            opportunity=opportunity, student=profile.user
        ).exists()

    def test_draft_opportunity_not_offered(self, client):
        employer = EmployerFactory()
        make_publishable_opportunity(employer, title="Draft Role")  # never published
        profile = make_public_student()
        client.force_login(employer.owner)
        response = client.get(reverse("engagement-invite-candidate", args=[profile.user.username]))
        assert b"Draft Role" not in response.content


@pytest.mark.django_db
class TestStudentEngagementWebAccess:
    def test_anonymous_redirected(self, client):
        for name in ["engagement-my-interests", "engagement-my-invitations"]:
            response = client.get(reverse(name))
            assert response.status_code == 302

    def test_employer_gets_403(self, client):
        client.force_login(EmployerFactory().owner)
        response = client.get(reverse("engagement-my-interests"))
        assert response.status_code == 403

    def test_student_sees_own_interest(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        services.express_interest(employer, profile.user)
        client.force_login(profile.user)
        response = client.get(reverse("engagement-my-interests"))
        assert response.status_code == 200
        assert employer.name.encode() in response.content

    def test_student_accepts_interest_via_web(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        client.force_login(profile.user)
        response = client.post(
            reverse("engagement-my-interest-action", args=[interest.pk, "accept"]), follow=True
        )
        assert response.status_code == 200
        interest.refresh_from_db()
        assert interest.status == CandidateInterest.Status.ACCEPTED

    def test_student_declines_invitation_via_web(self, client):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        invitation = services.create_invitation(employer, opportunity, profile.user)
        client.force_login(profile.user)
        response = client.post(
            reverse("engagement-my-invitation-action", args=[invitation.pk, "decline"]), follow=True
        )
        assert response.status_code == 200
        invitation.refresh_from_db()
        assert invitation.status == OpportunityInvitation.Status.DECLINED

    def test_wrong_student_gets_404_on_response(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        other_profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        client.force_login(other_profile.user)
        response = client.post(
            reverse("engagement-my-interest-action", args=[interest.pk, "accept"])
        )
        assert response.status_code == 404
        interest.refresh_from_db()
        assert interest.status == CandidateInterest.Status.ACTIVE


@pytest.mark.django_db
class TestContactPreferenceWeb:
    def test_student_can_toggle_contact_preference(self, client):
        profile = make_public_student()
        client.force_login(profile.user)
        response = client.get(reverse("profile-edit"))
        assert response.status_code == 200
        assert b"allow_employer_contact" in response.content

    def test_disabling_contact_does_not_affect_existing_application(self, client):
        from applications.models import Application
        from applications.services import create_application

        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        profile.allow_employer_contact = False
        profile.save(update_fields=["allow_employer_contact"])

        assert Application.objects.filter(opportunity=opportunity, student=profile.user).exists()


@pytest.mark.django_db
class TestDashboardIntegration:
    def test_employer_dashboard_shows_engagement_counts(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        services.express_interest(employer, profile.user)
        client.force_login(employer.owner)
        response = client.get(reverse("dashboard"))
        assert response.status_code == 200
        assert b"Active interest" in response.content

    def test_student_dashboard_shows_engagement_counts(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        services.express_interest(employer, profile.user)
        client.force_login(profile.user)
        response = client.get(reverse("student-dashboard"))
        assert response.status_code == 200
        assert b"Employer interest" in response.content

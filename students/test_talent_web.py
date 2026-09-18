import pytest
from django.test import Client
from django.urls import reverse

from core.factories import EmployerFactory, EmployerUserFactory, StudentFactory
from opportunities.models import Skill
from students.models import SavedCandidate, StudentProfile, StudentSkill
from students.queries import get_or_create_profile
from students.talent_tests import make_discoverable_profile


@pytest.mark.django_db
class TestTalentDiscoveryWeb:
    def test_anonymous_redirected_to_login(self, client):
        response = client.get(reverse("talent-discover"))
        assert response.status_code == 302
        assert reverse("login") in response.url

    def test_student_gets_403(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("talent-discover"))
        assert response.status_code == 403

    def test_employer_can_access(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("talent-discover"))
        assert response.status_code == 200

    def test_empty_state_no_filters(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("talent-discover"))
        assert b"Discover students with the skills your company needs." in response.content

    def test_empty_state_no_results_with_filters(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("talent-discover"), {"q": "nonexistent-xyz"})
        assert b"No students matched your current filters." in response.content
        assert b"Clear filters" in response.content

    def test_search_finds_matching_candidate(self, client):
        make_discoverable_profile(headline="Django Backend Engineer")
        make_discoverable_profile(headline="Social Media Manager")
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("talent-discover"), {"q": "django"})
        assert b"Django Backend Engineer" in response.content
        assert b"Social Media Manager" not in response.content

    def test_skill_filter_via_web(self, client):
        profile = make_discoverable_profile(headline="Has Python")
        skill = Skill.objects.create(name="Python")
        StudentSkill.objects.create(student_profile=profile, skill=skill)
        make_discoverable_profile(headline="No Python")

        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("talent-discover"), {"skills": "Python"})
        assert b"Has Python" in response.content
        assert b"No Python" not in response.content

    def test_result_count_shown(self, client):
        make_discoverable_profile()
        make_discoverable_profile()
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("talent-discover"))
        assert b"2 students found" in response.content


@pytest.mark.django_db
class TestSaveUnsaveWeb:
    def test_employer_can_save_and_unsave_from_discovery_page(self, client):
        profile = make_discoverable_profile()
        employer = EmployerFactory()
        client.force_login(employer.owner)

        response = client.post(
            reverse("talent-save", args=[profile.user.username]),
            {"next": reverse("talent-discover")},
        )
        assert response.status_code == 302
        assert SavedCandidate.objects.filter(employer=employer, student=profile.user).exists()

        response = client.post(
            reverse("talent-unsave", args=[profile.user.username]),
            {"next": reverse("talent-discover")},
        )
        assert response.status_code == 302
        assert not SavedCandidate.objects.filter(employer=employer, student=profile.user).exists()

    def test_student_cannot_save_candidates(self, client):
        profile = make_discoverable_profile()
        student = StudentFactory()
        client.force_login(student)
        response = client.post(reverse("talent-save", args=[profile.user.username]))
        assert response.status_code == 403

    def test_saved_candidates_list_shows_only_own(self, client):
        profile_a = make_discoverable_profile(headline="Saved by A")
        profile_b = make_discoverable_profile(headline="Saved by B")
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        SavedCandidate.objects.create(employer=employer_a, student=profile_a.user)
        SavedCandidate.objects.create(employer=employer_b, student=profile_b.user)

        client.force_login(employer_a.owner)
        response = client.get(reverse("talent-saved-list"))
        assert b"Saved by A" in response.content
        assert b"Saved by B" not in response.content

    def test_malicious_next_does_not_cause_open_redirect(self, client):
        """`next` is validated through core.utils.safe_next_url — a
        crafted off-site (or protocol-relative `//host`) value must fall
        back to the view's own default redirect, never be followed."""
        profile = make_discoverable_profile()
        employer = EmployerFactory()
        client.force_login(employer.owner)

        for malicious_next in [
            "https://evil.example.com/phish",
            "//evil.example.com/phish",
            "http://evil.example.com",
            "javascript:alert(1)",
        ]:
            response = client.post(
                reverse("talent-save", args=[profile.user.username]),
                {"next": malicious_next},
            )
            assert response.status_code == 302
            assert response.url == reverse("talent-discover")
            assert "evil.example.com" not in response.url
            assert not response.url.startswith("javascript:")

    def test_saved_candidate_appears_in_dashboard_count(self, client):
        profile = make_discoverable_profile()
        employer = EmployerFactory()
        SavedCandidate.objects.create(employer=employer, student=profile.user)

        client.force_login(employer.owner)
        response = client.get(reverse("dashboard"))
        content = response.content.decode()
        assert '<span class="stat-value">1</span>' in content


@pytest.mark.django_db
class TestDiscoverabilityToggleWeb:
    def test_student_can_enable_discoverability(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.post(
            reverse("profile-edit"),
            {
                "headline": "Aspiring Developer",
                "about": "",
                "country": "",
                "city": "",
                "linkedin_url": "",
                "github_url": "",
                "portfolio_url": "",
                "visibility": "public",
                "is_discoverable": "on",
                "work_mode_preference": "",
                "employment_interest": [],
                "availability": "",
                "preferred_locations": "",
            },
        )
        assert response.status_code == 302
        profile = get_or_create_profile(student)
        assert profile.is_discoverable is True
        assert profile.visibility == "public"

    def test_dashboard_shows_discoverable_status(self, client):
        student = StudentFactory()
        StudentProfile.objects.create(
            user=student,
            headline="Dev",
            visibility=StudentProfile.Visibility.PUBLIC,
            is_discoverable=True,
        )
        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert b"Discoverable" in response.content

    def test_dashboard_shows_not_discoverable_by_default(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert b"Not discoverable" in response.content

    def test_toggling_off_removes_from_discovery_immediately(self, client):
        profile = make_discoverable_profile(headline="Findable")
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("talent-discover"))
        assert b"Findable" in response.content

        profile.is_discoverable = False
        profile.save(update_fields=["is_discoverable"])

        response = client.get(reverse("talent-discover"))
        assert b"Findable" not in response.content


@pytest.mark.django_db
class TestFullIsolationMatrix:
    """Automated equivalent of the mandatory live multi-actor test."""

    def test_full_matrix(self, client):
        profile_a = make_discoverable_profile(username="talentA", headline="Talent A Headline")
        make_discoverable_profile(username="talentB", headline="Talent B Headline")
        student_c = StudentFactory(username="talentC")
        profile_c = StudentProfile.objects.create(
            user=student_c,
            headline="Talent C Headline",
            visibility=StudentProfile.Visibility.PRIVATE,
            is_discoverable=False,
        )

        employer_a = EmployerFactory()
        employer_b = EmployerFactory()

        client_a = Client()
        client_a.force_login(employer_a.owner)
        client_b = Client()
        client_b.force_login(employer_b.owner)

        # Employer A can discover A and B, not C.
        resp = client_a.get(reverse("talent-discover"))
        assert b"Talent A Headline" in resp.content
        assert b"Talent B Headline" in resp.content
        assert b"Talent C Headline" not in resp.content

        # Employer B: same pool (discovery isn't employer-specific).
        resp = client_b.get(reverse("talent-discover"))
        assert b"Talent A Headline" in resp.content
        assert b"Talent B Headline" in resp.content
        assert b"Talent C Headline" not in resp.content

        # Student A cannot access employer discovery.
        student_client_a = Client()
        student_client_a.force_login(profile_a.user)
        resp = student_client_a.get(reverse("talent-discover"))
        assert resp.status_code == 403

        # Student C's public profile is also private (both paths respect
        # the same visibility field, per the two-path design).
        resp = client.get(reverse("student-public-profile", args=["talentC"]))
        assert resp.status_code == 404

        # Make Student C discoverable — appears without a server restart.
        profile_c.visibility = StudentProfile.Visibility.PUBLIC
        profile_c.is_discoverable = True
        profile_c.save(update_fields=["visibility", "is_discoverable"])

        resp = client_a.get(reverse("talent-discover"))
        assert b"Talent C Headline" in resp.content

        resp = client.get(reverse("student-public-profile", args=["talentC"]))
        assert resp.status_code == 200


@pytest.mark.django_db
class TestSaveCandidateWithoutCompanyProfile:
    """Regression coverage for the web layer of the same bug fixed in
    students/talent_tests.py::TestSaveCandidateWithoutCompanyProfile — an
    employer with no completed company profile must be redirected to
    create one, not hit a raw IntegrityError."""

    def test_save_without_company_profile_redirects_to_company_edit(self, client):
        profile = make_discoverable_profile()
        employer_user = EmployerUserFactory()
        client.force_login(employer_user)
        response = client.post(reverse("talent-save", args=[profile.user.username]))
        assert response.status_code == 302
        assert response.url == reverse("company-profile-edit")
        assert not SavedCandidate.objects.filter(student=profile.user).exists()

    def test_saved_list_without_company_profile_redirects(self, client):
        employer_user = EmployerUserFactory()
        client.force_login(employer_user)
        response = client.get(reverse("talent-saved-list"))
        assert response.status_code == 302
        assert response.url == reverse("company-profile-edit")

    def test_discovery_page_still_works_without_company_profile(self, client):
        make_discoverable_profile()
        employer_user = EmployerUserFactory()
        client.force_login(employer_user)
        response = client.get(reverse("talent-discover"))
        assert response.status_code == 200

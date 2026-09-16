import pytest
from django.urls import reverse

from core.factories import EmployerFactory, StudentFactory
from students.talent_tests import make_discoverable_profile

from . import services
from .models import EmployerTalentSearch, StudentOpportunitySearch


@pytest.mark.django_db
class TestEmployerSavedSearchWebAccess:
    def test_anonymous_redirected_to_login(self, client):
        response = client.get(reverse("saved-talent-searches"))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_student_gets_403(self, client):
        client.force_login(StudentFactory())
        response = client.get(reverse("saved-talent-searches"))
        assert response.status_code == 403

    def test_employer_sees_own_searches(self, client):
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        client.force_login(employer.owner)
        response = client.get(reverse("saved-talent-searches"))
        assert response.status_code == 200
        assert b"Python devs" in response.content

    def test_employer_does_not_see_another_employers_searches(self, client):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        services.create_talent_search(employer_b, "Not mine", {})
        client.force_login(employer_a.owner)
        response = client.get(reverse("saved-talent-searches"))
        assert b"Not mine" not in response.content

    def test_empty_state_shown(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("saved-talent-searches"))
        assert b"any saved searches" in response.content


@pytest.mark.django_db
class TestSaveTalentSearchWeb:
    def test_saves_current_querystring_as_criteria(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.post(
            reverse("save-talent-search"),
            {"name": "Remote Python devs", "q": "Python", "work_mode": "remote"},
            follow=True,
        )
        assert response.status_code == 200
        search = EmployerTalentSearch.objects.get(employer=employer, name="Remote Python devs")
        assert search.criteria == {"q": "Python", "work_mode": "remote"}

    def test_requires_a_name(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.post(reverse("save-talent-search"), {"q": "Python"}, follow=True)
        assert response.status_code == 200
        assert not EmployerTalentSearch.objects.filter(employer=employer).exists()

    def test_over_limit_shows_error_not_500(self, client):
        employer = EmployerFactory()
        for i in range(20):
            services.create_talent_search(employer, f"Search {i}", {})
        client.force_login(employer.owner)
        response = client.post(reverse("save-talent-search"), {"name": "One too many"}, follow=True)
        assert response.status_code == 200
        assert not EmployerTalentSearch.objects.filter(
            employer=employer, name="One too many"
        ).exists()

    def test_discovery_page_embeds_hidden_criteria_fields_for_employer(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("talent-discover"), {"q": "Python"})
        assert response.status_code == 200
        assert b'action="' + reverse("save-talent-search").encode() in response.content
        assert b'name="q" value="Python"' in response.content


@pytest.mark.django_db
class TestTalentSearchActionWeb:
    def test_owner_can_deactivate_and_reactivate(self, client):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {})
        client.force_login(employer.owner)
        client.post(reverse("talent-search-action", args=[search.pk, "deactivate"]))
        search.refresh_from_db()
        assert search.is_active is False

        client.post(reverse("talent-search-action", args=[search.pk, "activate"]))
        search.refresh_from_db()
        assert search.is_active is True

    def test_owner_can_delete(self, client):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {})
        client.force_login(employer.owner)
        client.post(reverse("talent-search-action", args=[search.pk, "delete"]))
        assert not EmployerTalentSearch.objects.filter(pk=search.pk).exists()

    def test_cross_owner_action_404s(self, client):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        search = services.create_talent_search(employer_a, "Mine", {})
        client.force_login(employer_b.owner)
        response = client.post(reverse("talent-search-action", args=[search.pk, "deactivate"]))
        assert response.status_code == 404


@pytest.mark.django_db
class TestStudentSavedSearchWebAccess:
    def test_anonymous_redirected_to_login(self, client):
        response = client.get(reverse("saved-opportunity-searches"))
        assert response.status_code == 302
        assert "/login/" in response.url

    def test_employer_gets_403(self, client):
        client.force_login(EmployerFactory().owner)
        response = client.get(reverse("saved-opportunity-searches"))
        assert response.status_code == 403

    def test_student_sees_own_searches(self, client):
        student = StudentFactory()
        services.create_opportunity_search(student, "Backend jobs", {"q": "Backend"})
        client.force_login(student)
        response = client.get(reverse("saved-opportunity-searches"))
        assert response.status_code == 200
        assert b"Backend jobs" in response.content

    def test_student_does_not_see_another_students_searches(self, client):
        student_a = StudentFactory()
        student_b = StudentFactory()
        services.create_opportunity_search(student_b, "Not mine", {})
        client.force_login(student_a)
        response = client.get(reverse("saved-opportunity-searches"))
        assert b"Not mine" not in response.content


@pytest.mark.django_db
class TestSaveOpportunitySearchWeb:
    def test_saves_current_querystring_as_criteria(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.post(
            reverse("save-opportunity-search"),
            {"name": "Backend jobs", "q": "Backend", "type": "job"},
            follow=True,
        )
        assert response.status_code == 200
        search = StudentOpportunitySearch.objects.get(student=student, name="Backend jobs")
        assert search.criteria == {"q": "Backend", "type": "job"}

    def test_requires_a_name(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.post(reverse("save-opportunity-search"), {"q": "Backend"}, follow=True)
        assert response.status_code == 200
        assert not StudentOpportunitySearch.objects.filter(student=student).exists()

    def test_browse_page_embeds_hidden_criteria_fields_for_student(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("opportunity-browse"), {"q": "Backend"})
        assert response.status_code == 200
        assert b'action="' + reverse("save-opportunity-search").encode() in response.content
        assert b'name="q" value="Backend"' in response.content

    def test_anonymous_visitor_sees_no_save_search_form(self, client):
        response = client.get(reverse("opportunity-browse"))
        assert response.status_code == 200
        assert reverse("save-opportunity-search").encode() not in response.content

    def test_employer_sees_no_save_search_form_on_public_browse(self, client):
        client.force_login(EmployerFactory().owner)
        response = client.get(reverse("opportunity-browse"))
        assert response.status_code == 200
        assert reverse("save-opportunity-search").encode() not in response.content


@pytest.mark.django_db
class TestOpportunitySearchActionWeb:
    def test_owner_can_deactivate_and_delete(self, client):
        student = StudentFactory()
        search = services.create_opportunity_search(student, "Backend jobs", {})
        client.force_login(student)
        client.post(reverse("opportunity-search-action", args=[search.pk, "deactivate"]))
        search.refresh_from_db()
        assert search.is_active is False

        client.post(reverse("opportunity-search-action", args=[search.pk, "delete"]))
        assert not StudentOpportunitySearch.objects.filter(pk=search.pk).exists()

    def test_cross_owner_action_404s(self, client):
        student_a = StudentFactory()
        student_b = StudentFactory()
        search = services.create_opportunity_search(student_a, "Mine", {})
        client.force_login(student_b)
        response = client.post(reverse("opportunity-search-action", args=[search.pk, "deactivate"]))
        assert response.status_code == 404


@pytest.mark.django_db
class TestDashboardIntegration:
    def test_employer_dashboard_shows_active_search_count(self, client):
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {})
        client.force_login(employer.owner)
        response = client.get(reverse("dashboard"))
        assert response.status_code == 200
        assert b"Saved searches" in response.content

    def test_student_dashboard_shows_active_search_count(self, client):
        student = StudentFactory()
        services.create_opportunity_search(student, "Backend jobs", {})
        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        assert response.status_code == 200
        assert b"Saved searches" in response.content

    def test_employer_dashboard_shows_recent_alert(self, client):
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_discoverable_profile(headline="Python backend developer")
        services.evaluate_candidate_saved_searches(profile)
        client.force_login(employer.owner)
        response = client.get(reverse("dashboard"))
        assert b"Recent saved-search alerts" in response.content

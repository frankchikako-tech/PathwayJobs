from datetime import date, timedelta

import pytest
from django.urls import reverse

from core.factories import EmployerFactory, EmployerUserFactory, StudentFactory
from employers.models import Employer
from opportunities.models import Opportunity
from opportunities.services import transition_opportunity_status
from opportunities.tests import make_publishable_opportunity


@pytest.mark.django_db
class TestOpportunityManagementAccess:
    def test_unauthenticated_redirected_to_login(self, client):
        response = client.get(reverse("opportunity-list"))
        assert response.status_code == 302
        assert reverse("login") in response.url

    def test_student_gets_403(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("opportunity-list"))
        assert response.status_code == 403

    def test_employer_without_profile_redirected_to_create_profile(self, client):
        employer_user = EmployerUserFactory()
        client.force_login(employer_user)
        response = client.get(reverse("opportunity-list"))
        assert response.status_code == 302
        assert response.url == reverse("company-profile-edit")


@pytest.mark.django_db
class TestOpportunityCreateWeb:
    def test_employer_can_create_draft(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)

        response = client.post(
            reverse("opportunity-create"),
            {"title": "New Role", "opportunity_type": "job", "openings": 1},
        )
        assert response.status_code == 302
        assert response.url == reverse("opportunity-list")
        opp = Opportunity.objects.get(employer=employer, title="New Role")
        assert opp.status == Opportunity.Status.DRAFT

    def test_type_preselected_from_query_param(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("opportunity-create") + "?type=internship")
        assert response.status_code == 200
        assert b'value="internship" selected' in response.content

    def test_invalid_submission_shows_errors_not_saved(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.post(
            reverse("opportunity-create"), {"title": "", "opportunity_type": "job"}
        )
        assert response.status_code == 400
        assert not Opportunity.objects.filter(employer=employer).exists()


@pytest.mark.django_db
class TestOpportunityEditWeb:
    def test_employer_can_edit_own_draft(self, client):
        employer = EmployerFactory()
        opp = Opportunity.objects.create(
            employer=employer, title="Old Title", opportunity_type=Opportunity.OpportunityType.JOB
        )
        client.force_login(employer.owner)
        response = client.post(
            reverse("opportunity-edit", args=[opp.pk]),
            {"title": "New Title", "opportunity_type": "job", "openings": 1},
        )
        assert response.status_code == 302
        opp.refresh_from_db()
        assert opp.title == "New Title"

    def test_employer_cannot_edit_another_employers_opportunity(self, client):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opp_b = Opportunity.objects.create(
            employer=employer_b, title="B Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        client.force_login(employer_a.owner)
        response = client.get(reverse("opportunity-edit", args=[opp_b.pk]))
        assert response.status_code == 404

    def test_archived_opportunity_is_not_editable(self, client):
        employer = EmployerFactory()
        opp = Opportunity.objects.create(
            employer=employer,
            title="Role",
            opportunity_type=Opportunity.OpportunityType.JOB,
            status=Opportunity.Status.ARCHIVED,
        )
        client.force_login(employer.owner)
        response = client.get(reverse("opportunity-edit", args=[opp.pk]))
        assert response.status_code == 403


@pytest.mark.django_db
class TestOpportunityActionWeb:
    def test_publish_success(self, client):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        client.force_login(employer.owner)
        response = client.post(reverse("opportunity-action", args=[opp.pk, "publish"]))
        assert response.status_code == 302
        opp.refresh_from_db()
        assert opp.status == Opportunity.Status.PUBLISHED

    def test_publish_missing_fields_stays_draft(self, client):
        employer = EmployerFactory()
        opp = Opportunity.objects.create(
            employer=employer, title="Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        client.force_login(employer.owner)
        response = client.post(reverse("opportunity-action", args=[opp.pk, "publish"]), follow=True)
        opp.refresh_from_db()
        assert opp.status == Opportunity.Status.DRAFT
        assert b"Cannot publish yet" in response.content

    def test_full_pause_reopen_close_archive_cycle(self, client):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        client.force_login(employer.owner)

        client.post(reverse("opportunity-action", args=[opp.pk, "publish"]))
        opp.refresh_from_db()
        assert opp.status == "published"

        client.post(reverse("opportunity-action", args=[opp.pk, "pause"]))
        opp.refresh_from_db()
        assert opp.status == "paused"

        client.post(reverse("opportunity-action", args=[opp.pk, "reopen"]))
        opp.refresh_from_db()
        assert opp.status == "published"

        client.post(reverse("opportunity-action", args=[opp.pk, "close"]))
        opp.refresh_from_db()
        assert opp.status == "closed"

        client.post(reverse("opportunity-action", args=[opp.pk, "archive"]))
        opp.refresh_from_db()
        assert opp.status == "archived"

    def test_action_on_other_employers_opportunity_404s(self, client):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opp_b = make_publishable_opportunity(employer_b)

        client.force_login(employer_a.owner)
        response = client.post(reverse("opportunity-action", args=[opp_b.pk, "publish"]))
        assert response.status_code == 404
        opp_b.refresh_from_db()
        assert opp_b.status == Opportunity.Status.DRAFT


@pytest.mark.django_db
class TestOpportunityManagementDataIsolation:
    def test_employer_a_sees_only_own_opportunities_in_list(self, client):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        Opportunity.objects.create(
            employer=employer_a, title="A Exclusive Role", opportunity_type="job"
        )
        Opportunity.objects.create(
            employer=employer_b, title="B Exclusive Role", opportunity_type="job"
        )

        client.force_login(employer_a.owner)
        response = client.get(reverse("opportunity-list"))
        assert b"A Exclusive Role" in response.content
        assert b"B Exclusive Role" not in response.content


@pytest.mark.django_db
class TestPublicOpportunityBrowsing:
    def test_only_published_visible(self, client):
        employer = EmployerFactory()
        published = make_publishable_opportunity(employer, title="Published Role")
        transition_opportunity_status(published, Opportunity.Status.PUBLISHED, actor=employer.owner)
        Opportunity.objects.create(employer=employer, title="Draft Role", opportunity_type="job")

        response = client.get(reverse("opportunity-browse"))
        assert b"Published Role" in response.content
        assert b"Draft Role" not in response.content

    def test_draft_detail_404_publicly(self, client):
        employer = EmployerFactory()
        draft = Opportunity.objects.create(
            employer=employer, title="Draft Role", opportunity_type="job"
        )
        response = client.get(reverse("opportunity-detail", args=[draft.pk]))
        assert response.status_code == 404

    def test_search_finds_matching_title(self, client):
        employer = EmployerFactory()
        match = make_publishable_opportunity(employer, title="Backend Engineer")
        other = make_publishable_opportunity(employer, title="Marketing Assistant")
        for o in (match, other):
            transition_opportunity_status(o, Opportunity.Status.PUBLISHED, actor=employer.owner)

        response = client.get(reverse("opportunity-browse"), {"q": "Backend"})
        assert b"Backend Engineer" in response.content
        assert b"Marketing Assistant" not in response.content

    def test_filter_by_work_mode(self, client):
        employer = EmployerFactory()
        remote = make_publishable_opportunity(
            employer, title="Remote Role", work_mode=Employer.WorkMode.REMOTE
        )
        onsite = make_publishable_opportunity(
            employer, title="Onsite Role", work_mode=Employer.WorkMode.ONSITE, location="Provo, UT"
        )
        for o in (remote, onsite):
            transition_opportunity_status(o, Opportunity.Status.PUBLISHED, actor=employer.owner)

        response = client.get(reverse("opportunity-browse"), {"work_mode": "remote"})
        assert b"Remote Role" in response.content
        assert b"Onsite Role" not in response.content

    def test_no_results_message(self, client):
        response = client.get(reverse("opportunity-browse"), {"q": "nothing-matches-this-xyz"})
        assert b"No opportunities match your search" in response.content

    def test_pagination_across_pages(self, client):
        employer = EmployerFactory()
        for i in range(15):
            o = make_publishable_opportunity(employer, title=f"Role {i}")
            transition_opportunity_status(o, Opportunity.Status.PUBLISHED, actor=employer.owner)

        first_page = client.get(reverse("opportunity-browse"))
        assert b"Page 1 of 2" in first_page.content

        second_page = client.get(reverse("opportunity-browse"), {"page": 2})
        assert b"Page 2 of 2" in second_page.content

    def test_expired_deadline_displayed_on_detail_page(self, client):
        # Publish while the deadline is still valid (a past deadline is
        # correctly rejected at publish time — see NotPublishableError),
        # then simulate the deadline lapsing after publication, which is a
        # real scenario the system deliberately still allows to display.
        employer = EmployerFactory()
        opp = make_publishable_opportunity(
            employer, application_deadline=date.today() + timedelta(days=2)
        )
        transition_opportunity_status(opp, Opportunity.Status.PUBLISHED, actor=employer.owner)
        opp.application_deadline = date.today() - timedelta(days=2)
        opp.save(update_fields=["application_deadline"])

        response = client.get(reverse("opportunity-detail", args=[opp.pk]))
        assert b"deadline has passed" in response.content


@pytest.mark.django_db
class TestDashboardShowsRealOpportunityData:
    def test_dashboard_shows_real_counts_and_no_fake_applications(self, client):
        employer = EmployerFactory()
        Opportunity.objects.create(employer=employer, title="Draft One", opportunity_type="job")
        published = make_publishable_opportunity(employer, title="Published One")
        transition_opportunity_status(published, Opportunity.Status.PUBLISHED, actor=employer.owner)

        client.force_login(employer.owner)
        response = client.get(reverse("dashboard"))
        assert response.status_code == 200
        assert b"Draft One" in response.content
        assert b"Published One" in response.content
        # Overview stat tiles reflect real counts, not placeholders.
        content = response.content.decode()
        assert '<span class="stat-value">2</span>' in content  # total
        assert '<span class="stat-value">1</span>' in content  # published (and drafts)

    def test_quick_action_links_go_to_prefilled_create_form(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("dashboard"))
        assert f"{reverse('opportunity-create')}?type=job".encode() in response.content
        assert f"{reverse('opportunity-create')}?type=internship".encode() in response.content

    def test_new_employer_dashboard_still_shows_empty_opportunities_state(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("dashboard"))
        assert b"No opportunities yet" in response.content

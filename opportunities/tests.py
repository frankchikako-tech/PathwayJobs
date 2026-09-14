from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from core.factories import AdminFactory, EmployerFactory, EmployerUserFactory, StudentFactory
from employers.models import Employer
from opportunities.forms import OpportunityForm, get_or_create_skill, parse_skill_names
from opportunities.models import Opportunity, Skill
from opportunities.services import (
    InvalidTransitionError,
    NotPublishableError,
    transition_opportunity_status,
)


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_publishable_opportunity(employer, **overrides):
    defaults = dict(
        employer=employer,
        title="Junior Python Developer",
        opportunity_type=Opportunity.OpportunityType.JOB,
        employment_type=Opportunity.EmploymentType.FULL_TIME,
        description="Build things.",
        work_mode=Employer.WorkMode.REMOTE,
    )
    defaults.update(overrides)
    return Opportunity.objects.create(**defaults)


@pytest.mark.django_db
class TestOpportunityModel:
    def test_valid_job_employment_types(self):
        employer = EmployerFactory()
        for et in [
            Opportunity.EmploymentType.FULL_TIME,
            Opportunity.EmploymentType.PART_TIME,
            Opportunity.EmploymentType.CONTRACT,
            Opportunity.EmploymentType.TEMPORARY,
        ]:
            opp = Opportunity(
                employer=employer,
                title="Role",
                opportunity_type=Opportunity.OpportunityType.JOB,
                employment_type=et,
            )
            opp.clean()  # should not raise

    def test_valid_internship_employment_types(self):
        employer = EmployerFactory()
        for et in [
            Opportunity.EmploymentType.INTERNSHIP,
            Opportunity.EmploymentType.INTERNSHIP_TO_FULL_TIME,
            Opportunity.EmploymentType.INTERNSHIP_TO_PART_TIME,
        ]:
            opp = Opportunity(
                employer=employer,
                title="Role",
                opportunity_type=Opportunity.OpportunityType.INTERNSHIP,
                employment_type=et,
            )
            opp.clean()

    def test_invalid_employment_type_for_opportunity_type(self):
        employer = EmployerFactory()
        opp = Opportunity(
            employer=employer,
            title="Role",
            opportunity_type=Opportunity.OpportunityType.JOB,
            employment_type=Opportunity.EmploymentType.INTERNSHIP,
        )
        with pytest.raises(ValidationError):
            opp.clean()

    def test_compensation_max_below_min_invalid(self):
        employer = EmployerFactory()
        opp = Opportunity(
            employer=employer,
            title="Role",
            opportunity_type=Opportunity.OpportunityType.JOB,
            compensation_min=Decimal("1000"),
            compensation_max=Decimal("500"),
        )
        with pytest.raises(ValidationError):
            opp.clean()

    def test_compensation_valid_range(self):
        employer = EmployerFactory()
        opp = Opportunity(
            employer=employer,
            title="Role",
            opportunity_type=Opportunity.OpportunityType.JOB,
            compensation_min=Decimal("500"),
            compensation_max=Decimal("800"),
        )
        opp.clean()

    def test_is_expired_true_for_past_deadline(self):
        employer = EmployerFactory()
        opp = Opportunity.objects.create(
            employer=employer,
            title="Role",
            opportunity_type=Opportunity.OpportunityType.JOB,
            application_deadline=date.today() - timedelta(days=1),
        )
        assert opp.is_expired is True

    def test_is_expired_false_for_future_or_no_deadline(self):
        employer = EmployerFactory()
        opp = Opportunity.objects.create(
            employer=employer, title="Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        assert opp.is_expired is False
        opp.application_deadline = date.today() + timedelta(days=5)
        assert opp.is_expired is False

    def test_missing_fields_for_publish_on_bare_draft(self):
        employer = EmployerFactory()
        opp = Opportunity.objects.create(
            employer=employer, title="Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        missing = opp.missing_fields_for_publish()
        assert missing  # description, work_mode, employment_type all absent
        assert opp.can_publish() is False

    def test_can_publish_true_when_complete(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        assert opp.can_publish() is True

    def test_location_required_unless_remote(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer, work_mode=Employer.WorkMode.ONSITE, location="")
        missing = opp.missing_fields_for_publish()
        assert any("Location" in m for m in missing)

    def test_location_not_required_when_remote(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer, work_mode=Employer.WorkMode.REMOTE, location="")
        assert opp.can_publish() is True

    def test_past_deadline_blocks_publish(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(
            employer, application_deadline=date.today() - timedelta(days=1)
        )
        missing = opp.missing_fields_for_publish()
        assert any("deadline" in m.lower() for m in missing)


@pytest.mark.django_db
class TestOpportunityStatusTransitions:
    def test_publish_requires_no_missing_fields(self):
        employer = EmployerFactory()
        opp = Opportunity.objects.create(
            employer=employer, title="Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        admin = AdminFactory()
        with pytest.raises(NotPublishableError):
            transition_opportunity_status(opp, Opportunity.Status.PUBLISHED, actor=admin)
        opp.refresh_from_db()
        assert opp.status == Opportunity.Status.DRAFT

    def test_publish_sets_published_at(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        admin = AdminFactory()
        transition_opportunity_status(opp, Opportunity.Status.PUBLISHED, actor=admin)
        opp.refresh_from_db()
        assert opp.status == Opportunity.Status.PUBLISHED
        assert opp.published_at is not None

    def test_reopen_does_not_reset_published_at(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        admin = AdminFactory()
        transition_opportunity_status(opp, Opportunity.Status.PUBLISHED, actor=admin)
        opp.refresh_from_db()
        first_published_at = opp.published_at

        transition_opportunity_status(opp, Opportunity.Status.PAUSED, actor=admin)
        transition_opportunity_status(opp, Opportunity.Status.PUBLISHED, actor=admin)
        opp.refresh_from_db()
        assert opp.published_at == first_published_at

    def test_close_sets_closed_at(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        admin = AdminFactory()
        transition_opportunity_status(opp, Opportunity.Status.PUBLISHED, actor=admin)
        transition_opportunity_status(opp, Opportunity.Status.CLOSED, actor=admin)
        opp.refresh_from_db()
        assert opp.closed_at is not None

    def test_draft_to_archived_allowed(self):
        employer = EmployerFactory()
        opp = Opportunity.objects.create(
            employer=employer, title="Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        admin = AdminFactory()
        transition_opportunity_status(opp, Opportunity.Status.ARCHIVED, actor=admin)
        opp.refresh_from_db()
        assert opp.status == Opportunity.Status.ARCHIVED

    def test_archived_to_published_rejected(self):
        employer = EmployerFactory()
        opp = Opportunity.objects.create(
            employer=employer,
            title="Role",
            opportunity_type=Opportunity.OpportunityType.JOB,
            status=Opportunity.Status.ARCHIVED,
        )
        admin = AdminFactory()
        with pytest.raises(InvalidTransitionError):
            transition_opportunity_status(opp, Opportunity.Status.PUBLISHED, actor=admin)

    def test_audit_log_written_on_publish(self):
        from core.models import AuditLog

        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        admin = AdminFactory()
        transition_opportunity_status(opp, Opportunity.Status.PUBLISHED, actor=admin)

        log = AuditLog.objects.get(target_type="Opportunity", target_id=str(opp.pk))
        assert log.action == "opportunity.published"
        assert log.metadata == {"from": "draft", "to": "published"}


@pytest.mark.django_db
class TestOpportunityForm:
    def test_minimal_valid_draft(self):
        form = OpportunityForm(
            data={"title": "Role", "opportunity_type": Opportunity.OpportunityType.JOB, "openings": 1}
        )
        assert form.is_valid(), form.errors

    def test_title_required(self):
        form = OpportunityForm(
            data={"title": "", "opportunity_type": Opportunity.OpportunityType.JOB, "openings": 1}
        )
        assert not form.is_valid()
        assert "title" in form.errors

    def test_opportunity_type_required(self):
        form = OpportunityForm(data={"title": "Role", "opportunity_type": "", "openings": 1})
        assert not form.is_valid()
        assert "opportunity_type" in form.errors

    def test_compensation_range_requires_currency_and_period(self):
        form = OpportunityForm(
            data={
                "title": "Role",
                "opportunity_type": Opportunity.OpportunityType.JOB,
                "openings": 1,
                "compensation_type": Opportunity.CompensationType.RANGE,
                "compensation_min": "500",
                "compensation_max": "800",
            }
        )
        assert not form.is_valid()
        assert "compensation_currency" in form.errors
        assert "pay_period" in form.errors

    def test_currency_must_be_three_letters(self):
        form = OpportunityForm(
            data={
                "title": "Role",
                "opportunity_type": Opportunity.OpportunityType.JOB,
                "openings": 1,
                "compensation_type": Opportunity.CompensationType.RANGE,
                "compensation_min": "500",
                "compensation_max": "800",
                "compensation_currency": "US Dollars",
                "pay_period": Opportunity.PayPeriod.MONTH,
            }
        )
        assert not form.is_valid()
        assert "compensation_currency" in form.errors

    def test_skills_saved_and_deduped_case_insensitively(self):
        employer = EmployerFactory()
        form = OpportunityForm(
            data={
                "title": "Role",
                "opportunity_type": Opportunity.OpportunityType.JOB,
                "openings": 1,
                "required_skills_input": "Python, SQL, python",
            }
        )
        assert form.is_valid(), form.errors
        opportunity = form.save(commit=False)
        opportunity.employer = employer
        opportunity.save()
        form.save_skills(opportunity)

        names = sorted(s.name for s in opportunity.required_skills.all())
        assert names == ["Python", "SQL"]
        assert Skill.objects.count() == 2


class TestSkillHelpers:
    @pytest.mark.django_db
    def test_get_or_create_skill_is_case_insensitive(self):
        first = get_or_create_skill("Django")
        second = get_or_create_skill("django")
        assert first.pk == second.pk
        assert Skill.objects.count() == 1

    def test_parse_skill_names_dedupes_and_strips(self):
        assert parse_skill_names(" Python, SQL ,python,  ,SQL") == ["Python", "SQL"]

    def test_parse_skill_names_empty(self):
        assert parse_skill_names("") == []
        assert parse_skill_names(None) == []


@pytest.mark.django_db
class TestPublicOpportunityAPI:
    def test_only_published_appear_in_list(self):
        employer = EmployerFactory()
        published = make_publishable_opportunity(employer, title="Published Role")
        transition_opportunity_status(
            published, Opportunity.Status.PUBLISHED, actor=employer.owner
        )
        Opportunity.objects.create(
            employer=employer, title="Draft Role", opportunity_type=Opportunity.OpportunityType.JOB
        )

        response = APIClient().get(reverse("api-opportunity-list"))
        titles = [item["title"] for item in response.data["results"]]
        assert titles == ["Published Role"]

    def test_draft_detail_returns_404(self):
        employer = EmployerFactory()
        draft = Opportunity.objects.create(
            employer=employer, title="Draft Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        response = APIClient().get(reverse("api-opportunity-detail", args=[draft.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_published_detail_returns_200(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        transition_opportunity_status(opp, Opportunity.Status.PUBLISHED, actor=employer.owner)

        response = APIClient().get(reverse("api-opportunity-detail", args=[opp.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["title"] == opp.title
        assert response.data["employer"]["name"] == employer.name

    def test_search_by_title(self):
        employer = EmployerFactory()
        match = make_publishable_opportunity(employer, title="Backend Engineer")
        other = make_publishable_opportunity(employer, title="Marketing Assistant")
        for o in (match, other):
            transition_opportunity_status(o, Opportunity.Status.PUBLISHED, actor=employer.owner)

        response = APIClient().get(reverse("api-opportunity-list"), {"q": "Backend"})
        titles = [item["title"] for item in response.data["results"]]
        assert titles == ["Backend Engineer"]

    def test_filter_by_type(self):
        employer = EmployerFactory()
        job = make_publishable_opportunity(employer, title="A Job")
        internship = make_publishable_opportunity(
            employer,
            title="An Internship",
            opportunity_type=Opportunity.OpportunityType.INTERNSHIP,
            employment_type=Opportunity.EmploymentType.INTERNSHIP,
        )
        for o in (job, internship):
            transition_opportunity_status(o, Opportunity.Status.PUBLISHED, actor=employer.owner)

        response = APIClient().get(reverse("api-opportunity-list"), {"type": "internship"})
        titles = [item["title"] for item in response.data["results"]]
        assert titles == ["An Internship"]

    def test_no_results_behavior(self):
        response = APIClient().get(reverse("api-opportunity-list"), {"q": "nonexistent-xyz"})
        assert response.status_code == status.HTTP_200_OK
        assert response.data["results"] == []

    def test_pagination(self):
        employer = EmployerFactory()
        for i in range(25):
            o = make_publishable_opportunity(employer, title=f"Role {i}")
            transition_opportunity_status(o, Opportunity.Status.PUBLISHED, actor=employer.owner)

        response = APIClient().get(reverse("api-opportunity-list"))
        assert response.data["count"] == 25
        assert len(response.data["results"]) == 20  # DRF default PAGE_SIZE from settings
        assert response.data["next"] is not None


@pytest.mark.django_db
class TestEmployerOpportunityAPI:
    def test_employer_can_create_opportunity(self):
        employer = EmployerFactory()
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-my-opportunity-list"),
            {"title": "New Role", "opportunity_type": "job"},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert Opportunity.objects.get(pk=response.data["id"]).employer == employer

    def test_employer_without_profile_cannot_create(self):
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        response = client.post(
            reverse("api-my-opportunity-list"),
            {"title": "New Role", "opportunity_type": "job"},
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_student_cannot_create_opportunity(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-my-opportunity-list"),
            {"title": "New Role", "opportunity_type": "job"},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_anonymous_cannot_create_opportunity(self):
        response = APIClient().post(
            reverse("api-my-opportunity-list"),
            {"title": "New Role", "opportunity_type": "job"},
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_employer_a_list_excludes_employer_b_opportunities(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        make_publishable_opportunity(employer_a, title="A's Role")
        make_publishable_opportunity(employer_b, title="B's Role")

        client = authed_client(employer_a.owner)
        response = client.get(reverse("api-my-opportunity-list"))
        titles = [item["title"] for item in response.data["results"]]
        assert titles == ["A's Role"]

    def test_employer_a_cannot_retrieve_employer_b_opportunity(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opp_b = make_publishable_opportunity(employer_b, title="B's Role")

        client = authed_client(employer_a.owner)
        response = client.get(reverse("api-my-opportunity-detail", args=[opp_b.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_employer_a_cannot_update_employer_b_opportunity(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opp_b = make_publishable_opportunity(employer_b, title="B's Role")

        client = authed_client(employer_a.owner)
        response = client.patch(
            reverse("api-my-opportunity-detail", args=[opp_b.pk]), {"title": "Hijacked"}
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        opp_b.refresh_from_db()
        assert opp_b.title == "B's Role"

    def test_status_is_read_only_on_patch(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        client = authed_client(employer.owner)
        response = client.patch(
            reverse("api-my-opportunity-detail", args=[opp.pk]), {"status": "published"}
        )
        assert response.status_code == status.HTTP_200_OK
        opp.refresh_from_db()
        assert opp.status == Opportunity.Status.DRAFT

    def test_publish_action_success(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-my-opportunity-action", args=[opp.pk, "publish"])
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "published"

    def test_publish_action_missing_fields_error(self):
        employer = EmployerFactory()
        opp = Opportunity.objects.create(
            employer=employer, title="Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-my-opportunity-action", args=[opp.pk, "publish"])
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "missing_fields" in response.data

    def test_action_on_another_employers_opportunity_404s(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opp_b = make_publishable_opportunity(employer_b)

        client = authed_client(employer_a.owner)
        response = client.post(
            reverse("api-my-opportunity-action", args=[opp_b.pk, "publish"])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_action_student_forbidden(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-my-opportunity-action", args=[opp.pk, "publish"])
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_action_anonymous_unauthorized(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer)
        response = APIClient().post(
            reverse("api-my-opportunity-action", args=[opp.pk, "publish"])
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_invalid_transition_via_action_returns_409(self):
        employer = EmployerFactory()
        opp = make_publishable_opportunity(employer, status=Opportunity.Status.ARCHIVED)
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-my-opportunity-action", args=[opp.pk, "publish"])
        )
        assert response.status_code == status.HTTP_409_CONFLICT

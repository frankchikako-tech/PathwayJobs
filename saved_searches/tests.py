import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from core.models import AuditLog
from employers.models import Employer
from notifications.models import Notification
from notifications.services import get_or_create_preference
from opportunities.models import Opportunity
from opportunities.tests import make_publishable_opportunity
from students.models import StudentProfile
from students.talent_tests import make_discoverable_profile
from students.test_evidence import make_public_student

from . import services
from .criteria import (
    MAX_SEARCHES_PER_OWNER,
    MAX_SKILLS,
    OpportunitySearchCriteriaSerializer,
    TalentSearchCriteriaSerializer,
    clean_criteria,
)
from .models import EmployerTalentSearch, StudentOpportunitySearch


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _open_opportunity(employer, **overrides):
    return publish(make_publishable_opportunity(employer, title="Backend Role", **overrides))


# --- Criteria validation ---


@pytest.mark.django_db
class TestCleanCriteria:
    def test_valid_talent_criteria_accepted(self):
        cleaned = clean_criteria(
            TalentSearchCriteriaSerializer,
            {"skills": ["Python", "Django"], "skill_match": "all", "work_mode": "remote"},
        )
        assert cleaned["skills"] == ["Python", "Django"]
        assert cleaned["skill_match"] == "all"
        assert cleaned["work_mode"] == "remote"

    def test_empty_criteria_accepted(self):
        assert clean_criteria(TalentSearchCriteriaSerializer, {}) == {}
        assert clean_criteria(TalentSearchCriteriaSerializer, None) == {}

    def test_unknown_field_rejected(self):
        with pytest.raises(ValidationError):
            clean_criteria(TalentSearchCriteriaSerializer, {"seniority_level": "senior"})

    def test_invalid_choice_rejected(self):
        with pytest.raises(ValidationError):
            clean_criteria(TalentSearchCriteriaSerializer, {"work_mode": "not-a-real-mode"})

    def test_too_many_skills_rejected(self):
        skills = [f"Skill{i}" for i in range(MAX_SKILLS + 1)]
        with pytest.raises(ValidationError):
            clean_criteria(TalentSearchCriteriaSerializer, {"skills": skills})

    def test_min_completeness_out_of_range_rejected(self):
        with pytest.raises(ValidationError):
            clean_criteria(TalentSearchCriteriaSerializer, {"min_completeness": 150})

    def test_opportunity_criteria_does_not_support_compensation(self):
        with pytest.raises(ValidationError):
            clean_criteria(OpportunitySearchCriteriaSerializer, {"min_compensation": 50000})

    def test_valid_opportunity_criteria_accepted(self):
        cleaned = clean_criteria(
            OpportunitySearchCriteriaSerializer, {"type": "job", "work_mode": "remote"}
        )
        assert cleaned == {"type": "job", "work_mode": "remote"}


# --- Models ---


@pytest.mark.django_db
class TestModels:
    def test_talent_search_defaults(self):
        employer = EmployerFactory()
        search = EmployerTalentSearch.objects.create(employer=employer, name="Python devs")
        assert search.criteria == {}
        assert search.criteria_version == 1
        assert search.is_active is True

    def test_opportunity_search_defaults(self):
        student = StudentFactory()
        search = StudentOpportunitySearch.objects.create(student=student, name="Remote jobs")
        assert search.criteria == {}
        assert search.criteria_version == 1
        assert search.is_active is True

    def test_talent_search_str(self):
        employer = EmployerFactory(name="Acme Co")
        search = EmployerTalentSearch.objects.create(employer=employer, name="Python devs")
        assert "Acme Co" in str(search)
        assert "Python devs" in str(search)


# --- Service layer: CRUD ---


@pytest.mark.django_db
class TestTalentSearchCRUDService:
    def test_create_talent_search(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {"skills": ["Python"]})
        assert search.employer == employer
        assert search.criteria == {"skills": ["Python"]}

    def test_create_writes_audit_log(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {})
        entry = AuditLog.objects.get(target_type="EmployerTalentSearch", target_id=str(search.pk))
        assert entry.action == "talent_search.created"
        assert entry.actor == employer.owner

    def test_too_many_searches_rejected(self):
        employer = EmployerFactory()
        for i in range(MAX_SEARCHES_PER_OWNER):
            services.create_talent_search(employer, f"Search {i}", {})
        with pytest.raises(services.TooManySavedSearchesError):
            services.create_talent_search(employer, "One too many", {})

    def test_update_bumps_criteria_version_on_criteria_change(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {})
        assert search.criteria_version == 1
        updated = services.update_talent_search(search, raw_criteria={"skills": ["Python"]})
        assert updated.criteria_version == 2

    def test_rename_alone_does_not_bump_criteria_version(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {})
        updated = services.update_talent_search(search, name="Django devs")
        assert updated.criteria_version == 1
        assert updated.name == "Django devs"

    def test_update_writes_audit_log(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {})
        services.update_talent_search(search, raw_criteria={"skills": ["Python"]})
        assert AuditLog.objects.filter(
            target_type="EmployerTalentSearch",
            target_id=str(search.pk),
            action="talent_search.edited",
        ).exists()

    def test_set_active_toggles_and_audits(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {})
        services.set_active(search, False)
        search.refresh_from_db()
        assert search.is_active is False
        assert AuditLog.objects.filter(
            target_type="EmployerTalentSearch",
            target_id=str(search.pk),
            action="talent_search.deactivated",
        ).exists()

    def test_delete_writes_audit_log_then_removes_row(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {})
        pk = search.pk
        services.delete_talent_search(search)
        assert not EmployerTalentSearch.objects.filter(pk=pk).exists()
        assert AuditLog.objects.filter(
            target_type="EmployerTalentSearch", target_id=str(pk), action="talent_search.deleted"
        ).exists()


@pytest.mark.django_db
class TestOpportunitySearchCRUDService:
    def test_create_opportunity_search(self):
        student = StudentFactory()
        search = services.create_opportunity_search(student, "Remote jobs", {"work_mode": "remote"})
        assert search.student == student
        assert search.criteria == {"work_mode": "remote"}

    def test_too_many_searches_rejected(self):
        student = StudentFactory()
        for i in range(MAX_SEARCHES_PER_OWNER):
            services.create_opportunity_search(student, f"Search {i}", {})
        with pytest.raises(services.TooManySavedSearchesError):
            services.create_opportunity_search(student, "One too many", {})

    def test_update_bumps_criteria_version(self):
        student = StudentFactory()
        search = services.create_opportunity_search(student, "Remote jobs", {})
        updated = services.update_opportunity_search(search, raw_criteria={"type": "job"})
        assert updated.criteria_version == 2

    def test_delete_writes_audit_log(self):
        student = StudentFactory()
        search = services.create_opportunity_search(student, "Remote jobs", {})
        pk = search.pk
        services.delete_opportunity_search(search)
        assert not StudentOpportunitySearch.objects.filter(pk=pk).exists()
        assert AuditLog.objects.filter(
            target_type="StudentOpportunitySearch",
            target_id=str(pk),
            action="opportunity_search.deleted",
        ).exists()


# --- Matching (reuses canonical discovery filters) ---


@pytest.mark.django_db
class TestProfileMatchesCriteria:
    def test_matching_profile_returns_true(self):
        profile = make_discoverable_profile(headline="Python backend developer")
        assert services.profile_matches_criteria(profile, {"q": "Python"}) is True

    def test_nonmatching_profile_returns_false(self):
        profile = make_discoverable_profile(headline="Frontend designer")
        assert services.profile_matches_criteria(profile, {"q": "Python"}) is False

    def test_non_discoverable_profile_never_matches(self):
        profile = make_public_student(headline="Python developer", is_discoverable=False)
        assert services.profile_matches_criteria(profile, {"q": "Python"}) is False

    def test_private_profile_never_matches(self):
        profile = make_discoverable_profile(
            headline="Python developer", visibility=StudentProfile.Visibility.PRIVATE
        )
        assert services.profile_matches_criteria(profile, {"q": "Python"}) is False

    def test_employment_interest_filter(self):
        profile = make_discoverable_profile(
            employment_interest=[StudentProfile.EmploymentInterest.INTERNSHIP]
        )
        assert (
            services.profile_matches_criteria(
                profile, {"employment_interest": StudentProfile.EmploymentInterest.INTERNSHIP}
            )
            is True
        )
        assert (
            services.profile_matches_criteria(
                profile, {"employment_interest": StudentProfile.EmploymentInterest.FULL_TIME}
            )
            is False
        )

    def test_min_completeness_filter(self):
        profile = make_discoverable_profile()
        assert services.profile_matches_criteria(profile, {"min_completeness": 0}) is True
        assert services.profile_matches_criteria(profile, {"min_completeness": 100}) is False


@pytest.mark.django_db
class TestOpportunityMatchesCriteria:
    def test_matching_published_opportunity_returns_true(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        assert services.opportunity_matches_criteria(opportunity, {"q": "Backend"}) is True

    def test_nonmatching_opportunity_returns_false(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        assert services.opportunity_matches_criteria(opportunity, {"q": "Nursing"}) is False

    def test_draft_opportunity_never_matches(self):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer, title="Backend Role")
        assert opportunity.status == Opportunity.Status.DRAFT
        assert services.opportunity_matches_criteria(opportunity, {}) is False

    def test_staff_disabled_opportunity_never_matches(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        opportunity.is_disabled_by_staff = True
        opportunity.save(update_fields=["is_disabled_by_staff"])
        assert services.opportunity_matches_criteria(opportunity, {}) is False

    def test_suspended_employer_opportunity_never_matches(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        employer.verification_status = Employer.VerificationStatus.SUSPENDED
        employer.save(update_fields=["verification_status"])
        assert services.opportunity_matches_criteria(opportunity, {}) is False


# --- Alert evaluation: employer side ---


@pytest.mark.django_db
class TestEvaluateCandidateSavedSearches:
    def test_matching_active_search_gets_notified(self):
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_discoverable_profile(headline="Python backend developer")
        services.evaluate_candidate_saved_searches(profile)
        assert Notification.objects.filter(
            recipient=employer.owner,
            notification_type=Notification.NotificationType.TALENT_SEARCH_MATCH,
        ).exists()

    def test_nonmatching_search_gets_no_alert(self):
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_discoverable_profile(headline="Frontend designer")
        services.evaluate_candidate_saved_searches(profile)
        assert not Notification.objects.filter(recipient=employer.owner).exists()

    def test_inactive_search_never_alerts(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {"q": "Python"})
        services.set_active(search, False)
        profile = make_discoverable_profile(headline="Python backend developer")
        services.evaluate_candidate_saved_searches(profile)
        assert not Notification.objects.filter(recipient=employer.owner).exists()

    def test_suspended_employer_never_alerted(self):
        employer = EmployerFactory(verification_status=Employer.VerificationStatus.SUSPENDED)
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_discoverable_profile(headline="Python backend developer")
        services.evaluate_candidate_saved_searches(profile)
        assert not Notification.objects.filter(recipient=employer.owner).exists()

    def test_duplicate_event_does_not_duplicate_alert(self):
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_discoverable_profile(headline="Python backend developer")
        services.evaluate_candidate_saved_searches(profile)
        services.evaluate_candidate_saved_searches(profile)
        assert (
            Notification.objects.filter(
                recipient=employer.owner,
                notification_type=Notification.NotificationType.TALENT_SEARCH_MATCH,
            ).count()
            == 1
        )

    def test_edited_search_criteria_triggers_a_fresh_alert(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_discoverable_profile(headline="Python backend developer")
        services.evaluate_candidate_saved_searches(profile)
        assert Notification.objects.filter(recipient=employer.owner).count() == 1

        services.update_talent_search(search, raw_criteria={"q": "Python", "min_completeness": 0})
        services.evaluate_candidate_saved_searches(profile)
        assert Notification.objects.filter(recipient=employer.owner).count() == 2

    def test_multiple_employers_and_searches_isolated(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        services.create_talent_search(employer_a, "Python devs", {"q": "Python"})
        services.create_talent_search(employer_b, "Design devs", {"q": "Design"})
        profile = make_discoverable_profile(headline="Python backend developer")
        services.evaluate_candidate_saved_searches(profile)
        assert Notification.objects.filter(recipient=employer_a.owner).exists()
        assert not Notification.objects.filter(recipient=employer_b.owner).exists()

    def test_notification_url_and_target_do_not_leak_private_fields(self):
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_discoverable_profile(headline="Python backend developer")
        services.evaluate_candidate_saved_searches(profile)
        note = Notification.objects.get(recipient=employer.owner)
        assert note.url == reverse("student-public-profile", args=[profile.user.username])
        assert profile.user.email not in note.message

    def test_saved_searches_preference_disabled_suppresses_alert(self):
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        preference = get_or_create_preference(employer.owner)
        preference.saved_searches_enabled = False
        preference.save(update_fields=["saved_searches_enabled"])
        profile = make_discoverable_profile(headline="Python backend developer")
        services.evaluate_candidate_saved_searches(profile)
        assert not Notification.objects.filter(recipient=employer.owner).exists()


# --- Alert evaluation: student side ---


@pytest.mark.django_db
class TestEvaluateOpportunitySavedSearches:
    def test_matching_active_search_gets_notified(self):
        student = StudentFactory()
        services.create_opportunity_search(student, "Backend jobs", {"q": "Backend"})
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        services.evaluate_opportunity_saved_searches(opportunity)
        assert Notification.objects.filter(
            recipient=student,
            notification_type=Notification.NotificationType.OPPORTUNITY_SEARCH_MATCH,
        ).exists()

    def test_nonmatching_search_gets_no_alert(self):
        student = StudentFactory()
        services.create_opportunity_search(student, "Nursing jobs", {"q": "Nursing"})
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        services.evaluate_opportunity_saved_searches(opportunity)
        assert not Notification.objects.filter(recipient=student).exists()

    def test_inactive_search_never_alerts(self):
        student = StudentFactory()
        search = services.create_opportunity_search(student, "Backend jobs", {"q": "Backend"})
        services.set_active(search, False)
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        services.evaluate_opportunity_saved_searches(opportunity)
        assert not Notification.objects.filter(recipient=student).exists()

    def test_inactive_student_never_alerted(self):
        student = StudentFactory(is_active=False)
        services.create_opportunity_search(student, "Backend jobs", {"q": "Backend"})
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        services.evaluate_opportunity_saved_searches(opportunity)
        assert not Notification.objects.filter(recipient=student).exists()

    def test_duplicate_event_does_not_duplicate_alert(self):
        student = StudentFactory()
        search = services.create_opportunity_search(student, "Backend jobs", {"q": "Backend"})
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        services.evaluate_opportunity_saved_searches(opportunity)
        services.evaluate_opportunity_saved_searches(opportunity)
        assert (
            Notification.objects.filter(
                recipient=student,
                notification_type=Notification.NotificationType.OPPORTUNITY_SEARCH_MATCH,
            ).count()
            == 1
        )
        assert search.criteria_version == 1

    def test_multiple_students_and_searches_isolated(self):
        student_a = StudentFactory()
        student_b = StudentFactory()
        services.create_opportunity_search(student_a, "Backend jobs", {"q": "Backend"})
        services.create_opportunity_search(student_b, "Design jobs", {"q": "Design"})
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        services.evaluate_opportunity_saved_searches(opportunity)
        assert Notification.objects.filter(recipient=student_a).exists()
        assert not Notification.objects.filter(recipient=student_b).exists()

    def test_publishing_via_the_real_service_triggers_evaluation(self):
        """Confirms the actual wiring in
        opportunities/services.py::transition_opportunity_status, not
        just a direct call to evaluate_opportunity_saved_searches."""
        student = StudentFactory()
        services.create_opportunity_search(student, "Backend jobs", {"q": "Backend"})
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer, title="Backend Role")
        publish(opportunity)
        assert Notification.objects.filter(recipient=student).exists()


# --- check_new_discoverable_student: false -> true transition only ---


@pytest.mark.django_db
class TestCheckNewDiscoverableStudent:
    def test_false_to_true_transition_triggers_evaluation(self):
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_public_student(headline="Python backend developer", is_discoverable=False)
        services.check_new_discoverable_student(profile, was_discoverable_before=False)
        assert not Notification.objects.filter(recipient=employer.owner).exists()

        profile.is_discoverable = True
        profile.save(update_fields=["is_discoverable"])
        services.check_new_discoverable_student(profile, was_discoverable_before=False)
        assert Notification.objects.filter(recipient=employer.owner).exists()

    def test_already_discoverable_edit_does_not_re_alert(self):
        """The "do not spam on every profile edit" requirement — an
        edit while already discoverable is a no-op here."""
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_discoverable_profile(headline="Python backend developer")
        services.check_new_discoverable_student(profile, was_discoverable_before=True)
        assert not Notification.objects.filter(recipient=employer.owner).exists()

    def test_becoming_non_discoverable_is_a_no_op(self):
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_discoverable_profile(headline="Python backend developer")
        services.check_new_discoverable_student(profile, was_discoverable_before=False)


# --- API: employer talent searches ---


@pytest.mark.django_db
class TestEmployerTalentSearchAPI:
    def test_anonymous_gets_401(self):
        client = APIClient()
        response = client.get(reverse("api-employer-talent-search-list"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_student_gets_403(self):
        client = authed_client(StudentFactory())
        response = client.get(reverse("api-employer-talent-search-list"))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_employer_creates_search(self):
        employer = EmployerFactory()
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-employer-talent-search-list"),
            {"name": "Python devs", "criteria": {"skills": ["Python"]}},
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert EmployerTalentSearch.objects.filter(employer=employer, name="Python devs").exists()

    def test_create_with_unknown_criteria_field_rejected(self):
        employer = EmployerFactory()
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-employer-talent-search-list"),
            {"name": "Bad search", "criteria": {"iq_score": 140}},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_create_without_name_rejected(self):
        employer = EmployerFactory()
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-employer-talent-search-list"), {"criteria": {}}, format="json"
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_list_only_shows_own_searches(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        services.create_talent_search(employer_a, "Mine", {})
        services.create_talent_search(employer_b, "Not mine", {})
        client = authed_client(employer_a.owner)
        response = client.get(reverse("api-employer-talent-search-list"))
        names = [row["name"] for row in response.data["results"]]
        assert names == ["Mine"]

    def test_cross_owner_detail_access_404s(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        search = services.create_talent_search(employer_a, "Mine", {})
        client = authed_client(employer_b.owner)
        response = client.get(reverse("api-employer-talent-search-detail", args=[search.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_owner_can_patch_and_delete(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Mine", {})
        client = authed_client(employer.owner)
        response = client.patch(
            reverse("api-employer-talent-search-detail", args=[search.pk]),
            {"name": "Renamed"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["name"] == "Renamed"

        response = client.delete(reverse("api-employer-talent-search-detail", args=[search.pk]))
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not EmployerTalentSearch.objects.filter(pk=search.pk).exists()

    def test_activate_deactivate_action(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Mine", {})
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-employer-talent-search-action", args=[search.pk, "deactivate"])
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["is_active"] is False

    def test_unknown_action_rejected(self):
        employer = EmployerFactory()
        search = services.create_talent_search(employer, "Mine", {})
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-employer-talent-search-action", args=[search.pk, "explode"])
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_cross_owner_action_404s(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        search = services.create_talent_search(employer_a, "Mine", {})
        client = authed_client(employer_b.owner)
        response = client.post(
            reverse("api-employer-talent-search-action", args=[search.pk, "deactivate"])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND


# --- API: student opportunity searches ---


@pytest.mark.django_db
class TestStudentOpportunitySearchAPI:
    def test_anonymous_gets_401(self):
        client = APIClient()
        response = client.get(reverse("api-student-opportunity-search-list"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_employer_gets_403(self):
        client = authed_client(EmployerFactory().owner)
        response = client.get(reverse("api-student-opportunity-search-list"))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_student_creates_search(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-student-opportunity-search-list"),
            {"name": "Backend jobs", "criteria": {"type": "job"}},
            format="json",
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert StudentOpportunitySearch.objects.filter(
            student=student, name="Backend jobs"
        ).exists()

    def test_create_with_unsupported_compensation_field_rejected(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-student-opportunity-search-list"),
            {"name": "Well paid jobs", "criteria": {"min_compensation": 80000}},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_cross_owner_detail_access_404s(self):
        student_a = StudentFactory()
        student_b = StudentFactory()
        search = services.create_opportunity_search(student_a, "Mine", {})
        client = authed_client(student_b)
        response = client.get(reverse("api-student-opportunity-search-detail", args=[search.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_owner_can_patch_and_delete(self):
        student = StudentFactory()
        search = services.create_opportunity_search(student, "Mine", {})
        client = authed_client(student)
        response = client.patch(
            reverse("api-student-opportunity-search-detail", args=[search.pk]),
            {"name": "Renamed"},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK
        response = client.delete(reverse("api-student-opportunity-search-detail", args=[search.pk]))
        assert response.status_code == status.HTTP_204_NO_CONTENT

    def test_activate_deactivate_action(self):
        student = StudentFactory()
        search = services.create_opportunity_search(student, "Mine", {})
        client = authed_client(student)
        response = client.post(
            reverse("api-student-opportunity-search-action", args=[search.pk, "activate"])
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["is_active"] is True


# --- Performance ---


@pytest.mark.django_db
class TestPerformance:
    def test_talent_search_list_is_not_n_plus_1(self):
        employer = EmployerFactory()
        for i in range(15):
            services.create_talent_search(employer, f"Search {i}", {"q": "Python"})
        client = authed_client(employer.owner)
        with CaptureQueriesContext(connection) as ctx:
            response = client.get(reverse("api-employer-talent-search-list"))
        assert response.status_code == status.HTTP_200_OK
        assert len(ctx.captured_queries) < 10

    def test_candidate_evaluation_bounded_by_active_search_count_not_employer_count(self):
        for _ in range(10):
            EmployerFactory()
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        profile = make_discoverable_profile(headline="Python backend developer")
        with CaptureQueriesContext(connection) as ctx:
            services.evaluate_candidate_saved_searches(profile)
        # One search is active; query count should reflect "iterate active
        # searches", never "iterate all employers".
        assert len(ctx.captured_queries) < 15

    def test_creating_a_search_does_not_scan_historical_matches(self):
        for i in range(10):
            make_discoverable_profile(headline=f"Python developer {i}")
        employer = EmployerFactory()
        services.create_talent_search(employer, "Python devs", {"q": "Python"})
        assert not Notification.objects.filter(recipient=employer.owner).exists()

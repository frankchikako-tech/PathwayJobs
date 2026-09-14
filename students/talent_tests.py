from datetime import timedelta

import pytest
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from core.factories import EmployerFactory, EmployerUserFactory, StudentFactory
from opportunities.models import Skill
from students.models import (
    Education,
    Experience,
    Project,
    SavedCandidate,
    StudentProfile,
    StudentSkill,
)
from students.queries import discoverable_profiles_queryset, filter_and_sort_talent


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_discoverable_profile(username=None, **overrides):
    student = StudentFactory(username=username) if username else StudentFactory()
    defaults = dict(
        headline="Software Development Student",
        visibility=StudentProfile.Visibility.PUBLIC,
        is_discoverable=True,
    )
    defaults.update(overrides)
    return StudentProfile.objects.create(user=student, **defaults)


@pytest.mark.django_db
class TestSavedCandidateModel:
    def test_duplicate_save_blocked_at_database_level(self):
        employer = EmployerFactory()
        profile = make_discoverable_profile()
        SavedCandidate.objects.create(employer=employer, student=profile.user)
        with pytest.raises(IntegrityError):
            SavedCandidate.objects.create(employer=employer, student=profile.user)

    def test_str(self):
        employer = EmployerFactory()
        profile = make_discoverable_profile()
        saved = SavedCandidate.objects.create(employer=employer, student=profile.user)
        assert str(profile.user) in str(saved) or profile.user.username in str(saved.student)


@pytest.mark.django_db
class TestDiscoverableQueryset:
    def test_public_discoverable_active_profile_included(self):
        profile = make_discoverable_profile()
        assert profile in discoverable_profiles_queryset()

    def test_private_profile_excluded(self):
        profile = make_discoverable_profile(visibility=StudentProfile.Visibility.PRIVATE)
        assert profile not in discoverable_profiles_queryset()

    def test_non_discoverable_profile_excluded(self):
        profile = make_discoverable_profile(is_discoverable=False)
        assert profile not in discoverable_profiles_queryset()

    def test_public_but_not_discoverable_excluded(self):
        """The two-field design: public alone is not enough."""
        profile = make_discoverable_profile(
            visibility=StudentProfile.Visibility.PUBLIC, is_discoverable=False
        )
        assert profile not in discoverable_profiles_queryset()

    def test_discoverable_but_private_excluded(self):
        profile = make_discoverable_profile(
            visibility=StudentProfile.Visibility.PRIVATE, is_discoverable=True
        )
        assert profile not in discoverable_profiles_queryset()

    def test_blank_headline_excluded(self):
        profile = make_discoverable_profile(headline="")
        assert profile not in discoverable_profiles_queryset()

    def test_inactive_user_excluded(self):
        profile = make_discoverable_profile()
        profile.user.is_active = False
        profile.user.save(update_fields=["is_active"])
        assert profile not in discoverable_profiles_queryset()


@pytest.mark.django_db
class TestFilterAndSortTalent:
    def test_search_matches_headline(self):
        make_discoverable_profile(headline="Python Backend Developer")
        make_discoverable_profile(headline="Marketing Specialist")
        profiles, _, _ = filter_and_sort_talent({"q": "python"})
        assert len(profiles) == 1
        assert profiles[0].headline == "Python Backend Developer"

    def test_search_matches_skill(self):
        profile = make_discoverable_profile(headline="A")
        other = make_discoverable_profile(headline="B")
        skill = Skill.objects.create(name="Django")
        StudentSkill.objects.create(student_profile=profile, skill=skill)
        profiles, _, _ = filter_and_sort_talent({"q": "django"})
        usernames = [p.user.username for p in profiles]
        assert profile.user.username in usernames
        assert other.user.username not in usernames

    def test_search_matches_education(self):
        profile = make_discoverable_profile()
        Education.objects.create(
            student_profile=profile, institution="BYU-Pathway", field_of_study="Data Analysis"
        )
        profiles, _, _ = filter_and_sort_talent({"q": "data analysis"})
        assert len(profiles) == 1

    def test_search_matches_project_description(self):
        profile = make_discoverable_profile()
        Project.objects.create(
            student_profile=profile,
            title="Portfolio site",
            description="Built with marketing focus",
        )
        profiles, _, _ = filter_and_sort_talent({"q": "marketing"})
        assert len(profiles) == 1

    def test_search_matches_experience(self):
        profile = make_discoverable_profile()
        Experience.objects.create(
            student_profile=profile, job_title="Customer Support Rep", organization="Acme"
        )
        profiles, _, _ = filter_and_sort_talent({"q": "customer support"})
        assert len(profiles) == 1

    def test_no_results_for_unmatched_search(self):
        make_discoverable_profile(headline="Python Developer")
        profiles, _, _ = filter_and_sort_talent({"q": "xyzxyz-nomatch"})
        assert profiles == []

    def test_skill_filter_any_mode(self):
        profile_a = make_discoverable_profile(headline="A")
        profile_b = make_discoverable_profile(headline="B")
        profile_c = make_discoverable_profile(headline="C")
        python = Skill.objects.create(name="Python")
        django = Skill.objects.create(name="Django")
        StudentSkill.objects.create(student_profile=profile_a, skill=python)
        StudentSkill.objects.create(student_profile=profile_b, skill=django)
        # profile_c has neither

        profiles, skill_match, _ = filter_and_sort_talent({"skills": "Python,Django"})
        usernames = {p.user.username for p in profiles}
        assert skill_match == "any"
        assert profile_a.user.username in usernames
        assert profile_b.user.username in usernames
        assert profile_c.user.username not in usernames

    def test_skill_filter_all_mode(self):
        profile_both = make_discoverable_profile(headline="Both")
        profile_one = make_discoverable_profile(headline="One")
        python = Skill.objects.create(name="Python")
        django = Skill.objects.create(name="Django")
        StudentSkill.objects.create(student_profile=profile_both, skill=python)
        StudentSkill.objects.create(student_profile=profile_both, skill=django)
        StudentSkill.objects.create(student_profile=profile_one, skill=python)

        profiles, skill_match, _ = filter_and_sort_talent(
            {"skills": "Python,Django", "skill_match": "all"}
        )
        usernames = {p.user.username for p in profiles}
        assert skill_match == "all"
        assert profile_both.user.username in usernames
        assert profile_one.user.username not in usernames

    def test_work_mode_filter(self):
        remote = make_discoverable_profile(
            headline="Remote", work_mode_preference=StudentProfile.WorkModePreference.REMOTE
        )
        onsite = make_discoverable_profile(
            headline="Onsite", work_mode_preference=StudentProfile.WorkModePreference.ONSITE
        )
        profiles, _, _ = filter_and_sort_talent({"work_mode": "remote"})
        usernames = {p.user.username for p in profiles}
        assert remote.user.username in usernames
        assert onsite.user.username not in usernames

    def test_invalid_work_mode_ignored_not_crash(self):
        make_discoverable_profile()
        profiles, _, _ = filter_and_sort_talent({"work_mode": "not-a-real-mode"})
        assert len(profiles) == 1

    def test_availability_filter(self):
        immediate = make_discoverable_profile(
            headline="Now", availability=StudentProfile.Availability.IMMEDIATE
        )
        later = make_discoverable_profile(
            headline="Later", availability=StudentProfile.Availability.WITHIN_3_MONTHS
        )
        profiles, _, _ = filter_and_sort_talent({"availability": "immediate"})
        usernames = {p.user.username for p in profiles}
        assert immediate.user.username in usernames
        assert later.user.username not in usernames

    def test_employment_interest_filter(self):
        intern = make_discoverable_profile(
            headline="Intern", employment_interest=[StudentProfile.EmploymentInterest.INTERNSHIP]
        )
        full_time = make_discoverable_profile(
            headline="FT", employment_interest=[StudentProfile.EmploymentInterest.FULL_TIME]
        )
        profiles, _, _ = filter_and_sort_talent({"employment_interest": "internship"})
        usernames = {p.user.username for p in profiles}
        assert intern.user.username in usernames
        assert full_time.user.username not in usernames

    def test_education_field_filter(self):
        profile = make_discoverable_profile()
        Education.objects.create(
            student_profile=profile,
            institution="BYU-Pathway",
            field_of_study="Software Development",
        )
        other = make_discoverable_profile()
        Education.objects.create(
            student_profile=other, institution="BYU-Pathway", field_of_study="Marketing"
        )
        profiles, _, _ = filter_and_sort_talent({"education_field": "software"})
        usernames = {p.user.username for p in profiles}
        assert profile.user.username in usernames
        assert other.user.username not in usernames

    def test_country_and_city_filter(self):
        profile = make_discoverable_profile(country="Nigeria", city="Lagos")
        other = make_discoverable_profile(country="United States", city="Provo")
        profiles, _, _ = filter_and_sort_talent({"country": "Nigeria"})
        usernames = {p.user.username for p in profiles}
        assert profile.user.username in usernames
        assert other.user.username not in usernames

    def test_min_completeness_filter_uses_real_calculation(self):
        complete = make_discoverable_profile(
            headline="Complete",
            about="Bio",
            country="US",
            work_mode_preference=StudentProfile.WorkModePreference.REMOTE,
        )
        Education.objects.create(student_profile=complete, institution="BYU-Pathway")
        skill = Skill.objects.create(name="Python")
        StudentSkill.objects.create(student_profile=complete, skill=skill)
        Project.objects.create(student_profile=complete, title="Proj")
        Experience.objects.create(student_profile=complete, job_title="Intern", organization="Acme")
        assert complete.profile_completeness() == 100

        sparse = make_discoverable_profile(headline="Sparse")
        assert sparse.profile_completeness() < 50

        profiles, _, _ = filter_and_sort_talent({"min_completeness": "90"})
        usernames = {p.user.username for p in profiles}
        assert complete.user.username in usernames
        assert sparse.user.username not in usernames

    def test_combined_filters_use_and_logic(self):
        matches_all = make_discoverable_profile(
            headline="Python developer",
            work_mode_preference=StudentProfile.WorkModePreference.REMOTE,
        )
        skill = Skill.objects.create(name="Django")
        StudentSkill.objects.create(student_profile=matches_all, skill=skill)

        matches_search_only = make_discoverable_profile(
            headline="Python developer",
            work_mode_preference=StudentProfile.WorkModePreference.ONSITE,
        )

        profiles, _, _ = filter_and_sort_talent(
            {"q": "python", "skills": "Django", "work_mode": "remote"}
        )
        usernames = {p.user.username for p in profiles}
        assert matches_all.user.username in usernames
        assert matches_search_only.user.username not in usernames

    def test_default_sort_is_recent_not_completeness(self):
        older = make_discoverable_profile(headline="Older")
        newer = make_discoverable_profile(headline="Newer")
        # QuerySet.update() bypasses auto_now, so timestamps are explicit
        # and deterministic rather than relying on wall-clock ordering
        # between two rapid .create() calls (which can land in the same
        # clock tick and make the test flaky).
        now = timezone.now()
        StudentProfile.objects.filter(pk=older.pk).update(updated_at=now - timedelta(days=1))
        StudentProfile.objects.filter(pk=newer.pk).update(updated_at=now)

        profiles, _, sort = filter_and_sort_talent({})
        assert sort == "recent"
        assert profiles[0].user.username == newer.user.username

    def test_sort_by_completeness(self):
        make_discoverable_profile(headline="Low")
        high = make_discoverable_profile(headline="High", about="Bio", country="US")
        Education.objects.create(student_profile=high, institution="BYU-Pathway")

        profiles, _, sort = filter_and_sort_talent({"sort": "completeness"})
        assert sort == "completeness"
        assert profiles[0].profile_completeness() >= profiles[-1].profile_completeness()


@pytest.mark.django_db
class TestTalentDiscoveryAPI:
    def test_anonymous_cannot_discover(self):
        response = APIClient().get(reverse("api-talent-discover"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_student_cannot_discover(self):
        student = StudentFactory()
        response = authed_client(student).get(reverse("api-talent-discover"))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_employer_can_discover(self):
        make_discoverable_profile(headline="Findable")
        employer = EmployerFactory()
        response = authed_client(employer.owner).get(reverse("api-talent-discover"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 1

    def test_private_student_not_in_results(self):
        make_discoverable_profile(visibility=StudentProfile.Visibility.PRIVATE)
        employer = EmployerFactory()
        response = authed_client(employer.owner).get(reverse("api-talent-discover"))
        assert response.data["count"] == 0

    def test_pagination_present(self):
        for i in range(3):
            make_discoverable_profile(headline=f"Student {i}")
        employer = EmployerFactory()
        response = authed_client(employer.owner).get(reverse("api-talent-discover"))
        assert "next" in response.data
        assert "previous" in response.data
        assert "results" in response.data

    def test_no_email_or_sensitive_fields_in_results(self):
        make_discoverable_profile()
        employer = EmployerFactory()
        response = authed_client(employer.owner).get(reverse("api-talent-discover"))
        result = response.data["results"][0]
        assert "email" not in result
        assert "password" not in str(result).lower()
        assert "token" not in str(result).lower()

    def test_query_param_injection_does_not_error(self):
        """Arbitrary/garbage query params must be ignored, not crash or
        get passed into .order_by()/.filter() unsafely."""
        make_discoverable_profile()
        employer = EmployerFactory()
        response = authed_client(employer.owner).get(
            reverse("api-talent-discover"),
            {"sort": "'; DROP TABLE students_studentprofile;--", "work_mode": "<script>"},
        )
        assert response.status_code == status.HTTP_200_OK
        assert StudentProfile.objects.exists()


@pytest.mark.django_db
class TestSaveCandidateAPI:
    def test_employer_can_save_and_unsave(self):
        profile = make_discoverable_profile()
        employer = EmployerFactory()
        client = authed_client(employer.owner)

        save_resp = client.post(reverse("api-talent-save", args=[profile.user.username]))
        assert save_resp.status_code == status.HTTP_201_CREATED
        assert SavedCandidate.objects.filter(employer=employer, student=profile.user).exists()

        # Saving again is idempotent, not an error.
        save_again = client.post(reverse("api-talent-save", args=[profile.user.username]))
        assert save_again.status_code == status.HTTP_200_OK
        assert SavedCandidate.objects.filter(employer=employer).count() == 1

        unsave_resp = client.post(reverse("api-talent-unsave", args=[profile.user.username]))
        assert unsave_resp.status_code == status.HTTP_200_OK
        assert not SavedCandidate.objects.filter(employer=employer, student=profile.user).exists()

    def test_student_cannot_save_candidates(self):
        profile = make_discoverable_profile()
        student = StudentFactory()
        response = authed_client(student).post(
            reverse("api-talent-save", args=[profile.user.username])
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_employer_a_cannot_see_employer_b_saved_list(self):
        profile = make_discoverable_profile()
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        SavedCandidate.objects.create(employer=employer_a, student=profile.user)

        response = authed_client(employer_b.owner).get(reverse("api-talent-saved-list"))
        assert response.data["count"] == 0

    def test_saved_list_shows_own_saves(self):
        profile = make_discoverable_profile()
        employer = EmployerFactory()
        SavedCandidate.objects.create(employer=employer, student=profile.user)

        response = authed_client(employer.owner).get(reverse("api-talent-saved-list"))
        assert response.data["count"] == 1


@pytest.mark.django_db
class TestTalentDiscoveryPerformance:
    def test_query_count_bounded_regardless_of_result_count(self):
        for i in range(8):
            profile = make_discoverable_profile(headline=f"Candidate {i}")
            skill = Skill.objects.create(name=f"Skill{i}")
            StudentSkill.objects.create(student_profile=profile, skill=skill)
            Education.objects.create(student_profile=profile, institution="BYU-Pathway")
            Project.objects.create(student_profile=profile, title="Proj")
            Experience.objects.create(
                student_profile=profile, job_title="Intern", organization="Acme"
            )

        with CaptureQueriesContext(connection) as ctx:
            profiles, _, _ = filter_and_sort_talent({})
            # Force evaluation of prefetch caches, like a template would.
            for p in profiles:
                list(p.skills.all())
                list(p.education.all())
                list(p.projects.all())
                list(p.experiences.all())
                list(p.certifications.all())

        # A small, fixed number of queries (base + one per prefetched
        # relation), not one additional query per candidate — 8 candidates
        # should cost the same query count as 2.
        assert len(ctx.captured_queries) < 15


@pytest.mark.django_db
class TestSaveCandidateWithoutCompanyProfile:
    """Regression test for a real bug found via live testing: an employer
    who registered but never completed their company profile has
    employer_profile=None. SavedCandidate.employer is a required FK, so
    saving used to raise a raw IntegrityError (500) instead of a sensible
    error — EmployerFactory() in every other test always creates a
    complete Employer, which is exactly why this was never caught by the
    rest of the suite. EmployerUserFactory() deliberately does not."""

    def test_save_without_company_profile_returns_400_not_500(self):
        profile = make_discoverable_profile()
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        response = client.post(reverse("api-talent-save", args=[profile.user.username]))
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not SavedCandidate.objects.filter(student=profile.user).exists()

    def test_unsave_without_company_profile_returns_400_not_500(self):
        profile = make_discoverable_profile()
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        response = client.post(reverse("api-talent-unsave", args=[profile.user.username]))
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_saved_list_without_company_profile_returns_400_not_500(self):
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        response = client.get(reverse("api-talent-saved-list"))
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_discovery_still_works_without_company_profile(self):
        """Browsing talent does NOT require a completed company profile —
        only saving does. This should keep returning 200."""
        make_discoverable_profile()
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        response = client.get(reverse("api-talent-discover"))
        assert response.status_code == status.HTTP_200_OK

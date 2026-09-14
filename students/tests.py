from datetime import date

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from core.factories import EmployerFactory, StudentFactory
from opportunities.models import Skill
from students.forms import (
    CertificationForm,
    EducationForm,
    ExperienceForm,
    ProjectForm,
    StudentProfileForm,
    StudentSkillForm,
)
from students.models import (
    Certification,
    Education,
    Experience,
    Project,
    StudentProfile,
    StudentSkill,
)


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
class TestStudentProfileModel:
    def test_profile_creation(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student, headline="Aspiring Developer")
        assert profile.user == student
        assert profile.visibility == StudentProfile.Visibility.PRIVATE

    def test_one_profile_per_user_enforced(self):
        student = StudentFactory()
        StudentProfile.objects.create(user=student)
        with pytest.raises(IntegrityError):
            StudentProfile.objects.create(user=student)

    def test_completeness_zero_for_blank_profile(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        assert profile.profile_completeness() == 0

    def test_completeness_partial(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(
            user=student, headline="Developer", about="I build things."
        )
        # 2 of 8 checks true = 25%
        assert profile.profile_completeness() == 25

    def test_completeness_increases_with_related_records(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student, headline="Developer")
        before = profile.profile_completeness()
        Education.objects.create(student_profile=profile, institution="BYU-Pathway")
        after = profile.profile_completeness()
        assert after > before

    def test_completeness_full(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(
            user=student,
            headline="Developer",
            about="Bio",
            country="US",
            work_mode_preference=StudentProfile.WorkModePreference.REMOTE,
        )
        Education.objects.create(student_profile=profile, institution="BYU-Pathway")
        skill = Skill.objects.create(name="Python")
        StudentSkill.objects.create(student_profile=profile, skill=skill)
        Project.objects.create(student_profile=profile, title="A project")
        Experience.objects.create(student_profile=profile, job_title="Intern", organization="Acme")
        assert profile.profile_completeness() == 100

    def test_invalid_employment_interest_rejected(self):
        student = StudentFactory()
        profile = StudentProfile(user=student, employment_interest=["not-a-real-choice"])
        with pytest.raises(ValidationError):
            profile.clean()

    def test_valid_employment_interest_accepted(self):
        student = StudentFactory()
        profile = StudentProfile(
            user=student,
            employment_interest=[
                StudentProfile.EmploymentInterest.INTERNSHIP,
                StudentProfile.EmploymentInterest.FULL_TIME,
            ],
        )
        profile.clean()


@pytest.mark.django_db
class TestEducationModel:
    def test_valid_education(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        edu = Education(
            student_profile=profile,
            institution="BYU-Pathway Worldwide",
            program="Applied Technology",
            start_date=date(2022, 1, 1),
            end_date=date(2024, 1, 1),
        )
        edu.clean()

    def test_currently_studying_with_end_date_rejected(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        edu = Education(
            student_profile=profile,
            institution="BYU-Pathway",
            currently_studying=True,
            end_date=date(2024, 1, 1),
        )
        with pytest.raises(ValidationError):
            edu.clean()

    def test_end_before_start_rejected(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        edu = Education(
            student_profile=profile,
            institution="BYU-Pathway",
            start_date=date(2024, 1, 1),
            end_date=date(2023, 1, 1),
        )
        with pytest.raises(ValidationError):
            edu.clean()

    def test_supports_multiple_education_records(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        Education.objects.create(student_profile=profile, institution="BYU-Pathway")
        Education.objects.create(student_profile=profile, institution="Community College")
        assert profile.education.count() == 2


@pytest.mark.django_db
class TestProjectAndExperienceModels:
    def test_project_currently_active_with_end_date_rejected(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        project = Project(
            student_profile=profile, title="App", is_current=True, end_date=date(2024, 1, 1)
        )
        with pytest.raises(ValidationError):
            project.clean()

    def test_project_supports_non_software_types(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        project = Project.objects.create(
            student_profile=profile,
            title="Church service project",
            description="Organized a food drive.",
        )
        assert project.title == "Church service project"

    def test_experience_end_before_start_rejected(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        exp = Experience(
            student_profile=profile,
            job_title="Intern",
            organization="Acme",
            start_date=date(2024, 1, 1),
            end_date=date(2023, 1, 1),
        )
        with pytest.raises(ValidationError):
            exp.clean()

    def test_experience_currently_working_with_end_date_rejected(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        exp = Experience(
            student_profile=profile,
            job_title="Intern",
            organization="Acme",
            is_current=True,
            end_date=date(2024, 1, 1),
        )
        with pytest.raises(ValidationError):
            exp.clean()


@pytest.mark.django_db
class TestStudentSkillModel:
    def test_duplicate_skill_blocked_at_database_level(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        skill = Skill.objects.create(name="Python")
        StudentSkill.objects.create(student_profile=profile, skill=skill)
        with pytest.raises(IntegrityError):
            StudentSkill.objects.create(student_profile=profile, skill=skill)

    def test_skill_defaults_to_unverified(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        skill = Skill.objects.create(name="Django")
        student_skill = StudentSkill.objects.create(student_profile=profile, skill=skill)
        assert student_skill.is_verified is False


@pytest.mark.django_db
class TestCertificationModel:
    def test_expiration_before_issue_rejected(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        cert = Certification(
            student_profile=profile,
            name="Cert",
            issue_date=date(2024, 1, 1),
            expiration_date=date(2023, 1, 1),
        )
        with pytest.raises(ValidationError):
            cert.clean()

    def test_certification_defaults_to_unverified(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        cert = Certification.objects.create(student_profile=profile, name="Cert")
        assert cert.is_verified is False


@pytest.mark.django_db
class TestForms:
    def test_student_profile_form_valid(self):
        form = StudentProfileForm(
            data={
                "headline": "Developer",
                "about": "",
                "country": "",
                "city": "",
                "linkedin_url": "",
                "github_url": "",
                "portfolio_url": "",
                "visibility": "private",
                "work_mode_preference": "",
                "employment_interest": [],
                "availability": "",
                "preferred_locations": "",
            }
        )
        assert form.is_valid(), form.errors

    def test_education_form_rejects_bad_date_range(self):
        form = EducationForm(
            data={
                "institution": "BYU-Pathway",
                "program": "",
                "field_of_study": "",
                "start_date": "2024-01-01",
                "end_date": "2023-01-01",
                "currently_studying": False,
                "description": "",
            }
        )
        assert not form.is_valid()

    def test_project_form_saves_skills(self):
        student = StudentFactory()
        profile = StudentProfile.objects.create(user=student)
        form = ProjectForm(
            data={
                "title": "My App",
                "description": "",
                "role": "",
                "is_current": False,
                "project_url": "",
                "github_url": "",
                "skills_used_input": "Python, Django, python",
            }
        )
        assert form.is_valid(), form.errors
        project = form.save(commit=False)
        project.student_profile = profile
        project.save()
        form.save_skills(project)
        assert sorted(s.name for s in project.skills_used.all()) == ["Django", "Python"]

    def test_experience_form_rejects_current_with_end_date(self):
        form = ExperienceForm(
            data={
                "job_title": "Intern",
                "organization": "Acme",
                "employment_type": "internship",
                "location": "",
                "is_current": True,
                "end_date": "2024-01-01",
                "description": "",
                "skills_used_input": "",
            }
        )
        assert not form.is_valid()

    def test_certification_form_rejects_bad_dates(self):
        form = CertificationForm(
            data={
                "name": "Cert",
                "issuing_organization": "",
                "issue_date": "2024-06-01",
                "expiration_date": "2024-01-01",
                "credential_id": "",
                "credential_url": "",
            }
        )
        assert not form.is_valid()

    def test_student_skill_form_valid(self):
        form = StudentSkillForm(data={"skill_name": "Python", "proficiency": "advanced"})
        assert form.is_valid(), form.errors


@pytest.mark.django_db
class TestMyProfileAPI:
    def test_get_creates_profile_if_missing(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.get(reverse("api-my-student-profile"))
        assert response.status_code == status.HTTP_200_OK
        assert StudentProfile.objects.filter(user=student).exists()

    def test_patch_updates_own_profile(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.patch(reverse("api-my-student-profile"), {"headline": "New headline"})
        assert response.status_code == status.HTTP_200_OK
        assert response.data["headline"] == "New headline"

    def test_employer_cannot_access_student_profile_endpoint(self):
        employer = EmployerFactory()
        client = authed_client(employer.owner)
        response = client.get(reverse("api-my-student-profile"))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_anonymous_cannot_access(self):
        response = APIClient().get(reverse("api-my-student-profile"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_invalid_employment_interest_rejected(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.patch(
            reverse("api-my-student-profile"), {"employment_interest": ["bogus"]}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestEducationAPI:
    def test_student_can_crud_own_education(self):
        student = StudentFactory()
        client = authed_client(student)
        create = client.post(
            reverse("api-my-education-list"), {"institution": "BYU-Pathway", "program": "IT"}
        )
        assert create.status_code == status.HTTP_201_CREATED
        edu_id = create.data["id"]

        update = client.patch(
            reverse("api-my-education-detail", args=[edu_id]), {"program": "Updated"}
        )
        assert update.status_code == status.HTTP_200_OK
        assert update.data["program"] == "Updated"

        delete = client.delete(reverse("api-my-education-detail", args=[edu_id]))
        assert delete.status_code == status.HTTP_204_NO_CONTENT

    def test_student_a_cannot_access_student_b_education(self):
        student_a = StudentFactory()
        student_b = StudentFactory()
        profile_b = StudentProfile.objects.create(user=student_b)
        edu_b = Education.objects.create(student_profile=profile_b, institution="Other School")

        client = authed_client(student_a)
        response = client.get(reverse("api-my-education-detail", args=[edu_b.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_a_cannot_modify_student_b_education(self):
        student_a = StudentFactory()
        student_b = StudentFactory()
        profile_b = StudentProfile.objects.create(user=student_b)
        edu_b = Education.objects.create(student_profile=profile_b, institution="Other School")

        client = authed_client(student_a)
        response = client.patch(
            reverse("api-my-education-detail", args=[edu_b.pk]), {"institution": "Hijacked"}
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        edu_b.refresh_from_db()
        assert edu_b.institution == "Other School"

    def test_bad_date_range_rejected_via_api(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-my-education-list"),
            {
                "institution": "BYU-Pathway",
                "start_date": "2024-01-01",
                "end_date": "2023-01-01",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestProjectAPI:
    def test_create_with_skills(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-my-project-list"),
            {"title": "My App", "skill_names": ["Python", "Django"]},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert sorted(response.data["skills_used"]) == ["Django", "Python"]

    def test_student_b_cannot_delete_student_a_project(self):
        student_a = StudentFactory()
        student_b = StudentFactory()
        profile_a = StudentProfile.objects.create(user=student_a)
        project_a = Project.objects.create(student_profile=profile_a, title="A's project")

        client = authed_client(student_b)
        response = client.delete(reverse("api-my-project-detail", args=[project_a.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert Project.objects.filter(pk=project_a.pk).exists()


@pytest.mark.django_db
class TestStudentSkillAPI:
    def test_create_skill(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-my-skill-list"), {"skill_name": "Python", "proficiency": "advanced"}
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["name"] == "Python"
        assert response.data["is_verified"] is False

    def test_duplicate_skill_returns_validation_error_not_500(self):
        student = StudentFactory()
        client = authed_client(student)
        client.post(
            reverse("api-my-skill-list"), {"skill_name": "Python", "proficiency": "advanced"}
        )
        response = client.post(
            reverse("api-my-skill-list"), {"skill_name": "python", "proficiency": "beginner"}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestPublicProfileAPI:
    def test_public_profile_visible_to_anyone(self):
        student = StudentFactory(username="publicstudent")
        StudentProfile.objects.create(
            user=student, headline="Open profile", visibility=StudentProfile.Visibility.PUBLIC
        )
        response = APIClient().get(reverse("api-public-student-profile", args=["publicstudent"]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["headline"] == "Open profile"

    def test_private_profile_not_visible_to_others(self):
        student = StudentFactory(username="privatestudent")
        StudentProfile.objects.create(
            user=student, headline="Hidden", visibility=StudentProfile.Visibility.PRIVATE
        )
        other = StudentFactory()
        response = authed_client(other).get(
            reverse("api-public-student-profile", args=["privatestudent"])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_private_profile_not_visible_anonymously(self):
        student = StudentFactory(username="privatestudent2")
        StudentProfile.objects.create(
            user=student, headline="Hidden", visibility=StudentProfile.Visibility.PRIVATE
        )
        response = APIClient().get(reverse("api-public-student-profile", args=["privatestudent2"]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_owner_can_view_own_private_profile(self):
        student = StudentFactory(username="ownerstudent")
        StudentProfile.objects.create(
            user=student, headline="Mine", visibility=StudentProfile.Visibility.PRIVATE
        )
        response = authed_client(student).get(
            reverse("api-public-student-profile", args=["ownerstudent"])
        )
        assert response.status_code == status.HTTP_200_OK

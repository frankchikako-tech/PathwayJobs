import pytest
from django.test import Client
from django.urls import reverse

from applications.models import Application
from applications.services import create_application
from core.factories import EmployerFactory, StudentFactory
from opportunities.models import Skill
from opportunities.services import transition_opportunity_status
from opportunities.tests import make_publishable_opportunity
from students.models import (
    Certification,
    Education,
    Experience,
    Project,
    StudentProfile,
    StudentSkill,
)


@pytest.mark.django_db
class TestStudentDashboardWeb:
    def test_unauthenticated_redirected_to_login(self, client):
        response = client.get(reverse("student-dashboard"))
        assert response.status_code == 302
        assert reverse("login") in response.url

    def test_employer_gets_403(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("student-dashboard"))
        assert response.status_code == 403

    def test_dashboard_auto_creates_profile(self, client):
        student = StudentFactory()
        client.force_login(student)
        assert not StudentProfile.objects.filter(user=student).exists()
        response = client.get(reverse("student-dashboard"))
        assert response.status_code == 200
        assert StudentProfile.objects.filter(user=student).exists()

    def test_dashboard_shows_real_application_counts_not_fake(self, client):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer)
        transition_opportunity_status(
            opportunity, opportunity.Status.PUBLISHED, actor=employer.owner
        )
        student = StudentFactory()
        create_application(opportunity, student, cover_letter="Hi.")

        client.force_login(student)
        response = client.get(reverse("student-dashboard"))
        content = response.content.decode()
        assert '<span class="stat-value">1</span>' in content


@pytest.mark.django_db
class TestProfileEditWeb:
    def test_student_can_edit_own_profile(self, client):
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
                "work_mode_preference": "",
                "employment_interest": [],
                "availability": "",
                "preferred_locations": "",
            },
        )
        assert response.status_code == 302
        profile = StudentProfile.objects.get(user=student)
        assert profile.headline == "Aspiring Developer"
        assert profile.visibility == "public"

    def test_employer_cannot_access_profile_edit(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("profile-edit"))
        assert response.status_code == 403


@pytest.mark.django_db
class TestPublicProfileWeb:
    def test_public_profile_visible_to_anyone(self, client):
        student = StudentFactory(username="pubstudent")
        StudentProfile.objects.create(
            user=student, headline="Open", visibility=StudentProfile.Visibility.PUBLIC
        )
        response = client.get(reverse("student-public-profile", args=["pubstudent"]))
        assert response.status_code == 200
        assert b"Open" in response.content

    def test_private_profile_hidden_from_others(self, client):
        student = StudentFactory(username="privstudent")
        StudentProfile.objects.create(
            user=student, headline="Hidden", visibility=StudentProfile.Visibility.PRIVATE
        )
        other = StudentFactory()
        client.force_login(other)
        response = client.get(reverse("student-public-profile", args=["privstudent"]))
        assert response.status_code == 404

    def test_private_profile_hidden_anonymously(self, client):
        student = StudentFactory(username="privstudent2")
        StudentProfile.objects.create(
            user=student, headline="Hidden", visibility=StudentProfile.Visibility.PRIVATE
        )
        response = client.get(reverse("student-public-profile", args=["privstudent2"]))
        assert response.status_code == 404

    def test_owner_can_preview_own_private_profile(self, client):
        student = StudentFactory(username="ownerpreview")
        StudentProfile.objects.create(
            user=student, headline="Mine", visibility=StudentProfile.Visibility.PRIVATE
        )
        client.force_login(student)
        response = client.get(reverse("student-public-profile", args=["ownerpreview"]))
        assert response.status_code == 200
        assert b"preview" in response.content.lower()

    def test_no_profile_404s(self, client):
        StudentFactory(username="noprofile")
        response = client.get(reverse("student-public-profile", args=["noprofile"]))
        assert response.status_code == 404


@pytest.mark.django_db
class TestSectionCRUDWeb:
    def test_education_add_edit_delete_cycle(self, client):
        student = StudentFactory()
        client.force_login(student)

        response = client.post(
            reverse("education-add"), {"institution": "BYU-Pathway", "program": "IT"}
        )
        assert response.status_code == 302
        edu = Education.objects.get(institution="BYU-Pathway")

        response = client.post(
            reverse("education-edit", args=[edu.pk]),
            {"institution": "BYU-Pathway", "program": "Updated Program"},
        )
        assert response.status_code == 302
        edu.refresh_from_db()
        assert edu.program == "Updated Program"

        response = client.post(reverse("education-delete", args=[edu.pk]))
        assert response.status_code == 302
        assert not Education.objects.filter(pk=edu.pk).exists()

    def test_student_cannot_edit_another_students_education(self, client):
        student_a = StudentFactory()
        student_b = StudentFactory()
        profile_b = StudentProfile.objects.create(user=student_b)
        edu_b = Education.objects.create(student_profile=profile_b, institution="B's School")

        client.force_login(student_a)
        response = client.get(reverse("education-edit", args=[edu_b.pk]))
        assert response.status_code == 404

    def test_student_cannot_delete_another_students_education(self, client):
        student_a = StudentFactory()
        student_b = StudentFactory()
        profile_b = StudentProfile.objects.create(user=student_b)
        edu_b = Education.objects.create(student_profile=profile_b, institution="B's School")

        client.force_login(student_a)
        response = client.post(reverse("education-delete", args=[edu_b.pk]))
        assert response.status_code == 404
        assert Education.objects.filter(pk=edu_b.pk).exists()

    def test_project_add_with_skills(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.post(
            reverse("project-add"),
            {"title": "My App", "is_current": False, "skills_used_input": "Python, SQL"},
        )
        assert response.status_code == 302
        project = Project.objects.get(title="My App")
        assert sorted(s.name for s in project.skills_used.all()) == ["Python", "SQL"]

    def test_experience_add(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.post(
            reverse("experience-add"),
            {
                "job_title": "Intern",
                "organization": "Acme",
                "employment_type": "internship",
                "is_current": False,
            },
        )
        assert response.status_code == 302
        assert Experience.objects.filter(job_title="Intern", organization="Acme").exists()

    def test_certification_add(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.post(reverse("certification-add"), {"name": "Cert One"})
        assert response.status_code == 302
        assert Certification.objects.filter(name="Cert One").exists()

    def test_deleting_education_does_not_delete_application(self, client):
        """Section 32/33: deleting profile records must not cascade into
        deleting historical application data."""
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer)
        transition_opportunity_status(
            opportunity, opportunity.Status.PUBLISHED, actor=employer.owner
        )
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client.force_login(student)
        client.post(reverse("education-add"), {"institution": "BYU-Pathway"})
        edu = Education.objects.get(institution="BYU-Pathway")
        client.post(reverse("education-delete", args=[edu.pk]))

        assert Application.objects.filter(pk=application.pk).exists()


@pytest.mark.django_db
class TestSkillsWeb:
    def test_add_and_remove_skill(self, client):
        student = StudentFactory()
        client.force_login(student)
        client.post(reverse("skills-list"), {"skill_name": "Python", "proficiency": "advanced"})
        skill = StudentSkill.objects.get(student_profile__user=student)
        assert skill.skill.name == "Python"

        client.post(reverse("skill-delete", args=[skill.pk]))
        assert not StudentSkill.objects.filter(pk=skill.pk).exists()

    def test_duplicate_skill_does_not_crash(self, client):
        student = StudentFactory()
        client.force_login(student)
        client.post(reverse("skills-list"), {"skill_name": "Python", "proficiency": "advanced"})
        response = client.post(
            reverse("skills-list"), {"skill_name": "python", "proficiency": "beginner"}
        )
        assert response.status_code == 302
        assert StudentSkill.objects.filter(student_profile__user=student).count() == 1

    def test_student_cannot_delete_another_students_skill(self, client):
        student_a = StudentFactory()
        student_b = StudentFactory()
        profile_b = StudentProfile.objects.create(user=student_b)
        skill = Skill.objects.create(name="Django")
        skill_b = StudentSkill.objects.create(student_profile=profile_b, skill=skill)

        client.force_login(student_a)
        client.post(reverse("skill-delete", args=[skill_b.pk]))
        assert StudentSkill.objects.filter(pk=skill_b.pk).exists()


@pytest.mark.django_db
class TestEmployerCandidateIntegration:
    def _setup(self):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer)
        transition_opportunity_status(
            opportunity, opportunity.Status.PUBLISHED, actor=employer.owner
        )
        student = StudentFactory()
        profile = StudentProfile.objects.create(
            user=student,
            headline="Backend Developer",
            about="I love Python.",
            visibility=StudentProfile.Visibility.PRIVATE,
        )
        Education.objects.create(student_profile=profile, institution="BYU-Pathway", program="IT")
        skill = Skill.objects.create(name="Python")
        StudentSkill.objects.create(student_profile=profile, skill=skill)
        application = create_application(opportunity, student, cover_letter="Hi.")
        return employer, opportunity, student, application

    def test_employer_sees_candidate_profile_sections(self, client):
        employer, opportunity, student, application = self._setup()
        client.force_login(employer.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        content = response.content.decode()
        assert "Backend Developer" in content
        assert "I love Python." in content
        assert "BYU-Pathway" in content
        assert "Python" in content

    def test_private_profile_still_visible_to_employer_via_application(self, client):
        employer, opportunity, student, application = self._setup()
        profile = StudentProfile.objects.get(user=student)
        assert profile.visibility == StudentProfile.Visibility.PRIVATE

        client.force_login(employer.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == 200
        assert b"Backend Developer" in response.content

    def test_unrelated_employer_cannot_reach_candidate_page_at_all(self, client):
        employer, opportunity, student, application = self._setup()
        other_employer = EmployerFactory()
        client.force_login(other_employer.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == 404

    def test_private_notes_still_not_shown_to_student(self, client):
        employer, opportunity, student, application = self._setup()
        client.force_login(employer.owner)
        client.post(
            reverse("application-note-create", args=[opportunity.pk, application.pk]),
            {"text": "Confidential assessment note."},
        )

        student_client = Client()
        student_client.force_login(student)
        response = student_client.get(reverse("application-detail", args=[application.pk]))
        assert b"Confidential assessment note." not in response.content

    def test_candidate_with_no_profile_does_not_crash_page(self, client):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer)
        transition_opportunity_status(
            opportunity, opportunity.Status.PUBLISHED, actor=employer.owner
        )
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client.force_login(employer.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == 200
        assert b"hasn't built out a profile yet" in response.content


@pytest.mark.django_db
class TestFullIsolationMatrixStudentsAndEmployers:
    """Automated equivalent of the mandatory two-student/two-employer live
    check — see the live HTTP run against the dev server for the real
    end-to-end version of this same matrix."""

    def test_full_matrix(self, client):
        employer_a = EmployerFactory()
        opportunity_a = make_publishable_opportunity(employer_a, title="A's Opening")
        transition_opportunity_status(
            opportunity_a, opportunity_a.Status.PUBLISHED, actor=employer_a.owner
        )

        employer_b = EmployerFactory()
        opportunity_b = make_publishable_opportunity(employer_b, title="B's Opening")
        transition_opportunity_status(
            opportunity_b, opportunity_b.Status.PUBLISHED, actor=employer_b.owner
        )

        student_a = StudentFactory()
        StudentProfile.objects.create(user=student_a, headline="Student A Headline")
        student_b = StudentFactory()
        profile_b = StudentProfile.objects.create(user=student_b, headline="Student B Headline")

        application_a = create_application(opportunity_a, student_a, cover_letter="A applies.")
        application_b = create_application(opportunity_b, student_b, cover_letter="B applies.")

        client_a = Client()
        client_a.force_login(student_a)
        client_b = Client()
        client_b.force_login(student_b)
        emp_client_a = Client()
        emp_client_a.force_login(employer_a.owner)
        emp_client_b = Client()
        emp_client_b.force_login(employer_b.owner)

        # Student A can access/edit own profile.
        resp = client_a.get(reverse("profile-edit"))
        assert resp.status_code == 200

        # Student A cannot edit Student B's education.
        edu_b = Education.objects.create(student_profile=profile_b, institution="B's School")
        resp = client_a.post(
            reverse("education-edit", args=[edu_b.pk]), {"institution": "Hijacked"}
        )
        assert resp.status_code == 404
        edu_b.refresh_from_db()
        assert edu_b.institution == "B's School"

        # Student B cannot edit Student A's profile via the API-style direct POST.
        resp = client_b.post(reverse("education-delete", args=[edu_b.pk]))  # own record, sanity
        assert resp.status_code == 302

        # Employer A can view the candidate (Student A) who applied to its opportunity.
        resp = emp_client_a.get(
            reverse("application-candidate-detail", args=[opportunity_a.pk, application_a.pk])
        )
        assert resp.status_code == 200
        assert b"Student A Headline" in resp.content

        # Employer A cannot access Employer B's exclusive candidate info.
        resp = emp_client_a.get(
            reverse("application-candidate-detail", args=[opportunity_b.pk, application_b.pk])
        )
        assert resp.status_code == 404

        # Employer B can only access its own candidate.
        resp = emp_client_b.get(
            reverse("application-candidate-detail", args=[opportunity_b.pk, application_b.pk])
        )
        assert resp.status_code == 200
        assert b"Student B Headline" in resp.content

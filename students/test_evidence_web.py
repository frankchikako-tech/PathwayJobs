import pytest
from django.test import Client
from django.urls import reverse

from applications.services import create_application
from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from experiences.services import get_or_create_draft_evaluation, update_evaluation_draft
from opportunities.tests import make_publishable_opportunity
from students.test_evidence import (
    add_completed_assessment,
    add_completed_experience,
    add_submitted_evaluation,
    make_private_student,
    make_public_student,
)


@pytest.mark.django_db
class TestStudentEvidenceProfileWeb:
    def test_owner_sees_own_evidence_page(self, client):
        profile = make_public_student()
        client.force_login(profile.user)
        response = client.get(reverse("student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == 200
        assert b"This is your evidence profile" in response.content

    def test_empty_state_shown_for_each_section(self, client):
        profile = make_public_student()
        client.force_login(profile.user)
        response = client.get(reverse("student-evidence-profile", args=[profile.user.username]))
        assert b"No completed assessments visible here yet." in response.content
        assert b"No completed real-world experience visible here yet." in response.content
        assert b"No submitted work samples visible here yet." in response.content
        assert b"No employer evaluations visible here yet." in response.content

    def test_anonymous_can_view_public_students_evidence(self, client):
        profile = make_public_student(headline="Open to opportunities")
        response = client.get(reverse("student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == 200
        assert b"Open to opportunities" in response.content

    def test_anonymous_gets_404_for_private_student(self, client):
        profile = make_private_student()
        response = client.get(reverse("student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == 404

    def test_student_b_gets_404_for_private_student_a(self, client):
        profile = make_private_student()
        client.force_login(StudentFactory())
        response = client.get(reverse("student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == 404

    def test_completed_evidence_appears_with_correct_labels(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        participation = add_completed_experience(employer, profile.user)
        add_submitted_evaluation(employer, participation, overall_comments="Reliable and sharp.")

        client.force_login(profile.user)
        response = client.get(reverse("student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == 200
        assert b"Recorded by PathwayJobs" in response.content
        assert b"Evaluated by employer" in response.content
        # Phase 3.1: the page now shows the real, three-level verification
        # badge/explanation (Platform recorded / Employer confirmed /
        # Independently verified) instead of the old blanket "Not
        # independently verified" caption — see students/evidence.py's
        # `_verification_fields` and ARCHITECTURE.md's "Evidence
        # Verification" section. Nothing here has an active verification
        # record, so both badges should read at their automatic floor.
        assert b"Platform recorded" in response.content
        assert b"Employer confirmed" in response.content
        assert b"Reliable and sharp." in response.content

    def test_draft_evaluation_never_appears_on_page(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(evaluation, {"overall_comments": "confidential draft notes"})

        client.force_login(profile.user)
        response = client.get(reverse("student-evidence-profile", args=[profile.user.username]))
        assert b"confidential draft notes" not in response.content
        assert b"No employer evaluations visible here yet." in response.content

    def test_my_evidence_profile_redirects_to_own_url(self, client):
        profile = make_public_student()
        client.force_login(profile.user)
        response = client.get(reverse("my-evidence-profile"))
        assert response.status_code == 302
        assert response.url == reverse("student-evidence-profile", args=[profile.user.username])

    def test_employer_gets_403_on_my_evidence_profile(self, client):
        employer = EmployerFactory()
        client.force_login(employer.owner)
        response = client.get(reverse("my-evidence-profile"))
        assert response.status_code == 403

    def test_navigation_link_present_on_dashboard(self, client):
        profile = make_public_student()
        client.force_login(profile.user)
        response = client.get(reverse("student-dashboard"))
        assert reverse("my-evidence-profile").encode() in response.content

    def test_navigation_link_present_on_public_profile(self, client):
        profile = make_public_student()
        response = client.get(reverse("student-public-profile", args=[profile.user.username]))
        assert (
            reverse("student-evidence-profile", args=[profile.user.username]).encode()
            in response.content
        )

    def test_navigation_link_present_on_candidate_detail_page(self, client):
        employer = EmployerFactory()
        profile = make_public_student()
        opportunity = publish(make_publishable_opportunity(employer))
        application = create_application(
            opportunity=opportunity, student=profile.user, cover_letter="Hi"
        )
        client.force_login(employer.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert (
            reverse("student-evidence-profile", args=[profile.user.username]).encode()
            in response.content
        )


@pytest.mark.django_db
class TestFullIsolationMatrix:
    """Automated equivalent of the mandatory live multi-actor test for
    Phase 3.0 evidence profiles."""

    def test_full_matrix(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        student_a_profile = make_public_student()
        student_a = student_a_profile.user
        student_b = StudentFactory(username="evidenceStudentB")

        add_completed_assessment(employer_a, student_a)
        participation = add_completed_experience(employer_a, student_a)
        add_submitted_evaluation(
            employer_a, participation, overall_comments="Employer A private notes"
        )
        # A draft evaluation from a second, unrelated employer must never
        # surface anywhere either.
        second_participation = add_completed_experience(employer_b, student_a)
        get_or_create_draft_evaluation(second_participation)

        client_a = Client()
        client_a.force_login(employer_a.owner)
        client_b = Client()
        client_b.force_login(employer_b.owner)
        student_client_a = Client()
        student_client_a.force_login(student_a)
        student_client_b = Client()
        student_client_b.force_login(student_b)
        anon = Client()

        url = reverse("student-evidence-profile", args=[student_a.username])

        # Student A sees everything, across both employers.
        resp = student_client_a.get(url)
        assert resp.status_code == 200
        assert b"Employer A private notes" in resp.content

        # Employer A sees only their own relationship's evidence.
        resp = client_a.get(url)
        assert resp.status_code == 200
        assert b"Employer A private notes" in resp.content

        # Employer B has their own (separate) completed-experience
        # relationship with Student A, so the page itself is visible
        # (public profile), but Employer A's private evaluation content
        # must never appear to them.
        resp = client_b.get(url)
        assert resp.status_code == 200
        assert b"Employer A private notes" not in resp.content

        # Student B and anonymous see only the public self-declared
        # section — no assessment/experience/evaluation content at all.
        for viewer in (student_client_b, anon):
            resp = viewer.get(url)
            assert resp.status_code == 200
            assert b"Employer A private notes" not in resp.content
            assert b"No completed assessments visible here yet." in resp.content
            assert b"No employer evaluations visible here yet." in resp.content

        # Direct ID/username manipulation: Student B tries the private
        # Student A's evidence via a made-up private profile — already
        # covered by the dedicated private-profile tests above; here we
        # additionally confirm read-only enforcement.
        resp = student_client_b.post(url)
        assert resp.status_code == 405

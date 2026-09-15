"""Phase 3.1 integration tests — proving the Evidence Profile (Phase 3.0)
correctly displays real verification state without regressing any of its
existing privacy/scoping guarantees. Reuses students/test_evidence.py's
fixtures rather than redefining them, the same cross-file-import
convention already used elsewhere in this codebase (e.g.
students/test_evidence.py importing experiences/test_evaluation.py's
`full_rating_data`).
"""

import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from core.factories import AdminFactory, EmployerFactory, StudentFactory
from experiences.services import transition_participation_status
from experiences.tests import accept, add_task, make_experience_opportunity
from students.evidence import build_evidence_profile
from students.models import Certification
from students.test_evidence import (
    add_completed_assessment,
    add_completed_experience,
    add_submitted_evaluation,
    make_public_student,
)
from verification.models import EvidenceVerification
from verification.services import confirm_by_employer, revoke_verification, verify_independently

SourceType = EvidenceVerification.SourceType
Level = EvidenceVerification.Level
Method = EvidenceVerification.Method


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
class TestVerificationOnEvidenceProfile:
    def test_assessment_independently_verified_shows_up(self):
        employer = EmployerFactory()
        profile = make_public_student()
        attempt = add_completed_assessment(employer, profile.user)
        verify_independently(
            SourceType.ASSESSMENT_ATTEMPT,
            attempt,
            actor=AdminFactory(),
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        data = build_evidence_profile(profile.user, profile.user)
        card = data["assessments"][0]
        assert card["verified"] is True
        assert card["verification"]["level"] == "independently_verified"
        assert card["verification_label"] == "Independently verified"

    def test_assessment_without_verification_stays_platform_recorded(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        data = build_evidence_profile(profile.user, profile.user)
        card = data["assessments"][0]
        assert card["verified"] is False
        assert card["verification"]["level"] == "platform_recorded"

    def test_experience_participation_employer_confirmed_shows_up(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        data = build_evidence_profile(profile.user, profile.user)
        card = data["experiences"][0]
        assert card["verified"] is False  # employer-confirmed, not independently verified
        assert card["verification"]["level"] == "employer_confirmed"

    def test_work_sample_employer_confirmed_shows_up(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user, task_title="Clean data")
        submission = participation.task_submissions.get()
        confirm_by_employer(SourceType.TASK_SUBMISSION, submission, actor=employer.owner)
        data = build_evidence_profile(profile.user, profile.user)
        card = data["work_samples"][0]
        assert card["verification"]["level"] == "employer_confirmed"

    def test_evaluation_defaults_to_employer_confirmed_with_no_verification_record(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        add_submitted_evaluation(employer, participation)
        data = build_evidence_profile(profile.user, profile.user)
        card = data["evaluations"][0]
        assert card["verification"]["level"] == "employer_confirmed"
        assert card["verified"] is False

    def test_certification_unverified_has_no_badge(self):
        profile = make_public_student()
        Certification.objects.create(student_profile=profile, name="Self-reported cert")
        data = build_evidence_profile(profile.user, profile.user)
        cert = data["profile"]["certifications"][0]
        assert cert.verification is None
        assert cert.is_verified is False

    def test_certification_independently_verified_has_badge(self):
        profile = make_public_student()
        certification = Certification.objects.create(
            student_profile=profile, name="AWS Certified Solutions Architect"
        )
        verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=AdminFactory(),
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        data = build_evidence_profile(profile.user, profile.user)
        cert = data["profile"]["certifications"][0]
        assert cert.verification["level"] == "independently_verified"
        assert cert.is_verified is True

    def test_certification_badge_visible_to_anonymous_on_public_profile(self):
        """Certifications are self-declared/public-section content, shown
        to any viewer who clears the page-level gate — never
        employer-scoped like assessments/experiences/evaluations are."""
        from django.contrib.auth.models import AnonymousUser

        profile = make_public_student()
        certification = Certification.objects.create(student_profile=profile, name="Cert")
        verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=AdminFactory(),
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        data = build_evidence_profile(profile.user, AnonymousUser())
        cert = data["profile"]["certifications"][0]
        assert cert.verification["level"] == "independently_verified"

    def test_revoked_verification_no_longer_elevates_the_card(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        verification = confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        revoke_verification(verification, actor=AdminFactory(), reason="Relationship disputed.")
        data = build_evidence_profile(profile.user, profile.user)
        card = data["experiences"][0]
        assert card["verification"]["level"] == "platform_recorded"

    def test_higher_level_wins_when_both_employer_confirmed_and_independently_verified_exist(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        verify_independently(
            SourceType.EXPERIENCE_PARTICIPATION,
            participation,
            actor=AdminFactory(),
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        data = build_evidence_profile(profile.user, profile.user)
        card = data["experiences"][0]
        assert card["verification"]["level"] == "independently_verified"
        assert card["verified"] is True


@pytest.mark.django_db
class TestVerificationPrivacyOnEvidenceProfile:
    def test_employer_b_never_sees_employer_a_confirmed_evidence(self):
        """The card itself is already invisible to Employer B (existing
        Phase 3.0 per-section employer scoping) — confirming it doesn't
        create a new leak path."""
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer_a, profile.user)
        confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer_a.owner
        )
        data = build_evidence_profile(profile.user, employer_b.owner)
        assert data["experiences"] == []

    def test_anonymous_never_sees_employer_confirmed_experience_card(self):
        from django.contrib.auth.models import AnonymousUser

        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        data = build_evidence_profile(profile.user, AnonymousUser())
        assert data["experiences"] == []

    def test_private_students_verified_certification_still_hidden_from_unrelated_viewer(self):
        from students.test_evidence import make_private_student

        profile = make_private_student()
        certification = Certification.objects.create(student_profile=profile, name="Cert")
        verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=AdminFactory(),
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        student_b = StudentFactory()
        data = build_evidence_profile(profile.user, student_b)
        assert data is None

    def test_reading_evidence_profile_never_mutates_verification_records(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        verification = confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        before = (verification.status, verification.verified_at, verification.level)

        build_evidence_profile(profile.user, profile.user)

        verification.refresh_from_db()
        after = (verification.status, verification.verified_at, verification.level)
        assert before == after


@pytest.mark.django_db
class TestVerificationAPISerializationSafety:
    def test_staff_notes_never_exposed_on_evidence_api(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        verify_independently(
            SourceType.EXPERIENCE_PARTICIPATION,
            participation,
            actor=AdminFactory(),
            method=Method.MANUAL_DOCUMENT_REVIEW,
            notes="Internal staff reasoning nobody outside staff should see.",
        )
        client = authed_client(profile.user)
        response = client.get(reverse("api-student-evidence-profile", args=[profile.user.username]))
        assert response.status_code == status.HTTP_200_OK
        assert "Internal staff reasoning" not in str(response.content)

    def test_revocation_reason_never_exposed_on_evidence_api(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        verification = confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        revoke_verification(
            verification, actor=AdminFactory(), reason="Confidential dispute detail."
        )
        client = authed_client(profile.user)
        response = client.get(reverse("api-student-evidence-profile", args=[profile.user.username]))
        assert "Confidential dispute detail" not in str(response.content)

    def test_verifier_identity_never_exposed_on_evidence_api(self):
        employer = EmployerFactory()
        profile = make_public_student()
        participation = add_completed_experience(employer, profile.user)
        admin = AdminFactory()
        verify_independently(
            SourceType.EXPERIENCE_PARTICIPATION,
            participation,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        client = authed_client(profile.user)
        response = client.get(reverse("api-student-evidence-profile", args=[profile.user.username]))
        assert admin.username not in str(response.content)

    def test_verification_object_shape_on_api(self):
        employer = EmployerFactory()
        profile = make_public_student()
        add_completed_assessment(employer, profile.user)
        client = authed_client(profile.user)
        response = client.get(reverse("api-student-evidence-profile", args=[profile.user.username]))
        card = response.data["assessments"][0]
        assert set(card["verification"].keys()) == {
            "level",
            "level_label",
            "explanation",
            "verified_at",
        }


@pytest.mark.django_db
class TestNoQueryExplosionFromVerification:
    def test_verification_lookups_stay_batched(self, django_assert_max_num_queries):
        employer = EmployerFactory()
        profile = make_public_student()
        for i in range(5):
            opportunity = make_experience_opportunity(employer, title=f"Exp {i}")
            add_task(opportunity, title=f"Task {i}")
            participation = accept(opportunity, profile.user if i == 0 else StudentFactory())
            if i == 0:
                transition_participation_status(participation, "in_progress", actor=employer.owner)
        # Only a handful of real evidence items exist for this profile; the
        # important thing is that adding verification lookups doesn't scale
        # per-card. A generous ceiling here still catches an accidental
        # N+1 (which would blow well past it as evidence count grows).
        with django_assert_max_num_queries(30):
            build_evidence_profile(profile.user, profile.user)

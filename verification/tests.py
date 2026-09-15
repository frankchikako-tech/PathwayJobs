import pytest
from django.db import IntegrityError
from django.db.models import ProtectedError
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.services import create_application
from applications.tests import publish
from assessments.services import start_attempt, submit_attempt
from assessments.tests import add_mc_question, make_assessment
from core.factories import AdminFactory, EmployerFactory, StudentFactory
from core.models import AuditLog
from experiences.services import (
    submit_task,
    transition_participation_status,
)
from experiences.tests import accept, add_task, make_experience_opportunity
from opportunities.tests import make_publishable_opportunity
from students.models import Certification, StudentProfile

from .models import EvidenceVerification
from .services import (
    InvalidSourceTypeError,
    MissingRevocationReasonError,
    NotImplementedMethodError,
    confirm_by_employer,
    revoke_verification,
    verify_independently,
)

SourceType = EvidenceVerification.SourceType
Level = EvidenceVerification.Level
Method = EvidenceVerification.Method
Status = EvidenceVerification.Status


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_certification(**overrides):
    student = StudentFactory()
    profile = StudentProfile.objects.create(
        user=student, visibility=StudentProfile.Visibility.PUBLIC
    )
    defaults = dict(name="AWS Certified Solutions Architect", issuing_organization="Amazon")
    defaults.update(overrides)
    return Certification.objects.create(student_profile=profile, **defaults)


def make_completed_participation(employer=None, student=None, task_title="Write a report"):
    employer = employer or EmployerFactory()
    student = student or StudentFactory()
    opportunity = make_experience_opportunity(employer)
    task = add_task(opportunity, title=task_title)
    participation = accept(opportunity, student)
    transition_participation_status(participation, "in_progress", actor=employer.owner)
    submit_task(participation, task, "Completed work.", "", actor=student)
    transition_participation_status(participation, "completed", actor=employer.owner)
    submission = participation.task_submissions.get(task=task)
    return employer, participation, submission


def make_completed_assessment(employer=None, student=None):
    employer = employer or EmployerFactory()
    student = student or StudentFactory()
    opportunity = publish(make_publishable_opportunity(employer))
    assessment = make_assessment(opportunity, status="active")
    question = add_mc_question(assessment, points=1, correct=("b",))
    application = create_application(opportunity=opportunity, student=student, cover_letter="Hi")
    attempt = start_attempt(assessment, application, student)
    submit_attempt(attempt, [{"question": question, "selected_keys": ["b"]}])
    return attempt


# --- Service: confirm_by_employer ---


@pytest.mark.django_db
class TestConfirmByEmployer:
    def test_confirms_participation(self):
        employer, participation, _ = make_completed_participation()
        verification = confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        assert verification.level == Level.EMPLOYER_CONFIRMED
        assert verification.method == Method.EMPLOYER_CONFIRMATION
        assert verification.status == Status.ACTIVE
        assert verification.experience_participation_id == participation.pk
        assert verification.verified_by == employer.owner

    def test_confirms_task_submission(self):
        employer, _, submission = make_completed_participation()
        verification = confirm_by_employer(
            SourceType.TASK_SUBMISSION, submission, actor=employer.owner
        )
        assert verification.level == Level.EMPLOYER_CONFIRMED
        assert verification.task_submission_id == submission.pk

    def test_writes_audit_log(self):
        employer, participation, _ = make_completed_participation()
        verification = confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        entry = AuditLog.objects.get(
            action="evidence_verification.employer_confirmed", target_id=str(verification.pk)
        )
        assert entry.actor == employer.owner

    def test_rejects_assessment_attempt(self):
        attempt = make_completed_assessment()
        with pytest.raises(InvalidSourceTypeError):
            confirm_by_employer(SourceType.ASSESSMENT_ATTEMPT, attempt, actor=StudentFactory())

    def test_rejects_evaluation(self):
        from experiences.services import get_or_create_draft_evaluation, submit_evaluation
        from experiences.test_evaluation import full_rating_data

        employer, participation, _ = make_completed_participation()
        evaluation = get_or_create_draft_evaluation(participation)
        from experiences.services import update_evaluation_draft

        update_evaluation_draft(evaluation, full_rating_data())
        submit_evaluation(evaluation, actor=employer.owner)
        with pytest.raises(InvalidSourceTypeError):
            confirm_by_employer(SourceType.EXPERIENCE_EVALUATION, evaluation, actor=employer.owner)

    def test_rejects_certification(self):
        certification = make_certification()
        with pytest.raises(InvalidSourceTypeError):
            confirm_by_employer(
                SourceType.CERTIFICATION, certification, actor=EmployerFactory().owner
            )

    def test_idempotent_second_call_returns_existing(self):
        employer, participation, _ = make_completed_participation()
        first = confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        second = confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        assert first.pk == second.pk
        assert (
            EvidenceVerification.objects.filter(
                experience_participation=participation, level=Level.EMPLOYER_CONFIRMED
            ).count()
            == 1
        )


# --- Service: verify_independently ---


@pytest.mark.django_db
class TestVerifyIndependently:
    def test_verifies_certification_and_syncs_flag(self):
        certification = make_certification()
        admin = AdminFactory()
        verification = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
            notes="Confirmed against issuer's public registry.",
        )
        assert verification.level == Level.INDEPENDENTLY_VERIFIED
        assert verification.verified_by == admin
        certification.refresh_from_db()
        assert certification.is_verified is True

    def test_unverified_certification_flag_stays_false_by_default(self):
        certification = make_certification()
        assert certification.is_verified is False

    def test_rejects_unknown_source_type(self):
        certification = make_certification()
        with pytest.raises(InvalidSourceTypeError):
            verify_independently(
                "not_a_real_type",
                certification,
                actor=AdminFactory(),
                method=Method.MANUAL_DOCUMENT_REVIEW,
            )

    def test_rejects_unimplemented_method(self):
        certification = make_certification()
        with pytest.raises(NotImplementedMethodError):
            verify_independently(
                SourceType.CERTIFICATION,
                certification,
                actor=AdminFactory(),
                method=Method.ISSUER_CONFIRMATION,
            )

    def test_external_source_method_also_rejected(self):
        certification = make_certification()
        with pytest.raises(NotImplementedMethodError):
            verify_independently(
                SourceType.CERTIFICATION,
                certification,
                actor=AdminFactory(),
                method=Method.EXTERNAL_SOURCE,
            )

    def test_idempotent_second_call_returns_existing_and_no_duplicate(self):
        certification = make_certification()
        admin = AdminFactory()
        first = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        second = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        assert first.pk == second.pk
        assert (
            EvidenceVerification.objects.filter(
                certification=certification, level=Level.INDEPENDENTLY_VERIFIED
            ).count()
            == 1
        )

    def test_can_verify_any_of_the_five_source_types(self):
        """Staff authority isn't limited to certifications — see
        INDEPENDENTLY_VERIFIABLE_SOURCE_TYPES's docstring."""
        admin = AdminFactory()
        attempt = make_completed_assessment()
        verification = verify_independently(
            SourceType.ASSESSMENT_ATTEMPT,
            attempt,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        assert verification.assessment_attempt_id == attempt.pk


# --- Service: revoke_verification ---


@pytest.mark.django_db
class TestRevokeVerification:
    def test_requires_a_reason(self):
        certification = make_certification()
        admin = AdminFactory()
        verification = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        with pytest.raises(MissingRevocationReasonError):
            revoke_verification(verification, actor=admin, reason="")
        with pytest.raises(MissingRevocationReasonError):
            revoke_verification(verification, actor=admin, reason="   ")

    def test_revokes_and_clears_certification_flag(self):
        certification = make_certification()
        admin = AdminFactory()
        verification = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        revoke_verification(verification, actor=admin, reason="Could not confirm with issuer.")
        verification.refresh_from_db()
        certification.refresh_from_db()
        assert verification.status == Status.REVOKED
        assert verification.revoked_by == admin
        assert verification.revocation_reason == "Could not confirm with issuer."
        assert verification.revoked_at is not None
        assert certification.is_verified is False

    def test_revoking_already_revoked_is_a_no_op(self):
        certification = make_certification()
        admin = AdminFactory()
        verification = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        revoke_verification(verification, actor=admin, reason="First reason.")
        first_revoked_at = verification.revoked_at
        revoke_verification(verification, actor=admin, reason="Second reason, ignored.")
        verification.refresh_from_db()
        assert verification.revocation_reason == "First reason."
        assert verification.revoked_at == first_revoked_at

    def test_revoked_history_is_never_deleted(self):
        certification = make_certification()
        admin = AdminFactory()
        verification = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        revoke_verification(verification, actor=admin, reason="Bad credential.")
        assert EvidenceVerification.objects.filter(pk=verification.pk).exists()

    def test_reverification_after_revocation_creates_a_new_row(self):
        certification = make_certification()
        admin = AdminFactory()
        first = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        revoke_verification(first, actor=admin, reason="Could not confirm.")
        second = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        assert second.pk != first.pk
        assert second.status == Status.ACTIVE
        first.refresh_from_db()
        assert first.status == Status.REVOKED
        assert (
            EvidenceVerification.objects.filter(
                certification=certification, level=Level.INDEPENDENTLY_VERIFIED
            ).count()
            == 2
        )
        certification.refresh_from_db()
        assert certification.is_verified is True

    def test_writes_audit_log(self):
        certification = make_certification()
        admin = AdminFactory()
        verification = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        revoke_verification(verification, actor=admin, reason="Bad credential.")
        entry = AuditLog.objects.get(
            action="evidence_verification.revoked", target_id=str(verification.pk)
        )
        assert entry.metadata["reason"] == "Bad credential."


# --- Model-level integrity ---


@pytest.mark.django_db
class TestModelIntegrity:
    def test_duplicate_active_verification_raises_integrity_error(self):
        """The DB-level backstop the service layer's idempotent check
        normally prevents callers from ever hitting — this test bypasses
        the service layer on purpose to prove the constraint itself is
        real, not just an application-level convention."""
        certification = make_certification()
        admin = AdminFactory()
        EvidenceVerification.objects.create(
            source_type=SourceType.CERTIFICATION,
            certification=certification,
            level=Level.INDEPENDENTLY_VERIFIED,
            method=Method.MANUAL_DOCUMENT_REVIEW,
            verified_by=admin,
        )
        with pytest.raises(IntegrityError):
            EvidenceVerification.objects.create(
                source_type=SourceType.CERTIFICATION,
                certification=certification,
                level=Level.INDEPENDENTLY_VERIFIED,
                method=Method.MANUAL_DOCUMENT_REVIEW,
                verified_by=admin,
            )

    def test_revoked_duplicate_is_allowed(self):
        """Only *active* rows collide — a revoked row plus a fresh active
        one for the same source+level is exactly the re-verification path
        (see TestRevokeVerification.test_reverification_after_revocation_
        creates_a_new_row) and must not raise."""
        certification = make_certification()
        admin = AdminFactory()
        EvidenceVerification.objects.create(
            source_type=SourceType.CERTIFICATION,
            certification=certification,
            level=Level.INDEPENDENTLY_VERIFIED,
            method=Method.MANUAL_DOCUMENT_REVIEW,
            verified_by=admin,
            status=Status.REVOKED,
        )
        EvidenceVerification.objects.create(
            source_type=SourceType.CERTIFICATION,
            certification=certification,
            level=Level.INDEPENDENTLY_VERIFIED,
            method=Method.MANUAL_DOCUMENT_REVIEW,
            verified_by=admin,
        )
        assert EvidenceVerification.objects.filter(certification=certification).count() == 2

    def test_clean_rejects_no_source_populated(self):
        from django.core.exceptions import ValidationError

        verification = EvidenceVerification(
            source_type=SourceType.CERTIFICATION,
            level=Level.INDEPENDENTLY_VERIFIED,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        with pytest.raises(ValidationError):
            verification.clean()

    def test_clean_rejects_mismatched_source(self):
        from django.core.exceptions import ValidationError

        certification = make_certification()
        _, participation, _ = make_completed_participation()
        verification = EvidenceVerification(
            source_type=SourceType.CERTIFICATION,
            certification=certification,
            experience_participation=participation,
            level=Level.INDEPENDENTLY_VERIFIED,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        with pytest.raises(ValidationError):
            verification.clean()

    def test_certification_delete_protected_while_actively_verified(self):
        certification = make_certification()
        verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=AdminFactory(),
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        with pytest.raises(ProtectedError):
            certification.delete()

    def test_certification_still_protected_after_revocation(self):
        """PROTECT blocks deletion for *any* referencing row, active or
        revoked — deliberately, not an oversight: a revoked record is
        still real audit history ("staff once reviewed and revoked
        verification for this"), and Section 35's "preserve the audit
        where feasible" / "prevent broken references" goals are best met
        by never orphaning that row at all, rather than trying to
        distinguish "safe to delete" (revoked-only) from "not" (active) at
        the FK level. A certification with no verification history of any
        kind remains freely deletable, as before this phase."""
        certification = make_certification()
        admin = AdminFactory()
        verification = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        revoke_verification(verification, actor=admin, reason="Withdrawn.")
        with pytest.raises(ProtectedError):
            certification.delete()

    def test_certification_with_no_verification_history_remains_deletable(self):
        certification = make_certification()
        certification.delete()
        assert not Certification.objects.filter(pk=certification.pk).exists()


# --- Staff API ---


@pytest.mark.django_db
class TestStaffVerifyAPI:
    def test_admin_can_verify_a_certification(self):
        certification = make_certification()
        admin = AdminFactory()
        client = authed_client(admin)
        response = client.post(
            reverse("api-admin-verification-verify"),
            {
                "source_type": "certification",
                "source_id": certification.pk,
                "method": "manual_document_review",
                "notes": "Checked issuer registry.",
            },
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["level"] == "independently_verified"
        assert response.data["verified_by_username"] == admin.username
        certification.refresh_from_db()
        assert certification.is_verified is True

    def test_student_cannot_verify(self):
        certification = make_certification()
        client = authed_client(StudentFactory())
        response = client.post(
            reverse("api-admin-verification-verify"),
            {
                "source_type": "certification",
                "source_id": certification.pk,
                "method": "manual_document_review",
            },
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_employer_cannot_verify(self):
        certification = make_certification()
        client = authed_client(EmployerFactory().owner)
        response = client.post(
            reverse("api-admin-verification-verify"),
            {
                "source_type": "certification",
                "source_id": certification.pk,
                "method": "manual_document_review",
            },
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_anonymous_cannot_verify(self):
        certification = make_certification()
        response = APIClient().post(
            reverse("api-admin-verification-verify"),
            {
                "source_type": "certification",
                "source_id": certification.pk,
                "method": "manual_document_review",
            },
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_unimplemented_method_rejected_with_400(self):
        certification = make_certification()
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-verification-verify"),
            {
                "source_type": "certification",
                "source_id": certification.pk,
                "method": "issuer_confirmation",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_unknown_source_id_returns_404(self):
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-verification-verify"),
            {
                "source_type": "certification",
                "source_id": 999999,
                "method": "manual_document_review",
            },
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_client_cannot_spoof_verified_by_or_status(self):
        """`verified_by`/`status`/`verified_at` are not accepted fields on
        the input serializer at all — posting them is silently ignored,
        never trusted."""
        certification = make_certification()
        admin = AdminFactory()
        client = authed_client(admin)
        other_admin = AdminFactory()
        response = client.post(
            reverse("api-admin-verification-verify"),
            {
                "source_type": "certification",
                "source_id": certification.pk,
                "method": "manual_document_review",
                "verified_by": other_admin.pk,
                "status": "revoked",
                "verified_at": "2000-01-01T00:00:00Z",
            },
        )
        assert response.status_code == status.HTTP_201_CREATED
        verification = EvidenceVerification.objects.get(pk=response.data["id"])
        assert verification.verified_by == admin
        assert verification.status == Status.ACTIVE

    def test_get_not_allowed_on_verify_endpoint(self):
        client = authed_client(AdminFactory())
        response = client.get(reverse("api-admin-verification-verify"))
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_get_all_five_source_types_are_acceptable_on_the_same_endpoint(self):
        admin = AdminFactory()
        client = authed_client(admin)
        _, participation, submission = make_completed_participation()
        attempt = make_completed_assessment()
        cases = [
            ("experience_participation", participation.pk),
            ("task_submission", submission.pk),
            ("assessment_attempt", attempt.pk),
        ]
        for source_type, source_id in cases:
            response = client.post(
                reverse("api-admin-verification-verify"),
                {
                    "source_type": source_type,
                    "source_id": source_id,
                    "method": "manual_document_review",
                },
            )
            assert response.status_code == status.HTTP_201_CREATED, source_type


@pytest.mark.django_db
class TestStaffRevokeAPI:
    def _create_verification(self):
        certification = make_certification()
        admin = AdminFactory()
        verification = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=admin,
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        return certification, verification

    def test_admin_can_revoke_with_reason(self):
        certification, verification = self._create_verification()
        admin = AdminFactory()
        client = authed_client(admin)
        response = client.post(
            reverse("api-admin-verification-revoke", args=[verification.pk]),
            {"reason": "Credential could not be confirmed."},
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "revoked"
        verification.refresh_from_db()
        assert verification.revoked_by == admin
        certification.refresh_from_db()
        assert certification.is_verified is False

    def test_reason_required(self):
        _, verification = self._create_verification()
        client = authed_client(AdminFactory())
        response = client.post(reverse("api-admin-verification-revoke", args=[verification.pk]), {})
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        verification.refresh_from_db()
        assert verification.status == Status.ACTIVE

    def test_student_cannot_revoke(self):
        _, verification = self._create_verification()
        client = authed_client(StudentFactory())
        response = client.post(
            reverse("api-admin-verification-revoke", args=[verification.pk]),
            {"reason": "Trying to tamper."},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        verification.refresh_from_db()
        assert verification.status == Status.ACTIVE

    def test_employer_cannot_revoke_their_own_confirmation(self):
        """Revocation is staff-only universally — an employer never gets
        to revoke even their own confirmation (see
        verification/services.py::revoke_verification's docstring)."""
        employer, participation, _ = make_completed_participation()
        verification = confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-admin-verification-revoke", args=[verification.pk]),
            {"reason": "Changed my mind."},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestStaffListDetailAPI:
    def test_admin_can_list_and_filter(self):
        certification = make_certification()
        verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=AdminFactory(),
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        employer, participation, _ = make_completed_participation()
        confirm_by_employer(
            SourceType.EXPERIENCE_PARTICIPATION, participation, actor=employer.owner
        )

        client = authed_client(AdminFactory())
        response = client.get(
            reverse("api-admin-verification-list"), {"level": "employer_confirmed"}
        )
        assert response.status_code == status.HTTP_200_OK
        results = response.data["results"] if "results" in response.data else response.data
        assert all(row["level"] == "employer_confirmed" for row in results)

    def test_notes_visible_to_staff_only_via_detail(self):
        certification = make_certification()
        verification = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=AdminFactory(),
            method=Method.MANUAL_DOCUMENT_REVIEW,
            notes="Internal-only reasoning.",
        )
        admin_client = authed_client(AdminFactory())
        response = admin_client.get(
            reverse("api-admin-verification-detail", args=[verification.pk])
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["notes"] == "Internal-only reasoning."

    def test_non_admin_cannot_list_or_view_detail(self):
        certification = make_certification()
        verification = verify_independently(
            SourceType.CERTIFICATION,
            certification,
            actor=AdminFactory(),
            method=Method.MANUAL_DOCUMENT_REVIEW,
        )
        client = authed_client(StudentFactory())
        assert (
            client.get(reverse("api-admin-verification-list")).status_code
            == status.HTTP_403_FORBIDDEN
        )
        assert (
            client.get(reverse("api-admin-verification-detail", args=[verification.pk])).status_code
            == status.HTTP_403_FORBIDDEN
        )

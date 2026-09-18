from datetime import date, timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.forms import ApplicationForm
from applications.models import Application, ApplicationNote
from applications.services import (
    AlreadyAppliedError,
    InvalidTransitionError,
    NotEligibleToApplyError,
    create_application,
    eligibility_reasons,
    transition_application_status,
)
from core.factories import EmployerFactory, StudentFactory
from core.models import AuditLog
from opportunities.models import Opportunity
from opportunities.services import transition_opportunity_status
from opportunities.tests import make_publishable_opportunity
from students.models import StudentProfile

ONE_PIXEL_GIF = (
    b"GIF87a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00,"
    b"\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)

# Content-only fixture for anything uploaded as a ".pdf" — Application.
# resume's validator now checks the file's actual leading bytes (see
# applications/models.py::validate_resume_file), not just its extension,
# so a fixture actually needs to start with a real PDF signature.
FAKE_PDF_CONTENT = b"%PDF-1.4\n%fake pdf content for tests\n"


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def publish(opportunity, actor=None):
    transition_opportunity_status(
        opportunity, Opportunity.Status.PUBLISHED, actor=actor or opportunity.employer.owner
    )
    return opportunity


@pytest.mark.django_db
class TestApplicationModel:
    def test_valid_application_creation(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()

        application = Application.objects.create(
            opportunity=opportunity, student=student, cover_letter="I'd love this role."
        )
        assert application.status == Application.Status.APPLIED
        assert application.withdrawn_at is None

    def test_duplicate_application_blocked_at_database_level(self):
        """The real guard: a second Application row for the same
        (opportunity, student) pair raises IntegrityError directly from the
        database constraint, independent of any application-level check."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        Application.objects.create(
            opportunity=opportunity, student=student, cover_letter="First attempt."
        )
        with pytest.raises(IntegrityError):
            Application.objects.create(
                opportunity=opportunity, student=student, cover_letter="Second attempt."
            )

    def test_note_relationship(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = Application.objects.create(
            opportunity=opportunity, student=student, cover_letter="Hi."
        )
        ApplicationNote.objects.create(
            application=application, author=employer.owner, text="Strong candidate."
        )
        assert application.notes.count() == 1


@pytest.mark.django_db
class TestEligibilityAndCreateApplication:
    def test_create_application_success_writes_audit_log(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()

        application = create_application(opportunity, student, cover_letter="Hello.")
        log = AuditLog.objects.get(target_type="Application", target_id=str(application.pk))
        assert log.action == "application.applied"
        assert log.actor == student

    def test_create_application_duplicate_raises_friendly_error(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        create_application(opportunity, student, cover_letter="First.")
        with pytest.raises(AlreadyAppliedError):
            create_application(opportunity, student, cover_letter="Second.")
        assert Application.objects.filter(opportunity=opportunity, student=student).count() == 1

    def test_cannot_apply_to_draft_opportunity(self):
        employer = EmployerFactory()
        opportunity = Opportunity.objects.create(
            employer=employer, title="Draft Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        student = StudentFactory()
        reasons = eligibility_reasons(opportunity, student)
        assert reasons
        with pytest.raises(NotEligibleToApplyError):
            create_application(opportunity, student, cover_letter="Hi.")

    def test_cannot_apply_to_paused_opportunity(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        transition_opportunity_status(opportunity, Opportunity.Status.PAUSED, actor=employer.owner)
        student = StudentFactory()
        with pytest.raises(NotEligibleToApplyError):
            create_application(opportunity, student, cover_letter="Hi.")

    def test_cannot_apply_to_closed_opportunity(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        transition_opportunity_status(opportunity, Opportunity.Status.CLOSED, actor=employer.owner)
        student = StudentFactory()
        with pytest.raises(NotEligibleToApplyError):
            create_application(opportunity, student, cover_letter="Hi.")

    def test_cannot_apply_after_deadline(self):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(
            employer, application_deadline=date.today() + timedelta(days=1)
        )
        publish(opportunity)
        # Deadline lapses after publication (2.3's documented no-auto-close
        # behavior) — still blocked from NEW applications even though the
        # opportunity itself stays "published".
        opportunity.application_deadline = date.today() - timedelta(days=1)
        opportunity.save(update_fields=["application_deadline"])

        student = StudentFactory()
        with pytest.raises(NotEligibleToApplyError) as exc_info:
            create_application(opportunity, student, cover_letter="Hi.")
        assert any("deadline" in reason.lower() for reason in exc_info.value.reasons)

    def test_non_student_cannot_apply(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        other_employer = EmployerFactory()
        with pytest.raises(NotEligibleToApplyError):
            create_application(opportunity, other_employer.owner, cover_letter="Hi.")

    def test_openings_do_not_block_new_applications(self):
        """Openings is a hiring-capacity concept, not an application-slot
        limit — multiple students may apply regardless of `openings`."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer, openings=1))
        for _ in range(3):
            student = StudentFactory()
            create_application(opportunity, student, cover_letter="Hi.")
        assert Application.objects.filter(opportunity=opportunity).count() == 3


@pytest.mark.django_db
class TestApplicationStatusTransitions:
    def test_full_forward_pipeline(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        for target in [
            Application.Status.UNDER_REVIEW,
            Application.Status.SHORTLISTED,
            Application.Status.INTERVIEW,
            Application.Status.OFFER,
            Application.Status.HIRED,
        ]:
            transition_application_status(application, target, actor=employer.owner)
            application.refresh_from_db()
            assert application.status == target

    @pytest.mark.parametrize(
        "from_status",
        [
            Application.Status.APPLIED,
            Application.Status.UNDER_REVIEW,
            Application.Status.SHORTLISTED,
            Application.Status.INTERVIEW,
        ],
    )
    def test_rejection_allowed_from_active_states(self, from_status):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = Application.objects.create(
            opportunity=opportunity, student=student, cover_letter="Hi.", status=from_status
        )
        transition_application_status(
            application, Application.Status.REJECTED, actor=employer.owner
        )
        application.refresh_from_db()
        assert application.status == Application.Status.REJECTED

    @pytest.mark.parametrize(
        "from_status", [Application.Status.APPLIED, Application.Status.UNDER_REVIEW]
    )
    def test_withdrawal_allowed_from_applied_and_under_review(self, from_status):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = Application.objects.create(
            opportunity=opportunity, student=student, cover_letter="Hi.", status=from_status
        )
        transition_application_status(application, Application.Status.WITHDRAWN, actor=student)
        application.refresh_from_db()
        assert application.status == Application.Status.WITHDRAWN
        assert application.withdrawn_at is not None

    def test_cannot_withdraw_after_shortlisted(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = Application.objects.create(
            opportunity=opportunity,
            student=student,
            cover_letter="Hi.",
            status=Application.Status.SHORTLISTED,
        )
        with pytest.raises(InvalidTransitionError):
            transition_application_status(application, Application.Status.WITHDRAWN, actor=student)

    def test_hired_is_terminal(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = Application.objects.create(
            opportunity=opportunity,
            student=student,
            cover_letter="Hi.",
            status=Application.Status.HIRED,
        )
        with pytest.raises(InvalidTransitionError):
            transition_application_status(
                application, Application.Status.APPLIED, actor=employer.owner
            )

    def test_rejected_is_terminal(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = Application.objects.create(
            opportunity=opportunity,
            student=student,
            cover_letter="Hi.",
            status=Application.Status.REJECTED,
        )
        with pytest.raises(InvalidTransitionError):
            transition_application_status(
                application, Application.Status.INTERVIEW, actor=employer.owner
            )

    def test_audit_log_written_on_transition(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        transition_application_status(
            application, Application.Status.UNDER_REVIEW, actor=employer.owner
        )
        log = AuditLog.objects.get(
            target_type="Application",
            target_id=str(application.pk),
            action="application.under_review",
        )
        assert log.metadata == {"from": "applied", "to": "under_review"}
        assert log.actor == employer.owner


@pytest.mark.django_db
class TestApplicationForm:
    def test_valid_form_without_resume(self):
        form = ApplicationForm(data={"cover_letter": "I'm interested in this role."})
        assert form.is_valid(), form.errors

    def test_missing_cover_letter_invalid(self):
        form = ApplicationForm(data={"cover_letter": ""})
        assert not form.is_valid()
        assert "cover_letter" in form.errors

    def test_resume_bad_extension_rejected(self):
        resume = SimpleUploadedFile(
            "resume.exe", b"not a real exe", content_type="application/octet-stream"
        )
        form = ApplicationForm(data={"cover_letter": "Hi."}, files={"resume": resume})
        assert not form.is_valid()
        assert "resume" in form.errors

    def test_resume_too_large_rejected(self):
        big_content = b"x" * (6 * 1024 * 1024)
        resume = SimpleUploadedFile("resume.pdf", big_content, content_type="application/pdf")
        form = ApplicationForm(data={"cover_letter": "Hi."}, files={"resume": resume})
        assert not form.is_valid()
        assert "resume" in form.errors

    def test_valid_resume_accepted(self):
        resume = SimpleUploadedFile(
            "resume.pdf", b"%PDF-1.4 fake pdf content", content_type="application/pdf"
        )
        form = ApplicationForm(data={"cover_letter": "Hi."}, files={"resume": resume})
        assert form.is_valid(), form.errors

    def test_resume_content_spoofing_rejected(self):
        """Security hardening: the extension and declared Content-Type
        are both entirely client-controlled — a file whose actual bytes
        don't match its claimed type (e.g. an HTML/script payload renamed
        to .pdf) must be rejected even though the filename and
        content_type header both look legitimate."""
        resume = SimpleUploadedFile(
            "resume.pdf",
            b"<html><script>alert(document.cookie)</script></html>",
            content_type="application/pdf",
        )
        form = ApplicationForm(data={"cover_letter": "Hi."}, files={"resume": resume})
        assert not form.is_valid()
        assert "resume" in form.errors

    def test_docx_and_doc_signatures_accepted(self):
        docx = SimpleUploadedFile(
            "resume.docx",
            b"PK\x03\x04" + b"fake docx bytes",
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        form = ApplicationForm(data={"cover_letter": "Hi."}, files={"resume": docx})
        assert form.is_valid(), form.errors

        doc = SimpleUploadedFile(
            "resume.doc",
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"fake doc bytes",
            content_type="application/msword",
        )
        form = ApplicationForm(data={"cover_letter": "Hi."}, files={"resume": doc})
        assert form.is_valid(), form.errors


@pytest.mark.django_db
class TestApplyAPI:
    def test_student_can_apply(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        client = authed_client(student)

        response = client.post(
            reverse("api-opportunity-apply", args=[opportunity.pk]),
            {"cover_letter": "I would love this role."},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["status"] == "applied"

    def test_anonymous_cannot_apply(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        response = APIClient().post(
            reverse("api-opportunity-apply", args=[opportunity.pk]), {"cover_letter": "Hi."}
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_employer_cannot_apply(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        other_employer = EmployerFactory()
        client = authed_client(other_employer.owner)
        response = client.post(
            reverse("api-opportunity-apply", args=[opportunity.pk]), {"cover_letter": "Hi."}
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_apply_to_draft_opportunity_404s(self):
        employer = EmployerFactory()
        opportunity = Opportunity.objects.create(
            employer=employer, title="Draft Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-opportunity-apply", args=[opportunity.pk]), {"cover_letter": "Hi."}
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_apply_twice_rejected(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        client = authed_client(student)
        client.post(
            reverse("api-opportunity-apply", args=[opportunity.pk]), {"cover_letter": "First."}
        )
        response = client.post(
            reverse("api-opportunity-apply", args=[opportunity.pk]), {"cover_letter": "Second."}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert Application.objects.filter(opportunity=opportunity, student=student).count() == 1


@pytest.mark.django_db
class TestMyApplicationsAPI:
    def test_student_sees_only_own_applications(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student_a = StudentFactory()
        student_b = StudentFactory()
        create_application(opportunity, student_a, cover_letter="A's application.")
        create_application(opportunity, student_b, cover_letter="B's application.")

        client = authed_client(student_a)
        response = client.get(reverse("api-my-application-list"))
        assert response.data["count"] == 1
        assert response.data["results"][0]["cover_letter"] == "A's application."

    def test_student_cannot_retrieve_another_students_application(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student_a = StudentFactory()
        student_b = StudentFactory()
        application_b = create_application(opportunity, student_b, cover_letter="B's application.")

        client = authed_client(student_a)
        response = client.get(reverse("api-my-application-detail", args=[application_b.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_can_withdraw_own_application(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client = authed_client(student)
        response = client.post(reverse("api-my-application-withdraw", args=[application.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "withdrawn"

    def test_student_cannot_withdraw_another_students_application(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student_a = StudentFactory()
        student_b = StudentFactory()
        application_b = create_application(opportunity, student_b, cover_letter="Hi.")

        client = authed_client(student_a)
        response = client.post(reverse("api-my-application-withdraw", args=[application_b.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND
        application_b.refresh_from_db()
        assert application_b.status == Application.Status.APPLIED


@pytest.mark.django_db
class TestEmployerApplicationAPI:
    def test_employer_sees_applicants_for_own_opportunity(self):
        employer_a = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer_a))
        student = StudentFactory()
        create_application(opportunity_a, student, cover_letter="Hi.")

        client = authed_client(employer_a.owner)
        response = client.get(reverse("api-employer-applicant-list", args=[opportunity_a.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 1

    def test_applicant_list_query_count_is_bounded(self):
        """Regression test for a real N+1 found during Phase 4.0 load
        testing: `EmployerApplicationSerializer` reaches
        `student.student_profile` plus five more reverse-FK sets off it
        (education/projects/experiences/certifications/skills) and
        `application.notes`, none of which the original
        `select_related("student")`-only queryset covered — a real
        60-applicant request issued 146 queries before the fix
        (`select_related`/`prefetch_related` added in
        `applications/views.py::_APPLICANT_SELECT_RELATED`/
        `_APPLICANT_PREFETCH_RELATED`). Asserts the query count stays
        bounded (not proportional to applicant count) with several
        applicants who each have a full profile."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        for i in range(8):
            student = StudentFactory()
            profile = StudentProfile.objects.create(user=student, headline=f"Candidate {i}")
            profile.education.create(institution="Test University", program="B.Sc.")
            profile.projects.create(title="A project")
            profile.experiences.create(job_title="Intern", organization="Acme")
            profile.certifications.create(name="A certification")
            application = create_application(opportunity, student, cover_letter="Hi.")
            application.notes.create(author=employer.owner, text="A note.")

        client = authed_client(employer.owner)
        with CaptureQueriesContext(connection) as ctx:
            response = client.get(reverse("api-employer-applicant-list", args=[opportunity.pk]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 8
        assert len(ctx.captured_queries) < 20

    def test_employer_a_cannot_see_employer_b_applicants(self):
        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        opportunity_b = publish(make_publishable_opportunity(employer_b))
        student = StudentFactory()
        create_application(opportunity_b, student, cover_letter="Hi.")

        client = authed_client(employer_a.owner)
        response = client.get(reverse("api-employer-applicant-list", args=[opportunity_b.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_employer_a_cannot_view_application_belonging_to_employer_b(self):
        employer_a = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer_a))
        employer_b = EmployerFactory()
        opportunity_b = publish(make_publishable_opportunity(employer_b))
        student = StudentFactory()
        application_b = create_application(opportunity_b, student, cover_letter="Hi.")

        client = authed_client(employer_a.owner)
        response = client.get(
            reverse("api-employer-application-detail", args=[opportunity_a.pk, application_b.pk])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_employer_can_change_application_status(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client = authed_client(employer.owner)
        response = client.post(
            reverse(
                "api-employer-application-action", args=[opportunity.pk, application.pk, "review"]
            )
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "under_review"

    def test_employer_cannot_set_invalid_transition(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client = authed_client(employer.owner)
        response = client.post(
            reverse(
                "api-employer-application-action",
                args=[opportunity.pk, application.pk, "shortlist"],
            )
        )
        assert response.status_code == status.HTTP_409_CONFLICT
        application.refresh_from_db()
        assert application.status == Application.Status.APPLIED

    def test_hire_and_offer_are_not_generic_pipeline_actions(self):
        """Phase 3.7: hiring only ever happens through a real JobOffer
        being accepted (applications.services.accept_offer) — an
        employer can no longer skip straight to OFFER or HIRED via the
        generic pipeline action endpoint, even from a state where the
        underlying transition would otherwise be legal."""
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = Application.objects.create(
            opportunity=opportunity,
            student=student,
            cover_letter="Hi.",
            status=Application.Status.INTERVIEW,
        )
        client = authed_client(employer.owner)
        for action in ("offer", "hire"):
            response = client.post(
                reverse(
                    "api-employer-application-action", args=[opportunity.pk, application.pk, action]
                )
            )
            assert response.status_code == status.HTTP_400_BAD_REQUEST
        application.refresh_from_db()
        assert application.status == Application.Status.INTERVIEW

    def test_employer_b_cannot_act_on_employer_a_application(self):
        employer_a = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer_a))
        employer_b = EmployerFactory()
        student = StudentFactory()
        application_a = create_application(opportunity_a, student, cover_letter="Hi.")

        client = authed_client(employer_b.owner)
        response = client.post(
            reverse(
                "api-employer-application-action",
                args=[opportunity_a.pk, application_a.pk, "review"],
            )
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        application_a.refresh_from_db()
        assert application_a.status == Application.Status.APPLIED

    def test_student_cannot_use_employer_status_endpoint(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client = authed_client(student)
        response = client.post(
            reverse(
                "api-employer-application-action", args=[opportunity.pk, application.pk, "review"]
            )
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_employer_can_add_private_note(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-employer-application-note-create", args=[opportunity.pk, application.pk]),
            {"text": "Strong technical background."},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert ApplicationNote.objects.filter(application=application).count() == 1

    def test_private_notes_never_appear_on_student_serializer(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")
        ApplicationNote.objects.create(
            application=application, author=employer.owner, text="Confidential assessment."
        )

        client = authed_client(student)
        response = client.get(reverse("api-my-application-detail", args=[application.pk]))
        assert "notes" not in response.data
        assert "Confidential" not in str(response.data)


@pytest.mark.django_db
class TestResumeAccessAPI:
    def _application_with_resume(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        resume = SimpleUploadedFile("resume.pdf", b"%PDF fake", content_type="application/pdf")
        application = create_application(opportunity, student, cover_letter="Hi.", resume=resume)
        return employer, opportunity, student, application

    def test_owning_student_can_download(self):
        employer, opportunity, student, application = self._application_with_resume()
        client = authed_client(student)
        response = client.get(reverse("api-application-resume", args=[application.pk]))
        assert response.status_code == status.HTTP_200_OK

    def test_owning_employer_can_download(self):
        employer, opportunity, student, application = self._application_with_resume()
        client = authed_client(employer.owner)
        response = client.get(reverse("api-application-resume", args=[application.pk]))
        assert response.status_code == status.HTTP_200_OK

    def test_unrelated_employer_cannot_download(self):
        employer, opportunity, student, application = self._application_with_resume()
        other_employer = EmployerFactory()
        client = authed_client(other_employer.owner)
        response = client.get(reverse("api-application-resume", args=[application.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_unrelated_student_cannot_download(self):
        employer, opportunity, student, application = self._application_with_resume()
        other_student = StudentFactory()
        client = authed_client(other_student)
        response = client.get(reverse("api-application-resume", args=[application.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_anonymous_cannot_download(self):
        employer, opportunity, student, application = self._application_with_resume()
        response = APIClient().get(reverse("api-application-resume", args=[application.pk]))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


@pytest.mark.django_db
class TestProfileResumeReuse:
    """Phase 2.5 integration: applying without uploading a resume reuses
    the profile's resume, but as an independent copy — see
    applications/services.py::_copy_profile_resume."""

    def test_apply_without_upload_reuses_profile_resume(self):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer)
        transition_opportunity_status(
            opportunity, Opportunity.Status.PUBLISHED, actor=employer.owner
        )
        student = StudentFactory()
        StudentProfile.objects.create(
            user=student,
            resume=SimpleUploadedFile(
                "profile_resume.pdf", FAKE_PDF_CONTENT, content_type="application/pdf"
            ),
        )

        application = create_application(opportunity, student, cover_letter="Hi.")
        assert application.resume
        assert application.resume.name != student.student_profile.resume.name

    def test_apply_with_explicit_upload_does_not_use_profile_resume(self):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer)
        transition_opportunity_status(
            opportunity, Opportunity.Status.PUBLISHED, actor=employer.owner
        )
        student = StudentFactory()
        StudentProfile.objects.create(
            user=student,
            resume=SimpleUploadedFile(
                "profile_resume.pdf", FAKE_PDF_CONTENT, content_type="application/pdf"
            ),
        )
        explicit_resume = SimpleUploadedFile(
            "application_specific.pdf", FAKE_PDF_CONTENT, content_type="application/pdf"
        )

        application = create_application(
            opportunity, student, cover_letter="Hi.", resume=explicit_resume
        )
        assert "application_specific" in application.resume.name

    def test_application_resume_independent_of_later_profile_resume_change(self):
        """Historical integrity: if the student later replaces or removes
        their profile resume, an already-submitted application's resume
        must be unaffected."""
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer)
        transition_opportunity_status(
            opportunity, Opportunity.Status.PUBLISHED, actor=employer.owner
        )
        student = StudentFactory()
        profile = StudentProfile.objects.create(
            user=student,
            resume=SimpleUploadedFile(
                "original.pdf", FAKE_PDF_CONTENT, content_type="application/pdf"
            ),
        )

        application = create_application(opportunity, student, cover_letter="Hi.")
        original_application_resume_name = application.resume.name

        # Student replaces their profile resume after applying.
        profile.resume = SimpleUploadedFile(
            "replacement.pdf", FAKE_PDF_CONTENT, content_type="application/pdf"
        )
        profile.save()

        application.refresh_from_db()
        assert application.resume.name == original_application_resume_name

    def test_apply_with_no_profile_and_no_upload_has_no_resume(self):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer)
        transition_opportunity_status(
            opportunity, Opportunity.Status.PUBLISHED, actor=employer.owner
        )
        student = StudentFactory()

        application = create_application(opportunity, student, cover_letter="Hi.")
        assert not application.resume

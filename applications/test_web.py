from datetime import date, timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from applications.models import Application, ApplicationNote, JobOffer
from applications.services import create_application, create_offer, transition_application_status
from applications.tests import FAKE_PDF_CONTENT, publish
from core.factories import EmployerFactory, StudentFactory
from opportunities.models import Opportunity
from opportunities.tests import make_publishable_opportunity


@pytest.mark.django_db
class TestOpportunityDetailApplyCTA:
    def test_unauthenticated_sees_sign_in_cta(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        response = client.get(reverse("opportunity-detail", args=[opportunity.pk]))
        assert b"Sign in to Apply" in response.content

    def test_student_sees_apply_now_cta(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("opportunity-detail", args=[opportunity.pk]))
        assert b"Apply Now" in response.content

    def test_student_who_already_applied_sees_submitted_status(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        create_application(opportunity, student, cover_letter="Hi.")
        client.force_login(student)
        response = client.get(reverse("opportunity-detail", args=[opportunity.pk]))
        assert b"Application Submitted" in response.content
        assert b"Apply Now" not in response.content

    def test_expired_deadline_blocks_cta(self, client):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(
            employer, application_deadline=date.today() + timedelta(days=1)
        )
        publish(opportunity)
        opportunity.application_deadline = date.today() - timedelta(days=1)
        opportunity.save(update_fields=["application_deadline"])

        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("opportunity-detail", args=[opportunity.pk]))
        assert b"Application deadline has passed" in response.content
        assert b"Apply Now" not in response.content


@pytest.mark.django_db
class TestApplyWebFlow:
    def test_student_can_submit_application(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        client.force_login(student)

        response = client.post(
            reverse("opportunity-apply", args=[opportunity.pk]),
            {"cover_letter": "I'm excited about this role."},
        )
        assert response.status_code == 302
        application = Application.objects.get(opportunity=opportunity, student=student)
        assert response.url == reverse("application-detail", args=[application.pk])

    def test_employer_cannot_access_apply_page(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        other_employer = EmployerFactory()
        client.force_login(other_employer.owner)
        response = client.get(reverse("opportunity-apply", args=[opportunity.pk]))
        assert response.status_code == 403

    def test_apply_to_draft_opportunity_404s(self, client):
        employer = EmployerFactory()
        opportunity = Opportunity.objects.create(
            employer=employer, title="Draft Role", opportunity_type=Opportunity.OpportunityType.JOB
        )
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("opportunity-apply", args=[opportunity.pk]))
        assert response.status_code == 404

    def test_visiting_apply_page_again_after_applying_redirects(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        create_application(opportunity, student, cover_letter="Hi.")
        client.force_login(student)
        response = client.get(reverse("opportunity-apply", args=[opportunity.pk]))
        assert response.status_code == 302

    def test_expired_deadline_blocks_submission_server_side(self, client):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(
            employer, application_deadline=date.today() + timedelta(days=1)
        )
        publish(opportunity)
        opportunity.application_deadline = date.today() - timedelta(days=1)
        opportunity.save(update_fields=["application_deadline"])

        student = StudentFactory()
        client.force_login(student)
        response = client.post(
            reverse("opportunity-apply", args=[opportunity.pk]),
            {"cover_letter": "Hi."},
            follow=True,
        )
        assert not Application.objects.filter(opportunity=opportunity, student=student).exists()
        assert b"deadline has passed" in response.content


@pytest.mark.django_db
class TestMyApplicationsWeb:
    def test_list_shows_only_own_applications(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student_a = StudentFactory()
        student_b = StudentFactory()
        create_application(opportunity, student_a, cover_letter="A's cover letter unique text.")
        create_application(opportunity, student_b, cover_letter="B's cover letter unique text.")

        client.force_login(student_a)
        response = client.get(reverse("my-applications"))
        assert opportunity.title.encode() in response.content

    def test_detail_page_scoped_to_owner(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student_a = StudentFactory()
        student_b = StudentFactory()
        application_b = create_application(opportunity, student_b, cover_letter="B's application.")

        client.force_login(student_a)
        response = client.get(reverse("application-detail", args=[application_b.pk]))
        assert response.status_code == 404

    def test_student_can_withdraw(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client.force_login(student)
        response = client.post(reverse("application-withdraw", args=[application.pk]))
        assert response.status_code == 302
        application.refresh_from_db()
        assert application.status == Application.Status.WITHDRAWN

    def test_student_cannot_withdraw_another_students_application(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student_a = StudentFactory()
        student_b = StudentFactory()
        application_b = create_application(opportunity, student_b, cover_letter="Hi.")

        client.force_login(student_a)
        response = client.post(reverse("application-withdraw", args=[application_b.pk]))
        assert response.status_code == 404
        application_b.refresh_from_db()
        assert application_b.status == Application.Status.APPLIED

    def test_withdraw_hidden_and_blocked_after_shortlisted(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")
        transition_application_status(
            application, Application.Status.UNDER_REVIEW, actor=employer.owner
        )
        transition_application_status(
            application, Application.Status.SHORTLISTED, actor=employer.owner
        )

        client.force_login(student)
        detail = client.get(reverse("application-detail", args=[application.pk]))
        assert b"Withdraw Application" not in detail.content

        response = client.post(reverse("application-withdraw", args=[application.pk]), follow=True)
        application.refresh_from_db()
        assert application.status == Application.Status.SHORTLISTED
        assert b"Cannot move application" in response.content


@pytest.mark.django_db
class TestResumeDownloadWeb:
    def _application_with_resume(self):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        resume = SimpleUploadedFile("resume.pdf", FAKE_PDF_CONTENT, content_type="application/pdf")
        application = create_application(opportunity, student, cover_letter="Hi.", resume=resume)
        return employer, student, application

    def test_owning_student_can_download(self, client):
        employer, student, application = self._application_with_resume()
        client.force_login(student)
        response = client.get(reverse("application-resume", args=[application.pk]))
        assert response.status_code == 200

    def test_owning_employer_can_download(self, client):
        employer, student, application = self._application_with_resume()
        client.force_login(employer.owner)
        response = client.get(reverse("application-resume", args=[application.pk]))
        assert response.status_code == 200

    def test_unrelated_employer_gets_404(self, client):
        employer, student, application = self._application_with_resume()
        other_employer = EmployerFactory()
        client.force_login(other_employer.owner)
        response = client.get(reverse("application-resume", args=[application.pk]))
        assert response.status_code == 404

    def test_unrelated_student_gets_404(self, client):
        employer, student, application = self._application_with_resume()
        other_student = StudentFactory()
        client.force_login(other_student)
        response = client.get(reverse("application-resume", args=[application.pk]))
        assert response.status_code == 404


@pytest.mark.django_db
class TestEmployerApplicantManagementWeb:
    def test_applicant_list_scoped_to_own_opportunity(self, client):
        employer_a = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer_a))
        employer_b = EmployerFactory()

        client.force_login(employer_b.owner)
        response = client.get(reverse("opportunity-applicants", args=[opportunity_a.pk]))
        assert response.status_code == 404

    def test_candidate_detail_shows_cover_letter(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(
            opportunity, student, cover_letter="A very distinctive cover letter sentence."
        )

        client.force_login(employer.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert b"A very distinctive cover letter sentence." in response.content

    def test_employer_b_cannot_view_employer_a_candidate(self, client):
        employer_a = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer_a))
        employer_b = EmployerFactory()
        student = StudentFactory()
        application_a = create_application(opportunity_a, student, cover_letter="Hi.")

        client.force_login(employer_b.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity_a.pk, application_a.pk])
        )
        assert response.status_code == 404

    def test_action_transitions_status(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client.force_login(employer.owner)
        response = client.post(
            reverse("application-employer-action", args=[opportunity.pk, application.pk, "review"])
        )
        assert response.status_code == 302
        application.refresh_from_db()
        assert application.status == Application.Status.UNDER_REVIEW

    def test_student_cannot_hit_employer_action_endpoint(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client.force_login(student)
        response = client.post(
            reverse("application-employer-action", args=[opportunity.pk, application.pk, "review"])
        )
        assert response.status_code == 403
        application.refresh_from_db()
        assert application.status == Application.Status.APPLIED

    def test_private_note_added_and_never_visible_to_student(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        application = create_application(opportunity, student, cover_letter="Hi.")

        client.force_login(employer.owner)
        client.post(
            reverse("application-note-create", args=[opportunity.pk, application.pk]),
            {"text": "Confidential internal assessment text."},
        )
        assert ApplicationNote.objects.filter(application=application).count() == 1

        employer_view = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert b"Confidential internal assessment text." in employer_view.content

        student_client = Client()
        student_client.force_login(student)
        student_client_response = student_client.get(
            reverse("application-detail", args=[application.pk])
        )
        assert b"Confidential internal assessment text." not in student_client_response.content

    def test_status_filter_tab(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        applied_student = StudentFactory()
        reviewed_student = StudentFactory()
        create_application(opportunity, applied_student, cover_letter="Applied.")
        reviewed_app = create_application(opportunity, reviewed_student, cover_letter="Reviewed.")
        transition_application_status(
            reviewed_app, Application.Status.UNDER_REVIEW, actor=employer.owner
        )

        client.force_login(employer.owner)
        response = client.get(
            reverse("opportunity-applicants", args=[opportunity.pk]), {"status": "applied"}
        )
        assert applied_student.username.encode() in response.content
        assert reviewed_student.username.encode() not in response.content


@pytest.mark.django_db
class TestDashboardAndManageListIntegration:
    def test_dashboard_shows_real_application_counts(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        create_application(opportunity, student, cover_letter="Hi.")

        client.force_login(employer.owner)
        response = client.get(reverse("dashboard"))
        content = response.content.decode()
        assert '<span class="stat-value">1</span>' in content

    def test_manage_list_shows_application_count_and_view_applicants_link(self, client):
        employer = EmployerFactory()
        opportunity = publish(make_publishable_opportunity(employer))
        student = StudentFactory()
        create_application(opportunity, student, cover_letter="Hi.")

        client.force_login(employer.owner)
        response = client.get(reverse("opportunity-list"))
        assert reverse("opportunity-applicants", args=[opportunity.pk]).encode() in response.content


@pytest.mark.django_db
class TestFullDataIsolationMatrix:
    """Mirrors the mandatory two-company/two-student isolation check from
    the Phase 2.4 brief, as an automated equivalent to the live HTTP test."""

    def test_full_isolation_matrix(self, client):
        employer_a = EmployerFactory()
        opportunity_a = publish(make_publishable_opportunity(employer_a, title="Company A Opening"))
        employer_b = EmployerFactory()
        opportunity_b = publish(make_publishable_opportunity(employer_b, title="Company B Opening"))

        student_a = StudentFactory()
        student_b = StudentFactory()
        application_a = create_application(opportunity_a, student_a, cover_letter="A applies to A.")
        application_b = create_application(opportunity_b, student_b, cover_letter="B applies to B.")

        client_a = Client()
        client_a.force_login(employer_a.owner)
        client_b = Client()
        client_b.force_login(employer_b.owner)
        student_client_a = Client()
        student_client_a.force_login(student_a)
        student_client_b = Client()
        student_client_b.force_login(student_b)

        # Employer A sees only its own applicant.
        resp = client_a.get(reverse("opportunity-applicants", args=[opportunity_a.pk]))
        assert student_a.username.encode() in resp.content

        # Employer A cannot see Employer B's opportunity's applicants.
        resp = client_a.get(reverse("opportunity-applicants", args=[opportunity_b.pk]))
        assert resp.status_code == 404

        # Employer B cannot act on Employer A's application.
        resp = client_b.post(
            reverse(
                "application-employer-action", args=[opportunity_a.pk, application_a.pk, "review"]
            )
        )
        assert resp.status_code == 404
        application_a.refresh_from_db()
        assert application_a.status == Application.Status.APPLIED

        # Student A sees only their own application.
        resp = student_client_a.get(reverse("my-applications"))
        assert "Company A Opening".encode() in resp.content
        assert "Company B Opening".encode() not in resp.content

        # Student A cannot view Student B's application.
        resp = student_client_a.get(reverse("application-detail", args=[application_b.pk]))
        assert resp.status_code == 404

        # Student B cannot withdraw Student A's application.
        resp = student_client_b.post(reverse("application-withdraw", args=[application_a.pk]))
        assert resp.status_code == 404
        application_a.refresh_from_db()
        assert application_a.status == Application.Status.APPLIED


def _interview_application(employer=None):
    employer = employer or EmployerFactory()
    opportunity = publish(make_publishable_opportunity(employer, title="Backend Role"))
    student = StudentFactory()
    application = Application.objects.create(
        opportunity=opportunity,
        student=student,
        cover_letter="Hi.",
        status=Application.Status.INTERVIEW,
    )
    return employer, opportunity, student, application


@pytest.mark.django_db
class TestOfferWeb:
    def test_offer_form_shown_only_at_interview(self, client):
        employer, opportunity, student, application = _interview_application()
        client.force_login(employer.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert b"Create Offer" in response.content

        application.status = Application.Status.SHORTLISTED
        application.save()
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert b"Create Offer" not in response.content

    def test_employer_creates_offer(self, client):
        employer, opportunity, student, application = _interview_application()
        client.force_login(employer.owner)
        response = client.post(
            reverse("application-offer-create", args=[opportunity.pk, application.pk]),
            {
                "offered_title": "Backend Engineer",
                "compensation_amount": "80000",
                "compensation_currency": "USD",
                "compensation_period": "year",
            },
            follow=True,
        )
        assert response.status_code == 200
        assert JobOffer.objects.filter(application=application).exists()
        application.refresh_from_db()
        assert application.status == Application.Status.OFFER

    def test_student_sees_and_accepts_offer(self, client):
        employer, opportunity, student, application = _interview_application()
        offer = create_offer(employer, application, offered_title="Backend Engineer")
        client.force_login(student)
        response = client.get(reverse("application-detail", args=[application.pk]))
        assert b"Accept Offer" in response.content
        assert b"Backend Engineer" in response.content

        response = client.post(
            reverse("my-offer-action", args=[application.pk, offer.pk, "accept"]), follow=True
        )
        assert response.status_code == 200
        offer.refresh_from_db()
        application.refresh_from_db()
        assert offer.status == JobOffer.Status.ACCEPTED
        assert application.status == Application.Status.HIRED

    def test_student_declines_offer(self, client):
        employer, opportunity, student, application = _interview_application()
        offer = create_offer(employer, application, offered_title="Backend Engineer")
        client.force_login(student)
        response = client.post(
            reverse("my-offer-action", args=[application.pk, offer.pk, "decline"]), follow=True
        )
        assert response.status_code == 200
        offer.refresh_from_db()
        assert offer.status == JobOffer.Status.DECLINED

    def test_employer_withdraws_offer(self, client):
        employer, opportunity, student, application = _interview_application()
        offer = create_offer(employer, application, offered_title="Backend Engineer")
        client.force_login(employer.owner)
        response = client.post(
            reverse("application-offer-withdraw", args=[opportunity.pk, application.pk]),
            follow=True,
        )
        assert response.status_code == 200
        offer.refresh_from_db()
        assert offer.status == JobOffer.Status.WITHDRAWN

    def test_wrong_student_cannot_respond_to_offer(self, client):
        employer, opportunity, student, application = _interview_application()
        offer = create_offer(employer, application, offered_title="Backend Engineer")
        other_student = StudentFactory()
        client.force_login(other_student)
        response = client.post(
            reverse("my-offer-action", args=[application.pk, offer.pk, "accept"])
        )
        assert response.status_code == 404
        offer.refresh_from_db()
        assert offer.status == JobOffer.Status.PENDING

    def test_wrong_employer_cannot_withdraw_offer(self, client):
        employer, opportunity, student, application = _interview_application()
        offer = create_offer(employer, application, offered_title="Backend Engineer")
        other_employer = EmployerFactory()
        client.force_login(other_employer.owner)
        response = client.post(
            reverse("application-offer-withdraw", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == 404
        offer.refresh_from_db()
        assert offer.status == JobOffer.Status.PENDING

    def test_timeline_shown_on_candidate_page(self, client):
        employer, opportunity, student, application = _interview_application()
        client.force_login(employer.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert b"Interview" in response.content

    def test_hire_action_no_longer_in_generic_pipeline_buttons(self, client):
        """The old bare "Move to Hired"/"Move to Offer" buttons must not
        appear anywhere — hiring only happens through the offer flow."""
        employer, opportunity, student, application = _interview_application()
        client.force_login(employer.owner)
        response = client.get(
            reverse("application-candidate-detail", args=[opportunity.pk, application.pk])
        )
        assert b"Move to Offer" not in response.content
        assert b"Move to Hired" not in response.content

    def test_suspended_employer_cannot_create_offer(self, client):
        from employers.models import Employer

        employer, opportunity, student, application = _interview_application()
        employer.verification_status = Employer.VerificationStatus.SUSPENDED
        employer.save(update_fields=["verification_status"])
        client.force_login(employer.owner)
        response = client.post(
            reverse("application-offer-create", args=[opportunity.pk, application.pk]),
            {"offered_title": "Backend Engineer"},
            follow=True,
        )
        assert response.status_code == 200
        assert not JobOffer.objects.filter(application=application).exists()

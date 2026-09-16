"""Phase 3.7 — Hiring Workflow. Service-layer and API tests for
`JobOffer` and the application timeline. Web tests live in
applications/test_web.py, alongside every other web test in this app.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.services import (
    DuplicatePendingOfferError,
    OfferNotEligibleError,
    OfferNotRespondableError,
    accept_offer,
    application_timeline,
    create_offer,
    decline_offer,
    transition_application_status,
    withdraw_offer,
)
from applications.tests import publish
from core.factories import AdminFactory, EmployerFactory, StudentFactory
from core.models import AuditLog
from employers.models import Employer
from notifications.models import Notification
from opportunities.models import Opportunity
from opportunities.services import disable_opportunity
from opportunities.tests import make_publishable_opportunity

from .models import Application, JobOffer


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_interview_application(employer=None, **overrides):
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


def make_pending_offer(**offer_overrides):
    employer, opportunity, student, application = make_interview_application()
    defaults = dict(offered_title="Backend Engineer")
    defaults.update(offer_overrides)
    offer = create_offer(employer, application, **defaults)
    return employer, opportunity, student, application, offer


# --- Service layer: create_offer ---


@pytest.mark.django_db
class TestCreateOfferService:
    def test_valid_creation_moves_application_to_offer(self):
        employer, opportunity, student, application = make_interview_application()
        offer = create_offer(employer, application, offered_title="Backend Engineer")
        assert offer.status == JobOffer.Status.PENDING
        application.refresh_from_db()
        assert application.status == Application.Status.OFFER

    def test_cannot_create_offer_before_interview(self):
        employer, opportunity, student, application = make_interview_application()
        application.status = Application.Status.SHORTLISTED
        application.save()
        with pytest.raises(OfferNotEligibleError):
            create_offer(employer, application, offered_title="Backend Engineer")

    def test_cannot_create_offer_for_another_employers_application(self):
        employer, opportunity, student, application = make_interview_application()
        other_employer = EmployerFactory()
        with pytest.raises(OfferNotEligibleError):
            create_offer(other_employer, application, offered_title="Backend Engineer")

    def test_suspended_employer_cannot_create_offer(self):
        employer, opportunity, student, application = make_interview_application()
        employer.verification_status = Employer.VerificationStatus.SUSPENDED
        employer.save(update_fields=["verification_status"])
        with pytest.raises(OfferNotEligibleError):
            create_offer(employer, application, offered_title="Backend Engineer")

    def test_disabled_opportunity_cannot_receive_offer(self):
        employer, opportunity, student, application = make_interview_application()
        disable_opportunity(opportunity, actor=AdminFactory(), reason="Reported.")
        with pytest.raises(OfferNotEligibleError):
            create_offer(employer, application, offered_title="Backend Engineer")

    def test_duplicate_pending_offer_rejected(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        # Force the application back to INTERVIEW to prove the *offer*
        # constraint — not the application-status gate — is what blocks
        # the second one; bypass the service to set up this scenario.
        application.status = Application.Status.INTERVIEW
        application.save()
        with pytest.raises(DuplicatePendingOfferError):
            create_offer(employer, application, offered_title="Backend Engineer II")

    def test_database_constraint_backstops_the_race(self):
        employer, opportunity, student, application = make_interview_application()
        JobOffer.objects.create(application=application, offered_title="A")
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                JobOffer.objects.create(application=application, offered_title="B")

    def test_new_offer_allowed_after_old_one_withdrawn(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        withdraw_offer(offer, employer=employer, actor=employer.owner)
        application.status = Application.Status.INTERVIEW
        application.save()
        second = create_offer(employer, application, offered_title="Backend Engineer II")
        assert second.pk != offer.pk

    def test_creation_writes_audit_log(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        entry = AuditLog.objects.get(action="job_offer.created", target_id=str(offer.pk))
        assert entry.actor == employer.owner

    def test_creation_notifies_student(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        assert Notification.objects.filter(
            recipient=student, notification_type="offer_received"
        ).exists()

    def test_compensation_fields_stored(self):
        employer, opportunity, student, application = make_interview_application()
        offer = create_offer(
            employer,
            application,
            offered_title="Backend Engineer",
            compensation_amount=Decimal("85000.00"),
            compensation_currency="USD",
            compensation_period=Opportunity.PayPeriod.YEAR,
            start_date=date.today() + timedelta(days=14),
        )
        assert offer.compensation_amount == Decimal("85000.00")
        assert offer.compensation_currency == "USD"


# --- Service layer: accept_offer ---


@pytest.mark.django_db
class TestAcceptOfferService:
    def test_accept_marks_offer_and_hires_application(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        accept_offer(offer, actor=student)
        offer.refresh_from_db()
        application.refresh_from_db()
        assert offer.status == JobOffer.Status.ACCEPTED
        assert offer.responded_at is not None
        assert application.status == Application.Status.HIRED

    def test_wrong_student_cannot_accept(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        other_student = StudentFactory()
        with pytest.raises(OfferNotEligibleError):
            accept_offer(offer, actor=other_student)
        offer.refresh_from_db()
        assert offer.status == JobOffer.Status.PENDING

    def test_cannot_accept_twice(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        accept_offer(offer, actor=student)
        with pytest.raises(OfferNotRespondableError):
            accept_offer(offer, actor=student)

    def test_cannot_accept_expired_offer(self):
        employer, opportunity, student, application, offer = make_pending_offer(
            expiration_date=date.today() - timedelta(days=1)
        )
        with pytest.raises(OfferNotRespondableError):
            accept_offer(offer, actor=student)
        offer.refresh_from_db()
        assert offer.status == JobOffer.Status.EXPIRED
        application.refresh_from_db()
        assert application.status == Application.Status.OFFER  # never silently hired

    def test_expiration_notifies_student(self):
        employer, opportunity, student, application, offer = make_pending_offer(
            expiration_date=date.today() - timedelta(days=1)
        )
        with pytest.raises(OfferNotRespondableError):
            accept_offer(offer, actor=student)
        assert Notification.objects.filter(
            recipient=student, notification_type="offer_expired"
        ).exists()

    def test_accept_writes_audit_log(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        accept_offer(offer, actor=student)
        assert AuditLog.objects.filter(
            action="job_offer.accepted", target_id=str(offer.pk)
        ).exists()
        assert AuditLog.objects.filter(
            action="application.hired", target_id=str(application.pk)
        ).exists()

    def test_accept_notifies_employer(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        accept_offer(offer, actor=student)
        assert Notification.objects.filter(
            recipient=employer.owner, notification_type="offer_accepted"
        ).exists()

    def test_second_response_after_accept_is_rejected_not_corrupting_state(self):
        """Concurrency proxy: two responses to the same offer must never
        both succeed — the second one always sees a non-PENDING offer
        and is rejected, leaving exactly one hire."""
        employer, opportunity, student, application, offer = make_pending_offer()
        accept_offer(offer, actor=student)
        with pytest.raises(OfferNotRespondableError):
            decline_offer(offer, actor=student)
        application.refresh_from_db()
        assert application.status == Application.Status.HIRED


# --- Service layer: decline_offer ---


@pytest.mark.django_db
class TestDeclineOfferService:
    def test_decline_does_not_change_application_status(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        decline_offer(offer, actor=student)
        offer.refresh_from_db()
        application.refresh_from_db()
        assert offer.status == JobOffer.Status.DECLINED
        assert application.status == Application.Status.OFFER

    def test_wrong_student_cannot_decline(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        other_student = StudentFactory()
        with pytest.raises(OfferNotEligibleError):
            decline_offer(offer, actor=other_student)

    def test_decline_notifies_employer(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        decline_offer(offer, actor=student)
        assert Notification.objects.filter(
            recipient=employer.owner, notification_type="offer_declined"
        ).exists()


# --- Service layer: withdraw_offer ---


@pytest.mark.django_db
class TestWithdrawOfferService:
    def test_employer_withdraws_pending_offer(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        withdraw_offer(offer, employer=employer, actor=employer.owner)
        offer.refresh_from_db()
        assert offer.status == JobOffer.Status.WITHDRAWN

    def test_wrong_employer_cannot_withdraw(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        other_employer = EmployerFactory()
        with pytest.raises(OfferNotEligibleError):
            withdraw_offer(offer, employer=other_employer, actor=other_employer.owner)

    def test_suspended_employer_cannot_withdraw(self):
        """Real gap found during live HTTP verification: the suspension
        check was originally only on create_offer, not withdraw_offer —
        the Phase 3.7 brief explicitly requires both."""
        employer, opportunity, student, application, offer = make_pending_offer()
        employer.verification_status = Employer.VerificationStatus.SUSPENDED
        employer.save(update_fields=["verification_status"])
        with pytest.raises(OfferNotEligibleError):
            withdraw_offer(offer, employer=employer, actor=employer.owner)
        offer.refresh_from_db()
        assert offer.status == JobOffer.Status.PENDING

    def test_suspended_employer_cannot_withdraw_via_api_and_view_does_not_500(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        employer.verification_status = Employer.VerificationStatus.SUSPENDED
        employer.save(update_fields=["verification_status"])
        client = authed_client(employer.owner)
        response = client.post(
            reverse(
                "api-employer-application-offer-withdraw", args=[opportunity.pk, application.pk]
            )
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        offer.refresh_from_db()
        assert offer.status == JobOffer.Status.PENDING

    def test_cannot_withdraw_accepted_offer(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        accept_offer(offer, actor=student)
        with pytest.raises(OfferNotRespondableError):
            withdraw_offer(offer, employer=employer, actor=employer.owner)

    def test_withdrawal_does_not_delete_the_record(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        withdraw_offer(offer, employer=employer, actor=employer.owner)
        assert JobOffer.objects.filter(pk=offer.pk).exists()

    def test_withdrawal_notifies_student(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        withdraw_offer(offer, employer=employer, actor=employer.owner)
        assert Notification.objects.filter(
            recipient=student, notification_type="offer_withdrawn"
        ).exists()


# --- Timeline ---


@pytest.mark.django_db
class TestApplicationTimeline:
    def test_timeline_reflects_the_full_pipeline(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        accept_offer(offer, actor=student)
        timeline = application_timeline(application)
        labels = [entry["label"] for entry in timeline]
        assert "Interview" not in labels  # created directly at INTERVIEW, no audit entry for it
        assert "Offer" in labels
        assert "Hired" in labels
        assert all("created_at" in entry for entry in timeline)

    def test_timeline_never_includes_private_note_content(self):
        employer, opportunity, student, application = make_interview_application()
        application.notes.create(author=employer.owner, text="SECRET_INTERNAL_NOTE")
        timeline = application_timeline(application)
        assert not any("SECRET_INTERNAL_NOTE" in entry["label"] for entry in timeline)


# --- API: security matrix ---


@pytest.mark.django_db
class TestOfferAPISecurity:
    def test_anonymous_denied(self):
        employer, opportunity, student, application = make_interview_application()
        client = APIClient()
        response = client.post(
            reverse("api-employer-application-offer", args=[opportunity.pk, application.pk]),
            {"offered_title": "Engineer"},
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_student_denied_on_employer_offer_endpoint(self):
        employer, opportunity, student, application = make_interview_application()
        client = authed_client(student)
        response = client.post(
            reverse("api-employer-application-offer", args=[opportunity.pk, application.pk]),
            {"offered_title": "Engineer"},
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_wrong_employer_cannot_create_offer(self):
        employer, opportunity, student, application = make_interview_application()
        other_employer = EmployerFactory()
        client = authed_client(other_employer.owner)
        response = client.post(
            reverse("api-employer-application-offer", args=[opportunity.pk, application.pk]),
            {"offered_title": "Engineer"},
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_wrong_employer_cannot_view_offer(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        other_employer = EmployerFactory()
        client = authed_client(other_employer.owner)
        response = client.get(
            reverse("api-employer-application-offer", args=[opportunity.pk, application.pk])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_wrong_student_cannot_accept_offer(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        other_student = StudentFactory()
        client = authed_client(other_student)
        response = client.post(reverse("api-my-offer-action", args=[offer.pk, "accept"]))
        assert response.status_code == status.HTTP_404_NOT_FOUND
        offer.refresh_from_db()
        assert offer.status == JobOffer.Status.PENDING

    def test_wrong_student_cannot_see_offer_in_list(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        other_student = StudentFactory()
        client = authed_client(other_student)
        response = client.get(reverse("api-my-offer-list"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 0

    def test_suspended_employer_cannot_create_offer_via_api(self):
        employer, opportunity, student, application = make_interview_application()
        employer.verification_status = Employer.VerificationStatus.SUSPENDED
        employer.save(update_fields=["verification_status"])
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-employer-application-offer", args=[opportunity.pk, application.pk]),
            {"offered_title": "Engineer"},
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_employer_cannot_create_offer_for_withdrawn_application(self):
        employer, opportunity, student, application = make_interview_application()
        transition_application_status(
            application, Application.Status.REJECTED, actor=employer.owner
        )
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-employer-application-offer", args=[opportunity.pk, application.pk]),
            {"offered_title": "Engineer"},
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_client_supplied_status_ignored_on_create(self):
        employer, opportunity, student, application = make_interview_application()
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-employer-application-offer", args=[opportunity.pk, application.pk]),
            {"offered_title": "Engineer", "status": "accepted"},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["status"] == "pending"


# --- API: full lifecycle + privacy ---


@pytest.mark.django_db
class TestOfferAPILifecycle:
    def test_full_create_accept_flow(self):
        employer, opportunity, student, application = make_interview_application()
        employer_client = authed_client(employer.owner)
        response = employer_client.post(
            reverse("api-employer-application-offer", args=[opportunity.pk, application.pk]),
            {
                "offered_title": "Backend Engineer",
                "compensation_amount": "90000.00",
                "compensation_currency": "USD",
                "compensation_period": "year",
            },
        )
        assert response.status_code == status.HTTP_201_CREATED
        offer_id = response.data["id"]

        student_client = authed_client(student)
        response = student_client.get(reverse("api-my-offer-list"))
        assert response.data["count"] == 1

        response = student_client.post(reverse("api-my-offer-action", args=[offer_id, "accept"]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == "accepted"

        response = employer_client.get(
            reverse("api-employer-application-detail", args=[opportunity.pk, application.pk])
        )
        assert response.data["status"] == "hired"

    def test_offer_never_exposes_private_notes(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        application.notes.create(author=employer.owner, text="SECRET_PRIVATE_NOTE")
        client = authed_client(student)
        response = client.get(reverse("api-my-offer-detail", args=[offer.pk]))
        assert "SECRET_PRIVATE_NOTE" not in str(response.content)
        assert "notes" not in response.data

    def test_timeline_endpoint_matches_between_student_and_employer(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        student_client = authed_client(student)
        employer_client = authed_client(employer.owner)

        student_response = student_client.get(
            reverse("api-my-application-timeline", args=[application.pk])
        )
        employer_response = employer_client.get(
            reverse("api-employer-application-timeline", args=[opportunity.pk, application.pk])
        )
        assert student_response.status_code == status.HTTP_200_OK
        assert employer_response.status_code == status.HTTP_200_OK
        assert [e["label"] for e in student_response.data] == [
            e["label"] for e in employer_response.data
        ]

    def test_wrong_student_cannot_view_anothers_timeline(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        other_student = StudentFactory()
        client = authed_client(other_student)
        response = client.get(reverse("api-my-application-timeline", args=[application.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_notification_idempotent_on_retry(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        student_client = authed_client(student)
        response = student_client.post(reverse("api-my-offer-action", args=[offer.pk, "accept"]))
        assert response.status_code == status.HTTP_200_OK
        # Retry — must not double-notify or double-hire.
        response = student_client.post(reverse("api-my-offer-action", args=[offer.pk, "accept"]))
        assert response.status_code == status.HTTP_409_CONFLICT
        assert (
            Notification.objects.filter(
                recipient=employer.owner, notification_type="offer_accepted"
            ).count()
            == 1
        )

    def test_no_forbidden_hiring_recommendation_language(self):
        employer, opportunity, student, application, offer = make_pending_offer()
        client = authed_client(employer.owner)
        response = client.get(
            reverse("api-employer-application-offer", args=[opportunity.pk, application.pk])
        )
        body = str(response.content).lower()
        for forbidden in [
            "best candidate",
            "recommend hiring",
            "we recommend",
            "strongest candidate",
        ]:
            assert forbidden not in body


# --- Performance ---


@pytest.mark.django_db
class TestOfferQueryBudget:
    def test_my_offer_list_query_count_is_bounded(self, django_assert_max_num_queries):
        employer = EmployerFactory()
        for _ in range(30):
            _, _, student, application = make_interview_application(employer)
            create_offer(employer, application, offered_title="Role")
        student = Application.objects.filter(status=Application.Status.OFFER).first().student
        client = authed_client(student)
        with django_assert_max_num_queries(15):
            response = client.get(reverse("api-my-offer-list"))
        assert response.status_code == status.HTTP_200_OK

    def test_employer_offer_lookup_is_bounded_regardless_of_history(
        self, django_assert_max_num_queries
    ):
        employer, opportunity, student, application, offer = make_pending_offer()
        # Build up offer history on this application (withdraw + re-offer
        # a few times) to prove the lookup doesn't scale with it.
        for _ in range(5):
            offer.refresh_from_db()
            withdraw_offer(offer, employer=employer, actor=employer.owner)
            application.status = Application.Status.INTERVIEW
            application.save()
            offer = create_offer(employer, application, offered_title="Role")

        client = authed_client(employer.owner)
        with django_assert_max_num_queries(10):
            response = client.get(
                reverse("api-employer-application-offer", args=[opportunity.pk, application.pk])
            )
        assert response.status_code == status.HTTP_200_OK

    def test_timeline_query_count_is_bounded(self, django_assert_max_num_queries):
        employer, opportunity, student, application, offer = make_pending_offer()
        accept_offer(offer, actor=student)
        client = authed_client(student)
        with django_assert_max_num_queries(10):
            response = client.get(reverse("api-my-application-timeline", args=[application.pk]))
        assert response.status_code == status.HTTP_200_OK

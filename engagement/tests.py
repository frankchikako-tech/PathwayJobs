import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from applications.tests import publish
from core.factories import EmployerFactory, StudentFactory
from core.models import AuditLog
from employers.models import Employer
from notifications.models import Notification
from notifications.services import get_or_create_preference
from opportunities.tests import make_publishable_opportunity
from students.test_evidence import make_private_student, make_public_student

from . import services
from .models import CandidateInterest, OpportunityInvitation


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


# --- Service layer: CandidateInterest ---


@pytest.mark.django_db
class TestExpressInterestService:
    def test_employer_expresses_interest_in_public_student(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user, message="Hi there")
        assert interest.status == CandidateInterest.Status.ACTIVE
        assert interest.message == "Hi there"

    def test_suspended_employer_cannot_express_interest(self):
        employer = EmployerFactory(verification_status=Employer.VerificationStatus.SUSPENDED)
        profile = make_public_student()
        with pytest.raises(services.EmployerNotEligibleError):
            services.express_interest(employer, profile.user)

    def test_contact_disabled_student_cannot_be_reached(self):
        employer = EmployerFactory()
        profile = make_public_student(allow_employer_contact=False)
        with pytest.raises(services.CandidateNotReachableError):
            services.express_interest(employer, profile.user)

    def test_private_non_applicant_student_cannot_be_reached(self):
        employer = EmployerFactory()
        profile = make_private_student()
        with pytest.raises(services.CandidateNotReachableError):
            services.express_interest(employer, profile.user)

    def test_private_student_reachable_once_applied(self):
        from applications.services import create_application

        employer = EmployerFactory()
        profile = make_private_student()
        opportunity = publish(make_publishable_opportunity(employer, title="Role"))
        create_application(opportunity=opportunity, student=profile.user, cover_letter="Hi")

        interest = services.express_interest(employer, profile.user)
        assert interest.status == CandidateInterest.Status.ACTIVE

    def test_duplicate_active_interest_rejected(self):
        employer = EmployerFactory()
        profile = make_public_student()
        services.express_interest(employer, profile.user)
        with pytest.raises(services.DuplicateActiveInterestError):
            services.express_interest(employer, profile.user)

    def test_new_interest_allowed_after_withdrawal(self):
        employer = EmployerFactory()
        profile = make_public_student()
        first = services.express_interest(employer, profile.user)
        services.withdraw_interest(first, actor=employer.owner)

        second = services.express_interest(employer, profile.user)
        assert second.status == CandidateInterest.Status.ACTIVE
        assert second.pk != first.pk

    def test_database_constraint_backstops_the_race(self):
        """The real duplicate guard — proven by bypassing the service
        layer's own pre-check entirely."""
        employer = EmployerFactory()
        profile = make_public_student()
        CandidateInterest.objects.create(employer=employer, student=profile.user)
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                CandidateInterest.objects.create(employer=employer, student=profile.user)

    def test_expressing_interest_writes_audit_log(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        entry = AuditLog.objects.get(
            action="candidate_interest.created", target_id=str(interest.pk)
        )
        assert entry.actor == employer.owner

    def test_expressing_interest_notifies_student(self):
        employer = EmployerFactory()
        profile = make_public_student()
        services.express_interest(employer, profile.user)
        assert Notification.objects.filter(
            recipient=profile.user, notification_type="candidate_interest_received"
        ).exists()

    def test_message_is_stripped(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user, message="   Hi   ")
        assert interest.message == "Hi"


@pytest.mark.django_db
class TestRespondToInterestService:
    def test_student_accepts(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        services.respond_to_interest(interest, actor=profile.user, accept=True)
        interest.refresh_from_db()
        assert interest.status == CandidateInterest.Status.ACCEPTED
        assert interest.responded_at is not None

    def test_student_declines(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        services.respond_to_interest(interest, actor=profile.user, accept=False)
        interest.refresh_from_db()
        assert interest.status == CandidateInterest.Status.DECLINED

    def test_cannot_respond_twice(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        services.respond_to_interest(interest, actor=profile.user, accept=True)
        with pytest.raises(services.InvalidTransitionError):
            services.respond_to_interest(interest, actor=profile.user, accept=False)

    def test_accepted_cannot_become_declined(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        interest.status = CandidateInterest.Status.ACCEPTED
        interest.save()
        with pytest.raises(services.InvalidTransitionError):
            services.respond_to_interest(interest, actor=profile.user, accept=False)

    def test_accept_notifies_employer(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        services.respond_to_interest(interest, actor=profile.user, accept=True)
        assert Notification.objects.filter(
            recipient=employer.owner, notification_type="candidate_interest_accepted"
        ).exists()

    def test_decline_notifies_employer(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        services.respond_to_interest(interest, actor=profile.user, accept=False)
        assert Notification.objects.filter(
            recipient=employer.owner, notification_type="candidate_interest_declined"
        ).exists()


@pytest.mark.django_db
class TestWithdrawInterestService:
    def test_employer_withdraws_active_interest(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        services.withdraw_interest(interest, actor=employer.owner)
        interest.refresh_from_db()
        assert interest.status == CandidateInterest.Status.WITHDRAWN

    def test_cannot_withdraw_already_accepted(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        services.respond_to_interest(interest, actor=profile.user, accept=True)
        with pytest.raises(services.InvalidTransitionError):
            services.withdraw_interest(interest, actor=employer.owner)

    def test_withdrawal_notifies_student(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        services.withdraw_interest(interest, actor=employer.owner)
        assert Notification.objects.filter(
            recipient=profile.user, notification_type="candidate_interest_withdrawn"
        ).exists()

    def test_withdrawal_does_not_delete_the_record(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        services.withdraw_interest(interest, actor=employer.owner)
        assert CandidateInterest.objects.filter(pk=interest.pk).exists()


# --- Service layer: OpportunityInvitation ---


def _open_opportunity(employer, **overrides):
    return publish(make_publishable_opportunity(employer, title="Backend Role", **overrides))


@pytest.mark.django_db
class TestCreateInvitationService:
    def test_employer_invites_candidate_to_own_opportunity(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        invitation = services.create_invitation(
            employer, opportunity, profile.user, message="Apply!"
        )
        assert invitation.status == OpportunityInvitation.Status.PENDING
        assert invitation.message == "Apply!"

    def test_cannot_invite_to_another_employers_opportunity(self):
        employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = _open_opportunity(other_employer)
        profile = make_public_student()
        with pytest.raises(services.OpportunityNotInvitableError):
            services.create_invitation(employer, opportunity, profile.user)

    def test_cannot_invite_to_draft_opportunity(self):
        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(employer, title="Draft")
        profile = make_public_student()
        with pytest.raises(services.OpportunityNotInvitableError):
            services.create_invitation(employer, opportunity, profile.user)

    def test_cannot_invite_to_closed_opportunity(self):
        from opportunities.services import ACTION_TARGET_STATUS, transition_opportunity_status

        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        transition_opportunity_status(
            opportunity, ACTION_TARGET_STATUS["close"], actor=employer.owner
        )
        profile = make_public_student()
        with pytest.raises(services.OpportunityNotInvitableError):
            services.create_invitation(employer, opportunity, profile.user)

    def test_cannot_invite_to_paused_opportunity(self):
        from opportunities.services import ACTION_TARGET_STATUS, transition_opportunity_status

        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        transition_opportunity_status(
            opportunity, ACTION_TARGET_STATUS["pause"], actor=employer.owner
        )
        profile = make_public_student()
        with pytest.raises(services.OpportunityNotInvitableError):
            services.create_invitation(employer, opportunity, profile.user)

    def test_cannot_invite_to_disabled_opportunity(self):
        from core.factories import AdminFactory
        from opportunities.services import disable_opportunity

        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        disable_opportunity(opportunity, actor=AdminFactory(), reason="Reported.")
        profile = make_public_student()
        with pytest.raises(services.OpportunityNotInvitableError):
            services.create_invitation(employer, opportunity, profile.user)

    def test_cannot_invite_to_expired_opportunity(self):
        from datetime import date, timedelta

        employer = EmployerFactory()
        opportunity = make_publishable_opportunity(
            employer, title="Backend Role", application_deadline=date.today() + timedelta(days=1)
        )
        opportunity = publish(opportunity)
        opportunity.application_deadline = date.today() - timedelta(days=1)
        opportunity.save(update_fields=["application_deadline"])
        profile = make_public_student()
        with pytest.raises(services.OpportunityNotInvitableError):
            services.create_invitation(employer, opportunity, profile.user)

    def test_suspended_employer_cannot_invite(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        employer.verification_status = Employer.VerificationStatus.SUSPENDED
        employer.save(update_fields=["verification_status"])
        profile = make_public_student()
        with pytest.raises(services.EmployerNotEligibleError):
            services.create_invitation(employer, opportunity, profile.user)

    def test_contact_disabled_candidate_cannot_be_invited(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student(allow_employer_contact=False)
        with pytest.raises(services.CandidateNotReachableError):
            services.create_invitation(employer, opportunity, profile.user)

    def test_duplicate_pending_invitation_rejected(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        services.create_invitation(employer, opportunity, profile.user)
        with pytest.raises(services.DuplicatePendingInvitationError):
            services.create_invitation(employer, opportunity, profile.user)

    def test_new_invitation_allowed_after_withdrawal(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        first = services.create_invitation(employer, opportunity, profile.user)
        services.withdraw_invitation(first, actor=employer.owner)
        second = services.create_invitation(employer, opportunity, profile.user)
        assert second.pk != first.pk

    def test_database_constraint_backstops_the_race(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        OpportunityInvitation.objects.create(opportunity=opportunity, student=profile.user)
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                OpportunityInvitation.objects.create(opportunity=opportunity, student=profile.user)

    def test_invitation_never_creates_an_application(self):
        from applications.models import Application

        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        services.create_invitation(employer, opportunity, profile.user)
        assert not Application.objects.filter(
            opportunity=opportunity, student=profile.user
        ).exists()

    def test_invitation_notifies_student(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        invitation = services.create_invitation(employer, opportunity, profile.user)
        assert Notification.objects.filter(
            recipient=profile.user, notification_type="opportunity_invitation_received"
        ).exists()
        assert invitation.opportunity_id == opportunity.pk


@pytest.mark.django_db
class TestRespondToInvitationService:
    def test_accept_never_creates_an_application(self):
        from applications.models import Application

        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        invitation = services.create_invitation(employer, opportunity, profile.user)
        services.respond_to_invitation(invitation, actor=profile.user, accept=True)
        invitation.refresh_from_db()
        assert invitation.status == OpportunityInvitation.Status.ACCEPTED
        assert not Application.objects.filter(
            opportunity=opportunity, student=profile.user
        ).exists()

    def test_decline_notifies_employer(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        invitation = services.create_invitation(employer, opportunity, profile.user)
        services.respond_to_invitation(invitation, actor=profile.user, accept=False)
        assert Notification.objects.filter(
            recipient=employer.owner, notification_type="opportunity_invitation_declined"
        ).exists()

    def test_cannot_respond_twice(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        invitation = services.create_invitation(employer, opportunity, profile.user)
        services.respond_to_invitation(invitation, actor=profile.user, accept=True)
        with pytest.raises(services.InvalidTransitionError):
            services.respond_to_invitation(invitation, actor=profile.user, accept=False)

    def test_withdrawn_cannot_be_accepted(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        invitation = services.create_invitation(employer, opportunity, profile.user)
        services.withdraw_invitation(invitation, actor=employer.owner)
        with pytest.raises(services.InvalidTransitionError):
            services.respond_to_invitation(invitation, actor=profile.user, accept=True)


# --- API: security matrix ---


@pytest.mark.django_db
class TestEngagementAPISecurity:
    def test_anonymous_denied_on_all_engagement_endpoints(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        client = APIClient()

        assert (
            client.get(reverse("api-employer-interest-list")).status_code
            == status.HTTP_401_UNAUTHORIZED
        )
        assert (
            client.post(reverse("api-express-interest", args=[profile.user.pk])).status_code
            == status.HTTP_401_UNAUTHORIZED
        )
        assert (
            client.get(reverse("api-student-interest-list")).status_code
            == status.HTTP_401_UNAUTHORIZED
        )
        assert (
            client.post(
                reverse("api-create-invitation", args=[opportunity.pk, profile.user.pk])
            ).status_code
            == status.HTTP_401_UNAUTHORIZED
        )

    def test_student_denied_on_employer_endpoints(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.get(reverse("api-employer-interest-list"))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_employer_denied_on_student_endpoints(self):
        employer = EmployerFactory()
        client = authed_client(employer.owner)
        response = client.get(reverse("api-student-interest-list"))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_wrong_employer_cannot_withdraw_anothers_interest(self):
        employer = EmployerFactory()
        other_employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)

        client = authed_client(other_employer.owner)
        response = client.post(
            reverse("api-employer-interest-action", args=[interest.pk, "withdraw"])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        interest.refresh_from_db()
        assert interest.status == CandidateInterest.Status.ACTIVE

    def test_wrong_student_cannot_respond_to_anothers_interest(self):
        employer = EmployerFactory()
        profile = make_public_student()
        other_profile = make_public_student()
        interest = services.express_interest(employer, profile.user)

        client = authed_client(other_profile.user)
        response = client.post(reverse("api-student-interest-action", args=[interest.pk, "accept"]))
        assert response.status_code == status.HTTP_404_NOT_FOUND
        interest.refresh_from_db()
        assert interest.status == CandidateInterest.Status.ACTIVE

    def test_wrong_employer_cannot_invite_to_anothers_opportunity(self):
        employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = _open_opportunity(other_employer)
        profile = make_public_student()

        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-create-invitation", args=[opportunity.pk, profile.user.pk])
        )
        # 404 because ownership-scoped lookup never finds another
        # employer's opportunity under this employer's own queryset.
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_wrong_student_cannot_respond_to_anothers_invitation(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        other_profile = make_public_student()
        invitation = services.create_invitation(employer, opportunity, profile.user)

        client = authed_client(other_profile.user)
        response = client.post(
            reverse("api-student-invitation-action", args=[invitation.pk, "accept"])
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND
        invitation.refresh_from_db()
        assert invitation.status == OpportunityInvitation.Status.PENDING

    def test_suspended_employer_denied_at_api(self):
        employer = EmployerFactory(verification_status=Employer.VerificationStatus.SUSPENDED)
        profile = make_public_student()
        client = authed_client(employer.owner)
        response = client.post(reverse("api-express-interest", args=[profile.user.pk]))
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not CandidateInterest.objects.filter(employer=employer).exists()

    def test_contact_disabled_student_denied_at_api(self):
        employer = EmployerFactory()
        profile = make_public_student(allow_employer_contact=False)
        client = authed_client(employer.owner)
        response = client.post(reverse("api-express-interest", args=[profile.user.pk]))
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_private_undiscovered_student_denied_at_api(self):
        employer = EmployerFactory()
        profile = make_private_student()
        client = authed_client(employer.owner)
        response = client.post(reverse("api-express-interest", args=[profile.user.pk]))
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_client_supplied_status_is_ignored_on_create(self):
        """A malicious client cannot POST a status directly into
        existence — the serializer/service never reads a client-supplied
        `status` at creation time."""
        employer = EmployerFactory()
        profile = make_public_student()
        client = authed_client(employer.owner)
        response = client.post(
            reverse("api-express-interest", args=[profile.user.pk]),
            {"status": "accepted", "employer_id": 999999},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["status"] == "active"

    def test_inactive_user_rejected(self):
        employer = EmployerFactory()
        profile = make_public_student()
        # Real token-header auth is required to exercise is_active
        # rejection for real — force_authenticate bypasses it (see
        # operations/tests.py's identical note from Phase 3.4).
        from rest_framework.authtoken.models import Token

        token = Token.objects.create(user=employer.owner)
        employer.owner.is_active = False
        employer.owner.save(update_fields=["is_active"])
        real_client = APIClient()
        real_client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        response = real_client.post(reverse("api-express-interest", args=[profile.user.pk]))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


# --- API: privacy regression ---


@pytest.mark.django_db
class TestEngagementPrivacyRegression:
    def test_engagement_does_not_expose_unrelated_employers_confidential_evaluation(self):
        """Planted-secret test: Employer A's private evaluation comment
        must never leak into Employer B's engagement/interest response,
        even after Employer B expresses interest in the same student."""
        from applications.services import create_application
        from experiences.services import (
            accept_applicant_into_experience,
            get_or_create_draft_evaluation,
            submit_evaluation,
            transition_participation_status,
            update_evaluation_draft,
        )
        from experiences.test_evaluation import full_rating_data
        from experiences.tests import add_task, make_experience_opportunity

        employer_a = EmployerFactory()
        employer_b = EmployerFactory()
        profile = make_public_student()

        experience_opp = make_experience_opportunity(employer_a)
        add_task(experience_opp, title="Build API")
        application = create_application(
            opportunity=experience_opp, student=profile.user, cover_letter="Hi"
        )
        participation = accept_applicant_into_experience(application, actor=employer_a.owner)
        transition_participation_status(participation, "in_progress", actor=employer_a.owner)
        transition_participation_status(participation, "completed", actor=employer_a.owner)
        evaluation = get_or_create_draft_evaluation(participation)
        update_evaluation_draft(
            evaluation, full_rating_data(overall_comments="SECRET_EMPLOYER_A_COMMENT_123")
        )
        submit_evaluation(evaluation, actor=employer_a.owner)

        interest = services.express_interest(employer_b, profile.user)
        client = authed_client(employer_b.owner)
        response = client.get(reverse("api-employer-interest-list"))
        assert "SECRET_EMPLOYER_A_COMMENT_123" not in str(response.content)
        response = client.get(reverse("api-employer-interest-list"), {"status": "active"})
        assert "SECRET_EMPLOYER_A_COMMENT_123" not in str(response.content)
        assert interest.employer_id == employer_b.pk


# --- Notification idempotency ---


@pytest.mark.django_db
class TestNotificationIdempotency:
    def test_repeated_interest_response_does_not_double_notify(self):
        employer = EmployerFactory()
        profile = make_public_student()
        interest = services.express_interest(employer, profile.user)
        services.respond_to_interest(interest, actor=profile.user, accept=True)

        client = authed_client(profile.user)
        # A second POST for the already-accepted interest is rejected
        # (409) before ever reaching the notification gateway again.
        response = client.post(reverse("api-student-interest-action", args=[interest.pk, "accept"]))
        assert response.status_code == status.HTTP_409_CONFLICT
        assert (
            Notification.objects.filter(
                recipient=employer.owner, notification_type="candidate_interest_accepted"
            ).count()
            == 1
        )

    def test_duplicate_invitation_request_notifies_only_once(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        client = authed_client(employer.owner)

        client.post(reverse("api-create-invitation", args=[opportunity.pk, profile.user.pk]))
        response = client.post(
            reverse("api-create-invitation", args=[opportunity.pk, profile.user.pk])
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert (
            Notification.objects.filter(
                recipient=profile.user, notification_type="opportunity_invitation_received"
            ).count()
            == 1
        )

    def test_student_can_opt_out_of_engagement_notifications(self):
        employer = EmployerFactory()
        profile = make_public_student()
        preference = get_or_create_preference(profile.user)
        preference.engagement_enabled = False
        preference.save()

        services.express_interest(employer, profile.user)
        assert not Notification.objects.filter(recipient=profile.user).exists()


# --- API: shape / no leaked terminology ---


@pytest.mark.django_db
class TestEngagementResponseShape:
    def test_interest_list_excludes_password_and_internal_fields(self):
        employer = EmployerFactory()
        profile = make_public_student()
        services.express_interest(employer, profile.user)
        client = authed_client(employer.owner)
        response = client.get(reverse("api-employer-interest-list"))
        row = response.data["results"][0]
        assert "password" not in row
        assert set(row.keys()) == {
            "id",
            "employer_id",
            "employer_name",
            "student_id",
            "student_username",
            "status",
            "message",
            "created_at",
            "updated_at",
            "responded_at",
        }

    def test_no_scoring_or_ranking_language_anywhere(self):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        profile = make_public_student()
        services.express_interest(employer, profile.user)
        services.create_invitation(employer, opportunity, profile.user)

        client = authed_client(employer.owner)
        bodies = [
            str(client.get(reverse("api-employer-interest-list")).content),
            str(client.get(reverse("api-employer-invitation-list")).content),
        ]
        for body in bodies:
            lowered = body.lower()
            for forbidden in ["score", "rank", "best candidate", "recommended", "match percentage"]:
                assert forbidden not in lowered


# --- Performance / scale ---


@pytest.mark.django_db
class TestEngagementQueryBudget:
    def test_employer_interest_list_query_count_is_bounded(self, django_assert_max_num_queries):
        employer = EmployerFactory()
        for _ in range(40):
            profile = make_public_student()
            services.express_interest(employer, profile.user)

        client = authed_client(employer.owner)
        # Bounded, not tight — the point is it doesn't grow with the 40
        # seeded rows (measured ~15 queries: auth/permission overhead
        # plus one count + one select for the single page returned).
        with django_assert_max_num_queries(25):
            response = client.get(reverse("api-employer-interest-list"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 40
        # Only one page's worth of rows is ever serialized.
        assert len(response.data["results"]) <= 20

    def test_employer_invitation_list_query_count_is_bounded(self, django_assert_max_num_queries):
        employer = EmployerFactory()
        opportunity = _open_opportunity(employer)
        for _ in range(40):
            profile = make_public_student()
            services.create_invitation(employer, opportunity, profile.user)

        client = authed_client(employer.owner)
        with django_assert_max_num_queries(25):
            response = client.get(reverse("api-employer-invitation-list"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 40

    def test_pagination_caps_page_size(self):
        employer = EmployerFactory()
        for _ in range(60):
            profile = make_public_student()
            services.express_interest(employer, profile.user)
        client = authed_client(employer.owner)
        response = client.get(reverse("api-employer-interest-list"), {"page_size": 10000})
        assert len(response.data["results"]) == 50  # hard cap, not the requested 10000

import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import User
from accounts.services import (
    AlreadySuspendedError,
    NotSuspendedError,
    reactivate_user,
    suspend_user,
)
from core.factories import AdminFactory, EmployerFactory, EmployerUserFactory, StudentFactory
from core.models import AuditLog
from employers.models import Employer
from employers.services import transition_employer_status
from notifications.models import Notification
from opportunities.models import Opportunity
from opportunities.services import (
    AlreadyDisabledError,
    EmployerNotEligibleError,
    NotDisabledError,
    disable_opportunity,
    restore_opportunity,
    transition_opportunity_status,
)

from . import queries


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def make_opportunity(employer, status=Opportunity.Status.PUBLISHED, **overrides):
    defaults = dict(
        employer=employer,
        title="Junior Python Developer",
        opportunity_type=Opportunity.OpportunityType.JOB,
        employment_type=Opportunity.EmploymentType.FULL_TIME,
        description="Build things.",
        work_mode=Employer.WorkMode.REMOTE,
        status=status,
    )
    defaults.update(overrides)
    return Opportunity.objects.create(**defaults)


# --- Service layer ---


@pytest.mark.django_db
class TestOpportunityModerationService:
    def test_disable_requires_a_reason(self):
        opportunity = make_opportunity(EmployerFactory())
        admin = AdminFactory()
        with pytest.raises(ValueError):
            disable_opportunity(opportunity, actor=admin, reason="   ")

    def test_disable_then_restore_cycle(self):
        opportunity = make_opportunity(EmployerFactory())
        admin = AdminFactory()

        disable_opportunity(opportunity, actor=admin, reason="Policy violation reported.")
        opportunity.refresh_from_db()
        assert opportunity.is_disabled_by_staff
        assert opportunity.disabled_at is not None
        assert opportunity.disabled_by == admin
        assert opportunity.status == Opportunity.Status.PUBLISHED  # status untouched

        restore_opportunity(opportunity, actor=admin)
        opportunity.refresh_from_db()
        assert not opportunity.is_disabled_by_staff
        assert opportunity.disabled_at is None
        assert opportunity.disabled_by is None

    def test_cannot_disable_an_already_disabled_opportunity(self):
        opportunity = make_opportunity(EmployerFactory())
        admin = AdminFactory()
        disable_opportunity(opportunity, actor=admin, reason="First reason.")
        with pytest.raises(AlreadyDisabledError):
            disable_opportunity(opportunity, actor=admin, reason="Second reason.")

    def test_cannot_restore_a_non_disabled_opportunity(self):
        opportunity = make_opportunity(EmployerFactory())
        admin = AdminFactory()
        with pytest.raises(NotDisabledError):
            restore_opportunity(opportunity, actor=admin)

    def test_disable_writes_audit_log_with_reason_and_no_reason_leak_on_model(self):
        opportunity = make_opportunity(EmployerFactory())
        admin = AdminFactory()
        disable_opportunity(opportunity, actor=admin, reason="Reported for spam by students.")

        entry = AuditLog.objects.get(action="opportunity.disabled", target_id=str(opportunity.pk))
        assert entry.actor == admin
        assert entry.metadata["reason"] == "Reported for spam by students."
        # The reason lives only in the audit log, never duplicated onto the model.
        assert not hasattr(opportunity, "disabled_reason")

    def test_restore_writes_a_new_audit_entry_without_erasing_the_disable_entry(self):
        opportunity = make_opportunity(EmployerFactory())
        admin = AdminFactory()
        disable_opportunity(opportunity, actor=admin, reason="Reason.")
        restore_opportunity(opportunity, actor=admin)

        actions = list(
            AuditLog.objects.filter(target_type="Opportunity", target_id=str(opportunity.pk))
            .order_by("created_at")
            .values_list("action", flat=True)
        )
        assert actions == ["opportunity.disabled", "opportunity.restored"]

    def test_disable_notifies_only_the_affected_employer(self):
        employer = EmployerFactory()
        other_employer = EmployerFactory()
        opportunity = make_opportunity(employer)
        admin = AdminFactory()

        disable_opportunity(opportunity, actor=admin, reason="Reason.")

        assert Notification.objects.filter(
            recipient=employer.owner, notification_type="opportunity_disabled"
        ).exists()
        assert not Notification.objects.filter(recipient=other_employer.owner).exists()


@pytest.mark.django_db
class TestEmployerSuspensionReasonRequirement:
    def test_suspend_requires_a_reason(self):
        employer = EmployerFactory()
        admin = AdminFactory()
        with pytest.raises(ValueError):
            transition_employer_status(
                employer, Employer.VerificationStatus.SUSPENDED, actor=admin, reason=""
            )

    def test_reject_and_restore_do_not_require_a_reason(self):
        employer = EmployerFactory(verification_status=Employer.VerificationStatus.PENDING)
        admin = AdminFactory()
        transition_employer_status(employer, Employer.VerificationStatus.REJECTED, actor=admin)
        employer.refresh_from_db()
        assert employer.verification_status == Employer.VerificationStatus.REJECTED

    def test_suspend_stores_reason_in_audit_metadata(self):
        employer = EmployerFactory()
        admin = AdminFactory()
        transition_employer_status(
            employer, Employer.VerificationStatus.SUSPENDED, actor=admin, reason="Fraud reports."
        )
        entry = AuditLog.objects.get(action="employer.suspended", target_id=str(employer.pk))
        assert entry.metadata["reason"] == "Fraud reports."

    def test_suspend_then_restore_notifies_employer_owner(self):
        employer = EmployerFactory()
        admin = AdminFactory()
        transition_employer_status(
            employer, Employer.VerificationStatus.SUSPENDED, actor=admin, reason="Reason."
        )
        assert Notification.objects.filter(
            recipient=employer.owner, notification_type="employer_account_suspended"
        ).exists()
        transition_employer_status(employer, Employer.VerificationStatus.VERIFIED, actor=admin)
        assert Notification.objects.filter(
            recipient=employer.owner, notification_type="employer_account_reactivated"
        ).exists()


@pytest.mark.django_db
class TestUserSuspensionService:
    def test_suspend_requires_a_reason(self):
        student = StudentFactory()
        admin = AdminFactory()
        with pytest.raises(ValueError):
            suspend_user(student, actor=admin, reason="")

    def test_suspend_then_reactivate_cycle(self):
        student = StudentFactory()
        admin = AdminFactory()
        suspend_user(student, actor=admin, reason="Terms of service violation.")
        student.refresh_from_db()
        assert not student.is_active

        reactivate_user(student, actor=admin)
        student.refresh_from_db()
        assert student.is_active

    def test_cannot_suspend_an_already_suspended_user(self):
        student = StudentFactory()
        admin = AdminFactory()
        suspend_user(student, actor=admin, reason="Reason.")
        with pytest.raises(AlreadySuspendedError):
            suspend_user(student, actor=admin, reason="Reason again.")

    def test_cannot_reactivate_a_non_suspended_user(self):
        student = StudentFactory()
        admin = AdminFactory()
        with pytest.raises(NotSuspendedError):
            reactivate_user(student, actor=admin)

    def test_suspension_writes_audit_log_and_preserves_historical_data(self):
        student = StudentFactory()
        admin = AdminFactory()
        suspend_user(student, actor=admin, reason="Reason.")
        entry = AuditLog.objects.get(action="user.suspended", target_id=str(student.pk))
        assert entry.actor == admin
        assert entry.metadata["reason"] == "Reason."
        # Suspension never deletes the account.
        assert User.objects.filter(pk=student.pk).exists()


@pytest.mark.django_db
class TestPublishGateEnforcesEmployerEligibility:
    """The pre-existing Employer.can_post_opportunities() method (Phase
    2.1) was defined but never actually enforced anywhere — this is the
    fix, verified directly against the service layer."""

    def test_suspended_employer_cannot_publish(self):
        employer = EmployerFactory(verification_status=Employer.VerificationStatus.SUSPENDED)
        opportunity = make_opportunity(employer, status=Opportunity.Status.DRAFT)
        admin = AdminFactory()
        with pytest.raises(EmployerNotEligibleError):
            transition_opportunity_status(opportunity, Opportunity.Status.PUBLISHED, actor=admin)

    def test_pending_employer_cannot_publish(self):
        employer = EmployerFactory(verification_status=Employer.VerificationStatus.PENDING)
        opportunity = make_opportunity(employer, status=Opportunity.Status.DRAFT)
        with pytest.raises(EmployerNotEligibleError):
            transition_opportunity_status(
                opportunity, Opportunity.Status.PUBLISHED, actor=employer.owner
            )

    def test_verified_employer_can_publish(self):
        employer = EmployerFactory(verification_status=Employer.VerificationStatus.VERIFIED)
        opportunity = make_opportunity(employer, status=Opportunity.Status.DRAFT)
        transition_opportunity_status(
            opportunity, Opportunity.Status.PUBLISHED, actor=employer.owner
        )
        opportunity.refresh_from_db()
        assert opportunity.status == Opportunity.Status.PUBLISHED

    def test_suspended_employer_cannot_reopen_a_paused_opportunity(self):
        employer = EmployerFactory()
        opportunity = make_opportunity(employer, status=Opportunity.Status.PAUSED)
        employer.verification_status = Employer.VerificationStatus.SUSPENDED
        employer.save(update_fields=["verification_status"])
        with pytest.raises(EmployerNotEligibleError):
            transition_opportunity_status(
                opportunity, Opportunity.Status.PUBLISHED, actor=employer.owner
            )


# --- Public discovery safety ---


@pytest.mark.django_db
class TestPublicDiscoveryExcludesDisabledOpportunities:
    def test_disabled_opportunity_excluded_from_published_queryset(self):
        employer = EmployerFactory()
        visible = make_opportunity(employer, title="Visible Role")
        hidden = make_opportunity(employer, title="Hidden Role", is_disabled_by_staff=True)

        ids = set(queries.opportunity_queue(disabled=False).values_list("id", flat=True))
        assert hidden.pk not in ids
        assert visible.pk in ids

        from opportunities.queries import published_queryset

        published_ids = set(published_queryset().values_list("id", flat=True))
        assert hidden.pk not in published_ids
        assert visible.pk in published_ids

    def test_disabled_opportunity_excluded_from_public_list_api(self):
        employer = EmployerFactory()
        hidden = make_opportunity(employer, is_disabled_by_staff=True)
        client = APIClient()
        response = client.get(reverse("api-opportunity-list"))
        assert response.status_code == status.HTTP_200_OK
        ids = {row["id"] for row in response.data["results"]}
        assert hidden.pk not in ids

    def test_disabled_opportunity_404s_on_public_detail_api(self):
        employer = EmployerFactory()
        hidden = make_opportunity(employer, is_disabled_by_staff=True)
        client = APIClient()
        response = client.get(reverse("api-opportunity-detail", args=[hidden.pk]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_disabled_opportunity_404s_on_public_detail_web(self, client):
        employer = EmployerFactory()
        hidden = make_opportunity(employer, is_disabled_by_staff=True)
        response = client.get(reverse("opportunity-detail", args=[hidden.pk]))
        assert response.status_code == 404

    def test_disabled_opportunity_excluded_from_public_list_web(self, client):
        employer = EmployerFactory()
        make_opportunity(employer, title="Hidden Role", is_disabled_by_staff=True)
        response = client.get(reverse("opportunity-browse"))
        assert response.status_code == 200
        assert b"Hidden Role" not in response.content

    def test_cannot_apply_to_disabled_opportunity_via_api_direct_url(self):
        employer = EmployerFactory()
        hidden = make_opportunity(employer, is_disabled_by_staff=True)
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(
            reverse("api-opportunity-apply", args=[hidden.pk]), {"cover_letter": "Hi"}
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_cannot_apply_to_disabled_opportunity_via_web_direct_url(self, client):
        employer = EmployerFactory()
        hidden = make_opportunity(employer, is_disabled_by_staff=True)
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("opportunity-apply", args=[hidden.pk]))
        assert response.status_code == 404


# --- Talent discovery suspension gate ---


@pytest.mark.django_db
class TestTalentDiscoverySuspendedEmployerBlocked:
    def test_suspended_employer_blocked_from_talent_discovery_api(self):
        employer = EmployerFactory(verification_status=Employer.VerificationStatus.SUSPENDED)
        client = authed_client(employer.owner)
        response = client.get(reverse("api-talent-discover"))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_verified_employer_not_blocked_from_talent_discovery_api(self):
        employer = EmployerFactory(verification_status=Employer.VerificationStatus.VERIFIED)
        client = authed_client(employer.owner)
        response = client.get(reverse("api-talent-discover"))
        assert response.status_code == status.HTTP_200_OK

    def test_suspended_employer_blocked_from_talent_discovery_web(self, client):
        employer = EmployerFactory(verification_status=Employer.VerificationStatus.SUSPENDED)
        client.force_login(employer.owner)
        response = client.get(reverse("talent-discover"))
        assert response.status_code == 302


# --- Suspended user actually loses access (not just hidden UI) ---


@pytest.mark.django_db
class TestSuspendedUserLosesAccess:
    def test_suspended_user_token_auth_rejected_on_next_request(self):
        """force_authenticate() bypasses real token authentication, so this
        uses a genuine `Authorization: Token <key>` header — the actual
        code path DRF's TokenAuthentication.authenticate_credentials runs
        on every request, which already rejects `is_active=False` users
        with no changes needed in this phase (see accounts/services.py's
        docstring)."""
        from rest_framework.authtoken.models import Token

        student = StudentFactory()
        token = Token.objects.create(user=student)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")

        response = client.get(reverse("api-my-application-list"))
        assert response.status_code == status.HTTP_200_OK

        admin = AdminFactory()
        suspend_user(student, actor=admin, reason="Reason.")

        response = client.get(reverse("api-my-application-list"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_suspended_user_session_auth_rejected_on_next_request(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("my-applications"))
        assert response.status_code == 200

        admin = AdminFactory()
        suspend_user(student, actor=admin, reason="Reason.")

        response = client.get(reverse("my-applications"))
        assert response.status_code in (302, 403)


# --- Staff API security ---


@pytest.mark.django_db
class TestOperationsAPISecurity:
    ENDPOINTS = [
        "api-admin-dashboard",
        "api-admin-user-list",
        "api-admin-opportunity-list",
        "api-admin-audit-list",
    ]

    def test_anonymous_denied(self):
        client = APIClient()
        for name in self.ENDPOINTS:
            response = client.get(reverse(name))
            assert response.status_code == status.HTTP_401_UNAUTHORIZED, name

    def test_student_denied(self):
        client = authed_client(StudentFactory())
        for name in self.ENDPOINTS:
            response = client.get(reverse(name))
            assert response.status_code == status.HTTP_403_FORBIDDEN, name

    def test_employer_denied(self):
        client = authed_client(EmployerUserFactory())
        for name in self.ENDPOINTS:
            response = client.get(reverse(name))
            assert response.status_code == status.HTTP_403_FORBIDDEN, name

    def test_admin_allowed(self):
        client = authed_client(AdminFactory())
        for name in self.ENDPOINTS:
            response = client.get(reverse(name))
            assert response.status_code == status.HTTP_200_OK, name

    def test_anonymous_denied_on_moderation_actions(self):
        student = StudentFactory()
        opportunity = make_opportunity(EmployerFactory())
        client = APIClient()
        response = client.post(reverse("api-admin-user-action", args=[student.pk, "suspend"]))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        response = client.post(
            reverse("api-admin-opportunity-action", args=[opportunity.pk, "disable"])
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_employer_denied_on_moderation_actions(self):
        student = StudentFactory()
        opportunity = make_opportunity(EmployerFactory())
        client = authed_client(EmployerUserFactory())
        response = client.post(reverse("api-admin-user-action", args=[student.pk, "suspend"]))
        assert response.status_code == status.HTTP_403_FORBIDDEN
        response = client.post(
            reverse("api-admin-opportunity-action", args=[opportunity.pk, "disable"])
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN
        student.refresh_from_db()
        opportunity.refresh_from_db()
        assert student.is_active
        assert not opportunity.is_disabled_by_staff


@pytest.mark.django_db
class TestDashboardAPI:
    def test_dashboard_shape_and_bounded_counts(self):
        EmployerFactory()
        EmployerFactory(verification_status=Employer.VerificationStatus.PENDING)
        client = authed_client(AdminFactory())
        response = client.get(reverse("api-admin-dashboard"))
        assert response.status_code == status.HTTP_200_OK
        assert "health" in response.data
        assert "needs_attention" in response.data
        assert response.data["health"]["employers"]["total"] >= 2


@pytest.mark.django_db
class TestUserModerationAPI:
    def test_suspend_requires_reason(self):
        student = StudentFactory()
        client = authed_client(AdminFactory())
        response = client.post(reverse("api-admin-user-action", args=[student.pk, "suspend"]), {})
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        student.refresh_from_db()
        assert student.is_active

    def test_suspend_then_reactivate(self):
        student = StudentFactory()
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-user-action", args=[student.pk, "suspend"]),
            {"reason": "Policy violation."},
        )
        assert response.status_code == status.HTTP_200_OK
        student.refresh_from_db()
        assert not student.is_active

        response = client.post(reverse("api-admin-user-action", args=[student.pk, "reactivate"]))
        assert response.status_code == status.HTTP_200_OK
        student.refresh_from_db()
        assert student.is_active

    def test_admin_cannot_suspend_self(self):
        admin = AdminFactory()
        client = authed_client(admin)
        response = client.post(
            reverse("api-admin-user-action", args=[admin.pk, "suspend"]), {"reason": "x"}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        admin.refresh_from_db()
        assert admin.is_active

    def test_admin_cannot_suspend_another_admin(self):
        acting_admin = AdminFactory()
        other_admin = AdminFactory()
        client = authed_client(acting_admin)
        response = client.post(
            reverse("api-admin-user-action", args=[other_admin.pk, "suspend"]), {"reason": "x"}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        other_admin.refresh_from_db()
        assert other_admin.is_active

    def test_unknown_action_rejected(self):
        student = StudentFactory()
        client = authed_client(AdminFactory())
        response = client.post(reverse("api-admin-user-action", args=[student.pk, "nuke"]))
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_spoofed_reason_type_does_not_crash(self):
        """A client sending a non-string reason must not 500 — this is
        the "distrust hidden form fields / client-supplied content"
        requirement made concrete."""
        student = StudentFactory()
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-user-action", args=[student.pk, "suspend"]),
            {"reason": ["not", "a", "string"]},
        )
        assert response.status_code in (200, 400)

    def test_filter_by_role_and_search(self):
        StudentFactory(username="alice")
        EmployerUserFactory(username="bob")
        client = authed_client(AdminFactory())
        response = client.get(reverse("api-admin-user-list"), {"role": "student"})
        assert response.status_code == status.HTTP_200_OK
        usernames = {row["username"] for row in response.data["results"]}
        assert "bob" not in usernames

        response = client.get(reverse("api-admin-user-list"), {"q": "alice"})
        usernames = {row["username"] for row in response.data["results"]}
        assert usernames == {"alice"}

    def test_user_serializer_never_exposes_password(self):
        student = StudentFactory()
        client = authed_client(AdminFactory())
        response = client.get(reverse("api-admin-user-list"), {"q": student.username})
        assert "password" not in response.data["results"][0]


@pytest.mark.django_db
class TestOpportunityModerationAPI:
    def test_disable_requires_reason(self):
        opportunity = make_opportunity(EmployerFactory())
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-opportunity-action", args=[opportunity.pk, "disable"]), {}
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_disable_then_restore(self):
        opportunity = make_opportunity(EmployerFactory())
        client = authed_client(AdminFactory())
        response = client.post(
            reverse("api-admin-opportunity-action", args=[opportunity.pk, "disable"]),
            {"reason": "Reported content."},
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["is_disabled_by_staff"] is True

        response = client.post(
            reverse("api-admin-opportunity-action", args=[opportunity.pk, "restore"])
        )
        assert response.status_code == status.HTTP_200_OK
        assert response.data["is_disabled_by_staff"] is False

    def test_disable_twice_conflicts(self):
        opportunity = make_opportunity(EmployerFactory())
        client = authed_client(AdminFactory())
        client.post(
            reverse("api-admin-opportunity-action", args=[opportunity.pk, "disable"]),
            {"reason": "Reason."},
        )
        response = client.post(
            reverse("api-admin-opportunity-action", args=[opportunity.pk, "disable"]),
            {"reason": "Reason."},
        )
        assert response.status_code == status.HTTP_409_CONFLICT

    def test_nonexistent_opportunity_404s_not_500(self):
        client = authed_client(AdminFactory())
        response = client.post(reverse("api-admin-opportunity-action", args=[999999, "disable"]))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_response_never_exposes_student_application_details(self):
        opportunity = make_opportunity(EmployerFactory())
        client = authed_client(AdminFactory())
        response = client.get(reverse("api-admin-opportunity-list"))
        row = next(r for r in response.data["results"] if r["id"] == opportunity.pk)
        assert "applications" not in row
        assert "applicants" not in row


@pytest.mark.django_db
class TestAuditLogAPI:
    def test_lists_and_filters(self):
        opportunity = make_opportunity(EmployerFactory())
        admin = AdminFactory()
        disable_opportunity(opportunity, actor=admin, reason="Reason.")

        client = authed_client(admin)
        response = client.get(reverse("api-admin-audit-list"), {"action": "opportunity.disabled"})
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] >= 1
        assert all(row["action"] == "opportunity.disabled" for row in response.data["results"])

    def test_audit_log_not_exposed_to_non_staff(self):
        client = authed_client(EmployerUserFactory())
        response = client.get(reverse("api-admin-audit-list"))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_audit_log_has_no_write_endpoint(self):
        """Append-only: there is deliberately no PATCH/DELETE view — a
        POST/PUT/DELETE against the list URL must not silently succeed."""
        client = authed_client(AdminFactory())
        response = client.delete(reverse("api-admin-audit-list"))
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        response = client.patch(reverse("api-admin-audit-list"))
        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED


# --- Query budget / scale ---


@pytest.mark.django_db
class TestOperationsQueryBudget:
    def _seed(self, n=60):
        for i in range(n):
            employer = EmployerFactory()
            make_opportunity(employer, title=f"Role {i}")

    def test_dashboard_query_count_is_bounded(self, django_assert_max_num_queries):
        self._seed(60)
        client = authed_client(AdminFactory())
        with django_assert_max_num_queries(20):
            response = client.get(reverse("api-admin-dashboard"))
        assert response.status_code == status.HTTP_200_OK

    def test_opportunity_queue_query_count_is_bounded_regardless_of_page_size(
        self, django_assert_max_num_queries
    ):
        self._seed(60)
        client = authed_client(AdminFactory())
        with django_assert_max_num_queries(10):
            response = client.get(reverse("api-admin-opportunity-list"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] >= 60
        # Only one page's worth of rows is ever serialized.
        assert len(response.data["results"]) <= 25

    def test_user_queue_query_count_is_bounded(self, django_assert_max_num_queries):
        for _ in range(60):
            StudentFactory()
        client = authed_client(AdminFactory())
        with django_assert_max_num_queries(10):
            response = client.get(reverse("api-admin-user-list"))
        assert response.status_code == status.HTTP_200_OK


# --- Notification preference wiring ---


@pytest.mark.django_db
class TestModerationNotificationOptOut:
    def test_employer_can_opt_out_of_account_category(self):
        from notifications.services import get_or_create_preference

        employer = EmployerFactory()
        preference = get_or_create_preference(employer.owner)
        preference.account_enabled = False
        preference.save()

        admin = AdminFactory()
        transition_employer_status(
            employer, Employer.VerificationStatus.SUSPENDED, actor=admin, reason="Reason."
        )
        assert not Notification.objects.filter(recipient=employer.owner).exists()

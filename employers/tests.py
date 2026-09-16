import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from core.factories import AdminFactory, EmployerUserFactory, StudentFactory
from employers.models import Employer
from employers.services import InvalidTransitionError, transition_employer_status


def authed_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
class TestEmployerProfileCreation:
    def test_employer_can_create_company_profile(self):
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        response = client.post(
            reverse("employer-create"),
            {"name": "Acme Corp", "industry": "Software", "location": "Provo, UT"},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["verification_status"] == "pending"
        employer = Employer.objects.get(owner=employer_user)
        assert employer.name == "Acme Corp"

    def test_student_cannot_create_company_profile(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.post(reverse("employer-create"), {"name": "Acme Corp"})
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not Employer.objects.filter(name="Acme Corp").exists()

    def test_employer_cannot_create_second_profile(self):
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        client.post(reverse("employer-create"), {"name": "First Co"})
        response = client.post(reverse("employer-create"), {"name": "Second Co"})
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert Employer.objects.filter(owner=employer_user).count() == 1

    def test_verification_status_cannot_be_set_on_create(self):
        """A client-supplied verification_status must be ignored — only the
        admin action endpoint may change it."""
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        response = client.post(
            reverse("employer-create"),
            {"name": "Sneaky Co", "verification_status": "verified"},
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["verification_status"] == "pending"


@pytest.mark.django_db
class TestEmployerProfileEditing:
    def test_employer_can_view_and_edit_own_profile(self):
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        client.post(reverse("employer-create"), {"name": "Acme Corp"})

        response = client.get(reverse("employer-me"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["name"] == "Acme Corp"

        response = client.patch(reverse("employer-me"), {"name": "Acme Corporation"})
        assert response.status_code == status.HTTP_200_OK
        assert response.data["name"] == "Acme Corporation"

    def test_employer_cannot_self_verify_via_profile_edit(self):
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        client.post(reverse("employer-create"), {"name": "Acme Corp"})

        response = client.patch(reverse("employer-me"), {"verification_status": "verified"})
        assert response.status_code == status.HTTP_200_OK
        employer = Employer.objects.get(owner=employer_user)
        assert employer.verification_status == Employer.VerificationStatus.PENDING

    def test_employer_without_profile_gets_404_on_me(self):
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        response = client.get(reverse("employer-me"))
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_student_cannot_access_employer_me_endpoint(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.get(reverse("employer-me"))
        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestVerificationPermissions:
    def _make_employer(self):
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        create_response = client.post(reverse("employer-create"), {"name": "Acme Corp"})
        return employer_user, create_response.data["id"]

    def test_admin_can_verify_employer(self):
        _, employer_id = self._make_employer()
        admin = AdminFactory()
        client = authed_client(admin)

        response = client.post(reverse("employer-admin-action", args=[employer_id, "verify"]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["verification_status"] == "verified"

        employer = Employer.objects.get(pk=employer_id)
        assert employer.is_verified
        assert employer.verified_by == admin
        assert employer.verified_at is not None

    def test_admin_can_reject_employer(self):
        _, employer_id = self._make_employer()
        admin = AdminFactory()
        client = authed_client(admin)

        response = client.post(reverse("employer-admin-action", args=[employer_id, "reject"]))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["verification_status"] == "rejected"

    def test_employer_cannot_verify_itself(self):
        employer_user, employer_id = self._make_employer()
        client = authed_client(employer_user)

        response = client.post(reverse("employer-admin-action", args=[employer_id, "verify"]))
        assert response.status_code == status.HTTP_403_FORBIDDEN
        employer = Employer.objects.get(pk=employer_id)
        assert employer.verification_status == Employer.VerificationStatus.PENDING

    def test_student_cannot_verify_employer(self):
        _, employer_id = self._make_employer()
        student = StudentFactory()
        client = authed_client(student)

        response = client.post(reverse("employer-admin-action", args=[employer_id, "verify"]))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_unrelated_employer_cannot_verify_another_employer(self):
        _, employer_id = self._make_employer()
        other_employer_user = EmployerUserFactory()
        client = authed_client(other_employer_user)

        response = client.post(reverse("employer-admin-action", args=[employer_id, "verify"]))
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_unauthenticated_cannot_verify_employer(self):
        _, employer_id = self._make_employer()
        client = APIClient()

        response = client.post(reverse("employer-admin-action", args=[employer_id, "verify"]))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_cannot_verify_already_verified_employer(self):
        """An already-verified employer isn't a valid target for 'verify'
        again — the allow-list only permits pending -> verified."""
        _, employer_id = self._make_employer()
        admin = AdminFactory()
        client = authed_client(admin)
        client.post(reverse("employer-admin-action", args=[employer_id, "verify"]))

        response = client.post(reverse("employer-admin-action", args=[employer_id, "verify"]))
        assert response.status_code == status.HTTP_409_CONFLICT

    def test_unknown_action_rejected(self):
        _, employer_id = self._make_employer()
        admin = AdminFactory()
        client = authed_client(admin)

        response = client.post(reverse("employer-admin-action", args=[employer_id, "nuke"]))
        assert response.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.django_db
class TestSuspendedEmployerBehavior:
    def test_suspend_then_restore_cycle(self):
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        create_response = client.post(reverse("employer-create"), {"name": "Acme Corp"})
        employer_id = create_response.data["id"]

        admin = AdminFactory()
        admin_client = authed_client(admin)
        admin_client.post(reverse("employer-admin-action", args=[employer_id, "verify"]))

        response = admin_client.post(
            reverse("employer-admin-action", args=[employer_id, "suspend"]),
            {"reason": "Repeated policy violations reported by students."},
        )
        assert response.status_code == status.HTTP_200_OK
        employer = Employer.objects.get(pk=employer_id)
        assert employer.verification_status == Employer.VerificationStatus.SUSPENDED
        assert not employer.can_post_opportunities()

        response = admin_client.post(
            reverse("employer-admin-action", args=[employer_id, "restore"])
        )
        assert response.status_code == status.HTTP_200_OK
        employer.refresh_from_db()
        assert employer.is_verified
        assert employer.can_post_opportunities()

    def test_cannot_suspend_a_pending_employer(self):
        """suspend is only a valid transition from verified, not pending —
        an employer must be verified before it can be suspended."""
        employer_user = EmployerUserFactory()
        client = authed_client(employer_user)
        create_response = client.post(reverse("employer-create"), {"name": "Acme Corp"})
        employer_id = create_response.data["id"]

        admin = AdminFactory()
        admin_client = authed_client(admin)
        response = admin_client.post(
            reverse("employer-admin-action", args=[employer_id, "suspend"])
        )
        assert response.status_code == status.HTTP_409_CONFLICT


@pytest.mark.django_db
class TestEmployerAdminListing:
    def test_admin_can_list_and_filter_by_status(self):
        pending_user = EmployerUserFactory()
        authed_client(pending_user).post(reverse("employer-create"), {"name": "Pending Co"})

        verified_user = EmployerUserFactory()
        verified_resp = authed_client(verified_user).post(
            reverse("employer-create"), {"name": "Verified Co"}
        )
        admin = AdminFactory()
        admin_client = authed_client(admin)
        admin_client.post(
            reverse("employer-admin-action", args=[verified_resp.data["id"], "verify"])
        )

        response = admin_client.get(reverse("employer-admin-list"), {"status": "verified"})
        assert response.status_code == status.HTTP_200_OK
        names = [item["name"] for item in response.data["results"]]
        assert names == ["Verified Co"]

    def test_non_admin_cannot_list_employers(self):
        student = StudentFactory()
        client = authed_client(student)
        response = client.get(reverse("employer-admin-list"))
        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestTransitionService:
    def test_invalid_transition_raises(self):
        employer_user = EmployerUserFactory()
        employer = Employer.objects.create(owner=employer_user, name="Acme Corp")
        admin = AdminFactory()

        with pytest.raises(InvalidTransitionError):
            transition_employer_status(employer, Employer.VerificationStatus.SUSPENDED, actor=admin)

    def test_audit_log_written_on_transition(self):
        from core.models import AuditLog

        employer_user = EmployerUserFactory()
        employer = Employer.objects.create(owner=employer_user, name="Acme Corp")
        admin = AdminFactory()

        transition_employer_status(employer, Employer.VerificationStatus.VERIFIED, actor=admin)

        log = AuditLog.objects.get(target_type="Employer", target_id=str(employer.pk))
        assert log.actor == admin
        assert log.action == "employer.verified"
        assert log.metadata == {"from": "pending", "to": "verified"}

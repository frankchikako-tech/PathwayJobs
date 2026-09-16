import pytest
from django.urls import reverse

from core.factories import AdminFactory, EmployerFactory, EmployerUserFactory, StudentFactory
from employers.models import Employer
from opportunities.models import Opportunity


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


STAFF_PAGES = [
    "staff-dashboard",
    "staff-users",
    "staff-employers",
    "staff-opportunities",
    "staff-audit-log",
]


@pytest.mark.django_db
class TestStaffWebAccessControl:
    def test_anonymous_redirected_to_login(self, client):
        for name in STAFF_PAGES:
            response = client.get(reverse(name))
            assert response.status_code == 302, name
            assert reverse("login") in response.url, name

    def test_student_gets_403(self, client):
        client.force_login(StudentFactory())
        for name in STAFF_PAGES:
            response = client.get(reverse(name))
            assert response.status_code == 403, name

    def test_employer_gets_403(self, client):
        client.force_login(EmployerUserFactory())
        for name in STAFF_PAGES:
            response = client.get(reverse(name))
            assert response.status_code == 403, name

    def test_admin_gets_200(self, client):
        client.force_login(AdminFactory())
        for name in STAFF_PAGES:
            response = client.get(reverse(name))
            assert response.status_code == 200, name


@pytest.mark.django_db
class TestStaffNavVisibility:
    def test_operations_link_hidden_for_non_admin(self, client):
        client.force_login(StudentFactory())
        response = client.get(reverse("student-dashboard"))
        assert b"Operations" not in response.content

    def test_operations_link_visible_for_admin(self, client):
        admin = AdminFactory()
        client.force_login(admin)
        response = client.get(reverse("staff-dashboard"))
        assert b"Operations" in response.content
        assert b"Audit Log" in response.content


@pytest.mark.django_db
class TestStaffUserModerationWeb:
    def test_suspend_without_reason_shows_error_and_does_not_suspend(self, client):
        student = StudentFactory()
        client.force_login(AdminFactory())
        response = client.post(
            reverse("staff-user-action", args=[student.pk, "suspend"]), {}, follow=True
        )
        assert response.status_code == 200
        student.refresh_from_db()
        assert student.is_active

    def test_suspend_then_reactivate(self, client):
        student = StudentFactory()
        client.force_login(AdminFactory())
        response = client.post(
            reverse("staff-user-action", args=[student.pk, "suspend"]),
            {"reason": "Policy violation."},
            follow=True,
        )
        assert response.status_code == 200
        student.refresh_from_db()
        assert not student.is_active

        response = client.post(
            reverse("staff-user-action", args=[student.pk, "reactivate"]), follow=True
        )
        assert response.status_code == 200
        student.refresh_from_db()
        assert student.is_active

    def test_cannot_suspend_self_via_web(self, client):
        admin = AdminFactory()
        client.force_login(admin)
        client.post(reverse("staff-user-action", args=[admin.pk, "suspend"]), {"reason": "x"})
        admin.refresh_from_db()
        assert admin.is_active


@pytest.mark.django_db
class TestStaffEmployerModerationWeb:
    def test_suspend_then_restore(self, client):
        employer = EmployerFactory()
        client.force_login(AdminFactory())
        response = client.post(
            reverse("staff-employer-action", args=[employer.pk, "suspend"]),
            {"reason": "Reported for policy violations."},
            follow=True,
        )
        assert response.status_code == 200
        employer.refresh_from_db()
        assert employer.verification_status == Employer.VerificationStatus.SUSPENDED

        response = client.post(
            reverse("staff-employer-action", args=[employer.pk, "restore"]), follow=True
        )
        assert response.status_code == 200
        employer.refresh_from_db()
        assert employer.verification_status == Employer.VerificationStatus.VERIFIED


@pytest.mark.django_db
class TestStaffOpportunityModerationWeb:
    def test_disable_then_restore(self, client):
        opportunity = make_opportunity(EmployerFactory())
        client.force_login(AdminFactory())
        response = client.post(
            reverse("staff-opportunity-action", args=[opportunity.pk, "disable"]),
            {"reason": "Reported content."},
            follow=True,
        )
        assert response.status_code == 200
        opportunity.refresh_from_db()
        assert opportunity.is_disabled_by_staff

        response = client.post(
            reverse("staff-opportunity-action", args=[opportunity.pk, "restore"]), follow=True
        )
        assert response.status_code == 200
        opportunity.refresh_from_db()
        assert not opportunity.is_disabled_by_staff

    def test_disable_without_reason_does_not_disable(self, client):
        opportunity = make_opportunity(EmployerFactory())
        client.force_login(AdminFactory())
        client.post(
            reverse("staff-opportunity-action", args=[opportunity.pk, "disable"]), {}, follow=True
        )
        opportunity.refresh_from_db()
        assert not opportunity.is_disabled_by_staff


@pytest.mark.django_db
class TestStaffQueueFiltersWeb:
    def test_user_queue_filters_by_role(self, client):
        StudentFactory(username="filteralice")
        EmployerUserFactory(username="filterbob")
        client.force_login(AdminFactory())
        response = client.get(reverse("staff-users"), {"role": "student"})
        assert response.status_code == 200
        assert b"filteralice" in response.content
        assert b"filterbob" not in response.content

    def test_opportunity_queue_filters_by_disabled(self, client):
        employer = EmployerFactory()
        make_opportunity(employer, title="Visible Queue Role")
        make_opportunity(employer, title="Hidden Queue Role", is_disabled_by_staff=True)
        client.force_login(AdminFactory())
        response = client.get(reverse("staff-opportunities"), {"disabled": "true"})
        assert response.status_code == 200
        assert b"Hidden Queue Role" in response.content
        assert b"Visible Queue Role" not in response.content

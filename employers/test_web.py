import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from core.factories import AdminFactory, EmployerUserFactory, StudentFactory
from employers.models import Employer
from employers.services import transition_employer_status

# Smallest possible valid GIF, used to exercise the ImageField in tests
# without needing a real asset file on disk.
ONE_PIXEL_GIF = (
    b"GIF87a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00,"
    b"\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)


@pytest.mark.django_db
class TestDashboardAccess:
    def test_unauthenticated_redirected_to_login(self, client):
        response = client.get(reverse("dashboard"))
        assert response.status_code == 302
        assert reverse("login") in response.url

    def test_student_gets_403(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("dashboard"))
        assert response.status_code == 403

    def test_admin_gets_403(self, client):
        admin = AdminFactory()
        client.force_login(admin)
        response = client.get(reverse("dashboard"))
        assert response.status_code == 403

    def test_employer_without_profile_redirected_to_create(self, client):
        employer_user = EmployerUserFactory()
        client.force_login(employer_user)
        response = client.get(reverse("dashboard"))
        assert response.status_code == 302
        assert response.url == reverse("company-profile-edit")

    def test_employer_with_profile_sees_dashboard(self, client):
        employer_user = EmployerUserFactory()
        Employer.objects.create(owner=employer_user, name="Acme Corp", industry="Software")
        client.force_login(employer_user)

        response = client.get(reverse("dashboard"))
        assert response.status_code == 200
        assert b"Acme Corp" in response.content
        assert b"Pending" in response.content or b"pending" in response.content.lower()

    def test_suspended_employer_sees_restriction_message(self, client):
        employer_user = EmployerUserFactory()
        employer = Employer.objects.create(owner=employer_user, name="Acme Corp")
        admin = AdminFactory()
        transition_employer_status(employer, Employer.VerificationStatus.VERIFIED, actor=admin)
        transition_employer_status(
            employer, Employer.VerificationStatus.SUSPENDED, actor=admin, reason="Policy violation."
        )

        client.force_login(employer_user)
        response = client.get(reverse("dashboard"))
        assert response.status_code == 200
        assert b"currently restricted" in response.content


@pytest.mark.django_db
class TestDashboardDataIsolation:
    """Mandatory per the Phase 2.2 spec: Employer A must never see Employer
    B's data. The dashboard view derives the employer strictly from
    request.user.employer_profile — there is no company_id anywhere in the
    URL or form data for a client to manipulate."""

    def test_employer_a_cannot_see_employer_b_data(self, client):
        user_a = EmployerUserFactory()
        employer_a = Employer.objects.create(owner=user_a, name="Company A", industry="Retail")
        user_b = EmployerUserFactory()
        employer_b = Employer.objects.create(owner=user_b, name="Company B", industry="Finance")

        admin = AdminFactory()
        transition_employer_status(employer_a, Employer.VerificationStatus.VERIFIED, actor=admin)
        transition_employer_status(employer_b, Employer.VerificationStatus.VERIFIED, actor=admin)

        client.force_login(user_a)
        response = client.get(reverse("dashboard"))

        assert b"Company A" in response.content
        assert b"Company B" not in response.content
        assert b"Retail" in response.content
        assert b"Finance" not in response.content

    def test_employer_cannot_edit_another_employers_profile(self, client):
        user_a = EmployerUserFactory()
        Employer.objects.create(owner=user_a, name="Company A")
        user_b = EmployerUserFactory()
        Employer.objects.create(owner=user_b, name="Company B")

        client.force_login(user_a)
        client.post(reverse("company-profile-edit"), {"name": "Renamed by A"})

        employer_a = Employer.objects.get(owner=user_a)
        employer_b = Employer.objects.get(owner=user_b)
        assert employer_a.name == "Renamed by A"
        assert employer_b.name == "Company B"


@pytest.mark.django_db
class TestProfileCompletenessCalculation:
    def test_only_required_field_set(self):
        user = EmployerUserFactory()
        employer = Employer.objects.create(owner=user, name="Acme Corp")
        assert employer.profile_completeness() == 10

    def test_all_fields_set(self):
        user = EmployerUserFactory()
        employer = Employer.objects.create(
            owner=user,
            name="Acme Corp",
            logo=SimpleUploadedFile("logo.gif", ONE_PIXEL_GIF, content_type="image/gif"),
            description="We build things.",
            website="https://acme.example.com",
            industry="Software",
            company_size=Employer.CompanySize.SMALL,
            location="Provo, UT",
            work_mode=Employer.WorkMode.REMOTE,
            contact_email="hr@acme.example.com",
            contact_phone="+1-555-0100",
        )
        assert employer.profile_completeness() == 100

    def test_partial_fields_set_is_deterministic(self):
        user = EmployerUserFactory()
        employer = Employer.objects.create(
            owner=user, name="Acme Corp", industry="Software", location="Provo, UT"
        )
        # name + industry + location = 3 of 10 tracked fields
        assert employer.profile_completeness() == 30


@pytest.mark.django_db
class TestCompanyProfileEditView:
    def test_get_requires_employer_role(self, client):
        student = StudentFactory()
        client.force_login(student)
        response = client.get(reverse("company-profile-edit"))
        assert response.status_code == 403

    def test_employer_can_create_profile_via_form(self, client):
        employer_user = EmployerUserFactory()
        client.force_login(employer_user)

        response = client.post(reverse("company-profile-edit"), {"name": "New Co"})
        assert response.status_code == 302
        assert response.url == reverse("dashboard")
        assert Employer.objects.filter(owner=employer_user, name="New Co").exists()

    def test_verification_status_cannot_be_injected_via_post(self, client):
        employer_user = EmployerUserFactory()
        client.force_login(employer_user)
        client.post(
            reverse("company-profile-edit"),
            {"name": "New Co", "verification_status": "verified"},
        )
        employer = Employer.objects.get(owner=employer_user)
        assert employer.verification_status == Employer.VerificationStatus.PENDING


@pytest.mark.django_db
class TestDashboardEmptyState:
    def test_new_employer_dashboard_loads_with_no_activity(self, client):
        employer_user = EmployerUserFactory()
        Employer.objects.create(owner=employer_user, name="Brand New Co")
        client.force_login(employer_user)

        response = client.get(reverse("dashboard"))
        assert response.status_code == 200
        assert b"No activity yet" in response.content
        # No disabled/"Coming soon" quick action remains as of Phase 2.8 —
        # "Create Training Program" (the last placeholder) became the real
        # "Create Experience Opportunity" action once real-world experience
        # opportunities shipped; see employers/web_views.py::DashboardView.
        assert b"Create Experience Opportunity" in response.content

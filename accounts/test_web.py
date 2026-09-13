import pytest
from django.urls import reverse

from accounts.models import User
from core.factories import StudentFactory


@pytest.mark.django_db
class TestWebRegistration:
    def test_employer_registration_logs_in_and_redirects_to_profile_setup(self, client):
        response = client.post(
            reverse("register-page"),
            {
                "username": "webemployer",
                "email": "webemployer@example.com",
                "password": "a-strong-password-1",
                "role": "employer",
            },
        )
        assert response.status_code == 302
        assert response.url == reverse("company-profile-edit")
        user = User.objects.get(username="webemployer")
        assert user.role == "employer"
        # logged in: a follow-up request should be authenticated
        me = client.get(reverse("home"))
        assert me.wsgi_request.user.is_authenticated

    def test_student_registration_redirects_home(self, client):
        response = client.post(
            reverse("register-page"),
            {
                "username": "webstudent",
                "email": "webstudent@example.com",
                "password": "a-strong-password-1",
                "role": "student",
            },
        )
        assert response.status_code == 302
        assert response.url == reverse("home")

    def test_weak_password_rerenders_form_with_errors(self, client):
        response = client.post(
            reverse("register-page"),
            {
                "username": "weakwebuser",
                "email": "weak@example.com",
                "password": "123",
                "role": "student",
            },
        )
        assert response.status_code == 200
        assert not User.objects.filter(username="weakwebuser").exists()

    def test_cannot_register_as_admin_via_web_form(self, client):
        response = client.post(
            reverse("register-page"),
            {
                "username": "webadmin",
                "email": "webadmin@example.com",
                "password": "a-strong-password-1",
                "role": "admin",
            },
        )
        assert response.status_code == 200
        assert not User.objects.filter(username="webadmin").exists()


@pytest.mark.django_db
class TestWebLogin:
    def test_valid_login_succeeds(self, client):
        StudentFactory(username="loginuser", password="known-password-1")
        response = client.post(
            reverse("login"), {"username": "loginuser", "password": "known-password-1"}
        )
        assert response.status_code == 302

    def test_invalid_login_rerenders_with_error(self, client):
        response = client.post(reverse("login"), {"username": "nobody", "password": "wrong"})
        assert response.status_code == 200
        assert not response.wsgi_request.user.is_authenticated

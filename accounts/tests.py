import pytest
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from accounts.models import User
from accounts.services import DuplicateEmailError, create_student_user, generate_username_base
from core.factories import StudentFactory


@pytest.mark.django_db
class TestRegistration:
    def test_student_can_register(self):
        client = APIClient()
        response = client.post(
            reverse("register"),
            {
                "first_name": "Frank",
                "middle_name": "Chika",
                "last_name": "Ukeje",
                "email": "student1@example.com",
                "password": "a-strong-password-1",
                "role": "student",
            },
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["user"]["role"] == "student"
        assert response.data["user"]["username"] == "frank_chika_ukeje"
        # No token: the account cannot log in yet — see TestEmailVerification.
        assert "token" not in response.data
        assert response.data["user"]["email_verified"] is False
        user = User.objects.get(username="frank_chika_ukeje")
        assert user.email_verified is False

    def test_employer_can_register(self):
        client = APIClient()
        response = client.post(
            reverse("register"),
            {
                "username": "employer1",
                "email": "employer1@example.com",
                "password": "a-strong-password-1",
                "role": "employer",
            },
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["user"]["role"] == "employer"
        assert response.data["user"]["username"] == "employer1"

    def test_cannot_register_as_admin(self):
        """Admin is not a selectable role on public registration — this
        keeps the highest-privilege role off the self-service API entirely."""
        client = APIClient()
        response = client.post(
            reverse("register"),
            {
                "username": "wannabe-admin",
                "email": "wannabe@example.com",
                "password": "a-strong-password-1",
                "role": "admin",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not User.objects.filter(username="wannabe-admin").exists()

    def test_missing_role_rejected(self):
        client = APIClient()
        response = client.post(
            reverse("register"),
            {"email": "norole@example.com", "password": "a-strong-password-1"},
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_weak_password_rejected_for_student(self):
        client = APIClient()
        response = client.post(
            reverse("register"),
            {
                "first_name": "Weak",
                "last_name": "Pass",
                "email": "weak@example.com",
                "password": "123",
                "role": "student",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not User.objects.filter(email="weak@example.com").exists()

    def test_weak_password_rejected_for_employer(self):
        client = APIClient()
        response = client.post(
            reverse("register"),
            {
                "username": "weakpass",
                "email": "weak2@example.com",
                "password": "123",
                "role": "employer",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert not User.objects.filter(username="weakpass").exists()

    def test_duplicate_email_rejected_for_student(self):
        client = APIClient()
        StudentFactory(email="dupe@example.com")
        response = client.post(
            reverse("register"),
            {
                "first_name": "Someone",
                "last_name": "Else",
                "email": "dupe@example.com",
                "password": "a-strong-password-1",
                "role": "student",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_duplicate_email_rejected_for_employer(self):
        client = APIClient()
        StudentFactory(email="dupe2@example.com")
        response = client.post(
            reverse("register"),
            {
                "username": "someoneelse",
                "email": "dupe2@example.com",
                "password": "a-strong-password-1",
                "role": "employer",
            },
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_student_registration_spoofed_username_ignored(self):
        """StudentRegisterSerializer has no `username` field at all — a
        client POSTing one anyway has it silently ignored, never reaching
        `validated_data`, let alone the created user."""
        client = APIClient()
        response = client.post(
            reverse("register"),
            {
                "first_name": "Spoof",
                "last_name": "Api",
                "email": "spoofapi@example.com",
                "password": "a-strong-password-1",
                "role": "student",
                "username": "totally-different-username",
            },
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["user"]["username"] == "spoof_api"
        assert not User.objects.filter(username="totally-different-username").exists()

    def test_student_registration_duplicate_full_name_gets_suffixed_username(self):
        client = APIClient()
        StudentFactory(username="jane_mary_doe", first_name="Jane", last_name="Doe")
        response = client.post(
            reverse("register"),
            {
                "first_name": "Jane",
                "middle_name": "Mary",
                "last_name": "Doe",
                "email": "jane2@example.com",
                "password": "a-strong-password-1",
                "role": "student",
            },
        )
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["user"]["username"] != "jane_mary_doe"
        assert response.data["user"]["username"].startswith("jane_mary_doe")

    def test_registration_is_rate_limited_after_repeated_attempts(self):
        client = APIClient()
        for i in range(5):
            client.post(
                reverse("register"),
                {
                    "first_name": "Spam",
                    "last_name": str(i),
                    "email": f"apispam{i}@example.com",
                    "password": "a-strong-password-1",
                    "role": "student",
                },
            )

        response = client.post(
            reverse("register"),
            {
                "first_name": "Once",
                "last_name": "More",
                "email": "apioncemore@example.com",
                "password": "a-strong-password-1",
                "role": "student",
            },
        )

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert not User.objects.filter(email="apioncemore@example.com").exists()


@pytest.mark.django_db
class TestUsernameGeneration:
    def test_generate_username_base_normalizes_case_and_separators(self):
        assert generate_username_base("Frank", "Chika", "Ukeje") == "frank_chika_ukeje"

    def test_generate_username_base_skips_blank_middle_name(self):
        assert generate_username_base("Ada", "", "Obi") == "ada_obi"

    def test_generate_username_base_handles_accents(self):
        assert generate_username_base("José", "", "Núñez") == "jose_nunez"

    def test_generate_username_base_handles_punctuation(self):
        assert generate_username_base("Mary Jane", "", "O'Brien") == "mary_jane_o_brien"

    def test_generate_username_base_handles_multiple_spaces(self):
        assert generate_username_base("  Anna   Maria  ", "", "Lopez") == "anna_maria_lopez"

    def test_generate_username_base_never_empty(self):
        assert generate_username_base("", "", "") == "student"

    def test_create_student_user_deterministic_suffix_on_collision(self):
        first = create_student_user(
            first_name="John",
            middle_name="David",
            last_name="Smith",
            email="john1@example.com",
            password="a-strong-password-1",
        )
        second = create_student_user(
            first_name="John",
            middle_name="David",
            last_name="Smith",
            email="john2@example.com",
            password="a-strong-password-1",
        )
        third = create_student_user(
            first_name="John",
            middle_name="David",
            last_name="Smith",
            email="john3@example.com",
            password="a-strong-password-1",
        )
        assert first.username == "john_david_smith"
        assert second.username == "john_david_smith_2"
        assert third.username == "john_david_smith_3"

    def test_create_student_user_rejects_duplicate_email(self):
        StudentFactory(email="taken@example.com")
        with pytest.raises(DuplicateEmailError):
            create_student_user(
                first_name="Someone",
                middle_name="",
                last_name="Else",
                email="taken@example.com",
                password="a-strong-password-1",
            )


@pytest.mark.django_db
class TestMeEndpoint:
    def test_unauthenticated_cannot_access_me(self):
        client = APIClient()
        response = client.get(reverse("me"))
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_authenticated_user_sees_own_data(self):
        user = StudentFactory(username="looked-up-user")
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.get(reverse("me"))
        assert response.status_code == status.HTTP_200_OK
        assert response.data["username"] == "looked-up-user"
        assert response.data["role"] == "student"


@pytest.mark.django_db
class TestAPILogin:
    """`accounts/urls.py`'s `login` name collides with the web login
    page's own `name="login"` (`reverse("login")` resolves to the web
    page — pre-existing, unrelated to this feature) — hardcoding the API
    path directly here rather than fighting that collision."""

    API_LOGIN_URL = "/api/auth/login/"

    def test_verified_user_can_obtain_token(self):
        StudentFactory(username="apiuser", password="known-password-1")
        client = APIClient()
        response = client.post(
            self.API_LOGIN_URL, {"username": "apiuser", "password": "known-password-1"}
        )
        assert response.status_code == status.HTTP_200_OK
        assert "token" in response.data

    def test_unverified_user_cannot_obtain_token(self):
        StudentFactory(
            username="apiunverified", password="known-password-1", email_verified=False
        )
        client = APIClient()
        response = client.post(
            self.API_LOGIN_URL,
            {"username": "apiunverified", "password": "known-password-1"},
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "token" not in response.data

    def test_api_login_is_rate_limited_after_repeated_attempts(self):
        StudentFactory(username="apiratelimited", password="known-password-1")
        client = APIClient()
        for _ in range(10):
            client.post(
                self.API_LOGIN_URL, {"username": "apiratelimited", "password": "wrong"}
            )

        response = client.post(
            self.API_LOGIN_URL,
            {"username": "apiratelimited", "password": "known-password-1"},
        )

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert "token" not in response.data

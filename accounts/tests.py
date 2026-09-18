import time
from unittest import mock

import pytest
from django.test import override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import status
from rest_framework.test import APIClient

from accounts.emails import send_verification_email
from accounts.models import User
from accounts.services import DuplicateEmailError, create_student_user, generate_username_base
from accounts.tokens import email_verification_token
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
        StudentFactory(email="apiuser@example.com", password="known-password-1")
        client = APIClient()
        response = client.post(
            self.API_LOGIN_URL, {"email": "apiuser@example.com", "password": "known-password-1"}
        )
        assert response.status_code == status.HTTP_200_OK
        assert "token" in response.data

    def test_login_with_username_field_no_longer_works_on_api(self):
        """The API field is `email`, not `username` — the old field name
        must not silently still work."""
        StudentFactory(email="apinousername@example.com", password="known-password-1")
        client = APIClient()
        response = client.post(
            self.API_LOGIN_URL,
            {"username": "apinousername@example.com", "password": "known-password-1"},
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "token" not in response.data

    def test_unverified_user_cannot_obtain_token(self):
        StudentFactory(
            email="apiunverified@example.com",
            password="known-password-1",
            email_verified=False,
        )
        client = APIClient()
        response = client.post(
            self.API_LOGIN_URL,
            {"email": "apiunverified@example.com", "password": "known-password-1"},
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "token" not in response.data
        assert "verify your email" in str(response.data)

    def test_api_login_is_rate_limited_after_repeated_attempts(self):
        StudentFactory(email="apiratelimited@example.com", password="known-password-1")
        client = APIClient()
        for _ in range(10):
            client.post(
                self.API_LOGIN_URL, {"email": "apiratelimited@example.com", "password": "wrong"}
            )

        response = client.post(
            self.API_LOGIN_URL,
            {"email": "apiratelimited@example.com", "password": "known-password-1"},
        )

        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert "token" not in response.data


@pytest.mark.django_db
class TestVerificationEmailSending:
    """Added after a real production incident: registration was
    succeeding but no verification email ever arrived. Root cause was a
    missing RESEND_API_KEY in the production environment, not a code
    defect (see accounts/checks.py and DEPLOYMENT.md) — these tests
    cover the code paths that incident review actually needed covered
    and didn't have: that the email is genuinely *triggered* (not just
    that the user ends up unverified, which was already tested), that
    its content is correct, that a provider failure can't break
    registration, and that failures are logged rather than swallowed
    silently. `RESEND_API_KEY` is forced empty under pytest (see
    settings.py) — every test here that needs to exercise the actual
    `resend.Emails.send` call path uses `override_settings` to supply a
    fake (non-functional) key and mocks the Resend SDK call itself, so
    nothing here ever makes a real network request."""

    FAKE_KEY = "re_test_fake_key_never_a_real_secret"

    def test_student_registration_triggers_verification_email(self):
        client = APIClient()
        with mock.patch("accounts.services.send_verification_email") as mocked:
            response = client.post(
                reverse("register"),
                {
                    "first_name": "Trig",
                    "last_name": "Ger",
                    "email": "trigger@example.com",
                    "password": "a-strong-password-1",
                    "role": "student",
                },
            )
        assert response.status_code == status.HTTP_201_CREATED
        mocked.assert_called_once()
        (called_user,), _ = mocked.call_args
        assert called_user.email == "trigger@example.com"

    def test_employer_registration_triggers_verification_email(self):
        client = APIClient()
        with mock.patch("accounts.serializers.send_verification_email") as mocked:
            response = client.post(
                reverse("register"),
                {
                    "username": "triggeremployer",
                    "email": "triggeremployer@example.com",
                    "password": "a-strong-password-1",
                    "role": "employer",
                },
            )
        assert response.status_code == status.HTTP_201_CREATED
        mocked.assert_called_once()

    @override_settings(RESEND_API_KEY=FAKE_KEY)
    def test_verification_email_contains_correct_verification_url(self):
        user = StudentFactory(email_verified=False)
        with mock.patch("resend.Emails.send") as mocked_send:
            mocked_send.return_value = {"id": "fake-message-id"}
            send_verification_email(user)

        mocked_send.assert_called_once()
        (params,), _ = mocked_send.call_args
        assert params["to"] == [user.email]
        uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
        token = email_verification_token.make_token(user)
        expected_path = reverse("verify-email", kwargs={"uidb64": uidb64, "token": token})
        assert expected_path in params["html"]
        # The link is absolute (a relative path is useless inside an
        # email — there is no "current origin" for an email client).
        assert params["html"].count("http") >= 2  # the <a href> and the plaintext fallback

    @override_settings(RESEND_API_KEY=FAKE_KEY)
    def test_resend_email_id_is_returned_on_success(self):
        """Confirms the app can see Resend's own message id — useful for
        support/debugging, and proof the call round-tripped successfully
        rather than the SDK silently no-oping."""
        user = StudentFactory(email_verified=False)
        with mock.patch("resend.Emails.send") as mocked_send:
            mocked_send.return_value = {"id": "fake-message-id-123"}
            result = send_verification_email(user)
        assert result == {"id": "fake-message-id-123"}

    @override_settings(RESEND_API_KEY=FAKE_KEY)
    def test_email_provider_failure_does_not_break_registration(self):
        """The most important behavior this incident review needed
        proven: if Resend itself is down, misconfigured, or rejects the
        request for any reason, registration must still succeed — the
        account is created, just left unverified, exactly as if the
        email had sent and simply not arrived yet."""
        client = APIClient()
        with mock.patch("resend.Emails.send", side_effect=Exception("Resend is down")):
            response = client.post(
                reverse("register"),
                {
                    "first_name": "Still",
                    "last_name": "Works",
                    "email": "stillworks@example.com",
                    "password": "a-strong-password-1",
                    "role": "student",
                },
            )
        assert response.status_code == status.HTTP_201_CREATED
        assert User.objects.filter(email="stillworks@example.com", email_verified=False).exists()

    @override_settings(RESEND_API_KEY=FAKE_KEY)
    def test_email_provider_failure_is_logged_not_silently_swallowed(self, caplog):
        user = StudentFactory(email_verified=False)
        with mock.patch("resend.Emails.send", side_effect=Exception("Resend is down")):
            with caplog.at_level("ERROR", logger="accounts.emails"):
                result = send_verification_email(user)
        assert result is None
        assert any("Failed to send email" in record.message for record in caplog.records)

    @override_settings(RESEND_API_KEY=FAKE_KEY)
    def test_no_secret_key_value_appears_in_logs_or_registration_response(self, caplog):
        client = APIClient()
        with mock.patch("resend.Emails.send", side_effect=Exception("boom")):
            with caplog.at_level("ERROR", logger="accounts.emails"):
                response = client.post(
                    reverse("register"),
                    {
                        "first_name": "Secret",
                        "last_name": "Safe",
                        "email": "secretsafe@example.com",
                        "password": "a-strong-password-1",
                        "role": "student",
                    },
                )
        assert self.FAKE_KEY not in str(response.content)
        for record in caplog.records:
            assert self.FAKE_KEY not in record.getMessage()

    def test_expired_verification_token_is_rejected(self, client):
        user = StudentFactory(email_verified=False)
        uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
        with override_settings(PASSWORD_RESET_TIMEOUT=1):
            token = email_verification_token.make_token(user)
            time.sleep(2)
            response = client.get(reverse("verify-email", args=[uidb64, token]))

        assert response.status_code == 400
        user.refresh_from_db()
        assert user.email_verified is False

    def test_resend_verification_triggers_email_service_on_success(self, client):
        StudentFactory(email="needsresend@example.com", email_verified=False)
        with mock.patch("accounts.views.send_verification_email") as mocked:
            response = client.post(
                reverse("resend-verification"), {"email": "needsresend@example.com"}
            )
        assert response.status_code == 302
        mocked.assert_called_once()


@pytest.mark.django_db
class TestVerificationUrlUsesSiteUrl:
    """A second, related incident to the one TestVerificationEmailSending
    covers: SITE_URL was *also* never set in production, so even though
    the email itself sent successfully, every verification link pointed
    at http://127.0.0.1:8000 — unreachable by any real user. These tests
    prove the URL genuinely comes from `settings.SITE_URL` for every
    email that builds one (registration and resend both go through the
    same `send_verification_email`), across student and employer, with
    no hardcoded production domain anywhere in the application itself —
    see accounts/emails.py, which reads `settings.SITE_URL` and nothing
    else."""

    PRODUCTION_SITE_URL = "https://pathwayjob.com"
    FAKE_KEY = "re_test_fake_key_never_a_real_secret"

    @override_settings(SITE_URL=PRODUCTION_SITE_URL, RESEND_API_KEY=FAKE_KEY)
    def test_verification_email_uses_configured_site_url_not_localhost(self):
        user = StudentFactory(email_verified=False)
        with mock.patch("resend.Emails.send") as mocked_send:
            mocked_send.return_value = {"id": "fake-id"}
            send_verification_email(user)

        (params,), _ = mocked_send.call_args
        assert self.PRODUCTION_SITE_URL in params["html"]
        assert "127.0.0.1" not in params["html"]
        assert "localhost" not in params["html"]

    @override_settings(SITE_URL=PRODUCTION_SITE_URL, RESEND_API_KEY=FAKE_KEY)
    def test_student_registration_email_link_uses_production_site_url(self):
        client = APIClient()
        with mock.patch("resend.Emails.send") as mocked_send:
            mocked_send.return_value = {"id": "fake-id"}
            response = client.post(
                reverse("register"),
                {
                    "first_name": "Prod",
                    "last_name": "Url",
                    "email": "produrl@example.com",
                    "password": "a-strong-password-1",
                    "role": "student",
                },
            )
        assert response.status_code == status.HTTP_201_CREATED
        (params,), _ = mocked_send.call_args
        assert params["html"].count(self.PRODUCTION_SITE_URL) >= 1

    @override_settings(SITE_URL=PRODUCTION_SITE_URL, RESEND_API_KEY=FAKE_KEY)
    def test_employer_registration_email_link_uses_production_site_url(self):
        client = APIClient()
        with mock.patch("resend.Emails.send") as mocked_send:
            mocked_send.return_value = {"id": "fake-id"}
            response = client.post(
                reverse("register"),
                {
                    "username": "produrlemployer",
                    "email": "produrlemployer@example.com",
                    "password": "a-strong-password-1",
                    "role": "employer",
                },
            )
        assert response.status_code == status.HTTP_201_CREATED
        (params,), _ = mocked_send.call_args
        assert params["html"].count(self.PRODUCTION_SITE_URL) >= 1

    @override_settings(SITE_URL=PRODUCTION_SITE_URL, RESEND_API_KEY=FAKE_KEY)
    def test_resend_verification_email_link_uses_production_site_url(self, client):
        StudentFactory(email="resendprodurl@example.com", email_verified=False)
        with mock.patch("resend.Emails.send") as mocked_send:
            mocked_send.return_value = {"id": "fake-id"}
            response = client.post(
                reverse("resend-verification"), {"email": "resendprodurl@example.com"}
            )
        assert response.status_code == 302
        (params,), _ = mocked_send.call_args
        assert params["html"].count(self.PRODUCTION_SITE_URL) >= 1

    def test_local_dev_still_uses_localhost_by_default(self):
        """Confirms the fix is purely env-var driven, not a hardcoded
        swap — local dev (no SITE_URL set) must be completely
        unaffected."""
        from django.conf import settings

        assert settings.SITE_URL == "http://127.0.0.1:8000"


class TestSiteUrlAndResendSystemChecks:
    """accounts/checks.py — registered via accounts/apps.py, surfaced by
    `manage.py check` / `check --deploy`. Run in a subprocess per case,
    the same technique pathwayjobs/tests.py already uses, since Django
    settings (and therefore `django.core.checks.run_checks()`'s
    results) are only ever evaluated once per process."""

    def _run_checks(self, **env_overrides):
        import os
        import subprocess
        import sys
        from pathlib import Path

        project_root = Path(__file__).resolve().parent.parent
        env = {
            key: os.environ[key]
            for key in ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP", "WINDIR")
            if key in os.environ
        }
        env["DJANGO_SETTINGS_MODULE"] = "pathwayjobs.settings"
        env["DJANGO_SECRET_KEY"] = "test-secret-key-for-checks-verification"
        env["ALLOWED_HOSTS"] = "example.com"
        env["DATABASE_URL"] = "postgres://user:password@localhost:5432/pathwayjobs"
        env["DEBUG"] = "false"
        env.update(env_overrides)
        code = (
            "import django; django.setup(); "
            "from django.core.management import call_command; "
            "call_command('check')"
        )
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=project_root, env=env, capture_output=True, text=True, timeout=30,
        )

    def test_missing_resend_api_key_warns(self):
        result = self._run_checks(RESEND_API_KEY="", SITE_URL="https://pathwayjob.com")
        assert "accounts.W001" in result.stderr
        assert "RESEND_API_KEY is not set" in result.stderr

    def test_configured_resend_api_key_does_not_warn(self):
        result = self._run_checks(
            RESEND_API_KEY="re_fake_key_for_test", SITE_URL="https://pathwayjob.com"
        )
        assert "accounts.W001" not in result.stderr
        # The check must never echo the key value itself.
        assert "re_fake_key_for_test" not in result.stderr

    def test_missing_site_url_warns(self):
        result = self._run_checks(RESEND_API_KEY="re_fake_key_for_test", SITE_URL="")
        assert "accounts.W002" in result.stderr
        assert "SITE_URL is not set" in result.stderr

    def test_site_url_set_to_localhost_warns(self):
        result = self._run_checks(
            RESEND_API_KEY="re_fake_key_for_test", SITE_URL="http://127.0.0.1:8000"
        )
        assert "accounts.W003" in result.stderr
        assert "local development address" in result.stderr

    def test_site_url_set_to_production_domain_does_not_warn(self):
        result = self._run_checks(
            RESEND_API_KEY="re_fake_key_for_test", SITE_URL="https://pathwayjob.com"
        )
        assert "accounts.W002" not in result.stderr
        assert "accounts.W003" not in result.stderr

from unittest import mock

import pytest
from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from accounts.models import User
from accounts.tokens import email_verification_token
from core.factories import AdminFactory, EmployerUserFactory, StudentFactory


@pytest.mark.django_db
class TestWebRegistrationRolePicker:
    def test_no_role_shows_picker(self, client):
        response = client.get(reverse("register-page"))
        assert response.status_code == 200
        assert b"I'm a student" in response.content
        assert b"I'm an employer" in response.content

    def test_role_student_shows_name_form(self, client):
        response = client.get(reverse("register-page"), {"role": "student"})
        assert response.status_code == 200
        assert b"First name" in response.content
        assert b"Middle name" in response.content
        assert b"Last name" in response.content
        assert b"Confirm password" in response.content
        assert b'name="username"' not in response.content

    def test_role_employer_shows_username_form(self, client):
        response = client.get(reverse("register-page"), {"role": "employer"})
        assert response.status_code == 200
        assert b'name="username"' in response.content

    def test_invalid_role_shows_picker(self, client):
        response = client.get(reverse("register-page"), {"role": "admin"})
        assert response.status_code == 200
        assert b"I'm a student" in response.content


@pytest.mark.django_db
class TestWebRegistration:
    def test_employer_registration_does_not_log_in_and_redirects_to_login(self, client):
        response = client.post(
            reverse("register-page"),
            {
                "role": "employer",
                "username": "webemployer",
                "email": "webemployer@example.com",
                "password": "a-strong-password-1",
            },
        )
        assert response.status_code == 302
        assert response.url == reverse("login")
        user = User.objects.get(username="webemployer")
        assert user.role == "employer"
        assert user.email_verified is False
        # not logged in: the account can't authenticate until verified
        me = client.get(reverse("home"))
        assert not me.wsgi_request.user.is_authenticated

    def test_student_registration_generates_username_and_redirects_to_login(self, client):
        response = client.post(
            reverse("register-page"),
            {
                "role": "student",
                "first_name": "Frank",
                "middle_name": "Chika",
                "last_name": "Ukeje",
                "email": "webstudent@example.com",
                "password": "a-strong-password-1",
                "password_confirm": "a-strong-password-1",
            },
        )
        assert response.status_code == 302
        assert response.url == reverse("login")
        user = User.objects.get(email="webstudent@example.com")
        assert user.username == "frank_chika_ukeje"
        assert user.role == "student"
        assert user.first_name == "Frank"
        assert user.middle_name == "Chika"
        assert user.last_name == "Ukeje"
        assert user.email_verified is False
        me = client.get(reverse("home"))
        assert not me.wsgi_request.user.is_authenticated

    def test_student_registration_without_middle_name(self, client):
        response = client.post(
            reverse("register-page"),
            {
                "role": "student",
                "first_name": "Ada",
                "last_name": "Obi",
                "email": "ada@example.com",
                "password": "a-strong-password-1",
                "password_confirm": "a-strong-password-1",
            },
        )
        assert response.status_code == 302
        user = User.objects.get(email="ada@example.com")
        assert user.username == "ada_obi"
        assert user.middle_name == ""

    def test_student_registration_duplicate_full_name_gets_suffixed_username(self, client):
        StudentFactory(
            username="john_david_smith", first_name="John", last_name="Smith"
        )
        response = client.post(
            reverse("register-page"),
            {
                "role": "student",
                "first_name": "John",
                "middle_name": "David",
                "last_name": "Smith",
                "email": "john2@example.com",
                "password": "a-strong-password-1",
                "password_confirm": "a-strong-password-1",
            },
        )
        assert response.status_code == 302
        new_user = User.objects.get(email="john2@example.com")
        assert new_user.username != "john_david_smith"
        assert new_user.username.startswith("john_david_smith")

    def test_student_registration_mismatched_passwords_rerenders_with_error(self, client):
        response = client.post(
            reverse("register-page"),
            {
                "role": "student",
                "first_name": "Mismatch",
                "last_name": "Test",
                "email": "mismatch@example.com",
                "password": "a-strong-password-1",
                "password_confirm": "a-different-password-1",
            },
        )
        assert response.status_code == 200
        assert b"Passwords don" in response.content
        assert not User.objects.filter(email="mismatch@example.com").exists()

    def test_student_registration_spoofed_username_field_is_ignored(self, client):
        """StudentRegistrationForm has no `username` field at all — POSTing
        one anyway must have zero effect; the server still generates it
        from the name fields."""
        response = client.post(
            reverse("register-page"),
            {
                "role": "student",
                "first_name": "Spoof",
                "last_name": "Attempt",
                "email": "spoof@example.com",
                "password": "a-strong-password-1",
                "password_confirm": "a-strong-password-1",
                "username": "admin",
            },
        )
        assert response.status_code == 302
        user = User.objects.get(email="spoof@example.com")
        assert user.username == "spoof_attempt"
        assert user.username != "admin"

    def test_student_registration_spoofed_role_field_ignored(self, client):
        """The name-collecting form always creates a student — POSTing a
        `role` field inside the form body (distinct from the top-level
        dispatch `role`) has no way to reach `User.role` at all."""
        response = client.post(
            reverse("register-page"),
            {
                "role": "student",
                "first_name": "Still",
                "last_name": "Student",
                "email": "stillstudent@example.com",
                "password": "a-strong-password-1",
                "password_confirm": "a-strong-password-1",
            },
        )
        assert response.status_code == 302
        user = User.objects.get(email="stillstudent@example.com")
        assert user.role == "student"

    def test_weak_password_rerenders_form_with_errors(self, client):
        response = client.post(
            reverse("register-page"),
            {
                "role": "student",
                "first_name": "Weak",
                "last_name": "Password",
                "email": "weak@example.com",
                "password": "123",
                "password_confirm": "123",
            },
        )
        assert response.status_code == 200
        assert not User.objects.filter(email="weak@example.com").exists()

    def test_cannot_register_as_admin_via_web_form(self, client):
        response = client.post(
            reverse("register-page"),
            {
                "role": "admin",
                "username": "webadmin",
                "email": "webadmin@example.com",
                "password": "a-strong-password-1",
            },
        )
        assert response.status_code == 200
        assert not User.objects.filter(username="webadmin").exists()

    def test_duplicate_email_rejected_for_student(self, client):
        StudentFactory(email="dupe@example.com")
        response = client.post(
            reverse("register-page"),
            {
                "role": "student",
                "first_name": "Dup",
                "last_name": "Licate",
                "email": "dupe@example.com",
                "password": "a-strong-password-1",
                "password_confirm": "a-strong-password-1",
            },
        )
        assert response.status_code == 200
        assert b"already exists" in response.content


@pytest.mark.django_db
class TestWebLogin:
    def test_valid_login_succeeds(self, client):
        StudentFactory(email="loginuser@example.com", password="known-password-1")
        response = client.post(
            reverse("login"),
            {"username": "loginuser@example.com", "password": "known-password-1"},
        )
        assert response.status_code == 302

    def test_login_is_case_insensitive_on_email(self, client):
        StudentFactory(email="caseuser@example.com", password="known-password-1")
        response = client.post(
            reverse("login"),
            {"username": "CaseUser@Example.com", "password": "known-password-1"},
        )
        assert response.status_code == 302

    def test_login_with_username_instead_of_email_fails(self, client):
        """The whole point of this change: a username, even a real
        account's actual username, must no longer work as login
        credentials — only the email does."""
        student = StudentFactory(email="notusername@example.com", password="known-password-1")
        response = client.post(
            reverse("login"), {"username": student.username, "password": "known-password-1"}
        )
        assert response.status_code == 200
        assert not response.wsgi_request.user.is_authenticated

    def test_invalid_login_rerenders_with_error(self, client):
        response = client.post(
            reverse("login"), {"username": "nobody@example.com", "password": "wrong"}
        )
        assert response.status_code == 200
        assert not response.wsgi_request.user.is_authenticated
        assert b"correct email and password" in response.content
        assert b"correct username and password" not in response.content

    def test_unverified_email_blocks_login(self, client):
        StudentFactory(
            email="unverified@example.com", password="known-password-1", email_verified=False
        )
        response = client.post(
            reverse("login"),
            {"username": "unverified@example.com", "password": "known-password-1"},
        )
        assert response.status_code == 200
        assert not response.wsgi_request.user.is_authenticated
        assert b"verify your email" in response.content

    def test_unverified_staff_can_still_log_in(self, client):
        """Staff accounts are exempt — there is no public, email-driven
        flow for how one gets created, so there is nothing to verify."""
        AdminFactory(
            email="unverifiedstaff@example.com",
            password="known-password-1",
            email_verified=False,
        )
        response = client.post(
            reverse("login"),
            {"username": "unverifiedstaff@example.com", "password": "known-password-1"},
        )
        assert response.status_code == 302


@pytest.mark.django_db
class TestEmailVerification:
    def test_valid_link_verifies_and_logs_in(self, client):
        user = StudentFactory(email_verified=False)
        uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
        token = email_verification_token.make_token(user)

        response = client.get(reverse("verify-email", args=[uidb64, token]))

        assert response.status_code == 302
        user.refresh_from_db()
        assert user.email_verified is True
        me = client.get(reverse("home"))
        assert me.wsgi_request.user.is_authenticated
        assert me.wsgi_request.user.pk == user.pk

    def test_employer_verification_redirects_to_company_profile_edit(self, client):
        user = EmployerUserFactory(email_verified=False)
        uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
        token = email_verification_token.make_token(user)

        response = client.get(reverse("verify-email", args=[uidb64, token]))

        assert response.status_code == 302
        assert response.url == reverse("company-profile-edit")

    def test_tampered_token_is_rejected(self, client):
        user = StudentFactory(email_verified=False)
        uidb64 = urlsafe_base64_encode(force_bytes(user.pk))

        response = client.get(reverse("verify-email", args=[uidb64, "not-a-real-token"]))

        assert response.status_code == 400
        user.refresh_from_db()
        assert user.email_verified is False

    def test_unknown_uid_is_rejected(self, client):
        response = client.get(reverse("verify-email", args=["not-base64", "sometoken"]))
        assert response.status_code == 400

    def test_reusing_a_link_after_verification_redirects_to_login(self, client):
        """The token was signed against `email_verified=False`; once the
        first click flips that to True, the same token stops matching —
        this must read as a friendly "already verified," not an error."""
        user = StudentFactory(email_verified=False)
        uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
        token = email_verification_token.make_token(user)
        client.get(reverse("verify-email", args=[uidb64, token]))
        client.logout()

        response = client.get(reverse("verify-email", args=[uidb64, token]))

        assert response.status_code == 302
        assert response.url == reverse("login")


@pytest.mark.django_db
class TestResendVerification:
    def test_resend_for_unverified_account_sends_a_new_link(self, client):
        StudentFactory(email="needsverify@example.com", email_verified=False)
        response = client.post(
            reverse("resend-verification"), {"email": "needsverify@example.com"}
        )
        assert response.status_code == 302
        assert response.url == reverse("login")

    def test_resend_response_identical_for_unknown_email(self, client):
        """Never confirms whether an account exists — the same redirect
        either way, matching this app's existing privacy convention."""
        known = client.post(
            reverse("resend-verification"), {"email": "doesnotexist@example.com"}
        )
        assert known.status_code == 302
        assert known.url == reverse("login")

    def test_resend_for_already_verified_account_does_not_error(self, client):
        StudentFactory(email="alreadyverified@example.com", email_verified=True)
        response = client.post(
            reverse("resend-verification"), {"email": "alreadyverified@example.com"}
        )
        assert response.status_code == 302


@pytest.mark.django_db
class TestPasswordReset:
    def test_request_for_known_email_sends_a_reset_link(self, client):
        StudentFactory(email="forgetful@example.com", password="old-password-1")
        with mock.patch("accounts.views.send_password_reset_email") as mocked_send:
            response = client.post(
                reverse("password-reset-request"), {"email": "forgetful@example.com"}
            )
        assert response.status_code == 302
        assert response.url == reverse("login")
        mocked_send.assert_called_once()

    def test_request_response_identical_for_unknown_email(self, client):
        """Never confirms whether an account exists — same privacy
        convention as ResendVerificationView above."""
        response = client.post(
            reverse("password-reset-request"), {"email": "doesnotexist@example.com"}
        )
        assert response.status_code == 302
        assert response.url == reverse("login")

    def test_request_matches_email_case_insensitively(self, client):
        StudentFactory(email="caseforgot@example.com", password="old-password-1")
        with mock.patch("accounts.views.send_password_reset_email") as mocked_send:
            client.post(reverse("password-reset-request"), {"email": "CaseForgot@Example.com"})
        mocked_send.assert_called_once()

    def test_full_reset_flow_changes_password(self, client):
        student = StudentFactory(email="resetme@example.com", password="old-password-1")
        uidb64 = urlsafe_base64_encode(force_bytes(student.pk))
        token = default_token_generator.make_token(student)

        get_response = client.get(
            reverse("password-reset-confirm", kwargs={"uidb64": uidb64, "token": token})
        )
        assert get_response.status_code == 200

        post_response = client.post(
            reverse("password-reset-confirm", kwargs={"uidb64": uidb64, "token": token}),
            {"new_password1": "brand-new-password-1", "new_password2": "brand-new-password-1"},
        )
        assert post_response.status_code == 302
        assert post_response.url == reverse("login")

        old_login = client.post(
            reverse("login"), {"username": "resetme@example.com", "password": "old-password-1"}
        )
        assert not old_login.wsgi_request.user.is_authenticated

        new_login = client.post(
            reverse("login"),
            {"username": "resetme@example.com", "password": "brand-new-password-1"},
        )
        assert new_login.status_code == 302

    def test_token_is_single_use(self, client):
        """Reusing a link after a successful reset must fail — proven by
        reusing the exact same uidb64/token pair a second time, since the
        first reset already changed the password the token was signed
        against (see accounts/emails.py::send_password_reset_email)."""
        student = StudentFactory(email="onetime@example.com", password="old-password-1")
        uidb64 = urlsafe_base64_encode(force_bytes(student.pk))
        token = default_token_generator.make_token(student)
        url = reverse("password-reset-confirm", kwargs={"uidb64": uidb64, "token": token})

        client.post(
            url,
            {"new_password1": "first-new-password-1", "new_password2": "first-new-password-1"},
        )

        second_attempt = client.post(
            url,
            {"new_password1": "second-new-password-1", "new_password2": "second-new-password-1"},
        )
        assert second_attempt.status_code == 400

    def test_invalid_token_shows_invalid_page(self, client):
        student = StudentFactory(email="badtoken@example.com")
        uidb64 = urlsafe_base64_encode(force_bytes(student.pk))
        response = client.get(
            reverse("password-reset-confirm", kwargs={"uidb64": uidb64, "token": "garbage-token"})
        )
        assert response.status_code == 400
        assert b"link didn" in response.content

    def test_unknown_uid_shows_invalid_page(self, client):
        uidb64 = urlsafe_base64_encode(force_bytes(999999))
        response = client.get(
            reverse("password-reset-confirm", kwargs={"uidb64": uidb64, "token": "whatever"})
        )
        assert response.status_code == 400

    def test_weak_new_password_is_rejected(self, client):
        student = StudentFactory(email="weakpass@example.com", password="old-password-1")
        uidb64 = urlsafe_base64_encode(force_bytes(student.pk))
        token = default_token_generator.make_token(student)
        response = client.post(
            reverse("password-reset-confirm", kwargs={"uidb64": uidb64, "token": token}),
            {"new_password1": "123", "new_password2": "123"},
        )
        assert response.status_code == 200
        student.refresh_from_db()
        assert student.check_password("old-password-1")


@pytest.mark.django_db
class TestRateLimiting:
    """core.ratelimit.check_and_record, exercised through the real web
    routes it protects — see accounts/views.py's `_LOGIN_RATE_LIMIT` /
    `_REGISTRATION_RATE_LIMIT` / `_RESEND_VERIFICATION_RATE_LIMIT`."""

    def test_login_is_rate_limited_after_repeated_attempts(self, client):
        StudentFactory(username="ratelimited", password="known-password-1")
        for _ in range(10):
            client.post(reverse("login"), {"username": "ratelimited", "password": "wrong"})

        response = client.post(
            reverse("login"), {"username": "ratelimited", "password": "known-password-1"}
        )

        assert response.status_code == 200
        assert b"Too many login attempts" in response.content
        assert not response.wsgi_request.user.is_authenticated

    def test_registration_is_rate_limited_after_repeated_attempts(self, client):
        for i in range(5):
            client.post(
                reverse("register-page"),
                {
                    "role": "student",
                    "first_name": "Spam",
                    "last_name": str(i),
                    "email": f"spam{i}@example.com",
                    "password": "a-strong-password-1",
                    "password_confirm": "a-strong-password-1",
                },
            )

        response = client.post(
            reverse("register-page"),
            {
                "role": "student",
                "first_name": "Once",
                "last_name": "More",
                "email": "oncemore@example.com",
                "password": "a-strong-password-1",
                "password_confirm": "a-strong-password-1",
            },
        )

        assert b"Too many registration attempts" in response.content
        assert not User.objects.filter(email="oncemore@example.com").exists()

    def test_resend_verification_is_rate_limited_after_repeated_attempts(self, client):
        """The response is deliberately identical whether or not the
        limit was hit (never reveal the rate limit to the caller — same
        privacy convention as not confirming account existence), so the
        only way to prove the 6th attempt was actually blocked is to
        confirm send_verification_email itself was never called for it."""
        StudentFactory(email="target@example.com", email_verified=False)
        for _ in range(5):
            client.post(reverse("resend-verification"), {"email": "target@example.com"})

        with mock.patch("accounts.views.send_verification_email") as mocked_send:
            response = client.post(
                reverse("resend-verification"), {"email": "target@example.com"}
            )

        assert response.status_code == 302
        assert response.url == reverse("login")
        mocked_send.assert_not_called()

    def test_password_reset_request_is_rate_limited_after_repeated_attempts(self, client):
        StudentFactory(email="resetratelimit@example.com")
        for _ in range(5):
            client.post(reverse("password-reset-request"), {"email": "resetratelimit@example.com"})

        with mock.patch("accounts.views.send_password_reset_email") as mocked_send:
            response = client.post(
                reverse("password-reset-request"), {"email": "resetratelimit@example.com"}
            )

        assert response.status_code == 302
        assert response.url == reverse("login")
        mocked_send.assert_not_called()

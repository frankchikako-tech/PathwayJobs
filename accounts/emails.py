import logging

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .tokens import email_verification_token

logger = logging.getLogger(__name__)


def _send(*, to, subject, html):
    """Shared Resend send, with the one guard/error-handling policy every
    transactional email in this app follows: never raise — a failed or
    skipped send must never break the request that triggered it — and
    never make a real network call unless `settings.RESEND_API_KEY` is
    actually configured (empty in local dev/test; forced empty under
    pytest regardless of what .env has, see settings.py).

    Both outcomes are logged — not just failures. A prior incident (see
    accounts/checks.py) was registration silently producing no email
    with nothing anywhere recording *why*; logging the successful case
    too (Resend's own message id, never the API key or the email body)
    is what makes "did this actually attempt to send, and did Resend
    accept it" answerable from production logs alone, without needing
    to reproduce the issue."""
    if not settings.RESEND_API_KEY:
        logger.warning(
            "Skipped sending email (%s) to %s: RESEND_API_KEY is not configured.", subject, to
        )
        return None

    try:
        import resend

        resend.api_key = settings.RESEND_API_KEY
        result = resend.Emails.send(
            {
                "from": "PathwayJobs <welcome@pathwayjob.com>",
                "to": [to],
                "subject": subject,
                "html": html,
            }
        )
        logger.info(
            "Sent email (%s) to %s (Resend id: %s)",
            subject, to, result.get("id") if hasattr(result, "get") else None,
        )
        return result
    except Exception:
        logger.exception("Failed to send email (%s) to %s", subject, to)
        return None


def send_welcome_email(user_email, user_name):
    """Sent once — after email verification succeeds (see
    accounts/views.py::VerifyEmailView), not at raw registration, since
    "welcome aboard" only makes sense once registration is actually
    complete."""
    return _send(
        to=user_email,
        subject="Welcome to PathwayJobs!",
        html=(
            f"<strong>Hi {user_name},</strong>"
            "<p>Welcome to PathwayJobs! We're excited to have you on board.</p>"
        ),
    )


def send_verification_email(user):
    """Sent at registration, for every new self-registered account (see
    accounts/services.py::create_student_user and the employer
    form/serializer `save`/`create`). The link encodes the user's pk
    (base64, the same `uidb64` pattern Django's own password reset flow
    uses) and a signed, single-use token (accounts/tokens.py) — nothing
    is stored server-side to make this work or to expire it."""
    uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
    token = email_verification_token.make_token(user)
    path = reverse("verify-email", kwargs={"uidb64": uidb64, "token": token})
    verify_url = f"{settings.SITE_URL.rstrip('/')}{path}"

    return _send(
        to=user.email,
        subject="Verify your email — PathwayJobs",
        html=(
            f"<strong>Hi {user.full_name},</strong>"
            "<p>Thanks for registering with PathwayJobs. Please confirm this is your "
            f'email address by clicking the link below: <a href="{verify_url}">'
            "Verify my email</a></p>"
            "<p>If the link doesn't work, copy and paste this URL into your browser:</p>"
            f"<p>{verify_url}</p>"
            "<p>You won't be able to log in until your email is verified. If you "
            "didn't create a PathwayJobs account, you can safely ignore this email.</p>"
        ),
    )


def send_password_reset_email(user):
    """Sent when a user requests a password reset (accounts/views.py::
    PasswordResetRequestView). Uses Django's own PasswordResetTokenGenerator
    rather than the app's EmailVerificationTokenGenerator above — its hash
    already includes the password field, so the token is invalidated
    automatically the moment it's used (the reset itself changes the
    password), with nothing extra to track or expire by hand.
    settings.PASSWORD_RESET_TIMEOUT (Django's own default: 3 days) bounds
    how long an unused link stays valid."""
    uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    path = reverse("password-reset-confirm", kwargs={"uidb64": uidb64, "token": token})
    reset_url = f"{settings.SITE_URL.rstrip('/')}{path}"

    return _send(
        to=user.email,
        subject="Reset your password — PathwayJobs",
        html=(
            f"<strong>Hi {user.full_name},</strong>"
            "<p>We received a request to reset your PathwayJobs password. Click the "
            f'link below to choose a new one: <a href="{reset_url}">Reset my password'
            "</a></p>"
            "<p>If the link doesn't work, copy and paste this URL into your browser:</p>"
            f"<p>{reset_url}</p>"
            "<p>This link expires in a few days. If you didn't request a password "
            "reset, you can safely ignore this email — your password won't be "
            "changed.</p>"
        ),
    )

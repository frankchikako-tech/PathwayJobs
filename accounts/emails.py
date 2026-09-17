import logging

from django.conf import settings

logger = logging.getLogger(__name__)


def send_welcome_email(user_email, user_name):
    """Best-effort registration welcome email via Resend. Never raises —
    a failed or skipped send must never break registration itself, which
    is why every failure mode here (no API key configured, a network
    error, Resend rejecting the request) just logs and returns None
    instead of propagating. Disabled by default: `settings.RESEND_API_KEY`
    is empty unless explicitly set (see .env.example), so local dev/test
    never makes a real network call."""
    if not settings.RESEND_API_KEY:
        return None

    try:
        import resend

        resend.api_key = settings.RESEND_API_KEY
        params = {
            # resend.dev works for testing before a sending domain is verified.
            "from": "onboarding@resend.dev",
            "to": [user_email],
            "subject": "Welcome to PathwayJobs!",
            "html": (
                f"<strong>Hi {user_name},</strong>"
                "<p>Welcome aboard! We are excited to help you find your next opportunity.</p>"
            ),
        }
        return resend.Emails.send(params)
    except Exception:
        logger.exception("Failed to send welcome email to %s", user_email)
        return None

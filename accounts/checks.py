"""Django system checks (see `manage.py check` / `check --deploy`) for
the registration-email configuration specifically — added after a real
production incident: users were registering successfully but never
receiving a verification email, with nothing anywhere reporting *why*.

Root cause was a missing environment variable, not a code defect: see
accounts/emails.py — `send_verification_email` deliberately no-ops
(logs nothing, raises nothing) whenever `settings.RESEND_API_KEY` is
empty, which is exactly correct for local dev/test (never make a real
network call without an explicit key) but was *silently* also true in
production, because `RESEND_API_KEY` was never actually set there.
DEPLOYMENT.md's environment-variable checklist predates the Resend
integration and never mentioned it. These checks close that gap the way
Django's own system-check framework is meant to: loudly, at `manage.py
check` time (which `DEPLOYMENT.md` now documents as a required deploy
step), without making a third-party email vendor's key a hard
boot-blocking requirement the way `DATABASE_URL`/`DJANGO_SECRET_KEY`
already are — a missing key means new users can't verify their email,
not that the whole platform should refuse to start."""

from django.conf import settings
from django.core.checks import Warning, register


@register()
def check_resend_api_key_configured(app_configs, **kwargs):
    if settings.DEBUG or settings.RESEND_API_KEY:
        return []
    return [
        Warning(
            "RESEND_API_KEY is not set. Registration will still succeed, but no "
            "verification email (or welcome email) will be sent, and every newly "
            "registered account will be unable to log in until it is verified some "
            "other way. Set RESEND_API_KEY in the production environment.",
            id="accounts.W001",
        )
    ]


@register()
def check_site_url_is_not_localhost(app_configs, **kwargs):
    if settings.DEBUG:
        return []
    if not settings.SITE_URL.startswith(("http://127.0.0.1", "http://localhost")):
        return []
    return [
        Warning(
            "SITE_URL is still set to a local development address "
            f"({settings.SITE_URL!r}). Any verification email that is sent will "
            "contain a link real users cannot reach. Set SITE_URL to the real "
            "deployed origin (e.g. https://pathwayjob.com).",
            id="accounts.W002",
        )
    ]

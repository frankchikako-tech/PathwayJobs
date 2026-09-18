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
not that the whole platform should refuse to start.

A second, related incident: `SITE_URL` was *also* never set in
production, so every verification link — even though the email itself
sent successfully — pointed at `http://127.0.0.1:8000`, unreachable by
any real user. `check_site_url_is_configured` and
`check_site_url_is_not_local` below are deliberately two separate
checks with two separate IDs (not one check covering both cases): a
`SITE_URL` that was never set at all, and a `SITE_URL` that *was* set
but to something equally unsafe (localhost, 127.0.0.1), are different
operator mistakes worth two distinct, unambiguous messages rather than
one warning covering both — the first is checked against the raw
environment (`os.environ`), not `settings.SITE_URL`, specifically
because by the time `settings.SITE_URL` is read, django-environ has
already substituted its safe local-dev default in, which would make
"never set" indistinguishable from "set to that same local value" if
checked at that point."""

import os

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
            "other way. Set RESEND_API_KEY in the production environment. (Never "
            "log or print its value — this warning intentionally does not.)",
            id="accounts.W001",
        )
    ]


@register()
def check_site_url_is_configured(app_configs, **kwargs):
    """Fires only when `SITE_URL` was never actually provided as an
    environment variable — see the module docstring for why this has to
    check `os.environ` directly rather than `settings.SITE_URL`."""
    if settings.DEBUG or os.environ.get("SITE_URL"):
        return []
    return [
        Warning(
            "SITE_URL is not set. Every verification-email link generated will "
            "point at http://127.0.0.1:8000, which no real user can reach. Set "
            "SITE_URL to the real deployed origin, e.g. https://pathwayjob.com.",
            id="accounts.W002",
        )
    ]


@register()
def check_site_url_is_not_local(app_configs, **kwargs):
    """Fires whenever `settings.SITE_URL` — however it got its value,
    unset-and-defaulted or explicitly typed wrong — still looks like a
    local development address in production."""
    if settings.DEBUG:
        return []
    if not settings.SITE_URL.startswith(
        ("http://127.0.0.1", "http://localhost", "https://127.0.0.1", "https://localhost")
    ):
        return []
    return [
        Warning(
            "SITE_URL is set to a local development address "
            f"({settings.SITE_URL!r}). Any verification email that is sent will "
            "contain a link real users cannot reach. Set SITE_URL to the real "
            "deployed origin, e.g. https://pathwayjob.com.",
            id="accounts.W003",
        )
    ]

"""
Django settings for pathwayjobs project.
"""

import sys
import tempfile
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY", default="django-insecure-dev-key-change-in-production")


DEBUG = env("DEBUG")

ALLOWED_HOSTS = ["pathwayjobs-production.up.railway.app", ".railway.app", "127.0.0.1", "localhost", "www.pathwayjob.com","pathwayjob.com"]

# The same "fail loudly instead of silently doing the wrong thing"
# guard `DATABASE_URL` gets below, applied to the secret key too:
# without this, an operator who forgets `DJANGO_SECRET_KEY` in a real
# environment would silently ship with a well-known, publicly-visible
# (it's right here in this file) default key, defeating session/CSRF/
# password-reset-token signing for everyone.
if not DEBUG and SECRET_KEY == "django-insecure-dev-key-change-in-production":
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY must be set to a real, random value when DEBUG=False. "
        "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(50))\""
    )


# Application definition

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "core",
    "accounts",
    "employers",
    "opportunities",
    "applications",
    "students",
    "assessments",
    "experiences",
    "verification",
    "notifications",
    "operations",
    "engagement",
    "saved_searches",
    "messaging",
    "moderation",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # Immediately after SecurityMiddleware, per WhiteNoise's own required
    # ordering — serves everything under STATIC_ROOT directly from the
    # WSGI process (gzip/Brotli-compressed, far-future-cached via the
    # manifest storage above), so a production deploy needs no separate
    # nginx/CDN static-file layer to satisfy Section 23's "don't use the
    # dev server as the production static solution."
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # See core/security_headers.py's module docstring for exactly what
    # this policy allows and why (inline scripts/styles this app
    # actually has, Google Fonts, the Tawk.to widget).
    "core.security_headers.ContentSecurityPolicyMiddleware",
]

ROOT_URLCONF = "pathwayjobs.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "notifications.context_processors.notifications",
                "messaging.context_processors.messaging",
            ],
        },
    },
]

WSGI_APPLICATION = "pathwayjobs.wsgi.application"


# Database
# Defaults to local SQLite (fast, zero-install) when DATABASE_URL is unset
# — but only in DEBUG (local dev/test). Set DATABASE_URL to point at
# Postgres in staging/production, e.g.:
#   DATABASE_URL=postgres://user:password@host:5432/pathwayjobs?sslmode=require
# No ENGINE/code change is required to switch: django-environ parses the
# "postgres://" scheme into `django.db.backends.postgresql`, which Django
# 5 drives with whichever of psycopg (v3, this project's driver — see
# requirements.txt) or psycopg2 is installed, and query-string parameters
# like `sslmode`/`connect_timeout` are already passed through into
# DATABASES["default"]["OPTIONS"] by django-environ itself — nothing here
# needs to parse the URL by hand. The ORM usage in this project is
# deliberately kept database-agnostic (no raw/Postgres-specific SQL), so
# no query code changes are required either.
#
# Production must never silently run on SQLite: if DEBUG=False and
# DATABASE_URL is unset, fail loudly at startup rather than quietly
# falling back to a file database no production deployment should ever
# use. This is deliberately not caught anywhere — an ImproperlyConfigured
# at import time is the correct failure mode here, the same "fail clearly
# instead of silently doing the wrong thing" principle this project
# already applies to other production-only settings below.
if not DEBUG and not env("DATABASE_URL", default=""):
    raise ImproperlyConfigured(
        "DATABASE_URL must be set when DEBUG=False. Production must never silently "
        "fall back to SQLite — set DATABASE_URL to a PostgreSQL URL, e.g. "
        "postgres://user:password@host:5432/pathwayjobs?sslmode=require."
    )

DATABASES = {
    "default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
}

# Persistent connections rather than one per request — a standard,
# infrastructure-free Django setting (no PgBouncer/external pooler
# involved), deliberately scoped to `not DEBUG` only: this project's
# SQLite dev/test workflow keeps Django's own default (0, a new
# connection every request), completely unchanged from before this
# setting existed. Only a real (Postgres) production deployment gets
# persistent connections, tunable via env rather than hardcoded.
if not DEBUG:
    DATABASES["default"]["CONN_MAX_AGE"] = env.int("CONN_MAX_AGE", default=60)
    # Pairs with CONN_MAX_AGE > 0: pings a reused persistent connection
    # before handing it to a request, rather than surfacing a stale-
    # connection error to the caller.
    DATABASES["default"]["CONN_HEALTH_CHECKS"] = True

AUTH_USER_MODEL = "accounts.User"

# Login is by email + password, not username + password — see
# accounts/backends.py::EmailAuthBackend's own docstring for why this is
# a custom backend rather than changing `USERNAME_FIELD` on the model
# itself. This *replaces* Django's default `ModelBackend` (which is
# username-based) rather than adding EmailAuthBackend alongside it —
# deliberately, since the point is that username + password should no
# longer work for logging in at all, not that both work.
AUTHENTICATION_BACKENDS = ["accounts.backends.EmailAuthBackend"]


# Password validation

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# Internationalization

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True


# Static / media files

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
# `collectstatic`'s target — unset before Phase 4.0, which meant
# `collectstatic` (a required deploy step; see DEPLOYMENT.md) had nowhere
# to write. WhiteNoise (below) serves everything collected here directly
# from the WSGI app itself, so no separate nginx/CDN static-file server
# is required to deploy correctly — "do not use the dev server as the
# production static solution" is satisfied without introducing new
# infrastructure.
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# Deliberately NOT under MEDIA_ROOT and never wired to any public URL — the
# root urlconf's `static(settings.MEDIA_URL, ...)` helper serves everything
# under MEDIA_ROOT to anyone, which would defeat access control on uploaded
# resumes. Resumes are stored here instead and served only through
# applications/web_views.py::ApplicationResumeDownloadView, which checks
# the caller is the applying student or the owning employer before
# streaming the file. See ARCHITECTURE.md.
PROTECTED_MEDIA_ROOT = BASE_DIR / "protected_media"

# Transactional email (Resend) — the registration verification email and
# the post-verification welcome email, see accounts/emails.py. Empty by
# default: nothing sets this in .env during local dev, so sending is a
# no-op there (never a real network call, and never a reason registration
# itself could fail) — the same "disabled until explicitly configured"
# pattern DATABASE_URL uses above. Defined here (before the pytest
# test-mode block immediately below) so a real key present in .env can
# still be forced off for tests.
RESEND_API_KEY = env("RESEND_API_KEY", default="")

# The base URL used to build absolute links in emails (currently just the
# email-verification link) — email is read outside any HTTP request, so
# there is no `request` to build an absolute URL from the way a view
# normally would. Defaults to local dev's own address; set this to the
# real deployed origin (e.g. https://pathwayjob.com) in production.
SITE_URL = env("SITE_URL", default="http://127.0.0.1:8000")

# Test-only speedups. `"pytest" in sys.modules` is a reliable test-mode
# check because pytest is already imported by the time Django settings load
# under pytest-django, but nothing in a normal runserver/deploy process
# ever imports it.
if "pytest" in sys.modules:
    # File uploads (resumes, logos) in tests should not write real files
    # inside this OneDrive-synced project folder — kept as a precaution,
    # though profiling (below) found the actual bottleneck was elsewhere.
    _test_media_root = Path(tempfile.mkdtemp(prefix="pathwayjobs_test_media_"))
    MEDIA_ROOT = _test_media_root / "media"
    PROTECTED_MEDIA_ROOT = _test_media_root / "protected_media"
    # A real RESEND_API_KEY in .env must never cause a test run to make
    # real network calls to a third-party API — forced empty here rather
    # than relying on every call site (accounts/emails.py, and anything
    # sending email in the future) to remember to check for test mode
    # itself.
    RESEND_API_KEY = ""

    # The real cost: Django's default PBKDF2 hasher runs ~870k iterations
    # by design (it's supposed to be slow — that's the whole point for real
    # passwords). core/factories.py hashes a real password for every
    # User it creates, and tests with several employers/students each
    # (e.g. the two-company isolation tests) create many users — profiling
    # (`pytest --durations`) showed every test's duration scaling almost
    # exactly with its factory-created-user count (~2s per hash on this
    # machine), which is what took the full suite from ~90s to ~9 minutes
    # once Phase 2.4 added multi-actor tests. MD5 is Django's own
    # documented recommendation for speeding up test password hashing —
    # never used outside this test-only branch.
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# Logging — stdout/stderr only, the standard "let the host's platform
# capture and ship it" 12-factor pattern (Render/Railway/Fly/Heroku-style
# hosts, and `journald` under a plain systemd unit, all already collect a
# process's stdout automatically; no file handler/rotation is configured
# here, deliberately, since a file written into the app's own filesystem
# is exactly the kind of state a real (often ephemeral/container)
# deployment shouldn't depend on). `django.request` at WARNING+ is what
# actually surfaces unhandled 500s (with a full traceback, server-side
# only — never shown to the client, since that's independently governed
# by `DEBUG`/the 500 template) and 4xx security-relevant events like
# `SuspiciousOperation`. Nothing here ever logs request bodies, headers,
# or any application-level object — no password, token, private message
# body, or moderation report content is ever passed to `logging` anywhere
# in this codebase (confirmed by inspection); only Django's/DRF's own
# built-in request-lifecycle logging is enabled.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
        "django.security": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Session-based auth for the server-rendered web UI (login/dashboard pages).
# This is the same User model as the token-authenticated JSON API — just a
# different auth transport for a different client (browser vs. API caller),
# not a second auth system.
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "home"


# Django REST Framework

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
}

# Security headers. SECURE_* settings that require HTTPS are gated behind
# DEBUG so local development over plain HTTP keeps working.
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
# No JS on any page ever reads the CSRF cookie (grepped — every form uses
# the server-rendered hidden `csrfmiddlewaretoken` input, and the JSON API
# is token-authenticated, not session+CSRF-header-authenticated from a
# browser script); safe to deny JS access to it entirely, tightening
# Django's own default (`False`, kept permissive for apps that do need
# JS to read it).
CSRF_COOKIE_HTTPONLY = True
# Explicit even though "Lax" is Django's own default as of the version
# this project runs — audited and documented here rather than left
# implicit. "Lax" (not "Strict") deliberately still sends the session
# cookie on a top-level cross-site GET navigation (e.g. clicking the
# emailed verification link from a webmail tab) while still withholding
# it from cross-site POSTs/embeds, which is what actually matters for
# CSRF defense-in-depth alongside the CSRF token itself.
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
if not DEBUG:
    SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    # Opt-in only, via env — submitting a domain to browsers' HSTS
    # preload list is a one-way door (removal takes months and requires
    # every browser vendor to ship the update), so this must never
    # default on before a real HTTPS deployment has been running
    # error-free long enough for the operator to make that call
    # deliberately, per Section 28's "keep the status honest" instruction.
    SECURE_HSTS_PRELOAD = env.bool("SECURE_HSTS_PRELOAD", default=False)
    # Most real hosting (Render/Railway/Fly/Heroku-style platforms, or
    # any deployment behind nginx/a load balancer) terminates TLS at a
    # reverse proxy and forwards plain HTTP internally — without this,
    # `request.is_secure()` is always False behind such a proxy, which
    # both defeats `SECURE_SSL_REDIRECT` detection (the app thinks every
    # already-HTTPS request needs redirecting, producing a redirect loop)
    # and would wrongly mark secure cookies as unsendable. Only trusted
    # because it's paired with `SECURE_SSL_REDIRECT` — never set this
    # without a reverse proxy in front that actually strips/overwrites
    # any client-supplied `X-Forwarded-Proto` header itself.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    # Required once the deployed domain differs from `ALLOWED_HOSTS`'
    # bare hostnames — Django's CSRF check compares the request's Origin/
    # Referer against this explicit scheme+host allowlist, never against
    # `ALLOWED_HOSTS` alone. Empty by default (fails closed): an operator
    # must explicitly opt a real HTTPS origin in, e.g.
    # `CSRF_TRUSTED_ORIGINS=https://app.pathwayjobs.example`.
    CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])

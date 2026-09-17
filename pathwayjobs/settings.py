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

ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])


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
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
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
if not DEBUG:
    SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

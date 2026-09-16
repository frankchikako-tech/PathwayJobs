"""Tests for `pathwayjobs/settings.py` itself — specifically the
production database safety rule ("Production must never silently fall
back to SQLite," see settings.py's own "Database" section). This can't be
tested by importing `django.conf.settings` in-process the normal way:
Django settings are only ever evaluated once per process, at first
import, so a second `DEBUG`/`DATABASE_URL` combination can never be
re-evaluated in the same pytest run. Each case is therefore its own
subprocess with its own environment — slower than a normal unit test, but
the only way to genuinely exercise settings.py's module-level fail-fast
logic rather than just asserting on a docstring.
"""

import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable

BASE_ENV = {
    "DJANGO_SECRET_KEY": "test-secret-key-for-settings-verification",
    "ALLOWED_HOSTS": "example.com",
}

# Windows' asyncio/socket subsystem (imported transitively via
# `asgiref`, itself imported by `django.conf`) fails to initialize
# without these being present in the subprocess's environment — not
# actually about Django at all, just how Windows expects a process
# environment to look. Passed through from the real environment rather
# than hardcoded, since their values are host-specific.
_WINDOWS_PASSTHROUGH_KEYS = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP", "WINDIR")


def _child_env(**overrides):
    env = {key: os.environ[key] for key in _WINDOWS_PASSTHROUGH_KEYS if key in os.environ}
    env["DJANGO_SETTINGS_MODULE"] = "pathwayjobs.settings"
    env.update(BASE_ENV)
    env.update(overrides)
    return env


def _run(code, **env_overrides):
    return subprocess.run(
        [PYTHON, "-c", code],
        cwd=PROJECT_ROOT,
        env=_child_env(**env_overrides),
        capture_output=True,
        text=True,
        timeout=30,
    )


SETUP_ONLY = "import django; django.setup()"
PRINT_DATABASE_CONFIG = (
    "import django; django.setup(); "
    "from django.conf import settings; "
    "d = settings.DATABASES['default']; "
    "print(d['ENGINE']); "
    "print(d.get('OPTIONS')); "
    "print(d.get('CONN_MAX_AGE')); "
    "print(d.get('CONN_HEALTH_CHECKS'))"
)
PRINT_CONN_MAX_AGE = (
    "import django; django.setup(); "
    "from django.conf import settings; "
    "print(settings.DATABASES['default'].get('CONN_MAX_AGE'))"
)

POSTGRES_URL = "postgres://user:password@localhost:5432/pathwayjobs?sslmode=require"


def test_production_without_database_url_fails_to_start():
    result = _run(SETUP_ONLY, DEBUG="false")
    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "DATABASE_URL must be set when DEBUG=False" in result.stderr


def test_production_with_database_url_starts_and_configures_postgres():
    result = _run(SETUP_ONLY, DEBUG="false", DATABASE_URL=POSTGRES_URL)
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""


def test_development_without_explicit_database_url_still_starts_on_sqlite():
    """The existing dev/test workflow is completely unaffected by this
    phase's production-only safety check — matching how this project's
    own `.env.example` ships `DEBUG=true` for local dev."""
    result = _run(SETUP_ONLY, DEBUG="true")
    assert result.returncode == 0, result.stderr


def test_production_database_url_actually_configures_conn_max_age_and_health_checks():
    """A more detailed check than "it started" — confirms the specific
    production-only settings this phase added actually took effect."""
    result = _run(PRINT_DATABASE_CONFIG, DEBUG="false", DATABASE_URL=POSTGRES_URL)
    assert result.returncode == 0, result.stderr
    lines = result.stdout.strip().splitlines()
    assert lines[0] == "django.db.backends.postgresql"
    assert "sslmode" in lines[1]
    assert lines[2] == "60"
    assert lines[3] == "True"


def test_development_database_never_gets_conn_max_age_override():
    """The SQLite dev/test path keeps django-environ's own default of 0
    (a fresh connection per request) — this phase's `CONN_MAX_AGE=60`
    production tuning, gated on `not DEBUG`, must never leak into it."""
    result = _run(PRINT_CONN_MAX_AGE, DEBUG="true")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "0"

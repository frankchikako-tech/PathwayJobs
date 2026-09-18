# Deployment

How to take PathwayJobs from a clean checkout to a running production process, and what Phase 4.0 actually verified about that path versus what remains untested because no real hosting/domain exists in this environment. See ARCHITECTURE.md's "Production Readiness & PostgreSQL Validation" for the full rationale behind each decision here.

## 1. Runtime requirements

- Python 3.12 (matches `.venv`/CI; no code depends on a newer/older version specifically).
- A real PostgreSQL server (16.2 was what Phase 4.0 validated against; any modern Postgres — 13+ — should work, since every query in this codebase is portable Django ORM with no Postgres-version-specific SQL).
- No Redis, no Celery, no message broker — nothing in this codebase requires one (see "Background Jobs" below).

## 2. Environment variables

Copy `.env.example` to `.env` and fill in real values, or set the equivalent environment variables directly (most hosting platforms inject env vars rather than reading a `.env` file — `pathwayjobs/settings.py` reads `.env` via `django-environ`, but real process env vars always take precedence, so either path works).

Required whenever `DEBUG=false`:

- `DJANGO_SECRET_KEY` — a real, random value. Startup now refuses to run with the insecure development default once `DEBUG=false` (`ImproperlyConfigured`, added in Phase 4.0 — a real gap this phase found: only `DATABASE_URL` had this guard before).
- `DATABASE_URL` — a PostgreSQL URL (`postgres://user:password@host:5432/pathwayjobs?sslmode=require`). Startup refuses to run without it once `DEBUG=false` — production can never silently fall back to SQLite.
- `ALLOWED_HOSTS` — the real domain(s) this deployment answers as.

Relevant once behind HTTPS (all optional, sensible defaults):

- `SECURE_SSL_REDIRECT` (default `true`) — set `false` only if TLS is terminated by a trusted upstream proxy that already enforces HTTPS itself.
- `CSRF_TRUSTED_ORIGINS` — required once the deployed domain differs from `ALLOWED_HOSTS`' bare hostnames (e.g. `https://app.pathwayjobs.example`). Empty by default — CSRF fails closed until this is set correctly for the real domain.
- `SECURE_HSTS_SECONDS` (default one year), `SECURE_HSTS_PRELOAD` (default `false`, deliberately — see below).
- `CONN_MAX_AGE` (default 60 seconds) — persistent database connections; only active when `DEBUG=false`.

**Required for registration email to actually work** (added when email
verification shipped; a real incident found these were missing from
this checklist — see ARCHITECTURE.md's registration-email section, and
`accounts/checks.py`, which now surfaces both as `manage.py check`
warnings so this can't silently happen again):

- `RESEND_API_KEY` — a real Resend API key for a domain you've verified in your Resend account. Without this, `accounts/emails.py` deliberately no-ops on every send (correct behavior for local dev/test — never a real network call without an explicit key — but that same silence is invisible in production if this is left unset). Registration and login both still work without it; the account just never receives a verification email and can never pass `EmailVerifiedAuthenticationForm`'s / `EmailVerifiedAuthTokenSerializer`'s login gate.
- `SITE_URL` — the real deployed origin (e.g. `https://pathwayjob.com`), used to build the link inside the verification email. Left at its local-dev default in production, every verification email sent contains a link to `127.0.0.1` that no real user's browser can reach.

Run `python manage.py check --deploy` (see step 3 below) after setting
environment variables — it will warn by name (`accounts.W001` /
`accounts.W002`) if either of these is missing or still points at
localhost.

## 3. Install, migrate, collect static, check

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py check --deploy
```

The last step is not optional in practice: it is the only thing that
actually surfaces a missing `RESEND_API_KEY`/`SITE_URL` (or any of
Django's own production-readiness warnings) in your deploy logs. Django
does not run system checks automatically when a WSGI server like
gunicorn imports `pathwayjobs.wsgi:application` — only `manage.py`
subcommands trigger them — so this must be an explicit step in whatever
build/release command your host runs, not something assumed to happen
on its own.

`collectstatic` writes to `STATIC_ROOT` (`staticfiles/`, gitignored — a build artifact, never committed). WhiteNoise (`whitenoise.middleware.WhiteNoiseMiddleware`, added in Phase 4.0) then serves everything under it directly from the WSGI process — compressed, far-future-cached via `CompressedManifestStaticFilesStorage` — so **no separate nginx/CDN static-file layer is required** to deploy correctly. Before Phase 4.0, `STATIC_ROOT` was unset entirely and `collectstatic` had nowhere to write — a real gap this phase found and fixed.

## 4. Run the app

Production: **gunicorn** (added to `requirements.txt` in Phase 4.0 — before this phase, nothing in `requirements.txt` was safe for production; only Django's own dev server existed, which Django's own documentation says not to use in production).

```bash
gunicorn pathwayjobs.wsgi:application --bind 0.0.0.0:$PORT
```

**Honest limitation**: gunicorn does not run on Windows (it imports `fcntl`, a Unix-only module) — this development environment is Windows, so gunicorn itself could not be exercised locally. Phase 4.0's actual local production-like smoke testing instead used **waitress** (a pure-Python, cross-platform, production-grade WSGI server) purely as a Windows-compatible stand-in to prove the WSGI app boots and serves correctly under `DEBUG=false` with real PostgreSQL — waitress is *not* added to `requirements.txt` and is not the recommended production server; gunicorn (for Linux hosting, the real deployment target) is.

## 5. Health checks

Two unauthenticated endpoints (added in Phase 4.0 — neither existed before):

- `GET /health/` — liveness only. Always `200 {"status": "ok"}` if the process is up; never touches the database, so a DB outage doesn't make this fail.
- `GET /health/ready/` — readiness. Runs `SELECT 1` against the configured database; `200` if reachable, `503 {"status": "unavailable"}` otherwise. Never exposes the database host, port, engine, or any error detail — just a status word.

Point a load balancer/orchestrator's liveness probe at `/health/` and its readiness probe at `/health/ready/`.

## 6. What Phase 4.0 actually validated, and how

- **Real PostgreSQL 16.2**, not just Postgres-flavored SQLite reasoning: provisioned via the `pgserver` PyPI package (a real, precompiled Postgres binary distribution — `initdb`/`postgres`/`pg_dump`/`pg_restore`/`psql`, not a mock), running as an actual TCP server. All migrations applied cleanly to a fresh database; `makemigrations --check` reported no drift; the complete automated suite (1,432 tests as of Phase 3.10, unchanged in count by this phase's own hardening work beyond the tests this phase itself added) passed against it — actually *faster* than against SQLite.
- **One real environment quirk found and worked around**: the `pgserver` Windows wheel ships with no `share/postgresql/timezone/` directory at all, so `SET TIME ZONE 'UTC'` — which Django's postgresql backend runs on every new connection whenever `USE_TZ = True` — fails outright with `invalid value for parameter "TimeZone"`. Fixed by copying the (already-required, already-installed) `tzdata` PyPI package's `zoneinfo/` tree into that missing directory; both distribute the same standard TZif binary format. This is a packaging gap in the local validation tooling, not a PathwayJobs code defect — but it's the kind of thing worth knowing if this project or a CI pipeline ever uses `pgserver` for Postgres-backed testing again.
- **A real concurrency bug found and fixed under genuine concurrent load** (multiple threads, independent database connections, against the real Postgres server — not simulated): `messaging.services.send_message`'s denormalized `Conversation.last_message_*` cache had a lost-update race — two participants sending at the same instant could leave the cache showing a stale, earlier message as "last," even though the `Message` table itself stayed correct. Fixed by moving `select_for_update()` to lock the conversation row *before* message creation, not just before the cache write, serializing the whole critical section. Verified fixed under the same real concurrent load that first exposed it.
- **A real N+1 query bug found and fixed under a realistic dataset**: `GET /api/employers/me/opportunities/<id>/applicants/` issued 146 queries for 60 applicants (`student_profile` and five more nested reverse-FK/M2M sets per applicant, none prefetched). Fixed with `select_related`/`prefetch_related`; the same page now costs 12 queries regardless of applicant count. Regression test: `applications/tests.py::TestEmployerApplicationAPI::test_applicant_list_query_count_is_bounded`.
- **Backup/restore proven, not assumed**: `pg_dump -Fc` against a ~2,300-user / 3,000-opportunity / 5,000-application / 3,700-message / 5,600-notification dataset, the source database fully dropped (not just disconnected), `pg_restore` into a fresh database, and every table's row count verified to match exactly, followed by `manage.py check`/`makemigrations --check` and a real HTTP smoke test against the restored database.
- **A real repository hygiene defect found and fixed**: `.venv/` (861 files) had been committed to git before `.gitignore` was effective, and — because Git never retroactively applies `.gitignore` to already-tracked paths — remained tracked indefinitely despite the ignore rule. Untracked via `git rm -r --cached .venv` (files kept on disk; only git's index changed). **This removal is staged but not committed** — committing is left to the project owner's explicit decision, per this project's own "don't commit without being asked" convention.
- **Django's own `manage.py check --deploy`** (the standard production-readiness checklist) reports zero issues under a real `DEBUG=false` configuration, aside from the one deliberately-deferred `SECURE_HSTS_PRELOAD` warning (see below).

## 7. What was NOT validated (honest gaps)

- **No real domain, no real DNS, no real TLS certificate exists for this project.** `SECURE_SSL_REDIRECT`/`CSRF_TRUSTED_ORIGINS`/secure cookies are all correctly *configured* and unit-tested via Django's settings system, but none of it has been exercised against an actual public HTTPS endpoint. Status: **configuration-ready, not externally validated.**
- **`SECURE_HSTS_PRELOAD` defaults `false` and stays that way until a real HTTPS deployment has run error-free for a meaningful period.** Submitting to browsers' HSTS preload list is a one-way door — removal takes months and requires every major browser vendor to ship the update — so this is deliberately an operator decision made *after* launch, not a default this codebase should ever set for someone.
- **No managed hosting provider is configured or tested** (Render/Railway/Fly/a bare VM — whichever is chosen, its own managed-Postgres backup/restore tooling, log aggregation, and TLS termination behavior should each be verified once that choice is made; this document's backup/restore section proves the underlying `pg_dump`/`pg_restore` mechanism works, not any particular provider's managed equivalent).
- **Load testing used a seeded dataset smaller than a hypothetical "10,000 students / 1,000 employers / 10,000-30,000 opportunities" ceiling** (~2,300 users / 3,000 opportunities / 5,000 applications / 3,700 messages / 5,600 notifications) — large enough to surface the real N+1 above and to give honest response-time numbers, but explicitly not a claim of validated behavior at 10x that scale. See ARCHITECTURE.md's "Production Readiness & PostgreSQL Validation" for the actual measured numbers.
- **No log aggregation/APM/error-tracking service (Sentry or equivalent) is wired up.** `LOGGING` (added in Phase 4.0) sends `django.request`/`django.security` at `WARNING`+ to stdout/stderr with full tracebacks — correct for any host that captures process stdout (Render/Railway/Fly/`journald` all do), but there is no structured/searchable error index yet.

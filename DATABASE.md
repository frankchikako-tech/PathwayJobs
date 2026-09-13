# Database

## Status

Milestone 2.1 schema implemented and migrated: `User`, `Employer`, `AuditLog`. Everything else below is planned for later milestones.

## Engine

SQLite locally and in the test suite (`db.sqlite3`, gitignored — recreated by `manage.py migrate`). No Postgres-specific SQL or types are used anywhere, so switching `DATABASE_URL` to a real Postgres instance for staging/production requires no schema or code changes. See [ARCHITECTURE.md](ARCHITECTURE.md) for why SQLite was chosen for this environment.

## Implemented Entities

### User (`accounts.User`)

Extends Django's `AbstractUser`. Adds:
- `role` — `student` / `employer` / `admin`. Source of truth for application-level permission checks (see `core/permissions.py`); Django's own `is_staff`/`is_superuser` remain separate and control the Django admin site, not PathwayJobs's own moderation permissions.
- `email` — unique (Django's default `User` does not enforce this).

Registration (`POST /api/auth/register/`) can only create `student` or `employer` accounts — `admin` is not a selectable value there. Admin accounts are created out-of-band (`manage.py createsuperuser` or direct database access).

### Employer (`employers.Employer`)

One-to-one with `User` (`owner`) — each employer account has exactly one company profile. Fields: `name`, `logo` (image upload), `description`, `website`, `industry`, `company_size`, `location`, `work_mode`, `contact_email`, `contact_phone`.

Verification fields: `verification_status` (`pending`/`verified`/`rejected`/`suspended`, default `pending`), `verified_at`, `verified_by` (FK to the admin `User` who verified it). These three fields are read-only from the employer's own profile-edit endpoint — they can only change through `employers/services.py::transition_employer_status`, called from the admin-only action endpoints. Indexed on `verification_status` since admin listing filters on it.

### AuditLog (`core.AuditLog`)

Append-only record of security/business-sensitive actions: `actor` (FK to `User`, nullable so a deleted user doesn't destroy the log), `action` (e.g. `employer.verified`), `target_type`, `target_id`, `metadata` (JSON — e.g. `{"from": "pending", "to": "verified"}`), `created_at`. Indexed on `(target_type, target_id)` and `action`. Written exclusively by service-layer code, never directly from request data — the log reflects what the server actually did, not what a client claimed.

## Planned Entities (not yet implemented)

- **Opportunities** — job/internship/training-to-hire/project postings, owned by an `Employer`, with a status lifecycle (draft/pending review/published/paused/closed/archived).
- **Applications** — a `Student` applying to an `Opportunity`, with a staged status (applied/under review/shortlisted/assessment/interview/offer/hired/rejected/withdrawn) and a unique constraint preventing duplicate active applications for the same student/opportunity pair.
- **Training Programs / Modules** — structured training-to-hire content, enrollment, and per-module completion tracking.
- **Assessments** — employer-defined tasks/challenges and student submissions.
- **Evaluations** — the structured, rubric-based, employer-attributed performance record described in [PRODUCT.md](PRODUCT.md) Section 11 — the platform's core differentiator.
- **Notifications** — application/status/message notifications.

## Integrity Rules (already applied where relevant, and to carry forward)

- Stable primary keys, explicit foreign keys with `on_delete` chosen deliberately (`CASCADE` for `Employer.owner` since a profile has no meaning without its user; `SET_NULL` for `AuditLog.actor`/`Employer.verified_by` so a deleted admin doesn't corrupt history).
- Controlled status values via `TextChoices`, validated transitions in the service layer — not left to the database or the client.
- UTC timestamps throughout (`USE_TZ = True`).
- Indexes on fields used in admin filtering (`verification_status`) and audit lookups (`target_type`/`target_id`, `action`).
- No destructive migrations have been run against real data — this is still pre-launch.

## Migration and Retention

- Every schema change must be versioned (Django migrations) and reviewed; `manage.py makemigrations --check --dry-run` should pass in CI before merge.
- Backup/restore, encryption-at-rest, and retention-period policy are deferred until a real Postgres deployment exists — not relevant to the current local SQLite setup, but must be resolved before production launch.

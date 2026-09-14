# Database

## Status

Milestones 2.1-2.6 schema implemented and migrated: `User`, `Employer`, `AuditLog`, `Opportunity`, `Skill`, `Application`, `ApplicationNote`, `StudentProfile`, `Education`, `StudentSkill`, `Project`, `Experience`, `Certification`, `SavedCandidate`. Everything else below is planned for later milestones.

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

### Opportunity (`opportunities.Opportunity`)

Belongs to an `Employer` (`employer`, FK, `related_name="opportunities"`). Core fields: `title`, `opportunity_type` (`job`/`internship`), `employment_type` (full-time/part-time/contract/temporary for jobs; internship/internship-to-full-time/internship-to-part-time for internships — validated against `opportunity_type` in `clean()`), `description`, `location`, `work_mode` (reuses `Employer.WorkMode` rather than redefining the same three choices twice).

Requirements metadata (informational only in Phase 2.3 — no matching/filtering logic acts on it yet): `education_requirement`, `education_notes`, `experience_requirement`, `required_skills`/`preferred_skills` (M2M to `Skill`).

Compensation: `compensation_type` (`range`/`unpaid`/`competitive`), `compensation_min`/`compensation_max` (`Decimal`), `compensation_currency` (3-letter code, no hard-coded USD), `pay_period`. `compensation_max < compensation_min` is rejected in `clean()`.

Lifecycle: `application_deadline` (nullable date), `openings` (positive integer, default 1), `status` (`draft`/`published`/`paused`/`closed`/`archived`, default `draft`), `created_at`/`updated_at` (auto), `published_at`/`closed_at` (set only by `services.transition_opportunity_status`, never directly). Indexed on `status`, `opportunity_type`, `work_mode`, `published_at`, `application_deadline` — the fields the public listing actually filters/sorts on.

### Skill (`opportunities.Skill`)

A flat lookup table: `name` (unique). Populated via `get_or_create_skill()` (case-insensitive lookup) from comma-separated employer input — deliberately not a taxonomy/category system, just enough structure for Phase 2.4+ matching to join on later.

### Application (`applications.Application`)

Belongs to an `Opportunity` (`opportunity`, FK, `related_name="applications"`) and a `User` (`student`, FK, `related_name="applications"` — deliberately the bare `User`, not a separate student-profile model, since none exists yet). Fields: `cover_letter` (required text), `resume` (optional file, protected storage — see Application System in [ARCHITECTURE.md](ARCHITECTURE.md)), `status` (`applied`/`under_review`/`shortlisted`/`interview`/`offer`/`hired`/`rejected`/`withdrawn`, default `applied`), `submitted_at`/`updated_at` (auto), `withdrawn_at` (set only on the withdraw transition).

**`UniqueConstraint(fields=["opportunity", "student"], name="unique_application_per_student_opportunity")`** — the actual duplicate-application guard; `applications/services.py::create_application` relies on the resulting `IntegrityError` under `transaction.atomic()` rather than a pre-check alone. One application per student per opportunity for its lifetime — a withdrawn application currently blocks re-applying (see ARCHITECTURE.md's Open Decisions).

Indexed on `status` and `submitted_at` — the fields the employer applicant list and student dashboard filter/sort on.

### ApplicationNote (`applications.ApplicationNote`)

Belongs to an `Application` (`related_name="notes"`) and an `author` (FK to `User`, always an employer in practice). Free-text `text` + `created_at`. Never serialized or rendered on any student-facing path — see ARCHITECTURE.md.

### StudentProfile (`students.StudentProfile`)

One-to-one with `User` (`user`) — the same pattern as `Employer`, except auto-created via `get_or_create` rather than requiring an explicit create step (see ARCHITECTURE.md). Fields: `headline`, `about`, `avatar` (image, public `MEDIA_ROOT`), `country`, `city`, `linkedin_url`, `github_url`, `portfolio_url`, `resume` (optional file, the *same* `protected_storage`/`validate_resume_file` as `Application.resume` — not a second file-security system), `visibility` (`public`/`private`, default `private`), `work_mode_preference`, `employment_interest` (`JSONField`, a list of choice values validated in `clean()`), `availability`, `preferred_locations`, `is_discoverable` (boolean, default `False`, Milestone 2.6 — gates unprompted appearance in employer talent search; deliberately separate from `visibility`, see ARCHITECTURE.md's "Talent Discovery"; discovery requires both `visibility=public` and `is_discoverable=True`).

### Education / Project / Experience / Certification (`students.*`)

All FK to `StudentProfile` (`related_name="education"`/`"projects"`/`"experiences"`/`"certifications"`), `on_delete=CASCADE` — deleting a profile removes these, but nothing about `Application` cascades from them (see ARCHITECTURE.md's "deleting a profile section never touches application history"). `Education`/`Project`/`Experience` each carry a `currently_studying`/`is_current` boolean plus `start_date`/`end_date`, validated by a shared `_validate_date_range()` helper (`students/models.py`) enforcing: no end date while "currently active," and end date can't precede start date. `Project`/`Experience` have a `skills_used` M2M to `opportunities.Skill`. `Certification` has `is_verified` (default `False`, never set anywhere in this phase — see ARCHITECTURE.md).

### StudentSkill (`students.StudentSkill`)

Through-model: `student_profile` FK, `skill` FK to `opportunities.Skill`, `proficiency` (beginner/intermediate/advanced/expert), `is_verified` (default `False`, same reservation as `Certification.is_verified`). **`UniqueConstraint(fields=["student_profile", "skill"], name="unique_student_skill")`** — the database-level guard against adding the same skill twice, mirroring `Application`'s duplicate-prevention pattern.

### SavedCandidate (`students.SavedCandidate`, Milestone 2.6)

A bookmark, not a recruiting CRM — see ARCHITECTURE.md's "Talent Discovery". Belongs to an `Employer` (`employer`, FK, `related_name="saved_candidates"`) and a `User` (`student`, FK, `related_name="saved_by_employers"`, deliberately the bare `User` like `Application.student`, not `StudentProfile`, since a save doesn't depend on a profile existing at query time). `created_at` (auto). **`UniqueConstraint(fields=["employer", "student"], name="unique_saved_candidate")`** — the database-level guard against saving the same student twice, same pattern as `Application`/`StudentSkill`. No pipeline/stage/notes fields — `ApplicationNote` already covers per-opportunity commentary once a real application exists. Default ordering `-created_at` (most recently saved first).

## Planned Entities (not yet implemented)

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

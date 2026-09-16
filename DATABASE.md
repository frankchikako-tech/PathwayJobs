# Database

## Status

Milestones 2.1-2.9 schema implemented and migrated: `User`, `Employer`, `AuditLog`, `Opportunity`, `Skill`, `Application`, `ApplicationNote`, `StudentProfile`, `Education`, `StudentSkill`, `Project`, `Experience`, `Certification`, `SavedCandidate`, `Assessment`, `AssessmentQuestion`, `AssessmentAttempt`, `AssessmentResponse`, `ExperienceTask`, `ExperienceParticipation`, `TaskSubmission`, `ExperienceEvaluation`, `ExperienceEvaluationSkill`. **Milestone 3.0 (Evidence Profile) adds no new tables and no migration** — it is a read-only aggregation over the schema above; see "Evidence Profile" below. **Milestone 3.1 (Evidence Verification) adds exactly one new table, `EvidenceVerification`** — see "Evidence Verification" below. **Milestone 3.2 (Employer Talent Intelligence) adds no new tables and no migration** — see "Employer Talent Intelligence" below. **Milestone 3.3 (Notifications) adds two new tables, `Notification` and `NotificationPreference`** — see "Notifications" below. **Milestone 3.4 (Admin Operations) adds zero new tables — three new columns on the existing `Opportunity` table, and one new `NotificationPreference` column** — see "Admin Operations" below. **Milestone 3.5 (Evidence-Based Opportunity Matching) adds zero new tables and no migration** — a read-only, in-memory extension of Phase 3.2's existing dataclasses, computed fresh on every request; see "Evidence-Based Opportunity Matching" below. **Milestone 3.6 (Employer Talent Engagement) adds two new tables, `CandidateInterest` and `OpportunityInvitation`, plus one new `StudentProfile` column and one new `NotificationPreference` column** — see "Employer Talent Engagement" below. **Milestone 3.7 (Hiring Workflow) adds exactly one new table, `JobOffer`** — the timeline needed no new table at all, reusing `core.AuditLog`; see "Hiring Workflow" below. **Milestone 3.8 (Talent Alerts & Saved Searches) adds two new tables, `EmployerTalentSearch` and `StudentOpportunitySearch`, plus one new `NotificationPreference` column** — no new match-tracking table, reusing Milestone 3.3's `Notification.event_key` idempotency guard; see "Talent Alerts & Saved Searches" below. **Milestone 3.9 (Secure Recruitment Communication) adds two new tables, `Conversation` and `Message`, plus one new `NotificationPreference` column** — no `MessageReadReceipt` table, no second notification system; see "Secure Recruitment Communication" below. Everything else below is planned for later milestones.

## Engine

SQLite locally and in the test suite (`db.sqlite3`, gitignored — recreated by `manage.py migrate`) — **development/test only, as of this milestone deliberately not the same claim as "production-validated."** No Postgres-specific SQL or types are used anywhere (verified by inspection: no raw SQL, no `.extra()`, no `connection.cursor()` calls exist anywhere in this codebase's application code), so switching `DATABASE_URL` to a real Postgres instance requires no schema or query code changes. See "PostgreSQL Setup & Validation" immediately below for exactly what was and wasn't verified, and [ARCHITECTURE.md](ARCHITECTURE.md) for the fuller narrative.

## PostgreSQL Setup & Validation (infrastructure, not a product milestone)

PostgreSQL is now this project's first-class **intended production database**, configured and made a hard requirement whenever `DEBUG=False` — but genuine runtime validation (migrating against a live server, exercising constraints/concurrency/query plans) could not be completed in this environment, because no PostgreSQL server, client, or driver has ever existed here. This was confirmed by inspection (no `psql`, `pg_config`, `docker`, or `postgres` binary anywhere on `PATH`; port 5432 unreachable; no relevant environment variables) before any code was written, not assumed. Every claim below is scoped precisely to what was actually verified.

### What changed

- **Driver**: `psycopg` (v3, the modern driver Django 5 documents as its primary recommendation, over the older `psycopg2`) — `psycopg==3.2.3` + `psycopg-binary==3.2.3` added to `requirements.txt` and installed into this project's own `.venv`. Django's `django.db.backends.postgresql` backend auto-detects and uses whichever of `psycopg`/`psycopg2` is installed; no `ENGINE` string needed to change.
- **`pathwayjobs/settings.py`**: production (`DEBUG=False`) now refuses to start at all if `DATABASE_URL` is unset — `raise ImproperlyConfigured(...)` at import time — rather than silently falling back to the SQLite default `env.db()` would otherwise resolve to. Local dev/test (`DEBUG=True`, this project's own `.env` default) is completely unaffected: no `DATABASE_URL` still means SQLite, exactly as before this change. When `DATABASE_URL` *is* a Postgres URL and `DEBUG=False`, `CONN_MAX_AGE=60` (env-overridable) and `CONN_HEALTH_CHECKS=True` are also applied — standard, infrastructure-free Django connection-persistence settings, gated to production only so the SQLite dev/test path keeps Django's own default (a fresh connection per request) unchanged.
- **`.env`/`.env.example`**: documented `DATABASE_URL`'s Postgres form (including `?sslmode=require`, which most hosted providers require) and the new `CONN_MAX_AGE` variable. No real credentials in either file; `.env` remains gitignored.
- **Five new automated tests** (`pathwayjobs/tests.py`) — each spawns a real, separate Python subprocess with a controlled environment (Django settings are only evaluated once per process, so this is the only way to actually exercise the module-level fail-fast logic, not just assert on it): production without `DATABASE_URL` fails to start with the expected error; production with a Postgres `DATABASE_URL` starts cleanly and configures `ENGINE`/`OPTIONS`/`CONN_MAX_AGE`/`CONN_HEALTH_CHECKS` correctly; local dev is unaffected either way.

### What was verified, and how

- **The driver is genuinely functional, not just importable.** `manage.py migrate --plan` (and `sqlmigrate`) against a configured-but-unreachable Postgres URL produced a real `psycopg.OperationalError` from an actual TCP-level connection attempt to `127.0.0.1:5432` — proof the driver correctly speaks the Postgres wire protocol up to the point of finding no server there, not a Python import or configuration error.
- **Settings resolution** — confirmed directly (not assumed) via the five tests above: `DATABASE_URL=postgres://...?sslmode=require` resolves to `ENGINE=django.db.backends.postgresql`, `OPTIONS={"sslmode": "require"}` (query-string parameters are parsed automatically by `django-environ`'s own `env.db()` — nothing here hand-parses a URL, per this project's "use an established approach, not a fragile custom parser" convention), `CONN_MAX_AGE=60`, `CONN_HEALTH_CHECKS=True`.
- **No SQL portability issues exist to find.** Every model/migration in this codebase uses portable Django ORM constructs only — confirmed by grepping the entire codebase for raw SQL, `.extra()`, and `connection.cursor()` (none exist). `verification.EvidenceVerification`'s five partial `UniqueConstraint`s and `notifications.Notification`'s partial `Index` (both introduced in Phases 3.1/3.3) use `condition=Q(...)`, Django's own backend-aware partial-index/constraint API — the same well-established Django feature on both SQLite (already exercised by this project's own test suite, including dedicated tests for both) and PostgreSQL, not a novel or fragile construct.
- **JSON fields** (`AssessmentQuestion.options`/`correct_keys`, `AssessmentResponse.selected_keys`, `AuditLog.metadata`, `StudentProfile.employment_interest`) all use Django's own cross-backend `JSONField` — native `jsonb` on Postgres, a portable fallback on SQLite, identical Python-level list/dict behavior either way, no application code aware of the difference.
- **Index review** (`Application`, `Opportunity`, `StudentProfile`, `SavedCandidate`, `Notification`, `AssessmentAttempt`, `ExperienceParticipation`, `TaskSubmission`, `ExperienceEvaluation`, `EvidenceVerification`) — every existing custom index was inspected against the actual queries this codebase issues (not speculative). Conclusion: existing indexes already match real query patterns (`Application.status`/`submitted_at`, `Opportunity`'s five discovery-filter fields, `EvidenceVerification`'s `(source_type, status)` and five partial constraints, `Notification`'s two Phase 3.3 indexes); **no new index was added this phase** — none was justified by an actual observed query shape. One documented watch item: `StudentProfile` has no composite index on `(visibility, is_discoverable)` (Phase 2.6's talent-discovery filter) — not added, since Phase 2.6's own `MAX_CANDIDATES_EVALUATED` cap and this being a simple boolean-equality filter make it a low-priority, unconfirmed need; revisit with real production query data, not speculation.

### What could not be completed, and why

- **No live PostgreSQL migration run.** `manage.py migrate` against a real Postgres database was not executed — no server exists in this environment. The generated migrations (including `verification.0001_initial`'s partial constraints and `notifications.0001_initial`/`0002_alter_notification_options`'s partial index) have only ever been applied to SQLite.
- **No PostgreSQL schema inspection.** Tables/indexes/constraints as PostgreSQL would actually create them were not inspected (`\d`, `pg_indexes`, etc.) — this requires the migration run above to have happened first.
- **No PostgreSQL test suite run**, no `select_for_update()` concurrency test against real row-level locking (SQLite is a documented no-op here — see "Experience Opportunities" in ARCHITECTURE.md — so this has never been genuinely verified on any backend in this project), no notification-idempotency race test against a real second connection, no `EXPLAIN ANALYZE` query-plan inspection.
- **The full SQLite regression suite is unaffected and still green**: 849/849 (844 existing + 5 new settings tests), confirmed after every change in this phase.

### Remaining external setup (cannot be completed without a real PostgreSQL instance)

1. Provision a PostgreSQL server (a managed instance from any provider, or a local install/Docker if this environment later gains one).
2. Set `DATABASE_URL` (with `?sslmode=require` if the provider needs it) in that environment's real `.env` or platform secret store — never committed.
3. Run `manage.py migrate` against it and inspect the resulting schema.
4. Run the full test suite with `DATABASE_URL` pointed at that instance (`DATABASE_URL=postgres://... pytest` — no `pytest.ini` change needed; this project's existing `--reuse-db` avoidance is specifically an OneDrive-sync/SQLite workaround, documented in `pytest.ini`, and doesn't apply to a real Postgres run).
5. Exercise the concurrency-sensitive paths for real (`experiences/services.py::accept_applicant_into_experience`'s `select_for_update()`, notification idempotency under a genuine concurrent retry) against real row-level locking.
6. Only then can this project honestly claim "PostgreSQL-validated" rather than "PostgreSQL-ready" — see ROADMAP.md.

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

Belongs to an `Employer` (`employer`, FK, `related_name="opportunities"`). Core fields: `title`, `opportunity_type` (`job`/`internship`/`experience` — `experience` added Milestone 2.8, see ARCHITECTURE.md's "Experience Opportunities"), `employment_type` (full-time/part-time/contract/temporary for jobs; internship/internship-to-full-time/internship-to-part-time for internships; no valid values at all for `experience` — validated against `opportunity_type` in `clean()`), `description`, `location`, `work_mode` (reuses `Employer.WorkMode` rather than redefining the same three choices twice).

Requirements metadata: `education_requirement`, `education_notes`, `experience_requirement` remain informational only (no matching/filtering logic acts on them). `required_skills`/`preferred_skills` (M2M to `Skill`) were informational-only through Milestone 3.1 — **as of Milestone 3.2, these are read by `students/intelligence.py` to build the evidence-to-requirement matrix**, the first code in this codebase to actually act on them; no schema change was needed since the fields already existed since Phase 2.3.

Compensation: `compensation_type` (`range`/`unpaid`/`competitive`), `compensation_min`/`compensation_max` (`Decimal`), `compensation_currency` (3-letter code, no hard-coded USD), `pay_period`. `compensation_max < compensation_min` is rejected in `clean()`.

Real-world experience fields (Milestone 2.8, optional and simply unused for job/internship — same "opportunity-wide but not always applicable" pattern as `education_requirement`/`experience_requirement`): `expected_outcomes` (text), `duration_weeks`/`weekly_hours_estimate` (positive integers, nullable), `start_date`/`end_date` (nullable dates, `end_date` before `start_date` rejected in `clean()`).

Lifecycle: `application_deadline` (nullable date), `openings` (positive integer, default 1 — purely informational for job/internship, unchanged since Phase 2.3; a real, enforced capacity for `experience` opportunities, see `ExperienceParticipation` below), `status` (`draft`/`published`/`paused`/`closed`/`archived`, default `draft`), `created_at`/`updated_at` (auto), `published_at`/`closed_at` (set only by `services.transition_opportunity_status`, never directly). Indexed on `status`, `opportunity_type`, `work_mode`, `published_at`, `application_deadline` — the fields the public listing actually filters/sorts on.

**Staff moderation (Milestone 3.4, three new columns, no new table):** `is_disabled_by_staff` (boolean, default `False`), `disabled_at` (nullable datetime), `disabled_by` (FK to `User`, nullable, `SET_NULL`) — set only by `opportunities.services.disable_opportunity`/`restore_opportunity`, never directly. Deliberately orthogonal to `status` above, not a new value folded into it — see ARCHITECTURE.md's "Admin Operations" for why. The moderation reason itself is never stored here; it lives only in the corresponding `AuditLog.metadata`. Indexed on `is_disabled_by_staff` (the field `opportunities.queries.published_queryset()` filters on for every public discovery query).

### Skill (`opportunities.Skill`)

A flat lookup table: `name` (unique). Populated via `get_or_create_skill()` (case-insensitive lookup) from comma-separated employer input — deliberately not a taxonomy/category system, just enough structure for Phase 2.4+ matching to join on later.

### Application (`applications.Application`)

Belongs to an `Opportunity` (`opportunity`, FK, `related_name="applications"`) and a `User` (`student`, FK, `related_name="applications"` — deliberately the bare `User`, not a separate student-profile model, since none exists yet). Fields: `cover_letter` (required text), `resume` (optional file, protected storage — see Application System in [ARCHITECTURE.md](ARCHITECTURE.md)), `status` (`applied`/`under_review`/`shortlisted`/`interview`/`offer`/`hired`/`rejected`/`withdrawn`, default `applied`), `submitted_at`/`updated_at` (auto), `withdrawn_at` (set only on the withdraw transition).

**`UniqueConstraint(fields=["opportunity", "student"], name="unique_application_per_student_opportunity")`** — the actual duplicate-application guard; `applications/services.py::create_application` relies on the resulting `IntegrityError` under `transaction.atomic()` rather than a pre-check alone. One application per student per opportunity for its lifetime — a withdrawn application currently blocks re-applying (see ARCHITECTURE.md's Open Decisions).

Indexed on `status` and `submitted_at` — the fields the employer applicant list and student dashboard filter/sort on.

### ApplicationNote (`applications.ApplicationNote`)

Belongs to an `Application` (`related_name="notes"`) and an `author` (FK to `User`, always an employer in practice). Free-text `text` + `created_at`. Never serialized or rendered on any student-facing path — see ARCHITECTURE.md.

### JobOffer (`applications.JobOffer`, Milestone 3.7)

A structured, employer-issued offer on one `Application` (`application`, FK, `related_name="offers"` — no separate employer/student/opportunity FK, both are always reached through `application`, exactly like `ApplicationNote`). `status` (`pending`/`accepted`/`declined`/`withdrawn`/`expired`, default `pending`). `offered_title` (text), `compensation_amount` (decimal, nullable), `compensation_currency` (free ISO-4217 `CharField`, mirroring `Opportunity.compensation_currency` exactly rather than a second currency system), `compensation_period` (reuses `Opportunity.PayPeriod` directly), `start_date`/`expiration_date` (nullable dates), `message` (text, blank). `created_at`/`updated_at` (auto), `responded_at` (set only when the student accepts/declines, or when the offer lazily expires).

**`UniqueConstraint(fields=["application"], condition=Q(status="pending"), name="unique_pending_offer_per_application")`** — a *partial* unique constraint (same pattern `EvidenceVerification`/`CandidateInterest`/`OpportunityInvitation` already established): at most one pending offer per application at a time, but a withdrawn/declined/expired offer never blocks a new one. Indexed on `(application, status)`.

`Application.status == "offer"`/`"hired"` are unchanged since Phase 2.4, but as of this milestone the transition into either is only ever triggered from `applications/services.py::create_offer`/`accept_offer` — the generic employer pipeline action (`EMPLOYER_ACTION_TARGET_STATUS`) no longer includes `"offer"` or `"hire"`, closing what had been a real loophole (an employer could previously call the bare pipeline action and skip the offer entirely). See ARCHITECTURE.md's "Hiring Workflow" for the full reasoning.

### StudentProfile (`students.StudentProfile`)

One-to-one with `User` (`user`) — the same pattern as `Employer`, except auto-created via `get_or_create` rather than requiring an explicit create step (see ARCHITECTURE.md). Fields: `headline`, `about`, `avatar` (image, public `MEDIA_ROOT`), `country`, `city`, `linkedin_url`, `github_url`, `portfolio_url`, `resume` (optional file, the *same* `protected_storage`/`validate_resume_file` as `Application.resume` — not a second file-security system), `visibility` (`public`/`private`, default `private`), `work_mode_preference`, `employment_interest` (`JSONField`, a list of choice values validated in `clean()`), `availability`, `preferred_locations`, `is_discoverable` (boolean, default `False`, Milestone 2.6 — gates unprompted appearance in employer talent search; deliberately separate from `visibility`, see ARCHITECTURE.md's "Talent Discovery"; discovery requires both `visibility=public` and `is_discoverable=True`), `allow_employer_contact` (boolean, default `True`, Milestone 3.6 — gates whether an employer who can already *see* this profile may also *initiate* new `CandidateInterest`/`OpportunityInvitation` engagement against it; separate from `is_discoverable`, which only gates search results).

### Education / Project / Experience / Certification (`students.*`)

All FK to `StudentProfile` (`related_name="education"`/`"projects"`/`"experiences"`/`"certifications"`), `on_delete=CASCADE` — deleting a profile removes these, but nothing about `Application` cascades from them (see ARCHITECTURE.md's "deleting a profile section never touches application history"). `Education`/`Project`/`Experience` each carry a `currently_studying`/`is_current` boolean plus `start_date`/`end_date`, validated by a shared `_validate_date_range()` helper (`students/models.py`) enforcing: no end date while "currently active," and end date can't precede start date. `Project`/`Experience` have a `skills_used` M2M to `opportunities.Skill`. `Certification` has `is_verified` (default `False`, unused through Milestone 3.0 — **as of Milestone 3.1, a real, service-layer-maintained mirror of "does an active `EvidenceVerification` at `independently_verified` exist for this certification," never set anywhere else** — see "Evidence Verification" below). Note: `Certification` can no longer always be freely deleted once it has verification history — see `EvidenceVerification.certification`'s `on_delete=PROTECT` below.

### StudentSkill (`students.StudentSkill`)

Through-model: `student_profile` FK, `skill` FK to `opportunities.Skill`, `proficiency` (beginner/intermediate/advanced/expert), `is_verified` (default `False`, same reservation as `Certification.is_verified` was through Milestone 3.0 — **deliberately still unused as of Milestone 3.1**; `StudentSkill` is not one of the five source types `EvidenceVerification` supports, per the brief's own "potentially StudentSkill in future" framing). **`UniqueConstraint(fields=["student_profile", "skill"], name="unique_student_skill")`** — the database-level guard against adding the same skill twice, mirroring `Application`'s duplicate-prevention pattern.

### SavedCandidate (`students.SavedCandidate`, Milestone 2.6)

A bookmark, not a recruiting CRM — see ARCHITECTURE.md's "Talent Discovery". Belongs to an `Employer` (`employer`, FK, `related_name="saved_candidates"`) and a `User` (`student`, FK, `related_name="saved_by_employers"`, deliberately the bare `User` like `Application.student`, not `StudentProfile`, since a save doesn't depend on a profile existing at query time). `created_at` (auto). **`UniqueConstraint(fields=["employer", "student"], name="unique_saved_candidate")`** — the database-level guard against saving the same student twice, same pattern as `Application`/`StudentSkill`. No pipeline/stage/notes fields — `ApplicationNote` already covers per-opportunity commentary once a real application exists. Default ordering `-created_at` (most recently saved first). **Kept fully separate from `engagement.CandidateInterest` (Milestone 3.6)** — saving is a private employer bookmark with no effect visible to the student; expressing interest is a real, student-facing engagement action. See "Employer Talent Engagement" below.

### CandidateInterest (`engagement.CandidateInterest`, Milestone 3.6)

An employer's explicit, student-visible expression of interest in a candidate, independent of any opportunity. `employer` (FK, `related_name="candidate_interests"`), `student` (FK to `User`, `related_name="employer_interests"`), `status` (`active`/`accepted`/`declined`/`withdrawn`, default `active`), `message` (text, blank — the employer's own context, never PathwayJobs-generated), `created_at`/`updated_at` (auto), `responded_at` (nullable, set only when the student accepts/declines). **`UniqueConstraint(fields=["employer", "student"], condition=Q(status="active"), name="unique_active_candidate_interest")`** — a *partial* unique constraint (same pattern `EvidenceVerification` established in Phase 3.1): at most one active interest per employer/student pair, but a withdrawn or responded-to one never blocks a brand new interest later. Indexed on `(student, status)` and `(employer, status)` — the two shapes every engagement queue actually filters on.

### OpportunityInvitation (`engagement.OpportunityInvitation`, Milestone 3.6)

An employer's invitation for a specific student to apply to a specific one of their own opportunities. `opportunity` (FK, `related_name="invitations"` — no separate `employer` FK, ownership is always reached through `opportunity.employer`, exactly like `Application`), `student` (FK to `User`, `related_name="opportunity_invitations"`), `status` (`pending`/`accepted`/`declined`/`withdrawn`, default `pending`), `message` (text, blank), `created_at` (auto), `responded_at` (nullable). **`UniqueConstraint(fields=["opportunity", "student"], condition=Q(status="pending"), name="unique_pending_opportunity_invitation")`** — same partial-constraint pattern: at most one pending invitation per opportunity/student pair. Indexed on `(student, status)` and `(opportunity, status)`. Accepting an invitation never creates an `Application` row — it only flips this record's own `status`; the student still applies through the unmodified Phase 2.4 apply flow.

### EmployerTalentSearch (`saved_searches.EmployerTalentSearch`, Milestone 3.8)

An employer's saved talent-discovery filter. `employer` (FK, `related_name="talent_searches"`), `name` (max 100 chars), `criteria` (`JSONField`, default `{}` — a small, strictly validated dict, never arbitrary client JSON; see `saved_searches/criteria.py::TalentSearchCriteriaSerializer` for the schema, validated before every write, not just at read time), `criteria_version` (positive integer, default 1, bumped only when `criteria` itself changes — see below), `is_active` (boolean, default `True`), `created_at`/`updated_at` (auto). `Meta.ordering = ["-updated_at"]`. Indexed on `(employer, is_active)` and `is_active` — the two shapes alert evaluation and the owner's own list page actually filter on. Deliberately separate from `students.SavedCandidate` (Milestone 2.6) — a bookmark of one specific student has no alerting behavior; this is "tell me when someone *new* matches," a different lifecycle entirely. See ARCHITECTURE.md's "Talent Alerts & Saved Searches".

### StudentOpportunitySearch (`saved_searches.StudentOpportunitySearch`, Milestone 3.8)

The mirror of `EmployerTalentSearch` on the student side. `student` (FK to `User`, `related_name="opportunity_searches"`), `name`, `criteria` (`JSONField`, validated against `saved_searches/criteria.py::OpportunitySearchCriteriaSerializer` — deliberately does not support compensation-range or employment-type filtering, since `opportunities.queries.filter_opportunities` doesn't evaluate those today and this milestone introduces no new filtering capability), `criteria_version`, `is_active`, `created_at`/`updated_at`. Indexed on `(student, is_active)` and `is_active`.

**Neither model gained a `UniqueConstraint` beyond the implicit primary key** — a person may have several distinct saved searches (up to `MAX_SEARCHES_PER_OWNER = 20`, enforced in the service layer, not the database, since it's a soft product limit rather than a data-integrity rule). **`criteria_version` is the entire mechanism by which editing a search's criteria resets its "already alerted" state** — it's folded directly into the notification `event_key` (`notifications/services.py::notify_talent_search_match`/`notify_opportunity_search_match`), fully reusing Milestone 3.3's existing `Notification.event_key` + `UniqueConstraint(recipient, event_key)` idempotency guard rather than a new match-tracking table. No `SavedSearchMatch`/`AlertHistory`-style table exists or was considered necessary — see ARCHITECTURE.md's "Talent Alerts & Saved Searches" for the full reasoning, including the one existing-code gap this milestone had to close itself (`opportunity_matches_criteria` excluding a suspended employer's opportunities, since the shared `published_queryset()` does not do so on its own).

### Assessment (`assessments.Assessment`, Milestone 2.7)

One-to-one with `Opportunity` (`opportunity`, `related_name="assessment"`) — an opportunity has at most one assessment. Fields: `title`, `instructions` (text), `status` (`draft`/`active`/`inactive`, default `draft`), `passing_score` (nullable percentage 0-100 — null means "score only, no pass/fail threshold"), `skills` (M2M to `opportunities.Skill`, descriptive only — reuses the platform's one skill vocabulary, never writes to `StudentSkill`), `created_at`/`updated_at`. No `time_limit_minutes` field — deliberately not implemented this phase, see ARCHITECTURE.md's "Opportunity Assessments".

### AssessmentQuestion (`assessments.AssessmentQuestion`)

Belongs to an `Assessment` (`related_name="questions"`). Fields: `order` (integer, display order), `question_type` (`multiple_choice`/`multiple_select`/`short_answer`/`practical`), `text`, `points` (positive integer, default 1), `required` (boolean, default `True`), `options` (`JSONField`, list of `{"key": ..., "text": ...}` — safe to show any caller, carries no correctness information), `correct_keys` (`JSONField`, list of correct option key(s) — **never serialized on any student-facing endpoint**, see ARCHITECTURE.md and API.md). `options`/`correct_keys` are only meaningful for the two auto-graded types; `clean()` enforces at least two options, unique keys, every `correct_keys` entry referencing a real option, and exactly one correct key for `multiple_choice`.

### AssessmentAttempt (`assessments.AssessmentAttempt`)

Belongs to an `Assessment` (`related_name="attempts"`), an `Application` (`applications.Application`, `related_name="assessment_attempts"`), and a `User` (`student`, `related_name="assessment_attempts"` — stored directly, like `Application.student`, rather than derived only through `application`). Fields: `status` (`in_progress`/`submitted`, default `in_progress`), `started_at`/`submitted_at`/`graded_at` (the last nullable until every response leaves "pending review"), `score`/`max_score` (nullable positive integers, written once at grading time and never recomputed from the assessment's later state), `passed` (nullable boolean). **`UniqueConstraint(fields=["assessment", "application"], name="one_attempt_per_assessment_application")`** — the database-level no-retries guard; one attempt per application, for the assessment's lifetime.

### AssessmentResponse (`assessments.AssessmentResponse`)

Belongs to an `AssessmentAttempt` (`related_name="responses"`) and an `AssessmentQuestion` (`related_name="responses"`). Fields: `selected_keys` (`JSONField`, list — for the two auto-graded question types), `text_response`/`link_url` (for the two manually-reviewed types), `points_awarded` (nullable positive integer — **written exclusively by server-side grading code, never accepted as client input on any serializer**), `review_status` (`auto_graded`/`pending`/`reviewed`, default `pending`), `reviewer_feedback` (text), `reviewed_by` (FK to `User`, `SET_NULL`), `reviewed_at`. **`UniqueConstraint(fields=["attempt", "question"], name="one_response_per_attempt_question")`** — one response row per question per attempt, upserted on submit.

### ExperienceTask (`experiences.ExperienceTask`, Milestone 2.8)

Belongs to an `Opportunity` (`related_name="experience_tasks"`) — one shared task list per opportunity, the same structural choice as `AssessmentQuestion` belonging to `Assessment` rather than to an individual attempt. Fields: `order` (display order), `title`, `description`, `instructions`, `due_date` (nullable), `required` (boolean, default `True`), `skills` (M2M to `opportunities.Skill`, descriptive only — same reuse pattern as `Assessment.skills`).

### ExperienceParticipation (`experiences.ExperienceParticipation`)

Created the moment an employer accepts a student's application into a real-world experience — a separate concept from the `Application` itself (a student can apply without ever participating). `application` is a `OneToOneField` (`related_name="experience_participation"`) — the database-level no-retries/no-double-accept guard, one participation per application for its lifetime. `opportunity`/`student` are stored directly alongside `application`, the same intentional redundancy as `Application` storing `opportunity`/`student` directly. Fields: `status` (`accepted`/`in_progress`/`completed`/`withdrawn`/`cancelled`, default `accepted`), `accepted_at` (auto), `started_at`/`completed_at` (nullable, set only by the service-layer transition). Deliberately never linked to, or used to auto-populate, `students.Experience` (the Phase 2.5 self-reported work-history section) — see ARCHITECTURE.md's "Experience Opportunities" for why.

Capacity is enforced in `experiences/services.py::accept_applicant_into_experience`, not by a database constraint (counting active participations against `Opportunity.openings` isn't expressible as a simple `CheckConstraint`) — see ARCHITECTURE.md for the honest SQLite-vs-Postgres caveat on the `select_for_update()` locking this relies on.

### TaskSubmission (`experiences.TaskSubmission`)

Belongs to an `ExperienceParticipation` (`related_name="task_submissions"`) and an `ExperienceTask` (`related_name="submissions"`). Fields: `text_response`/`link_url` (what the student submitted — no file upload), `is_submitted` (boolean — `False` and a saved row means "draft," no row at all means "not started"), `submitted_at`, `reviewed` (boolean, default `False` — a bare "an employer looked at this," never a rating/score), `reviewed_at`, `reviewed_by` (FK to `User`, `SET_NULL`). **No score/points/rating field exists here at all** — Phase 2.8 records what was submitted, not how good it was; see ARCHITECTURE.md's "no ratings yet" boundary. **`UniqueConstraint(fields=["participation", "task"], name="one_submission_per_participation_task")`** — one submission row per task per participation, upserted on save/submit.

### ExperienceEvaluation (`experiences.ExperienceEvaluation`, Milestone 2.9)

One-to-one with `ExperienceParticipation` (`related_name="evaluation"`) — a participation has at most one evaluation, ever; this `OneToOneField` is the real database-level guard, not an application-level check. Deliberately holds no other foreign key: `student`/`employer`/`opportunity` are exposed as read-only `@property` methods delegating through `participation` (`participation.student`, `participation.opportunity.employer`, `participation.opportunity`) rather than duplicated columns — see ARCHITECTURE.md's "Employer Evaluation" for why that's safe (none of those relationships can change after a participation exists).

Eight rating fields, each `PositiveSmallIntegerField(null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(5)])` — nullable because a `draft` may be incomplete, range-validated (both at the model level and, via DRF's automatic validator introspection, at the API level) once a value is set: `quality_of_work`, `reliability`, `communication`, `problem_solving`, `ability_to_learn`, `deadline_management`, `professionalism`, `overall_performance`. Qualitative fields (all optional, length-capped to keep payloads reasonable): `strengths` (max 2000 chars), `areas_for_improvement` (max 2000), `overall_comments` (max 3000). Two recommendation fields, `would_work_again`/`would_consider_hiring` (`yes`/`maybe`/`no`, blank until answered) — the "hiring signals" the Phase 2.9 brief calls for, stored and displayed exactly as answered, never converted into a score.

Lifecycle: `status` (`draft`/`submitted`, default `draft` — no separate "locked" status, since nothing ever transitions out of `submitted`), `created_at`/`updated_at` (auto), `submitted_at` (set only by `services.submit_evaluation`, never directly). `missing_fields_for_submission()` lists the eight ratings plus the two recommendation fields as required for submission — comments are encouraged, not required, matching the Phase 2.9 brief's own explicit "Required" list.

### ExperienceEvaluationSkill (`experiences.ExperienceEvaluationSkill`)

Belongs to an `ExperienceEvaluation` (`related_name="skill_evaluations"`) and a `Skill` (`opportunities.Skill` — the one platform vocabulary, never a second taxonomy). Fields: `rating` (`PositiveSmallIntegerField`, 1-5, same validators as the evaluation's own rating fields), `comment` (optional, max 1000 chars). **`UniqueConstraint(fields=["evaluation", "skill"], name="unique_evaluation_skill")`** — one rating per skill per evaluation. Only a skill already tagged on one of the opportunity's own `ExperienceTask` rows may be rated — enforced in `experiences/services.py::set_skill_ratings`, not just the UI — matching the same "relevant skills" set `ExperienceParticipation.demonstrated_skills()` (Phase 2.8) already defines.

### Evidence Profile (Milestone 3.0) — no new table

Deliberately **not** a new model. `students/evidence.py::build_evidence_profile` reads directly from `AssessmentAttempt`, `ExperienceParticipation`, `TaskSubmission`, and `ExperienceEvaluation` (all above) plus the self-declared profile models (`StudentProfile`/`Education`/`Project`/`Experience`/`Certification`/`StudentSkill`) on every request — nothing is copied into a new table, and there is no write path at all. `EvidenceSource` (`self_declared`/`platform_recorded`/`employer_provided`, plus a reserved-but-unused `verified`) is a plain Python class of string constants used only to label the response, not a database column anywhere. As of Milestone 3.1, this same aggregation layer also reads `EvidenceVerification` (below) to attach a real trust badge to each card — see ARCHITECTURE.md's "Evidence Profile" and "Evidence Verification".

### EvidenceVerification (`verification.EvidenceVerification`, Milestone 3.1)

The one new table this milestone adds — a real, auditable record that an employer or PathwayJobs staff took a discrete action to raise a specific piece of evidence's trust level. See ARCHITECTURE.md's "Evidence Verification" for the full architectural reasoning (why explicit FKs over a `GenericForeignKey`, why `PLATFORM_RECORDED` is a defined choice that's never actually written, why revocation is staff-only).

Fields:
- `source_type` — `assessment_attempt` / `experience_participation` / `task_submission` / `experience_evaluation` / `certification`.
- Five nullable FKs, exactly one populated per row, matching `source_type`: `assessment_attempt` (FK to `assessments.AssessmentAttempt`, `CASCADE`), `experience_participation` (FK to `experiences.ExperienceParticipation`, `CASCADE`), `task_submission` (FK to `experiences.TaskSubmission`, `CASCADE`), `experience_evaluation` (FK to `experiences.ExperienceEvaluation`, `CASCADE`), `certification` (FK to `students.Certification`, **`PROTECT`** — see below). All five `related_name="verifications"`.
- `level` — `platform_recorded` (defined, never written by the service layer — see ARCHITECTURE.md) / `employer_confirmed` / `independently_verified`.
- `method` — `employer_confirmation` (used automatically for every `employer_confirmed` record) / `manual_document_review` (the only implemented `independently_verified` method) / `issuer_confirmation` / `external_source` (both defined, both rejected by the service layer — no real integration exists for either).
- `status` — `active` / `revoked`, default `active`.
- `verified_by` (FK to `User`, `SET_NULL`, nullable), `verified_at` (auto-set on creation), `notes` (free text, max 2000 chars, staff-only — never serialized to any student/employer/public-facing endpoint).
- `revoked_at` (nullable), `revoked_by` (FK to `User`, `SET_NULL`, nullable), `revocation_reason` (free text, max 2000 chars, required by the service layer whenever a revocation actually happens, staff-only same as `notes`).
- `created_at`/`updated_at` (auto).

**Five partial `UniqueConstraint`s** — one per source FK, each `fields=[<fk>, "level"], condition=Q(status="active")` — the database-level guard against two simultaneously-active verifications at the same level for the same evidence item. SQL's NULL-is-never-equal-to-NULL semantics mean only genuinely matching rows (same populated FK, same level, both active) ever collide; this is portable across SQLite and Postgres with no backend-specific SQL. Indexed on `(source_type, status)` for staff listing/filtering.

**`certification`'s `on_delete=PROTECT`, not `CASCADE`, is the one deliberately different choice among the five source FKs.** `Certification` is the only one of the five source models ever explicitly deleted anywhere in this codebase (`students/web_views.py::SectionDeleteView`); the other four are never deleted by any existing code path, so plain `CASCADE` is the honest, simplest choice for them. `PROTECT` means a certification with *any* verification history — active or revoked — can no longer be deleted at all; `SectionDeleteView` catches the resulting `ProtectedError` and shows a friendly message instead of a 500.

### Employer Talent Intelligence (Milestone 3.2) — no new table

Deliberately **not** a new model, and no schema change of any kind. `students/intelligence.py::build_evidence_matrix`/`build_comparison` read `Opportunity.required_skills`/`preferred_skills` (existing since Phase 2.3, previously unused for matching — see above) and `students/evidence.py::build_evidence_profile`'s already-computed result on every request; nothing is copied into a new table, and there is no write path at all. `EvidenceState` (`none`/`claimed`/`demonstrated`/`employer_confirmed`/`independently_verified`) is a plain Python class of string constants, exactly the same "Option A" pattern `EvidenceSource` (Milestone 3.0) and `EvidenceVerification.Level` (Milestone 3.1) already established — not a database column anywhere.

### Notification (`notifications.Notification`, Milestone 3.3)

A durable, informational record — never re-derived from a live join at read time. See ARCHITECTURE.md's "Notifications" for the full design rationale (idempotency, transaction placement, privacy).

Fields:
- `recipient` (FK to `User`, `CASCADE`, `related_name="notifications"`) — the one privacy boundary every query in this app filters on.
- `notification_type` — one of fifteen `TextChoices` values (see API.md for the full list), grouped into four coarser `Category` values (`applications`/`assessments`/`experiences`/`evaluations_evidence`) purely for `NotificationPreference` opt-out purposes.
- `title` (max 200 chars), `message` (max 500 chars) — plain text, computed once at creation time from real domain objects, never re-derived later.
- `url` (max 300 chars, blank allowed) — always server-generated via `django.urls.reverse()` at creation time, never accepted from a client; structurally cannot become an open redirect.
- `target_type`/`target_id` (informational only, same pattern as `core.AuditLog`'s own fields — never a live FK).
- `actor` (FK to `User`, nullable, `SET_NULL`, `related_name="+"`) — populated for internal/audit purposes, never serialized to the recipient this phase (see API.md).
- `event_key` (max 200 chars) — the idempotency key, always set by `notifications/services.py`, e.g. `"application:42:submitted"`.
- `read_at` (nullable) — explicit read-state timestamp, not a bare boolean, so "when" is preserved, not just "whether."
- `created_at` (auto).

**`UniqueConstraint(fields=["recipient", "event_key"])`** — the real idempotency guard; a retried business operation cannot produce two notifications for the same recipient and event, backstopping the service layer's own idempotent read-before-write check for a genuine concurrent race.

**Two indexes, chosen by inspecting actual query shapes, not added speculatively:**
- `Index(fields=["recipient", "-created_at"])` — the shape every list/ordering query in this app issues.
- A **partial** index, `Index(fields=["recipient", "-created_at"], condition=Q(read_at__isnull=True))` — covering only unread rows, matching the unread-count/unread-filtered-list query pattern specifically. Supported on both SQLite (used here) and Postgres.

`Meta.ordering = ["-created_at", "-id"]` — `-id` is a deliberate tiebreaker; `created_at` alone is not reliably unique enough to guarantee "newest first" under e.g. `bulk_create`.

### NotificationPreference (`notifications.NotificationPreference`, Milestone 3.3, extended Milestones 3.4/3.6/3.8/3.9)

One row per user (`user`, `OneToOneField`, `CASCADE`), auto-created on first access. Eight booleans (`applications_enabled`/`assessments_enabled`/`experiences_enabled`/`evaluations_evidence_enabled`/`account_enabled`/`engagement_enabled`/`saved_searches_enabled`/`messaging_enabled`), all defaulting `True` — an essential transactional notification is never silently off by default; a user has to actively opt out. `account_enabled` (Milestone 3.4) gates the new `Category.ACCOUNT` — employer-suspended/reactivated and opportunity-disabled/restored notifications. `engagement_enabled` (Milestone 3.6) gates `Category.ENGAGEMENT` — the eight new `CandidateInterest`/`OpportunityInvitation` notification types. `saved_searches_enabled` (Milestone 3.8) gates the new `Category.SAVED_SEARCHES` — `TALENT_SEARCH_MATCH`/`OPPORTUNITY_SEARCH_MATCH`. `messaging_enabled` (Milestone 3.9) gates the new `Category.MESSAGING` — `MESSAGE_RECEIVED` — named "messaging" rather than "messages" for the same reason the app itself is: this project already uses `django.contrib.messages` for flash messages. Disabling `messaging_enabled` only suppresses the notification row; it never affects whether a message is created, delivered, or readable — verified directly. Each of these categories exists for the same reason: a user must be able to turn one kind of alert off without turning off anything else.

### Conversation (`messaging.Conversation`, Milestone 3.9)

Contextual recruitment communication between one student and one employer — never a general messaging system. `student` (FK to `User`, `related_name="conversations"`) and `employer` (FK, `related_name="conversations"`) are stored directly, the same intentional redundancy `Application`/`ExperienceParticipation` already use, so ownership queries never need a join through the context row first. `context_type` (`application`/`experience`). Exactly one of `application` (`OneToOneField` to `applications.Application`, null) / `experience_participation` (`OneToOneField` to `experiences.ExperienceParticipation`, null) is ever set — enforced by a `CheckConstraint` (`conversation_exactly_one_context`), not just application code, proven directly by tests that attempt "neither set" and "both set" and get `IntegrityError` either way. The `OneToOneField`s are also the real "at most one conversation per application/participation" guard — a nullable `OneToOneField` still enforces uniqueness among its non-null values (NULL is never equal to NULL), the same pattern this codebase's partial-unique-constraint rows already rely on, so no separate uniqueness mechanism was needed.

Read-state: `student_last_read_at`/`employer_last_read_at` (both nullable `DateTimeField`s) — a deliberately minimal mechanism (the brief's own suggested shape), bumped both by an explicit mark-read action and whenever that same participant sends a message (a reply is itself evidence of having read everything up to that point). Denormalized last-message cache: `last_message_at`, `last_message_preview` (`CharField`, max 200), `last_message_sender` (FK, `SET_NULL`) — updated in the same transaction a `Message` is created, so the conversation-list page never loads every message in every conversation just to build a preview.

**Two indexes, chosen by the query shapes the list page and the nav/dashboard badge actually issue:** `Index(fields=["student", "-last_message_at"])` and `Index(fields=["employer", "-last_message_at"])`.

### Message (`messaging.Message`, Milestone 3.9)

Immutable by design — no `edited_at`, no soft-delete flag (Section 9's explicit instruction); a correction is a new message, not a rewrite of history. `conversation` (FK, `related_name="messages"`), `sender` (FK to `User`, `related_name="+"`), `body` (`TextField`, validated server-side against a 4,000-character maximum and a non-blank/non-whitespace-only requirement in `messaging/services.py::send_message` — not a DB-level `max_length`, the same "validate in the service layer, not the column" convention `CandidateInterest.message`/`JobOffer.message` already established), `created_at` (auto).

`Meta.ordering = ["-created_at", "-id"]` — newest-first, matching the API's own "page backwards from most recent" pagination (`-id` as a deliberate tiebreaker, the same reasoning `Notification.Meta.ordering` already documents). **Two indexes, both justified by an actual query this app issues, not speculative:** `Index(fields=["conversation", "-created_at"])` (the message-list-for-one-conversation query) and `Index(fields=["sender", "-created_at"])` (the rate-limit query — "how many messages has this sender created in the last 60 seconds," `services.py::_check_rate_limit`).

No `MessageReadReceipt` table — see `Conversation`'s two read-marker timestamps above. No `SavedSearchMatch`-style alert-history table either; a `Message` row *is* the communication record, and its own creation is the one and only trigger for a `MESSAGE_RECEIVED` notification (idempotent per-message via the existing `Notification.event_key` mechanism, `f"message:{message.pk}:received"` — naturally unique, since `message.pk` is).

## Admin Operations (Milestone 3.4) — no new tables

Every staff-operations query/write in this milestone reads or writes an existing table: `core.AuditLog` (audit trail — see above, unchanged schema), `accounts.User.is_active` (user suspension — an existing `AbstractUser` field, not a new column), `employers.Employer.verification_status`/`verified_at`/`verified_by` (employer suspension — Milestone 2.1's existing state machine, `transition_employer_status` gained an optional `reason: str` parameter, stored in `AuditLog.metadata`, not a new column on `Employer`), and `opportunities.Opportunity`'s three new columns documented above. See ARCHITECTURE.md's "Admin Operations, Moderation & Platform Health" for the full reasoning behind adding no new models.

`ModerationReport` (an optional abuse-reporting model the brief itself frames as conditional) was **not** built this milestone — a deliberate scope decision, recorded in ROADMAP.md, not an oversight.

## Evidence-Based Opportunity Matching (Milestone 3.5) — no new tables, no migration

Every field this milestone reads already exists: `Opportunity.required_skills`/`preferred_skills`/`work_mode`/`employment_type`/`education_requirement`/`experience_requirement` (all unchanged since Phase 2.3), and `StudentProfile.work_mode_preference`/`employment_interest` (unchanged since Phase 2.5/2.6). No `CandidateMatch` table or any other persistent match record exists or was considered necessary — a match is a pure function of `(opportunity, student's evidence)`, recalculated on every request, so it can never go stale relative to the source data it describes. `students.intelligence.RequirementRow` gained an `explanation: str` field; `students.intelligence.EvidenceMatrix` gained `other_requirements: list[OtherRequirementRow]` and `strengthen: list[str]` — all in-memory dataclass fields, not database columns.

## Employer Talent Engagement (Milestone 3.6) — two new tables, both new models justified above

`CandidateInterest` and `OpportunityInvitation` (see "Implemented Entities" above for full schema) are the only new tables — every eligibility check reads existing fields (`Employer.is_suspended`, `StudentProfile.allow_employer_contact`, `Opportunity.status`/`is_disabled_by_staff`/`is_expired`) rather than duplicating them. No `CandidateMatch`-style cache, no messaging/inbox table, no email-delivery table. See ARCHITECTURE.md's "Employer Talent Engagement" for the full reasoning behind exactly these two models and no others.

## Hiring Workflow (Milestone 3.7) — one new table

`JobOffer` (see "Implemented Entities" above) is the only new table. `ApplicationStatusHistory` and `InterviewRecord` — both suggested as *possible* new models by the brief itself — were deliberately not built: the timeline is already fully answerable from `core.AuditLog` (unchanged schema, just a new read-side helper, `applications.services.application_timeline()`), and the existing `INTERVIEW` status plus that same timeline already record "did an interview stage happen, and when" without a dedicated scheduling table. See ARCHITECTURE.md's "Hiring Workflow" for the full reasoning, including the one behavior change this milestone made to existing code (removing `"offer"`/`"hire"` from the generic employer pipeline-action dict).

## Talent Alerts & Saved Searches (Milestone 3.8) — two new tables

`EmployerTalentSearch` and `StudentOpportunitySearch` (see "Implemented Entities" above for full schema) are the only new tables. No `SavedSearchMatch`/`AlertHistory`/match-tracking table — duplicate-alert prevention reuses Milestone 3.3's existing `Notification.event_key` uniqueness guard, keyed by `criteria_version` rather than a second table. No new query capability was added to `students.queries`/`opportunities.queries` either — every match check calls the exact same `filter_talent_queryset`/`filter_opportunities` functions talent discovery and opportunity discovery already use. See ARCHITECTURE.md's "Talent Alerts & Saved Searches" for the full reasoning.

## Secure Recruitment Communication (Milestone 3.9) — two new tables

`Conversation` and `Message` (see "Implemented Entities" above for full schema) are the only new tables. No `MessageReadReceipt` table — two nullable timestamps on `Conversation` cover read-state for a two-participant conversation. No new notification-delivery table either — a message's own creation is the one trigger for an existing-shape `Notification` row, idempotent per-message via the already-existing `event_key` mechanism. No `MessageAttachment`/file-storage table — Milestone 3.9 is deliberately text-only (Section 44). See ARCHITECTURE.md's "Secure Recruitment Communication" for the full reasoning, including why an offer never gets a third conversation-context type and why an invitation never automatically creates one.

## Planned Entities (not yet implemented)

- **AI-assisted matching** — explicitly out of scope through Milestone 3.5/3.6/3.7/3.8 (see ARCHITECTURE.md's "Evidence-Based Opportunity Matching" and "Talent Alerts & Saved Searches"); the deterministic evidence matrix and the deterministic saved-search criteria are both structured so a future intelligence layer could consume them, but no such layer exists, and none is planned without a separate, explicit decision.
- **Unrestricted user-to-user messaging, message search, file attachments, message editing/deletion, and real-time delivery** (WebSockets/SSE/typing indicators) — Milestone 3.9's `messaging` app is deliberately contextual, text-only, immutable, and HTTP-refresh-based; see ARCHITECTURE.md's "Secure Recruitment Communication" for the boundary.
- **Persistent match history/snapshots** — every match (both Employer Talent Intelligence and saved-search evaluation) is calculated fresh; no historical record of "what a match looked like on date X" is kept.
- **`ApplicationStatusHistory` / `InterviewRecord`** — deliberately not built (see "Hiring Workflow" above); `core.AuditLog` and the existing `INTERVIEW` status already cover this milestone's actual needs.
- **Notification delivery beyond in-app** (email/push) — `Notification`'s shape was deliberately designed to make this additive later (a delivery layer consuming existing records), but no such layer exists yet; see ARCHITECTURE.md's "Notifications."
- **`ModerationReport`** (optional lightweight abuse-reporting model) — see "Admin Operations" above.
- **Saved-search notification digests/scheduling** — alerts are synchronous, in-app-only, one per genuinely new match; no daily/weekly digest, email delivery, or cron/Celery/Redis infrastructure exists for this feature, matching the brief's explicit boundary.

## Integrity Rules (already applied where relevant, and to carry forward)

- Stable primary keys, explicit foreign keys with `on_delete` chosen deliberately (`CASCADE` for `Employer.owner` since a profile has no meaning without its user; `SET_NULL` for `AuditLog.actor`/`Employer.verified_by`/`Notification.actor` so a deleted admin/actor doesn't corrupt history; `PROTECT` for `EvidenceVerification.certification`, Milestone 3.1, so a verification's audit trail can never be silently destroyed by a later delete of its source; `CASCADE` for `Notification.recipient`, Milestone 3.3, since a notification has no meaning without the user it was written for).
- Controlled status values via `TextChoices`, validated transitions in the service layer — not left to the database or the client.
- UTC timestamps throughout (`USE_TZ = True`).
- Indexes on fields used in admin filtering (`verification_status`) and audit lookups (`target_type`/`target_id`, `action`).
- No destructive migrations have been run against real data — this is still pre-launch.

## Migration and Retention

- Every schema change must be versioned (Django migrations) and reviewed; `manage.py makemigrations --check --dry-run` should pass in CI before merge.
- Backup/restore, encryption-at-rest, and retention-period policy are deferred until a real Postgres deployment exists — not relevant to the current local SQLite setup, but must be resolved before production launch.

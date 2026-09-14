# API Reference

Documents only endpoints that actually exist as of Milestone 2.6. Base path for everything below is the app's root URL (e.g. `http://127.0.0.1:8000`). This is the JSON API only — a separate, session-authenticated server-rendered web UI exists at the equivalent non-`/api/` paths (e.g. `/opportunities/`, `/find-opportunities/`, `/applications/`, `/profile/`, `/students/<username>/`, `/talent/`, `/talent/saved/`); see [ARCHITECTURE.md](ARCHITECTURE.md).

Authentication: `Authorization: Token <token>` header, obtained from register/login. All endpoints below except register/login require authentication.

Error format is DRF's default: `{"detail": "..."}` for permission/not-found/simple errors, or a per-field `{"field_name": ["error message"]}` object for validation errors. No stack traces or internal details are exposed (`DEBUG=false` in any real deployment — see [.env.example](.env.example)).

## Auth (`/api/auth/`)

### `POST /api/auth/register/`

Public. Creates a `student` or `employer` account (never `admin` — see [DATABASE.md](DATABASE.md)).

Request:
```json
{"username": "jdoe", "email": "jdoe@example.com", "password": "a-strong-password-1", "role": "student"}
```

- `201 Created` — `{"user": {...}, "token": "..."}`
- `400 Bad Request` — weak password, duplicate email/username, or `role` not in `student`/`employer`.

### `POST /api/auth/login/`

Public. DRF's built-in token-obtain view.

Request: `{"username": "...", "password": "..."}` → `200 OK` `{"token": "..."}`, or `400 Bad Request` on invalid credentials.

### `GET /api/auth/me/`

Authenticated. Returns the caller's own `id`/`username`/`email`/`role`. `401 Unauthorized` if not authenticated.

## Employers (`/api/employers/`, `/api/admin/employers/`)

### `POST /api/employers/`

Employer-role only (`403` otherwise). Creates the caller's own company profile. `verification_status` is always forced to `pending` regardless of what's submitted. `400 Bad Request` if the account already has a profile.

### `GET` / `PATCH /api/employers/me/`

Employer-role only. Retrieves or edits the caller's own profile. `verification_status`, `verified_at`, and `verified_by` are read-only here — submitting them is silently ignored, not an error. `404 Not Found` if the employer hasn't created a profile yet.

### `GET /api/admin/employers/`

Admin-role only (`403` otherwise). Paginated list of all employers. Optional `?status=pending|verified|rejected|suspended` filter.

### `GET /api/admin/employers/<id>/`

Admin-role only. Full detail view of any employer by ID.

### `POST /api/admin/employers/<id>/<action>/`

Admin-role only. `action` is one of `verify`, `reject`, `suspend`, `restore`.

- `200 OK` with the updated employer on a valid transition.
- `409 Conflict` if the transition isn't allowed from the employer's current state (e.g. calling `suspend` on a `pending` employer — it must be `verified` first).
- `400 Bad Request` if `action` isn't one of the four above.
- `403 Forbidden` for any non-admin caller, including the employer's own owner.

Valid transitions (see [ARCHITECTURE.md](ARCHITECTURE.md) for the full state diagram): `pending → verified|rejected`, `verified → suspended`, `suspended → verified`, `rejected → pending`.

## Opportunities (`/api/opportunities/`, `/api/employers/me/opportunities/`)

### `GET /api/opportunities/`

Public. Only ever returns `status=published` opportunities — drafts/paused/closed/archived are structurally excluded, not filtered client-side. Query params: `q` (searches title/description/employer name/skills), `type` (`job`/`internship`), `work_mode` (`remote`/`hybrid`/`onsite`), `location` (exact match), `sort` (`recent` default, or `deadline`). Paginated (`count`/`next`/`previous`/`results`, page size from `REST_FRAMEWORK.PAGE_SIZE`).

### `GET /api/opportunities/<id>/`

Public. `404 Not Found` for anything not `status=published` — a draft ID returns 404 regardless of caller, same as a nonexistent ID (this is deliberate: it never confirms a draft exists).

### `GET` / `POST /api/employers/me/opportunities/`

Employer-role only. `GET` lists the caller's own opportunities, every status. `POST` creates one (always starts `status=draft`, ignoring any `status` in the request body). `400 Bad Request` if the caller has no company profile yet, or on validation errors (e.g. `employment_type` invalid for the given `opportunity_type`, `compensation_max` below `compensation_min`).

Accepts `required_skill_names`/`preferred_skill_names` as lists of strings (write-only; auto-creates `Skill` rows case-insensitively). Returns `required_skills`/`preferred_skills` as lists of names, plus `missing_fields_for_publish` (list of human-readable reasons this opportunity can't be published yet — empty list means it can) and `is_expired`.

### `GET` / `PATCH /api/employers/me/opportunities/<id>/`

Employer-role only, scoped to the caller's own opportunities — `<id>` belonging to a different employer returns `404 Not Found`, never `403` (ownership is the queryset, not a check bolted on after fetching). `status`, `created_at`, `updated_at`, `published_at`, `closed_at` are read-only here regardless of what's submitted — status only ever changes via the action endpoint below.

### `POST /api/employers/me/opportunities/<id>/action/<action>/`

Employer-role only, same ownership scoping (`404` for another employer's `<id>`). `action` is one of `publish`, `pause`, `reopen`, `close`, `archive`.

- `200 OK` with the updated opportunity on a valid transition.
- `400 Bad Request` with `{"detail": "Cannot publish yet.", "missing_fields": [...]}` if `publish` is attempted while required fields are missing.
- `409 Conflict` if the transition isn't allowed from the current status (e.g. `archive` from `draft` is fine, but `publish` from `archived` is not).
- `400 Bad Request` if `action` isn't one of the five above.
- `403 Forbidden` for a non-employer caller; `401 Unauthorized` if unauthenticated.

Valid transitions (see [ARCHITECTURE.md](ARCHITECTURE.md)): `draft → published|archived`, `published → paused|closed`, `paused → published|closed`, `closed → archived`.

Note: the path includes a literal `action/` segment specifically to avoid colliding with `applications`' `.../opportunities/<id>/applicants/...` routes — an earlier version of this endpoint without it briefly shadowed those routes during development (caught by the applicant-list tests, fixed before release).

## Applications (`/api/opportunities/<id>/apply/`, `/api/my/applications/`, `/api/employers/me/opportunities/<id>/applicants/`, `/api/applications/<id>/resume/`)

### `POST /api/opportunities/<id>/apply/`

Student-role only. Body: `{"cover_letter": "...", "resume": <file, optional>}`. `resume` accepts `.pdf`/`.doc`/`.docx` up to 5MB (rejected otherwise). If `resume` is omitted and the student has one on their `StudentProfile` (Milestone 2.5), it's copied into a new, independent file for this application — a later change to the profile resume never alters an already-submitted application's resume.

- `201 Created` with the new application.
- `404 Not Found` if `<id>` isn't a published opportunity (same "never confirm a draft exists" rule as the opportunity endpoints).
- `400 Bad Request` — `{"detail": [...]}` — if the opportunity's deadline has passed, or the student already applied (the second case is the database `UniqueConstraint` surfacing as a friendly error, not a race-prone pre-check).
- `403 Forbidden` for a non-student caller; `401 Unauthorized` if unauthenticated.

### `GET /api/my/applications/`

Student-role only. Paginated list of the caller's own applications, every status.

### `GET /api/my/applications/<id>/`

Student-role only, scoped to the caller's own applications — another student's application ID returns `404 Not Found`.

### `POST /api/my/applications/<id>/withdraw/`

Student-role only, same ownership scoping. `200 OK` on success; `409 Conflict` if the application isn't in `applied`/`under_review` (withdrawal isn't reachable from later stages — see ARCHITECTURE.md).

### `GET /api/employers/me/opportunities/<id>/applicants/`

Employer-role only, scoped to the caller's own opportunity (`404` for another employer's `<id>`). Optional `?status=` filter. Paginated. Each result includes the applicant's minimal `student` info (`id`/`username`/`email`), the full `candidate_profile` (headline/about/skills/education/projects/experience/certifications/links — Milestone 2.5, `null` if the student never created a profile; ignores that student's general profile visibility, since this is a recruitment relationship, not the public profile page — see ARCHITECTURE.md), `resume_url`, and private `notes`.

### `GET /api/employers/me/opportunities/<id>/applicants/<app_id>/`

Employer-role only, same ownership scoping (`404` for an application that isn't the caller's own, via either a wrong opportunity or a wrong employer).

### `POST /api/employers/me/opportunities/<id>/applicants/<app_id>/action/<action>/`

Employer-role only, same ownership scoping. `action` is one of `review`, `shortlist`, `interview`, `offer`, `hire`, `reject`.

- `200 OK` with the updated application on a valid transition.
- `409 Conflict` if the transition isn't allowed from the current status.
- `400 Bad Request` if `action` isn't one of the six above.

Valid transitions (see [ARCHITECTURE.md](ARCHITECTURE.md)): `applied → under_review|rejected|withdrawn`, `under_review → shortlisted|rejected|withdrawn`, `shortlisted → interview|rejected`, `interview → offer|rejected`, `offer → hired`. Only `withdrawn` is student-only (via the endpoint above, not this one).

### `POST /api/employers/me/opportunities/<id>/applicants/<app_id>/notes/`

Employer-role only, same ownership scoping. Body: `{"text": "..."}`. `201 Created` with the updated application (including the new note). These notes are never exposed on any student-facing endpoint.

### `GET /api/applications/<id>/resume/`

Authenticated. Streams the resume file for download. Accessible only to the applying student or the employer who owns the opportunity — anyone else gets `404 Not Found` (not `403`), so the endpoint never confirms whether an application with that ID exists to an unauthorized caller. `404` also if no resume was uploaded.

## Students (`/api/students/me/...`, `/api/students/<username>/`)

### `GET` / `PATCH /api/students/me/`

Student-role only. Own profile — auto-created on first `GET`, unlike `Employer` (see ARCHITECTURE.md). Fields: `headline`, `about`, `avatar`, `country`, `city`, `linkedin_url`, `github_url`, `portfolio_url`, `resume`, `visibility` (`public`/`private`), `work_mode_preference`, `employment_interest` (list of choice values), `availability`, `preferred_locations`, plus read-only `profile_completeness` (0-100).

### `GET`/`POST /api/students/me/education/`, `GET`/`PATCH`/`DELETE /api/students/me/education/<id>/`

Student-role only, scoped to the caller's own profile — another student's education ID 404s. `400 Bad Request` if `currently_studying` is set alongside an `end_date`, or `end_date` precedes `start_date`.

### `GET`/`POST /api/students/me/projects/`, `GET`/`PATCH`/`DELETE /api/students/me/projects/<id>/`

Same ownership scoping. Accepts `skill_names` (write-only list of strings, auto-creates `Skill` rows via the same `get_or_create_skill` opportunities uses); returns `skills_used` as a list of names. Same date-range validation as Education (`is_current` in place of `currently_studying`).

### `GET`/`POST /api/students/me/experience/`, `GET`/`PATCH`/`DELETE /api/students/me/experience/<id>/`

Same pattern as Projects, plus `employment_type` (full-time/part-time/internship/contract/volunteer/freelance/apprenticeship).

### `GET`/`POST /api/students/me/certifications/`, `GET`/`PATCH`/`DELETE /api/students/me/certifications/<id>/`

Same ownership scoping. `400 Bad Request` if `expiration_date` precedes `issue_date`. `is_verified` is always read-only and always `False` in this phase.

### `GET`/`POST /api/students/me/skills/`, `GET`/`PATCH`/`DELETE /api/students/me/skills/<id>/`

Same ownership scoping. `POST` body: `{"skill_name": "...", "proficiency": "beginner|intermediate|advanced|expert"}` — resolves to a `Skill` row case-insensitively. `400 Bad Request` (not `500`) if the skill is already on the student's profile — the `UniqueConstraint` violation is caught and converted. `is_verified` is always read-only and always `False`.

### `GET /api/students/<username>/`

Public. Returns the same shape as `candidate_profile` above. `200 OK` if `visibility=public`, or if the caller is authenticated as that profile's own owner (a preview). `404 Not Found` otherwise — including for a nonexistent username or a student with no profile — so a private profile's existence is never confirmed to an unauthorized caller.

## Talent Discovery (`/api/talent/...`, Milestone 2.6)

A third, separate authorization path over student profile data — see ARCHITECTURE.md's "Talent Discovery" for why this is never merged with the public-profile or applicant-review paths above.

### `GET /api/talent/`

Employer-role only (`403` otherwise). Returns discoverable candidates only — `StudentProfile.visibility=public` AND `is_discoverable=true` AND an active user account; nothing here is reachable by browsing another way. Paginated (`count`/`next`/`previous`/`results`, plus `skill_match` and `sort` echoed back). Query params:

- `q` — deterministic keyword search across headline/about/skill names/education fields/project and experience titles/certification names. Plain `icontains`, no ranking.
- `skills` — comma-separated skill names.
- `skill_match` — `any` (default; candidate has at least one) or `all` (candidate has every listed skill).
- `work_mode`, `availability`, `employment_interest`, `education_field`, `country`, `city` — exact/`icontains` filters as appropriate; invalid choice values are ignored rather than erroring.
- `min_completeness` — integer 0-100; filters on the same `profile_completeness()` calculation shown on the candidate card (never a different number).
- `sort` — `recent` (default, by `updated_at`) or `completeness`. No "best match"/ranking sort exists.
- `page` — standard DRF pagination.

Each result is a lightweight candidate card (`TalentCardSerializer`): `username`, `headline`, `city`, `country`, `skills` (name list), education/project/experience counts, `work_mode_preference`, `employment_interest`, `availability`, `profile_completeness`, `updated_at`. Deliberately excludes email/phone — see ARCHITECTURE.md's "no contact-info overexposure."

### `POST /api/talent/<username>/save/`

Employer-role only. Idempotent — saving an already-saved candidate is a no-op, not an error. `201 Created` (`{"saved": true}`) the first time, `200 OK` (`{"saved": true}`) if already saved. `400 Bad Request` if the caller has no company profile yet (`SavedCandidate.employer` is a required FK — see ARCHITECTURE.md's live-testing bug note). `404 Not Found` if `<username>` isn't a student.

### `POST /api/talent/<username>/unsave/`

Employer-role only. `200 OK` (`{"saved": false}`) whether or not the candidate was previously saved. Same `400 Bad Request` no-company-profile guard as save.

### `GET /api/talent/saved/`

Employer-role only. Paginated list of the caller's own saved candidates only (ownership is the queryset: `SavedCandidate.objects.filter(employer=<caller's own Employer>)`), most-recently-saved first, using the same `TalentCardSerializer` as discovery. Same `400 Bad Request` no-company-profile guard.

## Not Yet Implemented

Training programs, assessments, evaluations, AI/ML-assisted matching or candidate ranking, messaging/notifications, and the broader admin/analytics endpoints described in the Phase 2 roadmap do not exist yet — do not write client code against them until they appear here.

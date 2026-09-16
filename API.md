# API Reference

Documents only endpoints that actually exist as of Milestone 3.3. Base path for everything below is the app's root URL (e.g. `http://127.0.0.1:8000`). This is the JSON API only — a separate, session-authenticated server-rendered web UI exists at the equivalent non-`/api/` paths (e.g. `/opportunities/`, `/find-opportunities/`, `/applications/`, `/profile/`, `/students/<username>/`, `/students/<username>/evidence/`, `/profile/evidence/`, `/talent/`, `/talent/saved/`, `/opportunities/<id>/assessment/`, `/opportunities/<id>/experience/`, `/experiences/`, `/experiences/<id>/evaluation/`, `/opportunities/<id>/candidates/<id>/intelligence/`, `/opportunities/<id>/compare/`, `/notifications/`, `/notifications/preferences/`, `/candidates/searches/`, `/opportunity-searches/`, `/messages/`, `/messages/<id>/`); see [ARCHITECTURE.md](ARCHITECTURE.md). There is no separate web UI for the staff-only Evidence Verification endpoints — same as employer verification (`/api/admin/employers/...`), those are API-only.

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

Admin-role only. `action` is one of `verify`, `reject`, `suspend`, `restore`. Optional form field `reason` — **required (non-empty after trimming) for `suspend`** (Milestone 3.4), ignored for the other three actions; stored in the resulting `AuditLog` entry's `metadata`, never on the `Employer` record itself.

- `200 OK` with the updated employer on a valid transition.
- `409 Conflict` if the transition isn't allowed from the employer's current state (e.g. calling `suspend` on a `pending` employer — it must be `verified` first).
- `400 Bad Request` if `action` isn't one of the four above, or if `suspend` is called with no reason.
- `403 Forbidden` for any non-admin caller, including the employer's own owner.

Valid transitions (see [ARCHITECTURE.md](ARCHITECTURE.md) for the full state diagram): `pending → verified|rejected`, `verified → suspended`, `suspended → verified`, `rejected → pending`. A `suspended` employer's `can_post_opportunities()` becomes `False` (Milestone 3.4, see "Admin Operations" below) — it is enforced when publishing/reopening an opportunity and when accessing talent discovery, not just displayed.

## Opportunities (`/api/opportunities/`, `/api/employers/me/opportunities/`)

### `GET /api/opportunities/`

Public. Only ever returns `status=published` opportunities not disabled by staff (`is_disabled_by_staff=False`, Milestone 3.4) — drafts/paused/closed/archived/staff-disabled are structurally excluded, not filtered client-side. Query params: `q` (searches title/description/employer name/skills), `type` (`job`/`internship`), `work_mode` (`remote`/`hybrid`/`onsite`), `location` (exact match), `sort` (`recent` default, or `deadline`). Paginated (`count`/`next`/`previous`/`results`, page size from `REST_FRAMEWORK.PAGE_SIZE`).

### `GET /api/opportunities/<id>/`

Public. `404 Not Found` for anything not `status=published`, or staff-disabled — a draft ID and a disabled published opportunity both return 404 regardless of caller, same as a nonexistent ID (this is deliberate: it never confirms one exists).

### `GET` / `POST /api/employers/me/opportunities/`

Employer-role only. `GET` lists the caller's own opportunities, every status. `POST` creates one (always starts `status=draft`, ignoring any `status` in the request body). `400 Bad Request` if the caller has no company profile yet, or on validation errors (e.g. `employment_type` invalid for the given `opportunity_type`, `compensation_max` below `compensation_min`).

Accepts `required_skill_names`/`preferred_skill_names` as lists of strings (write-only; auto-creates `Skill` rows case-insensitively). Returns `required_skills`/`preferred_skills` as lists of names, plus `missing_fields_for_publish` (list of human-readable reasons this opportunity can't be published yet — empty list means it can) and `is_expired`.

### `GET` / `PATCH /api/employers/me/opportunities/<id>/`

Employer-role only, scoped to the caller's own opportunities — `<id>` belonging to a different employer returns `404 Not Found`, never `403` (ownership is the queryset, not a check bolted on after fetching). `status`, `created_at`, `updated_at`, `published_at`, `closed_at` are read-only here regardless of what's submitted — status only ever changes via the action endpoint below.

### `POST /api/employers/me/opportunities/<id>/action/<action>/`

Employer-role only, same ownership scoping (`404` for another employer's `<id>`). `action` is one of `publish`, `pause`, `reopen`, `close`, `archive`.

- `200 OK` with the updated opportunity on a valid transition.
- `400 Bad Request` with `{"detail": "Cannot publish yet.", "missing_fields": [...]}` if `publish` is attempted while required fields are missing.
- `403 Forbidden` if `publish`/`reopen` is attempted while the owning employer isn't `verified` (pending/rejected/suspended) — Milestone 3.4; this was a pre-existing gap where `Employer.can_post_opportunities()` was defined but never actually enforced.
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

Employer-role only, same ownership scoping. `action` is one of `review`, `shortlist`, `interview`, `reject`.

- `200 OK` with the updated application on a valid transition.
- `409 Conflict` if the transition isn't allowed from the current status.
- `400 Bad Request` if `action` isn't one of the four above.

Valid transitions (see [ARCHITECTURE.md](ARCHITECTURE.md)): `applied → under_review|rejected|withdrawn`, `under_review → shortlisted|rejected|withdrawn`, `shortlisted → interview|rejected`, `interview → offer|rejected`, `offer → hired`. Only `withdrawn` is student-only (via the endpoint above, not this one). **`offer` and `hire` are deliberately not valid `<action>` values here as of Milestone 3.7** — those two transitions are reachable only through the offer endpoints below (`POST .../offer/` and a student accepting it), never as a bare pipeline action with nothing structured behind it — see ARCHITECTURE.md's "Hiring Workflow".

### `POST /api/employers/me/opportunities/<id>/applicants/<app_id>/notes/`

Employer-role only, same ownership scoping. Body: `{"text": "..."}`. `201 Created` with the updated application (including the new note). These notes are never exposed on any student-facing endpoint.

### `GET /api/applications/<id>/resume/`

Authenticated. Streams the resume file for download. Accessible only to the applying student or the employer who owns the opportunity — anyone else gets `404 Not Found` (not `403`), so the endpoint never confirms whether an application with that ID exists to an unauthorized caller. `404` also if no resume was uploaded.

### `GET /api/my/applications/<id>/timeline/` / `GET /api/employers/me/opportunities/<id>/applicants/<app_id>/timeline/` (Milestone 3.7)

Student- or employer-role respectively, same ownership scoping as the corresponding detail endpoint. Both return the identical shape — `[{"created_at", "label"}, ...]`, oldest first — built from `core.AuditLog`, never a second copy of the same history. Never includes private-note content (`ApplicationNote` isn't part of this at all).

### `GET` / `POST /api/employers/me/opportunities/<id>/applicants/<app_id>/offer/` (Milestone 3.7)

Employer-role only, same ownership scoping. `GET` returns the application's most recent `JobOffer` (any status) or `null` if none exists yet. `POST` creates a new one — body: `{"offered_title", "compensation_amount", "compensation_currency", "compensation_period", "start_date", "expiration_date", "message"}`, all but `offered_title` optional. `201 Created` on success, moving the application `INTERVIEW -> OFFER` in the same request.

- `400 Bad Request` if: the application isn't currently at `INTERVIEW`, the employer is suspended, the opportunity is staff-disabled, or a pending offer already exists for this application (`{"detail": "..."}`).
- `404 Not Found` for another employer's opportunity/application.

Response shape (shared with the student endpoints below): `{"id", "application_id", "opportunity_title", "employer_name", "student_username", "status", "offered_title", "compensation_amount", "compensation_currency", "compensation_period", "start_date", "expiration_date", "message", "created_at", "updated_at", "responded_at"}`.

### `POST /api/employers/me/opportunities/<id>/applicants/<app_id>/offer/withdraw/` (Milestone 3.7)

Employer-role only, same ownership scoping. `200 OK` on success. `400 Bad Request` if the employer is suspended; `409 Conflict` if there's no currently-`pending` offer to withdraw (including one that just lazily expired). The offer record is never deleted — only its `status` changes.

### `GET /api/my/offers/` / `GET /api/my/offers/<id>/` (Milestone 3.7)

Student-role only. Same response shape as the employer offer endpoint above. List is paginated; another student's offer `<id>` `404`s.

### `POST /api/my/offers/<id>/<action>/` (Milestone 3.7)

Student-role only, ownership-scoped. `action` is `accept` or `decline`. `200 OK` with the updated offer on success — accepting also moves the application to `hired` in the same atomic operation (never a two-step process a concurrent request could interleave with). `409 Conflict` if the offer isn't currently `pending` (already responded to, withdrawn, or — checked lazily on every access — past its own `expiration_date`, in which case it's corrected to `expired` first and the response still `409`s). Declining never changes the application's own status — it stays at `offer` for the employer to act on next.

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

Employer-role only (`403` otherwise); also `403` if the caller's employer is currently `suspended` (Milestone 3.4 — "block new recruitment-action initiation" for a suspended employer; a merely-pending employer is unaffected). Returns discoverable candidates only — `StudentProfile.visibility=public` AND `is_discoverable=true` AND an active user account; nothing here is reachable by browsing another way. Paginated (`count`/`next`/`previous`/`results`, plus `skill_match` and `sort` echoed back). Query params:

- `q` — deterministic keyword search across headline/about/skill names/education fields/project and experience titles/certification names. Plain `icontains`, no ranking.
- `skills` — comma-separated skill names.
- `skill_match` — `any` (default; candidate has at least one) or `all` (candidate has every listed skill).
- `work_mode`, `availability`, `employment_interest`, `education_field`, `country`, `city` — exact/`icontains` filters as appropriate; invalid choice values are ignored rather than erroring.
- `min_completeness` — integer 0-100; filters on the same `profile_completeness()` calculation shown on the candidate card (never a different number).
- `sort` — `recent` (default, by `updated_at`) or `completeness`. No "best match"/ranking sort exists.
- `page` — standard DRF pagination.

Each result is a lightweight candidate card (`TalentCardSerializer`): `username`, `headline`, `city`, `country`, `skills` (name list), education/project/experience counts, `work_mode_preference`, `employment_interest`, `availability`, `profile_completeness`, `updated_at`. Deliberately excludes email/phone — see ARCHITECTURE.md's "no contact-info overexposure."

### `POST /api/talent/<username>/save/`

Employer-role only; also `403` for a suspended employer, same as discovery above. Idempotent — saving an already-saved candidate is a no-op, not an error. `201 Created` (`{"saved": true}`) the first time, `200 OK` (`{"saved": true}`) if already saved. `400 Bad Request` if the caller has no company profile yet (`SavedCandidate.employer` is a required FK — see ARCHITECTURE.md's live-testing bug note). `404 Not Found` if `<username>` isn't a student.

### `POST /api/talent/<username>/unsave/`

Employer-role only. `200 OK` (`{"saved": false}`) whether or not the candidate was previously saved. Same `400 Bad Request` no-company-profile guard as save.

### `GET /api/talent/saved/`

Employer-role only. Paginated list of the caller's own saved candidates only (ownership is the queryset: `SavedCandidate.objects.filter(employer=<caller's own Employer>)`), most-recently-saved first, using the same `TalentCardSerializer` as discovery. Same `400 Bad Request` no-company-profile guard.

## Opportunity Assessments (`/api/employers/me/opportunities/<id>/assessment/...`, `/api/opportunities/<id>/assessment/...`, Milestone 2.7)

A fourth, separate authorization path over related data — see ARCHITECTURE.md's "Opportunity Assessments". Employer endpoints are ownership-scoped through the opportunity (`404`, not `403`, for another employer's opportunity, same pattern as every other employer-scoped endpoint). Student endpoints require an existing `Application` to that opportunity (`404` without one — the same "has a recruitment relationship" gate `candidate_profile` uses).

### `GET` / `POST` / `PATCH /api/employers/me/opportunities/<id>/assessment/`

Employer-role only, ownership-scoped. `GET` retrieves the opportunity's assessment (`404` if none exists). `POST` creates it (`400 Bad Request` if one already exists — one assessment per opportunity). `PATCH` edits title/instructions/passing_score/skills — always allowed, even once attempts exist (see below). `status` is always read-only here; it only changes through the action endpoint. Response includes `question_count`, `total_points`, `has_attempts`, and `missing_requirements_for_activation` (empty list once it can be activated).

### `POST /api/employers/me/opportunities/<id>/assessment/action/<action>/`

Employer-role only, ownership-scoped. `action` is `activate` or `deactivate`.

- `200 OK` with the updated assessment on a valid transition.
- `400 Bad Request` with `{"detail": "Cannot activate yet.", "missing_requirements": [...]}` if `activate` is attempted with no questions.
- `409 Conflict` if the transition isn't allowed from the current status (`draft → active`, `active → inactive`, `inactive → active`).

### `GET` / `POST /api/employers/me/opportunities/<id>/assessment/questions/`, `GET`/`PATCH`/`DELETE .../questions/<q_id>/`

Employer-role only, ownership-scoped. Includes `correct_keys` — this is the owner-facing serializer; never reused on any student-facing endpoint. `400 Bad Request` for invalid `options`/`correct_keys` (fewer than two options, a `correct_keys` entry with no matching option, more than one correct key for `multiple_choice`, etc.). **`409 Conflict` on create/update/delete once the assessment has any attempt at all** (`has_attempts=true`) — question content and scoring are frozen at that point; see ARCHITECTURE.md's "Historical Integrity" note for why this is a narrower guard than it looks (already-graded results are safe regardless, by construction).

### `POST /api/employers/me/opportunities/<id>/assessment/questions/<q_id>/move/`

Employer-role only, ownership-scoped, same `409` freeze rule as above. Body: `{"direction": "up"|"down"}`. Swaps `order` with the adjacent question.

### `GET /api/employers/me/opportunities/<id>/applicants/<app_id>/assessment/`

Employer-role only, scoped through both the caller's own opportunity and that specific application (`404` for another employer's opportunity, or an application that isn't actually on it). Returns the full attempt: `status`, `display_status`, `score`/`max_score`/`percentage`/`passed` (all `null` until fully graded), and every `responses` entry (question text/type/points, the student's answer, `points_awarded`, `review_status`, `reviewer_feedback`). `404 Not Found` if the candidate hasn't started the assessment yet.

### `POST /api/employers/me/opportunities/<id>/applicants/<app_id>/assessment/responses/<resp_id>/review/`

Employer-role only, same scoping. Body: `{"points_awarded": <int>, "feedback": "..."}`. `points_awarded` is bounds-checked server-side against the question's own point value regardless of what's submitted. `409 Conflict` if the response is auto-graded (nothing to review) or the attempt hasn't been submitted yet.

### `GET /api/opportunities/<id>/assessment/`

Student-role only, requires an existing application to that opportunity (`404` without one, or if no `active` assessment exists). Returns assessment metadata (`title`, `instructions`, `passing_score`, `skills`, `question_count`, `total_points`) plus `attempt` (`null` if not started). **`questions` is populated only while the caller's own attempt is `in_progress`** — before starting or after submitting, it's an empty list; this is deliberate, not a caching gap. The question serializer used here has no `correct_keys` field at all — structurally absent, not filtered out.

### `POST /api/opportunities/<id>/assessment/start/`

Student-role only, same application requirement. Creates the attempt, or returns the existing one if already `in_progress` (safe to call again after navigating away). `400 Bad Request` if the assessment isn't currently active, the application was withdrawn, or it belongs to a different student/opportunity. `400 Bad Request` (a different message) if already `submitted` — no retries.

### `POST /api/opportunities/<id>/assessment/submit/`

Student-role only. Body: `{"responses": [{"question": <id>, "selected_keys": [...]}, {"question": <id>, "text_response": "...", "link_url": "..."}, ...]}` — one entry per answered question, in a single request (there is no separate per-question save endpoint in this phase). Grading for multiple_choice/multiple_select happens here, server-side, from each question's own stored `correct_keys`; **any other field in a response entry (a `score`, `points_awarded`, `passed`, etc.) is silently ignored** — verified by a dedicated test and live testing. `400 Bad Request` with `{"detail": "...", "question_ids": [...]}` if a required question was left unanswered. `409 Conflict` if the attempt was already submitted. Returns the graded (or "Awaiting Review") attempt, same shape as the employer result endpoint.

## Real-World Experience (`/api/employers/me/opportunities/<id>/experience/...`, `/api/experiences/...`, Milestone 2.8)

A real-world experience opportunity is created and discovered through the *existing* Opportunities endpoints above (`opportunity_type=experience`) — nothing new exists there. The endpoints below cover what's new: accepting an applicant into the experience, managing its shared task list, and the student's participation/submission flow.

### `POST /api/employers/me/opportunities/<id>/applicants/<app_id>/accept-experience/`

Employer-role only, ownership-scoped through the opportunity (`404` for another employer's opportunity/application, same as every other applicant-management endpoint). Creates an `ExperienceParticipation`.

- `201 Created` with the new participation.
- `400 Bad Request` with `{"detail": [...]}` if the opportunity isn't an `experience` type, the application is rejected/withdrawn, or it was already accepted.
- `409 Conflict` if the experience's `openings` capacity is already filled — **never silently overbooked**; see ARCHITECTURE.md's "Experience Opportunities" for the capacity-check mechanism (and its honest SQLite-vs-Postgres caveat).

### `GET` / `POST /api/employers/me/opportunities/<id>/experience/tasks/`, `GET`/`PATCH`/`DELETE .../tasks/<task_id>/`, `POST .../tasks/<task_id>/move/`

Employer-role only, ownership-scoped. Same shape/semantics as the assessment question endpoints (`skill_names` write-only, `skills` read-only, `move` body `{"direction": "up"|"down"}`). **`409 Conflict` on create/update/delete/move once any submission exists anywhere among the opportunity's tasks** — a looser freeze trigger than assessment questions ("once submitted work exists," not "once anyone has started"); see ARCHITECTURE.md.

### `GET /api/employers/me/opportunities/<id>/experience/participants/`

Employer-role only, ownership-scoped. Every participant for this opportunity — status, tasks, each one's submission (if any), and real, server-computed `progress` (`{"submitted": n, "total": n, "percent": n_or_null}`).

### `GET /api/employers/me/opportunities/<id>/experience/participants/<participation_id>/`

Employer-role only, ownership-scoped (`404` for another employer's opportunity or an unrelated participation). Same shape as the list, one participant.

### `POST /api/employers/me/opportunities/<id>/experience/participants/<participation_id>/action/<action>/`

Employer-role only, ownership-scoped. `action` is `start`, `complete`, or `cancel` — `withdraw` is deliberately not offered here, it's student-only (see below), same split as `Application`'s withdraw/employer-actions.

- `200 OK` with the updated participation on a valid transition.
- `409 Conflict` if the transition isn't allowed from the current status (`accepted → in_progress|withdrawn|cancelled`, `in_progress → completed|withdrawn|cancelled`).

### `POST /api/employers/me/opportunities/<id>/experience/participants/<participation_id>/submissions/<submission_id>/review/`

Employer-role only, same scoping. Marks a submission `reviewed` (with `reviewed_by`/`reviewed_at`) — **no score/rating field exists to set**; that's Phase 2.9.

### `POST /api/employers/me/opportunities/<id>/experience/participants/<participation_id>/verify/` (Milestone 3.1)

Employer-role only, same ownership scoping (`404` for another employer's participation). Creates (or, on a repeat call, idempotently returns) an `EMPLOYER_CONFIRMED`-level `EvidenceVerification` for this participation — see ARCHITECTURE.md's "Evidence Verification". Response is the viewer-safe badge shape (`level`/`level_label`/`explanation`/`verified_at`) — never the full staff record. `verified_by`/`status`/any other identity field in the request body is ignored; the confirming employer and timestamp are always server-derived.

### `POST /api/employers/me/opportunities/<id>/experience/participants/<participation_id>/submissions/<submission_id>/verify/` (Milestone 3.1)

Same as above, scoped to one submitted task instead of the whole participation.

### `GET /api/experiences/`

Student-role only. The caller's own participations only (ownership is the queryset), every status.

### `GET /api/experiences/<participation_id>/`

Student-role only, scoped to the caller's own participations — another student's participation ID returns `404 Not Found`, same "never confirm it exists" pattern used everywhere else.

### `POST /api/experiences/<participation_id>/withdraw/`

Student-role only, same ownership scoping. `409 Conflict` if not currently `accepted`/`in_progress`.

### `POST /api/experiences/<participation_id>/tasks/<task_id>/draft/`

Student-role only, scoped to the caller's own participation and a task actually belonging to that opportunity (`404` otherwise). Saves `text_response`/`link_url` without marking the task submitted — `409 Conflict` if the participation isn't currently `in_progress`.

### `POST /api/experiences/<participation_id>/tasks/<task_id>/submit/`

Student-role only, same scoping. Marks the submission final (`is_submitted=True`, `submitted_at` set). `400 Bad Request` if both `text_response` and `link_url` are blank. `409 Conflict` if the participation isn't `in_progress`. **Any other field in the body (`reviewed`, `points_awarded`, a status field, etc.) is silently ignored** — verified by a dedicated test and live testing.

## Employer Evaluation (`/api/employers/me/opportunities/<id>/experience/participants/<id>/evaluation/...`, `/api/experiences/<id>/evaluation/`, Milestone 2.9)

Structured performance evaluation of a *completed* experience participation — see ARCHITECTURE.md's "Employer Evaluation". A fifth authorization path over related data, following the same shape as the assessment/experience endpoints above: employer endpoints ownership-scoped through the opportunity, the student endpoint scoped to the caller's own participation and, uniquely here, additionally filtered to `status=submitted` — a `draft` is never returned to the student under any circumstance.

### `GET` / `POST` / `PATCH .../experience/participants/<participation_id>/evaluation/`

Employer-role only, ownership-scoped (`404` for another employer's participation). `GET` retrieves the evaluation (`404` if none started yet). **`POST` is idempotent** — unlike most create endpoints in this API, calling it again simply returns the existing draft rather than erroring, since "start an evaluation" is meant to be a normal, repeatable way back into "resume my draft." `400 Bad Request` with `{"detail": [...]}` if the participation isn't yet `completed`. `PATCH` updates a draft's ratings/comments/recommendations and, via a `skill_ratings` list (`[{"skill": <id>, "rating": 1-5, "comment": "..."}]`), its skill evaluations — replace-all semantics, same as the M2M-shaped inputs elsewhere in this API. `status`, `submitted_at`, and `participation` are always read-only here regardless of what's submitted. `400 Bad Request` for a rating outside 1-5, a non-numeric rating, or a `skill_ratings` entry referencing a skill not tagged on one of the opportunity's own tasks. **`409 Conflict` on `PATCH` once the evaluation is `submitted`** — every field is frozen, verified by a dedicated test and live testing (a `PATCH` attempt against a submitted evaluation left every field unchanged). **No `DELETE` exists on this endpoint at all**, draft or submitted (`405 Method Not Allowed`).

### `POST .../experience/participants/<participation_id>/evaluation/submit/`

Employer-role only, same scoping. `200 OK` with the now-`submitted` evaluation. `400 Bad Request` with `{"detail": [...]}` listing every still-missing required field (the eight ratings plus both recommendation fields) if the draft is incomplete. `409 Conflict` if already submitted.

### `GET /api/experiences/<participation_id>/evaluation/`

Student-role only, scoped to the caller's own participation. **`404 Not Found` for a `draft` evaluation exactly as if none existed at all** — the queryset filters on `status=submitted` before fetching, so a draft's existence (and its content, however complete) is never revealed to the student under any circumstance. Once `submitted`, returns every rating, comment, recommendation, and skill evaluation exactly as the employer wrote them — nothing summarized, nothing withheld beyond what's inherently employer-only (there is no such field in this phase). No `PATCH`/`DELETE` exists on this endpoint (`405 Method Not Allowed`).

## Evidence Profile (`/api/students/<username>/evidence/`, Milestone 3.0)

One endpoint, for every viewer — mirroring `GET /api/students/<username>/` exactly (same URL shape, same "student self / authorized employer / public" resolution), rather than a separate `/me/`-style route. Read-only by construction: there is no `POST`/`PATCH`/`DELETE` anywhere in this module, and none of the source data it reads (assessment results, experience/task records, employer evaluations) can be modified through it.

### `GET /api/students/<username>/evidence/`

`AllowAny` at the permission-class level — access is enforced entirely by what the response contains, not by blocking the request. Returns `404 Not Found` if the viewer isn't permitted to see this student's evidence profile *at all* (a union of three existing rules: the owner; `visibility=public`; or an employer with a live `Application` relationship to this student — see ARCHITECTURE.md's "Evidence Profile"), same "never confirm a private profile's existence" convention as `GET /api/students/<username>/`.

Once visible, the response has five parts:

- **`profile`** — the self-declared section (headline, about, links, skills, education, projects, self-reported experience, certifications, profile completeness), `source: "self_declared"`. Each certification carries `is_verified` (bool) and `verification` (the same badge shape described below, or `null` if never independently verified) — see Milestone 3.1 below.
- **`assessments`** — one card per fully graded `AssessmentAttempt` (`graded_at` not null) — an in-progress or awaiting-review attempt never appears. Each card: title, opportunity, employer, completion date, score/max/percentage/pass-fail, relevant skills, `source: "platform_recorded"`.
- **`experiences`** — one card per `COMPLETED` `ExperienceParticipation` — `accepted`/`in_progress`/`withdrawn`/`cancelled` never appear. Task count and submitted-task count, duration in weeks where recorded, relevant skills.
- **`work_samples`** — one card per submitted `TaskSubmission` belonging to a completed experience — a draft (`is_submitted=false`) or a submission tied to a still-in-progress experience never appears.
- **`evaluations`** — one card per `SUBMITTED` `ExperienceEvaluation` — a `draft` evaluation **never appears in this response under any circumstance**, for any viewer, including the evaluating employer themselves (it simply doesn't exist as evidence yet).
- **`summary`** — plain counts/sums computed from the exact same lists returned above (never a wider query): `completed_experience_count`, `submitted_task_count`, `completed_assessment_count`, `employer_evaluation_count`, `evidence_skill_count`, `total_experience_duration_weeks` (`null` if no completed experience has a recorded duration). No score of any kind.

**Per-section scoping for `assessments`/`experiences`/`work_samples`/`evaluations` (not `profile`, which follows the page-level gate alone):**

- The **owner** sees every item, across every employer they've ever worked with.
- An **authenticated employer** sees only items tied to opportunities *they* own — never another employer's, even if both have some relationship with this student.
- **Anonymous, another student, or an employer with no relationship to this student** sees none of these four sections at all (`[]`), even when the `profile` section above is visible because the student opted into public visibility.

**As of Milestone 3.1, every `assessments`/`experiences`/`work_samples`/`evaluations` card also carries:**

- **`verified`** (bool) — `true` only when the item has an *active*, *independently verified* `EvidenceVerification` record. `false` for platform-recorded or employer-confirmed items — matches this field's meaning since Milestone 3.0 (it has always specifically meant "independently verified," never "has any verification record at all").
- **`verification_label`** — `"Independently verified"` or `"Not independently verified"`, matching `verified`.
- **`verification`** — `{level, level_label, explanation, verified_at}`. `level` is one of `platform_recorded` / `employer_confirmed` / `independently_verified`. Assessments/experiences/work-samples default to `platform_recorded` (automatic, no stored record); evaluations default to `employer_confirmed` (an evaluation *is* the employer's confirmed judgment by construction); any of the four can be raised by a real employer-confirmation or staff independent-verification action. **Never includes staff notes, the verifier's identity, or revocation details** — those are staff-only, see "Evidence Verification" below.

## Evidence Verification (`/api/admin/verifications/...`, Milestone 3.1)

Staff-only (`IsAdminRole`) — no student/employer-facing endpoint exists here at all; the employer-facing "Confirm Evidence" action lives under `/api/employers/me/opportunities/.../verify/` (see "Real-World Experience" above). Mirrors `/api/admin/employers/...`'s shape exactly: list/detail/action, gated the same way, no separate web UI.

### `GET /api/admin/verifications/`

Staff-role only. Lists every `EvidenceVerification`, optionally filtered by `?source_type=`, `?status=`, `?level=`. Full staff-facing fields, including `notes`/`revocation_reason`/`verified_by_username`/`revoked_by_username` — never exposed on any non-staff endpoint.

### `GET /api/admin/verifications/<id>/`

Staff-role only. Full detail for one record, same fields as above.

### `POST /api/admin/verifications/verify/`

Staff-role only. Body: `{"source_type": "assessment_attempt"|"experience_participation"|"task_submission"|"experience_evaluation"|"certification", "source_id": <int>, "method": "manual_document_review", "notes": "..."}` (`notes` optional). Creates an `INDEPENDENTLY_VERIFIED` record — one endpoint for all five source types, not five separate ones, since the operation and its authorization rule are identical regardless of which evidence it targets. `404 Not Found` if `source_id` doesn't resolve to a real row of that type. `400 Bad Request` if `method` is anything other than `manual_document_review` — `issuer_confirmation`/`external_source` are defined values but rejected, since no real integration for either exists (never pretend one does). **Idempotent**: a second call for the same source returns the existing active record rather than duplicating. **`verified_by`/`status`/`verified_at`/any other identity or state field submitted in the body is silently ignored** — the verifying staff account and timestamp are always server-derived, verified by a dedicated test and live testing.

### `POST /api/admin/verifications/<id>/revoke/`

Staff-role only — universally, even for a record an employer originally created via the confirm-evidence action above; no actor other than staff is ever granted a revoke action in this phase. Body: `{"reason": "..."}`, required (`400 Bad Request` if blank/missing). Sets `status=revoked`, `revoked_by`/`revoked_at`/`revocation_reason`; the original record (and its original `notes`/`verified_by`/`verified_at`) is never deleted or overwritten. Revoking an already-revoked record is a no-op (the first revocation's reason/timestamp win). Re-verifying the same source afterward (a fresh call to `POST /api/admin/verifications/verify/`) creates a **new** record rather than reactivating the old one — both remain permanently queryable by staff.

## Employer Talent Intelligence & Evidence-Based Opportunity Matching (`/api/employers/me/opportunities/<id>/candidates/<student_id>/intelligence/`, `/api/employers/me/opportunities/<id>/compare/`, Milestone 3.2, extended Milestone 3.5)

Employer-only, nested under their own opportunity — matches one candidate's evidence (or a handful of candidates', side-by-side) against that opportunity's `required_skills`/`preferred_skills`. No score, no ranking, no AI — see ARCHITECTURE.md's "Employer Talent Intelligence" and "Evidence-Based Opportunity Matching".

### `GET /api/employers/me/opportunities/<id>/candidates/<student_id>/intelligence/`

Employer-role only, ownership-scoped to the caller's own opportunity (`404` for another employer's). The candidate must have a real `Application` to *this* opportunity — the same condition the existing candidate-review page already requires — a real student who never applied also `404`s, never confirming their existence. Response:

- **`requirements`** — one row per `required_skills`/`preferred_skills` skill (required first): `skill_name`, `priority` (`required`/`preferred`), `state` (`none`/`claimed`/`demonstrated`/`employer_confirmed`/`independently_verified`), `state_label`, `items` — every concrete evidence record supporting that skill (`source`, `source_label`, `title`, `state`, `state_label`, `detail`, `date`, `verification_level`, `verification_label`), never collapsed away even when several exist for one skill — and (Milestone 3.5) **`explanation`**, a deterministic human-readable sentence built only from the evidence that justifies the reported state (e.g. "Supported by a completed platform assessment.").
- **`other_requirements`** (Milestone 3.5) — non-skill requirements with a reliable, deterministic comparison: `requirement_type` (`work_mode`/`employment_type`/`education`/`experience`), `label`, `opportunity_value`, `candidate_value`, `state` (`supported`/`not_supported`/`not_enough_information`/`not_assessable`), `state_label`, `explanation`. Only work mode and employment type ever produce a real `supported`/`not_supported` verdict; education and experience are always `not_assessable` when the opportunity specifies one (no structured, reliable candidate-side field exists to compare against — see ARCHITECTURE.md), and location/availability never appear here at all.
- **`evidence_sources`** — plain counts: `assessments`, `experiences`, `work_samples`, `evaluations`, `certifications`, `independently_verified_certifications`. Certifications never appear in `requirements` — they carry no skill relationship in this data model at all.
- **`investigate`** — a small list of deterministic, rule-based decision-support strings (e.g. "PathwayJobs currently has no evidence for X — consider a practical assessment or an interview question"). Never AI-generated, never phrased as a verdict on the candidate.
- **`strengthen`** (Milestone 3.5) — the same underlying rows, phrased for the student instead (see the student-facing endpoint below); present here too since the response shape is shared, but the employer template never renders it.
- **`summary`** — `required_total`/`required_with_evidence`/`required_claimed_only`/`required_without_evidence`/`preferred_total`/`preferred_with_evidence`. Plain counts only — no percentage, no fit score, no aggregate of any kind.

### `POST /api/employers/me/opportunities/<id>/compare/`

Employer-role only, same ownership scoping. Body: `{"student_ids": [12, 18, 25]}` — 1 to 5 entries (`400 Bad Request` outside that range), duplicates silently deduplicated. Every candidate is individually re-validated against the same eligibility rule as the single-candidate endpoint; **if any one is ineligible, the entire request is rejected** with one generic `400 Bad Request` (`"One or more selected candidates are not available for comparison."`) rather than silently dropping it and returning a partial result, which would let a caller infer which IDs were valid applicants. Response: `{"opportunity_id", "opportunity_title", "candidates": [<the same shape as the single-candidate response above>, ...]}`, one entry per candidate, same requirement order for every candidate so a client can pivot into a side-by-side table directly.

### `GET /api/students/me/opportunities/<id>/match/` (Milestone 3.5)

Student-role only. The exact same response shape as the employer endpoint above, but for the caller's own evidence against one opportunity — there is no candidate ID anywhere in this URL, so there is nothing to spoof; the candidate is always `request.user`. `<id>` must be either a currently public opportunity (published, not staff-disabled) or one the student already has a real `Application` to (so a since-paused/closed/disabled opportunity they applied to doesn't 404 on them); anything else `404`s. `403 Forbidden` for a non-student caller, `401 Unauthorized` if unauthenticated.

## Notifications (`/api/notifications/...`, Milestone 3.3)

Shared by every authenticated role (`IsAuthenticated`, not `IsStudentRole`/`IsEmployerRole`) — one API for both students and employers, since both receive notifications. Every endpoint is scoped to `request.user` as recipient; a notification ID belonging to a different user always `404`s, never `403`, the same "never confirm existence" convention used everywhere else in this API.

### `GET /api/notifications/`

Paginated, newest first. `?unread=true` filters to unread only; `?type=<notification_type>` filters by type (see the full type list below). `?page_size=<n>` may request a larger page than the default (20), but is capped at 50 regardless of what's requested — `?page_size=100000` still returns 50 rows.

Each item: `{"id", "notification_type", "title", "message", "is_read", "created_at", "url", "actor"}`. `title`/`message` are the plain stored strings, immutable once created — see ARCHITECTURE.md's "Notifications" for why. `url` is always a same-origin, server-generated relative path (or `""`), never anything a client could turn into an open redirect. `actor` is always `null` this phase — reserved on the model but deliberately never resolved to an identity in the API yet (see ARCHITECTURE.md's "Actor privacy"). Internal fields (`event_key`, `target_type`, `target_id`) are never serialized.

Notification types: `application_submitted`, `application_status_changed`, `assessment_available`, `assessment_result_available`, `experience_application_accepted`, `experience_task_reviewed`, `experience_completed`, `experience_cancelled`, `employer_evaluation_submitted`, `evidence_independently_verified`, `evidence_verification_revoked`, `candidate_interest_received`, `candidate_interest_withdrawn`, `opportunity_invitation_received`, `opportunity_invitation_withdrawn`, `offer_received`, `offer_withdrawn`, `offer_expired`, `opportunity_search_match` (student-facing; the engagement four added Milestone 3.6, the offer three added Milestone 3.7, `opportunity_search_match` added Milestone 3.8 — see "Employer Talent Engagement"/"Hiring Workflow"/"Talent Alerts & Saved Searches" below); `new_application`, `application_withdrawn`, `assessment_completed`, `experience_task_submitted`, `employer_account_suspended`, `employer_account_reactivated`, `opportunity_disabled`, `opportunity_restored`, `candidate_interest_accepted`, `candidate_interest_declined`, `opportunity_invitation_accepted`, `opportunity_invitation_declined`, `offer_accepted`, `offer_declined`, `talent_search_match` (employer-facing; the account/moderation four added Milestone 3.4, the engagement four added Milestone 3.6, the offer two added Milestone 3.7, `talent_search_match` added Milestone 3.8). The five offer types belong to the existing `applications` preference category, not a new one; `opportunity_search_match`/`talent_search_match` belong to the new `saved_searches` category, gated by its own `saved_searches_enabled` preference. `message_received` (Milestone 3.9) is shared by both roles — the recipient is always the *other* participant in a conversation, resolved from the conversation itself, never from client input — and belongs to its own new `messaging` category, gated by `messaging_enabled` — see DATABASE.md.

### `GET /api/notifications/unread-count/`

`{"unread_count": <int>}` — a single efficient `COUNT` query regardless of how many notifications the recipient has (verified at 1,000+ rows for one user).

### `POST /api/notifications/<id>/read/`

Marks one of the caller's own notifications read (idempotent — marking an already-read notification again is a safe no-op, `read_at` never changes). `404 Not Found` for another user's notification ID.

### `POST /api/notifications/read-all/`

Marks every one of the caller's own unread notifications read in a single bulk database update (never a per-row loop — verified at 1,000+ unread rows for one user). Response: `{"marked_read": <count>}`. Never touches another user's notifications, even if they share the same request.

## Admin Operations (`/api/admin/...`, Milestone 3.4)

Admin-role only throughout (`IsAdminRole` — `401 Unauthorized` anonymous, `403 Forbidden` authenticated non-admin). Reuses the same `/api/admin/employers/...` endpoints documented above (now with the `reason` parameter) and Milestone 3.1's `/api/admin/verifications/...` unchanged — this section covers only what's new.

### `GET /api/admin/dashboard/`

Bounded aggregate counts only — every number is a single `.aggregate()`/`.count()` query, never a per-row Python loop, and the response shape stays the same size regardless of how many users/opportunities/applications exist. Returns `{"health": {...}, "needs_attention": {...}}`:

- `health`: one object per domain (`users`, `employers`, `opportunities`, `applications`, `experience_participations`, `evidence_verifications`, `notifications`), each a dict of named counts (e.g. `users.total`/`users.students`/`users.suspended`/`users.new_last_7d`), plus `generated_at`.
- `needs_attention`: a small fixed set of "who needs staff attention right now" counts (`employers_pending_verification`, `employers_suspended`, `opportunities_disabled`, `users_suspended`).

### `GET /api/admin/users/`

Paginated (25/page, capped at 100 via `?page_size=`). Optional `?role=student|employer|admin`, `?active=true|false`, `?q=<username-or-email-substring>` filters. Each row: `{"id", "username", "email", "role", "is_active", "date_joined"}` — never `password` or any other sensitive `AbstractUser` field.

### `POST /api/admin/users/<id>/<action>/`

`action` is `suspend` or `reactivate`. `suspend` requires a non-empty `reason` (`400` without one) and is refused (`400`) against the caller's own account or any account with `role=admin` — both are lockout-safety guards, not part of the underlying `is_active` mechanism itself. `409 Conflict` suspending an already-suspended account or reactivating one that isn't suspended. On success, returns the updated user row. Suspension takes effect on the account's *next* request (both token and session auth reject an inactive user automatically — see ARCHITECTURE.md's "Admin Operations") — an already-open session/held token stops working immediately, not just on next login.

### `GET /api/admin/opportunities/`

Paginated (25/page). Optional `?disabled=true|false`, `?status=<status>`, `?q=<title-or-employer-substring>` filters. Each row includes `application_count` (an annotated aggregate, not a per-row query) and `employer_name`/`disabled_by_username` — never application/applicant details or any student personal information.

### `POST /api/admin/opportunities/<id>/<action>/`

`action` is `disable` or `restore`. `disable` requires a non-empty `reason` (`400` without one), stored only in the resulting `AuditLog` entry — never on the opportunity itself. `409 Conflict` disabling an already-disabled opportunity or restoring one that isn't disabled. A disabled opportunity is immediately excluded from every public discovery surface (list, search, detail, apply — web and API alike) while every historical application/assessment/experience record on it remains fully intact and readable by its own employer; `status` (draft/published/paused/closed/archived) is untouched by either action.

### `GET /api/admin/audit/`

Paginated (25/page). Optional `?action=<action>`, `?actor=<user id>`, `?target_type=<type>` filters. Each row: `{"id", "actor_username", "action", "target_type", "target_id", "metadata", "created_at"}`. Append-only — `PATCH`/`DELETE`/`PUT` against this endpoint return `405 Method Not Allowed`; there is no write path here at all. Never reachable by any non-admin role.

## Employer Talent Engagement (`/api/employers/me/interests/...`, `/api/employers/me/invitations/...`, `/api/students/me/interests/...`, `/api/students/me/invitations/...`, Milestone 3.6)

The controlled layer between discovery/matching and formal hiring. Every action endpoint resolves "which employer"/"which student" from `request.user` only — a client-supplied `employer_id`/`student_id`/`status` in a request body is never read as authoritative. A wrong-owner `<pk>` on any action endpoint `404`s (ownership is the queryset).

### `GET /api/employers/me/interests/`

Employer-role only. Paginated (20/page, capped at 50). Optional `?status=active|accepted|declined|withdrawn`. Each row: `{"id", "employer_id", "employer_name", "student_id", "student_username", "status", "message", "created_at", "updated_at", "responded_at"}`.

### `POST /api/employers/me/candidates/<student_id>/interest/`

Employer-role only. Creates a `CandidateInterest` (`status=active`). `400 Bad Request` if: the employer is suspended, the caller has no company profile, or the candidate isn't currently reachable (contact disabled via `StudentProfile.allow_employer_contact`, or not visible to this employer through any existing access path — public profile or a real application relationship). `201 Created` with the new record on success. Duplicate active interest for the same pair is rejected the same way (the real guard is a database constraint, not this check alone).

### `POST /api/employers/me/interests/<id>/withdraw/`

Employer-role only, ownership-scoped. `200 OK` on success, `409 Conflict` if the interest isn't currently `active`.

### `GET /api/employers/me/invitations/`

Employer-role only. Same pagination as interests. Optional `?status=pending|accepted|declined|withdrawn`. Each row: `{"id", "employer_id", "employer_name", "opportunity_id", "opportunity_title", "student_id", "student_username", "status", "message", "created_at", "responded_at"}`.

### `POST /api/employers/me/opportunities/<id>/invite/<student_id>/`

Employer-role only. `<id>` must be one of the caller's own opportunities (`404` otherwise) — `400 Bad Request` if it isn't currently `published`, is staff-disabled, or is past its application deadline, or if the candidate isn't currently reachable (same rule as interest creation). `201 Created` with the new `OpportunityInvitation` (`status=pending`) on success. **Never creates an `Application`** — see "Applications" above for the unmodified apply flow the student still uses after accepting.

### `POST /api/employers/me/invitations/<id>/withdraw/`

Employer-role only, ownership-scoped. `200 OK` on success, `409 Conflict` if not currently `pending`.

### `GET /api/students/me/interests/` / `GET /api/students/me/invitations/`

Student-role only. Same shapes and pagination as the employer list endpoints above, scoped to the caller's own rows.

### `POST /api/students/me/interests/<id>/<action>/` / `POST /api/students/me/invitations/<id>/<action>/`

Student-role only, ownership-scoped (`404` for another student's record). `action` is `accept` or `decline`. `409 Conflict` if the record isn't currently in a respondable state (`active` for an interest, `pending` for an invitation). Accepting an invitation only flips its own status — apply via the normal opportunity apply endpoint separately.

## Talent Alerts & Saved Searches (`/api/employers/me/talent-searches/...`, `/api/students/me/opportunity-searches/...`, Milestone 3.8)

Deterministic saved-search alerts — not a recommendation/ranking/AI system. `criteria` is validated against a fixed, documented schema (see DATABASE.md); unrecognized keys are rejected (`400`), not silently ignored. Ownership is always `request.user`; a wrong-owner `<pk>` on any endpoint `404`s.

### `GET` / `POST /api/employers/me/talent-searches/`

Employer-role only. `GET`: paginated (20/page, capped at 50), each row: `{"id", "name", "criteria", "criteria_version", "is_active", "created_at", "updated_at"}`. `POST`: body `{"name", "criteria"}` (`criteria` optional, defaults to `{}`). `criteria` fields: `q`, `skills` (list, max 10), `skill_match` (`any`/`all`), `work_mode`, `availability`, `education_field`, `country`, `city`, `employment_interest`, `min_completeness` (0-100) — the exact params `filter_talent_queryset` already accepts, nothing more. `201 Created` on success. `400 Bad Request` if `name` is missing, `criteria` contains an unrecognized field or an invalid value, or the caller already has 20 saved searches (`MAX_SEARCHES_PER_OWNER`).

### `GET` / `PATCH` / `DELETE /api/employers/me/talent-searches/<id>/`

Employer-role only, ownership-scoped. `PATCH` accepts `{"name"}` and/or `{"criteria"}` (partial); changing `criteria` bumps `criteria_version`, which resets which future matches are treated as "new" for alerting purposes (see DATABASE.md). Renaming alone does not bump it. `DELETE` returns `204 No Content`.

### `POST /api/employers/me/talent-searches/<id>/<action>/`

Employer-role only, ownership-scoped. `action` is `activate` or `deactivate`. `200 OK` with the updated record. `400 Bad Request` for any other `action` value. An inactive search is never evaluated against new candidates.

### `GET` / `POST /api/students/me/opportunity-searches/`, `GET` / `PATCH` / `DELETE /api/students/me/opportunity-searches/<id>/`, `POST /api/students/me/opportunity-searches/<id>/<action>/`

Student-role only, otherwise the exact mirror of the employer endpoints above. `criteria` fields: `q`, `type`, `work_mode`, `location` — the exact params `filter_opportunities` already accepts. Deliberately does **not** support compensation range or employment-type filtering (no existing canonical discovery filter evaluates those).

**Alerting semantics (not an endpoint, but relevant to every write above):** an alert fires only on a genuinely *new* match — never on save (saving a search never scans/alerts against existing records), never twice for the same match (idempotent via the existing `Notification.event_key` mechanism, reset only by editing criteria), never for a record the recipient couldn't otherwise see through normal discovery (private/non-discoverable profiles, draft/paused/closed/archived/staff-disabled opportunities, or either side of a suspended employer, are all structurally excluded). Delivered as two new notification types under `notifications/`, gated by one new `saved_searches_enabled` preference — see "Notifications" below and DATABASE.md.

## Secure Recruitment Communication (`/api/messages/conversations/...`, `/api/my/applications/<id>/conversation/`, `/api/employers/me/opportunities/<id>/applicants/<id>/conversation/`, `/api/experiences/<id>/conversation/`, `/api/employers/me/opportunities/<id>/experience/participants/<id>/conversation/`, Milestone 3.9)

Contextual recruitment communication — never unrestricted user-to-user messaging. Every conversation requires a real, already-owned `Application` or `ExperienceParticipation`; there is no endpoint that accepts a bare student/employer id pair. Ownership is always `request.user`; a wrong-owner `<pk>` anywhere in this section `404`s.

### `POST /api/my/applications/<id>/conversation/` / `POST /api/employers/me/opportunities/<id>/applicants/<id>/conversation/`

Student-only / employer-only respectively. Opens (or returns the existing) conversation for that application — idempotent, never creates a second row for the same application. `200 OK` with the conversation.

### `POST /api/experiences/<id>/conversation/` / `POST /api/employers/me/opportunities/<id>/experience/participants/<id>/conversation/`

The experience-participation mirror of the above — a genuinely separate conversation from the application one for the same student/employer pair, never merged with it.

### `GET /api/messages/conversations/`

The caller's own conversations, whichever side of the relationship they're on. Paginated (20/page, capped at 50). Each row: `{"id", "context_type", "context_label", "other_participant", "application_id", "experience_participation_id", "last_message_preview", "last_message_at", "unread_count", "can_send_messages", "created_at"}`. `context_label` is a plain string (`"Application: <title>"`/`"Experience: <title>"`); `other_participant` is the employer's company name to a student viewer or the student's username to an employer viewer — never an email or any other private field.

### `GET /api/messages/conversations/<id>/`

The same shape as one row above — metadata only, never the message list itself.

### `GET` / `POST /api/messages/conversations/<id>/messages/`

`GET`: paginated (30/page, capped at 50), newest page first — page 1 is the most recent messages, each page's own contents newest-first within it. Each item: `{"id", "sender_username", "is_mine", "body", "created_at"}`. `POST`: body `{"body"}` (max 4,000 characters, rejected if empty/whitespace-only or over the limit). `201 Created` on success. `400 Bad Request` for an empty/too-long message or a conversation no longer open for new messages (see below). `429 Too Many Requests` if the sender has created 20+ messages in the last 60 seconds (`RATE_LIMIT_MAX_MESSAGES`/`RATE_LIMIT_WINDOW_SECONDS`). The sender is always `request.user` — there is no `sender`/`conversation` field on the request body capable of spoofing identity.

### `POST /api/messages/conversations/<id>/read/`

Marks the caller's own side of the conversation read as of now. Returns the updated conversation (`unread_count` reflects the change immediately).

**New-message eligibility (not an endpoint, but relevant to every `POST .../messages/` above):** historical messages always remain readable; only *new* messages are ever blocked, and only when the employer is suspended, the opportunity is staff-disabled, the application is `rejected`/`withdrawn`, or the experience participation is `withdrawn`/`cancelled`. Every other state — including `hired`, `offer`, and `completed` — stays open. An offer never gets its own conversation; offer-related messages use the same application conversation `JobOffer` belongs to. An invitation never automatically creates a conversation either — a real conversation becomes available once the student applies. Delivered as one new `message_received` notification type under `notifications/`, gated by one new `messaging_enabled` preference — see "Notifications" below and DATABASE.md. The notification never includes the message body, only the sender's display name and the conversation's context label.

## Not Yet Implemented

AI-assisted matching (the deterministic Phase 3.5 matcher and the deterministic Phase 3.8 saved-search criteria are both structured to make this additive later, but no such layer exists or is planned without a separate decision), persistent match history/snapshots, applicant percentile/ranking of any kind, candidate/talent scoring or "fit score" of any kind, evaluation amendment/versioning, structured training programs/modules, AI/ML-assisted grading/verification/notification-generation/message-generation/sentiment-analysis, candidate ranking, match percentage/fit score, "talent score"/"trust score"/leaderboards, a global "verified student" flag, real external credential-issuer integrations (`issuer_confirmation`/`external_source` verification methods are defined but rejected — see "Evidence Verification" above), timed or multi-attempt assessments, file-upload task submissions, unrestricted user-to-user messaging, message search, message editing/deletion, file attachments on messages, real-time delivery (WebSockets/SSE/typing indicators), and group chat (Milestone 3.9's messaging is deliberately contextual, one-to-one, text-only, immutable, and HTTP-refresh-based — see "Secure Recruitment Communication" above), email/push/SMS notification delivery or scheduled digests of any kind (in-app only exists, including for saved-search alerts and messages — see "Notifications"/"Talent Alerts & Saved Searches"/"Secure Recruitment Communication" above), a `ModerationReport`/abuse-reporting mechanism (deliberately deferred — see ARCHITECTURE.md's "Admin Operations"), an `ApplicationStatusHistory`/`InterviewRecord` model (deliberately not built — `core.AuditLog` and the existing `INTERVIEW` status already cover this — see ARCHITECTURE.md's "Hiring Workflow"), automatic bulk-rejection of other applicants when one is hired, automatic apply/contact/invite/save triggered by a saved search (every saved-search action stays a notification the user acts on themselves — see "Talent Alerts & Saved Searches" above), automatic messages triggered by a saved-search or talent alert match (alerts stay notifications only — see "Secure Recruitment Communication" above), any AI moderation/fraud detection/automated account or opportunity bans, and any automated hiring recommendation or decision do not exist yet — do not write client code against them until they appear here.

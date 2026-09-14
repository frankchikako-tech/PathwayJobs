# Architecture

## Status

Phase 2, Milestones 2.1-2.6 implemented: foundation (custom user with roles, token auth), the employer profile + verification workflow, the server-rendered employer dashboard, the opportunity (job/internship) creation/publishing/discovery system, the application + candidate management pipeline, the student talent profile system, and employer talent discovery. Everything below marked "(implemented)" exists and is tested; everything else is the plan for later milestones and is not yet built. Update this document at the end of each milestone.

## Purpose

PathwayJobs provides a talent pipeline connecting students with employers willing to train, evaluate, and hire — see [PRODUCT.md](PRODUCT.md) for the product rationale. This document covers the technical system that implements it.

## Stack (implemented)

- **Framework:** Django 5 + Django REST Framework (DRF) for the JSON API, plain Django views + templates for the server-rendered web UI.
- **Auth:** two transports over the *same* `User` model — DRF token authentication (`rest_framework.authtoken`) for the JSON API, and Django session authentication for the browser-facing web UI (login/dashboard/company-profile pages). This is one auth system with two front doors, not two separate systems. Registration (both the API and the web form) is restricted to `student`/`employer` roles; `admin` accounts are never self-service (see `accounts/serializers.py` and `accounts/forms.py`).
- **Frontend:** server-rendered Django templates, plain CSS (no framework/CDN dependency), no JS build pipeline. Chosen over a separate SPA to minimize toolchain overhead while the product is still being validated — see the Phase 2.2 decision record below.
- **Database:** SQLite locally and in tests (`db.sqlite3`, gitignored) — chosen for this environment because no Postgres server or Docker was available, and it lets the automated test suite run without extra infrastructure. Settings read `DATABASE_URL` via `django-environ`; pointing at Postgres in staging/production is a config change, not a code change, because no Postgres-specific SQL is used anywhere in the ORM layer.
- **Testing:** pytest + pytest-django, factory-boy for model fixtures.
- **Lint/format:** ruff.

## App Structure (implemented)

Django apps are split by domain, not by layer:

- `accounts` — the custom `User` model (`role`: student/employer/admin), registration, login, `/me`.
- `core` — cross-cutting concerns shared by every other app: the `AuditLog` model and DRF permission classes (`IsAdminRole`, `IsEmployerRole`, `IsStudentRole`).
- `employers` — company profile, the verification state machine (`views.py`, JSON API), and the employer-facing web UI: dashboard and company-profile editor (`web_views.py`, session-authenticated, server-rendered).
- `opportunities` — the `Opportunity` and `Skill` models, the publish/pause/close/archive state machine (`services.py`), owner-facing management + public discovery for both the JSON API (`views.py`, `serializers.py`) and the web UI (`web_views.py`), plus shared, allow-listed search/filter/sort query-building (`queries.py`) used by both front doors so they can't drift apart.
- `applications` — the `Application` and `ApplicationNote` models, the application-status state machine (`services.py`), student-facing apply/track/withdraw and employer-facing applicant-review flows for both the JSON API (`views.py`, `serializers.py`) and the web UI (`web_views.py`), and the protected resume-download path (`storage.py`, a second storage instance never wired to a public URL).
- `students` — `StudentProfile` plus four child resources (`Education`, `Project`, `Experience`, `Certification`) and the `StudentSkill` through-model, profile-management web UI (`web_views.py`, generic CRUD views shared across the four structurally-identical child resources) and API (`views.py`, `serializers.py`), the public profile page, the recruitment-facing `CandidateProfileSerializer`/candidate template partial consumed by `applications`, and (Phase 2.6) employer talent discovery — `SavedCandidate`, `queries.py`'s discovery functions, `talent_web_views.py`/`talent_views.py`/`talent_serializers.py`.

Planned, not yet created: `training` (programs, modules, enrollment), `evaluations` (structured performance evaluation + verified experience), any AI/ML matching or candidate ranking, `notifications`.

## Core Principles

- Business/domain logic lives in service functions (e.g. `employers/services.py::transition_employer_status`), not in views or serializers — views translate HTTP to service calls and back, they don't contain the rules themselves.
- State transitions that matter (like employer verification) go through an explicit allow-list, not a free-form status field a client can set directly. See "Verification State Machine" below.
- Every security- or business-sensitive state change writes an `AuditLog` entry with the actor, not just the outcome.
- Role checks happen server-side via DRF permission classes on every view — never inferred from what the frontend chooses to render.
- Object-level ownership (a user can only edit their own employer profile, etc.) is enforced in `get_object()`/`get_queryset()`, not left to the client to request the "right" ID.

## Verification State Machine (implemented)

`Employer.verification_status` moves through an explicit allow-list defined in `employers/services.py`:

```
pending   -> verified, rejected
verified  -> suspended
suspended -> verified   (i.e. "restore")
rejected  -> pending
```

Any transition not in this list raises `InvalidTransitionError` (surfaced to the API as `409 Conflict`). Only `IsAdminRole` may call the transition endpoints; the employer-facing profile serializer marks `verification_status`, `verified_at`, and `verified_by` read-only, so a client-supplied value in a profile edit is silently ignored rather than trusted.

## Employer Dashboard (implemented, Milestone 2.2)

Routes: `/` (home), `/login/`, `/register/`, `/logout/`, `/dashboard/`, `/company/edit/` — all session-authenticated, all separate from the `/api/...` JSON routes.

- `EmployerRoleRequiredMixin` (`employers/web_views.py`) enforces access: unauthenticated → redirect to login; authenticated but wrong role (student/admin) → `403`, not a login redirect, since redirecting an already-authenticated user back to login is the wrong UX for a permission failure.
- The employer is *always* derived from `request.user.employer_profile` — no view anywhere in the web layer accepts a company/employer ID from the client. This isn't just a permission check on top of an ID lookup; there is no ID lookup, which removes the IDOR class of bug by construction rather than by defending against it.
- Dashboard data is real and query-efficient: `employer.profile_completeness()` is computed from already-loaded model fields (no extra query), and the "recent activity" feed is one indexed, sliced query against `AuditLog` (`filter(target_type="Employer", target_id=...).order_by("-created_at")[:10]`). No N+1 pattern exists because there is no per-item related-object loop.
- Sections that depend on entities that don't exist yet (opportunities, applications, hiring pipeline) render an explicit "coming soon" empty state rather than a fabricated zero or a dead link — quick-action buttons for unbuilt features render as disabled `<button>` elements with no `href`, not clickable links to nowhere.
- Verification status is always communicated with both an icon and text (e.g. "✓ Verified"), never color alone.

## Opportunity System (implemented, Milestone 2.3)

`Opportunity.status` moves through an explicit allow-list defined in `opportunities/services.py` — same pattern as employer verification:

```
draft     -> published, archived
published -> paused, closed
paused    -> published (i.e. "reopen"), closed
closed    -> archived
```

- **Publishing is gated, not just status-flipped.** `Opportunity.missing_fields_for_publish()` is the single source of truth for "is this ready to go live" (title, description, work arrangement, employment type, location-unless-remote, a non-past deadline, at least one opening); `transition_opportunity_status()` calls it before allowing `draft -> published` and raises `NotPublishableError` with the specific missing reasons if not, surfaced identically by the web view (a flash message) and the API (`400` with a `missing_fields` list).
- **Ownership is structural, not a bolt-on check.** Every employer-facing view — web and API alike — fetches an opportunity with `employer=<the caller's own Employer>` as part of the same query that fetches the object (e.g. `get_object_or_404(Opportunity, pk=pk, employer=employer)`, or `get_queryset()` scoped to `employer.opportunities.all()`). An opportunity belonging to a different employer therefore 404s; there's no separate permission check to forget to add on a new view.
- **Public discovery only ever sees `status=PUBLISHED`.** `opportunities/queries.py::published_queryset()` is the one place that filter is expressed, used by both the public web listing and the public API listing — a draft/paused/closed/archived opportunity is structurally excluded from the queryset, not merely hidden by a template `{% if %}`.
- **Search/filter/sort never take a raw client value into a query clause.** `filter_opportunities()` only ever filters on `opportunity_type`/`work_mode` if the client's value is in that field's own `.values` choice list; `order_opportunities()` only recognizes two named sort keys (`recent`, `deadline`) and never passes a client string to `.order_by()` directly. This is what prevents both nonsense filter values and arbitrary-field-ordering injection.
- **Skills are a flat, deduplicated lookup table (`Skill`), not a taxonomy system.** `get_or_create_skill()` looks up case-insensitively so "Python" and "python" resolve to one row; this exists so Phase 2.4+ matching has a normalized field to join on without Phase 2.3 having to build more than it needs.
- **No background jobs.** An opportunity whose deadline lapses after publication is not automatically closed — there's no scheduler in this stack to do that safely yet (see Operational Requirements below), so `is_expired` is a plain computed property the templates/serializers check to display "deadline passed," and the opportunity otherwise stays exactly as published. This is a deliberate, documented simplification, not an oversight.

## Application System (implemented, Milestone 2.4)

`Application.status` moves through an explicit allow-list defined in `applications/services.py` — same pattern as the other two state machines:

```
applied      -> under_review, rejected, withdrawn
under_review -> shortlisted, rejected, withdrawn
shortlisted  -> interview, rejected
interview    -> offer, rejected
offer        -> hired
```

- **Duplicate applications are blocked at the database level, not just checked in application code.** `Application` has a `UniqueConstraint` on `(opportunity, student)`; `applications/services.py::create_application` wraps the insert in `transaction.atomic()` and converts the resulting `IntegrityError` into a friendly `AlreadyAppliedError` rather than pre-checking `.exists()` and trusting that alone — the constraint is what actually makes concurrent double-submits safe, not the pre-check. (Tested via direct `IntegrityError` assertion and via the service/API/web layers; true multi-threaded concurrent requests were not exercised — a synchronous test suite can't do that meaningfully — but the mechanism that makes them safe, the DB constraint, is verified directly.)
- **Eligibility to apply is enforced server-side regardless of what the UI shows.** `eligibility_reasons()` checks the opportunity is `PUBLISHED`, not expired (`is_expired`), and that the caller is a student — called from `create_application` on every entry path (web, API), not just used to decide whether to render an "Apply" button. Note: a non-published opportunity's apply URL already 404s before eligibility is even checked, because `ApplyView`/`ApplyAPIView` fetch with `status=PUBLISHED` in the same query — consistent with the Phase 2.3 pattern of non-published opportunities not existing as far as the public is concerned. The reachable, meaningfully-tested eligibility failure is the deadline check: an opportunity can stay `published` after its deadline lapses (Phase 2.3's no-auto-close decision), so `is_expired` is the one eligibility reason a student actually encounters in practice.
- **Ownership is structural on both sides.** Student views scope to `Application.objects.filter(student=request.user)`; employer views scope to the opportunity first (`employer=request.user.employer_profile`) and the application through it. Neither ever accepts a bare application ID without that filter — cross-student and cross-employer access both 404, verified in automated tests and against the live running server with two companies and two students.
- **Private notes (`ApplicationNote`) are a separate model from the status timeline, and never reach a student-facing code path.** There is no field for them on `StudentApplicationSerializer` or the student-rendered branch of `applications/detail.html`; the employer-only serializer/template branch are the only places that touch the `notes` relation at all.
- **The status timeline reuses `core.AuditLog`, exactly like the employer verification and opportunity state machines**, rather than introducing a fourth history model — `target_type="Application"` rows are turned into human-readable (date, label) pairs by `_application_timeline()` for display, since raw action strings like `application.under_review` aren't fit for a candidate-facing page.
- **Resumes are never served from a public URL.** `applications/storage.py::protected_storage` points at `PROTECTED_MEDIA_ROOT` (see Milestone 2.4 settings, not under `MEDIA_ROOT`); the only way to fetch one is `ApplicationResumeDownloadView`/`ApplicationResumeAPIView`, which independently re-derive "is this the applying student or the owning employer" before streaming the file, and 404 (not 403) for anyone else so an unauthorized caller can't even confirm the application exists.
- **A known, deliberate gap:** withdrawal is only reachable from `applied`/`under_review`, and there is no "decline an offer" or "withdraw after shortlisted" transition — this matches the transition matrix exactly as specified for this phase, not an oversight. A student who reaches `shortlisted` or later currently has no self-service way out; revisit in a later milestone if that's a real need.

## Student Talent Profile System (implemented, Milestone 2.5)

No state machine here — profile editing is plain CRUD, not a governed workflow, so unlike the other three systems there is no `services.py`/`AuditLog` involvement. That's a deliberate scope decision, not an inconsistency: nothing about adding a project or changing a headline needs a validated transition or an audit trail.

- **`StudentProfile` is auto-created (`get_or_create`), not explicitly created like `Employer`.** There's no pending/verification gate on a student profile — a blank one is already a perfectly valid starting state — so the first touch of any profile page (dashboard, edit form, any sub-resource) silently creates it rather than making the student go through a separate "create profile" step first.
- **Two authorization paths to the same profile data, not one.** The public profile page (`/students/<username>/`, `GET /api/students/<username>/`) is gated by `StudentProfile.visibility` — `PUBLIC` for anyone, `PRIVATE` for the owner only (previewable by the owner regardless of setting), 404 otherwise. The employer candidate view (the *existing* Phase 2.4 application-detail page, extended) shows the *same* profile data but through a completely different gate: an employer who owns the opportunity a student applied to can see it regardless of `visibility`, because applying already creates a recruitment relationship — the same reasoning that already let that employer see the student's name, email, cover letter, and resume before this phase existed. Verified live: a student with `visibility=private` is invisible at `/students/<username>/` to anyone but themselves, while still fully visible to the specific employer they applied to.
- **One skill vocabulary for the whole platform.** `StudentSkill` (through-model: `student_profile`, `skill`, `proficiency`, `is_verified`) points at the *same* `opportunities.Skill` table Phase 2.3 built for opportunity requirements — not a second skills table. `get_or_create_skill`/`parse_skill_names` were promoted from `opportunities/forms.py` to `opportunities/models.py` this phase specifically so `students/forms.py` could reuse them without importing another app's form internals.
- **Self-reported never means verified.** `StudentSkill.is_verified` and `Certification.is_verified` default to `False` and nothing anywhere in this phase — no form, no serializer field, no view — ever sets them to `True`. The field exists so a future verification workflow has somewhere to write its result without a schema change; Phase 2.5 itself has no verification mechanism, so nothing here is ever displayed as verified.
- **Four structurally-identical child resources share one generic CRUD implementation**, not four hand-written copies. `SectionListView`/`SectionCreateEditView`/`SectionDeleteView` (web) and `_OwnedSectionListCreateView`/`_OwnedSectionDetailView` (API) are configured per resource (`model=Education, form_class=EducationForm, ...`) in `urls.py`/`views.py` rather than subclassed four times over. Ownership is the queryset in every case — `Model.objects.filter(student_profile=<the caller's own profile>)` — so another student's record 404s by construction.
- **Application history integrity is a real, tested invariant, not just a docstring claim.** If a student applies without uploading a resume but has one on their profile, `applications/services.py::create_application` copies the bytes into a *new* file under the application's own storage path (`_copy_profile_resume`) rather than referencing the profile's file live. A later change to the profile resume — or its deletion — does not alter what a past application actually contains; this is covered by `applications/tests.py::TestProfileResumeReuse`, including an explicit "change the profile resume after applying, assert the old application is untouched" test.
- **Deleting a profile section never touches application history**, because nothing about `Application`/`ApplicationNote` has a foreign key into `Education`/`Project`/`Experience`/`Certification`/`StudentSkill` at all — those are informational, read at *display* time (prefetched fresh when an employer opens a candidate page), not linked at *submission* time. Deleting an education entry after applying leaves the application completely unaffected (tested explicitly).
- **`employment_interest` is a `JSONField` list**, not a set of boolean columns or a second through-table — it's a handful of checkbox values with no need for relational structure, validated against `StudentProfile.EmploymentInterest.values` in both `clean()` and the API serializer.
- **Profile completeness is eight equally-weighted, deterministic boolean checks** (`StudentProfile.profile_completeness()`): headline, about, location, has-education, has-skills, has-projects, has-experience, has-preferences. Nothing here is guessed or hard-coded; a blank profile is honestly 0%, not some flattering default.

## Talent Discovery (implemented, Milestone 2.6)

Employers can proactively search/filter/browse student profiles, rather than only seeing candidates who applied to a specific opportunity. This is a third, deliberately separate authorization path over the same `StudentProfile` data — see below.

- **Three distinct, deliberately-never-merged authorization paths over student profile data.** (1) The public profile page (`/students/<username>/`, Phase 2.5) is gated by `StudentProfile.visibility` alone. (2) The employer-via-application candidate page (Phase 2.4/2.5) ignores `visibility` entirely, because an application already establishes a recruitment relationship between that specific employer and student. (3) Employer talent discovery (this phase) requires the caller to hold the employer role *and* `visibility=PUBLIC` *and* `is_discoverable=True` *and* `user.is_active` — the strictest of the three, because unlike (2) there is no existing relationship, and unlike (1) the student didn't hand anyone a specific link. Each path is implemented independently (different queryset, different view) rather than one shared "can this employer see this profile" function with branches, so a bug or future change in one path structurally cannot leak into another.
- **Discoverability is two fields, not one, and that's intentional.** `visibility` (Phase 2.5) controls whether a profile is reachable at all via a direct link. `is_discoverable` (this phase) controls whether it turns up unprompted in a stranger's search results. A student sharing their profile URL on a résumé is a different consent level than being surfaced to every verified employer who searches — so discovery requires *both* `visibility=PUBLIC` and `is_discoverable=True` (`students/queries.py::discoverable_profiles_queryset`), and `is_discoverable` defaults to `False`, matching the field's privacy-first, opt-in intent. These were kept as two booleans specifically because the Phase 2.6 prompt warned against creating two fields that mean the same thing — they don't: one gates reachability, the other gates unprompted surfacing.
- **Search is deterministic ORM filtering, not AI/ML matching, ranking, or embeddings — by explicit design, not by lack of time.** `students/queries.py::filter_talent_queryset` builds a `Q`-object keyword search across headline/about/skill names/education fields/project and experience titles/certification names, plus discrete filters (skills, work mode, availability, employment interest, education field, country, city, minimum completeness). Nothing here scores, weights, or ranks candidates against each other; results sort only by `updated_at` (default, "Recently updated") or `profile_completeness()` — both fully explainable, never a "best match" or "top candidate" label anywhere in the UI or API. The query layer is isolated in its own module specifically so a future real search backend (Postgres full-text, Elasticsearch, vector search) could replace its internals without the view layer changing.
- **Skill filtering has two distinct modes.** `skill_match=any` (default) is a single `.filter(skills__skill__name__in=[...])` — matches a profile with *any* of the requested skills. `skill_match=all` chains one `.filter(skills__skill__name__iexact=name)` call per requested skill — each chained `.filter()` on a multivalued relation adds its own join, which is the correct ORM pattern for "has all of these," as opposed to a single `.filter(name__in=[...])` with a count check.
- **Completeness filtering/sorting happens in Python over an already-DB-filtered, prefetched, capped list — not reimplemented as a second SQL formula.** `filter_and_sort_talent` runs the DB-level filters first, prefetches related sections, caps evaluation at `MAX_CANDIDATES_EVALUATED = 500` results, then applies `min_completeness` and completeness-sort in Python by calling the exact same `StudentProfile.profile_completeness()` method Phase 2.5 already uses for the student's own dashboard. This guarantees the number displayed on a candidate card can never diverge from the number used to filter/sort it — a real SQL reimplementation of the eight-check formula would risk the two drifting apart under a future edit to one but not the other. The cap is a documented, honest scaling tradeoff (see Open Decisions), not silently unlimited.
- **`profile_completeness()` was changed from `.exists()` to `bool(self.education.all())` (and equivalently for the other three relations) this phase** — behavior-identical, but `.exists()` always issues a fresh query even when the caller already prefetched the relation, while `bool(queryset.all())` reuses Django's prefetch cache. This matters here specifically because discovery evaluates completeness for up to 500 prefetched profiles in a single request.
- **`SavedCandidate` is a bookmark, not a recruiting CRM.** Just `(employer, student, created_at)` with a unique constraint on `(employer, student)` — no pipeline, no stages, no notes. `ApplicationNote` (Phase 2.4) already covers per-opportunity commentary once a real application exists; this is "come back to this profile later," independent of whether an application exists at all. Ownership is the queryset (`SavedCandidate.objects.filter(employer=<caller's own Employer>)`) everywhere, same pattern as the rest of the codebase.
- **No candidate ranking, no AI matching, no contact-info overexposure — verified by what's absent, not just by what's present.** The candidate card serializer (`TalentCardSerializer`) deliberately excludes email/phone; there is no field, sort option, or label anywhere (API or template) that scores or ranks one candidate above another.
- **A real bug found only through live multi-actor testing, not the automated suite:** an employer who registered but never completed their company profile (`request.user.employer_profile is None`) crashed with a raw `IntegrityError` when saving a candidate, because `SavedCandidate.employer` is a required FK and none of the six affected views checked for `None` before calling `get_or_create`/`filter(employer=employer)`. Every Phase 2.6 automated test had used `EmployerFactory` (which always creates a complete `Employer` via `SubFactory`), so the gap was invisible to the suite; `EmployerUserFactory` (User only, no `Employer`) existed in `core/factories.py` for exactly this scenario but hadn't been used here yet. Fixed by adding `if employer is None:` guards to all six views — redirecting to `company-profile-edit` on the web side, raising a DRF `ValidationError` (400) on the API side — matching the existing pattern already used elsewhere (e.g. `OpportunityListView`). Locked in with dedicated regression tests (`TestSaveCandidateWithoutCompanyProfile` in both `students/talent_tests.py` and `students/test_talent_web.py`) using `EmployerUserFactory` specifically. Browsing talent and viewing profiles never required a company profile and was unaffected — only the write path (saving) did.

## Primary Data Flow (implemented, for what exists so far)

1. A user registers as student or employer — via the JSON API (receiving a token) or the web form (receiving a session) — both go through the same `User` model and the same role restriction.
2. The employer creates their company profile, starting at `pending` — via `POST /api/employers/` or the `/company/edit/` web form (same `Employer` model, same rule that verification fields can never be set this way).
3. The employer can view/edit their own profile (API: `GET`/`PATCH /api/employers/me/`; web: `/company/edit/`) but cannot change verification fields either way.
4. An admin lists/filters employers (`GET /api/admin/employers/?status=...`) and transitions verification status through dedicated action endpoints, each writing an `AuditLog` entry.
5. The employer views their dashboard (`/dashboard/`), which reads their own profile, computed completeness, their own slice of the audit log, and (as of Milestone 2.3) their own real opportunity counts and recent opportunities — see "Employer Dashboard" above.
6. The employer creates an opportunity as a draft, edits it, and publishes it once `missing_fields_for_publish()` is empty — via the web form (`/opportunities/create/`, `/opportunities/<id>/edit/`, `/opportunities/<id>/action/publish/`) or the equivalent API (`POST /api/employers/me/opportunities/`, `PATCH .../<id>/`, `POST .../<id>/publish/`).
7. Students/anonymous visitors discover published opportunities (`/find-opportunities/` or `GET /api/opportunities/`) with search, type/work-mode/location filters, and sorting, and view a detail page (`/find-opportunities/<id>/` or `GET /api/opportunities/<id>/`) — draft/paused/closed/archived opportunities 404 here regardless of who's asking.
8. A student applies (`/opportunities/<id>/apply/` or `POST /api/opportunities/<id>/apply/`), tracks it (`/applications/`, `/applications/<id>/`), and withdraws where the state machine allows it. The opportunity detail page's CTA now reflects real state: sign-in prompt, Apply Now, "Application Submitted — <status>", or a deadline-passed notice — see "Application System" above.
9. The employer reviews applicants for their own opportunity (`/opportunities/<id>/applicants/`, filterable by status), opens a candidate's detail page, moves them through the pipeline, and adds private notes — web and API both. The Phase 2.2 dashboard and the Phase 2.3 opportunity-management list both now show real, query-efficient application counts instead of "coming soon."
10. A student builds their profile (`/profile/`, `/profile/education/`, `/profile/skills/`, `/profile/projects/`, `/profile/experience/`, `/profile/certifications/`, or the equivalent `/api/students/me/...` endpoints), sets visibility, and views their own dashboard (`/student/dashboard/`) showing real profile completeness and real application counts (reusing Phase 2.4's `Application` data, not a second copy of it).
11. When applying, the apply form shows a small "applying as" summary drawn from the profile and reuses the profile resume automatically if the student doesn't upload a new one for that specific application (see "Student Talent Profile System" above for the independence guarantee).
12. When an employer opens a candidate's application detail page, it now shows the student's full profile (headline, about, skills, education, projects, experience, certifications, links) — real data from `students`, not a stub — regardless of that student's general profile visibility setting, since the application itself is the recruitment relationship.
13. A student opts into discovery by setting `visibility=public` and checking "Allow employers to discover my profile" (`is_discoverable`) on `/profile/edit/`; their dashboard shows a live "Discoverable"/"Not discoverable" status reflecting both fields together, not just `is_discoverable` alone.
14. An employer browses `/talent/` (or `GET /api/talent/`), searching/filtering/sorting across the pool of public-and-discoverable profiles, and saves candidates of interest (`/talent/<username>/save/`, `/talent/saved/`) — see "Talent Discovery" above. This is fully independent of the application flow in steps 7-9: an employer can discover and save a student who has never applied to any of their opportunities, and applying to an opportunity has no effect on discoverability either way.

## Operational Requirements (planned, not yet implemented)

- Structured application logs with correlation IDs.
- Health/readiness checks for deploys.
- Metrics for request latency, error rates, integration failures.
- Automated database backups and a tested restore procedure (relevant once Postgres is actually deployed).
- Separate staging/production configuration beyond the current `.env`-driven dev setup.

## Testing Performance (settings.py, `if "pytest" in sys.modules`)

Two test-only overrides exist purely for speed, gated behind a check that's true only under pytest:

- `PASSWORD_HASHERS` is swapped to `MD5PasswordHasher` — Django's own documented recommendation for test suites. The default PBKDF2 hasher runs ~870k iterations by design (it's supposed to be slow for real passwords), and `core/factories.py` hashes a real password for every `User` a test creates. Profiling (`pytest --durations`) showed Phase 2.4's multi-actor tests (two companies, two students, etc.) pushed the suite from ~90s to ~9 minutes purely from this, before the fix.
- `MEDIA_ROOT`/`PROTECTED_MEDIA_ROOT` are redirected to a system temp directory rather than this OneDrive-synced project folder, since real file writes into a synced folder can be very slow (this was the first, and ultimately wrong, hypothesis for the slowdown above — kept anyway as reasonable hygiene once identified).

Neither override is reachable outside a pytest run.

## Open Decisions

- Real Postgres deployment target and hosting platform.
- Whether admin accounts are provisioned via `createsuperuser` only, or via a separate invite-only admin-creation endpoint once the admin app grows beyond employer verification.
- Object storage for uploaded files (employer logos currently save to local `MEDIA_ROOT`, resumes to local `PROTECTED_MEDIA_ROOT` — fine for dev, not for production).
- Whether/when to introduce a task scheduler (Celery beat, `django-crontab`, or a hosting platform's cron) to auto-close opportunities whose deadline has lapsed, versus keeping the current display-only `is_expired` approach indefinitely — see "Opportunity System" above.
- Full-text/trigram search for opportunity title/description once data volume makes `icontains` filtering a real bottleneck (not yet — premature to build before it's needed).
- Whether students should ever be able to withdraw after `shortlisted`, or decline an `offer` — see "Application System" above; currently not possible by design-as-specified, not by accident.
- What a future skill/experience/certification verification workflow actually looks like (who verifies, what evidence, what UI) — `is_verified` fields exist and default `False` everywhere, but no verification mechanism exists yet; see "Student Talent Profile System" above.
- Whether profile visibility needs a third state (e.g. "employers only, not fully public") before real employer talent search exists — the `Visibility` field is a `CharField` with choices specifically so this is a values-list change, not a schema migration, when/if it's needed.
- Whether avatar/project images should move to the same kind of access-controlled storage as resumes, or stay public (current default) now that real user-uploaded images exist beyond employer logos.
- `MAX_CANDIDATES_EVALUATED = 500` in talent discovery (`students/queries.py`) is a real, honest scaling limit — once the discoverable-student pool exceeds it, the oldest-by-`updated_at` overflow simply isn't evaluated for completeness filtering/sorting on a given request. Fine at current and near-term scale; revisit (likely by pushing completeness into a stored/annotated field, or a real search backend) once the pool is large enough for this to matter.
- Whether/when talent discovery gets a real search backend (Postgres full-text, Elasticsearch, vector search) — `students/queries.py` is deliberately isolated from the view layer so that swap wouldn't require view changes, but no such backend exists yet; current search is `icontains`/`Q`-object filtering only.
- Whether AI-assisted matching, candidate ranking, or recommendations are ever built — Phase 2.6 explicitly does not implement any of these (no scoring, no "best match," no ranking of any kind), and whether/how they'd fit the platform's values is an open product question, not just an engineering one.

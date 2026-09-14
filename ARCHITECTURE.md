# Architecture

## Status

Phase 2, Milestones 2.1-2.3 implemented: foundation (custom user with roles, token auth), the employer profile + verification workflow, the server-rendered employer dashboard, and the opportunity (job/internship) creation, publishing, and discovery system. Everything below marked "(implemented)" exists and is tested; everything else is the plan for later milestones and is not yet built. Update this document at the end of each milestone.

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

Planned, not yet created: `applications` (application pipeline — Phase 2.4), `training` (programs, modules, enrollment), `evaluations` (structured performance evaluation + verified experience), `discovery` (talent search/matching over student profiles), `notifications`.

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

## Primary Data Flow (implemented, for what exists so far)

1. A user registers as student or employer — via the JSON API (receiving a token) or the web form (receiving a session) — both go through the same `User` model and the same role restriction.
2. The employer creates their company profile, starting at `pending` — via `POST /api/employers/` or the `/company/edit/` web form (same `Employer` model, same rule that verification fields can never be set this way).
3. The employer can view/edit their own profile (API: `GET`/`PATCH /api/employers/me/`; web: `/company/edit/`) but cannot change verification fields either way.
4. An admin lists/filters employers (`GET /api/admin/employers/?status=...`) and transitions verification status through dedicated action endpoints, each writing an `AuditLog` entry.
5. The employer views their dashboard (`/dashboard/`), which reads their own profile, computed completeness, their own slice of the audit log, and (as of Milestone 2.3) their own real opportunity counts and recent opportunities — see "Employer Dashboard" above.
6. The employer creates an opportunity as a draft, edits it, and publishes it once `missing_fields_for_publish()` is empty — via the web form (`/opportunities/create/`, `/opportunities/<id>/edit/`, `/opportunities/<id>/action/publish/`) or the equivalent API (`POST /api/employers/me/opportunities/`, `PATCH .../<id>/`, `POST .../<id>/publish/`).
7. Students/anonymous visitors discover published opportunities (`/find-opportunities/` or `GET /api/opportunities/`) with search, type/work-mode/location filters, and sorting, and view a detail page (`/find-opportunities/<id>/` or `GET /api/opportunities/<id>/`) — draft/paused/closed/archived opportunities 404 here regardless of who's asking. The application CTA is a disabled, honestly-labeled "coming soon" state — Phase 2.4 is what makes it real.

## Operational Requirements (planned, not yet implemented)

- Structured application logs with correlation IDs.
- Health/readiness checks for deploys.
- Metrics for request latency, error rates, integration failures.
- Automated database backups and a tested restore procedure (relevant once Postgres is actually deployed).
- Separate staging/production configuration beyond the current `.env`-driven dev setup.

## Open Decisions

- Real Postgres deployment target and hosting platform.
- Whether admin accounts are provisioned via `createsuperuser` only, or via a separate invite-only admin-creation endpoint once the admin app grows beyond employer verification.
- Object storage for uploaded files (employer logos currently save to local `MEDIA_ROOT`, fine for dev, not for production).
- Whether/when to introduce a task scheduler (Celery beat, `django-crontab`, or a hosting platform's cron) to auto-close opportunities whose deadline has lapsed, versus keeping the current display-only `is_expired` approach indefinitely — see "Opportunity System" above.
- Full-text/trigram search for opportunity title/description once data volume makes `icontains` filtering a real bottleneck (not yet — premature to build before it's needed).

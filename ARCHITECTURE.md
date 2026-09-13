# Architecture

## Status

Phase 2, Milestones 2.1 and 2.2 implemented: foundation (custom user with roles, token auth), the employer profile + verification workflow, and the server-rendered employer dashboard. Everything below marked "(implemented)" exists and is tested; everything else is the plan for later milestones and is not yet built. Update this document at the end of each milestone.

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

Planned, not yet created: `opportunities` (jobs/internships/training-to-hire postings), `applications` (application pipeline), `training` (programs, modules, enrollment), `evaluations` (structured performance evaluation + verified experience), `discovery` (talent search/matching), `notifications`.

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

## Primary Data Flow (implemented, for what exists so far)

1. A user registers as student or employer — via the JSON API (receiving a token) or the web form (receiving a session) — both go through the same `User` model and the same role restriction.
2. The employer creates their company profile, starting at `pending` — via `POST /api/employers/` or the `/company/edit/` web form (same `Employer` model, same rule that verification fields can never be set this way).
3. The employer can view/edit their own profile (API: `GET`/`PATCH /api/employers/me/`; web: `/company/edit/`) but cannot change verification fields either way.
4. An admin lists/filters employers (`GET /api/admin/employers/?status=...`) and transitions verification status through dedicated action endpoints, each writing an `AuditLog` entry.
5. The employer views their dashboard (`/dashboard/`), which reads their own profile, computed completeness, and their own slice of the audit log — see "Employer Dashboard" above.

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

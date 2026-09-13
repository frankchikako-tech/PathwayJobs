# Architecture

## Status

Phase 2, Milestone 2.1 implemented: foundation (custom user with roles, token auth) and the employer profile + verification workflow. Everything below marked "(implemented)" exists and is tested; everything else is the plan for later milestones and is not yet built. Update this document at the end of each milestone.

## Purpose

PathwayJobs provides a talent pipeline connecting students with employers willing to train, evaluate, and hire — see [PRODUCT.md](PRODUCT.md) for the product rationale. This document covers the technical system that implements it.

## Stack (implemented)

- **Framework:** Django 5 + Django REST Framework (DRF) for the API layer.
- **Auth:** DRF token authentication (`rest_framework.authtoken`). Registration is public but restricted to `student`/`employer` roles; `admin` accounts are never self-service (see `accounts/serializers.py`).
- **Database:** SQLite locally and in tests (`db.sqlite3`, gitignored) — chosen for this environment because no Postgres server or Docker was available, and it lets the automated test suite run without extra infrastructure. Settings read `DATABASE_URL` via `django-environ`; pointing at Postgres in staging/production is a config change, not a code change, because no Postgres-specific SQL is used anywhere in the ORM layer.
- **Testing:** pytest + pytest-django, factory-boy for model fixtures.
- **Lint/format:** ruff.

## App Structure (implemented)

Django apps are split by domain, not by layer:

- `accounts` — the custom `User` model (`role`: student/employer/admin), registration, login, `/me`.
- `core` — cross-cutting concerns shared by every other app: the `AuditLog` model and DRF permission classes (`IsAdminRole`, `IsEmployerRole`, `IsStudentRole`).
- `employers` — company profile and the verification state machine.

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

## Primary Data Flow (implemented, for what exists so far)

1. A user registers as student or employer and receives a token.
2. The employer creates their company profile (`POST /api/employers/`), starting at `pending`.
3. The employer can view/edit their own profile (`GET`/`PATCH /api/employers/me/`) but cannot change verification fields.
4. An admin lists/filters employers (`GET /api/admin/employers/?status=...`) and transitions verification status through dedicated action endpoints, each writing an `AuditLog` entry.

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

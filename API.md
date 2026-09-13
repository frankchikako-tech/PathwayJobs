# API Reference

Documents only endpoints that actually exist as of Milestone 2.1. Base path for everything below is the app's root URL (e.g. `http://127.0.0.1:8000`).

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

## Not Yet Implemented

Opportunities, applications, training programs, assessments, evaluations, talent discovery, messaging/notifications, and the broader admin/analytics endpoints described in the Phase 2 roadmap do not exist yet — do not write client code against them until they appear here.

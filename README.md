# PathwayJobs

A talent pipeline platform (not a job board) connecting BYU-Pathway students with employers willing to train, evaluate, and hire emerging talent. See [PRODUCT.md](PRODUCT.md) for the product spec and [VALIDATION.md](VALIDATION.md) for the pre-build critical analysis.

## Status

Phase 2, Milestones 2.1-2.6 complete: foundation (auth, roles), the employer profile + verification workflow, the employer dashboard, job/internship creation/publishing/discovery, the full application + candidate management pipeline, the student talent profile system, and employer talent discovery are implemented and tested. See [ROADMAP.md](ROADMAP.md) for what's next.

Web UI: visit `/` to register. As an employer: `/dashboard/` to manage your company, opportunities, and applicants — candidate pages now show a full profile, not just a username — and `/talent/` to search/filter opted-in student profiles and `/talent/saved/` for your saved candidates. As a student: `/student/dashboard/` for your dashboard (including your discoverability status), `/profile/` to build out your profile (education, skills, projects, experience, certifications, and whether you're discoverable in employer talent search), `/students/<username>/` for your public profile, `/find-opportunities/` to browse and apply, `/applications/` to track applications. This is separate from the JSON API — see [API.md](API.md) for the API and [ARCHITECTURE.md](ARCHITECTURE.md) for how the two share the same underlying models.

## Stack

- **Backend:** Django 5 + Django REST Framework, token authentication.
- **Database:** SQLite for local dev/test (zero-install, fast); Postgres-ready for staging/production via `DATABASE_URL` — no code changes required to switch, see [DATABASE.md](DATABASE.md).
- **Testing:** pytest + pytest-django, factory-boy for fixtures.
- **Lint/format:** ruff.

## Setup

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py runserver
```

Edit `.env` before running against anything but your own machine — see [.env.example](.env.example) for what each setting does. Never commit `.env`.

## Running tests

```
.venv\Scripts\python.exe -m pytest
```

Lint/format:

```
.venv\Scripts\python.exe -m ruff format .
.venv\Scripts\python.exe -m ruff check .
```

Migration drift check (run before committing any model change):

```
.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
```

## Documentation

- [PRODUCT.md](PRODUCT.md) — product specification.
- [VALIDATION.md](VALIDATION.md) — pre-build critical analysis and MVP experiment design.
- [ARCHITECTURE.md](ARCHITECTURE.md) — system architecture.
- [DATABASE.md](DATABASE.md) — schema and data model.
- [API.md](API.md) — API endpoint reference.
- [SECURITY.md](SECURITY.md) — security objectives and practices.
- [ROADMAP.md](ROADMAP.md) — milestone plan and current progress.

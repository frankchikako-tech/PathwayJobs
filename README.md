# PathwayJobs

A talent pipeline platform (not a job board) connecting BYU-Pathway students with employers willing to train, evaluate, and hire emerging talent. See [PRODUCT.md](PRODUCT.md) for the product spec and [VALIDATION.md](VALIDATION.md) for the pre-build critical analysis.

## Status

Phase 2 (Milestones 2.1-2.9) and Phase 3.0-3.9 complete: foundation (auth, roles), the employer profile + verification workflow, the employer dashboard, job/internship/real-world-experience creation/publishing/discovery, the full application + candidate management pipeline, the student talent profile system, employer talent discovery, opportunity assessments (optional skill-demonstration evidence, employer-graded), real-world experience participation (tasks, submissions, experience evidence), employer evaluation (structured performance evaluation of completed experiences), the Evidence Profile (a provenance-labeled, viewer-scoped aggregation of all of the above — "why should an employer trust this candidate," presented as evidence, never a score), Evidence Verification (a real, auditable trust layer — employers can confirm evidence within their own experience relationships, and PathwayJobs staff can independently verify individual evidence items, most notably certifications — never a global "verified student" badge, never a score), Employer Talent Intelligence & Evidence-Based Opportunity Matching (matches one candidate's evidence, or several candidates' side-by-side, against one opportunity's required/preferred skills, work mode, and employment type — with a plain-language explanation for every result, available to the employer about an applicant and to the student about their own evidence — evidence coverage and gaps, never a match score, ranking, or hiring recommendation), Notifications (a durable, in-app-only record of real activity across every system above — applications, assessments, experiences, evaluations, verification, engagement, hiring, saved searches — designed from the start for a large student/employer base, never AI-generated, never messaging/chat), Admin Operations, Moderation & Platform Health (a staff-only operations layer — employer/opportunity/user moderation with mandatory reasons and full reversibility, a bounded-aggregate platform-health dashboard, and an append-only audit trail, reusing the existing admin role and audit log rather than building new ones), Employer Talent Engagement (a controlled, student-consenting layer between discovery and formal hiring — employers express interest in or invite a candidate to apply, students accept/decline and can turn employer contact off entirely, every action fully reversible — never a messaging platform), the Hiring Workflow (a complete, auditable hire process built on the existing application pipeline — employers create structured offers once a candidate reaches Interview, students explicitly accept or decline, acceptance is the only path to Hired — never an automated hiring decision), Talent Alerts & Saved Searches (employers save a talent-discovery filter, students save an opportunity-discovery filter, and get notified the moment a genuinely new record matches — reusing the exact same discovery filters and notification system already in place, never a second search engine, never AI matching or ranking), and Secure Recruitment Communication (a student and an employer can message each other only where a real application or real-world-experience relationship already exists — never unrestricted user-to-user messaging, never a social feature — with messages immutable, a deliberately minimal read-state mechanism, and every alert/notification path fully reused from the existing system) are implemented and tested. See [ROADMAP.md](ROADMAP.md) for what's next.

Web UI: visit `/` to register. As an employer: `/dashboard/` to manage your company, opportunities, and applicants — candidate pages now show a full profile plus an assessment result and/or experience-participation status where either exists, a link to that candidate's full Evidence Profile, a link to their Talent Intelligence view (now with a plain-language explanation for every requirement, plus a work-mode/employment-type compatibility check) for the opportunity in question, and a hiring timeline; once a candidate reaches Interview, "Create Offer" (title/compensation/start date/expiration/message) moves them to Offer, with "Withdraw Offer" available while it's still pending; "Message Candidate" opens a contextual conversation tied to that application (and, once accepted into a real-world experience, "Message Student" on the participant page opens a separate, experience-scoped conversation) — `/talent/` to search/filter opted-in student profiles, each with "Save," "Express Interest" (disabled if the candidate has turned off employer contact), and "Invite to Opportunity" actions, plus a "Save this search" option that alerts you when a new candidate matches your current filters (`/candidates/searches/` to manage your saved talent searches), `/candidates/interests/` and `/candidates/invitations/` to track engagement you've sent, `/talent/saved/` for your saved candidates, `/opportunities/<id>/assessment/` to build/manage an optional assessment, `/opportunities/<id>/experience/` to manage a real-world experience opportunity's tasks and participants, "Confirm Evidence" on a participant's page to formally confirm a completed participation and/or an individual submitted task within your own relationship with that student, "Compare Candidates" on the applicant list to see up to 5 applicants' evidence side-by-side against the opportunity's required/preferred skills (never a score or ranking), and, once a participation is completed, "Evaluate Participant" on that participant's page to submit a structured performance evaluation. Both employers and students see a "Notifications" link in the site nav (with an unread count) and can review/manage them at `/notifications/`, with per-category opt-out (including saved-search alerts and messages) at `/notifications/preferences/`, and a "Messages" link (with an unread conversation count) leading to `/messages/` — a shared conversation list/detail page for both roles, showing only conversations tied to a real application or experience relationship. As a student: `/student/dashboard/` for your dashboard (including your discoverability status, assessment evidence, and experience evidence), `/profile/` to build out your profile, `/students/<username>/` for your public profile, `/students/<username>/evidence/` (or the shortcut `/profile/evidence/`) for your full Evidence Profile — now showing real Platform-recorded/Employer-confirmed/Independently-verified badges, not just "not verified" — `/find-opportunities/` to browse and apply (including real-world experience opportunities), with a "Save this search" option that alerts you when a new opportunity matches your current filters (`/opportunity-searches/` to manage your saved opportunity searches), `/opportunities/<id>/match/` (linked as "See How Your Evidence Matches" from any opportunity you can view) to see your own evidence against that opportunity's requirements with an explanation for every item and a "what you could strengthen" list — never a prediction of whether you'll be hired — `/my-interest/` and `/my-invitations/` to see and respond (Accept/Decline) to employer interest and opportunity invitations, with an "Allow employers to contact me" setting on `/profile/edit/` — `/applications/` to track applications and see your hiring timeline and, once a stage is reached, respond to an offer directly on your application page (Accept Offer moves you to Hired immediately; Decline Offer leaves it with the employer) — "Message Employer" on the application page opens a contextual conversation tied to that application — `/opportunities/<id>/assessment/attempt/` to take an opportunity's assessment once you've applied, `/experiences/` to track and work through any real-world experience you've been accepted into (with its own "Message Employer" opening an experience-scoped conversation, separate from the application one), and `/experiences/<id>/evaluation/` to see your employer's performance evaluation once they've submitted it. This is separate from the JSON API — see [API.md](API.md) for the API and [ARCHITECTURE.md](ARCHITECTURE.md) for how the two share the same underlying models. PathwayJobs staff can independently verify individual evidence items (most notably certifications) and revoke a verification later, both via a staff-only API (`/api/admin/verifications/...`, no separate web UI) — see API.md. Staff (role `admin`) additionally see an "Operations" nav section at `/staff/`: a platform-health dashboard, and paginated/filterable queues to verify/suspend/restore employers (`/staff/employers/`), disable/restore opportunities (`/staff/opportunities/`), suspend/reactivate user accounts (`/staff/users/`), and review the full audit log (`/staff/audit/`) — every action requires a reason where it removes something from public view, is fully reversible, and is mirrored by an equivalent staff-only API under `/api/admin/...`.

## Stack

- **Backend:** Django 5 + Django REST Framework, token authentication.
- **Database:** SQLite for local dev/test (zero-install, fast); PostgreSQL is the intended production database, required (the app refuses to start without it) whenever `DEBUG=false` — set via `DATABASE_URL`, no code changes needed to switch. PostgreSQL configuration is complete and the driver (`psycopg`) is installed, but this has not been runtime-validated against a real Postgres server in this environment (none is available here) — see [DATABASE.md](DATABASE.md)'s "PostgreSQL Setup & Validation" for exactly what was and wasn't verified, and the remaining setup steps.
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

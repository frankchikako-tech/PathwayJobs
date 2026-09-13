# Roadmap

Phase 2 milestones, per the build plan. Each milestone must pass its own tests, lint, and system checks before the next one starts — see [ARCHITECTURE.md](ARCHITECTURE.md) Status for what's actually implemented right now.

- [x] **Foundation** — custom `User` with roles, token auth, registration/login/me, pytest + ruff wired up, SQLite dev/test DB with Postgres-ready config.
- [x] **Milestone 2.1 — Employer profile + verification workflow.** Company profile CRUD, admin verification state machine (pending/verified/rejected/suspended), audit logging, full permission test coverage.
- [x] **Milestone 2.2 — Employer dashboard.** Server-rendered web UI (Django templates + session auth): register/login/logout, company profile create/edit form, and the employer dashboard (company header, verification status, profile completeness, quick actions, recent activity from the real audit log). Opportunity/application/pipeline sections are honest "coming soon" empty states — no fabricated data. Full permission + cross-employer data-isolation test coverage.
- [ ] **Milestone 2.3 — Opportunities.** Job/internship/training-to-hire/project postings owned by verified employers, draft→published→closed lifecycle, search/filter, apply flow.
- [ ] **Milestone 2.4 — Application pipeline.** Application model with staged status, employer applicant review/shortlist, student-facing status view, duplicate-application prevention.
- [ ] **Milestone 2.5 — Student talent profile.** Education/skills/certifications/projects/experience, profile completeness indicator, visibility controls.
- [ ] **Milestone 2.6 — Training-to-hire programs.** Program + module model, enrollment, completion tracking.
- [ ] **Milestone 2.7 — Assessments.** Employer-defined tasks/challenges, student submissions, scoring against defined criteria.
- [ ] **Milestone 2.8 — Evaluations + verified experience.** The structured rubric evaluation and portable "verified experience" record — the platform's core differentiator, see [PRODUCT.md](PRODUCT.md) Section 11.
- [ ] **Milestone 2.9 — Talent discovery.** Employer-side search over opted-in student profiles, transparent (non-black-box) match scoring.
- [ ] **Milestone 2.10 — Notifications.** Application/status/message notifications.
- [ ] **Milestone 2.11 — Admin moderation + analytics.** Full admin management surface and platform/employer metrics.
- [ ] **Security review pass** and **responsive/accessible frontend pass** — ongoing per-milestone, with a dedicated final review before any production launch.

Do not build ahead of this list without checking in first — see the non-negotiable rule against uncontrolled, all-at-once changes.

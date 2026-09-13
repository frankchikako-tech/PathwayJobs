# Database

## Status

Draft. The schema should be finalized alongside the first API contract and migration set.

## Goals

- Preserve a trustworthy record of users, opportunities, applications, and status changes.
- Enforce relationships and invariants at the database boundary where practical.
- Support searchable job discovery without making the transactional model dependent on a search index.
- Make schema changes reversible or safely forward-compatible.

## Initial Entities

### Users

Stores identity references, account status, role, and timestamps. Authentication secrets should remain with the identity provider where possible.

### Profiles

Stores optional job-seeker details such as contact preferences, skills, experience, location, and resume references. Sensitive fields should be minimized and access-controlled.

### Jobs

Stores normalized job listings, source identifiers, title, employer, description, location, compensation when available, status, and publication timestamps.

### Applications

Associates a user with a job and records the current application status, submission details, and timestamps. A user should not have duplicate active applications for the same job.

### Application Events

Append-only history of important application transitions, including actor, previous status, new status, reason, and timestamp.

### Notifications

Tracks notification type, recipient, delivery status, provider reference, retry count, and timestamps. Delivery must be idempotent.

### Audit Logs

Records security-sensitive and administrative actions with actor, action, target, metadata, and timestamp. Do not store passwords, tokens, or unnecessary personal data.

## Relationships

- One user can have one profile and many applications.
- One job can have many applications.
- One application can have many application events.
- One user can receive many notifications.
- Administrative actions can reference users, jobs, applications, or configuration records.

## Integrity Rules

- Use stable primary keys and explicit foreign keys.
- Add unique constraints for external job identifiers and user-job application pairs.
- Use controlled status values and validate state transitions in the domain layer.
- Store timestamps in UTC.
- Use soft deletion only where legal, reporting, or audit requirements justify it.
- Index foreign keys and common filters such as job status, location, publication date, and application status.

## Migration and Retention

- Every schema change must be versioned and reviewed.
- Production migrations must be tested against a representative backup before release.
- Backups must be encrypted, access-controlled, and periodically restored in a test environment.
- Define retention periods for profiles, applications, notifications, and audit records before launch.
- Data exports and deletion requests must be auditable and consistent with legal requirements.

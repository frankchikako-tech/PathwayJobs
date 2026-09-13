# Architecture

## Status

Draft. Update this document as implementation decisions become concrete.

## Purpose

PathwayJobs will provide a reliable workflow for connecting job seekers with relevant opportunities and supporting the application journey.

## System Boundaries

- **Client:** User-facing web application for job seekers and authorized staff.
- **API:** Authentication, profiles, job discovery, applications, notifications, and administrative operations.
- **Database:** Durable storage for users, job listings, applications, and audit records.
- **Background jobs:** Asynchronous work such as importing listings, sending notifications, and processing scheduled maintenance.
- **External services:** Email, identity, job data providers, and other integrations. Each integration should be isolated behind an adapter.

## Core Principles

- Keep domain rules in the application layer rather than in controllers or UI components.
- Treat external services as unreliable and use timeouts, retries, and idempotency where appropriate.
- Prefer small, independently testable modules over shared global state.
- Record security-sensitive and business-critical changes in an audit trail.
- Design read and write operations so they can evolve without coupling clients to database details.

## Primary Data Flow

1. A user authenticates and receives an authorized session.
2. The client requests profile, job, or application data through the API.
3. The API validates input and permissions before applying domain rules.
4. The API reads or writes the database inside a transaction when consistency requires it.
5. Long-running or retryable work is placed on a background queue.
6. Results and user-visible status are exposed through the API and notifications.

## Operational Requirements

- Structured application logs with correlation IDs.
- Health and readiness checks for deploys and orchestration.
- Metrics for request latency, error rates, queue depth, and integration failures.
- Automated database backups and a tested restore procedure.
- Separate development, test, staging, and production configuration.

## Open Decisions

- Application framework and deployment platform.
- Authentication provider and session strategy.
- Job listing ingestion sources and synchronization frequency.
- Queue and notification providers.
- Availability, retention, and disaster-recovery targets.

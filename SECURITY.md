# Security

## Status

Draft. Review this document before production launch and after major changes to authentication, data handling, or integrations.

## Security Objectives

- Protect personal, account, and application data from unauthorized access.
- Prevent users from accessing or modifying another user’s data.
- Make privileged actions attributable and reviewable.
- Minimize stored sensitive data and limit its lifetime.
- Detect, contain, and recover from security incidents.

## Identity and Access

- Use a trusted identity provider or a well-tested authentication library.
- Store passwords only when necessary, using a modern adaptive password hash and secure reset flow.
- Require server-side authorization checks for every protected resource.
- Apply least privilege to user, staff, service, and database accounts.
- Use short-lived sessions or access tokens, secure refresh rotation, and immediate revocation for compromised sessions.
- Require multi-factor authentication for administrators and other high-risk roles.

## Application Security

- Validate and normalize all external input at API boundaries.
- Use parameterized queries or an ORM; never build SQL from untrusted strings.
- Encode output appropriately and protect browser sessions against CSRF where applicable.
- Configure secure headers, HTTPS, secure cookies, and appropriate cross-origin policies.
- Rate-limit authentication, password reset, application submission, and other abuse-prone endpoints.
- Protect uploads with type and size validation, malware scanning where appropriate, non-executable storage, and access checks.
- Keep dependencies patched and scan builds for known vulnerabilities and leaked secrets.

## Data Protection

- Encrypt traffic in transit and sensitive data at rest.
- Keep production secrets in a managed secret store, never in source control or client bundles.
- Collect only data required for the product and document its purpose.
- Restrict access to resumes, contact details, application records, and audit logs.
- Redact personal data and credentials from logs, traces, error messages, and analytics.
- Define retention, export, correction, and deletion procedures before launch.

## Integrations and Jobs

- Give each external integration its own credentials and minimum required permissions.
- Use explicit timeouts, bounded retries, and idempotency keys for retried operations.
- Verify webhook signatures and reject stale or replayed events.
- Treat imported job content and user-uploaded files as untrusted data.
- Isolate background workers and restrict their database and network access.

## Monitoring and Response

- Alert on authentication anomalies, authorization failures, unusual exports, repeated rate-limit violations, and integration errors.
- Maintain immutable or access-restricted audit records for privileged actions.
- Keep an incident response procedure covering triage, containment, notification, recovery, and lessons learned.
- Test backups, restore procedures, dependency updates, and key rotation regularly.
- Conduct a security review before production launch and after material architectural changes.

## Verification Checklist

- Threat model completed for authentication, job ingestion, applications, uploads, and notifications.
- Authorization tests cover every protected resource and role.
- Secrets and dependency scans pass in CI.
- Security headers and cookie settings verified in staging.
- Backup restoration and incident contacts documented.

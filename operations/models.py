"""Deliberately no models here. Phase 3.4 ("Admin Operations, Moderation &
Platform Health") reuses existing models end to end:

- core.AuditLog        — the one accountability record (already exists).
- accounts.User        — is_active is the suspension mechanism (already
                          enforced by TokenAuthentication and ModelBackend
                          project-wide; see accounts/services.py).
- employers.Employer    — verification_status already has SUSPENDED (Phase
                          2.1); see employers/services.py.
- opportunities.Opportunity — is_disabled_by_staff/disabled_at/disabled_by
                          are the only new columns this phase adds, and
                          they live on the existing model (see its
                          docstring), not a new one.
- verification.EvidenceVerification — surfaced read-only here, never
                          duplicated (see queries.py).

This app is a query/service/view layer over those models, not a new
source of truth. See ARCHITECTURE.md's "Admin Operations" section.
"""

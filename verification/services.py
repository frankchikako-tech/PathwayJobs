from django.db import IntegrityError, transaction
from django.utils import timezone

from core.models import AuditLog
from notifications.services import notify_evidence_verification_revoked, notify_evidence_verified

from .models import EvidenceVerification

SourceType = EvidenceVerification.SourceType
Level = EvidenceVerification.Level
Method = EvidenceVerification.Method
Status = EvidenceVerification.Status

# Evidence tied to an employer's own experience — the "Experience ->
# Participant -> Evidence -> Confirm evidence" flow from the Phase 3.1
# brief. Deliberately excludes AssessmentAttempt (graded automatically,
# never something an employer separately "confirms" — see Section 11.A of
# the brief) and ExperienceEvaluation (the evaluation *is* already the
# employer's own confirmed judgment; an employer confirming their own
# evaluation would be circular) and Certification (a credential's
# authenticity is a staff/manual-review question, never an employer one —
# see Section 12).
EMPLOYER_CONFIRMABLE_SOURCE_TYPES = {
    SourceType.EXPERIENCE_PARTICIPATION,
    SourceType.TASK_SUBMISSION,
}

# Staff have the broadest authority in this phase — any of the five
# source types may be independently verified, not just certifications
# (the brief's worked example), so a future evidence type reachable
# through this same service needs no new branch here.
INDEPENDENTLY_VERIFIABLE_SOURCE_TYPES = set(SourceType.values)

# The only verification method actually implemented in this phase — see
# Method's docstring in models.py for why ISSUER_CONFIRMATION/
# EXTERNAL_SOURCE exist as choices but are rejected here.
IMPLEMENTED_INDEPENDENT_METHODS = {Method.MANUAL_DOCUMENT_REVIEW}


class InvalidSourceTypeError(Exception):
    pass


class NotImplementedMethodError(Exception):
    pass


class MissingRevocationReasonError(Exception):
    pass


def _source_field(source_type):
    return EvidenceVerification.SOURCE_FIELDS[source_type]


def _existing_active(source_type, source_obj, level):
    field = _source_field(source_type)
    return EvidenceVerification.objects.filter(
        **{field: source_obj}, level=level, status=Status.ACTIVE
    ).first()


def _student_for(verification):
    """Resolves the one student a verification's evidence belongs to,
    regardless of which of the five source types it is — used only to
    address the notification, never to re-derive verification
    logic. Each of the five source models reaches its student through a
    different path, so this is the one place that dispatch lives rather
    than duplicating it at every call site."""
    source = verification.source
    if verification.source_type == SourceType.CERTIFICATION:
        return source.student_profile.user
    if verification.source_type == SourceType.TASK_SUBMISSION:
        return source.participation.student
    if verification.source_type == SourceType.EXPERIENCE_EVALUATION:
        return source.participation.student
    # ASSESSMENT_ATTEMPT and EXPERIENCE_PARTICIPATION both carry `student`
    # directly.
    return source.student


def _sync_certification_flag(certification):
    """`Certification.is_verified` (Phase 2.5) predates this app and was
    always documented as "reserved for a future verification workflow" —
    never set to True by anything until now. It stays a denormalized
    mirror of "does an active INDEPENDENTLY_VERIFIED EvidenceVerification
    exist for this certification" — never the primary source of truth
    (the EvidenceVerification row is, per the brief's explicit warning
    against a bare boolean) — updated only here, by the service layer,
    never directly by a serializer or view."""
    is_verified = EvidenceVerification.objects.filter(
        certification=certification, level=Level.INDEPENDENTLY_VERIFIED, status=Status.ACTIVE
    ).exists()
    if certification.is_verified != is_verified:
        certification.is_verified = is_verified
        certification.save(update_fields=["is_verified", "updated_at"])


@transaction.atomic
def confirm_by_employer(source_type, source_obj, actor, notes=""):
    """`source_obj` must already be an object the caller resolved through
    an ownership-scoped queryset (e.g. experiences/views.py's
    `_employer_owned_participation`) — this function performs no
    ownership check of its own, by design: the same pattern every other
    service function in this codebase already follows (e.g.
    `mark_submission_reviewed`), where the *view* layer is responsible for
    resolving `actor`'s own opportunity/participation and the service
    layer trusts that resolved object completely, never a client-supplied
    ID (see ARCHITECTURE.md's "Verification" section on source integrity).

    Idempotent: a second call for the same source and level returns the
    existing active confirmation rather than erroring or creating a
    duplicate — the same idempotent-POST precedent as
    `experiences.services.get_or_create_draft_evaluation`. A concurrent
    duplicate is caught via the model's partial unique constraint and
    resolved the same way."""
    if source_type not in EMPLOYER_CONFIRMABLE_SOURCE_TYPES:
        raise InvalidSourceTypeError(
            f"'{source_type}' evidence cannot be confirmed by an employer."
        )
    existing = _existing_active(source_type, source_obj, Level.EMPLOYER_CONFIRMED)
    if existing is not None:
        return existing

    field = _source_field(source_type)
    try:
        verification = EvidenceVerification.objects.create(
            source_type=source_type,
            level=Level.EMPLOYER_CONFIRMED,
            method=Method.EMPLOYER_CONFIRMATION,
            status=Status.ACTIVE,
            verified_by=actor,
            notes=notes,
            **{field: source_obj},
        )
    except IntegrityError:
        return _existing_active(source_type, source_obj, Level.EMPLOYER_CONFIRMED)

    AuditLog.objects.create(
        actor=actor,
        action="evidence_verification.employer_confirmed",
        target_type="EvidenceVerification",
        target_id=str(verification.pk),
        metadata={"source_type": source_type, "source_id": source_obj.pk},
    )
    return verification


@transaction.atomic
def verify_independently(source_type, source_obj, actor, method, notes=""):
    """Staff-only in practice — enforced by the view layer's `IsAdminRole`
    permission (see verification/views.py), not re-checked here, matching
    how e.g. `transition_employer_status` trusts its `actor` was already
    authorized by the calling view."""
    if source_type not in INDEPENDENTLY_VERIFIABLE_SOURCE_TYPES:
        raise InvalidSourceTypeError(f"Unknown source type '{source_type}'.")
    if method not in IMPLEMENTED_INDEPENDENT_METHODS:
        raise NotImplementedMethodError(
            f"Verification method '{method}' is not yet available on this platform."
        )
    existing = _existing_active(source_type, source_obj, Level.INDEPENDENTLY_VERIFIED)
    if existing is not None:
        return existing

    field = _source_field(source_type)
    try:
        verification = EvidenceVerification.objects.create(
            source_type=source_type,
            level=Level.INDEPENDENTLY_VERIFIED,
            method=method,
            status=Status.ACTIVE,
            verified_by=actor,
            notes=notes,
            **{field: source_obj},
        )
    except IntegrityError:
        return _existing_active(source_type, source_obj, Level.INDEPENDENTLY_VERIFIED)

    if source_type == SourceType.CERTIFICATION:
        _sync_certification_flag(source_obj)

    AuditLog.objects.create(
        actor=actor,
        action="evidence_verification.independently_verified",
        target_type="EvidenceVerification",
        target_id=str(verification.pk),
        metadata={"source_type": source_type, "source_id": source_obj.pk},
    )
    notify_evidence_verified(_student_for(verification), verification)
    return verification


@transaction.atomic
def revoke_verification(verification, actor, reason):
    """Staff-only in practice (view-layer `IsAdminRole`, same as
    `verify_independently`) — revocation is universal, regardless of
    whether the original record was an employer confirmation or an
    independent verification (the brief never grants employers a revoke
    action of their own; see ARCHITECTURE.md). A reason is mandatory. Once
    revoked, a verification never silently reactivates — re-verifying
    creates a brand-new row (the unique constraint only restricts *active*
    rows, so this is allowed once the old one is REVOKED), preserving the
    old row exactly as history."""
    reason = (reason or "").strip()
    if not reason:
        raise MissingRevocationReasonError("A revocation reason is required.")
    if verification.status == Status.REVOKED:
        return verification

    verification.status = Status.REVOKED
    verification.revoked_at = timezone.now()
    verification.revoked_by = actor
    verification.revocation_reason = reason
    verification.save(
        update_fields=["status", "revoked_at", "revoked_by", "revocation_reason", "updated_at"]
    )

    if verification.source_type == SourceType.CERTIFICATION:
        _sync_certification_flag(verification.certification)

    AuditLog.objects.create(
        actor=actor,
        action="evidence_verification.revoked",
        target_type="EvidenceVerification",
        target_id=str(verification.pk),
        metadata={"reason": reason},
    )
    notify_evidence_verification_revoked(_student_for(verification), verification)
    return verification

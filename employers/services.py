from django.utils import timezone

from core.models import AuditLog

from .models import Employer

VerificationStatus = Employer.VerificationStatus

# Explicit allow-list of state transitions. Anything not listed here is
# rejected — this is what stops an employer from being silently moved
# through an invalid sequence (e.g. rejected -> verified directly) and
# guarantees every real transition produces an audit trail.
ALLOWED_TRANSITIONS = {
    VerificationStatus.PENDING: {VerificationStatus.VERIFIED, VerificationStatus.REJECTED},
    VerificationStatus.VERIFIED: {VerificationStatus.SUSPENDED},
    VerificationStatus.REJECTED: {VerificationStatus.PENDING},
    VerificationStatus.SUSPENDED: {VerificationStatus.VERIFIED},
}


class InvalidTransitionError(Exception):
    pass


def transition_employer_status(employer: Employer, new_status: str, actor) -> Employer:
    current = employer.verification_status
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if new_status not in allowed:
        raise InvalidTransitionError(f"Cannot move employer from '{current}' to '{new_status}'.")

    employer.verification_status = new_status
    if new_status == VerificationStatus.VERIFIED:
        employer.verified_at = timezone.now()
        employer.verified_by = actor
    employer.save(update_fields=["verification_status", "verified_at", "verified_by", "updated_at"])

    AuditLog.objects.create(
        actor=actor,
        action=f"employer.{new_status}",
        target_type="Employer",
        target_id=str(employer.pk),
        metadata={"from": current, "to": new_status},
    )
    return employer

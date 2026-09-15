"""Read-side helpers for displaying verification state — kept separate
from services.py (the write side) the same way this codebase already
splits read/write concerns elsewhere (e.g. students/queries.py vs
students/web_views.py's mutations).
"""

from .models import EvidenceVerification

Level = EvidenceVerification.Level
Status = EvidenceVerification.Status

# Independently verified outranks employer confirmed outranks platform
# recorded — used only to pick *one* badge to display when, unusually,
# more than one level is simultaneously active for the same evidence item
# (e.g. an experience participation that's both employer-confirmed and
# later independently verified by staff). Never used to compute a score —
# see ARCHITECTURE.md's "verification indicates evidence provenance, not
# candidate quality" note.
LEVEL_RANK = {
    Level.PLATFORM_RECORDED: 0,
    Level.EMPLOYER_CONFIRMED: 1,
    Level.INDEPENDENTLY_VERIFIED: 2,
}

LEVEL_EXPLANATIONS = {
    Level.PLATFORM_RECORDED: (
        "PathwayJobs verified that this activity was completed and recorded on the platform."
    ),
    Level.EMPLOYER_CONFIRMED: "The employer connected to this experience confirmed this evidence.",
    Level.INDEPENDENTLY_VERIFIED: (
        "PathwayJobs independently reviewed this evidence using an approved verification process."
    ),
}


def active_verifications_by_source_id(source_type, source_ids):
    """One query per call — never one per evidence item — returning
    {source_id: EvidenceVerification}, the single highest-ranked active
    verification per source id."""
    source_ids = [sid for sid in source_ids if sid is not None]
    if not source_ids:
        return {}
    field = EvidenceVerification.SOURCE_FIELDS[source_type]
    queryset = EvidenceVerification.objects.filter(
        source_type=source_type, status=Status.ACTIVE, **{f"{field}_id__in": source_ids}
    )

    best = {}
    for verification in queryset:
        source_id = getattr(verification, f"{field}_id")
        current_best = best.get(source_id)
        if current_best is None or LEVEL_RANK[verification.level] > LEVEL_RANK[current_best.level]:
            best[source_id] = verification
    return best


def verification_badge(level, verified_at=None):
    """The viewer-safe display shape for a verification level — never
    includes staff notes, the verifier's identity, or revocation details
    (see ARCHITECTURE.md's "Verification does not override privacy"
    section); only `level`/`level_label`/`explanation`/`verified_at` are
    ever exposed here, regardless of who created the underlying record."""
    return {
        "level": level,
        "level_label": Level(level).label,
        "explanation": LEVEL_EXPLANATIONS[level],
        "verified_at": verified_at,
    }

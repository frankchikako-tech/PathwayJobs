"""Staff-only serializers — every field here, including `notes` and
`revocation_reason`, is safe only because every view in verification/views.py
that uses these is gated behind `IsAdminRole`. Nothing here is ever reused
on a student/employer/public-facing endpoint — the Evidence Profile's own
viewer-safe verification display lives in verification/queries.py's
`verification_badge`, not here.
"""

from rest_framework import serializers

from .models import EvidenceVerification


class StaffVerificationSerializer(serializers.ModelSerializer):
    source_id = serializers.IntegerField(read_only=True)
    verified_by_username = serializers.CharField(
        source="verified_by.username", read_only=True, default=None
    )
    revoked_by_username = serializers.CharField(
        source="revoked_by.username", read_only=True, default=None
    )

    class Meta:
        model = EvidenceVerification
        fields = [
            "id",
            "source_type",
            "source_id",
            "level",
            "method",
            "status",
            "verified_by_username",
            "verified_at",
            "notes",
            "revoked_at",
            "revoked_by_username",
            "revocation_reason",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class VerifyIndependentlyInputSerializer(serializers.Serializer):
    """Input-only for `POST /api/admin/verifications/verify/`.
    Deliberately does NOT accept `verified_by`/`verified_at`/`status` —
    those are always server-derived (see the Phase 3.1 brief's explicit
    "the client must never control these" requirement)."""

    source_type = serializers.ChoiceField(choices=EvidenceVerification.SourceType.choices)
    source_id = serializers.IntegerField()
    method = serializers.ChoiceField(choices=EvidenceVerification.Method.choices)
    notes = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)


class RevokeInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=2000)

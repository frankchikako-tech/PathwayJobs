"""Staff-only verification API — mirrors employers/views.py's admin
verification endpoints exactly (list/detail/action, gated on
`IsAdminRole`, no separate web UI, same as the employer verification
workflow already ships with). Employer *confirmation* endpoints live in
experiences/views.py instead, nested under the employer's own opportunity
— see that module and ARCHITECTURE.md for why.
"""

from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from assessments.models import AssessmentAttempt
from core.permissions import IsAdminRole
from experiences.models import ExperienceEvaluation, ExperienceParticipation, TaskSubmission
from students.models import Certification

from .models import EvidenceVerification
from .serializers import (
    RevokeInputSerializer,
    StaffVerificationSerializer,
    VerifyIndependentlyInputSerializer,
)
from .services import (
    InvalidSourceTypeError,
    MissingRevocationReasonError,
    NotImplementedMethodError,
    revoke_verification,
    verify_independently,
)

SourceType = EvidenceVerification.SourceType

# Maps each source_type value to the model staff can point a verification
# at — used only to resolve `source_id` to a real row (404 if it doesn't
# exist); staff authorization itself comes entirely from `IsAdminRole`,
# there is no per-source ownership check here (see
# verification/services.py::verify_independently's docstring).
SOURCE_MODELS = {
    SourceType.ASSESSMENT_ATTEMPT: AssessmentAttempt,
    SourceType.EXPERIENCE_PARTICIPATION: ExperienceParticipation,
    SourceType.TASK_SUBMISSION: TaskSubmission,
    SourceType.EXPERIENCE_EVALUATION: ExperienceEvaluation,
    SourceType.CERTIFICATION: Certification,
}


class StaffVerificationListView(generics.ListAPIView):
    """GET /api/admin/verifications/ — optionally filtered by
    ?source_type=&status=&level=."""

    serializer_class = StaffVerificationSerializer
    permission_classes = [IsAdminRole]

    def get_queryset(self):
        queryset = EvidenceVerification.objects.select_related("verified_by", "revoked_by").all()
        for param in ("source_type", "status", "level"):
            value = self.request.query_params.get(param)
            if value:
                queryset = queryset.filter(**{param: value})
        return queryset


class StaffVerificationDetailView(generics.RetrieveAPIView):
    serializer_class = StaffVerificationSerializer
    permission_classes = [IsAdminRole]
    queryset = EvidenceVerification.objects.select_related("verified_by", "revoked_by").all()


class StaffVerifyIndependentlyView(APIView):
    """POST /api/admin/verifications/verify/ — body: {source_type,
    source_id, method, notes}. The one staff-facing "create independent
    verification" endpoint, for any of the five supported source types —
    not one endpoint per type, since the operation and its authorization
    rule are identical regardless of which evidence it targets."""

    permission_classes = [IsAdminRole]

    def post(self, request):
        input_serializer = VerifyIndependentlyInputSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        data = input_serializer.validated_data

        model = SOURCE_MODELS[data["source_type"]]
        source_obj = get_object_or_404(model, pk=data["source_id"])

        try:
            verification = verify_independently(
                data["source_type"],
                source_obj,
                actor=request.user,
                method=data["method"],
                notes=data.get("notes", ""),
            )
        except InvalidSourceTypeError as exc:
            raise ValidationError({"source_type": [str(exc)]}) from exc
        except NotImplementedMethodError as exc:
            raise ValidationError({"method": [str(exc)]}) from exc
        return Response(
            StaffVerificationSerializer(verification).data, status=status.HTTP_201_CREATED
        )


class StaffVerificationRevokeView(APIView):
    """POST /api/admin/verifications/<pk>/revoke/ — body: {reason}.
    Universal: works on both employer-confirmed and independently-verified
    records, since staff (not the original confirmer) is the only actor
    ever granted revocation authority in this phase."""

    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        verification = get_object_or_404(EvidenceVerification, pk=pk)
        input_serializer = RevokeInputSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            revoke_verification(
                verification,
                actor=request.user,
                reason=input_serializer.validated_data["reason"],
            )
        except MissingRevocationReasonError as exc:
            raise ValidationError({"reason": [str(exc)]}) from exc
        return Response(StaffVerificationSerializer(verification).data)

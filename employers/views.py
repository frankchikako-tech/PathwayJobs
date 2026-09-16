from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.permissions import IsAdminRole, IsEmployerRole

from .models import Employer
from .serializers import EmployerSerializer
from .services import InvalidTransitionError, transition_employer_status


class EmployerCreateView(generics.CreateAPIView):
    """Employer creates their own company profile. One profile per user."""

    serializer_class = EmployerSerializer
    permission_classes = [IsEmployerRole]

    def perform_create(self, serializer):
        if Employer.objects.filter(owner=self.request.user).exists():
            raise ValidationError("An employer profile already exists for this account.")
        serializer.save(owner=self.request.user)


class EmployerMeView(generics.RetrieveUpdateAPIView):
    """The authenticated employer's own profile. Verification fields are
    read-only here regardless of what's posted — see EmployerSerializer."""

    serializer_class = EmployerSerializer
    permission_classes = [IsEmployerRole]

    def get_object(self):
        try:
            return self.request.user.employer_profile
        except Employer.DoesNotExist as exc:
            raise Http404("Employer profile has not been created yet.") from exc


class EmployerAdminListView(generics.ListAPIView):
    """Admin-only listing of all employers, optionally filtered by
    verification status via ?status=pending|verified|rejected|suspended."""

    serializer_class = EmployerSerializer
    permission_classes = [IsAdminRole]

    def get_queryset(self):
        queryset = Employer.objects.all().order_by("-created_at")
        status_filter = self.request.query_params.get("status")
        if status_filter:
            queryset = queryset.filter(verification_status=status_filter)
        return queryset


class EmployerAdminDetailView(generics.RetrieveAPIView):
    serializer_class = EmployerSerializer
    permission_classes = [IsAdminRole]
    queryset = Employer.objects.all()


class EmployerVerificationActionView(APIView):
    """POST /admin/employers/<pk>/<action>/ where action is one of
    verify, reject, suspend, restore. Admin-only; transitions are validated
    server-side by services.transition_employer_status, which is the only
    code path allowed to change verification_status."""

    permission_classes = [IsAdminRole]

    ACTION_TARGET_STATUS = {
        "verify": Employer.VerificationStatus.VERIFIED,
        "reject": Employer.VerificationStatus.REJECTED,
        "suspend": Employer.VerificationStatus.SUSPENDED,
        "restore": Employer.VerificationStatus.VERIFIED,
    }

    def post(self, request, pk, action):
        if action not in self.ACTION_TARGET_STATUS:
            return Response(
                {"detail": f"Unknown action '{action}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        employer = get_object_or_404(Employer, pk=pk)
        reason = (request.data.get("reason") or "").strip()
        try:
            transition_employer_status(
                employer, self.ACTION_TARGET_STATUS[action], actor=request.user, reason=reason
            )
        except InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerSerializer(employer).data)

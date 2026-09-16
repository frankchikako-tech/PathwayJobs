"""Staff-only API. Every view here is IsAdminRole-gated — the same
application-level `role` check used by Phase 2.1's employer-verification
API and Phase 3.1's verification API, not a second admin mechanism (see
core/permissions.py::IsAdminRole's own docstring for why `is_staff`/
`is_superuser` are deliberately not used).
"""

from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.services import (
    AlreadySuspendedError,
    NotSuspendedError,
    reactivate_user,
    suspend_user,
)
from core.permissions import IsAdminRole
from opportunities.models import Opportunity
from opportunities.services import (
    AlreadyDisabledError,
    NotDisabledError,
    disable_opportunity,
    restore_opportunity,
)

from . import queries
from .pagination import StaffQueuePagination
from .serializers import (
    AuditLogSerializer,
    OpportunityModerationSerializer,
    UserModerationSerializer,
)


class DashboardAPIView(APIView):
    """GET /api/admin/dashboard/ — bounded aggregate counts only, see
    operations/queries.py::platform_health for the query shape."""

    permission_classes = [IsAdminRole]

    def get(self, request):
        return Response(
            {
                "health": queries.platform_health(),
                "needs_attention": queries.needs_attention_counts(),
            }
        )


class UserModerationListAPIView(generics.ListAPIView):
    """GET /api/admin/users/?role=&active=&q=&page="""

    serializer_class = UserModerationSerializer
    permission_classes = [IsAdminRole]
    pagination_class = StaffQueuePagination

    def get_queryset(self):
        params = self.request.query_params
        active = params.get("active")
        if active == "true":
            active = True
        elif active == "false":
            active = False
        else:
            active = None
        return queries.user_queue(
            role=params.get("role"), active=active, search=params.get("q", "")
        )


class UserModerationActionAPIView(APIView):
    """POST /api/admin/users/<pk>/<action>/ — action is suspend or
    reactivate. A staff account can never suspend itself or another admin
    through this endpoint — both are lockout/abuse risks this phase
    deliberately guards against even though the brief doesn't name them
    explicitly (see the brief's own "question every irreversible-looking
    action" guidance)."""

    permission_classes = [IsAdminRole]

    def post(self, request, pk, action):
        if action not in {"suspend", "reactivate"}:
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        target = get_object_or_404(User, pk=pk)
        if action == "suspend":
            if target.pk == request.user.pk:
                return Response(
                    {"detail": "You cannot suspend your own account."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if target.role == User.Role.ADMIN:
                return Response(
                    {"detail": "Admin accounts cannot be suspended through this endpoint."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            reason = (request.data.get("reason") or "").strip()
            try:
                suspend_user(target, actor=request.user, reason=reason)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            except AlreadySuspendedError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        else:
            try:
                reactivate_user(target, actor=request.user)
            except NotSuspendedError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(UserModerationSerializer(target).data)


class OpportunityModerationListAPIView(generics.ListAPIView):
    """GET /api/admin/opportunities/?disabled=&status=&q=&page="""

    serializer_class = OpportunityModerationSerializer
    permission_classes = [IsAdminRole]
    pagination_class = StaffQueuePagination

    def get_queryset(self):
        params = self.request.query_params
        disabled = params.get("disabled")
        if disabled == "true":
            disabled = True
        elif disabled == "false":
            disabled = False
        else:
            disabled = None
        return queries.opportunity_queue(
            disabled=disabled, status=params.get("status"), search=params.get("q", "")
        )


class OpportunityModerationActionAPIView(APIView):
    """POST /api/admin/opportunities/<pk>/<action>/ — action is disable or
    restore. `disable` requires a non-empty reason (stored in AuditLog
    metadata only, never on the Opportunity itself)."""

    permission_classes = [IsAdminRole]

    def post(self, request, pk, action):
        opportunity = get_object_or_404(Opportunity, pk=pk)
        if action == "disable":
            reason = (request.data.get("reason") or "").strip()
            try:
                disable_opportunity(opportunity, actor=request.user, reason=reason)
            except ValueError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            except AlreadyDisabledError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        elif action == "restore":
            try:
                restore_opportunity(opportunity, actor=request.user)
            except NotDisabledError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        else:
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response(OpportunityModerationSerializer(opportunity).data)


class AuditLogListAPIView(generics.ListAPIView):
    """GET /api/admin/audit/?action=&actor=&target_type=&page — staff only,
    never exposed to students/employers/anonymous users. Append-only:
    there is deliberately no PATCH/DELETE view for AuditLog anywhere."""

    serializer_class = AuditLogSerializer
    permission_classes = [IsAdminRole]
    pagination_class = StaffQueuePagination

    def get_queryset(self):
        params = self.request.query_params
        return queries.audit_log_queue(
            action=params.get("action", ""),
            actor_id=params.get("actor") or None,
            target_type=params.get("target_type", ""),
        )

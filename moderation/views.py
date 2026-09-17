"""Thin API views. Report creation dispatches, by an explicit
`target_type` choice, to one of six non-generic `create_*_report`
service functions — the wire format groups six real, typed operations
under one endpoint shape; nothing about the underlying authorization or
object resolution is generic (see services.py). Staff views are
IsAdminRole-gated, the same application-level check every other staff
surface in this codebase uses."""

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from applications.models import Application
from core.permissions import IsAdminRole
from experiences.models import ExperienceParticipation
from messaging.models import Conversation, Message

from . import queries, services
from .models import ModerationReport
from .pagination import ModerationQueuePagination, MyReportsPagination
from .serializers import (
    InternalNoteSerializer,
    MessageContextSerializer,
    ModerationReportDetailSerializer,
    ModerationReportListSerializer,
    MyModerationReportSerializer,
    ReportCreateSerializer,
    ResolutionSerializer,
)

TargetType = ModerationReport.TargetType


class ReportCreateAPIView(APIView):
    """POST /api/reports/ — any authenticated user. `target_type` +
    `target_id` are the only way to name what's being reported; there is
    no field capable of asserting ownership, ownership of the target, or
    who the reporter is — both are always resolved server-side."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        input_serializer = ReportCreateSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        data = input_serializer.validated_data
        target_type = data["target_type"]
        target_id = data["target_id"]
        reason = data["reason"]
        description = data.get("description", "")

        try:
            if target_type == TargetType.OPPORTUNITY:
                target = queries.visible_opportunity_or_none(target_id)
                if target is None:
                    raise Http404
                report = services.create_opportunity_report(
                    request.user, target, reason, description
                )
            elif target_type == TargetType.USER:
                target = get_object_or_404(User, pk=target_id)
                report = services.create_user_report(request.user, target, reason, description)
            elif target_type == TargetType.APPLICATION:
                target = get_object_or_404(
                    Application.objects.select_related("opportunity__employer", "student"),
                    pk=target_id,
                )
                report = services.create_application_report(
                    request.user, target, reason, description
                )
            elif target_type == TargetType.EXPERIENCE_PARTICIPATION:
                target = get_object_or_404(
                    ExperienceParticipation.objects.select_related(
                        "opportunity__employer", "student"
                    ),
                    pk=target_id,
                )
                report = services.create_experience_report(
                    request.user, target, reason, description
                )
            elif target_type == TargetType.MESSAGE:
                target = get_object_or_404(
                    Message.objects.select_related("conversation"), pk=target_id
                )
                report = services.create_message_report(request.user, target, reason, description)
            else:
                target = get_object_or_404(Conversation, pk=target_id)
                report = services.create_conversation_report(
                    request.user, target, reason, description
                )
        except services.SelfReportError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except services.TargetNotAccessibleError:
            raise Http404 from None
        except services.DuplicateReportError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except services.ReportValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(MyModerationReportSerializer(report).data, status=status.HTTP_201_CREATED)


class MyReportListAPIView(generics.ListAPIView):
    serializer_class = MyModerationReportSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = MyReportsPagination

    def get_queryset(self):
        return queries.reports_for_reporter(self.request.user)


class MyReportDetailAPIView(generics.RetrieveAPIView):
    serializer_class = MyModerationReportSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return queries.reports_for_reporter(self.request.user)


# --- Staff ---


class ModerationQueueListAPIView(generics.ListAPIView):
    """GET /api/admin/reports/?status=&target_type=&reason=&assigned_to=&reporter=&q=&page="""

    serializer_class = ModerationReportListSerializer
    permission_classes = [IsAdminRole]
    pagination_class = ModerationQueuePagination

    def get_queryset(self):
        params = self.request.query_params
        return queries.report_queue(
            status=params.get("status"),
            target_type=params.get("target_type"),
            reason=params.get("reason"),
            assigned_to_id=params.get("assigned_to") or None,
            reporter_id=params.get("reporter") or None,
            search=params.get("q", ""),
        )


class ModerationReportDetailAPIView(APIView):
    """GET /api/admin/reports/<pk>/ — staff only. For a message/
    conversation-target report, every access is audited (Section 15) and
    the response includes only the bounded surrounding context, never
    the full conversation."""

    permission_classes = [IsAdminRole]

    def get(self, request, pk):
        report = get_object_or_404(queries.report_detail_queryset(), pk=pk)
        services.log_private_content_access(report, request.user)
        payload = ModerationReportDetailSerializer(report).data
        if report.target_type == TargetType.MESSAGE:
            context_messages = queries.bounded_message_context(report.message)
            payload["message_context"] = MessageContextSerializer(
                context_messages, many=True, context={"reported_message_id": report.message_id}
            ).data
        elif report.target_type == TargetType.CONVERSATION:
            context_messages = queries.bounded_conversation_context(report.conversation)
            payload["message_context"] = MessageContextSerializer(
                context_messages, many=True, context={"reported_message_id": None}
            ).data
        return Response(payload)


class ModerationReportClaimAPIView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        report = get_object_or_404(ModerationReport, pk=pk)
        try:
            report = services.claim_report(report, request.user)
        except (services.InvalidTransitionError, services.AlreadyClaimedError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(ModerationReportDetailSerializer(report).data)


class ModerationReportStartReviewAPIView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        report = get_object_or_404(ModerationReport, pk=pk)
        try:
            report = services.start_review(report, request.user)
        except (services.InvalidTransitionError, services.AlreadyClaimedError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(ModerationReportDetailSerializer(report).data)


class ModerationReportResolveAPIView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        report = get_object_or_404(ModerationReport, pk=pk)
        input_serializer = ResolutionSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            report = services.resolve_report(
                report, request.user, input_serializer.validated_data["reason"]
            )
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except services.ReportValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ModerationReportDetailSerializer(report).data)


class ModerationReportDismissAPIView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        report = get_object_or_404(ModerationReport, pk=pk)
        input_serializer = ResolutionSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            report = services.dismiss_report(
                report, request.user, input_serializer.validated_data["reason"]
            )
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except services.ReportValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ModerationReportDetailSerializer(report).data)


class ModerationReportEscalateAPIView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        report = get_object_or_404(ModerationReport, pk=pk)
        input_serializer = ResolutionSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            report = services.escalate_report(
                report, request.user, input_serializer.validated_data["reason"]
            )
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except services.ReportValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ModerationReportDetailSerializer(report).data)


class ModerationReportNoteAPIView(APIView):
    permission_classes = [IsAdminRole]

    def post(self, request, pk):
        report = get_object_or_404(ModerationReport, pk=pk)
        input_serializer = InternalNoteSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            updated = services.add_internal_note(
                report, request.user, input_serializer.validated_data["note"]
            )
        except services.ReportValidationError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ModerationReportDetailSerializer(updated).data)


class ModerationReportActionAPIView(APIView):
    """POST /api/admin/reports/<pk>/action/<action>/ — action is
    `suspend_user` (user-target reports only) or `disable_opportunity`
    (opportunity-target reports only). Every other target type has no
    direct action here by design — see services.py."""

    permission_classes = [IsAdminRole]

    def post(self, request, pk, action):
        report = get_object_or_404(ModerationReport, pk=pk)
        reason = (request.data.get("reason") or "").strip()
        try:
            if action == "suspend_user":
                services.suspend_reported_user(report, request.user, reason)
            elif action == "disable_opportunity":
                services.disable_reported_opportunity(report, request.user, reason)
            else:
                return Response(
                    {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
                )
        except (services.ModerationError, ValueError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ModerationReportDetailSerializer(report).data)

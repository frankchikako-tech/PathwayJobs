from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Notification
from .pagination import NotificationPagination
from .queries import mark_all_read, mark_read, notifications_for, unread_count
from .serializers import NotificationSerializer


class NotificationListAPIView(generics.ListAPIView):
    """GET /api/notifications/ — the caller's own notifications only
    (ownership is the queryset, same pattern as every other "my own
    stuff" endpoint in this codebase), newest first. `?unread=true`
    filters to unread only; `?type=<notification_type>` filters by type.
    Paginated — see NotificationPagination for the hard page-size
    ceiling."""

    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = NotificationPagination

    def get_queryset(self):
        unread_only = self.request.query_params.get("unread") == "true"
        notification_type = self.request.query_params.get("type")
        return notifications_for(
            self.request.user, unread_only=unread_only, notification_type=notification_type
        )


class UnreadCountAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response({"unread_count": unread_count(request.user)})


class MarkNotificationReadAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        notification = get_object_or_404(Notification, pk=pk, recipient=request.user)
        mark_read(notification)
        return Response(NotificationSerializer(notification).data)


class MarkAllNotificationsReadAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        count = mark_all_read(request.user)
        return Response({"marked_read": count})

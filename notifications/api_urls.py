from django.urls import path

from . import views

urlpatterns = [
    path("notifications/", views.NotificationListAPIView.as_view(), name="api-notification-list"),
    path(
        "notifications/unread-count/",
        views.UnreadCountAPIView.as_view(),
        name="api-notification-unread-count",
    ),
    path(
        "notifications/<int:pk>/read/",
        views.MarkNotificationReadAPIView.as_view(),
        name="api-notification-read",
    ),
    path(
        "notifications/read-all/",
        views.MarkAllNotificationsReadAPIView.as_view(),
        name="api-notification-read-all",
    ),
]

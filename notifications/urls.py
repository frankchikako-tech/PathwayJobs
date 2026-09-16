from django.urls import path

from . import web_views

urlpatterns = [
    path("notifications/", web_views.NotificationListView.as_view(), name="notification-list"),
    path(
        "notifications/<int:pk>/open/",
        web_views.NotificationOpenView.as_view(),
        name="notification-open",
    ),
    path(
        "notifications/<int:pk>/read/",
        web_views.MarkNotificationReadView.as_view(),
        name="notification-read",
    ),
    path(
        "notifications/read-all/",
        web_views.MarkAllNotificationsReadView.as_view(),
        name="notification-read-all",
    ),
    path(
        "notifications/preferences/",
        web_views.NotificationPreferencesView.as_view(),
        name="notification-preferences",
    ),
]

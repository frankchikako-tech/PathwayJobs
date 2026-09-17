from django.urls import path

from . import views

urlpatterns = [
    path("reports/", views.ReportCreateAPIView.as_view(), name="api-moderation-report-create"),
    path("my/reports/", views.MyReportListAPIView.as_view(), name="api-my-moderation-report-list"),
    path(
        "my/reports/<int:pk>/",
        views.MyReportDetailAPIView.as_view(),
        name="api-my-moderation-report-detail",
    ),
    path(
        "admin/reports/",
        views.ModerationQueueListAPIView.as_view(),
        name="api-admin-moderation-report-list",
    ),
    path(
        "admin/reports/<int:pk>/",
        views.ModerationReportDetailAPIView.as_view(),
        name="api-admin-moderation-report-detail",
    ),
    path(
        "admin/reports/<int:pk>/claim/",
        views.ModerationReportClaimAPIView.as_view(),
        name="api-admin-moderation-report-claim",
    ),
    path(
        "admin/reports/<int:pk>/start-review/",
        views.ModerationReportStartReviewAPIView.as_view(),
        name="api-admin-moderation-report-start-review",
    ),
    path(
        "admin/reports/<int:pk>/resolve/",
        views.ModerationReportResolveAPIView.as_view(),
        name="api-admin-moderation-report-resolve",
    ),
    path(
        "admin/reports/<int:pk>/dismiss/",
        views.ModerationReportDismissAPIView.as_view(),
        name="api-admin-moderation-report-dismiss",
    ),
    path(
        "admin/reports/<int:pk>/escalate/",
        views.ModerationReportEscalateAPIView.as_view(),
        name="api-admin-moderation-report-escalate",
    ),
    path(
        "admin/reports/<int:pk>/note/",
        views.ModerationReportNoteAPIView.as_view(),
        name="api-admin-moderation-report-note",
    ),
    path(
        "admin/reports/<int:pk>/action/<str:action>/",
        views.ModerationReportActionAPIView.as_view(),
        name="api-admin-moderation-report-action",
    ),
]

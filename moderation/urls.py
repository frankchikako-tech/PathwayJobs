from django.urls import path

from . import web_views

urlpatterns = [
    # Reporting — contextual, integrated into existing pages.
    path(
        "opportunities/<int:pk>/report/",
        web_views.ReportOpportunityView.as_view(),
        name="report-opportunity",
    ),
    path("students/<str:username>/report/", web_views.ReportUserView.as_view(), name="report-user"),
    path(
        "applications/<int:pk>/report/",
        web_views.ReportApplicationView.as_view(),
        name="report-application",
    ),
    path(
        "opportunities/<int:pk>/applicants/<int:app_pk>/report/",
        web_views.EmployerReportApplicationView.as_view(),
        name="report-application-employer",
    ),
    path(
        "experiences/<int:participation_pk>/report/",
        web_views.ReportExperienceView.as_view(),
        name="report-experience",
    ),
    path(
        "opportunities/<int:pk>/experience/participants/<int:participation_pk>/report/",
        web_views.EmployerReportExperienceView.as_view(),
        name="report-experience-employer",
    ),
    path(
        "messages/message/<int:message_pk>/report/",
        web_views.ReportMessageView.as_view(),
        name="report-message",
    ),
    path(
        "messages/<int:pk>/report/",
        web_views.ReportConversationView.as_view(),
        name="report-conversation",
    ),
    # Reporter's own report history.
    path("my/reports/", web_views.MyReportListView.as_view(), name="my-moderation-report-list"),
    path(
        "my/reports/<int:pk>/",
        web_views.MyReportDetailView.as_view(),
        name="my-moderation-report-detail",
    ),
    # Staff.
    path(
        "staff/moderation/", web_views.StaffModerationQueueView.as_view(), name="staff-moderation"
    ),
    path(
        "staff/moderation/<int:pk>/",
        web_views.StaffModerationReportDetailView.as_view(),
        name="staff-moderation-report-detail",
    ),
    path(
        "staff/moderation/<int:pk>/<str:action>/",
        web_views.StaffModerationReportActionView.as_view(),
        name="staff-moderation-report-action",
    ),
]

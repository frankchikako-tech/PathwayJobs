from django.urls import path

from . import web_views

urlpatterns = [
    path("", web_views.StaffDashboardView.as_view(), name="staff-dashboard"),
    path("users/", web_views.StaffUserListView.as_view(), name="staff-users"),
    path(
        "users/<int:pk>/<str:action>/",
        web_views.StaffUserActionView.as_view(),
        name="staff-user-action",
    ),
    path("employers/", web_views.StaffEmployerListView.as_view(), name="staff-employers"),
    path(
        "employers/<int:pk>/<str:action>/",
        web_views.StaffEmployerActionView.as_view(),
        name="staff-employer-action",
    ),
    path(
        "opportunities/", web_views.StaffOpportunityListView.as_view(), name="staff-opportunities"
    ),
    path(
        "opportunities/<int:pk>/<str:action>/",
        web_views.StaffOpportunityActionView.as_view(),
        name="staff-opportunity-action",
    ),
    path("audit/", web_views.StaffAuditLogView.as_view(), name="staff-audit-log"),
]

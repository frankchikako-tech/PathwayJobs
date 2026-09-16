from django.urls import path

from . import views

urlpatterns = [
    path("admin/dashboard/", views.DashboardAPIView.as_view(), name="api-admin-dashboard"),
    path("admin/users/", views.UserModerationListAPIView.as_view(), name="api-admin-user-list"),
    path(
        "admin/users/<int:pk>/<str:action>/",
        views.UserModerationActionAPIView.as_view(),
        name="api-admin-user-action",
    ),
    path(
        "admin/opportunities/",
        views.OpportunityModerationListAPIView.as_view(),
        name="api-admin-opportunity-list",
    ),
    path(
        "admin/opportunities/<int:pk>/<str:action>/",
        views.OpportunityModerationActionAPIView.as_view(),
        name="api-admin-opportunity-action",
    ),
    path("admin/audit/", views.AuditLogListAPIView.as_view(), name="api-admin-audit-list"),
]

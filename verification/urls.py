from django.urls import path

from . import views

urlpatterns = [
    path(
        "admin/verifications/",
        views.StaffVerificationListView.as_view(),
        name="api-admin-verification-list",
    ),
    path(
        "admin/verifications/verify/",
        views.StaffVerifyIndependentlyView.as_view(),
        name="api-admin-verification-verify",
    ),
    path(
        "admin/verifications/<int:pk>/",
        views.StaffVerificationDetailView.as_view(),
        name="api-admin-verification-detail",
    ),
    path(
        "admin/verifications/<int:pk>/revoke/",
        views.StaffVerificationRevokeView.as_view(),
        name="api-admin-verification-revoke",
    ),
]

from django.urls import path

from . import views

urlpatterns = [
    path("employers/", views.EmployerCreateView.as_view(), name="employer-create"),
    path("employers/me/", views.EmployerMeView.as_view(), name="employer-me"),
    path("admin/employers/", views.EmployerAdminListView.as_view(), name="employer-admin-list"),
    path(
        "admin/employers/<int:pk>/",
        views.EmployerAdminDetailView.as_view(),
        name="employer-admin-detail",
    ),
    path(
        "admin/employers/<int:pk>/<str:action>/",
        views.EmployerVerificationActionView.as_view(),
        name="employer-admin-action",
    ),
]

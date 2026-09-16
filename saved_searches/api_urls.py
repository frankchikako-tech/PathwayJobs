from django.urls import path

from . import views

urlpatterns = [
    # Employer.
    path(
        "employers/me/talent-searches/",
        views.EmployerTalentSearchListCreateAPIView.as_view(),
        name="api-employer-talent-search-list",
    ),
    path(
        "employers/me/talent-searches/<int:pk>/",
        views.EmployerTalentSearchDetailAPIView.as_view(),
        name="api-employer-talent-search-detail",
    ),
    path(
        "employers/me/talent-searches/<int:pk>/<str:action>/",
        views.EmployerTalentSearchActionAPIView.as_view(),
        name="api-employer-talent-search-action",
    ),
    # Student.
    path(
        "students/me/opportunity-searches/",
        views.StudentOpportunitySearchListCreateAPIView.as_view(),
        name="api-student-opportunity-search-list",
    ),
    path(
        "students/me/opportunity-searches/<int:pk>/",
        views.StudentOpportunitySearchDetailAPIView.as_view(),
        name="api-student-opportunity-search-detail",
    ),
    path(
        "students/me/opportunity-searches/<int:pk>/<str:action>/",
        views.StudentOpportunitySearchActionAPIView.as_view(),
        name="api-student-opportunity-search-action",
    ),
]

from django.urls import path

from . import web_views

urlpatterns = [
    # Employer management (session-authenticated, ownership-scoped).
    path("opportunities/", web_views.OpportunityListView.as_view(), name="opportunity-list"),
    path(
        "opportunities/create/",
        web_views.OpportunityCreateView.as_view(),
        name="opportunity-create",
    ),
    path(
        "opportunities/<int:pk>/edit/",
        web_views.OpportunityEditView.as_view(),
        name="opportunity-edit",
    ),
    path(
        "opportunities/<int:pk>/preview/",
        web_views.OpportunityPreviewView.as_view(),
        name="opportunity-preview",
    ),
    path(
        "opportunities/<int:pk>/action/<str:action>/",
        web_views.OpportunityActionView.as_view(),
        name="opportunity-action",
    ),
    # Public discovery (anonymous/student-facing).
    path(
        "find-opportunities/",
        web_views.PublicOpportunityListView.as_view(),
        name="opportunity-browse",
    ),
    path(
        "find-opportunities/<int:pk>/",
        web_views.PublicOpportunityDetailView.as_view(),
        name="opportunity-detail",
    ),
]

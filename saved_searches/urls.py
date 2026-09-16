from django.urls import path

from . import web_views

urlpatterns = [
    # Employer.
    path(
        "candidates/searches/",
        web_views.SavedTalentSearchListView.as_view(),
        name="saved-talent-searches",
    ),
    path(
        "talent/save-search/", web_views.SaveTalentSearchView.as_view(), name="save-talent-search"
    ),
    path(
        "candidates/searches/<int:pk>/<str:action>/",
        web_views.TalentSearchActionView.as_view(),
        name="talent-search-action",
    ),
    # Student.
    path(
        "opportunity-searches/",
        web_views.SavedOpportunitySearchListView.as_view(),
        name="saved-opportunity-searches",
    ),
    path(
        "find-opportunities/save-search/",
        web_views.SaveOpportunitySearchView.as_view(),
        name="save-opportunity-search",
    ),
    path(
        "opportunity-searches/<int:pk>/<str:action>/",
        web_views.OpportunitySearchActionView.as_view(),
        name="opportunity-search-action",
    ),
]

from django.urls import path

from . import views

urlpatterns = [
    path(
        "opportunities/", views.PublicOpportunityListAPIView.as_view(), name="api-opportunity-list"
    ),
    path(
        "opportunities/<int:pk>/",
        views.PublicOpportunityDetailAPIView.as_view(),
        name="api-opportunity-detail",
    ),
    path(
        "employers/me/opportunities/",
        views.MyOpportunityListCreateAPIView.as_view(),
        name="api-my-opportunity-list",
    ),
    path(
        "employers/me/opportunities/<int:pk>/",
        views.MyOpportunityDetailAPIView.as_view(),
        name="api-my-opportunity-detail",
    ),
    path(
        "employers/me/opportunities/<int:pk>/action/<str:action>/",
        views.OpportunityActionAPIView.as_view(),
        name="api-my-opportunity-action",
    ),
]

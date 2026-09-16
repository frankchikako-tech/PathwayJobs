from django.urls import path

from . import views

urlpatterns = [
    path(
        "opportunities/<int:pk>/apply/", views.ApplyAPIView.as_view(), name="api-opportunity-apply"
    ),
    path(
        "my/applications/", views.MyApplicationListAPIView.as_view(), name="api-my-application-list"
    ),
    path(
        "my/applications/<int:pk>/",
        views.MyApplicationDetailAPIView.as_view(),
        name="api-my-application-detail",
    ),
    path(
        "my/applications/<int:pk>/withdraw/",
        views.MyApplicationWithdrawAPIView.as_view(),
        name="api-my-application-withdraw",
    ),
    path(
        "applications/<int:pk>/resume/",
        views.ApplicationResumeAPIView.as_view(),
        name="api-application-resume",
    ),
    path(
        "my/applications/<int:pk>/timeline/",
        views.MyApplicationTimelineAPIView.as_view(),
        name="api-my-application-timeline",
    ),
    path("my/offers/", views.MyOfferListAPIView.as_view(), name="api-my-offer-list"),
    path("my/offers/<int:pk>/", views.MyOfferDetailAPIView.as_view(), name="api-my-offer-detail"),
    path(
        "my/offers/<int:pk>/<str:action>/",
        views.MyOfferActionAPIView.as_view(),
        name="api-my-offer-action",
    ),
    path(
        "employers/me/opportunities/<int:pk>/applicants/",
        views.EmployerApplicantListAPIView.as_view(),
        name="api-employer-applicant-list",
    ),
    path(
        "employers/me/opportunities/<int:pk>/applicants/<int:app_pk>/",
        views.EmployerApplicationDetailAPIView.as_view(),
        name="api-employer-application-detail",
    ),
    path(
        "employers/me/opportunities/<int:pk>/applicants/<int:app_pk>/action/<str:action>/",
        views.EmployerApplicationActionAPIView.as_view(),
        name="api-employer-application-action",
    ),
    path(
        "employers/me/opportunities/<int:pk>/applicants/<int:app_pk>/notes/",
        views.EmployerApplicationNoteCreateAPIView.as_view(),
        name="api-employer-application-note-create",
    ),
    path(
        "employers/me/opportunities/<int:pk>/applicants/<int:app_pk>/timeline/",
        views.EmployerApplicationTimelineAPIView.as_view(),
        name="api-employer-application-timeline",
    ),
    path(
        "employers/me/opportunities/<int:pk>/applicants/<int:app_pk>/offer/",
        views.EmployerOfferAPIView.as_view(),
        name="api-employer-application-offer",
    ),
    path(
        "employers/me/opportunities/<int:pk>/applicants/<int:app_pk>/offer/withdraw/",
        views.EmployerOfferWithdrawAPIView.as_view(),
        name="api-employer-application-offer-withdraw",
    ),
]

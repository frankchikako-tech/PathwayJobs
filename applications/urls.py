from django.urls import path

from . import web_views

urlpatterns = [
    # Student-facing.
    path("opportunities/<int:pk>/apply/", web_views.ApplyView.as_view(), name="opportunity-apply"),
    path("applications/", web_views.MyApplicationListView.as_view(), name="my-applications"),
    path(
        "applications/<int:pk>/",
        web_views.MyApplicationDetailView.as_view(),
        name="application-detail",
    ),
    path(
        "applications/<int:pk>/withdraw/",
        web_views.MyApplicationWithdrawView.as_view(),
        name="application-withdraw",
    ),
    path(
        "applications/<int:pk>/resume/",
        web_views.ApplicationResumeDownloadView.as_view(),
        name="application-resume",
    ),
    path(
        "applications/<int:pk>/offer/<int:offer_pk>/<str:action>/",
        web_views.MyOfferActionView.as_view(),
        name="my-offer-action",
    ),
    # Employer-facing (nested under the employer's own opportunity).
    path(
        "opportunities/<int:pk>/applicants/",
        web_views.EmployerApplicantListView.as_view(),
        name="opportunity-applicants",
    ),
    path(
        "opportunities/<int:pk>/applicants/<int:app_pk>/",
        web_views.EmployerApplicationDetailView.as_view(),
        name="application-candidate-detail",
    ),
    path(
        "opportunities/<int:pk>/applicants/<int:app_pk>/action/<str:action>/",
        web_views.EmployerApplicationActionView.as_view(),
        name="application-employer-action",
    ),
    path(
        "opportunities/<int:pk>/applicants/<int:app_pk>/notes/",
        web_views.EmployerApplicationNoteCreateView.as_view(),
        name="application-note-create",
    ),
    path(
        "opportunities/<int:pk>/applicants/<int:app_pk>/offer/",
        web_views.CreateOfferView.as_view(),
        name="application-offer-create",
    ),
    path(
        "opportunities/<int:pk>/applicants/<int:app_pk>/offer/withdraw/",
        web_views.WithdrawOfferView.as_view(),
        name="application-offer-withdraw",
    ),
]

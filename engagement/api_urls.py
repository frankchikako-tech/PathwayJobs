from django.urls import path

from . import views

urlpatterns = [
    # Employer — interests.
    path(
        "employers/me/interests/",
        views.EmployerInterestListAPIView.as_view(),
        name="api-employer-interest-list",
    ),
    path(
        "employers/me/candidates/<int:student_id>/interest/",
        views.ExpressInterestAPIView.as_view(),
        name="api-express-interest",
    ),
    path(
        "employers/me/interests/<int:pk>/<str:action>/",
        views.EmployerInterestActionAPIView.as_view(),
        name="api-employer-interest-action",
    ),
    # Employer — invitations.
    path(
        "employers/me/invitations/",
        views.EmployerInvitationListAPIView.as_view(),
        name="api-employer-invitation-list",
    ),
    path(
        "employers/me/opportunities/<int:pk>/invite/<int:student_id>/",
        views.CreateInvitationAPIView.as_view(),
        name="api-create-invitation",
    ),
    path(
        "employers/me/invitations/<int:pk>/<str:action>/",
        views.EmployerInvitationActionAPIView.as_view(),
        name="api-employer-invitation-action",
    ),
    # Student — interests.
    path(
        "students/me/interests/",
        views.StudentInterestListAPIView.as_view(),
        name="api-student-interest-list",
    ),
    path(
        "students/me/interests/<int:pk>/<str:action>/",
        views.StudentInterestActionAPIView.as_view(),
        name="api-student-interest-action",
    ),
    # Student — invitations.
    path(
        "students/me/invitations/",
        views.StudentInvitationListAPIView.as_view(),
        name="api-student-invitation-list",
    ),
    path(
        "students/me/invitations/<int:pk>/<str:action>/",
        views.StudentInvitationActionAPIView.as_view(),
        name="api-student-invitation-action",
    ),
]

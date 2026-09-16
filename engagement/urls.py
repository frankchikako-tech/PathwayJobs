from django.urls import path

from . import web_views

urlpatterns = [
    # Employer.
    path(
        "candidates/interests/",
        web_views.EmployerInterestListView.as_view(),
        name="engagement-interests",
    ),
    path(
        "candidates/interests/<int:pk>/<str:action>/",
        web_views.EmployerInterestActionView.as_view(),
        name="engagement-interest-action",
    ),
    path(
        "candidates/invitations/",
        web_views.EmployerInvitationListView.as_view(),
        name="engagement-invitations",
    ),
    path(
        "candidates/invitations/<int:pk>/<str:action>/",
        web_views.EmployerInvitationActionView.as_view(),
        name="engagement-invitation-action",
    ),
    path(
        "candidates/<str:username>/interest/",
        web_views.ExpressInterestView.as_view(),
        name="engagement-express-interest",
    ),
    path(
        "candidates/<str:username>/invite/",
        web_views.InviteCandidateView.as_view(),
        name="engagement-invite-candidate",
    ),
    # Student.
    path(
        "my-interest/", web_views.StudentInterestListView.as_view(), name="engagement-my-interests"
    ),
    path(
        "my-interest/<int:pk>/<str:action>/",
        web_views.StudentInterestActionView.as_view(),
        name="engagement-my-interest-action",
    ),
    path(
        "my-invitations/",
        web_views.StudentInvitationListView.as_view(),
        name="engagement-my-invitations",
    ),
    path(
        "my-invitations/<int:pk>/<str:action>/",
        web_views.StudentInvitationActionView.as_view(),
        name="engagement-my-invitation-action",
    ),
]

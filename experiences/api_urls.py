from django.urls import path

from . import views

urlpatterns = [
    # Employer.
    path(
        "employers/me/opportunities/<int:pk>/applicants/<int:app_pk>/accept-experience/",
        views.AcceptApplicantAPIView.as_view(),
        name="api-accept-experience-applicant",
    ),
    path(
        "employers/me/opportunities/<int:pk>/experience/tasks/",
        views.EmployerTaskListCreateAPIView.as_view(),
        name="api-experience-task-list",
    ),
    path(
        "employers/me/opportunities/<int:pk>/experience/tasks/<int:task_pk>/",
        views.EmployerTaskDetailAPIView.as_view(),
        name="api-experience-task-detail",
    ),
    path(
        "employers/me/opportunities/<int:pk>/experience/tasks/<int:task_pk>/move/",
        views.EmployerTaskMoveAPIView.as_view(),
        name="api-experience-task-move",
    ),
    path(
        "employers/me/opportunities/<int:pk>/experience/participants/",
        views.EmployerParticipantListAPIView.as_view(),
        name="api-experience-participant-list",
    ),
    path(
        "employers/me/opportunities/<int:pk>/experience/participants/<int:participation_pk>/",
        views.EmployerParticipationDetailAPIView.as_view(),
        name="api-experience-participation-detail",
    ),
    path(
        "employers/me/opportunities/<int:pk>/experience/participants/<int:participation_pk>/"
        "action/<str:action>/",
        views.EmployerParticipationActionAPIView.as_view(),
        name="api-experience-participation-action",
    ),
    path(
        "employers/me/opportunities/<int:pk>/experience/participants/<int:participation_pk>/"
        "submissions/<int:submission_pk>/review/",
        views.ReviewSubmissionAPIView.as_view(),
        name="api-experience-submission-review",
    ),
    # Student.
    path("experiences/", views.MyExperienceListAPIView.as_view(), name="api-my-experience-list"),
    path(
        "experiences/<int:participation_pk>/",
        views.MyExperienceDetailAPIView.as_view(),
        name="api-my-experience-detail",
    ),
    path(
        "experiences/<int:participation_pk>/withdraw/",
        views.MyExperienceWithdrawAPIView.as_view(),
        name="api-my-experience-withdraw",
    ),
    path(
        "experiences/<int:participation_pk>/tasks/<int:task_pk>/draft/",
        views.TaskDraftAPIView.as_view(),
        name="api-experience-task-draft",
    ),
    path(
        "experiences/<int:participation_pk>/tasks/<int:task_pk>/submit/",
        views.TaskSubmitAPIView.as_view(),
        name="api-experience-task-submit",
    ),
]

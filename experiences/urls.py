from django.urls import path

from . import web_views

urlpatterns = [
    # Employer management, nested under their own opportunity — same
    # pattern as opportunities/ and assessments/urls.py.
    path(
        "opportunities/<int:pk>/experience/",
        web_views.ExperienceManageView.as_view(),
        name="experience-manage",
    ),
    path(
        "opportunities/<int:pk>/experience/tasks/add/",
        web_views.TaskCreateView.as_view(),
        name="experience-task-add",
    ),
    path(
        "opportunities/<int:pk>/experience/tasks/<int:task_pk>/edit/",
        web_views.TaskEditView.as_view(),
        name="experience-task-edit",
    ),
    path(
        "opportunities/<int:pk>/experience/tasks/<int:task_pk>/delete/",
        web_views.TaskDeleteView.as_view(),
        name="experience-task-delete",
    ),
    path(
        "opportunities/<int:pk>/experience/tasks/<int:task_pk>/move/<str:direction>/",
        web_views.TaskMoveView.as_view(),
        name="experience-task-move",
    ),
    # Accepting an applicant — reached from the existing applications app's
    # applicant list/detail pages, not a new applicant-browsing page.
    path(
        "opportunities/<int:pk>/applicants/<int:app_pk>/accept-experience/",
        web_views.AcceptApplicantView.as_view(),
        name="application-accept-experience",
    ),
    path(
        "opportunities/<int:pk>/experience/participants/<int:participation_pk>/",
        web_views.ParticipationDetailView.as_view(),
        name="experience-participation-detail",
    ),
    path(
        "opportunities/<int:pk>/experience/participants/<int:participation_pk>/action/<str:action>/",
        web_views.ParticipationActionView.as_view(),
        name="experience-participation-action",
    ),
    path(
        "opportunities/<int:pk>/experience/participants/<int:participation_pk>/submissions/"
        "<int:submission_pk>/review/",
        web_views.SubmissionReviewView.as_view(),
        name="experience-submission-review",
    ),
    path(
        "opportunities/<int:pk>/experience/participants/<int:participation_pk>/verify/",
        web_views.ParticipationVerifyView.as_view(),
        name="experience-participation-verify",
    ),
    path(
        "opportunities/<int:pk>/experience/participants/<int:participation_pk>/submissions/"
        "<int:submission_pk>/verify/",
        web_views.SubmissionVerifyView.as_view(),
        name="experience-submission-verify",
    ),
    path(
        "opportunities/<int:pk>/experience/participants/<int:participation_pk>/evaluation/",
        web_views.EvaluationView.as_view(),
        name="experience-evaluation",
    ),
    path(
        "opportunities/<int:pk>/experience/participants/<int:participation_pk>/evaluation/submit/",
        web_views.EvaluationSubmitView.as_view(),
        name="experience-evaluation-submit",
    ),
    # Student-facing.
    path("experiences/", web_views.MyExperienceListView.as_view(), name="my-experiences"),
    path(
        "experiences/<int:participation_pk>/",
        web_views.MyExperienceDetailView.as_view(),
        name="my-experience-detail",
    ),
    path(
        "experiences/<int:participation_pk>/withdraw/",
        web_views.MyExperienceWithdrawView.as_view(),
        name="my-experience-withdraw",
    ),
    path(
        "experiences/<int:participation_pk>/tasks/<int:task_pk>/",
        web_views.TaskSubmitView.as_view(),
        name="experience-task-submit",
    ),
    path(
        "experiences/<int:participation_pk>/evaluation/",
        web_views.MyEvaluationView.as_view(),
        name="my-experience-evaluation",
    ),
]

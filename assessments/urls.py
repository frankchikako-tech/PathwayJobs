from django.urls import path

from . import web_views

urlpatterns = [
    # Employer management (session-authenticated, ownership-scoped, nested
    # under the employer's own opportunity — same pattern as opportunities/
    # and applications/urls.py).
    path(
        "opportunities/<int:pk>/assessment/",
        web_views.AssessmentManageView.as_view(),
        name="assessment-manage",
    ),
    path(
        "opportunities/<int:pk>/assessment/edit/",
        web_views.AssessmentFormView.as_view(),
        name="assessment-form",
    ),
    path(
        "opportunities/<int:pk>/assessment/action/<str:action>/",
        web_views.AssessmentActionView.as_view(),
        name="assessment-action",
    ),
    path(
        "opportunities/<int:pk>/assessment/questions/add/",
        web_views.AssessmentQuestionCreateView.as_view(),
        name="assessment-question-add",
    ),
    path(
        "opportunities/<int:pk>/assessment/questions/<int:q_pk>/edit/",
        web_views.AssessmentQuestionEditView.as_view(),
        name="assessment-question-edit",
    ),
    path(
        "opportunities/<int:pk>/assessment/questions/<int:q_pk>/delete/",
        web_views.AssessmentQuestionDeleteView.as_view(),
        name="assessment-question-delete",
    ),
    path(
        "opportunities/<int:pk>/assessment/questions/<int:q_pk>/move/<str:direction>/",
        web_views.AssessmentQuestionMoveView.as_view(),
        name="assessment-question-move",
    ),
    path(
        "opportunities/<int:pk>/applicants/<int:app_pk>/assessment/",
        web_views.EmployerAssessmentResultView.as_view(),
        name="application-assessment-result",
    ),
    path(
        "opportunities/<int:pk>/applicants/<int:app_pk>/assessment/responses/<int:resp_pk>/review/",
        web_views.EmployerAssessmentReviewView.as_view(),
        name="application-assessment-review",
    ),
    # Student-facing — a different sub-path (assessment/attempt/...) from
    # the employer-management routes above, deliberately, so both roles
    # can be nested under the same /opportunities/<pk>/assessment/ prefix
    # without colliding.
    path(
        "opportunities/<int:pk>/assessment/attempt/",
        web_views.StudentAssessmentView.as_view(),
        name="assessment-detail",
    ),
    path(
        "opportunities/<int:pk>/assessment/attempt/start/",
        web_views.StudentAssessmentStartView.as_view(),
        name="assessment-start",
    ),
    path(
        "opportunities/<int:pk>/assessment/attempt/take/",
        web_views.StudentAssessmentTakeView.as_view(),
        name="assessment-take",
    ),
]

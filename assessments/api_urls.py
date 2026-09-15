from django.urls import path

from . import views

urlpatterns = [
    # Employer management.
    path(
        "employers/me/opportunities/<int:pk>/assessment/",
        views.AssessmentDetailAPIView.as_view(),
        name="api-my-assessment-detail",
    ),
    path(
        "employers/me/opportunities/<int:pk>/assessment/action/<str:action>/",
        views.AssessmentActionAPIView.as_view(),
        name="api-my-assessment-action",
    ),
    path(
        "employers/me/opportunities/<int:pk>/assessment/questions/",
        views.AssessmentQuestionListCreateAPIView.as_view(),
        name="api-my-assessment-question-list",
    ),
    path(
        "employers/me/opportunities/<int:pk>/assessment/questions/<int:q_pk>/",
        views.AssessmentQuestionDetailAPIView.as_view(),
        name="api-my-assessment-question-detail",
    ),
    path(
        "employers/me/opportunities/<int:pk>/assessment/questions/<int:q_pk>/move/",
        views.AssessmentQuestionMoveAPIView.as_view(),
        name="api-my-assessment-question-move",
    ),
    path(
        "employers/me/opportunities/<int:pk>/applicants/<int:app_pk>/assessment/",
        views.EmployerAssessmentResultAPIView.as_view(),
        name="api-employer-application-assessment",
    ),
    path(
        "employers/me/opportunities/<int:pk>/applicants/<int:app_pk>/assessment/responses/"
        "<int:resp_pk>/review/",
        views.ReviewResponseAPIView.as_view(),
        name="api-employer-assessment-response-review",
    ),
    # Student-facing.
    path(
        "opportunities/<int:pk>/assessment/",
        views.OpportunityAssessmentAPIView.as_view(),
        name="api-opportunity-assessment",
    ),
    path(
        "opportunities/<int:pk>/assessment/start/",
        views.StartAssessmentAPIView.as_view(),
        name="api-opportunity-assessment-start",
    ),
    path(
        "opportunities/<int:pk>/assessment/submit/",
        views.SubmitAssessmentAPIView.as_view(),
        name="api-opportunity-assessment-submit",
    ),
]

from django.urls import path

from . import views

urlpatterns = [
    # Generic conversation/message endpoints.
    path(
        "messages/conversations/",
        views.ConversationListAPIView.as_view(),
        name="api-conversation-list",
    ),
    path(
        "messages/conversations/<int:pk>/",
        views.ConversationDetailAPIView.as_view(),
        name="api-conversation-detail",
    ),
    path(
        "messages/conversations/<int:pk>/messages/",
        views.ConversationMessageListCreateAPIView.as_view(),
        name="api-conversation-messages",
    ),
    path(
        "messages/conversations/<int:pk>/read/",
        views.ConversationMarkReadAPIView.as_view(),
        name="api-conversation-read",
    ),
    # Contextual "open or create" endpoints — never a general
    # conversation-creation endpoint, see views.py.
    path(
        "my/applications/<int:pk>/conversation/",
        views.MyApplicationConversationAPIView.as_view(),
        name="api-my-application-conversation",
    ),
    path(
        "employers/me/opportunities/<int:pk>/applicants/<int:app_pk>/conversation/",
        views.EmployerApplicationConversationAPIView.as_view(),
        name="api-employer-application-conversation",
    ),
    path(
        "experiences/<int:participation_pk>/conversation/",
        views.MyExperienceConversationAPIView.as_view(),
        name="api-my-experience-conversation",
    ),
    path(
        "employers/me/opportunities/<int:pk>/experience/participants/<int:participation_pk>/"
        "conversation/",
        views.EmployerExperienceConversationAPIView.as_view(),
        name="api-employer-experience-conversation",
    ),
]

from django.urls import path

from . import web_views

urlpatterns = [
    path("messages/", web_views.ConversationListView.as_view(), name="conversation-list"),
    path(
        "messages/<int:pk>/",
        web_views.ConversationDetailView.as_view(),
        name="conversation-detail",
    ),
    path("messages/<int:pk>/send/", web_views.SendMessageView.as_view(), name="conversation-send"),
    # Student-facing "open conversation" buttons.
    path(
        "applications/<int:pk>/message/",
        web_views.OpenApplicationConversationView.as_view(),
        name="application-message",
    ),
    path(
        "experiences/<int:participation_pk>/message/",
        web_views.OpenExperienceConversationView.as_view(),
        name="experience-message",
    ),
    # Employer-facing "open conversation" buttons.
    path(
        "opportunities/<int:pk>/applicants/<int:app_pk>/message/",
        web_views.EmployerOpenApplicationConversationView.as_view(),
        name="application-employer-message",
    ),
    path(
        "opportunities/<int:pk>/experience/participants/<int:participation_pk>/message/",
        web_views.EmployerOpenExperienceConversationView.as_view(),
        name="experience-employer-message",
    ),
]

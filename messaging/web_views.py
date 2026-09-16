"""Server-rendered messaging UI — one shared conversation list/detail
page for both roles (`LoginRequiredMixin` alone, not `RoleRequiredMixin`,
the same "one URL for every viewer" shape `notifications/web_views.py`
already established), plus four small POST-only "open this context's
conversation" buttons integrated into the existing application/
experience pages."""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View

from accounts.models import User
from applications.models import Application
from core.mixins import RoleRequiredMixin
from employers.web_views import EmployerRoleRequiredMixin
from experiences.models import ExperienceParticipation
from opportunities.models import Opportunity

from . import services
from .display import context_label, other_participant_display
from .queries import conversation_queryset_for_user, conversations_for, messages_for_conversation

CONVERSATION_PAGE_SIZE = 20
MESSAGE_PAGE_SIZE = 30


class StudentRoleRequiredMixin(RoleRequiredMixin):
    required_role = User.Role.STUDENT


class ConversationListView(LoginRequiredMixin, View):
    def get(self, request):
        queryset = conversations_for(request.user)
        paginator = Paginator(queryset, CONVERSATION_PAGE_SIZE)
        page_obj = paginator.get_page(request.GET.get("page"))
        # Attached here, not computed in the template, since both helpers
        # need the viewer (`request.user`) — a template can't call a
        # method that takes an argument, so each row's display values are
        # resolved once, in Python, before rendering.
        for conversation in page_obj.object_list:
            conversation.other_participant_display = other_participant_display(
                conversation, request.user
            )
            conversation.context_label_display = context_label(conversation)
        return render(request, "messaging/conversation_list.html", {"page_obj": page_obj})


class ConversationDetailView(LoginRequiredMixin, View):
    """Opening this page marks the conversation read — the same
    "viewing it is the read action" precedent
    `notifications.web_views.NotificationOpenView` already established,
    just without the redirect (there's nowhere else to send the user;
    this page *is* the destination)."""

    def get(self, request, pk):
        conversation = get_object_or_404(conversation_queryset_for_user(request.user), pk=pk)
        message_queryset = messages_for_conversation(conversation)
        paginator = Paginator(message_queryset, MESSAGE_PAGE_SIZE)
        page_obj = paginator.get_page(request.GET.get("page"))
        chronological_messages = list(reversed(page_obj.object_list))
        services.mark_conversation_read(conversation, request.user)
        return render(
            request,
            "messaging/conversation_detail.html",
            {
                "conversation": conversation,
                "other_participant_display": other_participant_display(conversation, request.user),
                "context_label_display": context_label(conversation),
                "page_obj": page_obj,
                "chronological_messages": chronological_messages,
                "can_send_messages": services.can_send_new_messages(conversation),
            },
        )


class SendMessageView(LoginRequiredMixin, View):
    def post(self, request, pk):
        conversation = get_object_or_404(conversation_queryset_for_user(request.user), pk=pk)
        body = request.POST.get("body", "")
        try:
            services.send_message(conversation, sender=request.user, body=body)
        except services.MessageValidationError as exc:
            messages.error(request, str(exc))
        except services.MessageNotAllowedError as exc:
            messages.error(request, str(exc))
        except services.RateLimitExceededError as exc:
            messages.error(request, str(exc))
        return redirect("conversation-detail", pk=pk)


# --- "Open this context's conversation" buttons, integrated into the
# existing application/experience pages (Sections 34/35). Each resolves
# its context object through an already-owned queryset, exactly like
# every other action on those same pages, before handing off to
# services.py. ---


class OpenApplicationConversationView(StudentRoleRequiredMixin, View):
    def post(self, request, pk):
        application = get_object_or_404(Application, pk=pk, student=request.user)
        conversation = services.get_or_create_application_conversation(request.user, application)
        return redirect("conversation-detail", pk=conversation.pk)


class EmployerOpenApplicationConversationView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, app_pk):
        employer = getattr(request.user, "employer_profile", None)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        conversation = services.get_or_create_application_conversation(request.user, application)
        return redirect("conversation-detail", pk=conversation.pk)


class OpenExperienceConversationView(StudentRoleRequiredMixin, View):
    def post(self, request, participation_pk):
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, student=request.user
        )
        conversation = services.get_or_create_experience_conversation(request.user, participation)
        return redirect("conversation-detail", pk=conversation.pk)


class EmployerOpenExperienceConversationView(EmployerRoleRequiredMixin, View):
    def post(self, request, pk, participation_pk):
        employer = getattr(request.user, "employer_profile", None)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, opportunity=opportunity
        )
        conversation = services.get_or_create_experience_conversation(request.user, participation)
        return redirect("conversation-detail", pk=conversation.pk)

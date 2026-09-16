"""Thin API views — every authorization decision is either "ownership is
the queryset" (conversation/message access, via queries.py) or delegated
to services.py (opening a conversation, sending a message). No view here
re-implements a check services.py already makes."""

from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from applications.models import Application
from core.permissions import IsEmployerRole, IsStudentRole
from experiences.models import ExperienceParticipation
from opportunities.models import Opportunity

from . import services
from .pagination import ConversationPagination, MessagePagination
from .queries import conversation_queryset_for_user, conversations_for, messages_for_conversation
from .serializers import ConversationSerializer, MessageCreateSerializer, MessageSerializer


class ConversationListAPIView(generics.ListAPIView):
    """GET /api/messages/conversations/ — the caller's own conversations
    only, whichever side of the relationship they're on (ownership is
    the queryset, same as every other "my own stuff" endpoint)."""

    serializer_class = ConversationSerializer
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = ConversationPagination

    def get_queryset(self):
        return conversations_for(self.request.user)


class ConversationDetailAPIView(generics.RetrieveAPIView):
    """GET /api/messages/conversations/<pk>/ — metadata only (context,
    other participant, unread count, whether new messages are currently
    allowed); never the message list itself, see
    ConversationMessageListCreateAPIView for that."""

    serializer_class = ConversationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return conversation_queryset_for_user(self.request.user)


class ConversationMessageListCreateAPIView(APIView):
    """GET paginated messages (newest page first, see MessagePagination) /
    POST a new one. `<pk>` is resolved through the caller's own
    conversations — another user's conversation id 404s here, never
    403, the same "don't confirm existence" convention this codebase
    uses everywhere."""

    permission_classes = [permissions.IsAuthenticated]

    def _get_conversation(self, request, pk):
        return get_object_or_404(conversation_queryset_for_user(request.user), pk=pk)

    def get(self, request, pk):
        conversation = self._get_conversation(request, pk)
        queryset = messages_for_conversation(conversation)
        paginator = MessagePagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = MessageSerializer(page, many=True, context={"request": request})
        return paginator.get_paginated_response(serializer.data)

    def post(self, request, pk):
        conversation = self._get_conversation(request, pk)
        input_serializer = MessageCreateSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            message = services.send_message(
                conversation, sender=request.user, body=input_serializer.validated_data["body"]
            )
        except services.MessageValidationError as exc:
            return Response({"body": [str(exc)]}, status=status.HTTP_400_BAD_REQUEST)
        except services.MessageNotAllowedError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except services.RateLimitExceededError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        return Response(
            MessageSerializer(message, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class ConversationMarkReadAPIView(APIView):
    """POST /api/messages/conversations/<pk>/read/ — explicit read-state
    action, never an automatic side effect of a GET on the API (the web
    detail page does mark-on-open; see web_views.py)."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        conversation = get_object_or_404(conversation_queryset_for_user(request.user), pk=pk)
        services.mark_conversation_read(conversation, request.user)
        # `mark_conversation_read` mutated the read-marker on this same
        # in-memory instance and cleared its cached `unread_count`
        # annotation is irrelevant here — `ConversationSerializer`
        # recomputes `unread_count` from the (now updated) read marker
        # via `queries.unread_count_for`, never from a stale annotation.
        return Response(ConversationSerializer(conversation, context={"request": request}).data)


# --- Contextual "open or create" endpoints — never an arbitrary
# conversation-creation endpoint (Section 11); each one resolves its
# context object through an already-owned queryset first, exactly like
# every other "my own opportunity's application" endpoint in this
# codebase, before services.py performs its own independent check. ---


class MyApplicationConversationAPIView(APIView):
    """POST /api/my/applications/<pk>/conversation/ — student-only."""

    permission_classes = [IsStudentRole]

    def post(self, request, pk):
        application = get_object_or_404(Application, pk=pk, student=request.user)
        conversation = services.get_or_create_application_conversation(request.user, application)
        return Response(ConversationSerializer(conversation, context={"request": request}).data)


class EmployerApplicationConversationAPIView(APIView):
    """POST /api/employers/me/opportunities/<pk>/applicants/<app_pk>/conversation/"""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, app_pk):
        employer = getattr(request.user, "employer_profile", None)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        conversation = services.get_or_create_application_conversation(request.user, application)
        return Response(ConversationSerializer(conversation, context={"request": request}).data)


class MyExperienceConversationAPIView(APIView):
    """POST /api/experiences/<participation_pk>/conversation/ — student-only."""

    permission_classes = [IsStudentRole]

    def post(self, request, participation_pk):
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, student=request.user
        )
        conversation = services.get_or_create_experience_conversation(request.user, participation)
        return Response(ConversationSerializer(conversation, context={"request": request}).data)


class EmployerExperienceConversationAPIView(APIView):
    """POST /api/employers/me/opportunities/<pk>/experience/participants/
    <participation_pk>/conversation/"""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, participation_pk):
        employer = getattr(request.user, "employer_profile", None)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        participation = get_object_or_404(
            ExperienceParticipation, pk=participation_pk, opportunity=opportunity
        )
        conversation = services.get_or_create_experience_conversation(request.user, participation)
        return Response(ConversationSerializer(conversation, context={"request": request}).data)

from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.permissions import IsEmployerRole

from .models import Opportunity
from .queries import filter_opportunities, order_opportunities, published_queryset
from .serializers import OpportunitySerializer, PublicOpportunitySerializer
from .services import (
    ACTION_TARGET_STATUS,
    EmployerNotEligibleError,
    InvalidTransitionError,
    NotPublishableError,
    transition_opportunity_status,
)


class PublicOpportunityListAPIView(generics.ListAPIView):
    """Public discovery API — mirrors the web listing's search/filter/sort,
    via the same opportunities/queries.py helpers, and is never backed by
    anything but a status=PUBLISHED queryset."""

    serializer_class = PublicOpportunitySerializer
    permission_classes = [permissions.AllowAny]

    def get_queryset(self):
        queryset = filter_opportunities(published_queryset(), self.request.query_params)
        queryset, _ = order_opportunities(queryset, self.request.query_params.get("sort", "recent"))
        return queryset


class PublicOpportunityDetailAPIView(generics.RetrieveAPIView):
    """queryset is status=PUBLISHED only — a draft/paused/closed/archived
    opportunity's ID returns 404 here regardless of who's asking, same as
    the public web detail view."""

    serializer_class = PublicOpportunitySerializer
    permission_classes = [permissions.AllowAny]
    queryset = published_queryset()


class MyOpportunityListCreateAPIView(generics.ListCreateAPIView):
    """The authenticated employer's own opportunities, every status. Never
    accepts an employer/company ID from the client — always derived from
    request.user.employer_profile."""

    serializer_class = OpportunitySerializer
    permission_classes = [IsEmployerRole]

    def get_queryset(self):
        employer = getattr(self.request.user, "employer_profile", None)
        if employer is None:
            return Opportunity.objects.none()
        return employer.opportunities.all()

    def perform_create(self, serializer):
        employer = getattr(self.request.user, "employer_profile", None)
        if employer is None:
            raise ValidationError("Create a company profile before posting opportunities.")
        serializer.save(employer=employer)


class MyOpportunityDetailAPIView(generics.RetrieveUpdateAPIView):
    """get_queryset is scoped to the caller's own employer, so fetching by
    pk for another employer's opportunity 404s — there is no separate
    permission check bolted on afterward, ownership IS the queryset."""

    serializer_class = OpportunitySerializer
    permission_classes = [IsEmployerRole]

    def get_queryset(self):
        employer = getattr(self.request.user, "employer_profile", None)
        if employer is None:
            return Opportunity.objects.none()
        return employer.opportunities.all()


class OpportunityActionAPIView(APIView):
    """POST /api/employers/me/opportunities/<pk>/<action>/ — publish, pause,
    reopen, close, archive. Same ACTION_TARGET_STATUS map and the same
    transition_opportunity_status service as the web action view."""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, action):
        employer = getattr(request.user, "employer_profile", None)
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)

        target_status = ACTION_TARGET_STATUS.get(action)
        if target_status is None:
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            transition_opportunity_status(opportunity, target_status, actor=request.user)
        except NotPublishableError as exc:
            return Response(
                {"detail": "Cannot publish yet.", "missing_fields": exc.missing_fields},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except EmployerNotEligibleError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(OpportunitySerializer(opportunity).data)

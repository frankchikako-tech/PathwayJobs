"""Staff-thin API views — every rule lives in engagement/services.py;
these views only resolve ownership (never trust a client-supplied
employer/student/opportunity id as authoritative) and translate service
exceptions into HTTP responses."""

from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from core.permissions import IsEmployerRole, IsStudentRole
from opportunities.models import Opportunity

from . import queries, services
from .models import CandidateInterest, OpportunityInvitation
from .pagination import EngagementPagination
from .serializers import CandidateInterestSerializer, OpportunityInvitationSerializer


def _caller_employer(request):
    return getattr(request.user, "employer_profile", None)


# --- Employer: interests ---


class EmployerInterestListAPIView(generics.ListAPIView):
    serializer_class = CandidateInterestSerializer
    permission_classes = [IsEmployerRole]
    pagination_class = EngagementPagination

    def get_queryset(self):
        employer = _caller_employer(self.request)
        return queries.employer_interest_queue(
            employer, status=self.request.query_params.get("status")
        )


class ExpressInterestAPIView(APIView):
    """POST /api/employers/me/candidates/<student_id>/interest/"""

    permission_classes = [IsEmployerRole]

    def post(self, request, student_id):
        employer = _caller_employer(request)
        if employer is None:
            return Response(
                {"detail": "Create a company profile first."}, status=status.HTTP_400_BAD_REQUEST
            )
        student = get_object_or_404(User, pk=student_id, role=User.Role.STUDENT)
        try:
            interest = services.express_interest(
                employer, student, message=request.data.get("message", "")
            )
        except services.EngagementError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(CandidateInterestSerializer(interest).data, status=status.HTTP_201_CREATED)


class EmployerInterestActionAPIView(APIView):
    """POST /api/employers/me/interests/<pk>/<action>/ — action is
    `withdraw`."""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, action):
        employer = _caller_employer(request)
        interest = get_object_or_404(CandidateInterest, pk=pk, employer=employer)
        if action != "withdraw":
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            services.withdraw_interest(interest, actor=request.user)
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(CandidateInterestSerializer(interest).data)


# --- Employer: invitations ---


class EmployerInvitationListAPIView(generics.ListAPIView):
    serializer_class = OpportunityInvitationSerializer
    permission_classes = [IsEmployerRole]
    pagination_class = EngagementPagination

    def get_queryset(self):
        employer = _caller_employer(self.request)
        return queries.employer_invitation_queue(
            employer, status=self.request.query_params.get("status")
        )


class CreateInvitationAPIView(APIView):
    """POST /api/employers/me/opportunities/<pk>/invite/<student_id>/"""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, student_id):
        employer = _caller_employer(request)
        if employer is None:
            return Response(
                {"detail": "Create a company profile first."}, status=status.HTTP_400_BAD_REQUEST
            )
        opportunity = get_object_or_404(Opportunity, pk=pk, employer=employer)
        student = get_object_or_404(User, pk=student_id, role=User.Role.STUDENT)
        try:
            invitation = services.create_invitation(
                employer, opportunity, student, message=request.data.get("message", "")
            )
        except services.EngagementError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            OpportunityInvitationSerializer(invitation).data, status=status.HTTP_201_CREATED
        )


class EmployerInvitationActionAPIView(APIView):
    """POST /api/employers/me/invitations/<pk>/<action>/ — action is
    `withdraw`."""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, action):
        employer = _caller_employer(request)
        invitation = get_object_or_404(OpportunityInvitation, pk=pk, opportunity__employer=employer)
        if action != "withdraw":
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            services.withdraw_invitation(invitation, actor=request.user)
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(OpportunityInvitationSerializer(invitation).data)


# --- Student: interests ---


class StudentInterestListAPIView(generics.ListAPIView):
    serializer_class = CandidateInterestSerializer
    permission_classes = [IsStudentRole]
    pagination_class = EngagementPagination

    def get_queryset(self):
        return queries.student_interest_queue(
            self.request.user, status=self.request.query_params.get("status")
        )


class StudentInterestActionAPIView(APIView):
    """POST /api/students/me/interests/<pk>/<action>/ — action is
    `accept` or `decline`."""

    permission_classes = [IsStudentRole]

    def post(self, request, pk, action):
        interest = get_object_or_404(CandidateInterest, pk=pk, student=request.user)
        if action not in ("accept", "decline"):
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            services.respond_to_interest(interest, actor=request.user, accept=action == "accept")
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(CandidateInterestSerializer(interest).data)


# --- Student: invitations ---


class StudentInvitationListAPIView(generics.ListAPIView):
    serializer_class = OpportunityInvitationSerializer
    permission_classes = [IsStudentRole]
    pagination_class = EngagementPagination

    def get_queryset(self):
        return queries.student_invitation_queue(
            self.request.user, status=self.request.query_params.get("status")
        )


class StudentInvitationActionAPIView(APIView):
    """POST /api/students/me/invitations/<pk>/<action>/ — action is
    `accept` or `decline`."""

    permission_classes = [IsStudentRole]

    def post(self, request, pk, action):
        invitation = get_object_or_404(OpportunityInvitation, pk=pk, student=request.user)
        if action not in ("accept", "decline"):
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            services.respond_to_invitation(
                invitation, actor=request.user, accept=action == "accept"
            )
        except services.InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(OpportunityInvitationSerializer(invitation).data)

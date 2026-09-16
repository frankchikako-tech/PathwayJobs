"""Staff-thin API views — CRUD delegates entirely to services.py, which
owns validation/limits/versioning; these views only resolve ownership
(never a client-supplied employer/student id) and translate service
exceptions into HTTP responses."""

from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from core.permissions import IsEmployerRole, IsStudentRole

from . import services
from .models import EmployerTalentSearch, StudentOpportunitySearch
from .pagination import SavedSearchPagination
from .serializers import (
    EmployerTalentSearchSerializer,
    SavedSearchWriteSerializer,
    StudentOpportunitySearchSerializer,
)


def _caller_employer(request):
    return getattr(request.user, "employer_profile", None)


class EmployerTalentSearchListCreateAPIView(generics.ListAPIView):
    serializer_class = EmployerTalentSearchSerializer
    permission_classes = [IsEmployerRole]
    pagination_class = SavedSearchPagination

    def get_queryset(self):
        employer = _caller_employer(self.request)
        return EmployerTalentSearch.objects.filter(employer=employer)

    def post(self, request):
        employer = _caller_employer(request)
        if employer is None:
            return Response(
                {"detail": "Create a company profile first."}, status=status.HTTP_400_BAD_REQUEST
            )
        input_serializer = SavedSearchWriteSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            search = services.create_talent_search(
                employer,
                input_serializer.validated_data["name"],
                input_serializer.validated_data.get("criteria", {}),
            )
        except services.TooManySavedSearchesError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(EmployerTalentSearchSerializer(search).data, status=status.HTTP_201_CREATED)


class EmployerTalentSearchDetailAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def _get_search(self, request, pk):
        employer = _caller_employer(request)
        return get_object_or_404(EmployerTalentSearch, pk=pk, employer=employer)

    def get(self, request, pk):
        return Response(EmployerTalentSearchSerializer(self._get_search(request, pk)).data)

    def patch(self, request, pk):
        search = self._get_search(request, pk)
        input_serializer = SavedSearchWriteSerializer(data=request.data, partial=True)
        input_serializer.is_valid(raise_exception=True)
        search = services.update_talent_search(
            search,
            name=input_serializer.validated_data.get("name"),
            raw_criteria=input_serializer.validated_data.get("criteria"),
        )
        return Response(EmployerTalentSearchSerializer(search).data)

    def delete(self, request, pk):
        services.delete_talent_search(self._get_search(request, pk))
        return Response(status=status.HTTP_204_NO_CONTENT)


class EmployerTalentSearchActionAPIView(APIView):
    """POST /api/employers/me/talent-searches/<pk>/<action>/ — action is
    `activate` or `deactivate`."""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, action):
        employer = _caller_employer(request)
        search = get_object_or_404(EmployerTalentSearch, pk=pk, employer=employer)
        if action not in ("activate", "deactivate"):
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        search = services.set_active(search, action == "activate")
        return Response(EmployerTalentSearchSerializer(search).data)


# --- Student ---


class StudentOpportunitySearchListCreateAPIView(generics.ListAPIView):
    serializer_class = StudentOpportunitySearchSerializer
    permission_classes = [IsStudentRole]
    pagination_class = SavedSearchPagination

    def get_queryset(self):
        return StudentOpportunitySearch.objects.filter(student=self.request.user)

    def post(self, request):
        input_serializer = SavedSearchWriteSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        try:
            search = services.create_opportunity_search(
                request.user,
                input_serializer.validated_data["name"],
                input_serializer.validated_data.get("criteria", {}),
            )
        except services.TooManySavedSearchesError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            StudentOpportunitySearchSerializer(search).data, status=status.HTTP_201_CREATED
        )


class StudentOpportunitySearchDetailAPIView(APIView):
    permission_classes = [IsStudentRole]

    def _get_search(self, request, pk):
        return get_object_or_404(StudentOpportunitySearch, pk=pk, student=request.user)

    def get(self, request, pk):
        return Response(StudentOpportunitySearchSerializer(self._get_search(request, pk)).data)

    def patch(self, request, pk):
        search = self._get_search(request, pk)
        input_serializer = SavedSearchWriteSerializer(data=request.data, partial=True)
        input_serializer.is_valid(raise_exception=True)
        search = services.update_opportunity_search(
            search,
            name=input_serializer.validated_data.get("name"),
            raw_criteria=input_serializer.validated_data.get("criteria"),
        )
        return Response(StudentOpportunitySearchSerializer(search).data)

    def delete(self, request, pk):
        services.delete_opportunity_search(self._get_search(request, pk))
        return Response(status=status.HTTP_204_NO_CONTENT)


class StudentOpportunitySearchActionAPIView(APIView):
    """POST /api/students/me/opportunity-searches/<pk>/<action>/ — action
    is `activate` or `deactivate`."""

    permission_classes = [IsStudentRole]

    def post(self, request, pk, action):
        search = get_object_or_404(StudentOpportunitySearch, pk=pk, student=request.user)
        if action not in ("activate", "deactivate"):
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        search = services.set_active(search, action == "activate")
        return Response(StudentOpportunitySearchSerializer(search).data)

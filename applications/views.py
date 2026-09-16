from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.permissions import IsEmployerRole, IsStudentRole
from opportunities.models import Opportunity

from .forms import ApplicationNoteForm
from .models import Application
from .serializers import (
    ApplicationCreateSerializer,
    EmployerApplicationSerializer,
    StudentApplicationSerializer,
)
from .services import (
    EMPLOYER_ACTION_TARGET_STATUS,
    AlreadyAppliedError,
    InvalidTransitionError,
    NotEligibleToApplyError,
    create_application,
    transition_application_status,
)


class ApplyAPIView(APIView):
    """POST /api/opportunities/<pk>/apply/ — student-only. Same eligibility
    checks as the web view, via the same create_application service."""

    permission_classes = [IsStudentRole]

    def post(self, request, pk):
        opportunity = get_object_or_404(
            Opportunity, pk=pk, status=Opportunity.Status.PUBLISHED, is_disabled_by_staff=False
        )
        serializer = ApplicationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            application = create_application(
                opportunity=opportunity,
                student=request.user,
                cover_letter=serializer.validated_data["cover_letter"],
                resume=serializer.validated_data.get("resume"),
            )
        except NotEligibleToApplyError as exc:
            raise ValidationError({"detail": exc.reasons}) from exc
        except AlreadyAppliedError as exc:
            raise ValidationError({"detail": [str(exc)]}) from exc
        return Response(
            StudentApplicationSerializer(application, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class MyApplicationListAPIView(generics.ListAPIView):
    serializer_class = StudentApplicationSerializer
    permission_classes = [IsStudentRole]

    def get_queryset(self):
        return Application.objects.filter(student=self.request.user).select_related(
            "opportunity", "opportunity__employer"
        )


class MyApplicationDetailAPIView(generics.RetrieveAPIView):
    """get_queryset scoped to the caller's own applications — another
    student's application ID 404s here, same ownership-as-queryset pattern
    used throughout employers/ and opportunities/."""

    serializer_class = StudentApplicationSerializer
    permission_classes = [IsStudentRole]

    def get_queryset(self):
        return Application.objects.filter(student=self.request.user).select_related(
            "opportunity", "opportunity__employer"
        )


class MyApplicationWithdrawAPIView(APIView):
    permission_classes = [IsStudentRole]

    def post(self, request, pk):
        application = get_object_or_404(Application, pk=pk, student=request.user)
        try:
            transition_application_status(
                application, Application.Status.WITHDRAWN, actor=request.user
            )
        except InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(
            StudentApplicationSerializer(application, context={"request": request}).data
        )


def _employer_owned_opportunity(request, pk):
    employer = getattr(request.user, "employer_profile", None)
    return get_object_or_404(Opportunity, pk=pk, employer=employer)


class EmployerApplicantListAPIView(generics.ListAPIView):
    """GET /api/employers/me/opportunities/<pk>/applicants/ — scoped to the
    caller's own opportunity; another employer's opportunity pk 404s."""

    serializer_class = EmployerApplicationSerializer
    permission_classes = [IsEmployerRole]

    def get_queryset(self):
        opportunity = _employer_owned_opportunity(self.request, self.kwargs["pk"])
        queryset = Application.objects.filter(opportunity=opportunity).select_related("student")
        status_filter = self.request.query_params.get("status")
        if status_filter in Application.Status.values:
            queryset = queryset.filter(status=status_filter)
        return queryset


class EmployerApplicationDetailAPIView(generics.RetrieveAPIView):
    serializer_class = EmployerApplicationSerializer
    permission_classes = [IsEmployerRole]

    def get_queryset(self):
        opportunity = _employer_owned_opportunity(self.request, self.kwargs["pk"])
        return Application.objects.filter(opportunity=opportunity).select_related("student")

    def get_object(self):
        return get_object_or_404(self.get_queryset(), pk=self.kwargs["app_pk"])


class EmployerApplicationActionAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def post(self, request, pk, app_pk, action):
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)

        target_status = EMPLOYER_ACTION_TARGET_STATUS.get(action)
        if target_status is None:
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            transition_application_status(application, target_status, actor=request.user)
        except InvalidTransitionError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(
            EmployerApplicationSerializer(application, context={"request": request}).data
        )


class EmployerApplicationNoteCreateAPIView(APIView):
    permission_classes = [IsEmployerRole]

    def post(self, request, pk, app_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)

        form = ApplicationNoteForm(request.data)
        if not form.is_valid():
            return Response(form.errors, status=status.HTTP_400_BAD_REQUEST)
        application.notes.create(author=request.user, text=form.cleaned_data["text"])
        return Response(
            EmployerApplicationSerializer(application, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )


class ApplicationResumeAPIView(APIView):
    """GET /api/applications/<pk>/resume/ — token-authenticated equivalent
    of ApplicationResumeDownloadView (the web download route). Same
    authorization rule: the applying student, or the employer who owns the
    opportunity. Anyone else gets 404, not 403 — existence isn't confirmed
    to an unauthorized caller."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        application = get_object_or_404(
            Application.objects.select_related("opportunity__employer"), pk=pk
        )
        employer = getattr(request.user, "employer_profile", None)
        is_owner_student = application.student_id == request.user.id
        is_owning_employer = (
            employer is not None and application.opportunity.employer_id == employer.id
        )
        if not (is_owner_student or is_owning_employer):
            raise Http404
        if not application.resume:
            raise Http404
        return FileResponse(
            application.resume.open("rb"),
            as_attachment=True,
            filename=application.resume.name.split("/")[-1],
        )

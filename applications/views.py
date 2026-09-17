from django.db.models import Prefetch
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions, status
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from core.permissions import IsEmployerRole, IsStudentRole
from opportunities.models import Opportunity

from .forms import ApplicationNoteForm
from .models import Application, ApplicationNote, JobOffer
from .serializers import (
    ApplicationCreateSerializer,
    EmployerApplicationSerializer,
    JobOfferCreateSerializer,
    JobOfferSerializer,
    StudentApplicationSerializer,
    TimelineEntrySerializer,
)
from .services import (
    EMPLOYER_ACTION_TARGET_STATUS,
    AlreadyAppliedError,
    DuplicatePendingOfferError,
    InvalidTransitionError,
    NotEligibleToApplyError,
    OfferNotEligibleError,
    OfferNotRespondableError,
    accept_offer,
    application_timeline,
    create_application,
    create_offer,
    current_offer_for,
    decline_offer,
    transition_application_status,
    withdraw_offer,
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


class MyApplicationTimelineAPIView(APIView):
    """GET /api/my/applications/<pk>/timeline/ — ownership-scoped, same
    404-not-403 convention as every other "my own" endpoint here."""

    permission_classes = [IsStudentRole]

    def get(self, request, pk):
        application = get_object_or_404(Application, pk=pk, student=request.user)
        return Response(TimelineEntrySerializer(application_timeline(application), many=True).data)


class MyOfferListAPIView(generics.ListAPIView):
    serializer_class = JobOfferSerializer
    permission_classes = [IsStudentRole]

    def get_queryset(self):
        return JobOffer.objects.filter(application__student=self.request.user).select_related(
            "application", "application__opportunity", "application__opportunity__employer"
        )


class MyOfferDetailAPIView(generics.RetrieveAPIView):
    serializer_class = JobOfferSerializer
    permission_classes = [IsStudentRole]

    def get_queryset(self):
        return JobOffer.objects.filter(application__student=self.request.user).select_related(
            "application", "application__opportunity", "application__opportunity__employer"
        )


class MyOfferActionAPIView(APIView):
    """POST /api/my/offers/<pk>/<action>/ — action is `accept` or
    `decline`."""

    permission_classes = [IsStudentRole]

    def post(self, request, pk, action):
        offer = get_object_or_404(JobOffer, pk=pk, application__student=request.user)
        if action not in ("accept", "decline"):
            return Response(
                {"detail": f"Unknown action '{action}'."}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            if action == "accept":
                offer = accept_offer(offer, actor=request.user)
            else:
                offer = decline_offer(offer, actor=request.user)
        except OfferNotRespondableError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        return Response(JobOfferSerializer(offer).data)


def _employer_owned_opportunity(request, pk):
    employer = getattr(request.user, "employer_profile", None)
    return get_object_or_404(Opportunity, pk=pk, employer=employer)


# `EmployerApplicationSerializer` (see serializers.py) reaches
# `student.student_profile` directly and `CandidateProfileSerializer`
# reaches five more reverse-FK sets off that profile — none of which the
# original `select_related("student")`-only queryset covered, so every
# row triggered its own extra round trip for the profile plus one each
# for notes/education/projects/experiences/certifications/skills. Real
# N+1, not a hypothetical: found by measuring an actual applicant-list
# request under a seeded 60-applicant opportunity (Phase 4.0 load
# testing), which issued 146 queries for one page — not by inspection
# alone. `select_related` follows the to-one chain (student ->
# student_profile) in the same JOIN; `prefetch_related` batches each
# to-many set into one extra query total, regardless of applicant count.
# Two further second-level gaps, found the same way once the first fix's
# query count (33, still not flat) was itself re-measured rather than
# assumed correct: `ApplicationNoteSerializer` shows `author.username`
# (a plain FK, not covered by prefetching the bare `"notes"` relation —
# fixed with an explicit `Prefetch` that `select_related`s it), and
# `CandidateProjectSerializer`/`CandidateExperienceSerializer` each show
# `skills_used`, an M2M that needs its own prefetch path.
_APPLICANT_SELECT_RELATED = ("student", "student__student_profile")
_APPLICANT_PREFETCH_RELATED = (
    Prefetch("notes", queryset=ApplicationNote.objects.select_related("author")),
    "student__student_profile__education",
    "student__student_profile__projects__skills_used",
    "student__student_profile__experiences__skills_used",
    "student__student_profile__certifications",
    "student__student_profile__skills__skill",
)


class EmployerApplicantListAPIView(generics.ListAPIView):
    """GET /api/employers/me/opportunities/<pk>/applicants/ — scoped to the
    caller's own opportunity; another employer's opportunity pk 404s."""

    serializer_class = EmployerApplicationSerializer
    permission_classes = [IsEmployerRole]

    def get_queryset(self):
        opportunity = _employer_owned_opportunity(self.request, self.kwargs["pk"])
        queryset = Application.objects.filter(opportunity=opportunity).select_related(
            *_APPLICANT_SELECT_RELATED
        ).prefetch_related(*_APPLICANT_PREFETCH_RELATED)
        status_filter = self.request.query_params.get("status")
        if status_filter in Application.Status.values:
            queryset = queryset.filter(status=status_filter)
        return queryset


class EmployerApplicationDetailAPIView(generics.RetrieveAPIView):
    serializer_class = EmployerApplicationSerializer
    permission_classes = [IsEmployerRole]

    def get_queryset(self):
        opportunity = _employer_owned_opportunity(self.request, self.kwargs["pk"])
        return Application.objects.filter(opportunity=opportunity).select_related(
            *_APPLICANT_SELECT_RELATED
        ).prefetch_related(*_APPLICANT_PREFETCH_RELATED)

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


class EmployerApplicationTimelineAPIView(APIView):
    """GET /api/employers/me/opportunities/<pk>/applicants/<app_pk>/timeline/"""

    permission_classes = [IsEmployerRole]

    def get(self, request, pk, app_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        return Response(TimelineEntrySerializer(application_timeline(application), many=True).data)


class EmployerOfferAPIView(APIView):
    """GET the most recent offer for this application (or `null`) / POST
    to create a new one. `<app_pk>` is resolved through the caller's own
    opportunity, so another employer's application 404s before an offer
    is ever considered."""

    permission_classes = [IsEmployerRole]

    def get(self, request, pk, app_pk):
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        offer = current_offer_for(application)
        if offer is None:
            return Response(None)
        return Response(JobOfferSerializer(offer).data)

    def post(self, request, pk, app_pk):
        employer = getattr(request.user, "employer_profile", None)
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)

        serializer = JobOfferCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            offer = create_offer(employer, application, **serializer.validated_data)
        except (OfferNotEligibleError, DuplicatePendingOfferError) as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(JobOfferSerializer(offer).data, status=status.HTTP_201_CREATED)


class EmployerOfferWithdrawAPIView(APIView):
    """POST /api/employers/me/opportunities/<pk>/applicants/<app_pk>/offer/withdraw/"""

    permission_classes = [IsEmployerRole]

    def post(self, request, pk, app_pk):
        employer = getattr(request.user, "employer_profile", None)
        opportunity = _employer_owned_opportunity(request, pk)
        application = get_object_or_404(Application, pk=app_pk, opportunity=opportunity)
        offer = get_object_or_404(JobOffer, application=application, status=JobOffer.Status.PENDING)
        try:
            offer = withdraw_offer(offer, employer=employer, actor=request.user)
        except OfferNotRespondableError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        except OfferNotEligibleError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(JobOfferSerializer(offer).data)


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
